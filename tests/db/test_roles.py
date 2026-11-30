"""Database roles (docs/schema.md Roles; validation rules 7-9; spec R7.2, R8.1, R8.2, R4.5).

Two kinds of test: a privilege matrix over every relation, so a future table or view
that forgets its grants fails here; and behavior tests that act as each role.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import psycopg
import pytest
from psycopg import sql

INGEST, READER, CONTEXT = "arcadehub_ingest", "arcadehub_reader", "arcadehub_context"
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
NOW = datetime(2026, 11, 29, 5, 0, tzinfo=UTC)

INGEST_READ_ONLY = {"dim_unit", "dim_source", "annotations", "school_periods"}
INGEST_INSERT_ONLY = {"raw_payload", "fact_content_snapshot"}
INGEST_NO_DELETE = {"sync_log"}
CONTEXT_INSERT = {"annotations", "school_periods"}


def expected(role: str, relation: str) -> set[str]:
    """The table-level privileges each role should hold on each relation."""
    is_view = relation.startswith("v_")
    if role == READER:
        return {"SELECT"} if is_view else set()
    if role == CONTEXT:
        if is_view:
            return {"SELECT"}  # through membership of the reader role
        return {"INSERT"} if relation in CONTEXT_INSERT else set()
    # ingest
    if is_view or relation == "schema_migrations":
        return set()
    if relation in INGEST_READ_ONLY:
        return {"SELECT"}
    if relation in INGEST_INSERT_ONLY:
        return {"SELECT", "INSERT"}
    if relation in INGEST_NO_DELETE:
        return {"SELECT", "INSERT", "UPDATE"}
    return {"SELECT", "INSERT", "UPDATE", "DELETE"}


def relations(db: psycopg.Connection) -> list[str]:
    rows = db.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'v') ORDER BY 1"
    ).fetchall()
    return [r[0] for r in rows]


@pytest.mark.parametrize("role", [INGEST, READER, CONTEXT])
def test_privilege_matrix_over_every_relation(db: psycopg.Connection, role: str) -> None:
    rels = relations(db)
    assert len(rels) > 30
    wrong = {}
    for rel in rels:
        held = {
            p
            for p in PRIVILEGES
            if db.execute("SELECT has_table_privilege(%s, %s, %s)", (role, rel, p)).fetchone()
            == (True,)
        }
        if held != expected(role, rel):
            wrong[rel] = (sorted(held), sorted(expected(role, rel)))
    assert wrong == {}


@pytest.mark.parametrize("role", [INGEST, READER, CONTEXT, "public"])
def test_no_role_can_create_objects(db: psycopg.Connection, role: str) -> None:
    row = db.execute("SELECT has_schema_privilege(%s, 'public', 'CREATE')", (role,)).fetchone()
    assert row == (False,)
    row = db.execute(
        "SELECT has_database_privilege(%s, current_database(), 'CREATE')", (role,)
    ).fetchone()
    assert row == (False,)


@pytest.mark.parametrize("role", [INGEST, READER, CONTEXT, "public"])
def test_no_role_can_create_temporary_tables(db: psycopg.Connection, role: str) -> None:
    row = db.execute(
        "SELECT has_database_privilege(%s, current_database(), 'TEMPORARY')", (role,)
    ).fetchone()
    assert row == (False,)


@pytest.mark.parametrize("role", [INGEST, READER, CONTEXT])
def test_creating_a_temporary_table_is_refused(db: psycopg.Connection, role: str) -> None:
    refused(db, role, "CREATE TEMP TABLE sneaky (x int)")


def test_public_has_no_access_to_the_schema(db: psycopg.Connection) -> None:
    row = db.execute("SELECT has_schema_privilege('public', 'public', 'USAGE')").fetchone()
    assert row == (False,)


def test_roles_cannot_log_in(db: psycopg.Connection) -> None:
    rows = db.execute(
        "SELECT rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls "
        "FROM pg_roles WHERE rolname = ANY (%s) ORDER BY 1",
        ([INGEST, READER, CONTEXT],),
    ).fetchall()
    assert len(rows) == 3
    assert all(r[1:] == (False, False, False, False, False) for r in rows)


# --- acting as each role ----------------------------------------------------------


@contextmanager
def as_role(db: psycopg.Connection, role: str) -> Iterator[None]:
    """Run as the role inside a savepoint, so a refused statement doesn't end the test."""
    with db.transaction():
        db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        yield


