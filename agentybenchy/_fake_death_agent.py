# agentybenchy/_fake_death_agent.py
"""A fake codex-like agent for the parallel runner's exactly-once / self-heal tests.

Driven over tmux exactly like `_fake_agent.py`, but scriptable to "die": for any item id listed in
``ABY_DIE_IDS`` it writes a PARTIAL answer line (the answer, no sentinel) and then EXITS the process on
that item's FIRST attempt — so the tmux session falls to a shell (the supervisor's death signal) with a
committed-looking-but-uncommitted partial line on disk. The re-queued attempt (a fresh process, possibly
a different worker) finds the per-id `died-<id>` marker already present and instead completes normally
(answer + `touch turns/<id>`), so the item commits exactly once.

Cross-attempt/cross-worker coordination is a single atomic O_CREAT|O_EXCL marker per id under
``ABY_DEATH_DIR`` — no locks, fully deterministic.
"""
import json
import os
import sys
from pathlib import Path


def _claim_first_attempt(death_dir: Path, item_id: str) -> bool:
    """Atomically claim the FIRST attempt for item_id. Returns True exactly once across all processes
    (the attempt that should die); False for every later (re-queued) attempt."""
    death_dir.mkdir(parents=True, exist_ok=True)
    marker = death_dir / f"died-{item_id}"
    try:
        fd = os.open(str(marker), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def _write_answer(item_id: str, answer: str) -> None:
    with Path("answers.jsonl").open("a") as f:
        f.write(json.dumps({"id": item_id, "answer": answer}) + "\n")


def main():
    plan = json.loads(Path(os.environ["ABY_FAKE_PLAN"]).read_text())
    death_dir = Path(os.environ["ABY_DEATH_DIR"])
    die_ids = set(x for x in os.environ.get("ABY_DIE_IDS", "").split(",") if x)
    # "partial" (default): die BEFORE the sentinel (uncommitted partial -> must re-queue). "committed":
    # die AFTER answer+sentinel (a real commit-then-crash -> must be honored exactly once, NOT re-queued).
    die_when = os.environ.get("ABY_DIE_WHEN", "partial")
    Path("turns").mkdir(exist_ok=True)
    plan_by_id = {e["id"]: e for e in plan}
    for _line in sys.stdin:
        msg = _line.strip()
        if not msg or msg in ("/clear", "/new"):
            continue                       # ignore blanks + context resets (no spurious answer)
        # Kickoff: the message that asks the agent to `touch ready`. Signal readiness, do NOT answer.
        if "touch ready" in msg or "ready then" in msg:
            Path("ready").touch()
            continue
        # Answer ONLY the item this message NAMES (like a real CLI answering the asked question). A
        # message that names no plan id is a reminder/other -> ignore (the agent re-answers nothing).
        nxt = next((e for e in plan_by_id.values()
                    if f'Q{e["id"]}' in msg or f'question {e["id"]}'.lower() in msg.lower()), None)
        if nxt is None:
            continue
        item_id, answer = nxt["id"], nxt["answer"]
        if item_id in die_ids and _claim_first_attempt(death_dir, item_id):
            _write_answer(item_id, answer)
            if die_when == "committed":
                (Path("turns") / item_id).touch()     # COMMIT (answer + sentinel) ...
            sys.stdout.flush()
            os._exit(0)                               # ... then DIE so the pane falls to a shell.
        # Normal completion: answer THEN sentinel (the commit unit of truth).
        _write_answer(item_id, answer)
        (Path("turns") / item_id).touch()


if __name__ == "__main__":
    raise SystemExit(main())
