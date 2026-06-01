# agentybenchy/state.py
from __future__ import annotations
from dataclasses import dataclass, field, replace
from enum import Enum

class Status(Enum):
    PENDING = "pending"
    SENT = "sent"
    ANSWERED = "answered"
    FAILED = "failed"
    GRADED = "graded"

class Phase(Enum):
    RUNNING = "running"
    FINAL_REVIEW = "final_review"
    DONE = "done"

@dataclass(frozen=True)
class ItemState:
    id: str
    status: Status = Status.PENDING
    answer: str | None = None
    correct: bool | None = None
    reminders: int = 0

@dataclass(frozen=True)
class AgentState:
    name: str
    ready: bool = False
    items: dict = field(default_factory=dict)        # id -> ItemState
    session_id: str | None = None
    summary: dict = field(default_factory=dict)
    phase: Phase = Phase.RUNNING
    finished: bool = False                            # this agent done (success OR error)
    error: str | None = None

@dataclass(frozen=True)
class RunState:
    benchmark: str
    agents: dict = field(default_factory=dict)       # name -> AgentState
    finished: bool = False                            # ALL rostered agents finished
    last_seq: int = -1
    errors: list = field(default_factory=list)

def initial_state(benchmark: str, agent_names: tuple = ()) -> RunState:
    agents = {n: AgentState(name=n) for n in agent_names}
    return RunState(benchmark=benchmark, agents=agents)

def _all_finished(agents: dict) -> bool:
    return bool(agents) and all(a.finished for a in agents.values())

def _with_agent(state: RunState, name: str, agent: AgentState) -> RunState:
    agents = dict(state.agents); agents[name] = agent
    return replace(state, agents=agents, finished=_all_finished(agents))

def _with_item(agent: AgentState, item: ItemState) -> AgentState:
    items = dict(agent.items); items[item.id] = item
    return replace(agent, items=items)

def _get_item(agent: AgentState, item_id: str) -> ItemState:
    return agent.items.get(item_id, ItemState(id=item_id))

def apply(state: RunState, event: "RunEvent") -> RunState:
    """Pure reducer: returns a new RunState; never mutates the input.
    The GLOBAL `finished` flag flips only when EVERY rostered agent is finished — a single agent's
    run_finished/error marks just that agent (so multi-agent runs stay coherent)."""
    s = replace(state, last_seq=max(state.last_seq, event.seq))
    k = event.kind
    if k == "run_started":
        return s
    agent = s.agents.get(event.agent, AgentState(name=event.agent)) if event.agent else None
    if k == "error":
        s = replace(s, errors=[*s.errors, event.data.get("message", "error")])
        if agent is not None:
            agent = replace(agent, finished=True, phase=Phase.DONE,
                            error=event.data.get("message", "error"))
            return _with_agent(s, event.agent, agent)
        return s
    if agent is None:
        return s
    if k == "agent_started":
        pass
    elif k == "ready":
        agent = replace(agent, ready=True)
    elif k == "question_sent":
        agent = _with_item(agent, replace(_get_item(agent, event.item_id), status=Status.SENT))
    elif k == "reminder_sent":
        it = _get_item(agent, event.item_id)
        agent = _with_item(agent, replace(it, reminders=event.data.get("n", it.reminders + 1)))
    elif k == "answer_received":
        it = _get_item(agent, event.item_id)
        agent = _with_item(agent, replace(it, status=Status.ANSWERED, answer=event.data.get("answer")))
    elif k == "question_failed":
        agent = _with_item(agent, replace(_get_item(agent, event.item_id), status=Status.FAILED))
    elif k == "final_review_started":
        agent = replace(agent, phase=Phase.FINAL_REVIEW)
    elif k == "agent_finished":
        agent = replace(agent, session_id=event.data.get("session_id"))
    elif k == "graded":
        it = _get_item(agent, event.item_id)
        agent = _with_item(agent, replace(it, status=Status.GRADED, correct=event.data.get("correct")))
    elif k == "run_finished":
        agent = replace(agent, summary=event.data.get("summary", agent.summary),
                        finished=True, phase=Phase.DONE)
    return _with_agent(s, event.agent, agent)
