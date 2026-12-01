"""`hub import` (spec §5.2, R5.4, R5.9): what it sends and what it prints.

The service is stood in for by httpx's MockTransport. The end-to-end test drives the real
server (tests/e2e/test_import_http.py).
"""

import base64
import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from arcadehub.cli.import_command import read_env_file, run_import
from arcadehub.cli.main import build_parser

FIXTURES = Path(__file__).parents[1] / "fixtures"
BEYONK = FIXTURES / "beyonk" / "transactions.csv"
BOOKINGS = FIXTURES / "beyonk" / "bookings.csv"
SALES = FIXTURES / "sumup" / "sales.csv"
ITEMS = FIXTURES / "sumup" / "items.csv"
SECRET_URL = "https://synthetic-secret-host.example"
ENV = {"ARCADEHUB_URL": SECRET_URL, "ARCADEHUB_IMPORT_TOKEN": "synthetic-import-token"}
RESULT = {
    "source": "sumup",
    "date_from": "2026-11-02",
    "date_to": "2026-11-08",
    "new": 1412,
    "unchanged": 1180,
    "replaced": 3,
    "removed": 2,
    "skipped_voided": 4,
    "trimmed": 0,
    "lines": 2904,
}


class Service:
    """Records the request and answers with a fixed response."""

    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.status = status
        self.body = {"result": RESULT} if body is None else body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.body, bytes):
            return httpx.Response(self.status, content=self.body)
        return httpx.Response(self.status, json=self.body)


def hub(
    argv: list[str],
    service: Service | None = None,
    environ: dict[str, str] | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    transport = httpx.MockTransport(service or Service())
    return run_import(args, environ=ENV if environ is None else environ, transport=transport)


SUMUP = ["import", "sumup", "--sales", str(SALES), "--items", str(ITEMS)]
DATES = ["--from", "2026-11-02", "--to", "2026-11-08"]


@pytest.fixture(autouse=True)
def _no_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # no .env unless a test writes one


def test_r5_9_files_are_sent_byte_for_byte_with_the_import_token() -> None:
    service = Service()
    assert hub([*SUMUP, *DATES, "--trim"], service) == 0
    (request,) = service.requests
    assert str(request.url) == f"{SECRET_URL}/import"
    assert request.headers["authorization"] == "Bearer synthetic-import-token"
    sent = json.loads(request.content)
    assert {k: v for k, v in sent.items() if k != "files"} == {
        "source": "sumup",
        "date_from": "2026-11-02",
        "date_to": "2026-11-08",
        "trim": True,
    }
    assert gzip.decompress(base64.b64decode(sent["files"]["sales"])) == SALES.read_bytes()
    assert gzip.decompress(base64.b64decode(sent["files"]["items"])) == ITEMS.read_bytes()


def test_beyonk_sends_one_file() -> None:
    service = Service(body={"result": RESULT | {"source": "beyonk", "lines": None}})
    assert hub(["import", "beyonk", str(BEYONK), *DATES], service) == 0
    files = json.loads(service.requests[0].content)["files"]
    assert set(files) == {"transactions"}


def test_beyonk_bookings_sends_its_file_as_bookings(capsys: pytest.CaptureFixture[str]) -> None:
    result = RESULT | {"source": "beyonk_bookings", "skipped_voided": 0, "lines": 9}
    service = Service(body={"result": result})
    assert hub(["import", "beyonk-bookings", str(BOOKINGS), *DATES, "--trim"], service) == 0
    sent = json.loads(service.requests[0].content)
    assert (sent["source"], sent["trim"], set(sent["files"])) == (
        "beyonk_bookings",
        True,
        {"bookings"},
    )
    assert gzip.decompress(base64.b64decode(sent["files"]["bookings"])) == BOOKINGS.read_bytes()
    assert capsys.readouterr().out.splitlines() == [
        "Imported beyonk_bookings: 2026-11-02 to 2026-11-08 (7 days).",
        "Rows: 1,412 new, 1,180 unchanged, 3 replaced, 2 removed (no longer in the file).",
        "Line items: 9.",
    ]


def test_success_prints_counts_and_dates_only(capsys: pytest.CaptureFixture[str]) -> None:
    assert hub([*SUMUP, *DATES]) == 0
    out = capsys.readouterr()
    assert out.out.splitlines() == [
        "Imported sumup: 2026-11-02 to 2026-11-08 (7 days).",
        "Rows: 1,412 new, 1,180 unchanged, 3 replaced, 2 removed (no longer in the file).",
        "Skipped: 4 voided sales.",
        "Line items: 2,904.",
    ]
    assert out.err == ""


def test_r5_4_problems_are_printed_with_their_count(capsys: pytest.CaptureFixture[str]) -> None:
    problems = [
        'Sales file, row 14, column "Net": not an amount like 12.50.',
        "…and 52 more.",
    ]
    service = Service(422, {"problems": problems, "total": 53})
    assert hub([*SUMUP, *DATES], service) == 1
    assert capsys.readouterr().err.splitlines() == ["Nothing imported: 53 problems.", *problems]


@pytest.mark.parametrize(
    ("service", "message"),
    [
        (
            Service(401, b"error: unauthorized"),
            "error: the import token was refused. "
            "Check ARCADEHUB_IMPORT_TOKEN. Nothing was imported.",
        ),
        (Service(400, {"error": "--from is after --to."}), "error: --from is after --to."),
        (
            Service(503, {"error": "the database can't be reached."}),
            "error: the database can't be reached.",
        ),
        (
            Service(502, b"<html>Bad gateway</html>"),
            "error: ArcadeHub answered 502 with no details. Nothing was imported.",
        ),
    ],
)
def test_errors_are_one_line_and_never_show_the_url(
    capsys: pytest.CaptureFixture[str], service: Service, message: str
) -> None:
    assert hub([*SUMUP, *DATES], service) == 1
    err = capsys.readouterr().err
    assert err.splitlines() == [message]
    assert "synthetic-secret-host" not in err


def test_an_unreachable_service_never_shows_the_url(capsys: pytest.CaptureFixture[str]) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"can't connect to {request.url}")

    args = build_parser().parse_args([*SUMUP, *DATES])
    assert run_import(args, environ=ENV, transport=httpx.MockTransport(refuse)) == 1
    err = capsys.readouterr().err
    assert err == (
        "error: can't reach ArcadeHub. Check ARCADEHUB_URL and your connection. "
        "Nothing was imported.\n"
    )


