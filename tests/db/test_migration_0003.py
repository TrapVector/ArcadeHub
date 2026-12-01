"""migrations/0003_beyonk_bookings.sql on a store that already holds takings (schema v1.2).

Rows imported before the migration get the booking reference and provider the imports now
record, so a re-import of the same file finds them unchanged.
"""

from datetime import UTC, datetime

import psycopg
from psycopg.types.json import Jsonb

from arcadehub.core.imports import booking_reference_in
from arcadehub.db.migrate import discover, migrate

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def _insert_taking(
    conn: psycopg.Connection, source: str, tid: str, item_name: str | None, extra: dict[str, str]
) -> None:
    run = conn.execute(
        "INSERT INTO sync_log (unit_id, source, run_kind, started_at, status)"
        " VALUES ('hemel', %s, 'import', %s, 'success') RETURNING sync_run_id",
        (source, NOW),
    ).fetchone()
    assert run is not None
    raw = conn.execute(
        "INSERT INTO raw_payload (unit_id, source, sync_run_id, received_at, request, payload,"
        " sha256) VALUES ('hemel', %s, %s, %s, 'synthetic', '[]', 'x') RETURNING raw_payload_id",
        (source, run[0], NOW),
    ).fetchone()
    assert raw is not None
    conn.execute(
        "INSERT INTO fact_takings (unit_id, source, transaction_id, kind, sold_at, business_date,"
        " item_name, amount_gross_gbp, extra_json, sync_run_id, raw_payload_id)"
        " VALUES ('hemel', %s, %s, 'sale', %s, '2026-11-30', %s, 10, %s, %s, %s)",
        (source, tid, NOW, item_name, Jsonb(extra), run[0], raw[0]),
    )


def test_existing_takings_get_their_booking_reference_and_provider(
    empty_database_url: str,
) -> None:
    files = discover()
    assert files[2].filename == "0003_beyonk_bookings.sql"
    with psycopg.connect(empty_database_url) as conn:
        migrate(conn, files[:2])
        conn.execute(
            "INSERT INTO dim_calendar VALUES ('hemel', '2026-11-30', 1, 'Mon', '2026-11-30',"
            " '2026-11-01', false, NULL)"
        )
        _insert_taking(conn, "beyonk", "ch_1", "[Beyonk] Synthetic Ticket (syn001)", {})
        _insert_taking(conn, "beyonk", "ch_2", "[Beyonk] No reference", {})
        _insert_taking(conn, "beyonk", "ch_3", None, {})
        _insert_taking(conn, "beyonk", "ch_4", "[Beyonk] Tabbed (\tsyn004 \t) ", {})
        _insert_taking(
            conn,
            "sumup",
            "S1",
            None,
            {"Booking Provider": "Synthetic Provider", "Booking Reference": "syn005"},
        )
        _insert_taking(conn, "sumup", "S2", None, {"Register": "Till 1"})
        conn.commit()

        migrate(conn, files)
        rows = conn.execute(
            "SELECT transaction_id, booking_reference, booking_provider FROM fact_takings"
            " ORDER BY transaction_id"
        ).fetchall()
    assert rows == [
        ("S1", "syn005", "Synthetic Provider"),
        ("S2", None, None),
        ("ch_1", "syn001", None),
        ("ch_2", None, None),
        ("ch_3", None, None),
        ("ch_4", "syn004", None),
    ]
    # The importer reads every one of these descriptions the same way.
    for description, reference in [
        ("[Beyonk] Synthetic Ticket (syn001)", "syn001"),
        ("[Beyonk] No reference", None),
        (None, None),
        ("[Beyonk] Tabbed (\tsyn004 \t) ", "syn004"),
    ]:
        assert booking_reference_in(description) == reference
