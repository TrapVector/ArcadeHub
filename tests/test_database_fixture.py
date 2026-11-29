"""The test database fixture: a real server at Neon's major version, fresh per run."""

import psycopg

from tests.conftest import NEON_PG_MAJOR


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


def test_database_is_fresh_per_run(database_url: str) -> None:
    with psycopg.connect(database_url) as conn:
        row = conn.execute("SELECT current_database()").fetchone()
    assert row is not None
    assert row[0].startswith("arcadehub_test_")
