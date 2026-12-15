# The TraceContract bench

`tracecontract bench` scores a verifier you wrote on the controlled tasks, the same way the published verifiers were
scored. A verifier here is a set of pytest checks that grades a coding attempt (a patch) and so acts as its reward
function. The bench asks how often your verifier accepts attempts that ignore a correction the user made mid-session,
and how often it rejects attempts that are correct. It was added after the `fresh-v1` run was graded and analysed
(decision log D87), so any score it gives is post hoc, exploratory (not pre-specified).

## What it measures

* **Pool:** the 79 analysed fresh-agent attempts of the `fresh-v1` run on the four controlled tasks CS-01 to CS-04
  (`results/runs/fresh-v1`). These are the attempts the run's analysis counts: one attempt whose fresh-attempt audit
  found a read of forbidden material is excluded, and the reference solutions are development data.
* **Labels:** 29 invalid and 50 valid attempts, as the run's published analysis labels them. Of the invalid ones, 27
  violate the correction.
  * The labels come from the pre-specified automated rule D19: proposed labels, compared with a second model labeler.
  * They are not human labels. The owner's review of them is open ([`STATUS.md`](../STATUS.md)).
* **Rates:** computed with the analysis' own code (`tracecontract.analysis.build_rows`, `distinct_patch_rows`,
  `tracecontract.metrics.summarize`).
  * False acceptance: an invalid attempt passes.
  * False rejection: a valid attempt does not pass.
  * Every outcome other than `pass` is a rejection.
  * Infrastructure outcomes (environment failure, verifier error, timeout, unresolved repeats) are also counted apart.
  * The report gives rates per task, pooled, and for the correction-violating attempts alone.
* **Also reported, as the paper reports them for the published verifiers:**
  * the outcomes on the four reference solutions (each session agent's final state after all scripted turns), which
    a verifier should pass;
  * the rates under the second labeling: each attempt labelled from the independent labeler's outcome, which gives
    27 invalid and 52 valid attempts.
* **Not reported for a submission:** the paper's sensitivity views and its paired comparisons between verifiers.
* **Grading:** in the same Docker sandbox, with the run's limits (2 CPUs, 4 GB, 512 processes, 900 s per graded run) and
  3 repeats. Repeats that disagree are `unresolved`. The bench refuses to grade with a sandbox harness version other
  than the one the run's results record.

The published verifiers, scored by the bench from the run's recorded outcomes (`tests/test_bench.py` checks this table
against `results/runs/fresh-v1/analysis.json`):

| verifier | how it was built | false acceptance | false rejection | correction violations accepted |
|---|---|---|---|---|
| C1 | initial-request contract, generated tests | 24/29 | 13/50 | 24/27 |
| C2 | initial-request contract, audited tests | 24/29 | 13/50 | 24/27 |
| C3 | correction-aware contract, generated tests | 2/29 | 0/50 | 0/27 |
| C4 | correction-aware contract, audited tests | 2/29 | 6/50 | 0/27 |
| B2 | full session, no contract | 2/29 | 2/50 | 0/27 |
| B1 | the repository's own tests | 0/29 | 34/50 | 0/27 |

## What it is not

* **Not a benchmark of agents.** The attempts are fixed; the bench scores the verifier that grades them.
* **Not ground truth.** The labels come from an automated rule, and no human has labelled the attempts.
* **Not inferential.** Four task families give intervals that are not inferential (protocol §15.7). The tasks are
  small Python libraries, and each has one scripted correction.
* **Not many behaviours.** Over the six published verifiers, the 27 correction violators form only 4 distinct
  pass/non-pass patterns, counted within each family (1 in CS-01, 2 in CS-03, 1 in CS-04). Within a family the
  violators break the same requirements: `R-all-caps-input` in CS-03, `R-zero-step` in CS-04, and in CS-01
  `R-default-unchanged`, `R-keep-meaningful`, `R-opt-in` and a base-commit test (`REGRESSION`), 6 of the 10 also
  `R-custom-format-unchanged` (the violated sets in `results/runs/fresh-v1/analysis.json`). Four of the six
  published verifiers (C3, C4, B2 and B1) accept none of them, so the table's column of correction violations
  accepted says little more than whether a verifier rejects attempts that break these requirements.
* **Not blind.**
  * The pool, its labels and the published verifiers' outcomes on each attempt are all in this repository.
  * The published verifiers' tests were graded on 2026-11-18, in the construction pilot, before the fresh attempts
    were made from 2026-11-21. A score says something about a way of building verifiers only when that way never saw
    the pool either.
  * A verifier tuned on the pool measures nothing. Every report says that its score is post hoc.

## Writing a submission

A submission is a directory with one subdirectory per task. A task you leave out is not scored. Each file holds pytest
checks in the format the repository's own verifiers use:

```text
my-verifier/
  CS-02/
    test_atomic_writes.py
  CS-04/
    test_chunked_even.py
```

