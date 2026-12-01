"""The meta_page source through the runner, as the ingest login.

Spec R1.1 (idempotent), R1.2 (trailing window of complete Meta days), R1.5 (raw stored
first, rebuild without Meta), R1.6 (failures logged without payload data), R1.8 (backfill
start), R2.2 (account time zone), R4.1 (reach periods), and no token ever stored.
"""

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from typing import Any

import psycopg
import pytest

from arcadehub.clock import FixedClock
from arcadehub.sources.meta.client import FakeGraphClient
from arcadehub.sources.meta_page.source import meta_page_source
from arcadehub.sync.runner import run_source
from arcadehub.sync.source import SyncError
from tests.support.meta import PAGE_ID, PAGE_TOKEN, SYSTEM_TOKEN, fixture

D = date.fromisoformat
# 05:00 in London on 4 November is 21:00 on 3 November in California: 3 November isn't
# complete, so the window ends on 2 November.
NOW = datetime(2026, 11, 4, 5, 0, tzinfo=UTC)


def answers(label: str, path: str, params: Mapping[str, str]) -> dict[str, Any]:
    if path == "me/accounts":
        return fixture("me_accounts")
    if "breakdown" in params:
        return fixture(f"page_views_by_{params['breakdown']}")
    if params["metric"] == "page_total_media_view_unique":
        return fixture(f"page_reach_{params['period']}")
    return fixture("page_daily")


@pytest.fixture
def owner(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_database_url, autocommit=True) as c:
        c.execute("TRUNCATE dim_calendar, raw_payload, sync_log, dim_account CASCADE")
        yield c


@pytest.fixture
def conn(ingest_url: str, owner: psycopg.Connection) -> Iterator[psycopg.Connection]:
    with psycopg.connect(ingest_url) as c:
        yield c


def _rows(owner: psycopg.Connection, query: str, *args: object) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in owner.execute(query, args).fetchall()]


