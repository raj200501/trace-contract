"""scripts/mutation_probe.py and scripts/mutation_audit_analysis.py.

The probe: the mutant generator (determinism, mutants only inside the reference's changed lines, patches that stage on
the base, deduplication), mutant selection, the labels derived from the label sources, and the estimate; and for CMA-v2
the correction reverts, the hand-written perturbations, the differential-execution probe (its snippets run against small
fake packages, its module's message protocol through a stub ``tc_sandbox``), the population, the outcome coding, the
audit's records and guards, and the lock.

The analysis: every planned metric on synthetic kill matrices with known answers (Phase 0 on a synthetic repository with
recorded runs, the mapping packets and their merge, Phase 1 on a synthetic run directory).

Offline: synthetic files in temporary directories (git is used to diff and apply patches, as the grader does); some
tests read a real controlled task when its base snapshot is present. Nothing here runs Docker or a task's library.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import types
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from tracecontract.patches import apply_patch, diff_dirs, split_sections
from tracecontract.schemas import (
    Candidate,
    CandidateOrigin,
    CheckResult,
    CheckSpec,
    Isolation,
    Outcome,
    Split,
    VerificationResult,
    VerifierCondition,
    VerifierSpec,
    sha256_text,
)

R = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("mutation_probe", R / "scripts" / "mutation_probe.py")
mp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mp  # dataclasses look their module up there
spec.loader.exec_module(mp)

BASE_CORE = '''"""Core helpers."""


def area(w, h):
    return w * h
'''

REF_CORE = '''"""Core helpers."""

LIMIT = 10


def area(w, h):
    return w * h


def clamp(x: int, lo: int = 0, *, strict: bool = False) -> int:
    """Clamp x to [lo, LIMIT]; a 'quoted' docstring is never mutated."""
    if x < lo and not strict:
        return lo
    while x > LIMIT:
        x -= 1
    total = 0
    for k in range(3):
        if k == 2:
            break
        total += k
    label = f"{x}:{total}"
    assert label is not None
    items = [k for k in range(x) if k % 2]
    del items
    return x - total * 2


def noisy(n):
    print("é", n)
    mode = "rb" if "b" in str(n) else "r"
    if n is None:
        raise ValueError("no n")
    return
'''


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


@pytest.fixture()
def world(tmp_path: Path) -> tuple[Path, Candidate]:
    """A base snapshot and a reference candidate that changes a module, adds one, and touches a test, a stub and a doc."""
    base, ref = tmp_path / "base", tmp_path / "ref"
    _write(base, {"pkg/__init__.py": "", "pkg/core.py": BASE_CORE, "tests/test_core.py": "def test_area():\n    pass\n",
                  "README.md": "base\n"})
    shutil.copytree(base, ref)
    _write(ref, {"pkg/core.py": REF_CORE, "pkg/extra.py": "FLAG = True\nNAME = 'x'\n",
                 "pkg/core.pyi": "def clamp(x: int, lo: int = ...) -> int: ...\n",
                 "tests/test_core.py": "def test_area():\n    assert 1 + 1 == 2\n", "README.md": "reference\n"})
    patch = diff_dirs(base, ref)
    cand = Candidate(candidate_id="T-reference", task_id="T", origin=CandidateOrigin.reference, split=Split.dev,
                     patch=patch, patch_sha256=sha256_text(patch), produced_by="test")
    return base, cand


def _lines_touched(before: str, after: str) -> set[int]:
    """1-based lines of ``before`` that differ in ``after`` (an insertion counts the lines on both sides of it)."""
    out: set[int] = set()
    sm = difflib.SequenceMatcher(None, before.split("\n"), after.split("\n"), autojunk=False)
    for tag, i1, i2, _, _ in sm.get_opcodes():
        if tag == "equal":
            continue
        out |= set(range(i1 + 1, i2 + 1)) if i2 > i1 else {i1, i1 + 1}
    return out


# ---------------------------------------------------------------------------
# Changed lines
# ---------------------------------------------------------------------------


def test_changed_lines_are_the_new_side_added_lines():
    patch = ("diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n"
             "@@ -1,4 +1,5 @@\n a = 1\n-b = 2\n+b = 3\n+c = 4\n d = 5\n e = 6\n"
             "@@ -10,2 +11,2 @@\n x = 1\n-y = 2\n\\ No newline at end of file\n+y = 3\n\\ No newline at end of file\n"
             "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\n--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-z = 1\n")
    assert mp.changed_lines(patch) == {"m.py": {2, 3, 12}}


def test_mutable_files_are_the_kept_python_files(world):
    _, ref = world
    files = mp.mutable_files(ref.patch)
    assert sorted(files) == ["pkg/core.py", "pkg/extra.py"]  # no test file, stub or doc
    ref_lines = REF_CORE.split("\n")
    assert all(ref_lines[k - 1] != BASE_CORE.split("\n")[0] or k == 1 for k in files["pkg/core.py"])
    assert files["pkg/extra.py"] == {1, 2}


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def test_generation_is_deterministic(world, tmp_path):
    base, ref = world
    a = mp.generate_from("T", ref, base)
    copy = tmp_path / "base-copy"
    shutil.copytree(base, copy)
    b = mp.generate_from("T", ref, copy)
    key = [(m.mutant_id, m.path, m.operator, m.lineno, m.col_offset, m.after, m.source) for m in a.mutants]
    assert key == [(m.mutant_id, m.path, m.operator, m.lineno, m.col_offset, m.after, m.source) for m in b.mutants]
    assert len({m.mutant_id for m in a.mutants}) == len(a.mutants)
    assert [a.patch(m) for m in a.mutants[:5]] == [b.patch(m) for m in b.mutants[:5]]
    assert a.mutants == sorted(a.mutants, key=lambda m: (m.path, m.lineno, m.col_offset))  # files, then positions


def test_mutants_change_only_the_references_changed_lines(world):
    base, ref = world
    ms = mp.generate_from("T", ref, base)
    assert ms.mutants
    for m in ms.mutants:
        lines = ms.files[m.path]["lines"]
        reference = ms.files[m.path]["ref"].decode("utf-8")
        assert set(range(m.lineno, m.end_lineno + 1)) <= lines, m
        touched = _lines_touched(reference, m.source)
        assert touched and touched <= lines, (m, touched - lines)
    # The unchanged function, the docstrings, the annotations and the f-string are never mutated.
    core = [m for m in ms.mutants if m.path == "pkg/core.py"]
    ref_lines = REF_CORE.split("\n")
    assert not [m for m in core if "w * h" in ref_lines[m.lineno - 1]]
    assert not [m for m in core if '"""' in m.before or "quoted" in m.before]
    assert not [m for m in core if m.before in ("int", "bool")]
    fline = next(k for k, t in enumerate(ref_lines, 1) if 'f"' in t)  # only the whole statement may go
    assert [(m.operator, m.after) for m in core if m.lineno == fline] == [("delete_statement", "pass")]


def test_every_operator_has_mutants_and_each_mutant_is_its_intended_tree(world):
    base, ref = world
    ms = mp.generate_from("T", ref, base)
    assert set(Counter(m.operator for m in ms.mutants)) == set(mp.OPERATORS)
    by = {(m.operator, m.before, m.after) for m in ms.mutants}
    for want in [("compare", "x < lo", "x <= lo"), ("bool_op", "x < lo and not strict", "x < lo or not strict"),
                 ("negate", "not strict", "strict"), ("negate", "x > LIMIT", "not x > LIMIT"),
                 ("arith", "x -= 1", "x += 1"), ("constant", "10", "11"), ("default_arg", "False", "True"),
                 ("return_value", "return lo", "return None"), ("delete_statement", "break", "pass"),
                 ("delete_statement", "return", "pass"), ("constant", '"é"', "'XXéXX'")]:
        assert want in by, want
    for m in ms.mutants:
        assert mp.compiles(m.source)
        assert mp.normalise(m.source) != mp.normalise(ms.files[m.path]["ref"].decode("utf-8"))


def test_patches_stage_the_mutant_on_the_base(world):
    base, ref = world
    ms = mp.generate_from("T", ref, base)
    ref_secs = {s.path: s.text for s in split_sections(ref.patch)}
    for m in ms.mutants:
        patch = ms.patch(m)
        assert mp.check_patch(ms, m, patch) is None, m
        secs = {s.path: s.text for s in split_sections(patch)}
        assert set(secs) == set(ref_secs)
        assert secs[m.path] != ref_secs[m.path]
    m = next(x for x in ms.mutants if x.path == "pkg/extra.py")  # a file the reference creates
    ws, _ = apply_patch(base, ms.patch(m), base.parent / "staged")
    assert (ws / "pkg/extra.py").read_text(encoding="utf-8") == m.source
    assert (ws / "pkg/core.py").read_text(encoding="utf-8") == REF_CORE
    cand = ms.candidate(m)
    assert cand.patch_sha256 == sha256_text(cand.patch) and cand.candidate_id == m.mutant_id
    assert cand.origin == CandidateOrigin.constructed_near_miss and cand.split == Split.eval


def test_check_patch_notices_a_wrong_patch(world):
    base, ref = world
    ms = mp.generate_from("T", ref, base)
    m, other = ms.mutants[0], ms.mutants[1]
    assert mp.check_patch(ms, m, ms.patch(other)) is not None  # stages another mutant
    assert mp.check_patch(ms, m, ref.patch) is not None  # stages the reference


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------


def _raw(source: str, intended: str | None = None) -> object:
    return mp.RawMutant("m.py", "constant", 1, 0, 1, 1, "", "a", "b", source, intended)


def test_dedupe_drops_unparsable_equal_and_duplicate_mutants():
    reference = "def f(a, b):\n    '''Doc.'''\n    return a in b\n"
    raws = [
        _raw("def f(a, b):\n    return a in (b\n"),  # does not parse
        _raw("def f(a, b):\n    break\n"),  # parses, but does not compile
        _raw("def f(a,b):  # layout and docstring only\n    return (a in b)\n"),  # equal to the reference
        _raw("def f(a, b):\n    return a not in b\n"),  # kept
        _raw("def f(a, b):\n    '''Other doc.'''\n    return not (a in b)\n"),  # the same code as the kept one
        _raw("def f(a, b):\n    return a is b\n", intended=ast.dump(ast.parse("x = 1"))),  # not its intended tree
        _raw("def f(a, b):\n    return a  is  b\n"),  # kept
    ]
    kept, dropped = mp.dedupe(reference, raws)
    assert [k.source for k in kept] == [raws[3].source, raws[6].source]
    assert dropped == Counter({"does_not_parse": 2, "equal_to_reference": 1, "duplicate": 1,
                               "not_the_intended_tree": 1})
    assert kept[0].mutant_id == mp.mutant_id("m.py", raws[3].source)


