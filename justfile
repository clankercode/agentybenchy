# agentybenchy tasks
default:
    @just --list

install:
    python -m venv .venv && .venv/bin/pip install -e '.[dev]'

# unit tests only (integration + real_cli excluded by pyproject addopts)
test:
    .venv/bin/pytest

# unit + tmux integration tests (no LLM, no cost)
test-int:
    .venv/bin/pytest -m 'integration'

# paid real-CLI end-to-end tests (COSTS MONEY) — opt-in only
test-real:
    .venv/bin/pytest -m 'real_cli'

check-adapter agent:
    .venv/bin/aby check-adapter {{agent}}

# launch the live Textual TUI against a tiny built-in demo benchmark (fake agent; needs tmux, no cost)
# pass extra flags through, e.g. `just demo --plain` or `just demo --skip-acceptance`
demo *ARGS:
    .venv/bin/aby run agentybenchy.demo:build --agent fake \
      --fake-plan "$(.venv/bin/python -c 'import agentybenchy.demo as d, json; print(json.dumps(d.fake_plan()))')" \
      {{ARGS}}
