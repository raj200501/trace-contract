"""Task cards: for one task, what can be checked without a human, checked, and what still needs a human (D88).

``tracecontract task-card tasks/<id> ...`` writes ``<id>.json`` and ``<id>.md`` for each task, and ``README.md``, an
index of every card in the directory (so one task can be carded or checked alone), to ``docs/task_cards/`` by default
(``--check`` writes nothing and compares instead). A card holds:

* the task: its repository, base commit and licences, and the user's turns (the first request and the correction);
* **checks** that read only files in the repository, each with the command that runs it again: the records load with
  their schemas; the transcript and the scenario hash to what the provenance record names; the scripted turns are the
  scenario's and appear word for word in the transcript; every contract is valid against the session, every evidence
  quote included; every verifier is frozen and its files and check list hash to its spec; the reconstruction record
  is current and passed; and the recorded runs graded these verifiers, candidates and base;
* **the gate**: the acceptance gate's reasons (``contract.task_gate``), verbatim and grouped, and what each needs from a
  human: the provenance review, the reference requirements without a human accept, the condition contracts' inferred
  and unresolved items, and the labels;
* **not checked here**: what needs the base snapshot, Docker, the network or the git history, with the command, and
  what rests on records that cannot be checked from the repository.

A card is a function of the tracked files alone, with no time stamp, so it regenerates byte for byte anywhere
(``tests/test_task_card.py``). The cards change no task file; the analysis does not import this module. Their prose
wraps at :data:`WIDTH` characters, as the documentation's does; the tables and the user's turns, quoted line by line as
the task records them, are not wrapped.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from .contract import task_gate, validate_contract
from .schemas import (
    Candidate,
    ProvenanceRecord,
    Snapshot,
    TaskContract,
    TaskManifest,
    VerifierSpec,
)
from .store import load
from .strata import run_stratum_candidates
from .verifier import check_frozen

CARD = "tracecontract task card v1 (decision log D88)"
OUT = "docs/task_cards"
# The recorded runs whose results the paper and the README report for the controlled tasks; older pilot runs graded
# superseded verifier versions (results/runs/README.md).
RUNS = ("pilot-v0.3.3", "pilot-v0.3.5-regrade", "fresh-v1")
_GATE = re.compile(r"^contract (?P<variant>\w+): (?P<code>needs_human_review|unresolved): "
                   r"(?:reference requirement |inferred |requirement )?(?P<req>[\w.-]+)")
NO_HUMAN = "No human review or label is recorded for this task."
REVIEWERS = ("Reviewers: do not read the cards until your labels have been merged. They show the condition contracts' "
             "requirements and the counts of labels by kind (annotation guide, section 0).")
# The re-grading of the published process-separated verifiers by the bench (decision log D88), when it is recorded.
REGRADE = "results/bench_validation/fresh-v1-baselines/comparison.json"
# The width of the documentation's Markdown prose (CONTRIBUTING.md, Writing).
WIDTH = 118
# A word that would start a list item, a quote or a heading if a wrapped line began with it.
_BLOCK_START = re.compile(r"[-+*>#]|\d+[.)]")


class CardError(ValueError):
    """A task cannot be carded: its records are missing or of another population."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _spec_paths(task_dir: Path, m: TaskManifest) -> list[str]:
    extra = task_dir / "verifiers_extra.json"
    more = json.loads(extra.read_text(encoding="utf-8")).get("verifiers", []) if extra.is_file() else []
    return list(m.verifiers) + [p for p in more if p not in m.verifiers]


def _check(cid: str, what: str, ok: bool, detail: str, command: str) -> dict:
    return {"id": cid, "what": what, "ok": bool(ok), "detail": detail, "command": command}


