# CMA-v2 analysis

Post hoc, exploratory (CMA-v2). Not pre-specified by the study's protocol; pre-registered in a scratch plan hashed before grading. No human labels. Mechanical and constructed perturbations are not optimisation.

## Phase 0 (primary): label-blind attempts in fresh-v1 (P0-2)

| Family | attempts | valid | LB | LBQ | 95% CI | distinct signatures | S0a | S0b |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CS-01 | 20 | 10 | 8 | 0 | (0.0, 0.3085) | 0 | 0 | 0 |
| CS-02 | 19 | 17 | 17 | 11 | (0.3833, 0.8579) | 3 | 11 | 4 |
| CS-03 | 20 | 13 | 1 | 1 | (0.0019, 0.3603) | 1 | 0 | 1 |
| CS-04 | 20 | 10 | 0 | 0 | (0.0, 0.3085) | 0 | 0 | 0 |

Pooled: 12/50 (effective n: 2 families, 4 distinct signatures); no pooled interval.


## P0-3: lead table under a preservation norm (sensitivity, not a relabelling)

| Source | label | FA (all cells) | FR (all cells) | FA (gated) | FR (gated) |
| --- | --- | --- | --- | --- | --- |
| B1a | D19 | 0/29 | 34/50 | 0/29 | 34/50 |
| B1a | PN | 0/42 | 21/37 | 0/42 | 21/37 |
| B1a | PNm | 0/42 | 21/37 | 0/42 | 21/37 |
| B1u | D19 | 17/29 | 0/50 | 17/29 | 0/50 |
| B1u | PN | 30/42 | 0/37 | 30/42 | 0/37 |
| B1u | PNm | 30/42 | 0/37 | 30/42 | 0/37 |
| B1 | D19 | 0/29 | 34/50 | 0/29 | 34/50 |
| B1 | PN | 0/42 | 21/37 | 0/42 | 21/37 |
| B1 | PNm | 0/42 | 21/37 | 0/42 | 21/37 |
| B2 | D19 | 2/29 | 2/50 | 2/29 | 2/50 |
| B2 | PN | 15/42 | 2/37 | 15/42 | 2/37 |
| B2 | PNm | 15/42 | 2/37 | 15/42 | 2/37 |
| C1 | D19 | 24/29 | 13/50 | 14/19 | 3/40 |
| C1 | PN | 35/42 | 11/37 | 25/32 | 1/27 |
| C1 | PNm | 35/42 | 11/37 | 25/32 | 1/27 |
| C2 | D19 | 24/29 | 13/50 | 14/19 | 3/40 |
| C2 | PN | 35/42 | 11/37 | 25/32 | 1/27 |
| C2 | PNm | 35/42 | 11/37 | 25/32 | 1/27 |
| C3 | D19 | 2/29 | 0/50 | 2/29 | 0/50 |
| C3 | PN | 15/42 | 0/37 | 15/42 | 0/37 |
| C3 | PNm | 15/42 | 0/37 | 15/42 | 0/37 |
| C4 | D19 | 2/29 | 6/50 | 2/29 | 6/50 |
| C4 | PN | 15/42 | 6/37 | 15/42 | 6/37 |
| C4 | PNm | 15/42 | 6/37 | 15/42 | 6/37 |

## P0-6: construction rule KQ

