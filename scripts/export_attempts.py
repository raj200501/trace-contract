"""A flat table of the analysed ``fresh-v1`` attempts and the four reference solutions, for loading into a dataframe.

Usage::

    python scripts/export_attempts.py [--out DIR] [--check]

Writes ``attempts_table.csv`` and ``attempts_table.md`` into ``--out`` (default ``data/fresh/fresh-v1``). ``--check``
writes nothing: it rebuilds both files and compares them byte for byte with the files in ``--out`` (exit status 0 when
they are identical, 1 when not). An output directory inside ``results/`` or ``tasks/`` is refused (exit status 2):
those trees hold the recorded, hash-locked records, and this table is derived from them.

The CSV has one row per fresh attempt of the run ``results/runs/fresh-v1`` that its analysis counts, and one per
task's reference solution, which the analysis grades as a sanity check and never counts in a rate. Each row holds the
attempt's identity, its labels, the run's outcome under each evaluated condition (C1 to C4, B1 and B2) and the
candidate record that holds its patch. The Markdown file documents every column, says what the labels are and how
to load the table, and gives the counts that the table yields; it is generated from the same column list, so the two
cannot drift apart.

Inputs, read and never written: the run's ``manifest.json`` and ``results.jsonl``, and the task directories that the
manifest names (``task.json``, the candidate records, the reference contract and the stratum candidates that the run
graded), read with the analysis' own code (:func:`tracecontract.analysis.build_rows`, the label rule of the published
analysis: a human label where one exists, else rule D19's proposal). No candidate code is executed and nothing is
graded. The rules are the analysis':

* **Rows.** A fresh attempt that :func:`tracecontract.analysis.attempt_exclusion` excludes (its fresh-attempt audit
  found a read of forbidden material) has no row; the Markdown file names it, with the reason. A candidate of any
  origin other than a fresh attempt or a reference solution is refused: the run graded no other.
* **Labels.** ``proposed_label_d19`` is the latest label of rule D19 (labeler ``analysis.PILOT_LABELER``) and
  ``violated_requirements_d19`` its violated requirements; ``negative_type`` is the analysis' type of the row
  (:func:`tracecontract.analysis.build_rows`). ``proposed_label_independent`` is the independent labeler's outcome
  read as the analysis reads it (:func:`tracecontract.analysis.independent_label`). ``human_label`` is the
  candidate's final human label (:meth:`tracecontract.schemas.Candidate.final_label`): none exists, so it is empty.
  Every label in the table is a model proposal.
* **Outcomes.** The run's recorded outcome of each evaluated condition's verifier on the candidate; only ``pass`` is
  an acceptance (``tracecontract.metrics``). Every row must have one outcome per condition.
* **Values.** Every value of a column with a closed set of values must be one that the Markdown file documents; an
  unknown value is refused rather than written undocumented.

The pool is public, so a rate computed on this table is post hoc, exploratory (not pre-specified) (decision log D87).
``tests/test_export_attempts.py`` ties the table's counts to ``results/runs/fresh-v1/analysis.json``.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from tracecontract.analysis import (
    INDEPENDENT_LABELER,
    PILOT_LABELER,
    _patch_key,
    build_rows,
    independent_label,
)
from tracecontract.schemas import Candidate, CandidateOrigin, Outcome, TaskManifest
from tracecontract.store import load

ROOT = Path(__file__).resolve().parents[1]
RUN = "results/runs/fresh-v1"
TASKS = "tasks"
OUT = "data/fresh/fresh-v1"
CSV_NAME, MD_NAME = "attempts_table.csv", "attempts_table.md"
PROTECTED = ("results", "tasks")  # recorded, hash-locked trees: never an output directory
ATTEMPT, REFERENCE = CandidateOrigin.fresh_attempt.value, CandidateOrigin.reference.value
# The evaluated conditions in the paper's order: (short name, condition id, what the verifier is).
CONDITIONS = (
    ("C1", "initial_plain", "tests generated from the initial-request-only contract"),
    ("C2", "initial_audited", "tests generated from the initial-request-only contract, after the predefined audit"),
    ("C3", "full_plain", "tests generated from the correction-aware contract, built from the whole session"),
    ("C4", "full_audited", "tests generated from the correction-aware contract, after the predefined audit"),
    ("B1", "repo_tests", "the repository's tests at the session's final state"),
    ("B2", "llm_freeform", "tests that a model wrote from the whole transcript, with no contract"),
)
OUTCOMES = tuple(o.value for o in Outcome)
VARIANT_ORDER = ("u1", "final")


class ExportError(ValueError):
    """The run's records cannot be exported as documented: refused before anything is written."""


