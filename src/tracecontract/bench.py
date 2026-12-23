"""A narrowly scoped benchmark: score an outside verifier on the controlled pool of fresh attempts (decision log D87).

``tracecontract bench`` grades a verifier that is not part of the repository (a *submission*) on the candidates of the
``fresh-v1`` run that the run's analysis counts, and scores it with that analysis' own code, so a submission's rates
are computed exactly as the published conditions' rates are (``docs/benchmark.md``):

* **Pool.** The fresh attempts of ``results/runs/fresh-v1`` on the controlled tasks CS-01 to CS-04 that
  :func:`tracecontract.analysis.attempt_exclusion` keeps (an attempt whose fresh-attempt audit found a read of
  forbidden material is excluded from every analysis), without the reference solutions, which are development data.
  Each keeps the label of the run's analysis: the pre-specified automated rule D19 (proposed labels). They are not
  human labels, and no human review of them exists yet (``STATUS.md``).
* **Submission.** Per task, a directory of process-separated pytest checks, ``<submission>/<task id>/test_*.py``,
  written against ``tc_sandbox.run_python`` and ``run_cmd`` as the repository's own verifiers are. Its checks are the
  test functions found statically (:func:`tracecontract.verifier.discover_checks`), and it must pass the linter of
  process-separated tests (:func:`tracecontract.verifier.lint_process_separated`).
* **Grading.** Every pool candidate of every submitted task, in the task's sandbox image (built from its pinned
  requirements when it is missing, :func:`tracecontract.sandbox.docker_runner.build_env_image`), with the run's
  limits and repeats (:func:`tracecontract.sandbox.docker_runner.verify_candidate`; repeats that disagree are
  ``unresolved``). Before anything is written to the output directory, the submission is staged and linted outside
  it, and the host is checked (:func:`check_environment`): each submitted task's base snapshot and a Docker daemon.
  The image ids on this host are recorded beside the ids the run recorded: an image rebuilt from the same pins can
  have another id (D87), and ``tracecontract evaluate`` refuses such an image for any run of these tasks, recorded or
  new.
* **Scoring.** :func:`score`: the published analysis' rows of the pool (:func:`tracecontract.analysis.build_rows`,
  under the run's label rule) with the submission's outcomes, each distinct graded patch counted once
  (:func:`tracecontract.analysis.distinct_patch_rows`, the run's reporting rules), summarised by
  :func:`tracecontract.metrics.summarize`. False acceptance: an invalid attempt passes. False rejection: a valid
  attempt does not pass. Every outcome other than ``pass`` is a rejection, and infrastructure outcomes are also
  counted apart. The published conditions are scored by the same function from the run's recorded outcomes, which
  reproduces the published analysis (``tests/test_bench.py``). Beside them, as the published analysis reports them:
  the outcomes on the four reference solutions (:func:`sanity`), and the rates under the second labeling, the
  independent labeler's labels (:func:`second_labeling`).
* **Outcomes graded elsewhere.** ``tracecontract bench-score`` scores the same way a results file of
  ``VerificationResult`` lines (:func:`read_results`) or a JSON Lines or CSV file of ``task_id``, ``candidate_id`` and
  ``outcome`` (:func:`read_outcomes`).
* **Verifiers that are not pytest checks.** ``tracecontract bench-pool`` exports the pool for a verifier of another
  kind (:func:`export_pool`): each candidate's graded diff, its sha256 and the task's first request and correction,
  with no label, outcome or instruction variant. With ``--blind`` the ids are random and the key that maps them back
  is a separate file, which ``bench-score --key`` reads (:func:`read_pool_key`, :func:`unblind`).
* **Smoke run.** :func:`smoke` (``bench --smoke``) grades each submitted task's reference solution and its no-op once
  and reports whether each was passed or rejected as expected; it writes and scores nothing, and the no-op is not in
  the pool.
* **Leaderboard.** :func:`leaderboard`: the published conditions, two computed anchors (accept-all and reject-all)
  and the label-support verifiers, scored from the run's recorded outcomes; ``tracecontract bench-leaderboard``
  writes it into ``docs/benchmark.md`` (:func:`write_leaderboard`), and ``--check`` compares.
* **Files.** Pydantic models of the outcomes input (:class:`OutcomeRecord`), ``score.json`` (:class:`ScoreReport`),
  ``bench.json`` (:class:`BenchRecord`) and the export (:class:`PoolExport`, :class:`PoolCandidate`,
  :class:`PoolKey`); ``tracecontract bench-schemas`` writes their JSON Schemas to ``docs/bench/``
  (:func:`write_schemas`), and ``--check`` compares.

The pool is public: its candidates, their labels and every published verifier's outcome on each. The published
verifiers' tests were graded on 2026-11-18 (``pilot-v0.3.3``, the same content as ``fresh-v1`` graded), before the fresh
attempts were made from 2026-11-21, so a score on this pool is post hoc (:data:`EXPOSURE_NOTE`).

What it is not: a leaderboard of coding agents, a measurement against human-labelled ground truth, or an inferential
comparison: four task families give intervals that are not inferential (protocol §15.7). Nothing here writes to the
repository's ``tasks/``, ``results/`` or ``snapshots/`` (and ``bench-pool`` nothing inside the repository at all),
and this module is not imported by the analysis, so the records that hash the analysis' code are unaffected.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import os
import random
import re
import secrets
import shutil
import subprocess
import tempfile
import textwrap
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import roots
from .analysis import (
    INDEPENDENT_LABELER,
    MIN_INFERENTIAL_FAMILIES,
    _condition_rates,
    _labeling_rates,
    _patch_key,
    build_rows,
    candidate_label,
    distinct_patch_rows,
    independent_label,
)
from .metrics import Row, summarize
from .patches import filter_patch
from .schemas import (
    Candidate,
    CandidateOrigin,
    CheckSpec,
    Isolation,
    Outcome,
    TaskManifest,
    VerificationResult,
    VerifierSpec,
)
from .store import append_jsonl, dump, jsonl_lines, load, read_jsonl, write_json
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
# How each published condition's verifier was built (the guide's leaderboard).
BUILT = {"initial_plain": "initial-request contract, generated tests",
         "initial_audited": "initial-request contract, audited tests",
         "full_plain": "correction-aware contract, generated tests",
         "full_audited": "correction-aware contract, audited tests",
         "llm_freeform": "full session, no contract", "repo_tests": "the repository's own tests"}
# The published conditions that can be graded again as a submission: the process-separated ones. B1 runs the
# repository's own tests in process, with an overlay, which a submission cannot.
BASELINES = ("initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform")
SUBMISSION = "submission"
PROTECTED_ROOTS = ("tasks", "results", "snapshots")
OUTCOMES = frozenset(o.value for o in Outcome)
# An outcomes file may say ``fail`` for a rejection that is not an infrastructure outcome.
FAIL_ALIAS = {"fail": Outcome.task_failure.value}
OUTCOME_FIELDS = ("task_id", "candidate_id", "outcome")
NEGATIVE_TYPES = ("correction_violating", "initial_violating", "unspecified")
LABEL_NOTE = ("labels: the pre-specified automated rule D19 (proposed labels), as in the run's published analysis; they "
              "are not human labels, and no human review of them exists yet")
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
OUTSIDE_NOTE = ("graded outside `tracecontract bench`: the sandbox harness, limits, repeats and images of these outcomes "
                "were not checked against the run's, and the bench cannot tell whether the candidate ids (which name "
                "the instruction variant) or the labels were seen when they were graded")
# The guide's generated leaderboard (tracecontract bench-leaderboard).
GUIDE = "docs/benchmark.md"
BOARD_START = "<!-- leaderboard: generated by `tracecontract bench-leaderboard` from the run's records; do not edit -->"
BOARD_END = "<!-- end of the generated leaderboard -->"
GUIDE_WIDTH = 118  # the guide's prose wraps here
ANCHORS = {"accept-all": (Outcome.passed.value, "passes every candidate (computed, not graded)"),
           "reject-all": (Outcome.task_failure.value, "rejects every candidate (computed, not graded)")}
# The run's label-support verifiers, graded on every candidate of the pool beside the conditions (verifier ids).
LABEL_SUPPORT = {"reference_check": "the reference checks behind the label rule D19",
                 "independent_label": "the independent labeler, whose outcomes are the second labeling"}
# The pool exported for a verifier that is not a set of pytest checks (tracecontract bench-pool), and its key.
EXPORT = "tracecontract bench-pool"
KEY = "tracecontract bench-pool --blind"
BLIND_ID = re.compile(r"^P[0-9a-f]{6}$")  # the random id of a blinded export: P and six hexadecimal digits
EXPORT_FILES = ("README.md", "candidates.jsonl", "outcomes_template.csv", "pool.json")  # and diffs/<id>.diff
BLIND_NOTE = ("the outcomes were given under the random ids of a blinded export (`tracecontract bench-pool --blind`) "
              "and mapped back with its key; blinding hides the candidate ids, which name the instruction variant, "
              "from honest use only, since the pool's patches are public, and it hides the ids only: a diff's content "
              "can still show the variant (in CS-01, all 10 `u1` attempts edit `README.md` in their graded diffs, and "
              "1 of the 10 `final` attempts does)")
# The smoke run (tracecontract bench --smoke): what a verifier should do with each task's reference and no-op.
SMOKE_EXPECTED = {"reference": "pass", "noop": "reject"}
SMOKE_NOTE = ("a smoke run: each task's reference solution and its no-op (the unchanged base repository) graded once; "
              "nothing is written or scored, and the no-op, which is not in the pool, never enters a rate")
# The JSON Schemas of the bench's files (tracecontract bench-schemas).
SCHEMA_DIR = "docs/bench"
SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"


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

    def graded_ids(self, task_id: str) -> list[str]:
        """The candidates that ``bench`` grades for a task: its pool attempts, then its reference solutions."""
        return self.candidate_ids(task_id) + self.reference_ids(task_id)

    def task_entry(self, task_id: str) -> dict:
        """The run manifest's entry of a task; :class:`BenchError` for a task that is not the pool's."""
        entry = next((t for t in self.manifest["tasks"] if t["task_id"] == task_id), None)
        if entry is None:
            raise BenchError(f"not a task of the pool: {task_id} (the pool's tasks are {', '.join(self.tasks)})")
        return entry

    def verifier_of(self, task_id: str, condition: str) -> str:
        """The id of the verifier of ``condition`` that the run graded for a task; :class:`BenchError` if there is
        none."""
        vid = next((v for v, x in self.task_entry(task_id)["verifiers"].items() if x["condition"] == condition), None)
        if vid is None:
            raise BenchError(f"{task_id}: the run graded no verifier of the condition {condition}")
        return vid

    def known(self) -> set[tuple[str, str]]:
        """Every ``(task, candidate)`` the run graded for the pool: the pool's attempts, the reference solutions and
        the excluded attempts."""
        return ({(r.task_id, r.candidate_id) for r in (*self.rows, *self.references)} | set(self.excluded))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_pool(repo_root: Path) -> Pool:
    """The pool of the ``fresh-v1`` run in the repository at ``repo_root``, read with the analysis' own code."""
    run_dir = repo_root / POOL_RUN
    if not (run_dir / "manifest.json").is_file() or not (run_dir / "results.jsonl").is_file():
        raise BenchError(f"the pool's run is missing: no {POOL_RUN}/manifest.json and results.jsonl under {repo_root}. "
                         "The bench reads the pool from the repository root (TRACECONTRACT_REPO, else the checkout "
                         "the package was installed from, else the clone at or above the working directory): install "
                         "it in editable mode from a clone of the repository (`uv pip install -e .` in the clone), or "
                         "run it inside such a clone")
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


def violated(pool: Pool, task_id: str, candidate_id: str) -> list[str]:
    """The requirements that the label of a pool candidate says it violates (empty for a valid one), as the run's
    analysis records them (``labels.<task>.strata.fresh-v1.candidates[].violated``)."""
    lb = candidate_label(pool.candidates[(task_id, candidate_id)], "pilot")
    return list(lb.violated_requirements) if lb is not None else []


