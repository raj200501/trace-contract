"""paper/make_tables.py --common-mode (``\\cmv``): the numbers and tables of Appendix J, the post hoc audit CMA-v2
(decision log D85), from its published directory results/analyses/mutation-audit-v2/.

The committed outputs regenerate byte for byte; the mode writes only its own subdirectory and ledger; every macro is in
the ledger; the tables' counts are recomputed here from the published records (the analysis, the gradings of the fresh
attempts, the description of the generic mutants); a directory whose files differ from its manifest, or whose standing is
not post hoc and exploratory, is refused before anything is written; main.tex and paper/check_numbers.py know the
namespace. The published records are read, never written: the generator's outputs point at a temporary directory.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CMA = ROOT / "results" / "analyses" / "mutation-audit-v2"
spec = importlib.util.spec_from_file_location("make_tables_common_mode", ROOT / "paper" / "make_tables.py")
mt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mt)
cspec = importlib.util.spec_from_file_location("check_numbers_cm", ROOT / "paper" / "check_numbers.py")
cn = importlib.util.module_from_spec(cspec)
cspec.loader.exec_module(cn)

FAMS = ("CS-01", "CS-02", "CS-03", "CS-04")
TABLES = ("common_mode_dx_fresh.tex", "common_mode_mutants.tex", "common_mode_phase0.tex", "common_mode_pn.tex")


def macros(path: Path) -> dict[str, str]:
    return dict(re.findall(r"^\\expandafter\\gdef\\csname cmv:([^\\]+)\\endcsname\{(.*)\}$", path.read_text(), re.MULTILINE))


def _tree(d: Path) -> dict[str, str]:
    return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*")) if p.is_file()}


def _generate(tmp: Path, d: Path = CMA) -> Path:
    paper = tmp / "paper"
    (paper / "generated").mkdir(parents=True)
    (paper / "generated" / "results_summary.tex").write_text("a pilot table that this mode must not touch\n")
    with pytest.MonkeyPatch.context() as m:
        m.setattr(mt, "GEN", paper / "generated")
        m.setattr(mt, "LEDGER", paper / "evidence_ledger.md")
        mt.main(["--common-mode", str(d)])
    return paper


def _rows(line: str) -> list[str]:
    return [c.strip() for c in line.rstrip("\\ ").split("&")]


def _table(path: Path) -> dict[str, list[str]]:
    out = {}
    for line in path.read_text().splitlines():
        line = line.removeprefix("\\midrule ")
        if line.startswith(("CS-0", "Pooled")):
            cells = _rows(line)
            out[cells[0]] = cells[1:]
    return out


@pytest.fixture(scope="module")
def cm(tmp_path_factory) -> dict:
    paper = _generate(tmp_path_factory.mktemp("cm"))
    out = paper / "generated" / mt.CM_DIR
    return {"paper": paper, "out": out, "n": macros(out / "numbers.tex"),
            "ledger": (paper / f"evidence_ledger_{mt.CM_DIR}.md").read_text(),
            "a": json.loads((CMA / "analysis" / "analysis.json").read_text()),
            "e1": json.loads((CMA / "ext-dx-fresh" / "e1.json").read_text()),
            "e2": json.loads((CMA / "ext-e2" / "e2.json").read_text())}


def test_the_committed_outputs_regenerate_byte_for_byte(cm):
    committed = ROOT / "paper" / "generated" / mt.CM_DIR
    assert _tree(cm["out"]) == _tree(committed)
    assert cm["ledger"] == (ROOT / "paper" / f"evidence_ledger_{mt.CM_DIR}.md").read_text()


def test_the_mode_writes_its_own_subdirectory_and_ledger_only(cm):
    paper = cm["paper"]
    assert sorted(p.name for p in cm["out"].iterdir()) == sorted([*TABLES, "numbers.tex"])
    assert sorted(p.name for p in (paper / "generated").iterdir()) == [mt.CM_DIR, "results_summary.tex"]
    assert (paper / "generated" / "results_summary.tex").read_text() == "a pilot table that this mode must not touch\n"
    assert sorted(p.name for p in paper.glob("*.md")) == [f"evidence_ledger_{mt.CM_DIR}.md"]
    keys = {m.group(1) for m in re.finditer(r"^- \[numbers\] \\cmv\{([^}]*)\}", cm["ledger"], re.MULTILINE)}
    assert keys == set(cm["n"])
    for p in cm["out"].iterdir():  # nothing local, no URL and no model or product name (the mode's own check, again)
        mt._check_private(p.read_text(), p.name, digit_runs=False)


def test_the_primary_table_counts_the_published_phase0(cm):
    t = _table(cm["out"] / "common_mode_phase0.tex")
    p0 = cm["a"]["phase0"]
    for fam in FAMS:
        f = p0["families"][fam]
        assert t[fam][:4] == [str(f[k]) for k in ("n_attempts", "n_valid", "LB", "LBQ")]
        assert t[fam][5:] == [str(f["distinct_signatures"]), str(f["S0a"])]
        assert set(f["by_source"]) <= {"B1a", "B2"}  # every witness is model-written, as the caption says
        assert cm["n"][f"p0.{fam.lower().replace('-', '')}.lbq"] == str(f["LBQ"])
    assert t["Pooled"][3] == cm["n"]["p0.lbq"] == str(p0["primary_pooled"]["LBQ"])
    assert cm["n"]["p0.valid"] == str(p0["primary_pooled"]["valid"])
    assert cm["n"]["plan.sha"] == hashlib.sha256((CMA / "plan_frozen.md").read_bytes()).hexdigest()[:12]


def test_the_fresh_attempt_table_counts_the_gradings(cm):
    """Recomputed from dx_fresh.jsonl and the run's core rows: a group is base-held when the unchanged base is the same
    as the reference in both repeats; an attempt differs stably when both repeats say so."""
    rows = [json.loads(x) for x in (CMA / "ext-dx-fresh" / "dx_fresh.jsonl").read_text().splitlines() if x.strip()]
    assert cm["n"]["dx.gradings"] == str(len(rows)) and cm["n"]["dx.graded"] == str(len({r["candidate_id"] for r in rows}))
    assert Counter(r["repeat"] for r in rows) == {1: len(rows) // 2, 2: len(rows) // 2}
    t = _table(cm["out"] / "common_mode_dx_fresh.tex")
    for fam in FAMS:
        f = cm["e1"]["families"][fam]
        noop = {}
        for k in (1, 2):
            for line in (CMA / fam / f"results_r{k}.jsonl").read_text().splitlines():
                r = json.loads(line)
                if r.get("stage") == "core" and r["short"] == "DX" and r["family"] == "noop":
                    noop[k] = {g: v["status"] for g, v in r["dx"].items()}
        base_held = sorted(g for g in noop[1] if noop[1][g] == noop[2][g] == "same")
        assert sorted(f["base_held_groups"]) == base_held
        status: dict[str, dict[int, dict[str, str]]] = {}
        for r in rows:
            if r["task_id"] == fam:
                status.setdefault(r["candidate_id"], {})[r["repeat"]] = {g: v["status"] for g, v in r["dx"].items()}
        valid = [x for x, a in f["attempts"].items() if a["d19"] == "valid"]
        w = sorted(x for x in valid if any(status[x][1][g] == status[x][2][g] == "diff" for g in base_held))
        assert sorted(f["valid_base_held_diff"]) == w
        assert t[fam][0] == f"{len(base_held)}/{len(f['usable_groups'])}" and t[fam][1:3] == [str(len(valid)), str(len(w))]
    assert cm["n"]["dx.cs02.w"] == cm["n"]["dx.cs02.b1a"] == cm["n"]["p0.cs02.lbq"]


def test_the_mutant_table_counts_the_published_description(cm):
    t = _table(cm["out"] / "common_mode_mutants.tex")
    for fam in FAMS:
        f = cm["e2"]["families"][fam]
        both = [m for m in f["members"] if m["verdicts"]["D19"] == "A" and m["verdicts"]["IL"] == "A"]
        lst = {"C1", "C2", "C3", "C4"} & set(f["columns"])
        want = [f["n_generic"], f["n_changed"], len(both), sum(bool(set(m["rejected_by"]) & lst) for m in both),
                sum("B2" in m["rejected_by"] for m in both), sum("B1a" in m["rejected_by"] for m in both),
                sum(not m["rejected_by"] for m in both)]
        assert t[fam] == [str(x) for x in want], fam
        for s in lst:  # what each list verifier rejects among them, which the appendix cites for CS-03
            assert cm["n"][f"gm.{fam.lower().replace('-', '')}.both.{s.lower()}"] == str(
                sum(m["verdicts"][s] == "R" for m in both)), (fam, s)
    assert cm["n"]["gm.n-changed"] == str(cm["e2"]["pooled"]["n_changed"])


def _copy(tmp: Path) -> Path:
    d = tmp / "mutation-audit-v2"
    shutil.copytree(CMA, d, ignore=shutil.ignore_patterns("CS-0*"))
    for fam in FAMS:  # the results are read too, and copied without the rest of each family's records
        (d / fam).mkdir()
        for k in (1, 2):
            shutil.copy2(CMA / fam / f"results_r{k}.jsonl", d / fam / f"results_r{k}.jsonl")
    return d


def test_a_record_that_differs_from_the_manifest_is_refused_and_nothing_is_written(tmp_path):
    d = _copy(tmp_path / "in")
    e2 = d / "ext-e2" / "e2.json"
    e2.write_text(e2.read_text().replace('"both_labels_accept": 8', '"both_labels_accept": 0', 1))
    with pytest.raises(ValueError, match="sha256 differs"):
        _generate(tmp_path / "out", d)
    assert not (tmp_path / "out" / "paper" / "generated" / mt.CM_DIR).exists()
    assert not list((tmp_path / "out" / "paper").glob("evidence_ledger_*.md"))


def test_a_grading_that_differs_from_the_manifest_is_refused_and_nothing_is_written(tmp_path):
    d = _copy(tmp_path / "in")
    r = d / "CS-01" / "results_r1.jsonl"
    before = r.read_text()
    r.write_text(before.replace('"outcome": "pass"', '"outcome": "task_failure"', 1))
    assert r.read_text() != before
    with pytest.raises(ValueError, match="results_r1.jsonl: its sha256 differs"):
        _generate(tmp_path / "out", d)
    assert not (tmp_path / "out" / "paper" / "generated" / mt.CM_DIR).exists()
    assert not list((tmp_path / "out" / "paper").glob("evidence_ledger_*.md"))


def test_a_directory_not_marked_post_hoc_is_refused(tmp_path):
    d = _copy(tmp_path / "in")
    m = json.loads((d / "manifest.json").read_text())
    m["standing"] = "pre-specified"
    (d / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ValueError, match="post hoc"):
        _generate(tmp_path / "out", d)
    assert not (tmp_path / "out" / "paper" / "generated" / mt.CM_DIR).exists()


def test_the_mode_is_offered_and_a_directory_without_its_records_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mt, "GEN", tmp_path / "generated")
    monkeypatch.setattr(mt, "LEDGER", tmp_path / "evidence_ledger.md")
    with pytest.raises(SystemExit) as e:
        mt.main(["--help"])
    assert e.value.code == 0
    assert "--common-mode DIR" in " ".join(capsys.readouterr().out.split())
    (tmp_path / "empty").mkdir()
    with pytest.raises(SystemExit) as e:
        mt.main(["--common-mode", str(tmp_path / "empty")])
    assert e.value.code == 2
    assert "analysis/analysis.json" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["empty"]


def test_main_tex_and_the_number_checker_know_the_namespace():
    main = (ROOT / "paper" / "main.tex").read_text()
    assert ("\\newcommand{\\cmv}[1]{\\ifcsname cmv:#1\\endcsname\\csname cmv:#1\\endcsname\\else"
            "\\unfilled{missing number #1}\\fi}") in main
    assert "\\IfFileExists{generated/common_mode/numbers.tex}{\\input{generated/common_mode/numbers.tex}}{}" in main
    assert main.index("\\input{sections/app_provenance}") < main.index("\\input{sections/app_common_mode}")
    assert cn.NAMESPACES["cmv"] == mt.CM_DIR
    lookup = (ROOT / "paper" / "generated" / mt.CM_DIR / "numbers.tex").read_text().splitlines()[2]
    assert lookup.removeprefix("% ") in main
    used = set(re.findall(r"\\cmv\{([^{}]*)\}", "".join(p.read_text(encoding="utf-8") for p in cn.manuscript_files())))
    assert used and used <= set(cn.load_numbers()["cmv"])
