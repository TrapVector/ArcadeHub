"""The parser check on `query`'s SQL (spec R7.7, docs/mcp-api.md rules 5 and 8).

Uses Postgres's own parser (pglast), so the SQL is read exactly as the database reads it. A
query passes only if it is one SELECT (or WITH … SELECT) whose every table reference is a
known v_* view or a CTE in scope, and whose every function is on ALLOWED_FUNCTIONS. The read
role, a read-only transaction and the timeouts back this up (arcadehub.db.query).
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from pglast import ast, parse_sql
from pglast.parser import ParseError

from arcadehub.catalogue.views import ViewDef
from arcadehub.core.results import ToolCallError

# Agreed wording (docs/decisions.md, task 3a).
EMPTY = ToolCallError("bad_request", "sql is empty. Send one SELECT statement.")
MULTIPLE = ToolCallError("not_allowed", "query runs one statement at a time. Send each separately.")
NOT_A_READ = ToolCallError(
    "not_allowed",
    "query only reads. Send a SELECT or WITH … SELECT; writes and DDL aren't allowed.",
)


def unparsable(parser_message: str) -> ToolCallError:
    one_line = " ".join(parser_message.split())
    return ToolCallError("bad_request", f"the SQL doesn't parse: {one_line}. Use Postgres syntax.")


def unknown_view(name: str) -> ToolCallError:
    return ToolCallError("bad_request", f"{name} isn't a view. Call catalogue for the list.")


def not_a_view(name: str) -> ToolCallError:
    return ToolCallError(
        "not_allowed",
        f"query can only read v_* views, and {name} isn't one. Call catalogue for the list.",
    )


def function_not_allowed(name: str) -> ToolCallError:
    return ToolCallError(
        "not_allowed",
        f"query can't call {name}(). Use standard aggregate, date, text, maths and JSON functions.",
    )


# Errors from the database while a checked query runs (arcadehub.db.query).
TIMEOUT = ToolCallError(
    "timeout",
    "the query ran past the 15-second limit. "
    "Narrow the date range, aggregate more, or use fewer joins.",
)
PERMISSION_DENIED = ToolCallError(
    "not_allowed", "query can only read v_* views. Call catalogue for the list."
)


def postgres_rejected(message: str) -> ToolCallError:
    first_line = message.strip().splitlines()[0] if message.strip() else "an error"
    return ToolCallError(
        "bad_request",
        f"Postgres rejected the query: {first_line}. Check names and types with catalogue.",
    )


# Functions a query may call, with or without a pg_catalog. prefix. Anything else is refused:
# set_config could lift the timeout, and query_to_xml and friends run SQL the parser never saw.
# Some SQL syntax parses as a pg_catalog function (EXTRACT, AT TIME ZONE, POSITION, SUBSTRING,
# TRIM, OVERLAPS, OVERLAY, NORMALIZE), so those names are here too.
ALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        # aggregates
        "count", "sum", "avg", "min", "max", "stddev", "stddev_pop", "stddev_samp",
        "variance", "var_pop", "var_samp", "bool_and", "bool_or", "every", "string_agg",
        "array_agg", "json_agg", "jsonb_agg", "json_object_agg", "jsonb_object_agg",
        "percentile_cont", "percentile_disc", "mode", "corr", "covar_pop", "covar_samp",
        "regr_slope", "regr_intercept", "regr_r2", "regr_count", "regr_avgx", "regr_avgy",
        # window
        "row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile", "lag",
        "lead", "first_value", "last_value", "nth_value",
        # date and time
        "date_trunc", "date_part", "extract", "date_bin", "age", "make_date", "make_time",
        "make_timestamp", "make_timestamptz", "make_interval", "to_char", "to_date",
        "to_timestamp", "now", "timezone", "isfinite", "justify_days", "justify_hours",
        "justify_interval", "overlaps", "date_add", "date_subtract",
        # maths
        "abs", "ceil", "ceiling", "floor", "round", "trunc", "sign", "sqrt", "cbrt", "power",
        "pow", "exp", "ln", "log", "log10", "mod", "div", "width_bucket", "scale", "pi",
        "num_nulls", "num_nonnulls", "to_number",
        # text
        "lower", "upper", "initcap", "length", "char_length", "character_length",
        "octet_length", "substr", "substring", "position", "strpos", "left", "right", "lpad",
        "rpad", "btrim", "ltrim", "rtrim", "replace", "split_part", "concat", "concat_ws",
        "format", "starts_with", "regexp_replace", "regexp_match", "regexp_matches",
        "regexp_like", "regexp_count", "regexp_substr", "regexp_split_to_array",
        "regexp_split_to_table", "reverse", "repeat", "translate", "string_to_array",
        "array_to_string", "normalize", "overlay",
        # arrays and sets
        "array_length", "cardinality", "unnest", "array_position", "array_positions",
        "array_remove", "array_append", "array_prepend", "array_cat", "array_lower",
        "array_upper", "generate_series",
        # JSON
        "json_extract_path", "json_extract_path_text", "jsonb_extract_path",
        "jsonb_extract_path_text", "jsonb_each", "jsonb_each_text", "jsonb_object_keys",
        "jsonb_array_elements", "jsonb_array_elements_text", "jsonb_array_length",
        "jsonb_typeof", "json_build_object", "json_build_array", "jsonb_build_object",
        "jsonb_build_array", "jsonb_strip_nulls", "to_json", "to_jsonb", "jsonb_path_query",
        "jsonb_path_query_first", "jsonb_path_exists",
    }
)  # fmt: skip


@dataclass(frozen=True)
class CheckedQuery:
    """A query that passed, with what the result needs to know about it."""

    statement: str  # the one statement's text, without a trailing semicolon or comment
    views: frozenset[str]  # the v_* views it reads
    # True when it may carry free text from an untrusted column into a computed output
    # column. Deliberately over-cautious: a false positive is safe, a miss isn't.
    touches_untrusted: bool


def check_query(sql: str, *, views: Mapping[str, ViewDef]) -> CheckedQuery:
    """Check `sql` before it runs, or raise ToolCallError with the contract's wording."""
    if not sql.strip():
        raise EMPTY
    try:
        statements = parse_sql(sql)
    except ParseError as e:
        raise unparsable(str(e.args[0]) if e.args else "syntax error") from None
    if not statements:
        raise EMPTY
    if len(statements) > 1:
        raise MULTIPLE
    raw = statements[0]
    stmt = raw.stmt
    start = raw.stmt_location or 0
    statement = sql[start : start + raw.stmt_len] if raw.stmt_len else sql[start:]
    if not isinstance(stmt, ast.SelectStmt):
        raise NOT_A_READ
    walker = _Walker(views)
    walker.walk(stmt, frozenset())
    used = frozenset(walker.views)
    untrusted_names = {c.name for v in used for c in views[v].columns if c.untrusted}
    known_names = {c.name for v in used for c in views[v].columns}
    touches = bool(untrusted_names) and (
        walker.star
        or bool(walker.column_names & untrusted_names)
        # A name that's no view column: a whole-row reference (SELECT t FROM v_content t)
        # or a CTE's renamed column. Either could carry free text, so count it.
        or bool(walker.column_names - known_names)
    )
    return CheckedQuery(statement=statement.strip(), views=used, touches_untrusted=touches)


