"""The pool exported for a verifier that is not a set of pytest checks (``tracecontract bench-pool``), the scoring of
its outcomes under the ids of a blinded export (``bench-score --key``), the smoke run (``bench --smoke``), the models
and JSON Schemas of the bench's files (``bench-schemas``), and what the guide says about them. Offline: the smoke run
grades with a fake grader here, and with the real one in ``test_bench_docker.py``."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import get_args

import pytest
from test_bench import _fake_grader, _guide, _ready, block_after

from tracecontract import bench, roots
from tracecontract.cli import main
from tracecontract.patches import PatchReport, filter_patch
from tracecontract.sandbox import docker_runner
from tracecontract.schemas import CheckResult, Outcome, TaskManifest, VerificationResult, VerifierSpec
from tracecontract.store import load

REPO = Path(__file__).resolve().parents[1]
REGRADE = REPO / "results" / "bench_validation" / "fresh-v1-baselines"
RUNS = REPO / "results" / "runs"
CANDIDATE_FIELDS = {"id", "task_id", "first_request", "correction", "graded_diff", "graded_diff_sha256"}


@pytest.fixture(scope="module")
def pool() -> bench.Pool:
    return bench.load_pool(REPO)


def _every(pool: bench.Pool) -> list:
    """The candidates that bench-score reads, in the order of an export without --blind."""
    return sorted((*pool.rows, *pool.references), key=lambda r: (r.task_id, r.candidate_id))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _files(d: Path) -> list[Path]:
    return sorted(p.relative_to(d) for p in d.rglob("*") if p.is_file())


# ---------------------------------------------------------------------------
# The export
# ---------------------------------------------------------------------------


def test_an_export_holds_each_candidates_graded_diff_and_its_tasks_two_turns(tmp_path, pool, capsys):
    out = tmp_path / "pool"
    main(["bench-pool", "--out", str(out)])
    printed = json.loads(capsys.readouterr().out)
    every = _every(pool)
    assert printed["candidates"] == len(every) == len(pool.rows) + len(pool.references)
    assert printed["blind"] is False and printed["key"] is None
    assert printed["tasks"] == {t: sum(r.task_id == t for r in every) for t in pool.tasks}
    assert sorted(p.name for p in out.iterdir()) == sorted([*bench.EXPORT_FILES, "diffs"])
    raw = _lines(out / "candidates.jsonl")
    assert all(set(x) == CANDIDATE_FIELDS for x in raw)  # no label, outcome or origin
    records = [bench.PoolCandidate.model_validate(x) for x in raw]
    assert [(c.task_id, c.id) for c in records] == [(r.task_id, r.candidate_id) for r in every]  # the candidate ids
    turns = {t: load(REPO / "tasks" / t / "task.json", TaskManifest).scripted_turns for t in pool.tasks}
    for c in records:
        assert [c.first_request, c.correction] == turns[c.task_id]
        graded, report = filter_patch(pool.candidates[(c.task_id, c.id)].patch)  # as the grader filters it
        assert report.ok and c.graded_diff == graded
        data = (out / "diffs" / f"{c.id}.diff").read_bytes()
        assert data == graded.encode("utf-8") and _sha(data) == c.graded_diff_sha256
    assert len({c.graded_diff_sha256 for c in records}) == len(records)
    template = list(csv.DictReader(io.StringIO((out / "outcomes_template.csv").read_text(encoding="utf-8"))))
    assert [(r["task_id"], r["candidate_id"], r["outcome"]) for r in template] == \
        [(c.task_id, c.id, "") for c in records]
    export = bench.PoolExport.model_validate_json((out / "pool.json").read_text(encoding="utf-8"))
    assert export.blind is False and export.n_candidates == len(every) and export.run_sha256 == pool.sha256
    assert export.files_sha256 == {n: _sha((out / n).read_bytes()) for n in bench.EXPORT_FILES if n != "pool.json"}
    for t in pool.tasks:
        src = load(REPO / "tasks" / t / "task.json", TaskManifest).snapshot_source
        assert export.tasks[t].base.model_dump() == {"repo_url": src.repo_url, "commit": src.commit,
                                                      "built_by": f"tracecontract snapshot tasks/{t}"}
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert max(map(len, readme.splitlines())) <= bench.GUIDE_WIDTH
    readme = " ".join(readme.split())
    assert f"It holds {len(every)} candidates" in readme and "only an export made with `--blind` hides it" in readme
    # the template, filled in, is what bench-score reads
    filled = tmp_path / "filled.csv"
    filled.write_text((out / "outcomes_template.csv").read_text(encoding="utf-8").replace(",\n", ",pass\n"),
                      encoding="utf-8")
    outcomes = bench.read_outcomes(filled)
    bench.check_known(pool, outcomes, str(filled))
    assert outcomes == {(r.task_id, r.candidate_id): "pass" for r in every}


def test_only_the_reference_solutions_lose_a_file_to_the_patch_filter(pool):
    lost = {(r.task_id, r.candidate_id): filter_patch(pool.candidates[(r.task_id, r.candidate_id)].patch)[1]
            .removed_protected for r in _every(pool)}
    refs = {(r.task_id, r.candidate_id) for r in pool.references}
    assert {k for k, v in lost.items() if v} == refs and len(refs) == 4
    assert all(len(lost[k]) == 1 and Path(lost[k][0]).name.startswith("test_") for k in refs)
    assert "Only the four reference solutions lose a file to it, each its test file." in " ".join(_guide().split())


def test_a_blinded_export_hides_the_candidate_ids_and_a_seed_makes_it_again(tmp_path, pool):
    first = bench.export_pool(REPO, tmp_path / "a", blind=True, key_path=tmp_path / "a.key", seed=7)
    bench.export_pool(REPO, tmp_path / "b", blind=True, key_path=tmp_path / "b.key", seed=7)
    assert first["blind"] is True and first["key"] == str(tmp_path / "a.key")
    files = _files(tmp_path / "a")
    assert files == _files(tmp_path / "b")
    assert all((tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes() for f in files)
    key = bench.PoolKey.model_validate_json((tmp_path / "a.key").read_text(encoding="utf-8"))
    again = bench.PoolKey.model_validate_json((tmp_path / "b.key").read_text(encoding="utf-8"))
    assert key.model_copy(update={"created_at": ""}) == again.model_copy(update={"created_at": ""}) and key.seed == 7
    assert stat.S_IMODE((tmp_path / "a.key").stat().st_mode) == 0o600  # only its owner may read it
    records = [bench.PoolCandidate.model_validate(x) for x in _lines(tmp_path / "a" / "candidates.jsonl")]
    every = {(r.task_id, r.candidate_id) for r in _every(pool)}
    assert all(bench.BLIND_ID.match(c.id) for c in records) and len({c.id for c in records}) == len(records)
    assert set(key.ids) == {c.id for c in records} and {(e.task_id, e.candidate_id) for e in key.ids.values()} == every
    for c in records:
        e = key.ids[c.id]
        assert e.task_id == c.task_id and e.graded_diff_sha256 == c.graded_diff_sha256
        assert c.graded_diff == filter_patch(pool.candidates[(e.task_id, e.candidate_id)].patch)[0]
    assert key.candidates_sha256 == _sha((tmp_path / "a" / "candidates.jsonl").read_bytes())
    text = "\n".join((tmp_path / "a" / f).read_text(encoding="utf-8") for f in files)
    assert not [cid for _, cid in every if cid in text]  # no candidate id, so no instruction variant
    assert "-u1-" not in text and "-final-" not in text and '"seed"' not in text
    order = [key.ids[c.id].candidate_id for c in records]  # within a task, the lines follow the random ids
    assert order != sorted(order)
    assert bench.PoolExport.model_validate_json((tmp_path / "a" / "pool.json").read_text(encoding="utf-8")).blind
    readme = " ".join((tmp_path / "a" / "README.md").read_text(encoding="utf-8").split())
    assert "Blinding protects honest use only" in readme and "--key KEY" in readme
    # another seed, or none, draws other ids; without a seed, none is recorded
    bench.export_pool(REPO, tmp_path / "c", blind=True, key_path=tmp_path / "c.key", seed=8)
    bench.export_pool(REPO, tmp_path / "d", blind=True, key_path=tmp_path / "d.key")
    for name in ("c", "d"):
        other = bench.PoolKey.model_validate_json((tmp_path / f"{name}.key").read_text(encoding="utf-8"))
        assert set(other.ids) != set(key.ids)
    assert bench.PoolKey.model_validate_json((tmp_path / "d.key").read_text(encoding="utf-8")).seed is None


def test_bench_pool_refuses_before_it_writes_anything(tmp_path):
    def refused(args: list[str], message: str) -> None:
        with pytest.raises(SystemExit, match="bench-pool refused: .*" + message):
            main(["bench-pool", *args])

    out, key = tmp_path / "out", tmp_path / "key.json"
    refused(["--out", str(out), "--blind"], "--blind needs --key FILE")
    refused(["--out", str(out), "--key", str(key)], "--key is written only for a blinded export")
    refused(["--out", str(out), "--seed", "3"], "--seed draws the random ids of a blinded export")
    refused(["--out", str(REPO / "pool-export")], "the output directory .* lies inside the repository")
    (tmp_path / "link").symlink_to(REPO, target_is_directory=True)
    refused(["--out", str(tmp_path / "link" / "pool-export")], "the output directory .* lies inside the repository")
    refused(["--out", str(out), "--blind", "--key", str(REPO / "key.json")], "the key .* lies inside the repository")
    refused(["--out", str(out), "--blind", "--key", str(out / "key.json")],
            "the key must be written outside the export")
    key.write_text("{}", encoding="utf-8")
    refused(["--out", str(out), "--blind", "--key", str(key)], "exists; a key is never overwritten")
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("x", encoding="utf-8")
    refused(["--out", str(tmp_path / "full")], "exists and is not an empty directory")
    refused(["--out", str(key)], "exists and is not an empty directory")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["full", "key.json", "link"]
    assert not (REPO / "pool-export").exists() and not (REPO / "key.json").exists()
    assert key.read_text(encoding="utf-8") == "{}"
    assert bench.pool_location_problem(roots.REPO / "x", tmp_path)  # the package's own repository as well
    assert bench.pool_location_problem(tmp_path / "x", REPO) is None
    (tmp_path / "empty").mkdir()  # an empty directory may be given
    done = bench.export_pool(REPO, tmp_path / "empty")
    assert done["candidates"] == len(list((tmp_path / "empty" / "diffs").iterdir()))


def test_a_failed_export_leaves_neither_the_directory_nor_the_key(tmp_path, monkeypatch):
    def full(src, dst):
        raise OSError("No space left on device")

    monkeypatch.setattr(bench.os, "rename", full)
    with pytest.raises(SystemExit, match="bench-pool refused: No space left on device"):
        main(["bench-pool", "--out", str(tmp_path / "out"), "--blind", "--key", str(tmp_path / "key.json")])
    assert list(tmp_path.iterdir()) == []
    monkeypatch.undo()
    monkeypatch.setattr(bench, "filter_patch", lambda patch: ("", PatchReport(errors=["the patch touches /etc"])))
    with pytest.raises(bench.BenchError, match=r"the patch policy rejects its patch \(the patch touches /etc\)"):
        bench.export_pool(REPO, tmp_path / "out")
    assert list(tmp_path.iterdir()) == []


def test_the_tasks_inputs_are_its_two_scripted_turns_in_order(monkeypatch, pool):
    for t in pool.tasks:
        m = load(REPO / "tasks" / t / "task.json", TaskManifest)
        got = bench.task_inputs(REPO, t)
        assert (got["first_request"], got["correction"]) == tuple(m.scripted_turns)
        assert got["base"]["commit"] == m.snapshot_source.commit
    three = m.model_copy(update={"scripted_turns": [*m.scripted_turns, "and one more thing"]})
    monkeypatch.setattr(bench, "load", lambda path, model: three)
    with pytest.raises(bench.BenchError, match="records 3 scripted user turns, not a first request and a correction"):
        bench.task_inputs(REPO, pool.tasks[-1])


# ---------------------------------------------------------------------------
# Scoring the outcomes of a blinded export (bench-score --key)
# ---------------------------------------------------------------------------


def _blind_c3(tmp_path: Path, pool: bench.Pool) -> tuple[Path, Path, bench.PoolKey]:
    """A blinded export, its key, and the run's recorded outcomes of C3 under the export's ids."""
    bench.export_pool(REPO, tmp_path / "export", blind=True, key_path=tmp_path / "key.json", seed=11)
    key = bench.PoolKey.model_validate_json((tmp_path / "key.json").read_text(encoding="utf-8"))
    back = {(e.task_id, e.candidate_id): i for i, e in key.ids.items()}
    rows = [(t, back[(t, c)], o) for (t, c), o in sorted(bench.published_outcomes(pool, "full_plain").items())]
    f = tmp_path / "outcomes.csv"
    f.write_text("task_id,candidate_id,outcome\n" + "".join(f"{t},{i},{o}\n" for t, i, o in rows), encoding="utf-8")
    return f, tmp_path / "key.json", key


def test_bench_score_maps_the_ids_of_a_blinded_export_back_with_its_key(tmp_path, pool, capsys):
    f, k, _ = _blind_c3(tmp_path, pool)
    main(["bench-score", "--outcomes", str(f), "--key", str(k), "--name", "C3", "--out", str(tmp_path / "s"),
          "--n-boot", "200"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["name"] == "C3" and printed["submission"] == printed["published"]["C3 full_plain"]
    report = json.loads((tmp_path / "s" / "score.json").read_text(encoding="utf-8"))
    expected = bench.score_report(pool, bench.published_outcomes(pool, "full_plain"), n_boot=200, name="C3")
    assert report["submission"] == json.loads(json.dumps(expected["submission"]))
    assert report["candidates"] == json.loads(json.dumps(expected["candidates"]))
    assert report["grading"] == {"by": "outside tracecontract bench", "notes": [bench.OUTSIDE_NOTE, bench.BLIND_NOTE]}
    assert bench.ScoreReport.model_validate(report).grading.notes[-1] == bench.BLIND_NOTE


def test_blinded_ids_without_their_key_or_with_another_key_are_refused(tmp_path, pool):
    f, k, key = _blind_c3(tmp_path, pool)

    def refused(args: list[str], message: str) -> None:
        with pytest.raises(SystemExit, match="bench-score refused: .*" + message):
            main(["bench-score", *args])

    n = len(key.ids)
    refused(["--outcomes", str(f)],
            rf"{n} id\(s\) name no candidate of the pool .*mapped back with its key \(--key KEY\)")
    refused([str(REPO / bench.POOL_RUN / "results.jsonl"), "--verifier-id", "full_plain", "--key", str(k)],
            "--key maps the ids of an outcomes file")
    header, row, *rest = f.read_text(encoding="utf-8").splitlines()
    t, bid, o = row.split(",")
    missing = next(i for i in (f"P{j:06x}" for j in range(n + 1)) if i not in key.ids)
    other = next(x for x in pool.tasks if x != t)
    for name, line, message in (("unknown", f"{t},{missing},{o}", f"{t} {missing} is not an id of the blinded export"),
                                ("moved", f"{other},{bid},{o}", f"{bid} is an id of {t}, not of {other}")):
        (tmp_path / f"{name}.csv").write_text("\n".join([header, line, *rest]) + "\n", encoding="utf-8")
        refused(["--outcomes", str(tmp_path / f"{name}.csv"), "--key", str(k)], message)
    record = json.loads(k.read_text(encoding="utf-8"))
    stale = {**record, "run_sha256": {**record["run_sha256"], "results.jsonl": "0" * 64}}
    first, second = list(record["ids"])[:2]
    twice = {**record, "ids": {**record["ids"], second: record["ids"][first]}}
    for name, doc, message in (("stale", stale, "was written from another version of results/runs/fresh-v1"),
                               ("twice", twice, "maps two ids to the same candidate"),
                               ("other", {"key": "something else"}, "is not the key of a blinded export")):
        (tmp_path / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")
        refused(["--outcomes", str(f), "--key", str(tmp_path / f"{name}.json")], message)
    refused(["--outcomes", str(f), "--key", str(tmp_path / "none.json")], "the key .* does not exist")
    text = k.read_text(encoding="utf-8")  # an id given twice: a JSON reader would keep one of its two entries
    (tmp_path / "id_twice.json").write_text(text.replace(f'"{second}":', f'"{first}":', 1), encoding="utf-8")
    refused(["--outcomes", str(f), "--key", str(tmp_path / "id_twice.json")], f"the key '{first}' is given twice")


# ---------------------------------------------------------------------------
# The outcomes file, read through its model
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text, message", [
    ('{"task_id": " ", "candidate_id": "x", "outcome": "pass"}\n', "line 1: no task_id (each record needs task_id"),
    ('{"task_id": "CS-01", "candidate_id": 7, "outcome": "pass"}\n', "line 1: no candidate_id (each record needs"),
    ('{"task_id": "CS-01", "candidate_id": "x", "outcome": 1}\n', "line 1: no outcome (each record needs"),
    ("task_id,candidate_id,outcome\nCS-01,x,passed\n", "line 2: 'passed' is not an outcome (pass, fail, or one of "
     "environment_failure, task_failure, timeout, unresolved, verifier_error)"),
    ("task_id,candidate_id,outcome\nCS-01,x, \n", "line 2: no outcome (each record needs"),
])
def test_an_outcomes_record_that_its_model_refuses_keeps_the_readers_message(tmp_path, text, message):
    f = tmp_path / "o.txt"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(bench.BenchError, match=re.escape(f"{f} {message}")):
        bench.read_outcomes(f)


def test_an_outcomes_record_may_carry_other_fields_and_a_verifier_id_of_any_kind(tmp_path):
    f = tmp_path / "o.jsonl"
    f.write_text('{"task_id": " CS-01 ", "candidate_id": "x", "outcome": " Fail ", "verifier_id": 3, "why": [1]}\n',
                 encoding="utf-8")
    assert bench.read_outcomes(f) == {("CS-01", "x"): "task_failure"}
    f.write_text("task_id,candidate_id,outcome\nCS-01,x,pass,an extra cell\n", encoding="utf-8")
    assert bench.read_outcomes(f) == {("CS-01", "x"): "pass"}


@pytest.mark.parametrize("value, read", [("pass", "pass"), (" PASS ", "pass"), ("Fail", "task_failure"),
                                         ("task_failure", "task_failure"), ("\tTimeout", "timeout"),
                                         ("Verifier_Error ", "verifier_error"), ("unresolved", "unresolved"),
                                         ("ENVIRONMENT_FAILURE", "environment_failure")])
def test_the_outcome_pattern_allows_what_bench_score_reads(value, read):
    schema = json.loads((REPO / bench.SCHEMA_DIR / "outcomes.schema.json").read_text(encoding="utf-8"))
    assert re.search(schema["properties"]["outcome"]["pattern"], value)
    assert bench.OutcomeRecord(task_id="CS-01", candidate_id="x", outcome=value).outcome == read


@pytest.mark.parametrize("value", ["accepted", "passed", "pass fail", "", " ", "fail!"])
def test_the_outcome_pattern_refuses_what_bench_score_refuses(value):
    schema = json.loads((REPO / bench.SCHEMA_DIR / "outcomes.schema.json").read_text(encoding="utf-8"))
    assert not re.search(schema["properties"]["outcome"]["pattern"], value)
    with pytest.raises(ValueError):
        bench.OutcomeRecord(task_id="CS-01", candidate_id="x", outcome=value)


# ---------------------------------------------------------------------------
# The models of the bench's files, and their JSON Schemas
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("condition", bench.BASELINES)
def test_the_archived_files_of_d89_are_instances_of_the_models(condition):
    for name, model in (("score.json", bench.ScoreReport), ("bench.json", bench.BenchRecord)):
        text = (REGRADE / condition / name).read_text(encoding="utf-8")
        m = model.model_validate_json(text)
        assert json.loads(m.model_dump_json(by_alias=True, exclude_unset=True)) == json.loads(text), name  # all read
    report = bench.ScoreReport.model_validate_json((REGRADE / condition / "score.json").read_text(encoding="utf-8"))
    assert report.grading.by == "tracecontract bench"
    assert report.name == f"baseline {bench.SHORT[condition]} {condition}"


def test_every_line_of_the_runs_results_is_an_outcomes_record():
    for line in (REPO / bench.POOL_RUN / "results.jsonl").read_text(encoding="utf-8").splitlines():
        rec, raw = bench.OutcomeRecord.model_validate_json(line), json.loads(line)
        assert (rec.task_id, rec.candidate_id, rec.outcome, rec.verifier_id) == \
            (raw["task_id"], raw["candidate_id"], raw["outcome"], raw["verifier_id"])
        VerificationResult.model_validate(raw)


def test_a_report_and_a_bench_record_written_now_are_instances_of_the_models(tmp_path, monkeypatch, pool):
    for condition in bench.PUBLISHED:
        bench.ScoreReport.model_validate_json(json.dumps(bench.score_report(
            pool, bench.published_outcomes(pool, condition), n_boot=50, name=condition)))
    _ready(monkeypatch)
    monkeypatch.setattr(docker_runner, "build_env_image", lambda reqs, cache_dir: ("tc-env:fake", "sha256:fake"))
    monkeypatch.setattr(docker_runner, "verify_candidate", _fake_grader(pool, "full_audited"))
    out = tmp_path / "out"
    bench.run(REPO, out_dir=out, baseline="full_audited", tasks=["CS-03"], cache_dir=tmp_path / "cache", n_boot=50)
    record = bench.BenchRecord.model_validate_json((out / "bench.json").read_text(encoding="utf-8"))
    assert record.finished_at and record.baseline == "full_audited" and record.submission is None
    report = bench.ScoreReport.model_validate_json((out / "score.json").read_text(encoding="utf-8"))
    assert report.grading.by == "tracecontract bench" and report.grading.repeats == record.repeats


def test_the_models_literals_are_the_codes_values():
    assert set(get_args(bench.OutcomeValue)) == bench.OUTCOMES == {o.value for o in Outcome}
    assert get_args(bench.Condition) == bench.PUBLISHED
    assert get_args(bench.Short) == tuple(bench.SHORT[c] for c in bench.PUBLISHED)
    assert get_args(bench.NegativeType) == bench.NEGATIVE_TYPES
    assert get_args(bench.PoolExport.model_fields["export"].annotation) == (bench.EXPORT,)
    assert get_args(bench.PoolKey.model_fields["key"].annotation) == (bench.KEY,)
    assert set(bench.OUTCOME_FIELDS) < set(bench.OutcomeRecord.model_fields)


def test_the_schema_files_are_generated_from_the_models_and_checked(tmp_path, capsys):
    assert bench.write_schemas(REPO, check=True)["unchanged"], "run `tracecontract bench-schemas`"
    main(["bench-schemas", "--check"])
    assert json.loads(capsys.readouterr().out)["unchanged"] is True
    d = REPO / bench.SCHEMA_DIR
    assert sorted(p.name for p in d.glob("*.schema.json")) == sorted(bench.SCHEMAS)
    for name, (model, _) in bench.SCHEMAS.items():
        doc = json.loads((d / name).read_text(encoding="utf-8"))
        assert doc["$schema"] == bench.SCHEMA_DIALECT and "do not edit" in doc["$comment"]
        assert {k: v for k, v in doc.items() if k not in ("$schema", "$comment")} == model.model_json_schema()
    # a changed copy is reported and written again on request; a schema file that no model gives is removed
    stale = tmp_path / "schemas"
    shutil.copytree(d, stale)
    (stale / "score.schema.json").write_text("{}\n", encoding="utf-8")
    (stale / "old.schema.json").write_text("{}\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["bench-schemas", "--check", "--out", str(stale)])
    assert e.value.code == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed["differ"] == ["score.schema.json"] and printed["stale"] == ["old.schema.json"]
    main(["bench-schemas", "--out", str(stale)])
    capsys.readouterr()
    assert bench.write_schemas(REPO, out_dir=stale, check=True)["unchanged"]
    assert not (stale / "old.schema.json").exists()
    assert (stale / "README.md").is_file()  # only the *.schema.json files are the generator's
    listed = re.findall(r"`([\w-]+\.schema\.json)`", (d / "README.md").read_text(encoding="utf-8"))
    assert sorted(listed) == sorted(bench.SCHEMAS)


# ---------------------------------------------------------------------------
# The smoke run (bench --smoke)
# ---------------------------------------------------------------------------


def _smoke_grader(calls: list, unexpected: dict | None = None):
    """A grader for the smoke run: it passes a reference solution and rejects a no-op (task_failure, its first check
    failed), unless ``unexpected`` gives the candidate another outcome. It takes no ``log_dir``: the smoke run keeps
    no grader output."""
    unexpected = unexpected or {}

    def verify(*, image, base_dir, spec, task_dir, candidate, run_id, repeats, candidate_pythonpath, repo_test_args,
               limits):
        calls.append((spec.task_id, candidate.candidate_id, repeats, run_id))
        assert (task_dir / spec.test_dir).is_dir() and base_dir.name == spec.task_id
        o = unexpected.get(candidate.candidate_id, "pass" if candidate.origin.value == "reference" else "task_failure")
        checks = [CheckResult(check_id=c.check_id, status="passed" if o == "pass" or i else "failed")
                  for i, c in enumerate(spec.checks)]
        return VerificationResult(run_id=run_id, task_id=spec.task_id, verifier_id=spec.verifier_id,
                                  candidate_id=candidate.candidate_id, outcome=Outcome(o), reward=float(o == "pass"),
                                  checks=checks, diagnostics=[] if o == "pass" else ["a check failed"],
                                  started_at="2026-12-23T00:00:00+00:00", finished_at="2026-12-23T00:00:01+00:00",
                                  wall_s=1.0, harness_version=docker_runner.HARNESS_VERSION)

    return verify


def test_the_smoke_runs_pairs_are_each_tasks_reference_and_its_no_op_outside_the_pool(pool):
    pairs = bench.smoke_candidates(REPO, pool, pool.tasks)
    assert [(t, kind, c.candidate_id) for t, kind, c in pairs] == [
        (t, kind, f"{t}-reference" if kind == "reference" else f"{t}-noop-eval")
        for t in pool.tasks for kind in ("reference", "noop")]
    for t, kind, c in pairs:
        if kind == "noop":
            assert c.origin.value == "noop" and c.patch == "" and (t, c.candidate_id) not in pool.known()
        else:
            assert c is pool.candidates[(t, c.candidate_id)]


def test_a_smoke_run_grades_each_reference_and_no_op_once_says_how_each_went_and_writes_nothing(tmp_path, monkeypatch,
                                                                                               capsys):
    _ready(monkeypatch)
    monkeypatch.setattr(docker_runner, "build_env_image", lambda reqs, cache_dir: ("tc-env:fake", "sha256:fake"))
    calls: list = []
    monkeypatch.setattr(docker_runner, "verify_candidate", _smoke_grader(calls))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))  # where the staged copy goes
    tasks = ("CS-02", "CS-04")
    main(["bench", "--baseline", "full_plain", "--smoke", "--tasks", *tasks])
    captured = capsys.readouterr()
    printed = json.loads(captured.out)
    assert printed["ok"] is True and printed["smoke"] is True and printed["note"] == bench.SMOKE_NOTE
    assert printed["name"] == "baseline C3 full_plain"
    assert printed["tasks"] == {t: {
        "reference": {"candidate_id": f"{t}-reference", "outcome": "pass", "decision": "pass", "expected": "pass",
                      "as_expected": True},
        "noop": {"candidate_id": f"{t}-noop-eval", "outcome": "task_failure", "decision": "reject",
                 "expected": "reject", "as_expected": True}} for t in tasks}
    assert calls == [(t, c, 1, "bench-smoke-fresh-v1") for t in tasks for c in (f"{t}-reference", f"{t}-noop-eval")]
    assert captured.err.splitlines() == [line for t in tasks for line in (
        f"{t} reference {t}-reference: pass, as expected",
        f"{t} no-op {t}-noop-eval: reject (task_failure), as expected")]
    assert list((tmp_path / "tmp").iterdir()) == []  # the staged copy is removed, and nothing else was written
    # a pair that is not as expected: exit status 1, with the checks that did not pass
    calls.clear()
    monkeypatch.setattr(docker_runner, "verify_candidate",
                        _smoke_grader(calls, {"CS-04-reference": "task_failure", "CS-04-noop-eval": "pass"}))
    with pytest.raises(SystemExit) as e:
        main(["bench", "--baseline", "full_plain", "--smoke", "--tasks", "CS-04"])
    assert e.value.code == 1
    captured = capsys.readouterr()
    printed = json.loads(captured.out)
    ref, noop = printed["tasks"]["CS-04"]["reference"], printed["tasks"]["CS-04"]["noop"]
    frozen = load(REPO / "tasks" / "CS-04" / "verifiers" / "full_plain" / "spec.json", VerifierSpec)
    assert printed["ok"] is False and ref["as_expected"] is False and noop["as_expected"] is False
    assert ref["checks_not_passed"] == [frozen.checks[0].check_id] and ref["diagnostics"] == ["a check failed"]
    assert noop["decision"] == "pass" and noop["checks_not_passed"] == [] and noop["diagnostics"] == []
    assert captured.err.splitlines() == [
        "CS-04 reference CS-04-reference: reject (task_failure), NOT AS EXPECTED: a verifier should pass it",
        "CS-04 no-op CS-04-noop-eval: pass, NOT AS EXPECTED: a verifier should reject it"]
    assert list((tmp_path / "tmp").iterdir()) == []


def test_a_smoke_run_is_refused_with_options_that_write_or_repeat_and_stops_cleanly(tmp_path, monkeypatch):
    for extra in (["--out", str(tmp_path / "o")], ["--check"], ["--repeats", "2"]):
        with pytest.raises(SystemExit, match="bench refused: --smoke grades each pair once and writes nothing"):
            main(["bench", "--baseline", "full_plain", "--smoke", *extra])
    _ready(monkeypatch)
    monkeypatch.setattr(docker_runner, "build_env_image", lambda reqs, cache_dir: ("tc-env:fake", "sha256:fake"))

    def stopped(**kw):
        raise RuntimeError("docker: Error response from daemon: no space left on device")

    monkeypatch.setattr(docker_runner, "verify_candidate", stopped)
    with pytest.raises(bench.BenchError, match="CS-04 CS-04-reference: grading stopped .*no space left on device.*"
                                               "nothing was written"):
        bench.smoke(REPO, baseline="full_plain", tasks=["CS-04"], cache_dir=tmp_path / "cache")
    monkeypatch.setattr(docker_runner, "HARNESS_VERSION", "tc-harness/0.0.0")
    with pytest.raises(SystemExit, match="bench refused: this sandbox harness is tc-harness/0.0.0"):
        main(["bench", "--baseline", "full_plain", "--smoke"])
    assert not (tmp_path / "o").exists()


# ---------------------------------------------------------------------------
# What the guide says about the export, the smoke run and the files
# ---------------------------------------------------------------------------


def test_the_guides_c3_example_gives_c3s_published_rates(tmp_path, capsys):
    guide = _guide()
    export, outcomes = tmp_path / "tc-pool-c3", tmp_path / "c3-outcomes.csv"
    for command in (".venv/bin/tracecontract bench-pool --out /tmp/tc-pool-c3",
                    ".venv/bin/tracecontract bench-score --outcomes /tmp/c3-outcomes.csv --name C3"):
        assert f"```bash\n{command}\n```" in guide
    main(["bench-pool", "--out", str(export)])
    capsys.readouterr()
    code = block_after("Then write C3's recorded outcome", "python")
    assert code.count("/tmp/tc-pool-c3/") == 1 and code.count("/tmp/c3-outcomes.csv") == 1
    code = code.replace("/tmp/tc-pool-c3/", f"{export}/").replace("/tmp/c3-outcomes.csv", str(outcomes))
    subprocess.run([sys.executable, "-c", code], cwd=REPO, check=True)  # from the repository's root, as the guide says
    main(["bench-score", "--outcomes", str(outcomes), "--name", "C3", "--n-boot", "200"])
    printed = json.loads(capsys.readouterr().out)
    shown = json.loads(block_after(".venv/bin/tracecontract bench-score --outcomes /tmp/c3-outcomes.csv --name C3",
                                   "json"))
    assert printed["name"] == "C3" and printed["submission"] == shown == printed["published"]["C3 full_plain"]


def test_the_guides_complete_outcomes_file_scores_as_the_published_c3(tmp_path, capsys):
    """The guide's two records alone are refused (every pool attempt needs an outcome); the block after them writes
    C3's column of the attempts table as a complete outcomes file, and its score is the one the guide states."""
    sample = tmp_path / "two.csv"
    sample.write_text(block_after("The header and two records of such a file", "text"), encoding="utf-8")
    with pytest.raises(SystemExit, match=r"no outcome for 77 of the 79 pool candidates"):
        main(["bench-score", "--outcomes", str(sample), "--name", "my-verifier"])
    block = block_after("this writes C3's column as a complete outcomes file", "bash")
    script = re.search(r"<<'EOF'\n(.*?)\nEOF\n", block, re.DOTALL).group(1)
    first, *_, last = block.splitlines()
    outcomes, out = tmp_path / "my-outcomes.csv", tmp_path / "score-my-verifier"
    assert first == ".venv/bin/python - > /tmp/my-outcomes.csv <<'EOF'"
    assert last == (".venv/bin/tracecontract bench-score --outcomes /tmp/my-outcomes.csv --name my-verifier "
                    "--out /tmp/score-my-verifier")
    written = subprocess.run([sys.executable, "-"], input=script, cwd=REPO, capture_output=True, text=True, check=True)
    outcomes.write_text(written.stdout, encoding="utf-8")
    main(["bench-score", "--outcomes", str(outcomes), "--name", "my-verifier", "--out", str(out), "--n-boot", "200"])
    printed = json.loads(capsys.readouterr().out)
    mine = printed["submission"]
    assert mine == printed["published"]["C3 full_plain"] and (out / "score.json").is_file()
    fa, fr, refs = (mine[k].split(" ")[0] for k in ("false_acceptance", "false_rejection", "reference_solutions_passed"))
    assert (f"Its `submission` entry is the published C3's: false acceptance {fa}, false rejection {fr}, and "
            f"{refs} reference solutions passed.") in " ".join(_guide().split())


