"""Each architecture lint rule, proven with a deliberately failing example.

Every case feeds a snippet to ruff as if it were a file at the given path, using the
repo's real config, and checks ruff reports the banned name (TID251). A matching
"allowed" case shows the rule doesn't fire where it shouldn't.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
RUFF = shutil.which("ruff")


def banned_names(path: str, code: str) -> list[str]:
    """Run ruff on `code` as if it lived at `path`; return the TID251 messages.

    Uses the repo's own rule selection (no --select), so these tests also fail if
    the config stops enabling TID251 where make lint runs.
    """
    assert RUFF is not None, "ruff not on PATH; run via `uv run`"
    result = subprocess.run(
        [
            RUFF,
            "check",
            "--output-format",
            "json",
            "--stdin-filename",
            path,
            "-",
        ],
        input=code,
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )
    assert result.returncode in (0, 1), result.stderr
    return [str(d["message"]) for d in json.loads(result.stdout) if d["code"] == "TID251"]


NOW_CALLS = [
    "from datetime import datetime\nx = datetime.now()\n",
    "import datetime\nx = datetime.datetime.now()\n",
    "import datetime as dt\nx = dt.datetime.utcnow()\n",
    "from datetime import date\nx = date.today()\n",
    "from datetime import datetime\nx = datetime.today()\n",
]


@pytest.mark.parametrize("code", NOW_CALLS)
@pytest.mark.parametrize(
    "path", ["src/arcadehub/sources/x.py", "src/arcadehub/server/x.py", "tests/x.py"]
)
def test_now_is_banned_outside_clock(path: str, code: str) -> None:
    assert any("arcadehub.clock" in m for m in banned_names(path, code))


@pytest.mark.parametrize("code", NOW_CALLS)
def test_now_is_allowed_in_clock(code: str) -> None:
    assert banned_names("src/arcadehub/clock.py", code) == []


CORE_BANNED = [
    "import os\nx = os.environ['X']\n",
    "import os\nx = os.getenv('X')\n",
    "from os import environ\n",
    "import httpx\n",
    "import socket\n",
    "import urllib.request\n",
    "from http import client\n",
    "import psycopg\n",
    "from psycopg import sql\n",
    "import time\n",
    "import fastmcp\n",
    "from arcadehub import clock\n",
    "from arcadehub.clock import SystemClock\n",
    "from arcadehub.db import x\n",
    "from arcadehub.sources import x\n",
    "from arcadehub.adapters import x\n",
    "from arcadehub.server import x\n",
    "from datetime import datetime\nx = datetime.now()\n",
]


@pytest.mark.parametrize("code", CORE_BANNED)
def test_core_bans_network_database_environment_and_clock(code: str) -> None:
    assert banned_names("src/arcadehub/core/x.py", code) != []


@pytest.mark.parametrize("code", CORE_BANNED[:-1])
def test_those_imports_are_allowed_outside_core(code: str) -> None:
    assert banned_names("src/arcadehub/sources/x.py", code) == []


def test_core_may_use_pure_standard_library() -> None:
    code = "from datetime import date, datetime, timedelta\nfrom decimal import Decimal\n"
    assert banned_names("src/arcadehub/core/x.py", code) == []
