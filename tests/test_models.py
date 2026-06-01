from agentybenchy.models import Attachment, Item, AnswerSchema, ItemResult, RunResult

def test_item_defaults_and_attachments():
    a = Attachment(source="/abs/q01.png", rel="attachments/q01.png")
    item = Item(id="01", prompt="solve", attachments=(a,), expected="C")
    assert item.id == "01"
    assert item.attachments[0].rel == "attachments/q01.png"
    assert item.expected == "C"
    assert Item(id="02", prompt="x").attachments == ()

def test_answer_schema_and_results():
    s = AnswerSchema(allowed_ids=("01", "02"), allowed_answers=("A", "B"))
    assert "01" in s.allowed_ids
    r = ItemResult(id="01", answer="A", correct=True)
    assert r.failed is False
    run = RunResult(benchmark="iq", agent="fake", results=[r], summary={"correct": 1}, meta={})
    assert run.results[0].correct is True
