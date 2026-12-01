"""Beyonk bookings export: docs/beyonk-bookings-export-format.md validation rules 1-11.

Each rule has a passing case (the synthetic fixture, or a variant) and a failing one.
Failures must never quote a value from the file (spec R5.4).
"""

import csv
import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from arcadehub.core.imports import Booking, ImportRange, InvalidImportError, problem_lines
from arcadehub.sources.beyonk_bookings_csv.parse import (
    FORMAT,
    PERSONAL,
    heard_about,
    is_ticket_column,
    parse,
    parse_addons,
)

FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "beyonk"
FIXTURE = (FIXTURE_DIR / "bookings.csv").read_bytes()
WEEK = ImportRange(date(2026, 11, 2), date(2026, 11, 8))


def lines(data: bytes, rng: ImportRange = WEEK) -> list[str]:
    with pytest.raises(InvalidImportError) as e:
        parse(data, rng)
    return problem_lines(e.value.problems)


def records(data: bytes = FIXTURE) -> list[list[str]]:
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def write(rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows(rows)
    return out.getvalue().encode()


def edit(row: int, column: str, value: str, data: bytes = FIXTURE) -> bytes:
    """The fixture with one cell changed. Row is the spreadsheet row (header is 1)."""
    rows = records(data)
    rows[row - 1][rows[0].index(column)] = value
    return write(rows)


def by_ref(data: bytes = FIXTURE, rng: ImportRange = WEEK) -> dict[str, Booking]:
    return {b.booking_reference: b for b in parse(data, rng).bookings}


# --- the fixture, as the contract reads it -----------------------------------------------


def test_the_fixture_parses_into_bookings_and_lines() -> None:
    parsed = parse(FIXTURE, WEEK)
    assert parsed.source == "beyonk_bookings"
    assert [b.booking_reference for b in parsed.bookings] == [
        "syn001",
        "syn002",
        "syn003",
        "syn005",
        "syn006",
    ]
    first = parsed.bookings[0]
    assert first.sold_at == datetime(2026, 11, 2, 10, 15, tzinfo=UTC)
    assert first.business_date == date(2026, 11, 2)
    assert first.channel == "booking_system"
    assert (first.experience_id, first.experience_name) == ("exp_SYN1", "Synthetic Session")
    assert (first.ticket_count, first.attendee_count, first.recorded_attendees) == (2, 2, None)
    assert (first.payment_gbp, first.refunds_gbp, first.balance_gbp) == (
        Decimal("25"),
        Decimal("25"),
        Decimal("0"),
    )
    assert (first.customer_booking_fee_gbp, first.beyonk_fee_gbp, first.processing_fee_gbp) == (
        Decimal("1.00"),
        Decimal("1.00"),
        Decimal("0.68"),
    )
    assert first.net_revenue_gbp == Decimal("23.32")
    assert first.extra == {"beyonk_vat": "0.28", "timeslot": "11:30"}
    assert parsed.trimmed == 0


def test_r5_3_a_booking_has_a_sale_time_and_a_session_time() -> None:
    first = by_ref()["syn001"]
    assert first.sold_at == datetime(2026, 11, 2, 10, 15, tzinfo=UTC)
    assert first.session_at == datetime(2026, 11, 7, 11, 30, tzinfo=UTC)
    assert first.session_end_at == datetime(2026, 11, 7, 13, 30, tzinfo=UTC)
    assert first.session_date == date(2026, 11, 7)


def test_r5_3_with_no_start_the_session_date_is_the_date_column() -> None:
    till = by_ref()["syn005"]
    assert till.session_at is None
    assert till.session_end_at is None
    assert till.session_date == date(2026, 11, 8)


def test_r2_3_times_are_uk_local_so_summer_times_are_bst() -> None:
    data = edit(2, "when", "2026-07-01 10:15")
    data = edit(2, "start", "2026-07-02 11:30", data)
    data = edit(2, "date", "2026-07-02", data)
    summer = ImportRange(date(2026, 7, 1), date(2026, 11, 8))
    booking = by_ref(data, summer)["syn001"]
    assert booking.sold_at == datetime(2026, 7, 1, 9, 15, tzinfo=UTC)
    assert booking.session_at == datetime(2026, 7, 2, 10, 30, tzinfo=UTC)


def test_r2_5_a_booking_made_after_midnight_is_that_days_sale() -> None:
    assert by_ref()["syn002"].business_date == date(2026, 11, 3)


def test_r5_7_a_cancelled_booking_is_kept_and_marked() -> None:
    bookings = by_ref()
    assert bookings["syn001"].cancelled is True
    assert bookings["syn002"].cancelled is False
    assert by_ref(edit(3, "cancelled", "YES"))["syn002"].cancelled is True


def test_o19_a_booking_paid_at_the_till_is_kept_with_its_channel() -> None:
    till = by_ref()["syn005"]
    assert till.channel == "external"
    assert till.payment_gbp == Decimal("0")


def test_a_dash_is_an_empty_cell() -> None:
    till = by_ref()["syn005"]
    assert "timeslot" not in till.extra
    assert "payment_provider_fee" not in till.extra
    assert by_ref(edit(2, "payment", "-"))["syn001"].payment_gbp is None


def test_lines_are_ticket_types_in_header_order_then_add_ons_in_list_order() -> None:
    parsed = parse(FIXTURE, WEEK)
    assert [
        (ln.booking_reference, ln.line_no, ln.kind, ln.item_name, ln.quantity)
        for ln in parsed.lines
    ] == [
        ("syn001", 1, "ticket", "Standard Ticket", 2),
        ("syn001", 2, "addon", "Synthetic Drink", 2),
        ("syn002", 1, "ticket", "Party Guest", 8),
        ("syn002", 2, "addon", "Hot Dog, Chips", 8),
        ("syn002", 3, "addon", "Synthetic Slush", 8),
        ("syn003", 1, "ticket", "Free Pass (Max 1)", 1),
        ("syn005", 1, "ticket", "Party Guest", 10),
        ("syn006", 1, "ticket", "Standard Ticket", 3),
        ("syn006", 2, "addon", "Synthetic Drink", 1),
    ]


def test_a_ticket_type_with_more_than_one_count_gets_a_line_each() -> None:
    data = edit(2, "Party Guest", "3")
    syn001 = [ln for ln in parse(data, WEEK).lines if ln.booking_reference == "syn001"]
    assert [(ln.line_no, ln.item_name, ln.quantity) for ln in syn001] == [
        (1, "Standard Ticket", 2),
        (2, "Party Guest", 3),
        (3, "Synthetic Drink", 2),
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hot Dog: 2", [("Hot Dog", 2)]),
        ("Hot Dog: 2, Slush, Large: 1", [("Hot Dog", 2), ("Slush, Large", 1)]),
        ("Synthetic Snack *Promo (Per Person): 6", [("Synthetic Snack *Promo (Per Person)", 6)]),
        ("Free Gift: 0", [("Free Gift", 0)]),
    ],
)
def test_add_on_lists_are_read_in_order(text: str, expected: list[tuple[str, int]]) -> None:
    assert parse_addons(text) == expected


