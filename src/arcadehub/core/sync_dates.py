"""Date ranges for sync runs: backfill chunks (R1.4) and trailing windows (R1.2).

Pure: today's date is an argument.
"""

from datetime import date, timedelta


def _check(date_from: date, date_to: date) -> None:
    if date_from > date_to:
        raise ValueError("date_from is after date_to")


def day_chunks(date_from: date, date_to: date, days: int) -> list[tuple[date, date]]:
    """Inclusive ranges of at most `days` days covering date_from..date_to in order."""
    _check(date_from, date_to)
    if days < 1:
        raise ValueError("days must be at least 1")
    chunks: list[tuple[date, date]] = []
    start = date_from
    while start <= date_to:
        end = min(start + timedelta(days=days - 1), date_to)
        chunks.append((start, end))
        start = end + timedelta(days=1)
    return chunks


def year_chunks(date_from: date, date_to: date) -> list[tuple[date, date]]:
    """Inclusive ranges split at calendar-year boundaries, covering date_from..date_to."""
    _check(date_from, date_to)
    return [
        (max(date_from, date(year, 1, 1)), min(date_to, date(year, 12, 31)))
        for year in range(date_from.year, date_to.year + 1)
    ]


def trailing_window(today: date, days: int) -> tuple[date, date]:
    """The last `days` whole days before today: what an incremental run re-pulls (R1.2).

    Today is left out: a platform's figures for it are partial, and a day is written in
    full or not at all (spec §7).
    """
    if days < 1:
        raise ValueError("days must be at least 1")
    end = today - timedelta(days=1)
    return end - timedelta(days=days - 1), end


# Spec R1.8: no backfill goes before this date. The Meta accounts started in spring 2026 and
# the arcade opened on 24 July 2026 (spec §1).
EARLIEST_BACKFILL = date(2026, 1, 1)


def backfill_range(date_from: date, date_to: date, last_complete: date) -> tuple[date, date] | None:
    """date_from..date_to clamped to EARLIEST_BACKFILL..last_complete, or None if nothing's left.

    last_complete is the source's last finished day, so a backfill never writes a partial one.
    """
    _check(date_from, date_to)
    first, last = max(date_from, EARLIEST_BACKFILL), min(date_to, last_complete)
    return (first, last) if first <= last else None
