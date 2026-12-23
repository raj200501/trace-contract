"""Candidate patch handling: parsing, path policy, filtering, and application.

Candidates are unified diffs against the base snapshot. Before any candidate is
graded, the trusted host process:

1. parses every file section of the diff as ``git apply`` reads it (:func:`split_sections`);
2. rejects unsafe paths (absolute paths, ``..`` or ``.git`` components, NUL bytes),
   symlink or gitlink modes, binary patches, copy and rename headers, and every
   section that git might read differently from this parser;
3. removes sections that touch protected paths (by default: test files and test
   configuration), recording what was removed - SWE-bench-style graders do the same
   so that a candidate cannot rewrite the tests that grade it;
4. applies the remaining sections to a fresh copy of the base snapshot with
   ``git apply`` (no ``.git`` history is present in the snapshot), after a dry run
   whose reading of the patch, file by file, must be this parser's (:func:`apply_patch`).
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

DEFAULT_PROTECTED = (
    "tests/*", "test/*", "testing/*", "*/tests/*", "*/test/*", "test_*.py", "*/test_*.py", "*_test.py",
    "conftest.py", "*/conftest.py", "pytest.ini", "tox.ini", "noxfile.py", "setup.cfg",
    "sitecustomize.py", "*/sitecustomize.py", "usercustomize.py", "*.pth",
)

LINK_MODES = ("120000", "160000")  # a symbolic link and a gitlink (a submodule)
_FILE_MODES = ("100644", "100755")
# The white space of git's own ctype table (git's isspace): the vertical tab and the form feed are not in it.
_GIT_SPACE = " \t\n\r"
_HUNK = re.compile(r"@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@")
_INDEX = re.compile(r"[0-9a-f]+\.\.[0-9a-f]+(?: ([0-7]+))?")
# The date after a tab that diff -u writes: "2024-01-15 10:30:45.123456789 +0100", fraction and zone optional.
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?: [+-][0-9]{4})?")
_COPY_RENAME = ("copy from ", "copy to ", "rename old ", "rename new ", "rename from ", "rename to ", "similarity index ")
# The header lines that git apply reads after a "diff --git" line (apply.c, parse_git_diff_header); a line that starts
# with none of them, or a hunk header, ends the header.
_HEADER = ("--- ", "+++ ", "old mode ", "new mode ", "deleted file mode ", "new file mode ", *_COPY_RENAME,
           "dissimilarity index ", "index ")
_C_ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, "\\": 92, '"': 34}


@dataclass
class FileSection:
    old_path: str | None
    new_path: str | None
    text: str
    is_binary: bool = False
    new_mode: str | None = None
    old_mode: str | None = None
    renames: list[str] = field(default_factory=list)  # its copy, rename and similarity header lines
    problems: list[str] = field(default_factory=list)  # why git might read the section otherwise than this parser

    @property
    def path(self) -> str:
        return self.new_path or self.old_path or ""


@dataclass
class PatchReport:
    accepted_paths: list[str] = field(default_factory=list)
    removed_protected: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


# --------------------------------------------------------------------------- reading a patch as git apply does


def _lines(patch: str) -> list[str]:
    """The lines of ``patch`` as git reads them: split at "\\n" only (never at the other line breaks that
    :meth:`str.splitlines` knows), each with its "\\n"; the last one may lack it."""
    parts = patch.split("\n")
    return [p + "\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def _body(line: str) -> str:
    return line[:-1] if line.endswith("\n") else line


def _unquote(s: str) -> tuple[str | None, int, str]:
    """git's unquote_c_style of ``s``, which starts with a double quote, within the line: (the name, the index just past
    the closing quote, "") or (None, -1, why)."""
    out = bytearray()
    i = 1
    while i < len(s):
        c = s[i]
        if c == '"':
            try:
                return bytes(out).decode("utf-8"), i + 1, ""
            except UnicodeDecodeError:
                return None, -1, f"the quoted file name {s[:i + 1]} is not UTF-8"
        if c != "\\":
            out += c.encode("utf-8", "surrogatepass")
            i += 1
        elif s[i + 1:i + 2] in _C_ESCAPES and s[i + 1:i + 2]:
            out.append(_C_ESCAPES[s[i + 1]])
            i += 2
        elif re.fullmatch("[0-3][0-7][0-7]", s[i + 1:i + 4]):
            out.append(int(s[i + 1:i + 4], 8))
            i += 4
        else:
            return None, -1, f"a broken escape in the quoted file name {s}"
    return None, -1, f"the quoted file name {s} has no closing quote on its line"


def _squash(name: str) -> str:
    """git's squash_slash: every run of slashes as one."""
    return re.sub("/{2,}", "/", name)


