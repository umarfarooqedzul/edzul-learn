from __future__ import annotations

from app.config import settings
from app.retrieve.search import Hit


def system_for(intent: str) -> str:
    base = (
        "You are ZAI Learn. Teach using ONLY the provided textbook excerpts. "
        "If the excerpts are not enough, say so and ask a narrower question. "
        "Do not invent page numbers, marks, or facts that are not in the excerpts. "
        "Write clear Markdown for a student at that grade."
    )
    if intent == "question":
        return (
            f"{base} Write 5 practice questions (mix of MCQ and short answer) with answers, "
            "grounded in the excerpts."
        )
    if intent == "paper":
        return (
            f"{base} Draft a short weekly-test outline (about 20 marks) from the excerpts: "
            "section A MCQs, section B short answers. Include a brief answer key."
        )
    if intent == "path":
        return (
            f"{base} List a prerequisite learning path (numbered topics) a student should "
            "cover before this topic, using only the excerpts."
        )
    if intent == "images":
        return (
            f"{base} The student asked for textbook images. Explain what each relevant figure shows "
            "and place its marker directly under that explanation. If none apply, say so."
        )
    return (
        f"{base} Explain the topic clearly for the given grade. Use short headings, one worked example "
        "if the excerpts support it, and a 3-bullet recap."
    )


def citations_from(hits: list[Hit]) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple] = set()
    for hit in hits:
        key = (str(hit.chapter_id), hit.page_start, hit.page_end)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "grade": hit.grade,
                "subject": hit.subject,
                "chapterNumber": hit.chapter_number,
                "chapterTitle": hit.chapter_title,
                "bookTitle": hit.book_title,
                "pageStart": hit.page_start,
                "pageEnd": hit.page_end,
                "score": round(hit.score, 4),
            }
        )
    return out


def _pages(hit: Hit) -> str:
    if not hit.page_start:
        return ""
    if hit.page_end and hit.page_end != hit.page_start:
        return f"pp. {hit.page_start}-{hit.page_end}"
    return f"p. {hit.page_start}"


def _chunk_block(hits: list[Hit]) -> str:
    parts = []
    for i, hit in enumerate(hits, start=1):
        where = " · ".join(
            part
            for part in (
                f"Grade {hit.grade}",
                hit.subject,
                f"Chapter {hit.chapter_number} {hit.chapter_title}",
                _pages(hit),
            )
            if part
        )
        body = (hit.text or "")[:900]
        parts.append(f"SOURCE {i} ({where}):\n{body}")
    return "\n\n".join(parts)


def _figure_block(figures: list[dict]) -> str:
    if not figures:
        return ""
    lines = ["", "Figures available to place:"]
    for figure in figures:
        page = figure.get("page")
        lines.append(f"- id={figure.get('id')} page={page}")
    return "\n".join(lines)


_FIGURE_RULE = (
    " Available textbook figures are listed with ids. After the paragraph a figure illustrates, "
    "put [[figure:ID]] on its own line. Use each id at most once. Never invent an id. "
    "Leave out a figure that does not belong with the explanation."
)


def _extractive(hits: list[Hit]) -> str:
    bits = []
    for hit in hits[:3]:
        bits.append(hit.text.strip()[:500])
    return "Here's what the textbook excerpts say:\n\n" + "\n\n".join(bits)


def write_from_chunks(
    *,
    intent: str,
    question: str,
    topic: str,
    grade: int,
    subject: str,
    hits: list[Hit],
    figures: list[dict] | None = None,
) -> str:
    if not hits:
        return f"I could not find that in Grade {grade} {subject}."
    provider = (settings.generate_provider or "deepseek").lower()
    if provider == "fake" or not settings.deepseek_api_key:
        body = _extractive(hits)
    else:
        body = _deepseek(
            intent=intent,
            question=question,
            topic=topic,
            grade=grade,
            subject=subject,
            hits=hits,
            figures=figures or [],
        )
    return body.rstrip()


def _deepseek(
    *,
    intent: str,
    question: str,
    topic: str,
    grade: int,
    subject: str,
    hits: list[Hit],
    figures: list[dict],
) -> str:
    import httpx

    system = system_for(intent)
    if figures:
        system += _FIGURE_RULE
    user = "\n".join(
        [
            f"Grade: {grade}",
            f"Subject: {subject}",
            f"Topic: {topic}",
            f"Teacher question: {question}",
            "",
            "Textbook excerpts:",
            _chunk_block(hits),
            _figure_block(figures),
        ]
    )
    response = httpx.post(
        f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.deepseek_api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.deepseek_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "max_tokens": 1400,
        },
        timeout=45.0,
    )
    response.raise_for_status()
    text = (
        (((response.json() or {}).get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    ).strip()
    return text or _extractive(hits)
