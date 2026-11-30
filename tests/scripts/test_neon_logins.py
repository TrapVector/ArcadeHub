"""scripts/neon_logins.py: the Neon logins Jeff creates from Cloud Shell (docs/deploy.md).

Against the test Postgres: each login can do what its group can and no more, the read
login has its statement timeout, and a second run resets passwords without duplicates.
The URL handling is checked on synthetic Neon-shaped strings.
"""

import importlib.util
import json
import secrets
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from urllib.parse import quote

import psycopg
import pytest
from psycopg import conninfo, sql

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/neon_logins.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("neon_logins", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


nl = _load()

NEON_OWNER = (
    "postgresql://neondb_owner:synthetic-owner-pw@ep-quiet-sky-a1b2c3d4.eu-west-2.aws.neon.tech"
    "/neondb?sslmode=require&channel_binding=require"
)


# --- URLs (pure) -------------------------------------------------------------------


def test_owner_url_gets_certificate_checks_and_keeps_the_rest() -> None:
    assert nl.with_tls(NEON_OWNER) == (
        "postgresql://neondb_owner:synthetic-owner-pw@ep-quiet-sky-a1b2c3d4.eu-west-2.aws."
        "neon.tech/neondb?sslmode=verify-full&channel_binding=require"
        "&sslrootcert=/etc/ssl/certs/ca-certificates.crt"
    )


@pytest.mark.parametrize("bad", ["", "not a url", "mysql://u:p@h/db", "postgresql:///db"])
def test_owner_url_refuses_anything_else(bad: str) -> None:
    with pytest.raises(ValueError, match="postgresql://"):
        nl.with_tls(bad)


@pytest.mark.parametrize(
    ("host", "pooled"),
    [
        ("ep-sky-a1.eu-west-2.aws.neon.tech", "ep-sky-a1-pooler.eu-west-2.aws.neon.tech"),
        ("ep-sky-a1-pooler.eu-west-2.aws.neon.tech", "ep-sky-a1-pooler.eu-west-2.aws.neon.tech"),
    ],
)
def test_pooled_host_adds_pooler_after_the_endpoint_id(host: str, pooled: str) -> None:
    assert nl.pooled_host(host) == pooled


def test_login_urls_are_pooled_with_tls_one_per_key() -> None:
    passwords = {login: f"synthetic-{i}" for i, login in enumerate(nl.LOGINS)}
    urls = nl.login_urls(NEON_OWNER, passwords)
    assert set(urls) == {"reader", "context", "ingest"}
    assert urls["reader"] == (
        "postgresql://arcadehub_mcp:synthetic-0@ep-quiet-sky-a1b2c3d4-pooler.eu-west-2.aws."
        "neon.tech/neondb?sslmode=verify-full&channel_binding=require"
        "&sslrootcert=/etc/ssl/certs/ca-certificates.crt"
    )
    assert "synthetic-owner-pw" not in json.dumps(urls)
    assert "neondb_owner" not in json.dumps(urls)


def test_login_urls_keys_match_the_servers_db_urls() -> None:
    from arcadehub.adapters.secrets import DbLogin

    assert {key for _, key in nl.LOGINS.values()} == {k.value for k in DbLogin}


def test_group_roles_match_migration_0001() -> None:
    migration = (ROOT / "migrations/0001_initial.sql").read_text()
    assert "ARRAY['arcadehub_ingest', 'arcadehub_reader', 'arcadehub_context']" in migration
    assert {group for group, _ in nl.LOGINS.values()} == {
        "arcadehub_ingest",
        "arcadehub_reader",
        "arcadehub_context",
    }


def test_passwords_are_long_random_and_never_three_in_a_row() -> None:
    drawn = {nl.password() for _ in range(200)}
    assert len(drawn) == 200
    for pw in drawn:
        assert len(pw) == 48
        assert all(pw[i] != pw[i + 1] or pw[i] != pw[i + 2] for i in range(len(pw) - 2))


# --- against Postgres --------------------------------------------------------------


def test_psql_is_installed() -> None:
    # Cloud Shell has it; so do CI's runner and the cloud environment. No silent skips.
    assert shutil.which("psql") is not None


def _drop_logins(admin_url: str) -> None:
    with psycopg.connect(admin_url, autocommit=True) as conn:
        for login in nl.LOGINS:
            conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(login)))


@pytest.fixture
def logins(migrated_database_url: str) -> Iterator[dict[str, str]]:
    """Runs create_logins as the owner and yields each login's password."""
    _drop_logins(migrated_database_url)
    passwords = {login: nl.password() for login in nl.LOGINS}
    nl.create_logins(migrated_database_url, passwords)
    try:
        yield passwords
    finally:
        _drop_logins(migrated_database_url)


def _connect(base: str, login: str, password: str) -> psycopg.Connection:
    return psycopg.connect(conninfo.make_conninfo(base, user=login, password=password))


