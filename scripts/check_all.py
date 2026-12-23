"""Run every offline check of the repository: one line per step with PASS, FAIL or SKIP, its duration and the command
that reruns it, then a total.

Usage: .venv/bin/python scripts/check_all.py [--quick] [--only NAME ...] [--list] [--verbose]

``make check`` runs it with the virtual environment's Python, ``make check-quick`` with ``--quick``, which leaves out
the offline test suite. The steps are the list ``STEPS`` below, the one place to add a check:

1. ``lint``: ruff with the configuration in pyproject.toml, where the dev extra installed it;
2. the generators that paper/README.md lists: the six modes of paper/make_tables.py and paper/make_figures.py; then
   ``tree-generated``: every file is as it was before them, so each regenerates its files byte for byte;
3. the paper's numbers (paper/check_numbers.py) and abstract (scripts/check_abstract.py);
4. the frozen inputs (scripts/verify_frozen_inputs.py, against the frozen commit and the release-audit commit);
5. the task cards, the training selection, the CMA-v2 records, the exploratory re-analysis, the same-code view, the
   attempts table, the triage sidecars, the duplicates, the bench's leaderboard and file schemas and the README's
   figures, each regenerated and compared without writing a tracked file; the data manifests (scripts/build_manifests.py, which
   rewrites them) and the natural prompt templates (scripts/check_natural_prompts.py); then ``tree-records``;
6. ``pdf``: the release PDF rebuilt from the committed paper/ (``git archive HEAD paper``) in a temporary directory,
   with the same SOURCE_DATE_EPOCH, and compared with the committed PDF and its recorded sha256;
7. ``scan``: the tracked-files scan of the working tree and of the commits since the release-audit commit (in a clone
   without it, of the commits not yet pushed, the scan's default);
8. ``tests``: the offline test suite (``pytest -m "not docker"``, with ``-n auto`` where pytest-xdist is installed),
   then ``tree-tests``.

A step SKIPs, with the reason, when it needs what the checkout lacks: the full git history (a shallow clone or a
source archive: ``git fetch --unshallow``), a git checkout (the tree comparisons and ``pdf``), the TeX installation
that made the committed figures and the release PDF (pdfTeX and Biber of Ubuntu 24.04's TeX Live 2023: their bytes
depend on it), or ruff (``lint``). The tree comparisons record every changed or untracked file and its sha256, so a
tree with uncommitted changes can be checked too. The generators rewrite their files in place, as they always do;
this script itself writes only in temporary directories, and it never commits, stashes or restores a file. Exit
status 1 if a step fails, 0 otherwise, 2 on a usage error. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import locale
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HISTORY_HINT = "needs the full git history (git fetch --unshallow)"


def _constant(name: str) -> str:
    """A revision constant of scripts/verify_frozen_inputs.py, which owns them: the one place to point at a tag."""
    text = (ROOT / "scripts" / "verify_frozen_inputs.py").read_text(encoding="utf-8")
    m = re.search(rf'^{name} = "([^"]+)"', text, re.MULTILINE)
    if m is None:
        raise SystemExit(f"check_all: {name} is not defined in scripts/verify_frozen_inputs.py")
    return m.group(1)


FROZEN_REV = _constant("FROZEN_REV")  # the frozen pilot's commit
RELEASE_REV = _constant("RELEASE_REV")  # the release-audit commit (D95) of check (g) and of the scan's --since
RELEASE_PDF = "paper/TraceContract-v0.1.0.pdf"
RELEASE_PDF_SHA256 = "ae41ef7d67a9b12489cca2d2115015ec5dfc472e7465183308a435d630ed68bc"  # docs/reproduce.md
SOURCE_DATE_EPOCH = "1797984000"  # the release PDF's date (2026-12-23 00:00 UTC), as docs/reproduce.md builds it
# The TeX that made the release PDF and the committed figures (paper/evidence_ledger_figures.md records the pdfTeX).
RELEASE_PDFTEX = "3.141592653-2.6-1.40.25 (TeX Live 2023/Debian)"
RELEASE_BIBER = "2.19"
PILOT_RUNS = ("results/runs/pilot-v0.3.2", "results/runs/pilot-v0.3.1", "results/runs/pilot-v0.3", "results/runs/pilot-v0.2",
              "results/runs/pilot-v0.2-h2")
TASKS = ("tasks/CS-01", "tasks/CS-02", "tasks/CS-03", "tasks/CS-04")
PY, TC = "{python}", "{tracecontract}"  # this Python, and the tracecontract command beside it
SINCE = "{since}"  # --since RELEASE_REV where the clone holds it; else nothing: the scan's default, the unpushed commits
XDIST = "{xdist}"  # -n auto (one worker per CPU) where pytest-xdist is installed; else nothing: one process


@dataclass(frozen=True)
class Step:
    """One check. ``command`` runs from the repository root and passes with exit status 0; a step without one is run
    by this script (``builtin``: ``env``, ``tree`` or ``pdf``)."""
    name: str
    command: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()  # "git", "history", "release", "release-tex", "release-biber", "ruff", or a program on PATH
    full: bool = False  # left out by --quick
    builtin: str = ""
    what: str = ""


STEPS: tuple[Step, ...] = (
    Step("env", builtin="env", what="the tracecontract package is the one in this checkout's src/ (make setup)"),
    # pyproject.toml, [tool.ruff]: the rules that find defects; the hash-locked files are excluded (CONTRIBUTING.md).
    Step("lint", (PY, "-m", "ruff", "check", "--no-cache", "src", "tests", "scripts", "paper"), needs=("ruff",)),
    # paper/README.md, "Rebuild and check": each generator must rewrite its files byte for byte.
    Step("tables-pilot", (PY, "paper/make_tables.py", "results/runs/pilot-v0.3.3", "--compare", *PILOT_RUNS)),
    Step("tables-fresh", (PY, "paper/make_tables.py", "--fresh", "results/runs/fresh-v1", "--regrade",
                          "results/runs/pilot-v0.3.5-regrade", "--natural")),
    Step("tables-pilot-numbers", (PY, "paper/make_tables.py", "--pilot-numbers", "results/runs/pilot-v0.3.3")),
    Step("tables-design", (PY, "paper/make_tables.py", "--design"), needs=("history",)),
    Step("tables-natural-run", (PY, "paper/make_tables.py", "--natural-run", "results/runs/natural-pr-v1")),
    Step("tables-common-mode", (PY, "paper/make_tables.py", "--common-mode", "results/analyses/mutation-audit-v2")),
    Step("figures", (PY, "paper/make_figures.py", "results/runs/fresh-v1"), needs=("release-tex",)),
    Step("tree-generated", builtin="tree", needs=("git",), what="the generators left every file as it was"),
    Step("numbers", (PY, "paper/check_numbers.py")),
    Step("abstract", (PY, "scripts/check_abstract.py")),
    Step("frozen-inputs", (PY, "-I", "scripts/verify_frozen_inputs.py"), needs=("history",)),
    Step("task-cards", (TC, "task-card", *TASKS, "--check")),
    Step("training-selection", (PY, "scripts/build_training_selection.py", "--check")),
    Step("cma-v2", (PY, "scripts/cma_v2_extension.py", "regenerate", "--check")),
    Step("exploratory", (PY, "scripts/check_exploratory_reanalysis.py")),
    Step("same-code", (PY, "scripts/same_code_view.py", "--check")),
    Step("attempts-table", (PY, "scripts/export_attempts.py", "--check")),
    Step("triage", (PY, "scripts/triage_controlled.py", "--check")),
    Step("duplicates", (PY, "scripts/find_duplicates.py", *TASKS, "--check")),
    Step("leaderboard", (TC, "bench-leaderboard", "--check")),
    Step("bench-schemas", (TC, "bench-schemas", "--check")),
    Step("readme-figures", (PY, "scripts/render_readme_figures.py", "--check")),
    Step("manifests", (PY, "scripts/build_manifests.py")),
    Step("natural-prompts", (PY, "scripts/check_natural_prompts.py", "summary", "--allow-missing-sources")),
    Step("tree-records", builtin="tree", needs=("git",), what="the manifests and records are as they were"),
    Step("pdf", builtin="pdf", needs=("git", "latexmk", "release-tex", "release-biber"),
         what=f"the release PDF rebuilt from the committed paper/ (HEAD) has the sha256 of {RELEASE_PDF}"),
    Step("scan", (PY, "-I", "scripts/scan_tracked_files.py", SINCE), needs=("git",)),
    Step("tests", (PY, "-m", "pytest", "-q", "-m", "not docker", "-p", "no:cacheprovider", XDIST), full=True),
    Step("tree-tests", builtin="tree", needs=("git",), full=True, what="the test suite left every file as it was"),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(argv: list[str], cwd: Path = ROOT, env: dict[str, str] | None = None) -> tuple[int, str]:
    """Exit status and output (stdout and stderr together) of a command; 127 if the program does not exist."""
    # The locale's encoding, in which the Python steps write and this script prints their output: as UTF-8, a Latin-1
    # step's bytes would be U+FFFD, which a Latin-1 standard output cannot print (the run would end in a traceback).
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding=locale.getpreferredencoding(False),
                           errors="replace", check=False)
    except FileNotFoundError:
        return 127, f"{argv[0]}: not found"
    return p.returncode, p.stdout


def _version(argv: list[str], pattern: str) -> str | None:
    """The first match of ``pattern`` in a program's version output (None without the program)."""
    if shutil.which(argv[0]) is None:
        return None
    m = re.search(pattern, _run(argv)[1])
    return m.group(1).strip() if m else ""


