# Status

Last updated: 2026-12-15 (UTC), after the run `natural-pr-v1` (decision log D76 to D78), the manuscript's restructure
(D79), a final fix round after a fresh verification (D80), the scanner's idiom rule for screened texts (D81), a round
before human review (D82), the corrections that followed a final review of `f3ae845` by model agents (D83) and the
open owner decisions that the build session settled on the owner's instruction of 2026-11-25 (D84), all with no new
result; and after CMA-v2 (D85), a post hoc, exploratory audit of where the labels and the requirement-list verifiers
accept the same changes, which graded perturbations in its own records, changed no run and added the paper's
Appendix J; for release v0.1.0, after a final audit (D86); after the bench for outside verifiers (D87); and after the
task cards and the guide to the human review (D88); and after the bench's re-grading of the published verifiers
(D89). D82 let the review packet take the fresh attempts,
revised the abstract and the stated scope of the evidence, added a downstream-training plan (not run) and brought the
README and the stale passages below up to date from the records; D84 set the author line, the licences and the
other open owner decisions. Nothing here is peer reviewed, and no human labels exist.

## Where the study stands

* **Lead result: fresh-agent attempts (`fresh-v1`, D61, D62).** 80 new agent attempts on the four controlled tasks,
  79 distinct graded patches, harness 0.3.5 with 3 repeats. Of the 40 attempts that saw only the first request, 27
  violate the correction. The initial-only verifiers (C1, C2) accept 24 of them; C3, C4, B2 and B1 accept none.
  This contrast is largely fixed by the design (D80): each violator breaks a requirement that only the correction
  states, which C1's contract lacks and C3's covers. By the study's procedure every model-written artifact, the labels
  included, comes from one model family of one provider; the corrections were scripted by the study's agent; and no
  candidate was optimised against a verifier, so these rates say nothing about a verifier used as a reward under
  optimisation (paper §8, items 3, 7 and 8).
  * The audit removed no false acceptance and added 6 false rejections (C4, CS-03).
  * B2 matches C3 and C4 on false acceptance.
  * All 34 of B1's false rejections come from tests the session agent added (a split by the checks' origin: post hoc,
    exploratory (not pre-specified), as in the pilot).
  * Labels are model proposals: the independent labeler, a model labeler of the same model family written from the
    same reference contract, agrees with D19 on 77 of 79 units. The study has four
    families, so no two-sided p below 0.125 is possible, and the result is descriptive.
* **Construction pilot (`pilot-v0.3.3`).** A development study since protocol v0.7. Its re-grade under harness 0.3.5
  gives the same outcome on all 240 pairs (D54).
* **Natural PR-review arm (`natural-pr-v1`).**
  * Screening is done for both samples: 31 of 150 and 91 of 534 comments qualify at S9 (model-judged; D63, D66).
  * S10 is done for the first sample, with 6 of 22 families accepted. The extension's S10 was stopped and is to be
    redone.
  * The recipe is fixed (D64, D65). Its phases P1 to P7 ran for all six families, each phase end committed
    (D70, D72, D75).
  * At the first audit, the natural reference fails 9 of the 12 audited verifiers. Five audits stay failing after
    three revisions (D27).
  * `natural-pr-v1` graded the six families, and its analysis is published in `results/runs/natural-pr-v1` (D76 to
    D78). The paper reports them as exploratory case studies, per family only. The extension's S10 is to be redone,
    for `natural-pr-v2`.
  * Read with the reference gate, the case studies say little about corrections (D80): C1 and C3 reject every
    candidate, their reference included, in NP-03, NP-05 and NP-18 (C4 too in NP-03, C1 alone in NP-20), and the
    repository tests pass the unchanged base in NP-03, NP-05, NP-19 and NP-20. In NP-04 and NP-19 the
    correction-aware verifiers accept near misses that break a correction requirement.
* **A post hoc audit of the labels (CMA-v2, D85; `results/analyses/mutation-audit-v2/`, paper App. J).** Exploratory: a
  review of its plan's first version had already counted the 11 CS-02 attempts below, and its plan was frozen, and its
  lock written, before any grading other than an earlier 8-mutant pilot's. Of the 50 valid fresh attempts, 12 are
  accepted by every requirement-list source (C1 to C4, IL) yet fail a check, model-written like every witness here, that
  two blind mappers tie to a user statement or to behaviour the base and the reference share. 11 are in CS-02: only the
  session agent's own tests reject them, and they are exactly the 11 valid attempts that differential execution finds
  changing such a behaviour, with probes chosen from the names of those tests. The CS-03 member is disputed. Among
  CS-02's generic mutants that change such a behaviour, both labels accept 8, every list verifier accepts them too, the
  agent's tests reject 4 and nothing rejects 4; in CS-03 the labels accept 9 that C1, C2 and B2 reject (C3 and C4, 6 of
  them). Whether the CS-02 behaviours are requirements is the owner's adjudication, which is open (Blocked).
