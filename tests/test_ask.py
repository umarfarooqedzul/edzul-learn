from __future__ import annotations

from app.db.models import Book, Chapter, Chunk
from app.db import session as db
from app.ingest.embed import set_embedder
from tests.conftest import auth_header


class KeywordEmbedder:
    keys = ("photosynthesis", "tissues", "quadratic")

    def embed(self, texts: list[str]) -> list[list[float]]:
        from app.ingest.embed import _fake_vector

        out: list[list[float]] = []
        for text in texts:
            vec = [0.0] * 768
            low = text.lower()
            hit = False
            for i, key in enumerate(self.keys):
                if key in low:
                    vec[i] = 1.0
                    hit = True
            if hit:
                norm = sum(x * x for x in vec) ** 0.5 or 1.0
                out.append([x / norm for x in vec])
            else:
                out.append(_fake_vector(text))
        return out


def _vec(keyword: str) -> list[float]:
    return KeywordEmbedder().embed([keyword])[0]


def _seed():
    session = db.SessionLocal()
    try:
        g9 = Book(
            board_slug="cbse",
            grade=9,
            subject="Science",
            subject_canon="Science",
            title="Science",
            edition="2024",
            language="en",
            status="published",
            revision=1,
        )
        g9b = Book(
            board_slug="cbse",
            grade=9,
            subject="Science",
            subject_canon="Science",
            title="Science Exemplar",
            edition="2024",
            language="en",
            status="published",
            revision=1,
        )
        g10 = Book(
            board_slug="cbse",
            grade=10,
            subject="Science",
            subject_canon="Science",
            title="Science",
            edition="2024",
            language="en",
            status="published",
            revision=1,
        )
        session.add_all([g9, g9b, g10])
        session.flush()
        ch_photo = Chapter(
            book_id=g9.id,
            revision=1,
            number=7,
            title="Photosynthesis",
            start_page=10,
            end_page=20,
            title_embedding=_vec("photosynthesis"),
        )
        ch_tissues = Chapter(
            book_id=g9.id,
            revision=1,
            number=6,
            title="Tissues",
            start_page=69,
            end_page=90,
            title_embedding=_vec("tissues"),
        )
        ch_ex = Chapter(
            book_id=g9b.id,
            revision=1,
            number=6,
            title="Tissues",
            start_page=1,
            end_page=10,
            title_embedding=_vec("tissues"),
        )
        ch10 = Chapter(
            book_id=g10.id,
            revision=1,
            number=6,
            title="Life Processes",
            start_page=1,
            end_page=20,
            title_embedding=_vec("photosynthesis"),
        )
        session.add_all([ch_photo, ch_tissues, ch_ex, ch10])
        session.flush()
        session.add_all(
            [
                Chunk(
                    chapter_id=ch_photo.id,
                    book_id=g9.id,
                    ordinal=1,
                    text="Photosynthesis in green plants uses sunlight chlorophyll water and carbon dioxide.",
                    embedding=_vec("photosynthesis"),
                    revision=1,
                    live=True,
                    page_start=12,
                    page_end=14,
                ),
                Chunk(
                    chapter_id=ch_tissues.id,
                    book_id=g9.id,
                    ordinal=1,
                    text="Tissues are groups of cells. Meristematic tissues help plants grow.",
                    embedding=_vec("tissues"),
                    revision=1,
                    live=True,
                    page_start=69,
                    page_end=72,
                ),
                Chunk(
                    chapter_id=ch_ex.id,
                    book_id=g9b.id,
                    ordinal=1,
                    text="Exemplar tissues practice questions.",
                    embedding=_vec("tissues"),
                    revision=1,
                    live=True,
                    page_start=2,
                    page_end=3,
                ),
                Chunk(
                    chapter_id=ch10.id,
                    book_id=g10.id,
                    ordinal=1,
                    text="Class 10 photosynthesis in life processes should never leak into grade 9.",
                    embedding=_vec("photosynthesis"),
                    revision=1,
                    live=True,
                    page_start=8,
                    page_end=9,
                ),
            ]
        )
        session.commit()
        return {
            "g9": g9.id,
            "g9ex": g9b.id,
            "photo": ch_photo.id,
            "tissues": ch_tissues.id,
            "exemplar": ch_ex.id,
            "g10": ch10.id,
        }
    finally:
        session.close()


def _ask(client, question, **kwargs):
    payload = {"question": question, **kwargs}
    return client.post("/v1/ask", json=payload, headers=auth_header("staff"))