def test_the_guides_numbers_on_the_export_are_the_records(pool):
    text = " ".join(_guide().split())
    n = len(pool.rows) + len(pool.references)
    assert (f"one entry for each of the {n} candidates that `bench-score` reads: the {len(pool.rows)} analysed "
            f"attempts and the {len(pool.references)} reference solutions") in text
    assert "`--blind` hides the ids, and only the ids" in text and "(`-u1-` or `-final-`)" in text
    assert "Blinding protects honest use only: the patches are public in this repository" in text


def test_the_guides_example_of_a_diff_that_shows_its_variant_is_the_pools(pool):
    """A blinded export hides the ids only: in CS-01 the graded diffs of the u1 attempts edit README.md, and those of
    the final attempts mostly do not, as the guide says."""
    edits: dict[str, list[bool]] = {"u1": [], "final": []}
    for r in pool.rows:
        if r.task_id == "CS-01":
            variant = re.search(r"-fresh-[AB]-(u1|final)-\d+$", r.candidate_id).group(1)
            report = filter_patch(pool.candidates[(r.task_id, r.candidate_id)].patch)[1]
            edits[variant].append("README.md" in report.accepted_paths)
    u1, final = (sum(edits[v]) for v in ("u1", "final"))
    assert (len(edits["u1"]), len(edits["final"]), u1, final) == (10, 10, 10, 1)
    words = {1: "1", 10: "all 10"}
    assert (f"In CS-01, {words[u1]} `u1` attempts edit `README.md` in their graded diffs, and {words[final]} of the "
            f"{len(edits['final'])} `final` attempts does.") in " ".join(_guide().split())


