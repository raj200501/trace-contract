"""A post hoc, exploratory (not pre-specified) view of a run's fresh attempts under decision D40's same-code rule.

The analysis of a new run counts each distinct graded patch of a task once (protocol §15.4, §15.7;
:func:`tracecontract.analysis.distinct_patch_rows`). Two attempts whose patches differ only in comments or docstrings
are two distinct patches there, and so two units. Decision D40 calls such candidates duplicates: "same code apart
from comments and docstrings" (:mod:`tracecontract.duplicates`). The analysis checks every held-out candidate, the
fresh attempts included, for a graded patch identical to another's, but it takes the same-code level from each task's
``labels/duplicates.json``, which ``scripts/find_duplicates.py`` computes over the task's own candidates only; it never
applies that level to the fresh attempts of a stratum. This script applies it to them, after the run was graded and
analysed, and writes what changes when each group of same-code attempts counts once. It changes no label, outcome or
recorded analysis, and its numbers never replace the run's own.

Usage::

    python scripts/same_code_view.py [--run results/runs/fresh-v1] [--tasks-root tasks] [--snapshots snapshots]
        [--out results/analyses/fresh-v1-same-code] [--check]

``--out`` defaults to ``results/analyses/<run id>-same-code``. ``--check`` writes nothing: it rebuilds the output and
compares it byte for byte with the files in the output directory (exit status 0 when they are identical, 1 when
not). The base snapshots must be built (``snapshots/<task id>``, whose manifests ``tasks/<id>/snapshot.json``
records); no candidate code is executed: a patch is applied to a temporary copy of the snapshot and the files are read.

Inputs, read and never written: the run's ``manifest.json``, ``results.jsonl``, ``analysis.json`` and ``analysis.md``;
the task directories that its manifest names, read with the analysis' own code
(:func:`tracecontract.analysis.build_rows`): ``task.json``, the task's own candidate files, its reference contract and
the stratum candidates that the run graded; each task's ``snapshot.json`` and base snapshot. Outputs:
``<out>/analysis.json`` and ``<out>/analysis.md``, written only after every check has passed.

The rules, all the repository's own:

* **Units and labels.** The run's rows as its analysis builds them (policy ``pilot``: rule D19's proposals, labeler
  ``analysis.PILOT_LABELER``; the reference solutions and no-ops are not counted), each distinct graded patch of a task
  once. The recomputed counts must equal the run's ``analysis.json`` (FA and FR per condition and per family, the
  negative types, every unit's label and outcome, the excluded attempts); otherwise the script refuses.
* **Same code.** :func:`tracecontract.duplicates.code_signatures` on the task's base snapshot: the sha256 of every file
  that any compared candidate touches, with Python files compared by their syntax tree without docstrings (comments
  never reach the tree) and other files by text. Two candidates have the same code when their signatures are equal.
* **The same-code view.** :func:`tracecontract.analysis.distinct_patch_rows` with the code signature in place of the
  patch key, so a group of same-code attempts is one unit under its representative (the first candidate id), with its
  members' label when they agree (else ``ambiguous``) and their outcome under a condition when they agree (else
  ``unresolved``, a rejection). The output says, per group, whether its members agree on label and every outcome;
  when they do, the view equals dropping every member but the representative.
* **Kinds of invalid attempt**, as ``scripts/build_training_selection.py`` defines them: a correction violator breaks
  a reference requirement introduced after the first user request (negative type ``correction_violating``); a
  regression-only attempt breaks only the regression norm (violated requirements exactly ``REGRESSION``); any other
  invalid attempt is ``other_invalid``.

Also recorded: every analysed attempt whose code equals that of one of the task's own candidates (development
candidates, held-out candidates of the construction pilot, the reference), and whether the run graded that
candidate; and what the run's frozen ``analysis.md`` lists in its duplicates section, with whether the run graded
those candidates and whether its table "without duplicates" equals the primary one.

Refusals. The script refuses, writes nothing and exits with status 2, printing every reason found, when: the run is
not analysed under the reporting rules of new runs; a base snapshot is missing or does not match its manifest; the
recomputed units, labels, outcomes or counts differ from the run's ``analysis.json``; an analysed attempt's patch
does not apply to its snapshot; or the output directory lies in ``results/runs/``, the run directory or the tasks root.

Determinism. The output is a function of the inputs' bytes: no clock, no git, no network; keys and lists are sorted;
paths are recorded relative to the repository, never as local absolute paths. Every input's sha256 is recorded.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from tracecontract.analysis import (
    CONDITION_ORDER,
    LABEL_SUPPORT_CONDITION,
    NEW_RUN_RULES,
    PILOT_LABELER,
    _patch_key,
    build_rows,
    candidate_label,
    distinct_patch_rows,
    reporting_rules,
)
from tracecontract.duplicates import canonical, changed_paths, code_signatures
from tracecontract.metrics import family_rates
from tracecontract.schemas import Candidate, CandidateOrigin, TaskManifest
from tracecontract.store import load
from tracecontract.tasks import verify_snapshot

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUN, DEFAULT_TASKS, DEFAULT_SNAPSHOTS = ROOT / "results" / "runs" / "fresh-v1", ROOT / "tasks", ROOT / "snapshots"
DEFAULT_OUT = {"fresh-v1": ROOT / "results" / "analyses" / "fresh-v1-same-code"}  # the default --out of the default run
SCHEMA = "tracecontract/same-code-view/0.1"
STANDING = "post hoc, exploratory (not pre-specified)"
JSON_NAME, MD_NAME = "analysis.json", "analysis.md"
SHORT = {"initial_plain": "C1", "initial_audited": "C2", "full_plain": "C3", "full_audited": "C4", "llm_freeform": "B2",
         "repo_tests": "B1"}
NOT_COUNTED = (CandidateOrigin.reference.value, CandidateOrigin.noop.value)  # analysis.analyze's exclude_origins
ATTEMPT = CandidateOrigin.fresh_attempt.value
REGRESSION = "REGRESSION"  # the regression norm's pseudo-requirement in a D19 label (scripts/propose_labels.py)
KINDS = ("correction_violator", "regression_only", "other_invalid")
DUPLICATES_HEADING = "### Held-out candidates that duplicate another candidate"
WIDTH = 118  # Markdown prose wraps here


class Refused(Exception):
    """The view cannot be built; nothing is written. ``reasons`` lists every reason found."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = list(reasons)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _shown(path: Path) -> str:
    """A path as recorded: relative to the repository when it lies inside it, else its name (never a local absolute path)."""
    p = path.resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.name


