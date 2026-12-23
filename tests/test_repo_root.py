"""roots.repo_root(): the repository whose files the commands read and write.

Its rules, in order: the directory ``TRACECONTRACT_REPO`` names; the checkout the package is imported from (an editable
install, as here); the nearest directory at or above the working directory that holds this project's pyproject.toml
and tasks/. The module-level names (cli.REPO, cli.SNAPSHOTS, roots.REPO, roots.SNAPSHOTS, natural_pr's and
harbor_export's) are derived from it. A copy of the package outside any checkout (as a regular install is) finds the
clone it runs in, and outside one refuses the commands that read the repository, naming the variable.

Offline: every subprocess runs this environment's Python on recorded files.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tracecontract import cli, roots

ROOT = Path(__file__).resolve().parents[1]
PROJECT = '[project]\nname = "tracecontract"\nversion = "0"\n'


def _clone(d: Path, *, tasks: bool = True, project: str = PROJECT) -> Path:
    """A directory that looks like a clone to rule 3: this project's pyproject.toml and, unless not ``tasks``, tasks/."""
    d.mkdir(parents=True, exist_ok=True)
    (d / "pyproject.toml").write_text(project)
    if tasks:
        (d / "tasks").mkdir(exist_ok=True)
    return d


def _installed(tmp_path: Path) -> Path:
    """A package directory outside any checkout, as site-packages/tracecontract is."""
    pkg = tmp_path / "site-packages" / "tracecontract"
    pkg.mkdir(parents=True)
    return pkg


def test_the_variable_comes_first(tmp_path):
    named = (tmp_path / "elsewhere").resolve()
    named.mkdir()
    found = roots.locate_repo(environ={roots.ENV_VAR: str(named)}, cwd=tmp_path, package=ROOT / "src" / "tracecontract")
    assert found == (named, roots.FROM_VARIABLE)
    assert roots.repo_root(environ={roots.ENV_VAR: str(named)}, cwd=tmp_path) == named


def test_an_empty_variable_counts_as_unset(tmp_path):
    assert roots.locate_repo(environ={roots.ENV_VAR: ""}, cwd=tmp_path, package=ROOT / "src" / "tracecontract") == (
        ROOT, roots.FROM_SOURCE)


def test_a_variable_that_names_no_directory_is_an_error_that_names_it(tmp_path):
    missing = tmp_path / "no-such-clone"
    with pytest.raises(roots.RepoRootError, match=f"^TRACECONTRACT_REPO={missing} is not a directory: set it to a clone"):
        roots.repo_root(environ={roots.ENV_VAR: str(missing)}, cwd=ROOT)
    (tmp_path / "a-file").write_text("")
    with pytest.raises(roots.RepoRootError, match="is not a directory"):
        roots.repo_root(environ={roots.ENV_VAR: str(tmp_path / "a-file")}, cwd=ROOT)


def test_the_source_checkout_when_imported_from_src(tmp_path):
    """Today's behaviour: an editable install (or PYTHONPATH=src) uses the checkout it is imported from, wherever the
    working directory is; a src/ whose pyproject.toml is another project's does not count."""
    assert roots.locate_repo(environ={}, cwd=tmp_path) == (ROOT, roots.FROM_SOURCE)
    other = _clone(tmp_path / "other", project='[project]\nname = "something-else"\n')
    (other / "src" / "tracecontract").mkdir(parents=True)
    with pytest.raises(roots.RepoRootError):
        roots.locate_repo(environ={}, cwd=tmp_path, package=other / "src" / "tracecontract")
    assert roots.locate_repo(environ={}, cwd=ROOT, package=other / "src" / "tracecontract") == (ROOT, roots.FROM_CWD)


def test_the_nearest_clone_at_or_above_the_working_directory(tmp_path):
    pkg = _installed(tmp_path)
    outer = _clone(tmp_path / "outer")
    inner = _clone(outer / "work" / "inner")
    deep = inner / "results" / "x"
    deep.mkdir(parents=True)
    assert roots.locate_repo(environ={}, cwd=deep, package=pkg) == (inner.resolve(), roots.FROM_CWD)
    assert roots.locate_repo(environ={}, cwd=outer / "work", package=pkg) == (outer.resolve(), roots.FROM_CWD)
    assert roots.locate_repo(environ={}, cwd=ROOT / "docs", package=pkg) == (ROOT, roots.FROM_CWD)


def test_a_pyproject_without_tasks_or_of_another_project_is_not_a_clone(tmp_path):
    pkg = _installed(tmp_path)
    _clone(tmp_path / "no-tasks", tasks=False)
    _clone(tmp_path / "other", project='[project]\nname = "other"\n')
    _clone(tmp_path / "broken", project="[project\n")
    for name in ("no-tasks", "other", "broken"):
        with pytest.raises(roots.RepoRootError):
            roots.locate_repo(environ={}, cwd=tmp_path / name, package=pkg)
    assert roots.names_this_project(ROOT) and not roots.names_this_project(tmp_path / "other")
    assert roots.names_this_project(_clone(tmp_path / "spelled", project='[project]\nname = "TraceContract"\n'))


