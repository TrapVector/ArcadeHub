"""Raw payload storage (spec R1.5): checksums and finding the latest payload."""

from datetime import UTC, datetime

import psycopg

from arcadehub.db.raw_payload import latest_payload, payload_sha256, store_payload
from arcadehub.db.sync_log import start_run

T1 = datetime(2026, 11, 29, 5, 0, tzinfo=UTC)
T2 = datetime(2026, 11, 30, 5, 0, tzinfo=UTC)


def test_checksum_ignores_key_order_but_not_values() -> None:
    assert payload_sha256({"a": 1, "b": [2, 3]}) == payload_sha256({"b": [2, 3], "a": 1})
    assert payload_sha256({"a": 1}) != payload_sha256({"a": 2})


def test_latest_payload_is_the_newest_for_that_source(db: psycopg.Connection) -> None:
    db.execute("SET ROLE arcadehub_ingest")
    assert latest_payload(db, "hemel", "bank_holidays") is None
    run = start_run(db, "hemel", "bank_holidays", "incremental", T1)
    store_payload(db, "hemel", "bank_holidays", run, T1, "GET old", {"n": 1})
    newest = store_payload(db, "hemel", "bank_holidays", run, T2, "GET new", {"n": 2})
    store_payload(db, "hemel", "meta_page", start_run(db, "hemel", "meta_page", "incremental", T2),
                  T2, "GET other", {"n": 3})  # fmt: skip
    found = latest_payload(db, "hemel", "bank_holidays")
    assert found is not None
    assert (found.raw_payload_id, found.received_at, found.request, found.payload) == (
        newest, T2, "GET new", {"n": 2},
    )  # fmt: skip
