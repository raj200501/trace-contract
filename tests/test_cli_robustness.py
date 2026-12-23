"""The command line on bad input and on a failed external step: one line that names the command and the problem, exit 1
or 2, no traceback, and nothing written.

The inputs are the ones a first reading tries: a missing path, an empty directory where a task or run directory is
expected, a file that is not JSON, an unknown name, and an ``--out`` that exists or cannot be written. A failed image
build (review item 15) is simulated by replacing ``subprocess.run``; no Docker daemon is needed, and none is used.
Every input lies in a temporary directory, and every refusal is checked to leave that directory as it was.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tracecontract import cli, natural_pr
from tracecontract.ingest.claude_code import parse_claude_code_jsonl
from tracecontract.sandbox import docker_runner
from tracecontract.sandbox.docker_runner import _req_hash, build_env_image
from tracecontract.schemas import Population, SnapshotSource, TaskManifest, VerifierCondition, VerifierSpec
from tracecontract.store import dump, load
from tracecontract.verifier import build_spec, freeze

REPO = Path(__file__).resolve().parents[1]
BUILD_ERROR = "#1 ERROR: failed to solve: process did not complete successfully: exit code: 1"
TEST = textwrap.dedent('''
    from tc_sandbox import run_python


    def test_add():
        r = run_python("import calc; result = calc.add(2, 3)")
        assert r.ok and r.value == 5
''')


def _main(capsys, argv: list[str]) -> tuple[int | str | None, str, str]:
    try:
        cli.main(argv)
        code: int | str | None = 0
    except SystemExit as exc:
        code = exc.code
    out, err = capsys.readouterr()
    return code, out, err


def _tree(root: Path) -> dict[str, str]:
    """Every path under ``root`` with the sha256 of its bytes (a directory: ``dir``), to see what a command wrote."""
    return {p.relative_to(root).as_posix(): "dir" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*"))}


def _fixture_task(root: Path, *, frozen: bool = False) -> Path:
    """A task of the fixture population with one verifier (full_plain, its spec frozen if asked) and no candidate."""
    td = root / "FX-21"
    tests = td / "verifiers" / "full_plain" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_a.py").write_text(TEST, encoding="utf-8")
    dump(TaskManifest(task_id="FX-21", family_id="FX-21", population=Population.fixture, status="draft", provenance="p.json",
                      snapshot_source=SnapshotSource(repo_url="https://example.invalid/x", commit="0" * 40),
                      env_requirements=["pytest==8.3.5"], verifiers=["verifiers/full_plain/spec.json"]), td / "task.json")
    spec = build_spec(verifier_id="full_plain", task_id="FX-21", condition=VerifierCondition.full_plain, test_dir=tests,
                      task_dir=td)
    dump(freeze(spec, td) if frozen else spec, td / "verifiers" / "full_plain" / "spec.json")
    return td


@pytest.fixture
def inputs(tmp_path, monkeypatch) -> dict[str, str]:
    """The bad inputs, by name, as paths in ``tmp_path/in``; ``task`` is a well-formed task, ``frozen`` one whose
    verifier is frozen, ``run`` a run directory of one task whose results file is not JSON Lines."""
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    monkeypatch.setattr(natural_pr, "QUALIFYING", tmp_path / "no-s9-record.json")  # as on a machine without the S9 data
    d = tmp_path / "in"
    (d / "empty").mkdir(parents=True)
    (d / "bad").mkdir()
    (d / "bad" / "task.json").write_text("{not json", encoding="utf-8")
    (d / "bad.json").write_text("{not json", encoding="utf-8")
    (d / "numbers.json").write_text("[1, 2]", encoding="utf-8")
    (d / "existing.txt").write_text("kept\n", encoding="utf-8")
    (d / "transcript.jsonl").write_text('{"type": "user"}\n', encoding="utf-8")  # no session id in any line
    task = _fixture_task(d / "tasks")
    frozen = _fixture_task(d / "frozen", frozen=True)
    (task / "verifiers" / "broken" / "tests").mkdir(parents=True)
    (task / "verifiers" / "broken" / "tests" / "test_b.py").write_text("def test_b(:\n", encoding="utf-8")
    run = d / "run"
    run.mkdir()
    (run / "manifest.json").write_text(json.dumps({"run_id": "r", "tasks": [{"task_id": "FX-21"}]}), encoding="utf-8")
    (run / "results.jsonl").write_text("{not json\n", encoding="utf-8")
    session = parse_claude_code_jsonl(REPO / "tests" / "fixtures" / "claude_code_session.jsonl",
                                      population=Population.fixture, source="test")
    dump(session, d / "session.json")
    nomanifest = d / "nomanifest"
    nomanifest.mkdir()
    (nomanifest / "manifest.json").write_text("{not json", encoding="utf-8")
    (nomanifest / "results.jsonl").write_text("", encoding="utf-8")
    return {"missing": str(d / "missing"), "empty": str(d / "empty"), "bad_task": str(d / "bad"),
            "bad_json": str(d / "bad.json"), "numbers": str(d / "numbers.json"), "file": str(d / "existing.txt"),
            "transcript": str(d / "transcript.jsonl"), "session": str(d / "session.json"), "task": str(task),
            "frozen": str(frozen),
            "tasks_root": str(d / "tasks"), "run": str(run), "nomanifest": str(nomanifest),
            "fixture_session": str(REPO / "tests" / "fixtures" / "claude_code_session.jsonl"),
            "cs01": str(REPO / "tasks" / "CS-01"),  # read only: every case with it is refused before anything is written
            "new": str(d / "new"), "new_file": str(d / "new" / "x" / "out.txt")}


TASK_COMMANDS = {  # each command that takes a task directory, with the other arguments it needs
    "snapshot": [], "validate-task": [], "accept-task": ["--dry-run"],
    "make-contract": ["--variant", "full_session", "--proposals", "{bad_json}", "--proposer", "x"],
    "add-candidate": ["c1", "--origin", "reference", "--split", "dev", "--produced-by", "x", "--patch-file", "{file}"],
    "add-stratum-candidate": ["s1", "c1", "--state-dir", "{empty}", "--origin", "fresh_attempt"],
    "render-session": ["--out", "{new}"], "materialize": ["c1", "--out", "{new}"],
    "export-gen-workspace": ["--out", "{new}"], "task-card": ["--check"],
    "build-verifier": ["full_plain", "--condition", "full_plain", "--dry-run"], "audit": ["full_plain"],
    "freeze": ["full_plain"], "grade": ["full_plain", "c1"], "evaluate": ["--run-id", "r", "--out-root", "{new}"],
    "sandbox-python": ["{empty}"], "sandbox-pytest": ["{empty}"],
    "review-packet": ["--out", "{new}", "--key", "{new_file}", "--seed", "1"],
}
TASK_CASES = [(f"{cmd}: task {kind}", cmd, [cmd, "{" + kind + "}", *rest])
              for cmd, rest in TASK_COMMANDS.items() for kind in ("missing", "empty", "bad_task")]
TASK_CASES += [(f"{cmd} --task {kind}", cmd, [cmd, "{fixture_session}", "--task", "{" + kind + "}"])
               for cmd in ("ingest", "triage") for kind in ("missing", "empty", "bad_task")]

CASES = TASK_CASES + [
    ("ingest: transcript missing", "ingest", ["ingest", "{missing}"]),
    ("ingest: transcript is a directory", "ingest", ["ingest", "{empty}"]),
    ("ingest: not a transcript", "ingest", ["ingest", "{transcript}"]),
    ("ingest: --out is a directory", "ingest", ["ingest", "{fixture_session}", "--out", "{empty}"]),
    ("ingest: --out under a file", "ingest", ["ingest", "{fixture_session}", "--out", "{file}/s.json"]),
    ("triage: transcript missing", "triage", ["triage", "{missing}"]),
    ("triage: transcript is a directory", "triage", ["triage", "{empty}"]),
    ("triage: not a transcript", "triage", ["triage", "{transcript}"]),
    ("make-contract: proposals missing", "make-contract",
     ["make-contract", "{task}", "--variant", "full_session", "--proposals", "{missing}", "--proposer", "x"]),
    ("make-contract: proposals a directory", "make-contract",
     ["make-contract", "{task}", "--variant", "full_session", "--proposals", "{empty}", "--proposer", "x"]),
    ("make-contract: proposals not JSON", "make-contract",
     ["make-contract", "{task}", "--variant", "full_session", "--proposals", "{bad_json}", "--proposer", "x"]),
    ("make-contract: proposals not objects", "make-contract",
     ["make-contract", "{task}", "--variant", "full_session", "--proposals", "{numbers}", "--proposer", "x"]),
    ("make-contract: unknown variant", "make-contract",
     ["make-contract", "{task}", "--variant", "everything", "--proposals", "{bad_json}", "--proposer", "x"]),
    ("check-proposals: proposals not objects", "check-proposals", ["check-proposals", "{session}", "{numbers}"]),
    ("add-candidate: no state and no patch", "add-candidate",
     ["add-candidate", "{task}", "c1", "--origin", "reference", "--split", "dev", "--produced-by", "x"]),
    ("add-candidate: patch file missing", "add-candidate",
     ["add-candidate", "{task}", "c1", "--origin", "reference", "--split", "dev", "--produced-by", "x", "--patch-file",
      "{missing}"]),
    ("add-candidate: patch file a directory", "add-candidate",
     ["add-candidate", "{task}", "c1", "--origin", "reference", "--split", "dev", "--produced-by", "x", "--patch-file",
      "{empty}"]),
    ("add-candidate: state dir missing", "add-candidate",
     ["add-candidate", "{task}", "c1", "--origin", "reference", "--split", "dev", "--produced-by", "x", "--state-dir",
      "{missing}"]),
    ("add-candidate: unknown origin", "add-candidate",
     ["add-candidate", "{task}", "c1", "--origin", "found", "--split", "dev", "--produced-by", "x", "--patch-file",
      "{file}"]),
    ("add-candidate: unknown split", "add-candidate",
     ["add-candidate", "{task}", "c1", "--origin", "reference", "--split", "test", "--produced-by", "x", "--patch-file",
      "{file}"]),
    ("add-candidate: unknown labeler kind", "add-candidate",
     ["add-candidate", "{task}", "c1", "--origin", "reference", "--split", "dev", "--produced-by", "x", "--patch-file",
      "{file}", "--label", "valid", "--labeler-kind", "oracle"]),
    ("render-session: --out is a directory", "render-session", ["render-session", "{task}", "--out", "{empty}"]),
    ("render-session: --out in a missing directory", "render-session",
     ["render-session", "{task}", "--out", "{new_file}"]),
    ("task-card: --out is a file", "task-card", ["task-card", "{cs01}", "--out", "{file}"]),
    ("build-verifier: unknown condition", "build-verifier",
     ["build-verifier", "{task}", "full_plain", "--condition", "best", "--dry-run"]),
    ("build-verifier: unknown isolation", "build-verifier",
     ["build-verifier", "{task}", "full_plain", "--condition", "full_plain", "--isolation", "none", "--dry-run"]),
    ("build-verifier: no test directory", "build-verifier",
     ["build-verifier", "{task}", "nosuch", "--condition", "full_plain", "--dry-run"]),
    ("build-verifier: test file not Python", "build-verifier",
     ["build-verifier", "{task}", "broken", "--condition", "full_plain", "--dry-run"]),
    ("build-verifier: check ids missing", "build-verifier",
     ["build-verifier", "{task}", "full_plain", "--condition", "full_plain", "--dry-run", "--check-ids", "{missing}"]),
    ("build-verifier: check ids not JSON", "build-verifier",
     ["build-verifier", "{task}", "full_plain", "--condition", "full_plain", "--dry-run", "--check-ids", "{bad_json}"]),
    ("build-verifier: check ids not strings", "build-verifier",
     ["build-verifier", "{task}", "full_plain", "--condition", "full_plain", "--dry-run", "--check-ids", "{numbers}"]),
    ("audit: unknown verifier", "audit", ["audit", "{task}", "nosuch"]),
    ("audit: unknown contract", "audit", ["audit", "{task}", "full_plain", "--contract", "nosuch"]),
    ("freeze: unknown verifier", "freeze", ["freeze", "{task}", "nosuch"]),
    ("freeze: already frozen", "freeze", ["freeze", "{frozen}", "full_plain"]),
    ("grade: unknown verifier", "grade", ["grade", "{task}", "nosuch", "c1"]),
    ("grade: unknown candidate", "grade", ["grade", "{task}", "full_plain", "nosuch"]),
    ("evaluate: unknown split", "evaluate", ["evaluate", "{task}", "--run-id", "r", "--split", "test"]),
    ("sandbox-python: state dir missing", "sandbox-python", ["sandbox-python", "{task}", "{missing}"]),
    ("sandbox-pytest: state dir a file", "sandbox-pytest", ["sandbox-pytest", "{task}", "{file}"]),
    ("analyze: run missing", "analyze", ["analyze", "{missing}"]),
    ("analyze: run empty", "analyze", ["analyze", "{empty}"]),
    ("analyze: manifest not JSON", "analyze", ["analyze", "{nomanifest}"]),
    ("analyze: tasks root missing", "analyze", ["analyze", "{run}", "--tasks-root", "{missing}"]),
    ("analyze: task not under the tasks root", "analyze", ["analyze", "{run}", "--tasks-root", "{empty}"]),
    ("analyze: results not JSON Lines", "analyze", ["analyze", "{run}", "--tasks-root", "{tasks_root}"]),
    ("report: run missing", "report", ["report", "{missing}", "--out", "{new_file}"]),
    ("report: run empty", "report", ["report", "{empty}", "--out", "{new_file}"]),
    ("report: no analysis.json", "report", ["report", "{run}", "--out", "{new_file}", "--tasks-root", "{tasks_root}"]),
    ("review-packet: --out exists", "review-packet",
     ["review-packet", "{task}", "--out", "{empty}", "--key", "{new_file}", "--seed", "1"]),
    ("review-packet: --key exists", "review-packet",
     ["review-packet", "{task}", "--out", "{new}", "--key", "{file}", "--seed", "1"]),
    ("review-packet: no base snapshot", "review-packet",
     ["review-packet", "{task}", "--out", "{new}", "--key", "{new_file}", "--seed", "1"]),
    ("natural-index: qualifying missing", "natural-index",
     ["natural-index", "--tasks", "{empty}", "--qualifying", "{missing}", "--out", "{new_file}"]),
    ("natural-index: qualifying not JSON", "natural-index",
     ["natural-index", "--tasks", "{empty}", "--qualifying", "{bad_json}", "--out", "{new_file}"]),
    ("natural-index: --out is a directory", "natural-index", ["natural-index", "--tasks", "{empty}", "--out", "{empty}"]),
    ("natural-index: nothing to index", "natural-index", ["natural-index", "--tasks", "{missing}", "--out", "{file}"]),
]


@pytest.mark.parametrize("argv", [c[2] for c in CASES], ids=[c[0] for c in CASES])
def test_a_bad_input_is_refused_on_one_line_and_nothing_is_written(tmp_path, capsys, inputs, argv):
    command = argv[0]
    before = _tree(tmp_path)
    code, out, err = _main(capsys, [a.format(**inputs) for a in argv])
    assert "Traceback" not in out + err
    if isinstance(code, str):  # a refusal: Python prints the message on stderr and exits with status 1
        assert "\n" not in code, code
        assert code.startswith((f"{command} refused", f"{command} failed", f"{command}:", f"tracecontract {command}:"))
    elif code == 2 and "error:" in err:  # argparse: the usage, then one line that names the option
        assert err.splitlines()[-1].startswith(f"tracecontract {command}: error: argument "), err
    else:
        pytest.fail(f"exit {code!r}, stderr {err!r}")
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("kind", ["missing", "empty"])
def test_reconstruction_check_of_no_task_exits_2_with_one_line_and_writes_nothing(tmp_path, capsys, inputs, kind):
    before = _tree(tmp_path)
    code, out, err = _main(capsys, ["reconstruction-check", inputs[kind], "--write"])
    assert code == 2 and out == "" and len(err.splitlines()) == 1
    assert err.startswith(f"reconstruction-check refused, nothing checked or written: {inputs[kind]} ")
    assert _tree(tmp_path) == before  # --write made no directory


def test_schema_check_fails_a_missing_path_a_directory_and_a_malformed_file_on_one_line_each(capsys, inputs):
    files = [inputs["missing"], inputs["empty"], str(Path(inputs["bad_task"]) / "task.json")]
    code, out, err = _main(capsys, ["schema-check", *files])
    lines = out.splitlines()
    assert code == 1 and err == "" and len(lines) == 3 and all(ln.startswith("FAIL ") for ln in lines), out
    assert lines[0].endswith("does not exist") and "is not a file" in lines[1]
    assert lines[2].startswith(f"FAIL {files[2]}: TaskManifest: Invalid JSON")


def test_a_closed_pipe_stops_the_command_quietly(capsys, monkeypatch, inputs):
    class Closed:
        def write(self, text):
            raise BrokenPipeError(32, "Broken pipe")

        def flush(self):
            raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setattr("sys.stdout", Closed())
    with pytest.raises(SystemExit) as exc:
        cli.main(["ingest", inputs["fixture_session"]])
    assert exc.value.code == 1 and capsys.readouterr().err == ""


def test_a_reader_gone_before_the_output_ends_the_process_with_status_1_and_no_message(inputs):
    """As after ``| head`` has exited: the pipe has no reader when the command writes, in a process of its own, so that
    the interpreter's flush at exit is met too (no "Exception ignored" message)."""
    r, w = os.pipe()
    os.close(r)
    env = {k: v for k, v in os.environ.items() if not k.startswith("TRACECONTRACT")}
    try:
        p = subprocess.run([sys.executable, "-m", "tracecontract", "ingest", inputs["fixture_session"]], stdout=w,
                           stderr=subprocess.PIPE, text=True, cwd=REPO, env=env, timeout=300, check=False)
    finally:
        os.close(w)
    assert (p.returncode, p.stderr) == (1, "")


