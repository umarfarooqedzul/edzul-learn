from __future__ import annotations

from sqlalchemy import select

from app.db.models import Chapter, Chunk
from app.db import session as db
from app.ingest.extract import assert_extractable, extract_pages
from app.ingest.split import _parse_title, split_pages
from app.ingest.store import MemoryStore, set_store
from app.ingest.uri import validate_gcs_uri
from tests.conftest import auth_header
from tests.pdf_fixtures import make_pdf, make_scanned_pdf

URI = "gs://school-management-uploads/company/learn/cbse/9/science/ncert-science-2024/full.pdf"


def _code(res):
    detail = res.json().get("detail")
    if isinstance(detail, dict):
        return detail.get("code")
    return None


def _create_book(client):
    return client.post(
        "/v1/catalog/books",
        json={
            "board": "cbse",
            "grade": 9,
            "subject": "Science",
            "title": "Science",
            "edition": "2024",
            "language": "en",
        },
        headers=auth_header("company"),
    ).json()["id"]


def test_gcs_prefix_rejected():
    try:
        validate_gcs_uri("gs://other/company/learn/x.pdf")
        assert False
    except Exception as exc:
        assert exc.code == "GCS_PREFIX"


def test_toc_split():
    pdf = make_pdf(pages=6, with_toc=True)
    pages, doc = extract_pages(pdf)
    specs, needs_review = split_pages(pages, doc=doc, chapter=None, chapter_map=None)
    doc.close()
    assert needs_review is False
    assert [s.number for s in specs] == [1, 2]
    assert specs[0].title.startswith("Matter")


def test_parse_ch_hyphen_bookmark():
    parsed = _parse_title("Ch-1 Large numbers around us.docx")
    assert parsed is not None
    assert parsed[0] == 1
    assert parsed[1].lower().startswith("large numbers")


def test_split_part_files_use_ch_hyphen_bookmarks():
    import fitz

    def part(number: int, title: str, pages: int = 4) -> bytes:
        doc = fitz.open()
        for index in range(pages):
            page = doc.new_page()
            page.insert_text((72, 72), f"{title} page {index + 1} " + ("number " * 40))
        doc.set_toc([[1, f"Ch-{number} {title}.docx", 1]])
        data = doc.tobytes()
        doc.close()
        return data

    first = part(1, "Large numbers around us")
    second = part(2, "Arithmetic Expressions")
    pages_a, doc_a = extract_pages(first, start_number=1)
    pages_b, doc_b = extract_pages(second, start_number=len(pages_a) + 1)
    specs, needs_review = split_pages(
        pages_a + pages_b,
        docs=[(doc_a, 0), (doc_b, len(pages_a))],
        chapter=None,
        chapter_map=None,
    )
    doc_a.close()
    doc_b.close()
    assert needs_review is False
    assert [s.number for s in specs] == [1, 2]
    assert specs[0].title.lower().startswith("large")
    assert specs[0].start_page == 1
    assert specs[0].end_page == 4
    assert specs[1].start_page == 5


def test_weak_toc_needs_review():
    pdf = make_pdf(pages=3, with_toc=False)
    pages, doc = extract_pages(pdf)
    specs, needs_review = split_pages(pages, doc=doc, chapter=None, chapter_map=None)
    doc.close()
    assert needs_review is True
    assert specs[0].number == 0


def test_scanned_pdf_fails():
    pages, doc = extract_pages(make_scanned_pdf())
    doc.close()
    try:
        assert_extractable(pages)
        assert False
    except Exception as exc:
        assert exc.code == "NO_TEXT"


def test_staff_cannot_ingest(db_client):
    res = db_client.post(
        "/v1/ingest",
        json={"bookId": "00000000-0000-0000-0000-000000000001", "gcsUri": URI},
        headers=auth_header("staff"),
    )
    assert res.status_code == 403


def test_xor_chapter_and_map(db_client):
    book_id = _create_book(db_client)
    set_store(MemoryStore({URI: make_pdf()}))
    res = db_client.post(
        "/v1/ingest",
        json={
            "bookId": book_id,
            "gcsUri": URI,
            "chapter": {"number": 1, "title": "Tissues"},
            "chapterMap": [
                {"number": 1, "title": "Tissues", "startPage": 1, "endPage": 2}
            ],
        },
        headers=auth_header("company"),
    )
    assert res.status_code == 400
    assert _code(res) == "XOR_CHAPTER"


