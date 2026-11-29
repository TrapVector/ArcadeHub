"""End to end: start the real MCP server against the test database and call it over HTTP.

On the synthetic dataset: contract rule 1 (401 before any tool runs), `catalogue`, a
`query` that truncates (rules 2-4), a refused write (rule 8), rule 10 (`unavailable` when
the database can't be reached) and the server info version.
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
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from arcadehub.server.auth import UNAUTHORIZED_BODY
from tests.support.result_text import parse_catalogue, parse_result
from tests.support.synthetic import CAPTIONS, TAKINGS_ROWS, seed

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
def _server(reader_database_url: str, log: Path | None = None) -> Iterator[str]:
    """The server's URL. Its stdout and stderr go to log, if given, to check what it logs."""
    port = _free_port()
    log_file = None if log is None else log.open("wb")
    env = {
        **os.environ,
        "ARCADEHUB_MCP_TOKEN": TOKEN,
        "ARCADEHUB_DB_URLS": json.dumps({"reader": reader_database_url}),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "arcadehub.server", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL if log_file is None else log_file,
        stderr=subprocess.PIPE if log is None else subprocess.STDOUT,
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
        if log_file is not None:
            log_file.close()


@pytest.fixture(scope="module")
def server_url(migrated_database_url: str, reader_url: str) -> Iterator[str]:
    with psycopg.connect(migrated_database_url) as conn:
        seed(conn)
    with _server(reader_url) as url:
        yield url


@pytest.fixture(scope="module")
def down_server_url() -> Iterator[str]:
    # Nothing listens on this port, so every connection is refused.
    unreachable = f"host=127.0.0.1 port={_free_port()} dbname=x user=x connect_timeout=2"
    with _server(unreachable) as url:
        yield url


async def _call(
    url: str, token: str | None, tool: str, args: dict[str, Any] | None = None
) -> tuple[list[str], bool, str]:
    """Calls a tool with the token as a bearer header, or with none (then it's in the url)."""
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    transport = StreamableHttpTransport(url, headers=headers)
    async with Client(transport) as client:
        tools = await client.list_tools()
        result = await client.call_tool(tool, args or {}, raise_on_error=False)
    block = result.content[0]
    assert block.type == "text"
    return sorted(t.name for t in tools), result.is_error, block.text


def call(url: str, tool: str, args: dict[str, Any] | None = None) -> tuple[bool, str]:
    # asyncio.run instead of an async pytest plugin, to keep to the stack's dependencies.
    names, is_error, text = asyncio.run(_call(url, TOKEN, tool, args))
    assert names == ["catalogue", "query"]
    return is_error, text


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
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "catalogue"}}
    response = httpx.post(
        server_url,
        json=call,
        headers={**MCP_HEADERS, "Authorization": "Bearer wrong-token"},
        timeout=10,
    )
    assert (response.status_code, response.content) == (401, UNAUTHORIZED_BODY)


def test_rule1_client_with_a_wrong_token_cant_connect(server_url: str) -> None:
    with pytest.raises(Exception, match="error response"):
        asyncio.run(_call(server_url, "wrong-token", "catalogue"))


@pytest.mark.parametrize(
    ("suffix", "headers"),
    [
        ("/wrong-token", {}),
        (f"/{TOKEN}x", {}),
        ("/wrong-token", {"Authorization": f"Bearer {TOKEN}"}),
        (f"/{TOKEN}/extra", {}),
    ],
    ids=["wrong", "longer", "wrong-path-right-header", "extra-segment"],
)
def test_rule1_request_with_a_wrong_token_in_the_path_gets_401(
    server_url: str, suffix: str, headers: dict[str, str]
) -> None:
    response = httpx.post(
        server_url + suffix, json=INITIALIZE, headers={**MCP_HEADERS, **headers}, timeout=10
    )
    assert (response.status_code, response.content) == (401, UNAUTHORIZED_BODY)


