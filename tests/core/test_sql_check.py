"""The parser check on query's SQL: docs/mcp-api.md rules 5 and 8, spec R7.7."""

import pytest

from arcadehub.catalogue.views import VIEWS_BY_NAME
from arcadehub.core.results import ToolCallError
from arcadehub.core.sql_check import ALLOWED_FUNCTIONS, CheckedQuery, check_query


def check(sql: str) -> CheckedQuery:
    return check_query(sql, views=VIEWS_BY_NAME)


def refused(sql: str) -> str:
    with pytest.raises(ToolCallError) as e:
        check(sql)
    return e.value.line


NOT_A_READ = (
    "error: not_allowed: query only reads. Send a SELECT or WITH … SELECT; "
    "writes and DDL aren't allowed."
)


# --- rule 8: passing ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT business_date, sum(amount_net_gbp) FROM v_takings GROUP BY 1 ORDER BY 1",
        "select * from public.v_takings;",
        "WITH s AS (SELECT * FROM v_marketing_daily) SELECT date, sum(spend_gbp) FROM s GROUP BY 1",
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 3) "
        "SELECT * FROM r",
        "SELECT c.date, t.kind FROM v_calendar c LEFT JOIN v_takings t "
        "ON t.business_date = c.date WHERE c.school_period = 'half_term'",
        "SELECT * FROM v_takings WHERE business_date IN (SELECT date FROM v_calendar)",
        "SELECT extract(year FROM sold_at), sold_at AT TIME ZONE 'Europe/London', "
        "position('a' in item_name), substring(item_name from 2), trim(item_name) FROM v_takings",
        "SELECT count(*) FILTER (WHERE kind = 'sale'), "
        "percentile_cont(0.5) WITHIN GROUP (ORDER BY amount_net_gbp) FROM v_takings",
        "SELECT date, sum(views) OVER (ORDER BY date ROWS 6 PRECEDING) FROM v_organic_daily",
        "SELECT d::date FROM generate_series('2026-01-01'::date, '2026-01-07', '1 day') d",
        "SELECT metrics_json ->> 'thruplays', jsonb_typeof(metrics_json) FROM v_marketing_daily",
        "SELECT pg_catalog.lower(item_name) FROM v_takings",
        "TABLE v_sources",
        "SELECT 1",
    ],
)
def test_rule_8_a_single_read_over_views_passes(sql: str) -> None:
    check(sql)


def test_the_views_used_are_reported() -> None:
    q = check("SELECT * FROM v_takings t JOIN v_calendar c ON c.date = t.business_date")
    assert q.views == {"v_takings", "v_calendar"}
    assert check("WITH v_takings AS (SELECT 1 AS n) SELECT * FROM v_takings").views == set()


# --- rule 8: failing ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO annotations (note) VALUES ('x')",
        "UPDATE v_takings SET kind = 'sale'",
        "DELETE FROM v_takings",
        "MERGE INTO v_takings t USING v_takings s ON true WHEN MATCHED THEN DELETE",
        "CREATE TABLE t (n int)",
        "DROP VIEW v_takings",
        "TRUNCATE fact_takings",
        "GRANT SELECT ON fact_takings TO PUBLIC",
        "SET statement_timeout = 0",
        "EXPLAIN SELECT 1",
        "COPY (SELECT 1) TO STDOUT",
        "BEGIN",
        "SELECT 1 INTO t",
        "SELECT * FROM v_takings FOR UPDATE",
        "WITH d AS (DELETE FROM v_takings RETURNING 1) SELECT * FROM d",
        "WITH i AS (INSERT INTO annotations (note) VALUES ('x') RETURNING 1) SELECT 1",
    ],
)
def test_rule_8_writes_and_ddl_are_not_allowed(sql: str) -> None:
    assert refused(sql) == NOT_A_READ


def test_rule_8_multiple_statements_are_not_allowed() -> None:
    assert refused("SELECT 1; SELECT 2") == (
        "error: not_allowed: query runs one statement at a time. Send each separately."
    )
    assert refused("SELECT 1; DROP VIEW v_takings").startswith("error: not_allowed: ")


@pytest.mark.parametrize(
    ("sql", "name"),
    [
        ("SELECT * FROM fact_takings", "fact_takings"),
        ("SELECT * FROM raw_payload", "raw_payload"),
        ("SELECT * FROM pg_roles", "pg_roles"),
        ("SELECT * FROM pg_catalog.pg_class", "pg_catalog.pg_class"),
        ("SELECT * FROM information_schema.tables", "information_schema.tables"),
        ("SELECT * FROM other.v_takings", "other.v_takings"),
        ("SELECT * FROM db.public.v_takings", "db.public.v_takings"),
        ("SELECT * FROM v_takings JOIN dim_account ON true", "dim_account"),
        ("SELECT (SELECT count(*) FROM sync_log)", "sync_log"),
        # A CTE only hides a name inside its own scope.
        (
            "SELECT * FROM pg_roles, (WITH pg_roles AS (SELECT 1) SELECT * FROM pg_roles) q",
            "pg_roles",
        ),
        # A plain WITH entry can't see itself, so this pg_roles is the catalog's.
        ("WITH pg_roles AS (SELECT * FROM pg_roles) SELECT * FROM pg_roles", "pg_roles"),
        ("WITH a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a", "b"),
        ("WITH x AS (SELECT 1) SELECT * FROM public.x", "public.x"),
    ],
)
def test_rule_8_other_tables_and_schemas_are_not_allowed(sql: str, name: str) -> None:
    assert refused(sql) == (
        f"error: not_allowed: query can only read v_* views, and {name} isn't one. "
        "Call catalogue for the list."
    )


