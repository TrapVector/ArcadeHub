"""Running a checked query as the read role: contract rules 3, 4, 8, 9 and 10 at the database."""

import threading
from decimal import Decimal

import psycopg
import pytest

from arcadehub.catalogue.views import VIEWS_BY_NAME
from arcadehub.core.results import ToolCallError
from arcadehub.core.sql_check import CheckedQuery, check_query
from arcadehub.db.health import DatabaseUnavailableError
from arcadehub.db.query import QueryRows, run_query
from arcadehub.db.reader import read_only_session
from tests.support.synthetic import CAPTIONS, TAKINGS_ROWS, seed


@pytest.fixture(scope="module", autouse=True)
def seeded(migrated_database_url: str) -> None:
    with psycopg.connect(migrated_database_url) as conn:
        seed(conn)


def run(url: str, sql: str, *, max_rows: int = 200, budget_s: float = 15) -> QueryRows:
    checked = check_query(sql, views=VIEWS_BY_NAME)
    with read_only_session(url, statement_timeout_s=budget_s) as conn:
        return run_query(conn, checked, views=VIEWS_BY_NAME, max_rows=max_rows, budget_s=budget_s)


def run_unchecked(url: str, sql: str, *, budget_s: float = 15) -> QueryRows:
    """Skip the parser, to prove the database's own backstops."""
    checked = CheckedQuery(statement=sql, views=frozenset(), touches_untrusted=True)
    with read_only_session(url, statement_timeout_s=budget_s) as conn:
        return run_query(conn, checked, views=VIEWS_BY_NAME, max_rows=200, budget_s=budget_s)


def refused(fn: object, *args: object, **kwargs: object) -> str:
    with pytest.raises(ToolCallError) as e:
        fn(*args, **kwargs)  # type: ignore[operator]
    return e.value.line


# --- rule 3: truncation, counted without fetching ----------------------------------------


def test_rule_3_rows_past_max_rows_are_counted_and_the_order_is_kept(reader_url: str) -> None:
    result = run(
        reader_url,
        "SELECT transaction_id FROM v_takings ORDER BY business_date DESC, transaction_id",
        max_rows=5,
    )
    assert (len(result.rows), result.total_rows) == (5, TAKINGS_ROWS)
    assert [r[0] for r in result.rows] == ["T0022", "T0021", "T0020", "T0019", "T0018"]


def test_rule_3_a_result_within_max_rows_is_whole(reader_url: str) -> None:
    result = run(reader_url, "SELECT transaction_id FROM v_takings", max_rows=TAKINGS_ROWS)
    assert len(result.rows) == result.total_rows == TAKINGS_ROWS


def test_an_empty_result_has_no_rows_and_keeps_its_columns(reader_url: str) -> None:
    result = run(reader_url, "SELECT business_date FROM v_takings WHERE false")
    assert (result.columns, result.rows, result.total_rows) == (["business_date"], [], 0)


# --- rule 4: untrusted columns ------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "untrusted"),
    [
        ("SELECT * FROM v_content", ["caption"]),
        ("SELECT caption AS words, views FROM v_content", ["words"]),
        ("WITH x AS (SELECT caption AS c FROM v_content) SELECT c FROM x", ["c"]),
        ("SELECT upper(caption) AS shout FROM v_content", ["shout"]),
        ("SELECT caption FROM v_content UNION ALL SELECT item_name FROM v_takings", ["caption"]),
        ("SELECT note FROM v_annotations", ["note"]),
        ("SELECT name FROM v_accounts", ["name"]),
        ("SELECT item_name, sum(amount_net_gbp) FROM v_takings GROUP BY 1", ["item_name"]),
        ("SELECT platform, content_type, views FROM v_content", []),
        ("SELECT business_date, count(*) FROM v_takings GROUP BY 1", []),
        # Over-marking, on purpose: computed text in a query that reads free text.
        ("SELECT caption, upper(platform) AS p FROM v_content", ["caption", "p"]),
    ],
)
def test_rule_4_free_text_columns_are_named_untrusted(
    reader_url: str, sql: str, untrusted: list[str]
) -> None:
    assert run(reader_url, sql).untrusted == untrusted


def test_rule_4_free_text_comes_back_unchanged(reader_url: str) -> None:
    result = run(reader_url, "SELECT caption FROM v_content ORDER BY content_id")
    assert [r[0] for r in result.rows] == list(CAPTIONS)


# --- values and names ---------------------------------------------------------------------


def test_money_columns_are_numbers_whose_names_end_in_gbp(reader_url: str) -> None:
    result = run(
        reader_url,
        "SELECT sum(amount_net_gbp) AS net_gbp, 'x' AS label_gbp, count(*) AS n FROM v_takings",
    )
    assert result.money == ["net_gbp"]
    assert result.rows == [[Decimal("250.00"), "x", TAKINGS_ROWS]]


