"""The instagram source through the runner, as the ingest login.

Spec R1.1, R1.2 (trailing window), R1.5 (rebuild), R4.1 (daily reach), R4.3 (profile visits
null), and the follower count read only on incremental runs.
"""

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest

from arcadehub.clock import FixedClock
from arcadehub.core.metric_mapping import meta_day_bounds
from arcadehub.sources.instagram.source import instagram_source
from arcadehub.sources.meta.client import FakeGraphClient
from arcadehub.sync.runner import run_source
from arcadehub.sync.source import SyncError
from tests.support.meta import IG_ID, PAGE_TOKEN, SYSTEM_TOKEN, fixture

D = date.fromisoformat
NOW = datetime(2026, 11, 4, 5, 0, tzinfo=UTC)  # the last complete Meta day is 2 November
NOV2 = D("2026-11-02")
# The 05:00 London run on 4 November reads the count at 21:00 on 3 November, Pacific time.
FOLLOWERS_DAY = D("2026-11-03")


def answers(label: str, path: str, params: Mapping[str, str]) -> dict[str, Any]:
    if path == "me/accounts":
        return fixture("me_accounts")
    if path == IG_ID:
        return fixture("ig_user")
    if params["metric"] == "reach":
        return fixture("ig_reach")
    if params.get("breakdown") == "follow_type":
        return fixture("ig_follows")
    if params.get("breakdown") == "media_product_type":
        # Values only for 2 November, as if the account were quiet on every other day.
        return (
            fixture("ig_by_surface")
            if params["since"] == str(meta_day_bounds(NOV2)[0])
            else {"data": []}
        )
    return (
        fixture("ig_totals") if params["since"] == str(meta_day_bounds(NOV2)[0]) else {"data": []}
    )


def quiet_follows(label: str, path: str, params: Mapping[str, str]) -> dict[str, Any]:
    other_day = params.get("since") != str(meta_day_bounds(NOV2)[0])
    if params.get("breakdown") == "follow_type" and other_day:
        return {"data": []}
    return answers(label, path, params)


@pytest.fixture
def owner(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_database_url, autocommit=True) as c:
        c.execute("TRUNCATE dim_calendar, raw_payload, sync_log, dim_account CASCADE")
        yield c


@pytest.fixture
def conn(ingest_url: str, owner: psycopg.Connection) -> Iterator[psycopg.Connection]:
    with psycopg.connect(ingest_url) as c:
        yield c


def _rows(owner: psycopg.Connection, query: str) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in owner.execute(query).fetchall()]


def _sync(conn: psycopg.Connection, client: FakeGraphClient) -> Any:
    return run_source(conn, FixedClock(NOW), instagram_source(client), "incremental")


def test_r1_2_incremental_asks_for_each_of_the_last_28_complete_days(
    conn: psycopg.Connection,
) -> None:
    client = FakeGraphClient(quiet_follows)
    out = _sync(conn, client)
    assert out.ok, out.error_summary
    assert (out.date_from, out.date_to) == (D("2026-10-06"), NOV2)
    per_day = [c for c in client.calls if c[1] == f"{IG_ID}/insights" and c[2]["metric"] != "reach"]
    assert len(per_day) == 28 * 3
    assert {c[3] for c in client.calls} <= {None}  # the system user's token, never the Page's
    assert PAGE_TOKEN not in str(client.calls)
    assert SYSTEM_TOKEN not in str(client.calls)


