# Project brief

> Drafted by Claude from Jeff's chat on 28 Nov 2026. Jeff: edit anything that isn't how you'd say it. Milestone 0 reads this first and only asks about what's missing or marked **[decide]**. Options and recommendations for every **[decide]** are in `docs/research/data-hub-prep.md`.

---

**Working title:** ArcadeHub

**Your name (as it should appear in the docs):** Jeff **[decide: full name?]**

**The idea, in a paragraph:**
A private data source for Continue Arcades Hemel that Claude sessions can interrogate. Scheduled jobs pull marketing and sales data from every platform we use into one store, normalised into a shared schema. A remote MCP server exposes that store to Claude as a custom connector. There's no dashboard: dashboards exist to answer questions, and Claude can answer the questions directly, and better, from the same data. The value is in joining things no single platform shows: ad spend and organic reach against bookings and till takings, by day, against school holidays and events.

**Who it's for:**
Jeff, working with Claude (chat, Claude Code and scheduled sessions). Not for other franchisees: sharing this with the rest of the franchise is out of scope.

**Why it should exist (what's wrong with what's out there):**
Off-the-shelf connectors (Windsor.ai, Supermetrics, Adspirer) cost a subscription, keep our data on a third party, cover ads but not our till and booking systems, and give us no control over the schema or the questions we can ask. Each platform's own reporting is siloed, exports are click-heavy (Meta Insights is six separate exports), and some history disappears (Instagram account metrics are only kept for 90 days).

**What a good first version does:**
- Ingests Meta (Facebook Page and Instagram organic insights, plus Meta ads) daily, with backfill. Ads running now: Meta, Google, ChatGPT; Reddit soon.
- Ingests takings and bookings (Good Till / SumUp POS Pro and Beyonk), via their APIs or webhooks if available, otherwise via the exports we already have.
- Includes a calendar: day of week, UK bank holidays, Hertfordshire school holidays.
- Exposes it all to Claude through a custom connector, read-only, so a session can answer questions like:
  - "What did each £ of Meta spend in October return in bookings?"
  - "Which posts drove profile visits, and did those weeks book better?"
  - "How do half-term weeks compare with term weeks, per channel?"

**What it definitely doesn't do (yet):**
- No dashboard or UI.
- No write actions on any ad platform (no pausing campaigns or changing budgets).
- No multi-franchisee accounts or sharing with other franchisees.
- No customer-level personal data: aggregates and transactions only.

**What success looks like (numbers if you have them):**
- Jeff asks real business questions in a normal Claude session and gets correct answers (spot-checked against each platform's own UI) without exporting anything.
- Data is never more than a day old, and Instagram history is kept beyond Meta's 90-day window.
- Running cost: **[decide: monthly ceiling]**.

**Constraints:**
- Built with Claude Code from this seed.
- Python: Jeff has worked with it professionally (TypeScript much less). Develops on Windows with WSL.
- Prefer free or low-cost tiers and as few platforms as possible. A Google Cloud project is needed anyway for Google Ads API access.
- Sources and their access requirements are in the prep doc. Google Ads API access needs an application and brand verification, and reviews have been slow, so apply early.

**Is any of this confidential?**
The code and docs are **public**, on purpose: the repo is a public showcase of building with AI as both a business owner and a developer. The **data** is not. No real figures, exports, API responses or credentials ever go in the repo, its issues or its PRs; test fixtures are synthetic. The spec states this rule instead of a confidentiality notice.

**Links:**
- `docs/research/data-hub-prep.md`: sources, hosting and stack options, MCP interface design, gotchas, decisions to make.
- Beyonk export: sale timestamp in column B, net revenue in column O; the timestamp is the sale time, often for a future-dated session. SumUp export: date in column B, net revenue in column O.

**Anything else:**
- Earlier plan (Oct 2026) was a takings dashboard with Beyonk webhooks (order fulfilled, booking checked in) and revenue forecasting by holiday and non-holiday days, day of week and a growth factor. The forecasting can now run as analysis on top of this data source rather than as a separate app.
- Eventually: a Claude skill that knows how to use this connector well (which tools to call first, metric caveats, standard analyses).
