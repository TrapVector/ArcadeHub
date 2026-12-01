"""`POST /import` in process (spec §5.5, R5.4, R9.2), through the real middleware and app.

The database is a real migrated one, written by an ingest login, as in production.
"""

import asyncio
import base64
import gzip
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from arcadehub.adapters.secrets import FakeSecrets, Secret
from arcadehub.clock import FixedClock
from arcadehub.server import import_endpoint
from arcadehub.server.app import build_server, http_middleware

FIXTURES = Path(__file__).parents[1] / "fixtures"
BEYONK = (FIXTURES / "beyonk" / "transactions.csv").read_bytes()
BOOKINGS = (FIXTURES / "beyonk" / "bookings.csv").read_bytes()
SALES = (FIXTURES / "sumup" / "sales.csv").read_bytes()
ITEMS = (FIXTURES / "sumup" / "items.csv").read_bytes()
MCP_TOKEN = "synthetic-mcp-token"
IMPORT_TOKEN = "synthetic-import-token"
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
UNREACHABLE = "host=127.0.0.1 port=1 dbname=x user=x connect_timeout=2"


def pack(data: bytes) -> str:
    return base64.b64encode(gzip.compress(data)).decode()


def body(source: str = "beyonk", **changes: Any) -> dict[str, Any]:
    if source == "beyonk":
        files = {"transactions": pack(BEYONK)}
    elif source == "beyonk_bookings":
        files = {"bookings": pack(BOOKINGS)}
    else:
        files = {"sales": pack(SALES), "items": pack(ITEMS)}
    dates = {"date_from": "2026-11-02", "date_to": "2026-11-08"}
    return {"source": source, **dates, "files": files} | changes


def post(
    ingest_url: str, payload: Any, *, token: str | None = IMPORT_TOKEN, path: str = "/import"
) -> httpx.Response:
    mcp = build_server(
        reader_database_url=UNREACHABLE,
        context_database_url=UNREACHABLE,
        ingest_database_url=ingest_url,
        clock=FixedClock(NOW),
    )
    secrets = FakeSecrets({Secret.MCP_TOKEN: MCP_TOKEN, Secret.IMPORT_TOKEN: IMPORT_TOKEN})
    app = mcp.http_app(middleware=http_middleware(secrets), stateless_http=True)
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    content = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(path, headers=headers, content=content)

    return asyncio.run(go())


def counts(ingest_url: str, source: str) -> int:
    with psycopg.connect(ingest_url) as conn:
        row = conn.execute("SELECT count(*) FROM fact_takings WHERE source = %s", (source,))
        result = row.fetchone()
    assert result is not None
    return int(result[0])


# --- auth (spec §5.5, R7.1) -------------------------------------------------------------------


@pytest.mark.parametrize("token", [None, "wrong", MCP_TOKEN])
def test_import_needs_its_own_token(ingest_url: str, token: str | None) -> None:
    response = post(ingest_url, body(), token=token)
    assert response.status_code == 401
    assert counts(ingest_url, "beyonk") == 0


def test_the_import_token_doesnt_open_the_mcp_endpoint(ingest_url: str) -> None:
    assert post(ingest_url, {}, path="/mcp").status_code == 401


# --- imports ----------------------------------------------------------------------------------


def test_beyonk_import_twice_reports_counts_and_changes_nothing_the_second_time(
    ingest_url: str,
) -> None:
    first = post(ingest_url, body())
    assert first.status_code == 200
    assert first.json() == {
        "result": {
            "source": "beyonk",
            "date_from": "2026-11-02",
            "date_to": "2026-11-08",
            "new": 5,
            "unchanged": 0,
            "replaced": 0,
            "removed": 0,
            "skipped_voided": 0,
            "trimmed": 0,
            "lines": None,
        }
    }
    second = post(ingest_url, body()).json()["result"]
    assert (second["new"], second["unchanged"]) == (0, 5)
    assert counts(ingest_url, "beyonk") == 5


def test_beyonk_bookings_import_reports_bookings_and_lines(ingest_url: str) -> None:
    first = post(ingest_url, body("beyonk_bookings")).json()["result"]
    assert (first["source"], first["new"], first["lines"]) == ("beyonk_bookings", 5, 9)
    second = post(ingest_url, body("beyonk_bookings")).json()["result"]
    assert (second["new"], second["unchanged"], second["lines"]) == (0, 5, 9)
    with psycopg.connect(ingest_url) as conn:
        row = conn.execute("SELECT count(*) FROM fact_booking").fetchone()
    assert row == (5,)


