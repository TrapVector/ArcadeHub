"""Meta's organic responses into rows: spec R4.1, R4.2, R4.3, R4.7 and R2.2 (Meta's days).

Synthetic fixtures in tests/fixtures/meta, shaped like the live API (probe, 2026-12-01).
"""

from datetime import UTC, date, datetime
from typing import Any

import pytest

from arcadehub.core.meta_insights import (
    MetaFormatError,
    instagram_rows,
    page_rows,
    parse_bundle,
)
from arcadehub.core.metric_mapping import (
    MAPPING_VERSION,
    PAGE_DAILY,
    meta_day,
    meta_day_bounds,
    meta_today,
)
from tests.support.meta import IG_ID, PAGE_ID, bundle, fixture, ig_day, page_bundle, response

D = date.fromisoformat
NOV2, NOV3 = D("2026-11-02"), D("2026-11-03")


# --- Meta's days --------------------------------------------------------------------------


def test_r2_2_a_value_ending_at_pacific_midnight_belongs_to_the_pacific_day_before() -> None:
    assert meta_day(datetime(2026, 11, 3, 8, 0, tzinfo=UTC)) == NOV2  # winter, PST
    assert meta_day(datetime(2026, 7, 25, 7, 0, tzinfo=UTC)) == D("2026-07-24")  # summer, PDT


def test_r2_2_a_value_ending_at_uk_midnight_fails_rather_than_guessing_its_day() -> None:
    with pytest.raises(ValueError, match="isn't midnight US Pacific time"):
        meta_day(datetime(2026, 11, 3, 0, 0, tzinfo=UTC))


def test_meta_today_is_the_pacific_date_so_the_05_00_uk_run_skips_the_unfinished_day() -> None:
    # 05:00 in London on 3 November is 21:00 on 2 November in California.
    assert meta_today(datetime(2026, 11, 3, 5, 0, tzinfo=UTC)) == NOV2


def test_meta_day_bounds_follow_pacific_midnights_across_the_clock_change() -> None:
    start, end = meta_day_bounds(D("2026-11-01"))  # US clocks go back that night: 25 hours
    assert end - start == 25 * 3600
    assert datetime.fromtimestamp(start, UTC) == datetime(2026, 11, 1, 7, 0, tzinfo=UTC)


# --- Facebook Page ------------------------------------------------------------------------


def test_r4_2_page_metrics_map_to_arcadehub_names_with_the_mapping_version() -> None:
    days, _ = page_rows(parse_bundle(page_bundle(NOV2, NOV3)))
    first = days[0]
    assert first.date == NOV2
    assert first.columns == {
        "views": 410, "interactions": 31, "profile_visits": 12, "link_clicks": 3,
        "followers": 1520, "follows": 4,
    }  # fmt: skip
    assert first.metrics_json["unfollows"] == 1
    assert first.metrics_json["video_views"] == 55
    assert first.metrics_json["mapping_version"] == MAPPING_VERSION


def test_page_views_keep_the_part_from_ads_and_from_followers() -> None:
    first, second = page_rows(parse_bundle(page_bundle(NOV2, NOV3)))[0]
    assert first.metrics_json["views_from_ads"] == 110
    assert first.metrics_json["views_not_from_ads"] == 300
    assert first.metrics_json["views_from_followers"] == 150
    assert first.metrics_json["views_from_non_followers"] == 260
    # Meta leaves zero parts out; the part that is there is kept, the other is absent.
    assert second.metrics_json["views_not_from_ads"] == 385
    assert "views_from_ads" not in second.metrics_json


def test_r4_3_a_metric_with_no_value_for_a_day_is_null_never_zero() -> None:
    _, second = page_rows(parse_bundle(page_bundle(NOV2, NOV3)))[0]
    assert "video_views" not in second.metrics_json  # Meta gave no value for 3 November
    assert second.columns["link_clicks"] == 0  # a real zero stays zero


def test_r4_7_a_withheld_value_is_null_and_listed_in_below_threshold() -> None:
    _, second = page_rows(parse_bundle(page_bundle(NOV2, NOV3)))[0]
    assert second.columns["profile_visits"] is None
    assert second.below_threshold == ("profile_visits",)


def test_r4_1_page_reach_is_kept_for_each_period_length_as_reported() -> None:
    _, reach = page_rows(parse_bundle(page_bundle(NOV2, NOV2)))
    assert {(r.period_start, r.period_end, r.reach) for r in reach} == {
        (NOV2, NOV2, 240),
        (D("2026-10-27"), NOV2, 900),
        (D("2026-10-06"), NOV2, 2600),
    }


