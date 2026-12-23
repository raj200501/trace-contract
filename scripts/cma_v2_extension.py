"""CMA-v2's extension E1 (differential execution on the fresh attempts), its description E2, and the regeneration.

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
* ``e2``: a description added after the Phase 1 metrics were seen (``ext-e2/e2.{json,md}``): per family, the generic
  mutants and correction reverts (the pilot's excluded) with a stable DX difference on a base-held group, and each
  label's (D19, IL) and gated source's verdict on each, read through the locked analysis code. It grades nothing.
* ``dx-modules``: rebuild each task's generated DX probe modules (``record`` and ``compare``) with the committed probe
  from the published ``dx/record.json``, and check their sha256 against the hashes recorded when they were generated
  (``dx/record.json``, ``preflight.json``, ``prereg_lock.json``). The modules themselves are not published: each holds
  the probe's snippets on one line, which contains common Python statements that are also code lines of a natural
  task's patch or verifier, and the repository's scanner reports such lines outside the study's code directories.
  ``--out DIR`` writes them, with each task's ``preflight.json`` and ``rn_spec.json``, into a directory that
  ``dx-fresh --run`` accepts.
* ``regenerate``: rebuild ``analysis/analysis.{json,md}``, ``ext-dx-fresh/e1.{json,md}`` and ``ext-e2/e2.{json,md}`` of
  the published directory from committed records only, recording the check map's path relative to the repository.
  ``--check`` writes to a temporary directory, compares the bytes with the committed files, also runs the
  ``dx-modules`` check, and compares every sha256 that ``manifest.json`` and ``prereg_lock.json`` record (the
  manifest's ``files``, both ``code_sha256`` maps of the locked scripts and test, the lock's plan, check map,
  population and RN specs) with the current files (:func:`recorded_hash_problems`); exit 1 on a difference.

Run from the repository root (with ``PYTHONPATH=src`` unless the package is installed).
"""
from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import shutil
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

import mutation_audit_analysis as maa  # noqa: E402 - from scripts/, after the sys.path insert above
import mutation_probe as mp  # noqa: E402 - from scripts/, after the sys.path insert above

TASKS = ("CS-01", "CS-02", "CS-03", "CS-04")
SOURCES = ("B1u", "B1a", "C1", "C2", "C3", "C4", "B2", "RC", "IL")
PUBLISHED = "results/analyses/mutation-audit-v2"
E1_SCHEMA = "tracecontract/cma-v2-e1/1"
E1_TAG = ("Post hoc, exploratory extension E1 of CMA-v2, decided after Phase 0 was seen and before any Phase 1 metric "
          "was computed (deviations.md, Ext-1). Differential execution against the reference; no human labels.")
E2_SCHEMA = "tracecontract/cma-v2-e2/1"
E2_TAG = ("Post hoc description E2 of CMA-v2, added after the Phase 1 metrics were seen (deviations.md, Ext-2): the "
          "generic mutants and correction reverts that change a base-held behaviour, and each label's and source's "
          "verdict on them. It reads the run's records through the locked analysis code and changes no metric.")
E2_COLUMNS = ("D19", "IL", "RN", "B1u", "B1a", "C1", "C2", "C3", "C4", "B2", "RC")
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
# e2: the constructed changes of base-held behaviour (a description of the run's records)
# ---------------------------------------------------------------------------


def rejects(it: dict[str, Any], col: str) -> str:
    """``R``, ``A`` or ``Z``: a label's verdict (D19, IL: invalid is ``R``) or a source's stable cell."""
    if col in ("D19", "IL"):
        return {"valid": "A", "invalid": "R"}.get(it["d19" if col == "D19" else "il"] or "", "Z")
    return it["all_cells"].get(col, "Z")


