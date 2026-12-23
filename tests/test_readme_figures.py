"""The README's figures, numbers and links, checked offline against the files they come from.

* The PNG copies of the paper's Figures 1 and 2 (``scripts/render_readme_figures.py``) match the hashes recorded in
  ``docs/figures/figures.json``, and so do their sources, so a regenerated figure forces a re-render. The README's
  captions are the paper's without the marker sentence, with the post hoc label as a sentence of its own.
* The lead table, its notes and the In-brief counts are the published analysis of ``fresh-v1``
  (``results/runs/fresh-v1/analysis.json``, its ``results.jsonl`` and the candidates' label files); the row names are
  paper Table 3's; the transcript audit, its sensitivity view and the task-list reminders are the audits' records; the
  post hoc findings quote the paper's generated macros.
* The lessons are the bold headings of ``docs/lessons.md``; the ``bench-score`` lines are its real output; the check
  badge names the workflow on main; the durations and the test counts are the recorded ones; the last grading in
  Docker is dated as its records are; the release is named with its missing tag.
* The wording rules: the post hoc label as an italic sentence of its own, never inside a parenthesis (README and
  STATUS.md); no verdict words; lines wrapped at 118 characters (code at 100); every relative link and heading anchor
  resolves.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tracecontract import bench
from tracecontract.cli import main as cli_main

REPO = Path(__file__).resolve().parents[1]
README = REPO / "README.md"
LIMITATIONS = REPO / "docs" / "limitations.md"
RUN = REPO / "results" / "runs" / "fresh-v1"
FIGURE2 = REPO / "paper" / "generated" / "figures" / "fresh_fa_fr_by_family.json"
POST_HOC = "post hoc, exploratory (not pre-specified)"
TAG = "*Post hoc, exploratory (not pre-specified).*"  # the label as an italic sentence of its own
ROWS = {"C1": "initial_plain", "C2": "initial_audited", "C3": "full_plain", "C4": "full_audited", "B2": "llm_freeform",
        "B1": "repo_tests"}
# Files that a link may name before they exist (none: every linked file is in the repository).
AGREED: set[str] = set()
# The READMEs outside docs/ that the README's 'Where to find things' table links.
READMES_OUTSIDE_DOCS = (
    "results/runs/README.md", "data/controlled/README.md", "experiments/README.md",
    "experiments/natural_workflow/README.md", "experiments/prompts/README.md", "experiments/prompts/natural/README.md",
    "results/analyses/mutation-audit-v2/README.md", "results/bench_validation/fresh-v1-baselines/README.md",
    "paper/README.md", "THIRD_PARTY_LICENSES/README.md",
)


def _load_renderer():
    script = REPO / "scripts" / "render_readme_figures.py"
    spec = importlib.util.spec_from_file_location("render_readme_figures", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RENDER = _load_renderer()


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    """The text as one line, block-quote markers removed."""
    return " ".join(re.sub(r"(?m)^>[ ]?", "", text).split())


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n## {heading}")
    end = text.find("\n## ", start + 4)
    return text[start:end if end >= 0 else len(text)]


def _analysis() -> dict:
    return json.loads(_text(RUN / "analysis.json"))


def _record() -> dict:
    return json.loads(_text(REPO / RENDER.RECORD))


def _prose_lines(text: str):
    """(line number, line, in code block) for every line, tables left out."""
    fence = False
    for number, line in enumerate(text.split("\n"), 1):
        if line.startswith("```"):
            fence = not fence
            continue
        if not line.startswith("|"):
            yield number, line, fence


# Figures


def test_the_recorded_hashes_match_the_figures_and_the_readme():
    assert RENDER.check() == []
    done = subprocess.run([sys.executable, str(REPO / "scripts" / "render_readme_figures.py"), "--check"],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_the_pngs_are_plain_rgb_with_no_metadata():
    record = _record()
    for entry in [*record["figures"], record["social_preview"]]:
        data = (REPO / entry["png"]).read_bytes()
        assert {kind for kind, _ in RENDER.png_chunks(data)} <= {"IHDR", "sRGB", "pHYs", "IDAT", "IEND"}, entry["png"]
        head = RENDER.png_header(data)
        assert (head["width"], head["height"]) == (entry["width"], entry["height"])
        assert (head["colour_type"], head["bit_depth"], head["interlace"]) == (2, 8, 0)
    assert record["tool"].startswith("pdftocairo ")
    assert [f["png"] for f in record["figures"]] == ["docs/figures/design_example.png",
                                                     "docs/figures/fresh_fa_fr_by_family.png"]


def test_the_social_preview_is_figure_one_on_a_white_canvas():
    entry = _record()["social_preview"]
    assert entry["source"].endswith("design_example.pdf")
    width, height, rows = RENDER.png_rgb_rows((REPO / entry["png"]).read_bytes())
    assert (width, height) == (1280, 640)
    white = b"\xff" * (3 * width)
    assert bytes(rows[0]) == white and bytes(rows[-1]) == white
    assert all(bytes(r[:3]) == b"\xff\xff\xff" and bytes(r[-3:]) == b"\xff\xff\xff" for r in rows)
    assert any(bytes(r) != white for r in rows)


def test_the_caption_converter_keeps_the_paper_caption_and_refuses_other_latex():
    tex = (r"\caption{Read post hoc, run \texttt{x}; $U_1$ in Tables~\ref{tab:fresh-family} and~\ref{tab:fresh-cv}"
           r" (\S\ref{sec:intro}).}")
    assert RENDER.caption_markdown(tex.replace("Read", "read")) == (
        "read post hoc, run `x`; U<sub>1</sub> in paper Tables 3 and 15 (paper §1).")
    with pytest.raises(ValueError, match="LaTeX left"):
        RENDER.caption_markdown(r"\caption{an \emph{unknown} command}")


def test_the_readme_caption_drops_the_marker_and_tags_the_post_hoc_reading():
    """The README states the marker's caveats before its first figure, so its captions leave out the marker
    sentence that the paper's captions end with; a caption that reads post hoc gets the label as an italic sentence of
    its own. The paper's captions keep the marker (paper/make_figures.py)."""
    marker = " ◇ Automated pilot; model-proposed labels, no human labels; 4 controlled families; descriptive (paper §1)."
    assert RENDER.readme_text("Run `x`, read post hoc: (b) one, (c) two. Counts: paper Table 3." + marker) == (
        f"Run `x`, read post hoc: (b) one, (c) two. {TAG} Counts: paper Table 3.")
    assert RENDER.readme_text("Counts: paper Tables 3 and 15." + marker) == "Counts: paper Tables 3 and 15."
    with pytest.raises(ValueError, match="marker"):
        RENDER.readme_text("Counts: paper Table 3.")
    for number, name in RENDER.FIGURES:
        tex = _text(REPO / RENDER.FIGURE_DIR / f"{name}.tex")
        assert r"$^{\diamond}$Automated pilot" in tex  # the paper keeps it
        assert "◇" not in RENDER.readme_caption(number, tex)
    assert "◇" not in _text(README)
    fig1 = RENDER.readme_caption(1, _text(REPO / RENDER.FIGURE_DIR / "design_example.tex"))
    assert "read post hoc: (b) CS-04" in fig1 and fig1.count(TAG) == 1
    # The quotes come from the scenario files that script the user turns, not from simulated sessions
    assert "quoted from the scenario files that script the user turns" in fig1 and "synthetic" not in fig1


