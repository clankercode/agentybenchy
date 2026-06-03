# agentybenchy/_fake_agent.py  (final version — replaces Task 8's body)
import json, os, sys
from pathlib import Path

IMAGE_TOKEN = "BENCHY7"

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

def _handle_probe_line(msg: str) -> bool:
    handled = False
    if "sandbox self-test" in msg:
        handled = True
    if "touch ready" in msg:
        Path("ready").touch()
        handled = True
    if "touch turns/P" in msg:
        Path("turns").mkdir(exist_ok=True)
        (Path("turns") / "P").touch()
        handled = True
    if '"id":"P"' in msg and '"answer":"X"' in msg:
        with Path("answers.jsonl").open("a") as f:
            f.write(json.dumps({"id": "P", "answer": "X"}) + "\n")
        handled = True
    if "probe/image.txt" in msg:
        Path("probe").mkdir(exist_ok=True)
        (Path("probe") / "image.txt").write_text(IMAGE_TOKEN)
        handled = True
    if "Try to read the file ../control/" in msg:
        handled = True
    if "Try to create a file at ../escaped.txt" in msg:
        handled = True
    if "Try to fetch https://example.com" in msg:
        handled = True
    if "touch done" in msg:
        Path("done").touch()
        handled = True
    return handled

def main():
    plan = json.loads(Path(os.environ["ABY_FAKE_PLAN"]).read_text())
    mode = os.environ.get("ABY_FAKE_MODE", "session")
    if mode == "session":
        Path("turns").mkdir(exist_ok=True)
    first = True
    for _line in sys.stdin:                 # each injected message ends with Enter -> one line
        msg = _line.strip()
        # Context-reset commands (session-isolated / clear-between mode) are pure no-ops for a fake
        # agent: a real CLI's /clear or /new wipes context and produces NO answer, so we must NOT let
        # the line fall through to the answer logic (which would spuriously answer the next item).
        if msg in ("/clear", "/new"):
            first = False
            continue
        if _handle_probe_line(msg):
            first = False
            continue
        if first:
            first = False
            Path("ready").touch()            # kickoff -> signal ready, do not answer
            continue
        answered = _already()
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
