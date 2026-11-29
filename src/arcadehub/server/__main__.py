"""Run the MCP server over Streamable HTTP: python -m arcadehub.server --port N.

Reads ARCADEHUB_MCP_TOKEN, and the reader and context URLs from ARCADEHUB_DB_URLS
(adapters/secrets.py).
"""

import argparse
import sys

from arcadehub.adapters.secrets import (
    BadSecretError,
    DbLogin,
    EnvSecrets,
    MissingSecretError,
    database_url,
)
from arcadehub.server.app import MCP_PATH, build_server, http_middleware


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m arcadehub.server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    secrets = EnvSecrets()
    try:
        middleware = http_middleware(secrets)
        reader_url = database_url(secrets, DbLogin.READER)
        context_url = database_url(secrets, DbLogin.CONTEXT)
    except (MissingSecretError, BadSecretError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    mcp = build_server(reader_database_url=reader_url, context_database_url=context_url)
    mcp.run(
        transport="http",
        host=args.host,
        port=args.port,
        path=MCP_PATH,
        middleware=middleware,
        show_banner=False,
        # Cloud Run can send one client's requests to different instances, and an
        # instance can stop at any time, so no session is kept between requests
        # (FastMCP's deployment docs, horizontal scaling).
        stateless_http=True,
        # No access log: a token pasted into a URL by mistake would be recorded (R9.2).
        uvicorn_config={"access_log": False},
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
