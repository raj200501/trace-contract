"""The linter of process-separated tests (``tracecontract lint-tests``, :func:`lint_process_separated`), which the bench
runs on every submission before anything is graded (``docs/benchmark.md``): it refuses the checks that pytest would
not run as their spec lists them (the spec lists what :func:`discover_checks` finds statically), skipped checks, and
checks that do not call the sandbox; and every published process-separated verifier passes it."""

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


def _ran(d: Path) -> dict[str, str]:
    """What the grader's pytest does with each test it collects from ``d`` (node id: PASSED, SKIPPED, XFAIL, ...), with
    a stand-in ``tc_sandbox`` whose calls give a result of value 1."""
    stub = d.parent / "stub"
    stub.mkdir(exist_ok=True)
    (stub / "tc_sandbox.py").write_text("class R:\n    ok = True\n    value = 1\n    returncode = 0\n\n\n"
                                        "def run_python(*a, **k):\n    return R()\n\n\n"
                                        "def run_cmd(*a, **k):\n    return R()\n", encoding="utf-8")
    out = subprocess.run([sys.executable, "-m", "pytest", *HARNESS_ARGS, "-vv", "--rootdir", str(d), str(d)],
                         capture_output=True, text=True, check=False, cwd=d, env={**os.environ, "PYTHONPATH": str(stub)})
    ran = {}
    for ln in out.stdout.splitlines():
        parts = ln.split()
        if len(parts) >= 2 and "::" in parts[0] and parts[1] in ("PASSED", "FAILED", "SKIPPED", "XFAIL", "XPASS", "ERROR"):
            ran[parts[0]] = parts[1]
    return ran


REFERENCES = '''\
    from tc_sandbox import run_cmd, run_python

    helper = run_python


    def test_names_it_only():
        f = run_python
        assert f is not None and 1 + 1 == 2


    def test_takes_its_name(run_python):
        assert run_python("result = 1").value == 1


    def test_refers_to_an_alias():
        assert helper is not None and 2 == 2


    def test_defines_a_call_that_it_never_makes():
        def inner():
            return run_cmd(["true"])
        assert inner is not None and 3 == 3


    def test_calls_a_local_alias():
        run = run_python
        assert run("result = 1").value == 1


    def test_calls_the_module_alias():
        assert helper("result = 1").value == 1
'''


def test_a_check_must_call_the_sandbox_and_a_reference_is_not_a_call(tmp_path):
    """A check that names run_python (as an alias, a reference or an argument of that name) without calling it does
    not exercise candidate code: only the two checks that call it pass."""
    d = _dir(tmp_path, {"test_refs.py": REFERENCES})
    assert _codes(d) == {(6, "no_sandbox_call"), (11, "no_sandbox_call"), (15, "no_sandbox_call"),
                         (19, "no_sandbox_call")}


def test_a_fixture_reaches_the_sandbox_by_calling_it_and_only_where_pytest_finds_it(tmp_path):
    d = _dir(tmp_path, {
        "conftest.py": '''\
            import functools

            import pytest

            from tc_sandbox import run_cmd, run_python


            @pytest.fixture
            def runner():
                return run_python


            @pytest.fixture(name="value")
            def _value(runner):
                return runner("result = 2").value


            @pytest.fixture
            def cmd():
                return functools.partial(run_cmd, ["python", "--version"])
        ''',
        "test_fixtures.py": '''\
            def test_calls_what_a_fixture_returns(runner):
                assert runner("result = 1").value == 1


            def test_requests_a_fixture_that_calls(value):
                assert value == 2


            def test_calls_a_partial(cmd):
                assert cmd().returncode == 0


            def test_requests_a_fixture_without_calling_it(runner):
                assert runner is not None and 4 == 4


            def test_requests_a_fixture_of_another_directory(version):
                assert version.returncode == 0
        ''',
    })
    (d / "sub").mkdir()
    (d / "sub" / "conftest.py").write_text(textwrap.dedent('''\
        import pytest

        from tc_sandbox import run_cmd


        @pytest.fixture
        def version():
            return run_cmd(["python", "--version"])
    '''), encoding="utf-8")
    (d / "sub" / "test_sub.py").write_text("def test_version(version):\n    assert version.returncode == 0\n",
                                           encoding="utf-8")
    # the fixture of sub/conftest.py serves sub/ only: pytest finds no fixture named version for test_fixtures.py
    assert {(i.file, i.line, i.code) for i in lint_process_separated(d)} == {
        ("test_fixtures.py", 13, "no_sandbox_call"), ("test_fixtures.py", 17, "no_sandbox_call")}
    ran = _ran(d)
    assert ran["test_fixtures.py::test_requests_a_fixture_of_another_directory"] == "ERROR"
    assert ran["sub/test_sub.py::test_version"] == "PASSED"


