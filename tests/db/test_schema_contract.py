"""docs/schema.md matches the migrated database (docs/schema.md validation rule 1)."""

import re
from dataclasses import dataclass
from pathlib import Path

import psycopg

SCHEMA_DOC = Path(__file__).parents[2] / "docs" / "schema.md"
TYPE_ALIASES = {"timestamptz": "timestamp with time zone"}


@dataclass(frozen=True)
class Column:
    type: str
    nullable: bool


def _section(doc: str, start: str, end: str) -> str:
    return doc[doc.index(start) : doc.index(end)]


def documented_tables() -> dict[str, dict[str, Column]]:
    """Each `### `table`` section under ## Tables, with its column rows."""
    section = _section(SCHEMA_DOC.read_text(encoding="utf-8"), "\n## Tables\n", "\n## Views\n")
    tables: dict[str, dict[str, Column]] = {}
    for block in re.split(r"^### ", section, flags=re.MULTILINE)[1:]:
        heading, _, body = block.partition("\n")
        name = re.fullmatch(r"`(\w+)`", heading.strip())
        assert name, f"table heading should be one `name`: {heading!r}"
        columns: dict[str, Column] = {}
        for cells in re.findall(r"^\| (.+?) \| (.*?) \| (yes|no) \|", body, flags=re.MULTILINE):
            names, type_, null = cells
            for col in re.findall(r"`(\w+)`", names):
                assert col not in columns, f"{name.group(1)}.{col} listed twice"
                columns[col] = Column(TYPE_ALIASES.get(type_, type_), null == "yes")
        tables[name.group(1)] = columns
    return tables


def documented_views() -> dict[str, list[str]]:
    section = _section(SCHEMA_DOC.read_text(encoding="utf-8"), "\n## Views\n", "\n## Roles\n")
    views: dict[str, list[str]] = {}
    for view, cols in re.findall(r"^\| `(v_\w+)` \| .*? \| (.+) \|$", section, flags=re.MULTILINE):
        views[view] = re.findall(r"`(\w+)`", re.sub(r"\([^)]*\)", "", cols))
    return views


def database_relations(url: str, relkind: str) -> dict[str, list[tuple[str, str, bool]]]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            """
            SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), NOT a.attnotnull
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
            WHERE n.nspname = 'public' AND c.relkind = %s
            ORDER BY c.relname, a.attnum
            """,
            (relkind,),
        ).fetchall()
    found: dict[str, list[tuple[str, str, bool]]] = {}
    for rel, col, type_, nullable in rows:
        found.setdefault(rel, []).append((col, type_, nullable))
    return found


def test_the_doc_lists_tables_and_views() -> None:
    # Guards the parser: if the doc's layout changes, this fails rather than passing empty.
    assert len(documented_tables()) >= 18
    assert len(documented_views()) >= 12
    assert all(documented_tables().values())


def test_rule_1_tables_match_the_doc(migrated_database_url: str) -> None:
    doc = documented_tables()
    db = database_relations(migrated_database_url, "r")
    assert set(db) == set(doc)
    for table, cols in db.items():
        actual = {name: Column(type_, nullable) for name, type_, nullable in cols}
        assert actual == doc[table], table


def test_rule_1_views_match_the_doc_in_order(migrated_database_url: str) -> None:
    doc = documented_views()
    db = database_relations(migrated_database_url, "v")
    assert set(db) == set(doc)
    for view, cols in db.items():
        assert [c[0] for c in cols] == doc[view], view


def test_rule_1_every_view_is_named_v_and_every_v_relation_is_a_view(
    migrated_database_url: str,
) -> None:
    assert all(v.startswith("v_") for v in database_relations(migrated_database_url, "v"))
    assert not any(t.startswith("v_") for t in database_relations(migrated_database_url, "r"))


def test_rule_1_a_drifted_type_would_be_caught(migrated_database_url: str) -> None:
    # The failing example: change one documented type and the comparison no longer matches.
    doc = documented_tables()["fact_content"]
    doc["reach"] = Column("integer", True)
    db = database_relations(migrated_database_url, "r")["fact_content"]
    assert {n: Column(t, nl) for n, t, nl in db} != doc
