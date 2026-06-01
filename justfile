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