@pytest.mark.parametrize(
    ("sql", "name"),
    [
        ("SELECT set_config('statement_timeout', '0', true)", "set_config"),
        ("SELECT query_to_xml('SELECT * FROM pg_roles', true, true, '')", "query_to_xml"),
        ("SELECT pg_sleep(30)", "pg_sleep"),
        ("SELECT current_setting('search_path')", "current_setting"),
        ("SELECT * FROM v_takings WHERE pg_catalog.pg_sleep(1) IS NULL", "pg_catalog.pg_sleep"),
        ("SELECT public.lower('x')", "public.lower"),
        ("SELECT * FROM dblink('x', 'y') AS t(n int)", "dblink"),
    ],
)
def test_rule_8_functions_off_the_list_are_not_allowed(sql: str, name: str) -> None:
    assert refused(sql) == (
        f"error: not_allowed: query can't call {name}(). "
        "Use standard aggregate, date, text, maths and JSON functions."
    )


def test_the_function_list_holds_nothing_that_runs_sql_or_changes_settings() -> None:
    risky = {n for n in ALLOWED_FUNCTIONS if n.startswith(("pg_", "set_", "current_"))}
    assert not risky
    assert not {n for n in ALLOWED_FUNCTIONS if "xml" in n or "dblink" in n or n.startswith("lo_")}


# --- rule 5 and bad requests -------------------------------------------------------------


def test_rule_5_an_unknown_view_is_a_bad_request_pointing_to_catalogue() -> None:
    assert refused("SELECT * FROM v_sales") == (
        "error: bad_request: v_sales isn't a view. Call catalogue for the list."
    )
    assert refused("SELECT * FROM public.v_sales") == (
        "error: bad_request: public.v_sales isn't a view. Call catalogue for the list."
    )


def test_rule_5_a_known_view_passes() -> None:
    assert check("SELECT * FROM v_sources").views == {"v_sources"}


@pytest.mark.parametrize("sql", ["", "   ", "\n", ";", " ; ; "])
def test_empty_sql_is_a_bad_request(sql: str) -> None:
    assert refused(sql) == "error: bad_request: sql is empty. Send one SELECT statement."


def test_sql_that_does_not_parse_is_a_bad_request_with_the_parsers_words() -> None:
    assert refused("SELEC 1") == (
        'error: bad_request: the SQL doesn\'t parse: syntax error at or near "SELEC". '
        "Use Postgres syntax."
    )
    assert refused("SELECT 'unclosed").startswith("error: bad_request: the SQL doesn't parse: ")


# --- untrusted text (rule 4's fallback for computed columns) ----------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT upper(caption) FROM v_content",
        "SELECT * FROM v_content",
        "SELECT c.* FROM v_content c",
        "SELECT c FROM v_content c",
        "WITH x AS (SELECT caption AS words FROM v_content) SELECT left(words, 5) FROM x",
        "SELECT string_agg(item_name, ',') FROM v_takings",
    ],
)
def test_a_query_that_can_carry_free_text_is_flagged(sql: str) -> None:
    assert check(sql).touches_untrusted


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT business_date, sum(amount_net_gbp) FROM v_takings GROUP BY 1",
        "SELECT * FROM v_sources",
        "SELECT platform, upper(content_type) FROM v_content",
        "SELECT 'hello'",
    ],
)
def test_a_query_without_free_text_is_not_flagged(sql: str) -> None:
    assert not check(sql).touches_untrusted


@pytest.mark.parametrize(
    ("sql", "statement"),
    [
        ("SELECT 1;", "SELECT 1"),
        ("  SELECT 'é€' ; -- the end", "SELECT 'é€'"),
        ("/* first */ SELECT 2 ;;", "SELECT 2"),
        ("SELECT 3 -- a comment", "SELECT 3 -- a comment"),
    ],
)
def test_the_statement_is_cut_from_its_trailing_semicolons(sql: str, statement: str) -> None:
    assert check(sql).statement == statement


def test_runtime_error_wording() -> None:
    from arcadehub.core.sql_check import PERMISSION_DENIED, TIMEOUT, postgres_rejected

    assert TIMEOUT.line == (
        "error: timeout: the query ran past the 15-second limit. "
        "Narrow the date range, aggregate more, or use fewer joins."
    )
    assert PERMISSION_DENIED.line == (
        "error: not_allowed: query can only read v_* views. Call catalogue for the list."
    )
    assert postgres_rejected('column "x" does not exist\nLINE 1: ...').line == (
        'error: bad_request: Postgres rejected the query: column "x" does not exist. '
        "Check names and types with catalogue."
    )
