"""Read SumUp's Sales and Sales Items sheets, saved as CSV (docs/sumup-export-format.md,
validation rules 1-8).

Pure: both files' bytes and a range in, a ParsedImport out, or InvalidImportError listing
every problem in both files.
"""

from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from arcadehub.core.imports import (
    ClockTime,
    CsvFormat,
    CsvRecord,
    ImportRange,
    InvalidImportError,
    Money,
    OptionalCount,
    OptionalMoney,
    OptionalRate,
    OptionalText,
    ParsedImport,
    Problem,
    RawFile,
    RequiredText,
    Taking,
    TakingLine,
    UkDate,
    cell_day,
    drop_outside,
    mentions,
    non_empty,
    read_csv,
    read_uk_date,
    uk_local_to_utc,
    validate_rows,
)

SALES_FILE = "Sales file"
ITEMS_FILE = "Sales Items file"
HEADER_ROW = 5

SALES = CsvFormat(
    "SumUp Sales",
    (
        "Sale ID",
        "Sale Date",
        "Sale Time",
        "Sale Type",
        "Order Status",
        "Outlet",
        "Outlet Tag",
        "Customer Name",
        "Customer Email",
        "Receipt No",
        "Order No",
        "Goodeats Order Reference",
        "Register",
        "Staff",
        "Coupon Amount",
        "Promotion Amount",
        "Line Discount",
        "Sale Discount",
        "Quantity",
        "Net",
        "VAT",
        "Service Charge",
        "Delivery Charge",
        "Total",
        "Tips",
        "Goodeats Transaction fee",
        "Goodeats Refund",
        "Goodeats Refunded AT",
        "Covers",
        "Order Notes",
        "Split By",
        "Split For",
        "Eat-in/Takeaway",
        "Table No",
        "Table Opened At",
        "Table Opened By",
        "Table Opened At Register",
        "Table Billed At",
        "Table Billed By",
        "Booking Provider",
        "Booking Reference",
        "Fulfilment Type",
        "Collection/Dropoff point",
        "Goodeats Accepted At",
        "Goodeats Finished At",
        "Customer Group",
        "Donations",
    ),
    header_row=HEADER_ROW,
)
ITEMS = CsvFormat(
    "SumUp Sales Items",
    (
        "Sale ID",
        "Sale Date",
        "Sale Time",
        "Order Status",
        "Register",
        "Staff",
        "Product ID",
        "Product Name",
        "Category",
        "Item Type",
        "Quantity",
        "Unit Price",
        "Line Discount",
        "Sale Discount",
        "VAT Description",
        "VAT Rate",
        "Net",
        "VAT",
        "Total",
        "Eat-in/Takeaway",
        "Item Notes",
        "Promotion",
        "Account Code",
    ),
    header_row=HEADER_ROW,
)

# Personal or free text (spec R9.1). The notes become yes/no flags instead.
SALES_PERSONAL = (
    "Customer Name",
    "Customer Email",
    "Staff",
    "Table Opened By",
    "Table Billed By",
    "Order Notes",
)
ITEMS_PERSONAL = ("Staff", "Item Notes")
REFUND_FLAG = "order_note_mentions_refund"
PARTY_FLAG = "item_note_mentions_party"

_SALES_MAPPED = {"Sale ID", "Sale Date", "Sale Time", "Order Status", "Net", "Total", "Quantity"}
SALES_EXTRA = tuple(c for c in SALES.columns if c not in _SALES_MAPPED | set(SALES_PERSONAL))
_ITEMS_MAPPED = {
    "Sale ID",
    "Sale Date",
    "Sale Time",
    "Order Status",
    "Product ID",
    "Product Name",
    "Category",
    "Quantity",
    "VAT Rate",
    "Net",
    "VAT",
    "Total",
}
ITEMS_EXTRA = tuple(c for c in ITEMS.columns if c not in _ITEMS_MAPPED | set(ITEMS_PERSONAL))


class SaleRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    sale_id: RequiredText = Field(alias="Sale ID")
    sale_date: UkDate = Field(alias="Sale Date")
    sale_time: ClockTime = Field(alias="Sale Time")
    order_status: RequiredText = Field(alias="Order Status")
    quantity: OptionalCount = Field(default=None, alias="Quantity")
    net: Money = Field(alias="Net")
    vat: OptionalMoney = Field(default=None, alias="VAT")
    total: Money = Field(alias="Total")
    order_notes: OptionalText = Field(default=None, alias="Order Notes")


class ItemRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    sale_id: RequiredText = Field(alias="Sale ID")
    product_id: OptionalText = Field(default=None, alias="Product ID")
    product_name: OptionalText = Field(default=None, alias="Product Name")
    category: OptionalText = Field(default=None, alias="Category")
    quantity: OptionalCount = Field(default=None, alias="Quantity")
    vat_rate: OptionalRate = Field(default=None, alias="VAT Rate")
    net: Money = Field(alias="Net")
    vat: OptionalMoney = Field(default=None, alias="VAT")
    total: Money = Field(alias="Total")
    item_notes: OptionalText = Field(default=None, alias="Item Notes")


