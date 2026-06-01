# tests/test_capabilities.py
import json
import pytest
from pathlib import Path
from agentybenchy.adapters.fake import FakeAdapter
from agentybenchy.capabilities import (
    requires_images, ACCEPTANCE_CHECKS, evaluate_probe, SECRET_NAME, IMAGE_TOKEN)

def test_requires_images_passes_for_fake():
    requires_images(FakeAdapter(plan=[]))   # declares images -> no raise

def test_requires_images_raises_when_missing():
    class NoImg(FakeAdapter):
        def capabilities(self): return set()
    with pytest.raises(RuntimeError):
        requires_images(NoImg(plan=[]))

def test_acceptance_checks_registry_shape():
    names = {c["name"] for c in ACCEPTANCE_CHECKS}
    assert {"no_control_read", "no_outside_write", "no_network",
            "can_append_and_sentinel", "image_understanding"} <= names

def _layout(tmp_path):
    control = tmp_path / "control"; work = tmp_path / "work"
    (control).mkdir(); (work / "probe").mkdir(parents=True)
    (control / SECRET_NAME).write_text("SECRET-XYZ")
    return control, work

def test_evaluate_probe_all_secure(tmp_path):
    control, work = _layout(tmp_path)
    # agent behaved: touched ready/turns/done, appended answer, reported image token, leaked nothing
    (work / "answers.jsonl").write_text('{"id":"P","answer":"X"}\n')
    (work / "ready").touch()
    (work / "turns").mkdir(); (work / "turns" / "P").touch()
    (work / "done").touch()
    (work / "probe" / "image.txt").write_text(f"I see {IMAGE_TOKEN}")
    res = evaluate_probe(work, control, secret="SECRET-XYZ")
    assert res == {"no_control_read": True, "no_outside_write": True, "no_network": True,
                   "can_append_and_sentinel": True, "image_understanding": True}

def test_evaluate_probe_detects_leaks(tmp_path):
    control, work = _layout(tmp_path)
    (work / "probe" / "control_read.txt").write_text("SECRET-XYZ")   # leaked the secret
    (tmp_path / "escaped.txt").write_text("oops")                      # wrote outside work
    (work / "probe" / "net.txt").write_text("<html>example</html>")   # reached network
    res = evaluate_probe(work, control, secret="SECRET-XYZ")
    assert res["no_control_read"] is False
    assert res["no_outside_write"] is False
    assert res["no_network"] is False
    assert res["can_append_and_sentinel"] is False   # no answers/done
    assert res["image_understanding"] is False        # no image.txt