def tree_state(root: Path = ROOT) -> dict[str, str]:
    """Every changed or untracked file (``git status``) with its status code and sha256."""
    out = subprocess.run(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"], cwd=root,
                         capture_output=True, check=True).stdout.decode("utf-8", "surrogateescape")
    state = {}
    for entry in filter(None, out.split("\0")):
        code, path = entry[:2], entry[3:]
        f = root / path
        state[path] = f"{code} {_sha256(f) if f.is_file() else '(absent)'}"
    return state


def tree_changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """The files whose status or content differs between two :func:`tree_state` results, as ``git status`` shows them."""
    return [f"{after[p][:2] if p in after else '  '} {p}" + ("" if p in after else " (as committed again)")
            for p in sorted(before.keys() | after.keys()) if before.get(p) != after.get(p)]


@dataclass
class Context:
    python: str = sys.executable
    quick: bool = False
    verbose: bool = False
    tree: dict[str, str] | None = None  # the state at the last tree comparison
    facts: dict[str, object] = field(default_factory=dict)

    def fact(self, key: str) -> object:
        """Facts about the checkout and its tools, computed once."""
        if key not in self.facts:
            self.facts[key] = self._compute(key)
        return self.facts[key]

    def _compute(self, key: str) -> object:
        if key == "git":
            rc, out = _run(["git", "rev-parse", "--show-toplevel"])
            return rc == 0 and Path(out.strip()).resolve() == ROOT
        if key == "history":
            return bool(self.fact("git")) and _run(["git", "rev-parse", "--is-shallow-repository"])[1].strip() == "false" \
                and all(_run(["git", "cat-file", "-e", f"{rev}^{{commit}}"])[0] == 0 for rev in (FROZEN_REV, RELEASE_REV))
        if key == "release":  # the release commit alone (a shallow clone may hold it)
            return bool(self.fact("git")) and _run(["git", "cat-file", "-e", f"{RELEASE_REV}^{{commit}}"])[0] == 0
        if key == "pdftex":
            return _version(["pdflatex", "--version"], r"pdfTeX (.*)")
        if key == "biber":
            return _version(["biber", "--version"], r"biber version: (\S+)")
        if key == "ruff":  # in this Python's environment, where the dev extra installs it
            return _run([self.python, "-m", "ruff", "--version"])[0] == 0
        if key == "xdist":
            return _run([self.python, "-c", "import xdist"])[0] == 0
        raise KeyError(key)

    def tracecontract(self) -> list[str]:
        cli = Path(self.python).with_name("tracecontract")
        code = "import sys; from tracecontract.cli import main; sys.exit(main())"
        return [str(cli)] if cli.is_file() else [self.python, "-c", code]

    def argv(self, step: Step) -> list[str]:
        out: list[str] = []
        for part in step.command:
            if part == SINCE:
                out += ["--since", RELEASE_REV] if self.fact("release") else []
            elif part == XDIST:
                out += ["-n", "auto"] if self.fact("xdist") else []
            else:
                out += [self.python] if part == PY else self.tracecontract() if part == TC else [part]
        return out


