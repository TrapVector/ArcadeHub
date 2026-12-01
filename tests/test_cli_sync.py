"""`hub sync`, `hub backfill`, `hub rebuild`: output wording (agreed 2026-11-30), exit
codes, the scheduled task index, and failure reporting from the command line."""

import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from arcadehub.adapters.github_issues import FakeIssues
from arcadehub.cli import sync as cmd
from arcadehub.cli.main import build_parser, main
from arcadehub.clock import FixedClock
from arcadehub.sources.bank_holidays.client import FakeBankHolidaysClient
from arcadehub.sources.bank_holidays.source import BankHolidaysSource
from arcadehub.sync.registry import SCHEDULED

FIXTURE = Path(__file__).parent / "fixtures" / "bank_holidays" / "govuk_bank_holidays.json"
NOW = datetime(2026, 11, 30, 5, 0, tzinfo=UTC)


@pytest.fixture
def owner(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_database_url, autocommit=True) as c:
        c.execute("TRUNCATE dim_calendar, raw_payload, sync_log CASCADE")
        yield c


def _deps(ingest_url: str, client: FakeBankHolidaysClient, issues: FakeIssues | None) -> cmd.Deps:
    return cmd.Deps(
        clock=FixedClock(NOW),
        connect=lambda: psycopg.connect(ingest_url),
        make_source=lambda name: BankHolidaysSource(client),
        issues=issues,
        out=io.StringIO(),
    )


def _out(deps: cmd.Deps) -> str:
    assert isinstance(deps.out, io.StringIO)
    return deps.out.getvalue()


def _first_run(owner: psycopg.Connection) -> int:
    row = owner.execute("SELECT min(sync_run_id) FROM sync_log").fetchone()
    assert row is not None
    return int(row[0])


def test_sync_success_line(ingest_url: str, owner: psycopg.Connection) -> None:
    deps = _deps(ingest_url, FakeBankHolidaysClient(FIXTURE.read_bytes()), FakeIssues())
    args = build_parser().parse_args(["sync", "bank_holidays"])
    assert cmd.run_sync(args, deps) == 0
    run = _first_run(owner)
    assert _out(deps) == (
        f"bank_holidays: success. Run {run}, 2026-01-01 to 2026-12-31, 365 rows written "
        "(365 new, 0 updated, 0 removed).\n"
    )


def test_sync_failure_line_files_an_issue_and_exits_1(
    ingest_url: str, owner: psycopg.Connection
) -> None:
    issues = FakeIssues()
    deps = _deps(ingest_url, FakeBankHolidaysClient(failure="HTTP 503"), issues)
    args = build_parser().parse_args(["sync", "bank_holidays"])
    assert cmd.run_sync(args, deps) == 1
    run = _first_run(owner)
    assert _out(deps) == (
        f"bank_holidays: failed (fetch_failed). Run {run}. "
        "Couldn't fetch GOV.UK's bank holidays list (HTTP 503).\n"
        "sync-failure issue #1: opened.\n"
    )
    assert issues.issues[0].title == "Sync failure: bank_holidays, fetch_failed"


def test_force_failure_flag(ingest_url: str, owner: psycopg.Connection) -> None:
    client = FakeBankHolidaysClient(FIXTURE.read_bytes())
    issues = FakeIssues()
    deps = _deps(ingest_url, client, issues)
    args = build_parser().parse_args(["sync", "bank_holidays", "--force-failure"])
    assert cmd.run_sync(args, deps) == 1
    assert client.fetches == 0
    assert issues.issues[0].title == "Sync failure: bank_holidays, forced_failure"
    assert "Forced failure for testing (`--force-failure`)." in _out(deps)


def test_scheduled_picks_the_source_by_task_index(
    ingest_url: str, owner: psycopg.Connection
) -> None:
    deps = _deps(ingest_url, FakeBankHolidaysClient(FIXTURE.read_bytes()), None)
    args = build_parser().parse_args(["sync", "--scheduled"])
    assert cmd.run_sync(args, deps, {"CLOUD_RUN_TASK_INDEX": "0"}) == 0
    assert _out(deps).startswith(f"{SCHEDULED[0]}: success.")


@pytest.mark.parametrize("index", [str(len(SCHEDULED)), "-1", "x"])
def test_scheduled_refuses_a_task_index_with_no_source(ingest_url: str, index: str) -> None:
    deps = _deps(ingest_url, FakeBankHolidaysClient(), None)
    args = build_parser().parse_args(["sync", "--scheduled"])
    assert cmd.run_sync(args, deps, {"CLOUD_RUN_TASK_INDEX": index}) == 1
    last = len(SCHEDULED) - 1
    assert _out(deps) == f"error: CLOUD_RUN_TASK_INDEX is {index!r}; expected 0 to {last}.\n"


