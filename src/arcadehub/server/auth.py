"""Bearer-token check in front of the whole HTTP app (spec R7.1, §5.5, contract rule 1).

Plain ASGI middleware, so a request without the right token gets 401 before FastMCP
(and so any tool code) sees it, and before any request body is read. Each path can have
its own token: `/import` takes the import token and nothing else, and every other path
takes the MCP token (spec §5.5: the two are separate).

FastMCP's StaticTokenVerifier is documented as for development only and looks tokens up
in a dict, so it isn't used.
"""

import hashlib
import hmac
from collections.abc import Mapping

from starlette.types import ASGIApp, Receive, Scope, Send

UNAUTHORIZED_BODY = b"error: unauthorized: missing or wrong bearer token"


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


class BearerAuthMiddleware:
    def __init__(
        self, app: ASGIApp, *, token: str, path_tokens: Mapping[str, str] | None = None
    ) -> None:
        if not token:
            raise ValueError("the MCP token is empty")
        path_tokens = dict(path_tokens or {})
        if not all(path_tokens.values()):
            raise ValueError("a path token is empty")
        if token in path_tokens.values():
            raise ValueError("a path token is the same as the MCP token")
        self._app = app
        self._token = token
        self._path_tokens = path_tokens

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not self._authorized(scope):
            await _send_401(send)
            return
        # Lifespan events carry no request; websockets aren't served.
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await self._app(scope, receive, send)

    def _authorized(self, scope: Scope) -> bool:
        values = [v for k, v in scope["headers"] if k.lower() == b"authorization"]
        if len(values) != 1:
            return False
        token = bearer_token(values[0].decode("latin-1"))
        expected = self._path_tokens.get(scope.get("path", ""), self._token)
        return token is not None and token_matches(token, expected)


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
