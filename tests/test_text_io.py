"""Text that the command line and the scripts read or write is UTF-8 whatever the locale, and a patch file keeps its
bytes (the code review of ``086dc46``, D104); so is the text of the package and of the paper's scripts (D112).

* ``add-candidate --patch-file`` stores the file's bytes, decoded as strict UTF-8: a carriage return stays (a diff of
  a CRLF file applies only with it), a file whose every LF became CRLF, or every LF a CR, is stored as git wrote it,
  a UTF-8 patch is the same text under a Latin-1 locale, and a file that is not UTF-8 is refused on one line with
  nothing written.
* ``render-session`` and ``export-gen-workspace`` write UTF-8, and the bytes they write in a UTF-8 locale.
* ``sandbox-python`` and ``sandbox-pytest`` decode the sandbox's output as UTF-8 and replace a byte that is not.
* ``make_agent_workspace.py`` compares the paths of a workspace's base commit with its snapshot's as Python decodes
  file names, whatever the locale.
* No ``read_text``, ``write_text`` or ``open`` of a text file in the package, the scripts of ``scripts/`` or those of
  ``paper/`` leaves the encoding to the locale, nor does any other read or write of text that the sweep looks for
  (compressed files, ``io.TextIOWrapper``, temporary files), and each subprocess call there in text mode names the
  encoding of the child's output (``NOT_SWEPT`` lists the files left out, each with its reason).

A command runs under a locale whose encoding is not UTF-8 in one of two ways, and each test names the way in its
assertion messages. Where the locale is installed (a Latin-1 one, e.g. ``en_US.ISO-8859-1``, or the C locale, whose
encoding is ASCII), the command runs in a child process with ``LC_ALL`` set to it, ``PYTHONUTF8=0`` and
``PYTHONCOERCECLOCALE=0`` (``PYTHONIOENCODING`` unset). Where it is not, the command runs in this process with the
locale simulated: ``locale.getpreferredencoding`` and ``locale.getencoding`` answer the encoding, and so does
``io.text_encoding``, which pathlib's ``read_text`` and ``write_text`` ask for a missing encoding. (A monkeypatch of
the ``locale`` module alone does not reach ``open()``, whose default CPython takes from the C runtime; a bare ``open()``
without an encoding is not reached by the simulation at all, and the sweep at the end of this file covers it.)
"""

from __future__ import annotations

import ast
import codecs
import hashlib
import importlib.util
import io
import json
import locale
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tracecontract import cli
from tracecontract.schemas import Candidate, Population, SnapshotSource, TaskManifest
from tracecontract.store import dump, load
from tracecontract.tasks import render_session, session_for_task

REPO = Path(__file__).resolve().parents[1]
LATIN1_LOCALES = ("en_US.ISO-8859-1", "en_US.iso88591", "de_DE.ISO-8859-1", "fr_FR.ISO-8859-1", "en_US")
# The sweep at the end of this file reads every Python file of src/tracecontract/, scripts/ and paper/ but these
# (paths relative to the repository; one that ends in "/" is a directory):
NOT_SWEPT = {
    # hash-locked (CONTRIBUTING.md, "Code locks"): records hold their sha256, so they are not edited
    "scripts/mutation_probe.py", "scripts/mutation_audit_analysis.py", "scripts/exploratory_reanalysis.py",
    # the sandbox harness, whose bytes are tied to the harness version that graded the runs (CONTRIBUTING.md, "Code
    # locks"): a change to it is a new harness version
    "src/tracecontract/sandbox/harness/",
    # left for the entries after D112 that change these files (the patch handling and the publication scan)
    "scripts/scan_tracked_files.py", "src/tracecontract/patches.py", "src/tracecontract/sandbox/docker_runner.py",
}
# Swept for its files, not for its subprocess call: it is hash-locked (the training selection), and the call reads the
# JSON that json.dumps writes in ASCII.
PROCESSES_NOT_SWEPT = {"scripts/build_training_selection.py"}


# --------------------------------------------------------------------------- locales


def _child_env(**extra: str) -> dict[str, str]:
    """This process's environment without its locale, its encoding settings and the repository override (which
    ``conftest.py`` removes from this process too)."""
    drop = ("LANG", "LANGUAGE", "PYTHONIOENCODING", "PYTHONUTF8", "PYTHONCOERCECLOCALE")
    env = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith(("LC_", "TRACECONTRACT"))}
    return {**env, "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", **extra}


