"""`hub sync`, `hub backfill` and `hub rebuild` (spec §5.2, R1.2, R1.4, R1.5).

Each run is recorded in sync_log by the runner, then reported to GitHub if it failed
or recovered (R10.1). Output names runs, dates and row counts, never figures or
payload data (R9.2). Exit code 1 if any run failed, so the Cloud Run task fails and
the monitoring alert fires (R10.3). Wording agreed with Jeff on 2026-11-30.
"""

import argparse
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date
from typing import TextIO

import psycopg

from arcadehub.adapters.github_issues import IssuesClient
from arcadehub.clock import Clock
from arcadehub.core.sync_dates import day_chunks
from arcadehub.sync.registry import SCHEDULED, SOURCES
from arcadehub.sync.report import report
from arcadehub.sync.runner import Outcome, RunKind, run_source
from arcadehub.sync.source import Source

TASK_INDEX_VAR = "CLOUD_RUN_TASK_INDEX"


@dataclass(frozen=True)
class Deps:
    clock: Clock
    connect: Callable[[], psycopg.Connection]
    make_source: Callable[[str], Source]
    issues: IssuesClient | None
    out: TextIO


def _iso(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} isn't a date like 2026-11-30") from None


def add_commands(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    sync = commands.add_parser("sync", help="Incremental run for one source.")
    which = sync.add_mutually_exclusive_group(required=True)
    which.add_argument("source", nargs="?", choices=SOURCES, help="The source to sync.")
    which.add_argument(
        "--scheduled",
        action="store_true",
        help=f"Sync the source for this Cloud Run task ({TASK_INDEX_VAR}).",
    )
    sync.add_argument(
        "--force-failure",
        action="store_true",
        help="Fail the run on purpose, to test failure reporting.",
    )

    backfill = commands.add_parser("backfill", help="Backfill a date range, in chunks.")
    backfill.add_argument("source", choices=SOURCES)
    backfill.add_argument("date_from", type=_iso, metavar="from")
    backfill.add_argument("date_to", type=_iso, metavar="to")
    backfill.add_argument(
        "--chunk-days", type=int, help="Days per chunk, instead of the source's own size."
    )

    rebuild = commands.add_parser("rebuild", help="Re-derive facts from stored raw payloads.")
    rebuild.add_argument("source", choices=SOURCES)
    rebuild.add_argument("date_from", type=_iso, metavar="from")
    rebuild.add_argument("date_to", type=_iso, metavar="to")


def _range(o: Outcome) -> str:
    if o.date_from is None or o.date_to is None:
        return "no dates covered"
    return f"{o.date_from.isoformat()} to {o.date_to.isoformat()}"


def _written(o: Outcome) -> int:
    return o.counts.inserted + o.counts.updated


def _failed(o: Outcome) -> str:
    run = "not recorded" if o.run_id is None else o.run_id
    return f"failed ({o.error_type}). Run {run}. {o.error_summary}"


def _run(
    deps: Deps,
    conn: psycopg.Connection,
    source: Source,
    kind: RunKind,
    d0: date | None = None,
    d1: date | None = None,
    force_failure: bool = False,
) -> Outcome:
    return run_source(conn, deps.clock, source, kind, d0, d1, force_failure=force_failure)


def _report(deps: Deps, outcome: Outcome) -> None:
    """After the run's own line: open, comment on, or say it couldn't file an issue."""
    report(outcome, deps.issues, lambda line: print(line, file=deps.out))


def _scheduled_source(environ: dict[str, str] | os._Environ[str]) -> str:
    raw = environ.get(TASK_INDEX_VAR, "0")
    if not raw.isdigit() or int(raw) >= len(SCHEDULED):
        raise ValueError(f"{TASK_INDEX_VAR} is {raw!r}; expected 0 to {len(SCHEDULED) - 1}.")
    return SCHEDULED[int(raw)]


def run_sync(args: argparse.Namespace, deps: Deps, environ: dict[str, str] | None = None) -> int:
    try:
        name = (
            _scheduled_source(os.environ if environ is None else environ)
            if (args.scheduled)
            else args.source
        )
    except ValueError as e:
        print(f"error: {e}", file=deps.out)
        return 1
    with deps.connect() as conn:
        o = _run(deps, conn, deps.make_source(name), "incremental",
                 force_failure=args.force_failure)  # fmt: skip
    c = o.counts
    print(
        f"{name}: success. Run {o.run_id}, {_range(o)}, {_written(o)} rows written "
        f"({c.inserted} new, {c.updated} updated, {c.deleted} removed)."
        if o.ok
        else f"{name}: {_failed(o)}",
        file=deps.out,
    )
    _report(deps, o)
    return 0 if o.ok else 1


def run_backfill(args: argparse.Namespace, deps: Deps) -> int:
    name: str = args.source
    if args.date_from > args.date_to:
        print("error: from is after to.", file=deps.out)
        return 1
    if args.chunk_days is not None and args.chunk_days < 1:
        print("error: --chunk-days must be at least 1.", file=deps.out)
        return 1
    source = deps.make_source(name)
    chunks = (
        day_chunks(args.date_from, args.date_to, args.chunk_days)
        if args.chunk_days
        else source.chunks(args.date_from, args.date_to)
    )
    failed = 0
    with deps.connect() as conn:
        for d0, d1 in chunks:
            o = _run(deps, conn, source, "backfill", d0, d1)
            label = f"{name}: chunk {d0.isoformat()} to {d1.isoformat()}"
            if o.ok:
                print(f"{label}: success, run {o.run_id}, {_written(o)} rows.", file=deps.out)
            else:
                failed += 1
                print(f"{label}: {_failed(o)}", file=deps.out)
            _report(deps, o)
    print(
        f"Done: {len(chunks)} chunks, {len(chunks) - failed} succeeded, {failed} failed.",
        file=deps.out,
    )
    return 1 if failed else 0


def run_rebuild(args: argparse.Namespace, deps: Deps) -> int:
    name: str = args.source
    if args.date_from > args.date_to:
        print("error: from is after to.", file=deps.out)
        return 1
    with deps.connect() as conn:
        o = _run(deps, conn, deps.make_source(name), "rebuild", args.date_from, args.date_to)
    if not o.ok:
        print(f"{name}: {_failed(o)}", file=deps.out)
        _report(deps, o)
        return 1
    received = (
        o.raw_received_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        if o.raw_received_at
        else "unknown"
    )
    print(
        f"{name}: rebuilt {_written(o)} rows from stored payload {o.raw_payload_id} "
        f"(received {received}). Run {o.run_id}.",
        file=deps.out,
    )
    _report(deps, o)
    return 0
