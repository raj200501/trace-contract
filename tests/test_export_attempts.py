"""The flat table of the analysed fresh-v1 attempts (scripts/export_attempts.py, data/fresh/fresh-v1/attempts_table.*).

The table is derived from the recorded run and the task records. These tests check that it regenerates byte for byte,
that every count it yields equals the run's published analysis (results/runs/fresh-v1/analysis.json), that each cell
equals the record it comes from when that record is read directly (without the analysis' code), that its Markdown file
documents every column and that the loading code shown there prints what the file says it prints. The last tests use
the run's records with one row changed in memory, to check the script's refusals. Nothing is graded.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from tracecontract.metrics import INFRA

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "export_attempts.py"
OUT = ROOT / "data" / "fresh" / "fresh-v1"
CSV_FILE, MD_FILE = OUT / "attempts_table.csv", OUT / "attempts_table.md"
RUN = ROOT / "results" / "runs" / "fresh-v1"
D19_LABELER = "builder:refcheck+regression+construction:v1"  # analysis.PILOT_LABELER (decision log D19)


def _module():
    spec = importlib.util.spec_from_file_location("export_attempts", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ex = _module()


@pytest.fixture(scope="module")
def rows() -> list[dict[str, str]]:
    with CSV_FILE.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def analysis() -> dict:
    return json.loads((RUN / "analysis.json").read_text(encoding="utf-8"))


def _attempts(rows):
    return [r for r in rows if r["origin"] == "fresh_attempt"]


def _counts(rows, col):
    """(violators accepted, violators), (invalid accepted, invalid), (valid rejected, valid) under D19's labels."""
    a = _attempts(rows)
    inv = [r for r in a if r["proposed_label_d19"] == "invalid"]
    val = [r for r in a if r["proposed_label_d19"] == "valid"]
    vio = [r for r in a if r["negative_type"] == "correction_violating"]
    return ((sum(r[col] == "pass" for r in vio), len(vio)), (sum(r[col] == "pass" for r in inv), len(inv)),
            (sum(r[col] != "pass" for r in val), len(val)))


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=ROOT, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# Regeneration
# ---------------------------------------------------------------------------


def test_the_committed_files_regenerate_byte_for_byte():
    p = _run("--check")
    assert p.returncode == 0, p.stderr
    assert "regenerates byte for byte: attempts_table.csv, attempts_table.md" in p.stdout


def test_check_reports_a_changed_file_and_a_protected_output_is_refused(tmp_path):
    out = tmp_path / "table"
    assert _run("--out", str(out)).returncode == 0
    assert (out / "attempts_table.csv").read_bytes() == CSV_FILE.read_bytes()
    assert (out / "attempts_table.md").read_bytes() == MD_FILE.read_bytes()
    assert _run("--check", "--out", str(out)).returncode == 0
    (out / "attempts_table.csv").write_text(CSV_FILE.read_text(encoding="utf-8").replace(",pass,", ",task_failure,", 1),
                                            encoding="utf-8")
    p = _run("--check", "--out", str(out))
    assert p.returncode == 1 and "attempts_table.csv" in p.stderr and "attempts_table.md" not in p.stderr
    (out / "attempts_table.md").unlink()
    p = _run("--check", "--out", str(out))
    assert p.returncode == 1 and "attempts_table.csv, attempts_table.md" in p.stderr
    for protected in ("results/analyses/attempts-table", "tasks/CS-01/table"):
        p = _run("--out", str(ROOT / protected))
        assert p.returncode == 2 and "refused, nothing written" in p.stderr
        assert not (ROOT / protected).exists()


def test_the_rows_are_built_the_same_way_twice():
    a, b = ex.build_table(ROOT), ex.build_table(ROOT)
    assert ex.outputs(a) == ex.outputs(b)


# ---------------------------------------------------------------------------
# The table's rows and the published analysis
# ---------------------------------------------------------------------------


def test_one_row_per_analysed_attempt_and_reference_solution(rows, analysis):
    assert list(rows[0]) == list(ex.NAMES)
    assert len(rows) == 83
    assert Counter(r["origin"] for r in rows) == {"fresh_attempt": 79, "reference": 4}
    keys = [(r["task_id"], r["candidate_id"]) for r in rows]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    assert sorted(r["candidate_id"] for r in rows if r["origin"] == "reference") == [
        "CS-01-reference", "CS-02-reference", "CS-03-reference", "CS-04-reference"]
    fresh = analysis["fresh_attempts"]
    assert fresh["n_attempts"] == len(_attempts(rows)) == 79
    excluded = {e["candidate_id"] for e in fresh["excluded"]}
    assert excluded == {"CS-02-fresh-A-final-1"} and excluded.isdisjoint(r["candidate_id"] for r in rows)
    graded = {json.loads(line)["candidate_id"] for line in (RUN / "results.jsonl").read_text(encoding="utf-8").splitlines()}
    assert graded - {r["candidate_id"] for r in rows} == excluded  # every other graded candidate has a row
    assert analysis["distinct_patches"]["n_distinct"] == 79  # so a count over the rows is the analysis' count


