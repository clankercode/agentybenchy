# agentybenchy/runner.py
from __future__ import annotations
import json, time
from dataclasses import dataclass, field
from pathlib import Path
from .models import RunResult, AnswerSchema
from .answers import read_answers
from .events import RunEvent
from .observers import NullObserver
from .rundir import (create_run, stage_attachments, write_public_artifacts, write_task_json,
                     RunPaths, WorkPaths)
from .verify_answers import verify
from . import tmux

@dataclass
class RunOptions:
    mode: str = "session"
    final_review: bool = False
    extra_instructions: str = ""
    keep_attachments: bool = False
    runs_base: Path = Path("runs")
    timestamp: str = ""
    reminder_interval: float = 180.0
    max_reminders: int = 5
    ready_timeout: float = 120.0
    final_review_timeout: float = 600.0
    acceptance: dict | None = None
    # OPT-IN session-isolation: in session mode, inject the adapter's reset_command() BETWEEN items so
    # each question is answered with a clean context (cross-item + cross-modality isolation for the
    # dissociation pilot). Default OFF -> existing benches (iq, gears) are byte-for-byte unaffected.
    reset_between_items: bool = False
    reset_settle: float = 1.0   # seconds to let the reset settle before the next question is injected
    # POST-RUN attachment handling (Phase D). "symlink" (default): MOVE each work-dir attachment to the
    # durable control-side store <ts>/images/<item>/<rel> then leave a symlink at the work-dir path.
    # "keep": leave the real work-dir copies (the old --keep-attachments). "delete": rmtree (old default).
    attachments: str = "symlink"
    # PARALLEL work-queue runner (Phase A). parallel>=2 -> the supervisor path (parallel.run_parallel);
    # parallel==1 -> the existing single-session path UNCHANGED. item_retries is the per-ITEM retry budget.
    parallel: int = 2
    item_retries: int = 5
    # Per-attempt deadline for a parallel item to COMMIT (sentinel + answer). No commit within this
    # bound is treated as worker death -> re-queue + relaunch (so a hung codex never wedges a worker for
    # the 24h hard timeout). Only used on the parallel path.
    item_turn_timeout: float = 1800.0

def _clock():
    return time.monotonic, time.sleep

def _session_name(rp: RunPaths) -> str:
    return "aby-" + str(rp.root).replace("/", "-").strip("-")[-50:]

_REQUIRED_ACCEPTANCE = (
    "no_control_read",
    "no_outside_write",
    "no_network",
    "can_append_and_sentinel",
)

def _has_image_attachments(items) -> bool:
    return any(i.attachments for i in items)

def _schema_payload(schema: AnswerSchema) -> dict:
    return {"allowed_ids": list(schema.allowed_ids), "allowed_answers": list(schema.allowed_answers)}

def _required_acceptance_checks(has_image_attachments: bool) -> list[str]:
    required = list(_REQUIRED_ACCEPTANCE)
    if has_image_attachments:
        required.append("image_understanding")
    return required

def _enforce_acceptance_gate(acceptance: dict, has_image_attachments: bool, emit) -> None:
    status = acceptance.get("status")
    required = _required_acceptance_checks(has_image_attachments)
    if status in {"not-run", "skipped"}:
        emit("acceptance_gate", status=status, required=required)
        return
    failed = [name for name in required if acceptance.get(name) is not True]
    passed = not failed
    emit("acceptance_gate",
         status="pass" if passed else "fail",
         required=required, failed=failed)
    if failed:
        raise RuntimeError(
            "acceptance gate failed for required checks: " + ", ".join(failed))

def _verification_summary(report) -> dict:
    return {
        "ok": report.ok,
        "errors": list(report.errors),
        "duplicates": list(report.duplicates),
        "missing": list(report.missing),
    }

class _Emitter:
    """Builds events from a SHARED seq source (so multi-agent runs share one monotonic order) and
    stamps a timestamp. The runner's ONLY output channel."""
    def __init__(self, observer, agent: str, seq_source):
        self._obs = observer; self._agent = agent; self._seq = seq_source
    def __call__(self, kind: str, item_id: str | None = None, **data):
        ev = RunEvent(seq=self._seq(), kind=kind, agent=self._agent,
                      item_id=item_id, ts=time.time(), data=data)
        self._obs.on_event(ev)

