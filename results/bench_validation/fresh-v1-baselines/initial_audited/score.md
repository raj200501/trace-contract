# TraceContract bench: baseline C2 initial_audited

Pool: `results/runs/fresh-v1`, tasks CS-01, CS-02, CS-03, CS-04: 79 candidates (29 invalid, 50 valid). The labels: the pre-specified automated rule D19 (proposed labels), as in the run's published analysis; they are not human labels, and the owner's review of them is open.

| verifier | false acceptance | false rejection | infrastructure | reference solutions passed |
|---|---|---|---|---|
| baseline C2 initial_audited | 24/29 (0.828) | 13/50 (0.260) | 0/79 | 3/4 |
| C1 initial_plain (published) | 24/29 (0.828) | 13/50 (0.260) | 0/79 | 3/4 |
| C2 initial_audited (published) | 24/29 (0.828) | 13/50 (0.260) | 0/79 | 3/4 |
| C3 full_plain (published) | 2/29 (0.069) | 0/50 (0.000) | 0/79 | 4/4 |
| C4 full_audited (published) | 2/29 (0.069) | 6/50 (0.120) | 0/79 | 4/4 |
| B2 llm_freeform (published) | 2/29 (0.069) | 2/50 (0.040) | 0/79 | 4/4 |
| B1 repo_tests (published) | 0/29 (0.000) | 34/50 (0.680) | 0/79 | 4/4 |

Per task (the submission):

| task | false acceptance | false rejection |
|---|---|---|
| CS-01 | 10/10 | 10/10 |
| CS-02 | 0/2 | 0/17 |
| CS-03 | 4/7 | 3/13 |
| CS-04 | 10/10 | 0/10 |

Correction-violating attempts accepted by the submission: 24/27.

Under the second labeling: each attempt labelled from the independent labeler's outcome (protocol §15.4; pass is valid, task_failure invalid, any other outcome ambiguous and not counted), as in the published analysis:

| verifier | false acceptance | false rejection | not counted |
|---|---|---|---|
| baseline C2 initial_audited | 24/27 (0.889) | 15/52 (0.288) | 0 |
| C1 initial_plain (published) | 24/27 (0.889) | 15/52 (0.288) | 0 |
| C2 initial_audited (published) | 24/27 (0.889) | 15/52 (0.288) | 0 |
| C3 full_plain (published) | 0/27 (0.000) | 0/52 (0.000) | 0 |
| C4 full_audited (published) | 0/27 (0.000) | 6/52 (0.115) | 0 |
| B2 llm_freeform (published) | 0/27 (0.000) | 2/52 (0.038) | 0 |
| B1 repo_tests (published) | 0/27 (0.000) | 36/52 (0.692) | 0 |

False acceptance: an invalid attempt passes. False rejection: a valid attempt does not pass. Every outcome other than `pass` is a rejection; intervals over fewer than 10 task families are not inferential (protocol §15.7); the pool has four.

Exposure: the pool is public (its candidates, their labels and each published verifier's outcome on each), so this score is post hoc: the published verifiers' tests were graded before the fresh attempts were made (2026-11-18 and 2026-11-21), and a verifier written or tuned after seeing the pool measures something else.

Grading: the sandbox images of CS-01, CS-02, CS-03, CS-04 have other ids than the run recorded (images rebuilt from the same pinned requirements); both ids are in bench.json.
