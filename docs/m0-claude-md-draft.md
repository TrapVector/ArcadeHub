# Draft sections for the project CLAUDE.md

Milestone 0 working file. Stage 10 moves these into `CLAUDE.md` and deletes this file.

## Stack

This list is the allowed dependency list. Adding anything else needs Jeff's approval.

- **Python 3.12**, managed with **uv** (`pyproject.toml` plus `uv.lock`, committed).
- **FastMCP**, pinned to an exact version, over Streamable HTTP. Kept to a thin layer: each tool parses its arguments and calls a plain function in `src/arcadehub/` that has its own tests.
- **httpx** for every API client. Thin clients per source; no third-party platform SDKs except Google's `google-ads` (M2).
- **Pydantic v2** for every API response, webhook body, CSV row and tool argument.
- **psycopg 3** against **Postgres** (Neon Free in production). Plain SQL migration files in `migrations/`, applied by a small tested runner (`hub migrate`). No ORM.
- **argparse** (standard library) for the `hub` CLI.
- **pytest**, **ruff** (lint and format), **mypy --strict** with the Pydantic plugin, **gitleaks**.
- **make** as the command runner.
- **Google Cloud:** Cloud Run (one service: `/mcp`, `/import`, webhooks; plus one job), Cloud Scheduler (two jobs), Secret Manager, Cloud Logging, Cloud Monitoring (failure email alert). Deployed by GitHub Actions on merge to `main`, authenticated by Workload Identity Federation (no service-account keys).
- **Tests use a real Postgres** at Neon's major version: a service container in CI, installed by the setup script in cloud sessions. Never mocks of SQL.
- Arrives in M2: `google-ads`. Nothing else is planned.

## Commands

```
uv sync                      # install dependencies
make fmt                     # format (ruff format) and auto-fix lint
make lint                    # ruff check + ruff format --check
make types                   # mypy --strict
make test                    # pytest: unit, contract (synthetic fixtures) and database tests
make e2e                     # starts the MCP server locally and drives it with a real MCP client over HTTP
make secrets                 # gitleaks over the working tree and history
uv run hub --help            # the CLI (import, sync, backfill, rebuild, migrate)
make check                   # lint + types + test + e2e + secrets: the definition of done
```

## Rules from stage 5

- Any way a mistake can be made to fail in `make check` should be used: a test, a lint rule, a type, a validator. "Caught in review" is the last resort, not the plan.
- Before using a fast-moving API (FastMCP, Meta Graph and Marketing API, Google Ads), read its current docs for the pinned version. Don't rely on memory. If the docs host is unreachable, say so and stop.

## Architecture rules (draft)

- Pure logic lives in `src/arcadehub/core/`: normalization, metric mapping, business-date rules, money, result formatting. No network, database, environment or clock imports there; lint (ruff's banned-imports rule) enforces it. Every rule in `docs/spec.md` gets a unit test there or at the edge it belongs to.
- All "now" values come from `src/arcadehub/clock.py` (injectable). Nothing calls `datetime.now()` or `date.today()` elsewhere; lint enforces it.
- External services go through adapters in `src/arcadehub/sources/<source>/` (one module per source, implementing `backfill` and `incremental`) and `src/arcadehub/adapters/` (GitHub issues, secrets). Each has an interface, a real implementation and a fake for tests.
- The MCP layer (`src/arcadehub/server/`) only parses arguments and calls tested functions. No SQL or business rules in tool functions.
- The MCP server's database role can only `SELECT` from `v_*` views, plus insert into the two context tables (spec §4.8). Tests prove the role can't do more.
- Every ingest is idempotent, re-pulls its trailing window, and stores the raw payload (minus personal data) before normalizing (spec §4.1).
- Contract tests use synthetic fixtures in `tests/fixtures/`, shaped like real responses, never recorded from them.

## How each session works (additions to the template)

- Branch names: numbered plan tasks use `m<milestone>/<task-number>-<short-name>` from the latest `main` (standing permission from Jeff; don't ask). GitHub issues use `fix/<issue-number>-<short-name>`. Everything else uses the session's assigned branch.
- After opening the PR, subscribe to it, keep it green, and answer Jeff's review threads (`docs/workflow.md`).
- Build as a sequence of atomic commits, each passing `make check`, listed in the draft PR first (`docs/workflow.md`). Before handing over: one reflection pass, then the review tour, which follows the commit history (`docs/workflow.md`). Every comment Claude writes on GitHub starts with `🤖 Claude:`.
- Final message: what changed, the PR link, the `make check` summary lines, the review path with links to each tour comment, and anything Jeff needs to decide.

## Definition of done additions

- `make check` passes locally and in CI.
- New behavior has tests: unit tests for logic, a database test for anything that touches SQL, and the end-to-end MCP test for any new or changed tool.
- For output a person reads (CLI output, tool results), the PR description includes a synthetic sample.
- The reflection pass has run and the PR description summarizes it; the tour review is posted with numbered inline comments; every "For you" question is answered or logged as open.

## When to ask vs decide (project additions)

STOP AND ASK, in addition to the template's list:
- Any wording a model reads: MCP tool names, descriptions, parameters, result text and errors.
- Anything touching Google Cloud: new services, IAM roles, scheduler changes, or anything that could cost money.
- Metric definitions: how any measure is calculated, since it decides what answers mean.
- Creating or changing scheduled Claude tasks, GitHub labels, automations or issue templates.

## Never (project additions)

- Put real data anywhere public: no real figures, exports, API responses, account IDs, Page or ad-account names, or the connector URL in the repo, issues, PRs, commit messages, review comments or CI logs (spec §0).
- Open, read, print or summarize a real export file; pass it to `hub import` as it is (spec R5.9). Never commit one.
- Print or log an API response body, outside tests on synthetic fixtures.
- Run ingest or import in GitHub Actions (its logs are public).
- Call any ad-platform or source-system endpoint that writes (spec R7.8).
- Ask for secret values in chat. Say where they go (Secret Manager, GitHub secrets, environment settings) and that Jeff enters them.
