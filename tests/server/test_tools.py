"""catalogue and query end to end below HTTP, on the synthetic dataset as the read role."""

import psycopg
import pytest

from arcadehub.core.results import ToolCallError
from arcadehub.server.tools.catalogue import catalogue_result
from arcadehub.server.tools.query import query_result
from tests.support.result_text import parse_catalogue, parse_result
from tests.support.synthetic import TAKINGS_ROWS, seed


@pytest.fixture(scope="module", autouse=True)
def seeded(migrated_database_url: str) -> None:
    with psycopg.connect(migrated_database_url) as conn:
        seed(conn)


def test_catalogue_reports_the_synthetic_sources(reader_url: str) -> None:
    blocks = parse_catalogue(catalogue_result(reader_url))
    sources = {r[0]: r for r in blocks["sources"].data}
    assert sources["sumup"][1:5] == ["2026-11-01", "2026-11-23", "2026-11-24T09:12:00Z", "success"]
    assert sources["beyonk"][4] == "never"
    assert "sumup=2026-11-24T09:12:00Z" in blocks["sources"].fresh
    assert [
        "v_takings",
        "sumup takings cover business dates up to 2026-11-23. "
        "Later dates aren't in yet; they aren't zero.",
    ] in blocks["caveats"].data


def test_query_result_truncates_with_freshness_caveats_and_money(reader_url: str) -> None:
    text = query_result(
        reader_url,
        "SELECT business_date, sum(amount_net_gbp) AS net_gbp FROM v_takings GROUP BY 1 ORDER BY 1",
        max_rows=3,
    )
    lines = text.splitlines()
    assert lines[:2] == [
        "# rows=3 truncated=true total_rows=23",
        "# fresh: beyonk=never; beyonk_bookings=never; sumup=2026-11-24T09:12:00Z",
    ]
    assert lines[-4:] == [
        "business_date,net_gbp",
        "2026-11-01,10.00",
        "2026-11-02,10.00",
        "2026-11-03,10.00",
    ]
    assert (
        "# caveat: Bookings have no ex-VAT amount (amount_net_gbp is null), "
        "so compare till and bookings on amount_gross_gbp."
    ) in lines


def test_query_result_marks_free_text_untrusted(reader_url: str) -> None:
    text = query_result(reader_url, "SELECT content_id, caption FROM v_content ORDER BY 1")
    parsed = parse_result(text, free_text=["caption"])
    assert parsed.untrusted == ["caption"]
    assert parsed.fresh == "instagram_stories=never; meta_content=2026-11-29T05:04:11Z"
    assert parsed.data[2][1] == 'Two lines,\nwith a comma and "quotes"'


def test_query_over_a_view_with_no_source_is_fresh_none(reader_url: str) -> None:
    parsed = parse_result(query_result(reader_url, "SELECT count(*) FROM v_sync_runs"))
    assert (parsed.fresh, parsed.caveats, parsed.data) == ("none", [], [["2"]])


def test_query_whole_result_at_the_default_cap(reader_url: str) -> None:
    parsed = parse_result(query_result(reader_url, "SELECT * FROM v_takings"))
    assert (parsed.rows, parsed.truncated) == (TAKINGS_ROWS, False)


def test_rule_5_an_unknown_view_is_a_bad_request(reader_url: str) -> None:
    with pytest.raises(ToolCallError) as e:
        query_result(reader_url, "SELECT * FROM v_sales")
    assert e.value.line == "error: bad_request: v_sales isn't a view. Call catalogue for the list."