HIDDEN = '''\
    from tc_sandbox import run_python


    def test_listed():
        assert run_python("result = 1").value == 1


    if True:
        def test_hidden():
            assert run_python("result = 1").value == 1


    test_alias = test_listed
'''
MODULE_SKIP = '''\
    import unittest

    from tc_sandbox import run_python

    raise unittest.SkipTest("not today")


    def test_listed():
        assert run_python("result = 1").value == 1
'''


def test_tests_that_pytest_collects_or_skips_out_of_the_check_list_are_refused(tmp_path):
    """A test defined in a block or bound by an assignment is collected but not listed, and a module that raises
    SkipTest as it is imported is skipped whole: each is a finding."""
    d = _dir(tmp_path, {"test_hidden.py": HIDDEN, "test_skipped.py": MODULE_SKIP})
    assert discover_checks(d) == ["test_hidden.py::test_listed", "test_skipped.py::test_listed"]
    assert _ran(d) == dict.fromkeys(["test_hidden.py::test_listed", "test_hidden.py::test_hidden",
                                     "test_hidden.py::test_alias"], "PASSED")
    assert {(i.file, i.line, i.code) for i in lint_process_separated(d)} == {
        ("test_hidden.py", 9, "hidden_check"), ("test_hidden.py", 13, "test_binding"),
        ("test_skipped.py", 5, "import_time"), ("test_skipped.py", 5, "skip_call")}


