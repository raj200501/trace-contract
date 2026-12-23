# Contributing

This repository holds a study's code, its frozen records and its manuscript. Most records must not change, because
other records cite them by sha256, and several checks fail when one does. This guide gives the development loop, what
must not change and what to do instead, the rules for new text, and how to add a check. The commands of the study
itself are in [`docs/reproduce.md`](docs/reproduce.md), and [`docs/README.md`](docs/README.md) indexes the
documentation and defines its terms.

## The development loop

```bash
# the virtual environment .venv and the four base snapshots (needs PyPI and github.com)
make setup
# ruff with the configuration in pyproject.toml
make lint
# every offline check without the test suite
make check-quick
# every offline check, the test suite included
make check
```

`make setup` creates `.venv` with uv (with `python3 -m venv` and pip where uv is missing), installs the package in
editable mode with both extras at the versions of `constraints.txt`, and builds the base snapshots of the four
controlled tasks. The install alone is:

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -c constraints.txt -e ".[dev,data]"
```

* `dev`: the test and lint tools: pytest, pytest-xdist (test runs on several workers) and ruff, pinned to 0.16.9,
  the version that the lint configuration is written for;
* `data`: duckdb, which reads the AIDev parquet files of the natural arm's screening, and pyarrow, with which two
  test modules write their parquet fixtures (tests/test_screen_aidev.py, tests/test_scan_natural.py).

`constraints.txt` pins every distribution of the environment in which the checks ran, and its header says when each
was installed; without `-c constraints.txt`, uv takes the newest versions that `pyproject.toml` allows. To move a pin,
change it, install again, run `make check` and update the dates in the header.

### Tests

```bash
# the offline suite
.venv/bin/python -m pytest -q -m "not docker"
# the same on one worker per CPU (pytest-xdist)
.venv/bin/python -m pytest -q -m "not docker" -n auto
# the Docker tests, with a running Docker daemon
.venv/bin/python -m pytest -q -m docker
```

`pyproject.toml` makes pytest strict: a marker that is not registered is an error (`--strict-markers`), a warning
fails the test that raises it (`filterwarnings = ["error"]`; an expected warning is filtered there by its message), an
expected failure that passes fails (`xfail_strict`), and the summary names every skip with its reason (`-ra`). The
markers are `docker`, registered in `pyproject.toml`, and `requires_history`, registered in `tests/conftest.py` for
the tests that read the git history, which skip in a shallow clone. The suite gives the same counts on several
workers as on one, and it leaves the working tree as it was; a new test keeps it so by writing only under `tmp_path`.
`make check` runs the suite with `-n auto` where pytest-xdist is installed.

The tests write under pytest's base temporary directory, and the commands refuse to write in some places
(`evaluate.private_location_problem`): a git work tree that does not ignore the path, where a file could be
committed, and the build environment's session and third-party data directories. Where the temporary directory lies
in one of them, `tests/conftest.py` stops the run before the first test with one line that gives the reason (exit
status 4), instead of letting dozens of tests fail with a refusal each; run the suite with `TMPDIR=/tmp` there.

### Lint

```bash
.venv/bin/ruff check src tests scripts paper
```

The rules in `[tool.ruff.lint]` look for defects: undefined names, closures over a loop variable, `subprocess.run`
without an explicit `check`, a blind or silent `except`, a file opened outside a `with` block. Style is left out. A
deliberate exception carries `# noqa: <rule> - <reason>` on its line, as in `# noqa: BLE001 - reported, not raised`.
The hash-locked files below are excluded, also when a file is named on the command line (`force-exclude`), so
`ruff check --fix` with this configuration leaves them alone. The workflow
[`.github/workflows/check.yml`](.github/workflows/check.yml) runs `make lint` for each commit on `main` and each pull
request, and `make check` runs ruff as its step `lint`, which skips, with the reason, where ruff is not installed.

## What must not change

### Frozen records

* `results/runs/`: every run, with its manifest, raw results, analysis and report;
* `results/analyses/`: every file of an analysis; a new analysis gets a new directory;
* `tasks/`: the controlled tasks, with their contracts, candidates, verifiers, labels and strata;
* `data/controlled/`: the controlled sessions;
* `experiments/prompts/`: the prompts of the model-written artifacts; only the README files of its subdirectories,
  which describe the templates, may change;
* `paper/sections/abstract.tex`: whether the abstract may change is an item of the author's checklist in
  [`paper/README.md`](paper/README.md).

