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

    # Pilot defaults: gpt-5.5 at MEDIUM reasoning. Parameterized so the pilot config is easy to change
    # without touching command()/reset_command() bodies.
    DEFAULT_MODEL = "gpt-5.5"
    DEFAULT_REASONING_EFFORT = "medium"
    DEFAULT_RESET_COMMAND = "/clear"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        reasoning_effort: str = DEFAULT_REASONING_EFFORT,
        reset_cmd: str = DEFAULT_RESET_COMMAND,
    ) -> None:
        # Stored as instance attrs so a pilot can swap model/reasoning/reset without subclassing.
        self.model = model
        self.reasoning_effort = reasoning_effort
        self.reset_cmd = reset_cmd

    def command(self, work_dir: Path) -> list[str]:
        """Codex launch argv: model + reasoning-effort flags PRECEDE the existing sandbox/approval
        confinement flags. Emits ``-m <model> -c model_reasoning_effort="<effort>"`` so the pilot runs
        gpt-5.5 at the configured reasoning effort while keeping workspace-write + never-approve."""
        return [
            "codex",
            "-m", self.model,
            "-c", f'model_reasoning_effort="{self.reasoning_effort}"',
            "--sandbox", "workspace-write",
            "--ask-for-approval", "never",
        ]

    def reset_command(self) -> str | None:
        """The context-reset command injected BETWEEN items in session-isolated mode (default
        ``/clear``; configurable to ``/new`` via the ctor). Returns the configured reset command so the
        agent answers each question with a clean context (cross-item + cross-modality isolation)."""
        return self.reset_cmd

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