def test_the_days_metrics_land_in_v_organic_daily(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _sync(conn, FakeGraphClient(quiet_follows))
    assert _rows(
        owner,
        "SELECT platform, date, views, interactions, profile_visits, link_clicks, followers,"
        " follows, metrics_json->>'views_from_ads' FROM v_organic_daily ORDER BY date",
    ) == [
        ("instagram", NOV2, 620, 25, None, 2, None, 6, "160"),
        ("instagram", FOLLOWERS_DAY, None, None, None, None, 830, None, None),
    ]


def test_r4_1_daily_reach_is_stored_for_days_in_the_window(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _sync(conn, FakeGraphClient(quiet_follows))
    # The fixture's second value (3 November) is outside the window, so only one is kept.
    assert _rows(owner, "SELECT period_start, period_end, reach FROM v_reach_period") == [
        (NOV2, NOV2, 180)
    ]


def test_the_account_is_named_by_its_username_in_metas_time_zone(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _sync(conn, FakeGraphClient(quiet_follows))
    assert _rows(owner, "SELECT source, account_id, name, time_zone FROM v_accounts") == [
        ("instagram", IG_ID, "synthetic_arcade", "America/Los_Angeles")
    ]


def test_r1_1_re_running_leaves_row_counts_unchanged(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _sync(conn, FakeGraphClient(quiet_follows))
    again = _sync(conn, FakeGraphClient(quiet_follows))
    assert (again.counts.inserted, again.counts.deleted) == (0, 0)
    assert _rows(owner, "SELECT count(*) FROM fact_organic_daily") == [(2,)]


def test_a_backfill_reads_no_follower_count_and_keeps_the_stored_one(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    client = FakeGraphClient(quiet_follows)
    _sync(conn, client)
    backfill = FakeGraphClient(quiet_follows)
    out = run_source(conn, FixedClock(NOW), instagram_source(backfill), "backfill", NOV2, NOV2)
    assert out.ok, out.error_summary
    assert all(c[1] != IG_ID for c in backfill.calls)
    assert _rows(owner, "SELECT date, followers FROM v_organic_daily ORDER BY date") == [
        (NOV2, None),
        (FOLLOWERS_DAY, 830),
    ]


def test_r1_5_rebuild_re_derives_the_rows_without_calling_meta(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    _sync(conn, FakeGraphClient(quiet_follows))
    owner.execute("DELETE FROM fact_organic_daily")
    offline = FakeGraphClient(answers, SyncError("meta_unreachable", "offline"))
    rebuild = instagram_source(offline)
    out = run_source(conn, FixedClock(NOW), rebuild, "rebuild", NOV2, FOLLOWERS_DAY)
    assert out.ok, out.error_summary
    assert offline.calls == []
    assert _rows(owner, "SELECT date, views, followers FROM v_organic_daily ORDER BY date") == [
        (NOV2, 620, None),
        (FOLLOWERS_DAY, None, 830),
    ]


def test_a_page_with_no_instagram_account_fails_with_what_to_do(conn: psycopg.Connection) -> None:
    def unlinked(label: str, path: str, params: Mapping[str, str]) -> dict[str, Any]:
        body = fixture("me_accounts")
        del body["data"][0]["instagram_business_account"]
        return body

    out = _sync(conn, FakeGraphClient(unlinked))
    assert (out.ok, out.error_type) == (False, "meta_accounts")
    assert "Link the account to the Page" in (out.error_summary or "")


def test_r1_5_rebuild_keeps_a_follower_count_that_later_payloads_lack(
    conn: psycopg.Connection, owner: psycopg.Connection
) -> None:
    # Two daily runs: the first reads the count for its day, the second re-pulls that day
    # without one. The rebuild must take the count from the first run's payload.
    def no_count(label: str, path: str, params: Mapping[str, str]) -> dict[str, Any]:
        return {"id": IG_ID} if path == IG_ID else quiet_follows(label, path, params)

    _sync(conn, FakeGraphClient(quiet_follows))
    next_day = FixedClock(NOW + timedelta(days=1))
    run_source(conn, next_day, instagram_source(FakeGraphClient(no_count)), "incremental")
    owner.execute("DELETE FROM fact_organic_daily")
    offline = FakeGraphClient(answers, SyncError("meta_unreachable", "offline"))
    day = FOLLOWERS_DAY
    out = run_source(conn, FixedClock(NOW), instagram_source(offline), "rebuild", day, day)
    assert out.ok, out.error_summary
    assert _rows(owner, "SELECT date, followers FROM v_organic_daily") == [(day, 830)]


def test_no_token_is_ever_stored(conn: psycopg.Connection, owner: psycopg.Connection) -> None:
    _sync(conn, FakeGraphClient(quiet_follows))
    stored = json.dumps(_rows(owner, "SELECT request, payload::text FROM raw_payload"))
    assert SYSTEM_TOKEN not in stored
    assert PAGE_TOKEN not in stored
    assert "paging" not in stored
