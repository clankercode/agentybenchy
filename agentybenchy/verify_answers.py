from __future__ import annotations
import json, sys
from dataclasses import dataclass, field
from pathlib import Path

@dataclass
class VerifyReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)

def verify(answers_path: Path, schema: dict) -> VerifyReport:
    allowed_ids = set(schema["allowed_ids"])
    allowed_answers = set(schema["allowed_answers"])
    errors: list[str] = []
    seen: dict[str, int] = {}
    last: dict[str, str] = {}

    if not Path(answers_path).exists():
        return VerifyReport(ok=False, errors=[f"answers file not found: {answers_path}"],
                            missing=sorted(allowed_ids))

    for n, line in enumerate(Path(answers_path).read_text().splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            errors.append(f"line {n}: not valid JSON")
            continue
        if not isinstance(obj, dict) or "id" not in obj or "answer" not in obj:
            errors.append(f"line {n}: missing required keys id/answer")
            continue
        cid, ans = str(obj["id"]), str(obj["answer"])
        if cid not in allowed_ids:
            errors.append(f"line {n}: unknown id {cid!r}")
        if "*" not in allowed_answers and ans not in allowed_answers:
            errors.append(f"line {n}: answer {ans!r} not in allowed set")
        seen[cid] = seen.get(cid, 0) + 1
        last[cid] = ans

    duplicates = sorted(cid for cid, c in seen.items() if c > 1)
    answered = set(last.keys())
    missing = sorted(allowed_ids - answered)
    ok = not errors and not missing
    return VerifyReport(ok=ok, errors=errors, missing=missing, duplicates=duplicates)

def main(argv: list[str] | None = None) -> int:
    schema = json.loads(Path("schema.json").read_text())
    report = verify(Path("answers.jsonl"), schema)
    if report.duplicates:
        print(f"info: corrected ids (duplicates, last wins): {', '.join(report.duplicates)}")
    if report.missing:
        print(f"missing answers for ids: {', '.join(report.missing)}")
    for e in report.errors:
        print(f"error: {e}")
    print("OK" if report.ok else "FAILED")
    return 0 if report.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