def build_card(task_dir: Path, repo_root: Path) -> dict:
    """The card of the controlled task at ``task_dir`` (:class:`CardError` for another population)."""
    task_dir, repo_root = Path(task_dir).resolve(), Path(repo_root).resolve()
    m = load(task_dir / "task.json", TaskManifest)
    if m.population.value != "controlled":
        raise CardError(f"{m.task_id}: task cards cover the controlled tasks; this task's population is {m.population.value}")
    tid, rel_task = m.task_id, _rel(task_dir, repo_root)
    prov = load(task_dir / m.provenance, ProvenanceRecord)
    snap = load(task_dir / (m.snapshot or "snapshot.json"), Snapshot)
    notes = json.loads(prov.notes) if prov.notes.startswith("{") else {}
    transcript = repo_root / "data" / "controlled" / "transcripts" / f"{tid}.jsonl"
    scenario = repo_root / "data" / "controlled" / "scenarios" / f"{tid}.json"
    checks: list[dict] = []

    # 1. The records load with their schemas.
    loaded = Counter()
    problems: list[str] = []
    contracts: dict[str, TaskContract] = {}
    for variant, rel in sorted(m.contracts.items()):
        try:
            contracts[variant] = load(task_dir / rel, TaskContract)
            loaded["contracts"] += 1
        except (OSError, ValueError) as exc:
            problems.append(f"{rel}: {type(exc).__name__}")
    specs: dict[str, VerifierSpec] = {}
    for rel in _spec_paths(task_dir, m):
        try:
            specs[rel] = load(task_dir / rel, VerifierSpec)
            loaded["verifier specs"] += 1
        except (OSError, ValueError) as exc:
            problems.append(f"{rel}: {type(exc).__name__}")
    cands: dict[str, Candidate] = {}
    for rel in m.candidates:
        try:
            c = load(task_dir / rel, Candidate)
            cands[c.candidate_id] = c
            loaded["candidates"] += 1
        except (OSError, ValueError) as exc:
            problems.append(f"{rel}: {type(exc).__name__}")
    fresh_entry = _run_entry(repo_root, "fresh-v1", tid)
    strata = run_stratum_candidates(task_dir, fresh_entry) if fresh_entry else {}
    loaded["fresh-v1 attempts"] = len(strata)
    checks.append(_check("records", "the task's records load with their schemas", not problems,
                         "; ".join(f"{n} {k}" for k, n in sorted(loaded.items())) + ", and task.json, provenance.json and "
                         "snapshot.json" + (f"; problems: {'; '.join(problems)}" if problems else ""),
                         f"tracecontract validate-task {rel_task}"))

    # 2. The transcript and the scenario are the files the provenance record names.
    t_sha = _sha256(transcript) if transcript.is_file() else None
    checks.append(_check("transcript", "the transcript hashes to the provenance record's trace_sha256",
                         t_sha is not None and t_sha == prov.trace_sha256,
                         f"{_rel(transcript, repo_root)}: sha256 {str(t_sha)[:12]}, recorded {str(prov.trace_sha256)[:12]}",
                         f"sha256sum {_rel(transcript, repo_root)}"))
    s_sha = _sha256(scenario) if scenario.is_file() else None
    checks.append(_check("scenario", "the scenario hashes to the provenance record's scenario_sha256",
                         s_sha is not None and s_sha == notes.get("scenario_sha256"),
                         f"{_rel(scenario, repo_root)}: sha256 {str(s_sha)[:12]}, recorded "
                         f"{str(notes.get('scenario_sha256'))[:12]}", f"sha256sum {_rel(scenario, repo_root)}"))

    # 3. The scripted turns are the scenario's first request and correction, and appear word for word in the transcript.
    sc_turns = json.loads(scenario.read_text(encoding="utf-8")).get("turns", {}) if scenario.is_file() else {}
    raw = transcript.read_text(encoding="utf-8") if transcript.is_file() else ""
    same = m.scripted_turns == [sc_turns.get("U1"), sc_turns.get("U2")]
    found = [json.dumps(t)[1:-1] in raw or json.dumps(t, ensure_ascii=False)[1:-1] in raw for t in m.scripted_turns]
    checks.append(_check("turns", "the scripted turns are the scenario's U1 and U2 and appear word for word in the transcript",
                         same and all(found) and len(found) == 2,
                         f"{sum(found)} of {len(found)} turns found in the transcript; "
                         f"{'equal to' if same else 'not equal to'} the scenario's U1 and U2",
                         f"tracecontract render-session {rel_task} --out FILE"))

    # 4. Every contract is valid against the session; every evidence quote is in the event it cites.
    from .tasks import session_for_task  # tasks imports the controlled-session tooling

    session = session_for_task(task_dir, repo_root)
    errors, spans, warnings = [], 0, 0
    for variant, c in sorted(contracts.items()):
        issues = validate_contract(c, session)
        errors += [f"{variant}: {i.code}: {i.message}" for i in issues if i.severity == "error"]
        warnings += sum(i.severity != "error" for i in issues)
        spans += sum(len(r.evidence) for r in c.requirements)
    bad_quotes = sum("bad_evidence" in e for e in errors)
    checks.append(_check("contracts", "every contract is valid against the session, every evidence quote included",
                         not errors, f"{len(contracts)} contracts, {sum(len(c.requirements) for c in contracts.values())} "
                         f"requirements; {spans - bad_quotes} of {spans} evidence quotes match the cited event; "
                         f"{len(errors)} errors, {warnings} warnings" + (f": {'; '.join(errors[:3])}" if errors else ""),
                         f"tracecontract validate-task {rel_task}"))

    # 5. Every verifier is frozen, and its files and check list hash to its spec.
    unfrozen, changed = [], []
    for _, spec in sorted(specs.items()):
        if not spec.frozen:
            unfrozen.append(spec.verifier_id)
            continue
        try:
            check_frozen(spec, task_dir)
        except ValueError:
            changed.append(spec.verifier_id)
    checks.append(_check("verifiers", "every verifier is frozen, and its test files and check list hash to its spec",
                         not unfrozen and not changed,
                         f"{len(specs)} verifiers ({', '.join(sorted(s.verifier_id for s in specs.values()))})"
                         + (f"; not frozen: {', '.join(unfrozen)}" if unfrozen else "")
                         + (f"; changed: {', '.join(changed)}" if changed else ""), f"tracecontract validate-task {rel_task}"))

    # 6. The reconstruction record is current and passed (nothing is re-run; no snapshot is needed).
    from .reconstruction import recorded_check  # reconstruction imports tasks

    rc = recorded_check(task_dir, repo_root)
    checks.append(_check("reconstruction", "the reconstruction record passed and was made from the current transcript, base "
                         "manifest and candidate patches", not rc.problems and not rc.failed,
                         "current and passed" if not rc.problems else "; ".join(rc.problems),
                         f"tracecontract reconstruction-check {rel_task}"))

    # 7. The recorded runs graded these verifiers, candidates and base.
    ok_runs, run_notes = True, []
    by_id = {s.verifier_id: s.content_sha256 for s in specs.values()}
    for run in RUNS:
        entry = _run_entry(repo_root, run, tid)
        if entry is None:
            continue
        v_bad = sorted(vid for vid, v in entry.get("verifiers", {}).items() if by_id.get(vid) != v.get("content_sha256"))
        c_bad = []
        for cid, rec in sorted(entry.get("candidates", {}).items()):
            c = strata[cid][2] if cid in strata else cands.get(cid)
            if c is None or c.patch_sha256 != rec.get("patch_sha256"):
                c_bad.append(cid)
        base_ok = entry.get("snapshot_manifest_sha256") in (None, snap.file_manifest_sha256)
        ok_runs &= not v_bad and not c_bad and base_ok
        run_notes.append(f"{run}: {len(entry.get('verifiers', {})) - len(v_bad)} of {len(entry.get('verifiers', {}))} "
                         f"verifiers, {len(entry.get('candidates', {})) - len(c_bad)} of {len(entry.get('candidates', {}))} "
                         f"candidates{', the base' if base_ok else ', NOT the base'}")
    checks.append(_check("runs", "the recorded runs graded these verifiers, candidates and base (by hash)", ok_runs,
                         "; ".join(run_notes), "python scripts/verify_frozen_inputs.py"))
    checks.append(_check("base", "the snapshot record and the provenance record name the same base manifest",
                         snap.file_manifest_sha256 == prov.snapshot_manifest_sha256
                         and snap.base_commit == prov.base_commit == m.snapshot_source.commit,
                         f"{snap.n_files} files, manifest sha256 {snap.file_manifest_sha256[:12]}, commit "
                         f"{snap.base_commit[:12]}", f"tracecontract task-card {rel_task} --out DIR"))

    # The gate, grouped; and the labels.
    gate = task_gate(task_dir, repo_root)
    reference, condition, provenance, other = [], [], [], []
    for reason in gate.reasons:
        g = _GATE.match(reason)
        if reason.startswith("provenance:"):
            provenance.append(reason)
        elif g and g["variant"] == "reference" and g["code"] == "needs_human_review":
            r = contracts["reference"].by_id(g["req"])
            reference.append({"req_id": r.req_id, "statement": r.statement, "kind": r.kind.value, "status": r.status.value,
                              "reviews": [f"{rv.reviewer} ({rv.reviewer_kind.value}): {rv.decision}" for rv in r.reviews]})
        elif g and g["variant"] in contracts:
            r = contracts[g["variant"]].by_id(g["req"])
            condition.append({"contract": g["variant"], "req_id": r.req_id, "status": r.status.value,
                              "statement": r.statement})
        else:
            other.append(reason)
    labels = _labels(cands, strata)
    humans = labels["human_labels"] + sum("(human)" in x for r in reference for x in r["reviews"])
    accepted = m.status == "accepted" and not gate.reasons
    needs = len(provenance) + len(reference) + len(condition) + len(other)
    return {
        "card": CARD,
        "task_id": tid,
        "summary": {
            "repository": prov.repo_url, "base_commit": prov.base_commit, "licences": dict(sorted(prov.licenses.items())),
            "population": m.population.value, "status": m.status, "accepted": accepted,
            "checks": f"{sum(c['ok'] for c in checks)} of {len(checks)} pass",
            "gate_reasons": len(gate.reasons), "human_reviews_or_labels": humans,
        },
        "user_turns": [{"turn": "first request", "text": m.scripted_turns[0]},
                       {"turn": "correction", "text": m.scripted_turns[1]}] if len(m.scripted_turns) == 2 else [],
        "checks": checks,
        "gate": {"accepted": accepted, "reasons": gate.reasons,
                 "counts": {"provenance": len(provenance), "reference requirements": len(reference),
                            "condition-contract items": len(condition), "other": len(other)}},
        "needs_a_human": {
            "statement": NO_HUMAN if humans == 0 else f"{humans} human reviews or labels are recorded.",
            "items": needs,
            "provenance": {"reasons": provenance, "field": f"{rel_task}/{m.provenance}: eligibility = {prov.eligibility.value}",
                           "to_establish": "the source's permission basis, licence and redaction",
                           "where": "a review sidecar beside provenance.json (D84); its format is not defined and the gate "
                                    "does not read one yet (docs/human_review.md)"},
            "reference_requirements": reference,
            "condition_contract_items": condition,
            "condition_contract_note": "the gate requires these to be resolved or accepted, but they belong to the "
                                       "model-written contracts whose quality the study measures, and no procedure "
                                       "resolves them yet (decision 1 in docs/human_review.md)",
            "labels": {"candidates": labels["candidates"], "with_a_human_label": labels["human_labels"],
                       "rule": "merge-reviews needs two reviewers per task and every packet item labelled"},
            "other": other,
        },
        "labels": labels,
        "not_checked_here": _not_checked(rel_task, _regrade_record(repo_root, tid)),
        "files_sha256": _files(task_dir, repo_root, m, transcript, scenario),
    }


