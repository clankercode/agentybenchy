# agentybenchy/tmux.py
from __future__ import annotations
import subprocess, tempfile, time, uuid
from pathlib import Path

def _run(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["tmux", *args], check=True, capture_output=True, text=True, **kw)

def new_session(name: str, cwd: Path, argv: list[str], env: dict | None = None) -> None:
    # -d detached, -s name, -c cwd. Pass per-var -e KEY=VALUE so the env reaches the PANE process
    # (setting env on the tmux *client* does NOT propagate into the pane). -e must precede the
    # command. tmux >= 3.0 supports -e on new-session.
    env_args: list[str] = []
    for k, v in (env or {}).items():
        env_args += ["-e", f"{k}={v}"]
    _run(["new-session", "-d", "-s", name, "-c", str(cwd), *env_args, *argv])

def _await_paste_settle(name: str, *, interval: float = 0.2, stable: int = 2, timeout: float = 4.0) -> None:
    """Wait until the pane stops changing after a paste, before pressing Enter.

    A fast tmux paste followed IMMEDIATELY by Enter races the TUI's paste handler (codex debounces
    bursts of input as a "paste"): the Enter arrives mid-ingest and is absorbed, leaving the text
    un-submitted in the composer. Polling for a quiescent pane lets the paste finish rendering so the
    subsequent Enter actually submits. Bounded by `timeout`; on timeout we send Enter anyway (best
    effort). Larger prompts take longer to render, so this adapts where a fixed sleep would not."""
    prev = None
    streak = 0
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        cur = capture_pane(name)
        if cur == prev:
            streak += 1
            if streak >= stable:
                return
        else:
            streak = 0
            prev = cur
        time.sleep(interval)

def inject(name: str, text: str) -> None:
    """Inject text losslessly: load into a tmux buffer, paste it, let the pane settle, then Enter.
    Avoids send-keys quoting/multiline/control-char fragility; the settle wait avoids the paste/Enter
    race that otherwise leaves the message un-submitted in codex's composer."""
    buf = f"aby-{uuid.uuid4().hex[:8]}"
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write(text)
        tmpname = f.name
    try:
        _run(["load-buffer", "-b", buf, tmpname])
        _run(["paste-buffer", "-d", "-b", buf, "-t", name])   # -d deletes buffer after paste
        _await_paste_settle(name)
        _run(["send-keys", "-t", name, "Enter"])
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
