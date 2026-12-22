# TraceContract

**Do the verifiers of coding tasks rebuilt from agent sessions reward what the user actually wanted?** When a coding
task is reconstructed from an agent session, later user corrections change what counts as a correct solution, for
example "actually, keep the old default" or "step=0 must raise". A verifier built from an incomplete account of those
corrections can go wrong in two ways:

* **false acceptance (FA):** it accepts solutions the user rejected;
* **false rejection (FR):** it rejects solutions the user would accept.

TraceContract measures both. It generates verifiers from the first request or from the whole session, freezes them,
and grades them in a sandbox on held-out agent patches, against labels from a pre-specified rule.

> **Status: research prototype; an automated study with model-proposed labels; not peer reviewed.**
> * **No human labels exist.** Every rate rests on labels proposed by a pre-specified rule (D19; "D*n*" is entry *n*
>   of the [decision log](docs/decision_log.md)). On the fresh attempts, a second labeler, per-requirement checks
>   that an agent of the same model family wrote from the same reference contract, agrees with it on 77 of 79 units.
> * **Controlled tasks.** The verifier results come from four task families: real agent sessions whose user turns,
>   the corrections included, the study scripted. They are not natural user traffic.
> * **Natural case studies.** Six pull-request-review families from AIDev v5 were built and graded (run
>   `natural-pr-v1`) and are reported as exploratory case studies, family by family.
> * **Manuscript.** An 82-page preprint (main text about 23 pages) by Raj Kashikar (Cornell University), not peer
>   reviewed and awaiting the author's own review:
>   [`paper/TraceContract-v0.1.0.pdf`](paper/TraceContract-v0.1.0.pdf), the PDF of release `v0.1.0`
>   (2026-12-22; [release notes](CHANGELOG.md)), built from [`paper/`](paper/README.md). Current state and
>   decisions: [STATUS.md](STATUS.md).
> * **AI assistance.** The software, the protocol, the decision log, the scenarios, the sessions, the contracts, the
>   verifiers, the candidates, the label proposals, the internal reviews and the manuscript text were produced with an
>   AI coding agent under the author's instructions; the records call the agent session that ran the study the build
>   session. The author is responsible for the content (paper §9). By policy (D84), the paper and the documents do
>   not name the model that the build session used; the commit messages' co-author lines name the assistant, and the
>   transcripts keep their model field.

## Lead result: fresh-agent attempts (`fresh-v1`)

The study starts from four recorded agent sessions (task families CS-01 to CS-04), each with a scripted correction.
One frozen procedure generated verifiers from the first request only (C1) or from the whole session (C3), each also
with a predefined audit that may revise the tests (C2, C4). Two baselines: the repository's tests at the session's
final state (B1), and tests that a model wrote from the whole transcript, with no contract (B2). Fresh agents made 80
attempts, given the first request alone or with the correction; after one exclusion by its audit, 79 distinct patches
are analysed, 29 invalid and 50 valid. Of the 40 attempts that saw only the first request, 27 violate the correction;
no generator wrote them. Every analysed attempt that saw the correction is valid (39 of 39).

| Condition | Correction violators accepted | False acceptance | False rejection |
| --- | --- | --- | --- |
| C1 initial-only, plain | 24/27 | 24/29 | 13/50 |
| C2 initial-only, audited | 24/27 | 24/29 | 13/50 |
| C3 correction-aware, plain | 0/27 | 2/29 | 0/50 |
| C4 correction-aware, audited | 0/27 | 2/29 | 6/50 |
| B2 full-session LLM | 0/27 | 2/29 | 2/50 |
| B1 repository tests (reference state) | 0/27 | 0/29 | 34/50 |

* **Descriptive; four families; model-proposed labels.** These numbers describe these tasks; they are not evidence of
  an effect beyond them.
* **Largely fixed by construction.** Each violator breaks a requirement that only the correction states: C1's
  contract lacks it, C3's has it, and the reference checks behind the labels were written from a contract that states
  it. The reference checks share inputs with the correction-aware verifiers, so C3's acceptance of none of the 27
  violators is partly agreement between renderings of the same requirements. The 27 violators form only 4 distinct
  outcome patterns within their families.
