from __future__ import annotations
from dataclasses import dataclass, field

@dataclass(frozen=True)
class Attachment:
    source: str
    rel: str

@dataclass(frozen=True)
class Item:
    id: str
    prompt: str
    attachments: tuple[Attachment, ...] = ()
    expected: object | None = None

@dataclass(frozen=True)
class AnswerSchema:
    allowed_ids: tuple[str, ...]
    allowed_answers: tuple[str, ...]

@dataclass
class ItemResult:
    id: str
    answer: str | None
    correct: bool | None
    failed: bool = False

@dataclass
class RunResult:
    benchmark: str
    agent: str
    results: list[ItemResult] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