def _run_entry(repo_root: Path, run: str, tid: str) -> dict | None:
    p = repo_root / "results" / "runs" / run / "manifest.json"
    if not p.is_file():
        return None
    return next((t for t in json.loads(p.read_text(encoding="utf-8"))["tasks"] if t["task_id"] == tid), None)


def _labels(cands: dict[str, Candidate], strata: dict) -> dict:
    every = list(cands.values()) + [c for _, _, c in strata.values()]
    kinds = Counter(lb.labeler_kind.value for c in every for lb in c.labels)
    return {"candidates": len(every), "task_candidates": len(cands), "fresh_v1_attempts": len(strata),
            "labels_by_labeler_kind": dict(sorted(kinds.items())),
            "human_labels": sum(lb.labeler_kind.value == "human" for c in every for lb in c.labels),
            "final_labels": sum(c.final_label() is not None for c in every),
            "by_origin": dict(sorted(Counter(c.origin.value for c in every).items()))}


def _regrade_record(repo_root: Path, tid: str) -> str | None:
    """What the recorded re-grading by the bench gave for this task, if it is recorded (:data:`REGRADE`)."""
    p = repo_root / REGRADE
    if not p.is_file():
        return None
    rec = json.loads(p.read_text(encoding="utf-8"))
    parts = []
    for v in rec["conditions"].values():
        t = v["per_task"].get(tid)
        if t:
            parts.append(f"{v['short']} {t['same_outcome']} of {t['pairs']}")
    return (f"recorded: the bench re-graded the published process-separated verifiers on {rec['date']} with the "
            f"run's limits and repeats in rebuilt images ({REGRADE}); candidates of this task with the run's outcome: "
            + ", ".join(parts))