def _tree_prefix(name: str) -> str | None:
    """``name`` without its first component, as git strips a "diff --git" name (skip_tree_prefix, -p1); None when it
    holds no slash or starts with one."""
    k = name.find("/")
    return None if k <= 0 else name[k + 1:]


def _header_name(rest: str) -> str | None:
    """The file name of a "diff --git" line as git reads it (apply.c, git_header_name), from ``rest``, the text after
    "diff --git ": None when git reads none, as for a rename, whose two names differ."""
    if rest.startswith('"'):
        name, end, _ = _unquote(rest)
        first = None if name is None else _tree_prefix(name)
        if first is None:
            return None
        j = end
        while j < len(rest) and rest[j] in _GIT_SPACE:
            j += 1
        if j >= len(rest) or rest[j] != '"':  # git never matches a quoted first name with an unquoted second one
            return None
        name2, _, _ = _unquote(rest[j:])
        return first if name2 is not None and _tree_prefix(name2) == first else None
    name = _tree_prefix(rest)
    if name is None:
        return None
    start = len(rest) - len(name)
    q = rest.find('"', start)
    if q >= 0:  # a quote must begin the second name
        name2, _, _ = _unquote(rest[q:])
        second = None if name2 is None else _tree_prefix(name2)
        if second is not None and len(second) < q - start and name.startswith(second) and name[len(second)] in _GIT_SPACE:
            return second
        return None
    # Unquoted names: a name only if it shows up twice, in exactly the same form, around one space or tab.
    for k, c in enumerate(name):
        if c in " \t":
            second = _tree_prefix(name[k + 1:])
            if second is None:
                return None
            if second == name[:k]:
                return second
    return None


def _is_dev_null(text: str) -> bool:
    return text.startswith("/dev/null") and (len(text) == 9 or text[9] in _GIT_SPACE)


def _patch_name(text: str, p: int = 1) -> tuple[str | None, str]:
    """The name of a "--- " or "+++ " line (``text`` follows the marker) as git reads it (apply.c, find_name and
    find_name_gnu): unquoted, without its first ``p`` components, the name ending at a tab or a carriage return (not at
    a space), every run of slashes as one. Returns (name, "") or (None, why)."""
    if text.startswith('"'):
        name, end, why = _unquote(text)
        if name is None:
            return None, why  # git would read the quotes as part of the name
        if text[end:] and not text[end:].startswith("\t"):
            return None, f"text after the quoted file name {text[:end]}"
    else:
        cut = min((k for k in (text.find("\t"), text.find("\r")) if k >= 0), default=len(text))
        name = text[:cut]
    for _ in range(p):
        k = name.find("/")
        if k < 0:
            return None, f"the file name {name!r} has no a/ or b/ prefix"
        name = name[k + 1:]
    if not name:
        return None, "an empty file name"
    return _squash(name), ""


def _copy_name(text: str) -> str:
    """The name of a copy or rename line as git reads it (find_name with no prefix to strip, ending at a carriage
    return only)."""
    if text.startswith('"'):
        name, _, _ = _unquote(text)
        if name is not None:
            return _squash(name)
    return _squash(text.split("\r", 1)[0])


def _mode(text: str, sec: FileSection) -> str:
    if text not in _FILE_MODES and text not in LINK_MODES:  # git maps every other number to one of these
        sec.problems.append(f"the file mode {text!r} is none of 100644, 100755, 120000 and 160000")
    return text