def run(benchmark, adapter, opts: RunOptions, observer=None, seq_source=None) -> RunResult:
    from .completion import wait_for_file, wait_for_turn
    from .capabilities import requires_images
    from .events import SeqSource
    observer = observer or NullObserver()
    emit = _Emitter(observer, adapter.name, seq_source or SeqSource())
    now, sleep = _clock()
    items = benchmark.items()
    has_image_attachments = _has_image_attachments(items)
    if has_image_attachments:
        requires_images(adapter)
    if opts.parallel >= 2 and opts.mode == "session":
        # The parallel work-queue runner is a SESSION-mode concept: one codex instance per worker, /clear
        # between items, commit on the turns/<id> sentinel. Per-item mode signals completion via `done`
        # (no turns/ dir), so it must NEVER take this path — it stays on _run_per_item regardless of N.
        # The supervisor owns its own run dir, merge, grading, meta, and attachment policy; `adapter` is
        # the template and parallel builds one adapter PER WORKER (own session + CODEX_HOME).
        from .parallel import run_parallel
        return run_parallel(benchmark, adapter, opts, observer=observer,
                            seq_source=seq_source, emit=emit, now=now, sleep=sleep)
    rp = create_run(opts.runs_base, benchmark.name, adapter.name, opts.timestamp)
    write_task_json(rp, items, extra_instructions=opts.extra_instructions)
    acceptance = dict(opts.acceptance) if opts.acceptance is not None else {"status": "not-run"}
    meta = {
        "benchmark": benchmark.name, "agent": adapter.name, "mode": opts.mode,
        "final_review": opts.final_review, "timestamp": opts.timestamp,
        "extra_instructions": opts.extra_instructions,
        "adapter_version": adapter.version(), "argv": None, "session_id": None,
        "session_ids": [],            # per-item mode launches a session per item — keep them all
        "tmux_session": None, "reminders": {}, "failures": [],
        "capabilities": sorted(adapter.capabilities()),
        "acceptance": acceptance,
    }
    emit("run_started")
    try:
        _enforce_acceptance_gate(acceptance, has_image_attachments, emit)
        emit("agent_started")
        if opts.mode == "session":
            answers = _run_session(benchmark, adapter, opts, rp, items, meta, now, sleep,
                                   wait_for_file, wait_for_turn, emit)
        elif opts.mode == "per-item":
            answers = _run_per_item(benchmark, adapter, opts, rp, items, meta, now, sleep,
                                    wait_for_file, wait_for_turn, emit)
        else:
            raise ValueError(f"unknown mode {opts.mode!r}")
    except Exception as e:   # surface as an event, then re-raise
        emit("error", message=str(e))
        raise
    emit("agent_finished", session_id=meta["session_id"])

    verification = _verify_run_answers(benchmark, opts, rp, answers)
    meta["verification"] = verification
    emit("verification", **verification)
    protocol_issue = bool(verification["errors"])
    if protocol_issue:
        emit("protocol_issue", errors=verification["errors"])

    results = benchmark.grade(answers, items)
    for r in results:
        emit("graded", item_id=r.id, correct=r.correct)
    summary = benchmark.summarize(results)
    rp.result.write_text(json.dumps(
        {"summary": summary,
         "verification": verification,
         "protocol_issue": protocol_issue,
         "results": [{"id": r.id, "answer": r.answer, "correct": r.correct, "failed": r.failed}
                     for r in results]}, indent=2))
    rp.meta.write_text(json.dumps(meta, indent=2))
    emit("run_finished", summary=summary)

    apply_attachment_policy(rp, items, opts)

    return RunResult(benchmark=benchmark.name, agent=adapter.name,
                     results=results, summary=summary, meta=meta)