def test_the_lead_result_counts(rows):
    """The README's lead table, from the rows: correction violators accepted, false acceptance, false rejection."""
    got = {col: _counts(rows, col) for col in ex.OUTCOME_COLUMNS.values()}
    assert got == {
        "outcome_c1_initial_plain": ((24, 27), (24, 29), (13, 50)),
        "outcome_c2_initial_audited": ((24, 27), (24, 29), (13, 50)),
        "outcome_c3_full_plain": ((0, 27), (2, 29), (0, 50)),
        "outcome_c4_full_audited": ((0, 27), (2, 29), (6, 50)),
        "outcome_b1_repo_tests": ((0, 27), (0, 29), (34, 50)),
        "outcome_b2_llm_freeform": ((0, 27), (2, 29), (2, 50)),
    }


def test_every_condition_count_equals_the_published_analysis(rows, analysis):
    a = _attempts(rows)
    refs = [r for r in rows if r["origin"] == "reference"]
    labelled = [r for r in a if r["proposed_label_d19"] in ("valid", "invalid")]
    for cond, col in ex.OUTCOME_COLUMNS.items():
        c = analysis["conditions"][cond]
        (_, _), (fa, n_inv), (fr, n_val) = _counts(rows, col)
        assert (c["false_acceptance"]["num"], c["false_acceptance"]["den"]) == (fa, n_inv), cond
        assert (c["false_rejection"]["num"], c["false_rejection"]["den"]) == (fr, n_val), cond
        assert c["infrastructure"] == {"num": sum(r[col] in INFRA for r in a), "den": len(a)}
        assert c["excluded_unlabeled_or_ambiguous"] == len(a) - len(labelled)
        for task, v in c["per_task_rates"].items():
            sub = [r for r in a if r["task_id"] == task]
            inv = [r for r in sub if r["proposed_label_d19"] == "invalid"]
            val = [r for r in sub if r["proposed_label_d19"] == "valid"]
            assert v == {"fa_num": sum(r[col] == "pass" for r in inv), "fa_den": len(inv),
                         "fr_num": sum(r[col] != "pass" for r in val), "fr_den": len(val)}, (cond, task)
        for nt, v in analysis["by_negative_type"][cond].items():
            sub = [r for r in a if r["negative_type"] == nt]
            assert v == {"accepted": sum(r[col] == "pass" for r in sub), "n": len(sub)}, (cond, nt)
        assert set(analysis["by_negative_type"][cond]) == {r["negative_type"] for r in a if r["negative_type"]}
        outcomes = Counter(r[col] for r in refs)
        assert analysis["sanity"][cond]["reference"] == {"n": len(refs), "pass": outcomes["pass"],
                                                         "outcomes": dict(outcomes)}, cond


def test_the_second_labeling_equals_the_published_analysis(rows, analysis):
    a = _attempts(rows)
    il = analysis["independent_labeling"]
    agreement = il["agreement"]["by_stratum"]["fresh-v1"]
    assert agreement["agree"] == sum(r["proposed_label_d19"] == r["proposed_label_independent"] for r in a) == 77
    cross = Counter((r["proposed_label_d19"], r["proposed_label_independent"]) for r in a)
    for d19, row in agreement["crosstab"].items():
        for second, n in row.items():
            assert cross.get((d19, second), 0) == n, (d19, second)
    assert sorted(d["representative"] for d in agreement["disagreements"]) == sorted(
        r["candidate_id"] for r in a if r["proposed_label_d19"] != r["proposed_label_independent"])
    labels = Counter(r["proposed_label_independent"] for r in a)
    assert {k: v for k, v in il["labels"].items() if v} == dict(labels)
    for cond, col in ex.OUTCOME_COLUMNS.items():
        second = il["conditions"][cond]["independent_label"]
        inv = [r for r in a if r["proposed_label_independent"] == "invalid"]
        val = [r for r in a if r["proposed_label_independent"] == "valid"]
        assert (second["false_acceptance"]["num"], second["false_acceptance"]["den"]) == (
            sum(r[col] == "pass" for r in inv), len(inv)), cond
        assert (second["false_rejection"]["num"], second["false_rejection"]["den"]) == (
            sum(r[col] != "pass" for r in val), len(val)), cond
    refs = [r for r in rows if r["origin"] == "reference"]
    assert all(r["proposed_label_independent"] == "valid" for r in refs)
    assert all(v["reference"]["pass"] == 1 for v in il["sanity"].values())


