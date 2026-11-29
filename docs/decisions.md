# Decisions log

Append-only. Newest at the bottom. Claude adds an entry for every judgment call made under "decide and log" in `CLAUDE.md`, and records Jeff's answers to questions ("Task 5: Jeff's answers on …"). Jeff adds entries for product decisions.

To change a decision, add a new entry that says which one it replaces. Don't edit old entries, except to strike through text that's no longer true.

This file merges with `merge=union` (see `.gitattributes`): when a session merges `main` into its branch, entries added on both sides are kept. GitHub's web conflict check ignores that setting, so sessions merge `main` locally before finishing. Always append at the very end.

Format:

```
## YYYY-MM-DD — short title
- **Context:** what prompted the decision
- **Decision:** what was chosen
- **Alternatives:** what else was considered
- **Who:** Jeff / Claude (task #, PR link)
- **Revisit if:** the condition that would reopen it
```

---

## 2026-11-29 — Started from the project seed
- **Context:** Milestone 0 setup of ArcadeHub, from `docs/brief.md` and `docs/research/data-hub-prep.md`.
- **Decision:** Set the project up from `claude-project-seed` version 0.1.0, following its milestone 0 playbook. Milestone 0 work lives on branch `m0/setup` with one pull request.
- **Alternatives:** None considered.
- **Who:** Claude (milestone 0, stage 0)
- **Revisit if:** The seed changes in a way worth pulling in before milestone 1.

## 2026-11-29 — Milestone 0, stage 0: Jeff's answers on working style
- **Context:** Stage 0 questions from the seed's question bank. The brief already named Jeff as owner and sole user.
- **Decision:**
  - Name in docs: "Jeff" (first name only; the repo is public).
  - Role: business owner and developer; Claude writes the code, Jeff reviews. Nobody else is involved.
  - Review time: about 2–4 hours a week, so roughly 3–5 task PRs a week.
  - Questions: 3–5 at a time, each with a recommendation.
  - Writing (D12): US English, plain and short. Domain terms stay in Jeff's words (takings, half-term, till), as vocabulary, not spelling. The brief and prep doc are in British spelling; new docs use US spelling.
- **Alternatives:** Full name; British English (Claude's recommendation, to match the existing docs).
- **Who:** Jeff (milestone 0, stage 0)
- **Revisit if:** Someone else joins the project, or review time changes a lot.

## 2026-11-29 — Milestone 0, stage 1: vision and goals
- **Context:** Stage 1. The brief covered what, who, why, success, constraints and non-goals; Jeff confirmed those and answered the gaps. Already decided in the prep doc: D1 working title ArcadeHub; D2 not shared with other franchisees; D4 ads running on Meta, Google and ChatGPT now, Reddit soon.
- **Decision:**
  - D8 running cost: stay on free tiers as long as possible. Up to about £10 a month is acceptable, but only for something actually needed, not convenience. Google Cloud budget alert from day one.
  - D7: Jeff is the only connector user, now and for the foreseeable future.
  - Optimizing for useful, correct answers first; showcase polish isn't a goal in itself.
  - D10: customer names and emails are dropped at ingest, before the raw copy is stored. Only counts, amounts and times are kept.
  - Spec §0 holds the "public code, private data" rule in place of a confidentiality notice, as the brief asked.
- **Alternatives:** a hard £0 cap; a £25 cap; keeping a hashed customer ID for repeat-customer analysis (pseudonymized data is still personal data).
- **Who:** Jeff (milestone 0, stage 1); spec §0 structure: Claude
- **Revisit if:** repeat-customer analysis becomes a real need; a cost that's genuinely needed would push past about £10 a month.

## 2026-11-29 — Milestone 0, stage 2: profile
- **Context:** ArcadeHub is a backend data pipeline (scheduled ingest) plus a remote MCP service, with no UI. The seed offers `web-app` (needs a visual UI and preview builds) and `generic`.
- **Decision:** Use `generic` as the base. Pipeline and MCP-specific rules from `docs/research/data-hub-prep.md` (idempotent ingest, trailing re-pulls, raw retention, synthetic contract fixtures, tool design for models, connector auth) become project rules in `CLAUDE.md` and the spec.
- **Alternatives:** Write `data-pipeline` and `mcp-server` seed profiles first. Deferred: fold them back into the seed after M1, from real experience (seed feedback).
- **Who:** Jeff (milestone 0, stage 2)
- **Revisit if:** The seed gains a data-pipeline or MCP profile before M1 starts.