@dataclass(frozen=True)
class Column:
    name: str
    meaning: str
    values: tuple[str, ...] | None = None  # the closed set of values ("" is an empty cell), or None for free values


COLUMNS: tuple[Column, ...] = (
    Column("task_id", "The controlled task (one per family): CS-01 humanize, CS-02 tinydb, CS-03 inflection, CS-04 "
                      "more-itertools.", ("CS-01", "CS-02", "CS-03", "CS-04")),
    Column("candidate_id", "The candidate's id, as in the run's `results.jsonl` and in its candidate record "
                           "(`candidate_file`)."),
    Column("origin", "`fresh_attempt`: an attempt by a fresh agent. `reference`: the task's reference solution, the "
                     "final state of its session, which the analysis grades as a sanity check and never counts in a "
                     "rate.", (ATTEMPT, REFERENCE)),
    Column("attempt_id", "The id in the attempt's record (the same as `candidate_id`); empty for a reference."),
    Column("configuration", "The agent configuration that made the attempt: `config-A`, the build session's default "
                            "model; `config-B`, the smallest model tier the agent tool offers (two tiers of one model "
                            "family). Empty for a reference.", ("config-A", "config-B", "")),
    Column("variant", "What the attempt was given: `u1`, the first request alone; `final`, the first request and the "
                      "correction. Empty for a reference.", ("u1", "final", "")),
    Column("proposed_label_d19", "The label that the pre-specified rule D19 proposes, which is the label of the run's "
                                 "analysis while no human label exists: `valid` when the attempt passes the reference "
                                 "checks and the regression norm, `invalid` when it fails either, `ambiguous` when "
                                 "the rule reaches no decision. Empty for a reference, which is not labelled.",
           ("valid", "invalid", "ambiguous", "")),
    Column("violated_requirements_d19", "The requirements of the task's reference contract that D19's proposal names "
                                        "as violated, `;`-separated, in the recorded order. `REGRESSION` is the "
                                        "regression norm: a test of the base repository that passes on the reference "
                                        "fails on the attempt. Empty when valid."),
    Column("negative_type", "For an invalid attempt, the analysis' kind of negative, from the turn that introduced "
                            "each violated requirement of the reference contract: `correction_violating`, at least one "
                            "was introduced after the first request (in these tasks, by the correction); "
                            "`initial_violating`, all by the first request; `unspecified`, none of the violated "
                            "requirements is in the reference contract (for example `REGRESSION` alone). Empty "
                            "otherwise.",
           ("correction_violating", "initial_violating", "unspecified", "")),
    Column("proposed_label_independent", "The second labeling: the independent labeler's outcome read as a label "
                                         "(`pass` is valid, `task_failure` invalid, any other outcome ambiguous). The "
                                         "labeler is per-requirement checks that an agent of the same model family "
                                         "wrote from the task's reference contract, as D19's reference checks were "
                                         "(protocol §15.5). Empty if it did not grade the candidate.",
           ("valid", "invalid", "ambiguous", "")),
    Column("human_label", "The candidate's final human label (adjudicated, else latest), which the analysis would use "
                          "in place of D19's. Empty: no human label exists.", ("valid", "invalid", "ambiguous", "")),
    *(Column(f"outcome_{short.lower()}_{cond}", f"The run's outcome for {short}: {what}. Only `pass` is an "
                                                "acceptance.", OUTCOMES)
      for short, cond, what in CONDITIONS),
    Column("patch_sha256", "The sha256 of the patch text in the candidate record, encoded as UTF-8 (the record is "
                           "refused when it is read if the two disagree)."),
    Column("candidate_file", "The candidate record, a JSON file, relative to the repository root. Its `patch` field "
                             "holds the patch: a unified diff against the task's base snapshot, which "
                             "`tracecontract snapshot tasks/<task_id>` builds."),
)
NAMES = tuple(c.name for c in COLUMNS)
OUTCOME_COLUMNS = {cond: f"outcome_{short.lower()}_{cond}" for short, cond, _ in CONDITIONS}


