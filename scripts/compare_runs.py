"""Pair-by-pair agreement between two evaluation runs (test-retest / harness reliability).

Usage: python scripts/compare_runs.py results/runs/<old> results/runs/<new>
Writes <new>/compare_<old>.json and .md. A pair is a (verifier, candidate) graded in
both runs. Agreement is reported on reward (pass vs non-pass) and on the exact outcome,
separately for pairs whose verifier is unchanged between the runs (same version, test
content hash and scored check list: the check-list hash when both run manifests record
it, otherwise the number of scored checks) and for pairs whose verifier changed (for
example B1 re-selection, decision log D31). Every discordant pair is listed with both
runs' diagnostics.

Natural runs (build plan WP-H; protocol §17.4): when either run is a natural PR-review run
(:func:`is_natural`), the comparison holds outcomes and rewards only. Its output names each
pair by its ids and gives both runs' outcome and reward: no diagnostics, check ids, harness
versions or times, since a natural run's diagnostics and check ids carry upstream code. A
published natural run (``scripts/publish_natural_run.py``) has no ``results.jsonl``; its
``results_public.jsonl`` is read instead, and its check counts stand for the number of checks.

The files are read and written as UTF-8, whatever the locale. A run directory that does not exist, a run without
``manifest.json`` or a results file, a file that is not UTF-8 or not JSON, a manifest task whose ``task_dir`` is not a
path, a results line that is not a result, and an output path that is a directory are each refused on one line that
names it, with nothing written (exit 1); an output path that cannot be written (a name too long for the file system,
for example) fails on one line too. A wrong command line is a usage error (exit 2). The comparison reads no
``analysis.json``.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
NATURAL_RUNS = REPO / "data" / "natural" / "runs"
NATURAL_TASKS = "data/natural/"
NATURAL_PREFIX = "natural-"  # a natural run's name (scripts/publish_natural_run.py RUN_PREFIX)


def results_file(run: Path) -> Path:
    """``results.jsonl``, or for a published natural run without one, ``results_public.jsonl``."""
    private, public = run / "results.jsonl", run / "results_public.jsonl"
    return public if not private.is_file() and public.is_file() else private


def _refused(why: str) -> SystemExit:
    return SystemExit(f"compare_runs refused, nothing written: {why}")


def _problem(exc: BaseException) -> str:
    return " ".join(str(exc).split()) or type(exc).__name__


def _text(path: Path, missing: str) -> str:
    """The UTF-8 text of ``path``; refused on one line when it is missing (``missing`` says what is), unreadable or not
    UTF-8."""
    if not path.is_file():
        raise _refused(missing if not path.exists() else f"{path} is not a file")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise _refused(f"{path} cannot be read: {_problem(exc)}") from None


def _result_problem(r: object) -> str | None:
    """Why a results line is not a result that the comparison can read; ``None`` if it is one."""
    if not isinstance(r, dict):
        return "not a JSON object"
    for key in ("task_id", "verifier_id", "candidate_id", "outcome"):
        if key not in r:
            return f"it has no {key}"
        if not isinstance(r[key], str):
            return f"its {key} is not a string"
    if "checks" in r and not isinstance(r["checks"], list):
        return "its checks are not a list"
    counts = r.get("check_counts")
    if counts is not None and not (isinstance(counts, dict)
                                   and all(isinstance(v, (int, float)) for v in counts.values())):
        return "its check_counts are not counts"
    diags = r.get("diagnostics")
    if diags is not None and not (isinstance(diags, list) and all(isinstance(x, str) for x in diags)):
        return "its diagnostics are not a list of strings"
    if r.get("wall_s") is not None and not isinstance(r["wall_s"], (int, float)):
        return "its wall_s is not a number"
    return None


def load(run: Path) -> dict[tuple[str, str], dict]:
    path = results_file(run)
    text = _text(path, f"the run directory {run} holds no results.jsonl (nor results_public.jsonl, the results of a "
                       "published natural run)")
    out = {}
    for n, line in enumerate(text.split("\n"), 1):  # JSON Lines: line feeds only
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError as exc:
            raise _refused(f"{path} line {n} is not JSON: {_problem(exc)}") from None
        problem = _result_problem(r)
        if problem:
            raise _refused(f"{path} line {n} is not a result: {problem}")
        out[(r["verifier_id"], r["candidate_id"])] = r
    return out


def verifiers(run: Path) -> dict[str, dict]:
    path = run / "manifest.json"
    try:
        m = json.loads(_text(path, f"the run directory {run} holds no manifest.json"))
    except ValueError as exc:
        raise _refused(f"{path} is not JSON: {_problem(exc)}") from None
    tasks = m.get("tasks") if isinstance(m, dict) else None
    if not isinstance(tasks, list):
        raise _refused(f"{path} is not a run manifest: it holds no list of tasks")
    for i, t in enumerate(tasks, 1):
        if not (isinstance(t, dict) and isinstance(t.get("task_id"), str) and isinstance(t.get("verifiers"), dict)
                and all(isinstance(v, dict) for v in t["verifiers"].values())):
            raise _refused(f"{path} is not a run manifest: task {i} is not an object with a task_id and verifiers")
        if t.get("task_dir") is not None and not isinstance(t["task_dir"], str):
            raise _refused(f"{path} is not a run manifest: the task_dir of task {i} is not a path")
    return {vid: v for t in tasks for vid, v in [(f"{t['task_id']}/{k}", v) for k, v in t["verifiers"].items()]}


def is_natural(run: Path) -> bool:
    """A natural run, whose diagnostics and check ids carry third-party code: it lies under ``data/natural/runs``; its
    name or its manifest's ``run_id`` starts with ``natural-`` (the prefix that ``scripts/publish_natural_run.py``
    requires and the ``.gitignore`` rules match); or a task of its manifest is a natural one: a candidate of origin
    ``natural_pre_review``, a ``task_dir`` under ``data/natural/``, or a natural population
    (:func:`tracecontract.natural_privacy.is_natural_population`: ``natural`` or ``natural:*``) in the ``task.json`` or
    ``session.json`` at its ``task_dir``, or, for a task graded from outside the repository (``task_dir`` null), at
    ``data/natural/tasks/<task id>``."""
    from tracecontract.natural_privacy import is_natural_population, task_population

    real = run.resolve()
    if real == NATURAL_RUNS.resolve() or NATURAL_RUNS.resolve() in real.parents or run.name.startswith(NATURAL_PREFIX):
        return True
    try:
        m = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(m, dict):
        return False
    if str(m.get("run_id") or "").startswith(NATURAL_PREFIX):
        return True
    for t in m.get("tasks") or []:
        if not isinstance(t, dict):
            continue
        cands = t.get("candidates") if isinstance(t.get("candidates"), dict) else {}
        if any(isinstance(c, dict) and c.get("origin") == "natural_pre_review" for c in cands.values()):
            return True
        td = t.get("task_dir") or ""
        if td.startswith(NATURAL_TASKS):
            return True
        tdir = REPO / td if td else REPO / NATURAL_TASKS / "tasks" / str(t.get("task_id") or "")
        if tdir.is_dir() and is_natural_population(task_population(tdir)):
            return True
    return False


def n_checks(r: dict[str, Any]) -> int:
    """The number of checks of a result line: its checks, or a public line's check counts."""
    if "checks" in r:
        return len(r["checks"])
    return sum((r.get("check_counts") or {}).values())


