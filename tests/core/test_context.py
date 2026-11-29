"""The context write tools' pure rules: spec R8.3, contract rules 11 and 12, agreed wording."""

from datetime import date

import pytest

from arcadehub.core.context import (
    PERIODS,
    Entry,
    Superseded,
    annotation_recorded,
    check_date_range,
    check_note,
    check_period,
    check_source_note,
    school_period_recorded,
    superseded_by,
)
from arcadehub.core.results import ToolCallError, format_confirmation
from tests.support.result_text import parse_result

D = date.fromisoformat


def _error(call: object) -> str:
    assert callable(call)
    with pytest.raises(ToolCallError) as info:
        call()
    return info.value.line


# --- rule 11: date ranges -------------------------------------------------------------


def test_rule11_a_single_day_and_exactly_three_years_are_allowed() -> None:
    check_date_range(D("2026-12-05"), D("2026-12-05"))
    check_date_range(D("2026-01-01"), D("2029-01-01"))
    check_date_range(D("2028-02-29"), D("2031-02-28"))


def test_rule11_date_from_after_date_to_is_a_bad_request() -> None:
    assert _error(lambda: check_date_range(D("2026-12-06"), D("2026-12-05"))) == (
        "error: bad_request: date_from 2026-12-06 is after date_to 2026-12-05. "
        "Swap or fix the dates."
    )


@pytest.mark.parametrize(
    ("date_from", "date_to"), [("2026-01-01", "2029-06-01"), ("2026-01-01", "2029-01-02")]
)
def test_rule11_a_range_over_three_years_is_a_bad_request(date_from: str, date_to: str) -> None:
    assert _error(lambda: check_date_range(D(date_from), D(date_to))) == (
        f"error: bad_request: the range {date_from}..{date_to} is over 3 years. "
        "Split it into shorter ranges."
    )


def test_rule11_three_years_from_29_february_ends_on_28_february() -> None:
    with pytest.raises(ToolCallError):
        check_date_range(D("2028-02-29"), D("2031-03-01"))


# --- rule 12: note, source note and period --------------------------------------------


def test_rule12_a_note_is_trimmed_and_kept_otherwise_as_written() -> None:
    assert check_note("  New claw machine by the door.\n") == "New claw machine by the door."
    assert check_note("a" * 500) == "a" * 500
    assert check_note("Two lines,\nkept as written") == "Two lines,\nkept as written"


@pytest.mark.parametrize("note", ["", "   ", "\n\t"])
def test_rule12_an_empty_note_is_a_bad_request(note: str) -> None:
    assert _error(lambda: check_note(note)) == (
        "error: bad_request: note is empty. Write the fact in 1 to 500 characters."
    )


def test_rule12_a_note_over_500_characters_is_a_bad_request() -> None:
    assert _error(lambda: check_note("é" * 612)) == (
        "error: bad_request: note is 612 characters; the limit is 500. Shorten it."
    )


def test_rule12_the_note_limit_counts_after_trimming() -> None:
    assert check_note(" " + "a" * 500 + " ") == "a" * 500


def test_rule12_a_source_note_is_1_to_200_characters() -> None:
    assert check_source_note(" HCC term dates 2026-27 ") == "HCC term dates 2026-27"
    assert _error(lambda: check_source_note(" ")) == (
        "error: bad_request: source_note is empty. "
        "Say where the dates came from in 1 to 200 characters."
    )
    assert _error(lambda: check_source_note("x" * 230)) == (
        "error: bad_request: source_note is 230 characters; the limit is 200. Shorten it."
    )


def test_rule12_the_four_periods_are_accepted() -> None:
    assert PERIODS == ("term", "half_term", "holiday", "inset")
    assert [check_period(p) for p in PERIODS] == list(PERIODS)


@pytest.mark.parametrize("period", ["halfterm", "unknown", "Term", ""])
def test_rule12_a_period_outside_the_list_is_a_bad_request(period: str) -> None:
    assert _error(lambda: check_period(period)) == (
        f"error: bad_request: period must be one of term, half_term, holiday, inset; "
        f"got '{period}'."
    )


@pytest.mark.parametrize(
    ("period", "shown"), [("it's", "it's"), ("half\nterm", "half\\nterm"), ("a\rb", "a\\rb")]
)
def test_rule12_a_bad_period_is_quoted_as_agreed_on_one_line(period: str, shown: str) -> None:
    assert _error(lambda: check_period(period)) == (
        f"error: bad_request: period must be one of term, half_term, holiday, inset; got '{shown}'."
    )


# --- R8.3: which earlier school-period entries a new one supersedes ---------------------