class _Walker:
    def __init__(self, views: Mapping[str, ViewDef]) -> None:
        self._known = views
        self.views: set[str] = set()
        self.column_names: set[str] = set()
        self.star = False

    def walk(self, node: object, ctes: frozenset[str]) -> None:
        if isinstance(node, list | tuple):
            for item in node:
                self.walk(item, ctes)
            return
        if not isinstance(node, ast.Node):
            return
        match node:
            case ast.SelectStmt():
                self._select(node, ctes)
                return
            case ast.RangeVar():
                self._relation(node, ctes)
            case ast.FuncCall():
                self._function(node)
            case ast.ColumnRef():
                self._column(node)
            case _ if type(node).__name__.endswith("Stmt"):
                # INSERT, UPDATE, DELETE, MERGE and the rest, wherever they appear.
                raise NOT_A_READ
        for child in _children(node):
            self.walk(child, ctes)

    def _select(self, node: ast.SelectStmt, ctes: frozenset[str]) -> None:
        if node.intoClause is not None or node.lockingClause:
            raise NOT_A_READ
        scope = ctes
        if node.withClause is not None:
            entries = list(node.withClause.ctes or ())
            names = [e.ctename for e in entries if isinstance(e, ast.CommonTableExpr)]
            for i, entry in enumerate(entries):
                if not isinstance(entry, ast.CommonTableExpr) or not isinstance(
                    entry.ctequery, ast.SelectStmt
                ):
                    raise NOT_A_READ  # a data-modifying CTE
                # A plain WITH entry sees the entries before it; WITH RECURSIVE sees them all.
                visible = names if node.withClause.recursive else names[:i]
                self.walk(entry.ctequery, ctes | frozenset(n for n in visible if n))
            scope = ctes | frozenset(n for n in names if n)
        for name in node:
            if name != "withClause":
                self.walk(getattr(node, name), scope)

    def _relation(self, node: ast.RangeVar, ctes: frozenset[str]) -> None:
        rel = node.relname or ""
        if node.catalogname is not None or node.schemaname not in (None, "public"):
            parts = [p for p in (node.catalogname, node.schemaname, rel) if p]
            raise not_a_view(".".join(parts))
        if node.schemaname is None and rel in ctes:
            return
        if rel in self._known:
            self.views.add(rel)
            return
        shown = f"public.{rel}" if node.schemaname else rel
        if rel.startswith("v_"):
            raise unknown_view(shown)
        raise not_a_view(shown)

    def _function(self, node: ast.FuncCall) -> None:
        parts = [p.sval or "" for p in node.funcname or () if isinstance(p, ast.String)]
        name = parts[-1] if parts else ""
        schema_ok = len(parts) == 1 or (len(parts) == 2 and parts[0] == "pg_catalog")
        if not (schema_ok and name in ALLOWED_FUNCTIONS):
            raise function_not_allowed(".".join(parts))

    def _column(self, node: ast.ColumnRef) -> None:
        last = (node.fields or ())[-1:] if node.fields else ()
        for field in last:
            if isinstance(field, ast.A_Star):
                self.star = True
            elif isinstance(field, ast.String) and field.sval:
                self.column_names.add(field.sval)


def _children(node: ast.Node) -> Iterator[object]:
    for name in node:
        yield getattr(node, name)
