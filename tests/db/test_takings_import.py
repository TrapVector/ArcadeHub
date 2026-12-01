"""Writing an import (db/takings.py), as the ingest role: spec R1.1, R1.5, R1.6, R5.2,
R5.7, R5.8, R5.10, R6.2, R9.1, and the task 6 "Done when" checks on synthetic files.
"""

import csv
import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from arcadehub.core.calendar import calendar_rows
from arcadehub.core.imports import ImportRange, ImportResult
from arcadehub.db.calendar import write_calendar
from arcadehub.db.sources import source_statuses
from arcadehub.db.takings import record_failed_import, write_import
from arcadehub.sources.beyonk_csv import parse as beyonk
from arcadehub.sources.sumup_csv import parse as sumup

FIXTURES = Path(__file__).parents[1] / "fixtures"
BEYONK = (FIXTURES / "beyonk" / "transactions.csv").read_bytes()
SALES = (FIXTURES / "sumup" / "sales.csv").read_bytes()
ITEMS = (FIXTURES / "sumup" / "items.csv").read_bytes()
WEEK = ImportRange(date(2026, 11, 2), date(2026, 11, 8))
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def as_ingest(db: psycopg.Connection) -> None:
    db.execute("SET LOCAL ROLE arcadehub_ingest")


def import_beyonk(
    db: psycopg.Connection, data: bytes = BEYONK, rng: ImportRange = WEEK
) -> ImportResult:
    return write_import(db, beyonk.parse(data, rng), now=NOW)


def import_sumup(
    db: psycopg.Connection, sales: bytes = SALES, items: bytes = ITEMS, rng: ImportRange = WEEK
) -> ImportResult:
    return write_import(db, sumup.parse(sales, items, rng), now=NOW)


def edit(data: bytes, header_row: int, row: int, column: str, value: str) -> bytes:
    records = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    records[row - 1][records[header_row - 1].index(column)] = value
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(records)
    return out.getvalue().encode()


def rows_per_day(db: psycopg.Connection, source: str) -> dict[date, int]:
    return dict(
        db.execute(
            "SELECT business_date, count(*) FROM fact_takings WHERE source = %s GROUP BY 1",
            (source,),
        ).fetchall()
    )


# --- R1.1, R5.2: importing twice changes nothing ---------------------------------------------


def test_r5_2_importing_the_beyonk_file_twice_leaves_every_days_row_count_unchanged(
    db: psycopg.Connection,
) -> None:
    as_ingest(db)
    first = import_beyonk(db)
    assert (first.new, first.unchanged, first.replaced, first.removed) == (5, 0, 0, 0)
    before = rows_per_day(db, "beyonk")
    second = import_beyonk(db)
    assert (second.new, second.unchanged, second.replaced, second.removed) == (0, 5, 0, 0)
    assert rows_per_day(db, "beyonk") == before


def test_r5_2_importing_the_sumup_files_twice_leaves_sales_and_lines_unchanged(
    db: psycopg.Connection,
) -> None:
    as_ingest(db)
    first = import_sumup(db)
    assert (first.new, first.skipped_voided, first.lines) == (4, 1, 5)
    before = rows_per_day(db, "sumup")
    second = import_sumup(db)
    assert (second.new, second.unchanged, second.replaced, second.removed) == (0, 4, 0, 0)
    assert rows_per_day(db, "sumup") == before
    count = db.execute("SELECT count(*) FROM fact_takings_item").fetchone()
    assert count == (5,)