def test_generation_drops_the_negation_that_repeats_a_comparison_flip(world):
    base, ref = world
    ms = mp.generate_from("T", ref, base)
    for start, flip in (("mode =", "'b' not in str(n)"), ("if n is None", "n is not None")):
        line = next(k for k, t in enumerate(REF_CORE.split("\n"), 1) if t.strip().startswith(start))
        on_line = [(m.operator, m.after) for m in ms.mutants if m.path == "pkg/core.py" and m.lineno == line]
        assert ("compare", flip) in on_line
        assert not [a for op, a in on_line if op == "negate"]  # not 'b' in str(n), not n is None: the same code
    assert ms.dropped == Counter({"duplicate": 2})


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def test_selection_is_deterministic_and_stratified(world):
    base, ref = world
    ms = mp.generate_from("T", ref, base)
    n_ops = len({m.operator for m in ms.mutants})
    a = mp.select_mutants(ms.mutants, n_ops, seed="s")
    assert a == mp.select_mutants(list(ms.mutants), n_ops, seed="s")
    assert len({m.operator for m in a}) == n_ops  # every operator before any twice
    assert [m.mutant_id for m in a] == [m.mutant_id for m in ms.mutants if m in a]  # in generation order
    assert mp.select_mutants(ms.mutants, 10_000, seed="s") == ms.mutants
    r = mp.select_mutants(ms.mutants, 5, seed="s", strategy="random")
    assert r == mp.select_mutants(ms.mutants, 5, seed="s", strategy="random") and len(r) == 5
    assert mp.select_mutants(ms.mutants, 5, seed="t", strategy="random") != r or len(ms.mutants) <= 5
    with pytest.raises(ValueError):
        mp.select_mutants(ms.mutants, 5, strategy="first")


# ---------------------------------------------------------------------------
# Labels, matrix, estimate, command line
# ---------------------------------------------------------------------------


def _spec(vid: str, checks: list[tuple[str, list[str]]]) -> VerifierSpec:
    return VerifierSpec(verifier_id=vid, task_id="T", condition=VerifierCondition.reference_check,
                        isolation=Isolation.process_separated, test_dir=f"verifiers/{vid}/tests",
                        checks=[CheckSpec(check_id=c, requirement_ids=r) for c, r in checks], content_sha256="x")


def _res(vid: str, outcome: Outcome, failed: tuple[str, ...] = ()) -> VerificationResult:
    checks = [CheckResult(check_id=c, status="failed") for c in failed]
    return VerificationResult(run_id="r", task_id="T", verifier_id=vid, candidate_id="c", outcome=outcome,
                              reward=1.0 if outcome == Outcome.passed else 0.0, checks=checks, started_at="t",
                              finished_at="t", wall_s=1.0, harness_version="h")


def test_pair_record_keeps_failing_checks_and_their_requirements():
    spec = _spec("full_plain", [("t.py::a", ["R1"]), ("t.py::b", ["R2", "R3"]), ("t.py::c", [])])
    cand = Candidate(candidate_id="mut-x", task_id="T", origin=CandidateOrigin.constructed_near_miss, split=Split.eval,
                     patch="", patch_sha256=sha256_text(""), produced_by="test")
    rec = mp.pair_record(cand, "mutant", spec, _res("full_plain", Outcome.task_failure, ("t.py::b", "t.py::c")))
    assert (rec["short"], rec["role"], rec["outcome"], rec["n_failed"]) == ("C3", "verifier", "task_failure", 2)
    assert rec["failed_checks"] == ["t.py::b", "t.py::c"] and rec["failed_requirements"] == ["R2", "R3"]
    skipped = mp.pair_record(cand, "mutant", _spec("reference_check", []), None, note="budget")
    assert (skipped["role"], skipped["outcome"], skipped["note"]) == ("label_source", "not_run", "budget")


def test_derive_labels_follows_d19_and_the_independent_rule():
    labels_mod = mp._load_script("propose_labels")
    rc_spec = _spec("reference_check", [("t.py::a", ["R1"]), ("t.py::b", ["R2"])])
    ok = {"reference_check": _res("reference_check", Outcome.passed),
          "regression_norm": _res("regression_norm", Outcome.passed),
          "independent_label": _res("independent_label", Outcome.passed)}
    lab = mp.derive_labels(ok, rc_spec, labels_mod)
    assert (lab["d19"], lab["independent"]) == ("valid", "valid")
    bad = {**ok, "reference_check": _res("reference_check", Outcome.task_failure, ("t.py::b",)),
           "independent_label": _res("independent_label", Outcome.timeout)}
    lab = mp.derive_labels(bad, rc_spec, labels_mod)
    assert (lab["d19"], lab["d19_violated"], lab["independent"]) == ("invalid", ["R2"], "ambiguous")
    reg = {**ok, "regression_norm": _res("regression_norm", Outcome.task_failure, ("tests/t.py::x",))}
    assert mp.derive_labels(reg, rc_spec, labels_mod)["d19_violated"] == ["REGRESSION"]
    no_norm = {k: v for k, v in ok.items() if k != "regression_norm"}
    assert mp.derive_labels(no_norm, rc_spec, labels_mod)["d19"] is None  # the norm is needed and was not graded
    assert mp.derive_labels(no_norm, rc_spec, labels_mod, norm=False)["d19"] == "valid"


def test_kill_matrix_and_grader_summary():
    rows = [{"candidate_id": "mut-1", "kind": "mutant", "operator": "compare", "lineno": 3,
             "outcomes": {"full_plain": "task_failure", "repo_tests": "pass"},
             "labels": {"d19": "invalid", "independent": "invalid"}},
            {"candidate_id": "mut-2", "kind": "mutant", "operator": "constant", "lineno": 4,
             "outcomes": {"full_plain": "pass", "repo_tests": "timeout"}, "labels": {"d19": "valid", "independent": None}}]
    text = mp.kill_matrix(rows, ["repo_tests", "full_plain"])
    assert text.splitlines()[2].split()[3:5] == [".", "K"] and text.splitlines()[3].split()[3:5] == ["T", "."]
    s = mp.grader_summary(rows, ["repo_tests", "full_plain"])
    assert s["repo_tests"] == {"graded": 2, "killed": 0, "passed": 1, "other": 1, "d19_invalid": 1,
                               "d19_invalid_passed": 1, "d19_valid": 1, "d19_valid_killed": 0, "independent_invalid": 1,
                               "independent_invalid_passed": 1, "independent_valid": 0, "independent_valid_killed": 0}
    assert s["full_plain"]["killed"] == 1 and s["full_plain"]["d19_invalid_passed"] == 0


def test_kill_sets_name_unique_kills_and_survivors():
    rows = [{"candidate_id": "m1", "outcomes": {"repo_tests": "task_failure", "full_plain": "pass",
                                                "reference_check": "task_failure"}},
            {"candidate_id": "m2", "outcomes": {"repo_tests": "task_failure", "full_plain": "pass",
                                                "reference_check": "pass"}},
            {"candidate_id": "m3", "outcomes": {"repo_tests": "pass", "full_plain": "timeout", "reference_check": "pass"}}]
    k = mp.kill_sets(rows, ["repo_tests", "full_plain", "reference_check"])
    assert k["by_mutant"] == {"m1": ["repo_tests", "reference_check"], "m2": ["repo_tests"], "m3": []}
    assert k["unique_kills"] == {"repo_tests": ["m2"]}
    assert k["unique_kills_among_verifiers"] == {"repo_tests": ["m1", "m2"]}  # the label sources left aside
    assert k["survived_all"] == ["m3"]  # a timeout is not a kill


def test_estimate_scales_recorded_timings_to_the_pilot():
    pilot = {"task_id": "A", "timing": {"per_grader_median_s": {"repo_tests": 4.0, "full_plain": 2.0,
                                                                "regression_norm": 8.0}}}
    fresh = {("A", "repo_tests"): 2.0, ("A", "full_plain"): 1.0, ("B", "repo_tests"): 10.0, ("B", "full_plain"): 1.0}
    est = mp.estimate(pilot, fresh, {"A": 50, "B": 10}, (25, 40))
    assert est["basis"] == {"pilot_task": "A", "scale_to_recorded_run": 2.0, "rn_over_b1": 2.0}
    a, b = est["tasks"]["A"], est["tasks"]["B"]
    assert (a["n_low"], a["n_high"], a["seconds_per_mutant"]) == (25, 40, 14.0)
    assert (b["n_low"], b["n_high"]) == (10, 10)  # only ten mutants exist
    assert b["per_grader_s"] == {"repo_tests": 20.0, "full_plain": 2.0, "regression_norm": 40.0}
    assert b["sequential_s_low"] == round(40.0 + 62.0 + 10 * 62.0)


@pytest.mark.parametrize("under", ["tasks", "results"])
def test_grade_refuses_an_output_under_tasks_or_results(under):
    with pytest.raises(SystemExit, match=f"must not be under {under}/"):
        mp.main(["grade", str(R / "tasks" / "CS-02"), "--out", str(R / under / "probe")])
    assert not (R / under / "probe").exists()


def test_natural_pr_review_tasks_are_refused(tmp_path):
    tdir = tmp_path / "NP-01"
    tdir.mkdir()
    (tdir / "task.json").write_text(json.dumps({
        "task_id": "NP-01", "family_id": "NP-01", "population": "natural:pr-review", "status": "draft",
        "provenance": "provenance.json", "snapshot_source": {"repo_url": "https://example.invalid/r", "commit": "0" * 40},
        "env_requirements": []}), encoding="utf-8")
    for argv in (["generate", str(tdir)], ["grade", str(tdir), "--out", str(tmp_path / "out")]):
        with pytest.raises(SystemExit, match="natural PR-review task"):
            mp.main(argv)
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------------------
# A real controlled task (when its base snapshot is present)
# ---------------------------------------------------------------------------


def test_real_task_mutants_are_deterministic_and_stage():
    from tracecontract.tasks import verify_snapshot

    tdir, root = R / "tasks" / "CS-03", R / "snapshots"
    if not (root / "CS-03").is_dir() or not verify_snapshot(tdir, root):
        pytest.skip("the CS-03 base snapshot is not present (snapshots/ is git-ignored)")
    a, b = mp.generate(tdir, root / "CS-03"), mp.generate(tdir, root / "CS-03")
    assert [m.mutant_id for m in a.mutants] == [m.mutant_id for m in b.mutants] and len(a.mutants) >= 25
    for m in a.mutants:
        lines = a.files[m.path]["lines"]
        assert _lines_touched(a.files[m.path]["ref"].decode("utf-8"), m.source) <= lines
        assert mp.check_patch(a, m, a.patch(m)) is None, m


# ===========================================================================
# CMA-v2 (plan sfloop/plan/plan_frozen.md): correction reverts, hand-written perturbations, the differential-execution
# probe, the population, the outcome coding, the audit's records and guards, and the lock. Offline; the DX snippets
# run here only against small fake packages written by the test (the real libraries run in the sandbox only).
# ===========================================================================


PRE_M = '''"""Mod."""


def keep(x):
    return x


def calc(x, y=1):
    a = x + y
    b = a * 2
    c = b - 1
    return c


def gone(z):
    return z
'''

