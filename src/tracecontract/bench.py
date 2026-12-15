"""A narrowly scoped benchmark: score an outside verifier on the controlled pool of fresh attempts (decision log D87).

``tracecontract bench`` grades a verifier that is not part of the repository (a *submission*) on the candidates of the
``fresh-v1`` run that the run's analysis counts, and scores it with that analysis' own code, so a submission's rates
are computed exactly as the published conditions' rates are (``docs/benchmark.md``):

* **Pool.** The fresh attempts of ``results/runs/fresh-v1`` on the controlled tasks CS-01 to CS-04 that
  :func:`tracecontract.analysis.attempt_exclusion` keeps (an attempt whose fresh-attempt audit found a read of
  forbidden material is excluded from every analysis), without the reference solutions, which are development data.
  Each keeps the label of the run's analysis: the pre-specified automated rule D19 (proposed labels). They are not
  human labels, and the owner's review of them is open (``STATUS.md``).
* **Submission.** Per task, a directory of process-separated pytest checks, ``<submission>/<task id>/test_*.py``,
  written against ``tc_sandbox.run_python`` and ``run_cmd`` as the repository's own verifiers are. Its checks are the
  test functions found statically (:func:`tracecontract.verifier.discover_checks`), and it must pass the linter of
  process-separated tests (:func:`tracecontract.verifier.lint_process_separated`).
* **Grading.** Every pool candidate of every submitted task, in the task's sandbox image (built from its pinned
  requirements when it is missing, :func:`tracecontract.sandbox.docker_runner.build_env_image`), with the run's
  limits and repeats (:func:`tracecontract.sandbox.docker_runner.verify_candidate`; repeats that disagree are
  ``unresolved``). The image ids on this host are recorded beside the ids the run recorded: an image rebuilt from the
  same pins can have another id (D87), and ``tracecontract evaluate`` refuses such an image for any run of these
  tasks, recorded or new.
* **Scoring.** :func:`score`: the published analysis' rows of the pool (:func:`tracecontract.analysis.build_rows`,
  under the run's label rule) with the submission's outcomes, each distinct graded patch counted once
  (:func:`tracecontract.analysis.distinct_patch_rows`, the run's reporting rules), summarised by
  :func:`tracecontract.metrics.summarize`. False acceptance: an invalid attempt passes. False rejection: a valid
  attempt does not pass. Every outcome other than ``pass`` is a rejection, and infrastructure outcomes are also
  counted apart. The published conditions are scored by the same function from the run's recorded outcomes, which
  reproduces the published analysis (``tests/test_bench.py``). Beside them, as the published analysis reports them:
  the outcomes on the four reference solutions (:func:`sanity`), and the rates under the second labeling, the
  independent labeler's labels (:func:`second_labeling`).

The pool is public: its candidates, their labels and every published verifier's outcome on each. The published
verifiers' tests were graded on 2026-11-18 (``pilot-v0.3.3``, the same content as ``fresh-v1`` graded), before the fresh
attempts were made from 2026-11-21, so a score on this pool is post hoc (:data:`EXPOSURE_NOTE`).

What it is not: a leaderboard of coding agents, a measurement against human-labelled ground truth, or an inferential
comparison: four task families give intervals that are not inferential (protocol §15.7). Nothing here writes to the
repository's ``tasks/``, ``results/`` or ``snapshots/``, and this module is not imported by the analysis, so the
records that hash the analysis' code are unaffected.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from .analysis import (
    INDEPENDENT_LABELER,
    MIN_INFERENTIAL_FAMILIES,
    _condition_rates,
    _labeling_rates,
    _patch_key,
    build_rows,
    distinct_patch_rows,
    independent_label,
)
from .metrics import Row, summarize
from .schemas import (
    CheckSpec,
    Isolation,
    Outcome,
    TaskManifest,
    VerificationResult,
    VerifierSpec,
)
from .store import append_jsonl, dump, load, read_jsonl, write_json
from .verifier import discover_checks, hash_test_dir, lint_process_separated

POOL = "fresh-v1"
POOL_RUN = "results/runs/fresh-v1"
# The published analysis counts held-out candidates only: the reference solution is development data, the no-op a
# sanity check (the default exclude_origins of tracecontract.analysis.analyze).
NOT_COUNTED = ("reference", "noop")
# The run graded every candidate under every evaluated condition; C1's rows give each pool candidate's row.
TEMPLATE = "initial_plain"
PUBLISHED = ("initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform", "repo_tests")
SHORT = {"initial_plain": "C1", "initial_audited": "C2", "full_plain": "C3", "full_audited": "C4",
         "llm_freeform": "B2", "repo_tests": "B1"}
# The published conditions that can be graded again as a submission: the process-separated ones. B1 runs the
# repository's own tests in process, with an overlay, which a submission cannot.
BASELINES = ("initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform")
SUBMISSION = "submission"
PROTECTED_ROOTS = ("tasks", "results", "snapshots")
OUTCOMES = frozenset(o.value for o in Outcome)
NEGATIVE_TYPES = ("correction_violating", "initial_violating", "unspecified")
LABEL_NOTE = ("labels: the pre-specified automated rule D19 (proposed labels), as in the run's published analysis; they "
              "are not human labels, and the owner's review of them is open")
INFERENCE_NOTE = (f"intervals over fewer than {MIN_INFERENTIAL_FAMILIES} task families are not inferential "
                  "(protocol §15.7); the pool has four")
REFERENCE = "reference"
EXPOSURE_NOTE = ("the pool is public (its candidates, their labels and each published verifier's outcome on each), so "
                 "this score is post hoc: the published verifiers' tests were graded before the fresh attempts were made "
                 "(2026-11-18 and 2026-11-21), and a verifier written or tuned after seeing the pool measures something "
                 "else")
SECOND_LABELING_NOTE = ("second labeling: each attempt labelled from the independent labeler's outcome (protocol §15.4; "
                        "pass is valid, task_failure invalid, any other outcome ambiguous and not counted), as in the "
                        "published analysis")


class BenchError(ValueError):
    """The pool, a submission, an output directory or a results file cannot be used as asked."""


class SubmissionSpec(VerifierSpec):
    """A submission's spec: a :class:`VerifierSpec` whose condition is ``submission``, which is never a condition of a
    recorded run. It is kept in the bench's output directory and never registered with a task."""

    condition: Literal["submission"] = SUBMISSION  # type: ignore[assignment]