def refused(db: psycopg.Connection, role: str, statement: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege), as_role(db, role):
        db.execute(statement.encode())


def allowed(db: psycopg.Connection, role: str, statement: str) -> None:
    with as_role(db, role):
        db.execute(statement.encode())


ANNOTATION = (
    "INSERT INTO annotations (unit_id, date_from, date_to, note) "
    "VALUES ('hemel', '2026-11-01', '2026-11-02', 'synthetic note')"
)
SCHOOL_PERIOD = (
    "INSERT INTO school_periods (unit_id, date_from, date_to, period, source_note) "
    "VALUES ('hemel', '2026-10-26', '2026-10-30', 'half_term', 'synthetic')"
)
SYNC_RUN = (
    "INSERT INTO sync_log (unit_id, source, run_kind, started_at, status) "
    "VALUES ('hemel', 'bank_holidays', 'incremental', '2026-11-29T05:00Z', 'running')"
)


# rule 7: the read role (R7.2)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM v_calendar",
        "SELECT * FROM v_takings",
        "SELECT * FROM v_takings_items",
        "SELECT * FROM v_annotations",
        "SELECT count(*) FROM v_school_periods",
    ],
)
def test_rule_7_reader_can_select_views(db: psycopg.Connection, statement: str) -> None:
    allowed(db, READER, statement)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM fact_takings",
        "SELECT * FROM fact_takings_item",
        "SELECT * FROM dim_calendar",
        "SELECT * FROM raw_payload",
        "SELECT * FROM annotations",
        "SELECT * FROM schema_migrations",
        "INSERT INTO v_annotations (unit_id, date_from, date_to, note) "
        "VALUES ('hemel', '2026-11-01', '2026-11-01', 'x')",
        "UPDATE v_sources SET description = 'x'",
        "DELETE FROM v_school_periods",
        ANNOTATION,
        SYNC_RUN,
        "CREATE TABLE sneaky (id int)",
        "CREATE VIEW v_sneaky AS SELECT 1",
        "TRUNCATE sync_log",
    ],
)
def test_rule_7_reader_cannot_read_tables_or_write_anything(
    db: psycopg.Connection, statement: str
) -> None:
    refused(db, READER, statement)


# rule 8: the context role (R8.1, R8.2, R8.3)


def test_rule_8_context_can_insert_an_annotation_and_read_back_its_id(
    db: psycopg.Connection,
) -> None:
    with as_role(db, CONTEXT):
        row = db.execute(f"{ANNOTATION} RETURNING annotation_id".encode()).fetchone()
        assert row is not None
        notes = db.execute(
            "SELECT note FROM v_annotations WHERE annotation_id = %s", (row[0],)
        ).fetchall()
    assert notes == [("synthetic note",)]


def test_rule_8_context_can_insert_a_school_period_and_read_back_its_id(
    db: psycopg.Connection,
) -> None:
    with as_role(db, CONTEXT):
        row = db.execute(f"{SCHOOL_PERIOD} RETURNING entry_id".encode()).fetchone()
        assert row is not None


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE annotations SET note = 'changed'",
        "DELETE FROM annotations",
        "UPDATE school_periods SET period = 'term'",
        "DELETE FROM school_periods",
        "TRUNCATE annotations",
        f"{ANNOTATION} RETURNING note",
        "SELECT note FROM annotations",
        "SELECT * FROM school_periods",
        SYNC_RUN,
        "INSERT INTO dim_calendar VALUES "
        "('hemel', '2026-11-01', 7, 'Sun', '2026-10-26', '2026-11-01', false, NULL)",
        "UPDATE dim_source SET description = 'x'",
        "SELECT * FROM fact_takings",
        "CREATE TABLE sneaky (id int)",
    ],
)
def test_rule_8_context_cannot_update_delete_or_write_elsewhere(
    db: psycopg.Connection, statement: str
) -> None:
    refused(db, CONTEXT, statement)


