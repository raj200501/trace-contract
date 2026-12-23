"""The post hoc, exploratory (not pre-specified) numbers that the paper and docs/results.md quote beside the lead result,
recomputed here from the recorded files.

* CMA-v2's preservation-norm sensitivity (P0-3) of the lead table and the split of B1's false rejections by the mappers'
  class of the failing agent-added checks (``\\cmv{pn.*}``, ``\\cmv{b1fr.*}``);
* the correction violators' acceptance by agent configuration (``\\fv{cv.<condition>.config<a|b>}``);
* the same-code view of the attempts (``\\fv{sc.*}``, ``\\fv{dup.*}``; scripts/same_code_view.py);
* the evidence behind the wording on C4's audit in CS-03 (digits, apostrophes, underscores) and on its room on false
  acceptance;
* docs/results.md: its false-acceptance and false-rejection tables per family, its table under each labeling, the
  numbers of its new sentences, its post hoc labels, and the wrap of it and docs/lessons.md.

Everything is read, nothing is written.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "results" / "runs" / "fresh-v1"
CMA = ROOT / "results" / "analyses" / "mutation-audit-v2" / "analysis" / "analysis.json"
VIEW = ROOT / "results" / "analyses" / "fresh-v1-same-code" / "analysis.json"
RESULTS_MD = ROOT / "docs" / "results.md"
LESSONS_MD = ROOT / "docs" / "lessons.md"
LIMITATIONS_MD = ROOT / "docs" / "limitations.md"
METHOD_MD = ROOT / "docs" / "method.md"
PAPER_README = ROOT / "paper" / "README.md"
SECTIONS = ROOT / "paper" / "sections"
FAMS = ("CS-01", "CS-02", "CS-03", "CS-04")
ORDER = ("initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform", "repo_tests")
SHORT = dict(zip(ORDER, ("C1", "C2", "C3", "C4", "B2", "B1"), strict=True))
ROW = {"initial_plain": "C1 initial-only, plain", "initial_audited": "C2 initial-only, audited",
       "full_plain": "C3 correction-aware, plain", "full_audited": "C4 correction-aware, audited",
       "llm_freeform": "B2 session-LLM baseline", "repo_tests": "B1 repository tests (reference state)"}
LABEL = "post hoc, exploratory (not pre-specified)"
WIDTH = 118


def _macros(ns: str, sub: str) -> dict[str, str]:
    text = (ROOT / "paper" / "generated" / sub / "numbers.tex").read_text(encoding="utf-8")
    return dict(re.findall(r"^\\expandafter\\gdef\\csname " + ns + r":([^\\]+)\\endcsname\{(.*)\}$", text, re.MULTILINE))


@pytest.fixture(scope="module")
def rec() -> dict:
    a = json.loads((RUN / "analysis.json").read_text(encoding="utf-8"))
    units = {}
    for t in FAMS:
        rows = {c: {r["candidate"]: r for r in a["per_task"][t][c]} for c in ORDER}
        for cid, r in rows["initial_plain"].items():
            units[(t, cid)] = {"label": r["label"], "negative_type": r["negative_type"],
                               "outcome": {c: rows[c][cid]["outcome"] for c in ORDER}}
    att = {}
    for t in FAMS:
        for x in json.loads(
                (ROOT / "data" / "fresh" / "fresh-v1" / f"attempts_{t}.json").read_text(encoding="utf-8"))["attempts"]:
            att[x["id"]] = x
    b1 = {}
    for line in (RUN / "results.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            b1.setdefault(r["verifier_id"], {})[(r["task_id"], r["candidate_id"])] = r
    up = {t: set(json.loads(
                 (ROOT / "tasks" / t / "verifiers" / "repo_tests" / "upstream_check_ids.json").read_text(encoding="utf-8"))
                 ["upstream_check_ids"]) for t in FAMS}
    cm = json.loads(CMA.read_text(encoding="utf-8"))
    return {"a": a, "units": units, "att": att, "rows": b1, "up": up, "cm": cm,
            "fv": _macros("fv", "fresh"), "cmv": _macros("cmv", "common_mode")}


def _frac(num: int, den: int) -> str:
    return f"{num}/{den}"


def _added_failing(rec: dict, k: tuple[str, str]) -> list[str]:
    r = rec["rows"]["repo_tests"][k]
    return [ch["check_id"] for ch in r["checks"] if ch["status"] != "passed" and ch["check_id"] not in rec["up"][k[0]]]


def _check_table(rec: dict) -> dict[tuple[str, str], dict]:
    return {(r["task"], r["check"]): r for r in rec["cm"]["phase0"]["check_table"] if r["source"] == "B1a"}


def _pn(rec: dict) -> tuple[list[tuple[str, str]], dict[tuple[str, str], str]]:
    ct = _check_table(rec)
    relab = sorted(k for k, u in rec["units"].items()
                   if u["label"] == "valid" and any(ct[(k[0], x)]["base_held"] for x in _added_failing(rec, k)))
    return relab, {k: "invalid" if k in relab else u["label"] for k, u in rec["units"].items()}


def _counts(rec: dict, labels: dict, c: str) -> tuple[str, str]:
    inv = [k for k, lab in labels.items() if lab == "invalid"]
    val = [k for k, lab in labels.items() if lab == "valid"]
    u = rec["units"]
    return (_frac(sum(u[k]["outcome"][c] == "pass" for k in inv), len(inv)),
            _frac(sum(u[k]["outcome"][c] != "pass" for k in val), len(val)))


def _violators(rec: dict) -> list[tuple[str, str]]:
    return sorted(k for k, u in rec["units"].items() if u["negative_type"] == "correction_violating")


# --- the preservation norm and the split of B1's false rejections -------------------------------------------------


def test_preservation_norm_counts_follow_the_records(rec):
    relab, pn = _pn(rec)
    m, cells = rec["cmv"], rec["cm"]["phase0"]["lead_table_sensitivity"]["cells"]
    assert rec["cm"]["phase0"]["lead_table_sensitivity"]["title"].startswith("sensitivity, not a relabelling")
    assert m["pn.relabelled"] == str(len(relab)) == "13"
    assert Counter(k[0] for k in relab) == Counter({"CS-02": 11, "CS-03": 2})
    assert (m["pn.relabelled.cs02"], m["pn.relabelled.cs03"]) == ("11", "2")
    final = [k for k in rec["units"] if rec["att"][k[1]]["variant"] == "final"]
    assert m["pn.relabelled.final"] == str(sum(rec["att"][k[1]]["variant"] == "final" for k in relab)) == "7"
    assert m["pn.final"] == _frac(sum(pn[k] == "valid" for k in final), len(final)) == "32/39"
    for c in ORDER:
        s = SHORT[c]
        fa, fr = _counts(rec, pn, c)
        cell = cells[f"{s}|PN"]["pooled_all"]
        assert (fa, fr) == (_frac(cell["fa"]["num"], cell["fa"]["den"]), _frac(cell["fr"]["num"], cell["fr"]["den"]))
        assert (m[f"pn.{s.lower()}.fa"], m[f"pn.{s.lower()}.fr"]) == (fa, fr)
        assert cells[f"{s}|PNm"] == cells[f"{s}|PN"]  # "PNm gives the same counts"
        accepted = sum(rec["units"][k]["outcome"][c] == "pass" for k in relab)
        assert m[f"pn.acc.{s.lower()}"] == str(accepted)
        # the correction violators' column is the same under D19 and PN
        viol = _violators(rec)
        assert all(pn[k] == "invalid" for k in viol) and not set(viol) & set(relab)
        bn = rec["a"]["by_negative_type"][c]["correction_violating"]
        assert m[f"pn.cv.{s.lower()}"] == _frac(bn["accepted"], bn["n"])
    # the text: "C3, C4 and B2 accept all of them, C1 and C2 eleven and B1 none"
    assert m["pn.acc.c3"] == m["pn.acc.c4"] == m["pn.acc.b2"] == m["pn.relabelled"]
    assert m["pn.acc.c1"] == m["pn.acc.c2"] == "11" and m["pn.acc.b1"] == "0"


def test_b1_false_rejections_split_by_the_mappers_class(rec):
    ct, m = _check_table(rec), rec["cmv"]
    relab, _ = _pn(rec)
    fr = sorted(k for k, u in rec["units"].items() if u["label"] == "valid" and u["outcome"]["repo_tests"] != "pass")
    kind = {}
    for k in fr:
        classes = [ct[(k[0], x)] for x in _added_failing(rec, k)]
        assert classes, k  # every false rejection fails an agent-added check (none fails a base-commit check)
        if any(r["base_held"] for r in classes):
            assert all(r["agreed"] == "preservation" for r in classes if r["base_held"])
            kind[k] = "pres"
        elif any(r["agreed"] == "explicit" for r in classes):
            kind[k] = "expl"
        else:
            assert all(r["agreed"] == "unconstrained" for r in classes), k
            kind[k] = "unc"
    n = Counter(kind.values())
    assert (m["b1fr.n"], m["b1fr.unc"], m["b1fr.pres"], m["b1fr.expl"]) == (str(len(fr)), str(n["unc"]), str(n["pres"]),
                                                                          str(n["expl"])) == ("34", "17", "13", "4")
    assert m["b1fr.n"] == rec["fv"]["b1.fr.added"]  # the paper's sentence divides the fresh run's own count
    assert sorted(k for k in fr if kind[k] == "pres") == relab
    assert {k[0] for k in fr if kind[k] == "expl"} == {"CS-03"} and m["b1fr.expl.req"] == "R-acronym"
    assert Counter(k[0] for k in fr if kind[k] == "pres") == Counter({"CS-02": 11, "CS-03": 2})


# --- the correction violators by agent configuration ---------------------------------------------------------------


def test_correction_violators_by_configuration(rec):
    viol, fv = _violators(rec), rec["fv"]
    assert all(rec["att"][k[1]]["variant"] == "u1" for k in viol)  # "every violator ... never saw the correction"
    for cfg, ck, n in (("config-A", "configa", 12), ("config-B", "configb", 15)):
        ks = [k for k in viol if rec["att"][k[1]]["configuration"] == cfg]
        assert fv[f"cv.{ck}.n"] == str(len(ks)) == str(n)
        for c in ORDER:
            acc = sum(rec["units"][k]["outcome"][c] == "pass" for k in ks)
            assert fv[f"cv.{SHORT[c].lower()}.{ck}"] == _frac(acc, len(ks))
    assert (fv["cv.c1.configa"], fv["cv.c1.configb"]) == ("11/12", "13/15") == (fv["cv.c2.configa"], fv["cv.c2.configb"])
    for s in ("c3", "c4", "b2", "b1"):
        assert (fv[f"cv.{s}.configa"], fv[f"cv.{s}.configb"]) == ("0/12", "0/15")


# --- the audit's room on false acceptance, and what its added checks test --------------------------------------------


def test_c3_left_the_audit_only_the_regression_only_attempts(rec):
    u = rec["units"]
    unspec = sorted(k for k, x in u.items() if x["negative_type"] != "correction_violating" and x["label"] == "invalid")
    assert [k[0] for k in unspec] == ["CS-02", "CS-02"] and rec["fv"]["unspec.n"] == "2"
    for c in ("full_plain", "full_audited", "llm_freeform"):
        accepted = sorted(k for k, x in u.items() if x["label"] == "invalid" and x["outcome"][c] == "pass")
        assert accepted == unspec, c


def test_c4_cs03_rejections_fail_its_added_checks_on_the_contractions(rec):
    audited = json.loads((ROOT / "tasks" / "CS-03" / "verifiers" / "full_audited" / "spec.json").read_text(encoding="utf-8"))
    plain = json.loads((ROOT / "tasks" / "CS-03" / "verifiers" / "full_plain" / "spec.json").read_text(encoding="utf-8"))
    added = {c["check_id"] for c in audited["checks"]} - {c["check_id"] for c in plain["checks"]}
    assert len(added) == 2 and rec["fv"]["audit.c4.cs03.added"] == "2"
    rows = rec["rows"]["full_audited"]
    rejected = [k for k, x in rec["units"].items()
                if k[0] == "CS-03" and x["label"] == "valid" and x["outcome"]["full_audited"] != "pass"]
    assert len(rejected) == int(rec["fv"]["c4.cs03.fr.added"]) == 6
    digits_or_apostrophes = next(x for x in added if x.endswith("digits_or_apostrophes"))
    for k in rejected:
        failing = {ch["check_id"]: ch.get("message", "") for ch in rows[k]["checks"] if ch["status"] != "passed"}
        assert set(failing) <= added, k
        msg = failing[digits_or_apostrophes]
        # "each on the all-caps contractions": both contraction inputs differ in every rejected attempt
        assert "\"DON'T panic\" -> expected \"DON'T Panic\"" in msg and "\"we CAN'T stop\" -> expected" in msg, k
    test = (ROOT / "tasks" / "CS-03" / "verifiers" / "full_audited" / "tests" / "test_titleize_acronyms.py").read_text(
        encoding="utf-8")
    assert '("MP3 player", "MP3 Player")' in test and "(\"DON'T panic\", \"DON'T Panic\")" in test
    assert "underscore (which titleize turns into a space)" in test  # the generated inputs join words by underscores


def test_records_behind_the_wording_on_digits_apostrophes_and_underscores():
    scenario = json.loads((ROOT / "data" / "controlled" / "scenarios" / "CS-03.json").read_text(encoding="utf-8"))
    assert any("words with digits ('MP3')" in x and "not specified" in x for x in scenario["unscored_or_ambiguous"])
    ref = (ROOT / "tasks" / "CS-03" / "verifiers" / "reference_check" / "tests" / "test_titleize_acronyms.py").read_text(
        encoding="utf-8")
    assert re.search(r"digits,\s+punctuation, underscores/hyphens and mixed-case words are deliberately\s+avoided because "
                     r"the contract does not specify how they are treated", ref)
    full = json.loads((ROOT / "tasks" / "CS-03" / "contracts" / "full_session.json").read_text(encoding="utf-8"))
    text = " ".join(r["statement"] for r in full["requirements"])
    assert not re.search(r"digit|apostroph|contraction|MP3|DON'T", text)  # "does not mention these inputs"
    labels = json.loads((ROOT / "tasks" / "CS-03" / "labels" / "proposed_labels.json").read_text(encoding="utf-8"))["candidates"]
    nm1 = labels["CS-03-eval-nm-1"]
    assert nm1["proposed"] == "ambiguous" and nm1["refcheck_outcome"] == "pass"
    assert nm1["construction"]["value"] == "invalid" and nm1["construction"]["violated_requirements"] == ["R-acronym"]
    checks = json.loads((ROOT / "tasks" / "CS-03" / "labels" / "construction_checks.json").read_text(encoding="utf-8"))
    assert "titleize('NASA_rocket_launch') gives 'Nasa Rocket Launch' vs 'NASA Rocket Launch'" in json.dumps(checks)


# --- the same-code view ------------------------------------------------------------------------------------------------


def test_same_code_macros_follow_the_view(rec):
    v, fv = json.loads(VIEW.read_text(encoding="utf-8")), rec["fv"]
    assert v["standing"] == LABEL
    groups = v["same_code_groups"]
    assert fv["sc.pairs"] == str(len(groups)) == "5" and {len(g["members"]) for g in groups} == {2}
    assert (fv["sc.pairs.cs01"], fv["sc.pairs.cs04"]) == ("4", "1")
    assert fv["sc.units"] == str(v["attempts"]["total"]["distinct_code"]) == "74"
    sc = v["views"]["same_code"]["conditions"]
    for c in ORDER:
        s = SHORT[c].lower()
        assert fv[f"sc.{s}.fa"] == _frac(sc[c]["false_acceptance"]["num"], sc[c]["false_acceptance"]["den"])
        assert fv[f"sc.{s}.fr"] == _frac(sc[c]["false_rejection"]["num"], sc[c]["false_rejection"]["den"])
        assert fv[f"sc.{s}.fr"] == rec["fv"][f"{s}.fr"]  # "no false rejection changes"
        kv = sc[c]["kinds"]["correction_violator"]
        assert fv[f"sc.cv.{s}"] == _frac(kv["accepted"], kv["n"])
    assert (fv["sc.c1.fa"], fv["sc.c3.fa"], fv["sc.cv.n"]) == ("19/24", "2/24", "22")
    assert (fv["dup.listed"], fv["dup.graded"]) == ("3", "0")
    assert v["frozen_duplicates_section"]["without_duplicates_equals_primary"] is True


# --- docs/results.md ----------------------------------------------------------------------------------------------------


def _md_table(text: str, lead: str) -> dict[str, list[str]]:
    """The rows of the Markdown table that follows the line starting with ``lead``: first cell -> the other cells."""
    lines = text.splitlines()
    i = next(n for n, ln in enumerate(lines) if ln.startswith(lead))
    while not lines[i].startswith("|"):
        i += 1
    out = {}
    for ln in lines[i + 2:]:
        if not ln.startswith("|"):
            break
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        out[cells[0]] = cells[1:]
    return out


def test_results_md_family_tables_match_the_analysis(rec):
    text, a = RESULTS_MD.read_text(encoding="utf-8"), rec["a"]
    fa = _md_table(text, "False acceptance, accepted / invalid attempts (D19):")
    fr = _md_table(text, "False rejection, rejected / valid attempts (D19):")
    assert list(fa) == list(fr) == [ROW[c] for c in ORDER]
    for c in ORDER:
        pf, pooled = a["per_family"][c], a["conditions"][c]
        assert fa[ROW[c]] == [_frac(pf[t]["fa_num"], pf[t]["fa_den"]) for t in FAMS] + [
            _frac(pooled["false_acceptance"]["num"], pooled["false_acceptance"]["den"])]
        assert fr[ROW[c]] == [_frac(pf[t]["fr_num"], pf[t]["fr_den"]) for t in FAMS] + [
            _frac(pooled["false_rejection"]["num"], pooled["false_rejection"]["den"])]


def test_results_md_table_under_each_labeling(rec):
    text, a = RESULTS_MD.read_text(encoding="utf-8"), rec["a"]
    rows = _md_table(text, "**Under each labeling.**")
    assert list(rows) == [ROW[c] for c in ORDER]
    _, pn = _pn(rec)
    il = {tuple(k.split("/")): v["label"] for k, v in a["independent_labeling"]["candidates"].items()}
    viol = _violators(rec)
    # one column for the violators: they are invalid under every labeling, and IL's invalid attempts are exactly they
    assert sorted(k for k, lab in il.items() if lab == "invalid") == viol and all(pn[k] == "invalid" for k in viol)
    cells = rec["cm"]["phase0"]["lead_table_sensitivity"]["cells"]
    # SV, the protocol's sensitivity view (§18.1): D19's labels without the attempts that the automated audit flagged,
    # recomputed here from the primary units and checked against analysis_sensitivity.json
    sv = json.loads((RUN / "analysis_sensitivity.json").read_text(encoding="utf-8"))
    flagged = {x["candidate_id"] for x in sv["fresh_attempts"]["excluded"]}
    kept = {k: u for k, u in rec["units"].items() if k[1] not in flagged}
    assert (len(flagged), len(kept)) == (sv["fresh_attempts"]["n_excluded"], sv["fresh_attempts"]["n_attempts"]) == (26, 54)
    sv_labels = {k: u["label"] for k, u in kept.items()}
    sv_viol = [k for k in viol if k in kept]
    for c in ORDER:
        d, i = a["conditions"][c], a["independent_labeling"]["conditions"][c]["independent_label"]
        p = cells[f"{SHORT[c]}|PN"]["pooled_all"]
        bn = a["by_negative_type"][c]["correction_violating"]
        s, sbn = sv["conditions"][c], sv["by_negative_type"][c]["correction_violating"]
        assert _counts(rec, il, c) == (_frac(i["false_acceptance"]["num"], i["false_acceptance"]["den"]),
                                       _frac(i["false_rejection"]["num"], i["false_rejection"]["den"]))
        assert _counts(rec, sv_labels, c) == (_frac(s["false_acceptance"]["num"], s["false_acceptance"]["den"]),
                                              _frac(s["false_rejection"]["num"], s["false_rejection"]["den"]))
        assert (sum(rec["units"][k]["outcome"][c] == "pass" for k in sv_viol), len(sv_viol)) == (sbn["accepted"], sbn["n"])
        assert rows[ROW[c]] == [
            _frac(d["false_acceptance"]["num"], d["false_acceptance"]["den"]),
            _frac(i["false_acceptance"]["num"], i["false_acceptance"]["den"]), _frac(p["fa"]["num"], p["fa"]["den"]),
            _frac(s["false_acceptance"]["num"], s["false_acceptance"]["den"]),
            _frac(d["false_rejection"]["num"], d["false_rejection"]["den"]),
            _frac(i["false_rejection"]["num"], i["false_rejection"]["den"]), _frac(p["fr"]["num"], p["fr"]["den"]),
            _frac(s["false_rejection"]["num"], s["false_rejection"]["den"]),
            _frac(bn["accepted"], bn["n"]), _frac(sbn["accepted"], sbn["n"])]
    head = next(ln for ln in text.splitlines() if ln.startswith("| Condition | FA, D19"))
    assert [c.strip() for c in head.strip("|").split("|")][1:] == [
        "FA, D19", "FA, IL", "FA, PN", "FA, SV", "FR, D19", "FR, IL", "FR, PN", "FR, SV", "Violators", "Violators, SV"]
    flat = re.sub(r"\s+", " ", text)
    assert (f"SV is the protocol's sensitivity view (§18.1): D19's labels on the {len(kept)} attempts left when all "
            f"{len(flagged)} that the automated audit flagged are excluded. *Of these views, PN is {LABEL}.*") in flat
    assert f"and SV keeps {len(sv_viol)} of them." in flat


def _near_miss_words(plv: dict, nrv: dict) -> list[str]:
    """The near misses that the gross-negatives caveat sets against the violators, as docs/results.md words them:
    the construction pilot under construction-intent labels, the natural case studies under rule D19."""
    num = {k: v.split("/")[0] for k, v in {**plv, **nrv}.items()}
    assert plv["intent.c3.fa"].split("/")[1] == plv["intent.c4.fa"].split("/")[1] == plv["intent.b2.fa"].split("/")[1]
    assert nrv["c3.np04.fa"].split("/")[1] == nrv["c4.np04.fa"].split("/")[1] == nrv["b2.np04.fa"].split("/")[1]
    assert nrv["c3.np19.fa"].split("/")[1] == nrv["c4.np19.fa"].split("/")[1] == nrv["b2.np19.fa"].split("/")[1]
    return [
        f"of the construction pilot's {plv['intent.c3.fa'].split('/')[1]} under construction-intent labels, its "
        f"{plv['nm.n']} near misses among them, C3 and C4 accept {num['intent.c3.fa']} and B2 {num['intent.b2.fa']}",
        f"C3, C4 and B2 accept {num['c3.np04.fa']}, {num['c4.np04.fa']} and {num['b2.np04.fa']} of NP-04's "
        f"{nrv['c3.np04.fa'].split('/')[1]} and {num['c3.np19.fa']}, {num['c4.np19.fa']} and {num['b2.np19.fa']} of "
        f"NP-19's {nrv['c3.np19.fa'].split('/')[1]}",
    ]


def test_results_md_gates_and_margins_quote_the_generated_numbers(rec):
    """The post hoc practice-style gates and the violators' margins in docs/results.md: the gates table is the
    generated macros (tests/test_make_tables_fresh.py recomputes them from the records), the margins table is recomputed
    here from results.jsonl, and the sentences quote the macros, the pilot's and the natural run's included."""
    text, fv = RESULTS_MD.read_text(encoding="utf-8"), rec["fv"]
    plv, nrv = _macros("plv", "pilot"), _macros("nrv", "natural_run")
    gates = _md_table(text, "### Practice-style gates applied to C1")
    assert gates == {
        "C1, pre-correction gate": [fv["gate.pre.c1.fa"], fv["gate.pre.c1.fr"], fv["gate.pre.c1.cv"]],
        "C1, reference gate": [fv["og.c1.fa"], fv["og.c1.fr"], fv["cv.silent.c1"]],
        **{f"{SHORT[c]} with the base-commit tests": [fv[f"gate.base.{SHORT[c].lower()}.{m}"] for m in ("fa", "fr", "cv")]
           for c in ("initial_plain", "full_plain", "full_audited", "llm_freeform")}}
    viol = _violators(rec)
    fams = [t for t in FAMS if any(k[0] == t for k in viol)]
    margins = _md_table(text, "### Margins of the correction violators")
    assert list(margins) == [ROW[c] for c in ORDER]
    for c in ORDER:
        want = []
        for t in fams:
            rows = [rec["rows"][c][k] for k in viol if k[0] == t]
            k = sorted(sum(ch["status"] != "passed" for ch in r["checks"]) for r in rows)
            n_checks = {len(r["checks"]) for r in rows}
            assert len(n_checks) == 1
            med = k[len(k) // 2] if len(k) % 2 else (k[len(k) // 2 - 1] + k[len(k) // 2]) / 2
            want.append(f"{k[0]} / {med:g} / {k[-1]} of {n_checks.pop()}")
        assert margins[ROW[c]] == want, c
    head = next(ln for ln in text.splitlines() if ln.startswith("| Condition | CS-01 (10 violators)"))
    assert head == "| Condition | " + " | ".join(
        f"{t} ({sum(k[0] == t for k in viol)} violators)" for t in fams) + " |"
    flat = re.sub(r"\s+", " ", text)
    pre_n = fv["gate.pre.kept"].split("/")
    silent = fv["cv.silent.c1"].split("/")[0]
    assert pre_n[0] == pre_n[1] == fv["families"]  # C1 passes every family's pre-correction state
    assert fv["gate.base.c1.removed"] == fv["cv.cs01.n"] and fv["gate.base.c3.removed"] == fv["unspec.n"]
    assert fv["gate.base.c4.removed"] == fv["gate.base.b2.removed"] == fv["unspec.n"]
    assert fv["mg.single.families"] == "CS-04" and fv["mg.single"] == fv["cv.cs04.n"]
    expected = [
        f"the {fv['gate.base.c1.removed']} CS-01 violators among them by construction",
        "C1 passes that state in every family with no failing check",
        f"leave C1 the {silent} CS-03 and CS-04 violators that it accepts under the reference gate too",
        f"With the base-commit tests, C3, C4 and B2 lose only the {fv['gate.base.c3.removed']} regression-only CS-02 "
        "attempts that they accepted.",
        f"In CS-04, where every violator breaks {fv['beh.cs04.broken']}, each of C3, C4, B2 and B1 rejects all "
        f"{fv['mg.single']} violators through {fv['mg.single.checks.w']} check",
        f"C3's, C4's and B2's acceptance of none of the {fv['cv.n']} is measured on these violators",
        f"C4 each have {fv['mg.broken.cs04']} check on R-zero-step under both model mappers".replace(" 1 ", " one "),
        f"every check of C3 and C4, and {fv['mg.iface.cs01.c3']} of C3's and {fv['mg.iface.cs01.c4']} of C4's failing checks, "
        f"{fv['mg.iface.cs01.b2']} of B2's and {fv['mg.iface.cs01.b1']} of B1's fail on the correction's interface",
        "no failing check of a CS-03 or CS-04 violator does",
        *_near_miss_words(plv, nrv),
        "C1's generator saw the reference diff, not the pre-correction diff, so this gate approximates the "
        "first-request suite that paper §7 lists among the baselines not built",
        "can only remove false acceptances that the norm defines",
        "**In CS-03 and CS-04 a reference gate keeps a verifier that misses the correction, as expected from what a "
        "gate checks.**",
    ]
    for e in expected:
        assert e in flat, e
    assert "A reference gate misses silent loss" not in text


def test_results_md_sentences_quote_the_macros(rec):
    t = re.sub(r"\s+", " ", RESULTS_MD.read_text(encoding="utf-8"))
    fv, cm = rec["fv"], rec["cmv"]

    def n(key: str, ns: dict) -> str:
        return ns[key]

    def frac_words(value: str) -> str:
        num, den = value.split("/")
        return f"{num} of {den}"

    expected = [
        # the preservation norm (item 7 and the lead section)
        f"relabels {n('pn.relabelled', cm)} valid attempts (CS-02 {n('pn.relabelled.cs02', cm)}, CS-03 "
        f"{n('pn.relabelled.cs03', cm)})",
        f"C3's false acceptance becomes {frac_words(cm['pn.c3.fa'])} and C1's {frac_words(cm['pn.c1.fa'])}",
        f"{frac_words(cm['pn.final'])} attempts that saw the correction are valid".replace(" of ", " of the ", 1),
        f"{n('pn.relabelled.final', cm)} of them given the correction",
        f"C3, C4 and B2 accept all {n('pn.acc.c3', cm)}, C1 and C2 accept {n('pn.acc.c1', cm)}",
        f"B1's false rejection {frac_words(cm['pn.b1.fr'])}",
        # the violators by configuration
        f"C1 and C2 accept {fv['cv.c1.configa'].split('/')[0]} of configuration A's {fv['cv.configa.n']} violators and "
        f"{fv['cv.c1.configb'].split('/')[0]} of configuration B's {fv['cv.configb.n']}",
        f"C3, C4, B2 and B1 accept {frac_words(fv['cv.c3.configa'])} and {frac_words(fv['cv.c3.configb'])}",
        # the split of B1's false rejections
        f"{n('b1fr.unc', cm)} of the {n('b1fr.n', cm)} fail only checks of choices that no statement fixes, "
        f"{n('b1fr.pres', cm)} fail a check of behaviour that the base and the reference share (CS-02 "
        f"{n('b1fr.pres.cs02', cm)}, CS-03 {n('b1fr.pres.cs03', cm)}), and {n('b1fr.expl', cm)} fail a check",
        # the audit's room and its added checks
        f"CS-02's {fv['unspec.n']} regression-only attempts, which C4 accepts too",
        f"Each of the {fv['c4.cs03.fr.added']} rejected attempts fails on the all-caps contractions",
        # the same-code view and the frozen list of duplicates
        f"finds {fv['sc.pairs']} pairs among the {fv['units']} analysed attempts ({fv['sc.pairs.cs01']} in CS-01, "
        f"{fv['sc.pairs.cs04']} in CS-04), so they hold {fv['sc.units']} distinct codes",
        f"leaves {fv['sc.invalid']} invalid units, {fv['sc.cv.n']} of them correction violators: C1 and C2 accept "
        f"{fv['sc.c1.fa'].split('/')[0]} of the {fv['sc.invalid']} ({fv['sc.cv.c1'].split('/')[0]} of the "
        f"{fv['sc.cv.n']} violators), C3, C4 and B2 accept {frac_words(fv['sc.c3.fa'])}",
        f"{fv['sc.outside.w'].capitalize()} CS-01 attempts also have the same code as the session agent's own "
        f"pre-correction state (`{fv['sc.outside.candidate']}`)",
        "lists these same three pilot candidates (`CS-01-eval-nm-5`, `CS-04-eval-nm-2`, `CS-04-pre-correction`)",
    ]
    for e in expected:
        assert e in t, e
    assert fv["dup.listed.w"] == "three"


def test_results_md_generic_mutant_counts_quote_the_macros(rec):
    """The generic mutants of CMA-v2's extension (``ext-e2/e2.json``), which the text keeps apart from the attempts."""
    t = re.sub(r"\s+", " ", RESULTS_MD.read_text(encoding="utf-8"))
    cm = rec["cmv"]
    both02, both03, changed03 = cm["gm.cs02.both"], cm["gm.cs03.both"], cm["gm.cs03.changed"]
    # CS-02: no list verifier rejects any of them; CS-03: C1, C2 and B2 reject every one, C3 and C4 the same number
    assert cm["gm.cs02.both.list"] == "0"
    assert cm["gm.cs03.both.c1"] == cm["gm.cs03.both.c2"] == cm["gm.cs03.both.b2"] == both03
    assert cm["gm.cs03.both.c3"] == cm["gm.cs03.both.c4"]
    expected = [
        f"Among CS-02's generic mutants, both labels accept {both02} such changes, the list verifiers accept all "
        f"{both02}, the agent's tests reject {cm['gm.cs02.both.b1a']} and nothing rejects the other "
        f"{cm['gm.cs02.both.none']}.",
        f"Among CS-03's generic mutants the direction reverses: of the {changed03} that change a base-held behaviour, "
        f"the labels accept {both03}, and C1, C2 and B2 reject all {both03}.",
        f"In CS-02 both labels accept {both02} of {cm['gm.cs02.changed']}, every requirement-list verifier accepts "
        f"them too, the agent's tests reject {cm['gm.cs02.both.b1a']} and nothing rejects {cm['gm.cs02.both.none']}",
        f"In CS-03 the labels accept {both03} of the {changed03} such mutants, which C1, C2 and B2 all reject (C3 and "
        f"C4, {cm['gm.cs03.both.c3']} of them).",
    ]
    for e in expected:
        assert e in t, e