def _default_encoding(env: dict[str, str]) -> str | None:
    """The encoding that ``open()`` takes by default in a child process with ``env``, by its codec name."""
    p = subprocess.run([sys.executable, "-c", "import os; print(open(os.devnull).encoding)"], env=env,
                       capture_output=True, text=True, timeout=60, check=False)
    try:
        return codecs.lookup(p.stdout.strip()).name if p.returncode == 0 else None
    except LookupError:
        return None


@dataclass(frozen=True)
class Locale:
    kind: str  # "latin-1" or "ascii"
    codec: str  # the codec's name, as codecs.lookup gives it
    env: dict[str, str] | None  # a child's environment with the locale; None where it is simulated

    @property
    def how(self) -> str:
        if self.env is None:
            return f"{self.kind}, simulated in this process (no such locale is installed)"
        return f"{self.kind}, in a child process with LC_ALL={self.env['LC_ALL']}"


_LOCALES: dict[str, Locale] = {}


def _locale(kind: str) -> Locale:
    if kind not in _LOCALES:
        codec = {"latin-1": "iso8859-1", "ascii": "ascii"}[kind]
        envs = (_child_env(LC_ALL=name) for name in (LATIN1_LOCALES if kind == "latin-1" else ("C", "POSIX")))
        _LOCALES[kind] = Locale(kind, codec, next((e for e in envs if _default_encoding(e) == codec), None))
    return _LOCALES[kind]


@pytest.fixture(params=["latin-1", "ascii"])
def non_utf8(request) -> Locale:
    return _locale(request.param)


def _simulate(monkeypatch, codec: str) -> None:
    monkeypatch.setattr(io, "text_encoding", lambda encoding, stacklevel=2: codec if encoding is None else encoding)
    monkeypatch.setattr(locale, "getpreferredencoding", lambda do_setlocale=True: codec)
    monkeypatch.setattr(locale, "getencoding", lambda: codec)


def _tracecontract(loc: Locale | None, argv: list[str], monkeypatch, *, child: bool = True) -> tuple[int, str]:
    """``tracecontract argv`` under the locale ``loc`` (``None``: this process's own): its exit status and its last
    line on stderr but a checkout warning (a refusal). ``child=False`` runs it in this process, with the locale
    simulated."""
    if loc is not None and loc.env is not None and child:
        p = subprocess.run([sys.executable, "-m", "tracecontract", *argv], env=loc.env, cwd=REPO, capture_output=True,
                           timeout=600, check=False)
        err = p.stderr.decode(loc.codec, errors="replace")
        assert "Traceback" not in err, err
        lines = [x for x in err.strip().splitlines() if not x.startswith("tracecontract: warning:")]
        return p.returncode, (lines or [""])[-1]
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    with monkeypatch.context() as mp:
        if loc is not None:
            _simulate(mp, loc.codec)
        try:
            cli.main(argv)
        except SystemExit as exc:
            return (1, exc.code) if isinstance(exc.code, str) else (exc.code or 0, "")
    return 0, ""


def test_the_locales_are_what_they_claim(non_utf8):
    """Where a locale is installed, a child process's default encoding is the locale's; where it is simulated, this
    process's pathlib reads and writes with it."""
    if non_utf8.env is not None:
        assert _default_encoding(non_utf8.env) == non_utf8.codec, non_utf8.how
    else:
        with pytest.MonkeyPatch.context() as mp:
            _simulate(mp, non_utf8.codec)
            assert codecs.lookup(io.text_encoding(None)).name == non_utf8.codec, non_utf8.how


# --------------------------------------------------------------------------- add-candidate --patch-file


def _task(root: Path) -> Path:
    """A task of the fixture population with no verifier and no candidate."""
    td = root / "FX-31"
    td.mkdir(parents=True)
    dump(TaskManifest(task_id="FX-31", family_id="FX-31", population=Population.fixture, status="draft",
                      provenance="p.json", snapshot_source=SnapshotSource(repo_url="https://example.invalid/x",
                                                                          commit="0" * 40),
                      env_requirements=["pytest==8.3.5"]), td / "task.json")
    return td


