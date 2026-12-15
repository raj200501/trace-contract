"""``tracecontract schema-check`` (decision log D88): a contract mapping file (``contracts/mapping_<variant>.json``,
``mapping2_<variant>.json``) is checked as a mapping, in the format ``analysis.contract_coverage`` reads, and not as a
contract; every other tracked record of the controlled tasks still validates against its schema. Offline."""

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
             + sorted(t.glob("candidates/*.json")) + sorted(t.glob("strata/*/candidates/*.json"))
             + sorted(t.glob("verifiers/*/spec.json"))]
    code, lines = _run(files, capsys)
    assert code == 0, [line for line in lines if line.startswith("FAIL")]
    assert len(lines) == len(files)
    mappings = [line for line in lines if line.endswith("(contract mapping)")]
    assert len(mappings) == sum(len(list(t.glob("contracts/mapping*.json"))) for t in TASKS) == 4 * len(TASKS)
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
