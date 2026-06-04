# tests/test_tmux_inject_retry.py
"""Unit regression for the paste/Enter SUBMIT race.

A large bracketed paste makes codex swallow the Enter that immediately follows it; the message then
sits un-submitted in the composer and the run hangs to its per-item timeout (observed live mid-pilot
on a long composite c3 prompt — the 4-item smoke never tripped it because all its prompts were short).

``tmux.inject`` must therefore RETRY Enter until the pane actually changes (composer clears / the agent
starts working), not press it exactly once. These tests drive ``inject`` with a mocked pane so the
absorbed-Enter path is deterministic and fast (no real tmux, fake clock)."""
from __future__ import annotations

import pytest

from agentybenchy import tmux


class _FakeClock:
    """Deterministic monotonic clock; ``sleep`` just advances it so timeout loops terminate instantly."""

    def __init__(self) -> None:
        self.t = 0.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, dt: float | None = None) -> None:
        self.t += dt if dt else 0.05


@pytest.fixture
def harness(monkeypatch):
    """Patch tmux command IO + clock; record Enter key-sends in ``state['enters']`` and every tmux verb
    in ``state['runs']``. Each test installs its own ``capture_pane`` to script the pane's evolution."""
    state = {"enters": 0, "runs": []}

    def fake_run(args, **kw):
        state["runs"].append(list(args))
        if args and args[0] == "send-keys" and "Enter" in args:
            state["enters"] += 1
        class _P:
            stdout = ""
        return _P()

    clock = _FakeClock()
    monkeypatch.setattr(tmux, "_run", fake_run)
    monkeypatch.setattr(tmux.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(tmux.time, "sleep", clock.sleep)
    return state


def _pane_after_n_enters(state, *, changes_at: int, busy="WORKING", composer="PASTED-COMPOSER"):
    """Return a capture_pane stub: stays at the static composer until ``changes_at`` Enters have landed,
    then flips to a 'working' pane (what a real accepted submit looks like)."""
    return lambda name: busy if state["enters"] >= changes_at else composer


def test_first_enter_submits_sends_exactly_one(harness, monkeypatch):
    """Common case: a short prompt submits on the first Enter (pane changes immediately) -> no retries."""
    monkeypatch.setattr(tmux, "capture_pane", _pane_after_n_enters(harness, changes_at=1))
    tmux.inject("sess", "short prompt")
    assert harness["enters"] == 1


def test_absorbed_first_enter_is_retried(harness, monkeypatch):
    """Absorbed case: the pane stays identical after the first Enter (message stuck), then a later Enter
    lands and the pane changes. inject must keep pressing until it submits."""
    monkeypatch.setattr(tmux, "capture_pane", _pane_after_n_enters(harness, changes_at=2))
    tmux.inject("sess", "a very long composite prompt " * 50)
    assert harness["enters"] == 2  # first absorbed, second submitted


def test_gives_up_after_max_attempts_without_hanging(harness, monkeypatch):
    """If the pane never changes (pathological), inject must bound its retries and return rather than
    loop forever — the runner's per-item turn-wait is the real backstop."""
    monkeypatch.setattr(tmux, "capture_pane", lambda name: "PASTED-COMPOSER")
    tmux.inject("sess", "stuck", max_submit_attempts=3)
    assert harness["enters"] == 3  # bounded, did not spin forever


def test_load_and_paste_happen_once_despite_retries(harness, monkeypatch):
    """The buffer is loaded and pasted exactly once even when Enter must be retried."""
    monkeypatch.setattr(tmux, "capture_pane", _pane_after_n_enters(harness, changes_at=2))
    tmux.inject("sess", "prompt")
    verbs = [r[0] for r in harness["runs"]]
    assert verbs.count("load-buffer") == 1
    assert verbs.count("paste-buffer") == 1
    assert harness["enters"] == 2
