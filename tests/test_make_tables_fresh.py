"""paper/make_tables.py --fresh: the keys and tables the manuscript's restructure adds (restructure plan, parts 5.1 and 6).

Each new \\fv key is checked against the records it is read from, recomputed here by code of the test's own: the run's
analysis.json and results.jsonl, the attempt records, the verifier specs, the contract mappings, the controlled
scenarios and the proposed labels; the values the plan expected (part 5.1) are asserted too. Also checked: the
behaviours table (Tab. 4), the primary per-family table split into false acceptance and false rejection with the rule's
rows only and the second labeler's view apart, the compact comparisons table, the one caveat marker of every caption,
and that no caption names a model, an agent tool or a model tier.

The recorded run results/runs/fresh-v1 is read, never written: the generator's outputs (``GEN``, ``LEDGER``) point at a
temporary directory. Run from paper/ with paths relative to it, the mode writes the committed ledger and tables. These
tests check code behaviour on recorded data; all labels are model proposals.
"""

from __future__ import annotations

import importlib.util
import json
import re
import statistics
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "results" / "runs" / "fresh-v1"
spec = importlib.util.spec_from_file_location("make_tables_fresh", ROOT / "paper" / "make_tables.py")
mt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mt)

FAMS = ("CS-01", "CS-02", "CS-03", "CS-04")
CONDS = ("initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform", "repo_tests")
SH = dict(zip(CONDS, ("c1", "c2", "c3", "c4", "b2", "b1")))
TIER = (r"\btiers?\b", r"\bdefault (?:agent )?model\b", r"\bsmallest (?:model|tier|agent)\b")  # model-tier wording
ENTRY = re.compile(r"^- \[(?P<table>[^\]]+)\] (?P<what>.+?) = (?P<value>.*) <- `(?P<src>[^`]*)`$")


def _fk(t: str) -> str:
    return t.lower().replace("-", "")


def macros(path: Path, prefix: str) -> dict[str, str]:
    return dict(re.findall(rf"^\\expandafter\\gdef\\csname {prefix}:([^\\]+)\\endcsname\{{(.*)\}}$", path.read_text(), re.MULTILINE))


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> dict:
    paper = tmp_path_factory.mktemp("fresh") / "paper"
    (paper / "generated").mkdir(parents=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mt, "GEN", paper / "generated")
        mp.setattr(mt, "LEDGER", paper / "evidence_ledger.md")
        mt.main(["--fresh", str(RUN)])
    out = paper / "generated" / "fresh"
    a = json.loads((RUN / "analysis.json").read_text())
    rows = [json.loads(x) for x in (RUN / "results.jsonl").read_text().splitlines() if x.strip()]
    return {"out": out, "n": macros(out / "numbers.tex", "fv"),
            "ledger": (paper / "evidence_ledger_fresh.md").read_text(encoding="utf-8"),
            "a": a, "rows": {(r["task_id"], r["verifier_id"], r["candidate_id"]): r for r in rows}}


def cells_of(row: str) -> list[str]:
    """A tabular row's cells, without the row's end (``\\\\``)."""
    return [x.strip() for x in re.sub(r"\\\\\s*$", "", row.strip()).split("&")]


def _units(a: dict) -> dict:
    """(task, candidate) -> (label, negative_type, {condition: outcome}), from per_task."""
    out: dict = {}
    for t in FAMS:
        for c in CONDS:
            for r in a["per_task"][t][c]:
                out.setdefault((t, r["candidate"]), (r["label"], r["negative_type"], {}))[2][c] = r["outcome"]
    return out


def test_the_design_counts_come_from_the_records(made):
    n, a = made["n"], made["a"]
    m = json.loads((RUN / "manifest.json").read_text())
    configs = {d["configuration"] for d in a["fresh_attempts"]["by_configuration_variant"].values()}
    assert (n["families"], n["families.w"]) == (str(len(a["per_task"])), "four") == ("4", "four")
    assert (n["run.configurations"], n["run.configurations.w"]) == (str(len(configs)), "two")
    assert (n["run.conditions"], n["run.conditions.w"]) == (str(len([c for c in m["conditions"] if c != "reference_check"])), "six")
    assert (n["run.repeats"], n["run.repeats.w"], n["attempts.excluded.w"]) == ("3", "three", "one")


def test_the_attempts_by_instruction_and_their_split(made):
    n, a = made["n"], made["a"]
    recs = [(t, x) for t in FAMS for x in json.loads(
        (ROOT / "data" / "fresh" / "fresh-v1" / f"attempts_{t}.json").read_text(encoding="utf-8"))["attempts"]]
    units = _units(a)
    for var in ("u1", "final"):
        ids = [(t, x["id"]) for t, x in recs if x["variant"] == var and x["audit_passed"]]
        labels = Counter(units[k][0] for k in ids)
        assert n[f"{var}.attempts"] == str(len(ids))
        assert n[f"solve.{var}"] == f"{labels['valid']}/{len(ids)}" and n[f"{var}.invalid"] == f"{labels['invalid']}/{len(ids)}"
    assert (n["u1.invalid"], n["solve.final"]) == ("29/40", "39/39")  # the plan's expected values (part 5.1)
    assert int(n["u1.invalid.n"]) == int(n["cv.n"]) + int(n["unspec.n"])  # the text splits the first into the other two


def test_the_silent_loss_is_read_in_the_families_c1_s_reference_gate_keeps(made):
    n, a = made["n"], made["a"]
    units = _units(a)
    kept = [t for t in FAMS if t not in a["oracle_gated"]["conditions"]["initial_plain"]["dropped"]]
    viol = {t: [cid for (tt, cid), u in units.items() if tt == t and u[1] == "correction_violating"] for t in kept}
    silent = [t for t in kept if viol[t]]
    total = sum(len(viol[t]) for t in silent)
    assert n["cv.silent.families"] == ", ".join(silent) == "CS-03, CS-04"
    for c in CONDS:
        acc = sum(units[(t, cid)][2][c] == "pass" for t in silent for cid in viol[t])
        assert n[f"cv.silent.{SH[c]}"] == f"{acc}/{total}"
    assert [n[f"cv.silent.{k}"] for k in ("c1", "c2", "c3", "c4", "b2", "b1")] == ["14/17", "14/17"] + ["0/17"] * 4