def e2(repo: Path, run: Path, check_map: Path) -> dict[str, Any]:
    """Per family, the generic mutants and correction reverts (the pilot's excluded) with a stable DX difference on a
    base-held group, and each label's and gated source's verdict on them, from the locked analysis' item view."""
    mp_ = maa.probe()
    labels_mod = mp_._load_script("propose_labels")
    cmap = maa.load_check_map(check_map)
    fresh = maa.Run.read(repo / maa.FRESH / "results.jsonl")
    regrade = maa.Run.read(repo / maa.REGRADE / "results.jsonl")
    res: dict[str, Any] = {"schema": E2_SCHEMA, "tag": E2_TAG, "columns": list(E2_COLUMNS), "families": {}}
    pooled: Counter = Counter()
    for t in TASKS:
        tdir = repo / "tasks" / t
        info = maa.check_info(repo, t, fresh, regrade, cmap)
        q = {k: bool(v["q"]) for k, v in info.items()}
        rc_req = dict(maa.spec_checks(tdir).get("RC", []))
        corr = sorted(r for r, v in maa.reference_requirements(tdir, t).items() if v["class"] == "correction")
        view = maa.item_view(t, maa.load_task_run(run, t), q, rc_req, corr, labels_mod,
                             {k: v["source"] for k, v in info.items()}, False,
                             {k: v["agreed"] for k, v in info.items()})
        items, gated = view["items"], set(view["gated"])
        noop = next(it for it in items.values() if it["attrs"]["family"] == "noop")
        base_held = sorted(g for g, st in noop["groups"].items() if st == "same")
        pop = [it for it in items.values() if it["attrs"]["family"] in ("gm", "cr") and not it["attrs"].get("pilot")]
        changed = sorted((it for it in pop if any(it["groups"].get(g) == "diff" for g in base_held)),
                         key=lambda it: it["attrs"]["id"])
        cols = [c for c in E2_COLUMNS if c in ("D19", "IL") or c in gated]
        members = []
        for it in changed:
            v = {c: rejects(it, c) for c in cols}
            members.append({
                "id": it["attrs"]["id"], "family": it["attrs"]["family"],
                "operator": it["attrs"].get("operator") or it["attrs"].get("kind"), "scope": it["attrs"].get("scope"),
                "base_held_diff": sorted(g for g in base_held if it["groups"].get(g) == "diff"),
                "other_diff": sorted(g for g, st in it["groups"].items() if st == "diff" and g not in base_held),
                "verdicts": v, "rejected_by": [c for c in cols if v[c] == "R"],
                "b1a_failing": it["failing_classed"].get("B1a", []), "class": it["class"]})
        n = len(members)
        fam = {
            "base_held_groups": base_held, "n_generic": len(pop), "n_changed": n, "columns": cols,
            "rejected": {c: sum(m["verdicts"][c] == "R" for m in members) for c in cols},
            "no_stable_verdict": {c: sum(m["verdicts"][c] == "Z" for m in members) for c in cols},
            "both_labels_accept": sum(m["verdicts"]["D19"] == "A" and m["verdicts"]["IL"] == "A" for m in members),
            "rejected_by_none": sorted(m["id"] for m in members if not m["rejected_by"]),
            "rejected_only_by_B1a": sorted(m["id"] for m in members if m["rejected_by"] == ["B1a"]),
            "by_group": {g: sum(g in m["base_held_diff"] for m in members) for g in base_held},
            "members": members}
        res["families"][t] = fam
        pooled["n_generic"] += len(pop)
        pooled["n_changed"] += n
        pooled["both_labels_accept"] += fam["both_labels_accept"]
        pooled["rejected_by_none"] += len(fam["rejected_by_none"])
        pooled["rejected_only_by_B1a"] += len(fam["rejected_only_by_B1a"])
    res["pooled"] = dict(pooled)
    return res


