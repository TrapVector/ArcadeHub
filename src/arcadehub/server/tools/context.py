"""`add_annotation` and `set_school_period` (docs/mcp-api.md, spec §4.8)."""

from datetime import date

from arcadehub.core.context import (
    annotation_recorded,
    check_date_range,
    check_note,
    check_period,
    check_source_note,
    school_period_recorded,
)
from arcadehub.core.results import format_confirmation
from arcadehub.db.context import insert_annotation, insert_school_period, write_session
from arcadehub.db.health import DatabaseUnavailableError
from arcadehub.server.tools import DATABASE_UNAVAILABLE

# Wording agreed with Jeff (docs/decisions.md, task 4).
ANNOTATION_DESCRIPTION = (
    "Records a note about the business for a date range: an event, a price change, a new "
    "machine, a closure, anything that will help explain the numbers later. Call it as soon "
    "as Jeff states such a fact; you don't need to ask first. Then tell him in the same reply "
    "what you logged and for which dates. Write the note as plain facts about the business. "
    "Never include personal data: no names, contact details or anything else that identifies "
    "a customer, member of staff or other person. Notes are never changed or deleted: to "
    "correct one, add a new note for the same dates that says what it corrects. Read notes "
    "back with query on v_annotations."
)
ANNOTATION_DATE_FROM = "First date the note applies to, YYYY-MM-DD."
ANNOTATION_DATE_TO = (
    "Last date the note applies to, YYYY-MM-DD. The same as date_from for a single day."
)
NOTE_DESCRIPTION = "The fact, 1 to 500 characters. No personal data."

SCHOOL_PERIOD_DESCRIPTION = (
    "Records a Hertfordshire school period for a date range: term, half_term, holiday or "
    "inset. Take the dates from Hertfordshire County Council's published term dates, or from "
    "what Jeff tells you (for example an inset or snow day). Before calling, show Jeff the "
    "dates and the period and wait for him to confirm them in the conversation. Never call it "
    "with dates he hasn't confirmed. Entries are never changed or deleted: a new entry wins "
    "over earlier ones for the dates it covers, so to correct a period, record the right one "
    "for those dates. The result says which earlier entries it supersedes. v_calendar shows "
    "the period that applies on each date, and v_school_periods lists every entry."
)
PERIOD_DATE_FROM = "First date of the period, YYYY-MM-DD."
PERIOD_DATE_TO = "Last date of the period, YYYY-MM-DD."
PERIOD_DESCRIPTION = "One of term, half_term, holiday, inset."
SOURCE_NOTE_DESCRIPTION = (
    "Where the dates came from, 1 to 200 characters, for example "
    '"HCC term dates 2026-27, confirmed by Jeff". No personal data.'
)


def add_annotation_result(context_url: str, date_from: date, date_to: date, note: str) -> str:
    check_date_range(date_from, date_to)
    text = check_note(note)
    try:
        with write_session(context_url) as conn:
            annotation_id = insert_annotation(conn, date_from, date_to, text)
    except DatabaseUnavailableError:
        raise DATABASE_UNAVAILABLE from None
    return format_confirmation(annotation_recorded(annotation_id, date_from, date_to))


def set_school_period_result(
    context_url: str, date_from: date, date_to: date, period: str, source_note: str
) -> str:
    check_date_range(date_from, date_to)
    checked_period = check_period(period)
    text = check_source_note(source_note)
    try:
        with write_session(context_url) as conn:
            entry_id, supersedes = insert_school_period(
                conn, date_from, date_to, checked_period, text
            )
    except DatabaseUnavailableError:
        raise DATABASE_UNAVAILABLE from None
    return format_confirmation(
        school_period_recorded(entry_id, date_from, date_to, checked_period, supersedes)
    )
