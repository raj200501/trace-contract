"""The bench grades in the sandbox (``tracecontract bench``, decision log D87): a published condition's frozen tests,
graded as a submission, give the run's recorded outcomes; running again resumes; another submission in the same
directory is refused; the example check of ``docs/benchmark.md`` runs and passes; and a smoke run (``bench --smoke``)
of C3 passes the reference solution and rejects the no-op.

Requires a working Docker daemon and the task's base snapshot (marker ``docker``); skipped otherwise.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from test_bench import guide_example

from tracecontract import bench
from tracecontract.cli import CACHE

REPO = Path(__file__).resolve().parents[1]
TASK = "CS-02"

pytestmark = pytest.mark.docker


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


@pytest.fixture(autouse=True)
def _docker_and_snapshot() -> None:
    """Skip at run time, not at collection, so the tests are always listed."""
    if not _docker_ok():  # pragma: no cover - environment dependent
        pytest.skip("Docker daemon not available")
    if not (REPO / "snapshots" / TASK).is_dir():  # pragma: no cover - environment dependent
        pytest.skip(f"no base snapshot of {TASK} here (run `tracecontract snapshot tasks/{TASK}`)")


def test_a_baseline_graded_by_the_bench_gets_the_runs_outcomes_and_resumes(tmp_path):
    pool = bench.load_pool(REPO)
    rows = sorted((r for r in pool.rows if r.task_id == TASK), key=lambda r: r.candidate_id)
    picked = [next(r for r in rows if r.label == "valid").candidate_id, next(r for r in rows if r.label == "invalid").candidate_id]
    out = tmp_path / "out"
    first = bench.run(REPO, out_dir=out, baseline="initial_plain", tasks=[TASK], repeats=1, cache_dir=CACHE / "images",
                      candidates=picked)
    assert first["graded"] == 2 and not first["scored"]
    for key, outcome in first["outcomes"].items():
        t, cid = key.split(" ")
        assert outcome == pool.recorded[("initial_plain", t, cid)], key
    record = json.loads((out / "bench.json").read_text(encoding="utf-8"))
    assert record["baseline"] == "initial_plain" and record["repeats"] == 1
    assert record["images"][TASK]["recorded_id"] == pool.task_entry(TASK)["image_id"]
    assert (out / TASK / "spec.json").is_file() and (out / TASK / "tests").is_dir() and any((out / "logs").iterdir())
    lines = (out / "results.jsonl").read_text(encoding="utf-8").splitlines()
    again = bench.run(REPO, out_dir=out, baseline="initial_plain", tasks=[TASK], repeats=1, cache_dir=CACHE / "images",
                      candidates=picked)
    assert again["outcomes"] == first["outcomes"]
    assert (out / "results.jsonl").read_text(encoding="utf-8").splitlines() == lines  # nothing graded twice
    with pytest.raises(bench.BenchError, match="holds the results of another submission"):
        bench.run(REPO, out_dir=out, baseline="full_audited", tasks=[TASK], repeats=1, cache_dir=CACHE / "images",
                  candidates=picked)


def test_the_guides_example_check_runs_in_the_sandbox(tmp_path):
    pool = bench.load_pool(REPO)
    sub = tmp_path / "sub" / TASK
    sub.mkdir(parents=True)
    (sub / "test_example.py").write_text(guide_example(), encoding="utf-8")
    picked = pool.candidate_ids(TASK)[:2]
    r = bench.run(REPO, out_dir=tmp_path / "out", submission=tmp_path / "sub", repeats=1, cache_dir=CACHE / "images",
                  candidates=picked)
    assert r["outcomes"] == {f"{TASK} {c}": "pass" for c in picked}  # every attempt keeps insert's return value


def test_a_smoke_run_of_c3_passes_the_reference_and_rejects_the_no_op():
    """As the run's records have it: full_plain passed the reference solution in fresh-v1 and rejected the no-op in
    the pilot runs, which graded the same frozen tests (test_bench_pool.py checks those records)."""
    pool = bench.load_pool(REPO)
    lines: list[str] = []
    res = bench.smoke(REPO, baseline="full_plain", tasks=[TASK], cache_dir=CACHE / "images", progress=lines.append)
    assert res["ok"] is True and res["smoke"] is True and len(lines) == 2
    ref, noop = res["tasks"][TASK]["reference"], res["tasks"][TASK]["noop"]
    assert ref["outcome"] == pool.recorded[("full_plain", TASK, f"{TASK}-reference")] == "pass"
    assert noop["candidate_id"] == f"{TASK}-noop-eval" and noop["outcome"] == "task_failure"
