from __future__ import annotations

import os
import socket
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm import Session

from app.db.models import Book, Chapter, Chunk, IngestJob
from app.db import session as db
from app.ingest.chunk import chunk_chapter
from app.ingest.embed import get_embedder
from app.ingest.errors import IngestError
from app.ingest.extract import assert_extractable, extract_pages
from app.ingest.figures import choose_figures, extract_raw_images, save_figures
from app.ingest.split import split_pages
from app.ingest.store import fetch_pdf

_LEASE = timedelta(minutes=35)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _owner() -> str:
    return os.environ.get("CLOUD_RUN_EXECUTION") or socket.gethostname()


def run_job(job_id: uuid.UUID) -> int:
    session = db.SessionLocal()
    try:
        if not _take_lease(session, job_id):
            return 0
        job = session.get(IngestJob, job_id)
        if job is None:
            return 0
        session.commit()
    except Exception:
        session.rollback()
        session.close()
        raise

    try:
        _process(session, job)
        session.commit()
        return 0
    except Exception as exc:
        session.rollback()
        _mark_failed(job_id, str(exc))
        return 1
    finally:
        session.close()


def _take_lease(session: Session, job_id: uuid.UUID) -> bool:
    owner = _owner()
    now = _now()
    result = session.execute(
        update(IngestJob)
        .where(IngestJob.id == job_id, IngestJob.status == "queued")
        .values(status="running", lease_owner=owner, leased_at=now)
    )
    if result.rowcount:
        return True
    cutoff = now - _LEASE
    result = session.execute(
        update(IngestJob)
        .where(
            IngestJob.id == job_id,
            IngestJob.status == "running",
            IngestJob.leased_at.is_not(None),
            IngestJob.leased_at < cutoff,
        )
        .values(status="running", lease_owner=owner, leased_at=now, error=None)
    )
    return bool(result.rowcount)


def _mark_failed(job_id: uuid.UUID, message: str) -> None:
    session = db.SessionLocal()
    try:
        session.execute(
            update(IngestJob)
            .where(IngestJob.id == job_id)
            .values(
                status="failed",
                error=message[:2000],
                finished_at=_now(),
            )
        )
        session.commit()
    finally:
        session.close()


def _progress(job_id: uuid.UUID, percent: int, stage: str, **extra) -> None:
    side = db.SessionLocal()
    try:
        row = side.get(IngestJob, job_id)
        if row is None:
            return
        stats = dict(row.stats or {})
        stats.update(extra)
        stats["percent"] = max(0, min(100, int(percent)))
        stats["stage"] = stage
        row.stats = stats
        flag_modified(row, "stats")
        side.commit()
    except Exception:
        side.rollback()
    finally:
        side.close()