def test_the_attempt_counts_equal_the_published_analysis(rows, analysis):
    a = _attempts(rows)
    by = analysis["fresh_attempts"]["by_configuration_variant"]
    assert set(by) == {f"{r['configuration']}/{r['variant']}" for r in a}
    for key, v in by.items():
        sub = [r for r in a if f"{r['configuration']}/{r['variant']}" == key]
        assert v["attempts"] == len(sub)
        assert v["solved"] == sum(r["proposed_label_d19"] == "valid" for r in sub)
        assert v["independent_label"]["solved"] == sum(r["proposed_label_independent"] == "valid" for r in sub)
        for task, f in v["per_family"].items():
            fam = [r for r in sub if r["task_id"] == task]
            assert f == {"attempts": len(fam), "solved": sum(r["proposed_label_d19"] == "valid" for r in fam)}
    u1 = analysis["fresh_attempts"]["u1_correction_violating"]
    first = [r for r in a if r["variant"] == "u1"]
    violators = [r for r in first if r["negative_type"] == "correction_violating"]
    assert (u1["attempts"], u1["correction_violating"]) == (len(first), len(violators)) == (40, 27)
    for cond, v in u1["graded_by"].items():
        col = ex.OUTCOME_COLUMNS[cond]
        assert v == {"accepted": sum(r[col] == "pass" for r in violators), "n": len(violators)}
    assert all(r["proposed_label_d19"] == "valid" for r in a if r["variant"] == "final")  # 39 of 39


def test_the_labels_equal_the_published_analysis(rows, analysis):
    for r in _attempts(rows):
        found = [c for c in analysis["labels"][r["task_id"]]["strata"]["fresh-v1"]["candidates"]
                 if c["candidate"] == r["candidate_id"]]
        assert len(found) == 1, r["candidate_id"]
        assert found[0]["proposed"] == r["proposed_label_d19"]
        assert found[0]["violated"] == [x for x in r["violated_requirements_d19"].split(";") if x]


# ---------------------------------------------------------------------------
# Each cell and the record it comes from, read directly
# ---------------------------------------------------------------------------


