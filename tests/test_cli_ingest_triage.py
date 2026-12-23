"""``tracecontract ingest`` and ``tracecontract triage``, with and without ``--task``.

The controlled sessions' corrections were delivered as harness messages, so a plain parse reads them as
``system_injected`` and triage finds no correction. With ``--task tasks/<id>`` both commands read the task's registered
scripted turns as user prompts, as ``scripts/triage_controlled.py`` does, and triage then proposes the correction event
that the task's ``triage.json`` sidecar records. Without ``--task`` they say why nothing was found. The transcripts are
the committed controlled ones and the synthetic fixture; they test code behaviour only, not research claims.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tracecontract import cli
from tracecontract.schemas import ProvenanceRecord, Session, TaskManifest
from tracecontract.store import load

R = Path(__file__).resolve().parents[1]
TASKS = ("CS-01", "CS-02", "CS-03", "CS-04")
FIXTURE = R / "tests" / "fixtures" / "claude_code_session.jsonl"
PLAIN_INGEST_KEYS = {"session_id", "events", "kinds", "trace_sha256", "user_prompts"}
PLAIN_TRIAGE_KEYS = {"session_id", "correction_proposals", "note"}


def _transcript(tid: str) -> str:
    return str(R / "data" / "controlled" / "transcripts" / f"{tid}.jsonl")


def _run(capsys, argv: list[str]) -> tuple[int | str, object]:
    """``(exit code, printed JSON)``: 0 when the command returns; a refusal's message string is its code."""
    try:
        cli.main(argv)
        code: int | str = 0
    except SystemExit as exc:
        code = 0 if exc.code is None else exc.code
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


@pytest.mark.parametrize("tid", TASKS)
def test_triage_with_task_proposes_the_correction_that_the_sidecar_records(capsys, tid):
    sidecar = json.loads((R / "tasks" / tid / "triage.json").read_text(encoding="utf-8"))
    m = load(R / "tasks" / tid / "task.json", TaskManifest)
    code, out = _run(capsys, ["triage", _transcript(tid), "--task", str(R / "tasks" / tid)])
    assert code == 0
    assert [p[0] for p in out["correction_proposals"]] == sidecar["triage"]["correction_event_ids"]
    n = len([t for t in m.scripted_turns if t.strip()])
    assert n == 2
    assert out["task"] == {"task_id": tid, "scripted_turns_registered": n, "scripted_turns_found": n,
                           "transcript_matches_task": True}
    assert "warnings" not in out
    assert set(out) == PLAIN_TRIAGE_KEYS | {"task"}


def test_triage_of_cs04_with_task_lists_l000107(capsys):
    """The command of the guide (docs/your_own_sessions.md) and of the brief, as written there."""
    code, out = _run(capsys, ["triage", _transcript("CS-04"), "--population", "controlled", "--task", str(R / "tasks/CS-04")])
    assert code == 0
    assert out["correction_proposals"] == [["CS-04-session/L000107.00", ["keep", "rather than"]]]


@pytest.mark.parametrize("tid", TASKS)
def test_triage_without_task_says_why_it_found_nothing(capsys, tid):
    code, out = _run(capsys, ["triage", _transcript(tid), "--population", "controlled"])
    assert code == 0
    assert out["correction_proposals"] == []
    assert "task" not in out
    (warning,) = out["warnings"]
    assert warning.startswith("no correction proposal: corrections are looked for in the user prompts after the first; ")
    assert "read as harness text (system_injected)" in warning and "pass --task tasks/<id>" in warning


def test_ingest_with_task_reads_the_correction_as_a_user_prompt(capsys, tmp_path):
    sidecar = json.loads((R / "tasks/CS-04/triage.json").read_text(encoding="utf-8"))
    out_file = tmp_path / "session.json"
    code, out = _run(capsys, ["ingest", _transcript("CS-04"), "--task", str(R / "tasks/CS-04"), "--out", str(out_file)])
    assert code == 0
    assert out["kinds"]["user_prompt"] == 2 and out["kinds"]["system_injected"] == 1
    assert out["user_prompts"] == ["CS-04-session/L000001.00", "CS-04-session/L000107.00"]
    assert out["trace_sha256"] == sidecar["inputs"]["transcript_sha256"]
    prov = load(R / "tasks/CS-04/provenance.json", ProvenanceRecord)
    assert out["trace_sha256"] == prov.trace_sha256
    assert out["task"]["transcript_matches_task"] is True and "warnings" not in out
    s = load(out_file, Session)
    assert s.population.value == "controlled"  # the task's population, since --population was not given
    assert [e.event_id for e in s.user_prompts()] == out["user_prompts"]


