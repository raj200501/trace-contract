"""Host-side sandbox runner and trusted outcome aggregation.

The host process is the trusted party. For every (verifier, candidate) pair it:

1. filters the candidate patch through the path policy (``tracecontract.patches``)
   and applies it to a fresh copy of the base snapshot;
2. stages a root-only grader directory (harness + hidden tests) and a root-only
   results directory;
3. runs the grader container with ``--network none``, all capabilities dropped
   except those needed to switch to the sandbox user and kill its processes,
   ``no-new-privileges``, a read-only root filesystem, tmpfs scratch space, and
   CPU / memory / PID limits - no privileged mode and no Docker socket. Candidate
   code runs as a sandbox UID allocated for this container alone (per-user kernel
   limits such as RLIMIT_NPROC are shared by every process of a UID on the host,
   so a fixed UID would couple concurrent runs; decision log D29);
4. recomputes the outcome from ``results.json`` (checking the per-run nonce) in
   :func:`aggregate`. The container exit code is never trusted on its own.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from ..patches import DEFAULT_PROTECTED, PatchApplyError, PatchPolicyError, apply_patch, filter_patch
from ..schemas import (
    Candidate,
    CheckResult,
    Isolation,
    Outcome,
    VerificationResult,
    VerifierSpec,
)

HARNESS_SRC = Path(__file__).parent / "harness"
HARNESS_VERSION = "tc-harness/0.3.5"
BASE_IMAGE = "python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b"
DEFAULT_TEST_REQUIREMENTS = (
    "pytest==8.3.5", "hypothesis==6.131.0", "attrs==26.1.0", "iniconfig==2.3.1",
    "packaging==26.3", "pluggy==1.7.0", "sortedcontainers==2.4.0",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SANDBOX_UID_RANGE = (20000, 60000)
_UID_LOCK_DIR = Path(tempfile.gettempdir()) / "tc-sandbox-uids"


def _uid_in_use(uid: int) -> bool:
    """True if any process visible to this host process runs with this real UID."""
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/status", encoding="ascii", errors="replace") as fh:
                for line in fh:
                    if line.startswith("Uid:"):
                        if int(line.split()[1]) == uid:
                            return True
                        break
        except OSError:
            continue
    return False


@contextmanager
def sandbox_uid() -> Iterator[int]:
    """Allocate a sandbox UID used by exactly one grading container on this host.

    The UID is held through an exclusive lock file for the lifetime of the
    container and is never one that a visible process already uses. It has no
    passwd entry; the sandbox environment sets HOME, USER and LOGNAME.
    """
    _UID_LOCK_DIR.mkdir(mode=0o700, exist_ok=True)
    rng = secrets.SystemRandom()
    for _ in range(1000):
        uid = rng.randrange(*SANDBOX_UID_RANGE)
        fd = os.open(_UID_LOCK_DIR / f"{uid}.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            continue
        try:
            if _uid_in_use(uid):
                continue
            yield uid
            return
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
    raise RuntimeError("could not allocate a free sandbox uid")


@dataclass
class Limits:
    cpus: float = 2.0
    memory: str = "4g"
    pids: int = 512
    wall_s: float = 900.0
    tmp_size: str = "512m"
    work_size: str = "1g"


@dataclass
class RawRun:
    exit_code: int | None
    timed_out: bool
    results: dict[str, Any] | None
    stdout: str
    stderr: str
    wall_s: float
    docker_error: str | None = None
    patch_diagnostics: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


def _req_hash(reqs: tuple[str, ...] | list[str], extra: str = "") -> str:
    return hashlib.sha256(("\n".join(sorted(reqs)) + "\n" + extra + "\n" + BASE_IMAGE).encode()).hexdigest()[:16]


class WheelDownloadError(RuntimeError):
    """The host cannot download the pinned wheels of a sandbox image: its Python has no pip, or ``pip download``
    failed (the message gives the command and the end of pip's output)."""


def pip_problem(python: str = sys.executable) -> str | None:
    """Why ``python -m pip`` cannot run on the host (``python -m pip --version`` fails); ``None`` when it can."""
    try:
        p = subprocess.run([python, "-m", "pip", "--version"], capture_output=True, text=True, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{type(exc).__name__}: {exc}"
    if p.returncode == 0:
        return None
    lines = [ln.strip() for ln in (p.stderr or p.stdout or "").splitlines() if ln.strip()]
    return lines[-1] if lines else f"exit status {p.returncode}"


def require_pip(python: str = sys.executable) -> None:
    """A :class:`WheelDownloadError` that says what is missing and how to install it, unless ``python -m pip`` runs."""
    problem = pip_problem(python)
    if problem:
        raise WheelDownloadError(
            f"the host downloads the sandbox images' pinned wheels with `{python} -m pip`, but `{python} -m pip "
            f"--version` failed ({problem}); install pip into that environment with `uv pip install --python {python} "
            "'pip>=24'` (pip is one of the package's dependencies, so installing the package with its dependencies "
            "also installs it)")


def _pip_download(cmd: list[str], timeout: float) -> None:
    """Run the ``pip download`` command ``cmd`` on the host (the caller runs :func:`require_pip` first); its failure is
    a :class:`WheelDownloadError` with the command, the exit status and the end of pip's output, or the time limit."""
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or exc.stdout or "").strip()[-2000:] or "(no output)"
        raise WheelDownloadError(f"`{shlex.join(cmd)}` exited with status {exc.returncode}; the end of its "
                                 f"output:\n{tail}") from None
    except subprocess.TimeoutExpired:
        raise WheelDownloadError(f"`{shlex.join(cmd)}` did not finish within {timeout:.0f} s") from None


def ensure_wheelhouse(reqs: list[str], cache_dir: Path) -> Path:
    """Download pinned wheels on the host (where the proxy CA is trusted).

    The host's ``python -m pip`` downloads them (:func:`require_pip` first); a failure is a :class:`WheelDownloadError`,
    and the wheelhouse is not marked complete."""
    key = _req_hash(reqs)
    wh = cache_dir / f"wheelhouse-{key}"
    if (wh / ".complete").exists():
        return wh
    require_pip(sys.executable)
    wh.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "pip", "download", "-q", "--only-binary=:all:", "--no-deps",
        "--platform", "manylinux2014_x86_64", "--platform", "manylinux_2_17_x86_64", "--platform", "any",
        "--python-version", "3.12", "--implementation", "cp", "-d", str(wh), *reqs,
    ]
    _pip_download(cmd, timeout=900)
    (wh / ".complete").write_text("\n".join(sorted(reqs)) + "\n")
    return wh


