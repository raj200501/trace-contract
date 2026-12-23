"""The host's ``pip`` for the sandbox images' wheels (docker_runner.ensure_wheelhouse, resolve_pins and
natural_env.build_image): without pip, an error that says what is missing and how to install it, before any
directory is made; a failed ``pip download``, an error with the command and the end of pip's output, and the
wheelhouse is not marked complete.

Offline: ``subprocess.run`` is replaced, except in the one test that asks a real interpreter without pip (a stdlib
venv made here, ``--without-pip``).
"""

from __future__ import annotations

import shlex
import subprocess
import sys
import venv
from pathlib import Path

import pytest

from tracecontract import natural_env
from tracecontract.sandbox import docker_runner as dr

NO_PIP = f"{sys.executable}: No module named pip"


class Host:
    """A fake ``subprocess.run``: ``python -m pip --version`` answers ``pip``; ``pip download`` answers ``download``
    (a status and stderr, and on success the wheels it writes into ``-d``). Every command is kept in ``commands``."""

    def __init__(self, *, pip=(0, ""), download=(0, "", ("pydantic-2.14.3-py3-none-any.whl",))):
        self.pip, self.download, self.commands = pip, download, []

    def __call__(self, cmd, **kwargs):
        self.commands.append(cmd)
        assert cmd[1:3] == ["-m", "pip"], cmd
        if cmd[3] == "--version":
            assert kwargs.get("check") is False
            status, err = self.pip
            return subprocess.CompletedProcess(cmd, status, "pip 25.0 from ...\n" if status == 0 else "", err)
        assert cmd[3] == "download" and kwargs.get("check") is True
        status, err, wheels = self.download
        if status:
            raise subprocess.CalledProcessError(status, cmd, "", err)
        d = Path(cmd[cmd.index("-d") + 1])
        for w in wheels:
            (d / w).write_bytes(b"wheel")
        return subprocess.CompletedProcess(cmd, 0, "", "")


@pytest.fixture
def host(monkeypatch):
    def install(**kwargs) -> Host:
        fake = Host(**kwargs)
        monkeypatch.setattr(dr.subprocess, "run", fake)
        return fake
    return install


