from __future__ import annotations

import re
from dataclasses import dataclass

from app.ingest.errors import IngestError
from app.ingest.extract import PageText

_SKIP_TITLE = re.compile(
    r"^(contents|table of contents|foreword|preface|cover|copyright|acknowledgements?)$",
    re.I,
)
_CHAPTER_PREFIX = re.compile(
    r"^(?:chapter|unit|ch\.?)\s*[-\s.:]*(\d{1,2})(?:[:.\s\-]+(.*))?$",
    re.I,
)
_CHAPTER_HEAD = re.compile(
    r"^(?:chapter|unit|ch\.?)\s*[-\s.:]*(\d{1,2})\s*$",
    re.I,
)
_NUMBERED = re.compile(r"^(\d{1,2})[\.:)\s]+(.+)$")
_PAGE_ONLY = re.compile(r"^(\d{1,3})$")
_CONTENTS_LINE = re.compile(
    r"^\s*(?:chapter|unit|ch\.?)?\s*(\d{1,2})[\s.:\-]+([A-Za-z][^.\n]{2,70}?)"
    r"\s+\.{2,}\s*(\d{1,3})\s*$",
    re.I,
)
_FILE_SUFFIX = re.compile(r"\.(docx|doc|pdf)$", re.I)


@dataclass(frozen=True)
class ChapterSpec:
    number: int
    title: str
    start_page: int
    end_page: int


def specs_from_single_chapter(
    pages: list[PageText], *, number: int, title: str
) -> list[ChapterSpec]:
    if number < 1 or number > 99:
        raise IngestError("chapter.number must be between 1 and 99.", code="BAD_CHAPTER")
    title = title.strip()
    if not title:
        raise IngestError("chapter.title is required.", code="BAD_CHAPTER")
    return [
        ChapterSpec(
            number=number,
            title=title,
            start_page=pages[0].number,
            end_page=pages[-1].number,
        )
    ]


def specs_from_map(raw: list[dict], page_count: int) -> list[ChapterSpec]:
    if not raw:
        raise IngestError("chapterMap is empty.", code="BAD_CHAPTER_MAP")
    seen: set[int] = set()
    specs: list[ChapterSpec] = []
    for item in raw:
        try:
            number = int(item["number"])
            title = str(item["title"]).strip()
            start = int(item.get("startPage") or item.get("start_page"))
            end = int(item.get("endPage") or item.get("end_page"))
        except (KeyError, TypeError, ValueError) as exc:
            raise IngestError(
                "chapterMap entries need number, title, startPage, endPage.",
                code="BAD_CHAPTER_MAP",
            ) from exc
        if number < 1 or start < 1 or end < start or end > page_count:
            raise IngestError(
                f"Invalid chapter map row {number} pages {start}-{end}.",
                code="BAD_CHAPTER_MAP",
            )
        if not title:
            raise IngestError("chapterMap title is required.", code="BAD_CHAPTER_MAP")
        if number in seen:
            raise IngestError(f"Duplicate chapter number {number}.", code="BAD_CHAPTER_MAP")
        seen.add(number)
        specs.append(ChapterSpec(number=number, title=title, start_page=start, end_page=end))
    specs.sort(key=lambda s: (s.start_page, s.number))
    return specs


def toc_entries(doc, *, page_offset: int = 0, page_count: int) -> list[tuple[int, str, int]]:
    try:
        toc = doc.get_toc(simple=True) or []
    except Exception:
        toc = []
    file_pages = int(getattr(doc, "page_count", 0) or 0) or page_count
    entries: list[tuple[int, str, int]] = []
    for row in toc:
        if len(row) < 3:
            continue
        level, title, page = int(row[0]), str(row[1]).strip(), int(row[2])
        if level > 2 or not title or _SKIP_TITLE.match(title):
            continue
        parsed = _parse_title(title)
        if parsed is None:
            continue
        number, clean = parsed
        if page < 1:
            page = 1
        if page > file_pages:
            continue
        page = page + page_offset
        if page > page_count:
            continue
        entries.append((number, clean, page))
    return entries


def specs_from_toc(doc, page_count: int) -> list[ChapterSpec] | None:
    return _finalize(toc_entries(doc, page_count=page_count), page_count)


def specs_from_contents_page(pages: list[PageText]) -> list[ChapterSpec] | None:
    entries: list[tuple[int, str, int]] = []
    for page in pages[:20]:
        lines = [ln.strip() for ln in page.text.splitlines() if ln.strip()]
        for line in lines:
            match = _CONTENTS_LINE.match(line)
            if not match:
                continue
            number = int(match.group(1))
            title = _clean_title(match.group(2))
            start = int(match.group(3))
            if title and start >= 1:
                entries.append((number, title, start))
        index = 0
        while index + 2 < len(lines):
            head = _CHAPTER_HEAD.match(lines[index])
            if (
                head
                and not _PAGE_ONLY.match(lines[index + 1])
                and _PAGE_ONLY.match(lines[index + 2])
            ):
                title = _clean_title(lines[index + 1])
                start = int(lines[index + 2])
                if title and start >= 1:
                    entries.append((int(head.group(1)), title, start))
                index += 3
                continue
            index += 1
    return _finalize(entries, pages[-1].number if pages else 0)


