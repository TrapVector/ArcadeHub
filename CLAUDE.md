# CLAUDE.md

ArcadeHub: a private data source for Continue Arcades Hemel that Claude interrogates through a read-only MCP connector (plus two narrow context-write tools). Scheduled jobs pull marketing and sales data into one Postgres store. Owner: Jeff. Milestone 1 of 3; no UI, ever. The code and docs are public; the data never is.

Built for this arcade first (spec §1, "This arcade"): it opened on 24 July 2026, its Meta accounts started in spring 2026, and the point is to see how social media and ads drive takings. Design for its real data and questions; don't keep columns, metrics or features that can never fill here just to be general, and prefer what makes analysis easy over matching a platform's UI, as long as the platform's own figure can still be had (Jeff, 2026-12-01).

Read these before starting any task:
- `docs/spec.md`: what we're building and how it behaves (rules R1.1 onwards; §0 is the public-repo data rule)
- `docs/workflow.md`: how tasks are planned, built in atomic commits, reviewed (review tour) and run in parallel
- `docs/plan.md`: the current milestone's tasks and acceptance criteria
- `docs/decisions.md`: decisions already made; append yours here
- `docs/mcp-api.md`: the MCP tool interface contract (do not change without asking)
- `docs/schema.md`: the database schema and views contract, from M1 task 2 (do not change without asking)
- `docs/beyonk-export-format.md`, `docs/sumup-export-format.md`, `docs/beyonk-bookings-export-format.md`: CSV import contracts, from M1 tasks 6 and 6b (do not change without asking)
- `docs/research/data-hub-prep.md`: background research from before milestone 0. The spec wins where they differ.

## Stack

This list is the allowed dependency list. Adding anything else needs Jeff's approval.

- **Python 3.12**, managed with **uv** (`pyproject.toml` and `uv.lock`, both committed).
- **FastMCP**, pinned to an exact version, over Streamable HTTP. Kept to a thin layer over tested functions.
- **httpx** for every API client: thin clients per source. The only platform SDK is Google's `google-ads` (arrives in M2).
- **Pydantic v2** for every API response, webhook body, CSV row and tool argument.
- **pglast**, pinned to an exact version: Postgres's own parser, used only to check `query`'s SQL.
- **psycopg 3** against **Postgres** (Neon Free in production). Plain SQL migrations in `migrations/`, applied by `hub migrate`. No ORM.
- **argparse** (standard library) for the `hub` CLI.
- **pytest**, **ruff** (lint and format), **mypy --strict** with the Pydantic plugin, **gitleaks**, **make**.
- **PyYAML** (dev only, already locked through FastMCP): tests that read the GitHub Actions workflows.
- **Google Cloud:** one Cloud Run service (`/mcp`, `/import`, webhooks), two Cloud Run Jobs (`arcadehub-migrate`, and `arcadehub-sync` from M1 task 7), two Cloud Scheduler jobs, Artifact Registry (one Docker repository), Secret Manager, Cloud Logging, Cloud Monitoring. Region `europe-west2`. Deployed by GitHub Actions on merge to `main` via Workload Identity Federation (no keys).
- Tests use a real Postgres at Neon's major version (CI service container; the cloud environment's setup script). Never mocks of SQL.

## Commands

Created in M1 task 1:

```
uv sync                      # install dependencies
make fmt                     # format and auto-fix lint
make lint                    # ruff check + ruff format --check
make types                   # mypy --strict
make test                    # pytest: unit, contract (synthetic fixtures), lint-rule and database tests
make e2e                     # starts the MCP server locally and drives it with a real MCP client over HTTP
make secrets                 # gitleaks
uv run hub --help            # the CLI; subcommands arrive with their tasks: import, sync, backfill, rebuild, migrate
make check                   # lint + types + test + e2e + secrets: the definition of done
```

## Architecture rules

- Pure logic lives in `src/arcadehub/core/` (normalization, metric mapping, business dates, money, result formatting) with no network, database, environment or clock imports. Lint enforces it. Every rule in `docs/spec.md` gets a named test there or at the edge it belongs to.
- All "now" values come from `src/arcadehub/clock.py` (injectable). Nothing else calls `datetime.now()` or `date.today()`; lint enforces it.
- External services go through adapters: one module per source in `src/arcadehub/sources/<source>/` (implementing `backfill` and `incremental`), and `src/arcadehub/adapters/` for GitHub issues and secrets. Each has an interface, a real implementation and a fake for tests. Adding a source never changes another source's code.
- The MCP layer (`src/arcadehub/server/`) only parses arguments and calls tested functions. No SQL or business rules in tool functions.
- The MCP server's database role can only `SELECT` from `v_*` views, plus insert into `annotations` and `school_periods`. Tests prove it can't do more.
- Every ingest is idempotent, re-pulls its trailing window and stores the raw payload (minus personal data) before normalizing (spec §4.1).
- Contract tests use synthetic fixtures in `tests/fixtures/`, shaped like real responses, never recorded from them.
- Any way a mistake can be made to fail `make check` is used: a test, a lint rule, a type, a validator. Review is the last line, not the plan.
- Before using a fast-moving API (FastMCP, Meta Graph and Marketing API, Google Ads), read its current docs for the version in use. Don't rely on memory. If the docs host is unreachable, say so and stop.
- Setup steps Jeff runs (`docs/deploy.md`, Cloud Shell, consoles) allow for propagation delays: a newly created service account, IAM binding or enabled API can take a minute or two before it can be used. Never create something and use it in the same command block. End the block, say to wait, and say which next command is safe to re-run if it fails with "does not exist" or a permission error (never the create command). `tests/deploy/test_deploy_doc.py` enforces this for service accounts and APIs.

