# Status

Last updated: 2026-12-22 (UTC). The results and their caveats are in the [README](README.md) and
[`docs/results.md`](docs/results.md), the method and how to reproduce it in [`docs/method.md`](docs/method.md) and
[`docs/reproduce.md`](docs/reproduce.md), every decision, run and correction in
[`docs/decision_log.md`](docs/decision_log.md), and an index and glossary in [`docs/README.md`](docs/README.md). Earlier
versions of this page also listed what was built and tested, the pilot's findings and the reviews by model agents (git
history keeps them). Nothing here is peer reviewed, and no human labels exist.

## Where the study stands

* **Lead result: fresh-agent attempts (`fresh-v1`, D61, D62).** 80 new agent attempts on the four controlled tasks, 79
  distinct graded patches, harness 0.3.5 with 3 repeats. Of the 40 attempts that saw only the first request, 27 violate
  the correction. The initial-only verifiers (C1, C2) accept 24 of them; C3, C4, B2 and B1 accept none. This contrast is
  largely fixed by the design (D80): each violator breaks a requirement that only the correction states, which C1's
  contract lacks and C3's covers. By the study's procedure every model-written artifact, the labels included, comes from
  one model family of one provider; the corrections were scripted by the study's agent; and no candidate was optimised
  against a verifier, so these rates say nothing about a verifier used as a reward under optimisation (paper §8, items
  3, 7 and 8).
  * The audit removed no false acceptance and added 6 false rejections (C4, CS-03).
  * B2 matches C3 and C4 on false acceptance.
  * All 34 of B1's false rejections come from tests the session agent added (a split by the checks' origin: post hoc,
    exploratory (not pre-specified), as in the pilot).
  * Labels are model proposals: the independent labeler, a model labeler of the same model family written from the same
    reference contract, agrees with D19 on 77 of 79 units. The study has four families, so no two-sided p below 0.125 is
    possible, and the result is descriptive.
* **Construction pilot (`pilot-v0.3.3`).** A development study since protocol v0.7. Its re-grade under harness 0.3.5
  gives the same outcome on all 240 pairs (D54).
* **Natural PR-review arm (`natural-pr-v1`).**
  * Screening is done for both samples: 31 of 150 and 91 of 534 comments qualify at S9 (model-judged; D63, D66).
  * S10 is done for the first sample (6 of 22 families accepted); the extension's S10 was stopped and is to be redone.
  * At the first audit, the natural reference fails 9 of the 12 audited verifiers. Five audits stay failing after three
    revisions (D70; under D27 a failing audit is frozen as it stands).
  * `natural-pr-v1` graded the six families, and its analysis is published in `results/runs/natural-pr-v1` (D76 to D78).
    The paper reports them as exploratory case studies, per family only.
  * Read with the reference gate, a reading written after the analysis (post hoc, exploratory (not pre-specified); D80),
    the case studies say little about corrections: C1 and C3 reject every candidate, their reference included, in NP-03,
    NP-05 and NP-18 (C4 too in NP-03, C1 alone in NP-20), and the repository tests pass the unchanged base in NP-03,
    NP-05, NP-19 and NP-20. In NP-04 and NP-19 the correction-aware verifiers accept near misses that the label rule
    marks invalid for breaking a correction requirement.
* **A post hoc, exploratory (not pre-specified) audit of the labels (CMA-v2, D85; `results/analyses/mutation-audit-v2/`,
  paper App. J).** A review of its plan's first version had already counted the 11 CS-02 attempts below, and its plan
  was frozen, and its lock written, before any grading other than an earlier 8-mutant pilot's. Of the 50 valid fresh
  attempts, 12 are accepted by every requirement-list source (C1 to C4, IL) yet fail a check, model-written like every
  witness here, that two blind mappers tie to a user statement or to behaviour the base and the reference share. 11 are
  in CS-02: only the session agent's own tests reject them, and they are exactly the 11 valid attempts that differential
  execution finds changing such a behaviour, with probes chosen from the names of those tests. The CS-03 member is
  disputed. Among CS-02's generic mutants that change such a behaviour, both labels accept 8, every list verifier
  accepts them too, the agent's tests reject 4 and nothing rejects 4; in CS-03 the labels accept 9 that C1, C2 and B2
  reject (C3 and C4, 6 of them). Whether the CS-02 behaviours are requirements is the owner's adjudication, which is
  open (Blocked).
