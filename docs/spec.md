# Spec

ArcadeHub. Owner: Jeff. Status: agreed for M1 on 2026-11-29, after two review rounds. Questions still open are in §10, each with the task or milestone it blocks.

## 0. Public code, private data

The code and docs are public on purpose: the repo is a showcase of building with AI as both a business owner and a developer. The data is not.

- No real figures, exports, API responses, account IDs, Page or ad-account names, or credentials ever go in the repo, its issues, its PRs, commit messages, review comments or CI logs.
- Test fixtures are synthetic: shaped like real responses, never recorded from them.
- The MCP server's URL and bearer token are secrets. Anyone can read how the endpoint works, so the token is the only lock.

## 1. Overview

ArcadeHub is a private data source for Continue Arcades Hemel that Claude sessions can interrogate. Scheduled jobs pull marketing and sales data from every platform the business uses into one store, normalized into a shared schema. A remote MCP server exposes that store to Claude as a read-only custom connector.

There's no dashboard. Dashboards exist to answer questions, and Claude can answer the questions directly, and better, from the same data. The value is in joining things no single platform shows: ad spend and organic reach against bookings and till takings, by day, against school holidays and events.

How it differs from what's out there:
- Off-the-shelf connectors (Windsor.ai, Supermetrics, Adspirer) cost a subscription, keep the data on a third party, cover ads but not the till and booking systems, and give no control over the schema or the questions that can be asked.
- Each platform's own reporting is siloed, exports are click-heavy (Meta Insights is six separate exports), and some history disappears (Instagram account metrics are kept for 90 days only).

### This arcade

ArcadeHub is built first for this arcade and its circumstances, not as a general product. Continue Arcades Hemel opened to the public on 24 July 2026, after an opening party on the evening of 23 July, so takings and bookings start then. Its Facebook Page and Instagram account were created in spring 2026. The key goal is to see how social media and ads influence takings, to direct future investment. So designs keep what's useful for this arcade's real data and questions, and don't keep things that can never fill here just to stay general (Jeff, 2026-12-01).

A good experience: Jeff asks a business question in an ordinary Claude session ("What did each £ of Meta spend in October return in bookings?") and gets a correct answer, with its caveats, without exporting anything.

## 2. Users

- **Jeff**, the owner of Continue Arcades Hemel, working with Claude in claude.ai chat, Claude Code and scheduled sessions. Jeff is the only person who uses the connector.
- **Claude** is the direct consumer of the MCP tools. Tool names, descriptions and outputs are designed for a model reading them (see §5).
- **Not for:** other franchisees, staff, or the public. Sharing with the rest of the franchise is out of scope.

## 3. Goals and success

Optimizing for: useful, correct answers first. Showcase quality comes from doing the work properly (tests, decisions log, review tours), not from extra polish; the showcase README comes later (see roadmap).

| Goal | Measured by |
| :- | :- |
| Real business questions get correct answers without exporting anything | Jeff asks real questions in an ordinary Claude session; answers match each platform's own UI on spot checks |
| Data is fresh | No source's data is more than a day old, as reported by the `catalogue` tool's last-successful-sync line |
| History isn't lost | Instagram account metrics are kept beyond Meta's 90-day window: daily capture has no gaps after it starts |
| Cheap to run | Stays within free tiers for as long as possible. Up to about £10 a month is acceptable, but only for something actually needed. A Google Cloud budget alert is set from day one |

Non-goals:
- No dashboard or other UI.
- No write actions on any ad platform (no pausing campaigns, no changing budgets).
- No multi-franchisee accounts or sharing.
- No customer-level personal data: customer names and emails are dropped at ingest. Only counts, amounts and times are kept.

## 4. Core behavior

### Terms