@pytest.mark.parametrize("text", ["Hot Dog", "Hot Dog: two", ": 2", "Hot Dog: 2,", "Hot Dog: -1"])
def test_anything_else_isnt_an_add_on_list(text: str) -> None:
    with pytest.raises(ValueError, match=r"^not an add-on list$"):
        parse_addons(text)


def test_question_and_named_columns_arent_ticket_types() -> None:
    assert is_ticket_column("Standard Ticket")
    assert is_ticket_column("Adult (16+)")
    assert not is_ticket_column("global_question_1")
    assert not is_ticket_column("experience_question_12")
    assert not any(is_ticket_column(c) for c in FORMAT.columns)


# --- R9.1: personal data -------------------------------------------------------------------


def test_r9_1_personal_and_free_text_columns_are_dropped_everywhere() -> None:
    parsed = parse(FIXTURE, WEEK)
    raw = parsed.raw.rows
    assert len(raw) == 5
    for row in raw:
        assert not set(PERSONAL) & set(row)
        assert not any("question" in column for column in row)
    stored = json.dumps([raw, [b.extra for b in parsed.bookings]])
    for personal in (
        "Test Person",
        "test.person@example.com",
        "+440000000001",
        "1 Test Street",
        "AA1 1AA",
        "cus_SYN",
        "Allergy",
        "Test Child",
        "A friend",
        "SYNVOUCHER01",
    ):
        assert personal not in stored, personal


