"""Command-line interface: ``tracecontract <command> ...`` (also ``python -m tracecontract``).

Commands print JSON to stdout so that they can be scripted and recorded.

The commands read and write the files of the repository at ``REPO``, which ``roots.repo_root`` finds when the
package is imported: ``TRACECONTRACT_REPO``, else the checkout the package is imported from, else the nearest clone
at or above the working directory. Without one, every command that reads the repository refuses (``main``).

A task's base snapshot is looked up where its population keeps it (:func:`_snapshot_root`, which follows
``roots.snapshot_root``): ``snapshots/<id>`` for the controlled tasks, ``data/natural/snapshots/<id>`` for a
natural PR-review task, as its provenance records it. ``SNAPSHOTS`` stays for the scripts that import it.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

from . import roots
from .schemas import (
    CONSTRUCTED_ORIGINS, Candidate, CandidateOrigin, ContractVariant, GenerationRecord, Isolation, Label, LabelerKind,
    Population, Session, Split, TaskContract, TaskManifest, VerifierCondition, VerifierSpec, sha256_text,
)
from .store import dump, load

REPO = roots.REPO  # roots.repo_root(), as found when the package was imported
CACHE = Path.home() / ".cache" / "tracecontract"
SNAPSHOTS = REPO / "snapshots"


def _out(obj) -> None:
    if hasattr(obj, "model_dump"):
        obj = obj.model_dump(mode="json")
    print(json.dumps(obj, indent=2, sort_keys=True, default=str))


def _problem(exc: BaseException) -> str:
    """An error met while reading an input, on one line: a pydantic validation error's model and first problems
    (``field: message``; a file that is not JSON is one such problem), else the exception's message with its white
    space joined, else the name of its type."""
    from pydantic import ValidationError

    if isinstance(exc, ValidationError):
        errors = exc.errors(include_url=False)
        parts = [": ".join(x for x in (".".join(map(str, e.get("loc") or ())), str(e.get("msg") or "")) if x)
                 for e in errors[:3]]
        more = f" (and {len(errors) - 3} more)" if len(errors) > 3 else ""
        return f"{exc.title}: {'; '.join(parts)}{more}"
    return " ".join(str(exc).split()) or type(exc).__name__


def _failed_step(exc: BaseException) -> str:
    """A failed external step on one line: the command, its exit status and the line of its error output that names
    the cause (the first that starts with ``fatal:`` or ``error:``, as git writes it, else the last), or the time limit
    it exceeded; any other error as :func:`_problem` gives it."""
    import shlex
    import subprocess

    if isinstance(exc, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
        cmd = shlex.join(map(str, exc.cmd)) if isinstance(exc.cmd, (list, tuple)) else str(exc.cmd)
        if isinstance(exc, subprocess.TimeoutExpired):
            return f"`{cmd}` did not finish within {exc.timeout:.0f} s"
        out = exc.stderr or exc.output or ""
        out = out.decode(errors="replace") if isinstance(out, bytes) else str(out)
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        cause = next((ln for ln in lines if ln.lower().startswith(("fatal:", "error:"))), lines[-1] if lines else "")
        return f"`{cmd}` exited with status {exc.returncode}" + (f" ({cause})" if cause else "")
    return _problem(exc)


def _task(task_dir: str, command: str) -> tuple[Path, TaskManifest]:
    """The task directory and its manifest; ``command`` is refused on one line when the directory or its ``task.json``
    is missing, or the manifest cannot be read."""
    t = Path(task_dir).resolve()
    if not (t / "task.json").is_file():
        why = "does not exist" if not t.exists() else "is not a directory" if not t.is_dir() else "holds no task.json"
        raise SystemExit(f"{command} refused: {task_dir} {why}; give a task directory, e.g. tasks/CS-04")
    try:
        return t, load(t / "task.json", TaskManifest)
    except (OSError, ValueError) as exc:  # unreadable, not JSON, or not a task manifest (a pydantic ValidationError)
        raise SystemExit(f"{command} refused: {t / 'task.json'} cannot be read as a task manifest: {_problem(exc)}") from None


def _out_file_problem(out: Path, *, makes_parents: bool = False) -> str | None:
    """Why a file cannot be written at ``out`` (``--out`` of a command that writes one file); ``None`` if it can. A
    command whose writer makes the missing parent directories (``store.dump``) passes ``makes_parents``."""
    if out.is_dir():
        return f"--out {out} is a directory; give the path of a file"
    parent = out.absolute().parent
    if not makes_parents and not parent.is_dir():
        return f"the directory of --out {out} does not exist"
    first = next((d for d in (parent, *parent.parents) if d.exists()), None)  # the nearest existing ancestor
    if first is not None and not first.is_dir():
        return f"--out {out} lies under {first}, which is not a directory"
    return None


def _snapshot_root(tdir: Path) -> Path:
    """The directory that holds the task's base snapshot (``<root>/<task id>``), as ``roots.snapshot_root`` decides it.

    A natural PR-review task: the root its provenance records (``data/natural/snapshots``) under the repository
    ``REPO``; any other task: ``SNAPSHOTS`` (``<repo>/snapshots``, which is ``roots.snapshot_root``'s answer for it).
    """
    if not roots.is_natural_pr(tdir):
        return SNAPSHOTS
    try:
        return roots.snapshot_root(tdir, repo=REPO)
    except roots.RootError as exc:
        raise SystemExit(f"{tdir.name}: {exc}") from None


def _rebuild_hint(tdir: Path, given: str | None = None) -> str:
    """How the task's base snapshot is (re)built; ``given`` is the task as the command line named it."""
    if roots.is_natural_pr(tdir):
        return "a natural PR-review task's base is built by `tracecontract compile-pr-task`"
    return f"run `tracecontract snapshot {given or tdir}` first"


# build-verifier's run flags, as the keys of a generation-record file in that form (``--generation-record``).
_RUN_FIELDS = ("run_id", "config", "prompt_sha256", "started_at", "ended_at", "wall_s", "tool_calls", "run_record", "turns",
               "tokens", "notes")


def _read_generation_record(path: str) -> tuple[GenerationRecord | None, list[str]]:
    """The generation record in ``path`` and what keeps it from being complete (``verifier.generation_record_problems``).

    The file holds one JSON object: a :class:`GenerationRecord` as ``build-verifier`` stores it in a spec
    (``generator``, ``run_id``, ``prompt_sha256``, ``created_at``, ``budget``, ``notes``), or the run fields of
    ``build-verifier``'s flags (``run_id``, ``config``, ``prompt_sha256``, ``started_at``, ``ended_at``, ``wall_s``,
    ``tool_calls``, ``run_record``, ``turns`` or ``tokens``, ``notes``).
    """
    from .verifier import generation_record, generation_record_problems

    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, [f"{path} is not a readable JSON file ({type(exc).__name__})"]
    if not isinstance(raw, dict):
        return None, [f"{path} does not hold a JSON object"]
    try:
        if "config" in raw and "generator" not in raw:  # the flags' form
            unknown = sorted(set(raw) - set(_RUN_FIELDS))
            if unknown:
                return None, [f"{path}: unknown keys {unknown} (the run fields are {', '.join(_RUN_FIELDS)})"]
            rec = generation_record(**{k: raw.get(k) for k in _RUN_FIELDS if k != "notes"}, notes=str(raw.get("notes") or ""))
        else:
            rec = GenerationRecord.model_validate(raw)
    except ValueError as exc:  # an incomplete record of the flags' form, or a pydantic ValidationError
        return None, [" ".join(str(exc).split())[:600] or type(exc).__name__]
    return rec, generation_record_problems(rec)


def _complete_generation_record(path: str | None, command: str, *, required_for: str | None = None) -> GenerationRecord | None:
    """The complete generation record in ``path``; ``None`` without one, unless ``required_for`` says why one is needed.

    An incomplete record, or a missing one where it is required, refuses the command before anything is written."""
    if path is None:
        if required_for:
            raise SystemExit(f"{command} refused, nothing written: {required_for} needs the generation record of the agent "
                             "run that made it (--generation-record FILE; protocol §15.6)")
        return None
    rec, problems = _read_generation_record(path)
    if rec is None or problems:
        raise SystemExit(f"{command} refused, nothing written: {path}: incomplete generation record: " + "; ".join(problems))
    return rec


def _record(path: Path, model, command: str):
    """``store.load`` of a record that ``command`` reads; refused on one line that names the file."""
    try:
        return load(path, model)
    except (OSError, ValueError) as exc:  # missing, not JSON, or not the model (a pydantic ValidationError)
        raise SystemExit(f"{command} refused: {path} cannot be read as a {model.__name__}: {_problem(exc)}") from None


def _spec_path(tdir: Path, vid: str) -> Path:
    return tdir / "verifiers" / vid / "spec.json"


def _spec(tdir: Path, m: TaskManifest, vid: str, command: str) -> tuple[Path, VerifierSpec]:
    """The path and the spec of the task's verifier ``vid``; ``command`` is refused on one line without one."""
    sp = _spec_path(tdir, vid)
    if not sp.is_file():
        have = sorted(p.parent.name for p in (tdir / "verifiers").glob("*/spec.json"))
        raise SystemExit(f"{command} refused: {m.task_id} has no verifier {vid!r} (no verifiers/{vid}/spec.json); its "
                         f"verifiers: {', '.join(have) or 'none'}")
    try:
        return sp, load(sp, VerifierSpec)
    except (OSError, ValueError) as exc:  # a pydantic ValidationError is a ValueError
        raise SystemExit(f"{command} refused: {sp} cannot be read as a verifier spec: {_problem(exc)}") from None


def _candidate(tdir: Path, m: TaskManifest, cid: str, command: str) -> Candidate:
    for p in m.candidates:
        try:
            c = load(tdir / p, Candidate)
        except (OSError, ValueError) as exc:  # missing, not JSON, or not a candidate (a pydantic ValidationError)
            raise SystemExit(f"{command} refused: {tdir / p} cannot be read as a candidate: {_problem(exc)}") from None
        if c.candidate_id == cid:
            return c
    raise SystemExit(f"{command} refused: unknown candidate {cid} (not among the {len(m.candidates)} candidates that "
                     f"{m.task_id}'s task.json registers)")


def cmd_snapshot(a) -> None:
    """Rebuild a task's base snapshot from its pinned source; refused for a natural PR-review task, whose base comes from
    the PR's commits (``tracecontract compile-pr-task``)."""
    import subprocess

    from .tasks import rebuild_snapshot, verify_snapshot

    tdir, m = _task(a.task, "snapshot")
    if m.population == Population.natural_pr_review:
        raise SystemExit(f"snapshot refused: {m.task_id} is a natural PR-review task; its base snapshot is built from the PR's "
                         f"commits into {_snapshot_root(tdir)} by `tracecontract compile-pr-task` (never from the pinned "
                         "source)")
    root = _snapshot_root(tdir)

    def matches() -> bool | None:  # None: the task's snapshot.json cannot be read
        try:
            return verify_snapshot(tdir, root)
        except (OSError, ValueError):
            return None

    try:
        dest = rebuild_snapshot(m, root, CACHE)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:  # git could not fetch or export the source
        dest = root / m.task_id
        state = "still matches its record" if dest.is_dir() and matches() else "is missing or does not match its record"
        raise SystemExit(f"snapshot failed: {_failed_step(exc)}, rebuilding {m.task_id} from "
                         f"{m.snapshot_source.repo_url} at {m.snapshot_source.commit[:12]}; the snapshot at {dest} "
                         f"{state}") from None
    _out({"task_id": m.task_id, "snapshot_dir": str(dest), "manifest_matches": matches()})


def cmd_lint(a) -> None:
    from .verifier import lint_process_separated

    if not Path(a.test_dir).is_dir():
        raise SystemExit(f"lint-tests refused: {a.test_dir} is not a directory")
    issues = lint_process_separated(Path(a.test_dir))
    _out({"issues": [i.__dict__ for i in issues], "ok": not issues})
    sys.exit(0 if not issues else 1)


def cmd_build_verifier(a) -> None:
    """Build a verifier spec; record it only with a complete generation record (B1, the repository's tests, needs none).

    The record comes from the run flags (``--gen-run-id`` ...) or from ``--generation-record FILE``, never from both."""
    import ast

    from .verifier import build_spec, generation_record, lint_process_separated, requirement_map_from_tests

    tdir, m = _task(a.task, "build-verifier")
    vdir = tdir / "verifiers" / a.verifier_id
    tests = vdir / a.test_subdir
    iso = Isolation(a.isolation)
    cond = VerifierCondition(a.condition)
    sp = _spec_path(tdir, a.verifier_id)
    if not tests.resolve().is_relative_to(tdir):
        raise SystemExit(f"build-verifier refused, nothing recorded: the test directory {tests} is outside the task "
                         f"directory {tdir}")
    if not tests.is_dir():
        raise SystemExit(f"build-verifier refused, nothing recorded: no test directory at {tests} (--test-subdir "
                         f"{a.test_subdir} of verifiers/{a.verifier_id})")
    if not a.dry_run and sp.exists() and _spec(tdir, m, a.verifier_id, "build-verifier")[1].frozen:
        raise SystemExit(f"build-verifier refused: {a.verifier_id} is frozen; build a new version under a new verifier id")
    run = dict(run_id=a.gen_run_id, config=a.config, prompt_sha256=a.prompt_sha256, started_at=a.started_at,
               ended_at=a.ended_at, wall_s=a.wall_s, tool_calls=a.tool_calls, run_record=a.run_record, turns=a.turns,
               tokens=a.tokens)
    if a.generation_record and any(v is not None for v in run.values()):
        raise SystemExit("build-verifier refused, nothing recorded: give the generation record either as --generation-record "
                         "FILE or as the run flags (--gen-run-id ...), not both")
    need = cond != VerifierCondition.repo_tests  # B1 is the repository's own tests: no agent run wrote them
    gen, record = None, "not needed (repository tests)"
    refusal = (f"build-verifier refused, nothing recorded: {a.verifier_id}: {{}}. A generated verifier needs the record of "
               "the run that wrote it; --dry-run builds and lints without recording")
    if a.generation_record:
        loaded, problems = _read_generation_record(a.generation_record)
        if loaded is not None and not problems:
            gen, record = loaded, "complete"
        else:
            record = "incomplete generation record: " + "; ".join(problems)
            if not a.dry_run:
                raise SystemExit(refusal.format(record))
    elif need or any(v is not None for v in run.values()):
        try:
            gen, record = generation_record(**run), "complete"
        except ValueError as exc:
            record = str(exc)
            if not a.dry_run:
                raise SystemExit(refusal.format(record)) from None
    check_ids = None
    if a.check_ids:
        try:
            check_ids = json.loads(Path(a.check_ids).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:  # unreadable, or not JSON
            raise SystemExit(f"build-verifier refused, nothing recorded: --check-ids {a.check_ids} cannot be read as "
                             f"JSON: {_problem(exc)}") from None
        if not isinstance(check_ids, list) or not all(isinstance(i, str) for i in check_ids):
            raise SystemExit(f"build-verifier refused, nothing recorded: --check-ids {a.check_ids} does not hold a JSON "
                             "list of check ids")
    for f in sorted(tests.rglob("test_*.py")):  # the files that build_spec parses, read here to name a broken one
        try:
            ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        except SyntaxError as exc:
            raise SystemExit(f"build-verifier refused, nothing recorded: {f}, line {exc.lineno}: {exc.msg}") from None
        except (OSError, ValueError) as exc:  # unreadable, or not UTF-8
            raise SystemExit(f"build-verifier refused, nothing recorded: {f} cannot be read: {_problem(exc)}") from None
    spec = build_spec(verifier_id=a.verifier_id, task_id=m.task_id, condition=cond,
                      test_dir=tests, task_dir=tdir, isolation=iso, contract_id=a.contract_id,
                      requirement_map=requirement_map_from_tests(tests) if iso == Isolation.process_separated else {},
                      generation=gen, check_ids=check_ids, require_generation=need and not a.dry_run)
    issues = lint_process_separated(tests) if iso == Isolation.process_separated else []
    rel = f"verifiers/{a.verifier_id}/spec.json"
    if not a.dry_run:
        dump(spec, sp)
        if a.sidecar:  # register beside the task, never in a frozen task.json (protocol §15.5)
            from .evaluate import EXTRA_VERIFIERS, extra_verifier_paths
            have = extra_verifier_paths(tdir)
            if rel not in have and rel not in m.verifiers:
                (tdir / EXTRA_VERIFIERS).write_text(json.dumps(
                    {"verifiers": have + [rel],
                     "note": "label-support verifiers added after the task's files were frozen; "
                             "evaluate includes them only with --with-extra-verifiers"}, indent=2) + "\n", encoding="utf-8")
        elif rel not in m.verifiers:
            dump(m.model_copy(update={"verifiers": m.verifiers + [rel]}), tdir / "task.json")
    _out({"spec": rel, "recorded": not a.dry_run, "generation_record": record, "n_checks": len(spec.checks),
          "unmapped_checks": [c.check_id for c in spec.checks if not c.requirement_ids], "lint": [i.__dict__ for i in issues]})


def _image(tdir: Path, m: TaskManifest, command: str) -> str:
    """The tag of the image that the task is graded or run in.

    A natural PR-review task's image is only looked up, never built, and must have the id that its ``snapshot.json``
    records (``evaluate.find_image``), so no command grades it in a rebuilt image; any other task's image is built when
    it is missing (``docker_runner.build_env_image``), as before."""
    if m.population != Population.natural_pr_review:
        from .sandbox.docker_runner import build_env_image

        return build_env_image(m.env_requirements, CACHE / "images")[0]
    from . import evaluate
    from .schemas import Snapshot

    try:
        return evaluate.find_image(m, load(tdir / (m.snapshot or "snapshot.json"), Snapshot), CACHE / "images")[0]
    except evaluate.RunRefused as exc:
        raise SystemExit(f"{command} refused: {exc}") from None


def _grader(tdir: Path, m: TaskManifest, command: str = "grade"):
    from .sandbox.docker_runner import verify_candidate
    from .tasks import verify_snapshot

    root = _snapshot_root(tdir)
    if not (root / m.task_id).is_dir() or not verify_snapshot(tdir, root):
        raise SystemExit(f"{command} refused: base snapshot missing or modified at {root / m.task_id}; "
                         f"{_rebuild_hint(tdir)}")
    tag = _image(tdir, m, command)

    def grade(spec: VerifierSpec, cand: Candidate, repeats: int = 1):
        return verify_candidate(image=tag, base_dir=root / m.task_id, spec=spec, task_dir=tdir, candidate=cand,
                                run_id="adhoc", repeats=repeats, candidate_pythonpath=m.candidate_pythonpath,
                                repo_test_args=m.repo_test_args)
    return grade


# What a command has done when an image build fails: images are built before anything is graded, run or written.
_AFTER_A_FAILED_BUILD = {"grade": "nothing was graded or written", "audit": "nothing was graded or recorded",
                         "evaluate": "nothing was written to the run directory, since the images are built before it",
                         "sandbox-python": "nothing was run", "sandbox-pytest": "nothing was run"}


def _image_build_failure(command: str, exc) -> str:
    """The one line of ``command``'s refusal after a failed image build (``docker_runner.ImageBuildError``): the step
    that failed with the last line of its output, what was done, and where the downloaded wheels are kept."""
    last = next((ln.strip() for ln in reversed(exc.output.splitlines()) if ln.strip()), "")
    kept = f"; the downloaded wheels stay in {exc.wheelhouse} for the next build" if exc.wheelhouse else ""
    return (f"tracecontract {command}: the image build failed: {exc.step}" + (f" ({last})" if last else "")
            + f"; {_AFTER_A_FAILED_BUILD.get(command, 'nothing was written')}{kept}")


def _quiet_stdout() -> None:
    """After a broken pipe on stdout, point stdout at the null device, so that the flush at exit raises nothing."""
    import os

    try:
        fd = sys.stdout.fileno()
    except (AttributeError, OSError, ValueError):  # not a file, e.g. a test's capture
        return
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, fd)
    os.close(null)


def _no_docker(command: str, problem: object) -> SystemExit:
    """Print one line on stderr (``command`` needs a Docker daemon, and none answers) and return the exit, status 2."""
    print(f"tracecontract {command}: no Docker daemon answers ({problem}), and grading needs one; the offline commands "
          "bench-score, analyze, report and render-session need none (docs/reproduce.md)", file=sys.stderr)
    return SystemExit(2)


def cmd_grade(a) -> None:
    from .sandbox.docker_runner import DockerUnavailable

    tdir, m = _task(a.task, "grade")
    _, spec = _spec(tdir, m, a.verifier_id, "grade")
    cand = _candidate(tdir, m, a.candidate_id, "grade")  # the inputs first: an unknown id needs no daemon to be refused
    try:
        res = _grader(tdir, m)(spec, cand, a.repeats)
    except DockerUnavailable as exc:  # before any image is built
        raise _no_docker("grade", exc) from None
    _out(res)


def cmd_audit(a) -> None:
    """Run audit:v1 and print the iteration record (``audit.iteration_output``): the findings, the runs with every check
    each candidate failed (in each run of the reference), when it was graded, what with, and the tests graded
    (``tests``: each check with a hash of its function's source and of the code it depends on).

    ``--record N`` grades the tests after N revisions again and stores the audit in the spec as the iteration after N
    revisions. It needs the N + 1 iteration records of the audit loop, iteration 0 first (``--previous FILE ...``: what
    this command printed for each iteration; the last is the loop's audit of the tests that are recorded), since a
    revision replaces the tests in place; the record then keeps every iteration's failing checks and what each revision
    added, removed and changed (decision log D62). Those records must be of distinct files and in the loop's order, all
    graded with this run's contract, audit set and candidates; every one but the last did not pass; the last graded
    the tests that this run grades; and the first of an audited verifier graded a copy of its plain verifier's tests
    (``audit.read_loop``, protocol §4). Every refusal comes before anything is graded or written."""
    import hashlib
    from datetime import datetime, timezone

    from .audit import (
        REFERENCE_REPEATS, STARTS_FROM, AuditInputs, AuditRecordError, iteration_output, read_loop, run_audit, suite_snapshot,
    )

    def refuse(why: str) -> SystemExit:
        return SystemExit(f"audit refused, nothing graded or recorded: {why}")

    graded_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    tdir, m = _task(a.task, "audit")
    sp, spec = _spec(tdir, m, a.verifier_id, "audit")
    if a.contract and a.contract not in m.contracts:
        raise refuse(f"{m.task_id} has no {a.contract!r} contract (its contracts: {', '.join(m.contracts) or 'none'})")
    cpath = tdir / m.contracts[a.contract] if a.contract else None
    if cpath is not None and not cpath.is_file():
        raise refuse(f"the {a.contract} contract of {m.task_id} is not at {cpath} (sealed or missing)")
    contract = load(cpath, TaskContract) if cpath is not None else None
    dev = [_record(tdir / p, Candidate, "audit") for p in m.candidates]
    dev = [c for c in dev if c.split == Split.dev and (not a.only or c.candidate_id in a.only)]
    if a.audit_set:
        dev = [c for c in dev if c.candidate_id.startswith(m.task_id + "-noop") or c.origin.value == "reference"
               or a.audit_set in c.produced_by]
    dev_ids = [c.candidate_id for c in dev]
    previous = getattr(a, "previous", None) or []
    inputs = AuditInputs(contract=a.contract or None,
                         contract_sha256=hashlib.sha256(cpath.read_bytes()).hexdigest() if cpath is not None else None,
                         audit_set=a.audit_set or None, only=sorted(set(a.only)) if a.only else None,
                         reference_repeats=REFERENCE_REPEATS)
    tests = suite_snapshot(spec, tdir)
    loop = []
    if a.record is None and previous:
        raise refuse("--previous gives the iterations of a record's audit loop, so it is read only with --record N")
    if a.record is not None:
        if a.record < 0:
            raise refuse(f"--record takes the number of revisions before this iteration, not {a.record}")
        if spec.frozen:
            raise refuse(f"{a.verifier_id} is frozen; its audit record cannot change")
        if tests.content_sha256 != spec.content_sha256:
            raise refuse(f"the test files of {a.verifier_id} changed since its spec was built; run build-verifier first, "
                         "so that the record describes the tests that are frozen")
        start = None
        plain = STARTS_FROM.get(spec.condition.value)
        if plain is not None:
            psp = _spec_path(tdir, plain)
            if not psp.is_file():
                raise refuse(f"{a.verifier_id} starts from a copy of {plain}'s tests (protocol §4), and the task has no "
                             f"{plain} spec to check iteration 0 against")
            start = (plain, load(psp, VerifierSpec).content_sha256)
        try:
            loop = read_loop(previous, task_id=m.task_id, verifier_id=spec.verifier_id, revisions=a.record, tests=tests,
                             inputs=inputs, dev_ids=dev_ids, graded_at=graded_at, start=start)
        except AuditRecordError as exc:
            raise refuse(str(exc)) from None
    rep = run_audit(spec, contract, dev, _grader(tdir, m, "audit"), task_dir=tdir, reference_repeats=REFERENCE_REPEATS)
    out = iteration_output(rep, task_id=m.task_id, verifier_id=spec.verifier_id, dev_ids=dev_ids, tests=tests,
                           inputs=inputs, graded_at=graded_at)
    if a.record is not None:
        rec = rep.to_record(iterations=a.record, dev_ids=dev_ids, tests=tests, loop=loop, graded_at=graded_at)
        dump(spec.model_copy(update={"audit": rec}), sp)
        out["record"] = rec.model_dump(mode="json")
    _out(out)


def cmd_add_candidate(a) -> None:
    """Register a candidate from a state directory (against the task's base snapshot) or a patch file.

    A patch file is stored as its bytes decoded as UTF-8, whatever the locale, so a carriage return stays (a diff of a
    file with CRLF line ends applies only with it). A file converted to CRLF as a whole (its ``diff --git`` and ``@@``
    lines end in a carriage return, which git never writes) is read with each CRLF as an LF, which gives back git's
    patch of LF files, and of CRLF files only when every LF became CRLF; a file with CR line ends only is read with each
    CR as an LF. A file that is not UTF-8 is refused.

    ``--generation-record FILE`` is kept with a constructed candidate (``CONSTRUCTED_ORIGINS``: dev attack, valid
    alternative, near miss); a natural PR-review task's constructed candidate is refused without a complete one.
    """
    from .controlled import candidate_from_state
    from .tasks import now

    tdir, m = _task(a.task, "add-candidate")
    origin = CandidateOrigin(a.origin)
    if not (a.state_dir or a.patch_file):
        raise SystemExit("add-candidate refused, nothing written: give the candidate as --state-dir DIR (a state against "
                         "the task's base snapshot) or as --patch-file FILE")
    if a.state_dir and not Path(a.state_dir).is_dir():
        raise SystemExit(f"add-candidate refused, nothing written: --state-dir {a.state_dir} is not a directory")
    if not a.state_dir and not Path(a.patch_file).is_file():
        raise SystemExit(f"add-candidate refused, nothing written: --patch-file {a.patch_file} is not a file")
    if a.generation_record and origin not in CONSTRUCTED_ORIGINS:
        raise SystemExit(f"add-candidate refused, nothing written: a generation record is kept only with a constructed "
                         f"candidate ({', '.join(sorted(o.value for o in CONSTRUCTED_ORIGINS))}), not with origin {origin.value}")
    natural = m.population == Population.natural_pr_review
    gen = None
    if origin in CONSTRUCTED_ORIGINS:
        gen = _complete_generation_record(a.generation_record, "add-candidate", required_for=(
            f"a {origin.value} candidate of the natural PR-review task {m.task_id}" if natural else None))
    labels = []
    if a.label:
        labels.append(Label(value=a.label, violated_requirements=a.violates or [], labeler=a.labeler or "construction",
                            labeler_kind=LabelerKind(a.labeler_kind), timestamp=now(), note=a.note or ""))
    if a.state_dir:
        base = _snapshot_root(tdir) / m.task_id
        if not base.is_dir():
            raise SystemExit(f"add-candidate refused, nothing written: the base snapshot of {m.task_id} is not at {base}; "
                             f"{_rebuild_hint(tdir, a.task)}")
        c = candidate_from_state(task_id=m.task_id, candidate_id=a.candidate_id, base=base,
                                 state=Path(a.state_dir), origin=origin, split=Split(a.split),
                                 produced_by=a.produced_by, description=a.description or "", labels=labels)
    else:
        try:  # the file's bytes, whatever the locale: a carriage return stays (a diff of a CRLF file needs it)
            raw = Path(a.patch_file).read_bytes()
        except OSError as exc:
            raise SystemExit(f"add-candidate refused, nothing written: --patch-file {a.patch_file} cannot be read: "
                             f"{_problem(exc)}") from None
        try:
            patch = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SystemExit(f"add-candidate refused, nothing written: --patch-file {a.patch_file} is not UTF-8 text "
                             f"(byte {raw[exc.start]:#04x} at offset {exc.start}: {exc.reason}); a candidate's patch is "
                             "stored as UTF-8") from None
        if "\n" not in patch and "\r" in patch:
            # The whole file was converted to CR line ends (classic Mac): git ends every line with a line feed.
            patch = patch.replace("\r", "\n")
        elif any(line.startswith(("diff --git ", "@@ ")) and line.endswith("\r") for line in patch.split("\n")):
            # The whole file was converted to CRLF: git ends no header or hunk line with a carriage return, so each
            # CRLF becomes an LF. That gives back git's patch of LF files, and of CRLF files only if every LF became CRLF.
            patch = patch.replace("\r\n", "\n")
        c = Candidate(candidate_id=a.candidate_id, task_id=m.task_id, origin=origin, split=Split(a.split),
                      patch=patch, patch_sha256=sha256_text(patch), produced_by=a.produced_by,
                      description=a.description or "", labels=labels)
    if gen is not None:
        c = c.model_copy(update={"generation": gen})
    rel = f"candidates/{c.candidate_id}.json"
    dump(c, tdir / rel)
    if rel not in m.candidates:
        dump(m.model_copy(update={"candidates": m.candidates + [rel]}), tdir / "task.json")
    _out({"candidate": rel, "patch_sha256": c.patch_sha256, "patch_lines": c.patch.count("\n")})


def cmd_add_stratum_candidate(a) -> None:
    """Register a candidate of a candidate stratum from a state directory; never writes task.json (protocol §15.4)."""
    from .schemas import AttemptRecord
    from .strata import StratumError, attempt_record_problems, capture_patch, register_candidate
    from .tasks import verify_snapshot

    def refuse(why: str) -> SystemExit:
        return SystemExit(f"add-stratum-candidate refused, nothing written: {why}")

    tdir, m = _task(a.task, "add-stratum-candidate")
    origin, state = CandidateOrigin(a.origin), Path(a.state_dir)
    if not state.is_dir():
        raise refuse(f"{state} is not a directory")
    root = _snapshot_root(tdir)
    if not (root / m.task_id).is_dir() or not verify_snapshot(tdir, root):
        raise refuse(f"the base snapshot of {m.task_id} is missing or modified; {_rebuild_hint(tdir, a.task)}")
    if (origin == CandidateOrigin.fresh_attempt) != bool(a.attempt_record):
        raise refuse("a fresh_attempt candidate needs --attempt-record, and only a fresh attempt takes one")
    if not (a.produced_by or a.attempt_record):
        raise refuse("--produced-by is needed for a candidate without an attempt record")
    patch, policy = capture_patch(root / m.task_id, state)
    attempt = None
    try:
        if a.attempt_record:
            raw = json.loads(Path(a.attempt_record).read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise refuse(f"{a.attempt_record} does not hold a JSON object")
            attempt = AttemptRecord.model_validate({**raw, "patch_sha256": raw.get("patch_sha256", sha256_text(patch))})
            problems = attempt_record_problems(attempt)
            if problems:
                raise refuse(f"attempt record {a.attempt_record}: " + "; ".join(problems))
        c = Candidate(candidate_id=a.candidate_id, task_id=m.task_id, origin=origin, split=Split(a.split), patch=patch,
                      patch_sha256=sha256_text(patch), description=a.description or "", attempt=attempt,
                      produced_by=a.produced_by or f"fresh-attempt:{attempt.configuration}")
        own = {load(tdir / p, Candidate).candidate_id for p in m.candidates}
        rel, what = register_candidate(tdir, a.stratum, c, own_ids=own, description=a.stratum_description or "")
    except (StratumError, ValueError, OSError) as exc:  # a pydantic ValidationError is a ValueError
        raise refuse(str(exc)) from None
    _out({"candidate": rel, "stratum_manifest": f"strata/{a.stratum}.json", "registered": what, "patch_sha256": c.patch_sha256,
          "patch_lines": patch.count("\n"), "removed_protected_paths": policy.removed_protected,
          "rejected_by_the_grader": policy.errors, "attempt_id": attempt.attempt_id if attempt else None})


def cmd_freeze(a) -> None:
    from .verifier import freeze

    tdir, m = _task(a.task, "freeze")
    sp, spec = _spec(tdir, m, a.verifier_id, "freeze")
    try:
        spec = freeze(spec, tdir)
    except ValueError as exc:  # already frozen, or the test files changed since the spec was built
        raise SystemExit(f"freeze refused, nothing written: {exc}") from None
    dump(spec, sp)
    _out({"verifier_id": spec.verifier_id, "frozen": spec.frozen, "frozen_at": spec.frozen_at,
          "content_sha256": spec.content_sha256, "checks_sha256": spec.checks_sha256})


def cmd_validate_task(a) -> None:
    """Print the task's report: its contracts checked against the session, its candidates (loading checks every patch
    hash), its verifiers' test files and check lists compared with their recorded hashes, and its base snapshot.

    Exit 1 if the snapshot, or a verifier's test files or check list, differ from their recorded hashes; a snapshot
    that is not built is reported as ``"not built"`` and does not fail the command. A record that cannot be read is
    refused on one line that names its file (:func:`_record`)."""
    from .contract import acceptance_gate, validate_contract
    from .tasks import session_for_task, verify_snapshot
    from .verifier import checks_sha256, hash_test_dir, lint_process_separated

    tdir, m = _task(a.task, "validate-task")
    report: dict = {"task_id": m.task_id, "status": m.status}
    session = session_for_task(tdir, REPO)
    root = _snapshot_root(tdir)
    report["snapshot_matches"] = verify_snapshot(tdir, root) if (root / m.task_id).exists() else "not built"
    if m.population == Population.natural_pr_review:  # its S10 outcome, S11 and PR record, as the acceptance gate reads them
        from .contract import task_gate

        report["acceptance_gate"] = task_gate(tdir, REPO).to_dict()
    report["contracts"] = {}
    for variant, p in m.contracts.items():
        if not (tdir / p).exists():
            report["contracts"][variant] = {"status": "sealed or missing", "path": p}
            continue
        c = _record(tdir / p, TaskContract, "validate-task")
        issues = validate_contract(c, session)
        ok, reasons = acceptance_gate(c, session)
        report["contracts"][variant] = {"errors": [i.__dict__ for i in issues if i.severity == "error"],
                                        "warnings": [i.__dict__ for i in issues if i.severity == "warning"],
                                        "accepted": ok, "gate_reasons": reasons}
    cands = [_record(tdir / p, Candidate, "validate-task") for p in m.candidates]  # loading validates every patch hash
    if a.show_candidates:  # coordinator only: shows origins and proposals (annotation guide, D44)
        report["candidates"] = {}
        for c in cands:
            fl = c.final_label()
            report["candidates"][c.candidate_id] = {"origin": c.origin.value, "split": c.split.value,
                                                    "human_label": fl.value if fl else None,
                                                    "proposed_label": (c.proposed_label().value if c.proposed_label() else None)}
    else:
        report["candidates"] = {"n": len(cands), "patch_hashes_valid": True,
                                "note": "per-candidate origins and labels hidden; --show-candidates (coordinator only)"}
    report["verifiers"] = {}
    for p in m.verifiers:
        s = _record(tdir / p, VerifierSpec, "validate-task")
        actual = hash_test_dir(tdir / s.test_dir)
        lint = lint_process_separated(tdir / s.test_dir) if s.isolation == Isolation.process_separated else []
        report["verifiers"][s.verifier_id] = {"condition": s.condition.value, "frozen": s.frozen,
                                              "hash_matches": actual == s.content_sha256,
                                              "checks_hash_matches": (None if s.checks_sha256 is None
                                                                      else checks_sha256(s) == s.checks_sha256),
                                              "n_checks": len(s.checks), "lint_issues": len(lint)}
    _out(report)
    mismatch = report["snapshot_matches"] is False or any(
        v["hash_matches"] is False or v["checks_hash_matches"] is False for v in report["verifiers"].values())
    sys.exit(1 if mismatch else 0)


def cmd_accept_task(a) -> None:
    """Run the task acceptance gate; set the task's status to 'accepted' only if it passes (exit 1 otherwise)."""
    from .contract import task_gate

    tdir, m = _task(a.task, "accept-task")
    gate = task_gate(tdir, REPO)
    previous = gate.status
    if gate.passed and gate.status != "accepted" and not a.dry_run:
        dump(m.model_copy(update={"status": "accepted"}), tdir / "task.json")
        gate = task_gate(tdir, REPO)
    _out({**gate.to_dict(), "previous_status": previous, "dry_run": a.dry_run})
    sys.exit(0 if gate.passed else 1)


INJECTED_HINT = ("{n} user-role {entries} read as harness text (system_injected), not as user prompts. If the "
                 "session's later user turns were delivered through the harness, as the controlled sessions' corrections "
                 "were, pass --task tasks/<id>: the task's registered scripted turns are then read as user prompts")


def _transcript_session(a, source: str, command: str) -> tuple[Session, dict, list[str]]:
    """The session of ``a.transcript`` for ``ingest`` and ``triage`` (``command``), what the output reports about
    ``--task``, and the output's warnings. A transcript that is missing, not a file, or not a transcript (no session
    id) is refused on one line.

    With ``--task``, the parser gets the scripted user turns that the task's ``task.json`` registers: user-role text
    that contains one is a user prompt even when the harness delivered it, as ``scripts/triage_controlled.py`` parses
    the controlled sessions, whose corrections arrived as harness messages. The population is then the task's unless
    ``--population`` names one, and the transcript's sha256 is compared with the trace sha256 of the task's provenance
    record; a transcript that is not the task's session, or that lacks a registered turn, gets a warning.
    """
    from .ingest.claude_code import parse_claude_code_jsonl
    from .schemas import ProvenanceRecord

    turns: tuple[str, ...] = ()
    population = a.population
    if a.task:
        if not (Path(a.task) / "task.json").is_file():
            raise SystemExit(f"{command} refused: --task {a.task}: no task.json in that directory (give a task directory, "
                             "e.g. tasks/CS-04)")
        tdir, m = _task(a.task, command)
        turns = tuple(t for t in m.scripted_turns if t.strip())
        population = population or m.population.value
    transcript = Path(a.transcript)
    if not transcript.is_file():
        raise SystemExit(f"{command} refused: the transcript {a.transcript} "
                         f"{'is not a file' if transcript.exists() else 'does not exist'}")
    try:
        s = parse_claude_code_jsonl(transcript, population=Population(population or Population.fixture.value),
                                    source=source, scripted_turns=turns)
    except (OSError, ValueError) as exc:  # unreadable, or no session id in any line (not a JSONL transcript)
        raise SystemExit(f"{command} refused: {a.transcript} cannot be read as a JSONL session transcript: "
                         f"{_problem(exc)}") from None
    if not a.task:
        return s, {}, []
    prompts = [e.text for e in s.user_prompts()]
    found = sum(any(t.strip() in p for p in prompts) for t in turns)
    prov_path = tdir / m.provenance
    recorded = load(prov_path, ProvenanceRecord).trace_sha256 if prov_path.is_file() else None
    matches = None if recorded is None else recorded == s.trace_sha256
    task = {"task_id": m.task_id, "scripted_turns_registered": len(turns), "scripted_turns_found": found,
            "transcript_matches_task": matches}
    warnings = []
    if matches is False:
        warnings.append(f"the transcript is not the session that {m.task_id} records: its sha256 differs from the trace "
                        f"sha256 of the task's provenance record ({m.provenance})")
    if found < len(turns):
        warnings.append(f"{len(turns) - found} of the {len(turns)} scripted turns that {m.task_id} registers are not in "
                        "the transcript's user turns")
    return s, task, warnings


def _injected_hint(s: Session) -> str | None:
    """:data:`INJECTED_HINT` for a session with user-role entries read as harness text, or None."""
    from .schemas import EventKind

    n = sum(e.kind == EventKind.system_injected for e in s.events)
    return INJECTED_HINT.format(n=n, entries="entry was" if n == 1 else "entries were") if n else None


def cmd_ingest(a) -> None:
    if a.out and (problem := _out_file_problem(Path(a.out), makes_parents=True)):
        raise SystemExit(f"ingest refused, nothing written: {problem}")
    s, task, warnings = _transcript_session(a, a.source, "ingest")
    if a.out:
        dump(s, a.out)
    kinds: dict[str, int] = {}
    for e in s.events:
        kinds[e.kind.value] = kinds.get(e.kind.value, 0) + 1
    prompts = [p.event_id for p in s.user_prompts()]
    if not a.task and len(prompts) <= 1 and (hint := _injected_hint(s)):
        warnings.append(f"the transcript has {len(prompts)} user prompt{'' if len(prompts) == 1 else 's'}; {hint}")
    out = {"session_id": s.session_id, "events": len(s.events), "kinds": kinds, "trace_sha256": s.trace_sha256,
           "user_prompts": prompts}
    _out({**out, **({"task": task} if task else {}), **({"warnings": warnings} if warnings else {})})


def cmd_triage(a) -> None:
    from .contract import propose_correction_events

    s, task, warnings = _transcript_session(a, "cli", "triage")
    proposals = propose_correction_events(s)
    if not a.task and not proposals and (hint := _injected_hint(s)):
        warnings.append(f"no correction proposal: corrections are looked for in the user prompts after the first; {hint}")
    out = {"session_id": s.session_id, "correction_proposals": proposals,
           "note": "rule-based proposals (high recall); not ground truth"}
    _out({**out, **({"task": task} if task else {}), **({"warnings": warnings} if warnings else {})})


def _mapping_problem(path: Path) -> str | None:
    """What is wrong with a contract mapping file (``contracts/mapping_<variant>.json`` or ``mapping2_<variant>.json``)
    in the format that :func:`tracecontract.analysis.contract_coverage` reads, or None."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # unreadable, or not JSON
        return str(exc)
    if not isinstance(raw, dict) or not isinstance(raw.get("mapper"), str):
        return "a mapping needs a mapper"
    if raw.get("mapper_kind") not in ("human", "model"):
        return "a mapping needs a mapper_kind of human or model"
    for field in ("map", "contradicts"):
        v = raw.get(field, {})
        if not isinstance(v, dict) or not all(isinstance(ids, list) and all(isinstance(i, str) for i in ids)
                                              for ids in v.values()):
            return f"{field} must map each requirement id to a list of reference requirement ids"
    return None


def cmd_schema_check(a) -> None:
    from . import schemas as S
    from .strata import StratumManifest
    from .triage import SIDECAR, read_sidecar

    kinds = {"task.json": S.TaskManifest, "provenance.json": S.ProvenanceRecord, "snapshot.json": S.Snapshot,
             "spec.json": S.VerifierSpec}
    bad = 0
    for f in a.files:
        p = Path(f)
        if not p.is_file():  # a missing path or a directory is not passed over as a file of no known kind
            bad += 1
            print(f"FAIL {f}: " + ("is not a file; give the JSON files (e.g. tasks/CS-01/*.json)" if p.exists()
                                   else "does not exist"))
            continue
        if p.parent.name == "contracts" and p.name.startswith("mapping"):  # not a contract: a mapping between contracts
            problem = _mapping_problem(p)
            bad += problem is not None
            print(f"FAIL {f}: {problem}" if problem else f"OK   {f} (contract mapping)")
            continue
        cls = kinds.get(p.name) or (S.Candidate if p.parent.name == "candidates" else
                                    S.TaskContract if p.parent.name == "contracts" else None)
        # A stratum manifest (strata/<name>.json) and a triage sidecar (triage.json) are named by their directories,
        # read from the resolved path: a bare name given in its own directory has no parent in the path as given.
        q = p.resolve()
        if cls is None and q.parent.name == "strata" and q.suffix == ".json":
            try:
                sm = load(p, StratumManifest)
                if (sm.stratum, sm.task_id) != (q.stem, q.parent.parent.name):  # as strata.load_stratum checks
                    raise ValueError(f"the manifest describes stratum {sm.stratum!r} of task {sm.task_id!r}, not "
                                     f"{q.stem!r} of {q.parent.parent.name!r} (its file name and task directory)")
                print(f"OK   {f} (StratumManifest)")
            except Exception as exc:  # noqa: BLE001 - any problem with the file is one FAIL line, as for every file
                bad += 1
                print(f"FAIL {f}: {_problem(exc)}")
            continue
        if cls is None and q.name == SIDECAR:
            try:
                read_sidecar(q.parent)  # the sidecar's task must be its directory's; its proposal a TriageProposal
                print(f"OK   {f} (TriageProposal)")
            except Exception as exc:  # noqa: BLE001 - any problem with the file is one FAIL line, as for every file
                bad += 1
                print(f"FAIL {f}: {_problem(exc)}")
            continue
        if cls is None:
            print(f"SKIP {f}")
            continue
        try:
            load(p, cls)
            print(f"OK   {f} ({cls.__name__})")
        except Exception as exc:  # noqa: BLE001
            bad += 1
            print(f"FAIL {f}: {_problem(exc)}")  # one line, as for every file
    sys.exit(1 if bad else 0)


def _proposals(path: str) -> list:
    """The requirement proposals in ``path``: a JSON list of objects, or an object with that list as ``requirements``;
    ``ValueError`` (or ``OSError``) when the file holds none."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    props = raw.get("requirements") if isinstance(raw, dict) else raw
    if not isinstance(props, list) or not all(isinstance(p, dict) for p in props):
        raise ValueError("no list of proposal objects")
    return props


def _rendered_session(session: Session, variant: ContractVariant, refuse: Callable[[str], SystemExit]) -> Session:
    """A natural PR-review session as the proposer of ``variant`` sees it: the events of its rendered thread
    (``tasks.render_session_events``), read back as a session (``tasks.session_from_events``).

    make-contract and check-proposals check a natural task's proposals on it, so they answer alike: a proposal that names
    an event the proposer was not shown (the PR body, a commit, for ``initial_only`` the review comment) is rejected by
    both. The events keep their ids, kinds, texts and order, so the contract validates on the whole session as on them.
    """
    from . import tasks

    render, read = getattr(tasks, "render_session_events", None), getattr(tasks, "session_from_events", None)
    if render is None or read is None:
        raise refuse("this tree has no tasks.render_session_events and tasks.session_from_events, so the events that a "
                     "natural PR-review proposer is shown cannot be built")
    try:
        return read(render(session, variant))
    except ValueError as exc:
        raise refuse(f"the {variant.value} thread of {session.session_id} cannot be rendered: {exc}") from None


def cmd_make_contract(a) -> None:
    """Validate recorded requirement proposals into a contract (``contract.check_proposals``) and record it.

    ``--generation-record FILE`` is stored in the contract; a natural PR-review task's contract is refused without a
    complete one. A natural PR-review task's proposals are checked on the events that the variant's proposer is shown,
    the rendered thread (:func:`_rendered_session`; the issue, and for ``full_session`` and ``reference`` the comment's
    hunk, the comment and the reviewer's replies): a proposal not introduced at one of its user turns is rejected, a
    quote from an event it does not show is unsupported, and the reference variant warns when no scored active
    requirement is introduced at a correction event. ``check-proposals`` prints the same rejections, warnings and errors
    without writing anything. Any other task's proposals are checked on its whole session, as before.
    """
    from .contract import acceptance_gate, check_proposals, render_instruction, validate_contract
    from .tasks import now, session_for_task

    def refuse(why: str) -> SystemExit:
        return SystemExit(f"make-contract refused, nothing written: {why}")

    tdir, m = _task(a.task, "make-contract")
    natural = m.population == Population.natural_pr_review
    variant = ContractVariant(a.variant)
    try:
        props = _proposals(a.proposals)
    except (OSError, ValueError) as exc:  # unreadable, not JSON, or no list of proposals
        raise refuse(f"{a.proposals} holds no proposals (a JSON list, or an object with 'requirements'): "
                     f"{_problem(exc)}") from None
    gen = _complete_generation_record(a.generation_record, "make-contract", required_for=(
        f"the {variant.value} contract of the natural PR-review task {m.task_id}" if natural else None))
    session = session_for_task(tdir, REPO)
    shown = _rendered_session(session, variant, refuse) if natural else session  # what the proposer was shown
    out = check_proposals(shown, props, proposer=a.proposer, variant=variant, natural=natural)
    c = TaskContract(contract_id=f"{m.task_id}-{variant.value}", task_id=m.task_id, session_id=session.session_id,
                     variant=variant, requirements=out.requirements, created_by=a.proposer, created_at=now(),
                     notes="; ".join(out.warnings), generation=gen)
    c = c.model_copy(update={"instruction": render_instruction(c)})
    rel = f"contracts/{variant.value}.json"
    dump(c, tdir / rel)
    dump(m.model_copy(update={"contracts": {**m.contracts, variant.value: rel}}), tdir / "task.json")
    issues = validate_contract(c, shown)  # the errors check-proposals prints; the gate reads the whole session
    ok, reasons = acceptance_gate(c, session)
    _out({"contract": rel, "n_requirements": len(c.requirements), "n_active": len(c.active()),
          "rejected_proposals": out.rejected, "warnings": out.warnings,
          "errors": [i.__dict__ for i in issues if i.severity == "error"], "gate_accepted": ok, "gate_reasons": reasons})


def cmd_check_proposals(a) -> None:
    """Check requirement proposals as ``make-contract`` would, reading only the two files named; nothing is written.

    SESSION_EVENTS is a session-events record (``tasks.render_session_events``: the ``session_events.json`` of a
    contract workspace, which holds the events of the variant's rendered thread only, and names the variant) or a whole
    session record (a task's ``session.json``). The natural PR-review rules of ``contract.check_proposals`` apply when
    its population is ``natural:pr-review``, on the events the variant's proposer is shown, as make-contract checks
    them: a session-events record's own events and variant (a ``--variant`` that is not the record's own is refused), or
    a whole natural session rendered for ``--variant``, which it then needs (:func:`_rendered_session`). A session of
    another population is checked as given: a whole session record as make-contract checks it, a session-events record
    on the events its render shows (tool texts truncated as rendered). It prints the rejected proposals, the warnings
    and the contract's validation errors as make-contract does; exit 1 if a proposal is rejected or there is an error,
    else 0.
    """
    from .contract import check_proposals, correction_event_ids, validate_contract

    def refuse(why: str) -> SystemExit:
        return SystemExit(f"check-proposals: {why}")

    try:
        data = json.loads(Path(a.session_events).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise refuse(f"{a.session_events} is not a readable JSON file ({type(exc).__name__})") from None
    events_record = isinstance(data, dict) and "format" in data
    try:
        if events_record:  # a session-events record
            try:
                from .tasks import session_from_events
            except ImportError:
                raise refuse("this tree has no tasks.session_from_events, which reads a session-events record back") from None
            session = session_from_events(data)  # it checks the record, its variant included
        else:
            session = Session.model_validate(data)
    except ValueError as exc:  # a pydantic ValidationError is a ValueError
        raise refuse(f"{a.session_events} is neither a session-events record nor a session record: "
                     f"{' '.join(str(exc).split())[:600]}") from None
    try:
        props = _proposals(a.proposals)
    except (OSError, ValueError) as exc:  # unreadable, not JSON, or no list of proposals
        raise refuse(f"{a.proposals} holds no proposals (a JSON list, or an object with 'requirements'): "
                     f"{_problem(exc)}") from None
    named = data["variant"] if events_record else a.variant
    if events_record and a.variant and a.variant != named:
        raise refuse(f"--variant {a.variant} is not the variant of the session-events record {a.session_events} ({named}), "
                     "which holds the events that the proposer of its own variant is shown")
    try:
        variant = ContractVariant(named) if named else None
    except ValueError:
        raise refuse(f"unknown contract variant {named!r}") from None
    natural = session.population == Population.natural_pr_review
    if natural and not events_record:  # a whole natural session: the events its variant's proposer is shown
        if variant is None:
            raise refuse(f"{a.session_events} is a whole natural PR-review session; give --variant, since make-contract checks "
                         "the proposals on the events of that variant's rendered thread")
        session = _rendered_session(session, variant, refuse)
    out = check_proposals(session, props, proposer=a.proposer, variant=variant, natural=natural)
    contract = TaskContract(contract_id="check-proposals", task_id="check-proposals", session_id=session.session_id,
                            variant=variant or ContractVariant.full_session, requirements=out.requirements,
                            created_by=a.proposer, created_at="1970-01-01T00:00:00+00:00")
    errors = [i.__dict__ for i in validate_contract(contract, session) if i.severity == "error"]
    _out({"rejected_proposals": out.rejected, "warnings": out.warnings, "errors": errors,
          "n_requirements": len(out.requirements), "n_active": len(contract.active()),
          "variant": variant.value if variant else None, "natural_pr_review_rules": natural,
          "correction_event_ids": correction_event_ids(session) if natural else [], "written": False})
    sys.exit(1 if out.rejected or errors else 0)


def _natural_out_problem(m: TaskManifest, out: Path) -> str | None:
    """Why a natural PR-review task's material (thread text, upstream code) may not be written to ``out``; ``None`` if it
    may, and always for another task. The ``--out`` guard of export-gen-workspace (``evaluate.private_location_problem``:
    not where a git work tree could commit it, under /home/user/ext or in a Claude session's directory, §17.4, D47), and
    ``out`` must not exist yet, so that nothing is overwritten."""
    if m.population != Population.natural_pr_review:
        return None
    from .evaluate import private_location_problem

    problem = private_location_problem(out, REPO)
    if problem is None and (out.exists() or out.is_symlink()):
        problem = f"{out} exists; a natural PR-review task's material is written only to a new path"
    return problem


def cmd_render_session(a) -> None:
    """Render a task's session as text to ``--out``. For a natural PR-review task (its pseudonymised thread) the out guard
    of :func:`_natural_out_problem` applies; nothing is written when it refuses."""
    from .tasks import render_session, session_for_task

    tdir, m = _task(a.task, "render-session")
    problem = _natural_out_problem(m, Path(a.out)) or _out_file_problem(Path(a.out))
    if problem:
        raise SystemExit(f"render-session refused, nothing written: {problem}")
    text = render_session(session_for_task(tdir, REPO), first_prompt_only=a.first_prompt_only, include_tools=not a.no_tools)
    Path(a.out).write_text(text, encoding="utf-8")
    _out({"out": a.out, "chars": len(text)})


def _sandbox_docker(tdir: Path, m: TaskManifest, state: Path, argv: list[str], timeout: float, command: str) -> dict:
    import subprocess

    tag = _image(tdir, m, command)
    cmd = ["docker", "run", "--rm", "--init", "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--memory", "2g", "--pids-limit", "256", "--read-only", "--tmpfs", "/tmp:rw,size=256m",
           "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", f"PYTHONPATH={m.candidate_pythonpath}",
           "-v", f"{state.resolve()}:/work:ro", "-w", "/work", "--user", "1001:1001", tag, *argv]
    try:  # the status is reported; the output is read as UTF-8, and a byte that is not UTF-8 becomes U+FFFD
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           check=False)
        return {"returncode": p.returncode, "stdout": p.stdout[-20000:], "stderr": p.stderr[-8000:]}
    except subprocess.TimeoutExpired:
        return {"returncode": None, "timed_out": True}


def _state_dir(path: str, command: str) -> Path:
    """The state directory of sandbox-python and sandbox-pytest, refused unless it is a directory (Docker would mount a
    missing path as a new empty directory)."""
    state = Path(path)
    if not state.is_dir():
        raise SystemExit(f"{command} refused, nothing run: the state directory {path} "
                         f"{'is not a directory' if state.exists() else 'does not exist'}")
    return state


def cmd_sandbox_python(a) -> None:
    tdir, m = _task(a.task, "sandbox-python")
    state = _state_dir(a.state_dir, "sandbox-python")
    _out(_sandbox_docker(tdir, m, state, ["python", *a.args], a.timeout, "sandbox-python"))


def cmd_sandbox_pytest(a) -> None:
    tdir, m = _task(a.task, "sandbox-pytest")
    state = _state_dir(a.state_dir, "sandbox-pytest")
    _out(_sandbox_docker(tdir, m, state, ["python", "-m", "pytest", "-p", "no:cacheprovider", *a.args], a.timeout,
                         "sandbox-pytest"))


def cmd_materialize(a) -> None:
    """Write a candidate's state (base snapshot + its graded patch) to a new directory, e.g. for human review.

    For a natural PR-review task (upstream code) the out guard of :func:`_natural_out_problem` applies; nothing is
    written when it refuses."""
    import shutil

    from .sandbox.docker_runner import prepare_workspace
    from .tasks import verify_snapshot

    tdir, m = _task(a.task, "materialize")
    out = Path(a.out)
    problem = _natural_out_problem(m, out)
    if problem:
        raise SystemExit(f"materialize refused, nothing written: {problem}")
    if out.exists():  # before the workspace is staged, so that a refusal leaves nothing behind
        raise SystemExit(f"materialize refused, nothing written: {out} exists; choose a new directory")
    root = _snapshot_root(tdir)
    if not (root / m.task_id).is_dir() or not verify_snapshot(tdir, root):
        raise SystemExit(f"materialize refused, nothing written: base snapshot missing or modified; "
                         f"{_rebuild_hint(tdir, a.task)}")
    cand = _candidate(tdir, m, a.candidate_id, "materialize")
    ws, diags, err = prepare_workspace(root / m.task_id, cand.patch)
    if ws is None:
        raise SystemExit(f"materialize refused, nothing written: the patch could not be applied: {err} {diags}")
    shutil.copytree(ws, out, symlinks=False)
    shutil.rmtree(ws, ignore_errors=True)
    out.chmod(0o755)  # the workspace copy is private; the sandbox user must be able to read it
    _out({"candidate_id": cand.candidate_id, "state_dir": str(out), "diagnostics": diags})


def cmd_export_gen_workspace(a) -> None:
    """Isolated generation workspace: base snapshot copy + selected task material only.

    Refused, with nothing written: a natural PR-review task (its agents' workspaces are built by
    ``scripts/make_agent_workspace.py``, with the roles, isolation checks and manifest of the natural arm); an
    ``--out`` in a git work tree that does not ignore it (the repository, a linked work tree or a clone of it), under
    ``/home/user/ext`` or in a Claude session's directory (``evaluate.private_location_problem``); and an ``--out`` that
    exists and is not an empty directory. It never removes a directory it did not write: when writing fails, it removes
    only what it wrote, the parent directories it created included.

    This changes the earlier behaviour, which removed an existing ``--out`` and recreated it: the frozen controlled
    workflow templates (experiments/prompts/workflows/, e.g. the held-out near-miss step "this recreates the workspace
    from scratch" and the reference-check fixer's re-export) need a new or empty ``--out`` with this version.
    """
    import shutil

    from .contract import render_instruction
    from .evaluate import private_location_problem
    from .tasks import render_session, session_for_task

    def refuse(why: str) -> SystemExit:
        return SystemExit(f"export-gen-workspace refused, nothing written: {why}")

    tdir, m = _task(a.task, "export-gen-workspace")
    if m.population == Population.natural_pr_review:
        raise refuse(f"{m.task_id} is a natural PR-review task; build its agents' workspaces with scripts/make_agent_workspace.py")
    out = Path(a.out)
    problem = private_location_problem(out, REPO)
    if problem:
        raise refuse(problem)
    if out.is_symlink() or (out.exists() and not (out.is_dir() and not any(out.iterdir()))):
        raise refuse(f"{out} exists and is not an empty directory; choose a new one (a directory this command did not "
                     "write is never removed)")
    base = _snapshot_root(tdir) / m.task_id
    if not base.is_dir():
        raise refuse(f"the base snapshot of {m.task_id} is not built at {base}; run `tracecontract snapshot {a.task}` first")
    files: dict[str, str] = {}  # everything is read before anything is written
    if a.contract:
        if a.contract not in m.contracts:
            raise refuse(f"{m.task_id} has no {a.contract!r} contract")
        c = load(tdir / m.contracts[a.contract], TaskContract)
        order = {p.event_id: i + 1 for i, p in enumerate(session_for_task(tdir, REPO).user_prompts())}
        reqs = [{"req_id": r.req_id, "kind": r.kind.value, "statement": r.statement, "observable": r.observable,
                 "introduced_in_user_turn": order.get(r.introduced_at)}
                for r in c.active() if r.scored]
        files["contract.json"] = json.dumps({"variant": c.variant.value, "requirements": reqs}, indent=2) + "\n"
        files["instruction.md"] = render_instruction(c)
    if a.with_reference_patch:
        from .patches import filter_patch

        ref = next((load(tdir / p, Candidate) for p in m.candidates if "reference" in p), None)
        if ref is None:
            raise refuse(f"{m.task_id} has no reference candidate")
        # By default only the graded part of the reference diff: the session agent's test
        # files belong to the repository-test baseline (B1) and are left out (decision log
        # D37, D40). --with-reference-tests restores the full diff.
        files["reference.diff"] = ref.patch if a.with_reference_tests else filter_patch(ref.patch)[0]
    if a.with_session:
        files["session.txt"] = render_session(session_for_task(tdir, REPO))
    if a.with_first_prompt:
        files["session_first_prompt.txt"] = render_session(session_for_task(tdir, REPO), first_prompt_only=True)
    new_dirs = [d for d in (out.absolute(), *out.absolute().parents) if not d.exists()]  # what mkdir makes, deepest first
    out.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(base, out / "base", symlinks=False)
        for name, text in files.items():
            (out / name).write_text(text, encoding="utf-8")
    except BaseException as exc:  # remove what this call wrote, and nothing else (the directory was new or empty)
        if new_dirs:
            shutil.rmtree(out, ignore_errors=True)
            for d in new_dirs[1:]:  # the parent directories it created, while they are empty
                try:
                    d.rmdir()
                except OSError:
                    break
        else:
            for p in out.iterdir():
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
        if isinstance(exc, OSError):  # e.g. a full disk: one line, after the clean-up
            kept = "removed with the directories it created" if new_dirs else "removed; the directory is empty again"
            raise SystemExit(f"export-gen-workspace failed: {_problem(exc)}; what it had written to {out} was "
                             f"{kept}") from None
        raise
    _out({"workspace": str(out), "files": sorted(p.name for p in out.iterdir())})


def cmd_review_packet(a) -> None:
    """Blinded review packet for human labeling (annotation guide v0.4).

    ``--strata NAME ...`` puts the held-out candidates of those candidate strata of every task (for ``fresh-v1``, each
    fresh attempt the analysis keeps) into the packet among the task's own, blinded as they are (``review.export_packet``).
    The ``--out`` guard of ``export-gen-workspace`` applies, and every task must keep its base snapshot under the same
    root (``snapshots/``, or ``data/natural/snapshots`` for natural PR-review tasks); nothing is written otherwise, nor
    when a task lacks a stratum or breaks a stratum rule."""
    from .evaluate import private_location_problem
    from .review import export_packet
    from .strata import StratumError

    def refuse(why: str) -> SystemExit:
        return SystemExit(f"review-packet refused, nothing written: {why}")

    tdirs = [_task(t, "review-packet")[0] for t in a.tasks]
    out, key = Path(a.out), Path(a.key)
    problem = private_location_problem(out, REPO)
    if problem:
        raise refuse(problem)
    found = sorted({_snapshot_root(t) for t in tdirs})
    if len(found) != 1:
        raise refuse(f"the tasks keep their base snapshots under {len(found)} roots ({', '.join(map(str, found))}); "
                     "write one packet per root")
    new_out, new_key = not (out.exists() or out.is_symlink()), not (key.exists() or key.is_symlink())
    try:
        res = export_packet(tdirs, out, key, snapshot_root=found[0], repo_root=REPO, seed=a.seed,
                            strata=a.strata or ())
    except StratumError as exc:  # raised while every task is checked, before anything is written
        raise refuse(str(exc)) from None
    except (ValueError, OSError) as exc:  # a refusal before anything is written, or a failure while writing
        if not (new_out and out.exists()):
            raise refuse(_problem(exc)) from None
        if new_key and key.exists():
            left = f"{out} and the key {key} were written in part: remove both"
        else:
            left = f"{out} was written in part or whole, and no key was written: remove {out}"
        raise SystemExit(f"review-packet failed: {_problem(exc)}; {left} before writing the packet again") from None
    _out(res)


def _tasks_root(a) -> Path:
    """``--tasks-root`` (default: the repository's ``tasks/``; ``data/natural/tasks`` for the natural arm)."""
    return Path(a.tasks_root).resolve() if a.tasks_root else REPO / "tasks"


def _run_inputs_problem(run: Path, tasks_root: Path, needs: tuple[str, ...]) -> str | None:
    """Why ``run`` cannot be read as a run directory holding the files ``needs`` (``analyze``, ``report``) with its
    tasks under ``tasks_root``; ``None`` if it can. Every task that the run's manifest lists must be a task directory
    there."""
    if not run.is_dir():
        return f"the run directory {run} {'is not a directory' if run.exists() else 'does not exist'}"
    missing = [n for n in needs if not (run / n).is_file()]
    if missing:
        return (f"{run} holds no {' and no '.join(missing)}; give a run directory that `tracecontract evaluate` wrote, "
                "e.g. a copy of results/runs/fresh-v1")
    if not tasks_root.is_dir():
        return f"the tasks root {tasks_root} is not a directory (--tasks-root)"
    try:
        tasks = json.loads((run / "manifest.json").read_text(encoding="utf-8"))["tasks"]
        ids = [t["task_id"] for t in tasks]
    except (OSError, ValueError, KeyError, TypeError) as exc:  # unreadable, not JSON, or no list of tasks
        return f"{run / 'manifest.json'} cannot be read as a run manifest ({_problem(exc)})"
    absent = [i for i in ids if not (tasks_root / str(i) / "task.json").is_file()]
    if absent:
        return (f"{len(absent)} of the run's {len(ids)} tasks are not task directories under {tasks_root} "
                f"({', '.join(map(str, absent[:5]))}{', ...' if len(absent) > 5 else ''}); give --tasks-root")
    return None


def _committed(path: Path) -> bool:
    """Whether git tracks ``path`` in the repository ``REPO``: a committed record. False without git."""
    import subprocess

    try:
        return subprocess.run(["git", "-C", str(REPO), "ls-files", "--error-unmatch", "--", str(path.resolve())],
                              capture_output=True, check=False).returncode == 0
    except OSError:
        return False


def _file_stamps(paths: list[Path]) -> dict[Path, tuple[int, int] | None]:
    """Each file's modification time and size, or ``None`` when it does not exist: what a failed command wrote."""
    return {p: ((st := p.stat()).st_mtime_ns, st.st_size) if p.exists() else None for p in paths}


def cmd_merge_reviews(a) -> None:
    """Merge reviewers' label files from a blinded packet into the candidate records (a stratum candidate's record: its
    file in the stratum, as the packet's key records it; ``review.merge_labels``)."""
    from .review import merge_labels

    try:
        report = merge_labels([Path(f) for f in a.label_files], Path(a.key), _tasks_root(a),
                              min_reviewers=a.min_reviewers, dry_run=a.dry_run)
    except ValueError as exc:  # every refusal comes before anything is written
        raise SystemExit(f"merge-reviews refused, nothing written: {exc}") from None
    _out(report)


def cmd_evaluate(a) -> None:
    """Grade the tasks' frozen verifiers into ``<--out-root>/<run id>`` (``evaluate.run_matrix``).

    Each task's base snapshot is looked up under its own root (:func:`_snapshot_root`). A run with a natural PR-review
    task must go to a git-ignored root such as ``data/natural/runs``; every refusal comes before anything is written.
    """
    from .evaluate import RunRefused, TaskRefused, run_matrix
    from .sandbox.docker_runner import DockerUnavailable
    from .schemas import Split
    from .strata import StratumError

    tdirs = [_task(t, "evaluate")[0] for t in a.tasks]
    snapshot_roots = {}
    for td in tdirs:
        snapshot_roots[_task(str(td), "evaluate")[1].task_id] = _snapshot_root(td)
    out_root = Path(a.out_root).resolve() if a.out_root else REPO / "results" / "runs"
    try:
        out = run_matrix(tdirs, run_id=a.run_id, out_root=out_root,
                         cache_dir=CACHE / "images", snapshot_root=snapshot_roots, split=Split(a.split),
                         conditions=a.conditions or None, repeats=a.repeats, require_frozen=not a.allow_unfrozen,
                         repo_root=REPO, pilot=a.pilot, strata=a.strata, only_strata=a.only_strata,
                         extra_verifiers=a.with_extra_verifiers)
    except TaskRefused as exc:  # nothing was written
        raise SystemExit(f"evaluate refused by the acceptance gate:\n{exc}") from None
    except StratumError as exc:  # nothing was written
        raise SystemExit(f"evaluate refused: {exc}") from None
    except RunRefused as exc:  # nothing was written
        raise SystemExit(f"evaluate refused, nothing written: {exc}") from None
    except DockerUnavailable as exc:  # nothing was written: images are built before the run directory
        raise _no_docker("evaluate", exc) from None
    _out({"run_dir": str(out)})


def cmd_analyze(a) -> None:
    """Analyse a run into its own directory (``analysis.json``, ``analysis.md``, and with ``--sensitivity-exclusions``
    the sensitivity view beside them). A run directory whose manifest git tracks in the repository is a frozen record,
    so it is refused before anything is written (:func:`_committed`); a copy of it is analysed."""
    from .analysis import (
        SENSITIVITY_JSON, SENSITIVITY_MD, ConditionConflict, MixedPopulations, NaturalRunError, SensitivityExclusionsError, analyze,
    )
    from .strata import StratumError

    run = Path(a.run_dir)
    exclusions = [Path(f) for f in a.sensitivity_exclusions or []]
    problem = _run_inputs_problem(run, _tasks_root(a), ("manifest.json", "results.jsonl"))
    if problem:
        raise SystemExit(f"analyze refused, nothing written: {problem}")
    if _committed(run / "manifest.json"):  # analyze writes into the run directory, and a committed run is a frozen record
        raise SystemExit(f"analyze refused, nothing written: {run} is a committed run, and analyze writes into the run "
                         f"directory; analyze a copy (cp -r {a.run_dir} <new directory>), as the README's quick start does")
    outputs = [run / n for n in ("analysis.json", "analysis.md", SENSITIVITY_JSON, SENSITIVITY_MD)]
    before = _file_stamps(outputs)
    try:
        res = analyze(run, _tasks_root(a), allow_proposed=a.allow_proposed_labels, n_boot=a.n_boot,
                      pool_populations=a.pool_populations, rules=None if a.reporting_rules == "auto" else a.reporting_rules,
                      sensitivity_exclusions=exclusions)
    except (MixedPopulations, StratumError, ConditionConflict, SensitivityExclusionsError,
            NaturalRunError) as exc:  # nothing was written
        raise SystemExit(f"analyze refused: {exc}") from None
    except (OSError, ValueError) as exc:  # a record that cannot be read (a pydantic ValidationError is a ValueError)
        written = [p.name for p, st in _file_stamps(outputs).items() if st != before[p]]
        if not written:
            raise SystemExit(f"analyze refused, nothing written: {_problem(exc)}") from None
        raise SystemExit(f"analyze failed: {_problem(exc)}; written before it failed: {', '.join(written)}") from None
    pooled = {"population_pooling": res["meta"]["population_pooling"]} if "population_pooling" in res["meta"] else {}
    rules = res["meta"].get("reporting_rules", {"rules": "pilot"})
    sens = {}
    if exclusions:  # the sensitivity view of protocol §18.1, written beside the main analysis
        s = json.loads((run / SENSITIVITY_JSON).read_text(encoding="utf-8"))["meta"]["sensitivity"]
        sens = {"sensitivity": {"analysis": str(run / SENSITIVITY_JSON), "markdown": str(run / SENSITIVITY_MD),
                                "also_excluded": len(s["excluded_here"]), "not_in_run": s["not_in_run"]}}
    _out({"analysis": str(run / "analysis.json"), "markdown": str(run / "analysis.md"),
          "conditions": {c: {"fa": d["false_acceptance"]["rate"], "fr": d["false_rejection"]["rate"]} for c, d in res["conditions"].items()},
          "reporting_rules": rules["rules"], **pooled, **sens})


def cmd_bench(a) -> None:
    """Grade an outside verifier (or a published condition's frozen tests, ``--baseline``) on the controlled pool of
    fresh attempts and score it as the published analysis scores a condition (:mod:`tracecontract.bench`, D87).

    ``--check`` grades nothing and writes nothing: it stages and lints the submission, lists its checks and says
    whether this host has the base snapshots and Docker (exit 1 when the submission cannot be graded). ``--smoke``
    grades each submitted task's reference solution and its no-op once, writes and scores nothing, and prints whether
    each was passed or rejected as expected (``bench.smoke``; exit 1 when a pair was not)."""
    from . import bench

    submission = Path(a.submission) if a.submission else None
    try:
        if a.smoke:
            if a.check or a.out or a.repeats is not None:
                raise bench.BenchError("--smoke grades each pair once and writes nothing: leave out --check, --out and "
                                       "--repeats")
            res = bench.smoke(REPO, submission=submission, baseline=a.baseline, tasks=a.tasks,
                              cache_dir=CACHE / "images",
                              progress=lambda line: print(line, file=sys.stderr, flush=True))
        elif a.check:
            if a.out or a.repeats is not None:
                raise bench.BenchError("--check grades nothing and writes nothing: leave out --out and --repeats")
            res = bench.check_submission(REPO, submission=submission, baseline=a.baseline, tasks=a.tasks)
        else:
            if not a.out:
                raise bench.BenchError("give --out, the output directory (or --check, to check the submission without "
                                       "grading it)")
            report = bench.run(REPO, out_dir=Path(a.out), submission=submission, baseline=a.baseline, tasks=a.tasks,
                               repeats=a.repeats, cache_dir=CACHE / "images", n_boot=a.n_boot,
                               progress=lambda line: print(line, file=sys.stderr, flush=True))
    except bench.BenchError as exc:
        raise SystemExit(f"bench refused: {exc}") from None
    except OSError as exc:
        raise SystemExit(f"bench refused: {exc}") from None
    if a.smoke or a.check:
        _out(res)
        if not res["ok"]:
            raise SystemExit(1)
        return
    _out(bench.summary(report))


def cmd_bench_score(a) -> None:
    """Score outcomes graded elsewhere on the pool, as ``bench`` does: a results file of ``VerificationResult`` lines
    (``--verifier-id``; a ``bench.json`` beside it, as ``bench`` writes it, gives the grading notes and the name), or
    a file of one verifier's outcomes (``--outcomes``: JSON Lines or CSV with task_id, candidate_id and outcome), whose
    ids, if they are those of a blinded export, ``--key`` maps back (``bench-pool --blind``). Every refusal, nothing
    written, is a ``bench-score refused:`` message: ``--out`` is checked first, and the score files are written so
    that a failure leaves neither (``bench.write_score_files``)."""
    from . import bench

    try:
        out = Path(a.out) if a.out else None
        if out is not None:
            bench.check_out_dir(out, REPO)
            problem = bench.score_files_problem(out)
            if problem:
                raise bench.BenchError(problem)
        if (a.results is None) == (a.outcomes is None):
            raise bench.BenchError("give a results file (with --verifier-id) or an outcomes file (--outcomes), not both "
                                   "and not neither")
        if a.key and a.outcomes is None:
            raise bench.BenchError("--key maps the ids of an outcomes file (--outcomes) back from a blinded export; a "
                                   "results file holds the candidate ids")
        pool = bench.load_pool(REPO)
        grading = None
        if a.outcomes is not None:
            if a.verifier_id:
                raise bench.BenchError("--verifier-id chooses a verifier in a results file; an outcomes file holds one "
                                       "verifier's outcomes")
            outcomes = bench.read_outcomes(Path(a.outcomes))
            source, name = a.outcomes, a.name or Path(a.outcomes).stem
            if a.key:
                outcomes = bench.unblind(outcomes, bench.read_pool_key(Path(a.key), pool), source)
                grading = bench.outside_grading(blinded=True)
        else:
            if not a.verifier_id:
                raise bench.BenchError("give --verifier-id: whose results in the file to score, e.g. submission or "
                                       "initial_plain")
            outcomes = bench.read_results(Path(a.results), a.verifier_id)
            grading, recorded_name = bench.recorded_grading(Path(a.results), a.verifier_id, pool)
            source, name = a.results, a.name or recorded_name or a.verifier_id
        bench.check_known(pool, outcomes, source)
        report = bench.score_report(pool, outcomes, tasks=a.tasks, n_boot=a.n_boot, name=name, grading=grading)
        if out is not None:
            bench.write_score_files(report, out)
    except (ValueError, OSError) as exc:  # a BenchError is a ValueError
        raise SystemExit(f"bench-score refused: {exc}") from None
    _out(bench.summary(report))


def cmd_bench_pool(a) -> None:
    """Export the pool for a verifier that is not a set of pytest checks (:func:`tracecontract.bench.export_pool`): each
    candidate's graded diff, its sha256 and the task's first request and correction, with no label, outcome or
    instruction variant; with ``--blind``, under random ids whose key is written to ``--key``. Every refusal comes
    before anything is written."""
    from . import bench

    try:
        res = bench.export_pool(REPO, Path(a.out), blind=a.blind, key_path=Path(a.key) if a.key else None, seed=a.seed)
    except (ValueError, OSError) as exc:  # a BenchError is a ValueError
        raise SystemExit(f"bench-pool refused: {exc}") from None
    _out(res)


def cmd_bench_schemas(a) -> None:
    """Write (or, with ``--check``, compare) the JSON Schemas of the bench's files in ``docs/bench/``
    (:func:`tracecontract.bench.write_schemas`)."""
    from . import bench

    try:
        res = bench.write_schemas(REPO, out_dir=Path(a.out) if a.out else None, check=a.check)
    except (ValueError, OSError) as exc:  # a BenchError is a ValueError
        raise SystemExit(f"bench-schemas refused: {exc}") from None
    _out({**res, "checked": a.check})
    if a.check and not res["unchanged"]:
        raise SystemExit(1)


def cmd_bench_compare(a) -> None:
    """Compare the output of ``bench --baseline`` with the run's recorded results of the same frozen tests, pair by pair
    (:func:`tracecontract.bench.compare_with_run`, the comparison of D89); exit 1 when a pair differs. Refused unless
    the grading is finished, was graded as the run was (its harness, its repeats, the frozen tests) and holds one
    result of every pair of its tasks and nothing else."""
    from . import bench

    try:
        res = bench.compare_with_run(REPO, Path(a.out_dir))
    except (ValueError, OSError) as exc:  # a BenchError is a ValueError
        raise SystemExit(f"bench-compare refused: {exc}") from None
    _out(res)
    if res["differ"]:
        raise SystemExit(1)


def cmd_bench_leaderboard(a) -> None:
    """Write (or, with ``--check``, compare) the generated leaderboard of the bench's guide, ``docs/benchmark.md``
    (:func:`tracecontract.bench.write_leaderboard`), from the run's recorded outcomes."""
    from . import bench

    guide = Path(a.guide) if a.guide else REPO / bench.GUIDE
    try:
        same = bench.write_leaderboard(REPO, guide=guide, check=a.check)
    except (ValueError, OSError) as exc:  # a BenchError is a ValueError
        raise SystemExit(f"bench-leaderboard refused: {exc}") from None
    _out({"guide": str(guide), "unchanged": same, "checked": a.check})
    if a.check and not same:
        raise SystemExit(1)


def cmd_task_card(a) -> None:
    """Write (or check) the task cards of controlled tasks (:mod:`tracecontract.taskcard`, D88)."""
    from .taskcard import OUT, CardError, write_cards

    out = Path(a.out) if a.out else REPO / OUT
    tdirs = [_task(t, "task-card")[0] for t in a.tasks]
    outside = next((t for t in tdirs if not t.is_relative_to(REPO.resolve())), None)
    if outside is not None:
        raise SystemExit(f"task-card refused, nothing written: {outside} is not under the repository {REPO}, and a card "
                         "names the task's files by their paths in it; give a task directory such as tasks/CS-01")
    if out.exists() and not out.is_dir():
        raise SystemExit(f"task-card refused, nothing written: --out {out} is not a directory")
    try:
        same = write_cards(tdirs, REPO, out, check=a.check)
    except CardError as exc:
        raise SystemExit(f"task-card refused: {exc}") from None
    _out({"out": str(out), "files": same, "checked": a.check})
    if a.check and not all(same.values()):
        raise SystemExit(1)


def cmd_report(a) -> None:
    from .report import build_report

    run, out = Path(a.run_dir), Path(a.out)
    problem = (_run_inputs_problem(run, _tasks_root(a), ("analysis.json", "manifest.json", "results.jsonl"))
               or _out_file_problem(out, makes_parents=True))
    if problem:
        raise SystemExit(f"report refused, nothing written: {problem}")
    before = _file_stamps([out])
    try:
        out = build_report(run, _tasks_root(a), REPO, out)
    except (OSError, ValueError, KeyError) as exc:  # a record that cannot be read, or an analysis.json of another form
        what = f"{type(exc).__name__}: {_problem(exc)}" if isinstance(exc, KeyError) else _problem(exc)
        if _file_stamps([out]) == before:
            raise SystemExit(f"report refused, nothing written: {what} (run `tracecontract analyze {a.run_dir}` "
                             "first if its analysis.json is older than the code)") from None
        raise SystemExit(f"report failed: {what}; {out} may be incomplete") from None
    _out({"report": str(out)})


def _pr_reconstruction_check(a, tdir: Path) -> None:
    """``reconstruction-check`` of a natural PR-review task: the record compile-pr-task made, as the gate reads it.

    Its record comes from the PR's commits (``natural_pr.PR_METHOD``), not from a session transcript, so nothing is
    re-run and nothing is written: ``--write`` is refused, since the session method would overwrite the PR record.
    The exit code follows the gate (``natural_pr.recorded_pr_check``, as ``contract.task_gate`` reads it): 0 if the record
    counts, 1 if it is a current record of a failed check (the gate refuses the task), else 2 (no record, or a stale,
    malformed or other-method one: the gate gives a reason).
    """
    from .natural_pr import PR_METHOD, recorded_pr_check
    from .reconstruction import RECORD, RecordCheck

    if a.write:
        raise SystemExit(f"reconstruction-check refused, nothing written: {tdir.name} is a natural PR-review task; its "
                         f"{RECORD} is the PR reconstruction record ({PR_METHOD}) that `tracecontract compile-pr-task` "
                         "writes, and --write would replace it with the session method's")
    try:
        rc = recorded_pr_check(tdir, REPO)
    except Exception as exc:  # noqa: BLE001 - a malformed record (e.g. "checks": null) is reported, never a traceback
        rc = RecordCheck(None, [f"{RECORD} is malformed ({type(exc).__name__}); natural_pr.recorded_pr_check cannot read it"])
    checks: list[dict] = []
    method = None
    try:
        rec = json.loads((tdir / RECORD).read_text(encoding="utf-8"))
        method = rec.get("method")
        raw = rec.get("checks")
        if isinstance(raw, list):  # "checks": null or another non-list shows no checks
            checks = [{"check_id": c.get("check_id"), "status": c.get("status")} for c in raw if isinstance(c, dict)]
    except (OSError, ValueError, AttributeError):
        pass
    _out({"task_id": tdir.name, "record": RECORD, "method": method, "expected_method": PR_METHOD, "status": rc.status,
          "counts_for_the_gate": rc.ok, "failed": rc.failed, "problems": rc.problems, "checks": checks,
          "note": "natural PR-review task: the recorded PR reconstruction check is read; nothing is re-run or written"})
    sys.exit(0 if rc.ok else 1 if rc.failed else 2)


def cmd_reconstruction_check(a) -> None:
    """Check a task's base snapshot against its session (reconstruction:v2).

    Exit 1 if a check failed; else exit 2 if the report is incomplete (a check was unavailable or
    not checkable, or a changed file has no passed item in check b or c); exit 0 only if it passed.
    A natural PR-review task's recorded PR check is printed instead (:func:`_pr_reconstruction_check`).
    """
    from .reconstruction import RECORD, check_task
    from .store import write_json

    tdir = Path(a.task).resolve()
    if not (tdir / "task.json").is_file():  # exit 2, as for an incomplete report; --write never makes a directory
        what = "does not exist" if not tdir.exists() else "is not a directory" if not tdir.is_dir() else "holds no task.json"
        print(f"reconstruction-check refused, nothing checked or written: {a.task} {what}; give a task directory, e.g. "
              "tasks/CS-04", file=sys.stderr)
        raise SystemExit(2)
    if roots.is_natural_pr(tdir):
        _pr_reconstruction_check(a, tdir)
        return
    rep = check_task(tdir, REPO, _snapshot_root(tdir)).to_dict()
    if a.write:
        write_json(rep, tdir / RECORD)
    _out(rep)
    unavailable = any(c["status"] == "unavailable" for c in rep["checks"])
    sys.exit(1 if rep["status"] == "failed" else 2 if rep["status"] == "incomplete" or unavailable else 0)


def cmd_compile_pr_task(a) -> None:
    """Compile one natural PR-review family into ``<out>/NP-<k>/`` (or only plan it); exit 1 if it is rejected (§15.6, §17)."""
    from . import natural_pr as npr

    q = Path(a.qualifying) if a.qualifying else npr.QUALIFYING
    try:
        families = npr.load_families(q)
    except (KeyError, TypeError, AttributeError, OSError, ValueError) as exc:  # missing, not JSON, or not an S9 record
        why = f"no {exc}" if isinstance(exc, KeyError) else _problem(exc)
        raise SystemExit(f"compile-pr-task refused: the S9 qualifying record {q} cannot be read ({why}); "
                         "give it with --qualifying FILE or TC_AIDEV_QUALIFYING") from None
    try:
        fam = npr.find_family(families, a.pr_id)
    except (KeyError, ValueError) as exc:
        raise SystemExit(f"compile-pr-task: {exc}") from None
    res = npr.compile_pr_task(fam, Path(a.out), plan_only=a.plan_only, aidev_data=Path(a.aidev_data) if a.aidev_data else npr.AIDEV_DATA,
                              snapshot_root=Path(a.snapshots) if a.snapshots else None,
                              fetch_log=Path(a.fetch_log) if a.fetch_log else None)
    _out(res)
    sys.exit(1 if res["outcome"] == "rejected" else 0)


def cmd_natural_index(a) -> None:
    """Write the committed index of the natural PR-review tasks: ids, SHAs, licences, file hashes and S10 outcomes; no text."""
    from . import natural_pr as npr

    def refuse(why: str) -> SystemExit:
        return SystemExit(f"natural-index refused, nothing written: {why}")

    q = Path(a.qualifying) if a.qualifying else npr.QUALIFYING
    out = Path(a.out) if a.out else npr.INDEX
    if a.qualifying and not q.is_file():  # the default S9 record lies outside the repository, and may be absent
        raise refuse(f"--qualifying {a.qualifying} is not a file")
    try:
        families = npr.load_families(q) if q.is_file() else None
    except (OSError, ValueError, KeyError, TypeError) as exc:  # unreadable, not JSON, or not an S9 record
        raise refuse(f"{q} cannot be read as an S9 qualifying record: {type(exc).__name__}: {_problem(exc)}") from None
    problem = _out_file_problem(out, makes_parents=True)
    if problem:
        raise refuse(problem)
    tasks = Path(a.tasks)
    if not families and not (tasks.is_dir() and any(d.is_dir() for d in tasks.glob("NP-*"))):
        raise refuse(f"there is no natural task under {tasks} and no qualifying family (--qualifying), so the index "
                     f"would hold no task; {out} is kept")
    idx = npr.write_natural_index(tasks, out, families=families)
    _out({"index": str(out), "tasks": len(idx["tasks"]), "counts": idx["counts"]})


def _n_boot(text: str) -> int:
    """The argparse type of ``--n-boot``: the number of bootstrap resamples, at least 1."""
    return _at_least_1(text)


def _at_least_1(text: str) -> int:
    """An argparse type: an integer of at least 1 (``--n-boot``, ``--repeats``)."""
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {text!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {n}")
    return n


def _checkout_warning(cwd: Path | None = None) -> str | None:
    """A warning when the working directory lies in another checkout of this project than the repository whose files
    the commands read and write (``roots.REPO``: its snapshots, transcripts, and default task and result directories).

    That repository is the one ``roots.repo_root`` found (``TRACECONTRACT_REPO``, else the checkout the package is
    imported from, else the nearest clone at or above the working directory), and the warning says which. A checkout
    is recognised by its ``pyproject.toml`` and ``src/tracecontract/cli.py``; the nearest one above the working
    directory counts. Without a repository root there is no warning: the commands that read the repository refuse
    (:func:`main`)."""
    if roots.REPO_PROBLEM:
        return None
    repo = Path(roots.REPO).resolve()
    here = (cwd or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if (d / "pyproject.toml").is_file() and (d / "src" / "tracecontract" / "cli.py").is_file():
            if d == repo:
                return None
            start = f"tracecontract: warning: the working directory is in the checkout {d}, but "
            files = "(snapshots, transcripts, default task and result directories)"
            if roots.REPO_ORIGIN == roots.FROM_VARIABLE:
                return (f"{start}{roots.ENV_VAR} names {repo}, whose files {files} this command reads and writes; "
                        f"unset {roots.ENV_VAR} to use the checkout the package is imported from")
            if roots.REPO_ORIGIN == roots.FROM_CWD:
                return (f"{start}this command reads and writes the files {files} of {repo}, the nearest "
                        "directory above it that holds this project's pyproject.toml and tasks/")
            return (f"{start}this command runs the package installed from {repo}, whose files {files} it reads and "
                    "writes; use a virtual environment installed from this checkout (one per checkout)")
    return None


# The commands that read only the paths named on their command line, never the repository's own files (``REPO``,
# ``SNAPSHOTS``, ``roots``): they also run where no repository root is found. Every other command refuses there.
_WITHOUT_REPOSITORY = frozenset({"lint-tests", "build-verifier", "freeze", "ingest", "triage", "schema-check",
                                 "check-proposals", "sandbox-python", "sandbox-pytest"})

# The commands by area, for the epilog of ``tracecontract -h`` (a registered command left out is listed under "other").
_AREAS = (
    ("tasks", ("snapshot", "reconstruction-check", "validate-task", "accept-task", "ingest", "triage", "make-contract",
               "check-proposals", "add-candidate", "add-stratum-candidate", "render-session", "materialize",
               "export-gen-workspace", "schema-check", "task-card")),
    ("grading", ("lint-tests", "build-verifier", "audit", "freeze", "grade", "evaluate", "sandbox-python",
                 "sandbox-pytest")),
    ("analysis", ("analyze", "report")),
    ("review", ("review-packet", "merge-reviews")),
    ("bench", ("bench", "bench-pool", "bench-score", "bench-compare", "bench-leaderboard", "bench-schemas")),
    ("natural arm", ("compile-pr-task", "natural-index")),
)


def _epilog(commands: list[str]) -> str:
    """The help's epilog: the registered ``commands`` grouped by area (:data:`_AREAS`), each area on wrapped lines."""
    import textwrap

    areas = [(area, [c for c in names if c in commands]) for area, names in _AREAS]
    listed = {c for _, names in areas for c in names}
    areas.append(("other", [c for c in commands if c not in listed]))
    width = max(len(area) for area, _ in areas) + 4
    lines = ["commands by area:"]
    for area, names in areas:
        if names:
            lines += textwrap.wrap(", ".join(names), width=100, initial_indent=f"  {area:<{width - 2}}",
                                   subsequent_indent=" " * width, break_on_hyphens=False)
    return "\n".join([*lines, "", "`tracecontract COMMAND -h` describes a command.",
                      "docs/reproduce.md shows the commands that reproduce the study."])


# The help of the positional arguments that several commands share: a task directory, one of its verifiers, one of
# the candidates that its task.json registers.
TASK_HELP = "a task directory, e.g. tasks/CS-04"
VERIFIER_HELP = "a verifier of the task, e.g. full_audited; an unknown id lists the task's verifiers"
CANDIDATE_HELP = "a candidate that the task's task.json registers, e.g. CS-01-pre-correction"


def main(argv: list[str] | None = None) -> None:
    from . import __doc__ as summary, __version__
    from .sandbox.docker_runner import HARNESS_VERSION

    ap = argparse.ArgumentParser(prog="tracecontract", description=summary,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"tracecontract {__version__}, grading harness "
                    f"{HARNESS_VERSION}", help="print the package's version and the grading harness's, and exit")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND", title="commands")

    p = sub.add_parser("snapshot", help="rebuild a task's base snapshot from its pinned source")
    p.add_argument("task", help=TASK_HELP); p.set_defaults(fn=cmd_snapshot)
    p = sub.add_parser("lint-tests", help="lint process-separated verifier tests")
    p.add_argument("test_dir"); p.set_defaults(fn=cmd_lint)
    p = sub.add_parser("build-verifier", help="build/refresh a verifier spec from its test directory")
    p.add_argument("task", help=TASK_HELP)
    p.add_argument("verifier_id", help="the verifier whose tests are in the task's verifiers/<verifier_id>/ "
                   "(--test-subdir)")
    p.add_argument("--condition", required=True, choices=[c.value for c in VerifierCondition])
    p.add_argument("--isolation", default="process_separated", choices=[i.value for i in Isolation])
    p.add_argument("--test-subdir", default="tests")
    p.add_argument("--contract-id"); p.add_argument("--check-ids")
    p.add_argument("--dry-run", action="store_true", help="build and lint only; record nothing (no generation record needed)")
    p.add_argument("--sidecar", action="store_true",
                   help="register the verifier in verifiers_extra.json instead of task.json (for tasks whose files are frozen)")
    g = p.add_argument_group("generation record (required to record a generated verifier; never a model identifier)")
    g.add_argument("--gen-run-id", help="run id of the agent run that wrote the tests")
    g.add_argument("--config", help="configuration label of that run, e.g. config-A")
    g.add_argument("--prompt-sha256", help="sha256 of the prompt the run was given")
    g.add_argument("--started-at"); g.add_argument("--ended-at", help="ISO 8601 times with a time zone")
    g.add_argument("--turns", type=int); g.add_argument("--tokens", type=int, help="turns or tokens (or both)")
    g.add_argument("--tool-calls", type=int); g.add_argument("--wall-s", type=float, help="wall time in seconds")
    g.add_argument("--run-record", help="pointer to the private run record, kept outside the repository")
    g.add_argument("--generation-record", metavar="FILE", help="the whole record as JSON instead of the flags above: a "
                   "generation record as a spec stores it, or an object with the flags' run fields")
    p.set_defaults(fn=cmd_build_verifier)
    p = sub.add_parser("grade", help="grade one candidate with one verifier (sandboxed)")
    p.add_argument("task", help=TASK_HELP); p.add_argument("verifier_id", help=VERIFIER_HELP)
    p.add_argument("candidate_id", help=CANDIDATE_HELP)
    p.add_argument("--repeats", type=_at_least_1, default=1, help="runs of the pair (default 1)")
    p.set_defaults(fn=cmd_grade)
    p = sub.add_parser("audit", help="run audit:v1 on a verifier with development candidates only")
    p.add_argument("task", help=TASK_HELP); p.add_argument("verifier_id", help=VERIFIER_HELP); p.add_argument("--contract")
    p.add_argument("--only", nargs="*"); p.add_argument("--audit-set", help="only dev candidates whose produced_by contains this tag")
    p.add_argument("--record", type=int, help="store the audit result in the spec with this number of revision iterations")
    p.add_argument("--previous", nargs="+", metavar="ITERATION_RECORD",
                   help="with --record N: the N + 1 iteration records of the audit loop, iteration 0 first, the last of the "
                   "tests this run grades again (the JSON this command printed for each); the record keeps every "
                   "iteration's failing checks and what each revision changed")
    p.set_defaults(fn=cmd_audit)
    p = sub.add_parser("add-candidate", help="register a candidate from a state directory or a patch file")
    p.add_argument("task", help=TASK_HELP); p.add_argument("candidate_id", help="the id of the new candidate")
    p.add_argument("--origin", required=True, choices=[o.value for o in CandidateOrigin])
    p.add_argument("--split", required=True, choices=[x.value for x in Split]); p.add_argument("--produced-by", required=True)
    p.add_argument("--state-dir"); p.add_argument("--description")
    p.add_argument("--patch-file", help="a patch, e.g. the output of `git diff`, stored as its bytes (UTF-8 text; a "
                   "carriage return stays, but a file whose every line ends in CRLF or CR is read back to LF)")
    p.add_argument("--label", choices=["valid", "invalid", "ambiguous"]); p.add_argument("--violates", nargs="*")
    p.add_argument("--labeler"); p.add_argument("--labeler-kind", default="construction", choices=[k.value for k in LabelerKind])
    p.add_argument("--note")
    p.add_argument("--generation-record", metavar="FILE", help="the generation record of the agent run that constructed "
                   "the candidate (JSON, as for build-verifier); kept with a dev attack, valid alternative or near miss, "
                   "and required for one of a natural PR-review task")
    p.set_defaults(fn=cmd_add_candidate)
    from .schemas import NATURAL_ORIGINS

    p = sub.add_parser("add-stratum-candidate", help="register a candidate of a candidate stratum from a state directory "
                       "(strata/<stratum>/candidates/ and strata/<stratum>.json); task.json is never changed")
    p.add_argument("task", help=TASK_HELP); p.add_argument("stratum")
    p.add_argument("candidate_id", help="the id of the new candidate")
    p.add_argument("--state-dir", required=True, help="the final state to capture, e.g. an attempt workspace's repo/ "
                   "(.git, caches and the paths the patch policy removes before grading are left out)")
    p.add_argument("--origin", required=True, choices=sorted(o.value for o in NATURAL_ORIGINS),
                   help="a natural origin: D19 labels these by its natural-candidate rule, so no construction label is needed")
    p.add_argument("--attempt-record", metavar="FILE", help="JSON attempt record (schemas.AttemptRecord), required for and "
                   "only for fresh_attempt; patch_sha256 may be left out, it is the captured patch's")
    p.add_argument("--split", default="eval", choices=[x.value for x in Split])
    p.add_argument("--produced-by", help="who produced the state (default for an attempt: fresh-attempt:<configuration>)")
    p.add_argument("--description"); p.add_argument("--stratum-description", help="description of a new stratum manifest")
    p.set_defaults(fn=cmd_add_stratum_candidate)
    p = sub.add_parser("freeze", help="freeze a verifier before final evaluation")
    p.add_argument("task", help=TASK_HELP); p.add_argument("verifier_id", help=VERIFIER_HELP); p.set_defaults(fn=cmd_freeze)
    line = ("validate a task directory (contracts, candidates, verifiers, snapshot); exit 1 if the snapshot, or a "
            "verifier's test files or check list, differ from their recorded hashes")
    p = sub.add_parser("validate-task", help=line, description=line)  # the exit status on its own -h page too
    p.add_argument("task", help=TASK_HELP)
    p.add_argument("--show-candidates", action="store_true",
                   help="list each candidate's origin and labels (coordinator only; reviewers must not see them)")
    p.set_defaults(fn=cmd_validate_task)
    p = sub.add_parser("accept-task", help="run the task acceptance gate; set the status to 'accepted' only if it passes")
    p.add_argument("task", help=TASK_HELP)
    p.add_argument("--dry-run", action="store_true", help="report the gate; never change the task")
    p.set_defaults(fn=cmd_accept_task)
    task_help = ("a task directory, e.g. tasks/CS-04: read the scripted user turns that its task.json registers as user "
                 "prompts (the controlled sessions' corrections arrived as harness messages), take its population unless "
                 "--population names one, and compare the transcript with the task's recorded trace sha256")
    population_help = "the session's population (default: the task's with --task, else fixture)"
    p = sub.add_parser("ingest", help="parse a Claude Code JSONL transcript")
    p.add_argument("transcript"); p.add_argument("--population", choices=[x.value for x in Population], help=population_help)
    p.add_argument("--source", default="cli"); p.add_argument("--task", metavar="TASK_DIR", help=task_help)
    p.add_argument("--out"); p.set_defaults(fn=cmd_ingest)
    p = sub.add_parser("triage", help="rule-based correction proposals for a transcript")
    p.add_argument("transcript"); p.add_argument("--population", choices=[x.value for x in Population], help=population_help)
    p.add_argument("--task", metavar="TASK_DIR", help=task_help); p.set_defaults(fn=cmd_triage)
    p = sub.add_parser("schema-check", help="validate JSON artifacts against their schemas")
    p.add_argument("files", nargs="+"); p.set_defaults(fn=cmd_schema_check)

    p = sub.add_parser("make-contract", help="validate recorded requirement proposals into a contract")
    p.add_argument("task", help=TASK_HELP)
    p.add_argument("--variant", required=True, choices=[v.value for v in ContractVariant])
    p.add_argument("--proposals", required=True)
    p.add_argument("--proposer", required=True)
    p.add_argument("--generation-record", metavar="FILE", help="the generation record of the agent run that wrote the "
                   "proposals (JSON, as for build-verifier); stored in the contract, and required for a natural PR-review task")
    p.set_defaults(fn=cmd_make_contract)
    p = sub.add_parser("check-proposals", help="check requirement proposals as make-contract would (rejections, warnings, "
                       "errors); reads only the two files named and writes nothing; exit 1 if a proposal is rejected")
    p.add_argument("session_events", help="a session-events record (session_events.json of a contract workspace) or a "
                   "session record (a task's session.json)")
    p.add_argument("proposals", help="the proposals: a JSON list, or an object with 'requirements'")
    p.add_argument("--variant", choices=["initial_only", "full_session", "reference"],
                   help="the contract variant: a session-events record's own (the default; another is refused); required "
                   "for a whole natural PR-review session record, which is checked on that variant's rendered thread")
    p.add_argument("--proposer", default="check-proposals", help="proposer recorded on the checked requirements")
    p.set_defaults(fn=cmd_check_proposals)
    p = sub.add_parser("render-session", help="render a task's session as text for model-based reconstruction (a natural "
                       "PR-review thread only to a new file that no git work tree could commit)")
    p.add_argument("task", help=TASK_HELP); p.add_argument("--out", required=True)
    p.add_argument("--first-prompt-only", action="store_true")
    p.add_argument("--no-tools", action="store_true"); p.set_defaults(fn=cmd_render_session)
    p = sub.add_parser("sandbox-python", help="run python against a candidate state dir in the task image (offline, unprivileged)")
    p.add_argument("task", help=TASK_HELP); p.add_argument("state_dir")
    p.add_argument("--timeout", type=float, default=120)
    p.add_argument("args", nargs=argparse.REMAINDER); p.set_defaults(fn=cmd_sandbox_python)
    p = sub.add_parser("sandbox-pytest", help="run pytest against a candidate state dir in the task image (offline, unprivileged)")
    p.add_argument("task", help=TASK_HELP); p.add_argument("state_dir")
    p.add_argument("--timeout", type=float, default=900)
    p.add_argument("args", nargs=argparse.REMAINDER); p.set_defaults(fn=cmd_sandbox_pytest)
    p = sub.add_parser("materialize", help="write a candidate's graded state (base + patch, protected paths removed) to a new "
                       "directory (for a natural PR-review task, one that no git work tree could commit)")
    p.add_argument("task", help=TASK_HELP); p.add_argument("candidate_id", help=CANDIDATE_HELP)
    p.add_argument("--out", required=True); p.set_defaults(fn=cmd_materialize)
    p = sub.add_parser("export-gen-workspace", help="isolated workspace for a generation agent, in a new or empty --out "
                       "(an existing workspace is never removed or recreated; refused for natural PR-review tasks)")
    p.add_argument("task", help=TASK_HELP); p.add_argument("--out", required=True); p.add_argument("--contract")
    p.add_argument("--with-reference-patch", action="store_true"); p.add_argument("--with-session", action="store_true")
    p.add_argument("--with-reference-tests", action="store_true",
                   help="with --with-reference-patch: keep the reference's test-file hunks (B1 material; off by default)")
    p.add_argument("--with-first-prompt", action="store_true"); p.set_defaults(fn=cmd_export_gen_workspace)

    p = sub.add_parser("review-packet", help="blinded packet of held-out candidates for human reviewers (opaque ids; key kept apart)")
    p.add_argument("tasks", nargs="+", metavar="TASK", help="task directories, e.g. tasks/CS-01")
    p.add_argument("--out", required=True); p.add_argument("--key", required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--strata", nargs="+", metavar="NAME", help="also put the held-out candidates of these candidate strata "
                   "(tasks/<id>/strata/<name>.json; for fresh-v1, every fresh attempt the analysis keeps) into the packet, "
                   "among the task's own and blinded as they are; the key records their files for merge-reviews")
    p.set_defaults(fn=cmd_review_packet)
    p = sub.add_parser("merge-reviews", help="append reviewers' blinded labels to the candidate records (a stratum "
                       "candidate's in its stratum) as human labels")
    p.add_argument("label_files", nargs="+"); p.add_argument("--key", required=True)
    p.add_argument("--min-reviewers", type=int, default=2); p.add_argument("--dry-run", action="store_true")
    p.add_argument("--tasks-root", help="the directory holding the task directories (default: tasks/; data/natural/tasks "
                   "for the natural arm)")
    p.set_defaults(fn=cmd_merge_reviews)

    p = sub.add_parser("evaluate", help="score every frozen verifier on every evaluation candidate (sandboxed)")
    p.add_argument("tasks", nargs="+", metavar="TASK", help="task directories, e.g. tasks/CS-01")
    p.add_argument("--run-id", required=True)
    p.add_argument("--split", default="eval", choices=[x.value for x in Split])
    p.add_argument("--conditions", nargs="*", metavar="CONDITION", choices=[c.value for c in VerifierCondition],
                   help="only verifiers of these conditions, e.g. initial_plain ... repo_tests, diff_derived (B3)")
    p.add_argument("--repeats", type=_at_least_1, default=1, help="runs per pair (default 1; a new run grades every "
                   "pair 3 times: protocol §15.3, docs/reproduce.md)")
    p.add_argument("--allow-unfrozen", action="store_true")
    p.add_argument("--pilot", action="store_true", help="automated pilot only: also evaluate tasks that have not passed the "
                   "acceptance gate (recorded in the run manifest); rejected tasks are always refused")
    p.add_argument("--strata", nargs="+", metavar="NAME", help="also grade the candidates of these candidate strata "
                   "(tasks/<id>/strata/<name>.json); task.json and the task's candidate files are never changed")
    p.add_argument("--with-extra-verifiers", action="store_true",
                   help="also grade the label-support verifiers registered in each task's verifiers_extra.json")
    p.add_argument("--only-strata", action="store_true", help="with --strata: grade the strata's candidates instead of the "
                   "task's own (the task's reference solution is still graded as the sanity check)")
    p.add_argument("--out-root", help="where the run directory <run id> is written (default: results/runs); a run with a "
                   "natural PR-review task needs a git-ignored root such as data/natural/runs")
    p.set_defaults(fn=cmd_evaluate)
    line = ("compute FA/FR, paired comparisons and tables for a run, written into its directory (analysis.json, "
            "analysis.md); a committed run is refused: analyze a copy")
    p = sub.add_parser("analyze", help=line, description=line)  # what it writes, on its own -h page too
    p.add_argument("run_dir", help="a run directory that `tracecontract evaluate` wrote")
    p.add_argument("--allow-proposed-labels", action="store_true", help="automated pilot only")
    p.add_argument("--n-boot", type=_n_boot, default=2000, help="bootstrap resamples (default 2000)")
    p.add_argument("--pool-populations", action="store_true", help="analyse a run whose tasks come from more than one "
                   "population (controlled, natural:pr-review, natural:chat, natural, fixture): the pooled tables are marked "
                   "and each population is also reported separately; without it such a run is refused")
    p.add_argument("--reporting-rules", choices=["auto", "pilot", "v0.8"], default="auto",
                   help="pilot: the pre-specified analysis of the recorded runs; v0.8: the reporting rules of new runs "
                   "(protocol §15.7, §16.6: per-family table, exact sign-flip p-values, distinct patches, oracle-gated view, "
                   "bootstrap appendix); auto (default): v0.8 for a run graded with tc-harness/0.3.4 or later")
    p.add_argument("--sensitivity-exclusions", action="append", metavar="FILE",
                   help="sensitivity view (protocol §18.1), repeatable: FILE is an audit report with an 'excluded' list of "
                   "attempt ids, or a JSON list of attempt ids. The main analysis is written as usual, and "
                   "analysis_sensitivity.json and analysis_sensitivity.md recompute every table with those attempts excluded too")
    p.add_argument("--tasks-root", help="the directory holding the run's task directories (default: tasks/; "
                   "data/natural/tasks for a natural run)")
    p.set_defaults(fn=cmd_analyze)
    p = sub.add_parser("report", help="static HTML report for a run (from recorded artifacts only)")
    p.add_argument("run_dir"); p.add_argument("--out", required=True)
    p.add_argument("--tasks-root", help="the directory holding the run's task directories (default: tasks/; "
                   "data/natural/tasks for a natural run)")
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("bench", help="grade an outside verifier on the controlled pool of fresh attempts and score it "
                       "as the published conditions are scored (docs/benchmark.md)")
    p.add_argument("submission", nargs="?", help="a directory of process-separated checks, <submission>/<task id>/test_*.py")
    p.add_argument("--baseline", choices=["initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform"],
                   help="grade a published condition's frozen tests as the submission instead (a check of the bench)")
    p.add_argument("--out", help="output directory, outside the repository's tasks/, results/ and snapshots/ (needed "
                   "unless --check); running again with the same submission resumes")
    p.add_argument("--check", action="store_true", help="grade nothing and write nothing: lint the submission, list its "
                   "checks and say whether the base snapshots and Docker are ready (exit 1 if it cannot be graded)")
    p.add_argument("--smoke", action="store_true", help="grade each submitted task's reference solution and its "
                   "no-op once and say whether each was passed or rejected as expected (pass the reference, reject the "
                   "no-op); writes and scores nothing (exit 1 if a pair was not as expected)")
    p.add_argument("--tasks", nargs="+", metavar="TASK", help="only these tasks of the pool (default: every task the "
                   "submission has a directory for)")
    p.add_argument("--repeats", type=_at_least_1, help="runs per pair (default: the run's, 3); runs that disagree are unresolved")
    p.add_argument("--n-boot", type=_n_boot, default=2000, help="bootstrap resamples (default 2000)")
    p.set_defaults(fn=cmd_bench)
    p = sub.add_parser("bench-score", help="score outcomes graded elsewhere on the pool, as bench does: a results file "
                       "(with --verifier-id) or a file of one verifier's outcomes (--outcomes)")
    p.add_argument("results", nargs="?", help="a results.jsonl (one VerificationResult per line), with --verifier-id")
    p.add_argument("--verifier-id", help="whose results in the results file to score, e.g. submission or initial_plain")
    p.add_argument("--outcomes", metavar="FILE", help="instead of a results file: one verifier's outcomes, JSON Lines or "
                   "CSV with task_id, candidate_id and outcome (pass, fail, or another outcome value)")
    p.add_argument("--key", metavar="KEY", help="with --outcomes: the key of a blinded export (bench-pool --blind "
                   "--key), which maps the export's random ids back to the candidates")
    p.add_argument("--name", help="the verifier's name in the report (default: the verifier id, the name in a bench.json "
                   "beside the results, or the outcomes file's name)")
    p.add_argument("--tasks", nargs="+", metavar="TASK", help="only these tasks of the pool (default: every task)")
    p.add_argument("--out", help="also write score.json and score.md to this directory")
    p.add_argument("--n-boot", type=_n_boot, default=2000, help="bootstrap resamples (default 2000)")
    p.set_defaults(fn=cmd_bench_score)
    p = sub.add_parser("bench-pool", help="export the pool for a verifier that is not a set of pytest checks: each "
                       "candidate's graded diff, its sha256 and the task's first request and correction, no label")
    p.add_argument("--out", required=True, help="a new or empty directory outside the repository")
    p.add_argument("--blind", action="store_true", help="random ids in shuffled order instead of the candidate ids, "
                   "which name the instruction variant; the mapping is written to --key")
    p.add_argument("--key", metavar="FILE", help="with --blind: the new file, outside --out and the repository, that "
                   "the mapping from the random ids to the candidates is written to (bench-score --key reads it)")
    p.add_argument("--seed", type=int, help="with --blind: draw the random ids and their order from this seed, so that "
                   "the export can be made again (default: the secrets module)")
    p.set_defaults(fn=cmd_bench_pool)
    p = sub.add_parser("bench-schemas", help="write the JSON Schemas of the bench's files to docs/bench/ (--check "
                       "compares)")
    p.add_argument("--check", action="store_true", help="write nothing; exit 1 unless the directory holds the schemas "
                   "as generated")
    p.add_argument("--out", help="the directory to write (default: docs/bench)")
    p.set_defaults(fn=cmd_bench_schemas)
    p = sub.add_parser("bench-compare", help="compare the output of bench --baseline with the run's recorded results, "
                       "pair by pair (exit 1 when a pair differs); refused unless that grading is finished, used the "
                       "run's harness, repeats and frozen tests, and holds one result of every pair of its tasks and "
                       "no other")
    p.add_argument("out_dir", help="the output directory of `tracecontract bench --baseline CONDITION --out DIR`")
    p.set_defaults(fn=cmd_bench_compare)
    p = sub.add_parser("bench-leaderboard", help="write the generated leaderboard of docs/benchmark.md from the run's "
                       "recorded outcomes (--check compares)")
    p.add_argument("--check", action="store_true", help="write nothing; exit 1 unless the guide holds the leaderboard "
                   "as generated")
    p.add_argument("--guide", help="the guide to write (default: docs/benchmark.md)")
    p.set_defaults(fn=cmd_bench_leaderboard)
    p = sub.add_parser("task-card", help="write each controlled task's card: the checks that need no human, run, and "
                       "what still needs a human (docs/task_cards/)")
    p.add_argument("tasks", nargs="+", metavar="TASK", help="task directories, e.g. tasks/CS-01")
    p.add_argument("--out", help="output directory (default: docs/task_cards)")
    p.add_argument("--check", action="store_true", help="write nothing; exit 1 unless the cards on disk are identical")
    p.set_defaults(fn=cmd_task_card)
    p = sub.add_parser("reconstruction-check", help="check a task's base snapshot against its session transcript and captured "
                       "states; for a natural PR-review task, print its recorded PR reconstruction check")
    p.add_argument("task", help=TASK_HELP)
    p.add_argument("--write", action="store_true", help="write tasks/<id>/reconstruction_check.json "
                   "(refused for a natural PR-review task, whose record compile-pr-task writes)")
    p.set_defaults(fn=cmd_reconstruction_check)
    p = sub.add_parser("compile-pr-task", help="compile a natural PR-review family (an AIDev S9 survivor) into <out>/NP-<k>/ "
                       "(git-ignored); exit 1 if it is rejected at S10")
    p.add_argument("pr_id", type=int); p.add_argument("--out", default=str(REPO / "data" / "natural" / "tasks"))
    p.add_argument("--plan-only", action="store_true", help="plan only: base, fidelity, licence check and planned closure; "
                   "nothing is built or written but the fetch log (blobs it reads are fetched within the caps)")
    p.add_argument("--qualifying", help="s9_qualifying.json (default: the S9 record outside the repository)")
    p.add_argument("--aidev-data", help="directory of the AIDev v5 parquet files")
    p.add_argument("--snapshots", help="base snapshots (default: <out>/../snapshots)")
    p.add_argument("--fetch-log", help="fetch log, JSON lines (default: <out>/../s10_fetch_log.jsonl)")
    p.set_defaults(fn=cmd_compile_pr_task)
    p = sub.add_parser("natural-index", help="write the committed index of the natural PR-review tasks (no text)")
    p.add_argument("--tasks", default=str(REPO / "data" / "natural" / "tasks"),
                   help="the directory of the natural tasks (default: data/natural/tasks)")
    p.add_argument("--out", help="default: data/manifests/natural_tasks_index.json")
    p.add_argument("--qualifying", help="s9_qualifying.json, for the families not built yet")
    p.set_defaults(fn=cmd_natural_index)

    ap.epilog = _epilog(list(sub.choices))
    a = ap.parse_args(argv)
    if roots.REPO_PROBLEM and a.cmd not in _WITHOUT_REPOSITORY:
        raise SystemExit(f"{a.cmd} refused: {roots.REPO_PROBLEM}")
    warning = _checkout_warning()
    if warning:
        print(warning, file=sys.stderr)
    from pydantic import ValidationError

    from .sandbox.docker_runner import DockerUnavailable, ImageBuildError, WheelDownloadError

    try:
        try:
            a.fn(a)
        finally:
            sys.stdout.flush()  # a closed pipe is met here, not in the interpreter's flush at exit
    except DockerUnavailable as exc:  # any command that reaches a sandbox (audit, sandbox-python, ...): one line, exit 2
        raise _no_docker(a.cmd, exc) from None
    except WheelDownloadError as exc:  # an image's wheels could not be downloaded (no pip, or pip failed): exit 1
        raise SystemExit(f"tracecontract {a.cmd}: {exc}") from None
    except ImageBuildError as exc:  # a daemon answers, but an image could not be built: one line, exit 1
        raise SystemExit(_image_build_failure(a.cmd, exc)) from None
    except BrokenPipeError:  # the reader of the output went away (`| head`): stop without a message, as other tools do
        _quiet_stdout()
        raise SystemExit(1) from None
    except (OSError, ValidationError, json.JSONDecodeError) as exc:  # a file the command could not read or write
        raise SystemExit(f"tracecontract {a.cmd}: {_problem(exc)}") from None


if __name__ == "__main__":
    main()