def _git_diff(root: Path, before: bytes, after: bytes) -> tuple[Path, bytes]:
    """A base directory with ``pkg/m.py`` holding ``before``, and the bytes of ``git diff`` to ``after``."""
    base = root / "base"
    (base / "pkg").mkdir(parents=True)
    (base / "pkg" / "m.py").write_bytes(before)
    work = root / "work"
    shutil.copytree(base, work)
    git = ["git", "-c", "core.autocrlf=false", "-c", "core.quotePath=false"]
    subprocess.run([*git, "init", "-q"], cwd=work, check=True)
    subprocess.run([*git, "add", "-A"], cwd=work, check=True)
    (work / "pkg" / "m.py").write_bytes(after)
    raw = subprocess.run([*git, "diff", "--no-color"], cwd=work, capture_output=True, check=True).stdout
    return base, raw


def _add(td: Path, cid: str, patch_file: Path) -> list[str]:
    return ["add-candidate", str(td), cid, "--origin", "reference", "--split", "dev", "--produced-by", "x",
            "--patch-file", str(patch_file)]


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): "dir" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*"))}


def test_a_patch_file_of_a_crlf_file_keeps_its_carriage_returns_and_applies(tmp_path, capsys, monkeypatch):
    """``git diff > fix.patch`` of a file with CRLF line ends holds a carriage return on each line of the file; the
    candidate's patch is the file's bytes, its sha256 theirs, and it applies to the base."""
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    td = _task(tmp_path / "tasks")
    base, raw = _git_diff(tmp_path, b"A = 1\r\nB = 2\r\nC = 3\r\n", b"A = 1\r\nB = 20\r\nC = 3\r\n")
    assert raw.count(b"\r") == 4
    pf = tmp_path / "fix.patch"
    pf.write_bytes(raw)
    cli.main(_add(td, "c-crlf", pf))
    out = json.loads(capsys.readouterr().out)
    c = load(td / "candidates" / "c-crlf.json", Candidate)
    assert c.patch.encode("utf-8") == raw, "the carriage returns were dropped"
    assert c.patch_sha256 == out["patch_sha256"] == hashlib.sha256(raw).hexdigest()
    stored = tmp_path / "stored.patch"
    stored.write_bytes(c.patch.encode("utf-8"))
    subprocess.run(["git", "init", "-q"], cwd=base, check=True)  # git applies relative to the base, wherever it lies
    applied = subprocess.run(["git", "apply", str(stored)], cwd=base, capture_output=True, text=True, check=False)
    assert applied.returncode == 0, applied.stderr
    assert (base / "pkg" / "m.py").read_bytes() == b"A = 1\r\nB = 20\r\nC = 3\r\n"


@pytest.mark.parametrize("crlf_file", [False, True], ids=["an LF file", "a CRLF file"])
def test_a_patch_file_converted_to_crlf_as_a_whole_is_stored_as_git_wrote_it(tmp_path, capsys, monkeypatch, crlf_file):
    """A patch file whose every LF became CRLF ends its ``diff --git`` and ``@@`` lines in a carriage return, which git
    never writes; each CRLF is read as an LF, so the stored patch is git's and applies, to an LF file and to a CRLF file
    alike. A conversion that leaves an existing CRLF as it is (an editor, unix2dos) or drops a line's own carriage
    return (a PowerShell redirect) still loses a CRLF file's carriage returns."""
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    td = _task(tmp_path / "tasks")
    eol = b"\r\n" if crlf_file else b"\n"
    base, raw = _git_diff(tmp_path, b"A = 1" + eol + b"B = 2" + eol, b"A = 1" + eol + b"B = 20" + eol)
    pf = tmp_path / "fix.patch"
    pf.write_bytes(raw.replace(b"\n", b"\r\n"))
    cli.main(_add(td, "c-converted", pf))
    capsys.readouterr()
    c = load(td / "candidates" / "c-converted.json", Candidate)
    assert c.patch.encode("utf-8") == raw
    stored = tmp_path / "stored.patch"
    stored.write_bytes(c.patch.encode("utf-8"))
    subprocess.run(["git", "init", "-q"], cwd=base, check=True)
    applied = subprocess.run(["git", "apply", str(stored)], cwd=base, capture_output=True, text=True, check=False)
    assert applied.returncode == 0, applied.stderr
    assert (base / "pkg" / "m.py").read_bytes() == b"A = 1" + eol + b"B = 20" + eol


