"""Rules shared by the CSV imports (spec R5.2, R5.4, R5.8, R9.1; the export format docs).

Pure: everything takes the file's bytes and the import's range as arguments.

- A file is read whole and checked before anything is written. Every problem is collected
  and reported by file, row and column, in plain words, never with a value (R5.4).
- Values are checked by Pydantic row models in each source's parse module, using the types
  here. Their messages are fixed text: Pydantic's own messages quote the input, so they're
  never passed on.
- Row numbers are the spreadsheet's: the header's row number plus the record's position.
"""

import csv
import io
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ValidationError
from pydantic_core import PydanticCustomError

from arcadehub.core.calendar import LONDON, sale_business_date

MAX_PROBLEMS_SHOWN = 50

# --- problems ------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    """One reason a file can't be imported. Never holds a value from the file."""

    reason: str
    file: str | None = None  # "Sales file", "Sales Items file"; None when there's one file
    row: int | None = None
    column: str | None = None

    def line(self) -> str:
        where = [self.file] if self.file else []
        if self.row is not None:
            where.append(f"row {self.row}" if where else f"Row {self.row}")
        if self.column is not None:
            where.append(f'column "{self.column}"')
        if not where:
            return self.reason
        return f"{', '.join(where)}: {self.reason}"


class InvalidImportError(Exception):
    """The file can't be imported. Nothing has been written."""

    def __init__(self, problems: Sequence[Problem]) -> None:
        super().__init__(f"{len(problems)} problems")
        self.problems = list(problems)


def problem_lines(problems: Sequence[Problem], limit: int = MAX_PROBLEMS_SHOWN) -> list[str]:
    lines = [p.line() for p in problems[:limit]]
    if len(problems) > limit:
        lines.append(f"…and {len(problems) - limit} more.")
    return lines


# --- value types -----------------------------------------------------------------------

_MONEY = re.compile(r"-?\d+(?:\.\d{1,2})?")
_RATE = re.compile(r"-?\d{1,3}(?:\.\d{1,2})?")
# What the columns hold (migrations 0001 and 0002): money numeric(12,2), integer counts.
MAX_MONEY_DIGITS = 10
MAX_COUNT = 2**31 - 1
_COUNT = re.compile(r"-?\d+")
_UTC_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z")
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_UK_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_CLOCK_TIME = re.compile(r"(\d{2}):(\d{2})(?::(\d{2}))?")
_UK_LOCAL_TIME = re.compile(r"(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})(?::(\d{2}))?")


def _bad(reason: str) -> PydanticCustomError:
    return PydanticCustomError("arcadehub_value", reason)


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise _bad("not text")
    return value.strip()


def _required(value: Any) -> str:
    text = _text(value)
    if not text:
        raise _bad("is empty")
    return text


def _optional_text(value: Any) -> str | None:
    return _text(value) or None


def _money(value: Any) -> Decimal:
    text = _required(value)
    if not _MONEY.fullmatch(text):
        raise _bad("not an amount like 12.50 (at most 2 decimal places, no £ or commas)")
    if len(text.lstrip("-").split(".")[0]) > MAX_MONEY_DIGITS:
        raise _bad("is too large an amount")
    return Decimal(text)


def _optional_money(value: Any) -> Decimal | None:
    return _money(value) if _text(value) else None


_FLOAT_MONEY = re.compile(r"-?\d+\.\d{3,}")
_PENNY = Decimal("0.01")
# How far a value written as a float may be from a whole number of pence (a millionth of a
# pound): far more than a float's error, far less than any real fraction of a penny.
FLOAT_TOLERANCE = Decimal("0.000001")


def _float_money(value: Any) -> Decimal:
    """Money that may be written as a float, like 0.47000000000000003 for 0.47: within
    FLOAT_TOLERANCE of a whole number of pence, it's that amount. A real fraction of a
    penny, like 0.4675, is refused (Beyonk bookings export, Jeff 2026-12-01)."""
    text = _required(value)
    if not _FLOAT_MONEY.fullmatch(text):
        return _money(text)
    exact = Decimal(text)
    pence = exact.quantize(_PENNY)
    if abs(exact - pence) > FLOAT_TOLERANCE:
        raise _bad("has a fraction of a penny (more than 2 decimal places)")
    return _money(str(pence))


def _optional_float_money(value: Any) -> Decimal | None:
    return _float_money(value) if _text(value) else None