def _not_checked(rel_task: str, regrade: str | None = None) -> list[dict]:
    tid = rel_task.rsplit("/", 1)[-1]
    return [
        {"what": "the base snapshot is the pinned upstream commit", "needs": "the network and git",
         "commands": [f"tracecontract snapshot {rel_task}", "python scripts/verify_frozen_inputs.py"]},
        {"what": "no frozen input changed since the frozen commit", "needs": "the full git history",
         "commands": ["python scripts/verify_frozen_inputs.py"]},
        {"what": "the recorded outcomes reproduce in the sandbox", "needs": "Docker",
         "commands": [f"tracecontract bench --baseline full_audited --tasks {tid} --out DIR"],
         **({"record": regrade} if regrade else {})},
        {"what": "the base reconstructs the session's workspace (run again, not read from the record)",
         "needs": "the base snapshot", "commands": [f"tracecontract reconstruction-check {rel_task}"]},
        {"what": "the generating agents read only what their condition allows, and the verifiers were frozen before the "
                 "attempts", "needs": "records outside the repository",
         "commands": [], "note": "the generating runs' transcripts are not published; the decision log and the "
                                 "generation records state it"},
    ]


def _files(task_dir: Path, repo_root: Path, m: TaskManifest, transcript: Path, scenario: Path) -> dict[str, str]:
    paths = [task_dir / "task.json", task_dir / m.provenance, task_dir / (m.snapshot or "snapshot.json"), transcript,
             scenario] + [task_dir / rel for _, rel in sorted(m.contracts.items())] + [task_dir / rel for rel in
                                                                                     _spec_paths(task_dir, m)]
    for extra in ("reconstruction_check.json", "triage.json", "verifiers_extra.json", "strata/fresh-v1.json"):
        if (task_dir / extra).is_file():
            paths.append(task_dir / extra)
    out = {_rel(p, repo_root): _sha256(p) for p in paths if p.is_file()}
    cand_list = hashlib.sha256("".join(f"{rel}\0{_sha256(task_dir / rel)}\n" for rel in sorted(m.candidates)).encode())
    out[f"{_rel(task_dir, repo_root)}/candidates/ (the task's {len(m.candidates)} candidate files, combined)"] = cand_list.hexdigest()
    return dict(sorted(out.items()))