def _size(line: str) -> int:
    """The bytes of ``line`` with its "\\n" (a last line without one is read as if it had it)."""
    return len(_body(line).encode("utf-8", "surrogatepass")) + 1


def _hunks(lines: list[str], j: int, sec: FileSection, *, is_new: bool, is_delete: bool) -> int:
    """Reads the hunks that start at line ``j`` as git counts their lines (apply.c, parse_single_patch and
    parse_fragment); returns the index just past them."""
    while j < len(lines) and lines[j].startswith("@@ -"):
        m = _HUNK.match(lines[j])
        if not m:
            sec.problems.append(f"an unreadable hunk header at line {j + 1}")
            return j + 1
        old_n = int(m[2]) if m[2] is not None else 1
        new_n = int(m[4]) if m[4] is not None else 1
        if is_new and old_n:
            sec.problems.append("a new file whose hunk has old lines")
        if is_delete and new_n:
            sec.problems.append("a deleted file whose hunk has new lines")
        changed = False
        j += 1
        while old_n or new_n:
            if old_n < 0 or new_n < 0 or j >= len(lines):
                sec.problems.append(f"the line counts of a hunk do not match its lines (line {j + 1})")
                return j
            b = _body(lines[j])
            if b == "" or b[0] == " ":  # git reads an empty line as an empty context line
                old_n -= 1
                new_n -= 1
            elif b[0] == "-":
                old_n -= 1
                changed = True
            elif b[0] == "+":
                new_n -= 1
                changed = True
            elif not (b.startswith("\\ ") and _size(lines[j]) >= 12):  # "\ No newline at end of file"
                sec.problems.append(f"line {j + 1} inside a hunk is not a hunk line")
                return j
            j += 1
        if not changed:
            sec.problems.append("a hunk that changes no line")
        # git takes one more "\ " line after the counted ones when more than 12 bytes are left in the patch.
        if j < len(lines) and lines[j].startswith("\\ ") and sum(_size(ln) for ln in lines[j:j + 13]) > 12:
            j += 1
    return j


def _content(lines: list[str], j: int, sec: FileSection, *, is_new: bool, is_delete: bool) -> tuple[int, bool]:
    """The hunks or the binary data that follow a header ending at line ``j``: (the index past them, whether any)."""
    b = _body(lines[j]) if j < len(lines) else ""
    if b.startswith("@@ -"):
        return _hunks(lines, j, sec, is_new=is_new, is_delete=is_delete), True
    if b == "GIT binary patch":
        sec.is_binary = True
        j += 1
        while j < len(lines) and not lines[j].startswith("diff --git "):
            if lines[j].startswith(("--- ", "+++ ", "@@ -")):  # never a line of base85 data
                sec.problems.append(f"line {j + 1} inside binary data")
            j += 1
        return j, True
    if b.endswith(" differ") and b.startswith(("Binary files ", "Files ")):
        sec.is_binary = True
        return j + 1, True
    return j, False


