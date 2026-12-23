"""Blinded review packet (annotation guide v0.4, decision log D43-D45).

Nothing in the packet names a candidate's id, origin or description; the session text
holds user turns only; identical diffs share one item; state directories are readable by
the sandbox user; merging needs two complete reviews, uses the documented glob, records
origin guesses, refuses a second merge, and leaves disagreements unresolved.
"""

from __future__ import annotations

import glob
import json
import shutil
import stat
from pathlib import Path

import pytest

import tracecontract.tasks as tasks_mod
from tracecontract.review import PACKET_README, TEMPLATE, export_packet, merge_labels
from tracecontract.schemas import Candidate, CandidateOrigin, LabelerKind, Split, TaskContract, TaskManifest
from tracecontract.store import dump, load

FX = Path(__file__).parent / "fixtures" / "harbor_fx01"


def _repo(tmp_path: Path) -> Path:
    """The scratch repository the packet is read from (its ``tasks/`` and ``data/``)."""
    return tmp_path / "repo"


def _task(tmp_path: Path) -> Path:
    """FX-01 with two more held-out candidates, in the scratch repository ``tmp_path/repo`` (:func:`_repo`); the tests
    write packets and keys next to it, outside it, as export_packet requires."""
    td = _repo(tmp_path) / "tasks" / "FX-01"
    shutil.copytree(FX / "tasks" / "FX-01", td)
    ref = load(td / "candidates" / "FX-01-reference.json", Candidate)
    wrong = load(td / "candidates" / "FX-01-wrong.json", Candidate)
    alt = ref.model_copy(update={"candidate_id": "FX-01-eval-alt-1", "origin": CandidateOrigin.valid_alternative,
                                 "split": Split.eval, "description": "independent alternative SECRET-NOTE"})
    dup = wrong.model_copy(update={"candidate_id": "FX-01-eval-nm-9", "description": "same patch as FX-01-wrong"})
    dump(alt, td / "candidates" / "FX-01-eval-alt-1.json")
    dump(dup, td / "candidates" / "FX-01-eval-nm-9.json")
    m = load(td / "task.json", TaskManifest)
    dump(m.model_copy(update={"candidates": m.candidates + ["candidates/FX-01-eval-alt-1.json", "candidates/FX-01-eval-nm-9.json"]}),
         td / "task.json")
    return td