- **Unit:** one arcade site. Today there's one, Continue Arcades Hemel. Every stored row carries a `unit_id`, so a second site would be a filter, not a migration.
- **Source:** one platform feed, such as `meta_page`, `instagram`, `meta_ads`, `beyonk`, `goodtill`, or `calendar`. Each source is one module behind one interface.
- **Business date:** the date in Europe/London that a fact belongs to. For marketing and organic data it's the platform's calendar day. Till sales and bookings use the calendar day they were paid on (R2.5).
- **Sync run:** one execution of one source's ingest, recorded in `sync_log`.
- **Trailing window:** the recent days each incremental run re-pulls, to pick up restated or late data. Default 28 days, set per source.
- **Raw payload:** an API response or import file exactly as received, minus personal data (R9.1), kept for re-derivation.
- **Fact:** a normalized row in a `fact_*` table. **View:** a curated `v_*` view, the only thing Claude can query.
- **Takings:** money taken, from the till (Good Till / SumUp POS Pro) and from bookings (Beyonk).

Rules are numbered R<section>.<n>. Each one becomes at least one named test.

### 4.1 Ingest

- **R1.1** Every ingest is idempotent. Re-running a source for a date range replaces those days' facts. Afterwards, each day's row count is the same as after a single run.
- **R1.2** Every incremental run re-pulls the source's trailing window. Restated values, such as late conversions, update the existing rows and never add new ones.
- **R1.3** Every source implements `backfill(date_from, date_to)` and `incremental()`. Adding or changing a source never changes another source's code.
- **R1.4** Backfills run in date chunks, each a separate job execution. If one chunk fails, the chunks that succeeded stay committed, and the failed chunk can be re-run alone.
- **R1.5** The raw payload is stored before normalization. Facts can be rebuilt from stored raw payloads without calling the API again.
- **R1.6** A failed source doesn't stop the others. Each run writes a `sync_log` row with the source, start and end time, date range covered, status, row counts and an error summary. The error summary contains no payload data.
- **R1.7** The incremental run for every API source is scheduled daily, so that no source's data is more than a day old (§3).
- **R1.8** Backfill depth: each API's maximum history, but never before 1 January 2026 (the Meta accounts started in spring 2026 and the arcade opened in July 2026, §1), plus older history imported from exports Jeff already has. (Start date added 2026-12-01, M1 task 8.)

### 4.2 Dates and time

- **R2.1** Facts are stored by business date in Europe/London. Timestamps are stored in UTC alongside it.
- **R2.2** The platform account's own time zone is recorded per account. If it isn't Europe/London, `catalogue` reports the mismatch as a caveat.
- **R2.3** Days when the clocks change have 23 or 25 hours. Sales in the repeated or skipped hour land on the correct business date.
- **R2.4** All "now" and "today" values come from an injectable clock, so tests can fix the date.
- **R2.5** A till sale or booking sale belongs to the Europe/London calendar date of `sold_at`, with no late-night cut-off, so a day's takings match the platform's own report for that day. A booking's `session_at` keeps its own date and time. `sold_at` keeps the exact time, so takings after midnight at a late event can still be counted with the night before by asking for it. (Changed 2026-11-30: the 04:00 cut-off agreed in O1 was dropped.)

### 4.3 Money

- **R3.1** Money is stored in GBP, as exact decimals, never floats.
- **R3.2** Every money column states its VAT treatment (net or gross) in its name or definition. Ad spend and net takings are never added to or compared with gross figures without the tool saying so.
- **R3.3** If a source reports a currency other than GBP, the run fails for that account with a clear error. Conversion is out of scope.
- **R3.4** SumUp's `Net` is ex-VAT and its `Total` is inc-VAT, so till takings have both. Beyonk's export gives what the customer paid (inc-VAT) and Beyonk's fees, but no ex-VAT amount: its `net_revenue` is after fees, not ex-VAT. So bookings have a gross amount and fees, and no net amount, and `catalogue` says to compare till and bookings on gross (O2, confirmed 2026-11-30).

### 4.4 Metrics

