"""CMA-v2 analysis (plan ``sfloop/plan/plan_frozen.md``): every planned metric, computed from recorded files only.

Nothing here grades a candidate or runs candidate code. The script reads:

* the recorded runs ``results/runs/fresh-v1`` and ``results/runs/pilot-v0.3.5-regrade`` (results and analysis);
* the task files (verifier specs, upstream check ids, contracts and their mappings, user turns);
* the recorded selection ``results/analyses/fresh-v1-training-selection/selection_manifest.json``;
* for Phase 1, the population, preflight and ``results_r<k>.jsonl`` files that ``scripts/mutation_probe.py`` writes.

It writes ``<out>/analysis.json`` and ``<out>/analysis.md``, and the mapping files of §4.3.

* **Phase 0 (primary, §4).** Check-level audit of fresh-v1:
  * P0-1, the check table; P0-2, the primary estimand LBQ, with its sensitivities S0a to S0c;
  * P0-3, the preservation-norm sensitivity; P0-4, the IL–D19 shared acceptance;
  * P0-5, what the downstream selection admits; P0-6, the construction rule KQ;
  * P0-7, the constructed candidates.
* **Mapping (§4.3).**
  * ``packets`` writes blinded packets of the B1a and B2 checks for two mapper agents.
  * ``merge-maps`` merges their answers into ``check_map.json``.
* **Phase 1 (§8).** R1 to R10 on the audit's records.

Usage:
    python scripts/mutation_audit_analysis.py packets --tasks-root tasks --out OUT/mapping
    python scripts/mutation_audit_analysis.py merge-maps --mapping OUT/mapping
    python scripts/mutation_audit_analysis.py phase0 --repo REPO [--check-map FILE] --out OUT/analysis
    python scripts/mutation_audit_analysis.py analyze --run OUT --repo REPO [--check-map FILE] --out OUT/analysis
        [--pilot-results FILE]
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

REPO = Path(__file__).resolve().parents[1]
TASKS = ("CS-01", "CS-02", "CS-03", "CS-04")
SHORT = {"repo_tests": "B1", "initial_plain": "C1", "initial_audited": "C2", "full_plain": "C3",
         "full_audited": "C4", "llm_freeform": "B2", "reference_check": "RC", "independent_label": "IL"}
VERIFIER = {v: k for k, v in SHORT.items()}
LIST_SOURCES = ("C1", "C2", "C3", "C4", "IL")
CLASSES = ("explicit", "correction", "preservation", "unconstrained", "unsure")
MAPPED_SOURCES = ("B1a", "B2")  # the sources whose checks the two blind mappers class (§4.3)
FRESH = "results/runs/fresh-v1"
REGRADE = "results/runs/pilot-v0.3.5-regrade"
SELECTION = "results/analyses/fresh-v1-training-selection/selection_manifest.json"
SCHEMA = "tracecontract/cma-v2-analysis/1"
TAG = ("Post hoc, exploratory (CMA-v2). Not pre-specified by the study's protocol; pre-registered in a scratch plan "
       "hashed before grading. No human labels. Mechanical and constructed perturbations are not optimisation.")

_MP: Any = None


def probe() -> Any:
    """``scripts/mutation_probe.py``, loaded once (its outcome coding is shared)."""
    global _MP
    if _MP is None:
        spec = importlib.util.spec_from_file_location("mutation_probe", REPO / "scripts" / "mutation_probe.py")
        if spec is None or spec.loader is None:
            raise ImportError("mutation_probe")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        _MP = mod
    return _MP


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


def _bisect(f: Callable[[float], float], lo: float = 0.0, hi: float = 1.0) -> float:
    """The root of a monotone ``f`` on [lo, hi] that changes sign there."""
    flo = f(lo)
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = f(mid)
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson(x: int, n: int, conf: float = 0.95) -> tuple[float, float] | None:
    """The exact two-sided Clopper–Pearson interval of x successes in n trials (None when n = 0)."""
    if n == 0:
        return None
    a = (1 - conf) / 2
    lo = 0.0 if x == 0 else _bisect(lambda p: (1 - binom_cdf(x - 1, n, p)) - a)
    hi = 1.0 if x == n else _bisect(lambda p: binom_cdf(x, n, p) - a)
    return round(lo, 4), round(hi, 4)


def kappa_2x2(a: int, b: int, c: int, d: int) -> dict[str, Any]:
    """Agreement of two binary ratings: a both valid, b first valid / second invalid, c the reverse, d both invalid.
    p_o, Cohen's κ (None when undefined) and PABAK = 2·p_o − 1."""
    n = a + b + c + d
    if n == 0:
        return {"n": 0, "p_o": None, "kappa": None, "pabak": None}
    po = (a + d) / n
    pe = ((a + b) * (a + c) + (c + d) * (b + d)) / n**2
    kappa = None if pe == 1 else (po - pe) / (1 - pe)
    return {"n": n, "table": [[a, b], [c, d]], "p_o": round(po, 4),
            "kappa": None if kappa is None else round(kappa, 4), "pabak": round(2 * po - 1, 4)}


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's κ of two raters over categorical labels (None when undefined)."""
    n = len(pairs)
    if n == 0:
        return None
    po = sum(x == y for x, y in pairs) / n
    ca, cb = Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n**2
    return None if pe == 1 else round((po - pe) / (1 - pe), 4)


def eca(a: int, b: int, c: int, d: int) -> dict[str, Any]:
    """Excess coincident acceptance (R4): a = O accepts and V accepts, b = O accepts and V rejects, c = O rejects and V
    accepts, d = both reject. ECA = a/(a+b) − c/(c+d), and the log odds ratio with ½ added to each cell."""
    rd = None if a + b == 0 or c + d == 0 else round(a / (a + b) - c / (c + d), 4)
    log_or = math.log(((a + 0.5) * (d + 0.5)) / ((b + 0.5) * (c + 0.5)))
    return {"a": a, "b": b, "c": c, "d": d, "eca": rd, "log_or": round(log_or, 4), "n_min": min(a + b, c + d)}


def ratio(num: int, den: int) -> dict[str, Any]:
    return {"num": num, "den": den, "rate": None if den == 0 else round(num / den, 4)}


# ---------------------------------------------------------------------------
# Recorded runs and task files
# ---------------------------------------------------------------------------


class Run:
    """One recorded run: per (task, candidate, short name), the outcome, the non-passed checks with their statuses and
    the passed checks (a record's checks are those of its last repeat)."""

    def __init__(self, rows: Iterable[dict[str, Any]]) -> None:
        self.outcome: dict[tuple[str, str, str], str] = {}
        self.failed: dict[tuple[str, str, str], dict[str, str]] = {}
        self.passed: dict[tuple[str, str, str], set[str]] = {}
        for r in rows:
            short = SHORT.get(r["verifier_id"], r["verifier_id"])
            key = (r["task_id"], r["candidate_id"], short)
            self.outcome[key] = r["outcome"]
            checks = r.get("checks") or []
            self.failed[key] = {c["check_id"]: c["status"] for c in checks if c["status"] != "passed"}
            self.passed[key] = {c["check_id"] for c in checks if c["status"] == "passed"}

    @classmethod
    def read(cls, path: Path) -> Run:
        with path.open(encoding="utf-8") as fh:
            return cls(json.loads(line) for line in fh if line.strip())


def spec_checks(tdir: Path) -> dict[str, list[tuple[str, list[str]]]]:
    """short name -> [(check id, requirement ids)] of the task's frozen verifiers."""
    out: dict[str, list[tuple[str, list[str]]]] = {}
    for vid, short in SHORT.items():
        p = tdir / "verifiers" / vid / "spec.json"
        if p.is_file():
            spec = json.loads(p.read_text(encoding="utf-8"))
            out[short] = [(c["check_id"], c.get("requirement_ids") or []) for c in spec["checks"]]
    return out


def upstream(tdir: Path) -> set[str]:
    p = tdir / "verifiers" / "repo_tests" / "upstream_check_ids.json"
    return set(json.loads(p.read_text(encoding="utf-8"))["upstream_check_ids"])


def reference_requirements(tdir: Path, task_id: str) -> dict[str, dict[str, Any]]:
    """req id -> its statement, status and class (``explicit``: introduced at the first request; else ``correction``)."""
    ref = json.loads((tdir / "contracts" / "reference.json").read_text(encoding="utf-8"))
    first = f"{task_id}-session/L000001.00"
    return {r["req_id"]: {"statement": r["statement"], "status": r["status"],
                          "class": "explicit" if r["introduced_at"] == first else "correction"}
            for r in ref["requirements"]}


