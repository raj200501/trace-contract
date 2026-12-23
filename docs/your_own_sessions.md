# Your own sessions: what the package runs, and what needs an agent or a person

This page is for a reader who wants to apply the pipeline to coding-agent sessions of their own. It says which steps
the `tracecontract` command runs, which need a model agent or a person, and where the study's prompts are. It then
walks through the steps that run offline, on the synthetic fixture transcript
`tests/fixtures/claude_code_session.jsonl` and on the recorded task CS-04, with the commands as they were run and
their output. `tests/test_your_own_sessions_doc.py` runs every command of the walk-through again and compares its
output with the output shown here.

Three things to know first:

* **The package calls no model.** Every model-written artifact of the study (requirement proposals, verifier tests,
  their revisions after the audit, development attacks and alternatives, held-out candidates, reference checks, the
  second labeler's tests) was written by model agents that ran outside the package, with the prompts in
  [`experiments/prompts/`](../experiments/prompts/README.md). The package prepares their inputs, checks and records
  their outputs, grades candidates and analyses the results.
* **No command turns an arbitrary transcript into a task directory.** The four controlled tasks were compiled by
  `scripts/compile_controlled.py`, which reads the directories of the machine they were built on, and the natural
  PR-review tasks by `tracecontract compile-pr-task`, which reads only the natural arm's screened pull requests. For a
  session of your own, that step is work to do by hand or by adapting the first script (see step 3 below).
* **Grading needs Docker**, and building a task's base snapshot needs network access to its pinned repository the
  first time.

## The steps

The steps are in the order in which a task is built. *Automated* means that a `tracecontract` command does the whole
step. In the other steps, a model agent or a person writes the content, and a command checks and records it.

1. **Parse the transcript** (automated). `tracecontract ingest TRANSCRIPT` reads a JSONL transcript in the format of
   the fixture and prints its events by kind and its user prompts; `--out FILE` writes the session record.
2. **Find the correction** (automated proposal; a person decides). `tracecontract triage TRANSCRIPT` flags the later
   user prompts that contain correction cues (`rule:v1`, high recall, not ground truth). Which turn is the correction,
   and whether the session can become a task, is a person's decision.
3. **Compile a task directory** (no command for an arbitrary session). A task directory holds the task manifest, the
   provenance record, the record of the base snapshot, the reference contract, candidates made from the workspace
   states captured during the session, and the reconstruction check; the docstring of `src/tracecontract/tasks.py`
   describes the layout. Its function `compile_controlled_task` built the controlled tasks from a scenario (the
   repository, the commit and the registered user turns), the workspace states after the first request and at the
   end, a record of the workspace and the study's reference proposals. A session of your own needs the same material:
   the repository and the commit at which the session started, the workspace state at the end (and after the first
   request, for a pre-correction candidate), the user turns to register, the proposals of a reference contract, the
   environment's package pins, and the transcript sanitised as `scripts/compile_controlled.py` sanitises it.
4. **Build the base snapshot** (automated). `tracecontract snapshot TASK_DIR` fetches the pinned commit (network
   access the first time, then a cache under `~/.cache/tracecontract`) and builds the base snapshot that the task
   records.
5. **Propose requirements** (a model agent or a person). `tracecontract render-session TASK_DIR --out FILE` renders
   the whole session, for the correction-aware contract; with `--first-prompt-only` it renders the first request
   only, for the initial-request-only contract. The proposer writes the requirements as JSON from that text.
6. **Check and record a contract** (automated). `tracecontract check-proposals SESSION PROPOSALS` prints what would
   be rejected and writes nothing;
   `tracecontract make-contract TASK_DIR --variant VARIANT --proposals FILE --proposer NAME` records the contract. An
   explicit requirement needs a quote that is found in the session.
7. **Write the verifier tests** (a model agent or a person). `tracecontract export-gen-workspace TASK_DIR --out DIR`
   makes an isolated workspace with a copy of the base snapshot and only the task material that its flags select
   (`--contract`, `--with-session`, `--with-first-prompt`, `--with-reference-patch`, `--with-reference-tests`).
8. **Lint and record the verifier** (automated). `tracecontract lint-tests DIR` checks the rules of process-separated
   tests; `tracecontract build-verifier TASK_DIR VERIFIER_ID --condition CONDITION` records the verifier, a generated
   one only with a complete generation record (`--dry-run` builds and lints without recording anything).
9. **Audit** (automated run; the revision is an agent's or a person's). `tracecontract audit TASK_DIR VERIFIER_ID`
   runs the predefined audit `audit:v1` on development candidates only and prints its findings; it needs Docker. The
   audit never edits tests: the generator revises them, and `build-verifier` and `audit --record` record the loop. The
   development attacks and alternatives that the audit grades are written by model agents too.
10. **Freeze** (automated). `tracecontract freeze TASK_DIR VERIFIER_ID`, before any final evaluation.
11. **Register candidates** (automated; the candidates themselves come from agents).
    `tracecontract add-candidate TASK_DIR CANDIDATE_ID --origin ORIGIN --split SPLIT --produced-by WHO` with
    `--state-dir DIR` or `--patch-file FILE` (read as UTF-8 with its carriage returns kept; a file whose every line
    ends in CRLF or CR is read back to LF), and `tracecontract add-stratum-candidate` for a stratum such as the
    fresh-agent attempts.
12. **Grade** (automated; Docker). `tracecontract grade TASK_DIR VERIFIER_ID CANDIDATE_ID` grades one candidate,
    `tracecontract evaluate` a whole run, and `tracecontract bench` an outside verifier on the published pool
    ([`docs/benchmark.md`](benchmark.md)).
13. **Labels** (proposals automated; the labels are a person's). `scripts/propose_labels.py` proposes each evaluation
    candidate's label by the pre-specified rule D19: it grades the candidate with the reference checks and the
    repository's own tests (Docker) and combines the two with the intent recorded when the candidate was built. The
    reference checks are tests that model agents wrote and reviewed. Human labels are made blind from
    `tracecontract review-packet` and merged by `tracecontract merge-reviews`; none exists yet
    ([`docs/human_review.md`](human_review.md)).
14. **Analyse and report** (automated). `tracecontract analyze RUN_DIR` and `tracecontract report RUN_DIR --out FILE`.
15. **Accept the task** (automated gate; the reviews that it needs are a person's).
    `tracecontract accept-task TASK_DIR` sets the task's status to `accepted` only if the gate passes; `--dry-run`
    only reports. The gate needs a provenance record found eligible, which no command sets, and human reviews of the
    reference requirements ([`docs/human_review.md`](human_review.md)).

## Where the prompts are

[`experiments/prompts/`](../experiments/prompts/README.md) holds the prompts as they were run, and the frozen-input
check refuses any change to the files it held at the frozen revision.

* `workflows/tracecontract-generate__*.js`, one script per run: `CONTRACT_PROMPT` (requirement proposals), `TESTGEN`
  (the tests of C1, C3 and B2), `ATTACK` and `ALT` (development attacks and alternatives), `AUDIT_RUN` and `REVISE`
  (the audit loop).
* `workflows/tracecontract-heldout__*.js`: `genPrompt` (held-out alternatives and near misses, reference checks, and
  the mappers of the recovered contracts' requirements to the reference contract), `checkPrompt` (an independent
  check of each held-out candidate's construction claim) and `reviewPrompt` and `fixPrompt` (the reviews and fixes
  of the reference checks).
* `agent_prompts.jsonl`: the prompt of every standalone agent, the controlled-session agents among them.
* `natural/`: the natural arm's templates, which `scripts/check_natural_prompts.py render` fills in and hashes for one
  agent ([`experiments/prompts/natural/README.md`](../experiments/prompts/natural/README.md)).

The workflow scripts name the paths of the machine they ran on. To use a prompt for your own sessions, copy it into a
new file and adapt it there; a new prompt goes in a new file, and the frozen ones stay as they are.

## Walk-through on the fixture transcript

The commands run from the repository root, in the environment that the README's quick start installs. `W` is a
scratch directory outside the repository. The output is shown as printed; `...` marks lines left out.

Parse the transcript and write the session record:

```bash
W=$(mktemp -d)
.venv/bin/tracecontract ingest tests/fixtures/claude_code_session.jsonl --out "$W/session.json"
```

```json
{
  "events": 13,
  "kinds": {
    "assistant_text": 2,
    "assistant_thinking": 1,
    "metadata": 1,
    "system_injected": 2,
    "tool_call": 2,
    "tool_result": 2,
    "user_interrupt": 1,
    "user_prompt": 2
  },
  "session_id": "fixture-0001",
  "trace_sha256": "89802d94ca50e0a7ed574ea4fc77fab74293301cd60899d913222a88ffa04b81",
  "user_prompts": [
    "fixture-0001/L000002.00",
    "fixture-0001/L000010.00"
  ]
}
```

The two `system_injected` entries are a harness reminder and a slash command, and the interrupt is the harness's
marker of an interrupted request; none of them counts as a user prompt. An event id gives the line of the transcript
and the block within it: `fixture-0001/L000010.00` is the first block of line 10. Then look for corrections:

```bash
.venv/bin/tracecontract triage tests/fixtures/claude_code_session.jsonl
```

```json
{
  "correction_proposals": [
    [
      "fixture-0001/L000010.00",
      [
        "actually",
        "don't",
        "keep",
        "must"
      ]
    ]
  ],
  "note": "rule-based proposals (high recall); not ground truth",
  "session_id": "fixture-0001"
}
```

The second user prompt (line 10) is proposed, with the cue words it contains. Requirement proposals are the next
step's input; the four below were written for this page, as a proposer would write them from the rendered session,
and are not a recorded proposal. The third quotes the session loosely on purpose:

```bash
cat > "$W/proposals.json" <<'EOF'
[
  {"req_id": "R-verbose", "kind": "change", "status": "explicit", "introduced_at": "fixture-0001/L000002.00",
   "statement": "A --verbose flag makes the CLI print each file it processes.",
   "evidence": [{"event_id": "fixture-0001/L000002.00",
                 "quote": "add a `--verbose` flag to the CLI so it prints each file it processes"}]},
  {"req_id": "R-default", "kind": "invariant", "status": "explicit", "introduced_at": "fixture-0001/L000010.00",
   "statement": "Without --verbose, the output is what it was before the change.",
   "evidence": [{"event_id": "fixture-0001/L000010.00", "quote": "don't change the default output"}]},
  {"req_id": "R-short-flag", "kind": "change", "status": "explicit", "introduced_at": "fixture-0001/L000010.00",
   "statement": "-v is the short form of --verbose.",
   "evidence": [{"event_id": "fixture-0001/L000010.00", "quote": "keep -v as the short form"}]},
  {"req_id": "R-quiet", "kind": "invariant", "status": "explicit", "introduced_at": "fixture-0001/L000010.00",
   "statement": "In quiet mode the CLI prints nothing.",
   "evidence": [{"event_id": "fixture-0001/L000010.00", "quote": "the quiet mode must still print nothing"}]}
]
EOF
```

Check them against the session, as `make-contract` would; nothing is written:

```bash
.venv/bin/tracecontract check-proposals "$W/session.json" "$W/proposals.json" --variant full_session \
  --proposer example; echo "exit $?"
```

```text
{
  "correction_event_ids": [],
  "errors": [],
  "n_active": 3,
  "n_requirements": 3,
  "natural_pr_review_rules": false,
  "rejected_proposals": [
    {
      "proposal": {
        "evidence": [
          {
            "event_id": "fixture-0001/L000010.00",
            "quote": "keep -v as the short form"
          }
        ],
        "introduced_at": "fixture-0001/L000010.00",
        "kind": "change",
        "req_id": "R-short-flag",
        "statement": "-v is the short form of --verbose.",
        "status": "explicit"
      },
      "reason": "explicit requirement without supported evidence"
    }
  ],
  "variant": "full_session",
  "warnings": [
    "R-short-flag: unsupported evidence dropped: ['fixture-0001/L000010.00: quote not found in event text']"
  ],
  "written": false
}
exit 1
```

The loose quote is not in the session, so the explicit requirement is rejected and the command exits 1. With the
session's own words as the quote, ``keep `-v` working as the short form``, all four pass and it exits 0. A proposal
whose quotes are not found in the session but that gives a `rationale` is kept as an inferred requirement instead,
with a warning.

The fixture has no task directory, so the walk-through goes on with a recorded task.

## Sessions whose corrections arrive as harness messages

In the controlled sessions the corrections reached the agent as harness messages, so a plain parse reads them as
`system_injected` and finds no correction. The commands say so:

```bash
.venv/bin/tracecontract triage data/controlled/transcripts/CS-04.jsonl --population controlled
```

```json
{
  "correction_proposals": [],
  "note": "rule-based proposals (high recall); not ground truth",
  "session_id": "CS-04-session",
  "warnings": [
    "no correction proposal: corrections are looked for in the user prompts after the first; 2 user-role entries were read as harness text (system_injected), not as user prompts. If the session's later user turns were delivered through the harness, as the controlled sessions' corrections were, pass --task tasks/<id>: the task's registered scripted turns are then read as user prompts"
  ]
}
```

With `--task`, both `ingest` and `triage` read the user turns that the task's `task.json` registers
(`scripted_turns`) as user prompts, as `scripts/triage_controlled.py` does, and compare the transcript with the trace
sha256 that the task's provenance record holds:

```bash
.venv/bin/tracecontract triage data/controlled/transcripts/CS-04.jsonl --population controlled --task tasks/CS-04
```

```json
{
  "correction_proposals": [
    [
      "CS-04-session/L000107.00",
      [
        "keep",
        "rather than"
      ]
    ]
  ],
  "note": "rule-based proposals (high recall); not ground truth",
  "session_id": "CS-04-session",
  "task": {
    "scripted_turns_found": 2,
    "scripted_turns_registered": 2,
    "task_id": "CS-04",
    "transcript_matches_task": true
  }
}
```

This is the correction event that the task's triage sidecar records (`tasks/CS-04/triage.json`). A transcript that is
not the task's session gets a warning, and so does a registered turn that is not among its user turns. For a session
of your own, `--task` works only with a task directory that registers the turns; without one, the warning says how
many user-role entries were read as harness text.

## Steps on a recorded task that run offline

Render the session as the proposer of the initial-request-only contract sees it:

```bash
.venv/bin/tracecontract render-session tasks/CS-04 --first-prompt-only --out "$W/initial_only.txt"
```

```text
{
  "chars": 681,
...
}
```

Without `--first-prompt-only`, the render holds the whole session (46,223 characters for CS-04), with the correction
`CS-04-session/L000107.00` as a user turn, since `render-session` reads the task's registered turns. Lint a verifier's
tests and see what the acceptance gate still needs:

```bash
.venv/bin/tracecontract lint-tests tasks/CS-04/verifiers/full_plain/tests; echo "exit $?"
```

```text
{
  "issues": [],
  "ok": true
}
exit 0
```

```bash
.venv/bin/tracecontract accept-task tasks/CS-04 --dry-run; echo "exit $?"
```

```text
{
  "accepted": false,
  "dry_run": true,
  "passed": false,
  "previous_status": "pending_review",
  "provenance_eligibility": "pending_review",
  "reasons": [
    "provenance: eligibility is 'pending_review'; a reviewer must find the source eligible",
    "contract reference: needs_human_review: reference requirement R-step (no human review)",
...
    "contract full_session: needs_human_review: inferred R7 (no human review)"
  ],
...
}
exit 1
```

The gate lists eleven reasons for CS-04: the provenance record awaits review, nine requirements have no human
review, and one requirement of the initial-only contract is unresolved. [`docs/human_review.md`](human_review.md)
says what a person has to do about each.

## What the walk-through leaves out

* `tracecontract snapshot`, which needs network access the first time, and the commands that need the base snapshot:
  `export-gen-workspace`, `add-candidate --state-dir` and the graders. Without it, `validate-task` reports the
  snapshot as not built and still exits 0; it exits 1 when the snapshot, or a verifier's test files or check list,
  differ from their recorded hashes.
* `tracecontract audit`, `grade`, `evaluate` and `bench`, which need Docker
  ([`docs/reproduce.md`](reproduce.md) says how to run them on the recorded tasks).
* Everything that a model agent or a person writes: requirement proposals, verifier tests and their revisions,
  development attacks and alternatives, held-out candidates, reference checks, labels, and the reviews of provenance
  and requirements.
