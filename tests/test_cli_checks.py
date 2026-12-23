"""The command line's early checks: ``--n-boot`` below 1, a missing Docker daemon, and a checkout other than the one the
package was installed from. Offline: the Docker daemon is simulated by replacing ``subprocess.run``."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tracecontract import cli, roots
from tracecontract.sandbox import docker_runner
from tracecontract.sandbox.docker_runner import DockerUnavailable, build_env_image, docker_daemon_problem

REPO = Path(__file__).resolve().parents[1]
NO_DAEMON = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"


def _main(capsys, argv: list[str]) -> tuple[int | str | None, str, str]:
    try:
        cli.main(argv)
        code = 0
    except SystemExit as exc:
        code = exc.code
    out, err = capsys.readouterr()
    return code, out, err


# --------------------------------------------------------------------------- --n-boot


@pytest.mark.parametrize("value, message", [("0", "must be at least 1, not 0"), ("-5", "must be at least 1, not -5"),
                                            ("x", "invalid int value: 'x'")])
def test_n_boot_below_1_is_a_usage_error(tmp_path, capsys, value, message):
    run = tmp_path / "run"
    run.mkdir()
    for argv in (["analyze", str(run), "--allow-proposed-labels", "--n-boot", value],
                 ["bench-score", str(REPO / "results" / "runs" / "fresh-v1" / "results.jsonl"), "--verifier-id",
                  "initial_plain", "--n-boot", value],
                 ["bench", "--out", str(tmp_path / "bench"), "--n-boot", value]):
        code, out, err = _main(capsys, argv)
        assert code == 2 and out == "" and f"argument --n-boot: {message}" in err, argv
    assert list(run.iterdir()) == [] and not (tmp_path / "bench").exists()  # refused before anything is read or written


def test_n_boot_type():
    assert cli._n_boot("1") == 1 and cli._n_boot("2000") == 2000


# --------------------------------------------------------------------------- Docker daemon


@pytest.fixture
def no_daemon(monkeypatch):
    """``docker info`` fails as it does without a daemon; any other docker command fails the test."""
    real_run = subprocess.run
    calls: list[list[str]] = []

    def run(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "docker":
            calls.append(list(cmd))
            if list(cmd[:2]) == ["docker", "info"]:
                return subprocess.CompletedProcess(cmd, 1, stdout="Client: Docker Engine\n\nServer:\n",
                                                   stderr=NO_DAEMON + "\n")
            pytest.fail(f"a docker command ran after docker info had failed: {cmd}")
        if isinstance(cmd, (list, tuple)) and len(cmd) > 2 and list(cmd[1:3]) == ["-m", "pip"]:
            pytest.fail(f"a wheel download ran without a Docker daemon: {cmd}")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(docker_runner.subprocess, "run", run)
    return calls


def test_the_daemon_problem(monkeypatch, no_daemon):
    assert docker_daemon_problem() == NO_DAEMON and no_daemon == [["docker", "info"]]

    def missing(cmd, *a, **k):
        raise FileNotFoundError(2, "No such file or directory", "docker")
    monkeypatch.setattr(docker_runner.subprocess, "run", missing)
    assert docker_daemon_problem() == "the docker command is not installed"

    def hangs(cmd, *a, **k):
        raise subprocess.TimeoutExpired(cmd, 60)
    monkeypatch.setattr(docker_runner.subprocess, "run", hangs)
    assert docker_daemon_problem() == "docker info failed (TimeoutExpired)"
    monkeypatch.setattr(docker_runner.subprocess, "run",
                        lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 0, "29.0\n", ""))
    assert docker_daemon_problem() is None


def test_no_image_is_looked_up_built_or_downloaded_without_a_daemon(tmp_path, no_daemon):
    with pytest.raises(DockerUnavailable, match="Cannot connect to the Docker daemon"):
        build_env_image(["pytest==8.3.5"], tmp_path / "cache")
    assert no_daemon == [["docker", "info"]] and not (tmp_path / "cache").exists()


@pytest.fixture
def snapshot_stub(tmp_path, monkeypatch):
    """A base snapshot directory for CS-01 that the snapshot check accepts, so that the commands reach the image."""
    from tracecontract import tasks

    (tmp_path / "snapshots" / "CS-01").mkdir(parents=True)
    monkeypatch.setattr(cli, "SNAPSHOTS", tmp_path / "snapshots")
    monkeypatch.setattr(cli, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(tasks, "verify_snapshot", lambda *a, **k: True)


def _one_line_naming_the_offline_commands(command: str, err: str) -> None:
    lines = err.splitlines()
    assert len(lines) == 1, err
    assert lines[0].startswith(f"tracecontract {command}: no Docker daemon answers ({NO_DAEMON})")
    assert all(c in lines[0] for c in ("bench-score", "analyze", "report", "render-session", "docs/reproduce.md"))


def test_grade_without_a_daemon_exits_2_with_one_line(tmp_path, capsys, no_daemon, snapshot_stub):
    code, out, err = _main(capsys, ["grade", str(REPO / "tasks" / "CS-01"), "full_audited", "CS-01-pre-correction"])
    assert code == 2 and out == ""
    _one_line_naming_the_offline_commands("grade", err)
    assert no_daemon == [["docker", "info"]] and not (tmp_path / "cache").exists()


def test_evaluate_without_a_daemon_exits_2_and_writes_nothing(tmp_path, capsys, no_daemon, snapshot_stub):
    out_root = tmp_path / "runs"
    code, out, err = _main(capsys, ["evaluate", str(REPO / "tasks" / "CS-01"), "--run-id", "no-daemon", "--pilot",
                                    "--out-root", str(out_root)])
    assert code == 2 and out == ""
    _one_line_naming_the_offline_commands("evaluate", err)
    assert no_daemon == [["docker", "info"]] and not out_root.exists() and not (tmp_path / "cache").exists()


def test_audit_without_a_daemon_exits_2_with_one_line(tmp_path, capsys, no_daemon, snapshot_stub):
    code, out, err = _main(capsys, ["audit", str(REPO / "tasks" / "CS-01"), "full_audited", "--contract", "full_session"])
    assert code == 2 and out == ""
    _one_line_naming_the_offline_commands("audit", err)
    assert no_daemon == [["docker", "info"]] and not (tmp_path / "cache").exists()


@pytest.mark.parametrize("command", ["sandbox-python", "sandbox-pytest"])
def test_the_sandbox_commands_without_a_daemon_exit_2_with_one_line(tmp_path, capsys, no_daemon, snapshot_stub, command):
    state = tmp_path / "state"
    state.mkdir()
    code, out, err = _main(capsys, [command, str(REPO / "tasks" / "CS-01"), str(state), "--", "-c", "pass"])
    assert code == 2 and out == ""
    _one_line_naming_the_offline_commands(command, err)
    assert no_daemon == [["docker", "info"]] and not (tmp_path / "cache").exists()


# --------------------------------------------------------------------------- the checkout warning


def _checkout(root: Path) -> Path:
    (root / "src" / "tracecontract").mkdir(parents=True)
    (root / "src" / "tracecontract" / "cli.py").write_text("")
    (root / "pyproject.toml").write_text("[project]\nname = 'tracecontract'\n")
    return root


def test_no_warning_in_the_installed_checkout_or_outside_any_checkout(tmp_path):
    installed = Path(cli.__file__).resolve().parents[2]
    assert cli._checkout_warning(installed) is None
    assert cli._checkout_warning(installed / "docs") is None
    assert cli._checkout_warning(tmp_path) is None


def test_a_warning_in_another_checkout(tmp_path):
    other = _checkout(tmp_path / "other")
    (other / "results").mkdir()
    for cwd in (other, other / "results"):
        w = cli._checkout_warning(cwd)
        assert w is not None and f"checkout {other.resolve()}," in w
        assert f"installed from {Path(cli.__file__).resolve().parents[2]}" in w


def _root(monkeypatch, repo: Path, origin: str = roots.FROM_SOURCE) -> None:
    """The repository root as roots.repo_root() would have found it when the package was imported."""
    monkeypatch.setattr(roots, "REPO", repo)
    monkeypatch.setattr(roots, "REPO_ORIGIN", origin)
    monkeypatch.setattr(roots, "REPO_PROBLEM", None)


def test_the_nearest_checkout_decides(tmp_path, monkeypatch):
    """A checkout nested in the installed one (a git worktree inside the main checkout, for example) is another one."""
    outer = _checkout(tmp_path / "outer")
    inner = _checkout(outer / "worktrees" / "inner")
    _root(monkeypatch, outer)
    assert cli._checkout_warning(outer / "worktrees") is None
    assert f"checkout {inner.resolve()}," in cli._checkout_warning(inner)
    _root(monkeypatch, inner)
    assert cli._checkout_warning(inner) is None and f"checkout {outer.resolve()}," in cli._checkout_warning(outer)


def test_the_warning_says_how_the_root_was_found(tmp_path, monkeypatch):
    """TRACECONTRACT_REPO, or the clone found from the working directory (a regular install), instead of the checkout
    the package is imported from; without a root there is no warning (the commands that need one refuse)."""
    repo, other = _checkout(tmp_path / "repo"), _checkout(tmp_path / "other")
    _root(monkeypatch, repo, roots.FROM_VARIABLE)
    assert cli._checkout_warning(other) == (
        f"tracecontract: warning: the working directory is in the checkout {other.resolve()}, but TRACECONTRACT_REPO "
        f"names {repo.resolve()}, whose files (snapshots, transcripts, default task and result directories) this "
        "command reads and writes; unset TRACECONTRACT_REPO to use the checkout the package is imported from")
    _root(monkeypatch, repo, roots.FROM_CWD)
    assert cli._checkout_warning(other).endswith(f"the files (snapshots, transcripts, default task and result "
                                                 f"directories) of {repo.resolve()}, the nearest directory above it "
                                                 "that holds this project's pyproject.toml and tasks/")
    assert cli._checkout_warning(repo) is None
    monkeypatch.setattr(roots, "REPO_PROBLEM", "no repository root: ...")
    assert cli._checkout_warning(other) is None


def test_the_command_line_warns_on_stderr_and_still_runs(tmp_path):
    other = _checkout(tmp_path / "other")
    tests_dir = tmp_path / "empty_tests"
    tests_dir.mkdir()
    argv = [sys.executable, "-m", "tracecontract.cli", "lint-tests", str(tests_dir)]
    p = subprocess.run(argv, cwd=other, capture_output=True, text=True, timeout=120, check=False)
    assert p.returncode == 0 and '"ok": true' in p.stdout
    assert p.stderr.startswith("tracecontract: warning: the working directory is in the checkout ")
    p = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, timeout=120, check=False)
    assert p.returncode == 0 and p.stderr == ""


# --------------------------------------------------------------------------- repeats


@pytest.mark.parametrize("argv", [
    ["grade", str(REPO / "tasks" / "CS-01"), "full_audited", "CS-01-pre-correction", "--repeats", "0"],
    ["evaluate", str(REPO / "tasks" / "CS-01"), "--run-id", "probe", "--repeats", "0"],
    ["evaluate", str(REPO / "tasks" / "CS-01"), "--run-id", "probe", "--repeats", "-2"],
])
def test_repeats_below_1_is_a_usage_error(capsys, argv):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2 and "must be at least 1" in capsys.readouterr().err


def test_grading_zero_times_is_refused_before_anything_runs(tmp_path):
    from tracecontract import evaluate
    from tracecontract.sandbox import docker_runner

    with pytest.raises(ValueError, match="repeats must be at least 1, not 0"):
        docker_runner.verify_candidate(image="none", base_dir=tmp_path, spec=None, task_dir=tmp_path, candidate=None,
                                       run_id="probe", repeats=0)
    with pytest.raises(evaluate.RunRefused, match="repeats must be at least 1, not 0"):
        evaluate.run_matrix([REPO / "tasks" / "CS-01"], run_id="probe", out_root=tmp_path / "runs",
                            cache_dir=tmp_path / "cache", snapshot_root=tmp_path, repeats=0)
    assert not (tmp_path / "runs").exists() and not (tmp_path / "cache").exists()
