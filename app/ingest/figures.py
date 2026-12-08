"""Pull textbook figures out of a PDF and store them beside the book."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Chapter, Figure
from app.ingest.store import get_store

MIN_PX = 120
REPEAT_AT = 3
PER_PAGE = 4


@dataclass(frozen=True)
class RawImage:
    xref: int
    page: int
    width: int
    height: int
    png: bytes


def extract_raw_images(doc, *, page_offset: int) -> list[RawImage]:
    """Raster images on each page. page_offset matches extract_pages numbering."""
    found: list[RawImage] = []
    for index, page in enumerate(doc):
        seen: set[int] = set()
        try:
            infos = page.get_image_info(xrefs=True)
        except Exception:
            continue
        for info in infos:
            xref = int(info.get("xref") or 0)
            if xref <= 0 or xref in seen:
                continue
            seen.add(xref)
            png = _png(doc, xref)
            if png is None:
                continue
            data, width, height = png
            found.append(
                RawImage(
                    xref=xref,
                    page=index + page_offset + 1,
                    width=width,
                    height=height,
                    png=data,
                )
            )
    return found


def choose_figures(
    images: list[RawImage],
    *,
    min_px: int = MIN_PX,
    repeat_at: int = REPEAT_AT,
    per_page: int = PER_PAGE,
) -> list[RawImage]:
    """Drop icons and art that repeats across the chapter. Keep the largest few per page."""
    counts: dict[int, int] = defaultdict(int)
    for image in images:
        counts[image.xref] += 1
    grouped: dict[int, list[RawImage]] = defaultdict(list)
    for image in images:
        if counts[image.xref] >= repeat_at:
            continue
        if image.width < min_px or image.height < min_px:
            continue
        grouped[image.page].append(image)
    chosen: list[RawImage] = []
    for page in sorted(grouped):
        best = sorted(grouped[page], key=lambda image: image.width * image.height, reverse=True)
        chosen.extend(best[:per_page])
    return chosen


def figure_object_uri(book_id: uuid.UUID, revision: int, page: int, ordinal: int) -> str:
    prefix = settings.allowed_gcs_prefix.strip("/")
    return (
        f"gs://{settings.gcs_bucket_name}/{prefix}/figures/"
        f"{book_id}/{revision}/p{page:04d}-{ordinal:02d}.png"
    )


def save_figures(
    session: Session,
    *,
    book_id: uuid.UUID,
    revision: int,
    chapters: list[Chapter],
    images: list[RawImage],
) -> int:
    if not images:
        return 0
    store = get_store()
    grouped: dict[int, list[RawImage]] = defaultdict(list)
    for image in images:
        grouped[image.page].append(image)
    rows: list[Figure] = []
    for page in sorted(grouped):
        chapter = _chapter_for_page(chapters, page)
        for ordinal, image in enumerate(grouped[page], start=1):
            uri = figure_object_uri(book_id, revision, page, ordinal)
            store.upload(uri, image.png, "image/png")
            rows.append(
                Figure(
                    book_id=book_id,
                    chapter_id=chapter.id if chapter is not None else None,
                    revision=revision,
                    page=page,
                    ordinal=ordinal,
                    gcs_uri=uri,
                    width=image.width,
                    height=image.height,
                    live=False,
                )
            )
    session.add_all(rows)
    return len(rows)


def remove_stored_figures(
    session: Session,
    book_id: uuid.UUID,
    *,
    revision: int | None = None,
    revision_below: int | None = None,
) -> None:
    stmt = select(Figure).where(Figure.book_id == book_id)
    if revision is not None:
        stmt = stmt.where(Figure.revision == revision)
    if revision_below is not None:
        stmt = stmt.where(Figure.revision < revision_below)
    rows = list(session.scalars(stmt))
    if not rows:
        return
    session.execute(delete(Figure).where(Figure.id.in_([row.id for row in rows])))
    store = get_store()
    for row in rows:
        try:
            store.delete(row.gcs_uri)
        except Exception:
            continue


def _chapter_for_page(chapters: list[Chapter], page: int) -> Chapter | None:
    numbered = [
        chapter
        for chapter in chapters
        if chapter.number
        and chapter.start_page is not None
        and chapter.end_page is not None
        and chapter.start_page <= page <= chapter.end_page
    ]
    if numbered:
        return numbered[0]
    for chapter in chapters:
        if (
            chapter.start_page is not None
            and chapter.end_page is not None
            and chapter.start_page <= page <= chapter.end_page
        ):
            return chapter
    return None


def _png(doc, xref: int) -> tuple[bytes, int, int] | None:
    try:
        import fitz
    except ImportError:
        return None
    try:
        pix = fitz.Pixmap(doc, xref)
        if pix.width < 1 or pix.height < 1:
            return None
        if pix.colorspace is None or pix.n - pix.alpha > 3:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        while max(pix.width, pix.height) > 1600 and hasattr(pix, "shrink"):
            pix.shrink(1)
        return pix.tobytes("png"), int(pix.width), int(pix.height)
    except Exception:
        return None
