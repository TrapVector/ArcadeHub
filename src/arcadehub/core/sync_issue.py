"""The text of sync-failure issues and their comments (spec R10.1, R10.2).

Pure. The wording is what Jeff agreed (docs/decisions.md, 2026-11-30, task 7).

R10.2 is enforced by the types: `IssueFacts` holds only the source, error type,
business-date range, run ID and time, and the two names must be short codes. There is
no field an error summary, payload or figure could travel in.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

LABEL = "sync-failure"
PREFIX = "🤖 ArcadeHub sync job:"
FAILED_AGAIN_MARKER = "<!-- arcadehub-sync-failed-again -->"
RECOVERED_MARKER = "<!-- arcadehub-sync-recovered -->"

_CODE = re.compile(r"[a-z][a-z0-9_]{0,39}")
_MARKER = re.compile(
    r"<!-- arcadehub-sync-failure source=([a-z][a-z0-9_]{0,39}) "
    r"error_type=([a-z][a-z0-9_]{0,39}) -->"
)


@dataclass(frozen=True)
class IssueFacts:
    """Everything an issue or comment may say about a failed run (R10.2)."""

    source: str
    error_type: str
    date_from: date | None
    date_to: date | None
    run_id: int | None  # None when the run couldn't be recorded in sync_log
    at: datetime

    def __post_init__(self) -> None:
        for name in ("source", "error_type"):
            if not _CODE.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be a short lowercase code")
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError("date_from and date_to are both set or both unset")
        if self.at.tzinfo is None:
            raise ValueError("at must be timezone-aware")


def marker(source: str, error_type: str) -> str:
    """The hidden line that lets the job find its own open issue for a source and error."""
    return f"<!-- arcadehub-sync-failure source={source} error_type={error_type} -->"


def parse_marker(body: str | None) -> tuple[str, str] | None:
    """The (source, error_type) an issue body was opened for, or None if it has no marker."""
    found = _MARKER.search(body or "")
    return (found.group(1), found.group(2)) if found else None


def _time(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _dates(facts: IssueFacts) -> str:
    if facts.date_from is None or facts.date_to is None:
        return "none recorded"
    return f"{facts.date_from.isoformat()} to {facts.date_to.isoformat()}"


def _run(run_id: int | None) -> str:
    return "not recorded" if run_id is None else str(run_id)


def issue_title(facts: IssueFacts) -> str:
    return f"Sync failure: {facts.source}, {facts.error_type}"


def issue_body(facts: IssueFacts) -> str:
    return (
        f"{PREFIX} a scheduled sync run failed.\n"
        "\n"
        f"- Source: {facts.source}\n"
        f"- Error type: {facts.error_type}\n"
        f"- Business dates: {_dates(facts)}\n"
        f"- Run: {_run(facts.run_id)}\n"
        f"- Time: {_time(facts.at)}\n"
        "\n"
        "The error summary is in sync_log (ask Claude to check `catalogue` or "
        "`v_sync_runs`).\n"
        "This issue holds no data (spec R10.2). The job comments here if it fails again,\n"
        "and when the source recovers. Close it once you're happy.\n"
        "\n"
        f"{marker(facts.source, facts.error_type)}\n"
    )


def failed_again_comment(facts: IssueFacts) -> str:
    return (
        f"{PREFIX} failed again. Run {_run(facts.run_id)}, {_time(facts.at)}, "
        f"business dates {_dates(facts)}.\n\n{FAILED_AGAIN_MARKER}\n"
    )


def recovered_comment(run_id: int, at: datetime) -> str:
    return (
        f"{PREFIX} recovered. Run {run_id} succeeded at {_time(at)}. "
        f"Close this issue when you're happy.\n\n{RECOVERED_MARKER}\n"
    )


def needs_recovery_comment(comment_bodies: list[str]) -> bool:
    """True unless the job's latest comment on the issue already says it recovered.

    So a source that stays healthy comments once, and a failure after a recovery
    (a `failed again` comment) makes the next success comment again.
    """
    for body in reversed(comment_bodies):
        if RECOVERED_MARKER in body:
            return False
        if FAILED_AGAIN_MARKER in body:
            return True
    return True