* **Manuscript (`paper/`).** Restructured after an independent review (D79), with the natural section written from the
  run's cells into the template fixed before its analysis (D77; D79 records the integration), then revised after a fresh
  verification (D80): the lead contrast stated as largely fixed by construction, the shared source of the labels and
  the correction-aware verifiers stated, the natural case studies read family by family with the reference gate, the
  natural per-family detail moved unchanged to App. G, and four references on patch overfitting, test oracles and
  requirements change, each checked by model agents against its DOI's Crossref record (D80). Before the human review
  (D82) the abstract was rewritten around the planned measure, with the violators as denominator, and §8 gained the
  threat "No optimisation pressure". It compiles to 81 pages (the main text ends on page 23, and the references begin
  on page 24; Appendix J, the post hoc audit of D85, is on pages 78 to 81) with no `UNFILLED` marker, and every number in it
  is a generated macro with a ledger entry. A model reviewer,
  the one that checked D80's round, judged it close to a credible preprint as a methods or negative-results note (a
  workshop or an arXiv note, not a main track).
  Its author is Raj Kashikar, Cornell University (D84); the author's own review before any upload remains.

## What remains for the natural arm

* **History.** Round 5 built the natural analysis and its privacy tools (D69) and ran P1 to P4 for the six families
  (D70), with a phase-end log committed and pushed after each phase (D65); later rounds finished P5 to P7 and the run
  `natural-pr-v1` for the first sample (D72, D75 to D78). Protocol v0.12 §20.2 (D71) gives each sample its own run, so
  what remains is the extension's:
  1. Redo the extension's S10 (19 families, D66) and build its newly accepted families through D64's phases P1 to P7
     with `experiments/natural_workflow/natural_phase.js` (args `{task, phase, transcripts, config_b_model}`), running
     `scripts/record_phase_end.py` and committing the log alone after each phase (the P5 line pushed before P6, F7).
  2. Propose D19's labels, run the pre-flight and the run `natural-pr-v2`, which grades the extension's families on its
     own (§20.2, §20.3), then analyse and publish it.
  3. Before reading its results, read D70's observations: the natural reference often fails its own contract.

## Completed

