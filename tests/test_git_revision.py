"""The git revision an analysis records (``analysis._git_revision``; also used by scripts/exploratory_reanalysis.py)
and a grading run records (``evaluate.code_revision``) follow the convention of ``bench._git_revision``: the HEAD
commit, ``+dirty`` when tracked files differ from it or when ``git status`` fails, and no revision outside a repository
or before its first commit (``unknown`` in a run's manifest)."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from tracecontract import analysis, bench, evaluate

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _git(cwd, *args) -> str:
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))  # no repository above tmp_path is found
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    return r


def _both(path) -> tuple[str | None, str | None]:
    """The analysis' and the bench's revision, after checking that a grading run records the same (or ``unknown``)."""
    rev = analysis._git_revision(path)
    assert evaluate.code_revision(path) == (rev if rev is not None else "unknown")
    return rev, bench._git_revision(path)


def test_no_revision_outside_a_repository_or_before_the_first_commit(tmp_path, repo):
    (tmp_path / "plain").mkdir()
    assert _both(tmp_path / "plain") == (None, None)
    assert _both(tmp_path / "missing") == (None, None)
    assert _both(repo) == (None, None)  # git rev-parse HEAD prints "HEAD" there, and fails


def test_the_head_commit_and_dirty_tracked_files(repo):
    (repo / "f.py").write_text("x = 1\n")
    _git(repo, "add", "f.py")
    _git(repo, "commit", "-q", "-m", "c")
    rev = _git(repo, "rev-parse", "HEAD")
    assert _both(repo) == (rev, rev)
    (repo / "new.py").write_text("y = 2\n")  # an untracked file is not the code that ran
    assert _both(repo) == (rev, rev)
    (repo / "f.py").write_text("x = 2\n")
    assert _both(repo) == (rev + "+dirty", rev + "+dirty")


def test_a_failing_git_status_cannot_show_a_clean_tree(repo):
    (repo / "f.py").write_text("x = 1\n")
    _git(repo, "add", "f.py")
    _git(repo, "commit", "-q", "-m", "c")
    rev = _git(repo, "rev-parse", "HEAD")
    (repo / ".git" / "index").write_bytes(b"not an index")  # git status fails; git rev-parse HEAD does not
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, check=False)
    assert status.returncode != 0
    assert _both(repo) == (rev + "+dirty", rev + "+dirty")
