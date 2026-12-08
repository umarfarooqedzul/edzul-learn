from __future__ import annotations

import time
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Figure
from app.ingest.embed import get_embedder
from app.retrieve.generate import citations_from, write_from_chunks
from app.retrieve.scope import Resolved, is_chapter_index_question, missing_prompt, resolve
from app.retrieve.search import Hit, filter_book_hint, list_published_chapters, search_chunks

_AUTO_GAP = 0.08
_AUTO_HIGH = 0.78
_AUTO_SECOND = 0.70
_NOT_FOUND = 0.45


def _scope_json(resolved: Resolved, hit: Hit | None = None) -> dict:
    return {
        "board": resolved.board,
        "grade": resolved.grade,
        "subject": resolved.subject,
        "chapterId": str(hit.chapter_id) if hit else (str(resolved.chapter_id) if resolved.chapter_id else None),
        "chapterNumber": hit.chapter_number if hit else resolved.chapter_number,
        "bookId": str(hit.book_id) if hit else (str(resolved.book_id) if resolved.book_id else None),
        "topic": resolved.topic,
    }


def _picker_rows(options: list[tuple]) -> list[dict]:
    rows = []
    for i, (chapter, book) in enumerate(options, start=1):
        n = chapter.number if chapter.number else 0
        label = f"{book.title} · Ch. {n} · {chapter.title}"
        rows.append(
            {
                "option": i,
                "name": label,
                "label": label,
                "chapterId": str(chapter.id),
                "bookId": str(book.id),
                "grade": book.grade,
                "subject": book.subject_canon,
            }
        )
    return rows


def _pending_from_rows(rows: list[dict], resolved: Resolved) -> dict:
    return {
        "candidates": [
            {
                "index": row["option"],
                "chapterId": row["chapterId"],
                "bookId": row["bookId"],
                "title": row["name"],
            }
            for row in rows
        ],
        "originalQuestion": resolved.original_question or resolved.question,
        "scope": {
            "board": resolved.board,
            "grade": resolved.grade,
            "subject": resolved.subject,
        },
    }


def _answer(
    *,
    summary: str,
    hits: list[Hit],
    resolved: Resolved,
    path: str,
    started: float,
    figures: list[dict] | None = None,
) -> dict:
    hit = hits[0] if hits else None
    return {
        "action": "answer",
        "summary": summary,
        "citations": citations_from(hits),
        "figures": figures or [],
        "scope": _scope_json(resolved, hit),
        "data": None,
        "meta": {
            "path": path,
            "chunkCount": len(hits),
            "latencyMs": int((time.monotonic() - started) * 1000),
        },
    }


def _ask_user(*, summary: str, rows: list[dict] | None, resolved: Resolved, path: str, started: float) -> dict:
    pending = _pending_from_rows(rows, resolved) if rows else None
    return {
        "action": "ask_user",
        "summary": summary,
        "citations": [],
        "figures": [],
        "scope": _scope_json(resolved),
        "data": rows,
        "pending": pending,
        "meta": {
            "path": path,
            "chunkCount": 0,
            "latencyMs": int((time.monotonic() - started) * 1000),
        },
    }


def _not_found(resolved: Resolved, started: float) -> dict:
    return _answer(
        summary=f"I could not find that in Grade {resolved.grade} {resolved.subject}.",
        hits=[],
        resolved=resolved,
        path="not_found",
        started=started,
    )


def figures_for_hits(session: Session, hits: list[Hit], *, limit: int = 8) -> list[dict]:
    pages_by_book: dict = {}
    for hit in hits:
        if hit.page_start is None:
            continue
        end = hit.page_end or hit.page_start
        if end < hit.page_start:
            end = hit.page_start
        pages_by_book.setdefault(hit.book_id, set()).update(range(hit.page_start, end + 1))
    found: list[dict] = []
    for book_id, pages in pages_by_book.items():
        if not pages:
            continue
        rows = session.scalars(
            select(Figure)
            .where(
                Figure.book_id == book_id,
                Figure.live.is_(True),
                Figure.page.in_(pages),
            )
            .order_by(Figure.page, Figure.ordinal)
        ).all()
        for row in rows:
            found.append(
                {
                    "id": str(row.id),
                    "page": row.page,
                    "width": row.width,
                    "height": row.height,
                }
            )
            if len(found) >= limit:
                return found
    return found


