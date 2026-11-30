"""Runs one source once and records it in sync_log (spec R1.1, R1.6).

Each run:
1. writes a `running` row to sync_log and commits it, so even a crash leaves a trace;
2. calls the source, which may commit raw payloads as it goes (R1.5);
3. on success, commits the source's fact writes together with the `success` row, so a
   day is written in full or not at all (spec §7);
4. on failure, rolls back the fact writes and commits a `failed` row with an error type
   and a summary that holds no payload data (R1.6, R9.2).

The outcome is returned for the CLI to print and for failure reporting (R10.1). A
failure here never raises, so one source's failure can't stop another's run.
"""

import sys
import traceback
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

import psycopg

from arcadehub.clock import Clock
from arcadehub.db import sync_log
from arcadehub.db.sync_log import RunCounts
from arcadehub.sync.source import RunResult, Source, SyncContext, SyncError

UNIT_ID = "hemel"
FORCED_SUMMARY = "Forced failure for testing (`--force-failure`)."
DATABASE_SUMMARY = "The database rejected the write; no facts from this run were kept."
START_SUMMARY = "Couldn't record the run in sync_log; nothing was fetched."

type RunKind = Literal["incremental", "backfill", "rebuild"]


@dataclass(frozen=True)
class Outcome:
    source: str
    run_kind: RunKind
    run_id: int | None  # None when sync_log itself couldn't be written
    ok: bool
    date_from: date | None
    date_to: date | None
    counts: RunCounts
    finished_at: datetime
    error_type: str | None = None
    error_summary: str | None = None
    raw_payload_id: int | None = None
    raw_received_at: datetime | None = None


def _log_where(error: BaseException) -> None:
    """Log an unexpected error's type and where it was raised, for Cloud Logging.

    Only file names, line numbers and function names: never the message or local values,
    which can quote data (R9.2).
    """
    frames = traceback.extract_tb(error.__traceback__)
    where = " <- ".join(
        f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno} {f.name}" for f in reversed(frames)
    )
    print(f"unexpected error {type(error).__name__} at {where or 'unknown'}", file=sys.stderr)


def _classify(error: BaseException) -> tuple[str, str]:
    """An error type and a summary safe to store and show (R1.6).

    Only a SyncError's own summary is passed on. Any other exception's message may quote
    data (a value, a row, a response), so only its type is named.
    """
    if isinstance(error, SyncError):
        return error.error_type, error.summary
    if isinstance(error, psycopg.Error):
        return "database_error", DATABASE_SUMMARY
    _log_where(error)
    return "unexpected", f"Unexpected error ({type(error).__name__}). Details are in Cloud Logging."


def _rollback(conn: psycopg.Connection) -> None:
    """Roll back, even on a connection that has already broken."""
    with suppress(psycopg.Error):
        conn.rollback()


def run_source(
    conn: psycopg.Connection,
    clock: Clock,
    source: Source,
    run_kind: RunKind,
    date_from: date | None = None,
    date_to: date | None = None,
    *,
    force_failure: bool = False,
) -> Outcome:
    """Run one source once. date_from/date_to are required for backfill and rebuild."""
    if run_kind != "incremental" and (date_from is None or date_to is None):
        raise ValueError(f"{run_kind} needs date_from and date_to")
    try:
        run_id = sync_log.start_run(conn, UNIT_ID, source.name, run_kind, clock.now())
        conn.commit()
    except psycopg.Error:
        _rollback(conn)
        return Outcome(
            source.name, run_kind, None, False, date_from, date_to, RunCounts(), clock.now(),
            "database_error", START_SUMMARY,
        )  # fmt: skip

    ctx = SyncContext(conn, clock, UNIT_ID, source.name, run_id)

    def work() -> RunResult:
        if force_failure:
            raise SyncError("forced_failure", FORCED_SUMMARY)
        if run_kind == "incremental":
            return source.incremental(ctx)
        assert date_from is not None
        assert date_to is not None
        if run_kind == "backfill":
            return source.backfill(ctx, date_from, date_to)
        return source.rebuild(ctx, date_from, date_to)

    try:
        result = work()
        finished = clock.now()
        sync_log.finish_success(
            conn, run_id, finished, result.date_from, result.date_to, result.counts
        )
        conn.commit()
    except Exception as error:
        _rollback(conn)
        error_type, summary = _classify(error)
        finished = clock.now()
        try:
            sync_log.finish_failed(conn, run_id, finished, date_from, date_to, error_type, summary)
            conn.commit()
        except psycopg.Error:
            # The row stays `running`; the run's own failure is what gets reported.
            _rollback(conn)
        return Outcome(
            source.name, run_kind, run_id, False, date_from, date_to, RunCounts(), finished,
            error_type, summary,
        )  # fmt: skip
    return Outcome(
        source.name, run_kind, run_id, True, result.date_from, result.date_to, result.counts,
        finished, raw_payload_id=result.raw_payload_id, raw_received_at=result.raw_received_at,
    )  # fmt: skip
