# Workflow

How work is planned, run and reviewed on this project. `CLAUDE.md` holds the rules every session must follow; this doc explains the method behind them, for Jeff and for sessions planning work. When the two disagree, `CLAUDE.md` wins; fix this doc.

## The loop

1. **Plan.** Each milestone in `docs/roadmap.md` gets a plan in `docs/plan.md`: numbered tasks, each one session's work, each with **Done when**.
2. **Start.** Jeff starts a cloud session per task: "Do task N from docs/plan.md". For work not in the plan, a brief from `docs/task-brief-template.md`. GitHub issues (`sync-failure`, `upstream-change`, see spec §4.10) are worked the same way: "Fix issue N".
3. **Ask first.** The session reads the docs, asks every question on the task's **Ask first** list (plus anything the spec leaves open) in one batch, and logs the answers.
4. **Build.** The session works unattended, as a sequence of atomic commits (below): branch, code, tests, `make check`, a draft PR.
5. **Reflect and tour.** Before handing over, the session runs one reflection pass and posts a review tour on the PR (below).
6. **Review.** Jeff reviews in GitHub: the PR description's review path, then the tour comments, replying in the threads. The diff is there for anything the tour points at. Feedback goes back in the same session or as a PR comment; the session watches the PR, fixes CI, and answers threads.
7. **Merge.** Jeff merges when satisfied. Claude never merges.
8. **Learn.** Corrections that apply beyond the task go into `CLAUDE.md` in the same PR. New tasks discovered along the way are added to the plan (as `3a`, `3b` … so nothing renumbers).

## Planning tasks

- **Size.** One task is something Jeff can review in one sitting, and a session can finish in roughly one to two hours of work. Split anything bigger. Jeff has about 2–4 hours a week for review, so about 3–5 task PRs a week.
- **Acceptance criteria are outcomes**, not activities: "re-importing the same file leaves every day's row count unchanged", not "add dedup".
- **Ask first** lists the decisions only Jeff can make, so the session collects them up front. If Jeff answers some while planning, write the answers into the task ("Agreed YYYY-MM-DD: …").
- **Depends on / parallel ok / Touches.** Every task says which tasks must land before it, whether it can run alongside others, and which folders or files it changes.
- **Contracts before consumers.** The schema (`docs/schema.md`) and tool interface (`docs/mcp-api.md`) are agreed before the tasks that use them.
- **Fail in check.** For every rule a task adds, ask how a mistake could be made to fail `make check` (a test, a lint rule, a type, a validator), and do that.
- **Milestones end with an exit check**: measurable, with a go/no-go if the next milestone depends on it.

## Atomic commits

Each task is built as a sequence of small, self-contained commits, so every step towards done can be understood and verified on its own, and the review can follow the history.

- **One step per commit.** A commit does one thing (a contract change, a pure rule with its tests, a client, a tool, wiring) and says what and why in its message. Tests come in the same commit as the behavior they prove.
- **Each commit passes `make check`.** No "fix tests" or "fix lint" commits after the fact; if a step breaks something, fix it before committing.
- **Plan the steps first.** Before building, the session lists its intended commits in the draft PR description. They're the skeleton of the review tour. The list can change as work goes; the description is updated.
- **Commit and push at least every hour.** Steps are sized to land within an hour. If one can't, push it as a commit whose message starts `WIP:` and finish it in the next commit; the tour says so. History is never rewritten once pushed (no force-push).
- **Reflection fixes are their own commits** (`Reflection fix: …`), so the history shows what review caught.

## Reflection pass and review tour

Every task PR gets an over-the-shoulder review tour written by Claude, so Jeff's review happens, and is visible, in GitHub. The tour is a reflection on the implementation, not a description of it: walking the code against the expected behavior is how errors get found and fixed before merge.

**Purpose and limits.** In the expand-and-contract rhythm of a task, the tour is a contraction step. Its job is alignment (code with spec, Claude with Jeff) and sharing what was done and why. It is not a hunt for problems, and not an invitation to keep polishing.
- **One pass.** Reflect once, fix what's genuinely wrong, post the tour. No second sweep unless Jeff asks.
- **Only real mismatches.** A finding is where the code doesn't do what the spec, contract or task brief says, or a test doesn't prove its rule. Style, naming taste, "could be cleaner" and speculative edge cases outside the spec are not findings. Linters and the type checker own style.
- **No scope growth.** No refactors, new features or extra hardening in reflection fixes. Ideas go in the PR description under "Later", a line each, or nowhere.
- **Nothing found is a fine result.** "Reflection: no mismatches" is the normal case for a well-briefed task. Nothing is invented to fill a section.
- **Comments are proportionate.** Tour comments cover the changes that carry intent (rules, contracts, decisions, anything surprising), not every hunk. A small PR may have three.

