from __future__ import annotations
from pathlib import Path
from .base import BaseAdapter

class OpenCodeAdapter(BaseAdapter):
    name = "opencode"
    exit_command = "/exit"
    def command(self, work_dir: Path) -> list[str]:
        raise NotImplementedError(
            "OpenCode adapter not implemented in v1. Confirm launch flags, sandbox/permission model, "
            "and session-id exposure against `opencode --help`, then implement like claude.py.")

class KimiAdapter(BaseAdapter):
    name = "kimi"
    exit_command = "/exit"
    def command(self, work_dir: Path) -> list[str]:
        raise NotImplementedError(
            "Kimi Code adapter not implemented in v1. Confirm launch flags, sandbox/permission model, "
            "and session-id exposure against the kimi CLI, then implement like claude.py.")