def test_ingest_without_task_warns_when_only_one_user_prompt_is_left(capsys):
    code, out = _run(capsys, ["ingest", _transcript("CS-04"), "--population", "controlled"])
    assert code == 0
    assert out["kinds"]["user_prompt"] == 1 and out["kinds"]["system_injected"] == 2
    assert out["user_prompts"] == ["CS-04-session/L000001.00"]
    (warning,) = out["warnings"]
    assert warning.startswith("the transcript has 1 user prompt; 2 user-role entries were read as harness text")
    assert set(out) == PLAIN_INGEST_KEYS | {"warnings"}


def test_a_transcript_that_is_not_the_tasks_session_is_flagged(capsys):
    code, out = _run(capsys, ["triage", _transcript("CS-04"), "--task", str(R / "tasks/CS-01")])
    assert code == 0
    assert out["correction_proposals"] == []
    assert out["task"] == {"task_id": "CS-01", "scripted_turns_registered": 2, "scripted_turns_found": 0,
                           "transcript_matches_task": False}
    assert out["warnings"] == [
        "the transcript is not the session that CS-01 records: its sha256 differs from the trace sha256 of the task's "
        "provenance record (provenance.json)",
        "2 of the 2 scripted turns that CS-01 registers are not in the transcript's user turns",
    ]


def test_a_task_without_a_provenance_record_compares_nothing(capsys, tmp_path):
    task = tmp_path / "CS-04"
    task.mkdir()
    shutil.copyfile(R / "tasks/CS-04/task.json", task / "task.json")  # no provenance.json beside it
    code, out = _run(capsys, ["triage", _transcript("CS-04"), "--task", str(task)])
    assert code == 0
    assert out["task"]["transcript_matches_task"] is None
    assert [p[0] for p in out["correction_proposals"]] == ["CS-04-session/L000107.00"]
    assert "warnings" not in out


def test_the_fixture_needs_no_task_and_its_output_is_unchanged(capsys):
    code, out = _run(capsys, ["ingest", str(FIXTURE)])
    assert code == 0
    assert set(out) == PLAIN_INGEST_KEYS  # two system_injected entries, but two user prompts: no warning
    assert out["kinds"]["system_injected"] == 2 and out["user_prompts"] == ["fixture-0001/L000002.00",
                                                                            "fixture-0001/L000010.00"]
    code, out = _run(capsys, ["triage", str(FIXTURE)])
    assert code == 0
    assert set(out) == PLAIN_TRIAGE_KEYS
    assert out["correction_proposals"] == [["fixture-0001/L000010.00", ["actually", "don't", "keep", "must"]]]


def test_population_is_the_tasks_unless_given(capsys, tmp_path):
    def population(*extra: str) -> str:
        out_file = tmp_path / "s.json"
        code, _ = _run(capsys, ["ingest", _transcript("CS-04"), "--out", str(out_file), *extra])
        assert code == 0
        return load(out_file, Session).population.value

    assert population() == "fixture"
    assert population("--task", str(R / "tasks/CS-04")) == "controlled"
    assert population("--task", str(R / "tasks/CS-04"), "--population", "fixture") == "fixture"
    assert population("--population", "natural") == "natural"


def test_task_directory_without_task_json_is_refused(capsys, tmp_path):
    for command in ("ingest", "triage"):
        code, out = _run(capsys, [command, _transcript("CS-04"), "--task", str(tmp_path)])
        assert isinstance(code, str) and code.startswith(f"{command} refused: --task {tmp_path}: no task.json in that "
                                                         "directory")
        assert out is None
    out_file = tmp_path / "never.json"
    code, _ = _run(capsys, ["ingest", _transcript("CS-04"), "--task", str(R / "tasks"), "--out", str(out_file)])
    assert isinstance(code, str) and not out_file.exists()


def test_unknown_population_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["triage", str(FIXTURE), "--population", "everyone"])
    assert exc.value.code == 2
    assert "invalid choice: 'everyone'" in capsys.readouterr().err
