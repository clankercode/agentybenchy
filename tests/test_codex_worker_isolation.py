# tests/test_codex_worker_isolation.py
"""Per-worker CODEX_HOME isolation (Phase A, the CRITICAL correctness point): each worker's
CodexAdapter writes its trust entry into ITS OWN configured CODEX_HOME (not the ambient env) AND exports
that same home to the tmux child, so parallel workers never race on a shared config.toml."""
from pathlib import Path

from agentybenchy.adapters.codex import CodexAdapter


def test_for_worker_binds_codex_home_and_preserves_config():
    base = CodexAdapter(model="gpt-6", reasoning_effort="high", reset_cmd="/new")
    w = base.for_worker("/tmp/worker0/codex_home")
    assert isinstance(w, CodexAdapter)
    assert w.codex_home == Path("/tmp/worker0/codex_home")
    # config preserved across the clone
    assert w.model == "gpt-6" and w.reasoning_effort == "high" and w.reset_cmd == "/new"
    assert w.reset_command() == "/new"


def test_setup_writes_trust_to_configured_home_not_ambient(tmp_path, monkeypatch):
    ambient = tmp_path / "ambient_home"
    worker_home = tmp_path / "worker_home"
    # An ambient CODEX_HOME is set, but the configured per-worker home MUST win for the trust write.
    monkeypatch.setenv("CODEX_HOME", str(ambient))
    work = tmp_path / "w0_work"
    work.mkdir()
    adapter = CodexAdapter(codex_home=worker_home)
    adapter.setup(work)
    cfg = worker_home / "config.toml"
    assert cfg.exists()
    assert f'[projects."{work.resolve()}"]' in cfg.read_text()
    # the ambient home is untouched (no leakage)
    assert not (ambient / "config.toml").exists()


def test_env_exports_configured_codex_home(tmp_path):
    worker_home = tmp_path / "worker_home"
    adapter = CodexAdapter(codex_home=worker_home)
    assert adapter.env() == {"CODEX_HOME": str(worker_home)}


def test_env_is_empty_without_configured_home():
    # Template adapter (no per-worker home) exports nothing -> honours the ambient env (back-compat).
    assert CodexAdapter().env() == {}


def test_two_workers_get_disjoint_homes(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "ambient"))
    base = CodexAdapter()
    w0 = base.for_worker(tmp_path / "w0" / "codex_home")
    w1 = base.for_worker(tmp_path / "w1" / "codex_home")
    work0 = tmp_path / "work0"; work0.mkdir()
    work1 = tmp_path / "work1"; work1.mkdir()
    w0.setup(work0)
    w1.setup(work1)
    cfg0 = (tmp_path / "w0" / "codex_home" / "config.toml").read_text()
    cfg1 = (tmp_path / "w1" / "codex_home" / "config.toml").read_text()
    # each home trusts only its OWN work dir -> no cross-worker read-modify-write race
    assert f'[projects."{work0.resolve()}"]' in cfg0
    assert f'[projects."{work1.resolve()}"]' not in cfg0
    assert f'[projects."{work1.resolve()}"]' in cfg1
    assert f'[projects."{work0.resolve()}"]' not in cfg1