def test_r5_2_a_changed_row_is_replaced_not_duplicated(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_beyonk(db)
    result = import_beyonk(db, edit(BEYONK, 1, 2, "amount", "30"))
    assert (result.new, result.unchanged, result.replaced) == (0, 4, 1)
    row = db.execute(
        "SELECT amount_gross_gbp FROM fact_takings WHERE transaction_id = 'ch_SYNTH0001'"
    ).fetchone()
    assert row == (Decimal("30.00"),)


# --- R5.8: the range is replaced --------------------------------------------------------------


def test_r5_8_an_overlapping_file_removes_a_voided_sale_and_says_so(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_sumup(db)
    voided = edit(SALES, 5, 7, "Order Status", "VOIDED")  # s-0002 voided since
    result = import_sumup(db, voided)
    assert (result.removed, result.skipped_voided, result.unchanged) == (1, 2, 3)
    ids = {r[0] for r in db.execute("SELECT transaction_id FROM fact_takings")}
    assert "s-0002" not in ids
    lines = db.execute("SELECT count(*) FROM fact_takings_item WHERE transaction_id = 's-0002'")
    assert lines.fetchone() == (0,)


def test_r5_8_rows_outside_the_range_are_untouched(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_sumup(db)
    # A later export of 4 November only: everything else stays.
    day = ImportRange(date(2026, 11, 4), date(2026, 11, 4), trim=True)
    result = import_sumup(db, rng=day)
    assert (result.new, result.unchanged, result.removed, result.trimmed) == (0, 1, 0, 4)
    assert len(rows_per_day(db, "sumup")) == 4


def test_r5_8_a_day_in_the_range_with_no_rows_is_cleared(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_beyonk(db)
    # The same week again, without the 3 November booking.
    lines = BEYONK.decode().splitlines(keepends=True)
    result = import_beyonk(db, "".join(lines[:2] + lines[3:]).encode())
    assert result.removed == 1
    assert date(2026, 11, 3) not in rows_per_day(db, "beyonk")


def test_r5_8_other_sources_are_never_touched(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_sumup(db)
    import_beyonk(db)  # the same week, a different source
    assert sum(rows_per_day(db, "sumup").values()) == 4


# --- R5.7: refunds --------------------------------------------------------------------------


def test_r5_7_a_refund_of_an_earlier_import_gets_its_sales_date(db: psycopg.Connection) -> None:
    as_ingest(db)
    earlier = edit(BEYONK, 1, 2, "transaction_id", "ch_SYNTH0099")
    earlier = edit(earlier, 1, 2, "created_utc", "2026-10-30T12:00:00Z")
    import_beyonk(db, earlier, ImportRange(date(2026, 10, 30), date(2026, 10, 30), trim=True))
    import_beyonk(db)
    rows: dict[str, date] = dict(
        db.execute(
            "SELECT transaction_id, original_business_date FROM fact_takings WHERE kind = 'refund'"
        ).fetchall()
    )
    assert rows == {"re_SYNTH0003": date(2026, 11, 2), "re_SYNTH0004": date(2026, 10, 30)}


def test_r5_7_refunds_reduce_takings_on_their_own_date(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_sumup(db)
    row = db.execute(
        "SELECT kind, business_date, amount_gross_gbp FROM fact_takings"
        " WHERE transaction_id = 's-0003'"
    ).fetchone()
    assert row == ("refund", date(2026, 11, 4), Decimal("-6.00"))


# --- R6.2: calendar -------------------------------------------------------------------------


def test_r6_2_imports_add_missing_calendar_days_and_keep_bank_holiday_flags(
    db: psycopg.Connection,
) -> None:
    # The bank-holidays source wrote 3 November as a (synthetic) holiday already.
    day = date(2026, 11, 3)
    write_calendar(db, calendar_rows("hemel", day, day, {day: "Synthetic Day"}))
    as_ingest(db)
    import_beyonk(db)
    db.execute("RESET ROLE")
    rows = db.execute(
        "SELECT date, is_bank_holiday FROM dim_calendar"
        " WHERE date BETWEEN '2026-11-02' AND '2026-11-08'"
        " ORDER BY 1"
    ).fetchall()
    assert len(rows) == 7
    holidays: dict[date, bool] = dict(rows)
    assert holidays[date(2026, 11, 3)] is True


# --- R1.5, R9.1, R1.6, R5.10: the record of the run --------------------------------------


def test_r1_5_r9_1_raw_copies_are_stored_without_personal_data(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_sumup(db)
    rows = db.execute(
        "SELECT r.request, r.payload FROM raw_payload r JOIN sync_log s USING (sync_run_id)"
        " WHERE s.source = 'sumup' ORDER BY r.raw_payload_id"
    ).fetchall()
    assert [r[0] for r in rows] == [
        "Sales file, 2026-11-02 to 2026-11-08",
        "Sales Items file, 2026-11-02 to 2026-11-08",
    ]
    stored = json.dumps([r[1] for r in rows])
    for personal in ("Sam Synthetic", "Casey Customer", "casey@example.com", "Birthday party"):
        assert personal not in stored
    assert len(rows[0][1]) == 5  # every row of the file, voided included


def test_r1_6_r5_10_a_run_is_logged_and_catalogue_shows_coverage(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_beyonk(db)
    run = db.execute(
        "SELECT run_kind, status, date_from, date_to, rows_inserted, rows_updated, rows_deleted"
        " FROM sync_log WHERE source = 'beyonk'"
    ).fetchone()
    assert run == ("import", "success", date(2026, 11, 2), date(2026, 11, 8), 5, 0, 0)
    db.execute("RESET ROLE")
    db.execute("SET LOCAL ROLE arcadehub_reader")
    status = {s.source: s for s in source_statuses(db)}["beyonk"]
    assert (status.coverage_from, status.coverage_to) == (date(2026, 11, 2), date(2026, 11, 8))
    assert status.last_success_at == NOW


def test_r1_6_a_failed_import_is_logged_with_no_coverage(db: psycopg.Connection) -> None:
    as_ingest(db)
    record_failed_import(
        db,
        "sumup",
        WEEK,
        now=NOW,
        error_type="invalid_file",
        summary="2 problems; nothing imported.",
    )
    db.execute("RESET ROLE")
    db.execute("SET LOCAL ROLE arcadehub_reader")
    status = {s.source: s for s in source_statuses(db)}["sumup"]
    assert status.last_status == "failed"
    assert status.coverage_to is None


def test_lines_read_back_through_the_view_with_their_sale(db: psycopg.Connection) -> None:
    as_ingest(db)
    import_sumup(db)
    db.execute("RESET ROLE")
    db.execute("SET LOCAL ROLE arcadehub_reader")
    rows = db.execute(
        "SELECT transaction_id, line_no, kind, business_date, item_name, amount_gross_gbp"
        " FROM v_takings_items ORDER BY 1, 2"
    ).fetchall()
    card = ("s-0001", 2, "sale", date(2026, 11, 2), "Synthetic game card", Decimal("6.00"))
    assert rows[1] == card
    assert rows[3][2] == "refund"


@pytest.mark.parametrize("source", ["beyonk", "sumup"])
def test_bookings_have_no_net_and_the_till_has_no_fees(db: psycopg.Connection, source: str) -> None:
    as_ingest(db)
    import_beyonk(db) if source == "beyonk" else import_sumup(db)
    nulls = db.execute(
        "SELECT bool_and(amount_net_gbp IS NULL), bool_and(fees_gbp IS NULL) FROM fact_takings"
        " WHERE source = %s",
        (source,),
    ).fetchone()
    assert nulls == ((True, False) if source == "beyonk" else (False, True))


def test_r5_7_a_refund_imported_before_its_sale_gets_the_date_when_the_sale_arrives(
    db: psycopg.Connection,
) -> None:
    as_ingest(db)
    import_beyonk(db)  # November first: re_SYNTH0004 refunds a charge not stored yet
    earlier = edit(BEYONK, 1, 2, "transaction_id", "ch_SYNTH0099")
    earlier = edit(earlier, 1, 2, "created_utc", "2026-10-30T12:00:00Z")
    import_beyonk(db, earlier, ImportRange(date(2026, 10, 30), date(2026, 10, 30), trim=True))
    row = db.execute(
        "SELECT original_business_date FROM fact_takings WHERE transaction_id = 're_SYNTH0004'"
    ).fetchone()
    assert row == (date(2026, 10, 30),)


# --- O19: the till's booking fields and party flags in the views ----------------------------


def test_o19_v_takings_shows_booking_references_and_the_till_party_flag(
    db: psycopg.Connection,
) -> None:
    as_ingest(db)
    import_beyonk(db)
    sales = edit(SALES, 5, 6, "Booking Provider", "Synthetic Provider")
    import_sumup(db, sales=edit(sales, 5, 6, "Booking Reference", "syn005"))
    db.execute("RESET ROLE")
    db.execute("SET LOCAL ROLE arcadehub_reader")
    rows = {
        r[0]: r[1:]
        for r in db.execute(
            "SELECT transaction_id, booking_provider, booking_reference, mentions_party"
            " FROM v_takings"
        ).fetchall()
    }
    assert rows["ch_SYNTH0001"] == (None, "syn001", None)  # a booking payment: no till flag
    assert rows["s-0001"] == ("Synthetic Provider", "syn005", False)
    assert rows["s-0005"] == (None, "SYN-REF-1", True)  # its MISC line's notes mention a party
    lines: dict[str, bool] = dict(
        db.execute(
            "SELECT transaction_id || '/' || line_no, item_note_mentions_party FROM v_takings_items"
        ).fetchall()
    )
    assert lines["s-0005/1"] is True
    assert lines["s-0001/1"] is False


def test_o18_a_re_import_fills_a_missing_reference_then_finds_rows_unchanged(
    db: psycopg.Connection,
) -> None:
    # Whether the migration's references match the import's: tests/db/test_migration_0003.py.
    as_ingest(db)
    import_beyonk(db)
    db.execute("UPDATE fact_takings SET booking_reference = NULL WHERE source = 'beyonk'")
    second = import_beyonk(db)
    assert second.replaced == 5
    third = import_beyonk(db)
    assert (third.new, third.unchanged, third.replaced) == (0, 5, 0)