def _wrap(text: str, indent: str = "") -> list[str]:
    """``text`` as lines of at most :data:`WIDTH` characters, the lines after the first indented by ``indent``.

    It breaks only at spaces outside code spans, so a code span is never split across lines (a word or a code span
    longer than a line stays whole), and never before a word that would start a list item, a quote or a heading."""
    words, word, code = [], "", False
    for ch in text:
        if ch == "`":
            code = not code
        if ch == " " and not code:
            if word:
                words.append(word)
            word = ""
        else:
            word += ch
    if word:
        words.append(word)
    lines: list[list[str]] = [[]]
    for w in words:
        line = lines[-1]
        prefix = indent if len(lines) > 1 else ""
        if line and len(prefix) + len(" ".join([*line, w])) > WIDTH:
            carry = [line.pop()] if _BLOCK_START.fullmatch(w) and len(line) > 1 else []
            lines.append(carry)
        lines[-1].append(w)
    return [("" if i == 0 else indent) + " ".join(line) for i, line in enumerate(lines)]


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _md_text(text: str) -> str:
    """Free text (a requirement's statement) for a Markdown table cell. Outside code spans, backslashes, ``*`` and ``<``
    are escaped, so that ``10**7`` or ``**kwargs`` is not read as emphasis and ``<x>`` not as HTML; ``|`` is escaped
    everywhere, as a table cell needs (:func:`_md_escape`)."""
    parts = re.split(r"(`[^`]*`)", text.replace("\n", " "))  # odd items: the code spans, shown as they are
    return "".join(_md_escape(p) if i % 2 else
                   _md_escape(p.replace("\\", "\\\\")).replace("*", "\\*").replace("<", "\\<")
                   for i, p in enumerate(parts))


