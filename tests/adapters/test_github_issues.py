"""The GitHub issues client against a fake transport: calls, paging and safe errors."""

import json
from typing import Any

import httpx
import pytest

from arcadehub.adapters.github_issues import GitHubIssues, GitHubIssuesError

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
