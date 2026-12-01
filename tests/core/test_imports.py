"""Shared import rules (core/imports.py): spec R2.3, R5.4, R5.8, R9.1."""

from datetime import UTC, date, datetime, time

import pytest
from pydantic import BaseModel

from arcadehub.core.imports import (
    ClockTime,
    CsvFormat,
    ImportRange,
    InvalidImportError,
    Money,
    OptionalCount,
    OptionalRate,
    Problem,
    UkDate,
    mentions,
    problem_lines,
    read_csv,
    uk_local_to_utc,
    validate_rows,
    without,
)


def test_r2_3_uk_local_time_to_utc_in_winter_and_summer() -> None:
    assert uk_local_to_utc(date(2026, 1, 10), time(14, 30)) == datetime(
        2026, 1, 10, 14, 30, tzinfo=UTC
    )
    assert uk_local_to_utc(date(2026, 7, 10), time(14, 30)) == datetime(
        2026, 7, 10, 13, 30, tzinfo=UTC
    )


def test_r2_3_the_repeated_hour_is_taken_as_the_first() -> None:
    # 25 Oct 2026: 01:30 happens in BST, then in GMT. The first is 00:30 UTC.
    assert uk_local_to_utc(date(2026, 10, 25), time(1, 30)) == datetime(
        2026, 10, 25, 0, 30, tzinfo=UTC
    )


def test_r2_3_a_time_in_the_skipped_hour_is_refused() -> None:
    with pytest.raises(ValueError, match="clocks went forward"):
        uk_local_to_utc(date(2026, 3, 29), time(1, 30))
    assert uk_local_to_utc(date(2026, 3, 29), time(2, 0)) == datetime(2026, 3, 29, 1, 0, tzinfo=UTC)


class _Row(BaseModel):
    amount: Money
    day: UkDate
    at: ClockTime
    count: OptionalCount
    rate: OptionalRate


def _check(**values: str) -> list[str]:
    from arcadehub.core.imports import CsvRecord

    base = {"amount": "1", "day": "2026-11-02", "at": "10:00", "count": "", "rate": ""}
    _, problems = validate_rows([CsvRecord(7, base | values)], _Row, file="Test file")
    return [p.line() for p in problems]


@pytest.mark.parametrize("amount", ["0", "12", "12.5", "-12.50", "1000000.00"])
def test_money_accepts_plain_decimals(amount: str) -> None:
    assert _check(amount=amount) == []


@pytest.mark.parametrize("amount", ["£12", "1,000", "12.345", "", " ", "1e3", "+5", ".5"])
def test_money_refuses_anything_else(amount: str) -> None:
    assert len(_check(amount=amount)) == 1


@pytest.mark.parametrize("day", ["2026-11-02", "02/11/2026"])
def test_dates_accept_iso_and_uk_order(day: str) -> None:
    from arcadehub.core.imports import CsvRecord

    values = {"amount": "1", "day": day, "at": "10:00", "count": "", "rate": ""}
    good, _ = validate_rows([CsvRecord(7, values)], _Row)
    assert good[0][1].day == date(2026, 11, 2)


@pytest.mark.parametrize("day", ["11/02/26", "2026-13-01", "31/02/2026", "2 Nov 2026"])
def test_dates_refuse_other_forms(day: str) -> None:
    assert len(_check(day=day)) == 1


def test_times_counts_and_rates() -> None:
    assert _check(at="09:05:07", count="-2", rate="5.5") == []
    assert _check(at="25:00") == ['Test file, row 7, column "at": not a real time.']
    assert _check(count="1.5") == ['Test file, row 7, column "count": not a whole number.']
    assert _check(rate="20%") == ['Test file, row 7, column "rate": not a rate like 20 or 5.5.']


def test_r5_4_a_problem_line_names_file_row_and_column_only() -> None:
    assert Problem("is empty.", file="Sales file", row=6, column="Net").line() == (
        'Sales file, row 6, column "Net": is empty.'
    )
    one_file = Problem("is empty.", row=6, column="amount")
    assert one_file.line() == 'Row 6, column "amount": is empty.'
    assert Problem("The file has no rows.").line() == "The file has no rows."


def test_r5_4_long_problem_lists_are_cut_and_say_so() -> None:
    problems = [Problem("is empty.", row=i, column="x") for i in range(2, 60)]
    out = problem_lines(problems, limit=3)
    assert out[-1] == "…and 55 more."
    assert len(out) == 4