def test_a_patch_file_converted_to_cr_line_ends_is_stored_as_git_wrote_it(tmp_path, capsys, monkeypatch):
    """A patch file with CR line ends only (no line feed at all) was read back to LF by the universal newlines of the
    old read, and applied; it is read with each CR as an LF, so it is stored as git wrote it."""
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    td = _task(tmp_path / "tasks")
    _, raw = _git_diff(tmp_path, b"A = 1\nB = 2\n", b"A = 1\nB = 20\n")
    pf = tmp_path / "fix.patch"
    pf.write_bytes(raw.replace(b"\n", b"\r"))
    cli.main(_add(td, "c-cr", pf))
    capsys.readouterr()
    assert load(td / "candidates" / "c-cr.json", Candidate).patch.encode("utf-8") == raw


def test_a_utf8_patch_file_is_stored_as_it_is_under_a_locale_that_is_not_utf8(tmp_path, monkeypatch, non_utf8):
    """Under a Latin-1 locale the patch was read as Latin-1 and stored as mojibake with another sha256; under the C
    locale (ASCII) a valid patch was refused."""
    td = _task(tmp_path / "tasks")
    _, raw = _git_diff(tmp_path, b'MSG = "x"\n', 'MSG = "caf\u00e9 \u2192 \u00d7"\n'.encode())
    pf = tmp_path / "fix.patch"
    pf.write_bytes(raw)
    status, message = _tracecontract(non_utf8, _add(td, "c-utf8", pf), monkeypatch)
    assert (status, message) == (0, ""), non_utf8.how
    c = load(td / "candidates" / "c-utf8.json", Candidate)
    assert c.patch.encode("utf-8") == raw, f"the patch's text changed ({non_utf8.how})"
    assert '+MSG = "caf\u00e9 \u2192 \u00d7"' in c.patch.splitlines()
    assert c.patch_sha256 == hashlib.sha256(raw).hexdigest(), non_utf8.how


@pytest.mark.parametrize("where", ["latin-1", "this process's locale"])
def test_a_patch_file_that_is_not_utf8_is_refused_on_one_line_and_nothing_is_written(tmp_path, monkeypatch, where):
    """A diff of a Latin-1 file is not UTF-8. Under a Latin-1 locale it was taken byte for byte as Latin-1 text and
    stored, as UTF-8, with another sha256."""
    loc = _locale("latin-1") if where == "latin-1" else None
    td = _task(tmp_path / "tasks")
    _, raw = _git_diff(tmp_path, b'MSG = "x"\n', 'MSG = "caf\u00e9"\n'.encode("latin-1"))
    pf = tmp_path / "latin1.patch"
    pf.write_bytes(raw)
    offset = raw.index(b"\xe9")
    before = _tree(tmp_path)
    status, message = _tracecontract(loc, _add(td, "c-latin1", pf), monkeypatch)
    how = loc.how if loc is not None else where
    assert status == 1, f"accepted ({how})"
    assert message == (f"add-candidate refused, nothing written: --patch-file {pf} is not UTF-8 text (byte 0xe9 at "
                       f"offset {offset}: invalid continuation byte); a candidate's patch is stored as UTF-8"), how
    assert _tree(tmp_path) == before


# --------------------------------------------------------------------------- render-session, export-gen-workspace


@pytest.mark.parametrize("task", ["CS-02", "CS-04"])
def test_render_session_writes_utf8_under_a_locale_that_is_not_utf8(tmp_path, monkeypatch, non_utf8, task):
    """CS-02's session holds an em dash, which Latin-1 and ASCII lack: the write raised UnicodeEncodeError and left
    an empty file. CS-04's holds a multiplication sign, which Latin-1 has: the file was Latin-1, one byte short."""
    out = tmp_path / f"{task}.txt"
    status, message = _tracecontract(non_utf8, ["render-session", str(REPO / "tasks" / task), "--out", str(out)],
                                     monkeypatch)
    assert (status, message) == (0, ""), non_utf8.how
    expected = render_session(session_for_task(REPO / "tasks" / task, REPO)).encode("utf-8")
    assert out.read_bytes() == expected, f"not the UTF-8 rendering ({non_utf8.how})"


