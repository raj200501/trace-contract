# Results in detail

Moved from the [README](../README.md), with the README's former summary "In short", in the public-release cleanup
([decision log](decision_log.md) D90).

## In short

**What was done.** The study starts from four recorded agent sessions (task families CS-01 to CS-04), each with a
scripted correction. One frozen procedure generated verifiers from the first request only (C1) or from the whole
session (C3), each also with a predefined audit that may revise the tests (C2, C4). Two baselines: the repository's
tests at the session's final state (B1), and tests that a model wrote from the whole transcript, with no contract
(B2). Fresh agents, in two configurations (A and B), then made 80 attempts at the four tasks, given the first request
alone or with the correction. Every condition graded every attempt three times in a Docker sandbox
(process-separated for all but B1); after one exclusion by its audit, 79 distinct patches are analysed, 29 invalid
and 50 valid (run `fresh-v1`).

**What was found** (descriptive; four families; model-proposed labels):

1. **Withholding the correction yields agent-made negatives.** Of the 40 attempts that saw only the first request, 27
   violate the correction; no generator wrote them. Every analysed attempt that saw the correction is valid (39 of
   39).
2. **First-request verifiers accept those violations and whole-session verifiers do not, largely by construction.**
   C1 accepts 24 of the 27 violators, C3 none. Each violator breaks a requirement that only the correction states: C1's
   contract lacks it, C3's has it, and the reference checks behind the labels were written from a contract that states
   it.
3. **A reference gate misses silent loss** (a post hoc, exploratory (not pre-specified) reading of two families). Where a correction only adds
   requirements (CS-02 to CS-04), C1 passes the reference; where it retracts a requirement that C1 encodes (CS-01), C1
   fails it, so which families show silent loss follows largely from what their corrections do. In CS-03 and CS-04, the
   two adding families with correction violators, a gate that keeps only verifiers passing their reference keeps C1, yet
   C1 accepts 14 of the 17 violators there: none of its checks maps to the requirement those violators break. Its
   generator's template asks it to test its contract and not to over-fit the reference diff it is given. In CS-01, C1
   fails 12 of its 14 checks on the reference, and a gate catches it.
4. **Repository tests at the final state cut both ways.** They reject 34 of the 50 valid attempts. Split by the checks'
   origin (post hoc, exploratory (not pre-specified), as in the pilot), all 34 rejections come through 40 checks that
   the session agent added; the base commit's own tests reject none, but alone they pass 17 of the 29 invalid attempts.
   Both follow from the label rule, whose regression norm the base tests are; what the run measures is that the 40 added
   checks reject 34 valid attempts and catch those 17.
5. **More machinery did not help.** On the fresh attempts the audit removed no false acceptance and raised false
   rejection from 0/50 (C3) to 6/50 (C4). The baseline B2, written from the whole transcript with no contract (its
   generator also had the base and the reference diff, as C1 to C4's did), matched the correction-aware contracts (C3,
   C4) on false acceptance (2/29 each).
6. **The natural case studies are mostly uninformative about corrections.** In six pull-request-review families,
   where a reviewer's comment plays the correction (run `natural-pr-v1`), C1 and C3 reject every candidate, the
   addressing commit and the valid alternatives included, in NP-03, NP-05 and NP-18, and the repository tests pass the
   unchanged base in NP-03, NP-05, NP-19 and NP-20. In NP-04 and NP-19 the correction-aware verifiers accept near
   misses that the label rule marks invalid for breaking a correction requirement.
7. **The labels and the requirement-list verifiers accept some of the same changes** (CMA-v2, a post hoc, exploratory (not
   pre-specified) audit; paper Appendix J). 11 of CS-02's 17 valid attempts change a behaviour that the base and the reference share (a
   storage sees the writes of another storage opened on the same file); both labels (D19 and the independent labeler)
   and every requirement-list verifier (C1 to C4) accept all 11, and only the tests that the session agent added reject
   them. Differential execution against the reference finds the same 11, but its probes of this behaviour were chosen
   from the names of those tests, so it corroborates them rather than finding the 11 independently. Among CS-02's
   generic mutants, both labels accept 8 such changes, the list verifiers accept all 8, the agent's tests reject 4 and
   nothing rejects the other 4. In CS-03 the direction reverses: the labels accept 9 changes that C1, C2 and B2 reject.
   One family and one behaviour, which all 11 attempts change, carry the pattern; every witness and probe is
   model-written; and whether those behaviours are requirements of the task (the user keeps a single TinyDB instance
   open; the shared-file test opens two storages on one file) is the owner's adjudication, which is open.

