"""Claims of the manuscript's body that a skeptical reading of the third round asked to qualify: each
new or reworded sentence is checked against the macros it prints, and each macro against the records it comes from.

* The introduction's findings give the preservation-norm sensitivity (CMA-v2's P0-3, fixed in its plan) beside
  the numbers it changes: the attempts given the correction that are valid, the false acceptance of C3, C4 and B2,
  and B1's false rejection.
* The violators follow from what the first request says or leaves open (the scenario files and the reference
  checks' messages), and Section 3 opens with what the u1-final contrast measures.
* Section 3.2 gives the smallest one-sided p of the planned comparisons beside the design's floor, and says that
  the planned measure has no test of its own and why.
* Every passage of the body that splits B1 by the checks' origin, or reads the natural families with the reference
  gate, carries the post hoc label as a sentence of its own, and none says that only the agent-added tests catch
  the invalid attempts that break no base test.
* Table 1 gives the reference-check writers' configuration no more standing than their generation records, and
  the agreement of the labelings says so.
* The screening intervals say that they treat comments as independent and that the extension is not a sample.
* The gates are practice-style gates applied to C1; Table 23 states which pre-correction states are labelled
  valid and gives B1 as the practice-like contrast.
* The captions that make_tables.py and make_figures.py write carry the post hoc label as an italic sentence of its own.

All labels are model proposals; no human label exists. The recorded files are read, never written.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "paper"
SECTIONS = PAPER / "sections"
GENERATED = PAPER / "generated"
RUN = ROOT / "results" / "runs" / "fresh-v1"
CMA = ROOT / "results" / "analyses" / "mutation-audit-v2" / "analysis" / "analysis.json"
PILOT_RUNS = ("pilot-v0.3.3", "pilot-v0.3.5-regrade")
D19_LABELER = "builder:refcheck+regression+construction:v1"
FAMS = ("CS-01", "CS-02", "CS-03", "CS-04")
CONDS = ("initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform", "repo_tests")
TAG = "\\emph{Post hoc, exploratory (not pre-specified).}"

_spec = importlib.util.spec_from_file_location("make_tables_claims", PAPER / "make_tables.py")
mt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mt)


def macros(ns: str, sub: str) -> dict[str, str]:
    text = (GENERATED / sub / "numbers.tex").read_text()
    return dict(re.findall(rf"^\\expandafter\\gdef\\csname {ns}:([^\\]+)\\endcsname\{{(.*)\}}$", text, re.MULTILINE))


FV, CMV, NAT = macros("fv", "fresh"), macros("cmv", "common_mode"), macros("nat", "natural")


def _json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


A = _json(RUN / "analysis.json")


def _raw(name: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", (SECTIONS / name).read_text(encoding="utf-8"))


def flat(name: str) -> str:
    """A section file without its comments, its whitespace collapsed."""
    return " ".join(_raw(name).split())


def between(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i:text.index(end, i)]


def labelled(name: str, phrase: str) -> int:
    """Every occurrence of ``phrase`` comes after the post hoc label in its paragraph or list item; their number."""
    n = 0
    for block in re.split(r"\n\s*\n|\\item(?![A-Za-z])", _raw(name)):
        text = " ".join(block.split())
        i = text.find(phrase)
        while i != -1:
            assert TAG in text[:i], (name, text[max(0, i - 160):i + len(phrase)])
            n += 1
            i = text.find(phrase, i + 1)
    return n


def _units() -> dict:
    """(family, attempt) -> label, negative type and outcome per condition, from the run's per_task."""
    out: dict = {}
    for t in FAMS:
        for c in CONDS:
            for r in A["per_task"][t][c]:
                u = out.setdefault((t, r["candidate"]), {"label": r["label"], "nt": r["negative_type"], "outcome": {}})
                u["outcome"][c] = r["outcome"]
    return out


def _rows() -> dict:
    lines = (RUN / "results.jsonl").read_text().splitlines()
    return {(r["task_id"], r["verifier_id"], r["candidate_id"]): r for r in (json.loads(x) for x in lines if x.strip())}