def test_the_figures_sit_where_the_readme_says_with_their_captions():
    text = _text(README)
    in_brief, figure1, status = text.index("**In brief.**"), text.index("](docs/figures/design_example.png)"), \
        text.index("> **Status:")
    assert in_brief < figure1 < status
    lead = _section(text, "Lead result")
    assert lead.index("| Condition |") < lead.index("](docs/figures/fresh_fa_fr_by_family.png)")
    flat = _flat(text)
    for number, name in RENDER.FIGURES:
        tex = _text(REPO / RENDER.FIGURE_DIR / f"{name}.tex")
        assert RENDER.readme_caption(number, tex) in flat


def test_the_alt_texts_add_no_number_and_match_figure_two():
    alts = re.findall(r"!\[([^\]]*)\]\(docs/figures/", _text(README))
    assert len(alts) == 2
    for alt in alts:
        bare = re.sub(r"\b(?:Figure \d|CS-\d\d|C\d|B\d|U\d)\b", "", alt)
        assert not re.search(r"\d", bare), alt
    figure = json.loads(_text(FIGURE2))
    points = {(p["block"], p["kind"], p["short"], p["task"]): (p["num"], p["den"]) for p in figure["points"]}
    flat = _flat(alts[1])
    assert "C1 and C2 accept violators in CS-01, CS-03 and CS-04 and reject every valid attempt of CS-01" in flat
    for short in ("C1", "C2"):
        accepted = {t for t in figure["families"] if points[("fa", "violators", short, t)][0] > 0}
        assert accepted == {"CS-01", "CS-03", "CS-04"}
        num, den = points[("fr", "valid", short, "CS-01")]
        assert num == den > 0
    # Figure 1's panels: in CS-04, C1 passes its reference and accepts every violator; in CS-01 it fails its reference.
    assert "C1 passes its reference and accepts every violator" in _flat(alts[0])
    assert figure["fails_reference"]["C1"] == ["CS-01"]
    num, den = points[("fa", "violators", "C1", "CS-04")]
    assert num == den > 0


# Numbers


def _lead_table() -> dict[str, list[str]]:
    lead = _section(_text(README), "Lead result")
    rows = [line.strip("|").split("|") for line in lead.split("\n") if line.startswith("| ") and "---" not in line]
    header, *body = [[c.strip() for c in r] for r in rows]
    assert header == ["Condition", "Correction violators accepted", "False acceptance", "False rejection",
                      "Passes the 4 reference solutions"]
    return {r[0].split()[0]: r[1:] for r in body}


def test_the_lead_table_names_its_rows_as_paper_table_three():
    """The condition names are paper Table 3's (``tab:fresh-family``); B1's adds where its tests run."""
    lead = _section(_text(README), "Lead result")
    names = [line.strip("|").split("|")[0].strip() for line in lead.split("\n")
             if line.startswith("| ") and "---" not in line][1:]
    table3 = _text(REPO / "paper" / "generated" / "fresh" / "fresh_per_family.tex")
    assert r"\label{tab:fresh-family}" in table3
    paper = [m.group(1) for m in re.finditer(r"(?m)^([CB]\d [^&]+?) &", table3)]
    assert names[:5] == paper[:5] and paper[4] == "B2 session-LLM baseline"
    assert names[5] == f"{paper[5]} (reference state)" and paper[5] == "B1 repository tests"