def candidate_table(pool: Pool, outcomes: Mapping[tuple[str, str], str], tasks: Sequence[str]) -> list[dict]:
    """One entry per pool candidate of ``tasks``: its label, negative type and violated requirements, the submission's
    outcome and the run's recorded outcome under each published condition."""
    out = []
    for r in sorted((r for r in pool.rows if r.task_id in tasks), key=lambda r: (r.task_id, r.candidate_id)):
        k = (r.task_id, r.candidate_id)
        out.append({"task_id": r.task_id, "candidate_id": r.candidate_id, "label": r.label, "negative_type": r.negative_type,
                    "violated": violated(pool, *k), "submission": outcomes.get(k),
                    "published": {SHORT[c]: pool.recorded.get((c, r.task_id, r.candidate_id)) for c in PUBLISHED}})
    return out


def agreement(candidates: Sequence[dict]) -> dict:
    """Per published condition, the candidates on which the submission's decision (``pass``, or a rejection) is the
    published verifier's: a description, not a paired test."""
    return {s: {"same": sum((c["submission"] == "pass") == (c["published"][s] == "pass") for c in candidates),
                "n": len(candidates)} for s in SHORT.values()}


def _entry(pool: Pool, outcomes: Mapping[tuple[str, str], str], tasks: Sequence[str], n_boot: int) -> dict:
    return {**score(pool, outcomes, tasks=tasks, n_boot=n_boot), "sanity": sanity(pool, outcomes, tasks=tasks),
            "second_labeling": second_labeling(pool, outcomes, tasks=tasks)}


def score_report(pool: Pool, outcomes: Mapping[tuple[str, str], str], *, tasks: Sequence[str] | None = None,
                 n_boot: int = 2000, name: str = SUBMISSION, grading: dict | None = None) -> dict:
    """The submission's score beside the published conditions, each scored over the same tasks: :func:`score`, the
    reference solutions' outcomes (:func:`sanity`) and the second labeling (:func:`second_labeling`), with each
    candidate's outcomes (:func:`candidate_table`) and the agreement with each published verifier (:func:`agreement`).

    ``grading`` is how :func:`run` graded the submission; without it, the outcomes were graded elsewhere, and the
    report says that their harness, limits, repeats and images were not checked here (:data:`OUTSIDE_NOTE`)."""
    tasks = _task_list(pool, tasks)
    labels = Counter(r.label for r in pool.rows if r.task_id in tasks)
    if grading is None:
        grading = outside_grading()
    candidates = candidate_table(pool, outcomes, tasks)
    return {
        "name": name,
        "pool": {"run": POOL_RUN, "tasks": tasks, "n_candidates": sum(labels.values()),
                 "labels": dict(sorted((str(k), v) for k, v in labels.items())), "label_rule": LABEL_NOTE,
                 "excluded_attempts": {f"{t} {cid}": why for (t, cid), why in sorted(pool.excluded.items()) if t in tasks},
                 "run_sha256": pool.sha256},
        "submission": _entry(pool, outcomes, tasks, n_boot),
        "published": {c: {"short": SHORT[c], **_entry(pool, published_outcomes(pool, c), tasks, n_boot)}
                      for c in PUBLISHED},
        "candidates": candidates,
        "agreement": agreement(candidates),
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


# ---------------------------------------------------------------------------
# Outcomes graded elsewhere
# ---------------------------------------------------------------------------


def _text(path: Path, what: str) -> str:
    """The UTF-8 text of ``path`` (a byte-order mark dropped); :class:`BenchError` if it cannot be read."""
    if not path.is_file():
        raise BenchError(f"the {what} {path} does not exist or is not a file")
    try:
        return path.read_text(encoding="utf-8").removeprefix("\ufeff")
    except (OSError, UnicodeDecodeError) as exc:
        raise BenchError(f"the {what} {path} cannot be read as UTF-8 text ({type(exc).__name__})") from None


def _first_problem(exc: ValueError) -> str:
    """The first problem a pydantic validation error lists, or the error's text."""
    errors = getattr(exc, "errors", None)
    if callable(errors):
        try:
            e = errors()[0]
        except (IndexError, TypeError, ValueError):
            return str(exc).splitlines()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        return f"{loc}: {e.get('msg')}" if loc else str(e.get("msg"))
    return str(exc).splitlines()[0] if str(exc) else type(exc).__name__


class _KeyTwice(ValueError):
    """A JSON object that gives a key twice: JSON readers differ on which value counts."""

    def __init__(self, key: str):
        super().__init__(f"the key {key!r} is given twice")
        self.key = key


def _json_line(line: str) -> object:
    """One line of a JSON Lines file, parsed; :class:`_KeyTwice` for an object that gives a key twice (the reader would
    otherwise keep one of the two values without a word), ``ValueError`` for a line that is not JSON or is nested
    beyond the parser's recursion limit."""
    def pairs(items: list[tuple[str, object]]) -> dict:
        twice = [k for k, n in Counter(k for k, _ in items).items() if n > 1]
        if twice:
            raise _KeyTwice(twice[0])
        return dict(items)

    try:
        return json.loads(line, object_pairs_hook=pairs)
    except RecursionError:
        raise ValueError("its values are nested too deeply to be read") from None


# What a malformed last line of the bench's results file means: grading stopped while it was written.
INTERRUPTED = ("a grading that stopped while it wrote its last line leaves such a line: remove that line, and the same "
               "`tracecontract bench` command grades the pair again")


def _result_lines(path: Path, text: str, hint: str) -> list[tuple[int, VerificationResult]]:
    """The results of the text of a results file (one ``VerificationResult`` per line), with their line numbers; a line
    that is not one is a :class:`BenchError` that names the file and the line, with ``hint`` (or, for an unfinished
    last line, :data:`INTERRUPTED`)."""
    lines = jsonl_lines(text)
    out = []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            out.append((n, VerificationResult.model_validate(_json_line(line))))
        except _KeyTwice as exc:
            raise BenchError(f"{path} line {n} gives the key {exc.key!r} twice, so which value counts is ambiguous") \
                from None
        except ValueError as exc:
            unfinished = n == len(lines) and not text.endswith("\n")
            raise BenchError(f"{path} line {n} is not a VerificationResult ({_first_problem(exc)}); "
                             f"{INTERRUPTED if unfinished else hint}") from None
    return out


def read_results(path: Path, verifier_id: str) -> dict[tuple[str, str], str]:
    """``{(task, candidate): outcome}`` of ``verifier_id`` in a results file (one ``VerificationResult`` per line, as
    ``tracecontract evaluate`` and ``bench`` write them); every problem is a :class:`BenchError` that names the file
    and the line."""
    path = Path(path)
    text = _text(path, "results file")
    results = [r for _, r in _result_lines(path, text, "a file of task_id, candidate_id and outcome is read with "
                                                       "--outcomes")]
    if not results:
        raise BenchError(f"the results file {path} holds no result")
    return outcomes_from_results(results, verifier_id)


def bench_results(path: Path, record: dict, pool: Pool, *, complete: bool) -> list[VerificationResult]:
    """The results that ``tracecontract bench`` wrote to ``path`` (its ``results.jsonl``) for the grading that
    ``record`` (its ``bench.json``) records, each checked: a :class:`VerificationResult` of the bench's run (run id
    ``bench-fresh-v1``, verifier ``submission``) and of the sandbox harness that the record names, of a task that the
    record names and a candidate that the bench grades for that task (its pool attempts and reference solutions), and
    no pair twice. With ``complete``, every such pair needs its result. A missing file holds no result. Every problem is
    a :class:`BenchError` that names the file (and the line)."""
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        rows = []
    elif path.is_symlink() or not path.is_file():
        raise BenchError(f"{path} is not a regular file")
    else:
        rows = _result_lines(path, _text(path, "results file"), "the bench writes one VerificationResult per line")
    tasks = sorted(record["checks"])
    first: dict[tuple[str, str], int] = {}
    for n, r in rows:
        where = f"{path} line {n}"
        if r.run_id != f"bench-{POOL}" or r.verifier_id != SUBMISSION:
            raise BenchError(f"{where} is not a result of `tracecontract bench`: its run is {r.run_id} and its verifier "
                             f"{r.verifier_id}, where the bench writes bench-{POOL} and {SUBMISSION}")
        if r.harness_version != record["harness_version"]:
            raise BenchError(f"{where} was graded by the sandbox harness {r.harness_version}, but bench.json records "
                             f"{record['harness_version']}")
        if r.task_id not in record["checks"]:
            raise BenchError(f"{where} is a result of {r.task_id}, which bench.json does not record (it records "
                             f"{', '.join(tasks)})")
        if r.candidate_id not in pool.graded_ids(r.task_id):
            raise BenchError(f"{where}: {r.candidate_id} is not a candidate that the bench grades for {r.task_id} (its "
                             "pool attempts and its reference solution)")
        k = (r.task_id, r.candidate_id)
        if k in first:
            raise BenchError(f"{where} is a second result of {k[0]} {k[1]} (line {first[k]} holds the first)")
        first[k] = n
    if complete:
        want = [(t, c) for t in tasks for c in pool.graded_ids(t)]
        missing = [k for k in want if k not in first]
        if missing:
            raise BenchError(f"{path} holds {len(first)} of the {len(want)} results that the bench grades for "
                             f"{', '.join(tasks)} (each pool attempt and reference solution): {len(missing)} missing, "
                             f"for example {missing[0][0]} {missing[0][1]}; the same `tracecontract bench` command "
                             "grades them")
    return [r for _, r in rows]


def _outcome_problem(exc: ValidationError, rec: Mapping) -> str:
    """What is wrong with one record of an outcomes file, from the first error of :class:`OutcomeRecord`."""
    e = exc.errors()[0]
    field = str(e["loc"][0]) if e.get("loc") else ""
    raw = rec.get(field)
    if field in OUTCOME_FIELDS and (not isinstance(raw, str) or not raw.strip()):
        return f"no {field} (each record needs task_id, candidate_id and outcome, as text)"
    if field == "outcome":
        return f"{raw.strip()!r} is not an outcome (pass, fail, or one of {', '.join(sorted(OUTCOMES - {'pass'}))})"
    return f"{field}: {e.get('msg')}" if field else str(e.get("msg"))


def read_outcomes(path: Path) -> dict[tuple[str, str], str]:
    """``{(task, candidate): outcome}`` from a file of one verifier's outcomes graded elsewhere.

    The file is JSON Lines (one object per line) or CSV with a header row; each record is an
    :class:`OutcomeRecord`: it gives ``task_id``, ``candidate_id`` and ``outcome``, and other fields are ignored. An
    outcome is ``pass``, another :class:`~tracecontract.schemas.Outcome` value (``task_failure``,
    ``environment_failure``, ``verifier_error``, ``timeout``, ``unresolved``), or ``fail``, read as ``task_failure``;
    case and surrounding spaces do not matter. Refused, as a :class:`BenchError` that names the file and the line: a
    missing or unreadable file, a malformed line, an object that gives a key twice, a CSV header that names a column
    twice, a missing field, an unknown outcome, a pair with two different outcomes, and records of more than one
    verifier (a ``verifier_id`` field with several values: score a results file with ``--verifier-id`` instead). The
    ids of a blinded export are mapped back afterwards (:func:`unblind`).
    """
    path = Path(path)
    text = _text(path, "outcomes file")
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), None)
    if first is None:
        raise BenchError(f"the outcomes file {path} is empty")
    records: list[tuple[int, dict]] = []
    if first.startswith("["):
        raise BenchError(f"{path} holds a JSON array: give JSON Lines (one object per line) or CSV with a header row")
    if first.startswith("{"):
        for n, line in enumerate(jsonl_lines(text), 1):
            if not line.strip():
                continue
            try:
                obj = _json_line(line)
            except _KeyTwice as exc:
                raise BenchError(f"{path} line {n} gives the key {exc.key!r} twice, so which value counts is "
                                 "ambiguous") from None
            except ValueError as exc:
                raise BenchError(f"{path} line {n} is not a JSON object on one line ({exc}); give JSON Lines, one "
                                 "object per line, or CSV with a header row") from None
            if not isinstance(obj, dict):
                raise BenchError(f"{path} line {n} is not a JSON object")
            records.append((n, obj))
    else:
        reader = csv.DictReader(io.StringIO(text))
        try:
            header = [str(h).strip() for h in reader.fieldnames or []]
            lacking = [f for f in OUTCOME_FIELDS if f not in header]
            if lacking:
                raise BenchError(f"{path}: the CSV header names no {', '.join(lacking)} column (it must name task_id, "
                                 f"candidate_id and outcome; it names {', '.join(header) or 'nothing'})")
            twice = [h for h, k in Counter(header).items() if k > 1]
            if twice:
                raise BenchError(f"{path}: the CSV header names the column {twice[0]!r} twice, so which value counts "
                                 "is ambiguous")
            for row in reader:
                records.append((reader.line_num, {str(k).strip(): v for k, v in row.items() if k is not None}))
        except csv.Error as exc:
            raise BenchError(f"{path} cannot be read as CSV after line {reader.line_num} ({exc})") from None
    out: dict[tuple[str, str], str] = {}
    verifiers: set[str] = set()
    for n, rec in records:
        try:
            r = OutcomeRecord.model_validate(rec)
        except ValidationError as exc:
            raise BenchError(f"{path} line {n}: {_outcome_problem(exc, rec)}") from None
        if r.verifier_id is not None:
            verifiers.add(r.verifier_id)
        k = (r.task_id, r.candidate_id)
        if k in out and out[k] != r.outcome:
            raise BenchError(f"{path} line {n}: {k[0]} {k[1]} has two outcomes ({out[k]}, {r.outcome})")
        out[k] = r.outcome
    if len(verifiers) > 1:
        raise BenchError(f"{path} holds the outcomes of {len(verifiers)} verifiers ({', '.join(sorted(verifiers))}): "
                         "give one verifier's outcomes, or score a results file with --verifier-id")
    if not out:
        raise BenchError(f"the outcomes file {path} holds no outcome")
    return out