def test_r9_1_a_voucher_code_leaves_only_a_flag() -> None:
    parsed = parse(FIXTURE, WEEK)
    bookings = {b.booking_reference: b for b in parsed.bookings}
    assert bookings["syn003"].has_voucher is True
    assert bookings["syn001"].has_voucher is False
    raw = {r["booking_id"]: r for r in parsed.raw.rows}
    assert raw["syn003"]["has_voucher"] is True
    assert "voucher_code" not in raw["syn003"]


# --- rule 1: layout -------------------------------------------------------------------------


def test_rule_1_ticket_and_question_columns_may_be_added_or_left_out() -> None:
    rows = records()
    keep = [i for i, h in enumerate(rows[0]) if h in FORMAT.columns]
    plain = write([[r[i] for i in keep] for r in rows])
    assert len(parse(plain, WEEK).bookings) == 5
    assert parse(plain, WEEK).lines[0].kind == "addon"


def test_rule_1_a_missing_column_is_named_and_nothing_is_read() -> None:
    rows = records()
    i = rows[0].index("cancelled")
    data = write([r[:i] + r[i + 1 :] for r in rows])
    assert lines(data) == [
        'its columns don\'t match the Beyonk bookings format: missing "cancelled".'
    ]


def test_rule_1_a_repeated_named_column_is_named() -> None:
    rows = records()
    i = rows[0].index("payment")
    data = write([[*r, r[i]] for r in rows])
    assert lines(data) == [
        'its columns don\'t match the Beyonk bookings format: repeated "payment".'
    ]


def test_rule_1_a_repeated_ticket_type_is_counted_not_quoted() -> None:
    rows = records()
    i = rows[0].index("Party Guest")
    data = write([[*r, r[i]] for r in rows])
    problems = lines(data)
    assert problems == [
        "its columns don't match the Beyonk bookings format: 1 other repeated column."
    ]


def test_rule_1_the_transactions_file_is_refused() -> None:
    transactions = (FIXTURE_DIR / "transactions.csv").read_bytes()
    problems = lines(transactions)
    assert len(problems) == 1
    assert problems[0].startswith("its columns don't match the Beyonk bookings format: missing")


def test_rule_1_a_file_that_isnt_utf8_is_rejected() -> None:
    assert lines(b"\xff\xfe" + FIXTURE) == ["isn't UTF-8 text. Save it as CSV UTF-8."]


# --- rule 2: rows ----------------------------------------------------------------------------


def test_rule_2_a_file_with_no_rows_is_rejected() -> None:
    assert lines(write(records()[:1])) == ["The file has no rows."]


# --- rules 3-10: values -----------------------------------------------------------------------

BAD_CELLS = [
    ("booking_id", "", "is empty."),
    ("when", "02/11/2026 10:15", "not a UK time like 2026-11-21 14:19."),
    ("when", "2026-11-31 10:15", "not a real date and time."),
    ("start", "2026-11-07T11:30Z", "not a UK time like 2026-11-21 14:19."),
    ("finish", "13:30", "not a UK time like 2026-11-21 14:19."),
    ("date", "next Saturday", "not a date like 2026-11-02 or 02/11/2026."),
    ("currency", "eur", "isn't gbp. Only GBP is supported."),
    ("payment", "£25", "not an amount like 12.50 (at most 2 decimal places, no £ or commas)."),
    ("refunds", "1.005", "has a fraction of a penny (more than 2 decimal places)."),
    ("customer_booking_fee", "0.4675", "has a fraction of a penny (more than 2 decimal places)."),
    ("payment", "29.60001", "has a fraction of a penny (more than 2 decimal places)."),
    (
        "net_revenue",
        "1,000",
        "not an amount like 12.50 (at most 2 decimal places, no £ or commas).",
    ),
    ("ticket_count", "two", "not a whole number."),
    ("attendee_count", "-1", "is negative."),
    ("recorded_attendees", "1.5", "not a whole number."),
    ("Standard Ticket", "2.5", "not a whole number."),
    ("Standard Ticket", "-2", "is negative."),
    ("cancelled", "maybe", "isn't yes or no."),
    ("addons", "Synthetic Drink x2", "isn't a list like Hot Dog: 2, Slush: 1."),
    ("addons", "Synthetic Drink: 2147483648", "has too large a count."),
    ("Standard Ticket", "2147483648", "is too large a number."),
]