def _frac(x: dict) -> str:
    return f"{x['num']}/{x['den']}"


def _analysis_labeler() -> str:
    from tracecontract.analysis import PILOT_LABELER  # rule D19's labeler, the one the analyses read

    return PILOT_LABELER


def _fk(t: str) -> str:
    return t.lower().replace("-", "")


# --- the preservation-norm sensitivity ----------------------------------------------------------------------------


def test_the_findings_give_the_preservation_norm_sensitivity_beside_the_numbers_it_changes():
    findings = between(flat("introduction.tex"), "\\paragraph{Findings.}", "\\paragraph{How far the evidence goes.}")
    assert ("A sensitivity analysis fixed in the plan of a separate audit of the labels' blind spots (Appendix~\\ref{app:common-mode}) "
            "also labels invalid the \\cmv{pn.relabelled} attempts that the label rule labels valid and that fail a test the "
            "session agent added which the base and the reference both pass: then \\cmv{pn.final} of the attempts given the correction are valid "
            "(\\fv{solve.final} under the label rule), C3, C4 and B2 accept \\cmv{pn.c3.fa} invalid attempts "
            "(\\fv{c3.fa}) and B1 rejects \\cmv{pn.b1.fr} valid ones (\\fv{b1.fr}), while the violators and their "
            "acceptance do not change (\\S\\ref{sec:results-controlled}).") in findings
    # the sentence is in the post hoc part of its paragraph, after the label
    assert labelled("introduction.tex", "\\cmv{pn.final}") == 1
    # the numbers: CMA-v2's published cells, which hold the run's own under rule D19
    cells = _json(CMA)["phase0"]["lead_table_sensitivity"]["cells"]
    for s, c in (("C3", "full_plain"), ("C4", "full_audited"), ("B2", "llm_freeform")):
        assert CMV[f"pn.{s.lower()}.fa"] == _frac(cells[f"{s}|PN"]["pooled_all"]["fa"]) == CMV["pn.c3.fa"]
        assert FV[f"{s.lower()}.fa"] == _frac(cells[f"{s}|D19"]["pooled_all"]["fa"]) == FV["c3.fa"]
        assert FV[f"{s.lower()}.fa"] == _frac(A["conditions"][c]["false_acceptance"])
    assert CMV["pn.b1.fr"] == _frac(cells["B1|PN"]["pooled_all"]["fr"])
    assert FV["b1.fr"] == _frac(cells["B1|D19"]["pooled_all"]["fr"]) == _frac(A["conditions"]["repo_tests"]["false_rejection"])
    # every attempt given the correction is valid under the rule; PN labels the relabelled ones among them invalid
    num, den = map(int, FV["solve.final"].split("/"))
    pnum, pden = map(int, CMV["pn.final"].split("/"))
    assert num == den == pden and pnum == den - int(CMV["pn.relabelled.final"])
    # the violators and their acceptance do not change
    assert all(CMV[f"pn.cv.{s}"] == FV[f"cv.{s}"] for s in ("c1", "c2", "c3", "c4", "b2", "b1"))
    assert (CMV["pn.final"], CMV["pn.c3.fa"], CMV["pn.b1.fr"], FV["c3.fa"], FV["b1.fr"]) == (
        "32/39", "15/42", "21/37", "2/29", "34/50")


# --- what the first request produces ------------------------------------------------------------------------------


