"""The server's entry point: its run settings, and refusing to start without usable secrets."""

import sys
from typing import Any

import pytest
from fastmcp import FastMCP

from arcadehub.server import __main__ as entry

TOKENS = {"ARCADEHUB_MCP_TOKEN": "synthetic", "ARCADEHUB_IMPORT_TOKEN": "synthetic-import"}
URLS = '{"reader": "synth-pw", "context": "synth-pw", "ingest": "synth-pw"}'


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        (
            {"ARCADEHUB_IMPORT_TOKEN": "x", "ARCADEHUB_DB_URLS": URLS},
            "error: ARCADEHUB_MCP_TOKEN isn't set.\n",
        ),
        (
            {"ARCADEHUB_MCP_TOKEN": "x", "ARCADEHUB_DB_URLS": URLS},
            "error: ARCADEHUB_IMPORT_TOKEN isn't set.\n",
        ),
        (TOKENS, "error: ARCADEHUB_DB_URLS isn't set.\n"),
        (
            TOKENS | {"ARCADEHUB_DB_URLS": '{"context": "synth-pw", "ingest": "synth-pw"}'},
            "error: ARCADEHUB_DB_URLS has no reader URL.\n",
        ),
        (
            TOKENS | {"ARCADEHUB_DB_URLS": '{"reader": "synth-pw", "ingest": "synth-pw"}'},
            "error: ARCADEHUB_DB_URLS has no context URL.\n",
        ),
        (
            TOKENS | {"ARCADEHUB_DB_URLS": '{"reader": "synth-pw", "context": "synth-pw"}'},
            "error: ARCADEHUB_DB_URLS has no ingest URL.\n",
        ),
        (
            TOKENS | {"ARCADEHUB_DB_URLS": "synth-pw"},
            "error: ARCADEHUB_DB_URLS isn't a JSON object.\n",
        ),
    ],
    ids=[
        "no-token",
        "no-import-token",
        "no-db-urls",
        "no-reader",
        "no-context",
        "no-ingest",
        "bad-json",
    ],
)
def test_server_refuses_to_start_naming_the_variable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    environ: dict[str, str],
    message: str,
) -> None:
    for name in ("ARCADEHUB_MCP_TOKEN", "ARCADEHUB_IMPORT_TOKEN", "ARCADEHUB_DB_URLS"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["arcadehub.server"])
    assert entry.main() == 1
    err = capsys.readouterr().err
    assert err == message
    assert "synth-pw" not in err


def test_server_runs_stateless_with_no_access_log(monkeypatch: pytest.MonkeyPatch) -> None:
    # Stateless: Cloud Run may send one client's requests to different instances.
    # No access log: a token pasted into a URL by mistake would be recorded (R9.2).
    seen: dict[str, Any] = {}

    def fake_run(self: FastMCP, **kwargs: Any) -> None:
        seen.update(kwargs)

    monkeypatch.setattr(FastMCP, "run", fake_run)
    monkeypatch.setenv("ARCADEHUB_MCP_TOKEN", "synthetic")
    monkeypatch.setenv("ARCADEHUB_IMPORT_TOKEN", "synthetic-import")
    monkeypatch.setenv(
        "ARCADEHUB_DB_URLS",
        '{"reader": "postgresql://r@db.invalid/x", "context": "postgresql://c@db.invalid/x",'
        ' "ingest": "postgresql://i@db.invalid/x"}',
    )
    monkeypatch.setattr(sys, "argv", ["arcadehub.server", "--host", "0.0.0.0", "--port", "8123"])
    assert entry.main() == 0
    assert seen["stateless_http"] is True
    assert seen["uvicorn_config"] == {"access_log": False}
    assert (seen["host"], seen["port"], seen["path"]) == ("0.0.0.0", 8123, "/mcp")
