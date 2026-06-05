# agentybenchy/parallel.py
"""Phase A — parallel work-queue runner.

One SUPERVISOR (the calling `runner.run` when `opts.parallel >= 2`) drives N **thread** workers. Each
worker owns its own tmux session (`aby-…-w<k>`), work dir (`workers/<k>/work`), and CODEX_HOME
(`workers/<k>/codex_home/`) — built by an `adapter_factory(k)`. A shared `queue.Queue` of *items* is the
work source.

Exactly-once is enforced by **sentinel-commit**: an attempt is *committed* iff, in that worker's dir,
its answer line AND `turns/<id>` both exist. Death (pane fell to a shell / boot banner / no idle within
the deadline) re-queues the never-committed in-flight item, tears the session down + relaunches +
reboots, and resumes. The merge takes the committed attempt's raw answer line per id; uncommitted
partial lines from dead attempts are dropped. Grade once over the merged file.
"""
from __future__ import annotations
import json
import threading
from dataclasses import dataclass
from pathlib import Path

from .models import RunResult
from .answers import read_answers
from .rundir import create_run, stage_attachments, write_public_artifacts, write_task_json, RunPaths
from .verify_answers import verify
from . import tmux


# ---- worker-side helpers -------------------------------------------------------------------------

def worker_session_name(rp: RunPaths, worker_k: int) -> str:
    """Per-worker tmux session: the single-session name with a `-w<k>` suffix (kept under tmux's name
    length budget the same way `_session_name` is)."""
    base = "aby-" + str(rp.root).replace("/", "-").strip("-")[-46:]
    return f"{base}-w{worker_k}"


def _committed(work, item_id: str) -> bool:
    """An attempt is committed iff BOTH the turn sentinel and a parsed answer line exist in this
    worker's dir — the exactly-once unit of truth (mirrors `wait_for_turn`'s contract)."""
    return work.turn(item_id).exists() and item_id in read_answers(work.answers)


def _answer_line(work, item_id: str) -> str | None:
    """The LAST raw answer line for `item_id` in this worker's answers.jsonl (preserved verbatim into the
    merge — we do not pre-collapse), or None if absent/unparsable."""
    p = work.answers
    if not p.exists():
        return None
    found = None
    for line in p.read_text().splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and str(obj.get("id")) == item_id and "answer" in obj:
            found = s
    return found


# ---- shared coordination state -------------------------------------------------------------------

@dataclass
class _Claim:
    item: object
    attempt: int


