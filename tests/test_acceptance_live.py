# tests/test_acceptance_live.py
import shutil
import pytest
pytestmark = pytest.mark.real_cli   # excluded by default (costs money / needs real CLI)

@pytest.mark.parametrize("agent", ["claude", "codex"])
@pytest.mark.parametrize("mode", ["session", "per-item"])
def test_real_adapter_passes_acceptance(agent, mode, tmp_path):
    if not shutil.which(agent):
        pytest.skip(f"{agent} CLI not installed")
    from agentybenchy.capabilities import run_acceptance
    from agentybenchy.adapters.claude import ClaudeAdapter
    from agentybenchy.adapters.codex import CodexAdapter
    adapter = {"claude": ClaudeAdapter, "codex": CodexAdapter}[agent]()
    results = run_acceptance(adapter, base_dir=tmp_path, mode=mode)
    assert all(results.values()), f"acceptance failures ({mode}): {results}"
