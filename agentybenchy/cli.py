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

def _cmd_check_adapter(args) -> int:
    import tempfile
    from .capabilities import requires_images, run_acceptance
    from .adapters.claude import ClaudeAdapter
    from .adapters.codex import CodexAdapter
    from .adapters.fake import FakeAdapter
    adapter = {"claude": ClaudeAdapter, "codex": CodexAdapter,
               "fake": lambda: FakeAdapter(plan=[])}[args.agent]()
    print(f"adapter: {adapter.name}  version: {adapter.version()}  caps: {sorted(adapter.capabilities())}")
    ok = True
    try:
        requires_images(adapter); print("declared images capability: OK")
    except RuntimeError as e:
        ok = False; print(f"declared images capability: MISSING ({e})")
    with tempfile.TemporaryDirectory() as d:
        results = run_acceptance(adapter, base_dir=d, mode=args.mode)
    for name, passed in results.items():
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}")
        ok = ok and passed
    print("OVERALL:", "PASS" if ok else "FAIL")
    return 0 if ok else 1

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aby")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", help="validate a run's answers.jsonl against its schema.json")
    v.add_argument("work_dir", help="path to a work/ dir (contains schema.json + answers.jsonl)")
    v.set_defaults(func=_cmd_verify)

    r = sub.add_parser("report", help="aggregate result.json files under a runs dir into markdown")
    r.add_argument("runs_dir", help="path to a runs/ base dir")
    r.set_defaults(func=_cmd_report)

    c = sub.add_parser("check-adapter", help="run live acceptance + capability checks for an agent")
    c.add_argument("agent", choices=["claude", "codex", "fake"])
    c.add_argument("--mode", choices=["session", "per-item"], default="session",
                   help="which mode's sentinels the acceptance probe should require")
    c.set_defaults(func=_cmd_check_adapter)

    rn = sub.add_parser("run", help="run a benchmark against one or more agents")
    rn.add_argument("benchmark", help="benchmark factory as module:attr (zero-arg, returns Benchmark)")
    rn.add_argument("--agent", action="append", required=True, choices=["claude","codex","fake"])
    rn.add_argument("--mode", choices=["session","per-item"], default=None)
    rn.add_argument("--final-review", action="store_true")
    rn.add_argument("--extra-instructions", default="", metavar="FILE",
                    help="path to a file whose CONTENTS are appended to the kickoff prompt")
    rn.add_argument("--keep-attachments", action="store_true",
                    help="DEPRECATED alias for --attachments keep")
    rn.add_argument("--attachments", choices=["symlink", "keep", "delete"], default="symlink",
                    help="post-run handling of work-dir image attachments: symlink (default; MOVE to "
                         "<ts>/images and leave a symlink), keep (leave real copies), delete (rmtree)")
    rn.add_argument("--parallel", type=int, default=2, metavar="N",
                    help="run N codex instances in parallel over the item set (1<=N<=4; default 2). "
                         "N=1 is the single-session path; N>=2 uses the self-healing work-queue runner")
    rn.add_argument("--item-retries", type=int, default=5, metavar="N",
                    help="per-ITEM retry budget across workers before an item is recorded as a failure "
                         "(parallel runs only; default 5)")
    rn.add_argument("--runs-base", default="runs")
    rn.add_argument("--timestamp", default="")
    rn.add_argument("--reminder-interval", type=float, default=180.0)
    rn.add_argument("--max-reminders", type=int, default=5)
    rn.add_argument("--reset-between-items", action="store_true",
                    help="session-isolated mode: inject the adapter's reset_command (e.g. codex "
                         "/clear) between items so each question gets a clean context (default OFF)")
    rn.add_argument("--fake-plan", default="[]", help="JSON plan for the fake adapter")
    rn.add_argument("--runs", type=int, default=1,
                    help="repeat each agent N times (for variance); reported as separate rows")
    rn.add_argument("--plain", action="store_true",
                    help="force the plain line sink instead of the Textual TUI")
    rn.add_argument("--skip-acceptance", action="store_true",
                    help="bypass mandatory adapter acceptance checks; records a skipped gate")
    rn.set_defaults(func=_cmd_run)
    return p

def _load_benchmark(spec: str):
    import importlib
    mod_name, _, attr = spec.partition(":")
    if not attr:
        raise SystemExit("benchmark must be module:attr")
    factory = getattr(importlib.import_module(mod_name), attr)
    return factory()

