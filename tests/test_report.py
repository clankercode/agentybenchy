# tests/test_report.py
from agentybenchy.models import RunResult, ItemResult
from agentybenchy.report import aggregate, render_markdown

def _run(agent, correct, total, reminders=0, failures=0):
    results = [ItemResult(id=str(i), answer="A", correct=(i < correct)) for i in range(total)]
    return RunResult(benchmark="iq", agent=agent,
                     results=results,
                     summary={"correct": correct, "total": total, "iq_estimate": 100 + correct},
                     meta={"reminders": {"x": reminders}, "failures": ["y"] * failures})

def test_aggregate_and_markdown():
    runs = [_run("claude", 30, 35, reminders=1, failures=0), _run("codex", 25, 35)]
    report = aggregate(runs)
    assert len(report.rows) == 2
    md = render_markdown(report)
    assert "| agent " in md
    assert "claude" in md and "codex" in md
    assert "30/35" in md