* **Package `src/tracecontract/`:**
  * ingestion: schemas, Claude Code transcript ingestion and sanitisation;
  * contracts: recovery, validation and the acceptance gate, which `tracecontract
    accept-task` applies and `evaluate` enforces (a task that has not passed it is
    evaluated only with `--pilot`; none has passed, and none can yet: see Blocked).
    The gate takes each human reviewer's latest decision on a requirement: reviewers
    who disagree need an adjudicated review, and `edit` or `needs_discussion` blocks
    the requirement until a re-review accepts it. It also requires an `eligible`
    provenance record and a passed reconstruction record made from the current files
    (D51, D52; the rules stand, DOCU-23, D84);
  * the bench (`tracecontract bench`, `docs/benchmark.md`, D87): a verifier written
    outside the repository, graded on the 79 analysed `fresh-v1` attempts in the
    same sandbox and scored with the analysis' own functions, beside the published
    conditions; scoring the run's own outcomes reproduces its analysis, and grading
    the five process-separated published verifiers again gave the run's outcome and
    check statuses on all 83 candidates of each (D89);
  * the task cards (`tracecontract task-card`, `docs/task_cards/`, D88): per controlled
    task, the checks that need no human (all pass), the command that runs each again,
    what needs the snapshot, Docker or the history, and the gate's reasons, verbatim;
    `docs/human_review.md` says what the human review covers and what it waits on;
  * snapshots and the patch policy. The leakage check recorded in each
    `snapshot.json` was vacuous as called: it compared the base with itself, so it
    could flag only a `.git` directory (D47). New builds record none. Each base is
    checked against its own session instead (`tracecontract reconstruction-check`,
    version 2 since D52; records in `tasks/*/reconstruction_check.json`). Version 2
    rolls the result up per changed file: a file without a passed first-edit or
    base-read item makes it incomplete, which is how a leak masked by a shell command
    the check cannot follow now shows. The command exits 0 when the check passes, 1
    when a check fails and 2 when the result is incomplete. All four bases pass, with
    every changed file attested. The acceptance gate and the pre-flight require a
    passed record made from the current transcript, base manifest and candidate
    patches (protocol v0.8 §16.5);
  * grading: a process-separated sandbox grader with trusted aggregation (harness
    `tc-harness/0.3.3` for the pilot). A later verification by model agents found a
    further path for forged results in the error handling of 0.3.2, which harness
    0.3.3 closes (D44). New runs use `tc-harness/0.3.5` (protocol v0.8 §16.1; D52). It
    differs from 0.3.3 in one respect: a failure while formatting or encoding a value
    or an exception for a result message never turns a successful call into a failed
    one and never leaves a call without a result. A result that JSON cannot encode
    (mixed or tuple keys, cycles, nesting deeper than 100 levels, dict subclasses whose
    methods raise) is converted by trusted code that calls no candidate method, with
    placeholders naming the type, and a last-resort message keeps `ok` and the error
    type. Two further behaviours apply only where 0.3.3 left a call without a result:
    a fallback for messages longer than the 199,921 characters the grader can read
    back, and a guarded output flush. Candidate code that runs while the result is
    formatted (a `__repr__` or `__str__`) can still end or stall the call. Harness
    0.3.4, which caught only exceptions raised in `repr()`, `str()` and traceback
    formatting, was never used for a run; protocol v0.7 §15.3 described it too broadly
    (D51). Within one call, code that the snippet runs still controls what that call
    reports, so every test of the process-separated verifiers asserts on a returned
    value, not only on success (the in-call limit; D3, D36, D40);
  * verifiers: specs (hashing, linting, freezing) and audit:v1;
  * evaluation: the evaluation matrix, and metrics (FA/FR, task-family cluster
    bootstrap, paired differences);
  * reporting: analysis (label policies, contradiction-aware contract coverage,
    mapper agreement, review queue, exploratory sensitivity), static HTML report,
    Harbor export and the CLI. A run graded with harness 0.3.4 or later, that is every
    new run, gets the reporting rules of protocol §15.7 and §16.6 (`tracecontract
    analyze --reporting-rules`, default `auto`): a per-family primary table, exact
    sign-flip p-values with their attainable floors, each distinct graded patch
    counted once, the oracle-gated view, solve rates and audit exclusions for fresh
    attempts, and bootstrap intervals in an appendix, marked as not inferential below
    10 families. The report names each run's populations and never pools them
    silently. The frozen pilot's analysis and report regenerate identically;
  * checks: same-code duplicate detection (`scripts/find_duplicates.py`), a stricter
    re-audit of the generator transcripts (`scripts/strict_reaudit.py`, D44), and a
    scan of the working tree and of every file version in the commits a push would
    send (`scripts/scan_tracked_files.py`). The scan is a manual step before each
    push, run with a private-marker file kept outside the repository; it is not a
    git hook (D44). With `--aidev-logins` it also checks for the 119 logins and names
    tied to the sampled AIDev pull requests, loaded in memory from the AIDev files,
    and for @handles in files under `tasks/` and `data/` (D48, D52); since D69 it also runs with
    `--natural-texts data/natural/tasks`, which checks for the natural tasks' texts, code lines and repository
    names;
  * fresh-agent tooling (protocol §15.4, §16.2; D52), used for the 80 attempts of `fresh-v1` (D56, D57, D61):
    `scripts/make_agent_workspace.py --role fresh --variant u1|final` builds an
    isolated workspace whose instruction is U1, or U1 and U2, with each path of the old
    workspace replaced by the new workspace's, recorded in its manifest with the
    instruction's sha256; `tracecontract add-stratum-candidate` registers an attempt's
    final state as a stratum candidate without touching `task.json`; and
    `scripts/strict_reaudit.py --fresh` audits each attempt's tool inputs and outputs,
    with everything outside its workspace forbidden. Subagents' shell commands start
    in the study repository, so attempts must use absolute paths, and the audit
    excludes any attempt that does not;
  * records: the rule-based triage proposals of the four tasks are in the sidecars
    `tasks/<id>/triage.json`, and the four provenance records are restored byte for
    byte to `c5ede4c` (D52).
