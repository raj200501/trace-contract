"""Claims of the README and the living documents, tied to the records they come from.

* The preservation-norm sensitivity: where the README first gives the counts that it changes, B1's false
  rejection and the attempts that saw the correction, it gives the sensitivity's counts too, after the post hoc label;
  the counts are CMA-v2's generated macros (``\\cmv{pn.*}``) and its recorded cells.
* What the correction violators are: attempts made from the first request alone; in CS-01 they do what the first
  request asked, which the correction retracted, as the scenario, the reference contract and the graded checks show.
* B1 split by the checks' origin: the label is a sentence of its own wherever the documents give the split, and
  they say that C3, C4 and B2 reject the 17 invalid attempts that the base tests alone pass (``results.jsonl``).
* The gates of docs/results.md are practice-style gates applied to C1, its heading and the links to it included,
  and the documents say which pre-correction states the label rule labels valid.
* The natural case studies read with the reference gate: D80 wrote that reading after the analysis, so the README,
  docs/results.md and STATUS.md label it post hoc, and the gate itself is the secondary view of protocol §15.7.
* The post hoc label is an italic sentence of its own in every living document, table cells and list items included,
  and no command block carries it.
* Where the repository names the agent tool and the model, as the README's AI-assistance note says; the frozen files
  that relate the study's outputs to the industry essay's problems, as docs/README.md names them.

Everything is read, nothing is written. No model, provider or product name is written here: the agent tool's name is
read from the ingestion module that the command line imports, and the model's from the committed transcripts.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "results" / "runs" / "fresh-v1"
CMA = ROOT / "results" / "analyses" / "mutation-audit-v2"
README = ROOT / "README.md"
STATUS = ROOT / "STATUS.md"
CHANGELOG = ROOT / "CHANGELOG.md"
DOCS = ROOT / "docs"
RESULTS = DOCS / "results.md"
LESSONS = DOCS / "lessons.md"
EXERCISES = DOCS / "questions_and_exercises.md"
FAMS = ("CS-01", "CS-02", "CS-03", "CS-04")
ORDER = ("initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform", "repo_tests")
LABEL = "post hoc, exploratory (not pre-specified)"
TAG = "*Post hoc, exploratory (not pre-specified).*"
TAGS = re.compile(r"(?<!\*)\*([A-Z][^*]*\.)\*(?!\*)")  # an italic sentence: a capital first, a full stop last
# The living documents this file checks; the decision log is append-only and the internal review a dated record.
OWNED = (README, STATUS, CHANGELOG, *sorted(p for p in DOCS.glob("*.md")
                                            if p.name not in ("decision_log.md", "internal_review.md")))
SWEEP = "experiments/prompts/workflows/tracecontract-research-sweep__wf_0de8dc3d-8f3.js"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    """The text as one line, block-quote markers removed."""
    return " ".join(re.sub(r"(?m)^>[ ]?", "", text).split())


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n## {heading}")
    end = text.find("\n## ", start + 4)
    return text[start:end if end >= 0 else len(text)]


def _macros(ns: str, sub: str) -> dict[str, str]:
    text = _text(ROOT / "paper" / "generated" / sub / "numbers.tex")
    return dict(re.findall(r"^\\expandafter\\gdef\\csname " + ns + r":([^\\]+)\\endcsname\{(.*)\}$", text, re.MULTILINE))


def _blocks(text: str) -> list[str]:
    """The prose blocks of a Markdown text, each flattened: paragraphs, with every list item and every table row a
    block of its own; code blocks and headings left out."""
    out: list[list[str]] = []
    cur: list[str] = []
    fence = False

    def close() -> None:
        nonlocal cur
        if cur:
            out.append(cur)
            cur = []

    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
            close()
            continue
        stripped = re.sub(r"^\s*>\s?", "", line).strip()
        if fence or not stripped or stripped.startswith("#"):
            close()
            continue
        if stripped.startswith("|"):
            close()
            out.append([stripped])
            continue
        if re.match(r"(?:\d+\.|[*-]) ", stripped):
            close()
        cur.append(stripped)
    close()
    return [" ".join(" ".join(b).split()) for b in out]


def _block(text: str, phrase: str) -> str:
    found = [b for b in _blocks(text) if phrase in b]
    assert len(found) == 1, (phrase, len(found))
    return found[0]


def _tagged(block: str) -> bool:
    """Whether the block carries the post hoc label, as an italic sentence of its own."""
    return any(re.search(re.escape(LABEL), t, re.I) for t in TAGS.findall(block))


def _frac(value: str) -> tuple[str, str]:
    num, den = value.split("/")
    return num, den


@pytest.fixture(scope="module")
def rec() -> dict:
    a = json.loads(_text(RUN / "analysis.json"))
    units = {}
    for t in FAMS:
        rows = {c: {r["candidate"]: r for r in a["per_task"][t][c]} for c in ORDER}
        for cid, r in rows["initial_plain"].items():
            units[(t, cid)] = {"label": r["label"], "negative_type": r["negative_type"],
                               "outcome": {c: rows[c][cid]["outcome"] for c in ORDER}}
    graded: dict = {}
    for line in _text(RUN / "results.jsonl").splitlines():
        if line.strip():
            r = json.loads(line)
            graded.setdefault(r["verifier_id"], {})[(r["task_id"], r["candidate_id"])] = r
    upstream = {t: set(json.loads(_text(ROOT / "tasks" / t / "verifiers" / "repo_tests" / "upstream_check_ids.json"))
                       ["upstream_check_ids"]) for t in FAMS}
    return {"a": a, "units": units, "graded": graded, "upstream": upstream,
            "cm": json.loads(_text(CMA / "analysis" / "analysis.json")),
            "fv": _macros("fv", "fresh"), "cmv": _macros("cmv", "common_mode")}


# --- The preservation-norm sensitivity where the README first gives the counts it changes ---------------------------


def test_the_readme_gives_the_preservation_norm_counts_where_the_lead_counts_first_appear(rec):
    a, cmv = rec["a"], rec["cmv"]
    b1 = a["conditions"]["repo_tests"]["false_rejection"]
    pn_b1 = rec["cm"]["phase0"]["lead_table_sensitivity"]["cells"]["B1|PN"]["pooled_all"]["fr"]
    assert _frac(cmv["pn.b1.fr"]) == (str(pn_b1["num"]), str(pn_b1["den"]))
    assert int(cmv["pn.valid"]) == pn_b1["den"] == b1["den"] - int(cmv["pn.relabelled"])
    assert int(cmv["pn.acc.b1"]) == 0  # B1 rejects every relabelled attempt, so its count falls by that many
    assert pn_b1["num"] == b1["num"] - int(cmv["pn.relabelled"])
    final = [v for k, v in a["fresh_attempts"]["by_configuration_variant"].items() if k.endswith("/final")]
    solved, attempts = sum(v["solved"] for v in final), sum(v["attempts"] for v in final)
    assert _frac(cmv["pn.final"]) == (str(attempts - int(cmv["pn.relabelled.final"])), str(attempts))
    text = _text(README)
    flat = _flat(text)
    in_brief = (f"reject {b1['num']} of the {b1['den']} valid attempts. {TAG} Under a preservation norm, a "
                "sensitivity that the plan of a later label audit (CMA-v2) fixed, the "
                f"{cmv['pn.relabelled']} valid attempts that fail a test which the session agent added and which the "
                f"base and the reference both pass are invalid too, and B1 rejects {pn_b1['num']} of the "
                f"{pn_b1['den']} valid attempts left.")
    assert in_brief in flat
    assert flat.index(in_brief) < flat.index("**Status:")  # the In brief, where B1's count first appears
    assert flat.index(f"reject {b1['num']} of the {b1['den']} valid attempts") == flat.index(in_brief)
    pn_final = _frac(cmv["pn.final"])
    lead = (f"is valid ({solved} of {attempts}). {TAG} Under the preservation norm above, {pn_final[0]} of the "
            f"{pn_final[1]} are valid.")
    assert lead in _flat(_section(text, "Lead result"))
    assert flat.index(f"({solved} of {attempts})") == flat.index(lead) + len("is valid ")  # its first appearance


# --- What the correction violators are ------------------------------------------------------------------------------


def test_the_readme_says_what_the_violators_are_and_cs01s_do_what_the_first_request_asked(rec):
    flat = _flat(_section(_text(README), "Lead result"))
    u1 = rec["a"]["fresh_attempts"]["u1_correction_violating"]
    assert (f"Of the {u1['attempts']} attempts that saw only the first request, {u1['correction_violating']} violate "
            "the correction. They are attempts made from the first request alone, not negatives that a model was "
            "asked to write; in CS-01 they do what the first request asked, which the correction retracted.") in flat
    assert not re.search(r"\bmistake", _text(README), re.I)
    # The first request asks for the trailing ".0" to go; the correction keeps the default output as it was.
    turns = json.loads(_text(ROOT / "data" / "controlled" / "scenarios" / "CS-01.json"))["turns"]
    assert "I'd like it to drop a trailing \".0\"" in turns["U1"]
    assert "Please keep the default output exactly as it was before" in turns["U2"]
    assert "opt-in through a new keyword argument `strip_trailing_zero`" in turns["U2"]
    # The reference contract records the first request's default as superseded.
    reference = json.loads(_text(ROOT / "tasks" / "CS-01" / "contracts" / "reference.json"))
    superseded = [r["statement"] for r in reference["requirements"] if r["status"] == "superseded"]
    assert len(superseded) == 1 and superseded[0].startswith("naturalsize drops a trailing '.0' by default")
    # Every CS-01 violator drops the ".0" of the default output, as C3's failing checks show; no valid attempt fails.
    violators = sorted(k for k, u in rec["units"].items() if k[0] == "CS-01" and u["negative_type"] == "correction_violating")
    assert len(violators) == int(rec["fv"]["cv.cs01.n"]) == 10
    default = re.compile(r"naturalsize\([^()]*\) -> '(\d+) ([kKMGT]i?B)', expected '\1\.0 \2'")
    for k in violators:
        messages = [ch["message"] or "" for ch in rec["graded"]["full_plain"][k]["checks"] if ch["status"] != "passed"]
        assert any(default.search(m) for m in messages), k
    assert all(u["outcome"]["full_plain"] == "pass" for k, u in rec["units"].items()
               if k[0] == "CS-01" and u["label"] == "valid")


# --- B1 split by the checks' origin ---------------------------------------------------------------------------------


def _base_passed(rec: dict) -> list[tuple[str, str]]:
    """The invalid attempts that fail no test of the base commit: B1 restricted to its upstream checks passes them."""
    out = []
    for k, u in rec["units"].items():
        if u["label"] != "invalid":
            continue
        checks = rec["graded"]["repo_tests"][k]["checks"]
        if not any(ch["status"] != "passed" and ch["check_id"] in rec["upstream"][k[0]] for ch in checks):
            out.append(k)
    return sorted(out)


def test_the_documents_that_split_b1_by_origin_label_it_and_say_c3_c4_and_b2_reject_the_17(rec):
    fv = rec["fv"]
    passed = _base_passed(rec)
    invalid = sum(u["label"] == "invalid" for u in rec["units"].values())
    assert fv["b1.base.fa"] == f"{len(passed)}/{invalid}" == "17/29"
    assert {k[0] for k in passed} == {"CS-03", "CS-04"}
    assert all(rec["units"][k]["negative_type"] == "correction_violating" for k in passed)
    assert fv["b1.base.fa.cs03"] == f"{sum(k[0] == 'CS-03' for k in passed)}/{fv['cv.cs03.n']}"
    assert fv["b1.base.fa.cs04"] == f"{sum(k[0] == 'CS-04' for k in passed)}/{fv['cv.cs04.n']}"
    for c in ("repo_tests", "full_plain", "full_audited", "llm_freeform"):  # the added checks, C3, C4 and B2
        assert all(rec["units"][k]["outcome"][c] != "pass" for k in passed), c
    # where the documents give the split: the label as a sentence of its own, and the 17 rejected by the others too
    readme = _block(_text(README), "**Repository tests at the final state cut both ways.**")
    results = _text(RESULTS)
    item4, bullet = _block(results, "**Repository tests at the final state cut both ways.**"), \
        _block(results, "**B1's false rejections come from the session agent's tests.**")
    lesson4 = _block(_text(LESSONS), "**Keep the agent's added tests apart from the repository's own")
    exercise = _block(_text(EXERCISES), "**B1** is the suite a task builder gets without writing tests")
    for block, phrase in (
        (readme, "The added checks reject those 17, the CS-03 and CS-04 violators, and so do C3, C4 and B2."),
        (item4, "what the run measures is that the 40 added checks reject 34 valid attempts and catch those 17. C3, "
                "C4 and B2 reject those 17 too."),
        (bullet, "what the run measures is that the 40 added checks reject 34 valid attempts and catch those 17. C3, "
                 "C4 and B2 reject those 17 too."),
        (lesson4, "but alone pass 17 of the 29 invalid attempts (§3.3; Table 16 in App. E), which the added checks "
                  "reject, as C3, C4 and B2 do."),
        (exercise, "and alone they accept 17 of the 29 invalid ones (`analysis.md`, \"B1 restricted\"), which the "
                   "added checks reject, as C3, C4 and B2 do;"),
    ):
        assert phrase in block, phrase
        assert _tagged(block), block[:80]
    # the label comes before the split, not after it
    for block in (readme, item4, bullet, lesson4, exercise):
        tag = next(m.start() for m in TAGS.finditer(block) if LABEL in m.group(1).lower())
        assert tag < block.index("17 of the 29"), block[:80]
    # the other places that give the split by origin, the pilot's included, label it before it too
    for block, split in (
        (_block(_text(EXERCISES), "All 34 come through the 40 of its 2,219 checks that the session agent added"),
         "All 34 come through"),
        (_block(results, "**Repository tests fail in both directions.**"),
         "All four of B1's false rejections come from the added tests."),
    ):
        tag = next(m.start() for m in TAGS.finditer(block) if LABEL in m.group(1).lower())
        assert tag < block.index(split), block[:80]
    assert ("reference state the repository tests reject 34 of the 50 valid attempts. *The split by origin, as in the "
            f"pilot, is {LABEL}.* All 34 come through the 40 checks the session agent added") in lesson4
    assert "They reject 34 of the 50 valid attempts." in item4
    assert "Under that sensitivity they reject 21 of the 37 valid attempts left." in item4
    assert rec["cmv"]["pn.b1.fr"] == "21/37"
    tag = next(m.start() for m in TAGS.finditer(item4) if LABEL in m.group(1).lower())
    assert tag < item4.index("21 of the 37"), "the preservation-norm count comes before its label"
    item7 = _block(results, "**The labels and the requirement-list verifiers accept some of the same changes.**")
    assert item7.startswith("7. ") and "A preservation norm that also labels such attempts invalid" in item7


# --- Practice-style gates applied to C1 -----------------------------------------------------------------------------


def test_the_gates_tied_to_practice_are_practice_style_gates_applied_to_c1():
    readme, results = _text(README), _text(RESULTS)
    assert "Practice-style gates applied to C1 keep the loss too." in _flat(readme)
    assert f"*The practice-style gates applied to C1 are a {LABEL} reading too.*" in _flat(results)
    gates = results[results.index("\n### Practice-style gates applied to C1"):
                    results.index("\n### Margins of the correction")]
    assert ("Beside the reference gate, they are practice-style gates applied to C1, with the base-commit tests also "
            "added to C3, C4 and B2; none of them is one of the baselines tied to practice that paper §7 lists, which "
            "were not built.") in _flat(gates)
    for text in (readme, results):
        assert "closer to practice" not in _flat(text).lower()
    assert "](docs/results.md#practice-style-gates-applied-to-c1)" in readme
    assert "](#practice-style-gates-applied-to-c1)" in results
    for text in (readme, results):
        assert "gates-tied-to-practice" not in text and "gates tied to practice" not in text.lower()
    assert ("The pre-correction states of CS-02 and CS-03 are labelled valid and those of CS-01 and CS-04 invalid "
            "(`tasks/CS-0*/candidates/*-pre-correction.json`), so in CS-01 and CS-04 the gate keeps a C1 that passes "
            "an invalid state.") in _flat(gates)


# --- The natural case studies read with the reference gate ----------------------------------------------------------


def test_the_natural_reading_with_the_reference_gate_is_labelled_post_hoc_wherever_it_is_given():
    # D80 wrote the reading after the analysis; the oracle-gated view itself is protocol §15.7's secondary view.
    log = _text(DOCS / "decision_log.md")
    d80 = _flat(log.split("\n### D80.")[1].split("\n### D81.")[0])
    assert "A new paragraph of Section 5 reads the families with the gate" in d80
    assert "**What was written after the analysis, and a correction of D79.**" in d80
    assert "and wrote the new reading paragraph" in d80
    protocol = _flat(_text(ROOT / "experiments" / "protocol.md"))
    assert ("## 15. Amendments in v0.7 (after the re-audit of 2026-11-21, D47; before any generation for the new "
            "strata)") in protocol
    assert ("**15.7 Reporting rules for every new run.**" in protocol and "The oracle-gated view, which drops "
            "verifiers that fail their own reference and reports the drop as lost yield, is secondary.") in protocol
    natural = _text(ROOT / "paper" / "sections" / "natural.tex")
    assert "% Written after the analysis, from the run's cells (D80): outside the template's" in natural
    # the README, docs/results.md (item 6 and the run's bullet) and STATUS.md
    readme = _block(_text(README), "are reported as exploratory case studies, family by family")
    assert (f"all labels are model proposals. {TAG} Read with the reference gate, a secondary view that protocol §15.7 "
            "fixed before the run, they are mostly uninformative about corrections; that reading was written after "
            "the analysis (D80).") in readme
    results = _text(RESULTS)
    item6 = _block(results, "**The natural case studies are mostly uninformative about corrections.**")
    assert (f"*This reading with the reference gate is {LABEL}.* The gate is a secondary view that protocol §15.7 "
            "fixed before the run; the reading was written after the analysis (D80).") in item6
    graded = _block(results, "the case studies are mostly uninformative about corrections (D80)")
    status = _block(_text(STATUS), "**Natural PR-review arm (`natural-pr-v1`).**")
    assert (f"{TAG} Read with the reference gate, a secondary view that protocol §15.7 fixed before the run, they say "
            "little about corrections; that reading was written after the analysis (D80).") in status
    # the label comes first, so that it covers the near misses too, which the same paragraph of paper §5 reads (D80)
    for block in (readme, item6, graded, status):
        tag = next(m.start() for m in TAGS.finditer(block) if LABEL in m.group(1).lower())
        assert tag < block.index("NP-03"), block[:80]
        if block is not readme:
            assert tag < block.index("In NP-04 and NP-19 the correction-aware verifiers accept near misses"), block[:80]
    # the dated record of hard questions gives the reading twice: a list item, and a paragraph before a list
    exercises = _text(EXERCISES)
    item = _block(exercises, "**Natural case studies `natural-pr-v1`**")
    assert _tagged(item) and item.index(LABEL) < item.index("say little about corrections (D80)")
    lead_in = _block(exercises, "The case studies therefore say little about corrections (D80):")
    assert lead_in.startswith(f"*The reading that follows is {LABEL}.*")
    reading = _flat(natural.split("\\paragraph{The families read with the reference gate.}")[1].split("\\paragraph{")[0])
    assert all(s in reading for s in ("In NP-04,", "In NP-19,", "near miss")), reading[:80]


# --- The post hoc label in every living document --------------------------------------------------------------------


@pytest.mark.parametrize("path", OWNED, ids=[p.relative_to(ROOT).as_posix() for p in OWNED])
def test_the_post_hoc_label_is_an_italic_sentence_of_its_own_in_every_block(path):
    """In running text, list items and table cells, every post hoc label is an italic sentence (capital first letter,
    full stop) and none sits inside a parenthesis; headings, which are titles, are exempt."""
    for block in _blocks(_text(path)):
        found = len(re.findall(re.escape(LABEL), block, re.I))
        if not found:
            continue
        inside = sum(len(re.findall(re.escape(LABEL), t, re.I)) for t in TAGS.findall(block))
        assert found == inside, (path.name, block[:120])
        unlinked = re.sub(r"\]\([^)]*\)", "]", block)
        for m in re.finditer(re.escape(LABEL), unlinked, re.I):
            before = unlinked[:m.start()]
            assert before.count("(") == before.count(")"), (path.name, block[:120])


@pytest.mark.parametrize("path", OWNED, ids=[p.relative_to(ROOT).as_posix() for p in OWNED])
def test_no_command_block_carries_the_label(path):
    fence = False
    for number, line in enumerate(_text(path).split("\n"), 1):
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            assert LABEL not in line.lower(), f"{path.name}:{number}"
            if path.name == "reproduce.md" and line.lstrip().startswith("#"):
                assert "post hoc" not in line.lower(), f"{path.name}:{number}"


def test_the_index_rows_and_the_release_notes_carry_the_label_as_a_sentence():
    index = _text(DOCS / "README.md")
    assert ("| [`benchmark.md`](benchmark.md) | the bench: how to score a verifier written outside the repository on "
            "the controlled pool, and how the bench was checked. *Its scores are post hoc, exploratory (not "
            "pre-specified).* | living documentation |") in index
    assert (" | CMA-v2, the audit of where the labels and the requirement-list verifiers accept the same changes. *It is "
            f"{LABEL}.* |") in index
    changelog = _flat(_text(CHANGELOG))
    assert f"and an audit of the labels' blind spots (CMA-v2). *That audit is {LABEL}.*" in changelog
    assert f"*Any score of the bench is {LABEL}.*" in changelog
    assert ("It was added after the `fresh-v1` run was graded and analysed (decision log D87). *Any score it gives is "
            f"therefore {LABEL}.*") in _flat(_text(DOCS / "benchmark.md"))


# --- Where the repository names the agent tool and the model --------------------------------------------------------


def _tool_pattern() -> re.Pattern:
    """The agent tool's name, as the ingestion module that the command line's transcript parser lives in spells it."""
    stem = re.search(r"from \.ingest\.(\w+) import parse_\w+_jsonl", _text(ROOT / "src" / "tracecontract" / "cli.py"))
    first, _, rest = stem.group(1).partition("_")
    assert first and rest
    return re.compile(re.escape(first) + r"[ _-]?" + re.escape(rest), re.I)


def _model_identifier() -> str:
    found = set()
    for t in FAMS:
        for line in _text(ROOT / "data" / "controlled" / "transcripts" / f"{t}.jsonl").splitlines():
            message = json.loads(line).get("message") if line.strip() else None
            if isinstance(message, dict) and message.get("model"):
                found.add(message["model"])
    assert len(found) == 1
    return found.pop()


def _git_files() -> list[str]:
    done = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        pytest.skip("needs a git checkout")
    return done.stdout.splitlines()


def test_the_ai_assistance_note_says_where_the_records_name_the_agent_tool_and_the_model():
    note = _block(_text(README), "**AI assistance.**")
    rev = re.search(r'^RELEASE_REV = "(\w+)"', _text(ROOT / "scripts" / "verify_frozen_inputs.py"), re.M).group(1)
    assert ("By policy (D84) the paper names no model or agent tool, but the repository does. The agent tool is named "
            "in many places, among them the protocol, the decision log, the data card, the data manifests, the "
            "exported prompts, the provenance fields of the tasks and the runs, the ingestion code, the command-line "
            "help and some scripts, tests and guides; the decision log names the model family (D14, D47), and the "
            "committed transcripts of the controlled sessions record the session agent's model. Each commit message "
            f"through the release audit (`{rev}`) ends with a co-author line that names a model and a session line "
            "that links to an agent session's page. [`paper/README.md`](paper/README.md) lists the main places.") in note
    tool, files = _tool_pattern(), _git_files()

    def names(path: str) -> bool:
        return bool(tool.search((ROOT / path).read_text(encoding="utf-8", errors="replace")))

    assert names("experiments/protocol.md") and names("docs/decision_log.md") and names("docs/data_card.md")
    for prefix in ("data/manifests/", "experiments/prompts/", "scripts/", "tests/", "src/tracecontract/ingest/"):
        assert any(f.startswith(prefix) and names(f) for f in files), prefix
    assert tool.search("".join(p.stem for p in (ROOT / "src" / "tracecontract" / "ingest").glob("*.py")))
    # the command-line help, and a guide
    cli_help = re.findall(r'help="([^"]*)"', _text(ROOT / "src" / "tracecontract" / "cli.py"))
    assert any(tool.search(h) for h in cli_help)
    assert names("docs/your_own_sessions.md")
    # the provenance fields of the tasks and the runs
    for t in FAMS:
        task = ROOT / "tasks" / t
        assert tool.search(json.loads(_text(task / "contracts" / "full_session.json"))["created_by"]), t
        assert tool.search(json.loads(_text(task / "contracts" / "mapping_full_session.json"))["mapper"]), t
        assert tool.search(json.loads(_text(task / "provenance.json"))["capture_method"]), t
        for v in ("initial_plain", "full_plain", "llm_freeform", "reference_check"):
            assert tool.search(json.loads(_text(task / "verifiers" / v / "spec.json"))["generation"]["generator"]), v
    coverage = json.loads(_text(RUN / "analysis.json"))["coverage"]
    assert all(tool.search(coverage[t]["variants"]["full_session"]["mapper"]) for t in FAMS)
    # the model: its family in D14 and D47, and the session agent's model in each controlled transcript
    family = _model_identifier().split("-")[0]
    log = _text(DOCS / "decision_log.md")
    for n in (14, 47):  # the family's own word, not the part of the tool's name that it shares
        section = tool.sub("", log.split(f"\n### D{n}.")[1].split("\n### D")[0])
        assert re.search(rf"\b{re.escape(family)}\b", section, re.I), n


@pytest.mark.requires_history
def test_the_commit_messages_end_with_the_co_author_and_session_lines():
    """Every commit through the release audit, which the frozen check reads, so that later commits are not bound."""
    family = _model_identifier().split("-")[0]
    rev = re.search(r'^RELEASE_REV = "(\w+)"', _text(ROOT / "scripts" / "verify_frozen_inputs.py"), re.M).group(1)
    done = subprocess.run(["git", "log", "--no-merges", "--format=%H%x00%B%x01", rev], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", check=True)
    commits = [c.strip("\n").split("\x00", 1) for c in done.stdout.split("\x01") if c.strip()]
    assert commits
    for sha, body in commits:
        lines = [ln for ln in body.splitlines() if ln.strip()]
        assert len(lines) >= 2, sha
        assert lines[-2].startswith("Co-Authored-By: ") and re.search(re.escape(family), lines[-2], re.I), sha
        assert re.fullmatch(r"[A-Z][A-Za-z]*-Session: https://\S+", lines[-1]), sha


# --- The frozen files that relate the study's outputs to the industry essay -----------------------------------------


def test_the_essay_note_names_the_frozen_files_that_relate_the_outputs_to_its_problems():
    index = _text(DOCS / "README.md")
    note = _block(index, "**The industry essay.**")
    assert ("Two frozen files also relate the study's outputs to the problems that the essay states, as they were "
            "written: the frozen plan of CMA-v2 (`results/analyses/mutation-audit-v2/plan_frozen.md`, its §10 and §13) "
            f"and the prompt of the research sweep that drafted the brief (`{SWEEP}`).") in note
    plan_path = CMA / "plan_frozen.md"
    plan = _text(plan_path)
    novelty = plan.split("\n## 10. Novelty")[1].split("\n## 11.")[0]
    writeup = plan.split("\n## 13. Write-up")[1].split("\n## 14.")[0]
    publisher = re.search(r"\*\*Relevance to the (.+?) essay\*\*", novelty).group(1)
    assert f"**{publisher} framing.**" in writeup
    assert publisher.lower() not in note.lower()  # the note names the essay by its authors, not its publisher
    lock = json.loads(_text(CMA / "prereg_lock.json"))
    assert lock["plan_sha256"] == hashlib.sha256(plan_path.read_bytes()).hexdigest()  # frozen by its lock
    sweep = _text(ROOT / SWEEP)
    assert "INFERENCES about which research outputs would be relevant to these stated problems" in sweep
    assert "draft the research brief" in sweep
    frozen = _text(ROOT / "scripts" / "verify_frozen_inputs.py")
    assert re.search(r'^FROZEN_PATHS = \([^)]*"experiments/prompts"', frozen, re.M)  # frozen by the frozen check
