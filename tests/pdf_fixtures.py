from __future__ import annotations

import fitz


def make_pdf(*, pages: int = 4, with_toc: bool = False, text: str | None = None) -> bytes:
    body = text or ("Photosynthesis in green plants uses sunlight chlorophyll water and carbon dioxide. " * 20)
    doc = fitz.open()
    for index in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {index + 1}\n{body}")
    if with_toc and pages >= 4:
        mid = pages // 2 + 1
        doc.set_toc(
            [
                [1, "Chapter 1 Matter in Our Surroundings", 1],
                [1, "Chapter 2 Is Matter Around Us Pure", mid],
            ]
        )
    data = doc.tobytes()
    doc.close()
    return data


def make_scanned_pdf() -> bytes:
    doc = fitz.open()
    for _ in range(4):
        doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data