def test_each_outcome_equals_the_recorded_result(rows):
    recorded: dict[tuple[str, str], str] = {}
    for line in (RUN / "results.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        key = (r["candidate_id"], r["verifier_id"])
        assert key not in recorded
        recorded[key] = r["outcome"]
    second = {"pass": "valid", "task_failure": "invalid"}
    for row in rows:
        for cond, col in ex.OUTCOME_COLUMNS.items():
            assert row[col] == recorded[(row["candidate_id"], cond)], (row["candidate_id"], cond)
        assert row["proposed_label_independent"] == second.get(recorded[(row["candidate_id"], "independent_label")],
                                                               "ambiguous")


def test_each_label_and_patch_equals_its_candidate_record(rows):
    for row in rows:
        rec = json.loads((ROOT / row["candidate_file"]).read_text(encoding="utf-8"))
        assert rec["candidate_id"] == row["candidate_id"] and rec["task_id"] == row["task_id"]
        assert rec["origin"] == row["origin"]
        assert hashlib.sha256(rec["patch"].encode("utf-8")).hexdigest() == rec["patch_sha256"] == row["patch_sha256"]
        assert not [lb for lb in rec["labels"] if lb["labeler_kind"] == "human"] and row["human_label"] == ""
        d19 = [lb for lb in rec["labels"] if lb["labeler"] == D19_LABELER]
        if row["origin"] == "reference":
            assert not d19 and "attempt" not in rec
            assert row["proposed_label_d19"] == row["violated_requirements_d19"] == row["attempt_id"] == ""
            assert row["configuration"] == row["variant"] == row["negative_type"] == ""
            assert row["candidate_file"] == f"tasks/{row['task_id']}/candidates/{row['candidate_id']}.json"
            continue
        assert row["proposed_label_d19"] == d19[-1]["value"]
        assert row["violated_requirements_d19"] == ";".join(d19[-1]["violated_requirements"])
        att = rec["attempt"]
        assert (row["attempt_id"], row["configuration"], row["variant"]) == (
            att["attempt_id"], att["configuration"], att["variant"])
        assert row["attempt_id"] == row["candidate_id"]
        assert row["candidate_file"] == f"tasks/{row['task_id']}/strata/fresh-v1/candidates/{row['candidate_id']}.json"
        assert (row["negative_type"] == "") == (row["proposed_label_d19"] == "valid")


def test_the_join_rules_in_the_markdown_file_hold(rows):
    """The instruction from its template and workspace, and the attempt records keyed by attempt id."""
    ins = json.loads((OUT / "instructions.json").read_text(encoding="utf-8"))
    by_id = {a["attempt_id"]: a for a in ins["attempts"]}
    for row in _attempts(rows):
        a = by_id[row["attempt_id"]]
        text = ins["templates"][f"{row['task_id']}/{row['variant']}"]["text"].replace("{WORKSPACE}", a["workspace"])
        rec = json.loads((ROOT / row["candidate_file"]).read_text(encoding="utf-8"))
        assert hashlib.sha256(text.encode("utf-8")).hexdigest() == a["instruction_sha256"] == rec["attempt"][
            "instruction_sha256"]
        records = json.loads((OUT / f"attempts_{row['task_id']}.json").read_text(encoding="utf-8"))
        entry = [e for e in records["attempts"] if e["id"] == row["attempt_id"]]
        assert len(entry) == 1 and entry[0]["patch_sha256"] == row["patch_sha256"]
        assert entry[0]["candidate"] == row["candidate_file"]


# ---------------------------------------------------------------------------
# The Markdown file
# ---------------------------------------------------------------------------


def _blocks(md: str) -> list[tuple[str, str]]:
    return re.findall(r"^```(\w+)\n(.*?)\n```$", md, flags=re.S | re.M)


def test_the_markdown_file_documents_every_column_and_keeps_the_prose_rules():
    md = MD_FILE.read_text(encoding="utf-8")
    documented = re.findall(r"^\| `([a-z0-9_]+)` \|", md, flags=re.M)
    assert documented == list(ex.NAMES)
    flat = " ".join(md.split())
    for phrase in ("Every label is a model proposal", "No human label exists", "The pool is public",
                   "post hoc, exploratory (not pre-specified)", "pd.read_csv", "csv.DictReader"):
        assert phrase in flat
    fence = False
    for line in md.splitlines():
        if line.startswith("```"):
            fence = not fence
            continue
        assert len(line) <= 118 or line.startswith("|"), line
        assert line.count("`") % 2 == 0 or fence, f"a code span is split across lines: {line}"
    for target in re.findall(r"\]\(([^)]+)\)", md):
        assert (OUT / target).resolve().exists(), target


def test_the_csv_snippet_prints_what_the_markdown_file_says():
    md = MD_FILE.read_text(encoding="utf-8")
    blocks = _blocks(md)
    code = [b for lang, b in blocks if lang == "python" and "import csv" in b]
    printed = [b for lang, b in blocks if lang == "text"]
    assert len(code) == 1 and len(printed) == 1
    p = subprocess.run([sys.executable, "-I", "-c", code[0]], cwd=ROOT, capture_output=True, text=True, check=False)
    assert p.returncode == 0, p.stderr
    assert p.stdout == printed[0] + "\n"
    pandas_code = [b for lang, b in blocks if lang == "python" and "import pandas" in b]
    assert pandas_code == [ex.PANDAS_SNIPPET]  # run by hand with pandas 3.1.2: the same output


# ---------------------------------------------------------------------------
# Helpers and refusals
# ---------------------------------------------------------------------------


def test_wrapping_keeps_code_spans_whole_and_lines_short():
    text = " ".join(["word"] * 40 + ["`a code span with spaces`"] + ["x"] * 60 + ["`another one`"])
    lines = ex._wrap(text, "* ", "  ")
    assert all(len(line) <= ex.WIDTH for line in lines)
    assert all(line.count("`") % 2 == 0 for line in lines)
    assert " ".join(line[2:] for line in lines) == text
    assert ex._join(["`a`"]) == "`a`" and ex._join(["a", "b"]) == "a and b" and ex._join(["a", "b", "c"]) == "a, b and c"
    assert ex._words(4) == "four" and ex._words(83) == "83"


def _patched(monkeypatch, change):
    real = ex.build_rows

    def fake(*args, **kwargs):
        rows, meta = real(*args, **kwargs)
        return change(rows), meta

    monkeypatch.setattr(ex, "build_rows", fake)


@pytest.mark.parametrize("change, message", [
    (lambda rows: [replace(r, origin="noop") if r.candidate_id == "CS-01-reference" else r for r in rows],
     "origin 'noop'"),
    (lambda rows: [r for r in rows if not (r.candidate_id == "CS-03-fresh-B-u1-2" and r.condition == "full_plain")],
     "CS-03 CS-03-fresh-B-u1-2: no outcome under full_plain"),
    (lambda rows: rows + [rows[0]], "two outcomes under"),
    (lambda rows: [replace(r, outcome="skipped") if r.candidate_id == "CS-04-fresh-A-u1-1" else r for r in rows],
     "which the table does not document"),
    (lambda rows: [replace(r, condition="diff_derived") if r.condition == "repo_tests" else r for r in rows],
     "condition 'diff_derived' is not one of the table's"),
])
def test_records_the_table_cannot_document_are_refused(monkeypatch, change, message):
    _patched(monkeypatch, change)
    with pytest.raises(ex.ExportError, match=re.escape(message)):
        ex.build_table(ROOT)
