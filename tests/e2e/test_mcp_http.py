"""End to end: start the real MCP server against the test database and call it over HTTP.

Covers contract rule 1 (401 before any tool runs), rules 2-3 through `ping`'s result,
rule 10 (`unavailable` when the database can't be reached) and the server info version.
"""

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import httpx
import psycopg
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from psycopg import sql

from arcadehub.server.auth import UNAUTHORIZED_BODY
from tests.support.result_text import parse_result

pytestmark = pytest.mark.e2e

TOKEN = "synthetic-e2e-token-" + secrets.token_hex(8)
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "arcadehub-e2e", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def _server(reader_database_url: str) -> Iterator[str]:
    port = _free_port()
    env = {
        **os.environ,
        "ARCADEHUB_MCP_TOKEN": TOKEN,
        "ARCADEHUB_READER_DATABASE_URL": reader_database_url,
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "arcadehub.server", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                httpx.get(url, timeout=1)
                break
            except httpx.TransportError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    stderr = proc.stderr.read().decode() if proc.stderr else ""
                    pytest.fail(f"MCP server didn't start:\n{stderr}")
                time.sleep(0.1)
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        if proc.stderr:
            proc.stderr.close()


@pytest.fixture(scope="module")
def reader_url(migrated_database_url: str) -> Iterator[str]:
    """A login role in the MCP read group (as task 5 will create in Neon), synthetic password."""
    role, password = f"arcadehub_e2e_reader_{secrets.token_hex(4)}", secrets.token_hex(16)
    with psycopg.connect(migrated_database_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE arcadehub_reader").format(
                sql.Identifier(role), sql.Literal(password)
            )
        )
    try:
        yield psycopg.conninfo.make_conninfo(migrated_database_url, user=role, password=password)
    finally:
        with psycopg.connect(migrated_database_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


@pytest.fixture(scope="module")
def server_url(reader_url: str) -> Iterator[str]:
    with _server(reader_url) as url:
        yield url


@pytest.fixture(scope="module")
def down_server_url() -> Iterator[str]:
    # Nothing listens on this port, so every connection is refused.
    unreachable = f"host=127.0.0.1 port={_free_port()} dbname=x user=x connect_timeout=2"
    with _server(unreachable) as url:
        yield url


async def _call(url: str, token: str, tool: str) -> tuple[list[str], bool, str]:
    async with Client(StreamableHttpTransport(url=url, auth=token)) as client:
        tools = await client.list_tools()
        result = await client.call_tool(tool, {}, raise_on_error=False)
    block = result.content[0]
    assert block.type == "text"
    return [t.name for t in tools], result.is_error, block.text


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong-token"}, {"Authorization": f"Basic {TOKEN}"}],
    ids=["no-token", "wrong-token", "wrong-scheme"],
)
def test_rule1_request_without_the_right_token_gets_401(
    server_url: str, headers: dict[str, str]
) -> None:
    response = httpx.post(
        server_url, json=INITIALIZE, headers={**MCP_HEADERS, **headers}, timeout=10
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.content == UNAUTHORIZED_BODY


def test_rule1_tool_call_with_a_wrong_token_gets_401(server_url: str) -> None:
    # A tools/call straight away, without a session: still 401 from the middleware, never
    # a JSON-RPC answer from FastMCP.
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "ping"}}
    response = httpx.post(
        server_url,
        json=call,
        headers={**MCP_HEADERS, "Authorization": "Bearer wrong-token"},
        timeout=10,
    )
    assert (response.status_code, response.content) == (401, UNAUTHORIZED_BODY)


def test_rule1_client_with_a_wrong_token_cant_connect(server_url: str) -> None:
    with pytest.raises(Exception, match="error response"):
        asyncio.run(_call(server_url, "wrong-token", "ping"))


def test_rule1_right_token_is_served_and_reports_the_contract_version(server_url: str) -> None:
    response = httpx.post(
        server_url,
        json=INITIALIZE,
        headers={**MCP_HEADERS, "Authorization": f"Bearer {TOKEN}"},
        timeout=10,
    )
    assert response.status_code == 200
    if response.headers["content-type"].startswith("text/event-stream"):
        data = next(
            line.removeprefix("data:").strip()
            for line in response.text.splitlines()
            if line.startswith("data:")
        )
        body = json.loads(data)
    else:
        body = response.json()
    assert body["result"]["serverInfo"]["version"] == "arcadehub-tools/DRAFT"


def test_ping_result_uses_the_result_format(server_url: str) -> None:
    # asyncio.run instead of an async pytest plugin, to keep to the stack's dependencies.
    names, is_error, text = asyncio.run(_call(server_url, TOKEN, "ping"))
    assert names == ["ping"]
    assert not is_error
    parsed = parse_result(text)  # checks rules 2 and 3
    assert (parsed.rows, parsed.truncated, parsed.fresh) == (1, False, "none")
    assert parsed.header == ["status", "server_time"]
    status, server_time = parsed.data[0]
    assert status == "ok"
    # The server runs on the real clock, so only the shape is checked here; the
    # unit test with a fixed clock checks the value.
    datetime.strptime(server_time, "%Y-%m-%dT%H:%M:%SZ")  # noqa: DTZ007


def test_rule10_unreachable_database_gives_unavailable_not_an_empty_result(
    down_server_url: str,
) -> None:
    _, is_error, text = asyncio.run(_call(down_server_url, TOKEN, "ping"))
    assert is_error
    assert text == (
        "error: unavailable: the ArcadeHub database can't be reached right now. "
        "Try again in a few minutes."
    )