def _generate(session: Session, resolved: Resolved, hits: list[Hit], path: str, started: float) -> dict:
    figures = figures_for_hits(session, hits)
    summary = write_from_chunks(
        intent=resolved.intent,
        question=resolved.question,
        topic=resolved.topic,
        grade=resolved.grade or 0,
        subject=resolved.subject or "",
        hits=hits,
        figures=figures,
    )
    return _answer(
        summary=summary,
        hits=hits,
        resolved=resolved,
        path=path,
        started=started,
        figures=figures,
    )


def _score_chapters(session: Session, resolved: Resolved, query_vec: list[float]) -> list[tuple[float, object, object]]:
    pairs = [
        (chapter, book)
        for chapter, book in list_published_chapters(
            session,
            board=resolved.board,
            grade=resolved.grade or 0,
            subject=resolved.subject or "",
            book_id=resolved.book_id,
        )
        if chapter.number != 0
    ]
    pairs = filter_book_hint(pairs, resolved.book_hint)
    if not pairs:
        return []
    probes = search_chunks(
        session,
        query_vec,
        board=resolved.board,
        grade=resolved.grade or 0,
        subject=resolved.subject or "",
        book_id=resolved.book_id,
        limit=40,
    )
    probe_by_ch: dict[uuid.UUID, list[float]] = {}
    for hit in probes:
        probe_by_ch.setdefault(hit.chapter_id, []).append(hit.score)

    ranked: list[tuple[float, object, object]] = []
    for chapter, book in pairs:
        title_score = None
        if chapter.title_embedding is not None:
            title_score = _cosine(query_vec, list(chapter.title_embedding))
        probe_scores = sorted(probe_by_ch.get(chapter.id, []), reverse=True)[:3]
        probe = probe_scores[0] if probe_scores else 0.0
        if title_score is None:
            combined = probe
        else:
            combined = 0.6 * title_score + 0.4 * probe
        ranked.append((combined, chapter, book))
    ranked.sort(key=lambda row: row[0], reverse=True)
    return ranked


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    num = sum(x * y for x, y in zip(a, b))
    da = sum(x * x for x in a) ** 0.5
    db = sum(y * y for y in b) ** 0.5
    if da == 0 or db == 0:
        return 0.0
    return num / (da * db)