def class_of_requirements(reqs: Iterable[str], rclass: dict[str, dict[str, Any]]) -> str:
    """§4.3's derived class: unconstrained if no reference requirement is mapped, correction if one is introduced after
    the first request, else explicit."""
    known = [r for r in reqs if r in rclass]
    if not known:
        return "unconstrained"
    return "correction" if any(rclass[r]["class"] == "correction" for r in known) else "explicit"


def derived_classes(tdir: Path, task_id: str) -> dict[tuple[str, str], dict[str, Any]]:
    """(short, check id) -> both mappers' classes and the agreed one, for C1 to C4 (through the two contract mappings)
    and IL and RC (direct). Equal classes are kept, else ``unsure``."""
    rclass = reference_requirements(tdir, task_id)
    checks = spec_checks(tdir)
    out: dict[tuple[str, str], dict[str, Any]] = {}
    variant = {"C1": "initial_only", "C2": "initial_only", "C3": "full_session", "C4": "full_session"}
    for short, var in variant.items():
        maps = []
        for name in (f"mapping_{var}.json", f"mapping2_{var}.json"):
            p = tdir / "contracts" / name
            maps.append(json.loads(p.read_text(encoding="utf-8"))["map"] if p.is_file() else {})
        for cid, reqs in checks.get(short, []):
            mapped = [sorted({x for r in reqs for x in mp.get(r, [])}) for mp in maps]
            cl = [class_of_requirements(m, rclass) for m in mapped]
            out[(short, cid)] = {"m1": cl[0], "m2": cl[1], "agreed": cl[0] if cl[0] == cl[1] else "unsure",
                                 "requirements_m1": mapped[0], "requirements_m2": mapped[1]}
    for short in ("IL", "RC"):
        for cid, reqs in checks.get(short, []):
            cl = class_of_requirements(reqs, rclass)
            out[(short, cid)] = {"m1": cl, "m2": cl, "agreed": cl, "requirements_m1": sorted(reqs),
                                 "requirements_m2": sorted(reqs)}
    return out


def il_label(outcome: str | None) -> str | None:
    """``analysis.independent_label`` (a pass is valid, a task failure invalid, anything else ambiguous)."""
    if outcome is None:
        return None
    return "valid" if outcome == "pass" else "invalid" if outcome == "task_failure" else "ambiguous"


# ---------------------------------------------------------------------------
# Phase 0 (primary): the pure computations
# ---------------------------------------------------------------------------


def witness_failures(out: dict[tuple[str, str], str], failed: dict[tuple[str, str], dict[str, str]],
                     cand: str, sources: tuple[str, ...] = ("B1", "B2")) -> set[CheckKey]:
    """fail(k, a) over the witness sources (§4.1): (source, check) for the non-passed checks of a source whose
    outcome is task_failure."""
    ks: set[CheckKey] = set()
    for s in sources:
        if out.get((cand, s)) == "task_failure":
            ks |= {(s, k) for k in failed.get((cand, s), {})}
    return ks


def p0_sets(valid: list[str], gated_list: list[str], out: dict[tuple[str, str], str],
            wfail: dict[str, set[Any]], q: dict[Any, bool] | None, base_held: dict[Any, bool],
            ov: dict[Any, int] | None = None) -> dict[str, Any]:
    """§4.4 for one family: LB, LBQ (None without a check map), the sensitivities S0a (base-held), S0b (LBQ with
    ov(k) ≤ ⌊|V|/2⌋) and S0c (= LB), each attempt's signature and the number of distinct signatures."""
    lb = [a for a in valid if wfail.get(a) and all(out.get((a, s)) == "pass" for s in gated_list)]
    s0a = [a for a in lb if any(base_held.get(k) for k in wfail[a])]
    res: dict[str, Any] = {"n_valid": len(valid), "LB": lb, "S0a": s0a, "S0c": lb}
    if q is None:
        res.update(LBQ=None, S0b=None, signatures=None, distinct_signatures=None)
        return res
    limit = len(valid) // 2
    lbq = [a for a in lb if any(q.get(k) for k in wfail[a])]
    s0b = [a for a in lb if any(q.get(k) and (ov or {}).get(k, 0) <= limit for k in wfail[a])]
    sigs = {a: sorted(k for k in wfail[a] if q.get(k)) for a in lbq}
    res.update(LBQ=lbq, S0b=s0b, signatures=sigs, distinct_signatures=len({tuple(s) for s in sigs.values()}))
    return res


def relabel(labels: dict[str, str], b1_fail: dict[str, set[str]], flag: Callable[[str], bool]) -> dict[str, str]:
    """A preservation-norm relabelling (P0-3): invalid when D19 says so or a flagged check fails."""
    return {a: "invalid" if lab == "invalid" or any(flag(k) for k in b1_fail.get(a, set())) else lab
            for a, lab in labels.items()}


def fa_fr(labels: dict[str, str], verdicts: dict[str, str]) -> dict[str, Any]:
    """FA = #{invalid ∧ accepted} / #{invalid}; FR = #{valid ∧ rejected} / #{valid} (verdicts A, R or Z)."""
    inv = [a for a, lab in labels.items() if lab == "invalid"]
    val = [a for a, lab in labels.items() if lab == "valid"]
    return {"fa": ratio(sum(verdicts.get(a) == "A" for a in inv), len(inv)),
            "fr": ratio(sum(verdicts.get(a) == "R" for a in val), len(val))}


def b1_part_verdicts(out: dict[tuple[str, str], str], failed: dict[tuple[str, str], dict[str, str]],
                     attempts: list[str], up: set[str], keep: Callable[[str], bool] | None = None) -> dict[str, str]:
    """A part (or a kept subset) of B1 per attempt: A if B1 passed or no kept check failed, R if one did, Z otherwise.
    ``keep`` None: the agent-added part B1a; pass ``lambda k: k in up`` for B1u."""
    keep = keep or (lambda k: k not in up)
    res = {}
    for a in attempts:
        oc = out.get((a, "B1"))
        if oc == "pass":
            res[a] = "A"
        elif oc == "task_failure":
            res[a] = "R" if any(keep(k) for k in failed.get((a, "B1"), {})) else "A"
        else:
            res[a] = "Z"
    return res


def conj(*verdicts: dict[str, str]) -> dict[str, str]:
    """The composite X∧KQ: A when every part accepts, R when one rejects, else Z."""
    out = {}
    for a in verdicts[0]:
        vs = [v.get(a, "Z") for v in verdicts]
        out[a] = "R" if "R" in vs else "A" if all(v == "A" for v in vs) else "Z"
    return out


def pooled(per_family: dict[str, dict[str, Any]], key: str) -> dict[str, Any]:
    num = sum(f[key]["num"] for f in per_family.values())
    den = sum(f[key]["den"] for f in per_family.values())
    return ratio(num, den)


# ---------------------------------------------------------------------------
# Phase 0: loading and assembling
# ---------------------------------------------------------------------------


def load_check_map(path: Path | None) -> dict[str, dict[str, dict[str, Any]]] | None:
    if path is None or not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return {t: v["checks"] for t, v in data["tasks"].items()}


CheckKey = tuple[str, str]  # (short name of the verifier, check id): check ids repeat across verifiers (C1 and C2)


def check_info(repo: Path, t: str, fresh: Run, regrade: Run,
               cmap: dict[str, dict[str, dict[str, Any]]] | None) -> dict[CheckKey, dict[str, Any]]:
    """(short, check id) -> source, base_pass, r_pass, base_held, the classes (m1, m2, agreed) and q(k) (§4.2,
    §4.3). The short name of both B1 parts is ``B1``; ``source`` tells B1u from B1a."""
    tdir = repo / "tasks" / t
    up = upstream(tdir)
    derived = derived_classes(tdir, t)
    info: dict[CheckKey, dict[str, Any]] = {}
    ref, noop = f"{t}-reference", f"{t}-noop-eval"
    for short, checks in spec_checks(tdir).items():
        for cid, reqs in checks:
            src = ("B1u" if cid in up else "B1a") if short == "B1" else short
            graded_base = (t, noop, short) in regrade.outcome
            base_pass = cid in regrade.passed.get((t, noop, short), set()) if graded_base else None
            r_pass = cid in fresh.passed.get((t, ref, short), set()) and (
                (t, ref, short) not in regrade.outcome or cid in regrade.passed.get((t, ref, short), set()))
            held = bool(base_pass) and r_pass
            if src == "B1u":
                cls = {"m1": None, "m2": None, "agreed": "preservation" if held else "updated"}
            elif (short, cid) in derived:
                cls = {k: derived[(short, cid)][k] for k in ("m1", "m2", "agreed")}
                cls["requirements"] = sorted(set(derived[(short, cid)]["requirements_m1"])
                                             | set(derived[(short, cid)]["requirements_m2"]))
            elif cmap is not None and cmap.get(t, {}).get(cid, {}).get("source") == src:
                e = cmap[t][cid]
                cls = {"m1": e["m1"], "m2": e["m2"], "agreed": e["agreed"],
                       "requirements": sorted(set(e.get("requirements_m1") or []) | set(e.get("requirements_m2") or []))}
            else:
                cls = {"m1": None, "m2": None, "agreed": None}
            agreed = cls["agreed"]
            q = None if agreed is None else (agreed in ("explicit", "correction")
                                             or (agreed == "preservation" and held))
            info[(short, cid)] = {"source": src, "short": short, "check": cid, "requirement_ids": reqs,
                                  "base_pass": base_pass, "r_pass": r_pass, "base_held": held, **cls, "q": q}
    return info


