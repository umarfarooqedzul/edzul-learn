from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.jwt import AuthUser, require_company_user, require_user
from app.catalog import service
from app.ingest import enqueue
from app.catalog.schemas import BoardCreate, BookCreate, BookPatch, ChapterPatch, PublishBody
from app.db.session import get_session

router = APIRouter(tags=["catalog"])


def _is_company(user: AuthUser) -> bool:
    return user.user_type == "company"


@router.get("/v1/catalog/boards")
def get_boards(
    _user: AuthUser = Depends(require_user),
    session: Session = Depends(get_session),
) -> dict:
    return {"items": service.list_boards(session)}


@router.post("/v1/catalog/boards", status_code=201)
def post_board(
    body: BoardCreate,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    return service.create_board(session, slug=body.slug, name=body.name)


@router.get("/v1/catalog/books")
def get_books(
    board: str | None = None,
    grade: int | None = Query(default=None, ge=7, le=12),
    subject: str | None = None,
    status: str | None = None,
    user: AuthUser = Depends(require_user),
    session: Session = Depends(get_session),
) -> dict:
    return {
        "items": service.list_books(
            session,
            company=_is_company(user),
            board=board,
            grade=grade,
            subject=subject,
            status_filter=status,
        )
    }


@router.post("/v1/catalog/books", status_code=201)
def post_book(
    body: BookCreate,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    return service.create_book(
        session,
        board=body.board,
        grade=body.grade,
        subject=body.subject,
        title=body.title,
        edition=body.edition,
        language=body.language,
    )


@router.get("/v1/catalog/books/{book_id}")
def get_book(
    book_id: uuid.UUID,
    user: AuthUser = Depends(require_user),
    session: Session = Depends(get_session),
) -> dict:
    return service.get_book(session, book_id, company=_is_company(user))


@router.patch("/v1/catalog/books/{book_id}")
def patch_book(
    book_id: uuid.UUID,
    body: BookPatch,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    source_files = None
    if body.source_files is not None:
        source_files = [
            {"gcsUri": row.gcs_uri, "filename": row.filename} for row in body.source_files
        ]
    return service.patch_book(
        session,
        book_id,
        title=body.title,
        subject=body.subject,
        edition=body.edition,
        source_files=source_files,
    )


@router.post("/v1/catalog/books/{book_id}/publish")
def publish_book(
    book_id: uuid.UUID,
    body: PublishBody | None = None,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    revision = body.revision if body else None
    return service.publish_book(session, book_id, revision)


@router.post("/v1/catalog/books/{book_id}/unpublish")
def unpublish_book(
    book_id: uuid.UUID,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    return service.unpublish_book(session, book_id)


@router.post("/v1/catalog/books/{book_id}/rollback")
def rollback_book(
    book_id: uuid.UUID,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    return service.rollback_book(session, book_id)


@router.delete("/v1/catalog/books/{book_id}", status_code=204)
def delete_book(
    book_id: uuid.UUID,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> None:
    service.delete_book(session, book_id)


@router.post("/v1/catalog/books/{book_id}/reindex")
def reindex_book(
    book_id: uuid.UUID,
    user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    return enqueue.reindex_book(session, book_id, user.user_id)


@router.patch("/v1/catalog/chapters/{chapter_id}")
def patch_chapter(
    chapter_id: uuid.UUID,
    body: ChapterPatch,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    return service.patch_chapter(
        session,
        chapter_id,
        title=body.title,
        start_page=body.start_page,
        end_page=body.end_page,
    )
