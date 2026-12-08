from __future__ import annotations

from fastapi import HTTPException, status

from app.ingest.uri import validate_gcs_uri


def _fail(code_status: int, message: str, code: str):
    raise HTTPException(status_code=code_status, detail={"error": message, "code": code})

MAX_SOURCE_FILES = 20


def normalize_source_files(
    files: list[dict] | None,
    gcs_uri: str | None = None,
) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    raw = files or []
    if raw:
        for item in raw:
            uri_raw = item.get("gcsUri") or item.get("gcs_uri") or ""
            uri = validate_gcs_uri(str(uri_raw))
            if uri in seen:
                _fail(
                    status.HTTP_400_BAD_REQUEST,
                    "Each PDF can appear only once.",
                    "DUPLICATE_FILE",
                )
            seen.add(uri)
            name = str(item.get("filename") or uri.rsplit("/", 1)[-1])[:200]
            rows.append({"gcsUri": uri, "filename": name or "file.pdf"})
    elif gcs_uri:
        uri = validate_gcs_uri(gcs_uri)
        rows.append({"gcsUri": uri, "filename": uri.rsplit("/", 1)[-1]})
    if not rows:
        _fail(
            status.HTTP_400_BAD_REQUEST,
            "Send gcsUri or files.",
            "MISSING_GCS_URI",
        )
    if len(rows) > MAX_SOURCE_FILES:
        _fail(
            status.HTTP_400_BAD_REQUEST,
            f"At most {MAX_SOURCE_FILES} PDFs per textbook.",
            "TOO_MANY_FILES",
        )
    return rows
