from __future__ import annotations

from dataclasses import dataclass

from app.ingest.extract import PageText
from app.ingest.split import ChapterSpec

_TARGET = 750
_MIN = 600
_MAX = 900
_OVERLAP = 80


@dataclass(frozen=True)
class ChunkSpec:
    ordinal: int
    text: str
    token_count: int
    page_start: int
    page_end: int


def _encoding():
    import tiktoken

    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_encoding().encode(text))


def pages_for_spec(pages: list[PageText], spec: ChapterSpec) -> list[PageText]:
    return [p for p in pages if spec.start_page <= p.number <= spec.end_page]


def chunk_chapter(pages: list[PageText], spec: ChapterSpec) -> list[ChunkSpec]:
    enc = _encoding()
    stream: list[tuple[int, int]] = []  # (token_id, page)
    for page in pages_for_spec(pages, spec):
        tokens = enc.encode(page.text)
        if not tokens:
            continue
        stream.extend((tok, page.number) for tok in tokens)
        # paragraph break between pages
        stream.extend((tok, page.number) for tok in enc.encode("\n\n"))
    if not stream:
        text = "\n\n".join(p.text for p in pages_for_spec(pages, spec)).strip()
        if not text:
            return []
        tokens = enc.encode(text)
        stream = [(tok, spec.start_page) for tok in tokens]

    chunks: list[ChunkSpec] = []
    start = 0
    ordinal = 1
    n = len(stream)
    while start < n:
        end = min(start + _TARGET, n)
        if end < n and end - start < _MIN:
            end = min(start + _MAX, n)
        window = stream[start:end]
        # grow toward max if we are a bit short and more remains
        if end < n and len(window) < _MIN:
            extra = stream[end : min(start + _MAX, n)]
            window = stream[start : start + len(window) + len(extra)]
            end = start + len(window)
        text = enc.decode([tok for tok, _ in window]).strip()
        if text:
            page_nums = [page for _, page in window]
            chunks.append(
                ChunkSpec(
                    ordinal=ordinal,
                    text=text,
                    token_count=len(window),
                    page_start=min(page_nums),
                    page_end=max(page_nums),
                )
            )
            ordinal += 1
        if end >= n:
            break
        start = max(end - _OVERLAP, start + 1)
    return chunks