def _auto_pick(ranked: list[tuple[float, object, object]]) -> tuple[str, list]:
    if not ranked:
        return "none", []
    best = ranked[0][0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    if best < _NOT_FOUND:
        return "none", []
    if best - second >= _AUTO_GAP or (best >= _AUTO_HIGH and second < _AUTO_SECOND):
        return "one", ranked[:1]
    close = [row for row in ranked if best - row[0] <= _AUTO_GAP]
    if len(close) >= 2:
        return "many", close[:5]
    return "one", ranked[:1]


def ask(
    session: Session,
    *,
    question: str,
    history: list[dict] | None = None,
    scope: dict | None = None,
    pending: dict | None = None,
) -> dict:
    started = time.monotonic()
    resolved = resolve(question, history=history, scope=scope, pending=pending)
    if resolved.greeting:
        return _answer(
            summary=resolved.greeting,
            hits=[],
            resolved=resolved,
            path="greeting",
            started=started,
        )
    if not resolved.grade or not resolved.subject:
        return _ask_user(
            summary=missing_prompt(resolved.grade, resolved.subject),
            rows=None,
            resolved=resolved,
            path="missing",
            started=started,
        )

    if is_chapter_index_question(resolved.question):
        rows = [
            (chapter, book)
            for chapter, book in list_published_chapters(
                session,
                board=resolved.board,
                grade=resolved.grade,
                subject=resolved.subject,
                book_id=resolved.book_id,
            )
            if chapter.number != 0
        ]
        rows = filter_book_hint(rows, resolved.book_hint)
        if not rows:
            return _not_found(resolved, started)
        lines: list[str] = []
        current_book = None
        for chapter, book in rows:
            if current_book != book.id:
                current_book = book.id
                lines.append(f"**{book.title}** (Grade {book.grade} {book.subject_canon})")
            lines.append(f"{chapter.number}. {chapter.title}")
        return _answer(
            summary="Chapters in this textbook:\n\n" + "\n".join(lines),
            hits=[],
            resolved=resolved,
            path="retrieve:index",
            started=started,
        )

    query_text = resolved.topic or resolved.question
    query_vec = get_embedder().embed([query_text])[0]

    if resolved.chapter_id:
        hits = search_chunks(
            session,
            query_vec,
            board=resolved.board,
            grade=resolved.grade,
            subject=resolved.subject,
            chapter_id=resolved.chapter_id,
            book_id=resolved.book_id,
        )
        if not hits:
            return _not_found(resolved, started)
        path = "retrieve:pending" if resolved.pending_bound else "retrieve:chapter"
        return _generate(session, resolved, hits, path, started)

    if resolved.chapter_number is not None or resolved.chapter_title:
        rows = list_published_chapters(
            session,
            board=resolved.board,
            grade=resolved.grade,
            subject=resolved.subject,
            number=resolved.chapter_number,
            book_id=resolved.book_id,
        )
        rows = filter_book_hint(rows, resolved.book_hint)
        rows = [(ch, book) for ch, book in rows if ch.number != 0]
        if resolved.chapter_title and rows:
            titled = [
                (ch, book)
                for ch, book in rows
                if resolved.chapter_title.lower() in ch.title.lower()
                or ch.title.lower() in resolved.chapter_title.lower()
            ]
            if titled:
                rows = titled
            elif resolved.chapter_number is not None and len(rows) == 1:
                # number matched but title looks different → ask
                return _ask_user(
                    summary="I found that chapter number, but the title does not match. Which one did you mean?",
                    rows=_picker_rows(rows),
                    resolved=resolved,
                    path="ask:chapter_title",
                    started=started,
                )
        if not rows:
            return _not_found(resolved, started)
        if len(rows) > 1:
            return _ask_user(
                summary="Which chapter did you mean?",
                rows=_picker_rows(rows),
                resolved=resolved,
                path="ask:chapter",
                started=started,
            )
        chapter, book = rows[0]
        hits = search_chunks(
            session,
            query_vec,
            board=resolved.board,
            grade=resolved.grade,
            subject=resolved.subject,
            chapter_id=chapter.id,
            book_id=book.id,
        )
        if not hits:
            return _not_found(resolved, started)
        return _generate(session, resolved, hits, "retrieve:chapter", started)

    ranked = _score_chapters(session, resolved, query_vec)
    decision, picked = _auto_pick(ranked)
    if decision == "none":
        hits = search_chunks(
            session,
            query_vec,
            board=resolved.board,
            grade=resolved.grade,
            subject=resolved.subject,
            book_id=resolved.book_id,
            limit=8,
        )
        # Isolation still applies via WHERE. If scores are all weak, do not invent.
        if not hits or hits[0].score < _NOT_FOUND:
            return _not_found(resolved, started)
        return _generate(session, resolved, hits, "retrieve:grade_subject", started)
    if decision == "many":
        options = [(ch, book) for _, ch, book in picked]
        return _ask_user(
            summary="Which chapter did you mean?",
            rows=_picker_rows(options),
            resolved=resolved,
            path="ask:topic",
            started=started,
        )
    chapter, book = picked[0][1], picked[0][2]
    hits = search_chunks(
        session,
        query_vec,
        board=resolved.board,
        grade=resolved.grade,
        subject=resolved.subject,
        chapter_id=chapter.id,
        book_id=book.id,
    )
    if not hits:
        return _not_found(resolved, started)
    return _generate(session, resolved, hits, "retrieve:topic", started)
