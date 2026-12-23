# TraceContract

[![check][check-badge]][check-workflow]

Correction-aware task contracts and reward-fidelity auditing for coding tasks rebuilt from agent sessions.

Paper: [*When the First Request Is Not the Task: Verifiers of Session-Derived Coding Tasks and the Corrections They
Miss*](paper/TraceContract-v0.1.0.pdf) (PDF, 88 pages with a main text of about 25; not peer reviewed).

[Results](docs/results.md) · [Method](docs/method.md) · [Lessons](docs/lessons.md) ·
[Limitations](docs/limitations.md) · [Benchmark](docs/benchmark.md) · [Quick start](#quick-start) ·
[Reproduce](docs/reproduce.md) · [Glossary](docs/README.md#glossary) · [Status](STATUS.md) ·
[Decision log](docs/decision_log.md)

**Do the verifiers of coding tasks rebuilt from agent sessions reward what the user actually wanted?** Later user
corrections change what counts as a correct solution ("actually, keep the old default", "step=0 must raise"). A
verifier built from an incomplete account of them can accept solutions the user rejected (**false acceptance**, FA)
or reject solutions the user would accept (**false rejection**, FR).

**In brief.** TraceContract measures both: it generates verifiers from the first request or from the whole session,
freezes them, and grades them in a sandbox on held-out agent patches, against labels from a pre-specified rule (D19).
On four controlled task families, fresh agents that saw only the first request made 40 attempts, of which 27 violate
the correction. Verifiers built from the first request (C1) accept 24 of those 27 and verifiers built from the whole
session (C3) none, a contrast that the study's construction largely determines: each violator breaks a requirement
that only the correction states. Every label is a model proposal and no human label exists; with four families every
rate is descriptive, and no candidate was optimised against a verifier. Also, the repository's own tests at the
session's final state (B1), which include the session agent's added tests, reject 34 of the 50 valid attempts.
*Post hoc, exploratory (not pre-specified).* Under a preservation norm, a sensitivity that the plan of a later label
audit (CMA-v2) fixed, the 13 valid attempts that fail a test which the session agent added and which the base and the
reference both pass are invalid too, and B1 rejects 21 of the 37 valid attempts left. Read next: the
[lead result](#lead-result-fresh-agent-attempts-fresh-v1), the
[lessons for building verifiers from traces](#lessons-for-building-verifiers-from-traces) and the
[limitations](#limitations).

![Figure 1: (a) the design, from a session with scripted user turns through verifiers C1 to C4, B2 and B1, frozen
before any attempt, to fresh attempts graded by every verifier; (b) CS-04, silent loss: C1 passes its reference and
accepts every violator; (c) CS-01, loud inversion: C1 fails its reference.](docs/figures/design_example.png)

**Figure 1** (paper Figure 1). The design (a), and two worked examples from the fresh-agent stratum, run `fresh-v1`,
under rule D19's labels and read post hoc: (b) CS-04 and (c) CS-01, each with excerpts of its first request
(U<sub>1</sub>) and correction (U<sub>2</sub>), quoted from the scenario files that script the user turns.
*Post hoc, exploratory (not pre-specified).* Every number in the panels is a value of paper Tables 3, 4 and 15. Every
value: [`paper/evidence_ledger_figures.md`](paper/evidence_ledger_figures.md).

> **Status: research prototype; an automated study with model-proposed labels; not peer reviewed.**
> * **No human labels exist.** The independent labeler, per-requirement checks that an agent of the same model family
>   wrote from the same reference contract, agrees with rule D19 on 77 of the 79 analysed fresh attempts.
> * **Controlled tasks.** The four task families are real agent sessions whose user turns, the corrections included,
>   the study scripted, not natural user traffic. Six pull-request-review families from
>   [AIDev](https://huggingface.co/datasets/hao-li/AIDev) v5 are exploratory case studies.
> * **Manuscript.** By Raj Kashikar (Cornell University), not peer reviewed and awaiting the author's own review: the
>   PDF of version `v0.1.0` (2026-12-23; [release notes](CHANGELOG.md)), built from [`paper/`](paper/README.md). Its
>   git tag and GitHub release are not created yet ([`STATUS.md`](STATUS.md)).
> * **AI assistance.** The software, the protocol, the decision log, the scenarios, the sessions, the contracts, the
>   verifiers, the candidates, the label proposals, the internal reviews and the manuscript text were produced with an
>   AI coding agent under the author's instructions; the author is responsible for the content (paper §9). By policy
>   (D84) the paper names no model or agent tool, but the repository does. The agent tool is named in many places,
>   among them the protocol, the decision log, the data card, the data manifests, the exported prompts, the provenance
>   fields of the tasks and the runs, the ingestion code, the command-line help and some scripts, tests and guides;
>   the decision log names the model family (D14, D47), and the committed transcripts of the controlled sessions
>   record the session agent's model. Each commit message through the release audit (`035d227`) ends with a co-author
>   line that names a model and a session line that links to an agent session's page.
>   [`paper/README.md`](paper/README.md) lists the main places.
>
> Terms of the records ([glossary](docs/README.md#glossary)): the owner, meaning the author; the build session, the
> agent session that ran the study; and D*n*, entry *n* of the [decision log](docs/decision_log.md).

## Lead result: fresh-agent attempts (`fresh-v1`)

The study starts from four recorded agent sessions (task families CS-01 to CS-04), each with a scripted correction.
One frozen procedure generated verifiers from the first request only (C1) or from the whole session (C3), each also
with a predefined audit that may revise the tests (C2, C4). Two baselines: the repository's tests at the session
agent's final state (B1), a state that the study calls the reference, and tests that a model wrote from the whole
transcript, with no contract (B2, the session-LLM baseline). Labels come from the pre-specified rule D19: an attempt
is invalid if a model-written reference check, or a test of the base commit that passes on the reference (the
regression norm), fails on it, and valid if both pass.

Fresh agents made 80 attempts, given the first request alone or with the correction. A separate audit of their
transcripts flagged 26 for access outside their workspace; under a review rule fixed after the first family's flags
had been read and before any grading, one was excluded, so 79 distinct patches are analysed, 29 invalid and 50 valid.
Of the 40 attempts that saw only the first request, 27 violate the correction. They are attempts made from the first
request alone, not negatives that a model was asked to write; in CS-01 they do what the first request asked, which the
correction retracted. Every analysed attempt that saw the correction is valid (39 of 39).
*Post hoc, exploratory (not pre-specified).* Under the preservation norm above, 32 of the 39 are valid.

| Condition | Correction violators accepted | False acceptance | False rejection | Passes the 4 reference solutions |
| --- | --- | --- | --- | --- |
| C1 initial-only, plain | 24/27 | 24/29 | 13/50 | 3/4 |
| C2 initial-only, audited | 24/27 | 24/29 | 13/50 | 3/4 |
| C3 correction-aware, plain | 0/27 | 2/29 | 0/50 | 4/4 |
| C4 correction-aware, audited | 0/27 | 2/29 | 6/50 | 4/4 |
| B2 session-LLM baseline | 0/27 | 2/29 | 2/50 | 4/4 |
| B1 repository tests (reference state) | 0/27 | 0/29 | 34/50 | 4/4 |

1. The 29 invalid attempts are the 27 correction violators and two CS-02 attempts that are invalid only through the
   regression norm: each fails a test of the base commit. The independent labeler calls both valid (D62). They are the
   2/29 of C3, C4 and B2.
2. C2's outcome equals C1's on every attempt: the audit changed none of C1's outcomes.
3. The predefined verifier audit removed no false acceptance in either arm (C2 as C1, C4 as C3) and raised false
   rejection from 0/50 (C3) to 6/50 (C4). The plain transcript-to-tests baseline (B2) matched C3 and C4 on false
   acceptance; four families cannot show equivalence.

![Figure 2: dot plots of false acceptance and false rejection per family for C1 to C4, B2 and B1; C1 and C2 accept
violators in CS-01, CS-03 and CS-04 and reject every valid attempt of CS-01.](docs/figures/fresh_fa_fr_by_family.png)

**Figure 2** (paper Figure 2). False acceptance (top) and false rejection (bottom) per family and condition, run
`fresh-v1`, under rule D19's labels, each distinct graded patch once. Filled marks: correction violators accepted, or
valid attempts rejected; hollow marks: a family's invalid attempts when it has no correction violators. Colour: the
contract source. Counts: paper Tables 3 and 15. Every value:
[`paper/evidence_ledger_figures.md`](paper/evidence_ledger_figures.md).

* **Descriptive; four families; model-proposed labels.** These numbers describe these tasks; they are not evidence of
  an effect beyond them. With four families no exact sign-flip test can go below p = 0.0625 one-sided, and none of the
  14 planned comparisons reaches that floor.
* **Largely fixed by construction.** Each violator breaks a requirement that only the correction states: C1's contract
  lacks it, C3's has it, and the reference checks behind the labels were written from a contract that states it. The
  reference checks share inputs with the correction-aware verifiers, so C3's acceptance of none of the 27 violators is
  partly agreement between renderings of the same requirements. The 27 violators form only 4 distinct outcome patterns
  within their families.
* **Violators, not near misses.** *Setting them against built near misses is
  post hoc, exploratory (not pre-specified).* The violators are what attempts without the correction happened to make,
  not near misses built to break a targeted requirement; in CS-04 each of C3, C4, B2 and B1 rejects all 10 through one
  check. Where near misses were built, these verifiers accept some invalid candidates: C3, C4 and B2 accept 3, 3 and 5
  of the construction pilot's 22 under construction-intent labels, and, under rule D19, 2, 2 and 1 of NP-04's 4 and 1,
  1 and 1 of NP-19's 4 ([Limitations](docs/limitations.md#violators-not-near-misses)).
* **The transcript audit.** Its review rule was fixed after the first family's flags had been read, and the records do
  not name who read them. Leaving out all 26 flagged attempts, as the protocol's sensitivity view does, C1 accepts 18
  of the 20 violators left and C3 none ([results](docs/results.md#fresh-agent-attempts-fresh-v1-the-lead-result)).
* **No candidate was optimised against a verifier,** so these false-acceptance rates, including the 0 of 27 violators
  that C3, C4 and B2 accept, say nothing about a verifier used as a reward under optimisation (paper §8).
* **C1 is not a pipeline in use:** no cited pipeline builds a verifier from a contract of the first request (paper §6,
  Positioning), and the baselines tied to practice that paper §7 lists were not built; gating C1 on the pre-correction
  state, below, only approximates the first of them.
* **B2's generator also had the base and the reference diff,** as C1 to C4's did.

## Lessons for building verifiers from traces

Nine lessons the study points to, on its four controlled families and six natural case studies, with model-proposed
labels; none is tested beyond these tasks. Item 9 comes instead from CMA-v2 (D85; paper Appendix J), an audit of
where the labels and the requirement-list verifiers accept the same changes, which suggests it without testing it.
*That audit is post hoc, exploratory (not pre-specified).* [docs/lessons.md](docs/lessons.md) names each lesson's
evidence and caveat.

1. Grade every generated verifier on the reference solution and on a no-op before you use it.
2. Passing the reference is not coverage: check that the verifier tests what the correction added.
3. Rebuild the task from the whole session, not the first request.
4. Keep the agent's added tests apart from the repository's own when a final-state suite is the verifier.
5. Do not expect an audit that attacks a verifier from its own contract to add a missing requirement, and check what
   its revisions pin down.
6. Compare against a plain transcript-to-tests baseline.
7. Withhold the correction to get agent-made negatives, and count distinct behaviours, not attempts.
8. Treat the grader as an attack surface.
9. Give the label rule a witness that is not written from the stated requirements.

## Post hoc, exploratory (not pre-specified) analyses

**In CS-03 and CS-04 a reference gate keeps a verifier that misses the correction, as expected from what a gate
checks.** *Post hoc, exploratory (not pre-specified).* There C1 passes its reference, so a gate keeps it, yet it
accepts 14 of the 17 violators: none of its checks maps to the requirement they break. C1 is not asked to test the
correction, and its generator, told not to over-fit the reference diff it was given, did not test it although that
diff implements the correction (paper §3.1). In CS-01 the correction retracts a requirement that C1 encodes, so C1
fails its reference and a gate catches it. Practice-style gates applied to C1 keep the loss too. C1 passes each
session agent's own pre-correction state, so a gate on that state keeps it in every family, with its 24 of 27
violators; C1's generator saw the reference diff, not the pre-correction diff, so this gate only approximates the
practice that paper §7 lists. Adding the base commit's own tests makes C1 reject all 10 CS-01 violators, by
construction, and leaves it accepting 14 of the 27: those tests are the label rule's regression norm, so they can only
remove false acceptances that the norm defines
([practice-style gates applied to C1](docs/results.md#practice-style-gates-applied-to-c1)).

**Repository tests at the final state cut both ways.** *Post hoc, exploratory (not pre-specified).* Split by the
checks' origin, as in the pilot, all 34 of B1's rejections of valid attempts come through the 40 checks that the
session agent added; the base commit's own tests reject none, but alone they pass 17 of the 29 invalid attempts. Both
follow from the label rule, whose regression norm the base tests are. The added checks reject those 17, the CS-03 and
CS-04 violators, and so do C3, C4 and B2. As CMA-v2's two mappers, model agents shown neither verdicts nor labels,
class the failing added checks, 17 of the 34 attempts fail only checks of choices that no statement fixes, 13 a check
of behaviour that the base and the reference share, and 4 a check tied to the first request's acronym rule
([details](docs/results.md#fresh-agent-attempts-fresh-v1-the-lead-result)).

**The labels and the requirement-list verifiers accept some of the same changes.**
*Post hoc, exploratory (not pre-specified).* In CMA-v2, both labelings (D19 and the independent labeler) and C1 to C4
accept the 11 valid CS-02 attempts that change a behaviour the base and the reference share; only the tests that the
session agent added reject them. A preservation norm that also labels such attempts invalid, a sensitivity that the
audit's plan fixed, relabels 13 valid attempts (CS-02 11, CS-03 2): the false acceptance of C3, C4 and B2 becomes 15
of 42 and C1's 35 of 42, the correction violators' column does not change, and 32 of the 39 attempts that saw the
correction stay valid. Among CS-03's generic mutants, mechanical changes to the code that the reference adds or
changes, the direction reverses: the labels accept 9 of the 29 that change such a behaviour, and C1, C2 and B2 reject
all 9. One family and one behaviour carry the pattern, every check and probe that detects these changes is
model-written, and whether those behaviours are requirements of the task is the author's adjudication, which is open
([details](docs/results.md#a-post-hoc-exploratory-not-pre-specified-audit-of-the-labels-blind-spots-cma-v2)).

**Five pairs of attempts share their code.** *Post hoc, exploratory (not pre-specified).* D40's rule (the same code
apart from comments and docstrings) finds 5 pairs among the 79 analysed attempts, all correction violators whose
members have the same label and the same outcome under every condition. Counting each pair once, C1 and C2 accept 19
of the 24 invalid attempts left and C3, C4 and B2 2 of 24; no false rejection changes
([`results/analyses/fresh-v1-same-code/`](results/analyses/fresh-v1-same-code/analysis.md)).

## Natural case studies

Six pull-request-review families from AIDev v5, where a reviewer's comment plays the correction (run `natural-pr-v1`),
are reported as exploratory case studies, family by family, with no pooled rate, interval, p-value or total, and
published as identifiers, hashes and outcomes only; all labels are model proposals.
*Post hoc, exploratory (not pre-specified).* Read with the reference gate, a secondary view that protocol §15.7 fixed
before the run, they are mostly uninformative about corrections; that reading was written after the analysis (D80).
C1 and C3 reject every candidate, the addressing commit and the valid alternatives included, in NP-03, NP-05 and
NP-18, and the repository tests pass the unchanged base in NP-03, NP-05, NP-19 and NP-20.

Sources: `results/runs/fresh-v1/analysis.md`, `results/runs/natural-pr-v1/analysis.md` and the paper's generated
numbers (each listed with its file and field in `paper/evidence_ledger_*.md`). [docs/results.md](docs/results.md)
gives the full summary, the per-family tables, the worked examples and the construction pilot.

## Limitations

The study is an automated pilot: model-proposed labels, four controlled task families, one model family, and no
verifier used as a reward under optimisation. [docs/limitations.md](docs/limitations.md) gives each limitation in
full; the ten that matter most here:

1. [No human labels](docs/limitations.md#no-human-labels): the labels are rule-based model proposals (D19), and an
   independent model check disputes some of them.
2. [No optimisation pressure](docs/limitations.md#no-optimisation-pressure): no candidate was optimised against a
   verifier, so the false-acceptance rates say nothing about a verifier used as a reward under optimisation.
3. [One model family](docs/limitations.md#one-model-family) produced, by the study's procedure, the scenarios, the
   reference contracts, the sessions, the verifiers, the candidates and the label proposals.
4. [Shared requirements](docs/limitations.md#shared-requirements): the labels and the requirement-list verifiers
   render the same requirements, so where those omit a behaviour, they can be blind to it together.
5. [Four task families](docs/limitations.md#four-task-families), so all rates are descriptive.
6. [Controlled sessions](docs/limitations.md#controlled-sessions): the study scripted the corrections, and the natural
   arm adds case studies only. `fresh-v1` reuses the construction pilot's four families and frozen verifiers, and was
   designed after the pilot's results were known: it adds held-out candidates, not families (paper §4).
7. [Asymmetric reference-check review](docs/limitations.md#asymmetric-reference-check-review): only CS-02's reference
   checks went through a review-and-fix loop.
8. [Held-out discipline](docs/limitations.md#held-out-discipline): it is imperfect, and each departure is disclosed.
9. [The fresh attempts' context](docs/limitations.md#the-fresh-attempts-context) held no reference, verifier,
   candidate or label, but its harness material named the study repository and the build session's scratch
   directory, and in 76 of the 80 attempts listed the build session's task-list items (their titles, and in CS-03 and
   CS-04 their descriptions), so an attempt may infer that it is part of a study.
10. [The repository-test baseline (B1)](docs/limitations.md#forgeable-repository-test-baseline) can be forged by an
    adversarial candidate; [no task passes the acceptance gate](docs/limitations.md#the-acceptance-gate), which asks
    for an eligible provenance record, a passed reconstruction check and human acceptance of the contracts' scored
    inferred requirements (of every scored one in the reference contract), so every run is an automated pilot.

## Quick start

### Look and check without Docker

Linux, Python 3.13, [uv](https://docs.astral.sh/uv/), git and make, with network access to PyPI for the install and
to github.com for the base snapshots. Without Ubuntu 24.04's TeX Live 2023
([requirements](docs/reproduce.md#requirements)), `make check` skips its `figures` and `pdf` steps, as CI does.

```bash
git clone https://github.com/raj200501/trace-contract && cd trace-contract
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -c constraints.txt -e ".[dev,data]"
# the session that task CS-04 was rebuilt from, as text
.venv/bin/tracecontract render-session tasks/CS-04 --out /tmp/CS-04-session.md
# score C1's recorded outcomes as a submission, beside every published verifier
# (it prints a JSON summary; the table is in score.md)
.venv/bin/tracecontract bench-score results/runs/fresh-v1/results.jsonl \
  --verifier-id initial_plain --out /tmp/bench-c1
```

Among the lines of `/tmp/bench-c1/score.md`:

```text
| verifier | false acceptance | false rejection | correction violators accepted | infrastructure | reference solutions passed |
|---|---|---|---|---|---|
| initial_plain | 24/29 (0.828) | 13/50 (0.260) | 24/27 | 0/79 | 3/4 |
| C1 initial_plain (published) | 24/29 (0.828) | 13/50 (0.260) | 24/27 | 0/79 | 3/4 |
| C3 full_plain (published) | 2/29 (0.069) | 0/50 (0.000) | 0/27 | 0/79 | 4/4 |
```

Re-derive the lead result's analysis and report from the recorded outcomes, in a copy of the run; `analysis.md` and
`report.html` come out byte for byte (`analysis.json` records the git revision and code hashes, so it differs in
those):

```bash
cp -r results/runs/fresh-v1 /tmp/fresh-v1-copy
.venv/bin/tracecontract analyze /tmp/fresh-v1-copy --allow-proposed-labels \
  --sensitivity-exclusions data/fresh/fresh-v1/audit_CS-01.json \
  --sensitivity-exclusions data/fresh/fresh-v1/audit_CS-02.json \
  --sensitivity-exclusions data/fresh/fresh-v1/audit_CS-03.json \
  --sensitivity-exclusions data/fresh/fresh-v1/audit_CS-04.json
.venv/bin/tracecontract report /tmp/fresh-v1-copy --out /tmp/fresh-v1-copy/report.html
# no output from cmp: the files are identical
cmp /tmp/fresh-v1-copy/analysis.md results/runs/fresh-v1/analysis.md
cmp /tmp/fresh-v1-copy/report.html results/runs/fresh-v1/report.html
```

Then build the base snapshots and run every offline check:

```bash
# the base snapshots, from github.com (make setup: the install and the snapshots)
for t in CS-01 CS-02 CS-03 CS-04; do .venv/bin/tracecontract snapshot tasks/$t; done
# every offline check and the test suite, about 3 minutes on 4 CPUs
# (make check-quick: the same without the tests, about 2 minutes)
make check
```

To read rather than run: the task card [docs/task_cards/CS-04.md](docs/task_cards/CS-04.md) shows the task's first
request, its correction and the checks that need no human, and the flat table
[`attempts_table.csv`](data/fresh/fresh-v1/attempts_table.csv), which GitHub shows as a table, every verifier's
outcome on every analysed attempt (the run's `report.html` holds the same; download it to open it). Both show label
proposals or contract requirements: reviewers who will label candidates do not open them before their labels are
merged ([docs/README.md](docs/README.md)).

`constraints.txt` pins the package versions of the environment in which the checks ran; without `-c constraints.txt`,
the install takes the newest versions that `pyproject.toml` allows. At `086dc46` (D101), the offline test suite
(`.venv/bin/python -m pytest -q -m "not docker"`) took 223 s on one process and 73 s with `-n auto` on 4 CPUs; at
`69dc011` (D108), with 514 more tests, it ended with `2474 passed, 12 skipped` in 81 s with `-n auto` on 4 CPUs
([docs/reproduce.md](docs/reproduce.md), which says which of its tests skip, and why).

### Grade (needs Docker); rebuild the tables and the PDF (no Docker)

The grade needs a running Docker daemon, with network access to Docker Hub and PyPI
([all requirements](docs/reproduce.md)); the other three commands do not:

```bash
# one verifier on one candidate, in the sandbox (the first grade builds the sandbox images)
.venv/bin/tracecontract grade tasks/CS-01 full_audited CS-01-pre-correction
# these three need no Docker (make check runs them)
# the lead result's tables, the re-grade and the natural screening
.venv/bin/python paper/make_tables.py --fresh results/runs/fresh-v1 \
  --regrade results/runs/pilot-v0.3.5-regrade --natural
# no number in the paper's text outside a generated macro
.venv/bin/python paper/check_numbers.py
# the manuscript (needs a TeX distribution)
cd paper && latexmk -pdf main.tex
```

The grade reports `task_failure` with reward 0.0 (C4 fails all 14 of its checks on the agent's pre-correction state of
CS-01), as `pilot-v0.3.3` recorded. Nothing has been graded in Docker since 2026-12-15 (D87, D89): the sandbox runner
and the patch filter changed after that (D98 to D106) and were tested offline only, and the workflow's Docker job,
which runs only when started by hand, has not run. The table generator rewrites its files byte for byte, so
`git status` stays empty. [docs/reproduce.md](docs/reproduce.md) gives every command, with what each regenerates.

## Benchmark

The controlled tasks can serve as a narrow benchmark of verifiers, not of agents: given a frozen verifier, it measures
how often the verifier accepts invalid attempts (false acceptance) and rejects valid ones (false rejection) when a
later user correction changes what counts as correct. `tracecontract bench` grades a verifier written outside the
repository on the 79 analysed `fresh-v1` attempts, in the same sandbox, and scores it with the published analysis' own
code; `tracecontract bench-score` scores results graded elsewhere. The pool, its labels and the published verifiers
are public, so a verifier tuned on them measures nothing (D87).
*Any score is post hoc, exploratory (not pre-specified).* [docs/benchmark.md](docs/benchmark.md) says how to write
and run a submission and how the bench was checked (D89), and
[docs/limitations.md](docs/limitations.md#what-the-tasks-cover) what the tasks cover.

## Where to find things

| Where | What |
| --- | --- |
| [`docs/`](docs/README.md) | the documentation's index and glossary; [`docs/limitations.md`](docs/limitations.md), the full limitations |
| [`docs/your_own_sessions.md`](docs/your_own_sessions.md) | how to run the pipeline on your own agent sessions |
| [`docs/task_cards/`](docs/task_cards/README.md) | a card per controlled task, and [what the human review covers](docs/human_review.md) (D88) |
| `src/tracecontract/` | the package and the `tracecontract` command ([contents](docs/method.md#what-is-in-the-repository)) |
| `tasks/<id>/` | the controlled tasks: contracts, candidates, fresh attempts (`strata/`), verifiers, labels |
| `data/` | manifests, screening records, [sanitised controlled transcripts](data/controlled/README.md), scenarios, fresh-attempt records and their [flat table](data/fresh/fresh-v1/attempts_table.csv) ([data card](docs/data_card.md)) |
| [`experiments/`](experiments/README.md) | the protocol (append-only), two draft plans, the natural arm's [workflow](experiments/natural_workflow/README.md), and the [prompts](experiments/prompts/README.md) of the model-written artifacts ([natural arm](experiments/prompts/natural/README.md)) |
| [`results/runs/`](results/runs/README.md) | every run: manifest, raw results, analysis, report |
| `results/analyses/` | re-analyses and the label audit [CMA-v2](results/analyses/mutation-audit-v2/README.md). *Each is post hoc, exploratory (not pre-specified).* |
| `results/bench_validation/`, `results/harbor_validation/` | the bench's [re-grading of the published verifiers](results/bench_validation/fresh-v1-baselines/README.md) (D89); the validation, with Harbor 0.25.0, of the tasks' export to the [Harbor](https://github.com/harbor-framework/harbor) task format |
| [`paper/`](paper/README.md) | the manuscript's LaTeX source, generators, number checker and evidence ledgers |
| `scripts/`, `tests/` | label proposals, checks, the publication scan and the frozen-input check; the tests |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | the development loop, what must not change and what to do instead, and how to add a check |
| [`THIRD_PARTY_LICENSES/`](THIRD_PARTY_LICENSES/README.md) | licence notices of the redistributed upstream code |
| [`STATUS.md`](STATUS.md), [`docs/decision_log.md`](docs/decision_log.md) | the current state; every decision, deviation, correction and run, numbered from D1, append-only |

The full layout: [docs/method.md](docs/method.md#layout).

## Licence and citation

The code is under the MIT licence ([`LICENSE`](LICENSE)). The data, documentation and manuscript text that the study
created are under CC BY 4.0 ([`LICENSE-DATA`](LICENSE-DATA)). Third-party material keeps its own licence: the upstream
code and the upstream lines in candidate patches and transcripts, the records extracted from AIDev v5 and
[Trace Commons](https://huggingface.co/datasets/trace-commons/agent-traces)
([`THIRD_PARTY_LICENSES/`](THIRD_PARTY_LICENSES/README.md)), and quotations from other works in the documents. To cite
this work, use [`CITATION.cff`](CITATION.cff).

Author: Raj Kashikar, Cornell University (rsk239@cornell.edu).

[check-badge]: https://github.com/raj200501/trace-contract/actions/workflows/check.yml/badge.svg?branch=main
[check-workflow]: https://github.com/raj200501/trace-contract/actions/workflows/check.yml
