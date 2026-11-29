"""The FastMCP server. Placeholder tool only, until M1 task 3."""

from fastmcp import FastMCP

mcp = FastMCP("ArcadeHub")


@mcp.tool
def ping() -> str:
    """Placeholder tool. Replies "pong"."""
    return "pong"