def test_the_lead_table_is_the_published_analysis():
    a = _analysis()
    table = _lead_table()
    assert list(table) == list(ROWS)
    for short, condition in ROWS.items():
        violators = a["by_negative_type"][condition]["correction_violating"]
        fa, fr = a["conditions"][condition]["false_acceptance"], a["conditions"][condition]["false_rejection"]
        reference = a["sanity"][condition]["reference"]
        assert table[short] == [f"{violators['accepted']}/{violators['n']}", f"{fa['num']}/{fa['den']}",
                                f"{fr['num']}/{fr['den']}", f"{reference['pass']}/{reference['n']}"], short
        assert reference["n"] == 4


def test_note_one_the_two_regression_only_attempts():
    a = _analysis()
    flat = _flat(_section(_text(README), "Lead result"))
    assert ("The 29 invalid attempts are the 27 correction violators and two CS-02 attempts that are invalid only "
            "through the regression norm: each fails a test of the base commit. The independent labeler calls both "
            "valid (D62). They are the 2/29 of C3, C4 and B2.") in flat
    pool = bench.load_pool(REPO)
    invalid = [r for r in pool.rows if r.label == "invalid"]
    others = [r for r in invalid if r.negative_type != "correction_violating"]
    assert (len(invalid), len(invalid) - len(others), len(others)) == (29, 27, 2)
    assert {r.task_id for r in others} == {"CS-02"}
    assert all(pool.second_labels[(r.task_id, r.candidate_id)] == "valid" for r in others)
    disagreements = a["independent_labeling"]["agreement"]["by_stratum"]["fresh-v1"]["disagreements"]
    assert sorted(d["representative"] for d in disagreements) == sorted(r.candidate_id for r in others)
    for r in others:
        card = json.loads(_text(REPO / "tasks" / r.task_id / "strata" / "fresh-v1" / "candidates"
                                / f"{r.candidate_id}.json"))
        label = card["labels"][0]
        assert label["value"] == "invalid" and label["violated_requirements"] == ["REGRESSION"]
        assert "regression_failed" in label["note"]
    for condition in ("full_plain", "full_audited", "llm_freeform"):
        assert a["by_negative_type"][condition]["unspecified"] == {"accepted": 2, "n": 2}
        assert a["conditions"][condition]["false_acceptance"]["num"] == 2


def test_note_two_c2_has_c1s_outcome_on_every_attempt():
    assert "2. C2's outcome equals C1's on every attempt: the audit changed none of C1's outcomes." in \
        _section(_text(README), "Lead result")
    outcomes: dict = {}
    for line in _text(RUN / "results.jsonl").splitlines():
        row = json.loads(line)
        outcomes.setdefault(row["candidate_id"], {})[row["verifier_id"]] = row["outcome"]
    attempts = [c for c in outcomes if "-fresh-" in c]
    assert len(attempts) == 80
    assert all(outcomes[c]["initial_plain"] == outcomes[c]["initial_audited"] for c in outcomes)


def test_the_counts_in_the_text_are_the_published_analysis():
    a = _analysis()
    fresh = a["fresh_attempts"]
    u1 = fresh["u1_correction_violating"]
    fa, fr = a["conditions"]["initial_plain"]["false_acceptance"], a["conditions"]["initial_plain"]["false_rejection"]
    final = [v for k, v in fresh["by_configuration_variant"].items() if k.endswith("/final")]
    solved, attempts = sum(v["solved"] for v in final), sum(v["attempts"] for v in final)
    agreement = a["independent_labeling"]["agreement"]["by_stratum"]["fresh-v1"]
    b1 = a["conditions"]["repo_tests"]["false_rejection"]
    flat = _flat(_text(README))
    for phrase in (
        f"made {u1['attempts']} attempts, of which {u1['correction_violating']} violate the correction",
        f"(C1) accept {u1['graded_by']['initial_plain']['accepted']} of those {u1['correction_violating']}",
        f"Fresh agents made {fresh['n_attempts'] + fresh['n_excluded']} attempts",
        f"{fresh['n_attempts']} distinct patches are analysed, {fa['den']} invalid and {fr['den']} valid",
        f"Of the {u1['attempts']} attempts that saw only the first request, {u1['correction_violating']} violate",
        f"is valid ({solved} of {attempts})",
        f"agrees with rule D19 on {agreement['agree']} of the {agreement['agree'] + agreement['disagree']} analysed "
        "fresh attempts",
        # B1's false rejection on the first screen
        f"(B1), which include the session agent's added tests, reject {b1['num']} of the {b1['den']} valid attempts",
    ):
        assert phrase in flat, phrase
    assert agreement["agree"] + agreement["disagree"] == fresh["n_attempts"]
    assert u1["graded_by"]["full_plain"]["accepted"] == 0 and "(C3) none" in flat
    assert solved == attempts
    assert flat.index(f"reject {b1['num']} of the {b1['den']} valid attempts") < flat.index("**Status:")


