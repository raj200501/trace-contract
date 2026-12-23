"""Where the repository is, and where a task's base snapshot and the records of its runs live, by population.

The repository root (:func:`repo_root`) is, in this order:

1. the directory that the environment variable ``TRACECONTRACT_REPO`` names;
2. the checkout that the package is imported from, when it is imported from ``<repo>/src`` (an editable install,
   or ``PYTHONPATH=src``);
3. the nearest directory at or above the working directory whose ``pyproject.toml`` names ``tracecontract`` and
   that holds ``tasks/`` (a regular install, run inside a clone).

``REPO`` and the names below are computed from it once, when the package is imported. Without a root, ``REPO``
stays where the package files lie, as before, and ``REPO_PROBLEM`` says what is missing; the commands that read the
repository then refuse with it (``cli.main``).

Controlled tasks (``tasks/CS-xx``) keep their base snapshots in ``<repo>/snapshots/<id>``. Natural
PR-review tasks are built under the git-ignored ``data/natural/`` (protocol §17.4):

* tasks in ``data/natural/tasks/<id>``;
* base snapshots in ``data/natural/snapshots/<id>``. The compiler records this root, relative to the
  repository, in the task's provenance notes as ``snapshot_root`` (``natural_pr._build``);
* run records in ``data/natural/runs/<run>``.

Every command and script that needs a task's base snapshot asks :func:`snapshot_root`, so a natural task
is never looked for under ``snapshots/`` and a controlled task never under ``data/natural``.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ENV_VAR = "TRACECONTRACT_REPO"
# How the root was found (REPO_ORIGIN): the variable, the checkout the package is imported from, the working directory.
FROM_VARIABLE, FROM_SOURCE, FROM_CWD = "variable", "source checkout", "working directory"
_PACKAGE = Path(__file__).resolve().parent


class RepoRootError(RuntimeError):
    """No repository root can be found (:func:`repo_root`); the message names ``TRACECONTRACT_REPO``."""


def names_this_project(d: str | Path) -> bool:
    """Whether ``d/pyproject.toml`` is this project's: its ``[project]`` name is ``tracecontract``."""
    try:
        data = tomllib.loads((Path(d) / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    project = data.get("project")
    name = project.get("name") if isinstance(project, dict) else None
    return isinstance(name, str) and re.sub(r"[-_.]+", "-", name).lower() == "tracecontract"


def locate_repo(*, environ: Mapping[str, str] | None = None, cwd: str | Path | None = None,
                package: str | Path | None = None) -> tuple[Path, str]:
    """The repository root and how it was found (``FROM_VARIABLE``, ``FROM_SOURCE`` or ``FROM_CWD``), by the rules of
    this module's docstring; :class:`RepoRootError` without one.

    ``environ`` (default ``os.environ``), ``cwd`` (default the working directory) and ``package`` (default this
    package's directory) are parameters for the tests. An empty ``TRACECONTRACT_REPO`` counts as unset."""
    value = (os.environ if environ is None else environ).get(ENV_VAR, "")
    if value:
        root = Path(value).expanduser()
        if not root.is_dir():
            raise RepoRootError(f"{ENV_VAR}={value} is not a directory: set it to a clone of the repository (the "
                                "directory that holds pyproject.toml and tasks/), or unset it")
        return root.resolve(), FROM_VARIABLE
    pkg = Path(package).resolve() if package is not None else _PACKAGE
    if pkg.parent.name == "src" and names_this_project(pkg.parent.parent):
        return pkg.parent.parent, FROM_SOURCE
    try:
        here = Path(cwd).resolve() if cwd is not None else Path.cwd().resolve()
    except OSError:  # the working directory was removed
        here = None
    for d in (here, *here.parents) if here is not None else ():
        if names_this_project(d) and (d / "tasks").is_dir():
            return d, FROM_CWD
    raise RepoRootError(f"no repository root: the package is installed outside a checkout ({pkg}), and no directory "
                        f"at or above the working directory holds this project's pyproject.toml and tasks/; run the "
                        f"command inside a clone of the repository, or set {ENV_VAR} to one")


def repo_root(*, environ: Mapping[str, str] | None = None, cwd: str | Path | None = None,
              package: str | Path | None = None) -> Path:
    """The repository root, whose files the commands read and write by default (snapshots, transcripts, task and
    result directories): see :func:`locate_repo`, which also says how it was found."""
    return locate_repo(environ=environ, cwd=cwd, package=package)[0]


def _import_root() -> tuple[Path, str | None, str | None]:
    """``(REPO, REPO_ORIGIN, REPO_PROBLEM)`` when the package is imported: the root, how it was found and no problem;
    without a root, the directory two above the package (the root before :func:`repo_root` existed), no origin and
    the reason."""
    try:
        root, origin = locate_repo()
    except RepoRootError as exc:
        return _PACKAGE.parents[1], None, str(exc)
    return root, origin, None


REPO, REPO_ORIGIN, REPO_PROBLEM = _import_root()
SNAPSHOTS = REPO / "snapshots"
NATURAL = REPO / "data" / "natural"
NATURAL_TASKS = NATURAL / "tasks"
NATURAL_SNAPSHOTS = NATURAL / "snapshots"
NATURAL_RUNS = NATURAL / "runs"
NATURAL_PR = "natural:pr-review"


class RootError(ValueError):
    """A task's recorded snapshot root is unusable (absolute, outside the repository, or inside ``tasks/``)."""


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def population(task_dir: str | Path) -> str | None:
    """The population recorded in the task's ``task.json`` (None when the file is missing or unreadable)."""
    pop = _json(Path(task_dir) / "task.json").get("population")
    return pop if isinstance(pop, str) else None


def is_natural_pr(task_dir: str | Path) -> bool:
    return population(task_dir) == NATURAL_PR


def _notes(task_dir: Path) -> dict[str, Any]:
    notes = _json(task_dir / "provenance.json").get("notes")
    if isinstance(notes, str):  # provenance notes are stored as a JSON string
        try:
            notes = json.loads(notes)
        except ValueError:
            return {}
    return notes if isinstance(notes, dict) else {}


def snapshot_root(task_dir: str | Path, *, repo: str | Path = REPO) -> Path:
    """The directory that holds the task's base snapshot (``<root>/<task id>``).

    * natural:pr-review: ``<repo>/<snapshot_root>`` from the provenance notes; without that field, the
      ``snapshots`` directory next to the task's tasks directory (``data/natural/snapshots`` for
      ``data/natural/tasks/<id>``);
    * every other population: ``<repo>/snapshots``.

    A recorded root that is absolute, leaves the repository or lies under ``tasks/`` is refused.
    """
    repo = Path(repo).resolve()
    td = Path(task_dir)
    if not is_natural_pr(td):
        return repo / "snapshots"
    rel = _notes(td).get("snapshot_root")
    if rel:
        if not isinstance(rel, str) or Path(rel).is_absolute():
            raise RootError(f"{td.name}: snapshot_root {rel!r} must be a path relative to the repository")
        root = (repo / rel).resolve()
        if root != repo and repo not in root.parents:
            raise RootError(f"{td.name}: snapshot_root {rel!r} leaves the repository")
    else:
        root = td.resolve().parent.parent / "snapshots"
    tasks = (repo / "tasks").resolve()
    if root == tasks or tasks in root.parents:
        raise RootError(f"{td.name}: snapshot_root {root} lies under tasks/")
    return root


def snapshot_dir(task_dir: str | Path, *, repo: str | Path = REPO) -> Path:
    """The task's base snapshot directory: ``snapshot_root(task_dir) / <task id>``."""
    return snapshot_root(task_dir, repo=repo) / Path(task_dir).name
