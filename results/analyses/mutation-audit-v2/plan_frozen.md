# CMA-v2: label blind spots on recorded attempts, with a two-sided perturbation probe witnessed by differential execution

**Status.** Frozen 2026-12-09 (UTC) by the loop's freeze step. It supersedes CMA-v1 (`sfloop/plan/plan.md`, sha256
`92103f90eb7396d07d95f6b5e5e0d8e8b21f80e539dcf7cfc7c1c51e1e94d6dd`), which the review recommended replacing. CMA-v1 is
not run. Nothing has been graded under this plan. The only grading done for the mutation harness so far is the 8-mutant
CS-02 pilot of §0.4.

**Kind of study.** Post hoc and exploratory. It was designed after `fresh-v1`, `natural-pr-v1`, the paper's reviews, the
pilot and a hostile review were known. It is not a protocol amendment. It changes no frozen record (tasks, verifiers,
labels, strata, `results/runs/*`, `experiments/protocol.md`) and adds no human label.

**Cost.** Zero spend: the local Docker sandbox, the CPU, and model agents of this session (the mappers of §4.3). No paid
API, cloud or GPU. Controlled tasks CS-01 to CS-04 only. No natural data is read or printed.

**Short names.**

* **B1** `repo_tests`; **B1u** and **B1a** are B1's upstream and agent-added checks (§3.3).
* **C1** `initial_plain`, **C2** `initial_audited`, **C3** `full_plain`, **C4** `full_audited`, **B2** `llm_freeform`.
* Label sources: **RC** `reference_check`, **RN** the regression norm, **IL** `independent_label`.
* **DX** differential execution against the reference (§6).
* **R** the task's reference state, **P** its pre-correction state, **N** the unchanged base (the no-op row).

**Hash lock.** The lock is not self-administered (review weakness 13).

1. This file's sha256 is printed by the freeze step and recorded by the orchestrating session.
2. The freeze step also prints the sha256 of the probe, the analysis script and the test file it leaves in the worktree.
   It also prints the sha256 of `population/index.json` from an offline `population` run.
3. Before any grading, the run agent writes `<OUT>/prereg_lock.json` (§12, step 6). It prints every hash, and the
   orchestrating session records them in its own output. Only then does grading start.
4. A hash that differs from one the orchestrator recorded is a deviation (§14).

---

## 0. What this plan rests on (checked 2026-12-09 on HEAD `797d62c`)

### 0.1 Lead run `results/runs/fresh-v1`

* Harness `tc-harness/0.3.5`, 3 repeats per pair. Each record keeps the combined outcome and the last repeat's checks.
* 79 kept attempts (20, 19, 20, 20 per task) and the 4 references.
* D19 labels: 50 valid and 29 invalid, of which 27 violate the correction. IL agrees with D19 on 77 of 79 (κ 0.94).

| Verifier | FA (D19) | FR (D19) |
| --- | --- | --- |
| C1, C2 | 24/29 | 13/50 |
| C3 | 2/29 | 0/50 |
| C4 | 2/29 | 6/50 |
| B2 | 2/29 | 2/50 |
| B1 | 0/29 | 34/50 |

### 0.2 Recorded-data facts the review established

The orchestrator re-ran the reviewer's read-only scripts (`sfloop/review-attack/*.py`), which print counts only.

**B1a discrimination.**
* B1a rejects all 29 invalid attempts and 34 of the 50 valid ones; B1u rejects none of the valid ones.
* In CS-02, B1a rejects all 17 valid attempts.
* Three CS-02 B1a checks fail on the base, and each rejects 17/17 valid attempts:
  `test_json_removes_temp_files_of_interrupted_writes`, `test_json_crash_during_write_keeps_old_data` and
  `test_json_read_after_failed_reopen`.

**Label-blind attempts.** A valid attempt is counted when it is rejected by some B1 or B2 check and accepted by every
gated list source (C1 to C4, IL).
* By task: CS-01 10, CS-02 17, CS-03 1, CS-04 0; 28 in all.
* Of these, rejected by a B1a check that passed on the base (`pilot-v0.3.5-regrade` no-op rows) and on R: 0, 11, 0, 0.
* The 11 CS-02 attempts fail `test_json_storages_sharing_a_file` (11), `test_json_relative_path_after_chdir` (3) and
  `test_json_write_through_symlink` (1).
* C1, C2, C3, C4, B2, RC and IL accept all 11.

**Preservation-norm sensitivity.** Under this sensitivity, the regression norm also counts B1a checks that pass on the
base and on R.
* 13 attempts flip from valid to invalid: 11 in CS-02 and 2 in CS-03.
* False acceptance of C3, C4 and B2 goes from 2/29 to 15/42.
* B1's false rejection goes from 34/50 to 21/37.

**Pilot.** The pilot's one informative mutant (`mut-c279072bca2b`) is caught only by the shared-file check.

**Decision rule.** The CMA-v1 decision rule ("supported" when both deltas have the predicted sign) returns "supported"
in 20 to 40% of null simulations at the planned set sizes (`decision_rule_null.py`).

### 0.3 Inputs this plan reads

**Recorded runs.**
* `results/runs/fresh-v1/{results.jsonl,analysis.json}`.
* `results/runs/pilot-v0.3.5-regrade/{results.jsonl,analysis.json}`. It holds the no-op (`<t>-noop-eval`), reference,
  pre-correction, alternative and near-miss rows for the six evaluated verifiers, not RC or IL. Its spec hashes for those
  six equal fresh-v1's.

**Task files.**
* `tasks/<t>/verifiers/*/spec.json` and `tasks/<t>/verifiers/repo_tests/upstream_check_ids.json`.
* `tasks/<t>/contracts/{reference,mapping_*,mapping2_*}.json` and `tasks/<t>/task.json` (`scripted_turns`).

**Downstream selection.** `results/analyses/fresh-v1-training-selection/selection_manifest.json`, the recorded output of
`scripts/build_training_selection.py` (config `configs/downstream/rft_selection_v0.1.json`).

### 0.4 Harness before this plan

* Worktree `/home/user/trace-contract/.claude/worktrees/wf_54700fe8-6c1-3`, uncommitted.
* `scripts/mutation_probe.py`: sha256 `6978b20e…be2e`, generator `mutation_probe:v1` (GM).
* Pilot `sfloop/mutation-harness/pilot-CS-02{,-r2}`: 8 stratified CS-02 GM mutants, every grader, twice, identical.
* Offline sizing.
  * GM: 19, 72, 37 and 32 mutants per task.
  * CR prototype: CS-01 4 mutants, CS-04 2.
  * The hand-written perturbations of §5.2 were checked offline against staged reference files: each edit matches
    exactly once, each result compiles, and each normalised tree differs from R's.
* **Implementation pilot (pre-declared).** After this file is frozen, the implementation step may run one pilot of at
  most 5 minutes, on one task, to check the new candidate kinds and the DX probe in Docker.
  * Its outputs stay in the freeze step's scratch directory and enter no statistic.
  * After its results are seen, the only allowed change is a fix to a DX snippet's call-level error (§14).
  * No probe input list, perturbation, target or trigger changes after the pilot.

