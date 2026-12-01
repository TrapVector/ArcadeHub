"""Write a parsed import into the store, as the ingest role (spec R5.2, R5.7, R5.8, R1.5).

One transaction per import: everything is written, or nothing is. Imports of the same
source are serialized by an advisory lock, so two can't interleave their replacements.
"""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from arcadehub.core.calendar import calendar_rows, london_days_bounds
from arcadehub.core.imports import ImportRange, ImportResult, ParsedImport, Taking
from arcadehub.db.calendar import ensure_calendar
from arcadehub.db.health import CONNECT_TIMEOUT_S, DatabaseUnavailableError

UNIT_ID = "hemel"
# Generous: a first import can be months of rows. Cloud Run's request limit is longer.
IMPORT_STATEMENT_TIMEOUT_S = 120
_LOCK_BASE = 6_000_000  # advisory lock key per source: _LOCK_BASE + a small number
_LOCKS = {"beyonk": 1, "sumup": 2, "beyonk_bookings": 3}


@contextmanager
def ingest_session(
    url: str, *, connect_timeout_s: int = CONNECT_TIMEOUT_S
) -> Iterator[psycopg.Connection]:
    """One transaction as the ingest login, committed on success, rolled back on error.

    Raises DatabaseUnavailableError, with no connection details, if the database can't be
    reached or the connection drops.
    """
    try:
        conn = psycopg.connect(url, connect_timeout=connect_timeout_s)
    except psycopg.OperationalError:
        raise DatabaseUnavailableError() from None
    try:
        with conn:
            conn.execute(f"SET LOCAL statement_timeout = {IMPORT_STATEMENT_TIMEOUT_S * 1000}")
            yield conn
    except psycopg.OperationalError:
        raise DatabaseUnavailableError() from None


def write_import(conn: psycopg.Connection, parsed: ParsedImport, *, now: datetime) -> ImportResult:
    """Replace the import's range with the file's rows, and record the run (R1.6)."""
    rng, source = parsed.range, parsed.source
    lock_source(conn, source)
    run_id = start_run(conn, source, rng, now)
    raw_ids = [store_raw(conn, source, run_id, now, f.label, f.rows, rng) for f in parsed.raw]
    takings_raw = raw_ids[0]
    lines_raw = raw_ids[-1]

    takings = _with_original_dates(conn, source, parsed.takings)
    days = {t.business_date for t in takings} | {
        t.original_business_date for t in takings if t.original_business_date is not None
    }
    ensure_days(conn, rng, days)

    ids = [t.transaction_id for t in takings]
    removed = _remove_missing(conn, source, rng, ids)
    new, replaced = _upsert(conn, source, takings, run_id, takings_raw)
    _date_earlier_refunds(conn, source, [t.transaction_id for t in takings if t.kind == "sale"])
    lines = _replace_lines(conn, parsed, run_id, lines_raw) if source == "sumup" else None

    result = ImportResult(
        source=source,
        date_from=rng.date_from,
        date_to=rng.date_to,
        new=new,
        unchanged=len(takings) - new - replaced,
        replaced=replaced,
        removed=removed,
        skipped_voided=parsed.skipped_voided,
        trimmed=parsed.trimmed,
        lines=lines,
    )
    finish_run(conn, run_id, result, now)
    return result


