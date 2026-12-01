"""Write a parsed bookings export into the store, as the ingest role (spec R5.2, R5.3, R5.7,
R5.8, R1.5; docs/beyonk-bookings-export-format.md).

One transaction per import, as for takings (db/takings.py), whose run, raw-copy and
calendar steps it shares.
"""

from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

from arcadehub.core.calendar import london_days_bounds
from arcadehub.core.imports import Booking, ImportResult, ParsedBookings
from arcadehub.db.takings import (
    UNIT_ID,
    ensure_days,
    finish_run,
    lock_source,
    start_run,
    store_raw,
)

# Every stored column but the keys, the run and paid_at_till (generated from channel).
_COLUMNS = (
    "sold_at",
    "business_date",
    "session_at",
    "session_end_at",
    "session_date",
    "cancelled",
    "channel",
    "experience_id",
    "experience_name",
    "ticket_count",
    "attendee_count",
    "recorded_attendees",
    "has_voucher",
    "payment_gbp",
    "refunds_gbp",
    "balance_gbp",
    "customer_booking_fee_gbp",
    "beyonk_fee_gbp",
    "processing_fee_gbp",
    "net_revenue_gbp",
    "heard_about",
    "extra_json",
)

_UPSERT = f"""
INSERT INTO fact_booking (
    unit_id, source, booking_reference, {", ".join(_COLUMNS)}, sync_run_id, raw_payload_id
) VALUES ({", ".join(["%s"] * (len(_COLUMNS) + 5))})
ON CONFLICT (source, booking_reference) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in _COLUMNS)},
    sync_run_id = EXCLUDED.sync_run_id,
    raw_payload_id = EXCLUDED.raw_payload_id
WHERE ({", ".join(f"fact_booking.{c}" for c in _COLUMNS)})
    IS DISTINCT FROM ({", ".join(f"EXCLUDED.{c}" for c in _COLUMNS)})
RETURNING booking_reference, (xmax = 0) AS inserted
"""


def write_bookings(
    conn: psycopg.Connection, parsed: ParsedBookings, *, now: datetime
) -> ImportResult:
    """Replace the import's range with the file's bookings and their lines (R5.8)."""
    rng, source = parsed.range, parsed.source
    lock_source(conn, source)
    run_id = start_run(conn, source, rng, now)
    raw_id = store_raw(conn, source, run_id, now, parsed.raw.label, parsed.raw.rows, rng)
    bookings = parsed.bookings
    ensure_days(conn, rng, {b.business_date for b in bookings} | {b.session_date for b in bookings})

    removed = _remove_missing(conn, parsed)
    lines_changed = _bookings_with_changed_lines(conn, parsed)
    written = _upsert(conn, source, bookings, run_id, raw_id)
    new = sum(written.values())
    # A booking whose only change is its lines is replaced too, and marked with this run.
    lines_only = sorted(lines_changed - set(written))
    if lines_only:
        conn.execute(
            "UPDATE fact_booking SET sync_run_id = %s, raw_payload_id = %s"
            " WHERE source = %s AND booking_reference = ANY(%s)",
            (run_id, raw_id, source, lines_only),
        )
    replaced = len(written) - new + len(lines_only)
    lines = _replace_lines(conn, parsed, run_id, raw_id)
    result = ImportResult(
        source=source,
        date_from=rng.date_from,
        date_to=rng.date_to,
        new=new,
        unchanged=len(bookings) - new - replaced,
        replaced=replaced,
        removed=removed,
        trimmed=parsed.trimmed,
        lines=lines,
    )
    finish_run(conn, run_id, result, now)
    return result


def _remove_missing(conn: psycopg.Connection, parsed: ParsedBookings) -> int:
    """R5.8: stored bookings made in the range that the file no longer has. Lines go too."""
    start, end = london_days_bounds(parsed.range.date_from, parsed.range.date_to)
    cur = conn.execute(
        "DELETE FROM fact_booking WHERE source = %s AND sold_at >= %s AND sold_at < %s"
        " AND NOT (booking_reference = ANY(%s))",
        (parsed.source, start, end, [b.booking_reference for b in parsed.bookings]),
    )
    return cur.rowcount


def _values(b: Booking) -> tuple[object, ...]:
    return (
        b.sold_at,
        b.business_date,
        b.session_at,
        b.session_end_at,
        b.session_date,
        b.cancelled,
        b.channel,
        b.experience_id,
        b.experience_name,
        b.ticket_count,
        b.attendee_count,
        b.recorded_attendees,
        b.has_voucher,
        b.payment_gbp,
        b.refunds_gbp,
        b.balance_gbp,
        b.customer_booking_fee_gbp,
        b.beyonk_fee_gbp,
        b.processing_fee_gbp,
        b.net_revenue_gbp,
        b.heard_about,
        Jsonb(b.extra),
    )


def _bookings_with_changed_lines(conn: psycopg.Connection, parsed: ParsedBookings) -> set[str]:
    """The stored bookings in the file whose lines differ from the file's."""
    stored: dict[str, list[tuple[object, ...]]] = {}
    for ref, *line in conn.execute(
        "SELECT booking_reference, line_no, kind, item_name, quantity FROM fact_booking_item"
        " WHERE source = %s AND booking_reference = ANY(%s) ORDER BY 1, 2",
        (parsed.source, [b.booking_reference for b in parsed.bookings]),
    ).fetchall():
        stored.setdefault(ref, []).append(tuple(line))
    incoming: dict[str, list[tuple[object, ...]]] = {}
    for ln in parsed.lines:
        incoming.setdefault(ln.booking_reference, []).append(
            (ln.line_no, ln.kind, ln.item_name, ln.quantity)
        )
    return {
        b.booking_reference
        for b in parsed.bookings
        if stored.get(b.booking_reference, []) != incoming.get(b.booking_reference, [])
    }


def _upsert(
    conn: psycopg.Connection, source: str, bookings: list[Booking], run_id: int, raw_id: int
) -> dict[str, bool]:
    """R5.2: one row per booking reference. Returns each written booking and whether it's
    new; an unchanged booking isn't touched or returned."""
    written: dict[str, bool] = {}
    with conn.cursor() as cur:
        cur.executemany(
            _UPSERT,
            [(UNIT_ID, source, b.booking_reference, *_values(b), run_id, raw_id) for b in bookings],
            returning=True,
        )
        while True:
            for ref, inserted in cur.fetchall():
                written[ref] = inserted
            if not cur.nextset():
                break
    return written


def _replace_lines(
    conn: psycopg.Connection, parsed: ParsedBookings, run_id: int, raw_id: int
) -> int:
    """Each imported booking's lines are the file's lines."""
    conn.execute(
        "DELETE FROM fact_booking_item WHERE source = %s AND booking_reference = ANY(%s)",
        (parsed.source, [b.booking_reference for b in parsed.bookings]),
    )
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fact_booking_item (unit_id, source, booking_reference, line_no, kind,"
            " item_name, quantity, sync_run_id, raw_payload_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    UNIT_ID,
                    parsed.source,
                    ln.booking_reference,
                    ln.line_no,
                    ln.kind,
                    ln.item_name,
                    ln.quantity,
                    run_id,
                    raw_id,
                )
                for ln in parsed.lines
            ],
        )
    return len(parsed.lines)