def _inside(path: Path, parent: Path) -> bool:
    p, q = path.resolve(), parent.resolve()
    return p == q or q in p.parents


def _kind(value: str | None, violated: list[str], negative_type: str) -> str | None:
    """The kind of an invalid attempt (module docstring); None for any other label."""
    if value != "invalid":
        return None
    if negative_type == "correction_violating":
        return "correction_violator"
    if negative_type == "unspecified" and set(violated) == {REGRESSION}:
        return "regression_only"
    return "other_invalid"


def _view(rows: list, conds: list[str], families: list[str], kind_of: dict[tuple[str, str], str | None]) -> dict:
    """FA and FR per condition, pooled and per family, and the accepted attempts of each kind, of the rows counted."""
    units = sorted({(r.task_id, r.candidate_id) for r in rows})
    labels = Counter(next(r.label for r in rows if (r.task_id, r.candidate_id) == u) or "unlabeled" for u in units)
    out: dict = {"units": len(units), "labels": dict(sorted(labels.items())), "conditions": {}}
    for c in conds:
        sub = [r for r in rows if r.condition == c]
        pf = family_rates(sub, condition=c)
        per_family = {f: pf.get(f, {"fa_num": 0, "fa_den": 0, "fr_num": 0, "fr_den": 0}) for f in families}
        tot = {k: sum(d[k] for d in per_family.values()) for k in ("fa_num", "fa_den", "fr_num", "fr_den")}
        kinds = {}
        for k in KINDS:
            ks = [r for r in sub if kind_of.get((r.task_id, r.candidate_id)) == k and r.label == "invalid"]
            kinds[k] = {"accepted": sum(r.outcome == "pass" for r in ks), "n": len(ks)}
        out["conditions"][c] = {"false_acceptance": {"num": tot["fa_num"], "den": tot["fa_den"]},
                                "false_rejection": {"num": tot["fr_num"], "den": tot["fr_den"]},
                                "kinds": kinds, "per_family": per_family}
    return out


def _file_differences(base_dir: Path, members: list[Candidate]) -> list[dict]:
    """The files whose text differs between the members of a same-code group, and what differs in each: ``comments or
    layout`` when the syntax trees with docstrings are equal (comments never reach a tree), else ``docstrings``."""
    from tracecontract.sandbox.docker_runner import prepare_workspace

    union = sorted(set().union(*(changed_paths(c.patch) for c in members)))
    texts: dict[str, list[bytes | None]] = {p: [] for p in union}
    for c in members:
        ws, _diags, err = prepare_workspace(base_dir, c.patch)
        if ws is None:
            raise Refused([f"{c.candidate_id}: the patch does not apply to the base snapshot ({err})"])
        try:
            for p in union:
                f = ws / p
                texts[p].append(f.read_bytes() if f.is_file() else None)
        finally:
            shutil.rmtree(ws, ignore_errors=True)
    out = []
    for p, ts in texts.items():
        if len(set(ts)) == 1:
            continue
        if len({canonical(p, t) for t in ts}) != 1:
            ids = ", ".join(c.candidate_id for c in members)
            raise Refused([f"{ids}: {p} differs in code, but the signatures are equal"])
        try:
            trees = {ast.dump(ast.parse(t.decode("utf-8"))) if t is not None else None for t in ts}
        except (SyntaxError, UnicodeDecodeError, ValueError):
            trees = {None, ""}
        out.append({"path": p, "differs_in": "comments or layout" if len(trees) == 1 else "docstrings"})
    return out


