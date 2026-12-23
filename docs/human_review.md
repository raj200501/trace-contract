# Human review: what is left, and how to do it

The four controlled tasks pass the nine checks that their task cards make from the repository's files alone. The task
cards in [`task_cards/`](task_cards/README.md) list those checks per task, with the command that runs each one again.
One mismatch that a machine can see is not among them: CS-02's scenario registers `R-new-content` as inferred, and its
reference contract records it as explicit (D86; [data card](data_card.md)). No task is accepted: acceptance needs
human review, and none has been done. This page says what that review covers, in what order and with which commands,
and which decisions the author has to take before it can start (decision log D88).

## Where things stand

* **No human review or label exists.** Every label is a proposal of the pre-specified automated rule D19. Every review
  of a reference requirement is the build session's (`builder`, a model). The paper and the README say so.
* **The acceptance gate gives 49 reasons** (`tracecontract accept-task tasks/<id> --dry-run`): 11 for CS-01, 16 for
  CS-02, 11 for CS-03 and 11 for CS-04.

  | what | items | where | what a person must do |
  |---|---|---|---|
  | provenance | 4 | `tasks/<id>/provenance.json` (`eligibility: pending_review`) | establish the source's permission basis, licence and redaction |
  | reference requirements | 20 (4, 6, 4, 6) | `tasks/<id>/contracts/reference.json` | review each, as the annotation guide's section 1 says |
  | condition-contract items | 25 (17 inferred, 8 unresolved) | `tasks/<id>/contracts/initial_only.json`, `full_session.json` | no procedure exists (decision 1 below) |

* **Labels.** The blinded review packet (the `review-packet` command below) holds 110 items for 111 candidates (28,
  27, 28 and 28 per task: the task's own 8 and its analysed fresh-v1 attempts); two CS-04 candidates have the same
  diff and share an item. Each task needs two reviewers, and `merge-reviews` merges only label files that cover every
  item.

Each task card lists its items by id and statement. The cards regenerate from the files
(`tracecontract task-card tasks/CS-0* --check`), so they stay in step with the gate.

## Decisions to take first

Decision log D84 settled the rules: the gate keeps checking the condition contracts, a provenance review goes in a
sidecar beside `provenance.json`, and `merge-reviews` may append human labels and reviews to the frozen task files,
with the merge's decision-log entry giving the new hashes. Four pieces that those rules need do not exist yet, and
two judgement calls are open:

1. **The condition contracts.** The initial-only and full-session contracts are model-written objects whose quality
   the study measures; they hold inferred and unresolved requirements by design, and the review packet does not show
   them. Either they are reviewed as the reference contract is, with human reviews appended (which changes the
   measured objects, a deviation to record), or the gate is amended to check the reference contract alone and the
   condition contracts are reported as experimental objects (a protocol change made after the data were seen, to be
   disclosed). Without one of these, no task can pass the gate, whatever the reviewers do.
2. **The provenance sidecar.** Its file name and fields are not defined, and no code reads it, so nothing can set a
   task's eligibility. Needed: a format (for example the reviewer's pseudonym, `reviewer_kind: human`, the date, the
   findings on permission, licence and redaction, the decision, and the sha256 of the `provenance.json` reviewed), and
   the gate reading it.
3. **Contract reviews apart from labels.** `merge-reviews` takes a reviewer's contract reviews only together with
   labels for every packet item; re-reviews and adjudicated reviews are appended by hand (annotation guide, section
   2). Whether a contract-only merge is allowed decides whether the 20 reference requirements can be reviewed before
   the 110 packet items are labelled.
4. **The frozen-input check after a merge.** A merge writes into files that D47 froze, and
   `scripts/verify_frozen_inputs.py` part (e) fails on any change to them; it does not read the hashes that the
   merge's decision-log entry gives. Needed: a rule for it, for example accepting only appended human reviews and
   labels whose new hashes the decision log lists, with a test that any other change still fails.
5. **CS-02 (D85).** Whether the CS-02 behaviours on which only the session agent's own tests reject valid attempts are
   requirements of the task. It changes what reviewers are asked to accept. `STATUS.md` gives the evidence.
6. **CS-01's `R-keep-meaningful`.** An explicit invariant whose statement calls `naturalsize` with the opt-in
   `strip_trailing_zero=True`, which the base's `naturalsize` does not have; the reviewers decide whether it stands as
   written (D11 records that CS-01's operationalisation was written after the first request's output was seen).

## The review, in order

1. **Provenance** (once decision 2 is taken): a reviewer per record establishes the permission basis, the licence and
   the redaction of the task's source, and records them in the sidecar.
2. **Contract review**: two reviewers per task review each reference requirement (annotation guide, section 1), and
   the condition-contract items if decision 1 asks for it. Disagreements are adjudicated as the annotation guide's
   section 2 says.
3. **Candidate labels**: the coordinator writes the packet outside any directory that an agent session can read (the
   command refuses such places), picks the seed, and keeps the key from the reviewers:

   ```bash
   .venv/bin/tracecontract review-packet tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 --strata fresh-v1 --out PACKET --key KEY --seed SEED
   ```

   Two reviewers per task label each of its items blind (annotation guide, section 2), and the coordinator puts each
   reviewer's file in its task's folder of the packet (`PACKET/<task>/labels_<reviewer id>.json`); then

   ```bash
   .venv/bin/tracecontract merge-reviews PACKET/*/labels_*.json --key KEY --dry-run
   ```

   and, when the dry run is clean, the same command without `--dry-run`. The merge, the dry run included, refuses
   while any task of the packet has fewer than two complete reviews (`--min-reviewers`, default 2).
4. **After the merge**: record the merge and the new hashes in the decision log (D84); regenerate the task cards
   (`tracecontract task-card tasks/CS-0*`); `tracecontract accept-task tasks/<id> --dry-run` lists what still blocks;
   and the published analysis can be run again under the human labels, beside the D19 labels, and reported as a new
   analysis.

Reviewers should not read the task cards before their labels are merged: the cards show the condition contracts'
requirements and the counts of labels by kind (annotation guide, section 0).

## What the review does not replace

The task cards' "not checked here" rows stay: the snapshots against their upstream commits (the network), the frozen
inputs against the git history, the recorded outcomes in the sandbox (Docker;
`tracecontract bench --baseline full_audited --out DIR`), and
the claims that rest on records outside the repository, such as the generating agents' audits.
