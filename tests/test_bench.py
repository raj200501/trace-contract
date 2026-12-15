"""The bench (``tracecontract bench``, decision log D87): its scorer reproduces the published analysis of fresh-v1,
it counts what the analysis counts, and it refuses what it cannot grade or score. No Docker is needed here; grading
is tested in ``test_bench_docker.py``."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tracecontract import bench
from tracecontract.cli import main
from tracecontract.schemas import Outcome, VerificationResult, VerifierSpec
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
    md = bench.render_markdown(report)
    assert "| copy of C4 |" in md and "| C1 initial_plain (published) |" in md and "| 4/4 |" in md
    assert "not inferential" in md and "Correction-violating attempts accepted" in md
    assert "Under the second labeling" in md and "Exposure: the pool is public" in md and "post hoc" in md
    assert "Grading: graded outside `tracecontract bench`" in md  # outcomes not graded by bench.run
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


def test_lint_findings_refuse_a_submission_before_anything_is_graded(tmp_path):
    sub = tmp_path / "sub"
    _write_check(sub / "CS-04", body="    assert True\n")  # calls nothing: it cannot exercise the candidate
    out = tmp_path / "out"
    with pytest.raises(bench.BenchError, match="fails the linter .* no_sandbox_call"):
        bench.run(REPO, out_dir=out, submission=sub, cache_dir=tmp_path / "cache")
    assert not (out / "results.jsonl").exists() and not (out / ".staging").exists()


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


def _guide() -> str:
    return (REPO / "docs" / "benchmark.md").read_text(encoding="utf-8")


def test_the_guides_numbers_are_the_published_analysis(pool, analysis):
    text = _guide()
    rows = re.findall(r"^\| (C[1-4]|B[12]) \| [^|]+ \| (\d+)/(\d+) \| (\d+)/(\d+) \| (\d+)/(\d+) \|$", text, re.MULTILINE)
    assert [r[0] for r in rows] == ["C1", "C2", "C3", "C4", "B2", "B1"]
    for short, *counts in rows:
        c = next(c for c, s in bench.SHORT.items() if s == short)
        pub, cv = analysis["conditions"][c], analysis["by_negative_type"][c]["correction_violating"]
        assert [int(x) for x in counts] == [pub["false_acceptance"]["num"], pub["false_acceptance"]["den"],
                                            pub["false_rejection"]["num"], pub["false_rejection"]["den"], cv["accepted"], cv["n"]]
    labels = Counter(r.label for r in pool.rows)
    n_cv = sum(r.negative_type == "correction_violating" for r in pool.rows)
    text = " ".join(text.split())  # the prose wraps
    assert f"the {len(pool.rows)} analysed fresh-agent attempts" in text
    assert f"{labels['invalid']} invalid and {labels['valid']} valid attempts" in text
    assert f"Of the invalid ones, {n_cv} violate the correction" in text
    limits = pool.manifest["limits"]
    assert f"({limits['cpus']:.0f} CPUs, {limits['memory'][:-1]} GB, {limits['pids']} processes" in text
    assert f"and {pool.manifest['repeats']} repeats" in text
    second = Counter(pool.second_labels.values())
    assert f"which gives {second['invalid']} invalid and {second['valid']} valid attempts" in text
    assert len(pool.references) == 4 and "the outcomes on the four reference solutions" in text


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
    """The example check of the guide (its only Python block)."""
    blocks = re.findall(r"```python\n(.*?)```", _guide(), re.DOTALL)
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
def test_the_recorded_regrades_scores_are_the_bench_scoring_its_results(pool, condition):
    d = REGRADE / condition
    report = json.loads((d / "score.json").read_text(encoding="utf-8"))
    outcomes = bench.outcomes_from_results(list(read_jsonl(d / "results.jsonl", VerificationResult)), bench.SUBMISSION)
    again = bench.score_report(pool, outcomes, tasks=report["pool"]["tasks"], name=report["name"],
                               grading=report["grading"])
    assert json.loads(json.dumps(again)) == report
    assert report["submission"] == {k: v for k, v in report["published"][condition].items() if k != "short"}
    assert (d / "score.md").read_text(encoding="utf-8") == bench.render_markdown(again)  # rendered before it was saved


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
