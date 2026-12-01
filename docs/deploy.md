# Deploy

How ArcadeHub runs on Google Cloud, and the one-off setup Jeff does in **Cloud Shell** (console.cloud.google.com, the `>_` button at the top right). Claude can't run these: it has no access to the Google account. After setup, every merge to `main` deploys by itself (`.github/workflows/deploy.yml`).

Written in M1 task 5 from Google's and Neon's docs as they read on 2026-11-29. Decisions behind it: `docs/decisions.md`, 2026-11-29, task 5.

**Never paste a secret into a chat, an issue, a PR or this repo.** Every step below sends secrets straight from the shell into Secret Manager, without showing them. The service's URL is secret too (spec §0): it stays in Cloud Shell and Claude's connector settings.

## What runs where

| Piece | What it is | Runs as |
| :- | :- | :- |
| `arcadehub` | Cloud Run service: the MCP server on `/mcp` and imports on `/import`, each with its own bearer token, checked by the app. Scales to zero; at most 2 instances. | `arcadehub-service` (reads `mcp-token`, `import-token`, `db-urls`) |
| `arcadehub-migrate` | Cloud Run Job: `hub migrate`, run by every deploy before the service is updated. | `arcadehub-migrate` (reads `db-owner-url`) |
| `arcadehub` (Artifact Registry) | Docker images, one per deployed commit; the 5 newest are kept. | — |
| `arcadehub-sync` | Cloud Run Job: one task per scheduled source, each running `hub sync --scheduled` (task 7; `meta_page` and `instagram` from task 8). Deployed by every merge, run by Cloud Scheduler. No retries. | `arcadehub-sync` (reads `db-urls`, `github-issues-token`, `meta-token`) |
| `arcadehub-sync-daily` | Cloud Scheduler job: runs `arcadehub-sync` at 05:00 Europe/London. | `arcadehub-scheduler` (may run that one job) |
| Failure alert | Cloud Monitoring policy: emails Jeff when an `arcadehub-sync` execution fails (spec R10.3). | — |
| GitHub Actions `deploy` | Builds, pushes, migrates, deploys the service and the sync job. Signs in by Workload Identity Federation: no keys. | `arcadehub-deploy` |
| Neon | Postgres, AWS Europe (London). Logins: `arcadehub_mcp`, `arcadehub_context_login`, `arcadehub_ingest_login`, each in one group role only. | — |

