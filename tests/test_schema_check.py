"""``tracecontract schema-check`` (decision log D88): a contract mapping file (``contracts/mapping_<variant>.json``,
``mapping2_<variant>.json``) is checked as a mapping, in the format ``analysis.contract_coverage`` reads, and not as a
contract; every other tracked record of the controlled tasks still validates against its schema. A stratum manifest
(``strata/<name>.json``) is checked as a ``StratumManifest`` of its task and name, and a triage sidecar
(``triage.json``) as its task's ``TriageProposal``, also when given by a bare name in its own directory. Offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracecontract.cli import main

REPO = Path(__file__).resolve().parents[1]
TASKS = sorted(p for p in (REPO / "tasks").glob("CS-0*") if (p / "task.json").is_file())


def _run(files: list[Path], capsys) -> tuple[int, list[str]]:
    with pytest.raises(SystemExit) as exc:
        main(["schema-check", *map(str, files)])
    return exc.value.code, capsys.readouterr().out.splitlines()


def test_every_record_of_the_controlled_tasks_passes(capsys):
    files = [f for t in TASKS for f in sorted(t.glob("*.json")) + sorted(t.glob("contracts/*.json"))
             + sorted(t.glob("candidates/*.json")) + sorted(t.glob("strata/*.json"))
             + sorted(t.glob("strata/*/candidates/*.json")) + sorted(t.glob("verifiers/*/spec.json"))]
    code, lines = _run(files, capsys)
    assert code == 0, [line for line in lines if line.startswith("FAIL")]
    assert len(lines) == len(files)
    mappings = [line for line in lines if line.endswith("(contract mapping)")]
    assert len(mappings) == sum(len(list(t.glob("contracts/mapping*.json"))) for t in TASKS) == 4 * len(TASKS)
    assert sum(line.endswith("(StratumManifest)") for line in lines) == sum(len(list(t.glob("strata/*.json")))
                                                                            for t in TASKS) == len(TASKS)
    assert sum(line.endswith("(TriageProposal)") for line in lines) == len(TASKS)
    assert sum(line.endswith("(TaskContract)") for line in lines) == 3 * len(TASKS)
    assert sum(line.endswith("(VerifierSpec)") for line in lines) >= 8 * len(TASKS)
    assert sum(line.endswith("(Candidate)") for line in lines) > 20 * len(TASKS)


def _mapping(tmp_path: Path, **change) -> Path:
    raw = json.loads((TASKS[0] / "contracts" / "mapping_full_session.json").read_text(encoding="utf-8"))
    raw.update(change)
    p = tmp_path / "contracts" / "mapping_full_session.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(raw), encoding="utf-8")
    return p


@pytest.mark.parametrize(("change", "message"), [
    ({"mapper": None}, "a mapping needs a mapper"),
    ({"mapper_kind": "unknown"}, "mapper_kind of human or model"),
    ({"map": {"R-1": "R-ref"}}, "map must map each requirement id"),
    ({"contradicts": {"R-1": [1]}}, "contradicts must map each requirement id"),
    ({"map": ["R-1"]}, "map must map each requirement id"),
])
def test_a_malformed_mapping_fails(tmp_path, capsys, change, message):
    code, lines = _run([_mapping(tmp_path, **change)], capsys)
    assert code == 1
    assert lines[0].startswith("FAIL") and message in lines[0]


def test_a_mapping_in_the_recorded_format_passes(tmp_path, capsys):
    code, lines = _run([_mapping(tmp_path)], capsys)
    assert code == 0 and lines[0].endswith("(contract mapping)")


def test_a_contract_is_still_checked_as_a_contract(tmp_path, capsys):
    raw = json.loads((TASKS[0] / "contracts" / "reference.json").read_text(encoding="utf-8"))
    del raw["requirements"]
    p = tmp_path / "contracts" / "reference.json"
    p.parent.mkdir()
    p.write_text(json.dumps(raw), encoding="utf-8")
    code, lines = _run([p], capsys)
    assert code == 1 and lines[0].startswith("FAIL")


def test_a_mapping_that_is_not_json_fails(tmp_path, capsys):
    p = tmp_path / "contracts" / "mapping_initial_only.json"
    p.parent.mkdir()
    p.write_text('{"mapper": ', encoding="utf-8")
    code, lines = _run([p], capsys)
    assert code == 1 and lines[0].startswith("FAIL")


def _copy(tmp_path: Path, rel: str, change=None) -> Path:
    """A copy of the first task's ``rel`` at the same place under ``tmp_path/<task id>``, changed by ``change(raw)``."""
    raw = json.loads((TASKS[0] / rel).read_text(encoding="utf-8"))
    if change is not None:
        change(raw)
    p = tmp_path / TASKS[0].name / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(raw), encoding="utf-8")
    return p


def test_a_stratum_manifest_and_a_triage_sidecar_are_checked_not_skipped(tmp_path, capsys):
    code, lines = _run([_copy(tmp_path, "strata/fresh-v1.json"), _copy(tmp_path, "triage.json")], capsys)
    assert code == 0 and [line.rsplit(" ", 1)[-1] for line in lines] == ["(StratumManifest)", "(TriageProposal)"]
    bad = [_copy(tmp_path / "unknown-key", "strata/fresh-v1.json", lambda r: r.update(extra=1)),
           _copy(tmp_path / "other-task", "triage.json", lambda r: r.update(task_id="CS-02")),
           _copy(tmp_path / "renamed", "strata/fresh-v1.json", lambda r: r.update(stratum="fresh-v2"))]
    code, lines = _run(bad, capsys)
    assert code == 1 and len(lines) == 3 and all(line.startswith("FAIL") for line in lines)
    assert "extra: Extra inputs are not permitted" in lines[0] and "the sidecar names task 'CS-02'" in lines[1]
    assert "describes stratum 'fresh-v2'" in lines[2]


@pytest.mark.parametrize(("rel", "kind"), [("triage.json", "TriageProposal"), ("strata/fresh-v1.json", "StratumManifest")])
def test_a_bare_name_given_in_its_own_directory_is_checked(monkeypatch, capsys, rel, kind):
    path = TASKS[0] / rel
    monkeypatch.chdir(path.parent)  # the path as given has no parent directory to name its kind or its task
    code, lines = _run([Path(path.name)], capsys)
    assert code == 0 and lines == [f"OK   {path.name} ({kind})"]