def render_e2(res: dict[str, Any]) -> str:
    md = ["# CMA-v2 description E2: generic mutants that change a base-held behaviour", "", res["tag"], "",
          ("A group is base-held when the unchanged base (the core NOOP row) gives the reference's outputs on it in both "
           "repeats. The rows are the generic mutants and correction reverts of the run (the pilot's excluded) with a "
           "stable DX difference on at least one base-held group. A label rejects an item it labels invalid; a source "
           "rejects an item on which it fails in both repeats. A difference from the reference does not by itself show "
           "a requirement violation."), ""]
    for t, f in res["families"].items():
        md += [f"## {t}", "", f"* base-held groups: {', '.join(f['base_held_groups'])}",
               (f"* generic mutants and correction reverts: {f['n_generic']}; changing a base-held behaviour: "
                f"{f['n_changed']}; accepted by both labels: {f['both_labels_accept']}"),
               (f"* rejected by no label and no source: {len(f['rejected_by_none'])}; rejected by B1a alone: "
                f"{len(f['rejected_only_by_B1a'])}"), ""]
        if f["n_changed"]:
            md += ["| label or source | rejects |", "| --- | --- |"]
            md += [f"| {c} | {f['rejected'][c]}/{f['n_changed']} |" for c in f["columns"]]
            md += ["", "| item | base-held groups that differ | rejected by |", "| --- | --- | --- |"]
            md += [f"| {m['id']} | {', '.join(m['base_held_diff'])} | {', '.join(m['rejected_by']) or 'none'} |"
                   for m in f["members"]]
            md.append("")
    md += ["## Pooled (descriptive; counts by item, not independent observations)", ""]
    md += [f"* {k}: {v}" for k, v in res["pooled"].items()]
    return "\n".join(md) + "\n"


