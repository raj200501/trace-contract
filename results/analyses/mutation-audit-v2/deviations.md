# CMA-v2 deviations and extensions (plan §14)

Times are UTC. Plan sha256 `ba4bbcf0dca9b44832005f31aed4fd6b4543f1ed73a9e37dc699c9789b2c54f8`; lock
`prereg_lock.json` written 2026-12-09T03:05:23Z.

## Dev-1. The grading driver was stopped by a container restart and resumed

* **When and why.** The session's container restarted while `run_cma_v2.sh` was grading stage `gm`, repeat 1, CS-02. The
  last record was written at 04:15:34Z; the driver had started at 03:05:26Z, so 4,208 s of the 18,000 s budget were
  spent. The restart stopped every process, including the Docker daemon.
* **Recovery.** The daemon would not start until a stale `containerd.pid` file was moved aside (kept in the scratch
  directory). All 16 images were present afterwards. No result file was edited.
* **Resume.** `run_cma_v2_resume.sh`, started 21:21Z, re-entered every stage in the frozen order with the remaining
  13,792 s. It reuses the smoke decision (2 workers) instead of re-running the smoke test. The audit is resumable by
  design (§12): a pair with a final record is not graded again, and a pair that was in flight at the stop had no record,
  so it was graded afresh. The completed core passes were re-entered as a check and graded nothing.
* **Results seen before the resume.** Only the agreement of the two core repeats (0 verdict differences in 570 pairs),
  which §7.6 allows once both core repeats are done. No Phase 1 metric had been computed.
* **Affected metrics.** None by construction. Pair timestamps of the GM stage span the interruption.
* **End.** The resumed driver ended at 22:34:26Z, 4,364 s after the resume, so 8,572 s of the 18,000 s budget were used
  in all. Every stage of both repeats finished with no pair left ungraded (`not_run` 0 in every audit summary).

## Dev-2. The plan's stated expectation for S0c is wrong (text only)

The independent recomputation of Phase 0 found that §0.2's count of label-blind attempts (10, 17, 1, 0; "28 in all")
used a witness rule that also counts the non-gated C1 and C2 of CS-01. Under §4.4's own definition the value is 8, 17,
1, 0 (26 in all), which `analysis.md` reports. No code or result changes.

## Ext-1. Differential execution on the fresh-v1 attempts (exploratory extension)

* **Decided** 2026-12-09 at about 21:40Z, after the Phase 0 results, the independent audit of Phase 0 (whose finding 11
  is that every Phase 0 witness is a model-written check) and the core repeat agreement were seen, and before any
  Phase 1 metric was computed.
* **What.** The locked DX compare module of each task (loaded through `load_preflight`, which checks its hash) grades
  the 80 registered fresh-v1 attempts, twice each, with nothing else graded. Script `scripts/cma_v2_extension.py`
  (commands `dx-fresh` and `e1`; written before any extension grading, with a draft of the same code first); output
  `ext-dx-fresh/` beside this file. It runs after stage `gm` ends, so that it never shares the Docker daemon with the
  locked run.
* **Reading.** A group is base-held when the core NOOP row is stably `same` on it. A stable difference on a base-held
  group shows that the attempt changes behaviour that both the unchanged base and the reference have. It never shows,
  by itself, that the change violates a requirement.
* **Status.** Exploratory, outside every locked statistic, reported separately from the plan's metrics.
* **Ran** from 22:34:45Z to 22:40:18Z: 160 gradings, none with an infrastructure outcome, and no group without a stable
  status over the two repeats.

## Note-1. The Phase 0 output before the full analysis

Step 10 (`analyze`) writes `analysis/` again. Its Phase 0-only output of 03:05Z was copied first, in the scratch
directory, and compared afterwards: Phase 0 of the full analysis equals it except the column `sp(k)` of the check
table, which Phase 1 fills (P0-1). Nothing else differs.

## Ext-2. A description of the generic mutants that change a base-held behaviour (exploratory)

* **Decided** 2026-12-09 at about 22:45Z, after the Phase 1 metrics were seen. R5's set LBG (generic mutants and
  correction reverts with a DX difference that both labels accept) showed members that only B1a rejected and members
  that nothing rejected; the plan's tables give no per-item view of them.
* **What.** `scripts/cma_v2_extension.py`, function `e2`, applied by `regenerate`: for each family, the generic mutants
  and correction reverts (the pilot's excluded) with a stable DX difference on a base-held group, and each label's and
  gated source's verdict on each. It reads the run's records through the locked analysis code (`item_view`) and grades
  nothing. Output `ext-e2/` beside this file.
* **Status.** A description, added after the results were seen; it changes no metric, and it is reported apart from the
  plan's metrics.

## Dev-3. The write-up is applied to the paper, not left as a proposal

§13 has the paper changes proposed to the owner and not applied without the owner. The owner's standing instruction of
2026-11-25 (decision log D84) asks the build session to settle open owner decisions itself, so the exploratory appendix
and its pointers are applied. The lead numbers, tables and conclusions are unchanged. The owner adjudication that §11
names (whether the three CS-02 behaviours are requirements of the task) is not settled by this: it stays open.
