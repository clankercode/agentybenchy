# tests/test_base_adapter.py
from agentybenchy.adapters.base import BaseAdapter

class Dummy(BaseAdapter):
    name = "dummy"
    exit_command = "/exit"
    def command(self, work_dir): return ["true"]

def test_defaults():
    d = Dummy()
    assert d.capabilities() == set()
    assert d.session_id("/control", "some pane text") is None
    assert d.version() == "unknown"

def test_is_idle_compares_two_captures(monkeypatch):
    d = Dummy()
    seq = iter(["frame-A", "frame-A"])     # unchanged between captures -> idle
    monkeypatch.setattr("agentybenchy.adapters.base.tmux.capture_pane", lambda name: next(seq))
    monkeypatch.setattr("agentybenchy.adapters.base.time.sleep", lambda s: None)
    assert d.is_idle("sess") is True

def test_is_idle_false_when_changing(monkeypatch):
    d = Dummy()
    seq = iter(["frame-A", "frame-B"])     # changed -> busy
    monkeypatch.setattr("agentybenchy.adapters.base.tmux.capture_pane", lambda name: next(seq))
    monkeypatch.setattr("agentybenchy.adapters.base.time.sleep", lambda s: None)
    assert d.is_idle("sess") is False