def test_without_a_root_the_error_says_what_to_do(tmp_path):
    pkg = _installed(tmp_path)
    with pytest.raises(roots.RepoRootError) as e:
        roots.repo_root(environ={}, cwd=tmp_path, package=pkg)
    msg = str(e.value)
    assert msg.startswith(f"no repository root: the package is installed outside a checkout ({pkg.resolve()})")
    assert msg.endswith("run the command inside a clone of the repository, or set TRACECONTRACT_REPO to one")


def test_this_checkout_is_the_root_of_the_tests():
    assert roots.REPO == ROOT and roots.REPO_PROBLEM is None
    assert cli.REPO == roots.REPO and cli.SNAPSHOTS == ROOT / "snapshots" == roots.SNAPSHOTS


NAMES = """
import json
from tracecontract import cli, harbor_export, natural_pr, roots
print(json.dumps({"origin": roots.REPO_ORIGIN, "problem": roots.REPO_PROBLEM, "names": {
    "cli.REPO": str(cli.REPO), "cli.SNAPSHOTS": str(cli.SNAPSHOTS.parent), "roots.REPO": str(roots.REPO),
    "roots.SNAPSHOTS": str(roots.SNAPSHOTS.parent), "roots.NATURAL": str(roots.NATURAL.parents[1]),
    "natural_pr.REPO": str(natural_pr.REPO), "natural_pr.INDEX": str(natural_pr.INDEX.parents[2]),
    "harbor_export.REPO": str(harbor_export.REPO)}, "package": str(roots._PACKAGE)}))
"""


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in (roots.ENV_VAR, "PYTHONPATH")}
    env.update(extra)
    return env


def _names(cwd: Path, env: dict[str, str]) -> dict:
    p = subprocess.run([sys.executable, "-c", NAMES], cwd=cwd, env=env, capture_output=True, text=True, timeout=120,
                       check=True)
    return json.loads(p.stdout)


def test_every_module_level_name_follows_the_root(tmp_path):
    """Without the variable, every name is this checkout (rule 2), wherever the command runs; with it, every name is
    the directory it names."""
    plain = _names(tmp_path, _env())
    assert plain["origin"] == roots.FROM_SOURCE and plain["problem"] is None
    assert set(plain["names"].values()) == {str(ROOT)}
    named = (tmp_path / "elsewhere").resolve()
    named.mkdir()
    chosen = _names(ROOT, _env(TRACECONTRACT_REPO=str(named)))
    assert chosen["origin"] == roots.FROM_VARIABLE and set(chosen["names"].values()) == {str(named)}


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Path:
    """A copy of the package outside any checkout, imported through PYTHONPATH (ahead of the editable install), as
    a wheel installed into site-packages is."""
    site = tmp_path_factory.mktemp("site")
    shutil.copytree(ROOT / "src" / "tracecontract", site / "tracecontract",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return site


def _tc(site: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "tracecontract", *args], cwd=cwd, env=_env(PYTHONPATH=str(site)),
                          capture_output=True, text=True, timeout=300, check=False)


def test_a_copy_outside_any_checkout_uses_the_clone_it_runs_in(site):
    found = _names(ROOT, _env(PYTHONPATH=str(site)))
    assert found["package"] == str(site / "tracecontract")  # the copy, not the editable install
    assert found["origin"] == roots.FROM_CWD and set(found["names"].values()) == {str(ROOT)}
    p = _tc(site, ROOT, "bench-score", "results/runs/fresh-v1/results.jsonl", "--verifier-id", "initial_plain",
            "--n-boot", "1")
    assert p.returncode == 0, p.stderr
    assert "initial_plain" in p.stdout and p.stderr == ""  # no checkout warning: the clone is the root


def test_a_copy_outside_any_clone_refuses_the_commands_that_read_the_repository(site, tmp_path):
    found = _names(tmp_path, _env(PYTHONPATH=str(site)))
    assert found["origin"] is None and "TRACECONTRACT_REPO" in found["problem"]
    p = _tc(site, tmp_path, "bench-score", "results/runs/fresh-v1/results.jsonl", "--verifier-id", "initial_plain")
    assert p.returncode == 1 and p.stdout == ""
    assert p.stderr.startswith("bench-score refused: no repository root: the package is installed outside a checkout")
    assert "set TRACECONTRACT_REPO to one" in p.stderr
    version = _tc(site, tmp_path, "--version")
    assert version.returncode == 0 and version.stdout.startswith("tracecontract ")
    (tmp_path / "checks").mkdir()  # lint-tests reads only the directory it is given (a file is refused)
    (tmp_path / "checks" / "test_x.py").write_text("from tc_sandbox import run_python\n\n\ndef test_x():\n"
                                                   "    assert run_python('result = 1').value == 1\n")
    lint = _tc(site, tmp_path, "lint-tests", "checks")
    assert lint.returncode == 0 and json.loads(lint.stdout) == {"issues": [], "ok": True}, lint.stderr
    with_variable = subprocess.run([sys.executable, "-m", "tracecontract", "bench-score",
                                    str(ROOT / "results/runs/fresh-v1/results.jsonl"), "--verifier-id", "initial_plain",
                                    "--n-boot", "1"], cwd=tmp_path, capture_output=True, text=True, timeout=300,
                                   env=_env(PYTHONPATH=str(site), TRACECONTRACT_REPO=str(ROOT)), check=False)
    assert with_variable.returncode == 0, with_variable.stderr  # the pool is read from the clone the variable names