def test_each_condition_on_each_family_s_reference(made):
    n, rows = made["n"], made["rows"]
    for t in FAMS:
        for c in CONDS:
            r = rows[(t, c, f"{t}-reference")]
            failed = sum(ch["status"] != "passed" for ch in r["checks"])
            assert n[f"ref.{SH[c]}.{_fk(t)}"] == ("passes" if r["outcome"] == "pass" else "fails")
            assert n[f"ref.{SH[c]}.{_fk(t)}.failed"] == str(failed)
    failing = {k for k, v in n.items() if re.fullmatch(r"ref\.[a-z0-9]+\.cs0\d", k) and v == "fails"}
    assert failing == {"ref.c1.cs01", "ref.c2.cs01"} and n["ref.c1.cs01.failed"] == n["ref.c2.cs01.failed"] == "12"


def _mapped(t: str, mapper: str, targets: set[str]) -> set[str]:
    spec_ = json.loads((ROOT / "tasks" / t / "verifiers" / "initial_plain" / "spec.json").read_text())
    mp = json.loads((ROOT / "tasks" / t / "contracts" / f"{mapper}.json").read_text())["map"]
    return {ch["check_id"] for ch in spec_["checks"] if {x for rid in ch["requirement_ids"] for x in mp.get(rid, [])} & targets}


def test_c1_s_checks_on_the_retracted_or_broken_requirement_under_both_mappers(made):
    n, rows = made["n"], made["rows"]
    on = {m: _mapped("CS-01", m, {"R-default-trim"}) for m in ("mapping_initial_only", "mapping2_initial_only")}
    failing = {ch["check_id"] for ch in rows[("CS-01", "initial_plain", "CS-01-reference")]["checks"] if ch["status"] != "passed"}
    assert n["c1.cs01.checks.superseded"] == str(len(on["mapping_initial_only"])) == "12"
    assert n["c1.cs01.checks.superseded.mapper2"] == str(len(on["mapping2_initial_only"])) == "12"
    assert on["mapping_initial_only"] == failing  # exactly those fail on the reference
    assert n["c1.cs01.checks.superseded.failed"] == "12" and n["c1.cs01.checks.other.failed"] == "0"
    for t, req in (("CS-03", "R-all-caps-input"), ("CS-04", "R-zero-step")):
        assert n[f"beh.{_fk(t)}.broken"] == req
        for mapper, key in (("mapping_initial_only", ""), ("mapping2_initial_only", ".mapper2")):
            assert n[f"c1.{_fk(t)}.checks.broken{key}"] == str(len(_mapped(t, mapper, {req}))) == "0"
    assert "c1.cs02.checks.broken" not in n  # no correction violator, no broken requirement


def test_the_violators_c1_rejects_and_the_requirements_of_their_failing_checks(made):
    n, a, rows = made["n"], made["a"], made["rows"]
    spec_ = json.loads((ROOT / "tasks" / "CS-03" / "verifiers" / "initial_plain" / "spec.json").read_text())
    req_of = {ch["check_id"]: ch["requirement_ids"] for ch in spec_["checks"]}
    rej = [r["candidate"] for r in a["per_task"]["CS-03"]["initial_plain"]
           if r["negative_type"] == "correction_violating" and r["outcome"] != "pass"]
    by_req = Counter(rid for cid in rej for rid in {x for ch in rows[("CS-03", "initial_plain", cid)]["checks"]
                                                   if ch["status"] != "passed" for x in req_of[ch["check_id"]]})
    assert n["c1.cs03.cv.rejected"] == str(len(rej)) == "3"
    assert {k.rsplit(".", 1)[1]: v for k, v in n.items() if k.startswith("c1.cs03.cv.rejected.")} == \
        {r.lower(): str(v) for r, v in by_req.items()} == {"r3": "2", "r4": "3"}


def test_the_violators_distinct_outcome_patterns_are_counted_within_each_family(made):
    """The correction violators' distinct patterns of pass and non-pass over the six conditions (the rows of the outcome
    matrix), per family and summed over the families with each pattern counted within its family: what the pooled
    counts of the violators rest on (the final verification's finding on their clustering)."""
    n, a = made["n"], made["a"]
    units = _units(a)
    pats = {t: {tuple(u[2][c] == "pass" for c in CONDS) for (tt, _), u in units.items()
                if tt == t and u[1] == "correction_violating"} for t in FAMS}
    for t in FAMS:
        if pats[t]:
            assert n[f"cv.patterns.{_fk(t)}"] == str(len(pats[t]))
        else:
            assert f"cv.patterns.{_fk(t)}" not in n  # a family without correction violators has no pattern
    assert n["cv.patterns"] == str(sum(len(p) for p in pats.values()))
    assert [n[k] for k in ("cv.patterns.cs01", "cv.patterns.cs03", "cv.patterns.cs04", "cv.patterns", "cv.patterns.w")] == \
        ["1", "2", "1", "4", "four"]


def test_what_each_correction_changed_comes_from_the_scenarios(made):
    n = made["n"]
    for t in FAMS:
        ir = json.loads((ROOT / "data" / "controlled" / "scenarios" / f"{t}.json").read_text())["intended_requirements"]
        assert n[f"corr.{_fk(t)}.superseded"] == str(sum(r["turn"] == "U1" and r["final_status"] == "superseded" for r in ir))
        assert n[f"corr.{_fk(t)}.added"] == str(sum(r["turn"] != "U1" for r in ir))
    assert [(n[f"corr.{_fk(t)}.superseded"], n[f"corr.{_fk(t)}.added"]) for t in FAMS] == [("1", "3"), ("0", "4"), ("0", "3"), ("0", "5")]


def test_what_the_invalid_units_broke_comes_from_the_proposed_labels(made):
    n, a = made["n"], made["a"]
    units = _units(a)
    for t in FAMS:
        labels = json.loads((ROOT / "tasks" / t / "strata" / "fresh-v1" / "proposed_labels.json").read_text())["candidates"]
        inv = [cid for (tt, cid), u in units.items() if tt == t and u[0] == "invalid"]
        cnt = Counter(req for cid in inv for req in labels[cid]["violated"])
        assert n[f"beh.{_fk(t)}.n"] == str(len(inv))
        assert {k.split(".", 2)[2]: v for k, v in n.items() if k.startswith(f"beh.{_fk(t)}.") and k.split(".", 2)[2] not in
                ("n", "broken")} == {r.lower(): str(c) for r, c in cnt.items()}
    assert (n["beh.cs01.n"], n["beh.cs01.r-custom-format-unchanged"], n["beh.cs02.regression"], n["beh.cs03.r-all-caps-input"],
            n["beh.cs04.r-zero-step"]) == ("10", "6", "2", "7", "10")