* **No candidate was optimised against a verifier,** so these false-acceptance rates, including the 0 of 27 violators
  that C3, C4 and B2 accept, say nothing about a verifier used as a reward under optimisation (paper §8).
* **With four families no exact sign-flip test can go below p = 0.0625 one-sided,** and none of the 14 planned
  comparisons reaches that floor.
* **C1 is not a pipeline in use:** no cited pipeline builds a verifier from a contract of the first request (paper §6,
  Positioning), and the baselines tied to practice that paper §7 lists were not built. See also
  [Limitations](#limitations): one model family, and labels that render the same requirements as the verifiers.

The audit removed no false acceptance and raised false rejection from 0/50 (C3) to 6/50 (C4); B2 (its generator also
had the base and the reference diff, as C1 to C4's did) matched C3 and C4 on false acceptance. Their 2/29 are two CS-02
attempts that are invalid only through the regression norm; the independent labeler calls both valid (D62).

## Post hoc, exploratory (not pre-specified) analyses

**A reference gate misses silent loss** (post hoc, exploratory (not pre-specified): a reading of two families). Where
a correction only adds requirements (CS-02 to CS-04), C1 passes the reference; where it retracts a requirement that C1
encodes (CS-01), C1 fails it, and a gate catches it, so which families show silent loss follows largely from what their
corrections do. In CS-03 and CS-04, a gate that keeps only verifiers passing their reference keeps C1, yet C1 accepts
14 of the 17 violators there: none of its checks maps to the requirement those violators break.

**Repository tests at the final state cut both ways.** Split by the checks' origin (post hoc, exploratory (not
pre-specified), as in the pilot), all 34 rejections of valid attempts come through 40 checks that the session agent
added; the base commit's own tests reject none, but alone they pass 17 of the 29 invalid attempts. Both follow from the
label rule, whose regression norm the base tests are; what the run measures is that the 40 added checks reject 34 valid
attempts and catch those 17.

**The labels and the requirement-list verifiers accept some of the same changes** (CMA-v2: post hoc, exploratory (not
pre-specified); D85; paper Appendix J). Both labels and every requirement-list verifier (C1 to C4) accept the 11 valid
CS-02 attempts that change a behaviour the base and the reference share; only the tests that the session agent added
reject them. In CS-03 the direction reverses: the labels accept 9 changes that C1, C2 and B2 reject. One family and one
behaviour, which all 11 attempts change, carry the pattern; every witness and probe is model-written; and whether those
behaviours are requirements of the task is the owner's adjudication, which is open.

## Natural case studies

Six pull-request-review families from AIDev v5, where a reviewer's comment plays the correction (run `natural-pr-v1`),
are reported as exploratory case studies, family by family, with no pooled rate, interval, p-value or total; all labels
are model proposals. They are mostly uninformative about corrections: C1 and C3 reject every candidate, the addressing
commit and the valid alternatives included, in NP-03, NP-05 and NP-18, and the repository tests pass the unchanged base
in NP-03, NP-05, NP-19 and NP-20. In NP-04 and NP-19 the correction-aware verifiers accept near misses that the label
rule marks invalid for breaking a correction requirement; of these, only NP-04's eval-nm-2 breaks no correction
requirement that their contract covers.

Sources: `results/runs/fresh-v1/analysis.md`, `results/runs/natural-pr-v1/analysis.md`, the paper's generated numbers
(`paper/generated/*/numbers.tex`, each value listed with its file and field in `paper/evidence_ledger_*.md`), paper
Sections 3 and 5, and for CMA-v2 `results/analyses/mutation-audit-v2/README.md` and paper Appendix J. The full
summary, per-family tables, worked examples and the construction pilot: [docs/results.md](docs/results.md).

## Lessons for building verifiers from traces

[docs/lessons.md](docs/lessons.md) lists nine lessons the study points to, on its four controlled families and six
natural case studies, with model-proposed labels; none is tested beyond these tasks, and item 9 comes instead from a
post hoc, exploratory (not pre-specified) audit, which suggests it without testing it. Each names its evidence and its
caveat: grade every generated verifier on the reference solution and on a no-op; passing the reference is not
coverage; rebuild the task from the whole session; keep the agent's added tests apart from the repository's own; do
not expect an audit that attacks a verifier from its own contract to add a missing requirement; compare against a
plain transcript-to-tests baseline; withhold the correction to get agent-made negatives, and count distinct
behaviours; treat the grader as an attack surface; give the label rule a witness not written from the stated
requirements.

