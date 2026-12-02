"""catalogue's text and query's freshness and caveats, from synthetic source statuses."""

from datetime import UTC, date, datetime

from arcadehub.catalogue.caveats import FIXED_CAVEATS
from arcadehub.catalogue.report import catalogue_text, query_context
from arcadehub.catalogue.status import AccountZone, SourceStatus
from arcadehub.catalogue.views import VIEWS
from tests.support.result_text import parse_catalogue, parse_result

SYNCED = datetime(2026, 11, 29, 5, 4, 11, tzinfo=UTC)


def status(
    source: str,
    kind: str = "api",
    *,
    last: str | None = None,
    covered: tuple[date, date] | None = None,
    error: tuple[str | None, str | None] = (None, None),
) -> SourceStatus:
    return SourceStatus(
        source=source,
        platform="meta",
        kind=kind,
        description=f"Synthetic {source} feed.",
        coverage_from=covered[0] if covered else None,
        coverage_to=covered[1] if covered else None,
        last_success_at=SYNCED if covered else None,
        last_status=last,
        last_error_type=error[0],
        last_error_summary=error[1],
    )


STATUSES = [
    status("meta_ads", last="success", covered=(date(2026, 1, 1), date(2026, 11, 28))),
    status(
        "meta_page",
        last="failed",
        covered=(date(2026, 1, 1), date(2026, 11, 20)),
        error=("auth_expired", "The Page token has expired. Reconnect it."),
    ),
    status("sumup", "import", last="success", covered=(date(2026, 6, 1), date(2026, 11, 23))),
    status("beyonk", "import"),
]
ZONES = [
    AccountZone("meta_ads", "act_000000001", "America/Los_Angeles"),
    AccountZone("meta_page", "100000000000001", "Europe/London"),
    AccountZone("instagram", "17800000000000001", None),
]


def test_catalogue_has_three_named_sections_each_in_the_result_format() -> None:
    blocks = parse_catalogue(catalogue_text(STATUSES, ZONES))
    assert list(blocks) == ["views", "sources", "caveats"]
    assert blocks["views"].header == ["view", "column", "type", "unit", "grain", "definition"]
    assert blocks["sources"].header == [
        "source",
        "coverage_from",
        "coverage_to",
        "last_success_at",
        "last_status",
        "notes",
    ]
    assert blocks["caveats"].header == ["scope", "caveat"]
    assert not any(b.truncated for b in blocks.values())


def test_the_section_line_comes_straight_after_fresh() -> None:
    lines = catalogue_text(STATUSES, ZONES).split("\n")
    assert lines[:3] == ["# rows=205 truncated=false", "# fresh: none", "# section: views"]


def test_views_section_lists_every_view_column_with_its_grain_and_definition() -> None:
    views = parse_catalogue(catalogue_text(STATUSES, ZONES))["views"]
    assert views.rows == sum(len(v.columns) for v in VIEWS)
    row = next(r for r in views.data if r[:2] == ["v_takings", "amount_net_gbp"])
    assert row[2:5] == ["numeric(12,2)", "GBP ex-VAT", "transaction"]
    assert row[5].startswith("Amount excluding VAT")


def test_sources_section_reports_coverage_status_and_failures() -> None:
    sources = parse_catalogue(catalogue_text(STATUSES, ZONES))["sources"]
    by_source = {r[0]: r for r in sources.data}
    assert by_source["meta_ads"] == [
        "meta_ads",
        "2026-01-01",
        "2026-11-28",
        "2026-11-29T05:04:11Z",
        "success",
        "Synthetic meta_ads feed.",
    ]
    assert by_source["meta_page"][4] == "failed"
    assert by_source["meta_page"][5] == (
        "Synthetic meta_page feed. Last run failed (auth_expired): "
        "The Page token has expired. Reconnect it."
    )
    assert by_source["beyonk"][1:5] == ["", "", "", "never"]
    assert sources.fresh == (
        "meta_ads=2026-11-29T05:04:11Z; meta_page=2026-11-29T05:04:11Z; "
        "sumup=2026-11-29T05:04:11Z; beyonk=never"
    )


def test_a_failure_without_a_code_or_summary_still_reads_as_a_sentence() -> None:
    bare = status("meta_ads", last="failed", error=(None, None))
    sources = parse_catalogue(catalogue_text([bare], []))["sources"]
    assert sources.data[0][5] == "Synthetic meta_ads feed. Last run failed (unknown)."