def _optional_rate(value: Any) -> Decimal | None:
    """A percentage as numeric(5,2) holds it: under 1000, at most 2 decimal places."""
    text = _text(value)
    if not text:
        return None
    if not _RATE.fullmatch(text):
        raise _bad("not a rate like 20 or 5.5")
    return Decimal(text)


def _optional_count(value: Any) -> int | None:
    text = _text(value)
    if not text:
        return None
    if not _COUNT.fullmatch(text):
        raise _bad("not a whole number")
    if abs(int(text)) > MAX_COUNT:
        raise _bad("is too large a number")
    return int(text)


def read_utc_time(value: Any) -> datetime:
    text = _required(value)
    if not _UTC_TIME.fullmatch(text):
        raise _bad("not a UTC time like 2026-11-02T10:15:00Z")
    try:
        return datetime.fromisoformat(text).astimezone(UTC)
    except ValueError:
        raise _bad("not a real date and time") from None


def read_uk_date(value: Any) -> date:
    text = _required(value)
    iso, uk = _ISO_DATE.fullmatch(text), _UK_DATE.fullmatch(text)
    try:
        if iso:
            return date(int(iso[1]), int(iso[2]), int(iso[3]))
        if uk:
            return date(int(uk[3]), int(uk[2]), int(uk[1]))
    except ValueError:
        raise _bad("not a real date") from None
    raise _bad("not a date like 2026-11-02 or 02/11/2026")


def _clock_time(value: Any) -> time:
    text = _required(value)
    m = _CLOCK_TIME.fullmatch(text)
    if not m:
        raise _bad("not a time like 14:30:00")
    try:
        return time(int(m[1]), int(m[2]), int(m[3] or 0))
    except ValueError:
        raise _bad("not a real time") from None


def read_count(value: Any) -> int | None:
    """A whole number, zero or more, or None when empty."""
    count = _optional_count(value)
    if count is not None and count < 0:
        raise _bad("is negative")
    return count


def _uk_wall_clock(value: Any) -> tuple[date, time]:
    text = _required(value)
    m = _UK_LOCAL_TIME.fullmatch(text)
    if not m:
        raise _bad("not a UK time like 2026-11-21 14:19")
    try:
        return (
            date(int(m[1]), int(m[2]), int(m[3])),
            time(int(m[4]), int(m[5]), int(m[6] or 0)),
        )
    except ValueError:
        raise _bad("not a real date and time") from None


def read_uk_local_day(value: Any) -> date:
    """The date of a UK wall-clock time like 2026-11-21 14:19: its UK date."""
    return _uk_wall_clock(value)[0]


def read_uk_local_time(value: Any) -> datetime:
    """A UK wall-clock time like 2026-11-21 14:19 as a UTC instant (spec R2.3)."""
    day, at = _uk_wall_clock(value)
    try:
        return uk_local_to_utc(day, at)
    except ValueError:
        raise _bad("doesn't exist in UK time (the clocks went forward)") from None


def _optional_uk_local_time(value: Any) -> datetime | None:
    return read_uk_local_time(value) if _text(value) else None


RequiredText = Annotated[str, BeforeValidator(_required)]
OptionalText = Annotated[str | None, BeforeValidator(_optional_text)]
Money = Annotated[Decimal, BeforeValidator(_money)]
OptionalMoney = Annotated[Decimal | None, BeforeValidator(_optional_money)]
OptionalFloatMoney = Annotated[Decimal | None, BeforeValidator(_optional_float_money)]
OptionalRate = Annotated[Decimal | None, BeforeValidator(_optional_rate)]
OptionalCount = Annotated[int | None, BeforeValidator(_optional_count)]
UtcTime = Annotated[datetime, BeforeValidator(read_utc_time)]
UkDate = Annotated[date, BeforeValidator(read_uk_date)]
ClockTime = Annotated[time, BeforeValidator(_clock_time)]
Count = Annotated[int | None, BeforeValidator(read_count)]
UkLocalTime = Annotated[datetime, BeforeValidator(read_uk_local_time)]
OptionalUkLocalTime = Annotated[datetime | None, BeforeValidator(_optional_uk_local_time)]


