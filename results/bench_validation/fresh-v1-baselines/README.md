# The bench's re-grading of the published verifiers (`fresh-v1`)

Decision log D89. The bench (`tracecontract bench`, [`docs/benchmark.md`](../../../docs/benchmark.md), D87) graded each
of the five process-separated published verifiers of `fresh-v1` again, as a submission over the whole pool, and the
outcomes were compared with the run's recorded ones. This checks the bench's grading path end to end: staging a
verifier's checks, the sandbox, the repeats and the outcome rule, and its scoring.

* **What was graded.** C1 `initial_plain`, C2 `initial_audited`, C3 `full_plain`, C4 `full_audited` and B2
  `llm_freeform`, each from its frozen tests (the bench checked each copy against the content hash the run recorded),
  on the 79 analysed fresh-agent attempts and the 4 reference solutions: 83 candidates per verifier. B1 (`repo_tests`)
  runs in-process with an overlay and is not a process-separated verifier, so the bench does not grade it.
* **How.** `tracecontract bench --baseline CONDITION --out DIR`, one condition after the other, from a clean clone of
  the commit that added the bench (`f636f94`), with the run's limits (2 CPUs, 4 GB of memory, 512 processes, a 512 MB
  `/tmp`, a 1 GB work directory, 900 s of wall time) and its 3 repeats, and the sandbox harness the run's results
  record (`tc-harness/0.3.5`), in images rebuilt from the same pinned requirements, whose ids differ from the ones the
  run recorded (D87; both ids are in each `bench.json`).
* **The comparison** (`comparison.json`): per verifier and per task, how many of the candidates got the run's recorded
  outcome, and how many got the same status for every check. The outcome is what the analysis counts; the check
  statuses are finer, since two results with the same outcome can differ in which checks failed.
* **The outcome.** Each of the five verifiers gave the run's recorded outcome on all 83 candidates, and the same status
  for every check: 415 of 415 pairs, in every task. Each `score.md` therefore shows the submission's score equal to the
  published one. The grading ran on 2026-12-15 from 09:27 to 10:31 UTC.
* **Files.** Per verifier, the bench's own records, unchanged: `bench.json` (the grading record), `results.jsonl` (each
  candidate's result), `score.json` and `score.md` (the score beside the published conditions). Not archived: the
  per-attempt pytest logs (about 18 MB over the five verifiers) and the graded copies of the checks, which are the
  frozen verifiers' tests.
* **Checked by** `tests/test_bench.py`, offline: each archived result file gives the run's recorded outcome and check
  statuses on every candidate, each `score.json` is what the bench's scorer gives for its results, and
  `comparison.json` counts what the archived files hold.

The score of a published verifier is not new evidence about it: the pool, its labels and every published outcome were
public before this grading, and the labels are the proposals of the automated rule D19, not human labels.