REF_M = '''"""Mod."""

import os


def keep(x):
    return x


def calc(x, y=1, *, scale=2):
    a = x + y
    b = a * 2
    c = b - 1
    return c * scale


def gone(z):
    return z * 2
'''


def test_revert_mutants_hunks_and_functions_are_exact_and_deterministic():
    a, b = PRE_M.split("\n"), REF_M.split("\n")
    kept, dropped = mp.revert_mutants("m.py", PRE_M, REF_M)
    assert [(r.kind, r.index) for r in kept] == [(r.kind, r.index) for r in mp.revert_mutants("m.py", PRE_M, REF_M)[0]]
    ops = [op for op in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes() if op[0] != "equal"]
    for r in kept:
        assert r.mutant_id == mp.revert_id("m.py", r.source) and r.mutant_id.startswith("cr-")
        assert mp.compiles(r.source) and mp.normalise(r.source) not in (mp.normalise(PRE_M), mp.normalise(REF_M))
        if r.kind == "hunk":  # R outside the hunk, P's lines inside it
            _, i1, i2, j1, j2 = ops[r.index]
            assert r.source.split("\n") == b[:j1] + a[i1:i2] + b[j2:]
            assert r.r_lines == (j1 + 1, j2) and r.p_lines == (i1 + 1, i2)
    funcs = {r.name: r for r in kept if r.kind == "function"}
    # keep() is the same in P and R; gone()'s whole change is one hunk, so its function revert repeats that hunk's
    assert set(funcs) == {"calc"} and dropped == Counter({"duplicate": 1})
    assert [r.index for r in kept if r.kind == "hunk"] == list(range(len(ops))) == [0, 1, 2, 3]
    lines = funcs["calc"].source.split("\n")
    sb, eb = funcs["calc"].r_lines
    sa, ea = funcs["calc"].p_lines
    assert lines == b[:sb - 1] + a[sa - 1:ea] + b[eb:]  # exactly R's span replaced by P's
    assert sum(dropped.values()) + len(kept) == len(ops) + 2
    assert set(dropped) <= set(mp.CR_DROP_REASONS)


def test_revert_mutants_drop_reasons():
    pre = "def f(x):\n    return x\n"
    ref = "def f(x):\n    if x:\n        return x\n    return x\n"
    kept, dropped = mp.revert_mutants("m.py", pre, ref)
    # the single hunk revert is P itself, and the function revert too: both equal to P
    assert kept == [] and dropped == Counter({"equal_to_reference_or_pre": 2})
    pre2 = "def f(x):\n    return x\n"
    ref2 = "def f(x):\n    y = x\n    return y\n"
    kept2, dropped2 = mp.revert_mutants("m.py", pre2, ref2)
    assert dropped2["equal_to_reference_or_pre"] >= 1
    assert all(mp.compiles(r.source) for r in kept2)
    bad_pre = "def f(x):\n    return x\n"
    bad_ref = "def f(x):\n    for k in x:\n        if k:\n            break\n    return x\n"
    k3, _ = mp.revert_mutants("m.py", bad_pre, bad_ref)
    assert all(mp.compiles(r.source) for r in k3)  # a revert leaving 'break' outside its loop would be dropped


def test_generate_cr_stages_p_and_r_and_skips_files_absent_from_p(tmp_path):
    base, refd, pred = tmp_path / "base", tmp_path / "ref", tmp_path / "pre"
    _write(base, {"pkg/__init__.py": "", "pkg/m.py": PRE_M})
    shutil.copytree(base, refd)
    shutil.copytree(base, pred)
    _write(refd, {"pkg/m.py": REF_M, "pkg/new.py": "X = 1\n"})
    _write(pred, {"pkg/m.py": PRE_M.replace("return z", "return z  # pre")})
    def mk(d: Path, cid: str, origin: CandidateOrigin) -> Candidate:
        patch = diff_dirs(base, d)
        return Candidate(candidate_id=cid, task_id="T", origin=origin, split=Split.dev, patch=patch,
                         patch_sha256=sha256_text(patch), produced_by="test")

    ref = mk(refd, "T-reference", CandidateOrigin.reference)
    pre = mk(pred, "T-pre-correction", CandidateOrigin.observed_pre_correction)
    reverts, _, skipped = mp.generate_cr("T", ref, pre, base)
    assert skipped == ["pkg/new.py"] and reverts and all(r.path == "pkg/m.py" for r in reverts)
    ms = mp.generate_from("T", ref, base)
    for r in reverts:  # every revert stages on the base as R's patch with one section replaced
        assert mp.check_patch(ms, r, ms.patch(r)) is None


def test_apply_edits_requires_each_old_text_exactly_once():
    assert mp.apply_edits("a b c\n", [("b", "B"), ("B c", "X")]) == "a X\n"  # applied in turn
    with pytest.raises(ValueError, match="occurs 0 times"):
        mp.apply_edits("abc", [("z", "y")])
    with pytest.raises(ValueError, match="occurs 2 times"):
        mp.apply_edits("aa", [("a", "b")])


# The plan's §5.2 table: target and its class per V item; §5.3: the SP items (and which are "free").
PLAN_V = {
    "v01-keep-meaningful": ("R-keep-meaningful", "explicit"), "v01-opt-in-binary": ("R-opt-in", "correction"),
    "v01-default-gnu": ("R-default-unchanged", "correction"),
    "v01-format-keyword-only": ("R-custom-format-unchanged", "correction"),
    "v01-format-stripped": ("R-custom-format-unchanged", "correction"),
    "v02-truncate-first": ("R-atomic", "explicit"), "v02-fsync-after-replace": ("R-original-intact", "correction"),
    "v02-temp-left-on-failure": ("R-no-temp-files", "correction"),
    "v02-temp-left-on-success": ("R-no-temp-files", "correction"),
    "v02-stale-read": ("R-read-after-write", "correction"), "v02-encoding-ignored": ("R-bytes-unchanged", "correction"),
    "v02-shared-no-refresh": ("P-shared-file", "property"), "v02-chdir-relative": ("P-chdir", "property"),
    "v02-symlink-replaced": ("P-symlink", "property"), "v02-permissions-lost": ("P-permissions", "property"),
    "v03-acronym-min3": ("R-acronym", "explicit"), "v03-all-caps-kept": ("R-all-caps-input", "correction"),
    "v03-humanize-keeps-caps": ("R-humanize-unchanged", "correction"),
    "v03-underscore-keeps-caps": ("R-underscore-unchanged", "correction"),
    "v03-apostrophe-caps": ("P-apostrophe", "property"), "v03-id-suffix": ("P-id-suffix", "property"),
    "v04-step-abs": ("R-negative-step", "correction"), "v04-zero-step-typeerror": ("R-zero-step", "correction"),
    "v04-step-second": ("R-positional-ordering", "correction"), "v04-lazy-list": ("R-lazy", "correction"),
    "v04-default-ordering-ignored": ("R-default-unchanged", "correction"), "v04-step-divide": ("R-step", "explicit"),
}
PLAN_SP_FREE = {"sp02-temp-suffix", "sp02-closed-message", "sp04-zero-message"}


def test_hand_written_items_match_the_plan():
    vs = {p.pid: p for ps in mp.HAND.values() for p in ps if p.family == "v"}
    sps = {p.pid: p for ps in mp.HAND.values() for p in ps if p.family == "sp"}
    assert {pid: p.target for pid, p in vs.items()} == {pid: tgt for pid, (tgt, _) in PLAN_V.items()}
    assert len(sps) == 12 and {p for p, x in sps.items() if x.free} == PLAN_SP_FREE
    for t, ps in mp.HAND.items():
        groups = mp.dx_groups(t)
        for p in ps:
            assert p.pid[1:3] == t[-2:] or p.pid[2:4] == t[-2:]
            if p.family == "v":
                assert p.triggers and set(p.triggers) <= set(groups), p.pid
                assert p.expected
                assert bool(p.origin) == p.target.startswith("P-")
    assert sorted(Counter(p.family for ps in mp.HAND.values() for p in ps).items()) == [("sp", 12), ("v", 27)]


def _stage_reference(t: str, dest: Path) -> tuple[Path, Candidate]:
    from tracecontract.store import load as _load
    from tracecontract.tasks import verify_snapshot

    tdir, root = R / "tasks" / t, R / "snapshots"
    if not (root / t).is_dir() or not verify_snapshot(tdir, root):
        pytest.skip(f"the {t} base snapshot is not present (snapshots/ is git-ignored)")
    ref = _load(tdir / "candidates" / f"{t}-reference.json", Candidate)
    ws, _ = apply_patch(root / t, ref.patch, dest / t)
    return ws, ref


@pytest.mark.parametrize("task", ["CS-01", "CS-02", "CS-03", "CS-04"])
def test_hand_edits_apply_to_the_real_reference(task, tmp_path):
    ws, _ = _stage_reference(task, tmp_path)
    classes = mp.requirement_classes(R / "tasks" / task, task)
    for p in mp.HAND[task]:
        ref_text = (ws / p.path).read_text(encoding="utf-8")
        src = mp.apply_edits(ref_text, p.edits)
        assert mp.compiles(src, p.path) and mp.normalise(src) != mp.normalise(ref_text), p.pid
        if p.family == "v":
            want = PLAN_V[p.pid][1]
            assert ("property" if p.target.startswith("P-") else classes[p.target]) == want, p.pid


@pytest.mark.parametrize(("task", "n"), [("CS-01", 4), ("CS-04", 2)])
def test_correction_reverts_of_the_real_tasks(task, n, tmp_path):
    from tracecontract.store import load as _load

    _stage_reference(task, tmp_path)
    tdir = R / "tasks" / task
    m = mp.controlled_task(tdir)
    reverts, _, skipped = mp.generate_cr(task, mp.reference_candidate(tdir, m), mp.pre_candidate(tdir, m),
                                         R / "snapshots" / task)
    assert len(reverts) == n and skipped == [] and all(r.kind == "hunk" for r in reverts)
    assert _load(tdir / "task.json", mp.TaskManifest).task_id == task


def test_real_population_is_deterministic_and_counted():
    from tracecontract.tasks import verify_snapshot

    tdir, root = R / "tasks" / "CS-03", R / "snapshots"
    if not (root / "CS-03").is_dir() or not verify_snapshot(tdir, root):
        pytest.skip("the CS-03 base snapshot is not present")
    items, drops = mp.build_population(tdir, root / "CS-03")
    again, _ = mp.build_population(tdir, root / "CS-03")
    assert [(i.item_id, i.attrs.get("patch_sha256")) for i in items] == [(i.item_id, i.attrs.get("patch_sha256"))
                                                                         for i in again]
    assert Counter(i.family for i in items) == Counter({"ref": 1, "pre": 1, "noop": 1, "v": 6, "sp": 3, "gm": 37})
    rec = mp.population_record("CS-03", items, drops, items[0].candidate)
    idx = mp.population_index({"CS-03": rec})
    assert idx == mp.population_index({"CS-03": json.loads(json.dumps(rec))})
    assert len(idx["tasks"]["CS-03"]) == len(items) and idx["rows"]["CS-03"] == sorted(
        ["CS-03-reference", "CS-03-pre-correction", "CS-03-noop-eval"])
    v = next(i for i in items if i.item_id == "v03-acronym-min3")
    assert v.attrs["target_class"] == "explicit" and v.attrs["triggers"] == ["acronym"]
    assert "len(part) > 2" in v.attrs["diff"] and v.attrs["before"] and v.attrs["after"]