def lock_source(conn: psycopg.Connection, source: str) -> None:
    """Imports of the same source wait for each other, so replacements don't interleave."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_BASE + _LOCKS[source],))


def finish_run(conn: psycopg.Connection, run_id: int, result: ImportResult, now: datetime) -> None:
    conn.execute(
        "UPDATE sync_log SET finished_at = %s, status = 'success', rows_inserted = %s,"
        " rows_updated = %s, rows_deleted = %s WHERE sync_run_id = %s",
        (now, result.new, result.replaced, result.removed, run_id),
    )


def ensure_days(conn: psycopg.Connection, rng: ImportRange, days: set[date]) -> None:
    """R6.2: calendar rows for the range and for any other day a row needs."""
    ensure_calendar(conn, calendar_rows(UNIT_ID, rng.date_from, rng.date_to, {}))
    for day in sorted(days):
        if not rng.date_from <= day <= rng.date_to:
            ensure_calendar(conn, calendar_rows(UNIT_ID, day, day, {}))


def record_failed_import(
    conn: psycopg.Connection,
    source: str,
    rng: ImportRange,
    *,
    now: datetime,
    error_type: str,
    summary: str,
) -> None:
    """A run that wrote nothing (R1.6). `summary` must hold no values from the file."""
    conn.execute(
        "INSERT INTO sync_log (unit_id, source, run_kind, started_at, finished_at, date_from,"
        " date_to, status, rows_inserted, rows_updated, rows_deleted, error_type, error_summary)"
        " VALUES (%s, %s, 'import', %s, %s, %s, %s, 'failed', 0, 0, 0, %s, %s)",
        (UNIT_ID, source, now, now, rng.date_from, rng.date_to, error_type, summary),
    )


def start_run(conn: psycopg.Connection, source: str, rng: ImportRange, now: datetime) -> int:
    row = conn.execute(
        "INSERT INTO sync_log (unit_id, source, run_kind, started_at, date_from, date_to, status)"
        " VALUES (%s, %s, 'import', %s, %s, %s, 'running') RETURNING sync_run_id",
        (UNIT_ID, source, now, rng.date_from, rng.date_to),
    ).fetchone()
    assert row is not None
    return int(row[0])


def store_raw(
    conn: psycopg.Connection,
    source: str,
    run_id: int,
    now: datetime,
    label: str,
    rows: list[dict[str, Any]],
    rng: ImportRange,
) -> int:
    """R1.5: the file as received, minus personal columns (already removed by the parser)."""
    body = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    request = f"{label}, {rng.date_from.isoformat()} to {rng.date_to.isoformat()}"
    if rng.trim:
        request += ", trimmed"
    row = conn.execute(
        "INSERT INTO raw_payload (unit_id, source, sync_run_id, received_at, request, payload,"
        " sha256) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s) RETURNING raw_payload_id",
        (UNIT_ID, source, run_id, now, request, body, hashlib.sha256(body.encode()).hexdigest()),
    ).fetchone()
    assert row is not None
    return int(row[0])


def _with_original_dates(
    conn: psycopg.Connection, source: str, takings: list[Taking]
) -> list[Taking]:
    """R5.7: a refund whose sale was imported earlier gets that sale's business date."""
    wanted = sorted(
        {t.refunds for t in takings if t.refunds is not None and t.original_business_date is None}
    )
    if not wanted:
        return takings
    found: dict[str, date] = dict(
        conn.execute(
            "SELECT transaction_id, business_date FROM fact_takings"
            " WHERE source = %s AND transaction_id = ANY(%s)",
            (source, wanted),
        ).fetchall()
    )
    return [
        replace(t, original_business_date=found[t.refunds])
        if t.refunds in found and t.original_business_date is None
        else t
        for t in takings
    ]


def _date_earlier_refunds(conn: psycopg.Connection, source: str, sales: list[str]) -> None:
    """R5.7: refunds stored before their sale was imported get the sale's date now.

    So a long export imported a month at a time ends the same whatever the order.
    """
    conn.execute(
        "UPDATE fact_takings r SET original_business_date = s.business_date"
        " FROM fact_takings s"
        " WHERE r.source = %s AND s.source = r.source AND r.kind = 'refund'"
        " AND r.original_business_date IS NULL"
        " AND s.transaction_id = r.extra_json->>'source_transaction_id'"
        " AND s.transaction_id = ANY(%s)",
        (source, sales),
    )


def _remove_missing(
    conn: psycopg.Connection, source: str, rng: ImportRange, keep: list[str]
) -> int:
    """R5.8: stored rows in the range that the file no longer has. Their lines go too."""
    start, end = london_days_bounds(rng.date_from, rng.date_to)
    cur = conn.execute(
        "DELETE FROM fact_takings WHERE source = %s AND sold_at >= %s AND sold_at < %s"
        " AND NOT (transaction_id = ANY(%s))",
        (source, start, end, keep),
    )
    return cur.rowcount


