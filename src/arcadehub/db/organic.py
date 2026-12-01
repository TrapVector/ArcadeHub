"""Write organic days, account reach periods and accounts (spec R1.1, R4.1, R6.2).

A run replaces its whole date range for one account: the days and reach periods ending in
the range are deleted and the new ones inserted, in the run's transaction, so re-running a
range leaves its row counts unchanged (R1.1) and a day is written in full or not at all
(spec §7). Calendar rows are added for any date a row needs, never overwriting the bank
holiday flags (R6.2).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

import psycopg
from psycopg.types.json import Jsonb

from arcadehub.core.calendar import calendar_rows
from arcadehub.core.meta_insights import OrganicDay, ReachPeriod
from arcadehub.core.metric_mapping import MAPPING_VERSION, ORGANIC_COLUMNS
from arcadehub.db.calendar import ensure_calendar
from arcadehub.db.sync_log import RunCounts


@dataclass(frozen=True)
class Stored[T]:
    """A row with the raw payload it was derived from (R1.5)."""

    row: T
    raw_payload_id: int


def upsert_account(
    conn: psycopg.Connection,
    unit_id: str,
    source: str,
    account_id: str,
    name: str | None,
    time_zone: str,
    updated_at: datetime,
) -> None:
    """Record the account and its time zone (R2.2). A missing name keeps the stored one."""
    conn.execute(
        "INSERT INTO dim_account (unit_id, source, account_id, name, time_zone, updated_at)"
        " VALUES (%s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (source, account_id) DO UPDATE SET"
        " name = COALESCE(EXCLUDED.name, dim_account.name),"
        " time_zone = EXCLUDED.time_zone, updated_at = EXCLUDED.updated_at",
        (unit_id, source, account_id, name, time_zone, updated_at),
    )


def replace_organic(
    conn: psycopg.Connection,
    unit_id: str,
    source: str,
    account_id: str,
    date_from: date,
    date_to: date,
    days: Sequence[Stored[OrganicDay]],
    reach: Sequence[Stored[ReachPeriod]],
    run_id: int,
    *,
    carry_followers: int | None = None,
) -> RunCounts:
    """Replace the account's days and reach periods ending date_from..date_to.

    carry_followers: Instagram's follower count is read once a day, so re-pulling a window
    mustn't erase it. When set, a day whose new count is null keeps the stored one, and a
    day with a stored count but no new row keeps a row with just that count. Kept counts
    point at this raw payload ID, the run's own.
    """
    if date_from > date_to:
        raise ValueError("date_from is after date_to")
    outside = [d.row.date for d in days if not date_from <= d.row.date <= date_to]
    outside += [r.row.period_end for r in reach if not date_from <= r.row.period_end <= date_to]
    if outside:
        raise ValueError("a row falls outside the range being replaced")

    first = min([date_from, *(r.row.period_start for r in reach)])
    ensure_calendar(conn, calendar_rows(unit_id, first, date_to, {}))

    key = (unit_id, source, account_id, date_from, date_to)
    old_followers = {
        d: f
        for d, f in conn.execute(
            "DELETE FROM fact_organic_daily WHERE unit_id = %s AND source = %s"
            " AND account_id = %s AND date BETWEEN %s AND %s RETURNING date, followers",
            key,
        ).fetchall()
    }
    old_periods = {
        (s, e)
        for s, e in conn.execute(
            "DELETE FROM fact_reach_period WHERE unit_id = %s AND source = %s"
            " AND account_id = %s AND level = 'account' AND object_id = %s"
            " AND period_end BETWEEN %s AND %s RETURNING period_start, period_end",
            (unit_id, source, account_id, account_id, date_from, date_to),
        ).fetchall()
    }

    keep = carry_followers is not None
    rows = [(d.row, d.raw_payload_id) for d in days]
    if carry_followers is not None:
        written = {d.row.date for d in days}
        rows += [
            (_followers_only(d, f), carry_followers)
            for d, f in sorted(old_followers.items())
            if f is not None and d not in written
        ]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fact_organic_daily (unit_id, source, account_id, date, views,"
            " interactions, profile_visits, link_clicks, followers, follows, metrics_json,"
            " below_threshold, sync_run_id, raw_payload_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    unit_id,
                    source,
                    account_id,
                    row.date,
                    row.columns["views"],
                    row.columns["interactions"],
                    row.columns["profile_visits"],
                    row.columns["link_clicks"],
                    _followers(row, old_followers, keep),
                    row.columns["follows"],
                    Jsonb(row.metrics_json),
                    list(row.below_threshold),
                    run_id,
                    payload_id,
                )
                for row, payload_id in rows
            ],
        )
        cur.executemany(
            "INSERT INTO fact_reach_period (unit_id, source, account_id, level, object_id,"
            " period_start, period_end, reach, below_threshold, sync_run_id, raw_payload_id)"
            " VALUES (%s, %s, %s, 'account', %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    unit_id,
                    source,
                    account_id,
                    account_id,
                    r.row.period_start,
                    r.row.period_end,
                    r.row.reach,
                    list(r.row.below_threshold),
                    run_id,
                    r.raw_payload_id,
                )
                for r in reach
            ],
        )

    new_days = {row.date for row, _ in rows}
    new_periods = {(r.row.period_start, r.row.period_end) for r in reach}
    return RunCounts(
        inserted=len(new_days - old_followers.keys()) + len(new_periods - old_periods),
        updated=len(new_days & old_followers.keys()) + len(new_periods & old_periods),
        deleted=len(old_followers.keys() - new_days) + len(old_periods - new_periods),
    )


def _followers(day: OrganicDay, old: dict[date, int | None], keep: bool) -> int | None:
    new = day.columns["followers"]
    if new is None and keep:
        return old.get(day.date)
    return new


def _followers_only(day: date, followers: int) -> OrganicDay:
    columns: dict[str, int | None] = {c: None for c in ORGANIC_COLUMNS}
    columns["followers"] = followers
    return OrganicDay(day, columns, {"mapping_version": MAPPING_VERSION}, ())
