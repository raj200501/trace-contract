"""The commands that a reader copies from the documentation, and what the documentation says about running them.

* Every command of a ``bash`` block, or of a block with no language, in the README, ``CONTRIBUTING.md``,
  ``RELEASING.md``, ``paper/README.md`` and ``docs/*.md`` runs the package's programs from the virtual environment
  that the README's install makes (``.venv/bin/tracecontract``, ``.venv/bin/python``): a reader's shell has no
  activated environment, so a bare ``tracecontract`` is not found (exit status 127). The decision log, the internal
  review and the research notes are records, not instructions, and are left out.
* ``docs/reproduce.md`` counts the tests that skip without ``pdflatex``; the count is that of the tests that carry
  the skip.

Offline; reads the documents and the test files only.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
RECORDS = {"docs/decision_log.md", "docs/internal_review.md"}
DOCS = sorted({"README.md", "CONTRIBUTING.md", "RELEASING.md", "paper/README.md",
               *(p.relative_to(REPO).as_posix() for p in (REPO / "docs").glob("*.md"))} - RECORDS)
BLOCK = re.compile(r"^ *```(\w*)\n(.*?)^ *```", re.M | re.S)
# A program of the package's environment started without its path: at the start of a line or after ; & | or (.
# The interpreter that makes the environment (python3 -m venv, where uv is missing) is not one of them.
BARE = re.compile(r"(?:^|[;&|(]\s*)(tracecontract|python3?|pytest|ruff)\s(?!-m venv\b)")


def _command_lines(doc: str) -> list[str]:
    text = (REPO / doc).read_text(encoding="utf-8")
    return [line.strip() for lang, body in BLOCK.findall(text) if lang in ("bash", "") for line in body.splitlines()]


def test_the_documents_checked_are_the_ones_a_reader_runs_commands_from():
    assert {"README.md", "docs/benchmark.md", "docs/reproduce.md", "docs/human_review.md", "RELEASING.md"} <= set(DOCS)
    assert not RECORDS & set(DOCS) and not any(d.startswith("docs/research/") for d in DOCS)


@pytest.mark.parametrize("doc", DOCS)
def test_every_command_block_runs_the_environments_programs_by_their_path(doc):
    bare = [line for line in _command_lines(doc) if BARE.search(line)]
    assert bare == [], f"{doc}: write .venv/bin/<program>, as the README's install makes it: {bare}"


@pytest.mark.parametrize("line, bare", [
    ("tracecontract bench-score results/runs/fresh-v1/results.jsonl", True),
    (".venv/bin/tracecontract bench-score results/runs/fresh-v1/results.jsonl", False),
    ("cd paper && python make_tables.py", True),
    ("for t in CS-01; do .venv/bin/tracecontract snapshot tasks/$t; done", False),
    ("d=$(mktemp -d) && .venv/bin/python -m pytest -q", False),
    ("uv pip install --python .venv/bin/python -c constraints.txt ruff", False),
    ("sudo apt-get install --no-install-recommends texlive-base", False),
    ("python3 -m venv .venv && .venv/bin/python -m pip install -e .", False),
    ("python3 -m pytest -q", True),
])
def test_what_counts_as_a_bare_program(line, bare):
    assert bool(BARE.search(line)) is bare


def _tests_in(path: Path) -> list[ast.FunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    for c in (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.startswith("Test")):
        found += [n for n in c.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    return found


def test_the_reproduce_pages_count_of_the_tests_that_need_pdflatex():
    figures, template = REPO / "tests" / "test_make_figures.py", REPO / "tests" / "test_natural_template.py"
    text = figures.read_text(encoding="utf-8")
    assert 'pytestmark = pytest.mark.skipif(shutil.which("pdflatex") is None' in text  # the whole module skips
    assert "parametrize" not in text  # so each test function is one test
    n_figures = len(_tests_in(figures))
    marked = [f for f in _tests_in(template) if any(isinstance(d, ast.Name) and d.id == "needs_pdflatex"
                                                     for d in f.decorator_list)]
    assert 'needs_pdflatex = pytest.mark.skipif(shutil.which("pdflatex") is None' in template.read_text(encoding="utf-8")
    doc = " ".join((REPO / "docs" / "reproduce.md").read_text(encoding="utf-8").split())
    assert (f"Without `pdflatex`, {n_figures + len(marked)} more skip: the {n_figures} tests of "
            f"`tests/test_make_figures.py` and {len(marked)} of `tests/test_natural_template.py`") in doc