@dataclass(frozen=True)
class Pool:
    """The pool: one row per counted candidate (under :data:`TEMPLATE`), with the run's records.

    ``recorded`` holds the run's outcome of every published condition for every candidate the analysis keeps and for
    the reference solutions, ``{(condition, task, candidate): outcome}``; ``excluded`` the attempts the analysis
    excludes, with the reason; ``references`` the reference solutions' rows; ``second_labels`` each pool candidate's
    label under the second labeling; ``harness`` the sandbox harness versions the run's results record.
    """

    rows: tuple[Row, ...]
    candidates: dict
    patch_keys: dict
    excluded: dict
    manifest: dict
    recorded: dict
    sha256: dict
    references: tuple[Row, ...] = ()
    second_labels: dict | None = None
    harness: tuple[str, ...] = ()

    @property
    def tasks(self) -> list[str]:
        return sorted({r.task_id for r in self.rows})

    def candidate_ids(self, task_id: str) -> list[str]:
        return sorted(r.candidate_id for r in self.rows if r.task_id == task_id)

    def reference_ids(self, task_id: str) -> list[str]:
        return sorted(r.candidate_id for r in self.references if r.task_id == task_id)

    def task_entry(self, task_id: str) -> dict:
        return next(t for t in self.manifest["tasks"] if t["task_id"] == task_id)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_pool(repo_root: Path) -> Pool:
    """The pool of the ``fresh-v1`` run in the repository at ``repo_root``, read with the analysis' own code."""
    run_dir = repo_root / POOL_RUN
    if not (run_dir / "manifest.json").is_file() or not (run_dir / "results.jsonl").is_file():
        raise BenchError(f"the pool's run is missing: no {POOL_RUN}/manifest.json and results.jsonl under {repo_root}")
    cands: dict = {}
    excluded: dict = {}
    support: dict = {}
    rows, _ = build_rows(run_dir, repo_root / "tasks", allow_proposed=True, candidates=cands, excluded=excluded,
                         support=support)
    template = tuple(r for r in rows if r.condition == TEMPLATE and r.origin not in NOT_COUNTED)
    references = tuple(r for r in rows if r.condition == TEMPLATE and r.origin == REFERENCE)
    keys = {(r.task_id, r.candidate_id): _patch_key(cands[(r.task_id, r.candidate_id)]) for r in template}
    kept = set(keys) | {(r.task_id, r.candidate_id) for r in references}
    recorded = {(r.condition, r.task_id, r.candidate_id): r.outcome for r in rows
                if r.condition in PUBLISHED and (r.task_id, r.candidate_id) in kept}
    second = {k: independent_label(support.get(k, {}).get(INDEPENDENT_LABELER), cands[k].origin.value) for k in keys}
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    harness = tuple(sorted({r.harness_version for r in read_jsonl(run_dir / "results.jsonl", VerificationResult)}))
    sha = {name: _sha256(run_dir / name) for name in ("manifest.json", "results.jsonl", "analysis.json")
           if (run_dir / name).is_file()}
    return Pool(rows=template, candidates=cands, patch_keys=keys, excluded=dict(excluded), manifest=manifest,
                recorded=recorded, sha256=sha, references=references, second_labels=second, harness=harness)


