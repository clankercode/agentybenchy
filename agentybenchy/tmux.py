# agentybenchy/tmux.py
from __future__ import annotations
import subprocess, tempfile, time, uuid
from pathlib import Path

def _run(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["tmux", *args], check=True, capture_output=True, text=True, **kw)

# Fixed pane size for the detached session. Generous so a TUI agent (codex) and long pasted prompts
# render with minimal wrapping -> a cleaner capture-pane for idle/inject detection.
_PANE_W, _PANE_H = 200, 50


def new_session(name: str, cwd: Path, argv: list[str], env: dict | None = None) -> None:
    # -d detached, -s name, -c cwd. Pass per-var -e KEY=VALUE so the env reaches the PANE process
    # (setting env on the tmux *client* does NOT propagate into the pane). -e must precede the
    # command. tmux >= 3.0 supports -e on new-session.
    #
    # Fixed -x/-y size + window-size=manual + aggressive-resize=off LOCK the pane so a human ATTACHING
    # to observe the run does not resize it. A resize sends SIGWINCH to the agent's full-screen TUI,
    # which reflows/redraws mid-turn -- that scrambles the composer and desyncs our capture-pane idle/
    # inject detection (it has interrupted live runs). With the pane locked, an attached client just
    # sees the fixed pane (letterboxed) and the agent never gets a resize. To watch WITHOUT also sending
    # stray keystrokes into the agent, attach read-only:  tmux attach -r -t <name>.
    env_args: list[str] = []
    for k, v in (env or {}).items():
        env_args += ["-e", f"{k}={v}"]
    _run(["new-session", "-d", "-s", name, "-x", str(_PANE_W), "-y", str(_PANE_H),
          "-c", str(cwd), *env_args, *argv])
    for opt in (("window-size", "manual"), ("aggressive-resize", "off")):
        try:
            _run(["set-option", "-w", "-t", name, *opt])
        except Exception:
            pass  # older tmux lacking these options: best-effort, the -x/-y still sets the initial size

def _await_paste_settle(name: str, *, interval: float = 0.2, stable: int = 2, timeout: float = 8.0) -> str:
    """Wait until the pane stops changing after a paste, before pressing Enter; return the quiescent
    capture (or the last one seen on timeout).

    A fast tmux paste followed IMMEDIATELY by Enter races the TUI's paste handler (codex debounces
    bursts of input as a "paste"): the Enter arrives mid-ingest and is absorbed, leaving the text
    un-submitted in the composer. Polling for a quiescent pane lets the paste finish rendering so the
    subsequent Enter actually submits. Bounded by `timeout`; larger prompts take longer to render, so
    this adapts where a fixed sleep would not. Returning the settled capture lets the caller use it as
    the pre-Enter baseline for submit verification."""
    prev = None
    streak = 0
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        cur = capture_pane(name)
        if cur == prev:
            streak += 1
            if streak >= stable:
                return cur
        else:
            streak = 0
            prev = cur
        time.sleep(interval)
    return prev if prev is not None else capture_pane(name)

def _await_submitted(name: str, before: str, *, interval: float = 0.25, timeout: float = 3.0) -> bool:
    """After an Enter, return True once the pane diverges from `before` — i.e. the composer cleared and
    the agent started working, which only happens when the message was actually accepted. Return False
    if the pane stays byte-identical for `timeout`: the Enter was absorbed mid-paste and the message is
    still sitting un-submitted in the composer. `before` MUST be a quiescent (settled) capture, so the
    only thing that can change the pane is the submission itself."""
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        time.sleep(interval)
        if capture_pane(name) != before:
            return True
    return False

def inject(name: str, text: str, *, max_submit_attempts: int = 5) -> None:
    """Inject text losslessly: load into a tmux buffer, paste it, let the pane settle, then press Enter
    — RETRYING Enter until the message is actually submitted. A single settle+Enter is not enough: a
    large bracketed paste makes codex swallow the immediately-following Enter, and the message then
    sits idle in the composer indefinitely (the run hangs to its per-item timeout). We verify each
    Enter by watching the quiescent pane change (composer clears / spinner starts) and press again if
    it did not. Short prompts submit on the first Enter (pane changes in ~0.3s), so there is no
    slowdown for the common case; only an absorbed Enter pays the retry cost."""
    buf = f"aby-{uuid.uuid4().hex[:8]}"
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write(text)
        tmpname = f.name
    try:
        _run(["load-buffer", "-b", buf, tmpname])
        _run(["paste-buffer", "-d", "-b", buf, "-t", name])   # -d deletes buffer after paste
        before = _await_paste_settle(name)
        for _ in range(max_submit_attempts):
            _run(["send-keys", "-t", name, "Enter"])
            if _await_submitted(name, before):
                return
            before = capture_pane(name)   # re-baseline on the (still-quiescent) composer before retrying
    finally:
        Path(tmpname).unlink(missing_ok=True)

def capture_pane(name: str) -> str:
    return _run(["capture-pane", "-p", "-t", name]).stdout

def kill_session(name: str) -> None:
    _run(["kill-session", "-t", name])

def has_session(name: str) -> bool:
    proc = subprocess.run(["tmux", "has-session", "-t", name],
                          capture_output=True, text=True)
    return proc.returncode == 0
