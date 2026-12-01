"""raw_payload rows: what a source received, minus personal data (spec R1.5, R9.1).

A source drops personal fields before calling store_payload; this module stores what it's
given. The ingest role can insert and select here, never update or delete.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb


@dataclass(frozen=True)
class StoredPayload:
    raw_payload_id: int
    received_at: datetime
    request: str
    payload: Any


def payload_sha256(payload: Any) -> str:
    """Checksum of the payload's canonical JSON, so a repeated delivery can be spotted."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def store_payload(
    conn: psycopg.Connection,
    unit_id: str,
    source: str,
    run_id: int,
    received_at: datetime,
    request: str,
    payload: Any,
) -> int:
    row = conn.execute(
        "INSERT INTO raw_payload (unit_id, source, sync_run_id, received_at, request, payload,"
        " sha256) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING raw_payload_id",
        (unit_id, source, run_id, received_at, request, Jsonb(payload), payload_sha256(payload)),
    ).fetchone()
    assert row is not None
    return int(row[0])


def latest_payload(conn: psycopg.Connection, unit_id: str, source: str) -> StoredPayload | None:
    """The most recently received payload for a source, or None if there's none."""
    row = conn.execute(
        "SELECT raw_payload_id, received_at, request, payload FROM raw_payload"
        " WHERE unit_id = %s AND source = %s"
        " ORDER BY received_at DESC, raw_payload_id DESC LIMIT 1",
        (unit_id, source),
    ).fetchone()
    return None if row is None else StoredPayload(int(row[0]), row[1], row[2], row[3])


def payloads_covering(
    conn: psycopg.Connection, unit_id: str, source: str, date_from: date, date_to: date
) -> list[StoredPayload]:
    """Stored payloads whose dates overlap the range, oldest first.

    A payload's dates run from `date_from` to `through` if it has one (a follower count read
    on a later day), else to `date_to`.

    For sources that store one dated bundle per run (the Meta sources), so a rebuild can
    replay them in order and the latest payload wins for each day (R1.5).
    """
    rows = conn.execute(
        "SELECT raw_payload_id, received_at, request, payload FROM raw_payload"
        " WHERE unit_id = %s AND source = %s"
        " AND (payload->>'date_from')::date <= %s"
        " AND COALESCE(payload->>'through', payload->>'date_to')::date >= %s"
        " ORDER BY received_at, raw_payload_id",
        (unit_id, source, date_to, date_from),
    ).fetchall()
    return [StoredPayload(int(r[0]), r[1], r[2], r[3]) for r in rows]