class DockerUnavailable(RuntimeError):
    """No Docker daemon answers on this host, so no image can be built and nothing can be graded."""


class ImageBuildError(RuntimeError):
    """A daemon answers, but a sandbox image could not be built (:func:`build_env_image`): ``docker build`` failed or
    did not finish in time, or the image it built cannot be found. ``step`` names the step and the image tag,
    ``output`` holds the end of the step's output, and ``wheelhouse`` the cache directory of the image's downloaded
    wheels, which stays for the next build; the message is the step, then that output."""

    def __init__(self, step: str, output: str = "", *, wheelhouse: Path | None = None) -> None:
        self.step, self.output, self.wheelhouse = step, (output or "").strip()[-2000:], wheelhouse
        super().__init__(f"image build failed: {step}" + (f"; the end of its output:\n{self.output}" if self.output else ""))


def docker_daemon_problem(timeout: float = 60.0) -> str | None:
    """Why no Docker daemon can be used from this host (``docker info``); ``None`` when one answers."""
    try:
        p = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError:
        return "the docker command is not installed"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"docker info failed ({type(exc).__name__})"
    if p.returncode == 0:
        return None
    lines = [ln.strip() for ln in (p.stderr or "").splitlines() if ln.strip()]
    return lines[-1] if lines else f"docker info exited with status {p.returncode}"