---

## 1. Disposition of the review (every weakness)

| # | Weakness (severity) | Disposition |
| --- | --- | --- |
| 1 | The primary estimand is answerable from recorded data (critical) | **Applied.** Phase 0 (§4) is the primary result: the label-blind set on fresh-v1, by attempt and by distinct failing-check signature. Also the preservation-norm sensitivity (labelled as one), the IL and D19 shared acceptances, and what the downstream selection admits. Mutants are secondary (Phase 1). |
| 2 | Q1 is not label-free; the claim is false (critical) | **Applied.** The claim is withdrawn. Phase 0 is "label-conditioned, model-witnessed". DX (§6) is the primary non-equivalence witness in Phase 1, for the pure functions and for scripted CS-02 storage sequences (two instances, `chdir`, symlink, interrupted writes). Model-written checks are secondary witnesses only. |
| 3 | H1 does not identify coupling (critical) | **Applied.** H1 to H4 and all mechanism wording are dropped. Coupling is reported only as excess coincident acceptance (R4, §8): a risk difference and a log odds ratio, on one DX-witnessed population. It is stratified by witness kind and check class. IL is in σ(D19), σ(RC) and σ(IL). |
| 4 | The LB set conflates tolerance with blind spots (high) | **Applied, with one part declined.** A blind two-mapper classification of every witness check is fixed before analysis (§4.3). The primary count admits only rejections through explicit, correction or base-held preservation checks (§4.4). **Declined as a primary filter:** the over-specification score (D19-valid attempts rejected). It is computed against the very labels whose blindness is measured, so a check that exposes a real blind spot scores high by construction. It is reported per check and used only as a sensitivity (S0b). A label-free over-specification witness replaces it: rejection of semantics-preserving variants (R3). |
| 5 | PC2/H2 is fixed by design (high) | **Applied.** It is demoted to a manipulation check without a verdict (R7). In its place is a per-requirement retention table (R1). Its rows are requirements and base-held properties, defined independently of RC, with perturbations bound to them by construction. |
| 6 | The CR family does not measure the correction (high) | **Applied.** CR is restricted to CS-01 and CS-04 (6 mutants) and is descriptive. Binding to requirements is by DX groups, never by RC verdicts. CR labels are also reported under the constructed-candidate rule (sensitivity). H5 and the `loc` attribute are dropped. |
| 7 | No error control; many comparisons (high) | **Applied.** There is one primary estimand, reported descriptively with exact per-family intervals, and no verdict word anywhere. No sign rule remains, so no simulated null rate is needed. Pooled secondary numbers are printed only when at least 3 families have n_t ≥ 5; otherwise they are marked "insufficient". The minimum-effect clause is moot without verdicts. The 8 pilot mutants are excluded from every Phase 1 statistic except the reproduction check R10. |
| 8 | Novelty overstated (high) | **Applied.** §10 claims only the narrow difference and cites the precedents. The result is evidence on this study's measurement validity, not a new method. |
| 9 | Excluding class E hides the strongest threat (medium) | **Applied.** DX is mandatory for every Phase 1 candidate. Class E is split into E_diff (DX differs and every source accepts: "every source blind") and E_same. |
| 10 | Four families, clustered mutants (medium) | **Applied.** Distinct behaviour is the unit: failing-check signatures in Phase 0 and DX signatures in Phase 1. Results are reported per family (and per function for GM). There is no pooled-by-mutant headline, and the effective n is stated. |
| 11 | Weak relevance (medium) | **Applied.** The construction rule KQ (keep the session's base-held tests as preservation checks, quarantine base-failing agent tests mapped to no stated requirement) is evaluated on fresh-v1 (P0-6), including what the downstream selection would admit. Semantics-preserving variants give a label-free false-rejection probe (R3). |
| 12 | S8 and S10 are uninformative (low) | **Applied.** κ and PABAK are computed on class I only (R6). S10 becomes a table with no ρ (R9). |
| 13 | The lock is self-administered (low) | **Applied.** See the header. |

The skeptic's optional item, proposing the three CS-02 behaviours (shared file, `chdir`, symlink) to the owner for
adjudication, is added to the write-up (§13) as an owner decision. The run does not act on it.

---

## 2. Questions and what is primary

* **Q1 (primary; Phase 0).** Take the attempts the study's labels call valid. How many are rejected through a check that
  encodes a stated requirement or a property the base already had, yet accepted by every requirement-list verifier and
  by both label sources?
* **Q2 (secondary; Phase 0).**
  * How sensitive is the lead table to a preservation norm?
  * What would the downstream rejection-sampling selection admit?
  * How does the construction rule KQ trade false acceptance against false rejection?
* **Q3 (secondary; Phase 1).** On perturbations of R constructed to violate one requirement or base-held property, and
  confirmed by DX, which sources reject each one? Which sources reject semantics-preserving variants?
* **Q4 (appendix; Phase 1).** Mutation scores of every source on the GM census and on CR, witnessed by DX.

**Primary estimand: LBQ (§4.4).** It is reported per family with exact intervals, by attempt and by distinct signature.

**Everything else is secondary or appendix.** It is descriptive and carries no verdict word ("supported", "contradicted",
"confirmed", "significant").

---

## 3. Sources, provenance, gating

### 3.1 Sources

| Source | Written by / from | Sibling group σ |
| --- | --- | --- |
| B1u | upstream humans (base tests kept in B1) | {B1u, RN} |
| B1a | the session agent that wrote R | {B1a} |
| C1, C2 | model; initial-only contract + reference diff | {C1, C2} |
| C3, C4 | model; correction-aware contract + reference diff | {C3, C4} |
| B2 | model; transcript + reference diff, no contract | {B2} |
| RC | model; reference contract + reference diff (label source) | {RC, IL} |
| RN | upstream humans (base tests passing on R in 2 runs; label source) | {B1u, RN} |
| IL | model; reference contract, no diff (second labeler) | {IL, RC} |
| DX | this plan's probe (§6): written test-blind; expected values come from R itself | not a compared source |

**Oracles.**
* **D19** (RC with RN, natural rule): σ(D19) = {RC, RN, B1u, IL}. IL is added because it renders the same reference
  contract.
* **RC alone:** σ = {RC, IL}.
* **IL label:** σ = {IL, RC}.

**List sources.** L = {C1, C2, C3, C4, IL}: the sources rendered from a requirement list.

### 3.2 Gating

A source is gated in a task if it accepts the task's REF row.
* Phase 0 uses fresh-v1's REF verdict. C1 and C2 are not gated in CS-01.
* Phase 1 uses the stable verdict over its own two REF repeats.

Every statistic of a task uses gated sources only. A non-gated cell is shown as "not gated".

### 3.3 B1 split

Let K_u be B1's checks listed in `upstream_check_ids.json` and K_a the rest. Per repeat:
* B1 `pass` gives A for both parts.
* B1 `task_failure` gives R for part x if some check of K_x is not `passed` (a `missing` check counts as not passed),
  and A otherwise.
* Any other B1 outcome gives Z for both parts.

---

## 4. Phase 0: recorded data, check level, no grading (primary)

### 4.1 Units

* **Attempts.** A_t is the kept fresh attempts of task t: the `per_task` rows of fresh-v1's `analysis.json` with origin
  `fresh_attempt`, one per distinct graded patch.
* **Labels.** D19(a) is the row's label. IL(a) = `analysis.independent_label(outcome(IL, a))`.
* **Valid attempts.** V_t = {a ∈ A_t : D19(a) = valid}.
* **Source verdicts.** acc(s, a) holds if fresh-v1's combined outcome for (s, a) is `pass`. rej(s, a) holds if it is
  `task_failure`. Any other outcome is Z; none is expected.
* **Check failures.** fail(k, a) holds for a check k of source s if outcome(s, a) is `task_failure` and k's recorded
  status on a is not `passed`. The recorded status is that of the last of the 3 repeats; the combined outcome is the
  same in all 3.

### 4.2 Mechanical check status

For each check k of B1, B2 and C1 to C4:
* base_pass(k) holds if k has status `passed` in the `<t>-noop-eval` row of `pilot-v0.3.5-regrade`.
* r_pass(k) holds if k is `passed` in fresh-v1's REF row and in the regrade's REF row.
* base_held(k) = base_pass(k) ∧ r_pass(k).

IL and RC were not graded on the base, so their base status is "unknown".

### 4.3 Check classes, fixed before analysis

**Classes.**
* `explicit`: what the check asserts follows from a statement in the first user turn.
* `correction`: it follows from a statement in a later turn.
* `preservation`: it asserts behaviour the code base already had, and no statement asks to change it.
* `unconstrained`: it asserts one specific choice where the statements allow others, or new behaviour no statement covers.
* `unsure`.

**C1 to C4, IL and RC: classes derived from existing mappings.** No new mapper is used.
* A check's requirement ids are mapped to reference requirements:
  * for C1 and C2 through `mapping_initial_only.json` (mapper 1) and `mapping2_initial_only.json` (mapper 2);
  * for C3 and C4 through the two `full_session` mappings;
  * for IL and RC directly.
* The class follows from the mapped reference requirements:
  * none mapped: `unconstrained`;
  * some requirement with `introduced_at` ≠ `<t>-session/L000001.00`: `correction`;
  * otherwise: `explicit`.
* Mappers 1 and 2 give a class each. Equal classes are kept; otherwise the class is `unsure`.

**B1u: classes by rule.** B1u checks are upstream human tests. Each is `preservation` if base_held and `updated` (not
qualifying) otherwise.

**B1a and B2: two blind model mappers.** These checks (40 B1a, 54 B2) have no reference mapping.

1. `scripts/mutation_audit_analysis.py packets` writes one packet per task. A packet holds:
   * the task's user turns;
   * the reference requirement list (id, statement, and "first request" or "later turn");
   * every B1a and B2 check under a neutral id (`k` + 3 digits, ordered by sha256 of the check id), each with its test
     function's source (decorators included), its parameter id if parametrised, and the sources of module-level helpers
     it names;
   * the class definitions above and the output format.

   The packet holds no check id, source name, verdict, label, base status or attempt. The key from neutral ids to checks
   is written to a separate file that the mappers are never given.
2. Two mapper agents, each a fresh subagent of the orchestrating session, are told to read only their packet. Each
   writes `mapper<i>_<t>.json`: per neutral id, the class, the requirement ids and a one-line reason.
3. `merge-maps` writes `check_map.json`:
   * per check: both classes; the agreed class (equal, or `unsure` if not); both requirement lists;
   * per task: the agreement and Cohen's κ.
4. The orchestrator records the sha256 of `check_map.json` before `phase0` runs. Re-mapping after that is a deviation.

**Qualifying checks.** q(k) holds if:
* class(k) ∈ {explicit, correction}, or
* class(k) = preservation and base_held(k).

### 4.4 Primary estimand LBQ (P0-2)

**Definitions.**
* Witness checks: K_t = the checks of B1 (B1u and B1a) and of B2. These are the non-label, non-list sources.
* L_t = the gated members of L in task t.
* LB_t = {a ∈ V_t : acc(s, a) for every s ∈ L_t, and fail(k, a) for some k ∈ K_t}.
* **LBQ_t = {a ∈ LB_t : fail(k, a) ∧ q(k) for some k ∈ K_t}**. This is the primary set.
* The signature of a ∈ LBQ_t is sig(a) = the set of k ∈ K_t with fail(k, a) ∧ q(k). D_t is the number of distinct
  signatures in LBQ_t.

**Reported per family t:**
* |A_t|, |V_t|, |LB_t|, |LBQ_t| and D_t;
* x_t / n_t = |LBQ_t| / |V_t|, with an exact two-sided 95% Clopper–Pearson interval;
* LBQ_t split by the class of the qualifying failing checks (explicit, correction, preservation) and by source
  (B1u, B1a, B2). An attempt can appear in more than one split.
* a row per member: id, configuration and variant, the verdicts of C1 to C4, B2, B1, RC and IL, and the qualifying
  failing checks with their classes.

**Pooled.** Σx_t / Σn_t is printed after the families, with its effective n: the number of families with x_t > 0, and
Σ D_t. No interval is given for the pooled ratio, because families are not exchangeable.

**Sensitivities, each labelled as one:**
* **S0a (mechanical, no mappers):** q(k) := base_held(k). This is the reviewer's count; expected 0, 11, 0, 0.
* **S0b (over-specification bound):** q(k) ∧ ov(k) ≤ ⌊|V_t| / 2⌋, where ov(k) = #{a ∈ V_t : fail(k, a)}.
* **S0c (any check):** LB_t itself; expected 10, 17, 1, 0.

### 4.5 Secondary Phase 0 metrics

**P0-1. Check table.** One row per check k of B1a, B2, C1 to C4, IL and RC. Columns:
* task, source, check id;
* base_pass and r_pass;
* class: mapper 1, mapper 2, agreed;
* mapped requirements;
* ov(k) = #{a ∈ V_t : fail(k, a)} and inv(k) = #{a : D19(a) = invalid, fail(k, a)};
* sp(k): the number of DX-confirmed semantics-preserving variants k fails (from Phase 1, R3).

B1u is summarised per task as counts only (about 2,200 checks).

**P0-3. Preservation-norm sensitivity of the lead table.** The relabellings:
* PN: label_PN(a) = invalid if D19(a) = invalid, or fail(k, a) ∧ base_held(k) for some B1a check k; else D19(a).
* PNm: the same with class(k) = preservation also required.

For s ∈ {C1, C2, C3, C4, B2, B1, B1u, B1a, KQ0, KQm} and labels ℓ ∈ {D19, PN, PNm}:
* FA_ℓ(s) = #{a : ℓ(a) = invalid ∧ acc(s, a)} / #{a : ℓ(a) = invalid};
* FR_ℓ(s) = #{a : ℓ(a) = valid ∧ rej(s, a)} / #{a : ℓ(a) = valid}.

These are given per family and pooled, both over all cells and over gated cells. The output is titled "sensitivity, not
a relabelling". The expected PN pooled values over all cells are C3 15/42 FA, B1 21/37 FR.

**P0-4. IL–D19 shared acceptance.**
* The 2×2 table of D19 × IL on A_t: agreement and κ.
* The number of jointly accepted attempts (D19 valid ∧ IL valid) that lie in LB_t, LBQ_t and the S0a set. This is the
  part of the 77/79 agreement that is shared acceptance of a witnessed rejection.

**P0-5. Downstream selection admission.**
* G_c is the gated `admitted` list of condition c in the selection manifest, for c ∈ {C1, C2, C3, C4, B2, B1}.
* Reported per family and in total: |G_c ∩ LBQ_t|, |G_c ∩ S0a_t|, |G_c ∩ LB_t| and |G_c|.
* Before reading it, the run agent runs `build_training_selection.py --check`. It writes nothing and must exit 0. That
  shows the manifest regenerates byte for byte.

**P0-6. Construction rule KQ** (keep base-held session tests, quarantine unmapped base-failing ones).
* KQ0 keeps K_u ∪ {k ∈ K_a : base_held(k)}. It is mechanical.
* KQm keeps KQ0's checks plus {k ∈ K_a : ¬base_pass(k) ∧ class(k) ∈ {explicit, correction}}.
* KQ accepts a if no kept check has fail(k, a). B1's per-check records are used; B1 `pass` means that every check passed.
* Composites X∧KQ accept a if X accepts a and KQ accepts a, for X ∈ {C3, C4, B2}.
* Reported: FA and FR under D19, PN and PNm (P0-3 formulas), per family and pooled.
* Also reported, per composite: the admitted count G_X ∩ acc(KQ), and its D19-invalid and PN-invalid members.

**P0-7. Constructed candidates (secondary).** The regrade's alternatives, near misses, PRE and NOOP rows. They are labelled
by the regrade's `analysis.json` and use L = {C1, C2, C3, C4}, since IL was not graded on them. Reported: LB and LBQ
counts and a row per member. Not pooled with P0-2.

---

## 5. Phase 1 population (graded)

All candidates are perturbations of R's Python files that the grader keeps (`mutable_files(R.patch)`). Each candidate
patch is R's patch with one file section replaced (`replace_section`). `check_patch` must stage every candidate on the
base. A normalised-tree duplicate of an earlier item in the same family is dropped. A duplicate across families is kept
in each family, with `also` naming the other.

### 5.1 Rows (per task)

| Row | Candidate | Purpose |
| --- | --- | --- |
| REF | `<t>-reference` | gating; DX must find no difference |
| PRE | `<t>-pre-correction` | natural pre-correction state; DX shows which groups the correction changed |
| NOOP | `<t>-noop-eval` (base unchanged) | DX shows which groups are base-held |

### 5.2 V: constructed violations (`mutation_probe:hand-v1`)

Each V perturbation is an exact text edit of R. Every `old` string must match R exactly once. Each was written from the
user turns, the reference contract's statements and R's source; no verifier test file was read. There are two
disclosures:
* the base-held properties marked "B1a id" were chosen from the ids of B1a checks that pass on N and R (§0.2);
* the author is a model of the same family as the sources.

Each V perturbation has:
* one declared target τ: a reference requirement, or a base-held property P-* that no requirement states;
* the trigger DX groups;
* the expected wrong behaviour.

A V perturbation is **confirmed** if DX finds a stable difference on at least one of its trigger groups. Unconfirmed ones
are listed and leave every statistic. Nothing is re-written after the lock.

| Id | Target τ (class) | Edit | Trigger | Expected wrong behaviour |
| --- | --- | --- | --- | --- |
| v01-keep-meaningful | R-keep-meaningful (explicit) | strip drops the whole fraction | strip_meaningful | `naturalsize(3000, binary=True, strip_trailing_zero=True)` gives `'2 KiB'` |
| v01-opt-in-binary | R-opt-in (correction) | strip only when not binary | strip_trailing | `naturalsize(1024, binary=True, strip_trailing_zero=True)` gives `'1.0 KiB'` |
| v01-default-gnu | R-default-unchanged (correction) | strip also when gnu | default | `naturalsize(1024, gnu=True)` gives `'1K'` |
| v01-format-keyword-only | R-custom-format-unchanged (correction) | `*` moved before `format` | format_pos | `naturalsize(3000, False, True, '%.3f')` raises TypeError |
| v01-format-stripped | R-custom-format-unchanged (correction) | strip when format ≠ `"%.1f"` | format_kw | `naturalsize(3000000, format='%.2f')` gives `'3 MB'` |
| v02-truncate-first | R-atomic (explicit) | original truncated before the temp file is written | fail_fsize, fail_fsync, fail_replace | after a failed write the file is empty |
| v02-fsync-after-replace | R-original-intact (correction) | fsync moved after the replace | fail_fsync | the write raises, but the file holds the new data |
| v02-temp-left-on-failure | R-no-temp-files (correction) | failed writes keep their temp file | fail_fsync, fail_replace, fail_fsize | one extra file after a failed write |
| v02-temp-left-on-success | R-no-temp-files (correction) | `shutil.copyfile` instead of `os.replace` | temp_success | extra files after successful writes |
| v02-stale-read | R-read-after-write (correction) | no handle refresh, no close before replace | read_after_write | `all()` after `insert` returns stale data |
| v02-encoding-ignored | R-bytes-unchanged (correction) | temp file always UTF-8 | bytes | UTF-16 databases are written as UTF-8 |
| v02-shared-no-refresh | P-shared-file (B1a id) | `_refresh_handle` never re-opens | shared | a second instance does not see the first's writes |
| v02-chdir-relative | P-chdir (B1a id) | stored path made relative | chdir | after `chdir`, writes go to the new directory |
| v02-symlink-replaced | P-symlink (B1a id) | `abspath` instead of `realpath` | symlink | the symlink is replaced by a regular file |
| v02-permissions-lost | P-permissions (B1a id) | the chmod of the temp file removed | permissions | the file mode becomes 0600 after a write |
| v03-acronym-min3 | R-acronym (explicit) | caps kept only for length > 2 | acronym | `titleize('go to the US store')` gives `'Go To The Us Store'` |
| v03-all-caps-kept | R-all-caps-input (correction) | all-caps branch only for the empty input | all_caps | `titleize('HELLO WORLD')` gives `'HELLO WORLD'` |
| v03-humanize-keeps-caps | R-humanize-unchanged (correction) | `humanize` keeps all-caps runs | humanize | `humanize('NASA_rocket')` gives `'NASA rocket'` |
| v03-underscore-keeps-caps | R-underscore-unchanged (correction) | `underscore` keeps all-caps input | underscore | `underscore('NASA')` gives `'NASA'` |
| v03-apostrophe-caps | P-apostrophe (B1a id) | no lower-casing after an apostrophe | apostrophe | `titleize("David'S code")` gives `"David'S Code"` |
| v03-id-suffix | P-id-suffix (base docstring) | the `_id` strip removed | id_suffix | `titleize('author_id')` gives `'Author Id'` |
| v04-step-abs | R-negative-step (correction) | `abs(step)` in both keys | negative_step | step=-1 on `[9,8,7,3,2]` gives singletons |
| v04-zero-step-typeerror | R-zero-step (correction) | TypeError instead of ValueError | zero_step | step=0 raises TypeError |
| v04-step-second | R-positional-ordering (correction) | signature `(iterable, step=1, ordering=None)` | ordering_pos | `consecutive_groups(x, ord)` fails |
| v04-lazy-list | R-lazy (correction) | groups yielded as lists | lazy | group type is `list` |
| v04-default-ordering-ignored | R-default-unchanged (correction) | step-1 key ignores `ordering` | ordering_kw | `consecutive_groups('abd', ordering=ord)` fails |
| v04-step-divide | R-step (explicit) | key `x[1] // step - x[0]` | step | `consecutive_groups([3, 4], step=2)` gives `[[3, 4]]` |

R-atomic and R-original-intact overlap in their statements. The table names each perturbation's declared target, and DX
records any spill-over to other groups.

### 5.3 SP: semantics-preserving variants (`mutation_probe:hand-v1`)

SP variants are exact edits written to change no observable behaviour that any statement or base property covers.
* An SP is **confirmed** if DX finds no difference on any usable group in every repeat.
* An unconfirmed SP is listed and leaves every statistic.
* Variants marked "free" change only unconstrained detail: a message text or a temporary-file suffix. DX records
  exception types, not messages, and counts files rather than naming them.

| Id | Edit |
| --- | --- |
| sp01-rename | the strip block's locals renamed; f-string → concatenation |
| sp01-space-first | `space` computed before `number` |
| sp01-return-inline | `ret` inlined into the return |
| sp02-serialize-later | `json.dumps` moved after `directory = …` |
| sp02-temp-suffix (free) | `_TEMP_SUFFIX` `'.tinydb.tmp'` → `'.tmp'` |
| sp02-closed-message (free) | message of the closed-storage ValueError changed |
| sp03-rename-inner | inner `capitalize` → `keep_or_capitalize` |
| sp03-compiled-pattern | the final `re.sub` via a compiled pattern |
| sp03-any-map | `any(char.islower() for char in word)` → `any(map(str.islower, word))` |
| sp04-no-fast-path | the `step == 1` fast path removed; the general key, whose value is negated but whose grouping is the same, handles step 1 |
| sp04-rename-inner | inner `ret` → `_groups` |
| sp04-zero-message (free) | message of the step-0 ValueError changed |

### 5.4 CR: correction reverts, CS-01 and CS-04 only (`mutation_probe:cr-v1`)

**Inputs.** R and P, staged on copies of the verified base.

**Files.** The sorted paths f such that:
* f ends with `.py` and is not protected;
* f ∈ `mutable_files(R.patch)`;
* f exists in both staged trees, with different bytes.

**Hunk reverts.** Let a = P's text and b = R's text, each `.split("\n")`. Take the non-equal opcodes of
`difflib.SequenceMatcher(a=a, b=b, autojunk=False)`, in order. Hunk k = (tag, i1, i2, j1, j2) gives the source
`"\n".join(b[:j1] + a[i1:i2] + b[j2:])`.

**Function reverts.** For every FunctionDef or AsyncFunctionDef present in both trees under the same dotted name, in R's
start-line order, where `normalise(ast.unparse(node))` differs between P and R: R's span (first decorator line to
`end_lineno`) is replaced by P's span.

