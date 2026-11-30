"""The GitHub issues client against a fake transport: calls, paging and safe errors."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from arcadehub.adapters.github_issues import GitHubIssues, GitHubIssuesError
from arcadehub.db.sync_log import RunCounts
from arcadehub.sync.report import report
from arcadehub.sync.runner import Outcome

TOKEN = "synthetic-token-not-real"


def _client(handler: Any) -> GitHubIssues:
    return GitHubIssues(httpx.Client(transport=httpx.MockTransport(handler)), TOKEN, "o/r")


def test_open_issues_pages_and_skips_pull_requests() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        page = int(request.url.params["page"])
        if page == 1:
            items = [{"number": n, "body": f"b{n}"} for n in range(1, 101)]
            items[0]["pull_request"] = {}
            return httpx.Response(200, json=items)
        return httpx.Response(200, json=[{"number": 101, "body": None}])

    issues = _client(handler).open_issues("sync-failure")
    assert [i.number for i in issues] == list(range(2, 102))
    assert issues[-1].body == ""
    first = seen[0]
    assert first.url.path == "/repos/o/r/issues"
    assert dict(first.url.params) == {
        "state": "open", "labels": "sync-failure", "per_page": "100", "page": "1",
    }  # fmt: skip
    assert first.headers["Authorization"] == f"Bearer {TOKEN}"
    assert first.headers["X-GitHub-Api-Version"] == "2022-11-28"


def test_create_issue_and_comments() -> None:
    seen: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "POST" and request.url.path.endswith("/issues"):
            return httpx.Response(201, json={"number": 7})
        if request.method == "GET":
            return httpx.Response(200, json=[{"body": "one"}, {"body": "two"}])
        return httpx.Response(201, json={})

    client = _client(handler)
    assert client.create_issue("T", "B", "sync-failure") == 7
    assert client.comments(7) == ["one", "two"]
    client.add_comment(7, "C")
    assert seen == [
        ("POST", "/repos/o/r/issues", {"title": "T", "body": "B", "labels": ["sync-failure"]}),
        ("GET", "/repos/o/r/issues/7/comments", None),
        ("POST", "/repos/o/r/issues/7/comments", {"body": "C"}),
    ]


@pytest.mark.parametrize(
    ("respond", "message"),
    [
        (lambda r: httpx.Response(401, text=f"bad token {TOKEN} secret body"),
         "list issues: HTTP 401"),
        (lambda r: (_ for _ in ()).throw(httpx.ConnectError("boom " + TOKEN)),
         "list issues: ConnectError"),
    ],
)  # fmt: skip
def test_errors_name_the_call_and_status_only(respond: Any, message: str) -> None:
    with pytest.raises(GitHubIssuesError) as info:
        _client(respond).open_issues("sync-failure")
    assert str(info.value) == message
    assert TOKEN not in str(info.value)


@pytest.mark.parametrize(
    ("call", "body", "message"),
    [
        ("open_issues", b"<html>not json</html>", "list issues: unexpected response"),
        ("open_issues", b'{"message": "a dict, not a list"}', "list issues: unexpected response"),
        ("create_issue", b'{"id": 5}', "create issue: unexpected response"),
        ("comments", b"[1, 2]", "list comments: unexpected response"),
    ],
)
def test_r10_3_an_unexpected_2xx_body_is_a_github_error(
    call: str, body: bytes, message: str
) -> None:
    client = _client(lambda r: httpx.Response(200, content=body))
    calls: dict[str, Callable[[], object]] = {
        "open_issues": lambda: client.open_issues("sync-failure"),
        "create_issue": lambda: client.create_issue("T", "B", "sync-failure"),
        "comments": lambda: client.comments(1),
    }
    with pytest.raises(GitHubIssuesError) as info:
        calls[call]()
    assert str(info.value) == message


def test_r10_3_report_logs_an_unexpected_body_and_does_not_raise() -> None:
    client = _client(lambda r: httpx.Response(200, content=b"not json"))
    outcome = Outcome(
        "bank_holidays", "incremental", 9, True, None, None, RunCounts(),
        datetime(2026, 11, 30, 5, tzinfo=UTC),
    )  # fmt: skip
    logs: list[str] = []
    report(outcome, client, logs.append)
    assert logs == ["sync-failure issue not filed: list issues: unexpected response."]
