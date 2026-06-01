# tests/test_tmux.py
import shutil, time
import pytest
from agentybenchy import tmux

pytestmark = pytest.mark.integration

@pytest.fixture
def have_tmux():
    if not shutil.which("tmux"):
        pytest.skip("tmux not installed")

def test_inject_roundtrip_multiline_quotes_spaces(have_tmux, tmp_path):
    name = "aby-test-roundtrip"
    out = tmp_path / "out.txt"
    # session runs a shell that reads one heredoc-terminated blob and writes it to a file
    argv = ["bash", "-lc", f"cat > {out}"]
    tmux.new_session(name, cwd=tmp_path, argv=argv)
    try:
        msg = 'line one with "quotes"\npath with spaces: attachments/q 01.png\nlast'
        tmux.inject(name, msg)
        time.sleep(0.5)
        # send EOF so cat flushes
        import subprocess
        subprocess.run(["tmux", "send-keys", "-t", name, "C-d"], check=True)
        time.sleep(0.3)
        assert out.read_text().rstrip("\n") == msg
    finally:
        if tmux.has_session(name):
            tmux.kill_session(name)

def test_has_session_false_after_kill(have_tmux, tmp_path):
    name = "aby-test-kill"
    tmux.new_session(name, cwd=tmp_path, argv=["bash", "-lc", "sleep 60"])
    assert tmux.has_session(name)
    tmux.kill_session(name)
    assert not tmux.has_session(name)

def test_env_reaches_the_pane(have_tmux, tmp_path):
    # regression: env must reach the PANE process, not just the tmux client
    name = "aby-test-env"
    out = tmp_path / "env.txt"
    argv = ["bash", "-lc", f"printf '%s' \"$ABY_TEST_VAR\" > {out}"]
    tmux.new_session(name, cwd=tmp_path, argv=argv, env={"ABY_TEST_VAR": "hello-pane"})
    try:
        for _ in range(40):
            if out.exists() and out.read_text():
                break
            time.sleep(0.1)
        assert out.read_text() == "hello-pane"
    finally:
        if tmux.has_session(name):
            tmux.kill_session(name)