def test_r1_2_incremental_re_pulls_the_last_28_complete_meta_days(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    client = FakeGraphClient(answers)
    out = run_source(conn, FixedClock(NOW), meta_page_source(client), "incremental")
    assert out.ok, out.error_summary
    assert (out.date_from, out.date_to) == (D("2026-10-06"), D("2026-11-02"))
    insights = [c for c in client.calls if c[1] == f"{PAGE_ID}/insights"]
    assert len(insights) == 6
    assert {(c[2]["since"], c[2]["until"]) for c in insights} == {("2026-10-06", "2026-11-03")}
    assert {c[3] for c in insights} == {PAGE_TOKEN}  # Page insights use the Page's token


def test_the_days_metrics_land_in_v_organic_daily(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    run_source(conn, FixedClock(NOW), meta_page_source(FakeGraphClient(answers)), "incremental")
    (row,) = _rows(
        owner,
        "SELECT platform, account_id, date, views, interactions, profile_visits, link_clicks,"
        " followers, follows, metrics_json->>'views_from_ads' FROM v_organic_daily",
    )
    assert row == ("facebook", PAGE_ID, D("2026-11-02"), 410, 31, 12, 3, 1520, 4, "110")


def test_r4_1_reach_is_stored_for_1_7_and_28_days(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    run_source(conn, FixedClock(NOW), meta_page_source(FakeGraphClient(answers)), "incremental")
    assert _rows(
        owner, "SELECT period_end - period_start + 1, reach FROM v_reach_period ORDER BY 1"
    ) == [(1, 240), (7, 900), (28, 2600)]


def test_r2_2_the_account_is_recorded_in_metas_time_zone(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    run_source(conn, FixedClock(NOW), meta_page_source(FakeGraphClient(answers)), "incremental")
    assert _rows(owner, "SELECT source, account_id, name, time_zone FROM v_accounts") == [
        ("meta_page", PAGE_ID, "Synthetic Arcade", "America/Los_Angeles")
    ]


def test_r1_1_re_running_leaves_row_counts_unchanged(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = meta_page_source(FakeGraphClient(answers))
    run_source(conn, FixedClock(NOW), source, "incremental")
    again = run_source(conn, FixedClock(NOW), source, "incremental")
    assert (again.counts.inserted, again.counts.updated, again.counts.deleted) == (0, 4, 0)
    assert _rows(owner, "SELECT count(*) FROM fact_organic_daily") == [(1,)]
    assert _rows(owner, "SELECT count(*) FROM fact_reach_period") == [(3,)]


def test_no_token_is_ever_stored(conn: psycopg.Connection, owner: psycopg.Connection) -> None:
    # The insights fixtures carry paging links holding the Page's token, as Meta's do.
    assert PAGE_TOKEN in json.dumps(fixture("page_daily"))
    run_source(conn, FixedClock(NOW), meta_page_source(FakeGraphClient(answers)), "incremental")
    (stored,) = _rows(owner, "SELECT request, payload::text FROM raw_payload")
    text = json.dumps(stored)
    assert PAGE_TOKEN not in text
    assert SYSTEM_TOKEN not in text
    assert "paging" not in text


def test_r1_5_rebuild_re_derives_the_rows_without_calling_meta(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    run_source(conn, FixedClock(NOW), meta_page_source(FakeGraphClient(answers)), "incremental")
    owner.execute("DELETE FROM fact_organic_daily")
    offline = FakeGraphClient(answers, SyncError("meta_unreachable", "offline"))
    out = run_source(
        conn, FixedClock(NOW), meta_page_source(offline), "rebuild",
        D("2026-11-01"), D("2026-11-02"),
    )  # fmt: skip
    assert out.ok, out.error_summary
    assert offline.calls == []
    assert _rows(owner, "SELECT date, views FROM v_organic_daily") == [(D("2026-11-02"), 410)]


def test_r1_5_a_payload_that_fails_to_parse_is_still_stored(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    def broken(label: str, path: str, params: Mapping[str, str]) -> dict[str, Any]:
        body = answers(label, path, params)
        return {"data": "not a list"} if path.endswith("/insights") else body

    source = meta_page_source(FakeGraphClient(broken))
    out = run_source(conn, FixedClock(NOW), source, "incremental")
    assert not out.ok
    assert out.error_type == "bad_format"
    assert "not a list" not in (out.error_summary or "")
    assert _rows(owner, "SELECT count(*) FROM raw_payload") == [(1,)]
    assert _rows(owner, "SELECT count(*) FROM fact_organic_daily") == [(0,)]


def test_r1_6_a_refused_request_fails_the_run_with_its_summary_and_writes_nothing(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    refused = SyncError("meta_token", "Page insights: Meta returned HTTP 400, error code 190.")
    source = meta_page_source(FakeGraphClient(answers, refused))
    out = run_source(conn, FixedClock(NOW), source, "incremental")
    assert (out.ok, out.error_type) == (False, "meta_token")
    assert _rows(owner, "SELECT status, error_type FROM v_sync_runs") == [("failed", "meta_token")]
    assert _rows(owner, "SELECT count(*) FROM fact_organic_daily") == [(0,)]


def test_r1_8_a_backfill_starts_no_earlier_than_2026_and_skips_the_unfinished_day(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    source = meta_page_source(FakeGraphClient(answers))
    assert source.chunks(D("2025-12-01"), D("2026-04-10"))[0] == (D("2026-01-01"), D("2026-03-31"))
    out = run_source(conn, FixedClock(NOW), source, "backfill", D("2026-10-20"), D("2026-11-30"))
    assert (out.date_from, out.date_to) == (D("2026-10-20"), D("2026-11-02"))
    before = run_source(conn, FixedClock(NOW), source, "backfill", D("2025-01-01"), D("2025-12-31"))
    assert before.ok
    assert (before.date_from, before.date_to) == (None, None)
