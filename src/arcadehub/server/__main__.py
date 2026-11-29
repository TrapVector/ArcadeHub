"""Run the MCP server over Streamable HTTP: python -m arcadehub.server --port N.

Reads ARCADEHUB_MCP_TOKEN and ARCADEHUB_READER_DATABASE_URL (adapters/secrets.py).
"""

import argparse
import sys

from arcadehub.adapters.secrets import EnvSecrets, MissingSecretError, Secret
from arcadehub.server.app import MCP_PATH, build_server, http_middleware


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m arcadehub.server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    secrets = EnvSecrets()
    try:
        middleware = http_middleware(secrets)
        reader_url = secrets.get(Secret.READER_DATABASE_URL)
    except MissingSecretError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    mcp = build_server(reader_database_url=reader_url)
    mcp.run(
        transport="http",
        host=args.host,
        port=args.port,
        path=MCP_PATH,
        middleware=middleware,
        show_banner=False,
        # The access log would record each request's path, which can hold the token
        # (spec R7.1, R9.2).
        uvicorn_config={"access_log": False},
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
