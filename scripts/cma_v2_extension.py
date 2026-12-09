"""CMA-v2 extension E1 (differential execution on the fresh attempts) and the regeneration of the published analysis.

CMA-v2 is a post hoc, exploratory analysis of the study's own labels (decision log D85; the published records are in
``results/analyses/mutation-audit-v2/``). Its harness, ``scripts/mutation_probe.py`` and
``scripts/mutation_audit_analysis.py``, is kept byte for byte as its lock recorded it. This script adds what came after
the lock, and changes none of those files:

* ``dx-fresh`` (Docker): grade the registered ``fresh-v1`` attempts with the locked differential-execution (DX)
  compare module of each task, and nothing else, twice each. The module is loaded through ``load_preflight``, which
  refuses a module whose hash differs from the one the preflight recorded.
* ``e1``: join those gradings with the recorded verdicts of ``fresh-v1`` and with Phase 0's sets (``e1.json``,
  ``e1.md``). Definitions, fixed before the gradings were read: a group's status over the two repeats is ``same``,
  ``diff`` or ``Z`` (the repeats disagree or one did not run); a group is *base-held* when the core NOOP row (the
  unchanged base) is stably ``same`` on it. A stable difference on a base-held group shows that an attempt behaves
  differently from both the unchanged base and the reference on inputs where those two agree. It does not by itself
  show that the attempt violates a requirement.
* ``regenerate``: rebuild ``analysis/analysis.{json,md}`` and ``ext-dx-fresh/e1.{json,md}`` of the published directory
  from committed records only, recording the check map's path relative to the repository. ``--check`` writes to a
  temporary directory and compares the bytes with the committed files (exit 1 on a difference).

Run from the repository root with ``PYTHONPATH=src``.
"""
from __future__ import annotations

import argparse
import filecmp
import json
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import mutation_audit_analysis as maa
import mutation_probe as mp

TASKS = ("CS-01", "CS-02", "CS-03", "CS-04")
SOURCES = ("B1u", "B1a", "C1", "C2", "C3", "C4", "B2", "RC", "IL")
PUBLISHED = "results/analyses/mutation-audit-v2"
E1_SCHEMA = "tracecontract/cma-v2-e1/1"
E1_TAG = ("Post hoc, exploratory extension E1 of CMA-v2, decided after Phase 0 was seen and before any Phase 1 metric "
          "was computed (deviations.md, Ext-1). Differential execution against the reference; no human labels.")
INFRA = ("harness_exception", "environment_failure")


# ---------------------------------------------------------------------------
# dx-fresh: the gradings (Docker)
# ---------------------------------------------------------------------------