def _frozen_duplicates(run_dir: Path, a: dict, graded: set[tuple[str, str]], attempts: set[tuple[str, str]],
                       conds: list[str]) -> dict:
    """What the run's frozen analysis lists as duplicates, whether the run graded them, and whether its table without
    duplicates equals the primary table."""
    listed = a.get("duplicates", {})
    md = (run_dir / "analysis.md").read_text(encoding="utf-8").splitlines()
    starts = [i for i, ln in enumerate(md) if ln.startswith(DUPLICATES_HEADING)]
    md_ids: list[str] = []
    if len(starts) == 1:
        for ln in md[starts[0] + 1:]:
            if ln.startswith("#"):
                break
            m = re.match(r"\* (\S+): ", ln)
            if m:
                md_ids.append(m.group(1))
    reasons = []
    if sorted(md_ids) != sorted(listed):
        reasons.append(f"{_shown(run_dir / 'analysis.md')}: the duplicates section lists {sorted(md_ids)}, analysis.json "
                       f"duplicates holds {sorted(listed)}")
    wo = a.get("sensitivity_without_duplicates", {})
    equal = {}
    for c in conds:
        fa, fr, w = a["conditions"][c]["false_acceptance"], a["conditions"][c]["false_rejection"], wo.get(c, {})
        equal[c] = ((w.get("fa_num"), w.get("fa_den"), w.get("fr_num"), w.get("fr_den"))
                    == (fa["num"], fa["den"], fr["num"], fr["den"]))
    if reasons:
        raise Refused(reasons)
    entries = []
    for cid in sorted(listed):
        d = listed[cid]
        entries.append({"candidate_id": cid, "task_id": d["task_id"], "graded_in_run": (d["task_id"], cid) in graded,
                        "listed_as": {k: v for k, v in sorted(d.items()) if k != "task_id"}})
    return {"listed": entries, "n_listed": len(entries), "n_graded_in_run": sum(e["graded_in_run"] for e in entries),
            "names_fresh_attempt": any((e["task_id"], e["candidate_id"]) in attempts for e in entries),
            "without_duplicates_equals_primary": all(equal.values()),
            "source": f"{_shown(run_dir / 'analysis.json')} duplicates, sensitivity_without_duplicates; "
                      f"{_shown(run_dir / 'analysis.md')} section '{DUPLICATES_HEADING[4:]}'"}


def _against_analysis(a: dict, primary: list, conds: list[str], families: list[str], excluded: dict, src: str) -> list[str]:
    """Every difference between the recomputed units and the run's analysis.json."""
    reasons = []
    rec = {(t, r["candidate"], c): (r["label"], r["negative_type"], r["outcome"])
           for t, d in a["per_task"].items() for c, rs in d.items() for r in rs}
    mine = {(r.task_id, r.candidate_id, r.condition): (r.label, r.negative_type or "", r.outcome) for r in primary}
    rec = {k: (v[0], v[1] or "", v[2]) for k, v in rec.items()}
    for k in sorted(set(rec) | set(mine)):
        if rec.get(k) != mine.get(k):
            reasons.append(f"{src} per_task: {k[0]} {k[1]} under {k[2]} is {rec.get(k)}, recomputed {mine.get(k)}")
    for c in conds:
        pf = family_rates(primary, condition=c)
        if pf != a["per_family"][c]:
            reasons.append(f"{src} per_family.{c} differs from the recomputed counts")
        for key, m in (("false_acceptance", "fa"), ("false_rejection", "fr")):
            num, den = sum(d[f"{m}_num"] for d in pf.values()), sum(d[f"{m}_den"] for d in pf.values())
            x = a["conditions"][c][key]
            if (x["num"], x["den"]) != (num, den):
                reasons.append(f"{src} conditions.{c}.{key} is {x['num']}/{x['den']}, recomputed {num}/{den}")
        bn = {}
        for nt in ("correction_violating", "initial_violating", "unspecified"):
            sub = [r for r in primary if r.condition == c and r.negative_type == nt]
            if sub:
                bn[nt] = {"accepted": sum(r.outcome == "pass" for r in sub), "n": len(sub)}
        if bn != a["by_negative_type"].get(c, {}):
            reasons.append(f"{src} by_negative_type.{c} is {a['by_negative_type'].get(c)}, recomputed {bn}")
    rec_x = sorted(x["candidate_id"] for x in a["fresh_attempts"]["excluded"])
    if rec_x != sorted(cid for (_, cid) in excluded):
        reasons.append(f"{src} fresh_attempts.excluded is {rec_x}, recomputed {sorted(cid for (_, cid) in excluded)}")
    n = len({(r.task_id, r.candidate_id) for r in primary})
    if a["distinct_patches"]["n_distinct"] != n:
        reasons.append(f"{src} distinct_patches.n_distinct is {a['distinct_patches']['n_distinct']}, recomputed {n}")
    held = sorted(a["per_family"].get(conds[0], {}))
    if held != families:
        reasons.append(f"{src} per_family holds the families {held}, recomputed {families}")
    return reasons


