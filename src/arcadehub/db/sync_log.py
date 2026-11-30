"""sync_log rows: one per sync run (spec R1.6), written as the ingest role."""

from dataclasses import dataclass
from datetime import date, datetime

import psycopg


@dataclass(frozen=True)
class RunCounts:
    inserted: int = 0
    updated: int = 0
    deleted: int = 0


def start_run(
    conn: psycopg.Connection, unit_id: str, source: str, run_kind: str, started_at: datetime
) -> int:
    row = conn.execute(
        "INSERT INTO sync_log (unit_id, source, run_kind, started_at, status)"
        " VALUES (%s, %s, %s, %s, 'running') RETURNING sync_run_id",
        (unit_id, source, run_kind, started_at),
    ).fetchone()
    assert row is not None
    return int(row[0])


def finish_success(
    conn: psycopg.Connection,
    run_id: int,
    finished_at: datetime,
    date_from: date | None,
    date_to: date | None,
    counts: RunCounts,
) -> None:
    conn.execute(
        "UPDATE sync_log SET status = 'success', finished_at = %s, date_from = %s,"
        " date_to = %s, rows_inserted = %s, rows_updated = %s, rows_deleted = %s"
        " WHERE sync_run_id = %s",
        (
            finished_at,
            date_from,
            date_to,
            counts.inserted,
            counts.updated,
            counts.deleted,
            run_id,
        ),
    )


def finish_failed(
    conn: psycopg.Connection,
    run_id: int,
    finished_at: datetime,
    date_from: date | None,
    date_to: date | None,
    error_type: str,
    error_summary: str,
) -> None:
    """Mark a run failed. Counts stay null: a failed run keeps none of its fact writes."""
    conn.execute(
        "UPDATE sync_log SET status = 'failed', finished_at = %s, date_from = %s,"
        " date_to = %s, error_type = %s, error_summary = %s WHERE sync_run_id = %s",
        (finished_at, date_from, date_to, error_type, error_summary, run_id),
    )
