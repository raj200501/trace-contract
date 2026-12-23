"""The post hoc view of B1 restricted to the base commit's own tests (``analysis._b1_upstream_outcome``, post hoc
item 4).

A B1 result passes the view only if every upstream check is recorded as passed: a result without check statuses (as
``aggregate`` returns for a timeout, an environment failure or a missing results file, and ``verify_candidate`` for a
patch rejected before grading) or without an upstream check is not a pass, and an infrastructure outcome stays one.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tracecontract.analysis import _b1_upstream_outcome, _b1_upstream_rows, analyze
from tracecontract.metrics import Row, summarize
from tracecontract.schemas import CheckResult, Outcome, VerificationResult

REPO = Path(__file__).resolve().parents[1]
UP = {"tests.test_a::up_1", "tests.test_a::up_2"}
ADDED = "tests.test_a::added_by_the_session_agent"


def _res(outcome: Outcome, statuses: dict[str, str] | None = None, candidate: str = "c1",
         diagnostics: tuple[str, ...] = ()) -> VerificationResult:
    return VerificationResult(
        run_id="r", task_id="T-01", verifier_id="repo_tests", candidate_id=candidate, outcome=outcome,
        reward=1.0 if outcome == Outcome.passed else 0.0, diagnostics=list(diagnostics),
        checks=[CheckResult(check_id=k, status=v) for k, v in (statuses or {}).items()],
        started_at="s", finished_at="f", wall_s=1.0, harness_version="tc-harness/0.3.5")


ALL_PASS = {"tests.test_a::up_1": "passed", "tests.test_a::up_2": "passed", ADDED: "passed"}


@pytest.mark.parametrize("res, expected", [
    (_res(Outcome.passed, ALL_PASS), "pass"),
    # only a check that the session agent added fails: the base commit's own tests pass
    (_res(Outcome.task_failure, {**ALL_PASS, ADDED: "failed"}), "pass"),
    (_res(Outcome.task_failure, {**ALL_PASS, "tests.test_a::up_2": "failed"}), "task_failure"),
    (_res(Outcome.task_failure, {**ALL_PASS, "tests.test_a::up_2": "missing"}), "task_failure"),
    # a patch rejected before grading (binary content, a symbolic link, an unsafe path): no check statuses
    (_res(Outcome.task_failure, diagnostics=("patch rejected: binary file",)), "task_failure"),
    # an upstream check without a status
    (_res(Outcome.task_failure, {"tests.test_a::up_1": "passed", ADDED: "failed"}), "task_failure"),
    # infrastructure outcomes and repeats that disagree stay as they are
    (_res(Outcome.timeout, diagnostics=("container exceeded the wall-clock limit",)), "timeout"),
    (_res(Outcome.environment_failure), "environment_failure"),
    (_res(Outcome.verifier_error), "verifier_error"),
    (_res(Outcome.unresolved, ALL_PASS), "unresolved"),
])
def test_the_upstream_outcome_of_one_result(res, expected):
    assert _b1_upstream_outcome(res, UP) == expected


@pytest.mark.parametrize("res, expected", [
    (_res(Outcome.passed, ALL_PASS), "task_failure"),
    (_res(Outcome.task_failure, diagnostics=("patch rejected: binary file",)), "task_failure"),
    (_res(Outcome.task_failure, {ADDED: "failed"}), "task_failure"),
    (_res(Outcome.timeout, diagnostics=("container exceeded the wall-clock limit",)), "timeout"),
    (_res(Outcome.unresolved, ALL_PASS), "unresolved"),
])
def test_a_task_without_upstream_checks_never_passes_the_view(res, expected):
    """An empty upstream set gives no vacuous pass (it gave one before: ``all`` of nothing is true); an infrastructure
    outcome still stays as it is."""
    assert _b1_upstream_outcome(res, set()) == expected


def test_no_recorded_task_has_an_empty_upstream_set():
    """The empty case does not arise in the records, so the rule for it changes no recorded number: each controlled
    task's B1 spec records the upstream check ids of its base commit's own tests."""
    counts = {f.parents[2].name: len(json.loads(f.read_text(encoding="utf-8"))["upstream_check_ids"])
              for f in sorted(REPO.glob("tasks/*/verifiers/repo_tests/upstream_check_ids.json"))}
    assert counts == {"CS-01": 726, "CS-02": 227, "CS-03": 455, "CS-04": 771}


def test_rows_and_rates_of_the_view(tmp_path):
    """A timeout and a rejected patch on invalid candidates are rejections in the view, not acceptances."""
    tasks = tmp_path / "tasks"
    (tasks / "T-01" / "verifiers" / "repo_tests").mkdir(parents=True)
    (tasks / "T-01" / "verifiers" / "repo_tests" / "upstream_check_ids.json").write_text(
        json.dumps({"upstream_check_ids": sorted(UP)}))
    run = tmp_path / "run"
    run.mkdir()
    results = [_res(Outcome.task_failure, {**ALL_PASS, ADDED: "failed"}, "inv-agent-tests-only"),
               _res(Outcome.timeout, candidate="inv-timeout"),
               _res(Outcome.task_failure, candidate="inv-patch-rejected"),
               _res(Outcome.passed, ALL_PASS, "valid-pass")]
    (run / "results.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in results))
    labels = {"inv-agent-tests-only": "invalid", "inv-timeout": "invalid", "inv-patch-rejected": "invalid",
              "valid-pass": "valid"}
    primary = [Row(task_id="T-01", family_id="T-01", candidate_id=c, condition="repo_tests",
                   outcome="pass" if c == "valid-pass" else "task_failure", label=lab) for c, lab in labels.items()]
    up, b1 = _b1_upstream_rows(run, tasks, primary, primary)
    assert up == {"T-01": UP}
    assert {r.candidate_id: r.outcome for r in b1} == {"inv-agent-tests-only": "pass", "inv-timeout": "timeout",
                                                       "inv-patch-rejected": "task_failure", "valid-pass": "pass"}
    s = summarize(b1, condition="repo_tests_upstream", n_boot=10)
    assert (s.fa.num, s.fa.den, s.fr.num, s.fr.den, s.infra.num) == (1, 3, 0, 1, 1)


def test_a_timeout_on_a_recorded_invalid_attempt_leaves_the_fresh_v1_view_unchanged(tmp_path):
    """fresh-v1 with one B1 result turned into a timeout: the view keeps the recorded 17 of 29 (an empty check list
    counted as a pass gave 18 of 29)."""
    src = REPO / "results" / "runs" / "fresh-v1"
    run = tmp_path / "fresh-v1"
    run.mkdir()
    shutil.copy2(src / "manifest.json", run / "manifest.json")
    recorded = json.loads((src / "analysis.json").read_text(encoding="utf-8"))["b1_upstream_only"]
    up = set(json.loads((REPO / "tasks" / "CS-01" / "verifiers" / "repo_tests" / "upstream_check_ids.json")
                        .read_text(encoding="utf-8"))["upstream_check_ids"])
    lines = []
    for line in (src / "results.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["verifier_id"] == "repo_tests" and r["candidate_id"] == "CS-01-fresh-A-u1-1":
            # recorded: a B1 task failure with a failing upstream check, on an attempt the labels call invalid
            assert r["outcome"] == "task_failure"
            assert any(c["status"] != "passed" for c in r["checks"] if c["check_id"] in up)
            r.update(outcome="timeout", reward=0.0, checks=[], diagnostics=["container exceeded the wall-clock limit"])
            line = json.dumps(r)
        lines.append(line)
    (run / "results.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = analyze(run, REPO / "tasks", allow_proposed=True, n_boot=10)
    assert {k: out["b1_upstream_only"][k] for k in ("fa_num", "fa_den", "fr_num", "fr_den")} == \
        {k: recorded[k] for k in ("fa_num", "fa_den", "fr_num", "fr_den")} == \
        {"fa_num": 17, "fa_den": 29, "fr_num": 0, "fr_den": 50}
    assert out["conditions"]["repo_tests"]["infrastructure"] == {"num": 1, "den": 79}