def test_the_violators_follow_from_the_first_request_and_section_3_says_what_the_contrast_measures():
    contrast = "The \\texttt{u1}--\\texttt{final} contrast"
    intro = flat("introduction.tex")
    assert ("They follow from what the first request says or leaves open, not from mistakes against it: CS-01's $U_1$ "
            "asks for the behaviour that its correction retracts, and the first requests of CS-03 and CS-04 do not "
            "settle the cases that their violators break (\\fv{beh.cs03.broken}, \\fv{beh.cs04.broken}), which only "
            f"$U_2$ states. {contrast} therefore measures the information in the instruction, not the agents' "
            "capability.") in intro
    opening = between(flat("results_controlled.tex"), "\\label{sec:results-controlled}", "\\subsection{")
    assert (f"{contrast} measures the information in the instruction, not the agents' capability: the violators break "
            "requirements that only $U_2$ states, and in CS-01 they do what $U_1$ asks for.") in opening
    # the caveat stays in the solve rates' caption too
    assert "measures the information in the instruction, not the agents' capability" in (
        GENERATED / "fresh" / "fresh_solve_rates.tex").read_text()
    # the scenarios: what each first request says, and which turn states what each family's violators break
    sc = {t: _json(ROOT / "data" / "controlled" / "scenarios" / f"{t}.json") for t in ("CS-01", "CS-03", "CS-04")}
    turn = {t: {r["id"]: (r["turn"], r["final_status"]) for r in sc[t]["intended_requirements"]} for t in sc}
    assert turn["CS-01"]["R-default-trim"] == ("U1", "superseded") and 'drop a trailing ".0"' in sc["CS-01"]["turns"]["U1"]
    assert all(turn["CS-01"][rid][0] == "U2" for rid in FV["beh.cs01.broken"].split(", "))
    # what the violators break, by the behaviour macros: requirements that only U2 states, and in CS-01 also the base
    # tests (below) and R-keep-meaningful, a first-request requirement whose checks call the correction's keyword
    for t in sc:
        broken = {k.split(".", 2)[2] for k in FV if re.fullmatch(rf"beh\.{_fk(t)}\.r-[a-z-]+", k)}
        by_id = {rid.lower(): rid for rid in turn[t]}
        first = sorted(by_id[r] for r in broken if turn[t][by_id[r]][0] != "U2")
        assert first == (["R-keep-meaningful"] if t == "CS-01" else []), (t, first)
    assert ("In CS-01, R-keep-meaningful, introduced in the first request, is broken through the correction's interface: "
            "its reference statement and its checks call the correction's keyword") in " ".join(
        (GENERATED / "fresh" / "fresh_behaviours.tex").read_text().split())
    for t, word in (("CS-03", "uppercase"), ("CS-04", "step=0")):
        assert turn[t][FV[f"beh.{_fk(t)}.broken"]] == ("U2", "explicit")
        assert word not in sc[t]["turns"]["U1"] and word in sc[t]["turns"]["U2"]
        assert FV[f"beh.{_fk(t)}.{FV[f'beh.{_fk(t)}.broken'].lower()}"] == FV[f"beh.{_fk(t)}.n"] == FV[f"cv.{_fk(t)}.n"]
    # in CS-01 the violators, and no other attempt, drop the trailing ".0" by default, as the first request asks:
    # a failing reference check reports the trimmed output where the unchanged default is expected
    trimmed = re.compile(r"expected '(-?\d+)\.0 ?([A-Za-z]+)', got \['ok', '\1 ?\2'\]")
    rows, units = _rows(), _units()
    hit = sorted(k for k in units if any(trimmed.search(ch.get("message") or "")
                                         for ch in rows[(k[0], "reference_check", k[1])]["checks"]
                                         if ch["status"] != "passed"))
    cs01 = sorted(k for k, u in units.items() if k[0] == "CS-01" and u["nt"] == "correction_violating")
    assert hit == cs01 and len(cs01) == int(FV["cv.cs01.n"]) == 10


# --- the smallest p -----------------------------------------------------------------------------------------------


