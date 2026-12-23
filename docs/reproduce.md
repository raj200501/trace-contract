# Reproduce in full

How to set up the environment, run every check, re-analyse the recorded runs and rebuild the paper. Every command runs
from the repository root.

## Check everything

```bash
# the virtual environment .venv and the four base snapshots (needs PyPI and github.com)
make setup
# every offline check, the offline test suite included
make check
# the same without the test suite
make check-quick
```

`make check` runs [`scripts/check_all.py`](../scripts/check_all.py), which prints one line per step: `PASS`, `FAIL` or
`SKIP`, its duration and the command that reruns it (for a skip, the reason first), then the total; it exits 1 if a
step fails. At `086dc46` (2026-12-23), in one container with 4 CPUs, `make check` took 179 s in a working checkout,
77 s of them the offline test suite on 4 processes (pytest-xdist), and 195 s (88 s) in a fresh clone;
`make check-quick` took about 2 minutes (105 s in the fresh clone).
`.venv/bin/python scripts/check_all.py --list` prints the steps with their commands, and `--only <step>` runs one. In
order:

* `lint`: ruff with the configuration in `pyproject.toml`, which excludes the hash-locked files
  ([CONTRIBUTING.md](../CONTRIBUTING.md#code-locks)); it skips where ruff is not installed;
* `tables-*` and `figures`: the six modes of `paper/make_tables.py` and `paper/make_figures.py`; then
  `tree-generated`: every file is as it was before them, so each regenerated its files byte for byte;
* `numbers` and `abstract`: every number in the paper's text is a generated macro, and the abstract fits arXiv's
  limit;
* `frozen-inputs`: the frozen pilot and the records frozen after it are unchanged
  ([below](#re-analyse-the-recorded-runs));
* `task-cards`, `training-selection`, `cma-v2` and `exploratory`: each is regenerated into a temporary directory and
  compared with the committed files;
* `same-code`, `attempts-table`, `triage`, `duplicates`, `leaderboard`, `bench-schemas` and `readme-figures`: the
  same-code view of `fresh-v1`, its flat attempts table, the four tasks' triage sidecars, the duplicate records,
  the generated leaderboard in [`benchmark.md`](benchmark.md), the JSON Schemas of the bench's files in
  [`bench/`](bench/README.md) and the hashes of the README's figures, each compared with the committed files;
* `manifests` (the data manifests, rewritten in place) and `natural-prompts` (the natural prompt templates); then
  `tree-records`;
* `pdf`: the release PDF rebuilt from the committed `paper/` (of `HEAD`) has its recorded sha256
  ([below](#the-papers-numbers-tables-and-figures));
* `scan`: no credential, session-local path or e-mail address in the working tree or in the commits since the
  release-audit commit;
* `tests`: the offline test suite (not with `make check-quick`), with `-n auto`, one worker per CPU, where
  pytest-xdist is installed; then `tree-tests`.

A step skips, with its reason, where the checkout lacks what it needs. `tables-design` and `frozen-inputs` need the
full git history, which a shallow clone or a source archive lacks (`git fetch --unshallow` fetches it in a clone); the
tree steps and `pdf` need a git checkout. `figures` and `pdf` need the pdfTeX that made the committed figures and the
release PDF, 1.40.25 of Ubuntu 24.04's TeX Live 2023, and `pdf` also Biber 2.19, because their bytes depend on them.
In a clone without the release-audit commit, `scan` covers the working tree and the commits not yet pushed, the
scan's default. The tree steps record every uncommitted change before the first step and compare after each group, so
a tree with uncommitted changes can be checked as well. The generators rewrite their files in place, as
they always do; every other step writes only in temporary directories. Nothing is committed, stashed or restored.

The workflow [`.github/workflows/check.yml`](../.github/workflows/check.yml) installs as the README does, builds the
snapshots (trying each fetch from github.com up to three times) and runs `make check` once for each commit on `main`
and each pull request, on Ubuntu 24.04, without the Docker tests; a second job installs ruff alone and runs
`make lint`. A push to another branch starts no run, and no run is cancelled by a later one (D103). Two more jobs run
only when the workflow is started by hand: the Docker tests, and the release PDF and the figures with Ubuntu's TeX
Live packages (`python3 scripts/check_all.py --only figures --only tree-generated --only pdf`).

## Requirements

* Linux, Python 3.13 (tested; the package needs 3.12 or later, and if 3.13 is missing `uv venv --python 3.13`
  downloads a managed build, which needs network access), [uv](https://docs.astral.sh/uv/) (`make setup` uses
  `python3 -m venv` and pip where uv is missing), `git`, and Docker with the daemon running for grading and the
  Docker tests;
* a clone with the repository's full history for two checks: `paper/make_tables.py --design` reads the protocol's
  early versions from their commits, and `scripts/verify_frozen_inputs.py` compares with the frozen and the release
  commit. A shallow clone or a source archive runs everything else; there the tests that need the history skip with
  "needs the full git history (git fetch --unshallow)";
* network access from the host: github.com to rebuild the base snapshots (`tracecontract snapshot` fetches each pinned
  commit with git), Docker Hub for the digest-pinned `python` base image, and PyPI for the package install and the
  wheelhouses. Grading itself needs no network;
* for the paper and its figures: a TeX distribution with `latexmk`, `biber`, and `pdflatex` with TikZ and the
  `standalone` class. The committed figures and the release PDF were made with Ubuntu 24.04's TeX Live 2023 packages,
  which these install (poppler-utils gives `pdftotext`, for the text checks of
  [`paper/README.md`](../paper/README.md)):

  ```bash
  sudo apt-get install --no-install-recommends texlive-base texlive-binaries texlive-latex-base \
    texlive-latex-recommended texlive-latex-extra texlive-pictures texlive-bibtex-extra \
    texlive-fonts-recommended lmodern biber latexmk poppler-utils
  ```

* for the Harbor check only: Docker with the daemon running, and a Harbor 0.25.0 CLI in a separate environment.

`pip` is a dependency of the package, so it is installed into the venv; image builds call
`<venv python> -m pip download`, and stop with an error that says how to install `pip` if that Python lacks it.

## Install and test

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -c constraints.txt -e ".[dev,data]"
```

The commands read and write the files of the clone that `TRACECONTRACT_REPO` names if it is set, else of the clone
the package is installed from in editable mode, else of the nearest clone at or above the working directory.

```bash
# the offline tests: fixtures, and read-only checks of the recorded tasks, transcripts and runs
.venv/bin/python -m pytest -q -m "not docker"
# the same on one worker per CPU (pytest-xdist, in the dev extra)
.venv/bin/python -m pytest -q -m "not docker" -n auto
# grading-isolation probes, the bench's sandbox tests and the fresh-agent wrappers (needs Docker)
.venv/bin/python -m pytest -q -m docker
# ruff with the configuration in pyproject.toml (make lint)
.venv/bin/ruff check src tests scripts paper
```

In a container without a Docker daemon and with the base snapshots built, the offline suite ended at `69dc011`
(2026-12-23) with `2474 passed, 12 skipped`, in 81 s with `-n auto` on 4 CPUs (D108), and at `086dc46` with
`1960 passed, 12 skipped, 4 deselected`, in 223 s on one process and 73 s with `-n auto` on 4 CPUs (with `-n auto`,
pytest's last line leaves out the deselected tests). Without a daemon, `tests/test_sandbox_isolation.py` is skipped
whole at collection (one of the 12 skips), and the other 4 Docker tests are deselected. With a daemon running, that
file's 19 Docker tests are collected and deselected with the other 4, so the same suite reports 11 skipped and 23
deselected. `-m docker` selects those 23 tests: the 22 of 2026-12-15 passed that day (D87), and the bench's smoke test
(D101) has not run against a daemon. Of the 11 skips, 9 tests need the git-ignored natural data (`data/natural/`),
which is not published, and 2 need files kept outside the repository where the natural arm was built. At `69dc011`,
24 more skip until the base snapshots are built (8 of them CMA-v2's probe tests), and 16 more in a shallow clone
(`git clone --depth 1`): 15 that read the git history, and one that needs the revision before the natural arm.
Without `pdflatex`, 10 more skip: the 8 tests of `tests/test_make_figures.py` and 2 of
`tests/test_natural_template.py`. `.venv/bin/python -m pytest --collect-only -q` lists every test only with a
reachable Docker daemon.

## Tasks, grading and runs

```bash
# rebuild every base snapshot from its pinned commit
for t in CS-01 CS-02 CS-03 CS-04; do .venv/bin/tracecontract snapshot tasks/$t; done
```

```bash
# the base against the session's own record: exit 0 passed, 1 a check failed, 2 incomplete
# (for example, no snapshot built); --write records it
.venv/bin/tracecontract reconstruction-check tasks/CS-01
```

```bash
# the records against their hashes: exit 1 if the snapshot, or a verifier's test files or check list, differ from
# the recorded hashes; exit 0 otherwise, also when the snapshot is not built
.venv/bin/tracecontract validate-task tasks/CS-01
```

```bash
# the acceptance gate: what blocks the task (exit 1); changes nothing
.venv/bin/tracecontract accept-task tasks/CS-01 --dry-run
```

```bash
# needs Docker
.venv/bin/tracecontract grade tasks/CS-01 full_audited CS-01-pre-correction
```

```bash
# needs Docker
.venv/bin/python scripts/preflight_final_run.py tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 \
  --run-id my-run --repeats 3 --pilot \
  --conditions initial_plain initial_audited full_plain full_audited llm_freeform repo_tests
```

```bash
# needs Docker
.venv/bin/tracecontract evaluate tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 \
  --run-id my-run --repeats 3 --pilot \
  --conditions initial_plain initial_audited full_plain full_audited llm_freeform repo_tests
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
# --reporting-rules auto (the default): the v0.8 reporting rules for a run graded with
# harness 0.3.4 or later, the pilot's analysis otherwise
.venv/bin/tracecontract analyze results/runs/my-run --allow-proposed-labels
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
d=$(mktemp -d) && cp -r results/runs/fresh-v1 "$d/fresh-v1"
ex=$(for t in CS-01 CS-02 CS-03 CS-04; do
  echo --sensitivity-exclusions data/fresh/fresh-v1/audit_$t.json; done)
.venv/bin/tracecontract analyze "$d/fresh-v1" --allow-proposed-labels $ex
.venv/bin/tracecontract report "$d/fresh-v1" --out "$d/fresh-v1/report.html"
cmp "$d/fresh-v1/analysis.md" results/runs/fresh-v1/analysis.md
cmp "$d/fresh-v1/report.html" results/runs/fresh-v1/report.html
```

`analysis.md` and `report.html` come out byte for byte. `analysis.json` differs only in the git revision and code
hashes it records; `analysis_sensitivity.json` also in the sha256 of `analysis.json` that it records
(`primary_analysis_sha256`), and `analysis_sensitivity.md` only in that hash, which it names. Without the four
`--sensitivity-exclusions` files, the report states that its sensitivity view was not computed with the current
`analysis.json`.

```bash
# pilot-v0.3.3's frozen files and inputs unchanged, its analysis and report regenerated byte for
# byte, and the records frozen after it unchanged (needs the four snapshots and the full history)
.venv/bin/python -I scripts/verify_frozen_inputs.py
```

The frozen-input check compares against the commit `c5ede4c` and regenerates the analysis and report in a temporary
copy of the run directory; it is run at the end of every phase. It exempts two things only: the git revision that
`analysis.json` records, and analysis code that changed since the run, as long as the analysis and report regenerate
byte for byte. Nothing else is exempt: the rule-based triage proposals of the four tasks are kept in the sidecars
`tasks/<id>/triage.json`, and the provenance records are back to their bytes at `c5ede4c` (D52). Its check (g)
compares the records frozen after `c5ede4c` with the release-audit commit `035d227` (where D95 audited the
release's records; once the tag `v0.1.0` exists, `RELEASE_REV` in the script may name it): no file that it holds
under a run directory of `results/runs/`, `results/analyses/`, `tasks/CS-0*/`, `data/controlled/` or
`experiments/prompts/` (apart from the templates' READMEs) may change or go, new files are counted, and every input
sha256 that `fresh-v1` and `pilot-v0.3.5-regrade` record must still hold, with the same exemption for analysis code.
Without the history it does not run: it exits 2 and says how to fetch it.

```bash
# the exploratory re-analysis of pilot-v0.3.3 and its planning simulation (D49), regenerated
# into a temporary directory and compared with the committed files;
# 64 to 75 seconds at 086dc46 on 4 CPUs (three runs)
.venv/bin/python scripts/check_exploratory_reanalysis.py
```

The check runs the functions of `scripts/exploratory_reanalysis.py`, which it leaves unchanged: the committed analysis
records the sha256 of that script, so an edit would make the analysis differ from any regeneration. It writes no
tracked file; `--no-simulation` reads the committed simulation instead of running it, and `--out <new directory>`
keeps the regeneration. *The re-analysis is post hoc, exploratory (not pre-specified), and each of its tables says
so.* The script itself rewrites its outputs in place: `results/analyses/pilot-v0.3.3-exploratory/`,
`paper/generated/exploratory/` and `paper/evidence_ledger_exploratory.md`. Its `analysis.json` then records the
current git revision, and `planning_simulation.json` the Python version that ran it, so
`git checkout -- results/analyses/pilot-v0.3.3-exploratory/` restores them; do this before
`paper/make_tables.py --pilot-numbers`, whose ledger records the sha256 of both files. The script's own `--out` moves
only the three analysis files: the tables and the ledger are still written in place, the ledger then names the other
directory, and with `--no-simulation` as well the five planning tables are deleted, since no simulation is found
there; `git checkout -- paper/evidence_ledger_exploratory.md paper/generated/exploratory/` restores them.

```bash
# CMA-v2 (D85): its analysis, E1 and E2 rebuild from the records byte for byte, its probe modules
# to their recorded hashes, and the 77 sha256 values of manifest.json and prereg_lock.json hold
.venv/bin/python scripts/cma_v2_extension.py regenerate --check
# the task cards (docs/task_cards/) and the training selection, rebuilt and compared; neither writes
.venv/bin/tracecontract task-card tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 --check
.venv/bin/python scripts/build_training_selection.py --check
# the data manifests (data/manifests/), rewritten in place: git status must stay empty
.venv/bin/python scripts/build_manifests.py
# the natural prompt templates (the recorded sources of their values are git-ignored: reported)
.venv/bin/python scripts/check_natural_prompts.py summary --allow-missing-sources
```

## The paper's numbers, tables and figures

```bash
# the construction pilot's tables, frozen at c5ede4c
.venv/bin/python paper/make_tables.py results/runs/pilot-v0.3.3 \
  --compare results/runs/pilot-v0.3.2 results/runs/pilot-v0.3.1 results/runs/pilot-v0.3 \
  results/runs/pilot-v0.2 results/runs/pilot-v0.2-h2
# the lead result, the re-grade and the natural screening
.venv/bin/python paper/make_tables.py --fresh results/runs/fresh-v1 \
  --regrade results/runs/pilot-v0.3.5-regrade --natural
# the construction pilot's numbers
.venv/bin/python paper/make_tables.py --pilot-numbers results/runs/pilot-v0.3.3
# design constants and the protocol amendments (needs the full history)
.venv/bin/python paper/make_tables.py --design
# the natural case studies
.venv/bin/python paper/make_tables.py --natural-run results/runs/natural-pr-v1
# Appendix J, the label audit CMA-v2 (D85)
.venv/bin/python paper/make_tables.py --common-mode results/analyses/mutation-audit-v2
# Figures 1 and 2 (needs pdflatex with TikZ)
.venv/bin/python paper/make_figures.py results/runs/fresh-v1
# every number in the text is a generated macro
.venv/bin/python paper/check_numbers.py
# the abstract's length without TeX markup (at most 1,900 characters)
.venv/bin/python scripts/check_abstract.py
```

```bash
cd paper && latexmk -pdf main.tex
```

The first command writes the construction pilot's tables, frozen at `c5ede4c`, to `paper/generated/*.tex` and
`paper/evidence_ledger.md`. Every other mode writes its own directory under `paper/generated/` and its own ledger
(`paper/evidence_ledger_*.md`) and leaves the rest untouched; each regenerates the committed files byte for byte, so
`git status` stays empty. [`paper/README.md`](../paper/README.md) documents every mode and the rules for numbers. *The
label audit that `--common-mode` reads, CMA-v2, is post hoc, exploratory (not pre-specified).*

The PDF of release `v0.1.0`, [`paper/TraceContract-v0.1.0.pdf`](../paper/TraceContract-v0.1.0.pdf), was built
from the tracked files under `paper/` at that release, with TeX Live 2023 from Ubuntu 24.04's packages
(texlive-base 2023.20240207-1, texlive-binaries 2023.20230311.66589-9build3; the PDF's banner reads "TeX Live
2023/Debian"; pdfTeX 1.40.25, Biber 2.19) and the date fixed to 2026-12-23 00:00 UTC, so that the build does not
stamp its own time (D94, D96). Two such builds, in different directories, gave the same bytes; another TeX Live, or
another packaging of TeX Live 2023, was not tried. To rebuild it from the committed files and compare (once the tag
exists, `git archive v0.1.0 paper` gives the release's files; `make check` runs the same build, step `pdf`):

```bash
d=$(mktemp -d) && git archive HEAD paper | tar -x -C "$d" && cd "$d/paper"
SOURCE_DATE_EPOCH=1797984000 FORCE_SOURCE_DATE=1 latexmk -pdf main.tex && sha256sum main.pdf
# the sha256 of paper/TraceContract-v0.1.0.pdf:
# ae41ef7d67a9b12489cca2d2115015ec5dfc472e7465183308a435d630ed68bc
```

## Inspect a candidate, check the Harbor export, build attempts

To write one candidate's final file state to a directory without running any code (reviewers label from the blinded
packet and use this only after their labels are merged):

```bash
.venv/bin/tracecontract materialize tasks/CS-01 CS-01-pre-correction --out /tmp/review-CS-01-pre
```

To re-check the Harbor export on the synthetic fixture task (needs Docker), with Harbor 0.25.0 in its own
environment:

```bash
uv venv /tmp/harbor-venv && uv pip install --python /tmp/harbor-venv/bin/python harbor==0.25.0
CONTROL_REV=c5ede4c HARBOR=/tmp/harbor-venv/bin/harbor scripts/harbor_validate.sh
```

It runs the oracle, wrong-candidate, no-op and two reward-planting probe trials, and, with `CONTROL_REV`, both probes
again under the exporter of `c5ede4c`. It rewrites the recorded outputs in
`results/harbor_validation/tc-harbor-export-0.3.0/`: `summary.json` comes out byte for byte, and the trial files
differ only in their ids and timestamps. Without `CONTROL_REV` it drops the recorded control trials.
`git checkout -- results/harbor_validation` restores the recorded files.

The tools that built and audited the 80 attempts of `fresh-v1` (protocol §15.4, §16.2; D56, D57): a workspace, the
registration of an attempt, and its audit.

```bash
# a workspace for instruction u1, with the recorded path substitution
.venv/bin/python scripts/make_agent_workspace.py tasks/CS-01 --role fresh --variant u1 \
  --image <the task's sandbox image> --root <directory outside the repository> \
  --name CS-01-fresh-A-u1-1
# the registration of an attempt; task.json is never changed
.venv/bin/tracecontract add-stratum-candidate tasks/CS-01 fresh-v1 CS-01-fresh-A-u1-1 \
  --state-dir <workspace>/repo --origin fresh_attempt --attempt-record <attempt.json>
# the audit: everything outside the attempt's workspace is forbidden
.venv/bin/python scripts/strict_reaudit.py --fresh <attempts.json> \
  --transcripts <transcript directory> --report <report.json>
```

## What regenerates, and what is published

Model-generated artifacts (sessions, contracts, tests, candidates, label proposals, checks and mappings) are recorded
in the repository. The prompts that produced them are in `experiments/prompts/`, with the author's messages and
session paths redacted. The controlled sessions' own transcripts are committed in sanitised form
(`data/controlled/transcripts/`); the transcripts of the other agents, the generators and the fresh attempts among
them, are not published. Regenerating these artifacts is not bit-reproducible. From the recorded results, the
analyses, tables, figures, evidence ledgers, reports and run comparisons regenerate byte for byte, except what records
the current git revision and the hashes of the analysis code: `analysis.json` (with a sensitivity view's
`analysis_sensitivity.json`, and the hash of `analysis.json` that its `analysis_sensitivity.md` names). The analysis
code has changed since the runs without changing any output (D46 records the first such change, to `schemas.py`).
`scripts/verify_frozen_inputs.py` checks the analysis and report of `pilot-v0.3.3`, and the frozen inputs, at the end
of every phase. Re-grading reproduces outcomes, not bytes: results carry timestamps and durations, and tests have time
limits. The natural run publishes only identifiers, hashes, counts and outcomes (`results/runs/natural-pr-v1`); its
tasks, with their pseudonymised threads, stay in the git-ignored `data/natural/`, and its raw results are git-ignored
too, so it can be neither re-graded nor re-analysed from the release. Its tables regenerate from the published
`analysis.json`. The natural arm's screening and download records (`data/manifests/`) also hold the commented files'
paths, 120 checked model-written paraphrases of qualifying review comments, and the URLs of the 63 repositories of
stage S9 with the pull-request refs fetched there (owners that act in AIDev masked as `{owner}`); the URLs stay, as
public provenance (D84; `docs/data_card.md`, Personal information). Every number in the paper's generated tables and
macros has an entry in an evidence ledger (`paper/evidence_ledger*.md`) with its source file.

Before each push, the scan with the private markers and the natural checks is run as a manual step, not as a git hook
(`-I`, since the AIDev parquet files are third-party data):

```bash
.venv/bin/python -I scripts/scan_tracked_files.py \
  --private-markers <file kept outside the repository> \
  --aidev-logins <AIDev directory> --natural-texts data/natural/tasks
```

It checks the working tree and every file version in the commits the push would send for credentials, session-local
paths, e-mail addresses and the private markers (decision log D44). With `--aidev-logins` it also checks for the 119
logins and names tied to the pull requests of the first S9 sample (not the extension's; D66), loaded in memory from
the AIDev files, and for @handles in files under `tasks/` and `data/` (D48, D52). With `--natural-texts` (since D69)
it also checks for the natural tasks' thread texts, their repositories' names and owners, and the upstream code lines
of their candidates, verifiers and base snapshots, and for @handles under `results/` and `experiments/` (protocol
§17.4); `--screening-texts <file.jsonl>` (the S9 and S9x sample texts, kept outside the repository) adds the texts of
every sampled comment. `make check` runs the generic rules only, with `--since 035d227`: the working tree and the
commits since the release-audit commit. An unknown or misspelled option is a usage error (exit status 2), never a
narrower scan. The commits after D86 (`f636f94` onwards) were pushed after a scan with the generic rules only: the
private markers, the AIDev files and the natural data were not available to the build session, and their full scan
is the author's step ([`RELEASING.md`](../RELEASING.md#the-full-scan-of-the-commits-after-d86)). Earlier commits
contain material that was later removed for privacy and rights reasons (decision log D44 to D46, D84); the author
decided to keep the history as it is (D93).
