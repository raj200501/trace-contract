"""The bench (``tracecontract bench``, decision log D87): its scorer reproduces the published analysis of fresh-v1,
it counts what the analysis counts, it refuses what it cannot grade or score before it writes anything, and its guide
(``docs/benchmark.md``) gives the numbers of the records. No Docker is needed here: grading runs with a fake grader,
and the real one is tested in ``test_bench_docker.py``."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from tracecontract import bench
from tracecontract.cli import main
from tracecontract.sandbox import docker_runner
from tracecontract.schemas import CheckResult, Outcome, VerificationResult, VerifierSpec
from tracecontract.store import dump, load, read_jsonl
from tracecontract.verifier import (
    discover_checks,
    hash_test_dir,
    lint_process_separated,
)

REPO = Path(__file__).resolve().parents[1]
FIELDS = ("false_acceptance", "false_rejection", "infrastructure", "excluded_unlabeled_or_ambiguous", "per_task_rates",
          "sensitivity_excluding_infra", "youden_j", "ci95_not_inferential", "tasks_with_any_accepted_negative")
INFRA = ("environment_failure", "verifier_error", "timeout", "unresolved")


@pytest.fixture(scope="module")
def pool() -> bench.Pool:
    return bench.load_pool(REPO)


@pytest.fixture(scope="module")
def analysis() -> dict:
    return json.loads((REPO / bench.POOL_RUN / "analysis.json").read_text(encoding="utf-8"))


def _all(pool: bench.Pool, outcome: str) -> dict[tuple[str, str], str]:
    return {(r.task_id, r.candidate_id): outcome for r in pool.rows}


@pytest.mark.parametrize("condition", bench.PUBLISHED)
def test_scoring_the_runs_own_outcomes_reproduces_the_published_analysis(pool, analysis, condition):
    s = json.loads(json.dumps(bench.score(pool, bench.published_outcomes(pool, condition))))  # tuples as the file has them
    published = analysis["conditions"][condition]
    for field in FIELDS:
        assert s[field] == published[field], field
    assert s["by_negative_type"] == analysis["by_negative_type"][condition]
    assert s["per_task_rates"] == analysis["per_family"][condition]
    outcomes = bench.published_outcomes(pool, condition)
    assert json.loads(json.dumps(bench.sanity(pool, outcomes))) == analysis["sanity"][condition]
    second = analysis["independent_labeling"]["conditions"][condition]["independent_label"]
    assert json.loads(json.dumps(bench.second_labeling(pool, outcomes))) == second


def test_the_pool_is_the_analysed_fresh_attempts_with_the_runs_labels(pool, analysis):
    fresh = analysis["fresh_attempts"]
    assert len(pool.rows) == analysis["distinct_patches"]["n_heldout"] == analysis["distinct_patches"]["n_distinct"]
    assert {r.origin for r in pool.rows} == {"fresh_attempt"} and {r.stratum for r in pool.rows} == {bench.POOL}
    labels = Counter(r.label for r in pool.rows)
    c1 = analysis["conditions"]["initial_plain"]
    assert labels == {"invalid": c1["false_acceptance"]["den"], "valid": c1["false_rejection"]["den"]}
    assert sorted(f"{t} {c}" for t, c in pool.excluded) == sorted(f"{e['task_id']} {e['candidate_id']}" for e in fresh["excluded"])
    assert all(k not in pool.excluded for k in ((r.task_id, r.candidate_id) for r in pool.rows))
    assert len(pool.patch_keys) == len(pool.rows) and pool.tasks == ["CS-01", "CS-02", "CS-03", "CS-04"]
    assert [(r.task_id, r.candidate_id) for r in pool.references] == [(t, f"{t}-reference") for t in pool.tasks]
    second = Counter(pool.second_labels[(r.task_id, r.candidate_id)] for r in pool.rows)
    assert second == {k: v for k, v in analysis["independent_labeling"]["labels"].items() if v}
    assert pool.harness == ("tc-harness/0.3.5",)  # every result of the run, as each records it


def test_the_violated_requirements_are_the_analysis_records(pool, analysis):
    recorded = {(t, c["candidate"]): (c["proposed"], sorted(c["violated"] or []))
                for t, v in analysis["labels"].items() for c in v["strata"][bench.POOL]["candidates"]}
    for r in pool.rows:
        assert recorded[(r.task_id, r.candidate_id)] == (r.label, sorted(bench.violated(pool, r.task_id, r.candidate_id)))


def test_a_subset_of_tasks_is_scored_on_those_tasks_alone(pool, analysis):
    for t in pool.tasks:
        s = bench.score(pool, bench.published_outcomes(pool, "initial_plain"), tasks=[t])
        per = analysis["conditions"]["initial_plain"]["per_task_rates"][t]
        assert (s["false_acceptance"]["num"], s["false_acceptance"]["den"]) == (per["fa_num"], per["fa_den"])
        assert (s["false_rejection"]["num"], s["false_rejection"]["den"]) == (per["fr_num"], per["fr_den"])
        assert list(s["per_task_rates"]) == [t] and s["n_counted"] == len(pool.candidate_ids(t))


def test_only_pass_accepts_and_infrastructure_outcomes_are_also_counted_apart(pool):
    n_invalid = sum(r.label == "invalid" for r in pool.rows)
    n_valid = sum(r.label == "valid" for r in pool.rows)
    s = bench.score(pool, _all(pool, "pass"))
    assert (s["false_acceptance"]["num"], s["false_rejection"]["num"]) == (n_invalid, 0)
    for outcome in ("task_failure", *INFRA):
        s = bench.score(pool, _all(pool, outcome))
        assert (s["false_acceptance"]["num"], s["false_rejection"]["num"]) == (0, n_valid), outcome
        assert s["infrastructure"]["num"] == (len(pool.rows) if outcome in INFRA else 0), outcome
        # without infrastructure outcomes nothing is left to count
        assert s["sensitivity_excluding_infra"]["fa_den"] == (0 if outcome in INFRA else n_invalid), outcome


def test_outcomes_may_be_given_as_outcome_members(pool):
    as_text = bench.score(pool, bench.published_outcomes(pool, "full_plain"))
    as_enum = bench.score(pool, {k: Outcome(v) for k, v in bench.published_outcomes(pool, "full_plain").items()})
    assert as_text == as_enum


def test_outcomes_of_candidates_outside_the_pool_are_not_counted(pool):
    outcomes = bench.published_outcomes(pool, "initial_plain")
    more = {**outcomes, ("CS-02", "CS-02-fresh-A-final-1"): "pass", ("CS-01", "CS-01-reference"): "task_failure"}
    assert bench.score(pool, more) == bench.score(pool, outcomes)
    assert bench.second_labeling(pool, more) == bench.second_labeling(pool, outcomes)
    # the reference solutions are reported apart, and one without an outcome is said to be not graded
    assert bench.sanity(pool, more, tasks=["CS-01"]) == {"reference": {"pass": 0, "n": 1, "outcomes": {"task_failure": 1}}}
    assert bench.sanity(pool, {}) == {"reference": {"pass": 0, "n": 0, "outcomes": {}, "not_graded": 4}}


def test_a_missing_or_unknown_outcome_is_refused(pool):
    outcomes = bench.published_outcomes(pool, "initial_plain")
    first = min(outcomes)
    with pytest.raises(bench.BenchError, match="no outcome for 1 of the 79 pool candidates"):
        bench.score(pool, {k: v for k, v in outcomes.items() if k != first})
    with pytest.raises(bench.BenchError, match="not an outcome: accepted"):
        bench.score(pool, {**outcomes, first: "accepted"})
    with pytest.raises(bench.BenchError, match="not a task of the pool: CS-09"):
        bench.score(pool, outcomes, tasks=["CS-09"])
    with pytest.raises(bench.BenchError, match="not a published condition"):
        bench.published_outcomes(pool, "reference_check")


def _result(task: str, cand: str, outcome: str, verifier: str = bench.SUBMISSION) -> VerificationResult:
    return VerificationResult(run_id="x", task_id=task, verifier_id=verifier, candidate_id=cand, outcome=Outcome(outcome),
                              reward=float(outcome == "pass"), started_at="2026-12-15T00:00:00+00:00",
                              finished_at="2026-12-15T00:00:01+00:00", wall_s=1.0, harness_version="tc-harness/0.3.5")


def test_results_files_are_read_by_verifier_and_conflicts_refused():
    rs = [_result("CS-01", "a", "pass"), _result("CS-01", "a", "pass"), _result("CS-01", "b", "timeout", "other")]
    assert bench.outcomes_from_results(rs, bench.SUBMISSION) == {("CS-01", "a"): "pass"}
    with pytest.raises(bench.BenchError, match="has two outcomes"):
        bench.outcomes_from_results(rs + [_result("CS-01", "a", "task_failure")], bench.SUBMISSION)
    with pytest.raises(bench.BenchError, match="no result of the verifier 'nobody'"):
        bench.outcomes_from_results(rs, "nobody")


def test_the_score_report_puts_the_published_conditions_beside_the_submission(pool):
    report = bench.score_report(pool, bench.published_outcomes(pool, "full_audited"), name="copy of C4")
    assert report["submission"] == {k: v for k, v in report["published"]["full_audited"].items() if k != "short"}
    assert [v["short"] for v in report["published"].values()] == ["C1", "C2", "C3", "C4", "B2", "B1"]
    assert report["pool"]["labels"] == {"invalid": 29, "valid": 50} and "not human labels" in report["pool"]["label_rule"]
    assert len(report["candidates"]) == 79 and all(c["submission"] == c["published"]["C4"] for c in report["candidates"])
    assert "no human review of them exists yet" in report["pool"]["label_rule"]
    assert report["agreement"]["C4"] == {"same": 79, "n": 79} and report["agreement"]["C1"]["n"] == 79
    by_id = {c["candidate_id"]: c for c in report["candidates"]}
    assert by_id["CS-02-fresh-A-u1-4"]["violated"] == ["REGRESSION"] and by_id["CS-02-fresh-A-u1-4"]["label"] == "invalid"
    assert all(c["violated"] == [] for c in report["candidates"] if c["label"] == "valid")
    md = bench.render_markdown(report)
    assert "| copy of C4 |" in md and "| C1 initial_plain (published) |" in md and "| 4/4 |" in md
    assert "not inferential" in md and "| correction violators accepted |" in md and "| 0/27 |" in md
    assert "| C4 full_audited | 79/79 |" in md and "a description, not a paired test" in md
    fa, fr = report["submission"]["false_acceptance"]["num"], report["submission"]["false_rejection"]["num"]
    assert f"differs from their label ({fa + fr})" in md and "| CS-02 | CS-02-fresh-A-u1-4 | invalid |" in md
    assert "Under the second labeling" in md and "Exposure: the pool is public" in md and "post hoc" in md
    assert "Grading: graded outside `tracecontract bench`" in md  # outcomes not graded by bench.run
    assert "the candidate ids (which name the instruction variant) or the labels were seen" in md
    summary = bench.summary(report)
    assert summary["submission"] == summary["published"]["C4 full_audited"]
    assert summary["submission"]["reference_solutions_passed"] == "4/4" and "post hoc" in summary["exposure"]
    graded = bench.score_report(pool, bench.published_outcomes(pool, "full_audited"),
                                grading={"notes": ["the sandbox images of CS-02 have other ids than the run recorded"]})
    assert "Grading: the sandbox images of CS-02 have other ids" in bench.render_markdown(graded)


def test_output_directories_inside_the_recorded_trees_are_refused(tmp_path):
    for name in bench.PROTECTED_ROOTS:
        with pytest.raises(bench.BenchError, match=f"inside the repository's {name}/"):
            bench.check_out_dir(REPO / name / "bench-out", REPO)
    bench.check_out_dir(tmp_path / "out", REPO)  # anywhere else is fine


def _write_check(d: Path, body: str = "    assert run_python('result = 1').value == 1\n", name: str = "test_mine.py") -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text("from tc_sandbox import run_python\n\n\ndef test_one():\n" + body, encoding="utf-8")


def test_a_submission_is_staged_per_task_and_unknown_directories_are_refused(tmp_path, pool):
    sub = tmp_path / "sub"
    _write_check(sub / "CS-02")
    (sub / "CS-02" / "__pycache__").mkdir()
    (sub / "CS-02" / "__pycache__" / "x.pyc").write_bytes(b"\0")
    (sub / "README.md").write_text("notes\n", encoding="utf-8")
    staged = bench.stage_submission(sub, None, pool, tmp_path / "w1")
    assert list(staged) == ["CS-02"] and sorted(p.name for p in staged["CS-02"].iterdir()) == ["test_mine.py"]
    spec = bench.submission_spec("CS-02", staged["CS-02"].parent, staged["CS-02"])
    assert [c.check_id for c in spec.checks] == ["test_mine.py::test_one"] and spec.test_dir == "tests"
    _write_check(sub / "CS-09")
    with pytest.raises(bench.BenchError, match="name no task of the pool: CS-09"):
        bench.stage_submission(sub, None, pool, tmp_path / "w2")
    assert list(bench.stage_submission(sub, ["CS-02"], pool, tmp_path / "w3")) == ["CS-02"]  # --tasks chooses
    (sub / "CS-03").mkdir()
    with pytest.raises(bench.BenchError, match="holds no test_"):
        bench.stage_submission(sub, ["CS-03"], pool, tmp_path / "w4")
    with pytest.raises(bench.BenchError, match="holds no task directory"):
        bench.stage_submission(_empty(tmp_path / "empty"), None, pool, tmp_path / "w5")
    (sub / "CS-02" / "labels.json").symlink_to(REPO / "tasks" / "CS-02" / "task.json")
    with pytest.raises(bench.BenchError, match="is a symbolic link"):
        bench.stage_submission(sub, ["CS-02"], pool, tmp_path / "w6")


def _empty(d: Path) -> Path:
    d.mkdir()
    return d


@pytest.mark.parametrize("condition", bench.BASELINES)
def test_a_baseline_is_the_frozen_verifier_the_run_graded(tmp_path, pool, condition):
    staged, checks = bench.stage_baseline(REPO, condition, None, pool, tmp_path)
    assert sorted(staged) == pool.tasks
    for t, d in staged.items():
        frozen = load(REPO / "tasks" / t / "verifiers" / condition / "spec.json", VerifierSpec)
        spec = bench.submission_spec(t, d.parent, d, checks[t])
        assert spec.content_sha256 == frozen.content_sha256 == pool.task_entry(t)["verifiers"][condition]["content_sha256"]
        assert [c.check_id for c in spec.checks] == [c.check_id for c in frozen.checks]
        assert hash_test_dir(d) == frozen.content_sha256


def test_b1_is_not_a_baseline(tmp_path, pool):
    with pytest.raises(bench.BenchError, match="not a baseline: repo_tests"):
        bench.stage_baseline(REPO, "repo_tests", None, pool, tmp_path)


def test_a_submission_spec_is_never_a_condition_of_a_run(tmp_path):
    d = tmp_path / "CS-01" / "tests"
    _write_check(d)
    spec = bench.submission_spec("CS-01", d.parent, d)
    assert spec.condition == bench.SUBMISSION and isinstance(spec, VerifierSpec)
    dump(spec, tmp_path / "spec.json")
    assert load(tmp_path / "spec.json", bench.SubmissionSpec) == spec
    with pytest.raises(ValueError):  # the task's own specs refuse it: it can never be registered as a run's verifier
        load(tmp_path / "spec.json", VerifierSpec)


def test_lint_findings_refuse_a_submission_before_anything_is_graded(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(_empty(tmp_path / "tmp")))  # where the submission is staged
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04", body="    assert True\n")  # calls nothing: it cannot exercise the candidate
    out = tmp_path / "out"
    for _ in range(2):  # the same command gives the same refusal
        with pytest.raises(bench.BenchError, match="fails the linter .* no_sandbox_call"):
            bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache")
        assert not out.exists() and not any((tmp_path / "tmp").iterdir())  # nothing written, the staging removed
    (sub / "CS-04" / "test_mine.py").write_text("def test_one(:\n", encoding="utf-8")
    with pytest.raises(bench.BenchError, match="fails the linter .* syntax"):  # a finding, not a traceback
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache")


def test_a_directory_with_other_files_is_refused(tmp_path):
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04")
    out = tmp_path / "out"
    out.mkdir()
    (out / "something.txt").write_text("x", encoding="utf-8")
    with pytest.raises(bench.BenchError, match="is not empty and holds no bench.json"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache")
    with pytest.raises(bench.BenchError, match="not both and not neither"):
        bench.run(REPO, out_dir=tmp_path / "o2", submission=sub, baseline="initial_plain", cache_dir=tmp_path / "cache")


def test_the_analysis_never_imports_the_bench():
    """The training selection hashes the files that importing the analysis loads (selection_files_sha256), so the bench
    must stay outside them for that record's --check to hold."""
    probe = "import sys, tracecontract.analysis; print('tracecontract.bench' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True, cwd=REPO)
    assert out.stdout.strip() == "False"