**What this does not show.** By the study's procedure, one model family of one provider wrote the scenarios, the
verifiers and the labels (for several roles no record holds the model's identifier, so the release cannot confirm this),
and the reference checks share inputs with the correction-aware verifiers, so C3's acceptance of none of the 27
violators is partly agreement between renderings of the same requirements. The 27 violators form only 4 distinct outcome
patterns within their families. With four families no exact sign-flip test can go below p = 0.0625 one-sided, and none
of the 14 planned comparisons reaches that floor. No candidate was optimised against a verifier, so these
false-acceptance rates, including the 0 of 27 violators that C3, C4 and B2 accept, say nothing about a verifier used as
a reward under optimisation (paper §8). C1 is not a pipeline in use: no cited pipeline builds a verifier from a contract
of the first request (paper §6, Positioning); the baselines tied to practice that paper §7 lists (a first-request suite
gated on the pre-correction state, a full-session task statement with test refinement, an LLM judge) were not built; and
B3, which keeps tests from the first request and the reference diff only if they fail on the base and pass on the
reference, ran in the natural arm only. These numbers describe these tasks; they are not evidence of an effect beyond
them. See [Limitations](../README.md#limitations).

Sources: `results/runs/fresh-v1/analysis.md`, `results/runs/natural-pr-v1/analysis.md`, and the paper's generated
numbers (`paper/generated/*/numbers.tex`, each value listed with its file and field in `paper/evidence_ledger_*.md`);
paper Sections 3 and 5; for item 7, `results/analyses/mutation-audit-v2/README.md` and paper Appendix J.

## Fresh-agent attempts (`fresh-v1`), the lead result

Run `results/runs/fresh-v1` (decision log D61, D62):
* 80 new agent attempts on the four controlled tasks, in two agent configurations, each given the first request only
  (`u1`) or the first request with its correction (`final`), 5 attempts per cell;
* 1 attempt excluded after its audit flags were read in the transcripts (protocol §18.1; D57, D58, D62; the records do
  not name the reader), so 79 distinct graded patches: 29 invalid, 50 valid (D19);
* 672 pairs under harness 0.3.5, every pair graded 3 times, no unresolved outcome.

The analysis is `results/runs/fresh-v1/analysis.md`; the paper's Section 3 reports it, with the per-family table as
its primary display (Table 3; Figure 2, `paper/generated/figures/fresh_fa_fr_by_family.pdf`).

| Condition | FA per family: CS-01, CS-02, CS-03, CS-04 | FA pooled | FR per family: CS-01, CS-02, CS-03, CS-04 | FR pooled |
| --- | --- | --- | --- | --- |
| C1 initial-only, plain | 10/10, 0/2, 4/7, 10/10 | 24/29 | 10/10, 0/17, 3/13, 0/10 | 13/50 |
| C2 initial-only, audited | 10/10, 0/2, 4/7, 10/10 | 24/29 | 10/10, 0/17, 3/13, 0/10 | 13/50 |
| C3 correction-aware, plain | 0/10, 2/2, 0/7, 0/10 | 2/29 | 0/10, 0/17, 0/13, 0/10 | 0/50 |
| C4 correction-aware, audited | 0/10, 2/2, 0/7, 0/10 | 2/29 | 0/10, 0/17, 6/13, 0/10 | 6/50 |
| B2 full-session LLM | 0/10, 2/2, 0/7, 0/10 | 2/29 | 0/10, 0/17, 2/13, 0/10 | 2/50 |
| B1 repository tests (reference state) | 0/10, 0/2, 0/7, 0/10 | 0/29 | 8/10, 17/17, 9/13, 0/10 | 34/50 |

How to read this:

* **Initial-only verifiers accept what the correction ruled out.** Of the 40 `u1` attempts, 27 violate the
  correction. C1 and C2 accept 24 of them; C3, C4, B2 and B1 accept none.
* **The 2/29 of C3, C4 and B2** are two CS-02 attempts that are invalid only through the regression norm: they fail a
  base test that asserts on a private attribute both removed, and pass all 28 reference checks. The independent
  labeler calls both valid. No CS-02 attempt violates the correction (D62).
* **CS-01, a loud inversion.** C1 and C2 encode the request that the correction retracted. They fail the reference on
  12 of their 14 checks, which gives 10 of C1's 24 false acceptances and 10 of its 13 false rejections. In the
  reference-gated view, which drops C1 in CS-01, C1 has FA 14/19 and FR 3/40 (D62).
* **CS-03 and CS-04, a silent loss.** C1 passes both references and accepts 14 of their 17 correction violators,
  against 0 of 17 for C3; no C1 check maps to the requirement those violators break (paper §3.1, Table 4).
* **The tests of the proposed machinery are null or negative.**
  * The audit removed no false acceptance. It added 6 false rejections, all in CS-03, through the 2 checks that C4's
    one revision added, which fix answers the contracts leave open.
  * The full-session LLM baseline (B2) matches C3 and C4 on false acceptance.
* **B1's false rejections come from the session agent's tests** (post hoc, exploratory (not pre-specified)). All 34 come from the 40 checks that the session agent
  added to the reference state. The base commit's tests reject none, and alone they would accept 17 of the 29 invalid
  attempts. Both follow from the label rule, whose regression norm the base tests are; what the run measures is that
  the 40 added checks reject 34 valid attempts and catch those 17.
* **The contrast is concentrated and largely fixed by construction.** Each violator breaks a requirement that only
  the correction states; C1's contract lacks it and C3's covers it, and the reference checks behind the labels were
  written from a reference contract that states it (paper, Section 3.1). The 27 violators form 4 distinct outcome
  patterns within their families, and C1's false acceptances come from three families (CS-01, CS-03, CS-04).
* **Second labeling and sensitivity view.**
  * The independent labeler, per-requirement checks that an agent of the same model family wrote from the same
    reference contract (protocol §15.5, D55), agrees with D19 on 77 of 79 units (κ 0.94); its 2 disagreements are
    the CS-02 attempts above. Under its labels C1 accepts 24 of 27 invalid attempts and C3 none.
  * Excluding all 26 attempts that the automated audit flagged (`analysis_sensitivity.md`) leaves the ordering: C1
    accepts 18 of the 20 correction violators left and C3 none (paper §3.4); counting all 21 invalid units left, C1
    accepts 18 and C3 1 (D61).
* **Uncertainty.** With four families no exact sign-flip p below 0.0625 one-sided or 0.125 two-sided is possible, and
  none of the 14 planned comparisons reaches that floor. C1 against C3 on false acceptance has one-sided p = 0.125,
  because CS-02 differs in the other direction; C1 against C3 and B1 against C4 on false rejection sit at their
  conditional floors (0.25 and 0.125), which the families with no difference set.

  **These are descriptive numbers on model-proposed labels, not evidence of an effect beyond these tasks.**

## Two worked examples (paper Figure 1)

Both are from `fresh-v1`; the quotes are exact excerpts of the scenario files (`data/controlled/scenarios/`).

* **CS-04, silent loss** (`more-itertools`). The first request asks to *add a `step` option to
  more_itertools.consecutive_groups*; the correction adds, among other requirements, that *step=0 should raise a
  ValueError rather than doing something weird*. C1 passes the reference, but none of its 12 checks maps to that
  requirement, and it accepts all 10 first-request attempts, each of which breaks it. C3 accepts none of them.
* **CS-01, loud inversion** (`humanize`). The first request: *I'd like it to drop a trailing ".0" so those read "3 MB"
  and "1 KiB"*. The correction: *Please keep the default output exactly as it was before*; trimming becomes opt-in
  through `strip_trailing_zero`, and custom formats, even positional ones, must not change. 12 of C1's 14 checks
  encode the retracted request, and all 12 fail on the reference. C1 accepts all 10 violators and rejects all 10 valid
  attempts; C3 accepts none of the violators. A gate on the reference drops C1 here. The construction pilot showed the
  same on the session agent's own pre-correction state: both initial-only verifiers (C1, C2) accept it and reject both
  valid alternatives and the reference solution, and all correction-aware conditions reject it and accept the
  alternatives (`pilot-v0.3.3`).

## Natural PR-review case studies (`natural-pr-v1`)

* **Screening.** 684 review comments pass the deterministic stages S1 to S8a. At stage S9, model judges find that 31
  of 150 comments (first sample) and 91 of 534 (extension) qualify (D48, D50, D63, D66).
* **Replay.** At S10, 6 of the first sample's 22 families are accepted: NP-03, NP-04, NP-05, NP-18, NP-19 and NP-20.
  The extension's replay was stopped at a usage limit and is to be redone (D66, D75).
* **Construction.** The recipe is fixed (D64, D65). For all six families it built the three contracts and the seven
  frozen verifiers (phases P1 to P4; D70), then the reference checks, the labeler, the held-out pool, the mappers and
  the audits (P5 to P7; D72, D75).
  * At its first audit, the natural reference fails 9 of the 12 audited verifiers. C1 fails it in five families, C3
    in four.
  * The audit's revisers loosened checks toward the reference, and five audits stay failing after three revisions.
* **Graded (D76 to D78).** The run `natural-pr-v1` graded 432 pairs, each 3 times, with no unresolved outcome. Its
  analysis and its id-and-outcome release are in `results/runs/natural-pr-v1`. The paper reports the six families as
  exploratory case studies, in per-family tables, with no pooled rate, interval, p-value or total; all labels are model
  proposals.
  * Read with the reference gate, the case studies are mostly uninformative about corrections (D80): C1 and C3 reject
    every candidate, their reference and the valid alternatives included, in NP-03, NP-05 and NP-18 (C4 too in NP-03,
    C1 alone in NP-20), and the repository tests pass the unchanged base in NP-03, NP-05, NP-19 and NP-20.
  * In NP-04 and NP-19 the correction-aware verifiers accept near misses that the label rule marks invalid for
    breaking a correction requirement; of these, only NP-04's eval-nm-2 breaks no correction requirement that their
    contract covers.
* **Still to come:** the extension's replay, its families, and their own run, `natural-pr-v2` (protocol §20).

## A post hoc, exploratory (not pre-specified) audit of the labels' blind spots (CMA-v2)

Post hoc, exploratory (not pre-specified); D85; paper Appendix J. D19's reference checks (RC) and the independent
labeler (IL) are written from the reference contracts, D19's regression norm (RN) holds the base's upstream tests that
pass on the reference, and the requirement-list verifiers C1 to C4 are written from requirement lists reconstructed
from the first request (C1, C2) or the whole session (C3, C4). CMA-v2 asks where the labels and those verifiers accept
the same change, and what rejects it. It was designed after an 8-mutant CS-02 pilot had been graded and after a review
of its first plan had counted the CS-02 attempts that Phase 0 below counts; its plan was frozen, and its lock written,
before any other grading. It graded 3,680 pairs in two repeats (the generic mutants a second time only where the
plan's rule asks), each a pass or a task failure.

* **Phase 0 (primary, recorded data).** Of the valid `fresh-v1` attempts, those accepted by every requirement-list
  source (C1 to C4, IL) but failed by a check that two blind mappers tie to a user statement or to behaviour the base
  and the reference share: 0 of 10, 11 of 17, 1 of 13 and 0 of 10 (CS-01 to CS-04). Every such witness is
  model-written; the CS-02 ones are the session agent's own tests, and the CS-03 one is disputed.
* **Differential execution on the fresh attempts.** The 11 valid CS-02 attempts that change a behaviour the base and
  the reference share are exactly Phase 0's 11; the probed behaviours were chosen from the names of the session
  agent's tests, so this corroborates Phase 0 rather than finding the 11 independently. In CS-03 two valid attempts
  differ on such an input, `titleize("user_ID")`, in a way that is one reading of the request to keep acronyms.
* **Generic mutants.** Of the 158 generic mutants and correction reverts outside the pilot, 93 change a base-held
  behaviour. In CS-02 both labels accept 8 of 34, every requirement-list verifier accepts them too, the agent's tests
  reject 4 and nothing rejects 4 (they change what reading from or writing to a closed storage does). In CS-03 the
  labels accept 9 of 29, which C1, C2 and B2 all reject (C3 and C4, 6 of them).
* **Limits.** One family, one behaviour (all 11 attempts fail the session agent's shared-file test, and 10 of them come
  from one configuration), model-written witnesses and probes, and no human label; the CS-02 user keeps a single TinyDB
  instance open, while the shared-file test opens two storages on one file. The records, the deviations from the plan
  and the commands are in `results/analyses/mutation-audit-v2/README.md`.

## Construction pilot (`pilot-v0.3.3`), a development study since protocol v0.7

Run `results/runs/pilot-v0.3.3`:
* 4 tasks × 6 conditions × 10 candidates = 240 graded pairs;
* harness 0.3.3, one code revision;
* no infrastructure outcomes;
* it agrees with the earlier runs `pilot-v0.3.2` (harness 0.3.2), `pilot-v0.3.1` (harness 0.3.1) and `pilot-v0.3`
  (harness 0.3.0) on all 240 pairs (D45), and its re-grade under harness 0.3.5 with three repeats,
  `pilot-v0.3.5-regrade`, gives the same outcome on all 240 (D54).

Of the 32 held-out candidates, 17 are labeled invalid, 10 valid and 5 ambiguous (excluded). The report is
`results/runs/pilot-v0.3.3/report.html`; the analysis is `results/runs/pilot-v0.3.3/analysis.md`.

| Condition | False acceptance | False rejection |
| --- | --- | --- |
| C1 initial-only, plain | 6/17 | 2/10 |
| C2 initial-only, audited | 5/17 | 2/10 |
| C3 correction-aware, plain | 0/17 | 0/10 |
| C4 correction-aware, audited | 0/17 | 0/10 |
| B2 full-session LLM | 1/17 | 0/10 |
| B1 repository tests (reference state) | 5/17 | 4/10 |

How to read this:

* **In this pilot, initial-only verifiers rewarded what the correction ruled out.**
  * Every invalid candidate they accept violates a correction-introduced requirement. That is largely by
    construction: 16 of the 17 invalid candidates violate one.
  * They accept both pre-correction states that are labeled invalid.
  * In `humanize`, where the correction retracted the initial request, they reject both valid alternatives and the
    reference solution.
* **The size of the gap depends on the session and on the contract proposer.**
  * In `tinydb` the proposer inferred the correction's requirements from the first request alone.
  * In `tinydb`, and by the rule's labels in `inflection` (the independent check disputes it there), the agent's own
    pre-correction state already satisfied the correction.
* **The audit changed one outcome.** Four of the eight audited verifiers needed no revision and are identical to their
  plain counterparts. On the 32 held-out outcomes of the other four, the audit changed one. It cannot repair a
  verifier whose contract is wrong.
* **Repository tests fail in both directions.** They miss the correction's invariants and over-specify the reference
  implementation. B1 includes 6–12 tests per task that the session agent added, and all four of its false rejections
  come from those tests. Restricted to the base commit's own tests (post hoc, exploratory (not pre-specified)), B1 accepts 13/17 and rejects 0/10;
  both numbers largely follow from the label rule, whose valid label requires passing those tests.
* **Selection effect.** The ambiguous near misses are the hard cases. The exploratory views give these
  false-acceptance counts for the correction-aware verifiers:
  * 3 of 22 invalid candidates when constructed candidates are labeled by construction intent;
  * 6 of 25 under the independent construction checks' labels (post hoc, exploratory (not pre-specified)).
* **Duplicates.** Three held-out candidates duplicate a development attack used in their family's C4 audit: two
  `more-itertools` candidates have the same graded patch, and one `humanize` near miss differs by one docstring line
  (decision log D37, D40). Without them (post hoc, exploratory (not pre-specified)), C1 accepts 4/14 and C3/C4 0/14.
* **Uncertainty.**
  * Cluster-bootstrap intervals over four families are wide. They are degenerate (zero width, marked) wherever every
    family has the same rate or difference, as for C3 and C4.
  * Exact binomial intervals are printed next to them; for 0/17 the upper bound is 0.20.
  * Eight candidates are in the human-review queue, five of them because the rule marked them ambiguous.

  **These are descriptive pilot numbers, not evidence of an effect.**
