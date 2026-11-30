"""Entry point for the hub command. Subcommands arrive with the tasks that need them."""

import argparse
import os
import sys
from collections.abc import Sequence

import psycopg

from arcadehub.cli import import_command
from arcadehub.db import migrate as migrations

DATABASE_URL_VAR = "ARCADEHUB_DATABASE_URL"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hub", description="ArcadeHub command-line tools.")
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.add_parser("migrate", help="Apply database migrations.")
    import_command.add_parser(commands)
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "migrate":
        return run_migrate()
    if args.command == "import":
        return import_command.run_import(args)
    parser.print_help()
    return 0
