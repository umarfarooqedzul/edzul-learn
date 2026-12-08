from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.catalog.service import fail
from app.db.models import Book, Chapter, Chunk, IngestJob
from app.ingest.errors import IngestError
from app.ingest.execute import start_ingest_job
from app.ingest.files import normalize_source_files
from fastapi import status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def idempotency_key(book_id: uuid.UUID, gcs_uri: str, payload: dict) -> str:
    raw = f"{book_id}|{gcs_uri}|{_canonical(payload)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def job_json(job: IngestJob) -> dict:
    stats = job.stats if isinstance(job.stats, dict) else {}
    return {
        "jobId": str(job.id),
        "bookId": str(job.book_id) if job.book_id else None,
        "status": job.status,
        "gcsUri": job.gcs_uri,
        "revisionWritten": job.revision_written,
        "pages": stats.get("pages"),
        "chapters": stats.get("chapters"),
        "chunks": stats.get("chunks"),
        "percent": stats.get("percent"),
        "stage": stats.get("stage"),
        "error": job.error,
        "createdAt": job.created_at.isoformat() if job.created_at else None,
        "finishedAt": job.finished_at.isoformat() if job.finished_at else None,
    }


def reclaim_zombies(session: Session) -> None:
    cutoff = _now() - timedelta(minutes=35)
    session.execute(
        update(IngestJob)
        .where(
            IngestJob.status == "running",
            IngestJob.leased_at.is_not(None),
            IngestJob.leased_at < cutoff,
        )
        .values(status="failed", error="lease expired", finished_at=_now())
    )


def _delete_draft(session: Session, book: Book) -> None:
    revision = book.draft_revision
    if revision is None:
        return
    from app.ingest.figures import remove_stored_figures

    remove_stored_figures(session, book.id, revision=revision)
    session.execute(
        delete(Chunk).where(
            Chunk.book_id == book.id,
            Chunk.revision == revision,
            Chunk.live.is_(False),
        )
    )
    session.execute(
        delete(Chapter).where(Chapter.book_id == book.id, Chapter.revision == revision)
    )


def enqueue_ingest(
    session: Session,
    *,
    book_id: uuid.UUID,
    gcs_uri: str,
    requested_by: str,
    replace_draft: bool = False,
    chapter: dict | None = None,
    chapter_map: list[dict] | None = None,
    language: str | None = None,
    files: list[dict] | None = None,
) -> dict:
    if language is not None and language.strip().lower() != "en":
        fail(status.HTTP_400_BAD_REQUEST, "v1 only accepts English books (language=en).", "INVALID_LANGUAGE")
    if chapter is not None and chapter_map:
        fail(
            status.HTTP_400_BAD_REQUEST,
            "Send either chapter (single-chapter PDF) or a full-book ingest, not both.",
            "XOR_CHAPTER",
        )

    try:
        source_files = normalize_source_files(files, gcs_uri)
        gcs_uri = source_files[0]["gcsUri"]
    except IngestError as exc:
        fail(status.HTTP_400_BAD_REQUEST, str(exc), exc.code)

    book = session.get(Book, book_id)
    if book is None:
        fail(status.HTTP_404_NOT_FOUND, "Book not found.", "NOT_FOUND")
    if book.language != "en":
        fail(status.HTTP_400_BAD_REQUEST, "v1 only accepts English books (language=en).", "INVALID_LANGUAGE")

    if book.draft_revision is not None and not replace_draft:
        fail(
            status.HTTP_409_CONFLICT,
            "A draft revision already exists. Send replaceDraft=true to replace it.",
            "DRAFT_EXISTS",
        )

    payload = {
        "chapter": chapter,
        "chapterMap": chapter_map,
        "files": source_files,
    }
    key = idempotency_key(book.id, gcs_uri, payload)
    reclaim_zombies(session)

    existing = session.scalar(
        select(IngestJob).where(
            IngestJob.idempotency_key == key,
            IngestJob.status.in_(("queued", "running")),
        )
    )
    if existing is not None:
        return job_json(existing)

    if replace_draft and book.draft_revision is not None:
        _delete_draft(session, book)
    elif book.draft_revision is None:
        book.draft_revision = book.revision + 1
    book.source_files = source_files
    book.updated_at = _now()

    job = IngestJob(
        book_id=book.id,
        gcs_uri=gcs_uri,
        requested_by=requested_by,
        status="queued",
        revision_written=book.draft_revision,
        idempotency_key=key,
        chapter_map=payload,
        stats={"percent": 0, "stage": "Queued"},
    )
    session.add(job)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        again = session.scalar(
            select(IngestJob).where(
                IngestJob.idempotency_key == key,
                IngestJob.status.in_(("queued", "running")),
            )
        )
        if again is not None:
            return job_json(again)
        fail(status.HTTP_409_CONFLICT, "An ingest job is already active.", "ACTIVE_JOB")

    session.commit()
    try:
        start_ingest_job(job.id)
    except Exception as exc:
        session.execute(
            update(IngestJob)
            .where(IngestJob.id == job.id)
            .values(
                status="failed",
                error=f"jobs.run failed: {exc}"[:2000],
                finished_at=_now(),
            )
        )
        session.commit()
        session.refresh(job)
    session.refresh(job)
    return job_json(job)


def get_job(session: Session, job_id: uuid.UUID) -> dict:
    job = session.get(IngestJob, job_id)
    if job is None:
        fail(status.HTTP_404_NOT_FOUND, "Ingest job not found.", "NOT_FOUND")
    return job_json(job)


def reindex_book(session: Session, book_id: uuid.UUID, requested_by: str) -> dict:
    last = session.scalar(
        select(IngestJob)
        .where(IngestJob.book_id == book_id)
        .order_by(IngestJob.created_at.desc())
    )
    if last is None:
        fail(
            status.HTTP_409_CONFLICT,
            "No previous ingest to reindex. POST /v1/ingest with a gcsUri first.",
            "NO_PREVIOUS_INGEST",
        )
    payload = last.chapter_map if isinstance(last.chapter_map, dict) else {}
    book = session.get(Book, book_id)
    files = None
    if book is not None and isinstance(book.source_files, list) and book.source_files:
        files = book.source_files
    elif isinstance(payload.get("files"), list) and payload.get("files"):
        files = payload.get("files")
    return enqueue_ingest(
        session,
        book_id=book_id,
        gcs_uri=last.gcs_uri,
        requested_by=requested_by,
        replace_draft=True,
        chapter=payload.get("chapter"),
        chapter_map=payload.get("chapterMap"),
        files=files,
    )
