"""The linter of process-separated tests (``tracecontract lint-tests``, :func:`lint_process_separated`), which the bench
runs on every submission before anything is graded (``docs/benchmark.md``): it refuses the checks that pytest would
not run as their spec lists them (the spec lists what :func:`discover_checks` finds statically), skipped checks, and
checks that do not reach the sandbox; and every published process-separated verifier passes it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tracecontract.cli import main
from tracecontract.verifier import discover_checks, lint_process_separated

REPO = Path(__file__).resolve().parents[1]
# The grader's pytest options (tc_runner.py), so that collection here is collection there.
HARNESS_ARGS = ["-q", "-p", "no:cacheprovider", "--import-mode=importlib", "-o", "addopts=",
                "-o", "python_files=test_*.py"]


def _dir(tmp_path: Path, files: dict[str, str]) -> Path:
    d = tmp_path / "tests"
    d.mkdir(exist_ok=True)
    for name, text in files.items():
        (d / name).write_text(textwrap.dedent(text), encoding="utf-8")
    return d


def _codes(d: Path) -> set[tuple[int, str]]:
    return {(i.line, i.code) for i in lint_process_separated(d)}


def _collected(d: Path) -> list[str]:
    """The node ids that the grader's pytest collects from ``d`` (with a stand-in ``tc_sandbox`` on the path: only
    collection runs here)."""
    stub = d.parent / "stub"
    stub.mkdir(exist_ok=True)
    (stub / "tc_sandbox.py").write_text("def run_python(*a, **k): ...\ndef run_cmd(*a, **k): ...\n", encoding="utf-8")
    out = subprocess.run([sys.executable, "-m", "pytest", *HARNESS_ARGS, "--rootdir", str(d), "--collect-only", str(d)],
                         capture_output=True, text=True, check=False, cwd=d, env={**os.environ, "PYTHONPATH": str(stub)})
    ids = [ln.strip() for ln in out.stdout.splitlines() if "::" in ln]
    assert ids, out.stdout + out.stderr
    return ids


GOOD = '''\
    from tc_sandbox import run_python


    def test_value():
        r = run_python("result = 2 + 2")
        assert r.ok, r
        assert r.value == 4
'''


def test_published_process_separated_verifiers_pass_the_linter():
    specs = sorted(REPO.glob("tasks/*/verifiers/*/spec.json"))
    checked = 0
    for f in specs:
        spec = json.loads(f.read_text(encoding="utf-8"))
        if spec["isolation"] != "process_separated":
            continue
        tests = f.parents[2] / spec["test_dir"]
        assert lint_process_separated(tests) == [], f
        assert discover_checks(tests) == [c["check_id"] for c in spec["checks"]], f
        checked += 1
    assert checked == 28  # 4 tasks: C1 to C4, B2, the reference checks and the independent labeler


def test_a_clean_file_is_collected_as_discovered(tmp_path):
    d = _dir(tmp_path, {"test_a.py": GOOD})
    assert lint_process_separated(d) == []
    assert _collected(d) == discover_checks(d) == ["test_a.py::test_value"]


CLASSES = '''\
    import unittest

    from tc_sandbox import run_python


    class TestWithInit:
        def __init__(self):
            self.x = 1

        def test_in_class_with_init(self):
            assert run_python("result = 1").value == 1


    class TestBase:
        def test_inherited(self):
            assert run_python("result = 1").value == 1


    class TestChild(TestBase):
        def test_own(self):
            assert run_python("result = 2").value == 2


    class MyChecks(unittest.TestCase):
        def test_unittest(self):
            assert run_python("result = 1").value == 1


    class TestOuter:
        class TestInner:
            def test_nested(self):
                assert run_python("result = 1").value == 1

        def test_outer(self):
            assert run_python("result = 1").value == 1
'''


def test_test_classes_that_pytest_collects_otherwise_are_refused(tmp_path):
    d = _dir(tmp_path, {"test_classes.py": CLASSES})
    assert _codes(d) == {(6, "uncollected_class"), (19, "inherited_checks"), (24, "unittest_class"),
                         (30, "nested_class")}
    # what pytest collects is not what the spec would list, so every candidate would be a verifier error
    collected, discovered = set(_collected(d)), set(discover_checks(d))
    assert "test_classes.py::TestWithInit::test_in_class_with_init" in discovered - collected  # missing
    assert {"test_classes.py::TestChild::test_inherited", "test_classes.py::MyChecks::test_unittest",
            "test_classes.py::TestOuter::TestInner::test_nested"} <= collected - discovered  # unexpected


def test_duplicate_checks_and_classes_are_refused(tmp_path):
    d = _dir(tmp_path, {"test_dup.py": GOOD + GOOD.replace("from tc_sandbox import run_python\n", "") + '''

    class TestA:
        def test_x(self):
            assert run_python("result = 1").value == 1


    class TestA:
        def test_y(self):
            assert run_python("result = 1").value == 1
    '''})
    assert {c for _, c in _codes(d)} == {"duplicate_check"} and len(_codes(d)) == 2
    assert len(discover_checks(d)) > len(set(_collected(d)))  # the discovery lists what pytest runs once


SKIPS = '''\
    import pytest
    import pytest as pt
    from pytest import importorskip, mark

    from tc_sandbox import run_python

    pytestmark = pytest.mark.skipif(False, reason="x")


    @pytest.mark.skip(reason="x")
    def test_skip():
        assert run_python("result = 1").value == 1


    @mark.xfail(reason="x")
    def test_xfail():
        assert run_python("result = 1").value == 1


    def test_skip_call():
        pt.skip("x")
        assert run_python("result = 1").value == 1


    def test_importorskip():
        importorskip("numpy")
        assert run_python("result = 1").value == 1


    @pt.mark.skipif(True, reason="x")
    class TestSkipped:
        pytestmark = [pytest.mark.xfail]

        def test_m(self):
            assert run_python("result = 1").value == 1


    async def test_async():
        assert run_python("result = 1").value == 1
'''


def test_skips_xfails_and_async_checks_are_refused(tmp_path):
    d = _dir(tmp_path, {"test_skips.py": SKIPS})
    # a decorated check or class is reported at its def or class line
    assert _codes(d) == {(7, "skip_mark"), (11, "skip_mark"), (16, "skip_mark"), (21, "skip_call"), (26, "skip_call"),
                         (31, "skip_mark"), (32, "skip_mark"), (38, "async_check")}


def test_a_check_reaches_the_sandbox_directly_or_through_a_helper_of_its_directory(tmp_path):
    d = _dir(tmp_path, {
        "conftest.py": '''\
            import pytest

            from tc_sandbox import run_cmd


            @pytest.fixture
            def version():
                return run_cmd(["python", "--version"])
        ''',
        "test_helpers.py": '''\
            import json

            import tc_sandbox
            from tc_sandbox import run_python as rp


            def _value(code):
                return rp(code).value


            twice = lambda code: [_value(code), _value(code)]  # noqa: E731
            run = tc_sandbox.run_python


            def test_through_a_function():
                assert _value("result = 1") == 1


            def test_through_a_lambda():
                assert twice("result = 1") == [1, 1]


            def test_through_an_alias():
                assert run("result = 1").value == 1


            def test_through_a_fixture(version):
                assert version.returncode == 0


            def test_through_the_module():
                assert tc_sandbox.run_python("result = 1").value == 1


            class TestMethods:
                def _call(self):
                    return rp("result = 3").value

                def test_through_a_method(self):
                    assert self._call() == 3


            def test_without_the_sandbox():
                assert json.loads("[1]") == [1]
        ''',
    })
    assert _codes(d) == {(43, "no_sandbox_call")}  # only the check that runs no candidate code


def test_files_that_cannot_be_read_or_parsed_are_findings_not_errors(tmp_path):
    d = _dir(tmp_path, {"test_syntax.py": "def test_x(:\n"})
    (d / "test_latin1.py").write_bytes("# caf\xe9\ndef test_y():\n    assert 1\n".encode("latin-1"))
    issues = lint_process_separated(d)
    assert [(i.file, i.code) for i in issues] == [("test_latin1.py", "syntax"), ("test_syntax.py", "syntax")]
    assert all(str(tmp_path) not in i.message for i in issues)  # file names relative to the directory


def test_pytest_plugins_is_an_import(tmp_path):
    d = _dir(tmp_path, {"conftest.py": 'pytest_plugins = ["mypkg.plugin"]\n', "test_a.py": GOOD})
    assert [(i.file, i.code) for i in lint_process_separated(d)] == [("conftest.py", "forbidden_import")]


def test_lint_tests_cli_exits_non_zero_on_findings(tmp_path, capsys):
    d = _dir(tmp_path, {"test_skips.py": SKIPS})
    with pytest.raises(SystemExit):
        main(["lint-tests", str(d)])
    printed = json.loads(capsys.readouterr().out)
    assert printed["ok"] is False and {i["code"] for i in printed["issues"]} == {"skip_mark", "skip_call", "async_check"}