def test_export_gen_workspace_writes_utf8_files_under_a_locale_that_is_not_utf8(tmp_path, monkeypatch, non_utf8):
    """Its text files (the sessions, the instruction, the contract and the reference diff with its tests, whose
    strings in CS-02 are Japanese) are the bytes the command writes in this process's UTF-8 locale. It runs in this
    process, with the locale simulated even where it is installed, since its base snapshot is looked up in a
    temporary directory."""
    snapshots = tmp_path / "snapshots"
    (snapshots / "CS-02" / "pkg").mkdir(parents=True)
    (snapshots / "CS-02" / "pkg" / "m.py").write_bytes("S = 'caf\u00e9'\r\n".encode())
    monkeypatch.setattr(cli, "SNAPSHOTS", snapshots)
    argv = ["export-gen-workspace", str(REPO / "tasks" / "CS-02"), "--contract", "full_session", "--with-session",
            "--with-first-prompt", "--with-reference-patch", "--with-reference-tests", "--out"]
    assert _tracecontract(None, [*argv, str(tmp_path / "utf8")], monkeypatch) == (0, "")
    status, message = _tracecontract(non_utf8, [*argv, str(tmp_path / "ws")], monkeypatch, child=False)
    assert (status, message) == (0, ""), non_utf8.how
    assert _tree(tmp_path / "ws") == _tree(tmp_path / "utf8"), non_utf8.how
    session = session_for_task(REPO / "tasks" / "CS-02", REPO)
    assert (tmp_path / "ws" / "session.txt").read_bytes() == render_session(session).encode("utf-8")
    m = load(REPO / "tasks" / "CS-02" / "task.json", TaskManifest)
    ref = next(load(REPO / "tasks" / "CS-02" / p, Candidate) for p in m.candidates if "reference" in p)
    assert "\u4e16\u754c" in ref.patch
    assert (tmp_path / "ws" / "reference.diff").read_bytes() == ref.patch.encode("utf-8")
    assert {"contract.json", "instruction.md", "session_first_prompt.txt", "base"} <= {
        p.name for p in (tmp_path / "ws").iterdir()}


# --------------------------------------------------------------------------- sandbox-python: the sandbox's output


def test_the_sandbox_output_is_decoded_as_utf8_and_a_byte_that_is_not_is_replaced(tmp_path, capsys, monkeypatch):
    """A candidate's program may print bytes that are not UTF-8; the command reports them, with U+FFFD for each such
    byte, instead of ending in a UnicodeDecodeError. No Docker daemon is used: a stand-in ``docker`` prints them."""
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    monkeypatch.setattr(cli, "_image", lambda tdir, m, command: "tc-env:stand-in")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(f"#!{sys.executable}\nimport sys\nsys.stdout.buffer.write(b'caf\\xc3\\xa9 \\xff\\n')\n"
                      "sys.stderr.buffer.write(b'\\xfe warning\\n')\n", encoding="utf-8")
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    state = tmp_path / "state"
    state.mkdir()
    cli.main(["sandbox-python", str(_task(tmp_path / "tasks")), str(state), "-c", "pass"])
    assert json.loads(capsys.readouterr().out) == {"returncode": 0, "stdout": "caf\u00e9 \ufffd\n",
                                                   "stderr": "\ufffd warning\n"}


# --------------------------------------------------------------------------- make_agent_workspace: the base commit


def _make_agent_workspace():
    """``scripts/make_agent_workspace.py`` as a module, loaded once (dataclasses look their module up in
    ``sys.modules``, so it is registered there under a name of its own)."""
    name = "make_agent_workspace_for_test_text_io"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / "make_agent_workspace.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _base_commit_problems(root: Path, name: bytes) -> list[str]:
    """What ``check_workspace`` reports on a workspace whose ``repo/`` is a copy of a snapshot that holds a file named
    by the bytes ``name``, committed with the git commands that ``make_workspace`` runs."""
    maw = _make_agent_workspace()
    snapshot, ws = root / "snapshot", root / "workspace"
    snapshot.mkdir()
    with open(os.path.join(os.fsencode(snapshot), name), "wb") as fh:  # the name's bytes, whatever the locale
        fh.write(b"A = 1\n")
    (snapshot / "plain.py").write_bytes(b"B = 2\n")
    ws.mkdir()
    shutil.copytree(snapshot, ws / "repo")
    for args in (("init", "-q", "--template=", "-b", "main"), ("add", "-A", "-f"),
                 ("commit", "-q", "--no-verify", "-m", "base")):
        maw._git(ws / "repo", *args)
    return maw.check_workspace(ws, expected={"repo"}, snapshot=snapshot, repo_root=root / "study", sealed=())