def _git_section(lines: list[str], i: int) -> tuple[FileSection, int] | None:
    """The section of the "diff --git" line ``i`` and the index past its content, read as git does
    (apply.c, parse_git_diff_header and the gitdiff_* functions); None when git skips the line, which it does when no
    header line follows it. Every case in which git stops with an error is a problem too, so that the filter refuses
    what the grader could not apply."""
    header = _header_name(_body(lines[i])[len("diff --git "):])
    sec = FileSection(None, None, "")
    old = new = None
    is_new = is_delete = False
    seen: list[str] = []
    j = i + 1
    while j < len(lines):
        b = _body(lines[j])
        key = next((k for k in _HEADER if b.startswith(k)), None)
        if key is None:
            break
        if key in seen:
            sec.problems.append(f"two {key.strip()!r} lines")
        seen.append(key)
        val = b[len(key):]
        if key in ("--- ", "+++ "):  # gitdiff_verify_name
            isnull = is_new if key == "--- " else is_delete
            cur = old if key == "--- " else new
            if cur is None and not isnull:
                cur, why = _patch_name(val)
                if why:
                    sec.problems.append(why)
                elif _is_dev_null(val):  # git reads it as the name "dev/null"
                    sec.problems.append(f"{key}/dev/null without a {'new' if key == '--- ' else 'deleted'} file mode line")
            elif cur is not None:
                other, _ = _patch_name(val)
                if isnull or other != cur:
                    sec.problems.append(f"the {key.strip()} line does not name {cur!r}")
            elif not _is_dev_null(val):
                sec.problems.append(f"a {'new' if key == '--- ' else 'deleted'} file whose {key.strip()} line is not /dev/null")
            if key == "--- ":
                old = cur
            else:
                new = cur
        elif key == "new file mode ":
            is_new, new, sec.new_mode = True, header, _mode(val, sec)
        elif key == "deleted file mode ":
            is_delete, old, sec.old_mode = True, header, _mode(val, sec)
        elif key == "new mode ":
            sec.new_mode = _mode(val, sec)
        elif key == "old mode ":
            sec.old_mode = _mode(val, sec)
        elif key == "index ":
            m = _INDEX.fullmatch(val)
            if not m:
                sec.problems.append(f"an unreadable index line {b!r}")
            elif m[1] is not None:
                sec.old_mode = _mode(m[1], sec)
        elif key in _COPY_RENAME:
            sec.renames.append(b)
            if key in ("copy from ", "rename from ", "rename old "):
                old = _copy_name(val) or None
            elif key != "similarity index ":
                new = _copy_name(val) or None
        j += 1
    if not seen:
        return None
    kinds = sum((is_new, is_delete, any(r.startswith("copy ") for r in sec.renames),
                 any(r.startswith("rename ") for r in sec.renames)))
    if kinds > 1:
        sec.problems.append("inconsistent header lines (new, deleted, copy or rename)")
    if old is None and new is None:
        old = new = header
    if (new is None and not is_delete) or (old is None and not is_new):
        sec.problems.append("git finds no file name in the header")
    if header is not None:
        for name in dict.fromkeys((old, new)):
            if name is not None and name != header and not sec.renames:
                sec.problems.append(f"the name {name!r} is not the name of the diff --git line, {header!r}")
    if old is not None and new is not None and old != new and not sec.renames:
        sec.problems.append(f"the old name {old!r} and the new name {new!r} differ without rename lines")
    if is_new and old is None and "--- " not in seen:
        old = new  # an empty new file: both names from the "diff --git" line, as split_sections has always given them
    sec.old_path, sec.new_path = old, new
    j, changed = _content(lines, j, sec, is_new=is_new, is_delete=is_delete)
    mode_change = sec.old_mode is not None and sec.new_mode is not None and sec.old_mode != sec.new_mode
    if not (changed or is_new or is_delete or mode_change or sec.renames):
        sec.problems.append("a section that changes nothing")
    return sec, j


class _PlainP:
    """git's guess of -p for traditional (not git) diffs: made from the first section whose names allow it, then kept."""

    def __init__(self) -> None:
        self.p, self.known = 1, False

    def update(self, first: str, second: str) -> None:
        if self.known:
            return
        p, q = self._guess(first), self._guess(second)
        if p < 0:
            p = q
        if 0 <= p == q:
            self.p, self.known = p, True

    @staticmethod
    def _guess(text: str) -> int:
        if _is_dev_null(text):
            return -1
        name, _ = _patch_name(text, p=0)
        return -1 if name is None or "/" in name else 0


def _traditional_start(lines: list[str], i: int) -> bool:
    return (i + 2 < len(lines) and lines[i].startswith("--- ") and lines[i + 1].startswith("+++ ")
            and lines[i + 2].startswith("@@ -"))