* **Manuscript (`paper/`).** Restructured after an independent review by model agents (D79) and revised after a fresh
  verification by model agents (D80); every number in its text is a generated macro with a ledger entry, apart from
  identifiers, version names, protocol section numbers and the fixed date (`paper/check_numbers.py`). D91 and D92
  corrected Section 10's sentences on re-grading, two passages of Section 1 and Section 10's row in Appendix I. D94
  set its date to the release's, December 22, 2026, and added the PDF of release `v0.1.0` to the repository
  ([`paper/TraceContract-v0.1.0.pdf`](paper/TraceContract-v0.1.0.pdf)). The author's own review before any upload
  remains; [`paper/README.md`](paper/README.md) gives the steps for posting.

## What remains for the natural arm

Protocol v0.12 §20.2 (D71) gives each sample its own run, so what remains is the extension's:

1. Redo the extension's S10 (19 families, D66) and build its newly accepted families through D64's phases P1 to P7 with
   `experiments/natural_workflow/natural_phase.js` (args `{task, phase, transcripts, config_b_model}`), running
   `scripts/record_phase_end.py` and committing the log alone after each phase (the P5 line pushed before P6, F7).
2. Propose D19's labels, run the pre-flight and the run `natural-pr-v2`, which grades the extension's families on its
   own (§20.2, §20.3), then analyse and publish it.
3. Before reading its results, read D70's observations: the natural reference often fails its own contract.

## Blocked (needs people, money or the owner's own act)

* **Human annotation.** Contracts, the 32 held-out candidates and the 79 analysed fresh attempts need review by two
  qualified human reviewers per task, from the blinded review packet ([`docs/human_review.md`](docs/human_review.md),
  [`docs/annotation_guide.md`](docs/annotation_guide.md)). The paper's central claim needs these labels. No human label
  exists yet. Human review alone cannot open the acceptance gate (`tracecontract accept-task tasks/<id> --dry-run` lists
  every reason), because the documented procedure does not provide two of the things it requires (D51):
  * an `eligible` provenance record: no command sets it, and every record is `pending_review`;
  * initial-only and full-session contracts without unresolved or unreviewed inferred requirements: the gate checks
    every contract a task lists, these contracts hold unresolved requirements by design, and the blinded review packet
    covers only the reference contract.
* **Whether the CS-02 behaviours of CMA-v2 are requirements** (D85). The audit's plan leaves to the owner whether the
  behaviours on which only the session agent's own tests reject valid CS-02 attempts are requirements of the task: a
  storage sees the writes of another storage opened on the same file; writing after a change of directory still writes
  the original file; writing through a symbolic link keeps the link. If they are, the label rule is blind on 11 valid
  attempts; if not, those tests over-specify there. The build session did not decide it under D84: it turns on what the
  task's user wanted, and the records bear on that without settling it: the user says that their app keeps a single
  TinyDB instance open for its whole lifetime and reads through it, the reference contract adds that a database opened
  on the file afterwards sees the writes, and the shared-file test keeps a second storage open on the same file (plan
  §11, threat 4). It stays open.
* **Natural data (SWE-chat).** The dataset's access terms must be accepted by the owner, and no gated file has been
  downloaded. The two ungated, openly licensed sources need neither and were taken up for screening: all 30 Trace
  Commons sessions were rejected, and AIDev v5 pull-request review threads gave six families (D75 to D78). Pull-request
  review comments do not count as user corrections for the claim (D47; D84).
* **Harbor `no-network` on the build host.** Harbor rejected `no-network` on the study's build host (the rejection was
  observed; its cause was not probed). Exported tasks declare `no-network`, and a `local-validation` variant is used
  only for oracle/no-op checks.

## Owner decisions (D84)

* **Settled** on 2026-11-25, on the owner's instruction to settle them (D84), none by a review of the work; decision log
  D84 records each. The git history is kept as it is: D84 kept it on that instruction, D86 put the question to the
  owner, and the owner decided on 2026-12-21 to keep it (D93).
* **Open**, because it needs people or money: human labels, the provenance reviews, human coding of the S9 screening,
  the author's own review before upload, any spending (a second model family, `natural-pr-v2`, the downstream plan),
  SWE-chat's terms, and any upload or submission.