def test_pip_problem_says_why_pip_cannot_run(host, monkeypatch):
    host()
    assert dr.pip_problem() is None
    host(pip=(1, f"some warning\n{NO_PIP}\n\n"))
    assert dr.pip_problem() == NO_PIP
    host(pip=(3, ""))
    assert dr.pip_problem() == "exit status 3"

    def missing(cmd, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", cmd[0])

    monkeypatch.setattr(dr.subprocess, "run", missing)
    assert dr.pip_problem("/no/python") == "FileNotFoundError: [Errno 2] No such file or directory: '/no/python'"


def test_an_interpreter_without_pip_is_named_with_the_fix(tmp_path):
    """A real interpreter without pip (a stdlib venv made ``--without-pip``): the check runs it and fails."""
    venv.create(tmp_path / "venv", with_pip=False)
    python = str(tmp_path / "venv" / "bin" / "python")
    assert dr.pip_problem(python) == f"{python}: No module named pip"
    with pytest.raises(dr.WheelDownloadError) as e:
        dr.require_pip(python)
    assert str(e.value) == (
        f"the host downloads the sandbox images' pinned wheels with `{python} -m pip`, but `{python} -m pip --version` "
        f"failed ({python}: No module named pip); install pip into that environment with `uv pip install --python "
        f"{python} 'pip>=24'` (pip is one of the package's dependencies, so installing the package with its "
        "dependencies also installs it)")
    assert dr.pip_problem(sys.executable) is None  # this environment has it: a dependency of the package


def test_ensure_wheelhouse_without_pip_makes_nothing(host, tmp_path):
    fake = host(pip=(1, NO_PIP))
    with pytest.raises(dr.WheelDownloadError, match=r"No module named pip\); install pip into that environment"):
        dr.ensure_wheelhouse(["pydantic==2.14.3"], tmp_path / "cache")
    assert not (tmp_path / "cache").exists()
    assert [c[3] for c in fake.commands] == ["--version"]


def test_a_failed_download_names_the_command_and_the_end_of_its_output(host, tmp_path):
    err = "x" * 5000 + "\nERROR: Could not find a version that satisfies the requirement nosuch==9\n"
    fake = host(download=(1, err, ()))
    with pytest.raises(dr.WheelDownloadError) as e:
        dr.ensure_wheelhouse(["nosuch==9"], tmp_path)
    cmd = fake.commands[-1]
    head, tail = str(e.value).split("\n", 1)
    assert head == f"`{shlex.join(cmd)}` exited with status 1; the end of its output:"
    assert tail.endswith("ERROR: Could not find a version that satisfies the requirement nosuch==9")
    assert len(tail) == 2000
    (wh,) = tmp_path.iterdir()
    assert wh.name.startswith("wheelhouse-") and not (wh / ".complete").exists()
    host(download=(2, "", ()))
    with pytest.raises(dr.WheelDownloadError, match=r"exited with status 2; the end of its output:\n\(no output\)$"):
        dr.ensure_wheelhouse(["nosuch==9"], tmp_path)


def test_a_complete_wheelhouse_is_kept_and_not_downloaded_again(host, tmp_path):
    fake = host()
    wh = dr.ensure_wheelhouse(["b==2", "a==1"], tmp_path)
    assert (wh / ".complete").read_text() == "a==1\nb==2\n"
    assert [c[3] for c in fake.commands] == ["--version", "download"]
    assert fake.commands[1][0] == sys.executable and "--no-deps" in fake.commands[1]
    again = host(pip=(1, NO_PIP))  # not asked: the wheelhouse is complete
    assert dr.ensure_wheelhouse(["a==1", "b==2"], tmp_path) == wh and again.commands == []


def test_resolve_pins_checks_pip_and_reports_a_failed_download(host, tmp_path):
    host(pip=(1, NO_PIP))
    with pytest.raises(dr.WheelDownloadError, match="No module named pip"):
        dr.resolve_pins(["pydantic>=2.7"], tmp_path / "resolve")
    assert not (tmp_path / "resolve").exists()
    host(download=(1, "ERROR: No matching distribution found for pydantic>=99\n", ()))
    with pytest.raises(dr.WheelDownloadError, match="No matching distribution found for pydantic>=99$"):
        dr.resolve_pins(["pydantic>=99"], tmp_path / "resolve")
    host(download=(0, "", ("pydantic-2.14.3-py3-none-any.whl", "typing_extensions-4.15.0-py3-none-any.whl")))
    assert dr.resolve_pins(["pydantic>=2.7"], tmp_path / "resolve2") == ["pydantic==2.14.3", "typing-extensions==4.15.0"]


def test_build_image_checks_pip_before_a_real_build(monkeypatch, tmp_path):
    """natural_env.build_image downloads with this Python's pip: without it, a WheelDownloadError (a setup error), not
    a rejection of the family; a stub build (the tests' fakes) is not checked."""
    asked: list = []

    def no_pip(python):
        asked.append(python)
        raise dr.WheelDownloadError(f"`{python} -m pip --version` failed")

    def run(cmd, **kwargs):
        raise AssertionError("no download without pip")

    monkeypatch.setattr(dr, "require_pip", no_pip)
    with pytest.raises(dr.WheelDownloadError, match="-m pip --version` failed"):
        natural_env.build_image(["a==1"], tmp_path, run=run)
    assert asked == [sys.executable] and list(tmp_path.iterdir()) == []

    def fill(cmd, **kwargs):
        (Path(cmd[cmd.index("-d") + 1]) / "a-1-py3-none-any.whl").write_bytes(b"w")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    got = natural_env.build_image(["a==1"], tmp_path, run=fill, build=lambda reqs, cache: ("tc-env:x", "sha256:0"))
    assert got["image"] == "tc-env:x" and asked == [sys.executable]  # the stub build was not checked
