from __future__ import annotations
import json
from pathlib import Path

def read_answers(path: Path) -> dict[str, str]:
    """Parse an append-only answers.jsonl. Last valid line per id wins.
    Malformed/blank lines are ignored (the verifier reports them separately)."""
    result: dict[str, str] = {}
    if not Path(path).exists():
        return result
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "id" in obj and "answer" in obj:
            result[str(obj["id"])] = str(obj["answer"])
    return result
