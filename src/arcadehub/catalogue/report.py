"""The text `catalogue` returns, and the context a `query` result carries (pure).

docs/mcp-api.md: three sections, each a full result block with `# section: <name>` straight
after `# fresh:`.
"""

from collections.abc import Iterable, Sequence

from arcadehub.catalogue.caveats import (
    ALL,
    FIXED_CAVEATS,
    Caveat,
    account_time_zone,
    for_views,
    takings_coverage,
)
from arcadehub.catalogue.status import AccountZone, SourceStatus
from arcadehub.catalogue.views import VIEWS, VIEWS_BY_NAME
from arcadehub.core.results import MAX_ROWS_LIMIT, Cell, Freshness, format_result

NEVER = "never"


def all_caveats(statuses: Iterable[SourceStatus], zones: Iterable[AccountZone]) -> list[Caveat]:
    """The fixed caveats, then those worked out from the data (R2.2, R5.10)."""
    caveats = list(FIXED_CAVEATS)
    for s in statuses:
        if s.kind == "import":
            caveats += takings_coverage(s.source, s.coverage_to)
    for zone in zones:
        caveat = account_time_zone(zone.source, zone.account_id, zone.time_zone)
        if caveat is not None:
            caveats.append(caveat)
    return caveats


def catalogue_text(statuses: Sequence[SourceStatus], zones: Sequence[AccountZone]) -> str:
    views_rows: list[list[Cell]] = [
        [v.name, c.name, c.type, c.unit, v.grain, c.definition] for v in VIEWS for c in v.columns
    ]
    source_rows: list[list[Cell]] = [
        [
            s.source,
            s.coverage_from,
            s.coverage_to,
            s.last_success_at,
            s.last_status or NEVER,
            _notes(s),
        ]
        for s in statuses
    ]
    caveat_rows: list[list[Cell]] = [[c.scope, c.text] for c in all_caveats(statuses, zones)]
    blocks = [
        _section(
            "views",
            ["view", "column", "type", "unit", "grain", "definition"],
            views_rows,
            fresh=[],
        ),
        _section(
            "sources",
            ["source", "coverage_from", "coverage_to", "last_success_at", "last_status", "notes"],
            source_rows,
            fresh=[s.freshness for s in statuses],
        ),
        _section("caveats", ["scope", "caveat"], caveat_rows, fresh=[]),
    ]
    return "\n".join(blocks)


def query_context(
    views_used: Iterable[str],
    statuses: Sequence[SourceStatus],
    zones: Sequence[AccountZone],
) -> tuple[list[Freshness], list[str]]:
    """The freshness and caveats for a query result over `views_used` (R7.3, R7.5)."""
    used = set(views_used)
    wanted = {source for v in used for source in VIEWS_BY_NAME[v].sources}
    fresh = [s.freshness for s in statuses if s.source in wanted]
    # Caveats scoped "all" apply to any data a source wrote; v_sources, v_sync_runs and the
    # context views carry none of it.
    scopes = used | ({ALL} if wanted else set())
    return fresh, for_views(all_caveats(statuses, zones), scopes)


def _notes(status: SourceStatus) -> str:
    if status.last_status != "failed":
        return status.description
    note = f"{status.description} Last run failed ({status.last_error_type or 'unknown'})"
    return note + (f": {status.last_error_summary}" if status.last_error_summary else ".")


def _section(
    name: str, columns: list[str], rows: list[list[Cell]], *, fresh: list[Freshness]
) -> str:
    if len(rows) > MAX_ROWS_LIMIT:
        raise ValueError(f"the {name} section has more than {MAX_ROWS_LIMIT} rows")
    rows_line, fresh_line, rest = format_result(
        columns, rows, fresh=fresh, max_rows=MAX_ROWS_LIMIT
    ).split("\n", 2)
    return "\n".join([rows_line, fresh_line, f"# section: {name}", rest])
