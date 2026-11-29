# Cloud environment setup

Every Claude Code cloud session on this repo uses one named environment. Milestone 1 task 1 proposes it through the session's environment tools, with a setup script it has tested, and Jeff approves the exact settings in the prompt. If that isn't possible, create it by hand at claude.ai/code → environment selector (under the message box) → **New environment**, with the settings below. Settings move around in the product; if a step doesn't match what you see, ask a session "How do I set up a cloud environment?" and it can read the current documentation.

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
```

- `github.com`, `objects.githubusercontent.com`: the gitleaks release download in the setup script.
- `docs.astral.sh`: uv and ruff docs.
- `gofastmcp.com`, `modelcontextprotocol.io`: FastMCP and MCP protocol docs. FastMCP's API changes between versions, so sessions read the docs for the pinned version (stage 5 decision).
- `developers.facebook.com`: Meta Graph, Instagram and Marketing API docs and changelogs. The M0 session couldn't reach it.
- `cloud.google.com`, `neon.com`: deploy and pricing docs.
- `www.postgresql.org`: Postgres docs, and the PGDG apt repository if the setup script needs a newer major version than the base image's.

Deliberately **not** allowed: the production APIs (`graph.facebook.com` and the others). Sessions build against synthetic fixtures and never touch real data. The one exception is optional: if Jeff wants sessions to run imports (spec R5.9), the service's host is added and the import token saved for it through the environment's credential form. The host is a secret (spec §0), so it lives only in the environment settings, never in this file.

If an install still fails, the error names the host it tried; add that host here and in the environment.

Later milestones add docs hosts as sources arrive: `developers.google.com` (Google Ads, M2), `apidoc.thegoodtill.com` (M2), the OpenAI Ads and Beyonk docs hosts (M2), and Reddit's ads API docs (M3).

## 3. Environment variables

```
CI=true
BASH_DEFAULT_TIMEOUT_MS=600000
BASH_MAX_TIMEOUT_MS=1200000
```

`CI=true` makes tools behave non-interactively. The timeouts give the test suite and end-to-end runs room (the default is 2 minutes per command).

No secrets here: environment variables are stored in plain text. The only credential a session may hold is the optional import token above, saved through the credential form.

## 4. Setup script

Runs as root when a session's machine is built fresh, before Claude starts. Task 1 writes and tests it, then proposes it with the environment. It installs:

- a Postgres server at Neon's major version, for the database tests (`make test`);
- gitleaks, pinned to an exact version, for `make secrets`;
- uv, if the base image doesn't have it.

Project dependencies are installed by the SessionStart hook (`scripts/cloud-install.sh`) instead, so they follow `uv.lock`.

## 5. Check it works

After task 1 is merged, start a throwaway session on the repo with this environment and ask:

> Run `make check` and show me the summary lines.

A pass shows lint, types, tests, the end-to-end MCP test and the secret scan all passing. If it fails with a connection or "command not found" error, the setup script didn't install something (Postgres, gitleaks); if it fails with a blocked host, add the host in section 2.

## What runs in the cloud

Each session gets a fresh Linux machine. It can install packages, run Postgres, run the test suite and the MCP server locally, and read docs on the allowed hosts. It can't reach production data or Google Cloud (on purpose), and it can't tell whether an answer matches the real platforms: that's Jeff's spot check.
