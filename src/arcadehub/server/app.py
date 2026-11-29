"""The FastMCP server and its HTTP app. Tools only parse arguments and call tested functions."""

from collections.abc import Callable
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field
from starlette.middleware import Middleware

from arcadehub.adapters.secrets import Secret, Secrets
from arcadehub.core.results import DEFAULT_MAX_ROWS, ToolCallError
from arcadehub.server.auth import TokenAuthMiddleware
from arcadehub.server.tools import catalogue, query

# docs/mcp-api.md "Versioning and migration": reported in the MCP server info.
CONTRACT_VERSION = "arcadehub-tools/v1"
MCP_PATH = "/mcp"


def build_server(*, reader_database_url: str) -> FastMCP:
    # mask_error_details: an unexpected exception reaches Claude as a bare
    # "Error calling tool", never its text (which could hold connection details).
    mcp = FastMCP("ArcadeHub", version=CONTRACT_VERSION, mask_error_details=True)

    # Descriptions are passed as description= so the text Claude sees is exactly the
    # agreed wording, with no docstring line breaks.
    @mcp.tool(name="catalogue", description=catalogue.DESCRIPTION)
    def catalogue_tool() -> str:
        return _contract_errors(lambda: catalogue.catalogue_result(reader_database_url))

    @mcp.tool(name="query", description=query.DESCRIPTION)
    def query_tool(
        sql: Annotated[str, Field(description=query.SQL_DESCRIPTION)],
        # No bounds in the schema: out of range gets the contract's own bad_request.
        max_rows: Annotated[int, Field(description=query.MAX_ROWS_DESCRIPTION)] = DEFAULT_MAX_ROWS,
    ) -> str:
        return _contract_errors(lambda: query.query_result(reader_database_url, sql, max_rows))

    return mcp


def _contract_errors(call: Callable[[], str]) -> str:
    """Contract errors pass to Claude as their one line; anything else stays masked."""
    try:
        return call()
    except ToolCallError as e:
        raise ToolError(e.line) from None


def http_middleware(secrets: Secrets) -> list[Middleware]:
    return [Middleware(TokenAuthMiddleware, token=secrets.get(Secret.MCP_TOKEN), mcp_path=MCP_PATH)]
