"""The test database fixture: a real server at Neon's major version, fresh per run."""

import psycopg

from tests.conftest import NEON_PG_MAJOR, fresh_database


def test_server_runs_neons_default_major_version(database_url: str) -> None:
    with psycopg.connect(database_url) as conn:
        row = conn.execute("SHOW server_version_num").fetchone()
    assert row is not None
    assert int(row[0]) // 10000 == NEON_PG_MAJOR


def test_database_starts_empty(database_url: str) -> None:
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchone()
    assert row == (0,)


def _test_databases(admin_url: str) -> set[str]:
    with psycopg.connect(admin_url) as conn:
        rows = conn.execute(
            "SELECT datname FROM pg_database WHERE datname LIKE 'arcadehub_test_%'"
        ).fetchall()
    return {r[0] for r in rows}


def _dbname(url: str) -> str:
    return psycopg.conninfo.conninfo_to_dict(url)["dbname"]  # type: ignore[return-value]


def test_each_run_gets_a_new_database_that_is_dropped_afterwards(pg_admin_url: str) -> None:
    before = _test_databases(pg_admin_url)
    with fresh_database(pg_admin_url) as first, fresh_database(pg_admin_url) as second:
        assert _dbname(first) != _dbname(second)
        assert {_dbname(first), _dbname(second)} <= _test_databases(pg_admin_url)
    assert _test_databases(pg_admin_url) == before
