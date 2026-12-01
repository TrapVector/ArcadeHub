"""`POST /import` (spec §5.5): one export, checked whole, then written as the ingest role.

The middleware has already checked the import token (server/auth.py), so nothing here
runs for a request without it. This module only parses the request and calls tested
functions: the source parsers, then db/takings.py.

Nothing here logs or returns a value from a file (spec R5.4, R9.2): problems are
reported by row and column, and an unexpected error by its type only.
"""

import base64
import binascii
import sys
import zlib
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from arcadehub.clock import Clock
from arcadehub.core.imports import (
    ImportRange,
    ImportResult,
    InvalidImportError,
    ParsedBookings,
    ParsedImport,
    problem_lines,
)
from arcadehub.db.bookings import write_bookings
from arcadehub.db.health import DatabaseUnavailableError
from arcadehub.db.takings import ingest_session, record_failed_import, write_import
from arcadehub.sources.beyonk_bookings_csv import parse as beyonk_bookings
from arcadehub.sources.beyonk_csv import parse as beyonk
from arcadehub.sources.sumup_csv import parse as sumup

IMPORT_PATH = "/import"
# Cloud Run refuses HTTP/1 requests over 32 MiB before they arrive; this says so plainly.
MAX_BODY_BYTES = 32 * 1024 * 1024
# Files arrive gzipped. Unzipped, all of them together may be at most this big.
MAX_FILES_BYTES = 200 * 1024 * 1024
FILES: dict[str, tuple[str, ...]] = {
    "beyonk": ("transactions",),
    "beyonk_bookings": ("bookings",),
    "sumup": ("sales", "items"),
}


class ImportRequest(BaseModel):
    """The JSON body `hub import` sends. Each file is gzipped, then base64: its bytes arrive
    exactly as they are on disk."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Literal["beyonk", "beyonk_bookings", "sumup"]
    date_from: date
    date_to: date
    trim: bool = False
    files: dict[str, str]


def import_handler(
    ingest_database_url: str, clock: Clock
) -> Callable[[Request], Awaitable[Response]]:
    async def handle(request: Request) -> Response:
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            return _too_big()
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            return _too_big()
        try:
            req = ImportRequest.model_validate_json(body)
        except ValidationError:
            return _error(400, "the request isn't a valid import. Use hub import.")
        if set(req.files) != set(FILES[req.source]):
            return _error(400, f"{req.source} takes the files {', '.join(FILES[req.source])}.")
        if req.date_from > req.date_to:
            return _error(400, "--from is after --to.")
        try:
            files = _unpack(req.files)
        except _TooBigError:
            return _too_big()
        except (binascii.Error, ValueError, zlib.error):
            return _error(400, "a file isn't gzipped base64. Use hub import.")
        rng = ImportRange(req.date_from, req.date_to, req.trim)
        try:
            return await run_in_threadpool(
                _import, ingest_database_url, clock, req.source, rng, files
            )
        except DatabaseUnavailableError:
            return _error(503, "the database can't be reached. Nothing was imported; try again.")
        except Exception as e:  # never pass on its text: it could quote a value
            print(f"import failed: {type(e).__name__}", file=sys.stderr)
            return _error(500, "the import failed. Nothing was imported.")

    return handle


def _import(
    url: str, clock: Clock, source: str, rng: ImportRange, files: dict[str, bytes]
) -> Response:
    try:
        parsed = _parse(source, rng, files)
    except InvalidImportError as e:
        total = len(e.problems)
        plural = "" if total == 1 else "s"
        with ingest_session(url) as conn:
            record_failed_import(
                conn,
                source,
                rng,
                now=clock.now(),
                error_type="invalid_file",
                summary=f"{total} problem{plural} in the file; nothing imported.",
            )
        body = {"problems": problem_lines(e.problems), "total": total}
        return JSONResponse(body, status_code=422)
    with ingest_session(url) as conn:
        if isinstance(parsed, ParsedBookings):
            result = write_bookings(conn, parsed, now=clock.now())
        else:
            result = write_import(conn, parsed, now=clock.now())
    return JSONResponse({"result": result_json(result)})


def _parse(source: str, rng: ImportRange, files: dict[str, bytes]) -> ParsedImport | ParsedBookings:
    if source == "beyonk":
        return beyonk.parse(files["transactions"], rng)
    if source == "beyonk_bookings":
        return beyonk_bookings.parse(files["bookings"], rng)
    return sumup.parse(files["sales"], files["items"], rng)


def result_json(result: ImportResult) -> dict[str, object]:
    return {
        "source": result.source,
        "date_from": result.date_from.isoformat(),
        "date_to": result.date_to.isoformat(),
        "new": result.new,
        "unchanged": result.unchanged,
        "replaced": result.replaced,
        "removed": result.removed,
        "skipped_voided": result.skipped_voided,
        "trimmed": result.trimmed,
        "lines": result.lines,
    }


class _TooBigError(Exception):
    pass


def _unpack(files: dict[str, str]) -> dict[str, bytes]:
    """Each file's bytes, unzipped with a cap, so a small request can't unzip to gigabytes."""
    out: dict[str, bytes] = {}
    budget = MAX_FILES_BYTES
    for name, data in files.items():
        unzip = zlib.decompressobj(wbits=31)  # gzip framing
        raw = unzip.decompress(base64.b64decode(data, validate=True), budget + 1)
        if len(raw) > budget or unzip.unconsumed_tail:
            raise _TooBigError
        if not unzip.eof:
            raise ValueError("truncated gzip")
        out[name] = raw
        budget -= len(raw)
    return out


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _too_big() -> JSONResponse:
    return _error(
        413,
        "the files are too big for one import. Export fewer dates and import each file.",
    )
