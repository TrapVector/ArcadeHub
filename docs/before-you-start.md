# Before you start

Everything Jeff must set up that Claude can't: accounts, settings, secrets and devices. Grouped by when it's needed. Claude never creates accounts or handles secret values. It writes the config and tells you exactly where to click.

Tick items off as you go (edit this file, or tell a session "I've done X; tick it off"). Task numbers refer to `docs/plan.md`.

## Do now (long lead times)

- [x] **Apply for Google Ads API Basic access** (needed in M2, but reviews take about 5–10 business days). Since September 2026 access levels sit on the Google Cloud project: no developer token and no manager account needed. Steps as found by web search on 2026-11-29 (Google's developer site wasn't reachable from the session): **Approved 2026-11-29.**
  - [x] Google Cloud project `ArcadeHub` created on Jeff's personal Google account (no organization), and the Google Ads API enabled (Jeff, 2026-11-29). Keep it there: see `docs/decisions.md`, 2026-11-29, "Cloud project stays outside the franchise organization".
  - [ ] Ask the franchise's Workspace admins whether your `continuearcades.com` account may authorize a third-party app (ArcadeHub) for read-only Google Ads access, or whether they need to allow it. Needed before the M2 Google Ads task; asking early avoids a late block.
  - [x] Check the level: APIs & Services → Google Ads API → **Overview**. It should show **Explorer**. Explorer already allows 2,880 operations a day on production accounts, which may be enough for read-only reporting; the M2 task checks.
  - [x] Verify `trapvector.com` in Google Search Console as a **Domain** property (DNS TXT record), with the Google account that owns the Cloud project. It covers all subdomains.
  - [x] Publish `https://arcadehub.trapvector.com` (public, no login; names "ArcadeHub"; says it's built and run by Jeff for Continue Arcades Hemel and reads only that business's own Ads account, read-only; links the privacy policy) and `https://arcadehub.trapvector.com/privacy.html` and `/terms.html`.
  - [x] Google Auth Platform → **Branding**: app name ArcadeHub, support email, homepage, privacy policy and terms URLs as above, authorized domain `trapvector.com` (the top domain, not the subdomain). Submit for brand verification.
  - [x] Overview → **Upgrade access level**: next level Basic, no brand-verification warnings → **Apply for access**. Describe the use as read-only reporting on the business's own single Ads account, for internal analysis.
  - *Check:* the Overview page shows the application as submitted, then Basic. Note both dates in `docs/decisions.md`.
- [ ] **Ask SumUp POS support** (`pos.support.uk.ie@sumup.com`) whether the endpoints for sales need a Vendor-Id, and to enable API access for the store (M2). *Check:* a reply saved somewhere private (not the repo).
- [ ] **Ask Beyonk** whether webhooks are signed, and about partner API access (M2).

## Before milestone 1, task 1

- [x] **GitHub: Claude GitHub App** installed on this repo. Done: milestone 0 opened a PR.
- [x] **GitHub: protect `main`** (require a pull request). Done before M0.
- [x] **Cloud environment.** Task 1 proposes it, with its tested setup script, through the session's environment tools; you approve the prompt. Details in `setup/cloud-environment.md`. *Check:* that guide's last section, after task 1 merges. **Done 2026-11-29:** a clean session after task 1 merged passed `make check` (lint, types, 73 tests, the end-to-end MCP test, secret scan). The `uv` warning it shows is expected: see `docs/decisions.md`, 2026-11-29, "Live with the `UV_NATIVE_TLS` deprecation warning".

## Before specific tasks