def dx_fresh(run: Path, out: Path, tasks: list[str], repeats: int, workers: int, pair_wall_s: float,
             dry_run: bool = False) -> dict[str, Any]:
    """Grade every registered fresh-v1 attempt with the task's locked DX compare module, ``repeats`` times; resumable
    (an attempt and repeat with a final record is not graded again)."""
    from tracecontract.sandbox.docker_runner import Limits, verify_candidate
    from tracecontract.strata import load_stratum

    out.mkdir(parents=True, exist_ok=True)
    res_file = out / "dx_fresh.jsonl"
    done = {(r["candidate_id"], r["repeat"]) for r in _read_jsonl(res_file) if r.get("outcome") not in INFRA}
    summary: dict[str, Any] = {}
    for t in tasks:
        tdir = REPO / "tasks" / t
        m = mp.controlled_task(tdir)
        base_dir = (REPO / "snapshots").resolve() / t
        prep = mp.load_preflight(run, t)
        cands = [c for _, c in load_stratum(tdir, "fresh-v1", t).candidates]
        jobs = [(c, k) for k in range(1, repeats + 1) for c in cands if (c.candidate_id, k) not in done]
        summary[t] = {"attempts": len(cands), "to_grade": len(jobs), "usable_groups": prep.usable}
        print(f"{t}: {len(cands)} attempts, {len(jobs)} gradings to run", flush=True)
        if dry_run or not jobs:
            continue

        def one(c: Any, k: int, t: str = t, m: Any = m, base_dir: Path = base_dir, prep: Any = prep) -> None:
            t0 = time.monotonic()
            rec: dict[str, Any] = {"task_id": t, "candidate_id": c.candidate_id, "repeat": k,
                                   "patch_sha256": c.patch_sha256, "dx_module_sha256": prep.dx.content_sha256}
            try:
                res = verify_candidate(image=prep.image, base_dir=base_dir, spec=prep.dx, task_dir=prep.dx_dir,
                                       candidate=c, run_id="cma-v2-e1", repeats=1,
                                       candidate_pythonpath=m.candidate_pythonpath, repo_test_args=m.repo_test_args,
                                       limits=Limits(wall_s=pair_wall_s), log_dir=out / "logs" / t / f"r{k}")
                rec.update(outcome=res.outcome.value, dx=mp.parse_dx_compare(res.checks), wall_s=round(res.wall_s, 3),
                           log_sha256=res.log_sha256, harness_version=res.harness_version,
                           started_at=res.started_at, finished_at=res.finished_at)
            except Exception as exc:  # noqa: BLE001 - recorded; a rerun grades it again
                rec.update(outcome="harness_exception", note=f"{type(exc).__name__}: {exc}"[:500])
            rec["elapsed_s"] = round(time.monotonic() - t0, 2)
            with res_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
            diff = sorted(g for g, v in (rec.get("dx") or {}).items() if v.get("status") != "same")
            print(f"r{k} {c.candidate_id:28s} {rec['outcome']:14s} not same: {diff}", flush=True)

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for f in [pool.submit(one, c, k) for c, k in jobs]:
                f.result()
    return summary


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# e1: the join
# ---------------------------------------------------------------------------


def stable(vals: list[str]) -> str:
    """Two repeats' statuses of one group: ``same`` or ``diff`` when both agree, ``Z`` otherwise."""
    return vals[0] if len(vals) == 2 and vals[0] == vals[1] and vals[0] in ("same", "diff") else "Z"


def core_row_status(run: Path, t: str) -> dict[str, dict[str, str]]:
    """Per row family (ref, pre, noop), each usable group's stable DX status over the two core repeats."""
    per: dict[str, dict[int, dict[str, str]]] = {}
    for k in (1, 2):
        for r in _read_jsonl(run / t / f"results_r{k}.jsonl"):
            if r.get("stage") == "core" and r["short"] == "DX" and r["family"] in ("ref", "pre", "noop"):
                per.setdefault(r["family"], {})[k] = {g: v["status"] for g, v in (r.get("dx") or {}).items()}
    usable = json.loads((run / t / "preflight.json").read_text(encoding="utf-8"))["dx"]["usable"]
    return {fam: {g: stable([per[fam].get(k, {}).get(g, "Z") for k in (1, 2)]) for g in usable} for fam in per}