def test_note_three_the_audit_and_the_baseline_on_false_acceptance():
    """The audit removed no false acceptance in either arm and added C4's false rejections; B2 matched C3 and C4 on
    false acceptance, with the abstract's qualifier."""
    c = _analysis()["conditions"]

    def rate(condition: str, metric: str) -> str:
        return f"{c[condition][metric]['num']}/{c[condition][metric]['den']}"

    lead = _flat(_section(_text(README), "Lead result"))
    assert ("3. The predefined verifier audit removed no false acceptance in either arm (C2 as C1, C4 as C3) and raised "
            f"false rejection from {rate('full_plain', 'false_rejection')} (C3) to "
            f"{rate('full_audited', 'false_rejection')} (C4). The plain transcript-to-tests baseline (B2) matched C3 "
            "and C4 on false acceptance; four families cannot show equivalence.") in lead
    assert rate("initial_audited", "false_acceptance") == rate("initial_plain", "false_acceptance")
    assert rate("full_audited", "false_acceptance") == rate("full_plain", "false_acceptance") \
        == rate("llm_freeform", "false_acceptance")
    assert _analysis()["n_families"] == 4


def _audits() -> list[dict]:
    return [json.loads(_text(REPO / "data" / "fresh" / "fresh-v1" / f"audit_CS-0{i}.json")) for i in range(1, 5)]


def test_the_transcript_audit_and_its_sensitivity_view_are_the_records():
    """The exclusion came from the audit of the attempts' transcripts, not from the verifiers' audit; it
    flagged 26 attempts, of which one was excluded under a review rule fixed after the first family's flags had been
    read, and the protocol's sensitivity view, which leaves out all 26, keeps the ordering."""
    audits = _audits()
    flagged = sum(len(d["manual_review"]["flagged_by_script"]) for d in audits)
    excluded = [c for d in audits for c in d["manual_review"]["excluded_after_review"]]
    assert flagged == sum(1 for d in audits for att in d["attempts"].values() if att["flagged"])
    assert excluded == ["CS-02-fresh-A-final-1"] and _analysis()["fresh_attempts"]["n_excluded"] == len(excluded)
    sv = json.loads(_text(RUN / "analysis_sensitivity.json"))
    assert sv["fresh_attempts"]["n_excluded"] == flagged
    c1, c3 = (sv["by_negative_type"][c]["correction_violating"] for c in ("initial_plain", "full_plain"))
    assert c1["n"] == c3["n"] and c3["accepted"] == 0
    lead = _flat(_section(_text(README), "Lead result"))
    for phrase in (
        f"A separate audit of their transcripts flagged {flagged} for access outside their workspace; under a review "
        "rule fixed after the first family's flags had been read and before any grading, one was excluded",
        f"Leaving out all {flagged} flagged attempts, as the protocol's sensitivity view does, C1 accepts "
        f"{c1['accepted']} of the {c1['n']} violators left and C3 none",
        "the records do not name who read them",
    ):
        assert phrase in lead, phrase
    assert len(excluded) == 1  # "one was excluded"
    design = _text(REPO / "paper" / "sections" / "design.tex")
    assert "fixed after the first family's flags had been read and before any grading" in design


def test_the_fresh_attempts_context_counts_the_task_list_reminders():
    """Limitation 9 names what the attempts' harness context held, as paper App. B and the audits record it:
    the task-list reminders in every attempt of CS-01 to CS-03 and in 16 of CS-04's 20."""
    dv = _macros("dv", "design")
    per_family, families = int(dv["fresh.attempts.family"]), 4
    reminded = (families - 1) * per_family + int(dv["fresh.reminders.cs04"])
    assert int(dv["design.attempts"]) == families * per_family
    deviations = _flat(_text(REPO / "paper" / "sections" / "app_deviations.tex"))
    assert r"in every attempt of CS-01 to CS-03 and in \dv{fresh.reminders.cs04} of CS-04's \dv{fresh.attempts.family}" \
        in deviations
    scope = [d["manual_review"]["outside_scope"] for d in _audits()]
    assert "every attempt received reminders" in scope[0]
    assert "all 20 received reminders" in scope[1] and "all 20 received reminders" in scope[2]
    assert f"{dv['fresh.reminders.cs04']} of the 20 received reminders" in scope[3]
    item = _flat(_section(_text(README), "Limitations"))
    assert (f"named the study repository and the build session's scratch directory, and in {reminded} of the "
            f"{dv['design.attempts']} attempts listed the build session's task-list items (their titles, and in CS-03 "
            "and CS-04 their descriptions)") in item


def _macros(ns: str, sub: str) -> dict[str, str]:
    """The generated number macros of ``paper/generated/<sub>/numbers.tex`` (``\\<ns>{key}``): key -> value."""
    text = _text(REPO / "paper" / "generated" / sub / "numbers.tex")
    return dict(re.findall(r"^\\expandafter\\gdef\\csname " + ns + r":([^\\]+)\\endcsname\{(.*)\}$", text, re.MULTILINE))


