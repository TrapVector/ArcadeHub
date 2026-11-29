"""The FastMCP server and its HTTP app. Tools only parse arguments and call tested functions."""

from collections.abc import Callable

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from starlette.middleware import Middleware

from arcadehub.adapters.secrets import Secret, Secrets
from arcadehub.clock import Clock
from arcadehub.core.results import ToolCallError, format_result
from arcadehub.db.health import DatabaseUnavailableError, check_reachable
from arcadehub.server.auth import BearerAuthMiddleware

# docs/mcp-api.md "Versioning and migration": reported in the MCP server info.
CONTRACT_VERSION = "arcadehub-tools/DRAFT"
MCP_PATH = "/mcp"

# Wording agreed with Jeff (docs/decisions.md, task 3). Passed as description= so the
# text Claude sees is exactly this, with no docstring line breaks.
PING_DESCRIPTION = (
    "Checks that ArcadeHub and its database can be reached. "
    "Returns one row: status ok and the server time in UTC."
)

DATABASE_UNAVAILABLE = ToolCallError(
    "unavailable", "the ArcadeHub database can't be reached right now. Try again in a few minutes."
)


def build_server(
    *,
    reader_database_url: str,
    clock: Clock,
    check_database: Callable[[str], None] = check_reachable,
) -> FastMCP:
    # mask_error_details: an unexpected exception reaches Claude as a bare
    # "Error calling tool", never its text (which could hold connection details).
    mcp = FastMCP("ArcadeHub", version=CONTRACT_VERSION, mask_error_details=True)

    @mcp.tool(description=PING_DESCRIPTION)
    def ping() -> str:
        try:
            check_database(reader_database_url)
        except DatabaseUnavailableError:
            raise ToolError(DATABASE_UNAVAILABLE.line) from None
        return format_result(["status", "server_time"], [["ok", clock.now()]], fresh=[])

    return mcp


def http_middleware(secrets: Secrets) -> list[Middleware]:
    return [Middleware(BearerAuthMiddleware, token=secrets.get(Secret.MCP_TOKEN))]
