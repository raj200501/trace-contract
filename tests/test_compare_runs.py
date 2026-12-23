"""``scripts/compare_runs.py``: the recorded comparisons are what it writes, byte for byte; its files are UTF-8
whatever the locale; and a run directory, a file or a line it cannot read is refused on one line that names it, with
nothing written (exit 1), while a wrong command line is a usage error (exit 2).

Before, a run directory without ``manifest.json`` or ``results.jsonl``, a directory that does not exist and a line
that is not JSON each ended in a Python traceback (``docs/reproduce.md`` runs the script on a new run). The script reads
no ``analysis.json``, so a run without one is compared as before.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_text_io import _locale, _simulate

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "results" / "runs"
SCRIPT = REPO / "scripts" / "compare_runs.py"
RECORDED = sorted(RUNS.glob("*/compare_*.json"))


def _load():
    spec = importlib.util.spec_from_file_location("compare_runs", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cr = _load()


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): "dir" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*"))}


def _result(verifier: str, candidate: str, outcome: str, **extra) -> dict:
    return {"task_id": "CS-01", "verifier_id": verifier, "candidate_id": candidate, "outcome": outcome,
            "reward": 1.0 if outcome == "pass" else 0.0, "checks": [{"check_id": "t1"}], "harness_version": "h",
            "diagnostics": [], "wall_s": 1.0, **extra}


def _run(root: Path, name: str, results: list[dict] | None = None, *, manifest: object | None = None) -> Path:
    """A run directory of one controlled task (``task_dir`` null, so no task directory is read)."""
    d = root / name
    d.mkdir(parents=True)
    if manifest is None:
        manifest = {"run_id": name, "tasks": [{"task_id": "CS-01", "task_dir": None, "candidates": {},
                                               "verifiers": {"v": {"version": 1, "content_sha256": "c"}}}]}
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    rows = results if results is not None else [_result("v", "c1", "pass"), _result("v", "c2", "task_failure")]
    (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return d


@pytest.mark.parametrize("recorded", RECORDED, ids=[f"{p.parent.name}/{p.stem}" for p in RECORDED])
def test_every_recorded_comparison_is_what_the_script_writes(tmp_path, capsys, recorded):
    """The 15 comparisons in ``results/runs`` (``.json`` and ``.md``), from links to the runs' manifests and results in
    directories of the same names."""
    new, old = recorded.parent.name, recorded.stem.removeprefix("compare_")
    for name in (new, old):
        (tmp_path / name).mkdir()
        for f in ("manifest.json", "results.jsonl"):
            (tmp_path / name / f).symlink_to(RUNS / name / f)
    cr.main(str(tmp_path / old), str(tmp_path / new))
    capsys.readouterr()
    for ext in ("json", "md"):
        written = (tmp_path / new / f"compare_{old}.{ext}").read_bytes()
        assert written == (RUNS / new / f"compare_{old}.{ext}").read_bytes(), f"{new}/compare_{old}.{ext}"


def test_the_record_has_fifteen_comparisons():
    assert len(RECORDED) == 15 and all(p.with_suffix(".md").is_file() for p in RECORDED)


@pytest.mark.parametrize("kind", ["latin-1", "ascii"])
def test_the_comparison_is_read_and_written_as_utf8_under_a_locale_that_is_not(tmp_path, monkeypatch, capsys, kind):
    """A diagnostic with characters outside ASCII: under a Latin-1 locale it was read as mojibake (the JSON escaped
    the wrong characters), under the C locale (ASCII) the script ended in a UnicodeDecodeError. Run in this process
    with the locale simulated, or in a child process where the locale is installed."""
    loc = _locale(kind)
    diag = "expected 'caf\u00e9 \u2192 \u00d7', got '\u2014'"
    old = _run(tmp_path, "old", [_result("v", "c1", "pass")])
    new = _run(tmp_path, "new", [_result("v", "c1", "task_failure", diagnostics=[diag])])
    if loc.env is not None:
        p = subprocess.run([sys.executable, str(SCRIPT), str(old), str(new)], env=loc.env, capture_output=True,
                           timeout=300, check=False)
        assert p.returncode == 0 and b"Traceback" not in p.stderr, (loc.how, p.stderr)
    else:
        with monkeypatch.context() as mp:
            _simulate(mp, loc.codec)
            cr.main(str(old), str(new))
        capsys.readouterr()
    summary = json.loads((new / "compare_old.json").read_bytes().decode("ascii"))
    assert summary["outcome_discordant"][0]["new_diagnostics"] == [diag], loc.how
    md = (new / "compare_old.md").read_bytes().decode("utf-8")
    assert f"-> {diag} |" in md, loc.how


def _refusal(old: Path, new: Path) -> str:
    with pytest.raises(SystemExit) as exc:
        cr.main(str(old), str(new))
    assert isinstance(exc.value.code, str), exc.value.code
    return exc.value.code


def _cases(tmp: Path) -> dict[str, tuple[Path, Path, str]]:
    """Each bad input, as (old run, new run, what the refusal names)."""
    good = _run(tmp, "good")
    cases: dict[str, tuple[Path, Path, str]] = {}
    cases["old run missing"] = (tmp / "missing", good, f"the run directory {tmp / 'missing'} does not exist")
    (tmp / "a-file").write_text("x\n", encoding="utf-8")
    cases["new run a file"] = (good, tmp / "a-file", f"the run directory {tmp / 'a-file'} is not a directory")
    d = _run(tmp, "no-manifest")
    (d / "manifest.json").unlink()
    cases["no manifest.json"] = (good, d, f"the run directory {d} holds no manifest.json")
    d = _run(tmp, "no-results")
    (d / "results.jsonl").unlink()
    cases["no results.jsonl"] = (d, good, f"the run directory {d} holds no results.jsonl (nor results_public.jsonl, "
                                          "the results of a published natural run)")
    d = _run(tmp, "manifest-not-json")
    (d / "manifest.json").write_text("{not json", encoding="utf-8")
    cases["manifest.json not JSON"] = (good, d, f"{d / 'manifest.json'} is not JSON: Expecting property name "
                                                "enclosed in double quotes: line 1 column 2 (char 1)")
    d = _run(tmp, "manifest-a-list", manifest=[1, 2])
    cases["manifest.json not a manifest"] = (good, d, f"{d / 'manifest.json'} is not a run manifest: it holds no "
                                                      "list of tasks")
    d = _run(tmp, "manifest-task-without-verifiers", manifest={"run_id": "x", "tasks": [{"task_id": "CS-01"}]})
    cases["a task without verifiers"] = (good, d, f"{d / 'manifest.json'} is not a run manifest: task 1 is not an "
                                                  "object with a task_id and verifiers")
    d = _run(tmp, "manifest-task-dir-a-number", manifest={"run_id": "x", "tasks": [
        {"task_id": "CS-01", "task_dir": 5, "verifiers": {"v": {"version": 1, "content_sha256": "c"}}}]})
    cases["a task_dir that is not a path"] = (good, d, f"{d / 'manifest.json'} is not a run manifest: the task_dir of "
                                                       "task 1 is not a path")
    d = _run(tmp, "manifest-not-utf8")
    (d / "manifest.json").write_bytes(b'{"run_id": "caf\xe9", "tasks": []}')
    cases["manifest.json not UTF-8"] = (good, d, f"{d / 'manifest.json'} cannot be read: 'utf-8' codec can't decode "
                                                 "byte 0xe9 in position 15: invalid continuation byte")
    d = _run(tmp, "results-line-not-json")
    (d / "results.jsonl").write_text(json.dumps(_result("v", "c1", "pass")) + "\n{not json\n", encoding="utf-8")
    cases["a results line not JSON"] = (good, d, f"{d / 'results.jsonl'} line 2 is not JSON: Expecting property "
                                                 "name enclosed in double quotes: line 1 column 2 (char 1)")
    d = _run(tmp, "results-line-a-list")
    (d / "results.jsonl").write_text("[1, 2]\n", encoding="utf-8")
    cases["a results line not an object"] = (good, d, f"{d / 'results.jsonl'} line 1 is not a result: not a JSON "
                                                      "object")
    d = _run(tmp, "results-line-without-outcome")
    row = _result("v", "c1", "pass")
    del row["outcome"]
    (d / "results.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    cases["a result without an outcome"] = (good, d, f"{d / 'results.jsonl'} line 1 is not a result: it has no "
                                                     "outcome")
    d = _run(tmp, "results-line-checks-not-a-list", [_result("v", "c1", "pass", checks=None)])
    cases["a result whose checks are not a list"] = (good, d, f"{d / 'results.jsonl'} line 1 is not a result: its "
                                                              "checks are not a list")
    d = _run(tmp, "output-a-directory")
    (d / "compare_good.json").mkdir()
    cases["an output that is a directory"] = (good, d, f"{d / 'compare_good.json'} is a directory")
    return cases


CASE_NAMES = [
    "old run missing", "new run a file", "no manifest.json", "no results.jsonl", "manifest.json not JSON",
    "manifest.json not a manifest", "a task without verifiers", "a task_dir that is not a path", "manifest.json not UTF-8",
    "a results line not JSON",
    "a results line not an object", "a result without an outcome", "a result whose checks are not a list",
    "an output that is a directory"]


@pytest.mark.parametrize("case", CASE_NAMES)
def test_a_run_it_cannot_read_is_refused_on_one_line_that_names_it_and_nothing_is_written(tmp_path, case):
    old, new, why = _cases(tmp_path)[case]
    before = _tree(tmp_path)
    assert _refusal(old, new) == f"compare_runs refused, nothing written: {why}"
    assert _tree(tmp_path) == before


def test_every_case_is_tested(tmp_path):
    assert list(_cases(tmp_path)) == CASE_NAMES


def test_an_output_name_too_long_for_the_file_system_fails_on_one_line_and_nothing_is_written(tmp_path):
    """The old run's name makes the output's; ``Path.is_dir`` raises for a name the file system cannot take, which
    ended in a traceback."""
    old, new = _run(tmp_path, "o" * 250), _run(tmp_path, "new")
    before = _tree(tmp_path)
    message = _refusal(old, new)
    path = new / f"compare_{'o' * 250}.json"
    assert message.startswith(f"compare_runs failed: {path} cannot be written (") and "Errno" in message, message
    assert message.endswith("); nothing was written"), message
    assert _tree(tmp_path) == before


def test_a_run_name_too_long_for_the_file_system_is_refused_on_one_line(tmp_path):
    """``Path.is_dir`` raises for a run directory's name that the file system cannot take, which ended in a
    traceback."""
    new = _run(tmp_path, "new")
    before = _tree(tmp_path)
    message = _refusal(tmp_path / ("r" * 300), new)
    assert message.startswith(f"compare_runs refused, nothing written: the run directory {tmp_path / ('r' * 300)} "
                              "cannot be read: "), message
    assert _tree(tmp_path) == before


def test_the_command_refuses_with_status_1_and_no_traceback(tmp_path):
    good = _run(tmp_path, "good")
    p = subprocess.run([sys.executable, str(SCRIPT), str(good), str(tmp_path / "my-run")], capture_output=True,
                       text=True, timeout=300, check=False)
    assert (p.returncode, p.stdout) == (1, "")
    missing = tmp_path / "my-run"
    assert p.stderr == f"compare_runs refused, nothing written: the run directory {missing} does not exist\n"


@pytest.mark.parametrize("argv", [[], ["one"], ["one", "two", "three"], ["--old", "a", "b"]])
def test_a_wrong_command_line_is_a_usage_error(argv):
    p = subprocess.run([sys.executable, str(SCRIPT), *argv], capture_output=True, text=True, timeout=300, check=False)
    assert p.returncode == 2 and p.stdout == "" and "Traceback" not in p.stderr
    assert p.stderr.startswith("usage: compare_runs.py [-h] old new\n"), p.stderr


def test_help_prints_the_description_and_exits_0():
    p = subprocess.run([sys.executable, str(SCRIPT), "-h"], capture_output=True, text=True, timeout=300, check=False)
    assert p.returncode == 0 and p.stderr == ""
    assert "Pair-by-pair agreement between two evaluation runs" in p.stdout and "usage: compare_runs.py" in p.stdout
