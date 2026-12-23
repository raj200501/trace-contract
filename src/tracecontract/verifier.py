"""Verifier specs: hashing, check discovery, linting, and freezing.

A verifier is a directory of pytest files plus a :class:`VerifierSpec`. For the
process-separated isolation level, tests may touch candidate code only through
``tc_sandbox.run_python`` / ``tc_sandbox.run_cmd``. :func:`lint_process_separated`
enforces the parts of that rule that can be checked statically:

* no ``import`` of anything except the standard library, ``pytest``,
  ``hypothesis`` and ``tc_sandbox`` (so candidate modules are never imported into
  the grader process), and no ``pytest_plugins``;
* no ``open()`` writes to a literal path in the candidate workspace or the results
  directory (other writes are not detected);
* no parametrised tests;
* each test calls ``run_python`` or ``run_cmd`` (imported from ``tc_sandbox``, or
  called as attributes of that module): directly, through a helper of its file that
  calls one (a function, a method of its class, a lambda, or an alias or
  ``functools.partial`` of one of these), or through a fixture that calls one,
  defined in its file or in a ``conftest.py`` of its directory or a directory above
  it. A name that is not called does not count: a reference, an alias that is never
  called or an argument of that name is not a call. Each test also has an assertion
  beyond ``r.ok`` (to limit no-exception-only checks, see tc_sandbox residual risk);
* every check that :func:`discover_checks` lists is one the grader's pytest collects
  and runs as listed, and no other test is collected, as far as the source shows:

  * no ``async def`` check (the grader's pytest has no async plugin and skips it)
    and no check that yields (pytest does not run it);
  * nothing that skips, xfails or stops a check, wherever a file names it: no
    ``skip``, ``skipif`` or ``xfail`` mark (also through an alias of ``pytest.mark``),
    no ``pytest.skip``, ``pytest.xfail``, ``pytest.importorskip`` or ``pytest.exit``,
    called or not, no ``unittest.skip``, ``skipIf``, ``skipUnless``,
    ``expectedFailure`` or ``SkipTest``, and no ``getattr`` on ``pytest``,
    ``unittest`` or a mark (a skipped check is a verifier error);
  * a check's decorators are pytest marks, hypothesis decorators, ``staticmethod``
    or ``classmethod`` (pytest may not collect what another decorator returns: a
    fixture or a property, for example);
  * a name that starts with ``test`` or ``Test`` is bound in a test file only by a
    ``def`` or ``class`` statement at the top level of the module or of a ``Test*``
    class body: not by an assignment, an import, a loop, ``with`` or ``except``
    target, ``del`` or ``global`` (pytest collects what the name holds when the import
    ends), and no test is defined inside an ``if``, ``for``, ``while``, ``try``,
    ``with`` or ``match`` block;
  * no ``exec``, ``globals``, ``locals``, ``vars``, ``setattr``, ``delattr`` or
    ``__import__`` call, no ``sys.modules``, ``__dict__``, ``__globals__``,
    ``__builtins__``, ``f_globals`` or ``f_locals``, and in the code that runs when a
    file is imported (outside function bodies) no ``eval`` call, no ``raise``, and no
    ``sys.exit``, ``os._exit``, ``os.abort``, ``exit`` or ``quit`` call: these can
    bind tests that the source does not show, or skip or stop a file's collection;
  * no pytest hook (a ``pytest_*`` function, which can change what pytest collects
    and how it runs it), no ``collect_ignore`` or ``collect_ignore_glob``, and no
    ``__test__``;
  * no ``Test*`` class that pytest does not collect: one with an ``__init__`` or
    ``__new__``, its own or one of a base class of its file, or a decorator that is
    not a pytest mark; and none whose base classes are not classes of its file (whose
    methods and ``__init__`` the linter cannot see) or that has class keywords (a
    metaclass, for example);
  * no ``Test*`` class that inherits test methods or is nested in another, no
    ``unittest.TestCase`` class (pytest collects it whatever its name), and no check
    defined twice;
  * no Python file in a directory that pytest does not search (a hidden directory,
    ``build``, ``dist``, ``venv``, ``node_modules``, ``CVS``, ``_darcs``,
    ``{arch}``, ``*.egg``, ``__pycache__`` or a virtual environment), no
    ``pytest.ini``, ``.pytest.ini``, ``pyproject.toml``, ``tox.ini`` or ``setup.cfg``
    in the directory (pytest reads settings from them, ``python_functions`` for
    example), and no symbolic link.

The linter reads the source; it does not run it. Code that binds a test, or skips
or stops a check, in a way that these rules do not name (by importing pytest
through ``importlib``, for example) is not detected. The prompts additionally ask
that every test go through the sandbox and write only under ``/tmp``; the lint does
not verify that.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .schemas import CONFIG_LABEL, CheckSpec, GenerationRecord, Isolation, VerifierCondition, VerifierSpec

ALLOWED_IMPORTS = {"pytest", "hypothesis", "tc_sandbox"} | set(sys.stdlib_module_names)
FORBIDDEN_PATH_PREFIXES = ("/work", "/results", "/mnt/candidate")


def hash_test_dir(test_dir: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(test_dir.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(p.relative_to(test_dir).as_posix().encode() + b"\0")
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def discover_checks(test_dir: Path) -> list[str]:
    """Static pytest node ids (``file.py::test_x`` / ``file.py::TestC::test_x``): the top-level ``test*`` functions and
    the ``test*`` methods of top-level ``Test*`` classes of the ``test_*.py`` files under ``test_dir`` (regular files;
    a byte-order mark is dropped, as Python drops it).

    Parametrised tests are not expanded; verifier tests must not be parametrised
    (each scored check needs a stable, unique id). A test that pytest finds in
    another way is not listed: :func:`lint_process_separated` refuses the files that
    define one.
    """
    ids: list[str] = []
    for f in sorted(p for p in test_dir.rglob("test_*.py") if p.is_file()):
        rel = f.relative_to(test_dir).as_posix()
        tree = ast.parse(f.read_text(encoding="utf-8").removeprefix("\ufeff"), filename=str(f))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                ids.append(f"{rel}::{node.name}")
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                        ids.append(f"{rel}::{node.name}::{sub.name}")
    return ids


@dataclass
class LintIssue:
    file: str
    line: int
    code: str
    message: str


def _is_parametrize(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    return isinstance(target, ast.Attribute) and target.attr == "parametrize"


def lint_process_separated(test_dir: Path) -> list[LintIssue]:
    """The findings of the linter of process-separated tests on the files of ``test_dir`` (the rules are in the module
    docstring); an empty list means the tests pass it. ``tracecontract lint-tests`` prints them."""
    sandbox_names = {"run_python", "run_cmd"}
    skip_marks = {"skip", "skipif", "xfail"}
    pytest_stops = {"skip", "xfail", "importorskip", "exit"}  # exit stops the whole session
    unittest_skips = {"skip", "skipIf", "skipUnless", "expectedFailure", "SkipTest"}
    # what can bind or change names that the source does not show; eval only where it runs as a file is imported (a
    # published check calls it in its body, where it cannot bind a name of the module)
    namespace_calls = {"exec", "globals", "locals", "vars", "setattr", "delattr", "__import__"}
    namespace_attrs = {"__dict__", "__globals__", "__builtins__", "f_globals", "f_locals"}
    exits = {"exit", "_exit", "abort", "quit"}  # sys.exit, os._exit, os.abort, exit and quit
    collection = {"collect_ignore", "collect_ignore_glob", "__test__"}  # names that change what pytest collects
    wrappers = {"partial", "staticmethod", "classmethod"}  # a call of one of these returns its first argument, wrapped
    hypothesis_decorators = {"given", "settings", "example", "seed", "reproduce_failure"}
    compound = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.TryStar, ast.With, ast.AsyncWith, ast.Match)
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    # the files that pytest reads settings from in the directory it runs on, and the directories it does not search
    config_files = {"pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"}
    unsearched = {"build", "dist", "CVS", "_darcs", "node_modules", "venv", "{arch}", "__pycache__"}
    # How a call reaches the sandbox, in a scope: (reach, modules, methods, owners) are the names whose call runs it,
    # the names of the tc_sandbox module, the methods of the class whose call runs it, and the names a method of the
    # class is called through (the class's name, and self or cls in a method).
    Env = tuple[set[str], set[str], set[str], set[str]]

    def is_test(name: str) -> bool:
        """A name that pytest collects a test from: ``test*`` (a function or method) or ``Test*`` (a class)."""
        return name.startswith(("test", "Test"))

    def statements(body: list[ast.stmt], nested: bool = False) -> Iterator[tuple[ast.stmt, bool]]:
        """The statements of a module or class body and of its if, for, while, try, with and match blocks (those are
        ``nested``), not those of the functions and classes it defines."""
        for node in body:
            yield node, nested
            if isinstance(node, compound):
                blocks = [getattr(node, k, []) for k in ("body", "orelse", "finalbody")]
                blocks += [h.body for h in getattr(node, "handlers", [])] + [c.body for c in getattr(node, "cases", [])]
                for block in blocks:
                    yield from statements(block, True)

    def running(nodes: list[ast.AST]) -> Iterator[ast.AST]:
        """The nodes that run when ``nodes`` run: not the bodies of the functions and lambdas they define (their
        decorators and default values do run, and so does a class body)."""
        stack = list(nodes)
        while stack:
            node = stack.pop()
            yield node
            if isinstance(node, (*funcs, ast.Lambda)):
                a = node.args
                stack += [*getattr(node, "decorator_list", []), *a.defaults, *(d for d in a.kw_defaults if d)]
            else:
                stack += ast.iter_child_nodes(node)

    def params(fn: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> set[str]:
        a = fn.args
        return {x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg) if x}

    def first_param(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
        positional = [*fn.args.posonlyargs, *fn.args.args]
        return {positional[0].arg} if positional else set()

    def header(node: ast.stmt) -> list[ast.AST]:
        """The parts of a statement that run in the scope it is in: not its nested blocks, nor a class's body."""
        if isinstance(node, (ast.If, ast.While)):
            return [node.test]
        if isinstance(node, (ast.For, ast.AsyncFor)):
            return [node.target, node.iter]
        if isinstance(node, (ast.With, ast.AsyncWith)):
            return list(node.items)
        if isinstance(node, ast.Match):
            return [node.subject, *(c.pattern for c in node.cases), *(c.guard for c in node.cases if c.guard)]
        if isinstance(node, (ast.Try, ast.TryStar)):
            return [h.type for h in node.handlers if h.type]
        if isinstance(node, ast.ClassDef):
            return [*node.decorator_list, *node.bases, *node.keywords]
        return [node]

    def bound(node: ast.stmt) -> list[str]:
        """The names that a statement of a module or class body binds or deletes in that scope, but for the name of a
        def or class statement."""
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return [a.asname or a.name.split(".")[0] for a in node.names if a.name != "*"]
        tops: list[ast.AST] = []
        if isinstance(node, (ast.Assign, ast.AugAssign)) or (isinstance(node, ast.AnnAssign) and node.value):
            tops = list(node.targets) if isinstance(node, ast.Assign) else [node.target]
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            tops = [node.target]
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            tops = [i.optional_vars for i in node.items if i.optional_vars]
        elif isinstance(node, ast.Delete):
            tops = list(node.targets)
        names = [n.id for t in tops for n in ast.walk(t) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)]
        if isinstance(node, (ast.Try, ast.TryStar)):
            names += [h.name for h in node.handlers if h.name]
        if isinstance(node, ast.Match):
            names += [x for c in node.cases for p in ast.walk(c.pattern) for x in (getattr(p, "name", None),
                                                                                   getattr(p, "rest", None)) if x]
        walrus = [n.target.id for n in running(header(node)) if isinstance(n, ast.NamedExpr)]
        return names + walrus

    def aliases_in(nodes: list[ast.AST] | Iterator[ast.AST]) -> dict[str, ast.expr]:
        """The single names that the assignments among ``nodes`` bind, with their values."""
        out: dict[str, ast.expr] = {}
        for n in nodes:
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    if isinstance(t, ast.Name):
                        out[t.id] = n.value
        return out

    def file_names(tree: ast.Module) -> dict[str, set[str]]:
        """What a file's imports, and its single-name aliases of the modules and of the mark, bind: the sandbox's
        functions and module, pytest, its mark, its functions that skip, xfail or stop a check and its fixture
        decorator, unittest and its skips, hypothesis and its test decorators, sys, sys.modules and os."""
        names: dict[str, set[str]] = {"sandbox": set(), "sandbox_mod": set(), "pytest": {"pytest"}, "mark": {"mark"},
                                      "stop": set(), "fixture": {"fixture"}, "unittest": {"unittest"},
                                      "unittest_skip": set(), "hypothesis": {"hypothesis"}, "hypothesis_deco": set(),
                                      "sys": {"sys"}, "os": {"os"}, "modules": set()}
        modules = {"tc_sandbox": "sandbox_mod", "pytest": "pytest", "unittest": "unittest", "hypothesis": "hypothesis",
                   "sys": "sys", "os": "os"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    top = a.name.split(".")[0]
                    if top in modules and (a.asname is None or a.name == top):
                        names[modules[top]].add(a.asname or top)
            elif isinstance(node, ast.ImportFrom) and not node.level:
                top = (node.module or "").split(".")[0]
                for a in node.names:
                    local = a.asname or a.name
                    if top == "tc_sandbox" and a.name in sandbox_names:
                        names["sandbox"].add(local)
                    elif top == "pytest" and a.name in pytest_stops | {"mark", "fixture"}:
                        names["stop" if a.name in pytest_stops else a.name].add(local)
                    elif top == "unittest" and a.name in unittest_skips:
                        names["unittest_skip"].add(local)
                    elif node.module == "hypothesis" and a.name in hypothesis_decorators:
                        names["hypothesis_deco"].add(local)
                    elif top == "sys" and a.name == "modules":
                        names["modules"].add(local)
        aliases = list(aliases_in(ast.walk(tree)).items())
        changed = True
        while changed:  # p = pytest, m = pytest.mark: an alias of a module or of the mark is one too
            changed = False
            for name, value in aliases:
                for key in ("pytest", "unittest", "sandbox_mod", "hypothesis", "sys", "os", "mark"):
                    is_alias = is_mark(value, names) if key == "mark" else (isinstance(value, ast.Name)
                                                                            and value.id in names[key])
                    if is_alias and name not in names[key]:
                        names[key].add(name)
                        changed = True
        return names

    def is_mark(expr: ast.AST, names: dict[str, set[str]]) -> bool:
        """``pytest.mark`` (any ``<name>.mark``), or a name bound to it."""
        return ((isinstance(expr, ast.Name) and expr.id in names["mark"])
                or (isinstance(expr, ast.Attribute) and expr.attr == "mark"))

    def mark_decorator(d: ast.expr, names: dict[str, set[str]]) -> bool:
        """``@pytest.mark.<name>`` or ``@pytest.mark.<name>(...)``, also through an alias of the mark."""
        target = d.func if isinstance(d, ast.Call) else d
        return isinstance(target, ast.Attribute) and is_mark(target.value, names)

    def check_decorator(d: ast.expr, names: dict[str, set[str]]) -> bool:
        """A decorator that a check may have: a pytest mark, a hypothesis test decorator, staticmethod or
        classmethod."""
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Attribute):
            return mark_decorator(d, names) or (target.attr in hypothesis_decorators and isinstance(target.value, ast.Name)
                                                and target.value.id in names["hypothesis"])
        return isinstance(target, ast.Name) and (target.id in names["hypothesis_deco"]
                                                 or (target is d and target.id in ("staticmethod", "classmethod")))

    def skip_finding(n: ast.AST, names: dict[str, set[str]]) -> tuple[str, str] | None:
        """The code and message of a node that names something that skips, xfails or stops a check, else ``None``."""
        stops = ("skips, xfails or stops checks (pytest.exit stops every check that follows), and a check that does "
                 "not run as listed is a verifier error")
        if isinstance(n, ast.Attribute) and n.attr in skip_marks and is_mark(n.value, names):
            return "skip_mark", f"{ast.unparse(n)}: a skip, skipif or xfail mark; a skipped check is a verifier error"
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
            if n.value.id in names["pytest"] and n.attr in pytest_stops:
                why = "; importorskip also imports a module in the grader" if n.attr == "importorskip" else ""
                return "skip_call", f"{ast.unparse(n)}: {stops}{why}"
            if n.value.id in names["unittest"] and n.attr in unittest_skips:
                return ("skip_call" if n.attr == "SkipTest" else "skip_mark"), f"{ast.unparse(n)}: {stops}"
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in names["stop"] | names["unittest_skip"]:
            return ("skip_mark" if n.id in names["unittest_skip"] and n.id != "SkipTest" else "skip_call"), \
                f"{n.id}: {stops}"
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and n.args:
            obj = n.args[0]
            if is_mark(obj, names) or (isinstance(obj, ast.Name) and obj.id in names["pytest"] | names["unittest"]):
                return "skip_call", (f"{ast.unparse(n)}: the linter cannot see which attribute it reads (a skip, for "
                                     "example)")
        return None

    def dynamic_finding(n: ast.AST, names: dict[str, set[str]], import_time: bool) -> str | None:
        """The message of a node that can bind or change names that the source does not show, else ``None``."""
        what = None
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and (
                n.func.id in namespace_calls or (import_time and n.func.id == "eval")):
            what = f"{n.func.id}()"
        elif isinstance(n, ast.Attribute) and (n.attr in namespace_attrs or (
                n.attr == "modules" and isinstance(n.value, ast.Name) and n.value.id in names["sys"])):
            what = ast.unparse(n)
        elif isinstance(n, ast.Name) and n.id in names["modules"] | {"__builtins__"}:
            what = n.id
        if what is None:
            return None
        return (f"{what}: it can bind or change names that the source does not show (a test that the check list does "
                "not name, for example)" + (", and it runs when the file is imported" if import_time else ""))

    def stop_finding(n: ast.AST, names: dict[str, set[str]]) -> str | None:
        """The message of a node that raises or exits when it runs as the file is imported, else ``None``."""
        if isinstance(n, ast.Raise):
            return "raise: an exception raised as the file is imported stops its collection (or skips it)"
        if isinstance(n, ast.Call) and n.func and (
                (isinstance(n.func, ast.Name) and n.func.id in exits)
                or (isinstance(n.func, ast.Attribute) and n.func.attr in exits and isinstance(n.func.value, ast.Name)
                    and n.func.value.id in names["sys"] | names["os"])):
            return f"{ast.unparse(n.func)}(): it stops the process as the file is imported"
        return None

    def fixture_name(fn: ast.AST, names: dict[str, set[str]]) -> str | None:
        """The name that a fixture is requested by (its ``name=``, else the function's), or ``None`` for a function that
        is no fixture."""
        if not isinstance(fn, funcs):
            return None
        for d in fn.decorator_list:
            target = d.func if isinstance(d, ast.Call) else d
            if (isinstance(target, ast.Attribute) and target.attr == "fixture") or (
                    isinstance(target, ast.Name) and target.id in names["fixture"]):
                for k in (d.keywords if isinstance(d, ast.Call) else []):
                    if k.arg == "name" and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
                        return k.value.value
                return fn.name
        return None

    def shadow(env: Env, ps: set[str], returning: set[str] = frozenset()) -> Env:  # type: ignore[assignment]
        """``env`` in a function of arguments ``ps``: an argument hides a name of the scope, and one that requests a
        fixture that returns something whose call runs the sandbox (``returning``) is such a name."""
        reach, mods, methods, owners = env
        return (reach - ps) | (ps & returning), mods - ps, methods, owners

    def reaches(expr: ast.AST, env: Env) -> bool:
        """Whether calling what ``expr`` evaluates to runs the sandbox: a name of reach, ``tc_sandbox.run_python``, a
        method of reach called through self, a lambda whose body calls one, or a partial (staticmethod, classmethod)
        of one."""
        reach, mods, methods, owners = env
        if isinstance(expr, ast.Name):
            return expr.id in reach
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
            return ((expr.value.id in mods and expr.attr in sandbox_names)
                    or (expr.value.id in owners and expr.attr in methods))
        if isinstance(expr, ast.Lambda):
            return runs_sandbox([expr.body], shadow(env, params(expr)))
        if isinstance(expr, ast.Call) and expr.args:
            f = expr.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            return name in wrappers and reaches(expr.args[0], env)
        return False

    def runs_sandbox(nodes: list[ast.AST], env: Env) -> bool:
        """Whether running ``nodes`` calls something whose call runs the sandbox, through the functions, lambdas and
        aliases that ``nodes`` define too. A name that is not called does not count."""
        inner = list(running(nodes))
        defs = {n.name: n for n in inner if isinstance(n, funcs)}
        aliases = aliases_in(inner)
        reach, mods, methods, owners = env
        local: Env = (set(reach) - set(defs) - set(aliases), mods, methods, owners)
        grow(local[0], defs, aliases, lambda fn: runs_sandbox(fn.body, shadow(local, params(fn))), local)
        return any(isinstance(n, ast.Call) and reaches(n.func, local) for n in inner)

    def grow(found: set[str], defs: dict[str, ast.AST], aliases: dict[str, ast.expr], calls, env: Env) -> None:
        """Add to ``found`` the names of ``defs`` whose body runs the sandbox (``calls``) and of ``aliases`` whose value
        reaches it in ``env``, until nothing is added (``found`` is one of ``env``'s sets)."""
        changed = True
        while changed:
            changed = False
            for name, fn in defs.items():
                if name not in found and calls(fn):
                    found.add(name)
                    changed = True
            for name, value in aliases.items():
                if name not in found and reaches(value, env):
                    found.add(name)
                    changed = True

    def scope(body: list[ast.stmt]) -> tuple[dict[str, ast.AST], dict[str, ast.expr]]:
        """The functions and the single-name aliases that a module or class body defines (in its blocks too)."""
        nodes = [n for n, _ in statements(body)]
        return {n.name: n for n in nodes if isinstance(n, funcs)}, aliases_in(nodes)

    def module_env(tree: ast.Module, names: dict[str, set[str]]) -> Env:
        """The module's names whose call runs the sandbox (its helpers and aliases too), and its sandbox modules."""
        defs, aliases = scope(tree.body)
        env: Env = (names["sandbox"] - set(defs) - set(aliases), names["sandbox_mod"], set(), set())
        grow(env[0], defs, aliases, lambda fn: runs_sandbox(fn.body, shadow(env, params(fn))), env)
        return env

    def class_env(cls: ast.ClassDef, classes: dict[str, ast.ClassDef], menv: Env, seen: frozenset[str] = frozenset()
                  ) -> Env:
        """The environment of the methods of ``cls``: its methods (and those of its base classes of the file) whose call
        runs the sandbox, called through self, cls or the class's name."""
        reach, mods, _, _ = menv
        methods: set[str] = set()
        for b in cls.bases:
            if isinstance(b, ast.Name) and b.id in classes and b.id not in seen | {cls.name}:
                methods |= class_env(classes[b.id], classes, menv, seen | {cls.name})[2]
        env: Env = (reach, mods, methods, {cls.name})
        defs, aliases = scope(cls.body)

        def calls(fn: ast.AST) -> bool:
            r, m, ms, owners = shadow(env, params(fn))
            return runs_sandbox(fn.body, (r, m, ms, owners | first_param(fn)))

        grow(methods, defs, aliases, calls, env)
        return env

    def fixture_reach(visible: dict[str, tuple[ast.AST, Env]]) -> tuple[set[str], set[str]]:
        """The fixtures of ``visible`` (name: function, environment) that run the sandbox when requested, and those that
        return (or yield) something whose call runs it; a fixture's arguments request the visible fixtures, but for its
        own name (which requests the fixture it overrides)."""
        calls: set[str] = set()
        returns: set[str] = set()
        changed = True
        while changed:
            changed = False
            for name, (fn, env) in visible.items():
                ps = params(fn) - {name}
                e = shadow(env, params(fn), ps & returns)
                if name not in calls and (ps & calls or runs_sandbox(fn.body, e)):
                    calls.add(name)
                    changed = True
                if name not in returns and any(isinstance(n, (ast.Return, ast.Yield)) and n.value is not None
                                               and reaches(n.value, e) for n in running(fn.body)):
                    returns.add(name)
                    changed = True
        return calls, returns

    def fixtures(body: list[ast.stmt], env: Env, names: dict[str, set[str]], method: bool = False
                 ) -> dict[str, tuple[ast.AST, Env]]:
        """The fixtures that a module or class body defines, with the environment their bodies run in."""
        out: dict[str, tuple[ast.AST, Env]] = {}
        for node, _ in statements(body):
            name = fixture_name(node, names)
            if name:
                out[name] = (node, (env[0], env[1], env[2], env[3] | (first_param(node) if method else set())))
        return out

    def check_reaches(fn: ast.AST, env: Env, calls: set[str], returns: set[str], method: bool) -> bool:
        """Whether running the check ``fn`` (its fixtures, then its body) calls the sandbox."""
        ps = params(fn) - (first_param(fn) if method else set())
        if ps & calls:
            return True
        reach, mods, methods, owners = shadow(env, params(fn), ps & returns)
        return runs_sandbox(fn.body, (reach, mods, methods, owners | (first_param(fn) if method else set())))

    def unsearched_dir(rel: tuple[str, ...]) -> str | None:
        """The directory among those of a file (relative to ``test_dir``) that pytest does not search, if any."""
        for i, part in enumerate(rel[:-1]):
            d = test_dir.joinpath(*rel[:i + 1])
            if (part in unsearched or part.startswith(".") or part.endswith(".egg") or (d / "pyvenv.cfg").is_file()
                    or (d / "conda-meta" / "history").is_file()):
                return "/".join(rel[:i + 1])
        return None

    def is_unittest_base(b: ast.expr) -> bool:
        return (isinstance(b, ast.Attribute) and b.attr.endswith("TestCase")) or (isinstance(b, ast.Name)
                                                                                 and b.id.endswith("TestCase"))

    def binds_tests(rel: str, body: list[ast.stmt], where: str, classes: bool) -> list[LintIssue]:
        """The test names that a module or class body binds other than by a def or class statement at its top level,
        and the tests (with ``classes``, the test classes too) that it defines inside its blocks."""
        out: list[LintIssue] = []
        for node, nested in statements(body):
            if nested and ((isinstance(node, funcs) and node.name.startswith("test"))
                           or (classes and isinstance(node, ast.ClassDef) and node.name.startswith("Test"))):
                out.append(LintIssue(rel, node.lineno, "hidden_check", f"{node.name}: a test defined inside a block of "
                                     f"{where}; the check list names only the tests defined at its top level, and "
                                     "pytest collects this one when the block runs"))
            for name in bound(node):
                if is_test(name):
                    out.append(LintIssue(rel, node.lineno, "test_binding", f"{name}: a test name bound in {where} by a "
                                         "statement that is not a def or class statement; pytest collects what the name "
                                         "holds when the import ends, which the check list does not name"))
        return out

    def members(cls: ast.ClassDef) -> list[str]:
        """The names that a class body defines or binds."""
        return [name for node, _ in statements(cls.body)
                for name in ([node.name] if isinstance(node, (*funcs, ast.ClassDef)) else bound(node))]

    def defines_tests(cls: ast.ClassDef, classes: dict[str, ast.ClassDef], seen: frozenset[str] = frozenset()) -> bool:
        """Whether ``cls`` defines or binds tests, itself or through a base class of its module."""
        if any(is_test(name) for name in members(cls)):
            return True
        return any(isinstance(b, ast.Name) and b.id in classes and b.id not in seen
                   and defines_tests(classes[b.id], classes, seen | {cls.name}) for b in cls.bases)

    def ancestry(cls: ast.ClassDef, classes: dict[str, ast.ClassDef], seen: frozenset[str] = frozenset()
                 ) -> tuple[list[str], list[str]]:
        """The base classes of ``cls``, and of its base classes of the module, that are not classes of the module
        (``object`` and unittest's aside), and the classes among them that define an ``__init__`` or ``__new__``."""
        outside: list[str] = []
        constructors = [cls.name] if {"__init__", "__new__"} & set(members(cls)) else []
        for b in cls.bases:
            if isinstance(b, ast.Name) and b.id in classes and b.id not in seen | {cls.name}:
                more, built = ancestry(classes[b.id], classes, seen | {cls.name})
                outside += more
                constructors += built
            elif not (isinstance(b, ast.Name) and b.id == "object") and not is_unittest_base(b):
                outside.append(ast.unparse(b))
        return outside, constructors

    issues: list[LintIssue] = []
    parsed: dict[Path, tuple[str, ast.Module]] = {}
    for f in sorted(test_dir.rglob("*")):
        parts = f.relative_to(test_dir).parts
        rel = "/".join(parts)
        if f.is_symlink():
            issues.append(LintIssue(rel, 0, "symlink", "a symbolic link: the linter does not follow it, and pytest may"))
            continue
        if len(parts) == 1 and f.name in config_files:
            issues.append(LintIssue(rel, 0, "pytest_config", f"pytest reads settings from {f.name} in the directory it "
                                    "runs on (python_functions, for example), which can change what it collects and "
                                    "how it runs it"))
        if f.suffix != ".py" or not f.is_file():
            continue
        hidden = unsearched_dir(parts)
        if hidden:
            issues.append(LintIssue(rel, 0, "unsearched_dir", f"in {hidden}/, a directory that pytest does not search: "
                                    "its tests would not run"))
            continue
        try:
            src = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            issues.append(LintIssue(rel, 0, "syntax", "not UTF-8 text"))
            continue
        try:
            parsed[f] = (rel, ast.parse(src.removeprefix("\ufeff"), filename=rel))
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            issues.append(LintIssue(rel, getattr(exc, "lineno", None) or 0, "syntax", str(exc) or type(exc).__name__))
    names_of = {f: file_names(tree) for f, (_, tree) in parsed.items()}
    envs = {f: module_env(tree, names_of[f]) for f, (_, tree) in parsed.items()}
    # The fixtures of each conftest.py, which serve the tests of its directory and of the directories below it.
    conftests = {f.parent: fixtures(tree.body, envs[f], names_of[f]) for f, (_, tree) in parsed.items()
                 if f.name == "conftest.py"}
    for f, (rel, tree) in parsed.items():
        names = names_of[f]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                        issues.append(LintIssue(rel, node.lineno, "forbidden_import", f"import {a.name}"))
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").split(".")[0]
                if node.level or mod not in ALLOWED_IMPORTS:
                    issues.append(LintIssue(rel, node.lineno, "forbidden_import", f"from {node.module} import ..."))
            elif isinstance(node, ast.Name) and node.id == "pytest_plugins" and not isinstance(node.ctx, ast.Load):
                issues.append(LintIssue(rel, node.lineno, "forbidden_import", "pytest_plugins loads modules into the "
                                        "grader process"))
        # Writes to forbidden locations: open(<forbidden>, 'w'/'a'/'x') and similar.
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open" and node.args:
                first = node.args[0]
                mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
                if isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value.startswith(FORBIDDEN_PATH_PREFIXES):
                    if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and set(mode.value) & set("wax+"):
                        issues.append(LintIssue(rel, node.lineno, "forbidden_write", f"write to {first.value}"))
        # Skips: a skipped (or xfail) check is reported as skipped, which the grader counts as a verifier error. A
        # decorator is reported at the line of its function or class, a pytestmark at its assignment, anything else
        # where the file names it.
        handled: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (*funcs, ast.ClassDef)):
                for d in node.decorator_list:
                    found = [x for x in (skip_finding(n, names) for n in ast.walk(d)) if x]
                    if found:
                        issues.append(LintIssue(rel, node.lineno, found[0][0], f"{node.name}: decorated with {found[0][1]}"))
                    handled |= {id(n) for n in ast.walk(d)}
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None and any(
                    isinstance(t, ast.Name) and t.id == "pytestmark"
                    for t in (node.targets if isinstance(node, ast.Assign) else [node.target])):
                if any(skip_finding(n, names) for n in ast.walk(node.value)):
                    issues.append(LintIssue(rel, node.lineno, "skip_mark", "pytestmark skips or xfails every check of "
                                            "its module or class"))
                handled |= {id(n) for n in ast.walk(node.value)}
        for node in ast.walk(tree):
            found_one = None if id(node) in handled else skip_finding(node, names)
            if found_one:
                issues.append(LintIssue(rel, node.lineno, *found_one))
        # What binds names that the source does not show, raises or exits as the file is imported, or changes what
        # pytest collects or how it runs.
        at_import = {id(n) for n in running(tree.body)}
        for node in ast.walk(tree):
            message = dynamic_finding(node, names, id(node) in at_import)
            if message:
                issues.append(LintIssue(rel, node.lineno, "dynamic_binding", message))
            message = stop_finding(node, names) if id(node) in at_import else None
            if message:
                issues.append(LintIssue(rel, node.lineno, "import_time", message))
            defined = [node.name] if isinstance(node, (*funcs, ast.ClassDef)) else []
            defined += [node.id] if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load) else []
            defined += [a.asname or a.name for a in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
            for name in defined:
                if name.startswith("pytest_") and name != "pytest_plugins":
                    issues.append(LintIssue(rel, node.lineno, "pytest_hook", f"{name}: a pytest hook, which can change "
                                            "what pytest collects and how it runs the checks"))
            used = {*defined, *([node.id] if isinstance(node, ast.Name) else []),
                    *([node.attr] if isinstance(node, ast.Attribute) else [])}
            for name in sorted(used & collection):
                issues.append(LintIssue(rel, node.lineno, "collection", f"{name}: it changes what pytest collects"))
        if not f.name.startswith("test_"):
            continue
        for node in ast.walk(tree):
            for name in node.names if isinstance(node, ast.Global) else []:
                if is_test(name):
                    issues.append(LintIssue(rel, node.lineno, "test_binding", f"global {name}: a function that binds a "
                                            "test name of the module, whose value pytest collects"))
        classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        menv = envs[f]
        visible: dict[str, tuple[ast.AST, Env]] = {}
        for d in reversed(f.parents):
            if d == test_dir or test_dir in d.parents:
                visible.update(conftests.get(d, {}))
        visible.update(fixtures(tree.body, menv, names))
        issues += binds_tests(rel, tree.body, "the module", classes=True)
        mcalls, mreturns = fixture_reach(visible)
        scopes: list[tuple[list[ast.stmt], Env, set[str], set[str], str, bool]] = [
            (tree.body, menv, mcalls, mreturns, "", False)]
        class_names: set[str] = set()
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            if any(is_unittest_base(b) for b in node.bases):
                issues.append(LintIssue(rel, node.lineno, "unittest_class", f"{node.name}: a unittest.TestCase class is "
                                        "collected whatever its name; write top-level test_* functions or a plain Test* "
                                        "class"))
            if not node.name.startswith("Test"):
                continue  # pytest does not collect it (a unittest.TestCase class is reported above)
            if node.name in class_names:
                issues.append(LintIssue(rel, node.lineno, "duplicate_check", f"{node.name}: a test class defined twice; "
                                        "pytest runs only the last definition"))
            class_names.add(node.name)
            outside, constructors = ancestry(node, classes)
            if constructors:
                issues.append(LintIssue(rel, node.lineno, "uncollected_class", f"{node.name}: pytest does not collect "
                                        "a test class with an __init__ or __new__ (here that of "
                                        f"{', '.join(dict.fromkeys(constructors))}), so its checks would be missing"))
            others = [d for d in node.decorator_list if not mark_decorator(d, names)]
            if others:
                issues.append(LintIssue(rel, node.lineno, "uncollected_class", f"{node.name}: decorated with "
                                        f"{ast.unparse(others[0])}, which is not a pytest mark; pytest may not collect "
                                        "what it returns as the class the check list names"))
            if outside or node.keywords:
                what = f"base class {outside[0]}" if outside else f"class keyword {ast.unparse(node.keywords[0])}"
                issues.append(LintIssue(rel, node.lineno, "class_base", f"{node.name}: {what}; the linter cannot see "
                                        "the methods, __init__ or metaclass that it brings, so it cannot tell what "
                                        "pytest collects from the class (give it no base class, or one of its file)"))
            if any(isinstance(b, ast.Name) and b.id in classes and defines_tests(classes[b.id], classes)
                   for b in node.bases):
                issues.append(LintIssue(rel, node.lineno, "inherited_checks", f"{node.name}: pytest also collects the "
                                        "test methods it inherits, which the check list does not name"))
            for sub, _ in statements(node.body):
                if isinstance(sub, ast.ClassDef) and sub.name.startswith("Test"):
                    issues.append(LintIssue(rel, sub.lineno, "nested_class", f"{node.name}.{sub.name}: pytest collects "
                                            "the checks of a nested test class, which the check list does not name"))
            issues += binds_tests(rel, node.body, f"class {node.name}", classes=False)  # its classes are nested above
            cenv = class_env(node, classes, menv)
            ccalls, creturns = fixture_reach({**visible, **fixtures(node.body, cenv, names, method=True)})
            scopes.append((node.body, cenv, ccalls, creturns, f"{node.name}.", True))
        for body, env, calls, returns, prefix, method in scopes:
            seen_names: set[str] = set()
            for fn in body:
                if not (isinstance(fn, funcs) and fn.name.startswith("test")):
                    continue
                if fn.name in seen_names:
                    issues.append(LintIssue(rel, fn.lineno, "duplicate_check", f"{prefix}{fn.name}: defined twice; "
                                            "pytest runs only the last definition"))
                seen_names.add(fn.name)
                if isinstance(fn, ast.AsyncFunctionDef):
                    issues.append(LintIssue(rel, fn.lineno, "async_check", f"{fn.name}: an async check does not run "
                                            "(the grader's pytest has no async plugin and skips it)"))
                if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in running(fn.body)):
                    issues.append(LintIssue(rel, fn.lineno, "yield_check", f"{fn.name}: a check that yields is a "
                                            "generator, which pytest does not run as a test"))
                if any(_is_parametrize(d) for d in fn.decorator_list):
                    issues.append(LintIssue(rel, fn.lineno, "parametrized", f"{fn.name}: parametrised checks are not allowed"))
                others = [d for d in fn.decorator_list if not check_decorator(d, names)]
                if others:
                    issues.append(LintIssue(rel, fn.lineno, "check_decorator", f"{fn.name}: decorated with "
                                            f"{ast.unparse(others[0])}; a check's decorators may be pytest marks, "
                                            "hypothesis test decorators, staticmethod or classmethod (pytest may not "
                                            "collect what another decorator returns as the check that the list names)"))
                if not check_reaches(fn, env, calls, returns, method):
                    issues.append(LintIssue(rel, fn.lineno, "no_sandbox_call", f"{fn.name}: does not exercise candidate "
                                            "code (it calls no run_python or run_cmd, directly, through a helper of its "
                                            "file or through a fixture; a name that it refers to, assigns or takes as an "
                                            "argument without calling it does not count)"))
                asserts = [n for n in ast.walk(fn) if isinstance(n, ast.Assert)]
                if not asserts:
                    issues.append(LintIssue(rel, fn.lineno, "no_assert", f"{fn.name}: has no assertions"))
                elif all(_only_ok_check(a.test) for a in asserts):
                    issues.append(LintIssue(rel, fn.lineno, "ok_only", f"{fn.name}: only asserts r.ok (no value check)"))
    return sorted(issues, key=lambda i: (i.file, i.line, i.code))