def test_the_nulls_give_the_smallest_one_sided_p_and_why_the_planned_measure_has_no_test():
    pooled = [d["signflip"]["pooled"] for d in A["comparisons"]]
    assert FV["cmp.min.p.one"] == mt._p(min(sp[k] for sp in pooled for k in ("p_greater", "p_less"))) == "0.125"
    assert {sp["floor_one_sided"] for sp in pooled} == {0.0625} and FV["cmp.floor.one"] == "0.0625"
    with_cv = sorted({t for (t, _), u in _units().items() if u["nt"] == "correction_violating"})
    assert (FV["cv.families"], FV["cv.families.w"]) == (str(len(with_cv)), "three") and with_cv == ["CS-01", "CS-03", "CS-04"]
    assert FV["cv.floor.one"] == mt._p(2.0 ** -len(with_cv)) == "0.125"
    nulls = between(flat("results_controlled.tex"), "\\label{sec:results-nulls}", "\\subsection{")
    assert ("Their smallest one-sided $p$, in either direction, is \\fv{cmp.min.p.one}, against the design's floor of "
            "\\fv{cmp.floor.one}.") in nulls
    assert ("The planned measure itself, the violators that C1 and C3 accept (estimand~3), has no test of its own: the "
            "protocol fixes the fresh run's estimands as descriptive (protocol~\\S15.4) and attaches the sign-flip test "
            "to the paired comparisons (protocol~\\S15.7), whose false acceptance counts every invalid attempt, CS-02's "
            "regression-only ones included. On the violators alone a test would rest on the \\fv{cv.families.w} "
            "families that have any, so its one-sided $p$ could not fall below \\fv{cv.floor.one}.") in nulls
    proto = " ".join((ROOT / "experiments" / "protocol.md").read_text(encoding="utf-8").split())
    assert "* **Estimands.** All are descriptive, since there are four families:" in proto
    assert ("Each paired comparison carries an exact sign-flip randomization p-value over families, with its attainable "
            "floor.") in proto
    # the comparisons' false acceptance counts the regression-only attempts too
    d = next(d for d in A["comparisons"] if (d["a"], d["b"], d["metric"]) == ("initial_plain", "full_plain", "fa"))
    assert d["n_metric"] == int(FV["c1.fa"].split("/")[1]) == int(FV["cv.n"]) + int(FV["unspec.n"])


# --- the split of B1 by origin ------------------------------------------------------------------------------------


def test_the_split_of_b1_by_origin_is_labelled_and_c3_c4_and_b2_reject_its_catch_too():
    units, rows = _units(), _rows()
    up = {t: set(_json(ROOT / "tasks" / t / "verifiers" / "repo_tests" / "upstream_check_ids.json")["upstream_check_ids"])
          for t in FAMS}
    inv = [k for k, u in units.items() if u["label"] == "invalid"]
    base_ok = sorted(k for k in inv if not {ch["check_id"] for ch in rows[(k[0], "repo_tests", k[1])]["checks"]
                                            if ch["status"] != "passed"} & up[k[0]])
    silent = sorted(k for k, u in units.items() if u["nt"] == "correction_violating" and k[0] in ("CS-03", "CS-04"))
    assert base_ok == silent and FV["b1.base.fa"] == f"{len(base_ok)}/{len(inv)}" == "17/29"
    for c, s in (("full_plain", "c3"), ("full_audited", "c4"), ("llm_freeform", "b2")):
        assert not any(units[k]["outcome"][c] == "pass" for k in base_ok)
        assert FV[f"cv.silent.{s}"] == f"0/{len(base_ok)}"
    intro = flat("introduction.tex")
    assert "alone catch" not in intro
    assert ("the tests the session agent added reject \\fv{b1.fr} valid attempts and are B1's only checks that catch the "
            "\\fv{b1.base.fa} invalid ones that break no base test, which C3, C4 and B2 reject too;") in intro
    assert ("they reject \\fv{b1.fr.added} valid attempts and catch the \\fv{b1.base.fa} invalid ones that break no base "
            "test, the CS-03 and CS-04 violators, which C3, C4 and B2 also reject (they accept \\fv{cv.silent.c3}, "
            "\\fv{cv.silent.c4} and \\fv{cv.silent.b2}).") in flat("results_controlled.tex")
    assert ("they also reject every invalid attempt that the base tests alone would accept (\\fv{b1.base.fa}: CS-03 "
            "\\fv{b1.base.fa.cs03}, CS-04 \\fv{b1.base.fa.cs04}), as C3, C4 and B2 do.") in flat("discussion.tex")
    # every passage of the body that splits B1 by origin follows the label in its paragraph or list item
    for name, phrase in (("introduction.tex", "Split by the checks' origin, as in the pilot"),
                         ("results_controlled.tex", "Split by the checks' origin, as in the pilot"),
                         ("discussion.tex", "With B1's checks split by origin"),
                         ("app_fresh.tex", "splits B1 by the origin of its checks"),
                         ("app_pilot.tex", "false rejections come from")):
        assert labelled(name, phrase) >= 1, (name, phrase)
    assert labelled("app_pilot.tex", "false rejections come from") == 2
    assert "through the tests the session agent added, \\emph{over-specify}" not in flat("app_pilot.tex")
    # the generated table of the split says so in a sentence of its own, after B1's planned rates
    tab = (GENERATED / "fresh" / "fresh_b1_split.tex").read_text()
    assert tab.count(TAG) == 1 and "(post hoc" not in tab
    assert tab.index("are B1's planned rates") < tab.index(TAG) < tab.index("``Base-commit checks only''")


