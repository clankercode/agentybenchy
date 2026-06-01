# agentybenchy/tmux.py
from __future__ import annotations
import subprocess, tempfile, uuid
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

def inject(name: str, text: str) -> None:
    """Inject text losslessly: load into a tmux buffer, paste it, then press Enter.
    Avoids send-keys quoting/multiline/control-char fragility."""
    buf = f"aby-{uuid.uuid4().hex[:8]}"
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write(text)
        tmpname = f.name
    try:
        _run(["load-buffer", "-b", buf, tmpname])
        _run(["paste-buffer", "-d", "-b", buf, "-t", name])   # -d deletes buffer after paste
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
