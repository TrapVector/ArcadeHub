#!/bin/bash
# Setup script for the `arcadehub` Claude Code cloud environment (setup/cloud-environment.md, section 4).
# Runs as root when a session's machine is built fresh. Installs what make check needs
# outside uv.lock: Postgres server binaries at Neon's default major version, gitleaks, uv.
# Idempotent. Keep in sync with the copy stored on the environment.
set -euo pipefail

PG_MAJOR=18
GITLEAKS_VERSION=8.30.1
GITLEAKS_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb

# Postgres server from the PGDG apt repository. No cluster is created or started:
# the test fixture runs its own throwaway server (tests/conftest.py).
if [ ! -x "/usr/lib/postgresql/$PG_MAJOR/bin/initdb" ]; then
  apt-get update -qq
  apt-get install -y -qq postgresql-common ca-certificates curl
  mkdir -p /etc/postgresql-common/createcluster.d
  echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.d/no-main.conf
  install -d /usr/share/postgresql-common/pgdg
  curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc
  . /etc/os-release
  echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt $VERSION_CODENAME-pgdg main" > /etc/apt/sources.list.d/pgdg.list
  apt-get update -qq
  apt-get install -y -qq "postgresql-$PG_MAJOR"
fi

# gitleaks, pinned and checksum-verified.
if ! gitleaks version 2>/dev/null | grep -qx "$GITLEAKS_VERSION"; then
  tmp=$(mktemp -d)
  curl -fsSL -o "$tmp/gl.tgz" "https://github.com/gitleaks/gitleaks/releases/download/v$GITLEAKS_VERSION/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
  echo "$GITLEAKS_SHA256  $tmp/gl.tgz" | sha256sum --check --quiet
  tar -xzf "$tmp/gl.tgz" -C "$tmp" gitleaks
  install -m 0755 "$tmp/gitleaks" /usr/local/bin/gitleaks
  rm -rf "$tmp"
fi

# uv, if the base image doesn't have it.
if ! command -v uv >/dev/null 2>&1 && [ ! -x /root/.local/bin/uv ]; then
  python3 -m pip install --quiet --break-system-packages uv
fi

echo "cloud-setup: postgres $PG_MAJOR, gitleaks $GITLEAKS_VERSION, $(uv --version 2>/dev/null || /root/.local/bin/uv --version)"
