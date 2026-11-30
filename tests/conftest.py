"""Shared fixtures: a real Postgres server and a fresh database per test run.

Two ways to get a server:
- ARCADEHUB_TEST_PG_ADMIN_URL is set (CI's service container): use that server.
- Otherwise start a throwaway server from the binaries in PG_BIN
  (default /usr/lib/postgresql/<major>/bin), on a Unix socket in a temp directory.

Either way the server must run Neon's default major version (NEON_PG_MAJOR), and each
test run creates its own database and drops it afterwards.
"""

import os
import secrets
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

# Neon's default major version for new projects (neon.com/docs/postgresql/postgres-version-support,
# checked 2026-11-29). Keep in step with scripts/cloud-setup.sh and .github/workflows/check.yml.
NEON_PG_MAJOR = 18


def _as_postgres_user(cmd: list[str]) -> list[str]:
    # initdb and postgres refuse to run as root, which cloud sessions are.
    if os.geteuid() == 0:
        return ["runuser", "-u", "postgres", "--", *cmd]
    return cmd


@pytest.fixture(scope="session")
def pg_admin_url() -> Iterator[str]:
    """Connection string for a superuser on a running Postgres server."""
    external = os.environ.get("ARCADEHUB_TEST_PG_ADMIN_URL")
    if external:
        yield external
        return

    bin_dir = Path(os.environ.get("PG_BIN", f"/usr/lib/postgresql/{NEON_PG_MAJOR}/bin"))
    if not (bin_dir / "initdb").exists():
        pytest.fail(
            f"No Postgres {NEON_PG_MAJOR} server binaries in {bin_dir}. "
            "Install them (scripts/cloud-setup.sh) or set ARCADEHUB_TEST_PG_ADMIN_URL."
        )

    root = Path(tempfile.mkdtemp(prefix="arcadehub-pg-"))
    data, sock = root / "data", root / "sock"
    sock.mkdir()
    if os.geteuid() == 0:
        shutil.chown(root, "postgres")
        shutil.chown(sock, "postgres")
    initdb = [
        str(bin_dir / "initdb"),
        "-D",
        str(data),
        "-A",
        "trust",
        "-E",
        "UTF8",
        "-U",
        "postgres",
    ]
    subprocess.run(_as_postgres_user(initdb), check=True, capture_output=True)
    port = 5400 + secrets.randbelow(500)
    options = f"-c listen_addresses='' -c unix_socket_directories={sock} -p {port} -c fsync=off"
    pg_ctl = [
        str(bin_dir / "pg_ctl"),
        "-D",
        str(data),
        "-l",
        str(root / "log"),
        "-w",
        "-o",
        options,
    ]
    subprocess.run(_as_postgres_user([*pg_ctl, "start"]), check=True, capture_output=True)
    try:
        yield f"host={sock} port={port} user=postgres dbname=postgres"
    finally:
        subprocess.run(_as_postgres_user([*pg_ctl[:3], "-m", "immediate", "stop"]), check=False)
        shutil.rmtree(root, ignore_errors=True)


@contextmanager
def fresh_database(admin_url: str) -> Iterator[str]:
    """Create a new, uniquely named database; drop it on exit."""
    name = f"arcadehub_test_{secrets.token_hex(4)}"
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield psycopg.conninfo.make_conninfo(admin_url, dbname=name)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="session")
def database_url(pg_admin_url: str) -> Iterator[str]:
    """A fresh, empty database for this test run, dropped afterwards."""
    with fresh_database(pg_admin_url) as url:
        yield url


@pytest.fixture
def empty_database_url(pg_admin_url: str) -> Iterator[str]:
    """A fresh, empty database for one test, dropped afterwards."""
    with fresh_database(pg_admin_url) as url:
        yield url


@pytest.fixture(scope="module")
def migrated_database_url(pg_admin_url: str) -> Iterator[str]:
    """A fresh database with every migration in migrations/ applied, for one test module."""
    from arcadehub.db.migrate import discover, migrate

    with fresh_database(pg_admin_url) as url:
        with psycopg.connect(url) as conn:
            migrate(conn, discover())
        yield url


@pytest.fixture
def db(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    """A connection to the migrated database whose changes are rolled back after the test."""
    with psycopg.connect(migrated_database_url) as conn:
        # Start the outer transaction now, so every `with conn.transaction()` in a test is
        # a savepoint inside it and nothing a test writes survives into the next test.
        conn.execute("SELECT 1")
        try:
            yield conn
        finally:
            conn.rollback()


@contextmanager
def _login_in_group(admin_url: str, group: str) -> Iterator[str]:
    """A login role in a group role (as task 5 will create in Neon), synthetic password."""
    role, password = f"{group}_test_{secrets.token_hex(4)}", secrets.token_hex(16)
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                sql.Identifier(role), sql.Literal(password), sql.Identifier(group)
            )
        )
    try:
        yield psycopg.conninfo.make_conninfo(admin_url, user=role, password=password)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


@pytest.fixture(scope="module")
def reader_url(migrated_database_url: str) -> Iterator[str]:
    """A login role in the MCP read group."""
    with _login_in_group(migrated_database_url, "arcadehub_reader") as url:
        yield url


@pytest.fixture(scope="module")
def context_url(migrated_database_url: str) -> Iterator[str]:
    """A login role in the context-write group (add_annotation, set_school_period)."""
    with _login_in_group(migrated_database_url, "arcadehub_context") as url:
        yield url


@pytest.fixture(scope="module")
def ingest_url(migrated_database_url: str) -> Iterator[str]:
    """A login role in the ingest group (the sync job and /import)."""
    with _login_in_group(migrated_database_url, "arcadehub_ingest") as url:
        yield url
