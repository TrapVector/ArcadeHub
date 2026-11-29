"""Contract rule 1 and spec R7.1 at the middleware: 401 before the app runs."""

import asyncio
import hmac
from collections.abc import MutableMapping
from typing import Any

import httpx
import pytest
from starlette.types import Receive, Scope, Send

from arcadehub.server.auth import (
    UNAUTHORIZED_BODY,
    BearerAuthMiddleware,
    bearer_token,
    token_matches,
)

TOKEN = "synthetic-token-123"


class _App:
    """Stands in for FastMCP's app and records whether it ran."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.calls += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"tool ran"})


def _post(headers: list[tuple[str, str]]) -> tuple[httpx.Response, int]:
    inner = _App()
    app = BearerAuthMiddleware(inner, token=TOKEN)

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post("/mcp", headers=httpx.Headers(headers), content=b"{}")

    return asyncio.run(go()), inner.calls


def test_rule1_right_token_reaches_the_app() -> None:
    response, calls = _post([("Authorization", f"Bearer {TOKEN}")])
    assert (response.status_code, response.text, calls) == (200, "tool ran", 1)


def test_rule1_scheme_is_case_insensitive() -> None:
    response, calls = _post([("Authorization", f"bearer {TOKEN}")])
    assert (response.status_code, calls) == (200, 1)


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [("Authorization", "")],
        [("Authorization", "Bearer")],
        [("Authorization", "Bearer ")],
        [("Authorization", "Bearer wrong-token")],
        [("Authorization", f"Bearer {TOKEN}x")],
        [("Authorization", f"Bearer {TOKEN[:-1]}")],
        [("Authorization", f"Basic {TOKEN}")],
        [("Authorization", TOKEN)],
        [("Authorization", f"Bearer {TOKEN}"), ("Authorization", "Bearer other")],
        [("X-Api-Key", TOKEN)],
    ],
    ids=[
        "none",
        "empty",
        "scheme-only",
        "blank-token",
        "wrong",
        "longer",
        "shorter",
        "basic",
        "no-scheme",
        "two-headers",
        "other-header",
    ],
)
def test_rule1_missing_or_wrong_token_gets_401_and_the_app_never_runs(
    headers: list[tuple[str, str]],
) -> None:
    response, calls = _post(headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.content == UNAUTHORIZED_BODY
    assert calls == 0


def test_rule1_lifespan_passes_through() -> None:
    inner_scopes: list[str] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        inner_scopes.append(scope["type"])

    async def go() -> None:
        scope: MutableMapping[str, Any] = {"type": "lifespan"}

        async def receive() -> MutableMapping[str, Any]:
            return {}

        async def send(message: MutableMapping[str, Any]) -> None:
            return None

        await BearerAuthMiddleware(inner, token=TOKEN)(scope, receive, send)

    asyncio.run(go())
    assert inner_scopes == ["lifespan"]


def test_empty_configured_token_is_refused() -> None:
    with pytest.raises(ValueError, match="empty"):
        BearerAuthMiddleware(_App(), token="")


def test_token_matches() -> None:
    assert token_matches(TOKEN, TOKEN)
    assert not token_matches(TOKEN + "x", TOKEN)
    assert not token_matches("", TOKEN)


def test_token_matches_compares_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    # R7.1: the check goes through hmac.compare_digest, never ==.
    calls: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return bool(real(a, b))

    monkeypatch.setattr(hmac, "compare_digest", spy)
    assert token_matches(TOKEN, TOKEN)
    assert len(calls) == 1
    assert all(len(x) == 32 for x in calls[0])


@pytest.mark.parametrize(
    ("header", "token"),
    [("Bearer abc", "abc"), ("  bearer   abc  ", "abc"), ("Bearer", None), ("Token abc", None)],
)
def test_bearer_token_parsing(header: str, token: str | None) -> None:
    assert bearer_token(header) == token
