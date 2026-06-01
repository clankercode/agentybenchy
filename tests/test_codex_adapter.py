# tests/test_codex_adapter.py
from pathlib import Path
from agentybenchy.adapters.codex import CodexAdapter

def test_command_is_sandboxed_workspace_write(tmp_path):
    cmd = CodexAdapter().command(tmp_path)
    assert cmd[0] == "codex"
    joined = " ".join(cmd)
    assert "workspace-write" in joined
    assert "never" in joined   # --ask-for-approval never

def test_capabilities_includes_images():
    assert "images" in CodexAdapter().capabilities()
