"""Read Beyonk's transactions export (docs/beyonk-export-format.md, validation rules 1-10).

Pure: bytes and a range in, a ParsedImport out, or InvalidImportError listing every problem.
"""

from dataclasses import replace
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from arcadehub.core.calendar import sale_business_date
from arcadehub.core.imports import (
    CsvFormat,
    CsvRecord,
    ImportRange,
    InvalidImportError,
    Money,
    OptionalMoney,
    OptionalText,
    ParsedImport,
    Problem,
    RawFile,
    RequiredText,
    Taking,
    UtcTime,
    booking_reference_in,
    cell_day,
    drop_outside,
    non_empty,
    read_csv,
    read_utc_time,
    validate_rows,
    without,
)

FORMAT = CsvFormat(
    "Beyonk transactions",
    (
        "type",
        "created_utc",
        "created_local",
        "transaction_id",
        "source_transaction_id",
        "customer_name",
        "customer_email",
        "currency",
        "amount",
        "payment_processor",
        "net_processing_fee",
        "net_beyonk_fee",
        "beyonk_vat",
        "gross_fees",
        "net_revenue",
        "description",
        "payout_id",
        "payout_arrival",
    ),
)
PERSONAL = ("customer_name", "customer_email")
EXTRA = (
    "source_transaction_id",
    "payment_processor",
    "net_processing_fee",
    "net_beyonk_fee",
    "beyonk_vat",
    "net_revenue",
    "payout_id",
    "payout_arrival",
)


class BeyonkRow(BaseModel):
    """One row, as the format doc types it. An empty cell is absent, so optional fields
    default to None."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    type: RequiredText
    created_utc: UtcTime
    transaction_id: RequiredText
    source_transaction_id: OptionalText = None
    currency: RequiredText
    amount: Money
    net_processing_fee: OptionalMoney = None
    net_beyonk_fee: OptionalMoney = None
    beyonk_vat: OptionalMoney = None
    gross_fees: OptionalMoney = None
    net_revenue: OptionalMoney = None
    description: OptionalText = None


def parse(data: bytes, rng: ImportRange) -> ParsedImport:
    records = read_csv(data, FORMAT)
    if not records:
        raise InvalidImportError([Problem("The file has no rows.")])
    inside, trimmed = drop_outside(records, rng, _day)
    rows, problems = validate_rows(inside, BeyonkRow)

    seen: set[str] = set()
    takings: list[Taking] = []
    for record, row in rows:
        r = record.row
        kind: Literal["sale", "refund"]
        if row.type == "charge":
            kind = "sale"
        elif row.type == "refund":
            kind = "refund"
        else:
            problems.append(Problem("isn't charge or refund.", row=r, column="type"))
            continue
        if row.transaction_id in seen:
            problems.append(Problem("is repeated.", row=r, column="transaction_id"))
        seen.add(row.transaction_id)
        if row.currency.lower() != "gbp":
            problems.append(Problem("isn't gbp. Only GBP is supported.", row=r, column="currency"))
        if kind == "sale" and row.amount < 0:
            problems.append(Problem("is negative on a charge.", row=r, column="amount"))
        if kind == "refund" and row.amount > 0:
            problems.append(Problem("is positive on a refund.", row=r, column="amount"))
        if kind == "refund" and row.source_transaction_id is None:
            problems.append(Problem("is empty on a refund.", row=r, column="source_transaction_id"))
        if not rng.covers(row.created_utc):
            if rng.trim:
                trimmed += 1
                continue
            problems.append(rng.outside(file=None, row=r, column="created_utc"))
            continue
        takings.append(
            Taking(
                transaction_id=row.transaction_id,
                kind=kind,
                sold_at=row.created_utc,
                item_name=row.description,
                quantity=None,
                amount_net_gbp=None,  # no ex-VAT amount in this export (spec R3.4)
                amount_gross_gbp=row.amount,
                fees_gbp=row.gross_fees,
                extra=non_empty(record.values, EXTRA),
                refunds=row.source_transaction_id if kind == "refund" else None,
                booking_reference=booking_reference_in(row.description),
            )
        )
    if problems:
        raise InvalidImportError(sorted(problems, key=lambda p: p.row or 0))

    # A refund of a charge in the same file gets that charge's date here; a charge
    # imported earlier is looked up when the import is written.
    charge_dates = {t.transaction_id: t.business_date for t in takings if t.kind == "sale"}
    takings = [
        replace(t, original_business_date=charge_dates[t.refunds])
        if t.refunds is not None and t.refunds in charge_dates
        else t
        for t in takings
    ]
    raw = RawFile("transactions file", [without(rec.values, PERSONAL) for rec in records])
    return ParsedImport("beyonk", rng, takings, raw=[raw], trimmed=trimmed)


def _day(record: CsvRecord) -> date | None:
    """A row's UK date for --trim, or None if created_utc can't be read."""
    return cell_day(_uk_day, record.values.get("created_utc"))


def _uk_day(value: Any) -> date:
    return sale_business_date(read_utc_time(value))
