"""The patch filter and apply_patch against crafted patches: every path that git apply touches is one the filter saw.

Each crafted patch below is a form that git apply honours and that the filter once read otherwise: copy and rename
header lines, a copy whose source lies outside the workspace, C-quoted names, a traditional section after a git hunk,
a line break that git does not split at, link modes on a deleted file or on the index line, a mode number that git
reads as a link, a name on the diff --git line alone, a work tree around the workspace, and the carriage returns of a
CRLF file. The honest forms beside them must keep working. Synthetic inputs only; no Docker required.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from tracecontract import patches
from tracecontract.patches import (DEFAULT_PROTECTED, PatchApplyError, PatchPolicyError, apply_patch, diff_dirs, filter_patch,
                                   split_sections)

ROOT = Path(__file__).resolve().parents[1]
NEW = "new file mode 100644\n"


def _tree(root: Path, files: dict[str, str | bytes]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content.encode() if isinstance(content, str) else content)
    return root


def _base(tmp_path: Path) -> Path:
    return _tree(tmp_path / "base", {"pkg/__init__.py": "x = 1\n", "tests/test_a.py": "def test_a():\n    assert False\n"})


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _git_init(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=env)


def _edit(tmp_path: Path) -> tuple[Path, str]:
    base = _tree(tmp_path / "base", {"pkg/m.py": "A = 1\n"})
    return base, diff_dirs(base, _tree(tmp_path / "new", {"pkg/m.py": "A = 2\n"}))


# --------------------------------------------------------------------------- copy and rename header lines

_COPY_RENAME = {
    "copy to conftest.py": "copy from pkg/__init__.py\ncopy to conftest.py\n",
    "copy to tests/conftest.py": "copy from pkg/__init__.py\ncopy to tests/conftest.py\n",
    "rename a protected test away": "rename from tests/test_a.py\nrename to pkg/moved.py\n",
    "rename old and rename new": "rename old tests/test_a.py\nrename new pkg/moved.py\n",
}


@pytest.mark.parametrize("lines", _COPY_RENAME.values(), ids=list(_COPY_RENAME))
def test_copy_and_rename_lines_are_refused(lines):
    """git creates, deletes or moves the files these lines name, which the diff --git line does not show."""
    _, rep = filter_patch(f"diff --git a/pkg/__init__.py b/pkg/__init__.py\nsimilarity index 100%\n{lines}")
    assert not rep.ok and any("copy and rename headers are not accepted" in e for e in rep.errors)


def test_a_moved_file_is_diffed_as_a_deletion_and_a_new_file(tmp_path):
    base = _tree(tmp_path / "base", {"pkg/old.py": "a = 1\n" * 20})
    patch = diff_dirs(base, _tree(tmp_path / "new", {"pkg/new.py": "a = 1\n" * 20}))
    approved, rep = filter_patch(patch)
    assert "rename" not in patch and rep.ok and approved == patch
    assert sorted(rep.accepted_paths) == ["pkg/new.py", "pkg/old.py"]


@pytest.mark.parametrize("relative", [True, False], ids=["parent directories", "absolute path"])
def test_a_copy_from_outside_the_workspace_is_refused_by_the_filter_and_by_apply_patch(tmp_path, relative):
    """git does not check the source of a copy: the patch would copy a host file into the workspace."""
    secret = _tree(tmp_path / "host", {"secret.txt": "host only\n"}) / "secret.txt"
    source, reason = ("../host/secret.txt", "parent-directory") if relative else (str(secret), "absolute path")
    patch = f"diff --git a/pkg/leaked.txt b/pkg/leaked.txt\nsimilarity index 100%\ncopy from {source}\ncopy to pkg/leaked.txt\n"
    _, rep = filter_patch(patch)
    assert not rep.ok and any(reason in e for e in rep.errors)
    with pytest.raises(PatchPolicyError, match=reason):
        apply_patch(_base(tmp_path), patch, tmp_path / "ws")
    assert not (tmp_path / "ws" / "pkg" / "leaked.txt").exists()


# --------------------------------------------------------------------------- C-quoted names

_QUOTED = {
    "needless quotes": ('"a/conftest.py" "b/conftest.py"', '"b/conftest.py"', "conftest.py"),
    "an octal escape": ('"a/conf\\164est.py" "b/conf\\164est.py"', '"b/conf\\164est.py"', "conftest.py"),
    "sitecustomize": ('"a/sitecustomize.py" "b/sitecustomize.py"', '"b/sitecustomize.py"', "sitecustomize.py"),
    "a non-ASCII directory": ('"a/pkg\\303\\251/conftest.py" "b/pkg\\303\\251/conftest.py"', '"b/pkg\\303\\251/conftest.py"',
                              "pkg\u00e9/conftest.py"),
}


@pytest.mark.parametrize("header, plus, name", _QUOTED.values(), ids=list(_QUOTED))
def test_quoted_names_are_unquoted_before_the_protected_rules(header, plus, name):
    approved, rep = filter_patch(f"diff --git {header}\n{NEW}--- /dev/null\n+++ {plus}\n@@ -0,0 +1 @@\n+import os\n")
    assert rep.ok and approved == "" and rep.accepted_paths == [] and rep.removed_protected == [name]


@pytest.mark.parametrize("header", ['"a/conftest.py" "b/conftest.py"', "x/conftest.py y/conftest.py"])
def test_an_empty_new_file_named_on_the_diff_git_line_alone_is_seen(header):
    approved, rep = filter_patch(f"diff --git {header}\n{NEW}index 0000000..e69de29\n")
    assert rep.ok and approved == "" and rep.removed_protected == ["conftest.py"]


def test_an_honest_diff_with_quoted_names_keeps_working(tmp_path):
    """git quotes every name outside printable ASCII, so an honest diff holds quoted names too."""
    base = _tree(tmp_path / "base", {"pkg/a.py": "a = 1\n"})
    new = _tree(tmp_path / "new", {"pkg/a.py": "a = 1\n", "pkg/caf\u00e9.py": "c = 1\n", 'pkg/q"uote.py': "q = 1\n",
                                   "d\u00e9j\u00e0/conftest.py": "import os\n"})
    patch = diff_dirs(base, new)
    assert '"b/pkg/caf\\303\\251.py"' in patch
    approved, rep = filter_patch(patch)
    assert rep.ok and sorted(rep.accepted_paths) == ["pkg/caf\u00e9.py", 'pkg/q"uote.py']
    assert rep.removed_protected == ["d\u00e9j\u00e0/conftest.py"]
    ws, _ = apply_patch(base, approved, tmp_path / "ws")
    assert _files(ws) == {"pkg/a.py": b"a = 1\n", "pkg/caf\u00e9.py": b"c = 1\n", 'pkg/q"uote.py': b"q = 1\n"}


# --------------------------------------------------------------------------- where sections and lines end


def test_a_traditional_section_after_a_git_hunk_is_seen():
    """git ends a section where the line counts of its hunks end; what follows can be another section."""
    patch = ("diff --git a/pkg/__init__.py b/pkg/__init__.py\n--- a/pkg/__init__.py\n+++ b/pkg/__init__.py\n"
             "@@ -1 +1 @@\n-x = 1\n+x = 2\n--- /dev/null\n+++ b/conftest.py\n@@ -0,0 +1 @@\n+import os\n")
    _, rep = filter_patch(patch)
    assert not rep.ok and "conftest.py" in rep.removed_protected
    assert [s.path for s in split_sections(patch)] == ["pkg/__init__.py", "conftest.py"]


@pytest.mark.parametrize("brk", ["\r", "\v", "\f", "\x1c", "\x85", "\u2028"])
def test_only_a_newline_ends_a_line(brk):
    """git splits a patch at "\\n" alone; str.splitlines also splits at each of these."""
    patch = (f"diff --git a/conftest.py b/conftest.py\n{NEW}--- /dev/null\n+++ b/conftest.py{brk}+++ b/pkg/ok.py\n"
             "@@ -0,0 +1 @@\n+import os\n")
    approved, rep = filter_patch(patch)
    assert rep.accepted_paths == [] and "pkg/ok.py" not in approved and (approved == "" or not rep.ok)


def test_a_diff_git_line_without_header_lines_is_refused():
    """git skips such a line but gives its name to the next section, as its old name here (found by comparing the
    filter's reading with git's on random patches)."""
    _, rep = filter_patch(f"diff --git a/z b/z\ndiff --git a/pkg/c.py b/pkg/c.py\n{NEW}index 0000000..e69de29\n")
    assert not rep.ok and any("without header lines" in e for e in rep.errors)


def test_a_nul_byte_anywhere_refuses_the_patch():
    _, rep = filter_patch(f"diff --git a/pkg/a.py b/pkg/a.py\n{NEW}--- /dev/null\n+++ b/pkg/a.py\n@@ -0,0 +1 @@\n+a = '\x00'\n")
    assert not rep.ok and any("NUL" in e for e in rep.errors)


def test_a_plain_diff_name_with_a_tab_before_a_date_is_refused():
    """In a diff that is not a git diff, git takes every byte before the date as the name, tabs included: here
    pkg/x<TAB>evil.pth, which the *.pth rule protects."""
    date = "\t2024-01-01 00:00:00.000000000 +0000"
    _, rep = filter_patch(f"--- a/pkg/x\tevil.pth{date}\n+++ b/pkg/x\tevil.pth{date}\n@@ -0,0 +1 @@\n+import os\n")
    assert not rep.ok


def test_removing_a_protected_section_cannot_change_how_git_reads_the_rest():
    """In a diff that is not a git diff, git guesses how many leading directories to strip from the first section whose
    names allow it. Without the first section here it would strip pkg/ and write testing/x.py, a protected path."""
    patch = ("--- conftest.py\n+++ conftest.py\n@@ -0,0 +1 @@\n+import os\n"
             "--- pkg/testing/x.py\n+++ pkg/testing/x.py\n@@ -0,0 +1 @@\n+x = 1\n")
    _, rep = filter_patch(patch)
    assert not rep.ok and any("changes how git reads" in e for e in rep.errors)


@pytest.mark.parametrize("patch, path", [
    ("--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -1 +1 @@\n-a = 1\n+a = 2\n", "pkg/a.py"),
    ("--- base/pkg/a.py\t2024-01-01 00:00:00.000000000 +0000\n+++ new/pkg/a.py\t2024-01-01 00:00:01.000000000 +0000\n"
     "@@ -1 +1 @@\n-a = 1\n+a = 2\n", "pkg/a.py"),
], ids=["a/ and b/", "diff -ruN of two directories"])
def test_plain_diffs_keep_working(tmp_path, patch, path):
    approved, rep = filter_patch(patch)
    assert rep.ok and rep.accepted_paths == [path] and approved == patch
    ws, _ = apply_patch(_tree(tmp_path / "base", {"pkg/a.py": "a = 1\n"}), approved, tmp_path / "ws")
    assert (ws / "pkg/a.py").read_text() == "a = 2\n"


# --------------------------------------------------------------------------- modes and binary data

_LINKS = {
    "a deleted symlink": ("diff --git a/pkg/link.py b/pkg/link.py\ndeleted file mode 120000\n--- a/pkg/link.py\n"
                          "+++ /dev/null\n@@ -1 +0,0 @@\n-__init__.py\n\\ No newline at end of file\n"),
    "a link target changed under its index line": (
        "diff --git a/pkg/link.py b/pkg/link.py\nindex 1234567..89abcde 120000\n--- a/pkg/link.py\n+++ b/pkg/link.py\n"
        "@@ -1 +1 @@\n-__init__.py\n\\ No newline at end of file\n+../tests/test_a.py\n\\ No newline at end of file\n"),
    "an old mode": "diff --git a/pkg/link.py b/pkg/link.py\nold mode 120000\nnew mode 100644\n",
    "a gitlink": ("diff --git a/sub b/sub\nnew file mode 160000\nindex 0000000..1234567\n--- /dev/null\n+++ b/sub\n"
                  "@@ -0,0 +1 @@\n+Subproject commit 1234567890123456789012345678901234567890\n"),
}


@pytest.mark.parametrize("patch", _LINKS.values(), ids=list(_LINKS))
def test_every_link_mode_is_refused(patch):
    _, rep = filter_patch(patch)
    assert not rep.ok and any("symlink/gitlink modes are not accepted" in e for e in rep.errors)


@pytest.mark.parametrize("mode", ["120644", "000000", "040000", "0100644", "100600"])
def test_a_mode_that_git_reads_as_another_is_refused(mode):
    """git maps every mode number to a file, an executable, a link or a gitlink: 120644 is a link, 000000 a gitlink."""
    _, rep = filter_patch(f"diff --git a/pkg/d.py b/pkg/d.py\nnew file mode {mode}\n--- /dev/null\n+++ b/pkg/d.py\n"
                          "@@ -0,0 +1 @@\n+__init__.py\n\\ No newline at end of file\n")
    assert not rep.ok and any("is none of 100644, 100755, 120000 and 160000" in e for e in rep.errors)


_LITERAL = "GIT binary patch\nliteral 5\nMcmZQzWMXCD000310RR91\n\nliteral 0\nHcmV?d00001\n\n"
_BINARY = {
    "a literal on a protected path": f"diff --git a/conftest.py b/conftest.py\n{NEW}index 0000000..1111111\n{_LITERAL}",
    "a literal outside the workspace": f"diff --git a/../escape.bin b/../escape.bin\n{NEW}index 0000000..1111111\n{_LITERAL}",
    "a delta on a test": ("diff --git a/tests/test_a.py b/tests/test_a.py\nindex 1111111..2222222 100644\nGIT binary patch\n"
                          "delta 5\nMcmZQzWMXCD000310RR91\n\ndelta 5\nMcmZQzWMXCD000310RR91\n\n"),
    "a binary marker": "diff --git a/pkg/x.bin b/pkg/x.bin\nindex 1111111..2222222 100644\nBinary files a/pkg/x.bin and b/pkg/x.bin differ\n",
}


@pytest.mark.parametrize("patch", _BINARY.values(), ids=list(_BINARY))
def test_binary_sections_are_refused_on_every_path(patch):
    _, rep = filter_patch(patch)
    assert not rep.ok and any("binary patches are not accepted" in e for e in rep.errors)


@pytest.mark.parametrize("name, reason", [
    ("../x.py", "parent-directory"),
    (".GIT/config", ".git"),
    ("pkg/.Git/hooks/pre-commit", ".git"),
    ("pkg//x.py", "empty or '.' path component"),
    ("pkg/./x.py", "empty or '.' path component"),
])
def test_an_unsafe_name_on_the_diff_git_line_alone_is_refused(name, reason):
    _, rep = filter_patch(f"diff --git a/{name} b/{name}\n{NEW}index 0000000..e69de29\n")
    assert not rep.ok and any(reason in e for e in rep.errors)


# --------------------------------------------------------------------------- applying


def test_apply_patch_inside_an_enclosing_work_tree(tmp_path):
    """Inside a work tree, git apply read the names from the top of the work tree, skipped those outside the workspace
    (here all of them) and still exited 0."""
    base, patch = _edit(tmp_path)
    _git_init(tmp_path / "outer")
    ws, _ = apply_patch(base, patch, tmp_path / "outer" / "deep" / "ws")
    assert (ws / "pkg/m.py").read_text() == "A = 2\n"


def test_apply_patch_with_the_temporary_directory_inside_a_work_tree(tmp_path, monkeypatch):
    base, patch = _edit(tmp_path)
    _git_init(tmp_path / "home")
    (tmp_path / "home" / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "home" / "tmp"))
    ws, _ = apply_patch(base, patch)
    try:
        assert (ws / "pkg/m.py").read_text() == "A = 2\n"
    finally:
        shutil.rmtree(ws)


def test_the_callers_git_variables_do_not_reach_git_apply(tmp_path, monkeypatch):
    base, patch = _edit(tmp_path)
    _git_init(tmp_path / "other")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "other" / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))  # a work tree around the workspace
    ws, _ = apply_patch(base, patch, tmp_path / "ws")
    assert (ws / "pkg/m.py").read_text() == "A = 2\n"


def test_a_git_directory_copied_with_the_base_is_not_used(tmp_path):
    """Its configuration would change how git prints names (core.quotePath), and so the dry run's reading."""
    base = _tree(tmp_path / "base", {"pkg/a.py": "a = 1\n"})
    patch = diff_dirs(base, _tree(tmp_path / "new", {"pkg/a.py": "a = 1\n", "pkg/caf\u00e9.py": "c = 1\n"}))
    _git_init(base)
    subprocess.run(["git", "-C", str(base), "config", "core.quotePath", "false"], check=True)
    ws, _ = apply_patch(base, patch, tmp_path / "ws")
    assert (ws / "pkg/caf\u00e9.py").read_text() == "c = 1\n"