def e1(repo: Path, run: Path, ext: Path, p0: dict[str, Any] | None = None) -> dict[str, Any]:
    """The join (module docstring). ``p0`` is Phase 0 of the analysis; by default it is read from the run's
    ``analysis/analysis.json``."""
    fresh = maa.Run.read(repo / maa.FRESH / "results.jsonl")
    fan = json.loads((repo / maa.FRESH / "analysis.json").read_text(encoding="utf-8"))
    if p0 is None:
        p0 = json.loads((run / "analysis" / "analysis.json").read_text(encoding="utf-8"))["phase0"]
    dxrec: dict[tuple[str, str], dict[int, dict[str, str]]] = {}
    outcomes: Counter = Counter()
    for r in _read_jsonl(ext / "dx_fresh.jsonl"):
        outcomes[r["outcome"]] += 1
        if r["outcome"] in INFRA:
            continue
        dxrec.setdefault((r["task_id"], r["candidate_id"]), {})[r["repeat"]] = {
            g: v["status"] for g, v in (r.get("dx") or {}).items()}
    res: dict[str, Any] = {"schema": E1_SCHEMA, "tag": E1_TAG, "dx_outcomes": dict(sorted(outcomes.items())),
                           "families": {}}
    pooled: Counter = Counter()
    for t in TASKS:
        tdir = repo / "tasks" / t
        up = maa.upstream(tdir)
        rows = fan["per_task"][t]["repo_tests"]
        attempts = [r["candidate"] for r in rows if r["origin"] == "fresh_attempt"]
        d19 = {r["candidate"]: r["label"] for r in rows if r["origin"] == "fresh_attempt"}
        ref = f"{t}-reference"
        out = {(x, s): fresh.outcome.get((t, x, s)) for x in attempts + [ref] for s in maa.SOURCES0}
        failed = {(x, s): fresh.failed.get((t, x, s), {}) for x in attempts for s in maa.SOURCES0}
        gated = {s for s in maa.SOURCES0 if out[(ref, s)] == "pass"}
        b1a = maa.b1_part_verdicts(out, failed, attempts, up)
        b1u = maa.b1_part_verdicts(out, failed, attempts, up, keep=up.__contains__)
        verdict = {x: {"B1a": b1a[x], "B1u": b1u[x],
                       **{s: maa.verdict_of(out[(x, s)]) for s in ("C1", "C2", "C3", "C4", "B2", "RC", "IL")}}
                   for x in attempts}
        gated_sources = [s for s in SOURCES if (s in ("B1a", "B1u") and "B1" in gated) or s in gated]
        gated_list = [s for s in maa.LIST_SOURCES if s in gated]
        fam = p0["families"][t]
        lbq = {m["candidate"] for m in fam.get("members") or []}
        rows_dx = core_row_status(run, t)
        usable = list(rows_dx["noop"])
        base_held = [g for g in usable if rows_dx["noop"][g] == "same"]
        groups = mp.dx_groups(t)
        per_attempt: dict[str, Any] = {}
        for x in attempts:
            st = {g: stable([dxrec.get((t, x), {}).get(k, {}).get(g, "Z") for k in (1, 2)]) for g in usable}
            v = verdict[x]
            per_attempt[x] = {
                "d19": d19[x], "dx": st,
                "base_held_diff": sorted(g for g in base_held if st[g] == "diff"),
                "other_diff": sorted(g for g in usable if g not in base_held and st[g] == "diff"),
                "Z": sorted(g for g in usable if st[g] == "Z"),
                "in_LB": x in set(fam["LB_members"]), "in_LBQ": x in lbq, "in_S0a": x in set(fam["S0a_members"]),
                "list_sources_accept": all(v[s] == "A" for s in gated_list),
                "rejected_by": sorted(s for s in gated_sources if v[s] == "R"),
                "verdicts": v}
        valid = [x for x in attempts if d19[x] == "valid"]
        w = [x for x in valid if per_attempt[x]["base_held_diff"]]
        wl = [x for x in w if per_attempt[x]["list_sources_accept"] and verdict[x]["RC"] == "A"]
        fam_res = {
            "n_attempts": len(attempts), "n_valid": len(valid), "n_invalid": len(attempts) - len(valid),
            "usable_groups": usable, "base_held_groups": base_held,
            "group_tags": {g: list(groups[g].tags) for g in usable},
            "row_status": rows_dx, "gated_sources": gated_sources, "gated_list_sources": gated_list,
            "valid_base_held_diff": w,
            "valid_base_held_diff_list_and_RC_accept": wl,
            "valid_base_held_diff_no_gated_rejection": [x for x in w if not per_attempt[x]["rejected_by"]],
            "valid_base_held_diff_rejected_by": {s: sum(s in per_attempt[x]["rejected_by"] for x in w)
                                                 for s in gated_sources},
            "LBQ": sorted(lbq),
            "LBQ_base_held_diff": sorted(x for x in lbq if per_attempt[x]["base_held_diff"]),
            "LBQ_no_base_held_diff": sorted(x for x in lbq if not per_attempt[x]["base_held_diff"]),
            "valid_diff_by_group": {g: sum(per_attempt[x]["dx"][g] == "diff" for x in valid) for g in usable},
            "invalid_diff_by_group": {g: sum(per_attempt[x]["dx"][g] == "diff" for x in attempts
                                             if d19[x] == "invalid") for g in usable},
            "Z_cells": sum(len(per_attempt[x]["Z"]) for x in attempts),
            "attempts": per_attempt,
        }
        res["families"][t] = fam_res
        for key, val in (("valid", len(valid)), ("valid_base_held_diff", len(w)),
                         ("valid_base_held_diff_list_and_RC_accept", len(wl)),
                         ("valid_base_held_diff_no_gated_rejection",
                          len(fam_res["valid_base_held_diff_no_gated_rejection"])),
                         ("LBQ", len(lbq)), ("LBQ_base_held_diff", len(fam_res["LBQ_base_held_diff"])),
                         ("Z_cells", fam_res["Z_cells"])):
            pooled[key] += val
    res["pooled"] = dict(pooled)
    return res