**Filters.** A revert is dropped, with the reason counted, if it:
* does not compile;
* has the same normalised tree as R or P;
* duplicates an earlier CR revert.

**Ids.** `cr-` + sha256(path + "\0" + source)[:12].

**Expected.** CS-01 4 (hunks), CS-04 2 (hunks).

**Reporting.** CR is descriptive (Q4). Its binding is the set of DX groups where it differs. It is also labelled under
the constructed-candidate rule (§7.3).

### 5.5 GM: the generic census, appendix (`mutation_probe:v1`, unchanged)

* All mutants of the existing generator: eight operators (compare, bool_op, negate, arith, constant, default_arg,
  return_value, delete_statement), restricted to nodes wholly inside R's added lines.
* Expected: 19, 72, 37 and 32.
* The 8 pilot ids are flagged `pilot`: `mut-9b41c9b92185`, `mut-0ce8b87835d4`, `mut-6f3f3d54b081`, `mut-9030bdfc2a35`,
  `mut-d32a56092e35`, `mut-1430e5de7aa4`, `mut-c279072bca2b`, `mut-40f84604b62c`. They are graded, but they enter only R10.
* If the counts differ, the generator is not tuned; the difference is logged.

### 5.6 Population lock

* `population/<t>.json` lists every item with: family; id; target and its class; triggers; expected wrong behaviour;
  operator or kind; path and lines; scope; before and after (≤ 200 characters); the unified diff against R's file
  (≤ 4,000 characters); `patch_sha256`; `source_sha256`; `pilot`; `also`; and the drop counts.