def test_lessons_md_sentences_quote_the_macros(rec):
    t = re.sub(r"\s+", " ", LESSONS_MD.read_text(encoding="utf-8"))
    fv, cm = rec["fv"], rec["cmv"]
    pn_final = cm["pn.final"].replace("/", " of ")
    expected = [
        f"{cm['b1fr.unc']} of the {cm['b1fr.n']} fail only checks of choices that no statement fixes, {cm['b1fr.pres']} "
        f"a check of behaviour that the base and the reference share, and {cm['b1fr.expl']} a check tied to the first "
        "request's acronym rule",
        f"they caused {fv['c4.cs03.fr.added']} false rejections, each on the all-caps contractions",
        f"C3's only false acceptances are {fv['unspec.n']} regression-only CS-02 attempts",
        f"accepting the same {fv['unspec.n']} regression-only CS-02 attempts ({fv['b2.fa']})",
        f"({pn_final} under CMA-v2's preservation-norm sensitivity)",
        f"acceptance of none of the {fv['cv.n']} is measured on such attempts only",
    ]
    for e in expected:
        assert e in t, e
    assert fv["b2.fa"] == fv["c3.fa"] == fv["c4.fa"] == "2/29"


def _paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text) if p.strip()]


def test_post_hoc_labels_are_tag_sentences_outside_parentheses():
    for path, least in ((RESULTS_MD, 11), (LESSONS_MD, 4)):
        text = path.read_text(encoding="utf-8")
        assert text.count(LABEL) >= least, path  # on one line each, and no fewer than before
        assert re.sub(r"\s+", " ", text).count(LABEL) == text.count(LABEL), path  # none split across lines
        for para in _paragraphs(text):
            for m in re.finditer(re.escape(LABEL), para):
                before = para[:m.start()]
                assert before.count("(") == before.count(")"), (path.name, para[:80])
    # in docs/results.md every label in running text is an italic tag sentence (the CMA-v2 heading is a title)
    for para in _paragraphs(RESULTS_MD.read_text(encoding="utf-8")):
        flat = re.sub(r"\s+", " ", para)
        if flat.startswith("#"):
            continue
        tags = re.findall(r"(?<!\*)\*([A-Z][^*]*\.)\*(?!\*)", flat)
        assert flat.count(LABEL) == sum(tag.count(LABEL) for tag in tags), flat[:100]