def test_beyonk_bookings_takes_only_its_bookings_file(ingest_url: str) -> None:
    wrong = body("beyonk_bookings", files={"transactions": pack(BEYONK)})
    response = post(ingest_url, wrong)
    assert response.status_code == 400
    assert response.json() == {"error": "beyonk_bookings takes the files bookings."}


def test_the_transactions_file_sent_as_bookings_imports_nothing(ingest_url: str) -> None:
    response = post(ingest_url, body("beyonk_bookings", files={"bookings": pack(BEYONK)}))
    assert response.status_code == 422
    assert response.json()["problems"][0].startswith(
        "its columns don't match the Beyonk bookings format"
    )


def test_sumup_import_takes_both_files(ingest_url: str) -> None:
    result = post(ingest_url, body("sumup")).json()["result"]
    assert (result["skipped_voided"], result["lines"]) == (1, 5)


def test_r5_4_a_bad_row_imports_nothing_names_it_and_logs_a_failed_run(ingest_url: str) -> None:
    bad = BEYONK.replace(b'"62.3"', b'"SECRET-62"', 1)
    payload = body(files={"transactions": pack(bad)}, date_from="2026-11-01")
    response = post(ingest_url, payload)
    assert response.status_code == 422
    assert response.json() == {
        "problems": [
            'Row 3, column "amount": not an amount like 12.50 '
            "(at most 2 decimal places, no £ or commas)."
        ],
        "total": 1,
    }
    assert "SECRET" not in response.text
    with psycopg.connect(ingest_url) as conn:
        run = conn.execute(
            "SELECT status, error_type, error_summary, date_from::text FROM sync_log"
            " ORDER BY sync_run_id DESC LIMIT 1"
        ).fetchone()
    summary = "1 problem in the file; nothing imported."
    assert run == ("failed", "invalid_file", summary, "2026-11-01")


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"not json", "the request isn't a valid import. Use hub import."),
        (body(source="till"), "the request isn't a valid import. Use hub import."),
        (body(extra=1), "the request isn't a valid import. Use hub import."),
        (body("sumup", files={"sales": pack(SALES)}), "sumup takes the files sales, items."),
        (body(date_from="2026-11-09"), "--from is after --to."),
        (body(files={"transactions": "%%%"}), "a file isn't gzipped base64. Use hub import."),
        (
            body(files={"transactions": base64.b64encode(BEYONK).decode()}),
            "a file isn't gzipped base64. Use hub import.",
        ),
    ],
)
def test_a_malformed_request_gets_400_and_writes_nothing(
    ingest_url: str, payload: Any, message: str
) -> None:
    before = counts(ingest_url, "beyonk")
    response = post(ingest_url, payload)
    assert (response.status_code, response.json()) == (400, {"error": message})
    assert counts(ingest_url, "beyonk") == before


def test_a_body_over_the_limit_gets_413(ingest_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(import_endpoint, "MAX_BODY_BYTES", 100)
    response = post(ingest_url, body())
    assert response.status_code == 413
    assert "Export fewer dates" in response.json()["error"]


def test_files_that_unzip_past_the_limit_get_413(
    ingest_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(import_endpoint, "MAX_FILES_BYTES", 1000)
    bomb = pack(b"0" * 10_000_000)  # tiny gzipped, huge unzipped
    assert post(ingest_url, body(files={"transactions": bomb})).status_code == 413


def test_an_unreachable_database_gets_503_saying_nothing_was_imported() -> None:
    response = post(UNREACHABLE, body())
    assert response.status_code == 503
    assert response.json() == {
        "error": "the database can't be reached. Nothing was imported; try again."
    }
    assert "127.0.0.1" not in response.text


def test_r9_2_an_unexpected_error_logs_only_its_type(
    ingest_url: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise ValueError("SECRET-cell-value")

    monkeypatch.setattr(import_endpoint, "write_import", broken)
    response = post(ingest_url, body())
    assert (response.status_code, response.json()) == (
        500,
        {"error": "the import failed. Nothing was imported."},
    )
    err = capfd.readouterr().err
    assert "import failed: ValueError" in err
    assert "SECRET" not in err + response.text
