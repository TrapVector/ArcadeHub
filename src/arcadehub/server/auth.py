"""Token check in front of the whole MCP app (spec R7.1, contract rule 1).

Plain ASGI middleware, so a request without the right token gets 401 before FastMCP
(and so any tool code) sees it. FastMCP's StaticTokenVerifier is documented as for
development only and looks tokens up in a dict, so it isn't used.

The token arrives in one of two ways (docs/decisions.md, 2026-11-29, task 5):
- as the last part of the URL path, `/mcp/<token>`, because Claude's connector dialog on
  Jeff's account takes only a URL. The request then reaches FastMCP as plain `/mcp`.
- as `Authorization: Bearer <token>`.
A path token, right or wrong, decides on its own; the header is checked only when the
path carries none. The access log is off (server/__main__.py), so the path is never logged.
"""

import hashlib
import hmac

from starlette.types import ASGIApp, Receive, Scope, Send

UNAUTHORIZED_BODY = b"error: unauthorized: missing or wrong token"


def token_matches(presented: str, expected: str) -> bool:
    """Constant-time comparison. Hashing first hides the expected token's length too."""
    return hmac.compare_digest(
        hashlib.sha256(presented.encode()).digest(),
        hashlib.sha256(expected.encode()).digest(),
    )


def bearer_token(authorization: str) -> str | None:
    """The token from an Authorization header value, or None if it isn't a Bearer one."""
    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = token.strip()
    return token or None


def path_token(path: str, mcp_path: str) -> str | None:
    """The token from `<mcp_path>/<token>`, or None if the path doesn't have that shape."""
    prefix = mcp_path.rstrip("/") + "/"
    if not path.startswith(prefix):
        return None
    token = path[len(prefix) :]
    if not token or "/" in token:
        return None
    return token


class TokenAuthMiddleware:
    def __init__(self, app: ASGIApp, *, token: str, mcp_path: str) -> None:
        if not token:
            raise ValueError("the MCP token is empty")
        self._app = app
        self._token = token
        self._mcp_path = mcp_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Websockets aren't served.
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        # Lifespan events carry no request.
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        in_path = path_token(scope["path"], self._mcp_path)
        if in_path is not None:
            if not token_matches(in_path, self._token):
                await _send_401(send)
                return
            # FastMCP serves only mcp_path; the token goes no further than here.
            path = self._mcp_path.encode()
            scope = {**scope, "path": self._mcp_path, "raw_path": path}
        elif not self._header_authorized(scope):
            await _send_401(send)
            return
        await self._app(scope, receive, send)

    def _header_authorized(self, scope: Scope) -> bool:
        values = [v for k, v in scope["headers"] if k.lower() == b"authorization"]
        if len(values) != 1:
            return False
        token = bearer_token(values[0].decode("latin-1"))
        return token is not None and token_matches(token, self._token)


async def _send_401(send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"www-authenticate", b"Bearer"),
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"content-length", str(len(UNAUTHORIZED_BODY)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": UNAUTHORIZED_BODY})
