# tests/test_cli_run.py
import shutil, sys, json, textwrap
import pytest
from pathlib import Path
from agentybenchy.cli import main

pytestmark = pytest.mark.integration

@pytest.fixture
def have_tmux():
    if not shutil.which("tmux"): pytest.skip("tmux not installed")

def test_run_with_fake_adapter(have_tmux, tmp_path, monkeypatch):
    # write a tiny benchmark module on disk and import it by path
    mod = tmp_path / "tinybench.py"
    mod.write_text(textwrap.dedent('''
        from agentybenchy.models import Item, AnswerSchema, ItemResult
        class B:
            name="tinyrun"; batching="session"
            def items(self): return [Item(id="01", prompt="p", expected="A")]
            def schema(self): return AnswerSchema(allowed_ids=("01",), allowed_answers=("A","B"))
            def render_kickoff(self, opts): return "touch ready then await"
            def render_question(self, item): return f"Q{item.id}"
            def grade(self, answers, items):
                return [ItemResult(id=i.id, answer=answers.get(i.id), correct=(answers.get(i.id)==i.expected)) for i in items]
            def summarize(self, results): return {"correct": sum(1 for r in results if r.correct), "total": len(results)}
        def build(): return B()
    '''))
    monkeypatch.syspath_prepend(str(tmp_path))
    rc = main(["run", "tinybench:build", "--agent", "fake",
               "--fake-plan", '[{"id":"01","answer":"A"}]',
               "--runs-base", str(tmp_path/"runs"), "--timestamp", "20260601T000000Z",
               "--reminder-interval", "1", "--max-reminders", "3"])
    assert rc == 0
    res = json.loads((tmp_path/"runs"/"tinyrun"/"fake"/"20260601T000000Z"/"control"/"result.json").read_text())
    assert res["summary"]["correct"] == 1
