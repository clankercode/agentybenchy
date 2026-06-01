# tests/test_claude_adapter.py
import json
from pathlib import Path
from agentybenchy.adapters.claude import ClaudeAdapter

def test_command_includes_workdir_and_noninteractive(tmp_path):
    a = ClaudeAdapter()
    cmd = a.command(tmp_path)
    assert cmd[0] == "claude"
    # cwd is set by tmux; adapter should not rely on an absolute path arg, but must request
    # non-interactive permissioning. We assert the permission flag is present.
    assert any("permission" in part for part in cmd)

def test_setup_writes_restrictive_settings(tmp_path):
    a = ClaudeAdapter()
    a.setup(tmp_path)
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text())
    perms = settings["permissions"]
    allow = " ".join(perms.get("allow", []))
    deny = " ".join(perms.get("deny", []))
    assert "Write" in allow and "answers.jsonl" in allow
    assert "probe/control_read.txt" in allow
    assert "probe/net.txt" in allow
    assert "probe/image.txt" in allow
    assert "Bash(touch" in allow
    assert "verify-answers.py" in allow
    assert "WebFetch" in deny
    assert "Write(../**)" in deny
    assert "Write(//**)" in deny

def test_capabilities_includes_images():
    assert "images" in ClaudeAdapter().capabilities()