Steps 1–10 were task 5's. Steps 11–15 are task 7's: step 11 before its pull request merges (the deploy needs the sync job's account and secret), the rest after. Step 16 is task 6's. Steps 17 and 18 are task 8's: 17 before its pull request merges, 18 after. The 4-hourly stories scheduler comes in task 9.

## Before you start

- The ArcadeHub project is linked to billing, the £10 budget alert exists, and the Neon project exists in AWS Europe (London) (`docs/before-you-start.md`).
- In Neon: project dashboard → **Connect** → turn **Connection pooling off** → copy the connection string. That's the owner's direct connection, used only for migrations, as Neon's docs recommend for schema changes. The app's logins use the pooled host; their transaction-level locks and `SET LOCAL` work through Neon's pooler. Don't create roles in Neon's **Roles** page: Neon gives those `neon_superuser`. Step 5 makes the logins.

## 1. Start the shell

Every later step uses these variables. If Cloud Shell restarts, paste this block again.

```bash
PROJECT_ID=your-project-id   # the ArcadeHub project's ID, from the console's project picker
gcloud config set project "$PROJECT_ID"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
REGION=europe-west2
DEPLOY_SA="arcadehub-deploy@$PROJECT_ID.iam.gserviceaccount.com"
```

*Check:* `gcloud billing projects describe "$PROJECT_ID" --format='value(billingEnabled)'` prints `True`.

## 2. Turn on the APIs

```bash
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com iam.googleapis.com iamcredentials.googleapis.com \
  sts.googleapis.com cloudresourcemanager.googleapis.com logging.googleapis.com
```

*Check:* `gcloud services list --enabled --format='value(config.name)' | grep -cE '^(run|artifactregistry|secretmanager|iam|iamcredentials|sts|cloudresourcemanager|logging)\.googleapis\.com$'` prints `8`.

## 3. Image repository

```bash
gcloud artifacts repositories create arcadehub --repository-format=docker \
  --location="$REGION" --description="ArcadeHub images"
cat > /tmp/cleanup.json <<'EOF'
[
  {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "any", "olderThan": "1d"}},
  {"name": "keep-newest-5", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 5}}
]
EOF
gcloud artifacts repositories set-cleanup-policies arcadehub --location="$REGION" \
  --policy=/tmp/cleanup.json --no-dry-run
```

The keep policy wins over the delete policy, so the 5 newest images always stay; older ones go within about a day. Storage stays under the free 0.5 GiB.

*Check:* `gcloud artifacts repositories describe arcadehub --location="$REGION" --format='value(format)'` prints `DOCKER`, and `gcloud artifacts repositories list-cleanup-policies arcadehub --location="$REGION"` shows both policies.

## 4. Service accounts

```bash
for sa in arcadehub-service arcadehub-migrate arcadehub-deploy; do
  gcloud iam service-accounts create "$sa" --display-name="$sa"
done
```

Wait a minute or two before the next block: Google can take that long before a new account can be used, and until then commands that use it fail with "does not exist". If one does, wait another minute and run that command again; it's safe to repeat. Don't re-run the create command.

```bash
# The deploy account: deploy and run Cloud Run resources (not change who may call them),
# push images to this one repository, and act as the two runtime accounts.
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/run.developer --condition=None
gcloud artifacts repositories add-iam-policy-binding arcadehub --location="$REGION" \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/artifactregistry.writer
for sa in arcadehub-service arcadehub-migrate; do
  gcloud iam service-accounts add-iam-policy-binding "$sa@$PROJECT_ID.iam.gserviceaccount.com" \
    --member="serviceAccount:$DEPLOY_SA" --role=roles/iam.serviceAccountUser
done
```

The two runtime accounts get nothing at project level: only access to their own secrets, in step 5.

*Check:* `gcloud projects get-iam-policy "$PROJECT_ID" --flatten='bindings[].members' --filter="bindings.members:arcadehub-" --format='value(bindings.role,bindings.members)'` lists only `roles/run.developer` for `arcadehub-deploy`, and nothing for the other two.

## 5. Secrets

Each block reads or makes the value and pipes it straight into Secret Manager. Nothing is shown.

**`mcp-token`**: the connector's bearer token, 32 random bytes.

```bash
openssl rand -base64 32 | tr -d '\n' | gcloud secrets create mcp-token --data-file=-
```

**`import-token`**: the token `hub import` sends to `/import` (spec §5.5), 32 random bytes. Separate from `mcp-token`: neither opens the other's path.

```bash
openssl rand -base64 32 | tr -d '\n' | gcloud secrets create import-token --data-file=-
```

**`db-owner-url`**: the owner's direct connection string from "Before you start". Paste it at the prompt (nothing appears), then press Enter. The script turns on certificate checks (`sslmode=verify-full`).

```bash
BRANCH=main   # a pull request's branch instead, to run these steps before it merges
rm -rf ~/ArcadeHub && git clone --depth 1 --branch "$BRANCH" https://github.com/TrapVector/ArcadeHub.git ~/ArcadeHub
read -rs -p "Neon owner connection string: " NEON_OWNER; echo
printf '%s' "$NEON_OWNER" | python3 ~/ArcadeHub/scripts/neon_logins.py owner-url \
  | gcloud secrets create db-owner-url --data-file=-
unset NEON_OWNER
```

**`db-urls`**: the three logins. The script connects as the owner, creates `arcadehub_mcp`, `arcadehub_context_login` and `arcadehub_ingest_login` with new random passwords (each in its own group role only, the read login with a 15-second statement timeout), and prints their pooled connection strings as one JSON value, which goes straight into the secret.

```bash
export ARCADEHUB_DATABASE_URL="$(gcloud secrets versions access latest --secret=db-owner-url)"
python3 ~/ArcadeHub/scripts/neon_logins.py logins | gcloud secrets create db-urls --data-file=-
unset ARCADEHUB_DATABASE_URL
```

Each run sets new passwords. If `db-urls` already exists (a second run), use `gcloud secrets versions add db-urls --data-file=-` instead of `gcloud secrets create db-urls --data-file=-`, so the secret matches the passwords.

**Who can read which secret:**

```bash
for s in mcp-token import-token db-urls; do
  gcloud secrets add-iam-policy-binding "$s" --role=roles/secretmanager.secretAccessor \
    --member="serviceAccount:arcadehub-service@$PROJECT_ID.iam.gserviceaccount.com"
done
gcloud secrets add-iam-policy-binding db-owner-url --role=roles/secretmanager.secretAccessor \
  --member="serviceAccount:arcadehub-migrate@$PROJECT_ID.iam.gserviceaccount.com"
```

*Check:*
- `gcloud secrets list --format='value(name)'` lists `db-owner-url`, `db-urls`, `import-token`, `mcp-token`.
- The `logins` run printed `Logins ready: arcadehub_mcp, arcadehub_context_login, arcadehub_ingest_login.` It prints that only after checking each login is in its own group only.
- For each secret, `gcloud secrets get-iam-policy <name> --format='value(bindings.members)'` shows only the account above.

## 6. Let GitHub Actions sign in (Workload Identity Federation)

Google trusts a GitHub token only from this repository's `deploy.yml`, running on `main`. Repository and owner are matched by their numeric IDs, so a renamed or re-created repository can't take over.

```bash
REPO_ID="$(curl -fsS https://api.github.com/repos/TrapVector/ArcadeHub | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
OWNER_ID="$(curl -fsS https://api.github.com/users/TrapVector | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"

gcloud iam workload-identity-pools create github --location=global \
  --display-name="GitHub Actions"
gcloud iam workload-identity-pools providers create-oidc arcadehub-deploy \
  --location=global --workload-identity-pool=github \
  --display-name="ArcadeHub deploy workflow" \
  --issuer-uri="https://token.actions.githubusercontent.com/" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id" \
  --attribute-condition="assertion.repository_id=='$REPO_ID' && assertion.repository_owner_id=='$OWNER_ID' && assertion.ref=='refs/heads/main' && assertion.workflow_ref=='TrapVector/ArcadeHub/.github/workflows/deploy.yml@refs/heads/main'"

gcloud iam service-accounts add-iam-policy-binding "$DEPLOY_SA" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.repository_id/$REPO_ID"
```

*Check:* `gcloud iam workload-identity-pools providers describe arcadehub-deploy --location=global --workload-identity-pool=github --format='value(state)'` prints `ACTIVE`. Google says new IAM bindings can take up to 5 minutes to apply.

## 7. GitHub repository secrets

The deploy workflow needs three values. They're **secrets**, not variables, because they lead to the project number, which is part of the service's URL (spec §0); Actions masks secrets in its logs. Print them here, then copy each into github.com → TrapVector/ArcadeHub → Settings → Secrets and variables → Actions → **New repository secret**:

```bash
echo "GCP_PROJECT_ID = $PROJECT_ID"
echo "GCP_WORKLOAD_IDENTITY_PROVIDER = projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/providers/arcadehub-deploy"
echo "GCP_DEPLOY_SERVICE_ACCOUNT = $DEPLOY_SA"
```

*Check:* the Actions secrets page lists those three names.

## 8. First deploy

Merge the task 5 pull request. When `check` passes on `main`, `deploy` starts: it builds the image, runs `arcadehub-migrate` (which creates the tables, views and grants), then deploys `arcadehub`.

*Check:*
- github.com → Actions → **deploy**: the run is green.
- `gcloud run jobs executions list --job=arcadehub-migrate --region="$REGION" --limit=1` shows one execution, completed.
- `gcloud logging read 'resource.type="cloud_run_job" AND resource.labels.job_name="arcadehub-migrate"' --limit=5 --format='value(textPayload)'` shows `Applied 0001_initial.sql.` and `Done: 1 applied, 0 already applied.`

If the run fails at "Migrate" or "Deploy", nothing new is serving. The Actions log says which step failed but not why (gcloud's output is discarded to keep the URL out of public logs). Look in Cloud Shell: `gcloud run jobs executions list …` as above, or `gcloud run services describe arcadehub --region="$REGION"`.

## 9. Let Claude reach the service

Cloud Run checks callers with Google IAM by default, and Claude's connector can't sign in to Google, so turn that check off. The app's bearer token then does the checking (spec R7.1). This needs Cloud Run Admin, which you have and the deploy account doesn't, so the workflow can never change it.

```bash
gcloud run services update arcadehub --region="$REGION" --no-invoker-iam-check
SERVICE_URL="$(gcloud run services describe arcadehub --region="$REGION" --format='value(status.url)')"
```

*Check:* both print `401`:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$SERVICE_URL/mcp"
curl -s -o /dev/null -w '%{http_code}\n' -X POST -H "Authorization: Bearer wrong" "$SERVICE_URL/mcp"
```

## 10. Connect Claude

claude.ai → Settings → Connectors → **Add custom connector**:
1. Name `ArcadeHub`; URL: the output of `echo "$SERVICE_URL/mcp"`.
2. In the dialog that follows, under **Request headers**, add `Authorization` with the value `Bearer ` followed by the output of `gcloud secrets versions access latest --secret=mcp-token`. Claude sends the value exactly as typed, so include `Bearer ` and the space.

*Check:* in a new chat, "Call the ArcadeHub catalogue tool" returns its three sections (views, sources, caveats).

## 11. Sync job: token, account and secrets (before task 7 merges)

**The GitHub token.** github.com → Settings → Developer settings → Fine-grained tokens → Generate new token: resource owner `TrapVector`, repository access **Only select repositories** → `ArcadeHub`, permissions **Issues: Read and write** (Metadata: read-only is added by itself), nothing else. Set an expiry you'll notice (a calendar reminder to rotate it). Copy the token, then paste it at the prompt (nothing appears):

```bash
read -rs -p "GitHub token for sync-failure issues: " GH_TOKEN; echo
printf '%s' "$GH_TOKEN" | gcloud secrets create github-issues-token --data-file=-
unset GH_TOKEN
```

**The job's account**, with its two secrets, and the deploy account allowed to deploy the job as it:

```bash
SYNC_SA="arcadehub-sync@$PROJECT_ID.iam.gserviceaccount.com"
gcloud iam service-accounts create arcadehub-sync --display-name=arcadehub-sync
```

Wait a minute or two before the next block: Google can take that long before a new account can be used, and until then commands that use it fail with "does not exist". If one does, wait another minute and run that command again; it's safe to repeat. Don't re-run the create command.

```bash
for s in db-urls github-issues-token; do
  gcloud secrets add-iam-policy-binding "$s" --role=roles/secretmanager.secretAccessor \
    --member="serviceAccount:$SYNC_SA"
done
gcloud iam service-accounts add-iam-policy-binding "$SYNC_SA" \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/iam.serviceAccountUser
```

The job reads `db-urls` but connects only with its `ingest` login.

*Check:*
- `gcloud secrets list --format='value(name)'` adds `github-issues-token`.
- `gcloud secrets get-iam-policy github-issues-token --format='value(bindings.members)'` shows only `arcadehub-sync`; for `db-urls` it shows `arcadehub-service` and `arcadehub-sync`.

## 12. First sync run (after task 7 merges)

The merge's deploy creates the `arcadehub-sync` job without running it. Run it once by hand:

```bash
gcloud run jobs execute arcadehub-sync --region="$REGION" --wait
gcloud logging read 'resource.type="cloud_run_job" AND resource.labels.job_name="arcadehub-sync"' \
  --limit=5 --format='value(textPayload)'
```

*Check:* the log shows `bank_holidays: success. Run …, … rows written (…).`, and in a new claude.ai chat, `catalogue` lists `bank_holidays` with its coverage and last successful sync.

## 13. Daily schedule

Cloud Scheduler runs the job at 05:00 London time (spec §5.3), as an account that may run that one job and nothing else.

```bash
gcloud services enable cloudscheduler.googleapis.com
SCHEDULER_SA="arcadehub-scheduler@$PROJECT_ID.iam.gserviceaccount.com"
gcloud iam service-accounts create arcadehub-scheduler --display-name=arcadehub-scheduler
```

Wait a minute or two before the next block: Google can take that long before a new account or API can be used, and until then commands that use it fail with "does not exist". If one does, wait another minute and run that command again; it's safe to repeat. Don't re-run the create command. (On 2026-11-30 the binding below failed with "does not exist" when run straight after the create.)

Let the account run the job:

```bash
gcloud run jobs add-iam-policy-binding arcadehub-sync --region="$REGION" \
  --member="serviceAccount:$SCHEDULER_SA" --role=roles/run.invoker
```

Then the schedule, once the binding above has succeeded:

```bash
gcloud scheduler jobs create http arcadehub-sync-daily --location="$REGION" \
  --schedule="0 5 * * *" --time-zone="Europe/London" \
  --uri="https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/arcadehub-sync:run" \
  --http-method=POST --oauth-service-account-email="$SCHEDULER_SA"
```

*Check:*
- `gcloud scheduler jobs describe arcadehub-sync-daily --location="$REGION" --format='value(schedule,timeZone,state)'` prints `0 5 * * *`, `Europe/London`, `ENABLED`.
- `gcloud scheduler jobs run arcadehub-sync-daily --location="$REGION"`, then a minute later `gcloud run jobs executions list --job=arcadehub-sync --region="$REGION" --limit=1` shows a new execution.

## 14. Failure alert

An email to you whenever an `arcadehub-sync` execution fails (spec R10.3), even if filing the GitHub issue fails too. Type your email address at the prompt; it stays in Cloud Monitoring.

```bash
gcloud services enable monitoring.googleapis.com
```

Wait a minute or two before the next block: Google can take that long before a new API can be used, and until then commands that use it fail with "does not exist". If one does, wait another minute and run that command again; it's safe to repeat. Don't re-run the create command.

```bash
read -r -p "Email for ArcadeHub alerts: " ALERT_EMAIL
gcloud beta monitoring channels create --display-name="ArcadeHub alerts" \
  --type=email --channel-labels=email_address="$ALERT_EMAIL"
CHANNEL="$(gcloud beta monitoring channels list --filter='displayName="ArcadeHub alerts"' --format='value(name)')"
cat > /tmp/sync-alert.json <<EOF
{
  "displayName": "ArcadeHub sync failed",
  "combiner": "OR",
  "conditions": [{
    "displayName": "A failed arcadehub-sync execution",
    "conditionThreshold": {
      "filter": "resource.type=\"cloud_run_job\" AND resource.label.job_name=\"arcadehub-sync\" AND metric.type=\"run.googleapis.com/job/completed_execution_count\" AND metric.label.result=\"failed\"",
      "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_DELTA", "crossSeriesReducer": "REDUCE_SUM"}],
      "comparison": "COMPARISON_GT",
      "thresholdValue": 0,
      "duration": "0s",
      "trigger": {"count": 1}
    }
  }],
  "notificationChannels": ["$CHANNEL"]
}
EOF
gcloud monitoring policies create --policy-from-file=/tmp/sync-alert.json
```

Google's docs don't list the values of the metric's `result` label. `failed` was confirmed on 2026-11-30: step 15's forced failure sent the email. If an email ever stops coming, open Metrics Explorer → *Cloud Run Job* → *Completed execution count*, group by `result`, and check the filter's value.

*Check:* `gcloud monitoring policies list --format='value(displayName,enabled)'` shows `ArcadeHub sync failed` and `True`.

## 15. Check failure reporting

Task 7's "Done when". `--force-failure` fails the run before it fetches anything.

```bash
gcloud run jobs execute arcadehub-sync --region="$REGION" --args=sync,--scheduled,--force-failure --wait
```

*Check, in order:*
1. GitHub → Issues: one issue, `Sync failure: bank_holidays, forced_failure`, labeled `sync-failure`, holding only the source, error type, dates, run and time.
2. Run the same command again: the issue gets a `failed again` comment, and no second issue opens.
3. Run `gcloud run jobs execute arcadehub-sync --region="$REGION" --wait`: the issue gets one `recovered` comment. Close it.
4. An email titled with `ArcadeHub sync failed` arrived within a few minutes of the first run.

## 16. Imports (added in M1 task 6)

If step 5 ran before task 6, add the import token now, **before task 6's pull request merges**: the service won't deploy without it. Paste step 1 first.

```bash
openssl rand -base64 32 | tr -d '\n' | gcloud secrets create import-token --data-file=-
```

Wait a minute or two before the next block: Google can take that long before a new secret can be used, and until then commands that use it fail with "does not exist". If one does, wait another minute and run that command again; it's safe to repeat. Don't re-run the create command.

```bash
gcloud secrets add-iam-policy-binding import-token --role=roles/secretmanager.secretAccessor \
  --member="serviceAccount:arcadehub-service@$PROJECT_ID.iam.gserviceaccount.com"