def test_settings_come_from_dot_env_and_the_environment_wins(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".env").write_text(
        "# local settings\nexport ARCADEHUB_URL='https://from-dot-env.example'\n"
        'ARCADEHUB_IMPORT_TOKEN="dot-env-token"\n'
    )
    service = Service()
    assert hub([*SUMUP, *DATES], service, environ={}) == 0
    assert str(service.requests[0].url) == "https://from-dot-env.example/import"
    assert service.requests[0].headers["authorization"] == "Bearer dot-env-token"
    service = Service()
    assert hub([*SUMUP, *DATES], service, environ={"ARCADEHUB_IMPORT_TOKEN": "env-token"}) == 0
    assert service.requests[0].headers["authorization"] == "Bearer env-token"


def test_missing_settings_are_named(capsys: pytest.CaptureFixture[str]) -> None:
    service = Service()
    assert hub([*SUMUP, *DATES], service, environ={}) == 1
    assert capsys.readouterr().err == (
        "error: ARCADEHUB_URL and ARCADEHUB_IMPORT_TOKEN aren't set. "
        "Put them in .env (setup/local-setup.md).\n"
    )
    assert service.requests == []


def test_a_missing_file_or_backwards_dates_send_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    service = Service()
    assert hub(["import", "beyonk", "nope.csv", *DATES], service) == 1
    backwards = ["--from", "2026-11-09", "--to", "2026-11-08"]
    assert hub(["import", "beyonk", str(BEYONK), *backwards], service) == 1
    assert capsys.readouterr().err.splitlines() == [
        "error: can't read nope.csv.",
        "error: --from is after --to.",
    ]
    assert service.requests == []


def test_dates_must_be_iso(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            ["import", "beyonk", "x.csv", "--from", "02/11/2026", "--to", "2026-11-08"]
        )
    assert "use a date like 2026-11-02" in capsys.readouterr().err


def test_read_env_file_ignores_what_isnt_a_setting(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("\n# comment\nnot a setting\nA=1\nB = 'two'\n")
    assert read_env_file(path) == {"A": "1", "B": "two"}
    assert read_env_file(tmp_path / "missing") == {}


def test_parsed_dates_are_dates() -> None:
    args = build_parser().parse_args(["import", "beyonk", "x.csv", *DATES])
    assert (args.date_from, args.date_to) == (date(2026, 11, 2), date(2026, 11, 8))
    assert args.trim is False