def _only_ok_check(expr: ast.expr) -> bool:
    """True if an assert expression only inspects ``<x>.ok``."""
    if isinstance(expr, ast.Attribute) and expr.attr == "ok":
        return True
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return _only_ok_check(expr.operand)
    return False


# --------------------------------------------------------------------------- generation records

# What a generation record of a new run keeps in ``budget``: the run's times, its costs and
# where its private record is kept (protocol v0.7 §15.4, §15.6; decision log D42).
GENERATION_RUN_KEYS = ("started_at", "ended_at", "wall_s", "turns", "tokens", "tool_calls", "run_record")
# CONFIG_LABEL (from schemas): config-A to config-Z, one capital letter, so the label itself cannot spell a model name.
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_SESSION_LOCAL = ("/tmp/claude-", "/.claude/")


def holds_session_reference(text: str) -> bool:
    """True if ``text`` holds a session id (a UUID) or a session-local path (``/tmp/claude-``, ``/.claude/``)."""
    return bool(_SESSION_ID.search(text)) or any(m in text for m in _SESSION_LOCAL)


def generation_record(*, run_id: str | None, config: str | None, prompt_sha256: str | None, started_at: str | None,
                      ended_at: str | None, wall_s: float | None, tool_calls: int | None, run_record: str | None,
                      turns: int | None = None, tokens: int | None = None, notes: str = "") -> GenerationRecord:
    """The generation record of one agent run; ``ValueError`` unless it is complete (:func:`generation_record_problems`).

    ``config`` must be a configuration label, ``config-A`` to ``config-Z``; it is stored as the
    record's ``generator``. ``run_record`` points to the private run record, which is where the
    model behind a configuration is written down. The times and costs of the run go into
    ``budget`` (``GENERATION_RUN_KEYS``); ``created_at`` is the end. Only the label's form is
    checked for model identifiers: the run id, the notes and the run-record pointer are checked
    for session ids and session-local paths, not for model names, so the caller must keep model
    identifiers out of them.
    """
    budget = {"started_at": started_at, "ended_at": ended_at, "wall_s": wall_s, "turns": turns, "tokens": tokens,
              "tool_calls": tool_calls, "run_record": run_record}
    rec = GenerationRecord(generator=config or "", run_id=run_id or "", prompt_sha256=prompt_sha256 or "",
                           created_at=ended_at or "", budget={k: v for k, v in budget.items() if v is not None}, notes=notes)
    problems = generation_record_problems(rec)
    if problems:
        raise ValueError("incomplete generation record: " + "; ".join(problems))
    return rec