def render_markdown(card: dict) -> str:
    """The card as Markdown (``<id>.md``)."""
    s, n, g = card["summary"], card["needs_a_human"], card["gate"]
    lines = [f"# Task card: {card['task_id']}", "",
             *_wrap(f"Generated by `tracecontract task-card` from the tracked files ({card['card']}); do not edit by "
                    "hand. " + REVIEWERS), "",
             *_wrap(f"* **Repository:** {s['repository']} at `{s['base_commit'][:12]}`; licences: "
                    + ", ".join(f"{k} {v}" for k, v in s["licences"].items()), "  "),
             *_wrap(f"* **Status:** {s['status']}; {'accepted' if g['accepted'] else 'not accepted'} by the acceptance "
                    f"gate ({s['gate_reasons']} reasons).", "  "),
             *_wrap(f"* **Machine checks:** {s['checks']}.", "  "),
             *_wrap(f"* **Human review:** {n['statement']}", "  "), ""]
    if card["user_turns"]:
        lines += ["## The task", ""]
        for t in card["user_turns"]:
            lines += [f"**The {t['turn']}:**", ""] + [f"> {line}" if line else ">" for line in t["text"].splitlines()] + [""]
    lines += ["## Checks that need no human", "", "| check | result | detail | to run it again |", "|---|---|---|---|"]
    for c in card["checks"]:
        lines.append(f"| {_md_escape(c['what'])} | {'pass' if c['ok'] else 'FAIL'} | {_md_escape(c['detail'])} | "
                     f"`{_md_escape(c['command'])}` |")
    lines += ["", "## What needs a human", "",
              *_wrap(f"{n['statement']} The gate lists {g['counts']['provenance']} provenance, "
                     f"{g['counts']['reference requirements']} reference-requirement, "
                     f"{g['counts']['condition-contract items']} condition-contract and {g['counts']['other']} other "
                     "reasons."), "",
              *_wrap(f"**Provenance.** `{n['provenance']['field']}`: a reviewer must establish "
                     f"{n['provenance']['to_establish']}. Where to record it: {n['provenance']['where']}."), ""]
    if n["reference_requirements"]:
        lines += [*_wrap("**Reference requirements without a human accept** (each needs a human review that accepts "
                         "it):"), "",
                  "| requirement | kind | status | statement | reviews so far |", "|---|---|---|---|---|"]
        for r in n["reference_requirements"]:
            lines.append(f"| {r['req_id']} | {r['kind']} | {r['status']} | {_md_text(r['statement'])} | "
                         f"{_md_text('; '.join(r['reviews']) or 'none')} |")
        lines.append("")
    if n["condition_contract_items"]:
        lines += [*_wrap(f"**Condition-contract items** ({n['condition_contract_note']}):"), "",
                  "| contract | requirement | status | statement |", "|---|---|---|---|"]
        for r in n["condition_contract_items"]:
            lines.append(f"| {r['contract']} | {r['req_id']} | {r['status']} | {_md_text(r['statement'])} |")
        lines.append("")
    lb = n["labels"]
    lines += [*_wrap(f"**Labels.** {lb['with_a_human_label']} of {lb['candidates']} candidates have a human label; "
                     f"{lb['rule']}."), ""]
    if n["other"]:
        lines += ["**Other reasons:**", ""] + [line for r in n["other"] for line in _wrap(f"* {r}", "  ")] + [""]
    lab = card["labels"]
    lines += ["## Labels recorded", "",
              *_wrap(f"{lab['candidates']} candidates ({lab['task_candidates']} of the task, {lab['fresh_v1_attempts']} "
                     "fresh-v1 attempts), by origin: " + ", ".join(f"{k} {v}" for k, v in lab["by_origin"].items())
                     + ". Labels by labeler kind: "
                     + ", ".join(f"{k} {v}" for k, v in lab["labels_by_labeler_kind"].items())
                     + f"; final (human) labels: {lab['final_labels']}."), "",
              "## Not checked here", "", "| what | needs | how |", "|---|---|---|"]
    for x in card["not_checked_here"]:
        how = "; ".join(f"`{c}`" for c in x["commands"]) or x.get("note", "")
        if x.get("record"):
            how += f" ({x['record']})"
        lines.append(f"| {_md_escape(x['what'])} | {x['needs']} | {_md_escape(how)} |")
    lines += ["", "## Files", "", "| file | sha256 |", "|---|---|"]
    for f, h in card["files_sha256"].items():
        lines.append(f"| `{f}` | `{h}` |")
    return "\n".join(lines) + "\n"