_BASE_COMMIT_IN_A_CHILD = ("import json, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                           "from test_text_io import _base_commit_problems; "
                           "print(json.dumps(_base_commit_problems(Path(sys.argv[2]), bytes.fromhex(sys.argv[3]))))")


@pytest.mark.parametrize("name", [b"caf\xc3\xa9.py", b"caf\xe9.py"], ids=["a UTF-8 name", "a name that is not UTF-8"])
def test_the_workspace_check_reads_the_base_commit_s_paths_as_the_snapshot_s_under_a_latin1_locale(
        tmp_path, monkeypatch, name):
    """The check that a workspace's base commit holds exactly its snapshot compares the paths of ``git ls-files`` with
    the snapshot's, which Python decodes in the file system encoding. Read as UTF-8, a name beyond ASCII would differ
    from the snapshot's under a Latin-1 locale (the file system encoding follows it), and so would a name that is not
    UTF-8, in any locale: a workspace that holds its snapshot would be reported; read in the locale's encoding, a name
    that is not UTF-8 ends the check in a UnicodeDecodeError in a UTF-8 locale. It runs in a child process where the
    locale is installed; where it is simulated, the file system encoding stays this process's, and only the name that
    is not UTF-8 tells the two readings apart."""
    loc = _locale("latin-1")
    if loc.env is not None:
        p = subprocess.run([sys.executable, "-c", _BASE_COMMIT_IN_A_CHILD, str(REPO / "tests"), str(tmp_path),
                            name.hex()], env=loc.env, cwd=REPO, capture_output=True, timeout=300, check=False)
        assert p.returncode == 0, (loc.how, p.stderr.decode(loc.codec, errors="replace"))
        problems = json.loads(p.stdout)
    else:
        with monkeypatch.context() as mp:
            _simulate(mp, loc.codec)
            problems = _base_commit_problems(tmp_path, name)
    assert problems == [], loc.how


# --------------------------------------------------------------------------- the sweep


_MODULES_WITH_OPEN = {"os", "tarfile", "gzip", "bz2", "lzma", "zipfile", "webbrowser", "shelve", "dbm"}
# Their open() is in binary mode unless its mode holds "t"; in text mode it takes an encoding.
_COMPRESSED = {"gzip", "bz2", "lzma"}
# tempfile's files, in binary mode ("w+b") unless their mode says otherwise: the position of their mode argument.
_TEMPORARY_FILES = {"NamedTemporaryFile": 0, "TemporaryFile": 0, "SpooledTemporaryFile": 1}


def _keyword(call: ast.Call, name: str) -> ast.keyword | None:
    return next((k for k in call.keywords if k.arg == name), None)


def _mode(call: ast.Call, position: int, default: str = "r") -> str | None:
    """The constant mode of an open call: ``default`` when it is absent, ``None`` when a name or an expression gives
    it."""
    node = _keyword(call, "mode")
    value = node.value if node is not None else call.args[position] if len(call.args) > position else None
    if value is None:
        return default
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


# Matched by name whatever the owner, so that a runner passed in as a parameter (natural_env's ``run``) is judged too.
_SUBPROCESS_CALLS = {"run", "Popen", "check_output", "check_call", "call"}


def _given(call: ast.Call, name: str) -> bool:
    """Whether a call passes the keyword ``name`` with a value other than the constant None."""
    node = _keyword(call, name)
    return node is not None and not (isinstance(node.value, ast.Constant) and node.value.value is None)


