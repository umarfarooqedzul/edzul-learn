from app.catalog.canon import canon_subject


def test_canon_aliases():
    assert canon_subject("maths") == "Mathematics"
    assert canon_subject("Science") == "Science"
    assert canon_subject("  social   science ") == "Social Science"
    assert canon_subject("Gardening") is None