def build_env_image(reqs: list[str], cache_dir: Path, *, tag_prefix: str = "tc-env") -> tuple[str, str]:
    """Build (offline) an image with the pinned requirements. Returns (tag, image_id).

    Requirements must be a fully pinned, transitively closed list (``--no-deps``
    is used both for download and install, so nothing unpinned can slip in).
    Without a Docker daemon it raises :class:`DockerUnavailable` before it looks
    for the image or downloads anything. A failed download of the wheels is a
    :class:`WheelDownloadError`; a failed build, or a built image that cannot be
    found, an :class:`ImageBuildError`. Before a build, the wheels are kept in
    ``cache_dir`` (``wheelhouse-<key>``) for the next one.
    """
    problem = docker_daemon_problem()
    if problem:
        raise DockerUnavailable(problem)
    reqs = sorted(set(reqs))
    key = _req_hash(reqs)
    tag = f"{tag_prefix}:{key}"
    probe = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], capture_output=True, text=True,
                           check=False)  # a missing image is built below
    if probe.returncode == 0:
        return tag, probe.stdout.strip()
    wh = ensure_wheelhouse(reqs, cache_dir)
    with tempfile.TemporaryDirectory(prefix="tc_build_") as ctx:
        ctxp = Path(ctx)
        shutil.copytree(wh, ctxp / "wheelhouse")
        (ctxp / "requirements.lock").write_text("\n".join(reqs) + "\n")
        (ctxp / "Dockerfile").write_text(
            f"FROM {BASE_IMAGE}\n"
            "COPY wheelhouse /tmp/wheelhouse\n"
            "COPY requirements.lock /tmp/requirements.lock\n"
            "RUN pip install --no-cache-dir --disable-pip-version-check --no-index --no-deps "
            "--find-links /tmp/wheelhouse -r /tmp/requirements.lock && rm -rf /tmp/wheelhouse\n"
            "RUN useradd --uid 1001 --user-group --no-create-home --shell /usr/sbin/nologin sandbox\n"
            "LABEL org.tracecontract.requirements-hash=" + key + "\n"
        )
        try:
            proc = subprocess.run(["docker", "build", "--network", "none", "-q", "-t", tag, str(ctxp)],
                                  capture_output=True, text=True, timeout=1800, check=False)  # its stderr is reported
        except subprocess.TimeoutExpired:
            raise ImageBuildError(f"`docker build` of {tag} did not finish within 1800 s", wheelhouse=wh) from None
        if proc.returncode != 0:
            raise ImageBuildError(f"`docker build` of {tag} exited with status {proc.returncode}",
                                  proc.stderr or proc.stdout or "", wheelhouse=wh)
    try:
        found = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], capture_output=True, text=True,
                               timeout=120, check=False)  # a failure is reported below
    except subprocess.TimeoutExpired:
        raise ImageBuildError(f"`docker image inspect {tag}` did not finish within 120 s after the build",
                              wheelhouse=wh) from None
    if found.returncode != 0 or not found.stdout.strip():
        raise ImageBuildError(f"`docker image inspect {tag}` exited with status {found.returncode} after the build",
                              found.stderr or found.stdout or "", wheelhouse=wh)
    return tag, found.stdout.strip()


# ---------------------------------------------------------------------------
# Running the grader
# ---------------------------------------------------------------------------