@dataclass(frozen=True)
class Table:
    rows: tuple[dict[str, str], ...]
    excluded: tuple[tuple[str, str, str], ...]  # (task, candidate, reason) of each attempt the analysis excludes
    n_distinct_attempt_patches: int  # distinct graded patches among the attempts (the analysis' counting unit)


def _candidate_files(manifest: dict, tasks_root: Path, repo_root: Path) -> dict[tuple[str, str], str]:
    """``{(task, candidate): path of its record relative to repo_root}``: the stratum candidates as the run's manifest
    records them, and the task's own candidates as its ``task.json`` lists them."""
    out: dict[tuple[str, str], str] = {}
    for t in manifest["tasks"]:
        tid = t["task_id"]
        tdir = tasks_root / tid
        for rel in load(tdir / "task.json", TaskManifest).candidates:
            c = load(tdir / rel, Candidate)
            out[(tid, c.candidate_id)] = (tdir / rel).resolve().relative_to(repo_root.resolve()).as_posix()
        for cid, rec in t.get("candidates", {}).items():
            if rec.get("stratum") is not None:
                out[(tid, cid)] = (tdir / rec["path"]).resolve().relative_to(repo_root.resolve()).as_posix()
    return out


def _d19(c: Candidate):
    """The latest label of rule D19 on ``c`` (labeler ``PILOT_LABELER``), or None."""
    found = [lb for lb in c.labels if lb.labeler == PILOT_LABELER]
    return found[-1] if found else None


