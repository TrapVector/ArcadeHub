# MCP tool interface

**Version:** v1 (agreed 2026-11-29, M1 task 3a).
**Owner:** Jeff. Changes need Jeff's approval and a version bump; Claude doesn't edit this doc without it.

## Purpose

This is the interface between ArcadeHub and Claude. The MCP server (spec §4.7) produces it, and Claude consumes it: in claude.ai chat, Claude Code, scheduled sessions, and later the companion skill. Tool names, parameters, output shape and description wording all count as part of the contract, because a model reads all of them. Field-level names for measures and dimensions come from the schema contract (`docs/schema.md`, written in M1), so this doc only fixes their shape.

## Where it lives

- Endpoint: `POST /mcp` on the ArcadeHub Cloud Run service, Streamable HTTP transport. The URL is a secret (spec §0) and never appears in the repo.
- Auth: header `Authorization: Bearer <token>`, set in Claude's custom-connector settings (spec R7.1).
- Webhooks live on other paths of the same service and aren't part of this contract.

## Result format

Every tool returns one text block in this shape:

```
# rows=<n> truncated=<true|false> [total_rows=<n>]
# fresh: <source>=<last successful sync, ISO 8601 UTC>; <source>=…
# caveat: <one caveat per line, only those that apply>
# untrusted: <comma-separated column names holding platform or user free text>
<CSV header line>
<CSV rows>
```

- The `#` lines always come first, in this order. `caveat` and `untrusted` lines are left out when none apply.
- The `fresh` line is always present. It reads `# fresh: none` when the result uses no source, and gives `<source>=never` for a source used that has no successful sync yet.
- The CSV follows RFC 4180, comma-separated, with a header. Dates are `YYYY-MM-DD`, timestamps are ISO 8601 UTC, money is a plain decimal with two places (GBP), and null is an empty field.
- `catalogue` and the write tools use the same `#` lines, followed by CSV or a one-line confirmation. Each `catalogue` section is a full block of this shape with one more line straight after `# fresh:`: `# section: <name>`.

Errors come back as an MCP tool error with one line: `error: <code>: <plain-words message and what to try instead>`. Codes: `bad_request`, `not_allowed`, `timeout`, `unavailable`, `refused_rule` (for example, aggregating reach).

## Tools

### `catalogue()`

Call first in every session. It returns three CSV sections, each separated by a blank line and starting with its own `#` lines (`# rows=`, `# fresh:`, then `# section: <name>`):

| Section | Columns |
| :- | :- |
| `views` | view, column, type, unit, grain, definition |
| `sources` | source, coverage_from, coverage_to, last_success_at, last_status, notes |
| `caveats` | scope, caveat |

### `metrics(measures, dimensions, date_from, date_to, grain, filters, date_basis, max_rows)`

| Parameter | Type | Required | Meaning |
| :- | :- | :- | :- |
| `measures` | list of string | yes | Names from `catalogue`, for example `spend_gbp`, `takings_net_gbp`, `link_clicks`. |
| `dimensions` | list of string | no | For example `date`, `platform`, `campaign`, `source`, `school_period`, `dow`. |
| `date_from`, `date_to` | date | yes | Inclusive range of business dates. |
| `grain` | `day`, `week`, `month`, `total` | no, default `day` | Weeks run Monday to Sunday. |
| `filters` | object of dimension → value or list | no | For example `{"platform": "meta"}`. |
| `date_basis` | `sold`, `session` | yes, whenever a booking measure is requested | Spec R5.3. |
| `max_rows` | int, 1–1000 | no, default 200 | Spec R7.4. |

### `query(sql, max_rows)`

| Parameter | Type | Required | Meaning |
| :- | :- | :- | :- |
| `sql` | string | yes | One `SELECT` (or `WITH … SELECT`) over `v_*` views only. |
| `max_rows` | int, 1–1000 | no, default 200 | |

### `content(platform, date_from, date_to, sort_by, limit, order)`

| Parameter | Type | Required | Meaning |
| :- | :- | :- | :- |
| `platform` | `facebook`, `instagram` | yes | |
| `date_from`, `date_to` | date | yes | By published date. |
| `sort_by` | a content measure from `catalogue` | no, default `views` | |
| `order` | `top`, `bottom` | no, default `top` | |
| `limit` | int, 1–50 | no, default 10 | |

The caption column is always listed on the `untrusted` line.

### `add_annotation(date_from, date_to, note)`

Inserts one annotation (spec R8.1, R8.3, R8.5). `note` is 1–500 characters and must hold no personal data. Returns `ok: annotation <id> recorded for <date_from>..<date_to>`.

### `set_school_period(date_from, date_to, period, source_note)`

Inserts one school-period entry (spec R8.2, R8.3). `period` is one of `term`, `half_term`, `holiday`, `inset`. `source_note` says where the dates came from, in up to 200 characters. Only call it after Jeff has confirmed the dates in the conversation. Returns `ok: …` as above, and says which earlier entries it supersedes.

## Validation rules

Each rule is numbered and gets a passing and a failing test.

1. A request without a valid bearer token gets HTTP 401, and no tool code runs.
2. Every successful result starts with the `# rows=` line, then `# fresh:`. `rows` equals the number of CSV data rows.
3. When the full result exceeds `max_rows`, `truncated=true` and `total_rows` is present. Otherwise `truncated=false` and `total_rows` is absent.
4. Every column holding platform or user free text is named on the `untrusted` line.
5. An unknown measure, dimension, view or parameter value gets `bad_request`, naming the bad value and pointing to `catalogue`.
6. Requesting reach or frequency at any grain other than the platform's own reported period, or summed across platforms, gets `refused_rule` (spec R4.1).
7. A booking measure without `date_basis` gets `bad_request` (spec R5.3).
8. A `query` that isn't a single read-only statement over `v_*` views gets `not_allowed` (spec R7.7). This is enforced by the database role as well as by a parser check.
9. A `query` that runs past the statement timeout gets `timeout`.
10. If the database is unreachable, the tool returns `unavailable`, never an empty result.
11. `date_from` after `date_to`, or a range over 3 years, gets `bad_request`.
12. The write tools can't update or delete. They reject a `note` over its length limit, and a `period` outside the list.

## Example

A synthetic example (not real figures):

```
# rows=2 truncated=false
# fresh: meta_ads=2026-11-29T05:04:11Z; sumup=2026-11-24T09:12:00Z
# caveat: meta_ads conversions for the last 7 days may still change
# caveat: sumup takings cover business dates up to 2026-11-23
date,platform,spend_gbp,link_clicks
2026-11-20,meta,12.50,48
2026-11-21,meta,9.80,37
```

## Versioning and migration

The server reports its contract version in the MCP server info (`arcadehub-tools/<version>`). Adding an optional parameter or a new tool is a minor change (v1.1), and Jeff approves it in the PR. Renaming or removing anything, or changing the result format, is a major version (v2), and the companion skill is updated in the same PR.

## Changelog

- DRAFT — 2026-11-29 — first draft, milestone 0.
- DRAFT — 2026-11-29 — `fresh` line: `none` and `never` added (Jeff, M1 task 3).
- DRAFT — 2026-11-29 — `catalogue` sections named by a `# section:` line after `# fresh:` (Jeff, M1 task 3a).
- v1 — 2026-11-29 — first agreed version (Jeff, [PR #7](https://github.com/TrapVector/ArcadeHub/pull/7)).