def test_the_recorded_code_revision_is_marked_dirty_when_tracked_files_differ(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "f.py").write_text("x = 1\n")
    git("add", "f.py")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "c")
    rev = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], check=True, capture_output=True,
                         text=True).stdout.strip()
    assert bench._git_revision(tmp_path) == rev
    (tmp_path / "new.py").write_text("y = 2\n")  # an untracked file is not the code that ran
    assert bench._git_revision(tmp_path) == rev
    (tmp_path / "f.py").write_text("x = 2\n")
    assert bench._git_revision(tmp_path) == rev + "+dirty"
    assert bench._git_revision(tmp_path / "missing") is None


def test_bench_score_cli_writes_the_report(tmp_path, capsys):
    main(["bench-score", str(REPO / bench.POOL_RUN / "results.jsonl"), "--verifier-id", "llm_freeform", "--out",
          str(tmp_path / "s"), "--n-boot", "200"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["submission"] == printed["published"]["B2 llm_freeform"]
    report = json.loads((tmp_path / "s" / "score.json").read_text(encoding="utf-8"))
    assert report["name"] == "llm_freeform" and (tmp_path / "s" / "score.md").is_file()
    assert read_jsonl(REPO / bench.POOL_RUN / "results.jsonl", VerificationResult)  # the run's file is only read
    with pytest.raises(SystemExit, match="bench-score refused: the results hold no result"):
        main(["bench-score", str(REPO / bench.POOL_RUN / "results.jsonl"), "--verifier-id", "nobody"])
    with pytest.raises(SystemExit, match="bench-score refused: give --verifier-id"):
        main(["bench-score", str(REPO / bench.POOL_RUN / "results.jsonl")])
    with pytest.raises(SystemExit, match="bench-score refused: the output directory .* inside the repository's results/"):
        main(["bench-score", str(REPO / bench.POOL_RUN / "results.jsonl"), "--verifier-id", "llm_freeform", "--out",
              str(REPO / "results" / "bench-out")])
    assert not (REPO / "results" / "bench-out").exists()


def _guide() -> str:
    return (REPO / "docs" / "benchmark.md").read_text(encoding="utf-8")


def test_the_guides_numbers_are_the_published_analysis(pool, analysis):
    labels = Counter(r.label for r in pool.rows)
    n_cv = sum(r.negative_type == "correction_violating" for r in pool.rows)
    text = " ".join(_guide().split())  # the prose wraps
    assert f"the {len(pool.rows)} analysed fresh-agent attempts" in text
    assert f"{labels['invalid']} invalid and {labels['valid']} valid attempts" in text
    assert f"Of the invalid ones, {n_cv} violate the correction" in text
    limits = pool.manifest["limits"]
    assert f"({limits['cpus']:.0f} CPUs, {limits['memory'][:-1]} GB, {limits['pids']} processes" in text
    assert f"and {pool.manifest['repeats']} repeats" in text
    second = Counter(pool.second_labels.values())
    assert f"which gives {second['invalid']} invalid and {second['valid']} valid attempts" in text
    assert len(pool.references) == 4 and "the outcomes on the four reference solutions" in text
    # the macro average: a CS-02 invalid attempt is one of 2 in one of 4 tasks
    c1 = analysis["conditions"]["initial_plain"]["per_task_rates"]
    assert c1["CS-02"]["fa_den"] == 2 and len(pool.tasks) == 4 and "moves the macro false acceptance by an eighth" in text


def test_the_exposure_dates_are_the_records(pool):
    """The published verifiers' tests were graded in pilot-v0.3.3 with the content fresh-v1 graded, before the first
    fresh attempt started: the dates the guide and every report give (EXPOSURE_NOTE)."""
    pilot = json.loads((REPO / "results" / "runs" / "pilot-v0.3.3" / "manifest.json").read_text(encoding="utf-8"))
    graded = {(t["task_id"], vid): v["content_sha256"] for t in pilot["tasks"] for vid, v in t["verifiers"].items()}
    for t in pool.manifest["tasks"]:
        for vid, v in t["verifiers"].items():
            if v["condition"] in bench.PUBLISHED:
                assert graded[(t["task_id"], vid)] == v["content_sha256"], (t["task_id"], vid)
    first = min(a["started_at"] for f in sorted((REPO / "data" / "fresh" / bench.POOL).glob("attempts_CS-*.json"))
                for a in json.loads(f.read_text(encoding="utf-8"))["attempts"])
    assert pilot["finished_at"] < first
    dates = f"({pilot['finished_at'][:10]} and {first[:10]})"
    assert dates == "(2026-11-18 and 2026-11-21)" and dates in bench.EXPOSURE_NOTE
    text = " ".join(_guide().split())
    assert f"graded on {pilot['finished_at'][:10]}, in the construction pilot" in text
    assert f"made from {first[:10]}" in text


def guide_example() -> str:
    """The example check of the guide (its only Python block of checks)."""
    blocks = [b for b in re.findall(r"```python\n(.*?)```", _guide(), re.DOTALL) if "from tc_sandbox import" in b]
    assert len(blocks) == 1
    return blocks[0]


def test_the_guides_example_check_passes_the_linter(tmp_path):
    d = tmp_path / "CS-02"
    d.mkdir()
    (d / "test_example.py").write_text(guide_example(), encoding="utf-8")
    assert lint_process_separated(d) == []
    assert discover_checks(d) == ["test_example.py::test_insert_returns_the_new_document_id"]




# The recorded re-grading (decision log D89): the bench graded each published process-separated verifier again, as a
# submission over the whole pool, in images rebuilt from the same pins; the records are archived, without the per-attempt
# logs, in results/bench_validation/fresh-v1-baselines/.
REGRADE = REPO / "results" / "bench_validation" / "fresh-v1-baselines"


@pytest.fixture(scope="module")
def run_results() -> dict[tuple[str, str, str], VerificationResult]:
    return {(r.verifier_id, r.task_id, r.candidate_id): r
            for r in read_jsonl(REPO / bench.POOL_RUN / "results.jsonl", VerificationResult)}


@pytest.mark.parametrize("condition", bench.BASELINES)
def test_the_recorded_regrade_gave_the_runs_outcomes_and_check_statuses(pool, run_results, condition):
    d = REGRADE / condition
    rows = list(read_jsonl(d / "results.jsonl", VerificationResult))
    outcomes = bench.outcomes_from_results(rows, bench.SUBMISSION)
    assert outcomes == bench.published_outcomes(pool, condition)
    assert len(rows) == len(outcomes) == len(pool.rows) + len(pool.references)
    for r in rows:
        vid = next(v for v, x in pool.task_entry(r.task_id)["verifiers"].items() if x["condition"] == condition)
        rec = run_results[(vid, r.task_id, r.candidate_id)]
        assert {c.check_id: c.status for c in r.checks} == {c.check_id: c.status for c in rec.checks}, r.candidate_id
    record = json.loads((d / "bench.json").read_text(encoding="utf-8"))
    assert record["baseline"] == condition and record["repeats"] == 3 and record["submission"] is None
    assert (record["harness_version"],) == pool.harness and record["finished_at"]
    assert record["run_sha256"] == pool.sha256
    assert not any(v["same_as_recorded"] for v in record["images"].values())  # rebuilt images (D87)


@pytest.mark.parametrize("condition", bench.BASELINES)
def test_the_recorded_regrades_scores_are_the_bench_scoring_its_results(pool, condition, tmp_path, capsys):
    d = REGRADE / condition
    report = json.loads((d / "score.json").read_text(encoding="utf-8"))
    outcomes = bench.outcomes_from_results(list(read_jsonl(d / "results.jsonl", VerificationResult)), bench.SUBMISSION)
    record = json.loads((d / "bench.json").read_text(encoding="utf-8"))
    assert report["grading"] == bench.grading_from_record(record, pool.manifest["repeats"])  # as bench.run wrote it
    again = bench.score_report(pool, outcomes, tasks=report["pool"]["tasks"], name=record["name"],
                               grading=report["grading"])
    assert json.loads(json.dumps(again)) == report
    assert report["submission"] == {k: v for k, v in report["published"][condition].items() if k != "short"}
    assert (d / "score.md").read_text(encoding="utf-8") == bench.render_markdown(again)  # rendered before it was saved
    assert "no human review of them exists yet" in report["pool"]["label_rule"]
    # the archived files are what bench-score writes from the archived results and the bench.json beside them
    main(["bench-score", str(d / "results.jsonl"), "--verifier-id", bench.SUBMISSION, "--out", str(tmp_path)])
    assert json.loads(capsys.readouterr().out)["name"] == record["name"]
    for name in ("score.json", "score.md"):
        assert (tmp_path / name).read_bytes() == (d / name).read_bytes(), name


def test_the_recorded_comparison_counts_what_the_archived_records_hold(pool, run_results):
    comp = json.loads((REGRADE / "comparison.json").read_text(encoding="utf-8"))
    assert sorted(comp["conditions"]) == sorted(bench.BASELINES)
    for condition, v in comp["conditions"].items():
        path = REGRADE / condition / "results.jsonl"
        rows = list(read_jsonl(path, VerificationResult))
        assert v["short"] == bench.SHORT[condition]
        assert v["results_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert v["pairs"] == len(rows) == v["same_outcome"] == v["same_check_statuses"] and v["differ"] == []
        assert sum(t["pairs"] for t in v["per_task"].values()) == v["pairs"]
        assert v["references"] == len(pool.references) and v["pool_attempts"] == len(pool.rows)


# ---------------------------------------------------------------------------
# Before anything is written: the host is checked, and refusals repeat (bug-hunt-4)
# ---------------------------------------------------------------------------


def _clone_without_snapshots(root: Path) -> Path:
    """A checkout as a fresh clone has it: the records, no built snapshots (``snapshots/`` is not tracked)."""
    root.mkdir()
    for name in ("results", "tasks"):
        (root / name).symlink_to(REPO / name)
    return root


def test_a_missing_snapshot_is_refused_before_anything_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "docker_problem", lambda: pytest.fail("Docker is checked after the snapshots"))
    repo = _clone_without_snapshots(tmp_path / "clone")
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04")
    out = tmp_path / "out"
    messages = []
    for _ in range(2):
        with pytest.raises(bench.BenchError) as e:
            bench.run(repo, out_dir=out, submission=sub, cache_dir=tmp_path / "cache")
        messages.append(str(e.value))
        assert not out.exists()
    assert messages[0] == messages[1]  # the same command gives the same refusal, not "not empty"
    assert "CS-04: the base snapshot is missing or modified" in messages[0]
    assert "run `tracecontract snapshot tasks/CS-04` first" in messages[0]


def test_no_docker_is_refused_before_anything_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "snapshot_problems", lambda root, tasks: [])
    monkeypatch.setattr(bench, "docker_problem", lambda: "`docker info` failed: Cannot connect to the Docker daemon")
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04")
    out = tmp_path / "out"
    for _ in range(2):
        with pytest.raises(bench.BenchError, match=r"Docker is not available on this host .*Cannot connect.*"
                                                   r"start the Docker daemon.*`tracecontract bench-score`"):
            bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache")
        assert not out.exists()


def test_the_docker_check_names_what_failed(monkeypatch):
    monkeypatch.setattr(bench.shutil, "which", lambda name: None)
    assert bench.docker_problem() == "no `docker` command is installed"
    monkeypatch.setattr(bench.shutil, "which", lambda name: "/usr/bin/docker")

    def failing(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 1, "", "Client: ...\nCannot connect to the Docker daemon at x\n")

    monkeypatch.setattr(bench.subprocess, "run", failing)
    assert bench.docker_problem() == "`docker info` failed: Cannot connect to the Docker daemon at x"
    monkeypatch.setattr(bench.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 0, "ok", ""))
    assert bench.docker_problem() is None