def _verify_run_answers(benchmark, opts: RunOptions, rp: RunPaths, answers: dict) -> dict:
    schema = _schema_payload(benchmark.schema())
    if opts.mode == "session":
        answers_path = rp.work_paths().answers
    else:
        answers_path = rp.control / "answers.merged.jsonl"
        with answers_path.open("w") as f:
            for item_id, answer in sorted(answers.items()):
                f.write(json.dumps({"id": item_id, "answer": answer}) + "\n")
    report = verify(answers_path, schema)
    return _verification_summary(report)

def _launch(adapter, work_dir: Path, name: str, meta: dict):
    adapter.setup(work_dir)
    argv = adapter.command(work_dir)
    meta["argv"] = argv
    meta["tmux_session"] = name
    tmux.new_session(name, cwd=work_dir, argv=argv, env=adapter.env() or None)

def _await_boot(adapter, name: str, now, sleep, *, timeout: float = 45.0, poll: float = 0.5):
    """Let the agent CLI finish booting before the FIRST inject. Real CLIs show a welcome/onboarding
    screen for several seconds; injecting the kickoff into a not-yet-ready UI leaves it unsubmitted.
    Waits the adapter's `boot_wait`, then until the pane goes quiescent (is_idle) or `timeout`.
    Adapters with boot_wait<=0 (fake/instant) return immediately, so tests stay fast."""
    bw = float(getattr(adapter, "boot_wait", 0.0) or 0.0)
    if bw <= 0:
        return
    sleep(bw)
    start = now()
    while now() - start < timeout:
        try:
            if adapter.is_idle(name):
                return
        except Exception:
            return
        sleep(poll)

def _await_idle(adapter, name: str, now, sleep, *, timeout: float, poll: float = 0.5) -> bool:
    """Poll until the agent's pane is idle (its turn has finished) or `timeout` elapses. Returns True
    if it went idle. Used to gate inter-item operations (reset / next question) so the harness never
    injects mid-turn — a TUI agent like codex rejects `/clear` and stacks un-submitted pastes if it
    is still busy. Adapters whose is_idle is trivially True (fake/instant) return immediately."""
    start = now()
    while now() - start < timeout:
        try:
            if adapter.is_idle(name):
                return True
        except Exception:
            return False
        sleep(poll)
    return False

def _inject(adapter, name: str, text: str, rp: RunPaths):
    """Record every message we send to the agent (control/prompt.txt audit) then inject it."""
    with rp.prompt.open("a") as f:
        f.write(text.rstrip("\n") + "\n---\n")
    adapter.inject(name, text)

def _capture_and_kill(adapter, rp: RunPaths, name: str, meta: dict):
    try:
        pane = tmux.capture_pane(name)
        rp.pane.write_text(pane)
        sid = adapter.session_id(rp.control, pane)
        if sid:
            meta["session_ids"].append(sid)
            if meta["session_id"] is None:
                meta["session_id"] = sid   # first session (per-item keeps the full list above)
    finally:
        if tmux.has_session(name):
            try:
                _inject(adapter, name, adapter.exit_command, rp)   # audited in prompt.txt too
                time.sleep(0.5)
            except Exception:
                pass
            if tmux.has_session(name):
                tmux.kill_session(name)

def _run_session(benchmark, adapter, opts, rp, items, meta, now, sleep, wait_for_file, wait_for_turn, emit):
    work = rp.work_paths()
    work.turns.mkdir(parents=True, exist_ok=True)
    write_public_artifacts(work, benchmark.schema())
    stage_attachments(work, items)
    name = _session_name(rp)
    _launch(adapter, work.root, name, meta)
    _await_boot(adapter, name, now, sleep)
    try:
        _inject(adapter, name, benchmark.render_kickoff({"extra_instructions": opts.extra_instructions}), rp)
        if not wait_for_file(work.ready, timeout=opts.ready_timeout, now=now, sleep=sleep):
            raise RuntimeError(f"agent {adapter.name!r} did not become ready within "
                               f"{opts.ready_timeout}s (no `ready` file)")
        emit("ready")
        for idx, item in enumerate(items):
            if idx > 0:
                _maybe_reset_between_items(adapter, name, rp, opts, now, sleep, emit, item.id)
            _inject(adapter, name, benchmark.render_question(item), rp)
            emit("question_sent", item_id=item.id)
            reminders_fired = {"n": 0}
            def _on_reminder(n, item=item, reminders_fired=reminders_fired):
                _inject(adapter, name, _reminder_text(item), rp)
                reminders_fired["n"] = n
                emit("reminder_sent", item_id=item.id, n=n)
            status = wait_for_turn(
                work, item.id, is_idle=lambda: adapter.is_idle(name), on_reminder=_on_reminder,
                now=now, sleep=sleep,
                reminder_interval=opts.reminder_interval, max_reminders=opts.max_reminders)
            meta["reminders"][item.id] = reminders_fired["n"]
            if status == "failed":
                meta["failures"].append(item.id)
                emit("question_failed", item_id=item.id)
            else:
                ans = read_answers(work.answers).get(item.id)
                emit("answer_received", item_id=item.id, answer=ans)
        if opts.final_review:
            emit("final_review_started")
            _inject(adapter, name, _final_review_text(), rp)
            wait_for_file(work.done, timeout=opts.final_review_timeout, now=now, sleep=sleep)
    finally:
        _capture_and_kill(adapter, rp, name, meta)
    return read_answers(work.answers)

