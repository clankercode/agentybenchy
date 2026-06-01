# agentybenchy/grading.py
from __future__ import annotations
from .models import Item, ItemResult

def score_exact(items: list[Item], answers: dict[str, str]) -> list[ItemResult]:
    """Mark each item correct iff the agent's answer exactly equals item.expected.
    A missing answer is failed=True, correct=False."""
    out: list[ItemResult] = []
    for item in items:
        got = answers.get(item.id)
        if got is None:
            out.append(ItemResult(id=item.id, answer=None, correct=False, failed=True))
        else:
            out.append(ItemResult(id=item.id, answer=got, correct=(got == item.expected)))
    return out