def test_list_chapter_names_from_catalog(db_client):
    set_embedder(KeywordEmbedder())
    _seed()
    res = _ask(db_client, "list the chapter names in grade 9 Science")
    assert res.status_code == 200
    body = res.json()
    assert body["action"] == "answer"
    assert body["meta"]["path"] == "retrieve:index"
    assert "Photosynthesis" in body["summary"]
    assert "Tissues" in body["summary"]
    assert body["scope"]["grade"] == 9


def test_missing_grade_and_subject(db_client):
    set_embedder(KeywordEmbedder())
    res = _ask(db_client, "explain photosynthesis")
    assert res.status_code == 200
    body = res.json()
    assert body["action"] == "ask_user"
    assert "grade" in body["summary"].lower()
    assert "subject" in body["summary"].lower()


def test_missing_subject_with_enrollment_grade(db_client):
    set_embedder(KeywordEmbedder())
    res = _ask(db_client, "explain photosynthesis", scope={"grade": 9})
    assert res.json()["action"] == "ask_user"
    assert "**subject**" in res.json()["summary"]
    assert "**grade**" not in res.json()["summary"]


def test_class10_chunk_never_returned_for_class9(db_client):
    set_embedder(KeywordEmbedder())
    ids = _seed()
    res = _ask(db_client, "Explain photosynthesis, Class 9 Science")
    body = res.json()
    assert body["action"] == "answer"
    assert "### Sources" not in body["summary"]
    assert body["citations"]
    assert all(c["grade"] == 9 for c in body["citations"])
    assert "Class 10" not in body["summary"]
    assert str(ids["g10"]) not in body["summary"]
    texts = body["summary"]
    assert "Class 10 photosynthesis" not in texts
    assert body["scope"]["grade"] == 9
    assert body["scope"]["chapterNumber"] == 7


def test_class10_overrides_scope_grade(db_client):
    set_embedder(KeywordEmbedder())
    _seed()
    res = _ask(
        db_client,
        "Explain photosynthesis Class 10",
        scope={"grade": 9, "subject": "Science"},
    )
    body = res.json()
    assert body["action"] == "answer"
    assert body["scope"]["grade"] == 10
    assert all(c["grade"] == 10 for c in body["citations"])


def test_named_chapter_picker_for_two_books(db_client):
    set_embedder(KeywordEmbedder())
    _seed()
    res = _ask(db_client, "Explain Chapter 6, Class 9 Science")
    body = res.json()
    assert body["action"] == "ask_user"
    assert len(body["data"]) == 2
    assert all("name" in row and "label" in row and "option" in row for row in body["data"])
    assert any("Exemplar" in row["name"] for row in body["data"])
    assert body["data"][0]["name"] == body["data"][0]["label"]


def test_pending_two_binds_chapter(db_client):
    set_embedder(KeywordEmbedder())
    ids = _seed()
    pending = {
        "originalQuestion": "Explain Chapter 6, Class 9 Science",
        "candidates": [
            {
                "index": 1,
                "chapterId": str(ids["tissues"]),
                "bookId": str(ids["g9"]),
                "title": "Science · Ch. 6 · Tissues",
            },
            {
                "index": 2,
                "chapterId": str(ids["exemplar"]),
                "bookId": str(ids["g9ex"]),
                "title": "Science Exemplar · Ch. 6 · Tissues",
            },
        ],
        "scope": {"board": "cbse", "grade": 9, "subject": "Science"},
    }
    res = _ask(db_client, "2", pending=pending)
    body = res.json()
    assert body["action"] == "answer"
    assert body["scope"]["chapterId"] == str(ids["exemplar"])
    assert "Exemplar" in body["summary"] or body["citations"][0]["bookTitle"] == "Science Exemplar"


def test_follow_up_reuses_chapter(db_client):
    set_embedder(KeywordEmbedder())
    ids = _seed()
    res = _ask(
        db_client,
        "What about the activities?",
        scope={
            "board": "cbse",
            "grade": 9,
            "subject": "Science",
            "chapterId": str(ids["tissues"]),
            "bookId": str(ids["g9"]),
        },
        conversationHistory=[{"role": "user", "content": "Explain tissues Class 9 Science"}],
    )
    body = res.json()
    assert body["action"] == "answer"
    assert body["scope"]["chapterId"] == str(ids["tissues"])
    assert all(c["chapterTitle"] == "Tissues" for c in body["citations"])
