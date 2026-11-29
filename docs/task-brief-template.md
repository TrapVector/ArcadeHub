# Task brief template

Paste as the first message of a new cloud session to start a task. For tasks already in `docs/plan.md`, "Do task N from docs/plan.md" is enough, and for GitHub issues "Fix issue N". Use this template for anything new, or when you want to override the plan. For anything that will take more than one session, add it to `docs/plan.md` instead.

---

**Task:** <one line>

**Why:** <the business reason, one or two lines>

**Scope**
- In: <what to build>
- Out: <what not to touch>

**Touches:** <folders/files, so it doesn't collide with sessions running in parallel; say if it adds a migration>

**Acceptance criteria**
- [ ] <observable, testable outcome, tied to a spec rule where there is one>
- [ ] <…>
- [ ] `make check` passes at every commit; reflection pass and review tour posted (see `CLAUDE.md`)

**References:** <spec sections and rules, contract docs, decisions, related PRs or issues>

**Ask me before:** <anything specific beyond the CLAUDE.md list, or "nothing extra">

**Branch:** <`m<milestone>/<n>-<name>` for a plan task, `fix/<issue>-<name>` for an issue; otherwise the session's assigned branch>

**Model/effort:** <matched to complexity; for example "Opus, high effort" for a new source, or a lighter model for a doc fix>

---

## Example

**Task:** Add `cost_per_link_click_gbp` as a measure in `metrics`.
**Why:** Jeff compares Meta campaigns by this every month.
**Scope:** In: the measure, its definition in `catalogue`, tests. Out: other measures, the result format.
**Touches:** `src/arcadehub/core/metrics.py`, `tests/`; no migration.
**Acceptance criteria:**
- [ ] Spend divided by link clicks, per row of the requested grain; null when there are no link clicks, never zero or an error
- [ ] Defined in `catalogue` with its unit
- [ ] An end-to-end test on synthetic data with a known answer
**Ask me before:** the measure's definition text.
**Model/effort:** a lighter model, medium effort.
