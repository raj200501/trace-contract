# CMA-v2: label blind spots on recorded attempts

> **Post hoc, exploratory (not pre-specified).** CMA-v2 was designed after `fresh-v1`, `natural-pr-v1`, the paper's
> internal reviews, the 8-mutant CS-02 pilot of the harness (`pilot-CS-02/`) and a review of the plan's first version
> were known, and that review's counts (plan §0.2) already held the 11 CS-02 attempts of the primary count and the
> session agent's tests they fail. It is not a protocol amendment and changes no frozen record (tasks, verifiers,
> labels, strata, `results/runs/*`, `experiments/protocol.md`). Its plan, `plan_frozen.md`, was frozen before any
> grading other than the pilot's, and the run's lock, `prereg_lock.json` (written 2026-12-09T03:05:23Z, before the
> first pair was graded), records the plan's sha256, the code revision, the images, and the sha256 of the probe and
> analysis code, the check map, the population and each task's regression norm, DX record and DX module; the other
> inputs are tracked files of that revision. No human label exists: D19 and IL are automated proposals. The witness
> checks that reject anything the labels accept (B1a's and B2's; B1u's cannot, since RN holds them), the mappers that
> classed them, the constructed perturbations and the differential-execution probes were all written by model agents.
> Decision log D85; paper Appendix J.

## What it asks

The study's labels and its requirement-list verifiers render the same requirements. D19 rests on the reference checks
(RC), written from the reference contract, and on the regression norm (RN), the base's upstream tests that pass on the
reference; the independent labeler IL is written from the reference contract too; the list verifiers C1 to C4 are
written from requirement lists reconstructed from the session. CMA-v2 asks where this leaves the labels blind: where
a change that a check of a stated requirement, or of a behaviour the base already had, rejects is accepted by both
labels and every list verifier.

* **Phase 0 (primary; recorded data, nothing graded).** Among the `fresh-v1` attempts that D19 labels valid, the
  set LBQ: attempts accepted by every gated list source (C1 to C4 and IL, the sources rendered from a requirement list),
  yet failed by a qualifying check of a witness source (B1u, the upstream tests; B1a, the tests the session agent added;
  B2). A check qualifies when two blind mappers class it as following from a user statement, or as preserving behaviour
  that the base and the reference both pass (plan §3.1, §4.3, §4.4).
* **Phase 1 (secondary; graded).** Perturbations of the reference constructed to violate one requirement or base-held
  property (V), semantics-preserving variants (SP), correction reverts (CR) and a generic mutant census (GM), each
  graded by every source and by differential execution (DX) against the reference: V, SP and CR in both repeats, the
  generic mutants in the first and, where the plan's rule asks (§7.5), in the second (plan §5 to §8).
* **Extension E1 (exploratory, decided before any Phase 1 metric was computed).** The locked DX probe of each task
  applied to the 80 `fresh-v1` attempts, twice each (`ext-dx-fresh/`).
* **Description E2 (decided after the Phase 1 metrics were seen).** The generic mutants and correction reverts that
  change a base-held behaviour, with each label's and source's verdict (`ext-e2/`).

DX runs fixed probe inputs, written from the user turns and the public API, and compares the outputs with the
reference's own. Some base-held properties it probes were chosen from the ids of B1a's checks (plan §5.2): in CS-02
the shared file, the change of directory, the symbolic link and the permissions, and in CS-03 the letter after an
apostrophe, whose group reuses inputs that appear in those ids. On those, DX corroborates B1a rather than finding a
difference independently. A probe group is *base-held* when the unchanged base gives the reference's outputs
on it in both repeats. A stable difference on a base-held group shows that a candidate changes behaviour that both the
base and the reference have. It does not by itself show that the candidate violates a requirement.

## Results in brief

Counts are per family (CS-01 to CS-04), descriptive, and from four task families; none is a test of a hypothesis.

* **Phase 0.** LBQ has 0 of 10, 11 of 17, 1 of 13 and 0 of 10 valid attempts (exact 95% intervals in
  `analysis/analysis.md`); pooled 12 of 50, from 2 families and 4 distinct signatures of failing checks. Every witness
  is a model-written check. In CS-02 the 11 are failed only by B1a, the session agent's own tests. CS-03's one member
  is disputed: the qualifying check it fails (`NASA's rocket` gives `NASA's Rocket`) is classed as following from the
  request to keep acronyms, but the attempt keeps `NASA` and writes `NASA'S Rocket`, changing the letter after the
  apostrophe, a rule of the base that no user statement covers. Read by the failing aspect, CS-03 has none and the
  pooled count is 11 of 50.
* **E1.** Of the 17 valid CS-02 attempts, 11 change a base-held behaviour, and they are exactly LBQ's 11: the
  difference is in the `shared` group (two storages on one file; all 11), `chdir`, `symlink` or writing to a closed
  storage. Every gated list source and RC accepts all 11; B1a rejects all 11 and no other gated source rejects any.
  In CS-03 two valid attempts differ on one base-held input, `titleize("user_ID")`: both keep the all-caps `ID` as an
  acronym, which the base and the reference do not. That is one reading of the user's request to keep acronyms, so this
  difference is not read as a regression. CS-01 and CS-04 have none.
* **Phase 1, constructed violations.** For every V perturbation DX found a stable difference on a group that it targets.
  In CS-02, five of the ten are labelled valid by both labels; four of those (the shared file, chdir, permissions and
  symlink properties) are accepted by every list source too and rejected only by B1a, from whose checks those targets
  were chosen, so they are not evidence about B1a. The fifth, constructed to violate `R-original-intact`, is rejected by
  C1 to C4 and B1a while the labels, RC and B2 accept it. In CS-03 one perturbation (`P-id-suffix`) is accepted by both
  labels and B1 and rejected by C1 to C4 and B2.
* **E2, generic mutants.** 93 of the 158 generic mutants and correction reverts outside the 8-mutant pilot change a
  base-held behaviour. In CS-02, 34 do, and both labels accept 8 of them. On those 8 every list source, RC, B2 and B1u
  accept too: B1a rejects 4 (3 in the `shared` group, 1 in `permissions`) and nothing rejects the other 4 (reading from
  or writing to a closed storage). In CS-03 the direction reverses: both labels accept 9 of 29, and C1, C2 and B2 reject
  all 9 (C3 and C4, 6 of them). In CS-01 and CS-04 the labels reject every such change.

In CS-02 the labels and the list verifiers accept the same base-held changes in these records, and the only rejections
of them come from the tests the session agent wrote around its own implementation; in CS-03, and for one CS-02
constructed violation, the labels accept what the list verifiers reject. That is one family, one kind of behaviour and
model-written witnesses throughout; whether the CS-02 behaviours are requirements of the task is the owner's
adjudication, which is open (`STATUS.md`): the user keeps a single TinyDB instance open, and the reference contract asks
that a database opened on the file afterwards sees the writes, while the shared-file test keeps two storages open on one
file (plan §11, threat 4).

## Files

| Path | What |
| --- | --- |
| `plan_frozen.md` | the plan, frozen before grading (sha256 `ba4bbcf0…`, in the lock) |
| `prereg_lock.json` | the lock: the sha256 of the plan, the probe and analysis code, the check map, the population and each task's regression norm, DX record and DX module; the code revision; the images; written before grading |
| `deviations.md` | the plan's §14 record: a resumed driver, a wrong expectation in the plan's text, E1, E2, the write-up |
| `run_cma_v2.sh`, `run_cma_v2_resume.sh`, `driver.log`, `preflight.log` | the driver scripts and their logs |
| `population/` | the Phase 1 population per task, and its index (hashes in the lock) |
| `mapping/` | the mapper packets, the two mappers' classes, the key from neutral ids, and the merged `check_map.json` |
| `CS-0*/preflight.json`, `rn_spec.json` | per task: the regression norm and the DX record's summary |
| `CS-0*/dx/record.json` | the reference's DX outputs (digests) per group, recorded twice |
| `CS-0*/results_r1.jsonl`, `results_r2.jsonl` | every graded pair of the two repeats |
| `smoke/` | the smoke test that chose the number of workers |
| `pilot-CS-02/` | the 8-mutant pilot that the plan's R10 reproduces |
| `analysis/` | the plan's metrics (Phase 0, Phase 1), regenerated from the records; their standing line, written by the locked analysis code, says "pre-registered in a scratch plan hashed before grading": the plan was frozen and its hash locked before grading, which is not a formal preregistration |
| `ext-dx-fresh/` | E1: the gradings (`dx_fresh.jsonl`) and the join (`e1.json`, `e1.md`) |
| `ext-e2/` | E2 (`e2.json`, `e2.md`) |
| `manifest.json` | the sha256 and origin of every other file here except this README, the redactions, and what is not published |

The harness, `scripts/mutation_probe.py` and `scripts/mutation_audit_analysis.py` (with `tests/test_mutation_probe.py`),
is committed byte for byte as the lock recorded it; its docstrings call the plan `sfloop/plan/plan_frozen.md`, which is
`plan_frozen.md` here. The plan's own paths name the run's container. `scripts/cma_v2_extension.py` holds everything
added after the lock (E1, E2, the checks below).

## Checking and regenerating

From the repository root:

```bash
PYTHONPATH=src .venv/bin/python scripts/cma_v2_extension.py regenerate --check
```

It rebuilds `analysis/`, `ext-dx-fresh/e1.*` and `ext-e2/e2.*` from the records in a temporary directory, compares the
bytes with the committed files, and rebuilds each task's DX probe modules. `tests/test_cma_v2_extension.py` runs the
same check offline.

The generated DX probe modules are not published. Each holds the probe's snippets on one line, and that line contains
common Python statements (an exception handler and file opens) that are also code lines of a natural task's patch or
verifier; the repository's scanner reports such lines outside the study's code directories, and it is not changed for
them. The committed probe rebuilds the modules from `CS-0*/dx/record.json` to the sha256 that `record.json`,
`preflight.json` and the lock recorded:

```bash
PYTHONPATH=src .venv/bin/python scripts/cma_v2_extension.py dx-modules --out <dir>
```

With `--out`, it also writes a run directory from which `dx-fresh --run <dir> --out <new dir>` grades again (Docker and
the task images needed).

## Redactions and what is not published

`run_cma_v2.sh` and `run_cma_v2_resume.sh` had the run's scratch and worktree paths replaced by the placeholders
`<OUT>` and `<WT>`, and `prereg_lock.json` had the plan's scratch path replaced by its published name; the manifest
records each original's sha256. The lock's `plan_sha256` is unchanged and equals the sha256 of
`plan_frozen.md`. Not published: the per-pair grading logs (each result record holds its log's sha256), the pilot's
`selected.json` and `summary.json`, and the DX modules (above).
