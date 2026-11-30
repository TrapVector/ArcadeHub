"""The sync runner, as the ingest login: spec R1.1, R1.5, R1.6, R9.2."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import psycopg
import pytest

from arcadehub.clock import FixedClock
from arcadehub.core.calendar import calendar_rows
from arcadehub.core.sync_dates import day_chunks
from arcadehub.db.calendar import write_calendar
from arcadehub.db.sync_log import RunCounts
from arcadehub.sync.runner import run_source
from arcadehub.sync.source import RunResult, SyncContext, SyncError

D = date.fromisoformat
NOW = datetime(2026, 11, 30, 5, 0, 3, tzinfo=UTC)
SECRET_LOOKING = "net_gbp=1234.56 customer=Jane Example"


@dataclass
class FakeSource:
    """Writes calendar rows for the dates asked, or fails the way it's told to."""

    name: str = "bank_holidays"
    fail_with: Exception | None = None
    store_raw_first: bool = False
    calls: list[str] = field(default_factory=list)

    def chunks(self, date_from: date, date_to: date) -> list[tuple[date, date]]:
        return day_chunks(date_from, date_to, 7)

    def _write(self, ctx: SyncContext, d0: date, d1: date) -> RunResult:
        payload_id = None
        if self.store_raw_first:
            payload_id = ctx.store_raw("synthetic request", {"days": [d0.isoformat()]})
        rows = calendar_rows(ctx.unit_id, d0, d1, {})
        write_calendar(ctx.conn, rows)
        if self.fail_with is not None:
            raise self.fail_with
        return RunResult(d0, d1, RunCounts(inserted=len(rows)), payload_id)

    def incremental(self, ctx: SyncContext) -> RunResult:
        self.calls.append("incremental")
        return self._write(ctx, D("2030-01-01"), D("2030-01-07"))

    def backfill(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        self.calls.append("backfill")
        return self._write(ctx, date_from, date_to)

    def rebuild(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        self.calls.append("rebuild")
        return self._write(ctx, date_from, date_to)


@pytest.fixture
def conn(ingest_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(ingest_url) as c:
        yield c


@pytest.fixture
def owner(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_database_url, autocommit=True) as c:
        yield c


def _log(owner: psycopg.Connection, run_id: int | None) -> tuple[Any, ...]:
    row = owner.execute(
        "SELECT source, run_kind, status, started_at, finished_at, date_from, date_to,"
        " rows_inserted, error_type, error_summary FROM sync_log WHERE sync_run_id = %s",
        (run_id,),
    ).fetchone()
    assert row is not None
    return tuple(row)


def _days(owner: psycopg.Connection, d0: str, d1: str) -> int:
    row = owner.execute(
        "SELECT count(*) FROM dim_calendar WHERE date BETWEEN %s AND %s", (D(d0), D(d1))
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_r1_6_a_successful_run_is_logged_with_its_range_and_counts(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    out = run_source(conn, FixedClock(NOW), FakeSource(), "incremental")
    assert out.ok
    assert _log(owner, out.run_id) == (
        "bank_holidays", "incremental", "success", NOW, NOW,
        D("2030-01-01"), D("2030-01-07"), 7, None, None,
    )  # fmt: skip


def test_r1_1_running_the_same_range_twice_leaves_each_days_row_count_unchanged(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = FakeSource()
    first = run_source(conn, FixedClock(NOW), source, "backfill", D("2031-02-01"), D("2031-02-28"))
    once = _days(owner, "2031-02-01", "2031-02-28")
    again = run_source(conn, FixedClock(NOW), source, "backfill", D("2031-02-01"), D("2031-02-28"))
    # The second run must succeed: a failed one would also leave the count unchanged.
    assert (first.ok, again.ok) == (True, True)
    assert _days(owner, "2031-02-01", "2031-02-28") == once == 28


def test_a_failed_run_keeps_none_of_its_fact_writes(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = FakeSource(fail_with=SyncError("fetch_failed", "Couldn't fetch (HTTP 503)."))
    out = run_source(conn, FixedClock(NOW), source, "backfill", D("2032-03-01"), D("2032-03-05"))
    assert not out.ok
    assert _days(owner, "2032-03-01", "2032-03-05") == 0
    assert _log(owner, out.run_id) == (
        "bank_holidays", "backfill", "failed", NOW, NOW, D("2032-03-01"), D("2032-03-05"),
        None, "fetch_failed", "Couldn't fetch (HTTP 503).",
    )  # fmt: skip


def test_r1_5_the_raw_payload_is_kept_even_when_normalizing_fails(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = FakeSource(fail_with=SyncError("bad_format", "Not the expected format."),
                        store_raw_first=True)  # fmt: skip
    out = run_source(conn, FixedClock(NOW), source, "backfill", D("2033-01-01"), D("2033-01-02"))
    stored = owner.execute(
        "SELECT request, payload FROM raw_payload WHERE sync_run_id = %s", (out.run_id,)
    ).fetchall()
    assert stored == [("synthetic request", {"days": ["2033-01-01"]})]


@pytest.mark.parametrize(
    ("error", "error_type", "summary"),
    [
        (ValueError(SECRET_LOOKING), "unexpected",
         "Unexpected error (ValueError). Details are in Cloud Logging."),
        (KeyError(SECRET_LOOKING), "unexpected",
         "Unexpected error (KeyError). Details are in Cloud Logging."),
        (psycopg.errors.CheckViolation(SECRET_LOOKING), "database_error",
         "The database rejected the write; no facts from this run were kept."),
    ],
)  # fmt: skip
def test_r1_6_r9_2_an_unexpected_error_is_logged_without_its_message(
    conn: psycopg.Connection,
    owner: psycopg.Connection,
    error: Exception,
    error_type: str,
    summary: str,
) -> None:
    source = FakeSource(fail_with=error)
    out = run_source(conn, FixedClock(NOW), source, "incremental")
    assert (out.error_type, out.error_summary) == (error_type, summary)
    logged = _log(owner, out.run_id)
    assert logged[8:] == (error_type, summary)
    assert "1234" not in repr(logged)
    assert "Jane" not in repr(logged)


def test_r9_2_an_unexpected_error_is_logged_with_where_it_happened_not_its_message(
    conn: psycopg.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    source = FakeSource(fail_with=ValueError(SECRET_LOOKING))
    run_source(conn, FixedClock(NOW), source, "incremental")
    err = capsys.readouterr().err
    assert err.startswith("unexpected error ValueError at test_runner.py:")
    assert "_write" in err
    assert "1234" not in err
    assert "Jane" not in err


def test_forced_failure_fails_before_the_source_runs(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = FakeSource()
    out = run_source(conn, FixedClock(NOW), source, "incremental", force_failure=True)
    assert source.calls == []
    assert _log(owner, out.run_id)[2:3] + _log(owner, out.run_id)[8:] == (
        "failed",
        "forced_failure",
        "Forced failure for testing (`--force-failure`).",
    )


def test_r1_6_after_a_failure_the_same_connection_runs_the_next_source(
    conn: psycopg.Connection,
) -> None:
    failing = FakeSource(fail_with=SyncError("fetch_failed", "x"))
    assert not run_source(conn, FixedClock(NOW), failing, "incremental").ok
    assert run_source(conn, FixedClock(NOW), FakeSource(), "incremental").ok


def test_r1_6_when_sync_log_cant_be_written_the_outcome_says_so(
    migrated_database_url: str,
) -> None:
    # A role that can't insert into sync_log: the reader group.
    with psycopg.connect(migrated_database_url) as c:
        c.execute("SET ROLE arcadehub_reader")
        source = FakeSource()
        out = run_source(c, FixedClock(NOW), source, "incremental")
    assert (out.ok, out.run_id, out.error_type) == (False, None, "database_error")
    assert source.calls == []


@pytest.mark.parametrize("kind", ["backfill", "rebuild"])
def test_backfill_and_rebuild_need_a_range(conn: psycopg.Connection, kind: str) -> None:
    with pytest.raises(ValueError, match="needs date_from and date_to"):
        run_source(conn, FixedClock(NOW), FakeSource(), kind)  # type: ignore[arg-type]