* **The owner's steps on GitHub**, which the build session's access refused (D90; on 2026-12-22, the default branch
  and the release again, D94, and the push of the release's tag, D95):
  * make `main` the default branch (the repository's Settings, General, Default branch);
  * set the repository's description and topics (the About panel of the repository's page), for example the
    description in `pyproject.toml` and the keywords of `CITATION.cff`, hyphenated;
  * publish the release `v0.1.0` that the paper's §10 names, with its tag: on the Releases page, draft a new
    release, create the tag `v0.1.0` on publish with the commit of D95 as its target (the newest commit of
    `main` as the build session left it), attach
    [`paper/TraceContract-v0.1.0.pdf`](paper/TraceContract-v0.1.0.pdf), and take the notes from
    [`CHANGELOG.md`](CHANGELOG.md), with each link made absolute, the path after
    `https://github.com/raj200501/trace-contract/blob/v0.1.0/`. The PDF is the build of the release's paper
    files; it carries the paper's date, December 22, 2026, the release's date (`\date` in `paper/main.tex`;
    fixed in D84, moved in D86 and D94), which `date-released` in `CITATION.cff` also gives.
* **The full scan of the commits after D86** (`f636f94` onwards), which were pushed after a scan with the generic
  rules only: the private markers, the AIDev files and the natural data were not available to the build session
  (D87 onwards). Run the pre-push scan of [`paper/README.md`](paper/README.md), with the private markers and the
  natural checks, after `git fetch origin`, on a branch made from `origin/main` whose upstream is a branch at
  `04682b5` (D86), so that it scans exactly those commits: `git log --oneline @{upstream}..HEAD` must list
  `f636f94` (D87) up to the newest commit of `main`, and the scan must exit 0. The scan prints no commit count, so
  an empty or a shorter range, from a stale `origin/main`, would also pass. Afterwards,
  `git switch main && git branch -D scan-after-d86 scan-base` removes the two branches. With `--all-history` the
  scan would also report the findings in the earlier, disclosed history (D44, D46).

  ```bash
  git fetch origin && git branch scan-base 04682b5 && git switch -c scan-after-d86 origin/main && git branch --set-upstream-to=scan-base
  git log --oneline @{upstream}..HEAD   # must list f636f94 (D87) up to the newest commit of main; an empty or shorter list means a stale origin/main
  .venv/bin/python -I scripts/scan_tracked_files.py --private-markers <file kept outside the repository> --aidev-logins <AIDev directory> --natural-texts data/natural/tasks
  ```

## Not run

* Any human label, and so any agreement between human annotators.
* Any second model family, for the agents, the generators or the labelers.
* Any downstream training experiment (no GPU and no approved spending). A plan for one, not run and not adopted, is in
  `experiments/downstream_plan_v0.1-draft.md`, with its tested data step (`scripts/build_training_selection.py`; D82).
* The extension's S10 replay, its families and their run, `natural-pr-v2` (protocol §20).

## Recent work

* D85: CMA-v2 (above). D86: a final audit for release v0.1.0, and its corrections. `main` holds the same history as
  `claude/new-session-2khocq`; making it the default branch, setting the repository's description and topics, and
  creating the release are the owner's steps, since the build session's GitHub access refused them (D90).
* D87: the bench for outside verifiers ([`docs/benchmark.md`](docs/benchmark.md)); any score it gives is post hoc,
  exploratory (not pre-specified). D88: task cards and a guide to the human review.
* D89: the five process-separated published verifiers (C1 to C4 and B2) graded again by the bench as submissions over
  the whole pool, in images rebuilt from the same pins: each gave the run's outcome and the same status for every check
  on all 83 candidates
  ([`results/bench_validation/fresh-v1-baselines/`](results/bench_validation/fresh-v1-baselines/README.md)).
* D90: a cleanup of the documentation: the README's long sections moved to `docs/`, this page cut to the current state,
  one document renamed (`docs/questions_and_exercises.md`) and one removed after its steps moved to `paper/README.md`
  ([`docs/README.md`](docs/README.md)); and a correction to D86 (above).
* D91: a final audit of the published state by model agents, and its corrections: `docs/reproduce.md` and
  `docs/benchmark.md` say that `evaluate` refuses images rebuilt from the pins, whose ids differ (D87); the paper's
  Section 10 says the same, and Section 1 labels its post hoc contributions; the full scan of the commits after D86
  is an owner's step (above).
* D92: the corrections from a review of D91 by model agents: the paper's Section 10 says which pairs can be re-graded
  in an image rebuilt from the pins (any verifier on the construction pilot's candidates; on the analysed fresh
  attempts, the verifiers of C1 to C4 and B2, which the bench re-graded, but not B1, which only the evaluation command
  grades on them, in the recorded images alone); the full scan's commands above fetch first and list their range.
* D93: the owner's decision to keep the git history as it is (above).
* D94: release `v0.1.0`: the paper's date set to the release's; its PDF added to the repository, built with a fixed
  date so that a rebuild can be compared with its sha256 ([`docs/reproduce.md`](docs/reproduce.md)); and the
  release notes ([`CHANGELOG.md`](CHANGELOG.md)). The release page and its tag, the default branch, the description
  and the topics remain the owner's steps (above). A review by model agents before the release corrected the
  release notes and the README's status box, which now says that the paper awaits the author's own review.
* D95: the push of the tag `v0.1.0` was refused as well (HTTP 403), so the tag is created with the release page,
  on the commit of D95; a fresh clone of `main` from GitHub rebuilt the PDF with the same sha256.