def _process(session: Session, job: IngestJob) -> None:
    if job.book_id is None:
        raise IngestError("Job is missing bookId.", code="NO_BOOK")
    book = session.get(Book, job.book_id)
    if book is None:
        raise IngestError("Book not found.", code="NO_BOOK")
    if book.language != "en":
        raise IngestError("v1 only accepts English books (language=en).", code="INVALID_LANGUAGE")
    revision = job.revision_written or book.draft_revision
    if revision is None:
        raise IngestError("Book has no draft revision allocated.", code="NO_DRAFT")

    payload = job.chapter_map if isinstance(job.chapter_map, dict) else {}
    file_rows = payload.get("files") if isinstance(payload.get("files"), list) else []
    uris = [str(row.get("gcsUri") or row.get("gcs_uri") or "") for row in file_rows]
    uris = [uri for uri in uris if uri]
    if not uris:
        uris = [job.gcs_uri]
    pages: list = []
    docs: list[tuple[object, int]] = []
    chosen_figures = []
    try:
        next_page = 1
        for index, uri in enumerate(uris):
            _progress(
                job.id,
                8 + int(12 * index / max(len(uris), 1)),
                f"Downloading PDF {index + 1} of {len(uris)}",
            )
            pdf_bytes = fetch_pdf(uri)
            part_pages, doc = extract_pages(pdf_bytes, start_number=next_page)
            pages.extend(part_pages)
            docs.append((doc, next_page - 1))
            next_page = (part_pages[-1].number + 1) if part_pages else next_page
        _progress(job.id, 22, "Reading pages", pages=len(pages))
        chars = assert_extractable(pages)
        raw_figures = []
        for doc, offset in docs:
            raw_figures.extend(extract_raw_images(doc, page_offset=offset))
        chosen_figures = choose_figures(raw_figures)
        specs, needs_review = split_pages(
            pages,
            docs=docs,
            chapter=payload.get("chapter"),
            chapter_map=payload.get("chapterMap"),
        )
    finally:
        for doc, _offset in docs:
            try:
                doc.close()
            except Exception:
                pass
    _progress(job.id, 30, "Splitting chapters", pages=len(pages), chapters=len(specs))

    embedder = get_embedder()
    title_vectors: list[list[float] | None] = []
    titles = [spec.title for spec in specs]
    embedded_titles = embedder.embed(
        [title for spec, title in zip(specs, titles) if spec.number != 0]
    )
    title_iter = iter(embedded_titles)
    for spec in specs:
        if spec.number == 0:
            title_vectors.append(None)
        else:
            title_vectors.append(next(title_iter))
    _progress(job.id, 38, "Splitting chapters", pages=len(pages), chapters=len(specs))

    chunk_rows: list[tuple[int, object]] = []
    all_chunk_texts: list[str] = []
    for spec_index, spec in enumerate(specs):
        pieces = chunk_chapter(pages, spec)
        chunk_rows.append((spec_index, pieces))
        all_chunk_texts.extend(piece.text for piece in pieces)
    if not all_chunk_texts:
        raise IngestError("No extractable text after splitting.", code="NO_TEXT")
    _progress(
        job.id,
        45,
        "Embedding passages",
        pages=len(pages),
        chapters=len(specs),
        chunks=len(all_chunk_texts),
    )
    chunk_vectors: list[list[float]] = []
    batch = 16
    total_chunks = len(all_chunk_texts)
    for start in range(0, total_chunks, batch):
        chunk_vectors.extend(embedder.embed(all_chunk_texts[start : start + batch]))
        done = min(start + batch, total_chunks)
        _progress(
            job.id,
            45 + int(40 * done / total_chunks),
            "Embedding passages",
            pages=len(pages),
            chapters=len(specs),
            chunks=total_chunks,
        )
    vec_iter = iter(chunk_vectors)

    chapters: list[Chapter] = []
    for spec, title_vec in zip(specs, title_vectors):
        chapters.append(
            Chapter(
                book_id=book.id,
                revision=revision,
                number=spec.number,
                title=spec.title,
                start_page=spec.start_page,
                end_page=spec.end_page,
                title_embedding=title_vec,
            )
        )
    session.add_all(chapters)
    session.flush()

    chunks: list[Chunk] = []
    for spec_index, pieces in chunk_rows:
        chapter = chapters[spec_index]
        for piece in pieces:
            chunks.append(
                Chunk(
                    chapter_id=chapter.id,
                    book_id=book.id,
                    ordinal=piece.ordinal,
                    text=piece.text,
                    token_count=piece.token_count,
                    page_start=piece.page_start,
                    page_end=piece.page_end,
                    embedding=next(vec_iter),
                    revision=revision,
                    live=False,
                )
            )
    session.add_all(chunks)
    figure_count = save_figures(
        session,
        book_id=book.id,
        revision=revision,
        chapters=chapters,
        images=chosen_figures,
    )
    _progress(
        job.id,
        92,
        "Saving",
        pages=len(pages),
        chapters=len(chapters),
        chunks=len(chunks),
    )

    status = "needs_review" if needs_review else "succeeded"
    job.status = status
    job.revision_written = revision
    job.error = "TOC was weak; one unassigned chapter was written." if needs_review else None
    job.stats = {
        "pages": len(pages),
        "chapters": len(chapters),
        "chunks": len(chunks),
        "figures": figure_count,
        "characters": chars,
        "percent": 100,
        "stage": "Done",
    }
    job.finished_at = _now()
    book.updated_at = _now()
    # Never publish from ingest.
    session.flush()