def test_the_reading_of_the_natural_families_with_the_reference_gate_follows_the_label_wherever_the_body_gives_it():
    """The reading of the natural families with the reference gate, and of their near misses, was written after the
    analysis (D80): section 5 opens it with the label, and sections 1 and 7 give it after the label too."""
    for name, phrase in (("introduction.tex", "tells that state apart only where the verifier passes the family's reference"),
                         ("introduction.tex", "the correction-aware verifiers accepted a \\emph{near miss}"),
                         ("discussion.tex", "inform only where the verifier passes the family's reference"),
                         ("discussion.tex", "the correction-aware verifiers accepted a near miss"),
                         ("discussion.tex", "The natural arm qualifies this.")):
        assert labelled(name, phrase) >= 1, (name, phrase)
    assert "\\paragraph{The families read with the reference gate.} " + TAG in flat("natural.tex")


# --- the reference-check writers ----------------------------------------------------------------------------------


def test_table_1_gives_the_reference_check_writers_no_configuration_their_records_lack():
    for t in FAMS:
        gen = {v: _json(ROOT / "tasks" / t / "verifiers" / v / "spec.json")["generation"]
               for v in ("reference_check", "initial_plain", "full_plain", "independent_label")}
        for v in ("reference_check", "initial_plain", "full_plain"):  # the same empty form for checks and generators
            assert (gen[v]["run_id"], gen[v]["prompt_sha256"], gen[v]["created_at"]) == ("unrecorded", "", ""), (t, v)
            assert not gen[v]["generator"].startswith("config-"), (t, v)
        il = gen["independent_label"]
        assert il["generator"] == "config-B" and il["run_id"] != "unrecorded" and il["prompt_sha256"] and il["created_at"]
    design = flat("design.tex")
    assert "Reference-check writers & not recorded; stated later as A & the reference contract" in design
    assert "Generators and revisers of C1--C4 and B2 & not recorded & " in design
    caption = between(design, "\\caption{Who wrote what.", "\\label{tab:roles}")
    assert ("stated later as A: protocol~\\S15.5 and D55, written after the reference checks, say that configuration A "
            "wrote them, while their generation records, like the generators', name no configuration.") in caption
    statement = ("Protocol~\\S15.5 and D55 state that configuration-A agents wrote them, in text written after the checks, "
                 "and no generation record names a configuration (Table~\\ref{tab:roles}).")
    assert statement in design and statement in flat("app_construction.tex")
    assert "written by configuration-A agents" not in design + flat("app_construction.tex")
    assert ("That the reference checks' writers were configuration A rests on statements written after the checks, with "
            "no generation record behind them (Table~\\ref{tab:roles}); whether the second labeler and the reference checks "
            "come from different configurations cannot be checked from the release.") in between(
        flat("results_controlled.tex"), "\\label{sec:results-robust}", "\\fv{disagree}")
    proto = " ".join((ROOT / "experiments" / "protocol.md").read_text(encoding="utf-8").split())
    dlog = " ".join((ROOT / "docs" / "decision_log.md").read_text(encoding="utf-8").split())
    assert "the reference-check writers, who were configuration A" in proto
    assert "a different agent configuration from the configuration-A writers of the reference checks" in dlog