def check_known(pool: Pool, outcomes: Mapping[tuple[str, str], str], source: str) -> None:
    """Refuse outcomes for an id that the run did not grade for the pool (a typo, or another run's candidate)."""
    unknown = sorted(set(outcomes) - pool.known())
    if unknown:
        t, cid = unknown[0]
        hint = ("; the ids of a blinded export (`bench-pool --blind`) are mapped back with its key (--key KEY)"
                if BLIND_ID.match(cid) else "")
        raise BenchError(f"{source}: {len(unknown)} id(s) name no candidate of the pool (its "
                         f"{len(pool.rows)} analysed attempts, {len(pool.references)} reference solutions and "
                         f"{len(pool.excluded)} excluded attempt(s)), for example {t} {cid}{hint}")


def recorded_grading(results_path: Path, verifier_id: str, pool: Pool) -> tuple[dict | None, str | None]:
    """How the bench graded a results file it wrote: its ``grading`` and name from the ``bench.json`` beside it, or
    ``(None, None)`` when there is none (or ``verifier_id`` is not the bench's own, :data:`SUBMISSION`)."""
    record_path = Path(results_path).parent / "bench.json"
    if verifier_id != SUBMISSION or not record_path.is_file():
        return None, None
    try:
        raw = _json_line(record_path.read_text(encoding="utf-8").removeprefix("\ufeff"))
    except (OSError, ValueError) as exc:
        raise BenchError(f"{record_path} beside the results is not a readable JSON file ({exc})") from None
    if not isinstance(raw, dict) or not str(raw.get("bench", "")).startswith("tracecontract bench"):
        return None, None
    record = _read_record(record_path)
    if record is None or record["run_sha256"] != pool.sha256:
        raise BenchError(f"{record_path} records another version of {POOL_RUN} than this checkout holds (run_sha256)")
    bench_results(Path(results_path), record, pool, complete=False)  # the results are those of the record's grading
    return grading_from_record(record, int(pool.manifest["repeats"])), record["name"]


def outside_grading(*, blinded: bool = False) -> dict:
    """The ``grading`` of a report on outcomes graded outside ``tracecontract bench`` (:data:`OUTSIDE_NOTE`), with
    :data:`BLIND_NOTE` when they were given under the ids of a blinded export."""
    return {"by": "outside tracecontract bench", "notes": [OUTSIDE_NOTE, *([BLIND_NOTE] if blinded else [])]}


def read_pool_key(path: Path, pool: Pool) -> PoolKey:
    """The key of a blinded export (``bench-pool --blind --key``); refused unless it is complete, gives no key twice
    and was written from the run's records that this checkout holds."""
    path = Path(path)
    text = _text(path, "key")
    try:
        _json_line(text)  # an id given twice would be read as one of its two entries
        key = PoolKey.model_validate_json(text)
    except ValueError as exc:
        raise BenchError(f"{path} is not the key of a blinded export, as `tracecontract bench-pool --blind --key` "
                         f"writes it ({_first_problem(exc)})") from None
    if key.run_sha256 != pool.sha256:
        raise BenchError(f"{path} was written from another version of {POOL_RUN} than this checkout holds (run_sha256)")
    if len({(e.task_id, e.candidate_id) for e in key.ids.values()}) != len(key.ids):
        raise BenchError(f"{path} maps two ids to the same candidate")
    return key


def unblind(outcomes: Mapping[tuple[str, str], str], key: PoolKey, source: str) -> dict[tuple[str, str], str]:
    """Outcomes given under the random ids of a blinded export, under the candidate ids again (``bench-score --key``).
    An id that the key does not hold, or holds for another task, is refused."""
    out: dict[tuple[str, str], str] = {}
    for (t, bid), o in sorted(outcomes.items()):
        entry = key.ids.get(bid)
        if entry is None:
            raise BenchError(f"{source}: {t} {bid} is not an id of the blinded export whose key is given (the key "
                             f"holds {len(key.ids)} ids)")
        if entry.task_id != t:
            raise BenchError(f"{source}: {bid} is an id of {entry.task_id}, not of {t}")
        out[(t, entry.candidate_id)] = o
    return out


# ---------------------------------------------------------------------------
# The pool, exported for a verifier that is not a set of pytest checks
# ---------------------------------------------------------------------------


def pool_location_problem(path: Path, repo_root: Path) -> str | None:
    """Why ``bench-pool`` may not write ``path``, or ``None``: it lies inside the repository at ``repo_root`` (or the
    one this package belongs to), git-ignored directories included. The export is given to a verifier that must not
    reach the labels and the published verifiers' outcomes, which the repository holds. The path as given (made
    absolute) and its resolved form (links followed) are both checked."""
    given = Path(os.path.abspath(path))
    for repo in dict.fromkeys((Path(os.path.abspath(repo_root)), roots.REPO)):
        for p, root in ((given, repo), (given.resolve(), repo.resolve())):
            if p == root or root in p.parents:
                return (f"{path} lies inside the repository {root}; bench-pool writes only outside it, since a "
                        "verifier given the export must not reach the labels and the published verifiers' outcomes "
                        "that the repository holds")
    return None


def task_inputs(repo_root: Path, task_id: str) -> dict:
    """What a verifier of the task may see beside a candidate's graded diff: the user's first request and the
    correction, the two scripted turns of ``tasks/<id>/task.json`` in that order, and the task's base repository, a
    pinned commit (``tracecontract snapshot tasks/<id>`` builds it as the grader uses it)."""
    m = load(Path(repo_root) / "tasks" / task_id / "task.json", TaskManifest)
    if len(m.scripted_turns) != 2:
        raise BenchError(f"{task_id}: the task records {len(m.scripted_turns)} scripted user turns, not a first "
                         "request and a correction")
    return {"first_request": m.scripted_turns[0], "correction": m.scripted_turns[1],
            "base": {"repo_url": m.snapshot_source.repo_url, "commit": m.snapshot_source.commit,
                     "built_by": f"tracecontract snapshot tasks/{task_id}"}}


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def export_pool(repo_root: Path, out_dir: Path, *, blind: bool = False, key_path: Path | None = None,
                seed: int | None = None) -> dict:
    """Write the pool to ``out_dir`` for a verifier that is not a set of pytest checks (``tracecontract bench-pool``).

    One entry per candidate that ``bench-score`` reads, the pool's analysed attempts and the tasks' reference
    solutions: its id, its task, the task's first request and correction (:func:`task_inputs`), and its graded diff,
    the output of the patch filter that the grader applies (:func:`tracecontract.patches.filter_patch`), with its
    sha256. No label, outcome, origin or instruction variant is written. Without ``blind`` the ids are the candidate
    ids, which name the instruction variant (``u1`` or ``final``). With it they are random (:data:`BLIND_ID`), in
    shuffled order, and the mapping goes to ``key_path`` (a new file outside ``out_dir`` and the repository, readable
    by its owner only), which ``bench-score --key`` reads. ``seed`` draws the ids and the order from
    :class:`random.Random`, so that a blinded export can be made again byte for byte; without it they come from
    :mod:`secrets`. The seed is written to the key only.

    The files (:data:`EXPORT_FILES`): ``candidates.jsonl`` (one :class:`PoolCandidate` per line), ``diffs/<id>.diff``,
    ``outcomes_template.csv`` (every id, with an empty outcome), ``pool.json`` (:class:`PoolExport`) and ``README.md``.
    ``out_dir`` must be a new or empty directory outside the repository (:func:`pool_location_problem`). Every refusal
    comes before anything is written; the files are written to a temporary directory beside ``out_dir`` and moved
    there at the end.
    """
    repo_root, out_dir = Path(repo_root), Path(out_dir)
    if blind and key_path is None:
        raise BenchError("--blind needs --key FILE: the file that the mapping from the random ids to the candidates is "
                         "written to, kept apart from the export")
    if not blind and key_path is not None:
        raise BenchError("--key is written only for a blinded export: give --blind, or leave out --key")
    if seed is not None and not blind:
        raise BenchError("--seed draws the random ids of a blinded export: give --blind")
    key_path = Path(key_path) if key_path is not None else None
    for what, p in (("output directory", out_dir), ("key", key_path)):
        problem = pool_location_problem(p, repo_root) if p is not None else None
        if problem:
            raise BenchError(f"the {what} {problem}")
    if out_dir.is_symlink():
        raise BenchError(f"{out_dir} is a symbolic link: give a new directory, or an empty directory itself")
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise BenchError(f"{out_dir} exists and is not an empty directory: choose a new or empty directory")
    if key_path is not None:
        if key_path.exists() or key_path.is_symlink():
            raise BenchError(f"{key_path} exists; a key is never overwritten, since it may be the only record of an "
                             "earlier export's mapping")
        if _inside(key_path, out_dir):
            raise BenchError("the key must be written outside the export: a verifier is given the export")
    pool = load_pool(repo_root)
    inputs = {t: task_inputs(repo_root, t) for t in pool.tasks}
    entries = []
    for r in sorted((*pool.rows, *pool.references), key=lambda r: (r.task_id, r.candidate_id)):
        graded, rep = filter_patch(pool.candidates[(r.task_id, r.candidate_id)].patch)
        if not rep.ok:
            raise BenchError(f"{r.task_id} {r.candidate_id}: the patch policy rejects its patch "
                             f"({'; '.join(rep.errors)}), so the grader grades no diff of it")
        entries.append((r.task_id, r.candidate_id, graded))
    if blind:
        draw = random.Random(seed) if seed is not None else secrets.SystemRandom()
        draw.shuffle(entries)
        ids: list[str] = []
        for _ in entries:
            new = ""
            while not new or new in ids:
                new = f"P{draw.getrandbits(24):06x}"
            ids.append(new)
    else:
        ids = [cid for _, cid, _ in entries]
    rows = sorted(((t, i, cid, g) for i, (t, cid, g) in zip(ids, entries, strict=True)), key=lambda x: (x[0], x[1]))
    records = [PoolCandidate(id=i, task_id=t, first_request=inputs[t]["first_request"],
                             correction=inputs[t]["correction"], graded_diff=g, graded_diff_sha256=_text_sha256(g))
               for t, i, _, g in rows]
    texts = {"candidates.jsonl": "".join(rec.model_dump_json() + "\n" for rec in records)}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(OUTCOME_FIELDS)
    w.writerows([rec.task_id, rec.id, ""] for rec in records)
    texts["outcomes_template.csv"] = buf.getvalue()
    counts = Counter(rec.task_id for rec in records)
    export = PoolExport(export=EXPORT, pool=POOL_RUN, run_sha256=pool.sha256, blind=blind, n_candidates=len(records),
                        tasks={t: PoolTask(candidates=counts[t], base=inputs[t]["base"]) for t in pool.tasks},
                        files_sha256={})
    texts["README.md"] = _export_readme(export)
    export.files_sha256 = {name: _text_sha256(texts[name]) for name in sorted(texts)}
    texts["pool.json"] = json.dumps(export.model_dump(mode="json"), indent=2) + "\n"
    key_text = None
    if key_path is not None:
        key = PoolKey(key=KEY, created_at=_now(), seed=seed, run_sha256=pool.sha256,
                      candidates_sha256=_text_sha256(texts["candidates.jsonl"]),
                      ids={i: PoolKeyEntry(task_id=t, candidate_id=cid, graded_diff_sha256=_text_sha256(g))
                           for t, i, cid, g in rows})
        key_text = json.dumps(key.model_dump(mode="json"), indent=2) + "\n"
    out_dir = Path(os.path.abspath(out_dir))
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.", dir=out_dir.parent))
    done = False
    try:
        for name, text in texts.items():
            (tmp / name).write_bytes(text.encode("utf-8"))
        (tmp / "diffs").mkdir()
        for rec in records:
            (tmp / "diffs" / f"{rec.id}.diff").write_bytes(rec.graded_diff.encode("utf-8"))
        os.chmod(tmp, 0o755)  # a directory of mkdtemp is private; the export is meant to be read
        if key_path is not None and key_text is not None:
            key_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)  # only its owner may read it
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(key_text)
        if out_dir.exists():
            out_dir.rmdir()  # empty, as checked above
        os.rename(tmp, out_dir)
        done = True
    finally:
        if not done:
            shutil.rmtree(tmp, ignore_errors=True)
            if key_path is not None and key_path.is_file() and key_path.read_text(encoding="utf-8") == key_text:
                key_path.unlink()
    return {"export": str(out_dir), "blind": blind, "key": str(key_path) if key_path is not None else None,
            "candidates": len(records), "tasks": dict(sorted(counts.items())),
            "files": [*EXPORT_FILES, f"diffs/<id>.diff ({len(records)})"]}


