"""Meta's Graph API, shared by the Meta sources: an interface, the real client and a fake.

- The token goes in an `Authorization: Bearer` header, never in a URL.
- Every response is scrubbed before it's returned: `paging` (whose links carry the token)
  and any `access_token` are dropped, so nothing that's stored can hold a token.
- Up to 5 attempts, backing off on timeouts, 5xx and Meta's rate-limit and transient errors
  (spec §7). Still limited after that, the run fails rather than store partial days.
- Failures raise SyncError with a type and a summary naming the request's label and Meta's
  error code, never Meta's message or any response data, which can quote IDs (R1.6, R9.2).

Only reads: every call is a GET (spec R7.8).
"""

import time
from collections.abc import Callable, Mapping
from typing import Any, Protocol

import httpx

from arcadehub.core.metric_mapping import GRAPH_API_VERSION
from arcadehub.sync.source import SyncError

BASE_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"
ATTEMPTS = 5
# Meta's throttling codes (Graph API rate limiting docs) and its generic transient ones.
_RATE_LIMIT_CODES = frozenset({4, 17, 32, 613, 80001, 80002, 80005})
_TRANSIENT_CODES = frozenset({1, 2})
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_TOKEN_HELP = "Make a new system user token and store it as meta-token (docs/deploy.md step 17)."
_SCRUBBED_KEYS = frozenset({"paging", "access_token"})


class GraphClient(Protocol):
    def get(
        self,
        label: str,
        path: str,
        params: Mapping[str, str],
        token: str | None = None,
        *,
        keep_tokens: bool = False,
    ) -> dict[str, Any]:
        """GET `path` with `params`; `token` overrides the system user's (a Page token).

        `label` names the request in error summaries, such as "Page insights". The body is
        scrubbed unless `keep_tokens`, which only finding the accounts uses, to read the
        Page's token; such a body is never stored.
        """
        ...


def scrub(body: Any) -> Any:
    """`body` without `paging` or `access_token` keys, at any depth."""
    if isinstance(body, dict):
        return {k: scrub(v) for k, v in body.items() if k not in _SCRUBBED_KEYS}
    if isinstance(body, list):
        return [scrub(v) for v in body]
    return body


def _meta_error(body: Any) -> tuple[int | None, bool]:
    """Meta's error code and is_transient flag, if the body is a Graph error."""
    if not isinstance(body, dict) or not isinstance(body.get("error"), dict):
        return None, False
    error = body["error"]
    code = error.get("code")
    return (code if isinstance(code, int) else None), bool(error.get("is_transient"))


def error_for(label: str, code: int | None, status: int) -> SyncError:
    """The SyncError for a request Meta refused. Names the code, never Meta's message."""
    where = f"{label}: Meta returned HTTP {status}" + (f", error code {code}" if code else "")
    if code == 190:
        return SyncError("meta_token", f"{where}. The token is invalid or revoked. {_TOKEN_HELP}")
    if code == 10 or (code is not None and 200 <= code <= 299):
        return SyncError(
            "meta_permission",
            f"{where}. A permission is missing: check the system user's assets and the token's "
            "permissions (docs/before-you-start.md, before task 8).",
        )
    if code == 100:
        return SyncError(
            "meta_rejected",
            f"{where}. Meta rejected the request: a metric may have been renamed or removed "
            "(spec §7). Check Meta's changelog and update core/metric_mapping.py.",
        )
    if code in _RATE_LIMIT_CODES or status == 429:
        return SyncError("meta_rate_limited", f"{where}. Still rate limited after retries.")
    return SyncError("meta_error", f"{where}.")


class HttpGraphClient:
    def __init__(
        self,
        http: httpx.Client,
        token: str,
        sleep: Callable[[float], None] = time.sleep,
        backoff_seconds: float = 5.0,
    ) -> None:
        self._http = http
        self._token = token
        self._sleep = sleep
        self._backoff = backoff_seconds

    def get(
        self,
        label: str,
        path: str,
        params: Mapping[str, str],
        token: str | None = None,
        *,
        keep_tokens: bool = False,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token or self._token}"}
        failure = SyncError("meta_unreachable", f"{label}: no attempt was made.")
        for attempt in range(ATTEMPTS):
            if attempt:
                self._sleep(self._backoff * 2 ** (attempt - 1))
            try:
                response = self._http.get(
                    f"{BASE_URL}/{path}", params=dict(params), headers=headers, timeout=60.0
                )
            except httpx.TimeoutException:
                failure = SyncError("meta_unreachable", f"{label}: Meta timed out.")
                continue
            except httpx.TransportError:
                failure = SyncError("meta_unreachable", f"{label}: couldn't connect to Meta.")
                continue
            try:
                body = response.json()
            except ValueError:
                body = None
            if response.status_code == 200 and isinstance(body, dict) and "error" not in body:
                result: dict[str, Any] = body if keep_tokens else scrub(body)
                return result
            code, transient = _meta_error(body)
            failure = error_for(label, code, response.status_code)
            retry = (
                response.status_code in _RETRY_STATUSES
                or code in _RATE_LIMIT_CODES
                or code in _TRANSIENT_CODES
                or transient
            )
            if not retry:
                break
        raise failure


class MissingTokenClient:
    """Stands in when ARCADEHUB_META_TOKEN isn't set, so the run fails and is logged (R1.6)."""

    def get(
        self,
        label: str,
        path: str,
        params: Mapping[str, str],
        token: str | None = None,
        *,
        keep_tokens: bool = False,
    ) -> dict[str, Any]:
        raise SyncError(
            "meta_token",
            "ARCADEHUB_META_TOKEN isn't set: the job needs the meta-token secret "
            "(docs/deploy.md step 17).",
        )


class FakeGraphClient:
    """Answers from a table of (label, path) -> body, or raises a given SyncError. For tests.

    Records each call's label, path, params and token, so tests can check what was asked.
    """

    def __init__(
        self,
        answers: Callable[[str, str, Mapping[str, str]], dict[str, Any]],
        failure: SyncError | None = None,
    ) -> None:
        self._answers = answers
        self.failure = failure
        self.calls: list[tuple[str, str, dict[str, str], str | None]] = []

    def get(
        self,
        label: str,
        path: str,
        params: Mapping[str, str],
        token: str | None = None,
        *,
        keep_tokens: bool = False,
    ) -> dict[str, Any]:
        self.calls.append((label, path, dict(params), token))
        if self.failure is not None:
            raise self.failure
        body = self._answers(label, path, params)
        result: dict[str, Any] = body if keep_tokens else scrub(body)
        return result