# rule 9: the ingest role (R4.5, §4.8)


def test_rule_9_ingest_can_write_facts_and_finish_a_run(db: psycopg.Connection) -> None:
    with as_role(db, INGEST):
        row = db.execute(f"{SYNC_RUN} RETURNING sync_run_id".encode()).fetchone()
        assert row is not None
        db.execute(
            "UPDATE sync_log SET status = 'success', finished_at = %s WHERE sync_run_id = %s",
            (NOW, row[0]),
        )
        db.execute(
            "INSERT INTO dim_calendar VALUES "
            "('hemel', '2026-11-01', 7, 'Sun', '2026-10-26', '2026-11-01', false, NULL)"
        )
        db.execute("DELETE FROM dim_calendar WHERE date = '2026-11-01'")
        db.execute("SELECT * FROM school_periods")


def test_rule_9_ingest_can_insert_a_snapshot_but_not_change_one(db: psycopg.Connection) -> None:
    with as_role(db, INGEST):
        run = db.execute(f"{SYNC_RUN} RETURNING sync_run_id".encode()).fetchone()
        assert run is not None
        raw = db.execute(
            "INSERT INTO raw_payload (unit_id, source, sync_run_id, received_at, request, "
            "payload, sha256) VALUES ('hemel', 'instagram', %s, %s, 'synthetic', '{}', 'x') "
            "RETURNING raw_payload_id",
            (run[0], NOW),
        ).fetchone()
        assert raw is not None
        db.execute(
            "INSERT INTO dim_account (unit_id, source, account_id, updated_at) "
            "VALUES ('hemel', 'instagram', 'acct-1', %s)",
            (NOW,),
        )
        db.execute(
            "INSERT INTO dim_calendar VALUES "
            "('hemel', '2026-11-01', 7, 'Sun', '2026-10-26', '2026-11-01', false, NULL)"
        )
        db.execute(
            "INSERT INTO dim_content (unit_id, source, account_id, content_id, platform, "
            "content_type, published_at, published_date, updated_at) VALUES "
            "('hemel', 'instagram', 'acct-1', 'media-1', 'instagram', 'story', %s, "
            "'2026-11-01', %s)",
            (NOW, NOW),
        )
        db.execute(
            "INSERT INTO fact_content_snapshot (unit_id, source, content_id, capture_method, "
            "captured_at, snapshot_date, is_final, views, sync_run_id, raw_payload_id) VALUES "
            "('hemel', 'instagram', 'media-1', 'poll', %s, '2026-11-01', false, 10, %s, %s)",
            (NOW, run[0], raw[0]),
        )
    refused(db, INGEST, "UPDATE fact_content_snapshot SET views = 11")
    refused(db, INGEST, "DELETE FROM fact_content_snapshot")


@pytest.mark.parametrize(
    "statement",
    [
        ANNOTATION,
        SCHOOL_PERIOD,
        "UPDATE annotations SET note = 'x'",
        "DELETE FROM school_periods",
        "DELETE FROM raw_payload",
        "UPDATE raw_payload SET request = 'x'",
        "DELETE FROM sync_log",
        "INSERT INTO dim_source VALUES ('new', 'x', 'api', 'x')",
        "UPDATE dim_unit SET name = 'x'",
        "TRUNCATE fact_takings",
        "CREATE TABLE sneaky (id int)",
    ],
)
def test_rule_9_ingest_cannot_write_context_or_rewrite_history(
    db: psycopg.Connection, statement: str
) -> None:
    refused(db, INGEST, statement)


def test_db_fixture_keeps_tests_independent_first(db: psycopg.Connection) -> None:
    # Writes inside a nested transaction block, as as_role does.
    with db.transaction():
        db.execute(SYNC_RUN)


def test_db_fixture_keeps_tests_independent_second(db: psycopg.Connection) -> None:
    # Runs after the test above (file order): its row must be gone.
    assert db.execute("SELECT count(*) FROM sync_log").fetchone() == (0,)