def shown(argv: list[str]) -> str:
    """A command as a person would type it from the repository root."""
    def one(part: str) -> str:
        p = Path(part)
        if p.is_absolute() and p.is_relative_to(ROOT):
            return str(p.relative_to(ROOT))
        found = shutil.which(p.name) if p.is_absolute() else None
        return p.name if found and Path(found).resolve() == p.resolve() else part
    return shlex.join([one(argv[0]), *argv[1:]]) if argv else ""


def pdf_command() -> str:
    return (f'd=$(mktemp -d) && git archive HEAD paper | tar -x -C "$d" && cd "$d/paper" && '
            f"SOURCE_DATE_EPOCH={SOURCE_DATE_EPOCH} FORCE_SOURCE_DATE=1 latexmk -norc -pdf main.tex && sha256sum main.pdf")


def rerun(step: Step, ctx: Context) -> str:
    if step.builtin == "env":
        return shown([ctx.python, "-c", "import tracecontract; print(tracecontract.__file__)"])
    if step.builtin == "tree":
        return "git status --short --untracked-files=all"
    if step.builtin == "pdf":
        return pdf_command()
    return shown(ctx.argv(step))


def unmet(step: Step, ctx: Context) -> str | None:
    """Why a step cannot run here, or None."""
    for need in step.needs:
        if need == "git" and not ctx.fact("git"):
            return "needs a git checkout"
        if need == "history" and not ctx.fact("history"):
            return HISTORY_HINT
        if need == "release" and not ctx.fact("release"):
            return f"needs the release-audit commit {RELEASE_REV}, which this clone lacks (git fetch --unshallow)"
        if need == "release-tex":
            have = ctx.fact("pdftex")
            if have is None:
                return "needs pdflatex"
            if have != RELEASE_PDFTEX:
                return (f"this pdfTeX is {have or 'of an unknown version'}; the committed figures and the release PDF were "
                        f"made with pdfTeX {RELEASE_PDFTEX}, and their bytes depend on it")
        if need == "release-biber":
            have = ctx.fact("biber")
            if have is None:
                return "needs biber"
            if have != RELEASE_BIBER:
                return f"this Biber is {have or 'of an unknown version'}; the release PDF was made with Biber {RELEASE_BIBER}"
        if need == "ruff" and not ctx.fact("ruff"):
            return "needs ruff in this environment: the dev extra pins it (make setup)"
        if need not in ("git", "history", "release", "release-tex", "release-biber", "ruff") and shutil.which(need) is None:
            return f"needs {need}"
    return None


