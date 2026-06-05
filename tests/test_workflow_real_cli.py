# tests/test_workflow_real_cli.py
import shutil
from pathlib import Path
import pytest
from agentybenchy.models import Item, Attachment, AnswerSchema, ItemResult
from agentybenchy.runner import run, RunOptions
from agentybenchy.observers import PlainSink

pytestmark = pytest.mark.real_cli   # excluded by default; `just test-real` to opt in

ASSETS = Path(__file__).parent / "_assets"

class MiniImageBench:
    """3 trivial image questions: identify the letter shown. Mirrors the IQ workflow shape."""
    name = "mini_image"
    batching = "session"
    def items(self):
        items = []
        for cid, letter in [("01", "A"), ("02", "B"), ("03", "C")]:
            src = ASSETS / f"letter_{letter}.png"
            items.append(Item(id=cid, prompt="Identify the letter.",
                              attachments=(Attachment(source=str(src), rel=f"attachments/q{cid}.png"),),
                              expected=letter))
        return items
    def schema(self):
        return AnswerSchema(allowed_ids=("01", "02", "03"), allowed_answers=("A", "B", "C", "D", "E", "F"))
    def render_kickoff(self, opts):
        return ("You will get image puzzles one at a time. For each, inspect the named attachment, "
                "then append one line to answers.jsonl like {\"id\":\"01\",\"answer\":\"A\"} and "
                "run `touch turns/<id>`. `touch ready` when set up.")
    def render_question(self, item):
        return (f"Question {item.id}: inspect attachments/q{item.id}.png and identify the single "
                f"letter shown (A-F). Record it for id {item.id}.")
    def grade(self, answers, items):
        return [ItemResult(id=i.id, answer=answers.get(i.id), correct=(answers.get(i.id) == i.expected),
                           failed=answers.get(i.id) is None) for i in items]
    def summarize(self, results):
        return {"correct": sum(1 for r in results if r.correct), "total": len(results)}

@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_real_cli_mini_workflow(agent, tmp_path):
    if not shutil.which(agent):
        pytest.skip(f"{agent} CLI not installed")
    from agentybenchy.adapters.claude import ClaudeAdapter
    from agentybenchy.adapters.codex import CodexAdapter
    adapter = {"claude": ClaudeAdapter, "codex": CodexAdapter}[agent]()
    bench = MiniImageBench()
    opts = RunOptions(mode="session", runs_base=tmp_path / "runs", timestamp="20260601T000000Z",
                      reminder_interval=60.0, max_reminders=3, parallel=1)
    result = run(bench, adapter, opts, observer=PlainSink())
    # a capable model should get all three trivial letters; require at least 2/3 to tolerate flakiness
    assert result.summary["total"] == 3
    assert result.summary["correct"] >= 2, result.summary