def _e(entry_id: int, date_from: str, date_to: str) -> Entry:
    return Entry(entry_id, D(date_from), D(date_to))


def test_r8_3_no_overlap_supersedes_nothing() -> None:
    new = _e(3, "2027-02-15", "2027-02-19")
    assert superseded_by(new, [_e(1, "2027-01-05", "2027-02-12")]) == []


def test_r8_3_an_entry_covered_by_the_new_one_is_superseded_in_full() -> None:
    new = _e(2, "2027-02-15", "2027-02-19")
    assert superseded_by(new, [_e(1, "2027-02-15", "2027-02-19")]) == [
        Superseded(1, True, D("2027-02-15"), D("2027-02-19"))
    ]


def test_r8_3_a_partial_overlap_gives_the_shared_dates() -> None:
    new = _e(2, "2027-02-15", "2027-02-16")
    assert superseded_by(new, [_e(1, "2027-01-05", "2027-02-19")]) == [
        Superseded(1, False, D("2027-02-15"), D("2027-02-16"))
    ]


def test_r8_3_latest_wins_so_an_already_superseded_entry_is_not_listed() -> None:
    # Entry 1 lost every date to entry 2 earlier, so the new entry takes over from 2 only.
    new = _e(3, "2027-02-15", "2027-02-19")
    earlier = [_e(1, "2027-02-15", "2027-02-19"), _e(2, "2027-02-15", "2027-02-19")]
    assert superseded_by(new, earlier) == [Superseded(2, True, D("2027-02-15"), D("2027-02-19"))]


def test_r8_3_in_full_counts_dates_other_later_entries_already_took() -> None:
    # Entry 1 still applied only on 2027-02-15..16 (entry 2 took the rest), and the new
    # entry covers those dates, so entry 1 no longer applies anywhere: in full.
    new = _e(3, "2027-02-15", "2027-02-16")
    earlier = [_e(1, "2027-02-15", "2027-02-19"), _e(2, "2027-02-17", "2027-02-19")]
    assert superseded_by(new, earlier) == [Superseded(1, True, D("2027-02-15"), D("2027-02-16"))]


def test_r8_3_several_entries_are_listed_in_id_order() -> None:
    new = _e(9, "2027-02-14", "2027-02-20")
    earlier = [_e(5, "2027-02-19", "2027-02-26"), _e(3, "2027-02-15", "2027-02-19")]
    assert superseded_by(new, earlier) == [
        Superseded(3, True, D("2027-02-15"), D("2027-02-19")),
        Superseded(5, False, D("2027-02-19"), D("2027-02-20")),
    ]


def test_r8_3_earlier_entries_must_have_lower_ids() -> None:
    with pytest.raises(ValueError, match="lower IDs"):
        superseded_by(_e(2, "2027-02-15", "2027-02-19"), [_e(2, "2027-02-15", "2027-02-19")])


# --- confirmations (agreed wording) -------------------------------------------------------


def test_annotation_confirmation_is_the_agreed_line() -> None:
    text = format_confirmation(annotation_recorded(12, D("2026-12-05"), D("2026-12-05")))
    assert text == (
        "# rows=0 truncated=false\n"
        "# fresh: none\n"
        "ok: annotation 12 recorded for 2026-12-05..2026-12-05\n"
    )


def test_school_period_confirmation_lists_what_it_supersedes() -> None:
    supersedes = [
        Superseded(3, True, D("2027-02-15"), D("2027-02-19")),
        Superseded(5, False, D("2027-02-15"), D("2027-02-16")),
    ]
    line = school_period_recorded(7, D("2027-02-15"), D("2027-02-19"), "half_term", supersedes)
    assert line == (
        "ok: school period 7 recorded for 2027-02-15..2027-02-19 as half_term; "
        "supersedes entry 3 in full, entry 5 on 2027-02-15..2027-02-16"
    )


def test_school_period_confirmation_without_overlaps() -> None:
    line = school_period_recorded(1, D("2027-02-15"), D("2027-02-19"), "half_term", [])
    assert line == (
        "ok: school period 1 recorded for 2027-02-15..2027-02-19 as half_term; "
        "supersedes no earlier entry"
    )


def test_rule2_a_confirmation_has_the_header_lines_and_no_rows() -> None:
    parsed = parse_result(format_confirmation("ok: annotation 1 recorded for x..y"))
    assert (parsed.rows, parsed.truncated, parsed.fresh) == (0, False, "none")


@pytest.mark.parametrize(
    ("line", "message"),
    [("annotation 1 recorded", "starts with 'ok: '"), ("ok: two\nlines", "one line")],
)
def test_a_confirmation_is_one_ok_line(line: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        format_confirmation(line)
