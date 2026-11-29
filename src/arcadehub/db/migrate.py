"""A small migration runner: plain SQL files in migrations/, applied once each, in order.

Each applied file is recorded in schema_migrations with its SHA-256. A run:
1. takes an advisory lock, so two runs can't interleave;
2. checks every applied file is still present and unchanged, and that no new file
   sorts before one already applied;
3. applies the new files in filename order.
All in one transaction: if any step fails, nothing is applied.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"
FILENAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
# Any fixed number works; it only has to be the same for every run.
_LOCK_KEY = 0x4152434144454855  # "ARCADEHU"

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename text PRIMARY KEY,
    sha256 text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


@dataclass(frozen=True)
class Migration:
    filename: str
    sql: str
    sha256: str


@dataclass(frozen=True)
class MigrateResult:
    applied: list[str]
    already_applied: int


class MigrationError(Exception):
    """A problem that stops the run before anything is applied. The message is for people."""


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Every migration file in the directory, in filename order."""
    if not directory.is_dir():
        raise MigrationError(f"the migrations folder {directory.name}/ doesn't exist.")
    migrations = []
    for path in sorted(directory.glob("*.sql")):
        if not FILENAME.match(path.name):
            raise MigrationError(
                f"{path.name} isn't a valid migration name. Use NNNN_lowercase_words.sql."
            )
        data = path.read_bytes()
        migrations.append(
            Migration(path.name, data.decode("utf-8"), hashlib.sha256(data).hexdigest())
        )
    return migrations


def migrate(conn: psycopg.Connection, migrations: list[Migration]) -> MigrateResult:
    """Apply the migrations not yet applied. Raises MigrationError, applying nothing."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        conn.execute(_CREATE_TABLE)
        applied: dict[str, str] = {
            name: sha
            for name, sha in conn.execute("SELECT filename, sha256 FROM schema_migrations")
        }
        on_disk = {m.filename: m for m in migrations}

        for name, sha in sorted(applied.items()):
            if name not in on_disk:
                raise MigrationError(
                    f"{name} was applied but is missing from the migrations folder. "
                    "Restore it. Nothing was applied."
                )
            if on_disk[name].sha256 != sha:
                raise MigrationError(
                    f"{name} has changed since it was applied. Applied migrations can't be "
                    "edited; add a new migration instead. Nothing was applied."
                )

        pending = [m for m in migrations if m.filename not in applied]
        last_applied = max(applied, default="")
        for m in pending:
            if m.filename < last_applied:
                raise MigrationError(
                    f"{m.filename} sorts before {last_applied}, which is already applied. "
                    "Give it a higher number. Nothing was applied."
                )

        for m in pending:
            conn.execute(m.sql.encode("utf-8"))
            conn.execute(
                "INSERT INTO schema_migrations (filename, sha256) VALUES (%s, %s)",
                (m.filename, m.sha256),
            )
    return MigrateResult(applied=[m.filename for m in pending], already_applied=len(applied))
