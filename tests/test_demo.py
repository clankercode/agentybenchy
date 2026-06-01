from agentybenchy.demo import build, fake_plan


def test_demo_items_and_schema_are_consistent():
    bench = build()
    items = bench.items()
    schema = bench.schema()
    assert bench.name == "demo" and bench.batching == "session"
    assert len(items) == 6
    assert tuple(i.id for i in items) == schema.allowed_ids
    # every expected answer is within the allowed set
    assert all(i.expected in schema.allowed_answers for i in items)


def test_fake_plan_covers_every_item_with_allowed_answers():
    bench = build()
    schema = bench.schema()
    plan = fake_plan()
    assert {e["id"] for e in plan} == set(schema.allowed_ids)
    assert all(e["answer"] in schema.allowed_answers for e in plan)


def test_grade_and_summarize_match_the_fake_plan():
    bench = build()
    items = bench.items()
    answers = {e["id"]: e["answer"] for e in fake_plan()}
    results = bench.grade(answers, items)
    summary = bench.summarize(results)
    # fake plan is wrong on exactly q3 and q6 by construction
    assert summary == {"correct": 4, "total": 6}
    wrong = {r.id for r in results if not r.correct}
    assert wrong == {"q3", "q6"}
