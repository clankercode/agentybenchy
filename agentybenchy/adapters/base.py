# agentybenchy/adapters/base.py
from __future__ import annotations
import time
from pathlib import Path
from typing import Protocol, runtime_checkable
from .. import tmux

@runtime_checkable
class Adapter(Protocol):
    name: str
    exit_command: str
    def command(self, work_dir: Path) -> list[str]: ...
    def setup(self, work_dir: Path) -> None: ...
    def capabilities(self) -> set[str]: ...
    def inject(self, session: str, text: str) -> None: ...
    def is_idle(self, session: str) -> bool: ...
    def is_dead(self, session: str) -> bool: ...  # session died (re-queue + relaunch); BaseAdapter: tmux gone
    def session_id(self, control_dir: Path, pane_text: str) -> str | None: ...
    def reset_command(self) -> str | None: ...   # context-reset cmd for session-isolated mode (or None)
    def version(self) -> str: ...
    def env(self) -> dict: ...        # extra env for the launched process (BaseAdapter default: {})

class BaseAdapter:
    """Concrete defaults shared by real adapters. Subclasses must set name/exit_command
    and implement command(); everything else has a sensible default."""
    name: str = "base"
    exit_command: str = "/exit"
    idle_probe_interval: float = 1.0
    boot_wait: float = 0.0          # seconds to let the CLI boot before the first inject (real CLIs override)

    def command(self, work_dir: Path) -> list[str]:
        raise NotImplementedError

    def setup(self, work_dir: Path) -> None:
        return None

    def capabilities(self) -> set[str]:
        return set()

    def inject(self, session: str, text: str) -> None:
        tmux.inject(session, text)

    def is_idle(self, session: str) -> bool:
        """Heuristic: pane unchanged across a short interval => idle (no streaming/tool output)."""
        a = tmux.capture_pane(session)
        time.sleep(self.idle_probe_interval)
        b = tmux.capture_pane(session)
        return a == b

    def session_id(self, control_dir: Path, pane_text: str) -> str | None:
        return None

    def is_dead(self, session: str) -> bool:
        """Has this agent's session DIED — i.e. can it no longer answer? The parallel supervisor uses
        this to detect a worker whose in-flight item must be re-queued + the session relaunched.
        BaseAdapter's signal is the tmux session vanishing (the agent process exited / pane fell to a
        shell that closed). Real CLIs (codex) override to ALSO catch the pane dropping to a live shell
        or the boot banner reappearing while the session is technically still alive."""
        return not tmux.has_session(session)

    def reset_command(self) -> str | None:
        """Command to RESET the agent's context between items in session-isolated mode, or ``None`` if
        the adapter has no in-session reset (the default; claude/fake unless configured). When the
        runner's ``reset_between_items`` flag is ON and this returns a non-None string, the runner
        injects it as its own input between consecutive items so each question gets a clean context."""
        return None

    def version(self) -> str:
        return "unknown"

    def env(self) -> dict:
        return {}