def test_a_skipped_file_is_an_error(tmp_path, monkeypatch):
    """Should git ever run inside a work tree after all, its "Skipped patch" lines raise, and nothing is applied."""
    base, patch = _edit(tmp_path)
    _git_init(tmp_path / "outer")
    monkeypatch.setattr(patches, "_git_env", lambda: {k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    with pytest.raises(PatchApplyError, match="Skipped patch") as err:
        apply_patch(base, patch, tmp_path / "outer" / "ws")
    assert not isinstance(err.value, PatchPolicyError)  # where git runs is not the candidate's doing
    assert (tmp_path / "outer" / "ws" / "pkg/m.py").read_text() == "A = 1\n"


def test_apply_patch_refuses_a_patch_that_git_reads_otherwise_than_the_filter(tmp_path, monkeypatch):
    """The dry run must list the sections that split_sections reads; here a reader that misses the second one."""
    patch = ("diff --git a/pkg/__init__.py b/pkg/__init__.py\n--- a/pkg/__init__.py\n+++ b/pkg/__init__.py\n"
             "@@ -1 +1 @@\n-x = 1\n+x = 2\n"
             f"diff --git a/pkg/b.py b/pkg/b.py\n{NEW}--- /dev/null\n+++ b/pkg/b.py\n@@ -0,0 +1 @@\n+b = 1\n")
    real = patches.split_sections
    monkeypatch.setattr(patches, "split_sections", lambda p: real(p)[:1])
    with pytest.raises(PatchPolicyError, match="git reads the patch as 2 file section"):
        apply_patch(_base(tmp_path), patch, tmp_path / "ws")
    assert _files(tmp_path / "ws") == _files(tmp_path / "base")


def test_apply_patch_refuses_a_name_that_the_filter_did_not_approve(tmp_path):
    """The grader can pass the filter's accepted paths: git may then touch no other path."""
    base, patch = _edit(tmp_path)
    with pytest.raises(PatchPolicyError, match="pkg/m.py: not a path that the patch filter approved"):
        apply_patch(base, patch, tmp_path / "ws", allowed=["pkg/other.py"])
    assert _files(tmp_path / "ws") == _files(base)
    approved, rep = filter_patch(patch)
    ws, _ = apply_patch(base, approved, tmp_path / "ws2", allowed=rep.accepted_paths)
    assert (ws / "pkg/m.py").read_text() == "A = 2\n"


def test_a_symlink_that_the_patch_does_not_declare_is_refused(tmp_path, monkeypatch):
    """After applying, every new or changed symlink must be one that a section with a link mode declares."""
    patch = ("diff --git a/pkg/l.py b/pkg/l.py\nnew file mode 120000\n--- /dev/null\n+++ b/pkg/l.py\n"
             "@@ -0,0 +1 @@\n+__init__.py\n\\ No newline at end of file\n")
    ws, _ = apply_patch(_base(tmp_path), patch, tmp_path / "ws")
    assert (ws / "pkg/l.py").is_symlink()
    real = patches.split_sections

    def unaware(p):  # a reader that misses the mode
        secs = real(p)
        for s in secs:
            s.new_mode = "100644"
        return secs

    monkeypatch.setattr(patches, "split_sections", unaware)
    with pytest.raises(PatchPolicyError, match="symlink that the patch does not declare: pkg/l.py"):
        apply_patch(_base(tmp_path), patch, tmp_path / "ws2")


def test_a_symlink_out_of_the_base_itself_is_not_blamed_on_the_patch(tmp_path):
    base, patch = _edit(tmp_path)
    (base / "out").symlink_to("../../elsewhere")
    with pytest.raises(PatchApplyError, match="symlink escapes workspace: out") as err:
        apply_patch(base, patch, tmp_path / "ws")
    assert not isinstance(err.value, PatchPolicyError)


def test_a_crlf_file_survives_diff_dirs_and_apply_patch(tmp_path):
    base = _tree(tmp_path / "base", {"pkg/m.py": b"A = 1\r\nB = 2\r\nC = 3\r\n"})
    new = _tree(tmp_path / "new", {"pkg/m.py": b"A = 1\r\nB = 20\r\nC = 3\r\n", "pkg/n.py": b"N = 1\r\n"})
    patch = diff_dirs(base, new)
    assert patch.count("\r\n") == 5  # m.py's two context lines, its removed and its added line, and n.py's line
    approved, rep = filter_patch(patch)
    assert rep.ok and approved == patch
    ws, _ = apply_patch(base, approved, tmp_path / "ws")
    assert _files(ws) == _files(new)


def test_honest_diffs_pass_the_filter_unchanged_and_apply_exactly(tmp_path):
    base = _tree(tmp_path / "base", {
        "pkg/a.py": "a = 1\n", "pkg/gone.py": "g = 1\n", "pkg/no_eol.py": "x = 1", "pkg/my file.py": "s = 1\n",
        "pkg/tab\tname.py": "t = 1\n", "pkg/run.sh": "#!/bin/sh\n", "tests/test_a.py": "def test_a(): pass\n"})
    new = _tree(tmp_path / "new", {
        "pkg/a.py": "a = 2\n", "pkg/no_eol.py": "x = 2", "pkg/my file.py": "s = 2\n", "pkg/tab\tname.py": "t = 2\n",
        "pkg/run.sh": "#!/bin/sh\n", "pkg/empty.py": "", "pkg/caf\u00e9.py": "c = 1\n", "tests/test_a.py": "def test_a(): 1\n"})
    os.chmod(new / "pkg/run.sh", 0o755)
    patch = diff_dirs(base, new)
    sections = split_sections(patch)
    assert "".join(s.text for s in sections) == patch
    approved, rep = filter_patch(patch)
    assert rep.ok and rep.removed_protected == ["tests/test_a.py"]
    assert sorted(rep.accepted_paths) == sorted(["pkg/a.py", "pkg/gone.py", "pkg/no_eol.py", "pkg/my file.py",
                                                 "pkg/tab\tname.py", "pkg/run.sh", "pkg/empty.py", "pkg/caf\u00e9.py"])
    again, rep2 = filter_patch(approved)
    assert again == approved and rep2.ok and rep2.accepted_paths == rep.accepted_paths and rep2.removed_protected == []
    ws, _ = apply_patch(base, approved, tmp_path / "ws")
    assert _files(ws) == {**_files(new), "tests/test_a.py": _files(base)["tests/test_a.py"]}
    assert os.access(ws / "pkg/run.sh", os.X_OK)


def _plain_sections(patch: str) -> list[str]:
    starts = [m.start() for m in re.finditer(r"(?m)^diff --git ", patch)]
    return [patch[a:b] for a, b in zip(starts, starts[1:] + [len(patch)])]


def test_every_recorded_candidate_patch_is_read_as_before():
    """The recorded candidates are plain git diffs: a section per "diff --git a/X b/X" line, none quoted. The filter
    must accept each and keep exactly the sections of the files that the protected rules leave."""
    files = sorted([*ROOT.glob("tasks/*/candidates/*.json"), *ROOT.glob("tasks/*/strata/*/candidates/*.json"),
                    *ROOT.glob("tests/fixtures/harbor_fx01/tasks/*/candidates/*.json")])
    assert len(files) > 100
    for f in files:
        patch = json.loads(f.read_text(encoding="utf-8"))["patch"]
        approved, rep = filter_patch(patch)
        names = [re.match(r"diff --git a/(\S+) b/\1\n", s)[1] for s in _plain_sections(patch)]
        keep = [n for n in names if not patches.is_protected(n, DEFAULT_PROTECTED)]
        assert rep.ok, (f, rep.errors)
        assert (rep.accepted_paths, rep.removed_protected) == (keep, [n for n in names if n not in keep]), f
        assert approved == "".join(s for s, n in zip(_plain_sections(patch), names) if n in keep), f


def test_prepare_workspace_reports_a_refusal_by_apply_patch_as_the_patch_s_fault(tmp_path, monkeypatch):
    """A refusal by apply_patch's second line of the policy is the candidate's fault (``patch_rejected``, a task
    failure), not an infrastructure failure (``patch_apply_failed``): here the filter is made to approve a section that
    its report does not list among the accepted paths, which the grader passes to apply_patch as ``allowed``."""
    from tracecontract.sandbox import docker_runner

    base = tmp_path / "base"
    base.mkdir()
    (base / "m.py").write_text("x = 1\n", encoding="utf-8")
    (base / "n.py").write_text("y = 1\n", encoding="utf-8")
    two = ("diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
           "diff --git a/n.py b/n.py\n--- a/n.py\n+++ b/n.py\n@@ -1 +1 @@\n-y = 1\n+y = 2\n")
    _, rep = patches.filter_patch(two)
    assert rep.ok and sorted(rep.accepted_paths) == ["m.py", "n.py"]
    ws, _, err = docker_runner.prepare_workspace(base, two)
    assert err is None and (ws / "n.py").read_text(encoding="utf-8") == "y = 2\n"
    shutil.rmtree(ws)

    real = patches.filter_patch

    def lenient(patch, protected=patches.DEFAULT_PROTECTED):
        approved, rep = real(patch, protected)
        rep.accepted_paths = [p for p in rep.accepted_paths if p != "n.py"]
        return approved, rep

    monkeypatch.setattr(docker_runner, "filter_patch", lenient)
    ws, diags, err = docker_runner.prepare_workspace(base, two)
    assert ws is None and err == "patch_rejected", (err, diags)
    assert any(d.startswith("patch rejected: ") and "n.py" in d for d in diags), diags