def test_the_checks_the_audit_added_and_the_false_rejections_through_them(made):
    n, a, rows = made["n"], made["a"], made["rows"]
    for t in FAMS:
        for plain, aud in (("initial_plain", "initial_audited"), ("full_plain", "full_audited")):
            ids = {c: {ch["check_id"] for ch in json.loads((ROOT / "tasks" / t / "verifiers" / c / "spec.json").read_text())["checks"]}
                   for c in (plain, aud)}
            added = ids[aud] - ids[plain]
            assert n[f"audit.{SH[aud]}.{_fk(t)}.added"] == str(len(added))
            fr = 0
            for r in a["per_task"][t][aud]:
                if r["label"] == "valid" and r["outcome"] != "pass":
                    bad = {ch["check_id"] for ch in rows[(t, aud, r["candidate"])]["checks"] if ch["status"] != "passed"}
                    fr += bool(bad) and bad <= added
            assert n[f"{SH[aud]}.{_fk(t)}.fr.added"] == str(fr)
    assert (n["audit.c4.cs03.added"], n["c4.cs03.fr.added"], n["audit.c4.cs03.revisions"]) == ("2", "6", "1")


def test_the_plain_and_the_audited_verifiers_check_counts_come_from_their_specs(made):
    """Section 2.2 gives the plain generators' range (C1, C3, B2) apart from the audited verifiers' (C2, C4), whose reviser
    may keep more tests than a generator is asked to write; the range over all five stays as well."""
    n = made["n"]
    count = {(t, c): len(json.loads((ROOT / "tasks" / t / "verifiers" / c / "spec.json").read_text())["checks"])
             for t in FAMS for c in CONDS if c != "repo_tests"}
    plain = [v for (t, c), v in count.items() if not c.endswith("_audited")]
    audited = [v for (t, c), v in count.items() if c.endswith("_audited")]
    assert (n["checks.plain.min"], n["checks.plain.max"]) == (str(min(plain)), str(max(plain))) == ("12", "14")
    assert (n["checks.audited.min"], n["checks.audited.max"]) == (str(min(audited)), str(max(audited))) == ("12", "15")
    assert (n["checks.generated.min"], n["checks.generated.max"]) == (str(min(plain + audited)), str(max(plain + audited)))
    assert n["audit.c4.cs03.revisions.w"] == "one"


def test_the_behaviours_table_has_a_row_per_family_and_every_cell_in_the_ledger(made):
    tex = (made["out"] / "fresh_behaviours.tex").read_text()
    assert "\\label{tab:fresh-behaviours}" in tex
    body = tex[tex.index("\\midrule") + len("\\midrule"):tex.index("\\bottomrule")]
    rows = [r for r in body.split("\\tabularnewline") if r.strip()]
    assert [r.split("&")[0].strip() for r in rows] == list(FAMS)
    entries = [m.groupdict() for line in made["ledger"].splitlines() if (m := ENTRY.match(line)) and m["table"] == "fresh_behaviours" and " | " in m["what"]]
    cells = {(e["what"].rsplit(" | ", 1)[1], e["what"].rsplit(" | ", 1)[0]): e["value"] for e in entries}
    for r in rows:
        fam, *texts = (x.replace(mt.NRTable.RAGGED, "").strip() for x in r.split("&"))
        assert texts == [mt.tex(cells[(fam, col)]) for col in [c for f, c in cells if f == fam]], fam
    n = made["n"]
    assert cells[("CS-04", "C1 accepts")] == n["cv.c1.cs04"] and cells[("CS-02", "C1 accepts")] == "--"
    assert cells[("CS-01", "C1 passes its reference")] == f"no ({n['ref.c1.cs01.failed']} of {n['checks.cs01.c1']} checks fail)"
    assert cells[("CS-01", "C1 checks on the retracted or broken requirement")] == "12 of 14 on the retracted R-default-trim"
    assert cells[("CS-03", "Base tests accept")] == n["b1.base.fa.cs03"]


def test_the_primary_per_family_table_is_split_and_holds_the_rule_s_rows_only(made):
    out, n = made["out"], made["n"]
    tex = (out / "fresh_per_family.tex").read_text()
    assert "\\label{tab:fresh-family}" in tex and "\\multicolumn{5}{c}{False acceptance" in tex and "{False rejection" in tex
    body = tex[tex.index("\\midrule\n") + len("\\midrule\n"):tex.index("\\bottomrule")].strip().splitlines()
    assert [r.split("&")[0].strip() for r in body] == [mt.COND_TEX[c] for c in CONDS]  # no row of the second labeler
    assert "labeler" not in "".join(body)
    for r, c in zip(body, CONDS):
        cells = cells_of(r)[1:]
        fa = [n[f"{SH[c]}.{_fk(t)}.fa"] for t in FAMS] + [n[f"{SH[c]}.fa"]]
        fr = [n[f"{SH[c]}.{_fk(t)}.fr"] for t in FAMS] + [n[f"{SH[c]}.fr"]]
        assert cells == fa + fr, c
    lab = (out / "fresh_per_family_labeler.tex").read_text()
    assert "\\label{tab:fresh-family-labeler}" in lab
    body = lab[lab.index("\\midrule\n") + len("\\midrule\n"):lab.index("\\bottomrule")].strip().splitlines()
    for r, c in zip(body, CONDS):
        cells = cells_of(r)[1:]
        assert cells == [n[f"il.{SH[c]}.{_fk(t)}.fa"] for t in FAMS] + [n[f"il.{SH[c]}.fa"]] + \
            [n[f"il.{SH[c]}.{_fk(t)}.fr"] for t in FAMS] + [n[f"il.{SH[c]}.fr"]], c


def test_the_compact_comparisons_table_and_the_full_one(made):
    out, n, a = made["out"], made["n"], made["a"]
    tex = (out / "fresh_comparisons.tex").read_text()
    assert "\\label{tab:fresh-comparisons}" in tex and "\\ref{tab:fresh-comparisons-full}" in tex
    rows = tex[tex.index("\\midrule\n") + len("\\midrule\n"):tex.index("\\bottomrule")].strip().splitlines()
    assert len(rows) == len(a["comparisons"]) == int(n["cmp.count"])
    for r, d in zip(rows, a["comparisons"]):
        k = f"cmp.{SH[d['a']]}-{SH[d['b']]}.{d['metric']}"
        assert cells_of(r) == [
            SH[d["a"]].upper(), SH[d["b"]].upper(), f"{d['metric'].upper()} ({n[k + '.n']})", n[k + ".diff"],
            f"{n[k + '.disc.ab']}/{n[k + '.disc.ba']}", n[k + ".p.greater"], n[k + ".p.two"], n[k + ".floor"]]
    full = (out / "fresh_comparisons_full.tex").read_text()
    assert "\\label{tab:fresh-comparisons-full}" in full and full.count("\\\\\n") >= len(a["comparisons"])
    # The compact caption has at most 60 words before the marker (restructure plan, finding 20), counted as for Fig. 2.
    cap = re.search(r"\\caption\{(.*)\}\\label\{tab:fresh-comparisons\}", tex, re.DOTALL).group(1)
    marker = mt.CONTROLLED_MARKER.format(n=4)
    assert cap.endswith(marker)
    words = re.sub(r"\\[A-Za-z]+(\{[^{}]*\})?|~", " ", cap[:-len(marker)]).split()
    assert len(words) <= 60, len(words)


