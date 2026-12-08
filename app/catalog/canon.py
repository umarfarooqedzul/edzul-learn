"""Subject display names → canonical values used on books.subject_canon."""

from __future__ import annotations

SUBJECT_ALIASES: dict[str, str] = {
    "maths": "Mathematics",
    "math": "Mathematics",
    "mathematics": "Mathematics",
    "science": "Science",
    "english": "English",
    "hindi": "Hindi",
    "social": "Social Science",
    "social science": "Social Science",
    "history": "History",
    "geography": "Geography",
    "civics": "Political Science",
    "physics": "Physics",
    "chemistry": "Chemistry",
    "biology": "Biology",
    "economics": "Economics",
    "political science": "Political Science",
    "accountancy": "Accountancy",
    "business studies": "Business Studies",
}

_CANON_BY_LOWER = {value.lower(): value for value in SUBJECT_ALIASES.values()}


def canon_subject(raw: str) -> str | None:
    key = " ".join(raw.strip().lower().split())
    if not key:
        return None
    if key in SUBJECT_ALIASES:
        return SUBJECT_ALIASES[key]
    return _CANON_BY_LOWER.get(key)
