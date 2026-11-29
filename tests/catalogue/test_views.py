"""The catalogue's view definitions match docs/schema.md and the migrated database."""

import re

import psycopg
import pytest

from arcadehub.catalogue.caveats import ALL, FIXED_CAVEATS
from arcadehub.catalogue.views import VIEWS, VIEWS_BY_NAME, ColumnDef, untrusted_columns
from tests.db.test_schema_contract import (
    SCHEMA_DOC,
    _section,
    database_relations,
    documented_views,
)

DB_TYPE_ALIASES = {"timestamp with time zone": "timestamptz"}


def documented_meanings() -> dict[str, str]:
    """ "table.column" -> its Meaning cell in docs/schema.md's Tables section."""
    section = _section(SCHEMA_DOC.read_text(encoding="utf-8"), "\n## Tables\n", "\n## Views\n")
    meanings: dict[str, str] = {}
    for block in re.split(r"^### ", section, flags=re.MULTILINE)[1:]:
        heading, _, body = block.partition("\n")
        table = heading.strip().strip("`")
        for names, meaning in re.findall(
            r"^\| (.+?) \| .*? \| (?:yes|no) \| (.*?) \|$", body, flags=re.MULTILINE
        ):
            for col in re.findall(r"`(\w+)`", names):
                meanings[f"{table}.{col}"] = meaning
    return meanings


def normalize(meaning: str) -> str:
    """The doc's meaning as catalogue shows it: no backticks, U marker or bare rule numbers."""
    text = meaning.removeprefix("**U** ").replace("`", "")
    return re.sub(r" \((?:R\d+\.\d+(?:, )?)+\)", "", text)


def documented_untrusted() -> dict[str, set[str]]:
    section = _section(SCHEMA_DOC.read_text(encoding="utf-8"), "\n## Views\n", "\n## Roles\n")
    found: dict[str, set[str]] = {}
    for view, cols in re.findall(r"^\| `(v_\w+)` \| .*? \| (.+) \|$", section, flags=re.MULTILINE):
        found[view] = set(re.findall(r"`(\w+)` \*\*U\*\*", cols))
    return found


def _all_columns() -> list[tuple[str, ColumnDef]]:
    return [(v.name, c) for v in VIEWS for c in v.columns]


def test_every_documented_view_and_column_is_described_in_order() -> None:
    assert {v.name: [c.name for c in v.columns] for v in VIEWS} == documented_views()


def test_untrusted_columns_are_the_docs_u_columns() -> None:
    assert {v.name: set(untrusted_columns(v.name)) for v in VIEWS} == documented_untrusted()


def test_a_dropped_untrusted_flag_would_be_caught() -> None:
    # The failing example for the check above.
    described = {v.name: set(untrusted_columns(v.name)) for v in VIEWS}
    described["v_content"].discard("caption")
    assert described != documented_untrusted()


def test_definitions_copied_from_the_doc_match_it_word_for_word() -> None:
    meanings = documented_meanings()
    for view, col in _all_columns():
        if col.doc is not None:
            assert col.doc in meanings, f"{view}.{col.name}: no doc column {col.doc}"
            assert col.definition == normalize(meanings[col.doc]), f"{view}.{col.name}"


def test_normalize_keeps_words_and_drops_markup() -> None:
    assert normalize("**U** The caption (R7.6, R8.4). `x` stays.") == "The caption. x stays."
    assert normalize("Amount (R3.4: taken as ex-VAT)") == "Amount (R3.4: taken as ex-VAT)"


def test_definitions_are_one_plain_line() -> None:
    for view, col in _all_columns():
        d = col.definition
        for bad in ("\n", "`", "**"):
            assert bad not in d, f"{view}.{col.name}"
        assert d.endswith("."), f"{view}.{col.name}"


def test_money_columns_and_only_they_have_a_gbp_unit() -> None:
    for view, col in _all_columns():
        assert col.name.endswith("_gbp") == col.unit.startswith("GBP"), f"{view}.{col.name}"


def test_view_names_are_unique_v_names() -> None:
    assert len(VIEWS_BY_NAME) == len(VIEWS)
    assert all(name.startswith("v_") for name in VIEWS_BY_NAME)


def test_caveat_scopes_are_views_or_all() -> None:
    for caveat in FIXED_CAVEATS:
        assert caveat.scope == ALL or caveat.scope in VIEWS_BY_NAME, caveat
        assert "\n" not in caveat.text
        assert caveat.text.endswith(".")


def test_column_types_match_the_database(migrated_database_url: str) -> None:
    db = database_relations(migrated_database_url, "v")
    for view in VIEWS:
        actual = [(name, DB_TYPE_ALIASES.get(t, t)) for name, t, _ in db[view.name]]
        assert actual == [(c.name, c.type) for c in view.columns], view.name


def test_view_sources_are_real_and_cover_every_source(migrated_database_url: str) -> None:
    with psycopg.connect(migrated_database_url) as conn:
        sources = {r[0] for r in conn.execute("SELECT source FROM dim_source")}
    named = {s for v in VIEWS for s in v.sources}
    assert named == sources


@pytest.mark.parametrize("view", [v.name for v in VIEWS])
def test_every_view_has_a_grain(view: str) -> None:
    assert VIEWS_BY_NAME[view].grain
