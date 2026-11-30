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
| GitHub Actions `deploy` | Builds, pushes, migrates, deploys. Signs in by Workload Identity Federation: no keys. | `arcadehub-deploy` |
| Neon | Postgres, AWS Europe (London). Logins: `arcadehub_mcp`, `arcadehub_context_login`, `arcadehub_ingest_login`, each in one group role only. | — |

Task 7 adds the `arcadehub-sync` job, its service account and the two Cloud Scheduler jobs.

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

## 11. Imports (added in M1 task 6)

If steps 1–10 ran before task 6, add the import token now, **before task 6's pull request merges**: the service won't deploy without it. Paste step 1 first.

```bash
openssl rand -base64 32 | tr -d '\n' | gcloud secrets create import-token --data-file=-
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

## Changing the token

```bash
openssl rand -base64 32 | tr -d '\n' | gcloud secrets versions add mcp-token --data-file=-
gcloud run services update arcadehub --region="$REGION" --update-labels=token-rotated="$(date +%Y%m%d%H%M)"
```

The service reads secrets when an instance starts, so the second command starts new instances. Then update the connector's header (remove and re-add the connector if the dialog doesn't allow editing). Disable the old version: `gcloud secrets versions disable <old-version> --secret=mcp-token`.

The import token changes the same way, with `import-token` in place of `mcp-token`; then update `.env` (and the cloud environment's credential, if sessions import) instead of the connector.

## Cost

Within free tiers at this volume (pricing pages, read 2026-11-29): Cloud Run's free tier covers `europe-west2`, scales to zero and caps at 2 instances; Artifact Registry is free up to 0.5 GiB; Secret Manager is free for 6 active versions, and the seventh (`db-owner-url`) is about $0.06 a month; Neon Free has 100 compute-hours a month and pauses when they run out rather than charging. The £10 budget alert catches anything unexpected.