- **R4.1** Reach and frequency are stored per period exactly as the platform reports them, in `fact_reach_period`. They are never summed across days, periods or platforms. The `metrics` tool refuses to aggregate them, and says why. The one exception to where it's stored: a single post's or story's lifetime reach is kept with its metrics (`fact_content`, `fact_content_snapshot`), and is never added across items either.
- **R4.2** Platform metric names are mapped to ArcadeHub's names through a versioned mapping. For example, Meta renamed Impressions to Views (Nov 2025), and on 15 June 2026 removed the Facebook Page reach metrics (`page_impressions_unique` and others), replacing them with unique media viewers (`page_total_media_view_unique`); Instagram's `reach` is still current. Only current platform metrics are requested. (Example corrected 2026-12-01 from Meta's docs, M1 task 8.)
- **R4.3** A metric a platform doesn't provide for a row is stored as null, never zero.
- **R4.4** Known gaps are recorded as caveats that `catalogue` reports. Examples: Instagram metrics unavailable under 100 followers, no insights for media inside albums, conversions in the last N days may still change.
- **R4.5** Posts and reels get a daily metrics snapshot for their first 28 days after publishing, then only the latest metrics are kept up to date. Snapshots are never overwritten.
- **R4.6** Instagram stories: the API serves a story's insights for 24 hours only, and they can't be recovered later (verify against Meta's docs at build time). So stories are captured two ways: the `story_insights` webhook delivers final numbers at expiry, and a poll every 4 hours snapshots live stories as a backup. The webhook's numbers win when both exist. A story captured only by polling is marked as possibly short of final.
- **R4.7** Values Meta withholds for small counts (under 5, returned as an error or −1) are stored as null with a `below_threshold` flag, never as −1 or zero.

### 4.5 Takings and bookings

The export formats are contracts: `docs/beyonk-export-format.md` (Beyonk's transactions export), `docs/beyonk-bookings-export-format.md` (Beyonk's bookings export) and `docs/sumup-export-format.md` (the Sales and Sales Items sheets of SumUp's sales export, saved as CSV).

- **R5.1** In M1, takings and bookings arrive by CSV import of the existing Beyonk and SumUp exports, through a command-line import. The file formats are contracts, written from real exports in the M1 import task (O5).
- **R5.2** Importing the same file twice, or two files with overlapping dates, never creates duplicate sales or bookings. Each row is identified by the source's own transaction or order ID.
- **R5.3** A booking has two dates: `sold_at` (when it was bought) and `session_at` (when the visit is). Questions "by sale date" and "by session date" give distinct answers. A tool that groups bookings by date requires one of the two to be chosen. Beyonk's transactions export carries only the sale; session dates come from its bookings export (O18), and a charge or refund takes its booking's session date through the booking reference. A charge whose booking isn't imported yet has no session date, and `catalogue` says so.
- **R5.4** An import that contains invalid rows imports nothing, and lists the row numbers and reasons. It never reports a real value; it gives the row number and the column.
- **R5.5** (M2) A webhook replay or duplicate delivery never creates a duplicate sale or booking.
- **R5.6** Takings are always reported split by source (till, bookings). Any total across sources carries a caveat: a booking can be paid on Beyonk, at the till (as MISC or a party product, such as a deposit or balance), or partly on each, so its full value can be in either source or split across both. The O4 investigation found no payment counted in both: Beyonk's transactions export holds card charges only, and a booking paid at the till is in Beyonk as a booking with no charge. Bookings paid at the till are kept from Beyonk's bookings export, with their session date and reference, and the till's party note flag and booking reference are in the views, so a till payment can be matched to its booking (O19). (Caveat reworded 2026-11-30, M1 task 6a.)
- **R5.7** Refunds are imported from the exports as their own rows with negative amounts (O3). Totals are net of them. A refund reduces takings on the refund's own business date, not the original sale's. Where the export links a refund to its sale (Beyonk does), the original sale's date is kept too, so the other view is possible. Voided till sales aren't takings and aren't imported. Cancelled bookings are kept from the bookings export, marked cancelled; their refunds, if any, are in the transactions export (O18).
- **R5.8** An export is authoritative for the dates it was exported for, which the import is told (`--from`, `--to`): from 00:00 on the first date to midnight at the end of the last, UK time. Re-importing replaces those dates: rows missing from the newer file (for example voided sales) are removed, and the import reports how many. A row outside those dates fails the import, unless the import is told to trim (`--trim`), which drops such rows and says how many.
- **R5.9** An import can run on Jeff's machine or in a Claude session, through the same `hub import` command. In a session, the file is passed to the command as it is: the session doesn't open, read, print or summarize its contents, and never commits it. Export files are git-ignored everywhere outside `tests/fixtures/`, where only synthetic files live.
- **R5.10** Imports are run when Jeff needs them, not on a schedule. `catalogue` shows each import source's last import date and the latest business date it covers, and answers that reach past that date say the takings aren't in yet.

### 4.6 Calendar

- **R6.1** `dim_calendar` has one row per date, with day of week and England and Wales bank holiday flag and name (from GOV.UK's published list). The calendar view `v_calendar` adds the Hertfordshire school period (`term`, `half_term`, `holiday`, `inset`), worked out when read from the `school_periods` table (R8.2), so a new entry shows straight away.
- **R6.2** Every date that has a fact has a calendar row. A date with no school-period data is marked `unknown`, never assumed to be term.

### 4.7 MCP server

- **R7.1** Every request to the MCP endpoint without the correct bearer token gets HTTP 401 before any tool runs. The token is compared in constant time. Webhook endpoints (§5.4) can't carry the token, so instead every webhook request with a missing or invalid platform signature gets HTTP 401 before its body is processed.
- **R7.2** The server connects to the database with a role that can only `SELECT` from `v_*` views, with a statement timeout. The only exceptions are the two write tools in §4.8.
- **R7.3** Results are compact CSV text, with a header line giving the row count, a `truncated` flag and a freshness line (the last successful sync for each source used).
- **R7.4** Results are capped at 200 rows by default. A result over the cap says it was truncated and how many rows there were. It is never silently cut.
- **R7.5** Every response carries the caveats that apply to the data it used (R2.2, R4.1, R4.4).
- **R7.6** Free text from platforms (captions, ad names, campaign names, booking notes) is marked in results as untrusted user-generated text. Tool descriptions say so.
- **R7.7** `query` accepts a single read-only statement over `v_*` views. Anything else is rejected with a clear error: writes, DDL, multiple statements, or other schemas or tables.
- **R7.8** No tool writes to any ad platform or source system, ever.

### 4.8 Context write tools

Two narrow write tools let Claude record business context as Jeff mentions it. They are the only writes the MCP server can make.

- **R8.1** `add_annotation` inserts into the `annotations` table only (date range, note, created_at), through a database role that can insert there and nowhere else.
- **R8.2** `set_school_period` inserts into the `school_periods` table only (date range, period, source note, created_at), through a role that can insert there and nowhere else. Claude enters periods from Hertfordshire County Council's published term dates, and Jeff confirms them in the conversation before the call.
- **R8.3** Both tables are append-only. Nothing is updated or deleted, so history shows what changed and when. A school-period correction is a new entry that supersedes earlier ones for its dates (latest wins). Annotations all stand: a correction is a new note that says what it corrects, and every note reads back with its `created_at`.
- **R8.4** Notes are free text and are treated as untrusted text when read back (R7.6). They must not contain personal data; tool descriptions say so.
- **R8.5** Claude may call `add_annotation` as soon as Jeff states a fact, and then tells him in the same reply what it logged. `set_school_period` needs Jeff's confirmation first (R8.2).

### 4.9 Privacy

- **R9.1** Customer names, emails, phone numbers and other personal fields are dropped at ingest, before the raw payload is stored. Only counts, amounts, times and product or session identifiers are kept.
- **R9.2** Logs never contain payloads, figures or credentials: only source, counts, durations and error types.

### 4.10 Operations feedback

Failures in the system, and announced changes upstream, flow back into the work queue as GitHub issues. The repo is public, so issues follow §0.

- **R10.1** When a sync run fails, the job creates a GitHub issue labeled `sync-failure`, one per source and error type. A repeat failure comments on the open issue instead of opening another. The next successful run comments that it recovered; Jeff closes the issue.
- **R10.2** Issue text holds only the source, error type, business-date range, run ID and time. Never figures, payloads, account names or IDs, or credentials. A test proves that a failure carrying payload data produces a clean issue.
- **R10.3** If filing the issue itself fails, the sync run's own status is unchanged and the failure is still in `sync_log`. Separately, a Cloud Monitoring alert emails Jeff privately on any failed run.
- **R10.4** Monthly, a scheduled Claude Code session checks the changelogs and deprecation notices for every API and tool in use against what the repo uses (pinned versions, metric mapping). It files `upstream-change` issues with the deadline and affected code, and files nothing when nothing is relevant. Its prompt is kept in the repo. Set up at the end of M1.

## 5. Interfaces

### 5.1 MCP tools (Claude's interface)

Tool names, descriptions and outputs are part of the contract (`docs/mcp-api.md`). They are written for the model, and Jeff reviews them like copy.

| Tool | Milestone | Purpose |
| :- | :- | :- |
| `catalogue()` | M1 | Every view and column, with a definition, unit and grain. Date coverage and last successful sync per source. Current caveats. Claude calls it at the start of a session. |
| `metrics(measures[], dimensions[], date_from, date_to, grain, filters)` | M1 | The everyday path. Server-side aggregation, with platform unioning, money and reach rules applied by construction. |
| `query(sql, max_rows)` | M1 | Read-only SQL over `v_*` views, for questions nobody anticipated. |
| `content(platform, date_from, date_to, sort_by, limit)` | M1 | Top and bottom posts, reels and stories with their metrics and captions (captions marked untrusted). |
| `add_annotation(date_from, date_to, note)` | M1 | Logs business context such as events, price changes or new machines (R8.1). |
| `set_school_period(date_from, date_to, period, source_note)` | M1 | Records Hertfordshire school periods, including changes such as inset or snow days (R8.2). |

### 5.2 Command line (Jeff's interface, and the jobs')

One command, `hub`, run with `uv run hub …` locally or as the entry point of Cloud Run Jobs.

| Command | Purpose |
| :- | :- |
| `hub import beyonk <file.csv> --from <date> --to <date> [--trim]`<br>`hub import beyonk-bookings <file.csv> --from <date> --to <date> [--trim]`<br>`hub import sumup --sales <file.csv> --items <file.csv> --from <date> --to <date> [--trim]` | Import an export (R5.1–R5.10) by sending it to the service's `/import` endpoint with the import token. Prints rows imported, replaced and removed, and the date range; never prints figures. |
| `hub sync <source>` | Incremental run for one source (R1.2). |
| `hub backfill <source> <from> <to>` | Backfill, chunked (R1.4). |
| `hub rebuild <source> <from> <to>` | Re-derive facts from stored raw payloads (R1.5). |
| `hub migrate` | Apply database migrations. |

### 5.3 Scheduled jobs

Two Cloud Scheduler jobs (within the free allowance of three):
- Daily at 05:00 Europe/London, one Cloud Run Job execution with one independent task per API source, each running `hub sync <source>`. A failed task doesn't affect the others (R1.6).
- Every 4 hours, the Instagram stories poll (R4.6).

### 5.4 Webhooks

`POST` endpoints on the same service. In M1: Meta's `story_insights` webhook (R4.6), verified with the app secret signature. In M2: Beyonk and Good Till. They verify signatures where the platform signs them, and are idempotent (R5.5).

### 5.5 Import endpoint

`POST /import` on the same service accepts one export file and its source name. It requires its own import token (separate from the MCP token), so database credentials never leave Google Cloud. A request without a valid import token gets HTTP 401 before the body is read.

## 6. Data and state

Stored in Postgres (Neon), in one database:

| Table | Holds |
| :- | :- |
| `raw_*` | Raw payloads per source and run, minus personal data. Kept indefinitely. |
| `fact_marketing_daily` | Per day, per platform, account, campaign, ad group and ad: spend (GBP), impressions or views, clicks, link clicks, conversions, conversion value (GBP), plus `metrics_json` for platform-specific extras. |
| `fact_reach_period` | Reach and frequency per reported period (R4.1). |
| `fact_organic_daily` | Account-level organic metrics per day per platform. |
| `dim_content` | One row per post, reel or story: type, published_at, permalink, caption. |
| `fact_content` | Latest metrics per item, with `captured_at`. |
| `fact_content_snapshot` | Daily metric snapshots per item for its first 28 days (R4.5), and story captures with their method, webhook or poll (R4.6). |
| `fact_takings` | One row per till sale or booking payment: `sold_at`, net and gross amounts, fees (bookings), source transaction ID, booking reference. |
| `fact_takings_item` | One row per line of a till sale: product, category, quantity, VAT rate, net, VAT and gross amounts. |
| `fact_booking` | One row per Beyonk booking, from its bookings export: `sold_at`, `session_at`, cancelled, how it was made and paid, counts, and Beyonk's amounts. |
| `fact_booking_item` | One row per ticket type or add-on in a booking: name and quantity. |
| `dim_calendar` | R6.1. |
| `annotations`, `school_periods` | Append-only context (§4.8). |
| `sync_log` | R1.6. |
| `v_*` | Curated views, the only thing Claude can read. |

- History is kept indefinitely. Volume for one site is far below the free plan's storage.
- Nothing stored identifies a person (R9.1).
- If the database is unreachable, tools return a clear error saying so, never an empty result.

## 7. Errors and edge cases

- **Expired or revoked token at a source:** that source's run fails, `sync_log` and `catalogue` say so with the action Jeff needs to take, and other sources carry on.
- **Rate limits:** back off and retry within the run. If still limited, fail the chunk (R1.4) rather than store partial days.
- **Partial day from a source:** a day is either written in full or not at all.
- **Metric missing or renamed by a platform:** the run fails loudly for that metric rather than mapping it silently; the mapping is updated in a reviewed PR (R4.2).
- **Malformed CSV:** R5.4. A file whose columns don't match the contract is rejected before any row is read.
- **Empty results:** a tool returns zero rows with its freshness line, and says whether the source had data for the period at all.
- **`query` timeout:** a clear error suggesting a narrower date range or `metrics`.
- **Cold starts:** the first call after idle may take several seconds. That's acceptable.
- **Clock changes:** R2.3.

## 8. Non-functional requirements

- **Security:** bearer-token auth on every MCP request (R7.1). Source credentials live in Google Secret Manager. The connector URL and token are treated as secrets (§0). Secret scanning runs in the check command and CI.
- **Privacy:** §0, R9.1, R9.2. Logs stay private in Cloud Logging. Ingest never runs in public CI.
- **Performance:** warm tool calls answer within a few seconds for a year of data. Default result cap of 200 rows keeps Claude's context small.
- **Freshness:** §3, R1.7.
- **Cost:** within free tiers where possible; a budget alert in Google Cloud (§3).
- **Accessibility:** Not applicable: there's no UI.
- **Supported clients:** Claude custom connectors in claude.ai, Claude Code and scheduled sessions, over Streamable HTTP on public HTTPS.

## 9. Out of scope

| Item | Planned for |
| :- | :- |
| Good Till API and webhooks, Beyonk webhooks | M2 |
| Google Ads, ChatGPT Ads | M2 |
| Reddit Ads | M3 |
| Companion Claude skill, showcase README | M3 |
| Bulk export tool (D11) | Deferred until a real need appears |
| OAuth for the connector | Only if someone other than Jeff needs access |
| Dashboards, ad-platform writes, sharing with franchisees, customer-level data | Not planned |
| Currency conversion, weather history | Not planned |

## 10. Open questions

Numbered for good (O1, O2, …); numbers are never reused. Resolved questions are struck through with the date and where the answer went. Unresolved ones say which milestone they block.

- ~~**O1. Business day.**~~ Resolved 2026-11-29: the arcade sometimes trades after midnight at late events. Takings use a 04:00 cut-off (R2.5). Changed 2026-11-30 (M1 task 6): late events are rare, so the cut-off was dropped and takings use the calendar day (R2.5).
- ~~**O2. VAT and the "net" columns.**~~ Resolved 2026-11-29 for M1: net revenue is taken as ex-VAT (R3.4). Confirming it against the exports is part of the M1 import task. Confirmed 2026-11-30 from the export headers (M1 task 6): SumUp's `Net` is ex-VAT; Beyonk's `net_revenue` is after fees and inc-VAT, so bookings have no ex-VAT amount (R3.4). Checked 2026-11-30 on imported data (M1 task 6a): on every till sale and line, `Net` plus `VAT` equals `Total`, so `Net` is ex-VAT at the rate the till applied. Lines at 5% are the 2026 summer leisure VAT relief, all within the dates of Jeff's annotation for it. Bookings still have no ex-VAT amount, so R3.4's caveat stays.
- ~~**O3. Refunds and cancellations.**~~ Resolved 2026-11-30 (M1 task 6): refunds are their own rows with negative amounts in both exports. Beyonk marks them `type` `refund` and links them to the charge by `source_transaction_id`; SumUp notes them in `Order Notes`. SumUp's voided sales have `Order Status` `VOIDED`. Cancelled bookings aren't in Beyonk's transactions export (O18). R5.7. Checked 2026-11-30 on imported data (M1 task 6a), with R5.7 unchanged: every Beyonk refund links to its charge and carries the same booking reference in `description`; some refunds are partial; a refund's `gross_fees` is negative, and what that means (fees given back, or a sign convention) isn't confirmed. SumUp refunds have negative quantities on their lines and no link to the sale they refund.
- ~~**O4. Double counting.**~~ Resolved 2026-11-29 for M1: in-person Beyonk bookings are sometimes paid through the till as a custom MISC transaction. Staff are meant to write "Party" in a free-text field, but don't always, so it can't be relied on. Interim rule R5.6. How the booking appears in Beyonk is unknown: the M1 import task investigates on a sample period and proposes a detection rule (new question if needed). Investigated 2026-11-30 (M1 task 6a), on all imported till and Beyonk data: no MISC till sale matches the amount of a Beyonk charge; Beyonk's transactions export holds card charges only; a party booked in person and paid at the till is entered in Beyonk as a booking with no charge (Jeff). Party money also reaches the till as named products (deposit, balance, private hire), not only MISC. So no payment is counted in both, but one booking's value can be split across both sources. R5.6's caveat reworded; the detection rule is O19.
- ~~**O5. Row identity.**~~ Resolved 2026-11-29: Jeff believes each export has a unique ID column. The exact columns are recorded from real exports in the M1 import task, as a CSV contract doc (DRAFT until Jeff approves). Real rows never go in the repo.
- ~~**O6. Daily sync time.**~~ Resolved 2026-11-29: 05:00 Europe/London (§5.3).
- ~~**O7. Meta assets.**~~ Resolved 2026-11-29: one Facebook Page, one Instagram account, one ad account. The schema still keys by account (§6).
- ~~**O8. Content history.**~~ Resolved 2026-11-29: daily snapshots for 28 days after publishing, then latest only (R4.5).
- ~~**O9. Instagram stories.**~~ Resolved 2026-11-29: Jeff posts stories (often mirroring posts). Research (web search; Meta's developer site wasn't reachable from the M0 session) found API story insights last 24 hours only, so capture by webhook plus 4-hourly polling, in M1 (R4.6).
- ~~**O10. School terms source.**~~ Resolved 2026-11-29: Claude maintains them through a narrow write tool, not a committed file (R8.2). `add_annotation` moves to M1 with it (§4.8).
- **O11. Default trailing window.** Is 28 days right for Meta, or should it match the ad account's attribution setting? Blocks: the M1 Meta ads task (on its Ask first list).
- **O12. Bulk export tool (D11).** Deferred until a real need appears. Blocks: none yet.
- ~~**O13. Refund dating.**~~ Resolved 2026-11-29: a refund reduces takings on the refund's own date; the original sale date is kept too (R5.7).
- ~~**O14. Overlapping imports.**~~ Resolved 2026-11-29: the newer file wins for the whole days it covers (R5.8).
- ~~**O15. Where imports run.**~~ Resolved 2026-11-29: both on Jeff's machine and in a Claude session, through the same command; a session passes the file without reading it (R5.9). How the command reaches the database from each place is settled in stage 5.
- ~~**O16. Import cadence.**~~ Resolved 2026-11-29: when Jeff needs it; `catalogue` shows coverage instead of a staleness warning (R5.10).
- ~~**O17. Annotation confirmation.**~~ Resolved 2026-11-29: add, then say what was logged (R8.5).
- ~~**O18. Beyonk bookings export.**~~ Resolved 2026-12-01 (M1 task 6b): imported by `hub import beyonk-bookings` (`docs/beyonk-bookings-export-format.md`), one row per booking, linked to the transactions export by `booking_id`. Session dates (R5.3), cancellations (R5.7), tickets and add-ons are stored; bookings with no charge are kept. Was: Session dates (R5.3), cancelled bookings and Beyonk's line items aren't in its transactions export. They need Beyonk's bookings export, matched by booking reference and arranged by sale date (Jeff, 2026-11-30). In the transactions export, the booking reference is the bracketed code at the end of `description`, and a refund carries its charge's reference (M1 task 6a). Blocks: task 6b.
- ~~**O19. Matching till party payments to bookings.**~~ Resolved 2026-12-01 (M1 task 6b): `v_takings` shows `booking_provider`, `booking_reference` and `mentions_party`; `v_takings_items` shows `item_note_mentions_party`; `v_bookings` keeps bookings paid at the till (`paid_at_till`), with their session date and reference. Matching is done by querying; no rule joins till payments to bookings yet. Was: A booking can be paid partly at the till (R5.6, O4). To match them: show the till's "party" note flag (`item_note_mentions_party`) and SumUp's `Booking Provider` and `Booking Reference` in the views (today they're only in `extra_json`), and match till payments to Beyonk bookings by session date and reference, including bookings with no charge. Agreed 2026-11-30: part of task 6b. Blocks: task 6b.
- ~~**O20. "How did you hear about us?" answers.**~~ Resolved 2026-12-01 (Jeff, M1 task 6b): kept as `heard_about` on `v_bookings`, as a check on marketing conversions, limited to the question's options (Google, Local, Facebook, Instagram, Friend, TikTok; Beyonk's own labels mapped to these names, `docs/beyonk-bookings-export-format.md`) or `other`, so no free text is stored. Was: Beyonk's bookings export holds customers' answers to booking questions (`global_question_<n>`, `experience_question_<n>`), such as where they heard about the arcade. They're free text and may be personal, so the import drops them (R9.1). Keeping a cleaned answer to that one question, as a marketing channel, would need a rule for which answers are kept and how. Raised 2026-12-01 (M1 task 6b). Blocks: none.
- ~~**O21. Beyonk bookings' time zone.**~~ Resolved 2026-12-01 (M1 task 6b): checked on all imported bookings, July to November; every booking with a Beyonk charge was made within 5 minutes of its charge, in both summer and winter time, so the times are UK local time. Was: The bookings export's `when`, `start` and `finish` don't say their time zone. The import reads them as UK local time. Check after the first real import: a booking's `sold_at` should match its charge's `sold_at` (from the UTC transactions export) to within a few minutes, in both summer and winter time. Raised 2026-12-01 (M1 task 6b). Blocks: none.