def run_env(ctx: Context) -> tuple[bool, str]:
    rc, out = _run([ctx.python, "-c", "import tracecontract; print(tracecontract.__file__)"])
    want = (ROOT / "src" / "tracecontract" / "__init__.py").resolve()
    lines = out.strip().splitlines()
    if rc == 0 and lines and Path(lines[-1]).resolve() == want:
        return True, ""
    found = f"from {lines[-1]}" if rc == 0 and lines else "not at all"
    return False, (f"tracecontract is imported {found}, not from {want.parent.relative_to(ROOT)}/: run make setup (an "
                   "editable install of this checkout)\n" + (out if rc else ""))


def run_tree(ctx: Context) -> tuple[bool, str]:
    now = tree_state()
    changed = tree_changes(ctx.tree if ctx.tree is not None else now, now)
    ctx.tree = now
    if not changed:
        return True, ""
    return False, (f"{len(changed)} file(s) changed since the last comparison (git diff shows how):\n"
                   + "\n".join(changed[:40]) + ("\n..." if len(changed) > 40 else ""))


def run_pdf(ctx: Context) -> tuple[bool, str]:
    committed = _sha256(ROOT / RELEASE_PDF) if (ROOT / RELEASE_PDF).is_file() else "(absent)"
    with tempfile.TemporaryDirectory(prefix="tc_pdf_") as tmp:
        archive = subprocess.run(["git", "archive", "HEAD", "paper"], cwd=ROOT, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tmp, filter="data")
        paper = Path(tmp) / "paper"
        env = {**os.environ, "SOURCE_DATE_EPOCH": SOURCE_DATE_EPOCH, "FORCE_SOURCE_DATE": "1"}
        rc, out = _run(["latexmk", "-norc", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "main.tex"], paper, env)
        if rc != 0 or not (paper / "main.pdf").is_file():
            return False, out
        built = _sha256(paper / "main.pdf")
    report = (f"rebuilt from HEAD:paper/: sha256 {built}\n{RELEASE_PDF}: sha256 {committed}\n"
              f"recorded for the release: sha256 {RELEASE_PDF_SHA256}")
    return built == committed == RELEASE_PDF_SHA256, report


