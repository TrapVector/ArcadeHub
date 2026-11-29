"""Business dates and calendar rows: spec R2.1, R2.3, R2.5, R6.1, R6.2, R8.3."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from arcadehub.core.calendar import (
    SchoolPeriodEntry,
    business_day_bounds,
    business_day_hours,
    calendar_rows,
    london_date,
    sale_business_date,
    school_period_for,
)


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


# --- R2.1: business dates are Europe/London dates -----------------------------


def test_r2_1_business_date_is_the_london_date_not_the_utc_date() -> None:
    # 23:30 UTC on 14 June is 00:30 BST on 15 June.
    assert london_date(utc(2026, 6, 14, 23, 30)) == date(2026, 6, 15)


def test_r2_1_other_offsets_are_converted_to_london() -> None:
    plus_two = timezone(timedelta(hours=2))
    assert london_date(datetime(2026, 1, 10, 1, 0, tzinfo=plus_two)) == date(2026, 1, 9)


def test_r2_1_naive_datetimes_are_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        sale_business_date(datetime(2026, 1, 10, 12, 0))  # noqa: DTZ001
    with pytest.raises(ValueError, match="timezone-aware"):
        london_date(datetime(2026, 1, 10, 12, 0))  # noqa: DTZ001


# --- R2.5: 04:00 cut-off for sales --------------------------------------------


@pytest.mark.parametrize(
    ("sold_at", "expected"),
    [
        (utc(2026, 1, 10, 3, 59), date(2026, 1, 9)),  # 03:59 GMT
        (utc(2026, 1, 10, 4, 0), date(2026, 1, 10)),  # 04:00 GMT
        (utc(2026, 1, 10, 0, 0), date(2026, 1, 9)),  # midnight GMT
        (utc(2026, 6, 13, 1, 30), date(2026, 6, 12)),  # 02:30 BST
        (utc(2026, 6, 13, 2, 59), date(2026, 6, 12)),  # 03:59 BST
        (utc(2026, 6, 13, 3, 0), date(2026, 6, 13)),  # 04:00 BST
        (utc(2026, 6, 12, 22, 59), date(2026, 6, 12)),  # 23:59 BST
    ],
)
def test_r2_5_sales_before_0400_london_belong_to_the_previous_business_date(
    sold_at: datetime, expected: date
) -> None:
    assert sale_business_date(sold_at) == expected


def test_r2_5_session_at_keeps_its_own_date() -> None:
    # A booking bought and visited at 02:30 BST: the sale is the previous business
    # date, the session stays on its own calendar date.
    instant = utc(2026, 6, 13, 1, 30)
    assert sale_business_date(instant) == date(2026, 6, 12)
    assert london_date(instant) == date(2026, 6, 13)


# --- R2.3: clock-change days --------------------------------------------------


def test_r2_3_autumn_repeated_hour_lands_on_the_previous_business_date() -> None:
    # 25 Oct 2026: 01:00-02:00 London happens twice (BST, then GMT).
    first = utc(2026, 10, 25, 0, 30)  # 01:30 BST
    second = utc(2026, 10, 25, 1, 30)  # 01:30 GMT
    assert sale_business_date(first) == date(2026, 10, 24)
    assert sale_business_date(second) == date(2026, 10, 24)
    assert sale_business_date(utc(2026, 10, 25, 3, 59)) == date(2026, 10, 24)  # 03:59 GMT
    assert sale_business_date(utc(2026, 10, 25, 4, 0)) == date(2026, 10, 25)  # 04:00 GMT


def test_r2_3_cut_off_uses_london_time_not_utc() -> None:
    # 03:30 UTC on 24 Oct is 04:30 BST: already the new business day.
    assert sale_business_date(utc(2026, 10, 24, 3, 30)) == date(2026, 10, 24)


def test_r2_3_spring_skipped_hour() -> None:
    # 29 Mar 2026: London jumps from 01:00 GMT to 02:00 BST.
    assert sale_business_date(utc(2026, 3, 29, 0, 59)) == date(2026, 3, 28)  # 00:59 GMT
    assert sale_business_date(utc(2026, 3, 29, 1, 0)) == date(2026, 3, 28)  # 02:00 BST
    assert sale_business_date(utc(2026, 3, 29, 2, 59)) == date(2026, 3, 28)  # 03:59 BST
    assert sale_business_date(utc(2026, 3, 29, 3, 0)) == date(2026, 3, 29)  # 04:00 BST


@pytest.mark.parametrize(
    ("business_date", "hours"),
    [
        (date(2026, 3, 28), 23),  # Sat 04:00 GMT to Sun 04:00 BST
        (date(2026, 3, 29), 24),
        (date(2026, 10, 24), 25),  # Sat 04:00 BST to Sun 04:00 GMT
        (date(2026, 10, 25), 24),
        (date(2026, 6, 13), 24),
    ],
)
def test_r2_3_business_days_across_a_clock_change_have_23_or_25_hours(
    business_date: date, hours: int
) -> None:
    assert business_day_hours(business_date) == hours


def test_r2_3_business_day_bounds_are_utc_and_contiguous() -> None:
    start, end = business_day_bounds(date(2026, 10, 24))
    assert start == utc(2026, 10, 24, 3, 0)
    assert end == utc(2026, 10, 25, 4, 0)
    assert business_day_bounds(date(2026, 10, 25))[0] == end


def test_r2_3_every_minute_of_a_business_day_maps_back_to_it() -> None:
    for day in (date(2026, 3, 28), date(2026, 10, 24)):
        start, end = business_day_bounds(day)
        t = start
        while t < end:
            assert sale_business_date(t) == day
            t += timedelta(minutes=1)
        assert sale_business_date(end) == day + timedelta(days=1)


# --- R6.1: calendar rows ------------------------------------------------------


def test_r6_1_one_row_per_date_with_day_of_week_and_bank_holiday() -> None:
    holidays = {date(2026, 5, 25): "Spring bank holiday"}
    rows = calendar_rows("hemel", date(2026, 5, 22), date(2026, 6, 1), holidays)

    assert [r.date for r in rows] == [date(2026, 5, 22) + timedelta(days=i) for i in range(11)]
    friday, sunday, monday = rows[0], rows[2], rows[3]
    assert (friday.dow, friday.dow_name, friday.week_start) == (5, "Fri", date(2026, 5, 18))
    assert (sunday.dow, sunday.dow_name, sunday.week_start) == (7, "Sun", date(2026, 5, 18))
    assert monday.is_bank_holiday
    assert monday.bank_holiday_name == "Spring bank holiday"
    assert monday.week_start == date(2026, 5, 25)
    assert not friday.is_bank_holiday
    assert friday.bank_holiday_name is None
    assert rows[-1].month_start == date(2026, 6, 1)
    assert rows[0].month_start == date(2026, 5, 1)
    assert {r.unit_id for r in rows} == {"hemel"}


def test_r6_1_a_single_day_range_and_a_reversed_range() -> None:
    assert len(calendar_rows("hemel", date(2026, 1, 1), date(2026, 1, 1), {})) == 1
    with pytest.raises(ValueError, match="after"):
        calendar_rows("hemel", date(2026, 1, 2), date(2026, 1, 1), {})


# --- R6.2 and R8.3: school periods ----------------------------------------------


def test_r6_2_a_date_with_no_school_period_entry_is_unknown_not_term() -> None:
    entries = [SchoolPeriodEntry(1, date(2026, 9, 2), date(2026, 10, 23), "term")]
    assert school_period_for(date(2026, 9, 1), entries) == "unknown"
    assert school_period_for(date(2026, 10, 24), entries) == "unknown"
    assert school_period_for(date(2026, 9, 2), []) == "unknown"


def test_r8_3_the_latest_entry_wins_where_entries_overlap() -> None:
    entries = [
        SchoolPeriodEntry(1, date(2026, 9, 2), date(2026, 10, 23), "term"),
        SchoolPeriodEntry(2, date(2026, 9, 18), date(2026, 9, 18), "inset"),
        SchoolPeriodEntry(3, date(2026, 10, 19), date(2026, 10, 30), "half_term"),
    ]
    assert school_period_for(date(2026, 9, 2), entries) == "term"
    assert school_period_for(date(2026, 9, 18), entries) == "inset"
    assert school_period_for(date(2026, 10, 19), entries) == "half_term"
    assert school_period_for(date(2026, 10, 30), entries) == "half_term"


def test_r8_3_latest_means_highest_entry_id_not_list_order() -> None:
    entries = [
        SchoolPeriodEntry(5, date(2026, 9, 18), date(2026, 9, 18), "inset"),
        SchoolPeriodEntry(9, date(2026, 9, 1), date(2026, 9, 30), "term"),
    ]
    assert school_period_for(date(2026, 9, 18), entries) == "term"
