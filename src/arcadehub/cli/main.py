"""Entry point for the hub command. Subcommands arrive with the tasks that need them."""

import argparse
import os
import sys
from collections.abc import Sequence

import httpx
import psycopg

from arcadehub.adapters.github_issues import GitHubIssues
from arcadehub.adapters.secrets import (
    BadSecretError,
    DbLogin,
    EnvSecrets,
    MissingSecretError,
    Secret,
    database_url,
)
from arcadehub.cli import import_command
from arcadehub.cli import sync as sync_commands
from arcadehub.clock import SystemClock
from arcadehub.db import migrate as migrations
from arcadehub.sync.registry import build_source

DATABASE_URL_VAR = "ARCADEHUB_DATABASE_URL"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hub", description="ArcadeHub command-line tools.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.add_parser("migrate", help="Apply database migrations.")
    import_command.add_parser(commands)
    sync_commands.add_commands(commands)
    return parser


def _plural(n: int) -> str:
    return f"{n} migration" if n == 1 else f"{n} migrations"


def run_migrate() -> int:
    url = os.environ.get(DATABASE_URL_VAR)
    if not url:
        print(
            f"error: {DATABASE_URL_VAR} isn't set. Set it to the database's connection string.",
            file=sys.stderr,
        )
        return 1
    try:
        found = migrations.discover(migrations.MIGRATIONS_DIR)
        # Never print the connection error itself: it can include the host and user.
        try:
            conn = psycopg.connect(url)
        except psycopg.OperationalError:
            print("error: can't connect to the database.", file=sys.stderr)
            return 1
        with conn:
            result = migrations.migrate(conn, found)
    except migrations.MigrationError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if not result.applied:
        print(f"Nothing to apply: {_plural(result.already_applied)} already applied.")
        return 0
    for name in result.applied:
        print(f"Applied {name}.")
    print(f"Done: {len(result.applied)} applied, {result.already_applied} already applied.")
    return 0


def _sync_deps() -> sync_commands.Deps:
    """The real clock, ingest login, HTTP client and GitHub issues client.

    Raises MissingSecretError or BadSecretError, whose messages name only the variable.
    Without ARCADEHUB_GITHUB_TOKEN, runs still go ahead and failures say no issue was filed.
    """
    secrets = EnvSecrets()
    url = database_url(secrets, DbLogin.INGEST)
    http = httpx.Client(headers={"User-Agent": "arcadehub-sync"})
    try:
        issues: GitHubIssues | None = GitHubIssues(http, secrets.get(Secret.GITHUB_TOKEN))
    except MissingSecretError:
        issues = None
    return sync_commands.Deps(
        clock=SystemClock(),
        connect=lambda: psycopg.connect(url),
        make_source=lambda name: build_source(name, http, secrets),
        issues=issues,
        out=sys.stdout,
    )


def run_sync_command(args: argparse.Namespace) -> int:
    try:
        deps = _sync_deps()
    except (MissingSecretError, BadSecretError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        if args.command == "sync":
            return sync_commands.run_sync(args, deps)
        if args.command == "backfill":
            return sync_commands.run_backfill(args, deps)
        return sync_commands.run_rebuild(args, deps)
    except psycopg.OperationalError:
        # Never print the connection error itself: it can include the host and user.
        print("error: can't connect to the database.", file=sys.stderr)
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "migrate":
        return run_migrate()
    if args.command == "import":
        return import_command.run_import(args)
    if args.command in ("sync", "backfill", "rebuild"):
        return run_sync_command(args)
    parser.print_help()
    return 0