@pytest.mark.parametrize(("column", "value", "reason"), BAD_CELLS)
def test_rules_3_to_10_a_bad_cell_imports_nothing_and_names_row_and_column(
    column: str, value: str, reason: str
) -> None:
    problems = lines(edit(2, column, value))
    assert problems == [f'Row 2, column "{column}": {reason}']
    assert all(value not in p for p in problems if value)


def test_rule_3_a_repeated_booking_id_is_refused() -> None:
    assert lines(edit(3, "booking_id", "syn001")) == ['Row 3, column "booking_id": is repeated.']


def test_rule_4_a_time_in_the_skipped_hour_is_refused() -> None:
    data = edit(2, "when", "2026-03-29 01:30")
    rng = ImportRange(date(2026, 3, 29), date(2026, 11, 8))
    assert lines(data, rng) == [
        'Row 2, column "when": doesn\'t exist in UK time (the clocks went forward).'
    ]


def test_rule_4_a_time_in_the_repeated_hour_is_the_first_one() -> None:
    data = edit(2, "when", "2026-10-25 01:30")
    rng = ImportRange(date(2026, 10, 25), date(2026, 11, 8))
    assert by_ref(data, rng)["syn001"].sold_at == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


def test_rule_6_currency_is_gbp_in_any_case() -> None:
    assert by_ref(edit(2, "currency", "GBP"))["syn001"]


def test_r5_4_every_problem_is_listed_by_row() -> None:
    data = edit(4, "cancelled", "maybe", edit(2, "payment", "lots"))
    problems = lines(data)
    assert [p.split(",")[0] for p in problems] == ["Row 2", "Row 4"]


# --- rule 11: the range ------------------------------------------------------------------------


def test_rule_11_a_booking_made_outside_the_range_rejects_the_file() -> None:
    short = ImportRange(date(2026, 11, 2), date(2026, 11, 7))
    assert lines(FIXTURE, short) == [
        'Row 4, column "when": is outside 2026-11-02 to 2026-11-07. '
        "Check --from and --to, or add --trim to drop such rows."
    ]


def test_rule_11_the_range_is_by_sale_date_not_session_date() -> None:
    # syn002's session is after the range; its sale is inside, so it's in.
    assert by_ref()["syn002"].session_date > WEEK.date_to


def test_rule_11_trim_drops_bookings_outside_and_counts_them() -> None:
    short = ImportRange(date(2026, 11, 2), date(2026, 11, 7), trim=True)
    parsed = parse(FIXTURE, short)
    assert parsed.trimmed == 1
    assert "syn003" not in {b.booking_reference for b in parsed.bookings}
    assert "syn003" not in {ln.booking_reference for ln in parsed.lines}


def test_rule_11_trimmed_rows_arent_checked() -> None:
    short = ImportRange(date(2026, 11, 2), date(2026, 11, 7), trim=True)
    parsed = parse(edit(4, "payment", "lots"), short)
    assert parsed.trimmed == 1


def test_rule_8_a_value_in_a_column_with_no_name_is_refused() -> None:
    rows = records()
    rows[0].append("")
    for r in rows[1:]:
        r.append("")
    rows[1][-1] = "2"
    assert lines(write(rows)) == ["Row 2: has a value in a column with no name."]
    rows[1][-1] = ""
    assert len(parse(write(rows), WEEK).bookings) == 5  # an empty unnamed column is fine


def test_rule_1_a_file_with_a_nul_character_is_rejected() -> None:
    assert lines(FIXTURE.replace(b"syn006", b"syn\x00006")) == [
        "has a NUL character, so it isn't a CSV export. Save it as CSV UTF-8."
    ]


