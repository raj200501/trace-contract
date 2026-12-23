"""scripts/cma_v2_extension.py regenerate --check: every sha256 that the CMA-v2 manifest.json and prereg_lock.json
record matches the file it names, the locked scripts and test included (:func:`recorded_hash_problems`).

Offline. The committed records are read, never written: the tampered versions are copies of
results/analyses/mutation-audit-v2/ and of the three locked files in a temporary repository layout.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

R = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("cma_v2_extension_hashes", R / "scripts" / "cma_v2_extension.py")
ext = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ext
_spec.loader.exec_module(ext)

PUBLISHED = R / ext.PUBLISHED
LOCKED = ("scripts/mutation_audit_analysis.py", "scripts/mutation_probe.py", "tests/test_mutation_probe.py")


def _n_recorded() -> int:
    """The hashes the two records hold for files, counted from the records themselves."""
    m = json.loads((PUBLISHED / "manifest.json").read_text())
    lock = json.loads((PUBLISHED / "prereg_lock.json").read_text())
    # files, both code maps, the plan, the check map, the population index (file and field), two per task
    return len(m["files"]) + len(m["code_sha256"]) + len(lock["code_sha256"]) + 4 + 2 * len(lock["tasks"])


@pytest.fixture
def repo(tmp_path) -> Path:
    """A copy of the published directory and of the locked scripts and test, in the repository's layout."""
    shutil.copytree(PUBLISHED, tmp_path / ext.PUBLISHED)
    for rel in LOCKED:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(R / rel, tmp_path / rel)
    return tmp_path


def test_the_committed_records_match_every_file_they_hash():
    m = json.loads((PUBLISHED / "manifest.json").read_text())
    assert sorted(m["code_sha256"]) == sorted(json.loads((PUBLISHED / "prereg_lock.json").read_text())["code_sha256"]) \
        == list(LOCKED)
    n, bad = ext.recorded_hash_problems(PUBLISHED)
    assert bad == [] and n == _n_recorded() == 77


def test_a_copy_matches_until_a_hashed_file_changes(repo):
    pub = repo / ext.PUBLISHED
    assert ext.recorded_hash_problems(pub, repo) == (77, [])
    with (pub / "CS-01" / "results_r1.jsonl").open("a") as f:
        f.write("\n")
    with (repo / "scripts" / "mutation_probe.py").open("a") as f:
        f.write("\n")
    n, bad = ext.recorded_hash_problems(pub, repo)
    assert n == 77 and len(bad) == 4
    assert bad[0].startswith(f"{ext.PUBLISHED}/CS-01/results_r1.jsonl: ") and "bytes, manifest.json records" in bad[0]
    assert any(b.startswith(f"{ext.PUBLISHED}/CS-01/results_r1.jsonl: sha256 ") and "manifest.json files" in b for b in bad)
    assert sum(b.startswith("scripts/mutation_probe.py: sha256 ") for b in bad) == 2  # the manifest's and the lock's
    assert any("prereg_lock.json code_sha256" in b for b in bad)


def test_a_missing_file_and_a_changed_lock_field_are_named(repo):
    pub = repo / ext.PUBLISHED
    (pub / "CS-02" / "rn_spec.json").unlink()
    index = json.loads((pub / "population" / "index.json").read_text())
    index["sha256"] = "0" * 64
    (pub / "population" / "index.json").write_text(json.dumps(index))
    _, bad = ext.recorded_hash_problems(pub, repo)
    assert f"{ext.PUBLISHED}/CS-02/rn_spec.json: missing; prereg_lock.json tasks.CS-02.rn_spec_sha256 records its sha256" in bad
    assert "population/index.json: its sha256 field differs from the lock's population_index_sha256" in bad
    assert any(b.startswith(f"{ext.PUBLISHED}/population/index.json: sha256 ") for b in bad)


def test_the_check_fails_on_a_tampered_copy_and_says_so(repo, monkeypatch, capsys):
    monkeypatch.setattr(ext, "REPO", repo)
    pub = repo / ext.PUBLISHED
    assert ext.check_recorded_hashes(pub) == 0
    assert "OK: the 77 sha256 values that manifest.json and prereg_lock.json record match the files" in \
        capsys.readouterr().out
    (repo / "tests" / "test_mutation_probe.py").write_text("# edited\n")
    assert ext.check_recorded_hashes(pub) == 1
    assert "2 recorded hash problem(s)" in capsys.readouterr().out