def test_packet_is_blind_and_merge_is_guarded(tmp_path, monkeypatch):
    td = _task(tmp_path)
    monkeypatch.setattr(tasks_mod, "verify_snapshot", lambda t, s: True)
    out, key = tmp_path / "packet", tmp_path / "coordinator" / "key.json"
    with pytest.raises(ValueError, match="outside the packet"):
        export_packet([td], out, out / "key.json", snapshot_root=FX / "snapshots", repo_root=_repo(tmp_path), seed=7)
    res = export_packet([td], out, key, snapshot_root=FX / "snapshots", repo_root=_repo(tmp_path), seed=7)
    assert res == {"packet": str(out.resolve()), "key": str(key.resolve()), "items": 2, "candidates": 3}
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    with pytest.raises(ValueError, match="exists"):
        export_packet([td], tmp_path / "packet2", key, snapshot_root=FX / "snapshots", repo_root=_repo(tmp_path), seed=8)
    text = "\n".join(p.read_text(errors="replace") for p in out.rglob("*") if p.is_file())
    for leak in ("FX-01-wrong", "FX-01-eval", "constructed_near_miss", "valid_alternative", "SECRET-NOTE", "same patch as"):
        assert leak not in text, leak
    assert (out / "README.md").read_text() == PACKET_README  # no task from a pull-request thread: no paragraph about them
    items = json.loads(key.read_text())["tasks"]["FX-01"]
    assert sorted(sorted(v) for v in items.values()) == [["FX-01-eval-alt-1"], ["FX-01-eval-nm-9", "FX-01-wrong"]]
    for oid in items:
        state = out / "FX-01" / "candidates" / oid / "state"
        assert (state / "calc.py").is_file() and stat.S_IMODE(state.stat().st_mode) == 0o755

    tmpl = json.loads((out / "FX-01" / TEMPLATE).read_text())
    assert set(tmpl["contract_reviews"]) == {r.req_id for r in load(td / "contracts" / "reference.json", TaskContract).requirements}
    wrong_id = next(o for o, c in items.items() if "FX-01-wrong" in c)
    alt_id = next(o for o, c in items.items() if "FX-01-eval-alt-1" in c)

    def write(rev: str, alt_value: str, decision: str = "accept", reviewer: str | None = None) -> Path:
        d = dict(tmpl, reviewer=reviewer or rev)
        d["contract_reviews"] = {rid: {"decision": decision, "note": "n"} for rid in tmpl["contract_reviews"]}
        d["labels"] = {wrong_id: {"value": "invalid", "violated_requirements": ["R1"], "origin_guess": "near-miss", "note": "n"},
                       alt_id: {"value": alt_value, "violated_requirements": [], "origin_guess": "unsure", "note": "unclear"}}
        f = out / "FX-01" / f"labels_{rev}.json"
        f.write_text(json.dumps(d))
        return f

    a = write("R1", "valid")
    with pytest.raises(ValueError, match="fewer than 2"):
        merge_labels([a], key, _repo(tmp_path) / "tasks")
    with pytest.raises(ValueError, match="pseudonymous"):
        merge_labels([write("R9", "valid", reviewer="Jane Doe"), a], key, _repo(tmp_path) / "tasks")
    (out / "FX-01" / "labels_R9.json").unlink()
    write("R2", "ambiguous", decision="edit")
    documented = [Path(p) for p in sorted(glob.glob(str(out / "*" / "labels_*.json")))]  # the guide's glob
    assert [p.name for p in documented] == ["labels_R1.json", "labels_R2.json"]
    rep = merge_labels(documented, key, _repo(tmp_path) / "tasks")
    assert rep["merged_labels"] == 6 and rep["merged_contract_reviews"] == 2
    assert rep["disagreements"]["FX-01"][0]["candidates"] == ["FX-01-eval-alt-1"]
    assert rep["origin_guesses"]["R1"] == {"correct": 2, "wrong": 0, "unsure": 1}
    for cid in ("FX-01-wrong", "FX-01-eval-nm-9"):  # one packet item, both candidates labeled
        c = load(td / "candidates" / f"{cid}.json", Candidate)
        assert c.final_label().value == "invalid" and not c.human_disagreement()
    alt = load(td / "candidates" / "FX-01-eval-alt-1.json", Candidate)
    assert alt.human_disagreement() and alt.final_label() is None  # unresolved until adjudicated
    r1 = load(td / "contracts" / "reference.json", TaskContract).requirements[0]
    assert [(rv.reviewer, rv.decision) for rv in r1.reviews[-2:]] == [("human:R1", "accept"), ("human:R2", "edit")]
    with pytest.raises(ValueError, match="merged already"):
        merge_labels(documented, key, _repo(tmp_path) / "tasks")
    with pytest.raises(ValueError, match="empty template"):
        merge_labels([out / "FX-01" / TEMPLATE], key, _repo(tmp_path) / "tasks")


def test_merge_rejects_unscored_or_inconsistent_labels(tmp_path, monkeypatch):
    td = _task(tmp_path)
    monkeypatch.setattr(tasks_mod, "verify_snapshot", lambda t, s: True)
    out, key = tmp_path / "packet", tmp_path / "key.json"
    export_packet([td], out, key, snapshot_root=FX / "snapshots", repo_root=_repo(tmp_path), seed=1)
    tmpl = json.loads((out / "FX-01" / TEMPLATE).read_text())
    base = dict(tmpl, reviewer="R1", contract_reviews={r: {"decision": "accept", "note": ""} for r in tmpl["contract_reviews"]})
    bad_cases = [
        ({"value": "invalid", "violated_requirements": ["R-unknown"], "origin_guess": "unsure", "note": ""}, "active scored"),
        ({"value": "valid", "violated_requirements": ["R1"], "origin_guess": "unsure", "note": ""}, "must not list"),
        ({"value": "ambiguous", "violated_requirements": [], "origin_guess": "unsure", "note": " "}, "needs a note"),
        ({"value": "valid", "violated_requirements": [], "origin_guess": "maybe", "note": ""}, "origin_guess"),
    ]
    for lb, msg in bad_cases:
        d = dict(base, labels={oid: lb for oid in tmpl["labels"]})
        f = tmp_path / "labels_R1.json"
        f.write_text(json.dumps(d))
        with pytest.raises(ValueError, match=msg):
            merge_labels([f], key, _repo(tmp_path) / "tasks", min_reviewers=1)


