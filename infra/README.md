# Staging GCP (L5)

Project `compact-gadget-449609-h1`, region `asia-south1`. **Not production.** API `minScale=0`. Do not IP-allow-list Vercel.

| Resource | Name |
|---|---|
| Cloud Run service | `edzul-learn` (`--ingress=all --no-allow-unauthenticated`) |
| Cloud Run Job | `edzul-learn-ingest` (2 Gi / 30 min / `maxRetries=0`) |
| Migrate Job | `edzul-learn-migrate` |
| Cloud SQL | `edzul-learn-staging` (Postgres 16, `db-f1-micro`; `CREATE EXTENSION vector` in Alembic) |
| Artifact Registry | `edzul-learn` |
| Runtime SAs | `edzul-learn-api@`, `edzul-learn-job@` |
| Caller SA | `edzul-learn-bff@` (`roles/run.invoker` on the service only) |

## First time

You need `gcloud` logged in as a project Owner, plus billing on the project.

```bash
cd edzul-learn
chmod +x infra/provision_staging.sh infra/deploy_staging.sh
./infra/provision_staging.sh   # APIs, SAs, Cloud SQL, secrets, IAM
./infra/deploy_staging.sh      # build image, migrate, deploy service + jobs
```

Cloud SQL create takes about 10 minutes. Staging SQL is roughly **$8–10 / month**.

## Check

Staging URL: `https://edzul-learn-pol75abwwq-el.a.run.app` (also `https://edzul-learn-842577362351.asia-south1.run.app`).

```bash
URL=$(gcloud run services describe edzul-learn --region=asia-south1 --format='value(status.url)')

# Must be 403 (Cloud Run front end, before FastAPI)
curl -sS -o /dev/null -w '%{http_code}\n' "$URL/v1/health"

# User accounts cannot mint an identity token with --audiences. Either use the BFF
# JSON key, or proxy with your user invoker:
gcloud run services add-iam-policy-binding edzul-learn \
  --region=asia-south1 \
  --member="user:$(gcloud config get-value account)" \
  --role=roles/run.invoker
gcloud run services proxy edzul-learn --region=asia-south1 --port=8081
curl -sS http://127.0.0.1:8081/v1/health
curl -sS http://127.0.0.1:8081/v1/ready
```

Ingest: company `POST /v1/ingest` with `bookId` + `gs://school-management-uploads/company/learn/...pdf`. The API inserts a `queued` row, then `jobs.run --args=-m,jobs.ingest_job,--job-id=…`. Draft chapters/chunks are written at `books.draft_revision` with `live=false`. Publish is still an explicit catalog call.

```bash
gcloud run jobs execute edzul-learn-ingest --region=asia-south1 --args=-m,jobs.ingest_job,--job-id=UUID --wait
```

## Secrets

| Secret | Used as |
|---|---|
| `edzul-learn-staging-database-url` | `DATABASE_URL` (unix socket) |
| `edzul-learn-staging-jwt-secret` | `JWT_SECRET` — **must match** EdZul staging Vercel `JWT_SECRET` before catalog/ask |
| `edzul-learn-staging-db-password` | Cloud SQL user `learn` |

To copy EdZul staging JWT into Learn:

```bash
printf '%s' 'PASTE_EDZUL_STAGING_JWT_SECRET' | gcloud secrets versions add edzul-learn-staging-jwt-secret --data-file=-
gcloud run services update edzul-learn --region=asia-south1 --update-secrets=JWT_SECRET=edzul-learn-staging-jwt-secret:latest
```

## BFF key (EdZul Vercel)

The BFF SA has `run.invoker`. Create a JSON key **once** and put it in Vercel as `LEARN_CALLER_SA_JSON` (do not commit it):

```bash
gcloud iam service-accounts keys create /tmp/edzul-learn-bff.json \
  --iam-account=edzul-learn-bff@compact-gadget-449609-h1.iam.gserviceaccount.com
```

Local EdZul still uses `LEARN_API_URL=http://127.0.0.1:8000` and `LEARN_REQUIRE_OIDC=false` — no key.

## Redeploy

```bash
./infra/deploy_staging.sh
```