## What is in the repository

The full list, moved from this page in the cleanup (D90) and kept up to date there:
[docs/method.md](docs/method.md#what-is-in-the-repository).

* **The pipeline** (`src/tracecontract/`, command `tracecontract`): session ingestion and sanitisation, contracts whose
  requirements carry a status, the turn that introduced them and exact quotes, isolated workspaces for the model
  agents that wrote the tests of the controlled tasks' generated verifiers (those agents ran outside the package, and
  their workflow scripts and prompts are in `experiments/`; `scripts/make_agent_workspace.py` made the natural arm's
  and the fresh agents' workspaces), the building, linting, freezing and audit of verifiers, label proposals, the
  analysis, reports and an acceptance gate for tasks ([docs/method.md](docs/method.md)).
* **Sandboxed grading** (`tc-harness/0.3.5`): hidden tests run in a trusted grader and candidate code as an
  unprivileged UID, with a Docker regression probe for each path to a forged result that the study's reviews found.
* **Task cards and the human review** ([`docs/task_cards/`](docs/task_cards/README.md),
  [`docs/human_review.md`](docs/human_review.md), D88): the checks that need no human, and the reasons the acceptance
  gate gives (49 over the four tasks; no human review exists yet).
* **Harbor export** (`tc-harbor-export/0.3.0`), validated with a pinned Harbor 0.25.0: two probes that plant their own
  reward file get none, while the earlier exporter (`c5ede4c`) gives them 1.0
  (`results/harbor_validation/tc-harbor-export-0.3.0/`).
* **An evidence ledger** for every number in the manuscript's text, and **byte-for-byte regeneration** of the analyses,
  reports, tables, figures and ledgers from the recorded controlled runs, apart from the git revision and code hashes
  that an `analysis.json` records; the natural run's tables regenerate from its published `analysis.json`.
* **Privacy scanning** (`scripts/scan_tracked_files.py`) of every file version a push would send. The natural run is
  published as identifiers, hashes and outcomes only; the screening records hold more (`docs/data_card.md`, Personal
  information).
* **A downstream-training plan, not run** (`experiments/downstream_plan_v0.1-draft.md`), with why the present families
  cannot support it; its data step on the fresh attempts is a post hoc, exploratory (not pre-specified) illustration
  that measures no training value.
* **CMA-v2** (`results/analyses/mutation-audit-v2/`, D85), the post hoc, exploratory (not pre-specified) label audit
  above: its plan was frozen and its lock written before any grading other than an earlier 8-mutant pilot's; it is not
  a protocol amendment and changes no run.
* **Tests:** 1,637 (1,615 offline, 22 Docker). On 2026-12-15, in a new container with the base snapshots built,
  1,604 offline tests passed and 11 skipped: 9 need the unpublished natural data, and 2 need files kept outside
  the repository where the natural arm was built (its wheelhouses and the private records); the 22 Docker tests
  passed (D87; D88 and D89 added offline tests only).
  Before the snapshots are built, 22 more skip (14 before CMA-v2, and 8 of its probe's tests).
* **Records:** a protocol hashed and logged locally before each run it governs (`experiments/protocol.md`; not a
  formal preregistration), a decision log (D1 to D95), run manifests with code revisions, image identifiers and
  hashes, and the prompts that produced the model-written artifacts (`experiments/prompts/`).

## Scope as a benchmark

The controlled tasks can serve as a narrow benchmark of verifiers, not of agents: given a frozen verifier, it measures
how often the verifier accepts invalid attempts (false acceptance) and rejects valid ones (false rejection) when a later
user correction changes what counts as correct.

* **Tasks:** four small Python libraries under the MIT licence (humanize, tinydb, inflection and more-itertools, in
  CS-01 to CS-04), each with a recorded agent session, a scripted correction, a reference solution and a reference
  contract.
* **Candidates:** the 79 analysed fresh-agent attempts (`fresh-v1`), and the construction pilot's 32 held-out candidates
  (per family the pre-correction state, 2 alternatives and 5 near misses), graded in a Docker sandbox.
* **Labels:** proposed by the pre-specified rule D19 and compared with a second labeler, per-requirement checks that
  an agent of the same model family wrote from the reference contract; no human labels exist
  ([`docs/human_review.md`](docs/human_review.md) says what the human review needs).
* **Not covered:** other languages, sessions with several or conflicting corrections, natural user sessions (the six
  natural pull-request-review families are case studies, published as identifiers, hashes and outcomes), verifiers under
  optimisation pressure, and human judgement.
* **Scoring another verifier (the bench, D87):** `tracecontract bench` grades a verifier written outside the repository
  (pytest checks per task, in the format of the published verifiers) on the 79 analysed `fresh-v1` attempts, in the
  same sandbox, and scores it with the published analysis' own code, beside the published conditions;
  `tracecontract bench-score` scores results graded elsewhere. Scoring the run's own outcomes this way reproduces its
  published analysis in every field compared; grading the five process-separated published verifiers again as
  submissions, in rebuilt images, gave the run's outcome and the same status for every check on all 83 candidates
  of each, the 79 attempts and the 4 reference solutions (D89; `results/bench_validation/fresh-v1-baselines/`).
  [`docs/benchmark.md`](docs/benchmark.md) says how to write and run a submission, and what the bench is not: the
  pool, its labels and the published verifiers are public, so a verifier tuned on them measures nothing (D87). The
  construction pilot's candidates are not in its pool.

## Quick start

Linux, Python 3.13, [uv](https://docs.astral.sh/uv/), git and a running Docker daemon, with network access to
github.com, Docker Hub and PyPI ([all requirements](docs/reproduce.md)).

```bash
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -c constraints.txt -e ".[dev,data]"
for t in CS-01 CS-02 CS-03 CS-04; do .venv/bin/tracecontract snapshot tasks/$t; done   # base snapshots from github.com
.venv/bin/python -m pytest -q -m "not docker"    # the offline suite, about 3 to 4 minutes
.venv/bin/tracecontract grade tasks/CS-01 full_audited CS-01-pre-correction            # one verifier on one candidate, in the sandbox
.venv/bin/python paper/make_tables.py --fresh results/runs/fresh-v1 --regrade results/runs/pilot-v0.3.5-regrade --natural
.venv/bin/python paper/check_numbers.py          # no number in the paper's text outside a generated macro
cd paper && latexmk -pdf main.tex                # the manuscript
```

`constraints.txt` pins the package versions of the environment in which the checks ran; without `-c constraints.txt`,
the install takes the newest versions that `pyproject.toml` allows. In the offline suite, 11 tests skip: 9 need the
git-ignored natural data (`data/natural/`), which is not published, and 2 need files kept outside the repository where
the natural arm was built. The grade reports `task_failure` with reward 0.0 (C4 fails all 14 of its checks on the
agent's pre-correction state of CS-01), as `pilot-v0.3.3` recorded; the first `grade` builds the sandbox images, which
needs Docker Hub and PyPI. The table generator rewrites `paper/generated/fresh/` and `paper/generated/natural/` byte
for byte, so `git status` stays empty.

## Limitations

* **No human labels.** The labels are rule-based model proposals (D19), and an independent model check disputes
  some of them. The analysis queues all 79 analysed fresh attempts for human review, and
  `tracecontract review-packet ... --strata fresh-v1` puts them in the blinded packet among each task's own held-out
  candidates, blinded as they are, and leaves out the excluded CS-02-fresh-A-final-1. On the recorded tasks such a
  packet holds 110 items for 111 candidates (the pilot's 32 and the 79 attempts), because two CS-04 pilot candidates
  have the same diff and share an id. `tracecontract merge-reviews` appends the attempts' labels to their files in
  the stratum (`tasks/*/strata/fresh-v1/candidates/`). No human label exists yet.
* **The lead results come from controlled sessions,** with scripted corrections designed by the study; the natural
  arm adds case studies only. `fresh-v1` reuses the pilot's four families and frozen verifiers, and was designed
  after the pilot's results were known: it adds held-out candidates, not families.
* **One model family.** By the study's procedure, one model family produced the scenarios and reference contracts
  that define the labels (written by the study's AI agent, the same model as the session agent), the sessions,
  contracts, verifiers, candidates, label proposals, checks and both requirement mappers. For several roles no record
  holds the model's identifier, so the release cannot confirm this (paper Table 1).
* **The labels and the requirement-list verifiers render the same requirements.** D19's reference checks and the
  independent labeler are written from the reference contracts, and C1 to C4 from requirement lists reconstructed from
  the first request (C1, C2) or the whole session (C3, C4), which for C3 and C4 cover every reference requirement. Where
  the requirements, and the base's upstream tests that D19's regression norm keeps, omit a behaviour, they can be blind
  to it together. A post hoc, exploratory (not pre-specified) audit finds such changes in CS-02, accepted by all of them
  and rejected only by the session agent's own tests or by nothing (Appendix J; `results/analyses/mutation-audit-v2/`).
  Whether those behaviours are requirements of the task is the owner's adjudication, which is open.
* **Four task families,** so all rates are descriptive.
* **Asymmetric reference-check review.** Only CS-02's reference checks went through a review-and-fix loop (D33); the
  checks that label the silent-loss attempts of CS-03 and CS-04 were frozen, and used for labels, before that loop
  existed, and were never reviewed (paper §8, item 2). On the fresh attempts the independent labeler agrees with them on
  every CS-03 and CS-04 attempt (its 2 disagreements are in CS-02).
* **Repository-test baseline (B1):** it imports candidate code into its reporting process, so an adversarial candidate
  can forge its report. A characterisation probe in the test suite shows this. B1 also includes tests that the session
  agent wrote.
* **Natural data.** SWE-chat is blocked on its access terms, which only the owner can accept (D4). Two ungated, openly
  licensed sources were taken up for screening as separate populations (D47):
  * Trace Commons: all 30 sessions were screened and rejected, none reconstructable;
  * AIDev v5 pull-request review threads: six families were built and graded in `natural-pr-v1` (D75 to D78) and are
    reported as exploratory case studies, with no pooled rate. A reviewer's comment is not an in-session correction
    from the requester, and the reference is the addressing commit, not an oracle. The extension's replay (S10) was
    stopped at a usage limit and is to be redone, with its own run, `natural-pr-v2` (protocol §20).
  * The committed scan's `--aidev-logins` mode loads the logins connected to the first S9 sample only. A one-off scan
    with both samples found no person's login (D66); the scan keeps that scope until the extension's S10 is redone,
    and loading the extension's logins then needs a rule for organisation accounts (D66, D84).
* **No task passes the acceptance gate** (`tracecontract accept-task tasks/<id> --dry-run`), so every run is an
  automated pilot (`--pilot`).
* **The held-out discipline is imperfect,** and each departure is disclosed in decision log D31, D37, D40, D41 and D44:
  * generators and reference-check writers ran as the same user in the repository checkout, so separation rested on
    instructions and on audits of their tool inputs (tool outputs showed held-out file names to some agents);
  * the held-out generators, the reference-check writers and their reviewers shared the build session's scratch
    directory, which also held other agents' working files and some material derived from candidates. The first
    audit treated only its sealed subfolders as forbidden. A stricter re-audit, which treats the whole directory as
    forbidden, found no read of candidate, verifier or sealed material. Some listings showed file names (`git status`
    among them, which named held-out CS-02 candidate files), and one reviewer of CS-02's checks read all of another
    reviewer's test runner there, which holds no candidate or other verifier material (`strict_reaudit` in
    `tasks/*/labels/generator_audit.json`; D44, D46);
  * near-miss generators had and ran B1's tests (D37), so B1's outcomes on near misses are not blind to construction;
  * three held-out candidates duplicate a development attack;
  * the reference checks were written while the pools were being generated; CS-03's were frozen before its pool was
    registered, and CS-02's were revised mostly after its pool was complete;
  * the prompts of 2026-11-18 (CS-01's near misses, and all of CS-02's held-out candidates and reference checks)
    differ from the earlier CS-03/CS-04 prompts, which CS-01's alternatives and reference checks also used;
  * CS-04's B1 was re-selected after its pool existed;
  * the hash of each scored check list was added only after the run `pilot-v0.3`, and only the four independent-label
    specs record a freeze time, so the freeze order of the other 28 verifiers rests on git history.
* **The fresh attempts' context held harness material:** an environment block naming the study repository and the
  build session's scratch directory, and the build session's task-list reminders
  ([How the measurement works](docs/method.md)). It holds no reference, verifier, candidate or label, but it names the
  study repository, so an attempt may infer that it is part of a study (paper §8, item 5).
* **No training experiment and no optimisation pressure.** No training was run, and nothing here claims a model
  improvement. No candidate was optimised against a verifier, so the false-acceptance rates say nothing about a
  verifier used as a reward under optimisation, where a policy can search out what the verifier does not check
  (paper §8). A plan for such an experiment, not run, is in `experiments/downstream_plan_v0.1-draft.md`.

## Documentation

* [docs/README.md](docs/README.md): an index of the documentation.
* Moved from this page: [docs/method.md](docs/method.md) (how the measurement works, and the full lists of what is in
  the repository and of the layout), [docs/results.md](docs/results.md) (results in detail, with the former summary),
  [docs/reproduce.md](docs/reproduce.md) (reproduce in full) and [docs/lessons.md](docs/lessons.md).
* [docs/benchmark.md](docs/benchmark.md) (the bench, D87, D89); [docs/human_review.md](docs/human_review.md) and
  [docs/task_cards/README.md](docs/task_cards/README.md) (what the human review covers, and a card per task, D88).
* [docs/questions_and_exercises.md](docs/questions_and_exercises.md): ten hard questions about the results and the
  system, with pointers to the evidence; exercises for understanding and changing the core system; and what the
  repository borrows, with its licences (as of D86).
* [paper/README.md](paper/README.md) (the manuscript, its generators and the rules for numbers);
  [STATUS.md](STATUS.md) (current state and decisions); [docs/decision_log.md](docs/decision_log.md) (append-only).

## Layout

```
src/tracecontract/    the package and the `tracecontract` command
tasks/<id>/           the controlled tasks: contracts, candidates, fresh attempts (strata/), verifiers, labels
data/                 manifests, screening records, sanitised controlled transcripts, scenarios, fresh-attempt records
experiments/          protocol.md (append-only), precision_plan_v1.0-draft.md (not adopted),
                      downstream_plan_v0.1-draft.md (not run, not adopted), prompts/, natural_workflow/
configs/              the downstream plan's data-step configuration
results/              runs/ (logs are local only; the natural run as identifiers, hashes and outcomes),
                      audits/ (the pilot's audits), harbor_validation/, bench_validation/ (the bench's re-grading, D89),
                      analyses/ (post hoc, exploratory (not pre-specified) re-analyses and CMA-v2)
scripts/              label proposals, checks, preflight, run comparison, publication scan, frozen-input check, ...
tests/                offline and Docker tests
docs/                 documentation (index: docs/README.md)
paper/                LaTeX manuscript, the PDF of release v0.1.0, bibliography checked by model agents,
                      generators, number checker, ledgers
THIRD_PARTY_LICENSES/ licence notices of the redistributed upstream code
snapshots/            git-ignored: the base snapshots that `tracecontract snapshot` builds
```

The full layout, with each directory's contents: [docs/method.md](docs/method.md#layout).

## Licence and citation

The code is under the MIT licence ([`LICENSE`](LICENSE)). The data, documentation and manuscript text that the study
created are under CC BY 4.0 ([`LICENSE-DATA`](LICENSE-DATA)). Third-party material keeps its own licence: the upstream
code and the upstream lines in candidate patches and transcripts, the records extracted from AIDev v5 and Trace Commons
([`THIRD_PARTY_LICENSES/`](THIRD_PARTY_LICENSES/README.md)), and quotations from other works in the documents. To cite
this work, use [`CITATION.cff`](CITATION.cff).

Author: Raj Kashikar, Cornell University (rsk239@cornell.edu).
