# tests/test_rundir.py
import json
from pathlib import Path
from agentybenchy.models import Attachment, Item, AnswerSchema
from agentybenchy.rundir import RunPaths, WorkPaths, create_run, stage_attachments, write_public_artifacts, write_task_json

def test_workpaths_layout(tmp_path):
    wp = WorkPaths(root=tmp_path / "work")
    assert wp.attachments == tmp_path / "work" / "attachments"
    assert wp.answers.name == "answers.jsonl"
    assert wp.schema.name == "schema.json"
    assert wp.verifier.name == "verify-answers.py"
    assert wp.turn("01") == tmp_path / "work" / "turns" / "01"

def test_runpaths_control_and_work_are_disjoint(tmp_path):
    rp = create_run(tmp_path, "iq", "fake", "20260601T000000Z")
    assert rp.control.is_dir() and rp.work.is_dir()
    # control is NOT under work (trust boundary)
    assert rp.control not in rp.work.parents and rp.work not in rp.control.parents
    assert rp.task_json == rp.control / "task.json"
    assert rp.prompt == rp.control / "prompt.txt"
    assert rp.work_paths().root == rp.work
    assert rp.work_paths("01").root == rp.work / "items" / "01"

def test_stage_attachments_copies_and_verifies(tmp_path):
    src = tmp_path / "src.png"; src.write_bytes(b"\x89PNG")
    wp = WorkPaths(root=tmp_path / "work"); wp.root.mkdir()
    items = [Item(id="01", prompt="p", attachments=(Attachment(source=str(src), rel="attachments/q01.png"),))]
    stage_attachments(wp, items)
    assert (wp.attachments / "q01.png").read_bytes() == b"\x89PNG"

def test_stage_missing_attachment_raises(tmp_path):
    wp = WorkPaths(root=tmp_path / "work"); wp.root.mkdir()
    items = [Item(id="01", prompt="p", attachments=(Attachment(source=str(tmp_path/"nope.png"), rel="attachments/x.png"),))]
    try:
        stage_attachments(wp, items)
        assert False, "expected FileNotFoundError"
    except FileNotFoundError:
        pass

def test_stage_attachments_rejects_paths_outside_work(tmp_path):
    src = tmp_path / "src.png"; src.write_bytes(b"\x89PNG")
    wp = WorkPaths(root=tmp_path / "work"); wp.root.mkdir()

    for rel in ("../escaped.txt", str(tmp_path / "absolute.png")):
        items = [Item(id="01", prompt="p", attachments=(Attachment(source=str(src), rel=rel),))]
        try:
            stage_attachments(wp, items)
            assert False, f"expected ValueError for {rel!r}"
        except ValueError:
            pass

    assert not (tmp_path / "escaped.txt").exists()
    assert not (tmp_path / "absolute.png").exists()

def test_public_artifacts_have_no_expected(tmp_path):
    wp = WorkPaths(root=tmp_path / "work"); wp.root.mkdir()
    schema = AnswerSchema(allowed_ids=("01",), allowed_answers=("A", "B"))
    write_public_artifacts(wp, schema)
    data = json.loads(wp.schema.read_text())
    assert data == {"allowed_ids": ["01"], "allowed_answers": ["A", "B"]}
    assert wp.verifier.exists()
    assert "expected" not in wp.verifier.read_text().lower()

def test_task_json_contains_expected_in_control(tmp_path):
    rp = create_run(tmp_path, "iq", "fake", "20260601T000000Z")
    items = [Item(id="01", prompt="p", expected="C")]
    write_task_json(rp, items, extra_instructions="be careful")
    data = json.loads(rp.task_json.read_text())
    assert data["items"][0]["expected"] == "C"
    assert data["extra_instructions"] == "be careful"
