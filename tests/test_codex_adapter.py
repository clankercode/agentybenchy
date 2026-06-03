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

def test_command_disables_startup_update_check(tmp_path):
    # The harness drives codex's interactive TUI over tmux; codex's "Update available -> 1. Update now"
    # startup modal would otherwise block boot (and its DEFAULT action updates codex). The adapter must
    # pass `-c check_for_update_on_startup=false` so codex boots straight to a usable prompt.
    cmd = CodexAdapter().command(tmp_path)
    assert "check_for_update_on_startup=false" in cmd

def test_setup_writes_trust_entry(tmp_path, monkeypatch):
    # setup() must register the work_dir as a trusted codex project so codex doesn't block on the
    # "Do you trust this directory?" modal. CODEX_HOME redirect keeps the real ~/.codex untouched.
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codexhome"))
    work = tmp_path / "work"; work.mkdir()
    CodexAdapter().setup(work)
    cfg = (tmp_path / "codexhome" / "config.toml").read_text()
    assert f'[projects."{work.resolve()}"]' in cfg
    assert 'trust_level = "trusted"' in cfg

def test_setup_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codexhome"))
    work = tmp_path / "work"; work.mkdir()
    a = CodexAdapter()
    a.setup(work); a.setup(work)
    cfg = (tmp_path / "codexhome" / "config.toml").read_text()
    assert cfg.count(f'[projects."{work.resolve()}"]') == 1

def test_setup_prunes_stale_managed_but_keeps_user_entries(tmp_path, monkeypatch):
    home = tmp_path / "codexhome"; home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    cfg = home / "config.toml"
    stale = tmp_path / "gone"          # never created -> a stale managed entry
    user_real = tmp_path / "realproj"; user_real.mkdir()
    marker = CodexAdapter._TRUST_MARKER
    cfg.write_text(
        f'[projects."{user_real}"]\ntrust_level = "trusted"\n\n'
        f'{marker}\n[projects."{stale}"]\ntrust_level = "trusted"\n'
    )
    work = tmp_path / "work"; work.mkdir()
    CodexAdapter().setup(work)
    out = cfg.read_text()
    assert f'[projects."{user_real}"]' in out             # user's real entry preserved
    assert f'[projects."{stale}"]' not in out             # stale managed entry pruned
    assert f'[projects."{work.resolve()}"]' in out        # fresh work_dir trusted

def test_reset_command_defaults_to_clear():
    assert CodexAdapter().reset_command() == "/clear"

def test_reset_command_is_configurable():
    assert CodexAdapter(reset_cmd="/new").reset_command() == "/new"
