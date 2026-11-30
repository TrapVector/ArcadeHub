"""Sync-failure issue text: spec R10.1, R10.2 and the wording Jeff agreed (2026-11-30)."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from arcadehub.core.sync_issue import (
    FAILED_AGAIN_MARKER,
    RECOVERED_MARKER,
    IssueFacts,
    failed_again_comment,
    issue_body,
    issue_title,
    marker,
    needs_recovery_comment,
    parse_marker,
    recovered_comment,
)

AT = datetime(2026, 11, 30, 5, 0, 7, tzinfo=UTC)
FACTS = IssueFacts("bank_holidays", "fetch_failed", date(2019, 1, 1), date(2028, 12, 31), 1234, AT)


def test_r10_1_title_names_source_and_error_type() -> None:
    assert issue_title(FACTS) == "Sync failure: bank_holidays, fetch_failed"


def test_r10_2_body_is_the_agreed_wording() -> None:
    assert issue_body(FACTS) == (
        "🤖 ArcadeHub sync job: a scheduled sync run failed.\n"
        "\n"
        "- Source: bank_holidays\n"
        "- Error type: fetch_failed\n"
        "- Business dates: 2019-01-01 to 2028-12-31\n"
        "- Run: 1234\n"
        "- Time: 2026-11-30 05:00 UTC\n"
        "\n"
        "The error summary is in sync_log (ask Claude to check `catalogue` or `v_sync_runs`).\n"
        "This issue holds no data (spec R10.2). The job comments here if it fails again,\n"
        "and when the source recovers. Close it once you're happy.\n"
        "\n"
        "<!-- arcadehub-sync-failure source=bank_holidays error_type=fetch_failed -->\n"
    )


def test_body_says_when_dates_or_run_were_not_recorded() -> None:
    facts = IssueFacts("bank_holidays", "database_error", None, None, None, AT)
    body = issue_body(facts)
    assert "- Business dates: none recorded\n" in body
    assert "- Run: not recorded\n" in body


def test_time_is_shown_in_utc() -> None:
    bst = timezone(timedelta(hours=1))
    at = datetime(2026, 7, 1, 6, 0, tzinfo=bst)
    facts = IssueFacts("bank_holidays", "unexpected", None, None, 1, at)
    assert "- Time: 2026-07-01 05:00 UTC\n" in issue_body(facts)


@pytest.mark.parametrize(
    "bad",
    ["Fetch failed", "fetch-failed", "", "x" * 41, "token=abc", "£12.50", "fetch_failed\nmore"],
)
def test_r10_2_source_and_error_type_must_be_short_codes(bad: str) -> None:
    with pytest.raises(ValueError, match="short lowercase code"):
        IssueFacts("bank_holidays", bad, None, None, 1, AT)
    with pytest.raises(ValueError, match="short lowercase code"):
        IssueFacts(bad, "fetch_failed", None, None, 1, AT)


def test_r10_2_the_facts_have_no_field_for_a_summary_or_payload() -> None:
    assert set(IssueFacts.__dataclass_fields__) == {
        "source",
        "error_type",
        "date_from",
        "date_to",
        "run_id",
        "at",
    }


def test_half_a_date_range_is_refused() -> None:
    with pytest.raises(ValueError, match="both"):
        IssueFacts("bank_holidays", "unexpected", date(2026, 1, 1), None, 1, AT)


def test_a_naive_time_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        IssueFacts("bank_holidays", "unexpected", None, None, 1, datetime(2026, 1, 1))  # noqa: DTZ001


def test_marker_round_trips() -> None:
    body = issue_body(FACTS)
    assert parse_marker(body) == ("bank_holidays", "fetch_failed")
    assert marker("instagram", "auth_expired") in issue_body(
        IssueFacts("instagram", "auth_expired", None, None, 2, AT)
    )


@pytest.mark.parametrize("body", [None, "", "Sync failure: bank_holidays, fetch_failed"])
def test_an_issue_without_the_marker_is_not_the_jobs(body: str | None) -> None:
    assert parse_marker(body) is None


def test_r10_1_repeat_comment_wording() -> None:
    later = IssueFacts(
        "bank_holidays",
        "fetch_failed",
        date(2019, 1, 1),
        date(2028, 12, 31),
        1240,
        datetime(2026, 12, 1, 5, 0, tzinfo=UTC),
    )
    assert failed_again_comment(later) == (
        "🤖 ArcadeHub sync job: failed again. Run 1240, 2026-12-01 05:00 UTC, "
        "business dates 2019-01-01 to 2028-12-31.\n\n" + FAILED_AGAIN_MARKER + "\n"
    )


def test_r10_1_recovery_comment_wording() -> None:
    assert recovered_comment(1241, datetime(2026, 12, 2, 5, 0, tzinfo=UTC)) == (
        "🤖 ArcadeHub sync job: recovered. Run 1241 succeeded at 2026-12-02 05:00 UTC. "
        "Close this issue when you're happy.\n\n" + RECOVERED_MARKER + "\n"
    )


def test_r10_1_recovery_is_commented_once_until_it_fails_again() -> None:
    again = failed_again_comment(FACTS)
    recovered = recovered_comment(1, AT)
    assert needs_recovery_comment([])
    assert needs_recovery_comment(["Jeff: looking at it"])
    assert not needs_recovery_comment([recovered])
    assert not needs_recovery_comment([recovered, "Jeff: thanks"])
    assert needs_recovery_comment([recovered, again])
    assert not needs_recovery_comment([again, recovered])