def build_table(repo_root: Path = ROOT) -> Table:
    """The table's rows, sorted by task and candidate id, and the attempts the analysis excludes."""
    run_dir, tasks_root = repo_root / RUN, repo_root / TASKS
    cands: dict = {}
    excluded: dict = {}
    support: dict = {}
    rows, _ = build_rows(run_dir, tasks_root, allow_proposed=True, candidates=cands, excluded=excluded,
                         support=support)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    files = _candidate_files(manifest, tasks_root, repo_root)
    by_key: dict[tuple[str, str], dict] = {}
    for r in rows:
        k = (r.task_id, r.candidate_id)
        if r.origin not in (ATTEMPT, REFERENCE):
            raise ExportError(f"{r.task_id} {r.candidate_id}: origin {r.origin!r}; the table holds fresh attempts and "
                              "reference solutions only")
        if r.condition not in OUTCOME_COLUMNS:
            raise ExportError(f"{r.task_id} {r.candidate_id}: condition {r.condition!r} is not one of the table's "
                              f"({', '.join(OUTCOME_COLUMNS)})")
        entry = by_key.setdefault(k, {"negative_type": r.negative_type, "outcomes": {}})
        if r.condition in entry["outcomes"]:
            raise ExportError(f"{r.task_id} {r.candidate_id}: two outcomes under {r.condition}")
        if entry["negative_type"] != r.negative_type:
            raise ExportError(f"{r.task_id} {r.candidate_id}: its rows disagree on the negative type")
        entry["outcomes"][r.condition] = r.outcome
    out = []
    for (tid, cid), entry in sorted(by_key.items()):
        missing = [c for c in OUTCOME_COLUMNS if c not in entry["outcomes"]]
        if missing:
            raise ExportError(f"{tid} {cid}: no outcome under {', '.join(missing)}")
        c = cands[(tid, cid)]
        d19, human, att = _d19(c), c.final_label(), c.attempt
        il = independent_label(support.get((tid, cid), {}).get(INDEPENDENT_LABELER), c.origin.value)
        row = {
            "task_id": tid, "candidate_id": cid, "origin": c.origin.value,
            "attempt_id": att.attempt_id if att else "",
            "configuration": att.configuration if att else "",
            "variant": att.variant if att else "",
            "proposed_label_d19": d19.value if d19 else "",
            "violated_requirements_d19": ";".join(d19.violated_requirements) if d19 else "",
            "negative_type": entry["negative_type"],
            "proposed_label_independent": il or "",
            "human_label": human.value if human else "",
            **{OUTCOME_COLUMNS[cond]: entry["outcomes"][cond] for cond in OUTCOME_COLUMNS},
            "patch_sha256": c.patch_sha256,
            "candidate_file": files[(tid, cid)],
        }
        for col in COLUMNS:
            v = row[col.name]
            if col.values is not None and v not in col.values:
                raise ExportError(f"{tid} {cid}: {col.name} is {v!r}, which the table does not document "
                                  f"({', '.join(repr(x) for x in col.values)})")
            if any(ch in v for ch in "\r\n"):
                raise ExportError(f"{tid} {cid}: {col.name} holds a line break")
        out.append(row)
    attempts = [(r["task_id"], r["candidate_id"]) for r in out if r["origin"] == ATTEMPT]
    distinct = len({(t, _patch_key(cands[(t, cid)])) for t, cid in attempts})
    return Table(rows=tuple(out), excluded=tuple((t, cid, why) for (t, cid), why in sorted(excluded.items())),
                 n_distinct_attempt_patches=distinct)


def render_csv(table: Table) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(NAMES)
    for row in table.rows:
        w.writerow([row[n] for n in NAMES])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# The Markdown file
# ---------------------------------------------------------------------------

PANDAS_SNIPPET = '''import pandas as pd

t = pd.read_csv("data/fresh/fresh-v1/attempts_table.csv", dtype=str, keep_default_na=False)
a = t[t.origin == "fresh_attempt"]
invalid, valid = a.proposed_label_d19 == "invalid", a.proposed_label_d19 == "valid"
violators = a.negative_type == "correction_violating"
for col in [c for c in t.columns if c.startswith("outcome_")]:
    ok = a[col] == "pass"
    print(f"{col}: violators {(ok & violators).sum()}/{violators.sum()}, "
          f"FA {(ok & invalid).sum()}/{invalid.sum()}, FR {(~ok & valid).sum()}/{valid.sum()}")'''

CSV_SNIPPET = '''import csv

with open("data/fresh/fresh-v1/attempts_table.csv", newline="", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))
a = [r for r in rows if r["origin"] == "fresh_attempt"]
invalid = [r for r in a if r["proposed_label_d19"] == "invalid"]
valid = [r for r in a if r["proposed_label_d19"] == "valid"]
violators = [r for r in a if r["negative_type"] == "correction_violating"]


def accepted(rs, col):
    return sum(r[col] == "pass" for r in rs)


for col in [c for c in rows[0] if c.startswith("outcome_")]:
    print(f"{col}: violators {accepted(violators, col)}/{len(violators)}, "
          f"FA {accepted(invalid, col)}/{len(invalid)}, FR {len(valid) - accepted(valid, col)}/{len(valid)}")'''