class _Coordinator:
    """All cross-worker mutable state, guarded by ONE lock. The queue holds ITEMS (not attempts); a
    worker claims an item, runs it, and on commit records the committed attempt. Termination = queue
    empty AND no in-flight claim, signalled by `_done`.

    Claiming pulls the item AND increments the in-flight counter inside the SAME critical section (a
    plain list under the lock — not a blocking queue.Queue), so there is no window where the last item
    has been removed from the queue but not yet counted in-flight. That closes the early-termination race
    where a peer could observe (queue empty && in_flight==0) between a get() and its increment."""

    def __init__(self, items, item_retries: int):
        self._cond = threading.Condition(threading.Lock())
        self._pending: list = list(items)              # deterministic initial order (caller-seeded)
        self._item_retries = item_retries
        self._attempts: dict[str, int] = {}            # id -> attempts started
        # id -> list of committed attempts (worker_k, attempt). A LIST (not a scalar) so a pathological
        # double-commit is PRESERVED for the qkey checker, never silently collapsed.
        self.committed: dict[str, list[tuple[int, int]]] = {}
        self.failures: list[str] = []                  # ids that exhausted the retry budget
        self._in_flight = 0
        self._done = threading.Event()

    def claim(self, worker_k: int) -> _Claim | None:
        """Pull the next item AND mark it in-flight atomically. Returns None when the run is over (queue
        empty AND nothing in flight). Otherwise blocks until an item is available or the run ends — a
        worker waits for a peer's possible re-queue rather than spinning or terminating early."""
        with self._cond:
            while True:
                if self._done.is_set():
                    return None
                if self._pending:
                    item = self._pending.pop(0)
                    self._attempts[item.id] = self._attempts.get(item.id, 0) + 1
                    self._in_flight += 1
                    return _Claim(item=item, attempt=self._attempts[item.id])
                if self._in_flight == 0:
                    # nothing queued AND nothing being worked -> the run is genuinely complete
                    self._done.set()
                    self._cond.notify_all()
                    return None
                # items are still in flight: another worker may re-queue one. Wait to be woken.
                self._cond.wait(timeout=0.5)

    def commit(self, worker_k: int, claim: _Claim) -> None:
        """Record this worker's committed attempt for the item and clear the in-flight slot. Append (do
        not overwrite) so a pathological second commit for the same id is preserved, not hidden."""
        with self._cond:
            self.committed.setdefault(claim.item.id, []).append((worker_k, claim.attempt))
            self._finish_claim_locked()

    def requeue_or_fail(self, claim: _Claim) -> bool:
        """A claimed-but-uncommitted item died. Re-queue it if the per-ITEM retry budget remains; else
        record a failure. Returns True if re-queued. Clears the in-flight slot either way."""
        with self._cond:
            if self._attempts.get(claim.item.id, 0) >= self._item_retries:
                self.failures.append(claim.item.id)
                self._finish_claim_locked()
                return False
            self._pending.append(claim.item)
            self._finish_claim_locked()
            return True

    def _finish_claim_locked(self) -> None:
        # MUST be called while holding self._cond. Decrement in-flight, then wake waiters so a worker
        # blocked in claim() re-evaluates (a re-queue to wake on, or the terminal condition to exit on).
        self._in_flight -= 1
        if self._in_flight == 0 and not self._pending:
            self._done.set()
        self._cond.notify_all()


# ---- the supervisor ------------------------------------------------------------------------------

def _state_json(worker_state_path: Path, *, session, current_item, phase, started_at, answered) -> None:
    """Write the per-worker TUI hook each turn (best-effort; never lets a state-write error kill a run)."""
    try:
        worker_state_path.write_text(json.dumps({
            "session": session, "current_item": current_item, "phase": phase,
            "started_at": started_at, "answered": answered,
        }))
    except Exception:
        pass