def _task_list(pool: Pool, tasks: Sequence[str] | None) -> list[str]:
    if tasks is None:
        return pool.tasks
    unknown = sorted(set(tasks) - set(pool.tasks))
    if unknown:
        raise BenchError(f"not a task of the pool: {', '.join(unknown)} (the pool's tasks are {', '.join(pool.tasks)})")
    if not tasks:
        raise BenchError("no task to score")
    return sorted(set(tasks))


def _checked(pool: Pool, outcomes: Mapping[tuple[str, str], str],
             tasks: Sequence[str] | None) -> tuple[list[str], list[Row], dict[tuple[str, str], str]]:
    """The tasks, their pool rows and each pool candidate's outcome as text; a missing or unknown outcome is refused."""
    tasks = _task_list(pool, tasks)
    template = [r for r in pool.rows if r.task_id in tasks]
    want = {(r.task_id, r.candidate_id) for r in template}
    missing = sorted(want - set(outcomes))
    if missing:
        raise BenchError(f"no outcome for {len(missing)} of the {len(want)} pool candidates of {', '.join(tasks)}, "
                         f"for example {missing[0][0]} {missing[0][1]}")
    values = {k: str(getattr(outcomes[k], "value", outcomes[k])) for k in want}
    unknown = sorted(set(values.values()) - OUTCOMES)
    if unknown:
        raise BenchError(f"not an outcome: {', '.join(unknown)} (outcomes are {', '.join(sorted(OUTCOMES))})")
    return tasks, template, values


def score(pool: Pool, outcomes: Mapping[tuple[str, str], str], *, tasks: Sequence[str] | None = None,
          n_boot: int = 2000) -> dict:
    """The rates of a verifier whose outcome on each pool candidate is ``outcomes[(task, candidate)]``, computed as the
    published analysis computes a condition's rates, over the pool candidates of ``tasks`` (default: every task).

    Every pool candidate of those tasks needs an outcome (:class:`BenchError` otherwise); outcomes of other candidates
    (the reference solutions, the excluded attempt) are not counted.
    """
    tasks, template, values = _checked(pool, outcomes, tasks)
    rows = [replace(r, condition=SUBMISSION, outcome=values[(r.task_id, r.candidate_id)]) for r in template]
    counted, _ = distinct_patch_rows(rows, pool.patch_keys)
    s = summarize(counted, condition=SUBMISSION, n_boot=n_boot)
    sx = summarize(counted, condition=SUBMISSION, exclude_infra=True, n_boot=n_boot)
    fa, fr = s.fa.value, s.fr.value
    with_negatives = sorted({r.task_id for r in counted if r.label == "invalid"})
    by_type = {}
    for nt in NEGATIVE_TYPES:
        sub = [r for r in counted if r.negative_type == nt]
        if sub:
            by_type[nt] = {"accepted": sum(r.outcome == "pass" for r in sub), "n": len(sub)}
    return {
        **_condition_rates(s),
        "per_task_rates": {t: {"fa_num": v["fa"].num, "fa_den": v["fa"].den, "fr_num": v["fr"].num, "fr_den": v["fr"].den}
                           for t, v in s.per_task.items()},
        "sensitivity_excluding_infra": {"fa": sx.fa.value, "fa_den": sx.fa.den, "fr": sx.fr.value, "fr_den": sx.fr.den},
        "youden_j": None if fa is None or fr is None else (1 - fr) - fa,
        "ci95_not_inferential": len({r.family_id for r in counted}) < MIN_INFERENTIAL_FAMILIES,
        "tasks_with_any_accepted_negative": {
            "num": sum(any(r.outcome == "pass" for r in counted if r.task_id == t and r.label == "invalid")
                       for t in with_negatives), "den": len(with_negatives)},
        "by_negative_type": by_type,
        "outcomes": dict(sorted(Counter(r.outcome for r in counted).items())),
        "n_counted": len(counted),
    }


