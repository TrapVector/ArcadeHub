"""A read-only session as the MCP read role (spec R7.2, contract rules 9 and 10)."""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from arcadehub.db.health import CONNECT_TIMEOUT_S, DatabaseUnavailableError

STATEMENT_TIMEOUT_S = 15
# The transaction timeout is a backstop only, this much longer than the statement timeout:
# each statement is held to what's left of the statement budget (db/query.py), so it never
# fires first. When it does fire, Postgres ends the connection, not just the statement.
TRANSACTION_MARGIN_S = 5


@contextmanager
def read_only_session(
    url: str,
    *,
    statement_timeout_s: float = STATEMENT_TIMEOUT_S,
    connect_timeout_s: int = CONNECT_TIMEOUT_S,
) -> Iterator[psycopg.Connection]:
    """A connection inside one READ ONLY transaction with timeouts, rolled back at the end.

    Raises DatabaseUnavailableError, with no connection details, if the database can't be
    reached or the connection drops.
    """
    try:
        conn = psycopg.connect(url, connect_timeout=connect_timeout_s)
    except psycopg.OperationalError:
        raise DatabaseUnavailableError() from None
    with conn:
        conn.execute("SET TRANSACTION READ ONLY")
        set_statement_timeout(conn, statement_timeout_s)
        transaction_ms = int((statement_timeout_s + TRANSACTION_MARGIN_S) * 1000)
        conn.execute(f"SET LOCAL transaction_timeout = {transaction_ms}")
        try:
            yield conn
        except psycopg.OperationalError:
            # The connection dropped mid-session. Callers that need finer errors (a
            # statement timeout is an OperationalError too) catch them first.
            raise DatabaseUnavailableError() from None
        finally:
            _end(conn)


def _end(conn: psycopg.Connection) -> None:
    """Roll back, never masking the error that ended the session.

    A statement timeout can fire just as a statement finishes and cancel the next command
    instead, which here is the rollback. Then the connection is closed instead.
    """
    if conn.closed:
        return
    try:
        conn.rollback()
    except psycopg.Error:
        conn.close()


def set_statement_timeout(conn: psycopg.Connection, seconds: float) -> None:
    conn.execute(f"SET LOCAL statement_timeout = {max(1, int(seconds * 1000))}")