def test_sync_needs_a_source_or_scheduled(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["sync"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["sync", "bank_holidays", "--scheduled"])


def test_r1_4_backfill_runs_each_chunk_as_its_own_run(
    ingest_url: str, owner: psycopg.Connection
) -> None:
    deps = _deps(ingest_url, FakeBankHolidaysClient(FIXTURE.read_bytes()), None)
    args = build_parser().parse_args(["backfill", "bank_holidays", "2026-01-01", "2026-03-31",
                                      "--chunk-days", "45"])  # fmt: skip
    assert cmd.run_backfill(args, deps) == 0
    run = _first_run(owner)
    assert _out(deps) == (
        f"bank_holidays: chunk 2026-01-01 to 2026-02-14: success, run {run}, 45 rows.\n"
        f"bank_holidays: chunk 2026-02-15 to 2026-03-31: success, run {run + 1}, 45 rows.\n"
        "Done: 2 chunks, 2 succeeded, 0 failed.\n"
    )


def test_r1_4_a_failed_chunk_leaves_the_others_committed(
    ingest_url: str, owner: psycopg.Connection
) -> None:
    class FailSecond(FakeBankHolidaysClient):
        def fetch(self) -> bytes:
            if self.fetches == 1:
                self.fetches += 1
                return b"not json"
            return super().fetch()

    deps = _deps(ingest_url, FailSecond(FIXTURE.read_bytes()), None)
    args = build_parser().parse_args(["backfill", "bank_holidays", "2026-01-01", "2026-03-31",
                                      "--chunk-days", "31"])  # fmt: skip
    assert cmd.run_backfill(args, deps) == 1
    lines = _out(deps).splitlines()
    assert "chunk 2026-02-01 to 2026-03-03: failed (bad_format)" in lines[1]
    assert lines[-1] == "Done: 3 chunks, 2 succeeded, 1 failed."
    row = owner.execute(
        "SELECT count(*) FROM dim_calendar WHERE date BETWEEN '2026-02-01' AND '2026-03-03'"
    ).fetchone()
    assert row == (0,)
    total = owner.execute("SELECT count(*) FROM dim_calendar").fetchone()
    assert total == (31 + 28,)


def test_backfill_by_the_sources_own_chunks(ingest_url: str, owner: psycopg.Connection) -> None:
    deps = _deps(ingest_url, FakeBankHolidaysClient(FIXTURE.read_bytes()), None)
    args = build_parser().parse_args(["backfill", "bank_holidays", "2026-06-01", "2026-12-31"])
    assert cmd.run_backfill(args, deps) == 0
    assert _out(deps).splitlines()[-1] == "Done: 1 chunks, 1 succeeded, 0 failed."


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["backfill", "bank_holidays", "2026-02-01", "2026-01-01"], "error: from is after to.\n"),
        (["backfill", "bank_holidays", "2026-01-01", "2026-02-01", "--chunk-days", "0"],
         "error: --chunk-days must be at least 1.\n"),
    ],
)  # fmt: skip
def test_backfill_refuses_bad_arguments(ingest_url: str, argv: list[str], message: str) -> None:
    deps = _deps(ingest_url, FakeBankHolidaysClient(), None)
    assert cmd.run_backfill(build_parser().parse_args(argv), deps) == 1
    assert _out(deps) == message


def test_rebuild_line(ingest_url: str, owner: psycopg.Connection) -> None:
    deps = _deps(ingest_url, FakeBankHolidaysClient(FIXTURE.read_bytes()), None)
    cmd.run_sync(build_parser().parse_args(["sync", "bank_holidays"]), deps)
    payload = owner.execute("SELECT raw_payload_id FROM raw_payload").fetchone()
    assert payload is not None
    deps = _deps(ingest_url, FakeBankHolidaysClient(failure="offline"), None)
    args = build_parser().parse_args(["rebuild", "bank_holidays", "2026-01-01", "2026-12-31"])
    assert cmd.run_rebuild(args, deps) == 0
    run = _first_run(owner) + 1
    assert _out(deps) == (
        f"bank_holidays: rebuilt 365 rows from stored payload {payload[0]} "
        f"(received 2026-11-30 05:00 UTC). Run {run}.\n"
    )


def test_a_bad_date_is_refused_by_the_parser(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["rebuild", "bank_holidays", "30/11/2026", "2026-12-01"])
    assert "'30/11/2026' isn't a date like 2026-11-30" in capsys.readouterr().err


def test_without_database_urls_the_command_says_which_variable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ARCADEHUB_DB_URLS", raising=False)
    assert main(["sync", "bank_holidays"]) == 1
    assert capsys.readouterr().err == "error: ARCADEHUB_DB_URLS isn't set.\n"


def test_an_unreachable_database_is_reported_without_the_connection_string(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    url = "postgresql://synthetic_user:synthetic_pw@127.0.0.1:1/nowhere?connect_timeout=1"
    monkeypatch.setenv("ARCADEHUB_DB_URLS", json.dumps({"ingest": url}))
    monkeypatch.delenv("ARCADEHUB_GITHUB_TOKEN", raising=False)
    assert main(["sync", "bank_holidays"]) == 1
    err = capsys.readouterr().err
    assert err == "error: can't connect to the database.\n"