* **Tasks.** Four controlled sessions (protocol CS-v1) compiled into `tasks/CS-01` …
  `tasks/CS-04`. Per task:
  * contracts: initial-only and full-session contracts, plus a reference contract
    built from the intended requirements, which were hashed and logged locally
    before each session ran. The study's AI agent, the same model as the session
    agent, wrote the scenarios and their reference operationalisation;
  * verifiers C1–C4, B1 and B2, plus frozen independent reference checks;
  * held-out pool: the pre-correction state, captured during the session, plus 2
    valid alternatives and 5 near misses generated after the task's verifiers were
    frozen (CS-04's B1 was re-selected afterwards, D31). The generator audits found
    0 forbidden reads but inspect tool inputs only. The generators, the
    reference-check writers and their reviewers shared the build session's scratch
    directory, which also held other agents' files and some material derived from
    candidates; the first audit treated only its sealed subfolders as forbidden. A
    stricter re-audit, which treats the whole directory as forbidden, found no read
    of candidate, verifier or sealed material. Some listings showed file names
    (`git status` among them, which named held-out CS-02 candidate files), and one
    reviewer read all of another reviewer's test runner there, which holds no
    candidate or other verifier material (D44, D46). Near-miss generators ran B1's tests, and three held-out
    candidates duplicate a development attack (D37, D40, D41);
  * labels: D19 label proposals and independent construction checks; a blinded
    review packet for human labels (`tracecontract review-packet`, D43, D44), which
    hides the origin field but not what the content reveals about origin;
  * review queue: `labels/review_queue.json`, with no verifier outcomes, which
    reviewers open only after their labels are merged;
  * two model requirement mappings.
* **Protocol** v0.1 → v0.2 → … → v0.8 → v0.9 → v0.10 → v0.11 → v0.12
  (`experiments/protocol.md`). Each version was hashed and logged locally before the
  runs it governs (D15, D22, D32, D39, D40, D44, D48, D51, D53, D57, D60, D71); v0.7
  onwards govern only later runs, re-analyses and the natural arm, and change nothing
  in the pilot. This is not a formal preregistration.
* **Final pilot run** `results/runs/pilot-v0.3.3`:
  * 240 pairs, harness 0.3.3, one code revision, no infrastructure outcomes;
  * labels re-proposed under 0.3.3 first, identical to the earlier proposals (D45);
  * agrees with `pilot-v0.3.2` (harness 0.3.2), `pilot-v0.3.1` (0.3.1) and
    `pilot-v0.3` (0.3.0) on all 240 pairs, in reward and in exact outcome;
  * analysis, report (`report.html`), and comparisons with the superseded runs
    `pilot-v0.3.2`, `pilot-v0.3.1`, `pilot-v0.3`, `pilot-v0.2` and `pilot-v0.2-h2`.
* **Research brief** adversarially verified by model agents (close reading, a fresh
  search, citation verification and a fact check; `docs/research/review_*.md`); not
  yet reviewed by a human. Related work rewritten from the verified findings;
  bibliography checked by model agents on 2026-11-18. The claim was narrowed to a
  conjunction (D34); D84 took the paper's present statement of contribution as the claim.
* **Manuscript** (`paper/`):
  * all sections drafted;
  * every table generated from records (`paper/make_tables.py`, which checks its
    arguments first and replaces the tables only after every one has been written;
    regenerating from `pilot-v0.3.3` with the documented command gives the tracked
    tables and ledger byte for byte);
  * an evidence ledger listing every table number with its source file, and, since the restructure (D79), every
    number in the text a generated macro with a ledger entry, which `paper/check_numbers.py` checks (23 files since
    Appendix J, no number outside a macro, 2026-12-10);
  * compiles to 81 pages (the main text ends on page 23, and the references begin on page 24; Appendix J on pages 78
    to 81), with no overfull box, no undefined reference or citation and no LaTeX or Biber warning (rebuilt on
    2026-12-10 from a clean copy of the files to be committed, after D86; after D85 the references began on page 23;
    D84 recorded 77 pages, and D80 and D82 76, D82 with the
    references from page 23). The 29 pages of
    2026-11-21 were the draft before the rebuild around `fresh-v1` (D66) and the restructure (D79).
* **Reviews by model agents** (of the build session's model family, one model family of one provider; not human
  review):
  * an internal review with six lenses, whose skeptic agents checked findings until
    that stage was stopped for the final run;
  * a review of how each of its findings was resolved;
  * a final audit of every public claim and number (D40);
  * a verification of the fixes that followed them (D44), after which a second
    workflow corrected the text in six batches, each checked by a second agent (D45);
  * a final read-only verification of all of round 3, whose findings were fixed or
    disclosed (D46);
  * a re-audit of the repository against the original specification (D47);
  * a read-only verification of round 4 through four lenses (D51), whose findings
    were fixed (D52) or are tracked for later phases;
  * the two-lens reviews of D74 and D77; the three-lens reviews of D79; the accuracy and venue reviews of D80 and the
    check of its fix round; the reviewer of D81; D82's two reviewers (the round's parts, and the downstream plan); and
    the four-lens read-only review of `f3ae845` and the check of its fix round (D83).

  Findings, verdicts and dispositions of the reviews through D46 are in `docs/internal_review.md`; those of D47 and
  later are in their decision-log entries.
