"""The post hoc same-code view of fresh-v1 (scripts/same_code_view.py): it regenerates byte for byte from the run's records
and the base snapshots, its recorded view is the run's own analysis, its numbers follow from its groups, and it refuses
without snapshots or with an output directory inside the run records.

The committed view is an exploratory reading of recorded data, not a result of its own; these tests tie its numbers to the
records. The tests that rebuild it need the base snapshots (``snapshots/<task id>``) and are skipped where they are not built.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "results" / "runs" / "fresh-v1"
OUT = ROOT / "results" / "analyses" / "fresh-v1-same-code"
TASKS = ("CS-01", "CS-02", "CS-03", "CS-04")
SNAPSHOTS = all((ROOT / "snapshots" / t).is_dir() for t in TASKS)
STANDING = "post hoc, exploratory (not pre-specified)"


def _script():
    spec = importlib.util.spec_from_file_location("same_code_view", ROOT / "scripts" / "same_code_view.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def view() -> dict:
    return json.loads((OUT / "analysis.json").read_text())


@pytest.fixture(scope="module")
def run_analysis() -> dict:
    return json.loads((RUN / "analysis.json").read_text())


@pytest.mark.skipif(not SNAPSHOTS, reason="base snapshots not built here")
def test_the_committed_view_regenerates_byte_for_byte(capsys):
    assert _script().main(["--check"]) == 0
    assert "regenerates byte for byte" in capsys.readouterr().out


@pytest.mark.skipif(not SNAPSHOTS, reason="base snapshots not built here")
def test_two_builds_write_the_same_bytes(tmp_path):
    mod = _script()
    a, b = tmp_path / "1" / "view", tmp_path / "2" / "view"  # one name: the recorded command names the output by it
    assert mod.main(["--out", str(a)]) == 0
    assert mod.main(["--out", str(b)]) == 0
    for name in ("analysis.json", "analysis.md"):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name


def test_it_refuses_without_the_base_snapshots(tmp_path, capsys):
    assert _script().main(["--snapshots", str(tmp_path / "none"), "--out", str(tmp_path / "out")]) == 2
    err = capsys.readouterr().err
    assert "refused, nothing written" in err and "no base snapshot" in err
    assert not (tmp_path / "out").exists()


def test_it_never_writes_into_the_run_records(capsys):
    assert _script().main(["--out", str(RUN / "same-code")]) == 2
    assert "lies in results/runs/" in capsys.readouterr().err
    assert not (RUN / "same-code").exists()


def test_the_view_states_its_standing(view):
    assert view["standing"] == STANDING
    md = (OUT / "analysis.md").read_text(encoding="utf-8")
    assert md.splitlines()[2].startswith("*Post hoc, exploratory (not pre-specified).*")
    assert "pre-registered" not in md and "significant" not in md


def test_its_inputs_are_the_recorded_files(view):
    for rel, sha in view["inputs"].items():
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha, rel


def test_the_recorded_view_is_the_runs_own_analysis(view, run_analysis):
    rec = view["views"]["recorded"]
    assert rec["units"] == run_analysis["distinct_patches"]["n_distinct"]
    for c, d in rec["conditions"].items():
        for key in ("false_acceptance", "false_rejection"):
            x = run_analysis["conditions"][c][key]
            assert (d[key]["num"], d[key]["den"]) == (x["num"], x["den"]), (c, key)
        assert d["per_family"] == run_analysis["per_family"][c], c
        bn = run_analysis["by_negative_type"][c]
        assert d["kinds"]["correction_violator"] == bn["correction_violating"], c
        assert d["kinds"]["regression_only"] == bn["unspecified"], c  # the run's two unspecified are regression-only


def test_the_same_code_view_follows_from_its_groups(view, run_analysis):
    groups = view["same_code_groups"]
    assert all(g["labels_agree"] and g["independent_labels_agree"] and g["outcomes_agree_under_every_condition"]
               for g in groups)
    dropped = {(g["task_id"], m["candidate_id"]): m for g in groups for m in g["members"][1:]}
    assert all(g["members"][0]["candidate_id"] == g["representative"] for g in groups)
    rec, sc = view["views"]["recorded"], view["views"]["same_code"]
    assert sc["units"] == rec["units"] - len(dropped) == view["attempts"]["total"]["distinct_code"]
    for c in view["condition_order"]:
        inv = sum(m["d19_label"] == "invalid" for m in dropped.values())
        acc = sum(m["d19_label"] == "invalid" and m["outcomes"][c] == "pass" for m in dropped.values())
        r, s = rec["conditions"][c], sc["conditions"][c]
        assert s["false_acceptance"] == {"num": r["false_acceptance"]["num"] - acc, "den": r["false_acceptance"]["den"] - inv}
        assert s["false_rejection"] == r["false_rejection"]  # every dropped member is invalid
        cv = [m for m in dropped.values() if m["kind"] == "correction_violator"]
        assert s["kinds"]["correction_violator"] == {
            "accepted": r["kinds"]["correction_violator"]["accepted"] - sum(m["outcomes"][c] == "pass" for m in cv),
            "n": r["kinds"]["correction_violator"]["n"] - len(cv)}
    # The members' outcomes are the run's own.
    for g in groups:
        for m in g["members"]:
            for c, o in m["outcomes"].items():
                row = next(x for x in run_analysis["per_task"][g["task_id"]][c] if x["candidate"] == m["candidate_id"])
                assert row["outcome"] == o and row["label"] == m["d19_label"], (m["candidate_id"], c)


def test_the_numbers_the_text_reports(view):
    """The counts docs/results.md and the paper quote (through paper/make_tables.py's \\fv{sc.*} macros)."""
    assert len(view["same_code_groups"]) == 5 and {len(g["members"]) for g in view["same_code_groups"]} == {2}
    assert [g["task_id"] for g in view["same_code_groups"]].count("CS-01") == 4
    assert view["attempts"]["total"] == {"analysed": 79, "distinct_patches": 79, "distinct_code": 74}
    assert view["correction_violators"]["attempts"] == 27 and view["correction_violators"]["distinct_code"] == 22
    sc = view["views"]["same_code"]["conditions"]
    assert sc["initial_plain"]["false_acceptance"] == {"num": 19, "den": 24}
    assert sc["full_plain"]["false_acceptance"] == {"num": 2, "den": 24}
    assert sc["initial_plain"]["kinds"]["correction_violator"] == {"accepted": 19, "n": 22}
    fd = view["frozen_duplicates_section"]
    assert (fd["n_listed"], fd["n_graded_in_run"], fd["without_duplicates_equals_primary"]) == (3, 0, True)
    assert [d["candidate"] for d in view["same_code_outside_run"]] == ["CS-01-pre-correction"] * 2
    assert not any(d["split"] == "dev" or d["graded_in_run"] for d in view["same_code_outside_run"])