def _text_mode(call: ast.Call) -> bool:
    """Whether a subprocess call opens the child's streams in text mode: ``text`` or ``universal_newlines`` is the
    constant true, or ``errors`` is given (a value given by an expression is not judged, so it is never reported)."""
    text = _keyword(call, "text") or _keyword(call, "universal_newlines")
    constant_true = text is not None and isinstance(text.value, ast.Constant) and bool(text.value.value)
    return constant_true or _given(call, "errors")


def text_io_without_encoding(path: Path, root: Path = REPO, *, files: bool = True, processes: bool = True) -> list[str]:
    """As ``file:line: call``: with ``files``, each call in ``path`` that reads or writes text and names no encoding:
    ``read_text``, ``write_text``, and ``open``, ``Path.open`` and ``os.fdopen`` of a text file; the ``open`` of
    ``gzip``, ``bz2`` and ``lzma`` in text mode; ``io.TextIOWrapper``; and tempfile's ``NamedTemporaryFile``,
    ``TemporaryFile`` and ``SpooledTemporaryFile`` in text mode. With ``processes``, each subprocess call in text mode
    (``run``, ``Popen``, ``check_output``, ``check_call`` and ``call``; and ``getoutput`` and ``getstatusoutput``,
    which are always in text mode) that names none, so that the child's output is decoded in the locale's encoding,
    and every call written as ``os.popen``, which takes no encoding. An encoding of None, by keyword or in its
    position, names none. Calls are matched by the names they are written with: an imported alias is not followed. A
    subprocess call that passes ``**kwargs`` is not judged, since they may name the encoding."""
    source = path.read_text(encoding="utf-8")

    def _none(n: ast.expr) -> bool:
        """Whether a positional argument is the constant None, which names no encoding."""
        return isinstance(n, ast.Constant) and n.value is None

    found = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
        owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
        bad = False
        if name in ("read_text", "write_text"):
            pos = 0 if name == "read_text" else 1
            bad = files and not _given(node, "encoding") and (len(node.args) <= pos or _none(node.args[pos]))
        elif name == "open" and owner in _COMPRESSED:
            mode = _mode(node, 1, "rb")
            bad = files and (mode is None or "t" in mode) and not _given(node, "encoding")
        elif (name == "open" and owner not in _MODULES_WITH_OPEN) or name == "fdopen":
            mode = _mode(node, 1 if (isinstance(f, ast.Name) or owner in ("io", "os")) else 0)
            bad = files and (mode is None or "b" not in mode) and not _given(node, "encoding")
        elif name == "TextIOWrapper":
            bad = files and not _given(node, "encoding") and (len(node.args) <= 1 or _none(node.args[1]))
        elif name in _TEMPORARY_FILES:
            mode = _mode(node, _TEMPORARY_FILES[name], "w+b")
            bad = files and (mode is None or "b" not in mode) and not _given(node, "encoding")
        elif name == "popen" and owner == "os":
            bad = processes  # always in text mode, in the locale's encoding: it takes none
        elif name in _SUBPROCESS_CALLS or name in ("getoutput", "getstatusoutput"):
            judged = processes and not any(k.arg is None for k in node.keywords)
            text_mode = name in ("getoutput", "getstatusoutput") or _text_mode(node)
            bad = judged and text_mode and not _given(node, "encoding")
        if bad:
            found.append(f"{path.relative_to(root)}:{node.lineno}: {ast.get_source_segment(source, node)[:100]}")
    return found


