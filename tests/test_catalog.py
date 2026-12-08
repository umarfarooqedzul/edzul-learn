from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models import Book, Chapter, Chunk
from app.db import session as db
from tests.conftest import auth_header

SCIENCE = {
    "board": "cbse",
    "grade": 9,
    "subject": "Science",
    "title": "Science",
    "edition": "2024",
    "language": "en",
}


def _code(res) -> str | None:
    detail = res.json().get("detail")
    if isinstance(detail, dict):
        return detail.get("code")
    return None


def _create_book(client, extra=None):
    body = {**SCIENCE, **(extra or {})}
    return client.post("/v1/catalog/books", json=body, headers=auth_header("company"))


def _seed_revision(book_id: str, revision: int, *, title: str, number: int = 6) -> str:
    session = db.SessionLocal()
    try:
        bid = uuid.UUID(book_id)
        row = session.get(Book, bid)
        assert row is not None
        row.draft_revision = revision
        chapter = Chapter(
            book_id=bid,
            revision=revision,
            number=number,
            title=title,
            start_page=69,
            end_page=90,
        )
        session.add(chapter)
        session.flush()
        session.add(
            Chunk(
                chapter_id=chapter.id,
                book_id=bid,
                ordinal=1,
                text=f"{title} excerpt",
                embedding=[0.01] * 768,
                revision=revision,
                live=False,
            )
        )
        session.commit()
        return str(chapter.id)
    finally:
        session.close()


def _live_revisions(book_id: str) -> set[int]:
    session = db.SessionLocal()
    try:
        rows = session.scalars(
            select(Chunk.revision).where(
                Chunk.book_id == uuid.UUID(book_id), Chunk.live.is_(True)
            )
        ).all()
        return set(rows)
    finally:
        session.close()


def _chapter_revisions(book_id: str) -> set[int]:
    session = db.SessionLocal()
    try:
        rows = session.scalars(
            select(Chapter.revision).where(Chapter.book_id == uuid.UUID(book_id))
        ).all()
        return set(rows)
    finally:
        session.close()


def test_staff_cannot_create_book(db_client):
    res = db_client.post("/v1/catalog/books", json=SCIENCE, headers=auth_header("staff"))
    assert res.status_code == 403


def test_create_rejects_non_english(db_client):
    res = _create_book(db_client, {"language": "hi"})
    assert res.status_code == 400
    assert _code(res) == "INVALID_LANGUAGE"


def test_create_rejects_unknown_subject(db_client):
    res = _create_book(db_client, {"subject": "Gardening"})
    assert res.status_code == 400
    assert _code(res) == "UNKNOWN_SUBJECT"


def test_tenant_does_not_see_draft(db_client):
    created = _create_book(db_client)
    assert created.status_code == 201
    book_id = created.json()["id"]

    listed = db_client.get("/v1/catalog/books", headers=auth_header("staff"))
    assert listed.status_code == 200
    assert listed.json()["items"] == []

    missing = db_client.get(f"/v1/catalog/books/{book_id}", headers=auth_header("staff"))
    assert missing.status_code == 404

    company_list = db_client.get("/v1/catalog/books", headers=auth_header("company"))
    assert len(company_list.json()["items"]) == 1
    assert company_list.json()["items"][0]["status"] == "draft"


def test_duplicate_book_conflict(db_client):
    assert _create_book(db_client).status_code == 201
    res = _create_book(db_client)
    assert res.status_code == 409
    assert _code(res) == "DUPLICATE_BOOK"


def test_boards_include_cbse(db_client):
    res = db_client.get("/v1/catalog/boards", headers=auth_header("staff"))
    assert res.status_code == 200
    assert any(item["slug"] == "cbse" for item in res.json()["items"])


def test_publish_without_draft_conflicts(db_client):
    book_id = _create_book(db_client).json()["id"]
    res = db_client.post(
        f"/v1/catalog/books/{book_id}/publish", headers=auth_header("company")
    )
    assert res.status_code == 409
    assert _code(res) == "NO_DRAFT"


