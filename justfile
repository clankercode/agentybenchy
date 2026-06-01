# agentybenchy tasks
default:
    @just --list

install:
    python -m venv .venv && .venv/bin/pip install -e '.[dev]'

# unit tests only (integration excluded by pyproject addopts)
test:
    .venv/bin/pytest

# include integration tests (real CLIs / network)
test-all:
    .venv/bin/pytest -m ''

check-adapter agent:
    .venv/bin/aby check-adapter {{agent}}