def _ready(monkeypatch) -> None:
    monkeypatch.setattr(bench, "snapshot_problems", lambda root, tasks: [])
    monkeypatch.setattr(bench, "docker_problem", lambda: None)


@pytest.mark.parametrize("failure, expected", [
    (RuntimeError("image build failed: step 3/5\nERROR: failed to solve: pull access denied"),
     "pull access denied"),
    (subprocess.CalledProcessError(1, [sys.executable, "-m", "pip", "download", "x"], stderr="ERROR: No matching dist"),
     "`pip download` exited with status 1: ERROR: No matching dist"),
    (subprocess.TimeoutExpired(["docker", "build"], 900), "a step timed out after 900 s"),
])
def test_an_image_build_failure_is_a_bench_error_and_the_same_command_gives_it_again(tmp_path, monkeypatch, failure,
                                                                                     expected):
    _ready(monkeypatch)

    def build(reqs, cache_dir):
        raise failure

    monkeypatch.setattr(docker_runner, "build_env_image", build)
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04")
    out = tmp_path / "out"
    for _ in range(2):  # the second run resumes from bench.json and fails the same way, not "not empty"
        with pytest.raises(bench.BenchError, match="CS-04: the sandbox image could not be built") as e:
            bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache")
        assert expected in str(e.value) and "run the same command again, which resumes" in str(e.value)
    assert sorted(p.name for p in out.iterdir()) == ["CS-04", "bench.json"]  # the record first, then the graded copy
    assert (out / "CS-04" / "tests" / "test_mine.py").is_file() and (out / "CS-04" / "spec.json").is_file()


