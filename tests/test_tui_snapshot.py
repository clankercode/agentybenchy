# tests/test_tui_snapshot.py
import pytest
pytest.importorskip("textual")
pytest.importorskip("pytest_textual_snapshot")
from agentybenchy.events import RunEvent
from agentybenchy.tui.app import AbyApp

class StubBench:
    name = "iq"

CANNED = [
    RunEvent(0, "run_started", agent="claude"),
    RunEvent(1, "agent_started", agent="claude"),
    RunEvent(2, "ready", agent="claude"),
    RunEvent(3, "question_sent", agent="claude", item_id="01"),
    RunEvent(4, "answer_received", agent="claude", item_id="01", data={"answer": "C"}),
    RunEvent(5, "graded", agent="claude", item_id="01", data={"correct": True}),
]

def test_tui_snapshot(snap_compare, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    app = AbyApp(StubBench(), adapters=[("claude", None)], opts=None)
    # driver pushes events but does NOT append a result, so the app stays open for the snapshot
    app._run_driver = lambda: [app.obs.on_event(e) for e in CANNED]
    async def run_before(pilot):
        for _ in range(10):
            await pilot.pause(0.05)
    assert snap_compare(app, run_before=run_before)
