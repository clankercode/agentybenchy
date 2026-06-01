# tests/test_state.py
from agentybenchy.events import RunEvent
from agentybenchy.observers import QueueObserver, PlainSink, NullObserver
from agentybenchy.state import initial_state, apply, Status

def ev(seq, kind, **kw): return RunEvent(seq=seq, kind=kind, **kw)

def test_reducer_full_lifecycle():
    s = initial_state("iq")
    s = apply(s, ev(0, "run_started"))
    s = apply(s, ev(1, "agent_started", agent="claude"))
    s = apply(s, ev(2, "question_sent", agent="claude", item_id="01"))
    assert s.agents["claude"].items["01"].status == Status.SENT
    s = apply(s, ev(3, "reminder_sent", agent="claude", item_id="01", data={"n": 1}))
    assert s.agents["claude"].items["01"].reminders == 1
    s = apply(s, ev(4, "answer_received", agent="claude", item_id="01", data={"answer": "C"}))
    assert s.agents["claude"].items["01"].status == Status.ANSWERED
    assert s.agents["claude"].items["01"].answer == "C"
    s = apply(s, ev(5, "graded", agent="claude", item_id="01", data={"correct": True}))
    assert s.agents["claude"].items["01"].status == Status.GRADED
    assert s.agents["claude"].items["01"].correct is True
    s = apply(s, ev(6, "run_finished", agent="claude", data={"summary": {"correct": 1, "total": 1}}))
    assert s.finished is True
    assert s.agents["claude"].summary == {"correct": 1, "total": 1}
    assert s.last_seq == 6

def test_reducer_failed_and_error_are_recorded():
    s = initial_state("iq")
    s = apply(s, ev(0, "agent_started", agent="codex"))
    s = apply(s, ev(1, "question_sent", agent="codex", item_id="02"))
    s = apply(s, ev(2, "question_failed", agent="codex", item_id="02"))
    assert s.agents["codex"].items["02"].status == Status.FAILED
    s = apply(s, ev(3, "error", data={"message": "tmux died"}))
    assert "tmux died" in s.errors

def test_reducer_is_pure_does_not_mutate_input():
    s0 = initial_state("iq")
    s1 = apply(s0, ev(0, "agent_started", agent="claude"))
    assert s0.agents == {}          # original unchanged
    assert "claude" in s1.agents

def test_queue_observer_records_and_enqueues():
    obs = QueueObserver()
    e = ev(0, "ready", agent="claude")
    obs.on_event(e)
    assert obs.events == [e]
    assert obs.queue.get_nowait() is e

def test_plain_sink_and_null_observer_do_not_raise(capsys):
    PlainSink().on_event(ev(0, "question_sent", agent="claude", item_id="01"))
    NullObserver().on_event(ev(1, "ready", agent="claude"))
    assert "01" in capsys.readouterr().out

def test_global_finished_only_when_all_rostered_agents_finish():
    from agentybenchy.state import initial_state, Phase
    s = initial_state("iq", agent_names=("claude", "codex"))
    assert s.finished is False
    s = apply(s, ev(0, "run_finished", agent="claude", data={"summary": {"correct": 1, "total": 1}}))
    assert s.agents["claude"].finished is True
    assert s.finished is False                      # codex still running
    s = apply(s, ev(1, "run_finished", agent="codex", data={"summary": {"correct": 0, "total": 1}}))
    assert s.finished is True                        # now all finished

def test_error_marks_agent_finished_so_run_can_terminate():
    from agentybenchy.state import initial_state, Phase
    s = initial_state("iq", agent_names=("claude",))
    s = apply(s, ev(0, "agent_started", agent="claude"))
    s = apply(s, ev(1, "error", agent="claude", data={"message": "tmux died"}))
    assert s.agents["claude"].finished is True
    assert s.agents["claude"].error == "tmux died"
    assert s.agents["claude"].phase == Phase.DONE
    assert s.finished is True                        # the only agent is done (errored)
    assert "tmux died" in s.errors

def test_final_review_sets_phase():
    from agentybenchy.state import initial_state, Phase
    s = initial_state("iq", agent_names=("claude",))
    s = apply(s, ev(0, "final_review_started", agent="claude"))
    assert s.agents["claude"].phase == Phase.FINAL_REVIEW