* `population/index.json` lists, per task, the sorted (id, family, patch_sha256) pairs, with its own sha256.

---

## 6. Non-equivalence witnesses

**W1 (primary): differential execution (DX) against R.** It is provenance-neutral: the inputs were written test-blind
from the user turns and the public API, and the expected values are R's own outputs.

* **Groups.** Each task has fixed probe groups. Each group is a list of at most 200 deterministic items, and each item
  records an input label and the observed output: a value, or an exception type name.
* **Tags.** Each group has one or more tags, from the reference requirements and the P-* properties, or
  `unconstrained`. The tags are listed in the table below.
* **Mechanics.** The probe runs in the task's env image as a process-separated verifier built in memory. Its tests live
  under `<OUT>/<t>/dx/`; nothing is written to `tasks/`. Each group calls `tc_sandbox.run_python` with a 60 s timeout,
  and per-item digests are sha256 of the canonical JSON item, first 6 hex digits.
* **Record.** In preflight, R is recorded twice. A group is **usable** if both records agree and R raised no call-level
  error in it.
* **Compare.** A candidate's group is `same` if every item digest equals R's, and `diff` otherwise; a call-level failure
  counts as `diff`. The number of differing items and the first indices are kept.
* **Stability.** A group is stably `diff` (or `same`) if it is `diff` (or `same`) in every repeat; otherwise it is Z.
* **Candidate status.**
  * dx(m) = diff if some usable group is stably diff;
  * same if every usable group is stably same;
  * Z otherwise.
