"""Beyonk transactions export: docs/beyonk-export-format.md validation rules 1-10.

Each rule has a passing case (the synthetic fixture, or a variant) and a failing one.
Failures must never quote a value from the file (spec R5.4).
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from arcadehub.core.imports import ImportRange, InvalidImportError, problem_lines
from arcadehub.sources.beyonk_csv.parse import FORMAT, PERSONAL, parse

FIXTURE = (Path(__file__).parents[1] / "fixtures" / "beyonk" / "transactions.csv").read_bytes()
WEEK = ImportRange(date(2026, 11, 2), date(2026, 11, 8))


def lines(data: bytes, rng: ImportRange = WEEK) -> list[str]:
    with pytest.raises(InvalidImportError) as e:
        parse(data, rng)
    return problem_lines(e.value.problems)


def edit(row: int, column: str, value: str, data: bytes = FIXTURE) -> bytes:
    """The fixture with one cell changed. Row is the spreadsheet row (header is 1)."""
    import csv
    import io

    records = list(csv.reader(io.StringIO(data.decode())))
    records[row - 1][records[0].index(column)] = value
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(records)
    return out.getvalue().encode()


def test_the_fixture_parses_into_takings() -> None:
    parsed = parse(FIXTURE, WEEK)
    assert parsed.source == "beyonk"
    assert [t.transaction_id for t in parsed.takings] == [
        "ch_SYNTH0001",
        "ch_SYNTH0002",
        "re_SYNTH0003",
        "re_SYNTH0004",
        "ch_SYNTH0005",
    ]
    first = parsed.takings[0]
    assert first.kind == "sale"
    assert first.sold_at == datetime(2026, 11, 2, 10, 15, tzinfo=UTC)
    assert first.business_date == date(2026, 11, 2)
    assert first.amount_gross_gbp == Decimal("25")
    assert first.fees_gbp == Decimal("1.68")
    assert first.item_name == "[Beyonk] Synthetic Ticket (syn001)"
    assert first.extra["net_revenue"] == "23.32"
    assert first.extra["payout_id"] == "po_SYNTH01"


def test_r3_4_bookings_have_gross_and_fees_and_no_net() -> None:
    for t in parse(FIXTURE, WEEK).takings:
        assert t.amount_net_gbp is None
        assert t.amount_gross_gbp is not None


def test_r5_7_a_refund_is_its_own_negative_row_dated_by_itself() -> None:
    refund = parse(FIXTURE, WEEK).takings[2]
    assert refund.kind == "refund"
    assert refund.amount_gross_gbp == Decimal("-25")
    assert refund.business_date == date(2026, 11, 4)
    assert refund.refunds == "ch_SYNTH0001"
    # The charge it refunds is in the file, so its date is known now.
    assert refund.original_business_date == date(2026, 11, 2)


def test_r5_7_a_refund_of_an_earlier_charge_waits_for_the_store() -> None:
    refund = parse(FIXTURE, WEEK).takings[3]
    assert refund.refunds == "ch_SYNTH0099"
    assert refund.original_business_date is None


def test_r2_5_a_booking_bought_after_midnight_is_that_days_sale() -> None:
    assert parse(FIXTURE, WEEK).takings[1].business_date == date(2026, 11, 3)


def test_r2_1_created_utc_is_converted_to_the_uk_date_in_summer() -> None:
    data = edit(2, "created_utc", "2026-07-01T23:30:00Z")  # 00:30 BST on 2 July
    parsed = parse(data, ImportRange(date(2026, 7, 1), date(2026, 11, 8)))
    assert parsed.takings[0].business_date == date(2026, 7, 2)


def test_r9_1_personal_columns_are_dropped_from_the_raw_copy() -> None:
    (raw,) = parse(FIXTURE, WEEK).raw
    assert len(raw.rows) == 5
    for row in raw.rows:
        assert not set(PERSONAL) & set(row)
    # Empty cells aren't kept; everything else is.
    assert set(raw.rows[0]) == set(FORMAT.columns) - set(PERSONAL) - {"source_transaction_id"}
    flat = repr(raw.rows)
    assert "example.com" not in flat
    assert "Test Person" not in flat


# --- rule 1: the header ----------------------------------------------------------------


def test_rule_1_a_byte_order_mark_and_any_column_order_are_accepted() -> None:
    import csv
    import io

    records = list(csv.reader(io.StringIO(FIXTURE.decode())))
    swapped = [[r[1], r[0], *r[2:]] for r in records]
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(swapped)
    assert len(parse(b"\xef\xbb\xbf" + out.getvalue().encode(), WEEK).takings) == 5


def test_rule_1_a_missing_or_extra_column_rejects_the_file_without_quoting_it() -> None:
    data = FIXTURE.replace(b'"net_revenue"', b'"Secret Value"', 1)
    assert lines(data) == [
        'its columns don\'t match the Beyonk transactions format: missing "net_revenue"; '
        "1 unexpected column."
    ]


def test_rule_1_a_repeated_column_is_named() -> None:
    data = FIXTURE.replace(b'"payout_arrival"', b'"payout_arrival","payout_id"', 1)
    assert lines(data) == [
        'its columns don\'t match the Beyonk transactions format: repeated "payout_id".'
    ]


def test_rule_1_a_file_that_isnt_utf8_is_rejected() -> None:
    assert lines(FIXTURE.replace(b"Test Person", "Tést".encode("cp1252"), 1)) == [
        "isn't UTF-8 text. Save it as CSV UTF-8."
    ]


def test_rule_1_a_row_with_more_values_than_columns_is_rejected() -> None:
    data = FIXTURE.replace(b'"po_SYNTH01","2026-11-09"', b'"po_SYNTH01","2026-11-09","x"', 1)
    assert lines(data) == ["Row 2: has more values than the header has columns."]


# --- rule 2: at least one row -----------------------------------------------------------


def test_rule_2_a_file_with_only_a_header_is_rejected() -> None:
    header = FIXTURE.split(b"\n", 1)[0] + b"\n,,,\n"
    assert lines(header) == ["The file has no rows."]


# --- rules 3-9: values -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "column", "value", "expected"),
    [
        (2, "type", "payout", 'Row 2, column "type": isn\'t charge or refund.'),
        (3, "transaction_id", "ch_SYNTH0001", 'Row 3, column "transaction_id": is repeated.'),
        (3, "transaction_id", "", 'Row 3, column "transaction_id": is empty.'),
        (
            2,
            "created_utc",
            "02/11/2026 10:15",
            'Row 2, column "created_utc": not a UTC time like 2026-11-02T10:15:00Z.',
        ),
        (
            2,
            "created_utc",
            "2026-02-30T10:15:00Z",
            'Row 2, column "created_utc": not a real date and time.',
        ),
        (2, "currency", "eur", 'Row 2, column "currency": isn\'t gbp. Only GBP is supported.'),
        (
            2,
            "amount",
            "£25.00",
            'Row 2, column "amount": not an amount like 12.50 '
            "(at most 2 decimal places, no £ or commas).",
        ),
        (
            2,
            "gross_fees",
            "1.685",
            'Row 2, column "gross_fees": not an amount like 12.50 '
            "(at most 2 decimal places, no £ or commas).",
        ),
        (2, "amount", "-25", 'Row 2, column "amount": is negative on a charge.'),
        (4, "amount", "25", 'Row 4, column "amount": is positive on a refund.'),
        (
            4,
            "source_transaction_id",
            "",
            'Row 4, column "source_transaction_id": is empty on a refund.',
        ),
    ],
)
def test_rules_3_to_9_a_bad_value_imports_nothing_and_names_row_and_column(
    row: int, column: str, value: str, expected: str
) -> None:
    assert lines(edit(row, column, value)) == [expected]


def test_rules_3_to_9_upper_case_gbp_and_empty_optional_money_pass() -> None:
    refund = parse(FIXTURE, WEEK).takings[3]  # GBP, and empty fees
    assert refund.fees_gbp is None


def test_r5_4_every_problem_is_listed_in_row_order() -> None:
    data = edit(4, "amount", "x", edit(2, "currency", "usd"))
    assert lines(data) == [
        'Row 2, column "currency": isn\'t gbp. Only GBP is supported.',
        'Row 4, column "amount": not an amount like 12.50 '
        "(at most 2 decimal places, no £ or commas).",
    ]


def test_r5_4_problems_never_quote_a_value() -> None:
    data = edit(2, "amount", "SECRET-123", edit(3, "created_utc", "SECRET-456"))
    for line in lines(data):
        assert "SECRET" not in line


# --- rule 10: the range ------------------------------------------------------------------


def test_rule_10_a_row_outside_the_range_rejects_the_file() -> None:
    assert lines(FIXTURE, ImportRange(date(2026, 11, 3), date(2026, 11, 8))) == [
        'Row 2, column "created_utc": is outside 2026-11-03 to 2026-11-08. '
        "Check --from and --to, or add --trim to drop such rows."
    ]


def test_rule_10_trim_drops_rows_outside_and_counts_them() -> None:
    parsed = parse(FIXTURE, ImportRange(date(2026, 11, 3), date(2026, 11, 7), trim=True))
    assert parsed.trimmed == 2
    assert [t.transaction_id for t in parsed.takings] == [
        "ch_SYNTH0002",
        "re_SYNTH0003",
        "re_SYNTH0004",
    ]
    # The refunded charge was trimmed, so its date isn't known from this file.
    assert parsed.takings[1].original_business_date is None


def test_rule_10_the_last_second_of_the_last_day_is_inside() -> None:
    assert parse(FIXTURE, WEEK).takings[-1].sold_at == datetime(2026, 11, 8, 23, 59, 59, tzinfo=UTC)


def test_rule_10_trimmed_rows_arent_checked() -> None:
    # A long export imported a month at a time: rows outside the month are dropped
    # before they're checked, so a problem there doesn't block this month.
    data = edit(2, "amount", "not money")  # 2 November, outside the range below
    parsed = parse(data, ImportRange(date(2026, 11, 3), date(2026, 11, 8), trim=True))
    assert parsed.trimmed == 1
    assert len(parsed.takings) == 4


def test_o18_each_row_keeps_its_booking_reference_and_a_refund_carries_its_charges() -> None:
    refs = {t.transaction_id: t.booking_reference for t in parse(FIXTURE, WEEK).takings}
    assert refs == {
        "ch_SYNTH0001": "syn001",
        "ch_SYNTH0002": "syn002",
        "re_SYNTH0003": "syn001",
        "re_SYNTH0004": "syn001",
        "ch_SYNTH0005": "syn003",
    }
    unreferenced = parse(edit(2, "description", "[Beyonk] No reference"), WEEK).takings[0]
    assert unreferenced.booking_reference is None
