import shutil, json
import pytest
from pathlib import Path
from agentybenchy.models import Item, AnswerSchema, ItemResult
from agentybenchy.adapters.fake import FakeAdapter
from agentybenchy.runner import run, RunOptions
from agentybenchy.observers import QueueObserver

pytestmark = pytest.mark.integration

class TinyBench:
    name = "tiny"
    batching = "session"
    def __init__(self, items): self._items = items
    def items(self): return self._items
    def schema(self): return AnswerSchema(allowed_ids=("01","02"), allowed_answers=("A","B","C"))
    def render_kickoff(self, opts): return "Kickoff: touch ready then await questions. " + opts.get("extra_instructions","")
    def render_question(self, item): return f"Q{item.id}: {item.prompt}"
    def grade(self, answers, items):
        return [ItemResult(id=i.id, answer=answers.get(i.id),
                           correct=(answers.get(i.id)==i.expected)) for i in items]
    def summarize(self, results):
        c = sum(1 for r in results if r.correct)
        return {"correct": c, "total": len(results)}

@pytest.fixture
def have_tmux():
    if not shutil.which("tmux"): pytest.skip("tmux not installed")

def test_session_run_end_to_end(have_tmux, tmp_path):
    items = [Item(id="01", prompt="p1", expected="C"), Item(id="02", prompt="p2", expected="A")]
    bench = TinyBench(items)
    adapter = FakeAdapter(plan=[{"id":"01","answer":"C"}, {"id":"02","answer":"A"}])
    opts = RunOptions(mode="session", runs_base=tmp_path/"runs", timestamp="20260601T000000Z",
                      reminder_interval=1.0, max_reminders=3, parallel=1)
    result = run(bench, adapter, opts)
    assert result.summary == {"correct": 2, "total": 2}
    # result.json written under control/
    run_root = tmp_path/"runs"/"tiny"/"fake"/"20260601T000000Z"
    res = json.loads((run_root/"control"/"result.json").read_text())
    assert res["summary"]["correct"] == 2
    # meta captured
    meta = json.loads((run_root/"control"/"meta.json").read_text())
    assert meta["agent"] == "fake" and meta["mode"] == "session"
    # attachments removed by teardown (none here, dir gone or empty)
    assert not (run_root/"work"/"attachments").exists() or not any((run_root/"work"/"attachments").iterdir())
    # control/task.json holds expected; work/ has no expected anywhere
    assert "expected" in (run_root/"control"/"task.json").read_text()
    assert "expected" not in (run_root/"work"/"schema.json").read_text().lower()
    # every injected message is recorded for audit in control/prompt.txt
    prompt_txt = (run_root/"control"/"prompt.txt").read_text()
    assert "Q01" in prompt_txt and "Q02" in prompt_txt

def test_session_run_emits_event_stream(have_tmux, tmp_path):
    items = [Item(id="01", prompt="p1", expected="C")]
    bench = TinyBench(items)
    adapter = FakeAdapter(plan=[{"id":"01","answer":"C"}])
    obs = QueueObserver()
    opts = RunOptions(mode="session", runs_base=tmp_path/"runs", timestamp="20260601T000000Z",
                      reminder_interval=1.0, max_reminders=3, parallel=1)
    run(bench, adapter, opts, observer=obs)
    kinds = [e.kind for e in obs.events]
    for expected in ["run_started", "agent_started", "ready", "question_sent",
                     "answer_received", "agent_finished", "graded", "run_finished"]:
        assert expected in kinds, f"missing event {expected}; got {kinds}"
    # seqs are monotonic
    seqs = [e.seq for e in obs.events]
    assert seqs == sorted(seqs)