def test_every_command_of_the_guides_bash_blocks_runs_the_installed_command():
    """A reader copies the guide's commands into a shell where the virtual environment is not active: each runs
    ``.venv/bin/tracecontract`` (the README's install), never a bare ``tracecontract``."""
    lines = [line for block in re.findall(r"```bash\n(.*?)```", _guide(), re.DOTALL) for line in block.splitlines()]
    runs = [line for line in lines if re.search(r"(^|[;&|] *)(\S*/)?tracecontract ", line)]
    assert runs and all(".venv/bin/tracecontract " in line for line in runs), runs
    assert not [line for line in lines if re.search(r"(^|[;&|(] *)tracecontract ", line)]


def _run_rows(run: str) -> list[dict]:
    return [json.loads(x) for x in (RUNS / run / "results.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]


def test_the_guides_account_of_the_published_verifiers_smoke_pairs_is_the_records():
    hashes = {}
    for run in ("pilot-v0.3.3", "pilot-v0.3.5-regrade", bench.POOL):
        m = json.loads((RUNS / run / "manifest.json").read_text(encoding="utf-8"))
        hashes[run] = {(t["task_id"], c): v["content_sha256"] for t in m["tasks"] for c, v in t["verifiers"].items()
                       if v["condition"] in bench.PUBLISHED}
        rows = [r for r in _run_rows(run) if r["verifier_id"] in bench.PUBLISHED]
        noops = [r for r in rows if r["candidate_id"].endswith("-noop-eval")]
        refs = [r for r in rows if r["candidate_id"].endswith("-reference")]
        if run == bench.POOL:
            assert noops == []  # fresh-v1 graded no no-op
        else:
            assert len(noops) == 6 * 4 and all(r["outcome"] != "pass" for r in noops), run
        assert len(refs) == 6 * 4
        rejected = sorted((r["verifier_id"], r["candidate_id"]) for r in refs if r["outcome"] != "pass")
        assert rejected == [("initial_audited", "CS-01-reference"), ("initial_plain", "CS-01-reference")], run
    assert len(hashes[bench.POOL]) == 6 * 4
    assert hashes["pilot-v0.3.3"] == hashes["pilot-v0.3.5-regrade"] == hashes[bench.POOL]  # the same frozen tests
    assert (bench.SHORT["initial_plain"], bench.SHORT["initial_audited"]) == ("C1", "C2")
    text = " ".join(_guide().split())
    assert ("the six published verifiers rejected every no-op in the construction pilot (`pilot-v0.3.3`) and in its "
            "re-grading (`pilot-v0.3.5-regrade`), which graded the same frozen tests as `fresh-v1`; `fresh-v1` graded "
            "no no-op") in text
    assert ("C1 and C2 rejected CS-01's reference solution in all three runs, and the other four passed every "
            "reference solution") in text


def test_the_guides_file_formats_are_the_generated_schemas():
    guide = _guide()
    for name, (model, _) in bench.SCHEMAS.items():
        shown = model.__name__ if model.__module__ == bench.__name__ else f"{model.__module__}.{model.__name__}"
        assert re.search(rf"^\| .* \| `{re.escape(name)}` \| `{re.escape(shown)}` \|$", guide, re.MULTILINE), name
    assert "`tracecontract bench-schemas --check`, a step of `scripts/check_all.py`" in " ".join(guide.split())


@pytest.mark.parametrize("doc", ["docs/benchmark.md", "docs/bench/README.md"])
def test_the_prose_keeps_its_width_and_its_code_spans_whole(doc):
    code = False
    for n, line in enumerate((REPO / doc).read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("```"):
            code = not code
            continue
        if code or line.startswith("|"):
            continue
        assert len(line) <= bench.GUIDE_WIDTH, (doc, n)
        assert line.count("`") % 2 == 0, (doc, n)  # a code span is never split across lines
