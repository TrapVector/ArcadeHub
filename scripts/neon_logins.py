#!/usr/bin/env python3
"""Neon logins for ArcadeHub: run by Jeff in Google Cloud Shell (docs/deploy.md, step 5).

Standard library only, plus `psql`, both already in Cloud Shell.

    owner-url   Reads a connection string Neon gave (the owner's, direct) on stdin and
                prints it with certificate checks turned on, for the db-owner-url secret.
    logins      Connects as the owner (ARCADEHUB_DATABASE_URL), creates or updates the
                three logins with new random passwords, and prints the db-urls JSON
                for Secret Manager on stdout.

Nothing secret is ever printed to the terminal: stdout goes straight into gcloud. Each
login is a member of its group role only, never neon_superuser (Neon gives that to roles
made in its console, so logins are made here, in SQL). The group roles are created if
missing; migration 0001 skips existing ones. Running `logins` again resets the passwords,
so its output must then become a new version of db-urls.
"""

import json
import os
import re
import secrets
import subprocess
import sys
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

# Login role → (group role, db-urls key). Group names as in migrations/0001_initial.sql.
LOGINS = {
    "arcadehub_mcp": ("arcadehub_reader", "reader"),
    "arcadehub_context_login": ("arcadehub_context", "context"),
    "arcadehub_ingest_login": ("arcadehub_ingest", "ingest"),
}
# The read login's backstop timeout; the server also sets one per session (db/reader.py).
READER_STATEMENT_TIMEOUT = "15s"
# Debian's CA bundle: in Cloud Shell and in the service's image (python:3.12-slim).
CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"

SQL = """
\\set ON_ERROR_STOP on
BEGIN;
SELECT format('CREATE ROLE %I NOLOGIN', g)
  FROM unnest(ARRAY['arcadehub_reader', 'arcadehub_context', 'arcadehub_ingest']) AS g
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = g) \\gexec
SELECT format('CREATE ROLE %I LOGIN', r)
  FROM unnest(ARRAY['arcadehub_mcp', 'arcadehub_context_login', 'arcadehub_ingest_login']) AS r
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = r) \\gexec
ALTER ROLE arcadehub_mcp LOGIN NOCREATEDB NOCREATEROLE PASSWORD :'pw_arcadehub_mcp';
ALTER ROLE arcadehub_context_login LOGIN NOCREATEDB NOCREATEROLE
    PASSWORD :'pw_arcadehub_context_login';
ALTER ROLE arcadehub_ingest_login LOGIN NOCREATEDB NOCREATEROLE
    PASSWORD :'pw_arcadehub_ingest_login';
GRANT arcadehub_reader TO arcadehub_mcp;
GRANT arcadehub_context TO arcadehub_context_login;
GRANT arcadehub_ingest TO arcadehub_ingest_login;
ALTER ROLE arcadehub_mcp SET statement_timeout = :'reader_timeout';
COMMIT;
"""

# Every login's group memberships must be exactly its own group, afterwards.
CHECK_SQL = """
SELECT r.rolname || '=' || coalesce(string_agg(g.rolname, ',' ORDER BY g.rolname), '')
  FROM pg_roles r
  LEFT JOIN pg_auth_members m ON m.member = r.oid
  LEFT JOIN pg_roles g ON g.oid = m.roleid
 WHERE r.rolname IN ('arcadehub_mcp', 'arcadehub_context_login', 'arcadehub_ingest_login')
 GROUP BY r.rolname ORDER BY r.rolname;
"""


def password() -> str:
    """48 hex characters (192 bits; Neon needs 60). Neon's guidance also asks for no
    character three times in a row, so such draws are skipped."""
    while True:
        candidate = secrets.token_hex(24)
        if not re.search(r"(.)\1\1", candidate):
            return candidate


def with_tls(url: str) -> str:
    """The URL with sslmode=verify-full and Debian's CA bundle; other parameters kept."""
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql") or not parts.hostname:
        raise ValueError("that isn't a postgresql:// connection string with a host.")
    query = dict(parse_qsl(parts.query))
    query.update({"sslmode": "verify-full", "sslrootcert": CA_BUNDLE})
    return urlunsplit(parts._replace(query=urlencode(query, safe="/")))


def pooled_host(host: str) -> str:
    """Neon's pooled host: `-pooler` after the endpoint ID, the host's first label."""
    first, dot, rest = host.partition(".")
    if first.endswith("-pooler"):
        return host
    return f"{first}-pooler{dot}{rest}"


def login_urls(owner_url: str, passwords: dict[str, str], *, pooled: bool = True) -> dict[str, str]:
    """db-urls: each login's URL, on the owner's host (pooled) and database, with TLS."""
    parts = urlsplit(with_tls(owner_url))
    assert parts.hostname is not None
    host = pooled_host(parts.hostname) if pooled else parts.hostname
    port = f":{parts.port}" if parts.port else ""
    urls = {}
    for login, (_, key) in LOGINS.items():
        netloc = f"{quote(login, safe='')}:{quote(passwords[login], safe='')}@{host}{port}"
        urls[key] = urlunsplit(parts._replace(netloc=netloc))
    return urls


def _psql(owner_url: str, script: str) -> str:
    result = subprocess.run(
        # Terse errors: no "LINE n: …" echo of the statement, which could hold a password.
        [
            "psql",
            "--no-psqlrc",
            "--quiet",
            "--tuples-only",
            "--no-align",
            "--set=VERBOSITY=terse",
            "--set=ON_ERROR_STOP=on",
            owner_url,
        ],
        input=script,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        # Only psql's first error line: the error itself, never the statement text.
        lines = result.stderr.strip().splitlines()
        raise RuntimeError(f"psql failed: {lines[0] if lines else f'exit {result.returncode}'}")
    return result.stdout


def create_logins(owner_url: str, passwords: dict[str, str]) -> None:
    variables = "".join(f"\\set pw_{login} '{pw}'\n" for login, pw in passwords.items())
    variables += f"\\set reader_timeout '{READER_STATEMENT_TIMEOUT}'\n"
    _psql(owner_url, variables + SQL)
    found = _psql(owner_url, CHECK_SQL).split()
    expected = sorted(f"{login}={group}" for login, (group, _) in LOGINS.items())
    if found != expected:
        raise RuntimeError(f"unexpected role memberships: {found}")


def main(argv: list[str]) -> int:
    if argv == ["owner-url"]:
        try:
            print(with_tls(sys.stdin.read().strip()), end="")
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        return 0
    if argv == ["logins"]:
        owner_url = os.environ.get("ARCADEHUB_DATABASE_URL", "")
        if not owner_url:
            print("error: ARCADEHUB_DATABASE_URL isn't set.", file=sys.stderr)
            return 1
        passwords = {login: password() for login in LOGINS}
        try:
            create_logins(owner_url, passwords)
            urls = login_urls(owner_url, passwords)
        except (RuntimeError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(json.dumps(urls), end="")
        print(f"Logins ready: {', '.join(LOGINS)}.", file=sys.stderr)
        return 0
    print("usage: neon_logins.py owner-url | logins", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