def specs_from_part_files(
    docs: list[tuple[object, int]], page_count: int
) -> list[ChapterSpec] | None:
    """One chapter per source PDF when bookmarks look like Ch-1 / Chapter 2."""
    if len(docs) < 2:
        return None
    specs: list[ChapterSpec] = []
    seen: set[int] = set()
    for doc, offset in docs:
        if doc is None:
            continue
        file_pages = int(getattr(doc, "page_count", 0) or 0)
        if file_pages < 1:
            continue
        parsed = _chapter_from_doc(doc)
        if parsed is None:
            continue
        number, title = parsed
        if number in seen:
            continue
        seen.add(number)
        start = offset + 1
        end = min(offset + file_pages, page_count)
        if end < start:
            continue
        specs.append(
            ChapterSpec(number=number, title=title, start_page=start, end_page=end)
        )
    specs.sort(key=lambda s: (s.start_page, s.number))
    if len(specs) < 2:
        return None
    return specs


def unassigned_spec(pages: list[PageText]) -> list[ChapterSpec]:
    return [
        ChapterSpec(
            number=0,
            title="Unassigned",
            start_page=pages[0].number,
            end_page=pages[-1].number,
        )
    ]


def split_pages(
    pages: list[PageText],
    *,
    doc=None,
    docs: list[tuple[object, int]] | None = None,
    chapter: dict | None,
    chapter_map: list[dict] | None,
) -> tuple[list[ChapterSpec], bool]:
    """Return (specs, needs_review)."""
    page_count = pages[-1].number
    if chapter is not None:
        return specs_from_single_chapter(
            pages, number=int(chapter["number"]), title=str(chapter["title"])
        ), False
    if chapter_map:
        return specs_from_map(chapter_map, page_count), False
    toc_docs = docs if docs is not None else ([(doc, 0)] if doc is not None else [])
    parts = specs_from_part_files(toc_docs, page_count)
    if parts:
        return parts, False
    entries: list[tuple[int, str, int]] = []
    for part, offset in toc_docs:
        if part is None:
            continue
        entries.extend(toc_entries(part, page_offset=offset, page_count=page_count))
    toc = _finalize(entries, page_count)
    if toc:
        return toc, False
    contents = specs_from_contents_page(pages)
    if contents:
        return contents, False
    return unassigned_spec(pages), True


def _clean_title(title: str) -> str:
    text = _FILE_SUFFIX.sub("", str(title or "")).strip(" .-")
    return re.sub(r"\s+", " ", text)


def _parse_title(title: str) -> tuple[int, str] | None:
    match = _CHAPTER_PREFIX.match(title.strip())
    if match:
        rest = _clean_title(match.group(2) or "") or f"Chapter {match.group(1)}"
        return int(match.group(1)), rest
    match = _NUMBERED.match(title.strip())
    if match:
        rest = _clean_title(match.group(2))
        if rest:
            return int(match.group(1)), rest
    return None


def _chapter_from_doc(doc) -> tuple[int, str] | None:
    try:
        toc = doc.get_toc(simple=True) or []
    except Exception:
        toc = []
    for row in toc:
        if len(row) < 2:
            continue
        raw = str(row[1]).strip()
        if not raw or _SKIP_TITLE.match(raw):
            continue
        parsed = _parse_title(raw)
        if parsed is not None:
            return parsed
    return None


def _finalize(entries: list[tuple[int, str, int]], page_count: int) -> list[ChapterSpec] | None:
    if len(entries) < 2 or page_count < 1:
        return None
    entries.sort(key=lambda e: (e[2], e[0]))
    # Drop duplicate start pages (keep first number).
    unique: list[tuple[int, str, int]] = []
    seen_pages: set[int] = set()
    seen_numbers: set[int] = set()
    for number, title, page in entries:
        if page in seen_pages or number in seen_numbers:
            continue
        seen_pages.add(page)
        seen_numbers.add(number)
        unique.append((number, title, page))
    if len(unique) < 2:
        return None
    specs: list[ChapterSpec] = []
    for index, (number, title, start) in enumerate(unique):
        if index + 1 < len(unique):
            end = unique[index + 1][2] - 1
        else:
            end = page_count
        if end < start:
            end = start
        specs.append(ChapterSpec(number=number, title=title, start_page=start, end_page=end))
    covered = sum(s.end_page - s.start_page + 1 for s in specs)
    if covered < max(2, int(page_count * 0.4)):
        return None
    return specs
