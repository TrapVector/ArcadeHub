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