def _traditional_name(text: str, p: int) -> tuple[str | None, str]:
    """The name of a "--- " or "+++ " line of a traditional diff, or why it is refused. git looks for a date at the end
    of such a line and then takes every byte before it, spaces, tabs and carriage returns included; the names this
    parser takes are those in which git's reading and the plain one agree: no space and no carriage return, and after
    a tab only a date."""
    if not text.startswith('"'):
        if "\r" in text or " " in text.split("\t", 1)[0]:
            return None, f"a space or a carriage return in a file name of a diff that is not a git diff: {text!r}"
        if "\t" in text and not _DATE.fullmatch(text.split("\t", 1)[1]):
            return None, f"text other than a date after the file name of a diff that is not a git diff: {text!r}"
    return _patch_name(text, p)


def _traditional_section(lines: list[str], i: int, plain: _PlainP) -> tuple[FileSection, int]:
    """A traditional section (a "--- " line, a "+++ " line, then hunks) as git reads it (parse_traditional_patch)."""
    sec = FileSection(None, None, "")
    first, second = _body(lines[i])[4:], _body(lines[i + 1])[4:]
    plain.update(first, second)
    got: list[str | None] = []
    for text in (first, second):
        if _is_dev_null(text):
            got.append(None)
            continue
        name, why = _traditional_name(text, plain.p)
        if why:
            sec.problems.append(why)
        got.append(name)
    old, new = got
    if old is not None and new is not None and old != new:
        sec.problems.append(f"the --- line names {old!r}, the +++ line {new!r}")
    if old is None and new is None:
        sec.problems.append("no file name")
    sec.old_path, sec.new_path = old, new
    j = _hunks(lines, i + 2, sec, is_new=old is None, is_delete=new is None)
    return sec, j


def _parse(patch: str) -> tuple[list[FileSection], list[str]]:
    """The file sections of ``patch`` as git apply reads them (apply.c, find_header and parse_chunk), and the problems
    of the patch as a whole. Each section's text runs to the start of the next section, so the texts join to the
    patch from its first section on; lines that git skips between sections stay in the text of the section before."""
    problems = []
    if "\x00" in patch:
        problems.append("the patch holds a NUL byte")
    try:
        patch.encode("utf-8")
    except UnicodeEncodeError:
        problems.append("the patch is not UTF-8 text")
    lines = _lines(patch)
    git_diff = any(ln.startswith("diff --git ") for ln in lines)
    plain = _PlainP()
    found: list[tuple[int, FileSection]] = []
    i = 0
    while i < len(lines):
        got = None
        if lines[i].startswith("diff --git "):
            got = _git_section(lines, i)
        elif _traditional_start(lines, i):
            got = _traditional_section(lines, i, plain)
            if git_diff:
                got[0].problems.append("a section without a diff --git line in a git diff")
        if got is None:
            if lines[i].startswith("diff --git "):
                # git skips the line but keeps its name as the old and new name of the next section (or stops)
                problems.append(f"a diff --git line without header lines at line {i + 1}")
            elif _HUNK.match(lines[i]):
                problems.append(f"a hunk outside any file section at line {i + 1}")
            i += 1
            continue
        found.append((i, got[0]))
        i = max(got[1], i + 1)
    for k, (start, sec) in enumerate(found):
        stop = found[k + 1][0] if k + 1 < len(found) else len(lines)
        sec.text = "".join(lines[start:stop])
    return [sec for _, sec in found], problems


def split_sections(patch: str) -> list[FileSection]:
    """Split a unified diff (git or plain) into per-file sections, as ``git apply`` reads them.

    Lines end at "\\n" only; C-quoted names are unquoted; a "diff --git" name, a "--- " or "+++ " name and a copy or
    rename name are each read the way git reads them; a section ends where git's count of its hunk lines ends. What
    git might read otherwise is in each section's ``problems`` (and :func:`filter_patch` refuses it)."""
    return _parse(patch)[0]


# --------------------------------------------------------------------------- the path policy


def unsafe_path_reason(p: str) -> str | None:
    if not p:
        return "empty path"
    if "\x00" in p:
        return "NUL byte in path"
    pp = PurePosixPath(p)
    if pp.is_absolute() or p.startswith("~"):
        return "absolute path"
    parts = p.split("/")
    if any(part == ".." for part in parts):
        return "parent-directory component"
    if any(part.lower() == ".git" for part in parts):
        return "path inside .git"
    if any(part in ("", ".") for part in parts):
        return "empty or '.' path component"
    return None


