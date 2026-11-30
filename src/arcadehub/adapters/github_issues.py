"""GitHub issues for sync-failure reporting (spec R10.1): an interface, the REST client
and a fake.

The real client uses a fine-grained token with Issues read and write on this repository
only (`github-issues-token`). Errors name the call and the HTTP status, never a response
body or the token.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

REPO = "TrapVector/ArcadeHub"
API = "https://api.github.com"


@dataclass(frozen=True)
class Issue:
    number: int
    body: str


class GitHubIssuesError(Exception):
    """A GitHub API call failed. The message names the call and status only."""


class IssuesClient(Protocol):
    def open_issues(self, label: str) -> list[Issue]: ...

    def create_issue(self, title: str, body: str, label: str) -> int: ...

    def comments(self, number: int) -> list[str]: ...

    def add_comment(self, number: int, body: str) -> None: ...


class GitHubIssues:
    """GitHub's REST API (api.github.com), version 2022-11-28."""

    def __init__(self, http: httpx.Client, token: str, repo: str = REPO) -> None:
        self._http = http
        self._repo = repo
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "arcadehub-sync",
        }

    def _call(self, method: str, path: str, what: str, **kwargs: Any) -> Any:
        url = f"{API}/repos/{self._repo}{path}"
        try:
            response = self._http.request(
                method, url, headers=self._headers, timeout=30.0, **kwargs
            )
        except httpx.HTTPError as e:
            raise GitHubIssuesError(f"{what}: {type(e).__name__}") from None
        if response.status_code >= 400:
            raise GitHubIssuesError(f"{what}: HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError:
            raise GitHubIssuesError(f"{what}: unexpected response") from None

    def _pages(self, path: str, what: str, params: dict[str, str]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = self._call(
                "GET", path, what, params={**params, "per_page": "100", "page": str(page)}
            )
            if not isinstance(batch, list) or not all(isinstance(i, dict) for i in batch):
                raise GitHubIssuesError(f"{what}: unexpected response")
            items.extend(batch)
            if len(batch) < 100:
                return items
            page += 1

    def open_issues(self, label: str) -> list[Issue]:
        found = self._pages("/issues", "list issues", {"state": "open", "labels": label})
        # The issues endpoint lists pull requests too; they carry a pull_request key.
        return [
            Issue(i["number"], str(i.get("body") or ""))
            for i in found
            if "pull_request" not in i and isinstance(i.get("number"), int)
        ]

    def create_issue(self, title: str, body: str, label: str) -> int:
        issue = {"title": title, "body": body, "labels": [label]}
        made = self._call("POST", "/issues", "create issue", json=issue)
        if not isinstance(made, dict) or not isinstance(made.get("number"), int):
            raise GitHubIssuesError("create issue: unexpected response")
        return int(made["number"])

    def comments(self, number: int) -> list[str]:
        found = self._pages(f"/issues/{number}/comments", "list comments", {})
        return [str(c.get("body") or "") for c in found]

    def add_comment(self, number: int, body: str) -> None:
        self._call("POST", f"/issues/{number}/comments", "add comment", json={"body": body})


@dataclass
class FakeIssue:
    number: int
    title: str
    body: str
    label: str
    open: bool = True
    comments: list[str] = field(default_factory=list)


class FakeIssues:
    """In-memory issues. For tests. `fail` makes every call raise."""

    def __init__(self, fail: bool = False) -> None:
        self.issues: list[FakeIssue] = []
        self.fail = fail

    def _check(self) -> None:
        if self.fail:
            raise GitHubIssuesError("fake: HTTP 503")

    def open_issues(self, label: str) -> list[Issue]:
        self._check()
        return [Issue(i.number, i.body) for i in self.issues if i.open and i.label == label]

    def create_issue(self, title: str, body: str, label: str) -> int:
        self._check()
        self.issues.append(FakeIssue(len(self.issues) + 1, title, body, label))
        return len(self.issues)

    def comments(self, number: int) -> list[str]:
        self._check()
        return list(self.issues[number - 1].comments)

    def add_comment(self, number: int, body: str) -> None:
        self._check()
        self.issues[number - 1].comments.append(body)
