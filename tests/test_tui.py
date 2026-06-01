# tests/test_tui.py
import pytest
pytest.importorskip("textual")
from agentybenchy.events import RunEvent
from agentybenchy.state import Status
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
    RunEvent(6, "run_finished", agent="claude", data={"summary": {"correct": 1, "total": 1}}),
]

@pytest.mark.asyncio
async def test_tui_folds_events_into_state_and_exits():
    app = AbyApp(StubBench(), adapters=[("claude", None)], opts=None)
    def driver():
        for e in CANNED:
            app.obs.on_event(e)
        app._results.append("ok")
        app._completed += 1           # one adapter completed -> triggers exit
    app._run_driver = driver
    async with app.run_test() as pilot:
        await pilot.pause()
        # pump the drain timer a few times
        for _ in range(20):
            await pilot.pause(0.05)
            if app._exited:
                break
    assert app.state.agents["claude"].items["01"].status == Status.GRADED
    assert app.state.agents["claude"].items["01"].correct is True
    assert app.state.agents["claude"].summary == {"correct": 1, "total": 1}