def render_e1(res: dict[str, Any]) -> str:
    md = ["# CMA-v2 extension E1: differential execution on the fresh-v1 attempts", "", res["tag"], "",
          ("A stable DX difference on a base-held group shows that an attempt behaves differently from both the "
           "unchanged base and the reference on inputs where those two agree. It does not by itself show a "
           "requirement violation."), "", f"DX gradings by outcome: {res['dx_outcomes']}", ""]
    for t, f in res["families"].items():
        md += [f"## {t}", "",
               f"* usable groups: {', '.join(f['usable_groups'])}",
               f"* base-held groups (the unchanged base equals the reference): {', '.join(f['base_held_groups'])}",
               (f"* valid attempts: {f['n_valid']}; with a stable difference on a base-held group: "
                f"{len(f['valid_base_held_diff'])}"),
               (f"* of those, accepted by every gated list source ({', '.join(f['gated_list_sources'])}) and by RC: "
                f"{len(f['valid_base_held_diff_list_and_RC_accept'])}"),
               f"* of those, rejected by no gated source at all: {len(f['valid_base_held_diff_no_gated_rejection'])}",
               (f"* Phase 0's LBQ members: {len(f['LBQ'])}; with a base-held difference: "
                f"{len(f['LBQ_base_held_diff'])}; without: {', '.join(f['LBQ_no_base_held_diff']) or 'none'}"),
               f"* group-repeat cells without a stable status (Z): {f['Z_cells']}", "",
               "| group | base-held | valid attempts that differ | invalid attempts that differ |",
               "| --- | --- | --- | --- |"]
        md += [f"| {g} | {'yes' if g in f['base_held_groups'] else 'no'} | {f['valid_diff_by_group'][g]} | "
               f"{f['invalid_diff_by_group'][g]} |" for g in f["usable_groups"]]
        md.append("")
        if f["valid_base_held_diff"]:
            md += ["| valid attempt | base-held groups that differ | rejected by | in LBQ |", "| --- | --- | --- | --- |"]
            md += [f"| {x} | {', '.join(f['attempts'][x]['base_held_diff'])} | "
                   f"{', '.join(f['attempts'][x]['rejected_by']) or 'none'} | {f['attempts'][x]['in_LBQ']} |"
                   for x in f["valid_base_held_diff"]]
            md.append("")
    md += ["## Pooled (descriptive; counts by attempt, not independent observations)", ""]
    md += [f"* {k}: {v}" for k, v in res["pooled"].items()]
    return "\n".join(md) + "\n"


