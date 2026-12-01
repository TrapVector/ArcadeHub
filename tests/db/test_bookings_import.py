"""Writing a bookings import (db/bookings.py), as the ingest role, and reading it back as
Claude does: spec R1.5, R1.6, R5.2, R5.3, R5.7, R5.8, R5.10, R6.2, R9.1, O19, and the
task 6b "Done when" checks on synthetic files.
"""

import csv
import io
import json
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg

from arcadehub.core.imports import ImportRange, ImportResult
from arcadehub.db.bookings import write_bookings
from arcadehub.db.sources import source_statuses
from arcadehub.db.takings import write_import
from arcadehub.sources.beyonk_bookings_csv import parse as bookings
from arcadehub.sources.beyonk_csv import parse as beyonk
from arcadehub.sources.sumup_csv import parse as sumup

FIXTURES = Path(__file__).parents[1] / "fixtures"
BOOKINGS = (FIXTURES / "beyonk" / "bookings.csv").read_bytes()
TRANSACTIONS = (FIXTURES / "beyonk" / "transactions.csv").read_bytes()
SALES = (FIXTURES / "sumup" / "sales.csv").read_bytes()
ITEMS = (FIXTURES / "sumup" / "items.csv").read_bytes()
WEEK = ImportRange(date(2026, 11, 2), date(2026, 11, 8))
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def as_ingest(db: psycopg.Connection) -> None:
    db.execute("RESET ROLE")
    db.execute("SET LOCAL ROLE arcadehub_ingest")


def as_reader(db: psycopg.Connection) -> None:
    db.execute("RESET ROLE")
    db.execute("SET LOCAL ROLE arcadehub_reader")


def import_bookings(
    db: psycopg.Connection, data: bytes = BOOKINGS, rng: ImportRange = WEEK
) -> ImportResult:
    as_ingest(db)
    return write_bookings(db, bookings.parse(data, rng), now=NOW)


def import_transactions(db: psycopg.Connection) -> None:
    as_ingest(db)
    write_import(db, beyonk.parse(TRANSACTIONS, WEEK), now=NOW)


def edit(row: int, column: str, value: str, data: bytes = BOOKINGS) -> bytes:
    rows = list(csv.reader(io.StringIO(data.decode(), newline="")))
    rows[row - 1][rows[0].index(column)] = value
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows(rows)
    return out.getvalue().encode()


def without_row(row: int, data: bytes = BOOKINGS) -> bytes:
    rows = list(csv.reader(io.StringIO(data.decode(), newline="")))
    del rows[row - 1]
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows(rows)
    return out.getvalue().encode()


def counts(db: psycopg.Connection) -> tuple[dict[date, int], int]:
    per_day: dict[date, int] = dict(
        db.execute(
            "SELECT business_date, count(*) FROM fact_booking GROUP BY 1",
        ).fetchall()
    )
    row = db.execute("SELECT count(*) FROM fact_booking_item").fetchone()
    assert row is not None
    return per_day, row[0]


# --- R5.2: importing twice changes nothing ------------------------------------------------


def test_r5_2_importing_the_bookings_file_twice_leaves_every_days_row_count_unchanged(
    db: psycopg.Connection,
) -> None:
    first = import_bookings(db)
    assert (first.new, first.unchanged, first.replaced, first.removed, first.lines) == (
        5,
        0,
        0,
        0,
        9,
    )
    before = counts(db)
    second = import_bookings(db)
    assert (second.new, second.unchanged, second.replaced, second.removed, second.lines) == (
        0,
        5,
        0,
        0,
        9,
    )
    assert counts(db) == before


def test_r5_2_a_changed_booking_is_replaced_not_duplicated(db: psycopg.Connection) -> None:
    import_bookings(db)
    result = import_bookings(db, edit(3, "addons", "Synthetic Slush: 4"))
    assert (result.new, result.unchanged, result.replaced) == (0, 4, 1)
    lines = db.execute(
        "SELECT line_no, kind, item_name, quantity FROM fact_booking_item"
        " WHERE booking_reference = 'syn002' ORDER BY 1"
    ).fetchall()
    assert lines == [(1, "ticket", "Party Guest", 8), (2, "addon", "Synthetic Slush", 4)]


# --- R5.7: cancellations ---------------------------------------------------------------------


