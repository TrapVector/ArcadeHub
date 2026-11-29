"""Parse the contract's result text (docs/mcp-api.md) so tests can check its shape."""

import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

_ROWS = re.compile(r"^# rows=(\d+) truncated=(true|false)(?: total_rows=(\d+))?$")


@dataclass
class ParsedResult:
    rows: int
    truncated: bool
    total_rows: int | None
    fresh: str
    section: str | None = None
    caveats: list[str] = field(default_factory=list)
    untrusted: list[str] = field(default_factory=list)
    header: list[str] = field(default_factory=list)
    data: list[list[str]] = field(default_factory=list)


def parse_result(text: str, *, free_text: Iterable[str] = ()) -> ParsedResult:
    """Parse and check rules 2 and 3; raise AssertionError where the text breaks them.

    `free_text` names the result's platform or user free-text columns (schema.md **U**);
    each must be on the `untrusted` line (rule 4). Tool tests pass it.
    """
    lines = text.split("\n")
    first = _ROWS.match(lines[0])
    assert first, f"first line isn't '# rows=': {lines[0]!r}"
    assert lines[1].startswith("# fresh: "), f"second line isn't '# fresh:': {lines[1]!r}"
    i = 2
    section = None
    if lines[i].startswith("# section: "):  # catalogue's blocks only
        section = lines[i].removeprefix("# section: ")
        i += 1
    caveats: list[str] = []
    while lines[i].startswith("# caveat: "):
        caveats.append(lines[i].removeprefix("# caveat: "))
        i += 1
    untrusted: list[str] = []
    if lines[i].startswith("# untrusted: "):
        untrusted = lines[i].removeprefix("# untrusted: ").split(",")
        i += 1
    assert not lines[i].startswith("#"), f"unexpected '#' line: {lines[i]!r}"
    table = list(csv.reader(io.StringIO("\n".join(lines[i:]))))
    header, data = table[0], table[1:]
    missing = [c for c in free_text if c not in untrusted]
    assert not missing, f"free-text columns not on the untrusted line: {missing}"
    rows, truncated, total = int(first[1]), first[2] == "true", first[3]
    assert rows == len(data), f"rows={rows} but {len(data)} CSV data rows"
    if truncated:
        assert total is not None, "truncated=true without total_rows"
        assert int(total) > rows, "total_rows isn't more than rows"
    else:
        assert total is None, "total_rows present without truncation"
    return ParsedResult(
        rows=rows,
        truncated=truncated,
        total_rows=int(total) if total else None,
        fresh=lines[1].removeprefix("# fresh: "),
        section=section,
        caveats=caveats,
        untrusted=untrusted,
        header=header,
        data=data,
    )


def parse_catalogue(text: str) -> dict[str, ParsedResult]:
    """Split catalogue's text into its blocks (blank-line separated) and parse each."""
    blocks: dict[str, ParsedResult] = {}
    for block in re.split(r"\n\n(?=# rows=)", text):
        parsed = parse_result(block if block.endswith("\n") else block + "\n")
        assert parsed.section is not None, "a catalogue block without '# section:'"
        assert parsed.section not in blocks, f"section {parsed.section} twice"
        blocks[parsed.section] = parsed
    return blocks
