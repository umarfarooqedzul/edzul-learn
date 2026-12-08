from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import NoReturn

from fastapi import HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.catalog.canon import canon_subject
from app.catalog.schemas import book_json, board_json, chapter_json
from app.db.models import Board, Book, Chapter, Chunk, Figure, IngestJob
from app.ingest.figures import remove_stored_figures
from app.ingest.files import normalize_source_files

_EN = "en"


def fail(code_status: int, message: str, code: str) -> NoReturn:
    raise HTTPException(
        status_code=code_status,
        detail={"error": message, "code": code},
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _get_book(session: Session, book_id: uuid.UUID) -> Book:
    book = session.get(Book, book_id)
    if book is None:
        fail(status.HTTP_404_NOT_FOUND, "Book not found.", "NOT_FOUND")
    return book


def _visible_to_tenant(book: Book) -> bool:
    return book.status == "published"


def ensure_language(language: str) -> str:
    value = language.strip().lower()
    if value != _EN:
        fail(
            status.HTTP_400_BAD_REQUEST,
            "v1 only accepts English books (language=en).",
            "INVALID_LANGUAGE",
        )
    return _EN


def resolve_subject(raw: str) -> tuple[str, str]:
    display = " ".join(raw.strip().split())
    canon = canon_subject(display)
    if canon is None:
        fail(
            status.HTTP_400_BAD_REQUEST,
            f"Unknown subject '{raw}'.",
            "UNKNOWN_SUBJECT",
        )
    return display, canon


def list_boards(session: Session) -> list[dict]:
    rows = session.scalars(select(Board).order_by(Board.slug)).all()
    return [board_json(row.slug, row.name) for row in rows]


def create_board(session: Session, *, slug: str, name: str) -> dict:
    board = Board(slug=slug.strip().lower(), name=name.strip())
    session.add(board)
    try:
        session.flush()
    except IntegrityError:
        fail(status.HTTP_409_CONFLICT, "Board already exists.", "DUPLICATE_BOARD")
    return board_json(board.slug, board.name)


def list_books(
    session: Session,
    *,
    company: bool,
    board: str | None,
    grade: int | None,
    subject: str | None,
    status_filter: str | None,
) -> list[dict]:
    stmt = select(Book)
    if not company:
        stmt = stmt.where(Book.status == "published")
    elif status_filter:
        stmt = stmt.where(Book.status == status_filter)
    if board:
        stmt = stmt.where(Book.board_slug == board)
    if grade is not None:
        stmt = stmt.where(Book.grade == grade)
    if subject:
        canon = canon_subject(subject) or subject
        stmt = stmt.where(Book.subject_canon == canon)
    stmt = stmt.order_by(Book.grade, Book.subject_canon, Book.title)
    books = list(session.scalars(stmt).all())
    if not company or not books:
        return [book_json(row) for row in books]
    latest = list(
        session.scalars(
            select(IngestJob)
            .where(IngestJob.book_id.in_([row.id for row in books]))
            .distinct(IngestJob.book_id)
            .order_by(IngestJob.book_id, IngestJob.created_at.desc())
        ).all()
    )
    by_book = {job.book_id: job for job in latest}
    return [
        book_json(row, jobs=[by_book[row.id]] if row.id in by_book else [])
        for row in books
    ]


def _chapters_for(session: Session, book: Book, revision: int | None) -> list[Chapter]:
    if revision is None or revision < 1:
        return []
    stmt = (
        select(Chapter)
        .where(Chapter.book_id == book.id, Chapter.revision == revision)
        .order_by(Chapter.number, Chapter.title)
    )
    return list(session.scalars(stmt).all())


def get_book(session: Session, book_id: uuid.UUID, *, company: bool) -> dict:
    book = _get_book(session, book_id)
    if not company and not _visible_to_tenant(book):
        fail(status.HTTP_404_NOT_FOUND, "Book not found.", "NOT_FOUND")
    revision = book.draft_revision if company and book.draft_revision else book.revision
    chapters = _chapters_for(session, book, revision)
    jobs = None
    if company:
        jobs = list(
            session.scalars(
                select(IngestJob)
                .where(IngestJob.book_id == book.id)
                .order_by(IngestJob.created_at.desc())
                .limit(20)
            ).all()
        )
    return book_json(book, chapters=chapters, jobs=jobs)


def create_book(
    session: Session,
    *,
    board: str,
    grade: int,
    subject: str,
    title: str,
    edition: str,
    language: str,
) -> dict:
    ensure_language(language)
    display, canon = resolve_subject(subject)
    slug = board.strip().lower()
    if session.get(Board, slug) is None:
        fail(status.HTTP_400_BAD_REQUEST, f"Unknown board '{board}'.", "UNKNOWN_BOARD")
    book = Book(
        board_slug=slug,
        grade=grade,
        subject=display,
        subject_canon=canon,
        title=title.strip(),
        edition=edition.strip(),
        language=_EN,
        status="draft",
        revision=0,
        draft_revision=None,
    )
    session.add(book)
    try:
        session.flush()
    except IntegrityError:
        fail(
            status.HTTP_409_CONFLICT,
            "A book with this board, grade, subject, title, edition, and language already exists.",
            "DUPLICATE_BOOK",
        )
    return book_json(book, chapters=[], jobs=[])


def patch_book(
    session: Session,
    book_id: uuid.UUID,
    *,
    title: str | None,
    subject: str | None,
    edition: str | None,
    source_files: list[dict] | None = None,
) -> dict:
    book = _get_book(session, book_id)
    if title is not None:
        book.title = title.strip()
    if edition is not None:
        book.edition = edition.strip()
    if subject is not None:
        display, canon = resolve_subject(subject)
        book.subject = display
        book.subject_canon = canon
    if source_files is not None:
        incoming = normalize_source_files(source_files)
        existing = {row.get("gcsUri") for row in (book.source_files or [])}
        if {row["gcsUri"] for row in incoming} != existing:
            fail(
                status.HTTP_400_BAD_REQUEST,
                "Reorder the existing PDFs only. Upload to add or replace files.",
                "SOURCE_FILES_MISMATCH",
            )
        book.source_files = incoming
        flag_modified(book, "source_files")
    book.updated_at = _now()
    try:
        session.flush()
    except IntegrityError:
        fail(
            status.HTTP_409_CONFLICT,
            "A book with this board, grade, subject, title, edition, and language already exists.",
            "DUPLICATE_BOOK",
        )
    return get_book(session, book.id, company=True)


def patch_chapter(
    session: Session,
    chapter_id: uuid.UUID,
    *,
    title: str | None,
    start_page: int | None,
    end_page: int | None,
) -> dict:
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        fail(status.HTTP_404_NOT_FOUND, "Chapter not found.", "NOT_FOUND")
    book = _get_book(session, chapter.book_id)
    if book.draft_revision is None or chapter.revision != book.draft_revision:
        fail(
            status.HTTP_409_CONFLICT,
            "Only chapters on the unpublished draft can be edited.",
            "NOT_DRAFT_CHAPTER",
        )
    if title is not None:
        chapter.title = title.strip()
        if chapter.number != 0:
            try:
                from app.ingest.embed import get_embedder

                chapter.title_embedding = get_embedder().embed([chapter.title])[0]
            except Exception:
                pass
    if start_page is not None:
        chapter.start_page = start_page
    if end_page is not None:
        chapter.end_page = end_page
    if (
        chapter.start_page is not None
        and chapter.end_page is not None
        and chapter.end_page < chapter.start_page
    ):
        fail(
            status.HTTP_400_BAD_REQUEST,
            "endPage must be greater than or equal to startPage.",
            "INVALID_PAGE_RANGE",
        )
    book.updated_at = _now()
    session.flush()
    return chapter_json(chapter)


def publish_book(session: Session, book_id: uuid.UUID, revision: int | None) -> dict:
    book = _get_book(session, book_id)
    if book.draft_revision is None:
        fail(
            status.HTTP_409_CONFLICT,
            "No draft revision to publish.",
            "NO_DRAFT",
        )
    n = book.draft_revision
    if revision is not None and revision != n:
        fail(
            status.HTTP_400_BAD_REQUEST,
            "revision must equal the current draftRevision.",
            "REVISION_MISMATCH",
        )

    session.execute(
        update(Chunk).where(Chunk.book_id == book.id, Chunk.live.is_(True)).values(live=False)
    )
    session.execute(
        update(Chunk)
        .where(Chunk.book_id == book.id, Chunk.revision == n)
        .values(live=True)
    )
    session.execute(
        update(Figure).where(Figure.book_id == book.id, Figure.live.is_(True)).values(live=False)
    )
    session.execute(
        update(Figure).where(Figure.book_id == book.id, Figure.revision == n).values(live=True)
    )
    remove_stored_figures(session, book.id, revision_below=n - 1)
    book.status = "published"
    book.revision = n
    book.draft_revision = None
    book.updated_at = _now()
    session.execute(delete(Chunk).where(Chunk.book_id == book.id, Chunk.revision < n - 1))
    session.execute(delete(Chapter).where(Chapter.book_id == book.id, Chapter.revision < n - 1))
    session.flush()
    return get_book(session, book.id, company=True)


def unpublish_book(session: Session, book_id: uuid.UUID) -> dict:
    book = _get_book(session, book_id)
    book.status = "draft"
    book.updated_at = _now()
    session.flush()
    return get_book(session, book.id, company=True)


def rollback_book(session: Session, book_id: uuid.UUID) -> dict:
    book = _get_book(session, book_id)
    n = book.revision
    prev = n - 1
    if prev < 1:
        fail(
            status.HTTP_409_CONFLICT,
            "No previous revision to roll back to.",
            "NO_PREVIOUS_REVISION",
        )
    prev_exists = session.scalar(
        select(Chapter.id).where(Chapter.book_id == book.id, Chapter.revision == prev).limit(1)
    )
    if prev_exists is None:
        fail(
            status.HTTP_409_CONFLICT,
            "Previous revision is missing.",
            "NO_PREVIOUS_REVISION",
        )

    session.execute(
        update(Chunk).where(Chunk.book_id == book.id, Chunk.live.is_(True)).values(live=False)
    )
    session.execute(
        update(Chunk)
        .where(Chunk.book_id == book.id, Chunk.revision == prev)
        .values(live=True)
    )
    session.execute(
        update(Figure).where(Figure.book_id == book.id, Figure.live.is_(True)).values(live=False)
    )
    session.execute(
        update(Figure).where(Figure.book_id == book.id, Figure.revision == prev).values(live=True)
    )
    remove_stored_figures(session, book.id, revision=n)
    book.status = "published"
    book.revision = prev
    book.draft_revision = None
    book.updated_at = _now()
    session.execute(delete(Chunk).where(Chunk.book_id == book.id, Chunk.revision == n))
    session.execute(delete(Chapter).where(Chapter.book_id == book.id, Chapter.revision == n))
    session.flush()
    return get_book(session, book.id, company=True)


def delete_book(session: Session, book_id: uuid.UUID) -> None:
    book = session.get(Book, book_id)
    if book is None:
        return
    remove_stored_figures(session, book.id)
    session.execute(delete(Chunk).where(Chunk.book_id == book.id))
    session.execute(delete(Chapter).where(Chapter.book_id == book.id))
    session.execute(delete(IngestJob).where(IngestJob.book_id == book.id))
    session.delete(book)
    session.flush()

