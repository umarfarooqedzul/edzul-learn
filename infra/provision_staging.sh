#!/usr/bin/env bash
# One-time (idempotent) staging bootstrap for EdZul Learn.
# Does not print secret values.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/infra/staging.env"

gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> Enable APIs"
gcloud services enable \
  run.googleapis.com \
  sqladmin.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com \
  cloudbuild.googleapis.com \
  iam.googleapis.com \
  compute.googleapis.com \
  aiplatform.googleapis.com \
  --project="$PROJECT_ID"

ensure_sa() {
  local id="$1"
  local display="$2"
  if gcloud iam service-accounts describe "${id}@${PROJECT_ID}.iam.gserviceaccount.com" \
    --project="$PROJECT_ID" >/dev/null 2>&1; then
    echo "    SA ${id} exists"
  else
    gcloud iam service-accounts create "$id" \
      --project="$PROJECT_ID" \
      --display-name="$display"
  fi
}

echo "==> Service accounts"
ensure_sa "$API_SA" "EdZul Learn API (staging)"
ensure_sa "$JOB_SA" "EdZul Learn ingest Job (staging)"
ensure_sa "$BFF_SA" "EdZul Learn BFF caller (staging)"

API_EMAIL="${API_SA}@${PROJECT_ID}.iam.gserviceaccount.com"
JOB_EMAIL="${JOB_SA}@${PROJECT_ID}.iam.gserviceaccount.com"
BFF_EMAIL="${BFF_SA}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "==> Artifact Registry"
if gcloud artifacts repositories describe "$AR_REPO" \
  --location="$REGION" --project="$PROJECT_ID" >/dev/null 2>&1; then
  echo "    repo ${AR_REPO} exists"
else
  gcloud artifacts repositories create "$AR_REPO" \
    --repository-format=docker \
    --location="$REGION" \
    --project="$PROJECT_ID" \
    --description="EdZul Learn container images"
fi

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
CLOUD_BUILD_SA="${PROJECT_NUMBER}@cloudbuild.gserviceaccount.com"
gcloud artifacts repositories add-iam-policy-binding "$AR_REPO" \
  --location="$REGION" --project="$PROJECT_ID" \
  --member="serviceAccount:${CLOUD_BUILD_SA}" \
  --role=roles/artifactregistry.writer >/dev/null

echo "==> Cloud SQL (f1-micro, zonal, pgvector)"
if gcloud sql instances describe "$SQL_INSTANCE" --project="$PROJECT_ID" >/dev/null 2>&1; then
  echo "    instance ${SQL_INSTANCE} exists"
else
  gcloud sql instances create "$SQL_INSTANCE" \
    --project="$PROJECT_ID" \
    --database-version=POSTGRES_16 \
    --edition=ENTERPRISE \
    --tier=db-f1-micro \
    --region="$REGION" \
    --storage-type=SSD \
    --storage-size=10 \
    --storage-auto-increase \
    --availability-type=ZONAL \
    --backup-start-time=19:00 \
    --retained-backups-count=7 \
    --quiet
fi

echo "    waiting for RUNNABLE..."
for _ in $(seq 1 60); do
  STATE="$(gcloud sql instances describe "$SQL_INSTANCE" --project="$PROJECT_ID" --format='value(state)')"
  if [ "$STATE" = "RUNNABLE" ]; then
    break
  fi
  sleep 10
done
STATE="$(gcloud sql instances describe "$SQL_INSTANCE" --project="$PROJECT_ID" --format='value(state)')"
if [ "$STATE" != "RUNNABLE" ]; then
  echo "Cloud SQL instance did not become RUNNABLE (state=$STATE)" >&2
  exit 1
fi

if gcloud sql databases describe "$SQL_DB" --instance="$SQL_INSTANCE" --project="$PROJECT_ID" >/dev/null 2>&1; then
  echo "    database ${SQL_DB} exists"
