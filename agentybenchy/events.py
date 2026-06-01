# agentybenchy/events.py
from __future__ import annotations
import itertools, threading
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

@dataclass(frozen=True)
class RunEvent:
    seq: int
    kind: str
    agent: str | None = None
    item_id: str | None = None
    ts: float = 0.0
    data: Mapping = field(default_factory=dict)
    def __post_init__(self):
        # freeze the payload so events are genuinely immutable
        object.__setattr__(self, "data", MappingProxyType(dict(self.data)))

class SeqSource:
    """Thread-safe monotonic sequence source. One instance shared across all agents in a run
    yields globally-ordered seq numbers."""
    def __init__(self) -> None:
        self._counter = itertools.count()
        self._lock = threading.Lock()
    def __call__(self) -> int:
        with self._lock:
            return next(self._counter)