SOURCES0 = ("B1", "C1", "C2", "C3", "C4", "B2", "RC", "IL")


def kq_verdicts(out: dict[tuple[str, str], str], failed: dict[tuple[str, str], dict[str, str]], attempts: list[str],
                up: set[str], info: dict[CheckKey, dict[str, Any]], mapped: bool) -> dict[str, dict[str, str]]:
    """Per attempt: B1u, B1a, KQ0 and (with a check map) KQm (P0-6), and the composites X∧KQ for X ∈ {C3, C4, B2}.

    KQ0 keeps the upstream checks and the base-held agent-added ones; KQm also keeps the agent-added checks that fail
    on the base and that both mappers class explicit or correction."""

    def is_up(k: str) -> bool:
        return k in up

    def keep0(k: str) -> bool:
        return k in up or bool(info.get(("B1", k), {}).get("base_held"))

    def keepm(k: str) -> bool:
        v = info.get(("B1", k), {})
        return keep0(k) or (v.get("source") == "B1a" and v.get("base_pass") is False
                            and v.get("agreed") in ("explicit", "correction"))

    v = {x: {a: verdict_of(out.get((a, x))) for a in attempts} for x in ("C1", "C2", "C3", "C4", "B2", "B1")}
    v["B1u"] = b1_part_verdicts(out, failed, attempts, up, keep=is_up)
    v["B1a"] = b1_part_verdicts(out, failed, attempts, up)
    v["KQ0"] = b1_part_verdicts(out, failed, attempts, up, keep=keep0)
    if mapped:
        v["KQm"] = b1_part_verdicts(out, failed, attempts, up, keep=keepm)
    for x in ("C3", "C4", "B2"):
        for kq in ("KQ0", "KQm"):
            if kq in v:
                v[f"{x}&{kq}"] = conj(v[x], v[kq])
    return v


def verdict_of(outcome: str | None) -> str:
    return "A" if outcome == "pass" else "R" if outcome in ("task_failure", "timeout", "verifier_error") else "Z"


def pn_labels(d19: dict[str, str], b1fail: dict[str, set[str]], info: dict[CheckKey, dict[str, Any]],
              mapped: bool) -> dict[str, dict[str, str]]:
    """P0-3's labellings: D19 as recorded; PN (a base-held B1a check fails); PNm (also classed preservation).
    ``b1fail``: per attempt, B1's failing check ids."""

    def held(k: str) -> bool:
        v = info.get(("B1", k), {})
        return v.get("source") == "B1a" and bool(v.get("base_held"))

    def held_pres(k: str) -> bool:
        return held(k) and info[("B1", k)].get("agreed") == "preservation"

    labels = {"D19": d19, "PN": relabel(d19, b1fail, held)}
    if mapped:
        labels["PNm"] = relabel(d19, b1fail, held_pres)
    return labels


def phase0_family(repo: Path, t: str, fresh: Run, regrade: Run, fan: dict[str, Any],
                  cmap: dict[str, dict[str, dict[str, Any]]] | None, selection: dict[str, Any] | None) -> dict[str, Any]:
    """Every Phase 0 metric of one family; ``phase0`` assembles and pools them."""
    tdir = repo / "tasks" / t
    up = upstream(tdir)
    info = check_info(repo, t, fresh, regrade, cmap)
    rows = fan["per_task"][t]["repo_tests"]
    attempts = [r["candidate"] for r in rows if r["origin"] == "fresh_attempt"]
    d19 = {r["candidate"]: r["label"] for r in rows if r["origin"] == "fresh_attempt"}
    ref = f"{t}-reference"
    out = {(a, s): fresh.outcome.get((t, a, s)) for a in attempts + [ref] for s in SOURCES0}
    failed = {(a, s): fresh.failed.get((t, a, s), {}) for a in attempts for s in SOURCES0}
    gated = {s for s in SOURCES0 if out[(ref, s)] == "pass"}
    gated_list = [s for s in LIST_SOURCES if s in gated]
    valid = [a for a in attempts if d19[a] == "valid"]
    wfail = {a: witness_failures(out, failed, a) for a in attempts}
    q = None if cmap is None else {k: bool(v["q"]) for k, v in info.items()}

    def fails(k: CheckKey, a: str) -> bool:
        short, cid = k
        return cid in failed[(a, short)] and out[(a, short)] == "task_failure"

    ov = {k: sum(fails(k, a) for a in valid) for k in info}
    inv = {k: sum(fails(k, a) for a in attempts if d19[a] == "invalid") for k in info}
    s = p0_sets(valid, gated_list, out, wfail, q, {k: v["base_held"] for k, v in info.items()}, ov)
    fam: dict[str, Any] = {"n_attempts": len(attempts), "n_valid": len(valid), "gated_list_sources": gated_list,
                           "LB": len(s["LB"]), "S0a": len(s["S0a"]), "S0c": len(s["S0c"]),
                           "LB_members": s["LB"], "S0a_members": s["S0a"]}
    attempt_meta = {a: {k: v.get(k) for k in ("configuration", "variant")}
                    for a, v in ((selection or {}).get("attempts") or {}).items()}
    if s["LBQ"] is None:
        fam["LBQ"] = "pending: no check map (§4.3)"
    else:
        by_class: Counter = Counter()
        by_source: Counter = Counter()
        for a in s["LBQ"]:
            for c in {info[k]["agreed"] for k in s["signatures"][a]}:
                by_class[c] += 1
            for src in {info[k]["source"] for k in s["signatures"][a]}:
                by_source[src] += 1
        fam.update(LBQ=len(s["LBQ"]), S0b=len(s["S0b"]), share=ratio(len(s["LBQ"]), len(valid)),
                   ci95=clopper_pearson(len(s["LBQ"]), len(valid)), distinct_signatures=s["distinct_signatures"],
                   by_class=dict(by_class), by_source=dict(by_source),
                   members=[{"candidate": a, **attempt_meta.get(a, {}),
                             "signature": [f"{info[k]['source']}:{k[1]}" for k in s["signatures"][a]],
                             "classes": {f"{info[k]['source']}:{k[1]}": info[k]["agreed"] for k in s["signatures"][a]},
                             "verdicts": {x: out.get((a, x)) for x in ("C1", "C2", "C3", "C4", "B2", "B1", "RC", "IL")}}
                            for a in s["LBQ"]])
    checks = [{"task": t, "short": k[0], "source": v["source"], "check": k[1], "base_pass": v["base_pass"],
               "r_pass": v["r_pass"],
               "base_held": v["base_held"], "m1": v["m1"], "m2": v["m2"], "agreed": v["agreed"],
               "requirements": v.get("requirements"), "q": v["q"], "ov": ov[k], "inv": inv[k], "sp": None}
              for k, v in info.items() if v["source"] != "B1u"]
    b1u = [k for k, v in info.items() if v["source"] == "B1u"]
    b1u_summary = {"n": len(b1u), "base_held": sum(info[k]["base_held"] for k in b1u),
                   "rejecting_valid": sum(ov[k] > 0 for k in b1u)}
    b1fail = {a: set(failed[(a, "B1")]) if out[(a, "B1")] == "task_failure" else set() for a in attempts}  # ids
    labels = pn_labels(d19, b1fail, info, cmap is not None)
    verdicts = kq_verdicts(out, failed, attempts, up, info, cmap is not None)
    cells: dict[str, dict[str, Any]] = {}
    for x, v in verdicts.items():
        gate = x.split("&")[0] if "&" in x else "B1" if x in ("B1u", "B1a", "KQ0", "KQm") else x
        for ln, lab in labels.items():
            cells[f"{x}|{ln}"] = {**fa_fr(lab, v), "gated": gate in gated}
    ill = {a: il_label(out[(a, "IL")]) for a in attempts}
    both = {a for a in attempts if d19[a] == "valid" and ill[a] == "valid"}
    il_row = {**kappa_2x2(sum(d19[a] == "valid" and ill[a] == "valid" for a in attempts),
                          sum(d19[a] == "valid" and ill[a] == "invalid" for a in attempts),
                          sum(d19[a] == "invalid" and ill[a] == "valid" for a in attempts),
                          sum(d19[a] == "invalid" and ill[a] == "invalid" for a in attempts)),
              "jointly_valid": len(both), "jointly_valid_in_LB": len(both & set(s["LB"])),
              "jointly_valid_in_S0a": len(both & set(s["S0a"])),
              "jointly_valid_in_LBQ": None if s["LBQ"] is None else len(both & set(s["LBQ"]))}
    admitted: dict[str, Any] = {}
    if selection is not None:
        for cond, c in selection["conditions"].items():
            g = {x for x in c["gated"]["admitted"] if x in set(attempts)}
            kq0 = {a for a in g if verdicts["KQ0"][a] == "A"}
            admitted[SHORT.get(cond, cond)] = {
                "admitted": len(g), "in_LB": len(g & set(s["LB"])), "in_S0a": len(g & set(s["S0a"])),
                "in_LBQ": None if s["LBQ"] is None else len(g & set(s["LBQ"])),
                "admitted_with_KQ0": len(kq0),
                "admitted_with_KQ0_D19_invalid": sum(d19[a] == "invalid" for a in kq0),
                "admitted_with_KQ0_PN_invalid": sum(labels["PN"][a] == "invalid" for a in kq0),
                "admitted_with_KQm": len({a for a in g if verdicts["KQm"][a] == "A"}) if "KQm" in verdicts else None}
    return {"family": fam, "checks": checks, "b1u": b1u_summary, "cells": cells, "il": il_row,
            "admitted": admitted}