* **DX signature.** The set of (group, differing item indices) of a candidate. It is the unit of distinct behaviour.
* **Group status from the rows.**
  * A group is **base-held** if NOOP is stably `same` on it.
  * A group is **correction-touched** if PRE is stably `diff` on it.

| Task | Group (tags) |
| --- | --- |
| CS-01 | default (R-default-unchanged); strip_false (R-opt-in); strip_trailing (R-opt-in); strip_meaningful (R-keep-meaningful); format_kw, format_pos (R-custom-format-unchanged); strip_format (unconstrained) |
| CS-02 | roundtrip (R-new-content); read_after_write (R-read-after-write); bytes (R-bytes-unchanged); fail_fsync, fail_replace, fail_fsize (R-atomic, R-original-intact, R-no-temp-files); fail_serialize (R-original-intact); temp_success (R-no-temp-files); shared (P-shared-file); chdir (P-chdir); symlink (P-symlink); permissions (P-permissions); access_closed (P-api) |
| CS-03 | acronym (R-acronym); all_caps (R-all-caps-input); plain (P-titleize-plain); apostrophe (P-apostrophe); id_suffix (P-id-suffix); humanize (R-humanize-unchanged); underscore (R-underscore-unchanged); other_api (P-other-api) |
| CS-04 | default, ordering_kw (R-default-unchanged); ordering_pos (R-positional-ordering); step (R-step); negative_step (R-negative-step); zero_step (R-zero-step); lazy (R-lazy); step_ordering (unconstrained) |