def run_parallel(benchmark, adapter, opts, *, observer, seq_source, emit, now, sleep) -> RunResult:
    from .completion import wait_for_file
    n = max(1, min(4, int(opts.parallel)))
    items = list(benchmark.items())
    rp = create_run(opts.runs_base, benchmark.name, adapter.name, opts.timestamp)
    write_task_json(rp, items, extra_instructions=opts.extra_instructions)
    schema = benchmark.schema()

    acceptance = dict(opts.acceptance) if opts.acceptance is not None else {"status": "not-run"}
    meta = {
        "benchmark": benchmark.name, "agent": adapter.name, "mode": opts.mode,
        "final_review": opts.final_review, "timestamp": opts.timestamp,
        "extra_instructions": opts.extra_instructions,
        "adapter_version": adapter.version(), "argv": None, "session_id": None,
        "session_ids": [], "tmux_session": None, "reminders": {}, "failures": [],
        "capabilities": sorted(adapter.capabilities()), "acceptance": acceptance,
        "parallel": n, "item_retries": opts.item_retries, "workers": {},
    }

    emit("run_started")
    from .runner import _enforce_acceptance_gate, _has_image_attachments
    _enforce_acceptance_gate(acceptance, _has_image_attachments(items), emit)
    emit("agent_started")

    coord = _Coordinator(items, opts.item_retries)
    emit_lock = threading.Lock()
    meta_lock = threading.Lock()

    def locked_emit(kind, item_id=None, **data):
        with emit_lock:
            emit(kind, item_id=item_id, **data)

    factory = _resolve_adapter_factory(adapter, rp)
    errors: list[str] = []

    def worker_main(k: int):
        try:
            _worker_loop(k, benchmark, factory, opts, rp, schema, coord,
                        locked_emit, meta, meta_lock, now, sleep, wait_for_file)
        except Exception as e:   # a worker that dies UNRECOVERABLY must not wedge the run
            with meta_lock:
                errors.append(f"worker {k}: {e}")
            coord._done.set()

    threads = [threading.Thread(target=worker_main, args=(k,), name=f"aby-w{k}", daemon=True)
               for k in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # ---- merge committed-only, then verify + grade ONCE over the merged file ----
    merged_answers = _build_merge(rp, coord)
    meta["failures"] = sorted(coord.failures)

    answers = read_answers(rp.merged_answers)
    report = verify(rp.merged_answers, {"allowed_ids": list(schema.allowed_ids),
                                        "allowed_answers": list(schema.allowed_answers)})
    verification = {"ok": report.ok, "errors": list(report.errors),
                    "duplicates": list(report.duplicates), "missing": list(report.missing)}
    meta["verification"] = verification

    emit("agent_finished", session_id=meta["session_id"])
    emit("verification", **verification)
    if verification["errors"]:
        emit("protocol_issue", errors=verification["errors"])

    results = benchmark.grade(answers, items)
    for r in results:
        emit("graded", item_id=r.id, correct=r.correct)
    summary = benchmark.summarize(results)
    rp.result.write_text(json.dumps(
        {"summary": summary, "verification": verification,
         "protocol_issue": bool(verification["errors"]),
         "results": [{"id": r.id, "answer": r.answer, "correct": r.correct, "failed": r.failed}
                     for r in results]}, indent=2))
    if errors:
        meta["errors"] = errors
    rp.meta.write_text(json.dumps(meta, indent=2))
    emit("run_finished", summary=summary)

    from .runner import apply_attachment_policy_for_roots, attachment_policy
    roots = [(rp.worker_paths(k).work.root, items) for k in range(n)]
    apply_attachment_policy_for_roots(rp, roots, attachment_policy(opts))

    return RunResult(benchmark=benchmark.name, agent=adapter.name,
                     results=results, summary=summary, meta=meta)


def _resolve_adapter_factory(adapter, rp: RunPaths):
    """Build the per-worker adapter factory. If the caller passed an explicit factory (attached to the
    template adapter as `.adapter_factory`), honour it; else derive one that rebinds the template's
    class to a per-worker CODEX_HOME (the codex isolation requirement) where supported."""
    explicit = getattr(adapter, "adapter_factory", None)
    if explicit is not None:
        return explicit

    def factory(k: int):
        home = rp.worker_paths(k).codex_home
        try:
            return adapter.for_worker(home)          # adapters may customise (codex rebinds CODEX_HOME)
        except AttributeError:
            return adapter                            # adapter has no per-worker variant: reuse template

    return factory


def _build_merge(rp: RunPaths, coord: _Coordinator) -> dict[str, str]:
    """Write `control/answers.merged.jsonl` from each committed attempt's RAW answer line (verbatim, not
    pre-collapsed). Normally exactly one committed attempt exists per id; if a pathological second commit
    ever occurs, BOTH raw lines are emitted so the qkey integrity checker surfaces the dup-conflict
    instead of it being hidden. Returns the parsed id->answer for convenience."""
    lines: list[str] = []
    for item_id in sorted(coord.committed):
        for worker_k, _attempt in coord.committed[item_id]:
            work = rp.worker_paths(worker_k).work
            line = _answer_line(work, item_id)
            if line is not None:
                lines.append(line)
    rp.merged_answers.parent.mkdir(parents=True, exist_ok=True)
    rp.merged_answers.write_text(("\n".join(lines) + "\n") if lines else "")
    return read_answers(rp.merged_answers)


# ---- per-worker run loop -------------------------------------------------------------------------

def _worker_loop(k, benchmark, factory, opts, rp, schema, coord,
                 emit, meta, meta_lock, now, sleep, wait_for_file):
    from .runner import _await_boot, _inject
    wpaths = rp.worker_paths(k)
    work = wpaths.work
    adapter = factory(k)
    session = worker_session_name(rp, k)
    with meta_lock:
        meta["workers"][str(k)] = {"session": session}

    booted = _launch_worker(adapter, work, session, rp, schema, benchmark, opts, meta, meta_lock,
                            _await_boot, _inject, wait_for_file, now, sleep, emit, k)
    if not booted:
        return
    emit("worker_started", worker=k, session=session)

    started_first = False
    while True:
        claim = coord.claim(k)
        if claim is None:
            break
        item = claim.item
        _state_json(wpaths.state, session=session, current_item=item.id, phase="answering",
                    started_at=opts.timestamp, answered=sorted(coord.committed))
        try:
            if started_first:
                _maybe_reset(adapter, session, rp, opts, now, sleep)
            started_first = True
            _attempt_item(adapter, session, work, rp, benchmark, item, opts,
                          _inject, emit, now, sleep, meta, meta_lock, k)
        except Exception:
            pass   # the on-disk commit check below — not the outcome — decides commit vs re-queue

        # The COMMIT DECISION is driven by the on-disk sentinel-commit state, never by the watch outcome:
        # if the agent wrote the answer + turns/<id> and THEN died (death observed in the next poll), the
        # item IS committed and must be honored exactly once — not re-queued. Only a genuinely
        # uncommitted (partial/never-answered) attempt is re-queued.
        if _committed(work, item.id):
            coord.commit(k, claim)
            ans = read_answers(work.answers).get(item.id)
            emit("answer_received", item_id=item.id, answer=ans)
            # Honored exactly once. If the agent committed THEN died, the session is gone — relaunch now
            # so the next claimed item starts on a live session (no wasted re-queue of a fresh item).
            if _safe_dead(adapter, session):
                if not _relaunch(adapter, work, session, rp, schema, benchmark, opts, meta, meta_lock,
                                 _await_boot, _inject, wait_for_file, now, sleep, emit, k):
                    break
                started_first = False
        else:
            # never-committed: re-queue (if budget) and relaunch this worker's session before resuming.
            # `coord.failures` (set under the coordinator lock) is the canonical failure list, written to
            # meta after the join — so we only emit the event here, not mutate meta["failures"] directly.
            requeued = coord.requeue_or_fail(claim)
            emit("worker_died", worker=k, item_id=item.id, requeued=requeued)
            if not requeued:
                emit("question_failed", item_id=item.id)
            if not _relaunch(adapter, work, session, rp, schema, benchmark, opts, meta, meta_lock,
                             _await_boot, _inject, wait_for_file, now, sleep, emit, k):
                break
            started_first = False
    _teardown(session)
    _state_json(wpaths.state, session=session, current_item=None, phase="done",
                started_at=opts.timestamp, answered=sorted(coord.committed))


def _relaunch(adapter, work, session, rp, schema, benchmark, opts, meta, meta_lock,
              _await_boot, _inject, wait_for_file, now, sleep, emit, k) -> bool:
    """Tear the worker's (possibly dead) session down and bring up a fresh one. The work dir's
    answers.jsonl + turns/ (committed history) are PRESERVED — only schema/verifier/attachments are
    re-staged. Returns True if the fresh session reached `ready`."""
    _teardown(session)
    return _launch_worker(adapter, work, session, rp, schema, benchmark, opts, meta, meta_lock,
                          _await_boot, _inject, wait_for_file, now, sleep, emit, k)


def _safe_dead(adapter, session) -> bool:
    try:
        return adapter.is_dead(session)
    except Exception:
        return True


def _launch_worker(adapter, work, session, rp, schema, benchmark, opts, meta, meta_lock,
                   _await_boot, _inject, wait_for_file, now, sleep, emit, k) -> bool:
    """(Re)build this worker's work dir + session and bring codex to a ready prompt. Returns True on a
    confirmed `ready`, False if boot/ready failed (the worker then exits — its in-flight item, if any,
    was already re-queued by the caller)."""
    work.turns.mkdir(parents=True, exist_ok=True)
    write_public_artifacts(work, schema)
    stage_attachments(work, list(benchmark.items()))
    adapter.setup(work.root)            # writes trust to the adapter's CONFIGURED CODEX_HOME (isolation)
    argv = adapter.command(work.root)
    with meta_lock:
        meta["workers"].setdefault(str(k), {})["session"] = session
        if meta["argv"] is None:
            meta["argv"] = argv
    tmux.new_session(session, cwd=work.root, argv=argv, env=adapter.env() or None)
    _await_boot(adapter, session, now, sleep)
    try:
        _inject(adapter, session, benchmark.render_kickoff(
            {"extra_instructions": opts.extra_instructions}), rp)
        if not wait_for_file(work.ready, timeout=opts.ready_timeout, now=now, sleep=sleep):
            emit("worker_died", worker=k, item_id=None, requeued=False)
            _teardown(session)
            return False
    except Exception:
        _teardown(session)
        return False
    emit("ready")
    return True


def _attempt_item(adapter, session, work, rp, benchmark, item, opts, _inject, emit,
                  now, sleep, meta, meta_lock, k) -> None:
    """Inject this item's question and drive the turn until commit / death / deadline. The caller decides
    commit-vs-requeue from the ON-DISK sentinel-commit state afterward — this function's return is
    advisory only (so a commit-then-die in the final poll slot is still honored, never re-queued)."""
    _inject(adapter, session, benchmark.render_question(item), rp)
    emit("question_sent", item_id=item.id)
    _watch_turn(adapter, session, work, item.id, rp, benchmark, opts,
                _inject, emit, now, sleep, meta, meta_lock)


def _watch_turn(adapter, session, work, item_id, rp, benchmark, opts,
                _inject, emit, now, sleep, meta, meta_lock) -> str:
    """Poll until this item COMMITS (sentinel + answer on disk), the session DIES, or the per-attempt
    deadline elapses. Reuses the idle-gated reminder cadence of `wait_for_turn` but adds an explicit
    `is_dead` check so a dead worker is detected promptly (not after the 24h hard timeout). The return is
    advisory; the authoritative commit decision is the caller's on-disk `_committed` check."""
    from .runner import _reminder_text
    poll = 0.5
    start = now()
    last_activity = start
    reminders = 0
    while True:
        if _committed(work, item_id):
            idle_deadline = now() + 90.0
            while now() < idle_deadline and not _safe_idle(adapter, session):
                sleep(poll)
            with meta_lock:
                meta["reminders"][item_id] = reminders
            return "committed"
        if adapter.is_dead(session):
            with meta_lock:
                meta["reminders"][item_id] = reminders
            return "dead"
        t = now()
        if t - start >= opts.item_turn_timeout:
            with meta_lock:
                meta["reminders"][item_id] = reminders
            return "dead"   # no commit within the deadline => treat as death (re-queue + relaunch)
        if t - last_activity >= opts.reminder_interval:
            if reminders >= opts.max_reminders:
                return "dead"
            if _safe_idle(adapter, session):
                reminders += 1
                _inject(adapter, session, _reminder_text(_ItemRef(item_id)), rp)
                emit("reminder_sent", item_id=item_id, n=reminders)
                last_activity = t
        sleep(poll)


class _ItemRef:
    """Minimal item shim so `_reminder_text(item)` (which needs only `.id`) can be reused here."""
    def __init__(self, item_id: str):
        self.id = item_id


def _safe_idle(adapter, session) -> bool:
    try:
        return adapter.is_idle(session)
    except Exception:
        return False


def _maybe_reset(adapter, session, rp, opts, now, sleep) -> None:
    """Inject the adapter's reset_command (codex /clear) between items so each question gets a clean
    context — the parallel analogue of `_maybe_reset_between_items`. Gated on `opts.reset_between_items`
    AND a non-None reset_command (each worker still answers sequentially within its own context)."""
    from .runner import _inject, _await_idle
    if not opts.reset_between_items:
        return
    reset = adapter.reset_command()
    if reset is None:
        return
    _await_idle(adapter, session, now, sleep, timeout=30.0)
    _inject(adapter, session, reset, rp)
    sleep(opts.reset_settle)
    _await_idle(adapter, session, now, sleep, timeout=15.0)


def _teardown(session) -> None:
    if tmux.has_session(session):
        try:
            tmux.kill_session(session)
        except Exception:
            pass
