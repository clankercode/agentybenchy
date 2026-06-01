"""A tiny, built-in demo benchmark for exercising the runner + Textual TUI with the fake adapter.

It has NO image attachments, so it needs only `tmux` (for the fake agent's session) — no API keys,
no network, no cost. The fake adapter answers deterministically from `fake_plan()` below.

Launch the live TUI (in a real terminal):

    just demo
    # or explicitly:
    .venv/bin/aby run agentybenchy.demo:build --agent fake \
        --fake-plan "$(.venv/bin/python -c 'import agentybenchy.demo as d, json; print(json.dumps(d.fake_plan()))')"

Add `--plain` to use the plain line sink instead of the TUI, or `--skip-acceptance` to skip the
adapter acceptance probe (faster; not for trusted runs).
"""
from __future__ import annotations
from .models import Item, AnswerSchema, ItemResult

# (question id, expected-correct letter)
_KEY: list[tuple[str, str]] = [
    ("q1", "C"), ("q2", "A"), ("q3", "D"), ("q4", "B"), ("q5", "F"), ("q6", "E"),
]
_LETTERS: tuple[str, ...] = ("A", "B", "C", "D", "E", "F")

# What the fake "agent" will answer: mostly right, two deliberate misses (q3, q6) so the
# summary shows a non-trivial 4/6 and the TUI has both correct and incorrect rows.
_FAKE: dict[str, str] = {"q1": "C", "q2": "A", "q3": "B", "q4": "B", "q5": "F", "q6": "A"}


class DemoBenchmark:
    name = "demo"
    batching = "session"

    def items(self) -> list[Item]:
        return [
            Item(id=qid, expected=exp,
                 prompt=f"pick the option (A-F) that completes pattern {qid}")
            for qid, exp in _KEY
        ]

    def schema(self) -> AnswerSchema:
        return AnswerSchema(allowed_ids=tuple(qid for qid, _ in _KEY), allowed_answers=_LETTERS)

    def render_kickoff(self, opts) -> str:
        extra = (opts or {}).get("extra_instructions", "")
        base = (
            "You are taking a short multiple-choice pattern test. When ready for the first question, "
            "run `touch ready`. For each question, append one line to answers.jsonl like "
            '{"id":"<id>","answer":"<letter A-F>"} then `touch turns/<id>`.'
        )
        return base + (("\n" + extra) if extra else "")

    def render_question(self, item: Item) -> str:
        # single line on purpose: the fake adapter reads stdin line-by-line, so a multi-line
        # prompt would be processed as two messages. Real adapters don't care.
        return (f"Question {item.id}: {item.prompt} (options {', '.join(_LETTERS)}). "
                f"Append your answer to answers.jsonl then touch turns/{item.id}.")

    def grade(self, answers: dict, items: list[Item]) -> list[ItemResult]:
        return [
            ItemResult(id=i.id, answer=answers.get(i.id), correct=(answers.get(i.id) == i.expected))
            for i in items
        ]

    def summarize(self, results: list[ItemResult]) -> dict:
        return {"correct": sum(1 for r in results if r.correct), "total": len(results)}


def fake_plan() -> list[dict]:
    """Plan for the fake adapter so it 'answers' this benchmark deterministically."""
    return [{"id": qid, "answer": _FAKE[qid]} for qid, _ in _KEY]


def build() -> DemoBenchmark:
    return DemoBenchmark()