def test_rule1_client_with_the_token_in_the_url_calls_a_tool(server_url: str) -> None:
    # As Claude's connector does: no headers, the token as the URL's last part.
    names, is_error, text = asyncio.run(_call(f"{server_url}/{TOKEN}", None, "catalogue"))
    assert names == ["catalogue", "query"]
    assert not is_error
    assert list(parse_catalogue(text)) == ["views", "sources", "caveats"]


def test_r9_2_the_server_never_logs_the_token(reader_url: str, tmp_path: Path) -> None:
    # Spec R7.1 and R9.2: a token in the URL must not reach the logs, right or wrong.
    log = tmp_path / "server.log"
    wrong = "wrong-path-token-" + secrets.token_hex(8)
    with _server(reader_url, log) as url:
        asyncio.run(_call(f"{url}/{TOKEN}", None, "catalogue"))
        httpx.post(f"{url}/{wrong}", json=INITIALIZE, headers=MCP_HEADERS, timeout=10)
    text = log.read_text()
    assert "Starting MCP server" in text  # the log was captured
    assert TOKEN not in text
    assert wrong not in text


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
    assert body["result"]["serverInfo"]["version"] == "arcadehub-tools/v1"


def test_catalogue_returns_its_three_sections(server_url: str) -> None:
    is_error, text = call(server_url, "catalogue")
    assert not is_error
    blocks = parse_catalogue(text)  # rules 2 and 3 for each block
    assert list(blocks) == ["views", "sources", "caveats"]
    assert ["v_content", "caption"] in [r[:2] for r in blocks["views"].data]
    sources = {r[0]: r[4] for r in blocks["sources"].data}
    assert (sources["sumup"], sources["meta_content"], sources["beyonk"]) == (
        "success",
        "success",
        "never",
    )


def test_query_truncates_and_reports_the_total(server_url: str) -> None:
    is_error, text = call(
        server_url,
        "query",
        {
            "sql": "SELECT transaction_id, item_name, amount_net_gbp FROM v_takings ORDER BY 1",
            "max_rows": 4,
        },
    )
    assert not is_error
    parsed = parse_result(text, free_text=["item_name"])  # rules 2, 3 and 4
    assert (parsed.rows, parsed.truncated, parsed.total_rows) == (4, True, TAKINGS_ROWS)
    assert parsed.fresh == "beyonk=never; sumup=2026-11-24T09:12:00Z"
    assert parsed.data[0] == ["T0000", "Synthetic arcade card", "10.00"]


def test_query_marks_captions_untrusted_and_returns_them_as_data(server_url: str) -> None:
    is_error, text = call(server_url, "query", {"sql": "SELECT caption FROM v_content ORDER BY 1"})
    assert not is_error
    parsed = parse_result(text, free_text=["caption"])
    assert sorted(r[0] for r in parsed.data) == sorted(CAPTIONS)


def test_rule8_a_write_is_refused(server_url: str) -> None:
    is_error, text = call(server_url, "query", {"sql": "DELETE FROM v_annotations"})
    assert is_error
    assert text == (
        "error: not_allowed: query only reads. Send a SELECT or WITH … SELECT; "
        "writes and DDL aren't allowed."
    )


def test_rule8_a_table_is_refused(server_url: str) -> None:
    is_error, text = call(server_url, "query", {"sql": "SELECT * FROM raw_payload"})
    assert is_error
    assert text == (
        "error: not_allowed: query can only read v_* views, and raw_payload isn't one. "
        "Call catalogue for the list."
    )


@pytest.mark.parametrize(
    ("tool", "args"), [("catalogue", {}), ("query", {"sql": "SELECT * FROM v_sources"})]
)
def test_rule10_unreachable_database_gives_unavailable_not_an_empty_result(
    down_server_url: str, tool: str, args: dict[str, Any]
) -> None:
    is_error, text = call(down_server_url, tool, args)
    assert is_error
    assert text == (
        "error: unavailable: the ArcadeHub database can't be reached right now. "
        "Try again in a few minutes."
    )