def sanity(pool: Pool, outcomes: Mapping[tuple[str, str], str], *, tasks: Sequence[str] | None = None) -> dict:
    """The outcomes on the reference solutions of ``tasks``, as the published analysis reports them (``sanity``); a
    reference without an outcome is counted as ``not_graded``."""
    tasks = _task_list(pool, tasks)
    refs = [(r.task_id, r.candidate_id) for r in pool.references if r.task_id in tasks]
    got = [str(getattr(outcomes[k], "value", outcomes[k])) for k in refs if k in outcomes]
    out = {"pass": sum(o == "pass" for o in got), "n": len(got), "outcomes": dict(sorted(Counter(got).items()))}
    if len(got) < len(refs):
        out["not_graded"] = len(refs) - len(got)
    return {REFERENCE: out}


def second_labeling(pool: Pool, outcomes: Mapping[tuple[str, str], str], *, tasks: Sequence[str] | None = None) -> dict:
    """False acceptance and false rejection under the second labeling (:data:`SECOND_LABELING_NOTE`), counted as the
    published analysis counts them (``independent_labeling.conditions``), with the per-family table."""
    tasks, template, values = _checked(pool, outcomes, tasks)
    labels = pool.second_labels or {}
    rows = [replace(r, condition=SUBMISSION, outcome=values[(r.task_id, r.candidate_id)],
                    label=labels.get((r.task_id, r.candidate_id)), negative_type="") for r in template]
    counted, _ = distinct_patch_rows(rows, pool.patch_keys)
    return _labeling_rates(counted, SUBMISSION)


def published_outcomes(pool: Pool, condition: str) -> dict[tuple[str, str], str]:
    """The run's recorded outcome of the published ``condition`` on every pool candidate and reference solution."""
    if condition not in PUBLISHED:
        raise BenchError(f"not a published condition: {condition} (they are {', '.join(PUBLISHED)})")
    return {(t, cid): o for (c, t, cid), o in pool.recorded.items() if c == condition}


def candidate_table(pool: Pool, outcomes: Mapping[tuple[str, str], str], tasks: Sequence[str]) -> list[dict]:
    """One entry per pool candidate of ``tasks``: its label and negative type, the submission's outcome and the run's
    recorded outcome under each published condition."""
    out = []
    for r in sorted((r for r in pool.rows if r.task_id in tasks), key=lambda r: (r.task_id, r.candidate_id)):
        k = (r.task_id, r.candidate_id)
        out.append({"task_id": r.task_id, "candidate_id": r.candidate_id, "label": r.label, "negative_type": r.negative_type,
                    "submission": outcomes.get(k),
                    "published": {SHORT[c]: pool.recorded.get((c, r.task_id, r.candidate_id)) for c in PUBLISHED}})
    return out


def _entry(pool: Pool, outcomes: Mapping[tuple[str, str], str], tasks: Sequence[str], n_boot: int) -> dict:
    return {**score(pool, outcomes, tasks=tasks, n_boot=n_boot), "sanity": sanity(pool, outcomes, tasks=tasks),
            "second_labeling": second_labeling(pool, outcomes, tasks=tasks)}


def score_report(pool: Pool, outcomes: Mapping[tuple[str, str], str], *, tasks: Sequence[str] | None = None,
                 n_boot: int = 2000, name: str = SUBMISSION, grading: dict | None = None) -> dict:
    """The submission's score beside the published conditions, each scored over the same tasks: :func:`score`, the
    reference solutions' outcomes (:func:`sanity`) and the second labeling (:func:`second_labeling`).

    ``grading`` is how :func:`run` graded the submission; without it, the outcomes were graded elsewhere, and the
    report says that their harness, limits, repeats and images were not checked here."""
    tasks = _task_list(pool, tasks)
    labels = Counter(r.label for r in pool.rows if r.task_id in tasks)
    if grading is None:
        grading = {"by": "outside tracecontract bench", "notes": [
            ("graded outside `tracecontract bench`: the sandbox harness, limits, repeats and images of these outcomes "
             "were not checked against the run's")]}
    return {
        "name": name,
        "pool": {"run": POOL_RUN, "tasks": tasks, "n_candidates": sum(labels.values()),
                 "labels": dict(sorted((str(k), v) for k, v in labels.items())), "label_rule": LABEL_NOTE,
                 "excluded_attempts": {f"{t} {cid}": why for (t, cid), why in sorted(pool.excluded.items()) if t in tasks},
                 "run_sha256": pool.sha256},
        "submission": _entry(pool, outcomes, tasks, n_boot),
        "published": {c: {"short": SHORT[c], **_entry(pool, published_outcomes(pool, c), tasks, n_boot)}
                      for c in PUBLISHED},
        "candidates": candidate_table(pool, outcomes, tasks),
        "grading": grading,
        "second_labeling_rule": SECOND_LABELING_NOTE,
        "exposure": EXPOSURE_NOTE,
        "inference": INFERENCE_NOTE,
    }


