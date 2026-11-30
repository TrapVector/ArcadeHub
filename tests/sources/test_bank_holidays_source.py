"""The bank_holidays source through the runner, as the ingest login.

Spec R6.1, R6.2 (calendar rows), R1.1 (idempotent), R1.5 (raw stored first, rebuild
without fetching), R1.6 (failures logged without payload data).
"""

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest

from arcadehub.clock import FixedClock
from arcadehub.sources.bank_holidays.client import REQUEST, FakeBankHolidaysClient
from arcadehub.sources.bank_holidays.source import BankHolidaysSource
from arcadehub.sync.runner import run_source

FIXTURE = Path(__file__).parents[1] / "fixtures" / "bank_holidays" / "govuk_bank_holidays.json"
NOW = datetime(2026, 11, 30, 5, 0, tzinfo=UTC)
D = date.fromisoformat


def _fixture() -> Any:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _source(body: bytes | None = None, failure: str | None = None) -> BankHolidaysSource:
    return BankHolidaysSource(FakeBankHolidaysClient(body, failure))


@pytest.fixture
def conn(ingest_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(ingest_url) as c:
        yield c


@pytest.fixture
def owner(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_database_url, autocommit=True) as c:
        c.execute("TRUNCATE dim_calendar, raw_payload, sync_log CASCADE")
        yield c


def _one(owner: psycopg.Connection, query: str, *args: object) -> tuple[Any, ...]:
    row = owner.execute(query, args).fetchone()
    assert row is not None
    return tuple(row)


def test_r6_1_incremental_writes_every_year_the_list_covers(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    out = run_source(conn, FixedClock(NOW), _source(FIXTURE.read_bytes()), "incremental")
    assert out.ok
    assert (out.date_from, out.date_to) == (D("2026-01-01"), D("2026-12-31"))
    assert (out.counts.inserted, out.counts.updated) == (365, 0)
    holidays = "SELECT count(*), count(*) FILTER (WHERE is_bank_holiday) FROM v_calendar"
    assert _one(owner, holidays) == (365, 8)
    assert _one(
        owner, "SELECT bank_holiday_name, school_period FROM v_calendar WHERE date = %s",
        D("2026-12-25"),
    ) == ("Christmas Day", "unknown")  # fmt: skip
    # catalogue's coverage for the source comes from this run.
    assert _one(
        owner, "SELECT date_from, date_to, status FROM v_sync_runs WHERE sync_run_id = %s",
        out.run_id,
    ) == (D("2026-01-01"), D("2026-12-31"), "success")  # fmt: skip


def test_r1_1_re_running_a_day_leaves_its_row_count_unchanged(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    run_source(conn, FixedClock(NOW), _source(FIXTURE.read_bytes()), "incremental")
    again = run_source(conn, FixedClock(NOW), _source(FIXTURE.read_bytes()), "incremental")
    assert (again.counts.inserted, again.counts.updated) == (0, 365)
    assert _one(owner, "SELECT count(*) FROM dim_calendar") == (365,)
    assert _one(owner, "SELECT count(*) FROM dim_calendar WHERE date = %s", D("2026-05-25")) == (1,)


def test_r1_2_a_newly_announced_holiday_updates_the_existing_day(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    run_source(conn, FixedClock(NOW), _source(FIXTURE.read_bytes()), "incremental")
    body = _fixture()
    body["england-and-wales"]["events"].append(
        {"title": "Synthetic extra holiday", "date": "2026-06-15", "notes": "", "bunting": True}
    )
    run_source(conn, FixedClock(NOW), _source(json.dumps(body).encode()), "incremental")
    assert _one(
        owner, "SELECT is_bank_holiday, bank_holiday_name FROM dim_calendar WHERE date = %s",
        D("2026-06-15"),
    ) == (True, "Synthetic extra holiday")  # fmt: skip
    assert _one(owner, "SELECT count(*) FROM dim_calendar") == (365,)


def test_backfill_writes_only_the_dates_asked_that_the_list_covers(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = _source(FIXTURE.read_bytes())
    out = run_source(conn, FixedClock(NOW), source, "backfill", D("2026-12-01"), D("2027-01-31"))
    december = (D("2026-12-01"), D("2026-12-31"))
    assert (out.date_from, out.date_to, out.counts.inserted) == (*december, 31)
    assert _one(owner, "SELECT min(date), max(date) FROM dim_calendar") == december


def test_backfill_outside_the_list_writes_nothing(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = _source(FIXTURE.read_bytes())
    out = run_source(conn, FixedClock(NOW), source, "backfill", D("2030-01-01"), D("2030-12-31"))
    assert out.ok
    assert (out.date_from, out.date_to, out.counts.inserted) == (None, None, 0)
    assert _one(owner, "SELECT count(*) FROM dim_calendar") == (0,)


def test_chunks_are_calendar_years() -> None:
    assert _source().chunks(D("2026-03-01"), D("2027-02-01")) == [
        (D("2026-03-01"), D("2026-12-31")),
        (D("2027-01-01"), D("2027-02-01")),
    ]


def test_r1_5_the_payload_is_stored_as_received(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    out = run_source(conn, FixedClock(NOW), _source(FIXTURE.read_bytes()), "incremental")
    assert _one(
        owner, "SELECT request, payload, received_at FROM raw_payload WHERE sync_run_id = %s",
        out.run_id,
    ) == (REQUEST, _fixture(), NOW)  # fmt: skip


def test_r1_5_rebuild_rewrites_the_calendar_from_the_stored_payload_without_fetching(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    first = run_source(conn, FixedClock(NOW), _source(FIXTURE.read_bytes()), "incremental")
    owner.execute("UPDATE dim_calendar SET is_bank_holiday = false, bank_holiday_name = NULL")
    offline = FakeBankHolidaysClient(failure="should not be called")
    year = (D("2026-01-01"), D("2026-12-31"))
    out = run_source(conn, FixedClock(NOW), BankHolidaysSource(offline), "rebuild", *year)
    assert out.ok
    assert offline.fetches == 0
    stored = "SELECT raw_payload_id FROM raw_payload WHERE sync_run_id = %s"
    assert (out.raw_payload_id, out.raw_received_at) == (_one(owner, stored, first.run_id)[0], NOW)
    assert _one(owner, "SELECT count(*) FROM dim_calendar WHERE is_bank_holiday") == (8,)
    kind = "SELECT run_kind FROM sync_log WHERE sync_run_id = %s"
    assert _one(owner, kind, out.run_id) == ("rebuild",)


def test_rebuild_with_nothing_stored_says_what_to_run(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    out = run_source(conn, FixedClock(NOW), _source(), "rebuild", D("2026-01-01"), D("2026-12-31"))
    assert (out.ok, out.error_type, out.error_summary) == (
        False,
        "no_raw_payload",
        "No stored payload for bank_holidays. Run `hub sync bank_holidays` first.",
    )


def test_r1_6_a_failed_fetch_is_logged_and_writes_nothing(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    out = run_source(conn, FixedClock(NOW), _source(failure="HTTP 503"), "incremental")
    assert _one(
        owner, "SELECT status, error_type, error_summary FROM sync_log WHERE sync_run_id = %s",
        out.run_id,
    ) == (
        "failed", "fetch_failed", "Couldn't fetch GOV.UK's bank holidays list (HTTP 503).",
    )  # fmt: skip
    assert _one(owner, "SELECT count(*) FROM dim_calendar") == (0,)
    assert _one(owner, "SELECT count(*) FROM raw_payload") == (0,)


@pytest.mark.parametrize(
    ("body", "summary"),
    [
        (b"<html>Synthetic Secret Page</html>",
         "GOV.UK's bank holidays list isn't in the expected format: the body isn't JSON."),
        (json.dumps({"scotland": {"division": "scotland", "events": []}}).encode(),
         "GOV.UK's bank holidays list isn't in the expected format: "
         "division 'england-and-wales' is missing."),
        (json.dumps({"england-and-wales": {"division": "england-and-wales", "events": [
            {"title": "x", "date": "SyntheticSecret", "notes": "", "bunting": True}]}}).encode(),
         "GOV.UK's bank holidays list isn't in the expected format: "
         "england-and-wales.events.0.date: Input should be a valid date or datetime, "
         "invalid character in year."),
        (json.dumps({"england-and-wales": {"division": "england-and-wales", "events": []}})
         .encode(),
         "GOV.UK's bank holidays list isn't in the expected format: "
         "no England and Wales bank holidays are listed."),
    ],
)  # fmt: skip
def test_r1_6_a_malformed_list_fails_with_a_summary_that_quotes_no_data(
    conn: psycopg.Connection, owner: psycopg.Connection, body: bytes, summary: str
) -> None:
    out = run_source(conn, FixedClock(NOW), _source(body), "incremental")
    assert (out.error_type, out.error_summary) == ("bad_format", summary)
    assert "Secret" not in (out.error_summary or "")
    assert _one(owner, "SELECT count(*) FROM dim_calendar") == (0,)