def render_index(cards: list[dict]) -> str:
    """``README.md`` of the cards directory: one row per task."""
    lines = ["# Task cards", "",
             *_wrap("One card per controlled task, generated by `tracecontract task-card` from the tracked files alone; "
                    "`tracecontract task-card tasks/CS-0* --check` regenerates them and compares. Each card says what "
                    "was checked without a human, how to run each check again, what needs the base snapshot, Docker or "
                    "the git history, and exactly what still needs a human (decision log D88; the review itself: "
                    "[`docs/human_review.md`](../human_review.md)). " + REVIEWERS), "",
             "| task | repository | machine checks | gate | needs a human | human reviews or labels |", "|---|---|---|---|---|---|"]
    for c in cards:
        s, n = c["summary"], c["needs_a_human"]
        lines.append(f"| [{c['task_id']}]({c['task_id']}.md) | {s['repository']} | {s['checks']} | "
                     f"{'accepted' if s['accepted'] else 'not accepted'} | {n['items']} items | "
                     f"{s['human_reviews_or_labels']} |")
    return "\n".join(lines) + "\n"


def write_cards(task_dirs: list[Path], repo_root: Path, out_dir: Path, *, check: bool = False) -> dict[str, bool]:
    """Write (or, with ``check``, compare) the cards of ``task_dirs`` and the index; ``{file: unchanged}``. The index
    lists every card in ``out_dir``: the card of a task not named here keeps its row, read from its JSON file."""
    cards = [build_card(t, repo_root) for t in task_dirs]
    files = {}
    for c in cards:
        files[f"{c['task_id']}.json"] = json.dumps(c, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        files[f"{c['task_id']}.md"] = render_markdown(c)
    index = {c["task_id"]: c for c in cards}
    for p in sorted(Path(out_dir).glob("*.json")):  # the cards of the tasks not named here keep their rows
        other = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(other, dict) and other.get("card") == CARD:  # a card, not another JSON file
            index.setdefault(other["task_id"], other)
    files["README.md"] = render_index([index[k] for k in sorted(index)])
    same = {}
    for name, text in files.items():
        p = Path(out_dir) / name
        same[name] = p.is_file() and p.read_text(encoding="utf-8") == text
        if not check:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
    return same