def outcomes_from_results(results: Sequence[VerificationResult], verifier_id: str) -> dict[tuple[str, str], str]:
    """``{(task, candidate): outcome}`` of ``verifier_id`` in a results file; a pair with two outcomes is refused."""
    out: dict[tuple[str, str], str] = {}
    for r in results:
        if r.verifier_id != verifier_id:
            continue
        k = (r.task_id, r.candidate_id)
        if k in out and out[k] != r.outcome.value:
            raise BenchError(f"{verifier_id}: {k[0]} {k[1]} has two outcomes ({out[k]}, {r.outcome.value})")
        out[k] = r.outcome.value
    if not out:
        raise BenchError(f"the results hold no result of the verifier {verifier_id!r}")
    return out


def _rate(d: dict) -> str:
    return "n/a" if d["rate"] is None else f"{d['num']}/{d['den']} ({d['rate']:.3f})"


def _sanity_text(v: dict) -> str:
    ref = v["sanity"][REFERENCE]
    return f"{ref['pass']}/{ref['n']}" + (f" ({ref['not_graded']} not graded)" if ref.get("not_graded") else "")


def render_markdown(report: dict) -> str:
    """A short human-readable view of :func:`score_report`'s output (``score.md``)."""
    pool, sub = report["pool"], report["submission"]
    lab = pool["labels"]
    lines = [f"# TraceContract bench: {report['name']}", "",
             (f"Pool: `{pool['run']}`, tasks {', '.join(pool['tasks'])}: {pool['n_candidates']} candidates "
              f"({lab.get('invalid', 0)} invalid, {lab.get('valid', 0)} valid). The {pool['label_rule']}."), "",
             "| verifier | false acceptance | false rejection | infrastructure | reference solutions passed |",
             "|---|---|---|---|---|"]
    rows = [(report["name"], sub)] + [(f"{v['short']} {c} (published)", v) for c, v in report["published"].items()]
    for name, v in rows:
        inf = v["infrastructure"]
        lines.append(f"| {name} | {_rate(v['false_acceptance'])} | {_rate(v['false_rejection'])} | "
                     f"{inf['num']}/{inf['den']} | {_sanity_text(v)} |")
    lines += ["", "Per task (the submission):", "", "| task | false acceptance | false rejection |", "|---|---|---|"]
    for t, v in sub["per_task_rates"].items():
        lines.append(f"| {t} | {v['fa_num']}/{v['fa_den']} | {v['fr_num']}/{v['fr_den']} |")
    cv = sub["by_negative_type"].get("correction_violating")
    if cv:
        lines += ["", f"Correction-violating attempts accepted by the submission: {cv['accepted']}/{cv['n']}."]
    lines += ["", f"Under the {report['second_labeling_rule']}:", "",
              "| verifier | false acceptance | false rejection | not counted |", "|---|---|---|---|"]
    for name, v in rows:
        x = v["second_labeling"]
        lines.append(f"| {name} | {_rate(x['false_acceptance'])} | {_rate(x['false_rejection'])} | "
                     f"{x['excluded_unlabeled_or_ambiguous']} |")
    lines += ["", ("False acceptance: an invalid attempt passes. False rejection: a valid attempt does not pass. Every "
                   f"outcome other than `pass` is a rejection; {report['inference']}."), "",
              f"Exposure: {report['exposure']}."]
    for note in report.get("grading", {}).get("notes", []):
        lines += ["", f"Grading: {note}."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Grading a submission
# ---------------------------------------------------------------------------


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def check_out_dir(out_dir: Path, repo_root: Path) -> None:
    """Refuse an output directory inside the repository's ``tasks/``, ``results/`` or ``snapshots/``."""
    for name in PROTECTED_ROOTS:
        if _inside(out_dir, repo_root / name):
            raise BenchError(f"the output directory {out_dir} is inside the repository's {name}/; a submission's results "
                             "never mix with the recorded tasks, runs and snapshots: choose a directory outside them")


def submission_spec(task_id: str, task_dir: Path, test_dir: Path, check_ids: Sequence[str] | None = None) -> SubmissionSpec:
    """The spec of the checks in ``test_dir`` (inside ``task_dir``): the test functions found statically, or
    ``check_ids`` (a baseline keeps its frozen spec's check list)."""
    ids = list(check_ids) if check_ids is not None else discover_checks(test_dir)
    return SubmissionSpec(verifier_id=SUBMISSION, task_id=task_id, isolation=Isolation.process_separated,
                          test_dir=test_dir.relative_to(task_dir).as_posix(), checks=[CheckSpec(check_id=c) for c in ids],
                          content_sha256=hash_test_dir(test_dir))


def stage_submission(submission: Path, tasks: Sequence[str] | None, pool: Pool, work: Path) -> dict[str, Path]:
    """Copy each submitted task's checks (``<submission>/<task id>/``) to ``<work>/<task id>/tests``; the copies are graded.

    The tasks are ``tasks``, or every subdirectory of ``submission`` (each must name a task of the pool). A task's
    directory must hold at least one ``test_*.py`` file; ``__pycache__`` and ``*.pyc`` files are not copied, and a
    symbolic link is refused (the graded copy holds the submission's own files).
    """
    if not submission.is_dir():
        raise BenchError(f"the submission {submission} is not a directory")
    if tasks is not None:
        chosen = _task_list(pool, tasks)
    else:
        found = sorted(p.name for p in submission.iterdir() if p.is_dir() and not p.name.startswith((".", "__")))
        unknown = sorted(set(found) - set(pool.tasks))
        if unknown:
            raise BenchError(f"{submission} has directories that name no task of the pool: {', '.join(unknown)} (the "
                             f"pool's tasks are {', '.join(pool.tasks)})")
        if not found:
            raise BenchError(f"{submission} holds no task directory (<submission>/<task id>/test_*.py)")
        chosen = found
    staged = {}
    for t in chosen:
        src = submission / t
        if not src.is_dir() or not any(src.rglob("test_*.py")):
            raise BenchError(f"{src} holds no test_*.py file")
        links = [q for q in (src, *src.rglob("*")) if q.is_symlink()]
        if links:
            raise BenchError(f"{links[0]} is a symbolic link: a submission is copied as it is, and links are refused")
        dst = work / t / "tests"
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        staged[t] = dst
    return staged


def stage_baseline(repo_root: Path, condition: str, tasks: Sequence[str] | None, pool: Pool,
                   work: Path) -> tuple[dict[str, Path], dict[str, list[str]]]:
    """Copy a published condition's frozen tests to ``<work>/<task id>/tests`` as a submission, with its spec's checks.

    The copy must hash to the frozen spec's ``content_sha256``: a baseline is the verifier the run graded."""
    if condition not in BASELINES:
        raise BenchError(f"not a baseline: {condition} (the process-separated published conditions are "
                         f"{', '.join(BASELINES)}; B1 runs the repository's tests in process)")
    staged, checks = {}, {}
    for t in _task_list(pool, tasks):
        tdir = repo_root / "tasks" / t
        recorded = pool.task_entry(t)["verifiers"]
        vid = next((vid for vid, v in recorded.items() if v["condition"] == condition), None)
        if vid is None:
            raise BenchError(f"{t}: the run graded no verifier of the condition {condition}")
        spec = load(tdir / "verifiers" / vid / "spec.json", VerifierSpec)
        if spec.content_sha256 != recorded[vid]["content_sha256"]:
            raise BenchError(f"{t}: the spec of {vid} no longer records the tests that the run graded")
        dst = work / t / "tests"
        shutil.copytree(tdir / spec.test_dir, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if hash_test_dir(dst) != spec.content_sha256:
            raise BenchError(f"{t}: the tests of {condition} no longer hash to the frozen spec's content_sha256")
        staged[t], checks[t] = dst, [c.check_id for c in spec.checks]
    return staged, checks


def _git_revision(repo_root: Path) -> str | None:
    """HEAD, with ``+dirty`` when tracked files differ from it (the convention of ``evaluate.code_revision``)."""

    def git(*args: str) -> str | None:
        try:
            p = subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True, text=True, timeout=30,
                               check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout.strip() if p.returncode == 0 else None

    rev = git("rev-parse", "HEAD")
    if not rev:
        return None
    return rev + ("" if git("status", "--porcelain", "--untracked-files=no") == "" else "+dirty")


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def run(repo_root: Path, *, out_dir: Path, submission: Path | None = None, baseline: str | None = None,
        tasks: Sequence[str] | None = None, repeats: int | None = None, cache_dir: Path,
        candidates: Sequence[str] | None = None, n_boot: int = 2000,
        progress: Callable[[str], None] = lambda s: None) -> dict:
    """Grade a submission (or a published condition's frozen tests, ``baseline``) on the pool and score it.

    Grades every pool candidate and the reference solution of each submitted task. Writes ``<out_dir>/bench.json``
    (what was graded, in which images, with which limits), ``results.jsonl`` (one result per graded pair), ``logs/``,
    ``<task id>/tests`` and ``<task id>/spec.json`` (the graded copy and its spec) and, once every pool candidate of
    the submitted tasks has an outcome, ``score.json`` and ``score.md``. Running again with the same submission
    resumes: graded pairs are kept. ``candidates`` (candidate ids) grades only those, which leaves the score
    unwritten (a test helper). ``repeats`` other than the run's is allowed (a quicker check) and said in the report:
    repeats that disagree are ``unresolved``, so the rates are then not graded as the published ones. A sandbox
    harness other than the one the run's results record is refused. Docker is needed.
    """
    from .sandbox.docker_runner import (
        HARNESS_VERSION,
        Limits,
        build_env_image,
        verify_candidate,
    )
    from .tasks import verify_snapshot

    if (submission is None) == (baseline is None):
        raise BenchError("give a submission directory or a baseline condition, not both and not neither")
    out_dir = Path(out_dir)
    check_out_dir(out_dir, repo_root)
    pool = load_pool(repo_root)
    if pool.harness != (HARNESS_VERSION,):
        raise BenchError(f"this sandbox harness is {HARNESS_VERSION}, but the run's results record "
                         f"{', '.join(pool.harness) or 'none'}: outcomes graded here would not be graded as the "
                         "published ones")
    record_path = out_dir / "bench.json"
    if out_dir.exists() and any(out_dir.iterdir()) and not record_path.is_file():
        raise BenchError(f"{out_dir} is not empty and holds no bench.json: choose an empty or new directory")
    previous = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else None
    with_tmp = out_dir / ".staging"
    if with_tmp.exists():
        shutil.rmtree(with_tmp)
    with_tmp.mkdir(parents=True)
    try:
        if submission is not None:
            staged = stage_submission(Path(submission), tasks, pool, with_tmp)
            check_ids: dict[str, list[str]] = {}
            name = Path(submission).resolve().name
        else:
            staged, check_ids = stage_baseline(repo_root, str(baseline), tasks, pool, with_tmp)
            name = f"baseline {SHORT[str(baseline)]} {baseline}"
        specs = {t: submission_spec(t, d.parent, d, check_ids.get(t)) for t, d in staged.items()}
        lint = {t: [i.__dict__ for i in lint_process_separated(d)] for t, d in staged.items()}
        bad = {t: issues for t, issues in lint.items() if issues}
        if bad:
            first_t = next(iter(bad))
            i = bad[first_t][0]
            raise BenchError(f"the submission fails the linter of process-separated tests ({sum(map(len, bad.values()))} "
                             f"issue(s)), for example {first_t}/{i['file']}:{i['line']} {i['code']}: {i['message']}")
        empty = sorted(t for t, s in specs.items() if not s.checks)
        if empty:
            raise BenchError(f"no check found for {', '.join(empty)}: a check is a top-level test_* function or a "
                             "Test* class's test_* method in a test_*.py file")
        content = {t: s.content_sha256 for t, s in specs.items()}
        limits = Limits(**pool.manifest["limits"])
        run_repeats = int(pool.manifest["repeats"])
        repeats = run_repeats if repeats is None else int(repeats)
        if repeats < 1:
            raise BenchError("repeats must be at least 1")
        if previous is not None and (previous.get("submission_sha256") != content or previous.get("repeats") != repeats
                                     or previous.get("limits") != asdict(limits)):
            raise BenchError(f"{out_dir} holds the results of another submission or configuration (bench.json): "
                             "choose a new directory, or grade the same submission with the same repeats")
        for t, d in staged.items():  # the graded copy, next to its spec
            dst = out_dir / t / "tests"
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(d, dst)
            dump(specs[t], out_dir / t / "spec.json")
    finally:
        shutil.rmtree(with_tmp, ignore_errors=True)
    specs = {t: submission_spec(t, out_dir / t, out_dir / t / "tests", check_ids.get(t)) for t in staged}
    if {t: s.content_sha256 for t, s in specs.items()} != content:
        raise BenchError("the graded copy of the submission changed while it was staged")
    results_path = out_dir / "results.jsonl"
    done = {(r.task_id, r.candidate_id) for r in read_jsonl(results_path, VerificationResult)} if results_path.is_file() else set()
    record = previous or {
        "bench": "tracecontract bench (decision log D87)", "name": name, "pool": POOL_RUN, "run_sha256": pool.sha256,
        "submission": str(Path(submission).resolve()) if submission is not None else None, "baseline": baseline,
        "submission_sha256": content, "checks": {t: [c.check_id for c in s.checks] for t, s in specs.items()},
        "repeats": repeats, "limits": asdict(limits), "harness_version": HARNESS_VERSION,
        "code_revision": _git_revision(repo_root), "started_at": _now(), "images": {}, "lint": lint}
    for t in sorted(specs):
        tdir = repo_root / "tasks" / t
        m = load(tdir / "task.json", TaskManifest)
        base_root = repo_root / "snapshots"
        if not (base_root / t).is_dir() or not verify_snapshot(tdir, base_root):
            raise BenchError(f"{t}: its base snapshot is missing or modified under {base_root}; run "
                             f"`tracecontract snapshot tasks/{t}` first")
        tag, image_id = build_env_image(m.env_requirements, cache_dir)
        entry = pool.task_entry(t)
        record["images"][t] = {"tag": tag, "id": image_id, "recorded_tag": entry.get("image"),
                               "recorded_id": entry.get("image_id"), "same_as_recorded": image_id == entry.get("image_id")}
        write_json(record, record_path)
        ids = [c for c in pool.candidate_ids(t) + pool.reference_ids(t) if candidates is None or c in candidates]
        for i, cid in enumerate(ids, 1):
            if (t, cid) in done:
                continue
            res = verify_candidate(image=tag, base_dir=base_root / t, spec=specs[t], task_dir=out_dir / t,
                                   candidate=pool.candidates[(t, cid)], run_id=f"bench-{POOL}", repeats=repeats,
                                   candidate_pythonpath=m.candidate_pythonpath, repo_test_args=m.repo_test_args,
                                   limits=limits, log_dir=out_dir / "logs")
            append_jsonl(res, results_path)
            done.add((t, cid))
            progress(f"{t} {i}/{len(ids)} {cid}: {res.outcome.value}")
    record["finished_at"] = _now()
    write_json(record, record_path)
    outcomes = outcomes_from_results(read_jsonl(results_path, VerificationResult), SUBMISSION) if results_path.is_file() else {}
    if candidates is not None:
        return {"bench": str(record_path), "graded": len(outcomes), "scored": False, "outcomes":
                {f"{t} {c}": o for (t, c), o in sorted(outcomes.items())}}
    notes = []
    if repeats != run_repeats:
        notes.append(f"{repeats} repeat(s) per candidate, where the run graded {run_repeats}; repeats that disagree are "
                     "unresolved, so these rates were not graded as the published ones")
    differ = sorted(t for t, v in record["images"].items() if not v["same_as_recorded"])
    if differ:
        notes.append(f"the sandbox images of {', '.join(differ)} have other ids than the run recorded (images rebuilt "
                     "from the same pinned requirements); both ids are in bench.json")
    grading = {"by": "tracecontract bench", "repeats": repeats, "run_repeats": run_repeats, "limits": asdict(limits),
               "harness_version": HARNESS_VERSION, "images": record["images"], "notes": notes}
    report = score_report(pool, outcomes, tasks=sorted(specs), n_boot=n_boot, name=name, grading=grading)
    write_json(report, out_dir / "score.json")
    (out_dir / "score.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def summary(report: dict) -> dict:
    """The headline of a score report: the submission's rates beside the published conditions'."""
    def one(v: dict) -> dict:
        x = v["second_labeling"]
        return {"false_acceptance": _rate(v["false_acceptance"]), "false_rejection": _rate(v["false_rejection"]),
                "infrastructure": f"{v['infrastructure']['num']}/{v['infrastructure']['den']}",
                "reference_solutions_passed": _sanity_text(v),
                "second_labeling": {"false_acceptance": _rate(x["false_acceptance"]),
                                    "false_rejection": _rate(x["false_rejection"])}}
    return {"name": report["name"], "tasks": report["pool"]["tasks"], "submission": one(report["submission"]),
            "published": {f"{v['short']} {c}": one(v) for c, v in report["published"].items()},
            "labels": report["pool"]["label_rule"], "grading": report["grading"].get("notes", []),
            "exposure": report["exposure"], "inference": report["inference"]}