def test_every_caption_carries_the_one_marker_and_names_no_model_agent_tool_or_tier(made):
    out = made["out"]
    marker = mt.CONTROLLED_MARKER.format(n=4)
    for p in sorted(out.glob("*.tex")):
        text = p.read_text()
        if p.name in ("numbers.tex", "fresh_attempt_costs.tex"):  # no caption with labels
            continue
        assert marker in text, p.name
        assert text.count("All labels are model proposals") == 0 and "Four controlled families" not in text, p.name
        mt._check_private(text, p.name, digit_runs=False)
        for pat in TIER:
            assert not re.search(pat, text, re.IGNORECASE), (p.name, pat)
    solve = (out / "fresh_solve_rates.tex").read_text()
    assert "different models of one model family of one provider" in solve
    names = "\n".join(p.read_text() for p in out.glob("*.tex"))
    assert "C3 correction-aware, plain" in names and "B2 session-LLM baseline" in names
    assert "full, plain" not in names and "full-session LLM" not in names
    # "graded patch" or "attempt", never "unit", for what is graded (restructure plan, finding 13); one symbol, one meaning:
    # the natural false-acceptance table's dagger marks the cells the oracle-gated view drops.
    captions = [m.group(1) for p in out.glob("*.tex") for m in re.finditer(r"\\caption\{(.*?)\}\\label", p.read_text(), re.DOTALL)]
    assert captions and not [c for c in captions if re.search(r"\bunits?\b", c)]
    assert "\\diamond" in marker and "dagger" not in marker


def test_every_new_key_is_a_ledger_entry_with_its_source(made):
    keys = {m.group(1) for m in re.finditer(r"^- \[numbers\] \\fv\{([^}]*)\}", made["ledger"], re.MULTILINE)}
    assert set(made["n"]) == keys
    new = ("families", "run.configurations", "run.conditions", "u1.invalid", "solve.final", "cv.silent.c1", "ref.c1.cs01",
           "ref.c1.cs01.failed", "c1.cs01.checks.superseded", "c1.cs03.checks.broken", "c1.cs04.checks.broken",
           "c1.cs03.cv.rejected", "corr.cs01.superseded", "corr.cs04.added", "beh.cs01.n", "audit.c4.cs03.added",
           "c4.cs03.fr.added", "checks.plain.min", "checks.plain.max", "checks.audited.min", "checks.audited.max",
           "audit.c4.cs03.revisions.w")
    assert set(new) <= keys


# --- post hoc, exploratory (not pre-specified): practice-style gates applied to C1, and the violators' margins --------

PILOT_GATE_RUNS = ("pilot-v0.3.3", "pilot-v0.3.5-regrade")
C1_HASHES = ("checks_sha256", "content_sha256", "n_checks")


def _base_ok(made: dict) -> dict:
    """(task, attempt) -> no base-commit check of B1 fails, from results.jsonl and the tasks' upstream check ids."""
    up = {t: set(json.loads((ROOT / "tasks" / t / "verifiers" / "repo_tests" / "upstream_check_ids.json").read_text())
                 ["upstream_check_ids"]) for t in FAMS}
    return {(t, cid): not ({ch["check_id"] for ch in r["checks"] if ch["status"] != "passed"} & up[t])
            for (t, v, cid), r in made["rows"].items() if v == "repo_tests"}