```

*Check:* `gcloud secrets get-iam-policy import-token --format='value(bindings.members)'` shows only `arcadehub-service`.

After the merge deploys, put the two values `hub import` needs into the `.env` on your machine (`setup/local-setup.md`). Each command prints one value: copy it straight into `.env`, nowhere else.

```bash
echo "$(gcloud run services describe arcadehub --region="$REGION" --format='value(status.url)')"
gcloud secrets versions access latest --secret=import-token; echo
```

*Check:* both print `401`, and from your machine `hub import` works (`setup/local-setup.md`):

```bash
SERVICE_URL="$(gcloud run services describe arcadehub --region="$REGION" --format='value(status.url)')"
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$SERVICE_URL/import"
curl -s -o /dev/null -w '%{http_code}\n' -X POST -H "Authorization: Bearer $(gcloud secrets versions access latest --secret=mcp-token)" "$SERVICE_URL/import"
```

## 17. Meta token (added in M1 task 8, before its pull request merges)

The app, system user and token come first: `docs/before-you-start.md`, "Before task 8". Then, with step 1 pasted, store the token and the app secret at prompts that don't echo (nothing appears as you paste):

```bash
read -rs -p "Meta system user token: " META_TOKEN; echo
printf '%s' "$META_TOKEN" | gcloud secrets create meta-token --data-file=-
unset META_TOKEN
read -rs -p "Meta app secret: " META_SECRET; echo
printf '%s' "$META_SECRET" | gcloud secrets create meta-app-secret --data-file=-
unset META_SECRET
```

`meta-app-secret` is first used in task 9 (webhook signatures). Wait a minute or two before the next block: Google can take that long before a new secret can be used, and until then commands that use it fail with "does not exist". If one does, wait another minute and run that command again; it's safe to repeat. Don't re-run the create commands.

Let the sync job read the token. The deploy mounts it, so this must be done before task 8's pull request merges:

```bash
SYNC_SA="arcadehub-sync@$PROJECT_ID.iam.gserviceaccount.com"
gcloud secrets add-iam-policy-binding meta-token --role=roles/secretmanager.secretAccessor \
  --member="serviceAccount:$SYNC_SA"