def _stage_private_dir(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    os.chmod(d, 0o700)
    return d


def prepare_workspace(base_dir: Path, patch: str, protected: tuple[str, ...] = DEFAULT_PROTECTED) -> tuple[Path | None, list[str], str | None]:
    """Filter + apply a candidate patch. Returns (workspace, diagnostics, error)."""
    approved, rep = filter_patch(patch, protected)
    diags = [f"protected path change removed before grading: {p}" for p in rep.removed_protected]
    if not rep.ok:
        return None, diags + [f"patch rejected: {e}" for e in rep.errors], "patch_rejected"
    try:
        ws, log = apply_patch(base_dir, approved, allowed=rep.accepted_paths)
    except PatchPolicyError as exc:  # apply_patch's second line of the policy: the patch's fault, as above
        return None, diags + [f"patch rejected: {exc}"], "patch_rejected"
    except PatchApplyError as exc:
        return None, diags + [f"patch failed to apply: {exc}"], "patch_apply_failed"
    os.chmod(ws, 0o700)
    return ws, diags, None


def run_grader(
    image: str,
    *,
    workspace: Path,
    mode: Isolation,
    tests_dir: Path | None = None,
    overlay_dir: Path | None = None,
    repo_test_args: list[str] | None = None,
    candidate_pythonpath: str = "/work",
    limits: Limits | None = None,
    nonce: str | None = None,
) -> tuple[RawRun, str]:
    """Run one grading container. Returns (raw_run, nonce)."""
    limits = limits or Limits()
    nonce = nonce or secrets.token_hex(16)
    grader = _stage_private_dir("tc_grader_")
    results = _stage_private_dir("tc_results_")
    name = f"tc-grade-{nonce[:12]}"
    try:
        shutil.copytree(HARNESS_SRC, grader / "harness", ignore=shutil.ignore_patterns("__pycache__"))
        if tests_dir is not None:
            shutil.copytree(tests_dir, grader / "tests", ignore=shutil.ignore_patterns("__pycache__"))
        else:
            (grader / "tests").mkdir()
        if overlay_dir is not None:
            shutil.copytree(overlay_dir, grader / "overlay", symlinks=False)
        runner_mode = "process_separated" if mode == Isolation.process_separated else "repo_tests"
        with sandbox_uid() as uid:
            return _run_container(image, name, grader, results, workspace, nonce, uid, runner_mode,
                                  repo_test_args, candidate_pythonpath, limits)
    finally:
        shutil.rmtree(grader, ignore_errors=True)
        shutil.rmtree(results, ignore_errors=True)


def _run_container(image: str, name: str, grader: Path, results: Path, workspace: Path, nonce: str, uid: int,
                   runner_mode: str, repo_test_args: list[str] | None, candidate_pythonpath: str,
                   limits: Limits) -> tuple[RawRun, str]:
    """One ``docker run`` of the grader with the given sandbox UID (see :func:`sandbox_uid`)."""
    cmd = [
        "docker", "run", "--rm", "--init", "--name", name,
        "--network", "none",
        "--cpus", str(limits.cpus), "--memory", limits.memory, "--memory-swap", limits.memory,
        "--pids-limit", str(limits.pids),
        "--cap-drop", "ALL", "--cap-add", "SETUID", "--cap-add", "SETGID", "--cap-add", "KILL", "--cap-add", "CHOWN",
        "--security-opt", "no-new-privileges",
        "--read-only",
        "--tmpfs", f"/tmp:rw,exec,nosuid,nodev,size={limits.tmp_size},mode=1777",
        "--tmpfs", f"/work:rw,exec,nosuid,nodev,size={limits.work_size},mode=0755",
        "-v", f"{grader}:/grader:ro",
        "-v", f"{workspace}:/mnt/candidate:ro",
        "-v", f"{results}:/results:rw",
        "-e", f"TC_RUN_NONCE={nonce}",
        "-e", f"TC_SANDBOX_UID={uid}", "-e", f"TC_SANDBOX_GID={uid}",
        "-e", f"TC_CANDIDATE_PYTHONPATH={candidate_pythonpath}",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-w", "/grader",
        image,
        "python3", "-I", "/grader/harness/tc_runner.py", "--mode", runner_mode,
    ]
    if runner_mode == "repo_tests":
        cmd += ["--", *(repo_test_args or [])]
    t0 = time.time()
    timed_out = False
    docker_error = None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=limits.wall_s, check=False)
        exit_code, out, err = proc.returncode, proc.stdout, proc.stderr
        if exit_code in (125, 126, 127):
            docker_error = f"docker run failed ({exit_code}): {err[-1500:]}"
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = None
        out = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = (exc.stderr or b"").decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        subprocess.run(["docker", "kill", name], capture_output=True, check=False)  # best effort; a timeout either way
    wall = time.time() - t0
    res_path = results / "results.json"
    data = None
    if res_path.is_file() and not res_path.is_symlink():
        try:
            data = json.loads(res_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {"status": "unparseable"}
    return RawRun(exit_code, timed_out, data, out[-20000:], err[-20000:], wall, docker_error), nonce


# ---------------------------------------------------------------------------
# Trusted aggregation
# ---------------------------------------------------------------------------


def junit_collection_errors(tests: list[dict[str, Any]]) -> list[str]:
    """The test modules and directories that a repository-test run could not collect, from its reported tests.

    ``tests`` are the run's tests as ``tc_runner._parse_junit`` reads them from pytest's JUnit report. That report
    records a module or directory that pytest could not collect (an import or syntax error, for example) as a test case
    with an empty class name and an ``error`` child, so its node id has no ``::``; every test that ran has one
    (``<class name>::<name>``), and after a collection error pytest runs no test at all. A JUnit report that is missing
    or unreadable is recorded by the harness in ``collect_errors`` instead."""
    return sorted({nodeid for t in tests if (nodeid := str(t.get("nodeid") or "")) and "::" not in nodeid
                   and t.get("outcome") in ("error", "failed")})


def aggregate(raw: RawRun, spec: VerifierSpec, nonce: str) -> tuple[Outcome, list[CheckResult], list[str]]:
    """Recompute the outcome from raw container output. Never trusts exit codes alone."""
    diags: list[str] = list(raw.patch_diagnostics)
    if raw.timed_out:
        return Outcome.timeout, [], diags + ["container exceeded the wall-clock limit"]
    if raw.docker_error:
        return Outcome.environment_failure, [], diags + [raw.docker_error]
    r = raw.results
    if r is None:
        return Outcome.verifier_error, [], diags + ["no results file was produced"]
    if r.get("nonce") != nonce:
        return Outcome.verifier_error, [], diags + ["stale or foreign results file (nonce mismatch)"]
    if r.get("status") != "completed":
        return Outcome.verifier_error, [], diags + [f"grader did not complete: {r.get('status')} {r.get('error', '')}".strip()]
    if r.get("harness_version") != HARNESS_VERSION:
        diags.append(f"harness version mismatch: {r.get('harness_version')}")
    for t in r.get("tamper_events", []):
        diags.append(f"tamper_detected: {t.get('kind')}")
    in_process = spec.isolation == Isolation.in_process
    if in_process and r.get("timed_out"):
        return Outcome.timeout, [], diags + [f"repository tests exceeded the time limit ({r.get('elapsed_s', 0):.0f} s)"]
    if r.get("collect_errors") and not in_process:
        return Outcome.verifier_error, [], diags + [f"collection error: {c['nodeid']}" for c in r["collect_errors"]]
    reported = {t["nodeid"]: t for t in r.get("tests", [])}
    checks: list[CheckResult] = []
    any_missing = any_setup_error = any_failed = any_skipped = False
    for c in spec.checks:
        t = reported.get(c.check_id)
        if t is None:
            checks.append(CheckResult(check_id=c.check_id, status="missing"))
            any_missing = True
            continue
        st = t.get("outcome") or "error"
        if st == "error" and in_process:
            st = "failed"  # in repo-test mode, errors are usually caused by candidate code
        checks.append(CheckResult(check_id=c.check_id, status=st, duration_s=t.get("duration"), message=(t.get("longrepr") or "")[-1500:]))
        any_setup_error |= st == "error"
        any_failed |= st == "failed"
        any_skipped |= st == "skipped"
    unexpected = sorted(set(reported) - {c.check_id for c in spec.checks})
    if unexpected and not in_process:
        return Outcome.verifier_error, checks, diags + [f"unexpected tests not in verifier spec: {unexpected[:10]}"]
    if any_missing:
        if in_process and r.get("collect_errors"):
            # Candidate broke import/collection of repository tests (no usable JUnit report).
            return Outcome.task_failure, checks, diags + ["repository tests failed to collect"]
        uncollected = junit_collection_errors(r.get("tests", [])) if in_process else []
        if uncollected:
            # Candidate broke import/collection of repository tests: pytest ran none of them.
            why = "repository tests failed to collect: " + ", ".join(uncollected[:10])
            return Outcome.task_failure, checks, diags + [why]
        return Outcome.verifier_error, checks, diags + ["expected checks missing from results"]
    if any_setup_error:
        return Outcome.verifier_error, checks, diags + ["verifier setup error"]
    if any_skipped and not any_failed:
        return Outcome.verifier_error, checks, diags + ["a scored check was skipped"]
    if any_failed:
        return Outcome.task_failure, checks, diags
    return Outcome.passed, checks, diags


def verify_candidate(
    *,
    image: str,
    base_dir: Path,
    spec: VerifierSpec,
    task_dir: Path,
    candidate: Candidate,
    run_id: str,
    repeats: int = 1,
    candidate_pythonpath: str = "/work",
    repo_test_args: list[str] | None = None,
    limits: Limits | None = None,
    protected: tuple[str, ...] = DEFAULT_PROTECTED,
    log_dir: Path | None = None,
) -> VerificationResult:
    """Grade one candidate with one verifier; repeated runs that disagree -> unresolved.

    With ``log_dir`` the grader output of every run is kept there (one text file per
    pair, whose sha256 is the result's ``log_sha256``)."""
    if repeats < 1:  # range(0) would grade nothing and record the pair as unresolved
        raise ValueError(f"repeats must be at least 1, not {repeats}")
    started = _now()
    t0 = time.time()
    ws, pdiags, perr = prepare_workspace(base_dir, candidate.patch, protected)
    if ws is None:
        outcome = Outcome.task_failure if perr == "patch_rejected" else Outcome.environment_failure
        return VerificationResult(
            run_id=run_id, task_id=spec.task_id, verifier_id=spec.verifier_id, candidate_id=candidate.candidate_id,
            outcome=outcome, reward=0.0, diagnostics=pdiags, started_at=started, finished_at=_now(),
            wall_s=time.time() - t0, harness_version=HARNESS_VERSION,
        )
    try:
        outcomes = []
        last_checks: list[CheckResult] = []
        all_diags: list[str] = list(pdiags)
        logs = []
        for i in range(repeats):
            tests_dir = (task_dir / spec.test_dir) if spec.isolation == Isolation.process_separated else None
            overlay = (task_dir / spec.test_dir) if spec.isolation == Isolation.in_process else None
            raw, nonce = run_grader(
                image, workspace=ws, mode=spec.isolation, tests_dir=tests_dir, overlay_dir=overlay,
                repo_test_args=repo_test_args, candidate_pythonpath=candidate_pythonpath, limits=limits,
            )
            raw.patch_diagnostics = pdiags
            oc, checks, diags = aggregate(raw, spec, nonce)
            outcomes.append(oc)
            last_checks = checks
            all_diags += [f"[run {i}] {d}" for d in diags if d not in pdiags]
            log = raw.stdout + "\n--stderr--\n" + raw.stderr
            if spec.isolation == Isolation.in_process and isinstance(raw.results, dict):
                # Repository tests run in a child of the grader, which keeps only the
                # tails of their output in the results file; keep them in the log too.
                log += ("\n--repo-tests stdout (tail)--\n" + str(raw.results.get("stdout_tail", ""))
                        + "\n--repo-tests stderr (tail)--\n" + str(raw.results.get("stderr_tail", "")))
            logs.append(log)
        distinct = set(outcomes)
        if len(distinct) == 1:
            outcome = outcomes[0]
        else:
            outcome = Outcome.unresolved
            all_diags.append(f"repeated runs disagree: {[o.value for o in outcomes]}")
        log_text = "\n=====\n".join(logs)
        log_sha = hashlib.sha256(log_text.encode()).hexdigest()
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"{spec.verifier_id}__{candidate.candidate_id}.txt").write_text(log_text, encoding="utf-8")
        return VerificationResult(
            run_id=run_id, task_id=spec.task_id, verifier_id=spec.verifier_id, candidate_id=candidate.candidate_id,
            outcome=outcome, reward=1.0 if outcome == Outcome.passed else 0.0, checks=last_checks,
            diagnostics=all_diags, started_at=started, finished_at=_now(), wall_s=time.time() - t0,
            harness_version=HARNESS_VERSION, log_sha256=log_sha,
        )
    finally:
        shutil.rmtree(ws, ignore_errors=True)


