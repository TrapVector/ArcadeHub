"""The server's entry point refuses to start without usable secrets, naming no value."""

import sys

import pytest

from arcadehub.server import __main__ as entry


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({"ARCADEHUB_DB_URLS": '{"reader": "x"}'}, "error: ARCADEHUB_MCP_TOKEN isn't set.\n"),
        ({"ARCADEHUB_MCP_TOKEN": "synthetic"}, "error: ARCADEHUB_DB_URLS isn't set.\n"),
        (
            {"ARCADEHUB_MCP_TOKEN": "synthetic", "ARCADEHUB_DB_URLS": '{"context": "synth-pw"}'},
            "error: ARCADEHUB_DB_URLS has no reader URL.\n",
        ),
        (
            {"ARCADEHUB_MCP_TOKEN": "synthetic", "ARCADEHUB_DB_URLS": "synth-pw"},
            "error: ARCADEHUB_DB_URLS isn't a JSON object.\n",
        ),
    ],
    ids=["no-token", "no-db-urls", "no-reader", "bad-json"],
)
def test_server_refuses_to_start_naming_the_variable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    environ: dict[str, str],
    message: str,
) -> None:
    for name in ("ARCADEHUB_MCP_TOKEN", "ARCADEHUB_DB_URLS"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["arcadehub.server"])
    assert entry.main() == 1
    err = capsys.readouterr().err
    assert err == message
    assert "synth-pw" not in err
