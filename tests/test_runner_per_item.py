# tests/test_runner_per_item.py
import shutil, json
import pytest
from agentybenchy.models import Item, AnswerSchema, ItemResult
from agentybenchy.adapters.fake import FakeAdapter
from agentybenchy.runner import run, RunOptions

pytestmark = pytest.mark.integration

class TinyBench:
    name = "tinypi"; batching = "per-item"
    def __init__(self, items): self._items = items
    def items(self): return self._items
    def schema(self): return AnswerSchema(allowed_ids=("01","02"), allowed_answers=("A","B","C"))
    def render_kickoff(self, opts): return "touch ready then await the question"
    def render_question(self, item): return f"Q{item.id}: {item.prompt}"
    def grade(self, answers, items):
        return [ItemResult(id=i.id, answer=answers.get(i.id), correct=(answers.get(i.id)==i.expected)) for i in items]
    def summarize(self, results): return {"correct": sum(1 for r in results if r.correct), "total": len(results)}

@pytest.fixture
def have_tmux():
    if not shutil.which("tmux"): pytest.skip("tmux not installed")

def test_per_item_isolated_roots(have_tmux, tmp_path):
    items = [Item(id="01", prompt="p1", expected="C"), Item(id="02", prompt="p2", expected="B")]
    bench = TinyBench(items)
    # mode="per-item" tells the fake agent to touch `done` (not turns/) as the per-item completion signal.
    adapter = FakeAdapter(plan=[{"id":"01","answer":"C"}, {"id":"02","answer":"B"}], mode="per-item")
    # NOTE: default parallel=2 here on purpose — per-item mode must IGNORE --parallel and take the
    # _run_per_item path (the parallel work-queue runner is a session-mode-only concept).
    opts = RunOptions(mode="per-item", runs_base=tmp_path/"runs", timestamp="20260601T000000Z",
                      reminder_interval=1.0, max_reminders=3, parallel=2)
    result = run(bench, adapter, opts)
    assert result.summary == {"correct": 2, "total": 2}
    root = tmp_path/"runs"/"tinypi"/"fake"/"20260601T000000Z"/"work"/"items"
    assert (root/"01").is_dir() and (root/"02").is_dir()
    # per-item roots use `done`, never a turns/ dir
    assert (root/"01"/"done").exists() and not (root/"01"/"turns").exists()
