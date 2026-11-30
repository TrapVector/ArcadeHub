"""The FastMCP server and its HTTP app. Tools only parse arguments and call tested functions."""

from collections.abc import Callable
from datetime import date
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field
from starlette.middleware import Middleware

from arcadehub.adapters.secrets import Secret, Secrets
from arcadehub.clock import Clock, SystemClock
from arcadehub.core.results import DEFAULT_MAX_ROWS, ToolCallError
from arcadehub.server.auth import BearerAuthMiddleware
from arcadehub.server.import_endpoint import IMPORT_PATH, import_handler
from arcadehub.server.tools import catalogue, context, query

# docs/mcp-api.md "Versioning and migration": reported in the MCP server info.
CONTRACT_VERSION = "arcadehub-tools/v1"
MCP_PATH = "/mcp"


def build_server(
    *,
    reader_database_url: str,
    context_database_url: str,
    ingest_database_url: str | None = None,
    clock: Clock | None = None,
) -> FastMCP:
    """The MCP tools, and `POST /import` when an ingest URL is given (the service always
    gives one; in-process tool tests don't need it)."""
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

    # The two writes (spec §4.8) connect as the context role, never the read role. No
    # parameter names an existing row, so neither tool can reach one to change it.
    @mcp.tool(name="add_annotation", description=context.ANNOTATION_DESCRIPTION)
    def add_annotation_tool(
        date_from: Annotated[date, Field(description=context.ANNOTATION_DATE_FROM)],
        date_to: Annotated[date, Field(description=context.ANNOTATION_DATE_TO)],
        note: Annotated[str, Field(description=context.NOTE_DESCRIPTION)],
    ) -> str:
        return _contract_errors(
            lambda: context.add_annotation_result(context_database_url, date_from, date_to, note)
        )

    @mcp.tool(name="set_school_period", description=context.SCHOOL_PERIOD_DESCRIPTION)
    def set_school_period_tool(
        date_from: Annotated[date, Field(description=context.PERIOD_DATE_FROM)],
        date_to: Annotated[date, Field(description=context.PERIOD_DATE_TO)],
        # A plain string, not an enum: a bad value gets the agreed bad_request line.
        period: Annotated[str, Field(description=context.PERIOD_DESCRIPTION)],
        source_note: Annotated[str, Field(description=context.SOURCE_NOTE_DESCRIPTION)],
    ) -> str:
        return _contract_errors(
            lambda: context.set_school_period_result(
                context_database_url, date_from, date_to, period, source_note
            )
        )

    if ingest_database_url is not None:
        handler = import_handler(ingest_database_url, clock or SystemClock())
        mcp.custom_route(IMPORT_PATH, methods=["POST"], include_in_schema=False)(handler)

    return mcp


def _contract_errors(call: Callable[[], str]) -> str:
    """Contract errors pass to Claude as their one line; anything else stays masked."""
    try:
        return call()
    except ToolCallError as e:
        raise ToolError(e.line) from None


def http_middleware(secrets: Secrets) -> list[Middleware]:
    """The token check in front of everything: the MCP token, and on /import its own."""
    return [
        Middleware(
            BearerAuthMiddleware,
            token=secrets.get(Secret.MCP_TOKEN),
            path_tokens={IMPORT_PATH: secrets.get(Secret.IMPORT_TOKEN)},
        )
    ]