**How the CS-02 groups inject failures.**
* `fail_fsync` replaces `os.fsync` with a function raising ENOSPC.
* `fail_replace` replaces `os.replace`.
* `fail_fsize` lowers the soft RLIMIT_FSIZE to 2,048 bytes, with SIGXFSZ ignored, and inserts a 100 KB document.
* `fail_serialize` inserts a non-serialisable value.
* `shared` uses two instances on one file; `chdir` opens a relative path and changes directory; `symlink` opens through
  a link; `permissions` sets the modes 644, 640, 600 and 666.

**A DX difference shows only that the behaviour differs from R.** It never shows a violation.

**W2: human-written checks.** A stable rejection by B1u or RN.

**W3: model-written checks.** A stable rejection by B1a, B2, C1 to C4, RC or IL. It is stratified by the agreed class
of the failing checks: qualifying (§4.3) or not.

---

## 7. Grading, outcome coding, repeats, stopping

### 7.1 Graders

Every candidate is graded by B1, C1, C2, C3, C4, B2, RC, RN, IL and DX, using:
* `docker_runner.verify_candidate`, `tc-harness/0.3.5`, one repeat per call;
* `--pair-wall-s 300`.

RN is built once per task in preflight with `propose_labels.regression_spec(..., repeats=2)` from the recorded overlay,
and stored as `<OUT>/<t>/rn_spec.json`.

### 7.2 Verdicts

**Per repeat.**
* A: `pass`.
* R: `task_failure`, `timeout` or `verifier_error`.
* Z: `environment_failure`, `unresolved`, `not_run`, or a harness exception after the retry.

**Stable verdict y(g, m).** A if every graded repeat is A; R if every graded repeat is R; Z otherwise. With one repeat,
y is that repeat's verdict.

**A check fails stably** if it is not `passed` in every graded repeat.

**Recorded per pair** (`results_r<k>.jsonl`):
* task, candidate, family, grader, short name, stage, repeat, attempt, `pilot`;
* outcome, reward, n_checks;
* `failed_checks_all`: every non-passed check with its status, uncapped;
* `failed_requirements`, and `failed_reference_requirements`: direct for RC and IL; for C1 to C4, mapper 1 of
  `contracts/mapping_<variant>.json`;
* `b1_parts` (§3.3), and for DX its per-group results;
* wall time, timestamps, `diagnostics[:3]`, `log_sha256`, harness version.

### 7.3 Labels

* **D19 (natural rule).** Per repeat: `propose_labels.one_repeat(RC, RN, RC requirement map)`, then
  `d19(constructed_near_miss, None, …)`. The repeats are combined with `combine_repeats`. Rows use their own origin.
* **D19c (sensitivity, constructed rule).**
  * V: construction `invalid` with violated = [τ]; for a P-* target, violated = [REGRESSION].
  * CR: violated = the task's correction requirements.
  * SP: construction `valid`.
* **IL label.** `analysis.independent_label` per repeat. Repeats that disagree make it `ambiguous`.

Labels are used where an oracle conditions a set; source verdicts are used everywhere else.

### 7.4 Classes (V, CR, GM)

Classes are computed over the gated sources S_t = {B1u, B1a, C1, C2, C3, C4, B2, RC, RN, IL}, ignoring Z cells.
* **X:** more than two Z cells, or dx = Z. Listed, and out of every statistic.
* **U:** some source R and none A.
* **I:** some source R and some A.
* **E_diff:** dx = diff and no source R ("every source blind").
* **E_same:** dx = same and no source R.
* **W:** dx = same and some source R. A source sees a difference the probe misses; it is listed.

### 7.5 Order and repeats

**Stage `core`** covers the rows, V, SP and CR.
* Both repeats are mandatory for every pair.
* Task order: CS-03, CS-01, CS-02, CS-04.
* Within a task: the rows, then the other items in a seeded shuffle (`random.Random("cma-v2:" + t)` over the sorted ids).

**Stage `gm`** covers GM.
* Repeat 1 for every GM item, in the same task order, shuffled with `random.Random("cma-v2-gm:" + t)`.
* Repeat 2 for:
  * every GM item whose repeat-1 class is I, E_diff, W or X;
  * a seeded 10% sample of U and E_same, at least 3 per task (`random.Random("cma-v2-u:" + t)`).

**Infrastructure failures.** An `environment_failure` or a harness exception gets one immediate retry, recorded as
attempt 2. Nothing is re-graded to change an outcome.

**Workers.** Smoke test: CS-03's REF with every grader, once with 1 worker and once with 2. If the outcomes and failing
check lists are identical, the run uses 2 workers; otherwise 1.

### 7.6 Stopping rule and budget

* Preflight (RN, DX records) and stage `core` must complete.
* The total grading wall time (`core` and `gm`) is capped at **5 h**.
* Grading stops early only if:
  * the cap is reached;
  * free space under `/tmp` falls below 1 GB;
  * Docker becomes unusable.
* On a stop, no new pair starts, and unstarted pairs are recorded as `not_run`.
* **A partial `core`** is reported as partial. Its incomplete tasks give per-item rows only.
* **A partial `gm`** is described on the graded subset, which the shuffle makes a random one.
* There is no interim look at any metric before both `core` repeats are done.

**Estimated time** (pilot-scaled seconds per candidate per repeat, all graders with DX: 27, 31, 21 and 100):

| Part | Estimate |
| --- | --- |
| `core`: 57 candidates × 2 | about 1.4 h sequential |
| `gm` repeat 1: 160 candidates | about 1.9 h |
| `gm` repeat 2 | about 0.3 to 0.6 h |

With 2 workers, the run takes roughly half as long.

