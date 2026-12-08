from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.db.models import Book, Chapter, Chunk


@dataclass
class Hit:
    chunk_id: uuid.UUID
    text: str
    page_start: int | None
    page_end: int | None
    score: float
    chapter_id: uuid.UUID
    chapter_number: int
    chapter_title: str
    book_id: uuid.UUID
    book_title: str
    grade: int
    subject: str
    board: str


def _published_join(stmt: Select, *, board: str, grade: int, subject: str) -> Select:
    return (
        stmt.join(Chapter, Chapter.id == Chunk.chapter_id)
        .join(Book, Book.id == Chapter.book_id)
        .where(
            Book.status == "published",
            Book.language == "en",
            Book.board_slug == board,
            Book.grade == grade,
            Book.subject_canon == subject,
            Chunk.live.is_(True),
            Chapter.revision == Book.revision,
            Chunk.revision == Chapter.revision,
            Chunk.book_id == Book.id,
        )
    )


def search_chunks(
    session: Session,
    query_vec: list[float],
    *,
    board: str,
    grade: int,
    subject: str,
    chapter_id: uuid.UUID | None = None,
    book_id: uuid.UUID | None = None,
    limit: int = 8,
) -> list[Hit]:
    score = (1 - Chunk.embedding.cosine_distance(query_vec)).label("score")
    stmt = select(
        Chunk.id,
        Chunk.text,
        Chunk.page_start,
        Chunk.page_end,
        score,
        Chapter.id,
        Chapter.number,
        Chapter.title,
        Book.id,
        Book.title,
        Book.grade,
        Book.subject,
        Book.board_slug,
    )
    stmt = _published_join(stmt, board=board, grade=grade, subject=subject)
    if chapter_id is not None:
        stmt = stmt.where(Chunk.chapter_id == chapter_id)
    if book_id is not None:
        stmt = stmt.where(Book.id == book_id)
    stmt = stmt.order_by(Chunk.embedding.cosine_distance(query_vec)).limit(limit)
    rows = session.execute(stmt).all()
    return [
        Hit(
            chunk_id=row[0],
            text=row[1],
            page_start=row[2],
            page_end=row[3],
            score=float(row[4] or 0),
            chapter_id=row[5],
            chapter_number=row[6],
            chapter_title=row[7],
            book_id=row[8],
            book_title=row[9],
            grade=row[10],
            subject=row[11],
            board=row[12],
        )
        for row in rows
    ]


def list_published_chapters(
    session: Session,
    *,
    board: str,
    grade: int,
    subject: str,
    number: int | None = None,
    book_id: uuid.UUID | None = None,
) -> list[tuple[Chapter, Book]]:
    stmt = (
        select(Chapter, Book)
        .join(Book, Book.id == Chapter.book_id)
        .where(
            Book.status == "published",
            Book.language == "en",
            Book.board_slug == board,
            Book.grade == grade,
            Book.subject_canon == subject,
            Chapter.revision == Book.revision,
        )
    )
    if number is not None:
        stmt = stmt.where(Chapter.number == number)
    if book_id is not None:
        stmt = stmt.where(Book.id == book_id)
    stmt = stmt.order_by(Book.title, Chapter.number, Chapter.title)
    return list(session.execute(stmt).all())


def filter_book_hint(rows: list[tuple[Chapter, Book]], hint: str | None) -> list[tuple[Chapter, Book]]:
    if not hint:
        return rows
    if hint == "exemplar":
        matched = [r for r in rows if "exemplar" in r[1].title.lower()]
        return matched or rows
    if hint == "ncert":
        matched = [r for r in rows if "exemplar" not in r[1].title.lower()]
        return matched or rows
    return rows