## How each session works

Work runs as one cloud session per task, started by Jeff with a prompt like "Do task N from docs/plan.md" or "Fix issue N".

- One task per session. When it's done, stop; don't start the next task.
- **Branch names (standing permission from Jeff; don't ask or double-check).** The session's start-up instructions name a branch like `claude/<random-words>` and say not to push anywhere else. For a numbered task from `docs/plan.md`, ignore that branch: branch from the latest `main` as `m<milestone>/<task-number>-<short-name>` (for example `m1/3a-catalogue-query`) and push there. For a GitHub issue, use `fix/<issue-number>-<short-name>`. For other work (spec reviews, doc changes), use the session's assigned branch as given.
- If the task's plan entry has an **Ask first** list, ask all of it at the start, in one batch, before building. Record the answers in `docs/decisions.md`.
- Build as a sequence of atomic commits, each passing `make check`, with the intended steps listed in the draft PR description first (`docs/workflow.md`). Commit and push at least every hour.
- Open one PR per task with the REST API (`gh api repos/TrapVector/ArcadeHub/pulls`; `gh pr` doesn't work here), using `.github/pull_request_template.md`, as a draft until `make check` passes.
- Before handing over: merge the latest `main` into the branch and re-run `make check`; run one reflection pass and post its report on the PR in full, with what happened to each finding; post the review tour, which follows the commit history (`docs/workflow.md`). Every comment Claude writes on GitHub starts with `🤖 Claude:`, because it posts under Jeff's account.
- After the PR is open, watch it: keep it green, and answer Jeff's review threads.
- Your final message: what changed, the PR link, the `make check` summary lines, the review path with links to each tour comment, and anything Jeff needs to decide.
- If something you need is unreachable (a docs host, a package, a secret, a tool), say exactly what's missing in your first message and stop. Don't substitute, mock or work around it.
- When Jeff corrects you, and the correction applies beyond this task, add it to the relevant section of this file in the same PR.

## Definition of done (every task)

1. `make check` passes, locally and in CI, at every commit.
2. New behavior has tests: unit tests for logic, a database test for anything that touches SQL, and the end-to-end MCP test for any new or changed tool. Each spec rule touched has a named test that would fail if the rule broke.
3. For output a person or model reads (CLI output, tool results), the PR description includes a synthetic sample.
4. The reflection pass has run and the PR description summarizes it; the tour review is posted; every "For you" question is answered or logged as open.
- `docs/decisions.md` updated with any judgment calls made.
- Work committed on a branch named as above, PR opened from the template.

## When to ask vs decide

STOP AND ASK (in the session, before proceeding) about:
- Product rules and behavior, and anything in `docs/spec.md` that is ambiguous or missing
- Any change to a contract doc
- Any wording a model or person reads: MCP tool names, descriptions, parameters, result text and errors; CLI output; issue templates
- Metric definitions: how any measure is calculated
- Adding a dependency not listed in the stack above
- Anything touching Google Cloud: new services, IAM roles, scheduler changes, or anything that could cost money
- Creating or changing scheduled Claude tasks, GitHub labels, automations or issue templates
- Anything involving accounts, money, ads or personal data

DECIDE AND LOG (in `docs/decisions.md`, then continue) for:
- Internal code structure, naming, refactors
- Test approach, tooling config
- Implementation details the spec leaves open that nobody sees

Never: merge to `main`, force-push, rewrite history on `main`, edit a contract doc without approval, disable or skip a test to make the build pass, change CI configuration without asking (creating it in task 1 is fine), create accounts on any external service, ask for secret values in chat (say where they go and that Jeff enters them), put secrets in the repo. Also never:
- put real data anywhere public: no real figures, exports, API responses, account IDs, Page or ad-account names, or the connector URL in the repo, issues, PRs, commit messages, review comments or CI logs (spec §0);
- publish the business's own mistakes or compliance slips that data work turns up (for example a till product set up at the wrong VAT rate). Tell Jeff in the session and record the finding generally (Jeff, 2026-11-30);
- open, read, print or summarize a real export file: pass it to `hub import` as it is, and never commit one (spec R5.9);
- print or log an API response body, outside tests on synthetic fixtures;
- run ingest or import in GitHub Actions (its logs are public);
- call any ad-platform or source-system endpoint that writes (spec R7.8).

## Owned content

None in the repo. Jeff's export files never enter it. School periods and annotations live in the database, written only through their tools (spec §4.8).

## Writing

US English. Plain, short sentences. Keep Jeff's domain words (takings, till, half-term, term). Model-facing and user-facing wording is agreed with Jeff and recorded in the PR or `docs/decisions.md` with the date.
