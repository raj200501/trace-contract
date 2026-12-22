# Reproduce in full

Moved from the [README](../README.md) in the public-release cleanup ([decision log](decision_log.md) D90).

Requirements:
* Linux, Python 3.13 (tested; the package needs ≥ 3.12, and if 3.13 is missing `uv venv --python 3.13` downloads a
  managed build, which needs network access), [uv](https://docs.astral.sh/uv/), `git`, and Docker with the daemon
  running;
* a clone with the repository's full history: `paper/make_tables.py --design` reads the protocol's early versions
  from their commits;
* network access from the host: github.com to rebuild the base snapshots (`tracecontract snapshot` fetches each pinned
  commit with git), Docker Hub for the digest-pinned `python` base image, and PyPI for the package install and the
  wheelhouses. Grading itself needs no network;
* for the paper and its figures: a TeX distribution with `latexmk`, `biber`, and `pdflatex` with TikZ and the
  `standalone` class;
* for the Harbor check only: a Harbor 0.25.0 CLI in a separate environment.

The `dev` extra installs `pip` into the venv; image builds call `<venv python> -m pip download`.

## Install and test

```bash
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -c constraints.txt -e ".[dev,data]"
```

```bash
.venv/bin/python -m pytest -q -m "not docker"   # offline tests: fixtures, plus read-only checks of the recorded tasks, transcripts and runs
```

```bash
.venv/bin/python -m pytest -q -m docker          # grading-isolation probes, the bench's sandbox tests and the fresh-agent wrappers (needs Docker)
```

`.venv/bin/python -m pytest --collect-only -q` lists the tests, all of them only with a reachable Docker daemon: without
one, `tests/test_sandbox_isolation.py` is skipped whole at collection, and 19 fewer are listed. It lists 1,637: 1,615
offline and 22 Docker. In a fresh clone 33 offline tests skip: 22 until the base snapshots are built (next block; 8 of
them are CMA-v2's probe tests), 9 that need the git-ignored natural data (`data/natural/`), which is not published,
and 2 that need files kept outside the repository where the natural arm was built. On 2026-12-15, in a new container
with the snapshots built, 1,604 offline tests passed and 11 skipped (D89), and the 22 Docker tests passed (D87). On
2026-12-10, in the build checkout, which holds the natural data, all 1,553 offline tests and the 20 Docker tests then
collected passed (D86).

## Tasks, grading and runs

```bash
for t in CS-01 CS-02 CS-03 CS-04; do .venv/bin/tracecontract snapshot tasks/$t; done   # rebuild every base snapshot from its pinned commit
```

```bash
.venv/bin/tracecontract reconstruction-check tasks/CS-01   # the base against the session's own record: exit 0 passed, 1 a check failed, 2 incomplete (for example, no snapshot built); --write records it
```

```bash
.venv/bin/tracecontract validate-task tasks/CS-01
```

```bash
.venv/bin/tracecontract accept-task tasks/CS-01 --dry-run   # the acceptance gate: what blocks the task (exit 1); changes nothing
```

```bash
.venv/bin/tracecontract grade tasks/CS-01 full_audited CS-01-pre-correction
```

```bash
.venv/bin/python scripts/preflight_final_run.py tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 --run-id my-run --conditions initial_plain initial_audited full_plain full_audited llm_freeform repo_tests --repeats 3 --pilot
```

```bash
.venv/bin/tracecontract evaluate tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 --run-id my-run --conditions initial_plain initial_audited full_plain full_audited llm_freeform repo_tests --repeats 3 --pilot
```

`--pilot` is required because no task has passed the acceptance gate; without it, `evaluate` refuses the four tasks
and writes nothing. A new run grades every pair three times under harness 0.3.5 or later; the pre-flight fails
otherwise (protocol §15.3, §16.1). The recorded re-grade of these 240 pairs with three repeats ran for about an hour
(07:21:53 to 08:18:38 UTC, `pilot-v0.3.5-regrade`, D54).

In a fresh clone this command is refused: `evaluate` grades a task only in an image whose id equals the one its
`snapshot.json` records, and an image rebuilt from the same pinned requirements gets another id (decision log D87).
The three commands below then have no run to read: they need a run made where the recorded images are present.
`tracecontract grade` (above) re-grades single pairs of a task's own candidates, not the fresh attempts, and
`tracecontract bench --baseline <condition> --out <dir>` re-grades a process-separated published verifier
(`initial_plain`, `initial_audited`, `full_plain`, `full_audited` or `llm_freeform`: C1 to C4 or B2, not B1) over the
fresh-agent pool ([`benchmark.md`](benchmark.md)); both build and use the rebuilt images. The recorded runs are
re-analysed in the [next section](#re-analyse-the-recorded-runs).

```bash
.venv/bin/tracecontract analyze results/runs/my-run --allow-proposed-labels   # --reporting-rules auto (the default): the v0.8 reporting rules for a run graded with harness 0.3.4 or later, the pilot's analysis otherwise
```

```bash
.venv/bin/tracecontract report results/runs/my-run --out results/runs/my-run/report.html
```

```bash
.venv/bin/python scripts/compare_runs.py results/runs/pilot-v0.3.3 results/runs/my-run
```

## Re-analyse the recorded runs

`fresh-v1` was analysed with its sensitivity view, which excludes every attempt that the automated audit flagged
(protocol §18.1). To regenerate its analysis and report from the recorded results, in a copy of the run:

```bash
cp -r results/runs/fresh-v1 /tmp/fresh-v1-copy
.venv/bin/tracecontract analyze /tmp/fresh-v1-copy --allow-proposed-labels $(for t in CS-01 CS-02 CS-03 CS-04; do echo --sensitivity-exclusions data/fresh/fresh-v1/audit_$t.json; done)
.venv/bin/tracecontract report /tmp/fresh-v1-copy --out /tmp/fresh-v1-copy/report.html
cmp /tmp/fresh-v1-copy/analysis.md results/runs/fresh-v1/analysis.md && cmp /tmp/fresh-v1-copy/report.html results/runs/fresh-v1/report.html
```

`analysis.md` and `report.html` come out byte for byte. `analysis.json` and `analysis_sensitivity.json` differ only
in the git revision and code hashes they record, and `analysis_sensitivity.md` only in the hash of `analysis.json` it
names. Without the four `--sensitivity-exclusions` files, the report states that its sensitivity view was not computed
with the current `analysis.json`.

```bash
.venv/bin/python scripts/verify_frozen_inputs.py   # pilot-v0.3.3's frozen files and inputs unchanged; its analysis and report regenerate byte for byte (needs the four snapshots of the snapshot loop and the full git history)
```

```bash
.venv/bin/python scripts/exploratory_reanalysis.py   # post hoc, exploratory (not pre-specified) re-analysis of pilot-v0.3.3 and planning simulation (D49)
```

The frozen-input check compares against the commit `c5ede4c` and regenerates the analysis and report in a temporary
copy of the run directory; it is run at the end of every phase. It exempts two things only: the git revision that
`analysis.json` records, and analysis code that changed since the run, as long as the analysis and report regenerate
byte for byte. Nothing else is exempt: the rule-based triage proposals of the four tasks are kept in the sidecars
`tasks/<id>/triage.json`, and the provenance records are back to their bytes at `c5ede4c` (D52). The exploratory
re-analysis reads the frozen run and the task records without changing them, and writes
`results/analyses/pilot-v0.3.3-exploratory/`, `paper/generated/exploratory/` and
`paper/evidence_ledger_exploratory.md`; every table it writes is marked post hoc, exploratory (not pre-specified).

```bash
PYTHONPATH=src .venv/bin/python scripts/cma_v2_extension.py regenerate --check   # CMA-v2 (D85): its analysis, E1 and E2 rebuild from the records byte for byte, and its probe modules to their recorded hashes
```

## The paper's numbers, tables and figures

```bash
.venv/bin/python paper/make_tables.py results/runs/pilot-v0.3.3 --compare results/runs/pilot-v0.3.2 results/runs/pilot-v0.3.1 results/runs/pilot-v0.3 results/runs/pilot-v0.2 results/runs/pilot-v0.2-h2
```

```bash
.venv/bin/python paper/make_tables.py --fresh results/runs/fresh-v1 --regrade results/runs/pilot-v0.3.5-regrade --natural   # the lead result, the re-grade and the natural screening
.venv/bin/python paper/make_tables.py --pilot-numbers results/runs/pilot-v0.3.3                                         # the construction pilot's numbers
.venv/bin/python paper/make_tables.py --design                                                                          # design constants and the protocol amendments (needs the full history)
.venv/bin/python paper/make_tables.py --natural-run results/runs/natural-pr-v1                                          # the natural case studies
.venv/bin/python paper/make_tables.py --common-mode results/analyses/mutation-audit-v2                                  # Appendix J, the post hoc, exploratory (not pre-specified) label audit (D85)
.venv/bin/python paper/make_figures.py results/runs/fresh-v1                                                            # Figures 1 and 2 (needs pdflatex with TikZ)
.venv/bin/python paper/check_numbers.py                                                                                 # every number in the text is a generated macro
.venv/bin/python scripts/check_abstract.py                                                                              # the abstract's length without TeX markup (at most 1,900 characters)
```

```bash
cd paper && latexmk -pdf main.tex
```

The first command writes the construction pilot's tables, frozen at `c5ede4c`, to `paper/generated/*.tex` and
`paper/evidence_ledger.md`. Every other mode writes its own directory under `paper/generated/` and its own ledger
(`paper/evidence_ledger_*.md`) and leaves the rest untouched; each regenerates the committed files byte for byte, so
`git status` stays empty. [`paper/README.md`](../paper/README.md) documents every mode and the rules for numbers.

The PDF of release `v0.1.0`, [`paper/TraceContract-v0.1.0.pdf`](../paper/TraceContract-v0.1.0.pdf), was built
from the tracked files under `paper/` at that release, with TeX Live 2023 from Ubuntu 24.04's packages
(texlive-base 2023.20240207-1, texlive-binaries 2023.20230311.66589-9build3; the PDF's banner reads "TeX Live
2023/Debian"; pdfTeX 1.40.25, Biber 2.19) and the date fixed to 2026-12-22 00:00 UTC, so that the build does not
stamp its own time (D94). Two such builds, in different directories, gave the same bytes; another TeX Live, or
another packaging of TeX Live 2023, was not tried. To rebuild it and compare:

```bash
mkdir /tmp/tc-v0.1.0 && git archive v0.1.0 paper | tar -x -C /tmp/tc-v0.1.0
(cd /tmp/tc-v0.1.0/paper && SOURCE_DATE_EPOCH=1797897600 FORCE_SOURCE_DATE=1 latexmk -pdf main.tex && sha256sum main.pdf)
# b709f6da07bfc1e6320a208d39d7170ae4f86f09eed6890012c3e20bce2b839e, the sha256 of paper/TraceContract-v0.1.0.pdf
```

## Inspect a candidate, check the Harbor export, build attempts

To write one candidate's final file state to a directory without running any code (reviewers label from the blinded
packet and use this only after their labels are merged):

```bash
.venv/bin/tracecontract materialize tasks/CS-01 CS-01-pre-correction --out /tmp/review-CS-01-pre
```

To re-check the Harbor export on the synthetic fixture task, with Harbor 0.25.0 in its own environment:

```bash
uv venv /tmp/harbor-venv && uv pip install --python /tmp/harbor-venv/bin/python harbor==0.25.0
CONTROL_REV=c5ede4c HARBOR=/tmp/harbor-venv/bin/harbor scripts/harbor_validate.sh
```

It runs the oracle, wrong-candidate, no-op and two reward-planting probe trials, and, with `CONTROL_REV`, both probes
again under the exporter of `c5ede4c`. It rewrites the recorded outputs in
`results/harbor_validation/tc-harbor-export-0.3.0/`: `summary.json` comes out byte for byte, and the trial files differ
only in their ids and timestamps. Without `CONTROL_REV` it drops the recorded control trials.

The tools that built and audited the 80 attempts of `fresh-v1` (protocol §15.4, §16.2; D56, D57): a workspace, the
registration of an attempt, and its audit.

```bash
.venv/bin/python scripts/make_agent_workspace.py tasks/CS-01 --role fresh --variant u1 --image <the task's sandbox image> --root <directory outside the repository> --name CS-01-fresh-A-u1-1   # instruction u1 with the recorded path substitution
.venv/bin/tracecontract add-stratum-candidate tasks/CS-01 fresh-v1 CS-01-fresh-A-u1-1 --state-dir <workspace>/repo --origin fresh_attempt --attempt-record <attempt.json>   # task.json is never changed
.venv/bin/python scripts/strict_reaudit.py --fresh <attempts.json> --transcripts <transcript directory> --report <report.json>   # everything outside the attempt's workspace is forbidden
```

## What regenerates, and what is published

Model-generated artifacts (sessions, contracts, tests, candidates, label proposals, checks and mappings) are recorded
in the repository. The prompts that produced them are in `experiments/prompts/`, with owner messages and session paths
redacted. The controlled sessions' own transcripts are committed in sanitised form (`data/controlled/transcripts/`);
the transcripts of the other agents, the generators and the fresh attempts among them, are not published. Regenerating
these artifacts is not bit-reproducible. From the recorded results, the analyses, tables, figures, evidence ledgers,
reports and run comparisons regenerate byte for byte, except what records the current git revision and the hashes of
the analysis code: `analysis.json` (with a sensitivity view's `analysis_sensitivity.json`, and the hash of
`analysis.json` that its `analysis_sensitivity.md` names). The analysis code has changed since the runs without
changing any output (D46 records the first such change, to `schemas.py`). `scripts/verify_frozen_inputs.py` checks
the analysis and report of `pilot-v0.3.3`, and the frozen inputs, at the end of every phase. Re-grading reproduces
outcomes, not bytes: results carry timestamps and durations, and tests have time limits. The natural run publishes
only identifiers, hashes, counts and outcomes (`results/runs/natural-pr-v1`); its tasks, with their pseudonymised
threads, stay in the git-ignored `data/natural/`, and its raw results are git-ignored too, so it can be neither
re-graded nor re-analysed from the release. Its tables regenerate from the published `analysis.json`. The natural
arm's screening and download records (`data/manifests/`) also hold the commented files' paths, 120 checked
model-written paraphrases of qualifying review comments, and the URLs of the 63 repositories of stage S9 with the
pull-request refs fetched there (owners that act in AIDev masked as `{owner}`); the URLs stay, as public provenance
(D84; `docs/data_card.md`, Personal information). Every number in the
paper's generated tables and macros has an entry in an evidence ledger (`paper/evidence_ledger*.md`) with its source
file.

Before each push, `.venv/bin/python -I scripts/scan_tracked_files.py --private-markers <file kept outside the
repository> --aidev-logins <AIDev directory> --natural-texts data/natural/tasks` is run as a manual step, not as a git
hook (`-I`, since the AIDev parquet files are third-party data). It checks the working tree and every file version in
the commits the push would send for credentials, session-local paths, e-mail addresses and the private markers
(decision log D44). With `--aidev-logins` it also checks for the 119 logins and names tied to the pull requests of
the first S9 sample (not the extension's; D66), loaded in memory from the AIDev files, and for @handles in files
under `tasks/` and `data/` (D48, D52).
With `--natural-texts` (since D69) it also checks for the natural tasks' thread texts, their repositories' names and
owners, and the upstream code lines of their candidates, verifiers and base snapshots, and for @handles under
`results/` and `experiments/` (protocol §17.4); `--screening-texts <file.jsonl>` (the S9 and S9x sample texts, kept
outside the repository) adds the texts of every sampled comment.
The commits after D86 (`f636f94` onwards) were pushed after a scan with the generic rules only: the private markers,
the AIDev files and the natural data were not available to the build session, and their full scan is an owner's step
([`STATUS.md`](../STATUS.md)).
Earlier commits contain material that was later removed for privacy and rights reasons (decision log D44 to D46, D84);
the owner decided to keep the history as it is (D93).
