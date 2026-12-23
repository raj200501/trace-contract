# Changelog

## v0.1.0 (2026-12-23)

The first release of TraceContract: the code, the task and run records of the study, and its manuscript.

* **Manuscript:** "When the First Request Is Not the Task: Verifiers of Session-Derived Coding Tasks and the
  Corrections They Miss", by Raj Kashikar (Cornell University), 88 pages, not peer reviewed and awaiting the author's
  own review: [`paper/TraceContract-v0.1.0.pdf`](paper/TraceContract-v0.1.0.pdf), built from this release's
  [`paper/`](paper/README.md); [`docs/reproduce.md`](docs/reproduce.md) says how to rebuild it and compare its sha256.
* **The study:** four controlled task families rebuilt from recorded agent sessions whose user turns, the corrections
  included, the study scripted (not natural user traffic), with their frozen verifiers and sandboxed grading; the run
  `fresh-v1` (80 fresh-agent attempts, 79 analysed) and its analysis, the lead result; the construction pilot; six
  natural pull-request-review case studies (`natural-pr-v1`), published as identifiers, hashes and outcomes only; and
  an audit of the labels' blind spots (CMA-v2). *That audit is post hoc, exploratory (not pre-specified).* The
  [README](README.md) gives the results and their caveats.
* **For reuse:** a bench that grades an outside verifier on the 79 analysed `fresh-v1` attempts, or scores outcomes
  graded elsewhere, beside a generated leaderboard of the published verifiers, with an export of its pool (optionally
  with blinded ids) and JSON Schemas of its files ([`docs/benchmark.md`](docs/benchmark.md)); the attempts as one flat
  table ([`data/fresh/fresh-v1/attempts_table.md`](data/fresh/fresh-v1/attempts_table.md)); a task card for each
  controlled task ([`docs/task_cards/`](docs/task_cards/README.md)); a guide to running the pipeline on other sessions
  ([`docs/your_own_sessions.md`](docs/your_own_sessions.md)); and a guide to the human review that the tasks still
  need ([`docs/human_review.md`](docs/human_review.md)). *Any score of the bench is
  post hoc, exploratory (not pre-specified).*
* **Checks:** `make check` lints the code, regenerates every generated file and record, rebuilds the PDF and runs the
  offline test suite, each step with the command that reruns it ([`docs/reproduce.md`](docs/reproduce.md)); a GitHub
  Actions workflow runs it once for each commit on `main` and each pull request; [`CONTRIBUTING.md`](CONTRIBUTING.md)
  gives the development loop and what must not change.
* **What it is:** an automated study, in which every label is a model proposal and no human label exists; by the
  study's procedure, every model-written artifact, the labels included, comes from one model family of one provider,
  which the release cannot confirm for several roles, since no record holds their model's identifier (paper
  Table 1); and the results describe four task families, not an effect beyond them.
* **AI assistance:** the software, the protocol, the decision log, the scenarios, the sessions, the contracts, the
  verifiers, the candidates, the label proposals, the internal reviews and the manuscript text were produced with an
  AI coding agent under the author's instructions; the author is responsible for the content (paper §9).
* **Records:** the protocol ([`experiments/protocol.md`](experiments/protocol.md)), the decision log
  ([`docs/decision_log.md`](docs/decision_log.md), D1 to D109) and the state of the study ([`STATUS.md`](STATUS.md)).
* **Licences and citation:** the code under the MIT licence ([`LICENSE`](LICENSE)); the data, documentation and text
  that the study created under CC BY 4.0 ([`LICENSE-DATA`](LICENSE-DATA)); third-party material under its own
  licence ([`THIRD_PARTY_LICENSES/`](THIRD_PARTY_LICENSES/README.md)). To cite: [`CITATION.cff`](CITATION.cff).
