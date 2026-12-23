"""The command line's own surface and the package metadata: ``--version``, ``python -m tracecontract``, the help's
grouping of the commands by area, a wheel download error as one line, and pyproject.toml's single version source,
dependencies, classifiers and keywords.

Offline: the subprocesses run this environment's Python and print help or versions only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import tracecontract
from tracecontract import cli
from tracecontract.sandbox import docker_runner

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _registered(monkeypatch) -> list[str]:
    """The commands that ``cli.main`` registers, in their order (the subparsers action, seen through a spy)."""
    seen: list = []
    original = argparse.ArgumentParser.add_subparsers

    def spy(self, **kwargs):
        seen.append(original(self, **kwargs))
        return seen[-1]

    monkeypatch.setattr(argparse.ArgumentParser, "add_subparsers", spy)
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    return list(seen[0].choices)


def _tc(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "tracecontract", *args], cwd=cwd, capture_output=True, text=True,
                          timeout=120, check=False)


def test_version_names_the_package_and_the_grading_harness(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert out == f"tracecontract {tracecontract.__version__}, grading harness {docker_runner.HARNESS_VERSION}\n"
    assert out == "tracecontract 0.1.0, grading harness tc-harness/0.3.5\n"


def test_python_m_tracecontract_is_the_command_line(tmp_path, monkeypatch):
    p = _tc("-h", cwd=tmp_path)
    assert p.returncode == 0 and p.stderr == ""
    assert p.stdout.startswith("usage: tracecontract [-h] [--version] COMMAND ...\n\n" + tracecontract.__doc__)
    assert "\ncommands:\n  COMMAND\n    snapshot " in p.stdout
    assert p.stdout.endswith("\n\n" + cli._epilog(_registered(monkeypatch)) + "\n")
    assert "\n\ncommands by area:\n  tasks " in p.stdout
    assert p.stdout.endswith("\n\n`tracecontract COMMAND -h` describes a command.\ndocs/reproduce.md shows the commands "
                             "that reproduce the study.\n")
    version = _tc("--version", cwd=tmp_path)
    assert version.returncode == 0 and version.stdout == f"tracecontract {tracecontract.__version__}, grading harness " \
                                                         f"{docker_runner.HARNESS_VERSION}\n"
    none = _tc(cwd=tmp_path)
    assert none.returncode == 2 and none.stderr.endswith("error: the following arguments are required: COMMAND\n")


def test_the_help_lists_every_command_once_under_its_area(monkeypatch):
    commands = _registered(monkeypatch)
    listed = [c for _, names in cli._AREAS for c in names]
    assert sorted(listed) == sorted(commands), "a command is missing from cli._AREAS, or _AREAS names one that is gone"
    assert [area for area, _ in cli._AREAS] == ["tasks", "grading", "analysis", "review", "bench", "natural arm"]
    epilog = cli._epilog(commands)
    assert "  other " not in epilog
    body = epilog.split("\n\n")[0].splitlines()[1:]
    names = re.findall(r"[a-z][a-z-]+", " ".join(line[len("  natural arm  "):] for line in body))
    assert sorted(names) == sorted(commands)
    assert all(len(line) <= 100 for line in epilog.splitlines())


def test_an_unlisted_command_is_listed_under_other():
    epilog = cli._epilog(["bench", "bench-new", "analyze"])
    assert epilog.splitlines()[1:4] == ["  analysis     analyze", "  bench        bench", "  other        bench-new"]


def test_the_commands_that_run_without_a_repository_exist(monkeypatch):
    assert cli._WITHOUT_REPOSITORY <= set(_registered(monkeypatch))


def test_a_wheel_download_error_is_one_line_and_exit_1(monkeypatch, capsys):
    def fail(a):
        raise docker_runner.WheelDownloadError("the host downloads ... with `python -m pip`, but ... failed (No module "
                                               "named pip); install pip into that environment ...")

    monkeypatch.setattr(cli, "cmd_freeze", fail)
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    with pytest.raises(SystemExit) as e:
        cli.main(["freeze", "tasks/CS-01", "initial_plain"])
    assert e.value.code == "tracecontract freeze: the host downloads ... with `python -m pip`, but ... failed (No " \
                           "module named pip); install pip into that environment ..."


def test_the_version_is_written_once():
    project = PYPROJECT["project"]
    assert "version" not in project and project["dynamic"] == ["version"]
    assert PYPROJECT["tool"]["hatch"]["version"] == {"path": "src/tracecontract/__init__.py"}
    assert re.findall(r'(?m)^__version__ = "([^"]+)"$', (ROOT / "src/tracecontract/__init__.py").read_text()) == [
        tracecontract.__version__]
    citation = re.search(r'(?m)^version: "?([^"\s]+)"?$', (ROOT / "CITATION.cff").read_text(encoding="utf-8"))
    assert citation and citation.group(1) == tracecontract.__version__


def test_pip_is_a_dependency_of_the_package():
    """Grading downloads the sandbox images' pinned wheels with ``python -m pip`` (docker_runner.ensure_wheelhouse),
    so pip is installed with the package, not only with the dev extra."""
    project = PYPROJECT["project"]
    names = [re.split(r"[<>=!~; ]", d, maxsplit=1)[0] for d in project["dependencies"]]
    assert names == ["pydantic", "pip"] and "pip>=24" in project["dependencies"]
    assert not any(d.startswith("pip") for d in project["optional-dependencies"]["dev"])


def test_classifiers_keywords_and_urls():
    project = PYPROJECT["project"]
    classifiers = project["classifiers"]
    for want in ("Programming Language :: Python :: 3.12", "Programming Language :: Python :: 3.13",
                 "Intended Audience :: Science/Research"):
        assert want in classifiers, want
    assert project["license"] == "MIT" and not any(c.startswith("License ::") for c in classifiers)
    assert project["requires-python"] == ">=3.12"
    assert project["keywords"] and all(k == k.lower() for k in project["keywords"])
    assert project["urls"]["Issues"] == project["urls"]["Repository"] + "/issues"
    assert ".ruff_cache/" in (ROOT / ".gitignore").read_text().splitlines()
