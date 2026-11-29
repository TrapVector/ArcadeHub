# Data hub: prep for milestone 0

Prepared by Claude, 28 Nov 2026, for Jeff. Public repo: this doc holds no business figures.

This is input to milestone 0, not the spec. It collects what the M0 interview will need: the sources and their access rules, hosting and stack options with a recommendation, how the MCP interface should work for Claude, the gotchas that should become spec rules, and the decisions only Jeff can make (§10). Facts about third-party APIs were checked on 28 Nov 2026. Items marked *check in M0* weren't verified and should be confirmed against current docs.

## 1. Recommendation in one paragraph

Python throughout (Jeff's professional language), on Google Cloud, with Neon Postgres:
- **MCP server:** one Cloud Run service running FastMCP over Streamable HTTP, also receiving webhooks.
- **Ingestion:** Cloud Run Jobs on a Cloud Scheduler timetable.
- **Database:** Postgres on Neon's free plan.

The Google Cloud project is needed anyway for Google Ads API access, so everything except the database lives in one place, and logs stay private (which matters with a public repo). Milestone 1 covers Meta (organic and ads), takings via CSV import, a calendar table and the MCP server with three or four tools. Google Ads, ChatGPT Ads, the Good Till API and Beyonk webhooks come in M2 (Google's API approval is the long pole). Reddit comes in M3, once its ads are running.

## 2. Sources

| Source | Access route | Auth | Notes | Milestone |
| :- | :- | :- | :- | :- |
| Facebook Page insights | Graph API `/{page-id}/insights` | Meta app plus a Business Manager **system user** token (long-lived; built for server-to-server use on assets the business owns) | Permissions `read_insights`, `pages_read_engagement`. Several Page metrics were deprecated in June 2026, and Impressions→Views and Reach→Viewers were renamed. Use the current metric list only. | M1 |
| Instagram insights | Graph API, IG user and media `/insights` | Same app and token (Facebook Login for Business route) | **Account metrics are kept for 90 days only**, so start daily capture early. Some metrics are unavailable under 100 followers. Insights aren't available for media inside albums. Standard Access is enough for accounts the business owns, which is all this project needs. | M1 |
| Meta ads (FB + IG) | Marketing API Insights | Same token, `ads_read` | Conversions get restated after the fact (attribution windows), so re-pull a trailing window daily. | M1 |
| Takings: Good Till / SumUp POS Pro | REST API (`apidoc.thegoodtill.com`) plus webhooks (`sale.complete`) | Store API credentials; some endpoints need a Vendor-Id from SumUp POS support | API is available to all SumUp POS stores. Fallback: the existing export (date col B, net col O). | M1 via CSV, M2 via API |
| Bookings: Beyonk | Native webhooks (order fulfilled, booking checked in); direct API is gated via their partnerships team | Webhook signing secret *(check in M0)* | Two dates per booking: sale time and session date. Fallback: the existing export (timestamp col B, net col O). | M1 via CSV, M2 via webhooks |
| Google Ads | Google Ads API, REST `googleAds:searchStream` with GAQL | Google Cloud project with Basic access, OAuth refresh token | Developer tokens were sunset on 9 Sep 2026; access levels now sit on the Cloud project, and Basic/Standard need brand verification. Reviews have been slow. Basic allows 15,000 operations a day, which is plenty. Use Google's official Python client library. | M2 |
| Reddit Ads | Ads API v3 (`ads-api.reddit.com/api/v3`), `POST ad_accounts/{id}/reports` | Developer app in Reddit Business Manager (business admin with a verified account), OAuth refresh token, `adsread` scope | Being investigated; will run soon. | M3 |
| ChatGPT Ads | OpenAI Advertiser API (`api.ads.openai.com/v1`) | Advertiser API key from Ads Manager → Settings (separate from the model API key) | Aggregate reporting only; no prompt-level data, by design. Reach/frequency metrics added 25 Nov 2026. Running now. | M2 |
| Calendar | Built in | None | Day of week, UK bank holidays, Hertfordshire school terms (maintained file). Optional later: weather history. | M1 |

## 3. Architecture

```
 Sources ──► Ingest jobs (Cloud Run Jobs on Cloud Scheduler, one module per source)
                │   fetch → store raw payload → normalise → upsert (idempotent)
                ▼
          Postgres (Neon)
            raw_*        untouched API responses, kept for re-derivation
            fact_*       normalised daily facts (shared schema)
            dim_*        calendar, accounts, campaigns, posts
            v_*          curated views Claude queries
            sync_log     per-source runs, coverage, errors
                ▲
 Webhooks ──────┘ (Beyonk, Good Till, M2)
                │
          MCP server (Cloud Run, FastMCP, /mcp, read-only DB role)
                │
          Claude custom connector (claude.ai, Claude Code, scheduled sessions)
```

Rules that follow from this:

- Every ingest is **idempotent**: re-running a day replaces that day, never duplicates it.
- Each run re-pulls a **trailing window** (default 28 days, per source) to pick up restated conversions and late data.
- **Raw payloads are kept**, so metric renames or mapping bugs can be fixed by re-deriving, not re-fetching (some history can't be re-fetched).
- Each source is a module behind one interface (`backfill(from, to)`, `incremental()`), so adding a source never touches the others.
- **Backfills** are split into date chunks run as separate job executions, so one failure doesn't restart the lot.

## 4. Hosting and stack options

Revised 29 Nov 2026: Jeff works professionally in Python, not TypeScript, which flips the earlier Cloudflare/TypeScript recommendation.

| | A. Google Cloud + Neon (recommended) | B. Fly.io or Render + Neon | C. Cloudflare Workers + D1 |
| :- | :- | :- | :- |
| MCP server | Cloud Run service, FastMCP, Streamable HTTP | Small always-on or scale-to-zero container, FastMCP | Worker (TypeScript; Python Workers are less mature) |
| Ingest | Cloud Run Jobs + Cloud Scheduler | GitHub Actions cron, or the platform's cron | Cron Triggers |
| Store | Neon Postgres | Neon Postgres | D1 (SQLite) |
| Logs | Private (Cloud Logging) | Private on the platform; **public** if ingest runs in Actions on a public repo | Private |
| Language fit | Python | Python | TypeScript |
| Extra benefit | Same Cloud project as Google Ads API access | Simplest deploys | First-class MCP tooling, but the wrong language |

**Why A:**
- Google publishes a tutorial for deploying a FastMCP server to Cloud Run over Streamable HTTP, so it's a supported path rather than a hack.
- Neon's Free plan includes 1 GB storage and 100 CU-hours per project, with scale-to-zero after 5 minutes and no credit card. One site's data is far below that.
- One Google Cloud project holds the Ads API access, the services, the scheduler, the secrets (Secret Manager) and the logs.

**Watch-outs:**
- **Connector auth.** Google's tutorial deploys with `--no-allow-unauthenticated` (Google IAM). Claude's connector can't present Google credentials, so the service must allow unauthenticated traffic at the Cloud Run level and check the bearer token in the app. Every request without the token gets a 401 before any tool runs.
- **Ingest in GitHub Actions is tempting** (free on public repos), but its logs are public. A stray print of an API response would publish data. Keep ingest on Cloud Run Jobs.
- **Cold starts.** Both Cloud Run and Neon scale to zero, so the first query after idle is slower. That's fine for this use.

Stack under A (proposal for M0 stage 5):
- Python 3.12+, managed with `uv`
- FastMCP for the server; `httpx` for API clients; Pydantic for every API response, webhook body and CSV row
- `psycopg` with plain SQL in versioned migrations (or SQLAlchemy Core plus Alembic; *decide in M0*)
- Google's official `google-ads` library; Meta, Reddit, OpenAI Ads and Good Till via thin `httpx` clients
- pytest, ruff (lint and format), mypy or pyright strict, gitleaks
- One `check` command (`just check` or `make check`) running all of the above

**Why thin clients rather than dlt:** dlt has verified sources for Facebook Ads and Google Ads. But it brings its own loading and schema conventions, and this design wants a hand-shaped normalised schema with raw retention. Its Google Ads source docs also still describe developer-token setup, which predates the September 2026 change. Thin clients are a few hundred lines per source, fully testable with synthetic fixtures, and a clearer showcase. Revisit if a source turns out painful.

Cost: expected to sit within Cloud Run's and Neon's free allowances at this volume (*check current Cloud Run free tier in M0*). Set a Google Cloud budget alert from day one.

## 5. Data model (proposal)

- **`fact_marketing_daily`**: date (Europe/London), unit_id, platform, account_id, campaign_id, ad_group_id, ad_id, spend_gbp, impressions_or_views, clicks, link_clicks, conversions, conversion_value_gbp, plus a `metrics_json` column for platform-specific extras. One grain per row; nulls where a platform doesn't have a metric.
- **`fact_reach_period`**: reach and frequency stored per period exactly as the platform reports them. **Reach is never summed across days or platforms**: it isn't additive. Kept separate so neither Claude nor a careless query can add it up.
- **`fact_organic_daily`**: account-level organic metrics per day per platform.
- **`fact_content`**: one row per post, reel or story, with metrics as of the last pull and `captured_at`, plus `dim_content` (type, published_at, permalink, caption). **Captions are untrusted text** (see §7).
- **`fact_takings`**: one row per till sale or booking. For bookings, both `sold_at` and `session_at`; net and gross, with VAT treatment explicit.
- **`dim_calendar`**: date, dow, is_bank_holiday, school_period (term / half-term / holiday), optional event flags.
- **`annotations`** (optional, see D9): date range plus a note ("Halloween event", "new machine installed", "price change"). This is what turns correlations into explanations.
- **`unit_id` on every table**: costs nothing, and keeps a second site (if there ever is one) a filter rather than a migration.

## 6. How Claude should interact with it (MCP design)

This is the part that decides how useful the hub is. Principles:

1. **Self-describing first.** A `catalogue` tool returns:
   - every view and column, with a one-line definition, unit and grain
   - date coverage and last successful sync per source
   - known caveats ("IG metrics before <date> unavailable", "conversions for the last 7 days may still change", "reach not additive")

   Claude calls it at the start of a session instead of guessing.
2. **Aggregate on the server, return little.** Results come back as compact CSV text with a row count, a `truncated` flag and a freshness line, capped at about 200 rows by default. No verbose JSON. Every token of a result is context Claude has to carry.
3. **A semantic tool for the common path, SQL for the long tail:**
   - `metrics(measures[], dimensions[], date_from, date_to, grain, filters)`: the everyday questions, with platform unioning, currency and reach rules applied correctly by construction.
   - `query(sql, max_rows)`: read-only SQL over the `v_*` views only, using a Postgres role that can only `SELECT` those views, a statement timeout and a row cap. This is the escape hatch for questions nobody anticipated, which is the point of interrogating rather than dashboarding. (This refines my earlier suggestion of "no raw SQL": curated views plus guards make it safe.)
   - `content(platform, date_from, date_to, sort_by, limit)`: top and bottom posts with captions, clearly marked as user-generated text.
4. **Freshness and caveats in every response**, so an answer never silently uses stale or incomplete data.
5. **Read-only.** No tool writes to ad platforms, ever. The only possible exception is `add_annotation` (D9), scoped to the annotations table.
6. **Tool descriptions are written for the model**: when to use each tool, what it returns, the common mistakes. They're part of the contract and reviewed like copy.
7. **A companion Claude skill** (later): how to start a session (catalogue → metrics), standard analyses (spend vs takings, half-term vs term, content performance), and how to state uncertainty.

Open point: very large pulls for heavy analysis (e.g. a year of transactions into a sandbox) would need an export tool returning a file. Claude's sandbox network access is restricted, so that may not be reachable. Defer until a real need shows up (D11).

## 7. Auth, security, privacy

- **Connector auth:** one long random bearer token, entered in Claude's custom-connector "request headers" setting. Simple, and right for a single user. OAuth (FastMCP supports it) only if someone else ever needs access.
- The MCP server must be public HTTPS on the standard port (Claude connects from Anthropic's cloud, not from Jeff's machine).
- Source credentials live in Google Secret Manager, never in the repo or in chat. Refresh tokens rotate where platforms require it.
- **No personal data** beyond what a sale or booking record carries. Prefer to drop customer names and emails at ingest (D10).
- **Prompt-injection hygiene:** captions, ad names and booking notes are data. The MCP server labels them as untrusted text in results, and tool descriptions say so.
- **Public code, private data.** The repo is public as a showcase, so:
  - no real exports, API responses, figures, account IDs or Page/ad-account names in the repo, issues, PRs, commit messages or CI logs;
  - contract tests use **synthetic fixtures** shaped like real responses (never recorded real ones);
  - secrets only in Google Secret Manager and GitHub secrets; a secret-scanning check (e.g. gitleaks) runs in the `check` command and CI;
  - the MCP URL and bearer token are treated as secrets: a public repo means anyone can read how the endpoint works, so the token is the only lock;
  - PR screenshots and sample output use synthetic data.

## 8. Gotchas to turn into spec rules (each becomes a test)

1. Re-pulling a day replaces it; the row count for that day is unchanged.
2. Every ingest re-pulls its trailing window; restated conversions update the existing rows.
3. Dates are stored in Europe/London. The platform account time zone is recorded, and a mismatch is flagged in `catalogue`. DST days have 23 or 25 hours.
4. Money is GBP, with VAT treatment explicit per source. Ad spend and net takings are never mixed with gross.
5. Reach and frequency are never summed; the `metrics` tool refuses to aggregate them across periods.
6. Metric names are mapped from the platform's current names, and the mapping is versioned (Meta renamed Impressions→Views in Nov 2025 and Reach→Viewers in Jun 2026).
7. A failed source doesn't stop other sources. Failures appear in `sync_log` and in `catalogue`.
8. A webhook replay or duplicate doesn't create a duplicate sale or booking.
9. Bookings answer "by sale date" and "by session date" distinctly.
10. Results over the row cap say so; they're never silently cut.

## 9. Proposed roadmap (for M0 stage 8)

- **M1, "Ask it about Meta and takings":** Meta organic and ads (backfill plus daily), takings and bookings via CSV import, calendar, MCP with `catalogue`, `metrics`, `query`, `content`, connector live in claude.ai.
  - *Exit check:* Jeff asks five real questions in an ordinary Claude session, the answers match the platforms' own UIs on spot checks, and IG capture has run daily for a week.
  - *Riskiest assumption tested:* that interrogating via MCP really beats exports and dashboards for decisions.
- **M2, "Live takings and every running channel":** Good Till API and webhooks, Beyonk webhooks, Google Ads (once access is approved), ChatGPT Ads.
- **M3, "Reddit and context":** Reddit Ads, annotations, the companion skill, a showcase README (architecture, decisions, how it's used).

## 10. Decisions for Jeff (bring to milestone 0)

Each has a recommendation; "you decide" is a fine answer.

- ~~**D1. Working title.**~~ Decided 29 Nov: ArcadeHub.
- ~~**D2. Franchisees in scope?**~~ Decided 28 Nov: no. Not shared with the franchise.
- **D3. Hosting/stack.** Rec: A (Python, Cloud Run + Cloud Scheduler, Neon Postgres). Alternative: B (Fly.io or Render).
- ~~**D4. Which ad platforms are running?**~~ Decided 28 Nov: Meta, Google and ChatGPT now; Reddit soon.
- **D5. Takings in M1 via CSV import?** Rec: yes, by a CLI (`uv run hub import beyonk.csv`), so the spend-vs-takings join works from M1 while the APIs come in M2.
- **D6. Connector auth.** Rec: bearer header in M1, OAuth when anyone else needs access.
- **D7. Does anyone else use the connector?** (Your wife, staff, nobody.) Affects D6.
- **D8. Running-cost ceiling per month.**
- **D9. Annotations: allow one narrow write tool (`add_annotation`), or keep annotations repo-edited only?** Rec: a narrow tool, because Claude can log context as you mention it.
- **D10. Personal data at ingest: drop customer names and emails?** Rec: drop them; keep counts and amounts.
- **D11. Bulk export tool?** Rec: defer.
- **D12. Spelling and tone for docs.** (British or US English.)
- **D13. Backfill depth.** Rec: each API's maximum, plus older history from exports you already have.

## 11. Do now (long lead times, outside the build)

1. **Apply for Google Ads API Basic access** on a Google Cloud project, including brand verification. This is the longest wait.
2. **Create the Meta app and a system user** in Business Manager with access to the Page, the IG account and the ad account. *(Claude can walk you through it; you do the clicks.)*
3. **Ask SumUp POS support** (`pos.support.uk.ie@sumup.com`) whether the endpoints you need require a Vendor-Id, and enable API access.
4. **Ask Beyonk** whether webhooks are signed, and about partner API access (you'd already planned to).
5. **Create a ChatGPT Ads Advertiser API key** (Ads Manager → Settings) when M2 starts; Reddit developer app once Reddit ads go live.
6. **Create the repo from the seed (public is fine).** Set up the Claude GitHub App and branch protection.

## 12. Seed feedback (for `claude-project-seed`)

The seed has no profile for this kind of project: a backend data pipeline plus an MCP server. `generic` will work, but this project is a good source for two new profiles: `data-pipeline` (idempotent ingest, trailing re-pulls, raw retention, fixture-based contract tests for third-party APIs) and `mcp-server` (tool design for models, compact outputs, connector auth, Cloud Run deploy). Both are Python, so the seed would also gain its first Python stack defaults. Fold them back after M1.

## 13. Review tour: PR reviews as the record of Jeff's involvement

Added 29 Nov 2026. For M0 stage 6: write this into `docs/workflow.md`, the PR template and `CLAUDE.md`'s definition of done.

Every task PR gets an **over-the-shoulder review tour** written by Claude, so Jeff's review happens, and is visible, in GitHub. The tour is a **reflection on the implementation, not a description of it**: walking the code against the expected behaviour is how errors get found and fixed before merge.

**Purpose and limits.** In the expand-and-contract rhythm of a task, the tour is a **contraction** step. Its job is alignment (code with spec, Claude with Jeff) and sharing what was done and why. It is not a hunt for problems, and not an invitation to keep polishing.
- **One pass.** Reflect once, fix what's genuinely wrong, post the tour. No second sweep unless Jeff asks.
- **Only real mismatches.** A finding is something where the code doesn't do what the spec, contract or task brief says, or a test doesn't prove its rule. Style, naming taste, "could be cleaner" and speculative edge cases outside the spec are not findings. Linters and the type checker own style.
- **No scope growth.** No refactors, new features or extra hardening in reflection fixes. Ideas go in the PR description under "Later", in a line each, or nowhere.
- **Nothing found is a fine result.** "Reflection: no mismatches" is the normal case for a well-briefed task, and nothing should be invented to fill a section.
- **Comments are proportionate.** Tour comments cover the changes that carry intent (rules, contracts, decisions, anything surprising), not every hunk. A small PR may have three comments.

**0. Reflection pass (before the tour is posted).**
- Re-read every changed file against the spec rules, contracts and task brief it claims to implement, as a reviewer, not as the author.
- Where the session can, use a **fresh-context reviewer**: a subagent that sees only the spec, the task brief and the diff, not the reasoning that produced it, so the work isn't grading itself.
- For each rule the PR touches, ask: is it implemented, is it tested, and does the test actually prove the rule? (A test that would pass if the rule were broken doesn't count.)
- Fix what's found **in its own commit** (`Reflection fix: …`), so the history shows what the review caught.
- Anything found but not fixed (out of scope, needs Jeff's decision) becomes a "For you" item.

1. **PR description.** What changed and why; the spec rules and decisions it implements; check results; and a **review path**: the files in reading order, one line each on why that order.
2. **Inline tour comments.** Claude posts one review with event `COMMENT` (not approve or request changes) through the GitHub API (`gh api repos/{owner}/{repo}/pulls/{n}/reviews` with a `comments` array). Each comment is anchored to the lines it's about and numbered `Tour 3/9`. Each says:
   - **What:** the change, in a sentence.
   - **Why:** the reason, linking the spec rule or decision.
   - **Trade-off:** what was given up, or the alternative considered.
   - **Checked:** how this was verified against the expected behaviour (which test, which rule, what edge case).
   - **Found** (where it applies): a mismatch the reflection pass caught, what it was, and the fix commit, or why it's left open.
   - **For you:** a specific question or decision point, where there is one ("Is a 28-day re-pull window right for Meta, or should it match the attribution setting?"). Not every comment needs one; no filler questions.
3. **Default reading order** (outside in, from intent to plumbing):
   1. docs and spec changes
   2. contracts: schemas, migrations, Pydantic models
   3. pure logic: normalisation, rules
   4. edges: API clients, DB access, MCP tools
   5. wiring and config
   6. tests (read last, as evidence that the rules hold)
   7. CI and tooling
4. **Jeff replies in the threads.** He uses GitHub suggestions for small fixes, and approves or requests changes as the formal decision. Claude answers each thread, pushes fixes that reference the comment ("Addresses Tour 4"), and resolves a thread only after Jeff agrees.
5. **Decisions made in review go in `docs/decisions.md`**, with a link to the comment thread, so the decisions log points to the conversation where each decision was made.
6. **Public-repo rule applies to comments too:** no real figures, IDs or data in review comments; use synthetic examples.
7. **The session's final message** repeats the review path with links to each tour comment, so Jeff can start from chat or from GitHub.

Done when:
- the reflection pass has run, and the PR description summarises it ("Reflection: 2 mismatches found and fixed, 1 open");
- the PR has a description with a review path, and a tour review with numbered inline comments;
- every "For you" question has an answer or is logged as open.

If this proves useful over M1, extract it into the seed's `templates/docs/workflow.md` and `templates/CLAUDE.md` (see §12).

Needs (before M1 task 1): the Claude GitHub App on the repo with permission to comment on pull requests; `gh` available in the cloud environment.

**Attribution (found on PR #1, 29 Nov 2026):** PRs and comments made from Claude Code sessions appear under Jeff's account (`TrapVector`), not a bot. So every comment Claude writes **starts with a `🤖 Claude:` label** (the tour, replies, reflection notes), and Jeff's own comments carry no label. That keeps the record honest about who said what, which is the point of it.

**Tooling note:** GitHub GraphQL isn't available from Claude Code sessions, so `gh pr create` fails. Use the REST API: `gh api repos/{owner}/{repo}/pulls` to open PRs, `.../pulls/{n}/reviews` for the tour, and the session's `.../pulls/{n}/ccr/review_threads` and `.../ccr/comments/{id}/resolve` routes for threads.