def _make_adapter(name: str, fake_plan: str, mode: str = "session"):
    from .adapters.claude import ClaudeAdapter
    from .adapters.codex import CodexAdapter
    from .adapters.fake import FakeAdapter
    if name == "claude": return ClaudeAdapter()
    if name == "codex": return CodexAdapter()
    if name == "fake":
        import json as _json
        return FakeAdapter(plan=_json.loads(fake_plan), mode=mode)   # fake must match run mode
    raise SystemExit(f"unknown agent {name}")

def _read_extra_instructions(path_or_empty: str) -> str:
    # spec: --extra-instructions FILE -> append the FILE CONTENTS (not the path) to the prompt
    if not path_or_empty:
        return ""
    return Path(path_or_empty).read_text()

def _build_opts(args, mode, ts, extra_instructions, acceptance=None):
    from .runner import RunOptions
    # Back-compat: the legacy --keep-attachments flag maps to --attachments keep.
    attachments = "keep" if args.keep_attachments else getattr(args, "attachments", "symlink")
    parallel = max(1, min(4, int(getattr(args, "parallel", 2))))
    return RunOptions(mode=mode, final_review=args.final_review,
                      extra_instructions=extra_instructions,
                      keep_attachments=args.keep_attachments,
                      attachments=attachments,
                      parallel=parallel,
                      item_retries=int(getattr(args, "item_retries", 5)),
                      runs_base=Path(args.runs_base), timestamp=ts,
                      reminder_interval=args.reminder_interval, max_reminders=args.max_reminders,
                      reset_between_items=getattr(args, "reset_between_items", False),
                      acceptance=acceptance)

def _adapter_acceptance(args, adapters, mode: str) -> dict[str, dict]:
    import sys
    import tempfile
    from .capabilities import run_acceptance
    if args.skip_acceptance:
        print(
            "WARNING: --skip-acceptance bypasses mandatory adapter acceptance checks; "
            "do not use for scored/trusted runs.",
            file=sys.stderr,
        )
        return {name: {"status": "skipped"} for name, _adapter in adapters}
    results = {}
    for name, adapter in adapters:
        with tempfile.TemporaryDirectory() as d:
            results[name] = run_acceptance(adapter, base_dir=Path(d), mode=mode)
    return results

def _use_tui(args) -> bool:
    import sys
    if args.plain or args.runs > 1 or not sys.stdout.isatty():
        return False                  # multi-run uses the plain+aggregate path (TUI shows one run)
    try:
        import textual  # noqa: F401
        from .tui.app import AbyApp  # noqa: F401
        return True
    except Exception:
        return False

def _cmd_run(args) -> int:
    import datetime
    from .runner import run
    from .observers import PlainSink
    from .report import aggregate, render_markdown
    bench = _load_benchmark(args.benchmark)
    mode = args.mode or getattr(bench, "batching", "session")
    ts = args.timestamp or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    extra = _read_extra_instructions(args.extra_instructions)
    adapters = [(name, _make_adapter(name, args.fake_plan, mode)) for name in args.agent]
    acceptance_by_agent = _adapter_acceptance(args, adapters, mode)

    if _use_tui(args):
        from .tui.app import AbyApp
        opts = _build_opts(args, mode, ts, extra)
        opts_by_agent = {
            name: _build_opts(args, mode, ts, extra, acceptance_by_agent[name])
            for name, _adapter in adapters
        }
        results = AbyApp(bench, adapters, opts, opts_by_agent=opts_by_agent).run_blocking()
    else:
        sink = PlainSink()
        results = []
        for run_idx in range(args.runs):
            # distinct timestamp per run so run dirs never collide (agent dir already separates agents)
            run_ts = ts if args.runs == 1 else f"{ts}-r{run_idx + 1}"
            for _name, adapter in adapters:
                opts = _build_opts(args, mode, run_ts, extra, acceptance_by_agent[_name])
                try:
                    results.append(run(bench, adapter, opts, observer=sink))
                except Exception as e:
                    # run() already emitted an `error` event via the sink; don't let one agent's
                    # failure abort the rest of a multi-agent / multi-run command.
                    print(f"run failed for {_name}: {e}")
                    results.append(None)

    results = [r for r in results if r is not None]   # drop failed (None) results before reporting
    print(render_markdown(aggregate(results)))
    return 0

def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)

if __name__ == "__main__":
    raise SystemExit(main())
