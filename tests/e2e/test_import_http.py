"""End to end: `hub import` against the real server over HTTP, then `catalogue` over MCP.

Task 6's "Done when", on synthetic files: importing twice leaves every day's row count
unchanged; a file with one bad row imports nothing and names the row and column; the
catalogue shows the import's coverage (R5.10). And the server logs nothing from a file
(R9.2).
"""

import asyncio
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from tests.e2e.test_mcp_http import IMPORT_TOKEN, TOKEN, _call, _server
from tests.support.result_text import parse_catalogue

pytestmark = pytest.mark.e2e

FIXTURES = Path(__file__).parents[1] / "fixtures"
BEYONK = FIXTURES / "beyonk" / "transactions.csv"
BOOKINGS = FIXTURES / "beyonk" / "bookings.csv"
SALES = FIXTURES / "sumup" / "sales.csv"
ITEMS = FIXTURES / "sumup" / "items.csv"
WEEK = ["--from", "2026-11-02", "--to", "2026-11-08"]


@pytest.fixture(scope="module")
def server(
    reader_url: str, context_url: str, ingest_url: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[str, Path]]:
    log = tmp_path_factory.mktemp("import-e2e") / "server.log"
    with _server(reader_url, context_url, log, ingest_database_url=ingest_url) as url:
        yield url, log


def hub(url: str, *args: str, token: str = IMPORT_TOKEN) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("ARCADEHUB_")}
    env |= {"ARCADEHUB_URL": url.removesuffix("/mcp"), "ARCADEHUB_IMPORT_TOKEN": token}
    return subprocess.run(
        [sys.executable, "-m", "arcadehub.cli", "import", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def per_day(url: str, source: str) -> dict[str, int]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT business_date::text, count(*) FROM fact_takings WHERE source = %s GROUP BY 1",
            (source,),
        ).fetchall()
    return dict(rows)


def test_importing_twice_leaves_every_days_row_count_unchanged(
    server: tuple[str, Path], ingest_url: str
) -> None:
    url, _ = server
    first = hub(url, "sumup", "--sales", str(SALES), "--items", str(ITEMS), *WEEK)
    assert (first.returncode, first.stderr) == (0, "")
    assert first.stdout.splitlines() == [
        "Imported sumup: 2026-11-02 to 2026-11-08 (7 days).",
        "Rows: 4 new, 0 unchanged, 0 replaced, 0 removed (no longer in the file).",
        "Skipped: 1 voided sales.",
        "Line items: 5.",
    ]
    before = per_day(ingest_url, "sumup")
    second = hub(url, "sumup", "--sales", str(SALES), "--items", str(ITEMS), *WEEK)
    assert second.stdout.splitlines()[1] == (
        "Rows: 0 new, 4 unchanged, 0 replaced, 0 removed (no longer in the file)."
    )
    assert per_day(ingest_url, "sumup") == before


def test_a_file_with_one_bad_row_imports_nothing_and_names_row_and_column(
    server: tuple[str, Path], ingest_url: str, tmp_path: Path
) -> None:
    url, _ = server
    bad = tmp_path / "bad.csv"
    bad.write_bytes(BEYONK.read_bytes().replace(b'"gbp","25"', b'"gbp","SECRET-25"', 1))
    result = hub(url, "beyonk", str(bad), *WEEK)
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "Nothing imported: 1 problem.",
        'Row 2, column "amount": not an amount like 12.50 '
        "(at most 2 decimal places, no £ or commas).",
    ]
    assert per_day(ingest_url, "beyonk") == {}


def test_the_mcp_token_cant_import(server: tuple[str, Path]) -> None:
    url, _ = server
    result = hub(url, "beyonk", str(BEYONK), *WEEK, token=TOKEN)
    assert result.returncode == 1
    assert "the import token was refused" in result.stderr


def test_r5_10_catalogue_shows_the_imports_coverage(server: tuple[str, Path]) -> None:
    url, _ = server
    assert hub(url, "beyonk", str(BEYONK), *WEEK).returncode == 0
    _, is_error, text = asyncio.run(_call(url, TOKEN, "catalogue"))
    assert not is_error
    sections = parse_catalogue(text)
    sources = {row[0]: row for row in sections["sources"].data}
    assert sources["beyonk"][1:3] == ["2026-11-02", "2026-11-08"]
    caveats = [row[1] for row in sections["caveats"].data]
    assert (
        "beyonk takings cover business dates up to 2026-11-08. "
        "Later dates aren't in yet; they aren't zero."
    ) in caveats


def test_r9_2_the_server_logs_nothing_from_a_file(server: tuple[str, Path], tmp_path: Path) -> None:
    url, log = server
    bad = tmp_path / "bad.csv"
    bad.write_bytes(BEYONK.read_bytes().replace(b'"gbp","25"', b'"gbp","SECRET-25"', 1))
    assert hub(url, "beyonk", str(bad), *WEEK).returncode == 1  # rejected
    assert hub(url, "beyonk", str(BEYONK), *WEEK).returncode == 0  # imported
    text = log.read_text()
    for value in ("SECRET", "Test Person", "example.com", "ch_SYNTH", "Synthetic", IMPORT_TOKEN):
        assert value not in text, value


def test_6b_bookings_import_twice_then_answer_by_session_date_over_mcp(
    server: tuple[str, Path], ingest_url: str
) -> None:
    url, _ = server
    first = hub(url, "beyonk-bookings", str(BOOKINGS), *WEEK)
    assert (first.returncode, first.stderr) == (0, "")
    assert first.stdout.splitlines() == [
        "Imported beyonk_bookings: 2026-11-02 to 2026-11-08 (7 days).",
        "Rows: 5 new, 0 unchanged, 0 replaced, 0 removed (no longer in the file).",
        "Line items: 9.",
    ]
    second = hub(url, "beyonk-bookings", str(BOOKINGS), *WEEK)
    assert second.stdout.splitlines()[1] == (
        "Rows: 0 new, 5 unchanged, 0 replaced, 0 removed (no longer in the file)."
    )
    sql = (
        "SELECT session_date, count(*) AS bookings FROM v_bookings WHERE NOT cancelled"
        " GROUP BY 1 ORDER BY 1"
    )
    _, is_error, text = asyncio.run(_call(url, TOKEN, "query", {"sql": sql}))
    assert not is_error
    assert text.splitlines()[-5:] == [
        "session_date,bookings",
        "2026-11-07,1",
        "2026-11-08,1",
        "2026-11-14,1",
        "2026-12-06,1",
    ]
    assert (
        "Group bookings by session_date for when visits happen, or by business_date for when "
        "they were made, and say which."
    ) in text

    _, _, catalogue = asyncio.run(_call(url, TOKEN, "catalogue"))
    sources = {row[0]: row for row in parse_catalogue(catalogue)["sources"].data}
    assert sources["beyonk_bookings"][1:3] == ["2026-11-02", "2026-11-08"]


def test_r9_2_the_server_logs_nothing_from_a_bookings_file(
    server: tuple[str, Path], tmp_path: Path
) -> None:
    url, log = server
    bad = tmp_path / "bad.csv"
    bad.write_bytes(BOOKINGS.read_bytes().replace(b'"25"', b'"SECRET-25"', 1))
    result = hub(url, "beyonk-bookings", str(bad), *WEEK)
    assert result.returncode == 1
    assert "SECRET" not in result.stderr
    assert hub(url, "beyonk-bookings", str(BOOKINGS), *WEEK).returncode == 0
    text = log.read_text()
    for value in ("SECRET", "Test Person", "example.com", "syn00", "Synthetic", "SYNVOUCHER"):
        assert value not in text, value
