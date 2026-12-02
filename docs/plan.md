# M1 plan — Ask it about Meta and takings

Goal: Jeff can ask Claude real questions about Meta marketing (organic and paid) against till and booking takings, by day and by school period, and get correct answers without exporting anything.

Rules for every task: follow `CLAUDE.md` (definition of done, ask vs decide, review tour). One task = one session = one branch = one PR. Do tasks in order unless marked *(parallel ok)*. Branch names: `m1/<task-number>-<short-name>`. Model and effort match each task's complexity (`docs/workflow.md`); in practice that's Opus for most tasks here. Each task is built as a sequence of atomic commits, and its review tour follows that history (`docs/workflow.md`).

Status: all tasks are unblocked by the spec (agreed 2026-11-29). Account items each task needs are in `docs/before-you-start.md`. Contracts: `docs/mcp-api.md` (DRAFT, v1 in task 3), `docs/schema.md` (task 2), CSV formats (task 6). Migrations are numbered in order of merge; a task that adds one says so in **Touches**, and two tasks that both add one never run in parallel.

---

### 1. Scaffold and CI
**Depends on:** nothing. **Touches:** the whole repo (`pyproject.toml`, `uv.lock`, `Makefile`, `src/arcadehub/`, `tests/`, `.github/workflows/`, `scripts/`, `.gitignore`, `CLAUDE.md` commands).
- Python 3.12 project managed by uv, with the stack in `CLAUDE.md` only. Package `src/arcadehub/` with the folders named in the architecture rules (`core/`, `sources/`, `adapters/`, `server/`, `clock.py`), each with a placeholder module.
- ruff (lint and format), mypy `--strict` with the Pydantic plugin, pytest configured strictly. Lint rules enforce the architecture rules: banned imports in `core/` (network, database, `os.environ`, `datetime.now`), and no `datetime.now()` / `date.today()` outside `clock.py`. Prove each with a deliberately failing example (a test, or shown in the PR).
- A test Postgres fixture: each test run gets a fresh database on a local server at Neon's default major version (check it on neon.com).
- `make fmt`, `lint`, `types`, `test`, `e2e`, `secrets`, `check` as listed in `CLAUDE.md`. `make e2e` starts a placeholder FastMCP server (pinned version) on localhost and calls one placeholder tool through a real MCP client over HTTP.
- gitleaks (pinned) runs in `make secrets` and CI. `.gitignore` covers `.env`, `.venv`, build and test output, and `*.csv` / `*.xlsx` everywhere except `tests/fixtures/`.
- GitHub Actions workflow `check`: runs `make check` on every PR and on `main`, with a Postgres service container, and uploads the pytest report (JUnit XML) as an artifact. No secrets, no deploy.
- Setup script for the cloud environment (Postgres server, gitleaks, uv), run end to end in this session; then propose the `arcadehub` environment with it (`setup/cloud-environment.md`) for Jeff to approve. Update `scripts/cloud-install.sh` if needed.
- Agreed 2026-11-29: package name `arcadehub`, CLI name `hub`.
- **Done when:** the PR shows a green `check` run with the report artifact downloadable; each lint rule has a proven failing example; `make check` passes in a fresh cloud session on the `arcadehub` environment; Jeff has approved (or declined) the environment proposal.

