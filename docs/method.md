# How the measurement works

* **A measurement design.** Every verifier condition scores the *same* held-out candidate patches. In the construction
  pilot, each task's pool holds:
  * the agent's naturally observed **pre-correction state**;
  * constructed near misses;
  * independent valid alternatives.

  The pre-correction state is captured during the session. It existed before the verifiers, and its edits appear,
  abbreviated, in the session text that B2's generator and the correction-aware contract's proposer read. The
  alternatives and near misses are generated only after the task's verifiers are frozen (CS-04's B1 was re-selected
  afterwards, decision log D31). The fresh-agent stratum adds attempts by agents given only the first request, or the
  first request and its correction: no reference, transcript, verifier, candidate or label (protocol §15.4). Their
  context also held harness material: an environment block naming the study repository and the build session's scratch
  directory, and task-list reminders with the titles (in CS-03 and CS-04 also the descriptions) of the build session's
  task-list items, in every attempt of CS-01 to CS-03 and in 16 of CS-04's 20 (protocol §18.2 as corrected in D62;
  paper §2.1, App. B). The conditions form a 2×2 grid:

  | | plain generated tests | + predefined audit (audit:v1) |
  | --- | --- | --- |
  | initial-only contract (from the first request) | C1 `initial_plain` | C2 `initial_audited` |
  | correction-aware contract (from the whole session) | C3 `full_plain` | C4 `full_audited` |

  There are two baselines: B1 (repository tests at the reference state) and B2, the session-LLM baseline (tests that a
  model writes from the whole session, without a contract). Every generator gets the base repository and the reference
  diff, so the C1–C3 contrast isolates what the contract asks the generator to test, not what information reached it.
  The initial-only arm measures information lost during dataset construction, not agent capability.
* **Evidence-linked contracts.**
  * Each requirement carries a status (explicit, inferred, superseded or unresolved) and the turn that introduced it;
    explicit requirements carry exact quotes from the session.
  * Superseded requirements are never scored.
  * **Acceptance gate** (`src/tracecontract/contract.py`; D51). A task passes
    only if its provenance record is `eligible`, its reconstruction record passed and was made from the current files,
    and every contract it lists is valid, has no unresolved requirement and has each scored inferred requirement (in
    the reference contract, each scored requirement) accepted by human review. Each human reviewer's latest decision
    counts: reviewers who disagree block a requirement until an adjudicated review is added, and `edit` or
    `needs_discussion` blocks it until a re-review accepts it. `tracecontract accept-task` sets the status to
    `accepted` only if the gate passes; `evaluate` runs the gate again, always refuses a rejected task or source, and
    evaluates a task that has not been accepted only with `--pilot`, which the run manifest records.
  * **No task can pass today.** `tracecontract accept-task tasks/<id> --dry-run` lists three kinds of reason for each
    of the four tasks: the provenance record is `pending_review`, and no command sets it to `eligible`; no requirement
    of the reference contract has a human review; and the initial-only and correction-aware contracts hold unresolved
    requirements and unreviewed inferred ones, which the blinded review packet does not show.
* **Process-separated grading** for C1–C4 and B2: harness `tc-harness/0.3.3` for the pilot, `tc-harness/0.3.5` for new
  runs.
  * Hidden tests run in a trusted grader.
  * Candidate code runs only as an unprivileged UID allocated to that container. It cannot read the tests or write
    the results.
  * Per-call results are authenticated, and the host recomputes outcomes, so a missing or stale result never becomes
    a reward.
  * **In-call limit:** within one call, code that the snippet runs, directly or through candidate modules it imports,
    still controls what that call reports. It can, for example, detect that it is being graded. Every test of these
    verifiers therefore asserts on a returned value, not only on success; the test lint flags any test whose only
    assertions are on success (decision log D3, D36, D40).
  * Adversarial Docker probes cover the boundary (`tests/test_sandbox_isolation.py`). They include regression probes
    for the defects found during the pilot and its reviews: two in resource isolation (decision log D29–D31) and two
    start-up paths for forged results, a module shadowing the standard library (D36) and an `encodings` package loaded
    while the interpreter starts (D40).
  * A later verification by model agents found a further path for forged results in 0.3.2: a candidate `ast.py` could
    load while the wrapper formatted a snippet's exception. Harness 0.3.3 closes it and adds a regression probe for
    it. No candidate patch in the pool ships an `ast` or `unicodedata` module (D44).
  * **Harness 0.3.5** (protocol v0.8 §16.1; D52) differs from 0.3.3 in one respect: a failure while formatting or
    encoding a value or an exception for a result message never turns a successful call into a failed one and never
    leaves a call without a result. What JSON cannot encode is converted by trusted code that calls no candidate
    method, or replaced by a placeholder naming the type. Candidate code that runs while the result is formatted (a
    `__repr__` or `__str__`) can still end or stall the call: the in-call limit, unchanged. 0.3.4 was never used for a
    run (D51).
  * **Exception:** the repository-test baseline B1 runs pytest with candidate code in the reporting process. An
    adversarial candidate can forge its report (see [Limitations](limitations.md)).
