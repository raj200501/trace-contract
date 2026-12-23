"""The committed records' structure and schemas, checked as a data engineer checks published data. Offline.

Structure. Every tracked ``.json`` and ``.jsonl`` file under ``data/``, ``results/``, ``tasks/`` and ``docs/``, as
``git ls-files`` lists them (skipped, with the reason, without git or a checkout of this repository), is UTF-8 with no
byte order mark and no carriage return, and parses as JSON with a duplicate key (``object_pairs_hook``) and a
non-finite number, NaN or Infinity (``parse_constant``), refused. A JSON Lines file holds one record per line: no
blank line, and a newline at its end.

Schemas. Every record of a kind that the package models validates in strict mode: the task, provenance and snapshot
records; the natural:chat screening rows of ``data/manifests/screening_natural.json``, each a provenance record with
the screen's own ``screening`` block beside it (``scripts/screen_trace_commons.py``); the verifier specs; the
candidates, the task's own and the strata's; the contracts (not the mappings between them); every line of the
``results.jsonl`` of each run and each bench submission; the stratum manifests, each also read as
``strata.load_stratum`` reads it (its name, its task and the candidates it lists); the triage sidecars' proposals, each
of its own task (``triage.read_sidecar``); and the bench's ``bench.json`` and ``score.json``. Each kind must find at
least one record, so that a pattern that stops matching fails. The ``results.jsonl`` files of the mutation audit
(``results/analyses/mutation-audit-v2/``) hold the mutation probe's own records, a format no model describes; every
other ``results.jsonl`` is read as verification results.

The bench's JSON Schemas (``docs/bench/*.schema.json``) are not applied to the files they describe here: the jsonschema
package, their validator, is not installed by the dev extra (``bench-schemas --check`` compares the schemas with the
models that this file applies).
"""

from __future__ import annotations

import functools
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from tracecontract import schemas as S
from tracecontract.bench import BenchRecord, ScoreReport
from tracecontract.strata import StratumManifest, load_stratum
from tracecontract.triage import read_sidecar

ROOT = Path(__file__).resolve().parents[1]
DIRS = ("data", "results", "tasks", "docs")
TASK = r"tasks/[^/]+/"
BENCH = r"results/bench_validation/[^/]+/[^/]+/"
MUTATION_AUDIT = "results/analyses/mutation-audit-v2/"  # its results.jsonl files are the mutation probe's own records
SCREENING = "data/manifests/screening_natural.json"
# kind: (model, the tracked files whose whole text is one record of it)
KINDS: dict[str, tuple[type[BaseModel], str]] = {
    "TaskManifest": (S.TaskManifest, TASK + r"task\.json"),
    "ProvenanceRecord": (S.ProvenanceRecord, TASK + r"provenance\.json"),
    "Snapshot": (S.Snapshot, TASK + r"snapshot\.json"),
    "VerifierSpec": (S.VerifierSpec, TASK + r"verifiers/[^/]+/spec\.json"),
    "Candidate": (S.Candidate, TASK + r"candidates/[^/]+\.json"),
    "Candidate of a stratum": (S.Candidate, TASK + r"strata/[^/]+/candidates/[^/]+\.json"),
    "TaskContract": (S.TaskContract, TASK + r"contracts/(?!mapping)[^/]+\.json"),
    "StratumManifest": (StratumManifest, TASK + r"strata/[^/]+\.json"),
    "BenchRecord": (BenchRecord, BENCH + r"bench\.json"),
    "ScoreReport": (ScoreReport, BENCH + r"score\.json"),
}


@functools.lru_cache(maxsize=1)
def _listing() -> tuple[tuple[str, ...], str]:
    """The tracked ``.json`` and ``.jsonl`` files under ``DIRS``, and why they cannot be listed ('' when they can)."""
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False)

    try:
        top = git("rev-parse", "--show-toplevel")
        listed = git("ls-files", "-z", "--", *DIRS)
    except OSError:
        return (), "needs git to list the tracked records (git ls-files)"
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != ROOT or listed.returncode != 0:
        return (), "needs a git checkout of this repository to list the tracked records; a source archive has none"
    return tuple(sorted(f for f in listed.stdout.split("\0") if f.endswith((".json", ".jsonl")))), ""


def tracked(pattern: str = r".*") -> list[str]:
    """The tracked files that ``pattern`` matches in full (relative to the repository, with ``/``)."""
    files, reason = _listing()
    if reason:
        pytest.skip(reason)
    rx = re.compile(pattern)
    return [f for f in files if rx.fullmatch(f)]


def _text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _lines(rel: str) -> list[tuple[str, str]]:
    """``(file:line, line)`` for each record of a JSON Lines file."""
    return [(f"{rel}:{i}", line) for i, line in enumerate(_text(rel).split("\n"), 1) if line]