def test_read_csv_skips_a_preamble_and_empty_rows() -> None:
    fmt = CsvFormat("Test", ("a", "b"), header_row=3)
    data = b"Report\n,,\na,b\n1,2\n,\n3,4\n"
    rows = read_csv(data, fmt)
    assert [(r.row, r.values) for r in rows] == [
        (4, {"a": "1", "b": "2"}),
        (6, {"a": "3", "b": "4"}),
    ]


def test_read_csv_names_the_other_format_when_files_are_swapped() -> None:
    mine, theirs = CsvFormat("Sales", ("a", "b")), CsvFormat("Sales Items", ("a", "c"))
    with pytest.raises(InvalidImportError) as e:
        read_csv(b"a,c\n1,2\n", mine, file="Sales file", other=[theirs])
    assert problem_lines(e.value.problems) == [
        "Sales file: looks like the Sales Items file, not the Sales file."
    ]


def test_r5_8_a_range_covers_whole_uk_days() -> None:
    rng = ImportRange(date(2026, 10, 24), date(2026, 10, 25))
    assert rng.days == 2
    assert not rng.covers(datetime(2026, 10, 23, 22, 59, tzinfo=UTC))  # 23:59 BST, 23 Oct
    assert rng.covers(datetime(2026, 10, 23, 23, 0, tzinfo=UTC))  # 00:00 BST, 24 Oct
    assert rng.covers(datetime(2026, 10, 25, 23, 59, tzinfo=UTC))  # 23:59 GMT, 25 Oct
    assert not rng.covers(datetime(2026, 10, 26, 0, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="after"):
        ImportRange(date(2026, 10, 25), date(2026, 10, 24))


def test_r9_1_without_drops_named_columns_and_mentions_ignores_case() -> None:
    assert without({"a": "1", "name": "x"}, ["name"]) == {"a": "1"}
    assert mentions("Birthday PARTY", "party")
    assert not mentions(None, "party")


def test_summary_lines_give_counts_and_dates_only() -> None:
    from arcadehub.core.imports import ImportResult, summary_lines

    one_day = ImportResult("beyonk", date(2026, 11, 2), date(2026, 11, 2), 1, 0, 0, 0)
    assert summary_lines(one_day) == [
        "Imported beyonk: 2026-11-02 to 2026-11-02 (1 day).",
        "Rows: 1 new, 0 unchanged, 0 replaced, 0 removed (no longer in the file).",
    ]
    trimmed = ImportResult("beyonk", date(2026, 6, 1), date(2026, 6, 30), 0, 0, 0, 0, trimmed=1500)
    assert summary_lines(trimmed)[-1] == "Trimmed: 1,500 rows outside the dates."


def test_failure_lines_count_every_problem() -> None:
    from arcadehub.core.imports import failure_lines

    assert failure_lines(['Row 3, column "type": is empty.'], 1) == [
        "Nothing imported: 1 problem.",
        'Row 3, column "type": is empty.',
    ]


def test_f3_values_the_database_couldnt_hold_are_refused_by_row_and_column() -> None:
    assert _check(amount="9999999999.99") == []
    assert _check(amount="10000000000") == [
        'Test file, row 7, column "amount": is too large an amount.'
    ]
    assert _check(count=str(2**31)) == ['Test file, row 7, column "count": is too large a number.']
    assert _check(rate="999.99") == []
    for rate in ("1000", "20.125"):
        assert _check(rate=rate) == ['Test file, row 7, column "rate": not a rate like 20 or 5.5.']


def test_f3_a_nul_character_rejects_the_file() -> None:
    with pytest.raises(InvalidImportError) as e:
        read_csv(b"a,b\n1,\x002\n", CsvFormat("Test", ("a", "b")))
    assert problem_lines(e.value.problems) == [
        "has a NUL character, so it isn't a CSV export. Save it as CSV UTF-8."
    ]


# --- booking references (spec O18) ----------------------------------------------------


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("[Beyonk] Synthetic Ticket (syn001)", "syn001"),
        ("[Beyonk] Party (Under 8s) (syn002)  ", "syn002"),
        ("[Beyonk] Synthetic Ticket ( syn003 )", "syn003"),
        ("[Beyonk] No reference", None),
        ("[Beyonk] Reference not at the end (syn004) here", None),
        ("[Beyonk] Empty ()", None),
        ("", None),
        (None, None),
    ],
)
def test_o18_the_booking_reference_is_the_bracketed_code_at_the_end(
    description: str | None, expected: str | None
) -> None:
    from arcadehub.core.imports import booking_reference_in

    assert booking_reference_in(description) == expected
