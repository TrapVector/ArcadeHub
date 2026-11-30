"""Turning a run's outcome into sync-failure issues and comments (spec R10.1 to R10.3).

- A failure opens one issue per source and error type, or comments on the open one.
- A success comments `recovered` on each open issue for its source, once.
- If reporting fails, that's logged and nothing else changes: the run's own status is
  already in sync_log, and the Cloud Monitoring alert still fires (R10.3).

Only IssueFacts reaches GitHub, so no summary, payload or figure can (R10.2).
"""

from collections.abc import Callable

from arcadehub.adapters.github_issues import GitHubIssuesError, IssuesClient
from arcadehub.core.sync_issue import (
    LABEL,
    IssueFacts,
    failed_again_comment,
    issue_body,
    issue_title,
    needs_recovery_comment,
    parse_marker,
    recovered_comment,
)
from arcadehub.sync.runner import Outcome

NO_TOKEN = "sync-failure issue not filed: ARCADEHUB_GITHUB_TOKEN isn't set."


def _facts(outcome: Outcome) -> IssueFacts:
    assert outcome.error_type is not None
    return IssueFacts(
        outcome.source,
        outcome.error_type,
        outcome.date_from,
        outcome.date_to,
        outcome.run_id,
        outcome.finished_at,
    )


def _file_failure(issues: IssuesClient, outcome: Outcome) -> str:
    facts = _facts(outcome)
    for issue in issues.open_issues(LABEL):
        if parse_marker(issue.body) == (facts.source, facts.error_type):
            issues.add_comment(issue.number, failed_again_comment(facts))
            return f"sync-failure issue #{issue.number}: commented (failed again)."
    number = issues.create_issue(issue_title(facts), issue_body(facts), LABEL)
    return f"sync-failure issue #{number}: opened."


def _note_recovery(issues: IssuesClient, outcome: Outcome) -> list[str]:
    assert outcome.run_id is not None
    notes = []
    for issue in issues.open_issues(LABEL):
        found = parse_marker(issue.body)
        if found is None or found[0] != outcome.source:
            continue
        if needs_recovery_comment(issues.comments(issue.number)):
            issues.add_comment(issue.number, recovered_comment(outcome.run_id, outcome.finished_at))
            notes.append(f"sync-failure issue #{issue.number}: commented (recovered).")
    return notes


def report(outcome: Outcome, issues: IssuesClient | None, log: Callable[[str], None]) -> None:
    """File or update issues for this outcome. Never raises for a GitHub problem (R10.3)."""
    if issues is None:
        if not outcome.ok:
            log(NO_TOKEN)
        return
    try:
        if outcome.ok:
            for note in _note_recovery(issues, outcome):
                log(note)
        else:
            log(_file_failure(issues, outcome))
    except GitHubIssuesError as e:
        log(f"sync-failure issue not filed: {e}.")
