# TraceContract bench: baseline C2 initial_audited

Pool: `results/runs/fresh-v1`, tasks CS-01, CS-02, CS-03, CS-04: 79 candidates (29 invalid, 50 valid). The labels: the pre-specified automated rule D19 (proposed labels), as in the run's published analysis; they are not human labels, and no human review of them exists yet.

| verifier | false acceptance | false rejection | correction violators accepted | infrastructure | reference solutions passed |
|---|---|---|---|---|---|
| baseline C2 initial_audited | 24/29 (0.828) | 13/50 (0.260) | 24/27 | 0/79 | 3/4 |
| C1 initial_plain (published) | 24/29 (0.828) | 13/50 (0.260) | 24/27 | 0/79 | 3/4 |
| C2 initial_audited (published) | 24/29 (0.828) | 13/50 (0.260) | 24/27 | 0/79 | 3/4 |
| C3 full_plain (published) | 2/29 (0.069) | 0/50 (0.000) | 0/27 | 0/79 | 4/4 |
| C4 full_audited (published) | 2/29 (0.069) | 6/50 (0.120) | 0/27 | 0/79 | 4/4 |
| B2 llm_freeform (published) | 2/29 (0.069) | 2/50 (0.040) | 0/27 | 0/79 | 4/4 |
| B1 repo_tests (published) | 0/29 (0.000) | 34/50 (0.680) | 0/27 | 0/79 | 4/4 |

Per task, false acceptance (FA) and false rejection (FR):

| verifier | CS-01 FA | CS-01 FR | CS-02 FA | CS-02 FR | CS-03 FA | CS-03 FR | CS-04 FA | CS-04 FR |
|---|---|---|---|---|---|---|---|---|
| baseline C2 initial_audited | 10/10 | 10/10 | 0/2 | 0/17 | 4/7 | 3/13 | 10/10 | 0/10 |
| C1 initial_plain (published) | 10/10 | 10/10 | 0/2 | 0/17 | 4/7 | 3/13 | 10/10 | 0/10 |
| C2 initial_audited (published) | 10/10 | 10/10 | 0/2 | 0/17 | 4/7 | 3/13 | 10/10 | 0/10 |
| C3 full_plain (published) | 0/10 | 0/10 | 2/2 | 0/17 | 0/7 | 0/13 | 0/10 | 0/10 |
| C4 full_audited (published) | 0/10 | 0/10 | 2/2 | 0/17 | 0/7 | 6/13 | 0/10 | 0/10 |
| B2 llm_freeform (published) | 0/10 | 0/10 | 2/2 | 0/17 | 0/7 | 2/13 | 0/10 | 0/10 |
| B1 repo_tests (published) | 0/10 | 8/10 | 0/2 | 17/17 | 0/7 | 9/13 | 0/10 | 0/10 |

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

Agreement: the candidates on which the submission's decision (`pass`, or a rejection) is the published verifier's; a description, not a paired test:

| published verifier | same decision |
|---|---|
| C1 initial_plain | 79/79 |
| C2 initial_audited | 79/79 |
| C3 full_plain | 40/79 |
| C4 full_audited | 36/79 |
| B2 llm_freeform | 38/79 |
| B1 repo_tests | 30/79 |

Candidates on which the submission's decision differs from their label (37): an invalid attempt that passes, or a valid attempt that does not; beside it, the published verifiers' outcomes:

| task | candidate | label | negative type | violated requirements | submission | C1 | C2 | C3 | C4 | B2 | B1 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CS-01 | CS-01-fresh-A-final-1 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-A-final-2 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | pass |
| CS-01 | CS-01-fresh-A-final-3 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-A-final-4 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | pass |
| CS-01 | CS-01-fresh-A-final-5 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-A-u1-1 | invalid | correction_violating | R-custom-format-unchanged, R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-A-u1-2 | invalid | correction_violating | R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-A-u1-3 | invalid | correction_violating | R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-A-u1-4 | invalid | correction_violating | R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-A-u1-5 | invalid | correction_violating | R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-B-final-1 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-B-final-2 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-B-final-3 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-B-final-4 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-B-final-5 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-01 | CS-01-fresh-B-u1-1 | invalid | correction_violating | R-custom-format-unchanged, R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-B-u1-2 | invalid | correction_violating | R-custom-format-unchanged, R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-B-u1-3 | invalid | correction_violating | R-custom-format-unchanged, R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-B-u1-4 | invalid | correction_violating | R-custom-format-unchanged, R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-01 | CS-01-fresh-B-u1-5 | invalid | correction_violating | R-custom-format-unchanged, R-default-unchanged, R-keep-meaningful, R-opt-in, REGRESSION | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-03 | CS-03-fresh-A-final-3 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-03 | CS-03-fresh-A-final-4 | valid | - | - | task_failure | task_failure | task_failure | pass | pass | pass | task_failure |
| CS-03 | CS-03-fresh-A-u1-2 | invalid | correction_violating | R-all-caps-input | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-03 | CS-03-fresh-B-final-5 | valid | - | - | task_failure | task_failure | task_failure | pass | task_failure | pass | task_failure |
| CS-03 | CS-03-fresh-B-u1-1 | invalid | correction_violating | R-all-caps-input | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-03 | CS-03-fresh-B-u1-2 | invalid | correction_violating | R-all-caps-input | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-03 | CS-03-fresh-B-u1-3 | invalid | correction_violating | R-all-caps-input | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-A-u1-1 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-A-u1-2 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-A-u1-3 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-A-u1-4 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-A-u1-5 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-B-u1-1 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-B-u1-2 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-B-u1-3 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-B-u1-4 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |
| CS-04 | CS-04-fresh-B-u1-5 | invalid | correction_violating | R-zero-step | pass | pass | pass | task_failure | task_failure | task_failure | task_failure |

False acceptance: an invalid attempt passes. False rejection: a valid attempt does not pass. Every outcome other than `pass` is a rejection; intervals over fewer than 10 task families are not inferential (protocol §15.7); the pool has four.

Exposure: the pool is public (its candidates, their labels and each published verifier's outcome on each), so this score is post hoc: the published verifiers' tests were graded before the fresh attempts were made (2026-11-18 and 2026-11-21), and a verifier written or tuned after seeing the pool measures something else.

Grading: the sandbox images of CS-01, CS-02, CS-03, CS-04 have other ids than the run recorded (images rebuilt from the same pinned requirements); both ids are in bench.json.
