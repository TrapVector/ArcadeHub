"""Source statuses and account time zones, read as the MCP read role through the views."""

from datetime import UTC, date, datetime

import psycopg
import pytest

from arcadehub.db.health import DatabaseUnavailableError
from arcadehub.db.reader import _end, read_only_session
from arcadehub.db.sources import account_zones, source_statuses

T0 = datetime(2026, 11, 1, 5, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def seeded(migrated_database_url: str) -> None:
    runs = [
        # source, run_kind, started_at offset (days), status, date range, error
        ("meta_ads", "backfill", 0, "success", ("2025-01-01", "2025-12-31"), None),
        ("meta_ads", "incremental", 1, "success", ("2026-10-01", "2026-10-28"), None),
        ("meta_ads", "incremental", 2, "failed", ("2026-10-02", "2026-10-29"), "rate_limited"),
        ("sumup", "import", 0, "success", ("2026-06-01", "2026-09-30"), None),
        ("instagram", "incremental", 0, "running", (None, None), None),
    ]
    with psycopg.connect(migrated_database_url) as conn:
        for source, kind, day, st, (d0, d1), err in runs:
            started = T0.replace(day=1 + day)
            conn.execute(
                "INSERT INTO sync_log (unit_id, source, run_kind, started_at, finished_at,"
                " date_from, date_to, status, error_type, error_summary)"
                " VALUES ('hemel', %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    source,
                    kind,
                    started,
                    None if st == "running" else started.replace(minute=10),
                    d0,
                    d1,
                    st,
                    err,
                    "Synthetic summary." if err else None,
                ),
            )
        conn.execute(
            "INSERT INTO dim_account (unit_id, source, account_id, name, time_zone, currency,"
            " updated_at) VALUES ('hemel', 'meta_ads', 'act_1', 'Synthetic', 'UTC', 'GBP', %s)",
            (T0,),
        )


def test_statuses_cover_every_source_with_successful_coverage_and_the_latest_status(
    seeded: None, reader_url: str
) -> None:
    with read_only_session(reader_url) as conn:
        statuses = {s.source: s for s in source_statuses(conn)}
    with psycopg.connect(reader_url) as conn:
        assert conn.execute("SELECT count(*) FROM v_sources").fetchone() == (len(statuses),)
    ads = statuses["meta_ads"]
    assert (ads.coverage_from, ads.coverage_to) == (date(2025, 1, 1), date(2026, 10, 28))
    assert ads.last_success_at == datetime(2026, 11, 2, 5, 10, tzinfo=UTC)
    assert (ads.last_status, ads.last_error_type) == ("failed", "rate_limited")
    assert ads.last_error_summary == "Synthetic summary."
    assert statuses["sumup"].kind == "import"
    assert statuses["sumup"].coverage_to == date(2026, 9, 30)
    assert statuses["instagram"].last_status == "running"
    assert statuses["instagram"].last_success_at is None
    beyonk = statuses["beyonk"]
    assert (beyonk.last_status, beyonk.coverage_to, beyonk.last_success_at) == (None, None, None)


def test_account_zones_are_read(seeded: None, reader_url: str) -> None:
    with read_only_session(reader_url) as conn:
        zones = account_zones(conn)
    assert [(z.source, z.account_id, z.time_zone) for z in zones] == [("meta_ads", "act_1", "UTC")]


def test_the_session_is_read_only_with_timeouts(reader_url: str) -> None:
    with read_only_session(reader_url, statement_timeout_s=2) as conn:
        assert conn.execute("SHOW transaction_read_only").fetchone() == ("on",)
        assert conn.execute("SHOW statement_timeout").fetchone() == ("2s",)
        assert conn.execute("SHOW transaction_timeout").fetchone() == ("7s",)


def test_the_default_statement_timeout_is_15_seconds(reader_url: str) -> None:
    with read_only_session(reader_url) as conn:
        assert conn.execute("SHOW statement_timeout").fetchone() == ("15s",)


def test_rule_10_an_unreachable_database_raises_unavailable() -> None:
    with (
        pytest.raises(DatabaseUnavailableError),
        read_only_session("host=127.0.0.1 port=1 dbname=x user=x", connect_timeout_s=2),
    ):
        pass


def test_a_cancelled_rollback_closes_the_connection_instead_of_masking_the_error(
    reader_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = psycopg.connect(reader_url)
    conn.execute("SELECT 1")

    def cancelled() -> None:
        raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")

    monkeypatch.setattr(conn, "rollback", cancelled)
    _end(conn)
    assert conn.closed