def write_e2(ext: Path, res: dict[str, Any]) -> None:
    ext.mkdir(parents=True, exist_ok=True)
    (ext / "e2.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=list) + "\n", encoding="utf-8")
    (ext / "e2.md").write_text(render_e2(res), encoding="utf-8")


# ---------------------------------------------------------------------------
# dx-modules: the generated DX probe modules, rebuilt from the committed probe
# ---------------------------------------------------------------------------


def dx_module_texts(pub: Path, t: str) -> dict[str, str]:
    """Task ``t``'s record and compare modules, rebuilt with the committed probe from the published ``dx/record.json``
    (the compare module embeds the reference's recorded digests of each usable group)."""
    rec = json.loads((pub / t / "dx" / "record.json").read_text(encoding="utf-8"))
    usable = rec["usable"]
    return {"record": mp.dx_module(t, "record", [g.gid for g in mp.DX_GROUPS[t]]),
            "compare": mp.dx_module(t, "compare", usable, {g: rec["groups"][g]["digests"] for g in usable})}


def dx_module_problems(pub: Path) -> list[str]:
    """Each rebuilt module's sha256 against every hash recorded for it: ``dx/record.json`` (both modules),
    ``preflight.json`` and ``prereg_lock.json`` (the compare module, which graded every DX row); also the lock's hash
    of ``dx/record.json`` and the usable groups. Empty when everything matches."""
    lock = json.loads((pub / "prereg_lock.json").read_text(encoding="utf-8"))
    bad: list[str] = []
    for t in TASKS:
        rec_file = pub / t / "dx" / "record.json"
        rec = json.loads(rec_file.read_text(encoding="utf-8"))
        pf = json.loads((pub / t / "preflight.json").read_text(encoding="utf-8"))
        lt = lock["tasks"][t]
        if hashlib.sha256(rec_file.read_bytes()).hexdigest() != lt["dx_record_sha256"]:
            bad.append(f"{t}: dx/record.json differs from the hash the lock recorded")
        if not rec["usable"] == pf["dx"]["usable"] == lt["dx_usable"]:
            bad.append(f"{t}: the usable DX groups differ between record.json, preflight.json and the lock")
        got = {m: hashlib.sha256(s.encode("utf-8")).hexdigest() for m, s in dx_module_texts(pub, t).items()}
        want = {"record": [rec["record_module_sha256"]],
                "compare": [rec["compare_module_sha256"], pf["dx"]["compare_module_sha256"],
                            lt["dx_compare_module_sha256"]]}
        bad += [f"{t}: the rebuilt DX {m} module differs from a recorded hash" for m in want
                if any(w != got[m] for w in want[m])]
    return bad


def write_dx_run(pub: Path, out: Path) -> None:
    """Write the rebuilt modules, with each task's ``preflight.json``, ``rn_spec.json`` and ``dx/record.json``, into
    ``out`` laid out as the run directory that ``mutation_probe.load_preflight`` reads."""
    for t in TASKS:
        for rel in ("preflight.json", "rn_spec.json", "dx/record.json"):
            (out / t / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pub / t / rel, out / t / rel)
        for mode, text in dx_module_texts(pub, t).items():
            (out / t / "dx" / mode / "tests").mkdir(parents=True, exist_ok=True)
            (out / t / "dx" / mode / "tests" / mp.DX_FILE).write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------
# regenerate: the published analysis from committed records
# ---------------------------------------------------------------------------


def regenerate(pub: Path, out: Path) -> None:
    """Rebuild analysis/, ext-dx-fresh/e1.* and ext-e2/e2.* of a published CMA-v2 directory into ``out``."""
    cm = pub / "mapping" / "check_map.json"
    analysis: dict[str, Any] = {"schema": maa.SCHEMA, "tag": maa.TAG, "phase0": maa.phase0(REPO, cm)}
    analysis["phase0"]["check_map"] = cm.resolve().relative_to(REPO).as_posix()
    analysis["phase1"] = maa.phase1(pub, REPO, cm, pub / "pilot-CS-02" / "results.jsonl")
    maa.fill_sp(analysis)
    maa.write(out / "analysis", analysis)
    p0 = json.loads((out / "analysis" / "analysis.json").read_text(encoding="utf-8"))["phase0"]
    (out / "ext-dx-fresh").mkdir(parents=True, exist_ok=True)
    write_e1(out / "ext-dx-fresh", e1(REPO, pub, pub / "ext-dx-fresh", p0))
    write_e2(out / "ext-e2", e2(REPO, pub, cm))


REGENERATED = ("analysis/analysis.json", "analysis/analysis.md", "ext-dx-fresh/e1.json", "ext-dx-fresh/e1.md",
               "ext-e2/e2.json", "ext-e2/e2.md")


def _file_sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def recorded_hash_problems(pub: Path, repo: Path | None = None) -> tuple[int, list[str]]:
    """Every sha256 that ``manifest.json`` and ``prereg_lock.json`` record for a file, against the file as it is now:
    the manifest's ``files`` (sha256 and size, relative to ``pub``) and ``code_sha256`` (the locked scripts and test,
    relative to ``repo``); the lock's ``code_sha256``, its plan, check map, population index (the file, and the
    ``sha256`` field inside it), and each task's population file and RN spec. The lock's hashes of ``dx/record.json``
    and of the DX compare module are checked by :func:`dx_module_problems`. Returns ``(the number of hashes compared,
    the problems)``; this only reads. ``repo``: the repository root (``REPO`` if None)."""
    repo = REPO if repo is None else repo
    m = json.loads((pub / "manifest.json").read_text(encoding="utf-8"))
    lock = json.loads((pub / "prereg_lock.json").read_text(encoding="utf-8"))
    pairs: list[tuple[str, Path, str]] = []  # (where the hash is recorded, the file, the recorded sha256)
    bad: list[str] = []

    def shown(path: Path) -> Path:
        return path.relative_to(repo) if path.is_relative_to(repo) else path

    for rel, entry in sorted(m["files"].items()):
        pairs.append(("manifest.json files", pub / rel, entry["sha256"]))
        size = (pub / rel).stat().st_size if (pub / rel).is_file() else None
        if size is not None and size != entry["bytes"]:
            bad.append(f"{shown(pub / rel)}: {size} bytes, manifest.json records {entry['bytes']}")
    for name, doc in (("manifest.json", m), ("prereg_lock.json", lock)):
        pairs += [(f"{name} code_sha256", repo / rel, want) for rel, want in sorted(doc["code_sha256"].items())]
    pairs.append(("prereg_lock.json plan_sha256", pub / lock["plan"], lock["plan_sha256"]))
    pairs.append(("prereg_lock.json check_map_sha256", pub / "mapping" / "check_map.json", lock["check_map_sha256"]))
    index = pub / "population" / "index.json"
    pairs.append(("prereg_lock.json population_index_file_sha256", index, lock["population_index_file_sha256"]))
    if index.is_file() and json.loads(index.read_text(encoding="utf-8")).get("sha256") != lock["population_index_sha256"]:
        bad.append("population/index.json: its sha256 field differs from the lock's population_index_sha256")
    for t, lt in sorted(lock["tasks"].items()):
        pairs.append((f"prereg_lock.json tasks.{t}.population_file_sha256", pub / "population" / f"{t}.json",
                      lt["population_file_sha256"]))
        pairs.append((f"prereg_lock.json tasks.{t}.rn_spec_sha256", pub / t / "rn_spec.json", lt["rn_spec_sha256"]))
    for where, path, want in pairs:
        got = _file_sha256(path)
        if got is None:
            bad.append(f"{shown(path)}: missing; {where} records its sha256")
        elif got != want:
            bad.append(f"{shown(path)}: sha256 {got[:12]} differs from {want[:12]}, which {where} records")
    return len(pairs) + 1, bad  # and the population index's own sha256 field


def check(pub: Path) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        regenerate(pub, out)
        bad = [rel for rel in REGENERATED
               if not (pub / rel).is_file() or not filecmp.cmp(out / rel, pub / rel, shallow=False)]
    for rel in bad:
        print(f"differs from a regeneration: {pub / rel}")
    print("OK: the published analysis regenerates byte for byte" if not bad else f"{len(bad)} file(s) differ")
    return max(1 if bad else 0, check_dx_modules(pub), check_recorded_hashes(pub))


def check_recorded_hashes(pub: Path) -> int:
    n, bad = recorded_hash_problems(pub)
    for b in bad:
        print(b)
    print(f"OK: the {n} sha256 values that manifest.json and prereg_lock.json record match the files, the locked "
          "scripts and test included" if not bad else f"{len(bad)} recorded hash problem(s)")
    return 1 if bad else 0


def check_dx_modules(pub: Path) -> int:
    bad = dx_module_problems(pub)
    for b in bad:
        print(b)
    print("OK: every DX module rebuilds to its recorded hash" if not bad else f"{len(bad)} DX module problem(s)")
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
    e2p = sub.add_parser("e2", help="describe the generic mutants that change a base-held behaviour")
    e2p.add_argument("--run", required=True, help="the CMA-v2 run directory (population/, results, mapping/)")
    e2p.add_argument("--out", required=True, help="e2.json and e2.md go here")
    x = sub.add_parser("dx-modules", help="rebuild the DX probe modules and check them against the recorded hashes")
    x.add_argument("--dir", default=PUBLISHED)
    x.add_argument("--out", help="also write a run directory with the rebuilt modules (for dx-fresh --run)")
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
    if a.cmd == "e2":
        run = Path(a.run)
        write_e2(Path(a.out), e2(REPO, run, run / "mapping" / "check_map.json"))
        print((Path(a.out) / "e2.md").read_text(encoding="utf-8"))
        return 0
    pub = (REPO / a.dir).resolve() if not Path(a.dir).is_absolute() else Path(a.dir)
    if a.cmd == "dx-modules":
        rc = check_dx_modules(pub)
        if a.out and not rc:
            write_dx_run(pub, Path(a.out))
            print(f"wrote the run directory {a.out}")
        return rc
    if a.check:
        return check(pub)
    regenerate(pub, Path(a.out).resolve() if a.out else pub)
    return 0


if __name__ == "__main__":
    sys.exit(main())