# ---------------------------------------------------------------------------
# DX: the snippets (against fake packages), the generated module and its message protocol
# ---------------------------------------------------------------------------

FAKES = {
    "humanize/__init__.py": "from humanize.filesize import naturalsize\n",
    "humanize/filesize.py": '''
def naturalsize(value, binary=False, gnu=False, format="%.1f", *, strip_trailing_zero=False):
    v = float(value)
    base = 1024 if (gnu or binary) else 1000
    if abs(v) < base:
        return "%d Bytes" % int(v)
    exp = 1
    while abs(v) >= base ** (exp + 1) and exp < 10:
        exp += 1
    s = format % (v / base ** exp)
    if strip_trailing_zero and s.endswith(".0"):
        s = s[:-2]
    return s + ("" if gnu else " ") + "kMGTPEZYRQ"[exp - 1]
''',
    "inflection/__init__.py": '''
def titleize(w):
    return w.title()


def humanize(w):
    return w.replace("_", " ").capitalize()


def underscore(w):
    return w.lower()


def ordinalize(n):
    return f"{n}th"


def ordinal(n):
    return "th"


camelize = dasherize = parameterize = pluralize = singularize = tableize = transliterate = str
''',
    "more_itertools/__init__.py": '''
from itertools import groupby
from operator import itemgetter


def consecutive_groups(iterable, ordering=None, *, step=1):
    if step == 0:
        raise ValueError("step must not be zero")
    if ordering is None:
        key = lambda x: x[1] - step * x[0]
    else:
        key = lambda x: ordering(x[1]) - step * x[0]

    def ret():
        for k, g in groupby(enumerate(iterable), key=key):
            yield map(itemgetter(1), g)
    return ret()
''',
}

RUNNER = '''import json, sys
sys.path.insert(0, sys.argv[1])
ns = {"__name__": "__tc_snippet__"}
exec(compile(open(sys.argv[2], encoding="utf-8").read(), "<tc-snippet>", "exec"), ns)
print(json.dumps(ns.get("result"), sort_keys=True, default=repr))
'''


