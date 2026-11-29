import pytest

from arcadehub.cli.main import main


def test_hub_with_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: hub" in capsys.readouterr().out
