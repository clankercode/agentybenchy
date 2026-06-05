# tests/test_parallel_runner.py
"""Phase A — parallel work-queue runner: exactly-once / self-heal / retry-exhaustion / isolation.

These are INTEGRATION tests (real tmux, fake agents — no LLM, no cost). They drive `runner.run` with
`parallel>=2` so the supervisor path (`agentybenchy.parallel.run_parallel`) is exercised end to end.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from agentybenchy.adapters.base import BaseAdapter
from agentybenchy.answers import read_answers
from agentybenchy.models import AnswerSchema, Item, ItemResult
from agentybenchy.runner import RunOptions, run

pytestmark = pytest.mark.integration


@pytest.fixture
def have_tmux():
    if not shutil.which("tmux"):
        pytest.skip("tmux not installed")


# ---- a fake codex-like adapter that can be scripted to DIE on an item's first attempt -------------

class DeathFakeAdapter(BaseAdapter):
    name = "fake"
    exit_command = "/exit"

    def __init__(self, plan, death_dir: Path, die_ids=(), die_when="partial"):
        self.plan = list(plan)
        self.death_dir = Path(death_dir)
        self.die_ids = list(die_ids)
        self.die_when = die_when      # "partial" (die before sentinel) | "committed" (die after sentinel)
        self._plan_file = Path(tempfile.mkstemp(suffix="-aby-deathplan.json")[1])
        self._plan_file.write_text(json.dumps(self.plan))

    def env(self) -> dict:
        return {
            "ABY_FAKE_PLAN": str(self._plan_file),
            "ABY_DEATH_DIR": str(self.death_dir),
            "ABY_DIE_IDS": ",".join(self.die_ids),
            "ABY_DIE_WHEN": self.die_when,
        }

    def command(self, work_dir: Path) -> list[str]:
        agent = Path(__file__).resolve().parent.parent / "agentybenchy" / "_fake_death_agent.py"
        return [sys.executable, "-u", str(agent)]

    def capabilities(self) -> set[str]:
        return {"images"}

    def is_idle(self, session: str) -> bool:
        return True

    def reset_command(self):
        return None

    def for_worker(self, codex_home):
        # All workers share this fake's env (plan + death dir); no per-worker CODEX_HOME needed.
        return self

    def version(self) -> str:
        return "fake-death-0.1"


class TinyBench:
    name = "tiny"
    batching = "session"

    def __init__(self, items):
        self._items = items

    def items(self):
        return self._items

    def schema(self):
        return AnswerSchema(allowed_ids=tuple(i.id for i in self._items),
                            allowed_answers=("A", "B", "C", "D"))

    def render_kickoff(self, opts):
        return "kickoff: touch ready then await questions"

    def render_question(self, item):
        return f"Q{item.id}: {item.prompt}"

    def grade(self, answers, items):
        return [ItemResult(id=i.id, answer=answers.get(i.id),
                           correct=answers.get(i.id) == i.expected) for i in items]

    def summarize(self, results):
        return {"correct": sum(1 for r in results if r.correct), "total": len(results)}


def _opts(tmp_path, **kw):
    base = dict(mode="session", runs_base=tmp_path / "runs", timestamp="20260601T000000Z",
                reminder_interval=2.0, max_reminders=2, ready_timeout=30.0, item_turn_timeout=60.0,
                parallel=2)
    base.update(kw)
    return RunOptions(**base)


# ---- exactly-once / self-heal --------------------------------------------------------------------

def test_dying_attempt_is_requeued_committed_once_partial_dropped(have_tmux, tmp_path):
    items = [Item(id=f"{i:02d}", prompt=f"p{i}", expected=exp)
             for i, exp in enumerate(["A", "B", "C", "D"], start=1)]
    bench = TinyBench(items)
    death_dir = tmp_path / "deaths"
    # item "02" dies on its FIRST attempt (partial answer, no sentinel), then completes on re-queue.
    adapter = DeathFakeAdapter(plan=[{"id": i.id, "answer": i.expected} for i in items],
                              death_dir=death_dir, die_ids=["02"])
    result = run(bench, adapter, _opts(tmp_path))

    # The run TERMINATES and every item is graded correct (the re-queued attempt commits 02).
    assert result.summary == {"correct": 4, "total": 4}

    run_root = tmp_path / "runs" / "tiny" / "fake" / "20260601T000000Z"
    merged = run_root / "control" / "answers.merged.jsonl"
    assert merged.exists()
    # Exactly-once: the merged file has ONE line per id (no double-count), and 02 is committed once.
    lines = [json.loads(ln) for ln in merged.read_text().splitlines() if ln.strip()]
    ids = [obj["id"] for obj in lines]
    assert sorted(ids) == ["01", "02", "03", "04"]
    assert ids.count("02") == 1
    # The committed 02 answer is the real one.
    assert read_answers(merged)["02"] == "B"
    # The death marker confirms 02 actually died once and was re-queued.
    assert (death_dir / "died-02").exists()


def test_commit_then_die_is_honored_not_requeued(have_tmux, tmp_path):
    # The flagged race: the agent writes answer + turns/<id> (a real COMMIT) and THEN dies in the same
    # turn. The on-disk commit must be honored EXACTLY ONCE — not re-queued and re-answered. With a
    # buggy "outcome==committed" gate this item would be re-queued (a second attempt) on death.
    items = [Item(id="01", prompt="p1", expected="A"), Item(id="02", prompt="p2", expected="B")]
    bench = TinyBench(items)
    death_dir = tmp_path / "deaths_c"
    adapter = DeathFakeAdapter(plan=[{"id": i.id, "answer": i.expected} for i in items],
                              death_dir=death_dir, die_ids=["02"], die_when="committed")
    result = run(bench, adapter, _opts(tmp_path))
    assert result.summary == {"correct": 2, "total": 2}

    run_root = tmp_path / "runs" / "tiny" / "fake" / "20260601T000000Z"
    merged = run_root / "control" / "answers.merged.jsonl"
    lines = [json.loads(ln) for ln in merged.read_text().splitlines() if ln.strip()]
    ids = [o["id"] for o in lines]
    assert sorted(ids) == ["01", "02"]
    assert ids.count("02") == 1                # committed exactly once despite the commit-then-die
    # 02 was NOT re-attempted: only ONE died-02 marker, and no second attempt ran for it.
    assert (death_dir / "died-02").exists()
    meta = json.loads((run_root / "control" / "meta.json").read_text())
    assert "02" not in meta["failures"]


def test_retry_exhaustion_records_failure(have_tmux, tmp_path):
    # With item_retries=1, item "02" gets exactly ONE attempt. That attempt dies (partial answer, no
    # sentinel) -> budget exhausted -> 02 is recorded as a FAILURE (unanswered), never re-queued. The
    # run still terminates and the other item succeeds. The dead partial line is dropped from the merge.
    items = [Item(id="01", prompt="p1", expected="A"), Item(id="02", prompt="p2", expected="B")]
    bench = TinyBench(items)
    adapter = DeathFakeAdapter(plan=[{"id": i.id, "answer": i.expected} for i in items],
                              death_dir=tmp_path / "deaths2", die_ids=["02"])
    result = run(bench, adapter, _opts(tmp_path, item_retries=1))

    # 01 committed correct; 02 never committed (its only attempt died) -> failure, unanswered.
    by_id = {r.id: r for r in result.results}
    assert by_id["01"].correct is True
    assert by_id["02"].answer is None and by_id["02"].correct is False

    run_root = tmp_path / "runs" / "tiny" / "fake" / "20260601T000000Z"
    meta = json.loads((run_root / "control" / "meta.json").read_text())
    assert "02" in meta["failures"]
    merged = read_answers(run_root / "control" / "answers.merged.jsonl")
    assert "02" not in merged   # the dead partial line is NOT in the committed merge


def test_parallel_all_items_committed_no_double_count(have_tmux, tmp_path):
    # Plain parallel run (no deaths): every item committed exactly once across workers.
    items = [Item(id=f"{i:02d}", prompt=f"p{i}", expected="A") for i in range(1, 7)]
    bench = TinyBench(items)
    adapter = DeathFakeAdapter(plan=[{"id": i.id, "answer": "A"} for i in items],
                              death_dir=tmp_path / "d", die_ids=[])
    result = run(bench, adapter, _opts(tmp_path, parallel=3))
    assert result.summary == {"correct": 6, "total": 6}
    run_root = tmp_path / "runs" / "tiny" / "fake" / "20260601T000000Z"
    merged_lines = [ln for ln in (run_root / "control" / "answers.merged.jsonl")
                    .read_text().splitlines() if ln.strip()]
    assert len(merged_lines) == 6   # one committed line per id, no duplicates


def test_parallel_1_delete_keeps_flat_layout_no_workers_nesting(have_tmux, tmp_path):
    # The regression arbiter: --parallel 1 --attachments delete takes the existing single-session path
    # (flat <ts>/work/…, ONE session, NO workers/ nesting, NO answers.merged.jsonl in the run dir).
    items = [Item(id="01", prompt="p1", expected="A"), Item(id="02", prompt="p2", expected="B")]
    bench = TinyBench(items)
    # use the plain fake agent (not the death variant) so this matches today's session run exactly
    from agentybenchy.adapters.fake import FakeAdapter
    adapter = FakeAdapter(plan=[{"id": i.id, "answer": i.expected} for i in items])
    result = run(bench, adapter,
                 _opts(tmp_path, parallel=1, attachments="delete", reminder_interval=1.0, max_reminders=3))
    assert result.summary == {"correct": 2, "total": 2}
    run_root = tmp_path / "runs" / "tiny" / "fake" / "20260601T000000Z"
    # flat work/ layout, no parallel scaffolding
    assert (run_root / "work" / "answers.jsonl").exists()
    assert not (run_root / "workers").exists()
    assert not (run_root / "control" / "answers.merged.jsonl").exists()
    assert not (run_root / "images").exists()