else
  gcloud sql databases create "$SQL_DB" --instance="$SQL_INSTANCE" --project="$PROJECT_ID"
fi

ensure_secret() {
  local name="$1"
  if gcloud secrets describe "$name" --project="$PROJECT_ID" >/dev/null 2>&1; then
    echo "    secret ${name} exists"
    return 0
  fi
  return 1
}

if ! ensure_secret "$SECRET_DB_PASSWORD"; then
  DB_PASS="$(openssl rand -hex 24)"
  printf '%s' "$DB_PASS" | gcloud secrets create "$SECRET_DB_PASSWORD" \
    --project="$PROJECT_ID" --data-file=- --replication-policy=automatic
else
  DB_PASS="$(gcloud secrets versions access latest --secret="$SECRET_DB_PASSWORD" --project="$PROJECT_ID")"
fi

if gcloud sql users list --instance="$SQL_INSTANCE" --project="$PROJECT_ID" --format='value(name)' | grep -qx "$SQL_USER"; then
  echo "    user ${SQL_USER} exists (password left unchanged)"
else
  gcloud sql users create "$SQL_USER" \
    --instance="$SQL_INSTANCE" --project="$PROJECT_ID" --password="$DB_PASS"
fi

INSTANCE_CONN="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}"
DATABASE_URL="postgresql+psycopg://${SQL_USER}:${DB_PASS}@/${SQL_DB}?host=/cloudsql/${INSTANCE_CONN}"

if ! ensure_secret "$SECRET_DATABASE_URL"; then
  printf '%s' "$DATABASE_URL" | gcloud secrets create "$SECRET_DATABASE_URL" \
    --project="$PROJECT_ID" --data-file=- --replication-policy=automatic
fi

if ! ensure_secret "$SECRET_JWT"; then
  JWT="$(openssl rand -hex 32)"
  printf '%s' "$JWT" | gcloud secrets create "$SECRET_JWT" \
    --project="$PROJECT_ID" --data-file=- --replication-policy=automatic
  echo "    created ${SECRET_JWT} — set EdZul staging JWT_SECRET to the same value before catalog/ask"
fi

grant_secret() {
  local secret="$1"
  local member="$2"
  gcloud secrets add-iam-policy-binding "$secret" \
    --project="$PROJECT_ID" \
    --member="$member" \
    --role=roles/secretmanager.secretAccessor >/dev/null
}

echo "==> IAM"
for sa in "$API_EMAIL" "$JOB_EMAIL"; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${sa}" \
    --role=roles/cloudsql.client \
    --condition=None >/dev/null
  grant_secret "$SECRET_DATABASE_URL" "serviceAccount:${sa}"
  grant_secret "$SECRET_JWT" "serviceAccount:${sa}"
done
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${JOB_EMAIL}" \
  --role=roles/aiplatform.user \
  --condition=None >/dev/null
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${API_EMAIL}" \
  --role=roles/aiplatform.user \
  --condition=None >/dev/null

READ_CONDITION="expression=resource.name.startsWith(\"projects/_/buckets/${BUCKET}/objects/${GCS_PREFIX}\"),title=learn-prefix,description=Read objects under company/learn/"
WRITE_CONDITION="expression=resource.name.startsWith(\"projects/_/buckets/${BUCKET}/objects/${GCS_PREFIX}\"),title=learn-prefix-write,description=Create and delete objects under company/learn/"
for sa in "$API_EMAIL" "$JOB_EMAIL"; do
  gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
    --member="serviceAccount:${sa}" \
    --role=roles/storage.objectViewer \
    --condition="$READ_CONDITION" >/dev/null || true
  # Ingest writes figure PNGs. Book delete removes them. Viewer cannot create objects.
  gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
    --member="serviceAccount:${sa}" \
    --role=roles/storage.objectUser \
    --condition="$WRITE_CONDITION" >/dev/null
done

echo "Provision complete."
echo "  instance: ${INSTANCE_CONN}"
echo "  next:     ./infra/deploy_staging.sh"