* **Other documents:** annotation guide v0.4 (blinded review packet, D43, D44; its
  description of the acceptance gate corrected on 2026-11-21, and its section on candidate strata in the packet
  added on 2026-11-24, D82), data card, decision log
  D1–D88 (round 4: D47 to D52; the later rounds: D53 onwards), the downstream-training plan
  (`experiments/downstream_plan_v0.1-draft.md`: a draft, not run and not adopted; D82),
  submission-readiness notes (arXiv pages re-checked 2026-11-23), the
  ownership/defense notes, workflow and agent prompts (`experiments/prompts/`), and
  third-party licence notices (`THIRD_PARTY_LICENSES/`).
* **Round 4 (2026-11-21; D47 to D52, with the re-grade of D54):**
  * a re-audit against the specification by model agents (D47), protocol v0.7 (D48),
    a verification of round 4 by model agents and protocol v0.8 (D51), and the fixes
    from that verification (D52);
  * natural-data screening (D47, D48, D50). All 30 Trace Commons sessions were
    rejected, none reconstructable (`data/manifests/screening_natural.json`). In AIDev
    v5, the deterministic stages S1 to S8a leave 684 review comments on 190 pull
    requests (`data/manifests/screening_natural_aidev.json`), of which a random sample
    of 150 went to the model-judged stage S9
    (`data/manifests/screening_natural_aidev_s9.json`). Two model judges per comment
    found 31 that qualify: both say the comment asks for a behaviour change or reports
    a defect, that the first later commit touching the commented file addresses it,
    and that it can be checked offline. That is 20.7% of the sample (Wilson 95%
    interval 15.0% to 27.8%), from 25 pull requests in 14 repositories, or 20
    provisional families at most 2 per repository. 19 comments could not be judged,
    because their repositories could not be fetched here, and the judges disagreed on
    2, which are excluded. These are model proposals, not human coding; the 117
    failures are rows of `data/manifests/rejection_ledger.json`. Stage S10
    (replayability) later accepted 6 of the first sample's 22 families (D59), which `natural-pr-v1` graded (D76 to
    D78);
  * harness `tc-harness/0.3.5` for new runs (above), and Harbor exporter
    `tc-harbor-export/0.3.0` (see Tested);
  * a frozen-input check, `scripts/verify_frozen_inputs.py`, which `pilot-v0.3.3`
    passes. It exempts only the git revision that `analysis.json` records and analysis
    code that changed since the run, as long as the analysis and report regenerate
    byte for byte; since D52 the provenance records' triage field is no longer exempt;
  * the reconstruction check and the enforced acceptance gate (above);
  * an exploratory re-analysis of `pilot-v0.3.3` and a draft precision plan, which is
    not adopted (D49);
  * the reliability re-grade of `pilot-v0.3.3` under harness 0.3.5 with three repeats
    (protocol §15.3, §16.1), run `pilot-v0.3.5-regrade` (2026-11-21, 07:21:53 to 08:18:38 UTC). It agrees with
    `pilot-v0.3.3` on all 240 pairs, in reward and in exact outcome, with no unresolved outcome (D54).

## Tested

