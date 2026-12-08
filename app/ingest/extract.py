from __future__ import annotations

from dataclasses import dataclass

from app.ingest.errors import IngestError


@dataclass(frozen=True)
class PageText:
    number: int
    text: str


def extract_pages(pdf_bytes: bytes, *, start_number: int = 1) -> tuple[list[PageText], object]:
    """Return per-page text and the open PyMuPDF document (caller closes it)."""
    if not pdf_bytes.startswith(b"%PDF"):
        raise IngestError("Object is not a PDF (missing %PDF header).", code="NOT_PDF")
    try:
        import fitz
    except ImportError as exc:
        raise IngestError("PyMuPDF is not installed.", code="EXTRACT") from exc

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise IngestError(f"Could not open PDF: {exc}", code="EXTRACT") from exc

    pages: list[PageText] = []
    for index, page in enumerate(doc):
        text = page.get_text("text") or ""
        pages.append(PageText(number=index + start_number, text=text))
    if not pages:
        doc.close()
        raise IngestError("PDF has no pages.", code="EMPTY_PDF")
    return pages, doc


def assert_extractable(pages: list[PageText]) -> int:
    total = sum(len(p.text.strip()) for p in pages)
    nonempty = sum(1 for p in pages if len(p.text.strip()) >= 40)
    if total < 200 or (len(pages) >= 3 and nonempty == 0):
        raise IngestError(
            "No extractable text (scanned image PDF). OCR is out of v1.",
            code="NO_TEXT",
        )
    return total
