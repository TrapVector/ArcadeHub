"""The context write tools' rules (spec §4.8, docs/mcp-api.md rules 11 and 12).

Pure: checks the arguments, works out which earlier school-period entries a new one
supersedes (R8.3, latest wins), and writes the one-line confirmations. Every message here
is the wording Jeff agreed (docs/decisions.md, task 4).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, get_args

from arcadehub.core.results import ToolCallError

type Period = Literal["term", "half_term", "holiday", "inset"]

PERIODS: tuple[Period, ...] = get_args(Period.__value__)
NOTE_LIMIT = 500
SOURCE_NOTE_LIMIT = 200
MAX_RANGE_YEARS = 3


def check_date_range(date_from: date, date_to: date) -> None:
    """Rule 11: date_from on or before date_to, and the range no more than 3 years."""
    if date_from > date_to:
        raise ToolCallError(
            "bad_request",
            f"date_from {date_from} is after date_to {date_to}. Swap or fix the dates.",
        )
    if date_to > _years_after(date_from, MAX_RANGE_YEARS):
        raise ToolCallError(
            "bad_request",
            f"the range {date_from}..{date_to} is over 3 years. Split it into shorter ranges.",
        )


def _years_after(day: date, years: int) -> date:
    """The same calendar day `years` later; 29 February becomes 28 February."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def check_note(note: str) -> str:
    """Rule 12: the note, trimmed, is 1 to 500 characters. Returns the trimmed note."""
    trimmed = note.strip()
    if not trimmed:
        raise ToolCallError("bad_request", "note is empty. Write the fact in 1 to 500 characters.")
    if len(trimmed) > NOTE_LIMIT:
        raise ToolCallError(
            "bad_request",
            f"note is {len(trimmed)} characters; the limit is {NOTE_LIMIT}. Shorten it.",
        )
    return trimmed


def check_source_note(source_note: str) -> str:
    """The source note, trimmed, is 1 to 200 characters. Returns the trimmed text."""
    trimmed = source_note.strip()
    if not trimmed:
        raise ToolCallError(
            "bad_request",
            "source_note is empty. Say where the dates came from in 1 to 200 characters.",
        )
    if len(trimmed) > SOURCE_NOTE_LIMIT:
        raise ToolCallError(
            "bad_request",
            f"source_note is {len(trimmed)} characters; the limit is {SOURCE_NOTE_LIMIT}. "
            "Shorten it.",
        )
    return trimmed


def check_period(period: str) -> Period:
    """Rule 12: the period is one of the four on the list."""
    for allowed in PERIODS:
        if period == allowed:
            return allowed
    raise ToolCallError(
        "bad_request",
        f"period must be one of {', '.join(PERIODS)}; got '{_one_line(period)}'.",
    )


def _one_line(text: str) -> str:
    """The value as given, with line breaks shown as \\n and \\r so the error stays one line."""
    return text.replace("\r", "\\r").replace("\n", "\\n")


@dataclass(frozen=True)
class Entry:
    """A school-period entry's ID and inclusive dates. Higher IDs are later (R8.3)."""

    entry_id: int
    date_from: date
    date_to: date

    def covers(self, day: date) -> bool:
        return self.date_from <= day <= self.date_to

    def days(self) -> Iterable[date]:
        day = self.date_from
        while day <= self.date_to:
            yield day
            day += timedelta(days=1)


@dataclass(frozen=True)
class Superseded:
    """An earlier entry the new one now wins over, and on which dates.

    `in_full` means no date of the earlier entry still applies. Otherwise `date_from` and
    `date_to` are the dates it shares with the new entry.
    """

    entry_id: int
    in_full: bool
    date_from: date
    date_to: date


def superseded_by(new: Entry, earlier: Sequence[Entry]) -> list[Superseded]:
    """The earlier entries that applied on at least one of the new entry's dates.

    An entry applies on a date when it's the latest entry covering that date (R8.3). Once
    the new entry is added it wins on all its dates, so these are the entries it takes
    over from, in ID order.
    """
    if any(e.entry_id >= new.entry_id for e in earlier):
        raise ValueError("earlier entries must have lower IDs than the new one")
    taken = {w.entry_id for w in (_winner(earlier, day) for day in new.days()) if w is not None}
    result = []
    for entry in sorted(earlier, key=lambda e: e.entry_id):
        if entry.entry_id not in taken:
            continue
        still_applies = any(
            not new.covers(day) and _winner(earlier, day) == entry for day in entry.days()
        )
        result.append(
            Superseded(
                entry_id=entry.entry_id,
                in_full=not still_applies,
                date_from=max(entry.date_from, new.date_from),
                date_to=min(entry.date_to, new.date_to),
            )
        )
    return result


def _winner(entries: Sequence[Entry], day: date) -> Entry | None:
    covering = [e for e in entries if e.covers(day)]
    return max(covering, key=lambda e: e.entry_id) if covering else None


def annotation_recorded(annotation_id: int, date_from: date, date_to: date) -> str:
    return f"ok: annotation {annotation_id} recorded for {date_from}..{date_to}"


def school_period_recorded(
    entry_id: int, date_from: date, date_to: date, period: Period, supersedes: Sequence[Superseded]
) -> str:
    line = f"ok: school period {entry_id} recorded for {date_from}..{date_to} as {period}; "
    if not supersedes:
        return line + "supersedes no earlier entry"
    parts = [
        f"entry {s.entry_id} in full"
        if s.in_full
        else f"entry {s.entry_id} on {s.date_from}..{s.date_to}"
        for s in supersedes
    ]
    return line + "supersedes " + ", ".join(parts)
