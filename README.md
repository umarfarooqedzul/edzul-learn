# EdZul Learn

Python API that will explain NCERT textbooks from retrieved passages.

The school ERP and school-data ZAI stay in [school-management-application](https://github.com/yaseen-ui/school-management-application). This repo is only the Learn backend (catalog, ingest, ask).

**Today (L4):** catalog, ingest, staging Cloud Run, and **ask/retrieval** (grade + subject first, citations). Next is prod Cloud Run (L6) and the EdZul BFF.

---

## Install once (new machine)

You need:

| Tool | Why | macOS |
|---|---|---|
| **Python 3.12+** | Run the API | `brew install python` |
| **Git** | Clone the repo | already on most Macs |
| **Docker** | Local Postgres + pgvector | Install [Rancher Desktop](https://rancherdesktop.io/) (this team) or Docker Desktop |

After installing Rancher Desktop, open the app once and wait until it says Docker is running. Check:

```bash
docker info
docker compose version
python3 --version
```

If `docker info` fails, start Rancher: `rdctl start` or open **Rancher Desktop**.

---

## First time in this repo

```bash
git clone https://github.com/yaseen-ui/edzul-learn.git
cd edzul-learn

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -e ".[dev]"

cp .env.example .env
```

Edit `.env` and set a local secret (any string, 32+ characters):

```bash
JWT_SECRET=change-me-to-a-long-local-secret
LEARN_REQUIRE_OIDC=false
DATABASE_URL=postgresql+psycopg://learn:learn@127.0.0.1:5433/edzul_learn
```

Start the database (uses **port 5433** so it does not clash with another Postgres on 5432):

```bash
docker compose up -d db
```

Apply migrations (creates tables + `vector` / `pg_trgm`):

```bash
alembic upgrade head
```

Run the API:

```bash
uvicorn app.main:app --reload --port 8000
```

Open http://127.0.0.1:8000/v1/health — you should see `{"status":"ok"}`.  
http://127.0.0.1:8000/v1/ready should show `"ready": true` when Postgres is up.

Stop the API with **Ctrl+C**. Leave the database running.

---

## Everyday

1. Make sure Docker is running (`rdctl start` if needed).
2. Start the DB only if it is down:

```bash
docker compose ps
docker compose up -d db
```

3. Activate the venv and start the API:

```bash
cd edzul-learn
source .venv/bin/activate
uvicorn app.main:app --reload --port 8000
```

You do **not** run `alembic upgrade head` every day. Run it after you pull new migration files (`db/versions/`).

---

## Useful commands

```bash
# tests
pytest

# database
docker compose up -d db          # start
docker compose ps                # status
docker compose logs -f db        # logs
docker compose down              # stop (keeps data)
docker compose down -v           # stop and DELETE all data

# migrations
alembic current                  # which revision is applied
alembic upgrade head             # apply all pending
alembic downgrade -1             # undo last (dev only)
```

---

## API

| Method | Path | Auth | Meaning |
|---|---|---|---|
| GET | `/v1/health` | no | process is up |
| GET | `/v1/ready` | no | database + extensions are up |
| GET | `/v1/whoami` | JWT | decoded user |
| GET | `/v1/catalog/boards` | JWT | list boards (CBSE is seeded) |
| POST | `/v1/catalog/boards` | company | create a board |
| GET | `/v1/catalog/books` | JWT | list books; tenants only see `published` |
| POST | `/v1/catalog/books` | company | metadata only (no PDF); `language` must be `en` |
| GET | `/v1/catalog/books/{id}` | JWT | book + chapters; tenants 404 on drafts |
| PATCH | `/v1/catalog/books/{id}` | company | title / subject / edition |
| PATCH | `/v1/catalog/chapters/{id}` | company | draft revision only; title re-embed is L3 |
| POST | `/v1/catalog/books/{id}/publish` | company | promote `draftRevision` (K16) |
| POST | `/v1/catalog/books/{id}/unpublish` | company | hide from ask; keep bytes |
| POST | `/v1/catalog/books/{id}/rollback` | company | republish N-1; delete N |
| POST | `/v1/catalog/books/{id}/reindex` | company | replace-draft ingest using the last `gcsUri` |
| POST | `/v1/ingest` | company | queue a GCS PDF; never publishes |
| GET | `/v1/ingest/{jobId}` | company | `queued \| running \| succeeded \| failed \| needs_review` |
| POST | `/v1/ask` | school JWT | retrieve live English chunks; company is 403 |

Local JWT header (because `LEARN_REQUIRE_OIDC=false`):

```bash
# create a throwaway token (same JWT_SECRET as .env)
python - <<'PY'
import jwt
print(jwt.encode(
    {"userId": "dev", "userType": "staff", "tenantId": "local-tenant"},
    "change-me-to-a-long-local-secret",
    algorithm="HS256",
))
PY

curl -s http://127.0.0.1:8000/v1/whoami \
  -H "Authorization: Bearer <paste-token>"
```

On Cloud Run, the ERP JWT goes in `X-EdZul-Authorization` and the EdZul BFF also sends a Google ID token. Staging deploy: [infra/README.md](infra/README.md).

---

## Layout

```text
app/           FastAPI
app/auth/      JWT (HS256)
app/catalog/   boards, books, publish/rollback
app/db/        SQLAlchemy + engine
db/versions/   Alembic migrations
app/retrieve/  parse, pgvector search, DeepSeek write-up
app/ingest/    extract, split, chunk, embed, enqueue
jobs/          ingest worker + alembic migrate job
infra/         staging Cloud Run / Cloud SQL (L5)
```

Build order: **L1 → L2 → L5 → L3 → L4 → L6**. Do not call `ncert-mcp` from this service.
