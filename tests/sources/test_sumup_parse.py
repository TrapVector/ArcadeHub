"""SumUp Sales and Sales Items CSVs: docs/sumup-export-format.md validation rules 1-8.

Each rule has a passing case (the synthetic fixtures, or a variant) and a failing one.
Failures must never quote a value from the files (spec R5.4).
"""

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from arcadehub.core.imports import ImportRange, InvalidImportError, problem_lines
from arcadehub.sources.sumup_csv.parse import ITEMS_PERSONAL, SALES_PERSONAL, parse

FIXTURES = Path(__file__).parents[1] / "fixtures" / "sumup"
SALES = (FIXTURES / "sales.csv").read_bytes()
ITEMS = (FIXTURES / "items.csv").read_bytes()
WEEK = ImportRange(date(2026, 11, 2), date(2026, 11, 8))


def lines(sales: bytes = SALES, items: bytes = ITEMS, rng: ImportRange = WEEK) -> list[str]:
    with pytest.raises(InvalidImportError) as e:
        parse(sales, items, rng)
    return problem_lines(e.value.problems)


def edit(data: bytes, row: int, column: str, value: str) -> bytes:
    """One cell changed. Row is the spreadsheet row (the header is row 5)."""
    text = data.decode("utf-8-sig")
    records = list(csv.reader(io.StringIO(text, newline="")))
    records[row - 1][records[4].index(column)] = value
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(records)
    return out.getvalue().encode()


def test_the_fixtures_parse_into_sales_and_lines() -> None:
    parsed = parse(SALES, ITEMS, WEEK)
    assert parsed.source == "sumup"
    assert [t.transaction_id for t in parsed.takings] == ["s-0001", "s-0002", "s-0003", "s-0005"]
    first = parsed.takings[0]
    assert first.kind == "sale"
    assert first.sold_at == datetime(2026, 11, 2, 14, 30, tzinfo=UTC)
    assert first.amount_net_gbp == Decimal("10.00")
    assert first.amount_gross_gbp == Decimal("12.00")
    assert first.quantity == 2
    assert first.item_name is None
    assert first.fees_gbp is None
    assert first.extra["VAT"] == "2.00"
    assert first.extra["Receipt No"] == "1001"
    assert [(ln.transaction_id, ln.line_no) for ln in parsed.lines] == [
        ("s-0001", 1),
        ("s-0001", 2),
        ("s-0002", 1),
        ("s-0003", 1),
        ("s-0005", 1),
    ]
    card = parsed.lines[1]
    assert card.item_name == "Synthetic game card"
    assert card.category == "Cards"
    assert card.vat_rate == Decimal("20")
    assert (card.amount_net_gbp, card.vat_gbp, card.amount_gross_gbp) == (
        Decimal("5.00"),
        Decimal("1.00"),
        Decimal("6.00"),
    )


def test_r3_4_till_net_is_ex_vat_and_total_is_gross() -> None:
    for t in parse(SALES, ITEMS, WEEK).takings:
        assert t.amount_net_gbp is not None
        assert t.amount_gross_gbp is not None


def test_r2_5_a_uk_date_and_an_after_midnight_sale_keep_their_own_date() -> None:
    early = parse(SALES, ITEMS, WEEK).takings[1]
    assert early.sold_at == datetime(2026, 11, 3, 0, 30, tzinfo=UTC)
    assert early.business_date == date(2026, 11, 3)


def test_r2_3_summer_times_are_bst() -> None:
    sales = edit(SALES, 6, "Sale Date", "2026-07-02")
    parsed = parse(sales, ITEMS, ImportRange(date(2026, 7, 1), date(2026, 11, 8)))
    assert parsed.takings[0].sold_at == datetime(2026, 7, 2, 13, 30, tzinfo=UTC)


def test_r5_7_a_refund_is_a_negative_sale_with_its_note_flagged() -> None:
    refund = parse(SALES, ITEMS, WEEK).takings[2]
    assert refund.kind == "refund"
    assert refund.amount_gross_gbp == Decimal("-6.00")
    assert refund.business_date == date(2026, 11, 4)
    assert refund.extra["order_note_mentions_refund"] is True
    assert refund.original_business_date is None  # the Sales sheet doesn't link it