def _relative(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def _swept(*patterns: str) -> list[Path]:
    """The Python files of the repository that ``patterns`` match, but those that ``NOT_SWEPT`` lists."""
    paths = sorted({p for pattern in patterns for p in REPO.glob(pattern)})
    return [p for p in paths if not any(_relative(p) == x or (x.endswith("/") and _relative(p).startswith(x))
                                        for x in NOT_SWEPT)]


def test_no_text_file_of_the_command_line_or_the_scripts_is_read_or_written_in_the_locales_encoding():
    found = [x for p in _swept("src/tracecontract/cli.py", "scripts/*.py")
             for x in text_io_without_encoding(p, processes=False)]
    assert not found, "\n".join(found)


@pytest.mark.parametrize("where", ["src/tracecontract/**/*.py", "paper/*.py"])
def test_no_text_file_of_the_package_or_the_paper_s_scripts_is_read_or_written_in_the_locales_encoding(where):
    """Under a Latin-1 locale, ``paper/make_tables.py --design`` read ``paper/design_constants.json`` as Latin-1, so
    its quote with a less-than-or-equal sign did not occur in the protocol, and the natural-run ledger was written in
    Latin-1, its section signs one byte each."""
    found = [x for p in _swept(where) for x in text_io_without_encoding(p, processes=False)]
    assert not found, "\n".join(found)


@pytest.mark.parametrize("where", ["src/tracecontract/**/*.py", "scripts/*.py", "paper/*.py"])
def test_each_subprocess_call_in_text_mode_names_the_encoding_of_its_output(where):
    found = [x for p in _swept(where) if _relative(p) not in PROCESSES_NOT_SWEPT
             for x in text_io_without_encoding(p, files=False)]
    assert not found, "\n".join(found)


def test_the_sweep_finds_what_it_looks_for(tmp_path):
    probe = tmp_path / "probe.py"
    files = [
        "Path('a').read_text()", "Path('a').write_text('x')", "Path('a').read_text(None)", "open('a')", "open('a', 'w')",
        "Path('a').open()", "os.fdopen(3, 'w')", "io.open('a', 'a')", "open('a', encoding=None)", "gzip.open('a', 'rt')",
        "bz2.open('a', mode='wt')", "lzma.open('a', 'at', encoding=None)", "io.TextIOWrapper(buffer)",
        "io.TextIOWrapper(buffer, None)", "tempfile.NamedTemporaryFile('w')", "tempfile.TemporaryFile(mode='w+')",
        "tempfile.SpooledTemporaryFile(0, 'w+')"]
    processes = [
        "subprocess.run(['x'], text=True, check=False)", "subprocess.run(['x'], universal_newlines=True, check=False)",
        "subprocess.Popen(['x'], text=True)", "subprocess.check_output(['x'], text=True)",
        "subprocess.check_call(['x'], text=True)", "subprocess.call(['x'], universal_newlines=True)",
        "subprocess.run(['x'], errors='replace', check=False)", "subprocess.run(['x'], text=True, encoding=None)",
        "subprocess.getoutput('x')", "subprocess.getstatusoutput('x')", "os.popen('x')"]
    not_reported = [
        "Path('a').read_text(encoding='utf-8')", "Path('a').write_text('x', encoding='utf-8')",
        "Path('a').read_text('utf-8')", "open('a', 'rb')", "open('a', encoding='utf-8')", "Path('a').open('rb')",
        "os.fdopen(3, 'wb')", "tarfile.open('a')", "os.open('a', os.O_RDONLY)", "gzip.open('a')", "bz2.open('a', 'wb')",
        "lzma.open('a', 'rt', encoding='utf-8')", "io.TextIOWrapper(buffer, encoding='utf-8')",
        "io.TextIOWrapper(buffer, 'utf-8')", "tempfile.NamedTemporaryFile()", "tempfile.TemporaryFile('w+b')",
        "tempfile.SpooledTemporaryFile(mode='w+', encoding='utf-8')",
        "subprocess.run(['x'], text=True, encoding='utf-8', check=False)",
        "subprocess.run(['x'], capture_output=True, check=False)", "subprocess.run(['x'], text=False, check=False)",
        "subprocess.run(['x'], text=flag, check=False)", "subprocess.run(['x'], errors=None, check=False)",
        "subprocess.run(['x'], text=True, encoding=locale.getpreferredencoding(False), check=False)",
        "subprocess.run(['x'], text=True, check=False, **kw)", "subprocess.getoutput('x', encoding='utf-8')"]
    imports = "import bz2, gzip, io, locale, lzma, os, subprocess, tarfile, tempfile"
    probe.write_text("\n".join(["from pathlib import Path", imports, *files, *processes, *not_reported, ""]),
                     encoding="utf-8")

    def lines(**which: bool) -> list[int]:
        return sorted(int(x.split(":")[1]) for x in text_io_without_encoding(probe, tmp_path, **which))

    first, between = 3, 3 + len(files)  # the lines of the first call and of the first subprocess call
    assert lines(processes=False) == list(range(first, between))
    assert lines(files=False) == list(range(between, between + len(processes)))
    assert lines() == list(range(first, between + len(processes)))
