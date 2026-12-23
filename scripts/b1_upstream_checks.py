"""Record which B1 checks come from the upstream repository's own tests.

B1 (repository tests at the reference state) uses the test files of the reference
state. For controlled tasks the reference is the session agent's final state, so some
B1 checks are tests the agent itself added. This script collects the test ids of the
BASE snapshot's test files in the sandbox (pytest --collect-only) and writes
``tasks/<id>/verifiers/repo_tests/upstream_check_ids.json``: the B1 check ids that
also exist at the base commit. The analysis uses it for an exploratory split of B1
(decision log D37). The frozen B1 verifier itself is not changed.

Every task named is collected before anything is written. The script refuses, and writes
nothing, when a collection exits with a status other than 0 (for example 125 when Docker
cannot run the container, 2 when pytest meets a collection error, 5 when it collects no
test), when a collection's output is not UTF-8, or when a task's upstream set would be
empty: a partial or empty set would count the missing checks as added in the reference.

Usage: python scripts/b1_upstream_checks.py tasks/CS-01 [...]
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tracecontract.cli import CACHE, SNAPSHOTS
from tracecontract.sandbox.docker_runner import build_env_image
from tracecontract.schemas import TaskManifest, VerifierSpec
from tracecontract.store import load

UPSTREAM_FILE = Path("verifiers") / "repo_tests" / "upstream_check_ids.json"
STDERR_LINES = 15  # the last lines of the collection's stderr that a refusal quotes


class Refused(Exception):
    """A task's upstream set cannot be recorded; nothing is written."""


def junit_id(nodeid: str) -> str:
    """'tests/test_more.py::Cls::test_x[p]' -> 'tests.test_more.Cls::test_x[p]' (the grader's check ids)."""
    parts = nodeid.split("::")
    module = parts[0][:-3] if parts[0].endswith(".py") else parts[0]
    classname = ".".join([module.replace("/", ".")] + parts[1:-1])
    return f"{classname}::{parts[-1]}"


def collect(task_dir: Path) -> list[str]:
    """The check ids of the tests that pytest collects from the task's base snapshot, in the sandbox image (offline,
    unprivileged, with the limits of ``tracecontract sandbox-pytest``); :class:`Refused` unless it exits with 0."""
    m = load(task_dir / "task.json", TaskManifest)
    tag, _ = build_env_image(m.env_requirements, CACHE / "images")
    base = (SNAPSHOTS / m.task_id).resolve()
    cmd = ["docker", "run", "--rm", "--init", "--network", "none", "--cap-drop", "ALL", "--security-opt",
           "no-new-privileges", "--memory", "2g", "--pids-limit", "256", "--read-only", "--tmpfs", "/tmp:rw,size=256m",
           "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", f"PYTHONPATH={m.candidate_pythonpath}", "-v", f"{base}:/work:ro",
           "-w", "/work", "--user", "1001:1001", tag,
           "python", "-m", "pytest", "-p", "no:cacheprovider", "--collect-only", "-q", *m.repo_test_args]
    # Read as bytes. The ids are recorded, so the output, which the sandbox's Python writes in UTF-8, is decoded as
    # strict UTF-8 and refused if it is not. stderr is only quoted in a refusal, with each byte that is not UTF-8
    # replaced.
    proc = subprocess.run(cmd, capture_output=True, timeout=600, check=False)  # its status is checked
    if proc.returncode != 0:
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
        tail = "\n".join(stderr.strip().splitlines()[-STDERR_LINES:]) or "(no stderr)"
        raise Refused(f"{m.task_id}: the collection in the sandbox exited with status {proc.returncode}; the last "
                      f"lines of its stderr:\n{tail}")
    try:
        lines = proc.stdout.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise Refused(f"{m.task_id}: the collection's output is not UTF-8 "
                      f"(byte {proc.stdout[exc.start]:#04x} at offset {exc.start})") from None
    return sorted(junit_id(line.strip()) for line in lines if "::" in line and not line.startswith(" "))


def upstream_record(task_dir: Path) -> dict:
    """The content of the task's ``upstream_check_ids.json``; :class:`Refused` when the upstream set is empty."""
    spec = load(task_dir / "verifiers" / "repo_tests" / "spec.json", VerifierSpec)
    collected = set(collect(task_dir))
    checks = [c.check_id for c in spec.checks]
    kept = sorted(c for c in checks if c in collected)
    if not collected:
        raise Refused(f"{task_dir.name}: the collection exited with status 0 but listed no test id")
    if not kept:
        raise Refused(f"{task_dir.name}: none of the {len(collected)} collected test ids is one of B1's "
                      f"{len(checks)} check ids, so the upstream set would be empty")
    return {"note": "B1 check ids that also exist in the base commit's own test files (collected with pytest "
                    "--collect-only on the base snapshot); the rest were added in the reference state.",
            "n_b1_checks": len(checks), "n_upstream": len(kept), "n_added_in_reference": len(checks) - len(kept),
            "upstream_check_ids": kept}


def main(*task_dirs: str) -> None:
    records = []
    for td in map(Path, task_dirs):  # every task first: a refusal leaves every file as it was
        try:
            records.append((td, upstream_record(td)))
        except Refused as exc:
            raise SystemExit(f"b1_upstream_checks refused, nothing written: {exc}") from None
    for td, out in records:
        (td / UPSTREAM_FILE).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
        print(td.name, {k: v for k, v in out.items() if k.startswith("n_")})


if __name__ == "__main__":
    main(*sys.argv[1:])
