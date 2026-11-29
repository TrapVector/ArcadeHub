"""What catalogue and query report about sources, read through the v_* views only."""

import psycopg

from arcadehub.catalogue.status import AccountZone, SourceStatus

_SOURCES = """
SELECT s.source, s.platform, s.kind, s.description,
       ok.coverage_from, ok.coverage_to, ok.last_success_at,
       latest.status, latest.error_type, latest.error_summary
FROM v_sources s
LEFT JOIN LATERAL (
    SELECT min(r.date_from) AS coverage_from, max(r.date_to) AS coverage_to,
           max(r.finished_at) AS last_success_at
    FROM v_sync_runs r
    WHERE r.source = s.source AND r.status = 'success'
) ok ON true
LEFT JOIN LATERAL (
    SELECT r.status, r.error_type, r.error_summary
    FROM v_sync_runs r
    WHERE r.source = s.source
    ORDER BY r.started_at DESC, r.sync_run_id DESC
    LIMIT 1
) latest ON true
ORDER BY s.source
"""


def source_statuses(conn: psycopg.Connection) -> list[SourceStatus]:
    return [SourceStatus(*row) for row in conn.execute(_SOURCES).fetchall()]


def account_zones(conn: psycopg.Connection) -> list[AccountZone]:
    rows = conn.execute(
        "SELECT source, account_id, time_zone FROM v_accounts ORDER BY source, account_id"
    ).fetchall()
    return [AccountZone(*row) for row in rows]
