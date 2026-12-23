"""The README's figures, numbers and links, checked offline against the files they come from.

* The PNG copies of the paper's Figures 1 and 2 (``scripts/render_readme_figures.py``) match the hashes recorded in
  ``docs/figures/figures.json``, and so do their sources, so a regenerated figure forces a re-render.
* The lead table, its notes and the In-brief counts are the published analysis of ``fresh-v1``
  (``results/runs/fresh-v1/analysis.json``, its ``results.jsonl`` and the candidates' label files).
* The lessons are the bold headings of ``docs/lessons.md``; the ``bench-score`` lines are its real output.
* The wording rules: the post hoc label, never inside a parenthesis; no verdict words; lines wrapped at 118 characters
  (code at 100); every relative link and heading anchor resolves.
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
        f"read {POST_HOC}, run `x`; U<sub>1</sub> in paper Tables 3 and 15 (paper §1).")
    with pytest.raises(ValueError, match="LaTeX left"):
        RENDER.caption_markdown(r"\caption{an \emph{unknown} command}")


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
    flat = _flat(_text(README))
    for phrase in (
        f"made {u1['attempts']} attempts, of which {u1['correction_violating']} violate the correction",
        f"(C1) accept {u1['graded_by']['initial_plain']['accepted']} of those {u1['correction_violating']}",
        f"Fresh agents made {fresh['n_attempts'] + fresh['n_excluded']} attempts",
        f"{fresh['n_attempts']} distinct patches are analysed, {fa['den']} invalid and {fr['den']} valid",
        f"Of the {u1['attempts']} attempts that saw only the first request, {u1['correction_violating']} violate",
        f"is valid ({solved} of {attempts})",
        f"agrees with it on {agreement['agree']} of {agreement['agree'] + agreement['disagree']} units",
    ):
        assert phrase in flat, phrase
    assert u1["graded_by"]["full_plain"]["accepted"] == 0 and "(C3) none" in flat
    assert solved == attempts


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
        "gate checks.** *Post hoc, exploratory (not pre-specified): a reading of two families, and of gates closer to "
        "practice.*",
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
    assert f"item 9 comes instead from a {POST_HOC} audit" in _flat(section)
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
    assert all(f.lower().startswith(POST_HOC) for f in findings)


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
