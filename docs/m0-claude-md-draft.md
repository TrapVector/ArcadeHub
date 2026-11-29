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