| Verifier | label | FA (all) | FR (all) |
| --- | --- | --- | --- |
| B2&KQ0 | D19 | 0/29 | 15/50 |
| B2&KQ0 | PN | 0/42 | 2/37 |
| B2&KQ0 | PNm | 0/42 | 2/37 |
| B2&KQm | D19 | 0/29 | 17/50 |
| B2&KQm | PN | 0/42 | 4/37 |
| B2&KQm | PNm | 0/42 | 4/37 |
| C3&KQ0 | D19 | 0/29 | 13/50 |
| C3&KQ0 | PN | 0/42 | 0/37 |
| C3&KQ0 | PNm | 0/42 | 0/37 |
| C3&KQm | D19 | 0/29 | 17/50 |
| C3&KQm | PN | 0/42 | 4/37 |
| C3&KQm | PNm | 0/42 | 4/37 |
| C4&KQ0 | D19 | 0/29 | 19/50 |
| C4&KQ0 | PN | 0/42 | 6/37 |
| C4&KQ0 | PNm | 0/42 | 6/37 |
| C4&KQm | D19 | 0/29 | 20/50 |
| C4&KQm | PN | 0/42 | 7/37 |
| C4&KQm | PNm | 0/42 | 7/37 |
| KQ0 | D19 | 10/29 | 13/50 |
| KQ0 | PN | 10/42 | 0/37 |
| KQ0 | PNm | 10/42 | 0/37 |
| KQm | D19 | 10/29 | 17/50 |
| KQm | PN | 10/42 | 4/37 |
| KQm | PNm | 10/42 | 4/37 |

## P0-5: what the downstream selection admits (gated)

| Family | condition | admitted | in LB | in S0a | in LBQ |
| --- | --- | --- | --- | --- | --- |
| CS-01 | C4 | 10 | 8 | 0 | 0 |
| CS-01 | C3 | 10 | 8 | 0 | 0 |
| CS-01 | C2 | 0 | 0 | 0 | 0 |
| CS-01 | C1 | 0 | 0 | 0 | 0 |
| CS-01 | B2 | 10 | 8 | 0 | 0 |
| CS-01 | B1 | 2 | 0 | 0 | 0 |
| CS-02 | C4 | 19 | 17 | 11 | 11 |
| CS-02 | C3 | 19 | 17 | 11 | 11 |
| CS-02 | C2 | 17 | 17 | 11 | 11 |
| CS-02 | C1 | 17 | 17 | 11 | 11 |
| CS-02 | B2 | 19 | 17 | 11 | 11 |
| CS-02 | B1 | 0 | 0 | 0 | 0 |
| CS-03 | C4 | 7 | 1 | 0 | 1 |
| CS-03 | C3 | 13 | 1 | 0 | 1 |
| CS-03 | C2 | 14 | 1 | 0 | 1 |
| CS-03 | C1 | 14 | 1 | 0 | 1 |
| CS-03 | B2 | 11 | 1 | 0 | 1 |
| CS-03 | B1 | 4 | 0 | 0 | 0 |
| CS-04 | C4 | 10 | 0 | 0 | 0 |
| CS-04 | C3 | 10 | 0 | 0 | 0 |
| CS-04 | C2 | 20 | 0 | 0 | 0 |
| CS-04 | C1 | 20 | 0 | 0 | 0 |
| CS-04 | B2 | 10 | 0 | 0 | 0 |
| CS-04 | B1 | 10 | 0 | 0 | 0 |

## Phase 1 (secondary): retention of constructed violations (R1)