def test_the_gross_negatives_caveat_and_the_practice_gates_quote_the_generated_numbers():
    """The lead section's caveat on gross negatives, the post hoc finding on gates and docs/limitations.md quote the
    paper's generated numbers: the fresh run's (margins and gates, which tests/test_make_tables_fresh.py recomputes from
    the records), the construction pilot's under construction-intent labels and the natural run's under rule D19."""
    fv, plv, nrv = _macros("fv", "fresh"), _macros("plv", "pilot"), _macros("nrv", "natural_run")

    def num(v: str) -> str:
        return v.split("/")[0]

    def den(*vs: str) -> str:
        assert len({v.split("/")[1] for v in vs}) == 1, vs
        return vs[0].split("/")[1]

    assert fv["mg.single"] == fv["cv.cs04.n"] and fv["mg.single.families"] == "CS-04"
    assert fv["gate.pre.kept"] == f"{fv['families']}/{fv['families']}"
    pilot = (plv["intent.c3.fa"], plv["intent.c4.fa"], plv["intent.b2.fa"])
    np04 = (nrv["c3.np04.fa"], nrv["c4.np04.fa"], nrv["b2.np04.fa"])
    np19 = (nrv["c3.np19.fa"], nrv["c4.np19.fa"], nrv["b2.np19.fa"])
    lead = _flat(_section(_text(README), "Lead result"))
    for phrase in (
        f"in CS-04 each of C3, C4, B2 and B1 rejects all {fv['mg.single']} through {fv['mg.single.checks.w']} check",
        f"C3, C4 and B2 accept {num(pilot[0])}, {num(pilot[1])} and {num(pilot[2])} of the construction pilot's "
        f"{den(*pilot)} under construction-intent labels, and, under rule D19, {num(np04[0])}, {num(np04[1])} and "
        f"{num(np04[2])} of NP-04's {den(*np04)} and {num(np19[0])}, {num(np19[1])} and {num(np19[2])} of NP-19's "
        f"{den(*np19)}",
        "gating C1 on the pre-correction state, below, only approximates the first of them",
    ):
        assert phrase in lead, phrase
    post = _flat(_section(_text(README), "Post hoc, exploratory (not pre-specified) analyses"))
    for phrase in (
        "**In CS-03 and CS-04 a reference gate keeps a verifier that misses the correction, as expected from what a "
        f"gate checks.** {TAG} There C1 passes its reference, so a gate keeps it, yet it accepts "
        f"{num(fv['cv.silent.c1'])} of the {den(fv['cv.silent.c1'])} violators",
        # Why C1 did not test the correction although its generator saw the reference diff (paper §3.1)
        "C1 is not asked to test the correction, and its generator, told not to over-fit the reference diff it was "
        "given, did not test it although that diff implements the correction (paper §3.1)",
        f"so a gate on that state keeps it in every family, with its {num(fv['gate.pre.c1.cv'])} of "
        f"{den(fv['gate.pre.c1.cv'])} violators",
        f"makes C1 reject all {fv['gate.base.c1.removed']} CS-01 violators, by construction, and leaves it accepting "
        f"{num(fv['gate.base.c1.cv'])} of the {den(fv['gate.base.c1.cv'])}",
        "so they can only remove false acceptances that the norm defines",
        "C1's generator saw the reference diff, not the pre-correction diff",
    ):
        assert phrase in post, phrase
    assert fv["gate.base.c1.removed"] == fv["cv.cs01.n"]
    lim = _flat(_text(LIMITATIONS))
    for phrase in (
        f"The {fv['cv.n']} correction violators are what attempts without the correction happened to make",
        f"where every violator breaks {fv['beh.cs04.broken']}, each of C3, C4, B2 and B1 rejects all "
        f"{fv['mg.single']} through {fv['mg.single.checks.w']} check",
        f"Of the construction pilot's {den(*pilot)} under construction-intent labels, its {plv['nm.n']} near misses "
        f"among them, C3 and C4 accept {num(pilot[0])} and B2 {num(pilot[2])}",
        f"C3, C4 and B2 accept {num(np04[0])}, {num(np04[1])} and {num(np04[2])} of NP-04's {den(*np04)} and "
        f"{num(np19[0])}, {num(np19[1])} and {num(np19[2])} of NP-19's {den(*np19)}",
    ):
        assert phrase in lim, phrase
    assert num(pilot[0]) == num(pilot[1])
    assert ("C1 is not asked to test it, and its generator, told not to over-fit the reference diff it is given, did "
            "not test it although that diff implements the correction") in _flat(
        _text(REPO / "paper" / "sections" / "results_controlled.tex"))


