"""Writing organic days and account reach periods, as the ingest login.

Spec R1.1 (a re-run replaces, never adds), R4.1 (reach kept per period), R6.2 (calendar rows
exist for every date a row needs), R1.8 (backfill start), and Instagram's follower count
surviving a re-pull.
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

import psycopg
import pytest

from arcadehub.core.meta_insights import OrganicDay, ReachPeriod
from arcadehub.core.metric_mapping import ORGANIC_COLUMNS
from arcadehub.core.sync_dates import EARLIEST_BACKFILL, backfill_range
from arcadehub.db.organic import Stored, replace_organic, upsert_account
from arcadehub.db.raw_payload import payloads_covering, store_payload
from arcadehub.db.sync_log import start_run

D = date.fromisoformat
NOW = datetime(2026, 11, 5, 5, 0, tzinfo=UTC)
SOURCE, ACCOUNT = "instagram", "222"


@pytest.fixture
def owner(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_database_url, autocommit=True) as c:
        c.execute("TRUNCATE dim_calendar, raw_payload, sync_log, dim_account CASCADE")
        yield c


@pytest.fixture
def conn(ingest_url: str, owner: psycopg.Connection) -> Iterator[psycopg.Connection]:
    with psycopg.connect(ingest_url) as c:
        upsert_account(c, "hemel", SOURCE, ACCOUNT, "synthetic", "America/Los_Angeles", NOW)
        c.commit()
        yield c


def _run(conn: psycopg.Connection, payload: Any | None = None) -> tuple[int, int]:
    run_id = start_run(conn, "hemel", SOURCE, "incremental", NOW)
    body = payload or {"date_from": "2026-11-01", "date_to": "2026-11-03"}
    return run_id, store_payload(conn, "hemel", SOURCE, run_id, NOW, "GET synthetic", body)


def _day(d: date, views: int | None = 10, followers: int | None = None) -> OrganicDay:
    columns: dict[str, int | None] = {c: None for c in ORGANIC_COLUMNS}
    columns.update(views=views, followers=followers)
    return OrganicDay(d, columns, {"mapping_version": 1}, ())


def _write(
    conn: psycopg.Connection,
    days: list[OrganicDay],
    reach: list[ReachPeriod] = [],  # noqa: B006
    carry: bool = False,
    span: tuple[date, date] = (D("2026-11-01"), D("2026-11-03")),
) -> tuple[int, int, int]:
    run_id, payload_id = _run(conn)
    counts = replace_organic(
        conn, "hemel", SOURCE, ACCOUNT, *span,
        [Stored(d, payload_id) for d in days], [Stored(r, payload_id) for r in reach],
        run_id, carry_followers=payload_id if carry else None,
    )  # fmt: skip
    conn.commit()
    return counts.inserted, counts.updated, counts.deleted


def _rows(owner: psycopg.Connection, query: str) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in owner.execute(query).fetchall()]


def test_r1_1_rewriting_a_range_replaces_its_rows_and_never_adds(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    days = [_day(D("2026-11-01")), _day(D("2026-11-02"))]
    assert _write(conn, days) == (2, 0, 0)
    assert _write(conn, [_day(D("2026-11-01"), 20), _day(D("2026-11-03"))]) == (1, 1, 1)
    assert _rows(owner, "SELECT date, views FROM v_organic_daily ORDER BY date") == [
        (D("2026-11-01"), 20),
        (D("2026-11-03"), 10),
    ]


def test_r4_1_reach_periods_are_stored_per_period_and_replaced_by_their_end_date(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    reach = [
        ReachPeriod(D("2026-11-02"), D("2026-11-02"), 50, ()),
        ReachPeriod(D("2026-10-27"), D("2026-11-02"), 200, ()),
        ReachPeriod(D("2026-10-06"), D("2026-11-02"), None, ("reach",)),
    ]
    assert _write(conn, [], reach) == (3, 0, 0)
    assert _write(conn, [], reach) == (0, 3, 0)
    assert _rows(
        owner,
        "SELECT period_start, period_end, reach, below_threshold, level, object_id"
        " FROM v_reach_period ORDER BY period_start",
    ) == [
        (D("2026-10-06"), D("2026-11-02"), None, ["reach"], "account", ACCOUNT),
        (D("2026-10-27"), D("2026-11-02"), 200, [], "account", ACCOUNT),
        (D("2026-11-02"), D("2026-11-02"), 50, [], "account", ACCOUNT),
    ]


def test_r6_2_every_date_a_row_needs_gets_a_calendar_row(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _write(conn, [], [ReachPeriod(D("2026-10-06"), D("2026-11-02"), 1, ())])
    first, last = _rows(owner, "SELECT min(date), max(date) FROM dim_calendar")[0]
    assert (first, last) == (D("2026-10-06"), D("2026-11-03"))


def test_a_re_pull_without_followers_keeps_the_stored_count(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _write(conn, [_day(D("2026-11-01")), _day(D("2026-11-02"), views=None, followers=800)])
    # The next run re-pulls the window: no count for 2 November, and no metrics either.
    assert _write(conn, [_day(D("2026-11-01"))], carry=True) == (0, 2, 0)
    assert _rows(owner, "SELECT date, views, followers FROM v_organic_daily ORDER BY date") == [
        (D("2026-11-01"), 10, None),
        (D("2026-11-02"), None, 800),
    ]


def test_without_carrying_a_missing_count_is_null(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _write(conn, [_day(D("2026-11-01"), followers=800)])
    _write(conn, [_day(D("2026-11-01"))])
    assert _rows(owner, "SELECT followers FROM v_organic_daily") == [(None,)]


def test_a_row_outside_the_range_is_refused(conn: psycopg.Connection) -> None:
    with pytest.raises(ValueError, match="outside the range"):
        _write(conn, [_day(D("2026-11-09"))])


def test_r1_5_payloads_covering_a_range_come_oldest_first(conn: psycopg.Connection) -> None:
    _run(conn, {"date_from": "2026-10-01", "date_to": "2026-10-31"})
    _, second = _run(conn, {"date_from": "2026-11-01", "date_to": "2026-11-28"})
    _, third = _run(conn, {"date_from": "2026-11-20", "date_to": "2026-12-01"})
    found = payloads_covering(conn, "hemel", SOURCE, D("2026-11-25"), D("2026-11-26"))
    assert [p.raw_payload_id for p in found] == [second, third]


def test_r1_8_backfills_start_no_earlier_than_2026_and_end_on_the_last_complete_day() -> None:
    assert D("2026-01-01") == EARLIEST_BACKFILL
    last = D("2026-11-30")
    assert backfill_range(D("2025-06-01"), D("2026-12-31"), last) == (D("2026-01-01"), last)
    assert backfill_range(D("2025-01-01"), D("2025-12-31"), last) is None


def test_r1_5_a_payload_with_a_later_follower_count_covers_that_day(
    conn: psycopg.Connection,
) -> None:
    dates = {"date_from": "2026-11-01", "date_to": "2026-11-02", "through": "2026-11-03"}
    _, payload = _run(conn, dates)
    found = payloads_covering(conn, "hemel", SOURCE, D("2026-11-03"), D("2026-11-03"))
    assert [p.raw_payload_id for p in found] == [payload]