def test_r5_7_voided_sales_and_their_lines_are_skipped_and_counted() -> None:
    parsed = parse(SALES, ITEMS, WEEK)
    assert parsed.skipped_voided == 1
    assert "s-0004" not in {t.transaction_id for t in parsed.takings}
    assert "s-0004" not in {ln.transaction_id for ln in parsed.lines}


def test_o4_a_party_note_becomes_a_flag_on_its_line() -> None:
    parsed = parse(SALES, ITEMS, WEEK)
    flags = {
        (ln.transaction_id, ln.item_name): ln.extra["item_note_mentions_party"]
        for ln in parsed.lines
    }
    assert flags[("s-0005", "MISC")] is True
    assert flags[("s-0001", "Synthetic ticket")] is False


def test_r9_1_personal_and_free_text_columns_are_dropped_everywhere() -> None:
    parsed = parse(SALES, ITEMS, WEEK)
    sales_raw, items_raw = parsed.raw
    assert len(sales_raw.rows) == 5
    assert len(items_raw.rows) == 6
    for row in sales_raw.rows:
        assert not set(SALES_PERSONAL) & set(row)
        assert "order_note_mentions_refund" in row
    for row in items_raw.rows:
        assert not set(ITEMS_PERSONAL) & set(row)
        assert "item_note_mentions_party" in row
    everything = repr(parsed)
    personal = ("Sam Synthetic", "Casey Customer", "casey@", "Birthday party", "Refund - ")
    for value in personal:
        assert value not in everything, value


# --- rule 1: layout ----------------------------------------------------------------------


def test_rule_1_a_wrong_column_names_its_file_and_the_missing_column() -> None:
    sales = SALES.replace(b",Donations", b",Donation", 1)
    assert lines(sales) == [
        'Sales file: its columns don\'t match the SumUp Sales format: missing "Donations"; '
        "1 unexpected column."
    ]


def test_rule_1_swapped_files_are_spotted() -> None:
    assert lines(ITEMS, SALES) == [
        "Sales file: looks like the SumUp Sales Items file, not the SumUp Sales file.",
        "Sales Items file: looks like the SumUp Sales file, not the SumUp Sales Items file.",
    ]


def test_rule_1_a_file_without_its_preamble_is_rejected() -> None:
    no_preamble = b"\n".join(SALES.split(b"\r\n")[4:])
    (line,) = lines(no_preamble)
    assert line.startswith("Sales file: ")


def test_rule_1_a_file_that_isnt_utf8_is_rejected() -> None:
    items = ITEMS.replace(b"Synthetic drink", "Café".encode("cp1252"), 1)
    assert lines(items=items) == ["Sales Items file: isn't UTF-8 text. Save it as CSV UTF-8."]


# --- rule 2: at least one sale -------------------------------------------------------------


def test_rule_2_a_sales_file_with_no_rows_is_rejected() -> None:
    header_only = b"\r\n".join(SALES.split(b"\r\n")[:5]) + b"\r\n"
    assert lines(header_only) == ["Sales file: has no rows."]


# --- rules 3-7: values ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "column", "value", "expected"),
    [
        (7, "Sale ID", "s-0001", 'Sales file, row 7, column "Sale ID": is repeated.'),
        (7, "Sale ID", "", 'Sales file, row 7, column "Sale ID": is empty.'),
        (
            6,
            "Sale Date",
            "2 Nov 2026",
            'Sales file, row 6, column "Sale Date": not a date like 2026-11-02 or 02/11/2026.',
        ),
        (
            6,
            "Sale Time",
            "2pm",
            'Sales file, row 6, column "Sale Time": not a time like 14:30:00.',
        ),
        (
            6,
            "Order Status",
            "PENDING",
            'Sales file, row 6, column "Order Status": isn\'t COMPLETED or VOIDED.',
        ),
        (
            6,
            "Net",
            "10,00",
            'Sales file, row 6, column "Net": not an amount like 12.50 '
            "(at most 2 decimal places, no £ or commas).",
        ),
        (6, "Total", "", 'Sales file, row 6, column "Total": is empty.'),
        (6, "Quantity", "two", 'Sales file, row 6, column "Quantity": not a whole number.'),
    ],
)
def test_rules_3_to_6_a_bad_sale_imports_nothing(
    row: int, column: str, value: str, expected: str
) -> None:
    # A changed Sale ID also orphans that sale's line, which is reported second.
    assert lines(edit(SALES, row, column, value))[0] == expected


