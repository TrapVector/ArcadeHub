"""Keys, unique rules and value lists in docs/schema.md (validation rule 6; R1.1, R4.6, R5.2).

The contract test checks columns only; these prove the grain each table promises.
"""

import re
from collections.abc import Callable
from datetime import UTC, date, datetime

import psycopg
import pytest

from arcadehub.core.calendar import calendar_rows
from arcadehub.db.calendar import write_calendar

NOW = datetime(2026, 11, 29, 5, 0, tzinfo=UTC)
LATER = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
DAY = date(2026, 11, 29)


@pytest.fixture
def ids(db: psycopg.Connection) -> tuple[int, int]:
    """A calendar day, accounts, one story and a run with a payload. Returns (run, raw)."""
    write_calendar(db, calendar_rows("hemel", DAY, DAY, {}))
    for source in ("instagram", "meta_ads"):
        db.execute(
            "INSERT INTO dim_account (unit_id, source, account_id, updated_at) "
            "VALUES ('hemel', %s, 'acct-1', %s)",
            (source, NOW),
        )
    db.execute(
        "INSERT INTO dim_content (unit_id, source, account_id, content_id, platform, "
        "content_type, published_at, published_date, updated_at) VALUES "
        "('hemel', 'instagram', 'acct-1', 'media-1', 'instagram', 'story', %s, %s, %s)",
        (NOW, DAY, NOW),
    )
    run = db.execute(
        "INSERT INTO sync_log (unit_id, source, run_kind, started_at, status) "
        "VALUES ('hemel', 'instagram', 'poll', %s, 'running') RETURNING sync_run_id",
        (NOW,),
    ).fetchone()
    assert run is not None
    raw = db.execute(
        "INSERT INTO raw_payload (unit_id, source, sync_run_id, received_at, request, payload, "
        "sha256) VALUES ('hemel', 'instagram', %s, %s, 'synthetic', '{}', 'x') "
        "RETURNING raw_payload_id",
        (run[0], NOW),
    ).fetchone()
    assert raw is not None
    return run[0], raw[0]


Insert = Callable[[], object]


def twice(db: psycopg.Connection, first: Insert, second: Insert) -> None:
    """The first insert succeeds; the second is refused as a duplicate."""
    first()
    with pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
        second()


def takings(db: psycopg.Connection, ids: tuple[int, int], txn: str, source: str) -> None:
    db.execute(
        "INSERT INTO fact_takings (unit_id, source, transaction_id, kind, sold_at, "
        "business_date, amount_net_gbp, sync_run_id, raw_payload_id) "
        "VALUES ('hemel', %s, %s, 'sale', %s, %s, 5.00, %s, %s)",
        (source, txn, NOW, DAY, *ids),
    )


def test_r5_2_a_transaction_id_is_stored_once_per_source(
    db: psycopg.Connection, ids: tuple[int, int]
) -> None:
    takings(db, ids, "T-1", "sumup")
    takings(db, ids, "T-1", "beyonk")  # the same ID from another source is a different row
    with pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
        takings(db, ids, "T-1", "sumup")


def marketing(db: psycopg.Connection, ids: tuple[int, int], ad_id: str | None) -> None:
    db.execute(
        "INSERT INTO fact_marketing_daily (unit_id, source, account_id, date, campaign_id, "
        "ad_group_id, ad_id, spend_gbp, sync_run_id, raw_payload_id) "
        "VALUES ('hemel', 'meta_ads', 'acct-1', %s, 'c-1', NULL, %s, 1.5, %s, %s)",
        (DAY, ad_id, *ids),
    )


def test_r1_1_one_marketing_row_per_grain_even_with_null_ids(
    db: psycopg.Connection, ids: tuple[int, int]
) -> None:
    marketing(db, ids, "ad-1")
    twice(db, lambda: marketing(db, ids, None), lambda: marketing(db, ids, None))


def snapshot(
    db: psycopg.Connection,
    ids: tuple[int, int],
    method: str,
    captured_at: datetime,
    is_final: bool,
) -> None:
    db.execute(
        "INSERT INTO fact_content_snapshot (unit_id, source, content_id, capture_method, "
        "captured_at, snapshot_date, is_final, sync_run_id, raw_payload_id) "
        "VALUES ('hemel', 'instagram', 'media-1', %s, %s, %s, %s, %s, %s)",
        (method, captured_at, DAY, is_final, *ids),
    )


def test_r4_5_one_daily_snapshot_per_item_per_day(
    db: psycopg.Connection, ids: tuple[int, int]
) -> None:
    twice(
        db,
        lambda: snapshot(db, ids, "daily", NOW, False),
        lambda: snapshot(db, ids, "daily", LATER, False),
    )


def test_r4_6_one_webhook_capture_per_story_but_many_polls(
    db: psycopg.Connection, ids: tuple[int, int]
) -> None:
    snapshot(db, ids, "poll", NOW, False)
    snapshot(db, ids, "poll", LATER, False)
    twice(
        db,
        lambda: snapshot(db, ids, "webhook", NOW, True),
        lambda: snapshot(db, ids, "webhook", LATER, True),
    )


@pytest.mark.parametrize(
    ("method", "is_final"), [("poll", True), ("webhook", False), ("daily", True)]
)
def test_r4_6_only_a_webhook_capture_is_final(
    db: psycopg.Connection, ids: tuple[int, int], method: str, is_final: bool
) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
        snapshot(db, ids, method, NOW, is_final)


# --- rule 6: each listed column takes exactly the listed values ---------------------

VALUE_LISTS = {
    ("school_periods", "period"): {"term", "half_term", "holiday", "inset"},
    ("dim_content", "content_type"): {"post", "reel", "story", "album"},
    ("dim_content", "platform"): {"facebook", "instagram"},
    ("fact_content_snapshot", "capture_method"): {"daily", "webhook", "poll"},
    ("sync_log", "status"): {"running", "success", "failed"},
    ("sync_log", "run_kind"): {"incremental", "backfill", "rebuild", "import", "webhook", "poll"},
    ("fact_reach_period", "level"): {"account", "campaign", "ad_group", "ad"},
    ("fact_takings", "kind"): {"sale", "refund"},
    ("fact_booking_item", "kind"): {"ticket", "addon"},
    ("dim_source", "kind"): {"api", "import", "webhook", "reference"},
}


@pytest.mark.parametrize(("table", "column"), sorted(VALUE_LISTS))
def test_rule_6_the_check_allows_exactly_the_listed_values(
    db: psycopg.Connection, table: str, column: str
) -> None:
    defs = db.execute(
        """
        SELECT pg_get_constraintdef(k.oid)
        FROM pg_constraint k
        JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = ANY (k.conkey)
        WHERE k.contype = 'c' AND k.conrelid = %s::regclass AND a.attname = %s
          AND cardinality(k.conkey) = 1
        """,
        (table, column),
    ).fetchall()
    assert len(defs) == 1, defs
    assert set(re.findall(r"'([^']*)'::text", defs[0][0])) == VALUE_LISTS[(table, column)]
