"""docs/deploy.md agrees with the workflow, the secrets adapter and the Neon script.

Jeff runs the doc by hand, so a name that drifts between them fails only in production.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = (ROOT / "docs/deploy.md").read_text()
WORKFLOW = (ROOT / ".github/workflows/deploy.yml").read_text()


def test_github_secrets_named_in_the_doc_are_the_ones_the_workflow_reads() -> None:
    used = set(re.findall(r"secrets\.(\w+)", WORKFLOW))
    assert used == {
        "GCP_PROJECT_ID",
        "GCP_WORKLOAD_IDENTITY_PROVIDER",
        "GCP_DEPLOY_SERVICE_ACCOUNT",
    }
    for name in used:
        assert f'echo "{name} = ' in DOC, name


def test_secret_manager_secrets_the_workflow_mounts_are_created_and_granted() -> None:
    mounted = set(re.findall(r"=([a-z-]+):latest", WORKFLOW))
    assert mounted == {
        "db-owner-url",
        "mcp-token",
        "import-token",
        "db-urls",
        "github-issues-token",
        "meta-token",
    }
    for secret in mounted:
        assert f"gcloud secrets create {secret} " in DOC, secret
    assert "for s in mcp-token import-token db-urls; do" in DOC
    # Step 16 adds it for a project set up before task 6.
    assert "gcloud secrets add-iam-policy-binding import-token " in DOC
    assert "add-iam-policy-binding db-owner-url" in DOC
    assert "for s in db-urls github-issues-token; do" in DOC
    # Step 17 (task 8): the sync job reads the Meta token.
    assert "gcloud secrets add-iam-policy-binding meta-token " in DOC


def test_service_accounts_the_workflow_uses_are_created() -> None:
    used = set(re.findall(r"(arcadehub-[a-z]+)@\$PROJECT", WORKFLOW))
    assert used == {"arcadehub-service", "arcadehub-migrate", "arcadehub-sync"}
    assert "for sa in arcadehub-service arcadehub-migrate arcadehub-deploy; do" in DOC
    assert "gcloud iam service-accounts create arcadehub-sync " in DOC
    assert 'SYNC_SA="arcadehub-sync@$PROJECT_ID.iam.gserviceaccount.com"' in DOC


def test_the_scheduler_runs_the_sync_job_daily_at_five_london_time() -> None:
    assert "SYNC_JOB: arcadehub-sync" in WORKFLOW
    create = re.search(r"gcloud scheduler jobs create http (.+?)\n\n", DOC, re.S)
    assert create is not None
    command = create.group(1)
    assert '--schedule="0 5 * * *"' in command
    assert '--time-zone="Europe/London"' in command
    assert "/jobs/arcadehub-sync:run" in command
    assert '--oauth-service-account-email="$SCHEDULER_SA"' in command
    assert "gcloud run jobs add-iam-policy-binding arcadehub-sync " in DOC
    assert "--role=roles/run.invoker" in DOC


def test_the_alert_watches_the_sync_job_that_the_workflow_deploys() -> None:
    assert r"resource.label.job_name=\"arcadehub-sync\"" in DOC
    assert "run.googleapis.com/job/completed_execution_count" in DOC


def test_the_forced_failure_check_uses_the_flag_the_cli_has() -> None:
    from arcadehub.cli.main import build_parser

    match = re.search(r"--args=(sync,--scheduled,--force-failure)", DOC)
    assert match is not None
    args = build_parser().parse_args(match.group(1).split(","))
    assert (args.command, args.scheduled, args.force_failure) == ("sync", True, True)


def test_identity_provider_trusts_only_deploy_yml_on_main() -> None:
    condition = re.search(r'--attribute-condition="([^"]+)"', DOC)
    assert condition is not None
    assert condition.group(1) == (
        "assertion.repository_id=='$REPO_ID' && assertion.repository_owner_id=='$OWNER_ID' "
        "&& assertion.ref=='refs/heads/main' && assertion.workflow_ref=="
        "'TrapVector/ArcadeHub/.github/workflows/deploy.yml@refs/heads/main'"
    )
    assert (ROOT / ".github/workflows/deploy.yml").exists()
    assert "providers/arcadehub-deploy" in DOC
    assert "workloadIdentityPools/github/attribute.repository_id/$REPO_ID" in DOC


def test_repository_region_and_names_match_the_workflow() -> None:
    assert "REGION: europe-west2" in WORKFLOW
    assert "REGION=europe-west2" in DOC
    assert "REPOSITORY: arcadehub" in WORKFLOW
    assert "gcloud artifacts repositories create arcadehub " in DOC


def test_deploy_account_gets_cloud_run_developer_not_admin() -> None:
    assert "--role=roles/run.developer" in DOC
    assert "roles/run.admin" not in DOC
    assert "roles/owner" not in DOC
    assert "roles/editor" not in DOC


def test_public_access_is_turned_on_by_jeff_once_with_the_invoker_check() -> None:
    assert 'gcloud run services update arcadehub --region="$REGION" --no-invoker-iam-check' in DOC
    assert "allUsers" not in DOC
    assert "allow-unauthenticated" not in DOC


def test_the_doc_runs_the_neon_script_commands_that_exist() -> None:
    script = (ROOT / "scripts/neon_logins.py").read_text()
    for command in re.findall(r"neon_logins\.py (\S+)", DOC):
        assert f'argv == ["{command}"]' in script, command


def test_no_secret_is_shown_by_the_setup_commands() -> None:
    # Values go from the shell into Secret Manager through pipes; only the token step
    # for the connector reads one out, on purpose.
    reads = re.findall(r"gcloud secrets versions access latest --secret=([\w-]+)", DOC)
    assert reads.count("db-owner-url") == 1  # into ARCADEHUB_DATABASE_URL, not shown
    assert reads.count("mcp-token") == 2  # the connector's header; step 16's 401 check
    assert reads.count("import-token") == 1  # copied into .env on Jeff's machine
    assert 'export ARCADEHUB_DATABASE_URL="$(gcloud secrets versions access' in DOC
    assert "read -rs" in DOC


def test_step_1_sets_every_variable_later_steps_use() -> None:
    # Step 1 is pasted again after a Cloud Shell restart, so it must set them all.
    step1 = DOC.split("## 1. Start the shell", 1)[1].split("## 2.", 1)[0]
    for name in ("PROJECT_ID", "PROJECT_NUMBER", "REGION", "DEPLOY_SA"):
        assert f"\n{name}=" in step1, name
        assert f"${name}" in DOC.split("## 2.", 1)[1] or f'"${{{name}}}"' in DOC, name


def test_the_clone_takes_a_branch_so_steps_can_run_before_a_merge() -> None:
    # A shallow clone tracks one branch only; naming it avoids a fetch-and-checkout dance.
    assert 'git clone --depth 1 --branch "$BRANCH" ' in DOC
    assert "\nBRANCH=main " in DOC


def _bash_blocks(text: str) -> list[str]:
    return re.findall(r"```bash\n(.*?)```", text, re.S)


def _gcloud_commands(block: str) -> list[str]:
    joined = re.sub(r"\\\n\s*", " ", block)
    return [line.strip() for line in joined.splitlines() if line.strip().startswith("gcloud ")]


CREATES = ("gcloud iam service-accounts create", "gcloud services enable")


def test_a_new_account_or_api_is_never_used_in_the_same_block() -> None:
    # CLAUDE.md: Google can take a minute or two before a new service account or API
    # can be used (deploy step 13 failed that way on 2026-11-30). A block that creates
    # one holds only creates, so Jeff is told to wait before the commands that use it.
    creating = [b for b in _bash_blocks(DOC) if any(c in b for c in CREATES)]
    assert creating
    for block in creating:
        for command in _gcloud_commands(block):
            assert command.startswith(CREATES), command


def test_the_block_after_a_create_is_preceded_by_a_wait() -> None:
    parts = re.split(r"```bash\n.*?```", DOC, flags=re.S)
    blocks = _bash_blocks(DOC)
    for i, block in enumerate(blocks[:-1]):
        if any(c in block for c in CREATES) and i + 1 < len(parts) - 1:
            between = parts[i + 1]
            if "\n## " in between:
                continue  # the next block is in a later step
            assert "Wait a minute or two" in between, block


def test_the_creating_block_rule_fails_on_a_chained_create_and_use() -> None:
    bad = (
        "```bash\ngcloud iam service-accounts create x\n"
        "gcloud run jobs add-iam-policy-binding j --member=serviceAccount:x\n```"
    )
    (block,) = _bash_blocks(bad)
    assert not all(c.startswith(CREATES) for c in _gcloud_commands(block))