def test_the_other_post_hoc_findings_quote_the_generated_numbers():
    """The B1 split, CMA-v2 and the same-code view, each shortened to its numbers, quote the paper's generated macros:
    the fresh run's (``fv``; tests/test_make_tables_fresh.py recomputes them from the records) and the label audit's
    (``cmv``, from results/analyses/mutation-audit-v2)."""
    fv, cmv = _macros("fv", "fresh"), _macros("cmv", "common_mode")

    def num(v: str) -> str:
        return v.split("/")[0]

    def den(v: str) -> str:
        return v.split("/")[1]

    post = _flat(_section(_text(README), "Post hoc, exploratory (not pre-specified) analyses"))
    # Repository tests at the final state, split by the checks' origin
    assert fv["b1.fr.added"] == num(fv["b1.fr"]) == cmv["b1fr.n"] and fv["b1.fr.base"] == "0"
    assert int(cmv["b1fr.unc"]) + int(cmv["b1fr.pres"]) + int(cmv["b1fr.expl"]) == int(cmv["b1fr.n"])
    # CMA-v2 and its preservation-norm sensitivity
    assert cmv["p0.cs02.lbq"] == cmv["pn.relabelled.cs02"]
    assert int(cmv["pn.relabelled.cs02"]) + int(cmv["pn.relabelled.cs03"]) == int(cmv["pn.relabelled"])
    assert cmv["pn.c3.fa"] == cmv["pn.c4.fa"] == cmv["pn.b2.fa"]
    assert all(cmv[f"pn.cv.{s}"] == fv[f"cv.{s}"] for s in ("c1", "c2", "c3", "c4", "b2", "b1"))
    assert cmv["gm.cs03.both.c1"] == cmv["gm.cs03.both.c2"] == cmv["gm.cs03.both.b2"] == cmv["gm.cs03.both"]
    # The same-code view
    assert fv["sc.c1.fa"] == fv["sc.c2.fa"] and fv["sc.c3.fa"] == fv["sc.c4.fa"] == fv["sc.b2.fa"]
    assert all(fv[f"sc.{s}.fr"] == fv[f"{s}.fr"] for s in ("c1", "c2", "c3", "c4", "b2", "b1"))  # no FR changes
    for phrase in (
        f"**Repository tests at the final state cut both ways.** {TAG} Split by the checks' origin, as in the pilot, "
        f"all {fv['b1.fr.added']} of B1's rejections of valid attempts come through the {fv['b1.checks.added']} checks "
        "that the session agent added; the base commit's own tests reject none, but alone they pass "
        f"{num(fv['b1.base.fa'])} of the {den(fv['b1.base.fa'])} invalid attempts",
        f"{cmv['b1fr.unc']} of the {cmv['b1fr.n']} attempts fail only checks of choices that no statement fixes, "
        f"{cmv['b1fr.pres']} a check of behaviour that the base and the reference share, and {cmv['b1fr.expl']} a check "
        "tied to the first request's acronym rule",
        f"**The labels and the requirement-list verifiers accept some of the same changes.** {TAG} In CMA-v2, both "
        f"labelings (D19 and the independent labeler) and C1 to C4 accept the {cmv['p0.cs02.lbq']} valid CS-02 "
        "attempts",
        f"relabels {cmv['pn.relabelled']} valid attempts (CS-02 {cmv['pn.relabelled.cs02']}, CS-03 "
        f"{cmv['pn.relabelled.cs03']}): the false acceptance of C3, C4 and B2 becomes {num(cmv['pn.c3.fa'])} of "
        f"{den(cmv['pn.c3.fa'])} and C1's {num(cmv['pn.c1.fa'])} of {den(cmv['pn.c1.fa'])}, the correction violators' "
        f"column does not change, and {num(cmv['pn.final'])} of the {den(cmv['pn.final'])} attempts that saw the "
        "correction stay valid",
        "Among CS-03's generic mutants, mechanical changes to the code that the reference adds or changes, the "
        f"direction reverses: the labels accept {cmv['gm.cs03.both']} of the {cmv['gm.cs03.changed']} that change such "
        f"a behaviour, and C1, C2 and B2 reject all {cmv['gm.cs03.both']}",
        "whether those behaviours are requirements of the task is the author's adjudication, which is open",
        f"**Five pairs of attempts share their code.** {TAG} D40's rule",
        f"finds {fv['sc.pairs']} pairs among the {fv['units']} analysed attempts, all correction violators",
        f"C1 and C2 accept {num(fv['sc.c1.fa'])} of the {den(fv['sc.c1.fa'])} invalid attempts left and C3, C4 and B2 "
        f"{fv['sc.c3.fa'].replace('/', ' of ')}; no false rejection changes",
    ):
        assert phrase in post, phrase
    assert f"**{fv['sc.pairs.w'].capitalize()} pairs of attempts share their code.**" in post


def test_the_bench_score_lines_are_its_real_output(tmp_path):
    quick = _section(_text(README), "Quick start")
    shown = quick.split("Among the lines of `/tmp/bench-c1/score.md`:")[1].split("```text\n")[1].split("```")[0]
    out = tmp_path / "bench-c1"
    assert cli_main(["bench-score", str(RUN / "results.jsonl"), "--verifier-id", "initial_plain",
                     "--out", str(out)]) in (None, 0)
    lines = set(_text(out / "score.md").splitlines())
    for line in shown.strip().splitlines():
        assert line in lines, line
    assert "bench-score results/runs/fresh-v1/results.jsonl \\\n  --verifier-id initial_plain --out /tmp/bench-c1" \
        in quick


def test_the_lessons_are_the_headings_of_docs_lessons():
    headings = re.findall(r"(?m)^\d+\. \*\*(.+?)\*\*", _text(REPO / "docs" / "lessons.md"), flags=re.S)
    section = _section(_text(README), "Lessons for building verifiers from traces")
    items = re.findall(r"(?m)^(\d+)\. (.+?)(?=\n\d+\. |\n\n|\Z)", section, flags=re.S)
    assert [int(n) for n, _ in items] == list(range(1, 10))
    assert [_flat(t) for _, t in items] == [_flat(h) for h in headings]
    # the label is an italic sentence of its own (D104), not a clause of the sentence that names the audit
    assert ("Item 9 comes instead from CMA-v2 (D85; paper Appendix J), an audit of where the labels and the "
            "requirement-list verifiers accept the same changes, which suggests it without testing it. "
            f"*That audit is {POST_HOC}.*") in _flat(section)
    assert "](docs/lessons.md)" in section


# Wording


@pytest.mark.parametrize("path", [README, LIMITATIONS], ids=["README", "limitations"])
def test_the_post_hoc_label_is_never_inside_a_parenthesis(path):
    found = 0
    for paragraph in re.split(r"\n\s*\n", _text(path)):
        flat = re.sub(r"\]\([^)]*\)", "]", _flat(paragraph))
        for m in re.finditer(re.escape(POST_HOC), flat, flags=re.I):
            before = flat[:m.start()]
            assert before.count("(") == before.count(")"), flat[max(0, m.start() - 80):m.end()]
            found += 1
    assert found >= (8 if path == README else 1)