_UPSERT = """
INSERT INTO fact_takings (
    unit_id, source, transaction_id, kind, sold_at, business_date, original_business_date,
    item_name, quantity, amount_net_gbp, amount_gross_gbp, fees_gbp, extra_json,
    booking_reference, booking_provider, sync_run_id, raw_payload_id
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (source, transaction_id) DO UPDATE SET
    kind = EXCLUDED.kind,
    sold_at = EXCLUDED.sold_at,
    business_date = EXCLUDED.business_date,
    original_business_date = EXCLUDED.original_business_date,
    item_name = EXCLUDED.item_name,
    quantity = EXCLUDED.quantity,
    amount_net_gbp = EXCLUDED.amount_net_gbp,
    amount_gross_gbp = EXCLUDED.amount_gross_gbp,
    fees_gbp = EXCLUDED.fees_gbp,
    extra_json = EXCLUDED.extra_json,
    booking_reference = EXCLUDED.booking_reference,
    booking_provider = EXCLUDED.booking_provider,
    sync_run_id = EXCLUDED.sync_run_id,
    raw_payload_id = EXCLUDED.raw_payload_id
WHERE (
    fact_takings.kind, fact_takings.sold_at, fact_takings.business_date,
    fact_takings.original_business_date, fact_takings.item_name, fact_takings.quantity,
    fact_takings.amount_net_gbp, fact_takings.amount_gross_gbp, fact_takings.fees_gbp,
    fact_takings.extra_json, fact_takings.booking_reference, fact_takings.booking_provider
) IS DISTINCT FROM (
    EXCLUDED.kind, EXCLUDED.sold_at, EXCLUDED.business_date, EXCLUDED.original_business_date,
    EXCLUDED.item_name, EXCLUDED.quantity, EXCLUDED.amount_net_gbp, EXCLUDED.amount_gross_gbp,
    EXCLUDED.fees_gbp, EXCLUDED.extra_json, EXCLUDED.booking_reference,
    EXCLUDED.booking_provider
)
RETURNING (xmax = 0) AS inserted
"""


def _upsert(
    conn: psycopg.Connection, source: str, takings: list[Taking], run_id: int, raw_id: int
) -> tuple[int, int]:
    """R5.2: one row per source ID. Returns (new, replaced); an unchanged row isn't touched."""
    new = replaced = 0
    with conn.cursor() as cur:
        cur.executemany(
            _UPSERT,
            [
                (
                    UNIT_ID,
                    source,
                    t.transaction_id,
                    t.kind,
                    t.sold_at,
                    t.business_date,
                    t.original_business_date,
                    t.item_name,
                    t.quantity,
                    t.amount_net_gbp,
                    t.amount_gross_gbp,
                    t.fees_gbp,
                    Jsonb(t.extra),
                    t.booking_reference,
                    t.booking_provider,
                    run_id,
                    raw_id,
                )
                for t in takings
            ],
            returning=True,
        )
        while True:
            for (inserted,) in cur.fetchall():
                if inserted:
                    new += 1
                else:
                    replaced += 1
            if not cur.nextset():
                break
    return new, replaced


def _replace_lines(conn: psycopg.Connection, parsed: ParsedImport, run_id: int, raw_id: int) -> int:
    """Each imported sale's lines are the file's lines (docs/sumup-export-format.md)."""
    ids = [t.transaction_id for t in parsed.takings]
    conn.execute(
        "DELETE FROM fact_takings_item WHERE source = %s AND transaction_id = ANY(%s)",
        (parsed.source, ids),
    )
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fact_takings_item (unit_id, source, transaction_id, line_no, product_id,"
            " item_name, category, quantity, vat_rate, amount_net_gbp, vat_gbp, amount_gross_gbp,"
            " extra_json, sync_run_id, raw_payload_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    UNIT_ID,
                    parsed.source,
                    ln.transaction_id,
                    ln.line_no,
                    ln.product_id,
                    ln.item_name,
                    ln.category,
                    ln.quantity,
                    ln.vat_rate,
                    ln.amount_net_gbp,
                    ln.vat_gbp,
                    ln.amount_gross_gbp,
                    Jsonb(ln.extra),
                    run_id,
                    raw_id,
                )
                for ln in parsed.lines
            ],
        )
    return len(parsed.lines)