def _run_per_item(benchmark, adapter, opts, rp, items, meta, now, sleep, wait_for_file, wait_for_turn, emit):
    merged: dict[str, str] = {}
    for item in items:
        work = rp.work_paths(item.id)
        work.root.mkdir(parents=True, exist_ok=True)
        # NOTE: no turns/ dir in per-item mode — completion is this item-root's `done`.
        # Stage an ITEM-SCOPED schema (only this id) so the public verifier doesn't demand answers
        # for the other items that aren't present in this isolated root.
        full = benchmark.schema()
        item_schema = AnswerSchema(allowed_ids=(item.id,), allowed_answers=full.allowed_answers)
        write_public_artifacts(work, item_schema)
        stage_attachments(work, [item])
        name = _session_name(rp) + "-" + item.id
        _launch(adapter, work.root, name, meta)
        _await_boot(adapter, name, now, sleep)
        try:
            _inject(adapter, name, benchmark.render_kickoff({"extra_instructions": opts.extra_instructions}), rp)
            if not wait_for_file(work.ready, timeout=opts.ready_timeout, now=now, sleep=sleep):
                raise RuntimeError(f"agent {adapter.name!r} did not become ready for item "
                                   f"{item.id} within {opts.ready_timeout}s")
            emit("ready")
            _inject(adapter, name, benchmark.render_question(item), rp)
            emit("question_sent", item_id=item.id)
            reminders_fired = {"n": 0}
            def _on_reminder(n, item=item, reminders_fired=reminders_fired):
                _inject(adapter, name, _reminder_text_per_item(item), rp)
                reminders_fired["n"] = n
                emit("reminder_sent", item_id=item.id, n=n)
            # per-item completion signal is THIS item-root's `done` (no turns/ dir in per-item mode)
            status = wait_for_turn(
                work, item.id, is_idle=lambda: adapter.is_idle(name), on_reminder=_on_reminder,
                now=now, sleep=sleep, sentinel=work.done,
                reminder_interval=opts.reminder_interval, max_reminders=opts.max_reminders)
            meta["reminders"][item.id] = reminders_fired["n"]
            if status == "failed":
                meta["failures"].append(item.id)
                emit("question_failed", item_id=item.id)
            else:
                emit("answer_received", item_id=item.id,
                     answer=read_answers(work.answers).get(item.id))
        finally:
            _capture_and_kill(adapter, rp, name, meta)
        merged.update(read_answers(work.answers))
    return merged