def snippet_output(table: Table) -> str:
    """What both snippets print, computed here from the rows (``tests/test_export_attempts.py`` runs the csv one)."""
    a = [r for r in table.rows if r["origin"] == ATTEMPT]
    invalid = [r for r in a if r["proposed_label_d19"] == "invalid"]
    valid = [r for r in a if r["proposed_label_d19"] == "valid"]
    violators = [r for r in a if r["negative_type"] == "correction_violating"]
    lines = []
    for col in OUTCOME_COLUMNS.values():
        acc = {name: sum(r[col] == "pass" for r in rs) for name, rs in
               (("violators", violators), ("invalid", invalid), ("valid", valid))}
        lines.append(f"{col}: violators {acc['violators']}/{len(violators)}, FA {acc['invalid']}/{len(invalid)}, "
                     f"FR {len(valid) - acc['valid']}/{len(valid)}")
    return "\n".join(lines)


WIDTH = 118  # the repository's wrap width for Markdown prose


def _atoms(text: str) -> list[str]:
    """The words of ``text``, with each inline code span kept whole, so that a line break never splits one."""
    out: list[str] = []
    cur: list[str] = []
    inside = False
    for word in text.split():
        cur.append(word)
        if word.count("`") % 2:
            inside = not inside
        if not inside:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def _wrap(text: str, first: str = "", rest: str = "") -> list[str]:
    """``text`` as lines of at most :data:`WIDTH` characters (a longer code span stays on a line of its own)."""
    lines: list[str] = []
    prefix, cur = first, ""
    for atom in _atoms(text):
        if cur and len(prefix) + len(cur) + 1 + len(atom) > WIDTH:
            lines.append(prefix + cur)
            prefix, cur = rest, atom
        else:
            cur = f"{cur} {atom}" if cur else atom
    if cur:
        lines.append(prefix + cur)
    return lines


def _bullet(text: str) -> list[str]:
    return _wrap(text, "* ", "  ")


def _code(v: str) -> str:
    return f"`{v}`" if v else "empty"


_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def _words(n: int) -> str:
    """``n`` in words up to ten, as the repository's prose writes small counts; in digits above."""
    return _WORDS[n] if 0 <= n < len(_WORDS) else str(n)