def _pairs(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError(f"duplicate key {next(k for k in keys if keys.count(k) > 1)!r}")
    return dict(pairs)


def _constant(name: str) -> object:
    raise ValueError(f"non-finite number {name}")


def strict_loads(s: str) -> object:
    """``json.loads``, refusing a duplicate key and NaN, Infinity or -Infinity."""
    return json.loads(s, object_pairs_hook=_pairs, parse_constant=_constant)


def _invalid(model: type[BaseModel], records: list[tuple[str, str]]) -> list[str]:
    """The records (``(where, JSON text)``) that do not validate as ``model`` in strict mode, each with its first
    problems."""
    out = []
    for where, raw in records:
        try:
            model.model_validate_json(raw, strict=True)
        except ValidationError as exc:
            out.append(f"{where}: " + "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:3]))
    return out


# --------------------------------------------------------------------------- structure


def test_without_a_checkout_of_this_repository_the_record_checks_skip_with_the_reason(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))  # no repository above tmp_path is found
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    _listing.cache_clear()
    try:
        with pytest.raises(pytest.skip.Exception, match="needs a git checkout of this repository"):
            tracked()
    finally:
        _listing.cache_clear()


def test_strict_json_refuses_a_duplicate_key_and_a_non_finite_number():
    assert strict_loads('{"a": [1, 2.5, {"b": null}]}') == {"a": [1, 2.5, {"b": None}]}
    for bad, message in (('{"a": 1, "a": 2}', "duplicate key 'a'"), ('[{"x": {"y": 1, "y": 1}}]', "duplicate key 'y'"),
                         ('{"a": NaN}', "non-finite number NaN"), ("[-Infinity]", "non-finite number -Infinity")):
        with pytest.raises(ValueError, match=message):
            strict_loads(bad)


def test_every_tracked_json_and_jsonl_file_is_utf8_json_without_a_duplicate_key_or_a_non_finite_number():
    files = tracked()
    assert {f.split("/", 1)[0] for f in files} == set(DIRS), "a directory's records are no longer listed"
    problems = []
    for rel in files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            problems.append(f"{rel}: a byte order mark")
        if b"\r" in raw:
            problems.append(f"{rel}: a carriage return")
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            problems.append(f"{rel}: not UTF-8 ({exc})")
            continue
        if not rel.endswith(".jsonl"):
            records = [(rel, body)]
        elif body and not body.endswith("\n"):
            problems.append(f"{rel}: no newline at its end")
            records = [(f"{rel}:{i}", line) for i, line in enumerate(body.split("\n"), 1)]
        else:
            records = [(f"{rel}:{i}", line) for i, line in enumerate(body.split("\n")[:-1], 1)]
        for where, record in records:
            if rel.endswith(".jsonl") and not record.strip():
                problems.append(f"{where}: a blank line")
                continue
            try:
                strict_loads(record)
            except ValueError as exc:
                problems.append(f"{where}: {exc}")
    assert not problems, problems[:20]


# --------------------------------------------------------------------------- schemas


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_record_of_a_modelled_kind_validates_strictly(kind):
    model, pattern = KINDS[kind]
    files = tracked(pattern)
    assert files, f"no tracked file matches {pattern}: the records of {kind} are no longer checked"
    problems = _invalid(model, [(rel, _text(rel)) for rel in files])
    assert not problems, problems[:10]


def test_every_line_of_every_results_jsonl_is_a_verification_result():
    # Wherever a results.jsonl lies, outside the mutation audit, it is read: a new one is checked, never passed over.
    files = [f for f in tracked(r"(?:.*/)?results\.jsonl") if not f.startswith(MUTATION_AUDIT)]
    assert any(f.startswith("results/runs/") for f in files) and any(f.startswith("results/bench_validation/")
                                                                    for f in files), files
    records = [r for rel in files for r in _lines(rel)]
    assert records, "no verification result is checked"
    problems = _invalid(S.VerificationResult, records)
    assert not problems, problems[:10]


def test_the_natural_chat_screening_rows_are_provenance_records_beside_their_screening_block():
    assert tracked(re.escape(SCREENING)) == [SCREENING]
    rows = json.loads(_text(SCREENING))
    assert isinstance(rows, list) and rows
    assert all(isinstance(r, dict) and r.get("population") == "natural:chat" and isinstance(r.get("screening"), dict)
               for r in rows)
    records = [(f"{SCREENING}[{i}]", json.dumps({k: v for k, v in r.items() if k != "screening"}))
               for i, r in enumerate(rows)]
    problems = _invalid(S.ProvenanceRecord, records)
    assert not problems, problems[:10]


def test_every_triage_sidecar_holds_a_proposal_of_its_own_task():
    files = tracked(TASK + r"triage\.json")
    assert files, "no tracked triage sidecar"
    records = [(rel, json.dumps(json.loads(_text(rel))["triage"])) for rel in files]
    problems = _invalid(S.TriageProposal, records)
    assert not problems, problems[:10]
    for rel in files:
        assert read_sidecar((ROOT / rel).parent) is not None, rel  # its task_id is its directory's


def test_every_stratum_manifest_loads_with_the_candidates_it_lists():
    files = tracked(KINDS["StratumManifest"][1])
    assert files, "no tracked stratum manifest"
    for rel in files:
        path = ROOT / rel
        stratum = load_stratum(path.parent.parent, path.stem, path.parent.parent.name)
        listed = {f"{path.parent.parent.relative_to(ROOT).as_posix()}/{f}" for f, _ in stratum.candidates}
        assert stratum.candidates and listed <= set(tracked(KINDS["Candidate of a stratum"][1])), rel
