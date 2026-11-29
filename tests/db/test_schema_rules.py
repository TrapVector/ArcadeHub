"""Schema rules enforced by the database (docs/schema.md validation rules 3-6 and 10)."""

from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from arcadehub.core.calendar import SchoolPeriodEntry, calendar_rows, school_period_for

NOW = datetime(2026, 11, 29, 5, 0, tzinfo=UTC)


def add_calendar(db: psycopg.Connection, date_from: date, date_to: date) -> None:
    for r in calendar_rows("hemel", date_from, date_to, {}):
        db.execute(
            "INSERT INTO dim_calendar VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                r.unit_id,
                r.date,
                r.dow,
                r.dow_name,
                r.week_start,
                r.month_start,
                r.is_bank_holiday,
                r.bank_holiday_name,
            ),
        )


def add_run(db: psycopg.Connection, source: str) -> tuple[int, int]:
    run = db.execute(
        "INSERT INTO sync_log (unit_id, source, run_kind, started_at, status) "
        "VALUES ('hemel', %s, 'import', %s, 'running') RETURNING sync_run_id",
        (source, NOW),
    ).fetchone()
    assert run is not None
    raw = db.execute(
        "INSERT INTO raw_payload (unit_id, source, sync_run_id, received_at, request, payload, "
        "sha256) VALUES ('hemel', %s, %s, %s, 'synthetic.csv', '[]', 'x') "
        "RETURNING raw_payload_id",
        (source, run[0], NOW),
    ).fetchone()
    assert raw is not None
    return run[0], raw[0]


def insert_takings(db: psycopg.Connection, business_date: date) -> None:
    run, raw = add_run(db, "sumup")
    db.execute(
        "INSERT INTO fact_takings (unit_id, source, transaction_id, kind, sold_at, "
        "business_date, amount_net_gbp, sync_run_id, raw_payload_id) "
        "VALUES ('hemel', 'sumup', 'T-1', 'sale', %s, %s, 12.50, %s, %s)",
        (NOW, business_date, run, raw),
    )


# --- rule 3 (R6.2): a fact needs a calendar row ---------------------------------


def test_rule_3_a_fact_for_a_date_with_a_calendar_row_is_accepted(db: psycopg.Connection) -> None:
    add_calendar(db, date(2026, 11, 28), date(2026, 11, 28))
    insert_takings(db, date(2026, 11, 28))


def test_rule_3_a_fact_for_a_date_without_a_calendar_row_is_rejected(
    db: psycopg.Connection,
) -> None:
    with pytest.raises(psycopg.errors.ForeignKeyViolation, match="dim_calendar"):
        insert_takings(db, date(2026, 11, 28))


def test_rule_3_every_business_date_column_in_a_fact_is_tied_to_the_calendar(
    db: psycopg.Connection,
) -> None:
    # Every date column on a fact_* or dim_content table references dim_calendar.
    rows = db.execute(
        """
        SELECT c.table_name, c.column_name
        FROM information_schema.columns c
        WHERE c.table_schema = 'public' AND c.data_type = 'date'
          AND (c.table_name LIKE 'fact\\_%' OR c.table_name = 'dim_content')
          AND NOT EXISTS (
              SELECT 1
              FROM pg_constraint k
              JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = ANY (k.conkey)
              WHERE k.contype = 'f' AND k.confrelid = 'dim_calendar'::regclass
                AND k.conrelid = (quote_ident(c.table_name))::regclass
                AND a.attname = c.column_name
          )
        """
    ).fetchall()
    assert rows == []


# --- rule 4 (R3.1, R3.2): money -------------------------------------------------


def test_rule_4_money_columns_are_numeric_and_named_gbp(db: psycopg.Connection) -> None:
    rows = db.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'public'"
    ).fetchall()
    gbp = [(t, c, ty) for t, c, ty in rows if c.endswith("_gbp")]
    assert gbp, "expected some money columns"
    assert all(ty == "numeric" for _, _, ty in gbp), gbp
    assert not [r for r in rows if r[2] in ("real", "double precision", "money")]
    # Non-money numerics are a short, known list; a new one must be reviewed here.
    other = {(t, c) for t, c, ty in rows if ty == "numeric" and not c.endswith("_gbp")}
    allowed = {"conversions", "frequency"}
    assert {c for _, c in other} <= allowed, other


# --- rule 5: unit_id everywhere -------------------------------------------------


def test_rule_5_every_table_has_unit_id(db: psycopg.Connection) -> None:
    rows = db.execute(
        """
        SELECT t.table_name FROM information_schema.tables t
        WHERE t.table_schema = 'public' AND t.table_type IN ('BASE TABLE', 'VIEW')
          AND t.table_name NOT IN ('schema_migrations', 'dim_source', 'v_sources')
          AND NOT EXISTS (
              SELECT 1 FROM information_schema.columns c
              WHERE c.table_schema = 'public' AND c.table_name = t.table_name
                AND c.column_name = 'unit_id'
          )
        """
    ).fetchall()
    assert rows == []