def write_e1(ext: Path, res: dict[str, Any]) -> None:
    (ext / "e1.json").write_text(json.dumps(res, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (ext / "e1.md").write_text(render_e1(res), encoding="utf-8")


# ---------------------------------------------------------------------------
# regenerate: the published analysis from committed records
# ---------------------------------------------------------------------------


def regenerate(pub: Path, out: Path) -> None:
    """Rebuild analysis/ and ext-dx-fresh/e1.* of a published CMA-v2 directory into ``out``."""
    cm = pub / "mapping" / "check_map.json"
    analysis: dict[str, Any] = {"schema": maa.SCHEMA, "tag": maa.TAG, "phase0": maa.phase0(REPO, cm)}
    analysis["phase0"]["check_map"] = cm.resolve().relative_to(REPO).as_posix()
    analysis["phase1"] = maa.phase1(pub, REPO, cm, pub / "pilot-CS-02" / "results.jsonl")
    maa.fill_sp(analysis)
    maa.write(out / "analysis", analysis)
    p0 = json.loads((out / "analysis" / "analysis.json").read_text(encoding="utf-8"))["phase0"]
    (out / "ext-dx-fresh").mkdir(parents=True, exist_ok=True)
    write_e1(out / "ext-dx-fresh", e1(REPO, pub, pub / "ext-dx-fresh", p0))


def check(pub: Path) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        regenerate(pub, out)
        bad = [rel for rel in ("analysis/analysis.json", "analysis/analysis.md", "ext-dx-fresh/e1.json",
                               "ext-dx-fresh/e1.md")
               if not (pub / rel).is_file() or not filecmp.cmp(out / rel, pub / rel, shallow=False)]
    for rel in bad:
        print(f"differs from a regeneration: {pub / rel}")
    print("OK: the published analysis regenerates byte for byte" if not bad else f"{len(bad)} file(s) differ")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dx-fresh", help="grade the fresh-v1 attempts with the locked DX module (Docker)")
    d.add_argument("--run", required=True, help="the CMA-v2 run directory (preflight.json, rn_spec.json, dx/)")
    d.add_argument("--out", required=True)
    d.add_argument("--tasks", default=",".join(TASKS))
    d.add_argument("--repeats", type=int, default=2)
    d.add_argument("--workers", type=int, default=1)
    d.add_argument("--pair-wall-s", type=float, default=300.0)
    d.add_argument("--dry-run", action="store_true")
    e = sub.add_parser("e1", help="join the DX gradings with Phase 0 and fresh-v1's verdicts")
    e.add_argument("--run", required=True, help="the CMA-v2 run directory (with analysis/analysis.json)")
    e.add_argument("--ext", required=True, help="the directory with dx_fresh.jsonl; e1.json and e1.md go there")
    g = sub.add_parser("regenerate", help="rebuild the published analysis from committed records")
    g.add_argument("--dir", default=PUBLISHED)
    g.add_argument("--out", help="write here instead of into --dir")
    g.add_argument("--check", action="store_true", help="compare a regeneration with the committed files")
    a = ap.parse_args(argv)
    if a.cmd == "dx-fresh":
        print(json.dumps(dx_fresh(Path(a.run), Path(a.out), [x for x in a.tasks.split(",") if x], a.repeats,
                                  a.workers, a.pair_wall_s, a.dry_run), indent=1))
        return 0
    if a.cmd == "e1":
        ext = Path(a.ext)
        write_e1(ext, e1(REPO, Path(a.run), ext))
        print((ext / "e1.md").read_text(encoding="utf-8"))
        return 0
    pub = (REPO / a.dir).resolve() if not Path(a.dir).is_absolute() else Path(a.dir)
    if a.check:
        return check(pub)
    regenerate(pub, Path(a.out).resolve() if a.out else pub)
    return 0


if __name__ == "__main__":
    sys.exit(main())