def _time(value) -> datetime | None:
    try:
        t = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return t if t is not None and t.tzinfo is not None else None


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def generation_record_problems(rec: GenerationRecord | None) -> list[str]:
    """What keeps ``rec`` from being a complete generation record of a new run (empty if it is complete).

    A complete record holds a run id; a configuration label of the form ``config-A`` to
    ``config-Z`` (one capital letter); the prompt's sha256; start and end times (ISO 8601 with a
    time zone, the end not before the start, ``created_at`` a time too); turns or tokens; tool
    calls; the wall time (positive, and not longer than the time from start to end); and a
    pointer to the private run record. ``budget`` holds nothing else, and no field holds a
    session id or a session-local path. Nothing else is checked: the run id, the notes and the
    run-record pointer are not searched for model identifiers. The pilot's records (run id
    "unrecorded", no hash, empty budget) are not complete; they are kept as recorded.
    """
    if rec is None:
        return ["no generation record"]
    out = []
    b = rec.budget
    if not rec.run_id.strip() or rec.run_id == "unrecorded" or any(c.isspace() for c in rec.run_id):
        out.append("run id missing (or 'unrecorded', or with whitespace)")
    if not CONFIG_LABEL.fullmatch(rec.generator):
        out.append(f"configuration label must be config-A to config-Z, one capital letter (got {rec.generator!r})")
    if not _SHA256.fullmatch(rec.prompt_sha256):
        out.append("prompt sha256 missing or not 64 lowercase hex digits")
    start, end = _time(b.get("started_at")), _time(b.get("ended_at"))
    if start is None or end is None:
        out.append("start and end times must be ISO 8601 times with a time zone")
    elif end < start:
        out.append("the end time is before the start time")
    if _time(rec.created_at) is None:
        out.append("created_at must be an ISO 8601 time with a time zone")
    present = [k for k in ("turns", "tokens") if k in b]
    if not present:
        out.append("turns or tokens missing")
    out += [f"{k} must be a non-negative integer" for k in present if not _count(b[k])]
    if not _count(b.get("tool_calls")):
        out.append("tool calls missing or not a non-negative integer")
    wall = b.get("wall_s")
    if not isinstance(wall, (int, float)) or isinstance(wall, bool) or wall <= 0:
        out.append("wall time missing or not positive")
    elif start is not None and end is not None and end >= start and wall > (end - start).total_seconds() + 1:
        out.append("the wall time is longer than the time from start to end")
    if not isinstance(b.get("run_record"), str) or not b["run_record"].strip():
        out.append("pointer to the private run record missing")
    extra = sorted(set(b) - set(GENERATION_RUN_KEYS))
    if extra:
        out.append(f"budget holds unknown keys {extra}")
    texts = [rec.run_id, rec.generator, rec.notes, *(str(v) for v in b.values())]
    if any(holds_session_reference(t) for t in texts):
        out.append("a field holds a session id or a session-local path")
    return out