def test_r5_7_a_booking_cancelled_since_the_last_import_is_kept_and_marked(
    db: psycopg.Connection,
) -> None:
    import_bookings(db)
    result = import_bookings(db, edit(6, "cancelled", "yes"))
    assert (result.replaced, result.removed) == (1, 0)
    as_reader(db)
    rows: dict[str, bool] = dict(
        db.execute("SELECT booking_reference, cancelled FROM v_bookings").fetchall()
    )
    assert rows == {
        "syn001": True,
        "syn002": False,
        "syn003": False,
        "syn005": False,
        "syn006": True,
    }


# --- R5.8: the range replaces what's stored ----------------------------------------------------


def test_r5_8_a_booking_gone_from_a_newer_file_is_removed_with_its_lines(
    db: psycopg.Connection,
) -> None:
    import_bookings(db)
    result = import_bookings(db, without_row(6))  # syn006
    assert (result.new, result.unchanged, result.removed, result.lines) == (0, 4, 1, 7)
    gone = db.execute(
        "SELECT count(*) FROM fact_booking_item WHERE booking_reference = 'syn006'"
    ).fetchone()
    assert gone == (0,)


def test_r5_8_bookings_made_outside_the_range_are_untouched(db: psycopg.Connection) -> None:
    import_bookings(db)
    short = ImportRange(date(2026, 11, 2), date(2026, 11, 7), trim=True)
    result = import_bookings(db, without_row(2), short)  # without syn001
    assert (result.removed, result.trimmed) == (1, 1)
    refs = {r[0] for r in db.execute("SELECT booking_reference FROM fact_booking").fetchall()}
    assert refs == {"syn002", "syn003", "syn005", "syn006"}  # syn003 was made on the 8th


def test_r5_8_other_sources_are_never_touched(db: psycopg.Connection) -> None:
    import_transactions(db)
    import_bookings(db)
    import_bookings(db, without_row(2))
    row = db.execute("SELECT count(*) FROM fact_takings WHERE source = 'beyonk'").fetchone()
    assert row == (5,)


# --- R6.2: calendar --------------------------------------------------------------------------


def test_r6_2_future_session_dates_get_calendar_rows(db: psycopg.Connection) -> None:
    import_bookings(db)
    as_reader(db)
    row = db.execute(
        "SELECT c.date FROM v_bookings b JOIN v_calendar c ON c.date = b.session_date"
        " WHERE b.booking_reference = 'syn003'"
    ).fetchone()
    assert row == (date(2026, 12, 6),)


# --- R1.5, R1.6, R9.1, R5.10 ---------------------------------------------------------------


def test_r1_5_r9_1_the_raw_copy_is_stored_without_personal_data(db: psycopg.Connection) -> None:
    import_bookings(db)
    raw = db.execute(
        "SELECT request, payload FROM raw_payload WHERE source = 'beyonk_bookings'"
    ).fetchall()
    assert len(raw) == 1
    request, payload = raw[0]
    assert request == "bookings file, 2026-11-02 to 2026-11-08"
    assert len(payload) == 5
    text = json.dumps(payload)
    for personal in ("Test Person", "example.com", "+44", "Test Street", "cus_SYN", "SYNVOUCHER"):
        assert personal not in text, personal
    stored = db.execute("SELECT extra_json FROM fact_booking").fetchall()
    assert "question" not in json.dumps([r[0] for r in stored])


def test_r1_6_r5_10_a_run_is_logged_and_catalogue_shows_coverage(db: psycopg.Connection) -> None:
    import_bookings(db)
    as_reader(db)
    status = {s.source: s for s in source_statuses(db)}["beyonk_bookings"]
    assert (status.coverage_from, status.coverage_to) == (WEEK.date_from, WEEK.date_to)
    assert status.last_status == "success"
    assert (status.platform, status.kind) == ("bookings", "import")


# --- R5.3: by sale date and by session date ---------------------------------------------------


def test_r5_3_bookings_by_sale_date_and_by_session_date_give_distinct_answers(
    db: psycopg.Connection,
) -> None:
    import_bookings(db)
    as_reader(db)
    by_sale: dict[date, int] = dict(
        db.execute(
            "SELECT business_date, count(*) FROM v_bookings WHERE NOT cancelled GROUP BY 1"
        ).fetchall()
    )
    by_session: dict[date, int] = dict(
        db.execute(
            "SELECT session_date, count(*) FROM v_bookings WHERE NOT cancelled GROUP BY 1"
        ).fetchall()
    )
    assert by_sale == {
        date(2026, 11, 3): 1,
        date(2026, 11, 5): 1,
        date(2026, 11, 6): 1,
        date(2026, 11, 8): 1,
    }
    assert by_session == {
        date(2026, 11, 7): 1,
        date(2026, 11, 8): 1,
        date(2026, 11, 14): 1,
        date(2026, 12, 6): 1,
    }


