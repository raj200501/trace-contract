"""scripts/b1_upstream_checks.py: a collection in the sandbox that fails, or that would record an empty upstream set,
is refused before anything is written; every task named is collected before the first file is written; and a complete
collection writes the file as the committed ones are written.

Offline: the image build and the sandbox's ``docker run`` are replaced, and each task is a temporary copy of a recorded
task (its task.json and B1 spec only), so no file under tasks/ is touched.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("b1_upstream_checks", ROOT / "scripts" / "b1_upstream_checks.py")
b1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b1)

UPSTREAM = Path("verifiers") / "repo_tests" / "upstream_check_ids.json"
TASKS = ("CS-01", "CS-02", "CS-03", "CS-04")


def _task(tmp_path: Path, tid: str) -> Path:
    """A copy of tasks/<tid> that holds its task.json and B1 spec only (no upstream_check_ids.json)."""
    src, dst = ROOT / "tasks" / tid, tmp_path / "tasks" / tid
    (dst / "verifiers" / "repo_tests").mkdir(parents=True)
    shutil.copyfile(src / "task.json", dst / "task.json")
    shutil.copyfile(src / "verifiers" / "repo_tests" / "spec.json", dst / "verifiers" / "repo_tests" / "spec.json")
    return dst


def _nodeid(check_id: str) -> str:
    """The pytest node id, as ``--collect-only -q`` prints it, whose grader check id is ``check_id``."""
    module, rest = check_id.split("::", 1)
    nodeid = module.replace(".", "/") + ".py::" + rest
    assert b1.junit_id(nodeid) == check_id
    return nodeid


def _b1_checks(tid: str) -> list[str]:
    return [c["check_id"] for c in json.loads((ROOT / "tasks" / tid / "verifiers/repo_tests/spec.json").read_text())["checks"]]


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Replace the image build and ``subprocess.run``: ``sandbox[task id] = (status, stdout, stderr)`` is what the
    collection of that task gives; every command run is kept in ``sandbox["commands"]``."""
    answers: dict = {"commands": []}

    def build(reqs, cache_dir):
        assert cache_dir == tmp_path / "cache" / "images"
        return "tc-env:fake", "sha256:" + "0" * 64

    def run(cmd, **kwargs):
        assert cmd[:2] == ["docker", "run"] and kwargs.get("check") is False
        answers["commands"].append(cmd)
        mount = next(a for a in cmd if a.endswith(":/work:ro"))
        status, out, err = answers[Path(mount.split(":")[0]).name]
        return subprocess.CompletedProcess(cmd, status, out, err)

    monkeypatch.setattr(b1, "build_env_image", build)
    monkeypatch.setattr(b1.subprocess, "run", run)
    monkeypatch.setattr(b1, "SNAPSHOTS", tmp_path / "snapshots")
    monkeypatch.setattr(b1, "CACHE", tmp_path / "cache")
    return answers


STDERR = "\n".join(f"line {i}" for i in range(1, 31)) + "\nERROR collecting tests/test_broken.py\n"


@pytest.mark.parametrize("status", [2, 4, 5, 125])
def test_a_collection_that_fails_is_refused_and_nothing_is_written(tmp_path, sandbox, status):
    task = _task(tmp_path, "CS-01")
    some = "\n".join(_nodeid(c) for c in _b1_checks("CS-01")[:3]) + "\n"
    sandbox["CS-01"] = (status, some, STDERR)  # a few ids on stdout, as a run interrupted by a collection error has
    with pytest.raises(SystemExit) as e:
        b1.main(str(task))
    msg = str(e.value)
    assert msg.startswith("b1_upstream_checks refused, nothing written: CS-01: the collection in the sandbox exited "
                          f"with status {status};")
    assert msg.endswith("line 30\nERROR collecting tests/test_broken.py")  # the last lines of stderr
    assert "\nline 17\n" in msg and "line 16" not in msg  # 15 lines of it: line 17 to line 30 and the error
    assert not (task / UPSTREAM).exists()


