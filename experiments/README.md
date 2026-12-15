# Experiments

The protocol, two draft plans, the natural arm's workflow script and the prompts of every model-written artifact.
The status column says how far each file governs anything.

| Path | What it is | Status |
| --- | --- | --- |
| [`protocol.md`](protocol.md) | the experimental protocol: v0.1 (§1 to §9) and its amendments v0.2 to v0.12 (§10 to §20) | append-only; in force, in the version that governs each run |
| [`precision_plan_v1.0-draft.md`](precision_plan_v1.0-draft.md) | a draft analysis and precision plan for a confirmatory study, written after the construction pilot (decision log D49) | draft, **not adopted** |
| [`downstream_plan_v0.1-draft.md`](downstream_plan_v0.1-draft.md) | a draft plan for a downstream training experiment (decision log D82) | draft, **not run** and not adopted; its data step is used by `configs/downstream/rft_selection_v0.1.json` and `scripts/build_training_selection.py` |
| [`natural_workflow/`](natural_workflow/README.md) | `natural_phase.js`, the workflow script of the natural arm's phases P1 to P7 (D64, D65), and its README | the record of the workflow the natural arm ran with |
| [`prompts/`](prompts/README.md) | the prompts of the model-generated artifacts: `workflows/` (the script of every workflow run), `agent_prompts.jsonl` (every standalone agent's prompt) and `natural/` (the templates of the natural arm's agents) | frozen records |

## The protocol and its amendments

`protocol.md` is append-only. Each later version is a new section at the end, and the text before it is never edited:
`scripts/verify_frozen_inputs.py` (its check (c)) requires the file at the frozen revision `c5ede4c` to be a byte
prefix of the current file, and the same holds for `docs/decision_log.md`. This is why the header still reads
"Version: **v0.6 (pilot, exploratory)**" while the amendments reach v0.12: the header lies in the frozen prefix.
Corrections to earlier sections are made in later amendments, which say what they correct.

| Section | Version | When (as the heading states it) |
| --- | --- | --- |
| §1 to §9 | v0.1 | written before the first evaluation run (the header) |
| §10 | v0.2 | made before any evaluation run |
| §11 | v0.3 | after the superseded runs, before the final pilot run |
| §12 | v0.4 | after the internal review of `pilot-v0.3` |
| §13 | v0.5 | after the dispositions review and the claims audit of `pilot-v0.3.1` |
| §14 | v0.6 | after the verification of the fixes, before `pilot-v0.3.3` |
| §15 | v0.7 | after the re-audit of 2026-11-21 (D47); before any generation for the new strata |
| §16 | v0.8 | after a verification of round 4 by model agents (D51); before any run, fresh attempt or natural verifier under v0.7 |
| §17 | v0.9 | stage S10 of the natural arm (D53); before any S10 build |
| §18 | v0.10 | the `fresh-v1` audit rule (D57); before any `fresh-v1` grading |
| §19 | v0.11 | the natural arm after S10 of the first sample (D59); before any further screening and before any natural contract, verifier or label |
| §20 | v0.12 | the natural arm's runs by sample; before any natural held-out candidate exists |

Each version was hashed and logged locally before the runs it governs (D15, D22, D32, D39, D40, D44, D48, D51, D53,
D57, D60, D71); v0.7 onwards govern only later runs, re-analyses and the natural arm, and change nothing in the pilot.
This is not a formal preregistration. Results are reported against the protocol version in force when they were
produced.

## The draft plans

* **`precision_plan_v1.0-draft.md`: not adopted.** It drafts what protocol §9 leaves to v1.0: the analysis plan, the
  number of task families and the annotation effort. It was written on 2026-11-21, after `pilot-v0.3.3` and its post
  hoc, exploratory (not pre-specified) re-analysis had been seen, so its numbers from the pilot are planning inputs,
  not evidence. Decision log D49 records its sha256; a later protocol version must adopt it before any confirmatory
  run.
* **`downstream_plan_v0.1-draft.md`: not run, and not adopted.** No model was trained, fine-tuned, sampled or
  downloaded for it, and nothing was spent; a later protocol version must adopt it before any part of it runs (D82).
  Its data step is implemented and tested: `configs/downstream/rft_selection_v0.1.json` configures it and
  `scripts/build_training_selection.py` runs it (`tests/test_build_training_selection.py`). Applied to the recorded run
  `fresh-v1` for the plan's illustration, it gives `results/analyses/fresh-v1-training-selection/`, which is post hoc,
  exploratory (not pre-specified) and measures no training value. Keep the plan at this path: the configuration and
  the published selection name it.

## The natural arm's workflow

`natural_workflow/natural_phase.js` is the workflow script that D65 describes for the natural recipe of D64, one
workflow per family and phase; its README says how it was launched and what runs after each phase. The script names
the build host's paths (see the glossary in [`docs/README.md`](../docs/README.md)), so it runs only in that layout.

## The prompts

`prompts/` holds the prompts as they were run, exported with redactions that `prompts/README.md` describes. The
frozen-input check refuses any change to the files that were under `experiments/prompts/` at `c5ede4c` (its check (e));
the natural templates in `prompts/natural/` were added later, and decision log D64 records the sha256 of each. Edit
none of them: a new prompt goes in a new file with a decision-log entry.