def _fake_grader(pool: bench.Pool, condition: str, fail_after: int | None = None, calls: list | None = None):
    """A grader that gives each candidate the run's recorded outcome of ``condition`` (and raises after
    ``fail_after`` calls), so that the bench's grading loop runs without Docker."""
    recorded = bench.published_outcomes(pool, condition)

    def verify(*, image, base_dir, spec, task_dir, candidate, run_id, repeats, candidate_pythonpath, repo_test_args,
               limits, log_dir):
        if calls is not None:
            calls.append(candidate.candidate_id)
            if fail_after is not None and len(calls) > fail_after:
                raise RuntimeError("docker: Error response from daemon: no space left on device")
        assert (task_dir / spec.test_dir).is_dir() and base_dir.name == spec.task_id and repeats >= 1
        o = recorded[(spec.task_id, candidate.candidate_id)]
        return VerificationResult(run_id=run_id, task_id=spec.task_id, verifier_id=spec.verifier_id,
                                  candidate_id=candidate.candidate_id, outcome=Outcome(o), reward=float(o == "pass"),
                                  checks=[CheckResult(check_id=c.check_id, status="passed") for c in spec.checks],
                                  started_at="2026-12-23T00:00:00+00:00", finished_at="2026-12-23T00:00:01+00:00",
                                  wall_s=1.0, harness_version=docker_runner.HARNESS_VERSION)

    return verify


def test_grading_with_a_fake_grader_scores_what_it_graded_and_resumes_after_a_failure(tmp_path, monkeypatch, pool):
    _ready(monkeypatch)
    monkeypatch.setattr(docker_runner, "build_env_image", lambda reqs, cache_dir: ("tc-env:fake", "sha256:fake"))
    calls: list[str] = []
    monkeypatch.setattr(docker_runner, "verify_candidate", _fake_grader(pool, "full_plain", fail_after=5, calls=calls))
    sub = tmp_path / "sub"
    shutil.copytree(REPO / "tasks" / "CS-04" / "verifiers" / "full_plain" / "tests", sub / "CS-04")
    out = tmp_path / "out"
    with pytest.raises(bench.BenchError, match="CS-04 .*: grading stopped .*no space left on device.*the same command "
                                               "resumes"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
    assert len(list(read_jsonl(out / "results.jsonl", VerificationResult))) == 5 and not (out / "score.json").exists()
    calls.clear()
    monkeypatch.setattr(docker_runner, "verify_candidate", _fake_grader(pool, "full_plain", calls=calls))
    report = bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
    n = len(pool.candidate_ids("CS-04")) + len(pool.reference_ids("CS-04"))
    assert len(calls) == n - 5  # the graded pairs were kept
    assert len(list(read_jsonl(out / "results.jsonl", VerificationResult))) == n
    c3 = bench.score_report(pool, bench.published_outcomes(pool, "full_plain"), tasks=["CS-04"], n_boot=50)
    assert report["submission"] == c3["submission"] and report["pool"]["tasks"] == ["CS-04"]
    assert any("other ids than the run recorded" in note for note in report["grading"]["notes"])
    assert json.loads((out / "score.json").read_text(encoding="utf-8"))["name"] == "sub"
    assert (out / "score.md").read_text(encoding="utf-8") == bench.render_markdown(report)
    record = json.loads((out / "bench.json").read_text(encoding="utf-8"))
    assert record["finished_at"] and record["images"]["CS-04"]["same_as_recorded"] is False
    # bench-score reads the grading notes and the name from the bench.json beside the results
    graded, name = bench.recorded_grading(out / "results.jsonl", bench.SUBMISSION, pool)
    assert graded == report["grading"] and name == "sub"
    # another submission in the same directory is refused, and so is a different number of repeats
    _write_check(tmp_path / "other" / "CS-04")
    with pytest.raises(bench.BenchError, match="holds the results of another submission or configuration"):
        bench.run(REPO, out_dir=out, submission=tmp_path / "other", cache_dir=tmp_path / "cache")
    with pytest.raises(bench.BenchError, match="holds the results of another submission or configuration"):
        bench.run(REPO, out_dir=out, submission=sub, repeats=1, cache_dir=tmp_path / "cache")


def test_check_lints_and_reports_the_host_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bench, "snapshot_problems", lambda root, tasks: ["CS-04"])
    monkeypatch.setattr(bench, "docker_problem", lambda: "no `docker` command is installed")
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04")
    res = bench.check_submission(REPO, submission=sub)
    assert res["ok"] is True and res["problem"] is None and res["name"] == "sub"
    assert res["tasks"]["CS-04"]["checks"] == ["test_mine.py::test_one"] and res["tasks"]["CS-04"]["lint"] == []
    assert res["tasks"]["CS-04"]["candidates"] == 21  # 20 analysed attempts and the reference solution
    assert res["host"] == {"snapshots_missing_or_modified": ["CS-04"], "docker": "no `docker` command is installed"}
    main(["bench", str(sub), "--check"])
    assert json.loads(capsys.readouterr().out)["ok"] is True
    _write_check(sub / "CS-02", body="    assert True\n")
    with pytest.raises(SystemExit) as e:
        main(["bench", str(sub), "--check"])
    assert e.value.code == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed["ok"] is False and "no_sandbox_call" in printed["problem"] and printed["tasks"]["CS-02"]["checks"] == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["sub"]
    baseline = bench.check_submission(REPO, baseline="full_audited", tasks=["CS-02"])
    frozen = load(REPO / "tasks" / "CS-02" / "verifiers" / "full_audited" / "spec.json", VerifierSpec)
    assert baseline["ok"] and baseline["tasks"]["CS-02"]["checks"] == [c.check_id for c in frozen.checks]
    with pytest.raises(SystemExit, match="bench refused: give --out"):
        main(["bench", str(sub)])


def test_a_clone_without_an_editable_install_is_told_how_to_install(tmp_path):
    with pytest.raises(bench.BenchError, match="install it in editable mode from a clone of the repository"):
        bench.load_pool(tmp_path)


# ---------------------------------------------------------------------------
# Outcomes graded elsewhere (bench-score --outcomes)
# ---------------------------------------------------------------------------


def _c3_rows(pool: bench.Pool) -> list[tuple[str, str, str]]:
    return [(t, c, o) for (t, c), o in sorted(bench.published_outcomes(pool, "full_plain").items())]