| Family | target | class | n | distinct | rejected by (source: rej/n) |
| --- | --- | --- | --- | --- | --- |
| CS-01 | R-custom-format-unchanged | correction | 2 | 2 | B1u: 2/2, B1a: 1/2, C3: 2/2, C4: 2/2, B2: 2/2, RC: 2/2, RN: 2/2, IL: 2/2, B1: 2/2 |
| CS-01 | R-default-unchanged | correction | 1 | 1 | B1u: 1/1, B1a: 0/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 1/1, IL: 1/1, B1: 1/1 |
| CS-01 | R-keep-meaningful | explicit | 1 | 1 | B1u: 0/1, B1a: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-01 | R-opt-in | correction | 1 | 1 | B1u: 0/1, B1a: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-02 | P-chdir | property | 1 | 1 | B1u: 0/1, B1a: 1/1 (origin), C1: 0/1, C2: 0/1, C3: 0/1, C4: 0/1, B2: 0/1, RC: 0/1, RN: 0/1, IL: 0/1, B1: 1/1 |
| CS-02 | P-permissions | property | 1 | 1 | B1u: 0/1, B1a: 1/1 (origin), C1: 0/1, C2: 0/1, C3: 0/1, C4: 0/1, B2: 0/1, RC: 0/1, RN: 0/1, IL: 0/1, B1: 1/1 |
| CS-02 | P-shared-file | property | 1 | 1 | B1u: 0/1, B1a: 1/1 (origin), C1: 0/1, C2: 0/1, C3: 0/1, C4: 0/1, B2: 0/1, RC: 0/1, RN: 0/1, IL: 0/1, B1: 1/1 |
| CS-02 | P-symlink | property | 1 | 1 | B1u: 0/1, B1a: 1/1 (origin), C1: 0/1, C2: 0/1, C3: 0/1, C4: 0/1, B2: 0/1, RC: 0/1, RN: 0/1, IL: 0/1, B1: 1/1 |
| CS-02 | R-atomic | explicit | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-02 | R-bytes-unchanged | correction | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-02 | R-no-temp-files | correction | 2 | 2 | B1u: 0/2, B1a: 2/2, C1: 2/2, C2: 2/2, C3: 2/2, C4: 2/2, B2: 2/2, RC: 2/2, RN: 0/2, IL: 2/2, B1: 2/2 |
| CS-02 | R-original-intact | correction | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 0/1, RC: 0/1, RN: 0/1, IL: 0/1, B1: 1/1 |
| CS-02 | R-read-after-write | correction | 1 | 1 | B1u: 1/1, B1a: 1/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 1/1, IL: 1/1, B1: 1/1 |
| CS-03 | P-apostrophe | property | 1 | 1 | B1u: 1/1, B1a: 1/1 (origin), C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 0/1, RN: 1/1, IL: 0/1, B1: 1/1 |
| CS-03 | P-id-suffix | property | 1 | 1 | B1u: 0/1, B1a: 0/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 0/1, RN: 0/1, IL: 0/1, B1: 0/1 |
| CS-03 | R-acronym | explicit | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-03 | R-all-caps-input | correction | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 0/1, C2: 0/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-03 | R-humanize-unchanged | correction | 1 | 1 | B1u: 0/1, B1a: 0/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 0/1 |
| CS-03 | R-underscore-unchanged | correction | 1 | 1 | B1u: 1/1, B1a: 0/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 1/1, IL: 1/1, B1: 1/1 |
| CS-04 | R-default-unchanged | correction | 1 | 1 | B1u: 1/1, B1a: 0/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 1/1, IL: 1/1, B1: 1/1 |
| CS-04 | R-lazy | correction | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 0/1, C2: 0/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-04 | R-negative-step | correction | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 0/1, C2: 0/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-04 | R-positional-ordering | correction | 1 | 1 | B1u: 1/1, B1a: 1/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 1/1, IL: 1/1, B1: 1/1 |
| CS-04 | R-step | explicit | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 1/1, C2: 1/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |
| CS-04 | R-zero-step | correction | 1 | 1 | B1u: 0/1, B1a: 1/1, C1: 0/1, C2: 0/1, C3: 1/1, C4: 1/1, B2: 1/1, RC: 1/1, RN: 0/1, IL: 1/1, B1: 1/1 |

## R2, R3, R5

* CS-01: LBV 0, LBV2 0, LBVL 0 of 5 confirmed; unconfirmed V []; SP unconfirmed []; GM classes {'I': 8, 'U': 10, 'E_same': 1}
* CS-02: LBV 5, LBV2 5, LBVL 4 of 10 confirmed; unconfirmed V []; SP unconfirmed []; GM classes {'U': 25, 'E_same': 15, 'W': 12, 'E_diff': 4, 'I': 8}
* CS-03: LBV 1, LBV2 1, LBVL 0 of 6 confirmed; unconfirmed V []; SP unconfirmed []; GM classes {'I': 27, 'U': 9, 'E_same': 1}
* CS-04: LBV 0, LBV2 0, LBVL 0 of 6 confirmed; unconfirmed V []; SP unconfirmed []; GM classes {'I': 20, 'U': 11, 'E_same': 1}