* **Controlled-session protocol (CS-v1):** scenarios hashed and logged locally before each run (not a formal
  preregistration), state capture between turns, transcript sanitisation and contamination audits.
* **Reconstruction check** (`tracecontract reconstruction-check`, v2; D47, D52): each base is tested against its own
  session from recorded material only. Every changed file needs a passed first-edit or base-read item, so a file whose
  base content the session's record does not attest makes the result incomplete. All four bases pass, with every
  changed file attested (`tasks/*/reconstruction_check.json`). The leakage check recorded in each `snapshot.json` was
  vacuous as called (D47); new builds record none.
* **Labels, checks and review.**
  * Label proposals come from a pre-specified rule (D19): independent reference checks, plus the regression norm, plus
    construction intent. Disagreement gives `ambiguous`.
  * An independent model check of every held-out candidate of the pilot (`tasks/*/labels/construction_checks.json`)
    is advisory only. For the fresh attempts, an independent labeler (protocol §15.5, D55) gives the second labeling.
  * A human-review queue that shows no verifier outcomes is in `tasks/*/labels/review_queue.json`. Reviewers open it
    only after their labels are merged.
  * Human labels are to be made from a blinded review packet (`tracecontract review-packet`): the session's user
    turns, the reference contract, and each held-out change under a random id, shuffled, with no proposal or outcome;
    identical changes share one id. The packet hides the origin field but not the origin, which the content can
    reveal: near misses resemble each other and the reference, and the user's corrections describe the agent's first
    attempt. Each reviewer therefore records an origin guess per candidate, and the merge reports how often the
    guesses on the tasks' own candidates are right. The key stays with a coordinator, and
    `tracecontract merge-reviews` needs two complete reviews per task (`docs/annotation_guide.md`, decision log D43).
    It writes the reviews into the candidate files and the reference contract, which D47 froze, and the decision-log
    entry that records a merge gives their new hashes (D84). The packet takes the candidates that `task.json` lists
    and, with `--strata fresh-v1`, the fresh attempts that the analysis queues for review, which are stratum
    candidates. Their labels go to their files in the stratum, whose hashes `fresh-v1`'s `analysis.json` records among
    its inputs; since no guess option names a fresh attempt's origin, the guesses on them are counted by configuration
    and instruction variant (annotation guide, section 2; D82).
* **Harbor export** (pinned Harbor 0.25.0, separate verifier, only approved artifacts; exporter
  `tc-harbor-export/0.3.0`). Harbor makes the separate verifier's reward directory world-writable before the test
  runs; under the exporter of `c5ede4c`, two probes whose candidate code writes its own reward file (on a grader
  timeout and on a collection error) received reward 1.0. Since 0.2.0 the grade script locks the directory before
  candidate code runs and removes every reward file it did not write. 0.3.0 also refuses every task that the
  acceptance gate refuses (a rejected task or source, or a failed reconstruction check), and its verifier image has no
  setuid or setgid file. Validated with Harbor 0.25.0 under harness 0.3.5: oracle 1.0, a wrong candidate 0.0, no-op
  0.0 and no reward on either probe, while the `c5ede4c` exporter still gives 1.0 on both
  (`results/harbor_validation/tc-harbor-export-0.3.0/`). It exports only the reference solution unless candidates are
  named.

Related work: [docs/research_brief.md](research_brief.md), checked by model agents (not yet
reviewed by a human), and `paper/sections/related.tex`. Each component of the design has partial precedents, notably
SessionFarmer, SWE-Together and Trace2Eval. What the paper adds is narrow (paper §6, Positioning): initial-only and
correction-aware verifiers from the same frozen procedure, scored on attempts by agents that did or did not see the
correction, with their own violations as negatives; and natural case studies. The claim that decision log D34 records
is a conjunction that also needs a held-out pool anchored on the sessions' own pre-correction states (the construction
pilot's) and independent human labels, which do not exist yet; the claim is the paper's present statement of
contribution (paper §1 Contributions, §6 Positioning), and paper §7 describes the design to aim for once
human labels exist.
The pool's departures from blindness are listed in [`limitations.md`](limitations.md).

## What is in the repository

