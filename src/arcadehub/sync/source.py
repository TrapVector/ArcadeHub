"""The interface every source implements (spec R1.3).

A source fetches, stores the raw payload through its context (R1.5), and writes facts.
It never writes sync_log, commits, or reports failures: the runner does, the same way
for every source. To fail with a reason that's safe to store and show, a source raises
SyncError with an error type and a summary that holds no payload data or figures (R1.6).
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

import psycopg

from arcadehub.clock import Clock
from arcadehub.db.raw_payload import store_payload
from arcadehub.db.sync_log import RunCounts


class SyncError(Exception):
    """A failure the source understands. `summary` is plain words, never payload data."""

    def __init__(self, error_type: str, summary: str) -> None:
        super().__init__(summary)
        self.error_type = error_type
        self.summary = summary


@dataclass(frozen=True)
class RunResult:
    """What a run wrote. date_from/date_to are the business dates it covered."""

    date_from: date | None
    date_to: date | None
    counts: RunCounts
    raw_payload_id: int | None = None
    raw_received_at: datetime | None = None


@dataclass(frozen=True)
class SyncContext:
    conn: psycopg.Connection
    clock: Clock
    unit_id: str
    source: str
    run_id: int

    def store_raw(self, request: str, payload: Any) -> int:
        """Store a raw payload and commit it at once, before anything is normalized (R1.5).

        So a payload the source then fails to parse is still kept, and a fixed parser can
        rebuild from it without calling the API again.
        """
        payload_id = store_payload(
            self.conn, self.unit_id, self.source, self.run_id, self.clock.now(), request, payload
        )
        self.conn.commit()
        return payload_id


class Source(Protocol):
    name: str

    def chunks(self, date_from: date, date_to: date) -> list[tuple[date, date]]:
        """How a backfill of this range splits into separate runs (R1.4)."""
        ...

    def incremental(self, ctx: SyncContext) -> RunResult:
        """Re-pull the source's trailing window (R1.2) and replace those days (R1.1)."""
        ...

    def backfill(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        """Pull one chunk of history and replace those days (R1.1)."""
        ...

    def rebuild(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        """Re-derive these days' facts from stored raw payloads, without the API (R1.5)."""
        ...
