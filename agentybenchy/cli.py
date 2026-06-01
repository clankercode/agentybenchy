# agentybenchy/cli.py
from __future__ import annotations
import argparse, json
from pathlib import Path
from .verify_answers import verify

def _cmd_verify(args) -> int:
    work = Path(args.work_dir)
    schema = json.loads((work / "schema.json").read_text())
    report = verify(work / "answers.jsonl", schema)
    if report.duplicates:
        print(f"info: corrected ids: {', '.join(report.duplicates)}")
    if report.missing:
        print(f"missing answers for ids: {', '.join(report.missing)}")
    for e in report.errors:
        print(f"error: {e}")
    print("OK" if report.ok else "FAILED")
    return 0 if report.ok else 1

def _cmd_report(args) -> int:
    # Aggregate result.json files found under a runs dir into a markdown table.
    from .report import Report, render_markdown
    rows = []
    for result_file in sorted(Path(args.runs_dir).glob("*/*/*/control/result.json")):
        data = json.loads(result_file.read_text())
        # path: <runs>/<benchmark>/<agent>/<ts>/control/result.json
        parts = result_file.parts
        benchmark, agent = parts[-5], parts[-4]
        s = data.get("summary", {})
        rows.append({
            "agent": agent, "benchmark": benchmark,
            "score": f"{s.get('correct','?')}/{s.get('total','?')}",
            "iq_estimate": s.get("iq_estimate", ""),
            "reminders": "", "failures": "",
        })
    print(render_markdown(Report(rows=rows)))
    return 0

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aby")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", help="validate a run's answers.jsonl against its schema.json")
    v.add_argument("work_dir", help="path to a work/ dir (contains schema.json + answers.jsonl)")
    v.set_defaults(func=_cmd_verify)

    r = sub.add_parser("report", help="aggregate result.json files under a runs dir into markdown")
    r.add_argument("runs_dir", help="path to a runs/ base dir")
    r.set_defaults(func=_cmd_report)

    # `run` and `check-adapter` are added in later tasks.
    return p

def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)

if __name__ == "__main__":
    raise SystemExit(main())
