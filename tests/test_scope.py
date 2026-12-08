from app.retrieve.scope import (
    infer_topic_hint,
    is_chapter_index_question,
    parse_chapter_number,
    parse_grade,
    parse_pending_index,
    parse_subject,
    resolve,
)


def test_chapter_index_question():
    assert is_chapter_index_question("list the chapter names in grade 7 Maths")
    assert is_chapter_index_question("how many chapters in class 9 science")
    assert is_chapter_index_question("table of contents class 8")
    assert not is_chapter_index_question("explain chapter 5 parallel lines")
    assert not is_chapter_index_question("what are vertically opposite angles")


def test_parse_grade_and_subject():
    assert parse_grade("Explain photosynthesis, Class 9 Science") == 9
    assert parse_subject("Explain photosynthesis, Class 9 Science") == "Science"
    assert parse_chapter_number("Chapter 6 tissues") == 6
    assert parse_chapter_number("chapter six") == 6


def test_topic_hint_does_not_set_grade():
    assert infer_topic_hint("explain photosynthesis") == "photosynthesis"
    resolved = resolve("explain photosynthesis")
    assert resolved.grade is None
    assert resolved.subject is None
    assert resolved.topic == "photosynthesis"


def test_question_grade_wins_over_scope():
    resolved = resolve("no, Class 10", scope={"grade": 9, "subject": "Science"})
    assert resolved.grade == 10
    assert resolved.subject == "Science"


def test_enrollment_grade_used_when_unspecified():
    resolved = resolve("explain photosynthesis", scope={"grade": 9})
    assert resolved.grade == 9
    assert resolved.subject is None
    assert resolved.topic == "photosynthesis"


def test_pending_index():
    assert parse_pending_index("2") == 2
    assert parse_pending_index("option 1") == 1
    pending = {
        "originalQuestion": "Explain photosynthesis, Class 9 Science",
        "candidates": [
            {"index": 2, "chapterId": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "bookId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"}
        ],
        "scope": {"grade": 9, "subject": "Science"},
    }
    resolved = resolve("2", pending=pending)
    assert resolved.pending_bound is True
    assert resolved.grade == 9
    assert str(resolved.chapter_id) == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