def test_caveats_section_has_the_fixed_caveats_then_the_data_driven_ones() -> None:
    caveats = parse_catalogue(catalogue_text(STATUSES, ZONES))["caveats"]
    fixed = [[c.scope, c.text] for c in FIXED_CAVEATS]
    assert caveats.data[: len(fixed)] == fixed
    assert caveats.data[len(fixed) :] == [
        [
            "v_takings",
            "sumup takings cover business dates up to 2026-11-23. "
            "Later dates aren't in yet; they aren't zero.",
        ],
        [
            "v_takings_items",
            "sumup takings cover business dates up to 2026-11-23. "
            "Later dates aren't in yet; they aren't zero.",
        ],
        ["v_takings", "beyonk has no imports yet."],
        [
            "all",
            "meta_ads account act_000000001 reports in America/Los_Angeles, not Europe/London, "
            "so its days don't line up with business dates.",
        ],
    ]


def test_r2_2_an_account_in_london_or_with_no_zone_gets_no_caveat() -> None:
    caveats = parse_catalogue(catalogue_text(STATUSES, ZONES[1:]))["caveats"]
    assert not any("reports in" in row[1] for row in caveats.data)


def test_r2_2_the_time_zone_caveat_reaches_queries_over_source_data_only() -> None:
    note = (
        "meta_ads account act_000000001 reports in America/Los_Angeles, not Europe/London, "
        "so its days don't line up with business dates."
    )
    for view in ("v_marketing_daily", "v_organic_daily", "v_content", "v_accounts"):
        assert note in query_context({view}, STATUSES, ZONES)[1], view
    assert note not in query_context({"v_sync_runs"}, STATUSES, ZONES)[1]


def test_query_context_reports_the_sources_and_caveats_of_the_views_used() -> None:
    fresh, caveats = query_context({"v_takings"}, STATUSES, ZONES)
    assert [f.source for f in fresh] == ["sumup", "beyonk"]
    assert (
        "Bookings have no ex-VAT amount (amount_net_gbp is null), "
        "so compare till and bookings on amount_gross_gbp."
    ) in caveats
    assert (
        "session_at and session_date come from Beyonk's bookings export: they're null for a "
        "booking payment whose booking isn't imported yet, and for till sales."
    ) in caveats
    assert not any("no session dates yet" in c for c in caveats)
    assert "beyonk has no imports yet." in caveats
    assert not any("Reach" in c for c in caveats)


def test_query_context_over_no_source_view_is_fresh_none_with_no_caveats() -> None:
    assert query_context({"v_sources"}, STATUSES, ZONES) == ([], [])
    assert query_context(set(), STATUSES, ZONES) == ([], [])


def test_query_context_never_repeats_a_caveat() -> None:
    _, caveats = query_context({"v_content", "v_content_snapshots"}, STATUSES, ZONES)
    assert len(caveats) == len(set(caveats))


def test_a_query_context_result_parses() -> None:
    from arcadehub.core.results import format_result

    fresh, caveats = query_context({"v_marketing_daily"}, STATUSES, ZONES)
    parsed = parse_result(format_result(["n"], [[1]], fresh=fresh, caveats=caveats))
    assert parsed.fresh == "meta_ads=2026-11-29T05:04:11Z"
    assert parsed.caveats == [
        "Null means the platform didn't give the metric, not zero. "
        "Metrics named in below_threshold were withheld by Meta for small counts.",
        "spend_gbp and amount_net_gbp are ex-VAT; amount_gross_gbp and fees_gbp are inc-VAT; "
        "vat_gbp is the VAT itself; conversion_value_gbp is as reported. "
        "Say so before adding or comparing net and gross figures.",
        "meta_ads conversions for the last 28 days may still change.",
        "meta_ads account act_000000001 reports in America/Los_Angeles, not Europe/London, "
        "so its days don't line up with business dates.",
    ]


def test_r7_5_caveats_scoped_all_reach_every_query_over_source_data() -> None:
    all_scoped = [c.text for c in FIXED_CAVEATS if c.scope == "all"]
    for view in ("v_takings", "v_content", "v_calendar", "v_accounts"):
        _, caveats = query_context({view}, STATUSES, ZONES)
        assert all(text in caveats for text in all_scoped), view


def test_r3_4_takings_items_carry_their_own_caveat_and_only_the_till_is_fresh() -> None:
    fresh, caveats = query_context({"v_takings_items"}, STATUSES, ZONES)
    assert [f.source for f in fresh] == ["sumup"]
    assert (
        "Only till sales have lines. A booking's tickets and add-ons are in v_booking_items."
    ) in caveats


