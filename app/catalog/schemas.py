from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class BoardCreate(BaseModel):
    slug: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)


class BookCreate(BaseModel):
    board: str = Field(min_length=1, max_length=64)
    grade: int = Field(ge=7, le=12)
    subject: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=300)
    edition: str = Field(default="", max_length=80)
    language: str = Field(default="en", min_length=2, max_length=8)


class SourceFilePatch(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    gcs_uri: str = Field(alias="gcsUri", min_length=8)
    filename: str | None = Field(default=None, max_length=200)


class BookPatch(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    title: str | None = Field(default=None, min_length=1, max_length=300)
    subject: str | None = Field(default=None, min_length=1, max_length=200)
    edition: str | None = Field(default=None, max_length=80)
    source_files: list[SourceFilePatch] | None = Field(default=None, alias="sourceFiles")


class ChapterPatch(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    title: str | None = Field(default=None, min_length=1, max_length=300)
    start_page: int | None = Field(default=None, ge=1, alias="startPage")
    end_page: int | None = Field(default=None, ge=1, alias="endPage")


class PublishBody(BaseModel):
    revision: int | None = Field(default=None, ge=1)


def board_json(slug: str, name: str) -> dict:
    return {"slug": slug, "name": name}


def chapter_json(chapter) -> dict:
    return {
        "id": str(chapter.id),
        "bookId": str(chapter.book_id),
        "revision": chapter.revision,
        "number": chapter.number,
        "title": chapter.title,
        "startPage": chapter.start_page,
        "endPage": chapter.end_page,
    }


def job_json(job) -> dict:
    stats = job.stats if isinstance(job.stats, dict) else {}
    return {
        "id": str(job.id),
        "jobId": str(job.id),
        "bookId": str(job.book_id) if job.book_id else None,
        "status": job.status,
        "revisionWritten": job.revision_written,
        "gcsUri": job.gcs_uri,
        "pages": stats.get("pages"),
        "chapters": stats.get("chapters"),
        "chunks": stats.get("chunks"),
        "percent": stats.get("percent"),
        "stage": stats.get("stage"),
        "error": job.error,
        "createdAt": _iso(job.created_at),
        "finishedAt": _iso(job.finished_at),
    }


def book_json(book, *, chapters: list | None = None, jobs: list | None = None) -> dict:
    payload = {
        "id": str(book.id),
        "board": book.board_slug,
        "grade": book.grade,
        "subject": book.subject,
        "subjectCanon": book.subject_canon,
        "title": book.title,
        "edition": book.edition,
        "language": book.language,
        "status": book.status,
        "revision": book.revision,
        "draftRevision": book.draft_revision,
        "sourceFiles": list(book.source_files or []),
        "createdAt": _iso(book.created_at),
        "updatedAt": _iso(book.updated_at),
    }
    if chapters is not None:
        payload["chapters"] = [chapter_json(ch) for ch in chapters]
    if jobs is not None:
        payload["ingestJobs"] = [job_json(job) for job in jobs]
    return payload


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()