def main(old_dir: str, new_dir: str) -> None:
    old_p, new_p = Path(old_dir), Path(new_dir)
    for run in (old_p, new_p):
        try:
            is_dir, exists = run.is_dir(), run.exists()
        except OSError as exc:  # e.g. a name too long for the file system
            raise _refused(f"the run directory {run} cannot be read: {_problem(exc)}") from None
        if not is_dir:
            raise _refused(f"the run directory {run} {'is not a directory' if exists else 'does not exist'}")
    old, new = load(old_p), load(new_p)
    vo, vn = verifiers(old_p), verifiers(new_p)
    natural = is_natural(old_p) or is_natural(new_p)
    common = sorted(set(old) & set(new))
    reward_disc, outcome_disc = [], []
    changed_verifier = []
    criteria: Counter = Counter()
    for k in common:
        a, b = old[k], new[k]
        key = f"{a['task_id']}/{k[0]}"
        oa, ob = vo.get(key, {}), vn.get(key, {})
        if oa.get("checks_sha256") and ob.get("checks_sha256"):
            criteria["check-list hash"] += 1
            same_checks = oa["checks_sha256"] == ob["checks_sha256"]
        else:
            criteria["number of checks"] += 1
            same_checks = n_checks(a) == n_checks(b)
        same = oa.get("version") == ob.get("version") and oa.get("content_sha256") == ob.get("content_sha256") and same_checks
        if not same:
            changed_verifier.append({"verifier_id": k[0], "candidate_id": k[1], "old": a["outcome"], "new": b["outcome"],
                                     "old_version": oa.get("version"), "new_version": ob.get("version"),
                                     "old_n_checks": n_checks(a), "new_n_checks": n_checks(b)})
            continue
        if natural:  # outcomes and rewards only
            row = {"verifier_id": k[0], "candidate_id": k[1], "old": a["outcome"], "new": b["outcome"],
                   "old_reward": a.get("reward"), "new_reward": b.get("reward")}
        else:
            row = {"verifier_id": k[0], "candidate_id": k[1], "old": a["outcome"], "new": b["outcome"],
                   "old_harness": a.get("harness_version"), "new_harness": b.get("harness_version"),
                   "old_diagnostics": a.get("diagnostics", [])[:4], "new_diagnostics": b.get("diagnostics", [])[:4],
                   "old_wall_s": round(a.get("wall_s") or 0, 1), "new_wall_s": round(b.get("wall_s") or 0, 1)}
        if (a["outcome"] == "pass") != (b["outcome"] == "pass"):
            reward_disc.append(row)
        if a["outcome"] != b["outcome"]:
            outcome_disc.append(row)
    n = len(common) - len(changed_verifier)
    summary = {
        "old_run": old_p.name, "new_run": new_p.name, "pairs_in_both": len(common),
        "pairs_same_verifier": n, "pairs_changed_verifier": len(changed_verifier),
        "check_list_criterion": dict(criteria),
        "changed_verifier_reward_agreement": (sum((c["old"] == "pass") == (c["new"] == "pass") for c in changed_verifier)
                                              / len(changed_verifier)) if changed_verifier else None,
        "changed_verifier_pairs": changed_verifier,
        "only_in_old": len(set(old) - set(new)), "only_in_new": len(set(new) - set(old)),
        "reward_agreement": (n - len(reward_disc)) / n if n else None,
        "outcome_agreement": (n - len(outcome_disc)) / n if n else None,
        "reward_discordant": reward_disc, "outcome_discordant": outcome_disc,
    }
    if natural:
        summary["natural"] = "outcomes and rewards only: no diagnostics, check ids, harness versions or times"
    md = [f"# Run comparison: {old_p.name} vs {new_p.name}", "",
          f"Pairs graded in both runs: {len(common)} (only in {old_p.name}: {summary['only_in_old']}, only in {new_p.name}: {summary['only_in_new']}).",
          f"Pairs with an unchanged verifier: {n}; pairs whose verifier changed between the runs: {len(changed_verifier)}.",
          "Scored check lists compared by: " + ", ".join(f"{k} ({v} pairs)" for k, v in criteria.items()) + ".", "",
          f"* Reward agreement on unchanged-verifier pairs (pass vs non-pass): {n - len(reward_disc)}/{n}",
          f"* Exact-outcome agreement on unchanged-verifier pairs: {n - len(outcome_disc)}/{n}",
          f"* Changed-verifier pairs with the same reward: {sum((c['old'] == 'pass') == (c['new'] == 'pass') for c in changed_verifier)}/{len(changed_verifier)}", ""]
    if natural:
        md += ["A natural run: outcomes and rewards only (no diagnostics, check ids, harness versions or times).", "",
               "| Verifier | Candidate | " + old_p.name + " | " + new_p.name + " |", "| --- | --- | --- | --- |"]
        for c in changed_verifier:
            md.append(f"| {c['verifier_id']} (v{c['old_version']}, {c['old_n_checks']} checks -> v{c['new_version']}, "
                      f"{c['new_n_checks']} checks; verifier changed) | {c['candidate_id']} | {c['old']} | {c['new']} |")
        for r in outcome_disc:
            md.append(f"| {r['verifier_id']} | {r['candidate_id']} | {r['old']} (reward {r['old_reward']}) | "
                      f"{r['new']} (reward {r['new_reward']}) |")
    else:
        md += ["| Verifier | Candidate | " + old_p.name + " | " + new_p.name + " | Diagnostics (old -> new) |",
               "| --- | --- | --- | --- | --- |"]
        for c in changed_verifier:
            md.append(f"| {c['verifier_id']} (v{c['old_version']}, {c['old_n_checks']} checks -> v{c['new_version']}, {c['new_n_checks']} checks) | "
                      f"{c['candidate_id']} | {c['old']} | {c['new']} | verifier changed |")
        for r in outcome_disc:
            md.append(f"| {r['verifier_id']} | {r['candidate_id']} | {r['old']} ({r['old_wall_s']} s) | {r['new']} ({r['new_wall_s']} s) | "
                      f"{'; '.join(r['old_diagnostics'])[:160]} -> {'; '.join(r['new_diagnostics'])[:160]} |")
    outputs = {new_p / f"compare_{old_p.name}.json": json.dumps(summary, indent=2) + "\n",
               new_p / f"compare_{old_p.name}.md": "\n".join(md) + "\n"}
    for path in outputs:
        try:
            is_dir = path.is_dir()
        except OSError as exc:  # e.g. a name too long for the file system
            raise SystemExit(f"compare_runs failed: {path} cannot be written ({_problem(exc)}); nothing was written") from None
        if is_dir:
            raise _refused(f"{path} is a directory")
    written: list[Path] = []
    for path, text in outputs.items():
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            raise SystemExit(f"compare_runs failed: {path} cannot be written ({_problem(exc)}); "
                             + (f"{written[0]} was written" if written else "nothing was written")) from None
        written.append(path)
    print(json.dumps({k: v for k, v in summary.items() if not k.endswith("discordant") and k != "changed_verifier_pairs"}, indent=1))
    for r in outcome_disc:
        print(" ", r["verifier_id"], r["candidate_id"], r["old"], "->", r["new"])


def cli(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="compare_runs.py", description=__doc__.strip(),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old", help="the earlier run directory, e.g. results/runs/pilot-v0.3.3")
    ap.add_argument("new", help="the later run directory, into which the comparison is written")
    a = ap.parse_args(argv)
    main(a.old, a.new)


if __name__ == "__main__":
    cli()