# Each of these makes pytest collect or run tests otherwise than discover_checks lists them (checked by running the
# grader's pytest on them), and the linter reports each at the line given.
EVASIONS = {
    "skip_through_an_alias_of_the_mark": ('''\
        from pytest import mark as m

        from tc_sandbox import run_python


        @m.skip(reason="x")
        def test_a():
            assert run_python("result = 1").value == 1
    ''', {(7, "skip_mark")}),
    "skip_mark_bound_to_a_name": ('''\
        import pytest

        from tc_sandbox import run_python

        later = pytest.mark.xfail


        @later
        def test_a():
            assert run_python("result = 1").value == 0
    ''', {(5, "skip_mark"), (9, "check_decorator")}),
    "skip_function_bound_to_a_name": ('''\
        import pytest

        from tc_sandbox import run_python

        s = pytest.skip


        def test_a():
            s("x")
            assert run_python("result = 1").value == 1
    ''', {(5, "skip_call")}),
    "annotated_pytestmark": ('''\
        import pytest

        from tc_sandbox import run_python

        pytestmark: list = [pytest.mark.skip(reason="x")]


        def test_a():
            assert run_python("result = 1").value == 1
    ''', {(5, "skip_mark")}),
    "unittest_skip_decorator": ('''\
        import unittest

        from tc_sandbox import run_python


        @unittest.skip("x")
        def test_a():
            assert run_python("result = 1").value == 1
    ''', {(7, "skip_mark"), (7, "check_decorator")}),
    "skiptest_in_a_check": ('''\
        import unittest

        from tc_sandbox import run_python


        def test_a():
            if run_python("result = 1").value == 1:
                raise unittest.SkipTest("x")
            assert 1 == 1
    ''', {(8, "skip_call")}),
    "dunder_test": ('''\
        from tc_sandbox import run_python


        def test_a():
            assert run_python("result = 1").value == 1


        test_a.__test__ = False
    ''', {(8, "collection")}),
    "generated_tests": ('''\
        from tc_sandbox import run_python


        def pytest_generate_tests(metafunc):
            if "n" in metafunc.fixturenames:
                metafunc.parametrize("n", [1, 2])


        def test_a(n):
            assert run_python("result = 1").value == n
    ''', {(4, "pytest_hook")}),
    "deleted_check": ('''\
        from tc_sandbox import run_python


        def test_a():
            assert run_python("result = 1").value == 1


        def test_b():
            assert run_python("result = 1").value == 1


        del test_b
    ''', {(12, "test_binding")}),
    "test_name_imported": ('''\
        from tc_sandbox import run_python
        from tc_sandbox import run_python as test_runner


        def test_a():
            assert run_python("result = 1").value == 1
    ''', {(2, "test_binding")}),
    "method_bound_twice": ('''\
        from tc_sandbox import run_python


        class TestA:
            def test_a(self):
                assert run_python("result = 1").value == 1

            test_b = test_a
    ''', {(8, "test_binding")}),
    "inherited_init": ('''\
        from tc_sandbox import run_python


        class Base:
            def __init__(self):
                self.code = "result = 1"


        class TestA(Base):
            def test_a(self):
                assert run_python("result = 1").value == 1
    ''', {(9, "uncollected_class")}),
    "base_outside_the_file": ('''\
        from tc_sandbox import run_python


        class TestA(dict):
            def test_a(self):
                assert run_python("result = 1").value == 1
    ''', {(4, "class_base")}),
    "decorated_class": ('''\
        import dataclasses

        from tc_sandbox import run_python


        @dataclasses.dataclass
        class TestA:
            def test_a(self):
                assert run_python("result = 1").value == 1
    ''', {(7, "uncollected_class")}),
    "property_check": ('''\
        from tc_sandbox import run_python


        class TestA:
            @property
            def test_a(self):
                assert run_python("result = 1").value == 1
    ''', {(6, "check_decorator")}),
    "check_that_yields": ('''\
        from tc_sandbox import run_python


        def test_a():
            assert run_python("result = 1").value == 1
            yield
    ''', {(4, "yield_check")}),
    "globals_at_import": ('''\
        from tc_sandbox import run_python


        def _check():
            assert run_python("result = 1").value == 1


        globals()["test_" + "dyn"] = _check


        def test_a():
            assert run_python("result = 1").value == 1
    ''', {(8, "dynamic_binding")}),
    "exit_at_import": ('''\
        import sys

        from tc_sandbox import run_python

        if sys.version_info > (3,):
            sys.exit(0)


        def test_a():
            assert run_python("result = 1").value == 1
    ''', {(6, "import_time")}),
    "session_exit": ('''\
        import pytest

        from tc_sandbox import run_python


        def test_a():
            assert run_python("result = 1").value == 1
            pytest.exit("done")


        def test_b():
            assert run_python("result = 1").value == 1
    ''', {(8, "skip_call")}),
}


@pytest.mark.parametrize("name", EVASIONS)
def test_what_pytest_collects_or_runs_otherwise_is_refused(tmp_path, name):
    source, expected = EVASIONS[name]
    d = _dir(tmp_path, {"test_e.py": source})
    ran = _ran(d)
    assert set(ran) != set(discover_checks(d)) or set(ran.values()) != {"PASSED"}, ran  # pytest does not run the list
    assert _codes(d) == expected


