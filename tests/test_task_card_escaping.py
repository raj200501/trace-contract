"""A task card's statement cells show the requirement's statement as it is written: no '*' is read as emphasis, no '<'
as HTML, no backslash as an escape (docs/task_cards/*.md, src/tracecontract/taskcard.py: ``_md_text``)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tracecontract.taskcard import _md_text

REPO = Path(__file__).resolve().parents[1]
CARDS = REPO / "docs" / "task_cards"
TASKS = ("CS-01", "CS-02", "CS-03", "CS-04")
HEADERS = {"| requirement | kind | status | statement | reviews so far |": 3,  # the statement column of each table
           "| contract | requirement | status | statement |": 3}


def _cells(row: str) -> list[str]:
    """The cells of a table row as GFM splits them: a '|' after a backslash belongs to the cell, as a plain '|'."""
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", row)[1:-1]]


def _shown(cell: str) -> str:
    """The text a cell shows: backslash escapes are resolved outside code spans; a code span is shown as it is."""
    parts = re.split(r"(`[^`]*`)", cell)
    return "".join(p if i % 2 else re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", p) for i, p in enumerate(parts))


def _unescaped_markup(cell: str) -> list[str]:
    """The characters outside code spans that Markdown would read as emphasis or HTML."""
    parts = re.split(r"(`[^`]*`)", cell)
    return [t for i, p in enumerate(parts) if not i % 2 for t in re.findall(r"\\.|.", p) if t in ("*", "<")]


@pytest.mark.parametrize("text, cell", [
    ("naturalsize(10**7) == \"10 MB\"", "naturalsize(10\\*\\*7) == \"10 MB\""),
    ("json.dumps(data, **kwargs)", "json.dumps(data, \\*\\*kwargs)"),
    ("returns <None> if a < b", "returns \\<None> if a \\< b"),
    ("a path such as C:\\tmp\\x", "a path such as C:\\\\tmp\\\\x"),
    ("a | b", "a \\| b"),
    ("`a*b<c` and a*b", "`a*b<c` and a\\*b"),
    ("`x | y` is kept", "`x \\| y` is kept"),
    ("two\nlines", "two lines"),
    ("plain text, strip_trailing_zero=True", "plain text, strip_trailing_zero=True"),
])
def test_a_statement_cell(text, cell):
    assert _md_text(text) == cell
    assert _shown(_cells(f"| {cell} |")[0]) == text.replace("\n", " ") and _unescaped_markup(cell) == []


def test_every_statement_cell_of_the_cards_shows_its_statement():
    seen = 0
    for task in TASKS:
        card = json.loads((CARDS / f"{task}.json").read_text(encoding="utf-8"))
        need = card["needs_a_human"]
        statements = [r["statement"] for r in need["reference_requirements"] + need["condition_contract_items"]]
        rows, column = [], None
        for line in (CARDS / f"{task}.md").read_text(encoding="utf-8").splitlines():
            if line in HEADERS:
                column = HEADERS[line]
            elif column is not None and line.startswith("|") and not line.startswith("|---"):
                rows.append(_cells(line)[column])
            elif not line.startswith("|"):
                column = None
        assert len(rows) == len(statements), task
        for cell, statement in zip(rows, statements, strict=True):
            assert _unescaped_markup(cell) == [], (task, cell)
            assert _shown(cell) == statement.replace("\n", " "), (task, cell)
            seen += 1
    assert seen == 45  # 10 + 15 + 10 + 10 statement cells (the cards' JSON)


def test_the_two_statements_that_needed_escaping_are_escaped_on_disk():
    assert "naturalsize(10\\*\\*7, strip_trailing_zero=True)" in (CARDS / "CS-01.md").read_text(encoding="utf-8")
    assert "json.dumps(data, \\*\\*kwargs)" in (CARDS / "CS-02.md").read_text(encoding="utf-8")