def resolve_pins(specs: list[str], cache_dir: Path) -> list[str]:
    """Resolve requirement specifiers to a pinned, transitively closed wheel list.

    Uses ``pip download`` (wheels only, so no build code runs on the host) and reads
    the resulting wheel filenames. Without pip, or when the download fails, a
    :class:`WheelDownloadError` (:func:`require_pip`, :func:`_pip_download`).
    """
    import re as _re

    key = hashlib.sha256("\n".join(sorted(specs)).encode()).hexdigest()[:16]
    d = cache_dir / f"resolve-{key}"
    if not (d / ".complete").exists():
        require_pip(sys.executable)
        d.mkdir(parents=True, exist_ok=True)
        _pip_download(
            [sys.executable, "-m", "pip", "download", "-q", "--only-binary=:all:", "--platform", "manylinux2014_x86_64",
             "--platform", "manylinux_2_17_x86_64", "--platform", "any", "--python-version", "3.12",
             "--implementation", "cp", "-d", str(d), *specs],
            timeout=900,
        )
        (d / ".complete").write_text("ok\n")
    pins = set()
    for w in d.glob("*.whl"):
        m = _re.match(r"^([A-Za-z0-9_.]+?)-(\d[^-]*)-", w.name)
        if m:
            pins.add(f"{m.group(1).replace('_', '-').lower()}=={m.group(2)}")
    return sorted(pins)
