# agentybenchy/rundir.py
from __future__ import annotations
import json, shutil
from dataclasses import dataclass
from pathlib import Path
from .models import Item, AnswerSchema

@dataclass(frozen=True)
class WorkPaths:
    root: Path
    @property
    def attachments(self) -> Path: return self.root / "attachments"
    @property
    def answers(self) -> Path: return self.root / "answers.jsonl"
    @property
    def schema(self) -> Path: return self.root / "schema.json"
    @property
    def verifier(self) -> Path: return self.root / "verify-answers.py"
    @property
    def ready(self) -> Path: return self.root / "ready"
    @property
    def done(self) -> Path: return self.root / "done"
    @property
    def turns(self) -> Path: return self.root / "turns"
    def turn(self, item_id: str) -> Path: return self.turns / item_id

@dataclass(frozen=True)
class RunPaths:
    root: Path
    @property
    def control(self) -> Path: return self.root / "control"
    @property
    def work(self) -> Path: return self.root / "work"
    @property
    def task_json(self) -> Path: return self.control / "task.json"
    @property
    def prompt(self) -> Path: return self.control / "prompt.txt"
    @property
    def meta(self) -> Path: return self.control / "meta.json"
    @property
    def result(self) -> Path: return self.control / "result.json"
    @property
    def transcript(self) -> Path: return self.control / "transcript"
    @property
    def pane(self) -> Path: return self.transcript / "pane.txt"
    @property
    def session_jsonl(self) -> Path: return self.transcript / "session.jsonl"
    @property
    def merged_answers(self) -> Path:
        # Canonical committed-only merge: the grading + integrity input (parallel runs build it from
        # each worker's committed lines; --parallel 1 places a copy/symlink here for a uniform contract).
        return self.control / "answers.merged.jsonl"
    @property
    def images(self) -> Path:
        # Durable, control-side store for moved work-dir attachments under the `symlink` policy.
        # Layout: <ts>/images/<item>/<rel>. Shared across workers in a parallel run.
        return self.root / "images"
    @property
    def workers(self) -> Path: return self.root / "workers"
    def worker_paths(self, worker_k: int) -> WorkerPaths:
        return WorkerPaths(root=self.workers / str(worker_k))
    def work_paths(self, item_id: str | None = None) -> WorkPaths:
        root = self.work if item_id is None else self.work / "items" / item_id
        return WorkPaths(root=root)

@dataclass(frozen=True)
class WorkerPaths:
    """Per-worker directory in a parallel run: its own work dir, isolated CODEX_HOME, and a state.json
    the TUI reads. The tmux session and CODEX_HOME are bound to this worker via the adapter_factory."""
    root: Path
    @property
    def work(self) -> WorkPaths: return WorkPaths(root=self.root / "work")
    @property
    def codex_home(self) -> Path: return self.root / "codex_home"
    @property
    def state(self) -> Path: return self.root / "state.json"

def create_run(base: Path, benchmark: str, agent: str, timestamp: str) -> RunPaths:
    root = Path(base) / benchmark / agent / timestamp
    rp = RunPaths(root=root)
    rp.control.mkdir(parents=True, exist_ok=True)
    rp.work.mkdir(parents=True, exist_ok=True)
    rp.transcript.mkdir(parents=True, exist_ok=True)
    return rp

def stage_attachments(work: WorkPaths, items: list[Item]) -> None:
    work.attachments.mkdir(parents=True, exist_ok=True)
    work_root = work.root.resolve()
    for item in items:
        for att in item.attachments:
            src = Path(att.source)
            if not src.exists():
                raise FileNotFoundError(f"attachment source missing: {src}")
            rel = Path(att.rel)
            if rel.is_absolute():
                raise ValueError(f"attachment path must be relative: {att.rel!r}")
            dst = (work.root / rel).resolve()
            try:
                dst.relative_to(work_root)
            except ValueError as e:
                raise ValueError(f"attachment path escapes work root: {att.rel!r}") from e
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)

# Verifier source shipped into work/ is a thin wrapper that imports nothing private.
_VERIFIER_SRC = '''\
#!/usr/bin/env python3
"""Public answers verifier. Validates ./answers.jsonl against ./schema.json. No answer key here."""
import json, sys
from pathlib import Path

def main():
    schema = json.loads(Path("schema.json").read_text())
    allowed_ids = set(schema["allowed_ids"]); allowed_answers = set(schema["allowed_answers"])
    errors, seen, last = [], {}, {}
    p = Path("answers.jsonl")
    if not p.exists():
        print("error: answers.jsonl not found"); print("FAILED"); return 1
    for n, line in enumerate(p.read_text().splitlines(), 1):
        line = line.strip()
        if not line: continue
        try: obj = json.loads(line)
        except json.JSONDecodeError: errors.append(f"line {n}: not valid JSON"); continue
        if not isinstance(obj, dict) or "id" not in obj or "answer" not in obj:
            errors.append(f"line {n}: missing id/answer"); continue
        cid, ans = str(obj["id"]), str(obj["answer"])
        if cid not in allowed_ids: errors.append(f"line {n}: unknown id {cid!r}")
        if "*" not in allowed_answers and ans not in allowed_answers: errors.append(f"line {n}: bad answer {ans!r}")
        seen[cid] = seen.get(cid, 0) + 1; last[cid] = ans
    dups = sorted(c for c,k in seen.items() if k > 1)
    missing = sorted(allowed_ids - set(last))
    if dups: print(f"info: corrected ids: {', '.join(dups)}")
    if missing: print(f"missing answers for ids: {', '.join(missing)}")
    for e in errors: print(f"error: {e}")
    ok = not errors and not missing
    print("OK" if ok else "FAILED")
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
'''

def write_public_artifacts(work: WorkPaths, schema: AnswerSchema) -> None:
    work.root.mkdir(parents=True, exist_ok=True)
    work.schema.write_text(json.dumps(
        {"allowed_ids": list(schema.allowed_ids), "allowed_answers": list(schema.allowed_answers)}
    ))
    work.verifier.write_text(_VERIFIER_SRC)
    work.verifier.chmod(0o755)

def write_task_json(rp: RunPaths, items: list[Item], extra_instructions: str = "") -> None:
    payload = {
        "extra_instructions": extra_instructions,
        "items": [
            {"id": i.id, "prompt": i.prompt,
             "attachments": [a.rel for a in i.attachments],
             "expected": i.expected}
            for i in items
        ],
    }
    rp.task_json.write_text(json.dumps(payload, indent=2))