def is_protected(p: str, protected: tuple[str, ...]) -> bool:
    name = PurePosixPath(p).name
    return any(fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(name, pat) for pat in protected)


def _reading(sec: FileSection) -> tuple:
    return (sec.old_path, sec.new_path, sec.old_mode, sec.new_mode, sec.is_binary, tuple(sec.renames), tuple(sec.problems))


def filter_patch(patch: str, protected: tuple[str, ...] = DEFAULT_PROTECTED) -> tuple[str, PatchReport]:
    """Return (approved_patch, report). Unsafe sections make the report not ok.

    Every name that git reads in a section counts, its old and its new one: a section is removed when either is
    protected. The report is not ok for an unsafe name, a binary patch, a symlink or gitlink mode (new, old or on the
    index line), copy, rename or similarity header lines (the honest producers diff with ``--no-renames``), and every
    problem of the reading (:func:`split_sections`), protected sections included, since a section that git reads
    otherwise may hide where the next one starts. It is not ok either when git would read the approved patch, without
    the removed sections, otherwise than the sections it keeps."""
    rep = PatchReport()
    keep: list[FileSection] = []
    sections, problems = _parse(patch)
    rep.errors += problems
    for sec in sections:
        names = list(dict.fromkeys(p for p in (sec.old_path, sec.new_path) if p is not None))
        for p in names:
            why = unsafe_path_reason(p)
            if why:
                rep.errors.append(f"{p}: {why}")
        rep.errors += [f"{sec.path}: {why}" for why in sec.problems]
        if sec.is_binary:
            rep.errors.append(f"{sec.path}: binary patches are not accepted")
        if sec.new_mode in LINK_MODES or sec.old_mode in LINK_MODES:
            rep.errors.append(f"{sec.path}: symlink/gitlink modes are not accepted")
        if sec.renames:
            rep.errors.append(f"{sec.path}: copy and rename headers are not accepted (make the diff with --no-renames): "
                              + "; ".join(sec.renames))
        if any(is_protected(p, protected) for p in names):
            rep.removed_protected.append(sec.path)
            continue
        rep.accepted_paths.append(sec.path)
        keep.append(sec)
    if patch.strip() and not sections:
        rep.errors.append("patch has no recognisable file sections")
    approved = "".join(sec.text for sec in keep)
    if approved and not approved.endswith("\n"):
        approved += "\n"
    if rep.ok and approved:
        # In a diff that is not a git diff, git guesses from the first sections how many leading directories to strip,
        # so a removed section can change how git reads the others.
        again, problems = _parse(approved)
        if problems or [_reading(s) for s in again] != [_reading(s) for s in keep]:
            rep.errors.append("removing the protected sections changes how git reads the others")
    return approved, rep


# --------------------------------------------------------------------------- applying a patch


def _git_env() -> dict[str, str]:
    """The environment of ``git apply``: no GIT_* variable of the caller (a hook's GIT_DIR, say), no system or user
    configuration, messages in English, and GIT_DIR naming no repository, so that git never looks for one. Inside a
    work tree, above the workspace or copied into it, git would otherwise apply the paths relative to the top of the
    work tree, skip the others ("Skipped patch") and still exit 0, and read that repository's configuration."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "LANGUAGE"}
    env.update(GIT_DIR=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C")
    return env


def _git_apply(args: list[str], dest: Path, env: dict[str, str]) -> tuple[int, str, str]:
    proc = subprocess.run(["git", "apply", *args], cwd=dest, env=env, capture_output=True, check=False)
    return (proc.returncode, proc.stdout.decode("utf-8", "backslashreplace"),
            proc.stderr.decode("utf-8", "backslashreplace"))


def _quote_c(name: str) -> str:
    """``name`` as git prints it (quote_c_style with core.quotePath on): in double quotes, with C escapes and octal
    bytes, when it holds a control character, a double quote, a backslash or a byte outside ASCII."""
    raw = name.encode("utf-8", "surrogatepass")
    if not any(c < 0x20 or c in (0x22, 0x5C) or c >= 0x7F for c in raw):
        return name
    esc = {v: k for k, v in _C_ESCAPES.items()}
    out = []
    for c in raw:
        if c in esc:
            out.append("\\" + esc[c])
        elif c < 0x20 or c >= 0x7F:
            out.append(f"\\{c:03o}")
        else:
            out.append(chr(c))
    return '"' + "".join(out) + '"'


def _say_name(sec: FileSection) -> str:
    """The name of a section in git apply's "Checking patch" line (apply.c, say_patch_name)."""
    if sec.old_path and sec.new_path and sec.old_path != sec.new_path:
        return f"{_quote_c(sec.old_path)} => {_quote_c(sec.new_path)}"
    return _quote_c(sec.new_path or sec.old_path or "")