def uk_local_to_utc(day: date, at: time) -> datetime:
    """A UK wall-clock time as a UTC instant (spec R2.3).

    A time in the repeated hour when the clocks go back is taken as the first one (BST).
    A time in the hour skipped when they go forward doesn't exist: ValueError.
    """
    local = datetime.combine(day, at, LONDON)  # fold=0: the first of a repeated hour
    instant = local.astimezone(UTC)
    if instant.astimezone(LONDON).replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ValueError("that time doesn't exist in UK time (the clocks went forward)")
    return instant


# --- reading a CSV file -----------------------------------------------------------------


@dataclass(frozen=True)
class CsvFormat:
    """One CSV layout from a format doc: its columns and where its header is."""

    name: str  # how errors name the format, for example "Beyonk transactions"
    columns: tuple[str, ...]
    header_row: int = 1  # the spreadsheet row number of the header
    # True when other columns may follow the named ones (Beyonk bookings' ticket types).
    open: bool = False


@dataclass(frozen=True)
class CsvRecord:
    row: int  # spreadsheet row number
    values: dict[str, str]  # non-empty cells only: an export row is mostly empty cells


def read_csv(
    data: bytes, fmt: CsvFormat, *, file: str | None = None, other: Iterable[CsvFormat] = ()
) -> list[CsvRecord]:
    """The file's data rows, by column name, after checking its layout (format rule 1).

    Raises InvalidImportError naming the problem; never quotes the file. `other` lists
    formats this file might be by mistake (for example the other SumUp sheet), so the
    error can say so.
    """
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidImportError(
            [Problem("isn't UTF-8 text. Save it as CSV UTF-8.", file=file)]
        ) from None
    if "\x00" in text:
        # Postgres can't store it, and no export has one: the file isn't what it seems.
        reason = "has a NUL character, so it isn't a CSV export. Save it as CSV UTF-8."
        raise InvalidImportError([Problem(reason, file=file)])
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        records = list(reader)
    except csv.Error:
        raise InvalidImportError(
            [Problem(f"can't be read as CSV near row {reader.line_num}.", file=file)]
        ) from None
    if len(records) < fmt.header_row:
        raise InvalidImportError(
            [Problem(f"has no header row (expected at row {fmt.header_row}).", file=file)]
        )
    header = [h.strip() for h in records[fmt.header_row - 1]]
    _check_header(header, fmt, file, other)
    rows: list[CsvRecord] = []
    for offset, values in enumerate(records[fmt.header_row :], start=1):
        row = fmt.header_row + offset
        if not any(v.strip() for v in values):
            continue  # Excel leaves empty rows at the end
        if len(values) > len(header) and any(v.strip() for v in values[len(header) :]):
            raise InvalidImportError(
                [Problem("has more values than the header has columns.", file=file, row=row)]
            )
        cells = {h: v for h, v in zip(header, values, strict=False) if v.strip()}
        rows.append(CsvRecord(row, cells))
    return rows


def _check_header(
    header: list[str], fmt: CsvFormat, file: str | None, other: Iterable[CsvFormat]
) -> None:
    expected = set(fmt.columns)
    present = set(header)
    missing = [c for c in fmt.columns if c not in present]
    unexpected = 0 if fmt.open else len([h for h in header if h not in expected])
    repeated = sorted({h for h in header if h in expected and header.count(h) > 1})
    # Other repeated names are counted, not quoted: if the header row is wrong, they're data.
    other_repeats = len({h for h in header if h not in expected and header.count(h) > 1})
    if not (missing or unexpected or repeated or other_repeats):
        return
    for alt in other:
        if set(header) == set(alt.columns):
            raise InvalidImportError(
                [Problem(f"looks like the {alt.name} file, not the {fmt.name} file.", file=file)]
            )
    # Unexpected names aren't quoted: if the header row is wrong, they could be data.
    parts = []
    if missing:
        parts.append("missing " + ", ".join(f'"{c}"' for c in missing))
    if unexpected:
        parts.append(f"{unexpected} unexpected column{'s' if unexpected != 1 else ''}")
    if repeated:
        parts.append("repeated " + ", ".join(f'"{c}"' for c in repeated))
    if other_repeats:
        parts.append(f"{other_repeats} other repeated column{'s' if other_repeats != 1 else ''}")
    raise InvalidImportError(
        [
            Problem(
                f"its columns don't match the {fmt.name} format: {'; '.join(parts)}.",
                file=file,
            )
        ]
    )


# A row only holds its non-empty cells, so an empty required cell is a missing key.
_REASONS = {"missing": "is empty"}


