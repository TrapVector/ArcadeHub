# Spec

ArcadeHub. Owner: Jeff. Status: draft in milestone 0; sections 0–3 agreed 2026-11-29, the rest still to be written.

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

## 4. Core behaviour

<!-- FILL: stage 3. -->

## 5. Interfaces

<!-- FILL: stage 3. -->

## 6. Data and state

<!-- FILL: stage 3. -->

## 7. Errors and edge cases

<!-- FILL: stage 3. -->

## 8. Non-functional requirements

<!-- FILL: stage 3. -->

## 9. Out of scope

<!-- FILL: stage 3. -->

## 10. Open questions

<!-- FILL: stage 3 review rounds. -->