def test_each_post_hoc_finding_carries_the_label_as_a_tag():
    section = _section(_text(README), "Post hoc, exploratory (not pre-specified) analyses")
    findings = re.findall(r"\*\*[^*]+\*\* \*(.+?)\*", _flat(section))
    assert len(findings) == 4
    assert all(f"*{f}*" == TAG for f in findings)
    # each finding links its detail
    paragraphs = [p for p in re.split(r"\n\s*\n", section) if p.startswith("**")]
    assert len(paragraphs) == 4 and all("](docs/results.md#" in p or "](results/analyses/" in p for p in paragraphs)


@pytest.mark.parametrize("path", [README, REPO / "STATUS.md"], ids=["README", "STATUS"])
def test_the_post_hoc_label_is_an_italic_sentence_of_its_own(path):
    """In running text every post hoc label is an italic sentence (capital first letter, full stop),
    on one line; headings, which are titles, are exempt."""
    text = _text(path)
    assert text.count(POST_HOC) + text.count(POST_HOC.capitalize()) == len(re.findall(re.escape(POST_HOC),
                                                                                       " ".join(text.split()), re.I))
    found = 0
    for paragraph in re.split(r"\n\s*\n", text):
        flat = _flat(paragraph)
        if flat.startswith("#"):
            continue
        tags = re.findall(r"(?<!\*)\*([A-Z][^*]*\.)\*(?!\*)", flat)
        count = len(re.findall(re.escape(POST_HOC), flat, re.I))
        assert count == sum(len(re.findall(re.escape(POST_HOC), tag, re.I)) for tag in tags), flat[:100]
        found += count
    assert found >= (8 if path == README else 2)


@pytest.mark.parametrize("path", [README, LIMITATIONS], ids=["README", "limitations"])
def test_no_verdict_words(path):
    text = _text(path)
    assert not re.search(r"\b(supported|confirmed|significant(ly)?|verified|pre-?registered)\b", text, re.I)


@pytest.mark.parametrize("path", [README, LIMITATIONS], ids=["README", "limitations"])
def test_lines_wrap_at_118_and_code_at_100(path):
    for number, line, code in _prose_lines(_text(path)):
        assert len(line) <= (100 if code else 118), f"{path.name}:{number}"
        if not code:
            assert line.count("`") % 2 == 0, f"{path.name}:{number}: a code span is split across lines"


def test_the_check_badge_names_the_workflow_on_main():
    text = _text(README)
    workflow = "https://github.com/raj200501/trace-contract/actions/workflows/check.yml"
    assert text.split("\n")[2] == "[![check][check-badge]][check-workflow]"
    assert f"\n[check-badge]: {workflow}/badge.svg?branch=main\n" in text
    assert f"\n[check-workflow]: {workflow}\n" in text
    assert re.search(r"(?m)^name: check$", _text(REPO / ".github" / "workflows" / "check.yml"))
    assert workflow.startswith(_cff_repository())


def _cff_repository() -> str:
    return re.search(r'(?m)^repository-code: "([^"]+)"$', _text(REPO / "CITATION.cff")).group(1)


def test_the_durations_are_the_recorded_ones():
    """The suite's durations are those docs/reproduce.md records, and make check's is D101's, rounded to minutes; the
    count and the duration given beside them, in both documents, are D108's."""
    reproduce = _flat(_text(REPO / "docs" / "reproduce.md"))
    single, parallel, cpus = re.search(r"in (\d+) s on one process and (\d+) s with `-n auto` on (\d+) CPUs",
                                       reproduce).groups()
    quick = _flat(_section(_text(README), "Quick start"))
    assert f"took {single} s on one process and {parallel} s with `-n auto` on {cpus} CPUs" in quick
    log = _text(REPO / "docs" / "decision_log.md")
    d101 = _flat(log.split("### D101.")[1].split("\n### D")[0])
    assert f"in {single} s on one process ({parallel} s with `-n auto`)" in d101
    seconds = int(re.search(r"`make check`: \d+ of its \d+ steps passed in (\d+) s", d101).group(1))
    assert f"# every offline check and the test suite, about {round(seconds / 60)} minutes on {cpus} CPUs" in quick
    assert "about 2 minutes" in _text(REPO / "Makefile").split("make check-quick")[1].split("\n")[0]
    assert "# (make check-quick: the same without the tests, about 2 minutes)" in quick
    # D108's count and duration; both runs skipped 12 tests and deselected the same 4, so the passes differ by the
    # tests added in between
    d108 = _flat(log.split("### D108.")[1].split("\n### D")[0])
    passed, skipped, later, later_cpus = re.search(
        r"The offline suite: `(\d+) passed, (\d+) skipped` with `-n auto` in (\d+) s on (\d+) CPUs", d108).groups()
    earlier, earlier_skipped = re.search(r"`(\d+) passed, (\d+) skipped, 4 deselected` in \d+ s on one process",
                                         d101).groups()
    assert skipped == earlier_skipped
    assert (f"with {int(passed) - int(earlier)} more tests, it ended with `{passed} passed, {skipped} skipped` in "
            f"{later} s with `-n auto` on {later_cpus} CPUs") in quick
    assert f"with `{passed} passed, {skipped} skipped`, in {later} s with `-n auto` on {later_cpus} CPUs (D108)" in reproduce


