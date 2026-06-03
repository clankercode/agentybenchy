# tests/test_runner_session_isolated.py
# Opt-in session-isolation (clear-between-items): between consecutive items in SESSION mode the runner
# injects the adapter's reset_command() so each question is answered with a CLEAN context. These tests
# drive _run_session directly with monkeypatched I/O (NO real tmux / NO real agent), recording every
# injected message so we can assert the reset lands BETWEEN item questions only.
import json
import pytest

from agentybenchy import runner as runner_mod
from agentybenchy.models import AnswerSchema, Item, ItemResult
from agentybenchy.adapters.base import BaseAdapter
from agentybenchy.rundir import create_run
from agentybenchy.runner import RunOptions


class ResetRecordingAdapter(BaseAdapter):
    """Fake adapter whose reset_command() is observable; records nothing itself (the runner's _inject
    is the recording seam — see the injected-text recorder below)."""
    name = "reset-fake"
    exit_command = "/exit"

    def __init__(self, reset_cmd="/clear"):
        self._reset = reset_cmd

    def command(self, work_dir):
        return ["true"]

    def capabilities(self):
        return {"images"}

    def is_idle(self, session):
        return True

    def version(self):
        return "reset-fake-0.1"

    def reset_command(self):
        return self._reset


class TinyBench:
    name = "tiny"
    batching = "session"

    def __init__(self, items):
        self._items = items

    def items(self):
        return self._items

    def schema(self):
        return AnswerSchema(allowed_ids=tuple(i.id for i in self._items),
                            allowed_answers=("A", "B", "C"))

    def render_kickoff(self, opts):
        return "kickoff"

    def render_question(self, item):
        return f"Q{item.id}: {item.prompt}"

    def grade(self, answers, items):
        return [ItemResult(id=i.id, answer=answers.get(i.id),
                           correct=answers.get(i.id) == i.expected) for i in items]

    def summarize(self, results):
        return {"correct": sum(1 for r in results if r.correct), "total": len(results)}


def _drive_session(monkeypatch, tmp_path, adapter, items, *, reset_between_items):
    """Run _run_session with launch/boot/capture stubbed out and _inject recording every message.
    Returns (injected_texts, answers). Each item's wait_for_turn writes that item's planned answer."""
    bench = TinyBench(items)
    plan = {i.id: i.expected for i in items}

    injected: list[str] = []

    def rec_inject(adapter, name, text, rp):
        injected.append(text)

    monkeypatch.setattr(runner_mod, "_launch", lambda *a, **k: None)
    monkeypatch.setattr(runner_mod, "_await_boot", lambda *a, **k: None)
    monkeypatch.setattr(runner_mod, "_capture_and_kill", lambda *a, **k: None)
    monkeypatch.setattr(runner_mod, "_inject", rec_inject)

    opts = RunOptions(mode="session", runs_base=tmp_path / "runs",
                      timestamp="20260601T000000Z", reset_between_items=reset_between_items,
                      reset_settle=0.0)
    rp = create_run(opts.runs_base, bench.name, adapter.name, opts.timestamp)
    meta = {"argv": None, "tmux_session": None, "session_id": None,
            "session_ids": [], "reminders": {}, "failures": []}

    def wait_for_file(path, **kwargs):
        return True

    def wait_for_turn(work, item_id, is_idle, on_reminder, **kwargs):
        with work.answers.open("a") as f:
            f.write(json.dumps({"id": item_id, "answer": plan[item_id]}) + "\n")
        return "answered"

    answers = runner_mod._run_session(
        bench, adapter, opts, rp, items, meta,
        now=lambda: 0.0, sleep=lambda _s: None,
        wait_for_file=wait_for_file, wait_for_turn=wait_for_turn,
        emit=lambda *a, **k: None,
    )
    return injected, answers


def test_reset_injected_between_consecutive_items(monkeypatch, tmp_path):
    items = [Item(id="01", prompt="p1", expected="C"),
             Item(id="02", prompt="p2", expected="A"),
             Item(id="03", prompt="p3", expected="B")]
    adapter = ResetRecordingAdapter(reset_cmd="/clear")
    injected, answers = _drive_session(monkeypatch, tmp_path, adapter, items,
                                       reset_between_items=True)

    # The reset command appears BETWEEN the three item questions: exactly (n_items - 1) resets.
    resets = [i for i, t in enumerate(injected) if t == "/clear"]
    q_idx = [i for i, t in enumerate(injected) if t.startswith("Q")]
    assert len(resets) == 2
    # not before the first question, not after the last question
    assert min(resets) > q_idx[0]
    assert max(resets) < q_idx[-1]
    # each reset sits strictly between two consecutive item questions
    for q_prev, q_next in zip(q_idx, q_idx[1:]):
        assert any(q_prev < r < q_next for r in resets)
    # grading is unaffected by the interleaved resets
    assert answers == {"01": "C", "02": "A", "03": "B"}


def test_no_reset_when_flag_off(monkeypatch, tmp_path):
    items = [Item(id="01", prompt="p1", expected="C"),
             Item(id="02", prompt="p2", expected="A")]
    adapter = ResetRecordingAdapter(reset_cmd="/clear")
    injected, answers = _drive_session(monkeypatch, tmp_path, adapter, items,
                                       reset_between_items=False)
    assert "/clear" not in injected
    assert answers == {"01": "C", "02": "A"}


def test_no_reset_when_adapter_returns_none_even_if_flag_on(monkeypatch, tmp_path):
    # An adapter with no in-session reset (reset_command()->None) must never have a reset injected,
    # even with the flag ON (e.g. fake/claude default).
    items = [Item(id="01", prompt="p1", expected="C"),
             Item(id="02", prompt="p2", expected="A")]
    adapter = ResetRecordingAdapter(reset_cmd=None)
    injected, answers = _drive_session(monkeypatch, tmp_path, adapter, items,
                                       reset_between_items=True)
    # only kickoff + 2 questions, no None/empty reset slipped in
    assert None not in injected and "" not in injected
    questions = [t for t in injected if t.startswith("Q")]
    assert len(questions) == 2
    assert answers == {"01": "C", "02": "A"}


def test_flag_off_matches_plain_session_grading(monkeypatch, tmp_path):
    # Regression: with the flag OFF an existing-style bench grades identically to a run with the flag
    # ON, AND injects no reset (existing behavior byte-for-byte for the non-reset case).
    items = [Item(id="01", prompt="p1", expected="C"),
             Item(id="02", prompt="p2", expected="A")]
    inj_off, ans_off = _drive_session(monkeypatch, tmp_path / "off",
                                      ResetRecordingAdapter("/clear"), items,
                                      reset_between_items=False)
    inj_on, ans_on = _drive_session(monkeypatch, tmp_path / "on",
                                    ResetRecordingAdapter("/clear"), items,
                                    reset_between_items=True)
    assert ans_off == ans_on
    # OFF injects strictly fewer messages than ON (the resets are the only difference)
    assert "/clear" not in inj_off
    assert inj_on.count("/clear") == len(items) - 1