# --------------------------------------------------------------------------- a failed image build (review item 15)


@pytest.fixture
def failing_build(tmp_path, monkeypatch):
    """A Docker daemon that answers but builds no image: ``docker info`` succeeds, the image is not there, and ``docker
    build`` fails with BuildKit's last line. The wheels of CS-01's image are already in the cache, so nothing is
    downloaded; CS-01's base snapshot is accepted as built. Returns the docker commands run."""
    from tracecontract import tasks

    calls: list[list[str]] = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "docker":
            calls.append(list(cmd))
            if list(cmd[:2]) == ["docker", "info"]:
                return subprocess.CompletedProcess(cmd, 0, "Server Version: 29.0\n", "")
            if list(cmd[:3]) == ["docker", "image", "inspect"]:
                return subprocess.CompletedProcess(cmd, 1, "", f"Error: No such image: {cmd[-1]}\n")
            if list(cmd[:2]) == ["docker", "build"]:
                return subprocess.CompletedProcess(cmd, 1, "", f"#0 building with the default instance\n{BUILD_ERROR}\n")
            pytest.fail(f"a docker command ran after the build had failed: {cmd}")
        if isinstance(cmd, (list, tuple)) and len(cmd) > 2 and list(cmd[1:3]) == ["-m", "pip"]:
            pytest.fail(f"wheels were downloaded although the wheelhouse is complete: {cmd}")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(docker_runner.subprocess, "run", run)
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    monkeypatch.setattr(cli, "SNAPSHOTS", tmp_path / "snapshots")
    monkeypatch.setattr(cli, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(tasks, "verify_snapshot", lambda *a, **k: True)
    (tmp_path / "snapshots" / "CS-01").mkdir(parents=True)
    reqs = sorted(set(load(REPO / "tasks" / "CS-01" / "task.json", TaskManifest).env_requirements))
    wh = tmp_path / "cache" / "images" / f"wheelhouse-{_req_hash(reqs)}"
    wh.mkdir(parents=True)
    (wh / ".complete").write_text("\n".join(reqs) + "\n", encoding="utf-8")
    return calls, f"tc-env:{_req_hash(reqs)}", wh


def _build_refusal(command: str, tag: str, wh: Path, done: str) -> str:
    return (f"tracecontract {command}: the image build failed: `docker build` of {tag} exited with status 1 "
            f"({BUILD_ERROR}); {done}; the downloaded wheels stay in {wh} for the next build")


def test_grade_refuses_a_failed_image_build_on_one_line(tmp_path, capsys, failing_build):
    calls, tag, wh = failing_build
    code, out, err = _main(capsys, ["grade", str(REPO / "tasks" / "CS-01"), "full_audited", "CS-01-pre-correction"])
    assert code == _build_refusal("grade", tag, wh, "nothing was graded or written") and out == "" and err == ""
    assert [c[:2] for c in calls] == [["docker", "info"], ["docker", "image"], ["docker", "build"]]


def test_evaluate_refuses_a_failed_image_build_on_one_line_and_writes_no_run(tmp_path, capsys, failing_build):
    _, tag, wh = failing_build
    out_root = tmp_path / "runs"
    code, out, err = _main(capsys, ["evaluate", str(REPO / "tasks" / "CS-01"), "--run-id", "item15", "--pilot",
                                    "--out-root", str(out_root)])
    assert code == _build_refusal("evaluate", tag, wh, "nothing was written to the run directory, since the images "
                                  "are built before it")
    assert out == "" and err == "" and not out_root.exists()


@pytest.mark.parametrize("command, done", [("audit", "nothing was graded or recorded"),
                                           ("sandbox-python", "nothing was run")])
def test_the_other_sandbox_commands_refuse_a_failed_image_build_on_one_line(tmp_path, capsys, failing_build, command,
                                                                             done):
    _, tag, wh = failing_build
    state = tmp_path / "state"
    state.mkdir()
    argv = {"audit": ["audit", str(REPO / "tasks" / "CS-01"), "full_audited", "--contract", "full_session"],
            "sandbox-python": ["sandbox-python", str(REPO / "tasks" / "CS-01"), str(state), "-c", "pass"]}[command]
    code, out, err = _main(capsys, argv)
    assert code == _build_refusal(command, tag, wh, done) and out == "" and err == ""


def test_a_build_that_times_out_or_leaves_no_image_is_an_image_build_error(tmp_path, monkeypatch):
    reqs = ["pytest==8.3.5"]
    wh = tmp_path / f"wheelhouse-{_req_hash(reqs)}"
    wh.mkdir()
    (wh / ".complete").write_text("pytest==8.3.5\n", encoding="utf-8")
    built: list[bool] = []

    def daemon(build):
        def run(cmd, *args, **kwargs):
            if list(cmd[:2]) == ["docker", "info"]:
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if list(cmd[:2]) == ["docker", "build"]:
                built.append(True)
                return build(cmd, kwargs)
            if list(cmd[:3]) == ["docker", "image", "inspect"]:  # missing before the build, and after it
                return subprocess.CompletedProcess(cmd, 1, "", "Error: No such image\n")
            raise AssertionError(cmd)
        return run

    def hangs(cmd, kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(docker_runner.subprocess, "run", daemon(hangs))
    with pytest.raises(docker_runner.ImageBuildError, match=r"^image build failed: `docker build` of tc-env:\w+ did not "
                                                            r"finish within 1800 s$") as e:
        build_env_image(reqs, tmp_path)
    assert e.value.wheelhouse == wh and e.value.output == ""
    monkeypatch.setattr(docker_runner.subprocess, "run", daemon(lambda cmd, kw: subprocess.CompletedProcess(cmd, 0, "", "")))
    with pytest.raises(docker_runner.ImageBuildError, match=r"`docker image inspect tc-env:\w+` exited with status 1 "
                                                            r"after the build; the end of its output:\nError: No such "
                                                            r"image$"):
        build_env_image(reqs, tmp_path)
    assert built == [True, True]


def test_a_wheel_download_that_times_out_is_a_wheel_download_error(tmp_path, monkeypatch):
    def run(cmd, *args, **kwargs):
        if list(cmd[1:4]) == ["-m", "pip", "--version"]:
            return subprocess.CompletedProcess(cmd, 0, "pip 25.0\n", "")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(docker_runner.subprocess, "run", run)
    with pytest.raises(docker_runner.WheelDownloadError, match=r"pip download .* did not finish within 900 s$"):
        docker_runner.ensure_wheelhouse(["pytest==8.3.5"], tmp_path)


def test_a_failed_snapshot_fetch_is_one_line(tmp_path, capsys, monkeypatch):
    from tracecontract import tasks

    def fetch_fails(m, root, cache):
        raise subprocess.CalledProcessError(128, ["git", "fetch", "-q", "--depth", "1", "origin", "abc"],
                                            stderr="fatal: unable to access 'https://example.invalid/x/': Could not "
                                                   "resolve host: example.invalid\n")

    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    monkeypatch.setattr(cli, "SNAPSHOTS", tmp_path / "snapshots")
    monkeypatch.setattr(tasks, "rebuild_snapshot", fetch_fails)
    td = _fixture_task(tmp_path / "tasks")
    code, out, err = _main(capsys, ["snapshot", str(td)])
    assert code == ("snapshot failed: `git fetch -q --depth 1 origin abc` exited with status 128 (fatal: unable to access "
                    "'https://example.invalid/x/': Could not resolve host: example.invalid), rebuilding FX-21 from "
                    f"https://example.invalid/x at 000000000000; the snapshot at {tmp_path / 'snapshots' / 'FX-21'} is "
                    "missing or does not match its record")
    assert out == "" and err == ""


def test_a_failed_step_names_the_line_of_its_cause():
    """git writes the cause first and advice after it; a step that writes no such line is named by its last line."""
    remote_gone = subprocess.CalledProcessError(128, ["git", "fetch", "origin"], stderr=(
        "fatal: '/srv/gone' does not appear to be a git repository\nfatal: Could not read from remote repository.\n\n"
        "Please make sure you have the correct access rights\nand the repository exists.\n"))
    assert cli._failed_step(remote_gone) == ("`git fetch origin` exited with status 128 (fatal: '/srv/gone' does not "
                                             "appear to be a git repository)")
    tar_failed = subprocess.CalledProcessError(2, "git archive abc | tar -x", stderr=b"tar: short read\n\n")
    assert cli._failed_step(tar_failed) == "`git archive abc | tar -x` exited with status 2 (tar: short read)"
    assert cli._failed_step(subprocess.CalledProcessError(1, ["git", "x"])) == "`git x` exited with status 1"
    assert cli._failed_step(subprocess.TimeoutExpired(["git", "fetch"], 600)) == "`git fetch` did not finish within 600 s"


def test_the_problem_of_a_validation_error_is_one_line():
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as exc:
        VerifierSpec.model_validate({"verifier_id": "x"})
    problem = cli._problem(exc.value)
    assert "\n" not in problem and problem.startswith("VerifierSpec: ") and problem.endswith(" more)")
    assert cli._problem(OSError(2, "No such file or directory")) == "[Errno 2] No such file or directory"
    assert cli._problem(ValueError("")) == "ValueError"
