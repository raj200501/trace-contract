"""The lint configuration follows the code locks: ruff never lints a file whose bytes a record holds by sha256.

CONTRIBUTING.md ("Code locks") lists four records that hash code. Three of them lock their files outright, so no fix
may touch them, and ``[tool.ruff]`` in pyproject.toml excludes them:

* CMA-v2: ``code_sha256`` of results/analyses/mutation-audit-v2/manifest.json and of its prereg_lock.json;
* the exploratory re-analysis: the code among ``meta.inputs_sha256`` of
  results/analyses/pilot-v0.3.3-exploratory/analysis.json;
* the fixture task FX-01 (tests/fixtures/harbor_fx01): its frozen verifier v1 records the sha256 of its tests.

The fourth, the training selection's ``selection_files_sha256``, allows its code to change while the outputs
regenerate (``scripts/build_training_selection.py --check``), so those files are linted. The sandbox harness is linted
too, with the two rules that would ask for an edit of its bytes turned off. The configuration is read with tomllib;
where ruff is installed, ruff itself is asked which files it lints.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tracecontract.verifier import hash_test_dir

ROOT = Path(__file__).resolve().parents[1]
CMA_V2 = ROOT / "results" / "analyses" / "mutation-audit-v2"
EXPLORATORY = ROOT / "results" / "analyses" / "pilot-v0.3.3-exploratory" / "analysis.json"
FIXTURES = "tests/fixtures"
FX01 = ROOT / FIXTURES / "harbor_fx01"
FX01_TASK = FX01 / "tasks" / "FX-01"
HARNESS = "src/tracecontract/sandbox/harness/**"
HARNESS_FILE = "src/tracecontract/sandbox/harness/tc_runner.py"
SELECTION = ROOT / "results" / "analyses" / "fresh-v1-training-selection" / "selection_manifest.json"


def ruff_config() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["ruff"]


def cma_v2_locked() -> set[str]:
    """The scripts and the test whose sha256 CMA-v2's manifest and its lock record (both maps name the same files)."""
    maps = [json.loads((CMA_V2 / name).read_text(encoding="utf-8"))["code_sha256"]
            for name in ("manifest.json", "prereg_lock.json")]
    assert sorted(maps[0]) == sorted(maps[1])
    return set(maps[0])


def exploratory_locked() -> set[str]:
    """The code among the inputs whose sha256 the exploratory re-analysis records; the others are frozen records."""
    return {key for key in json.loads(EXPLORATORY.read_text(encoding="utf-8"))["meta"]["inputs_sha256"]
            if key.endswith(".py")}


def fx01_locked() -> set[str]:
    """Every file of the fixture task FX-01."""
    return {p.relative_to(ROOT).as_posix() for p in FX01.rglob("*") if p.is_file() and "__pycache__" not in p.parts}


def locked() -> dict[str, set[str]]:
    return {"CMA-v2": cma_v2_locked(), "exploratory re-analysis": exploratory_locked(), "FX-01": fx01_locked()}


def covered(path: str, entries: list[str]) -> bool:
    """Whether one of the ``extend-exclude`` entries (files or directories, relative to the root) covers ``path``."""
    return any(path == e or path.startswith(e.rstrip("/") + "/") for e in entries)


def test_the_locks_are_read_from_their_records():
    assert cma_v2_locked() == {"scripts/mutation_probe.py", "scripts/mutation_audit_analysis.py",
                               "tests/test_mutation_probe.py"}
    assert exploratory_locked() == {"scripts/exploratory_reanalysis.py"}
    assert {f"{FIXTURES}/harbor_fx01/tasks/FX-01/verifiers/v1/tests/test_add.py",
            f"{FIXTURES}/harbor_fx01/tasks/FX-01/verifiers/v1/spec.json"} <= fx01_locked()
    for lock, files in locked().items():
        for f in files:
            assert (ROOT / f).is_file(), (lock, f)


def test_the_fixture_verifier_is_frozen_with_the_hash_of_its_tests():
    spec = json.loads((FX01_TASK / "verifiers" / "v1" / "spec.json").read_text(encoding="utf-8"))
    assert spec["frozen"] is True
    assert hash_test_dir(FX01_TASK / spec["test_dir"]) == spec["content_sha256"]


def test_every_locked_file_is_excluded_from_ruff():
    cfg = ruff_config()
    missing = sorted(f"{lock}: {f}" for lock, files in locked().items() for f in files
                     if not covered(f, cfg["extend-exclude"]))
    assert missing == [], "add these to [tool.ruff] extend-exclude in pyproject.toml, with a comment naming the lock"
    assert cfg["force-exclude"] is True  # a locked file named on the command line stays excluded


def test_the_exclude_list_names_the_locks_and_nothing_else():
    entries = ruff_config()["extend-exclude"]
    want = {FIXTURES} | {f for files in locked().values() for f in files if not covered(f, [FIXTURES])}
    assert sorted(entries) == sorted(want)


def test_the_harness_is_linted_with_two_rules_off():
    cfg = ruff_config()
    assert cfg["lint"]["per-file-ignores"][HARNESS] == ["RUF100", "SIM115"]
    assert not covered(HARNESS_FILE, cfg["extend-exclude"])


def _linted(*paths: str) -> set[str]:
    """The files that ruff, with the repository's configuration, would check among ``paths``."""
    p = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "--show-files", *paths], cwd=ROOT,
                       capture_output=True, text=True, check=False)
    assert p.returncode == 0, p.stderr
    return {Path(line).resolve().relative_to(ROOT).as_posix() for line in p.stdout.splitlines() if line.strip()}


def test_contributing_quotes_the_locks_and_versions_as_their_sources_hold_them():
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    section = text.split("### Code locks", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| ") and not line.startswith(("| Lock ", "| ---"))]
    assert len(rows) == 4 and "Four records hold the sha256 of code" in section
    for f in sorted(cma_v2_locked() | exploratory_locked()):
        assert f"`{f}`" in section, f
    assert f"`{FIXTURES}/harbor_fx01/`" in section
    for f in json.loads(SELECTION.read_text(encoding="utf-8"))["code_revision"]["selection_files_sha256"]:
        assert f"`{f}`" in section or f"`{Path(f).name}`" in section, f
    for source in ("src/tracecontract/sandbox/docker_runner.py", HARNESS_FILE):
        version = re.search(r'^HARNESS_VERSION = "([^"]+)"$', (ROOT / source).read_text(encoding="utf-8"), re.M)
        assert f"(`{version.group(1)}`" in section, source
    frozen_check = (ROOT / "scripts" / "verify_frozen_inputs.py").read_text(encoding="utf-8")
    for name in ("FROZEN_REV", "RELEASE_REV"):
        rev = re.search(rf'^{name} = "([^"]+)"$', frozen_check, re.M).group(1)
        assert f"commit `{rev}`" in text, name


@pytest.mark.skipif(importlib.util.find_spec("ruff") is None, reason="ruff is not installed (the dev extra pins it)")
def test_ruff_itself_lints_none_of_the_locked_files():
    files = {f for fs in locked().values() for f in fs}
    linted = _linted("src", "tests", "scripts", "paper")
    assert HARNESS_FILE in linted and "scripts/build_training_selection.py" in linted
    assert sorted(linted & files) == []
    assert _linted(*sorted(f for f in files if f.endswith(".py"))) == set()  # named one by one: force-exclude