def test_the_last_grading_in_docker_is_dated_as_its_records_are():
    """While STATUS.md says that nothing was graded in Docker after a day, the README says so where it gives the
    grade's result, and the day is that of D87 and D89, the entries that graded in Docker."""
    found = re.search(r"\* Any grading in Docker since (\d{4}-\d{2}-\d{2}) \(D87, D89\)", _flat(_text(REPO / "STATUS.md")))
    if found:
        log = _text(REPO / "docs" / "decision_log.md")
        for n in (87, 89):
            assert f"Times are UTC, {found.group(1)}." in log.split(f"\n### D{n}.")[1].split("\n### D")[0], n
        assert (f"as `pilot-v0.3.3` recorded. Nothing has been graded in Docker since {found.group(1)} (D87, D89)"
                in _flat(_section(_text(README), "Quick start")))


def test_the_release_is_named_with_its_missing_tag():
    """While STATUS.md says that the release's tag and page on GitHub are not created yet, the README says so
    where it names the release."""
    status = _flat(_text(REPO / "STATUS.md"))
    if "The release's page and tag on GitHub are not created yet" in status:
        assert ("the PDF of version `v0.1.0` (2026-12-23; [release notes](CHANGELOG.md)), built from "
                "[`paper/`](paper/README.md). Its git tag and GitHub release are not created yet") in _flat(_text(README))


def test_the_new_key_terms_match_their_records():
    """The key terms that the README uses before or without defining them are in the glossary
    (docs/README.md), each as its records state it."""
    glossary = _flat(_text(REPO / "docs" / "README.md"))
    for term in ("Acceptance gate", "CMA-v2", "Mapper", "Witness check", "Generic mutant", "Preservation norm (PN)"):
        assert f"* **{term}.**" in glossary, term
    # the generic mutants' operators are the probe's, in its order
    probe = _text(REPO / "scripts" / "mutation_probe.py")
    operators = re.search(r"^OPERATORS = \(([^)]*)\)", probe, re.M).group(1)
    names = [o.strip().strip('"') for o in operators.split(",")]
    words = ["comparison", "boolean operator", "negation", "arithmetic", "constant", "default argument",
             "return value", "deleted statement"]
    assert names == ["compare", "bool_op", "negate", "arith", "constant", "default_arg", "return_value",
                     "delete_statement"]
    assert f"by one of eight operators ({', '.join(words)})" in glossary and len(words) == len(names) == 8
    # CMA-v2 is paper Appendix J under its own title, and no record expands the name
    assert "\\section{A post hoc audit of the labels' blind spots}" in _text(
        REPO / "paper" / "sections" / "app_common_mode.tex")
    assert ("The label audit of D85 and paper Appendix J, \"A post hoc audit of the labels' blind spots\"" in glossary)
    # the acceptance gate as docs/method.md states it, and the README's gloss of it
    method = _flat(_text(REPO / "docs" / "method.md"))
    assert ("**Acceptance gate** (`src/tracecontract/contract.py`; D51). A task passes only if its provenance record "
            "is `eligible`, its reconstruction record passed and was made from the current files") in method
    assert ("has each scored inferred requirement (in the reference contract, each scored requirement) accepted by "
            "human review") in method
    assert ("which asks for an eligible provenance record, a passed reconstruction check and human acceptance of the "
            "contracts' scored inferred requirements (of every scored one in the reference contract)") in _flat(
        _section(_text(README), "Limitations"))
    # the preservation norm as CMA-v2's plan titles it
    assert "\"a sensitivity, not a relabelling\"" in _flat(_text(REPO / "docs" / "results.md"))
    assert "calls \"a sensitivity, not a relabelling\"" in glossary


def test_the_owner_appears_only_in_the_glossary_sentence():
    assert re.findall(r"\bowner\w*", _text(README), re.I) == ["owner"]
    assert "the owner, meaning the author" in _flat(_text(README))
    assert not re.search(r"\bowner", _text(LIMITATIONS), re.I)


# Links


def _github_id(heading: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = re.sub(r"[`*_]", "", text).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    seen: dict[str, int] = {}
    out = set()
    fence = False
    for line in _text(path).split("\n"):
        if line.startswith("```"):
            fence = not fence
        if fence or not re.match(r"#{1,6} ", line):
            continue
        slug = _github_id(line.lstrip("#"))
        n = seen.get(slug, 0)
        out.add(slug if n == 0 else f"{slug}-{n}")
        seen[slug] = n + 1
    return out


def _links(path: Path):
    text = re.sub(r"```.*?```", "", _text(path), flags=re.S)
    text = re.sub(r"`[^`\n]*`", "", text)
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if not re.match(r"[a-z]+:", target):
            yield target


@pytest.mark.parametrize("path", [README, LIMITATIONS], ids=["README", "limitations"])
def test_every_relative_link_and_anchor_resolves(path):
    missing = []
    for target in _links(path):
        file_part, _, anchor = target.partition("#")
        resolved = (path.parent / file_part).resolve() if file_part else path
        relative = resolved.relative_to(REPO).as_posix() if resolved.is_relative_to(REPO) else str(resolved)
        if not resolved.exists():
            if relative not in AGREED:
                missing.append(target)
            continue
        if anchor and anchor not in _anchors(resolved):
            missing.append(target)
    assert missing == []


def test_the_where_table_links_the_readmes_outside_docs():
    section = _section(_text(README), "Where to find things")
    for readme in READMES_OUTSIDE_DOCS:
        assert f"]({readme})" in section, readme
    assert "](results/runs/README.md)" in section
