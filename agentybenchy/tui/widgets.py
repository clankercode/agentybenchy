# agentybenchy/tui/widgets.py
from __future__ import annotations
from textual.widgets import DataTable, Static
from ..state import RunState, Status

_GLYPH = {
    Status.PENDING: "·", Status.SENT: "→", Status.ANSWERED: "✓?",
    Status.FAILED: "✗", Status.GRADED: "✓",
}

class AgentTable(DataTable):
    """One row per (agent, item): status glyph, answer, correctness, reminders."""
    def on_mount(self) -> None:
        self.add_columns("agent", "item", "status", "answer", "correct", "reminders")
        self.cursor_type = "row"

    def render_state(self, state: RunState) -> None:
        self.clear()
        for agent in state.agents.values():
            for item in agent.items.values():
                correct = "" if item.correct is None else ("yes" if item.correct else "no")
                self.add_row(agent.name, item.id, _GLYPH.get(item.status, "?"),
                             item.answer or "", correct, str(item.reminders))

class SummaryBar(Static):
    def render_state(self, state: RunState) -> None:
        parts = []
        for agent in state.agents.values():
            s = agent.summary
            if s:
                parts.append(f"[b]{agent.name}[/b] {s.get('correct','?')}/{s.get('total','?')}")
            else:
                ready = "ready" if agent.ready else "starting"
                parts.append(f"[b]{agent.name}[/b] {ready}")
        if state.errors:
            parts.append(f"[red]errors: {len(state.errors)}[/red]")
        self.update("   ".join(parts) or "starting…")
