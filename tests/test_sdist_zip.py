"""natural_env.is_pure_python_sdist reads a ``.zip`` sdist's build files while the archive is open.

Before, the zip branch closed the archive before its build files were read, so a zip sdist with a setup.py,
pyproject.toml or setup.cfg raised ``ValueError: Attempt to use ZIP archive that was already closed`` (the function
catches no ValueError). A tar sdist was read correctly, and still is. Offline: the archives are made here.
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from tracecontract import natural_env as env

PURE = {"setup.py": "from setuptools import setup\nsetup(name='pkg')\n", "pkg/__init__.py": ""}
NATIVE = {"setup.py": "from setuptools import setup, Extension\nsetup(ext_modules=[Extension('x', ['x.c'])])\n",
          "x.c": "int x;"}
RUSTY = {"pyproject.toml": '[build-system]\nbuild-backend = "maturin"\n', "src/lib.rs": ""}


def _zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(f"pkg-1.0/{name}", text)
    return path


def _tar(path: Path, files: dict[str, str]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"pkg-1.0/{name}")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


@pytest.mark.parametrize("make,suffix", [(_zip, ".zip"), (_tar, ".tar.gz")])
def test_zip_and_tar_sdists_are_judged_alike(tmp_path, make, suffix):
    assert env.is_pure_python_sdist(make(tmp_path / f"pure-1.0{suffix}", PURE)) == (True, [])
    assert env.is_pure_python_sdist(make(tmp_path / f"native-1.0{suffix}", NATIVE)) == (
        False, ["native source or build file: x.c", "setup.py declares extension modules"])
    ok, why = env.is_pure_python_sdist(make(tmp_path / f"rusty-1.0{suffix}", RUSTY))
    assert not ok and "pyproject.toml names the native build tool maturin" in why


def test_an_unreadable_archive_is_a_reason(tmp_path):
    bad = tmp_path / "bad-1.0.zip"
    bad.write_bytes(b"not a zip")
    assert env.is_pure_python_sdist(bad) == (False, ["unreadable archive: BadZipFile"])
    assert env.is_pure_python_sdist(tmp_path / "missing-1.0.tar.gz") == (False, ["unreadable archive: FileNotFoundError"])