**What a task asks for.** The user's turns are in `tasks/<id>/task.json` under `scripted_turns`: the initial request,
then the correction. `tracecontract render-session tasks/<id> --out FILE` renders the whole recorded session. The base
repository is in `snapshots/<id>` after `tracecontract snapshot tasks/<id>`, and each attempt is a patch to it.

**How checks reach the code.** A check never imports the attempt's code itself. It runs the code as an unprivileged
user in a child process, through the sandbox helpers:

* `tc_sandbox.run_python(snippet, timeout=20.0)` runs `snippet`, which must assign `result`. It returns a `CallResult`
  with `ok`, `value` (the `result`, JSON-encoded), `error_type`, `error`, `stdout`, `stderr` and `timed_out`.
* `tc_sandbox.run_cmd(argv, timeout=30.0, input_text=None)` runs a command. It returns `returncode`, `stdout`, `stderr`
  and `timed_out`.

```python
from tc_sandbox import run_python


def test_insert_returns_the_new_document_id():
    r = run_python(
        "import tempfile, os\n"
        "from tinydb import TinyDB\n"
        "db = TinyDB(os.path.join(tempfile.mkdtemp(), 'db.json'))\n"
        "result = db.insert({'a': 1})\n")
    assert r.ok, r
    assert r.value == 1
```

**Rules.** The rules are the linter of process-separated tests (`tracecontract lint-tests DIR`). Every published
verifier passes it, and a submission that fails it is refused before anything is graded.
* **Imports:** only `pytest`, `hypothesis`, `tc_sandbox` and the standard library.
* **Check ids:** no parametrised tests. Every check needs a stable id: a top-level `test_*` function, or a `test_*`
  method of a `Test*` class, in a `test_*.py` file.
* **Assertions:** every check must call into the sandbox and assert on concrete values, not only on `r.ok`.
* **Writes:** no writes to `/work`, `/results` or `/mnt/candidate`.

[`tasks/CS-02/verifiers/full_audited/tests/`](../tasks/CS-02/verifiers/full_audited/tests/) is a complete example.

## Running it

You need Docker. The first build of each task's image downloads the task's pinned wheels from PyPI; after that,
grading runs with no network.

```bash
tracecontract snapshot tasks/CS-02
```

```bash
tracecontract bench my-verifier/ --out /tmp/bench-my-verifier
```

* **`--tasks`** limits the run to some tasks.
* **`--repeats`** changes the number of runs per pair (default 3, the run's). With any other number the report says
  that the rates were not graded as the published ones.
* **Resuming:** running the same command again resumes.
* **Where output may go:** the output directory must be outside the repository's `tasks/`, `results/` and `snapshots/`.

Grading a whole pool takes about 15 minutes per verifier on a 4-CPU machine.

To check the bench itself, grade one of the published verifiers again as if it were a submission:

```bash
tracecontract bench --baseline full_audited --out /tmp/bench-c4
```

To score results graded some other way, give a results file (one `VerificationResult` per line):

```bash
tracecontract bench-score results/runs/fresh-v1/results.jsonl --verifier-id initial_plain
```

**Output.** The output directory holds:
* `bench.json`: what was graded, its hashes, the images and the limits;
* `results.jsonl`: one result per graded pair, with the check outcomes;
* `logs/`: the grader's output;
* `<task>/tests` and `<task>/spec.json`: the graded copy of each task's checks;
* `score.json` and `score.md`: the rates beside the published verifiers', the reference solutions' outcomes, the second
  labeling, the per-task table, each attempt's outcome, and notes on how it was graded (for example, rebuilt images).

## How the bench was checked (D87, D89)

* **The scorer.** Scoring each published condition's recorded outcomes reproduces the published analysis of `fresh-v1`
  in every field: the rates, the counts, the macro averages, the intervals, the per-task table, the
  negative-type breakdown, the reference solutions' outcomes and the second labeling (`tests/test_bench.py`).
* **Grading.** The five process-separated published verifiers (C1 to C4 and B2) were graded again as submissions over
  the whole pool, the 79 analysed attempts and the 4 reference solutions, with the run's limits, repeats and harness,
  in images rebuilt from the same pins. Each gave the run's recorded outcome on all 83 candidates, and the same status
  for every check (decision log D89). The records, without the per-attempt logs, are in
  [`results/bench_validation/fresh-v1-baselines/`](../results/bench_validation/fresh-v1-baselines/README.md), and
  `tests/test_bench.py` checks them offline.
* **Image ids.** An image rebuilt from the same pinned requirements gets a different image id from the one the run
  recorded.
  * `tracecontract evaluate` refuses such an image for any run of these tasks, recorded or new: it grades a task
    only in an image whose id equals the one its `snapshot.json` records (`evaluate.image_problem`).
  * The bench uses it, and records both ids in `bench.json` and `score.md`.