```

*Check:*
- `gcloud secrets get-iam-policy meta-token --format='value(bindings.members)'` shows only `arcadehub-sync`.
- The token sees one Page with a linked Instagram account. This prints `1` and `true`, and no names or figures:

```bash
TOKEN="$(gcloud secrets versions access latest --secret=meta-token)"
curl -sG https://graph.facebook.com/v27.0/me/accounts -H "Authorization: Bearer $TOKEN" \
  --data-urlencode "fields=instagram_business_account" | jq '(.data|length), (.data[0].instagram_business_account != null)'
unset TOKEN
```

If it prints an `error` instead, its `code` and `type` say why (190: the token is invalid or revoked; 200 or 10: a permission is missing).

## 18. First Meta runs and backfill (after task 8 merges)

The merge's deploy gives the sync job three tasks: `bank_holidays`, `meta_page` and `instagram`. Run it once by hand:

```bash
gcloud run jobs execute arcadehub-sync --region="$REGION" --wait
gcloud logging read 'resource.type="cloud_run_job" AND resource.labels.job_name="arcadehub-sync"' \
  --limit=10 --format='value(textPayload)'
```

*Check:* the log shows `meta_page: success.` and `instagram: success.`, each with the last 28 days.

Then backfill each source from 1 January 2026 (spec R1.8) to the day before the first run. Days before an account existed come back empty and aren't written. Each command runs one execution with one task, given 30 minutes:

```bash
for s in meta_page instagram; do
  gcloud run jobs execute arcadehub-sync --region="$REGION" --wait --tasks=1 --task-timeout=30m \
    --args="backfill,$s,2026-01-01,$(date -d '29 days ago' +%Y-%m-%d)"