def parse(sales: bytes, items: bytes, rng: ImportRange) -> ParsedImport:
    problems: list[Problem] = []
    sale_records = _read(sales, SALES, SALES_FILE, ITEMS, problems)
    item_records = _read(items, ITEMS, ITEMS_FILE, SALES, problems)
    if problems:
        raise InvalidImportError(problems)  # a file's layout is wrong: rows aren't read
    if not sale_records:
        raise InvalidImportError([Problem("has no rows.", file=SALES_FILE)])

    all_ids: set[str] = {r.values.get("Sale ID", "").strip() for r in sale_records}
    inside, trimmed = drop_outside(
        sale_records, rng, lambda r: cell_day(read_uk_date, r.values.get("Sale Date"))
    )
    inside_ids = {r.values.get("Sale ID", "").strip() for r in inside}
    item_inside = [
        r
        for r in item_records
        if (sale := r.values.get("Sale ID", "").strip()) in inside_ids or sale not in all_ids
    ]
    sale_rows, sale_problems = validate_rows(inside, SaleRow, file=SALES_FILE)
    item_rows, item_problems = validate_rows(item_inside, ItemRow, file=ITEMS_FILE)

    takings: list[Taking] = []
    kept: set[str] = set()
    seen: set[str] = set()
    voided = 0
    for record, row in sale_rows:
        r = record.row
        if row.sale_id in seen:
            sale_problems.append(Problem("is repeated.", file=SALES_FILE, row=r, column="Sale ID"))
        seen.add(row.sale_id)
        if row.order_status not in ("COMPLETED", "VOIDED"):
            sale_problems.append(
                Problem("isn't COMPLETED or VOIDED.", file=SALES_FILE, row=r, column="Order Status")
            )
            continue
        try:
            sold_at = uk_local_to_utc(row.sale_date, row.sale_time)
        except ValueError:
            sale_problems.append(
                Problem(
                    "doesn't exist in UK time (the clocks went forward).",
                    file=SALES_FILE,
                    row=r,
                    column="Sale Time",
                )
            )
            continue
        if not rng.covers(sold_at):
            if rng.trim:
                trimmed += 1
                continue
            sale_problems.append(rng.outside(file=SALES_FILE, row=r, column="Sale Date"))
            continue
        if row.order_status == "VOIDED":
            voided += 1
            continue
        kind: Literal["sale", "refund"] = "refund" if row.total < 0 else "sale"
        extra: dict[str, object] = dict(non_empty(record.values, SALES_EXTRA))
        if row.vat is not None:
            extra["VAT"] = str(row.vat)
        extra[REFUND_FLAG] = mentions(row.order_notes, "refund")
        takings.append(
            Taking(
                transaction_id=row.sale_id,
                kind=kind,
                sold_at=sold_at,
                item_name=None,  # a till sale's products are its lines
                quantity=row.quantity,
                amount_net_gbp=row.net,
                amount_gross_gbp=row.total,
                fees_gbp=None,
                extra=extra,
                booking_reference=_cell(record, "Booking Reference"),
                booking_provider=_cell(record, "Booking Provider"),
            )
        )
        kept.add(row.sale_id)

    lines: list[TakingLine] = []
    line_numbers: dict[str, int] = defaultdict(int)
    for record, item in item_rows:
        if item.sale_id not in all_ids:
            item_problems.append(
                Problem(
                    "isn't a sale in the Sales file.",
                    file=ITEMS_FILE,
                    row=record.row,
                    column="Sale ID",
                )
            )
            continue
        if item.sale_id not in kept:
            continue  # its sale was voided, trimmed or invalid
        line_numbers[item.sale_id] += 1
        line_extra: dict[str, object] = dict(non_empty(record.values, ITEMS_EXTRA))
        line_extra[PARTY_FLAG] = mentions(item.item_notes, "party")
        lines.append(
            TakingLine(
                transaction_id=item.sale_id,
                line_no=line_numbers[item.sale_id],
                product_id=item.product_id,
                item_name=item.product_name,
                category=item.category,
                quantity=item.quantity,
                vat_rate=item.vat_rate,
                amount_net_gbp=item.net,
                vat_gbp=item.vat,
                amount_gross_gbp=item.total,
                extra=line_extra,
            )
        )

    problems = sorted(sale_problems, key=lambda p: p.row or 0) + sorted(
        item_problems, key=lambda p: p.row or 0
    )
    if problems:
        raise InvalidImportError(problems)
    del sale_rows, item_rows  # a first import can be months of rows: free the models
    raw = [
        RawFile("Sales file", [_raw(rec.values, SALES_PERSONAL) for rec in sale_records]),
        RawFile("Sales Items file", [_raw(rec.values, ITEMS_PERSONAL) for rec in item_records]),
    ]
    return ParsedImport(
        "sumup", rng, takings, lines=lines, raw=raw, skipped_voided=voided, trimmed=trimmed
    )


def _read(
    data: bytes, fmt: CsvFormat, file: str, other: CsvFormat, problems: list[Problem]
) -> list[CsvRecord]:
    try:
        return read_csv(data, fmt, file=file, other=[other])
    except InvalidImportError as e:
        problems.extend(e.problems)
        return []


def _raw(values: dict[str, str], personal: tuple[str, ...]) -> dict[str, object]:
    """The row minus its personal columns, with the notes' flag in place of the notes (R9.1).

    Changes the record in place rather than copying it: the rows are done with by now, and
    a copy of months of rows would double the memory an import needs.
    """
    row: dict[str, object] = values  # type: ignore[assignment]
    if "Order Notes" in personal:
        row[REFUND_FLAG] = mentions(values.get("Order Notes"), "refund")
    if "Item Notes" in personal:
        row[PARTY_FLAG] = mentions(values.get("Item Notes"), "party")
    for column in personal:
        row.pop(column, None)
    return row


def _cell(record: CsvRecord, column: str) -> str | None:
    """A cell's value, as extra_json holds it, or None when it's empty."""
    return record.values.get(column, "").strip() or None
