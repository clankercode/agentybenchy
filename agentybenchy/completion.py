# agentybenchy/completion.py
from __future__ import annotations
from pathlib import Path
from .answers import read_answers
from .rundir import WorkPaths

def wait_for_file(path: Path, *, timeout: float, now, sleep, poll: float = 0.2) -> bool:
    start = now()
    while True:
        if Path(path).exists():
            return True
        if now() - start >= timeout:
            return False
        sleep(poll)

def wait_for_turn(work: WorkPaths, item_id: str, *, is_idle, on_reminder, now, sleep,
                  sentinel=None,
                  reminder_interval: float = 180.0, max_reminders: int = 5,
                  poll: float = 0.5, hard_timeout: float = 24 * 3600.0,
                  turn_idle_timeout: float = 90.0) -> str:
    """Advance only on the completion sentinel + a parsed answer for item_id.
    `sentinel` defaults to work.turn(item_id) (session mode); per-item mode passes work.done.
    Reminders fire ONLY when: no sentinel yet, >= reminder_interval since last activity,
    AND the adapter reports idle (so we never inject mid-turn). Returns 'answered' | 'failed'.

    The sentinel (turns/<id>) is touched by a shell command DURING the agent's turn, so a TUI agent
    (codex) is usually still finishing when it appears. Before returning we wait (up to
    `turn_idle_timeout`) for the agent to go idle, so the caller never injects the reset/next question
    mid-turn — codex rejects `/clear` "while a task is in progress" and stacks the un-submitted next
    paste in its composer otherwise."""
    sentinel = sentinel if sentinel is not None else work.turn(item_id)
    start = now()
    last_activity = start
    reminders = 0
    while True:
        if sentinel.exists() and item_id in read_answers(work.answers):
            idle_deadline = now() + turn_idle_timeout
            while now() < idle_deadline and not is_idle():
                sleep(poll)
            return "answered"
        t = now()
        if t - start >= hard_timeout:
            return "failed"
        if t - last_activity >= reminder_interval:
            if reminders >= max_reminders:
                return "failed"
            if is_idle():
                reminders += 1
                on_reminder(reminders)
                last_activity = t
            # if busy, leave last_activity; reminder fires as soon as idle returns true
        sleep(poll)