* **1,637 tests** (D89), 1,615 offline and 22 Docker (`.venv/bin/python -m pytest --collect-only -q`). Counting them
  needs a reachable Docker daemon: without one, `tests/test_sandbox_isolation.py` is skipped whole at collection, and
  the command lists 1,618. D89 added 11 offline tests, for the archived re-grading (`tests/test_bench.py`).
  D88 added 20 offline tests, for the task cards (`tests/test_task_card.py`) and
  `schema-check` (`tests/test_schema_check.py`). D87 added 33, for the bench: 31 offline (`tests/test_bench.py`) and
  2 Docker (`tests/test_bench_docker.py`). On 2026-12-15, in a new container with the base snapshots built and without
  the natural data, 1,604 offline tests passed (D89) and 11 skipped (9 for want of the natural data, 2 for want of files kept
  outside the repository where the natural arm was built), and the 22 Docker tests passed. D86 added one offline
  test, for the preflight's Docker check
  (`tests/test_preflight_run_rules.py`). CMA-v2 added 107 offline tests (D85): 70 for its probe and analysis
  (`tests/test_mutation_probe.py`), 27 for its extensions (`tests/test_cma_v2_extension.py`) and 10 for the paper's
  `--common-mode` (`tests/test_make_tables_common_mode.py`). On 2026-12-10 the build checkout passed all 1,553 offline
  tests and the 20 Docker tests (D86), as it had the 1,552 offline tests before D86's test (D85). Before CMA-v2 there
  were 1,465 (1,445 offline; D84). D82 added 90 offline tests: 17 for the review packet's strata
  (`tests/test_review_packet_strata.py`) and 73 for the downstream plan's data step
  (`tests/test_build_training_selection.py`); D84 added one, for the scanner's allowlist. On 2026-11-25 the build
  checkout, which holds the natural data, passed all 1,445 offline tests and the 20 Docker tests. A clone with the base
  snapshots built and without the git-ignored `data/natural/` passed 1,436 offline tests, and 9 skipped, all for want of
  the natural data; before the snapshots are built, 14 more skip, and since D85 another 8, of CMA-v2's probe tests (in a
  copy of the files to be committed, without snapshots or natural data, CMA-v2's three test files and
  `tests/test_check_numbers.py` gave 134 passed and those 8 skipped). At `2daa725` there were 1,374 (1,354 offline;
  D81). In a checkout under `/tmp`, one location test of `tests/test_agent_workspace.py` failed, because the rule that
  refuses roots around the checkout itself refused `/tmp` before the session-directory rule the test expects; the test
  now puts the checkout beside its fixture study for that check (2026-11-23). Earlier counts: 373 at `a0542bb` (353
  offline, 20 Docker), all passing on 2026-11-21 (D52), and 378 with the first table-generator tests; on 2026-11-18,
  after the final pilot run, 80 (63 offline, 17 Docker).
* **Offline tests:**
  * schemas, ingestion and evidence alignment;
  * supersession, contract validation and the acceptance gate;
  * patch policy, the leakage-check function (given an independent reference base;
    the task build called it without one, D47), and verifier lint/freeze (re-freezing
    refused, the check-list hash required);
  * trusted aggregation: missing, stale or crashed results never pass;
  * metrics, label policies, coverage and κ;
  * same-code duplicate detection and the Harbor export layout;
  * audit hold-out guard;
  * the blinded review packet and its merge (type checks, all-or-nothing writes,
    disagreement on violated requirements; with candidate strata, their blinding, the refusals before anything is
    written and the merge into the stratum files, D82), and the strict re-audit (26 shell forms,
    attribution of scratch-directory reads);
  * round 4: the gate's review rules (each reviewer's latest decision, adjudication,
    re-review after `edit`) and its enforcement in `accept-task`, `evaluate` and the
    pre-flight, including the reconstruction record; the reconstruction check (v2)
    and differential tests against the transcript replay, which shares its Edit
    semantics; transcript replay, triage and its sidecars, the natural-data sanitiser,
    the AIDev funnel on a synthetic population, the manifest builder and the
    pseudonymiser for the later natural stages; the Harbor export's gate refusals and
    planted-reward grade paths, including cleanup on a bind-mounted directory; the
    frozen-input check and the exploratory re-analysis; agent workspaces (what each
    role may see, outside paths, the path substitution) and the fresh-attempt audit;
    the schema identifiers of §16.3, candidate strata and their registration,
    generation records, and D19 proposals for natural origins and strata; the
    reporting rules and pre-flight rules of new runs; and the table generator, whose
    `--help`, wrong arguments and failures leave every file in place.
* **Docker probes of the grading boundary:**
  * results are not writable and hidden tests are not readable;
  * the grader cannot be signalled, and there is no network;
  * the UID is unprivileged and unique to the container;
  * timeouts and fork bombs are contained, and daemons are reaped;
  * forged or rewritten results are detected, protected test edits are discarded,
    and path traversal is rejected;
  * per-UID limits are not shared across containers;
  * thread capacity holds after allocation churn;
  * a candidate `json.py` that shadows the standard library cannot forge results;
  * a candidate `encodings` package cannot forge results at interpreter start;
  * startup hooks and packages written at runtime never load in later calls;
  * a candidate `ast` module cannot forge the result of a snippet that raises (D44);
  * a candidate `__repr__` or `__str__` that fails while a result is formatted
    becomes a placeholder, and a result that cannot be encoded never changes the
    outcome (harness 0.3.5; 17 probe checks fail under 0.3.4 and pass under 0.3.5,
    D52);
  * the fresh-agent workspace wrappers run Python and pytest in the image, read-only
    and offline.
