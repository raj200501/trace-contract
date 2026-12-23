"""scripts/check_exploratory_reanalysis.py: the post hoc, exploratory re-analysis regenerates byte for byte into a
temporary directory, and no tracked file is written.

The committed records are read, never written: the tampered versions are copies in a temporary directory. The
simulation (about 70 seconds) is not run here; ``--no-simulation`` reads the committed planning_simulation.json, as
the script's own ``--no-simulation`` does. scripts/check_all.py runs the full check.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_exploratory_reanalysis",
                                              ROOT / "scripts" / "check_exploratory_reanalysis.py")
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)

COMMITTED = ROOT / "results" / "analyses" / "pilot-v0.3.3-exploratory"
TABLES = ROOT / "paper" / "generated" / "exploratory"
LEDGER = ROOT / "paper" / "evidence_ledger_exploratory.md"


def _hashes() -> dict[str, str]:
    files = [*sorted(COMMITTED.iterdir()), *sorted(TABLES.iterdir()), LEDGER]
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


@pytest.fixture
def copies(tmp_path) -> dict[str, Path]:
    """Copies of the committed analysis directory, tables and ledger, to tamper with."""
    committed, tables = tmp_path / "committed", tmp_path / "tables"
    shutil.copytree(COMMITTED, committed)
    shutil.copytree(TABLES, tables)
    ledger = tmp_path / LEDGER.name
    shutil.copy2(LEDGER, ledger)
    return {"committed": committed, "tables": tables, "ledger": ledger}


def _check(copies: dict[str, Path]) -> int:
    return chk.check_exploratory(simulate=False, **copies)


def test_the_committed_records_regenerate_and_no_tracked_file_is_written(capsys):
    before = _hashes()
    assert chk.check_exploratory(simulate=False) == 0
    out = capsys.readouterr().out
    assert "OK: the exploratory re-analysis regenerates byte for byte: analysis.json (apart from the git revision it " \
           "records), analysis.md, the 13 tables in exploratory/, evidence_ledger_exploratory.md" in out
    assert "not simulated (--no-simulation)" in out
    assert _hashes() == before


def test_the_script_is_unchanged_since_its_recorded_analysis():
    """The reason the check is a separate script: analysis.json records the sha256 of the re-analysis script."""
    recorded = json.loads((COMMITTED / "analysis.json").read_text())["meta"]["inputs_sha256"]
    assert recorded["scripts/exploratory_reanalysis.py"] == \
        hashlib.sha256((ROOT / "scripts" / "exploratory_reanalysis.py").read_bytes()).hexdigest()


def test_untampered_copies_pass_and_a_changed_git_revision_is_not_a_difference(copies):
    assert _check(copies) == 0
    path = copies["committed"] / "analysis.json"
    text = path.read_text()
    old = json.loads(text)["meta"]["git_revision"]
    path.write_text(text.replace(f'"git_revision": "{old}"', '"git_revision": "0000000"'))
    assert _check(copies) == 0


@pytest.mark.parametrize("tamper, expected", [
    (lambda c: (c["committed"] / "analysis.md").write_text(
        (c["committed"] / "analysis.md").read_text(encoding="utf-8") + "x\n", encoding="utf-8"),
     "analysis.md does not regenerate byte for byte"),
    (lambda c: (c["committed"] / "analysis.json").write_text(
        (c["committed"] / "analysis.json").read_text().replace('"n_heldout": 32', '"n_heldout": 33', 1)),
     "analysis.json does not regenerate byte for byte"),
    (lambda c: (c["tables"] / "extra.tex").write_text("% a table that the script does not write\n"),
     "tables/extra.tex: committed, but not written by the regeneration"),
    (lambda c: next(iter(sorted(c["tables"].glob("*.tex")))).unlink(),
     "written by the regeneration, but not committed"),
    (lambda c: c["ledger"].write_text(c["ledger"].read_text().replace("- [", "- (", 1)),
     "evidence_ledger_exploratory.md does not regenerate byte for byte"),
])
def test_a_tampered_copy_fails_and_names_the_file(copies, capsys, tamper, expected):
    tamper(copies)
    assert _check(copies) == 1
    out = capsys.readouterr().out
    assert expected in out and "FAIL: 1 difference(s)" in out


def test_a_changed_table_shows_the_first_lines_of_its_difference(copies, capsys):
    table = sorted(copies["tables"].glob("*.tex"))[0]
    table.write_text(table.read_text() + "% an added line\n")
    assert _check(copies) == 1
    out = capsys.readouterr().out
    assert f"tables/{table.name} does not regenerate byte for byte" in out
    assert "    +++ regenerated" in out and "    -% an added line" in out


def test_the_recorded_python_version_is_the_only_field_left_out_of_the_simulation(tmp_path):
    new, old = tmp_path / "new.json", tmp_path / "old.json"
    new.write_text('{"python": "3.13.14", "seed": 1}\n')
    old.write_text('{"python": "3.13.18", "seed": 1}\n')
    assert chk._differences("planning_simulation.json", new, old, chk._PYTHON) == []
    old.write_text('{"python": "3.13.18", "seed": 2}\n')
    assert chk._differences("planning_simulation.json", new, old, chk._PYTHON)[0] == \
        "planning_simulation.json does not regenerate byte for byte"
    old.write_text('{"seed": 1}\n')
    assert "is not found exactly once" in chk._differences("planning_simulation.json", new, old, chk._PYTHON)[0]


def test_out_keeps_the_regeneration_in_a_new_directory_and_refuses_a_used_one(tmp_path, capsys):
    out = tmp_path / "regenerated"
    assert chk.main(["--no-simulation", "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["analysis.json", "analysis.md", "evidence_ledger_exploratory.md",
                                                       "tables"]
    assert len(list((out / "tables").glob("*.tex"))) == 13
    assert f"wrote the regeneration to {out}" in capsys.readouterr().out
    before = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    with pytest.raises(SystemExit) as exc:
        chk.main(["--no-simulation", "--out", str(out)])
    assert exc.value.code == 2 and "not a new or empty directory" in capsys.readouterr().err
    assert {p: p.read_bytes() for p in out.rglob("*") if p.is_file()} == before