def test_a_collection_without_stderr_still_says_so(tmp_path, sandbox):
    task = _task(tmp_path, "CS-01")
    sandbox["CS-01"] = (125, "", "")
    with pytest.raises(SystemExit, match=r"exited with status 125; the last lines of its stderr:\n\(no stderr\)$"):
        b1.main(str(task))
    assert not (task / UPSTREAM).exists()


def test_an_empty_upstream_set_is_refused(tmp_path, sandbox):
    task = _task(tmp_path, "CS-01")
    sandbox["CS-01"] = (0, "\nno tests collected in 0.01s\n", "")
    with pytest.raises(SystemExit, match="CS-01: the collection exited with status 0 but listed no test id$"):
        b1.main(str(task))
    sandbox["CS-01"] = (0, "tests/test_other.py::test_a\ntests/test_other.py::test_b\n", "")
    with pytest.raises(SystemExit, match="none of the 2 collected test ids is one of B1's 737 check ids, so the upstream "
                                         "set would be empty$"):
        b1.main(str(task))
    assert not (task / UPSTREAM).exists()


def test_every_task_is_collected_before_the_first_file_is_written(tmp_path, sandbox):
    first, second = _task(tmp_path, "CS-01"), _task(tmp_path, "CS-04")
    sandbox["CS-01"] = (0, "".join(_nodeid(c) + "\n" for c in _b1_checks("CS-01")), "")  # complete
    sandbox["CS-04"] = (2, "", "ERROR collecting tests/test_more.py\n")
    before = b"an earlier record\n"
    (second / UPSTREAM).write_bytes(before)
    with pytest.raises(SystemExit, match="refused, nothing written: CS-04: the collection in the sandbox exited with "
                                         "status 2"):
        b1.main(str(first), str(second))
    assert not (first / UPSTREAM).exists() and (second / UPSTREAM).read_bytes() == before
    assert len(sandbox["commands"]) == 2


@pytest.mark.parametrize("tid", TASKS)
def test_a_complete_collection_writes_the_file_as_the_committed_one(tmp_path, sandbox, capsys, tid):
    """Given the base commit's ids that the committed file lists (and a test that B1 does not have), the script writes
    the committed bytes again."""
    task = _task(tmp_path, tid)
    recorded = ROOT / "tasks" / tid / UPSTREAM
    ids = json.loads(recorded.read_text())["upstream_check_ids"]
    out = "".join(_nodeid(c) + "\n" for c in ids) + "tests/test_only_upstream.py::test_x\n\n1 test collected\n"
    sandbox[tid] = (0, out, "")
    b1.main(str(task))
    assert (task / UPSTREAM).read_bytes() == recorded.read_bytes()
    assert capsys.readouterr().out.startswith(f"{tid} {{'n_b1_checks': ")


def test_the_sandbox_has_the_limits_of_sandbox_pytest(tmp_path, sandbox):
    """--init, --memory 2g and --pids-limit 256, as ``tracecontract sandbox-pytest`` sets for the same kind of
    container, besides the network, capability, file-system and user restrictions it had."""
    task = _task(tmp_path, "CS-01")
    sandbox["CS-01"] = (0, _nodeid(_b1_checks("CS-01")[0]) + "\n", "")
    b1.main(str(task))
    (cmd,) = sandbox["commands"]
    flags = " ".join(cmd[:cmd.index("tc-env:fake")])
    for want in ("--rm --init", "--network none", "--cap-drop ALL", "--security-opt no-new-privileges",
                 "--memory 2g", "--pids-limit 256", "--read-only", "--user 1001:1001",
                 f"-v {tmp_path.resolve() / 'snapshots' / 'CS-01'}:/work:ro"):
        assert want in flags, want
    assert cmd[cmd.index("tc-env:fake") + 1:][:6] == ["python", "-m", "pytest", "-p", "no:cacheprovider", "--collect-only"]
