from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from app.catalog.canon import SUBJECT_ALIASES, canon_subject

_SUBJECTS_LONG_FIRST = sorted(SUBJECT_ALIASES.keys(), key=len, reverse=True)

_TOPIC_HINTS = [
    (re.compile(r"q[ua]adratic|quardatic|quadritic", re.I), "quadratic equations"),
    (re.compile(r"pythagor", re.I), "pythagoras theorem"),
    (re.compile(r"trigonometr|sine|cosine|tangent", re.I), "trigonometry"),
    (re.compile(r"polynomial", re.I), "polynomials"),
    (re.compile(r"linear equation", re.I), "linear equations"),
    (re.compile(r"acid|base|salt", re.I), "acids bases and salts"),
    (re.compile(r"photosynth", re.I), "photosynthesis"),
    (re.compile(r"electricity|ohm|resistor", re.I), "electricity"),
    (re.compile(r"carbon.*compound|organic", re.I), "carbon and its compounds"),
    (re.compile(r"life process|nutrition", re.I), "life processes"),
    (re.compile(r"atom|molecule|mole\b", re.I), "atoms and molecules"),
]

_WORD_NUM = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}

_PENDING_INDEX = re.compile(r"^\s*(?:option\s*)?(\d{1,2})\s*[.!?]?\s*$", re.I)
_GRADE = re.compile(r"\b(?:grade|class|std)\s*[-:]?\s*(\d{1,2})\b", re.I)
_GRADE_ORD = re.compile(r"\b(\d{1,2})(?:th|st|nd|rd)\s*(?:grade|class|std)\b", re.I)
_CH_NUM = re.compile(r"\b(?:ch(?:apter)?\.?\s*)(\d{1,2})\b", re.I)
_CH_WORD = re.compile(
    r"\bchapter\s+(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
    re.I,
)
_CH_QUOTED = re.compile(r"\bchapter\s+[\"“]([^\"”\n]{3,80})[\"”]", re.I)
_CH_NAMED = re.compile(r"\bchapter\s+([A-Z][A-Za-z][A-Za-z0-9 '&-]{1,60})", re.I)
_GREETING = re.compile(
    r"^(hi|hello|hey|hii|good morning|good afternoon|good evening)[.!]*$",
    re.I,
)


def correct_typos(text: str) -> str:
    return (
        text.replace("quardatic", "quadratic")
        .replace("quadritic", "quadratic")
        .replace("pythogoras", "pythagoras")
    )


def parse_grade(question: str) -> int | None:
    match = _GRADE.search(question) or _GRADE_ORD.search(question)
    if not match:
        return None
    n = int(match.group(1))
    if n < 7 or n > 12:
        return None
    return n


def parse_subject(question: str) -> str | None:
    lower = question.lower()
    for alias in _SUBJECTS_LONG_FIRST:
        if alias in lower:
            return SUBJECT_ALIASES[alias]
    return None


def is_chapter_index_question(question: str) -> bool:
    q = question.lower()
    if re.search(r"\b(table of contents|contents of (the )?book|book contents)\b", q):
        return True
    if re.search(r"\bchapters?\b", q) and re.search(
        r"\b(list|names?|index|how many|what are|which are|contents)\b", q
    ):
        return True
    return False


def parse_intent(question: str) -> str:
    q = question.lower()
    if re.search(r"\b(image|images|figure|figures|diagram|diagrams|picture|pictures|illustration)\b", q):
        return "images"
    if re.search(r"\b(paper|question paper|weekly test|pre-?board|board exam|class test)\b", q):
        return "paper"
    if re.search(r"\b(mcq|saq|laq|quiz|practice question|generate (a )?question|give me .*question)\b", q):
        return "question"
    if re.search(r"\b(prerequisite|prerequisites|learning path|what should .+ (know|learn) before)\b", q):
        return "path"
    return "explain"