def test_post_hoc_labels_in_the_other_docs_and_the_sections():
    """The label as an italic sentence of its own, never inside parentheses, in docs/lessons.md, docs/limitations.md,
    docs/method.md and paper/README.md (Markdown: `*...*` outside headings, tables and code blocks) and in every
    section of the paper but the frozen abstract (`\\emph{Post hoc, exploratory (not pre-specified).}`)."""
    docs = (LESSONS_MD, LIMITATIONS_MD, METHOD_MD, PAPER_README)
    for path in docs:
        text = re.sub(r"^\s*```.*?^\s*```", "", path.read_text(encoding="utf-8"), flags=re.MULTILINE | re.DOTALL)
        assert re.search(re.escape(LABEL), text, flags=re.IGNORECASE), path
        for para in _paragraphs(text):
            lines = [ln for ln in para.splitlines() if not ln.lstrip().startswith(("#", "|"))]
            flat = re.sub(r"\s+", " ", " ".join(lines))
            found = list(re.finditer(re.escape(LABEL), flat, flags=re.IGNORECASE))
            unlinked = re.sub(r"\]\([^)]*\)", "]", flat)
            for m in re.finditer(re.escape(LABEL), unlinked, flags=re.IGNORECASE):
                before = unlinked[:m.start()]
                assert before.count("(") == before.count(")"), (path.name, flat[:100])
            tags = re.findall(r"(?<!\*)\*([A-Z][^*]*\.)\*(?!\*)", flat)
            assert len(found) == sum(len(re.findall(re.escape(LABEL), t, flags=re.IGNORECASE)) for t in tags), (
                path.name, flat[:100])
    emph = r"\emph{Post hoc, exploratory (not pre-specified).}"
    for path in sorted(SECTIONS.glob("*.tex")):
        if path.name == "abstract.tex":
            continue
        body = "\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("%"))
        flat = re.sub(r"\s+", " ", body)
        quoted = flat.count("``Post hoc, exploratory (not pre-specified)''")  # Appendix F names the marker
        assert len(re.findall(re.escape(LABEL), flat, flags=re.IGNORECASE)) == flat.count(emph) + quoted, path.name
        prose = re.sub(r"\\(?:path|texttt|input|IfFileExists)\{[^{}]*\}", "", flat)
        assert not re.findall(r"\([^()]*\b(?:post hoc|exploratory)\b[^()]*\)", prose, flags=re.IGNORECASE), path.name


