"""The migration runner and hub migrate (task 2; docs/schema.md validation rule 2)."""

import re
from pathlib import Path

import psycopg
import pytest

from arcadehub.cli.main import main
from arcadehub.db import migrate as migrations
from arcadehub.db.migrate import MigrationError, discover, migrate


def write(directory: Path, name: str, sql: str) -> None:
    (directory / name).write_text(sql, encoding="utf-8")


def tables(url: str) -> set[str]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchall()
    return {r[0] for r in rows}


def run(url: str, directory: Path) -> migrations.MigrateResult:
    with psycopg.connect(url) as conn:
        return migrate(conn, discover(directory))


@pytest.fixture
def two_files(tmp_path: Path) -> Path:
    write(tmp_path, "0001_first.sql", "CREATE TABLE first (id int);")
    second = "CREATE TABLE second (id int);\nINSERT INTO second VALUES (1);"
    write(tmp_path, "0002_second.sql", second)
    return tmp_path


def test_applies_every_file_in_order_from_empty(empty_database_url: str, two_files: Path) -> None:
    result = run(empty_database_url, two_files)
    assert result.applied == ["0001_first.sql", "0002_second.sql"]
    assert result.already_applied == 0
    assert tables(empty_database_url) == {"schema_migrations", "first", "second"}
    with psycopg.connect(empty_database_url) as conn:
        recorded = conn.execute("SELECT filename FROM schema_migrations ORDER BY 1").fetchall()
    assert recorded == [("0001_first.sql",), ("0002_second.sql",)]


def test_order_is_by_filename(empty_database_url: str, tmp_path: Path) -> None:
    # 0002 depends on 0001; applied in the wrong order it would fail.
    write(tmp_path, "0002_child.sql", "CREATE TABLE child (p int REFERENCES parent (id));")
    write(tmp_path, "0001_parent.sql", "CREATE TABLE parent (id int PRIMARY KEY);")
    assert run(empty_database_url, tmp_path).applied == ["0001_parent.sql", "0002_child.sql"]


def test_a_second_run_applies_nothing(empty_database_url: str, two_files: Path) -> None:
    run(empty_database_url, two_files)
    result = run(empty_database_url, two_files)
    assert result.applied == []
    assert result.already_applied == 2
    with psycopg.connect(empty_database_url) as conn:
        assert conn.execute("SELECT count(*) FROM second").fetchone() == (1,)


def test_a_new_file_is_applied_alone(empty_database_url: str, two_files: Path) -> None:
    run(empty_database_url, two_files)
    write(two_files, "0003_third.sql", "CREATE TABLE third (id int);")
    result = run(empty_database_url, two_files)
    assert result.applied == ["0003_third.sql"]
    assert result.already_applied == 2


def test_an_edited_applied_file_is_refused_and_nothing_is_applied(
    empty_database_url: str, two_files: Path
) -> None:
    run(empty_database_url, two_files)
    write(two_files, "0001_first.sql", "CREATE TABLE first (id int, extra int);")
    write(two_files, "0003_third.sql", "CREATE TABLE third (id int);")
    expected = re.escape("0001_first.sql has changed since it was applied")
    with pytest.raises(MigrationError, match=expected):
        run(empty_database_url, two_files)
    assert "third" not in tables(empty_database_url)


def test_a_missing_applied_file_is_refused(empty_database_url: str, two_files: Path) -> None:
    run(empty_database_url, two_files)
    (two_files / "0002_second.sql").unlink()
    expected = re.escape("0002_second.sql was applied but is missing")
    with pytest.raises(MigrationError, match=expected):
        run(empty_database_url, two_files)


def test_a_new_file_numbered_before_an_applied_one_is_refused(
    empty_database_url: str, tmp_path: Path
) -> None:
    write(tmp_path, "0002_second.sql", "CREATE TABLE second (id int);")
    run(empty_database_url, tmp_path)
    write(tmp_path, "0001_first.sql", "CREATE TABLE first (id int);")
    expected = re.escape("0001_first.sql sorts before 0002_second.sql")
    with pytest.raises(MigrationError, match=expected):
        run(empty_database_url, tmp_path)
    assert "first" not in tables(empty_database_url)


def test_a_failing_file_rolls_back_the_whole_run(empty_database_url: str, tmp_path: Path) -> None:
    write(tmp_path, "0001_first.sql", "CREATE TABLE first (id int);")
    write(tmp_path, "0002_broken.sql", "CREATE TABLE broken (id nosuchtype);")
    with pytest.raises(psycopg.errors.UndefinedObject):
        run(empty_database_url, tmp_path)
    assert tables(empty_database_url) == set()


@pytest.mark.parametrize("name", ["1_short.sql", "0001-dash.sql", "0001_Upper.sql"])
def test_badly_named_files_are_refused(tmp_path: Path, name: str) -> None:
    write(tmp_path, name, "SELECT 1;")
    with pytest.raises(MigrationError, match="isn't a valid migration name"):
        discover(tmp_path)


def test_a_missing_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(MigrationError, match="doesn't exist"):
        discover(tmp_path / "nope")


# --- hub migrate ---------------------------------------------------------------


def test_hub_migrate_output(
    empty_database_url: str,
    two_files: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ARCADEHUB_DATABASE_URL", empty_database_url)
    monkeypatch.setattr(migrations, "MIGRATIONS_DIR", two_files)

    assert main(["migrate"]) == 0
    assert capsys.readouterr().out == (
        "Applied 0001_first.sql.\nApplied 0002_second.sql.\nDone: 2 applied, 0 already applied.\n"
    )
    assert main(["migrate"]) == 0
    assert capsys.readouterr().out == "Nothing to apply: 2 migrations already applied.\n"


def test_hub_migrate_reports_an_edited_file(
    empty_database_url: str,
    two_files: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ARCADEHUB_DATABASE_URL", empty_database_url)
    monkeypatch.setattr(migrations, "MIGRATIONS_DIR", two_files)
    main(["migrate"])
    capsys.readouterr()
    write(two_files, "0002_second.sql", "SELECT 2;")
    assert main(["migrate"]) == 1
    assert capsys.readouterr().err == (
        "error: 0002_second.sql has changed since it was applied. Applied migrations can't be "
        "edited; add a new migration instead. Nothing was applied.\n"
    )


def test_hub_migrate_without_a_database_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ARCADEHUB_DATABASE_URL", raising=False)
    assert main(["migrate"]) == 1
    assert capsys.readouterr().err == (
        "error: ARCADEHUB_DATABASE_URL isn't set. Set it to the database's connection string.\n"
    )


def test_hub_migrate_never_prints_the_connection_details(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    url = "postgresql://secretuser:secretpass@127.0.0.1:1/secretdb?connect_timeout=2"
    monkeypatch.setenv("ARCADEHUB_DATABASE_URL", url)
    monkeypatch.setattr(migrations, "MIGRATIONS_DIR", tmp_path)
    assert main(["migrate"]) == 1
    out = capsys.readouterr()
    assert out.err == "error: can't connect to the database.\n"
    assert "secret" not in out.out + out.err
