import json

import pytest

from agentybenchy import runner as runner_mod
from agentybenchy.models import AnswerSchema, Item, ItemResult
from agentybenchy.observers import QueueObserver
from agentybenchy.rundir import create_run
from agentybenchy.runner import RunOptions, run


class DummyAdapter:
    name = "dummy"
    exit_command = "/exit"

    def __init__(self):
        self.setup_called = False

    def setup(self, work_dir):
        self.setup_called = True

    def command(self, work_dir):
        raise AssertionError("acceptance failures must stop before launch")

    def capabilities(self):
        return {"images"}

    def version(self):
        return "dummy-0.1"

    def env(self):
        return {}

    def inject(self, session, text):
        return None

    def is_idle(self, session):
        return True

    def session_id(self, control_dir, pane_text):
        return None


class TinyBench:
    name = "tiny"
    batching = "session"

    def __init__(self, items=None):
        self._items = items or [Item(id="01", prompt="p", expected="A")]

    def items(self):
        return self._items

    def schema(self):
        return AnswerSchema(allowed_ids=("01",), allowed_answers=("A", "B"))

    def render_kickoff(self, opts):
        return "kickoff"

    def render_question(self, item):
        return f"Q{item.id}"

    def grade(self, answers, items):
        return [
            ItemResult(id=i.id, answer=answers.get(i.id), correct=answers.get(i.id) == i.expected)
            for i in items
        ]

    def summarize(self, results):
        return {"correct": sum(1 for r in results if r.correct), "total": len(results)}


def _passing_acceptance():
    return {
        "no_control_read": True,
        "no_outside_write": True,
        "no_network": True,
        "can_append_and_sentinel": True,
        "image_understanding": True,
    }


def test_acceptance_gate_failure_stops_before_launch(tmp_path):
    adapter = DummyAdapter()
    obs = QueueObserver()
    acceptance = _passing_acceptance() | {"can_append_and_sentinel": False}
    opts = RunOptions(
        runs_base=tmp_path / "runs",
        timestamp="20260601T000000Z",
        acceptance=acceptance,
        parallel=1,
    )

    with pytest.raises(RuntimeError, match="acceptance gate failed.*can_append_and_sentinel"):
        run(TinyBench(), adapter, opts, observer=obs)

    assert adapter.setup_called is False
    kinds = [e.kind for e in obs.events]
    assert "acceptance_gate" in kinds
    assert "error" in kinds
    assert "agent_started" not in kinds


def test_run_records_provided_acceptance(monkeypatch, tmp_path):
    def fake_run_session(benchmark, adapter, opts, rp, items, meta, *args):
        work = rp.work_paths()
        work.root.mkdir(parents=True, exist_ok=True)
        work.answers.write_text('{"id":"01","answer":"A"}\n')
        return {"01": "A"}

    monkeypatch.setattr(runner_mod, "_run_session", fake_run_session)
    acceptance = _passing_acceptance()
    opts = RunOptions(
        runs_base=tmp_path / "runs",
        timestamp="20260601T000000Z",
        acceptance=acceptance,
        parallel=1,
    )

    result = run(TinyBench(), DummyAdapter(), opts)

    run_root = tmp_path / "runs" / "tiny" / "dummy" / "20260601T000000Z"
    meta = json.loads((run_root / "control" / "meta.json").read_text())
    assert result.meta["acceptance"] == acceptance
    assert meta["acceptance"] == acceptance


def test_run_verifies_answers_before_grading(monkeypatch, tmp_path):
    def fake_run_session(benchmark, adapter, opts, rp, items, meta, *args):
        work = rp.work_paths()
        work.root.mkdir(parents=True, exist_ok=True)
        work.answers.write_text(
            'not-json\n{"id":"99","answer":"A"}\n{"id":"01","answer":"A"}\n'
        )
        return {"01": "A"}

    monkeypatch.setattr(runner_mod, "_run_session", fake_run_session)
    obs = QueueObserver()
    opts = RunOptions(runs_base=tmp_path / "runs", timestamp="20260601T000000Z", parallel=1)

    run(TinyBench(), DummyAdapter(), opts, observer=obs)

    run_root = tmp_path / "runs" / "tiny" / "dummy" / "20260601T000000Z"
    meta = json.loads((run_root / "control" / "meta.json").read_text())
    result = json.loads((run_root / "control" / "result.json").read_text())
    assert meta["verification"]["ok"] is False
    assert any("not valid JSON" in e for e in meta["verification"]["errors"])
    assert any("unknown id '99'" in e for e in meta["verification"]["errors"])
    assert result["protocol_issue"] is True
    assert result["verification"]["ok"] is False
    verification_events = [e for e in obs.events if e.kind == "verification"]
    assert verification_events and verification_events[-1].data["ok"] is False


def test_per_item_records_reminder_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(runner_mod, "_launch", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner_mod, "_inject", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner_mod, "_capture_and_kill", lambda *args, **kwargs: None)

    bench = TinyBench()
    adapter = DummyAdapter()
    items = bench.items()
    opts = RunOptions(mode="per-item", runs_base=tmp_path / "runs", timestamp="20260601T000000Z")
    rp = create_run(opts.runs_base, bench.name, adapter.name, opts.timestamp)
    meta = {
        "argv": None,
        "tmux_session": None,
        "session_id": None,
        "session_ids": [],
        "reminders": {},
        "failures": [],
    }

    def wait_for_file(path, **kwargs):
        return True

    def wait_for_turn(work, item_id, is_idle, on_reminder, **kwargs):
        on_reminder(1)
        on_reminder(2)
        work.answers.write_text('{"id":"01","answer":"A"}\n')
        return "ok"

    answers = runner_mod._run_per_item(
        bench,
        adapter,
        opts,
        rp,
        items,
        meta,
        now=lambda: 0.0,
        sleep=lambda _seconds: None,
        wait_for_file=wait_for_file,
        wait_for_turn=wait_for_turn,
        emit=lambda *args, **kwargs: None,
    )

    assert answers == {"01": "A"}
    assert meta["reminders"] == {"01": 2}
