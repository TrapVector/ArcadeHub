"""Guards .github/workflows/deploy.yml: its logs are public (spec §0), and it deploys.

Task 5's "Done when": the workflow never echoes secrets, and the service has the
expected flags. Also: it deploys only what check passed on main, migrates before
the service, and can't change who may call the service.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ROOT / ".github/workflows/deploy.yml"


def _load() -> dict[str, Any]:
    data = yaml.safe_load(WORKFLOW_PATH.read_text())
    assert isinstance(data, dict)
    # YAML 1.1 reads the key `on` as True.
    if True in data:
        data["on"] = data.pop(True)
    return data


WORKFLOW = _load()
STEPS: list[dict[str, Any]] = WORKFLOW["jobs"]["deploy"]["steps"]
RUN_STEPS = [s for s in STEPS if "run" in s]


def _commands(script: str) -> list[str]:
    """Shell commands in a run script, with backslash continuations joined."""
    joined = re.sub(r"\\\n\s*", " ", script)
    return [line.strip() for line in joined.splitlines() if line.strip()]


ALL_COMMANDS = [c for s in RUN_STEPS for c in _commands(s["run"])]


def _command(prefix: str) -> str:
    (match,) = [c for c in ALL_COMMANDS if c.startswith(prefix)]
    return match


MIGRATE_DEPLOY = 'gcloud run jobs deploy "$MIGRATE_JOB"'
SYNC_DEPLOY = 'gcloud run jobs deploy "$SYNC_JOB"'


def _flag(command: str, name: str) -> str:
    m = re.search(rf"{re.escape(name)}[ =](\"[^\"]*\"|\S+)", command)
    assert m is not None, f"{name} missing from: {command}"
    return m.group(1).strip('"')


# --- when it runs ------------------------------------------------------------------


def test_runs_only_after_check_completes_on_main() -> None:
    assert WORKFLOW["on"] == {
        "workflow_run": {"workflows": ["check"], "types": ["completed"], "branches": ["main"]}
    }
    condition = " ".join(WORKFLOW["jobs"]["deploy"]["if"].split())
    assert "github.event.workflow_run.conclusion == 'success'" in condition
    assert "github.event.workflow_run.event == 'push'" in condition
    assert "github.event.workflow_run.head_branch == 'main'" in condition


def test_deploys_the_commit_check_passed() -> None:
    checkout = STEPS[0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {
        "ref": "${{ github.event.workflow_run.head_sha }}",
        "persist-credentials": False,
    }


def test_permissions_are_read_and_an_id_token_only() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read", "id-token": "write"}
    assert "permissions" not in WORKFLOW["jobs"]["deploy"]


def test_every_action_is_pinned_by_commit() -> None:
    for step in STEPS:
        if "uses" in step:
            assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", step["uses"]), step["uses"]


# --- public logs (spec §0) ---------------------------------------------------------


def test_secrets_reach_scripts_only_through_env() -> None:
    # A ${{ secrets.X }} inside run: is pasted into the script text itself.
    for step in RUN_STEPS:
        assert "secrets." not in step["run"], step["name"]


def test_auth_uses_workload_identity_from_repository_secrets() -> None:
    (auth,) = [s for s in STEPS if s.get("uses", "").startswith("google-github-actions/auth@")]
    assert auth["with"] == {
        "workload_identity_provider": "${{ secrets.GCP_WORKLOAD_IDENTITY_PROVIDER }}",
        "service_account": "${{ secrets.GCP_DEPLOY_SERVICE_ACCOUNT }}",
    }
    assert "credentials_json" not in WORKFLOW_PATH.read_text()


def test_project_id_comes_from_a_secret_not_a_variable() -> None:
    text = WORKFLOW_PATH.read_text()
    assert "vars." not in text
    for step in RUN_STEPS:
        if "$PROJECT" in step["run"]:
            assert step["env"]["PROJECT"] == "${{ secrets.GCP_PROJECT_ID }}"


@pytest.mark.parametrize("banned", ["set -x", "printenv", "env |", "cat ", "--log-http"])
def test_nothing_prints_the_environment(banned: str) -> None:
    for command in ALL_COMMANDS:
        assert banned not in command, command


def test_the_only_echo_writes_to_github_env() -> None:
    for command in ALL_COMMANDS:
        if command.startswith("echo"):
            assert command.endswith('>> "$GITHUB_ENV"'), command


def test_every_gcloud_and_push_discards_both_output_streams() -> None:
    # gcloud writes status messages to stderr, among them "Service URL: …" and console
    # links with the project number (spec §0). Masking catches neither, so both streams
    # go, and gcloud is told not to write them at all.
    for command in ALL_COMMANDS:
        if command.startswith(("gcloud ", "docker push")):
            assert command.endswith(">/dev/null 2>&1"), command
        if command.startswith("gcloud "):
            assert "--no-user-output-enabled" in command.split(), command


def test_actions_never_runs_hub_or_touches_data() -> None:
    # CLAUDE.md: never run ingest or import in GitHub Actions; migrations run in Cloud Run.
    for command in ALL_COMMANDS:
        assert not command.startswith(("hub", "uv run", "python", "psql")), command
    text = WORKFLOW_PATH.read_text()
    assert "hub sync" not in text
    assert "hub import" not in text


# --- what it deploys ---------------------------------------------------------------


def test_migrates_and_waits_before_deploying_the_service_then_the_sync_job() -> None:
    steps = (MIGRATE_DEPLOY, "gcloud run jobs execute", "gcloud run deploy", SYNC_DEPLOY)
    seen = [p for c in ALL_COMMANDS for p in steps if c.startswith(p)]
    assert seen == list(steps)
    assert "--wait" in _command("gcloud run jobs execute")
    assert '"$MIGRATE_JOB"' in _command("gcloud run jobs execute")


def test_the_sync_job_is_deployed_but_never_run_here() -> None:
    executes = [c for c in ALL_COMMANDS if c.startswith("gcloud run jobs execute")]
    assert all("$SYNC_JOB" not in c for c in executes)


def test_sync_job_runs_one_task_per_scheduled_source_with_the_ingest_secrets() -> None:
    from arcadehub.sync.registry import SCHEDULED

    job = _command(SYNC_DEPLOY)
    assert WORKFLOW["env"]["SYNC_JOB"] == "arcadehub-sync"
    assert _flag(job, "--command") == "hub"
    assert _flag(job, "--args") == "sync,--scheduled"
    assert _flag(job, "--tasks") == str(len(SCHEDULED))
    assert _flag(job, "--max-retries") == "0"
    assert _flag(job, "--region") == "$REGION"
    assert _flag(job, "--service-account").startswith("arcadehub-sync@")
    assert _flag(job, "--set-secrets") == (
        "ARCADEHUB_DB_URLS=db-urls:latest,ARCADEHUB_GITHUB_TOKEN=github-issues-token:latest,"
        "ARCADEHUB_META_TOKEN=meta-token:latest"
    )


def test_migrate_job_runs_hub_migrate_as_the_owner_only() -> None:
    job = _command(MIGRATE_DEPLOY)
    assert _flag(job, "--command") == "hub"
    assert _flag(job, "--args") == "migrate"
    assert _flag(job, "--set-secrets") == "ARCADEHUB_DATABASE_URL=db-owner-url:latest"
    assert _flag(job, "--service-account").startswith("arcadehub-migrate@")
    assert _flag(job, "--max-retries") == "0"
    assert _flag(job, "--region") == "$REGION"


def test_service_has_the_agreed_flags() -> None:
    service = _command("gcloud run deploy")
    assert WORKFLOW["env"] == {
        "REGION": "europe-west2",
        "REPOSITORY": "arcadehub",
        "SERVICE": "arcadehub",
        "MIGRATE_JOB": "arcadehub-migrate",
        "SYNC_JOB": "arcadehub-sync",
    }
    assert _flag(service, "--region") == "$REGION"
    assert _flag(service, "--service-account").startswith("arcadehub-service@")
    assert _flag(service, "--set-secrets") == (
        "ARCADEHUB_MCP_TOKEN=mcp-token:latest,ARCADEHUB_IMPORT_TOKEN=import-token:latest,"
        "ARCADEHUB_DB_URLS=db-urls:latest"
    )
    assert _flag(service, "--min-instances") == "0"
    assert _flag(service, "--max-instances") == "2"
    assert _flag(service, "--cpu") == "1"
    assert _flag(service, "--memory") == "512Mi"
    assert "--cpu-throttling" in service.split()


def test_only_the_migrate_job_holds_the_owner_login() -> None:
    assert "db-owner-url" not in _command("gcloud run deploy")
    assert "db-owner-url" not in _command(SYNC_DEPLOY)


@pytest.mark.parametrize(
    "banned",
    [
        "allow-unauthenticated",
        "invoker-iam-check",
        "set-iam-policy",
        "add-iam-policy-binding",
        "remove-iam-policy-binding",
    ],
)
def test_workflow_never_changes_who_may_call_the_service(banned: str) -> None:
    # Jeff sets that once from Cloud Shell; the deploy account can't (Cloud Run Developer).
    assert banned not in WORKFLOW_PATH.read_text()
