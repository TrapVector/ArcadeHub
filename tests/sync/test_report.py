"""Failure reporting through GitHub issues: spec R10.1, R10.2, R10.3.

Runs go through the real runner and database (ingest login); GitHub is the fake.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from arcadehub.adapters.github_issues import FakeIssues
from arcadehub.clock import FixedClock
from arcadehub.core.calendar import calendar_rows
from arcadehub.db.calendar import write_calendar
from arcadehub.db.sync_log import RunCounts
from arcadehub.sync.report import NO_TOKEN, report
from arcadehub.sync.runner import Outcome, run_source
from arcadehub.sync.source import RunResult, SyncContext, SyncError

T0 = datetime(2026, 11, 30, 5, 0, tzinfo=UTC)
# Synthetic stand-ins for what a payload could carry: figures, names, IDs, a token.
PAYLOAD_BITS = ("£1,234.56", "Jane Example", "act_998877", "EAAG-synthetic-token", "07700 900123")


@dataclass
class Source:
    name: str = "bank_holidays"
    error: Exception | None = None

    def chunks(self, date_from: date, date_to: date) -> list[tuple[date, date]]:
        return [(date_from, date_to)]

    def incremental(self, ctx: SyncContext) -> RunResult:
        ctx.store_raw("synthetic", {"secret": " ".join(PAYLOAD_BITS)})
        if self.error is not None:
            raise self.error
        d = date(2026, 1, 1)
        return RunResult(d, d, write_calendar(ctx.conn, calendar_rows(ctx.unit_id, d, d, {})))

    def backfill(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        raise NotImplementedError

    def rebuild(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        raise NotImplementedError


@pytest.fixture
def conn(ingest_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(ingest_url) as c:
        yield c


def _run(conn: psycopg.Connection, error: Exception | None, minutes: int = 0) -> Outcome:
    clock = FixedClock(T0 + timedelta(minutes=minutes))
    return run_source(conn, clock, Source(error=error), "incremental")


def _all_text(issues: FakeIssues) -> str:
    return "\n".join("\n".join([i.title, i.body, *i.comments]) for i in issues.issues)


@pytest.mark.parametrize(
    "error",
    [
        SyncError("fetch_failed", "Got " + " ".join(PAYLOAD_BITS)),
        ValueError(" ".join(PAYLOAD_BITS)),
        psycopg.errors.CheckViolation(" ".join(PAYLOAD_BITS)),
    ],
)
def test_r10_2_a_failure_carrying_payload_data_files_a_clean_issue(
    conn: psycopg.Connection, error: Exception
) -> None:
    issues = FakeIssues()
    logs: list[str] = []
    outcome = _run(conn, error)
    report(outcome, issues, logs.append)
    report(_run(conn, error, minutes=1), issues, logs.append)
    text = _all_text(issues) + "\n".join(logs)
    for bit in PAYLOAD_BITS:
        assert bit not in text
    assert len(issues.issues) == 1
    assert issues.issues[0].label == "sync-failure"


def test_r10_1_one_issue_per_source_and_error_type_then_comments(
    conn: psycopg.Connection,
) -> None:
    issues = FakeIssues()
    logs: list[str] = []
    first = _run(conn, SyncError("fetch_failed", "x"))
    report(first, issues, logs.append)
    report(_run(conn, SyncError("fetch_failed", "x"), 1), issues, logs.append)
    report(_run(conn, SyncError("bad_format", "x"), 2), issues, logs.append)
    assert [i.title for i in issues.issues] == [
        "Sync failure: bank_holidays, fetch_failed",
        "Sync failure: bank_holidays, bad_format",
    ]
    assert f"- Run: {first.run_id}\n" in issues.issues[0].body
    assert len(issues.issues[0].comments) == 1
    assert issues.issues[0].comments[0].startswith("🤖 ArcadeHub sync job: failed again.")
    assert logs == [
        "sync-failure issue #1: opened.",
        "sync-failure issue #1: commented (failed again).",
        "sync-failure issue #2: opened.",
    ]


def test_r10_1_a_closed_issue_is_not_reused(conn: psycopg.Connection) -> None:
    issues = FakeIssues()
    report(_run(conn, SyncError("fetch_failed", "x")), issues, lambda _: None)
    issues.issues[0].open = False
    report(_run(conn, SyncError("fetch_failed", "x"), 1), issues, lambda _: None)
    assert len(issues.issues) == 2


def test_r10_1_the_next_success_comments_recovered_once(conn: psycopg.Connection) -> None:
    issues = FakeIssues()
    logs: list[str] = []
    report(_run(conn, SyncError("fetch_failed", "x")), issues, logs.append)
    report(_run(conn, SyncError("bad_format", "x"), 1), issues, logs.append)
    ok = _run(conn, None, 2)
    report(ok, issues, logs.append)
    report(_run(conn, None, 3), issues, logs.append)
    for issue in issues.issues:
        assert issue.comments == [
            f"🤖 ArcadeHub sync job: recovered. Run {ok.run_id} succeeded at "
            "2026-11-30 05:02 UTC. Close this issue when you're happy.\n\n"
            "<!-- arcadehub-sync-recovered -->\n"
        ]
    assert logs[-2:] == [
        "sync-failure issue #1: commented (recovered).",
        "sync-failure issue #2: commented (recovered).",
    ]


def test_a_success_ignores_other_sources_issues(conn: psycopg.Connection) -> None:
    issues = FakeIssues()
    issues.create_issue(
        "Sync failure: instagram, auth_expired",
        "<!-- arcadehub-sync-failure source=instagram error_type=auth_expired -->",
        "sync-failure",
    )
    issues.create_issue("Someone else's issue", "no marker", "sync-failure")
    report(_run(conn, None), issues, lambda _: None)
    assert [i.comments for i in issues.issues] == [[], []]


def test_r10_3_if_filing_fails_the_run_stays_failed_in_sync_log(
    conn: psycopg.Connection, migrated_database_url: str
) -> None:
    logs: list[str] = []
    outcome = _run(conn, SyncError("fetch_failed", "x"))
    report(outcome, FakeIssues(fail=True), logs.append)
    assert logs == ["sync-failure issue not filed: fake: HTTP 503."]
    with psycopg.connect(migrated_database_url) as owner:
        row = owner.execute(
            "SELECT status, error_type FROM sync_log WHERE sync_run_id = %s", (outcome.run_id,)
        ).fetchone()
    assert row == ("failed", "fetch_failed")


def test_r10_3_without_a_token_a_failure_says_no_issue_was_filed(
    conn: psycopg.Connection,
) -> None:
    logs: list[str] = []
    report(_run(conn, SyncError("fetch_failed", "x")), None, logs.append)
    report(_run(conn, None, 1), None, logs.append)
    assert logs == [NO_TOKEN]


def test_a_run_that_couldnt_be_logged_still_files_an_issue() -> None:
    issues = FakeIssues()
    outcome = Outcome(
        "bank_holidays", "incremental", None, False, None, None,
        RunCounts(), T0,
        "database_error", "x",
    )  # fmt: skip
    report(outcome, issues, lambda _: None)
    assert "- Run: not recorded\n" in issues.issues[0].body
