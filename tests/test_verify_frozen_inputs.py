"""scripts/verify_frozen_inputs.py: hash classification, append-only check and analysis.json comparison, the records
frozen after the frozen commit against the release commit (g), and the refusal to run without the history.

Synthetic fixtures only (files in a temporary directory; the frozen-commit contents are
monkeypatched, so no git repository is created or changed). The last test reads this repository's history.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_frozen_inputs.py"
spec = importlib.util.spec_from_file_location("verify_frozen_inputs", SCRIPT)
vfi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vfi)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def test_input_hashes_separate_preexisting_from_new_differences(tmp_path, monkeypatch):
    (tmp_path / "src/tracecontract").mkdir(parents=True)
    (tmp_path / "tasks/CS-01").mkdir(parents=True)
    (tmp_path / "src/tracecontract/schemas.py").write_bytes(b"at the frozen commit\n")
    (tmp_path / "tasks/CS-01/task.json").write_bytes(b"{}\n")
    frozen = {"src/tracecontract/schemas.py": b"at the frozen commit\n", "tasks/CS-01/task.json": b"{}\n"}
    monkeypatch.setattr(vfi, "REPO", tmp_path)
    monkeypatch.setattr(vfi, "_at_rev", lambda rev, rel: frozen.get(rel))
    recorded = {"code/schemas.py": _sha(b"when the run was analysed\n"), "CS-01/task.json": _sha(b"{}\n")}
    f = vfi.Findings()
    # Analysis code may change after the run; (d) checks the outputs, so (a) only reports it.
    assert vfi.check_input_hashes(f, "REV", "results/runs/x", recorded) == {"code/schemas.py": "code-changed",
                                                                             "CS-01/task.json": "ok"}
    assert not f.new and not f.preexisting and len(f.info) == 1 and "code/schemas.py" in f.info[0]
    # A data input that was already off at the frozen commit is pre-existing, not new.
    (tmp_path / "tasks/CS-01/task.json").write_bytes(b'{"frozen": 1}\n')
    frozen["tasks/CS-01/task.json"] = b'{"frozen": 1}\n'
    f = vfi.Findings()
    assert vfi.check_input_hashes(f, "REV", "results/runs/x", recorded)["CS-01/task.json"] == "pre-existing"
    assert not f.new and len(f.preexisting) == 1
    frozen["tasks/CS-01/task.json"] = b"{}\n"
    (tmp_path / "tasks/CS-01/task.json").write_bytes(b'{"edited": true}\n')
    f = vfi.Findings()
    assert vfi.check_input_hashes(f, "REV", "results/runs/x", recorded)["CS-01/task.json"] == "new"
    assert len(f.new) == 1 and "CS-01/task.json" in f.new[0]


def test_append_only_files_and_analysis_comparison(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    (tmp_path / "experiments").mkdir()
    (tmp_path / "docs/decision_log.md").write_bytes(b"D1\nD2\nD3 appended\n")
    (tmp_path / "experiments/protocol.md").write_bytes(b"v0.6 rewritten\n")
    monkeypatch.setattr(vfi, "REPO", tmp_path)
    monkeypatch.setattr(vfi, "_at_rev", lambda rev, rel: {"docs/decision_log.md": b"D1\nD2\n",
                                                          "experiments/protocol.md": b"v0.6\n"}[rel])
    f = vfi.Findings()
    vfi.check_append_only(f, "REV")
    assert len(f.new) == 1 and "experiments/protocol.md" in f.new[0] and "line 1" in f.new[0]
    assert vfi._json_diff({"a": 1, "b": {"c": [1, 2]}}, {"a": 1, "b": {"c": [1, 3]}}) == ["b.c[1]"]
    old, new = b'{"meta": {"inputs": {"git_revision": "abc"}}}', b'{"meta": {"inputs": {"git_revision": null}}}'
    assert vfi._REVISION.sub(b"", old) == vfi._REVISION.sub(b"", new)
    assert vfi._input_path("code/analysis.py", "results/runs/x") == "src/tracecontract/analysis.py"
    assert vfi._input_path("manifest.json", "results/runs/x") == "results/runs/x/manifest.json"
    assert vfi._input_path("CS-02/contracts/reference.json", "results/runs/x") == "tasks/CS-02/contracts/reference.json"


def test_a_triage_only_change_to_a_provenance_record_is_a_frozen_change(monkeypatch):
    """(e) has no triage exemption: the proposals live in tasks/<id>/triage.json, not in the frozen record."""
    assert not hasattr(vfi, "_only_triage_changed")
    listing = {("ls-tree", "--name-only"): b"tasks/CS-01\ntasks/FX-01\n", ("ls-tree", "-d"): b"results/runs/pilot-v0.3.3\n",
               ("diff", "--name-status"): b"M\ttasks/CS-01/provenance.json\nA\ttasks/CS-01/labels/new.json\n",
               ("ls-files", "--others"): b"tasks/CS-01/candidates/untracked.json\n"}
    calls = []

    def fake_git(*args: str) -> bytes:
        calls.append(args)
        return listing[args[:2]]

    monkeypatch.setattr(vfi, "_git", fake_git)
    f = vfi.Findings()
    vfi.check_frozen_files(f, "REV")
    assert f.new == ["(e) tasks/CS-01/provenance.json: modified since REV"] and not f.info
    assert f.summary["e"] == "1 frozen file(s) changed, 2 new file(s) beside them"
    specs = calls[2][5:]
    assert "tasks/CS-01/provenance.json" in specs and not any(x.startswith("tasks/FX-01") for x in specs)
    assert not any("triage.json" in x for x in specs)  # the sidecar is not a frozen file


def test_docstring_states_the_code_change_exemption():
    doc = vfi.__doc__
    assert "exemption" in doc and "analysis code" in doc and "triage.json" in doc
    assert "code/schemas.py" not in doc  # analysis code is never counted as pre-existing
    assert "``--release-rev``" in doc and "``RELEASE_REV``" in doc and "git fetch --unshallow" in doc


def _release_layout(tmp_path: Path, monkeypatch, listing: dict, recorded: dict[str, str], sources=None) -> list:
    """A later run ``results/runs/later`` whose analysis.json records ``recorded``, and a fake git that answers the
    listing of (g); returns the git calls."""
    run = tmp_path / "results/runs/later"
    run.mkdir(parents=True)
    (run / "analysis.json").write_text(json.dumps({"meta": {"inputs": {"files_sha256": recorded}}}))
    if sources is not None:
        (run / "analysis_sensitivity.json").write_text(json.dumps({"meta": {"sensitivity": {"sources": sources}}}))
    calls = []

    def fake_git(*args: str) -> bytes:
        calls.append(args)
        return listing[(args[0], args[-1]) if args[0] == "ls-tree" else (args[0],)]

    monkeypatch.setattr(vfi, "REPO", tmp_path)
    monkeypatch.setattr(vfi, "LATER_RUNS", ("results/runs/later",))
    monkeypatch.setattr(vfi, "_git", fake_git)
    return calls


EMPTY = {("ls-tree", "results/runs/"): b"results/runs/later\n", ("ls-tree", "tasks/"): b"tasks/CS-01\n", ("diff",): b"",
         ("ls-files",): b""}


def test_g_reports_a_later_run_without_its_analysis_instead_of_failing(tmp_path, monkeypatch):
    _release_layout(tmp_path, monkeypatch, EMPTY, {})
    (tmp_path / "results/runs/later/analysis.json").unlink()
    f = vfi.Findings()
    vfi.check_release(f, "REL")
    assert f.new == ["(g) results/runs/later/analysis.json: missing, so its input hashes cannot be recomputed"]
    assert f.summary["g"].endswith("0/0 input hashes of later match")


def test_g_refuses_a_record_changed_since_the_release_and_counts_new_files(tmp_path, monkeypatch):
    listing = {("ls-tree", "results/runs/"): b"results/runs/later\nresults/runs/pilot\n",
               ("ls-tree", "tasks/"): b"tasks/CS-01\ntasks/FX-01\n",
               ("diff",): b"M\tresults/runs/pilot/analysis.md\nD\ttasks/CS-01/triage.json\nA\tresults/analyses/new/a.json\n"
                          b"M\texperiments/prompts/natural/README.md\nM\tresults/analyses/old/exempt.json\n",
               ("ls-files",): b"results/analyses/new/untracked.json\nexperiments/prompts/natural/README.md\n"}
    calls = _release_layout(tmp_path, monkeypatch, listing, {})
    monkeypatch.setattr(vfi, "RELEASE_EXEMPT", {"results/analyses/old/exempt.json": "a decision-log entry"})
    f = vfi.Findings()
    vfi.check_release(f, "REL")
    assert f.new == ["(g) results/runs/pilot/analysis.md: modified since the release REL",
                     "(g) tasks/CS-01/triage.json: deleted since the release REL"]
    assert f.summary["g"] == ("vs the release REL: 2 frozen record(s) changed, 2 new file(s) beside them, 0/0 input "
                              "hashes of later match")
    specs = calls[2][5:]
    assert calls[2][:5] == ("diff", "--name-status", "--no-renames", "REL", "--")
    assert {"results/runs/later", "results/runs/pilot", "tasks/CS-01", "results/analyses", "data/controlled",
            "experiments/prompts"} == set(specs)  # the index results/runs/README.md and tasks/FX-01 are not frozen


def test_g_recomputes_the_input_hashes_of_the_later_runs(tmp_path, monkeypatch):
    files = {"tasks/CS-01/same.json": b"same\n", "tasks/CS-01/edited.json": b"edited\n",
             "tasks/CS-01/off_at_release.json": b"already off\n", "src/tracecontract/analysis.py": b"code, edited\n",
             "data/fresh/audit.json": b"audit, edited\n"}
    for rel, data in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(data)
    recorded = {"CS-01/same.json": _sha(b"same\n"), "CS-01/edited.json": _sha(b"as recorded\n"),
                "CS-01/off_at_release.json": _sha(b"as recorded\n"), "CS-01/missing.json": _sha(b"gone\n"),
                "code/analysis.py": _sha(b"code at the run\n")}
    sources = [{"file": "data/fresh/audit.json", "sha256": _sha(b"audit\n")}]
    _release_layout(tmp_path, monkeypatch, EMPTY, recorded, sources)
    at_release = {"tasks/CS-01/off_at_release.json": b"already off\n", "tasks/CS-01/edited.json": b"as recorded\n"}
    monkeypatch.setattr(vfi, "_at_rev", lambda rev, rel: at_release.get(rel))
    f = vfi.Findings()
    vfi.check_release(f, "REL")
    assert [x.split(":")[1].strip() for x in f.new] == ["CS-01/edited.json", "CS-01/missing.json", "data/fresh/audit.json"]
    assert "missing" in f.new[1]
    now, then = _sha(files["tasks/CS-01/off_at_release.json"])[:12], recorded["CS-01/off_at_release.json"][:12]
    assert f.preexisting == [(f"(g) results/runs/later: CS-01/off_at_release.json: sha256 {now} != recorded {then} "
                              "(already so at REL)")]
    assert len(f.info) == 1 and "code/analysis.py" in f.info[0] and "code changed since the run" in f.info[0]
    assert f.summary["g"].endswith("1/6 input hashes of later match")


def test_without_the_history_the_check_does_not_run_and_says_how_to_fetch_it(monkeypatch, capsys):
    monkeypatch.setattr(vfi, "check_input_hashes", lambda *a: pytest.fail("no check may run"))
    monkeypatch.setattr(vfi, "_has_commit", lambda rev: rev == "HEAD")  # a shallow clone
    assert vfi.main([]) == 2
    assert capsys.readouterr().out == (f"frozen inputs vs {vfi.FROZEN_REV}: not run: {vfi.FROZEN_REV} and "
                                       f"{vfi.RELEASE_REV} not in this clone; the check needs the full git history "
                                       "(git fetch --unshallow)\n")
    monkeypatch.setattr(vfi, "_has_commit", lambda rev: rev != vfi.RELEASE_REV)
    assert vfi.main([]) == 2
    assert f": {vfi.RELEASE_REV} not in this clone" in capsys.readouterr().out
    monkeypatch.setattr(vfi, "_has_commit", lambda rev: False)  # a source archive
    assert vfi.main([]) == 2
    assert "not in this directory, which is not a git checkout" in capsys.readouterr().out


@pytest.mark.requires_history
def test_the_frozen_and_release_commits_are_ancestors_of_the_checkout():
    for rev in (vfi.FROZEN_REV, vfi.RELEASE_REV):
        assert vfi._has_commit(rev)
        assert subprocess.run(["git", "merge-base", "--is-ancestor", rev, "HEAD"], cwd=vfi.REPO, check=False).returncode == 0
