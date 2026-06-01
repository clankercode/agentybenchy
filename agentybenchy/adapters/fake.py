# agentybenchy/adapters/fake.py
from __future__ import annotations
import json, sys, tempfile
from pathlib import Path
from .base import BaseAdapter

class FakeAdapter(BaseAdapter):
    name = "fake"
    exit_command = "/exit"

    def __init__(self, plan: list[dict], mode: str = "session"):
        self.plan = plan
        self.mode = mode                       # "session" -> touch turns/<id>; "per-item" -> touch done
        self._plan_file = Path(tempfile.mkstemp(suffix="-aby-plan.json")[1])
        self._plan_file.write_text(json.dumps(plan))

    def env(self) -> dict:
        return {"ABY_FAKE_PLAN": str(self._plan_file), "ABY_FAKE_MODE": self.mode}

    def command(self, work_dir: Path) -> list[str]:
        agent = Path(__file__).resolve().parent.parent / "_fake_agent.py"
        return [sys.executable, "-u", str(agent)]

    def capabilities(self) -> set[str]:
        return {"images"}

    def is_idle(self, session: str) -> bool:
        return True

    def version(self) -> str:
        return "fake-0.1"