def test_ingest_full_book_map_and_publish_isolation(db_client):
    book_id = _create_book(db_client)
    set_store(MemoryStore({URI: make_pdf(pages=6)}))
    res = db_client.post(
        "/v1/ingest",
        json={
            "bookId": book_id,
            "gcsUri": URI,
            "chapterMap": [
                {"number": 1, "title": "Matter", "startPage": 1, "endPage": 3},
                {"number": 2, "title": "Tissues", "startPage": 4, "endPage": 6},
            ],
        },
        headers=auth_header("company"),
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "succeeded"
    assert body["chapters"] == 2
    assert body["chunks"] >= 2

    session = db.SessionLocal()
    try:
        chapters = session.scalars(select(Chapter).where(Chapter.book_id == book_id)).all()
        chunks = session.scalars(select(Chunk).where(Chunk.book_id == book_id)).all()
        assert {ch.number for ch in chapters} == {1, 2}
        assert all(ch.revision == 1 for ch in chapters)
        assert all(c.live is False for c in chunks)
        assert all(c.revision == 1 for c in chunks)
        assert all(len(c.embedding) == 768 for c in chunks)
        live_titles = {ch.title for ch in chapters}
    finally:
        session.close()

    again = db_client.post(
        "/v1/ingest",
        json={"bookId": book_id, "gcsUri": URI},
        headers=auth_header("company"),
    )
    assert again.status_code == 409
    assert _code(again) == "DRAFT_EXISTS"

    pub = db_client.post(
        f"/v1/catalog/books/{book_id}/publish", headers=auth_header("company")
    )
    assert pub.json()["status"] == "published"

    second_uri = URI.replace("full.pdf", "full-v2.pdf")
    set_store(MemoryStore({second_uri: make_pdf(pages=6)}))
    res2 = db_client.post(
        "/v1/ingest",
        json={
            "bookId": book_id,
            "gcsUri": second_uri,
            "chapterMap": [
                {"number": 1, "title": "Matter v2", "startPage": 1, "endPage": 3},
                {"number": 2, "title": "Tissues v2", "startPage": 4, "endPage": 6},
            ],
        },
        headers=auth_header("company"),
    )
    assert res2.json()["status"] == "succeeded"
    assert res2.json()["revisionWritten"] == 2

    session = db.SessionLocal()
    try:
        live = session.scalars(select(Chunk).where(Chunk.book_id == book_id, Chunk.live.is_(True))).all()
        assert all(c.revision == 1 for c in live)
        published = session.scalars(
            select(Chapter).where(Chapter.book_id == book_id, Chapter.revision == 1)
        ).all()
        assert {ch.title for ch in published} == live_titles
        draft = session.scalars(
            select(Chapter).where(Chapter.book_id == book_id, Chapter.revision == 2)
        ).all()
        assert {ch.title for ch in draft} == {"Matter v2", "Tissues v2"}
    finally:
        session.close()


def test_ingest_multiple_files_and_reorder(db_client):
    book_id = _create_book(db_client)
    uri_a = URI.replace("full.pdf", "part-a.pdf")
    uri_b = URI.replace("full.pdf", "part-b.pdf")
    set_store(
        MemoryStore(
            {
                uri_a: make_pdf(pages=3, text="Part A photosynthesis " * 30),
                uri_b: make_pdf(pages=3, text="Part B respiration " * 30),
            }
        )
    )
    res = db_client.post(
        "/v1/ingest",
        json={
            "bookId": book_id,
            "files": [
                {"gcsUri": uri_a, "filename": "part-a.pdf"},
                {"gcsUri": uri_b, "filename": "part-b.pdf"},
            ],
            "chapterMap": [
                {"number": 1, "title": "Part A", "startPage": 1, "endPage": 3},
                {"number": 2, "title": "Part B", "startPage": 4, "endPage": 6},
            ],
        },
        headers=auth_header("company"),
    )
    assert res.status_code == 200
    assert res.json()["pages"] == 6
    assert res.json()["chapters"] == 2

    book = db_client.get(
        f"/v1/catalog/books/{book_id}", headers=auth_header("company")
    ).json()
    assert [row["filename"] for row in book["sourceFiles"]] == ["part-a.pdf", "part-b.pdf"]

    patched = db_client.patch(
        f"/v1/catalog/books/{book_id}",
        json={
            "sourceFiles": [
                {"gcsUri": uri_b, "filename": "part-b.pdf"},
                {"gcsUri": uri_a, "filename": "part-a.pdf"},
            ]
        },
        headers=auth_header("company"),
    )
    assert patched.status_code == 200
    assert [row["filename"] for row in patched.json()["sourceFiles"]] == [
        "part-b.pdf",
        "part-a.pdf",
    ]

    again = db_client.post(
        "/v1/ingest",
        json={
            "bookId": book_id,
            "replaceDraft": True,
            "files": patched.json()["sourceFiles"],
            "chapterMap": [
                {"number": 1, "title": "Part B first", "startPage": 1, "endPage": 3},
                {"number": 2, "title": "Part A second", "startPage": 4, "endPage": 6},
            ],
        },
        headers=auth_header("company"),
    )
    assert again.status_code == 200
    session = db.SessionLocal()
    try:
        chapters = session.scalars(select(Chapter).where(Chapter.book_id == book_id)).all()
        assert {ch.title for ch in chapters} == {"Part B first", "Part A second"}
        assert max(ch.end_page or 0 for ch in chapters) == 6
    finally:
        session.close()


def test_replace_draft_and_scanned_failure(db_client):
    book_id = _create_book(db_client)
    set_store(MemoryStore({URI: make_pdf(pages=3, with_toc=False)}))
    first = db_client.post(
        "/v1/ingest",
        json={"bookId": book_id, "gcsUri": URI},
        headers=auth_header("company"),
    )
    assert first.json()["status"] == "needs_review"
    job_id = first.json()["jobId"]

    set_store(MemoryStore({URI: make_scanned_pdf()}))
    failed = db_client.post(
        "/v1/ingest",
        json={"bookId": book_id, "gcsUri": URI, "replaceDraft": True},
        headers=auth_header("company"),
    )
    assert failed.json()["status"] == "failed"
    assert "extractable text" in (failed.json()["error"] or "")
    assert failed.json()["jobId"] != job_id

    got = db_client.get(f"/v1/ingest/{job_id}", headers=auth_header("company"))
    assert got.json()["status"] == "needs_review"


def test_language_rejected(db_client):
    book_id = _create_book(db_client)
    res = db_client.post(
        "/v1/ingest",
        json={"bookId": book_id, "gcsUri": URI, "language": "hi"},
        headers=auth_header("company"),
    )
    assert res.status_code == 400
    assert _code(res) == "INVALID_LANGUAGE"