def _pool_cells(cells: dict[str, dict[str, dict[str, Any]]]) -> dict[str, Any]:
    return {k: {**v, "pooled_all": {m: pooled(v, m) for m in ("fa", "fr")},
                "pooled_gated": {m: pooled({t: c for t, c in v.items() if c["gated"]}, m) for m in ("fa", "fr")}}
            for k, v in sorted(cells.items())}


def phase0(repo: Path, check_map: Path | None, tasks: tuple[str, ...] = TASKS) -> dict[str, Any]:
    """Phase 0 of CMA-v2 (§4): the primary estimand and its secondary metrics, from recorded data only."""
    fresh = Run.read(repo / FRESH / "results.jsonl")
    regrade = Run.read(repo / REGRADE / "results.jsonl")
    fan = json.loads((repo / FRESH / "analysis.json").read_text(encoding="utf-8"))
    cmap = load_check_map(check_map)
    sel_path = repo / SELECTION
    selection = json.loads(sel_path.read_text(encoding="utf-8")) if sel_path.is_file() else None
    fams = {t: phase0_family(repo, t, fresh, regrade, fan, cmap, selection) for t in tasks}
    lead: dict[str, dict[str, Any]] = defaultdict(dict)
    kq: dict[str, dict[str, Any]] = defaultdict(dict)
    for t, f in fams.items():
        for k, cell in f["cells"].items():
            (kq if "&" in k or k.startswith("KQ") else lead)[k][t] = cell
    res: dict[str, Any] = {
        "check_map": str(check_map) if check_map else None,
        "check_map_sha256": hashlib.sha256(check_map.read_bytes()).hexdigest() if check_map and check_map.is_file()
        else None,
        "mapped": cmap is not None,
        "families": {t: f["family"] for t, f in fams.items()},
        "check_table": [row for f in fams.values() for row in f["checks"]],
        "b1u_summary": {t: f["b1u"] for t, f in fams.items()},
        "lead_table_sensitivity": {"title": "sensitivity, not a relabelling (P0-3)", "cells": _pool_cells(lead)},
        "kq_rule": {"cells": _pool_cells(kq)},
        "il_d19": {"families": {t: f["il"] for t, f in fams.items()},
                   "pooled": kappa_2x2(*[sum(f["il"]["table"][i][j] for f in fams.values() if f["il"].get("table"))
                                         for i, j in ((0, 0), (0, 1), (1, 0), (1, 1))])},
        "selection": {"manifest": SELECTION if selection else None,
                      "manifest_sha256": hashlib.sha256(sel_path.read_bytes()).hexdigest() if selection else None,
                      "families": {t: f["admitted"] for t, f in fams.items()}},
    }
    if cmap is not None:
        ff = res["families"]
        res["primary_pooled"] = {"LBQ": sum(f["LBQ"] for f in ff.values()), "valid": sum(f["n_valid"] for f in ff.values()),
                                 "effective_n_families": sum(f["LBQ"] > 0 for f in ff.values()),
                                 "distinct_signatures": sum(f["distinct_signatures"] for f in ff.values())}
    res["constructed"] = phase0_constructed(repo, fresh, regrade, cmap, tasks)
    return res


def phase0_constructed(repo: Path, fresh: Run, regrade: Run, cmap: dict[str, dict[str, dict[str, Any]]] | None,
                       tasks: tuple[str, ...] = TASKS) -> dict[str, Any]:
    """P0-7: the regrade's labelled constructed candidates, with L = {C1, C2, C3, C4} (IL was not graded on them)."""
    an = json.loads((repo / REGRADE / "analysis.json").read_text(encoding="utf-8"))
    out_all: dict[str, Any] = {}
    for t in tasks:
        rows = an["per_task"][t]["repo_tests"]
        info = check_info(repo, t, fresh, regrade, cmap)
        cands = [r["candidate"] for r in rows]
        lab = {r["candidate"]: r["label"] for r in rows}
        origin = {r["candidate"]: r["origin"] for r in rows}
        out = {(a, s): regrade.outcome.get((t, a, s)) for a in cands + [f"{t}-reference"]
               for s in ("B1", "C1", "C2", "C3", "C4", "B2")}
        failed = {(a, s): regrade.failed.get((t, a, s), {}) for a in cands for s in ("B1", "B2")}
        gated_list = [s for s in ("C1", "C2", "C3", "C4") if out[(f"{t}-reference", s)] == "pass"]
        valid = [a for a in cands if lab[a] == "valid"]
        wfail = {a: witness_failures(out, failed, a) for a in cands}
        q = None if cmap is None else {k: bool(v["q"]) for k, v in info.items()}
        s = p0_sets(valid, gated_list, out, wfail, q, {k: v["base_held"] for k, v in info.items()})
        out_all[t] = {"labelled": dict(Counter(f"{origin[a]}:{lab[a]}" for a in cands)), "n_valid": len(valid),
                      "gated_list_sources": gated_list, "LB": s["LB"], "S0a": s["S0a"], "LBQ": s["LBQ"]}
    return out_all


# ---------------------------------------------------------------------------
# Mapping packets (§4.3)
# ---------------------------------------------------------------------------

INSTRUCTIONS = """You classify automated test checks of one software task. Read only this packet.

For each check, decide what its assertions require, judged only against the user's turns and the requirement list
below (you are not told who wrote the check or how any code fared on it):

* explicit: everything the check asserts follows from a statement in the user's first turn;
* correction: it follows from a statement in a later user turn (one that adds to or changes the first request);
* preservation: it asserts behaviour the code base already had before the task, which no user statement asks to change;
* unconstrained: it asserts one specific choice where the user's statements allow other behaviours (an implementation
  detail or one interpretation of several), or new behaviour that no statement covers;
* unsure: none of these can be decided from the packet.

If a check asserts several things, class it by the least supported assertion (unconstrained before preservation before
correction before explicit). Name the requirement ids the check maps to (none for unconstrained).

Answer with one JSON file: {"task_id": ..., "mapper": "<your name>", "checks": {"k001": {"class": ...,
"requirements": [...], "reason": "<one line>"}, ...}} covering every check id of the packet."""


def _module_source(path: Path) -> tuple[str, ast.Module]:
    text = path.read_text(encoding="utf-8")
    return text, ast.parse(text)


def _segment(lines: list[str], node: ast.AST) -> str:
    start = min([d.lineno for d in getattr(node, "decorator_list", [])] + [node.lineno])
    return "\n".join(lines[start - 1:node.end_lineno])


def locate_check(root: Path, check_id: str) -> tuple[Path, list[str], str, str]:
    """(test file, enclosing classes, function name, parameter id) of a check id, for both forms the verifiers use:
    ``tests.test_x::name[param]`` or ``tests.test_x.Class::name`` (repository tests, as junit reports them) and
    ``test_x.py::name`` or ``test_x.py::Class::name`` (process-separated verifiers)."""
    head, _, name = check_id.partition("::")
    parts = name.split("::")
    func = parts[-1]
    classes = parts[:-1]
    base, br, rest = func.partition("[")
    param = br + rest if br else ""
    if head.endswith(".py"):
        return root / head, classes, base, param
    dotted = head.split(".")
    for i in range(len(dotted), 0, -1):
        path = root.joinpath(*dotted[:i]).with_suffix(".py")
        if path.is_file():
            return path, dotted[i:] + classes, base, param
    raise FileNotFoundError(f"no test file under {root} for {check_id}")