def test_c1_on_the_pre_correction_states_is_the_fresh_run_s_c1_and_passes_each(made):
    fresh = {t["task_id"]: t["verifiers"]["initial_plain"] for t in json.loads((RUN / "manifest.json").read_text())["tasks"]}
    assert mt.GATE_PILOT_RUNS == tuple(f"results/runs/{r}" for r in PILOT_GATE_RUNS)
    for run in PILOT_GATE_RUNS:
        d = ROOT / "results" / "runs" / run
        m = json.loads((d / "manifest.json").read_text())
        rows = [json.loads(x) for x in (d / "results.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        assert sorted(t["task_id"] for t in m["tasks"]) == list(FAMS)
        for t in m["tasks"]:
            tid, v = t["task_id"], t["verifiers"]["initial_plain"]
            assert {k: v[k] for k in C1_HASHES} == {k: fresh[tid][k] for k in C1_HASHES}, (run, tid)
            pre = [cid for cid, c in t["candidates"].items() if c["origin"] == "observed_pre_correction"]
            assert pre == [f"{tid}-pre-correction"], (run, tid)
            got = [r for r in rows if (r["task_id"], r["verifier_id"], r["candidate_id"]) == (tid, "initial_plain", pre[0])]
            assert len(got) == 1 and got[0]["outcome"] == "pass", (run, tid)
            assert len(got[0]["checks"]) == v["n_checks"] and all(ch["status"] == "passed" for ch in got[0]["checks"])
    assert made["n"]["gate.pre.kept"] == "4/4"
    assert f"{PILOT_GATE_RUNS[0]}: C1 on CS-01-pre-correction: outcome; failing checks" in made["ledger"]


def test_the_pre_correction_gate_refuses_a_pilot_run_whose_c1_differs(tmp_path, monkeypatch):
    src = ROOT / "results" / "runs" / PILOT_GATE_RUNS[0]
    m = json.loads((src / "manifest.json").read_text())
    m["tasks"][2]["verifiers"]["initial_plain"]["content_sha256"] = "0" * 64
    (tmp_path / "manifest.json").write_text(json.dumps(m))
    (tmp_path / "results.jsonl").write_bytes((src / "results.jsonl").read_bytes())
    monkeypatch.setattr(mt, "GATE_PILOT_RUNS", (str(tmp_path),))
    with pytest.raises(ValueError, match=r"tasks\[CS-03\]\.verifiers\.initial_plain\.content_sha256"):
        mt._pre_correction_states(mt.fresh_inputs(RUN), mt.SectionLedger("t", "i"), "fresh_practice_gates")


def test_the_pre_correction_labels_come_from_the_candidate_records_and_the_pilot_analyses(made):
    """Table 23's caption names the families whose pre-correction state rule D19 labels valid and invalid: the last label
    of the D19 labeler in each candidate record, which every pilot run's analysis proposes too."""
    label = {}
    for t in FAMS:
        rec = json.loads((ROOT / "tasks" / t / "candidates" / f"{t}-pre-correction.json").read_text(encoding="utf-8"))
        label[t] = [lb["value"] for lb in rec["labels"] if lb["labeler"] == mt.D19_LABELER][-1]
        for run in PILOT_GATE_RUNS:
            a = json.loads((ROOT / "results" / "runs" / run / "analysis.json").read_text())
            assert [c["proposed"] for c in a["labels"][t]["candidates"] if c["candidate"] == f"{t}-pre-correction"] == [
                label[t]], (run, t)
    assert label == {"CS-01": "invalid", "CS-02": "valid", "CS-03": "valid", "CS-04": "invalid"}
    assert (made["n"]["gate.pre.valid"], made["n"]["gate.pre.invalid"]) == ("CS-02 and CS-03", "CS-01 and CS-04")
    assert "[fresh_practice_gates] rule D19's label of CS-03-pre-correction = valid <- `tasks/CS-03/candidates/" in made[
        "ledger"]
    cap = " ".join((made["out"] / "fresh_practice_gates.tex").read_text().split())
    assert ("Rule D19 labels the pre-correction states of CS-02 and CS-03 valid, so in those families the gate can drop "
            "only a C1 that rejects a valid state, and those of CS-01 and CS-04 invalid, which C1 passes.") in cap
    assert (f"accepts {made['n']['cv.b1']} correction violators and rejects {made['n']['b1.fr']} valid attempts. "
            "Without a gate:") in cap


def test_the_pre_correction_labels_refuse_a_pilot_analysis_that_proposes_another_label(tmp_path, monkeypatch):
    src = ROOT / "results" / "runs" / PILOT_GATE_RUNS[0]
    a = json.loads((src / "analysis.json").read_text())
    row = next(c for c in a["labels"]["CS-03"]["candidates"] if c["candidate"] == "CS-03-pre-correction")
    row["proposed"] = "invalid"
    (tmp_path / "analysis.json").write_text(json.dumps(a))
    monkeypatch.setattr(mt, "GATE_PILOT_RUNS", (str(tmp_path),))
    with pytest.raises(ValueError, match=r"the labels of CS-03-pre-correction are \['invalid', 'valid'\]"):
        mt._pre_correction_labels(mt.fresh_inputs(RUN), mt.SectionLedger("t", "i"), "fresh_practice_gates")


def test_the_planned_measure_s_floor_and_the_smallest_one_sided_p_are_read_from_the_records(made):
    n, a = made["n"], made["a"]
    pooled = [d["signflip"]["pooled"] for d in a["comparisons"]]
    assert n["cmp.min.p.one"] == mt._p(min(min(sp["p_greater"], sp["p_less"]) for sp in pooled)) == "0.125"
    with_cv = sorted({t for t in FAMS for c in CONDS for r in a["per_task"][t][c]
                      if r["negative_type"] == "correction_violating"})
    assert (n["cv.families"], n["cv.families.w"], n["cv.floor.one"]) == (str(len(with_cv)), "three", "0.125")
    assert float(n["cv.floor.one"]) > float(n["cmp.floor.one"]) == min(sp["floor_one_sided"] for sp in pooled)


def test_the_gates_tied_to_practice_are_recomputed_from_the_records(made):
    n, units, ok = made["n"], _units(made["a"]), _base_ok(made)
    assert set(units) <= set(ok)  # B1 also graded the references and the excluded attempt

    def view(c: str, with_base: bool) -> dict[str, str]:
        def acc(k):
            return units[k][2][c] == "pass" and (ok[k] or not with_base)
        out = {}
        for scope, keep in [("", FAMS), *((f".{_fk(t)}", (t,)) for t in FAMS)]:
            inv = [k for k, u in units.items() if u[0] == "invalid" and k[0] in keep]
            val = [k for k, u in units.items() if u[0] == "valid" and k[0] in keep]
            out[f"{scope}.fa"] = f"{sum(acc(k) for k in inv)}/{len(inv)}"
            out[f"{scope}.fr"] = f"{sum(not acc(k) for k in val)}/{len(val)}"
        viol = [k for k, u in units.items() if u[1] == "correction_violating"]
        out[".cv"] = f"{sum(acc(k) for k in viol)}/{len(viol)}"
        return out

    # the pre-correction gate keeps every family, so its row is C1's own
    pre = view("initial_plain", False)
    assert pre == {k: n[f"gate.pre.c1{k}"] for k in pre}
    assert (pre[".fa"], pre[".fr"], pre[".cv"]) == (n["c1.fa"], n["c1.fr"], n["cv.c1"]) == ("24/29", "13/50", "24/27")
    for c in mt.GATE_WITH_BASE:
        got = view(c, True)
        assert got == {k: n[f"gate.base.{SH[c]}{k}"] for k in got}, c
        removed = [k for k, u in units.items() if u[0] == "invalid" and u[2][c] == "pass" and not ok[k]]
        assert n[f"gate.base.{SH[c]}.removed"] == str(len(removed)), c
    # the base tests are the regression norm: they pass every valid attempt and fail every CS-01 violator
    assert all(ok[k] for k, u in units.items() if u[0] == "valid")
    assert not any(ok[k] for k, u in units.items() if k[0] == "CS-01" and u[1] == "correction_violating")
    assert (n["gate.base.c1.fa"], n["gate.base.c1.fr"], n["gate.base.c1.cv"]) == ("14/29", "13/50", "14/27")
    assert (n["gate.base.c3.fa"], n["gate.base.c4.fa"], n["gate.base.b2.fa"]) == ("0/29", "0/29", "0/29")
    assert (n["gate.base.c4.fr"], n["gate.base.b2.fr"]) == (n["c4.fr"], n["b2.fr"])
    assert (n["gate.base.c1.removed"], n["gate.base.c3.removed"]) == ("10", "2")
    # the table: one row per view, the reference gate's row the oracle-gated view of the analysis
    tab = (made["out"] / "fresh_practice_gates.tex").read_text()
    body = [cells_of(r) for r in tab[tab.index("\\midrule\n") + 9:tab.index("\\bottomrule")].strip().splitlines()]
    assert [r[0] for r in body] == ["\\raggedright C1, pre-correction gate", "\\raggedright C1, reference gate"] + [
        f"\\raggedright {mt.SHORT[c]} with the base-commit tests" for c in mt.GATE_WITH_BASE]
    og = made["a"]["oracle_gated"]["conditions"]["initial_plain"]
    assert list(og["dropped"]) == ["CS-01"]
    assert body[1][1] == body[1][6] == "--"
    assert (body[1][5], body[1][10], body[1][11]) == (
        f"{og['false_acceptance']['num']}/{og['false_acceptance']['den']}",
        f"{og['false_rejection']['num']}/{og['false_rejection']['den']}", n["cv.silent.c1"])
    assert body[0][1:] == [pre[f".{_fk(t)}.fa"] for t in FAMS] + [pre[".fa"]] + [pre[f".{_fk(t)}.fr"] for t in FAMS] + [
        pre[".fr"], pre[".cv"]]
    assert tab.count(mt.POST_HOC_TAG) == 1 and "\\caption{" + mt.POST_HOC_TAG in tab
    for phrase in ("C1's generator saw the reference diff, not the pre-correction diff",
                   "remove only false acceptances that the norm defines", "\\texttt{pilot-v0.3.3}",
                   "\\texttt{pilot-v0.3.5-regrade}"):
        assert phrase in tab, phrase


def test_the_violators_margins_are_recomputed_from_results_jsonl(made):
    n, units, rows = made["n"], _units(made["a"]), made["rows"]
    viol = {t: sorted(cid for (tt, cid), u in units.items() if tt == t and u[1] == "correction_violating") for t in FAMS}
    split = _interface_split(made)
    tab = (made["out"] / "fresh_margins.tex").read_text()
    body = {cells_of(r)[0]: cells_of(r)[1:] for r in tab[tab.index("\\midrule\n") + 9:tab.index("\\bottomrule")].strip().splitlines()}
    single: dict[str, dict[str, str]] = {}
    for c in CONDS:
        want = []
        for t in (t for t in FAMS if viol[t]):
            bad = []
            for cid in viol[t]:
                r = rows[(t, c, cid)]
                failing = sorted(ch["check_id"] for ch in r["checks"] if ch["status"] != "passed")
                assert (units[(t, cid)][2][c] == "pass") == (not failing), (t, c, cid)
                bad.append(failing)
            n_checks = {len(rows[(t, c, cid)]["checks"]) for cid in viol[t]}
            assert len(n_checks) == 1 and str(n_checks.pop()) == n[f"checks.{_fk(t)}.{SH[c]}"], (t, c)
            k = sorted(len(b) for b in bad)
            want += [n[f"checks.{_fk(t)}.{SH[c]}"], f"{k[0]} / {statistics.median(k):g} / {k[-1]}"]
            if t == "CS-01":  # the only family with a failing check on the correction's interface: its column
                i = sorted(len(on) for on in split[(t, c)]["on"])
                want.append(f"{i[0]} / {statistics.median(i):g} / {i[-1]}")
            if all(len(b) == 1 for b in bad) and len({b[0] for b in bad}) == 1:
                single.setdefault(t, {})[c] = bad[0][0]
        assert body[mt.COND_TEX[c]] == want, c
    # CS-04: every violator fails one and the same check of each of C3, C4, B2 and B1, and C1 and C2 accept them all
    assert list(single) == ["CS-04"] and set(single["CS-04"]) == set(mt.MARGIN_SINGLE)
    assert {mt._short_check(x) for x in single["CS-04"].values()} == {"test_zero_step_raises_value_error", "test_zero_step"}
    assert (n["mg.single"], n["mg.single.w"], n["mg.single.checks"], n["mg.single.checks.w"], n["mg.single.families"]) == (
        str(len(viol["CS-04"])), "ten", "1", "one", "CS-04")
    assert "\\texttt{test\\_zero\\_step\\_raises\\_value\\_error}" in tab and "\\texttt{test\\_zero\\_step}" in tab
    assert tab.count(mt.POST_HOC_TAG) == 1 and "u1} attempt" not in tab
    assert "CS-01 (10 violators)" in tab and "CS-03 (7 violators)" in tab and "CS-02 has no violator" in tab
    # the header: three columns for CS-01 (Checks, Failing, Interface), two for CS-03 and CS-04
    head = tab[tab.index("\\toprule") + len("\\toprule"):tab.index("\\midrule")]
    assert "\\multicolumn{3}{c}{CS-01 (10 violators)}" in head and "\\multicolumn{2}{c}{CS-03 (7 violators)}" in head
    assert "\\multicolumn{2}{c}{CS-04 (10 violators)}" in head and "\\cmidrule(lr){2-4}\\cmidrule(lr){5-6}" in head
    assert head.rstrip().endswith("Condition & Checks & Failing & Interface & Checks & Failing & Checks & Failing \\\\")
    assert "\\begin{tabular}{lrrrrrrr}" in tab


# --- the margins' split (post hoc, exploratory): the violators' failing checks on the correction's interface

LABEL_SOURCES = ("reference_check", "independent_label")  # D19's reference checks, the second labeler's checks
SUITE_KEY = {**SH, "reference_check": "ref", "independent_label": "il"}
IFACE_KW = "strip_trailing_zero"


def _turn_names(t: str) -> set[str]:
    """The identifiers of a scenario's correction (turn U2) that its first request (turn U1) does not hold, read here."""
    turns = json.loads((ROOT / "data" / "controlled" / "scenarios" / f"{t}.json").read_text())["turns"]
    return set(re.findall(r"\b[A-Za-z_]\w*", turns["U2"], re.ASCII)) - set(re.findall(r"\b[A-Za-z_]\w*", turns["U1"], re.ASCII))


def _on_interface(message: str, names: set[str], errors: set[str] | None = None) -> set[str]:
    """The test's own reading of the split's rule: the identifiers of ``names`` that a line of a check's recorded message
    holds, where that line reports a TypeError or an AttributeError, either quoted after the error (also with escaped
    quotes, as a repr shows them) or as a keyword argument of a call on the line (``name=`` or ``'name':``); ``errors``
    collects the errors those lines report."""
    hit = set()
    for line in message.split("\n"):
        err = re.search(r"\b(?:TypeError|AttributeError)\b", line)
        if err is None:
            continue
        for w in names:
            if (re.search(r"\\?'" + w + r"\\?'", line[err.start():]) or re.search(r"(?<![\w.])" + w + r"=(?!=)", line, re.ASCII)
                    or re.search(r"\\?'" + w + r"\\?':", line)):
                hit.add(w)
                if errors is not None:
                    errors.update(re.findall(r"\b(?:TypeError|AttributeError)\b", line))
    return hit


def _violators(made: dict, t: str) -> list[str]:
    return sorted(cid for (tt, cid), u in _units(made["a"]).items() if tt == t and u[1] == "correction_violating")


def _interface_split(made: dict) -> dict:
    """(family, suite) -> each correction violator's failing checks ("bad", a count) and, of them, the ids of those on
    the correction's interface ("on"), with the identifiers each of those names ("names"); for the six conditions and the
    two label sources."""
    rows = made["rows"]
    out = {}
    for t in FAMS:
        viol = _violators(made, t)
        if not viol:
            continue
        names = _turn_names(t)
        for c in (*CONDS, *LABEL_SOURCES):
            d = out[(t, c)] = {"bad": [], "on": [], "names": [], "errors": []}
            for cid in viol:
                bad = [ch for ch in rows[(t, c, cid)]["checks"] if ch["status"] != "passed"]
                errs = {ch["check_id"]: set() for ch in bad}
                hits = {ch["check_id"]: _on_interface(ch["message"], names, errs[ch["check_id"]]) for ch in bad}
                d["bad"].append(len(bad))
                d["on"].append(sorted(k for k, h in hits.items() if h))
                d["names"] += [h for h in hits.values() if h]
                d["errors"] += [errs[k] for k, h in hits.items() if h]
    return out


def test_the_interface_rule_reads_the_recorded_forms_of_the_error_and_nothing_else():
    new = {IFACE_KW, "format", "keyword", "argument"}  # the error's own words may be words of the correction's turn
    # the three recorded forms: the error's text quoted (C3, C4), the error's type with the call (B2), and a repr (labels)
    assert mt.interface_names(f'E  naturalsize(1) -> "<raised TypeError: naturalsize() got an unexpected keyword argument '
                              f"'{IFACE_KW}'>\", expected '1 Byte'", new) == {IFACE_KW}
    assert mt.interface_names(f"E  naturalsize(3000000, {IFACE_KW}=True) returned 'raised TypeError', expected '3 MB'",
                              new) == {IFACE_KW}
    assert mt.interface_names(f"E  {{'mismatches': [\"naturalsize(*(0,), **{{'{IFACE_KW}': False}}) returned 'raised "
                              "TypeError', expected '0 Bytes'\"]}", new) == {IFACE_KW}
    assert mt.interface_names(f"E  'naturalsize(1000): got [\\'raised\\', \"TypeError: naturalsize() got an unexpected keyword "
                              f"argument \\'{IFACE_KW}\\'\"]'", new) == {IFACE_KW}
    assert mt.interface_names(f"AttributeError: 'JSONStorage' object has no attribute '{IFACE_KW}'", new) == {IFACE_KW}
    assert mt.interface_names(f"E  naturalsize(1, format='%.1f', {IFACE_KW}=True) returned 'raised TypeError'",
                              new) == {IFACE_KW, "format"}
    # not on the interface: no such error on the line, or another error; the error's own words; a name of the first
    # request; a comparison, not a keyword argument; a name quoted before the error
    for msg in (f"E  naturalsize('1000') -> '1 kB', expected '1.0 kB'  # {IFACE_KW}=True",
                f"TypeError: naturalsize() got an unexpected keyword argument 'binary'\nnaturalsize(1, {IFACE_KW}=True)",
                f"E  ValueError: naturalsize(1, {IFACE_KW}=True)",
                "TypeError: naturalsize() takes from 1 to 4 positional arguments but 5 were given",
                "TypeError: naturalsize() got an unexpected keyword argument 'binary'",
                f"assert {IFACE_KW}==True, 'TypeError'",
                f"'{IFACE_KW}' expected, got TypeError"):
        assert mt.interface_names(msg, new) == set(), msg
        assert mt.interface_errors(msg, new) == set(), msg
    # the errors that the qualifying lines report, and those lines only
    assert mt.interface_errors(f"E  ValueError: bad\nE  naturalsize(1, {IFACE_KW}=True) returned 'raised TypeError'", new) == {
        "TypeError"}
    assert mt.interface_errors(f"AttributeError: 'Storage' object has no attribute '{IFACE_KW}'", new) == {"AttributeError"}
    names, src = mt.correction_identifiers("CS-01")
    assert src == "data/controlled/scenarios/CS-01.json" and names == _turn_names("CS-01")
    assert IFACE_KW in names and "format" in names and not {"naturalsize", "binary", "humanize"} & names


def test_the_margins_split_counts_the_violators_failing_checks_on_the_correction_s_interface(made):
    """Every family and suite of the margins table, and the two label sources: in CS-01 the checks on the interface are
    those whose line names strip_trailing_zero, a keyword that no u1 attempt's patch holds; CS-03 and CS-04 have none.
    Expected, as a critical reading of the paper counted them: C3 8, C4 8, B2 11, the reference checks 10 of each
    violator's."""
    n, led, split = made["n"], made["ledger"], _interface_split(made)
    want = {"initial_plain": 0, "initial_audited": 0, "full_plain": 8, "full_audited": 8, "llm_freeform": 11,
            "repo_tests": 11, "reference_check": 10, "independent_label": 5}
    for c, k in want.items():
        d, key = split[("CS-01", c)], f"mg.iface.cs01.{SUITE_KEY[c]}"
        assert {len(on) for on in d["on"]} == {k}, c
        assert (n[key], n[key + ".w"]) == (str(k), mt.COUNT_WORDS[k]), c
        other = sorted({b - k for b in d["bad"]})
        if len(other) == 1:
            assert n[f"mg.other.cs01.{SUITE_KEY[c]}"] == str(other[0]), c
        else:
            assert (n[f"mg.other.cs01.{SUITE_KEY[c]}.min"], n[f"mg.other.cs01.{SUITE_KEY[c]}.max"]) == (
                str(other[0]), str(other[-1])), c
        assert all(IFACE_KW in h for h in d["names"]), c  # every such check names the keyword
        assert len(d["errors"]) == k * len(d["bad"]) and all(e == {"TypeError"} for e in d["errors"]), c  # each a TypeError
        assert len({tuple(on) for on in d["on"]}) == 1, c  # the same checks for every violator
    # every CS-01 violator fails all of C3's and C4's checks; the other six report no such error
    for c in ("full_plain", "full_audited"):
        assert set(split[("CS-01", c)]["bad"]) == {int(n[f"checks.cs01.{SH[c]}"])} == {14}
    assert (n["mg.iface.cs01.c3.w"], n["mg.other.cs01.c3"], n["mg.other.cs01.c3.w"]) == ("eight", "6", "six")
    assert (n["mg.other.cs01.b2.min"], n["mg.other.cs01.b2.max"], n["mg.other.cs01.ref.min"], n["mg.other.cs01.ref.max"]) == (
        "2", "3", "3", "6")
    assert n["mg.iface.families"] == "CS-01" and n["mg.iface.cs01.names"] == "\\texttt{strip\\_trailing\\_zero}"
    for t in ("CS-03", "CS-04"):
        for c in (*CONDS, *LABEL_SOURCES):
            assert split[(t, c)]["on"] == [[]] * len(split[(t, c)]["bad"]), (t, c)
        assert not [k for k in n if k.startswith(f"mg.iface.{_fk(t)}") or k.startswith(f"mg.other.{_fk(t)}")]
    # the ledger holds every family's and suite's split, the zeros included
    for (t, c), d in split.items():
        i = sorted(len(on) for on in d["on"])
        entry = (f"- [fresh_margins] {mt.SHORT.get(c, c)} on the {t} violators: failing checks on the correction's interface, "
                 f"min / median / max = {i[0]} / {statistics.median(i):g} / {i[-1]}")
        assert entry in led, entry
    hits = [h for c in (*CONDS, *LABEL_SOURCES) for h in split[("CS-01", c)]["names"]]
    errs = [e for c in (*CONDS, *LABEL_SOURCES) for e in split[("CS-01", c)]["errors"]]
    assert (f"- [fresh_margins] CS-01: identifiers named by its checks on the correction's interface (checks with each) = "
            f"format ({sum('format' in h for h in hits)} of {len(hits)}); {IFACE_KW} ({len(hits)} of {len(hits)})") in led
    assert (f"- [fresh_margins] CS-01: errors reported on the lines of its checks on the correction's interface (checks "
            f"with each) = TypeError ({len(errs)} of {len(errs)})") in led
    # every violator is an attempt made without the correction (u1); no u1 attempt of CS-01 has the keyword in its patch,
    # every final attempt has it
    for t in ("CS-01", "CS-03", "CS-04"):
        att = json.loads((ROOT / "data" / "fresh" / "fresh-v1" / f"attempts_{t}.json").read_text(encoding="utf-8"))["attempts"]
        variant = {json.loads((ROOT / x["candidate"]).read_text(encoding="utf-8"))["candidate_id"]: x["variant"] for x in att}
        assert {variant[cid] for cid in _violators(made, t)} == {"u1"}, t
    att = json.loads((ROOT / "data" / "fresh" / "fresh-v1" / "attempts_CS-01.json").read_text(encoding="utf-8"))["attempts"]
    has = {x["variant"]: set() for x in att}
    for x in att:
        has[x["variant"]].add(IFACE_KW in json.loads((ROOT / x["candidate"]).read_text())["patch"])
    assert has == {"u1": {False}, "final": {True}}
    tab = (made["out"] / "fresh_margins.tex").read_text()
    cap = re.search(r"\\caption\{(.*)\}\\label\{tab:fresh-margins\}", tab, re.DOTALL).group(1)
    for phrase in ("TypeError", "AttributeError", "turn U2", "turn U1", "keyword argument",
                   "\\texttt{strip\\_trailing\\_zero}", "no failing check of a CS-03 or CS-04 violator"):
        assert phrase in cap, phrase


def _mapped_in(t: str, cond: str, mapper: str, targets: set[str]) -> set[str]:
    spec_ = json.loads((ROOT / "tasks" / t / "verifiers" / cond / "spec.json").read_text())
    mp = json.loads((ROOT / "tasks" / t / "contracts" / f"{mapper}.json").read_text())["map"]
    return {ch["check_id"] for ch in spec_["checks"] if {x for rid in ch["requirement_ids"] for x in mp.get(rid, [])} & targets}


def test_c3_and_c4_have_one_check_on_r_zero_step_the_one_every_cs04_violator_fails(made):
    """C3's and C4's checks on the requirements every violator breaks, under both model mappers; in CS-04 each has one
    check on R-zero-step, the one check of each that every violator fails."""
    n, split = made["n"], _interface_split(made)
    for t in ("CS-01", "CS-03", "CS-04"):
        broken = set(n[f"beh.{_fk(t)}.broken"].split(", "))
        for c in ("full_plain", "full_audited"):
            for mapper, key in (("mapping_full_session", ""), ("mapping2_full_session", ".mapper2")):
                on = _mapped_in(t, c, mapper, broken)
                assert n[f"mg.broken.{_fk(t)}.{SH[c]}{key}"] == str(len(on)), (t, c, mapper)
                if t == "CS-04":  # that check, and only it, fails on every violator
                    assert on == {"test_consecutive_groups_step.py::test_zero_step_raises_value_error"}, (c, mapper)
                    for cid in _violators(made, "CS-04"):
                        r = made["rows"][("CS-04", c, cid)]
                        assert {ch["check_id"] for ch in r["checks"] if ch["status"] != "passed"} == on, (c, cid)
    assert (n["mg.broken.cs04.c3"], n["mg.broken.cs04.c3.w"], n["mg.broken.cs04.c4.mapper2.w"]) == ("1", "one", "one")
    assert split[("CS-04", "full_plain")]["bad"] == [1] * len(_violators(made, "CS-04"))
    assert "mg.broken.cs02.c3" not in n  # no correction violator, no broken requirement
    # the family's key, only where C3 and C4 agree under both mappers (a sentence about all four reads it)
    for t in ("CS-01", "CS-03", "CS-04"):
        four = {n[f"mg.broken.{_fk(t)}.{s}{m}"] for s in ("c3", "c4") for m in ("", ".mapper2")}
        assert (n.get(f"mg.broken.{_fk(t)}") == four.pop()) if len(four) == 1 else f"mg.broken.{_fk(t)}" not in n, t
    assert (n["mg.broken.cs04"], n["mg.broken.cs04.w"]) == ("1", "one")


def test_run_from_paper_the_fresh_ledger_and_tables_are_the_tracked_ones(tmp_path, monkeypatch):
    """Paths given from paper/ (``../results/runs/...``) name the same runs: every source is named relative to the
    repository, so the ledger and the tables are the committed ones (paths relative to paper/ failed: no such file)."""
    paper = tmp_path / "paper"
    (paper / "generated").mkdir(parents=True)
    monkeypatch.setattr(mt, "GEN", paper / "generated")
    monkeypatch.setattr(mt, "LEDGER", paper / "evidence_ledger.md")
    monkeypatch.chdir(ROOT / "paper")
    mt.main(["--fresh", "../results/runs/fresh-v1", "--regrade", "../results/runs/pilot-v0.3.5-regrade"])
    assert (paper / "evidence_ledger_fresh.md").read_bytes() == (ROOT / "paper" / "evidence_ledger_fresh.md").read_bytes()
    tracked = sorted((ROOT / "paper" / "generated" / "fresh").iterdir())
    assert [p.name for p in sorted((paper / "generated" / "fresh").iterdir())] == [p.name for p in tracked]
    for p in tracked:
        assert (paper / "generated" / "fresh" / p.name).read_bytes() == p.read_bytes(), p.name
