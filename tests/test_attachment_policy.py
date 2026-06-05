# tests/test_attachment_policy.py
"""Phase D — attachment policy: symlink (default) / keep / delete, plus the --keep-attachments alias.

Unit tests over `apply_attachment_policy` (no tmux): they stage real attachment bytes into a run dir,
apply each policy, and assert the resulting work-dir + images-store state."""
import json
from pathlib import Path

import pytest

from agentybenchy.models import Attachment, Item
from agentybenchy.rundir import create_run, stage_attachments
from agentybenchy.runner import RunOptions, apply_attachment_policy, attachment_policy


def _staged_run(tmp_path, mode="session", n=2):
    src = tmp_path / "src.png"
    src.write_bytes(b"\x89PNG-real-bytes")
    items = [Item(id=f"{i:02d}", prompt="p",
                  attachments=(Attachment(source=str(src), rel=f"attachments/q{i:02d}.png"),))
             for i in range(1, n + 1)]
    rp = create_run(tmp_path / "runs", "tiny", "fake", "20260601T000000Z")
    if mode == "session":
        stage_attachments(rp.work_paths(), items)
    else:
        for it in items:
            wp = rp.work_paths(it.id)
            wp.root.mkdir(parents=True, exist_ok=True)
            stage_attachments(wp, [it])
    return rp, items, src


def test_policy_resolution_keep_alias():
    assert attachment_policy(RunOptions(attachments="symlink")) == "symlink"
    assert attachment_policy(RunOptions(attachments="delete")) == "delete"
    assert attachment_policy(RunOptions(attachments="keep")) == "keep"
    # legacy --keep-attachments forces keep regardless of the attachments field
    assert attachment_policy(RunOptions(keep_attachments=True, attachments="delete")) == "keep"


def test_unknown_policy_raises():
    with pytest.raises(ValueError):
        attachment_policy(RunOptions(attachments="bogus"))


def test_keep_leaves_real_files(tmp_path):
    rp, items, _src = _staged_run(tmp_path)
    apply_attachment_policy(rp, items, RunOptions(mode="session", attachments="keep"))
    f = rp.work_paths().root / "attachments" / "q01.png"
    assert f.is_file() and not f.is_symlink()
    assert f.read_bytes() == b"\x89PNG-real-bytes"
    assert not rp.images.exists()


def test_delete_rmtrees_attachments(tmp_path):
    rp, items, _src = _staged_run(tmp_path)
    apply_attachment_policy(rp, items, RunOptions(mode="session", attachments="delete"))
    assert not rp.work_paths().attachments.exists()
    assert not rp.images.exists()


def test_symlink_moves_to_images_and_leaves_symlink(tmp_path):
    rp, items, _src = _staged_run(tmp_path)
    apply_attachment_policy(rp, items, RunOptions(mode="session", attachments="symlink"))
    for it in items:
        work_path = rp.work_paths().root / "attachments" / f"q{it.id}.png"
        durable = rp.images / it.id / "attachments" / f"q{it.id}.png"
        # durable store holds the REAL bytes...
        assert durable.is_file() and not durable.is_symlink()
        assert durable.read_bytes() == b"\x89PNG-real-bytes"
        # ...and the work-dir entry is now a symlink resolving INTO <ts>/images/
        assert work_path.is_symlink()
        assert work_path.resolve() == durable.resolve()
        assert rp.images in work_path.resolve().parents


def test_symlink_is_idempotent(tmp_path):
    rp, items, _src = _staged_run(tmp_path)
    opts = RunOptions(mode="session", attachments="symlink")
    apply_attachment_policy(rp, items, opts)
    apply_attachment_policy(rp, items, opts)   # second apply must not error or double-move
    work_path = rp.work_paths().root / "attachments" / "q01.png"
    assert work_path.is_symlink()
    assert work_path.resolve().read_bytes() == b"\x89PNG-real-bytes"


def test_symlink_per_item_mode(tmp_path):
    rp, items, _src = _staged_run(tmp_path, mode="per-item")
    apply_attachment_policy(rp, items, RunOptions(mode="per-item", attachments="symlink"))
    for it in items:
        work_path = rp.work_paths(it.id).root / "attachments" / f"q{it.id}.png"
        durable = rp.images / it.id / "attachments" / f"q{it.id}.png"
        assert work_path.is_symlink() and durable.is_file()
        assert work_path.resolve() == durable.resolve()
