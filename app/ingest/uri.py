from __future__ import annotations

from urllib.parse import unquote, urlparse

from app.config import settings
from app.ingest.errors import IngestError


def parse_gcs_uri(uri: str) -> tuple[str, str]:
    raw = uri.strip()
    parsed = urlparse(raw)
    if parsed.scheme != "gs" or not parsed.netloc or not parsed.path or parsed.path == "/":
        raise IngestError("gcsUri must look like gs://bucket/object.", code="INVALID_GCS_URI")
    return parsed.netloc, unquote(parsed.path.lstrip("/"))


def validate_gcs_uri(uri: str) -> str:
    bucket, path = parse_gcs_uri(uri)
    prefix = settings.allowed_gcs_prefix.strip("/")
    if bucket != settings.gcs_bucket_name:
        raise IngestError(
            f"gcsUri bucket must be {settings.gcs_bucket_name}.",
            code="GCS_PREFIX",
        )
    if not path.startswith(prefix + "/") and path != prefix:
        raise IngestError(
            f"gcsUri must start with gs://{settings.gcs_bucket_name}/{prefix}/.",
            code="GCS_PREFIX",
        )
    if ".." in path.split("/"):
        raise IngestError("gcsUri path must not contain '..'.", code="GCS_PREFIX")
    if not path.lower().endswith(".pdf"):
        raise IngestError("gcsUri must point at a PDF.", code="NOT_PDF")
    return f"gs://{bucket}/{path}"
