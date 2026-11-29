"""End to end: start the real MCP server on localhost and call it over Streamable HTTP."""

import asyncio
import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

pytestmark = pytest.mark.e2e


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def server_url() -> Iterator[str]:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "arcadehub.server", "--port", str(port)],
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


async def _list_and_ping(url: str) -> tuple[list[str], object]:
    async with Client(StreamableHttpTransport(url=url)) as client:
        tools = await client.list_tools()
        result = await client.call_tool("ping", {})
    return [t.name for t in tools], result.data


def test_ping_over_http(server_url: str) -> None:
    # asyncio.run instead of an async pytest plugin, to keep to the stack's dependencies.
    names, data = asyncio.run(_list_and_ping(server_url))
    assert names == ["ping"]
    assert data == "pong"
