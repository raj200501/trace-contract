"""In-process grading (B1, the repository's tests) of a candidate that breaks collection of those tests.

pytest records a test module that it cannot collect in its JUnit report as an ``error`` test case whose node id has
no ``::``, and then runs no test, so every scored check is missing. That is the candidate's failure (task_failure), not
a grader fault (verifier_error). These tests run real pytest, the interpreter that runs this suite, on a two-module
toy repository with the argument shape of ``tc_runner.run_repo_tests``, read the report with the harness's own
``_parse_junit`` and aggregate the result host-side, as ``verify_candidate`` does. Offline; no Docker.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tracecontract.sandbox.docker_runner import HARNESS_SRC, HARNESS_VERSION, RawRun, aggregate, junit_collection_errors
from tracecontract.schemas import CheckSpec, Isolation, Outcome, VerifierCondition, VerifierSpec

NONCE = "n0"
CHECKS = ("tests.test_a::test_f", "tests.test_b::test_g")
PKG = "def f():\n    return 1\n\n\ndef g():\n    return 2\n"


def _tc_runner():
    spec = importlib.util.spec_from_file_location("tc_runner_under_test", HARNESS_SRC / "tc_runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "pytest.ini").write_text("[pytest]\n")  # the repository's own configuration fixes pytest's rootdir
    (root / "pkg" / "__init__.py").write_text(PKG)
    (root / "tests" / "test_a.py").write_text("from pkg import f\n\n\ndef test_f():\n    assert f() == 1\n")
    (root / "tests" / "test_b.py").write_text("from pkg import g\n\n\ndef test_g():\n    assert g() == 2\n")
    return root


def _run_repo_tests(repo: Path, tmp_path: Path) -> dict:
    """The results file that ``tc_runner.run_repo_tests`` would write for this run (repository-test mode)."""
    junit = tmp_path / f"junit-{len(list(tmp_path.glob('junit-*.xml')))}.xml"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
    env.update(PYTHONPATH=str(repo), PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}",
                           "-o", "addopts=", "tests"], cwd=repo, env=env, capture_output=True, text=True, timeout=120,
                          check=False)
    assert junit.is_file(), proc.stdout + proc.stderr
    return {"harness_version": HARNESS_VERSION, "nonce": NONCE, "mode": "repo_tests", "status": "completed",
            "pytest_exit_code": proc.returncode, "timed_out": False, "tests": _tc_runner()._parse_junit(str(junit)),
            "collect_errors": [], "tamper_events": []}


def _spec(isolation: Isolation = Isolation.in_process, checks: tuple[str, ...] = CHECKS) -> VerifierSpec:
    return VerifierSpec(verifier_id="repo_tests", task_id="T", condition=VerifierCondition.repo_tests,
                        isolation=isolation, test_dir="verifiers/repo_tests/overlay",
                        checks=[CheckSpec(check_id=c) for c in checks], content_sha256="x")


def _aggregate(results: dict, spec: VerifierSpec):
    return aggregate(RawRun(0, False, results, "", "", 1.0), spec, NONCE)


def test_the_reference_state_passes(repo, tmp_path):
    res = _run_repo_tests(repo, tmp_path)
    assert [(t["nodeid"], t["outcome"]) for t in res["tests"]] == [(c, "passed") for c in CHECKS]
    outcome, checks, diags = _aggregate(res, _spec())
    assert outcome == Outcome.passed and [c.status for c in checks] == ["passed", "passed"] and diags == []


def test_a_candidate_that_breaks_a_test_modules_import_is_a_task_failure(repo, tmp_path):
    (repo / "pkg" / "__init__.py").write_text("def g():\n    return 2\n")  # removes f, which tests/test_a.py imports
    res = _run_repo_tests(repo, tmp_path)
    assert res["pytest_exit_code"] == 2  # interrupted by the collection error: no test ran
    assert [(t["nodeid"], t["outcome"]) for t in res["tests"]] == [("tests.test_a", "error")]
    outcome, checks, diags = _aggregate(res, _spec())
    assert outcome == Outcome.task_failure
    assert [(c.check_id, c.status) for c in checks] == [(c, "missing") for c in CHECKS]
    assert diags == ["repository tests failed to collect: tests.test_a"]


def test_a_candidate_with_a_syntax_error_in_the_package_is_a_task_failure(repo, tmp_path):
    (repo / "pkg" / "__init__.py").write_text("def f(:\n")
    res = _run_repo_tests(repo, tmp_path)
    outcome, checks, diags = _aggregate(res, _spec())
    assert outcome == Outcome.task_failure and {c.status for c in checks} == {"missing"}
    assert diags == ["repository tests failed to collect: tests.test_a, tests.test_b"]


def test_a_missing_check_without_a_collection_error_stays_a_verifier_error(repo, tmp_path):
    res = _run_repo_tests(repo, tmp_path)  # the reference state: both modules collect and pass
    outcome, checks, diags = _aggregate(res, _spec(checks=(*CHECKS, "tests.test_a::test_gone")))
    assert outcome == Outcome.verifier_error and diags == ["expected checks missing from results"]
    assert [c.status for c in checks] == ["passed", "passed", "missing"]


def test_a_missing_junit_report_is_still_a_task_failure_in_repository_test_mode():
    res = {"harness_version": HARNESS_VERSION, "nonce": NONCE, "status": "completed", "timed_out": False, "tests": [],
           "collect_errors": [{"nodeid": "<junit>", "longrepr": "no junit report produced"}], "tamper_events": []}
    outcome, _, diags = _aggregate(res, _spec())
    assert outcome == Outcome.task_failure and diags == ["repository tests failed to collect"]


def test_process_separated_collection_errors_stay_verifier_errors():
    res = {"harness_version": HARNESS_VERSION, "nonce": NONCE, "status": "completed", "tests": [],
           "collect_errors": [{"nodeid": "test_a.py", "longrepr": "SyntaxError"}], "tamper_events": []}
    assert _aggregate(res, _spec(Isolation.process_separated))[0] == Outcome.verifier_error
    res = {**res, "collect_errors": [], "tests": [{"nodeid": "tests.test_a", "outcome": "error"}]}
    assert _aggregate(res, _spec(Isolation.process_separated))[0] == Outcome.verifier_error


def test_only_module_or_directory_errors_count_as_collection_errors():
    tests = [{"nodeid": "tests.test_a", "outcome": "error"}, {"nodeid": "tests.sub", "outcome": "failed"},
             {"nodeid": "tests.test_b::test_g", "outcome": "error"}, {"nodeid": "tests.test_c", "outcome": "skipped"},
             {"nodeid": "tests.test_d", "outcome": "passed"}, {"nodeid": "", "outcome": "error"},
             {"outcome": "error"}, {"nodeid": "tests.test_a", "outcome": "error"}]
    assert junit_collection_errors(tests) == ["tests.sub", "tests.test_a"]