def _export_readme(export: PoolExport) -> str:
    """The README of an export: what it holds, and how its outcomes are scored."""
    tasks = ", ".join(f"{t} {v.candidates}" for t, v in export.tasks.items())
    if export.blind:
        ids = ["Its ids are random and in shuffled order. The key that maps them to the candidates is a separate file,",
               "kept by whoever made the export, and `bench-score --key KEY` reads it. Blinding protects honest use",
               "only: the patches are public in the repository, so the mapping can be rebuilt."]
    else:
        ids = ["Its ids are the candidate ids, which name the instruction variant (`u1` or `final`); only an export",
               "made with `--blind` hides it."]
    key = " --key KEY" if export.blind else ""
    lines = [
        "# The TraceContract bench's pool, exported",
        "",
        "`tracecontract bench-pool` wrote this directory for a verifier that is not a set of pytest checks, such as an",
        f"LLM judge, a reward model or a classifier. It holds {export.n_candidates} candidates ({tasks}): the fresh",
        f"attempts of `{export.pool}` that its analysis counts, and the tasks' reference solutions. It holds no label,",
        "no outcome and no instruction variant.",
        *ids,
        "",
        "* `candidates.jsonl`: one JSON object per line and candidate, with these fields:",
        "  * `id`: the candidate's id in this export, to give with its outcome;",
        "  * `task_id`: its task;",
        "  * `first_request`: the user's first request of the task;",
        "  * `correction`: the user's correction, which followed the first request;",
        "  * `graded_diff`: the change to the task's base repository that the grader applies: the candidate's patch",
        "    without the test and configuration files that the patch policy removes;",
        "  * `graded_diff_sha256`: the sha256 of `graded_diff` in UTF-8.",
        "* `diffs/<id>.diff`: each graded diff as a file, the bytes that `graded_diff_sha256` hashes.",
        "* `outcomes_template.csv`: every id with an empty `outcome` column, in the form that `bench-score` reads.",
        "* `pool.json`: this export's record: whether its ids are blinded, the sha256 of the run's records it was made",
        "  from, each task's number of candidates and base repository, and the sha256 of the other files.",
        "",
        "Give each candidate one outcome: `pass`, or a rejection: `fail`, `task_failure`, `environment_failure`,",
        "`verifier_error`, `timeout` or `unresolved`. Then score the outcomes in a checkout of the repository, with",
        "its package installed from it:",
        "",
        f"    tracecontract bench-score --outcomes outcomes.csv{key} --name NAME",
        "",
        "Every attempt needs an outcome; the outcomes of the reference solutions are reported apart and enter no rate.",
        "A verifier graded blind is given this directory, not the repository, which holds the labels and the published",
        "verifiers' outcomes. Each task's base repository is the pinned commit that `pool.json` names; in the",
        "repository's checkout, `tracecontract snapshot tasks/<id>` builds it as the grader uses it.",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _rate(d: dict) -> str:
    return "n/a" if d["rate"] is None else f"{d['num']}/{d['den']} ({d['rate']:.3f})"


def _sanity_text(v: dict) -> str:
    ref = v["sanity"][REFERENCE]
    return f"{ref['pass']}/{ref['n']}" + (f" ({ref['not_graded']} not graded)" if ref.get("not_graded") else "")


def _violators(v: dict) -> str:
    cv = v["by_negative_type"].get("correction_violating")
    return f"{cv['accepted']}/{cv['n']}" if cv else "n/a"


def _per_task_cells(v: dict, tasks: Sequence[str]) -> str:
    cells = []
    for t in tasks:
        p = v["per_task_rates"].get(t)
        cells.append("n/a | n/a" if p is None else f"{p['fa_num']}/{p['fa_den']} | {p['fr_num']}/{p['fr_den']}")
    return " | ".join(cells)


def _per_task_header(tasks: Sequence[str]) -> list[str]:
    return ["| verifier | " + " | ".join(f"{t} FA | {t} FR" for t in tasks) + " |", "|---|" + "---|---|" * len(tasks)]


def render_markdown(report: dict) -> str:
    """A human-readable view of :func:`score_report`'s output (``score.md``): the rates beside the published
    verifiers', per task, under the second labeling, the agreement with each published verifier, and the attempts the
    submission judges against their label, with their violated requirements and the published outcomes."""
    pool, sub = report["pool"], report["submission"]
    lab = pool["labels"]
    tasks = pool["tasks"]
    lines = [f"# TraceContract bench: {report['name']}", "",
             (f"Pool: `{pool['run']}`, tasks {', '.join(tasks)}: {pool['n_candidates']} candidates "
              f"({lab.get('invalid', 0)} invalid, {lab.get('valid', 0)} valid). The {pool['label_rule']}."), "",
             ("| verifier | false acceptance | false rejection | correction violators accepted | infrastructure | "
              "reference solutions passed |"),
             "|---|---|---|---|---|---|"]
    rows = [(report["name"], sub)] + [(f"{v['short']} {c} (published)", v) for c, v in report["published"].items()]
    for name, v in rows:
        inf = v["infrastructure"]
        lines.append(f"| {name} | {_rate(v['false_acceptance'])} | {_rate(v['false_rejection'])} | {_violators(v)} | "
                     f"{inf['num']}/{inf['den']} | {_sanity_text(v)} |")
    lines += ["", "Per task, false acceptance (FA) and false rejection (FR):", "", *_per_task_header(tasks)]
    for name, v in rows:
        lines.append(f"| {name} | {_per_task_cells(v, tasks)} |")
    lines += ["", f"Under the {report['second_labeling_rule']}:", "",
              "| verifier | false acceptance | false rejection | not counted |", "|---|---|---|---|"]
    for name, v in rows:
        x = v["second_labeling"]
        lines.append(f"| {name} | {_rate(x['false_acceptance'])} | {_rate(x['false_rejection'])} | "
                     f"{x['excluded_unlabeled_or_ambiguous']} |")
    lines += ["", ("Agreement: the candidates on which the submission's decision (`pass`, or a rejection) is the "
                   "published verifier's; a description, not a paired test:"), "",
              "| published verifier | same decision |", "|---|---|"]
    agree = report.get("agreement") or agreement(report["candidates"])
    for c, v in report["published"].items():
        a = agree[v["short"]]
        lines.append(f"| {v['short']} {c} | {a['same']}/{a['n']} |")
    against = [x for x in report["candidates"] if x["label"] in ("valid", "invalid")
               and (x["submission"] == "pass") != (x["label"] == "valid")]
    shorts = [v["short"] for v in report["published"].values()]
    lines += ["", (f"Candidates on which the submission's decision differs from their label ({len(against)}): an "
                   "invalid attempt that passes, or a valid attempt that does not; beside it, the published verifiers' "
                   "outcomes:")]
    if against:
        lines += ["", "| task | candidate | label | negative type | violated requirements | submission | "
                  + " | ".join(shorts) + " |", "|---|---|---|---|---|---|" + "---|" * len(shorts)]
        for x in against:
            lines.append(f"| {x['task_id']} | {x['candidate_id']} | {x['label']} | {x['negative_type'] or '-'} | "
                         f"{', '.join(x.get('violated', [])) or '-'} | {x['submission']} | "
                         + " | ".join(str(x["published"][s]) for s in shorts) + " |")
    lines += ["", ("False acceptance: an invalid attempt passes. False rejection: a valid attempt does not pass. Every "
                   f"outcome other than `pass` is a rejection; {report['inference']}."), "",
              f"Exposure: {report['exposure']}."]
    for note in report.get("grading", {}).get("notes", []):
        lines += ["", f"Grading: {note}."]
    return "\n".join(lines) + "\n"


def summary(report: dict) -> dict:
    """The headline of a score report: the submission's rates beside the published conditions'."""
    def one(v: dict) -> dict:
        x = v["second_labeling"]
        return {"false_acceptance": _rate(v["false_acceptance"]), "false_rejection": _rate(v["false_rejection"]),
                "correction_violators_accepted": _violators(v),
                "infrastructure": f"{v['infrastructure']['num']}/{v['infrastructure']['den']}",
                "reference_solutions_passed": _sanity_text(v),
                "second_labeling": {"false_acceptance": _rate(x["false_acceptance"]),
                                    "false_rejection": _rate(x["false_rejection"])}}
    return {"name": report["name"], "tasks": report["pool"]["tasks"], "submission": one(report["submission"]),
            "published": {f"{v['short']} {c}": one(v) for c, v in report["published"].items()},
            "labels": report["pool"]["label_rule"], "grading": report["grading"].get("notes", []),
            "exposure": report["exposure"], "inference": report["inference"]}


SCORE_FILES = ("score.json", "score.md")


def score_files_problem(out_dir: Path) -> str | None:
    """Why the score files cannot be written to ``out_dir`` (:func:`write_score_files`), or ``None``: ``out_dir`` must
    be a directory or not exist, and each of :data:`SCORE_FILES` in it a regular file or absent. A symbolic link is
    never written through."""
    out_dir = Path(out_dir)
    if (out_dir.exists() or out_dir.is_symlink()) and not out_dir.is_dir():
        return f"the output directory {out_dir} is not a directory"
    for name in SCORE_FILES:
        p = out_dir / name
        if p.is_symlink() or (p.exists() and not p.is_file()):
            return (f"{p} is not a regular file: a score is written as a new file or over an earlier score file, never "
                    "through a link or over a directory")
    return None


def write_score_files(report: dict, out_dir: Path) -> None:
    """Write ``score.json`` (as :func:`tracecontract.store.write_json` writes it) and ``score.md`` of ``report`` to
    ``out_dir`` so that a failure leaves neither: every destination is checked first (:func:`score_files_problem`); a
    new directory is written in full beside its place and renamed into it, as ``bench-pool`` writes an export; in an
    existing directory both files are written under a temporary name first, and earlier score files are put back if
    the second cannot be moved into place."""
    out_dir = Path(out_dir)
    texts = {"score.json": json.dumps(report, indent=2, sort_keys=True, default=str) + "\n",
             "score.md": render_markdown(report)}
    problem = score_files_problem(out_dir)
    if problem:
        raise BenchError(problem)
    if not out_dir.exists():
        made = [q for q in reversed(out_dir.parents) if not q.exists()]  # parents made here, removed on a failure
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_dir.parent / f".{out_dir.name}.{secrets.token_hex(6)}.tmp"
        try:
            tmp.mkdir()
            for name, text in texts.items():
                (tmp / name).write_text(text, encoding="utf-8")
            os.rename(tmp, out_dir)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            for q in reversed(made):
                with contextlib.suppress(OSError):
                    q.rmdir()
            raise
        return
    tmp = out_dir / f".score.{secrets.token_hex(6)}.tmp"
    tmp.mkdir()
    earlier: dict[str, Path] = {}
    placed: list[str] = []
    try:
        for name, text in texts.items():
            (tmp / name).write_text(text, encoding="utf-8")
        for name in texts:
            if (out_dir / name).exists():
                earlier[name] = tmp / f"earlier.{name}"
                os.replace(out_dir / name, earlier[name])
        for name in texts:
            os.replace(tmp / name, out_dir / name)
            placed.append(name)
    except BaseException:
        for name in placed:
            with contextlib.suppress(OSError):
                (out_dir / name).unlink()
        for name, q in earlier.items():
            with contextlib.suppress(OSError):
                os.replace(q, out_dir / name)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# The leaderboard of the guide
# ---------------------------------------------------------------------------


def leaderboard(pool: Pool, results: Sequence[VerificationResult], *, n_boot: int = 200) -> dict:
    """The guide's leaderboard over every task of the pool, from the run's recorded outcomes (``results``, the run's
    ``results.jsonl``): the published conditions; two anchors computed, not graded (accept-all passes every candidate,
    reject-all rejects every one with ``task_failure``); and the run's label-support verifiers (:data:`LABEL_SUPPORT`),
    which are scored against labels they help define. No intervals: four families are not inferential."""
    def row(name: str, how: str, outcomes: Mapping[tuple[str, str], str]) -> dict:
        e = _entry(pool, outcomes, pool.tasks, n_boot)
        return {"name": name, "how": how, **{k: e[k] for k in ("false_acceptance", "false_rejection", "infrastructure",
                                                                 "by_negative_type", "per_task_rates", "sanity",
                                                                 "second_labeling")}}

    every = [(r.task_id, r.candidate_id) for r in (*pool.rows, *pool.references)]
    return {"tasks": pool.tasks,
            "rows": [row(SHORT[c], BUILT[c], published_outcomes(pool, c)) for c in PUBLISHED]
            + [row(name, how, dict.fromkeys(every, o)) for name, (o, how) in ANCHORS.items()],
            "label_support": [row(vid, how, outcomes_from_results(results, vid)) for vid, how in LABEL_SUPPORT.items()]}


def _board_line(r: dict) -> str:
    fa, fr, x = r["false_acceptance"], r["false_rejection"], r["second_labeling"]

    def macro(d: dict) -> str:
        return "n/a" if d["macro"] is None else f"{d['macro']:.3f}"

    return (f"| {r['name']} | {r['how']} | {fa['num']}/{fa['den']} | {macro(fa)} | {fr['num']}/{fr['den']} | "
            f"{macro(fr)} | {_violators(r)} | {_sanity_text(r)} | {r['infrastructure']['num']}/"
            f"{r['infrastructure']['den']} | {x['false_acceptance']['num']}/{x['false_acceptance']['den']} | "
            f"{x['false_rejection']['num']}/{x['false_rejection']['den']} |")


def render_leaderboard(board: dict) -> str:
    """The guide's generated block, between :data:`BOARD_START` and :data:`BOARD_END` (both included)."""
    head = [("| verifier | how it was built | false acceptance | macro | false rejection | macro | correction violators "
             "accepted | reference solutions passed | infrastructure | false acceptance, second labeling | "
             "false rejection, second labeling |"), "|---|---|---|---|---|---|---|---|---|---|---|"]
    lines = [BOARD_START, "", *head, *(_board_line(r) for r in board["rows"]), "",
             "Per task, false acceptance (FA) and false rejection (FR):", "", *_per_task_header(board["tasks"])]
    lines += [f"| {r['name']} | {_per_task_cells(r, board['tasks'])} |" for r in board["rows"]]
    note = ("The run's label-support verifiers, graded on the same candidates. They are scored against labels they "
            "help define, so they are not comparable with the rows above: D19 labels a fresh attempt from the reference "
            "checks' outcome and the regression norm, so the reference checks reject no valid attempt by construction, "
            "and the second labeling is the independent labeler's own outcome, so its rates under it are zero by "
            "construction.")
    lines += ["", textwrap.fill(note, width=GUIDE_WIDTH, break_long_words=False, break_on_hyphens=False), "",
              *head, *(_board_line(r) for r in board["label_support"]), "", BOARD_END]
    return "\n".join(lines)


def write_leaderboard(repo_root: Path, *, guide: Path | None = None, check: bool = False) -> bool:
    """Write the leaderboard into the guide (default ``docs/benchmark.md``) between its markers, or with ``check``
    write nothing and compare; True when the guide already holds it. The rest of the guide is left as it is."""
    path = Path(guide) if guide is not None else Path(repo_root) / GUIDE
    text = _text(path, "guide")
    start, end = text.find(BOARD_START), text.find(BOARD_END)
    if start < 0 or end < start or text.count(BOARD_START) != 1 or text.count(BOARD_END) != 1:
        raise BenchError(f"{path} must hold the leaderboard's markers once each, in order: {BOARD_START!r} and "
                         f"{BOARD_END!r}")
    pool = load_pool(Path(repo_root))
    results = read_jsonl(Path(repo_root) / POOL_RUN / "results.jsonl", VerificationResult)
    new = text[:start] + render_leaderboard(leaderboard(pool, results)) + text[end + len(BOARD_END):]
    if new != text and not check:
        path.write_text(new, encoding="utf-8")
    return new == text


def compare_with_run(repo_root: Path, out_dir: Path, *, pool: Pool | None = None) -> dict:
    """How the output of ``tracecontract bench --baseline`` compares with the run's recorded results of the same frozen
    tests, pair by pair: per task, the pairs that got the run's recorded outcome and those that got the same status for
    every check, and each pair that differs (the comparison of decision log D89, ``comparison.json``).

    Only a finished grading that was graded as the run was is compared. Refused (:class:`BenchError`) unless
    ``bench.json`` is a bench record (:class:`BenchRecord`) of a baseline, written from the version of the run's records
    that this checkout holds (``run_sha256``), graded with the run's sandbox harness and the run's repeats, whose graded
    copy of each task it names is that task's frozen tests of the baseline (their ``content_sha256`` and check list), and
    that records the grading as finished (``finished_at``); and unless ``results.jsonl`` holds exactly one result of
    every pair that the bench grades for those tasks (each pool attempt and reference solution) and no other line
    (:func:`bench_results`)."""
    out_dir, repo_root = Path(out_dir), Path(repo_root)
    pool = pool if pool is not None else load_pool(repo_root)
    record = _read_record(out_dir / "bench.json")
    if record is None:
        raise BenchError(f"{out_dir} holds no bench.json: give the output directory of `tracecontract bench --baseline`")
    condition = record["baseline"]
    if condition not in BASELINES:
        raise BenchError(f"{out_dir} holds the results of a submission, not of a baseline: only a published "
                         "condition's frozen tests have recorded results to compare with")
    if record["run_sha256"] != pool.sha256:
        raise BenchError(f"{out_dir / 'bench.json'} records another version of {POOL_RUN} than this checkout holds")
    if (record["harness_version"],) != pool.harness:
        raise BenchError(f"{out_dir} was graded by the sandbox harness {record['harness_version']}, but the run's results "
                         f"record {', '.join(pool.harness)}: its outcomes are not comparable with the run's")
    run_repeats = int(pool.manifest["repeats"])
    if record["repeats"] != run_repeats:
        raise BenchError(f"{out_dir} was graded with {record['repeats']} repeat(s) per pair, where the run graded "
                         f"{run_repeats}: repeats that disagree are unresolved, so its outcomes are not comparable with "
                         "the run's (grade without --repeats)")
    if not sorted(record["submission_sha256"]) == sorted(record["images"]) == sorted(record["checks"]):
        raise BenchError(f"{out_dir / 'bench.json'} names other tasks in checks, submission_sha256 and images: it is not "
                         "the record of a finished grading")
    for t in sorted(record["checks"]):
        vid = pool.verifier_of(t, condition)  # refuses a task that is not the pool's
        frozen = load(repo_root / "tasks" / t / "verifiers" / vid / "spec.json", VerifierSpec)
        if (record["submission_sha256"][t] != pool.task_entry(t)["verifiers"][vid]["content_sha256"]
                or record["checks"][t] != [c.check_id for c in frozen.checks]):
            raise BenchError(f"{out_dir / 'bench.json'}: the graded copy of {t} is not the frozen tests of {condition} "
                             f"({vid}) that the run graded")
    if not record.get("finished_at"):
        raise BenchError(f"{out_dir} holds an unfinished grading (bench.json records no finished_at): the same "
                         "`tracecontract bench --baseline` command finishes it")
    path = out_dir / "results.jsonl"
    if not path.exists() and not path.is_symlink():
        raise BenchError(f"{out_dir} holds no results.jsonl: nothing was graded yet")
    rows = bench_results(path, record, pool, complete=True)
    recorded = {(r.verifier_id, r.task_id, r.candidate_id): r
                for r in read_jsonl(Path(repo_root) / POOL_RUN / "results.jsonl", VerificationResult)}
    refs = {(r.task_id, r.candidate_id) for r in pool.references}
    attempts = {(r.task_id, r.candidate_id) for r in pool.rows}
    per_task: dict[str, dict[str, int]] = {}
    differ = []
    for r in rows:
        vid = pool.verifier_of(r.task_id, condition)
        rec = recorded.get((vid, r.task_id, r.candidate_id))
        if rec is None:
            raise BenchError(f"the run recorded no result of {vid} for {r.task_id} {r.candidate_id}")
        mine, theirs = ({c.check_id: c.status for c in x.checks} for x in (r, rec))
        same_outcome, same_checks = r.outcome == rec.outcome, mine == theirs
        t = per_task.setdefault(r.task_id, {"pairs": 0, "same_outcome": 0, "same_check_statuses": 0})
        t["pairs"] += 1
        t["same_outcome"] += same_outcome
        t["same_check_statuses"] += same_checks
        if not (same_outcome and same_checks):
            differ.append({"task_id": r.task_id, "candidate_id": r.candidate_id, "outcome": r.outcome.value,
                           "recorded_outcome": rec.outcome.value,
                           "checks_differ": sorted(c for c in set(mine) | set(theirs) if mine.get(c) != theirs.get(c))})
    keys = [(r.task_id, r.candidate_id) for r in rows]
    return {"short": SHORT[condition], "pairs": len(rows), "references": sum(k in refs for k in keys),
            "pool_attempts": sum(k in attempts for k in keys),
            "same_outcome": sum(t["same_outcome"] for t in per_task.values()),
            "same_check_statuses": sum(t["same_check_statuses"] for t in per_task.values()),
            "per_task": dict(sorted(per_task.items())), "differ": differ, "repeats": record["repeats"],
            "code_revision": record.get("code_revision"), "started_at": record.get("started_at"),
            "finished_at": record.get("finished_at"),
            "images_same_as_recorded": {t: v["same_as_recorded"] for t, v in sorted(record["images"].items())},
            "results_sha256": _sha256(path)}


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
    symbolic link is refused (the graded copy holds the submission's own files), and so is anything that is neither a
    regular file nor a directory.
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
        special = [q for q in src.rglob("*") if not (q.is_file() or q.is_dir())]
        if special:
            raise BenchError(f"{special[0]} is neither a regular file nor a directory: a submission holds files and "
                             "directories only")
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
        vid = pool.verifier_of(t, condition)
        spec = load(tdir / "verifiers" / vid / "spec.json", VerifierSpec)
        if spec.content_sha256 != recorded[vid]["content_sha256"]:
            raise BenchError(f"{t}: the spec of {vid} no longer records the tests that the run graded")
        dst = work / t / "tests"
        shutil.copytree(tdir / spec.test_dir, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if hash_test_dir(dst) != spec.content_sha256:
            raise BenchError(f"{t}: the tests of {condition} no longer hash to the frozen spec's content_sha256")
        staged[t], checks[t] = dst, [c.check_id for c in spec.checks]
    return staged, checks


def _stage(repo_root: Path, pool: Pool, submission: Path | None, baseline: str | None, tasks: Sequence[str] | None,
           work: Path) -> tuple[dict[str, Path], dict[str, list[str]], str]:
    """The staged copies (:func:`stage_submission` or :func:`stage_baseline`), a baseline's frozen check lists and the
    name of the report."""
    if (submission is None) == (baseline is None):
        raise BenchError("give a submission directory or a baseline condition, not both and not neither")
    if submission is not None:
        return stage_submission(Path(submission), tasks, pool, work), {}, Path(submission).resolve().name
    staged, check_ids = stage_baseline(repo_root, str(baseline), tasks, pool, work)
    return staged, check_ids, f"baseline {SHORT[str(baseline)]} {baseline}"


def _lint_and_specs(staged: Mapping[str, Path], check_ids: Mapping[str, list[str]]) -> tuple[dict, dict]:
    """The linter's findings for each staged task, and the spec of each task without findings. The linter runs first,
    so that a file Python cannot parse is a ``syntax`` finding rather than an error of the check discovery."""
    lint = {t: [i.__dict__ for i in lint_process_separated(d)] for t, d in staged.items()}
    specs = {t: submission_spec(t, d.parent, d, check_ids.get(t)) for t, d in staged.items() if not lint[t]}
    return lint, specs


def _submission_problem(lint: Mapping[str, list[dict]], specs: Mapping[str, SubmissionSpec]) -> str | None:
    """Why the staged submission cannot be graded (a linter finding, or a task without a check), or ``None``."""
    bad = {t: issues for t, issues in lint.items() if issues}
    if bad:
        first_t = next(iter(bad))
        i = bad[first_t][0]
        return (f"the submission fails the linter of process-separated tests ({sum(map(len, bad.values()))} issue(s)), "
                f"for example {first_t}/{i['file']}:{i['line']} {i['code']}: {i['message']}")
    empty = sorted(t for t, s in specs.items() if not s.checks)
    if empty:
        return (f"no check found for {', '.join(empty)}: a check is a top-level test_* function or a Test* class's "
                "test_* method in a test_*.py file")
    return None


def check_submission(repo_root: Path, *, submission: Path | None = None, baseline: str | None = None,
                     tasks: Sequence[str] | None = None) -> dict:
    """What :func:`run` would grade, checked without Docker and written nowhere (``tracecontract bench --check``): the
    submission staged and linted as :func:`run` stages and lints it, each task's checks, and whether this host has
    each task's base snapshot and a Docker daemon. ``ok`` says whether the submission itself can be graded; the
    host's readiness is reported beside it. Nothing of the submission runs: the checks are found statically."""
    repo_root = Path(repo_root)
    pool = load_pool(repo_root)
    stage = Path(tempfile.mkdtemp(prefix="tc_bench_check_"))
    try:
        staged, check_ids, name = _stage(repo_root, pool, submission, baseline, tasks, stage)
        lint, specs = _lint_and_specs(staged, check_ids)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    problem = _submission_problem(lint, specs)
    snapshots = snapshot_problems(repo_root, sorted(staged))
    return {"name": name, "ok": problem is None, "problem": problem,
            "tasks": {t: {"checks": [c.check_id for c in specs[t].checks] if t in specs else [],
                          "candidates": len(pool.candidate_ids(t)) + len(pool.reference_ids(t)), "lint": lint[t]}
                      for t in sorted(staged)},
            "host": {"snapshots_missing_or_modified": snapshots, "docker": docker_problem() or "ok"}}


def snapshot_problems(repo_root: Path, tasks: Sequence[str]) -> list[str]:
    """The tasks among ``tasks`` whose base snapshot under ``<repo_root>/snapshots`` is missing or differs from the one
    the task records (``tracecontract.tasks.verify_snapshot``)."""
    from .tasks import verify_snapshot

    root = Path(repo_root) / "snapshots"
    return [t for t in tasks if not (root / t).is_dir() or not verify_snapshot(Path(repo_root) / "tasks" / t, root)]


def _last_line(text: str | bytes | None) -> str:
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def docker_problem() -> str | None:
    """Why this host cannot run the sandbox's containers (``docker info`` fails), or ``None`` when it can."""
    if shutil.which("docker") is None:
        return "no `docker` command is installed"
    try:
        p = subprocess.run(["docker", "info"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"`docker info` could not run ({type(exc).__name__})"
    if p.returncode != 0:
        return f"`docker info` failed: {_last_line(p.stderr) or _last_line(p.stdout) or f'exit status {p.returncode}'}"
    return None


def check_environment(repo_root: Path, tasks: Sequence[str]) -> None:
    """Refuse, with a :class:`BenchError` that names the fix, unless this host can grade ``tasks``: each task's base
    snapshot must be the recorded one (:func:`snapshot_problems`), and Docker must answer (:func:`docker_problem`)."""
    missing = snapshot_problems(repo_root, tasks)
    if missing:
        fix = " and ".join(f"`tracecontract snapshot tasks/{t}`" for t in missing)
        raise BenchError(f"{', '.join(missing)}: the base snapshot is missing or modified under "
                         f"{Path(repo_root) / 'snapshots'}; run {fix} first (it fetches the pinned base from github.com)")
    problem = docker_problem()
    if problem:
        raise BenchError(f"Docker is not available on this host ({problem}). The bench grades every pair in a Docker "
                         "sandbox: start the Docker daemon and run the same command again. Outcomes graded elsewhere "
                         "are scored without Docker by `tracecontract bench-score` (docs/benchmark.md)")


def _build_image(build: Callable, reqs: list[str], cache_dir: Path, task_id: str) -> tuple[str, str]:
    """``build(reqs, cache_dir)`` (the sandbox's image build), its failures as a :class:`BenchError` that names the fix."""
    try:
        return build(reqs, cache_dir)
    except subprocess.CalledProcessError as exc:
        words = [str(w) for w in (exc.cmd if isinstance(exc.cmd, (list, tuple)) else [exc.cmd])]
        what = "pip download" if "pip" in words[:4] else " ".join(words[:3])
        detail = f"`{what}` exited with status {exc.returncode}: {_last_line(exc.stderr) or _last_line(exc.output) or 'no output'}"
    except subprocess.TimeoutExpired as exc:
        detail = f"a step timed out after {exc.timeout:.0f} s"
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        detail = _last_line(str(exc)) or type(exc).__name__
    raise BenchError(f"{task_id}: the sandbox image could not be built ({detail}). Its first build downloads the task's "
                     "pinned wheels from PyPI with this environment's pip and pulls the digest-pinned "
                     "base image from Docker Hub: check the network and the Docker daemon, then run the same command "
                     "again, which resumes")


def grading_from_record(record: dict, run_repeats: int) -> dict:
    """How :func:`run` graded a submission, from its record (``bench.json``): the ``grading`` of its score report, with
    a note when the repeats were not the run's or an image id differs from the one the run recorded."""
    notes = []
    if record["repeats"] != run_repeats:
        notes.append(f"{record['repeats']} repeat(s) per candidate, where the run graded {run_repeats}; repeats that "
                     "disagree are unresolved, so these rates were not graded as the published ones")
    differ = sorted(t for t, v in record["images"].items() if not v["same_as_recorded"])
    if differ:
        notes.append(f"the sandbox images of {', '.join(differ)} have other ids than the run recorded (images rebuilt "
                     "from the same pinned requirements); both ids are in bench.json")
    return {"by": "tracecontract bench", "repeats": record["repeats"], "run_repeats": run_repeats,
            "limits": record["limits"], "harness_version": record["harness_version"], "images": record["images"],
            "notes": notes}


def _git_revision(repo_root: Path) -> str | None:
    """HEAD, with ``+dirty`` when tracked files differ from it (the convention of ``evaluate.code_revision``)."""

    def git(*args: str) -> str | None:
        try:  # only the hash and whether the status is empty are read: a byte that is not UTF-8 is replaced
            p = subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout.strip() if p.returncode == 0 else None

    rev = git("rev-parse", "HEAD")
    if not rev:
        return None
    return rev + ("" if git("status", "--porcelain", "--untracked-files=no") == "" else "+dirty")


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def out_dir_problem(out_dir: Path, tasks: Sequence[str]) -> str | None:
    """Why :func:`run` may not write its files to ``out_dir`` for ``tasks``, or ``None``. It writes only its own files:
    no symbolic link may lie anywhere inside ``out_dir`` (a write or a removal would reach outside it), and each path it
    writes must be absent or of the kind it writes (``bench.json``, ``results.jsonl``, the score files and each task's
    ``spec.json`` regular files; ``logs/``, each task's directory and its ``tests/`` directories)."""
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        return None
    for top, dirs, files in os.walk(out_dir):  # links are not followed
        for name in (*dirs, *files):
            if (Path(top) / name).is_symlink():
                return (f"{Path(top) / name} is a symbolic link: the bench writes and removes only its own files in the "
                        "output directory, so a link there is refused; choose a new directory")
    kinds = {"bench.json": "file", "results.jsonl": "file", "logs": "dir"}
    for t in tasks:
        kinds |= {t: "dir", f"{t}/tests": "dir", f"{t}/spec.json": "file"}
    for rel, kind in kinds.items():
        p = out_dir / rel
        if p.exists() and not (p.is_file() if kind == "file" else p.is_dir()):
            return f"{p} is not a {'regular file' if kind == 'file' else 'directory'}, which the bench writes there"
    return score_files_problem(out_dir)


def _read_record(record_path: Path) -> dict | None:
    """The bench record at ``record_path`` (a ``bench.json``) as written, or ``None`` when there is none; a file that is
    not a :class:`BenchRecord` (a link, a directory, malformed JSON, a key given twice, a field missing or of another
    type) is a :class:`BenchError`."""
    if not record_path.exists() and not record_path.is_symlink():
        return None
    if record_path.is_symlink() or not record_path.is_file():
        raise BenchError(f"{record_path} is not a regular file, so it is not a bench record")
    try:
        text = record_path.read_text(encoding="utf-8").removeprefix("\ufeff")
        record = _json_line(text)
        BenchRecord.model_validate_json(text, strict=True)
    except (OSError, ValueError) as exc:
        raise BenchError(f"{record_path} is not a bench record as `tracecontract bench` writes it "
                         f"({_first_problem(exc)})") from None
    return record  # type: ignore[return-value]


def run(repo_root: Path, *, out_dir: Path, submission: Path | None = None, baseline: str | None = None,
        tasks: Sequence[str] | None = None, repeats: int | None = None, cache_dir: Path,
        candidates: Sequence[str] | None = None, n_boot: int = 2000,
        progress: Callable[[str], None] = lambda s: None) -> dict:
    """Grade a submission (or a published condition's frozen tests, ``baseline``) on the pool and score it.

    Grades every pool candidate and the reference solution of each submitted task. Before anything is written to
    ``out_dir``, the submission is staged and linted in a temporary directory, ``out_dir`` is checked
    (:func:`out_dir_problem`: no symbolic link in it, and each path the bench writes absent or of the kind it writes),
    the results already there are checked (:func:`bench_results`) and the host is checked (:func:`check_environment`:
    each task's base snapshot, and Docker); each refusal is a :class:`BenchError` that names the fix, and running the
    same command again after one gives the same refusal. Then it writes ``<out_dir>/bench.json`` (what was graded, in
    which images, with which limits) first, so that a run that fails from then on can be resumed, then
    ``<task id>/tests`` and ``<task id>/spec.json`` (the graded copy and its spec), ``results.jsonl`` (one result per
    graded pair), ``logs/`` and, once every pool candidate of the submitted tasks has an outcome, ``finished_at`` in
    ``bench.json``, ``score.json`` and ``score.md`` (:func:`write_score_files`). Running again with the same submission
    and configuration (the same checks and content, baseline, repeats, limits, harness and run records) resumes: graded
    pairs are kept. ``candidates`` (candidate ids) grades only those, which leaves the score and ``finished_at``
    unwritten unless every pair is then graded (a test helper).
    ``repeats`` other than the run's is allowed (a quicker check) and said in the report: repeats that disagree are
    ``unresolved``, so the rates are then not graded as the published ones. A sandbox harness other than the one the
    run's results record is refused. Docker is needed.
    """
    from .sandbox.docker_runner import HARNESS_VERSION, Limits

    if (submission is None) == (baseline is None):
        raise BenchError("give a submission directory or a baseline condition, not both and not neither")
    repo_root, out_dir = Path(repo_root), Path(out_dir)
    check_out_dir(out_dir, repo_root)
    pool = load_pool(repo_root)
    if pool.harness != (HARNESS_VERSION,):
        raise BenchError(f"this sandbox harness is {HARNESS_VERSION}, but the run's results record "
                         f"{', '.join(pool.harness) or 'none'}: outcomes graded here would not be graded as the "
                         "published ones")
    record_path = out_dir / "bench.json"
    if (out_dir.exists() or out_dir.is_symlink()) and not out_dir.is_dir():
        raise BenchError(f"the output directory {out_dir} is not a directory")
    if out_dir.exists() and any(out_dir.iterdir()) and not (record_path.exists() or record_path.is_symlink()):
        raise BenchError(f"{out_dir} is not empty and holds no bench.json: choose an empty or new directory")
    previous = _read_record(record_path)
    limits = Limits(**pool.manifest["limits"])
    run_repeats = int(pool.manifest["repeats"])
    repeats = run_repeats if repeats is None else int(repeats)
    if repeats < 1:
        raise BenchError("repeats must be at least 1")
    stage = Path(tempfile.mkdtemp(prefix="tc_bench_"))  # outside out_dir: a refusal leaves out_dir as it was
    try:
        staged, check_ids, name = _stage(repo_root, pool, submission, baseline, tasks, stage)
        lint, specs = _lint_and_specs(staged, check_ids)
        problem = _submission_problem(lint, specs)
        if problem:
            raise BenchError(problem)
        content = {t: s.content_sha256 for t, s in specs.items()}
        checks = {t: [c.check_id for c in s.checks] for t, s in specs.items()}
        if previous is not None and (previous["submission_sha256"] != content or previous["checks"] != checks
                                     or previous["baseline"] != baseline or previous["repeats"] != repeats
                                     or previous["limits"] != asdict(limits)
                                     or previous["harness_version"] != HARNESS_VERSION
                                     or previous["run_sha256"] != pool.sha256):
            raise BenchError(f"{out_dir} holds the results of another submission or configuration (bench.json): "
                             "choose a new directory, or grade the same submission with the same repeats")
        problem = out_dir_problem(out_dir, sorted(specs))
        if problem:
            raise BenchError(problem)
        results_path = out_dir / "results.jsonl"
        kept = bench_results(results_path, previous, pool, complete=False) if previous is not None else []
        check_environment(repo_root, sorted(specs))
        record = previous or {
            "bench": "tracecontract bench (decision log D87)", "name": name, "pool": POOL_RUN, "run_sha256": pool.sha256,
            "submission": str(Path(submission).resolve()) if submission is not None else None, "baseline": baseline,
            "submission_sha256": content, "checks": checks, "repeats": repeats, "limits": asdict(limits),
            "harness_version": HARNESS_VERSION, "code_revision": _git_revision(repo_root), "started_at": _now(),
            "images": {}, "lint": lint}
        write_json(record, record_path)  # the first write: from here on, the same command resumes
        for t, d in staged.items():  # the graded copy, next to its spec
            dst = out_dir / t / "tests"
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(d, dst)
            dump(specs[t], out_dir / t / "spec.json")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    specs = {t: submission_spec(t, out_dir / t, out_dir / t / "tests", check_ids.get(t)) for t in staged}
    if {t: s.content_sha256 for t, s in specs.items()} != content:
        raise BenchError("the graded copy of the submission changed while it was staged")
    done = {(r.task_id, r.candidate_id) for r in kept}
    graded_now = 0
    from .sandbox import docker_runner  # looked up at call time, so the image build and grading can be replaced in tests

    base_root = repo_root / "snapshots"
    for t in sorted(specs):
        m = load(repo_root / "tasks" / t / "task.json", TaskManifest)
        tag, image_id = _build_image(docker_runner.build_env_image, m.env_requirements, cache_dir, t)
        entry = pool.task_entry(t)
        record["images"][t] = {"tag": tag, "id": image_id, "recorded_tag": entry.get("image"),
                               "recorded_id": entry.get("image_id"), "same_as_recorded": image_id == entry.get("image_id")}
        write_json(record, record_path)
        ids = [c for c in pool.graded_ids(t) if candidates is None or c in candidates]
        for i, cid in enumerate(ids, 1):
            if (t, cid) in done:
                continue
            try:
                res = docker_runner.verify_candidate(
                    image=tag, base_dir=base_root / t, spec=specs[t], task_dir=out_dir / t,
                    candidate=pool.candidates[(t, cid)], run_id=f"bench-{POOL}", repeats=repeats,
                    candidate_pythonpath=m.candidate_pythonpath, repo_test_args=m.repo_test_args, limits=limits,
                    log_dir=out_dir / "logs")
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                raise BenchError(f"{t} {cid}: grading stopped ({_last_line(str(exc)) or type(exc).__name__}); the pairs "
                                 "graded so far are kept in results.jsonl, and the same command resumes") from None
            append_jsonl(res, results_path)
            done.add((t, cid))
            graded_now += 1
            progress(f"{t} {i}/{len(ids)} {cid}: {res.outcome.value}")
    if any((t, c) not in done for t in specs for c in pool.graded_ids(t)):  # only some candidates were graded
        record.pop("finished_at", None)
    elif graded_now or not record.get("finished_at"):
        record["finished_at"] = _now()
    write_json(record, record_path)
    rows = bench_results(results_path, record, pool, complete=False)
    outcomes = outcomes_from_results(rows, SUBMISSION) if rows else {}
    if candidates is not None:
        return {"bench": str(record_path), "graded": len(outcomes), "scored": False, "outcomes":
                {f"{t} {c}": o for (t, c), o in sorted(outcomes.items())}}
    grading = grading_from_record(record, run_repeats)
    report = score_report(pool, outcomes, tasks=sorted(specs), n_boot=n_boot, name=record["name"], grading=grading)
    write_score_files(report, out_dir)
    return report


# ---------------------------------------------------------------------------
# A smoke run: each task's reference solution and its no-op, graded once
# ---------------------------------------------------------------------------


def smoke_candidates(repo_root: Path, pool: Pool, tasks: Sequence[str]) -> list[tuple[str, str, Candidate]]:
    """The pairs of a smoke run, ``(task, kind, candidate)``: for each task, its reference solution (``reference``,
    the pool's) and its no-op (``noop``, ``tasks/<id>/candidates/<id>-noop-eval.json``: the unchanged base repository,
    which the task registers and which is not in the pool)."""
    out = []
    for t in tasks:
        refs = pool.reference_ids(t)
        if len(refs) != 1:
            raise BenchError(f"{t}: the pool holds {len(refs)} reference solutions, not one")
        out.append((t, "reference", pool.candidates[(t, refs[0])]))
        rel = f"candidates/{t}-noop-eval.json"
        m = load(Path(repo_root) / "tasks" / t / "task.json", TaskManifest)
        if rel not in m.candidates:
            raise BenchError(f"{t}: the task registers no no-op candidate {rel}")
        noop = load(Path(repo_root) / "tasks" / t / rel, Candidate)
        if noop.origin != CandidateOrigin.noop or (t, noop.candidate_id) in pool.known():
            raise BenchError(f"{t}: {rel} is not a no-op outside the pool")
        out.append((t, "noop", noop))
    return out


def smoke_entry(kind: str, result: VerificationResult) -> dict:
    """One pair of a smoke run: the outcome, the decision (``pass``, or ``reject`` for every other outcome) and whether
    it is the expected one (:data:`SMOKE_EXPECTED`); for an unexpected one, the checks that did not pass and the
    grader's first diagnostics."""
    decision = "pass" if result.outcome == Outcome.passed else "reject"
    entry = {"candidate_id": result.candidate_id, "outcome": result.outcome.value, "decision": decision,
             "expected": SMOKE_EXPECTED[kind], "as_expected": decision == SMOKE_EXPECTED[kind]}
    if not entry["as_expected"]:
        entry["checks_not_passed"] = sorted(c.check_id for c in result.checks if c.status != "passed")
        entry["diagnostics"] = result.diagnostics[:5]
    return entry


def smoke_line(task_id: str, kind: str, entry: dict) -> str:
    """The progress line of one pair of a smoke run."""
    what = entry["decision"] + (f" ({entry['outcome']})" if entry["decision"] == "reject" else "")
    verdict = "as expected" if entry["as_expected"] else f"NOT AS EXPECTED: a verifier should {entry['expected']} it"
    return f"{task_id} {'no-op' if kind == 'noop' else kind} {entry['candidate_id']}: {what}, {verdict}"


def smoke(repo_root: Path, *, submission: Path | None = None, baseline: str | None = None,
          tasks: Sequence[str] | None = None, cache_dir: Path,
          progress: Callable[[str], None] = lambda s: None) -> dict:
    """Grade each submitted task's reference solution and its no-op once (``tracecontract bench --smoke``): a verifier
    should pass the reference and reject the no-op (:data:`SMOKE_EXPECTED`). The submission is staged and linted, and
    the host checked, as :func:`run` does; the graded copy and the grader's output stay in a temporary directory, which
    is removed. Nothing is written and nothing is scored: the no-op is not in the pool, and neither pair enters a rate.
    ``ok`` says whether every pair went as expected. Docker is needed."""
    from .sandbox.docker_runner import HARNESS_VERSION, Limits

    repo_root = Path(repo_root)
    pool = load_pool(repo_root)
    if pool.harness != (HARNESS_VERSION,):
        raise BenchError(f"this sandbox harness is {HARNESS_VERSION}, but the run's results record "
                         f"{', '.join(pool.harness) or 'none'}: outcomes graded here would not be graded as the "
                         "published ones")
    limits = Limits(**pool.manifest["limits"])
    stage = Path(tempfile.mkdtemp(prefix="tc_bench_smoke_"))
    results: dict[str, dict[str, dict]] = {}
    try:
        staged, check_ids, name = _stage(repo_root, pool, submission, baseline, tasks, stage)
        lint, specs = _lint_and_specs(staged, check_ids)
        problem = _submission_problem(lint, specs)
        if problem:
            raise BenchError(problem)
        pairs = smoke_candidates(repo_root, pool, sorted(specs))
        check_environment(repo_root, sorted(specs))
        from .sandbox import docker_runner  # looked up at call time, so the image build and grading can be replaced

        for t in sorted(specs):
            m = load(repo_root / "tasks" / t / "task.json", TaskManifest)
            tag, _ = _build_image(docker_runner.build_env_image, m.env_requirements, cache_dir, t)
            for _, kind, cand in (p for p in pairs if p[0] == t):
                try:
                    res = docker_runner.verify_candidate(
                        image=tag, base_dir=repo_root / "snapshots" / t, spec=specs[t], task_dir=staged[t].parent,
                        candidate=cand, run_id=f"bench-smoke-{POOL}", repeats=1,
                        candidate_pythonpath=m.candidate_pythonpath, repo_test_args=m.repo_test_args, limits=limits)
                except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    raise BenchError(f"{t} {cand.candidate_id}: grading stopped "
                                     f"({_last_line(str(exc)) or type(exc).__name__}); nothing was written, and the "
                                     "same command runs the smoke run again") from None
                entry = smoke_entry(kind, res)
                results.setdefault(t, {})[kind] = entry
                progress(smoke_line(t, kind, entry))
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {"name": name, "smoke": True, "ok": all(e["as_expected"] for v in results.values() for e in v.values()),
            "tasks": results, "note": SMOKE_NOTE}


# ---------------------------------------------------------------------------
# The bench's files: their models, and their JSON Schemas in docs/bench/
# ---------------------------------------------------------------------------

OutcomeValue = Literal["pass", "task_failure", "environment_failure", "verifier_error", "timeout", "unresolved"]
Condition = Literal["initial_plain", "initial_audited", "full_plain", "full_audited", "llm_freeform", "repo_tests"]
Short = Literal["C1", "C2", "C3", "C4", "B2", "B1"]
NegativeType = Literal["correction_violating", "initial_violating", "unspecified"]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def _any_case(word: str) -> str:
    """A regular expression that matches ``word`` in any case, without inline flags (JSON Schema has none)."""
    return "".join(f"[{ch.lower()}{ch.upper()}]" if ch.isalpha() else re.escape(ch) for ch in word)


# An outcome as an outcomes file may give it: pass, fail or another outcome value, in any case, spaces around it.
OUTCOME_PATTERN = (r"^\s*(?:" + "|".join(_any_case(w) for w in ("pass", "fail", *sorted(OUTCOMES - {"pass"})))
                   + r")\s*$")


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OutcomeRecord(BaseModel):
    """One record of an outcomes file, as `tracecontract bench-score --outcomes` reads it: an object on one line of a
    JSON Lines file, or a row of a CSV file whose header row names the fields. It gives one verifier's outcome on one
    candidate of the pool. Other fields are ignored."""

    model_config = ConfigDict(extra="allow")

    task_id: str = Field(pattern=r"\S", description="The candidate's task, e.g. CS-01.")
    candidate_id: str = Field(pattern=r"\S", description="The candidate's id in the pool, or its id in a blinded "
                              "export (`bench-score --key` maps it back).")
    outcome: str = Field(pattern=OUTCOME_PATTERN, description="pass, fail (read as task_failure) or another outcome "
                         "value; case and surrounding spaces do not matter. Every outcome other than pass is a "
                         "rejection.")
    verifier_id: str | None = Field(default=None, description="Optional; a file holds the outcomes of one verifier.")

    @field_validator("task_id", "candidate_id")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("verifier_id", mode="before")
    @classmethod
    def _as_text(cls, v: object) -> object:
        return v if v is None or isinstance(v, str) else str(v)  # as the reader has always taken it

    @field_validator("outcome")
    @classmethod
    def _canonical(cls, v: str) -> str:
        o = v.strip().lower()
        return FAIL_ALIAS.get(o, o)


class Rate(_File):
    """A rate over the counted candidates: num of den, with the macro average over the tasks and two intervals (a
    cluster bootstrap over task families, not inferential with four families, and the exact interval, which ignores
    the clustering)."""

    rate: float | None
    num: int
    den: int
    ci95: tuple[float, float] | None
    macro: float | None
    exact95: tuple[float, float] | None
    ci95_degenerate: bool


class Count(_File):
    """num of den."""

    num: int
    den: int


class CountRate(_File):
    """num of den, and their ratio (null when den is 0)."""

    num: int
    den: int
    rate: float | None


class TaskRates(_File):
    """False acceptance (fa) and false rejection (fr) counts of one task."""

    fa_num: int
    fa_den: int
    fr_num: int
    fr_den: int


class WithoutInfra(_File):
    """The rates with infrastructure outcomes left out of the counts."""

    fa: float | None
    fa_den: int
    fr: float | None
    fr_den: int


class Accepted(_File):
    """The invalid attempts of one negative type that passed: accepted of n."""

    accepted: int
    n: int


class ReferenceSolutions(_File):
    """The outcomes on the reference solutions, which a verifier should pass."""

    passed: int = Field(alias="pass")
    n: int
    outcomes: dict[OutcomeValue, int]
    not_graded: int | None = Field(default=None, description="Present when a reference solution has no outcome.")


class Sanity(_File):
    """The reference solutions' outcomes, reported apart from the rates."""

    reference: ReferenceSolutions


class SecondLabeling(_File):
    """The rates under the second labeling: each attempt labelled from the independent labeler's outcome."""

    false_acceptance: CountRate
    false_rejection: CountRate
    excluded_unlabeled_or_ambiguous: int
    per_family: dict[str, TaskRates]


class VerifierScore(_File):
    """One verifier's score over the pool's attempts of the scored tasks, computed as the published analysis computes
    a condition's. False acceptance: an invalid attempt passes. False rejection: a valid attempt does not pass."""

    false_acceptance: Rate
    false_rejection: Rate
    infrastructure: Count
    excluded_unlabeled_or_ambiguous: int
    per_task_rates: dict[str, TaskRates]
    sensitivity_excluding_infra: WithoutInfra
    youden_j: float | None
    ci95_not_inferential: bool
    tasks_with_any_accepted_negative: Count
    by_negative_type: dict[NegativeType, Accepted]
    outcomes: dict[OutcomeValue, int]
    n_counted: int
    sanity: Sanity
    second_labeling: SecondLabeling


class PublishedScore(VerifierScore):
    """A published verifier's score, from the run's recorded outcomes, over the same tasks; short is its name in the
    paper."""

    short: Short


class CandidateEntry(_File):
    """One attempt of the pool: its label, negative type and violated requirements, as the run's analysis records them,
    the submission's outcome and each published verifier's recorded outcome."""

    task_id: str
    candidate_id: str
    label: Literal["valid", "invalid", "ambiguous"] | None
    negative_type: Literal["", "correction_violating", "initial_violating", "unspecified"]
    violated: list[str]
    submission: OutcomeValue | None
    published: dict[Short, OutcomeValue | None]


class Agreement(_File):
    """The attempts on which the submission's decision (pass, or a rejection) is the published verifier's: same of n."""

    same: int
    n: int


class ScorePool(_File):
    """The pool that was scored, and the sha256 of the run's records it was read from."""

    run: str
    tasks: list[str]
    n_candidates: int
    labels: dict[str, int]
    label_rule: str
    excluded_attempts: dict[str, str]
    run_sha256: dict[str, Sha256]


class LimitsRecord(_File):
    """The sandbox's limits per graded run."""

    cpus: float
    memory: str
    pids: int
    wall_s: float
    tmp_size: str
    work_size: str


class ImageRecord(_File):
    """A task's sandbox image on this host, beside the one the run recorded."""

    tag: str
    id: str
    recorded_tag: str | None
    recorded_id: str | None
    same_as_recorded: bool


class BenchGrading(_File):
    """How tracecontract bench graded the submission (from its bench.json)."""

    by: Literal["tracecontract bench"]
    repeats: int = Field(ge=1)
    run_repeats: int = Field(ge=1)
    limits: LimitsRecord
    harness_version: str
    images: dict[str, ImageRecord]
    notes: list[str]


class OutsideGrading(_File):
    """Outcomes graded outside tracecontract bench: what the bench could not check."""

    by: Literal["outside tracecontract bench"]
    notes: list[str]


class ScoreReport(_File):
    """score.json, as tracecontract bench and bench-score write it: the submission's score beside each published
    verifier's, over the same tasks, with each attempt's outcomes and the notes on labels, grading, exposure and
    inference. The labels are model proposals under the automated rule D19; no human label exists."""

    name: str
    pool: ScorePool
    submission: VerifierScore
    published: dict[Condition, PublishedScore]
    candidates: list[CandidateEntry]
    agreement: dict[Short, Agreement]
    grading: Annotated[BenchGrading | OutsideGrading, Field(discriminator="by")]
    second_labeling_rule: str
    exposure: str
    inference: str


class LintFinding(_File):
    """A finding of the linter of process-separated tests."""

    file: str
    line: int
    code: str
    message: str


class BenchRecord(_File):
    """bench.json, as tracecontract bench writes it before it grades anything: what is graded, with which repeats,
    limits and sandbox harness, and the images used; finished_at is written when grading ends."""

    bench: str
    name: str
    pool: str
    run_sha256: dict[str, Sha256]
    submission: str | None
    baseline: str | None
    submission_sha256: dict[str, Sha256]
    checks: dict[str, list[str]]
    repeats: int = Field(ge=1)
    limits: LimitsRecord
    harness_version: str
    code_revision: str | None
    started_at: str
    finished_at: str | None = None
    images: dict[str, ImageRecord]
    lint: dict[str, list[LintFinding]]


class PoolCandidate(_File):
    """One line of candidates.jsonl in an export of tracecontract bench-pool: a candidate, the task's two user turns
    and the diff the grader applies. It holds no label, outcome or instruction variant."""

    id: str = Field(description="The candidate's id in the export: random in a blinded export (P and six hexadecimal "
                    "digits), else the candidate id, which names the instruction variant.")
    task_id: str
    first_request: str = Field(description="The user's first request: the first scripted turn of the task.")
    correction: str = Field(description="The user's correction, which followed the first request: the second and last "
                            "scripted turn.")
    graded_diff: str = Field(description="The change to the task's base repository that the grader applies: the "
                             "candidate's patch without the test and configuration files that the patch policy "
                             "removes.")
    graded_diff_sha256: Sha256 = Field(description="The sha256 of graded_diff in UTF-8.")


class PoolBase(_File):
    """A task's base repository: a pinned commit, which the command built_by builds as the grader uses it."""

    repo_url: str
    commit: str
    built_by: str


class PoolTask(_File):
    """A task of an export: its number of candidates and its base repository."""

    candidates: int
    base: PoolBase


class PoolExport(_File):
    """pool.json in an export of tracecontract bench-pool: whether its ids are blinded, the sha256 of the run's records
    it was made from, each task's candidates and base, and the sha256 of its other files."""

    export: Literal["tracecontract bench-pool"]
    pool: str
    run_sha256: dict[str, Sha256]
    blind: bool
    n_candidates: int
    tasks: dict[str, PoolTask]
    files_sha256: dict[str, Sha256]


class PoolKeyEntry(_File):
    """What a random id of a blinded export stands for."""

    task_id: str
    candidate_id: str
    graded_diff_sha256: Sha256


class PoolKey(_File):
    """The key of a blinded export (tracecontract bench-pool --blind --key), which bench-score --key reads: each random
    id's candidate. It is kept apart from the export; the seed, when one was given, is recorded here only."""

    key: Literal["tracecontract bench-pool --blind"]
    created_at: str
    seed: int | None
    run_sha256: dict[str, Sha256]
    candidates_sha256: Sha256 = Field(description="The sha256 of the export's candidates.jsonl.")
    ids: dict[str, PoolKeyEntry]


# The JSON Schema files of docs/bench/ (tracecontract bench-schemas), each with the model it is generated from and what
# it describes.
SCHEMAS: dict[str, tuple[type[BaseModel], str]] = {
    "outcomes.schema.json": (OutcomeRecord, "One record of an outcomes file (bench-score --outcomes): an object on one "
                             "line of JSON Lines, or a CSV row whose cells the header row names"),
    "results.schema.json": (VerificationResult, "One line of a results file (bench-score RESULTS --verifier-id), as "
                            "tracecontract bench and evaluate write it; reward is 1.0 when the outcome is pass and 0.0 "
                            "otherwise, which the schema does not express"),
    "score.schema.json": (ScoreReport, "score.json of tracecontract bench and bench-score"),
    "bench.schema.json": (BenchRecord, "bench.json of tracecontract bench"),
    "pool.schema.json": (PoolExport, "pool.json of an export of tracecontract bench-pool"),
    "pool-candidate.schema.json": (PoolCandidate, "One line of candidates.jsonl of an export of tracecontract "
                                   "bench-pool"),
    "pool-key.schema.json": (PoolKey, "The key of a blinded export (tracecontract bench-pool --blind --key)"),
}


def json_schemas() -> dict[str, str]:
    """The text of each JSON Schema file of ``docs/bench/`` (:data:`SCHEMAS`), generated from its model."""
    out = {}
    for name, (model, what) in SCHEMAS.items():
        comment = (f"{what}. Generated from {model.__module__}.{model.__qualname__} by `tracecontract bench-schemas`; "
                   "do not edit.")
        doc = {"$schema": SCHEMA_DIALECT, "$comment": comment, **model.model_json_schema()}
        out[name] = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    return out


def write_schemas(repo_root: Path, *, out_dir: Path | None = None, check: bool = False) -> dict:
    """Write the JSON Schemas of the bench's files (:func:`json_schemas`) to ``out_dir`` (default ``docs/bench``), or
    with ``check`` write nothing and compare. A ``*.schema.json`` file there that is not generated is stale and, unless
    ``check``, removed. ``unchanged`` says whether the directory already held them as generated, each as a regular
    file. Refused (:class:`BenchError`) before anything is written: an ``out_dir`` that is not a directory or lies
    inside the repository's ``tasks/``, ``results/`` or ``snapshots/``, and, unless ``check``, a schema's path that is
    a symbolic link or not a regular file (a link is never written through)."""
    d = Path(out_dir) if out_dir is not None else Path(repo_root) / SCHEMA_DIR
    if (d.exists() or d.is_symlink()) and not d.is_dir():
        raise BenchError(f"the schema directory {d} is not a directory")
    for name in PROTECTED_ROOTS:
        if _inside(d, Path(repo_root) / name):
            raise BenchError(f"the schema directory {d} is inside the repository's {name}/, which holds the recorded "
                             "tasks, runs and snapshots: choose another directory")
    want = json_schemas()

    def generated(p: Path, text: str) -> bool:
        if not p.is_file() or p.is_symlink():
            return False
        try:
            return p.read_text(encoding="utf-8") == text
        except (OSError, UnicodeDecodeError):  # unreadable: not the schema as generated
            return False

    differ = sorted(n for n, text in want.items() if not generated(d / n, text))
    stale = sorted(p.name for p in d.glob("*.schema.json") if p.name not in want) if d.is_dir() else []
    odd = [d / n for n in (*want, *stale) if (d / n).is_symlink() or ((d / n).exists() and not (d / n).is_file())]
    if odd and not check:
        raise BenchError(f"{odd[0]} is not a regular file: a schema is written as a new file or over an earlier one, "
                         "never through a link or over a directory")
    if not check:
        d.mkdir(parents=True, exist_ok=True)
        for n in differ:
            (d / n).write_text(want[n], encoding="utf-8")
        for n in stale:
            (d / n).unlink()
    return {"dir": str(d), "schemas": sorted(want), "differ": differ, "stale": stale,
            "unchanged": not differ and not stale}
