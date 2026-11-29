"""The MCP tools: each parses its arguments and calls tested functions (CLAUDE.md)."""

from arcadehub.core.results import ToolCallError

# Wording agreed with Jeff (docs/decisions.md, task 3).
DATABASE_UNAVAILABLE = ToolCallError(
    "unavailable", "the ArcadeHub database can't be reached right now. Try again in a few minutes."
)
