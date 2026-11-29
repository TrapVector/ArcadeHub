"""The tool result format and error line (docs/mcp-api.md, "Result format", rules 2-4).

Pure: callers pass in the rows, the freshness of each source used, the caveats that apply
and the free-text columns. Every tool builds its text through `format_result` (a write
tool through `format_confirmation`), and every tool error through `ToolCallError`, so the
shape can't drift between tools.
"""

import csv
import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

type Cell = str | int | Decimal | date | datetime | bool | None
type ErrorCode = Literal["bad_request", "not_allowed", "timeout", "unavailable", "refused_rule"]

ERROR_CODES: tuple[ErrorCode, ...] = (
    "bad_request",
    "not_allowed",
    "timeout",
    "unavailable",
    "refused_rule",
)
MAX_ROWS_LIMIT = 1000
DEFAULT_MAX_ROWS = 200  # spec R7.4
_PENNY = Decimal("0.01")


@dataclass(frozen=True)
class Freshness:
    """A source a result used, and its last successful sync (None: never)."""

    source: str
    last_success_at: datetime | None


class ToolCallError(Exception):
    """A tool error in the contract's shape: `error: <code>: <message>`."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code {code!r}")
        _check_one_line("error message", message)
        if not message:
            raise ValueError("error message is empty")
        super().__init__(f"error: {code}: {message}")
        self.code = code
        self.message = message

    @property
    def line(self) -> str:
        return str(self)


def format_timestamp(value: datetime) -> str:
    """ISO 8601 in UTC, to the second, with a Z: 2026-11-29T05:04:11Z."""
    if value.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_result(
    columns: Sequence[str],
    rows: Sequence[Sequence[Cell]],
    *,
    fresh: Iterable[Freshness],
    max_rows: int = DEFAULT_MAX_ROWS,
    caveats: Iterable[str] = (),
    untrusted: Iterable[str] = (),
    money: Iterable[str] = (),
    total_rows: int | None = None,
) -> str:
    """The full result text: the `#` lines in order, then the CSV header and rows.

    `rows` is the full result; anything past `max_rows` is cut and reported with
    `truncated=true` and `total_rows` (R7.4). A caller that fetched only the first rows
    passes the full count as `total_rows`. `money` names the GBP columns, which are
    written with two decimal places.
    """
    if not 1 <= max_rows <= MAX_ROWS_LIMIT:
        raise ValueError(f"max_rows must be 1-{MAX_ROWS_LIMIT}, got {max_rows}")
    if not columns:
        raise ValueError("a result needs at least one column")
    for name in columns:
        _check_one_line("column name", name)
    if len(set(columns)) != len(columns):
        raise ValueError("column names repeat")
    untrusted_set = _known_columns("untrusted", untrusted, columns)
    money_set = _known_columns("money", money, columns)
    for row in rows:
        if len(row) != len(columns):
            raise ValueError(f"row has {len(row)} cells, expected {len(columns)}")

    total = len(rows)
    if total_rows is not None:
        if total_rows < total:
            raise ValueError(f"total_rows {total_rows} is less than the {total} rows given")
        if total < min(total_rows, max_rows):
            raise ValueError("rows given stop short of max_rows but total_rows says there are more")
        total = total_rows
    shown = rows[:max_rows]
    truncated = total > max_rows

    header = f"# rows={len(shown)} truncated={'true' if truncated else 'false'}"
    if truncated:
        header += f" total_rows={total}"
    lines = [header, _fresh_line(fresh)]
    for caveat in caveats:
        _check_one_line("caveat", caveat)
        if not caveat:
            raise ValueError("caveat is empty")
        lines.append(f"# caveat: {caveat}")
    if untrusted_set:
        # In column order, so the line reads like the header.
        lines.append(f"# untrusted: {','.join(c for c in columns if c in untrusted_set)}")

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in shown:
        writer.writerow(
            _cell(value, money=name in money_set) for name, value in zip(columns, row, strict=True)
        )
    return "\n".join(lines) + "\n" + out.getvalue()


def format_confirmation(line: str) -> str:
    """A write tool's result: the `#` lines with no CSV rows, then one `ok: ` line.

    No source is used, so `fresh` is `none`; `rows=0` because there are no CSV data rows
    (rule 2; docs/decisions.md, task 4).
    """
    _check_one_line("confirmation", line)
    if not line.startswith("ok: "):
        raise ValueError("a confirmation starts with 'ok: '")
    return f"# rows=0 truncated=false\n{_fresh_line(())}\n{line}\n"


def _fresh_line(fresh: Iterable[Freshness]) -> str:
    seen: dict[str, datetime | None] = {}
    for item in fresh:
        _check_one_line("source", item.source)
        if item.source in seen and seen[item.source] != item.last_success_at:
            raise ValueError(f"source {item.source!r} given twice with different times")
        seen[item.source] = item.last_success_at
    if not seen:
        return "# fresh: none"
    parts = [
        f"{source}={'never' if at is None else format_timestamp(at)}" for source, at in seen.items()
    ]
    return "# fresh: " + "; ".join(parts)


def _cell(value: Cell, *, money: bool) -> str:
    if money:
        if value is None:
            return ""
        if not isinstance(value, Decimal):
            raise TypeError(f"money must be a Decimal, got {type(value).__name__}")
        return format(value.quantize(_PENNY, rounding=ROUND_HALF_UP), "f")
    match value:
        case None:
            return ""
        case bool():
            return "true" if value else "false"
        case datetime():
            return format_timestamp(value)
        case date():
            return value.isoformat()
        case Decimal():
            return format(value, "f")
        case int() | str():
            return str(value)
    raise TypeError(f"unsupported cell type {type(value).__name__}")


def _known_columns(what: str, names: Iterable[str], columns: Sequence[str]) -> set[str]:
    chosen = set(names)
    unknown = chosen - set(columns)
    if unknown:
        raise ValueError(f"{what} names columns not in the result: {sorted(unknown)}")
    return chosen


def _check_one_line(what: str, text: str) -> None:
    if "\n" in text or "\r" in text:
        raise ValueError(f"{what} must be one line")