**0. Reflection pass (before the tour is posted).**
- Re-read every changed file against the spec rules, contracts and task brief it claims to implement, as a reviewer, not as the author.
- Where the session can, use a **fresh-context reviewer**: a subagent that sees only the spec, the task brief and the diff, not the reasoning that produced it.
- For each rule the PR touches: is it implemented, is it tested, and does the test actually prove the rule? A test that would pass if the rule were broken doesn't count.
- Fix what's found **in its own commit** (`Reflection fix: …`), so the history shows what the review caught.
- Anything found but not fixed (out of scope, needs Jeff's decision) becomes a "For you" item.
- **The reflection is shared, not just acted on.** Its purpose is for Jeff to understand what the review saw, as well as for the code to get fixed. The session reads the reviewer's report and acts on it, then posts it on the PR as a top-level comment, before the tour. The comment says how the review ran (what the reviewer saw), gives the report in full, and says what happened to each finding: fixed (commit and tour link), left open ("For you"), or disagreed with (and why). A report that found nothing is posted too. Tour comments for reflection fixes link back to it. Without a fresh-context reviewer, the session posts its own reflection notes the same way.

**1. PR description** (`.github/pull_request_template.md`): what changed and why; the spec rules and decisions it implements; check results; the reflection summary ("Reflection: 2 mismatches found and fixed, 1 open"), linking the reflection comment; and a **review path**: the commits in order, each with a line of narrative on how that step works and how it was verified. The review path follows the commit history; it doesn't re-describe the diff.

**2. Inline tour comments.** Kept light: the commit history carries the structure, and comments add only what the code and commit messages don't say. One review with event `COMMENT` (not approve or request changes), posted with `gh api repos/TrapVector/ArcadeHub/pulls/{n}/reviews` and a `comments` array. Each comment is anchored to the lines it's about, numbered `Tour 3/9`, and naming the commit it belongs to. Each says, briefly:
- **What:** the change, in a sentence.
- **Why:** the reason, linking the spec rule or decision.
- **Trade-off:** what was given up, or the alternative considered.
- **Checked:** how this was verified (which test, which rule, what edge case).
- **Found** (where it applies): a mismatch the reflection caught, and the fix commit, or why it's left open.
- **For you:** a specific question or decision, where there is one. No filler questions.

**3. Reading order is the commit order.** So sessions order their commits outside in, from intent to plumbing, wherever the work allows: docs and spec changes; contracts (schema, migrations, Pydantic models); pure logic with its tests; edges (API clients, DB access, MCP tools); wiring and config; CI and tooling.

**4. Threads.** Jeff replies in the threads, uses GitHub suggestions for small fixes, and approves or requests changes as the formal decision. Claude answers each thread, pushes fixes that reference the comment ("Addresses Tour 4"), and resolves a thread only after Jeff agrees.

**5. Decisions made in review** go in `docs/decisions.md` with a link to the comment thread.

**6. Attribution.** PRs and comments from Claude Code sessions appear under Jeff's GitHub account (`TrapVector`). So every comment Claude writes starts with `🤖 Claude:` (tour, replies, reflection notes); Jeff's own comments carry no label.

**7. Public repo.** No real figures, IDs or data in descriptions or comments; synthetic examples only (spec §0).

**8. Final message** repeats the review path with links to each tour comment.

**Tooling.** GitHub GraphQL isn't available from Claude Code sessions, so `gh pr create` fails. Use REST: `gh api repos/TrapVector/ArcadeHub/pulls` to open PRs, `…/pulls/{n}/reviews` for the tour, and `…/pulls/{n}/ccr/review_threads` and `…/ccr/comments/{id}/resolve` for threads.

## Running sessions in parallel

- **How many.** One at a time to start. After about three merged tasks, up to two at once, both marked *(parallel ok)*.
- **Only tasks marked *(parallel ok)*** run alongside others, and only if their **Touches** don't overlap.
- **Shared files.** `docs/decisions.md` is append-only and set to `merge=union`, so when a session merges `main` into its branch, both sides' entries are kept. Other shared files (`CLAUDE.md`, `docs/plan.md`, config, migrations) are edited by one open PR at a time where possible; if two must, the second merges `main` in and resolves conflicts before finishing.
- **Migrations are numbered.** Two parallel tasks never both add a migration; the plan's **Touches** says which one does.
- **Branch from the latest `main`, merge `main` in before finishing**, re-run `make check` after the merge.
- **Track work on GitHub's pull request and issue lists**, not the session list. Archive a session once its PR is merged.
- **Don't run two sessions on the same task.**

## Within a session: subagents

A session may use subagents for work that fits in a separate context: the fresh-context reviewer in the reflection pass, a broad search, or reading current API docs. Subagents don't take separate plan tasks; that's what separate sessions are for.

## Spec review rounds

Before feature work, and again whenever the spec changes a lot:

1. Claude reads the spec as if it had to build from it, and lists every ambiguity, contradiction, missing rule and untestable statement as numbered open questions in the spec (O1, O2 …; numbers are never reused).
2. Jeff answers in a batch.
3. Claude puts the answers into the spec, strikes the questions through with the date, and logs the round in `docs/decisions.md` ("Spec review, round N").
4. Repeat until nothing the current milestone needs is open.

Spec review is not a numbered task, so it uses the session's assigned branch.

## Models and effort

Model and effort are chosen to match each task's complexity, not set to the maximum by default. Most tasks here sit on tricky ground (idempotency, time zones, auth, fast-moving APIs, contracts), where rework costs more than tokens, so in practice that's Opus for most work. Routine changes (doc fixes, a small issue with an obvious fix) can use a lighter model and lower effort. Say it when starting the session.

## Prompts worth keeping

- **Start a task:** "Do task N from docs/plan.md."
- **Plan first (bigger tasks):** "Do task N from docs/plan.md. Plan first and wait for my go-ahead before writing code."
- **Work an issue:** "Fix issue N."
- **Send back:** "<what's wrong, where>. Fix and push to the same PR."
- **Make a correction stick:** "Also add this rule to CLAUDE.md in this PR."
- **Status check:** "Summarize where you are, what's left and anything blocking."
- **Spec review:** "Review docs/spec.md for M<n> and ask me the open questions."
- **Plan the next milestone:** "Plan milestone N in docs/plan.md from the roadmap. Ask me what you need."

## Between milestones

At the end of a milestone: run its exit check, record the results (and go/no-go) in `docs/decisions.md`, move the finished plan to `docs/plans/m<n>.md`, and plan the next milestone in `docs/plan.md` in its own session.