def test_publish_unpublish_and_tenant_visibility(db_client):
    book_id = _create_book(db_client).json()["id"]
    chapter_id = _seed_revision(book_id, 1, title="Tissues")

    mismatch = db_client.post(
        f"/v1/catalog/books/{book_id}/publish",
        json={"revision": 9},
        headers=auth_header("company"),
    )
    assert mismatch.status_code == 400
    assert _code(mismatch) == "REVISION_MISMATCH"

    published = db_client.post(
        f"/v1/catalog/books/{book_id}/publish", headers=auth_header("company")
    )
    assert published.status_code == 200
    body = published.json()
    assert body["status"] == "published"
    assert body["revision"] == 1
    assert body["draftRevision"] is None
    assert _live_revisions(book_id) == {1}

    tenant = db_client.get(f"/v1/catalog/books/{book_id}", headers=auth_header("staff"))
    assert tenant.status_code == 200
    assert tenant.json()["chapters"][0]["title"] == "Tissues"
    assert "ingestJobs" not in tenant.json()

    patched = db_client.patch(
        f"/v1/catalog/chapters/{chapter_id}",
        json={"title": "Should fail"},
        headers=auth_header("company"),
    )
    assert patched.status_code == 409
    assert _code(patched) == "NOT_DRAFT_CHAPTER"

    db_client.post(f"/v1/catalog/books/{book_id}/unpublish", headers=auth_header("company"))
    hidden = db_client.get(f"/v1/catalog/books/{book_id}", headers=auth_header("staff"))
    assert hidden.status_code == 404
    assert _live_revisions(book_id) == {1}


def test_draft_chapter_patch_and_rollback(db_client):
    book_id = _create_book(db_client).json()["id"]
    _seed_revision(book_id, 1, title="Matter")
    db_client.post(f"/v1/catalog/books/{book_id}/publish", headers=auth_header("company"))

    ch2 = _seed_revision(book_id, 2, title="Tissues draft")
    patched = db_client.patch(
        f"/v1/catalog/chapters/{ch2}",
        json={"title": "Tissues", "startPage": 70, "endPage": 88},
        headers=auth_header("company"),
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Tissues"
    assert patched.json()["startPage"] == 70

    published = db_client.post(
        f"/v1/catalog/books/{book_id}/publish", headers=auth_header("company")
    )
    assert published.json()["revision"] == 2
    assert _live_revisions(book_id) == {2}
    assert _chapter_revisions(book_id) == {1, 2}

    rolled = db_client.post(
        f"/v1/catalog/books/{book_id}/rollback", headers=auth_header("company")
    )
    assert rolled.status_code == 200
    assert rolled.json()["revision"] == 1
    assert rolled.json()["status"] == "published"
    assert _live_revisions(book_id) == {1}
    assert _chapter_revisions(book_id) == {1}

    tenant = db_client.get(f"/v1/catalog/books/{book_id}", headers=auth_header("staff"))
    assert tenant.json()["chapters"][0]["title"] == "Matter"


def test_rollback_without_previous_revision(db_client):
    book_id = _create_book(db_client).json()["id"]
    _seed_revision(book_id, 1, title="Tissues")
    db_client.post(f"/v1/catalog/books/{book_id}/publish", headers=auth_header("company"))
    res = db_client.post(
        f"/v1/catalog/books/{book_id}/rollback", headers=auth_header("company")
    )
    assert res.status_code == 409
    assert _code(res) == "NO_PREVIOUS_REVISION"


def test_reindex_requires_previous_ingest(db_client):
    book_id = _create_book(db_client).json()["id"]
    res = db_client.post(
        f"/v1/catalog/books/{book_id}/reindex", headers=auth_header("company")
    )
    assert res.status_code == 409
    assert _code(res) == "NO_PREVIOUS_INGEST"


def test_delete_book_and_recreate(db_client):
    created = _create_book(db_client)
    assert created.status_code == 201
    book_id = created.json()["id"]
    _seed_revision(book_id, 1, title="Tissues")

    forbidden = db_client.delete(
        f"/v1/catalog/books/{book_id}", headers=auth_header("staff")
    )
    assert forbidden.status_code == 403

    deleted = db_client.delete(
        f"/v1/catalog/books/{book_id}", headers=auth_header("company")
    )
    assert deleted.status_code == 204

    missing = db_client.get(
        f"/v1/catalog/books/{book_id}", headers=auth_header("company")
    )
    assert missing.status_code == 404
    assert _chapter_revisions(book_id) == set()

    again = _create_book(db_client)
    assert again.status_code == 201
    assert again.json()["id"] != book_id


def test_delete_missing_book(db_client):
    res = db_client.delete(
        f"/v1/catalog/books/{uuid.uuid4()}", headers=auth_header("company")
    )
    assert res.status_code == 204


def test_subject_canon_from_alias(db_client):
    res = _create_book(db_client, {"subject": "maths", "title": "Mathematics"})
    assert res.status_code == 201
    assert res.json()["subjectCanon"] == "Mathematics"
    assert res.json()["subject"] == "maths"
