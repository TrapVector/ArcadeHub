"""Business dates and calendar rows (spec §4.2 and §4.6).

Pure: every function takes its dates and times as arguments.

- A business date is a date in Europe/London (R2.1).
- Till sales and bookings belong to the London calendar date they were paid on, with no
  late-night cut-off (R2.5, changed 2026-11-30). A booking's session keeps its own London
  date.
- Clock changes are handled by converting through the IANA zone, so the repeated or
  skipped hour lands on the right date (R2.3).
"""

import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")

SchoolPeriod = Literal["term", "half_term", "holiday", "inset", "unknown"]
DOW_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _require_aware(instant: datetime) -> None:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("expected a timezone-aware datetime")


def london_date(instant: datetime) -> date:
    """The Europe/London calendar date of an instant, with no cut-off.

    For a booking's session_at, a post's published_at and other non-sale times.
    """
    _require_aware(instant)
    return instant.astimezone(LONDON).date()


def sale_business_date(sold_at: datetime) -> date:
    """The business date of a till sale or booking sale: its London date (R2.5).

    No late-night cut-off since 2026-11-30, so it is london_date; kept as its own name so
    every sale's date goes through the rule the spec names.
    """
    return london_date(sold_at)


def london_days_bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    """The UTC instants [start, end) from 00:00 London on date_from to midnight after date_to.

    The range an import replaces (R5.8). Across a clock change a day has 23 or 25 hours.
    """
    if date_from > date_to:
        raise ValueError("date_from is after date_to")
    start = datetime.combine(date_from, time(0, 0), LONDON)
    end = datetime.combine(date_to + timedelta(days=1), time(0, 0), LONDON)
    return start.astimezone(UTC), end.astimezone(UTC)


def business_day_hours(business_date: date) -> float:
    """Length of a business day in hours: 24, or 23 or 25 across a clock change."""
    start, end = london_days_bounds(business_date, business_date)
    return (end - start).total_seconds() / 3600


@dataclass(frozen=True)
class CalendarRow:
    """One row of dim_calendar (docs/schema.md)."""

    unit_id: str
    date: dt.date
    dow: int
    dow_name: str
    week_start: dt.date
    month_start: dt.date
    is_bank_holiday: bool
    bank_holiday_name: str | None


def calendar_rows(
    unit_id: str,
    date_from: date,
    date_to: date,
    bank_holidays: Mapping[date, str],
) -> list[CalendarRow]:
    """One calendar row per date from date_from to date_to inclusive (R6.1)."""
    if date_from > date_to:
        raise ValueError("date_from is after date_to")
    rows: list[CalendarRow] = []
    day = date_from
    while day <= date_to:
        dow = day.isoweekday()
        holiday = bank_holidays.get(day)
        rows.append(
            CalendarRow(
                unit_id=unit_id,
                date=day,
                dow=dow,
                dow_name=DOW_NAMES[dow - 1],
                week_start=day - timedelta(days=dow - 1),
                month_start=day.replace(day=1),
                is_bank_holiday=holiday is not None,
                bank_holiday_name=holiday,
            )
        )
        day += timedelta(days=1)
    return rows


@dataclass(frozen=True)
class SchoolPeriodEntry:
    """One row of school_periods. Higher entry_id means entered later."""

    entry_id: int
    date_from: date
    date_to: date
    period: Literal["term", "half_term", "holiday", "inset"]


def school_period_for(day: date, entries: Iterable[SchoolPeriodEntry]) -> SchoolPeriod:
    """The school period for a date: the latest entry covering it wins (R8.3).

    A date no entry covers is `unknown`, never assumed to be term (R6.2).
    v_calendar applies the same rule in SQL; a database test checks they agree.
    """
    covering = [e for e in entries if e.date_from <= day <= e.date_to]
    if not covering:
        return "unknown"
    return max(covering, key=lambda e: e.entry_id).period
