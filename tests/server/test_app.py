"""The MCP layer in process: tools, errors and server info, without HTTP."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

from fastmcp import Client

from arcadehub.clock import FixedClock
from arcadehub.db.health import DatabaseUnavailableError
from arcadehub.server.app import CONTRACT_VERSION, build_server
from tests.support.result_text import parse_result

NOW = datetime(2026, 11, 29, 16, 5, tzinfo=UTC)


def _ok(url: str) -> None:
    return None


def _down(url: str) -> None:
    raise DatabaseUnavailableError()


def _call_ping(check: Callable[[str], None]) -> tuple[bool, str]:
    mcp = build_server(reader_database_url="synthetic", clock=FixedClock(NOW), check_database=check)

    async def go() -> tuple[bool, str]:
        async with Client(mcp) as client:
            result = await client.call_tool("ping", {}, raise_on_error=False)
        block = result.content[0]
        assert block.type == "text"
        return result.is_error, block.text

    return asyncio.run(go())


def test_ping_returns_status_and_server_time_in_the_result_format() -> None:
    is_error, text = _call_ping(_ok)
    assert not is_error
    assert text.splitlines() == [
        "# rows=1 truncated=false",
        "# fresh: none",
        "status,server_time",
        "ok,2026-11-29T16:05:00Z",
    ]
    assert parse_result(text).data == [["ok", "2026-11-29T16:05:00Z"]]


def test_rule10_ping_reports_unavailable() -> None:
    is_error, text = _call_ping(_down)
    assert is_error
    assert text.startswith("error: unavailable: ")


def test_unexpected_errors_are_masked() -> None:
    def boom(url: str) -> None:
        raise RuntimeError("password=synthetic-secret host=db.example")

    is_error, text = _call_ping(boom)
    assert is_error
    assert "synthetic-secret" not in text
    assert "db.example" not in text


def test_server_reports_the_contract_version() -> None:
    mcp = build_server(reader_database_url="synthetic", clock=FixedClock(NOW), check_database=_ok)
    assert mcp.version == CONTRACT_VERSION == "arcadehub-tools/DRAFT"


def test_ping_description_is_the_agreed_wording() -> None:
    mcp = build_server(reader_database_url="synthetic", clock=FixedClock(NOW), check_database=_ok)

    async def go() -> dict[str, str | None]:
        async with Client(mcp) as client:
            return {t.name: t.description for t in await client.list_tools()}

    assert asyncio.run(go()) == {
        "ping": "Checks that ArcadeHub and its database can be reached. "
        "Returns one row: status ok and the server time in UTC."
    }
