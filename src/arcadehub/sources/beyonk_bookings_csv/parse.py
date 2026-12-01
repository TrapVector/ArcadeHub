"""Read Beyonk's bookings export (docs/beyonk-bookings-export-format.md, validation rules 1-11).

Pure: bytes and a range in, a ParsedBookings out, or InvalidImportError listing every problem.
"""

import re
from datetime import date

from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import PydanticCustomError

from arcadehub.core.calendar import sale_business_date
from arcadehub.core.imports import (
    MAX_COUNT,
    Booking,
    BookingLine,
    Count,
    CsvFormat,
    CsvRecord,
    ImportRange,
    InvalidImportError,
    OptionalMoney,
    OptionalText,
    OptionalUkLocalTime,
    ParsedBookings,
    Problem,
    RawFile,
    RequiredText,
    UkDate,
    UkLocalTime,
    cell_day,
    drop_outside,
    non_empty,
    read_count,
    read_csv,
    read_uk_local_day,
    validate_rows,
)

FORMAT = CsvFormat(
    "Beyonk bookings",
    (
        "booking_id",
        "when",
        "source",
        "via",
        "experience_id",
        "experience_title",
        "customer_id",
        "ticket_count",
        "attendee_count",
        "addons",
        "voucher_code",
        "customer_booking_fee",
        "currency",
        "payment",
        "refunds",
        "balance",
        "beyonk_fee_inc_vat",
        "processing_fee_inc_vat",
        "beyonk_vat",
        "payment_provider_fee",
        "net_revenue",
        "date",
        "timeslot",
        "start",
        "finish",
        "cancelled",
        "recorded_attendees",
        "notes",
        "customer_name",
        "customer_phone",
        "customer_email",
        "customer_address",
        "customer_postcode",
        "marketing_consent",
    ),
    open=True,  # question and ticket-type columns follow
)
# Dropped before anything is stored (spec R9.1). voucher_code works like cash, so it goes
# too, leaving has_voucher.
PERSONAL = (
    "customer_id",
    "customer_name",
    "customer_phone",
    "customer_email",
    "customer_address",
    "customer_postcode",
    "marketing_consent",
    "notes",
    "voucher_code",
)
# Answers to booking questions: free text, may be personal (spec O20).
QUESTION = re.compile(r"(?:experience|global)_question_\d+")
# The one question whose answer is kept (spec O20), as heard_about: only its listed
# options, in this order, or "other". A cell holds "<question>: <answer>".
HEARD_ABOUT_QUESTION = "where did you hear about us?"
HEARD_ABOUT_OPTIONS = ("Google", "Local", "Facebook", "Instagram", "Friend", "TikTok")
HEARD_ABOUT_OTHER = "other"
# Beyonk's option labels (any case), as Jeff listed them on 2026-12-01, and what each is
# stored as. "No answer provided" is no answer.
HEARD_ABOUT_ANSWERS: dict[str, str | None] = {
    "facebook": "Facebook",
    "from a friend": "Friend",
    "google search": "Google",
    "instagram": "Instagram",
    "local - i saw you!": "Local",
    "tiktok": "TikTok",
    "no answer provided": None,
}
EXTRA = ("via", "beyonk_vat", "payment_provider_fee", "timeslot")
VOUCHER_FLAG = "has_voucher"
HEARD_ABOUT = "heard_about"
EMPTY = "-"  # Beyonk's mark for an empty cell
PAID_AT_TILL = "external"

_ADDON = re.compile(r"(.+?): (\d+)(?:, |$)")


