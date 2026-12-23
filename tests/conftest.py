"""Shared test configuration: the ``requires_history`` marker, and no ``TRACECONTRACT_REPO`` (below).

A few tests read objects of the repository's git history: ``paper/make_tables.py --design`` recomputes the protocol's
early versions from their commits, and ``scripts/verify_frozen_inputs.py`` compares with the frozen and the release
commits. A shallow clone (``git clone --depth 1``, the default of many CI checkouts) and a source archive without
``.git`` lack those objects. Tests marked ``@pytest.mark.requires_history`` are skipped there, with the reason
``needs the full git history (git fetch --unshallow)``, instead of failing; everywhere else they run as before.
"""

from __future__ import annotations

import functools
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# The tests read this checkout's files: a TRACECONTRACT_REPO set in the shell would point the package (imported
# after this file is loaded) and every command the tests run at another clone (tracecontract.roots).
os.environ.pop("TRACECONTRACT_REPO", None)
# The frozen revision of scripts/verify_frozen_inputs.py; a clone that holds it holds the history these tests read.
HISTORY_COMMIT = "c5ede4c"
HISTORY_REASON = "needs the full git history (git fetch --unshallow)"


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)


@functools.lru_cache(maxsize=1)
def full_history() -> bool:
    """Whether the checkout is a git repository that is not shallow and holds ``HISTORY_COMMIT``."""
    try:
        shallow = _git("rev-parse", "--is-shallow-repository")
        return (shallow.returncode == 0 and shallow.stdout.strip() == "false"
                and _git("cat-file", "-e", f"{HISTORY_COMMIT}^{{commit}}").returncode == 0)
    except OSError:  # no git at all
        return False


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "requires_history: reads the repository's git history; skipped in a shallow "
                                       "clone or a source archive")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if any("requires_history" in item.keywords for item in items) and not full_history():
        skip = pytest.mark.skip(reason=HISTORY_REASON)
        for item in items:
            if "requires_history" in item.keywords:
                item.add_marker(skip)
