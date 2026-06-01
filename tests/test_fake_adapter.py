# tests/test_fake_adapter.py
import json, os
from pathlib import Path
from agentybenchy.adapters.fake import FakeAdapter

def test_fake_adapter_command_and_capabilities(tmp_path):
    plan = [{"id": "01", "answer": "C"}, {"id": "02", "answer": "A"}]
    a = FakeAdapter(plan=plan)
    cmd = a.command(tmp_path)
    assert cmd[0].endswith("python") or "python" in cmd[0] or cmd[0] == "python3" or cmd[0] == os.sys.executable
    assert any("_fake_agent" in part for part in cmd)
    assert "images" in a.capabilities()
    assert a.is_idle("anything") is True   # fake is always idle
    # the plan is exposed via env so the launched script can read it
    env = a.env()
    assert json.loads(Path(env["ABY_FAKE_PLAN"]).read_text()) == plan
