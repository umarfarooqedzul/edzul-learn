import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://learn:learn@127.0.0.1:5433/edzul_learn"

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url
    jwt_secret: str = ""
    # False on a laptop so Authorization: Bearer <ERP JWT> works.
    # True (default) in Cloud Run: ERP JWT must be X-EdZul-Authorization.
    learn_require_oidc: bool = True
    db_pool_size: int = 3
    db_max_overflow: int = 2

    gcs_bucket_name: str = "school-management-uploads"
    allowed_gcs_prefix: str = "company/learn/"
    gcs_service_account_path: str = ""
    gcs_service_account_json: str = ""
    google_cloud_project_id: str = ""
    # Path to a service-account JSON key. google.auth.default() reads the
    # process environment, so a value in .env is copied there at startup.
    google_application_credentials: str = ""
    ingest_job_name: str = "edzul-learn-ingest"
    ingest_job_region: str = "asia-south1"
    # cloud_run (staging/prod) or local (laptop tests — run the worker in-process)
    ingest_execute: str = "cloud_run"
    embedding_provider: str = "google"
    embedding_model: str = "text-embedding-004"
    vertex_location: str = "us-central1"
    max_pdf_bytes: int = 157_286_400
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"
    generate_provider: str = "deepseek"


def apply_google_credentials(path: str | None = None) -> None:
    raw = settings.google_application_credentials if path is None else path
    raw = (raw or "").strip()
    if not raw or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        return
    expanded = Path(raw).expanduser()
    if not expanded.is_absolute():
        expanded = Path.cwd() / expanded
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(expanded)


settings = Settings()
apply_google_credentials()