def validate_rows[M: BaseModel](
    records: Sequence[CsvRecord], model: type[M], *, file: str | None = None
) -> tuple[list[tuple[CsvRecord, M]], list[Problem]]:
    """Each record checked by the row model. Problems name the row and column only."""
    good: list[tuple[CsvRecord, M]] = []
    problems: list[Problem] = []
    for record in records:
        try:
            good.append((record, model.model_validate(record.values)))
        except ValidationError as e:
            for err in e.errors(include_input=False, include_url=False):
                column = str(err["loc"][0]) if err["loc"] else None
                reason = _REASONS.get(err["type"], "isn't valid")
                if err["type"] == "arcadehub_value":
                    reason = err["msg"]
                problems.append(Problem(reason + ".", file=file, row=record.row, column=column))
    return good, problems


def without(values: Mapping[str, str], dropped: Iterable[str]) -> dict[str, str]:
    """A row with personal columns removed (spec R9.1)."""
    gone = set(dropped)
    return {k: v for k, v in values.items() if k not in gone}


def non_empty(values: Mapping[str, str], columns: Iterable[str]) -> dict[str, str]:
    """The given columns' non-empty values, for extra_json."""
    return {c: values[c].strip() for c in columns if values.get(c, "").strip()}


def mentions(text: str | None, word: str) -> bool:
    return word.lower() in (text or "").lower()


# The bracketed code that ends a Beyonk description: its booking reference (spec O18).
# migrations/0003_beyonk_bookings.sql uses the same pattern for rows imported before it.
_BOOKING_REFERENCE = re.compile(r"\(([^()]+)\)\s*$")
_ASCII_SPACE = " \t\n\r\f\v"  # what the migration's btrim removes


def booking_reference_in(description: str | None) -> str | None:
    """The booking reference at the end of a Beyonk description, or None if there isn't one."""
    m = _BOOKING_REFERENCE.search(description or "")
    return (m[1].strip(_ASCII_SPACE) or None) if m else None


# --- what a parsed file holds ---------------------------------------------------------


@dataclass(frozen=True)
class ImportRange:
    """The dates an export was made for (spec R5.8), and whether to trim rows outside them."""

    date_from: date
    date_to: date
    trim: bool = False

    def __post_init__(self) -> None:
        if self.date_from > self.date_to:
            raise ValueError("date_from is after date_to")

    @property
    def days(self) -> int:
        return (self.date_to - self.date_from).days + 1

    def covers(self, sold_at: datetime) -> bool:
        return self.date_from <= sale_business_date(sold_at) <= self.date_to

    def outside(self, *, file: str | None, row: int, column: str) -> Problem:
        return Problem(
            f"is outside {self.date_from.isoformat()} to {self.date_to.isoformat()}. "
            "Check --from and --to, or add --trim to drop such rows.",
            file=file,
            row=row,
            column=column,
        )


@dataclass(frozen=True)
class Taking:
    """One fact_takings row (docs/schema.md)."""

    transaction_id: str
    kind: Literal["sale", "refund"]
    sold_at: datetime
    item_name: str | None
    quantity: int | None
    amount_net_gbp: Decimal | None
    amount_gross_gbp: Decimal | None
    fees_gbp: Decimal | None
    extra: dict[str, Any]
    refunds: str | None = None  # the transaction a refund pays back, when the export says
    original_business_date: date | None = None  # filled when the refunded sale is known
    booking_reference: str | None = None  # the booking the payment is for (spec O18, O19)
    booking_provider: str | None = None  # till sales: SumUp's Booking Provider (O19)

    @property
    def business_date(self) -> date:
        return sale_business_date(self.sold_at)


@dataclass(frozen=True)
class TakingLine:
    """One fact_takings_item row (docs/schema.md)."""

    transaction_id: str
    line_no: int
    product_id: str | None
    item_name: str | None
    category: str | None
    quantity: int | None
    vat_rate: Decimal | None
    amount_net_gbp: Decimal | None
    vat_gbp: Decimal | None
    amount_gross_gbp: Decimal | None
    extra: dict[str, Any]


@dataclass(frozen=True)
class RawFile:
    """One file as received, minus personal columns: stored in raw_payload (R1.5, R9.1)."""

    label: str  # for raw_payload.request, for example "transactions file"
    rows: list[dict[str, Any]]


