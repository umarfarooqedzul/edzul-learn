from __future__ import annotations

import fitz

from app.ingest.figures import RawImage, choose_figures, extract_raw_images
from app.ingest.store import MemoryStore, set_store
from tests.conftest import auth_header


def test_choose_figures_drops_icons_and_repeated_art():
    icon = RawImage(xref=1, page=1, width=24, height=24, png=b"x")
    banner = RawImage(xref=2, page=1, width=400, height=80, png=b"x")
    repeated = [
        RawImage(xref=9, page=page, width=300, height=300, png=b"x") for page in (1, 2, 3)
    ]
    photo = RawImage(xref=3, page=2, width=480, height=320, png=b"p")
    smaller = RawImage(xref=4, page=2, width=200, height=180, png=b"s")
    chosen = choose_figures([icon, banner, *repeated, photo, smaller])
    assert [image.xref for image in chosen] == [3, 4]


def test_extract_keeps_a_large_embedded_image():
    doc = fitz.open()
    page = doc.new_page()
    big = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 220, 160), 0)
    page.insert_image(fitz.Rect(72, 72, 292, 232), pixmap=big)
    small = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 12, 12), 0)
    page.insert_image(fitz.Rect(72, 400, 84, 412), pixmap=small)
    found = extract_raw_images(doc, page_offset=0)
    doc.close()
    chosen = choose_figures(found)
    assert len(chosen) == 1
    assert chosen[0].page == 1
    assert chosen[0].width >= 120 and chosen[0].height >= 120
    assert chosen[0].png.startswith(b"\x89PNG")


def test_figure_bytes_require_a_published_live_row(db_client):
    from app.db.models import Book, Figure
    from app.db.session import SessionLocal

    uri = "gs://school-management-uploads/company/learn/figures/test/1/p0001-01.png"
    png = b"\x89PNG\r\n\x1a\nfake"
    set_store(MemoryStore({uri: png}))
    session = SessionLocal()
    book = Book(
        board_slug="cbse",
        grade=7,
        subject="Mathematics",
        subject_canon="Mathematics",
        title="Figure Fixture",
        edition="fig",
        language="en",
        status="published",
        revision=1,
    )
    session.add(book)
    session.flush()
    figure = Figure(
        book_id=book.id,
        revision=1,
        page=4,
        ordinal=1,
        gcs_uri=uri,
        width=220,
        height=160,
        live=True,
    )
    session.add(figure)
    session.commit()
    figure_id = figure.id
    session.close()

    ok = db_client.get(f"/v1/figures/{figure_id}", headers=auth_header("staff"))
    assert ok.status_code == 200
    assert ok.content == png
    denied = db_client.get(f"/v1/figures/{figure_id}", headers=auth_header("company"))
    assert denied.status_code == 403