def test_rule_10_the_largest_add_on_count_the_store_holds_is_accepted() -> None:
    data = edit(2, "addons", "Synthetic Drink: 2147483647")
    line = next(ln for ln in parse(data, WEEK).lines if ln.kind == "addon")
    assert line.quantity == 2147483647


# --- O20: "Where did you hear about us?" ---------------------------------------------------


def test_o20_the_fixture_keeps_only_option_names_or_other() -> None:
    answers = {b.booking_reference: b.heard_about for b in parse(FIXTURE, WEEK).bookings}
    assert answers == {
        "syn001": "other",  # a free-text answer naming a person
        "syn002": "Local",
        "syn003": "Google",  # any case in the file
        "syn005": None,  # "No answer provided"
        "syn006": "Friend",  # Beyonk's "From a friend"
    }


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"global_question_1": "Where did you hear about us?: Facebook"}, "Facebook"),
        ({"global_question_1": "Where did you hear about us?: From a friend"}, "Friend"),
        ({"global_question_1": "Where did you hear about us?: Google Search"}, "Google"),
        ({"global_question_1": "Where did you hear about us?: Instagram"}, "Instagram"),
        ({"global_question_1": "Where did you hear about us?: Local - I saw you!"}, "Local"),
        ({"global_question_1": "Where did you hear about us?: Tiktok"}, "TikTok"),
        ({"global_question_1": "Where did you hear about us?: No answer provided"}, None),
        ({"experience_question_3": "where did you hear about us? : instagram"}, "Instagram"),
        (
            {"global_question_2": "Where did you hear about us?: Tiktok, Google Search"},
            "other",  # single choice: two labels isn't an answer Beyonk gives
        ),
        ({"global_question_1": "Where did you hear about us?: Google"}, "other"),  # not a label
        ({"global_question_1": "Where did you hear about us?: Google Search, a poster"}, "other"),
        ({"global_question_1": "Where did you hear about us?: "}, None),
        ({"global_question_1": "Child's name: Facebook"}, None),  # another question
        ({"notes": "Where did you hear about us?: Facebook"}, None),  # not a question column
        ({}, None),
        (
            {
                "experience_question_1": "Child's name: Test Child",
                "global_question_1": "Where did you hear about us?: Local - I saw you!",
            },
            "Local",
        ),
    ],
)
def test_o20_heard_about_reads_only_the_question_and_its_options(
    values: dict[str, str], expected: str | None
) -> None:
    assert heard_about(values) == expected


def test_o20_r9_1_only_the_option_reaches_the_raw_copy() -> None:
    raw = {r["booking_id"]: r for r in parse(FIXTURE, WEEK).raw.rows}
    assert raw["syn006"]["heard_about"] == "Friend"
    assert raw["syn001"]["heard_about"] == "other"
    assert "A friend" not in json.dumps(list(raw.values()))


# --- money written as a float -------------------------------------------------------------


@pytest.mark.parametrize(
    ("column", "value", "expected"),
    [
        ("customer_booking_fee", "0.30000000000000004", "0.30"),
        ("customer_booking_fee", "2.9899999999999998", "2.99"),
        ("payment", "17.420000000000002", "17.42"),
        ("refunds", "-1.2000000000000002", "-1.20"),
        ("net_revenue", "16.849999", "16.85"),  # a millionth of a pound away
        ("payment", "25", "25"),  # ordinary money is unchanged
    ],
)
def test_money_written_as_a_float_is_its_whole_number_of_pence(
    column: str, value: str, expected: str
) -> None:
    booking = by_ref(edit(2, column, value))["syn001"]
    stored = {
        "customer_booking_fee": booking.customer_booking_fee_gbp,
        "payment": booking.payment_gbp,
        "refunds": booking.refunds_gbp,
        "net_revenue": booking.net_revenue_gbp,
    }[column]
    assert stored == Decimal(expected)
    assert str(stored) == expected


def test_just_over_the_tolerance_is_refused() -> None:
    assert lines(edit(2, "payment", "25.0000011")) == [
        'Row 2, column "payment": has a fraction of a penny (more than 2 decimal places).'
    ]
