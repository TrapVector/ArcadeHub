"""The bank_holidays source: GOV.UK's list into dim_calendar (spec R6.1, R6.2, R1.3).

- incremental: fetch the whole list, store it (R1.5), and write the calendar for every
  year it covers, 1 January of its first year to 31 December of its last. GOV.UK
  serves the whole list each time, so the "trailing window" is all of it (R1.2), and
  a newly announced bank holiday updates its existing row (R1.1).
- backfill: the same fetch, writing only the dates asked for that the list covers.
- rebuild: the same writes, from the latest stored payload, with no fetch.

Dates outside the list's years aren't written: the calendar would otherwise say "no
bank holiday" for a year GOV.UK hasn't published (docs/decisions.md, 2026-11-30).
"""

import json
from datetime import date
from typing import Any

from pydantic import ValidationError

from arcadehub.core.calendar import calendar_rows
from arcadehub.core.sync_dates import year_chunks
from arcadehub.db.calendar import write_calendar
from arcadehub.db.raw_payload import latest_payload
from arcadehub.db.sync_log import RunCounts
from arcadehub.sources.bank_holidays.client import REQUEST, BankHolidaysClient
from arcadehub.sources.bank_holidays.parse import BankHolidaysFormatError, parse_bank_holidays
from arcadehub.sync.source import RunResult, SyncContext, SyncError

NAME = "bank_holidays"
_FORMAT = "GOV.UK's bank holidays list isn't in the expected format"


def _bad_format(detail: str) -> SyncError:
    return SyncError("bad_format", f"{_FORMAT}: {detail}.")


def _parse(payload: Any) -> dict[date, str]:
    """England and Wales holidays from a stored payload, with a summary safe to log."""
    try:
        holidays = parse_bank_holidays(json.dumps(payload))
    except BankHolidaysFormatError as e:
        raise _bad_format(str(e)) from None
    except ValidationError as e:
        # Name where the problem is and pydantic's description of it, never the value.
        first = e.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(part) for part in first["loc"]) or "the top level"
        raise _bad_format(f"{where}: {first['msg']}") from None
    if not holidays:
        raise _bad_format("no England and Wales bank holidays are listed")
    return holidays


def _coverage(holidays: dict[date, str]) -> tuple[date, date]:
    return date(min(holidays).year, 1, 1), date(max(holidays).year, 12, 31)


class BankHolidaysSource:
    name = NAME

    def __init__(self, client: BankHolidaysClient) -> None:
        self._client = client

    def chunks(self, date_from: date, date_to: date) -> list[tuple[date, date]]:
        return year_chunks(date_from, date_to)

    def _fetch(self, ctx: SyncContext) -> tuple[Any, int]:
        body = self._client.fetch()
        try:
            payload = json.loads(body)
        except ValueError:
            raise _bad_format("the body isn't JSON") from None
        return payload, ctx.store_raw(REQUEST, payload)

    def _write(
        self,
        ctx: SyncContext,
        holidays: dict[date, str],
        wanted: tuple[date, date] | None,
        payload_id: int,
    ) -> RunResult:
        first, last = _coverage(holidays)
        if wanted is not None:
            first, last = max(first, wanted[0]), min(last, wanted[1])
        if first > last:
            return RunResult(None, None, RunCounts(), payload_id)
        counts = write_calendar(ctx.conn, calendar_rows(ctx.unit_id, first, last, holidays))
        return RunResult(first, last, counts, payload_id)

    def incremental(self, ctx: SyncContext) -> RunResult:
        payload, payload_id = self._fetch(ctx)
        return self._write(ctx, _parse(payload), None, payload_id)

    def backfill(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        payload, payload_id = self._fetch(ctx)
        return self._write(ctx, _parse(payload), (date_from, date_to), payload_id)

    def rebuild(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        stored = latest_payload(ctx.conn, ctx.unit_id, NAME)
        if stored is None:
            raise SyncError(
                "no_raw_payload",
                "No stored payload for bank_holidays. Run `hub sync bank_holidays` first.",
            )
        result = self._write(ctx, _parse(stored.payload), (date_from, date_to), 0)
        return RunResult(
            result.date_from, result.date_to, result.counts,
            stored.raw_payload_id, stored.received_at,
        )  # fmt: skip