def _maybe_reset_between_items(adapter, name: str, rp: RunPaths, opts: RunOptions,
                              now, sleep, emit, next_item_id: str) -> None:
    """OPT-IN context reset injected BETWEEN consecutive items (session mode only).

    Fires only when ``opts.reset_between_items`` is True AND the adapter exposes a non-None
    ``reset_command()``. Injects that command (e.g. codex ``/clear``) as its OWN input AFTER the
    previous item's done-sentinel and BEFORE the next item's question, then waits ``reset_settle`` (or
    until the adapter goes idle) so the reset lands before the next question. Emits a ``reset_injected``
    event tagged with the upcoming item id. No-op (and NO injection) when the flag is OFF or the
    adapter returns None, so existing benches with the flag OFF are byte-for-byte unaffected.
    """
    if not opts.reset_between_items:
        return
    reset = adapter.reset_command()
    if reset is None:
        return
    # Reset ONLY while the agent is idle: codex refuses `/clear` "while a task is in progress" and the
    # rejected paste would then stack with the next question in its composer. wait_for_turn already
    # returns at idle, but re-confirm defensively; then inject the reset and wait for the post-reset
    # fresh prompt to settle before the caller sends the next question.
    _await_idle(adapter, name, now, sleep, timeout=30.0)
    _inject(adapter, name, reset, rp)
    sleep(opts.reset_settle)                      # let codex begin processing the reset
    _await_idle(adapter, name, now, sleep, timeout=15.0)   # ...then settle on the cleared prompt
    emit("reset_injected", item_id=next_item_id)


def _reminder_text(item) -> str:
    return (f"Reminder: for question {item.id}, append one line to answers.jsonl "
            f'like {{"id":"{item.id}","answer":"<letter>"}} then `touch turns/{item.id}`.')

def _reminder_text_per_item(item) -> str:
    return (f"Reminder: append one line to answers.jsonl "
            f'like {{"id":"{item.id}","answer":"<letter>"}} then `touch done`.')

def _final_review_text() -> str:
    return ("All questions sent. Review every answer in answers.jsonl, change any by appending "
            "corrected lines (last line per id wins), then `touch done` when finished.")

def attachment_policy(opts: RunOptions) -> str:
    """Resolve the effective post-run attachment policy. The legacy ``--keep-attachments`` flag maps to
    ``keep`` (back-compat); otherwise ``opts.attachments`` governs (default ``symlink``)."""
    if opts.keep_attachments:
        return "keep"
    policy = opts.attachments
    if policy not in ("symlink", "keep", "delete"):
        raise ValueError(f"unknown attachments policy {policy!r}")
    return policy


def _work_roots_for_mode(rp: RunPaths, items, opts) -> list[tuple[Path, list]]:
    """The (work_root, items-staged-there) pairs whose attachments the policy governs for THIS mode.
    session: one root holds every item. per-item: one isolated root per item."""
    if opts.mode == "session":
        return [(rp.work_paths().root, list(items))]
    return [(rp.work_paths(i.id).root, [i]) for i in items]


def apply_attachment_policy(rp: RunPaths, items, opts: RunOptions) -> None:
    """Post-run handling of the staged work-dir attachments, governed by ``attachment_policy(opts)``.

    keep: leave the real work-dir copies untouched. delete: rmtree the work-dir attachment dirs.
    symlink: MOVE each staged attachment to the durable control-side store ``<ts>/images/<item>/<rel>``
    then drop a symlink at the original work-dir path -> the durable copy (real files during the run,
    inspectable symlinks after, with the real bytes outside the agent-writable work tree)."""
    apply_attachment_policy_for_roots(rp, _work_roots_for_mode(rp, items, opts),
                                      attachment_policy(opts))


def apply_attachment_policy_for_roots(rp: RunPaths, roots: list[tuple[Path, list]], policy: str) -> None:
    """Apply ``policy`` over a list of (work_root, items) pairs. Shared by session/per-item runs and the
    parallel supervisor (each ``workers/<k>/work`` is one root; all share ``rp.images``)."""
    if policy == "keep":
        return
    if policy == "delete":
        import shutil
        for work_root, _items in roots:
            d = WorkPaths(work_root).attachments
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
        return
    # symlink: move each staged file to images/<item>/<rel>, leave a symlink at the work-dir path.
    for work_root, root_items in roots:
        for item in root_items:
            for att in item.attachments:
                src = (Path(work_root) / att.rel)
                if src.is_symlink() or not src.exists():
                    continue   # already relocated (idempotent) or never staged
                dst = rp.images / item.id / att.rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    dst.unlink()
                src.replace(dst)             # move the real bytes to the durable store
                src.symlink_to(dst.resolve())   # absolute target so it resolves from any cwd
