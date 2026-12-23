"""scripts/check_all.py (``make check``), the Makefile and the CI workflow: the list of steps, the line printed per
step, the skips and their reasons, the tree comparison, and the commands that the documentation lists.

Offline. The steps that run here are the paper's two fast checks and synthetic commands; the tree comparison runs in
a temporary git repository.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_all", ROOT / "scripts" / "check_all.py")
ca = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ca  # dataclasses resolve their annotations through sys.modules
spec.loader.exec_module(ca)

LINE = re.compile(r"^(PASS|FAIL|SKIP) +\d+\.\d s  (\S+) +(.*)$")


def _generators(text: str) -> set[tuple[str, ...]]:
    """The make_tables.py and make_figures.py commands of a Markdown text, continuation lines joined."""
    text = re.sub(r"\\\n\s*", " ", text)
    found = set()
    for line in text.splitlines():
        m = re.search(r"\.venv/bin/python (paper/make_(?:tables|figures)\.py[^`#]*)", line)
        if m:
            found.add(tuple(m.group(1).split()))
    return found


def test_the_steps_are_named_once_and_their_scripts_exist():
    names = [s.name for s in ca.STEPS]
    assert len(names) == len(set(names))
    for s in ca.STEPS:
        assert bool(s.command) != bool(s.builtin), s.name
        assert not s.builtin or s.builtin in ca.BUILTINS
        for part in s.command:
            if part.endswith(".py"):
                assert (ROOT / part).is_file(), part
            elif part.startswith(("results/", "tasks/")):
                assert (ROOT / part).exists(), part
    # The test suite and its tree comparison are the only steps that --quick leaves out.
    assert [s.name for s in ca.STEPS if s.full] == ["tests", "tree-tests"]


def test_the_duplicates_step_checks_the_four_tasks():
    # Without a task directory find_duplicates.py checked nothing and passed; it is now a usage error (exit status 2).
    step = next(s for s in ca.STEPS if s.name == "duplicates")
    assert all(t in step.command for t in ca.TASKS) and step.command[-1] == "--check"


def test_every_generator_that_the_documentation_lists_is_a_step():
    steps = {tuple(s.command[1:]) for s in ca.STEPS if s.command and s.command[1].startswith("paper/make_")}
    documented = _generators((ROOT / "docs" / "reproduce.md").read_text(encoding="utf-8"))
    assert documented == steps  # reproduce.md lists the seven, as check_all runs them
    assert _generators((ROOT / "paper" / "README.md").read_text(encoding="utf-8")) <= steps
    i = [s.name for s in ca.STEPS].index("tree-generated")
    assert all(s.name in ("env", "lint") or s.command[1].startswith("paper/make_") for s in ca.STEPS[:i])


def test_the_revisions_are_the_frozen_check_s_and_the_pdf_hash_is_the_committed_pdf_s():
    vfi_text = (ROOT / "scripts" / "verify_frozen_inputs.py").read_text()
    assert f'FROZEN_REV = "{ca.FROZEN_REV}"' in vfi_text and f'RELEASE_REV = "{ca.RELEASE_REV}"' in vfi_text
    assert hashlib.sha256((ROOT / ca.RELEASE_PDF).read_bytes()).hexdigest() == ca.RELEASE_PDF_SHA256
    assert ca.RELEASE_PDF_SHA256 in (ROOT / "docs" / "reproduce.md").read_text(encoding="utf-8")
    assert ca.RELEASE_PDFTEX in (ROOT / "paper" / "evidence_ledger_figures.md").read_text()
    assert f"SOURCE_DATE_EPOCH={ca.SOURCE_DATE_EPOCH}" in (ROOT / "docs" / "reproduce.md").read_text(encoding="utf-8")


def test_a_step_skips_with_its_reason(monkeypatch):
    ctx = ca.Context(facts={"git": True, "history": False, "pdftex": "3.14 (TeX Live 2025)", "biber": None})
    assert ca.unmet(ca.Step("x", ("true",), needs=("history",)), ctx) == "needs the full git history (git fetch --unshallow)"
    assert "this pdfTeX is 3.14 (TeX Live 2025)" in ca.unmet(ca.Step("x", ("true",), needs=("release-tex",)), ctx)
    assert ca.unmet(ca.Step("x", ("true",), needs=("release-biber",)), ctx) == "needs biber"
    assert ca.unmet(ca.Step("x", ("true",), needs=("no-such-program-here",)), ctx) == "needs no-such-program-here"
    assert ca.unmet(ca.Step("x", ("true",), needs=("git",)), ctx) is None
    ctx.facts["release"] = False
    assert ca.unmet(ca.Step("x", ("true",), needs=("release",)), ctx) == \
        f"needs the release-audit commit {ca.RELEASE_REV}, which this clone lacks (git fetch --unshallow)"
    ctx.facts["pdftex"] = None
    assert ca.unmet(ca.Step("x", ("true",), needs=("release-tex",)), ctx) == "needs pdflatex"
    ctx.facts["ruff"] = False
    assert ca.unmet(ca.Step("x", ("true",), needs=("ruff",)), ctx) == \
        "needs ruff in this environment: the dev extra pins it (make setup)"
    ctx.facts["ruff"] = True
    assert ca.unmet(ca.Step("x", ("true",), needs=("ruff",)), ctx) is None
    assert ca.run_step(ca.Step("tests", ("true",), full=True), ca.Context(quick=True)) == ("SKIP", 0.0, "left out by --quick")


def test_one_line_per_step_the_failing_output_and_the_total():
    py = sys.executable
    steps = (ca.Step("ok", (ca.PY, "-c", "print('quiet')")),
             ca.Step("bad", (ca.PY, "-c", "import sys; print('the reason'); sys.exit(3)")),
             ca.Step("later", (ca.PY, "-c", "pass"), needs=("history",)))
    out = io.StringIO()
    ctx = ca.Context(python=py, facts={"git": False, "history": False})
    assert ca.run(steps, ctx, out) == 1
    lines = out.getvalue().splitlines()
    assert [LINE.match(x).group(1, 2) for x in lines if LINE.match(x)] == [("PASS", "ok"), ("FAIL", "bad"), ("SKIP", "later")]
    assert "    quiet" not in lines and "    the reason" in lines  # the output of a failing step only
    assert lines[-1].startswith("check_all: 1 passed, 1 failed, 1 skipped in ") and lines[-1].endswith("; failed: bad")
    assert "SKIP  " in lines[-2] and "needs the full git history (git fetch --unshallow): " in lines[-2]
    shown = LINE.match(next(x for x in lines if x.startswith("FAIL"))).group(3)
    assert shown.endswith("-c 'import sys; print('\"'\"'the reason'\"'\"'); sys.exit(3)'")
    out = io.StringIO()
    assert ca.run(steps[:1], ca.Context(python=py, facts={"git": False}), out) == 0
    assert out.getvalue().splitlines()[-1].startswith("check_all: 1 passed, 0 failed, 0 skipped in ")


def test_the_scan_covers_the_commits_since_the_release_where_the_clone_holds_it():
    scan = next(s for s in ca.STEPS if s.name == "scan")
    with_release = ca.Context(python="py", facts={"git": True, "release": True})
    assert with_release.argv(scan)[-2:] == ["--since", ca.RELEASE_REV]
    without = ca.Context(python="py", facts={"git": True, "release": False})
    assert without.argv(scan) == ["py", "-I", "scripts/scan_tracked_files.py"]


def test_lint_runs_right_after_env_as_make_lint_runs_it(tmp_path):
    assert [s.name for s in ca.STEPS[:2]] == ["env", "lint"]
    lint = ca.STEPS[1]
    assert lint.needs == ("ruff",) and not lint.full
    argv = ca.Context(python="py").argv(lint)
    assert argv == ["py", "-m", "ruff", "check", "--no-cache", "src", "tests", "scripts", "paper"]
    assert "\n\t$(PYTHON) -m ruff check --no-cache src tests scripts paper\n" in (ROOT / "Makefile").read_text()
    assert ca.Context(python=str(tmp_path / "no-python")).fact("ruff") is False  # the step skips there
    if importlib.util.find_spec("ruff") is not None:
        assert ca.Context(python=sys.executable).fact("ruff") is True


def test_the_suite_runs_on_one_worker_per_cpu_only_where_pytest_xdist_is_installed(tmp_path):
    tests = next(s for s in ca.STEPS if s.name == "tests")
    serial = ["py", "-m", "pytest", "-q", "-m", "not docker", "-p", "no:cacheprovider"]
    assert ca.Context(python="py", facts={"xdist": True}).argv(tests) == [*serial, "-n", "auto"]
    assert ca.Context(python="py", facts={"xdist": False}).argv(tests) == serial
    assert ca.Context(python=str(tmp_path / "no-python")).fact("xdist") is False
    assert ca.Context(python=sys.executable).fact("xdist") is (importlib.util.find_spec("xdist") is not None)


def test_the_dev_extra_and_the_constraints_pin_the_same_ruff_and_the_workers():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    dev = project["optional-dependencies"]["dev"]
    pins = dict(line.split("==") for line in (ROOT / "constraints.txt").read_text().splitlines()
                if line and not line.startswith("#"))
    ruff = next(d for d in dev if d.startswith("ruff"))
    assert ruff == f"ruff=={pins['ruff']}"
    assert any(d.startswith("pytest-xdist") for d in dev) and {"pytest-xdist", "execnet"} <= pins.keys()
    assert f"ruff {pins['ruff']}" in (ROOT / "pyproject.toml").read_text()  # the version [tool.ruff] is written for
    assert f"ruff, pinned to {pins['ruff']}," in (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")


def test_a_builtin_step_that_raises_fails_and_the_run_goes_on(monkeypatch):
    def broken(ctx):
        raise subprocess.CalledProcessError(128, ["git", "archive"])

    monkeypatch.setitem(ca.BUILTINS, "pdf", broken)
    out = io.StringIO()
    steps = (ca.Step("pdf", builtin="pdf"), ca.Step("ok", (ca.PY, "-c", "pass")))
    assert ca.run(steps, ca.Context(python=sys.executable, facts={"git": False}), out) == 1
    assert "    CalledProcessError: Command '['git', 'archive']' returned non-zero exit status 128." in out.getvalue()
    assert out.getvalue().splitlines()[-1].startswith("check_all: 1 passed, 1 failed, 0 skipped in ")


def test_the_paper_checks_pass_through_main(capsys):
    assert ca.main(["--only", "numbers", "--only", "abstract"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("check_all: 2 step(s) with ")
    assert [LINE.match(x).group(1, 2) for x in lines[1:3]] == [("PASS", "numbers"), ("PASS", "abstract")]
    assert LINE.match(lines[1]).group(3).endswith("paper/check_numbers.py")


def test_list_names_every_step_and_unknown_names_are_refused(capsys):
    assert ca.main(["--list"]) == 0
    listed = [x.split(":")[0].split(" [")[0] for x in capsys.readouterr().out.splitlines()]
    assert listed == [s.name for s in ca.STEPS]
    with pytest.raises(SystemExit) as exc:
        ca.main(["--only", "no-such-step"])
    assert exc.value.code == 2


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True,
                   capture_output=True)


def test_the_tree_comparison_sees_new_changed_and_restored_files(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("committed\n")
    (tmp_path / "b.txt").write_text("committed\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "c")
    (tmp_path / "a.txt").write_text("an uncommitted change\n")
    before = ca.tree_state(tmp_path)
    assert ca.tree_changes(before, ca.tree_state(tmp_path)) == []  # a dirty tree compares with itself
    (tmp_path / "a.txt").write_text("rewritten differently\n")
    (tmp_path / "b.txt").write_text("changed\n")
    (tmp_path / "new.txt").write_text("new\n")
    assert ca.tree_changes(before, ca.tree_state(tmp_path)) == [" M a.txt", " M b.txt", "?? new.txt"]
    (tmp_path / "a.txt").write_text("committed\n")
    (tmp_path / "b.txt").write_text("committed\n")
    (tmp_path / "new.txt").unlink()
    assert ca.tree_changes(before, ca.tree_state(tmp_path)) == ["   a.txt (as committed again)"]


def test_the_makefile_runs_check_all_and_sets_up_as_the_readme_does():
    make = (ROOT / "Makefile").read_text()
    assert "\n\t$(PYTHON) scripts/check_all.py\n" in make and "\n\t$(PYTHON) scripts/check_all.py --quick\n" in make
    assert make.count('-c constraints.txt -e ".[dev,data]"') == 4  # uv and pip, each echoed and run
    assert "for t in $(TASKS); do .venv/bin/tracecontract snapshot tasks/$$t" in make
    assert re.search(r"^TASKS := CS-01 CS-02 CS-03 CS-04$", make, re.MULTILINE)


def test_the_workflow_runs_make_check_once_per_commit_and_the_rest_only_by_hand():
    wf = (ROOT / ".github" / "workflows" / "check.yml").read_text()
    assert "\npermissions:\n  contents: read\n" in wf and "secrets" not in wf
    # a push to main and a pull request start a run; the same commit pushed to another branch too starts no second
    # run, and no run is cancelled by a later one (D103)
    assert re.search(r"^on:\n  push:\n    branches: \[main\]\n  pull_request:\n  workflow_dispatch:\n", wf, re.MULTILINE)
    assert "concurrency" not in wf and "cancel-in-progress" not in wf
    jobs = dict(re.findall(r"^  (\w+):\n((?:    .*\n|\n)*)", wf.split("\njobs:\n", 1)[1], re.MULTILINE))
    assert sorted(jobs) == ["docker", "lint", "offline", "paper"]
    assert "if:" not in jobs["offline"] and "run: make check\n" in jobs["offline"]
    # ruff alone, at the version of constraints.txt, in every run; it reads no history
    assert "if:" not in jobs["lint"] and "run: make lint\n" in jobs["lint"] and "fetch-depth" not in jobs["lint"]
    assert "uv pip install --python .venv/bin/python -c constraints.txt ruff\n" in jobs["lint"]
    # only the offline job saves setup-uv's cache: the lint job's, of ruff alone, would take the same key (D103)
    assert "enable-cache: false" in jobs["lint"] and "save-cache: false" in jobs["docker"]
    assert "cache" not in jobs["offline"]
    for name in ("offline", "docker"):  # a network error in one fetch from github.com is tried again, twice
        assert "for try in 1 2 3; do\n              .venv/bin/tracecontract snapshot tasks/$t && break\n" in jobs[name]
    for name in ("docker", "paper"):
        assert "    if: github.event_name == 'workflow_dispatch'\n" in jobs[name]
    assert "pytest -q -m docker" in jobs["docker"] and "--only pdf" in jobs["paper"]
    for name, job in jobs.items():
        assert "runs-on: ubuntu-24.04" in job and (name == "lint" or "fetch-depth: 0" in job)
    assert all(re.fullmatch(r"[\w-]+/[\w-]+@v\d+", u) for u in re.findall(r"uses: (\S+)", wf))  # majors only
    reproduce = (ROOT / "docs" / "reproduce.md").read_text(encoding="utf-8")
    for package in re.search(r"--no-install-recommends ([^\n]+(?:\\\n[^\n]+)*)", wf).group(1).replace("\\", " ").split():
        assert package in reproduce, package


def _github_slug(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped, spaces as hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def test_every_link_to_a_section_of_the_reproduce_page_names_one_of_its_headings():
    text = (ROOT / "docs" / "reproduce.md").read_text(encoding="utf-8")
    headings, fenced = set(), False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("#"):
            headings.add(_github_slug(line.lstrip("#")))
    assert _github_slug("The paper's numbers, tables and figures") == "the-papers-numbers-tables-and-figures"
    links = re.findall(r"\]\(#([^)]+)\)", text)
    assert links and set(links) <= headings, sorted(set(links) - headings)
