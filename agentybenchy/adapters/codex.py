# agentybenchy/adapters/codex.py
from __future__ import annotations
import subprocess
from pathlib import Path
from .base import BaseAdapter

# Flags confirmed against `codex --help` on 2026-06-01; update if the CLI changes.
class CodexAdapter(BaseAdapter):
    name = "codex"
    exit_command = "/exit"
    boot_wait = 6.0                 # codex shows a startup/onboarding screen for a few seconds

    def command(self, work_dir: Path) -> list[str]:
        return ["codex", "--sandbox", "workspace-write", "--ask-for-approval", "never"]

    def setup(self, work_dir: Path) -> None:
        return None  # Codex confinement is via flags + cwd; no settings file needed.

    def capabilities(self) -> set[str]:
        return {"images"}

    def session_id(self, control_dir: Path, pane_text: str) -> str | None:
        import re
        m = re.search(r"session[ _-]?id[:= ]+([0-9a-fA-F-]{8,})", pane_text)
        return m.group(1) if m else None

    def version(self) -> str:
        try:
            return subprocess.run(["codex", "--version"], capture_output=True, text=True).stdout.strip() or "unknown"
        except Exception:
            return "unknown"
