#!/bin/bash
# Installs project dependencies in Claude Code cloud sessions.
# Runs from the SessionStart hook in .claude/settings.json. Does nothing on local machines.
# Heavy, rarely changing things (Postgres server, gitleaks) come from the cloud
# environment's setup script instead (see setup/cloud-environment.md).

if [ "$CLAUDE_CODE_REMOTE" != "true" ]; then
  exit 0
fi

cd "$CLAUDE_PROJECT_DIR" || exit 1

# Nothing to install until milestone 1 task 1 (scaffold) creates pyproject.toml.
if [ ! -f pyproject.toml ]; then
  exit 0
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "WARNING: uv is not installed; see setup/cloud-environment.md (setup script)."
  exit 0
fi

hashes=.venv/.cloud-install.sha256

# Re-sync only when the lockfile, project file or this script changed.
if ! sha256sum --check --status "$hashes" 2>/dev/null; then
  rm -f "$hashes"
  if uv sync --frozen; then
    sha256sum scripts/cloud-install.sh pyproject.toml uv.lock > "$hashes" 2>/dev/null || rm -f "$hashes"
  else
    echo "WARNING: uv sync failed; check the network allowlist (see setup/cloud-environment.md)."
  fi
fi

exit 0
