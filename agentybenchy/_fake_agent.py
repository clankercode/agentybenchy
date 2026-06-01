# agentybenchy/_fake_agent.py  (final version — replaces Task 8's body)
import json, os, sys
from pathlib import Path

def _already() -> set:
    p = Path("answers.jsonl")
    if not p.exists(): return set()
    out = set()
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line: continue
        try: out.add(str(json.loads(line)["id"]))
        except Exception: pass
    return out

def main():
    plan = json.loads(Path(os.environ["ABY_FAKE_PLAN"]).read_text())
    mode = os.environ.get("ABY_FAKE_MODE", "session")
    if mode == "session":
        Path("turns").mkdir(exist_ok=True)
    first = True
    for _line in sys.stdin:                 # each injected message ends with Enter -> one line
        if first:
            first = False
            Path("ready").touch()            # kickoff -> signal ready, do not answer
            continue
        answered = _already()
        msg = _line.strip()
        # prefer the plan entry whose id is named in this message; else first unanswered
        nxt = (next((e for e in plan if f'Q{e["id"]}' in msg or e["id"] in msg), None)
               or next((e for e in plan if e["id"] not in answered), None))
        if nxt is None:
            Path("done").touch()             # plan exhausted (e.g. final-review prompt) -> finish
            continue
        with Path("answers.jsonl").open("a") as f:
            f.write(json.dumps({"id": nxt["id"], "answer": nxt["answer"]}) + "\n")
        if mode == "per-item":
            Path("done").touch()             # per-item completion signal
        else:
            (Path("turns") / nxt["id"]).touch()

if __name__ == "__main__":
    raise SystemExit(main())