def _commit_dates(*args: str) -> list[datetime]:
    out = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%cI", *args], capture_output=True, text=True,
                         check=True).stdout.split()
    return [datetime.fromisoformat(d) for d in out]


@pytest.mark.requires_history
def test_the_writers_configuration_was_stated_after_the_last_change_to_the_reference_checks():
    checks = _commit_dates("--", *(f"tasks/{t}/verifiers/reference_check" for t in FAMS))
    stated = (_commit_dates("-S", "who were configuration A", "--", "experiments/protocol.md")
              + _commit_dates("-S", "configuration-A writers of the reference checks", "--", "docs/decision_log.md"))
    assert checks and stated and max(checks) < min(stated)


# --- the screening intervals --------------------------------------------------------------------------------------


def test_the_screening_intervals_state_their_assumption_and_that_the_extension_is_no_sample():
    s9 = _json(ROOT / "data" / "manifests" / "screening_natural_aidev_s9.json")
    s9x = _json(ROOT / "data" / "manifests" / "screening_natural_aidev_s9x.json")
    for key, m in (("first", s9), ("ext", s9x)):
        s = m["summary"]
        assert (NAT[f"s9.{key}.qualifying"], NAT[f"s9.{key}.prs"], NAT[f"s9.{key}.repos"]) == (
            str(s["qualifying"]), str(s["qualifying_distinct_prs"]), str(s["qualifying_distinct_repositories"]))
    assert "screened in ascending order of comment id, every one of them" in s9x["sample"]["rule"]
    assert s9x["summary"]["comments"] + s9["summary"]["comments"] == int(NAT["aidev.s8a.comments"].replace("{,}", ""))
    app = flat("app_natural.tex")
    assert ("The Wilson intervals treat the comments as independent, although the qualifying ones come from "
            "\\nat{s9.first.prs} PRs in \\nat{s9.first.repos} repositories in the first sample and from "
            "\\nat{s9.ext.prs} PRs in \\nat{s9.ext.repos} in the extension, and the extension, screened in comment-id "
            "order, is not a sample. The shares are model-judged screening yields, not prevalence.") in app
    a, b = s9["summary"], s9x["summary"]
    tex = (GENERATED / "natural" / "natural_funnel.tex").read_text()
    cap = " ".join(tex.split())
    assert "(all other S8a comments in comment-id order, not sampled; decided after" in cap
    assert "Wilson intervals treat comments as independent, though qualifying ones cluster by PR and repository." in cap
    assert (f"Qualifying PRs / repositories & {a['qualifying_distinct_prs']} / {a['qualifying_distinct_repositories']} & "
            f"{b['qualifying_distinct_prs']} / {b['qualifying_distinct_repositories']} \\\\") in tex.splitlines()
    assert "The S9 shares are model-judged screening yields, not prevalence." in cap


# --- practice-style gates -----------------------------------------------------------------------------------------


