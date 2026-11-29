# Starting a cloud session

Each task in `docs/plan.md` runs as its own cloud session. The rules every session follows are in `CLAUDE.md`; the method is in `docs/workflow.md`. This page is how you start and steer sessions.

## Start one

At claude.ai/code (or the desktop app's Code tab, or the mobile app):

1. Pick the repo and the `arcadehub` environment under the message box.
2. Pick the model and effort to match the task: Opus for most plan tasks; a lighter model for doc fixes and small, obvious issues (`docs/workflow.md`, "Models and effort").
3. Send:

   > Do task N from docs/plan.md.

   For a failure or upstream-change issue: "Fix issue N." For work that isn't in the plan, paste a brief from `docs/task-brief-template.md`.

The session asks its "Ask first" questions straight away. Answer them, then you can leave it. It lists its planned commits in a draft PR, builds them one by one, runs the reflection pass, posts the review tour, and sends a final message with the PR link and the review path.

## Reviewing

Start from the final message or the PR: read the review path (it follows the commits), then the `Tour n/m` comments. Reply in the threads; use GitHub suggestions for small fixes; approve or request changes as the decision. The session is watching the PR and answers.

## Prompts worth keeping

See `docs/workflow.md` → "Prompts worth keeping".

## Rules of thumb

- One task per session. Start a fresh session for the next task rather than continuing an old one: it's cheaper and starts with a clean context.
- One session at a time to start; after about three merged tasks, up to two at once, only for tasks marked *(parallel ok)*.
- Track open work on GitHub's pull request and issue lists, not in the session list.
- Archive a session once its PR is merged.
- If a session keeps stopping to ask the same thing, the answer belongs in `CLAUDE.md`: tell it to add it.