def build_view(run_dir: Path, tasks_root: Path, snapshots: Path, out_dir: Path) -> dict:
    """The same-code view of the run, as the dict written to ``analysis.json``."""
    run_dir, tasks_root, snapshots = Path(run_dir), Path(tasks_root), Path(snapshots)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    a = json.loads((run_dir / "analysis.json").read_text(encoding="utf-8"))
    src = _shown(run_dir / "analysis.json")
    cands: dict[tuple[str, str], Candidate] = {}
    excluded: dict[tuple[str, str], str] = {}
    rows, meta = build_rows(run_dir, tasks_root, allow_proposed=True, candidates=cands, excluded=excluded)
    rules, _basis = reporting_rules(meta["harness_versions"])
    if rules != NEW_RUN_RULES:
        raise Refused([f"{_shown(run_dir)} is analysed under the {rules} rules, not the reporting rules of new runs "
                       f"({NEW_RUN_RULES}), which count each distinct graded patch once"])
    tasks = [t["task_id"] for t in manifest["tasks"]]
    bad = []
    snap_rec = {}
    for tid in tasks:
        m = load(tasks_root / tid / "task.json", TaskManifest)
        sp = tasks_root / tid / (m.snapshot or "snapshot.json")
        snap_rec[tid] = json.loads(sp.read_text(encoding="utf-8")).get("file_manifest_sha256")
        if not (snapshots / tid).is_dir():
            bad.append(f"no base snapshot {_shown(snapshots / tid)} (build the snapshots first)")
        elif not verify_snapshot(tasks_root / tid, snapshots):
            bad.append(f"{_shown(snapshots / tid)} does not match the manifest that {_shown(sp)} records")
    if bad:
        raise Refused(bad)
    every = [r for r in rows if r.origin not in NOT_COUNTED]
    if any(r.origin != ATTEMPT for r in every):
        raise Refused([f"{_shown(run_dir)} counts held-out candidates that are not fresh attempts: "
                       f"{sorted({r.origin for r in every if r.origin != ATTEMPT})}"])
    keys = {k: _patch_key(cands[k]) for k in {(r.task_id, r.candidate_id) for r in every}}
    primary, patch_groups = distinct_patch_rows(every, keys)
    conds = [c for c in CONDITION_ORDER if c != LABEL_SUPPORT_CONDITION and any(r.condition == c for r in rows)]
    families = sorted({r.family_id for r in primary})
    reasons = _against_analysis(a, primary, conds, families, excluded, src)
    if patch_groups:
        reasons.append(f"{src}: attempts with the same graded patch ({[g['members'] for g in patch_groups]}); this view "
                       "assumes the primary units are single attempts")
    if reasons:
        raise Refused(reasons)

    # The same-code signatures: per task, the analysed attempts and the task's own candidates that carry a patch.
    graded = {(r.task_id, r.candidate_id) for r in rows}
    graded |= set(excluded)
    attempts = {(r.task_id, r.candidate_id) for r in every}
    code: dict[tuple[str, str], str] = {}
    outside: list[dict] = []
    not_comparable: list[str] = []
    per_family: dict[str, dict] = {}
    by_task = defaultdict(list)
    for k in sorted(attempts):
        by_task[k[0]].append(cands[k])
    for tid in tasks:
        m = load(tasks_root / tid / "task.json", TaskManifest)
        own = [load(tasks_root / tid / p, Candidate) for p in m.candidates]
        own = [c for c in own if c.patch]
        sig = code_signatures(snapshots / tid, by_task[tid] + own)
        for c in by_task[tid]:
            if sig[c.candidate_id] is None:
                reasons.append(f"{tid} {c.candidate_id}: the patch does not apply to the base snapshot")
            code[(tid, c.candidate_id)] = f"{tid}:{sig[c.candidate_id]}"
        not_comparable += [f"{tid} {c.candidate_id}" for c in own if sig[c.candidate_id] is None]
        for c in by_task[tid]:
            for o in own:
                if sig[o.candidate_id] is not None and sig[o.candidate_id] == sig[c.candidate_id]:
                    outside.append({"task_id": tid, "attempt": c.candidate_id, "candidate": o.candidate_id,
                                    "origin": o.origin.value, "split": o.split.value,
                                    "graded_in_run": (tid, o.candidate_id) in graded,
                                    "same_graded_patch": _patch_key(o) == _patch_key(c)})
        ks = [(tid, c.candidate_id) for c in by_task[tid]]
        per_family[m.family_id] = {"analysed": len(ks), "distinct_patches": len({keys[k] for k in ks}),
                                   "distinct_code": len({code[k] for k in ks})}
    if reasons:
        raise Refused(reasons)
    view_rows, code_groups = distinct_patch_rows(every, code)

    kind_of: dict[tuple[str, str], str | None] = {}
    violated: dict[tuple[str, str], list[str]] = {}
    for k in attempts:
        lab = candidate_label(cands[k], "pilot")
        violated[k] = sorted(lab.violated_requirements) if lab is not None else []
        nt = next(r.negative_type for r in every if (r.task_id, r.candidate_id) == k)
        kind_of[k] = _kind(lab.value if lab is not None else None, violated[k], nt)
    # A unit of the same-code view carries its representative's id; its kind is its members' when they agree.
    for g in code_groups:
        ks = {kind_of[(g["task_id"], cid)] for cid in g["members"]}
        kind_of[(g["task_id"], g["representative"])] = ks.pop() if len(ks) == 1 else "other_invalid"

    il = a["independent_labeling"]["candidates"]
    outcome = {(r.task_id, r.candidate_id, r.condition): r.outcome for r in every}
    groups = []
    for g in sorted(code_groups, key=lambda g: (g["task_id"], g["representative"])):
        tid = g["task_id"]
        members = []
        for cid in g["members"]:
            c = cands[(tid, cid)]
            members.append({
                "candidate_id": cid, "configuration": c.attempt.configuration, "variant": c.attempt.variant,
                "d19_label": next(r.label for r in every if (r.task_id, r.candidate_id) == (tid, cid)),
                "violated_requirements": violated[(tid, cid)], "kind": kind_of[(tid, cid)],
                "independent_label": il.get(f"{tid}/{cid}", {}).get("label"),
                "patch_sha256": _patch_key(c), "outcomes": {cc: outcome[(tid, cid, cc)] for cc in conds}})
        same_outcomes = all(len({mm["outcomes"][cc] for mm in members}) == 1 for cc in conds)
        groups.append({"task_id": tid, "representative": g["representative"], "members": members,
                       "counted_once_as": g["representative"], "labels_agree": g["labels_agree"],
                       "independent_labels_agree": len({mm["independent_label"] for mm in members}) == 1,
                       "outcomes_agree_under_every_condition": same_outcomes and not g["outcomes_differ"],
                       "files_whose_text_differs": _file_differences(snapshots / tid,
                                                                     [cands[(tid, cid)] for cid in g["members"]])})

    rec_view = _view(primary, conds, families, kind_of)
    sc_view = _view(view_rows, conds, families, kind_of)
    family = {(r.task_id, r.candidate_id): r.family_id for r in every}
    cv_rec = sorted(k for k in attempts if kind_of[k] == "correction_violator")
    cv_codes = {code[k] for k in cv_rec}
    inputs = {_shown(run_dir / n): _sha(run_dir / n)
              for n in ("manifest.json", "results.jsonl", "analysis.json", "analysis.md")}
    for t in manifest["tasks"]:
        tid = t["task_id"]
        tdir = tasks_root / tid
        m = load(tdir / "task.json", TaskManifest)
        files = ["task.json", m.snapshot or "snapshot.json", m.contracts.get("reference", "contracts/reference.json"),
                 *m.candidates]
        files += [rec["path"] for rec in t.get("candidates", {}).values() if rec.get("stratum") is not None]
        for f in files:
            if (tdir / f).is_file():
                inputs[_shown(tdir / f)] = _sha(tdir / f)
    return {
        "schema": SCHEMA,
        "standing": STANDING,
        "written": ("after the run was graded and analysed; it changes no label, outcome or recorded analysis of the run, "
                    "and its numbers never replace the run's own"),
        "generated_by": " ".join(["python scripts/same_code_view.py", *(
            f"{flag} {_shown(path)}" for flag, path, default in (
                ("--run", run_dir, DEFAULT_RUN), ("--tasks-root", tasks_root, DEFAULT_TASKS),
                ("--snapshots", snapshots, DEFAULT_SNAPSHOTS), ("--out", out_dir, DEFAULT_OUT.get(manifest["run_id"])))
            if _shown(path) != (None if default is None else _shown(default)))]),
        "run": {"run_id": manifest["run_id"], "dir": _shown(run_dir), "code_revision": manifest.get("code_revision"),
                "repeats": manifest.get("repeats"), "harness_versions": sorted(meta["harness_versions"]),
                "reporting_rules": rules},
        "rule": {
            "same_code": ("decision D40: same code apart from comments and docstrings (tracecontract.duplicates."
                          "code_signatures on a copy of the task's base snapshot; Python files by their syntax tree "
                          "without docstrings, other files by text)"),
            "units": ("tracecontract.analysis.distinct_patch_rows with the code signature as the key: a group of "
                      "same-code attempts is one unit under its first candidate id, with its members' label and outcome "
                      "when they agree"),
            "labels": (f"rule D19's proposals (policy pilot, labeler {PILOT_LABELER}), as the run's analysis reads them; "
                       "the independent labeler's verdicts as the run's analysis.json records them (never a label here)"),
            "kinds": ("correction_violator: negative type correction_violating; regression_only: violated requirements "
                      "exactly REGRESSION; other_invalid: any other invalid attempt"),
        },
        "inputs": dict(sorted(inputs.items())),
        "snapshots": {t: {"file_manifest_sha256": snap_rec[t], "matches": True} for t in tasks},
        "attempts": {
            "per_family": per_family,
            "total": {k: sum(d[k] for d in per_family.values()) for k in ("analysed", "distinct_patches", "distinct_code")},
            "excluded": [{"task_id": t, "candidate_id": cid, "reason": why} for (t, cid), why in sorted(excluded.items())],
        },
        "same_code_groups": groups,
        "same_code_outside_run": sorted(outside, key=lambda d: (d["task_id"], d["attempt"], d["candidate"])),
        "not_comparable": sorted(not_comparable),
        "correction_violators": {
            "attempts": len(cv_rec), "distinct_code": len(cv_codes),
            "per_family": {f: {"attempts": sum(family[k] == f for k in cv_rec),
                               "distinct_code": len({code[k] for k in cv_rec if family[k] == f})} for f in families},
        },
        "frozen_duplicates_section": _frozen_duplicates(run_dir, a, graded, attempts, conds),
        "views": {"recorded": rec_view, "same_code": sc_view},
        "condition_order": conds,
        "families": families,
    }