* **Characterisation probe:** the in-process repository-test baseline (B1) can be
  forged by an adversarial candidate. This is a documented limitation (D42).
* **Harbor:** export validated with oracle and no-op trials on a fixture task under
  harness 0.3.3 (Harbor 0.25.0; D35, D39, D40, D45). The outputs are recorded in
  `results/harbor_validation/tc-harness-0.3.3/` (and, for 0.3.2,
  `tc-harness-0.3.2/`). Exporter `tc-harbor-export/0.2.0` was validated on 2026-11-21
  under harness 0.3.3, with the same trials and two probes whose candidate code writes
  its own reward file, on a grader timeout and on a collection error: both ended
  without a reward, while under the earlier exporter both received reward 1.0
  (`results/harbor_validation/tc-harbor-export-0.2.0/`). Exporter
  `tc-harbor-export/0.3.0` was re-validated under harness 0.3.5 (D52): oracle 1.0, a
  wrong candidate 0.0, no-op 0.0, no reward on either probe, and no setuid or setgid
  file in the verifier image; the control run with the `c5ede4c` exporter still gives
  1.0 on both probes (`results/harbor_validation/tc-harbor-export-0.3.0/`).

## Main pilot findings (automated labels; descriptive only)

* **Initial-only verifiers.** C1 accepts 6/17 invalid held-out candidates and
  rejects 2/10 valid ones. Every candidate it accepts is correction-violating, as 16
  of the 17 invalid candidates are.
* **Correction-aware verifiers.** C3 and C4 accept 0/17 and reject 0/10, under the
  rule's labels. They accept all three valid-labeled candidates that the independent
  check disputes.
* **Baselines.**
  * B2 accepts 1/17.
  * B1 accepts 5/17 and rejects 4/10. All four rejections come from tests the
    session agent added. On upstream tests only (exploratory), B1 accepts 13/17 and
    rejects 0/10; both numbers largely follow from the label rule. B1's near-miss
    outcomes are not blind to construction (D37).
* **Audit.** Four of the eight audited verifiers are identical to the plain ones. On
  the other four it changed one outcome out of 32.
* **Selection effect.** The 5 ambiguous near misses are the hard cases. Two
  exploratory relabelings raise C3/C4 false acceptance:
  * 3/22 when labeled by construction intent;
  * 6/25 when labeled by the independent construction checks.
* **Duplicates.** Without the three held-out candidates that duplicate a
  development attack (exploratory), C1 accepts 4/14 and C3/C4 0/14.
* **Anchor states.** 2 of 4 pre-correction states are labeled valid. In one task the
  initial-only contract proposer inferred the whole correction.
* **Intervals.** Cluster-bootstrap intervals are degenerate where all four families
  have the same rate or difference; they are marked, and exact binomial intervals
  are reported next to them.

## Blocked (needs people, money or the owner's own act)

* **Human annotation.** Contracts, the 32 held-out candidates and the 79 analysed fresh attempts need review by two
  qualified human reviewers per task. A coordinator builds the blinded review packet
  (`tracecontract review-packet`) and keeps its key. The reviewers work from the
  packet only, following `docs/annotation_guide.md`, and `tracecontract
  merge-reviews` merges their labels once every task has two complete reviews. The
  queue (`tasks/*/labels/review_queue.json`) is opened only after the merge. The
  paper's central claim needs these labels. The analysis of `fresh-v1` queues all 79 analysed attempts for human
  review (`labels.<task>.strata.fresh-v1.review_queue` in its `analysis.json`), as the paper's App. H says. The
  attempts are stratum candidates (`tasks/*/strata/fresh-v1/`, 20 per task), and
  `tracecontract review-packet ... --strata fresh-v1` puts these 79 among each task's own held-out candidates (8 per
  task, 32 in all), blinded as they are, and leaves out the excluded CS-02-fresh-A-final-1 (annotation guide,
  section 2; D82). On the recorded tasks such a packet holds 110 items for 111 candidates (28, 27, 28 and 27 items
  per task), because two CS-04 pilot candidates have the same diff and share an id. `merge-reviews` appends the
  attempts' labels to their files in the stratum (D84; owner decisions, below). No human label exists yet. Human review
  alone cannot open the acceptance gate, because the documented procedure does not provide two of the things it
  requires (D51):
  * an `eligible` provenance record: no command sets it, and every record is
    `pending_review`;
  * initial-only and full-session contracts without unresolved or unreviewed inferred
    requirements: the gate checks every contract a task lists, these contracts hold
    unresolved requirements by design, and the blinded review packet covers only the
    reference contract.

  `tracecontract accept-task tasks/<id> --dry-run` lists every reason.