def test_rows_outside_the_bundles_dates_are_left_out() -> None:
    days, reach = page_rows(parse_bundle(page_bundle(NOV3, NOV3)))
    assert [d.date for d in days] == [NOV3]
    assert {r.period_end for r in reach} == {NOV3}


def test_a_page_breakdown_value_without_its_flag_fails_loudly() -> None:
    body = fixture("page_views_by_is_from_ads")
    del body["data"][0]["values"][0]["is_from_ads"]
    raw = bundle(PAGE_ID, NOV2, NOV3, [response("views_by:is_from_ads", body)])
    with pytest.raises(MetaFormatError, match="no 0/1 flag"):
        page_rows(parse_bundle(raw))


def test_every_page_metric_requested_has_a_mapping() -> None:
    names = {i["name"] for i in fixture("page_daily")["data"]}
    assert names == set(PAGE_DAILY)


# --- Instagram ----------------------------------------------------------------------------


def _ig(responses: list[dict[str, Any]], d0: date = NOV2, d1: date = NOV3) -> dict[str, Any]:
    return bundle(IG_ID, d0, d1, responses)


def test_r4_2_instagram_metrics_map_to_arcadehub_names() -> None:
    days, _ = instagram_rows(parse_bundle(_ig(ig_day(NOV2))))
    (day,) = days
    assert day.columns == {
        "views": 620, "interactions": 25, "profile_visits": None, "link_clicks": 2,
        "followers": None, "follows": 6,
    }  # fmt: skip
    assert day.metrics_json["unfollows"] == 1
    assert day.metrics_json["accounts_engaged"] == 14


def test_instagram_keeps_each_split_and_the_part_from_ads() -> None:
    (day,), _ = instagram_rows(parse_bundle(_ig(ig_day(NOV2))))
    assert day.metrics_json["views_by_surface"] == {
        "ad": 160, "carousel_container": 40, "post": 120, "reel": 300,
    }  # fmt: skip
    assert day.metrics_json["views_from_ads"] == 160
    assert day.metrics_json["likes_from_ads"] == 5
    assert day.metrics_json["interactions_from_ads"] == 0  # no AD part: none came from ads


def test_r4_3_instagram_profile_visits_are_null_because_meta_no_longer_gives_them() -> None:
    (day,), _ = instagram_rows(parse_bundle(_ig(ig_day(NOV2))))
    assert day.columns["profile_visits"] is None


def test_instagram_followers_come_from_the_account_on_the_day_they_are_read_for() -> None:
    responses = [*ig_day(NOV2), response("followers", fixture("ig_user"), NOV3)]
    days, _ = instagram_rows(parse_bundle(_ig(responses)))
    assert [(d.date, d.columns["followers"]) for d in days] == [(NOV2, None), (NOV3, 830)]


def test_r4_7_instagram_withheld_reach_is_null_and_flagged() -> None:
    _, reach = instagram_rows(parse_bundle(_ig([response("reach", fixture("ig_reach"))])))
    assert [(r.period_start, r.reach, r.below_threshold) for r in reach] == [
        (NOV2, 180, ()),
        (NOV3, None, ("reach",)),
    ]


def test_a_day_meta_returns_nothing_for_is_not_written() -> None:
    empty: dict[str, Any] = {"data": []}
    responses = [
        response("totals", empty, NOV2),
        response("by_surface", empty, NOV2),
        response("follows", empty, NOV2),
    ]
    days, _ = instagram_rows(parse_bundle(_ig(responses)))
    assert days == []


def test_a_breakdown_by_something_else_fails_loudly() -> None:
    body = fixture("ig_by_surface")
    body["data"][0]["total_value"]["breakdowns"][0]["dimension_keys"] = ["follow_type"]
    with pytest.raises(MetaFormatError, match="broken down by something else"):
        instagram_rows(parse_bundle(_ig([response("by_surface", body, NOV2)])))


def test_a_malformed_response_names_where_without_quoting_values() -> None:
    body = {"data": [{"name": "views", "period": "day", "total_value": {"value": "secret-123"}}]}
    with pytest.raises(MetaFormatError) as caught:
        instagram_rows(parse_bundle(_ig([response("totals", body, NOV2)])))
    assert "secret-123" not in str(caught.value)
    assert "totals response" in str(caught.value)


def test_a_follower_count_read_after_the_metrics_range_is_kept_but_that_days_reach_is_not() -> None:
    raw = _ig(
        [response("reach", fixture("ig_reach")), response("followers", fixture("ig_user"), NOV3)],
        NOV2,
        NOV2,
    )
    raw["through"] = NOV3.isoformat()
    days, reach = instagram_rows(parse_bundle(raw))
    assert [(d.date, d.columns["followers"]) for d in days] == [(NOV3, 830)]
    assert [r.period_end for r in reach] == [NOV2]