class BookingRow(BaseModel):
    """One row's named columns, as the format doc types them. An empty cell is absent, so
    optional fields default to None."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    booking_id: RequiredText
    when: UkLocalTime
    source: RequiredText
    experience_id: OptionalText = None
    experience_title: OptionalText = None
    ticket_count: Count = None
    attendee_count: Count = None
    addons: OptionalText = None
    voucher_code: OptionalText = None
    customer_booking_fee: OptionalMoney = None
    currency: RequiredText
    payment: OptionalMoney = None
    refunds: OptionalMoney = None
    balance: OptionalMoney = None
    beyonk_fee_inc_vat: OptionalMoney = None
    processing_fee_inc_vat: OptionalMoney = None
    beyonk_vat: OptionalMoney = None
    payment_provider_fee: OptionalMoney = None
    net_revenue: OptionalMoney = None
    session_day: UkDate = Field(alias="date")
    start: OptionalUkLocalTime = None
    finish: OptionalUkLocalTime = None
    cancelled: RequiredText
    recorded_attendees: Count = None


def is_ticket_column(column: str) -> bool:
    """Any column the format doesn't name, and that isn't a question, is a ticket type."""
    return column not in FORMAT.columns and not QUESTION.fullmatch(column)


def heard_about(values: dict[str, str]) -> str | None:
    """The row's answer to "Where did you hear about us?" (spec O20), from whichever question
    column asks it, or None when no column does or it wasn't answered.

    Only Beyonk's option labels are read, each stored as its short name. Several ticked
    options are listed in HEARD_ABOUT_OPTIONS' order, separated by ", ". Any other answer is
    "other", so no free text is stored (R9.1).
    """
    for column, cell in values.items():
        if not QUESTION.fullmatch(column):
            continue
        question, sep, answer = cell.partition(":")
        if not sep or question.strip().lower() != HEARD_ABOUT_QUESTION:
            continue
        labels = {part.strip().lower() for part in answer.split(",")} - {"", "-"}
        if not labels <= set(HEARD_ABOUT_ANSWERS):
            return HEARD_ABOUT_OTHER
        picked = {HEARD_ABOUT_ANSWERS[label] for label in labels} - {None}
        if not picked:
            return None
        return ", ".join(o for o in HEARD_ABOUT_OPTIONS if o in picked)
    return None


def parse_addons(text: str) -> list[tuple[str, int]]:
    """`Name: count, Name: count` as (name, count) pairs, in order. A name may hold commas.

    Raises ValueError, with no value in its message, if the text isn't such a list.
    """
    items: list[tuple[str, int]] = []
    pos = 0
    while pos < len(text):
        m = _ADDON.match(text, pos)
        if not m or not m[1].strip():
            raise ValueError("not an add-on list")
        if int(m[2]) > MAX_COUNT:
            raise ValueError("count too large")  # fact_booking_item.quantity is an integer
        items.append((m[1].strip(), int(m[2])))
        pos = m.end()
    if not items:
        raise ValueError("not an add-on list")
    return items


def parse(data: bytes, rng: ImportRange) -> ParsedBookings:
    records = [_without_dashes(r) for r in read_csv(data, FORMAT)]
    if not records:
        raise InvalidImportError([Problem("The file has no rows.")])
    inside, trimmed = drop_outside(records, rng, _day)
    rows, problems = validate_rows(inside, BookingRow)

    seen: set[str] = set()
    bookings: list[Booking] = []
    lines: list[BookingLine] = []
    for record, row in rows:
        r = record.row
        if row.booking_id in seen:
            problems.append(Problem("is repeated.", row=r, column="booking_id"))
        seen.add(row.booking_id)
        if row.currency.lower() != "gbp":
            problems.append(Problem("isn't gbp. Only GBP is supported.", row=r, column="currency"))
        cancelled = row.cancelled.lower()
        if cancelled not in ("yes", "no"):
            problems.append(Problem("isn't yes or no.", row=r, column="cancelled"))
        booking_lines = _ticket_lines(record, row.booking_id, problems)
        if row.addons is not None:
            try:
                addons = parse_addons(row.addons)
            except ValueError as e:
                reason = (
                    "has too large a count."
                    if str(e) == "count too large"
                    else "isn't a list like Hot Dog: 2, Slush: 1."
                )
                problems.append(Problem(reason, row=r, column="addons"))
                addons = []
            booking_lines += [
                BookingLine(row.booking_id, 0, "addon", name, count) for name, count in addons
            ]
        if not rng.covers(row.when):
            if rng.trim:
                trimmed += 1
                continue
            problems.append(rng.outside(file=None, row=r, column="when"))
            continue
        bookings.append(
            Booking(
                booking_reference=row.booking_id,
                sold_at=row.when,
                session_at=row.start,
                session_end_at=row.finish,
                session_date=(
                    sale_business_date(row.start) if row.start is not None else row.session_day
                ),
                cancelled=cancelled == "yes",
                channel=row.source,
                experience_id=row.experience_id,
                experience_name=row.experience_title,
                ticket_count=row.ticket_count,
                attendee_count=row.attendee_count,
                recorded_attendees=row.recorded_attendees,
                has_voucher=row.voucher_code is not None,
                payment_gbp=row.payment,
                refunds_gbp=row.refunds,
                balance_gbp=row.balance,
                customer_booking_fee_gbp=row.customer_booking_fee,
                beyonk_fee_gbp=row.beyonk_fee_inc_vat,
                processing_fee_gbp=row.processing_fee_inc_vat,
                net_revenue_gbp=row.net_revenue,
                heard_about=heard_about(record.values),
                extra=non_empty(record.values, EXTRA),
            )
        )
        lines += [
            BookingLine(ln.booking_reference, n, ln.kind, ln.item_name, ln.quantity)
            for n, ln in enumerate(booking_lines, start=1)
        ]
    if problems:
        raise InvalidImportError(sorted(problems, key=lambda p: p.row or 0))
    del rows, inside  # a first import can be months of rows: free the models
    raw = RawFile("bookings file", [_raw(rec.values) for rec in records])
    return ParsedBookings(rng, bookings, lines, raw=raw, trimmed=trimmed)


def _ticket_lines(record: CsvRecord, booking: str, problems: list[Problem]) -> list[BookingLine]:
    """Rule 8 for the ticket-type columns, and a line for each above zero, in header order."""
    out: list[BookingLine] = []
    for column, value in record.values.items():
        if not is_ticket_column(column):
            continue
        if not column:
            problems.append(Problem("has a value in a column with no name.", row=record.row))
            continue
        try:
            count = read_count(value)
        except PydanticCustomError as e:
            problems.append(Problem(f"{e.message()}.", row=record.row, column=column))
            continue
        if count:
            out.append(BookingLine(booking, 0, "ticket", column, count))
    return out


def _without_dashes(record: CsvRecord) -> CsvRecord:
    """A cell holding only "-" is empty, as a blank one is."""
    values = {k: v for k, v in record.values.items() if v.strip() != EMPTY}
    return CsvRecord(record.row, values)


def _raw(values: dict[str, str]) -> dict[str, object]:
    """The row minus personal and question columns, with the voucher flag and heard_about
    in their place (spec R9.1, O20).

    Changes the record in place rather than copying it, to keep a long import's memory down.
    """
    row: dict[str, object] = values  # type: ignore[assignment]
    row[VOUCHER_FLAG] = bool(values.get("voucher_code", "").strip())
    row[HEARD_ABOUT] = heard_about(values)
    for column in [c for c in values if c in PERSONAL or QUESTION.fullmatch(c)]:
        row.pop(column, None)
    return row


def _day(record: CsvRecord) -> date | None:
    """A row's sale date for --trim, or None if `when` can't be read."""
    return cell_day(read_uk_local_day, record.values.get("when"))