* **Whether the CS-02 behaviours of CMA-v2 are requirements** (D85). The audit's plan leaves to the owner whether the
  behaviours on which only the session agent's own tests reject valid CS-02 attempts are requirements of the task: a
  storage sees the writes of another storage opened on the same file; writing after a change of directory still writes
  the original file; writing through a symbolic link keeps the link. If they are, the label rule is blind on 11 valid
  attempts; if not, those tests over-specify there. The build session did not decide it under D84: it turns on what the
  task's user wanted, and the records bear on that without settling it: the user says that their app keeps a single
  TinyDB instance open for its whole lifetime and reads through it, the reference contract adds that a database opened
  on the file afterwards sees the writes, and the shared-file test keeps a second storage open on the same file (plan
  §11, threat 4). It stays open.
* **Natural data (SWE-chat).** The dataset's Hugging Face terms must be accepted by
  the owner, and no gated file has been downloaded. The
  two ungated, openly licensed sources need neither and were taken up for screening:
  all 30 Trace Commons sessions were rejected, and AIDev v5 pull-request review threads
  gave six families, built and graded in `natural-pr-v1` as exploratory case studies (D75 to D78); the extension's
  S10 is to be redone, for `natural-pr-v2`. Pull-request review comments do not count as
  user corrections for the claim (D47; D84).
* **Harbor `no-network` on the build host.** Harbor rejected `no-network` on the study's build host
  (the rejection was observed; its cause was not probed). Exported tasks declare
  `no-network`, and a `local-validation` variant is used only for oracle/no-op
  checks.

## Owner decisions (D84)

* **Settled** on 2026-11-25, on the owner's instruction to settle them (D84), none by a review of the work:
  * the claim is the paper's present statement (D34, D80); the gate's rules stand and it keeps checking the condition
    contracts (DOCU-23, D51);
  * provenance reviews go in a sidecar beside `provenance.json`, which D47 froze; `merge-reviews` may write into the
    frozen candidate, contract and stratum files, and the decision-log entry of a merge gives the new hashes;
  * the author line is Raj Kashikar, Cornell University, and Section 9 states the AI use; the licences are MIT for
    code and CC BY 4.0 for data, documentation and text; the venue is arXiv, cs.SE;
  * no model is named, with the transcripts' `model` field and the commit trailers kept; D79's defaults and the
    pending builder decisions are adopted as recorded; pull-request review comments are not counted as user
    corrections for the claim; the download records' URLs, the scan's present scope and the third-party data outside
    the repository are kept;
  * no spending, and the downstream plan is not run; submission stays the owner's act;
  * the branch's git history is not rewritten (D84): it is the study's provenance (the frozen-input check against
    `c5ede4c`, `--design`, the records' commit hashes). Earlier commits, already pushed and public, still contain
    material that has since been removed from the working tree (`docs/internal_review.md`, P1, P7, P9; D44 to D46):
    earlier versions of the research notes, of the exported prompts and of one line of the ethics section, redaction
    rules and hashes that are now withheld, and the build session's id, mostly in scratchpad paths. A rewrite needs a
    force-push and cannot recall copies already fetched. No history has been rewritten.
  * the co-author and `Claude-Session` lines that end every commit message stay (D84).
* **Open**, because it needs people or money: human labels, the provenance reviews, human coding of the S9 screening,
  the author's own review before upload, any spending (a second model family, `natural-pr-v2`, the downstream plan),
  SWE-chat's terms, and any upload or submission.

## Not run

* Any human label, and so any agreement between human annotators.
* Any second model family, for the agents, the generators or the labelers.
* Any downstream training experiment (no GPU and no approved spending). A plan for one, not run and not adopted, is
  in `experiments/downstream_plan_v0.1-draft.md`, with its tested data step (`scripts/build_training_selection.py`;
  D82).
* The extension's S10 replay, its families and their run, `natural-pr-v2` (protocol §20).

The fresh-agent attempts and the independent labeler, listed here before, have run: `fresh-v1` (D61, D62) and the
labelers of protocol §15.5 (D55, D58). So have natural-data tasks: the six families of `natural-pr-v1` (D75 to D78).