def test_r5_10_takings_items_carry_the_till_coverage_caveat() -> None:
    _, caveats = query_context({"v_takings_items"}, STATUSES, ZONES)
    assert any(c.startswith("sumup takings cover business dates up to") for c in caveats)
    assert not any(c.startswith("beyonk") for c in caveats)


R5_6_CAVEAT = (
    "A booking can be paid on Beyonk, at the till (as MISC or a party product, such as a "
    "deposit or balance), or partly on each, so its full value can be in either source or "
    "split across both. No payment counted in both has been found. "
    "Report the two separately."
)


def test_r5_6_a_query_over_takings_carries_the_split_booking_caveat() -> None:
    _, caveats = query_context({"v_takings"}, STATUSES, ZONES)
    assert R5_6_CAVEAT in caveats
    assert not any("count them twice" in c for c in caveats)


def test_r5_6_the_split_booking_caveat_is_scoped_to_v_takings_only() -> None:
    scopes = [c.scope for c in FIXED_CAVEATS if c.text == R5_6_CAVEAT]
    assert scopes == ["v_takings"]


BOOKINGS = status(
    "beyonk_bookings", "import", last="success", covered=(date(2026, 11, 2), date(2026, 11, 8))
)


def test_r5_10_bookings_coverage_goes_on_the_booking_views_only() -> None:
    note = (
        "beyonk_bookings covers bookings made up to 2026-11-08. Later bookings aren't in yet: "
        "sessions after 2026-11-08 may have more bookings than shown."
    )
    statuses = [*STATUSES, BOOKINGS]
    for view in ("v_bookings", "v_booking_items"):
        fresh, caveats = query_context({view}, statuses, ZONES)
        assert [f.source for f in fresh] == ["beyonk_bookings"], view
        assert note in caveats, view
    _, caveats = query_context({"v_takings"}, statuses, ZONES)
    assert note not in caveats
    assert not any(c.startswith("beyonk_bookings takings") for c in caveats)


def test_r5_10_bookings_with_no_import_say_so() -> None:
    never = status("beyonk_bookings", "import")
    _, caveats = query_context({"v_bookings"}, [never], ZONES)
    assert "beyonk_bookings has no imports yet." in caveats


def test_v_takings_reports_the_bookings_export_freshness_for_its_session_dates() -> None:
    fresh, _ = query_context({"v_takings"}, [*STATUSES, BOOKINGS], ZONES)
    assert [f.source for f in fresh] == ["sumup", "beyonk", "beyonk_bookings"]


def test_r5_3_and_r5_7_booking_queries_carry_the_date_and_cancellation_caveats() -> None:
    _, caveats = query_context({"v_bookings"}, [BOOKINGS], ZONES)
    assert (
        "Group bookings by session_date for when visits happen, or by business_date for when "
        "they were made, and say which."
    ) in caveats
    assert (
        "Cancelled bookings are kept, with cancelled true. Leave them out when counting visits "
        "or people."
    ) in caveats
    assert any(c.startswith("Bookings aren't takings") for c in caveats)


def test_r2_2_a_meta_organic_account_in_metas_time_zone_gets_the_caveat() -> None:
    from arcadehub.core.metric_mapping import META_TIME_ZONE

    zones = [AccountZone("instagram", "222", META_TIME_ZONE)]
    caveats = query_context({"v_organic_daily"}, STATUSES, zones)[1]
    note = "instagram account 222 reports in America/Los_Angeles"
    assert any(c.startswith(note) for c in caveats)


def test_organic_queries_say_views_include_ads_and_instagram_has_no_profile_visits() -> None:
    caveats = query_context({"v_organic_daily"}, STATUSES, ZONES)[1]
    assert any("include ads" in c and "views_from_ads" in c for c in caveats)
    assert any("profile_visits is always null" in c for c in caveats)
    assert any("backfilled days have none" in c for c in caveats)
    assert not any("include ads" in c for c in query_context({"v_takings"}, STATUSES, ZONES)[1])


def test_r4_1_reach_queries_say_to_pick_one_period_length() -> None:
    caveats = query_context({"v_reach_period"}, STATUSES, ZONES)[1]
    assert any("pick one period length" in c for c in caveats)


def test_organic_queries_say_follows_are_new_follows_and_where_unfollows_are() -> None:
    caveats = query_context({"v_organic_daily"}, STATUSES, ZONES)[1]
    assert any(
        c.startswith("On both platforms, follows counts new follows only") and "(unfollows)" in c
        for c in caveats
    )
