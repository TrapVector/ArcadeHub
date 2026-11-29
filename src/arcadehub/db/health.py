"""Is the database reachable? Used by the MCP server (contract rule 10)."""

import psycopg

CONNECT_TIMEOUT_S = 5


class DatabaseUnavailableError(Exception):
    """The database couldn't be reached. Carries no connection details."""


def check_reachable(url: str, *, connect_timeout_s: int = CONNECT_TIMEOUT_S) -> None:
    """Connect and run SELECT 1, or raise DatabaseUnavailableError."""
    try:
        with psycopg.connect(url, connect_timeout=connect_timeout_s) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError:
        # The original error can include the host and user, so it isn't passed on.
        raise DatabaseUnavailableError() from None
