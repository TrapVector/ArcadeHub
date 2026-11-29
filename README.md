# ArcadeHub

A private data source for Continue Arcades Hemel that Claude can interrogate. Scheduled jobs pull marketing and sales data (Meta organic and ads, till takings, bookings, a school-holiday calendar) into one Postgres store, normalized into a shared schema. A remote MCP server exposes it to Claude as a read-only custom connector. There's no dashboard: Claude answers the questions directly. For example, "What did each £ of Meta spend in October return in bookings?"

The code and docs are public, as a showcase of building with AI as both a business owner and a developer. The data is not: nothing real ever goes in this repo (see `docs/spec.md` §0).

## Status

Milestone 1 ("Ask it about Meta and takings"): see `docs/plan.md`. Not deployed yet.

## Docs

- `CLAUDE.md`: rules every Claude Code session follows
- `docs/spec.md`: what it does
- `docs/mcp-api.md`: the MCP tool interface contract
- `docs/roadmap.md` and `docs/plan.md`: milestones and the current plan
- `docs/workflow.md`: how work is run and reviewed
- `docs/before-you-start.md`: accounts, environment and secrets
- `docs/deploy.md`: how it runs on Google Cloud, and the one-off setup
- `docs/decisions.md`: decisions log
- `docs/contract-template.md`: template for new contract docs
- `setup/`: guides for people (cloud environment, starting sessions; local setup arrives in M1 task 6)

## Working on it

Each task runs as its own Claude Code cloud session: see `setup/starting-sessions.md`. Locally (WSL), once M1 task 1 has landed:

```bash
uv sync
```

```bash
make check
```

```bash
uv run hub --help
```

Started from claude-project-seed v0.1.0.
