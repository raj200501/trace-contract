"""No tracked file cites the private ids under which the build's reviews and audits kept their findings.

Those ids are defined only in notes kept outside the repository, so a file that cites one points at nothing a reader
can open: a public file cites the decision-log entry that records the point (Dnn), or says the point in words. The
pattern is narrow on purpose, since broader ones would misfire: F0 to F8 are D64's public freeze points, and
"item N" also cites the numbered items of the paper and of the documents. The decision log and the internal review are
records and are left out, and so is this file, which writes the pattern. The tracked files are those that
``git ls-files`` lists; without git, or outside a git checkout, the scan skips.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
THIS = Path(__file__).resolve().relative_to(ROOT).as_posix()
RECORDS = {"docs/decision_log.md", "docs/internal_review.md"}
# The ids of the reviews' notes.
REVIEWS = re.compile(
    r"bug-hunt-[0-9]|review item [0-9]|review of [0-9a-f]{7}\b|\bCN-[0-9]{2}\b|audit of [0-9a-f]{7} planted")


def _ids(text: str) -> list[str]:
    return [m.group() for m in REVIEWS.finditer(text)]


def _tracked() -> list[str]:
    try:
        done = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=False)
    except OSError:  # no git at all
        pytest.skip("needs git")
    if done.returncode != 0:
        pytest.skip("needs a git checkout")
    return [f for f in done.stdout.decode("utf-8", errors="surrogateescape").split("\0") if f]


def test_no_tracked_file_cites_a_private_id():
    found = []
    for rel in _tracked():
        path = ROOT / rel
        if rel in RECORDS or rel == THIS or path.is_symlink() or not path.is_file():  # a deletion not yet committed
            continue
        data = path.read_bytes()
        if b"\0" in data:  # a PDF or a PNG, made from tracked sources, which are read
            continue
        text = data.decode("utf-8", errors="replace")
        found += [f"{rel}:{text.count(chr(10), 0, m.start()) + 1}: {m.group()}" for m in REVIEWS.finditer(text)]
    assert found == [], "cite the decision-log entry (Dnn) that records the point, or say it in words"


# Synthetic ids, numbered 0, which no id of the notes is.
@pytest.mark.parametrize("text", [
    "(bug-hunt-0)", "review item 0 in a docstring", "item 0 of the review of 0000000", "a review of abcdef0.", "CN-00",
    "as the audit of 0000000 planted them",
])
def test_each_form_of_a_private_id_is_found(text):
    assert len(_ids(text)) == 1, text


@pytest.mark.parametrize("text", [
    "NP-03", "D64's freeze point F7", "paper §8, item 5", "(D104)", "the review of the rest", "a review of 52 pairs",
    "review items 1 to 4",
])
def test_public_names_and_numbers_are_not_private_ids(text):
    assert _ids(text) == [], text