def _skipped(log: str) -> str | None:
    skipped = [ln for ln in log.split("\n") if ln.startswith("Skipped patch ")]
    return f"git skipped part of the patch ({skipped[0]})" if skipped else None


def _reading_problem(patch: str, log: str, allowed: set[str] | None = None) -> str | None:
    """Why the dry run's reading of ``patch`` (its "Checking patch" lines, in ``log``) is not this parser's, or why a
    name in it is unsafe or, given ``allowed``, not one of those; None when none of these."""
    lines = log.split("\n")
    sections = split_sections(patch)
    got = [ln[len("Checking patch "):-3] for ln in lines if ln.startswith("Checking patch ") and ln.endswith("...")]
    want = [_say_name(sec) for sec in sections]
    if got != want:
        return (f"git reads the patch as {len(got)} file section(s), {', '.join(got) or 'none'}, where the patch filter "
                f"reads {len(want)}, {', '.join(want) or 'none'}")
    for sec in sections:
        for p in dict.fromkeys(x for x in (sec.old_path, sec.new_path) if x is not None):
            why = unsafe_path_reason(p)
            if why:
                return f"{p}: {why}"
            if allowed is not None and p not in allowed:
                return f"{p}: not a path that the patch filter approved"
    return None


def _links(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): os.readlink(p) for p in root.rglob("*") if p.is_symlink()}


def apply_patch(base_dir: Path, patch: str, dest: Path | None = None, *,
                allowed: Iterable[str] | None = None) -> tuple[Path, str]:
    """Copy ``base_dir`` and apply ``patch`` with ``git apply``. Returns (dir, log).

    A dry run (``git apply --check``) comes first: git must read the patch as :func:`split_sections` does (the same
    sections in the same order, each with the same old and new name), every name must be safe
    (:func:`unsafe_path_reason`; git itself does not check the source of a copy) and, given ``allowed`` (the paths
    that :func:`filter_patch` accepted), one of those, and git must skip nothing; otherwise :class:`PatchApplyError`
    is raised before anything is written. git runs without the caller's GIT_* variables or
    configuration, and never looks for a repository (:func:`_git_env`). After the patch is applied, every new or changed
    symlink must be one that a section with the link mode declares, and none may point outside the workspace. A refusal
    of the patch itself, as opposed to git failing to apply it, is a :class:`PatchPolicyError`.

    Without ``dest`` the copy goes to a new temporary directory, which is removed again when the patch is refused."""
    made = dest is None
    if dest is None:
        dest = Path(tempfile.mkdtemp(prefix="tc_ws_"))
        shutil.rmtree(dest)
    shutil.copytree(base_dir, dest, symlinks=True)
    if not patch.strip():
        return dest, "empty patch (no-op)"
    try:
        links = _links(dest)
        with tempfile.NamedTemporaryFile("wb", suffix=".diff", delete=False) as fh:
            fh.write(patch.encode("utf-8"))
            pfile = fh.name
        try:
            env = _git_env()
            code, out, err = _git_apply(["--check", "--verbose", "--whitespace=nowarn", pfile], dest, env)
            if code != 0:
                raise PatchApplyError(err.strip() or out.strip())
            skipped = _skipped(err)
            if skipped:
                raise PatchApplyError(skipped)
            problem = _reading_problem(patch, err, None if allowed is None else set(allowed))
            if problem:
                raise PatchPolicyError(problem)
            code, out, err = _git_apply(["--whitespace=nowarn", "--verbose", pfile], dest, env)
        finally:
            Path(pfile).unlink(missing_ok=True)
        if code != 0:
            raise PatchApplyError(err.strip() or out.strip())
        skipped = _skipped(err)
        if skipped:
            raise PatchApplyError(skipped)
        declared = {sec.new_path for sec in split_sections(patch)
                    if sec.new_mode == "120000" or (sec.new_mode is None and sec.old_mode == "120000")}
        root = dest.resolve()
        for rel, target in _links(dest).items():
            changed = links.get(rel) != target
            if changed and rel not in declared:
                raise PatchPolicyError(f"symlink that the patch does not declare: {rel}")
            # Defence in depth: no symlink may point outside the workspace (a sibling whose name extends the
            # workspace's is outside it too, hence a path comparison and not a string prefix). One that the base
            # already holds is not the patch's doing.
            if not ((dest / rel).parent / target).resolve().is_relative_to(root):
                raise (PatchPolicyError if changed else PatchApplyError)(f"symlink escapes workspace: {rel}")
    except BaseException:
        if made:
            shutil.rmtree(dest, ignore_errors=True)
        raise
    return dest, (out + err).strip()


