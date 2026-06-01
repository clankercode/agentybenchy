import json, subprocess, sys
from pathlib import Path
from agentybenchy.verify_answers import verify

SCHEMA = {"allowed_ids": ["01", "02"], "allowed_answers": ["A", "B", "C"]}

def test_valid_passes(tmp_path):
    p = tmp_path / "answers.jsonl"
    p.write_text('{"id":"01","answer":"A"}\n{"id":"02","answer":"B"}\n')
    r = verify(p, SCHEMA)
    assert r.ok is True and r.errors == [] and r.missing == []

def test_bad_id_and_bad_answer_fail(tmp_path):
    p = tmp_path / "answers.jsonl"
    p.write_text('{"id":"99","answer":"A"}\n{"id":"02","answer":"Z"}\n')
    r = verify(p, SCHEMA)
    assert r.ok is False
    assert any("99" in e for e in r.errors)
    assert any("Z" in e for e in r.errors)

def test_missing_reported_duplicates_are_info_not_failure(tmp_path):
    p = tmp_path / "answers.jsonl"
    p.write_text('{"id":"01","answer":"A"}\n{"id":"01","answer":"C"}\n')  # dup correction
    r = verify(p, SCHEMA)
    assert "02" in r.missing
    assert "01" in r.duplicates
    assert r.ok is False  # because 02 is missing
    p2 = tmp_path / "a2.jsonl"
    p2.write_text('{"id":"01","answer":"A"}\n{"id":"01","answer":"C"}\n{"id":"02","answer":"B"}\n')
    r2 = verify(p2, SCHEMA)
    assert r2.ok is True and "01" in r2.duplicates

def test_cli_reads_local_schema_and_answers(tmp_path):
    (tmp_path / "schema.json").write_text(json.dumps(SCHEMA))
    (tmp_path / "answers.jsonl").write_text('{"id":"01","answer":"A"}\n{"id":"02","answer":"B"}\n')
    proc = subprocess.run([sys.executable, "-m", "agentybenchy.verify_answers"],
                          cwd=tmp_path, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
