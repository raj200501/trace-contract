# Limitations

The study's limitations in full, moved from the top-level README, which keeps one line on each of the ten that matter
most there ([README, Limitations](../README.md#limitations)). They are ordered by their consequence for a reader who
would use these verifiers as rewards or rebuild tasks the same way: the labels first, then what the measurement cannot
show, then the departures from blind construction and the limits of the natural data; the scope of the tasks comes
last. "D*n*" is entry *n* of the [decision log](decision_log.md), and "paper §*n*" a section of the manuscript
([`paper/TraceContract-v0.1.0.pdf`](../paper/TraceContract-v0.1.0.pdf)). The caveats that go with each number of the
lead result are beside its table in the README and in [`results.md`](results.md).

## No human labels

The labels are rule-based model proposals (D19), and an independent model check disputes some of them. The analysis
queues all 79 analysed fresh attempts for human review, and `tracecontract review-packet ... --strata fresh-v1` puts
them in the blinded packet among each task's own held-out candidates, blinded as they are, and leaves out the excluded
CS-02-fresh-A-final-1. On the recorded tasks such a packet holds 110 items for 111 candidates (the pilot's 32 and the
79 attempts), because two CS-04 pilot candidates have the same diff and share an id. `tracecontract merge-reviews`
appends the attempts' labels to their files in the stratum (`tasks/*/strata/fresh-v1/candidates/`). No human label
exists yet.

## No optimisation pressure

**No training experiment and no optimisation pressure.** No training was run, and nothing here claims a model
improvement. No candidate was optimised against a verifier, so the false-acceptance rates say nothing about a verifier
used as a reward under optimisation, where a policy can search out what the verifier does not check (paper §8). A plan
for such an experiment, not run, is in `experiments/downstream_plan_v0.1-draft.md`.

## One model family

By the study's procedure, one model family produced the scenarios and reference contracts that define the labels
(written by the study's AI agent, the same model as the session agent), the sessions, contracts, verifiers,
candidates, label proposals, checks and both requirement mappers, the agents that map each recovered requirement to
the reference contract's. For several roles no record holds the model's identifier, so the release cannot confirm
this (paper Table 1).

## Shared requirements

**The labels and the requirement-list verifiers render the same requirements.** D19's reference checks and the
independent labeler are written from the reference contracts, and C1 to C4 from requirement lists reconstructed from
the first request (C1, C2) or the whole session (C3, C4), which for C3 and C4 cover every reference requirement. Where
the requirements, and the base's upstream tests that D19's regression norm keeps, omit a behaviour, they can be blind
to it together. *The audit and the sensitivity below are post hoc, exploratory (not pre-specified).* CMA-v2, an audit
of the labels' blind spots designed after the results (D85; paper Appendix J), finds such changes in CS-02, accepted
by all of them and rejected only by the session agent's own tests or by nothing
([`results/analyses/mutation-audit-v2/`](../results/analyses/mutation-audit-v2/README.md)). Whether those behaviours
are requirements of the task is the author's adjudication, which is open. A preservation norm that also labels invalid
the valid attempts which change such a behaviour, a sensitivity that CMA-v2's plan fixed, relabels 13 of them (CS-02
11, CS-03 2): C3, C4 and B2 then accept 15 of 42 invalid attempts and C1 35 of 42, and 32 of the 39 attempts that saw
the correction are valid ([`results.md`](results.md), the table under each labeling).

## Violators, not near misses

*Setting the violators against built near misses is post hoc, exploratory (not pre-specified).* The 27 correction
violators are what attempts without the correction happened to make, not near misses built to break a targeted
requirement, and C3's, C4's and B2's acceptance of none of them is measured on them alone. Their margins differ by
family ([`results.md`](results.md#margins-of-the-correction-violators); paper Appendix E): every CS-01 violator fails
every check of C3 and C4, 8 of the 14 of each on the correction's interface (a TypeError on `strip_trailing_zero`, a
keyword that only the correction introduced), while in CS-04, where every violator breaks R-zero-step, each of C3, C4,
B2 and B1 rejects all 10 through one check, C3's and C4's one check on R-zero-step. Where near misses were built,
these verifiers accept some invalid candidates. Of the construction pilot's 22 under construction-intent labels, its
20 near misses among them, C3 and C4 accept 3 and B2 5; of the natural case studies' invalid candidates under rule
D19, C3, C4 and B2 accept 2, 2 and 1 of NP-04's 4 and 1, 1 and 1 of NP-19's 4, each accepted candidate a near miss
(paper §8). These pools were built, not sampled from agent attempts, and the pilot's counts rest on what each
candidate was built to break, not on a check of it.

## Four task families

**Four task families,** so all rates are descriptive.

## Controlled sessions

**The lead results come from controlled sessions,** with scripted corrections designed by the study; the natural arm
adds case studies only. `fresh-v1` reuses the pilot's four families and frozen verifiers, and was designed after the
pilot's results were known: it adds held-out candidates, not families.

## Asymmetric reference-check review

Only CS-02's reference checks went through a review-and-fix loop (D33); the checks that label the silent-loss attempts
of CS-03 and CS-04 were frozen, and used for labels, before that loop existed, and were never reviewed (paper §8, item
2). On the fresh attempts the independent labeler agrees with them on every CS-03 and CS-04 attempt (its 2
disagreements are in CS-02).

## Held-out discipline

**The held-out discipline is imperfect,** and each departure is disclosed in decision log D31, D37, D40, D41 and D44:

* generators and reference-check writers ran as the same user in the repository checkout, so separation rested on
  instructions and on audits of their tool inputs (tool outputs showed held-out file names to some agents);
* the held-out generators, the reference-check writers and their reviewers shared the build session's scratch
  directory, which also held other agents' working files and some material derived from candidates. The first audit
  treated only its sealed subfolders as forbidden. A stricter re-audit, which treats the whole directory as forbidden,
  found no read of candidate, verifier or sealed material. Some listings showed file names (`git status` among them,
  which named held-out CS-02 candidate files), and one reviewer of CS-02's checks read all of another reviewer's test
  runner there, which holds no candidate or other verifier material (`strict_reaudit` in
  `tasks/*/labels/generator_audit.json`; D44, D46);
* near-miss generators had and ran B1's tests (D37), so B1's outcomes on near misses are not blind to construction;
* three held-out candidates duplicate a development attack;
* the reference checks were written while the pools were being generated; CS-03's were frozen before its pool was
  registered, and CS-02's were revised mostly after its pool was complete;
* the prompts of 2026-11-18 (CS-01's near misses, and all of CS-02's held-out candidates and reference checks) differ
  from the earlier CS-03/CS-04 prompts, which CS-01's alternatives and reference checks also used;
* CS-04's B1 was re-selected after its pool existed;
* the hash of each scored check list was added only after the run `pilot-v0.3`, and only the four independent-label
  specs record a freeze time, so the freeze order of the other 28 verifiers rests on git history.

## The fresh attempts' context

**The fresh attempts' context held harness material:** an environment block naming the study repository and the build
session's scratch directory, and the build session's task-list reminders ([How the measurement works](method.md)). It
holds no reference, verifier, candidate or label, but it names the study repository, so an attempt may infer that it
is part of a study (paper §8, item 5).

## Forgeable repository-test baseline

**Repository-test baseline (B1):** it imports candidate code into its reporting process, so an adversarial candidate
can forge its report. A characterisation probe in the test suite shows this. B1 also includes tests that the session
agent wrote.

## Natural data

[SWE-chat](https://huggingface.co/datasets/SALT-NLP/SWE-chat) is blocked on its access terms, which only the author
can accept (D4). Two ungated, openly licensed sources were taken up for screening as separate populations (D47):

* [Trace Commons](https://huggingface.co/datasets/trace-commons/agent-traces): all 30 sessions were screened and
  rejected, none reconstructable;
* [AIDev](https://huggingface.co/datasets/hao-li/AIDev) v5 pull-request review threads: six families were built and
  graded in `natural-pr-v1` (D75 to D78) and are reported as exploratory case studies, with no pooled rate. A
  reviewer's comment is not an in-session correction from the requester, and the reference is the addressing commit,
  not an oracle. The extension's replay (S10) was stopped at a usage limit (the build session's agents reached the
  account's weekly usage limit, D66) and is to be redone, with its own run, `natural-pr-v2` (protocol §20).
* The committed scan's `--aidev-logins` mode loads the logins connected to the first S9 sample only. A one-off scan
  with both samples found no person's login (D66); the scan keeps that scope until the extension's S10 is redone, and
  loading the extension's logins then needs a rule for organisation accounts (D66, D84).

## The acceptance gate

**No task passes the acceptance gate,** the check that a task is ready for evaluation: among other conditions, its
provenance is eligible and a human review has accepted each requirement that needs one, and no requirement has one
([How the measurement works](method.md), "Evidence-linked contracts"). `evaluate` runs a task that has not passed
it only with `--pilot`, so every run is an automated pilot; `tracecontract accept-task tasks/<id> --dry-run` lists
what each task lacks.

## What the tasks cover

The controlled tasks can serve as a narrow benchmark of verifiers, not of agents ([`benchmark.md`](benchmark.md)).
Their scope:

* **Tasks:** four small Python libraries under the MIT licence (humanize, tinydb, inflection and more-itertools, in
  CS-01 to CS-04), each with a recorded agent session, a scripted correction, a reference solution and a reference
  contract.
* **Candidates:** the 79 analysed fresh-agent attempts (`fresh-v1`), and the construction pilot's 32 held-out
  candidates (per family the pre-correction state, 2 alternatives and 5 near misses), graded in a Docker sandbox. The
  construction pilot's candidates are not in the bench's pool.
* **Labels:** proposed by the pre-specified rule D19 and compared with a second labeler, per-requirement checks that
  an agent of the same model family wrote from the reference contract; no human labels exist
  ([`human_review.md`](human_review.md) says what the human review needs).
* **Not covered:** other languages, sessions with several or conflicting corrections, natural user sessions (the six
  natural pull-request-review families are case studies, published as identifiers, hashes and outcomes), verifiers
  under optimisation pressure, and human judgement.
