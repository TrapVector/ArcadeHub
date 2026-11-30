# Roadmap

Milestones from M1 onwards. M0 (project setup) is done. Each milestone has a goal a user would understand, a scope, and an exit check. Only the current milestone is planned in detail (`docs/plan.md`); later ones are refined when they start. No fixed dates: work goes as fast as review allows (about 3–5 tasks a week).

## M1 — Ask it about Meta and takings

**Goal:** Jeff can ask Claude real questions about Meta marketing (organic and paid) against till and booking takings, by day and by school period, and get correct answers without exporting anything.

**Why first:** it tests the riskiest assumption: that interrogating the data through an MCP connector beats exports and dashboards for real decisions. It also starts Instagram capture early, because Meta keeps account metrics for 90 days and story insights for 24 hours.

**In:**
- Meta Page and Instagram organic insights, content (posts, reels, with 28-day daily snapshots) and stories (webhook plus 4-hourly poll); Meta ads with reach periods. Backfill to each API's maximum, plus daily sync at 05:00.
- Takings and bookings by CSV import of the Beyonk and SumUp exports (`hub import`, through `/import`), with their contract docs.
- Calendar: bank holidays (GOV.UK), Hertfordshire school periods (via `set_school_period`).
- MCP tools: `catalogue`, `metrics`, `query`, `content`, `add_annotation`, `set_school_period`; connector live in claude.ai.
- Operations feedback: sanitized `sync-failure` issues and an email alert; the monthly upstream-change watch.
- Deploy on Google Cloud and Neon, within free tiers.

**Out (and where it goes):**
- Good Till API and webhooks, Beyonk webhooks → M2.
- Google Ads, ChatGPT Ads → M2.
- Reddit Ads, companion skill, showcase README → M3.
- Bulk export tool → deferred (spec O12).

**Exit check:**
- Jeff asks five real business questions in an ordinary Claude session, and each answer matches the platforms' own UIs on spot checks.
- Daily Instagram capture has run for seven consecutive days with no gaps in `sync_log`.
- Running cost for the month so far is within free tiers (Google Cloud billing report shows £0, or a few pence, and nothing unexpected).
- **Go/no-go for M2:** no-go if two or more of the five answers are wrong, or if Jeff would still rather export to check. Then fix the data model or tool design before adding sources. Record the results in `docs/decisions.md`.

## M2 — Live takings and every running channel

**Goal:** takings arrive on their own, and every ad channel that's running is in the same answers.

**In, in this order:** Good Till / SumUp POS Pro API and `sale.complete` webhooks; Beyonk webhooks (order fulfilled, booking checked in); ChatGPT Ads (Advertiser API); Google Ads, as soon as API access is approved. Confirm the matching of till party payments to Beyonk bookings (spec O19, built in M1 task 6b) with live data.

**Out:** Reddit → M3.

**Exit check (rough):** a week with no manual imports; spend across Meta, ChatGPT and Google (if approved) in one `metrics` answer, spot-checked.

## M3 — Reddit and context

**Goal:** the last channel is in, and Claude knows how to use the hub well without being told.

**In:** Reddit Ads (once Reddit ads are running); a companion Claude skill (how to start with `catalogue`, standard analyses such as spend vs takings and half-term vs term, metric caveats, how to state uncertainty); a showcase README (architecture, decisions, how it's used); fold the `data-pipeline` and `mcp-server` lessons back into the project seed.

**Exit check (rough):** a fresh session with the skill answers the standard analyses correctly without extra prompting.

## Deferred, not yet scheduled

- Bulk export tool (spec O12): wait for a real need; Claude's sandbox network rules may make it unreachable.
- Weather history: a possible later source for the calendar.
- OAuth for the connector: only if someone other than Jeff needs access.
- Revenue forecasting (holiday vs term, day of week, growth): runs as analysis on top of the hub, not as a feature.