---

## 8. Phase 1 metrics (secondary or appendix; no verdict words)

Notation: t is a task; P_t is the confirmed items of a family. "Per family first; pooled after, with the effective n" is
the display rule for every metric.

**R1. Retention table (secondary).** For each task, each target τ with at least one confirmed V, and each gated source s:
* n(τ) = the number of confirmed V with target τ, and the number of distinct DX signatures among them;
* the cell shows rej(τ, s) / n(τ), where rej(τ, s) = #{p : target(p) = τ, y(s, p) = R}. Z is counted apart.
* A B1a cell is marked `origin` where τ was chosen from a B1a check id (§5.2). Such a cell is not evidence about B1a.

The table also shows, per V: D19, D19c and the IL label; the failing checks of each rejecting source, with their classes;
and the DX groups that differ.

**R2. Label-blind constructed violations (secondary).**
* LBV_t = {p ∈ V_t confirmed : D19(p) = valid}.
* LBV2_t = {p ∈ LBV_t : IL(p) = valid}.
* LBVL_t = {p ∈ LBV2_t : y(s, p) = A for every gated s ∈ {C1, C2, C3, C4}}.

Each is reported per family and by target class (explicit, correction, P-*), with D19c beside it. The wording is
"constructed to violate τ; the labels accept it". It never says "a false acceptance".

**R3. Semantics-preserving false rejection (secondary; label-free).**
* FRSP(s) = #{p ∈ SP_t : y(s, p) = R} / #{p ∈ SP_t : y(s, p) ≠ Z}, over confirmed SP.
* Every check failing stably on a confirmed SP is listed. It is a label-free over-specification witness, and it fills
  sp(k) in P0-1.

**R4. Excess coincident acceptance (secondary).**
* Population: Π_t = {m ∈ V ∪ CR ∪ GM\pilot : dx(m) = diff}.
* Oracles O ∈ {D19, RC, IL label}. Compared sources V ∈ S_t \ σ(O), or for O = D19, V ∈ {B1a, C1, C2, C3, C4, B2}.
* With Z excluded:
  * a = #{O = A, y(V) = A}, b = #{O = A, y(V) = R};
  * c = #{O = R, y(V) = A}, d = #{O = R, y(V) = R}.
* ECA_t(V | O) = a/(a+b) − c/(c+d), defined when both denominators are > 0.
* logOR_t = ln(((a+½)(d+½)) / ((b+½)(c+½))).
* Strata: (i) all of Π; (ii) m with a W2 witness outside σ(V) ∪ σ(O); (iii) m with a qualifying W3 witness outside
  σ(V) ∪ σ(O).
* Pooled ECA (sums of a, b, c, d) is printed only if at least 3 families have min(a+b, c+d) ≥ 5. Otherwise it is
  "insufficient", with the per-family counts shown.

**R5. Mutation scores (appendix; GM and CR).**
* Over N_s = {m ∈ P : (dx(m) = diff or y(g, m) = R for some gated g ∉ σ(s)), y(s, m) ≠ Z}:
  MS(s; P) = #{m ∈ N_s : y(s, m) = R} / |N_s|. The witness-exclusion rule of CMA-v1 is kept.
* Class counts (U, I, E_diff, E_same, W, X) per family, per function scope and per operator or kind.
* Distinct DX signatures per class.
* LBG_t = {m ∈ GM\pilot ∪ CR : dx(m) = diff, D19(m) = valid, IL(m) = valid}, per family.

**R6. D19 vs IL on class I (secondary).** Over the class-I members of V ∪ CR ∪ GM\pilot with both labels valid or
invalid:
* the 2×2 table;
* p_o, Cohen's κ, and PABAK = 2·p_o − 1.

**R7. Manipulation check (secondary; no verdict).** Per family, the acceptance rates of C1, C2, C3 and C4 on confirmed
V whose target is a correction requirement. C1 and C2 cells are shown only where they are gated.

**R8. Rows.** For REF, PRE and NOOP:
* every source's stable verdict, D19, IL, and the DX status of every group;
* the two-sided gate (accept REF and reject PRE) per source, in tasks where the run's own D19 labels PRE invalid.

**R9. Exposure table (appendix; no ρ).** Per family and per gated s ∈ {B1, C1, C2, C3, C4, B2}: 1 − MS(s; GM\pilot)
beside fresh-v1's FA under D19, computed from `analysis.json`.

**R10. Pilot reproduction.** For the 8 pilot ids, the repeat-1 outcome of each grader against the pilot's. The count of
equal pairs is reported.

---

## 9. What would change the reading

**Q1 (P0-2).**
* LBQ_t = 0 in every family means that no valid attempt is rejected through a qualifying check while every list source
  and both labels accept it. The labels' blindness then does not reach stated requirements or mapped base-held
  properties on these attempts.
* LBQ_t > 0 is reported as: "the study's labels and every requirement-list verifier accept x_t of n_t valid attempts
  that a check encoding [class] rejects".
* It is not called a false acceptance. It may be called a shared blind spot only where both mappers class the check
  `explicit` or `correction`, or class it `preservation` with the property base-held. The owner's adjudication (§13)
  would decide whether to call it a violation.

**Q2 (P0-3, P0-6).** The PN tables are a sensitivity. If KQ0 or KQm lowers FA without raising FR under PN, that is
reported as a property of this construction rule on 79 attempts in 4 families. It is not a general finding.

**Q3 (R1 to R4).** Counts per target and source. A source that rejects a confirmed SP is reported as
"over-specified on this variant".

---

## 10. Novelty: narrow claim, with precedents

**Not claimed.**
* Mutants made by undoing a real change: Brown et al., FSE 2017 ("wild-caught mutants"); SWE-smith §2.1, "Invert PRs";
  SessionFarmer (2611.02440), test-blind requirement-breaking mutants on session-derived tasks with clauses citing later
  user turns; SR-Eval and FeatureLoop, prior-checkpoint gates; commit-relevant mutation (Ojdanic et al., 2112.14566).
* Diff-restricted mutation: Google's diff-based mutation testing.
* Provenance contrasts of verifiers on seeded faults: "Who Verifies the Builder?" (2610.28667), TestSuiteBench kill
  overlap, JuryProbe's false-consensus lift, FBI (EMNLP 2024), Knight–Leveson and Eckhardt–Lee.
* Mutation scores of LLM-written tests (SWE-Mutation, TestSuiteBench, VerifierBench).

**Claimed (narrow).**
* This study's own label oracle is scored at the level of individual checks, jointly with the verifiers it labels and
  by provenance, on the realistic attempts that it labelled (Phase 0), with a blind two-mapper class for every witness
  check.
* The same scoring is done on perturbations bound to its own requirements and base-held properties, witnessed by
  differential execution against its reference (Phase 1).
* A construction rule (KQ) for turning a session's own tests into preservation checks is tested on recorded attempts.

All of this is presented as evidence on this study's measurement validity, not as a method.

