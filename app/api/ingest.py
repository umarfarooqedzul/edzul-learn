from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.jwt import AuthUser, require_company_user
from app.db.session import get_session
from app.ingest import enqueue

router = APIRouter(tags=["ingest"])


class ChapterIn(BaseModel):
    number: int = Field(ge=1, le=99)
    title: str = Field(min_length=1, max_length=300)


class ChapterMapRow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    number: int = Field(ge=1, le=99)
    title: str = Field(min_length=1, max_length=300)
    start_page: int = Field(ge=1, alias="startPage")
    end_page: int = Field(ge=1, alias="endPage")


class SourceFileIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    gcs_uri: str = Field(alias="gcsUri", min_length=8)
    filename: str | None = Field(default=None, max_length=200)


class IngestRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    book_id: uuid.UUID = Field(alias="bookId")
    gcs_uri: str | None = Field(default=None, alias="gcsUri")
    files: list[SourceFileIn] | None = None
    replace_draft: bool = Field(default=False, alias="replaceDraft")
    chapter: ChapterIn | None = None
    chapter_map: list[ChapterMapRow] | None = Field(default=None, alias="chapterMap")
    language: str | None = None


@router.post("/v1/ingest")
def post_ingest(
    body: IngestRequest,
    user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    chapter = None
    if body.chapter is not None:
        chapter = {"number": body.chapter.number, "title": body.chapter.title}
    chapter_map = None
    if body.chapter_map:
        chapter_map = [
            {
                "number": row.number,
                "title": row.title,
                "startPage": row.start_page,
                "endPage": row.end_page,
            }
            for row in body.chapter_map
        ]
    files = None
    if body.files:
        files = [{"gcsUri": row.gcs_uri, "filename": row.filename} for row in body.files]
    return enqueue.enqueue_ingest(
        session,
        book_id=body.book_id,
        gcs_uri=body.gcs_uri or (files[0]["gcsUri"] if files else ""),
        requested_by=user.user_id,
        replace_draft=body.replace_draft,
        chapter=chapter,
        chapter_map=chapter_map,
        language=body.language,
        files=files,
    )


@router.get("/v1/ingest/{job_id}")
def get_ingest(
    job_id: uuid.UUID,
    _user: AuthUser = Depends(require_company_user),
    session: Session = Depends(get_session),
) -> dict:
    return enqueue.get_job(session, job_id)
