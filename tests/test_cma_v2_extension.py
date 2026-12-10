"""scripts/cma_v2_extension.py: a group's stable status over two repeats, the stable statuses of the core DX rows, the
join of extension E1 on a synthetic run and its rendering, the verdict coding and rendering of description E2, the
published E2 against the run's own records, the rebuilt DX probe modules against their recorded hashes (and a tampered
record that must fail), and a tripwire that the committed CMA-v2 analysis, E1 and E2 regenerate byte for byte from their
records.

Offline: synthetic records in temporary directories, joined with the repository's committed fresh-v1 records; the last
tests read the committed records in results/analyses/mutation-audit-v2/. Nothing here runs Docker or a task's library.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

R = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("cma_v2_extension", R / "scripts" / "cma_v2_extension.py")
ext = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ext
_spec.loader.exec_module(ext)

PUBLISHED = R / ext.PUBLISHED


@pytest.mark.parametrize(("vals", "want"), [
    (["same", "same"], "same"), (["diff", "diff"], "diff"), (["same", "diff"], "Z"), (["diff", "same"], "Z"),
    (["Z", "Z"], "Z"), (["same"], "Z"), ([], "Z"), (["error", "error"], "Z"), (["same", "same", "same"], "Z"),
])
def test_a_group_is_stable_only_when_both_repeats_agree_on_same_or_diff(vals, want):
    assert ext.stable(vals) == want


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _dx_row(family: str, groups: dict[str, str], stage: str = "core") -> dict:
    return {"stage": stage, "short": "DX", "family": family, "dx": {g: {"status": s} for g, s in groups.items()}}


def test_core_row_statuses_use_only_core_dx_rows_and_the_preflights_usable_groups(tmp_path):
    t = "CS-09"
    (tmp_path / t).mkdir()
    (tmp_path / t / "preflight.json").write_text(json.dumps({"dx": {"usable": ["a", "b", "c"]}}), encoding="utf-8")
    r1 = [_dx_row("noop", {"a": "same", "b": "diff", "c": "same", "unusable": "same"}),
          _dx_row("pre", {"a": "diff", "b": "diff", "c": "same"}),
          _dx_row("ref", {"a": "same", "b": "same", "c": "same"}),
          _dx_row("noop", {"a": "diff", "b": "diff", "c": "diff"}, stage="gm"),  # not a core row: ignored
          {"stage": "core", "short": "RC", "family": "noop", "dx": {}}]  # not a DX row: ignored
    r2 = [_dx_row("noop", {"a": "same", "b": "diff", "c": "diff"}),
          _dx_row("pre", {"a": "diff", "b": "same"}),
          _dx_row("ref", {"a": "same", "b": "same", "c": "same"})]
    _write_jsonl(tmp_path / t / "results_r1.jsonl", r1)
    _write_jsonl(tmp_path / t / "results_r2.jsonl", r2)
    got = ext.core_row_status(tmp_path, t)
    assert got == {"noop": {"a": "same", "b": "diff", "c": "Z"},
                   "pre": {"a": "diff", "b": "Z", "c": "Z"},
                   "ref": {"a": "same", "b": "same", "c": "same"}}


def test_a_row_graded_in_one_repeat_only_is_never_stable(tmp_path):
    t = "CS-09"
    (tmp_path / t).mkdir()
    (tmp_path / t / "preflight.json").write_text(json.dumps({"dx": {"usable": ["a"]}}), encoding="utf-8")
    _write_jsonl(tmp_path / t / "results_r1.jsonl", [_dx_row("noop", {"a": "same"})])
    assert ext.core_row_status(tmp_path, t) == {"noop": {"a": "Z"}}


# ---------------------------------------------------------------- the E1 join on a synthetic run


def _fresh_rows(t: str) -> list[dict]:
    fan = json.loads((R / "results" / "runs" / "fresh-v1" / "analysis.json").read_text(encoding="utf-8"))
    return [r for r in fan["per_task"][t]["repo_tests"] if r["origin"] == "fresh_attempt"]


@pytest.fixture(scope="module")
def synthetic_e1(tmp_path_factory):
    """A run whose core NOOP row holds every usable group but the last, and extension gradings in which each valid
    attempt of CS-02 differs, stably, on the first group; one of them differs in one repeat only."""
    root = tmp_path_factory.mktemp("e1")
    run, xdir = root / "run", root / "ext"
    p0 = {"families": {}}
    gradings = []
    picked = {}
    for t in ext.TASKS:
        usable = sorted(ext.mp.dx_groups(t))[:3]
        (run / t).mkdir(parents=True)
        (run / t / "preflight.json").write_text(json.dumps({"dx": {"usable": usable}}), encoding="utf-8")
        noop = {g: "same" for g in usable[:-1]} | {usable[-1]: "diff"}
        for k in (1, 2):
            _write_jsonl(run / t / f"results_r{k}.jsonl", [_dx_row("noop", noop), _dx_row("ref", dict.fromkeys(
                usable, "same")), _dx_row("pre", dict.fromkeys(usable, "same"))])
        rows = _fresh_rows(t)
        valid = sorted(r["candidate"] for r in rows if r["label"] == "valid")
        lbq = valid[:2] if t == "CS-02" else []
        p0["families"][t] = {"members": [{"candidate": x} for x in lbq], "LB_members": lbq, "S0a_members": lbq}
        for r in rows:
            x = r["candidate"]
            for k in (1, 2):
                st = dict.fromkeys(usable, "same")
                if t == "CS-02" and r["label"] == "valid":
                    st[usable[0]] = "diff"
                    if x == valid[-1] and k == 2:
                        st[usable[0]] = "same"  # unstable: Z
                if t == "CS-02" and r["label"] == "valid" and x == valid[0]:
                    st[usable[-1]] = "diff"  # a difference on a group the base does not hold
                gradings.append({"task_id": t, "candidate_id": x, "repeat": k, "outcome": "task_failure",
                                 "dx": {g: {"status": s} for g, s in st.items()}})
        gradings.append({"task_id": t, "candidate_id": rows[0]["candidate"], "repeat": 3,
                         "outcome": "environment_failure"})  # an infrastructure record: counted, never joined
        picked[t] = {"usable": usable, "valid": valid, "lbq": lbq}
    _write_jsonl(xdir / "dx_fresh.jsonl", gradings)
    return ext.e1(R, run, xdir, p0), picked


def test_e1_counts_valid_attempts_with_a_stable_difference_on_a_base_held_group(synthetic_e1):
    res, picked = synthetic_e1
    f = res["families"]["CS-02"]
    usable, valid = picked["CS-02"]["usable"], picked["CS-02"]["valid"]
    assert f["usable_groups"] == usable and f["base_held_groups"] == usable[:-1]
    assert f["n_valid"] == len(valid) == 17
    assert sorted(f["valid_base_held_diff"]) == valid[:-1]  # the last valid attempt differs in one repeat only
    assert f["attempts"][valid[-1]]["Z"] == [usable[0]]
    assert f["attempts"][valid[0]]["other_diff"] == [usable[-1]]
    assert f["valid_diff_by_group"][usable[0]] == len(valid) - 1 and f["invalid_diff_by_group"][usable[0]] == 0
    assert f["LBQ_base_held_diff"] == picked["CS-02"]["lbq"] and f["LBQ_no_base_held_diff"] == []
    for t in ("CS-01", "CS-03", "CS-04"):
        g = res["families"][t]
        assert g["valid_base_held_diff"] == [] and g["Z_cells"] == 0
    assert res["dx_outcomes"] == {"environment_failure": 4, "task_failure": 2 * 79}
    assert res["pooled"]["valid_base_held_diff"] == len(valid) - 1 and res["pooled"]["Z_cells"] == 1


def test_e1_reads_each_sources_recorded_verdict_and_gates_it_on_the_reference(synthetic_e1):
    res, picked = synthetic_e1
    f = res["families"]["CS-02"]
    # The lead table's B1 rejections of valid attempts are all through the agent's added checks (B1a), none through
    # the upstream base tests (B1u), which cannot reject a label-valid attempt by construction.
    assert all(f["attempts"][x]["verdicts"]["B1u"] == "A" for x in picked["CS-02"]["valid"])
    assert "B1u" in f["gated_sources"] and set(f["gated_list_sources"]) <= set(ext.SOURCES)
    w = f["valid_base_held_diff"]
    assert sum(f["valid_base_held_diff_rejected_by"].values()) == sum(len(f["attempts"][x]["rejected_by"]) for x in w)
    assert set(f["valid_base_held_diff_no_gated_rejection"]) == {x for x in w if not f["attempts"][x]["rejected_by"]}
    assert set(f["valid_base_held_diff_list_and_RC_accept"]) <= set(w)


def test_e1_renders_every_family_and_the_pooled_counts(synthetic_e1):
    res, _ = synthetic_e1
    md = ext.render_e1(res)
    assert md.startswith("# CMA-v2 extension E1") and res["tag"] in md
    for t in ext.TASKS:
        assert f"## {t}" in md
    assert "It does not by itself show a requirement violation." in md
    assert "## Pooled (descriptive; counts by attempt, not independent observations)" in md


# ---------------------------------------------------------------- E2


@pytest.mark.parametrize(("item", "col", "want"), [
    ({"d19": "invalid", "il": "valid", "all_cells": {}}, "D19", "R"),
    ({"d19": "valid", "il": "invalid", "all_cells": {}}, "IL", "R"),
    ({"d19": "valid", "il": "valid", "all_cells": {"IL": "R"}}, "IL", "A"),  # IL is read as a label, not a cell
    ({"d19": "ambiguous", "il": None, "all_cells": {}}, "D19", "Z"),
    ({"d19": "valid", "il": None, "all_cells": {}}, "IL", "Z"),
    ({"d19": "valid", "il": "valid", "all_cells": {"C3": "R", "B2": "A"}}, "C3", "R"),
    ({"d19": "valid", "il": "valid", "all_cells": {"C3": "R", "B2": "A"}}, "B2", "A"),
    ({"d19": "valid", "il": "valid", "all_cells": {"C3": "R"}}, "B1a", "Z"),
])
def test_e2_reads_labels_from_the_labels_and_sources_from_their_stable_cells(item, col, want):
    assert ext.rejects(item, col) == want


def test_e2_renders_each_family_and_the_pooled_counts():
    member = {"id": "mut-x", "base_held_diff": ["shared"], "rejected_by": []}
    fam = {"base_held_groups": ["shared"], "n_generic": 3, "n_changed": 1, "both_labels_accept": 1,
           "rejected_by_none": ["mut-x"], "rejected_only_by_B1a": [], "columns": ["D19", "C3"],
           "rejected": {"D19": 0, "C3": 0}, "members": [member]}
    md = ext.render_e2({"tag": ext.E2_TAG, "families": {"CS-02": fam}, "pooled": {"n_changed": 1}})
    assert md.startswith("# CMA-v2 description E2") and ext.E2_TAG in md
    assert "| D19 | 0/1 |" in md and "| mut-x | shared | none |" in md and "* n_changed: 1" in md
    assert "does not by itself show a requirement violation" in md


def test_the_published_e2_agrees_with_the_runs_records():
    """Each member's base-held differences are stable DX differences in the published records (in every graded repeat:
    the plan grades some generic mutants once, §7.5), on groups the core NOOP row holds; the counts match the lists."""
    e = json.loads((PUBLISHED / "ext-e2" / "e2.json").read_text(encoding="utf-8"))
    assert e["schema"] == ext.E2_SCHEMA and set(e["families"]) == set(ext.TASKS)
    for t, f in e["families"].items():
        rows = ext.core_row_status(PUBLISHED, t)
        assert f["base_held_groups"] == sorted(g for g, st in rows["noop"].items() if st == "same")
        assert f["n_changed"] == len(f["members"])
        dx: dict[str, dict[int, dict[str, str]]] = {}
        for k in (1, 2):
            for line in (PUBLISHED / t / f"results_r{k}.jsonl").read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                if r["short"] == "DX":
                    dx.setdefault(r["candidate_id"], {})[k] = {g: v["status"] for g, v in (r.get("dx") or {}).items()}
        for m in f["members"]:
            got = {g for g in f["base_held_groups"]
                   if ext.mp.dx_stable([dx[m["id"]][k].get(g, "Z") for k in sorted(dx[m["id"]])]) == "diff"}
            assert got == set(m["base_held_diff"]) != set(), m["id"]
        for c in f["columns"]:
            assert f["rejected"][c] == sum(c in m["rejected_by"] for m in f["members"])
        assert f["rejected_by_none"] == sorted(m["id"] for m in f["members"] if not m["rejected_by"])


# ---------------------------------------------------------------- the DX probe modules


def test_the_dx_modules_rebuild_to_the_hashes_recorded_when_they_were_generated(tmp_path):
    """The modules are not published; the committed probe rebuilds both of each task from dx/record.json, and the
    rebuilt run directory is one that ``load_preflight`` (which re-checks the compare module's hash) accepts."""
    assert ext.dx_module_problems(PUBLISHED) == []
    ext.write_dx_run(PUBLISHED, tmp_path)
    for t in ext.TASKS:
        prep = ext.mp.load_preflight(tmp_path, t)
        assert prep.usable == json.loads((PUBLISHED / t / "preflight.json").read_text(encoding="utf-8"))["dx"]["usable"]
        assert (tmp_path / t / "dx" / "record" / "tests" / ext.mp.DX_FILE).is_file()


def test_a_changed_reference_digest_changes_the_rebuilt_compare_module(tmp_path):
    """The compare module embeds the reference's recorded digests, so changing one in dx/record.json is reported."""
    import shutil

    for rel in ("prereg_lock.json", *(f"{t}/{f}" for t in ext.TASKS for f in ("preflight.json", "dx/record.json"))):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PUBLISHED / rel, tmp_path / rel)
    rec_file = tmp_path / "CS-02" / "dx" / "record.json"
    rec = json.loads(rec_file.read_text(encoding="utf-8"))
    g = rec["usable"][0]
    rec["groups"][g]["digests"][0] = "0" * len(rec["groups"][g]["digests"][0])
    rec_file.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    bad = ext.dx_module_problems(tmp_path)
    assert "CS-02: the rebuilt DX compare module differs from a recorded hash" in bad
    assert "CS-02: dx/record.json differs from the hash the lock recorded" in bad
    assert not [b for b in bad if not b.startswith("CS-02")]


# ---------------------------------------------------------------- the committed analysis


def test_the_committed_cma_v2_analysis_regenerates_from_its_records(capsys):
    """A tripwire: it fails when the harness, this script, the committed records of the run or of fresh-v1, or a task
    file the analysis reads changes; the committed analysis is then regenerated (``regenerate``)."""
    assert (PUBLISHED / "manifest.json").is_file()
    assert ext.main(["regenerate", "--check"]) == 0
    out = capsys.readouterr().out
    assert "regenerates byte for byte" in out and "every DX module rebuilds to its recorded hash" in out
