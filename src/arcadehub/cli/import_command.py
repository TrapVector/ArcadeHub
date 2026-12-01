"""`hub import`: send an export to the service's `POST /import` (spec §5.2, §5.5, R5.9).

The files are sent exactly as they are on disk (gzipped, then base64): this command never
looks inside them, prints them or summarizes them. It prints only what the service sends
back: counts and a date range, or problems by row and column (R5.4).

Settings come from the environment, or from a `.env` file in the current folder
(git-ignored): ARCADEHUB_URL, the service's base URL, which is a secret (spec §0) and is
never printed; and ARCADEHUB_IMPORT_TOKEN, the import token.
"""

import argparse
import base64
import gzip
import os
import sys
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from arcadehub.core.imports import ImportResult, failure_lines, summary_lines

URL_VAR = "ARCADEHUB_URL"
TOKEN_VAR = "ARCADEHUB_IMPORT_TOKEN"
ENV_FILE = ".env"
TIMEOUT_S = 300.0  # a first import can take a while; Cloud Run's request limit is 300 s


def add_parser(commands: Any) -> None:
    """`hub import beyonk …`, `hub import beyonk-bookings …` and `hub import sumup …`."""
    imp = commands.add_parser(
        "import",
        help="Import a Beyonk or SumUp export.",
        description="Send an export to ArcadeHub. Prints counts and dates, never figures.",
    )
    sources = imp.add_subparsers(dest="source", metavar="source", required=True)
    beyonk = sources.add_parser(
        "beyonk",
        help="Beyonk's transactions export (docs/beyonk-export-format.md).",
        description="Import Beyonk's transactions export (docs/beyonk-export-format.md).",
    )
    beyonk.add_argument("file", type=Path, help="the export, a .csv file")
    _range_args(beyonk)
    bookings = sources.add_parser(
        "beyonk-bookings",
        help="Beyonk's bookings export (docs/beyonk-bookings-export-format.md).",
        description="Import Beyonk's bookings export (docs/beyonk-bookings-export-format.md). "
        "--from and --to are the sale dates it was exported for.",
    )
    bookings.add_argument("file", type=Path, help="the export, a .csv file")
    _range_args(bookings)
    sumup = sources.add_parser(
        "sumup",
        help="SumUp's Sales and Sales Items sheets as CSV (docs/sumup-export-format.md).",
        description="Import SumUp's Sales and Sales Items sheets, each saved as CSV "
        "(docs/sumup-export-format.md).",
    )
    sumup.add_argument("--sales", type=Path, required=True, help="the Sales sheet as .csv")
    sumup.add_argument("--items", type=Path, required=True, help="the Sales Items sheet as .csv")
    _range_args(sumup)


def _range_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--from",
        dest="date_from",
        type=_date,
        required=True,
        metavar="YYYY-MM-DD",
        help="the first date the export was made for",
    )
    parser.add_argument(
        "--to",
        dest="date_to",
        type=_date,
        required=True,
        metavar="YYYY-MM-DD",
        help="the last date the export was made for",
    )
    parser.add_argument(
        "--trim",
        action="store_true",
        help="drop rows outside the dates instead of refusing the file",
    )


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a date like 2026-11-02") from None


def run_import(
    args: argparse.Namespace,
    *,
    environ: Mapping[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> int:
    settings = _settings(os.environ if environ is None else environ, Path.cwd() / ENV_FILE)
    missing = [name for name in (URL_VAR, TOKEN_VAR) if not settings.get(name)]
    if missing:
        _err(
            f"{' and '.join(missing)} {'isn' if len(missing) == 1 else 'aren'}'t set. "
            "Put them in .env (setup/local-setup.md)."
        )
        return 1
    if args.date_from > args.date_to:
        _err("--from is after --to.")
        return 1
    source, paths = _files(args)
    files: dict[str, str] = {}
    for name, path in paths.items():
        try:
            data = path.read_bytes()
        except OSError:
            _err(f"can't read {path}.")
            return 1
        files[name] = base64.b64encode(gzip.compress(data)).decode("ascii")
    body = {
        "source": source,
        "date_from": args.date_from.isoformat(),
        "date_to": args.date_to.isoformat(),
        "trim": args.trim,
        "files": files,
    }
    url = settings[URL_VAR].rstrip("/") + "/import"
    try:
        with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
            response = client.post(
                url, json=body, headers={"Authorization": f"Bearer {settings[TOKEN_VAR]}"}
            )
    except httpx.HTTPError:
        # Never the exception's text: it can include the URL, which is a secret.
        _err(f"can't reach ArcadeHub. Check {URL_VAR} and your connection. Nothing was imported.")
        return 1
    return _report(response)


def _files(args: argparse.Namespace) -> tuple[str, dict[str, Path]]:
    """The source's name as the service knows it, and its files by name."""
    if args.source == "beyonk":
        return "beyonk", {"transactions": args.file}
    if args.source == "beyonk-bookings":
        return "beyonk_bookings", {"bookings": args.file}
    return "sumup", {"sales": args.sales, "items": args.items}


def _report(response: httpx.Response) -> int:
    if response.status_code == 401:
        _err(f"the import token was refused. Check {TOKEN_VAR}. Nothing was imported.")
        return 1
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        _err(f"ArcadeHub answered {response.status_code} with no details. Nothing was imported.")
        return 1
    if response.status_code == 200 and isinstance(payload.get("result"), dict):
        for line in summary_lines(_result(payload["result"])):
            print(line)
        return 0
    if response.status_code == 422 and isinstance(payload.get("problems"), list):
        for line in failure_lines([str(p) for p in payload["problems"]], int(payload["total"])):
            print(line, file=sys.stderr)
        return 1
    if isinstance(payload.get("error"), str):
        _err(payload["error"])
        return 1
    _err(f"ArcadeHub answered {response.status_code} with no details. Nothing was imported.")
    return 1


def _result(data: dict[str, Any]) -> ImportResult:
    return ImportResult(
        source=str(data["source"]),
        date_from=date.fromisoformat(data["date_from"]),
        date_to=date.fromisoformat(data["date_to"]),
        new=int(data["new"]),
        unchanged=int(data["unchanged"]),
        replaced=int(data["replaced"]),
        removed=int(data["removed"]),
        skipped_voided=int(data["skipped_voided"]),
        trimmed=int(data["trimmed"]),
        lines=None if data["lines"] is None else int(data["lines"]),
    )


def _settings(environ: Mapping[str, str], env_file: Path) -> dict[str, str]:
    """The environment wins over .env."""
    found = read_env_file(env_file)
    for name in (URL_VAR, TOKEN_VAR):
        if environ.get(name):
            found[name] = environ[name]
    return found


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines; blank lines, # comments and an `export ` prefix are allowed."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _err(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