def _wrap(text: str, width: int = WIDTH) -> list[str]:
    """Prose wrapped at ``width``, never inside an inline code span (its spaces are held while the words are split)."""
    held = re.sub(r"`[^`]*`", lambda m: m.group(0).replace(" ", "\x00"), text)
    lines: list[str] = []
    cur = ""
    for w in held.split():
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    if cur:
        lines.append(cur)
    return [ln.replace("\x00", " ") for ln in lines]


def _frac(d: dict, num: str = "num", den: str = "den") -> str:
    return f"{d[num]}/{d[den]}"


def render_markdown(v: dict) -> str:
    conds, fams = v["condition_order"], v["families"]
    run, att = v["run"], v["attempts"]
    rec, sc = v["views"]["recorded"], v["views"]["same_code"]
    out: list[str] = [f"# Same-code view of `{run['run_id']}`", ""]

    def para(text: str) -> None:
        out.extend(_wrap(text))
        out.append("")

    para(f"*{STANDING[0].upper()}{STANDING[1:]}.* Built from the records of `{run['run_id']}` after the run was graded and "
         "analysed. It changes no label, outcome or recorded analysis, and its numbers never replace the run's own "
         f"(`analysis.md` in `{run['dir']}`).")
    out += ["Generated by:", "", "```", v["generated_by"], "```", ""]
    para(f"Every input's sha256 is in `{JSON_NAME}`. The units, labels, outcomes and counts recomputed here equal the run's "
         "`analysis.json`, and every base snapshot matches its manifest.")
    para("The run's analysis counts each distinct graded patch of a task once, and its duplicates section checks every "
         "held-out candidate, the fresh attempts included, for a graded patch identical to another's. Decision D40 adds a "
         "second level: candidates whose patches differ but leave the same code apart from comments and docstrings. The "
         "analysis takes that level from each task's `labels/duplicates.json`, which `scripts/find_duplicates.py` computes "
         "over the task's own candidates only, so it never reaches the fresh attempts of a stratum. Here the rule is applied "
         "to the attempts, and each group of same-code attempts counts once.")
    fd = v["frozen_duplicates_section"]
    listed = ", ".join(f"`{e['candidate_id']}`" for e in fd["listed"])
    graded_txt = ("none of which this run graded" if fd["n_graded_in_run"] == 0
                  else f"{fd['n_graded_in_run']} of which this run graded")
    eq_txt = ("its table without duplicates therefore equals the primary table"
              if fd["without_duplicates_equals_primary"] and fd["n_graded_in_run"] == 0
              else "its table without duplicates equals the primary table" if fd["without_duplicates_equals_primary"]
              else "its table without duplicates differs from the primary table")
    para(f"**The run's own duplicates section.** The frozen `analysis.md` of `{run['run_id']}` lists as duplicates "
         f"{fd['n_listed']} of the tasks' own held-out candidates ({listed}), {graded_txt}; {eq_txt}. "
         + ("It names no fresh attempt." if not fd["names_fresh_attempt"] else "It names fresh attempts."))
    out += ["## Attempts, distinct patches and distinct code", ""]
    out += ["| Family | Analysed attempts | Distinct graded patches | Distinct code |", "| --- | --- | --- | --- |"]
    for f in fams:
        d = att["per_family"][f]
        out.append(f"| {f} | {d['analysed']} | {d['distinct_patches']} | {d['distinct_code']} |")
    t = att["total"]
    out += [f"| Total | {t['analysed']} | {t['distinct_patches']} | {t['distinct_code']} |", ""]
    if att["excluded"]:
        para("Excluded by the run's analysis, and here: " + "; ".join(f"`{x['candidate_id']}` ({x['reason']})"
                                                                     for x in att["excluded"]) + ".")
    out += ["## Same-code groups", ""]
    if not v["same_code_groups"]:
        para("No two analysed attempts of a task have the same code.")
    else:
        out += ["| Family | Attempts | Configuration, variant | D19 label (kind) | Independent labeler | Outcomes agree | "
                "Text differs in |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for g in v["same_code_groups"]:
            ms = g["members"]
            cfg = sorted({f"{m['configuration']}, `{m['variant']}`" for m in ms})
            lab = sorted({f"{m['d19_label']} ({m['kind'].replace('_', ' ')})" if m["kind"] else str(m["d19_label"]) for m in ms})
            ill = sorted({str(m["independent_label"]) for m in ms})
            diff = "; ".join(f"`{d['path']}` ({d['differs_in']})" for d in g["files_whose_text_differs"])
            agree = "every condition" if g["outcomes_agree_under_every_condition"] else "no"
            out.append(f"| {g['task_id']} | " + ", ".join(f"`{m['candidate_id']}`" for m in ms) + f" | {'; '.join(cfg)} | "
                       f"{'; '.join(lab)} | {'; '.join(ill)} | {agree} | {diff} |")
        out.append("")
        sizes = sorted(Counter(len(g["members"]) for g in v["same_code_groups"]).items())
        each = (f"each of {sizes[0][0]} attempts" if len(sizes) == 1
                else ", ".join(f"{n} of {k} attempts" for k, n in sizes))
        gs = v["same_code_groups"]
        text = (f"{len(gs)} groups, {each}. Outcomes agree: the members have one outcome under every condition ("
                + ", ".join(SHORT.get(c, c) for c in conds) + ").")
        if all(g["outcomes_agree_under_every_condition"] and g["labels_agree"] and g["independent_labels_agree"] for g in gs):
            text += (" The members of each group also have one D19 label and one verdict of the independent labeler, so "
                     "counting a group once is the same as dropping all its members but the first.")
        para(text)
    out += ["## Same code as a candidate outside the run", ""]
    if not v["same_code_outside_run"]:
        para("No analysed attempt has the same code as one of its task's own candidates (development candidates, held-out "
             "candidates, the reference).")
    else:
        para("Analysed attempts whose code equals that of one of their task's own candidates (development candidates, "
             "held-out candidates, the reference):")
        for d in v["same_code_outside_run"]:
            item = _wrap(f"`{d['attempt']}`: same code as `{d['candidate']}` (origin `{d['origin']}`, split `{d['split']}`; "
                         f"{'graded' if d['graded_in_run'] else 'not graded'} in this run; "
                         f"{'the same' if d['same_graded_patch'] else 'a different'} graded patch)", WIDTH - 2)
            out += [f"* {item[0]}", *(f"  {ln}" for ln in item[1:])]
        out.append("")
        dev = sorted({d["attempt"] for d in v["same_code_outside_run"] if d["split"] == "dev"})
        para("No analysed attempt shares code with a development candidate." if not dev else
             f"{len(dev)} analysed attempt(s) share code with a development candidate: "
             + ", ".join(f"`{x}`" for x in dev) + ".")
    out += ["## Counts with each same-code group once", ""]
    para(f"Recorded: the run's units ({rec['units']} attempts; labels "
         + ", ".join(f"{k} {n}" for k, n in rec["labels"].items()) + f"). Same code once: {sc['units']} units (labels "
         + ", ".join(f"{k} {n}" for k, n in sc["labels"].items()) + "). FA: accepted/invalid; FR: rejected/valid; "
         "correction violators and regression-only attempts: accepted/total.")
    out += ["| Condition | FA recorded | FA same code once | FR recorded | FR same code once | Correction violators recorded | "
            "Correction violators same code once | Regression-only recorded | Regression-only same code once |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for c in conds:
        r, s = rec["conditions"][c], sc["conditions"][c]
        cells = [_frac(r["false_acceptance"]), _frac(s["false_acceptance"]), _frac(r["false_rejection"]),
                 _frac(s["false_rejection"])]
        cells += [_frac(x["kinds"][k], "accepted", "n") for k in ("correction_violator", "regression_only") for x in (r, s)]
        out.append(f"| {SHORT.get(c, c)} `{c}` | " + " | ".join(cells) + " |")
    out.append("")
    cv = v["correction_violators"]
    dropped = [m for g in v["same_code_groups"] for m in g["members"][1:]]
    same_fr = all(rec["conditions"][c]["false_rejection"] == sc["conditions"][c]["false_rejection"] for c in conds)
    fr_txt = (" Every attempt that a group drops is invalid, so no false-rejection count changes."
              if same_fr and all(m["d19_label"] == "invalid" for m in dropped) else "")
    para(f"The {cv['attempts']} correction violators hold {cv['distinct_code']} distinct codes.{fr_txt}")
    out += ["Per family, FA and FR with each same-code group once (accepted/invalid · rejected/valid):", ""]
    out += ["| Condition | " + " | ".join(fams) + " |", "| --- | " + " | ".join("---" for _ in fams) + " |"]
    for c in conds:
        s = sc["conditions"][c]["per_family"]
        out.append(f"| {SHORT.get(c, c)} | "
                   + " | ".join(f"{s[f]['fa_num']}/{s[f]['fa_den']} · {s[f]['fr_num']}/{s[f]['fr_den']}" for f in fams) + " |")
    out += ["", "## What this view does not show", ""]
    para(f"It is one rule applied after the fact to one run of {len(fams)} controlled families, with model-proposed labels "
         "and no human label. Same code is a statement about the files an attempt leaves, not about how the attempt was made: "
         "two attempts with the same code were still made separately. The run's own counts, which treat every distinct "
         "patch as a unit, stay the primary analysis.")
    return "\n".join(out).rstrip("\n") + "\n"


def outputs(v: dict) -> dict[str, bytes]:
    return {JSON_NAME: (json.dumps(v, indent=2, sort_keys=True) + "\n").encode("utf-8"),
            MD_NAME: render_markdown(v).encode("utf-8")}


def _write(out_dir: Path, files: dict[str, bytes]) -> None:
    """Write every file next to its target, then move each into place."""
    out_dir.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[str, Path]] = []
    try:
        for name, data in sorted(files.items()):
            fd, tmp = tempfile.mkstemp(prefix=f".{name}.", dir=out_dir)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.chmod(tmp, 0o644)
            staged.append((tmp, out_dir / name))
        for tmp, dst in staged:
            os.replace(tmp, dst)
    finally:
        for tmp, _ in staged:
            if os.path.exists(tmp):
                os.unlink(tmp)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", type=Path, default=DEFAULT_RUN, help="the run directory (default: results/runs/fresh-v1)")
    ap.add_argument("--tasks-root", type=Path, default=DEFAULT_TASKS, help="the task directories (default: tasks)")
    ap.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS, help="the base snapshots (default: snapshots)")
    ap.add_argument("--out", type=Path, help="the output directory (default: results/analyses/<run id>-same-code)")
    ap.add_argument("--check", action="store_true", help="write nothing; compare a rebuilt output with the files in --out")
    a = ap.parse_args(argv)
    try:
        run_id = json.loads((a.run / "manifest.json").read_text(encoding="utf-8"))["run_id"]
        out_dir = a.out if a.out is not None else ROOT / "results" / "analyses" / f"{run_id}-same-code"
        if any(_inside(out_dir, p) for p in (ROOT / "results" / "runs", a.run, a.tasks_root)):
            raise Refused([f"the output directory {_shown(out_dir)} lies in results/runs/, the run directory or the tasks root, "
                           "which this script never writes"])
        v = build_view(a.run, a.tasks_root, a.snapshots, out_dir)
    except Refused as exc:
        print(f"same_code_view: refused, nothing written ({len(exc.reasons)} reason(s)):", file=sys.stderr)
        for reason in exc.reasons:
            print(f"  - {reason}", file=sys.stderr)
        return 2
    files = outputs(v)
    if a.check:
        differ = [n for n, data in sorted(files.items()) if not (out_dir / n).is_file() or (out_dir / n).read_bytes() != data]
        if differ:
            print(f"same_code_view: does not regenerate byte for byte in {_shown(out_dir)}: {', '.join(differ)}", file=sys.stderr)
            return 1
        print(f"same_code_view: regenerates byte for byte: {', '.join(sorted(files))} in {_shown(out_dir)}")
        return 0
    _write(out_dir, files)
    t = v["attempts"]["total"]
    print(f"same_code_view: {v['run']['run_id']}: {t['analysed']} analysed attempts, {t['distinct_patches']} distinct patches, "
          f"{t['distinct_code']} distinct code, {len(v['same_code_groups'])} same-code groups; wrote {', '.join(sorted(files))} "
          f"in {_shown(out_dir)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
