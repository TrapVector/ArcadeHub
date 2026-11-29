"""The context writes as a context login role (spec R8.1-R8.3, contract rule 12).

Each write commits, so the tests share this module's database: each uses its own dates
and compares IDs relative to what it inserted.
"""

from collections.abc import Iterator
from datetime import date

import psycopg
import pytest

from arcadehub.core.calendar import calendar_rows
from arcadehub.core.context import Superseded
from arcadehub.db.calendar import write_calendar
from arcadehub.db.context import insert_annotation, insert_school_period, write_session
from arcadehub.db.health import DatabaseUnavailableError

D = date.fromisoformat


@pytest.fixture(scope="module", autouse=True)
def calendar(migrated_database_url: str) -> None:
    with psycopg.connect(migrated_database_url) as conn:
        write_calendar(conn, calendar_rows("hemel", D("2027-01-01"), D("2027-12-31"), {}))


@pytest.fixture
def owner(migrated_database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_database_url, autocommit=True) as conn:
        yield conn


def _row_counts(owner: psycopg.Connection) -> dict[str, int]:
    tables = [
        r[0]
        for r in owner.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"
        )
    ]
    counts = {}
    for table in tables:
        row = owner.execute(f'SELECT count(*) FROM "{table}"'.encode()).fetchone()
        assert row is not None
        counts[table] = int(row[0])
    return counts


def _changed(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    return {t: after[t] - before[t] for t in after if after[t] != before[t]}


def test_r8_1_add_annotation_inserts_one_annotation_and_nothing_else(
    context_url: str, owner: psycopg.Connection
) -> None:
    before = _row_counts(owner)
    with write_session(context_url) as conn:
        annotation_id = insert_annotation(
            conn, D("2027-03-06"), D("2027-03-07"), "Synthetic: new claw machine"
        )
    assert _changed(before, _row_counts(owner)) == {"annotations": 1}
    row = owner.execute(
        "SELECT unit_id, date_from, date_to, note, created_at IS NOT NULL"
        " FROM v_annotations WHERE annotation_id = %s",
        (annotation_id,),
    ).fetchone()
    assert row == ("hemel", D("2027-03-06"), D("2027-03-07"), "Synthetic: new claw machine", True)


def test_r8_2_set_school_period_inserts_one_entry_and_shows_in_the_calendar_straight_away(
    context_url: str, owner: psycopg.Connection
) -> None:
    before = _row_counts(owner)
    with write_session(context_url) as conn:
        entry_id, supersedes = insert_school_period(
            conn, D("2027-04-05"), D("2027-04-16"), "holiday", "Synthetic term dates"
        )
    assert supersedes == []
    assert _changed(before, _row_counts(owner)) == {"school_periods": 1}
    assert owner.execute(
        "SELECT period, source_note, superseded FROM v_school_periods WHERE entry_id = %s",
        (entry_id,),
    ).fetchone() == ("holiday", "Synthetic term dates", False)
    periods = owner.execute(
        "SELECT date, school_period FROM v_calendar"
        " WHERE date IN ('2027-04-04', '2027-04-05', '2027-04-16', '2027-04-17') ORDER BY 1"
    ).fetchall()
    assert [p for _, p in periods] == ["unknown", "holiday", "holiday", "unknown"]


def test_r8_3_a_correction_supersedes_and_keeps_the_old_entry(
    context_url: str, owner: psycopg.Connection
) -> None:
    with write_session(context_url) as conn:
        first, _ = insert_school_period(
            conn, D("2027-05-31"), D("2027-06-04"), "half_term", "Synthetic, first guess"
        )
        second, _ = insert_school_period(
            conn, D("2027-05-24"), D("2027-05-28"), "term", "Synthetic, partly covered next"
        )
    # The correction: half-term was a week earlier, and the first guess week is term.
    with write_session(context_url) as conn:
        third, supersedes = insert_school_period(
            conn, D("2027-05-26"), D("2027-06-04"), "term", "Synthetic, corrected"
        )
    assert supersedes == [
        Superseded(first, True, D("2027-05-31"), D("2027-06-04")),
        Superseded(second, False, D("2027-05-26"), D("2027-05-28")),
    ]
    # Every entry is still there, unchanged; the view agrees with the report.
    rows = owner.execute(
        "SELECT entry_id, period, source_note, superseded FROM v_school_periods"
        " WHERE entry_id IN (%s, %s, %s) ORDER BY 1",
        (first, second, third),
    ).fetchall()
    assert rows == [
        (first, "half_term", "Synthetic, first guess", True),
        (second, "term", "Synthetic, partly covered next", False),
        (third, "term", "Synthetic, corrected", False),
    ]
    latest = owner.execute(
        "SELECT school_period FROM v_calendar WHERE date = '2027-06-01'"
    ).fetchone()
    assert latest == ("term",)


def test_r8_3_overlapping_annotations_all_stand(
    context_url: str, owner: psycopg.Connection
) -> None:
    with write_session(context_url) as conn:
        a = insert_annotation(conn, D("2027-07-01"), D("2027-07-31"), "Synthetic: summer prices")
        b = insert_annotation(
            conn, D("2027-07-10"), D("2027-07-10"), "Synthetic: corrects the July note"
        )
    notes = owner.execute(
        "SELECT annotation_id FROM v_annotations WHERE annotation_id IN (%s, %s) ORDER BY 1",
        (a, b),
    ).fetchall()
    assert notes == [(a,), (b,)]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE annotations SET note = 'changed'",
        "DELETE FROM annotations",
        "UPDATE school_periods SET period = 'term'",
        "DELETE FROM school_periods",
        "TRUNCATE annotations, school_periods",
    ],
)
def test_rule12_the_write_session_cannot_update_or_delete(
    context_url: str, owner: psycopg.Connection, statement: str
) -> None:
    before = _row_counts(owner)
    with pytest.raises(psycopg.errors.InsufficientPrivilege), write_session(context_url) as conn:
        conn.execute(statement.encode())
    assert _row_counts(owner) == before


def test_a_failed_write_session_commits_nothing(
    context_url: str, owner: psycopg.Connection
) -> None:
    before = _row_counts(owner)

    def write_then_fail() -> None:
        with write_session(context_url) as conn:
            insert_annotation(conn, D("2027-08-01"), D("2027-08-01"), "Synthetic: never kept")
            raise RuntimeError("synthetic")

    with pytest.raises(RuntimeError):
        write_then_fail()
    assert _row_counts(owner) == before


def test_rule10_an_unreachable_database_is_unavailable() -> None:
    url = "host=127.0.0.1 port=1 dbname=x user=x connect_timeout=2"
    with pytest.raises(DatabaseUnavailableError), write_session(url):
        pass