### 2. Schema contract, migrations and calendar
**Depends on:** 1. **Touches:** `docs/schema.md` (new), `migrations/0001_*.sql`, `src/arcadehub/db/`, `src/arcadehub/core/calendar.py`, `src/arcadehub/sources/bank_holidays/` (parsing only), `tests/`.
- Write `docs/schema.md` (from `docs/contract-template.md`) as DRAFT: every table in spec §6 with columns, types, keys and grain, the three database roles (ingest; MCP read on `v_*` only; context insert-only), and the first `v_*` views. Money columns say net or gross (R3.2). Reach in its own table (R4.1). `unit_id` everywhere.
- `hub migrate` with a small migration runner (plain SQL files, applied once each, in order, recorded in a migrations table). Tests: applies from empty; is a no-op the second time; refuses an edited, already-applied file.
- `core/calendar.py`: business date rules (R2.1, R2.3, R2.5 with the 04:00 cut-off, DST days) and `dim_calendar` generation (R6.1, R6.2, `unknown` school period when no entry). Bank-holiday parsing of GOV.UK's published JSON format, tested against a synthetic fixture (the live fetch comes in task 7).
- Role tests: the MCP read role can't read a table, can't write anywhere; the context role can only insert into `annotations` and `school_periods`.
- **Ask first:** review `docs/schema.md` as a whole before the migration is written (it's a contract): table and column names Claude will see in `catalogue`, and what each money column means.
- **Done when:** Jeff approves `docs/schema.md` as v1; migrations apply cleanly to an empty database in CI; every rule in spec §4.2 and §4.6 has a named passing test; the role tests pass.

### 3. MCP server: auth and result format
**Depends on:** 2. **Touches:** `src/arcadehub/server/`, `src/arcadehub/core/results.py`, `tests/`.
- FastMCP server (pinned version; read its current docs first) on `/mcp`, Streamable HTTP. Bearer-token middleware: every request without the right token gets 401 before any tool code runs, compared in constant time (R7.1). Token read from an environment variable locally, Secret Manager in production (adapter).
- `core/results.py`: the result format in `docs/mcp-api.md` (rules 2–4): `#` lines, CSV, truncation with `total_rows`, freshness, caveats, `untrusted` columns. Errors per the contract (`bad_request`, `not_allowed`, `timeout`, `unavailable`). Pure, with unit tests.
- `make e2e`: starts the real server against the test database and drives it with an MCP client over HTTP: 401 without a token, 401 with a wrong one, and one trivial tool (for example `ping`) whose result uses the result format.
- **Ask first:** any change the session wants to make to `docs/mcp-api.md`'s result format or error codes.
- **Done when:** the end-to-end test passes in `make check`; contract rules 1–4 each have a passing and a failing test.

### 3a. MCP server: `catalogue` and `query`
**Depends on:** 3. **Touches:** `src/arcadehub/server/tools/`, `src/arcadehub/catalogue/`, `tests/`, `docs/mcp-api.md` (version only).
- `catalogue()` from the schema's view and column definitions plus `sync_log`, returning the three sections.
- `query(sql, max_rows)`: one read-only statement over `v_*` views, checked by a parser and enforced by the read role with a statement timeout (R7.7, contract rules 8–10). Tests for writes, DDL, multiple statements, other schemas, timeouts, an unreachable database.
- End-to-end, on a synthetic dataset: `catalogue`, a `query` that truncates, a refused write. The placeholder `ping` tool from task 3 is removed.
- Tool descriptions written for the model (spec §5.1).
- **Ask first:** the wording of both tool descriptions and their error messages (show the drafts in the first message).
- **Done when:** every validation rule in `docs/mcp-api.md` that applies to `catalogue` and `query` has a passing and a failing test; Jeff approves the tool descriptions and `docs/mcp-api.md` as v1 (if he's happy with the format in practice).

### 4. Context write tools *(parallel ok, alongside 5)*
**Depends on:** 3a. **Touches:** `src/arcadehub/server/tools/context.py`, `src/arcadehub/core/context.py`, `tests/`.
- `add_annotation` and `set_school_period` per `docs/mcp-api.md` and spec §4.8: insert-only through the context role; append-only with latest-wins for overlapping entries, reflected in `dim_calendar` and an annotations view; notes marked untrusted when read back (R8.4).
- Tool descriptions say: no personal data in notes; `set_school_period` only after Jeff confirms the dates (R8.2); `add_annotation` may be called straight away, then say what was logged (R8.5).
- **Ask first:** the wording of both tool descriptions.
- **Done when:** end-to-end tests add an annotation and a school period, read them back through `catalogue` or `query`, and supersede one; tests prove neither tool can update or delete; spec rules R8.1–R8.5 each have a named test.

### 5. Deploy to Google Cloud and connect Claude *(parallel ok, alongside 4)*
**Depends on:** 3a. **Touches:** `Dockerfile`, `.github/workflows/deploy.yml`, `docs/deploy.md` (new), `src/arcadehub/adapters/secrets.py`, `tests/`.
- Container for the service (and the job image, same image, different entry point). Cloud Run service with `--allow-unauthenticated` at the platform level, since the app checks the bearer token (prep doc §4).
- `docs/deploy.md`: the exact `gcloud` commands for Jeff to run in Cloud Shell (enable APIs; service accounts with least privilege; Workload Identity Federation for GitHub Actions; Secret Manager secrets `db-urls` and `mcp-token`; a Cloud Monitoring alert policy is added in task 7), each with a check step. Never any secret values.
- Deploy workflow: on merge to `main`, after `check` passes, build and deploy via Workload Identity Federation. It runs `hub migrate` against Neon as a Cloud Run Job execution (not in Actions, so nothing data-related reaches public logs).
- A test guards the deploy config: the workflow never echoes secrets, and the service config has the expected flags.
- Agreed 2026-11-29: Cloud Run in `europe-west2` (London), Neon in AWS Europe (London).
- **Ask first:** the Cloud Run service and job names; confirm Jeff has done the "before task 5" items.
- **Done when:** Jeff has run `docs/deploy.md`'s steps; a merge to `main` deploys automatically; in a new claude.ai chat with the connector added, `catalogue` returns a result and a request without the token gets 401; the budget alert exists.

### 6. Takings and bookings import
**Depends on:** 5. **Touches:** `docs/beyonk-export-format.md`, `docs/sumup-export-format.md` (new), `migrations/0002_*.sql` if needed, `src/arcadehub/sources/beyonk_csv/`, `src/arcadehub/sources/sumup_csv/`, `src/arcadehub/server/import_endpoint.py`, `src/arcadehub/cli/`, `tests/`, `setup/local-setup.md` (new).
- Jeff reads out the column headers of each export (names only, no rows). From those, write the two CSV contract docs from `docs/contract-template.md` (DRAFT, then v1 on approval), with synthetic fixtures in `tests/fixtures/`.
- `POST /import` (spec §5.5) with its own token; `hub import <beyonk|sumup> <file>` sends the file there. Validates the whole file before writing (R5.4); replaces whole business days it covers (R5.8); dedupes by the source's ID (R5.2); drops personal fields before storing the raw copy (R9.1); records `sold_at` (and `session_at` once a bookings export exists, 6b) with business dates by calendar day (R2.5, cut-off dropped 2026-11-30); refunds on their own date (R5.7). Prints counts and the date range, never figures.
- `catalogue` shows each import source's coverage (R5.10) and the caveats for R3.4 and R5.6.
- `setup/local-setup.md`: installing uv in WSL and running `hub import` locally with the import token in `.env`.
- **Ask first:** the column headers (names only) for both exports; confirm the `import-token` secret exists; whether Jeff wants sessions to run imports (then the credential step in `docs/before-you-start.md`).
- Agreed 2026-11-30: SumUp is imported as two CSVs saved from its xlsx (Sales, Sales Items), and till line items go in their own table; Beyonk money is stored gross with fees, with no ex-VAT amount (R3.4); the import names its date range and `--trim` drops rows outside it (R5.8); sessions can run imports. Details in `docs/decisions.md`.
- **Done when:** both contract docs are approved as v1; importing a synthetic file twice leaves every day's row count unchanged; an overlapping file removes a voided row and says so; a file with one bad row imports nothing and names the row and column; Jeff's first real import runs from WSL and `catalogue` shows its coverage.

### 6a. Import investigation: refunds, VAT and MISC payments
**Depends on:** 6. **Touches:** `docs/spec.md` (§4.5, §10), `src/arcadehub/sources/beyonk_csv/`, `src/arcadehub/sources/sumup_csv/` (only if a rule changes), `tests/`.
- On one real sample week already imported, investigate through the connector's `query` tool (in the session if the connector is available there, otherwise the session writes the queries and Jeff runs them in a claude.ai chat), never by reading the files: how refunds and cancellations appear (spec O3), whether net is ex-VAT (O2), and how MISC till payments for in-person bookings show up in Beyonk (O4). Report counts and patterns only. Propose spec changes as new open questions.
- If a finding changes an import rule (for example how refunds are signed), make the change with its tests, behind Jeff's approval of the spec change.
- **Ask first:** which week to use; for O4, whether Jeff can name a few known in-person party bookings in that week by date only (no customer details).
- **Done when:** findings on O2, O3 and O4 are recorded in the spec (resolved, or as new numbered questions); any changed rule has a named test; R3.4's caveat is removed if net is confirmed ex-VAT.

### 6b. Beyonk bookings export: session dates, cancellations and line items
**Depends on:** 6. **Touches:** `docs/beyonk-bookings-export-format.md` (new), `migrations/0003_*.sql` or later if needed, `src/arcadehub/sources/beyonk_csv/`, `docs/schema.md`, `tests/`.
- Beyonk's transactions export (task 6) has no session date, no cancelled bookings and no line items (spec O18). Its bookings export, arranged by sale date, has them, matched to transactions by booking reference.
- A contract doc for that export (DRAFT, then v1), synthetic fixtures, and `hub import beyonk-bookings`: fills `session_at` and `session_date` (R5.3), records cancellations, and adds Beyonk line items to `fact_takings_item`. Removes the "no session dates yet" caveat.
- Till party payments (spec O19, agreed 2026-11-30 in task 6a): show the till's `item_note_mentions_party` flag and SumUp's `Booking Provider` and `Booking Reference` in the views (`docs/schema.md`), and keep bookings paid at the till (no Beyonk charge) so they can be matched to till payments by session date and reference.
- **Ask first:** the export's column headers (names only); how cancellations show; how a booking paid at the till shows (no charge, a zero amount, a payment status); the view names and definitions for the till party flags (a contract change). Found in 6a: in the transactions export, the booking reference is the bracketed code at the end of `description`.
- Agreed 2026-12-01: one row per booking keyed by `booking_id`; cancellations in `cancelled`; till-paid bookings have `source` `external`; bookings stored apart from takings (`fact_booking`, `v_bookings`); the range is by sale date. Details in `docs/decisions.md`.
- **Done when:** the contract doc is approved as v1; "by session date" answers work on synthetic data; re-importing leaves row counts unchanged; Jeff's first real bookings import runs and `catalogue` shows its coverage.

### 7. Scheduled sync and failure reporting *(parallel ok, alongside 6)*
**Depends on:** 5. **Touches:** `src/arcadehub/sync/`, `src/arcadehub/sources/bank_holidays/`, `src/arcadehub/adapters/github_issues.py`, `migrations/0003_*.sql` if needed, `docs/deploy.md`, `tests/`.
- The source interface (`backfill`, `incremental`, R1.3), the sync runner (`hub sync`, `hub backfill` with date chunks, `hub rebuild`), raw payload storage (R1.5), trailing-window re-pulls (R1.2), idempotent writes (R1.1), and `sync_log` (R1.6).
- The GOV.UK bank-holidays source as the first real source (no credentials), feeding `dim_calendar`.
- One Cloud Run Job with one task per source, and the daily Cloud Scheduler job (05:00 Europe/London). Commands in `docs/deploy.md`. Agreed 2026-11-30: the 4-hourly stories scheduler moves to task 9, when it has something to run.
- Failure reporting (spec §4.10, R10.1–R10.3): sanitized `sync-failure` issues through a fine-grained token, deduped per source and error type, "recovered" comments; a Cloud Monitoring email alert on failed runs (steps in `docs/deploy.md`). A test feeds a failure carrying synthetic payload data and proves the issue text contains none of it.
- **Ask first:** the wording of the issue template; the `sync-failure` label; confirm the GitHub token secret exists. Answered 2026-11-30 (`docs/decisions.md`).
- **Done when:** the daily job runs in production and `catalogue` shows bank-holiday coverage; a forced failure (a test source behind a flag) opens one sanitized issue, a repeat adds a comment, recovery comments, and the email arrives; re-running a day leaves its row count unchanged.

### 8. Meta organic: Page and Instagram account insights
**Depends on:** 7. **Touches:** `src/arcadehub/sources/meta/` (shared client), `src/arcadehub/sources/meta_page/`, `src/arcadehub/sources/instagram/`, `src/arcadehub/core/metric_mapping.py`, `migrations/0004_*.sql` if needed, `tests/`.
- Read Meta's current docs first (Graph API version, Page and IG metrics after the June 2026 deprecations; renamed metrics). Thin httpx client with Pydantic models, retries and rate-limit backoff.
- Versioned metric mapping (R4.2); nulls for missing metrics (R4.3); `below_threshold` for withheld small values (R4.7); account time zone recorded (R2.2); caveats (R4.4).
- Daily account-level organic metrics into `fact_organic_daily`; backfill to the API's maximum (Instagram about 90 days, so this task matters for the history goal).
- Contract tests against synthetic fixtures shaped like current responses.
- **Ask first:** confirm the Meta app and system-user token are in Secret Manager; which organic metrics matter most to Jeff (the rest are kept in `metrics_json`). Answered 2026-12-01 (`docs/decisions.md`). The deploy workflow (`--tasks`, `meta-token`), `docs/deploy.md`, `docs/before-you-start.md` and the catalogue caveats are touched too (agreed 2026-12-01).
- **Done when:** backfill and the daily sync run in production for both sources; `catalogue` shows coverage and caveats; Jeff spot-checks one week's figures against Meta's own Insights; every rule touched has a named test.

### 9. Meta content and stories
**Depends on:** 8. **Touches:** `src/arcadehub/sources/meta_content/`, `src/arcadehub/server/webhooks/meta.py`, `migrations/0005_*.sql` if needed, `tests/`.
- Posts and reels for the Page and Instagram into `dim_content` and `fact_content`, with daily snapshots for 28 days after publishing (R4.5). Captions stored as untrusted text.
- Stories (R4.6): read Meta's current docs on story insights and the `story_insights` webhook first. Webhook endpoint with signature verification (R7.1) and idempotent writes; the 4-hourly poll of live stories as a backup; webhook numbers win; poll-only stories marked.
- The second Cloud Scheduler job, every 4 hours, for the stories poll (moved here from task 7, 2026-11-30), with its steps in `docs/deploy.md`.
- **Ask first:** confirm the webhook can be configured in the Meta app (Jeff does it, with the callback URL and verify token the session gives).
- **Done when:** a real story is captured by the webhook and appears in `fact_content_snapshot`; a synthetic replayed webhook doesn't duplicate; a post's first-week snapshots are visible through `query`; tests cover R4.5–R4.7.

### 10. Meta ads and reach *(parallel ok, alongside 9)*
**Depends on:** 8. **Touches:** `src/arcadehub/sources/meta_ads/`, `migrations/0006_*.sql` if needed, `tests/`.
- Marketing API insights at ad level into `fact_marketing_daily`; reach and frequency per reported period into `fact_reach_period` (R4.1); GBP check (R3.3); trailing-window re-pull for restated conversions (R1.2); backfill to the API's maximum.
- **Ask first:** the trailing window for Meta ads (spec O11: 28 days, or matched to the account's attribution setting); which conversion events count as "conversions".
- **Done when:** backfill and daily sync run in production; a re-pull that restates a conversion updates the row and doesn't add one (test); Jeff spot-checks a month's spend and conversions against Ads Manager.

### 11. `metrics` and `content` tools
**Depends on:** 6a, 9, 10. **Touches:** `src/arcadehub/server/tools/metrics.py`, `src/arcadehub/server/tools/content.py`, `src/arcadehub/core/metrics.py`, `migrations/0007_*.sql` (views) if needed, `docs/schema.md` (views, version bump), `tests/`.
- `metrics(...)` per `docs/mcp-api.md`: measures and dimensions from the views, grains, filters, `date_basis` for bookings (R5.3), refusing reach aggregation (R4.1), takings split by source with the cross-source caveat (R5.6), calendar dimensions (`dow`, `school_period`, bank holidays).
- `content(...)`: top and bottom posts, captions on the `untrusted` line.
- **Ask first:** the measure names and definitions (each is a metric definition, so Jeff approves it), for example `spend_gbp`, `takings_net_gbp`, `bookings_count`, `cost_per_link_click_gbp`; the tool descriptions. Raised 2026-12-02 (task 8): a `net_follows` measure (`follows` minus `metrics_json` `unfollows`, the same on Facebook and Instagram), so net follower growth needs no digging; look at measures thoroughly then.
- **Done when:** the three example questions from the brief ("What did each £ of Meta spend in October return in bookings?", "Which posts drove profile visits, and did those weeks book better?", "How do half-term weeks compare with term weeks, per channel?") each have an end-to-end test on synthetic data with a known answer; every remaining `docs/mcp-api.md` rule has a test.

### 12. Upstream-change watch and M1 exit readiness
**Depends on:** 11. **Touches:** `ops/upstream-watch.md` (new), `docs/sources.md` (new), `docs/decisions.md`.
- `docs/sources.md`: each source and tool in use, its pinned version or API version, its docs and changelog URLs, and known deprecation dates.
- `ops/upstream-watch.md`: the prompt for the monthly scheduled Claude Code session (R10.4): read each changelog in `docs/sources.md`, compare with the repo, file `upstream-change` issues with deadlines and affected code, file nothing when nothing is relevant, never put data in issues.
- Propose the scheduled task (monthly, fresh session, this repo, the `arcadehub` environment, with the changelog hosts added to its allowlist) for Jeff to approve. Run it once by hand.
- Prepare the exit check: a short checklist Jeff follows (five questions, spot checks, seven-day capture, cost), recorded in `docs/decisions.md` when done.
- **Ask first:** approval of the scheduled task and the `upstream-change` label.
- **Done when:** the scheduled task exists and its first run either filed sensible issues or reported nothing relevant; the exit-check checklist is in the PR.

---

## M1 exit check

- Jeff asks five real business questions in an ordinary Claude session, and each answer matches the platforms' own UIs on spot checks.
- Daily Instagram capture has run for seven consecutive days with no gaps in `sync_log`.
- Running cost for the month so far is within free tiers (Google Cloud billing report shows £0, or a few pence, and nothing unexpected).
- **Go/no-go for M2:** no-go if two or more of the five answers are wrong, or if Jeff would still rather export to check. Then fix the data model or tool design before adding sources. Record the results in `docs/decisions.md`.
