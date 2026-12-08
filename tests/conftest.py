from __future__ import annotations

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.config import settings
from app.main import app

SECRET = "test-learn-secret-must-be-32-bytes!"
TEST_DB_NAME = "edzul_learn_test"


@pytest.fixture(autouse=True)
def _jwt_secret(monkeypatch):
    from app.ingest.embed import FakeEmbedder, set_embedder
    from app.ingest.store import set_store

    monkeypatch.setattr(settings, "jwt_secret", SECRET)
    monkeypatch.setattr(settings, "learn_require_oidc", True)
    monkeypatch.setattr(settings, "ingest_execute", "local")
    monkeypatch.setattr(settings, "embedding_provider", "fake")
    monkeypatch.setattr(settings, "generate_provider", "fake")
    set_embedder(FakeEmbedder())
    yield
    set_embedder(None)
    set_store(None)


def token(**claims) -> str:
    payload = {"userId": "u1", "userType": "staff", "tenantId": "t1", **claims}
    return jwt.encode(payload, SECRET, algorithm="HS256")


def auth_header(kind: str = "staff") -> dict[str, str]:
    if kind == "company":
        raw = token(userId="company-1", userType="company", tenantId=None)
    else:
        raw = token()
    return {"X-EdZul-Authorization": f"Bearer {raw}"}


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _test_database_url() -> str:
    base = settings.sqlalchemy_url.rsplit("/", 1)[0]
    return f"{base}/{TEST_DB_NAME}"


def _ensure_test_database() -> None:
    admin = create_engine(
        settings.sqlalchemy_url.rsplit("/", 1)[0] + "/postgres",
        isolation_level="AUTOCOMMIT",
    )
    try:
        with admin.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :n"),
                {"n": TEST_DB_NAME},
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    finally:
        admin.dispose()


@pytest.fixture
def db_client(client: TestClient) -> TestClient:
    from alembic import command
    from alembic.config import Config

    import app.db.session as db_session

    try:
        with db_session.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("Postgres is not running (docker compose up -d db)")

    _ensure_test_database()
    test_url = _test_database_url()
    db_session.configure_engine(test_url)
    from app.ingest import runner as ingest_runner
    import tests.test_ask as test_ask
    import tests.test_catalog as test_catalog
    import tests.test_ingest as test_ingest

    ingest_runner.SessionLocal = db_session.SessionLocal
    test_ask.SessionLocal = db_session.SessionLocal
    test_catalog.SessionLocal = db_session.SessionLocal
    test_ingest.SessionLocal = db_session.SessionLocal

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", test_url)
    command.upgrade(cfg, "head")
    with db_session.engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        conn.execute(
            text(
                "TRUNCATE ingest_jobs, chunks, chapters, books, boards "
                "RESTART IDENTITY CASCADE"
            )
        )
        conn.execute(text("INSERT INTO boards (slug, name) VALUES ('cbse', 'CBSE')"))
    return client
