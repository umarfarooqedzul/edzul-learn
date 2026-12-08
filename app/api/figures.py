from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth.jwt import AuthUser, require_ask_user
from app.db.models import Book, Figure
from app.db.session import get_session
from app.ingest.store import get_store

router = APIRouter(tags=["figures"])


@router.get("/v1/figures/{figure_id}")
def get_figure(
    figure_id: uuid.UUID,
    _user: AuthUser = Depends(require_ask_user),
    session: Session = Depends(get_session),
) -> Response:
    figure = session.get(Figure, figure_id)
    book = session.get(Book, figure.book_id) if figure is not None else None
    if (
        figure is None
        or book is None
        or not figure.live
        or book.status != "published"
        or figure.revision != book.revision
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "Figure not found.", "code": "NOT_FOUND"},
        )
    data = get_store().download(figure.gcs_uri)
    return Response(content=data, media_type="image/png")
