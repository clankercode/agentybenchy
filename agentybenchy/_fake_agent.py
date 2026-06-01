# agentybenchy/_fake_agent.py
"""Test-double agent. Runs inside tmux; reads injected messages from stdin and follows the
agentybenchy protocol using a canned plan, so the runner can be exercised end-to-end without an LLM.
Cwd is the agent work root. Plan path is in env ABY_FAKE_PLAN."""
import json, os, sys, time
from pathlib import Path

def main():
    plan = json.loads(Path(os.environ["ABY_FAKE_PLAN"]).read_text())
    answers = Path("answers.jsonl")
    turns = Path("turns"); turns.mkdir(exist_ok=True)
    idx = 0
    first = True
    for line in sys.stdin:          # each injected message ends with Enter -> one line
        if first:
            first = False
            Path("ready").touch()    # kickoff -> signal ready, do not answer
            continue
        if idx < len(plan):
            entry = plan[idx]; idx += 1
            with answers.open("a") as f:
                f.write(json.dumps({"id": entry["id"], "answer": entry["answer"]}) + "\n")
            (turns / entry["id"]).touch()
        else:
            Path("done").touch()     # plan exhausted (e.g. final-review prompt) -> finish
    # stdin closed
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