* **The pipeline** (`src/tracecontract/`, command `tracecontract`): session ingestion and sanitisation; contracts
  whose requirements carry a status (explicit, inferred, superseded or unresolved), the turn that introduced them and
  exact quotes; isolated workspaces for the model agents that wrote the tests of the controlled tasks' generated
  verifiers (those agents ran outside the package, and their workflow scripts and prompts are in `experiments/`;
  `scripts/make_agent_workspace.py` made the natural arm's and the fresh agents' workspaces); the building, linting,
  freezing and audit of verifiers; candidate pools and strata; label proposals; an analysis with per-family tables and
  exact sign-flip tests; static HTML reports; and an acceptance gate for tasks.
* **Sandboxed grading** (`tc-harness/0.3.5`). Hidden tests run in a trusted grader; candidate code runs only as an
  unprivileged UID unique to its container and cannot read the tests or write the results; per-call results are
  authenticated, and the host recomputes outcomes. Docker probes test the boundary, with a regression probe for each
  path to a forged result that the study's reviews found (a module shadowing the standard library, an `encodings`
  package loaded at interpreter start, an `ast.py` loaded while an exception is formatted).
* **A bench for outside verifiers** (`tracecontract bench`, [`docs/benchmark.md`](benchmark.md), D87): a verifier
  written outside the repository is graded on the 79 analysed fresh-agent attempts in the same sandbox and scored with
  the published analysis' code, beside the published conditions. Graded again by it as submissions, in rebuilt
  images, the five process-separated published verifiers gave the run's outcome and the same status for every check
  on all 83 candidates of each (D89; `results/bench_validation/fresh-v1-baselines/`).
* **Task cards and the human review** ([`docs/task_cards/`](task_cards/README.md),
  [`docs/human_review.md`](human_review.md), D88): a card per controlled task, generated from the tracked files,
  lists the checks that need no human (each passes, with the command that runs it again), what needs the base
  snapshot, Docker or the git history, and the reasons the acceptance gate gives (49 over the four tasks; no human
  review exists yet); the guide says what the human review covers, in what order, and which decisions it waits on.
* **Harbor export** (`tc-harbor-export/0.3.0`), validated with a pinned Harbor 0.25.0: the oracle gets reward 1.0, a
  wrong candidate and a no-op 0.0, and two probes that plant their own reward file get none, while the earlier
  exporter (`c5ede4c`) gives them 1.0 (`results/harbor_validation/tc-harbor-export-0.3.0/`).
* **An evidence ledger.** Every number in the manuscript's text is a generated macro and every table is generated
  from recorded files; each value has a ledger entry naming the file and field it comes from
  (`paper/evidence_ledger*.md`), and `paper/check_numbers.py` fails on any digit or count word outside a macro.
* **Byte-for-byte regeneration.** From the recorded controlled runs, the analyses, reports, tables, figures and
  ledgers regenerate byte for byte, apart from the git revision and code hashes that an `analysis.json` records; the
  natural run's tables regenerate from its published `analysis.json` (see [Reproduce in full](reproduce.md)).