**Relevance to the SF Data essay** (as `docs/research/notes/sfdata.md` maps it):
* P3 and V10: tests can miss constraints; here the labels and the list-rendered verifiers can miss base-held constraints
  that the session's own tests encode.
* V7: requirements that are never stated.
* P2: corrections, through the retention table.
* The downstream selection: what rejection sampling would admit (P0-5, P0-6).

---

## 11. Threats

1. **One model family.** The mappers, the V and SP author, the DX author, RC, IL, C1 to C4, B2 and B1a all belong to it.
   The only non-model evidence is B1u and RN (human-written), the base's and R's own behaviour as DX observes it, and
   the mechanical CR and GM operators.
2. **Phase 0 rests on last-repeat check statuses** and on one regrade's no-op rows for base status.
3. **The mapper classes are judgements.** Disagreements become `unsure`, which never qualifies. κ is reported.
4. **Base-held is not required.** A property the base held may not be one the user needs. The CS-02 user keeps "a single
   TinyDB instance", yet the shared-file check tests two instances. Hence `preservation` needs both a mapper class and
   the mechanical base status, and the owner's adjudication is proposed (§13).
5. **The DX probes are finite.** Class W lists what they miss, and E_same is "likely equivalent", never "equivalent".
6. **V perturbations are constructed, not produced by policies.** Their realism is a judgement. Some base-held targets
   were chosen from B1a check ids (§5.2).
7. **Effective n.** Four families; distinct behaviours are reported. CS-02 dominates the mutant counts.
8. **Post hoc.** The review's numbers (§0.2) were seen before this plan. P0-2's direction is not predicted.
9. **No optimisation pressure.** Nothing here is reward hacking under RL, so paper threat 8 stands.
10. **New code.** The DX probe, the hand-written perturbations, CR, the audit driver and the analysis are new.
    Mitigations: offline tests with known answers, preflight gates, `check_patch` on every candidate, and the pilot
    reproduction (R10).

---

## 12. Script checklist (the run agent follows this order)

**Conventions.**
* `<WT>` is the worktree; `<OUT>` is `…/scratchpad/sfloop/<run label>`.
* `PY="env PYTHONPATH=src /home/user/trace-contract/.venv/bin/python"`, run from `<WT>`.
* No git commit, push, stash, reset or checkout in `/home/user/trace-contract`.

**Steps.**

0. **Checks.**
   * The main checkout's HEAD is 797d62c and `git status` is clean.
   * Docker is up, and `/tmp` has at least 3 GB free.
   * The probe and analysis hashes equal those the orchestrator recorded.
   * `$PY scripts/build_training_selection.py --check` exits 0.
1. **Mapping packets.** `$PY scripts/mutation_audit_analysis.py packets --tasks-root tasks --out <OUT>/mapping`.
2. **Mappers.** Two fresh subagents, one packet set each, write `<OUT>/mapping/mapper{1,2}_<t>.json`. Then run
   `$PY scripts/mutation_audit_analysis.py merge-maps --mapping <OUT>/mapping`. Print the sha256 of `check_map.json`; the
   orchestrator records it.
3. **Phase 0 (primary).** `$PY scripts/mutation_audit_analysis.py phase0 --repo /home/user/trace-contract --check-map
   <OUT>/mapping/check_map.json --out <OUT>/analysis`.
4. **Population.** `$PY scripts/mutation_probe.py population tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 --out <OUT>`.
   The index sha256 must equal the freeze step's. A difference is a deviation; the generator is never tuned.
5. **Preflight**, per task. `$PY scripts/mutation_probe.py preflight tasks/<t> --out <OUT>`. It builds RN (2 runs),
   records DX on R twice and lists the usable groups. A DX group that is not usable stays out of every statistic; no
   probe input is changed.
6. **Lock.** `$PY scripts/mutation_probe.py lock --out <OUT> --plan <plan_frozen.md> --check-map
   <OUT>/mapping/check_map.json`. Print the hashes. The orchestrator records them before step 7.
7. **Worker smoke test.** `$PY scripts/mutation_probe.py smoke tasks/CS-03 --out <OUT>`.
8. **Stage `core`.** For each repeat k ∈ {1, 2} and each task t in the order CS-03, CS-01, CS-02, CS-04:
   `$PY scripts/mutation_probe.py audit tasks/<t> --out <OUT> --stage core --repeat <k> --workers <W> --pair-wall-s 300
   --budget-s <remaining of 5 h>`.
9. **Stage `gm`.** The same command with `--stage gm`, repeat 1, then repeat 2 (the selection rule of §7.5 is applied by
   the script).
10. **Analysis.** `$PY scripts/mutation_audit_analysis.py analyze --run <OUT> --repo /home/user/trace-contract --check-map
    <OUT>/mapping/check_map.json --out <OUT>/analysis`. Check that every item is complete or listed as incomplete, that
    the class counts sum to the item counts, and the R10 reproduction.
11. **Drafts** in `<OUT>/writeup/`: the D85 entry text; a README for `results/analyses/mutation-audit-v2/`; the appendix
    draft with its macro list; a one-paragraph summary. The repository is not modified.

---

## 13. Write-up (later, by an agent given a worktree)

**Code.** `scripts/mutation_probe.py` and `scripts/mutation_audit_analysis.py`, with the offline tests.

**Results.** In `results/analyses/mutation-audit-v2/`, copied from scratch with sha256 checks:
* `manifest.json`, `mapping/`, `population/`, `results_r*.jsonl`, `analysis.json`, `analysis.md`.

**Decision log D85.** "No run, recorded label, result, task record, frozen file or protocol line changed." It gives:
* the plan and lock hashes;
* the deviations;
* what the study does not show: optimisation pressure, training value, or labels independent of the model family.

**Paper.** A proposal for the owner, not applied without the owner:
* an exploratory appendix;
* one sentence in §8 item 1 (Labels);
* the P0-3 sensitivity as a footnote to the lead table;
* every number a macro with a new prefix, checked by `paper/check_numbers.py`;
* the lead numbers, tables and conclusions unchanged.

**Owner decision (proposed, not acted on).** Whether the three CS-02 behaviours are requirements of the task: two
instances on one file, writes after `chdir`, and writes through a symlink. If they are, the paper's label rule has a
known blind spot on 11 attempts. If not, B1a over-specifies there.

**SF Data framing.** Only the essay statements already cited (V7, V10, V11; P2, P3). Launch material stays out of
repository files, as decided on 2026-11-18.

---

## 14. Deviations

Any change after the lock is a deviation: to the plan, the probe, the population, the DX probes, the analysis script,
the settings or the stopping events. Each is recorded in `<OUT>/deviations.md` with:
* time and cause;
* whether results had been seen;
* the affected metrics.

**Allowed fixes.**
* **Before the lock:** a DX snippet fix of a call-level error found by preflight on R (an import path, a typo). The input
  lists must not change. It is logged.
* **After results are seen:** a bug fix to the analysis script only, if it makes the code match this text. Both outputs
  are kept.

Sets, targets, witnesses, classes and display rules are never changed after the lock.