def test_each_login_is_in_its_group_only_and_not_privileged(
    migrated_database_url: str, logins: dict[str, str]
) -> None:
    with psycopg.connect(migrated_database_url) as conn:
        rows = conn.execute(
            """
            SELECT r.rolname, r.rolcanlogin, r.rolsuper, r.rolcreaterole, r.rolcreatedb,
                   array_agg(g.rolname ORDER BY g.rolname)
              FROM pg_roles r
              JOIN pg_auth_members m ON m.member = r.oid
              JOIN pg_roles g ON g.oid = m.roleid
             WHERE r.rolname = ANY(%s)
             GROUP BY 1, 2, 3, 4, 5 ORDER BY 1
            """,
            [list(nl.LOGINS)],
        ).fetchall()
    assert rows == [
        ("arcadehub_context_login", True, False, False, False, ["arcadehub_context"]),
        ("arcadehub_ingest_login", True, False, False, False, ["arcadehub_ingest"]),
        ("arcadehub_mcp", True, False, False, False, ["arcadehub_reader"]),
    ]


def test_reader_login_reads_views_not_tables_with_its_timeout(
    migrated_database_url: str, logins: dict[str, str]
) -> None:
    with _connect(migrated_database_url, "arcadehub_mcp", logins["arcadehub_mcp"]) as conn:
        assert conn.execute("SHOW statement_timeout").fetchone() == ("15s",)
        conn.execute("SELECT count(*) FROM v_sources")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT count(*) FROM raw_payload")


def test_context_login_can_insert_an_annotation_only(
    migrated_database_url: str, logins: dict[str, str]
) -> None:
    pw = logins["arcadehub_context_login"]
    with (
        _connect(migrated_database_url, "arcadehub_context_login", pw) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("DELETE FROM annotations")


def _password_hashes(admin_url: str) -> dict[str, str]:
    # The test server may trust local logins, so passwords are compared as stored hashes.
    with psycopg.connect(admin_url) as conn:
        rows = conn.execute(
            "SELECT rolname, rolpassword FROM pg_authid WHERE rolname = ANY(%s)",
            [list(nl.LOGINS)],
        ).fetchall()
    return {name: hashed for name, hashed in rows}


def test_running_again_resets_passwords_and_keeps_one_of_each(
    migrated_database_url: str, logins: dict[str, str]
) -> None:
    before = _password_hashes(migrated_database_url)
    nl.create_logins(migrated_database_url, {login: nl.password() for login in nl.LOGINS})
    after = _password_hashes(migrated_database_url)
    assert set(before) == set(after) == set(nl.LOGINS)
    assert all(before[login] != after[login] for login in nl.LOGINS)
    assert all(h.startswith("SCRAM-SHA-256$") for h in after.values())


def test_logins_made_before_the_first_migration_get_their_rights(empty_database_url: str) -> None:
    # docs/deploy.md creates the logins before the first deploy migrates; 0001 then
    # grants the groups their rights, and the logins inherit them.
    from arcadehub.db.migrate import discover, migrate

    _drop_logins(empty_database_url)
    passwords = {login: nl.password() for login in nl.LOGINS}
    try:
        nl.create_logins(empty_database_url, passwords)
        with psycopg.connect(empty_database_url) as conn:
            migrate(conn, discover())
        with _connect(empty_database_url, "arcadehub_mcp", passwords["arcadehub_mcp"]) as conn:
            conn.execute("SELECT count(*) FROM v_sources")
    finally:
        _drop_logins(empty_database_url)


def _as_url(conn_string: str) -> str:
    """The test server's address as a postgresql:// URL (a socket goes in ?host=)."""
    info = conninfo.conninfo_to_dict(conn_string)
    host = str(info.get("host", "localhost"))
    user = quote(str(info.get("user", "postgres")), safe="")
    password = info.get("password")
    auth = f"{user}:{quote(str(password), safe='')}" if password else user
    port = info.get("port", 5432)
    query = f"?host={quote(host, safe='/')}" if host.startswith("/") else ""
    netloc = f"{auth}@{'localhost' if query else host}:{port}"
    return f"postgresql://{netloc}/{info['dbname']}{query}"


def test_logins_command_prints_only_the_json(migrated_database_url: str) -> None:
    owner_url = _as_url(migrated_database_url)
    _drop_logins(migrated_database_url)
    try:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "logins"],
            env={"PATH": "/usr/bin:/bin", "ARCADEHUB_DATABASE_URL": owner_url},
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        _drop_logins(migrated_database_url)
    assert result.returncode == 0, result.stderr
    urls = json.loads(result.stdout)
    assert set(urls) == {"reader", "context", "ingest"}
    assert all("sslmode=verify-full" in u for u in urls.values())
    assert result.stderr == (
        "Logins ready: arcadehub_mcp, arcadehub_context_login, arcadehub_ingest_login.\n"
    )


def test_unknown_command_prints_usage() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert (result.returncode, result.stdout) == (2, "")
    assert result.stderr.startswith("usage:")


def test_logins_needs_the_owner_url() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "logins"],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == "error: ARCADEHUB_DATABASE_URL isn't set.\n"


def test_owner_url_command_reads_stdin_and_prints_no_newline() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "owner-url"],
        input=NEON_OWNER + "\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == nl.with_tls(NEON_OWNER)
    assert secrets.compare_digest(result.stderr, "")


def test_a_psql_error_never_quotes_the_statement(migrated_database_url: str) -> None:
    # A failing statement that held a password must not reach the terminal.
    with pytest.raises(RuntimeError) as e:
        nl._psql(migrated_database_url, "SELECT 'synthetic-password-marker' +;")
    message = str(e.value)
    assert message.startswith("psql failed: ")
    assert "synthetic-password-marker" not in message
    assert "\n" not in message