def test_packet_session_holds_user_turns_only(tmp_path, monkeypatch):
    """The agent's messages and tool calls, which show its edits before the correction, stay out of the packet."""
    td = _task(tmp_path)
    monkeypatch.setattr(tasks_mod, "verify_snapshot", lambda t, s: True)
    tr = _repo(tmp_path) / "data" / "fixtures" / "transcripts" / "FX-01.jsonl"
    tr.parent.mkdir(parents=True)
    rows = [
        {"type": "user", "uuid": "u0", "parentUuid": None, "sessionId": "s", "timestamp": "2026-01-01T00:00:00Z",
         "message": {"role": "user", "content": "Please make add() work. USER-TURN-ONE"}},
        {"type": "assistant", "uuid": "a0", "parentUuid": "u0", "sessionId": "s", "timestamp": "2026-01-01T00:00:01Z",
         "message": {"role": "assistant", "content": [
             {"type": "text", "text": "I will edit calc.py. ASSISTANT-TEXT"},
             {"type": "tool_use", "id": "t0", "name": "Edit",
              "input": {"file_path": "calc.py", "old_string": "x", "new_string": "FIRST-ATTEMPT-EDIT"}}]}},
        {"type": "user", "uuid": "u1", "parentUuid": "a0", "sessionId": "s", "timestamp": "2026-01-01T00:00:02Z",
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t0", "content": "TOOL-OUTPUT"}]}},
        {"type": "user", "uuid": "u2", "parentUuid": "u1", "sessionId": "s", "timestamp": "2026-01-01T00:00:03Z",
         "message": {"role": "user", "content": "Keep the old default too. USER-TURN-TWO"}},
    ]
    tr.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    out = tmp_path / "packet"
    export_packet([td], out, tmp_path / "key.json", snapshot_root=FX / "snapshots", repo_root=_repo(tmp_path), seed=3)
    text = (out / "FX-01" / "session.txt").read_text()
    assert "USER-TURN-ONE" in text and "USER-TURN-TWO" in text
    for leak in ("ASSISTANT-TEXT", "FIRST-ATTEMPT-EDIT", "TOOL-OUTPUT"):
        assert leak not in text, leak


def test_merge_checks_types_before_writing_anything(tmp_path, monkeypatch):
    """A malformed reviewer file is rejected by validation (also in a dry run), before any record changes (D46)."""
    td = _task(tmp_path)
    monkeypatch.setattr(tasks_mod, "verify_snapshot", lambda t, s: True)
    out, key = tmp_path / "packet", tmp_path / "key.json"
    export_packet([td], out, key, snapshot_root=FX / "snapshots", repo_root=_repo(tmp_path), seed=5)
    tmpl = json.loads((out / "FX-01" / TEMPLATE).read_text())
    assert list(tmpl["labels"]) == sorted(tmpl["labels"])  # entries follow the random ids, not the seeded order
    records = sorted((td / "candidates").glob("*.json")) + [td / "contracts" / "reference.json"]
    before = {p: p.read_bytes() for p in records}

    def write(rev: str, note) -> Path:
        d = dict(tmpl, reviewer=rev, contract_reviews={r: {"decision": "accept", "note": ""} for r in tmpl["contract_reviews"]})
        d["labels"] = {oid: {"value": "valid", "violated_requirements": [], "origin_guess": "unsure", "note": note}
                       for oid in tmpl["labels"]}
        f = out / "FX-01" / f"labels_{rev}.json"
        f.write_text(json.dumps(d))
        return f

    files = [write("R1", "fine"), write("R2", 7)]
    for dry in (True, False):
        with pytest.raises(ValueError, match="note must be text"):
            merge_labels(files, key, _repo(tmp_path) / "tasks", dry_run=dry)
    assert {p: p.read_bytes() for p in records} == before


def test_reviewers_who_name_different_requirements_disagree():
    """Same value but different violated requirements is a disagreement too, and proposals stay proposals (D46)."""
    from tracecontract.schemas import Label

    base = load(FX / "tasks" / "FX-01" / "candidates" / "FX-01-wrong.json", Candidate)
    rule = Label(value="invalid", violated_requirements=["R1"], labeler="rule:d19", labeler_kind=LabelerKind.rule,
                 timestamp="2026-01-01T00:00:00Z")
    r1 = Label(value="invalid", violated_requirements=["R1"], labeler="human:R1", labeler_kind=LabelerKind.human,
               timestamp="2026-01-01T00:00:01Z")
    r2 = Label(value="invalid", violated_requirements=["R2"], labeler="human:R2", labeler_kind=LabelerKind.human,
               timestamp="2026-01-01T00:00:02Z")
    c = base.model_copy(update={"labels": [rule, r1, r2]})
    assert c.human_disagreement() and c.final_label() is None
    assert c.proposed_label() is rule
    adj = Label(value="invalid", violated_requirements=["R1"], labeler="human:R3", labeler_kind=LabelerKind.human,
                adjudicated=True, timestamp="2026-01-01T00:00:03Z")
    c2 = c.model_copy(update={"labels": [rule, r1, r2, adj]})
    assert not c2.human_disagreement() and c2.final_label() is adj


@pytest.mark.parametrize("content, message", [
    ("{not json", "is not JSON"),
    ("[1, 2]", "must be a JSON object, not list"),
    ('{"task_id": 7, "reviewer": "R1"}', "task_id and reviewer must be text"),
    ('{"task_id": "FX-01", "reviewer": ["R1"]}', "task_id and reviewer must be text"),
    ('{"task_id": "FX-01", "reviewer": "R1", "labels": [1]}', "labels must be an object keyed by id"),
    ('{"task_id": "FX-01", "reviewer": "R1", "contract_reviews": "accept"}', "contract_reviews must be an object"),
])
def test_merge_refuses_a_malformed_file_with_its_name(tmp_path, monkeypatch, capsys, content, message):
    """A reviewer's file that is not JSON, not an object, or has fields of the wrong type is refused by name, as a
    ValueError from merge_labels and as a one-line refusal (exit status 1, no traceback) from merge-reviews."""
    from tracecontract import cli

    td = _task(tmp_path)
    monkeypatch.setattr(tasks_mod, "verify_snapshot", lambda t, s: True)
    out, key = tmp_path / "packet", tmp_path / "key.json"
    export_packet([td], out, key, snapshot_root=FX / "snapshots", repo_root=_repo(tmp_path), seed=2)
    f = tmp_path / "labels_R1.json"
    f.write_text(content)
    with pytest.raises(ValueError, match=message):
        merge_labels([f], key, _repo(tmp_path) / "tasks", min_reviewers=1)
    with pytest.raises(SystemExit) as exc:
        cli.main(["merge-reviews", str(f), "--key", str(key), "--tasks-root", str(_repo(tmp_path) / "tasks"),
                  "--min-reviewers", "1", "--dry-run"])
    assert str(exc.value).startswith("merge-reviews refused, nothing written: ") and message in str(exc.value)
    assert str(f) in str(exc.value)


def test_merge_refuses_a_key_that_is_not_a_packet_key(tmp_path):
    key = tmp_path / "key.json"
    key.write_text('{"seed": 1}')
    with pytest.raises(ValueError, match="has no 'tasks' object"):
        merge_labels([], key, tmp_path / "tasks")