`scripts/verify_frozen_inputs.py` (step `frozen-inputs`) compares the records with the frozen commit `c5ede4c` and the
release-audit commit `035d227`; new files are counted, not refused. The entry "Frozen and hash-locked paths" of the
glossary ([Terms of the records](docs/README.md#terms-of-the-records)) says what freezes each record. The files under
`paper/generated/` change only when their generators (`paper/make_tables.py`, `paper/make_figures.py`) run, and a
second run must give the same bytes (steps `tables-*`, `figures` and `tree-generated`). The step `pdf` rebuilds the
release PDF from `paper/` at `HEAD` and compares it with the sha256 recorded for
[`paper/TraceContract-v0.1.0.pdf`](paper/TraceContract-v0.1.0.pdf): a committed change to what the PDF is built from
fails it until the PDF is rebuilt and its sha256 recorded again, as [`RELEASING.md`](RELEASING.md) describes.

### Append-only files

`docs/decision_log.md` and `experiments/protocol.md` are only ever extended at the end: check (c) of
`scripts/verify_frozen_inputs.py` requires each, as it was at `c5ede4c`, to be a byte prefix of the current file. A
correction is a new entry, or a new amendment, that says what it corrects; earlier text stays as written. The decision
log records every decision, deviation, correction and run.

### Code locks

Four records hold the sha256 of code, so the bytes of that code are part of the record. Ruff never lints the files of
the first, the second and the fourth lock below (`extend-exclude` in `pyproject.toml`), and
[`tests/test_code_locks.py`](tests/test_code_locks.py) fails when one of them is missing from that list. The training
selection allows an edit that keeps its outputs, so its files are linted.

| Lock | Files | sha256 recorded in | An edit fails | Instead |
| --- | --- | --- | --- | --- |
| CMA-v2 (D85) | `scripts/mutation_probe.py`, `scripts/mutation_audit_analysis.py`, `tests/test_mutation_probe.py` | `code_sha256` of `results/analyses/mutation-audit-v2/manifest.json` and of `prereg_lock.json` beside it | `scripts/cma_v2_extension.py regenerate --check` (step `cma-v2`) and `tests/test_cma_v2_recorded_hashes.py` | a new versioned script that imports the locked modules and writes to a new directory, as `scripts/cma_v2_extension.py` does (`ext-dx-fresh/` and `ext-e2/` beside the records) |
| The exploratory re-analysis of `pilot-v0.3.3` (D49) | `scripts/exploratory_reanalysis.py` | `meta.inputs_sha256` of `results/analyses/pilot-v0.3.3-exploratory/analysis.json` | `scripts/check_exploratory_reanalysis.py` (step `exploratory`) and `test_recorded_analysis_is_current` in `tests/test_exploratory_reanalysis.py` | a separate script that imports its functions, as the check does; a changed analysis is a new versioned script with a new output directory |
| The training selection | `scripts/build_training_selection.py` and the package modules that importing the analysis loads: `src/tracecontract/__init__.py`, `analysis.py`, `metrics.py`, `patches.py`, `schemas.py`, `stats.py`, `store.py` and `strata.py` | `code_revision.selection_files_sha256` of `results/analyses/fresh-v1-training-selection/selection_manifest.json` | nothing while the outputs regenerate: `scripts/build_training_selection.py --check` (step `training-selection`) prints an info line for each changed file and passes; it fails when an output byte changes, or the set of files (a module newly imported, or no longer imported) | nothing for an edit that keeps the outputs; a different selection is a new config with a new output directory |
| The fixture task FX-01 | `tests/fixtures/harbor_fx01/` | the `spec.json` of its frozen verifier (`tasks/FX-01/verifiers/v1/`), which records the sha256 of the verifier's tests; each candidate records the sha256 of its patch | `tests/test_smoke_natural_images.py` at collection, which stops the whole suite ("the tests changed since the verifier was frozen"), and the export tests of `tests/test_harbor_export.py` | a new fixture directory under `tests/fixtures/`, or a new verifier beside `v1` |

The sandbox harness, `src/tracecontract/sandbox/harness/`, is not hashed by a record, but its bytes are tied to a
version: it is copied into the verifier images and the export bundles, and every result records the version of the
harness that graded it (`tc-harness/0.3.5`, `HARNESS_VERSION` in `sandbox/docker_runner.py` and in
`harness/tc_runner.py`). A change to it is a new harness version, never an edit under the old one. Ruff lints it with
the two rules that its comments and its explicitly closed files would trip (RUF100, SIM115) turned off, so that no
finding asks for an edit.

## Writing

* Markdown prose wraps at 118 characters; tables and code blocks are exempt, and an inline code span is never split
  across lines. Tests check this for several documents, for example `tests/test_readme_figures.py`.
* New files name no model, provider or agent product: the records say "the build session" and "configurations A and
  B" (the glossary of `docs/README.md`). Two existing file names, of an ingestion module and of a fixture, are kept
  as they are.
* Every number in prose comes from a recorded file or a generator. Where a test ties a document's numbers to the
  records, as `tests/test_readme_figures.py` does for the README, a new number gets such a test.
* Results are worded without verdict words (the list is in `tests/test_readme_figures.py`), and every label is a
  model proposal. A post hoc analysis is labelled with an italic sentence of its own:
  *Post hoc, exploratory (not pre-specified).*

## Adding a check

[`scripts/check_all.py`](scripts/check_all.py) runs every offline check in the order of its list `STEPS`, the one
place to add one:

1. Write the check as a command that exits 0 when it passes and writes no tracked file, such as a `--check` mode
   that regenerates into a temporary directory and compares (`scripts/build_training_selection.py --check`). A
   generator that rewrites its files in place goes before a tree step (`tree-generated`, `tree-records`), which fails
   if any file changed.
2. Add a `Step`: its `name`; its `command`, run from the repository root, where `PY` stands for this Python and `TC`
   for the `tracecontract` command beside it; its `needs` beyond Python (`git`, `history`, `release`, `release-tex`,
   `release-biber`, `ruff`, or a program on `PATH`), so that it skips with the reason where one is missing; and
   `full=True` only if `--quick` should leave it out.
3. Name it in the list of steps in [`docs/reproduce.md`](docs/reproduce.md#check-everything) and in the docstring of
   `scripts/check_all.py`, and test it in `tests/test_check_all.py`.

`.venv/bin/python scripts/check_all.py --list` prints the steps with their commands, and `--only <name>` runs one.
