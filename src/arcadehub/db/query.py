"""Run a checked `query` as the read role (spec R7.2, R7.4, R7.7; contract rules 3, 4, 8-10).

The statement runs through a server-side cursor: FETCH reads the rows shown, then MOVE ALL
counts the rest without sending them, so the query runs once and keeps its own order. Both
share one 15-second budget. Errors come back in the contract's wording.
"""

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as time_of_day
from decimal import Decimal
from typing import Any

import psycopg
from psycopg import errors, sql

from arcadehub.catalogue.views import ViewDef
from arcadehub.core.results import Cell
from arcadehub.core.sql_check import (
    NOT_A_READ,
    PERMISSION_DENIED,
    TIMEOUT,
    CheckedQuery,
    postgres_rejected,
)
from arcadehub.db.health import DatabaseUnavailableError
from arcadehub.db.reader import STATEMENT_TIMEOUT_S, set_statement_timeout

CURSOR = "arcadehub_query"

# Types whose values can't hold free text. Any other output column (text, JSON, arrays,
# records) might, so a computed one is marked untrusted when the query touches free text.
_NO_TEXT_TYPES = frozenset(
    {16, 20, 21, 23, 26, 700, 701, 1082, 1083, 1114, 1184, 1186, 1266, 1700}
)  # bool, int8, int2, int4, oid, float4, float8, date, time, timestamp, timestamptz,
# interval, timetz, numeric
_NUMBER_TYPES = frozenset({20, 21, 23, 700, 701, 1700})

# SQLSTATE classes of errors in the query itself, which Claude can fix: data exceptions,
# syntax and access-rule errors (names, types), program limits, invalid SQL functions and
# features Postgres doesn't support.
_QUERY_ERROR_CLASSES = ("22", "42", "54", "2F", "0A")


@dataclass(frozen=True)
class QueryRows:
    columns: list[str]
    rows: list[list[Cell]]
    total_rows: int
    untrusted: list[str]
    money: list[str]


def run_query(
    conn: psycopg.Connection,
    checked: CheckedQuery,
    *,
    views: Mapping[str, ViewDef],
    max_rows: int,
    budget_s: float = STATEMENT_TIMEOUT_S,
) -> QueryRows:
    """Run `checked` on `conn`, a read-only session (db/reader.py), or raise ToolCallError.

    Raises DatabaseUnavailableError if the connection fails.
    """
    deadline = time.monotonic() + budget_s
    try:
        view_names = _view_names_by_oid(conn)
        conn.execute(
            sql.SQL("DECLARE {} NO SCROLL CURSOR FOR {}").format(
                sql.Identifier(CURSOR),
                sql.SQL(checked.statement),
            )
        )
        cur = conn.cursor()
        _hold_to(conn, deadline)
        cur.execute(
            sql.SQL("FETCH {} FROM {}").format(sql.Literal(max_rows), sql.Identifier(CURSOR))
        )
        fetched = cur.fetchall()
        result = cur.pgresult
        description = cur.description or []
        origins = [
            (result.ftable(i), result.ftablecol(i)) if result is not None else (0, 0)
            for i in range(len(description))
        ]
        _hold_to(conn, deadline)
        cur.execute(sql.SQL("MOVE FORWARD ALL FROM {}").format(sql.Identifier(CURSOR)))
        rest = max(cur.rowcount, 0)
    except (errors.QueryCanceled, errors.TransactionTimeout):
        raise TIMEOUT from None
    except errors.InsufficientPrivilege:
        raise PERMISSION_DENIED from None
    except errors.ReadOnlySqlTransaction:
        raise NOT_A_READ from None
    except psycopg.OperationalError:
        raise DatabaseUnavailableError() from None
    except psycopg.Error as e:
        if (e.sqlstate or "")[:2] in _QUERY_ERROR_CLASSES:
            raise postgres_rejected(e.diag.message_primary or "an error") from None
        raise

    names = _unique([c.name for c in description])
    untrusted: list[str] = []
    money: list[str] = []
    for name, column, (table_oid, attnum) in zip(names, description, origins, strict=True):
        source = view_names.get(table_oid)
        if source is not None and source in views and attnum >= 1:
            from_view = views[source].columns[attnum - 1]
            if from_view.untrusted:
                untrusted.append(name)
        elif checked.touches_untrusted and column.type_code not in _NO_TEXT_TYPES:
            untrusted.append(name)
        if name.endswith("_gbp") and column.type_code in _NUMBER_TYPES:
            money.append(name)
    rows = [[_cell(value) for value in row] for row in fetched]
    return QueryRows(
        columns=names,
        rows=rows,
        total_rows=len(rows) + rest,
        untrusted=untrusted,
        money=money,
    )


def _view_names_by_oid(conn: psycopg.Connection) -> dict[int, str]:
    rows = conn.execute(
        "SELECT c.oid, c.relname FROM pg_catalog.pg_class c"
        " JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace"
        " WHERE n.nspname = 'public' AND c.relkind = 'v'"
    ).fetchall()
    return {int(oid): str(name) for oid, name in rows}


def _hold_to(conn: psycopg.Connection, deadline: float) -> None:
    """Give the next statement only what's left of the budget."""
    left = deadline - time.monotonic()
    if left <= 0:
        raise TIMEOUT
    set_statement_timeout(conn, left)


def _unique(names: list[str]) -> list[str]:
    """Result column names, with repeats numbered (date, date_2), since CSV headers must differ."""
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        candidate, n = name, 1
        while candidate in seen:
            n += 1
            candidate = f"{name}_{n}"
        seen.add(candidate)
        out.append(candidate)
    return out


def _cell(value: Any) -> Cell:
    """A database value as one the result format writes (core/results.py)."""
    match value:
        case None | bool() | int() | str() | Decimal() | date():
            if isinstance(value, datetime) and value.tzinfo is None:
                return value.isoformat(timespec="seconds")
            return value
        case float():
            return Decimal(repr(value))
        case dict() | list():
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
        case timedelta() | time_of_day():
            return str(value)
    return str(value)