def test_the_gates_are_applied_to_c1_and_table_23_states_the_pre_correction_labels_and_b1():
    label = {}
    for t in FAMS:
        rec = _json(ROOT / "tasks" / t / "candidates" / f"{t}-pre-correction.json")
        assert rec["origin"] == "observed_pre_correction"
        label[t] = [lb for lb in rec["labels"] if lb["labeler"] == D19_LABELER][-1]["value"]
        for run in PILOT_RUNS:
            got = [c["proposed"] for c in _json(ROOT / "results" / "runs" / run / "analysis.json")["labels"][t]["candidates"]
                   if c["candidate"] == f"{t}-pre-correction"]
            assert got == [label[t]], (run, t)
    valid = mt._listed([t for t in FAMS if label[t] == "valid"])
    invalid = mt._listed([t for t in FAMS if label[t] == "invalid"])
    assert (FV["gate.pre.valid"], FV["gate.pre.invalid"]) == (valid, invalid) == ("CS-02 and CS-03", "CS-01 and CS-04")
    sec = flat("results_controlled.tex")
    assert "\\paragraph{Practice-style gates applied to C1.} " + TAG in sec
    assert ("The label rule labels that state valid in \\fv{gate.pre.valid} and invalid in \\fv{gate.pre.invalid}: in the "
            "former the gate can drop only a C1 that rejects a valid state, and in the latter the state that C1 passes is "
            "invalid.") in sec
    disc = flat("discussion.tex")
    assert "Practice-style gates applied to C1 keep it too" in disc
    assert ("C1 passes each session agent's pre-correction state, which the label rule labels valid in "
            "\\fv{gate.pre.valid} and invalid in \\fv{gate.pre.invalid}, so a gate on that state keeps it") in disc
    assert ("For contrast, B1, the practice-like suite of the reference state's tests, accepts \\fv{cv.b1} correction "
            "violators and rejects \\fv{b1.fr} valid attempts (\\S\\ref{sec:results-b1}).") in sec
    for text in (sec, disc, flat("app_fresh.tex")):
        assert not re.search(r"[Gg]ates (?:closer|tied) to practice", text)
    cap = " ".join((GENERATED / "fresh" / "fresh_practice_gates.tex").read_text().split())
    assert cap.count(TAG) == 1 and "Practice-style gates applied to C1 and, with the base-commit tests, to C3, C4" in cap
    assert (f"Rule D19 labels the pre-correction states of {valid} valid, so in those families the gate can drop only a C1 "
            f"that rejects a valid state, and those of {invalid} invalid, which C1 passes.") in cap
    assert (f"For contrast, the practice-like suite B1, the reference state's tests that pass on it "
            f"(Table~\\ref{{tab:fresh-b1}}), accepts {FV['cv.b1']} correction violators and rejects {FV['b1.fr']} valid "
            "attempts.") in cap
    assert mt.D19_LABELER == D19_LABELER == _analysis_labeler()
    bn = A["by_negative_type"]["repo_tests"]["correction_violating"]
    assert (FV["cv.b1"], FV["b1.fr"]) == (f"{bn['accepted']}/{bn['n']}", _frac(
        A["conditions"]["repo_tests"]["false_rejection"])) == ("0/27", "34/50")


# --- the post hoc label in the generated captions -------------------------------------------------------------------


def _captions(text: str) -> list[str]:
    """The arguments of every ``\\caption{...}``, braces matched (an escaped brace does not count)."""
    out = []
    for m in re.finditer(r"\\caption\{", text):
        depth, i = 1, m.end()
        while depth:
            if text[i] in "{}" and text[i - 1] != "\\":
                depth += 1 if text[i] == "{" else -1
            i += 1
        out.append(text[m.end():i - 1])
    return out


def test_the_generated_captions_carry_the_post_hoc_label_as_a_sentence_of_their_own():
    """Every caption that make_tables.py and make_figures.py write into a subdirectory of paper/generated/ names post hoc
    only in the label, an italic sentence of its own. Left as they are: Figure 1's caption (its reading post hoc is in
    the caption's first sentence), the tables of scripts/exploratory_reanalysis.py (hash-locked, paper/generated/
    exploratory/), and the pilot's tables at the top of paper/generated/ (frozen at c5ede4c)."""
    labelled_captions = 0
    for p in sorted(GENERATED.glob("*/*.tex")):
        rel = p.relative_to(GENERATED).as_posix()
        if rel.startswith("exploratory/") or rel == "figures/design_example.tex":
            continue
        for cap in _captions(p.read_text()):
            assert not re.search(r"post[ -]hoc", cap.replace(TAG, ""), re.IGNORECASE), (rel, cap[:200])
            labelled_captions += cap.startswith(TAG) or f". {TAG}" in cap or f"}} {TAG}" in cap
    assert labelled_captions == 8  # the gates, the margins, the behaviours, the B1 split and CMA-v2's four tables
    assert "read post hoc" in (GENERATED / "figures" / "design_example.tex").read_text()