def is_follow_up(question: str) -> bool:
    q = question.lower()
    words = q.split()
    if re.search(r"\b(this|that|same|it)\b", q) and len(words) <= 16:
        return True
    if re.search(r"\b(image|images|figure|figures|diagram|diagrams|picture|pictures|illustration)\b", q):
        return True
    if re.search(r"\b(same (text ?)?book|this (chapter|topic|lesson|book)|the activities)\b", q):
        return True
    if re.search(r"\bwhat about\b", q) and len(words) <= 12:
        return True
    return False


def infer_topic_hint(text: str) -> str | None:
    raw = correct_typos(text)
    for pattern, topic in _TOPIC_HINTS:
        if pattern.search(raw):
            return topic
    return None


def topic_from_question(question: str, subject: str | None) -> str:
    t = _GRADE.sub(" ", question)
    t = _GRADE_ORD.sub(" ", t)
    t = _CH_NUM.sub(" ", t)
    t = _CH_WORD.sub(" ", t)
    if subject:
        t = re.sub(re.escape(subject), " ", t, flags=re.I)
        alias = next((k for k, v in SUBJECT_ALIASES.items() if v == subject), None)
        if alias:
            t = re.sub(rf"\b{re.escape(alias)}\b", " ", t, flags=re.I)
    t = re.sub(
        r"\b(explain|teach|describe|summar(?:y|ise|ize)|what is|what are|generate|give me|write|create|make)\b",
        " ",
        t,
        flags=re.I,
    )
    t = re.sub(r"\b(?:on|for|about|from|in|of|the|a|an|please|no)\s+", " ", t, flags=re.I)
    t = re.sub(r"[?!.:,]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t or question.strip()


def parse_chapter_number(question: str) -> int | None:
    match = _CH_NUM.search(question)
    if match:
        n = int(match.group(1))
        return n if 1 <= n <= 99 else None
    match = _CH_WORD.search(question)
    if match:
        return _WORD_NUM[match.group(1).lower()]
    return None


def parse_chapter_title(question: str) -> str | None:
    match = _CH_QUOTED.search(question)
    if match:
        return match.group(1).strip()
    if parse_chapter_number(question) is not None:
        return None
    match = _CH_NAMED.search(question)
    if match:
        title = match.group(1).strip()
        if parse_grade(title) or parse_subject(title):
            return None
        return title
    return None


def parse_book_hint(question: str) -> str | None:
    q = question.lower()
    if "exemplar" in q:
        return "exemplar"
    if re.search(r"\bncert\b", q):
        return "ncert"
    return None


def greeting(question: str) -> str | None:
    normalized = question.strip().lower().rstrip(".!")
    if _GREETING.match(normalized):
        return (
            "You're in **Learn**. I look up published textbook excerpts, then explain or quiz you. "
            'Try “Explain photosynthesis for Grade 9 Science”.'
        )
    return None


def missing_prompt(grade: int | None, subject: str | None) -> str:
    bits = []
    if not grade:
        bits.append("the **grade**")
    if not subject:
        bits.append("the **subject** (e.g. Science, Mathematics)")
    return (
        "I can look that up in the textbooks. Please include "
        + " and ".join(bits)
        + " — for example, “Explain photosynthesis for Grade 9 Science”."
    )


def parse_pending_index(question: str) -> int | None:
    match = _PENDING_INDEX.match(question.strip())
    if not match:
        return None
    return int(match.group(1))


@dataclass
class HistoryScope:
    grade: int | None = None
    subject: str | None = None
    topic: str | None = None
    chapter_number: int | None = None


def parse_history_context(history: list[dict] | None) -> HistoryScope:
    """Explicit grade/subject/chapter from prior user text. Hints never set grade/subject."""
    out = HistoryScope()
    for message in history or []:
        text = str(message.get("content") or "")
        if not text:
            continue
        out.grade = parse_grade(text) or out.grade
        out.subject = parse_subject(text) or out.subject
        out.chapter_number = parse_chapter_number(text) or out.chapter_number
        hint_topic = infer_topic_hint(text)
        if hint_topic and str(message.get("role") or "") == "user":
            out.topic = hint_topic
        if str(message.get("role") or "") != "user":
            continue
        if is_follow_up(text):
            continue
        extracted = topic_from_question(text, out.subject)
        if extracted and len(extracted) > 3:
            out.topic = extracted
    return out


@dataclass
class Resolved:
    question: str
    board: str = "cbse"
    grade: int | None = None
    subject: str | None = None
    topic: str = ""
    intent: str = "explain"
    chapter_id: uuid.UUID | None = None
    chapter_number: int | None = None
    chapter_title: str | None = None
    book_id: uuid.UUID | None = None
    book_hint: str | None = None
    follow_up: bool = False
    greeting: str | None = None
    pending_bound: bool = False
    original_question: str = ""


def _as_uuid(value) -> uuid.UUID | None:
    if value in (None, ""):
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def bind_pending(question: str, pending: dict | None) -> dict | None:
    if not pending:
        return None
    index = parse_pending_index(question)
    if index is None:
        return None
    candidates = pending.get("candidates") or []
    for row in candidates:
        if int(row.get("index") or 0) == index:
            return row
    return None


def resolve(
    question: str,
    *,
    history: list[dict] | None = None,
    scope: dict | None = None,
    pending: dict | None = None,
) -> Resolved:
    scope = scope or {}
    cleaned = correct_typos(question)
    hello = greeting(cleaned)
    if hello:
        return Resolved(question=cleaned, greeting=hello, topic="")

    bound = bind_pending(cleaned, pending)
    if bound:
        original = str(pending.get("originalQuestion") or cleaned)
        pending_scope = pending.get("scope") if isinstance(pending.get("scope"), dict) else {}
        merged = {**pending_scope, **scope}
        merged["chapterId"] = bound.get("chapterId") or bound.get("chapter_id")
        merged["bookId"] = bound.get("bookId") or bound.get("book_id")
        resolved = resolve(original, history=history, scope=merged, pending=None)
        resolved.pending_bound = True
        resolved.original_question = original
        resolved.chapter_id = _as_uuid(merged.get("chapterId")) or resolved.chapter_id
        resolved.book_id = _as_uuid(merged.get("bookId")) or resolved.book_id
        return resolved

    prior = parse_history_context(history)
    follow = is_follow_up(cleaned)
    parsed_grade = parse_grade(cleaned)
    parsed_subject = parse_subject(cleaned)
    parsed_chapter_n = parse_chapter_number(cleaned)
    parsed_chapter_t = parse_chapter_title(cleaned)
    hint_topic = infer_topic_hint(cleaned)

    grade = parsed_grade or _as_int(scope.get("grade")) or prior.grade
    subject = parsed_subject or canon_subject(str(scope.get("subject") or "")) or prior.subject
    board = str(scope.get("board") or "cbse").strip().lower() or "cbse"
    book_id = _as_uuid(scope.get("bookId") or scope.get("book_id"))
    chapter_id = _as_uuid(scope.get("chapterId") or scope.get("chapter_id"))
    scope_chapter_n = _as_int(scope.get("chapterNumber") or scope.get("chapter_number"))

    if parsed_chapter_n is not None or parsed_chapter_t is not None:
        chapter_id = None
    elif follow:
        parsed_chapter_n = parsed_chapter_n or scope_chapter_n or prior.chapter_number
    else:
        chapter_id = None
        parsed_chapter_n = parsed_chapter_n  # named on this turn only

    topic = (
        hint_topic
        or (prior.topic if follow else None)
        or topic_from_question(cleaned, subject)
        or prior.topic
        or cleaned
    )

    return Resolved(
        question=cleaned,
        board=board,
        grade=grade,
        subject=subject,
        topic=topic,
        intent=parse_intent(cleaned),
        chapter_id=chapter_id,
        chapter_number=parsed_chapter_n,
        chapter_title=parsed_chapter_t,
        book_id=book_id,
        book_hint=parse_book_hint(cleaned),
        follow_up=follow,
        original_question=cleaned,
    )


def _as_int(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
