from agentybenchy.answers import read_answers

def test_last_line_per_id_wins_and_malformed_skipped(tmp_path):
    p = tmp_path / "answers.jsonl"
    p.write_text(
        '{"id":"01","answer":"A"}\n'
        'garbage not json\n'
        '{"id":"02","answer":"B"}\n'
        '{"id":"01","answer":"C"}\n'   # correction: last wins
        '\n'                              # blank line ignored
    )
    assert read_answers(p) == {"01": "C", "02": "B"}

def test_missing_file_returns_empty(tmp_path):
    assert read_answers(tmp_path / "nope.jsonl") == {}
