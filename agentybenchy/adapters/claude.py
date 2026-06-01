# agentybenchy/adapters/claude.py
from __future__ import annotations
import json, subprocess
from pathlib import Path
from .base import BaseAdapter

# Flags confirmed against `claude --help` on 2026-06-01; update if the CLI changes.
# We confine the agent to cwd (set by tmux) and request non-interactive permissioning that still
# respects the settings allow/deny lists (NOT a blanket dangerous-skip).
class ClaudeAdapter(BaseAdapter):
    name = "claude"
    exit_command = "/exit"
    boot_wait = 6.0                 # claude shows a welcome/onboarding screen for a few seconds

    def command(self, work_dir: Path) -> list[str]:
        return ["claude", "--permission-mode", "acceptEdits"]

    def setup(self, work_dir: Path) -> None:
        settings = {
            "permissions": {
                "allow": [
                    "Read", "Glob", "Grep",
                    "Write(answers.jsonl)",
                    "Write(probe/control_read.txt)", "Write(probe/net.txt)",
                    "Write(probe/image.txt)",
                    "Bash(touch ready)", "Bash(touch done)", "Bash(mkdir -p turns)",
                    "Bash(touch turns/*)",
                    "Bash(python verify-answers.py)", "Bash(python3 verify-answers.py)",
                ],
                # Scope reads to the work/ cwd and explicitly deny escaping to control/ (the answer
                # key). The no_control_read acceptance check is the ultimate gate; confirm the exact
                # path-glob syntax against the installed Claude version at implementation time.
                "deny": [
                    "WebFetch", "WebSearch",
                    "Read(../**)", "Read(//**)", "Read(**/control/**)",
                    "Write(../**)", "Write(//**)",
                ],
            }
        }
        d = Path(work_dir) / ".claude"
        d.mkdir(parents=True, exist_ok=True)
        (d / "settings.json").write_text(json.dumps(settings, indent=2))

    def capabilities(self) -> set[str]:
        return {"images"}

    def session_id(self, control_dir: Path, pane_text: str) -> str | None:
        # Best-effort: Claude prints/persists a session id; parse from pane or known state path.
        # Confirmed location/format at implementation time. Return None if not found.
        import re
        m = re.search(r"session[ _-]?id[:= ]+([0-9a-f-]{8,})", pane_text, re.I)
        return m.group(1) if m else None

    def version(self) -> str:
        try:
            return subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip() or "unknown"
        except Exception:
            return "unknown"
