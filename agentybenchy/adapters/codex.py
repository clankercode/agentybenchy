# agentybenchy/adapters/codex.py
from __future__ import annotations
import os
import re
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
        codex_home: Path | str | None = None,
    ) -> None:
        # Stored as instance attrs so a pilot can swap model/reasoning/reset without subclassing.
        self.model = model
        self.reasoning_effort = reasoning_effort
        self.reset_cmd = reset_cmd
        # Per-instance CODEX_HOME for worker isolation: when set, setup() writes the trust entry HERE
        # (not the ambient $CODEX_HOME) AND env() exports it to the tmux child, so parallel workers each
        # get their own trust store with no read-modify-write race. None -> honour ambient $CODEX_HOME.
        self.codex_home = Path(codex_home) if codex_home is not None else None

    def command(self, work_dir: Path) -> list[str]:
        """Codex launch argv: model + reasoning-effort flags PRECEDE the existing sandbox/approval
        confinement flags. Emits ``-m <model> -c model_reasoning_effort="<effort>"`` so the pilot runs
        gpt-5.5 at the configured reasoning effort while keeping workspace-write + never-approve.

        Also disables codex's startup update check (``check_for_update_on_startup=false``): the harness
        drives codex's interactive TUI over tmux, and the "Update available -> 1. Update now" modal
        would otherwise block boot (its DEFAULT action updates codex). Suppressing it via ``-c`` keeps
        the change contained to harness-launched codex (no global ~/.codex/config.toml mutation)."""
        return [
            "codex",
            "-m", self.model,
            "-c", f'model_reasoning_effort="{self.reasoning_effort}"',
            "-c", "check_for_update_on_startup=false",
            "--sandbox", "workspace-write",
            "--ask-for-approval", "never",
        ]

    def for_worker(self, codex_home: Path | str) -> "CodexAdapter":
        """Build a per-worker clone bound to its own CODEX_HOME (parallel isolation), preserving the
        model/reasoning/reset config. setup() then writes trust into THIS home and env() exports it to
        the worker's tmux child — no shared-config read-modify-write race across workers."""
        return CodexAdapter(model=self.model, reasoning_effort=self.reasoning_effort,
                            reset_cmd=self.reset_cmd, codex_home=codex_home)

    def reset_command(self) -> str | None:
        """The context-reset command injected BETWEEN items in session-isolated mode (default
        ``/clear``; configurable to ``/new`` via the ctor). Returns the configured reset command so the
        agent answers each question with a clean context (cross-item + cross-modality isolation)."""
        return self.reset_cmd

    # Marker tagging trust entries THIS adapter manages, so stale ones can be pruned without ever
    # touching the user's real [projects.*] entries.
    _TRUST_MARKER = "# agentybenchy-managed-trust (auto; safe to delete)"

    def _codex_home(self) -> Path:
        # The adapter's CONFIGURED home wins (worker isolation: trust write must land in the same home
        # exported to the tmux child); else honour the ambient $CODEX_HOME; else the user's ~/.codex.
        if self.codex_home is not None:
            return self.codex_home
        home = os.environ.get("CODEX_HOME")
        return Path(home) if home else Path.home() / ".codex"

    def _codex_config_path(self) -> Path:
        return self._codex_home() / "config.toml"

    def env(self) -> dict:
        # Export the configured CODEX_HOME to the tmux child so codex reads trust from the SAME store
        # setup() wrote (critical for per-worker isolation). No-op when unset (ambient env used).
        if self.codex_home is not None:
            return {"CODEX_HOME": str(self.codex_home)}
        return {}

    def setup(self, work_dir: Path) -> None:
        """Register ``work_dir`` as a TRUSTED codex project before launch.

        Codex refuses to start in an untrusted directory, instead showing an interactive
        "Do you trust the contents of this directory?" modal that blocks the tmux-driven harness. Trust
        is read ONLY from ``$CODEX_HOME/config.toml`` at startup — a ``-c`` override does NOT apply to
        the trust gate, and codex does not honour ancestor trust for non-git dirs — so each fresh temp
        ``work_dir`` must be registered exactly. ``setup`` runs on BOTH the acceptance and run launch
        paths, so writing the entry here covers every codex launch. Managed entries carry a marker;
        stale ones (dirs that no longer exist) are pruned on every call, keeping the user's real
        project-trust entries untouched and the managed set bounded."""
        cfg = self._codex_config_path()
        work = str(Path(work_dir).resolve())
        section = f'[projects."{work}"]'
        try:
            existing = cfg.read_text() if cfg.exists() else ""
        except OSError:
            existing = ""

        # Keep every line verbatim EXCEPT managed blocks whose dir no longer exists (and dedupe them).
        # A managed block is exactly three lines: marker / section / trust_level.
        lines = existing.splitlines()
        kept: list[str] = []
        seen_managed: set[str] = set()
        i = 0
        while i < len(lines):
            if lines[i].strip() == self._TRUST_MARKER:
                block = lines[i:i + 3]
                d = None
                if len(block) >= 2:
                    m = re.match(r'\[projects\."(.*)"\]$', block[1].strip())
                    d = m.group(1) if m else None
                if d and Path(d).exists() and d not in seen_managed:
                    seen_managed.add(d)
                    kept.extend(block)
                i += 3
                continue
            kept.append(lines[i])
            i += 1

        if not any(ln.strip() == section for ln in kept):  # not already trusted (by user or us)
            if kept and kept[-1].strip() != "":
                kept.append("")
            kept.extend([self._TRUST_MARKER, section, 'trust_level = "trusted"'])

        text = "\n".join(kept)
        if not text.endswith("\n"):
            text += "\n"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(text)

    def capabilities(self) -> set[str]:
        return {"images"}

    def session_id(self, control_dir: Path, pane_text: str) -> str | None:
        import re
        m = re.search(r"session[ _-]?id[:= ]+([0-9a-fA-F-]{8,})", pane_text)
        return m.group(1) if m else None

    # Shell-prompt signatures: if the pane's last non-blank line looks like a bare shell prompt, codex's
    # TUI exited and the pane fell back to a shell — the agent is dead even though tmux is still alive.
    _SHELL_PROMPT = re.compile(r"[$#%❯>]\s*$")

    def is_dead(self, session: str) -> bool:
        """Codex is dead if its tmux session vanished OR its TUI fell back to a shell prompt (the pane's
        last non-blank line is a bare prompt) — i.e. codex exited/crashed and a shell is now sitting
        there. capture-pane is a pure read (no client attach), so this never perturbs a live run."""
        from .. import tmux
        if not tmux.has_session(session):
            return True
        try:
            pane = tmux.capture_pane(session)
        except Exception:
            return True
        lines = [ln for ln in pane.splitlines() if ln.strip()]
        if not lines:
            return False
        return bool(self._SHELL_PROMPT.search(lines[-1]))

    def version(self) -> str:
        try:
            return subprocess.run(["codex", "--version"], capture_output=True, text=True).stdout.strip() or "unknown"
        except Exception:
            return "unknown"
