"""Business dates and calendar rows (spec §4.2 and §4.6).

Pure: every function takes its dates and times as arguments.

- A business date is a date in Europe/London (R2.1).
- Till sales and bookings use a 04:00 cut-off: a sale between 00:00 and 03:59 London
  time belongs to the previous business date (R2.5). A booking's session keeps its own
  London date.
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
BUSINESS_DAY_STARTS = time(4, 0)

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
    """The business date of a till sale or booking sale, with the 04:00 cut-off (R2.5)."""
    _require_aware(sold_at)
    local = sold_at.astimezone(LONDON)
    if local.time() < BUSINESS_DAY_STARTS:
        return local.date() - timedelta(days=1)
    return local.date()


def business_day_bounds(business_date: date) -> tuple[datetime, datetime]:
    """The UTC instants [start, end) of a trading business day: 04:00 to 04:00 London."""
    start = datetime.combine(business_date, BUSINESS_DAY_STARTS, LONDON)
    end = datetime.combine(business_date + timedelta(days=1), BUSINESS_DAY_STARTS, LONDON)
    return start.astimezone(UTC), end.astimezone(UTC)


def business_day_hours(business_date: date) -> float:
    """Length of a trading business day in hours: 24, or 23 or 25 across a clock change."""
    start, end = business_day_bounds(business_date)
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