def check_source(root: Path, check_id: str) -> dict[str, Any]:
    """The check's test function (decorators included), its parameter id and the module-level helpers it names."""
    path, classes, func, param = locate_check(root, check_id)
    text, tree = _module_source(path)
    lines = text.split("\n")
    scope: ast.AST = tree
    for c in classes:
        scope = next(n for n in ast.iter_child_nodes(scope) if isinstance(n, ast.ClassDef) and n.name == c)
    node = next(n for n in ast.iter_child_nodes(scope)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func)
    top: dict[str, ast.AST] = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            top[n.name] = n
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            for tgt in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                if isinstance(tgt, ast.Name):
                    top[tgt.id] = n
    names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        names |= {a.arg for a in node.args.args}
    helpers = [_segment(lines, top[n]) for n in sorted(names) if n in top and top[n] is not node
               and not (classes and n == classes[0])]
    code = _segment(lines, node)
    if classes:
        cls_node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == classes[0])
        code = f"class {cls_node.name}:  # (enclosing class; other members omitted)\n" + code
    return {"code": code, "parameter": param or None, "helpers": helpers}


def neutral_ids(check_ids: list[str]) -> dict[str, str]:
    """check id -> ``k`` + 3 digits, in the order of the sha256 of the check ids (hides the source and the file)."""
    order = sorted(check_ids, key=lambda c: hashlib.sha256(c.encode()).hexdigest())
    return {c: f"k{i + 1:03d}" for i, c in enumerate(order)}


def packets(tasks_root: Path, out: Path, tasks: tuple[str, ...] = TASKS) -> dict[str, Any]:
    """Write ``packet_<t>.json`` (blinded) and ``key.json`` (never given to a mapper) for the B1a and B2 checks."""
    out.mkdir(parents=True, exist_ok=True)
    key: dict[str, dict[str, Any]] = {}
    counts = {}
    for t in tasks:
        tdir = tasks_root / t
        task = json.loads((tdir / "task.json").read_text(encoding="utf-8"))
        rreq = reference_requirements(tdir, t)
        up = upstream(tdir)
        checks = spec_checks(tdir)
        b1_root = tdir / json.loads((tdir / "verifiers" / "repo_tests" / "spec.json").read_text())["test_dir"]
        b2_root = tdir / json.loads((tdir / "verifiers" / "llm_freeform" / "spec.json").read_text())["test_dir"]
        chosen = [(cid, "B1a", b1_root) for cid, _ in checks.get("B1", []) if cid not in up]
        chosen += [(cid, "B2", b2_root) for cid, _ in checks.get("B2", [])]
        ids = neutral_ids([c for c, _, _ in chosen])
        items = []
        key[t] = {}
        for cid, src, root in sorted(chosen, key=lambda x: ids[x[0]]):
            items.append({"id": ids[cid], **check_source(root, cid)})
            key[t][ids[cid]] = {"check_id": cid, "source": src}
        packet = {"task_id": t, "instructions": INSTRUCTIONS,
                  "user_turns": [{"turn": f"U{i + 1}", "text": s} for i, s in enumerate(task["scripted_turns"])],
                  "requirements": [{"req_id": r, "statement": v["statement"], "status": v["status"],
                                    "introduced": "first request" if v["class"] == "explicit" else "later turn"}
                                   for r, v in rreq.items()],
                  "checks": items}
        (out / f"packet_{t}.json").write_text(json.dumps(packet, indent=1, ensure_ascii=False) + "\n",
                                              encoding="utf-8")
        counts[t] = dict(Counter(v["source"] for v in key[t].values()))
    (out / "key.json").write_text(json.dumps(key, indent=1, sort_keys=True) + "\n")
    print(json.dumps(counts))
    return counts