- [x] **After task 1 — require the `check` status.** Settings → Branches (or Rules) → the rule for `main` → require status checks to pass → add `check`. *Check:* a PR with a failing check can't be merged. **Done 2026-11-29:** the ruleset on `main` requires `check` from GitHub Actions, with branches kept up to date before merging (read through the GitHub API). No PR has been blocked by a failing check yet.
- [x] **Before task 5 — billing on the ArcadeHub project.** The project already exists on your personal Google account. Create a billing account there paid with the business card (Billing → Create account), and link the project to it. Don't move the project into the `continuearcades.com` organization. *Check:* Billing shows the project linked. **Done 2026-11-29** (Jeff; `docs/deploy.md` step 1 checks `billingEnabled`).
- [x] **Before task 5 — budget alert.** Billing → Budgets & alerts → create a budget for the project of £10 a month, with alerts at 50% and 100% to your email. *Check:* the budget lists the project. **Done 2026-11-29** (Jeff).
- [x] **Before task 5 — Neon account and project.** Sign up at neon.com (free, no card), create a project in AWS Europe (London), Postgres at its default major version. Task 5 tells you which connection strings to copy into Secret Manager. *Check:* the project's dashboard opens. **Done 2026-11-29** (Jeff).
- [x] **Before task 5 — run the setup commands task 5 gives you.** Task 5 writes `docs/deploy.md` with the exact `gcloud` commands (enable APIs, create the service account, Workload Identity Federation for GitHub Actions, create the secrets) and you run them in Cloud Shell. Claude can't run them: it has no access to your Google account. *Check:* the commands' check steps in `docs/deploy.md`. **Done 2026-11-30:** Jeff ran steps 1–10. The first deploy on merge of [PR #9](https://github.com/TrapVector/ArcadeHub/pull/9) was green (build, migrate, deploy), and its public log held no service URL or project number.
- [x] **Before task 5 ends — add the connector in Claude.** claude.ai → Settings → Connectors → Add custom connector: the service URL ending `/mcp`, then, in the dialog that follows, the bearer token from Secret Manager as an `Authorization` request header (`Bearer <token>`). Task 5's final message gives exact steps. Custom connectors need a paid Claude plan. *Check:* in a new chat, "Call the ArcadeHub catalogue tool" returns a result. **Done 2026-11-30:** the request headers are in a second dialog after name and URL; `catalogue` answered in a new chat, and requests without the right token get 401.
- [ ] **Before task 6 — exports to hand.** One recent Beyonk export and one SumUp export covering the same week, kept on your machine (never in the repo). The session asks you to read out the column headers only, then you run, or let the session run, the first import.
- [ ] **Before task 6 merges — the import token.** Run `docs/deploy.md` step 16's first two blocks in Cloud Shell: it creates `import-token` and lets the service read it. The deploy fails without it. *Check:* step 16's check.
- [ ] **After task 6 merges — `hub import` on your machine.** Follow `setup/local-setup.md` (uv in WSL, `.env` with the URL and token from step 16), then run the first import. *Check:* `catalogue` shows the import's coverage.
- [ ] **After task 6 merges — imports from Claude sessions** (you've said yes). Add the import token as a network secret and `ARCADEHUB_URL` as a variable on the `arcadehub` cloud environment: `setup/local-setup.md`, "In a Claude session". The network proxy injects the token, so sessions never see it. *Check:* a session's first import prints its counts.
- [ ] **Before task 7 — GitHub token for failure issues.** github.com → Settings → Developer settings → Fine-grained tokens: repository access to this repo only, permission Issues: read and write, nothing else. Store it in Secret Manager as `github-issues-token` (`docs/deploy.md`, step 11 gives the command). *Check:* the secret exists; task 7's test issue appears.
- [x] **Before task 8 — Meta app and system user.** **Done 2026-12-01** (Jeff; the business portfolio and every asset in it are Jeff's own). Steps, from Meta's developer docs read on 2026-12-01 (Business Settings' button names may differ slightly):
  - App: `developers.facebook.com/apps/creation` → name `ArcadeHub` → connect the business portfolio that owns the Page, Instagram account and ad account. No App Review: the app only reads the business's own assets. Add the permissions below to the app by customizing its use cases (`read_insights` sits with the Page use case). Meta can take several minutes to offer a newly added permission: wait and reopen the token dialog, don't add it again.
  - System user: Business Settings → Users → System users → Add, `arcadehub-sync`, role Employee. Assign assets with view-only access: the Page and the Instagram account (insights), the ad account (performance), and the app.
  - Token: Generate new token → the ArcadeHub app → expiry Never (Jeff, 2026-12-01; reviewed in the end-of-milestone security pass) → only `read_insights`, `pages_show_list`, `pages_read_engagement`, `instagram_basic`, `instagram_manage_insights`, `ads_read`. Read-only on purpose (spec R7.8). Meta shows the token once.
  - Store it as `meta-token`, and the app secret (App settings → Basic) as `meta-app-secret`, at a prompt that doesn't echo: `docs/deploy.md` step 17.
  - *Check:* `docs/deploy.md` step 17's check prints `1` and `true` (one Page, with a linked Instagram account). Passed 2026-12-01.
- [ ] **Before task 9 — Meta webhook.** In the Meta app: Webhooks → Instagram → subscribe to `story_insights` with the callback URL and verify token task 9 gives. *Check:* Meta shows the subscription as active.
- [ ] **Before task 12 — approve the upstream-watch scheduled task.** Task 12 proposes a monthly scheduled Claude Code session; you approve it.

## Before later milestones

- **M2:** Google Ads API access approved (applied above); Google Ads OAuth refresh token; Good Till API credentials (and Vendor-Id if needed); Beyonk webhook signing secret; ChatGPT Ads Advertiser API key (Ads Manager → Settings, separate from any model API key).
- **M3:** Reddit developer app in Reddit Business Manager (verified business admin), OAuth refresh token with `adsread`.

## Secrets

All production secrets live in Google Secret Manager, in the ArcadeHub project. Grouped to stay close to the free allowance (6 active versions); the seventh, `db-owner-url`, and the eighth, `github-issues-token`, cost about $0.06 a month each (Secret Manager pricing, read 2026-11-29). Never in the repo, an issue, a PR or a chat.

| Secret | What | Needed from | Who can see it |
| :- | :- | :- | :- |
| `db-urls` | Neon connection strings for the three logins (`reader`, `context`, `ingest`), as one JSON value | Task 5 | The service's and the sync job's (`arcadehub-sync`) service accounts; Jeff |
| `db-owner-url` | Neon owner's direct connection string, for migrations | Task 5 | The migrate job's service account only; Jeff |
| `mcp-token` | Bearer token for the Claude connector | Task 5 | The service; Jeff (pastes it into Claude's connector settings) |
| `import-token` | Token for `/import` | Task 6 | The service; Jeff's local `.env`; the cloud environment's credential store if sessions import |
| `github-issues-token` | Fine-grained token, Issues only, this repo | Task 7 | The sync job's service account (`arcadehub-sync`) |
| `meta-token` | System user token | Task 8 | The job's service account |
| `meta-app-secret` | App secret, for webhook signatures | Task 9 | The service |

GitHub Actions holds no secret values: it authenticates to Google Cloud by Workload Identity Federation. The project ID, the identity provider name and the deploy service account's email are repository **secrets**, not variables: they contain or lead to the project number, which is part of the service's URL, and the URL is secret (spec §0). Actions masks secrets in its logs.

## Devices for testing

Not applicable: there's no UI. Jeff tests by asking real questions in claude.ai (desktop and phone) and spot-checking answers against each platform's own UI. What the cloud can't test: whether answers match the real platforms, and whether they're useful.
