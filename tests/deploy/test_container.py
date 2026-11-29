"""Guards the container (Dockerfile, .dockerignore) without building it.

The build itself was run by hand in the task 5 session; CI doesn't build the image (the
deploy workflow does). These pin what the service and job depend on.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text()
DOCKERIGNORE = (ROOT / ".dockerignore").read_text().splitlines()
CHECK_WORKFLOW = (ROOT / ".github/workflows/check.yml").read_text()


def _instructions(name: str) -> list[str]:
    return [line for line in DOCKERFILE.splitlines() if line.startswith(f"{name} ")]


def test_base_images_are_python_312_pinned_by_digest() -> None:
    froms = _instructions("FROM")
    assert len(froms) == 2
    for line in froms:
        assert re.match(r"^FROM python:3\.12-slim-\w+@sha256:[0-9a-f]{64}( AS \w+)?$", line), line


def test_uv_version_matches_ci() -> None:
    ci = re.search(r'version: "(\d+\.\d+\.\d+)"', CHECK_WORKFLOW)
    assert ci is not None
    assert f"uv=={ci.group(1)}" in DOCKERFILE


def test_install_is_frozen_without_dev_dependencies() -> None:
    syncs = [line for line in _instructions("RUN") if "uv sync" in line]
    assert syncs, "no uv sync"
    assert all("--frozen" in s and "--no-dev" in s for s in syncs)


def test_migrations_sit_next_to_src_for_hub_migrate() -> None:
    # db/migrate.py finds migrations/ three levels above itself: /app with an editable
    # install of /app/src.
    assert "COPY src ./src" in DOCKERFILE
    assert "COPY migrations ./migrations" in DOCKERFILE
    assert "--no-editable" not in DOCKERFILE
    assert _instructions("WORKDIR")[-1] == "WORKDIR /app"


def test_runs_as_a_non_root_user() -> None:
    users = _instructions("USER")
    assert users
    assert users[-1] not in ("USER root", "USER 0")


def test_service_listens_on_all_interfaces_at_cloud_runs_port() -> None:
    (cmd,) = _instructions("CMD")
    assert "python -m arcadehub.server" in cmd
    assert "--host 0.0.0.0" in cmd
    assert "${PORT:-8080}" in cmd
    assert cmd.count("exec ") == 1  # the server gets the stop signal, not sh


def test_build_context_is_an_allow_list() -> None:
    lines = [line for line in DOCKERIGNORE if line and not line.startswith("#")]
    assert lines[0] == "*"
    allowed = {line.removeprefix("!").rstrip("/") for line in lines if line.startswith("!")}
    assert allowed == {"pyproject.toml", "uv.lock", "README.md", "src", "migrations"}