done
```

*Check:* in a new claude.ai chat, `catalogue` shows `meta_page` and `instagram` with coverage from early 2026 (Facebook) and from the earliest day Instagram still serves, and a caveat that their days run on US Pacific time. A chunk that fails is listed in the log with its dates and can be re-run alone, with those dates.

## Changing the token

```bash
openssl rand -base64 32 | tr -d '\n' | gcloud secrets versions add mcp-token --data-file=-
gcloud run services update arcadehub --region="$REGION" --update-labels=token-rotated="$(date +%Y%m%d%H%M)"
```

The service reads secrets when an instance starts, so the second command starts new instances. Then update the connector's header (remove and re-add the connector if the dialog doesn't allow editing). Disable the old version: `gcloud secrets versions disable <old-version> --secret=mcp-token`.

The import token changes the same way, with `import-token` in place of `mcp-token`; then update `.env` (and the cloud environment's credential, if sessions import) instead of the connector.

## Cost

Within free tiers at this volume (pricing pages, read 2026-11-29): Cloud Run's free tier covers `europe-west2`, scales to zero and caps at 2 instances; Artifact Registry is free up to 0.5 GiB; Secret Manager is free for 6 active versions, and the seventh (`db-owner-url`) is about $0.06 a month; Neon Free has 100 compute-hours a month and pauses when they run out rather than charging. Task 7 (pages read 2026-11-30): Cloud Scheduler gives 3 free jobs per billing account, and this is the first; the sync job's few seconds a day are inside Cloud Run's free tier for jobs; `github-issues-token` is an eighth secret version, about another $0.06 a month; alerting policies are free until 1 September 2027, then $0.35 a month per metric in a policy (one here). The £10 budget alert catches anything unexpected.