def _join(items: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _values_cell(col: Column, rows: tuple[dict[str, str], ...]) -> str:
    """The values of ``col`` in the table: each value of a closed set with its number of rows; for a list column, each
    item with the number of rows that name it; otherwise the number of distinct values and the first one."""
    seen = Counter(r[col.name] for r in rows)
    empty = f"; empty ({seen['']})" if seen.get("") and col.values is None else ""
    if col.values is not None:
        return ", ".join(f"{_code(v)} ({seen[v]})" for v in col.values if v in seen)
    if col.name == "violated_requirements_d19":
        items = Counter(x for r in rows for x in r[col.name].split(";") if x)
        return ", ".join(f"`{x}` ({n})" for x, n in sorted(items.items())) + empty
    filled = [r[col.name] for r in rows if r[col.name]]
    return f"{len(set(filled))} distinct, for example `{filled[0]}`{empty}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def render_markdown(table: Table) -> str:
    rows = table.rows
    attempts = [r for r in rows if r["origin"] == ATTEMPT]
    refs = [r for r in rows if r["origin"] == REFERENCE]
    n_tasks = len({r["task_id"] for r in rows})
    agree = sum(r["proposed_label_d19"] == r["proposed_label_independent"] for r in attempts)
    disagree = [r["candidate_id"] for r in attempts if r["proposed_label_d19"] != r["proposed_label_independent"]]
    labels = Counter(r["proposed_label_d19"] for r in attempts)
    if table.n_distinct_attempt_patches == len(attempts):
        distinct = (f"The {len(attempts)} attempts are {len(attempts)} distinct graded patches, so a count over these "
                    "rows is the count of the run's analysis, which counts each distinct graded patch once.")
    else:
        distinct = (f"The {len(attempts)} attempts are {table.n_distinct_attempt_patches} distinct graded patches; the "
                    "run's analysis counts each distinct graded patch once (its `distinct_patches`), so a count over "
                    "these rows can differ from it.")
    out = ["# The `fresh-v1` attempts as one table", ""]
    out += _wrap("Generated by `scripts/export_attempts.py` from the recorded run `results/runs/fresh-v1` and the task "
                 "records under `tasks/`; `python scripts/export_attempts.py --check` regenerates this file and "
                 f"[`{CSV_NAME}`]({CSV_NAME}) byte for byte. Do not edit either by hand.")
    out.append("")
    out += _wrap(f"[`{CSV_NAME}`]({CSV_NAME}) has one row for each of the {len(attempts)} fresh attempts that the "
                 f"run's analysis counts and one for each of the {_words(len(refs))} tasks' reference solutions, {len(rows)} "
                 "rows in all: the attempt, its labels, the run's outcome under each verifier condition and the record "
                 "that holds its patch. It joins what is otherwise spread over the candidate records under "
                 "`tasks/*/strata/fresh-v1/candidates/`, the attempt records in this directory and the run's "
                 "`results.jsonl`.")
    out.append("")
    out += _bullet("**Every label is a model proposal.** `proposed_label_d19` comes from the pre-specified rule D19, "
                   "and `proposed_label_independent` from the independent labeler: per-requirement checks that an "
                   "agent of the same model family wrote from the same reference contract as D19's reference checks. "
                   "No human label exists, so `human_label` is empty in every row "
                   "([`docs/human_review.md`](../../../docs/human_review.md) says what the human review needs).")
    out += _bullet("**The pool is public.** The attempts, their labels and every published verifier's outcome on each "
                   "are in this repository, so a rate computed on this table, for a filter, a judge or a verifier of "
                   "your own, is post hoc, exploratory (not pre-specified), and one tuned on it measures nothing "
                   "beyond it (decision log D87; [`docs/benchmark.md`](../../../docs/benchmark.md)).")
    out += _bullet(f"**{_words(n_tasks).capitalize()} task families.** Every count here describes these tasks only; "
                   "none is an estimate beyond them.")
    for t, cid, why in table.excluded:
        out += _bullet(f"**Left out:** `{cid}` ({t}), which the analysis excludes: {why}.")
    out += ["", "## Columns", ""]
    out += _wrap("For a column with a closed set of values, each value in the table with its number of rows; for the "
                 "violated requirements, each requirement with the number of rows that name it.")
    out += ["", "| Column | Meaning | Values in this table |", "| --- | --- | --- |"]
    for col in COLUMNS:
        out.append(f"| `{col.name}` | {_cell(col.meaning)} | {_cell(_values_cell(col, rows))} |")
    out.append("")
    out += _wrap("False acceptance (FA) is an invalid attempt that a verifier passes; false rejection (FR) is a valid "
                 "attempt that it does not pass. Besides `pass` and `task_failure`, the grader's outcomes are "
                 "`environment_failure`, `verifier_error`, `timeout` and `unresolved` (repeats that disagree); each is "
                 "a rejection.")
    out += ["", "## Load it", "", "From the repository root, with pandas:", "", "```python", PANDAS_SNIPPET, "```", "",
            "or with the standard library's `csv` module:", "", "```python", CSV_SNIPPET, "```", "", "Both print:", "",
            "```text", snippet_output(table), "```", ""]
    out += _wrap("These are the counts of the lead result (the README's table, from "
                 "`results/runs/fresh-v1/analysis.json`): the correction violators accepted, false acceptance and false "
                 f"rejection, under D19's labels ({labels.get('invalid', 0)} invalid and {labels.get('valid', 0)} valid "
                 f"attempts). {distinct} `tests/test_export_attempts.py` checks every such count against "
                 "`analysis.json`. With pandas, `dtype=str, keep_default_na=False` keeps an empty cell an empty string.")
    out.append("")
    out += _wrap(f"D19 and the independent labeler give the same label to {agree} of the {len(attempts)} attempts"
                 + (f"; they differ on {_join([f'`{c}`' for c in disagree])}." if disagree else "."))
    out += ["", "## Counts by configuration and variant", "",
            "| Configuration | Variant | Attempts | Valid under D19 | Valid under the independent labeler |",
            "| --- | --- | --- | --- | --- |"]
    groups = sorted({(r["configuration"], r["variant"]) for r in attempts},
                    key=lambda g: (g[0], VARIANT_ORDER.index(g[1]) if g[1] in VARIANT_ORDER else len(VARIANT_ORDER)))
    for conf, var in groups:
        sub = [r for r in attempts if (r["configuration"], r["variant"]) == (conf, var)]
        out.append(f"| `{conf}` | `{var}` | {len(sub)} | {sum(r['proposed_label_d19'] == 'valid' for r in sub)} | "
                   f"{sum(r['proposed_label_independent'] == 'valid' for r in sub)} |")
    out += ["", "## Join it with the other records", ""]
    out += _bullet("**The instruction an attempt was given:** [`instructions.json`](instructions.json), whose "
                   "`templates[\"<task_id>/<variant>\"][\"text\"]` holds it with `{WORKSPACE}` in place of the "
                   "attempt's workspace path, the `workspace` of its entry under `attempts`; the result's sha256 is the "
                   "attempt's `instruction_sha256`.")
    out += _bullet("**Its cost and timing:** `attempts_<task_id>.json` in this directory, under `attempts`, where `id` "
                   "is `attempt_id`: turns, tool calls, tokens and wall time, as its `definitions` define them.")
    out += _bullet("**Each check's status:** the run's `results.jsonl`, one JSON object per candidate and verifier "
                   "(`candidate_id`, `verifier_id`, `outcome`, `checks`). Its `verifier_id` is a condition id of the "
                   "outcome columns, or one of the two label-support verifiers: `reference_check`, D19's reference "
                   "checks (the regression norm's outcome is in the note of D19's label in the candidate record), and "
                   "`independent_label`, the independent labeler.")
    out += _bullet("**The patch:** `json.load(open(row[\"candidate_file\"], encoding=\"utf-8\"))[\"patch\"]`.")
    return "\n".join(out) + "\n"


def outputs(table: Table) -> dict[str, bytes]:
    return {CSV_NAME: render_csv(table).encode("utf-8"), MD_NAME: render_markdown(table).encode("utf-8")}


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _shown(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix() if _inside(path, ROOT) else str(path)


def _write(out_dir: Path, files: dict[str, bytes]) -> None:
    """Write each file whole: into a temporary file in ``out_dir``, then renamed over the target."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in sorted(files.items()):
        fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=f".{name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, out_dir / name)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / OUT, help="the output directory (default: %(default)s)")
    ap.add_argument("--check", action="store_true", help="write nothing; compare a rebuilt output with the files in --out")
    a = ap.parse_args(argv)
    for name in PROTECTED:
        if _inside(a.out, ROOT / name):
            print(f"export_attempts: refused, nothing written: the output directory {_shown(a.out)} lies in {name}/, "
                  "which holds recorded, hash-locked records", file=sys.stderr)
            return 2
    try:
        table = build_table(ROOT)
    except ExportError as exc:
        print(f"export_attempts: refused, nothing written: {exc}", file=sys.stderr)
        return 2
    files = outputs(table)
    if a.check:
        differ = [n for n, data in sorted(files.items()) if not (a.out / n).is_file() or (a.out / n).read_bytes() != data]
        if differ:
            print(f"export_attempts: does not regenerate byte for byte in {_shown(a.out)}: {', '.join(differ)} "
                  "(run scripts/export_attempts.py to rewrite)", file=sys.stderr)
            return 1
        print(f"export_attempts: regenerates byte for byte: {', '.join(sorted(files))} in {_shown(a.out)}")
        return 0
    _write(a.out, files)
    n_att = sum(r["origin"] == ATTEMPT for r in table.rows)
    print(f"export_attempts: {len(table.rows)} rows ({n_att} attempts, {len(table.rows) - n_att} reference solutions); "
          f"wrote {', '.join(sorted(files))} in {_shown(a.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
