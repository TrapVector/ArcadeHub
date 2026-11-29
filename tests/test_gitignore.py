"""Real exports and secrets can't be committed by accident (spec R5.9, §0)."""

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def is_ignored(path: str) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", "--no-index", path], cwd=REPO, check=False
    )
    return result.returncode == 0


@pytest.mark.parametrize(
    "path",
    ["export.csv", "docs/takings.xlsx", "src/arcadehub/x.csv", ".env", ".env.local", ".venv/x"],
)
def test_ignored(path: str) -> None:
    assert is_ignored(path)


@pytest.mark.parametrize(
    "path", ["tests/fixtures/beyonk.csv", "tests/fixtures/sumup/day.xlsx", ".env.example"]
)
def test_not_ignored(path: str) -> None:
    assert not is_ignored(path)