@dataclass(frozen=True)
class Booking:
    """One fact_booking row (docs/schema.md)."""

    booking_reference: str
    sold_at: datetime
    session_at: datetime | None
    session_end_at: datetime | None
    session_date: date
    cancelled: bool
    channel: str
    experience_id: str | None
    experience_name: str | None
    ticket_count: int | None
    attendee_count: int | None
    recorded_attendees: int | None
    has_voucher: bool
    payment_gbp: Decimal | None
    refunds_gbp: Decimal | None
    balance_gbp: Decimal | None
    customer_booking_fee_gbp: Decimal | None
    beyonk_fee_gbp: Decimal | None
    processing_fee_gbp: Decimal | None
    net_revenue_gbp: Decimal | None
    heard_about: str | None
    extra: dict[str, Any]

    @property
    def business_date(self) -> date:
        return sale_business_date(self.sold_at)


@dataclass(frozen=True)
class BookingLine:
    """One fact_booking_item row (docs/schema.md)."""

    booking_reference: str
    line_no: int
    kind: Literal["ticket", "addon"]
    item_name: str
    quantity: int


@dataclass(frozen=True)
class ParsedBookings:
    range: ImportRange
    bookings: list[Booking]
    lines: list[BookingLine]
    raw: RawFile
    trimmed: int = 0
    source: Literal["beyonk_bookings"] = "beyonk_bookings"


@dataclass(frozen=True)
class ParsedImport:
    source: Literal["beyonk", "sumup"]
    range: ImportRange
    takings: list[Taking]
    lines: list[TakingLine] = field(default_factory=list)
    raw: list[RawFile] = field(default_factory=list)
    skipped_voided: int = 0
    trimmed: int = 0


# --- what an import did ------------------------------------------------------------------


@dataclass(frozen=True)
class ImportResult:
    """Counts only, never figures (spec R5.2, R5.8): what `hub import` prints."""

    source: str
    date_from: date
    date_to: date
    new: int
    unchanged: int
    replaced: int
    removed: int
    skipped_voided: int = 0
    trimmed: int = 0
    lines: int | None = None  # till lines written; None for a source without lines

    @property
    def days(self) -> int:
        return (self.date_to - self.date_from).days + 1


def _n(count: int) -> str:
    return f"{count:,}"


def summary_lines(result: ImportResult) -> list[str]:
    """The text `hub import` prints after an import (wording agreed in the task 6 PR)."""
    day_word = "day" if result.days == 1 else "days"
    out = [
        f"Imported {result.source}: {result.date_from.isoformat()} to "
        f"{result.date_to.isoformat()} ({_n(result.days)} {day_word}).",
        f"Rows: {_n(result.new)} new, {_n(result.unchanged)} unchanged, "
        f"{_n(result.replaced)} replaced, {_n(result.removed)} removed (no longer in the file).",
    ]
    if result.skipped_voided:
        out.append(f"Skipped: {_n(result.skipped_voided)} voided sales.")
    if result.trimmed:
        out.append(f"Trimmed: {_n(result.trimmed)} rows outside the dates.")
    if result.lines is not None:
        out.append(f"Line items: {_n(result.lines)}.")
    return out


def failure_lines(lines: Sequence[str], total: int) -> list[str]:
    """The text `hub import` prints when a file can't be imported (spec R5.4).

    `lines` are problem_lines' output; `total` is how many problems there were.
    """
    head = "1 problem" if total == 1 else f"{_n(total)} problems"
    return [f"Nothing imported: {head}.", *lines]


def drop_outside[T](
    items: Sequence[T], rng: ImportRange, day_of: Callable[[T], date | None]
) -> tuple[list[T], int]:
    """With --trim, the items whose day is outside the range are dropped before they're
    checked, so importing a long export a month at a time needs a month's memory.

    An item whose day can't be read is kept, so its check reports it. Without --trim
    nothing is dropped here: rows outside the range are reported by the parser.
    """
    if not rng.trim:
        return list(items), 0
    kept = [i for i in items if (d := day_of(i)) is None or rng.date_from <= d <= rng.date_to]
    return kept, len(items) - len(kept)


def cell_day(read: Callable[[Any], date], value: str | None) -> date | None:
    """A cell's date by a value type's reader, or None when it can't be read."""
    try:
        return read(value or "")
    except PydanticCustomError:
        return None