* **One command for every check** (`make check`, which runs `scripts/check_all.py`;
  [Check everything](reproduce.md#check-everything)): the paper's generators and its number and abstract checks, the
  frozen inputs, each regeneration check, the data manifests, the release PDF rebuilt and compared with its recorded
  sha256, the tracked-files scan and the offline test suite, one line per step with the command that runs it again.
  `.github/workflows/check.yml` runs it once for each commit on `main` and each pull request.
* **A flat table of the lead run** (`scripts/export_attempts.py`, with `--check`):
  `data/fresh/fresh-v1/attempts_table.csv` has one row per analysed attempt and per reference solution, with its
  labels (model proposals; the human label is empty), its outcome under each condition and its patch's sha256, and
  `attempts_table.md` documents each column.
* **Sessions of one's own** ([`your_own_sessions.md`](your_own_sessions.md)): the pipeline on other sessions, step by
  step, with the steps that need a model agent or a person; a test reruns each command it shows.
* **Privacy scanning** (`scripts/scan_tracked_files.py`): the working tree and every file version a push would send
  are checked for credentials, session-local paths, e-mail addresses, private markers and, for the natural arm, the
  logins tied to the sampled pull requests, the natural tasks' thread texts, their repositories' names and their
  upstream code lines. The natural run is published as identifiers, hashes and outcomes only; the screening records
  hold more (`docs/data_card.md`, Personal information).
* **A downstream-training plan, not run** (`experiments/downstream_plan_v0.1-draft.md`): rejection-sampling
  fine-tuning and then RL, with first-request against whole-session verifiers as the data filters and rewards, matched
  budgets, held-out repositories and human labels as the judge, and why the present families cannot support it. Its
  tested data step (`scripts/build_training_selection.py`, `configs/downstream/`) lists what each verifier would admit
  from the recorded fresh attempts (`results/analyses/fresh-v1-training-selection/`). *That selection is
  post hoc, exploratory (not pre-specified).* It is an illustration and measures no training value.
* **An audit of the labels' blind spots** (CMA-v2, `results/analyses/mutation-audit-v2/`, D85). *It is
  post hoc, exploratory (not pre-specified).* Its plan was frozen, and its lock written, before any grading other
  than an earlier 8-mutant pilot's. It graded constructed violations, semantics-preserving variants, correction
  reverts and generic mutants of each reference (mechanical mutations of the lines it added, aimed at no
  requirement) by every source and by differential execution against the reference (the generic mutants a second
  time only where the plan's rule asks). Its code is the probe (`scripts/mutation_probe.py`), the analysis
  (`scripts/mutation_audit_analysis.py`) and the later extensions (`scripts/cma_v2_extension.py`), whose
  `regenerate --check` rebuilds the published analysis from the records byte for byte. It is not a protocol
  amendment, and changes no run.
* **Tests:** an offline suite (fixtures, and read-only checks of the recorded tasks, transcripts and runs) and a
  Docker suite (`-m docker`: the grading-isolation probes, the bench's sandbox tests and the fresh-agent wrappers),
  which passed on 2026-12-15 when the bench was added (D87). [Install and test](reproduce.md#install-and-test) gives
  the latest counts and the tests that skip: those that need the unpublished natural data or files kept outside the
  repository where the natural arm was built (its wheelhouses and the private records), those that need the base
  snapshots, and those that read the git history.
* **Records:** a protocol hashed and logged locally before each run it governs (`experiments/protocol.md`; not a
  formal preregistration), a decision log (D1 to D109), run manifests with code revisions, image identifiers and
  hashes, and the prompts that produced the model-written artifacts (`experiments/prompts/`).

## Layout

```
src/tracecontract/   schemas, ingest/, contract, snapshot, reconstruction, patches, sandbox/, verifier, audit,
                     evaluate, strata, metrics, stats, analysis, report, review, duplicates, triage, shadowing,
                     harbor_export, controlled, natural_pr, natural_env, natural_privacy, roots, tasks, store, bench,
                     taskcard, cli
tasks/<id>/          task manifests, provenance, triage proposals, contracts (+ mappings), candidates, strata/
                     (the fresh attempts), verifiers, labels, reconstruction check
data/                manifests (incl. natural-data screening records), sanitised controlled transcripts, scenarios,
                     reference proposals, fresh-attempt records (data/fresh/), labeler audits
experiments/         protocol.md (amendments up to v0.12, §20), precision_plan_v1.0-draft.md (not adopted),
                     downstream_plan_v0.1-draft.md (a draft, not run, not adopted), prompts/ (workflow scripts and
                     agent prompts), natural_workflow/ (the natural recipe's workflow)
configs/             the downstream plan's data-step configuration (configs/downstream/), applied post hoc to
                     fresh-v1
results/runs/<id>/   manifest, raw results, analysis, comparisons, report (logs are local only); the natural run as
                     identifiers, hashes and outcomes
results/analyses/    post hoc, exploratory re-analyses of frozen runs, and CMA-v2, the post hoc audit of the
                     labels' blind spots (mutation-audit-v2/)
results/audits/      the pilot's audit results, per task, audited condition (C2, C4) and iteration
results/harbor_validation/  recorded Harbor validation outputs (fixture task)
results/bench_validation/   the bench's re-grading of the published verifiers
scripts/             label proposals, construction checks, review queues, duplicates, preflight, run comparison,
                     publication scan, frozen-input check, exploratory re-analysis and its check, natural-data
                     screening and publication, agent workspaces, abstract check, training selection, the label
                     audit, the same-code view, the attempts table, the README's figures, and every check in one
                     command (check_all.py)
tests/               the offline and Docker tests and their fixtures
docs/                the documentation (index: docs/README.md): this page, the results, the limitations,
                     reproduction, lessons, the bench, sessions of your own, the task cards and the human review, the
                     README's figures, the research brief and notes, decision log, data card, annotation guide,
                     internal review, hard questions and exercises
THIRD_PARTY_LICENSES/ licence notices of the redistributed upstream code
paper/               LaTeX manuscript, the PDF of release v0.1.0 (TraceContract-v0.1.0.pdf), bibliography
                     checked by model agents, table and figure generators, number checker, evidence ledgers
LICENSE              MIT licence of the code
LICENSE-DATA         CC BY 4.0 licence of the study's data, documentation and text
CITATION.cff         citation metadata
CHANGELOG.md         the release notes
README.md            the study's landing page
STATUS.md            where the study stands and what remains
RELEASING.md         the maintainer's steps on GitHub and the full privacy scan
Makefile             make setup, make check and make check-quick
.github/workflows/   the CI workflow, which runs make check
pyproject.toml       the package, its dependencies and metadata; constraints.txt pins the versions installed
```