@pytest.mark.parametrize("files, finding", [
    ({"pytest.ini": "[pytest]\npython_functions = check_*\n"}, ("pytest.ini", 0, "pytest_config")),
    ({"pyproject.toml": "[tool.pytest.ini_options]\npython_functions = ['check_*']\n"},
     ("pyproject.toml", 0, "pytest_config")),
    ({"conftest.py": "collect_ignore = ['test_b.py']\n", "test_b.py": GOOD}, ("conftest.py", 1, "collection")),
    ({"build/test_b.py": GOOD}, ("build/test_b.py", 0, "unsearched_dir")),
    ({".cache/test_b.py": GOOD}, (".cache/test_b.py", 0, "unsearched_dir")),
])
def test_settings_files_and_directories_that_pytest_treats_otherwise_are_refused(tmp_path, files, finding):
    d = _dir(tmp_path, {"test_a.py": GOOD})
    for name, text in files.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(textwrap.dedent(text), encoding="utf-8")
    assert {(i.file, i.line, i.code) for i in lint_process_separated(d)} == {finding}
    assert set(_ran(d)) != set(discover_checks(d))  # a listed check does not run


def test_a_symbolic_link_is_refused(tmp_path):
    d = _dir(tmp_path, {"test_a.py": GOOD})
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "test_b.py").write_text(textwrap.dedent(GOOD), encoding="utf-8")
    (d / "more").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    assert {(i.file, i.code) for i in lint_process_separated(d)} == {("more", "symlink")}


def test_checks_that_pytest_runs_as_listed_pass(tmp_path):
    """Marks, static and class methods, a helper base class, a fixture of a class and a partial are collected and run
    as listed, and pass the linter; so do hypothesis tests (which are linted here, not run: hypothesis is installed in
    the grader's image, not in the development environment)."""
    d = _dir(tmp_path, {"test_ok.py": '''\
        import functools

        import pytest

        import tc_sandbox
        from tc_sandbox import run_python

        call = functools.partial(tc_sandbox.run_python)


        @pytest.mark.slow
        def test_marked():
            assert call("result = 1").value == 1


        class Helpers:
            def _value(self, code):
                return run_python(code).value


        class TestMethods(Helpers):
            @pytest.fixture
            def runner(self):
                return run_python

            def test_inherited_helper(self):
                assert self._value("result = 1") == 1

            def test_class_fixture(self, runner):
                assert runner("result = 1").value == 1

            @staticmethod
            def test_static():
                assert run_python("result = 1").value == 1

            @classmethod
            def test_class(cls):
                assert run_python("result = 1").value == 1
    '''})
    assert lint_process_separated(d) == []
    assert _ran(d) == dict.fromkeys(discover_checks(d), "PASSED") and len(discover_checks(d)) == 5
    (d / "test_given.py").write_text(textwrap.dedent('''\
        from hypothesis import given, settings
        from hypothesis import strategies as st

        from tc_sandbox import run_python


        @settings(max_examples=3, deadline=None)
        @given(st.integers(min_value=0, max_value=3))
        def test_given(x):
            assert run_python(f"result = {x}").value == x
    '''), encoding="utf-8")
    assert lint_process_separated(d) == []


def test_a_byte_order_mark_and_crlf_line_ends_are_read_as_python_reads_them(tmp_path):
    d = _dir(tmp_path, {})
    (d / "test_bom.py").write_bytes(b"\xef\xbb\xbf" + textwrap.dedent(GOOD).replace("\n", "\r\n").encode("utf-8"))
    assert lint_process_separated(d) == []
    assert discover_checks(d) == ["test_bom.py::test_value"] == list(_ran(d))


def test_a_directory_named_like_a_test_file_is_searched_as_pytest_searches_it(tmp_path):
    d = _dir(tmp_path, {"test_a.py": GOOD})
    (d / "test_dir.py").mkdir()
    (d / "test_dir.py" / "test_b.py").write_text(textwrap.dedent(GOOD), encoding="utf-8")
    assert lint_process_separated(d) == []
    assert discover_checks(d) == ["test_a.py::test_value", "test_dir.py/test_b.py::test_value"] == sorted(_ran(d))


def test_lint_tests_refuses_a_path_that_is_not_a_directory(tmp_path):
    for path in (tmp_path / "missing", _dir(tmp_path, {"test_a.py": GOOD}) / "test_a.py"):
        with pytest.raises(SystemExit, match=f"lint-tests refused: {path} is not a directory"):
            main(["lint-tests", str(path)])
