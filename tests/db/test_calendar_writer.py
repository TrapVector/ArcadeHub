"""Writing dim_calendar from core.calendar, as the ingest role (spec R1.1, R6.1, R6.2)."""

from datetime import date
from pathlib import Path

import psycopg

from arcadehub.core.calendar import calendar_rows
from arcadehub.db.calendar import write_calendar
from arcadehub.sources.bank_holidays.parse import parse_bank_holidays

FIXTURE = Path(__file__).parents[1] / "fixtures" / "bank_holidays" / "govuk_bank_holidays.json"


def as_ingest(db: psycopg.Connection) -> None:
    db.execute("SET ROLE arcadehub_ingest")


def test_r6_1_calendar_rows_with_bank_holidays_reach_v_calendar(db: psycopg.Connection) -> None:
    as_ingest(db)
    holidays = parse_bank_holidays(FIXTURE.read_bytes())
    write_calendar(db, calendar_rows("hemel", date(2026, 1, 1), date(2026, 12, 31), holidays))
    db.execute("RESET ROLE")

    count = db.execute("SELECT count(*) FROM v_calendar").fetchone()
    assert count == (365,)
    row = db.execute(
        "SELECT dow_name, week_start, is_bank_holiday, bank_holiday_name, school_period "
        "FROM v_calendar WHERE date = '2026-05-25'"
    ).fetchone()
    assert row == ("Mon", date(2026, 5, 25), True, "Spring bank holiday", "unknown")
    holiday_count = db.execute("SELECT count(*) FROM v_calendar WHERE is_bank_holiday").fetchone()
    assert holiday_count == (8,)


def test_r1_1_writing_the_same_range_twice_leaves_one_row_per_date(
    db: psycopg.Connection,
) -> None:
    as_ingest(db)
    rows = calendar_rows("hemel", date(2026, 3, 1), date(2026, 3, 31), {})
    write_calendar(db, rows)
    write_calendar(db, rows)
    count = db.execute("SELECT count(*) FROM dim_calendar").fetchone()
    assert count == (31,)


def test_a_newly_published_bank_holiday_updates_the_existing_row(db: psycopg.Connection) -> None:
    as_ingest(db)
    write_calendar(db, calendar_rows("hemel", date(2026, 6, 1), date(2026, 6, 30), {}))
    extra = {date(2026, 6, 15): "Special bank holiday"}
    write_calendar(db, calendar_rows("hemel", date(2026, 6, 1), date(2026, 6, 30), extra))
    row = db.execute(
        "SELECT is_bank_holiday, bank_holiday_name FROM dim_calendar WHERE date = '2026-06-15'"
    ).fetchone()
    assert row == (True, "Special bank holiday")
    count = db.execute("SELECT count(*) FROM dim_calendar").fetchone()
    assert count == (30,)


def test_write_calendar_counts_new_and_rewritten_dates(db: psycopg.Connection) -> None:
    as_ingest(db)
    first = write_calendar(db, calendar_rows("hemel", date(2026, 8, 1), date(2026, 8, 10), {}))
    assert (first.inserted, first.updated, first.deleted) == (10, 0, 0)
    second = write_calendar(db, calendar_rows("hemel", date(2026, 8, 6), date(2026, 8, 15), {}))
    assert (second.inserted, second.updated, second.deleted) == (5, 5, 0)
