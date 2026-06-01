# tests/test_completion.py
from pathlib import Path
from agentybenchy.rundir import WorkPaths
from agentybenchy.completion import wait_for_file, wait_for_turn

class FakeClock:
    def __init__(self): self.t = 0.0
    def now(self): return self.t
    def sleep(self, dt): self.t += dt   # advancing time happens via sleep

def make_work(tmp_path):
    wp = WorkPaths(root=tmp_path / "work")
    wp.turns.mkdir(parents=True, exist_ok=True)
    return wp

def test_wait_for_file_true_when_present(tmp_path):
    c = FakeClock()
    p = tmp_path / "ready"; p.write_text("")
    assert wait_for_file(p, timeout=5, now=c.now, sleep=c.sleep) is True

def test_wait_for_file_times_out(tmp_path):
    c = FakeClock()
    p = tmp_path / "ready"
    assert wait_for_file(p, timeout=1.0, now=c.now, sleep=c.sleep, poll=0.5) is False

def test_turn_answered_when_sentinel_and_answer_present(tmp_path):
    c = FakeClock()
    wp = make_work(tmp_path)
    wp.answers.write_text('{"id":"01","answer":"C"}\n')
    wp.turn("01").write_text("")
    status = wait_for_turn(wp, "01", is_idle=lambda: True, on_reminder=lambda n: None,
                           now=c.now, sleep=c.sleep)
    assert status == "answered"

def test_per_item_uses_done_sentinel(tmp_path):
    c = FakeClock()
    wp = make_work(tmp_path)
    wp.answers.write_text('{"id":"01","answer":"C"}\n')
    wp.done.write_text("")            # per-item completion signal is the item-root `done`
    status = wait_for_turn(wp, "01", is_idle=lambda: True, on_reminder=lambda n: None,
                           now=c.now, sleep=c.sleep, sentinel=wp.done)
    assert status == "answered"

def test_turn_reminds_then_fails_when_no_progress_and_idle(tmp_path):
    c = FakeClock()
    wp = make_work(tmp_path)
    reminders = []
    status = wait_for_turn(wp, "01", is_idle=lambda: True,
                           on_reminder=lambda n: reminders.append(n),
                           now=c.now, sleep=c.sleep,
                           reminder_interval=180.0, max_reminders=3, poll=60.0)
    assert status == "failed"
    assert reminders == [1, 2, 3]   # fired three reminders, then gave up

def test_no_reminder_while_busy(tmp_path):
    c = FakeClock()
    wp = make_work(tmp_path)
    reminders = []
    # busy for the whole run -> never reminds, but also never answered -> must still terminate.
    # We cap via max_reminders semantics: when busy, time passes; once max interval windows
    # elapse with no idle reminder opportunity, it should still fail after a hard cap.
    status = wait_for_turn(wp, "01", is_idle=lambda: False,
                           on_reminder=lambda n: reminders.append(n),
                           now=c.now, sleep=c.sleep,
                           reminder_interval=180.0, max_reminders=3, poll=60.0,
                           hard_timeout=3600.0)
    assert status == "failed"
    assert reminders == []   # never idle, so never reminded