def test_one_name_for_b2_and_the_lead_contrast_by_construction():
    """B2 is the session-LLM baseline in docs/results.md's tables and prose and in docs/method.md; the lead contrast is
    largely fixed by construction wherever the owned text describes it (the frozen abstract keeps its wording, and
    paper/README.md quotes it)."""
    for path in (RESULTS_MD, METHOD_MD, LESSONS_MD, LIMITATIONS_MD):
        flat = re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))
        assert "full-session LLM" not in flat and "largely fixed by the design" not in flat, path.name
    assert "| B2 session-LLM baseline |" in RESULTS_MD.read_text(encoding="utf-8")
    assert "largely fixed by the design" not in re.sub(r"\s+", " ", PAPER_README.read_text(encoding="utf-8"))
    for path in sorted(SECTIONS.glob("*.tex")):
        if path.name != "abstract.tex":
            body = "\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("%"))
            assert "design largely fixes" not in re.sub(r"\s+", " ", body), path.name


def test_docs_wrap_preamble_and_owner_word():
    for path in (RESULTS_MD, LESSONS_MD):
        lines = path.read_text(encoding="utf-8").splitlines()
        assert max(len(ln) for ln in lines) <= WIDTH, path
        assert all(ln.count("`") % 2 == 0 for ln in lines if not ln.startswith("```")), path  # no code span split
        assert not any(ln.startswith("Moved from the [README]") for ln in lines), path
    assert not re.search(r"\bthe owner\b|\bowner's\b", RESULTS_MD.read_text(encoding="utf-8"))
    lessons = re.sub(r"\s+", " ", LESSONS_MD.read_text(encoding="utf-8"))
    assert "the contracts leave open" not in lessons and "the contracts leave open" not in RESULTS_MD.read_text(encoding="utf-8")
    assert "More machinery did not help" not in RESULTS_MD.read_text(encoding="utf-8")


def test_limitations_md_states_the_cs01_margin_with_its_split_by_the_correction_interface(rec):
    """docs/limitations.md gives CS-01's margin with the generated split (D105): every check of C3 and C4 fails for
    every CS-01 violator, and the split counts those that fail on the keyword the correction introduced."""
    fv = rec["fv"]
    flat = re.sub(r"\s+", " ", LIMITATIONS_MD.read_text(encoding="utf-8"))
    assert fv["mg.iface.cs01.c3"] == fv["mg.iface.cs01.c4"] and fv["mg.iface.families"] == "CS-01"
    assert (f"every check of C3 and C4, {fv['mg.iface.cs01.c3']} of the 14 of each on the correction's interface "
            "(a TypeError on `strip_trailing_zero`") in flat
    assert "## Violators, not near misses" in LIMITATIONS_MD.read_text(encoding="utf-8") and "Gross negatives" not in flat
