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

def test_command_includes_model_and_reasoning_flags(tmp_path):
    # Pilot config: gpt-5.5 at MEDIUM reasoning -> `-m gpt-5.5 -c model_reasoning_effort="medium"`.
    cmd = CodexAdapter().command(tmp_path)
    assert "-m" in cmd
    assert cmd[cmd.index("-m") + 1] == "gpt-5.5"
    assert "-c" in cmd
    assert 'model_reasoning_effort="medium"' in cmd
    # the existing confinement flags survive alongside the new flags
    joined = " ".join(cmd)
    assert "workspace-write" in joined and "never" in joined

def test_command_model_and_reasoning_are_parameterizable(tmp_path):
    cmd = CodexAdapter(model="gpt-6", reasoning_effort="high").command(tmp_path)
    assert cmd[cmd.index("-m") + 1] == "gpt-6"
    assert 'model_reasoning_effort="high"' in cmd

def test_reset_command_defaults_to_clear():
    assert CodexAdapter().reset_command() == "/clear"

def test_reset_command_is_configurable():
    assert CodexAdapter(reset_cmd="/new").reset_command() == "/new"
