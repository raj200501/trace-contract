"""``tests/conftest.py`` stops the run with one line when pytest's base temporary directory is a place where the
commands refuse to write (``evaluate.private_location_problem``), such as a git work tree that does not ignore it.
Without the check, dozens of the tests that run the commands would fail, each with a refusal and no word on why.

Offline: pytest runs in a subprocess, with ``TMPDIR`` (or ``--basetemp``) in a git work tree made under ``tmp_path``,
and only collects one module; nothing is written in the repository.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tracecontract.evaluate import private_location_problem

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git to make a work tree")


def _collect(tmpdir: Path, *options: str) -> subprocess.CompletedProcess:
    """``pytest --collect-only`` of one module, run from the repository with ``TMPDIR`` set to ``tmpdir``."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "TRACECONTRACT"))}
    env["TMPDIR"] = str(tmpdir)
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--collect-only", *options,
                           "tests/test_cli_packaging.py"], cwd=ROOT, env=env, capture_output=True, text=True,
                          timeout=300, check=False)


@pytest.fixture
def work_tree(tmp_path) -> Path:
    """A new git work tree, with a directory ``tmp`` in it that git does not ignore."""
    wt = tmp_path / "wt"
    subprocess.run(["git", "init", "-q", str(wt)], capture_output=True, timeout=60, check=True)
    (wt / "tmp").mkdir()
    return wt


def test_a_temporary_directory_the_commands_refuse_stops_the_run_with_one_line(work_tree):
    problem = private_location_problem(work_tree / "tmp" / "pytest-of-check", ROOT)
    assert problem is not None and "git does not ignore it there" in problem
    p = _collect(work_tree / "tmp")
    assert p.returncode == 4 and p.stdout == ""  # pytest's exit status for a usage error, before the first test
    assert [line for line in p.stderr.splitlines() if line] == [
        f"ERROR: the tests' temporary directory is one the commands refuse ({problem}); run them with TMPDIR=/tmp"]


def test_a_basetemp_the_commands_refuse_names_the_option(work_tree, tmp_path):
    (tmp_path / "plain").mkdir()
    problem = private_location_problem(work_tree / "bt" / "pytest-of-check", ROOT)
    p = _collect(tmp_path / "plain", "--basetemp", str(work_tree / "bt"))
    assert p.returncode == 4 and problem is not None
    assert [line for line in p.stderr.splitlines() if line] == [
        f"ERROR: the tests' temporary directory is one the commands refuse ({problem}); give --basetemp another "
        "directory"]
    assert not (work_tree / "bt").exists()  # stopped before pytest made (or emptied) the directory


def test_a_temporary_directory_the_commands_accept_runs_as_before(tmp_path):
    (tmp_path / "plain").mkdir()
    assert private_location_problem(tmp_path / "plain" / "pytest-of-check", ROOT) is None
    p = _collect(tmp_path / "plain")
    assert p.returncode == 0 and "ERROR" not in p.stderr, p.stderr
    assert re.search(r"(?m)^\d+ tests collected in ", p.stdout), p.stdout
