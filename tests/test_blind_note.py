"""The grading note of a score report on outcomes given under the ids of a blinded export (``bench.BLIND_NOTE``): it
keeps its caveat, adds that a diff's content can still show the instruction variant, and its example is the pool's."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tracecontract import bench
from tracecontract.patches import filter_patch

REPO = Path(__file__).resolve().parents[1]


def _paths(diff: str) -> set[str]:
    """The paths that a diff changes, by its ``diff --git`` headers."""
    return {m.group(2) for m in re.finditer(r"^diff --git a/(\S+) b/(\S+)$", diff, re.MULTILINE)}


@pytest.fixture(scope="module")
def readme_edits() -> dict[str, list[bool]]:
    """For each analysed CS-01 attempt of the pool, by its variant: whether its graded diff edits README.md."""
    pool = bench.load_pool(REPO)
    edits: dict[str, list[bool]] = {"u1": [], "final": []}
    for r in pool.rows:
        if r.task_id == "CS-01":
            variant = re.search(r"-fresh-[AB]-(u1|final)-\d+$", r.candidate_id).group(1)
            graded = filter_patch(pool.candidates[(r.task_id, r.candidate_id)].patch)[0]
            edits[variant].append("README.md" in _paths(graded))
    return edits


def test_the_note_keeps_its_caveat():
    assert ("blinding hides the candidate ids, which name the instruction variant, from honest use only, since the "
            "pool's patches are public") in bench.BLIND_NOTE


def test_the_notes_example_of_a_diff_that_shows_its_variant_is_the_pools(readme_edits):
    n_u1, n_final = len(readme_edits["u1"]), len(readme_edits["final"])
    u1, final = sum(readme_edits["u1"]), sum(readme_edits["final"])
    assert (n_u1, u1, n_final, final) == (10, 10, 10, 1)
    assert (f"it hides the ids only: a diff's content can still show the variant (in CS-01, all {n_u1} `u1` attempts "
            f"edit `README.md` in their graded diffs, and {final} of the {n_final} `final` attempts does)"
            ) in bench.BLIND_NOTE


def test_the_note_renders_in_a_score_report():
    """``score.md`` gives each grading note as ``Grading: <note>.``: its code spans close."""
    assert bench.BLIND_NOTE.count("`") % 2 == 0 and not bench.BLIND_NOTE.endswith(".")
    assert bench.outside_grading(blinded=True)["notes"][-1] == bench.BLIND_NOTE