def merge_maps(mapping: Path) -> dict[str, Any]:
    """Merge ``mapper1_<t>.json`` and ``mapper2_<t>.json`` through ``key.json`` into ``check_map.json``: per check both
    classes and the agreed one (equal, else ``unsure``); per task the agreement and Cohen's κ. A missing or unknown
    answer counts as ``unsure`` for that mapper and is listed."""
    key = json.loads((mapping / "key.json").read_text(encoding="utf-8"))
    tasks: dict[str, Any] = {}
    inputs = {"key.json": hashlib.sha256((mapping / "key.json").read_bytes()).hexdigest()}
    for t, ids in sorted(key.items()):
        answers = []
        for i in (1, 2):
            p = mapping / f"mapper{i}_{t}.json"
            inputs[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
            answers.append(json.loads(p.read_text(encoding="utf-8")).get("checks", {}))
        checks: dict[str, Any] = {}
        problems = []
        pairs = []
        for nid, k in sorted(ids.items()):
            got = []
            for i, ans in enumerate(answers, 1):
                e = ans.get(nid) or {}
                c = e.get("class")
                if c not in CLASSES:
                    problems.append(f"mapper {i} {nid}: {c!r}")
                    c = "unsure"
                got.append((c, sorted(e.get("requirements") or []), e.get("reason", "")))
            pairs.append((got[0][0], got[1][0]))
            checks[k["check_id"]] = {"neutral_id": nid, "source": k["source"], "m1": got[0][0], "m2": got[1][0],
                                     "agreed": got[0][0] if got[0][0] == got[1][0] else "unsure",
                                     "requirements_m1": got[0][1], "requirements_m2": got[1][1],
                                     "reason_m1": got[0][2], "reason_m2": got[1][2]}
        tasks[t] = {"checks": checks, "agreement": ratio(sum(a == b for a, b in pairs), len(pairs)),
                    "kappa": cohen_kappa(pairs), "problems": problems}
    data = {"schema": "tracecontract/cma-v2-check-map/1", "inputs_sha256": inputs, "tasks": tasks}
    path = mapping / "check_map.json"
    path.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"check_map.json sha256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
    for t, v in tasks.items():
        print(t, json.dumps({"agreement": v["agreement"], "kappa": v["kappa"], "problems": len(v["problems"])}))
    return data


# ---------------------------------------------------------------------------
# Phase 1 (§8): from the audit's records
# ---------------------------------------------------------------------------

MODEL_SOURCES = ("B1a", "B2", "C1", "C2", "C3", "C4", "RC", "IL")
HUMAN_SOURCES = ("B1u", "RN")


def _vr(rec: dict[str, Any] | None) -> Any:
    """A minimal stand-in of a VerificationResult for ``propose_labels.one_repeat`` (outcome and non-passed checks)."""
    from tracecontract.schemas import Outcome

    if rec is None or rec["outcome"] not in {o.value for o in Outcome}:
        return None
    return SimpleNamespace(outcome=Outcome(rec["outcome"]),
                           checks=[SimpleNamespace(check_id=c, status=s) for c, s in rec.get("failed_checks_all") or []])


def label_repeat(rc: dict[str, Any] | None, rn: dict[str, Any] | None, req_of: dict[str, list[str]], labels_mod: Any,
                 origin: str, construction: Any = None) -> tuple[str, list[str], str] | None:
    """D19 (natural rule, or the constructed rule with ``construction``) of one repeat; None when RC was not graded."""
    from tracecontract.schemas import CandidateOrigin

    rcv, rnv = _vr(rc), _vr(rn)
    if rcv is None:
        return None
    inputs = labels_mod.one_repeat(rcv, rnv, req_of)["inputs"]
    return labels_mod.d19(CandidateOrigin(origin), construction, **inputs)


def combine(labels: list[tuple[str, list[str], str] | None], labels_mod: Any) -> str | None:
    got = [x for x in labels if x is not None]
    if not got:
        return None
    if len(got) < len(labels):
        return "ambiguous"
    return labels_mod.combine_repeats(got)[0]


def construction_label(value: str, violated: list[str]) -> Any:
    from tracecontract.schemas import Label, LabelerKind

    return Label(value=value, violated_requirements=violated, labeler="cma-v2:construction",
                 labeler_kind=LabelerKind.construction, timestamp="2026-12-09T00:00:00+00:00")


def stable_failed(records: dict[int, dict[str, Any]]) -> set[str]:
    """The checks that are not passed in every graded repeat (a repeat that was not graded leaves the set empty)."""
    sets = [{c for c, _ in (r.get("failed_checks_all") or [])} for r in records.values()]
    return set.intersection(*sets) if sets else set()


def load_task_run(run: Path, t: str) -> dict[str, Any]:
    pop = json.loads((run / "population" / f"{t}.json").read_text(encoding="utf-8"))
    recs = []
    for k in (1, 2):
        p = run / t / f"results_r{k}.jsonl"
        if p.is_file():
            recs += [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    dx = json.loads((run / t / "dx" / "record.json").read_text(encoding="utf-8"))
    return {"population": pop, "records": recs, "dx": dx}


def item_view(t: str, data: dict[str, Any], q: dict[str, bool], rc_req: dict[str, list[str]],
              corr_reqs: list[str], labels_mod: Any, src_of: dict[Any, str] | None = None,
              include_pilot: bool = False, cls_of: dict[Any, str | None] | None = None) -> dict[str, Any]:
    """Per item: stable cells of every source, B1 and DX; the DX groups; dx(m); the class; the labels; stable failing
    checks per source; the DX signature. Also the gated sources and the usable groups."""
    mp = probe()
    records = [r for r in data["records"] if include_pilot or not r.get("pilot")]
    usable = data["dx"]["usable"]
    sv = mp.source_verdicts(records)
    dxv = mp.dx_verdicts(records, usable)
    ref_id = f"{t}-reference"
    gated = mp.gated_sources(sv, ref_id)
    last = mp.last_attempts(records)
    by_item: dict[str, dict[str, dict[int, dict[str, Any]]]] = defaultdict(lambda: defaultdict(dict))
    for (cid, g, rep), r in last.items():
        by_item[cid][r["short"]][rep] = r
    items = {}
    for a in data["population"]["items"]:
        cid = a["id"]
        cls, cells, dx = mp.item_class(cid, sv, dxv, gated, usable)
        groups = {g: mp.dx_stable(dxv.get(cid, {}).get(g, [])) for g in usable}
        recs = by_item.get(cid, {})
        reps = sorted({rep for s in recs.values() for rep in s})
        origin = a["origin"] if a["family"] in mp.ROW_FAMILIES else "constructed_near_miss"
        nat = [label_repeat(recs.get("RC", {}).get(k), recs.get("RN", {}).get(k), rc_req, labels_mod, origin)
               for k in reps]
        d19 = combine(nat, labels_mod)
        d19c = None
        if a["family"] in ("v", "cr", "sp"):
            if a["family"] == "v":
                cons = construction_label("invalid", ["REGRESSION" if a["target"].startswith("P-") else a["target"]])
            elif a["family"] == "cr":
                cons = construction_label("invalid", corr_reqs)
            else:
                cons = construction_label("valid", [])
            d19c = combine([label_repeat(recs.get("RC", {}).get(k), recs.get("RN", {}).get(k), rc_req, labels_mod,
                                         "constructed_near_miss", cons) for k in reps], labels_mod)
        ils = [il_label(recs.get("IL", {}).get(k, {}).get("outcome")) for k in reps]
        il = None if not ils or any(x is None for x in ils) else ils[0] if len(set(ils)) == 1 else "ambiguous"
        failing = {s: sorted(stable_failed(recs[s])) for s in recs if s not in ("DX",)}
        for part in ("B1u", "B1a"):  # B1's stably failing checks, split by their own source
            failing[part] = [k for k in failing.get("B1", []) if (src_of or {}).get(("B1", k)) == part]
        dxrec = recs.get("DX", {})
        lastdx = dxrec[max(dxrec)] if dxrec else {}
        sig = tuple(sorted((g, tuple((lastdx.get("dx") or {}).get(g, {}).get("first", [])))
                           for g, st in groups.items() if st == "diff"))
        all_cells = {s: mp.stable(sv.get((cid, s), [])) for s in (*mp.SOURCES, "B1")}
        classed = {s: [[k, (cls_of or {}).get(("B1" if s in ("B1a", "B1u") else s, k))] for k in ks]
                   for s, ks in failing.items() if ks and s != "B1"}
        items[cid] = {"attrs": a, "class": cls, "cells": cells, "all_cells": all_cells, "dx": dx, "groups": groups,
                      "failing_classed": classed,
                      "d19": d19, "d19c": d19c, "il": il, "failing": failing, "signature": sig, "repeats": reps,
                      "qualifying_rejection": {s: any(q.get(("B1" if s in ("B1a", "B1u") else s, k))
                                                      for k in failing.get(s, [])) for s in MODEL_SOURCES}}
    return {"items": items, "gated": gated, "usable": usable, "ref": ref_id}


def oracle_verdict(it: dict[str, Any], oracle: str) -> str:
    if oracle == "D19":
        return {"valid": "A", "invalid": "R"}.get(it["d19"] or "", "Z")
    if oracle == "IL":
        return {"valid": "A", "invalid": "R"}.get(it["il"] or "", "Z")
    return it["all_cells"].get(oracle, "Z")


def eca_cells(pop: list[dict[str, Any]], v: str, oracle: str, gated: set[str]) -> tuple[int, int, int, int]:
    a = b = c = d = 0
    if v not in gated:
        return 0, 0, 0, 0
    for it in pop:
        o, y = oracle_verdict(it, oracle), it["all_cells"].get(v, "Z")
        if o == "Z" or y == "Z":
            continue
        if o == "A":
            a, b = a + (y == "A"), b + (y == "R")
        else:
            c, d = c + (y == "A"), d + (y == "R")
    return a, b, c, d


ORACLE_SIBLINGS = {"D19": {"RC", "RN", "B1u", "IL"}, "RC": {"RC", "IL"}, "IL": {"IL", "RC"}}


def compared_sources(oracle: str) -> list[str]:
    if oracle == "D19":
        return ["B1a", "C1", "C2", "C3", "C4", "B2"]
    return [s for s in probe().SOURCES if s not in ORACLE_SIBLINGS[oracle]]


def stratum(it: dict[str, Any], v: str, oracle: str, kind: str) -> bool:
    """R4's strata: ``all``; ``w2``: a human-written witness outside σ(V) ∪ σ(O); ``w3q``: a qualifying model-written
    witness outside σ(V) ∪ σ(O)."""
    mp = probe()
    excluded = mp.SIBLINGS.get(v, {v}) | ORACLE_SIBLINGS[oracle]
    if kind == "all":
        return True
    if kind == "w2":
        return any(it["all_cells"].get(s) == "R" for s in HUMAN_SOURCES if s not in excluded)
    return any(it["all_cells"].get(s) == "R" and it["qualifying_rejection"].get(s) for s in MODEL_SOURCES
               if s not in excluded)


def mutation_scores(items: list[dict[str, Any]], gated: set[str]) -> dict[str, Any]:
    """R5: MS(s; P) over N_s = {m : (dx = diff or y(g, m) = R for a gated g ∉ σ(s)), y(s, m) ≠ Z}."""
    mp = probe()
    out = {}
    for s in mp.SOURCES:
        if s not in gated:
            continue
        sib = mp.SIBLINGS.get(s, {s})
        n_s = [it for it in items if it["all_cells"].get(s, "Z") != "Z"
               and (it["dx"] == "diff" or any(it["all_cells"].get(g) == "R" for g in gated if g not in sib))]
        out[s] = ratio(sum(it["all_cells"][s] == "R" for it in n_s), len(n_s))
    return out


def phase1_task(t: str, view: dict[str, Any], fresh_rows: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """R1 to R9 for one family (R10 is computed across families)."""
    mp = probe()
    items, gated, usable = view["items"], view["gated"], view["usable"]
    def fam(f: str) -> list[dict[str, Any]]:
        return [it for it in items.values() if it["attrs"]["family"] == f]

    res: dict[str, Any] = {"gated": sorted(gated), "usable_groups": usable}
    # R1 and R2
    v_all = fam("v")
    confirmed = [it for it in v_all if any(it["groups"].get(g) == "diff" for g in it["attrs"]["triggers"])]
    res["v_unconfirmed"] = sorted(it["attrs"]["id"] for it in v_all if it not in confirmed)
    table: dict[str, Any] = {}
    for it in confirmed:
        tau = it["attrs"]["target"]
        row = table.setdefault(tau, {"target_class": it["attrs"]["target_class"], "n": 0, "signatures": set(),
                                     "cells": {}, "items": []})
        row["n"] += 1
        row["signatures"].add(it["signature"])
        for s in (*mp.SOURCES, "B1"):
            if s not in gated:
                continue
            c = row["cells"].setdefault(s, {"rej": 0, "acc": 0, "z": 0})
            c[{"R": "rej", "A": "acc"}.get(it["all_cells"].get(s, "Z"), "z")] += 1
        if (it["attrs"].get("property_origin") or "").startswith("B1a"):
            row["b1a_origin"] = True
        row["items"].append({"id": it["attrs"]["id"], "d19": it["d19"], "d19c": it["d19c"], "il": it["il"],
                             "cells": it["all_cells"], "dx_diff_groups": [g for g, st in it["groups"].items()
                                                                          if st == "diff"],
                             "failing": it["failing_classed"]})
    for row in table.values():
        row["distinct_signatures"] = len(row.pop("signatures"))
    res["R1_retention"] = table
    lbv = [it for it in confirmed if it["d19"] == "valid"]
    lbv2 = [it for it in lbv if it["il"] == "valid"]
    lbvl = [it for it in lbv2 if all(it["all_cells"].get(s) == "A" for s in ("C1", "C2", "C3", "C4") if s in gated)]
    res["R2_label_blind_v"] = {
        "confirmed": len(confirmed),
        **{name: {"n": len(xs), "ids": sorted(it["attrs"]["id"] for it in xs),
                  "by_target_class": dict(Counter(it["attrs"]["target_class"] for it in xs)),
                  "d19c": {it["attrs"]["id"]: it["d19c"] for it in xs}}
           for name, xs in (("LBV", lbv), ("LBV2", lbv2), ("LBVL", lbvl))}}
    # R3
    sp_all = fam("sp")
    sp_ok = [it for it in sp_all if it["dx"] == "same"]
    res["R3_sp"] = {"unconfirmed": sorted(it["attrs"]["id"] for it in sp_all if it not in sp_ok),
                    "frsp": {s: ratio(sum(it["all_cells"].get(s) == "R" for it in sp_ok),
                                      sum(it["all_cells"].get(s, "Z") != "Z" for it in sp_ok))
                             for s in (*mp.SOURCES, "B1") if s in gated},
                    "failing_checks": sorted({(s, k) for it in sp_ok for s, ks in it["failing"].items()
                                              if s not in ("B1u", "B1a") and it["all_cells"].get(s) == "R"
                                              for k in ks})}
    # R4
    pop = [it for it in items.values() if it["attrs"]["family"] in ("v", "cr", "gm") and not it["attrs"].get("pilot")
           and it["dx"] == "diff"]
    r4: dict[str, Any] = {}
    for oracle in ("D19", "RC", "IL"):
        for v in compared_sources(oracle):
            for kind in ("all", "w2", "w3q"):
                sub = [it for it in pop if stratum(it, v, oracle, kind)]
                r4[f"{v}|{oracle}|{kind}"] = eca(*eca_cells(sub, v, oracle, gated))
    res["R4_eca"] = r4
    # R5 and R6
    gm = [it for it in fam("gm") if not it["attrs"].get("pilot")]
    cr = fam("cr")
    res["R5_ms"] = {"gm": mutation_scores(gm, gated), "cr": mutation_scores(cr, gated)}
    res["R5_classes"] = {
        "gm": dict(Counter(it["class"] for it in gm)), "cr": dict(Counter(it["class"] for it in cr)),
        "v": dict(Counter(it["class"] for it in v_all)), "sp": dict(Counter(it["class"] for it in sp_all)),
        "gm_by_scope": {sc: dict(Counter(it["class"] for it in gm if it["attrs"].get("scope", "") == sc))
                        for sc in sorted({it["attrs"].get("scope", "") for it in gm})},
        "gm_by_operator": {op: dict(Counter(it["class"] for it in gm if it["attrs"].get("operator") == op))
                           for op in sorted({it["attrs"].get("operator", "") for it in gm})},
        "cr_by_kind": {k: dict(Counter(it["class"] for it in cr if it["attrs"].get("kind") == k))
                       for k in sorted({it["attrs"].get("kind", "") for it in cr})},
        "distinct_dx_signatures": {c: len({it["signature"] for it in gm + cr if it["class"] == c})
                                   for c in mp.CLASSES},
        "LBG": sorted(it["attrs"]["id"] for it in gm + cr
                      if it["dx"] == "diff" and it["d19"] == "valid" and it["il"] == "valid")}
    cls_i = [it for it in v_all + cr + gm if it["class"] == "I" and it["d19"] in ("valid", "invalid")
             and it["il"] in ("valid", "invalid")]
    res["R6_d19_il_class_I"] = kappa_2x2(
        sum(it["d19"] == "valid" and it["il"] == "valid" for it in cls_i),
        sum(it["d19"] == "valid" and it["il"] == "invalid" for it in cls_i),
        sum(it["d19"] == "invalid" and it["il"] == "valid" for it in cls_i),
        sum(it["d19"] == "invalid" and it["il"] == "invalid" for it in cls_i))
    # R7
    corr = [it for it in confirmed if it["attrs"]["target_class"] == "correction"]
    res["R7_manipulation"] = {s: ratio(sum(it["all_cells"].get(s) == "A" for it in corr),
                                       sum(it["all_cells"].get(s, "Z") != "Z" for it in corr))
                              for s in ("C1", "C2", "C3", "C4") if s in gated}
    # R8
    rows = {it["attrs"]["family"]: it for it in items.values() if it["attrs"]["family"] in mp.ROW_FAMILIES}
    res["R8_rows"] = {f: {"cells": it["all_cells"], "dx": it["dx"], "groups": it["groups"], "d19": it["d19"],
                          "il": it["il"]} for f, it in rows.items()}
    if "pre" in rows and rows["pre"]["d19"] == "invalid" and "ref" in rows:
        res["R8_two_sided_gate"] = {s: rows["ref"]["all_cells"].get(s) == "A" and rows["pre"]["all_cells"].get(s) == "R"
                                    for s in (*mp.SOURCES, "B1")}
    res["R8_base_held_groups"] = sorted(g for g, st in rows["noop"]["groups"].items() if st == "same") \
        if "noop" in rows else None
    res["R8_correction_touched_groups"] = sorted(g for g, st in rows["pre"]["groups"].items() if st == "diff") \
        if "pre" in rows else None
    # R9
    ms = res["R5_ms"]["gm"]
    exposure = {}
    for s in ("B1", "C1", "C2", "C3", "C4", "B2"):
        if s not in gated or s not in ms and s != "B1":
            continue
        rows_s = fresh_rows.get(VERIFIER[s], [])
        inv = [r for r in rows_s if r["label"] == "invalid" and r["origin"] == "fresh_attempt"]
        fa = ratio(sum(r["outcome"] == "pass" for r in inv), len(inv))
        m = ms.get(s) if s != "B1" else ratio(*_b1_ms(gm, gated))
        exposure[s] = {"acc_gm": None if not m or m["rate"] is None else round(1 - m["rate"], 4), "ms_gm": m,
                       "fresh_fa_d19": fa}
    res["R9_exposure"] = exposure
    # completeness
    incomplete = sorted(it["attrs"]["id"] for it in items.values()
                        if it["attrs"]["family"] in mp.CORE_FAMILIES and it["class"] == "X")
    res["completeness"] = {"items": len(items), "class_counts": dict(Counter(it["class"] for it in items.values())),
                           "core_class_X": incomplete}
    return res


def _b1_ms(items: list[dict[str, Any]], gated: set[str]) -> tuple[int, int]:
    mp = probe()
    sib = mp.SIBLINGS["B1"]
    n_s = [it for it in items if it["all_cells"].get("B1", "Z") != "Z"
           and (it["dx"] == "diff" or any(it["all_cells"].get(g) == "R" for g in gated if g not in sib))]
    return sum(it["all_cells"]["B1"] == "R" for it in n_s), len(n_s)


def pooled_eca(per_task: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """R4 pooled over families when at least 3 have min(a+b, c+d) ≥ 5; otherwise ``insufficient`` (§8)."""
    keys = set().union(*(set(v.get("R4_eca", {})) for v in per_task.values())) if per_task else set()
    out = {}
    for k in sorted(keys):
        cells = [v["R4_eca"][k] for v in per_task.values() if k in v.get("R4_eca", {})]
        enough = sum(c["n_min"] >= 5 for c in cells)
        if enough >= 3:
            out[k] = eca(*(sum(c[x] for c in cells) for x in "abcd"))
            out[k]["families_with_n_min_5"] = enough
        else:
            out[k] = {"insufficient": True, "families_with_n_min_5": enough}
    return out


def pilot_reproduction(run: Path, pilot_results: Path | None, task: str = "CS-02") -> Any:
    """R10: the 8 pilot ids, each grader's repeat-1 outcome against the pilot's."""
    if pilot_results is None or not pilot_results.is_file():
        return None
    mp = probe()
    pilot = {}
    for line in pilot_results.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r["candidate_id"] in mp.PILOT_IDS:
                pilot[(r["candidate_id"], r["grader"])] = r["outcome"]
    now = {}
    for p in (run / task / "results_r1.jsonl",):
        if p.is_file():
            for (cid, g, rep), r in mp.last_attempts([json.loads(x) for x in p.read_text().splitlines()
                                                     if x.strip()]).items():
                if cid in mp.PILOT_IDS and rep == 1:
                    now[(cid, g)] = r["outcome"]
    common = sorted(set(pilot) & set(now))
    return {"pairs": len(common), "equal": sum(pilot[k] == now[k] for k in common),
            "different": [list(k) + [pilot[k], now[k]] for k in common if pilot[k] != now[k]]}


def phase1(run: Path, repo: Path, check_map: Path | None, pilot_results: Path | None, tasks: tuple[str, ...] = TASKS,
           include_pilot: bool = False, pilot_task: str = "CS-02") -> dict[str, Any]:
    mp = probe()
    labels_mod = mp._load_script("propose_labels")
    cmap = load_check_map(check_map)
    fresh = Run.read(repo / FRESH / "results.jsonl")
    regrade = Run.read(repo / REGRADE / "results.jsonl")
    fan = json.loads((repo / FRESH / "analysis.json").read_text(encoding="utf-8"))
    per_task, sp_counts = {}, Counter()
    for t in tasks:
        if not (run / "population" / f"{t}.json").is_file() or not (run / t / "dx" / "record.json").is_file():
            continue
        tdir = repo / "tasks" / t
        info = check_info(repo, t, fresh, regrade, cmap)
        q = {k: bool(v["q"]) for k, v in info.items()}  # keyed by (short, check id)
        rc_req = dict(spec_checks(tdir).get("RC", []))
        corr = sorted(r for r, v in reference_requirements(tdir, t).items() if v["class"] == "correction")
        data = load_task_run(run, t)
        view = item_view(t, data, q, rc_req, corr, labels_mod, {k: v["source"] for k, v in info.items()},
                         include_pilot, {k: v["agreed"] for k, v in info.items()})
        per_task[t] = phase1_task(t, view, fan["per_task"][t])
        for s, k in per_task[t]["R3_sp"]["failing_checks"]:
            sp_counts[(t, s, k)] += 1
        per_task[t]["R3_sp"]["failing_checks"] = [list(x) for x in per_task[t]["R3_sp"]["failing_checks"]]
    return {"families": per_task, "R4_pooled": pooled_eca(per_task),
            "R10_pilot": pilot_reproduction(run, pilot_results, pilot_task), "included_pilot_records": include_pilot,
            "sp_by_check": [[t, s, k, n] for (t, s, k), n in sorted(sp_counts.items())]}


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _fmt_ratio(r: dict[str, Any] | None) -> str:
    return "-" if not r else f"{r['num']}/{r['den']}"


def render_md(a: dict[str, Any]) -> str:
    lines = [f"# CMA-v2 analysis\n\n{TAG}\n"]
    p0 = a.get("phase0")
    if p0:
        lines.append("## Phase 0 (primary): label-blind attempts in fresh-v1 (P0-2)\n")
        lines.append("| Family | attempts | valid | LB | LBQ | 95% CI | distinct signatures | S0a | S0b |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for t, f in p0["families"].items():
            lbq = f["LBQ"] if isinstance(f["LBQ"], int) else "pending"
            lines.append(f"| {t} | {f['n_attempts']} | {f['n_valid']} | {f['LB']} | {lbq} | {f.get('ci95', '-')} | "
                         f"{f.get('distinct_signatures', '-')} | {f['S0a']} | {f.get('S0b', '-')} |")
        if p0.get("primary_pooled"):
            pp = p0["primary_pooled"]
            lines.append(f"\nPooled: {pp['LBQ']}/{pp['valid']} (effective n: {pp['effective_n_families']} families, "
                         f"{pp['distinct_signatures']} distinct signatures); no pooled interval.\n")
        lines.append("\n## P0-3: lead table under a preservation norm (sensitivity, not a relabelling)\n")
        lines.append("| Source | label | FA (all cells) | FR (all cells) | FA (gated) | FR (gated) |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for k, v in p0["lead_table_sensitivity"]["cells"].items():
            s, lab = k.split("|")
            lines.append(f"| {s} | {lab} | {_fmt_ratio(v['pooled_all']['fa'])} | {_fmt_ratio(v['pooled_all']['fr'])} | "
                         f"{_fmt_ratio(v['pooled_gated']['fa'])} | {_fmt_ratio(v['pooled_gated']['fr'])} |")
        lines.append("\n## P0-6: construction rule KQ\n")
        lines.append("| Verifier | label | FA (all) | FR (all) |")
        lines.append("| --- | --- | --- | --- |")
        for k, v in p0["kq_rule"]["cells"].items():
            s, lab = k.split("|")
            lines.append(f"| {s} | {lab} | {_fmt_ratio(v['pooled_all']['fa'])} | {_fmt_ratio(v['pooled_all']['fr'])} |")
        if p0["selection"]["families"]:
            lines.append("\n## P0-5: what the downstream selection admits (gated)\n")
            lines.append("| Family | condition | admitted | in LB | in S0a | in LBQ |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for t, conds in p0["selection"]["families"].items():
                for c, v in conds.items():
                    lines.append(f"| {t} | {c} | {v['admitted']} | {v['in_LB']} | {v['in_S0a']} | "
                                 f"{'-' if v['in_LBQ'] is None else v['in_LBQ']} |")
    p1 = a.get("phase1")
    if p1 and p1["families"]:
        lines.append("\n## Phase 1 (secondary): retention of constructed violations (R1)\n")
        lines.append("| Family | target | class | n | distinct | rejected by (source: rej/n) |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for t, f in p1["families"].items():
            for tau, row in sorted(f["R1_retention"].items()):
                cells = ", ".join(f"{s}: {c['rej']}/{row['n']}" + (" (origin)" if s == "B1a" and row.get("b1a_origin")
                                                                    else "") for s, c in row["cells"].items())
                lines.append(f"| {t} | {tau} | {row['target_class']} | {row['n']} | {row['distinct_signatures']} | "
                             f"{cells} |")
        lines.append("\n## R2, R3, R5\n")
        for t, f in p1["families"].items():
            lines.append(f"* {t}: LBV {f['R2_label_blind_v']['LBV']['n']}, LBV2 {f['R2_label_blind_v']['LBV2']['n']}, "
                         f"LBVL {f['R2_label_blind_v']['LBVL']['n']} of {f['R2_label_blind_v']['confirmed']} confirmed; "
                         f"unconfirmed V {f['v_unconfirmed']}; SP unconfirmed {f['R3_sp']['unconfirmed']}; "
                         f"GM classes {f['R5_classes']['gm']}")
    return "\n".join(lines) + "\n"


def write(out: Path, analysis: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "analysis.json").write_text(json.dumps(analysis, indent=1, sort_keys=True, default=list,
                                                  ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "analysis.md").write_text(render_md(analysis), encoding="utf-8")
    print(f"wrote {out / 'analysis.json'} and analysis.md")


def fill_sp(analysis: dict[str, Any]) -> None:
    """P0-1's sp(k): the number of confirmed SP variants on which check k fails stably (R3); 0 where Phase 1 ran."""
    counts = {(t, s, k): n for t, s, k, n in analysis["phase1"]["sp_by_check"]}
    ran = set(analysis["phase1"]["families"])
    for row in analysis["phase0"]["check_table"]:
        if row["task"] in ran:
            row["sp"] = counts.get((row["task"], row["short"], row["check"]), 0)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("packets", help="blinded mapping packets of the B1a and B2 checks (§4.3)")
    p.add_argument("--tasks-root", default=str(REPO / "tasks"))
    p.add_argument("--out", required=True)
    m = sub.add_parser("merge-maps", help="merge the two mappers' answers into check_map.json")
    m.add_argument("--mapping", required=True)
    z = sub.add_parser("phase0", help="Phase 0 (primary) from recorded data")
    z.add_argument("--repo", default=str(REPO))
    z.add_argument("--check-map")
    z.add_argument("--out", required=True)
    an = sub.add_parser("analyze", help="Phase 0 and Phase 1")
    an.add_argument("--run", required=True)
    an.add_argument("--repo", default=str(REPO))
    an.add_argument("--check-map")
    an.add_argument("--out", required=True)
    an.add_argument("--pilot-results", help="the 8-mutant pilot's results.jsonl (R10)")
    an.add_argument("--include-pilot", action="store_true",
                    help="also read records marked pilot (to check the code on a pilot directory; never for results)")
    a = ap.parse_args(argv)
    if a.cmd == "packets":
        packets(Path(a.tasks_root).resolve(), Path(a.out).resolve())
    elif a.cmd == "merge-maps":
        merge_maps(Path(a.mapping).resolve())
    else:
        repo = Path(a.repo).resolve()
        cm = Path(a.check_map).resolve() if a.check_map else None
        analysis: dict[str, Any] = {"schema": SCHEMA, "tag": TAG, "phase0": phase0(repo, cm)}
        if a.cmd == "analyze":
            analysis["phase1"] = phase1(Path(a.run).resolve(), repo, cm,
                                        Path(a.pilot_results).resolve() if a.pilot_results else None,
                                        include_pilot=a.include_pilot)
            fill_sp(analysis)
        write(Path(a.out).resolve(), analysis)


if __name__ == "__main__":
    sys.exit(main())
