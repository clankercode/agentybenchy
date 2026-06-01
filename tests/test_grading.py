# tests/test_grading.py
from agentybenchy.models import Item
from agentybenchy.grading import score_exact

def test_score_exact():
    items = [Item(id="01", prompt="", expected="C"), Item(id="02", prompt="", expected="A")]
    results = score_exact(items, {"01": "C", "02": "B"})
    by = {r.id: r for r in results}
    assert by["01"].correct is True
    assert by["02"].correct is False
    assert by["02"].answer == "B"

def test_score_exact_missing_answer_marks_failed():
    items = [Item(id="01", prompt="", expected="C")]
    results = score_exact(items, {})
    assert results[0].answer is None
    assert results[0].correct is False
    assert results[0].failed is True
