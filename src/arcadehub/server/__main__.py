"""Run the MCP server over Streamable HTTP: python -m arcadehub.server --port N."""

import argparse

from arcadehub.server.app import mcp


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m arcadehub.server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    mcp.run(transport="http", host=args.host, port=args.port, path="/mcp")


if __name__ == "__main__":
    main()
