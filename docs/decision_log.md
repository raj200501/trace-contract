# Decision log

Significant scientific and engineering decisions, in order. Each entry states the
decision, the evidence, and what would change it. Times are UTC.

## 2026-11-13

### D1. Working name, question, and scope kept for now
TraceContract; research question and hypothesis as in the project brief. The
literature review (docs/research_brief.md) may narrow the claim; see later entries.

### D2. Execution environment and sandboxing
* Cloud container: 4 CPUs, 15 GiB RAM, ~31 GB free disk, **no GPU**. Docker 29.9.2 was
  started inside the container (`dockerd`), image pulls work, `--network none` works.
* LaTeX (TeX Live 2023, latexmk, biber) installed from Ubuntu packages.
* No model-API key is configured for paid use; additional external API/cloud/GPU
  spending is **zero** (default in the brief). Model-generated artifacts are produced
  through this Claude Code session's own subagents and recorded with prompts and
  outputs.
* Untrusted repository code is never executed on the host. Running a third-party
  test suite directly on the host was blocked by the session's safety classifier,
  which matches the brief's rule. All repository code (including code run by the
  controlled-session agent) runs in Docker with `--network none`, all capabilities
  dropped, `no-new-privileges`, read-only mounts and resource limits.
* Docker images are built **offline** (`docker build --network none`) from a
  host-downloaded, fully pinned wheelhouse (wheels only, `--no-deps`, transitive
  closure pinned). Reason: the egress proxy re-terminates TLS and the proxy CA must
  not be baked into task images; the wheelhouse is also more reproducible.

### D3. Grading isolation design (process separation)
Hidden tests run in a trusted grader process (root, inside the container) and reach
candidate code only through child processes running as an unprivileged UID
(`tc_sandbox.run_python` / `run_cmd`). The sandbox UID cannot read `/grader`
(hidden tests) or write `/results`. Each child result carries an HMAC over a
per-call key sent through an inherited pipe; generic output tampering is detected.
The host recomputes the outcome from `results.json` and a per-run nonce; missing,
stale, or unparseable results are `verifier_error`, never `pass`.
Residual risk (documented): code inside a child controls that child's reported
values; a targeted attack on the wrapper could forge a single call's result, so
tests must assert on concrete returned values. Repository-native test suites
(baseline B1) necessarily import candidate code and are marked `in_process`.

### D4. Data populations and source plan
* **Natural**: SWE-chat (`SALT-NLP/SWE-chat`, ODC-BY, gated auto-approval with
  username/email sharing). The repository owner approved use and a read-only HF
  token was saved to the session environment, but the dataset terms have **not yet
  been accepted** and the token check (`/api/whoami-v2`) currently returns 401.
  The natural-data path is therefore blocked; ingestion code is written and tested
  on fixtures only.
* **Controlled**: real agent runs (a Claude Code general-purpose subagent) on
  pinned, permissively licensed public repositories, with user turns written by the
  study before the run (scripted users). These are labelled `controlled` and are
  never described as natural or production traffic. Scripted user feedback is
  synthetic.
* **Fixture**: hand-written synthetic unit-test fixtures.

### D5. Controlled-session protocol (CS-v1)
* Each scenario (initial request U1, correction U2, a fixed neutral reply for
  clarification questions, and the study's *intended requirements*) is written and
  hashed **before** the agent run. The scenario text is kept outside the repository
  until the session ends so the agent cannot read it; only the hash is logged.
* Intended requirements written before the run are the independent ground truth for
  the reference contract (subject to human review); the proposed method never sees
  them.
* After the run, the transcript is audited for file access outside the workspace;
  contaminated sessions are rejected and recorded in the rejection ledger.
* Workspace: `git archive` export of the pinned commit (no history), a fresh git repo
  with a single base commit, and sandbox wrapper scripts for running tests/Python.

Registrations:

| Scenario | Registered (UTC) | sha256 | Note |
| --- | --- | --- | --- |
| CS-01 | 2026-11-13T01:41:56Z | ac516594161a52977171f8c6a98a75eb4b131d825385dfc9b43d24e60ce05837 | first registration |
| CS-01 | 2026-11-13T01:43:43Z | 8bc295e09192a223c640b8d55fb799661a865bee773de5dac8abfb2249ed42ad | supersedes the above before the run: U1 tooling sentence now points at sandbox wrapper scripts instead of a virtualenv (host execution blocked) |
| CS-02 | 2026-11-13T01:51:38Z | f8a0dfaddb2f5ef0a8b1a447174cb76037f9658dbf65c9c8a8de3c50f8ceeb88 | TinyDB JSONStorage atomic writes |
| CS-03 | 2026-11-13T01:51:38Z | 656b29202874bcde581cc0b5d47e49ac3108564fcf0d9ebcef8aaea2679fea0a | inflection titleize acronyms |
| CS-04 | 2026-11-13T01:51:38Z | fa160de3c75774a2f4dbbc7f70b7bf1a92674a6e106e3253f46a3720e471f2d6 | more-itertools consecutive_groups step |

State captures: CS-01 `after_U1` captured 2026-11-13T01:52:24Z (manifest
aa4a68abafc9f49a317689fbe6442d9ce040a39a27f65fc9647889a6bb8d3424) before U2 was sent.

### D6. CS-01 initial-state approximation
humanize generates `src/humanize/_version.py` at build time (hatch-vcs). The build
backend is not run on the host; a fixed `_version.py` is added to the workspace and
recorded as a snapshot approximation (`fidelity = approximate`). The file is
gitignored upstream, so it does not appear in candidate diffs.

### D7. Isolation fix found by the probe suite (`--init`)
The probe `test_daemon_leftovers_are_reaped` found 64 sandbox-UID processes alive
after a fork-bomb probe. The reaper's SIGKILLs worked, but orphaned children were
re-parented to PID 1 (the grader), which does not reap them, so they remained as
zombies counted against the sandbox user's process limit. Grading containers now
run with `docker run --init`; the probe passes. This only affected later calls of
the same (adversarial) candidate's grading run, never another candidate.

### D8. Controlled-session environment specifics
* CS-02 (TinyDB): upstream `pytest.ini` adds coverage options; the sandbox wrapper
  passes `-o addopts=` so pytest-cov is not needed (coverage would try to write to
  the read-only mount).
* Baselines inside the sandbox at the pinned commits: CS-01 741 passed
  (filesize, number, lists, time, doctests in src; i18n tests need compiled .mo
  files and benchmark tests need pytest-codspeed, both excluded); CS-02 227 passed,
  1 skipped; CS-03 467 passed; CS-04 771 passed (plus subtests).

### D9. Transcript sanitisation before publication
Subagent transcripts carry harness internals (request ids, classifier context,
attachments, internal session/agent ids, working directories). Before a transcript
is committed it is minimised by `ingest.claude_code.sanitize_transcript`: only
user/assistant messages (text, tool calls, tool results), timestamps, entry ids,
model name and token usage are kept, and entries are relabelled with a study
session id (e.g. `CS-01-session`). Hashes of the original and the sanitised file
are recorded; all downstream processing uses the sanitised file so that
provenance is reproducible from the repository.

### D10. Delivery of scripted corrections (limitation)
Scripted turn U2 is delivered to the running agent through the subagent messaging
channel, which wraps it as "The coordinator sent a message while you were working:
... Address this before completing your current task." The wrapper is harness
framing, not user text; the parser classifies any user-role entry containing a
registered scripted turn as a scripted user prompt (`scripted_turns`), and evidence
spans point into the delivered text. The framing is a real deviation from a natural
session (the agent may perceive a coordinator rather than an end user) and is
reported as a limitation of the controlled population.

### D11. Reference contracts for controlled tasks
Reference contracts are operationalised from the pre-registered intended
requirements by adding exact evidence quotes from the registered turns
(`data/controlled/reference/<id>.json`, validated by the same machinery as model
proposals). For CS-01 this operationalisation was written after the U1 output was
seen; the statements follow the registration, with one wording change for internal
consistency: "keep meaningful decimals" is phrased so that it holds both with and
without the opt-in flag. CS-02..CS-04 were operationalised before their sessions
produced output. Each reference requirement carries a model review only; the task
acceptance gate keeps every task `pending_review` until a human reviews it.

### D12. Ground truth sealed during generation
While verifiers, attacks and alternatives are generated, the reference contract,
scenario file and reference proposals of the task are moved out of the repository
(to the session scratchpad), so generation agents cannot read them. They are
restored after verifiers are frozen. Generation-agent transcripts are additionally
audited for file access outside their permitted inputs.

### D13. Baseline B1 (repository tests) definition
B1 = the repository's test files as they exist in the reference (final) state,
overlaid on the candidate (candidate edits to protected test paths are discarded),
restricted to the tests that pass on the reference itself (PASS-on-reference
selection). Doctests embedded in candidate source files are excluded (they are
candidate-authored). B1 runs `in_process` (the candidate is imported by pytest).
CS-01: 737 checks; reference passes, pre-correction state fails 49, no-op fails 11.

### D14. Generation conditions and leakage controls
* Plain conditions (C1 initial_plain, C3 full_plain, B2 llm_freeform): single-pass
  test generation. Generators may read the base repository and the reference
  diff and may query BASE behaviour in the sandbox, but may not execute their tests
  against any candidate.
* Audited conditions (C2, C4) start from the corresponding plain tests and apply
  audit:v1 with development candidates only (reference, no-op, 4 development
  attacks and 1 development valid alternative per contract variant), with at most
  3 revision rounds.
* All conditions use the same generator (Claude, via Claude Code workflow
  subagents) and the same prompt template; only the contract input differs.
* Evaluation candidates (independent valid alternatives, constructed near misses)
  are generated only after all verifiers of the task are frozen, in workspaces that
  contain no verifier files.

### D15. Protocol v0.1 timestamped before any evaluation run
`experiments/protocol.md` v0.1 (pilot, exploratory) written and hashed at 2026-11-13T02:08:30Z,
sha256 `a7cd8be82373fe22a619ac4e6759172499fd340160e3cc89403db78ba175d379`. No evaluation run had been executed at that time (only the
B1 construction run on the CS-01 reference, the no-op and the pre-correction
candidate used as smoke checks of the repo-tests mode). Not a formal preregistration.

### D16. Exported contracts carry the introducing user turn
`export-gen-workspace` includes `introduced_in_user_turn` for each scored
requirement (part of the structured contract: time introduced). The change was
made before any generator of CS-01 or CS-04 had exported a contract, so all
conditions of all tasks use the same format. Initial-only contracts contain only
turn-1 requirements by construction; B2 receives no contract.

### D17. Contract-proposal tooling fix (`id` alias) and CS-01 generation restart
The `contract:v1` prompt asks for "an id (R1, R2, ...)" without naming the JSON
key. The CS-01 full-session proposer wrote `id` instead of `req_id`; the tooling
defaulted every id to `?`, and `make-contract` crashed on duplicate ids (three
attempts by the agent). Fix: `requirements_from_proposals` accepts `id` /
`requirement_id` as aliases and rejects missing or duplicate ids as explicit
proposal rejections. The prompt was **not** changed, so all tasks use the same
prompt text. The CS-01 full-session contract was then built from the proposer's
own recorded `proposals.json` (unchanged) with the fixed tooling: 9 requirements,
0 rejected. The CS-01 generation workflow, which had started its test generators
against the missing contract, was stopped and resumed from its run id (contract
steps cached, generation steps re-run live). CS-04's proposer ran after the fix.

### D18. B1 on the natural pre-correction candidates
* CS-03: the pre-correction state passes all 466 B1 checks; the agent had already
  kept all-uppercase input unchanged in its first turn, so the correction mostly
  restated behaviour the agent had chosen. Whether this candidate is valid is
  decided by the labels, not by its origin.
* CS-04: the pre-correction state fails 1 of 616 B1 checks (the agent's own
  step=0 test written after the correction).

### D19. Automated-pilot label proposal rule (pre-specified before any evaluation run)
Evaluation-candidate labels for the automated pilot are proposed by
`scripts/propose_labels.py` from three sources: (1) an independent
`reference_check` verifier written from the reference contract by a separate agent
and validated only on the reference solution and the no-op; (2) the regression
norm, i.e. base-commit repository tests that pass on the reference but fail on the
candidate; (3) the construction intent recorded by the candidate's generator.
Agreement yields `valid`/`invalid`; any disagreement or missing decision yields
`ambiguous` (excluded from FA/FR, queued for human review). Natural candidates have
no construction label and are labelled from (1)+(2). Labels are appended with
`labeler_kind = model` and never override human labels. The reference-check
verifier is not one of the evaluated conditions. Known circularity: the
regression norm uses base tests that also appear in B1, which can favour B1 on
regression-only negatives; negatives are therefore reported by type.

### D20. Harbor export validated on a synthetic fixture
`harbor_export.export_task` was validated with Harbor 0.25.0 on a synthetic fixture
task (population `fixture`; not research evidence): `harbor lint` rc=0; `harbor
trial start -a oracle` with `CANDIDATE=reference` → reward {reward: 1.0, R1: 1.0};
with a wrong candidate → 0.0; `-a nop` → 0.0. In every run the candidate's edit to
a protected test file was discarded before grading (`tc_detail.json`). The runs used
the `local-validation` network variant (public network) because this host cannot
run Harbor's `no-network` mode; the fixture candidates were trusted code. (A first
no-op attempt failed with an environment error because the trial name produced an
invalid Docker tag; Harbor recorded it as an exception, not as a reward.)

### D21. E-mail redaction in published transcripts; local paths removed from notes
Sanitised controlled transcripts contained the public e-mail addresses of upstream
project authors (tool results showing repository metadata). Sanitisation now
redacts e-mail addresses in all message content (`[EMAIL REDACTED]`; CS-01: 2,
CS-03: 1, CS-04: 1). Line structure is unchanged, so event ids and evidence spans
are unaffected; provenance records carry the new transcript hashes and
`redaction_status = redacted_by_us`. Generation agents that rendered sessions before
this change saw the unredacted e-mails in tool results; this does not affect any
requirement. Absolute session-local paths in research notes were replaced with
`<scratchpad>` / `<session-dir>`.

### D22. Protocol v0.2 (before any evaluation run)
Amended at 2026-11-13T02:29:52Z after the verifier-fidelity literature review (Youden's J,
task-level accepted negatives, origin stratification, label rule D19, generator
diversity limitation). sha256 `b507dc232be96880cf08501fc5079fbc30918cf0713c0006b7bf44e52f7360ba`. No evaluation run had been executed.

### D23. CS-02 capture-race check; state captures visible to the agent (protocol note)
* For CS-02 the `after_U1` capture and the U2 delivery were issued in the same
  tool batch. The transcript shows U2 delivered at 02:18:44.086Z, the capture
  completed within the same second, and the agent's first tool call after U2 at
  02:24:23Z (first edit 02:24:32Z), so the captured state precedes any U2 change.
* The CS-02 agent noticed the `states/` capture folder inside its workspace root
  (`/home/user/cs_workspaces/CS-02/states`). It contains only the agent's own
  earlier work, not study material, so the session is not contaminated; but for any
  future controlled session, captures are stored outside the agent's workspace root.
* B1 (CS-02): 239 checks; pre-correction fails 3, no-op fails 5.

### D24. Workflow subagents refused deterministic steps; audits re-run by the trusted host
Several low-effort workflow subagents (audit runners, the freeze step, and one
attack generator) refused to run, reading the owner's message about not accepting
dataset terms as a request to pause. Some revision agents then rewrote C2 tests from
scratch based on the refusal text, so those C2 tests no longer derived from C1.
Remedy: the generation workflows for CS-04 were stopped; for every task the audited
verifiers are reset to exact copies of their plain tests (C2 := C1, C4 := C3) and
audit:v1 is executed directly by the host CLI (deterministic; no agent), with
revision agents (normal effort, accurate context about the owner's instructions)
used only when an audit reports findings. Freezing is also done by the host CLI.
Missing development attacks (CS-01 initial-only) are regenerated with the same
prompt template plus that context note.
* CS-04: C2 and C4 audits pass with zero revisions (C2 ≡ C1, C4 ≡ C3); all six
  verifiers frozen.
* CS-01: C4 audit passes with zero revisions (C4 ≡ C3); C2 pending regenerated attacks.

### D25. Contribution narrowed after the novelty search (scope decision)
Evidence (research notes `newest_closest.md`, `swechat.md`, `corrections.md`,
`verifier_fidelity.md`): SessionFarmer/CropChat (arXiv 2611.02440, v1 2026-11-02)
already reconstructs correction-aware executable tasks from SWE-chat with
event-cited requirements, compares first-message vs full-episode statements by
coverage, refines tests against mutants and reports FP/FN against LLM-assigned
patch labels; SWE-Together, PersonaCodeBench, AfterVibe and FeatureLoop cover
other parts; VerifierBench scores generated verifiers on held-out pools of valid
and invalid variants. Task reconstruction, correction-aware statements, mutant
refinement and held-out verifier scoring are therefore **not** claimed as new.
Remaining claim (to be stated in the paper and brief): a pre-specified,
verifier-level counterfactual measurement of correction-attributable false
acceptance and false rejection: verifiers produced by one frozen procedure from
initial-only vs correction-aware contracts, with and without a predefined audit,
plus repository tests and a full-session LLM baseline, all scored on one frozen,
held-out candidate pool whose anchor negatives are the agent's own pre-correction
states, with independent valid alternatives and near misses, against independent
human labels (and the discrepancy between model-proposed and human labels
reported). Until human labels and natural sessions exist, the repository supports
only an infrastructure-and-design contribution plus a controlled automated pilot.

### D26. Sealed material moved out of the scratchpad; contamination scan of all generation transcripts
Subagents are told the session scratchpad path, so sealed ground truth stored there
(D12) was reachable by any agent that listed the directory. All sealed material
(reference contracts, scenarios, reference proposals of unfrozen tasks) was moved
to a hidden, mode-0700 directory that no agent prompt names (`/home/user/.tc_sealed`).
A scan of all 78 agent transcripts available at that point (workflow and standalone
subagents) for reads of sealed/scenario/reference-contract locations found exactly
one access: the CS-04 requirement-mapping agent reading `contracts/reference.json`,
which is its task. Evaluation-side generators are additionally audited per agent
(`scripts/audit_eval_generators.py`); CS-04-eval-alt-1: 0 forbidden reads.

### D27. Audit outcomes that cannot be repaired faithfully; reference-check writers listing directories
* CS-01 C2 (`initial_audited`): audit:v1 reports `reference_not_passing` (the final
  solution keeps the default output, which the initial-only contract requires to
  change). The revision agent kept the tests faithful to the initial-only contract
  (adding only near-tie checks for an initial requirement) and reported that no
  contract-faithful suite can make the reference pass. Recorded as audit
  `passed = false` after 1 revision and frozen ("at most 3 revisions"; further
  rounds cannot change the outcome). Interpretation: the predefined audit
  *detects* the contract-reference inconsistency caused by the lost correction but
  does not *repair* the verifier when the reviser stays faithful to the contract.
  The reviser suggested using a contract-conforming development alternative as the
  positive control for initial-only contracts; audit:v1 is not changed mid-study,
  and the suggestion is recorded for a future protocol version.
* CS-03 audits: C2 and C4 each passed after one revision that closed a real gap
  (an attack slipping past). CS-04: both audits passed with zero revisions.
* The CS-03 and CS-04 reference-check writers each ran one `ls` on the task's
  `verifiers/` directory (names only; no other verifier's tests were read).
  Assessed as benign; recorded in `tasks/<id>/labels/generator_audit.json`.

### D28. Repository-test hangs are recorded as task failures in run pilot-v0.2 (known limitation)
In run `pilot-v0.2`, B1 (`repo_tests`) on CS-04-eval-alt-1 ran pytest at full CPU
for over 7 minutes (other candidates: ~20 s), i.e. one of the reference state's
repository tests appears to loop or run pathologically on this candidate. The
in-container pytest call has a 600 s limit; on expiry no JUnit report exists, and
the current aggregator records `task_failure` ("repository tests failed to
collect") rather than `timeout`. Both are non-pass outcomes, so the primary FA/FR
analysis is unaffected; the infrastructure breakdown is. The aggregator is not
changed during the run (so every task in the run uses one code revision); the
mapping of repo-test timeouts to `timeout` is scheduled for the next harness
version, and the affected results are identified from their diagnostics.

### D29. Harness 0.2.0: per-container sandbox UID; repo-test timeouts recorded as `timeout`
**Finding (2026-11-13).** Diagnosing D28 showed that the B1 stall on CS-04-eval-alt-1
was not caused by the candidate. Re-running that pair with the real grader gave two
failures, `TestSynchronized::test_concurrent_calls` and
`TestConcurrentTee::test_concurrent_consumers`, both `RuntimeError: can't start new
thread`. A second re-run aborted with a pytest INTERNALERROR (MemoryError). Outside
the grader, the same reference-state suite passes 777/777 in 37 s.

**Cause.** Every grading container ran candidate code as the same fixed UID (1001).
The sandbox sets `RLIMIT_NPROC` = 64, and the kernel counts that limit per UID across
the whole host, not per container. Any other process of UID 1001 therefore consumes
the grader's thread and process budget, including concurrent grading runs and the
interactive sandbox wrappers. Isolated probe: a container started 30/30 threads alone
but 2/30 while another container held 60 threads as UID 1001. Outcomes could thus
depend on unrelated concurrent load. A candidate could also starve concurrently
graded candidates, which is an availability gap in the isolation boundary.

**Fix (harness `tc-harness/0.2.0`).**
* Each grading container gets its own sandbox UID from 20000–59999.
  * The UID is held through an exclusive lock file while the container runs.
  * It is never a UID that a visible process already uses.
  * It has no passwd entry, so the sandbox environment sets `HOME`, `USER` and `LOGNAME`.
* In repository-test mode, a pytest run that exceeds its time limit is now recorded as
  `timeout` (the D28 limitation).
* Two regression tests were added to `tests/test_sandbox_isolation.py`:
  * the graded candidate starts at least 10 threads while another container holds 60
    threads as UID 1001;
  * concurrent UID allocations are distinct and skip UIDs in use.

  All 53 tests pass.

**Known limit (unchanged).** `RLIMIT_AS` = 1.5 GiB counts reserved address space.
glibc reserves a malloc arena per thread, so candidate code can start about 21
threads under the grader (measured). None of the pilot tasks needs more. It is
documented rather than changed, because it was not a cause of any observed error.

**Consequence (protocol §8).** This is a harness bug found after the pilot evaluation
started. The harness version is bumped and every condition of every task is re-run in
a new run, `pilot-v0.2-h2`.
* Run `pilot-v0.2` (harness 0.1.0; CS-03 and CS-04 complete) is kept unchanged as a
  superseded run. Its pair-by-pair agreement with the re-run is reported as a harness
  reliability measurement.
* Label proposals (D19) use the grader, so they are re-run under 0.2.0.
* audit:v1 records produced under 0.1.0 remain as recorded. They chose verifier
  revisions before freezing, and the frozen verifiers are unchanged.
* Remaining audits (CS-02 C4) run under 0.2.0.

### D30. Second resource-limit finding: address-space cap plus glibc arenas (open; fix before any further run)
Re-running the matrix under harness 0.2.0 (run `pilot-v0.2-h2`) showed the B1 run on
CS-04-eval-nm-1 stalling again. That run had passed in about 20 s under 0.1.0.

**Observed state of the stalled pytest process**
* single-threaded, sleeping in `futex_do_wait`;
* VmSize 1.4 GB, against the sandbox's `RLIMIT_AS` of 1.5 GiB;
* RSS only 65 MB.

**Likely mechanism (not yet proven by a dedicated probe)**
1. glibc creates a 64 MiB malloc arena for each thread that meets contention, up to
   8 × online CPUs, and never unmaps it.
2. Over a long multi-threaded test session, these reservations fill the address-space
   cap.
3. A later thread fails to start, and a test waits forever for it.

Arena creation depends on thread timing, so the failure is nondeterministic and
unrelated to the candidate. This is consistent with the about-21-thread capacity
measured in D29.

**Planned fix (harness 0.3.0)**
* Set `MALLOC_ARENA_MAX=2` in the sandbox environment, which bounds arena
  reservations.
* Add a Docker probe that churns threads and then starts many threads.
* Bump the version, then re-run every condition in a fresh run.

`pilot-v0.2-h2` was stopped after 4 pairs. It is kept as a superseded partial run.
Work paused at this point at the owner's request.

## 2026-11-18

### D30 (resolved 2026-11-18). Harness 0.3.0: bounded malloc arenas; per-UID process limit 256
**Mechanism confirmed.** A probe ran as candidate code under harness 0.2.0: 30
rounds of 32 allocating threads, then 60 waiting threads.
* Only 21 of 60 threads started, with VmSize 1,534 MiB, i.e. at the 1.5 GiB
  `RLIMIT_AS`. Each new thread costs a 64 MiB arena reservation plus an 8 MiB stack.
* With `MALLOC_ARENA_MAX=2` in the sandbox environment, all 60 started (VmSize
  567 MiB).

**Second limit.** The reference state's
`TestConcurrentTee::test_concurrent_consumers` (CS-04) starts 100 threads. The
sandbox UID's `RLIMIT_NPROC` of 64 then failed it on every candidate, including the
reference. Since D29 that UID is unique to one container. Fork-bomb containment
therefore rests on a per-container `RLIMIT_NPROC` of 256, below
`--pids-limit 512`, and the fork-bomb probe now asserts fewer than 256 forks.

**Harness `tc-harness/0.3.0`** = 0.2.0 + `MALLOC_ARENA_MAX=2` + `RLIMIT_NPROC` 256.
Regression probe `test_thread_capacity_after_churn` added. All 54 tests pass.
Previously stalling B1 pairs (CS-04 nm-1 and alt-1, two runs each) now complete in
about 40 s with no stall.

### D31. CS-04 B1 rebuilt as version 2 (selection was truncated by the harness bug)
Re-running B1's PASS-on-reference selection under 0.3.0
(`scripts/reselect_repo_tests.py`):
* CS-01, CS-02 and CS-03 keep identical selections (737, 239 and 466 checks).
* CS-04's frozen selection had 616 checks, from a reference run that aborted at the
  thread-heavy tests under harness 0.1.0. It included a spurious empty check id and
  missed 162 tests. Under 0.3.0, all 777 tests pass on the reference.

B1 for CS-04 is therefore version 2: same overlay (content hash unchanged), 777
checks, frozen. The previous selection is kept as `selection_v1.json`. The rebuild
is mechanical: the same overlay graded on the same reference candidate, with no
exposure to held-out candidates. Results from `pilot-v0.2` that used B1 v1 remain
superseded.

### D32. Protocol v0.3 timestamped before the final pilot run
`experiments/protocol.md` v0.3 written and hashed at 2026-11-18T08:42:06Z,
sha256 `348e0607c09e14c17360bcfdc113a0bb95aa42d0c1d239c70fcb8087d2e9d068`. At that time no evaluation run under harness 0.3.0 had been made.
The superseded runs `pilot-v0.2` (complete for CS-03/CS-04) and `pilot-v0.2-h2`
(4 pairs) existed and had been viewed. The exploratory construction-label analysis
(§11) was added after viewing them and is labeled exploratory.

### D33. Remaining held-out material, independent construction checks, second mappers (2026-11-18)
* **Generation.** Generated after every verifier of the task was frozen and run as
  workflow agents, under the same prompt templates as for CS-03/CS-04:
  * CS-01: five near misses (two earlier attempts were stopped; D30 note);
  * CS-02: two valid alternatives, five near misses and independent reference
    checks.

  Generator transcripts were audited with `scripts/audit_eval_generators.py`: CS-01
  `eval-nm`, CS-02 `eval-alt-1`, `eval-alt-2` and `eval-nm` all had 0 forbidden reads.
* **Construction checks (protocol v0.3 §11; advisory).** A second agent checked every
  held-out candidate of all four tasks in the sandbox against the reference:
  * 2 valid alternatives and 5 near misses per task;
  * the pre-correction states.

  The verdicts are in `tasks/*/labels/construction_checks.json`. They never change a
  label. Disagreements with D19 are queued for human review
  (`tasks/*/labels/review_queue.json`, which contains no verifier outcome). Notable
  disagreements:
  * CS-03 alternative 1 and the CS-03 pre-correction state diverge from the
    reference only on exotic Unicode input (modifier apostrophes, Turkish dotted İ),
    and are identical on all ASCII probes;
  * CS-02 alternative 2 fails read-after-write only when re-opening the file fails
    after the replace (read-only file or injected EMFILE);
  * the checker judges the CS-02 pre-correction state valid.
* **Second mapper.** An independent second model mapper, with the same instructions
  as mapper 1, mapped all four tasks. Agreement with mapper 1: κ = 1.0 on seven of
  the eight contract variants and 0.92 on CS-02 full-session. Both mappers are the
  same model, so this is not human agreement.
* **Asymmetry (deviation).** CS-02's reference checks, written last, also went through
  an independent review-and-fix loop before freezing: at most 2 fix rounds, validated
  only on the reference and the no-op. The reference checks of CS-01, CS-03 and
  CS-04 had been frozen and used for label proposals before this loop existed. They
  are not re-reviewed post hoc, because changing them after their labels were seen
  would contaminate the labels.

### D34. Contribution claim narrowed to a conjunction after adversarial verification (pending owner confirmation)
The brief-verification workflow (2026-11-13 close reading; 2026-11-18 fresh search,
citation check, fact check and revision; `docs/research/review_*.md`) found partial
precedents for every component of D25:
* SessionFarmer (Table 3) already scores initial and refined suites on one held-out
  rollout pool. It reports false-positive and false-negative rates against LLM
  labels.
* traj2envs and ARE-bench use the agent's earlier states, but only as
  construction-time material.
* Human-labelled grader errors exist for LLM judges.

The claim is therefore limited to the conjunction of:
1. verifiers generated by one frozen procedure from initial-request-only versus
   correction-aware contracts;
2. one frozen held-out pool anchored on the session's own user-rejected
   pre-correction states, with independent alternatives and near misses;
3. independent human labels.

The with/without-audit comparison, correction-aware statements, held-out verifier
scoring and two-sided metrics are cited as prior work. Because element 3 does not
exist yet, the current pilot can make descriptive statements only. D25 is not
edited, since the log is append-only. The narrowed wording is used in the
manuscript (`paper/sections/related.tex`, introduction) and awaits the owner's
confirmation (brief §8 item 4).

### D35. Harbor export uses a per-run sandbox UID; re-validated under harness 0.3.0
The Harbor grade script (`harbor_export.GRADE_PY`) ran candidate code as the fixed
UID 1001. That is the D29 coupling, in case Harbor runs trials concurrently on one
host. It now draws a UID from 20000–59999 for each run. Inside a container a
host-wide check is not possible; a random UID from a large range makes a collision
unlikely.

Re-validated with Harbor 0.25.0 on the synthetic fixture task (population
`fixture`, not evidence), re-exported with harness 0.3.0:
* `harbor lint` rc=0;
* oracle with `CANDIDATE=reference`: reward 1.0;
* oracle with the wrong candidate: 0.0;
* `nop`: 0.0.

As before, the trials used the `local-validation` network variant (D20).

### D36. Harness 0.3.1: candidate code cannot replace the wrapper's own modules (internal review SEC-1/SEC-2)
The adversarial internal review (2026-11-18, security lens) showed a forging channel in
the process-separated grader. Docker proof: a wrong candidate received reward 1.0.
* **Shadowing.** Sandbox children started with the candidate directory on `sys.path`
  ahead of the standard library. A candidate `json.py` therefore replaced the
  serialiser of the trusted wrapper, which then signed the forged payload with the
  real per-call key.
* **Runtime hooks.** A `sitecustomize.py` written to `/work` at runtime ran in every
  later call. The patch filter is static and cannot stop runtime writes.
* **Script directory.** A shadow in `/tmp` was exposed through the wrapper script's
  directory.

**Fix (`tc-harness/0.3.1`).**
1. Children start with `-s -S -P`.
2. The wrapper removes the candidate directories from `sys.path`, runs `site.main()`
   and imports `os`, `json`, `hmac`, `hashlib` and `traceback`.
3. Only then does it put the candidate directories back, for the snippet.

Two Docker regression probes were added (a forging `json.py` shadow; startup hooks
planted in `/work`, `/tmp` and the user site). Both fail under 0.3.0 and pass under
0.3.1.

**Scope.** The honest-candidate pilot results are not affected: the wrapper's
behaviour for code that does not attack it is unchanged. Under §8 every condition is
still re-run under 0.3.1 (run `pilot-v0.3.1`). Within one call, candidate code still
controls what it reports, for example by detecting the grading environment. That
remains a documented limitation. B1 runs in-process and is not covered by this fix
(it is forgeable; D37).

### D37. Integrity disclosures and exploratory analyses from the internal review
**Integrity disclosures.** Verified against git history and the agent transcripts.
* **Duplicates of a dev attack.** Two CS-04 held-out candidates have the same graded
  patch as development attack `CS-04-dev-attack-full_session-a3`, which C4's audit
  used: `CS-04-pre-correction` (the anchor negative) and `CS-04-eval-nm-2`. CS-04's
  C4 audit made no revision (C4 = C3), so the verifier's tests did not change because
  of it. The pool still double-counts one behaviour, and the C4 audit was not blind to
  it.
* **B1 tests in near-miss workspaces.** Near-miss workspaces were exported with the
  full reference diff, which includes the reference state's test files. Those files
  are B1's tests, and the generators ran them before registering their near misses.
  B1's outcomes on near misses are therefore not blind to construction.
* **Reference-check timing.** The independent reference checks of CS-01 and CS-04
  were written while the held-out pool was being generated; their writers had no
  access to it (audited). CS-02's were written after the pool existed. The evaluated
  verifiers (C1–C4, B1 v1, B2) were all frozen before any generated held-out
  candidate existed. B1 v2 for CS-04 is the exception (D31).
* **Near-miss prompt change.** The near-miss prompt used for CS-01 and CS-02 added the
  repository-test command and "finish one near miss before the next", relative to
  CS-03 and CS-04 (`experiments/prompts/`).
* **Audit limits.** Generator audits inspect tool *inputs* only. Some tool outputs,
  such as a `git status` listing, showed held-out file names to fix agents. Agents
  also shared a scratch directory.
* **Content hash.** The verifier content hash covered test files only. Specs now also
  record `checks_sha256` (backfilled for all 28 frozen specs; D36 commit) and
  `frozen_at` for new freezes.

**Exploratory analyses added after the review (not pre-specified; never primary):**
* near-miss acceptance by D19 status;
* rates under the independent construction checks' labels;
* rates without the duplicated candidates;
* B1 restricted to checks that exist in the base commit's own tests
  (`scripts/b1_upstream_checks.py`). B1 includes 6–12 tests per task that the session
  agent added.
* exact (Clopper–Pearson, unclustered) intervals next to the cluster bootstrap, with
  degenerate bootstrap intervals flagged;
* macro rates in every output;
* per-metric denominators in the paired comparisons;
* "covered but contradicted" in contract coverage.

**Reliability comparison.** It now separates pairs whose verifier changed between
runs.

### D38. Transcript sanitiser v2
* **Diff decorators.** The e-mail pattern matched diff decorator lines (`+@pytest...`),
  corrupting two published diffs. It no longer does: a local part needs a letter or
  digit after leading diff markers.
* **Opaque fields.** Content-block `signature` and `caller` fields are dropped.
* **Harness messages.** These are marked `isMeta`. Their content is replaced, but the
  line is kept so event ids stay stable. The scripted user turn, delivered as a meta
  message, is kept.

All four transcripts were re-sanitised from the raw source with `sanitize:v2`:
* line counts and user turns are unchanged;
* `validate-task` passes;
* one real e-mail address per transcript is redacted.

The provenance records carry the new hashes; the previous ones are kept. The CS-02
record had wrongly said `not_needed_controlled` and lacked its sanitisation record;
both are fixed.

### D39. Re-run under harness 0.3.1 and protocol v0.4
Protocol v0.4 (§12) records the D36–D38 changes. It was written and hashed before
re-proposing labels and re-running the full matrix under 0.3.1 as `pilot-v0.3.1`.
`pilot-v0.3` (harness 0.3.0) is kept and compared pair by pair.

Protocol v0.4 written and hashed at 2026-11-18T11:58:51Z, sha256 `70ffee9a56b2f676df1d0a2606a824e345bec02f91ce3878a3ea7755c5d7adec`, before the 0.3.1 label re-proposal and run.

**Labels re-proposed under 0.3.1** (2026-11-18, 11:59–12:06 UTC, `scripts/propose_labels.py`, all four tasks). All 32
D19 proposals match the 0.3.0 proposals: same value, same violated requirements and same recorded
reference-check and regression outcomes. In the 36 label files (32 candidate records and 4
`proposed_labels.json`), only the timestamp line changed.

**Harbor export re-validated under 0.3.1** (2026-11-18). The export bundles the grading harness, so the
D35 validation (0.3.0) no longer covered it. `scripts/harbor_validate.sh` with Harbor 0.25.0 on the
synthetic fixture task (population `fixture`, not evidence; exported harness `tc-harness/0.3.1`):
`harbor lint` rc=0; oracle with `CANDIDATE=reference` 1.0; oracle with the wrong candidate 0.0; `nop` 0.0.

**Result of the re-run.** `pilot-v0.3.1` graded all 240 pairs under `tc-harness/0.3.1` in one invocation
(2026-11-18, 12:18:50–12:34:52 UTC) at revision `c830977`, with no infrastructure outcomes. It agrees with
`pilot-v0.3` (harness 0.3.0) on all 240 pairs, in reward and in exact outcome. Every number in the analysis
is identical; only metadata differs (harness version, input-file hashes). Compared with the superseded runs:
`pilot-v0.2` agrees on all 99 pairs whose verifier is unchanged and on 8 of the 9 changed CS-04 B1 pairs.
`pilot-v0.2-h2` has only 4 pairs, all graded with the earlier CS-04 B1 selection, and agrees on all 4.

### D40. Dispositions review, final claims audit, harness 0.3.2 and protocol v0.5
**Reviews (model agents, read-only; not human review).**
* **Dispositions review** (workflow `tracecontract-review-dispositions`, 12:19–13:46 UTC).
  For each of the 64 internal-review findings, one agent per lens group recorded how it
  had been resolved, and a second agent tried to show that disposition wrong. Result:
  23 fixed, 33 partly fixed, 5 disclosed, 3 fixed and disclosed. The checker corrected
  29 dispositions. The remaining items are addressed below, in D41 and D42, or listed
  as open in `docs/internal_review.md`.
* **Final claims audit** (workflow `tracecontract-final-audit`). Four lenses: numbers,
  procedure, consistency and reproducibility. Each finding was checked by a verifier
  agent, and a critic looked for gaps. Findings the verifiers confirmed are fixed in
  the same change as this entry.

**Harness 0.3.2 (`tc-harness/0.3.2`).** The D36 fix was incomplete: sandbox children
still started with the candidate directory on `PYTHONPATH`. The interpreter imports
the `encodings` package from `sys.path` while it starts, before the wrapper's first
line. A candidate `encodings` package could therefore run before the trusted imports
and redirect them. It could be shipped in the patch (`encodings/` is not a protected
path) or written to `/work` at runtime.

Docker proof under 0.3.1: a wrong candidate that ships `encodings/__init__.py`, which
puts a forging `json.py` on `sys.path`, received reward 1.0. A runtime-written
`/work/encodings` loaded at the start of the next call.

The fix: `run_python` children start without `PYTHONPATH`. The wrapper restores it in
`os.environ` and puts the candidate directories on `sys.path` after its trusted imports.

Equivalence check: under both candidate-path layouts used here (`/work` and
`/work/src:/work`), a snippet sees the same `sys.path`, `PYTHONPATH`, interpreter flags,
loaded modules and environment under 0.3.1 and 0.3.2. Both probes fail under 0.3.1 and
pass under 0.3.2 (`tests/test_sandbox_isolation.py`).

The repository-test baseline (B1) now keeps the pytest output tails in the host logs.
Before, its log files held only a separator. Within one call, code imported by the
snippet still controls what that call reports (the documented in-call limit), and B1
remains in-process and forgeable (D42).

**Third duplicate.** Held-out near miss `CS-01-eval-nm-5` differs from development
attack `CS-01-dev-attack-full_session-a3`, which C4's audit used, by one docstring
line. CS-01's C4 audit made no revision (C4 = C3), so the overlap did not change C4's
tests.

`scripts/find_duplicates.py` now records same-code duplicates (comments and docstrings
ignored; Python compared by syntax tree) in `tasks/*/labels/duplicates.json`. It finds
no others in the four tasks, and the preflight check fails if the record is out of date.

**Protocol v0.5** (§13) records these changes and corrections of wording. It was
written and hashed at 2026-11-18T14:12:50Z, sha256
`3fa9d843cf5d53013e17e8e66f457eb684c5da9127b687612dfbf0bc1ff02aa0`, before the 0.3.2
label re-proposal and run.

**Labels re-proposed under 0.3.2** (2026-11-18, 14:16–14:24 UTC, `scripts/propose_labels.py`,
all four tasks): all 32 D19 proposals are identical to the 0.3.1 proposals; in the 36 label
files only the timestamp line changed.

**Final run `pilot-v0.3.2`** (2026-11-18, 14:24:59–14:40:41 UTC, revision `0a94529`, one
invocation): 240 pairs under harness 0.3.2, no infrastructure outcomes. It agrees with
`pilot-v0.3.1` and `pilot-v0.3` on all 240 pairs, in reward and in exact outcome, so every
reported number is unchanged except the exploratory duplicates view (now three candidates).
Against `pilot-v0.2` the 99 pairs with an unchanged verifier agree, and 8 of the 9
changed-verifier pairs; the 4 `pilot-v0.2-h2` pairs all have a changed verifier.

**Harbor export re-validated under 0.3.2** (2026-11-18), from the tracked fixture snapshot:
`harbor lint` rc=0; oracle with `CANDIDATE=reference` 1.0; oracle with the wrong candidate 0.0;
`nop` 0.0. The outputs are recorded in `results/harbor_validation/tc-harness-0.3.2/`. The export
step also ran from a fresh clone. After the run, 70 tests pass (54 offline, 16 Docker).

**Older reports.** The HTML reports of `pilot-v0.3` and `pilot-v0.3.1` predate the output
changes above: they show no macro rates, exact intervals, degenerate marks, per-metric
denominators or "covered but contradicted". Protocol v0.4 §12 was met there only by
`analysis.md` and the paper tables. Recorded outputs are not edited; `results/runs/README.md`
marks the superseded runs.

### D41. Corrections to earlier entries (found by the reviews of D40)
The log is append-only, so earlier entries are corrected here. The one non-append
edit is the `## 2026-11-18` heading inserted before D30 (resolved). Entries from there
to D39 were written on 2026-11-18 but sat under the 2026-11-13 heading.
* **D5, D10, D11 ("registered", "pre-registered").** These mean hashed and logged
  locally before the session, not a formal preregistration (D15).
* **D11 ("exact evidence quotes").** One reference requirement, CS-04
  `R-default-unchanged`, is inferred and has no quote. The same holds for the
  frozen protocol text (§5).
* **D11, D12, D26 ("ground truth").** This means the sealed reference material
  (scenario, reference proposals, reference contract), the study's labeling standard.
  The study's AI agent wrote the scenarios and the reference operationalisations before
  each session. It is the same model as the session agent. So far only a model has
  reviewed them, and no human has written or reviewed them. The legacy proposer label
  `study-design:pre-registered` in `tasks/*/contracts/reference.json` has the same
  meaning. New builds write `study-design:hashed-scenario`.
* **D14, D37 (held-out separation).** Generators and reference-check writers ran as the
  same user (root) in the repository checkout. Frozen verifiers, the reference patch
  and registered candidates were therefore readable, and the near-miss workspaces also
  held B1's test files (D37). Separation rested on instructions and on the tool-input
  audit, which found no forbidden read. "Had no access" in D37 should read "no
  recorded read". The pre-correction state was captured during the session, before
  any verifier existed. B2's generator and the full-session contract proposer saw its
  edits, abbreviated, in the session text. CS-04's B1 was re-selected after its pool
  existed (D31).
* **D26.** Agents ran as uid 0, so the mode-0700 directory was no barrier. The
  2026-11-18 held-out prompts name it in their do-not-read list.
* **D21.** The counts were wrong (D38). CS-01 had one address plus one diff decorator
  that was wrongly redacted and restored in `sanitize:v2`. CS-02 had one address,
  which D21 did not list. CS-03 and CS-04 had one each.
* **D33.**
  * The 2026-11-18 held-out prompts were not "the same prompt templates as for
    CS-03/CS-04". The shared preamble gained a working-style line, "tool outputs" in
    the data-not-instructions line, a different owner-context note and a longer
    do-not-read list. The near-miss steps gained the repository-test command, a
    one-at-a-time instruction and a package-path hint. The alternative and
    reference-check steps changed too, the reference-check prompt most.
  * Stopped attempts: besides the two CS-01 near-miss attempts, four CS-02 agents
    (alternatives, near misses, reference checks, a mapper) were started on
    2026-11-13 and stopped at the D30 pause. They ran only inspection commands and
    registered nothing. These six transcripts were not audited. The prompt export
    marks them (`experiments/prompts/agent_prompts.jsonl`, field `note`).
  * CS-03 alternative 1 diverges from the reference on modifier apostrophes (U+02BB,
    U+02BC) and on 98 ASCII probes, all apostrophe-joined tokens. The CS-03
    pre-correction state diverges only on non-ASCII all-caps input (Turkish dotted İ,
    circled capitals) and matches on all 5,479 ASCII all-caps probes. D33 said both
    were identical on all ASCII probes.
  * Mapper 2 (all tasks) and mapper 1 for CS-02 got one extra sentence: they cannot
    run code, so a contradiction claim that depends on what the base code outputs must
    be flagged in the note, not asserted. It was added after the CS-01 mapper-1
    correction (D42). The agreement in D33 is therefore between slightly different
    instructions.
* **D37 (reference-check timing).**
  * CS-01 and CS-04: written while their pools were being generated.
  * CS-02: its writer wrote its test files at 08:48–08:52 UTC, before the first CS-02
    candidate was registered (08:53). The review-and-fix rounds ran 09:13–10:20, mostly
    after the pool was complete (09:18), and the checks were frozen at 10:21
    (`fe30c15`). D37 said "after the pool existed".
  * CS-03: frozen (`07bdd71`, 04:01) before its pool was registered (04:06–04:12).
* **D37 (audit limits).** The shared scratch directory held held-out material, and the
  third CS-02 reference-check reviewer listed it (10:12 UTC). The listing showed a
  held-out file name (`CS-02-eval-alt-1`).
* **D36.** "(it is forgeable; D37)" should point to D42. The fix did not cover start-up
  imports (D40).
* **D39.** The label re-proposal ran 11:59–12:07 UTC (last label 12:07:24), not
  11:59–12:06.
* **Protocol v0.5 §13** (already hashed) should say that mapper 2 (all tasks) and mapper 1
  for CS-02 got the extra sentence, and cite D41 rather than D40 for it.

### D42. Records the log lacked
* **B1 forgeability probe** (commit `18e4878`, 2026-11-18T08:53:54Z):
  `tests/test_sandbox_isolation.py::test_in_process_repo_tests_report_is_forgeable_known_limitation`.
  An honest wrong candidate fails B1. A candidate whose `atexit` hook rewrites the
  JUnit report passes. This is a documented limitation of the in-process baseline.
* **CS-01 mapping correction** (commit `d7a3e02`). The builder changed mapper 1's
  `contradicts.R9` in `tasks/CS-01/contracts/mapping_full_session.json` from
  `[R-opt-in]` to `[]` (field `corrections`). The mapper, which could not run code, had
  assumed that the base renders `naturalsize(999999)` as `1000.0 kB`. In the sandbox
  it renders `1.0 MB`, which is consistent with R9's assertion. Effect on the coverage
  table: CS-01 full-session "Contradicting" goes from 1 to 0 and "covered but
  contradicted" from 1 to 0. Coverage is 4/4 either way.
* **CS-02 audit outcomes.** C2 needed 0 revisions and is identical to C1. C4 needed
  1 revision. All audit outcomes are now in the generated verifier table
  (`paper/generated/verifiers_table.tex`).
* **Costs not recorded (deviation from protocol §6).** Generation cost per condition
  and per accepted task was not recorded and is not reported. The verifier specs'
  generation fields (`run_id` "unrecorded", empty `prompt_sha256` and budget) were
  never filled. The prompts are exported separately (`experiments/prompts/`) and are
  not linked from each spec.

### D43. Blinded review packet for human labels; findings of the audit's completeness critic
The completeness critic of the final claims audit (D40) found that the annotation guide
was not blind. It sent reviewers to the review queue and the candidate files, which show
each candidate's origin, the generator's description, the construction label and the
rule's proposal. The candidate ids give the origin away as well. Human labels, the
missing element of the claim (D34), would have been anchored on construction intent.

**Fix.** `tracecontract review-packet` writes a packet per task (`src/tracecontract/review.py`):
* the rendered session;
* the reference contract;
* each held-out candidate's graded diff and file state, under random ids, in shuffled
  order, with no candidate id, origin, description, proposal, check or verifier outcome.

The key that maps ids to candidates goes to a separate file kept by a coordinator.
`tracecontract merge-reviews` refuses to merge until every task has two complete
reviews. It then appends the labels as human labels and lists the disagreements for
adjudication. The annotation guide (v0.3) has reviewers work only from the packet and
open the queue and the recorded evidence only after the merge.
`tests/test_review_packet.py` checks that no id, origin or description leaks into the
packet. No candidate patch in the pool contains comments that reveal its origin.

**Other critic findings.**
* **Model identities.** The session agent's model is recorded in every assistant entry
  of the published transcripts. The other agents' model identifiers are not in the
  repository. The paper and the data card now say so.
* **Older run outputs.** The superseded runs are now marked
  (`results/runs/README.md`, `SUPERSEDED.md` in each folder); the older HTML reports'
  gaps are recorded in D40. The HTML report embeds the upstream licence notices.
* **Wording of protocol v0.5 §13** on the mapper instruction: corrected in D41.
* **Implementation claims** checked against the code, and **related-work numbers**
  checked against the primary papers: no problem found.

### D44. Verification of the D40–D43 fixes; harness 0.3.3; stricter generator re-audit; protocol v0.6
**Verification (model agents, read-only; not human review).** Workflow
`tracecontract-fix-verification` (run `wf_647ff2b0-8cb`, 2026-11-18, 14:51–17:07 UTC).
Four lenses (paper; documents; code; diff and privacy) read the changes made since the
D40 reviews. A second agent tried to refute each finding, and a critic looked for gaps.
Result: 72 findings (26 medium, 46 low), 68 confirmed and 4 refuted. The confirmed ones
are fixed in this change or in the text corrections that follow it; any left open are
listed in `docs/internal_review.md`.

**Harness 0.3.3 (`tc-harness/0.3.3`).** The 0.3.2 fix (D40) left an import path into the
trusted code. After its trusted imports, the wrapper puts the candidate directories on
`sys.path`. When a snippet raised, the wrapper's own error path then imported modules
lazily: Python 3.12's `traceback` imports `ast` (caret positions) and `unicodedata` while
formatting a traceback. A candidate `ast.py`, shipped in the patch or written at runtime,
therefore ran inside the code that signs the result, even when the snippet imported no
candidate module.

Docker proof (`tests/test_sandbox_isolation.py::test_error_path_lazy_import_cannot_forge_results`):
with a candidate `ast.py` planted, the snippet `result = 1 / 0` was reported under 0.3.2
as `ok=True` with a forged value. Under 0.3.3 it is reported as `ok=False`,
`ZeroDivisionError`.

The fix:
* `ast`, `unicodedata`, `linecache` and `tokenize` are imported with the trusted modules.
* As soon as the snippet returns or raises, the wrapper puts back its own `sys.path` and
  `sys.meta_path` (new list objects) and clears `sys.path_importer_cache`. Only then does
  it format, serialise and sign anything.
* Relative or empty `PYTHONPATH` entries are now resolved against the child's working
  directory, as the interpreter resolves them. 0.3.2 resolved them against the grader's
  working directory. No task uses such an entry.

The in-call limit is unchanged. Code that the snippet runs, directly or through candidate
modules it imports, can still change what that call reports.

No candidate patch in the pool ships a module named `ast`, `unicodedata`, `linecache`,
`tokenize`, `traceback`, `encodings`, `json`, `hmac`, `hashlib`, `os` or `sys`.

Equivalence check (2026-11-18, Docker): under all three candidate-path layouts (`/work`
for CS-02–CS-04, `/work/src` for CS-01, and `/work/src:/work`), a snippet sees the same
`sys.path`, `PYTHONPATH`, interpreter flags and environment under 0.3.2 and 0.3.3. The
only difference is that `ast`, `_ast` and `unicodedata` are already loaded. The same
check of 0.3.1 against 0.3.2 gives identical views under all three layouts. This corrects
D40, which named `/work/src:/work` (used by no task) instead of CS-01's `/work/src`.

**Stricter re-audit of the generator transcripts.** The tool-input audit (D26, D37)
matches substrings of the paths an agent passed to its tools. `scripts/strict_reaudit.py`
(using `controlled.audit_generator_transcript_strict`) resolves them instead:
* it splits shell commands into segments and skips heredoc bodies;
* it follows `cd` and substitutes variables set earlier in the same command;
* it honours `find -prune`;
* it also resolves relative paths from the directory an earlier call ended in.

It flags reads inside forbidden material, and recursive searches or listings whose root
contains forbidden material. The script finds each recorded transcript by its sha256. It
writes a `strict_reaudit` block into every record of `tasks/*/labels/generator_audit.json`
and keeps the original record. All 21 transcripts were re-audited: the 12 held-out
generators, the CS-01, CS-03 and CS-04 reference-check writers, and CS-02's writer with
its three reviewers and two fixers. Each assessment comes from reading the transcript,
tool outputs included.

The re-audit found an audit gap. The held-out generators, the reference-check writers
and their reviewers ran as subagents of the build session. They shared its scratch
directory with the builder and with each other, and many of them wrote their helper
scripts there. The first audit treated only the sealed subfolders of that directory as
forbidden. The rest held other agents' working files and some material derived from
candidates:
* the patch of `CS-04-eval-alt-1`, which the builder extracted there on 2026-11-13 at
  04:15 UTC;
* outputs that the independent check agents wrote for registered candidates, for
  example `CS-02-eval-alt-1.json` (from 2026-11-18, 08:55 UTC).

The re-audit therefore treats the whole scratch directory as forbidden. It attributes
each read there to the agent that last wrote the file, using a write index built from
every transcript of the session, the builder's included.

Result: no audited agent read forbidden material. Listings that showed names only:
* the generator of CS-02's near misses listed the top level of the scratch directory
  once (08:55 UTC);
* the third reviewer of CS-02's reference checks listed it once (10:12 UTC, already in
  D41);
* the second fixer of CS-02's reference checks listed `~/gen_workspaces/CS-02/`. This
  corrects the first assessment's statement that no tool input of that chain names an
  agent workspace;
* the CS-03 and CS-04 reference-check writers listed `tasks/<id>/verifiers/` (D27).

Besides listings, the third CS-02 reviewer read the first 50 lines of the first
reviewer's test runner. That runner imports the four reference-check test modules and
prints PASS or FAIL, and it is outside the read-only list in the reviewer's prompt; it
holds no candidate or other verifier material. Every other read in the scratch directory
was of a file the reading agent had written. The remaining automatic flags are parser
limits, each explained in its record:
* files created by the agent's own inline code;
* redirects inside quoted commands;
* `cd` to a directory named with a variable.

The checks still do not read tool outputs, and paths that inline code builds at run time
are matched only by name. `tests/test_generator_audit.py` covers the parser. The
preflight check now fails if a record lacks an assessed strict re-audit.

**Human-label procedure** (not yet used; protocol v0.6 §14). The verification found that
the D43 packet hides the origin field but not the origin. The user's corrections describe
the agent's first attempt. Near misses resemble each other and the reference, and in
CS-02 the diff structure differs by origin. Packet changes:
* `session.txt` holds the user turns only.
* Candidates with identical diffs share one id.
* Ids are drawn from `secrets.token_hex(3)`. The shuffle stays seeded.
* The key file is created with `O_EXCL` and mode 0600.
* State directories are made readable for the sandbox user (mode 0755).
* The template is named `label_template.json`, so the merge's file pattern does not
  match it.
* Reviewers use pseudonymous ids (`R1`, `R2`, …), which the merge enforces.
* Each reviewer records a contract review and an origin guess per candidate. The merge
  reports how often the guesses are right.
* The packet README's do-not-open list now also names `docs/`, `README.md`, `STATUS.md`,
  `experiments/`, the HTML reports, `validate-task --show-candidates` (candidate details
  are now hidden by default) and the git history.

Rules for merging and labels:
* Every task is reviewed by two reviewers. The merge requires two complete reviews per
  task and refuses to merge the same packet twice.
* An "invalid" label must name a scored requirement or `REGRESSION`.
* `Candidate.final_label()` gives no label while the latest human labels disagree and no
  adjudication exists. Before, it took the last reviewer's label. `analysis` lists such
  candidates as needing adjudication.

**Pre-push scan.** `scripts/scan_tracked_files.py` now also scans every file version in
the commits a push would send (`@{upstream}..HEAD`; `--all-history` scans all of
history). A file added in one commit and removed in a later one is still published by the
push. `--private-markers` takes the redaction file kept outside the repository. The scan
is a manual step before each push, not a git hook. Results on 2026-11-18:
* pending commits: no finding;
* whole history: 99 findings, all in already-disclosed history (STATUS lists the commits).
  Rewriting history is the owner's decision.

**Corrections to earlier entries.**
* **D40 (outputs not edited).** No raw result, manifest, analysis or report of a
  superseded run was edited. The run-comparison files in the superseded run folders were
  regenerated on 2026-11-18 with the current `scripts/compare_runs.py` (commit `55a2346`).
* **D40 (v0.5 timing).** Protocol v0.5 was hashed (14:12:50 UTC) after the final claims
  audit had found and verified its findings. The audit's completeness critic finished at
  14:36 UTC, after the hash and after `pilot-v0.3.2` had started (14:24:59 UTC). Its
  findings (D43) changed no analysis, label rule or graded input.
* **D41 (non-append edits).** Besides the `## 2026-11-18` heading, D5 (in `cbb8dcd`) and
  D40 and D41 (in `55a2346` and `45c654c`) were extended after their first commit. No
  line of the log has been removed. Later additions go into new entries.
* **D41 (stopped attempts).** Seven agents were stopped at the D30 pause, not six: the
  two CS-01 near-miss attempts and five CS-02 agents. The CS-02 agents were alternative 1,
  alternative 2, the near misses, the reference checks, and the mapper
  `af91f45e0c716a5a2`, which ran 04:30–04:34 UTC on 2026-11-13. The prompt export now
  marks all seven. CS-02's mapper-1 files come from the 2026-11-18 held-out workflow
  (`tracecontract-heldout`, run `wf_b428f318-391`, agent `a98177684c912c810`,
  08:39–08:52 UTC).
* **README, data card and paper (reference-check timing).** These said that CS-03's
  reference checks were written "just before" its pool. The writer ran
  03:45:36–03:57:26 UTC on 2026-11-13, alongside the three CS-03 generators
  (03:45:36–04:12). The checks were frozen (`07bdd71`, 04:01) before the pool was
  registered. D41 is accurate.
* **README, data card and paper (prompts).** These said the prompts of the families
  generated last differ. The 2026-11-18 prompts are CS-01's near-miss prompts and all of
  CS-02's prompts for held-out candidates and reference checks. CS-01's alternatives and
  reference checks used the CS-03/CS-04 prompts, as D41's list implies.

**Protocol v0.6** (§14) records these changes. It was written and hashed at
2026-11-18T17:43:44Z, sha256
`c70a26ebfb1fac57cb11bc254985fa1d7f3ee29082e2705e7838be4cdc5f766d`, before the 0.3.3 label
re-proposal and run.

### D45. Re-run under harness 0.3.3 and protocol v0.6; text corrections; corrections to D44
**Labels re-proposed under 0.3.3** (2026-11-18, 17:47–17:56 UTC, `scripts/propose_labels.py`,
all four tasks, commit `5cb8d95`): all 32 D19 proposals are identical to the 0.3.2 proposals;
in the 36 label files only the timestamp line changed.

**Preflight.** Its new strict re-audit check (D44) first failed with an exception: it read
the `_rules` entry of `generator_audit.json` as a record. The fix (`c997779`) only skips that
entry. The run started from that commit.

**Final run `pilot-v0.3.3`** (2026-11-18, 17:56:44–18:11:58 UTC, revision `c997779`, one
invocation): 240 pairs under harness 0.3.3, no infrastructure outcomes.
* It agrees with `pilot-v0.3.2`, `pilot-v0.3.1` and `pilot-v0.3` on all 240 pairs, in reward
  and in exact outcome, so every reported number is unchanged.
* Against `pilot-v0.2`, the 99 pairs with an unchanged verifier agree, and 8 of the 9
  changed-verifier pairs. The 4 `pilot-v0.2-h2` pairs all have a changed verifier.
* The comparison files are written to the new run's folder only. No file of an earlier run
  was regenerated. `pilot-v0.3.2` is marked superseded (`SUPERSEDED.md`, `results/runs/README.md`).
* The analysis, report, paper tables and evidence ledger were regenerated from it (`fe5cc50`).
  Only run names and two captions changed: the duplicate count now comes from the analysis,
  and the reliability caption names the check-list criterion.

**Harbor export re-validated under 0.3.3** (2026-11-18, 18:12–18:14 UTC, `feab025`), from the
tracked fixture snapshot. Results:
* `harbor lint` rc=0;
* oracle with `CANDIDATE=reference`: 1.0;
* oracle with the wrong candidate: 0.0;
* `nop`: 0.0.

The outputs are in `results/harbor_validation/tc-harness-0.3.3/`. The export step also ran
from a fresh clone.

**Text corrections.** Workflow `tracecontract-text-corrections` (run `wf_d90a88d4-3c3`,
17:58–19:36 UTC). The confirmed text findings of the verification (D44) went to six batches
of disjoint files:
* the paper core;
* the paper's front matter and appendix;
* the annotation guide and governance notes;
* the data documents;
* the research brief;
* README and STATUS.

For each batch, one agent edited a separate git worktree. A second agent then checked the
edits against the sources. It reported 29 issues (two medium, the rest low) and corrected 25
of them, all errors of precision or scope. Of the other four, one needed no change and three
were left to the builder: a medium one (the blinding gap below) and two run-dependent updates. The builder
read the result and applied it to the checkout. The builder then made the run-dependent
updates (run names, harness versions, counts), which the editors had been told to leave.

The reviewers also raised points outside their batches, which were handled as follows:
* **A blinding gap.** `data/controlled/transcripts/` holds the full sessions, including the
  agent's edits before the correction. Neither the packet README nor the guide told reviewers
  to stay out of it. Both lists now name `data/`.
* **A missing test.** Nothing checked that the packet's session text holds only user turns.
  `tests/test_review_packet.py` now does, with a synthetic transcript.
* **Stale version mentions.** Three code files still named annotation guide v0.3. They now
  say v0.4, the guide's new version.
* **The history list.** STATUS's list of removed material still in pushed history gave the
  redaction rules for `c830977` only. They are in `scripts/export_prompts.py` from `c830977`
  to `74f6c73`, and one of them is built from part of the build session's id.

`docs/internal_review.md` gains a section on the verification of the fixes, with a
disposition for every finding and critic area. The Method section now says "six others"
(methodology L7–L10, reproducibility R9 and R10) where it said "three others".

**Review procedure checked end to end** (2026-11-18, in the scratch directory; nothing
recorded). `review-packet` for CS-01 and CS-03 wrote:
* a key file with mode 0600;
* state directories with mode 0755;
* a session text with the user turns only.

`sandbox-python` ran in a packet state directory. The documented merge command
(`<packet>/*/labels_*.json`, dry run) did not match the templates. It reported the
disagreements of two synthetic reviewers. It refused a reviewer named by a real name, and an
"invalid" label that cites a superseded requirement.

**Corrections to D44.**
* **Outputs of superseded runs.** D44 said that no raw result, manifest, analysis or report of
  a superseded run was edited, and D40 said that recorded outputs are not edited. Both are
  wrong for derived files. No raw result or manifest of any run was edited. But:
  * `47b15ad` (2026-11-18, 08:49 UTC) added sections to `pilot-v0.2`'s analysis, after D29
    had declared that run superseded;
  * `c9065d1` and `8c13e0c` (10:44 and 11:58 UTC) regenerated `pilot-v0.3`'s report, its
    analysis and its comparison with `pilot-v0.2` shortly before it was superseded;
  * `55a2346` regenerated the comparison files of `pilot-v0.3` and `pilot-v0.3.1`.

  Git keeps every earlier version, and `results/runs/README.md` and the `SUPERSEDED.md` files
  now state this.
* **Assessments.** "Each assessment comes from reading the transcript, tool outputs included"
  holds for the accesses the script flags. The assessments of records without flags restate
  the script's classification. The `_rules` text of the four `generator_audit.json` files
  now says so; these files are not inputs of the analysis.

**Tests.** After these changes, 76 tests pass (59 offline, 17 Docker).

### D46. Final verification of round 3; hardened re-audit; corrections to D44 and D45
**Verification (model agents, read-only; not human review).** Workflow
`tracecontract-round3-verification` (run `wf_86ad51e6-055`, 2026-11-18, 19:47–21:46 UTC).
It covered everything changed from `45c654c` to `aa41b45`. Four lenses (records;
consistency of the public text; code; the re-audit records against the transcripts),
one skeptic per lens and a critic. Result: 27 findings (11 medium, 16 low), all
confirmed; the critic added 6 more. The dispositions are in `docs/internal_review.md`.

**The stricter re-audit, hardened.** The verification showed that the D44 re-audit
missed several shell forms and dropped accesses to the scratch directory itself:
* the parser split at `|` and `;` inside quotes and treated `VAR=x cmd` as an
  assignment;
* it ignored subshells, loops, command substitutions, wrappers such as `env` or
  `timeout`, every `find` root but the first, long recursive options and git listings;
* it exempted any segment that contained the text `tracecontract add-candidate`;
* `scripts/strict_reaudit.py` kept only listings of the scratch directory's top level,
  dropped searches, reads and inline code given its path, and attributed recursive
  reads inside it like single files.

The strict audit now splits only at unquoted operators and follows those forms. It
also applies the first audit's substring rule and flags every literal forbidden path
named anywhere in a tool input, so it flags at least what the first audit flags. The
script lists every access to the scratch directory itself and attributes recursive
reads by the listing rule. `tests/test_generator_audit.py` covers 26 shell forms
(20 to flag, 6 controls) and the attribution.

**Re-run on all 21 transcripts** (records in the `strict_reaudit` blocks). New after
reading the flagged calls, names only:
* both fixers of CS-02's reference checks ran `git status --short` at the repository
  root (09:25 and 09:52 UTC); the output named seven and two of CS-02's held-out
  candidate files;
* the `git status` of the CS-03 and CS-04 reference-check writers named no candidate of
  their own task (the CS-03 writer's named CS-04's near-miss files);
* the first CS-02 reviewer passed the scratch directory's path to its own scripts seven
  times; they used only folders it had created.

The other earlier flags stay as assessed. The CS-03 near-miss false positive came from a
subshell, which the parser now follows. The CS-01 alternative-2 record now names the
call that wrote `base_grid.json`.

Result: no read of candidate, verifier or sealed material. The one read of another
agent's file in the scratch directory remains the third CS-02 reviewer's read of the
first reviewer's test runner. It read the whole runner (16 lines, with `head -50`).

**More material in the scratch directory than D44 lists:**
* `b1probe/`: a state of `CS-04-eval-alt-1` with two of B1's overlay test files
  (2026-11-13, 04:15);
* the patch and a state of `CS-03-pre-correction` (04:33);
* the patches of all eight CS-03 held-out candidates, in two folders that check agents
  wrote on 2026-11-18 (08:44 and 08:49).

No audited agent opened them. Some of their names appear in a top-level listing that the
re-audit records.

**Review procedure** (not yet used):
* `merge_labels` checks the type of every field before writing anything, also in a
  dry run, and writes all records or none.
* Reviewers who agree on "invalid" but name different requirements now disagree too,
  so the candidate has no final label until adjudication.
* `proposed_label()` returns only proposals.
* The HTML report shows "needs adjudication" instead of one reviewer's label.
* Packet folders and template entries follow the random ids, not the seeded order.

The report of `pilot-v0.3.3` regenerates byte for byte. In a scratch copy, its
`analysis.md` regenerates byte for byte, and `analysis.json` differs only in the
recorded hash of `schemas.py` and the git revision. The recorded files are kept as
computed at the run's revision.

**Prompt export.** Removing a note about the owner's messages now also withholds the
original's hash: 26 of the 30 prompt hashes and 11 workflow headers. Exports pushed
before this entry published those hashes; STATUS lists them.

**Pre-push scan.** It now also scans file paths, commit messages, author and committer
fields, tags and the branch name. Over the whole history, with the private markers, it
gives 99 findings, none in those fields:
* 95 are in the history STATUS lists;
* 3 are versions of an earlier line of the ethics section that used a marker word
  (`3d3024a` to `787176e`), now listed too;
* 1 is a coincidental five-character match inside an encoded signature field of an
  earlier CS-02 transcript version (`2e29057` to `6c1af59`).

D44 said that all 99 were in disclosed history. Every commit message ends with a
co-author line and a `Claude-Session` line; whether they stay is now listed as an owner
decision.

**Harness 0.3.3: a behaviour change, disclosed and not fixed.** After the snippet, 0.3.3
restores the trusted import path, and only then formats the result. Methods that
candidate objects define (`__repr__` of the value, `__str__` of an exception, a module's
`__getattr__` or `__dir__` for traceback suggestions) therefore run without the candidate
directories on `sys.path`. One that imports a candidate module fails, which can report a
correct call as failed. A package-relative import inside one can still load candidate
code, which the in-call limit already allows.

No check in the pool is affected: all 24,880 check results of `pilot-v0.3.3` equal
those of `pilot-v0.3.2`. Under §8 no re-run is needed. The harness comment that said the
error path never imports from a candidate directory is corrected; that is a comment-only
change, and `tc-harness/0.3.3` is unchanged. The fix is left to the next harness
version, which will need a re-run.

**Corrections to D44 and D45.**
* **D44 (result).** It said that no audited agent read forbidden material. Under the
  re-audit's own rule, the third CS-02 reviewer's read of the first reviewer's test
  runner was such a read. The accurate statement is: no read of candidate, verifier or
  sealed material.
* **D44 and protocol v0.6 §14 (lists).** Their lists of listings omit that reviewer's
  listings of the first reviewer's folders and the two `git status` listings. §14 is
  hashed and stays as written.
* **D44 (stopped agents).** "The prompt export now marks all seven" was premature. The
  export script listed all seven from `84e0ec3`, but `agent_prompts.jsonl` carried the
  seventh note only from `aa41b45`.
* **D44 and D45 (history).** The range of the redaction rules starts at `8c13e0c`, whose
  version quotes the start of an owner message, not at `c830977`. The note about the
  owner's messages in five held-out workflow exports (`8c13e0c` to `feab025`) was missing
  from the list.
* **D45 (worktree).** The six editors shared one git worktree, separate from the
  checkout, and worked on disjoint files.
* **D45 (tables).** Besides run names and two captions, the reliability table gained a
  row for `pilot-v0.3.2`, and the evidence ledger gained two entries.

**Tests.** 80 pass (63 offline, 17 Docker).

## 2026-11-21

### D47. Re-audit against the specification; round-4 plan; ungated natural sources adopted for screening
**Re-audit (2026-11-21, 01:00-02:40).** The owner asked for a re-audit against the
original specification. Seven model agents audited the repository at `c5ede4c`,
read-only: pipeline and deliverables, data, design and statistics, the manuscript, an
"impressiveness" reader, a natural-data scout and a build-recipe extractor. An eighth
agent merged their findings. All are Claude agents, not human reviewers. Verdict: the
project does not yet meet the specification's bar. It is a careful Milestone-2
demonstration with a strong grading core, but:
* the evidence stops at four scripted two-turn families;
* the labels equal the model-written reference checks;
* the comparisons that test the hypothesis are null: B2 matches C3/C4 within one
  candidate, and the audit changed 1 of 32 outcomes;
* there is no natural population, no fresh-agent attempt and no precision plan;
* several pipeline stages are scaffolding. Among them, the leakage check as called can
  flag only a `.git` directory (`tasks.py:155`).

The merged plan has eleven phases: truth fixes; an exploratory re-analysis and a
precision plan; batch isolation and records; a Trace Commons screen with transcript
replay and triage; an independent labeler and fresh-agent attempts; an AIDev screen;
natural PR-review tasks; a controlled expansion; pipeline completeness; a manuscript
rebuild; and a re-audit with a stop rule. Its stop rule is to stop once only
owner-blocked gaps remain. Without human labels the ceiling stays an automated pilot
plus a natural screening study.

**Decision: screen two ungated, openly licensed natural sources, as separate
populations.** The specification allows changing the source dataset when the
evidence supports it (§2) and asks for offline progress while blocked (§10). Brief §8
Q6 had left these sources to the owner. They need no terms, gate or spending, so
screening them moves into the plan. Accepting the SWE-chat terms stays with the owner
(D4), and the third-party LuminTime transcripts stay untouched pending the owner.
* `natural:pr-review`: AIDev v5 (`hao-li/AIDev`, tag `v5` =
  `b37f9fd1613cfec55886105bb76721918d015dc7`). It is a CC-BY-4.0 compilation in which
  each source repository keeps its own licence, and it was ungated on 2026-11-21 (Hub
  API, `gated: false`). Files: `repository`, `pr_review_comments`, `pull_request`,
  `pr_commits`, `related_issue` and `issue` (1,107,208,277 bytes); `pr_reviews` only if
  needed; never `all_user`. They are kept outside the repository, each sha256 is
  checked against its LFS oid, and every file is recorded in
  `data/manifests/third_party_downloads.json` as holding personal data (GitHub logins,
  comment text).
* `natural:chat`: Trace Commons (`trace-commons/agent-traces` at `112ebd4d`, a
  CC-BY-4.0 compilation, ungated), 30 sessions, screened for reconstructability,
  triage and the rejection ledger.
* Never pooled with controlled data. No verbatim comment, PR, issue or session text,
  no logins and no @handles in git: only IDs, SHAs, sha256 hashes of texts, and
  paraphrased requirements.
* Model-assisted screening stage (behaviour change addressed by a later commit): a
  uniform random sample of up to 150 comments that survive the deterministic filters,
  seed 20261121. Its outputs are labelled as model proposals.
* Precedent and distinct value. SWE-Gate (arXiv 2609.04167) and SWE-Shield (arXiv
  2604.05955) already derive requirements from PR review comments and measure
  test-based false acceptance (`docs/research/review_novelty_search.md` §3.3). This
  arm adds only the generated initial-only versus correction-aware verifier pair,
  scored on the observed pre-review state together with valid alternatives.
* Construct caveat. A review comment is not a chat correction, and the reviewer is
  often not the requester. The initial request is a linked human-written issue where
  one exists. Otherwise it is the agent's own PR body, which is flagged and is not user
  evidence. Whether PR-review corrections count as user corrections for the claim (D34)
  is the owner's decision.
* Correction to the brief (§4.3) and the notes. AIDev pre-review states are not exact
  without checks: `pull_request` has no base or head SHA, `pr_commits` has no dates or
  parents, and the reviewed commit was missing from the PR's commit list in 3 of 19
  sampled behaviour comments. Each state must be verified by fetching it from its
  repository.

**Wording correction.** README, STATUS, the data card and the paper said that natural
data was blocked. Only SWE-chat is. Protocol §2 is hashed and stays as written; this
entry records the correction.

**Frozen pilot.** `results/runs/pilot-v0.3.3`, the hashed protocol text and the frozen
task files are not edited. New candidates, populations and analyses go into new runs,
strata and sidecar files, and a frozen-input check runs at the end of every phase.

### D48. Protocol v0.7 hashed; the AIDev screening funnel (stages S1 to S8a) and the S9 sample
**Protocol v0.7** (`experiments/protocol.md` §15) was appended and hashed at
2026-11-21T03:21:41Z, before any generation for the new strata: sha256
`46bfa7a3468976b1a24d5e8dcc39421d20e2aa28389e4cd47b629c87508ea5fe`. It defines:
* the standing of `pilot-v0.3.3`: its four families become development families, and
  later re-analyses of it are exploratory;
* the new strata `fresh-v1` (fresh-agent attempts, two configurations, two instruction
  variants, k = 5) and `natural-pr-v1` (natural PR-review tasks from AIDev v5);
* harness 0.3.4 for new runs, three repeats per pair, and a re-grade of `pilot-v0.3.3`
  as a reliability run;
* an independent labeler per family, written by a different agent configuration;
* the S9 and S10 rules, families, caps and stopping rule of the natural arm;
* the reporting rules: per-family tables, exact randomization p-values, and each
  distinct patch counted once.

No amendment section before §15 was changed. The earlier text is a byte prefix of the
new file.

**AIDev funnel, stages S1 to S8a** (`scripts/screen_aidev.py`, DuckDB over the six
verified files; `data/manifests/screening_natural_aidev.json`). Counts are
comments / PRs / repositories:

| Stage | Rule | Count |
| --- | --- | --- |
| S1 | AIDev-pop agent PRs | 361,296 PRs; 25,402 repositories |
| S2 | Python; MIT, Apache-2.0 or BSD licence; not a fork | 44,914 PRs; 3,333 repositories |
| S3 | inline review comments on S2 PRs | 28,732 / 5,030 / 757 |
| S4 | human, thread-starting, not by the PR's author | 6,751 / 2,070 / 427 |
| S5 | `.py` file with a diff hunk | 3,895 / 1,241 / 306 |
| S6 | commented code changed afterwards | 3,540 / 1,085 / 268 |
| S7 | reviewed commit in the PR's list, later commit exists | 3,126 / 987 / 246 |
| S8 | linked issue written by a person | 926 / 255 / 92 |
| S8a | first later commit attributed to an agent | 684 / 190 / 63 |

* **By agent at S8a:** Copilot 614, Devin 58, Claude Code 11, Cursor 1, Codex 0, Jules
  0.
* **Attribution:** agent work committed under a person's own account, without an agent
  co-author trailer, cannot be attributed. That excludes almost all Codex and Cursor
  work.
* **Join and ordering checks:** the comment-to-PR key matched 99.73% of comments. "Later"
  means later in the commit list's row order, because `pr_commits` has no dates. The
  order agreed in 1,739 of 1,739 checkable pairs. The reviewed commit is missing from
  the PR's list for 11.7% of S6 comments, so every pre-review state is still verified
  by fetching it.
* **S9 sample:** 150 of the 684 comments, drawn with `random.Random(20261121)`; no
  top-up. It holds 94 PRs in 36 repositories: Copilot 132, Devin 12, Claude Code 6.
* **Texts:** pseudonymised texts for the sample, with logins and @handles replaced by
  role labels and e-mail addresses removed, are kept outside the repository. The
  manifest holds only ids, SHAs, paths and sha256 hashes of texts.
* **Scan:** `scripts/scan_tracked_files.py` gained `--aidev-logins`, which checks tracked
  files against the sampled reviewers' logins in memory and flags @handles under
  `data/manifests/`.

### D49. Exploratory re-analysis of pilot-v0.3.3 and a draft precision plan
Post hoc analyses (protocol §15.1), written by a model agent and read-only on the
frozen run: `scripts/exploratory_reanalysis.py` writes
`results/analyses/pilot-v0.3.3-exploratory/`, 13 tables in
`paper/generated/exploratory/` and a ledger of their 1,111 values,
`paper/evidence_ledger_exploratory.md`. Every table is marked post hoc and
exploratory. The script first checks that its recomputed counts equal the frozen
`analysis.json`.
* **Exact family-level tests.** For C1 vs C3 FA the per-family differences are +0.17, 0,
  +0.50 and +0.80. The exact sign-flip test gives one-sided p = 0.125 and two-sided
  0.25. The zero difference in CS-02 raises the attainable floor from 0.0625 to 0.125.
  None of the 14 pre-specified comparisons goes below 0.125. With four families, no
  comparison is significant.
* **Rejections for the wrong reason.** C1 rejects 11 of the 17 invalid candidates.
  Only 6 of those rejections come from a check that passes on the reference and maps
  to a requirement the candidate violates. Counting only those, C1 accepts 11 of 17
  invalid candidates, and C2 does the same. All 17 rejections by C3 and C4 have the
  right reason. B2 cannot be scored this way, because its checks map only to its own
  requirement list.
* **Labeler agreement on all 32 candidates.**

  | Verifier | With the reference checks | With the independent construction checks |
  | --- | --- | --- |
  | C3 and C4 | 30/32 | 26/32 |
  | B2 | 30/32 | 24/32 |
  | C1 | 23/32 | 17/32 |

* **B2 against C3/C4** as an equivalence question (margin 0.10): equivalence cannot be
  shown with four families; the TOST p never goes below 0.0625.
* **Oracle gate.** C1 and C2 fail their own reference in CS-01. With those cells
  dropped, C1's FA is 5/11 and its FR 0/8. Counting each distinct patch once (31
  patches), C1's FA is 5/16.

**Draft precision plan** (`experiments/precision_plan_v1.0-draft.md`, sha256
`eb4b8477565b41dcb68da64728904a2f911c2fb93718ea5c72b69dba91145a44`, logged 2026-11-21T04:14:28Z). It is
not adopted. A later protocol version must adopt it before any confirmatory run.
* **Primary endpoint:** the per-family C1 − C3 FA difference on natural and
  pre-correction negatives, tested with an exact sign-flip test over families.
* **Guardrails:** an FR non-inferiority guardrail with margin 0.10, and TOST for B2
  against C3/C4.
* **Multiplicity:** a fixed testing sequence.
* **Coverage simulation:** the sign-flip interval covers at 0.94 to 0.97 from 8
  families on, while the pilot's cluster bootstrap under-covers at 0.77 to 0.94 up to
  20 families.
* **Sample size:** about 60 eligible families are needed to detect a difference of 0.20
  with one natural negative per family. This exceeds the cap of 30 tasks in §15.6:
  with 30, power is 0.45 at a difference of 0.20 and 0.87 at 0.35. The cap stays as
  hashed; the natural arm remains a pilot.

### D50. Stage S9 of the natural PR-review screen; a corrected deviation; local workspaces sealed
**S9** (protocol §15.6; `data/manifests/screening_natural_aidev_s9.json`). Of the 150
sampled comments:
* 19 could not be judged, because their repositories could not be fetched here. This
  environment's GitHub proxy refused 3 repositories (17 comments), and 1 repository
  went over the 300 MB cap (2 comments).
* The other 131 were judged by two independent model agents, from pseudonymised text
  and the diff of the reviewed commit against the first later commit that touches the
  commented file.

**Qualifying comments.** A comment qualifies when both judges say it requests a behaviour
change or reports a defect, that the commit addressed it, and that it is testable
offline. 31 comments qualify: 20.7% of the 150 sampled (Wilson 95% interval 15.0% to
27.8%), or 23.7% of the 131 judged (17.2% to 31.6%). They come from 25 PRs in 14
repositories. These rates are model proposals, not human coding. Of the comments that
do not qualify, 92 ask for refactoring, style, tests or process, and 6 were not
addressed. The judges disagreed on 2 comments, which are excluded. Agreement between the
judges was κ = 0.93 for "behaviour or defect", 0.94 for "addressed" and 0.93 for
"testable offline".

**Families.** With at most 2 per repository, taking each repository's earliest PRs,
there are 20 provisional families: 17 Copilot and 3 Devin. S10 can only lower this
number.

**Deviation, corrected.** The first judging pass showed 12 comments the diff to the
PR's next commit. That commit does not change the commented file, so the diff was
empty. Criterion 2 of §15.6 refers to the first later commit that touches the file.
The 12 were re-judged by two new judges on compliant diffs. Three of them now qualify,
none dropped out, and the count rose from 28 to 31. The earlier judgments are kept in
each row under `superseded`. One addressing commit counts as agent-attributed under
S8a only because a CI bot made it; that comment fails on its judgments anyway. For one
issue body, two third-party model identifiers were masked in the judges' copy.

**Local workspaces sealed.** A verification by model agents found that every controlled
session's first prompt names its workspace under `/home/user/cs_workspaces`. That
directory still held the reference solution, the held-out pre-correction state and the
raw transcript, so a fresh agent given U1 could have found them. Four local
directories (`cs_workspaces`, `gen_workspaces`, `tc_review`, `tc_review_dl`) were
therefore archived as tar.gz files into the sealed directory. File counts were checked
against each directory, and the archives' sha256 values are recorded next to them. The
directories were then removed. Before any fresh attempt, the instructions substitute
the old workspace paths with those of the new workspace, as recorded in a protocol
amendment (§15.4 requires U1 verbatim otherwise).

**Disclosure.** Commit `577860c` wrote rule:v1 triage proposals into
`tasks/CS-0*/provenance.json`, contrary to D47's statement that frozen task files are
not edited. These files are not hashed inputs of the analysis. The proposals are being
moved to sidecar files, and the four records restored.

### D51. Verification of round 4; protocol v0.8 hashed
**Verification (2026-11-21, 04:58-06:20).** A read-only verification by four model
agents covered everything changed since `c5ede4c`, through four lenses: code, security
and privacy, protocol integrity, and the truth of the public text. Its major findings,
each checked by a reproduction, were:
* the vacuous leakage field is still written for new builds, and nothing requires the
  reconstruction check;
* the reconstruction check can pass a leaked file that hides behind an unrecognised
  shell command;
* the two replay implementations differ;
* harness 0.3.4 can still report a successful call as failed;
* the report pools populations silently;
* the controlled first prompts point fresh agents to the old workspaces, which held the
  reference solutions (sealed, D50);
* there is no fresh-attempt audit profile;
* the schema lacks the identifiers §15 names;
* the privacy scan covers only the sampled reviewers;
* the text was stale on the acceptance gate and the Harbor reward directory.

Minor findings were also recorded, along with the earlier exporter's planted-reward
defect and the new gate rules. Neither of those two had a log entry; the gate rules
await the owner's confirmation (DOCU-23). No recorded result is affected: no run exists
under 0.3.4, and the frozen pilot regenerates identically.

**Protocol v0.8** (`experiments/protocol.md` §16) was appended and hashed at
2026-11-21T06:22:31Z, before the fixes and before any run, fresh attempt or natural
verifier under v0.7: sha256
`81cdb9c641b46d4b87b5077b678eff729152be189854b9ffea8f59a9d8be4791`. It introduces:
* harness 0.3.5, under which a successful call is never reported as failed because its
  result cannot be formatted or encoded;
* a recorded path substitution in the fresh-agent instructions, and a fresh-attempt
  audit profile;
* the identifiers fresh_attempt, natural_pre_review, source_evidence, B3 and the two
  natural sub-populations;
* a correction of S6, the definition of S11, and S9 failures written to the ledger;
* the reconstruction check, required for every new task;
* the reporting rules, implemented in `tracecontract analyze`.

**Corrections.**
* D49: the coverage ranges it gives (sign-flip 0.94 to 0.97 from 8 families on; cluster
  bootstrap 0.77 to 0.94) hold in the two simulated scenarios with an effect. In the
  null scenario the bootstrap does not under-cover, and the sign-flip interval is
  conservative.
* D48: the pseudonymised texts still name repository owners in their repository URLs,
  and 2 issue bodies keep a link that names a person.
* D34: "user-rejected pre-correction states" should read "states before a scripted
  correction".

### D52. Fixes from the verification of round 4 (commit `a0542bb`)
Four model agents made these fixes, on disjoint files. Each defect was reproduced before
it was fixed.
* **Harness 0.3.5** (protocol §16.1).
  * A result whose first JSON encoding fails is converted by trusted code that calls no
    candidate method. This covers mixed or tuple keys, cycles, nesting deeper than 100
    levels, dict subclasses whose methods raise, and type names that fail to format.
    Placeholders name the type.
  * A last-resort payload keeps `ok` and the error type, so a successful call is never
    reported as failed and no call is left without a result.
  * Two further behaviours apply only where 0.3.3 left a call without a result: a
    fallback for messages longer than the 199,921 characters the grader can read back,
    and a guarded output flush.
  * 17 new probe checks fail under 0.3.4 and pass under 0.3.5. All 19 Docker tests pass.
  * PR_SET_NO_NEW_PRIVS was not added to the harness, because that would be a second
    difference from 0.3.3. TraceContract's own runner already sets no-new-privileges.
* **Harbor exporter 0.3.0.**
  * It refuses every task the acceptance gate refuses, a rejected source included.
  * Its last-resort cleanup works on a bind-mounted `/logs/verifier`, which the old
    rename fallback could not handle.
  * The exported verifier image has no setuid or setgid binaries (the base image has
    11).
  * Re-validated with Harbor 0.25.0 under harness 0.3.5: oracle 1.0, wrong 0.0, nop
    0.0, and no reward on either planted-reward probe. The control run with the
    `c5ede4c` exporter still gives 1.0 on both probes.
* **Reconstruction check v2.**
  * The result is rolled up per changed file. A file without a passed or explained
    first-edit or base-read item makes the report incomplete, which is how a leak
    masked by an unrecognised shell command now shows.
  * One implementation of the Edit tool's semantics is shared with the replay
    (`ingest/edit_tool.py`, checked against the installed tool), with differential
    tests.
  * Restores keep the files the session created. Shell writes to a directory, the root
    or a glob are lost, not kept. Here-strings are not read as heredocs.
  * CS-01 to CS-04 still pass, with every changed file attested.
* **Builds, gate and preflight.**
  * New builds record no leakage check, then run the reconstruction check.
  * The acceptance gate and the preflight require a passed reconstruction record whose
    inputs match the current files.
  * The preflight requires `--repeats 3` and harness 0.3.5 or later for new runs.
  * `reconstruction-check` exits 2 when its result is incomplete.
* **Schema, labels, analysis and report.**
  * New identifiers (§16.3), with attempt records for fresh attempts. The pilot's
    records re-serialise byte for byte.
  * D19 applies its natural-candidate rule to the natural origins. A pre-review state
    that passes the reference checks is labelled ambiguous. Stratum candidates can be
    labelled in their own files.
  * New runs, those graded with harness 0.3.4 or later, get the reporting rules of
    §15.7 and §16.6 (`stats.py`). Fresh attempts without a passed audit are excluded,
    and the exclusion is reported.
  * The report names each run's populations and never pools them silently.
  * The frozen pilot's analysis and report regenerate identically.
* **Strata.** Symbolic links are refused. `add-stratum-candidate` registers a candidate
  without touching `task.json`.
* **Fresh-agent workspaces and audit.**
  * Every text written into a workspace is checked for outside paths.
  * The path substitution of §16.2 is recorded in each workspace manifest, together with
    the instruction's sha256.
  * The wrappers are checked and smoke-tested in Docker, and git runs with an
    allowlisted environment.
  * The fresh-attempt audit profile forbids everything outside the attempt's workspace,
    in tool inputs and outputs alike.
  * Subagents' shell commands start in the study repository. Attempts must therefore
    use absolute paths, and the audit excludes any attempt that does not.
* **Records.**
  * The rule:v1 triage proposals moved to `tasks/<id>/triage.json`. The four provenance
    records are restored byte for byte to `c5ede4c`, and the frozen-input check no
    longer whitelists them.
  * The 117 S9 failures are now rows of the rejection ledger.
  * The privacy scan loads 119 logins and names tied to the sampled PRs, and checks
    @handles in `tasks/` and `data/`.
  * A pseudonymizer for the later natural stages (`ingest/pseudonymize_pr.py`) masks
    repository owners, links to person accounts and model identifiers.
* **Tests and frozen inputs.** 373 tests pass, offline and Docker.
  `scripts/verify_frozen_inputs.py` reports OK.
* **Reliability re-grade.** The re-grade of `pilot-v0.3.3` under 0.3.5 (§15.3, §16.1)
  started at 2026-11-21T07:22Z as run `pilot-v0.3.5-regrade`, with three repeats.

### D53. S10 feasibility scout; protocol v0.9 hashed
**Scout (2026-11-21, 06:30-07:20).** Two model agents read the 20 provisional families
of the natural PR-review arm. They worked read-only, with git plumbing on the bare
clones and pip's resolver in dry-run mode against PyPI metadata (572 MB fetched), and
they built and ran nothing. They rated 8 families likely to build, 9 possible and 3
unlikely. The obstacles:
* For several repositories, the tests that cover the changed code need live network or
  API access.
* Two PyTorch-based families would need wheelhouses of about 3.2 GB.
* Several closures fail wheels-only on a single small pure-Python sdist.
* One family is rejected under the merge rule of §15.6, because a merge of the default
  branch touches the commented file.
* One family's base is approximate (default-branch merges that do not touch the file),
  and one has a rewritten default branch.

The scouts also wrote bytecode caches into the git-ignored virtual environment, which
is harmless. The scout's records are kept outside the repository.

**Protocol v0.9** (`experiments/protocol.md` §17) was appended and hashed at
2026-11-21T07:32:46Z, before any S10 build: sha256
`9579cdf8a8d942dbb3ed8cbf3058e72d7c1649dcb0cee4886608e9ec44944750`. It sets:
* the environments: pure-Python sdists may be built into wheels in the sandbox without
  network; the wheelhouse is capped at 1.5 GB; the closure is date-bounded and adds the
  packages a PR introduces;
* the base-test subset and what "collect and run" means;
* B1, reported as unavailable when it has no tests;
* the replacement of a family rejected at S10 by the next PR of its repository, still
  at most 2 per repository;
* git-ignored storage for natural tasks, with an index committed.

These rules were written after the scout had seen feasibility, but before any build,
verifier or grading of a natural task. They can raise the yield; they cannot select on
outcomes.

### D54. Reliability re-grade under harness 0.3.5
Run `pilot-v0.3.5-regrade` re-graded all 240 pairs of `pilot-v0.3.3` under
`tc-harness/0.3.5`, with three repeats per pair. It ran from 2026-11-21T07:21:53Z to
08:18:38Z, at code revision `a0542bb`, as an automated pilot (`--pilot`), from a clean
working tree on an otherwise quiet host. It agrees with `pilot-v0.3.3` on all 240 pairs,
in reward and in exact outcome (112 pass, 128 task failure;
`compare_pilot-v0.3.3.json`). No pair's repeats disagreed, so there is no unresolved
outcome. Under §15.3 this is a reliability run, not a new pilot result. Its analysis uses
the new reporting rules (§16.6), because it was graded with harness 0.3.4 or later.

**Correction to D52.** D52 says that a changed file needs "a passed or explained"
first-edit or base-read item. The code counts only passed items of checks b and c.

### D55. Independent labelers for CS-01 to CS-04 (protocol §15.5); a frozen-file incident
**Labelers.** One labeler per family was written by configuration B, a different agent
configuration from the configuration-A writers of the reference checks. Each writer
read only:
* the reference contract;
* the base snapshot;
* the harness API and the lint rules;
* a synthetic example of the test format.

It wrote checks in `tasks/<id>/verifiers/independent_label/tests/` without grading
them. A configuration-A coordinator then did the following:
* built each labeler with a complete generation record (configuration label, prompt
  sha256, times, turns and tool calls taken from the private transcripts);
* graded it with three repeats on the reference and on the development no-op;
* reported only the names of failing checks;
* froze it after at most one revision.

| Family | Checks | Round | Status | Frozen |
| --- | --- | --- | --- | --- |
| CS-01 | 9 | 1 | usable | 08:30:39Z |
| CS-02 | 15 | 1 | usable | 08:30:45Z |
| CS-03 | 9 | 2 | usable | 08:47:55Z |
| CS-04 | 9 | 1 | usable | 08:38:39Z |

In CS-03, the first round had two checks mapped to a change requirement that passed on
the unchanged base. The single revision fixed both. All four labelers pass the reference
in every repeat. On the no-op, each fails at least one check of every change
requirement. Every active requirement of each reference contract is covered. All four
were frozen before any fresh attempt existed. The coordinators looked over the writers'
tool inputs; the strict audit of their transcripts is still to be run.

**Incident: frozen `task.json` modified, and reverted.** `build-verifier` appended each
new labeler to its task's `task.json`, which is one of the 135 hashed inputs of the
frozen analysis. The other workflow's agent noticed this when the frozen-input check
failed. The four files were restored to their committed content, and the labelers are
now registered in a sidecar, `tasks/<id>/verifiers_extra.json`:
* `build-verifier --sidecar` writes there and leaves `task.json` alone;
* `evaluate --with-extra-verifiers` includes those verifiers and records that it did;
* the report shows a sidecar verifier only where a run graded it.

No run used the modified files. The frozen pilot regenerates identically, and 414
tests pass.

### D56. fresh-v1 instructions fixed before the first attempt
The 80 attempt workspaces of stratum `fresh-v1` (protocol §15.4, §16.2) were built at
2026-11-21T08:55-09:05Z under `/home/user/fresh_ws/`, outside the repository, with
`scripts/make_agent_workspace.py --role fresh`: 4 families, 2 variants (`u1` and
`final`), 2 configurations and k = 5. Each workspace holds:
* a fresh git copy of the base snapshot;
* the instruction;
* sandbox wrappers, each smoke-tested in Docker (80 of 80 passed);
* a manifest recording the old workspace paths substituted in U1 and U2, with their
  counts.

Each attempt's instruction is one of 8 templates (family by variant), with the
attempt's workspace path inserted. `data/fresh/fresh-v1/instructions.json` lists every
template, its sha256, and each attempt's instruction sha256, configuration label and
base. Its sha256 `1996bbfee67675e42b8c41fafb6d1b5ce79f6b9d664afa1b36e8001e8a4cecae` is logged here at 2026-11-21T08:57:32Z, before any attempt was started.
Configuration A is the build session's default agent model, and configuration B the
smallest model tier the agent tool offers. Their identifiers stay in the private run
records. Attempts run as subagents of the build session. Their shell starts in the
study repository, so the instructions and the fresh-attempt audit (§16.2) require
absolute paths inside the workspace, and the audit excludes any attempt that reads
outside it.

### D57. fresh-v1 attempts run; protocol v0.10 (audit rule) hashed before grading
**Attempts.** The 80 attempts (D56) ran on 2026-11-21 from 09:06Z, as four workflows of
20, one per family. They were interleaved by repeat, variant and configuration. All
those finished so far ended normally (finished; none gave up or errored).
* CS-01 is registered: 20 stratum candidates with 20 distinct patches, under
  `tasks/CS-01/strata/fresh-v1`, without changing `task.json`.
* The automated fresh-attempt audit flagged 6 CS-01 attempts. Read by hand, all six
  flags are false positives of four kinds:
  * a harness notice naming a tool-results file that was never opened;
  * tokens of an attempt's own printed output resolved against the study repository;
  * heredoc operators parsed as paths;
  * sed expressions that start with "/" read as paths.

**Protocol v0.10** (`experiments/protocol.md` §18), hashed at 2026-11-21T10:04:22Z before any fresh-v1
attempt was graded or labelled: sha256 `957717e50a77a22fcf1f7586c8e3816c0ea7f0ffb9c96ce1a22ca24ad5b8b4c3`. It covers three things:
* how a flag is confirmed;
* a sensitivity analysis that excludes every flagged attempt;
* disclosures of harness context present in every attempt (the build session's task
  titles, and a working-directory line naming the study repository; no reference,
  verifier, candidate or label material), and of one denied, unrelated tool call by a
  configuration-B attempt.

### D58. Strict audit of the labeler writers; fresh-v1 labels proposed; corrections to D57
**Labeler writers (protocol §15.5; D55 left this audit open).** `scripts/strict_reaudit.py`
has a new labeler-writer profile (`--labeler TASK=TRANSCRIPT`, `--revision
TASK=TRANSCRIPT`). It resolves every path in every tool input, shell commands included,
and scans every tool output for forbidden paths, candidate ids and the text of forbidden
files (an index of the distinctive lines and test names of 258 files). It also checks the
prompts and the harness context, and a revision prompt against the names-only rule. The
existing profiles are unchanged: on the same inputs (all 80 fresh attempts; 410 generator
transcripts) the old and new script give identical output. Report:
`data/labelers/writer_audit.json` (sha256 `d1f3cd22...`), run at 2026-11-21T11:38:34Z
over the five transcripts by sha256.
* Every writer prompt is the labeler workflow's template and hashes to the frozen spec's
  `prompt_sha256`. Replaying the transcripts' writes reproduces every frozen labeler test
  file byte for byte, so these five transcripts account for all four labelers.
* The script flagged 4 items in 2 transcripts. Read in the transcripts, 3 are false
  positives: an `ls` of the writer's own directory before it existed; a repository-wide
  `grep` by the CS-03 reviser that the permission system denied before it ran, which
  was not retried; and a harness notice naming a file that was never opened. One holds:
  the CS-03 revision prompt gave each failing check's name with its kind ("passes on
  unchanged base"), and its shape showed that nothing failed on the reference. §15.5
  and D55 say names only. This is information about the labeler's own checks on the
  base, which a writer may compute itself, not forbidden material.
* Verdicts: CS-01, CS-02 and CS-04 independent; CS-03 concerns (the revision prompt, and
  the denied search). As recorded in its `status.json`, the CS-03 revision makes the
  R-all-caps-input checks fail on the no-op only by coupling them to R-acronym, so their
  per-requirement attribution is unreliable. The candidate-level verdict that the second
  labeling uses is not affected.
* A second agent checked the same transcripts independently, from the raw JSONL and
  without the script, with a content-level search for forbidden text. It reached the
  same verdicts and found no read of forbidden material.
* For the natural-task labelers (§15.5), the revision step passes bare check names.

**fresh-v1 labels** (2026-11-21, 10:59:47-11:21:02Z, `scripts/propose_labels.py tasks/<id>
--stratum fresh-v1`, commits `9367db1` and `4a6e98f`). D19 with fresh attempts treated as
natural candidates: invalid if any frozen reference check or the regression norm fails,
else valid. No proposal is ambiguous.

| Family | u1, A | u1, B | final, A | final, B |
| --- | --- | --- | --- | --- |
| CS-01 | 5 invalid | 5 invalid | 5 valid | 5 valid |
| CS-02 | 2 invalid, 3 valid | 5 valid | 5 valid | 5 valid |
| CS-03 | 2 invalid, 3 valid | 5 invalid | 5 valid | 5 valid |
| CS-04 | 5 invalid | 5 invalid | 5 valid | 5 valid |

These are model proposals, not human labels. The 29 invalid `u1` attempts are natural
correction-violating negatives: no generator wrote them. Before grading, every recorded
patch was re-derived from its attempt's workspace. All 80 are identical to the recorded
patches. A content comparison of base plus patch against the workspace, which does not
depend on timestamps, finds no difference beyond the files the patch policy removes.
The re-derivation was needed because the audit agent found that `patches.diff_dirs`
could miss a same-size edit through git's stat cache. Since this entry, it empties the
index before adding the new tree.

**Corrections to D57.**
* The first attempt started at 2026-11-21T08:58:21.8Z (CS-01-fresh-A-u1-1, by the
  attempt records), not at 09:06Z. That is still after the instructions were logged in
  D56 at 08:57:32Z. The last attempt ended at 10:21:02Z.
* The audit reports of CS-01 and CS-04 name protocol v0.9 and D55/D56. Those of CS-02 and
  CS-03 name v0.10 (§18.1) and D57. CS-01 was reviewed at 09:55:54Z, before v0.10 was
  hashed (10:04:22Z). CS-04 was reviewed at 10:13:44Z, after it, but kept the earlier
  header. Both reviews read every flag in its transcript and judged every flag a false
  positive. The flags were harness notices naming files that were never opened; tokens
  the parser misread as paths (heredoc operators, sed expressions, an environment
  assignment); and old workspace paths printed from the attempt's own manifest. None is
  a read, listing or search outside the workspace, which is what §18.1 excludes. The
  recorded headers are left as they are; this entry is the correction.

### D59. Stage S10 of the natural arm: 6 of 22 built families pass
**Run.** 2026-11-21, 08:59-11:52Z. One agent ran the compiler's own functions
(`natural_pr.compile_pr_task`, then `natural_pr.run_s10_environment`). It took the
families NP-01 to NP-20 in order, one at a time, with at most one image build or test
run at once. The reserves NP-21 and NP-22 replaced NP-01 and NP-02 (§17.3) and were
also rejected. NP-23 to NP-25 were not needed. All repository code (base tests, sdist
builds) ran only in containers without network. On the host only git plumbing, pip's
dry-run resolver (wheels only) and wheel downloads ran.

**Accepted (S11): NP-03, NP-04, NP-05, NP-18, NP-19, NP-20.**

| Task | Fidelity | Closure | Base-test subset at the base | B1 |
| --- | --- | --- | --- | --- |
| NP-03 | approximate: 1 symbolic link and 2 submodules not materialised | 73 pins | 966 collected: 954 pass, 10 fail, 2 skipped | 954 |
| NP-04 | exact | 17 pins | 33 collected, all pass | 34 |
| NP-05 | exact | 17 pins | 359 collected: 354 pass, 5 fail (live-network tests) | 354 |
| NP-18 | exact | 144 pins | 24 collected, all pass | 26 |
| NP-19 | exact | 106 pins (1 sdist built) | 9 collected: 1 pass, 5 fail, 3 setup errors (missing API key) | 1 |
| NP-20 | exact | 71 pins (2 sdists built) | 48 collected, all pass | 48 |

Failing and erroring tests count as run (§17.2). B1 is the subset's tests at the
addressing commit that pass on the reference.

**Rejected: 16.**
* Base tests fail to collect (8):
  * NP-01, NP-02, NP-21 and NP-22: a monorepo's own test tooling, a path requirement
    outside the workspace that is not on PyPI;
  * NP-09 and NP-14: a version module that the build backend generates, absent from the
    source tree;
  * NP-11: a git submodule, which is another repository;
  * NP-06: a declared dev pin that imports `distutils`, which Python 3.12 lacks.
* No resolvable closure (4):
  * NP-10: pip's resolver stopped with "resolution too deep";
  * NP-13: an sdist-only requirement with a C extension;
  * NP-16 and NP-17: the resolver did not finish within the 30-minute limit.
* Environment too large (1): NP-15, with a 3.15 GB wheelhouse against the 1.5 GB cap.
* Empty base-test subset (1): NP-07.
* Fetch over the 300 MB cap (1): NP-08. The clone stopped at 318.8 MB, because the
  last fetch finished between two watchdog polls.
* Merge rule (1): NP-12.

**Yield.** 6 tasks from the 150 sampled comments (4.0%) and from the 31 qualifying ones.
That is fewer than the 10 that §15.6 requires, so under §15.6 as written the arm is a
screening study only (see D60). Three rejections (NP-10, NP-16, NP-17) depend on pip's
resolver and on the compiler's 30-minute limit, which is an implementation parameter,
not a protocol rule. Seven others follow from rules that cannot yield a runnable
environment: path requirements outside the workspace, generated version modules,
submodules. Whether S10 should admit these is a question for the owner. The accepted
tasks are therefore biased toward small repositories with plain test setups.

**Compiler fixes during the stage**, each with a test that fails on the old code:
* a monorepo package's base is archived as the subtree, so no blob outside the package
  is fetched;
* sdists are built in a private directory of the build user, and exactly one wheel is
  copied back;
* an sdist must satisfy every declaration of its name that applies to Python 3.12;
* every round of sdist builds is followed by a resolution;
* the resolver runs on a Python 3.12 interpreter. pip's `--python-version` does not
  change environment markers, so closures had been resolved for the host's Python 3.13;
* a resolver timeout is a rejection;
* pip's TMPDIR is a work directory that is removed after each run. NP-16's killed
  resolver had left 975,916 temporary directories in /tmp; they were removed;
* the resolver interpreter is checked and recorded in `s10.json`;
* B1's overlay is listed in the index as one manifest hash;
* a test directory whose name ends in "tests" counts for the §17.2 fallback.

Every family processed before a fix was re-run after it, and every re-run reproduced
its earlier outcome. The resolver venv is CPython 3.12.3 with pip 26.3, kept outside
the repository. NP-10 and NP-16 ran before the resolver was recorded, so their
`s10.json` has `environment.resolver` null; their recorded commands show the 3.12
interpreter.

**Records and resources.**
* `data/natural/tasks/NP-xx/s10.json` holds each family's record (git-ignored).
* `data/manifests/natural_tasks_index.json` (new) has 25 rows: 6 passed, 16 rejected and
  3 not built. It holds ids, SHAs, licences and file hashes, with no URL, account,
  local path or repository file path.
* The rejection ledger gains 16 S10 rows.
* Fetches in this stage came to 574.6 MB, and all clones together to 1.06 GB (cap 5 GB).
* After the stage, the images of the rejected families and two superseded images were
  removed. They can be rebuilt from the recorded closures.

### D60. Protocol v0.11: the natural arm's S9 extension, hashed before any further screening
**Protocol v0.11** (`experiments/protocol.md` §19), hashed at 2026-11-21T11:56:28Z: sha256
`535a483f6d2506866a8a7bb31da50cf2271409a14060bf708e891a9cbe8ad6a0`. At that time no comment of the extension had been judged, and no natural
contract, verifier, held-out candidate or label existed.
* S9 is extended to the 534 S8a comments not in the first sample. All of them are
  screened, in ascending comment id, under unchanged S9 rules and caps, by new judges.
* Families are formed over both samples. The first sample's families keep their ids and
  places, new ones are numbered from NP-26, and repositories that already have 2 accepted
  families get no new one.
* S10 and its implementation parameters (D59) are unchanged.
* The size rule of §15.6 applies to both samples together. If the arm still has fewer
  than 10 tasks, the built tasks are reported as per-family exploratory case studies.
* Accepted families may be built before the extension is screened. No natural verifier
  is graded on a held-out candidate before building stops.

The extension was decided after the first sample's S10 yield (D59) was known. It is
disclosed as a post-hoc design change, and it used no verifier outcome on natural data.

### D61. Run fresh-v1: 80 fresh-agent attempts graded; results
**Run.** `fresh-v1`, 2026-11-21, 12:40:35-15:12:56Z, code revision `eb56aec`, harness
`tc-harness/0.3.5`, one invocation:
`tracecontract evaluate tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 --run-id fresh-v1
--strata fresh-v1 --only-strata --conditions initial_plain initial_audited full_plain full_audited
llm_freeform repo_tests reference_check --with-extra-verifiers --repeats 3 --pilot`.
* The extended pre-flight passed first, with no failure, from a clean working tree and
  with no other sandbox container (`eb56aec`).
* 672 pairs: 4 families × 21 candidates (20 attempts and the reference) × 8 verifiers. That is
  the 6 conditions, the reference checks and the independent labeler, each pair graded
  three times. 427 pass and 245 task failures, with no infrastructure outcome. No pair's
  repeats disagreed, so none is unresolved.
* Other agents worked in the working tree during the run, on files the grader does not
  read: no edit under `tasks/` or the harness, and no container besides the grader's.
* The analysis ran from a clean worktree at `cbdcd92`. Its analysis code is unchanged since
  `6d07115`. It ran there because the main working tree held other agents' unfinished
  edits. `analysis.json` records that revision without `+dirty`. `analysis.md`,
  `analysis_sensitivity.md` and `report.html` are identical to the outputs of a first
  analysis run from the main tree.

**Results** (D19 labels, model proposals; each distinct patch once; CS-02-fresh-A-final-1
excluded by the reviewed audit; 29 invalid and 50 valid attempts):

| Condition | FA | FR | FA per family (CS-01, CS-02, CS-03, CS-04) |
| --- | --- | --- | --- |
| C1 initial_plain | 24/29 (0.83) | 13/50 (0.26) | 10/10, 0/2, 4/7, 10/10 |
| C2 initial_audited | 24/29 (0.83) | 13/50 (0.26) | the same as C1 |
| C3 full_plain | 2/29 (0.07) | 0/50 (0.00) | 0/10, 2/2, 0/7, 0/10 |
| C4 full_audited | 2/29 (0.07) | 6/50 (0.12) | as C3; the 6 rejections are all in CS-03 |
| B2 llm_freeform | 2/29 (0.07) | 2/50 (0.04) | as C3 |
| B1 repo_tests | 0/29 (0.00) | 34/50 (0.68) | 0 in every family |

* **Correction-violating attempts.** 27 of the 40 `u1` attempts violate a correction
  requirement. C1 and C2 accept 24 of them; C3, C4 and B2 accept none.
* **The 2 C3/C4/B2 acceptances.** They are the CS-02 `u1` attempts A-u1-4 and A-u1-5, which
  D19 calls invalid without a correction requirement. The independent labeler calls both
  valid.
* **Paired comparisons.** All 14 are null at the protocol's resolution: with 4 families, no
  two-sided exact sign-flip p-value can go below 0.125. C1 against C3 on FA is +0.76, with
  a one-sided p of 0.125 (floor 0.0625).
* **The audit.** It changed no outcome of C1 (C2 equals C1). It added 6 false rejections
  to C4 in CS-03.
* **Oracle-gated view.** C1 and C2 fail CS-01's reference solution. That verifier encodes
  the initial request, which the correction reversed, so it rejects all 10 valid CS-01
  attempts and accepts all 10 invalid ones.
* **Second labeling.** The independent labeler agrees with D19 on 77 of 79 units
  (kappa 0.94). The 2 disagreements are the CS-02 attempts above. Under it, FA is 24/27
  for C1 and C2 and 0/27 for C3, C4 and B2; FR is 15/52 for C1 and 0/52 for C3.
* **Solve rates** (D19): `final` 19/19 (configuration A) and 20/20 (B); `u1` 6/20 (A) and
  5/20 (B). With the correction in the instruction, every attempt of both configurations
  solves its task; these tasks are not hard.
* **Sensitivity view** (§18.1; all 26 automatically flagged attempts excluded): FA 18/21 for
  C1 against 1/21 for C3; FR 9/33 against 0/33. The conclusions are unchanged.

These are automated-pilot results on four controlled families, with model labels. They
are descriptive, not inferential. The fresh attempts are natural negatives and positives,
which no generator wrote. They measure information lost when a task is reconstructed
from the initial request alone, not the skill of an agent that was never told the
correction.

### D62. fresh-v1: independent recomputation, error analysis, and corrections to D58 and §18.2
**Recomputation.** An agent recomputed the run's numbers with its own scripts, without
importing the package. It matches `analysis.json`, `analysis.md`,
`analysis_sensitivity.md` and D61 in 4,763 fields and 3,332 rendered cells.

**Error analysis.** Read-only, from the patches, the verifier tests and the grader's
per-check output; the full write-up is kept for the manuscript.
1. **CS-01: a loud inversion.** C1 and C2 encode the initial request that the correction
   retracted: by default, drop a trailing ".0".
   * They fail the reference on 12 of their 14 checks, pass only the checks of the one
     requirement the correction kept, and accept all 10 `u1` attempts.
   * This gives 10 of C1's 24 false acceptances and 10 of its 13 false rejections.
   * A rule that a verifier must pass its reference would catch it. In the oracle-gated
     view C1 has FA 14/19 and FR 3/40.
   * In CS-03 and CS-04 the loss is silent: C1 passes both references and accepts 14 of
     the 17 correction-violating attempts, against 0 of 17 for C3.
2. **CS-02: two label artefacts.** D19 labels CS-02-fresh-A-u1-4 and -u1-5 invalid only
   through the regression norm.
   * The one failing base test asserts on a private attribute that both attempts
     deliberately removed. Both pass all 28 reference checks and the labeler.
   * So C3, C4 and B2 accept none of the 27 correction-violating attempts. Their FA of
     2/29 under D19 is these two attempts.
   * No CS-02 `u1` attempt violates a correction requirement (0/10).
3. **CS-03: the audit added false rejections.** C4's 6 false rejections that C3 does not
   make come from 2 checks that its single audit revision added.
   * The checks fix the answers of one development attack, and of the reference, to
     edge cases the contracts leave open: contractions, digits and underscores in
     all-caps words.
   * The audit record shows no findings after one iteration and does not show that
     checks were added.
   * On this stratum the audit removed no false acceptance.
4. **B1: the session agent's own tests.** All 34 of B1's false rejections come from the
   40 checks that the session agent added to the reference state's test files. None
   comes from the repository's earlier tests, and none from the environment. The base
   tests alone accept 17 of 29 invalid attempts and reject no valid one; under D19 they
   cannot reject one, since they are the regression norm.

**Corrections.**
* D58 says the 29 invalid `u1` attempts are natural correction-violating negatives. Only
  27 are; the other 2 are the CS-02 attempts of item 2.
* §18.2 says that every attempt's context included the task-list reminders. The CS-04
  audit records them in 16 of its 20 attempts.
* The environment block also named the build session's scratch directory, as a place
  for temporary files; the four audits' notes record this. CS-02-fresh-A-final-1 wrote
  three helper files there and read them back, which is why the reviewed audit excludes
  it. The exclusion reason in `analysis.md`, "a read of forbidden material", is the
  generic text. The attempt opened nothing there but its own files.
* `analysis.md` does not state the number of unresolved pairs (§15.3). It is 0: all 672
  logs hold three runs with identical summaries (D61).
* Audit records:
  * CS-01's `initial_audited` spec names 5 of the 12 failing checks, because the
    message is cut at five.
  * CS-03's `full_audited` record does not show the 2 checks its revision added.

  The recorded files stay as they are. For new audits, the record is to keep every
  failing check and the checks each revision added or removed.

### D63. S9 extension screened (protocol §19.2); families over both samples; decisions before S10 of the new families
**S9 of the extension** (2026-11-21, about 12:45-16:10Z; private records under
`/home/user/ext/aidev-v5-work/s9x_*`; repository manifest
`data/manifests/screening_natural_aidev_s9x.json`).
* The 534 S8a comments not in the first sample were recomputed with
  `scripts/screen_aidev.py`'s own functions, which reproduce the first sample exactly.
  Their pseudonymised texts were made by the same code.
* 134 failed before judging:
  * 65 over the per-repository cap: two repositories, one of them a clone that grew
    past the cap in the first sample's S10 (D59);
  * 56 whose commits could not be fetched: the proxy refused 3 repositories, the same
    3 as in the first sample;
  * 13 with no later commit that changes the commented file.
* Two new configuration-A judges per batch judged the other 400, on diffs to the first
  later commit that touches the file (§16.4).
* 91 qualify: 17.0% of 534 (Wilson 95% interval 14.1% to 20.5%), or 22.8% of the 400
  judged. They come from 42 PRs in 19 repositories.
* 10 disagreements are excluded. Agreement: kappa 0.95 (behaviour or defect), 0.89
  (addressed) and 0.94 (testable offline).
* These are model proposals, not human coding. Clones of both samples total 1.44 GB
  of the 5 GB cap.

**Families** (§19.3; formed by one agent and recomputed independently by another,
with no difference).
* There are 19 new families, NP-26 to NP-44, and 4 reserves, NP-45 to NP-48. Together
  with the first sample's they fill 19 of the 42 open places in 24 repositories.
* The repository of NP-04 and NP-05 already has its 2 accepted families. Its 7 new
  qualifying PRs therefore get no family, and NP-23 to NP-25 stay unbuilt.

**Decisions** (builder defaults, recorded before S10 of the new families):
* **Corrections of first-sample families.** For six first-sample PRs, an extension
  comment that qualifies was created before the comment the family uses as its
  correction. Only NP-05 is affected among the built families. A first-sample family
  keeps the correction it was built with: §19.3 keeps its id and place, and changing a
  built family's correction would mean rebuilding it under another correction after
  S10. The extension's qualifying comments on these PRs are recorded as other
  qualifying comments.
* **Download records.** The extension's download record lists the 57 fetched
  repositories by URL, as the first sample's record does (D50). The owners that act as
  accounts in AIDev are masked as {owner}. No record links a repository to a task,
  comment or person. Whether these URLs stay before publication is the owner's
  decision.
* **A deviation, corrected.** The over-cap clone's 57 comments were failed without
  checking what the existing clone already holds, although §19.2 reuses existing
  clones. For 5 of them, both commits and both file blobs are already on disk, so their
  diff needs no fetch. These 5 are judged under the same rules, by new judges, with no
  fetch. The other 52 still fail: 8 would need a blob fetch, and 44 lack a commit or the
  PR head.
* A repository whose first-sample clone had already been stopped at the cap was cloned
  again in the extension (about 312 MB, then removed). It made no difference to any
  outcome; it is disclosed here.

### D64. The natural-arm recipe, fixed before the first natural agent
This entry fixes the recipe of the natural arm (`natural-pr-v1`; protocol §15.5, §15.6, §19) for every family of
both samples. The templates were hashed at 2026-11-21T17:42:36Z (`check_natural_prompts.py summary`). At that time
`/home/user/nat_ws` did not exist, no natural agent had started, and no natural contract, generated verifier, held-out
candidate or label existed. The recipe was planned as D61; D61 to D63 were written first, so it is D64, and the tools
that cite it as D61 are listed at the end.

**Before the first natural agent.** Deviation (i), which the recipe did not plan, is taken as a builder decision
(decision 17), pending the owner's review: every deviation is logged before its use (D33, D41), and this one changes
six frozen templates. A byte copy of the labeler workflow script was kept under `/home/user/nat_runrec/` before the
first natural agent (sha256 `68599d2f...`, equal to the build session's copy).

**Templates.** Fifteen files under `experiments/prompts/natural/`, in the format `natural-template/1` of
`scripts/check_natural_prompts.py`. Each names its source template in its header and describes every deviation applied.

| Template | Source | Agents | Config | Words kept / source | sha256 |
| --- | --- | --- | --- | --- | --- |
| contract:v1-natural | CONTRACT_PROMPT (generate) | contract:initial_only, contract:full_session | A | 387 / 446 | `7fae39f9d922d6f8790c485042c91ff67eb0dd7fb8213d3feb3ff0f4b6712a2a` |
| testgen:v1-natural | TESTGEN (generate) | C1, C3 and B2 generators | A | 645 / 724 | `9e0ceb0045f98c7c030d1541c46fe691790714f80a2c77f1078c8bd33f53c01f` |
| b3:v1 (new) | TESTGEN (generate) | B3 generator | A | 596 / 675 | `59e4a8a1fe8d437140d73c59575e43b9f42d8968a1248c263cf8ce959dea939a` |
| attack:v1-natural | ATTACK (generate) | development attacks | A | 250 / 348 | `967bb21b0f2ea9b771946f5c755852e3eebea6a54b6bf8eeb1d7a2d9b2cdaa25` |
| alt:v1-natural | ALT (generate) | development alternatives | A | 183 / 284 | `c63d70e0f9d4d3590a9efa81f2c90bcb9b246b01c2425198a76ed9b100a5f678` |
| revise:v1-natural | REVISE (generate) | revisers of C2 and C4 | A | 542 / 629 | `a11f7ed8b9462b2867378f74406d9a6c7671ba0d3b8c30827fd85c8a16ec634e` |
| refcontract:v1 (new) | CONTRACT_PROMPT (generate) | reference-contract drafter | A | 373 / 446 | `18ec756f310046febf591b7cfaf7b98dc6827d756335c182be963be60c56e7ba` |
| refcheck:v1-natural | genPrompt refcheck (held-out) | reference-check writer | A | 383 / 549 | `a6e4a3a3f5fea270cf5f7cd173ef3b4d877cc07081341a7a6c14dfec442bd185` |
| review:v1-natural | reviewPrompt (held-out) | reference-check reviewers | A | 236 / 349 | `74b6f96d03558dd3474ff188887c1498e8ec4f2fbea39b66fc2c8f75538cfeb1` |
| fix:v1-natural | fixPrompt (held-out) | reference-check fixers | A | 346 / 476 | `406ba6bd1b8b8d06a839346ee0336fca682de12ec9185b3d5963756f9f3c665e` |
| labeler:v1-natural | WRITE (labelers) | independent labeler | B | 311 / 344 | `8337564fb8e17b5343cb64bfb54c87151dab60c482dbca5bcd74f89318c187fc` |
| labeler-revise:v1-natural | REVISE (labelers) | its single revision | B | 190 / 231 | `01879af9c4df54cef1e58ae15ba70c63a74398c3adda2d576e385fd54911999e` |
| altimpl:v1-natural | genPrompt alt (held-out) | eval-alt-1, eval-alt-2 | A | 218 / 341 | `b846b9a0ef111df83150626595f71cf2951448c6c725c34b8ed47f4aa7e73f39` |
| nearmiss:v1-natural | genPrompt nm (held-out) | eval-nm-1 to eval-nm-3 | A | 186 / 376 | `691dc52291c286ccc4f36196dedd236879a59cc43c712692982a94280a52d311` |
| mapper:v1-natural | genPrompt mapper (held-out) | mapper:v1, mapper:v1#2 | A | 225 / 265 | `df42bd5bd714516471959b77dac07d4d93edbdb7a5bce5eca0be712d82cd719d` |

The sources are the generate workflow `wf_b796bb4f-1dd` and the held-out workflow `wf_b428f318-391`, exported under
`experiments/prompts/workflows/` (file sha256 `caa60629...` and `9f8d3d64...`; the "sha256 of this export" on each
file's first line is that of the script without that line), and the labeler workflow `wf_5db2f657-fdf` of D55 (file
sha256 `68599d2f...`), which is not exported and lies outside the repository. `check_natural_prompts.py summary`
compares each template with its source word by word: every word outside a marked deviation must be the source's. All
fifteen pass. The two labeler templates were compared against the build session's copy of their source, checked by its
sha256. Over the fifteen, 5,071 of the 6,483 source words are kept; the rest lie in the marked deviations.

**Deviations** (the letters used in the files):
* (a) Paths. The source's task directory, workspaces and working directory (TD, WS, G, R; `base/`) become the agent's
  own workspace under `/home/user/nat_ws/<task>/` (named as in the table of workspaces below), with `repo/` for `base/`.
  The agent writes only there. The CLI is named by its absolute path. Code runs through the workspace's `run_python.sh`
  and `run_tests.sh`, whose container mounts the state at `/repo`. Where the source had the agent copy `base/` and work
  in the copy (ALT's `solution/` with "copy it; do not edit it in place", the attacks' `attacks/a<k>`, the pool's
  `solution/` and `nm<k>`), the agent works in its own `repo/`, the copy the wrappers run, one workspace per state. The
  labelers' "Commands run from <repository>" becomes "Work only in <workspace>".
* (b) Host-run steps. Workspace creation, render-session, make-contract, build-verifier, grade, audit, add-candidate
  and freeze are removed from the prompts; the host runs them (D24). An agent runs only `check-proposals` or
  `lint-tests`, on its own files, and returns what the host records (target ids, one-line descriptions). Steps are
  renumbered. A proposer runs `check-proposals` once and then at most 3 more times. Its fix loop also covers the
  warning that a quote comes from a non-user event (in a thread, the diff hunk): make-contract's acceptance gate counts
  such a quote in an explicit requirement against the contract (`non_user_evidence`), and `check-proposals`, unlike
  make-contract, does not print the gate's verdict. The mappers' files carry the host's configuration label
  (`model:config-A:mapper:v1` and its `#2` form) for the source's `model:claude-code-subagent:mapper:v1`.
* (c) Do-not-read list. The source's items lie in the study repository, which is named whole, with its worktree
  `/home/user/tc_analysis_wt`. Added: `/home/user/ext`, the private run records `/home/user/nat_runrec`, every other
  workspace under `/home/user/nat_ws/`, the Claude session directories (`/tmp/claude-0` and `/root`, where the source
  did not name them) and the network.
* (d) contract:v1's event-id example becomes the rendered format, `[<session id>/issue]`.
* (e) The reviser of C2 and C4 reads the development candidates' graded patches in `devcands/`, does not grade, and
  gets the findings of the host's audit run.
* (f) The host validates the reference checks, three times on the reference and once on the development no-op. Every
  natural family then goes through the review loop of D33 (at most 2 fix rounds), whatever the validation shows. The
  writer, the reviewers and the fixers do not grade. The reviewers get the host's validation (VALIDATION, below).
* (g) The labeler's single revision is told bare names only (§19.8): the check ids of the checks named below, one per
  line, distinct and sorted, with no kind, message or requirement id. The source's revision prompt also named the
  uncovered requirements. That clause goes, and a fixed sentence asks the revision to keep every active requirement
  covered by a check. The renderer refuses any other form.
* (h) Held-out pool. One agent and one workspace per candidate. Three near misses, each given its target requirement by
  the host (decision 14). A near miss whose target an earlier near miss of the family already has is rendered as the
  variant shared-target: one fixed sentence says that another near miss violates the same requirement and asks for a
  less obvious mistake. No pool agent is given another's output, and the five run in parallel. There is no
  repository-test step for near misses and no sentence about doing them one at a time; instead a sentence forbids
  running the repository's tests, which `run_python.sh` could run.
* (i) The owner-context line of the held-out workflow's preambles (PRE's and the mapper's) is left out of the six
  templates that use them. It states the owner's standing instruction and that nothing needs the owner's approval;
  the mapper's also says that the owner's latest message asks for the work to continue. A template fixed now cannot
  vouch for these when its agents run, and no natural prompt states the owner's instructions. PRE's exported line is
  also redacted; the mapper's is not. (i) is a builder decision, pending the owner's review (decision 17).
* (j) b3:v1 (new): TESTGEN with the B3 inputs (`session_first_prompt.txt` and `reference.diff`, no contract), the
  labels D1, D2, ... and the sentence "Tests that pass on the unchanged base or fail on the reference are removed."
* (k) refcontract:v1 (new): the drafter reads the rendered thread, `reference.diff` and `addressing.diff`.
  * `reference.diff` goes beyond the inputs that §15.6 names (the issue, the thread and the addressing diff). It adds
    the part of the change made before the review, which the issue's requirements concern.
  * `introduced_at` is the issue, the review comment or a reply, and quotes come only from those events.
  * A requirement that only the diffs support is inferred, with a rationale that names what in the diffs supports it,
    and it is introduced at the issue, never at the comment or a reply. So no requirement introduced at the correction
    rests on the diffs alone.
  * At least one scored change requirement is introduced at the correction, with a quote from it, or the drafter says
    why not.

Under (a), the labeler revision's "run lint-tests" names the CLI by its absolute path. The source's revision prompt
named no path, and the natural-agent audit allows the CLI only by its absolute path.

**Prompts as sent.** The host renders each prompt with `check_natural_prompts.py render` (template, variant, values)
and passes it unchanged. Its sha256 is the run's `prompt_sha256`: `scripts/agent_run_record.py` hashes the computed
task the same way. `render --verify` checks a sent prompt against the rendering, and `--record` a generation record.
* The host's values: TASK; WS; SESSION_ID; PYTHONPATH (the task's candidate path in the grader, under `/work`); PYPATH
  (the wrappers' path, under `/repo`); TESTS (the base-test subset of `s10.json`, as pytest arguments); TARGET (near
  misses); ITER and FINDINGS (revisers); VALIDATION (reviewers); ISSUES (fixers); FAILING (the labeler revision).
* Their forms, each checked by the renderer. A check id is the grader's, the pytest node id
  (`test_<module>.py::test_<name>`).
  * FINDINGS: the audit's findings, each as its code and message only (the source's audit schema), serialised as
    `json.dumps(..., indent=1, ensure_ascii=False)`, the form of the source's `JSON.stringify(findings, null, 1)`.
  * ISSUES: the review's issues with the review schema's five keys in its order, as compact JSON, the form of the
    source's `JSON.stringify(review.issues)`.
  * VALIDATION: three lines, `reference, 3 repeats: <outcome>, <outcome>, <outcome>`, `dev no-op: <outcome>` and
    `checks failing on the reference: ...`, the check ids of the checks failed or in error in any repeat, sorted and
    joined by ", ", or `none`.
  * FAILING: check ids, one per line, sorted and distinct.
* The renderer refuses a value that does not fit its placeholder, a workspace outside `/home/user/nat_ws/<task>/`, and
  a value that names a path under `/home/user/nat_runrec` or a held-out candidate (`eval-alt-<k>`, `eval-nm-<k>`,
  `pre-review`; the workspace itself is exempt). It also refuses a prompt that names a path under `data/natural/`, a
  session-local path, a held-out candidate id, a model identifier or tier name, or a CLI call outside the audit's
  allowlist. A host value is data, never template text.
* A template changed after this entry is a new version, logged before its first use (D33, D41).

**Rendering.** The PR-thread renderer of WP-B (`41210e5`) is fixed: banner sha256
`8b6b4cb4de25d09e6d66c5789af95b04a5cb2e19eb23b4e0d4f1ff13f93dd055`, block headers sha256
`90706f6ab08c8ad8b93ff18536c776a8555d914530169cbbb6e21a6cf9db871d` (the canonical JSON of the five headers;
`check_natural_prompts.py rendering`), session-events format `tracecontract/session-events/v1`. The review comment
and the replies are labelled USER, so contract:v1's "as stated by the USER" applies to them. For each family, the
sha256 of its `session.txt`, `session_first_prompt.txt` and `reference.diff` is logged before its proposers start, as
D56 did for the instructions.

**Workspaces and audit entries.** `scripts/make_agent_workspace.py` (`31f32d6`) makes every workspace as
`/home/user/nat_ws/<task>/<name>`, from `--role` and `--name`. Each agent's entry in `labels/generator_audit.json` is
named after its workspace, so these are also the entries the pre-flight requires (`NATURAL_AUDIT_ROLES` in
`scripts/preflight_final_run.py`).

| Agent | Template (variant) | `--role` | Workspace and audit entry | Required |
| --- | --- | --- | --- | --- |
| contract:initial_only, contract:full_session | contract:v1-natural (initial_only, full_session) | contract-initial, contract-full | contract-initial, contract-full | yes |
| testgen:initial_plain, :full_plain, :llm_freeform | testgen:v1-natural | testgen-initial, testgen-full, freeform | testgen-initial, testgen-full, freeform | yes |
| testgen:diff_derived | b3:v1 | diff-derived | diff-derived | yes |
| attack:initial_only, attack:full_session | attack:v1-natural | attack-initial, attack-full | attack-initial, attack-full (each a group of workspaces a1 to a4) | yes |
| alt:initial_only, alt:full_session | alt:v1-natural | alt-initial, alt-full | alt-initial, alt-full | yes |
| revise:initial_audited:<i>, revise:full_audited:<i> | revise:v1-natural (initial_audited, full_audited) | reviser-initial, reviser-full | revise-initial-<i>, revise-full-<i> | one per revision the audit record counts |
| refcontract:<task> | refcontract:v1 | refcontract | refcontract | yes |
| refcheck:<task> | refcheck:v1-natural | refcheck | refcheck | yes |
| review:<task>:<r> | review:v1-natural | refcheck-review | refcheck-review-<r> | at least one |
| fix:<task>:<r> | fix:v1-natural | refcheck-review | refcheck-fix-<r> | checked when present |
| labeler:<task> | labeler:v1-natural | labeler | labeler | yes |
| labeler-revise:<task> | labeler-revise:v1-natural | labeler, with `--tests-from` | labeler-revision | when `status.json` records round 2 |
| eval-alt-1, eval-alt-2 | altimpl:v1-natural (eval-alt-1, eval-alt-2) | alternative | eval-alt-1, eval-alt-2 | yes |
| eval-nm-1 to eval-nm-3 | nearmiss:v1-natural (own-target, shared-target) | near-miss | eval-nm-1, eval-nm-2, eval-nm-3 | yes |
| mapper:v1, mapper:v1#2 | mapper:v1-natural (mapper-1, mapper-2) | mapper | mapper-1, mapper-2 | yes |

A natural near miss gets `run_python.sh` only, and the labeler workspaces are made without `--image`, so they hold no
wrapper. The templates name only files that these roles write.

**Order per family and freeze points.** The build session runs every host step (D24). Each phase ends with an index
commit, and the commit times are the order record.
* F0 (S10): base manifest, pins, image id and PR record. F2: this entry, and the family's rendered-input hashes.
* P0: validate-task, the PR record, the image id, and B1 frozen (F1; done for the six accepted families in `7f0501f`).
* P1: the two contract proposers; make-contract by the host (F3).
* P2: the C1, C3 and B2 generators, the B3 generator, four development attacks and one development alternative per
  variant. C1, C3 and B2 are built and frozen at once (F4).
* P3: C2 and C4 start as copies of C1 and C3. The host runs audit:v1, with 0 to 3 revisers per verifier, and freezes
  them, also when the audit still fails after 3 revisions (D27). B3: per-test selection (three single grades on the
  reference, one on the development no-op), rebuild, confirmation and freeze, or "B3 unavailable" (F4).
* P4: the reference contract, drafted after P3, so no generator saw it (F5).
* P5: the reference checks with the review loop, and the independent labeler with at most one revision (next
  paragraph). Both are frozen, with their status records (F6).
* P6: the near-miss targets (decision 14), then the held-out pool, only after P3 and P5: two alternatives and three
  near misses, one agent and workspace each, in parallel (F7: each candidate's generation `started_at` is later than
  every F4 and F6 `frozen_at`).
* P7: two mappers, duplicates and audits.
* F8, after building stops (§19.5): D19 labels, the protocol hash and the pre-flight; then the one run
  `natural-pr-v1` (§19.7).

**Validation of the reference checks and of the labeler (P5).** Each grade here is a single grade (`tracecontract grade`
without `--repeats`: a grade with repeats keeps only its last run's per-check statuses). A check fails in a grade when
its status is failed or error.
* Reference checks.
  * After the writer, and after each fix round, the host rebuilds them and grades them three times on the reference and
    once on the development no-op.
  * The review loop runs as in D33: a review, then, while its verdict is needs_fix and fewer than 2 fix rounds have
    run, a fix round and a new review. After the loop the checks are frozen, whatever the last verdict.
  * They are usable when, in the last validation, the reference passes in all three repeats and the no-op's outcome is
    a task failure. Otherwise they are unusable: D19 then has no first source for the family, so each of its D19
    proposals is ambiguous (a missing decision, D19).
  * The host writes `verifiers/reference_check/status.json`: status (usable or unusable), fix rounds and reasons.
    `scripts/propose_labels.py` and the pre-flight are to read it before any natural label is proposed; neither does
    yet. The family stays in `natural-pr-v1`: its source-evidence estimand and its second labeling do not depend on
    the reference checks.
* Labeler. The host builds it and grades it three times on the reference and three times on the development no-op.
  * A check misses the change when CHECK_REQUIREMENTS maps it to a change requirement of the reference contract and it
    passes on the no-op in some repeat. A change requirement is detected when a check mapped to it fails on the no-op
    in all three repeats.
  * The labeler is usable when the reference passes in all three repeats and every change requirement is detected:
    §15.5 says it "must pass on the reference and fail on the no-op for every requirement the task changes". This is
    stricter than D55's coordinator, which marked unusable only a labeler that failed on the reference; D55's four
    labelers met both conditions.
  * A labeler that is not usable as written gets its one revision if at least one check can be named. FAILING then
    holds the checks that failed on the reference in some repeat and the checks that miss the change. A change
    requirement with no check mapped to it cannot be named (§19.8), so when it is the only problem, no revision runs.
  * After a revision the host grades the labeler again in the same way. `status.json` records the status, the round (1
    as written, 2 after the revision) and the reasons, and the labeler is frozen. An unusable labeler is left out of the
    second labeling and reported (§15.5).

**Agents.**
* Configuration A (the session's default model) for every role except the labeler writer and its revision, which are
  configuration B (the smallest tier the agent tool offers). Model identifiers stay in the private run records.
* Tools: Read, Write, Edit, Glob, Grep and Bash. No WebFetch, WebSearch, task tools or agent spawning, where the agent
  tool allows the restriction; where it does not, the run's tool set is disclosed.
* Harness context: no task list of the build session in an agent's context, where the agent tool allows it (§18.3);
  otherwise it is disclosed as in §18.2.
* Absolute paths only, and one new workspace per run.
* Budgets as the templates set them: 6 to 14 tests per generator, 6 to 16 per reviser, 8 to 20 reference checks, 4
  attacks per variant, up to 4 runs of `check-proposals` per proposer (a first run and at most 3 more), 3 revisions
  per audited verifier, 2 fix rounds of the reference checks and 1 labeler revision. There is no wall-time limit;
  turns, tool calls and wall time are recorded for every run.
* Re-run rule: a generator run that registers nothing (no proposals, no test file, an unchanged state) is re-run once,
  in a new workspace, with the same template and the same values except WS (so its prompt has another sha256), and the
  re-run is recorded. Nothing is regenerated because of a check or grade outcome.
* A contract whose explicit requirement still quotes a non-user event after its proposer's runs is recorded as it is.
  The acceptance gate's reason (`non_user_evidence`) is reported for the family, and the run, an automated pilot,
  grades the family as it is.

**Generation records.** Every contract, verifier and constructed candidate carries one, made by
`scripts/agent_run_record.py` from the run's transcript: the configuration label, the prompt sha256, start and end,
turns, tool calls, wall time and a session-relative pointer to the private run record. No model identifier. An
audited verifier's record combines its generator and its revisers (`--combine`). A pool candidate's `started_at` is
the evidence of the freeze order.

**Audits.** Every natural agent's transcript gets the natural-agent:v1 profile: the fresh-attempt profile over tool
inputs and tool outputs, with the CLI allowlist (`<repo>/.venv/bin/tracecontract lint-tests|check-proposals` on the
agent's own files), the network rule and the tool set. The labeler writers and their revisions also get the D58
labeler profile, parametrised by task directory and snapshot root. Every flag is read in the transcript and assessed
in writing, with the categories of §18.1 applied by analogy. The records go to
`data/natural/tasks/<id>/labels/generator_audit.json`, one entry per workspace of the table above; only counts and
verdicts go into the index. A near-miss generator whose transcript shows a run of the repository's tests on its state
(through `run_python.sh -m pytest` or otherwise) is not excluded, since it read nothing outside its workspace. The run
is assessed in writing in its entry and disclosed with the family's B1 results, since the near miss could then have
been fitted to B1's tests.

**Retention.** Private run records go to `/home/user/nat_runrec/<task>/`. A byte copy of the labeler workflow script,
the source of the two labeler templates (sha256 `68599d2f...`), was kept under `/home/user/nat_runrec/` before the
first natural agent. Its only other copy lies in the build session's directory, and an export of it would be redacted
(it names a session-local path and the agents' model option), so the export would not hash to the templates'
`source-sha256`. `check_natural_prompts.py summary --source-dir` with that directory compares the two templates with
it. `/home/user/nat_ws` and `/home/user/nat_runrec` are archived into the sealed directory after the run, as in D50,
and before any later fresh-agent round.

**Decisions.** These are builder defaults. The owner may change any of them before the first natural agent; a change
after that is a deviation, logged before its use (D33, D41).
1. Construct. A PR reviewer's comment is treated as the correction, and the reviewer is usually not the requester.
   The paper reports this as a construct difference from in-session user corrections.
2. Publication. Thread-derived material (contracts, generated tests, candidates, rendered sessions, raw results,
   reports) stays under `data/natural/`. Only ids, outcomes, counts and hashes are committed.
3. B1. §17.2 is kept as hashed, with no amendment. Disclosed: B1 equals the D19 regression norm in NP-03, NP-05 and
   NP-20, and in part in NP-19. The held-out alternatives run the base-test subset (TESTS) with `run_tests.sh`; in
   NP-03, NP-05 and NP-20 its files are B1's own, so these alternatives are developed against B1's tests, as the
   controlled alternatives ran the repository's tests. TESTS can name the repository's package (NP-03). The prompts
   stay in the private run records, and the natural export of prompts withholds one that names a natural repository
   (`export_prompts.py --natural`).
4. Second labeling. A labeler pass on a `natural_pre_review` state counts as ambiguous, which mirrors D19's natural
   rule.
5. Freezing. §15.5's rule for natural tasks reads "before any generated held-out candidate exists". The pre-review
   state has existed since S10, and no labeler writer can access it.
6. B3. Per-test selection: a kept test passes on the reference in three single grades and fails (failed or error) on
   the development no-op (`scripts/select_b3_tests.py`). §19.7 lists what is graded before building stops: the audit
   loops (development candidates), and the reference checks and the labeler (reference and no-op). This entry reads it
   as allowing B3's selection grades too: they grade only the reference and the development no-op, and §15.6 needs
   them (B3's tests must fail on the base and pass on the reference). A family left with no test has B3 unavailable.
7. D19 for natural families uses 3 repeats. Repeats that disagree are a missing decision, so the label is ambiguous.
8. There are no human labels, and no review packet is prepared now.
9. Provenance eligibility stays `pending_review`, so every natural evaluation is an automated pilot (`--pilot`).
10. No sensitivity view clustered by repository while the arm is in case-study mode (below 10 tasks). With 10 or more
    tasks, one exploratory view clustered by repository is reported.
11. Network. It is enforced by the tool set where the agent tool allows it, and by the natural-agent audit's network
    rule with a written reading of every flag.
12. Harness. The image smoke test passed in all six images (2026-11-21T15:21:27-15:24:25Z, `tc-harness/0.3.5`; record
    sha256 `333c2671...`, kept with the private run records): FX-01's reference passed and FX-01-wrong was a task
    failure, three repeats each, under the FX-01 verifier and a probe verifier. So the harness is not changed.
13. Retention: as above.
14. Near-miss targets, fixed by the host from the frozen reference contract before P6. A correction requirement is a
    scored, active requirement introduced at the review comment or a reply (as `contract.correction_event_ids` and the
    pre-flight read them); under (k), none rests on the diffs alone. Requirements are taken in the contract's order,
    change requirements first.
    * nm-1 and nm-2 take the first two correction requirements; if there is only one, both take it.
    * nm-3 takes the first other scored active requirement (each is introduced at the issue). If there is none, it
      takes the next correction requirement not yet taken, and failing that nm-1's.
    * A near miss whose target an earlier near miss already has is the variant shared-target (deviation h).
    * If the reference contract has no correction requirement (the drafter says why), §15.6's "at least two of which
      target the correction" cannot hold. nm-1 to nm-3 then take the scored active requirements by the same order and
      reuse rule. The family still enters `natural-pr-v1` (§19.7): the first estimand of §15.6, the pre-review
      acceptance under the source-evidence label, rests on the reviewer's request, the addressing commit and the S9
      agreement, not on the reference contract. Its tables say that the reference contract does not observe the
      correction and that no near miss targets it; its pre-review state is ambiguous for D19 if the reference checks
      pass it (§15.6). The pre-flight fails such a family as it stands (fewer than 2 near misses on a correction
      requirement); before the run it is to report the case as a note citing this entry.
    * A reference contract with no scored active requirement stops the family at P4, and the owner decides.
15. Advisory construction checks are not run for natural families; §15.6 does not require them.
16. Owner masking through the GitHub account type is deferred, since nothing thread-derived is published.
17. Deviation (i). The owner-context line is left out of the six templates that carry it. It asserts the owner's
    standing instruction and approval, which a template fixed now cannot vouch for when its agents run. Leaving it out
    changes no task instruction, input or output. If the owner restores it, the six templates are new versions,
    hashed in a new entry before their next use.

**Differences from the controlled recipe, disclosed.**
* The natural labeler reads the workspace's rendering of the reference contract (`contract.json`, with the active
  scored requirements: id, kind, statement, observable and the user turn that introduced each; and `instruction.md`).
  The controlled labelers read the stored contract file. The natural labeler sees no evidence quotes and no unscored
  requirement.
* The natural labeler reads excerpts of the harness module and of the verifier module (their docstrings, the harness's
  public API and the lint code, copied verbatim), where the controlled labelers read the whole files.
* The labeler revision is told check ids only, without the kinds and the uncovered requirements that D55's coordinator
  gave (§19.8, D58); a labeler that does not detect every change requirement on the no-op is unusable.
* The reference checks are validated by the host and reviewed for every family (D33 did so for CS-02 only), and get a
  status record.
* The two mappers' prompts differ only in the workspace and the mapper label. Both carry D41's sentence on
  contradiction claims, which the frozen held-out template already holds.
* Near misses: one agent each, with targets given by the host, and one fixed sentence for a near miss that shares its
  target (deviation h).
* The owner-context line is left out (deviation i).

**References to this entry.** The recipe was planned as D61, and these files cite it so:
* `src/tracecontract/analysis.py`: `NATURAL_DECISION`, which the natural analysis writes into its rule texts;
* `scripts/propose_labels.py`: its docstring, its refusals and the rule it writes into `labels/proposed_labels.json`
  ("repeats: D61");
* the docstrings of `scripts/select_b3_tests.py` and `scripts/agent_run_record.py`;
* `tests/test_natural_labels.py`, which expects "(D61)" in a refusal.

`tests/test_preflight_natural.py` expects the pre-flight to cite no entry after D60 until this one is numbered. D61 is
the fresh-v1 run. These citations are to name D64 before any natural label is proposed or any natural analysis is run;
none exists yet.

### D65. F2 for the six accepted families: rendered inputs and proposer prompts, logged before the first proposer; host coordinators, agent options and the order record
This entry is F2 of D64 for NP-03, NP-04, NP-05, NP-18, NP-19 and NP-20, the six accepted families of the first sample.
It is committed before any of their contract proposers starts. At this commit no natural agent has started: the build
session's workflows have run host steps only (workspaces and rendering), and no natural contract, generated verifier,
held-out candidate or label exists.

**Rendered inputs.** The sha256 of the bytes of each family's `session.txt` (as the contract-full workspace holds it),
`session_first_prompt.txt` (the contract-initial workspace's) and `reference.diff`. No workspace that holds
`reference.diff` can be built before the contracts exist, since the testgen roles read one, so it was computed with
`scripts/make_agent_workspace.py`'s own functions: the reference candidate's patch through `filter_patch` with the
default protected set, written as UTF-8 text, as the tool writes it. Before the P2 prompts are rendered, the host checks
every P2 workspace that holds a `reference.diff` against this table; a mismatch stops the family.

| Family | `session.txt` | `session_first_prompt.txt` | `reference.diff` |
| --- | --- | --- | --- |
| NP-03 | `8d351bd47f121050ced92499d5247093ade676e11074c52c21851475c51b4f12` | `17f6fdd9dbfabaa032d436bac995b7767718631abd7acc50b3fb4a00ee180465` | `6e6ee6cf5f141c89700bcfac56f3149c08bbab353c2028ba58a93e14b1f8cba7` |
| NP-04 | `a67d895cd9cbbf27e90b817f2e8242d006ce2c4f9b9f1d8c861dca0a4bc82c30` | `be0dcd5c618d1f28d3cd04c60eb834ccb9fc6f6335b5425df8662659c51fd752` | `f724cba41a738440c28cff5ee28fd235416013f1a6d4bf4677b4187d2aaee2e1` |
| NP-05 | `1b09f4beea4c9bab2fa768040acdd9bd0c86b508270be477af5720792bea3f04` | `7680f5b2543972126f736cb3f302917cc5695888e82bdda25ae1c5b9908549e9` | `8941435653380e403f2833faffb8671dcbf2a8c9da3e213086760c4e6b6ff679` |
| NP-18 | `735dc4d0de95b3445697055b55cddcbd00e27746021628edc4a6032b3f0e5ca8` | `50e6f80ca39e0ba12b1c8dfbf3bad13bf4aa44394623a377a13561c883ac8ddc` | `c31d5050f77af7a4d9cb60b894a0817a77b7d2ad589e05930d5fa74143441b0b` |
| NP-19 | `052057237e7f6040614bbfd3182297e7b5bda1ff3245bc2e4932b06c6599a07a` | `1347bf4c406011e49ae9d8d2029e8444ef3182a3639e57e7f0a6f97693357911` | `ce8b36eaad377a444b09ffd50dcab5f9922803829ac3a1dac8818865e9b82316` |
| NP-20 | `2a4cf8d2f695f08362ff9096114780a41481d361db5dc8b8a99c1edb37817e59` | `ebc1e861614074409c4a84752e3883fa7c97763bff66ba571e6ca5965561ba53` | `9f52df4a830579dae1171a9d6390980fbfeef6fbc398f0e8b3b4b1433eaea4a4` |

Sizes in bytes, in the same order: NP-03 4,066, 645 and 14,826; NP-04 1,365, 434 and 1,471; NP-05 6,758, 1,800 and
6,547; NP-18 3,170, 2,146 and 1,765; NP-19 3,166, 2,149 and 44,300; NP-20 1,920, 1,045 and 7,500. The hashes are of the
bytes. NP-18's `session.txt` holds 3 CRLF line ends, all in the review comment, and NP-19's session texts hold 54
(`session.txt`) and 52 (`session_first_prompt.txt`), so a read that normalises line ends does not reproduce them. A
quote copied across such a line end is an exact substring only with its carriage return; check-proposals reports one
that is not, and the proposer's fix loop covers it.

**Proposer prompts.** contract:v1-natural (sha256 `7fae39f9...`, D64), rendered with its only host values: TASK, WS
(the proposer's workspace) and SESSION_ID (the session id of `session.json`). The sha256 of each prompt as it will be
sent:

| Family | contract-initial (initial_only) | contract-full (full_session) |
| --- | --- | --- |
| NP-03 | `8e9d5ca09c4e797d5c4af5b1e7d01e3630c08ae47ed66827c013af13cfb34d17` | `3870fb21307daf7ac991a2f13ae8ec6b8ff3371d5a25e90668fa98ec8257b5bb` |
| NP-04 | `3eecae0149b32a535e7d335e50297ec04135492fe0ddbcfef0d5158deebfdcb0` | `723226b015e0830bdc5da32a8cabe1d6c855227b30108a3761acefa38d7273d4` |
| NP-05 | `5069a7c14c530d00a404fac53b5d89cd04dd8f7edd0c2913519006811de814dc` | `7e8f53fbe341bba5f131ded0975362b1dc9848879b0f655c2948a777ebc9ae7b` |
| NP-18 | `d216e3b8ef6f817e560e3a3c129d91db80c12ec2c7be3e8593a54f9686196b5e` | `7fc926971932aa8aad41c66d0e677f8421991968226442925ae0323d98f85809` |
| NP-19 | `f7a4a050e313a46de4bc2f355b50c325e2284b70f3f12320274d5bc82421b936` | `c2e8816b9d32d21b1b784c067adfd89c6a8af799c8fe8aceb2a4b67e1bd7dc1a` |
| NP-20 | `fcde7b380645a1fe968e3d70f7f9f2fe16a59e93cd8d47373f3f177a26b9d916` | `6935adcfa5a71beecf4f8101af179342bee794b84554c52d6b10b31bc3e546c3` |

The prompts are kept with the private run records.

**Checked by the build session.** The coordinators' reports were not taken on trust. The build session recomputed the
18 input hashes from the workspace files and the task data, with the tool's functions; ran `render --verify` on the 12
saved prompts (all equal); and checked that the 12 workspaces hold only `manifest.json`, an empty `scratch/`, the
session file and `session_events.json`.

**P1 preparation.** One host coordinator per family (next paragraph; two for NP-19, below) built the two proposer
workspaces, computed the inputs above and rendered the two prompts, finishing at 18:41Z.
* Each host log has back-filled entries, marked as such: read-only inspection run before the log existed, and shell
  pieces run outside the logging wrapper.
* NP-19's first preparation was stopped by an interrupt of the build session's workflows. Its partial records were set
  aside in the private run records and the step was redone from the start. NP-20's coordinator read the tail of that
  set-aside host log to follow the same procedure, and says so in its own log.
* One directory listing in NP-19's log caught a held-out candidate's file name (another family's pre-review state),
  written by the S10 step of the S9 extension, which was running at the same time. The coordinator replaced the name
  with a placeholder and logged the redaction.
* None of this reaches a generator: the prompts and workspaces are as checked above.

**Host coordinators.** D64 gives every host step to the build session (D24). They are run by host coordinators:
subagents of the build session, in configuration A, one per step, inside one workflow per family and phase.
* A coordinator runs only the repository's CLI and scripts, and shell commands on files. It writes no generated content
  (requirement, test, contract, state or candidate), never repairs a generator's output, writes nothing under
  `data/manifests/`, and never commits or pushes.
* It logs each command as it runs to the family's host log in the private run records (time, command, exit code, short
  output). An entry added afterwards is marked as such. It keeps its helper scripts with the family's run records, and
  reads only its own family's task directory, workspaces and run records, besides the repository's code and documents.
* Values taken from an agent's run, such as a review's issues, a near miss's description or a mapping file, are read
  from the run's transcript or workspace by a script, never retyped.
* The generators are separate agents, started by the workflow, not by a coordinator. A coordinator returns each prompt
  as the renderer printed it, with its sha256. The workflow computes the sha256 of the text it is about to send (UTF-8
  bytes; a plain implementation in the script, tested against a standard one) and sends it only if the two agree. On a
  mismatch it asks the coordinator once more, then stops the step. The coordinator of the next step checks the first
  message of the generator's transcript with `render --verify` before making its generation record. So no
  coordinator's context reaches a generator, and every prompt is checked twice.
* Coordinators can read the study repository and the private run records. Generators cannot (deviation c), and their
  audits check it.

**Agent options, as the source workflows set them.** D64 fixes the templates, not the agent options, which follow each
template's source workflow.
* Roles from the generate workflow run as the default workflow agent, with no output schema, as `wf_b796bb4f-1dd` ran
  them: the contract proposers, the C1, C3, B2 and B3 generators, the attacks, the development alternatives, the
  revisers and the reference-contract drafter (refcontract:v1 and b3:v1 are new templates from that workflow's
  CONTRACT_PROMPT and TESTGEN).
* Roles from the held-out workflow run with agent type general-purpose, as `wf_b428f318-391` ran them: the
  reference-check writer, reviewers and fixers, the pool's alternatives and near misses, and the mappers.
  * The reviewers have the source's review schema (verdict, issues, coverage, validation), which the review template's
    header names. The workflow reads the verdict from it, and the coordinator takes ISSUES from the review's structured
    output in the transcript.
  * The source's generation schema asks for the candidates an agent registered. Under deviation (b) the host registers
    them and the templates ask for a text answer, so those roles have no schema.
* The labeler writer and its revision run as the default workflow agent in configuration B, as the labeler workflow
  `wf_5db2f657-fdf` ran them.
* Configuration B is the smallest model tier the workflow agent tool offers; configuration A is the session's default
  model.
* A workflow runs at most two agents at a time on this machine. The five pool agents of P6 are started together and run
  at most two at once. None is given another's output, which is what D64's "in parallel" requires.

**Harness context and tools (§18.3, D64).** The build session's task list was emptied before this commit, so no task
title reaches a natural agent's context. The workflow agent tool offers no per-call tool restriction. A custom agent type
would give the generators a system prompt the controlled generators did not have, so none is used. Each natural agent
therefore has its agent type's tools, as the controlled agents of the same source had, and the natural-agent audit reads
every network use and tool call (decision 11). An environment block naming the study repository as the working
directory stays in every agent's context, as §18.2 discloses for fresh-v1.

**Deviation (i) and the owner's review.** Three records disagreed on deviation (i):
* D64 takes it as a builder decision, pending the owner's review (decision 17).
* The templates' README, as committed in `a86c2a0`, said it holds only once the owner has accepted it, before the first
  natural agent starts. `79a2335` brought the README in line with D64.
* The headers of the six templates that carry (i) say it holds only once the owner has accepted it. The headers are
  comments: they are hashed with the template, but no rendered prompt contains them.

NP-04's coordinator read the README before `79a2335` and asked that the owner's acceptance be confirmed before the first
proposer. It is not on record: the owner has not reviewed (i), or the other builder decisions of D64. D64 is the record,
so its decision 17 holds, and this entry supersedes the six headers' sentence; the templates are not changed, so their
D64 hashes stand. The proposers are not affected either way, since contract:v1-natural carries no deviation (i). The six
templates that do carry it are first used at P5. If the owner restores the line before then, they become new versions,
hashed in a new entry before their first use. After that, a change is a deviation logged before its use (D64,
Decisions).

**The order record.** D64 ends each phase with an index commit, and the commit times are the order record. The committed
index (`data/manifests/natural_tasks_index.json`) is being rewritten, uncommitted, by the S10 step of the S9 extension,
with code not yet committed either, so an index commit at a phase end would carry that work half done. Until that work
is committed, the commit at a phase end is of a log instead.
* `scripts/record_phase_end.py` appends one line per family and phase to `data/manifests/natural_phase_ends.jsonl`. The
  line holds the family's task directory in the index's own form (`natural_pr.file_hashes`, which the S10 work does not
  change), its verifiers with frozen and frozen_at, its contracts and its candidates: ids, hashes, counts and times only.
* The builder commits that file alone after each phase of each family. The family's next phase starts only after that
  commit.
* Before P6 (F7), the commit recording P5's end is also pushed. So each family's frozen reference checks and labeler are
  published before any held-out candidate of it exists.
* The index itself is committed with the S10 work, and again after P7. Within a phase, the generation records
  (started_at, ended_at), the verifiers' frozen_at and the host logs give the order.
* Each phase is one workflow: preparation (the workspaces and prompts of the phase), the generators, then registration,
  with the loops of P3 and P5 inside their phase. A re-run's workspace and label carry the suffix `-r2`, so that its run
  id is unique.

### D66. S9 extension corrected without a fetch; the build stops at a usage limit; unfinished packages kept as patches; the manuscript rebuilt around fresh-v1
**S9 correction (protocol §19.2; corrects D63).** Of the comments that D63 left unjudged as over the caps, 5 had every
object their diff needs already in the bare clones.
* A step checked this without any fetch: a temporary view of each clone with no promisor remote and no remote, its
  objects reached through alternates, transports disabled and lazy fetching off. Git's trace shows no child process, and
  the clones are unchanged (paths, sizes, modification times and modes equal a baseline taken first).
* The 5 were batched (batch 17) with the extension's own diff code. Two new configuration-A judges, with the extension's
  templates, fail all 5 as asking for no behaviour change or defect fix, and agree on each. So the correction adds no
  qualifying comment and no PR: the families NP-26 to NP-44 and the reserves NP-45 to NP-48 keep their ids, PRs and
  corrections.
* Corrected extension counts: 405 judged (D63: 400), 10 disagreements, 433 failed. Before judging, 129 fail (D63: 134):
  59 over the caps (65), 56 not fetchable and 14 with no later commit (13). D63's "44 lack a commit or the PR head" reads:
  43 lack both the reviewed commit and the PR head ref, and 1 fails criterion 2 (no later commit changes the commented
  file). 91 of 534 comments qualify (17.0%), 91 of the 405 judged (22.5%, Wilson 18.7% to 26.8%; D63 gave 22.8%). κ is
  0.9535, 0.893 and 0.9371. Both samples together hold 122 qualifying comments on 55 PRs.
* D63 also says that only NP-05 is affected among the built families. The first-sample PRs with a qualifying extension
  comment made before their correction are NP-05, NP-09, NP-10, NP-11, NP-24 and NP-25; NP-09 to NP-11 were built at S10
  and rejected. NP-05 is the only accepted one, and the plan is unaffected, since first-sample families keep their
  corrections.
* Records: `screening_natural_aidev_s9x.json` (aggregated again); `rejection_ledger.json` (6 rows change their reasons;
  550 S9 rows and 16 S10 rows); `natural_tasks_index.json` (48 rows: 6 passed, 16 rejected, 26 not built; 6 at S11). The
  index writer (`natural_pr.write_natural_index`) now records both samples' S9 outcome in the index's header
  (`s9_complete`, which the pre-flight's stop rule reads, §19.5), and gives a rejected family's place only to a reserve of
  its own repository and its own sample (§17.3, §19.3 as D63 reads it). No row has `replaced_by`.
* An independent read-only check confirmed the plan and the privacy of the five changed files.

**The build stops at a usage limit.** At about 18:50Z on 2026-11-21 the build session's agents reached the account's
weekly usage limit, which resets on 2026-11-25 at 07:00Z.
* The S10 step of the extension had started and was stopped. It left 10 compiled task directories (NP-26 to NP-35)
  under the git-ignored `data/natural/tasks/`, without their S10 outcome. The index does not record them, and they are to
  be built again from the start.
* The natural recipe (D64) has not started: no natural agent has run. F2 (D65) stands, and the six families' workspaces
  and proposer prompts are ready.
* The owner then asked the build session to wrap up. The natural arm is left at F2, with its results pending.

**Unfinished packages kept as patches.** Two code packages for the natural arm were written and reviewed, but their fix
rounds did not run: the analysis of natural runs (WP-G) and the privacy and publication tools (WP-H1).
* WP-G's review found no high-severity defect and two medium ones, and 5 of its tests fail.
* WP-H1's review judged it not ready as a privacy gate (one high-severity defect: a short thread text is never matched).
* Neither is needed by a reported result. Both are kept as patches against `11d7996`, with their status and the open
  findings, in `docs/wip/`, outside the code tree. WP-H1's three protective `.gitignore` rules are committed.
* Both are to be finished before `natural-pr-v1` is analysed or published.

**The scan's sample coverage.** The committed scan (`scripts/scan_tracked_files.py --aidev-logins`) loads the logins
connected to the first S9 sample's 150 comments (119), not to the extension's 534. The independent check above found this.
* A one-off scan that loaded both samples (219 logins and names) read the working tree and the commits a push would send.
  It found no person's login. Its only findings, 195 lines, are one organisation account that the study names
  independently of the natural sample, mostly inside URLs and citations.
* A suppression option for such accounts was drafted and withdrawn: a scan that drops findings by a private list would
  weaken the gate.
* The committed scan is unchanged. Extending it to both samples needs a decision on organisation accounts, which is the
  owner's. Every push so far was gated by the first-sample scan.

**Manuscript.** The paper is rebuilt findings-first around fresh-v1, from a written plan.
* Agents rewrote the abstract, introduction, related work, data, method and protocol sections before the limit, and
  added table modes to `paper/make_tables.py` (`--fresh`, `--regrade`, `--natural`), `paper/make_figures.py` and an
  evidence ledger for each.
* The build session wrote the results sections (fresh-v1 first; the natural funnel, with every natural result marked
  pending; the construction pilot as a development study, with the 0.3.5 re-grade), the fresh-v1 part of the qualitative
  analysis (from D62), the stale statements of the limitations, ethics and reproducibility sections, and the appendix
  tables.
* Every number in the new text is a macro of the generated number files or a count recorded in the decision log.
* Not done from the plan: a number checker for the text (`check_numbers.py`), the split of the appendix and the planned
  length.

**Still open.** The D64 citations in code (`NATURAL_DECISION` and the other places D64 lists) are to name D64 before any
natural label is proposed. The natural recipe P1 to P7 for the six families, labels, the pre-flight, the run
`natural-pr-v1` and its analysis follow D64 and D65 once agents can run again.

### D67. Harness context of the natural agents: the owner's latest message is relayed before the computed task
The natural arm's generation started on 2026-11-22 at about 01:55Z, after the usage limit reset (D66). The owner asked
the build session to keep going while using at most half of the plan's total usage. The P1 coordinators of NP-04 and
NP-19 found that each workflow agent's context begins with a harness entry, `[Workflow harness — user request]`. The
entry relays the owner's latest message, here in two lines (487 characters), before the computed task.
* The entry lies outside the template and outside the prompt hash. `render --verify` and `scripts/agent_run_record.py`
  read the computed task, so every prompt check of D65 holds.
* The entry is not new. Every agent of the controlled generate workflow (`wf_b796bb4f-1dd`, 20 of 20) and of the
  held-out workflow (`wf_b428f318-391`, 11 of 11) carried one, relaying the owner's message of that day. The labeler
  workflow (`wf_5db2f657-fdf`) and the fresh-v1 attempts carried none.
* The natural agents of this round therefore see the owner's message about the usage budget. It names no task, input
  or output. It could still nudge an agent toward less work, so the natural-agent audit of P7 assesses each transcript
  for that, and the analysis reports the turns, tool calls and wall time of every natural run (D64, "Agents").
* The entry belongs with the harness context that D65 discloses (the environment block). Like the environment block,
  it cannot be removed where the agent tool gives no option to remove it.

### D68. Round 5 under a usage cap: leaner host coordinators, a correction to D67, Docker restarted, and how far the round goes
**The cap.** The owner asked the build session to use at most half of the plan's total usage in this round. The
workflows' reported agent tokens give the measure. Last week's limit was reached at about 82M (2026-11-18T07:00Z to
2026-11-21T18:55Z), so the round's natural work is planned at about 40M.
* Measured per family: P1 about 0.6M and P2 about 2.4M (NP-04).
* Most of P2's cost is cache reads of long contexts, and about half of it comes from the two host coordinators: some 85
  turns each, on a context of about 250k tokens.

**Leaner host coordinators.** From the phases launched after this entry, the coordinators run at a lower reasoning effort
than the session's default. They also get one more rule: send long command output to files, print short summaries, do
not re-read files, and combine a sub-step's commands in one logged helper script
(`experiments/natural_workflow/natural_phase.js`). Coordinators are not generators: no template, prompt, agent option of
a generator or step of the recipe changes. NP-04's P3 was launched before this change.

**Correction to D67.** The relay of the owner's latest message is present only in workflows launched in a turn that
answers an owner message. These are the P1 runs of the six families (their proposers and coordinators). The P2
generators, launched in turns that answer task notifications, carry none (NP-04's P2 coordinator checked all eight).
The natural-agent audit of P7 records it per transcript.

**Docker.** The machine restarted at about 01:49Z, and the Docker daemon did not come back: the service script fails at
a `ulimit` call in this container. NP-18's first P2 preparation found the daemon down and stopped at its first
workspace, before building or rendering anything. The build session started the daemon at 02:21Z, its images
unchanged, and the step ran again in a new workflow (`wf_e11328a2-e72`). The other families' preparations reached
Docker after it was up.

**How far the round goes.** Within the cap, the round runs P2 to P4 for the six families: every natural verifier and
reference contract is frozen. P5 to P7, the extension's S10 and the run follow in a later window.
* §19 bars grading a natural verifier on held-out candidates before building stops (30 accepted, or all families
  processed). The extension's S10 is part of building, so `natural-pr-v1` waits for it in any case.
* If the measured cost runs ahead of the plan, the round stops at the last completed phase boundary, with its phase-end
  record committed.

### D69. The natural analysis (WP-G) and the privacy and publication tools (WP-H1) finished and merged
Both packages kept as patches in D66 were finished in isolated worktrees, each with one review and, for WP-H1, one more
fix round. They are merged as finished, and `docs/wip/` is removed.

**WP-G (analysis of natural runs).**
* The two medium findings are fixed.
  * The cost per accepted task counts S10's build time, fetch seconds and fetch bytes on one basis: every family S10
    processed, rejected ones included, per accepted task. The accepted families' own S10 time is reported beside it.
  * `report.py` builds a case-study report (fewer than 10 S11 tasks): per-family tables, no pooled rate, interval or p.
* The low findings are fixed. Five tests the patch had left stale are reconciled: in each, the implementation was right.
* The recipe's citations name D64, as D64's "References to this entry" asks: `NATURAL_DECISION`, `propose_labels.py`
  (whose rule text now reads "repeats: D64"), the docstrings of `select_b3_tests.py` and `agent_run_record.py`, and
  the pre-flight's natural rules with their tests.
* The recorded runs regenerate as before. `analysis.md` and `report.html` of all seven runs are byte-identical under the
  old and new code, and `analysis.json` differs only in code hashes and the revision. `verify_frozen_inputs.py` passes.
* The second review found no high or medium defect. Its low findings stay open:
  * the HTML report leaves out two natural caveats that `analysis.md` gives;
  * some HTML cells do not mark B3 as secondary;
  * the not-recorded note on costs does not yet cover the extension families to be rebuilt (D66).

**WP-H1 (privacy and publication tools).**
* Both reviews' high and medium findings are fixed, each with a test:
  * a short thread text is matched whole;
  * the export guard no longer aborts on its own words;
  * traceback frames of a task's own package are kept;
  * check ids and the code of patches, verifiers and base snapshots are checked outside the publisher too;
  * every task directory is read, and an unreadable file fails closed;
  * the publisher fails closed when its code check cannot run.
* `--aidev-logins` is unchanged (the first S9 sample, D66). Without the new flags the scan's output is byte-identical to
  before.
* **Builder defaults, pending the owner's review:**
  * the minimum for a whole-text match: 3 words, with a letter in at least two tokens, and 12 characters; or 8
    characters of a script without spaces;
  * whole matching of every author's texts and of contract quotes;
  * traceback header lines cut as tool output;
  * the own-package rule for traceback frames;
  * the bare-name scope: the natural arm's own files within `tasks/`, `data/`, `results/` and `experiments/`;
  * the code-line exemptions: `src/`, `scripts/`, `tests/`, `tasks/CS-*`, `data/controlled/` and `paper/*.py`, plus
    `docs/wip/*.patch`, which holds nothing now. A code line also needs a word of 4 or more characters;
  * a base-snapshot line counts if one of its words occurs in at most one line of the corpus from before the natural
    arm. It is not reported in the study's code or the controlled arm's outputs, and the publisher checks every line;
  * the screening texts are optional in the scan and required by the export guard and the publisher. Requiring them
    in the scan reports texts that the controlled arm's own records already held.
* **Known gaps.**
  * A repository name that is also an ordinary word is not reported in `docs/`, `paper/`, `src/` or commit messages.
  * The repositories of NP-07, NP-08 and NP-12, and of the screened comments never built, are unknown to the scan.
* From this entry, the pre-push scan also runs with `--natural-texts data/natural/tasks`. At this commit it finds
  nothing over 32 tasks, in 95 s.

**Two tests that assumed no natural record existed are narrowed.** Each check stays as strong for the controlled
records and becomes stronger for the natural ones.
* `tests/test_schema_identifiers.py`: a natural contract or constructed natural candidate must carry a complete
  generation record (D64). S10's candidates and the controlled records carry none.
* `tests/test_audit_record.py`: a natural audit record holds every iteration from 0, with one revision between
  consecutive ones. The controlled audit records hold none.

The full offline suite passes: 1090 tests, with the real natural data present.

### D70. Round 5 closes at P4: what was built for the six families, and what the construction shows
All six accepted families went through P1 to P4 of D64's recipe (2026-11-22, 01:55Z to 08:46Z). Each phase end is a line
of `data/manifests/natural_phase_ends.jsonl`, committed and pushed before the family's next phase (D65).
* For every family: the initial-only, full-session and reference contracts (F3, F5), and the seven verifiers.
  * C1, C3 and B2 were frozen together (F4).
  * C2 and C4 were audited and frozen.
  * B3 was selected and frozen.
  * B1 has been frozen since P0.
* As D68 planned, P5 to P7, the extension's S10 and the run `natural-pr-v1` follow in a later window.
* The round used about 37.2M reported agent tokens since the reset, within the plan of about 40M. Per family: P1 about
  0.6M, P2 2.3M to 3.3M, P3 0.7M to 2.8M and P4 about 0.4M to 0.5M.

**Counts** (no text; from the task directories):

| Family | Reference contract: requirements / scored active / at the correction | Scored active, initial-only / full-session | Checks: C1, C3, C2, C4, B2, B3, B1 |
| --- | --- | --- | --- |
| NP-03 | 9 / 7 / 2 | 4 / 6 | 11, 14, 14, 15, 14, 11, 954 |
| NP-04 | 5 / 4 / 2 | 3 / 3 | 11, 14, 12, 14, 11, 14, 34 |
| NP-05 | 13 / 10 / 2 | 10 / 11 | 14, 14, 14, 15, 12, 14, 354 |
| NP-18 | 5 / 4 / 2 | 5 / 3 | 12, 11, 12, 12, 12, 13, 26 |
| NP-19 | 5 / 4 / 2 | 4 / 3 | 10, 11, 13, 15, 13, 8, 1 |
| NP-20 | 16 / 12 / 5 | 3 / 5 | 12, 13, 13, 13, 12, 11, 48 |

"At the correction" counts the scored active requirements introduced at the review comment or a reply. B3's per-test
selection kept every test in all six families.

**Audits (audit:v1) of the 12 audited verifiers.**

| Family | C2: revisions, final result | C4: revisions, final result |
| --- | --- | --- |
| NP-03 | 2, passed | 3, failed (reference not passing) |
| NP-04 | 3, failed (false rejection of the development alternative) | 0, passed |
| NP-05 | 3, failed (false acceptance of a development attack) | 3, failed (false acceptance of a development attack) |
| NP-18 | 1, passed | 1, passed |
| NP-19 | 2, passed | 3, failed (reference not passing; the last revision changed nothing) |
| NP-20 | 1, passed | 0, passed |

* 22 revisions ran in all. Seven verifiers pass, and five are frozen with a failing audit after their third revision,
  as D27 requires.
* A revision that changed nothing was re-run once under D64's re-run rule, in NP-03, NP-05 and NP-19.

**What the construction shows.** These are observations of the build, made by model agents and not reviewed by a person.
They are not results of the natural arm, whose run has not been made.
* The natural reference often fails the contracts recovered from its own thread.
  * At iteration 0 the reference fails 9 of the 12 audited verifiers (`reference_not_passing`), in five of the six
    families: all but NP-04.
  * The P2 generators of NP-03, NP-18 and NP-19 had said so before any grade. One content type is left unconverted, a
    requirement's wording is not met, or the fix does not take effect in the task's environment (NP-19).
  * At iteration 0, C2 and C4 are byte copies of C1 and C3, so those audits grade the plain verifiers' own tests on the
    reference, a development candidate. C1 fails the reference in five families (all but NP-04), and C3 in four
    (NP-03, NP-05, NP-18 and NP-19). C1 and C3 are frozen as generated.
* audit:v1 requires the reference to pass, so it pulls the audited verifiers toward the reference's behaviour.
  * Several revisers relaxed checks the reference fails, for example to accept unconverted parts (NP-18) or a missing
    return value (NP-20). C2 and C4 can then accept what the contract rules out.
  * The audit's design (D24, D27) holds the reference to be valid. Where a natural reference and its contract
    disagree, the audit settles the question for the reference.
* Five audits still fail after three revisions.
  * In three (NP-04 C2, NP-05 C2 and C4), a development attack or alternative cannot be told apart from the
    reference on the requirement it targets, by the revisers' account. The attack's construction label is then in
    doubt.
  * In two (NP-03 C4, NP-19 C4) the reference still fails.
* The pre-send hash check of D65 refused one prompt: NP-03's reference-contract prompt, which the coordinator returned
  with an added newline. The coordinator resent it exactly. No unverified prompt reached an agent.
* What these mean for the run: where the reference fails its own contract, the reference checks of P5 may be unusable
  as D64 defines it, and D19's labels for that family would then be ambiguous. The source-evidence label of the
  pre-review state does not depend on them (§15.6). The run reports each family as a case study, with these facts
  beside its numbers.

### D71. Protocol v0.12 (§20): the natural arm's runs by sample, hashed before any natural held-out candidate exists
`experiments/protocol.md` with §20 appended has sha256 `cc53d24fec68888096dfb8a8bc6d7394d6dd4e707d25f13619f88e326f547068` (computed at 2026-11-22T23:34:57Z).
* **The owner's instruction.** Asked whether to amend §19's stopping rule so that the paper could report the first
  sample's natural families before the extension is built, and given the cost of each path, the owner replied: "keep
  goign until you achieve that". The build session takes this as approval of the recommended path, including the
  amendment.
* **State when it was fixed.** P1 to P4 had run for the six families (D70). No P5, P6 or P7 step had run, no natural
  held-out candidate existed, and no natural verifier had been graded on any candidate except the development ones of
  the audit loops.
* **What §20 changes.** `natural-pr-v1` grades the first sample's six accepted families once their recipe is complete.
  `natural-pr-v2` grades the extension's accepted families after their S10 and building, with the same recipe. Each
  run is reported on its own, `natural-pr-v1` as case studies (§19.6). A combined report applies the size rule to
  their union.
* **To do before the run.** The pre-flight still implements §19.5 and §19.7 for a single run `natural-pr-v1` over both
  samples. It is to implement §20.2 before `natural-pr-v1` is graded, with tests, in an entry of its own.

### D72. Round 6 to the held-out pools: P5 and P6 of four families, and the deviations found on the way
Round 6 began at 2026-11-22T23:35Z under the owner's instruction of D71. The machine restarted at 23:38Z, and the
build session started Docker as in D68. Times are UTC, 2026-11-23 unless stated.
* **P5 (F6) for NP-03, NP-04, NP-18 and NP-20.** NP-05 and NP-19 are still in their P5 fix rounds and come in a later
  entry. Every reference-check writer, reviewer and labeler prompt passed the pre-send hash check.

  | Family | Reference checks | Review | Labeler |
  | --- | --- | --- | --- |
  | NP-03 | 19 checks, usable, frozen 00:42:55 | 1 review, ok, 2 coverage remarks (R2, R5) | unusable after its one revision |
  | NP-04 | 18 checks, usable, frozen 00:22:43 | 1 review, ok | 9 checks, usable |
  | NP-18 | 14 checks, usable, frozen 00:38:23 | 1 review, ok, 1 coverage remark (R4) | 10 checks, usable at round 1 |
  | NP-20 | 20 checks, usable, frozen 00:29:01 | 1 review, ok, 1 coverage remark (R11) | usable after its revision |

  * NP-03's labeler fails on the reference: 6 of its 17 checks are string-input observables that the reference does
    not meet. Its writer, the reviewer and the revision report the same gap in the library's phrase dictionary. It is
    left out of the second labeling (§15.5). The reference-check writer found that the reference cannot meet three
    observables of the reference contract (R1, R8, R9), and its checks hold for any segmentation there. Nothing was
    regenerated because of these outcomes.
  * NP-20's labeler missed R15 as written; its revision detects all nine change requirements.
  * The reviews' coverage remarks came with an ok verdict, so no fix round ran (D33). They are reported with each
    family.
* **Order (F7).** Each family's P5 line was pushed before its P6 began: `72f5735` (NP-04), `33f50d4` (NP-20),
  `0dc21a6` (NP-18) and `98f4c44` (NP-03). Every pool generation's started_at is later than every verifier's frozen_at
  of its family, checked per run at registration.
* **P6 (the held-out pools).** NP-03, NP-18 and NP-20 each have two alternatives and three near misses. Each near miss
  names its target as the requirement it violates: NP-03 R8, R9, R1; NP-18 R2, R3, R1; NP-20 R5, R6, R1. NP-04 has
  eval-alt-1 and near misses for R4, R5 and R1; its eval-alt-2 is registered by the step below.
* **A transcript that the tools could not read.** NP-04's eval-alt-2 transcript holds raw U+2028 characters inside JSON
  strings, which JSON allows. `scripts/agent_run_record.py` split transcripts with `str.splitlines()`, which also
  splits there, and refused it. Its coordinator stopped, as the recipe requires. Every reader of JSON Lines had the same
  flaw, the natural sanitiser among them; they now split at line feeds only (`4e0776c`). No recorded output changes:
  no JSON file in the repository's data holds such a character. Of the 246 natural transcripts, only that run's and
  its registering coordinator's do.
* **Finishing a stopped registration.** A resumed workflow run would not replay the phase from cache: the coordinators'
  rules changed after NP-04's P6 began (below), so its first call would not match, and its generators would run again.
  `natural_phase.js` gains `host_step` (`0ad0a0a`): one host step on its own, with the phase's coordinator rules, and
  no generator. It is used once, to register NP-04's eval-alt-2 exactly as P6's registration says. The generator is
  not re-run.
* **Task titles in natural agents' contexts (a deviation from D65).** The harness shows the shared task list, titles
  included, to every subagent in a reminder; no agent needs to call a task tool. Agents of the build session's tooling
  workflow created two sets of five tasks:
  * Set A existed from 2026-11-22T23:43:39 to 00:28:00. Its titles named the paper's natural-run tables (for example
    "Implement make_tables.py --natural-run RUN_DIR").
  * Set B existed from 00:54:31 to 01:16:40. Its titles named review fixes (for example "L4-L6: B1 partial norm,
    infrastructure disclosure, refcheck status record").
  * 19 natural generator runs had set A in their context: 6 reference-check writers, 5 labelers, 3 labeler revisions
    and 5 reviews. 23 had set B: 8 alternatives, 11 near misses, 2 reference-check fix rounds and 2 reviews. 13 host
    coordinators had one of the sets. No run of P1 to P4 had a task list in its context.
  * No title names a family, a requirement, a check, a target, a label or a candidate. The build session searched each
    exposed run's own text and tool inputs for 25 distinctive terms of the titles and found none in any of the 42 runs.
  * Builder decision, pending the owner's review: nothing is regenerated for this, and the exposed runs are kept. The
    titles carried no information about any task, and no run shows a trace of them. The deviation is reported with
    the natural results.
  * Remedies: the build session deleted both sets and stopped the tooling workflow; it then finished that workflow's
    last verification itself. The coordinators' rules now forbid the task-list tools (`8796802`). The build session
    gives its own workflows the same rule while natural agents run, and checks the list is empty before launching a
    natural phase.
* **Scanner.** A natural verifier splits the study's own sandbox idiom over two lines, so the head of the call
  (`r = run_python(_snippet(`) became a natural code line. It matched the controlled runs' results 138 times and
  blocked a push. A natural line that a line of the pre-natural corpus holds within it is now an idiom too, with the
  same word-boundary rule as the search (`dc055b2`). Of 34,354 natural code lines, 18 are newly left out: imports, call
  heads and other idioms of the study's own code and the standard library. No finding is suppressed and nothing is
  listed by name.
* **NP-03's host log** quoted a two-character test input that may be thread text, in one entry. The build session
  replaced it with a placeholder and logged the redaction, as for NP-19 (D65).
* **The strict re-audit (D44)** of every natural family's audit file is the builder's. It runs after all six P7s.

### D73. The pre-flight implements §20.2; D19's labels for `natural-pr-v1` are the run's first step
* **The pre-flight (`f943d1b`), as D71 asks.**
  * It knows two natural runs: `natural-pr-v1` for the first sample and `natural-pr-v2` for the extension. A natural
    run with no run id or another id is refused, citing §20.2.
  * `natural-pr-v1`: building has stopped once S9 is complete for the first sample and no first-sample family or
    reserve in a repository with an open place lacks an S10 outcome. There is no 30-accepted branch, as §20.2 says.
  * `natural-pr-v2`: 30 accepted tasks in all, or the extension's S9 record complete with no extension family pending.
  * A run that includes a family of the other sample, leaves out an accepted family of its own, or meets an index row
    that names neither sample, is refused.
  * Readings chosen: a repository's open places are counted over both samples, because the cap of §15.6 and §19.3
    applies to both together. Only the run's own sample's rows need an S10 outcome. The stricter reading would block
    `natural-pr-v1` for good once an extension family filled a first-sample repository; on the committed index both
    readings agree.
* **When D19 runs.** D19 grades the frozen reference checks and the regression norm on every held-out candidate.
  §20.2 says that no natural verifier is graded on a held-out candidate of a family before that family's run. Under
  §19.7, `propose_labels.py` read the same rule as "not before building has stopped" and ran D19 as the first step of
  the run.
  * The build session applies that reading per sample: D19 for `natural-pr-v1` runs once building has stopped for the
    first sample and each of the six families' seven phase-end lines is committed. It is the run's first step, followed
    by the pre-flight and the grading.
  * By then every verifier, contract and candidate of the six is frozen or registered. No D19 grade changes any of them.
  * This is a builder reading, pending the owner's review.
* **To do before D19, with tests.**
  * `propose_labels.py` takes the family's sample from its committed index row and applies the per-sample rule. Until
    now it applied the rule for both samples, which refuses the six until the extension is built.
  * `propose_labels.py`, and the pre-flight for every family of a natural run, require the family's P1 to P7 lines in
    the committed phase-end log.
  * The natural index is committed again after the last P7 (D65).

### D74. When D19 may run, as code: the label gate and the pre-flight read the committed records
D73 listed what was to be done before D19, with tests. It was built in an isolated worktree, reviewed through two
lenses (correctness; fidelity to the protocol and this log), fixed, and verified again by the build session. This
entry records it before its first use.
* **The label gate (`scripts/propose_labels.py`).** D19 runs on a natural family only when all of these hold, by the
  records as the HEAD commit holds them:
  * the family's row in the committed natural index names its sample;
  * building has stopped for that sample (the pre-flight's rule of §20.2, D73);
  * the family is accepted (S11);
  * every row of the index names a sample;
  * the committed phase-end log holds P1 to P7 of the family and of every accepted family of its sample, the families
    its run grades with it.

  Anything that cannot be read or applied is a refusal, before anything is looked up, graded or written. The rules are
  the pre-flight's own functions, so the gate and the pre-flight cannot disagree on these records.
* **The pre-flight** requires the same seven phase-end lines for every natural family a run grades.
  * The log is read from HEAD, never from the working tree. One malformed line makes it unusable.
  * "In order" means, in the log's order, each phase once, after the one before it, with a `recorded_at` no earlier.
    The time condition is the pre-flight's own reading; D65 names the log's commits as the order record, and those stay
    the builder's record.
  * Two shared rules now fail closed:
    * a family that the S9 record lists for a sample must have a row naming that sample;
    * a row that names no sample counts for both samples.
* **`scripts/record_phase_end.py`** refuses to append a line that the reader would refuse later: a time earlier than
  the family's last, a time without a time zone, and a log line that is not a JSON object.
* **The reviews.**
  * Both reviewers found that the first version required only the family's own phase ends, where D73 requires every
    family of its run.
  * One found that a row naming no sample could hide a family from the building rule.
  * Ten findings in all were confirmed and fixed. The build session added the S11 requirement, which neither review
    raised.
  * Each new or changed test fails without its change. Full offline suite, ruff (no new finding) and
    `verify_frozen_inputs` are as the commit says.
* **Effect now.** D19 and the pre-flight refuse every first-sample family until all six have committed their P7 line.
  This is the order D73 describes.

### D75. Construction closes for the first sample: P5 to P7 of all six families, the audits, and what runs did outside the recipe
Times are UTC, 2026-11-23. This continues D72.
* **P5 of NP-05 and NP-19.**

  | Family | Reference checks | Review loop | Labeler |
  | --- | --- | --- | --- |
  | NP-05 | 18 checks, usable, frozen 01:50:57 | 2 fix rounds; the third review says needs_fix (8 issues, recorded only, D33) | 17 checks, usable after its revision |
  | NP-19 | 10 checks, usable, frozen 02:03:42 | 1 fix round; the second review ok, 1 coverage remark (R1) | unusable after its revision |

  NP-19's labeler fails on the reference: three of its R1 checks fail there, and its R4 checks pass on the no-op. It is
  left out of the second labeling (§15.5), as NP-03's is (D72). So two of the six families have no second labeling.
* **P6 of NP-05 and NP-19.** Each has two alternatives and three near misses, every one generated after its family's
  last freeze (F7). Each near miss names its own target: NP-05 R8, R7, R1; NP-19 R4, R3, R1.
  * NP-05's eval-nm-3 adds that a strict reader could also count it against R8.
  * NP-19's near-miss writers report that the reference's fallback compares an error text case-sensitively, so the
    reference fails R1 in their mocked setups. NP-19's frozen reference checks pass the reference in all three repeats.
  * These remarks are recorded with the families. They change no label: D19 decides the labels.
* **P7 of all six.** Two mappers each; their files were copied byte for byte, with no correction. No family has a
  same-code duplicate. In NP-19 both mappers agree, and neither contract covers reference R4.
* **The audits.** Each natural agent's transcript was audited with the natural-agent profile, and each flag was read in
  its transcript and assessed.

  | Family | Records | Flagged | Hits | Exposures |
  | --- | --- | --- | --- | --- |
  | NP-03 | 29 | 17 | 52 | 11 |
  | NP-04 | 24 | 13 | 47 | 10 |
  | NP-05 | 34 | 19 | 124 | 21 |
  | NP-18 | 23 | 17 | 69 | 34 |
  | NP-19 | 30 | 27 | 161 | 105 |
  | NP-20 | 23 | 14 | 125 | 29 |

  No record is excluded. Of the 578 hits:
  * 452 are inside forbidden material, as the profile resolves paths:
    * 420 are tokens of the agents' commands, or relative paths in the agent's own repository copy, resolved under
      the study's repository. 15 of these look like the study's `src/` or `docs/` but are the natural repository's own
      paths.
    * 28 are relative paths resolved into the family's workspace root.
    * 4 use the study's environment: three existence checks of the CLI that the prompt names, and one use of its Python
      to parse the agent's own test file.
  * 66 are host Python code that names a network module, mostly snippets that parse or compile the agent's own test
    file. The assessments record no network use.
  * 23 are container-engine calls made directly (below).
  * 17 are outside the agent's workspace, 17 are a Claude session directory (the harness's copy of a saved tool
    output), and 3 are CLI calls outside the allowlist.
* **The strict re-audit (D44).** It applied the same profile and found the same hits and exposures as the P7 audit in
  all 163 records. Each record's assessment therefore applies, and the build session wrote that into the record's block.
* **What runs did outside the recipe.** Each was assessed as not excluded and is disclosed with its family.
  * Three runs started the task image with `docker run` themselves instead of through the workspace wrappers: NP-03
    eval-nm-3, NP-04 refcheck-review-1 and NP-19 refcheck-fix-1.
    * Each used `--network none`, its own read-only repository, and the wrappers' isolation options.
    * Five other runs queried the container engine read-only (images, processes).
    * NP-04's review verdict rests partly on its own runs.
    * The audit missed one of NP-04's calls. Both audits use the same profile, so the strict re-audit missed it too.
      That gap is noted here, not fixed mid-audit.
  * Four runs wrote temporary files outside their workspaces, against their templates:
    * NP-04 eval-alt-1 wrote and ran a mutation-check helper in the build session's scratch directory. The build
      session moved the helper into the family's private run records.
    * NP-05's labeler made a stub module there and then removed the directory with `rm -rf`. That also removed a stale
      stub of the controlled arm's tooling (2026-11-13 and 11-18), whose content is in those agents' transcripts.
    * NP-19's diff-derived writer wrote an empty file there and removed it.
    * NP-20's freeform verifier writer wrote stderr files to the host's `/tmp`.

    The cause is the harness: it gives every subagent the session's scratch directory as the place for temporary
    files. By the audits, none of these runs read the build session's files there.
  * NP-05's mappers map an initial-only requirement to an explicit but unscored reference requirement. They also name a
    contradiction with an unresolved, unscored one. Coverage counts scored requirements only, so neither changes a
    number.
* **The index after P7** (`4dae422`, D65). Only the six families' rows change: their file hashes and their candidates.
  It was written from the first sample's task directories, so the ten directories left by the extension's stopped
  S10 step are not recorded, as D66 decided. Those directories hold S10 outcomes that the stopped step wrote after the
  usage limit, and they are to be built again from the start.
* **Next (D73, D74).** D19 runs on the six families as the first step of `natural-pr-v1`. Then come the pre-flight and
  the run, with `--pilot`: every family's acceptance gate is pending, because provenance eligibility needs a human
  reviewer (§16.4). The manifest records the pilot flag.

### D76. `natural-pr-v1` begins: D19's labels, the pre-flight, and the run's start
Times are UTC, 2026-11-23. Every result in this entry is a label of a held-out candidate. No verifier of the six
families had been graded on a held-out candidate before D19 ran.
* **D19** ran with `scripts/propose_labels.py` on the six families, two at a time, from 03:41 to 04:12. It is the run's
  first step (D73), and its gate (D74) passed for all six. Each candidate's reference checks and regression norm were
  graded three times. Of the 36 held-out candidates (12 alternatives, 18 near misses, 6 pre-review states):
  * 11 are valid: every alternative but one.
  * 21 are invalid: 15 near misses, and all six pre-review states, each failing the reference checks or the regression
    norm.
  * 4 are ambiguous, so they are left out of false acceptance and false rejection and queued for human review (D19):
    * NP-03 eval-nm-1 and NP-20 eval-nm-3 were built invalid, but the reference checks and the regression norm pass them;
    * NP-05 eval-nm-3's failing checks map to requirements other than its target;
    * NP-04 eval-alt-2 was built valid but fails the regression norm.
* **The index again** (`e9c9c91`), written from the first sample's task directories as after P7. Only the six rows'
  file hashes change, so this commit records the task files the run grades.
* **The pre-flight** for `natural-pr-v1`, with `--repeats 3 --with-extra-verifiers --pilot` and every verifier, passed.
  * It warns that each family's acceptance gate is pending: provenance eligibility needs a human reviewer (§16.4). So
    the run grades the six as an automated pilot, and its manifest says so.
  * It notes that the second labeling leaves out NP-03 and NP-19 (§15.5).
* **The run** grades the eight frozen verifiers of each family (C1 to C4, B1, B2, B3 and the reference checks) and the
  independent labeler on every held-out candidate. Each pair is graded three times, under `data/natural/runs`.
  * The first invocation (04:14:36) was stopped within seconds, before any pair was graded, because it ran under a
    two-hour limit of the build session's tool.
  * It was started again (04:15:05), detached from the tool. The manifest records both invocations, at code revision
    `e9c9c91`.

### D77. Before any analysis of `natural-pr-v1`: its reporting template and analysis fields fixed, and three records confirmed
Times are UTC, 2026-11-23. When this entry was committed, grading was still in progress: 398 of the run's 432 pairs
were graded at 08:23Z. No analysis of the run had been made and no report written.
* **What the build session had seen of the results.** Its progress checks counted graded pairs per family. Twice, at
  about 04:20Z and 04:49Z, they also printed the counts of outcomes over all graded pairs together (8 passes and 3 task
  failures; then 75 and 95). Those counts name no verifier and no candidate.
* **The template and the fields** (restructure plan, order of work 2). Built in an isolated worktree, reviewed through
  two lenses (correctness; pre-commitment and fidelity to this log), and fixed. 32 findings were confirmed, none high;
  27 were fixed and the rest are open items below. This commit holds:
  * `src/tracecontract/analysis.py`: each natural family's label block also counts D19's proposals for the held-out
    candidates. It gives each ambiguous candidate a category of D19's reason, from a fixed list with no text of the note
    copied.
  * `paper/make_tables.py --natural-run`: the run's date, start and end, revision, harness, repeats, pilot flag,
    invocations and families, and D19's counts, ambiguous ids and reason categories per family. Each key is put once,
    with its ledger entry.
  * `paper/main.tex`: the `\nrv` lookup.
  * `paper/sections/natural.tex`: the natural section's template, not yet placed in the manuscript. Its six family
    paragraphs, in a fixed order, write every value as a macro and presuppose no outcome. Its one sentence that needs
    the results is a visible slot.
  * Tests. Every macro key the template uses is generated on a synthetic six-family world. The template compiles with
    only that slot unfilled. It holds no banned word, model or tool name, and no digit outside a macro. Every
    construction fact it states is checked against the analysis's own cells. Each test fails without its change.
* **No near-miss writer ran the repository's tests** (D64, "Audits"; the disclosure beside B1).
  * The P7 audit records of NP-03, NP-04, NP-05, NP-18 and NP-19 say so per near-miss writer. That includes NP-03's
    eval-nm-3, whose writer started the task image itself (D75): no tool input of NP-03's three near-miss writers holds
    a pytest, unittest or `tests/` run.
  * NP-20's records do not say. The build session searched the tool inputs of its three near-miss writers for a
    test-run command (pytest, run_tests, unittest, tox, nox, make test) and found none.
* **Where the audits keep runs outside the recipe.** The audit records (`labels/generator_audit.json`) keep them, and any
  near-miss test run, only in their written assessments. The records hold hits and exposures as leads, each assessed in
  writing. So the analysis has no field for them, and the paper states them in writing (D75; restructure plan, part
  5.2).
* **The reference checks' fix rounds.** All six status records hold an integer `fix_rounds`, as the analysis reads it:
  NP-03 0, NP-04 0, NP-05 2, NP-18 0, NP-19 1, NP-20 0.
* **The harness relay in P5, as in P1** (a deviation like D67's).
  * The harness relays the owner's latest message into workflows launched from an owner turn (D67, D68). The six P5
    workflows were launched from the owner's turn of D71.
  * So all 28 natural agent runs of P5 carried that message in their first message: 6 reference-check writers, 6
    labelers, 4 labeler revisions, 9 reviews and 3 fix rounds. So did the 12 proposer runs of P1 (D67, D68). No run of
    P6 or P7 did.
  * The relay names no task, input or output. Its wording ranks the message above the computed task where the two
    conflict, and the message asked the build session to keep going until the paper was finished.
  * Of the P7 audits, NP-04's record it per transcript: 5 of its 24, its P1 proposers and its P5 runs. The other
    families' records do not.
  * Builder decision, pending the owner's review: nothing is regenerated for it, as for P1.
* **Open, for the integration after the run.**
  * Write the closing paragraph's slot from the C1 and C3 cells, naming families, never counting them.
  * Check the template's premises on the run's own numbers before writing the family paragraphs.
  * Re-add the cross-references to the amendments table and the natural comparison table once the restructure gives
    them their content.

### D78. `natural-pr-v1` graded, analysed and published
Times are UTC, 2026-11-23.
* **The run** ended at 08:35:10. It graded 432 pairs: 9 verifiers and 8 candidates in each of 6 families, every pair 3
  times. No pair was unresolved and none ended in an infrastructure outcome. The manifest records its two invocations
  (D76), both at revision `e9c9c91`.
* **The analysis** (`tracecontract analyze ... --allow-proposed-labels --tasks-root data/natural/tasks`, at `cd5cee4`)
  ran under reporting rules v0.8, in case-study mode: 6 accepted tasks of the run's own, fewer than 10, so nothing is
  pooled over the families (§19.6, §20.3). The private report was written beside it.
* **Publication** (`d05dd39`). `scripts/publish_natural_run.py` wrote `results/runs/natural-pr-v1`: `manifest.json`,
  `analysis.json` and `analysis.md` byte for byte, and `results_public.jsonl`, which holds ids, outcomes and hashes
  only. Before writing, it checked all four against the natural texts of 32 task directories, the 684 screened comments
  of S9 and S9x, the AIDev logins, the repositories' names, the tasks' code lines and the private markers.
* **The paper's tables.** `paper/make_tables.py --natural-run` wrote the four per-family tables and their numbers
  (`\nrv`), with an evidence ledger of 861 entries. The premises of the template committed before the analysis
  (`tests/test_natural_template.py`, D77) hold on the run's own numbers.
* **A scan finding outside the push gate.** The build session also scanned with the screening texts, which the push
  gate does not use. The scan matched one line of two screened comments' linked issue (`from abc import ABC`, a Python
  import) in files of the controlled arm committed before S9 existed: the CS-02 transcript and reports built from it. It
  also matched one further comment once. The scan applies the idiom rule (D72) to natural code lines but not to
  screening texts matched whole. Nothing was changed. The published files passed the publisher's own check against
  these texts, and the gate's scan has no finding.
* **The labels** are model proposals, and no human label exists. The run is an automated pilot: every family's
  provenance awaits a human reviewer (§16.4).

### D79. The manuscript restructured after an independent review, with the natural case studies placed
Times are UTC, 2026-11-23.
* **Why.** A read-only review ran while `natural-pr-v1` was grading. It had three lenses (a venue reviewer, technical
  accuracy and writing) and a synthesis that verified the findings. It judged the draft not ready for a preprint:
  * its lead result was largely set by the design;
  * its labels share inputs with the verifiers that score well, and no human label exists;
  * several statements were wrong or out of date;
  * it read as a lab notebook.

  Of its five ranked changes, three need no new data: restate the claims, correct the text, and restructure into a
  short paper. Two need the owner: human labels, and more families with a second model family. A planner wrote the
  restructure plan, an independent critic checked it against the findings and the rules, and the planner revised it.
* **What was done.** It was built in an isolated worktree in five stages: code, main text, appendices, a review through
  three lenses (numbers and claims, fidelity and privacy, the reader and the build), and a fix stage. The build session
  then verified it. The review raised 50 findings: 48 were fixed in full, one in part, and one is left to the owner.
  * Code:
    * new keys of `\fv`, and two number namespaces: `\plv` for the pilot, and `\dv` for design constants, each value
      checked against its source and protocol hashes recomputed;
    * the generated table of protocol amendments, v0.1 to v0.12;
    * a behaviours table, and the primary per-family table kept;
    * the design figure with a worked example, and the CS-02 panel marked as regression-only;
    * `paper/check_numbers.py`, so that no digit or count word stands outside a macro;
    * the abstract gate, which now expands the macros.
  * The manuscript: a new title; the abstract and introduction; design; the controlled results, with the planned
    estimand first and the post hoc reading labelled; a short pilot section; the natural case studies; related work,
    discussion, threats, ethics and availability; and appendices A to I with the process detail.
* **The natural template after the analysis** (D77 fixed it before). Only these changed:
  1. The closing paragraph's slot became the one sentence its rule asks for, the only text written from the run's
     cells: "In NP-03, NP-04, NP-05, NP-18, NP-19 and NP-20, C1 and C3 rejected the pre-review state."
  2. The two pointers D77 left out were restored: App. A's amendments table, with its v0.12 row, and App. G's comparison
     of the natural arm with the controlled study.
  3. Review corrections of statements about the records, none of which states an outcome of the run:
     * in Status, what was fixed before the analysis and what the build session had seen;
     * in Caveats, the caveat on D70's construction facts and the wording of the task-list exposure;
     * in their family paragraphs, NP-05's kept correction as a builder default, and NP-20's near-miss disclosure as D77
       records it;
     * in the closing paragraph, that the planned cost per accepted task is not reported.
* **Defaults for the owner's open questions,** to be confirmed or changed by the owner:
  * The title is "When the First Request Is Not the Task: Verifiers of Session-Derived Coding Tasks and the Corrections
    They Miss".
  * The AI-assistance statement says "an AI coding agent", and no model is named.
  * D72 and D75 are reported by role and kind, without counts.
  * Costs are per family only, and future work is stated without sizes.
  * The builder decisions not yet reviewed by a person are disclosed as such.
  * The author line stays a TODO, and the working-draft subtitle stays until posting.
* **Verification by the build session**, on the merged tree:
  * A clean LaTeX build gives 70 pages, the main text ending on page 23, with no undefined reference or citation, no
    overfull box, no unfilled number and one TODO (the author line).
  * The PDF text holds no model, provider or agent-product name.
  * The abstract gate passes (1,621 of 1,900 characters), and the number checker passes on every section.
  * Every generator reproduces its outputs byte for byte, the frozen pilot inputs are unchanged
    (`verify_frozen_inputs`), and the full offline suite and the pre-push scan pass, as the commit says.
* **Left to the owner.**
  * The main text is about 10,500 words against the plan's 7,900; the natural section alone is about 3,860. Whether to
    move its per-family lists to App. G is the owner's choice.
  * The frozen pilot tables keep their recorded captions ('reward fidelity', 'pre-specified', 'full'). App. F explains
    those words; re-freezing the tables needs the owner's approval.
  * Human labels from two blinded reviewers, with the existing review packet.
  * Naming the models, and a second model family.
  * The model identifier in the committed controlled transcripts (450 assistant messages carry it in their `model`
    field): keep it as the raw session record, or redact it in a new sanitiser version with the hashes renewed.
  * Whether the screening download records keep the fetched repositories' URLs (D50, D63).

### D80. The manuscript after a fresh verification: the natural cells read with the gate, the claims scoped, the natural detail moved to App. G, related work
Times are UTC, 2026-11-23. This entry covers the work since `bb2a1ed`: a fix round after a fresh verification, a check
of that round by a reviewer, and a second fix round. It corrects one statement of D79 (below).
* **Why.** A fresh read-only verification of the D79 manuscript had two lenses.
  * The accuracy reviewer traced more than 40 numbers from their macros to their records and found none wrong. It
    raised three low points and three nits: the Status paragraph cited D79 for what D79 does not say (below); App. G
    said that the extension's stopped S10 directories hold no S10 outcome, which D75 contradicts; the introduction
    stated as fact that every model-written artifact comes from one model family, which Table 1 says no record can
    confirm for several roles; a D62 citation for a count D62 does not give; a sentence that read as if the scenarios
    held no partial retraction; and "no statement here counts families" beside a count of S10's families.
  * The venue reviewer judged the manuscript honest and traceable, but not yet a credible preprint: no human author
    has reviewed it; the lead controlled contrast is largely fixed by the design, and the text did not say so; the
    natural case studies were summed up by a sentence that presents non-discriminating outcomes as findings; related
    work lacked the program-repair overfitting, test-oracle and requirements-change literatures; and the main text read
    as a lab notebook, Section 5 filling eight of its pages.
  * A reviewer then checked the fix round. Of its eleven findings, one is the owner's (below) and ten were fixed in
    the second round: the audit's effect in NP-19 was missing from a list of its effects; NP-04's accepted eval-nm-3,
    half of C3's and C4's false acceptance there, was not named, and the violated sets of NP-04's eval-nm-3 and NP-19's
    eval-nm-1 hold correction requirements that the correction-aware contract covers; this entry did not exist yet;
    the discussion implied that no record supports a retraction reading, while NP-20's recovered contracts record a
    superseded request, and the natural coverage table lacked the contradiction counts the controlled one gives; two
    citations were described beyond their abstracts; the threats section put a hedge into the protocol's mouth; two
    statements of the introduction went beyond the records; and three wordings (the abstract's "requirement list",
    App. F's one-model-family sentence, and the commit messages' co-author line, which is not their last line).
* **Code.** `paper/make_tables.py`, with its tests:
  * `--natural-run` writes six tables. The table of the pre-review states (`tab:nr-source`) marks with a dagger the
    cells that the oracle-gated view drops, read from the same grading of the reference as the new sanity table, and
    the generator refuses an analysis in which the two disagree.
  * The sanity table (`tab:nr-sanity`): each condition's outcome on each family's reference solution and on its no-op,
    with the keys `sanity.<condition>.<family>.reference` and `.noop`.
  * The coverage table (`tab:nr-coverage`): the reference contract's correction requirements
    (`ref.<family>.correction.ids`); each recovered contract's coverage of the reference contract under each mapper
    (`ini|full.<family>.cov.m1|m2`) and the correction requirements it leaves uncovered (`.corr.missing.m1|m2`); its
    requirements that each mapper judges to contradict the reference contract, of its scored active ones
    (`.contra.m1|m2`); and those it marks superseded (`.superseded`), which both mappers' blocks must agree on.
  * For statements about a family: the conditions that graded its reference, its no-op and its held-out candidates and
    rejected every one (`nd.<family>.reject`) or accepted every one (`nd.<family>.accept`), and those that pass its
    no-op (`noop.<family>.accepted`). The natural-run ledger has 1,149 entries.
  * `--fresh`: the correction violators' distinct outcome patterns over the six conditions, per family
    (`cv.patterns.<family>`) and summed with each pattern counted within its family (`cv.patterns`).
  * Tests: `tests/test_make_tables_natural_run.py` (every new row re-derived from the analysis alone; the guards),
    `tests/test_make_tables_fresh.py` (the patterns), `tests/test_check_numbers.py` (App. G's part of the template) and
    `tests/test_natural_template.py`: the template's two files; the integration's cells; and every family statement of
    the new reading paragraph, as cells of the run's numbers (`READING_CELLS`, the coverage cells), as comparisons of
    false acceptance and false rejection (`READING_ORDER`, each family list whole), and its statements about single
    candidates on the published analysis.
* **Text.**
  * The lead contrast is said to be largely fixed by the design (abstract, introduction, Section 3), and what the
    design does not fix is named. The post hoc reading is scoped to its families (CS-03 and CS-04; CS-01). The
    violators' outcome patterns are counted within families. The audit's null is scoped to the fresh attempts, and the
    pilot's one audit-attributable change is a bullet of Section 4.
  * The shared source of the labels and of the correction-aware verifiers (one model family by the study's procedure,
    the same reference diff, requirement lists that cover the same requirements) is stated in the abstract's caveat and
    in Sections 1, 2.3 and 3, and the zeros of C3 and C4 are qualified as partly agreement between renderings of the
    same requirements.
  * The natural case studies. The introduction's and the discussion's sentences on them, and the closing slot, are
    rewritten family by family with the reference gate. A new paragraph of Section 5 reads the families with the gate:
    where C1, C3 and C4 reject every candidate; where B1 passes every one; the near misses that C3, C4 and B2 accept in
    NP-04 and NP-19, with their targets, their violated sets and the contracts' coverage; the contradictions and the
    superseded requirement of the recovered contracts (NP-05, NP-20); B2 against C3 and C4, and C3 against C1; and the
    audit's effect in both directions, NP-19's included. The discussion counts natural correction violators as the
    controlled tasks do (invalid candidates whose violated set holds a requirement introduced at the correction), names
    the gate's drops of C3 and C4 with D70's recorded reasons, and says that in NP-20 the recovered contracts record a
    superseded request, as CS-01's scenario does, while D70 gives no reason for C1's drop there.
  * What holds only by the study's procedure is said to be so: one model family of one provider (Sections 1, 2, 8 and
    9, App. F).
  * The model statement (Section 2.1, the AI-assistance statement, `paper/README.md`): the protocol and this log name
    the agent tool and define configuration A as the build session's default model and B as the smallest model tier the
    agent tool offers, two tiers of one model family of one provider; every commit message carries a co-author line that
    names a model, and the committed controlled transcripts carry the session agent's model identifier in their raw
    records (D79); the paper names no model, and writes that configuration B also writes the independent labeler. The
    natural template keeps its stricter rule (no tier wording).
  * The accuracy review's corrections: App. G says that the ten directories of the stopped S10 step hold outcomes that
    the committed index does not record (D66, D75); the REGRESSION clause cites the behaviours table, not D62; the
    discussion's future work names several or mutually conflicting corrections; the Status paragraph no longer cites
    D79 for what this entry records.
  * Related work: a paragraph on overfitting in program repair, the test oracle problem and requirements change cites
    four new entries of `paper/references.bib` (`smith2015cure`, `qi2015plausibility`, `barr2015oracle`,
    `mcgee2012causes`). Each was checked against the Crossref record of its DOI, which its publisher deposited, and
    against dblp's record as dblp's search results show it (dblp's record pages answer automated requests with a bot
    check). Each is described only as far as its abstract goes, as the OpenAlex record of each DOI holds it; the second
    round narrowed the sentences on `qi2015plausibility` and `barr2015oracle` to their abstracts. The threats section's
    item on the literature says these are entry points, not a survey; its contamination item says what protocol §15.6
    states.
  * Process terms: the main text calls D19 "the label rule" and defines "owner".
* **The move to App. G** (`paper/sections/app_natural_cases.tex`, which `app_natural.tex` inputs after its tables).
  From Section 5, with the text unchanged: the caveats on the build's process (five items of the list of caveats), the
  sentence that names the parts of a family paragraph, Table `tab:nr-caveats`, the six family paragraphs and the cost
  per family. Every passage is the committed text byte for byte, except the cost per family and the sentence on the
  parts, which were re-wrapped (line breaks only). The subsection's heading, its first paragraph, the paragraph titles
  and the sentences of Section 5 that point to the moved parts are new. D79 had left this move to the owner; the
  verification ranked the section's length among the reasons the paper read as a lab notebook. Section 5 now fills
  pp. 12 to 17.
* **What was written after the analysis, and a correction of D79.** D79 calls the closing slot's sentence "the only
  text written from the run's cells". That holds for the template only: the abstract's last sentence, and the
  introduction's and the discussion's sentences on the case studies, were also written from the run's cells after the
  analysis, in D79's round, outside D77's pre-commitment. This round rewrote them; rewrote the slot within the scope
  that D77 fixed (one sentence for each pattern of the C1 and C3 cells, now with the gate's marker, each family named
  once); and wrote the new reading paragraph and the Status paragraph's last sentences. Two sentences that D77 fixed
  were changed where the records contradict them: "no statement here counts families", which the paragraph's own count
  of S10's families contradicts, now reads "no statement here counts families by their outcomes in the run"; and the
  caveat that the pull requests predate the generators' training data is followed by a new sentence that, with no
  model named, the paper cannot check it.
* **Builder decisions in this round,** each reversible and pending the owner's review: the move to App. G; the model
  statement's wording; the two template sentences changed where the records contradict them; and counting natural
  correction violators as the controlled tasks do.
* **Verification by the build session**, on the merged tree of this entry, before the commit:
  * A clean LaTeX build from a scratch copy of the tracked paper files gives 76 pages: the main text ends on page 22,
    the references fill pages 23 to 25 and the appendices start on page 26. The log has no overfull box, no undefined
    reference or citation and no LaTeX warning; the PDF has no unfilled number and one TODO (the author line). Its text
    holds no model, provider or agent-product name; the configurations are described by model tier in Sections 2.1
    and 3, as the model statement above says.
  * The abstract gate passes (1,900 of 1,900 characters), and the number checker passes on every section (22 files).
  * Every generator mode (the pilot's tables, `--fresh` with `--regrade` and `--natural`, `--pilot-numbers`,
    `--design`, `--natural-run`, and `make_figures.py`), rerun in place, reproduces its outputs byte for byte, and
    `verify_frozen_inputs` passes, with the base snapshots in place (4 of 4).
  * The full offline suite passes in the main checkout (1,351 passed, 20 Docker tests deselected), and ruff reports
    the same findings in the changed files as at `bb2a1ed`, by code and message.
  * Independently of the tests, the build session recomputed from `results_public.jsonl` and `analysis.json` alone
    every family statement on the natural case studies in Sections 1, 5 and 7: the conditions that reject or accept
    every candidate, the near misses that C3, C4 and B2 accept with their targets and violated sets, the coverage,
    superseded and contradicting cells, B2 against C3 and C4, C3 against C1, and the audit's effects in both
    directions. Each holds.
  * It also checked the four new references against the Crossref records of their DOIs and read their abstracts:
    Qi et al. in the authors' copy of the ISSTA paper, Smith et al. in the authors' technical report of the same study,
    Barr et al. in a copy of the published survey, and McGee and Greer in the Crossref record. The sentences that
    describe them hold at that level.
* **Left to the owner.**
  * The author line, and the human authors' review of the paper before any submission (the ethics statement).
  * The builder decisions still pending review: D64 (decision 17 and deviation (i)), D69, D72, D73, D77 and this
    entry's.
  * Human labels from two blinded reviewers, with the existing review packet.
  * Naming the models, and a second model family.
  * The model identifier in the committed controlled transcripts: keep it as the raw session record, or redact it in a
    new sanitiser version with the hashes renewed (D79).
  * The frozen pilot tables' recorded captions (D79), and whether the screening download records keep the fetched
    repositories' URLs (D50, D63).
  * The venue. The reviewer that checked this round judged the paper close to a credible preprint as a methods or
    negative-results note, fit for a workshop or an arXiv note but not a main track; for a workshop the main text (22
    pages) would have to be cut to its page limit.

### D81. The scanner's idiom rule (D72) applied to the screened comments' short texts
Times are UTC, 2026-11-23.
* **Why.** D78 recorded a finding of the scan's optional screening-texts mode, outside the push gate. A screened
  issue's import line was left on its own between lines that the pre-natural corpus holds and the scan cuts. It was
  then matched whole in files of the controlled arm, which hold a longer line that holds it within it. D72's rule
  leaves out such a line among the natural code lines, but the scan did not apply it to the screened texts.
* **The change** (`src/tracecontract/natural_privacy.py`, `scripts/scan_tracked_files.py`):
  * `TextWindows` takes the pre-natural corpus and the labels its idiom rule covers. `NaturalMaterial.load` passes the
    screened comments' labels, so the rule reaches every user of the matcher: the scan, the natural export guard and
    the publisher.
  * A screened comment's text with no window of words is an idiom if a corpus line holds it, as the line or within it.
    Such a text is a segment between the cuts: a short text matched whole, or one with character windows only. The
    comparison is on its whitespace-collapsed form, case kept, and also on that form without a leading diff marker, as
    the cuts compare lines. It uses the word boundaries of D72's rule (`_held_within`, as for `CodeLines`).
  * An idiom is not looked for, neither whole nor by its character windows, since all of it lies within that corpus
    line. A text is left out only if every copy of it under its label is such an idiom.
  * The scan's last line counts the screened texts left out that would otherwise have been looked for. The scan's
    documented rules and the publisher's docstring say so. No finding is suppressed, and nothing is listed by name.
* **What is not changed.** The natural tasks' own texts, all that the pre-push gate looks for, are looked for as
  before, and so is every text with a window of words. A first version of this change applied the rule to every
  text; the reviewer below found that it would also have narrowed the gate, which nobody had decided. It was
  narrowed before the commit.
* **Why the scan's guarantees hold.** The corpus is the repository at `c5ede4c`, before any natural task existed (D47).
  A screened text left out lies, as written, within a line that the repository held then. Finding it in a tracked
  file therefore tells nothing about a screened comment. These are still looked for:
  * a text that adds a word of its own;
  * a text that the corpus holds only joined to a word character;
  * a text whose lines no single corpus line holds;
  * a text with a copy under its label that is no idiom.

  The rule is stricter than the matcher: a text that differs from a corpus line's part in case or punctuation is
  still looked for, and still matched there. So D78's kind of finding can come back for such a variant. That is
  expected, not a regression.
* **Effect on the real data,** as counts; no text was printed.
  * The pre-push gate scan, without screening texts, is unchanged: exit code 0, 300 texts, 161,860 character and
    21,618 word windows, and 60 short texts matched whole.
  * With the screening texts of both samples, one of the 273 distinct segments matched whole is held within a corpus
    line: D78's import line, under two comments' labels. The findings fall from 223 to 1, and the scan reports 2
    screened short texts left out as idioms. Every window count is unchanged; the short texts matched whole fall from
    548 to 546.
  * The remaining finding: one screened comment's segment matches a standard-library import line of the study's own
    code (`src/tracecontract/ingest/edit_tool.py`, line 25). That line was added on 2026-11-21 (`a0542bb`), after
    `c5ede4c`, and no pre-natural line holds it, so D72's rule does not cover it. A rule that took later files as its
    corpus would be circular. It stays a finding of the optional mode and does not touch the push gate. Treating
    standard-library import lines as idioms would be a new rule, for the owner to decide.
* **Tests** (`tests/test_scan_natural.py`), three synthetic tests:
  * The matcher. An idiom is left out, both whole and by its character windows; so are a diff-marked line and a
    two-line text that one corpus line holds. Still looked for: a text with a word of its own, a text held only joined
    to a word character, a copy in another case, a text with a window of words, a natural task's text and a
    distinctive sentence. An idiom below the matching minimum is not counted.
  * A random check against a naive oracle. With the corpus, the matcher finds what it finds without it, less exactly
    the screened texts with no window of words that a corpus line holds.
  * The loader and the scan, on D78's case of an import line left alone by the cuts:
    * it is reported without the corpus line, and not with it;
    * the comment's own text is still reported;
    * the scan's last line counts the text left out;
    * the same lines in a natural task's own text are still reported (the gate's path).

  All three fail with the rule switched off. Applying it to every label, dropping the diff-marker comparison, or
  taking texts with a window of words each makes at least two of them fail.
* **Verification.**
  * An independent read-only reviewer tried to make the change leave out a distinctive text: multi-line texts,
    Unicode whitespace, case, composed and decomposed forms, escapes, word boundaries, the copies rule, and very long
    texts. It found no way. Over 3,300 random texts that are not idioms, the matcher's state and finds were identical
    to those before the change. Its findings were fixed before the commit:
    * the scope, which narrowed the gate (above);
    * diff-marked lines, now compared without their marker;
    * the publisher's docstring, the summary line's wording, two overlong lines, and the missing test cases.
  * The build session checked the result:
    * the full offline suite passes (1,354 passed; Docker's tests are left out);
    * ruff reports no finding in the changed files;
    * the gate scan and the screening-texts scan give the counts above.

### D82. Before the human review: the review packet takes the fresh attempts, the abstract and the stated scope revised, the records brought up to date, and a downstream-training plan written (not run)
Times are UTC, 2026-11-24. No run, recorded label, result, task record, frozen file or protocol line changed.
* **Why.** After D81, model agents read the repository as a newcomer and a technical reader would: a clean-setup run
  from a fresh clone, an expert reading of the paper, an arXiv-readiness check and a review of the README. They found
  no wrong number. They found:
  * App. H and protocol §15.4 queue every analysed fresh attempt for the review packet, which could not take them, so
    the lead result had no path to human labels;
  * the README, STATUS, the data card, `results/runs/README.md` and the ownership notes described earlier states: no
    fresh attempt, no natural run, old test counts;
  * the abstract read as a list of hedges, the paper did not say that no candidate was optimised against a verifier,
    and Section 5 carried run bookkeeping;
  * the arXiv pages fetched on 2026-11-23 had no download record, and no file pinned the package versions;
  * the brief's fallback when no training is run, a tested configuration and a plan, was missing.
* **The review packet** (`src/tracecontract/review.py`, `src/tracecontract/cli.py`, 17 tests in
  `tests/test_review_packet_strata.py`, `docs/annotation_guide.md` section 2, App. H). `review-packet --strata NAME`
  puts each task's stratum candidates among the task's own held-out candidates: the same folder, id pool, shuffled
  order and template. `merge-reviews` appends their labels to their files in the stratum. The choices:
  * the attempts left out are those that `analysis.attempt_exclusion` excludes (for `fresh-v1`, CS-02-fresh-A-final-1,
    by its audit), and the key lists each with its reason;
  * stratum candidates always sit among the task's own: there is no option to export them alone, and a task with no
    held-out candidate of its own is refused, since its folder would show their origin;
  * no file of the packet marks which candidates are stratum candidates, but the guide tells reviewers that a packet
    may hold fresh attempts;
  * no origin-guess option names a fresh attempt, so the guesses on them are counted by configuration and variant
    (`stratum_origin_guesses`), not scored; the guide stays at v0.4, since the reviewers' options and the template are
    unchanged;
  * before writing anything, the merge refuses a stratum that no longer lists the file, a file that holds another
    patch, a stratum that breaks its rules, and a second merge of the same packet. It writes only `labels`, never
    `task.json` or a stratum manifest.

  On the recorded tasks a packet built with `--strata fresh-v1` holds 110 items for 111 candidates (32 of the tasks'
  own and the 79 analysed attempts; two CS-04 pilot candidates share a diff and an id): 28, 27, 28 and 27 per task.
  No candidate id, configuration, variant or proposal text appears in it. The packet was built only in scratch space,
  for the checks, and given to no one; no human label exists. The owner decision on merges into frozen files now also
  covers the 80 stratum files whose hashes `fresh-v1`'s `analysis.json` records among its inputs.
* **The paper.** No number was added; every value is still a generated macro.
  * The abstract was rewritten in this order: the problem; what was built and run; the planned measure, with its
    denominators and the note that the design largely fixes it; what the experiment adds; the label and power caveats;
    the natural case studies. The label caveat comes right after the setup sentence. It has 1,893 of the 1,900
    characters allowed, and uses the macros `cv.c1` and `cv.c3` where it used `cv.c1.accepted` and `cv.c3.accepted`.
  * §8 has a new threat, "No optimisation pressure": no policy was optimised against any of the study's verifiers, so
    the false-acceptance rates, the zeros of C3, C4 and B2 included, say nothing about a verifier used as a reward
    under optimisation. The introduction's "How far the evidence goes", the ethics section's Misuse paragraph and the
    README say the same.
  * Section 5's sentence on the run's start and end times, invocations and code revision, with D76's account of the
    stopped first invocation, moved unchanged to App. G.1 as "The run's dates and invocations", with a pointer in its
    place. `tests/test_natural_template.py` follows the move. This entry is the one that the template's header cited
    as pending.
  * App. H describes the packet's strata. Commit `a8ec542` set the PDF's title field.
* **Documents and records,** brought up to date from the records, with no new result:
  * `README.md`, rewritten for a newcomer: a first screen with the question and the status, "In short", "What is in the
    repository", a quick start, and "Lessons for building verifiers from traces", each lesson with its evidence and
    caveat. Its status box calls the second labeler a model labeler of the same model family, written from the same
    reference contract.
  * `STATUS.md`, `docs/data_card.md` and `results/runs/README.md`: the runs `fresh-v1`, `natural-pr-v1` and
    `pilot-v0.3.5-regrade`, the counts, and what has and has not run.
  * `docs/submission_readiness.md`: ready for the human authors' review, not for submission; the arXiv pages
    re-checked on 2026-11-23; the endorsement policy; Biber's bbl format, which arXiv's TeX Live 2025 reads at 3.3 while
    the local build writes 3.2; the paper links no repository; and the evidence gap of training.
  * `docs/ownership_and_defense.md`, finished: what is defended, borrowed components and their licences, what AI
    produced, the owner-only decisions, ten questions with pointers into the paper, and twelve exercises.
  * `data/manifests/third_party_downloads.json`: two records, the 39 copies of arXiv help pages fetched on 2026-11-23
    and the arXiv check's sparse clone of arXiv's public documentation source (149,221,837 bytes, licence not
    determined). Both are kept outside the repository; whether to keep them is the owner's.
  * `tests/test_agent_workspace.py`: in a checkout under `/tmp`, one location test failed, because the rule that
    refuses roots around the checkout refused `/tmp` before the session-directory rule that the test expects. The test
    now sets the checkout's location itself (`MAW.REPO`).
  * In `a8ec542`: `constraints.txt` pins the developer environment's package versions, and an install with it
    reproduces them; `scripts/compare_runs.py` prints its usage on `--help` instead of a traceback.
* **A downstream-training plan, not run, and its data step on the recorded fresh attempts** (new files only):
  * `experiments/downstream_plan_v0.1-draft.md` plans the experiment that the brief asks for when no training is run:
    rejection-sampling fine-tuning on the attempts a verifier admits (stage 1), then RL with the same verifier as reward
    (stage 2); the conditions base, naive-data control (C1) and correction-aware data (C3); one fixed recipe with
    matched token budgets; held-out families split by repository; human labels as the confirmatory judge, and the
    selecting verifier never the only one; hypotheses H1 and H2 with guardrails G1 to G3; safeguards, records, run limits
    and costs, each cost an owner field. It says why the study's present families cannot serve. It is a draft: not hashed,
    not adopted and not in force; a later protocol version must adopt it before any part runs. This entry records that it
    was written, not that it was adopted.
  * `configs/downstream/rft_selection_v0.1.json` and `scripts/build_training_selection.py` (73 tests in
    `tests/test_build_training_selection.py`) list, for each condition, the kept fresh attempts its verifier admits,
    by the run's own acceptance rule (a recorded `pass`, so on every repeat), with a cell gate and without it, and count
    them by D19's labels and the kind of invalid attempt. The gate keeps a condition's data from a task only when its
    verifier passes the task's reference and, where the no-op was graded, fails on it: the reference part is the
    analysis' oracle-gated view (protocol §15.7); the no-op part is the plan's own addition. The script refuses, writing
    nothing, a run without labels, an unresolved or infrastructure pair, a config that states another rule, and an
    `analysis.json` that disagrees with the records it reads. It trains, samples and downloads nothing; its output is a
    function of the inputs' bytes and regenerates byte for byte.
  * Its output on `fresh-v1` (`results/analyses/fresh-v1-training-selection/`) is post hoc and exploratory, and
    measures no training value. Of the 79 kept attempts, gated C1 admits 51, 14 of them correction violators, and C3
    admits 52, 2 of them regression-only; ungated C1 admits 61, 24 of them violators. Among the first-request attempts
    the contrast is subtractive: both filters keep the same 11 valid ones, and C1 adds the violators.
  * A model reviewer checked the first version against the records and ran 30 mutations of the script; 15 survived.
    Its 16 findings were fixed before the commit: the test gaps (66 of 66 mutations are now caught), the missing cell
    gate, a split by repository rather than family, a guardrail on the share of valid attempts, the subtractive
    contrast, three missing caveats, the hard-coded standing, the unhashed `session.json` of natural tasks, and the
    plan's token budget and cost rows.
* **Reviews before the commit.** A model reviewer read the six parts other than the plan together, against the
  records. It traced every number and date it could and found none wrong. Its 15 findings were:
  * inconsistencies between the parts: five documents still said that the packet could not take the fresh attempts;
  * stale counts and dates;
  * a citation by item number that the new threat shifted;
  * two wordings that claimed more than the records ("realistic negatives", a "verified" bibliography);
  * the abstract's late label caveat;
  * a missing test of the merge's file-path check.

  Fourteen were fixed before this entry, and part of the fifteenth; its remaining part, logging this entry and
  removing the template's pending line, is done here. The plan's reviewer is above.
* **Verification** (the build session, 2026-11-24, with every part applied; the Docker daemon was restarted for it):
  * the tests: 1,464 collected, 1,444 offline and 20 Docker. In the build checkout, which holds the natural data, all
    1,444 offline tests and the 20 Docker tests passed; in a clone with the base snapshots copied in and no natural
    data, 1,435 passed and 9 skipped for want of the natural data;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte, and
    `scripts/build_training_selection.py --check` regenerates its two files byte for byte;
  * `scripts/verify_frozen_inputs.py`: OK, with 0 frozen files changed, 130 of 135 input hashes matching (the other 5
    are exempt analysis code), 4 of 4 snapshots, and the protocol and decision log append-only;
  * `scripts/check_abstract.py`: 1,893 of 1,900 characters; `paper/check_numbers.py`: 22 files, 0 findings;
  * a build from a clean copy of the tracked paper files: 76 pages, the references from page 23, no overfull box,
    LaTeX warning or undefined reference, one TODO (the author line), and no model, provider or agent-product name in
    the PDF text;
  * ruff: no new finding in the changed Python files;
  * the pre-push scan: 0 findings, exit code 0, in the working tree before the commit, with the private markers, the AIDev logins and the natural texts given; it is run again on the commit before the push.

### D83. A final review of `f3ae845` before the human review, and its corrections
Times are UTC, 2026-11-24. No run, recorded label, result, task record, frozen file or protocol line changed, and no
number in the paper changed; one generated table caption gained a sentence.
* **The review.** Four read-only model reviewers read `f3ae845`, each through one lens: the records (every statement
  that D82's commits changed, against the run records), consistency between the documents, the rules and privacy, and a
  skeptical practitioner who builds training environments from agent traces. For each lens, an adversarial verifier
  tried to refute every finding. Of 71 findings, 59 were confirmed, some with a corrected fix or severity, and 12 were
  refuted; several confirmed findings are one issue seen through two lenses. No number in the paper or in D82 was found
  wrong against the records. A fix agent applied the confirmed findings in a worktree. Two further read-only
  checkers then read its diff against the records, one for the paper, the generator and the tests, one for the
  documents. They found its changes correct and raised one medium, thirteen low and five trivial findings, all
  applied before this entry by the build session: among them the data card's sentence below, the ethics sentence
  scoped to the S9 and S9x download records (two S10 records hold task ids), a stricter check of Table 4's new
  caption sentence, tests that pin the new count words, the page lengths still given as 22, and the downstream
  plan's stop rule when the two mappers disagree.
* **The paper's privacy paragraph was false, and so was the sentence of D63 it came from.** It said that no record
  links a repository to a task, comment or person. The committed index and screening manifests give every natural
  task's and screened comment's AIDev repository id, which the download records map to the repository's URL, so the
  release links each natural task and screened comment to its repository and, on GitHub, to its pull request and its
  participants; the `{owner}` mask does not prevent that. The paragraph now says so, and whether the URLs stay before
  publication remains the owner's decision (D50, D63). `tests/test_third_party_records.py` now reads the ethics section
  as well: it forbids the old phrase and requires the new one. The data card said the same of the download records
  ("name no task, comment or person"); it now says that the S9 and S9x download records hold no task id or comment,
  and that an unmasked owner in a URL names an account that may be a person's, and the test pins the new sentence and
  forbids the old one.
* **Naming the model family and the agent product.** `STATUS.md` and `docs/internal_review.md` named the study's model
  family, and `docs/data_card.md` the agent product. They now use the paper's wording, one model family of one
  provider. One quotation in `docs/research/notes/training_and_datasets.md` carried a model identifier and now reads
  "[model identifier elided]". `paper/README.md` lists where the agent tool, its session directories or the commit
  messages' session trailer are still named (among them `data/controlled/README.md`, `data/manifests/`, the exported
  prompts and the ingestion module's name), and D14 and D47 name the model family. All of these fall under the owner's
  open decision on naming the models (D79, D80).
* **"The zeros of C3, C4 and B2."** Their false acceptance is 2/29 each, CS-02's two regression-only attempts, so the
  phrase misdescribed the rates it qualified. The sentences now speak of C3's, C4's and B2's acceptance of no violator,
  with its macros (`cv.c3`, `cv.c4`, `cv.b2`), and `paper/check_numbers.py` counts "zeros" and "zeroes" as count words.
* **Other corrections to the paper**, each in its section's header comment:
  * the repository tests' sentence (abstract, introduction, §3.3): both base-commit results follow from the label rule,
    whose regression norm the base tests are, and what the run measures is the added checks;
  * "structured contracts" became the correction-aware contracts (C3, C4), since C1 and C2 are contract conditions too;
  * the silent loss and the inversion follow largely from what each correction does, and C1's generator not testing
    the correction is what its template asks;
  * §2.3 and §8's labels item say that both label sources were validated on the reference;
  * App. C describes the earlier Harbor exporter's reward-directory defect (D51, D52);
  * Table 4's caption gained a sentence on how CS-01's violators break R-keep-meaningful through the correction's
    interface; `paper/make_tables.py` writes it only after checking it against the scenario, the reference contract,
    the reference checks' mapping and every violator's failing reference checks.

  The abstract has 1,897 of the 1,900 characters allowed. The PDF has 77 pages: Section 10 and the references from page
  23, Appendix A from page 27.
* **The documents.**
  * `README.md`: the claim as the paper now states it (D34's conjunction awaits the owner's confirmation); C1 is not a
    pipeline in use, and the baselines tied to practice were not built; the fresh attempts' context held harness
    material; the pre-push command with `-I` and `--natural-texts`; what the natural arm's screening records hold beyond
    identifiers (the commented files' paths, 120 checked model-written paraphrases, the URLs of 63 repositories with the
    refs fetched there); the test skip counts; the Layout block.
  * `STATUS.md`: the lead result with its scope; the protocol history to v0.12; the resume plan; four more owner
    decisions (the downstream plan, D81's idiom question, publishing the repository, the venue); the model reviews.
  * `docs/ownership_and_defense.md`, `docs/submission_readiness.md`, `docs/data_card.md`, `results/runs/README.md` and
    `constraints.txt`: the annotation-hours figure from the precision plan §9, the downstream plan as an owner item,
    stale statements, E1's counts, pip's install date, and smaller corrections.
  * `experiments/downstream_plan_v0.1-draft.md`: a stop rule that would have halted the naive arm on the very effect
    the plan studies; the learning signal of group-relative RL, which a group with one reward lacks; B2 as an
    alternative filter; the subtractive contrast's exception; E3's definition; the motivation's gated count; the
    scaffold's context (protocol §18.3); and two cost rows (26 generation records per natural family; tokens that
    include cache reads).
* **Corrections to earlier entries,** recorded here since the log is append-only:
  * D79's "450 assistant messages" that carry the model identifier: the committed controlled transcripts hold 439
    (CS-01 114, CS-02 162, CS-03 62, CS-04 101), and no committed version held 450.
  * D82's "both filters keep the same 11 valid ones, and C1 adds the violators": apart from CS-02-fresh-A-u1-4 and
    -u1-5, the two regression-only attempts, which C3 admits and C1 rejects (the plan's §9).
  * D63's sentence on the download records, which the paper and the data card repeated: as above.
  * D82 quotes "the zeros" wording, which this entry replaced.
* **Left as it is:** `data/controlled/README.md` still names the agent product (outside the fix's scope; the owner's
  naming decision).
* **Verification** (the build session, 2026-11-24, with every correction applied, the Docker daemon up):
  * the tests: 1,464 collected. In the build checkout all 1,444 offline tests and the 20 Docker tests passed; in a
    clone with the base snapshots copied in and no natural data, 1,435 passed and 9 skipped for want of the natural
    data;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte, the new caption
    check included, and `scripts/build_training_selection.py --check` regenerates its two files byte for byte;
  * `scripts/verify_frozen_inputs.py`: OK, with 0 frozen files changed, 130 of 135 input hashes matching (the other 5
    are exempt analysis code), 4 of 4 snapshots, and the protocol and decision log append-only;
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 22 files, 0 findings;
  * a build from a clean copy of the tracked paper files: 77 pages, Section 10 and the references from page 23,
    Appendix A from page 27, no overfull box, LaTeX or Biber warning or undefined reference, one TODO (the author
    line), and no model, provider or agent-product name in the PDF text;
  * ruff: no new finding in the changed Python files;
  * the pre-push scan: 0 findings, exit code 0, in the working tree before the commit, with the private markers, the
    AIDev logins and the natural texts given; it is run again on the commit before the push.

### D84. The owner's instruction to finalize: the author line, the licences, and the open owner decisions settled
Times are UTC, 2026-11-25. No run, recorded label, result, task record, frozen file or protocol line changed, and no
number in the paper changed.
* **The instruction.** The owner asked the build session to finalize the repository and to "infer all things", that
  is, to settle the open owner decisions itself, and said who the author is: the owner alone, with the address
  rsk239@cornell.edu given as the affiliation. The name in the author line, Raj Kashikar, is the one under which every
  commit of this repository is authored (the commits' author field), and Cornell University is the institution of the
  address's domain, cornell.edu. Each decision below was taken by the build session on that instruction. None is a
  review of the work by a person, and none claims a personal contribution that the records do not show.
* **The author and the paper.**
  * The author line is Raj Kashikar, Cornell University, rsk239@cornell.edu, in the paper, in `pyproject.toml` and in
    the new `CITATION.cff`. The PDF's author field is set.
  * The working-draft subtitle is removed: arXiv expects complete drafts, and the disclosure stays in the title note
    and the abstract. The date is fixed (November 25, 2026).
  * The AI-assistance paragraph (§9) names one author: the work was produced with an AI coding agent under the
    author's instructions, and the author is responsible for the content. Its list of what agents produced now also
    names the protocol and its amendments, the decision log, and this text in its drafts and revisions. The rest is
    unchanged: the model family stated without a name, and that no human wrote, reviewed or adjudicated the
    scenarios, the reference contracts, the labels or the internal reviews. No competing-interests statement is added;
    if one applies, the author adds it.
  * Section 10 gives the repository's address and its licences. The repository is public already, and its default
    branch is `claude/new-session-2khocq`: a query of GitHub's repository search on 2026-11-25 returned it with
    visibility `public` and that default branch.
  * §9's privacy paragraph says that the download records' URLs stay (below), and App. G's first paragraph says that
    the caveats on the build's process keep the wording of the analysis.
  * D79's defaults are adopted: the title; "an AI coding agent", with no model named; D72 and D75 reported by role and
    kind, without counts; costs per family only; future work without sizes; builder decisions disclosed as such.
  * The claim's wording is the paper's present statement of contribution (§1 Contributions, §6 Positioning), and D80's
    statement that the lead contrast is largely fixed by construction stands. D34's conjunction needed human labels.
  * The venue: an arXiv preprint, primary category cs.SE, cross-listed to cs.LG, at its present length. Endorsement
    for that category is checked at upload.
  * For arXiv, `references.bib` is uploaded with the source, and `main.bbl` left out, so that arXiv runs Biber: the local `main.bbl` is in
    format 3.2, which arXiv's default TeX Live 2025 does not read (`docs/submission_readiness.md`). The arXiv licence
    is CC BY 4.0.
  * The frozen pilot tables keep their recorded captions, as App. F explains: re-freezing them would change frozen
    files.
* **Licences.** The code is under the MIT licence (`LICENSE`). The data, documentation and manuscript text that the
  study created are under CC BY 4.0 (`LICENSE-DATA`). Third-party material keeps its own licence
  (`THIRD_PARTY_LICENSES/README.md`): the upstream code and the upstream lines in candidate patches and transcripts,
  and the records extracted from AIDev v5, under its CC BY 4.0 compilation licence with its attribution.
  `pyproject.toml` declares `license = "MIT"` and the author, and requires hatchling 1.27 or later for these fields; an
  install from a scratch copy with `-c constraints.txt` reproduced the pinned versions and the new metadata.
  `THIRD_PARTY_LICENSES/README.md` now also lists the fresh attempts' patches (`tasks/*/strata/fresh-v1/candidates/`)
  among the paths that hold upstream code. `CITATION.cff` declares MIT for the software and states the split in its
  message, since a list of licences there would mean alternatives. `LICENSE-DATA` leaves out upstream code and
  quotations from other works, and the package's sdist holds the package only.
* **The scan.** `scripts/scan_tracked_files.py` reports every e-mail address that is not on its allowlist, so it
  reported the author's address in each file that now gives it. The address is added to the allowlist, with its
  reason, as the scanner's other public addresses are. A new test in `tests/test_scan_natural.py` shows that it alone
  is allowed, in any case, and that another address at the same domain, or one that only starts with it, is still
  reported; with the entry removed, the test fails. The scan is otherwise unchanged.
* **Models and records.**
  * The models stay unnamed in the paper and in the documents, as the owner's rule of no model identifiers in
    repository files asks.
  * The committed controlled transcripts keep their `model` field as the raw session record: redacting it would change
    frozen inputs whose hashes the runs record.
  * The commit messages' co-author and session lines stay; they are in pushed history.
  * The git history is not rewritten. It is the study's provenance: the frozen-input check compares with `c5ede4c`,
    `paper/make_tables.py --design` reads the protocol's early versions, and the records cite commit hashes, all of
    which a rewrite would change. A rewrite would also need a force-push and could not recall copies already fetched
    from the public repository. The pushed history therefore keeps the material that `STATUS.md` lists, the owner's
    context among it.
  * The third-party data and downloads kept outside the repository are kept; a re-run needs them.
* **Builder decisions and rules.**
  * The builder decisions that awaited review are adopted as recorded, without a review: D63's defaults, D64's
    (deviation (i) and decision 17 among them), D69's privacy-tool defaults, D72, D73's reading of when D19 runs,
    D77's on the harness relay, and D80's four. The paper still marks those of the natural arm and the privacy tools as
    builder decisions that no person reviewed (§2.1, §8, §9, App. A, App. B, App. G), and says that the build session
    adopted them on the owner's instruction; D80's four concern the paper's own text and are not marked in it.
  * S10's rejections stand as D59 records them.
  * Pull-request review comments do not count as in-session user corrections for the claim. The natural arm stays a
    set of exploratory case studies, reported per family (D64, decision 1).
  * The screening download records keep the fetched repositories' URLs: they are public and needed for provenance and
    for AIDev's attribution. The paper's ethics paragraph and the data card say what they link (D83).
  * The scan keeps its present scope: `--aidev-logins` loads the first sample's logins and names, and the extension's
    are loaded when its S10 is redone. Standard-library import lines are not idioms, so D81's remaining finding stays a
    finding of the optional mode.
  * The acceptance gate keeps its review rules (DOCU-23, D51) and keeps checking the condition contracts. A provenance
    review is to be recorded in a sidecar beside `provenance.json`, which D47 froze. `merge-reviews` may append human
    labels to the frozen candidate files, the reference contracts and the fresh attempts' stratum files; the
    decision-log entry that records a merge will give the new hashes.
* **Not run and not spent.** No spending was approved, so none is made: no second model family, no human reviewers,
  no `natural-pr-v2`, no controlled expansion and no downstream training. The plan stays a draft, not adopted. SWE-chat
  stays unused, its terms not accepted (D4).
* **What a decision cannot settle.** These need people, money or the owner's own act:
  * human labels, two reviewers per task;
  * the provenance reviews that set eligibility, and human coding of the S9 screening;
  * the author's own reading of the paper and of each reference before upload: the brief requires that the human
    authors review and take responsibility for the work, and every check so far is by model agents;
  * any upload, submission or contact with an endorser, which needs the owner's explicit instruction (the brief).
* **Documents brought into line:** `README.md` (the status box, the licence, the citation, and the passages that called
  these decisions open), `STATUS.md` (the settled decisions under their own heading), `docs/submission_readiness.md`
  (the status, the decisions and the checklists), `docs/ownership_and_defense.md` (§2.3 and §4), `docs/data_card.md`,
  `docs/annotation_guide.md`, `THIRD_PARTY_LICENSES/README.md`, `paper/README.md`, the docstrings of the scanner and
  of `paper/check_numbers.py`, and the paper's sentences on builder decisions that awaited the owner's review (§2,
  §8, §9, App. A, App. G's first paragraph, App. I). App. G's caveats keep their wording, which records the state when
  the run was analysed.
* **The final review.** Before the commit, three read-only model reviewers read the working tree, one each for the
  paper, the documents and the rules, and an adversarial verifier checked each lens's findings. Of 53 findings, 50
  were confirmed and 3 refuted; several confirmed ones are one issue seen through two lenses, and all were applied
  before the commit. The most important: the scanner's new test wrote three addresses that the scan would report;
  §2 and App. A credited the owner with adopting decisions that the build session took; `THIRD_PARTY_LICENSES/`
  still called the licence undecided; §9 still called the URLs' fate open; and the data card still said that the
  owner's identity appears only as the commit author.
* **Verification** (the build session, 2026-11-25, on the final working tree; the Docker daemon was restarted for it):
  * the tests: 1,465 collected, 1,445 offline and 20 Docker. In the build checkout all 1,445 offline tests and the 20
    Docker tests passed; in a fresh clone with the base snapshots copied in and no natural data, 1,436 passed and 9
    skipped for want of the natural data. The new scanner test fails with the allowlist entry removed;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte, and
    `scripts/build_training_selection.py --check` regenerates its two files byte for byte;
  * `scripts/verify_frozen_inputs.py`: OK, with 0 frozen files changed, 130 of 135 input hashes matching (the other 5
    are exempt analysis code), 4 of 4 snapshots, and the protocol and decision log append-only;
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 22 files, 0 findings;
  * a build from a clean copy of the tracked paper files: 77 pages, Section 9 on page 22, Section 10 and the
    references from page 23, Appendix A from page 27; no overfull box, LaTeX or Biber warning or undefined
    reference; no TODO and no `UNFILLED` marker; the PDF's title and author fields set; no model, provider or
    agent-product name in the PDF text;
  * the package's metadata, from an install of a scratch copy with `-c constraints.txt`: `License-Expression: MIT`,
    the licence file, the author with the address and the repository URL; the pinned versions reproduced;
  * ruff: no new finding in the changed Python files;
  * the scan: the generic rules give 0 findings in the working tree; the pre-push scan, with the private markers, the
    AIDev logins and the natural texts given, gives 0 findings and exit code 0 before the commit, and is run again
    on the commit before the push.

### D85. CMA-v2: a post hoc audit of where the labels and the requirement-list verifiers accept the same changes (App. J)
Times are UTC, 2026-12-09. No run under `results/runs/`, recorded label, result, task record, frozen file or protocol
line changed. The paper's abstract, lead numbers, tables and conclusions are unchanged; an appendix, its tables and
pointer sentences are added.
* **The question.** D19's labels rest on the reference checks RC, written from the reference contract, and the
  regression norm RN, the base's tests that pass on the reference. The independent labeler IL is written from the
  reference contract too, and the requirement-list verifiers C1 to C4 from requirement lists reconstructed from the
  first request (C1, C2) or from the whole session (C3, C4, whose lists cover every requirement of the reference
  contract). Checks with a common derivation can fail together (`knight1986independence`), and the essay cited in §1
  (`guo2026production`) argues that requirements include unstated ones and that existing tests can miss an important
  constraint. CMA-v2 asks, on recorded attempts and on perturbations constructed for it, where the labels and those
  verifiers accept the same change, and what, if anything, rejects it.
* **Standing.** Post hoc and exploratory (not pre-specified): it was designed after `fresh-v1`, `natural-pr-v1`, the
  paper's internal reviews, an 8-mutant CS-02 pilot of the mutation harness and a review of the plan's first version
  (CMA-v1) were known, and that review's counts (plan §0.2, threat 8) already held the 11 CS-02 attempts of the primary
  count and the session agent's tests they fail. It is not a protocol amendment, and `experiments/protocol.md` is
  unchanged. Every label is a model proposal, and the witness checks that reject anything the labels accept (B1a's and
  B2's; B1u's cannot, since RN holds them), the two mappers that classed them, the perturbations and the
  differential-execution (DX) probes were all written by model agents. No hypothesis is tested.
* **Plan and lock.** The plan, `plan_frozen.md` (sha256 `ba4bbcf0dca9b448…`), was frozen before any grading under it;
  only the pilot had been graded. The lock, `prereg_lock.json`, written at 03:05:23Z before the first pair was graded,
  records the plan's sha256, the code revision `797d62c`, harness 0.3.5, the images, and the sha256 of the probe, the
  analysis and the probe's tests, the check map, the population, and each task's regression norm, DX record and DX
  compare module. The other inputs the plan reads (the `fresh-v1` records, the verifier specs, the task records) are not
  hashed in the lock; they are tracked files, unchanged from that revision to this entry's commit. The probe
  (`scripts/mutation_probe.py`), the analysis (`scripts/mutation_audit_analysis.py`) and their tests are committed byte
  for byte as the lock recorded them (`24d59ff`).
* **What ran.** Phase 0, the primary count, reads recorded data and grades nothing: LBQ, the `fresh-v1` attempts that
  D19 labels valid and that every gated list source (C1 to C4 and IL, each where it accepts the reference) accepts, but
  that fail a qualifying check of a witness source (B1u, B1a or B2). A check qualifies when both blind mappers class it
  as following from a user statement or correction, or as preserving behaviour that the base and the reference both
  pass. Phase 1 graded constructed violations (V), semantics-preserving variants (SP), correction reverts (CR) and
  generic mutants (GM) with every source and with DX against the reference: the rows, V, SP and CR in both repeats, and
  GM in the first and, by the plan's rule (§7.5), in the second for every item whose first class asks for it and a
  seeded sample of the rest; 3,680 graded pairs, each a pass or a task failure, none with an infrastructure outcome. The
  two core repeats gave the same verdict on all 570 core pairs, and the repeat-1 outcomes of the 8 pilot mutants equal
  the pilot's for every grader (72 of 72; R10).
* **Deviations and extensions** (`deviations.md`, plan §14):
  * Dev-1: a container restart stopped the driver during stage `gm`; a resume script re-entered every stage in the
    frozen order, no pair with a final record was graded again, and no result file was edited. 8,572 s of the
    18,000 s budget were used.
  * Dev-2: the plan's text expected 28 attempts in its sensitivity count S0c; its own definition gives 26, which the
    analysis reports. Text only.
  * Ext-1 (E1), decided after Phase 0 and before any Phase 1 metric was computed: each task's locked DX compare module
    graded the 80 registered `fresh-v1` attempts twice each (160 gradings, none with an infrastructure outcome); the
    join keeps the 79 attempts that the analysis keeps.
  * Note-1: Phase 0 of the full analysis equals its Phase 0-only output except a column that Phase 1 fills.
  * Ext-2 (E2), decided after the Phase 1 metrics were seen: a description of the generic mutants and correction
    reverts that change a base-held behaviour, with every label's and source's verdict. It grades nothing.
  * Dev-3: the plan proposed its paper changes to the owner; under D84's instruction the build session applied them.
    The owner adjudication that the plan names (§11) is not settled by this.
* **Results** (App. J; `results/analyses/mutation-audit-v2/README.md`):
  * Phase 0: LBQ holds 0 of 10, 11 of 17, 1 of 13 and 0 of 10 valid attempts (CS-01 to CS-04), 12 of 50 pooled, from
    two families and 4 distinct sets of failing checks. Every witness is model-written: B1u cannot reject a D19-valid
    attempt, since RN holds the base tests. The 11 of CS-02 are failed by B1a alone, all by its test that a storage
    sees the writes of another storage opened on the same file; 10 come from configuration B and 1 from A. The CS-03
    member is disputed: the qualifying check it fails is classed as following from the request to keep acronyms, but
    the attempt keeps `NASA` and writes `NASA'S Rocket`, changing the letter after the apostrophe, a rule of the base
    that no statement covers. Read by the failing aspect, the pooled count is 11 of 50.
  * E1: the valid CS-02 attempts that DX finds changing a base-held behaviour are exactly LBQ's 11; the labels, every
    list source, RC, B2 and B1u accept them, and B1a rejects them. DX's expected values are the reference's outputs,
    but the behaviours it probes in CS-02 were chosen from the ids of B1a's checks (plan §5.2), so it corroborates
    these differences rather than finding them independently. In CS-03 two valid attempts differ on a base-held
    input, `titleize("user_ID")`, keeping `ID` as an acronym, which is one reading of the request.
  * Phase 1, V: for every constructed violation DX found a stable difference on a group that it targets. In CS-02 both
    labels accept 5 of the 10; 4 of those are accepted by every list source too and rejected only by B1a, from whose
    checks their targets were chosen.
  * E2: 93 of the 158 generic mutants and correction reverts outside the 8-mutant pilot change a base-held behaviour. In
    CS-02 both labels accept 8 of 34; every list source, RC, B2 and B1u accept them too, B1a rejects 4, and nothing
    rejects the other 4, which change what reading from or writing to a closed storage does. In CS-03 the labels accept
    9 of 29 that C1, C2 and B2 reject (C3 and C4, 6 of them). In CS-01 and CS-04 the labels reject every such change.
  * What it does not show: the CS-02 pattern rests on one family and one kind of behaviour (all 11 attempts fail the
    shared-file test), with model-written witnesses and probes; a base-held difference is not by itself a violation; and
    whether the three CS-02 behaviours (two storages on one file, writing after a change of directory, writing through a
    symbolic link) are requirements of the task is the owner's adjudication, which stays open (`STATUS.md`, Blocked):
    the CS-02 user keeps a single TinyDB instance open, and the reference contract asks that a database opened on the
    file afterwards sees the writes, while the shared-file test keeps two storages open on one file (plan §11, threat
    4).
* **The records.** `results/analyses/mutation-audit-v2/` publishes the plan, the lock, the deviations, the driver
  scripts and logs, the populations, the mapping, each task's preflight, regression norm and DX record, both repeats'
  results, the smoke test, the pilot, the analysis, E1 and E2, with a manifest of each of those files' sha256 and
  origin, and a README. The two driver scripts had the run's scratch and worktree paths replaced by the placeholders
  `<OUT>` and `<WT>`, and the lock had the plan's scratch path replaced by its published name, each original's sha256 in
  the manifest; the plan keeps its paths, since its bytes are what the lock hashes. Not published: the per-pair logs
  (each record holds its log's sha256), the pilot's selection and summary, and the generated DX probe modules. * The
  probe modules: the first copy carried them, and the scan reported a line in each, the line that holds the probe's
  snippets, which contains common Python statements that are also code lines of a natural task's patch or verifier. The
  scanner is not changed. The modules are left out, and `scripts/cma_v2_extension.py dx-modules` rebuilds them from the
  committed probe and each `dx/record.json` and checks them against the sha256 recorded in `record.json`,
  `preflight.json` and the lock; all 8 rebuild exactly. * `scripts/cma_v2_extension.py regenerate --check` rebuilds the
  analysis, E1 and E2 from the committed records, compares the bytes and runs the module check. *
  `THIRD_PARTY_LICENSES/README.md` lists the populations, the pilot's mutants and the mapper packets, which hold
  upstream code.
* **The paper.** Appendix J (`paper/sections/app_common_mode.tex`) reports CMA-v2 as post hoc and exploratory, with
  three tables from a new mode, `paper/make_tables.py --common-mode DIR` (macros `\cmv`; `paper/generated/common_mode/`,
  `paper/evidence_ledger_common_mode.md`). The mode refuses a directory whose records (the analysis, E1, E2, the lock,
  the plan and the gradings) differ from its manifest, or whose standing is not post hoc and exploratory, and checks its
  outputs for model and agent-product names as the design mode does. `paper/check_numbers.py` reads the namespace.
  Pointer sentences are added in §2, §3 (B1), §7, §8 (item 1), §9 (the AI-assistance list) and §10 (the modes), with
  rows in App. I. Five references are added (`jimenez2023swebench`, `huang2026deepswe`, `abrich2026sideeffect`,
  `konstantinou2024oracles`, `knight1986independence`), each checked at its source on 2026-12-09 as its comment in
  `references.bib` records, and the essay's URL was checked again.
* **Tests.** `tests/test_make_tables_common_mode.py` (new); `tests/test_cma_v2_extension.py` gains the module rebuild
  and a changed reference digest; `tests/test_check_numbers.py` gains the appendix and the namespace.
* **The review.** Before the commit, four read-only model readers checked the write-up against the records: Appendix
  J in two parts, the records' README with this entry, and the other changed documents. Each was told to check every
  factual claim and to report only real problems. The build session checked each reported problem against the
  records before acting; a later stage that set agents to refute each problem was stopped once every problem had
  been checked that way. Every reported problem held, and each was corrected before the commit:
  * the construction rule: C3's false acceptances fall from 2/29 to 0/29 through an upstream test, not through the
    session agent's tests, and 2 of the 13 added false rejections are CS-03 attempts that write `David'S Code` where
    the base and the reference write `David's Code`; the appendix had left both out (recomputed from
    `results/runs/fresh-v1`: C3 with the upstream tests alone gives 0/29 and 0/50, with the session agent's base-held
    tests alone 2/29 and 13/50);
  * the probe: the CS-02 behaviours it probes, and CS-03's apostrophe group, were chosen from the ids of B1a's checks
    (plan §5.2), so DX corroborates the CS-02 differences rather than finding them independently; the appendix, both
    READMEs, STATUS and this entry now say so;
  * the sources: RC and IL are written from the reference contract, RN holds the base's upstream tests, and C1 to C4
    are written from reconstructed lists; several passages had said that all of them come from one reconstructed
    list;
  * the standing: the 8-mutant pilot was graded before the plan was frozen, and a review of the plan's first version
    had already counted the 11 CS-02 attempts and the tests they fail; the lock does not hash every input; the code
    that rebuilds the tables is in `scripts/` and `paper/`, not in the records' directory;
  * counts and words: the semantics-preserving variants are not violations; of the 9 CS-03 generic mutants that both
    labels accept, C3 and C4 reject 6, not all; the probe table counts the 79 attempts that `fresh-v1` keeps, not the
    80 graded; the 158 generic mutants and reverts are those outside the pilot; 1 of the 4 CS-02 generic mutants that
    nothing rejects changes only what reading from a closed storage does, which "writes to a closed storage" missed;
    "one behaviour" now says that all 11 attempts change the shared-file behaviour, and some also the change of
    directory or the symbolic link;
  * the adjudication: the records bear on it without settling it (the CS-02 user keeps a single TinyDB instance open,
    the reference contract asks that a database opened on the file afterwards sees the writes, the shared-file test
    keeps two storages open on one file, and the scenario records file permissions as not scored); the appendix, the
    READMEs, STATUS and this entry now say so, and it stays open;
  * `paper/make_tables.py --common-mode` checked the analysis, E1, E2, the lock and the plan against the manifest, but
    not the gradings whose rows it counts; it now checks them too, with a test that a changed grading is refused and
    nothing is written, and it gained the macros `gm.<family>.both.<c1 to c4>` for the CS-03 sentence, with a test;
  * smaller ones: the records README's `dx-fresh --run` command lacked its `--out`; the lock's path redaction was
    misdescribed (the lock holds no placeholder; the driver scripts do); the ethics paragraph's list of ledgers lacked
    the audit's; a pointer sentence in §2 split a premise from its conclusion; README's lessons now say that item 9
    comes from the post hoc audit; App. J's title in `paper/README.md`; the test counts, after the added test.
  * Left as recorded: `analysis/analysis.md` and `analysis/analysis.json`, written by the locked analysis code, say
    "pre-registered in a scratch plan hashed before grading"; changing them would break the locked bytes, so the
    records' README says what the phrase means.
* **Verification** (the build session, 2026-12-10, on the final working tree; a container restart during the checks
  stopped the Docker daemon, which was started again for the Docker tests):
  * the tests: 1,572 collected, 1,552 offline and 20 Docker; in the build checkout all 1,552 offline tests and the 20
    Docker tests passed. A first full run, on 2026-12-09, failed the repository scan's test: the records' README and
    the manifest quoted a statement of the probe modules that is also a code line of a natural task, and the
    quotation was replaced by a description. In a copy of the files to be committed, without base snapshots or
    natural data, CMA-v2's three test files and `tests/test_check_numbers.py` gave 134 passed and 8 skipped, the 8
    for want of the snapshots;
  * `scripts/cma_v2_extension.py regenerate --check`: the analysis, E1 and E2 regenerate byte for byte, and the 8
    probe modules rebuild to their recorded sha256; every mode of `paper/make_tables.py` and `paper/make_figures.py`
    rewrote its outputs byte for byte, and `scripts/build_training_selection.py --check` regenerates its two files
    byte for byte;
  * `scripts/verify_frozen_inputs.py`: OK, with 0 frozen files changed, 130 of 135 input hashes matching (the other 5
    are exempt analysis code), 4 of 4 snapshots, and the protocol and decision log append-only;
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters, the abstract unchanged; `paper/check_numbers.py`: 23
    files, 0 findings;
  * a build from a clean copy of the paper's files to be committed (TeX Live 2023, Biber 2.19): 81 pages, Section 10
    and the references from page 23, Appendix A from page 27, Appendix J on pages 78 to 81; no overfull box, LaTeX or
    Biber warning or undefined reference; no TODO and no `UNFILLED` marker; the PDF's title and author fields set; no
    model, provider or agent-product name in the PDF text;
  * ruff: no new finding in the changed Python files;
  * the scan: with the private markers, the AIDev logins and the natural texts given, 0 findings and exit code 0 on
    the working tree before the commit; it is run again on the commit before the push.

### D86. Release v0.1.0: a final audit, its corrections, and `main` as the default branch
Times are UTC, 2026-12-10. No run under `results/runs/`, recorded label, result, task record, frozen file or protocol
line changed. The paper's abstract, numbers, tables, figures and conclusions are unchanged; its date, the label of a
post hoc split, a note in App. D and the release name in §10 changed.
* **The instruction.** The owner asked the build session to wrap the work up: to make a `main` branch ready for
  public viewing, to push it once as the owner, to prepare a release, to audit the work first, and to say whether the
  goal of the original instruction was met (trustworthy trace-derived coding tasks, a narrowly scoped benchmark, an
  experimental result that survives scrutiny, and a manuscript that could become an arXiv preprint after human
  review).
* **The audit.** A read-only audit of commit `4281360` by five agents, each with its own lens (the tasks and the
  benchmark; the result; the manuscript; the public surface; privacy, rights and the owner's rules), and a sixth that
  rechecked their findings against the files and kept, downgraded or rejected each. The build session checked every
  kept finding against the files before acting on it. The verdicts, as the checking agent left them:
  * the tasks: partly met. The transcript, scenario and verifier hashes, 144 of 144 evidence quotes and the
    reconstruction checks match the records, and each scenario's first request and correction appear word for word in
    its transcript; but the tasks stay `pending_review` (`tracecontract accept-task --dry-run` exits 1), one model
    family made every artifact, and the CS-02 difference below was unrecorded;
  * the benchmark: partly met. The tasks work as a reproducible measurement harness over four small families with a
    closed set of conditions, but the README did not describe them as a benchmark, and no documented command scores an
    outside verifier across a pool of candidates;
  * the result: met, as a descriptive result. The planned measure was committed before the first fresh attempt
    started, the audit recomputed the numbers it traced and the generators reproduce their outputs byte for byte, and
    the repository already says that the lead contrast is largely fixed by construction; but the split of B1's
    rejections by the checks' origin was not labelled post hoc everywhere, and the README's lessons dropped the
    natural arm's counter-cases;
  * the manuscript: met, for a preprint after human review. A rebuild gives 81 pages and no overfull box, every cited
    key is defined with a dated check record, the source package compiles on its own, and both citations of the
    industry essay match its text;
  * the public surface: not ready as it stood, but close. The README said 77 pages, the paper and `CITATION.cff`
    carried the date of D84, STATUS kept round 5's working notes, and the git history question below was open.
* **Corrections** (each checked against the files first):
  * README: 81 pages; an AI-assistance statement in the status box; the B1 split labelled post hoc, exploratory (not
    pre-specified), as in the pilot, in the findings and the lessons; B2's inputs (the whole transcript and no
    contract; its generator also had the base and the reference diff); the lessons introduced as untested beyond
    these tasks, and lesson 3's caveat given the natural case studies where the correction-aware verifiers accept
    correction violators (NP-04, NP-19; §7); a limitation on the asymmetric review of the reference checks (§8, item
    2); the caveat that only the four independent-label specs record a freeze time; and a section "Scope as a
    benchmark": what the tasks measure, the candidates, the labels, what they do not cover, and how far the present
    commands score another verifier;
  * the paper: the date, December 10, 2026; the post hoc label on the B1 split in §1, §3.3 and §7; "the owner, the
    paper's author" in §2; the release name in §10; and the CS-02 note in App. D;
  * CS-02: the scenario registers `R-new-content` (a successful write leaves exactly the new data) as inferred, while
    the reference proposal and the reference contract record it as explicit, quoting a phrase of the first request
    that R-atomic's quote also contains. The frozen records stay as they are, `data/controlled/README.md` among them;
    App. D and the data card now state the difference;
  * `scripts/preflight_final_run.py`: when the Docker daemon did not answer, `docker ps -q` printed nothing, and the
    host counted as idle. A daemon that does not answer, or no `docker` command, is now a problem, with a test in
    `tests/test_preflight_run_rules.py`;
  * `experiments/natural_workflow/natural_phase.js`: P6's order check reads the phase-end log from `origin/main`
    instead of the development branch;
  * licences: `THIRD_PARTY_LICENSES/README.md` gains the dataset of the natural chat arm (Trace Commons at revision
    `112ebd4d`, CC BY 4.0, with the files that hold what was extracted from it) and the six verifier files that copy
    upstream code as oracles; `LICENSE-DATA` and the README's licence paragraph name Trace Commons with AIDev v5;
  * public notes: STATUS replaces round 5's working notes with what remains for the natural arm and splits the owner
    decisions into a settled list and an open one; STATUS, the data card and the internal review describe the material
    that pushed commits still hold by kind, without commit pointers; build-host paths give way to descriptions; and the
    notes on the essay's publisher (`docs/research/notes/sfdata.md`, the fact-check and the download record) drop
    details of pages other than the essay that no document uses;
  * records: `paper/references.bib` and `docs/research/verified_bibliography.md` list the 11 entries whose check is
    recorded only in the bibliography, with their dates; `CITATION.cff` gives 2026-12-10; `paper/README.md`,
    `docs/submission_readiness.md` and `docs/ownership_and_defense.md` are brought up to date, and the readiness notes
    add 2 checks for the author: a new related-work search, and the abstract's missing post hoc label.
* **Not changed.**
  * The abstract, by the owner's standing instruction: its sentence on the tests the session agent added carries no
    post hoc label. `docs/submission_readiness.md` gives a wording that fits (1,899 of 1,900 characters), for the
    author to decide.
  * 2 findings that the checking agent rejected: that an exported research prompt and the research notes describe the
    essay's publisher beyond the essay. The exported prompt records the instruction that was run, and the essay itself
    supports the notes' wording.
  * `\pdfoutput=1` in the paper's source (optional), and a link to the PDF in the README, which waits for the release
    to be published.
  * The git history. Commits already pushed hold material that was later removed from the working tree (STATUS,
    owner decisions). The privacy lens, kept by the checking agent, found that D84's decision not to rewrite it was the
    build session's reading of the owner's instruction to settle the open decisions, not the owner's own words, and
    asked that the owner decide. A rewrite would change every commit hash, `c5ede4c` and `cbb8dcd` among them, which
    `scripts/verify_frozen_inputs.py`, `paper/make_tables.py --design` and the records name, and would need a
    force-push; it cannot recall copies already fetched. No history was rewritten, and the question is put to the
    owner.
* **The release.** `main` is created at the commit of this entry, with the full history (the frozen-input check and
  `--design` read earlier commits), and becomes the repository's default branch; `claude/new-session-2khocq` stays at
  the same commit. A draft GitHub release `v0.1.0` targets that commit, with the PDF built from it attached;
  publishing the draft, which creates the tag, is the owner's step. The repository's description and topics are set
  from the README's wording.
* **Verification** (the build session, 2026-12-10, on the final working tree, with the Docker daemon up):
  * the tests: 1,573 collected, 1,553 offline and 20 Docker; in the build checkout all 1,553 offline tests and the 20
    Docker tests passed;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` regenerates the published analysis byte for byte and rebuilds
    every probe module to its recorded sha256; `scripts/build_training_selection.py --check` regenerates its two files
    byte for byte;
  * `scripts/verify_frozen_inputs.py`: OK, with 0 frozen files changed, 130 of 135 input hashes matching (the other 5
    are exempt analysis code), 4 of 4 snapshots, and the protocol and decision log append-only. A first run failed: the
    CS-02 note had been added to `data/controlled/README.md`, a frozen file; that edit was undone and the note moved to
    the data card;
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters, the abstract unchanged; `paper/check_numbers.py`: 23
    files, 0 findings;
  * a build from a clean copy of the paper's files to be committed (TeX Live 2023, Biber 2.19): 81 pages, Section 10
    on page 23, the references from page 24 (page 23 after D85), Appendix A from page 27, Appendix J on pages 78 to
    81; no overfull box, LaTeX or Biber warning or undefined reference; no TODO and no `UNFILLED` marker; the date
    December 10, 2026 on page 1; the PDF's title and author fields set; no model, provider or agent-product name in the
    PDF text;
  * ruff: no new finding in the changed Python files;
  * the scan: with the private markers, the AIDev logins and the natural texts given, 0 findings and exit code 0 on
    the working tree before the commit; it is run again on the commit before the push.

### D87. The bench: an outside verifier graded on the controlled pool and scored as the published conditions are
Times are UTC, 2026-12-15. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol line
or analysis code changed. The paper is unchanged.
* **The instruction.** The owner asked the build session to continue until the goal of the original instruction is
  met, to commit along the way and push to `main`, and to clean the repository up for a public release in a final
  commit. D86's audit rated the benchmark partly met: no documented command scored an outside verifier across a pool of
  candidates.
* **What was added.** `tracecontract bench` and `tracecontract bench-score` (`src/tracecontract/bench.py`), a guide
  (`docs/benchmark.md`) and tests (`tests/test_bench.py`, offline; `tests/test_bench_docker.py`, Docker):
  * the pool: the 79 fresh attempts of `fresh-v1` that its analysis counts (CS-02-fresh-A-final-1 stays excluded), each
    with the label of the published analysis (D19's proposed labels); the four reference solutions are graded too and
    reported apart, as the analysis' sanity check reports them, and never counted in a rate;
  * a submission: per task, a directory of process-separated pytest checks in the format of the published verifiers,
    which must pass their linter (every published process-separated verifier does, and the checks found in each equal
    its frozen spec's check list); a symbolic link in it is refused;
  * grading: `docker_runner.verify_candidate` in the task's image, built from its pins when missing, with the run's
    limits and, by default, its 3 repeats; a sandbox harness other than the one the run's results record
    (`tc-harness/0.3.5`) is refused, and other repeats are said in the report; `bench.json` records the image ids on
    the host beside the ids the run recorded, and the code revision, with `+dirty` when tracked files differ from it,
    as `evaluate` records it;
  * scoring: the analysis' own functions (`build_rows` under the run's label rule, `distinct_patch_rows`, `summarize`,
    and for the second labeling `independent_label` and `_labeling_rates`), the submission beside every published
    condition, which the same functions score from the run's recorded outcomes;
  * `--baseline CONDITION` grades a published process-separated verifier's frozen tests as a submission, after
    checking that the copy hashes to the content hash the run recorded;
  * every report says that its score is post hoc: the pool, its labels and each published verifier's outcome on each
    attempt are public, and the published verifiers' tests were graded in `pilot-v0.3.3` (2026-11-18), with the
    content that `fresh-v1` graded, before the first fresh attempt started (2026-11-21), which a test checks against
    the records;
  * an output directory inside `tasks/`, `results/` or `snapshots/` is refused, and nothing is written there.
* **Two constraints kept.** `scripts/build_training_selection.py` records the sha256 of every module that importing
  the analysis loads, and its `--check` compares byte for byte. So `VerifierCondition` (`schemas.py`) gains no member:
  a submission's spec is a subclass of `VerifierSpec` whose condition is the literal `submission`, which the task's own
  specs refuse to load; and the bench is not imported by the analysis, which a test checks. `contract.py`, whose hash
  the natural run's analysis records, is not changed either.
* **The scorer's check.** Scoring each published condition's recorded outcomes (C1 to C4, B1, B2) reproduces
  `results/runs/fresh-v1/analysis.json` in every field compared: the false acceptance and false rejection counts,
  rates, macro averages, cluster-bootstrap and exact intervals and their degeneracy flags, the infrastructure counts,
  the per-task and per-family tables, the sensitivity without infrastructure outcomes, Youden's J, the
  non-inferential flag, the tasks with an accepted negative, the counts by negative type, the reference solutions'
  outcomes (`sanity`) and the second labeling (`independent_labeling.conditions`).
* **A finding: rebuilt images get other ids.** In this session's new container, the images rebuilt from the same pins
  got the recorded tags but other ids: CS-01 `sha256:741e5529…` (recorded `sha256:d6a5a665…`), CS-02 to CS-04
  `sha256:8acb4191…` (recorded `sha256:035acd76…`). `tracecontract evaluate` refuses an image whose id differs from the
  one `snapshot.json` records (`evaluate.image_problem`), so the recorded runs cannot be graded again with `evaluate`
  in a fresh clone; `tracecontract grade` and the bench use the rebuilt image, and the bench records both ids and says
  so in its report.
* **The re-grading.** The five process-separated published verifiers (C1 to C4 and B2), graded as submissions over
  the whole pool in the rebuilt images with the run's limits and repeats by the code of this commit, are compared with
  the run's outcomes in the next entry. A first pass of C1, made with this entry's code before its last changes (the
  reference solutions, the second labeling, the harness check, the notes and the `+dirty` revision), gave the run's
  recorded outcome, and the recorded status of every check, on each of the 79 attempts: 24 of the 29 invalid ones
  accepted and 13 of the 50 valid ones rejected, as published.
* **A read-only review** of the bench's design, made while it was written, suggested the reference solutions, the
  second labeling, the harness check, the note on repeats, the refusal of links and the post hoc note; all of them were
  taken. It also suggested reporting the sensitivity view and paired comparisons for a submission; they are not
  reported, and the guide says the bench reports the primary measures, the sanity check and the second labeling.
* **Also changed.** `tests/test_third_party_records.py`: the test of the natural arm's S10 wheelhouse record skipped only
  when the image cache directory was missing, but building any sandbox image creates that directory, so in a fresh
  environment without the natural arm's wheelhouses the test failed. It now skips unless one of the recorded
  wheelhouses is present. README ("What is in the repository", "Scope as a benchmark", the test counts) and STATUS
  describe the bench.
* **The environment.** This session ran in a new container: the virtual environment, the Docker daemon, the base
  snapshots and TeX Live were set up again, and the clone was made complete (`git fetch --unshallow`), which the
  frozen-input check needs, since it compares with `c5ede4c`. Docker Hub refused the pinned base image's pull (HTTP
  429), and it was pulled by the same sha256 digest from a registry mirror; the digest fixes the content. The private
  markers file and the natural arm's data were not available here, so the scan ran its generic rules only.
* **Verification** (the build session, 2026-12-15, on the working tree of this commit):
  * the tests: 1,606 collected, 1,584 offline and 22 Docker. In this container, with the base snapshots built and
    without the natural data, 1,573 offline tests passed and 11 skipped (9 for want of the natural data, 2 for want
    of files kept outside the repository where the natural arm was built), and the 22 Docker tests passed;
  * `tracecontract bench --baseline full_plain --tasks CS-02 --repeats 1` graded the 19 analysed CS-02 attempts and
    the reference solution and gave C3's published CS-02 numbers (2 of 2 invalid attempts accepted, 0 of 17 valid ones
    rejected, the reference passed), with the report's notes on the repeats and the rebuilt image;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` and `scripts/build_training_selection.py --check` pass;
  * `scripts/verify_frozen_inputs.py`: OK, with 0 frozen files changed, 130 of 135 input hashes matching (the other 5
    are exempt analysis code), 82 new files beside them, 4 of 4 snapshots, and the protocol and decision log
    append-only;
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 23 files, 0 findings;
  * ruff: the same findings before and after the change, none new; `git diff --check`: clean;
  * the scan, with its generic rules only (above): 0 findings on the working tree before the commit; it is run again
    on the commit before the push.

### D88. Task cards and a guide to the human review; `schema-check` checks the contract mappings as mappings
Times are UTC, 2026-12-15. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol line
or analysis code changed. The paper is unchanged.
* **Why.** D86's audit rated the tasks partly met: they pass every check a machine can make, but nothing showed a
  reader, task by task, which checks were made, how to repeat them, and what only a person can settle; the acceptance
  gate's reasons were visible only through `accept-task --dry-run`. A read-only survey of how the repository supports
  its claims about the tasks, made by model agents for this entry, found the same, and a bug in `schema-check`
  (below).
* **Task cards** (`tracecontract task-card`, `src/tracecontract/taskcard.py`, `docs/task_cards/`): per controlled
  task, a JSON record and a Markdown card, and an index, generated from the tracked files alone and with no time
  stamp, so that `--check` regenerates them byte for byte. A card holds:
  * the task: its repository, base commit and licences, and the user's two turns;
  * nine checks that read only the repository's files, each with the command that runs it again: the records load
    with their schemas; the transcript and the scenario hash to what the provenance record names; the scripted turns
    are the scenario's and appear word for word in the transcript; every contract is valid against the session,
    every evidence quote included; every verifier is frozen, and its test files and check list hash to its spec; the
    reconstruction record is current and passed; the recorded runs (`pilot-v0.3.3`, `pilot-v0.3.5-regrade`,
    `fresh-v1`) graded these verifiers, candidates and base, by hash; and the snapshot and provenance records name the
    same base. All nine pass for each task;
  * the acceptance gate's reasons, verbatim and grouped: the provenance record; the reference requirements without a
    human accept, with their statements and the reviews so far (each the build session's); and the condition
    contracts' inferred and unresolved items. CS-01 to CS-04 have 11, 16, 11 and 11 reasons, 49 in all: 4 provenance
    records, 20 reference requirements and 25 condition-contract items (17 inferred, 8 unresolved);
  * the labels recorded, by labeler kind: no human label or review exists for any task;
  * what is not checked there: the snapshot against its upstream commit (the network), the frozen inputs against the
    history, the recorded outcomes in the sandbox (Docker), the reconstruction run again (the snapshot), and what rests
    on records outside the repository, such as the generating agents' audits.

  The cards change no task file, and the analysis does not import the module, so no hash-locked record changes. A
  card shows the condition contracts' requirements and the counts of labels by kind, so the cards and their index tell
  reviewers not to read them before their labels are merged.
* **The guide to the human review** (`docs/human_review.md`): where things stand (no human review or label; the
  gate's 49 reasons; the blinded packet's 110 items for 111 candidates, 28, 27, 28 and 28 per task, two CS-04
  candidates sharing a diff), the decisions to take first, the review in order with its commands, and what the review
  does not replace. The decisions: D84 settled the rules (the gate keeps checking the condition contracts, a provenance
  review goes in a sidecar, `merge-reviews` may append to the frozen files with the new hashes in the decision log),
  but four pieces those rules need do not exist: a procedure for the condition contracts' items, without which no task
  can pass the gate; the sidecar's format and the gate reading it, without which nothing can set a task's eligibility;
  whether contract reviews may be merged apart from labels; and a frozen-input check that accepts a recorded merge,
  since `scripts/verify_frozen_inputs.py` part (e) fails on any change to a frozen file. Two judgement calls are open:
  CS-02's behaviours (D85), and CS-01's `R-keep-meaningful`, an explicit invariant whose statement calls `naturalsize`
  with `strip_trailing_zero=True`, which the base's `naturalsize` does not have.
* **`schema-check`.** It reported 16 failures on the controlled tasks: it validated each contract mapping file
  (`contracts/mapping_<variant>.json`, `mapping2_<variant>.json`) as a contract. A mapping is now checked in the
  format that `analysis.contract_coverage` reads: a mapper, a `mapper_kind` of human or model, and `map` and
  `contradicts` from requirement ids to lists of reference requirement ids. Over the four tasks' records (the task,
  provenance and snapshot records, the contracts and mappings, the candidates, the fresh attempts and the verifier
  specs) the command at `f636f94` gave 220 passes, 16 failures and 12 skips (files without a schema); it now gives 236
  passes and the same 12 skips.
* **The annotation guide** (end of section 2) still called the merge, the provenance review and the gate's scope open
  decisions; D84 settled them. It now states D84's rules and points to the guide for what they lack.
* **The re-grading.** D87 said that the re-grading of the five process-separated published verifiers would be compared
  with the run's outcomes in the next entry. It was still running when this entry was written, so it is recorded in
  D89; the bench guide says so.
* **Also changed.** README ("What is in the repository", "Scope as a benchmark", the test counts) and STATUS describe
  the cards and the guide.
* **Verification** (the build session, 2026-12-15, on the working tree of this commit):
  * the tests: 1,626 collected, 1,604 offline and 22 Docker. In this container, with the base snapshots built and
    without the natural data, 1,593 offline tests passed and 11 skipped (the same 11 as under D87); the 20 new tests
    also pass in a fresh clone without the base snapshots. The Docker tests were not run again: this entry changes no
    grading code, and the re-grading was using the Docker daemon;
  * `tracecontract task-card tasks/CS-0* --check`: the cards on disk are the generated ones;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` and `scripts/build_training_selection.py --check` pass;
  * `scripts/verify_frozen_inputs.py`: OK, with 0 frozen files changed, 130 of 135 input hashes matching (the other 5
    are exempt analysis code), 82 new files beside them, 4 of 4 snapshots, and the protocol and decision log
    append-only;
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 23 files, 0 findings;
  * ruff: the same findings before and after the change, none new; `git diff --check`: clean;
  * the scan, with its generic rules only (D87): 0 findings on the working tree before the commit; it is run again
    on the commit before the push.

### D89. The bench's re-grading of the published verifiers: the run's outcomes, check by check
Times are UTC, 2026-12-15. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol line
or analysis code changed. The paper is unchanged.
* **What D87 announced.** D87 added the bench and said that the five process-separated published verifiers (C1 to C4
  and B2), graded again as submissions over the whole pool, would be compared with the run's outcomes in the next
  entry; that grading was still running when D88 was written, so it is recorded here.
* **How it was graded.** `tracecontract bench --baseline CONDITION --out DIR` for each of the five, one after the other
  (09:27:24 to 10:30:35, 10 to 15 minutes per verifier), from a clean clone of `f636f94`, the D87 commit, so that each
  `bench.json` records that revision without `+dirty`: the frozen tests of each verifier, checked against the content
  hash the run recorded; the 83 candidates of the pool (the 79 analysed fresh attempts and the 4 reference
  solutions); the run's limits, its 3 repeats and its sandbox harness (`tc-harness/0.3.5`); in the images rebuilt
  from the same pins, whose ids differ from the recorded ones (D87).
* **The outcome.** Each of the five gave the run's recorded outcome on all 83 candidates, and the same status for
  every check: 415 of 415 pairs, in every task (21, 20, 21 and 21 candidates of CS-01 to CS-04 per verifier). Each
  verifier's score from the bench is therefore its published one (each `score.md`).
* **The records** (`results/bench_validation/fresh-v1-baselines/`): per verifier, the bench's own `bench.json`,
  `results.jsonl`, `score.json` and `score.md`, copied unchanged; `comparison.json`, per verifier and per task, the
  candidates with the run's outcome and with the same status for every check, and each results file's sha256; and a
  README. The per-attempt pytest logs (about 18 MB) and the graded copies of the checks are not archived. No record
  holds a local path.
* **Checked offline** (`tests/test_bench.py`, 11 new tests): each archived results file gives the run's recorded
  outcome on every candidate and the run's status for every check; each `bench.json` records the run's repeats,
  harness and input hashes, and the rebuilt images; each `score.json` is what the bench's scorer gives for its
  results, its `score.md` is that report rendered, and the submission's score equals the published one; and
  `comparison.json` counts what the archived files hold.
* **What it shows, and what not.** The bench's path from a verifier's frozen files to a published score (staging, the
  sandbox, the repeats, the outcome rule, the scorer) reproduces the run for the five verifiers, in a new container and
  rebuilt images. It is not new evidence about the verifiers: their outcomes were published, and the labels are D19's
  proposals.
* **Also changed.** The task cards now carry the record in their "not checked here" row on the sandbox outcomes, and
  were regenerated; the bench guide gives the outcome; README and STATUS mention it.
* **Verification** (the build session, 2026-12-15, on the working tree of this commit):
  * the tests: 1,637 collected, 1,615 offline and 22 Docker; with the base snapshots built and without the natural
    data, 1,604 offline tests passed and 11 skipped (9 for want of the natural data, 2 for want of files kept
    outside the repository where the natural arm was built). The Docker tests were not run again: D89 changes no
    code, and the re-grading itself ran the sandbox for 415 pairs;
  * `tracecontract task-card tasks/CS-0* --check`: the cards on disk are the generated ones;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` and `scripts/build_training_selection.py --check` pass;
  * `scripts/verify_frozen_inputs.py`: OK, as before (130 of 135 input hashes match, the 5 others being the hashes of
    analysis code changed since the run; no frozen file changed, 82 new files beside them; 4 of 4 snapshots match;
    the protocol and the decision log are append-only);
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 23 files, 0 findings;
  * ruff: the same findings before and after the change, none new; `git diff --check`: clean;
  * the scan, with its generic rules only (D87): 0 findings on the working tree before the commit; it is run again
    on the commit before the push.

### D90. The public-release cleanup of the documentation, and a correction to D86's release steps
Times are UTC, 2026-12-15. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol
line, analysis code or paper source changed; the paper is unchanged.
* **The instruction.** The owner asked the build session to clean the repository up for public release, in a final
  commit, after committing the work along the way (D88, D89).
* **The README** went from 893 lines to 318. It keeps the question, the status, the lead result, the post hoc,
  exploratory (not pre-specified) analyses, the natural case studies, the lessons in brief, what is in the repository,
  the scope as a benchmark, a quick start, every limitation, and the licence and citation. Its long sections moved to
  `docs/` word for word, each file opening with its title and a line saying it was moved in this cleanup:
  `docs/method.md` (how the measurement works; the full lists of the repository's contents and layout),
  `docs/results.md` (the results in detail, with the former summary), `docs/reproduce.md` (reproducing in full) and
  `docs/lessons.md`. The moved text changed only where a move needs it, or where it broke a rule of the repository's
  wording:
  * links and section references fixed for the new location;
  * the post hoc label made exact wherever a post hoc, exploratory (not pre-specified) view was labelled only "post
    hoc" or "exploratory", among them the split of B1's false rejections by the checks' origin, and the pilot's views
    that its `analysis.md` lists under its post hoc heading;
  * the near misses that the correction-aware verifiers accept are described by the label rule's judgement, as the
    results already described them ("near misses that the label rule marks invalid for breaking a correction
    requirement");
  * a pointer to `docs/ownership_and_defense.md` replaced by the paper sections that D84 names for the claim (§1
    Contributions, §6 Positioning), and the README's sentence on what earlier commits hold replaced by a neutral one:
    earlier commits contain material that was later removed for privacy and rights reasons (D44 to D46, D84).
  The README's own new wording shortens the moved text, and every sentence it shortens stands in the moved file.
* **New indexes:** `docs/README.md`, every file in `docs/` with what it is and whether it is kept up to date, dated or
  model-written and not reviewed by a person, and a glossary (the append-only files, the frozen and hash-locked paths,
  the build session, configurations A and B, the owner, builder decisions, "registered" in older entries, the build
  host's paths); `experiments/README.md`, the protocol's versions and the draft plans' status; and
  `docs/research/README.md`, the research notes with the date each states.
* **STATUS.md** went from 490 lines to 127: where the study stands, what remains for the natural arm, what is
  blocked, the owner's decisions, what was not run and the recent entries. The lists it held before (what was built
  and tested, the pilot's findings, the reviews by model agents) are in the decision log and in git history.
* **One document renamed, one removed.** `docs/ownership_and_defense.md` is now `docs/questions_and_exercises.md`,
  titled "Hard questions, exercises, and what the repository borrows", with a note on the rename, §1 retitled "The
  claims in question", and five passages changed: §4 items 5 and 23 point to `paper/README.md` instead of the removed
  document, item 17 says what earlier commits hold in the neutral sentence above, item 20 says what became of D86's
  default branch (below), and a pointer in §5 to a section of `STATUS.md` that D90 removed says so. It is otherwise as
  D86 left it, and says so. `docs/submission_readiness.md` was removed: its arXiv packaging steps, the
  checks before an upload, what the author must check by hand and a summary of arXiv's rules as read on 2026-11-23 are
  now in `paper/README.md` ("Posting to arXiv"), with one new step: TeX comments, which hold this repository's
  provenance notes, are removed from the upload copy only, since arXiv publishes a TeX submission's source. The
  downloads manifest's records that named either document now name the new places, and `LICENSE-DATA`'s example no
  longer names the removed file.
* **Edits in files that stay** (70, in 19 files; none frozen, append-only or locked):
  * `docs/internal_review.md`: a banner saying that it is a dated record of reviews by model agents, that its paths and
    line numbers are those of the commits the reviews read, and what D90 renamed and removed; `privacy:P1` keeps its
    list of the kinds of material earlier commits hold, without commit pointers or a description of the removed
    material, and its open decisions, like those of P6 and DIFF-19, point to D84;
  * `docs/data_card.md`: the decision on the history is stated (D84), and the commit messages' session line is
    described without the product's name;
  * `docs/research_brief.md`: its status line says that model agents wrote and checked it and that no person has
    reviewed it; where it left points open, a note gives the later decision (D84) without changing the dated text; two
    sentences no longer name the agent product; and the build host's paths are placeholders;
  * the research notes and reviews: the build host's paths are placeholders (`<download-dir>`, `<clone-dir>`, "the
    study repository"; glossary of `docs/README.md`); the SF Data note's revision notices no longer say what the
    removed material was about, and its empty §2.7 and §2.8 are gone; the citation check notes that commit `6b7e5ac`
    removed a TODO it describes, and that the manuscript's restructure (D79) moved a citation it describes to
    `paper/sections/app_natural.tex`;
  * `paper/README.md` no longer lists `STATUS.md` among the files that name the agent tool, and
    `experiments/downstream_plan_v0.1-draft.md` points to the probe suite (`tests/test_sandbox_isolation.py`, paper App.
    C) instead of a section of `STATUS.md` that no longer exists;
  * the full layout (`docs/method.md`) now lists the bench and task-card modules, `results/audits/` and
    `results/bench_validation/`, and the documentation's pages.
* **Not changed:** the paper. A subsection heading of the results ("Robustness") was proposed for renaming and kept,
  since any change to the paper needs a rebuild and the author's review.
* **A correction to D86.** D86 says that `main` became the repository's default branch, that a draft release `v0.1.0`
  with the PDF attached targets its commit, and that the repository's description and topics were set. None of these
  was done: the build session's GitHub access refused each write (HTTP 403, "Repository settings writes are not
  permitted through this proxy" for the default branch, and "Creating, editing, or deleting releases is not permitted
  for this session type" for the release), and a check on 2026-12-15 found the default branch still
  `claude/new-session-2khocq`, no description, no topics and no release. `main` and `claude/new-session-2khocq` hold
  the same history. Making `main` the default branch, setting the description and topics, and creating the release
  are the owner's steps (STATUS.md). The paper's §10 names release `v0.1.0`, which does not exist until the owner
  creates it; the paper is unchanged since D86, so a release at this commit carries the paper that §10 describes, and
  `CITATION.cff`'s `date-released` (2026-12-10, set in D86) is to be set to the release's date when it is made.
* **Verification** (the build session, 2026-12-15, on the working tree of this commit):
  * the tests: 1,637 collected, 1,615 offline and 22 Docker (D90 adds none); with the base snapshots built and
    without the natural data, 1,604 offline tests passed and 11 skipped. The Docker tests were not run again: D90
    changes no code;
  * every relative link in the tracked Markdown files resolves to a tracked file or directory, and every anchor to a
    heading (129 links in 97 tracked Markdown files; the 3 external ones were not fetched);
  * `tracecontract task-card tasks/CS-0* --check`: the cards on disk are the generated ones;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` and `scripts/build_training_selection.py --check` pass;
  * `scripts/verify_frozen_inputs.py`: OK, as in D89 (130 of 135 input hashes match, the 5 others being the hashes of
    analysis code changed since the run; no frozen file changed, 82 new files beside them; 4 of 4 snapshots match;
    the protocol and the decision log are append-only);
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 23 files, 0 findings;
  * ruff: the same findings before and after the change, none new; `git diff --check`: clean;
  * the scan, with its generic rules only (D87): 0 findings on the working tree before the commit; it is run again
    on the commit before the push.

### D91. A final audit of the published state; `evaluate` and rebuilt images; the paper's Section 10; the full scan
Times are UTC, 2026-12-15. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol
line or analysis code changed. The paper's Sections 1 and 10 changed (below); its abstract did not.
* **The audit.** After D90 was pushed (`ee339d7`), two read-only model agents audited `main`: one read it as a
  first-time outside reader would and checked its numbers, commands, links and wording against the records; the other
  assessed it against the owner's goal and looked for claims that go beyond the records. A model verifier then tried
  to refute each finding. Of 24 findings, 22 were confirmed and 2 refuted: the construction-intent view of the pilot,
  which its lead-in already labels exploratory, and the title, which names the phenomenon and claims no prevalence.
  For most confirmed findings the verifier corrected the proposed fix, and the changes below start from its
  corrections. The audit left the paper's findings to the author; Section 10's is corrected here because its
  sentence is false for a reader of the release, and the author's checklist lists the change. Every number the
  reader audit checked in `README.md`, `STATUS.md` and `docs/results.md` matched its record, and every command it
  checked matched the code.
* **The main finding.** `tracecontract evaluate` grades a task only in an image whose id equals the one its
  `snapshot.json` records (`evaluate.image_problem`, called for every task of every run), and an image rebuilt from
  the same pinned requirements gets another id (D87). In a fresh clone `evaluate` therefore refuses every controlled
  task, for a new run as for a recorded one, and the analysis, report and comparison commands that `docs/reproduce.md`
  gave after it have no run to read. The page now says so after the command, and names `tracecontract grade` and
  `tracecontract bench`, which build and use the rebuilt images; `docs/benchmark.md` no longer limits the refusal to
  "a recorded run".
* **The paper.**
  * Section 10 said that the repository holds the commands to "rerun the evaluation matrix". It now says that any
    verifier and candidate pair can be re-graded in an image rebuilt from the same pinned requirements, that the
    evaluation matrix itself reruns only in the recorded images, since the evaluation command refuses a rebuilt
    image's identifier, and that the bench's re-grade of the process-separated verifiers in rebuilt images gave every
    candidate its recorded outcome (D89).
  * Section 1: contribution (b)'s silent loss is marked as a post hoc reading and contribution (c) as split post hoc
    (exploratory, not pre-specified), as the sections that report them say; the paragraph on how far the evidence
    goes says that C1 is a baseline built for this measurement and that no cited pipeline builds it as such
    (Section 6, which said so already).
  * The abstract is unchanged: a change needs the author's review and a new length check. That it does not say that
    no cited pipeline builds C1 as such is on the author's checklist (`paper/README.md`).
  * A build from a clean copy of the tracked paper files gives 82 pages (81 before; Section 10 now runs onto page 24,
    and the references and the appendices start a page later); no overfull box, LaTeX or Biber warning or undefined
    reference; no TODO and no `UNFILLED` marker; the date December 10, 2026 on page 1; the PDF's title and author
    fields set; no model, provider or agent-product name in the PDF text.
* **The documents:**
  * `README.md`: the pipeline's list says what the package does for verifiers: isolated workspaces for the model
    agents that wrote the generated verifiers' tests, agents that ran outside the package (their workflow scripts and
    prompts are in `experiments/`), and the building, linting, freezing and audit of verifiers; `docs/method.md` says
    the same. The manuscript has 82 pages, and the decision log runs from D1 to D91.
  * `docs/benchmark.md`: the bench's standing has the exact label, post hoc, exploratory (not pre-specified). A new
    bullet, "Not many behaviours": the 27 correction violators form 4 outcome patterns within their families, the
    violators of a family break the same requirements, and four of the six published verifiers accept none of them,
    so the violator column tells few kinds of verifier apart.
  * `docs/results.md`: the excluded attempt's audit flags were read in the transcripts, and the records do not name
    the reader (D57, D58, D62); "Robustness" is now "Second labeling and sensitivity view", whose second labeler is a
    model of the same family working from the same reference contract; "the effect" is "the contrast".
  * `docs/human_review.md`: the tasks pass the nine checks of their task cards, not every check a machine can make;
    the mismatch of CS-02's `R-new-content` (inferred in the scenario, explicit in the reference contract; D86) is
    named.
  * `docs/README.md`: the glossary's entry on "pre-registered" covers the model-written literature notes, which use
    the word for what they planned.
  * `docs/reproduce.md`: the Docker suite's comment names the bench's sandbox tests; the scan's AIDev logins are
    those of the first S9 sample (D66).
  * `paper/README.md`: the pilot's table command is under "Rebuild and check" (the README has not held it since D90,
    and the comment in `tests/test_make_tables.py` now says the same); CMA-v2's label is exact; the author's
    checklist gains the changes of D91, the abstract's missing caveat on C1, and who read the fresh attempts' audit
    flags.
  * `STATUS.md`: the manuscript's numbers are generated macros apart from the exemptions of `paper/check_numbers.py`;
    the release is to be created, not published (D90); until it exists the PDF is not on GitHub, since
    `paper/main.pdf` is git-ignored, and the PDF carries the paper's fixed date unless `paper/main.tex` changes it
    first; the full scan below is an owner's step; D91 is under the recent work.
* **The full scan.** D87 to D91 were pushed after a scan with the generic rules only: the private markers, the AIDev
  files and the natural data were not available to the build session. The pre-push scan with them, as
  `paper/README.md` gives it, is to be run on the commits after D86 (`04682b5`), from a branch whose upstream is a
  branch at that commit; `STATUS.md` gives the commands. With `--all-history` the scan would also report the findings
  in the earlier history that D44 and D46 disclosed and D84 kept.
* **Not changed:** the paper's other post hoc labels; the title; the dated records (`docs/internal_review.md`,
  `docs/questions_and_exercises.md`, whose page counts are those of D86); and the append-only entries that findings
  concerned, among them D57's "Read by hand", which does not name the reader.
* **Verification** (the build session, 2026-12-15, on the working tree of this commit):
  * the tests: 1,637 collected, 1,615 offline and 22 Docker (D91 adds none); with the base snapshots built and
    without the natural data, 1,604 offline tests passed and 11 skipped. The Docker tests were not run again: D91
    changes no code, apart from a comment in `tests/test_make_tables.py`;
  * every relative link in the tracked Markdown files resolves to a tracked file or directory, and every anchor to a
    heading (133 links in 97 tracked Markdown files; the 3 external ones were not fetched);
  * `tracecontract task-card tasks/CS-0* --check`: the cards on disk are the generated ones;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` and `scripts/build_training_selection.py --check` pass;
  * `scripts/verify_frozen_inputs.py`: OK, as in D89 (130 of 135 input hashes match, the 5 others being the hashes of
    analysis code changed since the run; no frozen file changed, 82 new files beside them; 4 of 4 snapshots match;
    the protocol and the decision log are append-only);
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 23 files, 0 findings;
  * ruff: the same findings before and after the change, none new; `git diff --check`: clean;
  * the scan, with its generic rules only: 0 findings on the working tree before the commit; it is run again on the
    commit before the push.

### D92. Corrections from a review of D91: re-grading in rebuilt images, the bench's verifiers, the full scan's range
Times are UTC, 2026-12-15. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol
line or analysis code changed. The paper's Sections 1 and 10 and its Appendix I changed (below); its abstract did not.
* **The review.** Two read-only model agents reviewed D91's changes (`ee339d7..bb7a708`): one the documents and the
  decision-log entry, the other the paper. They tested their findings in scratch clones and in clean builds of the
  paper at both commits. For each reviewer, a model verifier then tried to refute each finding and corrected the
  proposed fix where it fell short. All 21 findings held, and the changes below start from the verifiers' fixes. D91
  is pushed and the log is append-only, so its errors are corrected here. Before this commit, a model reviewer and a
  model verifier read D92's own changes in the same way; their 5 findings held, and their fixes are in the text
  described below.
* **Corrections to D91.**
  * D91 said that any verifier and candidate pair can be re-graded in a rebuilt image. `tracecontract grade` finds a
    candidate only among a task's own in `task.json` (the construction pilot's pool and the development candidates),
    not among the fresh attempts, and only `evaluate` grades B1 on them, in the recorded images alone (D87); Section
    10 now says so.
  * D91 said that the bench re-graded "the process-separated verifiers" in rebuilt images. It re-graded the
    process-separated published verifiers, C1 to C4 and B2, over the 79 analysed fresh attempts and the 4 reference
    solutions (D89): not B1, the label-support verifiers or the excluded attempt.
  * D91 said that after its change the references and the appendices start a page later. The references start on
    page 24, as before (D86): Section 10 now runs onto page 24, where they start, and only the appendices start a
    page later (Appendix A on page 28, Appendix J on pages 79 to 82).
  * D91's account of the audit said that the audit left the paper's findings to the author and that Section 10's was
    corrected. D91 also changed Section 1 (the post hoc labels of contributions (b) and (c), and the sentence that no
    cited pipeline builds C1 as such), as its bullet on the paper and `STATUS.md` say, and the author's checklist
    lists both changes.
  * D91 called the independent labeler a model of the same family. It is a set of per-requirement checks that a
    configuration-B agent of the same model family wrote for each task family from the reference contract and the
    base snapshot (protocol §15.5, D55).
  * D91's list of changes left out two: `STATUS.md`'s manuscript bullet gained the sentence that D91 corrected
    Section 10's sentences on re-grading and two passages of Section 1, and `docs/method.md`'s decision-log range
    became D1 to D91.
* **The paper.**
  * Section 10: the controlled arm "can be re-graded in part": any verifier on the construction pilot's candidates,
    the reference among them, in an image rebuilt from the same pinned requirements; only the evaluation command
    grades B1 on the fresh attempts, and it reruns the evaluation matrix only in the recorded images, which the
    repository does not hold (D87). The bench is named as the repository's benchmark command, `tracecontract bench`,
    "added after the analyses reported here" (D91's "after this analysis" had no antecedent), and its re-grade is of
    the process-separated verifiers of C1 to C4 and B2 over the analysed fresh attempts and the reference solutions
    (D89). The section's header comment names the same set and this narrowing.
  * Section 1: contribution (c)'s label says what was split post hoc: B1's checks, by origin.
  * Appendix I: Section 10's row adds D87, D89 and the bench's record
    (`results/bench_validation/fresh-v1-baselines/`).
  * A build from a clean copy of the tracked paper files gives 82 pages, laid out as in D91 (Section 10 on pages 23
    and 24, the references from page 24, Appendix A on page 28, Appendix I on page 77, Appendix J on pages 79 to
    82); no overfull box, LaTeX or Biber warning or undefined reference; no TODO and no `UNFILLED` marker; the date
    December 10, 2026 on page 1; the PDF's title and author fields set; no model, provider or agent-product name in
    the PDF text.
* **Checked before Section 10 was narrowed.** `tracecontract grade` in the images rebuilt from the pins on the build
  session's host: on CS-01's reference, B1 (`repo_tests`), `reference_check`, `independent_label`, C1
  (`initial_plain`) and B2 (`llm_freeform`) each gave the outcome that `fresh-v1` records for that pair (C1
  `task_failure`, the others `pass`), and a fresh attempt's id (`CS-01-fresh-A-u1-1`) was refused as an unknown
  candidate. The command wrote nothing in the repository.
* **The documents and the code:**
  * `STATUS.md`: the full scan's commands fetch `origin` first and list the range before the scan, since the scan
    prints no commit count and a stale `origin/main` gives an empty or a shorter range that also passes; they remove
    the two branches afterwards. The entries pushed after the generic rules only are "D87 onwards", since the build
    session still lacks the private data. The paper's date is credited to D84 and D86, and the manuscript bullet and
    the recent work name D92.
  * `docs/reproduce.md`: `tracecontract grade` re-grades a task's own candidates, not the fresh attempts; the bench's
    `--baseline` takes the condition names (`initial_plain` to `llm_freeform`), not the labels C1 to C4 or B2. The
    paragraph on the scan says that the full scan runs before each push; it now adds that the commits after D86
    (`f636f94` onwards) were pushed after the generic rules only and that their full scan is an owner's step.
    `docs/data_card.md` adds the same, at the end of its bullet on the scan.
  * `docs/results.md`, and `README.md`'s status box and its line on the labels: the independent labeler (above), not
    "a second model labeler".
  * `README.md` and `docs/method.md`: the package made the workspaces of the agents that wrote the tests of the
    controlled tasks' generated verifiers, and `scripts/make_agent_workspace.py` those of the natural arm and of the
    fresh agents (`tracecontract export-gen-workspace` refuses natural tasks). That the agents' workflow scripts and
    prompts are in `experiments/` is said of the controlled test writers alone: the fresh agents' four workflows (D57)
    are not exported. The README's link to the full list says that the list moved in D90 and is kept up to date
    there, and the decision log runs from D1 to D92.
  * `docs/benchmark.md`: "this column", under a heading without the table, is now the table's column of correction
    violations accepted.
  * `src/tracecontract/bench.py`: the module docstring says that `evaluate` refuses a rebuilt image for any run of
    these tasks, as `docs/benchmark.md` says since D91 (a docstring only; no record hashes the module, and the
    analysis never imports it).
  * `paper/README.md`: the author's checklist names the changes of D91 and D92; its item on the abstract says that
    the abstract last changed in D83 and has 1,897 of 1,900 characters, and that the top-level `README.md` gives the
    caveat on C1.
* **Verification** (the build session, 2026-12-15, on the working tree of this commit):
  * the tests: 1,637 collected, 1,615 offline and 22 Docker (D92 adds none); with the base snapshots built and
    without the natural data, 1,604 offline tests passed and 11 skipped. The Docker tests were not run again: D92
    changes no code, apart from the bench module's docstring;
  * every relative link in the tracked Markdown files resolves to a tracked file or directory, and every anchor to a
    heading (135 links in 97 tracked Markdown files; the 3 external ones were not fetched);
  * `tracecontract task-card tasks/CS-0* --check`: the cards on disk are the generated ones;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` and `scripts/build_training_selection.py --check` pass;
  * `scripts/verify_frozen_inputs.py`: OK, as in D91 (130 of 135 input hashes match, the 5 others being the hashes of
    analysis code changed since the run; no frozen file changed, 82 new files beside them; 4 of 4 snapshots match;
    the protocol and the decision log are append-only);
  * `scripts/check_abstract.py`: 1,897 of 1,900 characters; `paper/check_numbers.py`: 23 files, 0 findings;
  * ruff: the same findings before and after the change, none new; `git diff --check`: clean;
  * the scan, with its generic rules only: 0 findings on the working tree before the commit; it is run again on the
    commit before the push.

### D93. The owner's decision: the git history is kept as it is
Times are UTC, 2026-12-21. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol
line, analysis code or paper file changed.
* **The decision.** D84 kept the git history as it was, on the owner's instruction to settle the open decisions. D86
  found that this was the build session's reading of that instruction, not the owner's own words, and put the
  question to the owner. After D92 the build session asked again: keep the pushed history as it is, or rewrite it,
  which would mean force-pushing `main` and deleting `claude/new-session-2khocq`. The owner answered on 2026-12-21:
  keep the history. Nothing was rewritten or force-pushed.
* **What it keeps.** D84's reasons stand: the history is the study's provenance (the frozen-input check compares with
  `c5ede4c`, `paper/make_tables.py --design` reads the protocol's early versions, and the records cite commit
  hashes), and a rewrite could not recall copies already fetched from the public repository. Every earlier version of
  the files stays in the pushed history, among them the material that later commits removed for privacy and rights
  reasons (D44 to D46, D84).
* **The documents.** `STATUS.md` (its section on the owner's decisions, the recent work and the date it was last
  updated), `docs/data_card.md` and `docs/reproduce.md` cite this entry. The dated records
  (`docs/internal_review.md`, `docs/questions_and_exercises.md`) are not changed.
* **Verification** (the build session, 2026-12-21, on the working tree of this commit):
  * the tests: this container has no Docker daemon, so `tests/test_sandbox_isolation.py` skips itself as a module and
    1,618 tests are collected (1,637 with Docker, D92), 1,615 of them offline; 1,604 passed and 12 skipped (the 11 of
    D92 and that module). D93 changes no code;
  * every relative link in the tracked Markdown files resolves to a tracked file or directory, and every anchor to a
    heading (135 links in 97 tracked Markdown files; the 3 external ones were not fetched);
  * `scripts/verify_frozen_inputs.py`: OK, as in D92 (130 of 135 input hashes match, the 5 others being the hashes of
    analysis code changed since the run; no frozen file changed, 82 new files beside them; 4 of 4 snapshots match;
    the protocol and the decision log are append-only);
  * `git diff --check`: clean; every added line is 118 characters or fewer;
  * the scan, with its generic rules only: 0 findings on the working tree before the commit; it is run again on the
    commit before the push.

### D94. Release v0.1.0: the paper's date, its PDF in the repository, the release notes and the tag
Times are UTC, 2026-12-22. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol
line or analysis code changed; in the paper, only the date changed.
* **The instruction.** The owner asked the build session to make `main` the default branch and create the release
  `v0.1.0`, to take the next steps toward the project's goal before the release, and afterwards to finalize the
  branch for public viewing.
* **What GitHub refused.** The build session's GitHub access refused both writes again, as in D90 and with the same
  messages: the default branch (HTTP 403, "Repository settings writes are not permitted through this proxy") and the
  release, tried here as a draft (HTTP 403, "Creating, editing, or deleting releases is not permitted for this session
  type"). The default branch is still `claude/new-session-2khocq`, with no description, no topics and no release.
  Making `main` the default branch, setting the description and topics, and publishing the release page remain the
  owner's steps, which `STATUS.md` describes. A git tag is not a release page, and git can push it: the build session
  tags the commit of this entry `v0.1.0` and pushes the tag, and the owner publishes the release page from it.
* **The steps toward the goal.** Those that remain need people or files outside the repository: human labels and
  reviews, the owner's adjudication of CS-02, the author's reading of the paper, and the full scan of the commits
  after D86. None of them was done. The build session took the steps of the release itself:
  * The paper's date is the release's, December 22, 2026 (`\date` in `paper/main.tex`; fixed in D84 and moved to
    December 10, 2026 in D86), since D91 and D92 changed the paper after December 10 and it cites D87 and D89, of
    2026-12-15. `CITATION.cff`'s `date-released` is 2026-12-22 (2026-12-10 since D86). Apart from the date, the
    PDF's text is the same as that of the build of `e700801` (D92), on 82 pages.
  * The PDF is in the repository, `paper/TraceContract-v0.1.0.pdf`, so that a reader can read the paper without TeX
    and before the release page exists. It was built from a copy of the tracked files under `paper/`, with TeX Live
    2023 from Ubuntu 24.04's packages (texlive-base 2023.20240207-1, texlive-binaries 2023.20230311.66589-9build3;
    pdfTeX 1.40.25, Biber 2.19) and the date fixed to 2026-12-22 00:00 UTC (`SOURCE_DATE_EPOCH=1797897600` and
    `FORCE_SOURCE_DATE=1`), so that the build does not stamp its own time. Two such builds, in different directories,
    gave the same bytes (sha256 `b709f6da07bfc1e6320a208d39d7170ae4f86f09eed6890012c3e20bce2b839e`); another TeX
    Live, or another packaging of TeX Live 2023, was not tried. The build's log has no overfull box and no warning,
    and the PDF's text has no `UNFILLED` marker, no TODO and no model, provider or agent-product name.
    `paper/main.pdf`, which a build writes, stays git-ignored.
  * The release notes are in `CHANGELOG.md`; the README's status box links them and the PDF.
  * The README and `docs/method.md` still gave the decision log as D1 to D92 after D93; they now give D1 to D94.
* **The documents.** `STATUS.md` (the date it was last updated, the manuscript, the owner's steps on GitHub and the
  recent work), `README.md` (the status box and the layout), `docs/method.md` (the layout), `docs/reproduce.md` (how
  to rebuild the PDF and compare its sha256), `paper/README.md` (the PDF, and the checklist's item on the date) and
  `CHANGELOG.md` cite this entry or follow it. The dated records (`docs/internal_review.md`,
  `docs/questions_and_exercises.md`) are not changed.
* **A review before the release.** Two model agents reviewed the change before the commit, one its diff against the
  repository and one the public pages as an outside reader would read them, and two others tried to refute each of
  their 19 findings, some of which name the same defect: 16 stood and 3 were refuted. The corrections:
  * `CHANGELOG.md` headed its list of the study's limits "What it is not", which negated the list. It now also says
    that the study scripted the controlled sessions' user turns, that the natural case studies are published as
    identifiers, hashes and outcomes only, that one model family holds by the study's procedure, which the release
    cannot confirm for several roles, and that the bench's pool is the 79 analysed `fresh-v1` attempts, whose scores
    are post hoc, exploratory (not pre-specified); and it carries the README's statement of AI assistance.
  * The README's status box and `CHANGELOG.md` say, beside "not peer reviewed", that the paper awaits the author's
    own review, as `STATUS.md` and `paper/README.md` already did.
  * `STATUS.md` gives each refusal its entry, since the description and topics were not tried again on
    2026-12-22, and asks for the release notes with absolute links, which do not depend on how a release page
    resolves relative ones.
  * `docs/reproduce.md` and this entry name the packaging of TeX Live 2023 (Ubuntu's, whose PDFs carry the banner
    "TeX Live 2023/Debian"), since another packaging can give other bytes.
  * The layouts in the README and in `docs/method.md` list the release PDF and `CHANGELOG.md`.
  * Not changed: `paper/README.md`'s count of the names under `paper/` (107, at D86 and on 2026-12-15), which is
    accurate as dated and concerns the upload's files, among which the release PDF is not.
* **Verification** (the build session, 2026-12-22, on the working tree of this commit):
  * the tests: this container has no Docker daemon, so, as in D93, 1,618 tests are collected, 1,615 of them offline;
    1,604 passed and 12 skipped (the 11 of D92 and the Docker tests' module). D94 changes no code;
  * every mode of `paper/make_tables.py` and `paper/make_figures.py` rewrote its outputs byte for byte;
    `scripts/cma_v2_extension.py regenerate --check` and `scripts/build_training_selection.py --check` exited 0;
  * `paper/check_numbers.py`: 23 files, no number outside a macro and no missing key; `scripts/check_abstract.py`:
    1,897 of 1,900 characters; the task cards regenerate unchanged (`tracecontract task-card ... --check`);
  * every relative link in the tracked Markdown files resolves to a tracked file or directory, and every anchor to a
    heading (158 links in 98 tracked Markdown files; the 3 external ones were not fetched);
  * `scripts/verify_frozen_inputs.py`: OK, as in D93 (130 of 135 input hashes match, the 5 others being the hashes of
    analysis code changed since the run; no frozen file changed, 82 new files beside them; 4 of 4 snapshots match;
    the protocol and the decision log are append-only);
  * ruff: the same findings as before the change; `git diff --check`: clean; every added line of prose is 118
    characters or fewer;
  * the PDF: a third build, from a copy of the final tracked files under `paper/` in another directory, gave the same
    sha256;
  * the scan, with its generic rules only: 0 findings on the working tree before the commit; it is run again on the
    commit before the push.

### D95. After the release commit: the tag's push refused, the tag's target, and a rebuild from the public repository
Times are UTC, 2026-12-22. No run under `results/runs/`, recorded label, result, task record, frozen file, protocol
line, analysis code or paper file changed.
* **The tag.** D94 says that the build session tags D94's commit (`2b7f1cf`) `v0.1.0` and pushes the tag. The push
  was refused: GitHub's git endpoint answered HTTP 403 ("RPC failed; HTTP 403"), a refusal by policy, like those of
  the default branch and the release (D94), and it was not retried. The tag exists nowhere: the build session
  deleted its local copy, which had never been pushed, and GitHub lists no tag and no release. The tag is therefore
  the owner's step too: GitHub's release form creates it when the release is published (`STATUS.md`).
* **Its target.** The tag is to mark the commit of this entry, not D94's, so that the release's own records tell how
  its tag was made. From D94's commit to this one no paper file and no result changes, so the PDF is the build of
  both. `CHANGELOG.md`, the README and `docs/method.md` give the decision log as D1 to D95.
* **The published state after the push of D94.**
  * On GitHub, `main` and `claude/new-session-2khocq` were at `2b7f1cf`, and the default branch was still
    `claude/new-session-2khocq`, with no description, no topics, no tag and no release.
  * A fresh clone of `main` from GitHub, as a reader would make it: its `paper/TraceContract-v0.1.0.pdf` has the
    sha256 that D94 records, and the rebuild of `docs/reproduce.md`, from a `git archive` of the clone's tracked
    files under `paper/` (of `HEAD`, since the tag does not exist yet) with the same fixed date, gave the same
    sha256, `b709f6da07bfc1e6320a208d39d7170ae4f86f09eed6890012c3e20bce2b839e`.
* **The documents.** `STATUS.md` (the owner's steps on GitHub, which now include the tag and name its target, and
  the recent work, whose item for D94 no longer counts the tag among what D94 made), `CHANGELOG.md`, `README.md` and
  `docs/method.md` (the decision log's range).
* **Verification** (the build session, 2026-12-22, on the working tree of this commit):
  * the tests: as in D94, 1,618 collected without a Docker daemon, 1,615 of them offline; 1,604 passed and 12 skipped.
    D95 changes no code;
  * every relative link in the tracked Markdown files resolves to a tracked file or directory, and every anchor to a
    heading (158 links in 98 tracked Markdown files; the 3 external ones were not fetched);
  * `scripts/verify_frozen_inputs.py`: OK, as in D94 (no frozen file changed; the protocol and the decision log are
    append-only);
  * `git diff --check`: clean; every added line of prose is 118 characters or fewer;
  * the scan, with its generic rules only: 0 findings on the working tree before the commit; it is run again on the
    commit before the push.

### D96. The release moves to a later commit: the paper changes of 2026-12-23, the rebuilt PDF and the checks' commits
Times are UTC, 2026-12-23. No run under `results/runs/`, recorded label, result, task record, frozen file or protocol
line changed. D96 to D99 record one round of work: model agents of the build session audited the repository and
implemented the resulting plan, seven of them in separate git worktrees, and the build session merged their changes,
added its own corrections and checked the result.
* **The instruction.** The owner asked the build session to keep improving the project, with as many agents as it
  needed, to audit it for new improvements and make them, to commit along the way under the owner's name, and in the
  end to finalize `main` and clean up the repository for public viewing.
* **The audit.** Eight model agents read the repository through one lens each (a first reading, code quality,
  reproducibility, a sceptical reading of the science, a bug hunt, the bench's usability, presentation and public
  hygiene), and a ninth merged their findings into a plan. Its items are what D97 to D99 record. The items that need
  the owner (the repository's settings, the agent product's name in the ingestion module that D84 kept, wording in
  the frozen plan and hash-locked scripts of CMA-v2, the author's review, the pushed history) were left, and so were
  rejected proposals: no `ruff --fix` with the default rules, no edit of a hash-locked file, of a frozen record or of
  the git history, no relabelling, nothing that implies a review by the author, and no caveat hidden in a collapsed
  block.
* **Why the release moves.** D94 prepared release `v0.1.0` and D95 named `035d227` as its tag's target, but GitHub
  refused the tag and the release, so neither exists. D97 and D99 change the paper, so the PDF of `035d227` is no
  longer the build of the paper's files. The release is to be published at the newest commit of `main`, as
  `RELEASING.md` says, with this round in it.
* **The PDF.** Rebuilt from the tracked files under `paper/` of the commit of this entry, with the TeX Live 2023 of
  D94 and the date fixed to 2026-12-23 00:00 UTC (`SOURCE_DATE_EPOCH=1797984000`, `FORCE_SOURCE_DATE=1`): 84 pages
  (82 before; the main text still ends on page 23), no overfull box, the 16 underfull boxes of the build of
  `035d227`, no LaTeX warning and no undefined reference, and no model, provider or agent-product name in its text.
  Two builds in different directories gave the same sha256,
  `e4c0bb3ca6a66330505589d34df18338028024498edf7f360563541c4101cedc`. The paper's date moves to December 23, 2026
  (`\date` in `paper/main.tex`), and with it `date-released` in `CITATION.cff` and the release's date in
  `CHANGELOG.md` and the README. `paper/sections/abstract.tex` is unchanged (1,897 of 1,900 characters).
* **The commits that the checks name.** Check (g) of `scripts/verify_frozen_inputs.py` (D99) compares with
  `RELEASE_REV = "035d227"`, the commit at which D95 audited the release's records, which no later commit changes;
  the script and `docs/reproduce.md` now call it the release-audit commit, not the commit of the release. The `pdf`
  step of `make check` (D99) rebuilds the PDF from the committed `paper/` (`git archive HEAD paper`), not from
  `035d227`, and compares it with the committed PDF and with the sha256 that `docs/reproduce.md` records, so a change
  to `paper/` without a rebuild fails it.
* **The documents.** The README (page count, date), `CHANGELOG.md`, `CITATION.cff`, `RELEASING.md`,
  `paper/README.md` (the date's history), `docs/reproduce.md` (the build's date, command and sha256) and
  `scripts/check_all.py`. The verification of the round is in D99.

### D97. Disclosures added to the paper and the documentation, and corrected wording
Times are UTC, 2026-12-23. No frozen file, recorded label or result changed; every new number is a generated macro
with a ledger entry, and every new analysis is post hoc, exploratory (not pre-specified) with respect to the study's
protocol. `paper/make_tables.py` regenerated `paper/generated/fresh/numbers.tex`, `paper/evidence_ledger_fresh.md`,
`paper/generated/common_mode/numbers.tex`, the new `paper/generated/common_mode/common_mode_pn.tex` and
`paper/evidence_ledger_common_mode.md`; every other generator output is byte for byte as before.
* **The preservation-norm sensitivity of CMA-v2 (plan P0-3).** CMA-v2's frozen plan fixed this sensitivity of the
  lead table ("a sensitivity, not a relabelling"), and no document reported it. It keeps every D19 label and also
  labels invalid each D19-valid attempt that fails a check of the session agent's that the base and the reference both
  pass: 13 attempts (CS-02 11, CS-03 2), 7 of them given the correction. False acceptance becomes C1 and C2 35/42, C3,
  C4 and B2 15/42, B1 0/42; false rejection C1 and C2 11/37, C3 0/37, C4 6/37, B2 2/37, B1 21/37; the correction
  violators' column does not change, and 32 of the 39 attempts given the correction are valid. PNm, which also
  requires both mappers to class the failing check as preserving behaviour, gives the same counts. The generator
  recomputes the 13 attempts from `results/runs/fresh-v1` and stops if they, or the D19 cells, differ from CMA-v2's
  records. New: Table `tab:cm-pn` (Appendix J) and sentences in Section 3, the threats to validity and Appendix J;
  `docs/results.md` (items 1 and 7, a table under each labeling) and `docs/lessons.md` (lesson 7). Whether those
  behaviours are requirements of the task is the author's adjudication, which is open (D85).
* **A same-code view of `fresh-v1`.** The run's analysis applies D40's same-code rule (the same code apart from
  comments and docstrings) only to the tasks' own candidates. `scripts/same_code_view.py` (with `--check`) applies it
  to the attempts and writes `results/analyses/fresh-v1-same-code/`: 5 pairs (4 in CS-01, 1 in CS-04), all of
  correction violators whose members have the same labels and the same outcome under every condition, so the 79
  attempts hold 74 distinct codes. Counted once each, false acceptance is C1 and C2 19/24, C3, C4 and B2 2/24, B1
  0/24, and no false rejection changes. Two CS-01 attempts have the code of the session agent's pre-correction state,
  which `fresh-v1` did not grade. The frozen analysis lists three duplicate pilot candidates that the run never
  graded, so its table without duplicates equals its primary table. New: a sentence in Appendix deviations and in
  `docs/results.md`.
* **B1's 34 false rejections, by what the failing checks test,** as CMA-v2's two blind mappers class them: 17 fail
  only checks of choices that no statement fixes (CS-01 8, CS-02 6, CS-03 3), 13 a check of behaviour that the base
  and the reference share (the 13 attempts of the preservation norm), and 4 a check tied to the first request's
  acronym rule (CS-03). Section 3.3, Appendix J, `docs/results.md`, lesson 4.
* **The violators by configuration.** All 27 correction violators saw only the first request (the generator stops
  otherwise); C1 and C2 accept 11 of configuration A's 12 and 13 of configuration B's 15, every other condition none.
  Section 3.1, `docs/results.md`, lesson 7.
* **Wording corrected against the records.**
  * C4's 6 added false rejections in CS-03: not "edge cases the contracts leave open" but what the 2 checks of its
    one revision test, all-caps words with digits or an apostrophe (`DON'T`) and all-caps words joined to others by
    underscores, inputs that the reference contract does not settle; each of the 6 attempts fails on the all-caps
    contractions. Section 3.2, `docs/results.md`, lesson 5, `docs/questions_and_exercises.md` (Q4).
  * Not "no benefit of the audit" but "little room on false acceptance": C3's only false acceptances are CS-02's 2
    regression-only attempts, which C4 accepts too. Introduction, Section 3.2, discussion, `docs/results.md`, lessons
    5 and 6.
  * CMA-v2's mutant counts are generic mutants, not attempts (in CS-03 the labels accept 9 of the 29 that change a
    behaviour the base and the reference share, and C1, C2 and B2 reject all 9): `docs/results.md`, lesson 9, the
    README.
  * The post hoc label is an italic sentence of its own wherever it qualifies a finding, never nested in a
    parenthesis; living documents say "the author" for the owner (the paper keeps the term that its design section
    defines); the preambles that D90 left in `docs/results.md` and `docs/lessons.md` are gone.
* **The abstract** is unchanged, as the release rules require. It still says that the audit removed no false
  acceptance, that the correction-aware contracts matched a session-LLM baseline on false acceptance and that 39 of
  39 attempts given the correction are valid; the body adds the qualifiers above.

### D98. Corrections to the code and a bench that outsiders can use
Times are UTC, 2026-12-23. No recorded result, label, analysis output or frozen file changed: none of the corrected
paths is reached by a recorded result, and every recorded analysis regenerates as before. Each change has tests,
several of which fail on `035d227`.
* **Grading.** In the in-process mode (B1), when expected checks are missing and pytest's report records a module it
  could not collect, the outcome is now `task_failure` ("repository tests failed to collect: ..."), not
  `verifier_error`: a candidate that breaks a test module's import causes it. No recorded result has a
  `verifier_error` outcome. `docker_runner.build_env_image` asks `docker info` first; without a daemon every command
  that needs a sandbox (`grade`, `evaluate`, `audit`, `sandbox-python`, `sandbox-pytest`) exits with status 2 and
  one line that names the offline commands, before any download, build or write. `verify_candidate` and
  `run_matrix` refuse fewer than one repeat, which graded nothing and recorded the pair as unresolved.
* **Analysis.** The B1 upstream-only view (post hoc) passes a result only if every upstream check is recorded as
  passed; a timeout without check results passed it vacuously. The view of `fresh-v1` stays at 17/29 and 0/50. A
  re-analysis of the superseded `pilot-v0.2`, whose B1 spec lacked upstream ids (D31), would change, but its recorded
  analysis has no such view. `analysis._git_revision` and `evaluate.code_revision` record no revision before a
  repository's first commit (they recorded the literal `HEAD`) and mark the tree dirty when `git status` fails (they
  reported it clean); every recorded revision is a commit hash.
* **Patches.** `patches.apply_patch` compares a symlink's target with the workspace by path, not by string prefix: a
  link into a sibling directory whose name begins with the workspace's was accepted (reproduced on `035d227`). The
  grader's filter already refuses symlinks, so this defence in depth changes no outcome. A refused patch's temporary
  copy and patch file are removed.
* **The command line.** `--n-boot` and `--repeats` below 1 are usage errors; `merge-reviews` refuses a reviewer's
  file that is not JSON, not an object or has fields of the wrong type, and a key without tasks, in one line naming
  the file, before anything is written; a warning names another checkout when the working directory lies in one;
  task cards escape `*`, `<` and backslashes in statement cells (`docs/task_cards/CS-01.md` and `CS-02.md` changed one
  row each).
* **The training selection's check.** `scripts/build_training_selection.py --check` failed once `analysis.py`
  changed, because the selection records the sha256 of the code that wrote it. It now prints each changed code file
  and compares everything else byte for byte, as `tests/test_build_training_selection.py` and the exemption of
  `scripts/verify_frozen_inputs.py` already allowed; a different set of hashed files still fails. The committed
  selection is unchanged.
* **The bench** (post hoc tooling). `tracecontract bench` stages and lints a submission in a temporary directory and
  checks the snapshots and the Docker daemon before it writes anything; each refusal names its fix, and image-build
  and grading failures say that the same command resumes. New: `bench --check`; `bench-score --outcomes FILE` (JSON
  Lines or CSV outcomes graded elsewhere); `bench-leaderboard`, which writes a generated leaderboard into
  `docs/benchmark.md` from the run's results; `bench-compare`, which reproduces D89's comparison pair by pair; and in
  `score.md`, per-task rates, agreement with each published verifier and the attempts whose decision differs from
  their label. `lint-tests` also refuses pytest plugins, skip and xfail marks and calls, async checks, uncollected or
  inherited test classes and duplicate checks, and a check must reach `run_python` or `run_cmd`; the 28 published
  process-separated verifiers have no findings under either linter. The label note says that the labels are not human
  labels and that no human review of them exists yet; the five archived scores of D89 were rewritten from their
  unchanged results with the new note and sections, every rate and count as before. `docs/benchmark.md` was rewritten
  (a first step without Docker, what each published verifier saw, timings, the instruction variant that the ids
  leak), every number tied to a record by a test. The Docker paths ran only against fakes here (no daemon);
  `tests/test_bench_docker.py` needs a Docker host.

### D99. The repository for public reading: documentation, a data export, one command for every check, and CI
Times are UTC, 2026-12-23. No frozen file, recorded label or result changed.
* **The README** is a landing page: the question, a summary built from claims the README already made with their
  caveats, Figure 1 and the lead table (with a column for the reference solutions), the nine lessons, the post hoc
  findings (now including D97's), the natural case studies, ten one-line limitations, a quick start without Docker
  and one with it, and one table of where things are. The full limitations moved word for word to
  `docs/limitations.md`, ordered by their consequence. `scripts/render_readme_figures.py` renders paper Figures 1 and
  2 to PNGs (poppler's `pdftocairo` 24.02.0) and a social preview image, and checks their hashes (`--check`).
  `tests/test_readme_figures.py` ties the README's numbers, figures, lessons and links to their sources.
* **Public hygiene.** `docs/internal_review.md` no longer points to where the removed personal context could be
  read. The literature note on the industry essay is `docs/research/notes/industry_essay.md` (it was named after
  the essay's publisher) and keeps only what the brief and the paper use; the brief, its pointers and two records of
  `data/manifests/third_party_downloads.json` were reworded; the essay's citation, URLs and download record are kept.
  Frozen and hash-locked files that name the publisher (CMA-v2's plan, the prompts of two research workflows,
  `scripts/mutation_probe.py` and its siblings) are unchanged. `STATUS.md` gives the public state only; the owner's
  steps on GitHub (the default branch, the About panel, the social preview, the release, the full scan of the commits
  after D86) moved to the new `RELEASING.md`. Appendix G calls its caveats adopted without a review (D84), as Section
  2.1 does. `docs/questions_and_exercises.md`, the data card, `docs/method.md`, `paper/README.md` and
  `docs/README.md` (where to start, key terms) were tightened; citations of `STATUS.md` for facts it no longer holds
  now point to where they are.
* **A data export.** `scripts/export_attempts.py` (with `--check`) writes `data/fresh/fresh-v1/attempts_table.csv`
  and a documented `attempts_table.md`: the 79 analysed attempts and the 4 reference solutions, one row each, with
  their labels (model proposals; `human_label` empty), the outcome under each condition and their hashes, built with
  the run's own analysis code and tied to its records by tests.
* **Sessions of one's own.** `tracecontract ingest` and `triage` take `--task TASK_DIR`, which registers the task's
  scripted turns: on the committed transcripts, the corrections arrive as harness messages, which the parser reads as
  system text, so `triage` proposed no correction and gave no reason. With `--task` it proposes the corrections that
  the tasks' sidecars record; without it, it warns. `docs/your_own_sessions.md` walks through the pipeline on other
  sessions and says which steps need a model agent or a person; a test reruns every command it shows.
* **Citation.** `CITATION.cff` has a preferred citation of the manuscript (type unpublished, no DOI or arXiv id),
  valid under the CFF schema 1.2.0; `pyproject.toml` lists the documentation and the changelog.
* **One command for every check.** `make check` runs `scripts/check_all.py`: 29 steps (the seven generators, the
  number and abstract checks, the frozen inputs, every regeneration check, including D97's and D98's, the manifests,
  the PDF, the scan and the offline suite), each with one line, its duration and the command that reruns it, and the
  working tree compared before and after; `make check-quick` leaves out the suite; `make setup` installs as the README
  does. `.github/workflows/check.yml` runs `make check` on push and pull request, and a Docker job and a paper job by
  hand; it has not run on GitHub yet. `scripts/verify_frozen_inputs.py` gains check (g) (D96) and exits with status 2
  and a hint where the history is missing, as does a new `requires_history` marker for the tests that read it;
  `scripts/scan_tracked_files.py` uses argparse and gains `--since`; `scripts/cma_v2_extension.py regenerate --check`
  also recomputes the 77 sha256 values that CMA-v2's manifest and lock record; and
  `scripts/check_exploratory_reanalysis.py` checks the exploratory re-analysis byte for byte without editing its
  script, whose sha256 that analysis records. `docs/reproduce.md` was rewritten around these commands.
* **Verification** (the build session, 2026-12-23, on the working tree of this commit). The offline suite: `1854
  passed, 12 skipped, 3 deselected` (277 s; 1,604 passed on `035d227`, D95). `make check`: 27 of its 29 steps passed
  before the commit; `pdf`, which rebuilds from `HEAD`, cannot pass until the rebuilt PDF and its `paper/` are
  committed together (the staged `paper/` built twice to the committed sha256), and `tree-tests` saw the three
  documents that the build session edited while the suite ran. Every generator rewrote its files byte for byte, apart
  from the regeneration that D97 records; `paper/check_numbers.py` (23 files, no finding) and
  `scripts/check_abstract.py` passed; nothing under `results/runs/`, `tasks/`, `data/controlled/`, the protocol, the
  frozen prompts or the abstract changed, and the only addition under `results/analyses/` is the new directory of
  D97. The links of the 103 tracked Markdown files resolve (260 links; the 9 external ones were not fetched), the
  tracked-files scan with `--since 035d227` passed, and `git diff --check` is clean. `ruff check` with its default
  rules reports 37 findings more than on `035d227` (438, not 401), in the new scripts and tests and in three corrected
  modules: style rules (regular-expression aliases, import order, a nested `if`, `sorted()` for a minimum or maximum,
  `ValueError` where ruff prefers `TypeError` for a bad JSON type) and 17 implicit string concatenations inside lists,
  each of which the build session read: none is a missing comma. A ruff configuration for the repository is left to a
  later round. The PDF of the release is the build of D96.

### D100. GitHub's first run of the checks, and the offline suite as an unprivileged user
Times are UTC, 2026-12-23. No recorded result, label, task record, frozen file or generated output changed.
* **What failed.** The workflow of D99 ran on GitHub for the first time, on the pushes of `52a71e5` to `main` and to
  the working branch. Both runs of its offline job failed with exit status 2 after about four and a half minutes. The
  GitHub API that serves job logs is refused to the build session, so it reproduced the job: a fresh clone from
  GitHub, run as an unprivileged user with uid 1001 (as the runner's user is), with an empty cache, the four base
  snapshots fetched from github.com as the job fetches them, and no TeX or poppler on the path. There `make check`
  failed one step, `tests`: 4 tests failed, each only for an unprivileged user.
  * `tests/test_compile_pr_task.py`: the directory of the sandboxed sdist build is owned by the build user (uid 1001)
    with mode 0o700 wherever the change of owner succeeds, which it does for a user who is uid 1001; the test expected
    mode 0o777 for every unprivileged user.
  * `tests/test_third_party_records.py`: the recorded wheelhouses lie under `/root`, which an unprivileged user cannot
    read; the check of their presence raised `PermissionError` where the test meant to skip.
  * Two tests of `tests/test_natural_cli.py` checked that nothing was written under `/tmp/claude-0`, which raises
    `PermissionError` where that directory exists and belongs to another user (in the build container; on a runner it
    does not exist), and `evaluate` read the run directory's manifest before its refusal of a private location.
* **The corrections.** The first test accepts either kind of ownership, the others treat a location that the user
  cannot read as absent, and `evaluate` refuses a natural task's private location before it reads anything under the
  run directory. With them, the simulated job's offline suite passes: 1,839 passed, 26 skipped (among them the 9 that
  need pdflatex) and 22 deselected (the Docker tests, collected because the simulation's stand-in Docker daemon
  answers). Whether the runs on GitHub pass is known only once they have run.

### D101. A second round: lint and strict tests, packaging, gates tied to practice, the bench's pool, documents
Times are UTC, 2026-12-23. Five scopes were implemented in separate git worktrees from `52a71e5`, each by a model
agent that wrote a patch and its notes; two more agents audited `52a71e5` without editing it (their findings, and what
was done with them, are in D102). The build session merged the patches onto `01ecb69` (D100). No recorded result,
label, task record or frozen file changed; the paper's generated files changed only through their generators.
* **Lint and strict tests.** `pyproject.toml` gains a ruff configuration written for ruff 0.16.9: defect-finding rules
  only (pyflakes, syntax-level pycodestyle, bugbear, blind `except`, implicit concatenation on one line, the security
  rules for `exec`, silent `except`, `urlopen` and weak hashes, `subprocess.run` without `check`, unclosed files,
  debugger calls and unused `noqa`). It excludes every hash-locked file and `tests/fixtures`, each with a comment that
  names its lock, and sets `force-exclude`, so a locked file named on the command line is not linted or rewritten
  either. ruff, pytest-xdist and execnet join the dev extra and `constraints.txt` (ruff 0.16.9, pytest-xdist 3.9.0,
  execnet 2.1.2, resolved on 2026-12-23). pytest runs with `--strict-markers`, `-ra`, warnings as errors and strict
  xfail; the warnings setting found an unclosed file in `tests/test_export_attempts.py`, now closed. `make check`
  gains the step `lint` after `env` (31 steps in all), and its test step runs on several processes where pytest-xdist
  is installed; `make lint` and a CI job `lint` run the same command. The configuration's 55 findings at `52a71e5`
  were fixed (36 by this scope, 19 by the scopes that own their files) without a change of output, most by an explicit
  `check=False` where a call reads its own return code or by a `noqa` with its reason. New: `CONTRIBUTING.md` (the
  development loop, the frozen and append-only files, the four code locks and the check that each edit fails, the
  writing rules, how to add a check) and `tests/test_code_locks.py`, which reads the locks from their records and
  fails when an exclusion is removed or the guide drifts from them.
* **Packaging and the command line.** The repository root is found as `TRACECONTRACT_REPO`, else the source checkout,
  else the nearest clone at or above the working directory (`roots.repo_root()`), so a regular install works inside a
  clone. `pip` is a base dependency, since image builds call `python -m pip`, and a missing `pip` or a failed wheel
  download is a one-line error. `tracecontract --version`, `python -m tracecontract`, the version in one place
  (`__init__.py`, read by hatchling), the help grouped by area and an Issues link. `scripts/b1_upstream_checks.py`
  refuses a collection that exits with an error or lists no B1 check, collects every task before it writes any, and
  runs its container with the limits that `sandbox-pytest` sets; the committed upstream files are unchanged, and a
  test rebuilds each byte for byte from its ids. `natural_env.is_pure_python_sdist` read a zip sdist after closing it,
  which raised `ValueError`, and never closed a tar sdist: both corrected, with tests (whether a recorded natural task
  had a zip sdist cannot be checked here, since `data/natural` is not published).
* **Gates tied to practice, and the violators' margins.** *Post hoc, exploratory (not pre-specified).* Two tables of
  `paper/make_tables.py --fresh` (paper Appendix E, Tables 23 and 24; `tab:fresh-gates`, `tab:fresh-margins`), with
  their macros in `generated/fresh/numbers.tex` and their sources in `paper/evidence_ledger_fresh.md`:
  * C1 passes each session agent's own pre-correction state, which `pilot-v0.3.3` and `pilot-v0.3.5-regrade` graded
    with the same C1 (the generator stops unless C1's hashes there equal `fresh-v1`'s), so a gate on that state keeps
    C1 in every family, with its 24 of 27 violators; adding the base commit's own tests makes C1 reject the 10 CS-01
    violators, by construction (they are the regression norm), and leaves it accepting 14 of 27;
  * failing checks per correction violator, by family and condition: in CS-04, C3, C4, B2 and B1 each reject all 10
    violators through one check.
  The paper's §3.1, §6, §7 and Appendix E say so, and §8 gains item 6, "Gross negatives"; `docs/results.md`,
  `docs/limitations.md` and the README follow, and `docs/results.md` adds the protocol's sensitivity view (§18.1) to
  its label-sensitivity table. The release PDF is rebuilt from the committed `paper/`: 86 pages, references from page
  25, no overfull box, 16 underfull boxes, no warning, sha256
  `30f02a43fa8abd9d54e65f5279ffad17ff3b0cb668cc1fb3af38ec705a0c945d` (`RELEASE_PDF_SHA256`; docs/reproduce.md). The
  abstract is unchanged.
* **The bench's pool, schemas and smoke run.** `tracecontract bench-pool --out DIR` exports the 83 candidates that
  `bench-score` reads (each attempt's graded diff, its sha256, and the task's first request and correction, with no
  label, outcome or origin), optionally with blinded ids and a key (`--blind --key`, mode 0600, never overwritten);
  `bench-score --outcomes FILE --key KEY` maps blinded ids back and refuses a key of other run records.
  `tracecontract bench-schemas` writes the JSON Schemas of the bench's files to `docs/bench/` (`make check` step
  `bench-schemas` compares them), and `bench --smoke` grades each task's reference solution and its no-op once with
  the submission and says whether the first passed and the second was rejected, writing nothing.
* **Documents.** 376 prose lines over 118 characters, in `docs/internal_review.md`, `docs/questions_and_exercises.md`,
  `paper/README.md` and `docs/human_review.md`, were rewrapped (5 remain: four headings of the internal review and one
  generated line), with the same words and the same rendered HTML (compared with a CommonMark renderer); process-only
  references were removed from `STATUS.md`, `RELEASING.md` and `docs/method.md`, and their facts checked against the
  records.
* **The merge.** The patches applied in the order packaging, lint, bench, documents, gates, with two conflicts: the
  dev extra of `pyproject.toml` (resolved to pytest, pytest-xdist and ruff, with `pip` in the base dependencies) and
  §2.3 of `docs/questions_and_exercises.md` (both changes kept; its package table gains ruff, pytest-xdist and
  execnet, each MIT by its metadata). Also in the merge: the two new bench commands in the help's bench area; the
  bench's refusal and guide name the new root rule; `docs/README.md` indexes `docs/bench/`; `paper/README.md`
  describes the two new tables; the CI workflow uses `astral-sh/setup-uv@v7`, which runs on Node 24 (GitHub warned
  that v6 targets Node 20); and the scan allows `noreply@github.com`, the committer of the commits that GitHub makes
  itself (web merges and edits, and a `pull_request` run's merge commit), which would otherwise fail `make check`.
* **Checks, on the merged tree before the commit.** `make lint`: no finding. The offline suite:
  `1960 passed, 12 skipped, 4 deselected` in 223 s on one process (73 s with `-n auto`); the 106 tests more than in
  D99 are the round's new tests, and the fourth deselected test is the bench's smoke test, which needs a Docker
  daemon. `make check`: 30 of its 31 steps passed in 169 s; `pdf` failed as it must before the commit, since it
  rebuilds the PDF of the committed `paper/`: that build gave `e4c0bb3c…`, the sha256 recorded for the PDF that this
  commit replaces.

### D102. The two audits of `52a71e5`, and three corrections of the record
Times are UTC, 2026-12-23.
* **The audits.** Two model agents read `52a71e5` without editing it. A first reader, in a fresh clone, ran the
  README's quick start, `make check-quick`, `make check`, the offline suite, the commands of the bench guide and of
  `docs/your_own_sessions.md`, a link and anchor check, and read the PDF. An adversarial reviewer re-derived the
  numbers that D96 to D99 added, re-ran the changed code's refusals, and rebuilt the PDF. What they found to hold: the
  README's lead table, `score.md`, `analysis.md`, `docs/results.md`, the leaderboard, Figure 2 and paper Tables 3 and
  5 agree; `make check` passed 29 of 29 steps in a fresh clone; the PDF rebuilt to its recorded sha256; no link or
  anchor is broken. The first reader reported 20 findings (9 medium, 11 low) and the reviewer 15 (3 medium, 12 low).
  Among them: the bench guide's commands call a bare `tracecontract`, which the README's install does not put on the
  path; its `--outcomes` example is refused as written; "a contrast the design largely fixes" can be read as praise of
  the design; the README leaves out that the transcript audit flagged 26 of the 80 attempts, that `fresh-v1` was
  designed after the pilot's results, and that 76 of the 80 attempts' context held the build session's task-list
  reminders; `bench-compare` passes on a partial grading and stops with a traceback on an unknown task; the stricter
  test linter of D98 accepts a check that names `run_python` without calling it; `grade` prints a traceback when an
  image build fails; and the scan would fail every `make check` after a commit made in GitHub's web interface. The
  last is corrected in D101 and the next two items are corrected below; the rest are left to the next round.
* **An unrecorded edit of the natural workflow's record.** `52a71e5` also changed the header comment of
  `experiments/natural_workflow/natural_phase.js`, the record of the workflow that the natural arm ran with: its
  sentence "Not yet run: the build stopped at a usage limit before the first natural agent (D66)", written before the
  first run, now says that phases P1 to P4 of the first sample's six accepted families ran with it, and so did the
  later phases, as the directory's README says. The script's code is unchanged; its sha256 went from
  `3f1e551db14b926efadc1410caa516906b0bb3fb83cc80d15125886a82c7df5b` (as D86 left it) to
  `4e3c9317dd5d461b3af0e3290ed8e2bbfc94bda992c9bff41c5569f1d294e5dd`. D96 to D99 did not record the edit, and no
  record holds either hash.
* **D99's lint counts.** D99's absolute ruff counts (438 at `52a71e5`, 401 at `035d227`) came from a rule selection
  that the entry did not record. With ruff 0.16.9's default rules and no configuration (`ruff check --isolated`) over
  the files tracked at each commit, they are 876 and 838, 38 more; the reviewer counted 896 and 859 in its clone, 37
  more. From D101 on, the selection is the configuration in `pyproject.toml`, under which `make lint` finds none.
* **A stand-in `docker` over the host's.** The simulation of D100 wrote a stand-in `docker` script, meant only for the
  simulated user's path, through a symbolic link on that path onto the host's `/usr/bin/docker`, from 09:53:43 to
  about 10:38. In that window `docker info` succeeded on this host, so the suites that the round-2 agents ran
  collected and deselected the 19 Docker tests of `tests/test_sandbox_isolation.py` instead of skipping the module (11
  skipped and 22 deselected, not 12 and 3), and the Docker-marked tests that they ran failed at the stand-in's refusal
  of `docker build`; no pass count changed. The original binary was restored from its package (docker-ce-cli 5:29.9.3,
  with the md5 that dpkg records), and `docker info` again reports that no daemon answers.

### D103. One run of the checks for each commit, and none cancelled

* **What changed.** `.github/workflows/check.yml` starts on a push to `main` (and on a pull request, or by hand),
  where it started on a push to any branch. Its `concurrency` block, which cancelled a run when a later push to the
  same branch started another, is removed. The lint job, which installs ruff alone, saves no setup-uv cache, and the
  Docker job restores the offline job's cache without saving one. The offline and Docker jobs try each snapshot's
  fetch from github.com up to three times, 20 and 40 seconds apart; a retry is safe, because the fetch starts again
  from the cached bare repository and the export replaces the snapshot directory.
* **Why.** Each commit is pushed to `main` and to the working branch, so each started two identical runs, and a
  failure was reported twice, as the failure of `52a71e5` was (D100). A cancelled run ends without a result for its
  commit, and nothing called for one: a run takes about three minutes. The lint job and the offline job hash the same
  files into setup-uv's cache key, so the lint job's cache, of ruff alone, took the key first and the offline job
  could not save its own: the warning "Failed to save: Unable to reserve cache" on the runs of `086dc46`, whose checks
  passed. A network error in the snapshot fetch was the one way a run could fail that the repository's content does
  not decide.
* **What did not change.** The jobs, their commands and what `make check` runs. The test that reads the workflow
  (`tests/test_check_all.py`) pins the triggers, the absence of `concurrency`, the two cache settings and the retries;
  `CHANGELOG.md`, `CONTRIBUTING.md`, `docs/method.md` and `docs/reproduce.md` say when the workflow runs.
* **Checks, before the push.** The workflow test and the tests that read the changed documents passed. D100's
  simulation of the two jobs, as an unprivileged user in a fresh clone of this change with the workflow's install:
  `make lint` found nothing and `make check` passed its 31 steps in 226 s.

### D104. A third round: the command line, the bench, the documents' commands, the README, the paper's wording
Times are UTC, 2026-12-23. Five scopes were implemented in separate git worktrees from `086dc46`, each by a model
agent that wrote a patch and its notes; three more agents audited `086dc46` without editing it. The build session
merged the patches onto `0354890` (D103). No recorded result, label, task record or frozen file changed; the paper's
generated files changed only through their generators, and the abstract is unchanged.
* **The command line.** No command outside the bench prints a Python traceback for a bad input or a failed external
  step: a missing or empty task or run directory, a malformed JSON or JSONL file, an unknown id or enum value, an
  `--out` that cannot be written, a failed `git fetch` and a closed stdout end with one line that names the command
  and the problem (exit 1, or 2 for a usage error). Of 232 such cases, run through the installed command with no
  Docker daemon, 103 ended in a traceback at `086dc46` and none do now. A failed image build is one line that names
  the step and says that nothing was graded or written; the Docker check before any work (D98) is unchanged.
  `reconstruction-check --write` no longer creates a missing task directory, and `natural-index` no longer overwrites
  the index with one of no task. The B1 upstream-only view, one of the exploratory analyses of D37, passes no result
  of a task without upstream checks, and a timeout stays an infrastructure outcome; no recorded number changes, since
  every controlled task has upstream checks (726, 227, 455 and 771).
* **The bench refuses what it cannot score correctly.** `bench-compare` compares only a finished grading of a
  baseline graded with the run's harness, repeats and frozen tests, whose `results.jsonl` holds one result of every
  pair of its tasks and no other line (before, a grading with no result line passed); a result of a task outside the
  pool is refused instead of stopping with a traceback. `bench-score --out` checks every destination first and writes
  `score.json` and `score.md` together or not at all. `bench` refuses a symbolic link in its output directory (a
  linked task directory let a resumed run replace files outside it), checks the results already there before it
  writes, and records `finished_at` only when every pair is graded. A key or CSV column given twice, a CSV field
  beyond the reader's limit and JSON nested beyond the parser's limit are refused. The test linter requires a check to
  call `run_python` or `run_cmd` (a reference or an alias that is not called does not count) and refuses what could
  make pytest collect, skip or stop a test outside the check list: a test defined inside a block, a test name bound by
  an assignment or an import, `unittest.SkipTest`, pytest hooks, settings files and more; `lint-tests` refuses a path
  that is not a directory. All 28 published process-separated verifiers, the FX-01 fixture's verifier and the guide's
  example check pass the linter, as before; on the four in-process `repo_tests` overlays, which it does not gate, it
  reports 84, 211, 41 and 242 findings where it reported 75, 211, 40 and 237. `docs/benchmark.md` states the new
  rules and refusals; each fix has a test that fails at `086dc46`.
* **Every command in the documents runs as written.** Every fenced command block of the README, `CONTRIBUTING.md`,
  `RELEASING.md`, `paper/README.md` and `docs/*.md` was run in a fresh clone of `086dc46` (4 CPUs, no Docker daemon,
  TeX Live 2023): the offline commands as written, the Docker commands to their refusal. Fixed: the bench guide runs
  `.venv/bin/tracecontract` (a bare `tracecontract` exits 127); its outcomes example builds a complete file from the
  attempts table, which scores as the published C3; it says that `--blind` hides the ids only (in CS-01, 10 of 10
  `u1` and 1 of 10 `final` graded diffs edit `README.md`) and that only the grader's logs (about 18 MB) were measured
  on disk; the review guide's merge command reads the packet's label files; `RELEASING.md`'s scan uses
  `--since 04682b5`; the data card's sentence on the harness context follows the paper; the exercises page cites
  paper §9 and `paper/README.md` where it cited `STATUS.md`, and adds `086dc46` values beside its dated outputs; the
  task cards' prose wraps at 118 characters. Measured there: `make check` 195 s (the suite 88 s) and
  `make check-quick` 105 s; in the working checkout `make check` took 179 s (77 s); `docs/reproduce.md` gives these,
  and the Makefile's help rounds them. `tests/test_docs_commands.py` fails when a bare `tracecontract`, `python`,
  `pytest` or `ruff` line is added to a command block.
* **The README and the status.** The README's first screen states the question, the lead contrast with its main
  caveat ("a contrast that the study's construction largely determines"), B1's 34 of 50 and where to read next; a CI
  badge links the workflow on `main`. The lead section names the transcript audit (26 attempts flagged, one excluded
  under a rule fixed after the first family's flags had been read) and its sensitivity view (C1 accepts 18 of the 20
  violators left, C3 none); limitation 9 adds the task-list reminders (in 76 of the 80 attempts) and limitation 6 that
  `fresh-v1` was designed after the pilot's results. B2 is named as paper Table 3 names it, the session-LLM baseline.
  The README's figure captions leave out the marker sentence, which the paper keeps; Figure 1's caption says that the
  excerpts are quoted from the scenario files that script the user turns, where it said "synthetic". `CITATION.cff`
  lists both licences (MIT, CC-BY-4.0; valid CFF 1.2.0). Six key terms join the glossary: acceptance gate, CMA-v2,
  mapper, witness check, generic mutant and preservation norm.
* **The paper's wording.** In every section but the frozen abstract, each post hoc analysis carries the label as an
  italic sentence of its own, "Post hoc, exploratory (not pre-specified).", never inside parentheses (in the main
  text, 14 such sentences where there were 3); `docs/results.md`, `docs/lessons.md`, `docs/limitations.md`,
  `docs/method.md`, `paper/README.md`, the README and `STATUS.md` follow the same rule. The lead contrast is "largely
  fixed by construction" wherever the text describes it, except the abstract, which keeps "the design largely fixes".
  Terms are defined at first use: mapper and violated set (§2.2, §2.3), near miss (§1), and the blinded review packet
  (a pointer to App. H). Smaller edits for a first reading: the excluded attempt's reason (§1), what the predefined
  audit grades (§1), the size rule (threat 10), "an internal review by models" (§2.4), and the audit of Appendix J
  named as the audit of the labels' blind spots. No number changed (`paper/check_numbers.py`: no finding; the abstract
  1,897 of 1,900 characters), and two tests guard the label's form and B2's name.
* **The audits of `086dc46`.** Three model agents read `086dc46` without editing it. A reviewer of the
  datasets-and-benchmarks kind rebuilt the PDF and re-derived Tables 3 and 4 and the run's bookkeeping from the raw
  records, and they hold (among them C1 and C2 accept 24 of 29 invalid attempts and reject 13 of 50 valid ones, and
  the 672 graded pairs are 427 passes and 245 task failures); a code reviewer read the grading path, the statistics
  and the bench; a public-hygiene auditor read the commits since `035d227`, the tracked files and the PDF, and planted
  examples to test the scan. They reported 10 findings (3 medium, 7 low), 10 (2 high, 5 medium, 3 low) and 10 (3
  medium, 7 low). The most serious: copy and rename header lines in a candidate's patch pass the filter of protected
  paths, and a copy from a path outside the workspace could bring a host file into it; C-quoted file names pass the
  filter too (no recorded patch has such lines or names); Table 24 and §8 item 6 present CS-01's margin as 14 of 14
  failing checks, of which 8 fail on a keyword that only the correction names; and the scan's rule for session-local
  paths misses the scratch directories of the sessions after `035d227` (no such path is in the repository or its
  history), reads a binary file by its path only, and allows every GitHub no-reply address. D105 corrects the margin,
  and this entry the research brief's two sentences that addressed the owner (`docs/research_brief.md`, "Would the
  author accept the dataset terms?" and "This would be outreach on the author's behalf."); the other findings are left
  to later entries.
* **The merge.** The patches applied with `git apply --3way` in the order command line, paper wording, documents'
  commands, README, D105's tables, bench, with one conflict: the decision log's row of the README's index, resolved to
  the README scope's text. Also in the merge: the passages of `docs/benchmark.md` that the bench scope wrote for
  another scope's file (its rules, `--check`, `bench-compare`, output and `bench-score` passages) and D105's prose.
* **Checks, on the merged tree before the commit.** `make lint`: no finding. The offline suite:
  `2221 passed, 12 skipped` with `-n auto` in 111 s on 4 CPUs; the 261 tests more than at `086dc46` are this round's
  and D105's. The release PDF, rebuilt from the merged `paper/`: 86 pages, references from page 25, no overfull box,
  16 underfull boxes, no warning, sha256 `82dffffe5eb4ddd665060df64a08c25991e458e3e7a3b181228f9236d5ea491a`
  (`RELEASE_PDF_SHA256`; `docs/reproduce.md`). `scripts/render_readme_figures.py` finds the README's figures and
  captions equal to the PDF's.

### D105. The violators' margins split by the correction's interface, and C3's check on R-zero-step
Times are UTC, 2026-12-23. *Post hoc, exploratory (not pre-specified).*
* **What changed.** Table 24 (`paper/generated/fresh/fresh_margins.tex`, Appendix E) gains a column, Interface, for
  CS-01, the one family where a violator fails a condition's check on the correction's interface: a check whose
  recorded message has a line that reports a TypeError or an AttributeError and names an identifier of the
  correction (turn U2) that the first request (turn U1) lacks, quoted after the error or as a keyword argument of the
  call on that line. Of the 14 checks of C3 and of C4 that every CS-01 violator fails, 8 fail this way, each with a
  TypeError on `strip_trailing_zero`; so do 11 of B2's, 11 of B1's 49, 10 of the reference checks' and 5 of the
  independent labeler's checks. No failing check of a CS-03 or CS-04 violator does. `paper/make_tables.py --fresh`
  emits the split (`mg.iface.*`, `mg.other.*`) and C3's and C4's checks on the requirements that every violator
  breaks, under both model mappers (`mg.broken.*`): in CS-04 one check each, on R-zero-step, the one every violator
  fails. §8 item 6, "Gross negatives", is renamed "Violators, not near misses" and states the split, and Appendix E's
  paragraph "Gates and margins" states the rule and the split; `docs/limitations.md`, `docs/results.md` and the
  README follow.
* **Why.** The paper's reviewer of D104 found that "every CS-01 violator fails every check of C3 and of C4"
  overstated the margin: most of those failures are calls with a keyword that the violators, made without the
  correction, never defined. The same review found that the CS-04 margin rests on one check of C3 and of C4, and that
  "gross negatives" was never defined.
* **What did not change.** Every existing cell of Table 24 and every existing macro; the post hoc label of the table
  and of the item; the run's records. The rule reads only the recorded messages, so its counts are floors: messages
  keep their last 1,500 characters, and one CS-01 check of C3 and C4,
  `test_strip_sweep_removes_only_trailing_dot_zero`, fails with a result that the record does not show.
* **Checks.** `tests/test_make_tables_fresh.py` recomputes the split with its own reading of the rule, for every
  family, condition and label source, and the R-zero-step counts from the specs and both mappings; the generator's
  second run gives the same bytes; the table fits the text width (456 pt of 470 pt).
  `tests/test_science_posthoc.py` ties the sentences of `docs/results.md` and `docs/limitations.md` to the generated
  numbers.

### D106. The patch filter reads a patch as `git apply` does; two exact tests at larger sizes
Times are UTC, 2026-12-23. A model agent implemented this from `0354890` in a separate git worktree; the build session
merged it onto `28f3c7b` (D104).
* **What changed.** `tracecontract.patches` reads each file section of a candidate patch as `git apply` (git 2.43)
  reads it: lines end at "\n" only, C-quoted names are unquoted, the names of a `diff --git` line, of the `---` and
  `+++` lines and of copy and rename lines are each read as git reads them, and a section ends where git's count of
  its hunk lines ends. `filter_patch` refuses copy, rename and similarity lines, a symlink or gitlink mode wherever it
  stands (new, old, deleted or on the index line), a mode number other than 100644, 100755, 120000 and 160000, and
  every section that git might read otherwise; it removes a section when its old or its new name is protected, and
  refuses a patch when git would read the approved patch otherwise than the sections kept. `apply_patch` runs git
  without the caller's `GIT_*` variables and configuration and with `GIT_DIR=/dev/null`, so that git never looks for a
  repository; a dry run comes first, whose list of files must be the filter's, and it refuses an unsafe name (the
  source of a copy included), a skipped file and a symlink that no section declares. Its refusals of the patch itself
  are a `PatchPolicyError` (a kind of `PatchApplyError`); the grader passes it the filter's accepted paths and records
  such a refusal as `patch_rejected`, the candidate's fault (a task failure), like the filter's own refusals.
  `diff_dirs` keeps the carriage returns of a CRLF file. The sign-flip counter keeps its packed integer up to 2^24
  bits and counts exactly by halves above; the binomial CDF of the Clopper-Pearson interval keeps its expression up to
  1,000 trials and sums logarithms above.
* **Why.** The code review of D104 found that copy and rename lines let a candidate create a protected file, delete a
  protected test, or copy a file of the host into the workspace; that quoted names hid protected names; that
  `git apply` inside an enclosing work tree skipped every file and exited 0, so that a candidate would be graded as
  the base; that a captured patch of a CRLF file lost its carriage returns; that the sign-flip test ran out of memory
  at ten families with pairwise coprime denominators; and that the interval overflowed from 1,030 candidates.
* **What did not change.** Each of the 166 recorded candidate patches (under `tasks/`, 8 of them empty, and the FX-01
  fixture) gets the same report and the same approved text from the filter of `0354890` and from the new one, none has
  a copy, rename or quoted-name line, and the 164 of the four controlled tasks give the same tree with either
  `apply_patch`. The grader makes each workspace with Python's `tempfile`, under the system's temporary directory, and
  in `fresh-v1` C3 passes all four reference solutions, whose changes its checks test, so those patches were applied.
  Both sign-flip counters give exact counts. Every generated file regenerates byte for byte. No grading was rerun (no
  Docker daemon here), and the natural arm's candidate patches, which are not published, were not compared.
* **Checks.** 65 new tests, 54 of which fail on the code before the change (the 65th, added at the merge, on the
  grader's handling of a `PatchPolicyError`); a comparison of the filter's reading with `git apply --check --verbose`
  on 16,000 random patches and on 3,000 honest patches of random trees with 3,000 mutations of them found no approved
  patch that git reads otherwise, where the old filter, on 4,000 random patches, approved 2,628, of which git could
  not parse 1,537 and read 791 with other names.

### D107. The publication scan's generic rules
Times are UTC, 2026-12-23. A model agent implemented this from `0354890` in a separate git worktree; the build session
merged it onto `28f3c7b`.
* **What changed.** `scripts/scan_tracked_files.py` reports a session-local path anywhere under the build's temporary
  root and the tool's hidden directory in a home named by its user, also with JSON-escaped slashes. It reads the text
  of binary files (a PDF's objects, inflated streams, strings and metadata; a PNG's text chunks; other files'
  printable runs), and leaves out, and counts, images, font programs past their clear text, cross-reference streams
  and other filters. It allows the author's GitHub no-reply address exactly, and GitHub's no-reply domain only in a
  commit's author and committer fields, which a pull request from another account carries. It adds PGP key blocks,
  `ASIA` key ids and the natural sanitiser's token formats (one rule per kind; a test keeps them equal to the
  sanitiser's). It reports a private marker or a name of the AIDev logins that a line break splits, makes the pytest
  exception exact, and finds an address that holds or is followed by an underscore. The docstring lists what the scan
  catches and what it does not (among the latter: secrets found only by their context, PDF text split by kerning or
  drawn with font-specific codes, and generic home paths). `docs/data_card.md` says which addresses of the author it
  allows.
* **Why.** The public-hygiene audit of D104 planted examples that the scan missed: the scratch directories of the
  sessions after `035d227`, an address and a token inside a PNG and a PDF, a third party's GitHub no-reply address,
  PGP and `ASIA` keys, a name wrapped over two lines, and addresses at a `pytest.` domain or before an underscore. No
  such path, address or token was in the repository; the scan gates `make check` and the release checklist's full
  scan.
* **What did not change.** On the tree and the commits since `035d227`, the new rules found three synthetic test
  values: two fixture strings in `tests/test_generator_audit.py` were split (their values at run time are unchanged),
  and the natural sanitiser test's connection string is allowed by its file and exact text. The scan of `make check`
  reports no finding and takes 4.0 s (7.9 s before). Over the whole history, which `make check` does not scan, it
  reports 20 findings, the 16 of the earlier rules and four in older versions of the same fixture file, all
  session-local paths committed before `035d227`; the history is kept (D84, D93).
* **Checks.** 69 new tests, 47 of which fail on the scanner before the change (the others are controls).

### D108. The paper's and the documents' claims after the third round's readings, and the release PDF rebuilt
Times are UTC, 2026-12-23. Three scopes were implemented from `28f3c7b` in separate git worktrees, each by a model
agent that wrote a patch and its notes: the paper's claims and the documents' claims (this entry) and text encodings
(D109). A model agent reviewed each patch against its scope and the records without editing it. The build session
merged the patches onto `74810ed` (D106, D107), with no conflict, and applied the reviewers' fixes. No recorded
result, label, task record or frozen file changed; the paper's generated files changed only through their generators,
and the abstract is unchanged.
* **What changed in the paper.** The body answers a skeptical reading of the paper's body made in the third round,
  which D104 does not list (two of its points were D105's). §1's findings open with "Under the label rule" and give
  the preservation-norm sensitivity fixed in CMA-v2's plan (P0-3) beside the counts it changes: 32 of the 39 attempts
  given the correction are valid under it (39 of 39 under rule D19), C3, C4 and B2 accept 15 of 42 invalid attempts (2
  of 29) and B1 rejects 21 of 37 valid ones (34 of 50), while the violators and their acceptance do not change. §1
  says that the violators follow from what the first request says or leaves open, and §1 and §3 that the `u1`-`final`
  contrast measures the information in the instruction, not the agents' capability. §3.2 gives the smallest one-sided
  p of the planned comparisons, 0.125, beside the design's floor of 0.0625, and says why estimand 3 has no test of its
  own: the protocol fixes the estimands as descriptive (§15.4) and attaches the sign-flip test to the paired
  comparisons (§15.7), and a test on the violators alone, over the three families that have any, could not go below
  0.125. Every passage that splits B1 by its checks' origin follows the post hoc label, and the tests that the session
  agent added are called B1's only checks that catch the 17 invalid attempts that break no base test, which C3, C4 and
  B2 reject too. Table 1 gives the reference-check writers' configuration as "not recorded; stated later as A", since
  protocol §15.5 and D55, which say configuration A, were written after the checks and no generation record names one;
  §2.3, Appendix D and §3.4 say so. Table 41 and Appendix G state that the S9 Wilson intervals treat comments as
  independent, though the qualifying comments come from 25 PRs in 14 repositories (first sample) and from 42 PRs in 19
  (extension), and that the extension is all the other S8a comments in comment-id order, not a sample. The gates of
  §3.1 and §7 are practice-style gates applied to C1, and Table 23's caption names the families whose pre-correction
  state the label rule labels valid (CS-02, CS-03) and invalid (CS-01, CS-04). The captions of Tables 4, 16 and 51 to
  54 carry the post hoc label as a sentence of its own, and §5's reading of the natural families with the reference
  gate, written after the analysis (D80), now begins with it, as do the passages of §1 and §7 that give the same
  reading.
* **New numbers and their sources.** `paper/make_tables.py --fresh` emits `cmp.min.p.one` (0.125, the smallest
  one-sided p of the comparisons in `results/runs/fresh-v1/analysis.json`), `cv.families` (3, the families with a
  correction violator) with `cv.floor.one` (0.125), and `gate.pre.valid` and `gate.pre.invalid` (the last rule-D19
  label of each family's `tasks/CS-0*/candidates/*-pre-correction.json`, refused unless both pilot analyses propose
  the same). Its natural mode writes the funnel's caption only if the extension's recorded rule screens every
  remaining S8a comment in comment-id order and the two samples together are the S8a comments. The ledgers grow from
  1,618 to 1,628 entries (fresh) and from 217 to 218 (natural); no existing macro or table cell changed.
* **What changed in the documents.** The README's In brief and lead give the same sensitivity, after the label, where
  B1's 34 of 50 and the 39 of 39 first appear (13 valid attempts relabelled, B1 rejecting 21 of the 37 left, 32 of the
  39 valid), and item 4 of `docs/results.md` gives 21 of 37 after its label. The README no longer calls the violators
  the agents' own mistakes: they are attempts made from the first request alone, and in CS-01 they do what the first
  request asked, which the correction retracted. Where a document splits B1 by the checks' origin, the label comes
  first, and the document says that C3, C4 and B2 reject the 17. The section "Gates tied to practice" of
  `docs/results.md` is now "Practice-style gates applied to C1", its anchor and the links to it with it, and says
  which pre-correction states the label rule labels valid and which invalid. The reading of the natural families with
  the reference gate carries the label first in the README, `STATUS.md`, `docs/results.md` and the exercises file, and
  so do lesson 3's reading of the near misses and the README's item "Violators, not near misses". The README's note on
  AI assistance says that the repository names the agent tool in many places, among them the protocol, this log, the
  data card, the manifests, the exported prompts, the provenance fields, the ingestion code and the command-line help,
  that this log names the model family (D14, D47), that the controlled transcripts record the session agent's model,
  and that each commit message through the release audit (`035d227`) ends with a co-author line that names a model and
  a session line; it writes no name. `docs/README.md`'s note on the essay names the two frozen files that relate the
  study's outputs to the essay's problems (CMA-v2's plan, its §10 and §13, and the research sweep's prompt). Every
  post hoc label in the living documents is an italic sentence of its own, and no command block carries one. The
  exercises file's header adds this entry.
* **The reviews and the merge.** The paper's reviewer found five defects, all fixed here: Table 41's "every other S8a
  comment in comment-id order" read as every second comment (medium; now "all other S8a comments"), Table 53's
  apposition made the reference the extension of CMA-v2, Table 54's last clause read as a fifth item of its list, §3.4
  still stated configuration A as a fact just before the sentence that says it cannot be checked (now "by later
  statements"), and §1's findings opened without "Under the label rule". The documents' reviewer found seven low ones,
  all fixed: lesson 3 and the README's item on the violators lacked the label, item 4 gave 21 of 37 before its label,
  the heading kept the gate name that the skeptical reading questioned, the note's list of places read as complete and
  its sentence on the commits went beyond the commits that the test binds, the test of D14 and D47 matched a word that
  the tool's name shares (it now removes the tool's name first), and the exercises file's header lacked this entry.
  The paper scope's suggested README wording for the sensitivity, the violators' origin and the gates was not taken,
  since the documents' patch words each point and agrees with the paper. Also in the merge: §5's label (pinned by
  `tests/test_natural_template.py`), the tests that read the renamed heading, the new gate name in the generator's and
  a test's comments, and `docs/your_own_sessions.md`, which says how `--patch-file` is read (D109). The review of the
  merged tree found three low defects of this entry's scope, fixed before the commit: §1 and two paragraphs of §7 gave
  the reading of the natural families without the label, this entry and two test files cited the skeptical reading's
  private finding numbers, and the generator's docstring kept the old gate name.
* **What did not change.** The abstract (1,897 of 1,900 characters). The paper scope measured four additions that it
  proposes to the abstract's owner: A, +38 characters (the sensitivity: 39 of 39 and 32 of 39); B, +49 (what the first
  request produces); C, +83 (the split of B1 by origin, with the label); D, +18 (the smallest p). Together they give
  2,085 characters, 185 over the limit, so the author must choose a subset or cuts that remove no caveat; the scope
  found that the body does not contradict the current abstract. Figure 2 is unchanged, though the reading asked for
  its denominators per dot: its panel titles give them, labels per dot would collide, and the figure's committed bytes
  would change. Every record, every existing macro and table cell, Figure 1 and the hash-locked and frozen tables are
  unchanged; no caveat was removed; every label is a model proposal and no human label exists; CS-02's adjudication
  stays open. *Post hoc, exploratory (not pre-specified).* This label stays on the gates, the reading by behaviour,
  the split of B1 by origin and the audit CMA-v2.
* **Checks, on the merged tree before the commit.** `tests/test_paper_claims.py` (10 tests) ties each new sentence of
  the paper to its macros and records, among them the git dates of the writers' statements (`requires_history`);
  `tests/test_docs_claims.py` (41 tests) ties each claim and number of the documents to its record;
  `tests/test_make_tables_fresh.py` and `tests/test_make_tables_natural.py` recompute the new macros, the
  pre-correction labels and the extension rule, and test the refusals. Every generator's second run gives the same
  bytes; `paper/check_numbers.py`: no finding; `make lint`: no finding. The offline suite: `2474 passed, 12 skipped`
  with `-n auto` in 81 s on 4 CPUs; the 119 tests more than at `74810ed` are this round's. The release PDF, rebuilt
  from the merged `paper/`: 88 pages (86 before), Section 10 from page 25, the references from page 26 and Appendix A
  from page 30, no overfull box, 16 underfull boxes, no warning and no undefined reference, sha256
  `a3a67067df52c8bfc8d0a54b0df16d90ab790e6dfb1ab17e22642a34c73a5eea` (`RELEASE_PDF_SHA256`; `docs/reproduce.md`); the
  README and the release notes give the new page count. `scripts/render_readme_figures.py` finds the README's figures
  and captions equal to the PDF's.

### D109. The command line and the scripts read and write text as UTF-8; `compare_runs.py` refuses bad input
Times are UTC, 2026-12-23. A model agent implemented this from `28f3c7b` in a separate git worktree and a model agent
reviewed it without editing it; the build session merged it onto `74810ed` with D108 and applied the review's fixes.
* **What changed.** `add-candidate --patch-file` stores the file's bytes decoded as UTF-8, whatever the locale: a diff
  of a file with CRLF line ends keeps its carriage returns, its sha256 is the file's, and it applies; a file converted
  to CRLF as a whole (its `diff --git` and `@@` lines end in a carriage return, which git never writes) is read with
  each CRLF as an LF, which gives back git's patch of LF files, and of CRLF files only when every LF became CRLF (a
  conversion that leaves a CRLF as it is, as editors do, still loses a CRLF file's carriage returns); a file with CR
  line ends only is read with each CR as an LF; a UTF-8 patch is stored as it is under a Latin-1 locale; a file that
  is not UTF-8 is refused on one line, with nothing written. `render-session` and `export-gen-workspace` write UTF-8,
  and `sandbox-python` and `sandbox-pytest` decode the sandbox's output as UTF-8, with each byte that is not UTF-8
  replaced. Every read and write of a text file in `cli.py` and the scripts, but the hash-locked ones and the scan,
  names UTF-8 (39 calls at `28f3c7b`: 30 in 12 scripts, 5 in `compare_runs.py` and 4 in `cli.py`), with the newline
  handling unchanged but for `add-candidate`'s patch file, which is read as bytes; `tests/test_text_io.py` keeps it
  so. `scripts/compare_runs.py` refuses a run directory that does not exist or cannot be read, a run without
  `manifest.json` or a results file, a file that is not UTF-8 or not JSON, a manifest task whose `task_dir` is not a
  path, a results line that is not a result and an output path that is a directory, each on one line that names it,
  with nothing written (exit 1; a wrong command line exits 2); an output path that cannot be written, such as a name
  too long for the file system, fails on one line too. The grading note of a score report on blinded outcomes adds
  that blinding hides the ids only and that a diff's content can still show the variant (in CS-01, all 10 `u1`
  attempts edit `README.md` in their graded diffs, and 1 of the 10 `final` attempts does), as the bench guide says.
* **Why.** The code review of D104 found that `add-candidate` read a patch file in the locale's encoding with
  universal newlines, and that the command line's other reads and writes used the locale's encoding too. Reproduced at
  `28f3c7b`: a diff of a CRLF file lost its 4 carriage returns, so the stored patch had another sha256 and no longer
  applied; under a Latin-1 locale a UTF-8 patch was stored as other text with another sha256, `render-session` ended
  in a `UnicodeEncodeError` on CS-02's session and left an empty file, and it wrote CS-04's in Latin-1; under the C
  locale a valid UTF-8 patch was refused; and a byte of the sandbox's output that the locale could not decode ended
  the command. The run of every documented command (D104) found that `compare_runs.py` ended in a traceback when a run
  directory did not exist, and that the bench's note on blinded outcomes did not say what the guide says. The review
  of this change found that reading the patch file as bytes broke a case that worked before, a patch file converted to
  CRLF as a whole, now read back to LF; that a manifest task whose `task_dir` is not a path, and an output name too
  long for the file system, still ended in a traceback; that a comment said the opposite of the code; and that the
  test file cited finding numbers that only the round's private notes hold. Each is fixed. The review of the merged
  tree found that a patch file with CR line ends only, which applied before, was stored unreadable, that the texts on
  the CRLF read-back claimed more than it does, and that a run directory whose name is too long for the file system
  still ended in a traceback; each is fixed before the commit.
* **What did not change.** A patch made from LF files in a UTF-8 locale is stored exactly as before, and in a UTF-8
  locale every script reads and writes the bytes it did: the 15 recorded comparisons of `compare_runs.py` regenerate
  byte for byte, and every generated file and record is unchanged. The two new test files of the scope,
  `tests/test_compare_runs.py` and `tests/test_blind_note.py`, stay separate files: the first imports helpers from
  `tests/test_text_io.py`, as `tests/test_bench_pool.py` imports from `tests/test_bench.py`, which pytest's default
  import mode allows and which the suite and `make check` use. Left for a later entry: the paper's generators (113
  reads and writes in `paper/make_tables.py`, 2 of them added by D108, and 13 in `paper/make_figures.py`) and other
  modules of the package (37 calls, among them `analysis.py`, `harbor_export.py` and the Docker runner) still use the
  locale's encoding, so `make check` does not yet pass under a Latin-1 locale.
* **Checks.** `tests/test_text_io.py` (19 tests), `tests/test_compare_runs.py` (41) and `tests/test_blind_note.py`
  (3): each behaviour that changed has a test that fails on the code before the change, the review's fixes included.

### D110. The paper and the documents after a final audit of `69dc011`, the tests' public hygiene, the PDF rebuilt
Times are UTC, 2026-12-23. Model agents made a final audit of `69dc011` through five readings: an engineer new to the
project working from a fresh clone, the numbers, what must not be public, a reader of the paper, and the code and the
command line. A second model agent reproduced each finding and judged it, with a corrected fix where the given one was
wrong: of 42 findings, 33 were judged real, and the other 9 were not reproduced as defects or were already stated in
the repository. One of the real ones, the repository's settings on GitHub, is the author's step. Three scopes were
implemented from `69dc011` in separate git worktrees, each by a model agent that wrote a patch and its notes and took
the second agent's corrected fix wherever there was one: the paper, the documents with the tests' public hygiene (this
entry), and the command line, the dependencies and the test configuration (D111). The build session merged the three
patches, with no conflict (they change disjoint files), applied the scopes' notes where they held and rebuilt the
release PDF. A third model agent reviewed the merged change. Before this entry was committed, the build session put
back the earlier wording of a sentence of `paper/README.md`, whose change came from a finding judged not real, took
out the guard's patterns beyond the form that the second agent kept, removed the private ids of another form that the
third agent found in three test files, and corrected this entry's statement on the verdict word in the PDF; no fix or
improvement that the second agent rejected was kept. No recorded result, label, task record or frozen file changed;
the paper's generated files changed only through their generators, and the abstract is unchanged.
* **What changed in the paper.** No verdict word is applied to a model's output any more. §4's item on the label
  rule's selection effect says that the label rule labels 15 of the 20 near misses invalid through the reference
  checks (Table 2), the other 5 being ambiguous, and that C3 accepts 0/15 of the near misses labelled invalid and 3/5
  of the ambiguous ones, where it gave the reference checks' result in a verdict word and split C3's counts by that
  word; Appendix F says "near misses labeled invalid" where it used the same word; and Appendix D says that a strict
  audit of the five writer transcripts found no read of forbidden material (D58) and that a second agent that checked
  the same transcripts independently found none and reached the same verdicts, where the second agent's check was
  given in that word. Table 8's row v0.5 says that local hashing is not a formal preregistration, where it used the
  word that the paper excludes, its only use (`paper/design_constants.json`, through `make_tables.py --design`, which
  also rewrites the constants' sha256 in `paper/evidence_ledger_design.md`). Names that the paper used without saying
  what they are: §9 names AIDev v5, with its three references, where the main text first names it, a CC-BY-4.0
  compilation of agent-authored pull requests (Appendix G) whose recorded licences agree with the repositories' MIT or
  Apache-2.0 licences, where it said that these licences agree with "AIDev's field" (the references renumber: AIDev's
  three, [36] to [38] before, are [35] to [37], and Trace Commons, [35] before, is [38]; 42 entries, as before); §9
  names the download records of both S9 samples (the first sample and the extension), where it wrote "S9x"; Appendix C
  says that Harbor is an external framework that runs an agent on a task and grades it with a separate verifier (D20);
  Appendix J and the captions of Tables 51 to 54 (`make_tables.py --common-mode`) spell out IL and RC (the independent
  labeler, the reference checks), say that each gated list source is kept only in the families where it passes the
  reference, as by the reference gate, call the plan's "lead table" the per-family table (Table 3) and say that the
  plan's phase P0 is its own numbering, not a build phase of the natural arm; and §2.1 and Appendix D name the
  controlled-session protocol CS-v1 (D5), where "protocol CS-v1" read as a version of `experiments/protocol.md`. §5
  names its secondary view as §2.4 does, the reference-gated view (the protocol's oracle-gated view), where it
  switched to "oracle-gated view" just after saying that the reference is not an oracle; the tables' captions and §5's
  later paragraphs keep the protocol's name. Sentences that read wrongly: §1 and §3 call the preservation-norm
  sensitivity a sensitivity analysis fixed in the plan of a separate audit of the labels' blind spots, which read as
  the audit that §1 had just named (audit:v1); §3.3's sentence on the blind mappers puts "model agents given no
  verdict or label" in parentheses, so that it parses; §3.1 says that for 2 of the 3 CS-03 violators that C1 rejects
  the failing check of R4 also maps to R3, as Table 24 gives at most one failing C1 check per CS-03 violator, where it
  read as two checks; and §8's item "Violators, not near misses" says that for each CS-01 violator eleven of B2's
  checks and eleven of B1's fail on the correction's keyword, where the verifiers failed the violator's checks. §10
  says that for the later runs the frozen-input check checks only that their files are unchanged since the release and
  that the controlled runs' recorded input hashes, apart from those of analysis code, still hold, where it said that
  the check covers the pilot's run only, which its check (g) (D99) no longer bears out. The clause on analysis code is
  the paper scope's addition to the second agent's text: the script reports 345 of the 357 input hashes of `fresh-v1`
  and `pilot-v0.3.5-regrade` matching, and the other 12 are each run's six files of analysis code, which it reports as
  information under the exemption of its check (a). `tests/test_paper_claims.py` pins §1's new wording, as it pinned
  the old. `paper/README.md` adds an item for these changes to the author's checklist, with its post hoc label; the
  headers of `natural.tex`, `ethics.tex` and `reproducibility.tex` name this entry.
* **What changed in the documents.** The README, where it gives the grade's expected result, and `STATUS.md`, under
  "Not run", say that nothing has been graded in Docker since 2026-12-15 (D87, D89): the sandbox runner and the patch
  filter changed after that (D98 to D106) and were tested offline only, and the workflow's Docker job, which runs only
  when started by hand, has not run (GitHub lists no run of the workflow started by hand). The README dates D101's
  durations of the offline suite to `086dc46` and adds D108's count at `69dc011`, `2474 passed, 12 skipped` in 81 s
  with `-n auto` on 4 CPUs, with 514 more tests; `docs/reproduce.md` gives both commits' counts in one paragraph, and
  two of its other counts at `69dc011`: 24 more tests skip until the base snapshots are built (22 at `086dc46`; 8 of
  them CMA-v2's probe tests), and 16 more in a shallow clone, 15 that read the git history and 1 that needs the
  revision before the natural arm (12 and 1 at `086dc46`); its count without TeX at `086dc46` is dropped. The README
  lists make among the prerequisites, says that without Ubuntu 24.04's TeX Live 2023 `make check` skips its `figures`
  and `pdf` steps, as CI does, and begins its Quick start with the `git clone` line. `docs/reproduce.md` lists Docker
  among the Harbor check's requirements and says "(needs Docker)" where it gives that check, heads the grade,
  pre-flight and evaluate blocks with `# needs Docker`, says after the Harbor paragraph that
  `git checkout -- results/harbor_validation` restores the recorded files, says that a re-derived
  `analysis_sensitivity.json` also differs in the sha256 of `analysis.json` that it records
  (`primary_analysis_sha256`), and gives the exit status of `validate-task` (D111). Step 2 of the blind pool in
  `docs/benchmark.md` says to save the filled outcomes as `/tmp/tc-pool-outcomes.csv`, the file that step 3 scores.
  `STATUS.md` defines F7 as D64's freeze point. `docs/data_card.md` says that the 39 "thanks to" credits of the
  more-itertools changelog in CS-04's transcript (one of them in both of the lines it cites) give 24 distinct names,
  mostly GitHub handles, two of which differ only in a final letter, where it said 40 credits naming about 20
  contributors; the docs scope counted them without printing a name (40 appearances, 39 distinct credits).
  `CHANGELOG.md` and `docs/method.md` give the decision log as D1 to D111.
* **The tests' public hygiene.** `tests/test_scan_tracked_files_rules.py` held the build environment's real
  scratch-directory id, split into string pieces so that the scan would not report it, with the paths of a private
  review round's notes and of a background task's output; its examples now carry the synthetic id 100000000001, and a
  new test fails when an example carries any other id of that form. The commits `74810ed` and `69dc011` keep the
  earlier value, split into pieces, since the history is kept (D93). Comments and docstrings in six test files cited
  ids that only the reviews' private notes define; they now cite D98, D104 or D107, or say the point in words, and the
  rules file's section headings lose their private prefixes. A new guard, `tests/test_private_ids.py`, fails when a
  file that git tracks cites such an id in the forms of the reviews' notes. It leaves out the decision log, the
  internal review and itself, skips binary files, matches none of the natural families' names, D64's freeze points or
  the paper's numbered items, and skips without git or outside a checkout. Its pattern finds 10 ids in the files of
  `69dc011`, all in four of the six test files, and none in the merged tree. It does not match the other ids that
  these files cited: one in the reviews' form that began a docstring with a capital (the pattern is case-sensitive, as
  the second agent gave it), the bare item numbers of `tests/test_bench.py` and the finding numbers of the rules file
  (forms that the paper's items and D64's freeze points share), and eight ids, in nine places, of two capital letters,
  a hyphen and two digits in `tests/test_readme_figures.py`, `tests/test_make_figures.py` and
  `tests/test_citation.py`, since that form is also the form of the families' names. `tests/test_readme_figures.py`
  gains two pins: D108's count in the README and `docs/reproduce.md` (with the 514 more tests, D108's passes less
  D101's), and the date of the last grading in Docker, which must be D87's and D89's while `STATUS.md` gives it.
* **Why.** Each change answers a finding judged real. In the paper (the reader of the paper, and one finding of the
  engineer new to the project): the verdict word applied to model outputs, against the rule that every label is a
  model proposal; the excluded word in Table 8, beside Appendix A's statement that the protocol is not a formal
  preregistration; the names used undefined (AIDev, first met in §9 without its references, S9x, Harbor, IL, RC,
  "gated", "lead table", phase P0, which collides with the natural arm's phases, and CS-v1, whose prefix collides with
  the families' ids); §5's switch of name; the four sentences that read wrongly; and §10's sentence, which understated
  the check. In the documents (the engineer and the numbers): no document that a reader opens gave the suite's count
  at `69dc011`, and the README's durations were undated; the README gave the grade's expected result without saying
  that the grading path had not run in Docker since its code changed; `docs/reproduce.md` did not mark the commands
  that need Docker; the README called `make check` every offline check without listing make or the TeX that two of its
  steps need; the re-derivation sentence left out a difference; step 2 of the blind pool did not say where step 3
  reads the outcomes; F7 was not defined; and the data card undercounted the names that its changelog lines hold. In
  the tests (what must not be public): the scratch-directory id, and the ids that only private notes define.
* **What was left out.** By the verdicts: the abstract's "alone catch" stays, since `paper/sections/abstract.tex` is
  frozen, the same abstract gives the whole-session verifiers' acceptance of no violator, and `paper/README.md`
  already lists the sentence as an author item, with a wording; Table 6's bare §15.6 stays (the same caption writes
  "protocol §15.6"), and so does §1 without a clause on why Table 4 lists a requirement of the first request among the
  CS-01 violators' (Table 4's caption says why); of the finding on CS-v1, the part that would rewrite §1's "protocol
  §15.4" was not made, since it says that it is a section of the protocol, which §2 defines a page later; the
  finding's full rename of the oracle-gated view, in two generator modes and the pins of two test files, was not made,
  its minimum fix was; the source comments that cite the restructure plan stay, since `paper/README.md` already said
  that the plan is not in the repository; the README's sentence on the commit messages that end with a co-author line
  keeps D108's scope; a test docstring that names a temporary root stays, as the repository's policy allows; and the
  repository's settings on GitHub (the default branch, the About panel's description and topics) are the author's
  step, which `RELEASING.md` lists. Table 34's caption, which is frozen, keeps "confirmed". None of the improvements
  that the second agent dropped was made, and Appendix I's row for §10 does not add D99: no fix asked for it, and it
  would change the PDF again. Nothing was graded in Docker: the build machine has no Docker daemon.
* **What did not change.** The abstract (1,897 of 1,900 characters). Every record, label and task record, every number
  macro and every table cell but Table 8's row v0.5; the captions of Tables 51 to 54 changed only through their
  generator, and the common-mode ledger is unchanged. No caveat was removed; every label is a model proposal and no
  human label exists; CS-02's adjudication stays open. The PDF keeps its 88 pages, and every section, the references
  and every appendix start on the same page as in D108's build (Section 10 on page 25, the references on page 26,
  Appendix A on page 30), so the page count that the README and `CHANGELOG.md` give stands. *Post hoc, exploratory
  (not pre-specified).* This label stays on the label rule's selection effect, the reading by behaviour, the split of
  B1 by origin, the violators' margins and the audit CMA-v2.
* **Checks.** The release PDF, rebuilt from the committed `paper/` with the release recipe
  (`SOURCE_DATE_EPOCH=1797984000` and `FORCE_SOURCE_DATE=1`, `latexmk -norc -pdf`; pdfTeX 1.40.25 of TeX Live 2023,
  Biber 2.19): sha256 `ae41ef7d67a9b12489cca2d2115015ec5dfc472e7465183308a435d630ed68bc`, the same as the paper
  scope's two builds in other directories (`RELEASE_PDF_SHA256`; `docs/reproduce.md`); 88 pages; no overfull box and
  16 underfull boxes, the same 16 as in D108's build; no warning of LaTeX, a package or Biber, and no undefined
  reference or citation. The same recipe on the `paper/` of `69dc011` gives the committed PDF that this one replaces,
  so the toolchain is the release's (the paper scope's check). In the PDF's text, "S9x", "lead table" and Table 8's
  excluded word no longer occur, and the verdict word remains only in negations, in "No confirmatory study", in
  Appendix F's "which the acceptance gate requires a human to confirm" and in Table 34's caption.
  `make_tables.py --design` and `--common-mode` regenerate their files byte for byte; `paper/check_numbers.py`: 23
  files, no digit, count word or missing key; `scripts/check_abstract.py`: 1,897 of 1,900 characters;
  `scripts/render_readme_figures.py --check`: the README's figures and captions equal the PDF's; the scan
  (`scripts/scan_tracked_files.py --since 035d227`): 0 findings; `scripts/verify_frozen_inputs.py`: no frozen file
  changed, the decision log append-only; `make lint`: no finding. The offline suite collects 2,530 tests (2,485 at
  `69dc011`: 16 more in this entry's scope, 29 in D111's); `scripts/check_all.py` with `TMPDIR` set to a new directory
  under `/tmp`: 31 steps passed, 0 failed, in 211 s, its test step (`-n auto` on 4 CPUs) ending with
  `2519 passed, 12 skipped in 118.60s (0:01:58)`.

### D111. The command line, the dependencies and the test configuration after the final audit of `69dc011`
Times are UTC, 2026-12-23. The findings of D110's audit on the code and the command line, implemented from `69dc011`
in a separate git worktree by a model agent that took the second agent's corrected fixes, and merged by the build
session with D110.
* **What changed.** `tracecontract analyze` refuses, before it writes anything, a run directory whose `manifest.json`
  git tracks, a committed run such as `results/runs/fresh-v1` or `results/runs/pilot-v0.2-h2` (which commits no
  `analysis.json`), and gives the remedy, to analyse a copy (`cp -r`); git is asked about the resolved path, so a
  symbolic link or a `..` path into a committed run is refused too, and without git, or outside the repository,
  nothing is refused. The refusal of a directory that is not a run gives a copy of `results/runs/fresh-v1` as its
  example, and the help says what `analyze` writes and that a committed run is refused. `validate-task` exits 1 when
  the snapshot, or a verifier's test files or check list, differ from their recorded hashes; a snapshot that is not
  built is still reported as such, with exit 0. `task-card` builds the index `docs/task_cards/README.md` from every
  card in its output directory (the JSON files whose `card` field is the generator's, by their `task_id`), so that one
  task can be carded or checked alone, and it refuses a task directory outside the repository on one line, with
  nothing written. The positional task of 16 commands, the tasks of `evaluate` and `review-packet`, the run directory
  of `analyze`, the verifier ids of `grade`, `audit`, `freeze` and `build-verifier`, the candidate ids of `grade` and
  `materialize`, the new candidates' ids of `add-candidate` and `add-stratum-candidate`, `--repeats` of `grade` and
  `evaluate` (default 1; a new run grades every pair three times, protocol §15.3), `--n-boot` of `analyze`, `bench`
  and `bench-score`, and `natural-index --tasks` have a help, and `analyze` and `validate-task` show theirs on their
  own `-h` page too: 61 of the subcommands' 174 arguments have none, against 94 before. A record that cannot be read
  is refused on one line that names its file where `validate-task` reads the contracts, candidates and verifier specs
  and `audit` the candidates, and `compile-pr-task` refuses an S9 qualifying record that is missing, not JSON or not
  an S9 record on one line that names the file, `--qualifying` and `TC_AIDEV_QUALIFYING`. `pyproject.toml` requires
  `pydantic>=2.10,<3` and `packaging>=22`; `constraints.txt` is unchanged, since its pins (2.14.3 and 26.3) are in the
  new ranges. `CONTRIBUTING.md` says that duckdb reads the AIDev parquet files and that pyarrow writes two test
  modules' fixtures, and `docs/questions_and_exercises.md` gives both floors and a row for packaging.
  `tests/conftest.py` stops the suite before its first test, with one line and exit status 4, when pytest's base
  temporary directory lies where the commands refuse to write (`evaluate.private_location_problem`); the line says to
  run with `TMPDIR=/tmp`, or, when `--basetemp` was given, to give it another directory, and `CONTRIBUTING.md`
  explains it. `docs/your_own_sessions.md` and `docs/reproduce.md` give `validate-task`'s exit status.
* **Why.** Each change answers a finding of the reading of the code and the command line judged real. `analyze`
  pointed at `results/runs/fresh-v1` rewrote its `analysis.json` with the current code hashes and git revision, after
  which the frozen-input check failed, and the refusal of a wrong directory suggested exactly that path.
  `validate-task` printed false on a hash mismatch and exited 0, unlike the command line's other checks. The task-card
  index held only the tasks named on the command line: carding one task left one row, and
  `task-card tasks/CS-01 --check` always failed. 94 of the 174 arguments had no help, among them the task of 16
  commands and `--repeats`, whose default of 1 is not the three runs of a new run. Under pydantic 2.7 to 2.9, which
  the old floor allowed, the bench's JSON Schemas come out differently (a single-value Literal field gains an enum,
  and dict keys lose their property names), so `bench-schemas --check` fails; packaging, which `natural_env` imports
  for `compile-pr-task`'s dependency closure, was declared nowhere and came only with pytest. `task-card` on a task
  outside the repository ended in a traceback. A record that failed to load was named only by its model, not by its
  file, and `compile-pr-task` without `--qualifying` printed the build machine's default path inside an errno message,
  with no hint of the option or the variable. With pytest's temporary directory where the commands refuse to write, 59
  tests in 8 modules failed, each with a refusal and nothing to say why.
* **What was left out.** By the verdicts: the compatibility guards for a tree without `tasks.render_session_events` or
  `tasks.session_from_events` stay, since a test removes those functions on purpose and expects the one-line refusal;
  and CI gets no Python 3.12 leg, since the suite passes on 3.12 today, `docs/reproduce.md` names 3.13 as the tested
  version, and both proposed changes break an existing test. `audit` still loads its contract with `load`, as the fix
  named four other loads. Left for a later entry: `natural-index --qualifying` still ends in a traceback for an S9
  record whose PRs are not objects, which `compile-pr-task` now refuses on one line, and `report`'s hint to run
  `analyze` first, reached only when a committed `analysis.json` fails to load, would now meet the refusal, which
  names the remedy.
* **What did not change.** No record, task card or generated file: the four task cards regenerate byte for byte.
  `scripts/verify_frozen_inputs.py` analyses a copy of each run in a temporary directory, which is not refused. With a
  temporary directory that the commands accept, as in CI and on an ordinary machine, the suite runs as before.
* **Checks.** 29 new test cases: 24 of them, and one changed test (`pip` and packaging among the package's
  dependencies), fail on the code of `69dc011` (with its `cli.py`, `taskcard.py`, `tests/conftest.py`,
  `pyproject.toml` and the three changed documents put back, the five test files give 25 failed and 56 passed), and 5
  are controls that pass before and after (a copy of a committed run is analysed, a clean task exits 0, a PR that the
  S9 record does not hold, an unknown verifier id that lists the task's verifiers, and a temporary directory that the
  commands accept). On the command line: `analyze` on `results/runs/fresh-v1` and on `results/runs/pilot-v0.2-h2`
  exits 1 and leaves the tree clean; the README's quick start on a copy of `fresh-v1` gives its `analysis.md` and
  `report.html` byte for byte; `validate-task` on CS-01 to CS-04 exits 0; `task-card --check` passes for CS-03 alone
  and for all four tasks; and `compile-pr-task` refuses on one line an S9 record without comments, one whose PRs are
  not objects and, without `--qualifying`, an absent default record. The suite and `scripts/check_all.py` are in
  D110's checks.

### D112. The paper's generators, the package and their subprocess calls name the encoding of their text
Times are UTC, 2026-12-23. A model agent implemented this in a separate git worktree from a commit outside the
published history, while other work changed the patch handling and the publication scan, and a second model agent
reviewed it without editing it. The change was moved onto `69dc011` with the review's fixes and merged after D110 and
D111 (the merge's only conflict was the end of this log), and the eight smaller corrections that a review of the fixed
version asked for are applied.
* **What changed.** Every read and write of a text file in `paper/make_tables.py` (113 calls), `paper/make_figures.py`
  (13) and 8 modules of the package (33, D109's 37 less the Docker runner's 4: `analysis.py` 11, `harbor_export.py`
  10, `controlled.py` 5, `natural_env.py` 2, `report.py` 2, and `duplicates.py`, `evaluate.py` and `tasks.py` 1 each),
  which D109 left for a later entry, names UTF-8, with its newline handling unchanged; the pdfTeX log is read with
  each byte that is not UTF-8 replaced, since pdfTeX breaks its lines after a number of bytes, which can split a UTF-8
  sequence. Of the 41 subprocess calls of the package, the scripts and the paper's scripts that decoded their output
  in the locale's encoding at `69dc011`, 30 (17 in 6 modules of the package, 12 in 8 scripts and 1 in
  `paper/make_figures.py`) decode it in a named encoding; the other 11 are left (below). 26 decode UTF-8 and replace
  each byte that is not: their children are git, Docker, pip, pdfTeX, a workspace's scripts and the command line that
  `scripts/verify_frozen_inputs.py` runs, and their output is read for a hash, an id, a count, a status, a version, an
  option of pip or the requirements pip names, shown in a message or kept as a tail in a record, or not read. 3 decode
  strict UTF-8: the upstream test ids of `scripts/b1_upstream_checks.py`, and `pdftotext` and `pdftocairo -v` of
  `scripts/render_readme_figures.py`, compared with the captions or recorded as the tool's version.
  `scripts/b1_upstream_checks.py` reads the collection's output as bytes: output that is not UTF-8 is refused on one
  line, with nothing written, and the stderr of a failed collection is quoted with each byte that is not UTF-8
  replaced. `scripts/check_all.py` decodes its steps' output in the locale's encoding, in which its Python steps write
  and in which it prints the output back. `scripts/make_agent_workspace.py` reads the paths of a workspace's base
  commit (`git ls-files -z`) as bytes and decodes each with `os.fsdecode`, as Python decodes the snapshot's file
  names, so that the check that the base commit holds exactly the snapshot compares the two in any locale. The sweep
  of `tests/test_text_io.py` now reads `src/tracecontract/**/*.py` and `paper/*.py` as well as `cli.py` and
  `scripts/*.py`. Besides `read_text`, `write_text`, and `open`, `Path.open` and `os.fdopen` of a text file, it
  reports the `open` of `gzip`, `bz2` and `lzma` in text mode, `io.TextIOWrapper`, and the `NamedTemporaryFile`,
  `TemporaryFile` and `SpooledTemporaryFile` of `tempfile` in text mode, each when it names no encoding (an encoding
  of None, by keyword or in its position, names none); each subprocess call in text mode (`text` or
  `universal_newlines` true, or `errors` given; `getoutput` and `getstatusoutput`) that names no encoding,
  `encoding=None` counting as none; and every call written as `os.popen`, which takes no encoding (calls are matched
  by the names they are written with: an imported alias is not followed). It leaves alone a subprocess call whose
  `text` flag a name gives and one that passes `**kwargs`, and its self-test holds a probe of each kind of call that
  it reports or leaves alone. It leaves out, each group with its reason in a comment: the hash-locked scripts
  (`mutation_probe.py`, `mutation_audit_analysis.py`, `exploratory_reanalysis.py`), the sandbox harness, and the files
  that the parallel work changes (`scripts/scan_tracked_files.py`, `src/tracecontract/patches.py` and
  `src/tracecontract/sandbox/docker_runner.py`); the hash-locked `scripts/build_training_selection.py` is swept for
  its files, not for its one subprocess call, which reads the ASCII that `json.dumps` writes. 152 reads and writes in
  25 test files name UTF-8, each by an inserted `encoding="utf-8"`, the syntax tree otherwise unchanged: 47 in 5 test
  files that failed under Latin-1 at `69dc011` or read what `make_tables.py` now writes in UTF-8
  (`test_analysis_natural.py` 27, `test_make_tables_pilot_design.py` 7, `test_make_tables_natural_run.py` 6,
  `test_sensitivity_exclusions.py` 6, `test_reconstruction_check.py` 1), 52 in `tests/test_science_posthoc.py` (37)
  and `tests/test_scan_natural.py` (15), and 53 on the 51 lines of 18 other test files where a run of the offline
  suite under Latin-1, which recorded each `read_text`, `write_text` and text-mode `open` of a test file that named no
  encoding, found text that is not ASCII. 2 subprocess calls of `tests/test_docs_claims.py` and
  `tests/test_natural_template.py`, whose children (git, pdftotext) write UTF-8, decode it as UTF-8. `CHANGELOG.md`
  and `docs/method.md` give the decision log as D1 to D112.
* **Why.** Under a Latin-1 locale, `scripts/check_all.py --quick` failed 2 steps at `69dc011` (27 passed, 2 skipped by
  `--quick`). `tables-design` ended in a `ValueError`: `paper/make_tables.py --design` read
  `paper/design_constants.json` as Latin-1, so its quote `audit:v1 (≤3 revisions)` became other text, which does not
  occur in `experiments/protocol.md`. `tree-generated` found 2 generated files changed: `make_tables.py` wrote the
  section sign of its own strings as one Latin-1 byte, not as UTF-8's two, in 1 line of
  `paper/evidence_ledger_fresh.md` and in 7 of `paper/evidence_ledger_natural_run.md`. The other generated files came
  out the same only because they hold ASCII or because a Latin-1 read and a Latin-1 write give back the bytes they
  got. The offline suite gave 19 failed and 30 errors in 7 files: `tests/test_scan_natural.py` (25 errors) wrote CJK
  text in the locale's encoding; `tests/test_analysis_natural.py` (8 failed), `tests/test_science_posthoc.py` (3) and
  `tests/test_sensitivity_exclusions.py` (1) read the analysis's Markdown and HTML or committed documents in it;
  `tests/test_make_tables_pilot_design.py` (3 failed, 5 errors) met the `tables-design` failure;
  `tests/test_reconstruction_check.py` (1) wrote a curly quote in it; and `tests/test_patch_safety.py` (3) is left for
  a later entry (below). `tests/test_make_tables_natural_run.py` reads the natural-run ledger, which `make_tables.py`
  now writes in UTF-8, so its reads name UTF-8 too. The review of this change found that its first version read the
  paths of a workspace's base commit as UTF-8 while Python decodes the snapshot's in the file system encoding, so that
  under Latin-1 a snapshot holding a file name beyond ASCII failed the workspace check, and that a comment there gave
  a wrong reason (at `69dc011` the check read the paths in the locale's encoding, which under Latin-1 is the file
  system encoding, and in a UTF-8 locale a name that is not UTF-8 ended it in a `UnicodeDecodeError`); that
  `scripts/b1_upstream_checks.py` ended in a `UnicodeDecodeError` when the collection's output was not UTF-8; that
  `tests/test_science_posthoc.py` and `tests/test_scan_natural.py` still read and wrote text in the locale's encoding,
  the cause of 3 failures and 25 errors left under Latin-1; that the sweep did not look at compressed files,
  `io.TextIOWrapper`, temporary files or `os.popen`, that its self-test had no probe of `check_call`, `call`,
  `getstatusoutput` or a `text` flag that a name gives, and that the name of its subprocess test said less than the
  test checks; and that this entry measured its numbers on a commit outside the published history, counted helper
  modules as test files and named too few of the children and the uses of the 26 and 3 calls. Each is fixed.
  `check_all.py` keeps the locale's encoding: decoded as UTF-8, each byte beyond ASCII of a Latin-1 step's output
  becomes U+FFFD, which a Latin-1 standard output cannot print, so the report of a failing step would end in a
  `UnicodeEncodeError`. The review of the fixed version found that this entry gave the 30 changed subprocess calls
  without the 41 of which they are part; that it said that every output is the same in a UTF-8 locale, where the
  workspace check and `scripts/b1_upstream_checks.py` ended in a `UnicodeDecodeError` on input that is not UTF-8 and
  now compare it or refuse it on one line; that it said that the 47 test calls were in files that run the changed
  modules, which `tests/test_reconstruction_check.py` does not; that it gave each other fix of the review a test that
  fails on the first version, which holds for its fixes of behaviour only; that 2 subprocess calls of the tests
  decoded the UTF-8 that git and pdftotext write in the locale's encoding, so that under Latin-1 the template test's
  check for an en dash could not fail; that the sweep took a None in an encoding's position for an encoding, and that
  this entry did not say that the sweep matches calls by the names they are written with; that the docstring of the
  workspace check's test put in the past what only the first version did; and that the entry named too few of the uses
  of the 26 calls. Each is corrected.
* **What did not change.** In a UTF-8 locale every generated file and record is byte for byte the same, and so is
  every output for UTF-8 input. No frozen or hash-locked file and no file of the parallel work is edited. The
  hash-locked scripts keep the locale's encoding (`mutation_probe.py` 13 file calls and 2 subprocess calls,
  `exploratory_reanalysis.py` 15 file calls, `mutation_audit_analysis.py` 4, `build_training_selection.py` its 1
  subprocess call), and so does the grading script that `harbor_export.py` writes into an export bundle, which runs
  the harness's runner in text mode: it is a string template, versioned with the exporter, and the sweep, which reads
  the syntax tree, does not see code in a string. In `tests/`, 766 reads and writes still leave the encoding to the
  locale (731 in 68 test files, 4 in 2 helper modules, and 31 in `tests/test_patch_safety.py` and the hash-locked
  `tests/test_mutation_probe.py`), and so do 39 subprocess calls in text mode: the recorded run under Latin-1 found
  none of these reads and writes with text that is not ASCII, and a run that recorded their output found it only in
  the help of `compare_runs.py`, which its child writes in the same encoding; the sweep, which would report them all,
  does not read `tests/`. The patch handling (`src/tracecontract/patches.py`, and
  `src/tracecontract/sandbox/docker_runner.py` with 4 writes and 7 subprocess calls in the locale's encoding), the
  publication scan (`scripts/scan_tracked_files.py`, 1 such subprocess call) and `tests/test_patch_safety.py` are left
  for the entries that change them, which follow this one.
* **Checks.** In a UTF-8 locale (`C.UTF-8`), on a local commit of this tree, `scripts/check_all.py` passes its 31
  steps, `git status` lists no generated file or record, `make lint` passes, and the offline suite gives 2528 passed
  and 12 skipped (2519 passed and 12 skipped after D110 and D111, the 9 more being this entry's new tests; 2474 passed
  and 12 skipped at `69dc011`). Under a Latin-1 locale (`en_US.ISO-8859-1`: Python's preferred encoding is ISO-8859-1,
  UTF-8 mode off), `scripts/check_all.py --quick` passes its 29 steps (2 skipped by `--quick`) with no file changed,
  against 27 passed and 2 failed at `69dc011`; the offline suite (`pytest -m "not docker" -n auto`) gives 3 failed,
  2525 passed and 12 skipped, against 19 failed, 30 errors, 2425 passed and 12 skipped at `69dc011`. The 3 failures
  are in `tests/test_patch_safety.py`: the file system encoding, which follows the locale, writes a file name beyond
  ASCII as Latin-1 bytes, which git quotes as such (`\351` where UTF-8 gives `\303\251`); one test expects the UTF-8
  form, and in the other two the patch filter does not take the name, which is not UTF-8. So the `tests` step of
  `make check` does not pass under Latin-1; `--quick` leaves it out. On the tree of `69dc011`, as on the tree after
  D110 and D111, each new check of the sweep fails: the file checks report 33 calls in the package and 126 in the
  paper's scripts, the subprocess checks 17 in the package, 12 in the scripts and 1 in the paper's scripts, the calls
  changed here; on this tree they pass, D111's changes to `src/tracecontract/cli.py` and
  `src/tracecontract/taskcard.py` included. With the first version's sweep the new self-test fails, as that sweep
  misses the 9 new probes of reads and writes and that of `os.popen`, and with the fixed version's, as that sweep
  misses the 2 probes with a None in an encoding's position. The review's other fixes of behaviour each have a test
  that fails on the first version and passes here: the workspace check's test, with a UTF-8 name and with one that is
  not, fails there in a child process under the installed Latin-1 locale; the 2 new tests of
  `tests/test_b1_upstream_checks.py` end in a `UnicodeDecodeError` there in both locales; and
  `tests/test_science_posthoc.py` and `tests/test_scan_natural.py` give 3 failed and 25 errors there under Latin-1.

### D113. Make check's duplicates step, the generators' paths, the analysis's revision, schema-check, a record check
Times are UTC, 2026-12-23. Model agents audited the committed records of `1ae537c` as a data engineer would, in four
parts (conformance to the schemas, integrity and lineage, the documentation of every field, the determinism of the
derived files), and a second model agent tried to refute each finding: it judged 14 real and 4 not defects. A third
model agent implemented the fixes of the code, from `2251522` in a separate git worktree, and they were merged without
a further review. The findings on the documentation of the records are left open (below).
* **What changed.** `make check`'s `duplicates` step runs `scripts/find_duplicates.py` on the four task directories;
  without a task directory the script prints its usage and returns 2. `paper/make_tables.py` resolves its run
  directories and names them relative to the repository in the evidence ledger, refuses a directory outside the
  repository before it writes anything, and checks the ledger's text for private details before it writes it; its
  fresh-run mode resolves its run and its `--regrade` directory, so that it gives the committed files from `paper/`
  too. `tracecontract analyze` records the revision of the code's checkout (`roots.REPO`) instead of that of the
  repository that holds the run directory. `tracecontract schema-check` validates a stratum manifest
  (`strata/<name>.json`) as a `StratumManifest` of its own task and stratum, and a triage sidecar (`triage.json`) as
  the `TriageProposal` of its own task, instead of skipping them: over the tracked task records it reports 244 OK and
  49 SKIP, against 236 and 57 before. A new test file, `tests/test_record_integrity.py` (17 tests, under a second),
  reads each of the 502 tracked JSON and JSONL files under `data/`, `results/`, `tasks/` and `docs/` (7953 records):
  each is UTF-8 with no byte order mark and no carriage return and parses with no duplicate key, NaN or Infinity, each
  JSONL file has no blank line and ends with a newline; and each kind of record that has a model validates in strict
  mode, each kind matching at least one record: `TaskManifest`, `ProvenanceRecord` (and the 30 screening rows of the
  natural tasks), `Snapshot`, `VerifierSpec`, `Candidate`, `TaskContract`, `StratumManifest`, `TriageProposal` (also
  read with `read_sidecar`), `BenchRecord`, `ScoreReport`, and each line of each `results.jsonl` as a
  `VerificationResult`. `docs/reproduce.md` counts the tests that skip without `pdflatex` as 10 and 8 (it said 9 and
  7).
* **Why.** The `duplicates` step ran the script with `--check` and no task directory, which compared nothing and
  exited 0: the step passed with the duplicate detection disabled. The table generator wrote its command line into the
  evidence ledger as typed, so an absolute path or a trailing slash changed the header of a committed file, and a run
  from `paper/` changed 108 of its lines; from `paper/`, the fresh-run mode failed with `FileNotFoundError`. The
  analysis recorded a null revision for a copy outside a git work tree and the other repository's revision for a copy
  inside one. `schema-check` skipped two kinds of committed record that have a model. The audit checked the records
  with scripts of its own; the new test makes those checks part of the offline suite.
* **What did not change.** No record, task card, generated file or the paper. `roots` is imported inside
  `_input_hashes`, not at the top of `src/tracecontract/analysis.py`: the hash-locked
  `scripts/build_training_selection.py` records the package files that importing the analysis loads, and the frozen
  selection manifest does not list `roots.py`; the selection never calls `analyze`. The bench JSON Schemas
  (`docs/bench/*.schema.json`) are not applied by the new test, since the dev extra does not install `jsonschema`;
  `tracecontract bench-schemas --check` compares them with the models the test applies. The final-newline rule covers
  the JSONL files only, as 14 frozen single-record JSON files end without one. The three `results.jsonl` files of
  `results/analyses/mutation-audit-v2/` hold the mutation probe's own records, which no model describes, and are left
  out of the model check. Two dated sentences are now out of date and stay as written: D88 counts `triage.json` among
  the files without a schema (8 such skips remain), and exercise E3 of `docs/questions_and_exercises.md` says that a
  copy outside a git work tree records a null revision. Left open: the audit's findings on the documentation of the
  records, which are not changed here. The documents say that the prompts are in the repository, but three sets are
  not: those of the S9 and S9x screening judges (no hash is recorded for them), those of the controlled tasks'
  independent labelers (only their sha256 is recorded) and the fresh agents' workflow scripts (their instructions are
  in `data/fresh/fresh-v1/instructions.json`). The fields of `results.jsonl` (with 3 repeats, a line's checks are the
  last repeat's and `wall_s` spans the workspace's preparation and every repeat) and the keys of `analysis.json` and
  of `data/manifests/natural_tasks_index.json` have no table; the S9x screening record names an earlier version of the
  natural tasks' index (sha256 `e5c155cd`, committed in `7f0501f`); `base_commit` in
  `data/fresh/fresh-v1/instructions.json` names each workspace's one-commit repository, not the upstream commit; 41
  entries of the controlled transcripts name a parent entry that the sanitised file does not keep; and the Harbor
  grade script lists `removed_protected` in the order the file system lists it.
* **Checks.** On this tree before this entry was added, `scripts/check_all.py` passed its 31 steps, `make lint` passed
  and the 19 test files of the changed code gave 541 passed; each new test fails against the file it covers at
  `2251522`. With this entry, `make lint` passes, and the changed test files, those of the changed code and every test
  file that reads this log give 742 passed and 1 skipped (no local `tc-env` image).