def build_spec(
    *,
    verifier_id: str,
    task_id: str,
    condition: VerifierCondition,
    test_dir: Path,
    task_dir: Path,
    isolation: Isolation = Isolation.process_separated,
    contract_id: str | None = None,
    requirement_map: dict[str, list[str]] | None = None,
    generation: GenerationRecord | None = None,
    check_ids: list[str] | None = None,
    require_generation: bool = False,
) -> VerifierSpec:
    """A spec for the tests in ``test_dir``. With ``require_generation`` an incomplete generation record is refused
    (``ValueError``, :func:`generation_record_problems`); ``build-verifier`` requires one for every generated verifier."""
    if require_generation:
        problems = generation_record_problems(generation)
        if problems:
            raise ValueError(f"{verifier_id}: no complete generation record: " + "; ".join(problems))
    ids = check_ids if check_ids is not None else discover_checks(test_dir)
    requirement_map = requirement_map or {}
    return VerifierSpec(
        verifier_id=verifier_id,
        task_id=task_id,
        condition=condition,
        contract_id=contract_id,
        isolation=isolation,
        test_dir=test_dir.relative_to(task_dir).as_posix(),
        checks=[CheckSpec(check_id=c, requirement_ids=requirement_map.get(c, [])) for c in ids],
        content_sha256=hash_test_dir(test_dir),
        generation=generation,
    )