# --- rule 6: value lists ----------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "column", "good", "bad"),
    [
        ("school_periods", "period", "half_term", "half-term"),
        ("sync_log", "status", "failed", "error"),
        ("sync_log", "run_kind", "backfill", "daily"),
    ],
)
def test_rule_6_columns_only_take_the_listed_values(
    db: psycopg.Connection, table: str, column: str, good: str, bad: str
) -> None:
    def insert(value: str) -> None:
        if table == "school_periods":
            db.execute(
                "INSERT INTO school_periods (unit_id, date_from, date_to, period, source_note) "
                "VALUES ('hemel', '2026-10-19', '2026-10-23', %s, 'synthetic')",
                (value,),
            )
        else:
            cols = {"status": "running", "run_kind": "import"} | {column: value}
            db.execute(
                "INSERT INTO sync_log (unit_id, source, run_kind, started_at, status) "
                "VALUES ('hemel', 'sumup', %s, %s, %s)",
                (cols["run_kind"], NOW, cols["status"]),
            )

    with db.transaction():
        insert(good)
    with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
        insert(bad)


def test_rule_6_every_listed_column_has_a_check(db: psycopg.Connection) -> None:
    listed = {
        ("school_periods", "period"),
        ("dim_content", "content_type"),
        ("fact_content_snapshot", "capture_method"),
        ("sync_log", "status"),
        ("sync_log", "run_kind"),
        ("fact_reach_period", "level"),
        ("fact_takings", "kind"),
        ("dim_source", "kind"),
    }
    checked = {
        (t, c)
        for t, c in db.execute(
            "SELECT table_name, column_name FROM information_schema.constraint_column_usage u "
            "JOIN information_schema.check_constraints k USING (constraint_name) "
            "WHERE u.table_schema = 'public'"
        ).fetchall()
    }
    assert listed <= checked, listed - checked


@pytest.mark.parametrize(
    ("note", "ok"), [("x", True), ("x" * 500, True), ("", False), ("x" * 501, False)]
)
def test_annotation_notes_are_1_to_500_characters(
    db: psycopg.Connection, note: str, ok: bool
) -> None:
    def insert() -> None:
        db.execute(
            "INSERT INTO annotations (unit_id, date_from, date_to, note) "
            "VALUES ('hemel', '2026-11-01', '2026-11-01', %s)",
            (note,),
        )

    if ok:
        insert()
    else:
        with pytest.raises(psycopg.errors.CheckViolation):
            insert()


# --- rule 10 (R6.2, R8.3): school periods in v_calendar ---------------------------


def add_period(db: psycopg.Connection, date_from: date, date_to: date, period: str) -> int:
    row = db.execute(
        "INSERT INTO school_periods (unit_id, date_from, date_to, period, source_note) "
        "VALUES ('hemel', %s, %s, %s, 'synthetic') RETURNING entry_id",
        (date_from, date_to, period),
    ).fetchone()
    assert row is not None
    return int(row[0])


def calendar_periods(db: psycopg.Connection) -> dict[date, str]:
    return dict(db.execute("SELECT date, school_period FROM v_calendar").fetchall())


def test_rule_10_a_date_with_no_entry_is_unknown(db: psycopg.Connection) -> None:
    add_calendar(db, date(2026, 8, 30), date(2026, 9, 3))
    add_period(db, date(2026, 9, 2), date(2026, 10, 23), "term")
    periods = calendar_periods(db)
    assert periods[date(2026, 9, 1)] == "unknown"
    assert periods[date(2026, 9, 2)] == "term"


def test_rule_10_v_calendar_agrees_with_core_on_overlapping_entries(
    db: psycopg.Connection,
) -> None:
    start, end = date(2026, 8, 24), date(2026, 11, 8)
    add_calendar(db, start, end)
    specs: list[tuple[date, date, str]] = [
        (date(2026, 9, 2), date(2026, 10, 23), "term"),
        (date(2026, 10, 24), date(2026, 11, 1), "half_term"),
        (date(2026, 9, 18), date(2026, 9, 18), "inset"),
        (date(2026, 10, 19), date(2026, 10, 25), "holiday"),  # overlaps term and half-term
        (date(2026, 11, 2), date(2026, 12, 18), "term"),
    ]
    entries = [
        SchoolPeriodEntry(add_period(db, f, t, p), f, t, p)  # type: ignore[arg-type]
        for f, t, p in specs
    ]
    periods = calendar_periods(db)
    day = start
    while day <= end:
        assert periods[day] == school_period_for(day, entries), day
        day += timedelta(days=1)
    assert periods[date(2026, 10, 20)] == "holiday"
    assert periods[date(2026, 10, 26)] == "half_term"


def test_rule_10_v_school_periods_marks_fully_covered_entries_superseded(
    db: psycopg.Connection,
) -> None:
    first = add_period(db, date(2026, 10, 19), date(2026, 10, 23), "term")
    partly = add_period(db, date(2026, 10, 26), date(2026, 10, 30), "term")
    add_period(db, date(2026, 10, 19), date(2026, 10, 27), "half_term")
    rows = db.execute("SELECT entry_id, superseded FROM v_school_periods").fetchall()
    superseded: dict[int, bool] = dict(rows)
    assert superseded[first] is True
    assert superseded[partly] is False