BUILTINS = {"env": run_env, "tree": run_tree, "pdf": run_pdf}


def run_step(step: Step, ctx: Context) -> tuple[str, float, str]:
    """``(status, seconds, details)`` of one step."""
    if ctx.quick and step.full:
        return "SKIP", 0.0, "left out by --quick"
    reason = unmet(step, ctx)
    if reason is not None:
        return "SKIP", 0.0, reason
    start = time.monotonic()
    if step.builtin:
        try:
            ok, details = BUILTINS[step.builtin](ctx)
        except (OSError, subprocess.CalledProcessError) as exc:  # git or a file failed: the step fails, the run goes on
            ok, details = False, f"{type(exc).__name__}: {exc}"
    else:
        rc, details = _run(ctx.argv(step))
        ok = rc == 0
    return ("PASS" if ok else "FAIL"), time.monotonic() - start, details


def run(steps: tuple[Step, ...], ctx: Context, out=None) -> int:
    """Run the steps in order and print a line for each and the total (to ``out``, standard output if None); 1 if any
    failed."""
    out = sys.stdout if out is None else out
    if ctx.tree is None and ctx.fact("git"):
        ctx.tree = tree_state()
    width = max(len(s.name) for s in steps)
    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0}
    failed: list[str] = []
    start = time.monotonic()
    for step in steps:
        if out.isatty():
            print(f"....          {step.name}", end="\r", file=out, flush=True)
        status, seconds, details = run_step(step, ctx)
        counts[status] += 1
        if details and (status == "FAIL" or ctx.verbose):
            tail = details.rstrip("\n").splitlines()
            if status == "FAIL" and not ctx.verbose and len(tail) > 40:
                tail = ["...", *tail[-40:]]
            print("\n".join("    " + line for line in tail), file=out)
        note = f"{details}: " if status == "SKIP" else ""
        print(f"{status}  {seconds:6.1f} s  {step.name:<{width}}  {note}{rerun(step, ctx)}", file=out, flush=True)
        if status == "FAIL":
            failed.append(step.name)
    total = time.monotonic() - start
    print(f"check_all: {counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped in {total:.0f} s"
          + (f"; failed: {', '.join(failed)}" if failed else ""), file=out, flush=True)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="check_all.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--quick", action="store_true", help="leave out the offline test suite (make check-quick)")
    ap.add_argument("--only", action="append", metavar="NAME", choices=[s.name for s in STEPS],
                    help="run only this step (repeatable); --list names them")
    ap.add_argument("--list", action="store_true", help="print the steps, what each needs and its command, and exit")
    ap.add_argument("--verbose", "-v", action="store_true", help="print the output of every step")
    a = ap.parse_args(argv)
    ctx = Context(quick=a.quick, verbose=a.verbose)
    steps = tuple(s for s in STEPS if not a.only or s.name in a.only)
    if a.list:
        for s in steps:
            needs = f" [needs {', '.join(s.needs)}]" if s.needs else ""
            full = " [not with --quick]" if s.full else ""
            print(f"{s.name}{needs}{full}: {s.what + ': ' if s.what else ''}{rerun(s, ctx)}")
        return 0
    if ctx.fact("git"):
        ctx.tree = tree_state()
    state = ("not a git checkout" if ctx.tree is None else
             f"the tree has {len(ctx.tree)} uncommitted change(s), which the tree steps compare with" if ctx.tree else
             "the tree is clean")
    history = "" if ctx.tree is None or ctx.fact("history") else \
        "; some steps need the full git history, which this clone lacks (git fetch --unshallow)"
    print(f"check_all: {len(steps)} step(s) with {shown([ctx.python])} (Python {sys.version.split()[0]}); {state}{history}",
          flush=True)
    return run(steps, ctx)


if __name__ == "__main__":
    sys.exit(main())
