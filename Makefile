# The setup and the offline checks of docs/reproduce.md.
#
#   make setup        the virtual environment .venv (with uv, or with python3 -m venv and pip where uv is missing) and
#                     the four base snapshots; needs PyPI and github.com
#   make check        every offline check, the offline test suite included (scripts/check_all.py, about 3 minutes
#                     on 4 CPUs)
#   make check-quick  the same without the test suite (about 2 minutes)
#   make lint         ruff with the configuration in pyproject.toml (the dev extra installs it; under a second)
#
# Each check prints one line: PASS, FAIL or SKIP, its duration and the command that reruns it.

PYTHON ?= .venv/bin/python
TASKS := CS-01 CS-02 CS-03 CS-04

.PHONY: help setup check check-quick lint

help:
	@sed -n 's/^#   //p' Makefile

setup:
	@if [ -x .venv/bin/python ]; then echo "keeping the existing .venv"; \
	elif command -v uv >/dev/null 2>&1; then uv venv --python 3.13 .venv; \
	else python3 -m venv .venv; fi
	@if command -v uv >/dev/null 2>&1; then \
	  echo 'uv pip install --python .venv/bin/python -c constraints.txt -e ".[dev,data]"'; \
	  uv pip install --python .venv/bin/python -c constraints.txt -e ".[dev,data]"; \
	else \
	  echo '.venv/bin/python -m pip install -c constraints.txt -e ".[dev,data]"'; \
	  .venv/bin/python -m pip install -c constraints.txt -e ".[dev,data]"; \
	fi
	for t in $(TASKS); do .venv/bin/tracecontract snapshot tasks/$$t || exit 1; done

check:
	@command -v $(PYTHON) >/dev/null 2>&1 || { echo "$(PYTHON) not found: run make setup first" >&2; exit 1; }
	$(PYTHON) scripts/check_all.py

check-quick:
	@command -v $(PYTHON) >/dev/null 2>&1 || { echo "$(PYTHON) not found: run make setup first" >&2; exit 1; }
	$(PYTHON) scripts/check_all.py --quick

lint:
	@$(PYTHON) -m ruff --version >/dev/null 2>&1 || { echo "no ruff for $(PYTHON): run make setup (the dev extra)" >&2; exit 1; }
	$(PYTHON) -m ruff check --no-cache src tests scripts paper