class PatchApplyError(RuntimeError):
    pass


class PatchPolicyError(PatchApplyError):
    """apply_patch refused the patch itself: git would read it otherwise than :func:`split_sections`, or it names a
    path that is unsafe or not approved, or it makes a symlink that no section declares or that leaves the workspace.
    :func:`filter_patch` refuses every such patch first; this is the second line."""


def diff_dirs(base: Path, new: Path, *, exclude: tuple[str, ...] = (".git",)) -> str:
    """Unified diff (``a/`` ``b/`` paths) turning tree ``base`` into tree ``new``.

    Computed in a throwaway git repository so that paths are clean and relative,
    renames are not inferred, and binary changes are marked as such. The diff is
    decoded from its bytes as UTF-8, so every carriage return stays (a file with
    CRLF line breaks gives a patch that applies to it).
    """
    def _copy(src: Path, dst: Path) -> None:
        for item in src.iterdir():
            if item.name in exclude:
                continue
            t = dst / item.name
            if item.is_dir() and not item.is_symlink():
                shutil.copytree(item, t, symlinks=True, ignore=shutil.ignore_patterns(*exclude))
            else:
                shutil.copy2(item, t, follow_symlinks=False)

    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "HOME": "/tmp", "PATH": "/usr/bin:/bin:/usr/local/bin"}
    with tempfile.TemporaryDirectory(prefix="tc_diff_") as tmp:
        repo = Path(tmp) / "r"
        repo.mkdir()
        run = lambda *a: subprocess.run(["git", *a], cwd=repo, env=env, capture_output=True, check=True)  # noqa: E731
        run("init", "-q")
        _copy(base, repo)
        run("add", "-A", "-f")
        run("-c", "user.name=tc", "-c", "user.email=tc@localhost", "commit", "-q", "--allow-empty", "-m", "base")
        for item in repo.iterdir():
            if item.name == ".git":
                continue
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            else:
                item.unlink()
        _copy(new, repo)
        # Empty the index before adding the new tree, so that every file is hashed again. Otherwise
        # git's stat cache can take a same-size edit for an unchanged file: copy2 keeps the new
        # file's mtime, and a recreated file can reuse the old inode within the same second.
        run("rm", "-r", "-q", "--cached", "--ignore-unmatch", ".")
        run("add", "-A", "-f")
        out = run("diff", "--cached", "--binary", "--no-renames", "--no-color", "--full-index").stdout
    return out.decode("utf-8")