def checks_sha256(spec: VerifierSpec) -> str:
    """Hash of the scored check list: sorted check ids with their requirement ids."""
    items = sorted((c.check_id, sorted(c.requirement_ids)) for c in spec.checks)
    return hashlib.sha256(json.dumps(items, separators=(",", ":")).encode("utf-8")).hexdigest()


def freeze(spec: VerifierSpec, task_dir: Path) -> VerifierSpec:
    """Mark a verifier frozen; its content hash must match the files on disk.

    Freezing also records the hash of the scored check list and the time of freezing.
    An already frozen spec is refused: changing a frozen verifier requires a new version.
    """
    if spec.frozen:
        raise ValueError(f"{spec.verifier_id}: already frozen (at {spec.frozen_at or 'an unrecorded time'}); "
                         "build a new version instead of re-freezing")
    actual = hash_test_dir(task_dir / spec.test_dir)
    if actual != spec.content_sha256:
        raise ValueError(f"{spec.verifier_id}: test files changed since the spec was built")
    from datetime import datetime, timezone

    return spec.model_copy(update={"frozen": True, "checks_sha256": checks_sha256(spec),
                                   "frozen_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})


def check_frozen(spec: VerifierSpec, task_dir: Path) -> None:
    if not spec.frozen:
        return
    if hash_test_dir(task_dir / spec.test_dir) != spec.content_sha256:
        raise ValueError(f"{spec.verifier_id}: frozen verifier was modified; bump the version and rerun")
    if spec.checks_sha256 is None:
        raise ValueError(f"{spec.verifier_id}: frozen spec records no hash of its scored check list")
    if checks_sha256(spec) != spec.checks_sha256:
        raise ValueError(f"{spec.verifier_id}: scored check list changed after freezing; bump the version and rerun")


def requirement_map_from_tests(test_dir: Path) -> dict[str, list[str]]:
    """Read ``CHECK_REQUIREMENTS = {"test_name": ["R1", ...]}`` from each test file.

    Keys may be bare test names or ``Class::test`` names; they are qualified with the
    file path to form check ids.
    """
    out: dict[str, list[str]] = {}
    for f in sorted(p for p in test_dir.rglob("test_*.py") if p.is_file()):  # the files that discover_checks reads
        rel = f.relative_to(test_dir).as_posix()
        tree = ast.parse(f.read_text(encoding="utf-8").removeprefix("\ufeff"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "CHECK_REQUIREMENTS" for t in node.targets):
                try:
                    val = ast.literal_eval(node.value)
                except ValueError:
                    continue
                for k, v in dict(val).items():
                    out[f"{rel}::{k}"] = [str(x) for x in v]
    return out
