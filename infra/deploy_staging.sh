#!/usr/bin/env bash
# Build the image and deploy staging Cloud Run service + jobs.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/infra/staging.env"

gcloud config set project "$PROJECT_ID" >/dev/null

SHA="$(git -C "$ROOT" rev-parse --short HEAD)"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/${IMAGE_NAME}:${SHA}"
INSTANCE_CONN="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}"
API_EMAIL="${API_SA}@${PROJECT_ID}.iam.gserviceaccount.com"
JOB_EMAIL="${JOB_SA}@${PROJECT_ID}.iam.gserviceaccount.com"
BFF_EMAIL="${BFF_SA}@${PROJECT_ID}.iam.gserviceaccount.com"

BASE_ENV="LEARN_REQUIRE_OIDC=true,GCS_BUCKET_NAME=${BUCKET},ALLOWED_GCS_PREFIX=${GCS_PREFIX},GOOGLE_CLOUD_PROJECT_ID=${PROJECT_ID},CLOUD_SQL_INSTANCE=${INSTANCE_CONN},INGEST_JOB_NAME=${INGEST_JOB},INGEST_JOB_REGION=${REGION},INGEST_EXECUTE=cloud_run,EMBEDDING_PROVIDER=google,EMBEDDING_MODEL=text-embedding-004,VERTEX_LOCATION=us-central1,GENERATE_PROVIDER=deepseek,DEEPSEEK_MODEL=deepseek-chat,DEEPSEEK_BASE_URL=https://api.deepseek.com/v1"
COMMON_ENV="${BASE_ENV},DB_POOL_SIZE=2,DB_MAX_OVERFLOW=3"
# The worker holds one connection for the whole ingest. Progress updates need a second.
JOB_ENV="${BASE_ENV},DB_POOL_SIZE=2,DB_MAX_OVERFLOW=2"
COMMON_SECRETS="DATABASE_URL=${SECRET_DATABASE_URL}:latest,JWT_SECRET=${SECRET_JWT}:latest"
DEEPSEEK_SECRET=edzul-learn-staging-deepseek-api-key
if gcloud secrets describe "$DEEPSEEK_SECRET" --project="$PROJECT_ID" >/dev/null 2>&1; then
  for sa in "$API_EMAIL" "$JOB_EMAIL"; do
    gcloud secrets add-iam-policy-binding "$DEEPSEEK_SECRET" \
      --project="$PROJECT_ID" \
      --member="serviceAccount:${sa}" \
      --role=roles/secretmanager.secretAccessor >/dev/null
  done
  COMMON_SECRETS="${COMMON_SECRETS},DEEPSEEK_API_KEY=${DEEPSEEK_SECRET}:latest"
fi

echo "==> Build ${IMAGE}"
gcloud builds submit "$ROOT" \
  --project="$PROJECT_ID" \
  --tag="$IMAGE" \
  --quiet

echo "==> Migrate job + execute"
gcloud run jobs deploy "$MIGRATE_JOB" \
  --project="$PROJECT_ID" --region="$REGION" \
  --image="$IMAGE" \
  --command=python \
  --args=-m,jobs.migrate \
  --service-account="$API_EMAIL" \
  --set-cloudsql-instances="$INSTANCE_CONN" \
  --set-env-vars="$JOB_ENV" \
  --set-secrets="$COMMON_SECRETS" \
  --memory=512Mi --cpu=1 --task-timeout=10m --max-retries=0 \
  --quiet

gcloud run jobs execute "$MIGRATE_JOB" \
  --project="$PROJECT_ID" --region="$REGION" --wait

echo "==> API service"
gcloud run deploy "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --image="$IMAGE" \
  --service-account="$API_EMAIL" \
  --ingress=all \
  --no-allow-unauthenticated \
  --min-instances=0 \
  --max-instances=3 \
  --memory=512Mi --cpu=1 \
  --timeout=60 \
  --concurrency=20 \
  --port=8080 \
  --execution-environment=gen2 \
  --set-cloudsql-instances="$INSTANCE_CONN" \
  --set-env-vars="$COMMON_ENV" \
  --set-secrets="$COMMON_SECRETS" \
  --quiet

echo "==> Ingest job (2Gi / 30min / maxRetries=0)"
gcloud run jobs deploy "$INGEST_JOB" \
  --project="$PROJECT_ID" --region="$REGION" \
  --image="$IMAGE" \
  --command=python \
  --args=-m,jobs.ingest_job \
  --service-account="$JOB_EMAIL" \
  --set-cloudsql-instances="$INSTANCE_CONN" \
  --set-env-vars="$JOB_ENV" \
  --set-secrets="$COMMON_SECRETS" \
  --memory=2Gi --cpu=2 --task-timeout=30m --max-retries=0 \
  --quiet

echo "==> Invokers"
gcloud run services add-iam-policy-binding "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --member="serviceAccount:${BFF_EMAIL}" \
  --role=roles/run.invoker >/dev/null
# run.invoker can execute a job, but not with container arg overrides.
# The API passes --job-id, which requires run.jobs.runWithOverrides.
gcloud run jobs add-iam-policy-binding "$INGEST_JOB" \
  --project="$PROJECT_ID" --region="$REGION" \
  --member="serviceAccount:${API_EMAIL}" \
  --role=roles/run.jobsExecutorWithOverrides >/dev/null

URL="$(gcloud run services describe "$SERVICE" --project="$PROJECT_ID" --region="$REGION" --format='value(status.url)')"
echo "Deployed ${URL}"
echo "Unauthenticated curl should be 403:"
echo "  curl -sS -o /dev/null -w '%{http_code}\\n' ${URL}/v1/health"
echo "Invoker:"
echo "  curl -sS -H \"Authorization: Bearer \$(gcloud auth print-identity-token --audiences=${URL})\" ${URL}/v1/health"
