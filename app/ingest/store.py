from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.config import settings
from app.ingest.errors import IngestError
from app.ingest.uri import parse_gcs_uri


@dataclass(frozen=True)
class ObjectHead:
    size: int
    content_type: str | None


class ObjectStore(Protocol):
    def head(self, uri: str) -> ObjectHead: ...
    def download(self, uri: str) -> bytes: ...
    def upload(self, uri: str, data: bytes, content_type: str) -> None: ...
    def delete(self, uri: str) -> None: ...


class MemoryStore:
    def __init__(self, objects: dict[str, bytes] | None = None):
        self.objects = objects or {}

    def head(self, uri: str) -> ObjectHead:
        data = self.objects.get(uri)
        if data is None:
            raise IngestError(f"Object not found: {uri}", code="NOT_FOUND")
        return ObjectHead(size=len(data), content_type="application/pdf")

    def download(self, uri: str) -> bytes:
        data = self.objects.get(uri)
        if data is None:
            raise IngestError(f"Object not found: {uri}", code="NOT_FOUND")
        return data

    def upload(self, uri: str, data: bytes, content_type: str) -> None:
        self.objects[uri] = data

    def delete(self, uri: str) -> None:
        self.objects.pop(uri, None)


class GcsStore:
    def head(self, uri: str) -> ObjectHead:
        blob = _blob(uri)
        blob.reload()
        return ObjectHead(size=int(blob.size or 0), content_type=blob.content_type)

    def download(self, uri: str) -> bytes:
        return _blob(uri).download_as_bytes()

    def upload(self, uri: str, data: bytes, content_type: str) -> None:
        _blob(uri).upload_from_string(data, content_type=content_type)

    def delete(self, uri: str) -> None:
        blob = _blob(uri)
        try:
            blob.delete()
        except Exception as exc:
            if exc.__class__.__name__ != "NotFound":
                raise


_impl: ObjectStore | None = None


def get_store() -> ObjectStore:
    global _impl
    if _impl is None:
        _impl = GcsStore()
    return _impl


def set_store(store: ObjectStore | None) -> None:
    global _impl
    _impl = store


def fetch_pdf(uri: str) -> bytes:
    store = get_store()
    head = store.head(uri)
    if head.size > settings.max_pdf_bytes:
        raise IngestError(
            f"PDF is larger than {settings.max_pdf_bytes} bytes.",
            code="TOO_LARGE",
        )
    content_type = (head.content_type or "").lower()
    if content_type and "pdf" not in content_type and content_type not in (
        "application/octet-stream",
        "",
    ):
        raise IngestError(f"Object content type is {head.content_type}, not PDF.", code="NOT_PDF")
    data = store.download(uri)
    if len(data) > settings.max_pdf_bytes:
        raise IngestError("PDF download exceeded the 150 MB cap.", code="TOO_LARGE")
    return data


def _storage_client():
    import json
    from base64 import b64decode
    from pathlib import Path

    from google.cloud import storage
    from google.oauth2 import service_account

    project = settings.google_cloud_project_id or None
    info = None
    raw = (settings.gcs_service_account_json or "").strip()
    if raw:
        if raw.startswith("{"):
            info = json.loads(raw)
        else:
            info = json.loads(b64decode(raw).decode("utf-8"))
    elif settings.gcs_service_account_path:
        path = Path(settings.gcs_service_account_path).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        info = json.loads(path.read_text())
    if info:
        creds = service_account.Credentials.from_service_account_info(info)
        return storage.Client(project=project or info.get("project_id"), credentials=creds)
    return storage.Client(project=project)


def _blob(uri: str):
    bucket_name, path = parse_gcs_uri(uri)
    blob = _storage_client().bucket(bucket_name).blob(path)
    return blob
