# agentybenchy/observers.py
from __future__ import annotations
import queue
from typing import Protocol, runtime_checkable
from .events import RunEvent
from .state import RunState, initial_state, apply

@runtime_checkable
class Observer(Protocol):
    def on_event(self, event: RunEvent) -> None: ...

class NullObserver:
    def on_event(self, event: RunEvent) -> None:
        return None

class StateObserver:
    """Base for renderers: folds each event through the pure reducer and renders FROM RunState.
    Guarantees every renderer is a state consumer (the spec's UI contract)."""
    def __init__(self, benchmark: str = "benchmark", agent_names: tuple = ()) -> None:
        self.state: RunState = initial_state(benchmark, agent_names)
    def on_event(self, event: RunEvent) -> None:
        self.state = apply(self.state, event)
        self.render(self.state, event)
    def render(self, state: RunState, event: RunEvent) -> None:   # override
        raise NotImplementedError

class PlainSink(StateObserver):
    """Non-TTY / --plain / CI renderer: prints one line per event derived FROM the folded state."""
    def render(self, state: RunState, event: RunEvent) -> None:
        ag = state.agents.get(event.agent) if event.agent else None
        if event.item_id and ag is not None:
            it = ag.items.get(event.item_id)
            status = it.status.value if it else "?"
            print(f"{event.kind}  {event.agent}/{event.item_id}  status={status}")
        elif ag is not None:
            print(f"{event.kind}  {event.agent}  phase={ag.phase.value} ready={ag.ready}")
        else:
            print(f"{event.kind}" + (f"  {event.data}" if event.data else ""))

class QueueObserver:
    """Transport (NOT a renderer): the runner (worker thread) pushes; the TUI (main thread) drains
    .queue and folds events through the reducer itself. Keeps an ordered .events list for tests."""
    def __init__(self) -> None:
        self.queue: "queue.Queue[RunEvent]" = queue.Queue()
        self.events: list[RunEvent] = []
    def on_event(self, event: RunEvent) -> None:
        self.events.append(event)
        self.queue.put(event)