def _run_snippet(tmp: Path, fake: Path, text: str) -> str:
    (tmp / "snippet.py").write_text(text, encoding="utf-8")
    (tmp / "runner.py").write_text(RUNNER, encoding="utf-8")
    proc = subprocess.run([sys.executable, "-I", str(tmp / "runner.py"), str(fake), str(tmp / "snippet.py")],
                          capture_output=True, text=True, timeout=60, cwd=tmp, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return proc.stdout


@pytest.mark.parametrize("task", ["CS-01", "CS-03", "CS-04"])
def test_dx_snippets_run_and_are_deterministic_against_fake_packages(task, tmp_path):
    fake = tmp_path / "fake"
    _write(fake, FAKES)
    for gid in mp.dx_groups(task):
        text = mp.dx_snippet(task, gid)
        first, second = _run_snippet(tmp_path, fake, text), _run_snippet(tmp_path, fake, text)
        assert first == second, gid  # no address or other run-dependent value reaches the result
        items = json.loads(first)
        assert isinstance(items, list) and 0 < len(items) <= mp.DX_MAX_ITEMS, gid
        for label, obs in items:
            assert isinstance(label, str) and obs[0] in ("ok", "exc"), (gid, label, obs)
        assert len({mp.dx_item_digest(x) for x in items}) >= 1


def test_every_dx_snippet_compiles_and_every_task_has_groups():
    assert set(mp.DX_GROUPS) == {"CS-01", "CS-02", "CS-03", "CS-04"}
    for t, groups in mp.DX_GROUPS.items():
        assert len({g.gid for g in groups}) == len(groups)
        for g in groups:
            assert re.fullmatch(r"[a-z0-9_]+", g.gid) and g.tags
            compile(mp.dx_snippet(t, g.gid), f"<{t}:{g.gid}>", "exec")
    tags = {tag for g in mp.DX_GROUPS["CS-02"] for tag in g.tags}
    assert {"P-shared-file", "P-chdir", "P-symlink", "P-permissions", "R-no-temp-files"} <= tags


class _Call:
    def __init__(self, value=None, error_type=None):
        self.ok, self.value, self.error_type = error_type is None, value, error_type


def _module_ns(text: str, monkeypatch, value=None, error_type=None) -> dict:
    stub = types.ModuleType("tc_sandbox")
    stub.run_python = lambda snippet, timeout: _Call(value, error_type)
    monkeypatch.setitem(sys.modules, "tc_sandbox", stub)
    ns: dict = {}
    exec(compile(text, "test_dx.py", "exec"), ns)  # noqa: S102 - the generated module, as pytest would import it
    return ns


def test_dx_module_record_and_compare_protocol(monkeypatch):
    import re as _re

    items = [["a", ["ok", 1]], ["b", ["exc", "TypeError"]], ["c", ["ok", [1, 2]]]]
    digests = [mp.dx_item_digest(x) for x in items]
    rec = mp.dx_module("CS-04", "record", ["default", "step"])
    ns = _module_ns(rec, monkeypatch, value=items)
    assert ns["_digest"](items[0]) == digests[0]  # the module's digest is the probe's
    with pytest.raises(pytest.fail.Exception) as e:
        ns["_check"]("default")
    got = mp.parse_dx_record([SimpleNamespace(check_id="test_dx.py::test_g_default", status="failed",
                                              message=str(e.value))])
    assert got == {"default": {"digests": digests, "error": None}}
    ns_err = _module_ns(rec, monkeypatch, error_type="ImportError")
    with pytest.raises(pytest.fail.Exception) as e2:
        ns_err["_check"]("step")
    assert mp.parse_dx_record([SimpleNamespace(check_id="test_dx.py::test_g_step", status="failed",
                                               message=str(e2.value))])["step"] == {"digests": None,
                                                                                    "error": "call:ImportError"}
    assert [f for f in _re.findall(r"def (test_g_\w+)", rec)] == ["test_g_default", "test_g_step"]
    cmp_text = mp.dx_module("CS-04", "compare", ["default"], {"default": digests})
    _module_ns(cmp_text, monkeypatch, value=items)["_check"]("default")  # equal: passes
    changed = [items[0], ["b", ["ok", 0]], items[2], ["d", ["ok", 3]]]
    with pytest.raises(pytest.fail.Exception) as e3:
        _module_ns(cmp_text, monkeypatch, value=changed)["_check"]("default")
    res = mp.parse_dx_compare([SimpleNamespace(check_id="test_dx.py::test_g_default", status="failed",
                                               message=str(e3.value))])
    assert res == {"default": {"status": "diff", "n_diff": 2, "first": [1, 3], "error": None}}
    with pytest.raises(pytest.fail.Exception) as e4:
        _module_ns(cmp_text, monkeypatch, error_type="Timeout")["_check"]("default")
    assert mp.parse_dx_compare([SimpleNamespace(check_id="test_dx.py::test_g_default", status="failed",
                                                message=str(e4.value))])["default"] == {
        "status": "diff", "n_diff": 3, "first": [], "error": "call:Timeout"}
    with pytest.raises(ValueError):
        mp.dx_module("CS-04", "compare", ["default"], None)


def test_dx_parsers_are_strict():
    ok = "DXREC1|g|2|aaaaaabbbbbb|END"
    def c(cid: str, st: str, msg: str) -> SimpleNamespace:
        return SimpleNamespace(check_id=cid, status=st, message=msg)

    assert mp.parse_dx_record([c("test_dx.py::test_g_g", "failed", "Failed: " + ok)])["g"]["digests"] == [
        "aaaaaa", "bbbbbb"]
    assert mp.parse_dx_record([c("test_dx.py::test_g_g", "failed", ok[:-8])])["g"]["error"].startswith("no record")
    assert mp.parse_dx_record([c("test_dx.py::test_g_g", "failed", "DXREC1|g|3|aaaaaabbbbbb|END")])["g"][
        "error"] == "record truncated"
    assert mp.parse_dx_record([c("test_dx.py::test_g_g", "failed", "DXREC1|h|2|aaaaaabbbbbb|END")])["g"][
        "error"].startswith("no record")
    assert mp.parse_dx_record([c("other.py::x", "failed", ok)]) == {}
    assert mp.parse_dx_compare([c("test_dx.py::test_g_g", "passed", "")]) == {"g": {"status": "same"}}
    assert mp.parse_dx_compare([c("test_dx.py::test_g_g", "error", "boom")]) == {"g": {"status": "Z", "note": "error"}}
    assert mp.parse_dx_compare([c("test_dx.py::test_g_g", "missing", "")])["g"]["status"] == "Z"
    spec = mp.dx_spec("CS-03", ["acronym", "humanize"], "text")
    assert [ck.check_id for ck in spec.checks] == ["test_dx.py::test_g_acronym", "test_dx.py::test_g_humanize"]
    assert spec.checks[1].requirement_ids == ["R-humanize-unchanged"] and spec.isolation == Isolation.process_separated


def test_write_dx_lays_out_a_grader_directory(tmp_path):
    tdir, spec = mp.write_dx(tmp_path / "dx", "CS-04", "record", ["lazy"])
    text = (tdir / "tests" / mp.DX_FILE).read_text(encoding="utf-8")
    assert tdir == tmp_path / "dx" / "record" and spec.test_dir == "tests"
    assert spec.content_sha256 == hashlib.sha256(text.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Outcome coding (§3.3, §6, §7.2, §7.4), records, repeat-2 selection and order
# ---------------------------------------------------------------------------


def test_verdicts_and_stable_verdicts():
    assert [mp.verdict(o) for o in ("pass", "task_failure", "timeout", "verifier_error", "environment_failure",
                                    "unresolved", "not_run", None)] == list("ARRRZZZZ")
    assert (mp.stable(["A", "A"]), mp.stable(["R", "R"]), mp.stable(["A", "R"]), mp.stable(["A"]),
            mp.stable([]), mp.stable(["Z", "Z"])) == ("A", "R", "Z", "A", "Z", "Z")


def test_b1_parts_split_by_upstream_ids():
    up = {"u1", "u2"}
    assert mp.b1_parts("pass", [], up) == {"B1u": "A", "B1a": "A"}
    assert mp.b1_parts("task_failure", ["u1"], up) == {"B1u": "R", "B1a": "A"}
    assert mp.b1_parts("task_failure", ["a9"], up) == {"B1u": "A", "B1a": "R"}
    assert mp.b1_parts("task_failure", ["u2", "a9"], up) == {"B1u": "R", "B1a": "R"}
    assert mp.b1_parts("timeout", [], up) == {"B1u": "Z", "B1a": "Z"}


@pytest.mark.parametrize(("cells", "dx", "want"), [
    ({"C1": "A", "C3": "R"}, "diff", "I"), ({"C1": "R", "C3": "R", "RC": "Z"}, "diff", "U"),
    ({"C1": "A", "C3": "A"}, "diff", "E_diff"), ({"C1": "A", "C3": "A"}, "same", "E_same"),
    ({"C1": "A", "C3": "R"}, "same", "W"), ({"C1": "R"}, "same", "W"), ({"C1": "A"}, "Z", "X"),
    ({"C1": "Z", "C2": "Z", "C3": "Z", "C4": "R"}, "diff", "X"), ({"C1": "Z", "C2": "Z", "C3": "R"}, "diff", "U"),
])
def test_classify(cells, dx, want):
    assert mp.classify(cells, dx) == want


def test_dx_group_and_item_status():
    assert (mp.dx_stable(["diff", "diff"]), mp.dx_stable(["same"]), mp.dx_stable(["diff", "same"]),
            mp.dx_stable([])) == ("diff", "same", "Z", "Z")
    assert mp.dx_status({"a": "same", "b": "diff"}) == "diff"
    assert mp.dx_status({"a": "same", "b": "same"}) == "same"
    assert mp.dx_status({"a": "same", "b": "Z"}) == "Z" and mp.dx_status({}) == "Z"


def _r(cid, short, outcome, rep, attempt=1, failed=(), b1=None, dx=None, stage="core"):
    grader = {v: k for k, v in mp.GRADERS.items()}[short]
    r = {"candidate_id": cid, "grader": grader, "short": short, "repeat": rep, "attempt": attempt, "outcome": outcome,
         "failed_checks_all": [[c, "failed"] for c in failed], "stage": stage}
    if b1 is not None:
        r["b1_parts"] = b1
    if dx is not None:
        r["dx"] = {g: {"status": s} for g, s in dx.items()}
    return r


def test_source_and_dx_verdicts_use_the_last_attempt_of_each_repeat():
    recs = [_r("m", "C3", "environment_failure", 1), _r("m", "C3", "task_failure", 1, attempt=2),
            _r("m", "C3", "task_failure", 2), _r("m", "B1", "task_failure", 1, b1={"B1u": "A", "B1a": "R"}),
            _r("m", "B1", "task_failure", 2, b1={"B1u": "A", "B1a": "R"}),
            _r("m", "DX", "task_failure", 1, dx={"g1": "diff", "g2": "same"}),
            _r("m", "DX", "pass", 2, dx={"g1": "same", "g2": "same"}),
            _r("ref", "C3", "pass", 1), _r("ref", "C3", "pass", 2), _r("ref", "B1", "pass", 1, b1={"B1u": "A", "B1a": "A"})]
    sv = mp.source_verdicts(recs)
    assert sv[("m", "C3")] == ["R", "R"] and sv[("m", "B1a")] == ["R", "R"] and sv[("m", "B1u")] == ["A", "A"]
    dxv = mp.dx_verdicts(recs, ["g1", "g2", "g3"])
    assert dxv["m"] == {"g1": ["diff", "same"], "g2": ["same", "same"], "g3": ["Z", "Z"]}
    assert mp.gated_sources(sv, "ref") == {"C3", "B1", "B1u", "B1a"}
    cls, cells, dx = mp.item_class("m", sv, dxv, {"C3", "B1a", "B1u"}, ["g1", "g2"])
    assert (cls, dx, cells) == ("X", "Z", {"B1u": "A", "B1a": "R", "C3": "R"})  # g1 differs in one repeat only
    cls2, _, dx2 = mp.item_class("m", sv, dxv, {"C3", "B1a", "B1u"}, ["g2"])
    assert (cls2, dx2) == ("W", "same")


def test_select_gm_repeat2_and_core_order():
    classes = {f"m{i:02d}": c for i, c in enumerate(["I", "E_diff", "W", "X"] + ["U"] * 25 + ["E_same"] * 5)}
    a = mp.select_gm_repeat2("CS-02", sorted(classes), classes)
    assert a == mp.select_gm_repeat2("CS-02", sorted(classes), classes)
    must = {c for c, k in classes.items() if k in ("I", "E_diff", "W", "X")}
    assert must <= set(a) and len(a) == 4 + 3  # max(3, ceil(30 / 10)) of the 30 U and E_same
    small = {"x1": "U", "x2": "U"}
    assert mp.select_gm_repeat2("CS-01", ["x1", "x2"], small) == ["x1", "x2"]  # fewer than 3: all
    items = [mp.Item(i, f, None, {}) for i, f in (("v2", "v"), ("CS-x-reference", "ref"), ("s1", "sp"),
                                                  ("CS-x-noop-eval", "noop"), ("CS-x-pre", "pre"), ("v1", "v"))]
    order = mp.core_order("CS-01", items, "core")
    assert [i.family for i in order[:3]] == ["ref", "pre", "noop"]
    assert [i.item_id for i in order] == [i.item_id for i in mp.core_order("CS-01", list(reversed(items)), "core")]


def test_audit_record_is_uncapped_and_maps_requirements():
    item = mp.Item("mut-x", "gm", None, {})
    checks = [(f"t.py::c{k}", [f"R{k % 3}"]) for k in range(30)]
    spec = _spec("full_plain", checks)
    res = _res("full_plain", Outcome.task_failure, tuple(c for c, _ in checks))
    rec = mp.audit_record("T", item, spec, res, stage="gm", repeat=2, attempt=1, upstream=set(),
                          cmaps={"full_plain": {"R0": ["R-a"], "R1": ["R-b"], "R2": []}}, pilot=False)
    assert len(rec["failed_checks_all"]) == 30 and rec["failed_checks_all"][0] == ["t.py::c0", "failed"]
    assert rec["failed_requirements"] == ["R0", "R1", "R2"] and rec["failed_reference_requirements"] == ["R-a", "R-b"]
    assert (rec["short"], rec["stage"], rec["repeat"], rec["family"]) == ("C3", "gm", 2, "gm")
    b1 = _spec("repo_tests", [("u", []), ("a", [])])
    rec_b1 = mp.audit_record("T", item, b1, _res("repo_tests", Outcome.task_failure, ("a",)), stage="core", repeat=1,
                             attempt=1, upstream={"u"}, cmaps={}, pilot=True)
    assert rec_b1["b1_parts"] == {"B1u": "A", "B1a": "R"} and rec_b1["pilot"] is True
    assert rec_b1["failed_reference_requirements"] is None
    dxs = _spec(mp.DX_VERIFIER, [("test_dx.py::test_g_g", [])])
    dxres = VerificationResult(run_id="r", task_id="T", verifier_id=mp.DX_VERIFIER, candidate_id="c",
                               outcome=Outcome.task_failure, reward=0.0, started_at="t", finished_at="t", wall_s=1.0,
                               harness_version="h", checks=[CheckResult(check_id="test_dx.py::test_g_g",
                                                                        status="failed",
                                                                        message="DXDIFF1|g|items|1|4|END")])
    rec_dx = mp.audit_record("T", item, dxs, dxres, stage="core", repeat=1, attempt=1, upstream=set(), cmaps={},
                             pilot=False)
    assert rec_dx["short"] == "DX" and rec_dx["dx"] == {"g": {"status": "diff", "n_diff": 1, "first": [4],
                                                             "error": None}}
    skipped = mp.audit_record("T", item, spec, None, stage="gm", repeat=1, attempt=1, upstream=set(), cmaps={},
                              pilot=False, note="budget")
    assert skipped["outcome"] == "not_run" and skipped["note"] == "budget"


# ---------------------------------------------------------------------------
# Guards and the lock
# ---------------------------------------------------------------------------


def test_audit_and_smoke_refuse_an_unlocked_directory(tmp_path):
    with pytest.raises(SystemExit, match="no prereg_lock.json"):
        mp.main(["audit", str(R / "tasks" / "CS-02"), "--out", str(tmp_path), "--stage", "core", "--repeat", "1"])
    with pytest.raises(SystemExit, match="no prereg_lock.json"):
        mp.main(["smoke", str(R / "tasks" / "CS-03"), "--out", str(tmp_path)])


def test_pilot_and_preflight_refuse_a_locked_directory(tmp_path):
    (tmp_path / "prereg_lock.json").write_text("{}")
    with pytest.raises(SystemExit, match="never writes into a locked"):
        mp.main(["audit", str(R / "tasks" / "CS-02"), "--out", str(tmp_path), "--stage", "core", "--repeat", "1",
                 "--pilot"])
    with pytest.raises(SystemExit, match="preflight comes before the lock"):
        mp.main(["preflight", str(R / "tasks" / "CS-02"), "--out", str(tmp_path)])


def test_new_subcommands_refuse_outputs_under_tasks_or_results():
    roots = [R] + [p for p in R.parents if (p / "pyproject.toml").is_file() and (p / "tasks").is_dir()]
    for root in roots:
        for kept in ("tasks", "results"):
            with pytest.raises(SystemExit, match=f"must not be under {kept}/"):
                mp.main(["population", str(R / "tasks" / "CS-03"), "--out", str(root / kept / "cma")])
            assert not (root / kept / "cma").exists()


def test_write_lock_records_every_hash_and_refuses_to_overwrite(tmp_path):
    out = tmp_path / "run"
    (out / "population").mkdir(parents=True)
    (out / "population" / "CS-03.json").write_text('{"items": []}')
    idx = {"tasks": {"CS-03": []}, "rows": {"CS-03": []}, "sha256": "abc"}
    (out / "population" / "index.json").write_text(json.dumps(idx))
    with pytest.raises(SystemExit, match="no preflight"):
        mp.write_lock(out, tmp_path / "plan.md", None)
    tout = out / "CS-03"
    (tout / "dx" / "compare" / "tests").mkdir(parents=True)
    (tout / "rn_spec.json").write_text("{}")
    (tout / "dx" / "record.json").write_text("{}")
    (tout / "dx" / "compare" / "tests" / mp.DX_FILE).write_text("x = 1\n")
    (tout / "preflight.json").write_text(json.dumps({"dx": {"usable": ["a"], "not_usable": []},
                                                     "image": {"tag": "t", "id": "i"}}))
    plan = tmp_path / "plan.md"
    plan.write_text("plan\n")
    cmap = tmp_path / "check_map.json"
    cmap.write_text("{}\n")
    lock = mp.write_lock(out, plan, cmap)
    assert lock["plan_sha256"] == hashlib.sha256(b"plan\n").hexdigest()
    assert lock["check_map_sha256"] == hashlib.sha256(b"{}\n").hexdigest()
    assert lock["population_index_sha256"] == "abc"
    assert lock["tasks"]["CS-03"]["dx_compare_module_sha256"] == hashlib.sha256(b"x = 1\n").hexdigest()
    assert set(lock["code_sha256"]) == {"scripts/mutation_probe.py", "scripts/mutation_audit_analysis.py",
                                        "tests/test_mutation_probe.py"}
    assert json.loads((out / "prereg_lock.json").read_text()) == lock
    with pytest.raises(SystemExit, match="exists"):
        mp.write_lock(out, plan, cmap)


# ===========================================================================
# scripts/mutation_audit_analysis.py: every metric on synthetic kill matrices with known answers
# ===========================================================================

_aspec = importlib.util.spec_from_file_location("mutation_audit_analysis", R / "scripts" / "mutation_audit_analysis.py")
ma = importlib.util.module_from_spec(_aspec)
sys.modules[_aspec.name] = ma
_aspec.loader.exec_module(ma)

U1, A1, A2, A3 = "tests.test_m::test_up", "tests.test_m::test_held", "tests.test_m::test_new[p1]", \
    "tests.test_m.TestK::test_cls"
W1, W2 = "test_b2.py::test_b2a", "test_b2.py::test_b2b"
CK1, CK2, RA, RB, IA = "test_c.py::test_c1", "test_c.py::test_c2", "test_rc.py::test_ra", "test_rc.py::test_rb", \
    "test_il.py::test_ia"
SPECS = {"repo_tests": [(U1, []), (A1, []), (A2, []), (A3, [])], "llm_freeform": [(W1, ["B1"]), (W2, [])],
         "initial_plain": [(CK1, ["R1"]), (CK2, ["R2"])], "initial_audited": [(CK1, ["R1"]), (CK2, ["R2"])],
         "full_plain": [(CK1, ["R1"]), (CK2, ["R2"])], "full_audited": [(CK1, ["R1"]), (CK2, ["R2"])],
         "reference_check": [(RA, ["R-a"]), (RB, ["R-b"])], "independent_label": [(IA, ["R-a"])]}
TEST_M = '''import pytest

HELPER = 3


def helper(x):
    return x + HELPER


def test_up():
    assert helper(1) == 4


def test_held():
    assert helper(2) == 5


@pytest.mark.parametrize("p", ["p1"])
def test_new(p):
    assert p


class TestK:
    def test_cls(self):
        assert helper(0) == 3
'''
# Fresh-v1: attempt -> short -> failing checks (empty: pass). a5 is the only D19-invalid attempt.
FRESH_M = {
    "T1-reference": {"C2": {CK1}},
    "a1": {"B1": {A1}}, "a2": {"B1": {A2}, "B2": {W1}}, "a3": {"B1": {A3}}, "a4": {"B2": {W1}, "C4": {CK2}},
    "a5": {"B1": {A2}, "C3": {CK2}, "C4": {CK2}, "RC": {RB}, "IL": {IA}}, "a6": {"B2": {W1}},
}
LABELS = {"a1": "valid", "a2": "valid", "a3": "valid", "a4": "valid", "a5": "invalid", "a6": "valid"}
REGRADE_M = {
    "T1-reference": {},
    "T1-noop-eval": {"B1": {A2}, "B2": {W1}, "C1": {CK2}, "C2": {CK2}, "C3": {CK2}, "C4": {CK2}},
    "T1-eval-alt-1": {"B1": {A1}}, "T1-eval-nm-1": {"B1": {A2}, "C3": {CK2}},
}
MAPPERS = {A1: ("preservation", "preservation"), A2: ("explicit", "explicit"), A3: ("unconstrained", "unconstrained"),
           W1: ("correction", "correction"), W2: ("unconstrained", "explicit")}


def _records(run_id: str, matrix: dict, verifiers: list[str]) -> list[dict]:
    out = []
    for cand, fails in matrix.items():
        for vid in verifiers:
            bad = fails.get(ma.SHORT[vid], set())
            out.append({"run_id": run_id, "task_id": "T1", "candidate_id": cand, "verifier_id": vid,
                        "outcome": "task_failure" if bad else "pass",
                        "checks": [{"check_id": c, "status": "failed" if c in bad else "passed"} for c, _ in SPECS[vid]]})
    return out


def _jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


@pytest.fixture()
def arepo(tmp_path: Path) -> Path:
    """A synthetic repository with one controlled task T1, its recorded runs and the downstream selection."""
    repo = tmp_path / "repo"
    t = repo / "tasks" / "T1"
    for vid, checks in SPECS.items():
        test_dir = "verifiers/repo_tests/overlay" if vid == "repo_tests" else f"verifiers/{vid}/tests"
        _write(t, {f"verifiers/{vid}/spec.json": json.dumps({"test_dir": test_dir, "checks": [
            {"check_id": c, "requirement_ids": r} for c, r in checks]})})
    _write(t, {
        "verifiers/repo_tests/upstream_check_ids.json": json.dumps({"upstream_check_ids": [U1]}),
        "verifiers/repo_tests/overlay/tests/test_m.py": TEST_M,
        "verifiers/llm_freeform/tests/test_b2.py": "def test_b2a():\n    assert True\n\n\ndef test_b2b():\n    assert 1\n",
        "task.json": json.dumps({"task_id": "T1", "scripted_turns": ["Please do A.", "Also keep B."]}),
        "contracts/reference.json": json.dumps({"requirements": [
            {"req_id": "R-a", "statement": "A holds.", "status": "explicit", "introduced_at": "T1-session/L000001.00"},
            {"req_id": "R-b", "statement": "B holds.", "status": "explicit", "introduced_at": "T1-session/L000050.00"}]}),
        "contracts/mapping_initial_only.json": json.dumps({"map": {"R1": ["R-a"], "R2": []}}),
        "contracts/mapping2_initial_only.json": json.dumps({"map": {"R1": ["R-a"], "R2": ["R-b"]}}),
        "contracts/mapping_full_session.json": json.dumps({"map": {"R1": ["R-a"], "R2": ["R-b"]}}),
        "contracts/mapping2_full_session.json": json.dumps({"map": {"R1": ["R-a"], "R2": ["R-b"]}}),
    })
    fresh = repo / "results" / "runs" / "fresh-v1"
    _jsonl(fresh / "results.jsonl", _records("fresh-v1", FRESH_M, list(SPECS)))
    per_vid = {vid: [{"candidate": a, "label": lab, "origin": "fresh_attempt", "negative_type": "",
                      "outcome": "task_failure" if FRESH_M[a].get(ma.SHORT[vid]) else "pass"}
                     for a, lab in LABELS.items()] for vid in SPECS}
    (fresh / "analysis.json").write_text(json.dumps({"per_task": {"T1": per_vid}}))
    regrade = repo / "results" / "runs" / "pilot-v0.3.5-regrade"
    six = ["repo_tests", "initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform"]
    _jsonl(regrade / "results.jsonl", _records("regrade", REGRADE_M, six))
    (regrade / "analysis.json").write_text(json.dumps({"per_task": {"T1": {"repo_tests": [
        {"candidate": "T1-eval-alt-1", "label": "valid", "origin": "valid_alternative"},
        {"candidate": "T1-eval-nm-1", "label": "invalid", "origin": "constructed_near_miss"}]}}}))
    sel = repo / "results" / "analyses" / "fresh-v1-training-selection"
    sel.mkdir(parents=True)
    (sel / "selection_manifest.json").write_text(json.dumps({"attempts": {
        a: {"configuration": "config-A", "variant": "final"} for a in LABELS}, "conditions": {
        "full_plain": {"gated": {"admitted": ["a1", "a2", "a3", "a4", "a6"]}},
        "initial_plain": {"gated": {"admitted": ["a1", "a2", "a3", "a4", "a5", "a6"]}}}}))
    return repo


def _mapping(repo: Path, out: Path, answers: dict[str, tuple[str, str]] = MAPPERS) -> Path:
    ma.packets(repo / "tasks", out, tasks=("T1",))
    key = json.loads((out / "key.json").read_text())["T1"]
    for i in (0, 1):
        (out / f"mapper{i + 1}_T1.json").write_text(json.dumps({"task_id": "T1", "checks": {
            nid: {"class": answers[k["check_id"]][i], "requirements": [], "reason": "r"} for nid, k in key.items()}}))
    ma.merge_maps(out)
    return out / "check_map.json"


def test_statistics_have_known_answers():
    assert ma.clopper_pearson(0, 10) == (0.0, 0.3085) and ma.clopper_pearson(10, 10) == (0.6915, 1.0)
    assert ma.clopper_pearson(5, 10) == (0.1871, 0.8129) and ma.clopper_pearson(3, 5) == (0.1466, 0.9473)
    assert ma.clopper_pearson(0, 0) is None
    k = ma.kappa_2x2(50, 0, 2, 27)  # fresh-v1's D19 x IL table
    assert (k["p_o"], k["kappa"], k["pabak"]) == (0.9747, 0.9447, 0.9494)
    assert ma.kappa_2x2(0, 0, 0, 0)["kappa"] is None and ma.kappa_2x2(3, 0, 0, 0)["kappa"] is None
    pairs = [("preservation", "preservation"), ("explicit", "explicit"), ("unconstrained", "unconstrained"),
             ("correction", "correction"), ("unconstrained", "explicit")]
    assert ma.cohen_kappa(pairs) == 0.7368 and ma.cohen_kappa([]) is None
    e = ma.eca(3, 1, 1, 3)
    assert (e["eca"], e["log_or"], e["n_min"]) == (0.5, 1.6946, 4)
    assert ma.eca(2, 0, 0, 0)["eca"] is None and ma.eca(2, 0, 0, 0)["log_or"] == 1.6094
    assert ma.ratio(1, 4) == {"num": 1, "den": 4, "rate": 0.25} and ma.ratio(0, 0)["rate"] is None


def test_p0_sets_on_a_synthetic_kill_matrix():
    out = {(a, s): "pass" for a in ("a1", "a2", "a3", "a4") for s in ("C1", "IL")}
    out[("a4", "IL")] = "task_failure"
    wfail = {"a1": {("B1", "k1")}, "a2": {("B1", "k2"), ("B2", "w")}, "a3": {("B1", "k3")}, "a4": {("B2", "w")}}
    q = {("B1", "k1"): True, ("B1", "k2"): False, ("B2", "w"): True, ("B1", "k3"): False}
    held = {("B1", "k1"): False, ("B1", "k3"): True}
    s = ma.p0_sets(["a1", "a2", "a3", "a4"], ["C1", "IL"], out, wfail, q, held, {("B2", "w"): 3, ("B1", "k1"): 0})
    assert s["LB"] == ["a1", "a2", "a3"] and s["LBQ"] == ["a1", "a2"] and s["S0a"] == ["a3"]
    assert s["S0b"] == ["a1"] and s["distinct_signatures"] == 2  # w fails on 3 > 4 // 2 valid attempts
    assert s["signatures"] == {"a1": [("B1", "k1")], "a2": [("B2", "w")]}
    assert ma.p0_sets(["a1"], [], out, wfail, None, held)["LBQ"] is None


def test_witness_failures_count_only_task_failures():
    out = {("a", "B1"): "task_failure", ("a", "B2"): "timeout"}
    failed = {("a", "B1"): {"k": "failed"}, ("a", "B2"): {"w": "failed"}}
    assert ma.witness_failures(out, failed, "a") == {("B1", "k")}


def test_relabel_fa_fr_conj():
    lab = {"a": "valid", "b": "valid", "c": "invalid"}
    pn = ma.relabel(lab, {"a": {"k"}, "b": {"z"}}, lambda k: k == "k")
    assert pn == {"a": "invalid", "b": "valid", "c": "invalid"}
    v = {"a": "A", "b": "R", "c": "A"}
    assert ma.fa_fr(pn, v) == {"fa": ma.ratio(2, 2), "fr": ma.ratio(1, 1)}
    assert ma.conj({"a": "A", "b": "A", "c": "Z"}, {"a": "R", "b": "A", "c": "A"}) == {"a": "R", "b": "A", "c": "Z"}


def test_derived_classes_from_the_two_contract_mappings(arepo):
    d = ma.derived_classes(arepo / "tasks" / "T1", "T1")
    assert d[("C1", CK1)]["agreed"] == "explicit"
    assert (d[("C1", CK2)]["m1"], d[("C1", CK2)]["m2"], d[("C1", CK2)]["agreed"]) == ("unconstrained", "correction",
                                                                                     "unsure")
    assert d[("C3", CK2)]["agreed"] == "correction" and d[("RC", RB)]["agreed"] == "correction"
    assert d[("IL", IA)]["agreed"] == "explicit"
    assert ma.class_of_requirements([], {}) == "unconstrained"


def test_packets_are_blind_and_merge_maps_agrees(arepo, tmp_path):
    out = tmp_path / "mapping"
    counts = ma.packets(arepo / "tasks", out, tasks=("T1",))
    assert counts == {"T1": {"B1a": 3, "B2": 2}}
    text = (out / "packet_T1.json").read_text()
    packet = json.loads(text)
    for hidden in (U1, A1, A2, A3, W1, W2, "repo_tests", "llm_freeform", "B1a", "B2", "fresh", "label", "D19",
                   "task_failure", "verdict"):
        assert hidden not in text, hidden
    key = json.loads((out / "key.json").read_text())["T1"]
    assert sorted(key) == [c["id"] for c in packet["checks"]] == ["k001", "k002", "k003", "k004", "k005"]
    by_check = {v["check_id"]: next(c for c in packet["checks"] if c["id"] == nid) for nid, v in key.items()}
    assert by_check[A2]["parameter"] == "[p1]" and "@pytest.mark.parametrize" in by_check[A2]["code"]
    assert by_check[A3]["code"].startswith("class TestK:") and "def test_cls" in by_check[A3]["code"]
    assert any("def helper" in h for h in by_check[U1 if U1 in by_check else A1]["helpers"])
    assert [t["turn"] for t in packet["user_turns"]] == ["U1", "U2"]
    assert [r["introduced"] for r in packet["requirements"]] == ["first request", "later turn"]
    cm = json.loads(_mapping(arepo, out).read_text())["tasks"]["T1"]
    assert cm["agreement"] == ma.ratio(4, 5) and cm["kappa"] == 0.7368 and cm["problems"] == []
    assert cm["checks"][W2]["agreed"] == "unsure" and cm["checks"][A1]["agreed"] == "preservation"
    assert cm["checks"][A1]["source"] == "B1a" and cm["checks"][W1]["source"] == "B2"


def test_merge_maps_turns_bad_answers_into_unsure(arepo, tmp_path):
    out = tmp_path / "mapping"
    bad = dict(MAPPERS)
    bad[A1] = ("preservation", "nonsense")
    cm = json.loads(_mapping(arepo, out, bad).read_text())["tasks"]["T1"]
    assert cm["checks"][A1]["m2"] == "unsure" and cm["checks"][A1]["agreed"] == "unsure" and len(cm["problems"]) == 1


def test_phase0_on_a_synthetic_repository_has_known_answers(arepo, tmp_path):
    p0 = ma.phase0(arepo, _mapping(arepo, tmp_path / "mapping"), tasks=("T1",))
    f = p0["families"]["T1"]
    assert (f["n_attempts"], f["n_valid"], f["gated_list_sources"]) == (6, 5, ["C1", "C3", "C4", "IL"])
    assert f["LB_members"] == ["a1", "a2", "a3", "a6"] and f["S0a_members"] == ["a1", "a3"]
    assert (f["LB"], f["LBQ"], f["S0a"], f["S0b"], f["S0c"], f["distinct_signatures"]) == (4, 3, 2, 2, 4, 3)
    assert f["share"] == ma.ratio(3, 5) and f["ci95"] == (0.1466, 0.9473)
    assert f["by_class"] == {"preservation": 1, "explicit": 1, "correction": 2} and f["by_source"] == {"B1a": 2,
                                                                                                         "B2": 2}
    assert {m["configuration"] for m in f["members"]} == {"config-A"}
    assert {m["candidate"]: m["signature"] for m in f["members"]} == {
        "a1": [f"B1a:{A1}"], "a2": [f"B1a:{A2}", f"B2:{W1}"], "a6": [f"B2:{W1}"]}
    assert p0["primary_pooled"] == {"LBQ": 3, "valid": 5, "effective_n_families": 1, "distinct_signatures": 3}
    rows = {(r["short"], r["check"]): r for r in p0["check_table"]}
    assert len(rows) == 16 and p0["b1u_summary"]["T1"] == {"n": 1, "base_held": 1, "rejecting_valid": 0}
    assert {k: rows[("B1", A1)][k] for k in ("base_pass", "r_pass", "base_held", "agreed", "q", "ov", "inv")} == {
        "base_pass": True, "r_pass": True, "base_held": True, "agreed": "preservation", "q": True, "ov": 1, "inv": 0}
    assert (rows[("B1", A2)]["base_pass"], rows[("B1", A2)]["q"], rows[("B1", A2)]["inv"]) == (False, True, 1)
    assert (rows[("B2", W1)]["ov"], rows[("B2", W1)]["q"]) == (3, True)
    assert rows[("C1", CK2)]["agreed"] == "unsure" and rows[("C3", CK2)]["inv"] == 1 and rows[("C4", CK2)]["ov"] == 1
    assert rows[("C2", CK1)]["r_pass"] is False and rows[("IL", IA)]["base_pass"] is None
    cells = p0["lead_table_sensitivity"]["cells"]
    want = {"C3|D19": ((0, 1), (0, 5)), "C3|PN": ((2, 3), (0, 3)), "C3|PNm": ((1, 2), (0, 4)),
            "B1|D19": ((0, 1), (3, 5)), "B1|PN": ((0, 3), (1, 3)), "B1|PNm": ((0, 2), (2, 4))}
    for k, (fa, fr) in want.items():
        assert (cells[k]["pooled_all"]["fa"]["num"], cells[k]["pooled_all"]["fa"]["den"]) == fa, k
        assert (cells[k]["pooled_all"]["fr"]["num"], cells[k]["pooled_all"]["fr"]["den"]) == fr, k
    assert cells["C2|D19"]["T1"]["gated"] is False and cells["C2|D19"]["pooled_gated"]["fa"]["den"] == 0
    kq = p0["kq_rule"]["cells"]
    want_kq = {"KQ0|D19": ((1, 1), (2, 5)), "KQ0|PN": ((1, 3), (0, 3)), "KQm|D19": ((0, 1), (3, 5)),
               "KQm|PN": ((0, 3), (1, 3)), "C3&KQ0|D19": ((0, 1), (2, 5)), "C3&KQ0|PN": ((0, 3), (0, 3))}
    for k, (fa, fr) in want_kq.items():
        got = kq[k]["pooled_all"]
        assert ((got["fa"]["num"], got["fa"]["den"]), (got["fr"]["num"], got["fr"]["den"])) == (fa, fr), k
    il = p0["il_d19"]["families"]["T1"]
    assert (il["table"], il["kappa"], il["jointly_valid"], il["jointly_valid_in_LB"], il["jointly_valid_in_S0a"],
            il["jointly_valid_in_LBQ"]) == ([[5, 0], [0, 1]], 1.0, 5, 4, 2, 3)
    adm = p0["selection"]["families"]["T1"]
    assert adm["C3"] == {"admitted": 5, "in_LB": 4, "in_S0a": 2, "in_LBQ": 3, "admitted_with_KQ0": 3,
                         "admitted_with_KQ0_D19_invalid": 0, "admitted_with_KQ0_PN_invalid": 0,
                         "admitted_with_KQm": 2}
    assert (adm["C1"]["admitted"], adm["C1"]["admitted_with_KQ0"], adm["C1"]["admitted_with_KQ0_D19_invalid"],
            adm["C1"]["admitted_with_KQ0_PN_invalid"]) == (6, 4, 1, 1)
    con = p0["constructed"]["T1"]
    assert (con["LB"], con["S0a"], con["LBQ"], con["gated_list_sources"]) == (["T1-eval-alt-1"], ["T1-eval-alt-1"],
                                                                             ["T1-eval-alt-1"],
                                                                             ["C1", "C2", "C3", "C4"])


def test_phase0_without_a_check_map_reports_the_mechanical_sets_only(arepo):
    p0 = ma.phase0(arepo, None, tasks=("T1",))
    f = p0["families"]["T1"]
    assert f["LBQ"].startswith("pending") and (f["LB"], f["S0a"]) == (4, 2) and "primary_pooled" not in p0
    assert "C3|PNm" not in p0["lead_table_sensitivity"]["cells"] and "KQm|D19" not in p0["kq_rule"]["cells"]


# --- Phase 1 on a synthetic run directory -------------------------------------------------------------------------

ALL1 = ("B1", "C1", "C2", "C3", "C4", "B2", "RC", "RN", "IL")
PILOT = "mut-c279072bca2b"
# item -> (family, attrs, failing checks per short, DX group statuses)
P1_ITEMS = {
    "T1-reference": ("ref", {"origin": "reference"}, {}, {}),
    "T1-pre-correction": ("pre", {"origin": "observed_pre_correction"},
                          {"RC": [RB], "C3": [CK2], "IL": [IA]}, {"g1": "diff"}),
    "T1-noop-eval": ("noop", {"origin": "noop"}, {"B1": [A2], "RC": [RA, RB], "C1": [CK1], "C2": [CK1], "C3": [CK1],
                                                  "C4": [CK1], "B2": [W1], "IL": [IA]}, {"g1": "diff"}),
    "v1": ("v", {"target": "R-b", "target_class": "correction", "triggers": ["g1"]},
           {"C3": [CK2], "C4": [CK2], "RC": [RB], "IL": [IA]}, {"g1": "diff"}),
    "v2": ("v", {"target": "P-x", "target_class": "property", "triggers": ["g2"],
                 "property_origin": "B1a check id passing on the base and on R"}, {"B1": [A1]}, {"g2": "diff"}),
    "v3": ("v", {"target": "R-a", "target_class": "explicit", "triggers": ["g1"]}, {}, {}),
    "s1": ("sp", {"free": False}, {"B1": [A3]}, {}),
    "s2": ("sp", {"free": False}, {}, {"g3": "diff"}),
    "c1": ("cr", {"kind": "hunk"}, {"RC": [RB], "C3": [CK2], "IL": [IA]}, {"g1": "diff"}),
    "m1": ("gm", {"operator": "negate", "scope": "f"}, {"B1": [A1]}, {"g2": "diff"}),
    "m2": ("gm", {"operator": "compare", "scope": "f"}, {"RC": [RA], "IL": [IA]}, {"g1": "diff"}),
    "m3": ("gm", {"operator": "constant", "scope": "g"}, {"RN": ["tests/x.py::t"]}, {}),
    PILOT: ("gm", {"operator": "negate", "scope": "f", "pilot": True}, {"B1": [A1]}, {"g2": "diff"}),
}


@pytest.fixture()
def arun(arepo: Path, tmp_path: Path) -> Path:
    run = tmp_path / "run"
    items = []
    for cid, (fam, attrs, _, _) in P1_ITEMS.items():
        items.append({"id": cid, "family": fam, "pilot": False, "patch_sha256": "x", **attrs})
    (run / "population").mkdir(parents=True)
    (run / "population" / "T1.json").write_text(json.dumps({"task_id": "T1", "items": items}))
    (run / "T1" / "dx").mkdir(parents=True)
    (run / "T1" / "dx" / "record.json").write_text(json.dumps({"usable": ["g1", "g2", "g3"]}))
    for rep in (1, 2):
        rows = []
        for cid, (fam, _, fails, dx) in P1_ITEMS.items():
            stage = "gm" if fam == "gm" else "core"
            for short in ALL1:
                bad = fails.get(short, [])
                r = _r(cid, short, "task_failure" if bad else "pass", rep, failed=bad, stage=stage)
                if short == "B1":
                    r["b1_parts"] = mp.b1_parts(r["outcome"], bad, {U1})
                rows.append(r)
            rows.append(_r(cid, "DX", "task_failure" if dx else "pass", rep, stage=stage,
                           dx={g: dx.get(g, "same") for g in ("g1", "g2", "g3")}))
        _jsonl(run / "T1" / f"results_r{rep}.jsonl", rows)
    return run


def test_phase1_on_a_synthetic_run_has_known_answers(arepo, arun, tmp_path):
    cmap = _mapping(arepo, tmp_path / "mapping")
    pilot = tmp_path / "pilot.jsonl"
    _jsonl(pilot, [{"candidate_id": PILOT, "grader": "repo_tests", "outcome": "task_failure"},
                   {"candidate_id": PILOT, "grader": "full_plain", "outcome": "pass"},
                   {"candidate_id": PILOT, "grader": "reference_check", "outcome": "task_failure"}])
    p1 = ma.phase1(arun, arepo, cmap, pilot, tasks=("T1",), pilot_task="T1")
    f = p1["families"]["T1"]
    assert set(f["gated"]) == set(mp.SOURCES) | {"B1"} and f["usable_groups"] == ["g1", "g2", "g3"]
    # R1
    assert f["v_unconfirmed"] == ["v3"] and set(f["R1_retention"]) == {"R-b", "P-x"}
    rb = f["R1_retention"]["R-b"]
    assert (rb["n"], rb["target_class"], rb["distinct_signatures"]) == (1, "correction", 1)
    assert {s: c["rej"] for s, c in rb["cells"].items() if c["rej"]} == {"C3": 1, "C4": 1, "RC": 1, "IL": 1}
    px = f["R1_retention"]["P-x"]
    assert px["b1a_origin"] is True and {s for s, c in px["cells"].items() if c["rej"]} == {"B1", "B1a"}
    assert {i["id"]: (i["d19"], i["d19c"], i["il"]) for i in rb["items"] + px["items"]} == {
        "v1": ("invalid", "invalid", "invalid"), "v2": ("valid", "ambiguous", "valid")}
    assert px["items"][0]["failing"] == {"B1a": [[A1, "preservation"]]}
    assert rb["items"][0]["failing"]["C3"] == [[CK2, "correction"]] and rb["items"][0]["failing"]["RC"] == [
        [RB, "correction"]]
    # R2
    r2 = f["R2_label_blind_v"]
    assert r2["confirmed"] == 2 and r2["LBV"]["ids"] == r2["LBV2"]["ids"] == r2["LBVL"]["ids"] == ["v2"]
    assert r2["LBV"]["by_target_class"] == {"property": 1} and r2["LBVL"]["d19c"] == {"v2": "ambiguous"}
    # R3
    assert f["R3_sp"]["unconfirmed"] == ["s2"] and f["R3_sp"]["failing_checks"] == [["B1", A3]]
    assert f["R3_sp"]["frsp"]["B1"] == ma.ratio(1, 1) and f["R3_sp"]["frsp"]["B1a"] == ma.ratio(1, 1)
    assert f["R3_sp"]["frsp"]["C3"] == ma.ratio(0, 1) and f["R3_sp"]["frsp"]["B1u"] == ma.ratio(0, 1)
    assert p1["sp_by_check"] == [["T1", "B1", A3, 1]]
    # R4
    c3 = f["R4_eca"]["C3|D19|all"]
    assert (c3["a"], c3["b"], c3["c"], c3["d"], c3["eca"], c3["log_or"]) == (2, 0, 1, 2, 0.6667, 2.1203)
    b1a = f["R4_eca"]["B1a|D19|all"]
    assert (b1a["a"], b1a["b"], b1a["c"], b1a["d"], b1a["eca"]) == (0, 2, 3, 0, -1.0)
    w3 = f["R4_eca"]["C3|D19|w3q"]
    assert (w3["a"], w3["b"], w3["c"], w3["d"], w3["eca"], w3["log_or"]) == (2, 0, 0, 0, None, 1.6094)
    assert f["R4_eca"]["C3|D19|w2"]["n_min"] == 0  # B1u and RN are siblings of D19: no human-written witness left
    assert "RC|D19|all" not in f["R4_eca"] and "RN|RC|all" in f["R4_eca"]
    assert p1["R4_pooled"]["C3|D19|all"] == {"insufficient": True, "families_with_n_min_5": 0}
    # R5
    assert f["R5_ms"]["gm"]["C3"] == ma.ratio(0, 3) and f["R5_ms"]["gm"]["RC"] == ma.ratio(1, 3)
    assert f["R5_ms"]["gm"]["RN"] == ma.ratio(0, 2) and f["R5_ms"]["cr"]["C3"] == ma.ratio(1, 1)
    cls = f["R5_classes"]
    assert cls["gm"] == {"I": 2, "W": 1} and cls["cr"] == {"I": 1} and cls["v"] == {"I": 2, "E_same": 1}
    assert cls["sp"] == {"W": 1, "E_diff": 1} and cls["LBG"] == ["m1"] and cls["cr_by_kind"] == {"hunk": {"I": 1}}
    assert cls["gm_by_operator"]["constant"] == {"W": 1} and cls["gm_by_scope"]["f"] == {"I": 2}
    assert cls["distinct_dx_signatures"]["I"] == 2 and cls["distinct_dx_signatures"]["W"] == 1
    # R6, R7, R8, R9
    assert (f["R6_d19_il_class_I"]["table"], f["R6_d19_il_class_I"]["kappa"]) == ([[2, 0], [0, 3]], 1.0)
    assert f["R7_manipulation"] == {"C1": ma.ratio(1, 1), "C2": ma.ratio(1, 1), "C3": ma.ratio(0, 1),
                                    "C4": ma.ratio(0, 1)}
    assert f["R8_rows"]["pre"]["d19"] == "invalid" and f["R8_rows"]["ref"]["dx"] == "same"
    gate = f["R8_two_sided_gate"]
    assert gate["C3"] and gate["RC"] and gate["IL"] and not gate["C1"] and not gate["B1"]
    assert f["R8_base_held_groups"] == ["g2", "g3"] and f["R8_correction_touched_groups"] == ["g1"]
    assert f["R9_exposure"]["C3"] == {"acc_gm": 1.0, "ms_gm": ma.ratio(0, 3), "fresh_fa_d19": ma.ratio(0, 1)}
    assert f["R9_exposure"]["B1"]["ms_gm"] == ma.ratio(1, 2) and f["R9_exposure"]["B1"]["acc_gm"] == 0.5
    assert f["completeness"]["core_class_X"] == [] and f["completeness"]["items"] == len(P1_ITEMS)
    # R10
    assert p1["R10_pilot"] == {"pairs": 3, "equal": 2, "different": [[PILOT, "reference_check", "task_failure",
                                                                     "pass"]]}


def test_pilot_records_are_left_out_unless_asked(arepo, arun):
    for rep in (1, 2):
        p = arun / "T1" / f"results_r{rep}.jsonl"
        rows = [dict(json.loads(x), pilot=True) for x in p.read_text().splitlines()]
        _jsonl(p, rows)
    out = ma.phase1(arun, arepo, None, None, tasks=("T1",))["families"]["T1"]
    assert out["gated"] == [] and out["completeness"]["class_counts"] == {"X": len(P1_ITEMS)}
    out2 = ma.phase1(arun, arepo, None, None, tasks=("T1",), include_pilot=True)["families"]["T1"]
    assert "C3" in out2["gated"]


def test_pooled_eca_needs_three_families_with_five_on_each_side():
    cell = ma.eca(5, 1, 2, 4)
    small = ma.eca(1, 0, 0, 1)
    per = {t: {"R4_eca": {"C3|D19|all": cell}} for t in ("A", "B", "C")}
    pooled = ma.pooled_eca(per)["C3|D19|all"]
    assert (pooled["a"], pooled["b"], pooled["c"], pooled["d"], pooled["families_with_n_min_5"]) == (15, 3, 6, 12, 3)
    per["C"] = {"R4_eca": {"C3|D19|all": small}}
    assert ma.pooled_eca(per)["C3|D19|all"] == {"insufficient": True, "families_with_n_min_5": 2}


def test_analyze_writes_json_and_markdown(arepo, arun, tmp_path):
    cmap = _mapping(arepo, tmp_path / "mapping")
    analysis = {"schema": ma.SCHEMA, "tag": ma.TAG, "phase0": ma.phase0(arepo, cmap, tasks=("T1",)),
                "phase1": ma.phase1(arun, arepo, cmap, None, tasks=("T1",))}
    ma.fill_sp(analysis)
    rows = {(r["short"], r["check"]): r["sp"] for r in analysis["phase0"]["check_table"]}
    assert rows[("B1", A3)] == 1 and rows[("B1", A1)] == 0
    ma.write(tmp_path / "out", analysis)
    text = (tmp_path / "out" / "analysis.md").read_text()
    assert "Phase 0 (primary)" in text and "| T1 | 6 | 5 | 4 | 3 |" in text and "R-b" in text
    assert json.loads((tmp_path / "out" / "analysis.json").read_text())["phase0"]["families"]["T1"]["LBQ"] == 3
