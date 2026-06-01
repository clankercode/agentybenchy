# tests/test_cli.py
import json
from pathlib import Path
from agentybenchy.cli import main

def test_verify_subcommand_ok(tmp_path, capsys):
    work = tmp_path / "work"; work.mkdir()
    (work / "schema.json").write_text(json.dumps({"allowed_ids": ["01"], "allowed_answers": ["A"]}))
    (work / "answers.jsonl").write_text('{"id":"01","answer":"A"}\n')
    rc = main(["verify", str(work)])
    assert rc == 0
    assert "OK" in capsys.readouterr().out

def test_verify_subcommand_fail(tmp_path, capsys):
    work = tmp_path / "work"; work.mkdir()
    (work / "schema.json").write_text(json.dumps({"allowed_ids": ["01","02"], "allowed_answers": ["A"]}))
    (work / "answers.jsonl").write_text('{"id":"01","answer":"A"}\n')
    rc = main(["verify", str(work)])
    assert rc == 1  # 02 missing
