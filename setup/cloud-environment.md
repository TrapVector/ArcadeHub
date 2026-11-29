# Cloud environment setup

Every Claude Code cloud session on this repo uses one named environment, `arcadehub`. Jeff created it by hand before milestone 1 task 1; task 1 added its setup script and the PGDG apt host through the session's environment tools, with Jeff approving each change in the prompt. To rebuild it from scratch, create it at claude.ai/code → environment selector (under the message box) → **New environment**, with the settings below. Settings move around in the product; if a step doesn't match what you see, ask a session "How do I set up a cloud environment?" and it can read the current documentation.

## 1. Name

`arcadehub` (personal, linked to `TrapVector/ArcadeHub`).

## 2. Network access

Limited, with **package managers allowed** (PyPI, apt mirrors) and these hosts:

```
github.com
objects.githubusercontent.com
docs.astral.sh
gofastmcp.com
modelcontextprotocol.io
developers.facebook.com
cloud.google.com
neon.com
www.postgresql.org
apt.postgresql.org
developers.google.com
apidoc.thegoodtill.com
developers.openai.com
www.gov.uk
```

- `github.com`, `objects.githubusercontent.com`: the gitleaks release download in the setup script.
- `docs.astral.sh`: uv and ruff docs.
- `gofastmcp.com`, `modelcontextprotocol.io`: FastMCP and MCP protocol docs. FastMCP's API changes between versions, so sessions read the docs for the pinned version (stage 5 decision).
- `developers.facebook.com`: Meta Graph, Instagram and Marketing API docs and changelogs. The M0 session couldn't reach it.
- `cloud.google.com`, `neon.com`: deploy and pricing docs.
- `www.postgresql.org`: Postgres docs, and the PGDG apt repository's signing key.
- `apt.postgresql.org`: the PGDG apt repository. The base image ships Postgres 16; Neon's default is 18, so the setup script installs it from here.
- `developers.google.com`: Google Ads API docs (M2).
- `apidoc.thegoodtill.com`: Good Till API docs (M2).
- `developers.openai.com`: OpenAI (ChatGPT) Ads docs (M2).
- `www.gov.uk`: the published bank-holidays JSON and its docs (M1 tasks 2 and 7).

Deliberately **not** allowed: the production APIs (`graph.facebook.com` and the others). Sessions build against synthetic fixtures and never touch real data. The one exception is optional: if Jeff wants sessions to run imports (spec R5.9), the service's host is added and the import token saved for it through the environment's credential form. The host is a secret (spec §0), so it lives only in the environment settings, never in this file.

If an install still fails, the error names the host it tried; add that host here and in the environment.

Later milestones add docs hosts as sources arrive: the Beyonk docs host (M2) and Reddit's ads API docs (M3).

## 3. Environment variables

```
CI=true
BASH_DEFAULT_TIMEOUT_MS=600000
BASH_MAX_TIMEOUT_MS=1200000
```

`CI=true` makes tools behave non-interactively. The timeouts give the test suite and end-to-end runs room (the default is 2 minutes per command).

No secrets here: environment variables are stored in plain text. The only credential a session may hold is the optional import token above, saved through the credential form.

## 4. Setup script

Runs as root when a session's machine is built fresh, before Claude starts. The script is `scripts/cloud-setup.sh`; the environment stores a copy, so when you change one, change the other (paste the file into the environment's setup script field, or ask a session to update the environment). It installs:

- Postgres 18 server binaries (Neon's default major version) from the PGDG apt repository, for the database tests. It creates no cluster and starts no server: the test fixture starts its own throwaway server per run (`tests/conftest.py`).
- gitleaks 8.30.1, checksum-verified, for `make secrets`.
- uv, if the base image doesn't have it (from PyPI).

Each step is skipped if already done, so the script is safe to re-run. It takes about 25 seconds on a fresh machine.

When Neon's default major version changes, update `PG_MAJOR` in the script, `NEON_PG_MAJOR` in `tests/conftest.py` and the Postgres image in `.github/workflows/check.yml` together. The fixture's version test fails if they drift.

Project dependencies are installed by the SessionStart hook (`scripts/cloud-install.sh`) instead, so they follow `uv.lock`.

## 5. Check it works

After task 1 is merged, start a throwaway session on the repo with this environment and ask:

> Run `make check` and show me the summary lines.

A pass shows lint, types, tests, the end-to-end MCP test and the secret scan all passing. If it fails with a connection or "command not found" error, the setup script didn't install something (Postgres, gitleaks); if it fails with a blocked host, add the host in section 2.

## What runs in the cloud

Each session gets a fresh Linux machine. It can install packages, run Postgres, run the test suite and the MCP server locally, and read docs on the allowed hosts. It can't reach production data or Google Cloud (on purpose), and it can't tell whether an answer matches the real platforms: that's Jeff's spot check.