def test_r5_3_people_by_session_date_count_tickets_from_the_lines(db: psycopg.Connection) -> None:
    import_bookings(db)
    as_reader(db)
    rows = db.execute(
        "SELECT session_date, item_name, sum(quantity) FROM v_booking_items"
        " WHERE kind = 'ticket' AND NOT cancelled GROUP BY 1, 2 ORDER BY 1, 2"
    ).fetchall()
    assert rows == [
        (date(2026, 11, 7), "Standard Ticket", 3),
        (date(2026, 11, 8), "Party Guest", 10),
        (date(2026, 11, 14), "Party Guest", 8),
        (date(2026, 12, 6), "Free Pass (Max 1)", 1),
    ]


def test_r5_3_takings_take_their_session_date_from_the_booking_in_either_order(
    db: psycopg.Connection,
) -> None:
    import_transactions(db)
    as_reader(db)
    before = db.execute("SELECT count(*) FROM v_takings WHERE session_date IS NOT NULL").fetchone()
    assert before == (0,)  # the bookings export isn't in yet

    import_bookings(db)
    as_reader(db)
    rows: dict[str, date] = dict(
        db.execute(
            "SELECT transaction_id, session_date FROM v_takings WHERE source = 'beyonk'"
        ).fetchall()
    )
    assert rows == {
        "ch_SYNTH0001": date(2026, 11, 7),
        "ch_SYNTH0002": date(2026, 11, 14),
        "re_SYNTH0003": date(2026, 11, 7),  # a refund carries its charge's booking
        "re_SYNTH0004": date(2026, 11, 7),
        "ch_SYNTH0005": date(2026, 12, 6),
    }
    session = db.execute(
        "SELECT session_at FROM v_takings WHERE transaction_id = 'ch_SYNTH0001'"
    ).fetchone()
    assert session == (datetime(2026, 11, 7, 11, 30, tzinfo=UTC),)


def test_r5_3_takings_by_session_date_on_synthetic_data(db: psycopg.Connection) -> None:
    import_bookings(db)
    import_transactions(db)
    as_reader(db)
    rows = db.execute(
        "SELECT session_date, sum(amount_gross_gbp) FROM v_takings WHERE source = 'beyonk'"
        " GROUP BY 1 ORDER BY 1"
    ).fetchall()
    # syn001: 25 charged, then 25 and 10.50 refunded; syn002: 62.30; syn003: free.
    assert [(d, str(v)) for d, v in rows] == [
        (date(2026, 11, 7), "-10.50"),
        (date(2026, 11, 14), "62.30"),
        (date(2026, 12, 6), "0.00"),
    ]


# --- O19: bookings paid at the till ------------------------------------------------------------


def test_o19_a_till_party_payment_can_be_matched_to_its_booking_by_session_date(
    db: psycopg.Connection,
) -> None:
    import_bookings(db)
    as_ingest(db)
    write_import(db, sumup.parse(SALES, ITEMS, WEEK), now=NOW)
    as_reader(db)
    matches = db.execute(
        "SELECT t.transaction_id, b.booking_reference"
        " FROM v_takings t JOIN v_bookings b ON b.session_date = t.business_date"
        " WHERE t.source = 'sumup' AND t.mentions_party AND b.paid_at_till"
    ).fetchall()
    assert matches == [("s-0005", "syn005")]


def test_o19_paid_at_till_follows_the_channel(db: psycopg.Connection) -> None:
    import_bookings(db)
    as_reader(db)
    rows: dict[str, bool] = dict(
        db.execute("SELECT booking_reference, paid_at_till FROM v_bookings").fetchall()
    )
    assert rows == {
        "syn001": False,
        "syn002": False,
        "syn003": False,
        "syn005": True,
        "syn006": False,
    }


# --- O20: heard_about -------------------------------------------------------------------------


def test_o20_bookings_by_where_they_heard_about_us(db: psycopg.Connection) -> None:
    import_bookings(db)
    as_reader(db)
    rows = db.execute(
        "SELECT heard_about, count(*) FROM v_bookings GROUP BY 1 ORDER BY 1 NULLS LAST"
    ).fetchall()
    assert rows == [
        ("Google", 1),
        ("Instagram, Friend", 1),
        ("Local", 1),
        ("other", 1),
        (None, 1),
    ]