def test_values_become_cells_the_result_format_writes(reader_url: str) -> None:
    result = run(
        reader_url,
        "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY views) AS median,"
        " max(sold_at)::timestamp AS naive, interval '1 day 2 hours' AS gap,"
        " jsonb_build_object('a', 1) AS j, array_agg(DISTINCT kind) AS kinds"
        " FROM v_content, v_takings",
    )
    assert result.rows == [
        [Decimal("200.0"), "2026-11-23T14:30:00", "1 day, 2:00:00", '{"a":1}', '["sale"]']
    ]


def test_repeated_column_names_are_numbered(reader_url: str) -> None:
    result = run(
        reader_url,
        "SELECT t.business_date, c.date AS business_date FROM v_takings t"
        " JOIN v_calendar c ON c.date = t.business_date LIMIT 1",
    )
    assert result.columns == ["business_date", "business_date_2"]


def test_percent_signs_are_plain_sql(reader_url: str) -> None:
    result = run(reader_url, "SELECT count(*) FROM v_content WHERE caption LIKE '%hours%'")
    assert result.rows == [[1]]


# --- bad requests from Postgres -----------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT nope FROM v_takings", 'column "nope" does not exist'),
        ("SELECT 1 / 0", "division by zero"),
        ("SELECT 'x'::date", 'invalid input syntax for type date: "x"'),
    ],
)
def test_postgres_errors_in_the_query_are_bad_requests(
    reader_url: str, sql: str, message: str
) -> None:
    assert refused(run, reader_url, sql) == (
        f"error: bad_request: Postgres rejected the query: {message}. "
        "Check names and types with catalogue."
    )


# --- rule 8: the database's own backstops -------------------------------------------------


@pytest.mark.parametrize(
    "sql", ["SELECT * FROM fact_takings", "SELECT * FROM raw_payload", "SELECT * FROM sync_log"]
)
def test_rule_8_the_read_role_cannot_read_tables_even_past_the_parser(
    reader_url: str, sql: str
) -> None:
    assert refused(run_unchecked, reader_url, sql) == (
        "error: not_allowed: query can only read v_* views. Call catalogue for the list."
    )


def test_rule_8_the_transaction_is_read_only_even_for_the_owner(migrated_database_url: str) -> None:
    # The owner may write anything, so only the READ ONLY transaction can stop this.
    line = refused(
        run_unchecked, migrated_database_url, "SELECT nextval('sync_log_sync_run_id_seq')"
    )
    assert line == (
        "error: not_allowed: query only reads. Send a SELECT or WITH … SELECT; "
        "writes and DDL aren't allowed."
    )


def test_rule_8_the_owner_could_have_written_outside_the_session(
    migrated_database_url: str,
) -> None:
    # The failing example for the test above: outside a read-only session, it writes.
    with psycopg.connect(migrated_database_url) as conn:
        assert conn.execute("SELECT nextval('sync_log_sync_run_id_seq')").fetchone()
        conn.rollback()


# --- rule 9: timeouts ---------------------------------------------------------------------

SLOW = "SELECT count(*) FROM generate_series(1, 100000000000::bigint)"
TIMEOUT_LINE = (
    "error: timeout: the query ran past the 15-second limit. "
    "Narrow the date range, aggregate more, or use fewer joins."
)


def test_rule_9_a_query_past_the_limit_times_out(reader_url: str) -> None:
    assert refused(run, reader_url, SLOW, budget_s=1) == TIMEOUT_LINE


def test_rule_9_counting_the_rest_shares_the_same_limit(reader_url: str) -> None:
    # The first row comes at once; counting the rest is what runs long.
    sql = "SELECT g FROM generate_series(1, 100000000000::bigint) g"
    assert refused(run, reader_url, sql, max_rows=1, budget_s=1) == TIMEOUT_LINE


def test_rule_9_a_quick_query_inside_the_limit_runs(reader_url: str) -> None:
    assert run(reader_url, "SELECT count(*) FROM generate_series(1, 1000)", budget_s=1).rows


# --- rule 10: the database goes away ------------------------------------------------------


def test_rule_10_a_connection_lost_mid_query_is_unavailable(
    reader_url: str, pg_admin_url: str
) -> None:
    checked = check_query(SLOW, views=VIEWS_BY_NAME)
    with read_only_session(reader_url) as conn:
        pid = conn.info.backend_pid

        def kill() -> None:
            with psycopg.connect(pg_admin_url, autocommit=True) as admin:
                admin.execute("SELECT pg_terminate_backend(%s)", (pid,))

        timer = threading.Timer(0.5, kill)
        timer.start()
        try:
            with pytest.raises(DatabaseUnavailableError):
                run_query(conn, checked, views=VIEWS_BY_NAME, max_rows=1)
        finally:
            timer.join()
