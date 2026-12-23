"""The command line's own surface and the package metadata: ``--version``, ``python -m tracecontract``, the help's
grouping of the commands by area and its words for the task, id, repeats and resamples arguments, a wheel download
error as one line, and pyproject.toml's single version source, dependencies (every module the package imports is
declared, and pydantic's floor is the version that generates the bench's schemas), classifiers and keywords.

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


def _parsers(monkeypatch) -> tuple[dict[str, argparse.ArgumentParser], dict[str, str]]:
    """Each command's parser, and each command's line in the help, from the parser that ``cli.main`` builds."""
    seen: list = []
    original = argparse.ArgumentParser.add_subparsers

    def spy(self, **kwargs):
        seen.append(original(self, **kwargs))
        return seen[-1]

    monkeypatch.setattr(argparse.ArgumentParser, "add_subparsers", spy)
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    return dict(seen[0].choices), {a.dest: a.help for a in seen[0]._choices_actions}


def test_the_task_arguments_ids_repeats_and_resamples_are_described(monkeypatch):
    """The arguments that a first reading of ``-h`` meets without a word: the task directory of every command that
    reads one, the verifier and candidate ids, the runs per pair, the bootstrap resamples and natural-index's
    directory. Each statement is checked against what it describes."""
    parsers, lines = _parsers(monkeypatch)

    def help_of(command: str, dest: str) -> str | None:
        return next(a.help for a in parsers[command]._actions if a.dest == dest)

    with_task = sorted(c for c, p in parsers.items() if any(a.dest == "task" and not a.option_strings for a in p._actions))
    assert with_task == sorted(["snapshot", "build-verifier", "grade", "audit", "add-candidate", "add-stratum-candidate",
                                "freeze", "validate-task", "accept-task", "make-contract", "render-session",
                                "sandbox-python", "sandbox-pytest", "materialize", "export-gen-workspace",
                                "reconstruction-check"])
    assert all(help_of(c, "task") == cli.TASK_HELP == "a task directory, e.g. tasks/CS-04" for c in with_task)
    for command in ("review-packet", "evaluate", "task-card"):
        tasks = next(a for a in parsers[command]._actions if a.dest == "tasks")
        assert (tasks.nargs, tasks.metavar, tasks.help) == ("+", "TASK", "task directories, e.g. tasks/CS-01"), command
    for command in ("grade", "audit", "freeze"):  # an unknown verifier is refused with the task's verifiers listed
        assert help_of(command, "verifier_id") == cli.VERIFIER_HELP
    assert (ROOT / "tasks" / "CS-04" / "verifiers" / "full_audited" / "spec.json").is_file()
    assert help_of("build-verifier", "verifier_id") == ("the verifier whose tests are in the task's "
                                                        "verifiers/<verifier_id>/ (--test-subdir)")
    for command in ("grade", "materialize"):
        assert help_of(command, "candidate_id") == cli.CANDIDATE_HELP
    assert "candidates/CS-01-pre-correction.json" in (ROOT / "tasks" / "CS-01" / "task.json").read_text(encoding="utf-8")
    for command in ("add-candidate", "add-stratum-candidate"):
        assert help_of(command, "candidate_id") == "the id of the new candidate"
    assert help_of("grade", "repeats") == "runs of the pair (default 1)"
    assert help_of("evaluate", "repeats") == ("runs per pair (default 1; a new run grades every pair 3 times: protocol "
                                              "§15.3, docs/reproduce.md)")
    assert "* Every new pair is graded three times." in (ROOT / "experiments" / "protocol.md").read_text(encoding="utf-8")
    assert "--repeats 3" in (ROOT / "docs" / "reproduce.md").read_text(encoding="utf-8")
    for command in ("grade", "evaluate"):
        assert next(a.default for a in parsers[command]._actions if a.dest == "repeats") == 1
    for command in ("analyze", "bench", "bench-score"):
        assert help_of(command, "n_boot") == "bootstrap resamples (default 2000)"
        assert next(a.default for a in parsers[command]._actions if a.dest == "n_boot") == 2000
    assert help_of("natural-index", "tasks") == "the directory of the natural tasks (default: data/natural/tasks)"
    assert next(a.default for a in parsers["natural-index"]._actions if a.dest == "tasks") == str(
        cli.REPO / "data" / "natural" / "tasks")
    # analyze writes into the run directory it reads, and refuses a committed one; validate-task's exit status
    assert help_of("analyze", "run_dir") == "a run directory that `tracecontract evaluate` wrote"
    assert lines["analyze"] == ("compute FA/FR, paired comparisons and tables for a run, written into its directory "
                                "(analysis.json, analysis.md); a committed run is refused: analyze a copy")
    assert lines["validate-task"] == ("validate a task directory (contracts, candidates, verifiers, snapshot); exit 1 if "
                                      "the snapshot, or a verifier's test files or check list, differ from their "
                                      "recorded hashes")
    for command in ("analyze", "validate-task"):  # the same sentence heads the command's own -h page
        assert parsers[command].description == lines[command]
    for command in ("grade", "analyze", "validate-task", "natural-index"):
        assert "\n" in parsers[command].format_help()  # every help text formats (no stray % in a text)


def test_an_unknown_verifier_lists_the_tasks_verifiers(capsys, monkeypatch):
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    with pytest.raises(SystemExit) as e:
        cli.main(["grade", str(ROOT / "tasks" / "CS-01"), "nosuch", "CS-01-pre-correction"])
    assert str(e.value.code).startswith("grade refused: CS-01 has no verifier 'nosuch' (no verifiers/nosuch/spec.json); "
                                        "its verifiers: full_audited, full_plain, ")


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
    assert names == ["pydantic", "pip", "packaging"] and "pip>=24" in project["dependencies"]
    assert not any(d.startswith("pip") for d in project["optional-dependencies"]["dev"])


def test_pydantic_from_2_10_on_the_version_that_generates_the_bench_schemas():
    """pydantic 2.7 to 2.9 generate other JSON Schemas than the committed docs/bench/*.schema.json (a single-value
    Literal gains an "enum", a dict's keys lose "propertyNames"), so ``bench-schemas --check`` and its test fail there;
    from 2.10.0 on they are generated byte for byte. The floor is 2.10, and the pinned environment lies above it."""
    from packaging.requirements import Requirement
    from packaging.version import Version

    pydantic = Requirement(next(d for d in PYPROJECT["project"]["dependencies"] if d.startswith("pydantic")))
    assert pydantic.specifier == Requirement("pydantic>=2.10,<3").specifier
    assert not pydantic.specifier.contains("2.9.2") and pydantic.specifier.contains("2.10.0")
    pins = dict(line.split("==") for line in (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
                if line and not line.startswith("#"))
    assert pydantic.specifier.contains(pins["pydantic"]) and Version(pins["pydantic"]) >= Version("2.10")


def _imports(path: Path) -> set[str]:
    """The top-level names of the modules that a Python file imports (absolute imports only)."""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    return names | {n.module.split(".")[0] for n in ast.walk(tree)
                    if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module}


def test_every_module_the_package_imports_is_declared():
    """Each module that the package imports, at the top of a file or in a function, comes with Python, is the package's
    own, or is a declared distribution: a dependency (pydantic; packaging, which natural_env reads a closure's
    requirements with) or the ``data`` extra's duckdb, which the natural arm's screening imports where it is installed.
    The sandbox harness runs inside the grading images, with their own pinned wheels, and is left out."""
    src = ROOT / "src" / "tracecontract"
    harness = src / "sandbox" / "harness"
    imported = set().union(*(_imports(p) for p in src.rglob("*.py") if harness not in p.parents))
    project = PYPROJECT["project"]
    declared = {re.split(r"[<>=!~; ]", d, maxsplit=1)[0] for d in project["dependencies"]}
    data = {re.split(r"[<>=!~; ]", d, maxsplit=1)[0] for d in project["optional-dependencies"]["data"]}
    third_party = imported - set(sys.stdlib_module_names) - {"tracecontract", "__future__"}
    assert third_party <= declared | data, sorted(third_party - declared - data)
    assert {"pydantic", "packaging"} <= third_party & declared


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
    assert ".ruff_cache/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