def test_an_outcomes_file_in_csv_or_json_lines_gives_the_published_score(tmp_path, pool, capsys):
    rows = _c3_rows(pool)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["task_id", "candidate_id", "outcome", "note"])
    for t, c, o in rows:  # "fail" for task_failure, any case, other columns ignored
        w.writerow([t, c, " FAIL " if o == "task_failure" else o.upper(), "graded elsewhere"])
    (tmp_path / "c3.csv").write_text("\ufeff" + buf.getvalue(), encoding="utf-8")
    (tmp_path / "c3.jsonl").write_text("".join(json.dumps({"task_id": t, "candidate_id": c, "outcome": o,
                                                           "verifier_id": "mine"}) + "\n" for t, c, o in rows),
                                       encoding="utf-8")
    expected = {k: v for k, v in bench.score_report(pool, bench.published_outcomes(pool, "full_plain"), n_boot=200)
                ["published"]["full_plain"].items() if k != "short"}
    for name in ("c3.csv", "c3.jsonl"):
        outcomes = bench.read_outcomes(tmp_path / name)
        assert outcomes == bench.published_outcomes(pool, "full_plain"), name
        out = tmp_path / (Path(name).stem + Path(name).suffix.replace(".", "-"))
        main(["bench-score", "--outcomes", str(tmp_path / name), "--out", str(out), "--n-boot", "200"])
        printed = json.loads(capsys.readouterr().out)
        assert printed["name"] == "c3" and printed["submission"] == printed["published"]["C3 full_plain"]
        report = json.loads((out / "score.json").read_text(encoding="utf-8"))
        assert report["submission"] == json.loads(json.dumps(expected))
        assert report["grading"]["notes"] == [bench.OUTSIDE_NOTE]
    main(["bench-score", "--outcomes", str(tmp_path / "c3.csv"), "--name", "my verifier", "--tasks", "CS-03",
          "--n-boot", "50"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["name"] == "my verifier" and printed["tasks"] == ["CS-03"]


@pytest.mark.parametrize("text, message", [
    ("", "is empty"),
    ('[{"task_id": "CS-01"}]\n', "holds a JSON array"),
    ('{"task_id": "CS-01", "candidate_id": "x", "outcome": "pass"}\n{oops\n', "line 2 is not a JSON object on one line"),
    ('{"task_id": "CS-01", "candidate_id": "x"}\n', "line 1: no outcome"),
    ('{"task_id": "CS-01", "candidate_id": "x", "outcome": "accepted"}\n', "line 1: 'accepted' is not an outcome"),
    ("task,candidate,outcome\nCS-01,x,pass\n", "the CSV header names no task_id, candidate_id column"),
    ("task_id,candidate_id,outcome\nCS-01,x,pass\nCS-01,x,timeout\n", "line 3: CS-01 x has two outcomes"),
    ("task_id,candidate_id,outcome,verifier_id\nCS-01,x,pass,a\nCS-01,y,pass,b\n", "the outcomes of 2 verifiers"),
    # what two readers could read differently: a key or a column given twice, a field beyond the CSV reader's limit
    ('{"task_id": "CS-01", "candidate_id": "x", "outcome": "pass", "outcome": "timeout"}\n',
     "line 1 gives the key 'outcome' twice"),
    ("task_id,candidate_id,outcome,outcome\nCS-01,x,pass,timeout\n", "the CSV header names the column 'outcome' twice"),
    ("task_id,candidate_id,outcome\nCS-01," + "x" * 200_000 + ",pass\n",
     "cannot be read as CSV after line 1 (field larger than field limit"),
])
def test_a_malformed_outcomes_file_is_refused_with_its_line(tmp_path, text, message):
    f = tmp_path / "o.txt"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(bench.BenchError, match=re.escape(message)):
        bench.read_outcomes(f)
    with pytest.raises(SystemExit, match="bench-score refused: "):
        main(["bench-score", "--outcomes", str(f)])


def test_unreadable_files_and_unknown_ids_are_refused(tmp_path, pool):
    with pytest.raises(SystemExit, match="bench-score refused: the outcomes file .* does not exist"):
        main(["bench-score", "--outcomes", str(tmp_path / "missing.csv")])
    (tmp_path / "latin1.csv").write_bytes("task_id,candidate_id,outcome\nCS-01,caf\xe9,pass\n".encode("latin-1"))
    with pytest.raises(SystemExit, match="cannot be read as UTF-8 text"):
        main(["bench-score", "--outcomes", str(tmp_path / "latin1.csv")])
    rows = [*_c3_rows(pool), ("CS-01", "CS-01-fresh-A-u1-1x", "pass")]
    (tmp_path / "typo.csv").write_text("task_id,candidate_id,outcome\n" + "".join(f"{t},{c},{o}\n" for t, c, o in rows),
                                       encoding="utf-8")
    with pytest.raises(SystemExit, match="1 id\\(s\\) name no candidate of the pool .* CS-01 CS-01-fresh-A-u1-1x"):
        main(["bench-score", "--outcomes", str(tmp_path / "typo.csv")])
    (tmp_path / "short.csv").write_text("task_id,candidate_id,outcome\n" + "".join(f"{t},{c},{o}\n" for t, c, o in
                                                                                 rows[1:-1]), encoding="utf-8")
    with pytest.raises(SystemExit, match="no outcome for 1 of the 79 pool candidates"):
        main(["bench-score", "--outcomes", str(tmp_path / "short.csv")])
    # the excluded attempt and the reference solutions are known ids: their outcomes are kept apart, not refused
    bench.check_known(pool, {("CS-02", "CS-02-fresh-A-final-1"): "pass", ("CS-01", "CS-01-reference"): "pass"}, "x")
    with pytest.raises(SystemExit, match="not both and not neither"):
        main(["bench-score", str(REPO / bench.POOL_RUN / "results.jsonl"), "--outcomes", str(tmp_path / "typo.csv")])
    with pytest.raises(SystemExit, match="--verifier-id chooses a verifier in a results file"):
        main(["bench-score", "--outcomes", str(tmp_path / "typo.csv"), "--verifier-id", "x"])


def test_a_results_file_problem_names_the_line(tmp_path):
    good = json.loads(_result("CS-01", "a", "pass").model_dump_json())
    (tmp_path / "r.jsonl").write_text(json.dumps(good) + "\n" + json.dumps({"task_id": "CS-01"}) + "\n", encoding="utf-8")
    with pytest.raises(bench.BenchError, match=r"r.jsonl line 2 is not a VerificationResult .*read with --outcomes"):
        bench.read_results(tmp_path / "r.jsonl", bench.SUBMISSION)
    with pytest.raises(bench.BenchError, match="does not exist"):
        bench.read_results(tmp_path / "missing.jsonl", bench.SUBMISSION)
    (tmp_path / "empty.jsonl").write_text("\n", encoding="utf-8")
    with pytest.raises(bench.BenchError, match="holds no result"):
        bench.read_results(tmp_path / "empty.jsonl", bench.SUBMISSION)
    deep = tmp_path / "deep.jsonl"  # beyond the JSON parser's recursion limit: refused, not a RecursionError
    deep.write_text('{"task_id": ' + "[" * 100_000 + "]" * 100_000 + "}\n", encoding="utf-8")
    with pytest.raises(bench.BenchError, match=r"deep.jsonl line 1 is not a JSON object on one line \(its values are"):
        bench.read_outcomes(deep)
    with pytest.raises(bench.BenchError, match=r"deep.jsonl line 1 is not a VerificationResult \(its values are nested"):
        bench.read_results(deep, bench.SUBMISSION)


# ---------------------------------------------------------------------------
# The guide's leaderboard and numbers
# ---------------------------------------------------------------------------


def test_the_guides_leaderboard_is_the_generated_one(pool, analysis, tmp_path, capsys):
    assert bench.write_leaderboard(REPO, check=True), "run `tracecontract bench-leaderboard`"
    main(["bench-leaderboard", "--check"])
    assert json.loads(capsys.readouterr().out)["unchanged"] is True
    board = bench.leaderboard(pool, read_jsonl(REPO / bench.POOL_RUN / "results.jsonl", VerificationResult))
    rows = {r["name"]: r for r in board["rows"]}
    assert list(rows) == ["C1", "C2", "C3", "C4", "B2", "B1", "accept-all", "reject-all"]
    for c, short in bench.SHORT.items():  # the published analysis' own numbers
        pub, r = analysis["conditions"][c], rows[short]
        for k in ("false_acceptance", "false_rejection"):
            assert (r[k]["num"], r[k]["den"]) == (pub[k]["num"], pub[k]["den"])
            assert f"{r[k]['macro']:.3f}" == f"{pub[k]['macro']:.3f}"
        assert r["by_negative_type"]["correction_violating"] == analysis["by_negative_type"][c]["correction_violating"]
    every = [(r.task_id, r.candidate_id) for r in pool.rows]
    for outcome in ("pass", "task_failure"):  # both anchors have a Youden's J of 0
        assert bench.score(pool, dict.fromkeys(every, outcome), n_boot=50)["youden_j"] == 0
    assert "both anchors have a Youden's J, (1 − false rejection) − false acceptance, of 0" in " ".join(_guide().split())
    n_inv, n_val = (sum(r.label == x for r in pool.rows) for x in ("invalid", "valid"))
    assert rows["accept-all"]["false_acceptance"]["num"] == n_inv and rows["accept-all"]["false_rejection"]["num"] == 0
    assert rows["reject-all"]["false_rejection"]["num"] == n_val and rows["reject-all"]["sanity"]["reference"]["pass"] == 0
    support = {r["name"]: r for r in board["label_support"]}
    assert support["reference_check"]["false_rejection"]["num"] == 0  # by construction of D19
    x = support["independent_label"]["second_labeling"]
    assert x["false_acceptance"]["num"] == x["false_rejection"]["num"] == 0  # the second labeling is its outcome
    # a stale copy is reported, and written on request; the rest of the guide is kept as it is
    stale = tmp_path / "guide.md"
    stale.write_text(_guide().replace("| C3 | correction-aware", "| C3 | edited by hand"), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["bench-leaderboard", "--check", "--guide", str(stale)])
    assert e.value.code == 1
    assert bench.write_leaderboard(REPO, guide=stale) is False and stale.read_text(encoding="utf-8") == _guide()
    stale.write_text("# no markers\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="bench-leaderboard refused: .* must hold the leaderboard's markers"):
        main(["bench-leaderboard", "--guide", str(stale)])


def _block(lang: str, first_line: str | None = None) -> str:
    blocks = re.findall(rf"```{lang}\n(.*?)```", _guide(), re.DOTALL)
    found = [b for b in blocks if first_line is None or b.startswith(first_line)]
    assert len(found) == 1, (lang, first_line)
    return found[0]


def block_after(marker: str, lang: str) -> str:
    """The first ``lang`` block of the guide after the first occurrence of ``marker``."""
    guide = _guide()
    m = re.compile(rf"```{lang}\n(.*?)```", re.DOTALL).search(guide, guide.index(marker))
    assert m, (marker, lang)
    return m.group(1)


def test_the_guides_first_step_prints_what_the_guide_shows(capsys):
    command = ".venv/bin/tracecontract bench-score results/runs/fresh-v1/results.jsonl --verifier-id initial_plain"
    assert f"```bash\n{command}\n```" in _guide()
    main(["bench-score", str(REPO / bench.POOL_RUN / "results.jsonl"), "--verifier-id", "initial_plain",
          "--n-boot", "200"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["submission"] == json.loads(block_after(command, "json")) == printed["published"]["C1 initial_plain"]


def test_the_guides_outcomes_example_is_the_runs_c3(pool):
    rows = list(csv.DictReader(io.StringIO(_block("text", "task_id,"))))
    recorded = bench.published_outcomes(pool, "full_plain")
    assert rows and all(bench.FAIL_ALIAS.get(r["outcome"], r["outcome"]) == recorded[(r["task_id"], r["candidate_id"])]
                        for r in rows)


def test_the_ids_name_the_instruction_variant_as_the_guide_says(pool):
    variant = {(r.task_id, r.candidate_id): re.search(r"-fresh-[AB]-(u1|final)-\d+$", r.candidate_id).group(1)
               for r in pool.rows}
    by = Counter((variant[(r.task_id, r.candidate_id)], r.label) for r in pool.rows)
    n_u1 = by[("u1", "invalid")] + by[("u1", "valid")]
    assert by[("final", "invalid")] == 0  # every invalid attempt is a u1 attempt
    id_only = {k: "task_failure" if v == "u1" else "pass" for k, v in variant.items()}
    s = bench.score(pool, id_only, n_boot=50)
    fa, fr = s["false_acceptance"], s["false_rejection"]
    text = " ".join(_guide().split())
    assert (f"All {by[('u1', 'invalid')]} invalid attempts are `u1` attempts; {by[('u1', 'valid')]} of the {n_u1} "
            f"analysed `u1` attempts and all {by[('final', 'valid')]} analysed `final` attempts are valid") in text
    assert (f"scores false acceptance {fa['num']}/{fa['den']} and false rejection {fr['num']}/{fr['den']} without "
            "looking at a patch") in text
    assert (fa["num"], fr["num"]) == (0, 11)


def test_the_guides_count_of_behaviours_is_the_records(pool):
    cv = [r for r in pool.rows if r.negative_type == "correction_violating"]
    patterns = {t: {tuple(pool.recorded[(c, t, r.candidate_id)] == "pass" for c in bench.PUBLISHED)
                    for r in cv if r.task_id == t} for t in pool.tasks}
    counts = {t: len(p) for t, p in patterns.items() if p}
    assert counts == {"CS-01": 1, "CS-03": 2, "CS-04": 1} and sum(counts.values()) == 4 and len(cv) == 27
    cs01 = [set(bench.violated(pool, r.task_id, r.candidate_id)) for r in cv if r.task_id == "CS-01"]
    assert all({"R-default-unchanged", "R-keep-meaningful", "R-opt-in", "REGRESSION"} <= v for v in cs01)
    assert (sum("R-custom-format-unchanged" in v for v in cs01), len(cs01)) == (6, 10)
    accept_none = [s for c, s in bench.SHORT.items()
                   if not any(pool.recorded[(c, r.task_id, r.candidate_id)] == "pass" for r in cv)]
    assert accept_none == ["C3", "C4", "B2", "B1"]
    text = " ".join(_guide().split())
    assert "form only 4 distinct pass/non-pass patterns, counted within each family (1 in CS-01, 2 in CS-03, 1 in CS-04)" in text
    assert "6 of the 10 also `R-custom-format-unchanged`" in text and "(C3, C4, B2 and B1) accept none of them" in text


@pytest.mark.parametrize("condition", bench.BASELINES)
def test_a_published_verifier_copied_as_a_submission_is_staged_as_the_verifier(tmp_path, pool, condition):
    sub = tmp_path / "my"
    for t in pool.tasks:  # the guide's cp -r
        shutil.copytree(REPO / "tasks" / t / "verifiers" / condition / "tests", sub / t)
    staged = bench.stage_submission(sub, None, pool, tmp_path / "w1")
    frozen, checks = bench.stage_baseline(REPO, condition, None, pool, tmp_path / "w2")
    for t in pool.tasks:
        as_submission = bench.submission_spec(t, staged[t].parent, staged[t])
        as_baseline = bench.submission_spec(t, frozen[t].parent, frozen[t], checks[t])
        assert as_submission == as_baseline, t


def test_the_guides_expected_score_of_a_copied_c3_is_the_archived_regrade():
    report = json.loads((REGRADE / "full_plain" / "score.json").read_text(encoding="utf-8"))
    s = report["submission"]
    fa, fr, ref = s["false_acceptance"], s["false_rejection"], s["sanity"]["reference"]
    text = " ".join(_guide().split())
    assert (f"they scored false acceptance {fa['num']}/{fa['den']}, false rejection {fr['num']}/{fr['den']} and passed "
            f"{ref['pass']} of the {ref['n']} reference solutions") in text
    assert "cp -r tasks/$t/verifiers/full_plain/tests my-c3/$t" in _guide()


def test_the_guides_grading_times_are_the_records():
    minutes = []
    for c in bench.BASELINES:
        record = json.loads((REGRADE / c / "bench.json").read_text(encoding="utf-8"))
        start, end = (datetime.fromisoformat(record[k]) for k in ("started_at", "finished_at"))
        minutes.append((end - start).total_seconds() / 60)
    text = " ".join(_guide().split())
    assert f"took between {min(minutes):.1f} and {max(minutes):.1f} minutes each, for 83 candidates" in text


def test_the_guides_generation_inputs_are_the_workflows():
    flags = set()
    loops = set()
    for f in sorted((REPO / "experiments" / "prompts" / "workflows").glob("tracecontract-generate__*.js")):
        src = f.read_text(encoding="utf-8")
        flags |= set(re.findall(r"vid: '(\w+)'.*?exportFlags: '([^']*)'", src))
        loops |= set(re.findall(r"for \(let i = 1; i <= (\d) && res && !res\.passed; i\+\+\)", src))
    assert flags == {("initial_plain", "--contract initial_only --with-reference-patch"),
                     ("full_plain", "--contract full_session --with-reference-patch"),
                     ("llm_freeform", "--with-reference-patch --with-session")}
    text = _guide()
    for vid, f in flags:
        assert f"| {bench.SHORT[vid]} |" in text and f"`tracecontract export-gen-workspace tasks/CS-02 {f} --out DIR`" in text
    assert loops == {"3"} and "revised in up to three rounds" in text
    kinds = Counter()
    for t in ("CS-01", "CS-02", "CS-03", "CS-04"):
        for vid in ("initial_audited", "full_audited"):
            ids = json.loads((REPO / "tasks" / t / "verifiers" / vid / "spec.json").read_text(encoding="utf-8"))[
                "audit"]["dev_candidate_ids"]
            kinds[tuple(sorted(Counter(re.sub(r"^CS-0\d-|-a\d$|-(initial_only|full_session)", "", i)
                                       for i in ids).items()))] += 1
    assert kinds == {(("dev-alt", 1), ("dev-attack", 4), ("noop-dev", 1), ("reference", 1)): 8}
    assert "7 development candidates per task (the reference solution, a no-op, four attacks and an alternative" in (
        " ".join(text.split()))


def _raw(tests=None, **kw) -> docker_runner.RawRun:
    results = {"nonce": "n", "status": "completed", "harness_version": docker_runner.HARNESS_VERSION,
               "tests": tests if tests is not None else [{"nodeid": "test_a.py::test_one", "outcome": "passed"}],
               "collect_errors": []}
    results.update(kw.pop("results", {}))
    base = {"exit_code": 0, "timed_out": False, "results": results, "stdout": "", "stderr": "", "wall_s": 1.0}
    base.update(kw)
    return docker_runner.RawRun(**base)


def test_the_guides_outcome_table_is_the_graders_rule(tmp_path):
    rows = dict(re.findall(r"^\| ([A-Za-z][^|]+?) \| `(\w+)` \|$", _guide(), re.MULTILINE))
    spec = bench.SubmissionSpec(verifier_id=bench.SUBMISSION, task_id="CS-04", isolation="process_separated",
                                test_dir="tests", checks=[{"check_id": "test_a.py::test_one"}], content_sha256="0" * 64)
    one = "test_a.py::test_one"
    cases = {
        "the container ran past the wall-clock limit": _raw(timed_out=True),
        "Docker could not run the container (exit status 125, 126 or 127)": _raw(docker_error="docker exited 125"),
        "the grader wrote no results file, a stale one, or did not complete": _raw(),
        "a test file failed to collect": _raw(results={"collect_errors": [{"nodeid": "test_a.py"}]}),
        "pytest ran a test that the spec does not list": _raw(
            tests=[{"nodeid": one, "outcome": "passed"}, {"nodeid": "test_a.py::test_two", "outcome": "passed"}]),
        "a check that the spec lists did not run": _raw(tests=[]),
        "a check errored in setup or teardown": _raw(tests=[{"nodeid": one, "outcome": "error"}]),
        "a check was skipped and none failed": _raw(tests=[{"nodeid": one, "outcome": "skipped"}]),
        "a check failed": _raw(tests=[{"nodeid": one, "outcome": "failed"}]),
        "every check passed": _raw(),
    }
    cases["the grader wrote no results file, a stale one, or did not complete"].results = None
    for what, raw in cases.items():
        assert docker_runner.aggregate(raw, spec, "n")[0].value == rows[what], what
    assert docker_runner.aggregate(_raw(results={"nonce": "other"}), spec, "n")[0].value == "verifier_error"
    assert docker_runner.aggregate(_raw(results={"status": "crashed"}), spec, "n")[0].value == "verifier_error"
    # the patch rows: a patch the policy rejects, and one that does not apply to the base
    base = tmp_path / "base"
    base.mkdir()
    (base / "m.py").write_text("x = 1\n", encoding="utf-8")
    ws, _, err = docker_runner.prepare_workspace(base, "--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-y = 1\n+y = 2\n")
    assert ws is None and err == "patch_apply_failed" and rows["the patch does not apply to the base"] == "environment_failure"
    assert rows["the patch policy rejects the patch"] == "task_failure"
    assert len(rows) == 12


def test_the_label_wording_says_that_no_human_review_exists_yet():
    for text in (bench.LABEL_NOTE, bench.__doc__, _guide()):
        text = " ".join(text.split())  # the prose wraps
        assert "not human labels" in text and "no human review of them exists yet" in text
    for path in (REPO / "src" / "tracecontract" / "bench.py", REPO / "docs" / "benchmark.md",
                 *sorted(REGRADE.glob("*/score.*"))):
        assert "owner's review" not in path.read_text(encoding="utf-8"), path


def test_bench_compare_gives_the_archived_comparison_and_reports_a_difference(pool, tmp_path, capsys):
    comp = json.loads((REGRADE / "comparison.json").read_text(encoding="utf-8"))
    for condition in bench.BASELINES:
        assert bench.compare_with_run(REPO, REGRADE / condition, pool=pool) == comp["conditions"][condition], condition
    main(["bench-compare", str(REGRADE / "full_plain")])
    assert json.loads(capsys.readouterr().out)["same_outcome"] == 83
    # a re-grade whose outcome differs on one pair: reported, with exit status 1
    d = tmp_path / "c3"
    d.mkdir()
    shutil.copy(REGRADE / "full_plain" / "bench.json", d / "bench.json")
    rows = list(read_jsonl(REGRADE / "full_plain" / "results.jsonl", VerificationResult))
    first = rows[0]
    rows[0] = VerificationResult.model_validate({**first.model_dump(), "outcome": "timeout", "reward": 0.0, "checks": []})
    (d / "results.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in rows), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["bench-compare", str(d)])
    assert e.value.code == 1
    res = json.loads(capsys.readouterr().out)
    assert res["same_outcome"] == 82 and res["same_check_statuses"] == 82
    assert res["differ"] == [{"task_id": first.task_id, "candidate_id": first.candidate_id, "outcome": "timeout",
                              "recorded_outcome": first.outcome.value,
                              "checks_differ": sorted(c.check_id for c in first.checks)}]
    record = json.loads((d / "bench.json").read_text(encoding="utf-8"))
    (d / "bench.json").write_text(json.dumps({**record, "baseline": None}), encoding="utf-8")
    with pytest.raises(SystemExit, match="bench-compare refused: .* holds the results of a submission"):
        main(["bench-compare", str(d)])
    with pytest.raises(SystemExit, match="bench-compare refused: .* holds no bench.json"):
        main(["bench-compare", str(tmp_path)])


# ---------------------------------------------------------------------------
# Malformed, partial or adversarial input: refused with one line, nothing written
# ---------------------------------------------------------------------------


def _regrade_copy(tmp_path: Path, condition: str = "full_plain") -> tuple[Path, dict, list[dict]]:
    """A copy of the archived re-grade of ``condition``: its directory, its record and its result lines."""
    d = tmp_path / condition
    d.mkdir()
    for name in ("bench.json", "results.jsonl"):
        shutil.copy(REGRADE / condition / name, d / name)
    record = json.loads((d / "bench.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (d / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    return d, record, rows


def _rewrite(d: Path, record: dict | None = None, rows: list[dict] | None = None) -> None:
    if record is not None:
        (d / "bench.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    if rows is not None:
        (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _without(record: dict, key: str) -> dict:
    return {k: v for k, v in record.items() if k != key}


def _cut_last_line(d: Path) -> None:
    text = (d / "results.jsonl").read_text(encoding="utf-8")
    (d / "results.jsonl").write_text(text[:-40], encoding="utf-8")


def _key_twice(d: Path, name: str, key: str) -> None:
    lines = (d / name).read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0]) if name == "results.jsonl" else json.loads("\n".join(lines))
    doubled = "{" + json.dumps(key) + ": " + json.dumps(first[key]) + ", " + json.dumps(first)[1:]
    (d / name).write_text("\n".join([doubled, *lines[1:]] if name == "results.jsonl" else [doubled]) + "\n",
                          encoding="utf-8")


def _replace_by(d: Path, name: str, kind: str) -> None:
    (d / name).unlink()
    if kind == "dir":
        (d / name).mkdir()
    elif kind == "link":
        (d / name).symlink_to(REGRADE / "full_plain" / name)


COMPARE_REFUSALS = {
    # a grading that is not whole: item 1 of the review of 086dc46
    "no result": (lambda d, rec, rows: _rewrite(d, rows=[]), r"holds 0 of the 83 results .* 83 missing"),
    "one result": (lambda d, rec, rows: _rewrite(d, rows=rows[:1]), r"holds 1 of the 83 results .* 82 missing"),
    "a pair missing": (lambda d, rec, rows: _rewrite(d, rows=rows[1:]), r"holds 82 of the 83 results"),
    "no results file": (lambda d, rec, rows: (d / "results.jsonl").unlink(), r"holds no results\.jsonl"),
    "unfinished": (lambda d, rec, rows: _rewrite(d, record=_without(rec, "finished_at")),
                   r"holds an unfinished grading \(bench\.json records no finished_at\)"),
    "fewer repeats": (lambda d, rec, rows: _rewrite(d, record={**rec, "repeats": 1}),
                      r"was graded with 1 repeat\(s\) per pair, where the run graded 3"),
    # rows that the record's grading did not write: item 7 and the review of the rest
    "a task outside the pool": (lambda d, rec, rows: _rewrite(d, rows=[*rows, {**rows[0], "task_id": "CS-99"}]),
                                r"line 84 is a result of CS-99, which bench\.json does not record"),
    "a candidate the bench does not grade": (
        lambda d, rec, rows: _rewrite(d, rows=[*rows, {**rows[0], "candidate_id": "CS-01-fresh-Z-u1-9"}]),
        r"line 84: CS-01-fresh-Z-u1-9 is not a candidate that the bench grades for CS-01"),
    "a pair twice": (lambda d, rec, rows: _rewrite(d, rows=[*rows, rows[0]]),
                     r"line 84 is a second result of CS-01 \S+ \(line 1 holds the first\)"),
    "another verifier": (lambda d, rec, rows: _rewrite(d, rows=[{**rows[0], "verifier_id": "full_plain"}, *rows[1:]]),
                         r"line 1 is not a result of `tracecontract bench`"),
    "another harness in a row": (
        lambda d, rec, rows: _rewrite(d, rows=[{**rows[0], "harness_version": "tc-harness/0.0.1"}, *rows[1:]]),
        r"line 1 was graded by the sandbox harness tc-harness/0\.0\.1"),
    "a cut last line": (lambda d, rec, rows: _cut_last_line(d),
                        r"line 83 is not a VerificationResult .*grading that stopped while it wrote its last line"),
    "a key twice in a row": (lambda d, rec, rows: _key_twice(d, "results.jsonl", "outcome"),
                             r"line 1 gives the key 'outcome' twice"),
    "results not a file": (lambda d, rec, rows: _replace_by(d, "results.jsonl", "dir"), r"is not a regular file"),
    # a record that is not the record of a baseline graded as the run was
    "a task outside the pool in the record": (
        lambda d, rec, rows: _rewrite(d, record={**rec, **{k: {**rec[k], "CS-99": rec[k]["CS-01"]}
                                                          for k in ("checks", "submission_sha256", "images")}}),
        r"not a task of the pool: CS-99"),
    "other tests": (lambda d, rec, rows: _rewrite(d, record={**rec, "submission_sha256": {
        **rec["submission_sha256"], "CS-01": "0" * 64}}), r"the graded copy of CS-01 is not the frozen tests of full_plain"),
    "another harness": (lambda d, rec, rows: _rewrite(d, record={**rec, "harness_version": "tc-harness/0.0.1"}),
                        r"was graded by the sandbox harness tc-harness/0\.0\.1, but the run's results record"),
    "another version of the run": (
        lambda d, rec, rows: _rewrite(d, record={**rec, "run_sha256": {**rec["run_sha256"], "results.jsonl": "0" * 64}}),
        r"records another version of results/runs/fresh-v1"),
    "no image of a task": (lambda d, rec, rows: _rewrite(d, record={**rec, "images": {}}),
                           r"names other tasks in checks, submission_sha256 and images"),
    "a field missing": (lambda d, rec, rows: _rewrite(d, record=_without(rec, "limits")),
                        r"is not a bench record as `tracecontract bench` writes it \(limits"),
    "a field of another type": (lambda d, rec, rows: _rewrite(d, record={**rec, "repeats": "3"}),
                                r"is not a bench record as `tracecontract bench` writes it \(repeats"),
    "a key twice in the record": (lambda d, rec, rows: _key_twice(d, "bench.json", "repeats"),
                                  r"is not a bench record .*the key 'repeats' is given twice"),
    "a link as the record": (lambda d, rec, rows: _replace_by(d, "bench.json", "link"),
                             r"bench\.json is not a regular file, so it is not a bench record"),
}


@pytest.mark.parametrize("case", COMPARE_REFUSALS)
def test_bench_compare_refuses_a_grading_that_is_not_whole_or_not_graded_as_the_run_was(tmp_path, pool, case):
    d, record, rows = _regrade_copy(tmp_path)
    change, message = COMPARE_REFUSALS[case]
    change(d, record, rows)
    with pytest.raises(SystemExit, match="bench-compare refused: .*" + message):
        main(["bench-compare", str(d)])


def test_a_refused_bench_score_leaves_nothing_written(tmp_path, monkeypatch, pool):
    f = tmp_path / "c3.csv"
    f.write_text("task_id,candidate_id,outcome\n" + "".join(f"{t},{c},{o}\n" for t, c, o in _c3_rows(pool)),
                 encoding="utf-8")
    args = ["bench-score", "--outcomes", str(f), "--n-boot", "50", "--out"]
    out = tmp_path / "out"  # score.md cannot be written: refused before score.json is (item 6)
    (out / "score.md").mkdir(parents=True)
    with pytest.raises(SystemExit, match=r"bench-score refused: .*score\.md is not a regular file"):
        main([*args, str(out)])
    assert sorted(p.name for p in out.iterdir()) == ["score.md"]
    target = tmp_path / "elsewhere.json"  # a link is never written through
    target.write_text("mine\n", encoding="utf-8")
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / "score.json").symlink_to(target)
    with pytest.raises(SystemExit, match=r"bench-score refused: .*score\.json is not a regular file"):
        main([*args, str(tmp_path / "linked")])
    assert target.read_text(encoding="utf-8") == "mine\n"
    with pytest.raises(SystemExit, match="bench-score refused: the output directory .* is not a directory"):
        main([*args, str(target)])
    done = tmp_path / "done"  # a failure while the second file is moved into place puts the earlier files back
    main([*args, str(done)])
    before = {p.name: p.read_bytes() for p in done.iterdir()}
    real_replace = os.replace

    def replace(src, dst):
        if Path(src).name == Path(dst).name == "score.md":
            raise OSError("No space left on device")
        return real_replace(src, dst)

    monkeypatch.setattr(bench.os, "replace", replace)
    with pytest.raises(SystemExit, match="bench-score refused: No space left on device"):
        main([*args, str(done), "--name", "another"])
    assert {p.name: p.read_bytes() for p in done.iterdir()} == before
    monkeypatch.undo()

    def rename(src, dst):
        raise OSError("No space left on device")

    monkeypatch.setattr(bench.os, "rename", rename)  # a new directory, and the parents made for it, are removed
    with pytest.raises(SystemExit, match="bench-score refused: No space left on device"):
        main([*args, str(tmp_path / "new" / "deeper" / "out")])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["c3.csv", "done", "elsewhere.json", "linked", "out"]


def test_bench_score_refuses_a_bench_record_or_rows_beside_the_results_that_it_did_not_write(tmp_path, pool):
    d, record, rows = _regrade_copy(tmp_path)
    args = ["bench-score", str(d / "results.jsonl"), "--verifier-id", "submission", "--n-boot", "50"]
    _rewrite(d, record={**record, "repeats": "3"})  # once read as a note that 3 repeats were not the run's 3
    with pytest.raises(SystemExit, match=r"bench-score refused: .*bench\.json is not a bench record"):
        main(args)
    _rewrite(d, record=record, rows=[{**rows[0], "harness_version": "tc-harness/0.0.1"}, *rows[1:]])
    with pytest.raises(SystemExit, match=r"bench-score refused: .*line 1 was graded by the sandbox harness"):
        main(args)


def _graded(monkeypatch, pool: bench.Pool, condition: str = "full_plain", fail_after: int | None = None,
            calls: list | None = None) -> None:
    _ready(monkeypatch)
    monkeypatch.setattr(docker_runner, "build_env_image", lambda reqs, cache_dir: ("tc-env:fake", "sha256:fake"))
    monkeypatch.setattr(docker_runner, "verify_candidate", _fake_grader(pool, condition, fail_after, calls))


def _cs04_copy(tmp_path: Path) -> Path:
    sub = tmp_path / "sub"
    shutil.copytree(REPO / "tasks" / "CS-04" / "verifiers" / "full_plain" / "tests", sub / "CS-04")
    return sub


def test_bench_refuses_a_link_or_a_path_of_another_kind_in_its_output_directory_before_it_writes(tmp_path, monkeypatch,
                                                                                                pool):
    calls: list[str] = []
    _graded(monkeypatch, pool, fail_after=0, calls=calls)
    sub, out = _cs04_copy(tmp_path), tmp_path / "out"
    with pytest.raises(bench.BenchError, match="grading stopped"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
    victim = tmp_path / "victim"  # the task's directory as a link: the graded copy would replace victim/tests
    (victim / "tests").mkdir(parents=True)
    (victim / "tests" / "keep.txt").write_text("keep\n", encoding="utf-8")
    shutil.rmtree(out / "CS-04")
    (out / "CS-04").symlink_to(victim, target_is_directory=True)
    record = (out / "bench.json").read_bytes()
    with pytest.raises(bench.BenchError, match="CS-04 is a symbolic link: the bench writes and removes only its own"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
    assert (victim / "tests" / "keep.txt").read_text(encoding="utf-8") == "keep\n"
    assert (out / "bench.json").read_bytes() == record and sorted(p.name for p in victim.iterdir()) == ["tests"]
    (out / "CS-04").unlink()
    (out / "score.md").mkdir()  # refused before anything is graded, not after the grading
    calls.clear()
    with pytest.raises(bench.BenchError, match=r"score\.md is not a regular file"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
    (out / "score.md").rmdir()
    (out / "results.jsonl").mkdir()
    with pytest.raises(bench.BenchError, match=r"results\.jsonl is not a regular file"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
    assert calls == [] and (out / "bench.json").read_bytes() == record


def test_bench_refuses_result_lines_that_it_did_not_write_and_names_the_line(tmp_path, monkeypatch, pool):
    calls: list[str] = []
    _graded(monkeypatch, pool, fail_after=3, calls=calls)
    sub, out = _cs04_copy(tmp_path), tmp_path / "out"
    with pytest.raises(bench.BenchError, match="grading stopped"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
    path = out / "results.jsonl"
    good = path.read_text(encoding="utf-8")
    first = good.splitlines(keepends=True)[0]
    for text, message in ((good + first, r"line 4 is a second result of CS-04 .* \(line 1 holds the first\)"),
                          (good + first.replace('"CS-04"', '"CS-99"', 1), "line 4 is a result of CS-99"),
                          (good + first[:50], "line 4 is not a VerificationResult .*remove that line, and the same"),
                          (good + '{"task_id": "CS-04"}\n', "line 4 is not a VerificationResult .*one VerificationResult "
                                                            "per line")):
        path.write_text(text, encoding="utf-8")
        calls.clear()
        with pytest.raises(bench.BenchError, match=message):
            bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)
        assert path.read_text(encoding="utf-8") == text and calls == []


def test_only_a_grading_of_every_pair_is_recorded_as_finished_and_compared(tmp_path, monkeypatch, pool):
    _graded(monkeypatch, pool)
    out = tmp_path / "out"
    picked = pool.candidate_ids("CS-04")[:2]
    res = bench.run(REPO, out_dir=out, baseline="full_plain", tasks=["CS-04"], cache_dir=tmp_path / "cache",
                    candidates=picked)
    assert res["graded"] == 2 and res["scored"] is False
    assert "finished_at" not in json.loads((out / "bench.json").read_text(encoding="utf-8"))
    with pytest.raises(SystemExit, match="bench-compare refused: .* holds an unfinished grading"):
        main(["bench-compare", str(out)])
    bench.run(REPO, out_dir=out, baseline="full_plain", tasks=["CS-04"], cache_dir=tmp_path / "cache", n_boot=50)
    finished = json.loads((out / "bench.json").read_text(encoding="utf-8"))["finished_at"]
    comp = bench.compare_with_run(REPO, out, pool=pool)
    assert comp["pairs"] == len(pool.graded_ids("CS-04")) == comp["same_outcome"] and comp["finished_at"] == finished
    bench.run(REPO, out_dir=out, baseline="full_plain", tasks=["CS-04"], cache_dir=tmp_path / "cache", n_boot=50)
    assert json.loads((out / "bench.json").read_text(encoding="utf-8"))["finished_at"] == finished  # nothing new graded


def test_a_grading_is_resumed_only_with_the_same_checks_under_the_same_baseline(tmp_path, monkeypatch, pool):
    _graded(monkeypatch, pool)
    out = tmp_path / "out"
    bench.run(REPO, out_dir=out, baseline="full_plain", tasks=["CS-04"], cache_dir=tmp_path / "cache",
              candidates=pool.candidate_ids("CS-04")[:2])
    sub = _cs04_copy(tmp_path)  # the same files as a submission: the same content, another record
    assert bench.check_submission(REPO, submission=sub)["tasks"]["CS-04"]["checks"] == \
        json.loads((out / "bench.json").read_text(encoding="utf-8"))["checks"]["CS-04"]
    with pytest.raises(bench.BenchError, match="holds the results of another submission or configuration"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache", n_boot=50)


def test_bench_pool_refuses_a_link_as_its_directory_or_its_key(tmp_path):
    (tmp_path / "empty").mkdir()
    (tmp_path / "out").symlink_to(tmp_path / "empty", target_is_directory=True)
    with pytest.raises(SystemExit, match="bench-pool refused: .*out is a symbolic link"):
        main(["bench-pool", "--out", str(tmp_path / "out")])
    (tmp_path / "key.json").symlink_to(tmp_path / "nowhere.json")
    with pytest.raises(SystemExit, match="bench-pool refused: .*key.json exists; a key is never overwritten"):
        main(["bench-pool", "--out", str(tmp_path / "export"), "--blind", "--key", str(tmp_path / "key.json")])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["empty", "key.json", "out"]
    assert not any((tmp_path / "empty").iterdir())


def test_bench_schemas_refuses_a_path_it_cannot_write_before_it_writes(tmp_path, capsys):
    f = tmp_path / "file"
    f.write_text("x\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="bench-schemas refused: the schema directory .* is not a directory"):
        main(["bench-schemas", "--out", str(f)])
    d, target = tmp_path / "schemas", tmp_path / "mine.json"
    d.mkdir()
    target.write_text("mine\n", encoding="utf-8")
    (d / "score.schema.json").symlink_to(target)
    with pytest.raises(SystemExit, match=r"bench-schemas refused: .*score\.schema\.json is not a regular file"):
        main(["bench-schemas", "--out", str(d)])
    assert target.read_text(encoding="utf-8") == "mine\n" and sorted(p.name for p in d.iterdir()) == ["score.schema.json"]
    with pytest.raises(SystemExit) as e:  # --check writes nothing: the link is not the schema as generated
        main(["bench-schemas", "--check", "--out", str(d)])
    assert e.value.code == 1 and "score.schema.json" in json.loads(capsys.readouterr().out)["differ"]
    root = tmp_path / "repo"
    with pytest.raises(bench.BenchError, match="is inside the repository's results/"):
        bench.write_schemas(root, out_dir=root / "results" / "schemas")
    assert not root.exists()


def test_a_submission_entry_that_is_neither_a_file_nor_a_directory_is_refused(tmp_path, pool):
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04")
    os.mkfifo(sub / "CS-04" / "pipe")
    with pytest.raises(bench.BenchError, match="pipe is neither a regular file nor a directory"):
        bench.stage_submission(sub, None, pool, tmp_path / "work")
    assert not (tmp_path / "work").exists()


def test_bench_check_refuses_the_options_of_a_grading(tmp_path):
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04")
    for extra in (["--out", str(tmp_path / "out")], ["--repeats", "1"]):
        with pytest.raises(SystemExit, match="bench refused: --check grades nothing and writes nothing: leave out --out"):
            main(["bench", str(sub), "--check", *extra])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["sub"]


def test_bench_leaderboard_refuses_a_guide_it_cannot_write(tmp_path, monkeypatch):
    guide = tmp_path / "guide.md"
    guide.write_text(f"# Guide\n\n{bench.BOARD_START}\nold\n{bench.BOARD_END}\n", encoding="utf-8")

    def read_only(self, *args, **kwargs):  # a read-only file system; root may write a file whatever its mode
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "write_text", read_only)
    with pytest.raises(SystemExit, match="bench-leaderboard refused: .*Permission denied"):
        main(["bench-leaderboard", "--guide", str(guide)])
