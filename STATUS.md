# Status

Last updated: 2026-12-23 (UTC). The study's public state: where it stands, what remains, what is blocked, the
decisions left to the author and what was not run. The results and their caveats are in the [README](README.md) and
[`docs/results.md`](docs/results.md), the method and how to reproduce it in [`docs/method.md`](docs/method.md) and
[`docs/reproduce.md`](docs/reproduce.md), every decision, run and correction in
[`docs/decision_log.md`](docs/decision_log.md), and an index and glossary in [`docs/README.md`](docs/README.md). The
maintainer's steps on GitHub and the full privacy scan of the commits after D86 are in [`RELEASING.md`](RELEASING.md).
Earlier versions of this page also listed what was built and tested, the pilot's findings, the reviews by model agents
and those steps (git history keeps them).
Nothing here is peer reviewed, and no human labels exist.

## Where the study stands

* **Lead result: fresh-agent attempts (`fresh-v1`, D61, D62).** Graded under every verifier condition and analysed.
  The rates are descriptive, on four task families, with labels proposed by a pre-specified rule (D19) and no human
  label, and their main contrast is largely determined by the study's construction (D80). The numbers and their
  caveats are in the [README](README.md).
* **Construction pilot (`pilot-v0.3.3`).** A development study since protocol v0.7. Its re-grade under harness 0.3.5
  gives the same outcome on all 240 pairs (D54).
* **Natural PR-review arm (`natural-pr-v1`).** Screening is done for both samples: 31 of 150 and 91 of 534 comments
  qualify at S9 (model-judged; D63, D66). S10 is done for the first sample (6 of 22 families accepted); the
  extension's S10 was stopped and is to be redone (below). The first sample's six families were built, graded and
  published as exploratory case studies, per family only (D76 to D78). *Post hoc, exploratory (not pre-specified).*
  Read with the reference gate, a secondary view that protocol §15.7 fixed before the run, they say little about
  corrections; that reading was written after the analysis (D80). C1 and C3 reject every candidate, their reference
  included, in NP-03, NP-05 and NP-18 (C4 too in NP-03, C1 alone in NP-20), and the repository tests pass the
  unchanged base in NP-03, NP-05, NP-19 and NP-20. In NP-04 and NP-19 the correction-aware verifiers accept near
  misses that the label rule marks invalid for breaking a correction requirement.
* **CMA-v2.** An audit of where the labels and the requirement-list verifiers accept the same changes (D85;
  `results/analyses/mutation-audit-v2/`, paper App. J). *It is post hoc, exploratory (not pre-specified).* Whether
  the CS-02 behaviours it finds are requirements of the task is open (Blocked).
* **Manuscript (`paper/`).** Every number in its text is a generated macro with a ledger entry, apart from
  identifiers, version names, protocol section numbers and the fixed date (`paper/check_numbers.py`); the PDF of
  release `v0.1.0` is [`paper/TraceContract-v0.1.0.pdf`](paper/TraceContract-v0.1.0.pdf). It is not peer reviewed, and
  the author's own review before any upload remains; [`paper/README.md`](paper/README.md) gives the steps for posting.
  The release's page and tag on GitHub are not created yet ([`RELEASING.md`](RELEASING.md)).

## What remains for the natural arm

Protocol v0.12 §20.2 (D71) gives each sample its own run, so what remains is the extension's:

1. Redo the extension's S10 (19 families, D66) and build its newly accepted families through D64's phases P1 to P7
   with `experiments/natural_workflow/natural_phase.js` (args `{task, phase, transcripts, config_b_model}`), running
   `scripts/record_phase_end.py` and committing the log alone after each phase (the P5 line pushed before P6: D64's
   freeze point F7).
2. Propose D19's labels, run the pre-flight and the run `natural-pr-v2`, which grades the extension's families on its
   own (§20.2, §20.3), then analyse and publish it.
3. Before reading its results, read D70's observations: the natural reference often fails its own contract.

## Blocked (needs people, money or the author's own act)

* **Human annotation.** Contracts, the 32 held-out candidates and the 79 analysed fresh attempts need review by two
  qualified human reviewers per task, from the blinded review packet ([`docs/human_review.md`](docs/human_review.md),
  [`docs/annotation_guide.md`](docs/annotation_guide.md)). The paper's central claim needs these labels. No human
  label exists yet. Human review alone cannot open the acceptance gate
  (`tracecontract accept-task tasks/<id> --dry-run` lists every reason), because the documented procedure does not
  provide two of the things it requires (D51):
  * an `eligible` provenance record: no command sets it, and every record is `pending_review`;
  * initial-only and full-session contracts without unresolved or unreviewed inferred requirements: the gate checks
    every contract a task lists, these contracts hold unresolved requirements by design, and the blinded review packet
    covers only the reference contract.
* **Whether the CS-02 behaviours of CMA-v2 are requirements** (D85). The audit's plan leaves to the author whether the
  behaviours on which only the session agent's own tests reject valid CS-02 attempts are requirements of the task: a
  storage sees the writes of another storage opened on the same file; writing after a change of directory still writes
  the original file; writing through a symbolic link keeps the link. If they are, the label rule is blind on 11 valid
  attempts; if not, those tests over-specify there. The build session did not decide it under D84: it turns on what
  the task's user wanted, and the records bear on that without settling it: the user says that their app keeps a
  single TinyDB instance open for its whole lifetime and reads through it, the reference contract adds that a database
  opened on the file afterwards sees the writes, and the shared-file test keeps a second storage open on the same file
  (plan §11, threat 4). It stays open.
* **Natural data (SWE-chat).** The dataset's access terms must be accepted by the author, and no gated file has been
  downloaded. The two ungated, openly licensed sources need neither and were taken up for screening: all 30 Trace
  Commons sessions were rejected, and AIDev v5 pull-request review threads gave six families (D75 to D78).
  Pull-request review comments do not count as user corrections for the claim (D47; D84).
* **Harbor `no-network` on the build host.** Harbor rejected `no-network` on the study's build host (the rejection was
  observed; its cause was not probed). Exported tasks declare `no-network`, and a `local-validation` variant is used
  only for oracle/no-op checks.

## Decisions left to the author

* **Settled** on 2026-11-25 by the build session, on the author's instruction to settle the open decisions, none by a
  review of the work; decision log D84 records each. The git history is kept as it is, by the author's own decision of
  2026-12-21.
* **Open**, because each needs people, money or the author's own act: human labels, the provenance reviews, human
  coding of the S9 screening, the author's own review before upload, any spending (a second model family,
  `natural-pr-v2`, the downstream plan), SWE-chat's terms, any upload or submission, the repository's settings and
  release on GitHub, and the full privacy scan of the commits after D86, which needs files kept outside the repository
  ([`RELEASING.md`](RELEASING.md)).

## Not run

* Any human label, and so any agreement between human annotators.
* Any second model family, for the agents, the generators or the labelers.
* Any downstream training experiment (no GPU and no approved spending). A plan for one, not run and not adopted, is in
  `experiments/downstream_plan_v0.1-draft.md`, with its tested data step (`scripts/build_training_selection.py`; D82).
* The extension's S10 replay, its families and their run, `natural-pr-v2` (protocol §20).
* Any grading in Docker since 2026-12-15 (D87, D89): the sandbox runner and the patch filter changed after that (D98
  to D106) and were tested offline only; the workflow's Docker job runs only when started by hand and has not run.

## Changes

What each release contains is in [`CHANGELOG.md`](CHANGELOG.md); every decision, run and correction since the study
began, with its date, is in the decision log ([`docs/decision_log.md`](docs/decision_log.md)).
