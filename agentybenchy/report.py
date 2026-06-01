# agentybenchy/report.py
from __future__ import annotations
from dataclasses import dataclass, field
from .models import RunResult

@dataclass
class Report:
    rows: list[dict] = field(default_factory=list)

def aggregate(results: list[RunResult]) -> Report:
    rows = []
    for r in results:
        total = r.summary.get("total", len(r.results))
        correct = r.summary.get("correct", sum(1 for x in r.results if x.correct))
        reminders = sum((r.meta.get("reminders") or {}).values()) if r.meta.get("reminders") else 0
        failures = len(r.meta.get("failures") or [])
        rows.append({
            "agent": r.agent,
            "benchmark": r.benchmark,
            "score": f"{correct}/{total}",
            "iq_estimate": r.summary.get("iq_estimate", ""),
            "reminders": reminders,
            "failures": failures,
        })
    return Report(rows=rows)

def render_markdown(report: Report) -> str:
    cols = ["agent", "benchmark", "score", "iq_estimate", "reminders", "failures"]
    head = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    lines = [head, sep]
    for row in report.rows:
        lines.append("| " + " | ".join(str(row.get(c, "")) for c in cols) + " |")
    return "\n".join(lines) + "\n"
