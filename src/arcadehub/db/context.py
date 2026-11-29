"""The context write tools' database side, as the context role (spec R8.1-R8.3).

The context role can only insert into `annotations` and `school_periods`, read back the
new row's ID, and read the `v_*` views (docs/schema.md, Roles). Nothing here updates or
deletes; the role couldn't if it tried.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

import psycopg

from arcadehub.core.context import Entry, Period, Superseded, superseded_by
from arcadehub.db.health import CONNECT_TIMEOUT_S, DatabaseUnavailableError
from arcadehub.db.reader import STATEMENT_TIMEOUT_S, set_statement_timeout

# The only site today (dim_unit); the tools take no unit argument.
UNIT_ID = "hemel"
# Serializes set_school_period calls, so the supersede report reads every earlier entry.
_SCHOOL_PERIOD_LOCK = 4_000_001


@contextmanager
def write_session(
    url: str,
    *,
    statement_timeout_s: float = STATEMENT_TIMEOUT_S,
    connect_timeout_s: int = CONNECT_TIMEOUT_S,
) -> Iterator[psycopg.Connection]:
    """One transaction with a statement timeout, committed on success, rolled back on error.

    Raises DatabaseUnavailableError, with no connection details, if the database can't be
    reached or the connection drops.
    """
    try:
        conn = psycopg.connect(url, connect_timeout=connect_timeout_s)
    except psycopg.OperationalError:
        raise DatabaseUnavailableError() from None
    try:
        with conn:  # commits on a clean exit, rolls back on an exception, then closes
            set_statement_timeout(conn, statement_timeout_s)
            yield conn
    except psycopg.OperationalError:
        raise DatabaseUnavailableError() from None


def insert_annotation(conn: psycopg.Connection, date_from: date, date_to: date, note: str) -> int:
    """R8.1: one new row in `annotations`. Returns its ID."""
    row = conn.execute(
        "INSERT INTO annotations (unit_id, date_from, date_to, note)"
        " VALUES (%s, %s, %s, %s) RETURNING annotation_id",
        (UNIT_ID, date_from, date_to, note),
    ).fetchone()
    assert row is not None
    return int(row[0])


def insert_school_period(
    conn: psycopg.Connection, date_from: date, date_to: date, period: Period, source_note: str
) -> tuple[int, list[Superseded]]:
    """R8.2, R8.3: one new row in `school_periods`. Returns its ID and what it supersedes."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHOOL_PERIOD_LOCK,))
    row = conn.execute(
        "INSERT INTO school_periods (unit_id, date_from, date_to, period, source_note)"
        " VALUES (%s, %s, %s, %s, %s) RETURNING entry_id",
        (UNIT_ID, date_from, date_to, period, source_note),
    ).fetchone()
    assert row is not None
    entry_id = int(row[0])
    earlier = [
        Entry(int(r[0]), r[1], r[2])
        for r in conn.execute(
            "SELECT entry_id, date_from, date_to FROM v_school_periods"
            " WHERE unit_id = %s AND entry_id < %s ORDER BY entry_id",
            (UNIT_ID, entry_id),
        )
    ]
    return entry_id, superseded_by(Entry(entry_id, date_from, date_to), earlier)