def test_rule_4_a_time_in_the_skipped_hour_is_refused() -> None:
    sales = edit(edit(SALES, 6, "Sale Date", "2026-03-29"), 6, "Sale Time", "01:30")
    assert lines(sales, rng=ImportRange(date(2026, 3, 29), date(2026, 11, 8))) == [
        'Sales file, row 6, column "Sale Time": doesn\'t exist in UK time '
        "(the clocks went forward)."
    ]


@pytest.mark.parametrize(
    ("row", "column", "value", "expected"),
    [
        (
            6,
            "Sale ID",
            "s-9999",
            'Sales Items file, row 6, column "Sale ID": isn\'t a sale in the Sales file.',
        ),
        (
            7,
            "VAT Rate",
            "20%",
            'Sales Items file, row 7, column "VAT Rate": not a rate like 20 or 5.5.',
        ),
        (
            8,
            "Net",
            "£0.42",
            'Sales Items file, row 8, column "Net": not an amount like 12.50 '
            "(at most 2 decimal places, no £ or commas).",
        ),
    ],
)
def test_rule_7_a_bad_line_imports_nothing(
    row: int, column: str, value: str, expected: str
) -> None:
    assert lines(items=edit(ITEMS, row, column, value)) == [expected]


def test_r5_4_problems_in_both_files_are_listed_sales_first() -> None:
    sales = edit(SALES, 7, "Net", "SECRET")
    items = edit(ITEMS, 6, "Total", "SECRET")
    out = lines(sales, items)
    assert [o.split(",")[0] for o in out] == ["Sales file", "Sales Items file"]
    assert not any("SECRET" in o for o in out)


# --- rule 8: the range ---------------------------------------------------------------------


def test_rule_8_a_sale_outside_the_range_rejects_the_files() -> None:
    assert lines(rng=ImportRange(date(2026, 11, 2), date(2026, 11, 7))) == [
        'Sales file, row 10, column "Sale Date": is outside 2026-11-02 to 2026-11-07. '
        "Check --from and --to, or add --trim to drop such rows."
    ]


def test_rule_8_trim_drops_sales_outside_with_their_lines() -> None:
    parsed = parse(SALES, ITEMS, ImportRange(date(2026, 11, 3), date(2026, 11, 7), trim=True))
    assert parsed.trimmed == 2
    assert [t.transaction_id for t in parsed.takings] == ["s-0002", "s-0003"]
    assert {ln.transaction_id for ln in parsed.lines} == {"s-0002", "s-0003"}


def test_rule_8_trimmed_sales_and_their_lines_arent_checked() -> None:
    sales = edit(SALES, 6, "Net", "not money")  # s-0001, 2 November
    items = edit(ITEMS, 6, "Total", "not money")  # its first line
    parsed = parse(sales, items, ImportRange(date(2026, 11, 3), date(2026, 11, 8), trim=True))
    assert parsed.trimmed == 1
    assert "s-0001" not in {t.transaction_id for t in parsed.takings}


def test_o19_booking_provider_and_reference_are_kept_in_their_own_fields() -> None:
    sales = edit(SALES, 6, "Booking Provider", "Synthetic Provider")
    sales = edit(sales, 6, "Booking Reference", "syn005")
    takings = {t.transaction_id: t for t in parse(sales, ITEMS, WEEK).takings}
    assert (takings["s-0001"].booking_provider, takings["s-0001"].booking_reference) == (
        "Synthetic Provider",
        "syn005",
    )
    assert takings["s-0001"].extra["Booking Reference"] == "syn005"  # still in extra_json
    assert (takings["s-0002"].booking_provider, takings["s-0002"].booking_reference) == (
        None,
        None,
    )
