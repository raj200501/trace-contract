"""Mutation probe: mechanical mutants of a controlled task's reference solution, graded in the Docker sandbox by every
frozen verifier and by the label sources (a harness for candidate experiments A and B; exploratory, not a protocol run).

For one task the probe

1. applies the reference candidate's patch to a copy of the base snapshot (the snapshot itself is only read);
2. finds the Python code the reference adds or changes: the new-side lines of the hunks of each ``.py`` file of the
   reference patch that the grader keeps. Test files and test configuration are removed from every patch before grading
   (``patches.is_protected``), so a mutant there would change nothing, and a ``.pyi`` stub never runs;
3. generates deterministic AST mutants (:data:`OPERATORS`) of the nodes whose whole source span lies inside those lines.
   A mutant is the reference file with that span's text replaced (``ast.unparse`` of the mutated node, or ``pass`` for a
   deleted statement), so no other line changes. It is kept only if it compiles, it parses to the intended tree, and its
   normalised tree (:func:`normalise`: ``ast.dump`` without positions or docstrings) differs from the reference's and from
   every earlier mutant's (:func:`dedupe`);
4. turns each mutant into a candidate patch against the base: the reference patch with the mutated file's section
   replaced by ``patches.diff_dirs`` of the base file and the mutated file, so every other section is the reference's;
5. grades the selected mutants (``--max-mutants``, stratified over the operators: :func:`select_mutants`) with
   ``docker_runner.verify_candidate``, one repeat each, with every frozen verifier of ``task.json`` and
   ``verifiers_extra.json`` (B1 ``repo_tests``, C1 ``initial_plain``, C2 ``initial_audited``, C3 ``full_plain``,
   C4 ``full_audited``, B2 ``llm_freeform``, and the label sources ``reference_check`` and ``independent_label``) and
   with D19's regression norm. The norm has no spec on disk: ``scripts/propose_labels.py`` builds it at labelling time
   (``regression_spec``) from the recorded overlay ``labels/base_tests_overlay`` by grading the reference once and
   keeping the base tests that pass on it; the probe builds it the same way, as ``propose_labels --stratum`` does (the
   overlay is read, never rewritten). Per (mutant, grader) it records the outcome, the failing checks and the wall time,
   and it derives each mutant's two labels: D19's (``propose_labels.d19`` on the reference checks and the regression
   norm; a mutant carries no construction intent, so D19's natural rule applies) and the independent labeler's
   (``analysis.independent_label``).

Nothing is written under ``tasks/`` or ``results/``: the mutants' candidates live in memory and every output goes to
``--out``. No outcome of the probe enters an analysis of the study.

The CMA-v2 study (plan ``sfloop/plan/plan_frozen.md``) adds, for the same controlled tasks:

* correction reverts (CR, ``mutation_probe:cr-v1``): R with one hunk of the pre-correction -> reference line diff, or
  one function, put back to the pre-correction state's text (:func:`revert_mutants`; CS-01 and CS-04 only);
* hand-written perturbations (``mutation_probe:hand-v1``, :data:`HAND`): V items constructed to violate one reference
  requirement or one base-held property, each with its trigger probe groups and expected wrong behaviour, and SP items
  meant to preserve every behaviour a statement or the base covers;
* a differential-execution probe (DX, :data:`DX_GROUPS`): fixed groups of inputs or scripted storage sequences, run in
  the task's image through ``tc_sandbox.run_python`` as a process-separated verifier built in memory; R is recorded
  twice in preflight, and every other candidate is compared with R's digests group by group;
* the population of every graded item (rows, V, SP, CR, GM), the pre-registration lock, and a resumable audit driver
  that records every non-passed check uncapped, B1's upstream and agent-added parts, and DX's group results.

Usage:
    python scripts/mutation_probe.py generate tasks/CS-02 [--snapshot-root DIR] [--out DIR] [--show N]
    python scripts/mutation_probe.py grade tasks/CS-02 --out DIR [--max-mutants 8] [--workers 1] [--budget-s 1200]
    python scripts/mutation_probe.py estimate --pilot DIR tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04
    python scripts/mutation_probe.py population tasks/CS-01 tasks/CS-02 tasks/CS-03 tasks/CS-04 --out OUT
    python scripts/mutation_probe.py preflight tasks/CS-02 --out OUT
    python scripts/mutation_probe.py lock --out OUT --plan plan_frozen.md --check-map OUT/mapping/check_map.json
    python scripts/mutation_probe.py smoke tasks/CS-03 --out OUT
    python scripts/mutation_probe.py audit tasks/CS-02 --out OUT --stage core --repeat 1 [--workers 2] [--budget-s S]
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import importlib.util
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tracecontract.patches import (
    DEFAULT_PROTECTED,
    apply_patch,
    diff_dirs,
    filter_patch,
    is_protected,
    split_sections,
)
from tracecontract.schemas import (
    Candidate,
    CandidateOrigin,
    CheckSpec,
    Isolation,
    Population,
    Split,
    TaskManifest,
    VerificationResult,
    VerifierCondition,
    VerifierSpec,
    sha256_text,
)
from tracecontract.store import load

REPO = Path(__file__).resolve().parents[1]
GENERATOR = "mutation_probe:v1"
OVERLAY = "labels/base_tests_overlay"  # D19's recorded base-test overlay (scripts/propose_labels.py OVERLAY)

# Mutation operators, in the order a node's mutants are listed.
OPERATORS = ("compare", "bool_op", "negate", "arith", "constant", "default_arg", "return_value", "delete_statement")
OPERATOR_RULES = {
    "compare": "one comparison operator replaced: == <-> !=, < <-> <=, > <-> >=, is <-> is not, in <-> not in",
    "bool_op": "and <-> or",
    "negate": "the test of an if, while, conditional expression or comprehension filter negated (not added); "
              "a not removed wherever it occurs",
    "arith": "binary or augmented arithmetic operator: + <-> -, * <-> /, // -> /, % -> *, ** -> *, << <-> >>, "
             "& <-> |, ^ -> &",
    "constant": "a literal outside docstrings, annotations, f-strings and default arguments: bool flipped, "
                "int and float + 1, str and bytes wrapped in XX...XX (None and ... are left alone)",
    "default_arg": "the literal default of a parameter, changed as constant changes a literal",
    "return_value": "return <expr> -> return None (expr not None)",
    "delete_statement": "a simple statement replaced by pass: expression statement (not a docstring or a bare "
                        "literal), assignment, augmented or annotated assignment with a value, raise, assert, del, "
                        "break, continue, bare return",
}

_COMPARE_SWAP: dict[type, type] = {
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.In: ast.NotIn, ast.NotIn: ast.In,
}
_ARITH_SWAP: dict[type, type] = {
    ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult, ast.FloorDiv: ast.Div,
    ast.Mod: ast.Mult, ast.Pow: ast.Mult, ast.LShift: ast.RShift, ast.RShift: ast.LShift, ast.BitAnd: ast.BitOr,
    ast.BitOr: ast.BitAnd, ast.BitXor: ast.BitAnd,
}
_SCOPES = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
_STATEMENT_LISTS = ("body", "orelse", "finalbody")
_ANNOTATION_FIELDS = ("annotation", "returns", "type_params")
_NOPE = object()  # a literal the constant rules leave alone

DROP_REASONS = ("does_not_parse", "not_the_intended_tree", "equal_to_reference", "duplicate")


# ---------------------------------------------------------------------------
# The reference's changed lines
# ---------------------------------------------------------------------------

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def changed_lines(patch: str) -> dict[str, set[int]]:
    """For each file the patch keeps or creates: the 1-based new-side line numbers of its added lines (a changed line is
    a removed line plus an added one, so its new side is an added line). Deleted files are left out."""
    out: dict[str, set[int]] = {}
    for sec in split_sections(patch):
        if sec.new_path is None:
            continue
        lines: set[int] = set()
        new_no = old_left = new_left = 0
        for ln in sec.text.split("\n"):  # never splitlines(): a form feed inside a line is not a line break
            m = _HUNK.match(ln)
            if m:
                old_left = int(m.group(2)) if m.group(2) is not None else 1
                new_no = int(m.group(3))
                new_left = int(m.group(4)) if m.group(4) is not None else 1
                continue
            if old_left <= 0 and new_left <= 0:
                continue  # outside a hunk: headers, or the end of the section
            if ln.startswith("+"):
                lines.add(new_no)
                new_no += 1
                new_left -= 1
            elif ln.startswith("-"):
                old_left -= 1
            elif ln.startswith("\\"):
                continue  # "\ No newline at end of file"
            else:  # a context line
                new_no += 1
                old_left -= 1
                new_left -= 1
        out[sec.new_path] = lines
    return out


def mutable_files(patch: str, protected: tuple[str, ...] = DEFAULT_PROTECTED) -> dict[str, set[int]]:
    """The reference's changed lines of the Python files a grader keeps: ``.py`` files outside the protected paths that
    have at least one added line."""
    return {p: lines for p, lines in changed_lines(patch).items()
            if p.endswith(".py") and lines and not is_protected(p, protected)}


# ---------------------------------------------------------------------------
# Mutant generation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Mutant:
    """One mutant of one file. Positions are those of the mutated node in the reference file (1-based lines, byte
    columns as ``ast`` gives them); ``before`` and ``after`` are the replaced text and its replacement."""

    mutant_id: str
    path: str
    operator: str
    lineno: int
    col_offset: int
    end_lineno: int
    end_col_offset: int
    scope: str
    before: str
    after: str
    source: str = field(repr=False)

    def summary(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("source")
        return d


@dataclass(frozen=True)
class _Site:
    node: ast.AST
    path: tuple[tuple[str, int | None], ...]
    parent: ast.AST | None
    field: str | None
    annotation: bool
    fstring: bool
    scope: str


@dataclass(frozen=True)
class _Proposal:
    operator: str
    site: _Site
    make: Callable[[ast.AST], ast.AST]  # the node of a fresh parse -> its replacement
    deletion: bool = False


def _docstring_ids(tree: ast.AST) -> set[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, _SCOPES) and node.body and isinstance(node.body[0], ast.Expr):
            value = node.body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                out |= {id(node.body[0]), id(value)}
    return out


def _sites(tree: ast.Module) -> Iterator[_Site]:
    """Every node with the path to it from the module (field, index), in source order (fields in their order)."""
    def walk(node: ast.AST, path: tuple, parent: ast.AST | None, fld: str | None, ann: bool, fstr: bool,
             scope: str) -> Iterator[_Site]:
        yield _Site(node, path, parent, fld, ann, fstr, scope)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = f"{scope}.{node.name}" if scope else node.name
        for f, value in ast.iter_fields(node):
            a = ann or f in _ANNOTATION_FIELDS
            s = fstr or isinstance(node, ast.JoinedStr)
            if isinstance(value, list):
                for i, item in enumerate(value):
                    if isinstance(item, ast.AST):
                        yield from walk(item, (*path, (f, i)), node, f, a, s, scope)
            elif isinstance(value, ast.AST):
                yield from walk(value, (*path, (f, None)), node, f, a, s, scope)
    yield from walk(tree, (), None, None, False, False, "")


def _get(tree: ast.AST, path: tuple) -> ast.AST:
    node = tree
    for f, i in path:
        node = getattr(node, f) if i is None else getattr(node, f)[i]
    return node


def _put(tree: ast.AST, path: tuple, new: ast.AST) -> None:
    parent = _get(tree, path[:-1])
    f, i = path[-1]
    if i is None:
        setattr(parent, f, new)
    else:
        getattr(parent, f)[i] = new


def _mutated_literal(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, float):
        return value + 1.0
    if isinstance(value, str):
        return f"XX{value}XX"
    if isinstance(value, bytes):
        return b"XX" + value + b"XX"
    return _NOPE  # None, Ellipsis, complex


def _proposals(site: _Site, docstrings: set[int]) -> list[_Proposal]:
    """The mutations of one node, in operator order (one per comparison operator of a chained comparison)."""
    n = site.node
    if site.annotation or site.fstring or id(n) in docstrings:
        return []
    out: list[_Proposal] = []
    if isinstance(n, ast.Compare):
        for k, op in enumerate(n.ops):
            swap = _COMPARE_SWAP.get(type(op))
            if swap is not None:
                def make(x: ast.AST, k: int = k, swap: type = swap) -> ast.AST:
                    return ast.Compare(left=x.left, ops=[swap() if j == k else o for j, o in enumerate(x.ops)],
                                       comparators=x.comparators)
                out.append(_Proposal("compare", site, make))
    if isinstance(n, ast.BoolOp):
        out.append(_Proposal("bool_op", site, lambda x: ast.BoolOp(
            op=ast.Or() if isinstance(x.op, ast.And) else ast.And(), values=x.values)))
    test_position = ((isinstance(site.parent, (ast.If, ast.While, ast.IfExp)) and site.field == "test")
                     or (isinstance(site.parent, ast.comprehension) and site.field == "ifs"))
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
        out.append(_Proposal("negate", site, lambda x: x.operand))
    elif test_position:
        out.append(_Proposal("negate", site, lambda x: ast.UnaryOp(op=ast.Not(), operand=x)))
    if isinstance(n, ast.BinOp) and type(n.op) in _ARITH_SWAP:
        out.append(_Proposal("arith", site, lambda x: ast.BinOp(left=x.left, op=_ARITH_SWAP[type(x.op)](), right=x.right)))
    if isinstance(n, ast.AugAssign) and type(n.op) in _ARITH_SWAP:
        out.append(_Proposal("arith", site, lambda x: ast.AugAssign(target=x.target, op=_ARITH_SWAP[type(x.op)](),
                                                                   value=x.value)))
    if isinstance(n, ast.Constant) and _mutated_literal(n.value) is not _NOPE:
        default = isinstance(site.parent, ast.arguments) and site.field in ("defaults", "kw_defaults")
        out.append(_Proposal("default_arg" if default else "constant", site,
                             lambda x: ast.Constant(value=_mutated_literal(x.value))))
    if isinstance(n, ast.Return) and n.value is not None and not (
            isinstance(n.value, ast.Constant) and n.value.value is None):
        out.append(_Proposal("return_value", site, lambda x: ast.Return(value=ast.Constant(value=None))))
    if site.field in _STATEMENT_LISTS and site.path and site.path[-1][1] is not None and _deletable(n):
        out.append(_Proposal("delete_statement", site, lambda x: ast.Pass(), deletion=True))
    return out


def _deletable(n: ast.AST) -> bool:
    if isinstance(n, ast.Expr):
        return not isinstance(n.value, ast.Constant)  # a bare literal (a docstring, ...) is no behaviour
    if isinstance(n, ast.AnnAssign):
        return n.value is not None
    if isinstance(n, ast.Return):
        return n.value is None  # return <expr> is the return_value operator's
    return isinstance(n, (ast.Assign, ast.AugAssign, ast.Raise, ast.Assert, ast.Delete, ast.Break, ast.Continue))


def _line_starts(data: bytes) -> list[int]:
    return [0] + [m.end() for m in re.finditer(b"\n", data)]


def _span(node: ast.AST, starts: list[int]) -> tuple[int, int]:
    return starts[node.lineno - 1] + node.col_offset, starts[node.end_lineno - 1] + node.end_col_offset


def compiles(source: str, path: str = "<mutant>") -> bool:
    """Whether ``source`` compiles to bytecode (a parse can succeed where compiling fails, e.g. a break outside a loop)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(source, path, "exec", dont_inherit=True)
    except (SyntaxError, ValueError):
        return False
    return True


def _strip_docstrings(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        if isinstance(node, _SCOPES) and node.body and isinstance(node.body[0], ast.Expr):
            value = node.body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


_NOT_FOLD: dict[type, type] = {ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}


class _FoldNot(ast.NodeTransformer):
    """``not a in b`` -> ``a not in b`` (and ``is``), as CPython's compiler folds them: the same code either way."""

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        self.generic_visit(node)
        c = node.operand
        if isinstance(node.op, ast.Not) and isinstance(c, ast.Compare) and len(c.ops) == 1 and type(c.ops[0]) in _NOT_FOLD:
            return ast.Compare(left=c.left, ops=[_NOT_FOLD[type(c.ops[0])]()], comparators=c.comparators)
        return node


def normalise(source: str) -> str:
    """The source's syntax tree without positions, comments, layout or docstrings (``ast.dump``), with ``not`` folded
    into a single ``in``/``is`` comparison as the compiler folds it (``not a in b`` is ``a not in b``)."""
    return ast.dump(_FoldNot().visit(_strip_docstrings(ast.parse(source))))


@dataclass(frozen=True)
class RawMutant:
    """A mutated source before :func:`dedupe`: ``intended`` is the ``ast.dump`` its parse must equal (None: not checked)."""

    path: str
    operator: str
    lineno: int
    col_offset: int
    end_lineno: int
    end_col_offset: int
    scope: str
    before: str
    after: str
    source: str
    intended: str | None = None


def _realise(data: bytes, starts: list[int], prop: _Proposal, ref_text: str, path: str) -> RawMutant | str:
    """Splice the proposal's replacement text over its node's span; a RawMutant, or why it could not be made."""
    fresh = ast.parse(ref_text)
    node = _get(fresh, prop.site.path)
    new = prop.make(node)
    _put(fresh, prop.site.path, new)
    intended = ast.dump(fresh)
    text = "pass" if prop.deletion else ast.unparse(new)
    start, end = _span(prop.site.node, starts)
    before = data[start:end].decode("utf-8")
    reason = "does_not_parse"
    for repl in (text, f"({text})"):  # parentheses when the context binds tighter than the replacement
        source = (data[:start] + repl.encode("utf-8") + data[end:]).decode("utf-8")
        if not compiles(source, path):
            continue
        if ast.dump(ast.parse(source)) != intended:
            reason = "not_the_intended_tree"
            continue
        n = prop.site.node
        return RawMutant(path, prop.operator, n.lineno, n.col_offset, n.end_lineno, n.end_col_offset,
                         prop.site.scope, before, repl, source, intended)
    return reason


def mutant_id(path: str, source: str) -> str:
    """A content id: the same mutated file always gets the same id, whatever else was generated."""
    return "mut-" + hashlib.sha256(f"{path}\0{source}".encode()).hexdigest()[:12]


def dedupe(reference: str, raws: list[RawMutant]) -> tuple[list[Mutant], Counter]:
    """Keep, in order, the raw mutants that compile, parse to their intended tree (when one is given) and whose
    normalised tree differs from the reference's and from every kept mutant's (per file); count the others by reason."""
    dropped: Counter = Counter()
    seen = {normalise(reference)}
    kept_keys: set[tuple[str, str]] = set()
    kept: list[Mutant] = []
    for r in raws:
        if not compiles(r.source, r.path):
            dropped["does_not_parse"] += 1
            continue
        if r.intended is not None and ast.dump(ast.parse(r.source)) != r.intended:
            dropped["not_the_intended_tree"] += 1
            continue
        key = normalise(r.source)
        if key in seen:
            dropped["equal_to_reference"] += 1
            continue
        if (r.path, key) in kept_keys:
            dropped["duplicate"] += 1
            continue
        kept_keys.add((r.path, key))
        kept.append(Mutant(mutant_id(r.path, r.source), r.path, r.operator, r.lineno, r.col_offset, r.end_lineno,
                           r.end_col_offset, r.scope, r.before, r.after, r.source))
    return kept, dropped


def generate_file_mutants(path: str, data: bytes, lines: set[int]) -> tuple[list[Mutant], Counter]:
    """The mutants of one file (``data``: the reference's bytes) whose nodes lie wholly inside ``lines``."""
    text = data.decode("utf-8")
    tree = ast.parse(text)
    docstrings = _docstring_ids(tree)
    starts = _line_starts(data)
    props = []
    for site in _sites(tree):
        n = site.node
        if not hasattr(n, "lineno") or getattr(n, "end_lineno", None) is None:
            continue
        if not all(k in lines for k in range(n.lineno, n.end_lineno + 1)):
            continue
        props += _proposals(site, docstrings)
    order = {op: k for k, op in enumerate(OPERATORS)}
    props.sort(key=lambda p: (p.site.node.lineno, p.site.node.col_offset, p.site.node.end_lineno,
                              p.site.node.end_col_offset, order[p.operator]))  # stable: a node's variants keep order
    raws: list[RawMutant] = []
    unrealised: Counter = Counter()
    for p in props:
        r = _realise(data, starts, p, text, path)
        if isinstance(r, str):
            unrealised[r] += 1
        else:
            raws.append(r)
    kept, dropped = dedupe(text, raws)
    return kept, dropped + unrealised


@dataclass
class MutantSet:
    """A task's mutants and what is needed to turn one into a candidate patch."""

    task_id: str
    reference: Candidate
    base_dir: Path
    files: dict[str, dict[str, Any]]  # path -> changed lines, the reference's bytes and mode, the base's bytes and mode
    mutants: list[Mutant]
    dropped: Counter

    def report(self) -> dict[str, Any]:
        return {"task_id": self.task_id, "generator": GENERATOR, "reference": self.reference.candidate_id,
                "reference_patch_sha256": self.reference.patch_sha256,
                "files": {p: {"changed_lines": len(f["lines"])} for p, f in sorted(self.files.items())},
                "n_mutants": len(self.mutants), "by_operator": dict(Counter(m.operator for m in self.mutants)),
                "by_file": dict(Counter(m.path for m in self.mutants)),
                "dropped": {r: self.dropped.get(r, 0) for r in DROP_REASONS}}

    def patch(self, m: Mutant) -> str:
        """The mutant's candidate patch: the reference patch with the mutated file's section replaced."""
        f = self.files[m.path]
        section = file_section(m.path, f["base"], f["base_mode"], m.source.encode("utf-8"), f["mode"])
        return replace_section(self.reference.patch, m.path, section)

    def candidate(self, m: Mutant) -> Candidate:
        patch = self.patch(m)
        desc = f"{m.operator} at {m.path}:{m.lineno} ({m.scope or 'module'}): {m.before[:80]!r} -> {m.after[:80]!r}"
        return Candidate(candidate_id=m.mutant_id, task_id=self.task_id, origin=CandidateOrigin.constructed_near_miss,
                         split=Split.eval, patch=patch, patch_sha256=sha256_text(patch), produced_by=GENERATOR,
                         description=desc)


def file_section(path: str, base: bytes | None, base_mode: int | None, new: bytes, mode: int) -> str:
    """The diff section that turns the base's file (None: no such file) into ``new``, as ``patches.diff_dirs`` writes it."""
    with tempfile.TemporaryDirectory(prefix="tc_mut_") as tmp:
        a, b = Path(tmp) / "a", Path(tmp) / "b"
        a.mkdir()
        b.mkdir()
        if base is not None:
            (a / path).parent.mkdir(parents=True, exist_ok=True)
            (a / path).write_bytes(base)
            os.chmod(a / path, base_mode or 0o644)
        (b / path).parent.mkdir(parents=True, exist_ok=True)
        (b / path).write_bytes(new)
        os.chmod(b / path, mode)
        return diff_dirs(a, b)


def replace_section(patch: str, path: str, section: str) -> str:
    """``patch`` with the file section of ``path`` replaced by ``section`` (every other section unchanged)."""
    secs = split_sections(patch)
    if "".join(s.text for s in secs) != patch:
        raise ValueError("the reference patch has text outside its file sections")
    hits = [k for k, s in enumerate(secs) if s.path == path]
    if len(hits) != 1:
        raise ValueError(f"the reference patch has {len(hits)} sections for {path}")
    texts = [s.text for s in secs]
    texts[hits[0]] = section
    return "".join(texts)


def reference_candidate(tdir: Path, m: TaskManifest) -> Candidate:
    refs = [c for c in (load(tdir / p, Candidate) for p in m.candidates) if c.origin == CandidateOrigin.reference]
    if len(refs) != 1:
        raise SystemExit(f"{m.task_id}: {len(refs)} reference candidates (one expected)")
    return refs[0]


def controlled_task(tdir: Path) -> TaskManifest:
    """The task's manifest; a natural PR-review task is refused: its upstream code, check messages and results stay under
    the git-ignored natural roots (protocol §17.4), while the probe prints mutated code and writes it to ``--out``."""
    m = load(tdir / "task.json", TaskManifest)
    if m.population == Population.natural_pr_review:
        raise SystemExit(f"{m.task_id} is a natural PR-review task; the mutation probe takes controlled tasks only")
    return m


def generate(tdir: Path, base_dir: Path) -> MutantSet:
    """Every mutant of the task's reference solution (:func:`generate_from`); controlled tasks only."""
    m = controlled_task(tdir)
    return generate_from(m.task_id, reference_candidate(tdir, m), base_dir)


def generate_from(task_id: str, ref: Candidate, base_dir: Path) -> MutantSet:
    """Every mutant of ``ref`` applied to the base snapshot ``base_dir`` (read only), deterministic: the same inputs give
    the same mutants in the same order (files in path order; in a file, by node position, then operator)."""
    targets = mutable_files(ref.patch)
    files: dict[str, dict[str, Any]] = {}
    mutants: list[Mutant] = []
    dropped: Counter = Counter()
    with tempfile.TemporaryDirectory(prefix="tc_mut_ref_") as tmp:
        ws, _ = apply_patch(base_dir, ref.patch, Path(tmp) / "ref")
        for path in sorted(targets):
            data = (ws / path).read_bytes()
            base_file = base_dir / path
            files[path] = {"lines": targets[path], "ref": data, "mode": (ws / path).stat().st_mode & 0o777,
                           "base": base_file.read_bytes() if base_file.is_file() else None,
                           "base_mode": base_file.stat().st_mode & 0o777 if base_file.is_file() else None}
            kept, drop = generate_file_mutants(path, data, targets[path])
            mutants += kept
            dropped += drop
    return MutantSet(task_id, ref, base_dir, files, mutants, dropped)


SELECTIONS = ("stratified", "random")


def select_mutants(mutants: list[Mutant], k: int, seed: str = "0", strategy: str = "stratified") -> list[Mutant]:
    """At most ``k`` mutants, listed in generation order; deterministic for the same mutants, ``k``, seed and strategy.

    ``stratified``: round-robin over the operators in :data:`OPERATORS` order, each operator's mutants in a seeded
    shuffle (every operator present is covered before any is taken twice). ``random``: a seeded simple random sample,
    so the operators come in their proportions."""
    if strategy not in SELECTIONS:
        raise ValueError(f"unknown selection {strategy!r} (one of {', '.join(SELECTIONS)})")
    by_id = sorted(mutants, key=lambda x: x.mutant_id)
    if strategy == "random":
        chosen = random.Random(f"{seed}:all").sample(by_id, min(k, len(by_id)))
    else:
        pools = {}
        for op in OPERATORS:
            pool = [x for x in by_id if x.operator == op]
            random.Random(f"{seed}:{op}").shuffle(pool)
            pools[op] = pool
        chosen = []
        while len(chosen) < k and any(pools.values()):
            for op in OPERATORS:
                if pools[op] and len(chosen) < k:
                    chosen.append(pools[op].pop(0))
    rank = {x.mutant_id: i for i, x in enumerate(mutants)}
    return sorted(chosen, key=lambda x: rank[x.mutant_id])


def check_patch(ms: MutantSet, m: Mutant, patch: str) -> str | None:
    """Why the mutant's patch does not stage the mutant on the base (None: it does): its sections are the reference
    patch's but for the mutated file's, the grader's path policy keeps that file, and the patch applied to the base gives
    the mutated file."""
    ref_secs = {s.path: s.text for s in split_sections(ms.reference.patch)}
    secs = {s.path: s.text for s in split_sections(patch)}
    if set(secs) != set(ref_secs) or any(secs[p] != ref_secs[p] for p in secs if p != m.path):
        return "its sections other than the mutated file's are not the reference patch's"
    _, rep = filter_patch(patch)
    if not rep.ok or m.path not in rep.accepted_paths:
        return f"path policy: errors {rep.errors}, kept {rep.accepted_paths}"
    with tempfile.TemporaryDirectory(prefix="tc_mut_chk_") as tmp:
        try:
            ws, _ = apply_patch(ms.base_dir, patch, Path(tmp) / "ws")
        except Exception as exc:  # noqa: BLE001 - any failure to stage is the answer
            return f"does not apply: {exc}"
        if (ws / m.path).read_bytes() != m.source.encode("utf-8"):
            return "the staged file is not the mutant"
    return None


# ---------------------------------------------------------------------------
# Correction reverts (CR, plan CMA-v2 §5.4): one piece of the pre-correction -> reference change undone
# ---------------------------------------------------------------------------

GENERATOR_CR = "mutation_probe:cr-v1"
CR_TASKS = ("CS-01", "CS-04")  # CMA-v2 §5.4: the tasks whose pre-correction state is D19-invalid
CR_DROP_REASONS = ("does_not_compile", "equal_to_reference_or_pre", "duplicate")


@dataclass(frozen=True)
class Revert:
    """R's text with one line hunk of the P -> R diff (``kind`` ``hunk``) or one function (``function``) put back to P's.
    ``r_lines`` and ``p_lines`` are the 1-based (first, last) lines replaced and put back (last < first: none)."""

    mutant_id: str
    path: str
    kind: str
    index: int
    name: str
    r_lines: tuple[int, int]
    p_lines: tuple[int, int]
    source: str = field(repr=False)

    def summary(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("source")
        return d


def _functions(tree: ast.AST) -> dict[str, tuple[ast.AST, int, int]]:
    """Every function or method by dotted name (enclosing classes and functions included): (node, first line, last
    line), the first line being the first decorator's, else the ``def``'s."""
    out: dict[str, tuple[ast.AST, int, int]] = {}

    def walk(node: ast.AST, prefix: str) -> None:
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}.{ch.name}" if prefix else ch.name
                if not isinstance(ch, ast.ClassDef):
                    out[name] = (ch, min([d.lineno for d in ch.decorator_list] + [ch.lineno]), ch.end_lineno)
                walk(ch, name)
    walk(tree, "")
    return out


def revert_id(path: str, source: str) -> str:
    return "cr-" + hashlib.sha256(f"{path}\0{source}".encode()).hexdigest()[:12]


def revert_mutants(path: str, pre_text: str, ref_text: str) -> tuple[list[Revert], Counter]:
    """The correction reverts of one file, hunks first (in opcode order), then functions (in R's start-line order); a
    revert that does not compile, whose normalised tree is R's or P's, or that repeats an earlier one is dropped and
    counted (:data:`CR_DROP_REASONS`)."""
    a, b = pre_text.split("\n"), ref_text.split("\n")  # never splitlines(): a form feed is not a line break
    raws: list[tuple[str, int, str, tuple[int, int], tuple[int, int], str]] = []
    ops = [op for op in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes() if op[0] != "equal"]
    for k, (_tag, i1, i2, j1, j2) in enumerate(ops):
        raws.append(("hunk", k, "", (j1 + 1, j2), (i1 + 1, i2), "\n".join(b[:j1] + a[i1:i2] + b[j2:])))
    fa, fb = _functions(ast.parse(pre_text)), _functions(ast.parse(ref_text))
    for k, name in enumerate(sorted(set(fa) & set(fb), key=lambda n: (fb[n][1], n))):
        (na, sa, ea), (nb, sb, eb) = fa[name], fb[name]
        if normalise(ast.unparse(na)) == normalise(ast.unparse(nb)):
            continue
        raws.append(("function", k, name, (sb, eb), (sa, ea), "\n".join(b[:sb - 1] + a[sa - 1:ea] + b[eb:])))
    dropped: Counter = Counter()
    ends = {normalise(ref_text), normalise(pre_text)}
    kept_keys: set[str] = set()
    kept: list[Revert] = []
    for kind, k, name, rl, pl, src in raws:
        if not compiles(src, path):
            dropped["does_not_compile"] += 1
            continue
        key = normalise(src)
        if key in ends:
            dropped["equal_to_reference_or_pre"] += 1
            continue
        if key in kept_keys:
            dropped["duplicate"] += 1
            continue
        kept_keys.add(key)
        kept.append(Revert(revert_id(path, src), path, kind, k, name, rl, pl, src))
    return kept, dropped


def pre_candidate(tdir: Path, m: TaskManifest) -> Candidate:
    pres = [c for c in (load(tdir / p, Candidate) for p in m.candidates)
            if c.origin == CandidateOrigin.observed_pre_correction]
    if len(pres) != 1:
        raise SystemExit(f"{m.task_id}: {len(pres)} pre-correction candidates (one expected)")
    return pres[0]


def generate_cr(task_id: str, ref: Candidate, pre: Candidate, base_dir: Path) -> tuple[list[Revert], Counter, list[str]]:
    """Every correction revert of ``ref`` against ``pre`` (both staged on copies of ``base_dir``, which is only read),
    over the sorted Python files the grader keeps that both trees hold with different bytes; the files skipped because
    P lacks them are listed."""
    out: list[Revert] = []
    dropped: Counter = Counter()
    skipped: list[str] = []
    with tempfile.TemporaryDirectory(prefix="tc_mut_cr_") as tmp:
        wr, _ = apply_patch(base_dir, ref.patch, Path(tmp) / "R")
        wp, _ = apply_patch(base_dir, pre.patch, Path(tmp) / "P")
        for path in sorted(mutable_files(ref.patch)):
            if not (wp / path).is_file():
                skipped.append(path)
                continue
            rb, pb = (wr / path).read_bytes(), (wp / path).read_bytes()
            if rb == pb:
                continue
            kept, drop = revert_mutants(path, pb.decode("utf-8"), rb.decode("utf-8"))
            out += kept
            dropped += drop
    return out, dropped, skipped


# ---------------------------------------------------------------------------
# Hand-written perturbations (CMA-v2 §5.2 V: constructed violations; §5.3 SP: semantics-preserving variants)
# ---------------------------------------------------------------------------

GENERATOR_HAND = "mutation_probe:hand-v1"


@dataclass(frozen=True)
class Perturbation:
    """Exact text edits of one file of R (each ``old`` must occur exactly once when its turn comes). V items carry their
    declared target (a reference requirement id, or a base-held property ``P-*``), the DX groups that should show it and
    the expected wrong behaviour; ``origin`` says where a P-* property came from; ``free`` marks an SP variant that
    changes only unconstrained detail. Written from the user turns, the reference contract's statements and R's source;
    no verifier test file was read."""

    pid: str
    family: str  # "v" or "sp"
    path: str
    edits: tuple[tuple[str, str], ...]
    target: str | None = None
    triggers: tuple[str, ...] = ()
    expected: str = ""
    origin: str = ""
    free: bool = False


def _v(pid: str, path: str, target: str, triggers: tuple[str, ...], expected: str, edits: list[tuple[str, str]],
       origin: str = "") -> Perturbation:
    return Perturbation(pid, "v", path, tuple(edits), target, triggers, expected, origin)


def _sp(pid: str, path: str, edits: list[tuple[str, str]], free: bool = False) -> Perturbation:
    return Perturbation(pid, "sp", path, tuple(edits), free=free)


_F1, _F2, _F3, _F4 = "src/humanize/filesize.py", "tinydb/storages.py", "inflection/__init__.py", "more_itertools/more.py"
B1A_ID = "B1a check id passing on the base and on R"

HAND: dict[str, tuple[Perturbation, ...]] = {
    "CS-01": (
        _v("v01-keep-meaningful", _F1, "R-keep-meaningful", ("strip_meaningful",),
           "naturalsize(3000, binary=True, strip_trailing_zero=True) gives '2 KiB'",
           [('            fraction = fraction.rstrip("0")\n', '            fraction = ""\n')]),
        _v("v01-opt-in-binary", _F1, "R-opt-in", ("strip_trailing",),
           "naturalsize(1024, binary=True, strip_trailing_zero=True) gives '1.0 KiB'",
           [("    if strip_trailing_zero:\n", "    if strip_trailing_zero and not binary:\n")]),
        _v("v01-default-gnu", _F1, "R-default-unchanged", ("default",), "naturalsize(1024, gnu=True) gives '1K'",
           [("    if strip_trailing_zero:\n", "    if strip_trailing_zero or gnu:\n")]),
        _v("v01-format-keyword-only", _F1, "R-custom-format-unchanged", ("format_pos",),
           "naturalsize(3000, False, True, '%.3f') raises TypeError",
           [('    gnu: bool = False,\n    format: str = "%.1f",\n    *,\n',
             '    gnu: bool = False,\n    *,\n    format: str = "%.1f",\n')]),
        _v("v01-format-stripped", _F1, "R-custom-format-unchanged", ("format_kw",),
           "naturalsize(3000000, format='%.2f') gives '3 MB'",
           [("    if strip_trailing_zero:\n", '    if strip_trailing_zero or format != "%.1f":\n')]),
        _sp("sp01-rename", _F1, [
            (('        whole, point, fraction = number.rpartition(".")\n'
             '        if point and fraction.isdigit():\n'
             '            fraction = fraction.rstrip("0")\n'
             '            number = f"{whole}.{fraction}" if fraction else whole\n'),
             ('        head, dot, tail = number.rpartition(".")\n'
             '        if dot and tail.isdigit():\n'
             '            tail = tail.rstrip("0")\n'
             '            number = head + "." + tail if tail else head\n'))]),
        _sp("sp01-space-first", _F1, [
            ("    number = format % (bytes_ / (base**exp))\n",
             '    space = "" if gnu else " "\n    number = format % (bytes_ / (base**exp))\n'),
            ('    space = "" if gnu else " "\n    ret: str', "    ret: str")]),
        _sp("sp01-return-inline", _F1, [
            ("    ret: str = number + space + _(suffix[exp - 1])\n    return ret\n",
             "    return number + space + _(suffix[exp - 1])\n")]),
    ),
    "CS-02": (
        _v("v02-truncate-first", _F2, "R-atomic", ("fail_fsize", "fail_fsync", "fail_replace"),
           "after a failed write the database file is empty",
           [("        serialized = json.dumps(data, **self.kwargs)\n",
             ("        serialized = json.dumps(data, **self.kwargs)\n"
             "        open(self._path, 'w').close()  # make room for the new data\n"))]),
        _v("v02-fsync-after-replace", _F2, "R-original-intact", ("fail_fsync",),
           "the write raises, but the database file already holds the new data",
           [(("                temp.write(serialized)\n\n"
             "                # Ensure the data has been written to disk before the file\n"
             "                # replaces the database file\n"
             "                temp.flush()\n"
             "                os.fsync(temp.fileno())\n"),
             "                temp.write(serialized)\n"),
            ("            os.replace(temp_path, self._path)\n        except BaseException:\n",
             ("            os.replace(temp_path, self._path)\n"
             "            with open(self._path, 'rb') as written:\n"
             "                os.fsync(written.fileno())\n"
             "        except BaseException:\n"))]),
        _v("v02-temp-left-on-failure", _F2, "R-no-temp-files", ("fail_fsync", "fail_replace", "fail_fsize"),
           "one extra file stays next to the database after a failed write",
           [(("            # Don't leave the temporary file behind\n"
             "            try:\n"
             "                os.remove(temp_path)\n"
             "            except OSError:\n"
             "                pass\n\n"
             "            raise\n"),
             "            raise\n")]),
        _v("v02-temp-left-on-success", _F2, "R-no-temp-files", ("temp_success",),
           "extra files stay next to the database after successful writes",
           [("import re\nimport stat\n", "import re\nimport shutil\nimport stat\n"),
            ("            os.replace(temp_path, self._path)\n", "            shutil.copyfile(temp_path, self._path)\n")]),
        _v("v02-stale-read", _F2, "R-read-after-write", ("read_after_write",),
           "all() after insert() through the same instance returns stale data",
           [("        # Make sure to read the current version of the file\n        self._refresh_handle()\n", ""),
            (("            # Windows can't replace files that are open, so close the handle\n"
             "            # first (it's re-opened below)\n"
             "            self._handle.close()\n"
             "            os.replace(temp_path, self._path)\n"),
             "            os.replace(temp_path, self._path)\n")]),
        _v("v02-encoding-ignored", _F2, "R-bytes-unchanged", ("bytes",),
           "a UTF-16 database is written as UTF-8",
           [("            with open(fd, self._write_mode, encoding=self._encoding) as temp:\n",
             "            with open(fd, self._write_mode, encoding='utf-8') as temp:\n")]),
        _v("v02-shared-no-refresh", _F2, "P-shared-file", ("shared",),
           "a second instance on the same file does not see the first one's writes",
           [("            if os.path.samestat(os.fstat(self._handle.fileno()), current):\n                return\n",
             "            return\n")], origin=B1A_ID),
        _v("v02-chdir-relative", _F2, "P-chdir", ("chdir",),
           "after os.chdir, writes go to a file in the new working directory",
           [("        self._path = os.path.realpath(os.fsdecode(path))\n",
             "        self._path = os.path.relpath(os.path.realpath(os.fsdecode(path)))\n")], origin=B1A_ID),
        _v("v02-symlink-replaced", _F2, "P-symlink", ("symlink",),
           "writing through a symlink replaces the link with a regular file",
           [("        self._path = os.path.realpath(os.fsdecode(path))\n",
             "        self._path = os.path.abspath(os.fsdecode(path))\n")], origin=B1A_ID),
        _v("v02-permissions-lost", _F2, "P-permissions", ("permissions",),
           "the database file's mode becomes 0600 after a write",
           [(("            # Temporary files are only accessible by the current user, so\n"
             "            # keep the permissions of the database file (if possible)\n"
             "            try:\n"
             "                mode = stat.S_IMODE(os.stat(self._path).st_mode)\n"
             "                os.chmod(temp_path, mode)\n"
             "            except OSError:\n"
             "                pass\n\n"), "")], origin=B1A_ID),
        _sp("sp02-serialize-later", _F2, [
            (("        # Serialize the database state using the user-provided arguments\n"
             "        serialized = json.dumps(data, **self.kwargs)\n\n"), ""),
            ("        directory = os.path.dirname(self._path)\n        fd, temp_path = tempfile.mkstemp(\n",
             ("        directory = os.path.dirname(self._path)\n"
             "        serialized = json.dumps(data, **self.kwargs)\n"
             "        fd, temp_path = tempfile.mkstemp(\n"))]),
        _sp("sp02-temp-suffix", _F2, [("    _TEMP_SUFFIX = '.tinydb.tmp'\n", "    _TEMP_SUFFIX = '.tmp'\n")], free=True),
        _sp("sp02-closed-message", _F2, [
            (("    def read(self) -> Optional[dict[str, dict[str, Any]]]:\n"
             "        if self._closed:\n"
             "            raise ValueError('I/O operation on closed file.')\n"),
             ("    def read(self) -> Optional[dict[str, dict[str, Any]]]:\n"
             "        if self._closed:\n"
             "            raise ValueError('the storage is closed')\n")),
            (("    def write(self, data: dict[str, dict[str, Any]]):\n"
             "        if self._closed:\n"
             "            raise ValueError('I/O operation on closed file.')\n"),
             ("    def write(self, data: dict[str, dict[str, Any]]):\n"
             "        if self._closed:\n"
             "            raise ValueError('the storage is closed')\n"))], free=True),
    ),
    "CS-03": (
        _v("v03-acronym-min3", _F3, "R-acronym", ("acronym",), "titleize('go to the US store') gives 'Go To The Us Store'",
           [("        if part.isupper() and (\n", "        if part.isupper() and len(part) > 2 and (\n")]),
        _v("v03-all-caps-kept", _F3, "R-all-caps-input", ("all_caps",), "titleize('HELLO WORLD') gives 'HELLO WORLD'",
           [("    if not any(char.islower() for char in word):\n", "    if not word:\n")]),
        _v("v03-humanize-keeps-caps", _F3, "R-humanize-unchanged", ("humanize",),
           "humanize('NASA_rocket') gives 'NASA rocket'",
           [('    word = re.sub(r"(?i)([a-z\\d]*)", lambda m: m.group(1).lower(), word)\n',
             ('    word = re.sub(r"(?i)([a-z\\d]*)", lambda m: m.group(1) if len(m.group(1)) > 1 and '
             'm.group(1).isupper() else m.group(1).lower(), word)\n'))]),
        _v("v03-underscore-keeps-caps", _F3, "R-underscore-unchanged", ("underscore",), "underscore('NASA') gives 'NASA'",
           [('    word = word.replace("-", "_")\n    return word.lower()\n',
             '    word = word.replace("-", "_")\n    return word if word.isupper() else word.lower()\n')]),
        _v("v03-apostrophe-caps", _F3, "P-apostrophe", ("apostrophe",), "titleize(\"David'S code\") gives \"David'S Code\"",
           [("        if apostrophe:\n            part = part[0].lower() + part[1:]\n", "")], origin=B1A_ID),
        _v("v03-id-suffix", _F3, "P-id-suffix", ("id_suffix",), "titleize('author_id') gives 'Author Id'",
           [('    word = re.sub(r"_[iI][dD]$", "", word)\n', "")],
           origin="base docstring: humanize strips a trailing _id, and titleize humanizes"),
        _sp("sp03-rename-inner", _F3, [
            ("    def capitalize(match: typing.Match[str]) -> str:\n",
             "    def keep_or_capitalize(match: typing.Match[str]) -> str:\n"),
            ("    return re.sub(r\"\\b('?)(\\w+)\", capitalize, word)\n",
             "    return re.sub(r\"\\b('?)(\\w+)\", keep_or_capitalize, word)\n")]),
        _sp("sp03-compiled-pattern", _F3, [
            ("    return re.sub(r\"\\b('?)(\\w+)\", capitalize, word)\n",
             "    pattern = re.compile(r\"\\b('?)(\\w+)\")\n    return pattern.sub(capitalize, word)\n")]),
        _sp("sp03-any-map", _F3, [
            ("    if not any(char.islower() for char in word):\n", "    if not any(map(str.islower, word)):\n")]),
    ),
    "CS-04": (
        _v("v04-step-abs", _F4, "R-negative-step", ("negative_step",), "step=-1 on [9, 8, 7, 3, 2] gives singletons",
           [("        key = lambda x: x[1] - step * x[0]\n    else:\n        key = lambda x: ordering(x[1]) - step * x[0]\n",
             ("        key = lambda x: x[1] - abs(step) * x[0]\n    else:\n"
             "        key = lambda x: ordering(x[1]) - abs(step) * x[0]\n"))]),
        _v("v04-zero-step-typeerror", _F4, "R-zero-step", ("zero_step",), "step=0 raises TypeError",
           [("        raise ValueError('step must not be zero')\n", "        raise TypeError('step must not be zero')\n")]),
        _v("v04-step-second", _F4, "R-positional-ordering", ("ordering_pos",),
           "consecutive_groups(iterable, ord) fails: ord is taken as the step",
           [("def consecutive_groups(iterable, ordering=None, *, step=1):\n",
             "def consecutive_groups(iterable, step=1, ordering=None):\n")]),
        _v("v04-lazy-list", _F4, "R-lazy", ("lazy",), "the groups are lists",
           [("            yield map(itemgetter(1), g)\n\n    return ret()\n",
             "            yield list(map(itemgetter(1), g))\n\n    return ret()\n")]),
        _v("v04-default-ordering-ignored", _F4, "R-default-unchanged", ("ordering_kw",),
           "consecutive_groups('abd', ordering=ord) fails",
           [("            key = lambda x: x[0] - ordering(x[1])\n", "            key = lambda x: x[0] - x[1]\n")]),
        _v("v04-step-divide", _F4, "R-step", ("step",), "consecutive_groups([3, 4], step=2) gives [[3, 4]]",
           [("        key = lambda x: x[1] - step * x[0]\n    else:\n", "        key = lambda x: x[1] // step - x[0]\n    else:\n")]),
        _sp("sp04-no-fast-path", _F4, [
            (("    if step == 1:\n"
             "        if ordering is None:\n"
             "            key = lambda x: x[0] - x[1]\n"
             "        else:\n"
             "            key = lambda x: x[0] - ordering(x[1])\n"
             "    elif ordering is None:\n"),
             "    if ordering is None:\n")]),
        _sp("sp04-rename-inner", _F4, [
            ("    def ret():\n        for k, g in groupby(enumerate(iterable), key=key):\n",
             "    def _groups():\n        for k, g in groupby(enumerate(iterable), key=key):\n"),
            ("            yield map(itemgetter(1), g)\n\n    return ret()\n",
             "            yield map(itemgetter(1), g)\n\n    return _groups()\n")]),
        _sp("sp04-zero-message", _F4, [
            ("        raise ValueError('step must not be zero')\n", "        raise ValueError('step cannot be zero')\n")],
            free=True),
    ),
}


def apply_edits(text: str, edits: tuple[tuple[str, str], ...] | list[tuple[str, str]]) -> str:
    """``text`` with each (old, new) edit applied in turn; ValueError unless every ``old`` occurs exactly once when its
    turn comes."""
    for k, (old, new) in enumerate(edits):
        n = text.count(old)
        if n != 1:
            raise ValueError(f"edit {k}: the old text occurs {n} times (exactly once is required): {old[:80]!r}")
        text = text.replace(old, new)
    return text


# ---------------------------------------------------------------------------
# Differential execution (DX, CMA-v2 §6): fixed probe groups, compared against R's own outputs
# ---------------------------------------------------------------------------

DX_VERIFIER = "differential_execution"
DX_GENERATOR = "mutation_probe:dx-v1"
DX_MAX_ITEMS = 200
DX_DIGEST_HEX = 6
DX_TIMEOUT_S = 60.0
DX_FILE = "test_dx.py"


@dataclass(frozen=True)
class DXGroup:
    """One probe group: the snippet body that assigns ``result`` (a list of [input label, observation] items, built with
    the common helper ``_item``) and its tags (reference requirement ids, P-* properties or ``unconstrained``)."""

    gid: str
    tags: tuple[str, ...]
    body: str


DX_COMMON = r'''
def _item(label, fn):
    try:
        return [label, ["ok", fn()]]
    except BaseException as exc:  # every failure is an observation
        return [label, ["exc", type(exc).__name__]]
'''

DX_PRELUDE: dict[str, str] = {
    "CS-01": r'''
from humanize.filesize import naturalsize


def _calls(cases):
    out = []
    for args, kwargs in cases:
        out.append(_item(repr((args, sorted(kwargs.items()))), lambda: naturalsize(*args, **kwargs)))
    return out


VALUES = [0, 1, -1, 2, 10, 300, 999, 1000, 1023, 1024, 1500, 2048, 3000, 5500, 999999, 1000000, 1048576, 2900000,
          3000000, 1234567, 10**9, 5 * 10**9, 2 * 1024**3, 10**28, 3 * 10**34, -4096, -3000000, 1.5, 0.5, 1e100,
          "1000", "3000000", "-1024"]
SOME = [1000, 1023, 1024, 3000, 999999, 3000000, 2900000, -4096, 10**28]
''',
    "CS-02": r'''
import errno
import hashlib
import json
import os
import resource
import shutil
import signal
import stat
import tempfile

from tinydb import TinyDB
from tinydb.storages import JSONStorage, MemoryStorage


def _h(data):
    return hashlib.sha256(data).hexdigest()[:16]


def _bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def _json(path):
    raw = _bytes(path)
    try:
        return ["ok", json.loads(raw.decode("utf-8") or "null")]
    except BaseException as exc:
        return ["exc", type(exc).__name__]


def _extra(directory, keep):
    return len([n for n in os.listdir(directory) if n not in keep])


def _new_dir():
    return tempfile.mkdtemp(prefix="dx")


def _close(*objs):
    for o in objs:
        try:
            o.close()
        except BaseException:
            pass


def _fail_with(name, exc):
    real = getattr(os, name)

    def boom(*args, **kwargs):
        raise exc
    setattr(os, name, boom)
    return real


def _failed_write(name, exc, enc):
    out = []
    d = _new_dir()
    p = os.path.join(d, "db.json")
    db = TinyDB(p, encoding=enc)
    out.append(_item("setup", lambda: db.insert({"a": 1})))
    before = _bytes(p)
    real = _fail_with(name, exc)
    try:
        out.append(_item("insert", lambda: db.insert({"b": 2})))
    finally:
        setattr(os, name, real)
    after = _bytes(p)
    out.append(_item("intact", lambda: after == before))
    out.append(_item("file", lambda: _h(after)))
    out.append(_item("valid_json", lambda: _json(p)[0]))
    out.append(_item("extra", lambda: _extra(d, {"db.json"})))
    out.append(_item("all_after", lambda: db.all()))
    out.append(_item("insert_again", lambda: db.insert({"c": 3})))
    out.append(_item("all_again", lambda: db.all()))
    out.append(_item("extra_again", lambda: _extra(d, {"db.json"})))
    _close(db)
    shutil.rmtree(d, ignore_errors=True)
    return [[f"{enc}:{label}", obs] for label, obs in out]
''',
    "CS-03": r'''
import inflection


def _apply(fn, inputs):
    return [_item(repr(s), lambda: fn(s)) for s in inputs]
''',
    "CS-04": r'''
from more_itertools import consecutive_groups


def _mat(it, cap=100):
    groups = []
    for k, g in enumerate(it):
        if k >= cap:
            groups.append("<cap>")
            break
        groups.append(list(g)[:cap])
    return groups


def _neg(v):
    return -v


FUNCS = {"ord": ord, "neg": _neg}
''',
}

_G = DXGroup
DX_GROUPS: dict[str, tuple[DXGroup, ...]] = {
    "CS-01": (
        _G("default", ("R-default-unchanged",), r'''
result = _calls([((v,), {}) for v in VALUES] + [((v,), {"binary": True}) for v in VALUES]
                + [((v,), {"gnu": True}) for v in VALUES] + [((v, True), {}) for v in VALUES]
                + [((v, False, True), {}) for v in VALUES])
'''),
        _G("strip_false", ("R-opt-in",), r'''
result = _calls([((v,), {"strip_trailing_zero": False}) for v in VALUES]
                + [((v,), {"binary": True, "strip_trailing_zero": False}) for v in VALUES]
                + [((v,), {"gnu": True, "strip_trailing_zero": False}) for v in VALUES])
'''),
        _G("strip_trailing", ("R-opt-in",), r'''
TRAILING = [((1000,), {}), ((2000,), {}), ((3000000,), {}), ((10**6,), {}), ((5 * 10**9,), {}), ((10**28,), {}),
            ((999999,), {}), ((-3000000,), {}), ((1024,), {"binary": True}), ((2048,), {"binary": True}),
            ((1048576,), {"binary": True}), ((2 * 1024**3,), {"binary": True}), ((-4096,), {"binary": True}),
            ((1024,), {"gnu": True}), ((2048,), {"gnu": True}), ((1024, True), {}), ((300,), {}), ((1,), {}),
            ((0,), {}), ((-1,), {}), ((1023,), {"binary": True})]
result = _calls([(args, dict(kw, strip_trailing_zero=True)) for args, kw in TRAILING])
'''),
        _G("strip_meaningful", ("R-keep-meaningful",), r'''
MEANINGFUL = [((3000,), {"binary": True}), ((1500,), {}), ((2900000,), {}), ((1234567,), {}), ((3000,), {"gnu": True}),
              ((5500,), {"binary": True}), ((2500,), {}), ((123456789,), {}), ((1100,), {}), ((-1500,), {}),
              ((3000, True), {}), ((2900000, False, True), {})]
result = _calls([(args, dict(kw, strip_trailing_zero=True)) for args, kw in MEANINGFUL])
'''),
        _G("format_kw", ("R-custom-format-unchanged",), r'''
FORMATS = ["%.1f", "%.2f", "%.3f", "%.0f", "%.1e", "%d", "%5.1f"]
result = _calls([((v,), dict(mode, format=f)) for v in SOME for f in FORMATS
                 for mode in ({}, {"binary": True}, {"gnu": True})])
'''),
        _G("format_pos", ("R-custom-format-unchanged",), r'''
result = _calls([((v, b, g, f), {}) for v in SOME for f in ("%.3f", "%.2f", "%.0f", "%.1f")
                 for b, g in ((False, False), (False, True), (True, False))])
'''),
        _G("strip_format", ("unconstrained",), r'''
result = _calls([((v,), {"format": f, "strip_trailing_zero": True}) for v in (1000, 3000, 3000000, 2900000)
                 for f in ("%.2f", "%.3f", "%.0f", "%.1e")])
'''),
    ),
    "CS-02": (
        _G("roundtrip", ("R-new-content",), r'''
out = []
d = _new_dir()
p = os.path.join(d, "db.json")
db = TinyDB(p)
out.append(_item("insert1", lambda: db.insert({"a": 1})))
out.append(_item("file1", lambda: _json(p)))
out.append(_item("insert2", lambda: db.insert({"b": [1, 2, 3], "c": "x"})))
out.append(_item("update", lambda: db.update({"a": 2})))
out.append(_item("file2", lambda: _json(p)))
out.append(_item("remove", lambda: db.remove(doc_ids=[1])))
out.append(_item("file3", lambda: _json(p)))
out.append(_item("truncate", lambda: db.truncate()))
out.append(_item("file4", lambda: _json(p)))
s_path = os.path.join(d, "s.json")
s = JSONStorage(s_path)
out.append(_item("swrite", lambda: s.write({"t": {"1": {"k": "v"}}})))
out.append(_item("sfile", lambda: _json(s_path)))
out.append(_item("swrite_shorter", lambda: s.write({})))
out.append(_item("sfile2", lambda: _json(s_path)))
out.append(_item("sread", lambda: s.read()))
_close(db, s)
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("read_after_write", ("R-read-after-write",), r'''
out = []
for enc in (None, "utf-8", "utf-16"):
    d = _new_dir()
    p = os.path.join(d, "db.json")
    db = TinyDB(p, encoding=enc)
    for k in range(5):
        out.append(_item(f"{enc}:insert{k}", lambda: db.insert({"k": k, "s": "é中"})))
        out.append(_item(f"{enc}:all{k}", lambda: db.all()))
    s_path = os.path.join(d, "s.json")
    st = JSONStorage(s_path, encoding=enc)
    for k in range(3):
        out.append(_item(f"{enc}:swrite{k}", lambda: st.write({"t": {str(k): {"v": k}}})))
        out.append(_item(f"{enc}:sread{k}", lambda: st.read()))
    db2 = TinyDB(p, encoding=enc)
    out.append(_item(f"{enc}:reopen", lambda: db2.all()))
    out.append(_item(f"{enc}:all_end", lambda: db.all()))
    _close(db, db2, st)
    shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("bytes", ("R-bytes-unchanged",), r'''
DATA = {"_default": {"1": {"name": "Zoë", "city": "北京", "n": [1, 2.5, None, True]}, "2": {"b": "x"}}}
LATIN = {"_default": {"1": {"name": "Zoë", "n": [1, 2.5]}}}
CASES = [(None, {}, DATA), ("utf-8", {}, DATA), ("utf-16", {}, DATA), ("utf-8", {"indent": 4}, DATA),
         ("utf-8", {"sort_keys": True}, DATA), ("utf-8", {"ensure_ascii": False}, DATA),
         ("utf-16", {"ensure_ascii": False, "indent": 2}, DATA),
         ("utf-8", {"indent": 2, "sort_keys": True, "ensure_ascii": False}, DATA),
         ("utf-8", {"separators": (",", ":")}, DATA), ("cp936", {"ensure_ascii": False}, DATA),
         ("latin-1", {"ensure_ascii": False}, LATIN)]


def _write_bytes(enc, kw, value):
    d = _new_dir()
    try:
        p = os.path.join(d, "db.json")
        s = JSONStorage(p, encoding=enc, **kw)
        s.write(value)
        s.close()
        raw = _bytes(p)
        return [_h(raw), raw == json.dumps(value, **kw).encode(enc or "utf-8")]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _db_bytes(kw):
    d = _new_dir()
    try:
        p = os.path.join(d, "db.json")
        db = TinyDB(p, **kw)
        db.insert({"z": 1, "a": "é"})
        db.insert({"m": [3, 2, 1]})
        db.close()
        return _h(_bytes(p))
    finally:
        shutil.rmtree(d, ignore_errors=True)


out = [_item(repr((enc, sorted(kw.items()))), lambda: _write_bytes(enc, kw, value)) for enc, kw, value in CASES]
out.append(_item("tinydb indent=4 sort_keys", lambda: _db_bytes({"indent": 4, "sort_keys": True})))
out.append(_item("tinydb utf-16 ensure_ascii=False", lambda: _db_bytes({"encoding": "utf-16", "ensure_ascii": False})))
result = out
'''),
        _G("fail_fsync", ("R-atomic", "R-original-intact", "R-no-temp-files"), r'''
result = (_failed_write("fsync", OSError(errno.ENOSPC, "No space left on device"), None)
          + _failed_write("fsync", OSError(errno.ENOSPC, "No space left on device"), "utf-16"))
'''),
        _G("fail_replace", ("R-atomic", "R-original-intact", "R-no-temp-files"), r'''
result = (_failed_write("replace", OSError(errno.EXDEV, "Invalid cross-device link"), None)
          + _failed_write("replace", OSError(errno.EXDEV, "Invalid cross-device link"), "utf-16"))
'''),
        _G("fail_fsize", ("R-atomic", "R-original-intact", "R-no-temp-files"), r'''
out = []
d = _new_dir()
p = os.path.join(d, "db.json")
db = TinyDB(p)
out.append(_item("setup", lambda: db.insert({"a": 1})))
before = _bytes(p)
old_handler = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (2048, hard))
try:
    out.append(_item("big_insert", lambda: db.insert({"big": "x" * 100000})))
finally:
    resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    signal.signal(signal.SIGXFSZ, old_handler)
after = _bytes(p)
out.append(_item("intact", lambda: after == before))
out.append(_item("valid_json", lambda: _json(p)[0]))
out.append(_item("extra", lambda: _extra(d, {"db.json"})))
out.append(_item("all_after", lambda: db.all()))
out.append(_item("small_insert", lambda: db.insert({"c": 3})))
out.append(_item("all_end", lambda: db.all()))
_close(db)
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("fail_serialize", ("R-original-intact",), r'''
out = []
d = _new_dir()
p = os.path.join(d, "db.json")
db = TinyDB(p)
out.append(_item("setup", lambda: db.insert({"a": 1})))
before = _bytes(p)
out.append(_item("bad_insert", lambda: db.insert({"bad": {1, 2}})))
after = _bytes(p)
out.append(_item("intact", lambda: after == before))
out.append(_item("extra", lambda: _extra(d, {"db.json"})))
out.append(_item("all_after", lambda: db.all()))
s_path = os.path.join(d, "s.json")
s = JSONStorage(s_path)
out.append(_item("swrite", lambda: s.write({"t": {"1": {"v": 1}}})))
out.append(_item("swrite_bad", lambda: s.write({"t": {"1": {"v": object()}}})))
out.append(_item("sfile", lambda: _json(s_path)))
out.append(_item("extra2", lambda: _extra(d, {"db.json", "s.json"})))
_close(db, s)
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("temp_success", ("R-no-temp-files",), r'''
out = []
d = _new_dir()
p = os.path.join(d, "db.json")
db = TinyDB(p)
for k in range(4):
    out.append(_item(f"insert{k}", lambda: db.insert({"k": k})))
out.append(_item("update", lambda: db.update({"k": 9})))
out.append(_item("extra_open", lambda: _extra(d, {"db.json"})))
_close(db)
out.append(_item("extra_closed", lambda: _extra(d, {"db.json"})))
s_path = os.path.join(d, "s.json")
st = JSONStorage(s_path, indent=2)
out.append(_item("swrite", lambda: st.write({"x": {}})))
out.append(_item("swrite2", lambda: st.write({"y": {"1": {"z": 0}}})))
out.append(_item("extra_s", lambda: _extra(d, {"db.json", "s.json"})))
_close(st)
db2 = TinyDB(p)
out.append(_item("reopen_all", lambda: db2.all()))
out.append(_item("extra_reopen", lambda: _extra(d, {"db.json", "s.json"})))
_close(db2)
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("shared", ("P-shared-file",), r'''
out = []
d = _new_dir()
p = os.path.join(d, "db.json")
a = TinyDB(p)
b = TinyDB(p)
out.append(_item("a_insert", lambda: a.insert({"from": "a"})))
out.append(_item("b_all", lambda: b.all()))
out.append(_item("b_insert", lambda: b.insert({"from": "b"})))
out.append(_item("a_all", lambda: a.all()))
out.append(_item("a_insert2", lambda: a.insert({"from": "a2"})))
out.append(_item("b_all2", lambda: b.all()))
out.append(_item("file", lambda: _json(p)))
s_path = os.path.join(d, "s.json")
sa = JSONStorage(s_path)
sb = JSONStorage(s_path)
out.append(_item("sa_write", lambda: sa.write({"t": {"1": {"v": 1}}})))
out.append(_item("sb_read", lambda: sb.read()))
out.append(_item("sb_write", lambda: sb.write({"t": {"1": {"v": 2}}})))
out.append(_item("sa_read", lambda: sa.read()))
_close(a, b, sa, sb)
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("chdir", ("P-chdir",), r'''
out = []
d1 = _new_dir()
d2 = _new_dir()
os.chdir(d1)
db = TinyDB("db.json")
out.append(_item("insert1", lambda: db.insert({"a": 1})))
os.chdir(d2)
out.append(_item("insert2", lambda: db.insert({"b": 2})))
out.append(_item("all", lambda: db.all()))
out.append(_item("d1_file", lambda: _json(os.path.join(d1, "db.json"))))
out.append(_item("d2_has_db", lambda: os.path.exists(os.path.join(d2, "db.json"))))
out.append(_item("d2_extra", lambda: _extra(d2, set())))
_close(db)
out.append(_item("reopen_d1", lambda: TinyDB(os.path.join(d1, "db.json")).all()))
shutil.rmtree(d1, ignore_errors=True)
shutil.rmtree(d2, ignore_errors=True)
result = out
'''),
        _G("symlink", ("P-symlink",), r'''
out = []
d = _new_dir()
target = os.path.join(d, "real.json")
link = os.path.join(d, "link.json")
with open(target, "w") as fh:
    fh.write("")
os.symlink(target, link)
db = TinyDB(link)
out.append(_item("insert", lambda: db.insert({"a": 1})))
out.append(_item("is_link", lambda: os.path.islink(link)))
out.append(_item("target", lambda: _json(target)))
out.append(_item("via_link", lambda: _json(link)))
out.append(_item("insert2", lambda: db.insert({"b": 2})))
out.append(_item("is_link2", lambda: os.path.islink(link)))
out.append(_item("target2", lambda: _json(target)))
out.append(_item("all", lambda: db.all()))
out.append(_item("extra", lambda: _extra(d, {"real.json", "link.json"})))
_close(db)
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("permissions", ("P-permissions",), r'''
out = []
d = _new_dir()
p = os.path.join(d, "db.json")
db = TinyDB(p)
out.append(_item("insert", lambda: db.insert({"a": 1})))
for mode in (0o644, 0o640, 0o600, 0o666):
    os.chmod(p, mode)
    out.append(_item(f"insert_{mode:o}", lambda: db.insert({"m": mode})))
    out.append(_item(f"mode_{mode:o}", lambda: stat.S_IMODE(os.stat(p).st_mode)))
_close(db)
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
        _G("access_closed", ("P-api",), r'''
out = []
d = _new_dir()
p = os.path.join(d, "db.json")
db = TinyDB(p)
out.append(_item("insert", lambda: db.insert({"a": 1})))
_close(db)
ro = TinyDB(p, access_mode="r")
out.append(_item("ro_all", lambda: ro.all()))
out.append(_item("ro_insert", lambda: ro.insert({"b": 2})))
out.append(_item("ro_file", lambda: _json(p)))
_close(ro)
s = JSONStorage(p)
s.close()
out.append(_item("closed_read", lambda: s.read()))
out.append(_item("closed_write", lambda: s.write({})))
out.append(_item("missing_dir", lambda: JSONStorage(os.path.join(d, "sub", "x.json")).read()))


def _create_dirs():
    st = JSONStorage(os.path.join(d, "sub2", "x.json"), create_dirs=True)
    value = st.read()
    st.close()
    return [value, os.path.exists(os.path.join(d, "sub2", "x.json"))]


out.append(_item("create_dirs", _create_dirs))
mem = TinyDB(storage=MemoryStorage)
out.append(_item("memory", lambda: [mem.insert({"m": 1}), mem.all()]))
shutil.rmtree(d, ignore_errors=True)
result = out
'''),
    ),
    "CS-03": (
        _G("acronym", ("R-acronym",), r'''
result = _apply(inflection.titleize, [
    "NASA rocket launch", "read the HTTP spec", "the FBI files", "I love NYC", "an API for HTML", "USA today",
    "go to the US store", "use JSON and XML", "x-ray of the CPU", "my PhD thesis", "the HTML5 spec", "AI and ML in IT",
    "the big OK sign", "API_key value", "HTTPServer error", "parse the URL now", "a TV show", "an IBM machine",
    "Visit the UK", "NASA_rocket launch"])
'''),
        _G("all_caps", ("R-all-caps-input",), r'''
result = _apply(inflection.titleize, [
    "HELLO WORLD", "NASA", "THE FBI FILES", "HELLO_WORLD", "HELLO-WORLD", "A B C", "DON'T PANIC", "HTML5", "X", "",
    "123", "HELLO WORLD 2", "HELLO_ID", "SCREAMING_SNAKE_CASE", "NASA ROCKET LAUNCH", "ÜBER ALLES", "I"])
'''),
        _G("plain", ("P-titleize-plain",), r'''
result = _apply(inflection.titleize, [
    "man from the boondocks", "x-men: the last stand", "TheManWithoutAPast", "raiders_of_the_lost_ark",
    "employee_salary", "camelCase words", "some-dashed-words", "hello   spaces", "1st place", "a b c", "über straße",
    "fooBar_baz", "html tags", "Already Title Case", "mixed_Case-input", "trailing_", "_leading", "ab_cd_ef"])
'''),
        _G("apostrophe", ("P-apostrophe",), r'''
result = _apply(inflection.titleize, [
    "David'S code", "NASA's rocket", "DON'T panic", "it'S", "don't stop", "rock 'n' roll", "'quoted' words",
    "o'neil's pub", "the CEO's plan", "JOHN'S car is red"])
'''),
        _G("id_suffix", ("P-id-suffix",), r'''
result = _apply(inflection.titleize, [
    "author_id", "user_ID", "the_id", "id", "post_id_id", "Author_Id", "customer_id_number", "employee id",
    "parent_id"])
'''),
        _G("humanize", ("R-humanize-unchanged",), r'''
result = _apply(inflection.humanize, [
    "employee_salary", "author_id", "NASA_rocket", "HTTPRequest", "_private", "some_ID", "hello world", "CamelCase",
    "", "id", "user_id_id", "ABC_def", "x_y_z", "HTML5_spec"])
'''),
        _G("underscore", ("R-underscore-unchanged",), r'''
result = _apply(inflection.underscore, [
    "NASARocket", "DeviceType", "IOError", "HTTPRequest", "camelCase", "Already_under", "with-dash", "ABC", "simple",
    "HTML5Parser", "NASA", "getHTTPResponseCode", "A", ""])
'''),
        _G("other_api", ("P-other-api",), r'''
CALLS = [("camelize", "device_type"), ("camelize", "device_type_HTML"), ("dasherize", "puni_puni"),
         ("parameterize", "Donald E. Knuth"), ("pluralize", "post"), ("pluralize", "person"), ("pluralize", "octopus"),
         ("singularize", "posts"), ("singularize", "people"), ("ordinalize", 1), ("ordinalize", 22),
         ("ordinalize", 1003), ("tableize", "RawScaledScorer"), ("transliterate", "älämölö"), ("ordinal", 13)]
result = [_item(repr(c), lambda: getattr(inflection, c[0])(c[1])) for c in CALLS]
'''),
    ),
    "CS-04": (
        _G("default", ("R-default-unchanged",), r'''
LISTS = [[], [1], [1, 2, 3], [1, 2, 3, 5, 6, 10], [3, 2, 1], [1, 1, 2, 2, 3], [-3, -2, -1, 0, 1], [1.0, 2.0, 3.5, 4.5],
         list(range(0, 20, 3)), [10, 11, 12, 20, 21], [True, False], [0.5, 1.5, 2.5], [5, 6, 7, 6, 5]]
result = [_item(repr(x), lambda: _mat(consecutive_groups(x))) for x in LISTS]
result.append(_item("iter([4, 5, 7, 8])", lambda: _mat(consecutive_groups(iter([4, 5, 7, 8])))))
result.append(_item("range(5)", lambda: _mat(consecutive_groups(range(5)))))
'''),
        _G("ordering_pos", ("R-positional-ordering",), r'''
CASES = [("abcdfgilmnop", "ord"), ([5, 4, 3, 10, 9], "neg"), (["a", "b", "d"], "ord"), ([1, 2, 4], "neg"), ("", "ord")]
result = [_item(repr(c), lambda: _mat(consecutive_groups(c[0], FUNCS[c[1]]))) for c in CASES]
'''),
        _G("ordering_kw", ("R-default-unchanged",), r'''
CASES = [("abcdfgilmnop", "ord"), ([5, 4, 3, 10, 9], "neg"), (["a", "b", "d"], "ord"), ([1, 2, 4], "neg"), ("", "ord")]
result = [_item(repr(c), lambda: _mat(consecutive_groups(c[0], ordering=FUNCS[c[1]]))) for c in CASES]
result.append(_item("ordering=None", lambda: _mat(consecutive_groups([1, 2, 4], ordering=None))))
'''),
        _G("step", ("R-step",), r'''
CASES = [([2, 4, 6, 10, 12], 2), ([1, 3, 5, 6, 8], 2), ([0, 2, 4, 5, 7, 9], 2), ([0, 3, 6, 7, 10], 3),
         ([0, 0.5, 1.0, 2.0, 2.5], 0.5), ([3, 4], 2), ([1, 2, 3], 1), ([5], 2), ([], 2), ([2, 4, 6, 8], 2.0),
         ([10, 20, 30, 35], 10), ([1, 2, 3, 5], 1.0)]
result = [_item(repr(c), lambda: _mat(consecutive_groups(c[0], step=c[1]))) for c in CASES]
result.append(_item("iter, step=2", lambda: _mat(consecutive_groups(iter([1, 3, 5, 8, 10]), step=2))))
'''),
        _G("negative_step", ("R-negative-step",), r'''
CASES = [([9, 8, 7, 3, 2], -1), ([10, 8, 6, 5, 3, 1], -2), ([1, 2, 3], -1), ([3, 2, 1, 0, -1], -1), ([6, 3, 0], -3),
         ([1.0, 0.5, 0.0], -0.5), ([5, 4, 4, 3], -1)]
result = [_item(repr(c), lambda: _mat(consecutive_groups(c[0], step=c[1]))) for c in CASES]
'''),
        _G("zero_step", ("R-zero-step",), r'''
def _zero(make):
    try:
        it = make()
    except BaseException as exc:
        return ["call_exc", type(exc).__name__]
    try:
        return ["iter_ok", _mat(it)]
    except BaseException as exc:
        return ["iter_exc", type(exc).__name__]


CASES = [("[1, 2, 3], 0", lambda: consecutive_groups([1, 2, 3], step=0)),
         ("[1, 1, 2], 0", lambda: consecutive_groups([1, 1, 2], step=0)),
         ("[], 0", lambda: consecutive_groups([], step=0)),
         ("[1, 2], 0.0", lambda: consecutive_groups([1, 2], step=0.0)),
         ("[1, 2], -0.0", lambda: consecutive_groups([1, 2], step=-0.0)),
         ("iter, 0", lambda: consecutive_groups(iter([1, 2]), step=0)),
         ("ordering ord, 0", lambda: consecutive_groups("abc", ord, step=0)),
         ("[1, 2], False", lambda: consecutive_groups([1, 2], step=False))]
result = [_item(label, lambda: _zero(make)) for label, make in CASES]
'''),
        _G("lazy", ("R-lazy",), r'''
def _lazy(values, *args, **kw):
    consumed = []

    def src():
        for v in values:
            consumed.append(v)
            yield v
    gen = consecutive_groups(src(), *args, **kw)
    r = {"consumed_after_call": len(consumed)}
    g1 = next(gen)
    r["group_type"] = type(g1).__name__
    r["group_is_iterator"] = iter(g1) is g1
    r["outer_is_iterator"] = iter(gen) is gen
    r["consumed_after_first"] = len(consumed)
    g2 = next(gen)
    r["g1_after_advance"] = list(g1)
    r["g2"] = list(g2)
    r["rest"] = [list(g) for g in gen]
    return r


result = [_item("default", lambda: _lazy([1, 2, 3, 5, 6, 8])),
          _item("step=1", lambda: _lazy([1, 2, 3, 5, 6, 8], step=1)),
          _item("step=2", lambda: _lazy([1, 3, 5, 6, 8, 10], step=2)),
          _item("step=-1", lambda: _lazy([9, 8, 7, 3, 2], step=-1)),
          _item("ordering", lambda: _lazy("abcfgh", ordering=ord)),
          _item("ordering positional", lambda: _lazy("abcfgh", ord))]
'''),
        _G("step_ordering", ("unconstrained",), r'''
result = [_item("acegh ord step=2", lambda: _mat(consecutive_groups("acegh", ordering=ord, step=2))),
          _item("acegh ord positional step=2", lambda: _mat(consecutive_groups("acegh", ord, step=2))),
          _item("neg step=1", lambda: _mat(consecutive_groups([5, 4, 3, 1], ordering=_neg, step=1))),
          _item("neg step=-1", lambda: _mat(consecutive_groups([1, 2, 3, 5], ordering=_neg, step=-1))),
          _item("ord step=3", lambda: _mat(consecutive_groups("adgjkn", ordering=ord, step=3)))]
'''),
    ),
}


def dx_groups(task_id: str) -> dict[str, DXGroup]:
    if task_id not in DX_GROUPS:
        raise SystemExit(f"{task_id}: no differential-execution probe is defined (CMA-v2 §6 covers CS-01 to CS-04)")
    return {g.gid: g for g in DX_GROUPS[task_id]}


def dx_snippet(task_id: str, gid: str) -> str:
    """The full snippet of one group, as ``tc_sandbox.run_python`` runs it: the common helper, the task's prelude, the
    group's body (which assigns ``result``)."""
    return DX_COMMON + DX_PRELUDE[task_id] + dx_groups(task_id)[gid].body


def dx_item_digest(item: Any) -> str:
    """The digest of one observed item: sha256 of its canonical JSON, first :data:`DX_DIGEST_HEX` hex digits. The
    generated test module computes the same (``_digest``)."""
    text = json.dumps(item, sort_keys=True, ensure_ascii=True, allow_nan=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:DX_DIGEST_HEX]


_DX_MODULE = '''"""Differential-execution probe of {task} ({mode} mode), generated by scripts/mutation_probe.py ({generator}).

Each test runs one probe group's snippet through tc_sandbox.run_python and reduces its items to short digests. In record
mode every test fails on purpose and reports the digests in its message; in compare mode a test passes when every digest
equals the one recorded on the reference."""

import hashlib
import json

import pytest
import tc_sandbox

MODE = {mode!r}
TIMEOUT = {timeout!r}
MAX_ITEMS = {max_items!r}
DIGEST = {digest!r}
SNIPPETS = {snippets!r}
EXPECTED = {expected!r}


def _digest(item):
    text = json.dumps(item, sort_keys=True, ensure_ascii=True, allow_nan=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:DIGEST]


def _observe(gid):
    res = tc_sandbox.run_python(SNIPPETS[gid], timeout=TIMEOUT)
    if not res.ok:
        return None, "call:" + str(res.error_type)
    if not isinstance(res.value, list) or len(res.value) > MAX_ITEMS:
        return None, "shape"
    return [_digest(item) for item in res.value], None


def _check(gid):
    digests, error = _observe(gid)
    if MODE == "record":
        body = "ERR:" + error if error else "".join(digests)
        pytest.fail("DXREC1|%s|%d|%s|END" % (gid, len(digests or []), body), pytrace=False)
    want = EXPECTED[gid]
    if error is not None:
        pytest.fail("DXDIFF1|%s|%s|%d||END" % (gid, error, len(want)), pytrace=False)
    n = max(len(want), len(digests))
    diff = [k for k in range(n) if k >= len(want) or k >= len(digests) or want[k] != digests[k]]
    if diff:
        pytest.fail("DXDIFF1|%s|items|%d|%s|END" % (gid, len(diff), ",".join(str(k) for k in diff[:20])), pytrace=False)
'''


def dx_module(task_id: str, mode: str, gids: list[str], expected: dict[str, list[str]] | None = None) -> str:
    """The pytest module of the probe (``mode`` ``record`` or ``compare``; compare needs R's digests per group)."""
    if mode not in ("record", "compare"):
        raise ValueError(f"unknown DX mode {mode!r}")
    if mode == "compare" and (expected is None or set(gids) - set(expected)):
        raise ValueError("compare mode needs the reference's digests of every group")
    snippets = {g: dx_snippet(task_id, g) for g in gids}
    text = _DX_MODULE.format(task=task_id, mode=mode, generator=DX_GENERATOR, timeout=DX_TIMEOUT_S,
                             max_items=DX_MAX_ITEMS, digest=DX_DIGEST_HEX, snippets=snippets,
                             expected={g: expected[g] for g in gids} if expected else {})
    tests = "".join(f"\n\ndef test_g_{g}():\n    _check({g!r})\n" for g in gids)
    return text + tests


def dx_check_id(gid: str) -> str:
    return f"{DX_FILE}::test_g_{gid}"


def dx_spec(task_id: str, gids: list[str], module_text: str) -> VerifierSpec:
    """The in-memory, process-separated verifier spec of a generated probe module (one check per group)."""
    tags = dx_groups(task_id)
    return VerifierSpec(verifier_id=DX_VERIFIER, task_id=task_id, condition=VerifierCondition.reference_check,
                        isolation=Isolation.process_separated, test_dir="tests",
                        checks=[CheckSpec(check_id=dx_check_id(g), requirement_ids=list(tags[g].tags)) for g in gids],
                        content_sha256=hashlib.sha256(module_text.encode("utf-8")).hexdigest())


def write_dx(root: Path, task_id: str, mode: str, gids: list[str],
             expected: dict[str, list[str]] | None = None) -> tuple[Path, VerifierSpec]:
    """Write the probe module to ``root/<mode>/tests/test_dx.py``; returns the directory to grade it from (the
    ``task_dir`` of ``verify_candidate``) and its spec."""
    text = dx_module(task_id, mode, gids, expected)
    tdir = root / mode
    (tdir / "tests").mkdir(parents=True, exist_ok=True)
    (tdir / "tests" / DX_FILE).write_text(text, encoding="utf-8")
    return tdir, dx_spec(task_id, gids, text)


_DXREC = re.compile(r"DXREC1\|([a-z0-9_]+)\|(\d+)\|([^|]*)\|END")
_DXDIFF = re.compile(r"DXDIFF1\|([a-z0-9_]+)\|([^|]*)\|(\d+)\|([0-9,]*)\|END")


def _gid(check_id: str) -> str | None:
    prefix = f"{DX_FILE}::test_g_"
    return check_id[len(prefix):] if check_id.startswith(prefix) else None


def parse_dx_record(checks: list[Any]) -> dict[str, dict[str, Any]]:
    """Per group, from a record-mode grading's checks: ``digests`` (a list) and ``error`` (None, a call-level error such
    as ``call:ImportError``, or why no record was found)."""
    out: dict[str, dict[str, Any]] = {}
    for c in checks:
        gid = _gid(c.check_id)
        if gid is None:
            continue
        m = _DXREC.search(c.message or "")
        if m is None or m.group(1) != gid:
            out[gid] = {"digests": None, "error": f"no record ({c.status})"}
            continue
        n, body = int(m.group(2)), m.group(3)
        if body.startswith("ERR:"):
            out[gid] = {"digests": None, "error": body[4:]}
        elif len(body) != n * DX_DIGEST_HEX:
            out[gid] = {"digests": None, "error": "record truncated"}
        else:
            out[gid] = {"digests": [body[k:k + DX_DIGEST_HEX] for k in range(0, len(body), DX_DIGEST_HEX)], "error": None}
    return out


def parse_dx_compare(checks: list[Any]) -> dict[str, dict[str, Any]]:
    """Per group, from a compare-mode grading's checks: ``status`` (``same``, ``diff`` or ``Z`` for a check that did
    not run to a verdict), and for a difference the number of differing items, the first indices and a call-level
    error, if any."""
    out: dict[str, dict[str, Any]] = {}
    for c in checks:
        gid = _gid(c.check_id)
        if gid is None:
            continue
        if c.status == "passed":
            out[gid] = {"status": "same"}
            continue
        m = _DXDIFF.search(c.message or "") if c.status == "failed" else None
        if m is None or m.group(1) != gid:
            out[gid] = {"status": "Z", "note": c.status}
            continue
        kind, n, first = m.group(2), int(m.group(3)), m.group(4)
        out[gid] = {"status": "diff", "n_diff": n, "first": [int(x) for x in first.split(",") if x],
                    "error": None if kind == "items" else kind}
    return out


# ---------------------------------------------------------------------------
# The CMA-v2 population (§5): rows, V, SP, CR, GM
# ---------------------------------------------------------------------------

FAMILIES = ("ref", "pre", "noop", "v", "sp", "cr", "gm")
CORE_FAMILIES = ("ref", "pre", "noop", "v", "sp", "cr")
ROW_FAMILIES = ("ref", "pre", "noop")
PILOT_IDS = ("mut-9b41c9b92185", "mut-0ce8b87835d4", "mut-6f3f3d54b081", "mut-9030bdfc2a35", "mut-d32a56092e35",
             "mut-1430e5de7aa4", "mut-c279072bca2b", "mut-40f84604b62c")  # the CS-02 pilot (CMA-v2 §5.5)
POPULATION_SCHEMA = "tracecontract/cma-v2-population/1"


@dataclass
class Item:
    """One graded candidate of the population and its attributes (``attrs``, as ``population/<t>.json`` lists them)."""

    item_id: str
    family: str
    candidate: Candidate
    attrs: dict[str, Any]


def _diff_attrs(path: str, ref_text: str, source: str) -> dict[str, Any]:
    """Where and how ``source`` differs from R's text: R's changed lines (first, last), the first hunk's text before and
    after (each at most 200 characters) and the unified diff (at most 4,000 characters)."""
    a, b = ref_text.split("\n"), source.split("\n")
    ops = [op for op in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes() if op[0] != "equal"]
    first = min((i1 for _, i1, _, _, _ in ops), default=0) + 1
    last = max((max(i2, i1 + 1) for _, i1, i2, _, _ in ops), default=0)
    before = "\n".join(a[ops[0][1]:ops[0][2]]) if ops else ""
    after = "\n".join(b[ops[0][3]:ops[0][4]]) if ops else ""
    diff = "\n".join(difflib.unified_diff(a, b, f"R/{path}", f"item/{path}", n=1, lineterm=""))
    return {"path": path, "lineno": first, "end_lineno": last, "before": before[:200], "after": after[:200],
            "diff": diff[:4000]}


def requirement_classes(tdir: Path, task_id: str) -> dict[str, str]:
    """Each reference requirement's class: ``explicit`` (introduced at the first request) or ``correction``."""
    ref = json.loads((tdir / "contracts" / "reference.json").read_text(encoding="utf-8"))
    first = f"{task_id}-session/L000001.00"
    return {r["req_id"]: ("explicit" if r["introduced_at"] == first else "correction") for r in ref["requirements"]}


def _candidate_for(ms: MutantSet, item_id: str, path: str, source: str, produced_by: str, desc: str) -> Candidate:
    f = ms.files[path]
    section = file_section(path, f["base"], f["base_mode"], source.encode("utf-8"), f["mode"])
    patch = replace_section(ms.reference.patch, path, section)
    return Candidate(candidate_id=item_id, task_id=ms.task_id, origin=CandidateOrigin.constructed_near_miss,
                     split=Split.eval, patch=patch, patch_sha256=sha256_text(patch), produced_by=produced_by,
                     description=desc[:500])


@dataclass
class _Src:
    path: str
    source: str


def build_population(tdir: Path, base_dir: Path) -> tuple[list[Item], dict[str, Any]]:
    """Every graded item of a controlled task (CMA-v2 §5), deterministic, in family order (rows, V, SP, CR, GM), and
    the generators' drop counts. Each mutated item's patch is checked to stage exactly its source on the base."""
    m = controlled_task(tdir)
    t = m.task_id
    ref = reference_candidate(tdir, m)
    ms = generate_from(t, ref, base_dir)
    rcls = requirement_classes(tdir, t)
    cands = {c.candidate_id: c for c in (load(tdir / p, Candidate) for p in m.candidates)}
    pre = pre_candidate(tdir, m)
    noop = cands.get(f"{t}-noop-eval")
    if noop is None:
        raise SystemExit(f"{t}: no {t}-noop-eval candidate")
    items: list[Item] = [Item(c.candidate_id, fam, c, {"id": c.candidate_id, "family": fam,
                                                    "patch_sha256": c.patch_sha256, "origin": c.origin.value})
                         for fam, c in (("ref", ref), ("pre", pre), ("noop", noop))]
    keys: dict[tuple[str, str], list[str]] = {}  # (path, normalised tree) -> ids, across families
    mutated: list[tuple[Item, str, str]] = []

    def add(item_id: str, family: str, path: str, source: str, produced_by: str, desc: str,
            attrs: dict[str, Any]) -> None:
        ref_text = ms.files[path]["ref"].decode("utf-8")
        cand = _candidate_for(ms, item_id, path, source, produced_by, desc)
        a = {"id": item_id, "family": family, **attrs, **_diff_attrs(path, ref_text, source),
             "patch_sha256": cand.patch_sha256, "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
             "pilot": item_id in PILOT_IDS}
        it = Item(item_id, family, cand, a)
        items.append(it)
        mutated.append((it, path, source))
        keys.setdefault((path, normalise(source)), []).append(item_id)

    dx = dx_groups(t)
    for p in HAND.get(t, ()):
        ref_text = ms.files[p.path]["ref"].decode("utf-8")
        source = apply_edits(ref_text, p.edits)
        if normalise(source) == normalise(ref_text):
            raise SystemExit(f"{p.pid}: its normalised tree is R's")
        if p.family == "v":
            unknown = [g for g in p.triggers if g not in dx]
            if unknown:
                raise SystemExit(f"{p.pid}: trigger groups {unknown} are not probe groups of {t}")
            tclass = "property" if p.target.startswith("P-") else rcls.get(p.target)
            if tclass is None:
                raise SystemExit(f"{p.pid}: target {p.target} is neither a reference requirement nor a P-* property")
            attrs = {"target": p.target, "target_class": tclass, "triggers": list(p.triggers),
                     "expected": p.expected, "property_origin": p.origin}
        else:
            attrs = {"free": p.free}
        add(p.pid, p.family, p.path, source, GENERATOR_HAND, f"{p.family} {p.pid}", attrs)
    drops: dict[str, Any] = {"gm": {r: ms.dropped.get(r, 0) for r in DROP_REASONS}}
    if t in CR_TASKS:
        reverts, cr_drop, skipped = generate_cr(t, ref, pre, base_dir)
        drops["cr"] = {**{r: cr_drop.get(r, 0) for r in CR_DROP_REASONS}, "files_absent_in_pre": skipped}
        for r in reverts:
            add(r.mutant_id, "cr", r.path, r.source, GENERATOR_CR, f"cr {r.kind} {r.index} {r.name}".strip(),
                {"kind": r.kind, "index": r.index, "name": r.name, "r_lines": list(r.r_lines),
                 "p_lines": list(r.p_lines)})
    for x in ms.mutants:
        add(x.mutant_id, "gm", x.path, x.source, GENERATOR,
            f"{x.operator} at {x.path}:{x.lineno} ({x.scope or 'module'}): {x.before[:80]!r} -> {x.after[:80]!r}",
            {"operator": x.operator, "scope": x.scope})
        items[-1].attrs.update(lineno=x.lineno, end_lineno=x.end_lineno, before=x.before[:200], after=x.after[:200])
    seen_ids: set[str] = set()
    for it, path, source in mutated:
        if it.item_id in seen_ids:
            raise SystemExit(f"{t}: the id {it.item_id} occurs twice")
        seen_ids.add(it.item_id)
        same = keys[(path, normalise(source))]
        it.attrs["also"] = sorted(x for x in same if x != it.item_id)
        problem = check_patch(ms, _Src(path, source), it.candidate.patch)  # type: ignore[arg-type]
        if problem:
            raise SystemExit(f"{it.item_id}: its patch does not stage it: {problem}")
    return items, drops


def population_record(task_id: str, items: list[Item], drops: dict[str, Any], ref: Candidate) -> dict[str, Any]:
    return {"schema": POPULATION_SCHEMA, "task_id": task_id,
            "generators": {"gm": GENERATOR, "cr": GENERATOR_CR, "hand": GENERATOR_HAND, "dx": DX_GENERATOR},
            "reference": ref.candidate_id, "reference_patch_sha256": ref.patch_sha256,
            "counts": dict(Counter(it.family for it in items)), "drops": drops,
            "dx_groups": [{"gid": g.gid, "tags": list(g.tags)} for g in DX_GROUPS.get(task_id, ())],
            "items": [it.attrs for it in items]}


def population_index(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Per task, the sorted (id, family, patch_sha256) triples, and the sha256 of that canonical listing."""
    tasks = {t: sorted([a["id"], a["family"], a["patch_sha256"]] for a in rec["items"] if "patch_sha256" in a)
             for t, rec in sorted(records.items())}
    rows = {t: sorted(a["id"] for a in rec["items"] if a["family"] in ROW_FAMILIES) for t, rec in sorted(records.items())}
    body = {"tasks": tasks, "rows": rows}
    return {**body, "sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}


# ---------------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------------

# Graders in report order: verifier id -> short name. The label sources are never evaluated conditions.
GRADERS = {"repo_tests": "B1", "initial_plain": "C1", "initial_audited": "C2", "full_plain": "C3",
           "full_audited": "C4", "llm_freeform": "B2", "diff_derived": "B3", "reference_check": "RC",
           "regression_norm": "RN", "independent_label": "IL", "differential_execution": "DX"}
LABEL_SOURCES = ("reference_check", "regression_norm", "independent_label")
CELL = {"pass": ".", "task_failure": "K", "timeout": "T", "verifier_error": "E", "environment_failure": "E",
        "unresolved": "U", "not_run": "-"}


def _load_script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"tc_script_{name}", REPO / "scripts" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def code_revision() -> str:
    try:
        rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True,
                             check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO, capture_output=True,
                               text=True, check=False).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return rev + ("+dirty" if dirty else "")


def frozen_graders(tdir: Path) -> list[VerifierSpec]:
    """Every verifier of ``task.json`` and ``verifiers_extra.json``, each frozen and unchanged since freezing."""
    from tracecontract.evaluate import load_task
    from tracecontract.verifier import check_frozen

    _, specs, _ = load_task(tdir, extra=True)
    for s in specs:
        if not s.frozen:
            raise SystemExit(f"{s.verifier_id} is not frozen; the probe grades frozen verifiers only")
        try:
            check_frozen(s, tdir)
        except ValueError as exc:
            raise SystemExit(f"refused: {exc}") from None
    order = list(GRADERS)
    return sorted(specs, key=lambda s: order.index(s.verifier_id) if s.verifier_id in order else len(order))


def _labeler_status(tdir: Path) -> str | None:
    """The independent labeler's usability status (``verifiers/independent_label/status.json``), if recorded."""
    try:
        return json.loads((tdir / "verifiers" / "independent_label" / "status.json").read_text(encoding="utf-8"))["status"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def pair_record(cand: Candidate, kind: str, spec: VerifierSpec, res: VerificationResult | None, *, note: str = "",
                wall_cap: float | None = None) -> dict[str, Any]:
    rec: dict[str, Any] = {"candidate_id": cand.candidate_id, "kind": kind, "grader": spec.verifier_id,
                           "short": GRADERS.get(spec.verifier_id, spec.verifier_id),
                           "role": "label_source" if spec.verifier_id in LABEL_SOURCES else "verifier",
                           "condition": spec.condition.value, "n_checks": len(spec.checks)}
    if res is None:
        rec.update(outcome="not_run", note=note)
        return rec
    failed = [c.check_id for c in res.checks if c.status != "passed"]
    req_of = {c.check_id: c.requirement_ids for c in spec.checks}
    rec.update(outcome=res.outcome.value, reward=res.reward, n_failed=len(failed), failed_checks=failed[:20],
               failed_requirements=sorted({r for f in failed for r in req_of.get(f, [])}),
               wall_s=round(res.wall_s, 3), started_at=res.started_at, finished_at=res.finished_at,
               diagnostics=[d[:300] for d in res.diagnostics[:3]], log_sha256=res.log_sha256)
    if wall_cap is not None:
        rec["wall_cap_s"] = round(wall_cap, 1)
    return rec


def derive_labels(results: dict[str, VerificationResult], refcheck: VerifierSpec, labels_mod: Any, *,
                  norm: bool = True) -> dict[str, Any]:
    """D19's label (reference checks + regression norm, natural rule: a mutant has no construction intent) and the
    independent labeler's, from one grade each; None where a needed grade is missing (``norm``: the task has a
    regression norm, so D19 needs its grade)."""
    from tracecontract.analysis import independent_label

    out: dict[str, Any] = {"d19": None, "d19_violated": None, "d19_why": None, "independent": None}
    rc, rn, il = (results.get(g) for g in LABEL_SOURCES)
    if rc is not None and (rn is not None or not norm):
        req_of = {c.check_id: c.requirement_ids for c in refcheck.checks}
        inputs = labels_mod.one_repeat(rc, rn, req_of)["inputs"]
        value, violated, why = labels_mod.d19(CandidateOrigin.constructed_near_miss, None, **inputs)
        out.update(d19=value, d19_violated=violated, d19_why=why)
    if il is not None:
        out["independent"] = independent_label(il.outcome.value)
    return out


def kill_matrix(rows: list[dict[str, Any]], graders: list[str]) -> str:
    """A text table: one row per graded candidate, one column per grader (``K`` killed = task failure, ``.`` passed,
    ``T`` timeout, ``E`` verifier or environment error, ``U`` unresolved, ``-`` not run), then the two labels."""
    shorts = [GRADERS.get(g, g) for g in graders]
    head = f"{'candidate':18s} {'operator':16s} {'line':>5s}  " + " ".join(f"{s:>2s}" for s in shorts) + "  D19       IL"
    lines = [head, "-" * len(head)]
    for r in rows:
        cells = " ".join(f"{CELL.get(r['outcomes'].get(g, 'not_run'), '?'):>2s}" for g in graders)
        lines.append(f"{r['candidate_id'][:18]:18s} {r.get('operator', '-'):16s} {r.get('lineno', ''):>5}  {cells}  "
                     f"{(r['labels'].get('d19') or '-'):9s} {r['labels'].get('independent') or '-'}")
    return "\n".join(lines)


def kill_sets(rows: list[dict[str, Any]], graders: list[str]) -> dict[str, Any]:
    """Which graders kill (task failure) each mutant; the mutants only one grader kills (``unique_kills``, among all
    graders and among the verifiers alone) and those no grader kills (``survived_all``: candidates for equivalence)."""
    verifiers = [g for g in graders if g not in LABEL_SOURCES]
    sets = {r["candidate_id"]: [g for g in graders if r["outcomes"].get(g) == "task_failure"] for r in rows}
    unique = {g: sorted(c for c, ks in sets.items() if ks == [g]) for g in graders}
    unique_v = {g: sorted(c for c, ks in sets.items() if [k for k in ks if k in verifiers] == [g]) for g in verifiers}
    return {"by_mutant": sets, "unique_kills": {g: v for g, v in unique.items() if v},
            "unique_kills_among_verifiers": {g: v for g, v in unique_v.items() if v},
            "survived_all": sorted(c for c, ks in sets.items() if not ks)}


def grader_summary(rows: list[dict[str, Any]], graders: list[str]) -> dict[str, Any]:
    """Per grader over the graded mutants: kills (task failure), passes, other outcomes, and the passes on mutants a
    labeling calls invalid (false accepts against that labeling) and the kills of mutants it calls valid."""
    out: dict[str, Any] = {}
    for g in graders:
        graded = [r for r in rows if r["outcomes"].get(g, "not_run") != "not_run"]
        oc = Counter(r["outcomes"][g] for r in graded)
        d = {"graded": len(graded), "killed": oc.get("task_failure", 0), "passed": oc.get("pass", 0),
             "other": len(graded) - oc.get("task_failure", 0) - oc.get("pass", 0)}
        for lab in ("d19", "independent"):
            inv = [r for r in graded if r["labels"].get(lab) == "invalid"]
            val = [r for r in graded if r["labels"].get(lab) == "valid"]
            d[f"{lab}_invalid"] = len(inv)
            d[f"{lab}_invalid_passed"] = sum(r["outcomes"][g] == "pass" for r in inv)
            d[f"{lab}_valid"] = len(val)
            d[f"{lab}_valid_killed"] = sum(r["outcomes"][g] == "task_failure" for r in val)
        out[g] = d
    return out


def grade(tdir: Path, base_dir: Path, out: Path, *, max_mutants: int, seed: str, workers: int, budget_s: float,
          pair_wall_s: float, include_reference: bool, selection: str = "stratified") -> dict[str, Any]:
    from tracecontract.cli import CACHE
    from tracecontract.sandbox.docker_runner import (
        HARNESS_VERSION,
        Limits,
        build_env_image,
        verify_candidate,
    )
    from tracecontract.tasks import verify_snapshot

    m = controlled_task(tdir)
    labels_mod = _load_script("propose_labels")
    if not verify_snapshot(tdir, base_dir.parent):
        raise SystemExit(f"base snapshot missing or modified at {base_dir}")
    graders = frozen_graders(tdir)
    refcheck = next((s for s in graders if s.verifier_id == "reference_check"), None)
    if refcheck is None:
        raise SystemExit(f"{m.task_id}: no reference_check verifier; D19 cannot be derived")
    t_gen = time.monotonic()
    ms = generate(tdir, base_dir)
    chosen = select_mutants(ms.mutants, max_mutants, seed, selection)
    cands: list[tuple[str, Candidate, Mutant | None]] = []
    for x in chosen:
        cand = ms.candidate(x)
        problem = check_patch(ms, x, cand.patch)
        if problem:
            raise SystemExit(f"{x.mutant_id}: its patch does not stage the mutant: {problem}")
        cands.append(("mutant", cand, x))
    gen_s = time.monotonic() - t_gen
    out.mkdir(parents=True, exist_ok=True)
    (out / "mutants.json").write_text(json.dumps({**ms.report(), "operators": OPERATOR_RULES,
                                                  "mutants": [x.summary() for x in ms.mutants]}, indent=2) + "\n")
    (out / "selected.json").write_text(json.dumps({"seed": seed, "selection": selection, "max_mutants": max_mutants,
                                                   "mutants": [
        {**x.summary(), "patch_sha256": c.patch_sha256, "patch": c.patch} for _, c, x in cands]}, indent=2) + "\n")
    if include_reference:
        cands.insert(0, ("reference", ms.reference, None))
    tag, image_id = build_env_image(m.env_requirements, CACHE / "images")

    t0 = time.monotonic()
    deadline = t0 + budget_s
    reg_spec = None
    reg_record: dict[str, Any] = {"overlay": None}
    if (tdir / OVERLAY).is_dir():
        t_rn = time.monotonic()
        reg_spec, reg_record = labels_mod.regression_spec(tdir, m, tag, ms.reference, base=base_dir, repeats=1)
        reg_record = {"overlay": OVERLAY, "setup_wall_s": round(time.monotonic() - t_rn, 3), **reg_record}
    specs = graders + ([reg_spec] if reg_spec is not None else [])
    order = list(GRADERS)
    specs.sort(key=lambda s: order.index(s.verifier_id) if s.verifier_id in order else len(order))
    results_path = out / "results.jsonl"
    results_path.write_text("")
    lock = threading.Lock()
    graded: dict[tuple[str, str], VerificationResult] = {}
    records: list[dict[str, Any]] = []

    def run(kind: str, cand: Candidate, spec: VerifierSpec) -> None:
        left = deadline - time.monotonic()
        if left < 30:
            rec = pair_record(cand, kind, spec, None, note=f"budget of {budget_s:.0f} s spent")
        else:
            cap = min(pair_wall_s, left)
            try:
                res = verify_candidate(image=tag, base_dir=base_dir, spec=spec, task_dir=tdir, candidate=cand,
                                       run_id="mutation-probe", repeats=1, candidate_pythonpath=m.candidate_pythonpath,
                                       repo_test_args=m.repo_test_args, limits=Limits(wall_s=cap), log_dir=out / "logs")
            except Exception as exc:  # noqa: BLE001 - one pair's harness failure is recorded, the others still run
                rec = pair_record(cand, kind, spec, None, note=f"harness exception: {type(exc).__name__}: {exc}"[:500])
            else:
                rec = pair_record(cand, kind, spec, res, wall_cap=cap if cap < pair_wall_s else None)
                with lock:
                    graded[(cand.candidate_id, spec.verifier_id)] = res
        with lock:
            records.append(rec)
            with results_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
            print(f"{rec['candidate_id']:18s} {rec['short']:3s} {rec['outcome']:20s} {rec.get('wall_s', 0):7.1f} s",
                  flush=True)

    jobs = [(kind, cand, spec) for kind, cand, _ in cands for spec in specs]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for f in [pool.submit(run, *j) for j in jobs]:
            f.result()
    total_s = time.monotonic() - t0

    gids = [s.verifier_id for s in specs]
    rows = []
    for kind, cand, x in cands:
        res = {g: graded[(cand.candidate_id, g)] for g in gids if (cand.candidate_id, g) in graded}
        row: dict[str, Any] = {"candidate_id": cand.candidate_id, "kind": kind,
                               "outcomes": {g: (res[g].outcome.value if g in res else "not_run") for g in gids},
                               "labels": derive_labels(res, refcheck, labels_mod, norm=reg_spec is not None)}
        if x is not None:
            row.update(operator=x.operator, path=x.path, lineno=x.lineno, scope=x.scope, before=x.before[:200],
                       after=x.after[:200])
        rows.append(row)
    walls = [r["wall_s"] for r in records if "wall_s" in r]
    per_grader = {g: [r["wall_s"] for r in records if r["grader"] == g and "wall_s" in r] for g in gids}
    mrows = [r for r in rows if r["kind"] == "mutant"]
    summary = {
        "task_id": m.task_id, "generator": GENERATOR, "created_at": now(), "code_revision": code_revision(),
        "probe_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "harness_version": HARNESS_VERSION, "image": {"tag": tag, "id": image_id}, "base_dir": str(base_dir),
        "seed": seed, "selection": selection, "max_mutants": max_mutants, "workers": workers, "budget_s": budget_s,
        "pair_wall_s": pair_wall_s, "repeats": 1, "host_cpus": os.cpu_count(), "generation_wall_s": round(gen_s, 2),
        "mutants": ms.report(), "independent_label_status": _labeler_status(tdir),
        "graders": [{"verifier_id": s.verifier_id, "short": GRADERS.get(s.verifier_id), "condition": s.condition.value,
                     "isolation": s.isolation.value, "n_checks": len(s.checks)} for s in specs],
        "regression_norm": reg_record,
        "timing": {"grading_wall_s": round(total_s, 2), "pairs_graded": len(walls),
                   "pairs_not_run": sum(r["outcome"] == "not_run" for r in records),
                   "sum_pair_wall_s": round(sum(walls), 2),
                   "mean_pair_wall_s": round(statistics.mean(walls), 2) if walls else None,
                   "median_pair_wall_s": round(statistics.median(walls), 2) if walls else None,
                   "per_grader_median_s": {g: round(statistics.median(v), 2) for g, v in per_grader.items() if v},
                   "stopped_by_budget": any(r["outcome"] == "not_run" for r in records)},
        "rows": rows, "per_grader": grader_summary(mrows, gids), "kills": kill_sets(mrows, gids),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=False) + "\n")
    matrix = kill_matrix(rows, gids)
    (out / "kill_matrix.txt").write_text(matrix + "\n")
    print(matrix)
    return summary


# ---------------------------------------------------------------------------
# CMA-v2 outcome coding (§3.3, §6, §7.2, §7.4), shared with scripts/mutation_audit_analysis.py
# ---------------------------------------------------------------------------

SOURCES = ("B1u", "B1a", "C1", "C2", "C3", "C4", "B2", "RC", "RN", "IL")  # S_t of §7.4
SIBLINGS: dict[str, set[str]] = {
    "B1": {"B1", "B1u", "B1a", "RN"}, "B1u": {"B1u", "RN"}, "RN": {"B1u", "RN"}, "B1a": {"B1a"},
    "C1": {"C1", "C2"}, "C2": {"C1", "C2"}, "C3": {"C3", "C4"}, "C4": {"C3", "C4"}, "B2": {"B2"},
    "RC": {"RC", "IL"}, "IL": {"IL", "RC"}, "D19": {"RC", "RN", "B1u", "IL"},
}
ACCEPT_OUTCOMES = ("pass",)
REJECT_OUTCOMES = ("task_failure", "timeout", "verifier_error")
INFRA_OUTCOMES = ("environment_failure",)
CLASSES = ("U", "I", "E_diff", "E_same", "W", "X")


def verdict(outcome: str | None) -> str:
    """A (accept), R (reject) or Z (undecided) of one repeat's outcome (§7.2)."""
    if outcome in ACCEPT_OUTCOMES:
        return "A"
    if outcome in REJECT_OUTCOMES:
        return "R"
    return "Z"


def stable(verdicts: list[str]) -> str:
    """A if every graded repeat is A, R if every one is R, else Z (also with no repeat)."""
    if verdicts and all(v == "A" for v in verdicts):
        return "A"
    if verdicts and all(v == "R" for v in verdicts):
        return "R"
    return "Z"


def b1_parts(outcome: str | None, failed: list[str] | set[str], upstream: set[str]) -> dict[str, str]:
    """B1u and B1a of one B1 repeat (§3.3): ``failed`` are B1's checks that did not pass (``missing`` included)."""
    if outcome == "pass":
        return {"B1u": "A", "B1a": "A"}
    if outcome != "task_failure":
        return {"B1u": "Z", "B1a": "Z"}
    ids = set(failed)
    return {"B1u": "R" if ids & upstream else "A", "B1a": "R" if ids - upstream else "A"}


def dx_stable(statuses: list[str]) -> str:
    """A probe group's stable status over the repeats: diff, same, or Z."""
    if statuses and all(s == "diff" for s in statuses):
        return "diff"
    if statuses and all(s == "same" for s in statuses):
        return "same"
    return "Z"


def dx_status(groups: dict[str, str]) -> str:
    """dx(m) from the usable groups' stable statuses (§6): diff if one is diff, same if all are same, else Z."""
    if any(s == "diff" for s in groups.values()):
        return "diff"
    if groups and all(s == "same" for s in groups.values()):
        return "same"
    return "Z"


def classify(cells: dict[str, str], dx: str) -> str:
    """The class of §7.4 from the gated sources' stable verdicts (``cells``) and dx(m).

    The plan lists X, U, I, E_diff, E_same and W; its U and I overlap W where dx = same. The reading used here gives W
    precedence there, so U and I are the classes of an item that DX shows to differ from R."""
    if sum(v == "Z" for v in cells.values()) > 2 or dx == "Z":
        return "X"
    rejected = any(v == "R" for v in cells.values())
    accepted = any(v == "A" for v in cells.values())
    if dx == "same":
        return "W" if rejected else "E_same"
    if not rejected:
        return "E_diff"
    return "I" if accepted else "U"


def last_attempts(records: list[dict[str, Any]]) -> dict[tuple[str, str, int], dict[str, Any]]:
    """The last attempt of each (candidate, grader, repeat)."""
    out: dict[tuple[str, str, int], dict[str, Any]] = {}
    for r in records:
        key = (r["candidate_id"], r["grader"], int(r["repeat"]))
        if key not in out or int(r.get("attempt", 1)) >= int(out[key].get("attempt", 1)):
            out[key] = r
    return out


def source_verdicts(records: list[dict[str, Any]]) -> dict[tuple[str, str], list[str]]:
    """(candidate, source) -> its verdict in each repeat, in repeat order; B1's records also give B1u and B1a."""
    out: dict[tuple[str, str], list[tuple[int, str]]] = {}
    for (cid, _g, rep), r in sorted(last_attempts(records).items(), key=lambda kv: kv[0][2]):
        short = r["short"]
        out.setdefault((cid, short), []).append((rep, verdict(r["outcome"])))
        if short == "B1":
            parts = r.get("b1_parts") or {"B1u": "Z", "B1a": "Z"}
            for p in ("B1u", "B1a"):
                out.setdefault((cid, p), []).append((rep, parts[p]))
    return {k: [v for _, v in sorted(vs)] for k, vs in out.items()}


def dx_verdicts(records: list[dict[str, Any]], usable: list[str]) -> dict[str, dict[str, list[str]]]:
    """candidate -> probe group -> its status in each repeat (a group the record lacks is Z)."""
    out: dict[str, dict[str, list[tuple[int, str]]]] = {}
    for (cid, g, rep), r in last_attempts(records).items():
        if g != DX_VERIFIER:
            continue
        groups = r.get("dx") or {}
        for gid in usable:
            out.setdefault(cid, {}).setdefault(gid, []).append((rep, (groups.get(gid) or {}).get("status", "Z")))
    return {c: {g: [s for _, s in sorted(v)] for g, v in d.items()} for c, d in out.items()}


def gated_sources(sv: dict[tuple[str, str], list[str]], ref_id: str) -> set[str]:
    """The sources whose stable verdict on the reference row is A (§3.2)."""
    return {s for s in (*SOURCES, "B1") if stable(sv.get((ref_id, s), [])) == "A"}


def item_class(cid: str, sv: dict[tuple[str, str], list[str]], dxv: dict[str, dict[str, list[str]]],
               gated: set[str], usable: list[str]) -> tuple[str, dict[str, str], str]:
    """(class, gated stable cells, dx) of one item."""
    cells = {s: stable(sv.get((cid, s), [])) for s in SOURCES if s in gated}
    groups = dxv.get(cid, {})
    dx = dx_status({g: dx_stable(groups.get(g, [])) for g in usable})
    return classify(cells, dx), cells, dx


def select_gm_repeat2(task_id: str, gm_ids: list[str], classes: dict[str, str]) -> list[str]:
    """§7.5: every GM item of class I, E_diff, W or X in repeat 1, and a seeded 10% sample (at least 3) of U and
    E_same, in id order."""
    keep = sorted(c for c in gm_ids if classes.get(c) in ("I", "E_diff", "W", "X"))
    pool = sorted(c for c in gm_ids if classes.get(c) in ("U", "E_same"))
    k = min(len(pool), max(3, -(-len(pool) // 10)))
    sample = random.Random(f"cma-v2-u:{task_id}").sample(pool, k) if pool else []
    return sorted(set(keep) | set(sample))


def core_order(task_id: str, items: list[Item], stage: str) -> list[Item]:
    """The grading order of a stage (§7.5): the rows (REF, PRE, NOOP), then the other items in a seeded shuffle."""
    rows = [it for f in ROW_FAMILIES for it in items if it.family == f]
    rest = sorted((it for it in items if it.family not in ROW_FAMILIES), key=lambda it: it.item_id)
    random.Random(f"cma-v2:{task_id}" if stage == "core" else f"cma-v2-gm:{task_id}").shuffle(rest)
    return rows + rest


def contract_maps(tdir: Path) -> dict[str, dict[str, list[str]]]:
    """verifier id -> {contract requirement -> reference requirements}, mapper 1 (``contracts/mapping_<variant>.json``)."""
    out: dict[str, dict[str, list[str]]] = {}
    for vid, variant in (("initial_plain", "initial_only"), ("initial_audited", "initial_only"),
                         ("full_plain", "full_session"), ("full_audited", "full_session")):
        p = tdir / "contracts" / f"mapping_{variant}.json"
        if p.is_file():
            out[vid] = json.loads(p.read_text(encoding="utf-8"))["map"]
    return out


def upstream_ids(tdir: Path) -> set[str]:
    p = tdir / "verifiers" / "repo_tests" / "upstream_check_ids.json"
    return set(json.loads(p.read_text(encoding="utf-8"))["upstream_check_ids"])


def audit_record(task_id: str, item: Item, spec: VerifierSpec, res: VerificationResult | None, *, stage: str,
                 repeat: int, attempt: int, upstream: set[str], cmaps: dict[str, dict[str, list[str]]], pilot: bool,
                 note: str = "", wall_cap: float | None = None) -> dict[str, Any]:
    """One pair's record (§7.2): every non-passed check with its status, uncapped; B1's parts; DX's group results."""
    rec: dict[str, Any] = {"task_id": task_id, "candidate_id": item.item_id, "family": item.family,
                           "grader": spec.verifier_id, "short": GRADERS.get(spec.verifier_id, spec.verifier_id),
                           "stage": stage, "repeat": repeat, "attempt": attempt, "pilot": pilot,
                           "n_checks": len(spec.checks)}
    if note:
        rec["note"] = note
    if res is None:
        rec["outcome"] = "not_run"
        return rec
    failed = [[c.check_id, c.status] for c in res.checks if c.status != "passed"]
    req_of = {c.check_id: c.requirement_ids for c in spec.checks}
    reqs = sorted({r for cid, _ in failed for r in req_of.get(cid, [])})
    if spec.verifier_id in ("reference_check", "independent_label"):
        ref_reqs: list[str] | None = reqs
    elif spec.verifier_id in cmaps:
        ref_reqs = sorted({x for r in reqs for x in cmaps[spec.verifier_id].get(r, [])})
    else:
        ref_reqs = None
    rec.update(outcome=res.outcome.value, reward=res.reward, failed_checks_all=failed, failed_requirements=reqs,
               failed_reference_requirements=ref_reqs, wall_s=round(res.wall_s, 3), started_at=res.started_at,
               finished_at=res.finished_at, diagnostics=[d[:300] for d in res.diagnostics[:3]],
               log_sha256=res.log_sha256, harness_version=res.harness_version)
    if spec.verifier_id == "repo_tests":
        rec["b1_parts"] = b1_parts(res.outcome.value, [cid for cid, _ in failed], upstream)
    if spec.verifier_id == DX_VERIFIER:
        rec["dx"] = parse_dx_compare(res.checks)
    if wall_cap is not None:
        rec["wall_cap_s"] = round(wall_cap, 1)
    return rec


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _refuse_out(out: Path) -> None:
    """Refuse an output directory under ``tasks/`` or ``results/`` of this checkout or of any enclosing checkout (a
    worktree lives inside the main checkout)."""
    roots = [REPO] + [p for p in REPO.parents if (p / "pyproject.toml").is_file() and (p / "tasks").is_dir()]
    for root in roots:
        for kept in ("tasks", "results"):
            if out.is_relative_to(root / kept):
                raise SystemExit(f"--out must not be under {kept}/: the probe never writes there")


def preflight(tdir: Path, base_dir: Path, out: Path, *, pair_wall_s: float = 300.0) -> dict[str, Any]:
    """Before the lock (§12 step 5): the regression norm from 2 reference runs, and the DX probe recorded twice on R.
    A group is usable when both records agree and R raised no call-level error in it; the compare module holds the
    usable groups only."""
    from tracecontract.cli import CACHE
    from tracecontract.sandbox.docker_runner import (
        HARNESS_VERSION,
        Limits,
        build_env_image,
        verify_candidate,
    )
    from tracecontract.tasks import verify_snapshot

    m = controlled_task(tdir)
    t = m.task_id
    if (out / "prereg_lock.json").exists():
        raise SystemExit("the run directory is locked; preflight comes before the lock (CMA-v2 §12)")
    if not verify_snapshot(tdir, base_dir.parent):
        raise SystemExit(f"base snapshot missing or modified at {base_dir}")
    labels_mod = _load_script("propose_labels")
    ref = reference_candidate(tdir, m)
    tag, image_id = build_env_image(m.env_requirements, CACHE / "images")
    tout = out / t
    tout.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    rn_spec, rn_rec = labels_mod.regression_spec(tdir, m, tag, ref, base=base_dir, repeats=2)
    (tout / "rn_spec.json").write_text(json.dumps({"spec": rn_spec.model_dump(mode="json"), "record": rn_rec},
                                                  indent=1) + "\n")
    gids = [g.gid for g in DX_GROUPS[t]]
    rec_dir, rec_spec = write_dx(tout / "dx", t, "record", gids)
    runs = []
    for k in (1, 2):
        res = verify_candidate(image=tag, base_dir=base_dir, spec=rec_spec, task_dir=rec_dir, candidate=ref,
                               run_id="cma-v2-dx-record", repeats=1, candidate_pythonpath=m.candidate_pythonpath,
                               repo_test_args=m.repo_test_args, limits=Limits(wall_s=pair_wall_s),
                               log_dir=tout / "dx" / "logs" / f"record{k}")
        runs.append({"outcome": res.outcome.value, "groups": parse_dx_record(res.checks),
                     "diagnostics": [d[:300] for d in res.diagnostics[:3]], "wall_s": round(res.wall_s, 2)})
    groups: dict[str, Any] = {}
    usable: list[str] = []
    tags = dx_groups(t)
    for g in gids:
        a = runs[0]["groups"].get(g, {"digests": None, "error": "missing"})
        b = runs[1]["groups"].get(g, {"digests": None, "error": "missing"})
        ok = a["error"] is None and b["error"] is None and a["digests"] is not None and a["digests"] == b["digests"]
        groups[g] = {"tags": list(tags[g].tags), "usable": ok, "error_run1": a["error"], "error_run2": b["error"],
                     "agree": a["digests"] == b["digests"], "n_items": len(a["digests"]) if a["digests"] else None,
                     "digests": a["digests"] if ok else None}
        if ok:
            usable.append(g)
    _, cmp_spec = write_dx(tout / "dx", t, "compare", usable, {g: groups[g]["digests"] for g in usable})
    record = {"task_id": t, "generator": DX_GENERATOR, "created_at": now(),
              "record_module_sha256": rec_spec.content_sha256, "compare_module_sha256": cmp_spec.content_sha256,
              "runs": [{k: v for k, v in r.items() if k != "groups"} for r in runs], "groups": groups,
              "usable": usable}
    (tout / "dx" / "record.json").write_text(json.dumps(record, indent=1) + "\n")
    pf = {"task_id": t, "created_at": now(), "code_revision": code_revision(), "harness_version": HARNESS_VERSION,
          "image": {"tag": tag, "id": image_id}, "regression_norm": rn_rec,
          "dx": {"usable": usable, "not_usable": [g for g in gids if g not in usable],
                 "compare_module_sha256": cmp_spec.content_sha256}, "wall_s": round(time.monotonic() - t0, 1)}
    (tout / "preflight.json").write_text(json.dumps(pf, indent=1) + "\n")
    print(f"{t}: regression norm {rn_rec.get('n_checks')} checks; DX usable {len(usable)}/{len(gids)} groups"
          + (f"; NOT usable: {pf['dx']['not_usable']}" if pf["dx"]["not_usable"] else ""))
    for g in gids:
        if not groups[g]["usable"]:
            print(f"  {g}: run 1 {groups[g]['error_run1']}, run 2 {groups[g]['error_run2']}, agree {groups[g]['agree']}")
    return pf


@dataclass
class Prepared:
    image: str
    rn: VerifierSpec
    dx: VerifierSpec
    dx_dir: Path
    usable: list[str]


def load_preflight(out: Path, task_id: str) -> Prepared:
    tout = out / task_id
    try:
        pf = json.loads((tout / "preflight.json").read_text(encoding="utf-8"))
        rn = VerifierSpec.model_validate(json.loads((tout / "rn_spec.json").read_text(encoding="utf-8"))["spec"])
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"{task_id}: no usable preflight in {tout} ({type(exc).__name__}: {exc}); run `preflight`")
    usable = pf["dx"]["usable"]
    text = (tout / "dx" / "compare" / "tests" / DX_FILE).read_text(encoding="utf-8")
    spec = dx_spec(task_id, usable, text)
    if spec.content_sha256 != pf["dx"]["compare_module_sha256"]:
        raise SystemExit(f"{task_id}: the DX compare module changed after preflight")
    return Prepared(pf["image"]["tag"], rn, spec, tout / "dx" / "compare", usable)


def write_lock(out: Path, plan: Path, check_map: Path | None) -> dict[str, Any]:
    """``prereg_lock.json`` (§12 step 6): every hash the run depends on; refuses to overwrite one."""
    from tracecontract.sandbox.docker_runner import HARNESS_VERSION

    path = out / "prereg_lock.json"
    if path.exists():
        raise SystemExit(f"{path} exists; a changed lock is a deviation (CMA-v2 §14)")
    idx_path = out / "population" / "index.json"
    if not idx_path.is_file():
        raise SystemExit("no population/index.json: run `population` first")
    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    tasks: dict[str, Any] = {}
    for t in sorted(idx["tasks"]):
        tout = out / t
        if not (tout / "preflight.json").is_file():
            raise SystemExit(f"{t}: no preflight; run `preflight` for every task first")
        pf = json.loads((tout / "preflight.json").read_text(encoding="utf-8"))
        tasks[t] = {"population_file_sha256": file_sha256(out / "population" / f"{t}.json"),
                    "rn_spec_sha256": file_sha256(tout / "rn_spec.json"),
                    "dx_record_sha256": file_sha256(tout / "dx" / "record.json"),
                    "dx_compare_module_sha256": file_sha256(tout / "dx" / "compare" / "tests" / DX_FILE),
                    "dx_usable": pf["dx"]["usable"], "dx_not_usable": pf["dx"]["not_usable"], "image": pf["image"]}
    code = {}
    for rel in ("scripts/mutation_probe.py", "scripts/mutation_audit_analysis.py", "tests/test_mutation_probe.py"):
        code[rel] = file_sha256(REPO / rel) if (REPO / rel).is_file() else None
    lock = {"study": "CMA-v2", "created_at": now(), "plan": str(plan), "plan_sha256": file_sha256(plan),
            "check_map_sha256": file_sha256(check_map) if check_map else None,
            "population_index_file_sha256": file_sha256(idx_path), "population_index_sha256": idx["sha256"],
            "code_sha256": code, "code_revision": code_revision(), "harness_version": HARNESS_VERSION, "tasks": tasks}
    path.write_text(json.dumps(lock, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in lock.items() if k != "tasks"}, indent=1, sort_keys=True))
    for t, v in tasks.items():
        print(t, json.dumps({k: v[k] for k in ("population_file_sha256", "rn_spec_sha256", "dx_record_sha256",
                                                "dx_compare_module_sha256")}, sort_keys=True))
    print(f"prereg_lock.json sha256 {file_sha256(path)}")
    return lock


def _guard(deadline: float, min_free_gb: float, state: dict[str, Any]) -> str | None:
    """Why no new pair may start (§7.6), or None."""
    if state.get("stopped"):
        return state["stopped"]
    if deadline - time.monotonic() < 30:
        state["stopped"] = "the grading budget is spent"
    elif shutil.disk_usage(tempfile.gettempdir()).free < min_free_gb * 1024**3:
        state["stopped"] = f"less than {min_free_gb} GB free under {tempfile.gettempdir()}"
    elif state.get("infra_streak", 0) >= 5:
        state["stopped"] = "Docker looks unusable (5 consecutive infrastructure failures after their retries)"
    return state.get("stopped")


def run_pairs(jobs: list[tuple[Item, VerifierSpec, Path]], *, m: TaskManifest, image: str, base_dir: Path,
              out_file: Path, log_root: Path, stage: str, repeat: int, workers: int, pair_wall_s: float,
              deadline: float, min_free_gb: float, upstream: set[str], cmaps: dict[str, dict[str, list[str]]],
              pilot: bool, first_attempt: dict[tuple[str, str], int] | None = None) -> list[dict[str, Any]]:
    """Grade (item, spec, task directory) pairs, one repeat each, appending each record to ``out_file``; an
    infrastructure failure gets one immediate retry (attempt 2)."""
    from tracecontract.sandbox.docker_runner import Limits, verify_candidate

    lock = threading.Lock()
    state: dict[str, Any] = {}
    records: list[dict[str, Any]] = []
    out_file.parent.mkdir(parents=True, exist_ok=True)

    def emit(rec: dict[str, Any]) -> None:
        with lock:
            records.append(rec)
            with out_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
            print(f"r{repeat} a{rec['attempt']} {rec['candidate_id']:30s} {rec['short']:3s} {rec['outcome']:20s} "
                  f"{rec.get('wall_s', 0):7.1f} s", flush=True)

    def one(item: Item, spec: VerifierSpec, task_dir: Path) -> None:
        attempt = (first_attempt or {}).get((item.item_id, spec.verifier_id), 1)
        while True:
            with lock:
                why = _guard(deadline, min_free_gb, state)
            if why:
                emit(audit_record(m.task_id, item, spec, None, stage=stage, repeat=repeat, attempt=attempt,
                                  upstream=upstream, cmaps=cmaps, pilot=pilot, note=why))
                return
            cap = min(pair_wall_s, deadline - time.monotonic())
            try:
                res = verify_candidate(image=image, base_dir=base_dir, spec=spec, task_dir=task_dir,
                                       candidate=item.candidate, run_id="cma-v2", repeats=1,
                                       candidate_pythonpath=m.candidate_pythonpath, repo_test_args=m.repo_test_args,
                                       limits=Limits(wall_s=cap), log_dir=log_root / f"r{repeat}" / f"a{attempt}")
                rec = audit_record(m.task_id, item, spec, res, stage=stage, repeat=repeat, attempt=attempt,
                                   upstream=upstream, cmaps=cmaps, pilot=pilot,
                                   wall_cap=cap if cap < pair_wall_s else None)
            except Exception as exc:  # noqa: BLE001 - a harness failure is recorded, and retried once
                rec = audit_record(m.task_id, item, spec, None, stage=stage, repeat=repeat, attempt=attempt,
                                   upstream=upstream, cmaps=cmaps, pilot=pilot,
                                   note=f"harness exception: {type(exc).__name__}: {exc}"[:500])
                rec["outcome"] = "harness_exception"
            emit(rec)
            infra = rec["outcome"] in INFRA_OUTCOMES or rec["outcome"] == "harness_exception"
            with lock:
                if infra and attempt >= 2:
                    state["infra_streak"] = state.get("infra_streak", 0) + 1
                elif not infra:
                    state["infra_streak"] = 0
            if not infra or attempt >= 2:
                return
            attempt += 1

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for f in [pool.submit(one, *j) for j in jobs]:
            f.result()
    return records


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _audit_specs(tdir: Path, prep: Prepared, out: Path, graders: list[str] | None) -> list[tuple[VerifierSpec, Path]]:
    specs = [(s, tdir) for s in frozen_graders(tdir)] + [(prep.rn, tdir), (prep.dx, prep.dx_dir)]
    order = list(GRADERS)
    specs.sort(key=lambda sd: order.index(sd[0].verifier_id) if sd[0].verifier_id in order else len(order))
    if graders:
        unknown = set(graders) - {GRADERS.get(s.verifier_id, s.verifier_id) for s, _ in specs}
        if unknown:
            raise SystemExit(f"unknown grader short names: {sorted(unknown)}")
        specs = [(s, d) for s, d in specs if GRADERS.get(s.verifier_id, s.verifier_id) in graders]
    return specs


def audit(tdir: Path, base_dir: Path, out: Path, *, stage: str, repeat: int, workers: int = 1,
          pair_wall_s: float = 300.0, budget_s: float = 5 * 3600.0, min_free_gb: float = 1.0, pilot: bool = False,
          only: list[str] | None = None, graders: list[str] | None = None) -> dict[str, Any]:
    """Grade one stage (``core``: rows, V, SP, CR; ``gm``: the census) of one task for one repeat (§7.5), resumable:
    a pair that already has a final record in ``results_r<repeat>.jsonl`` is not graded again. Without ``pilot`` the
    run directory must hold its ``prereg_lock.json``; a pilot refuses a locked directory and marks its records."""
    from tracecontract.tasks import verify_snapshot

    m = controlled_task(tdir)
    t = m.task_id
    if stage not in ("core", "gm") or repeat not in (1, 2):
        raise SystemExit("--stage is core or gm, --repeat is 1 or 2")
    lock_path = out / "prereg_lock.json"
    if pilot and lock_path.exists():
        raise SystemExit("a pilot never writes into a locked run directory")
    if not pilot:
        if not lock_path.is_file():
            raise SystemExit("no prereg_lock.json: write the lock before any grading (CMA-v2 §12 step 6)")
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        if file_sha256(out / "population" / "index.json") != lock["population_index_file_sha256"]:
            raise SystemExit("population/index.json changed after the lock")
        if file_sha256(out / "population" / f"{t}.json") != lock["tasks"][t]["population_file_sha256"]:
            raise SystemExit(f"population/{t}.json changed after the lock")
    if not verify_snapshot(tdir, base_dir.parent):
        raise SystemExit(f"base snapshot missing or modified at {base_dir}")
    recorded = {a["id"]: a for a in json.loads((out / "population" / f"{t}.json").read_text(encoding="utf-8"))["items"]}
    items, _ = build_population(tdir, base_dir)
    for it in items:
        want = recorded.get(it.item_id, {}).get("patch_sha256")
        got = it.attrs.get("patch_sha256", it.candidate.patch_sha256)
        if it.family not in ROW_FAMILIES and want != got:
            raise SystemExit(f"{it.item_id}: its regenerated patch differs from population/{t}.json")
    prep = load_preflight(out, t)
    specs = _audit_specs(tdir, prep, out, graders)
    families = CORE_FAMILIES if stage == "core" else ("gm",)
    chosen = [it for it in items if it.family in families]
    if only:
        chosen = [it for it in chosen if it.item_id in set(only)]
    tout = out / t
    if stage == "gm" and repeat == 2:
        core = _read_jsonl(tout / "results_r1.jsonl") + _read_jsonl(tout / "results_r2.jsonl")
        core = [r for r in core if r.get("stage") == "core"]
        r1 = [r for r in _read_jsonl(tout / "results_r1.jsonl") if r.get("stage") == "gm"]
        gated = gated_sources(source_verdicts(core), f"{t}-reference")
        sv, dxv = source_verdicts(r1), dx_verdicts(r1, prep.usable)
        classes = {it.item_id: item_class(it.item_id, sv, dxv, gated, prep.usable)[0] for it in chosen}
        keep = set(select_gm_repeat2(t, [it.item_id for it in chosen], classes))
        chosen = [it for it in chosen if it.item_id in keep]
    out_file = tout / f"results_r{repeat}.jsonl"
    done: set[tuple[str, str]] = set()
    attempts: dict[tuple[str, str], int] = {}
    for r in _read_jsonl(out_file):
        key = (r["candidate_id"], r["grader"])
        final = r["outcome"] != "not_run" and (r["outcome"] not in (*INFRA_OUTCOMES, "harness_exception")
                                               or int(r.get("attempt", 1)) >= 2)
        if final:
            done.add(key)
        elif r["outcome"] != "not_run":
            attempts[key] = max(attempts.get(key, 1), int(r.get("attempt", 1)) + 1)
    jobs = [(it, s, d) for it in core_order(t, chosen, stage) for s, d in specs if (it.item_id, s.verifier_id) not in done]
    print(f"{t} {stage} repeat {repeat}: {len(chosen)} items, {len(jobs)} pairs to grade"
          f" ({len(done)} already recorded){' [pilot]' if pilot else ''}", flush=True)
    t0 = time.monotonic()
    recs = run_pairs(jobs, m=m, image=prep.image, base_dir=base_dir, out_file=out_file, log_root=tout / "logs",
                     stage=stage, repeat=repeat, workers=workers, pair_wall_s=pair_wall_s, deadline=t0 + budget_s,
                     min_free_gb=min_free_gb, upstream=upstream_ids(tdir), cmaps=contract_maps(tdir), pilot=pilot,
                     first_attempt=attempts)
    summary = {"task_id": t, "stage": stage, "repeat": repeat, "items": len(chosen), "pairs": len(jobs),
               "graded": sum(r["outcome"] != "not_run" for r in recs),
               "not_run": sum(r["outcome"] == "not_run" for r in recs),
               "wall_s": round(time.monotonic() - t0, 1), "outcomes": dict(Counter(r["outcome"] for r in recs))}
    print(json.dumps(summary), flush=True)
    return summary


def smoke(tdir: Path, base_dir: Path, out: Path, *, pair_wall_s: float = 300.0) -> dict[str, Any]:
    """§7.5: the reference row with every grader, once with 1 worker and once with 2; 2 workers are used when the
    outcomes and failing check lists are identical."""
    m = controlled_task(tdir)
    t = m.task_id
    if not (out / "prereg_lock.json").is_file():
        raise SystemExit("no prereg_lock.json: the smoke test follows the lock (CMA-v2 §12 step 7)")
    prep = load_preflight(out, t)
    items, _ = build_population(tdir, base_dir)
    ref = next(it for it in items if it.family == "ref")
    specs = _audit_specs(tdir, prep, out, None)
    got = {}
    for w in (1, 2):
        sdir = out / "smoke" / f"w{w}"
        (sdir / "results.jsonl").unlink(missing_ok=True)
        recs = run_pairs([(ref, s, d) for s, d in specs], m=m, image=prep.image, base_dir=base_dir,
                         out_file=sdir / "results.jsonl", log_root=sdir / "logs", stage="smoke", repeat=1, workers=w,
                         pair_wall_s=pair_wall_s, deadline=time.monotonic() + 3600, min_free_gb=1.0,
                         upstream=upstream_ids(tdir), cmaps=contract_maps(tdir), pilot=False)
        got[w] = {r["grader"]: (r["outcome"], r.get("failed_checks_all")) for r in recs}
    same = got[1] == got[2]
    decision = {"task_id": t, "identical": same, "workers": 2 if same else 1,
                "differences": sorted(g for g in got[1] if got[1].get(g) != got[2].get(g))}
    (out / "smoke" / "decision.json").write_text(json.dumps(decision, indent=1) + "\n")
    print(json.dumps(decision))
    return decision


# ---------------------------------------------------------------------------
# Estimate
# ---------------------------------------------------------------------------


def fresh_timings(run_dir: Path) -> dict[tuple[str, str], float]:
    """Median seconds of one grade per (task, verifier) in a recorded run (its pairs' wall time over its repeats)."""
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    repeats = int(manifest.get("repeats", 1))
    walls: dict[tuple[str, str], list[float]] = {}
    with (run_dir / "results.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            walls.setdefault((r["task_id"], r["verifier_id"]), []).append(r["wall_s"] / repeats)
    return {k: statistics.median(v) for k, v in walls.items()}


def estimate(pilot: dict[str, Any], fresh: dict[tuple[str, str], float], available: dict[str, int],
             n_range: tuple[int, int] = (25, 40)) -> dict[str, Any]:
    """Grading time for ``n_range`` mutants per task, every grader, one repeat. The pilot task's seconds per grade are
    the pilot's medians; another task's are the recorded run's (``fresh``), scaled by the pilot's ratio to that run on
    the graders both have; the regression norm, which no run records, is taken as the task's B1 time scaled by the
    pilot's regression-norm/B1 ratio (both run the base repository's tests in-process). Per task: the regression norm
    built once, the reference graded by every grader, and the mutants."""
    pt = pilot["task_id"]
    med = pilot["timing"]["per_grader_median_s"]
    common = [g for g in med if (pt, g) in fresh]
    scale = sum(med[g] for g in common) / sum(fresh[(pt, g)] for g in common) if common else 1.0
    rn_ratio = med["regression_norm"] / med["repo_tests"] if "regression_norm" in med and "repo_tests" in med else 1.0
    graders = list(med)
    tasks: dict[str, Any] = {}
    for t, avail in sorted(available.items()):
        per = {}
        for g in graders:
            if t == pt:
                per[g] = med[g]
            elif g == "regression_norm":
                per[g] = fresh.get((t, "repo_tests"), med["repo_tests"] / scale) * scale * rn_ratio
            else:
                per[g] = fresh.get((t, g), med[g] / scale) * scale
        row = sum(per.values())
        lo, hi = min(n_range[0], avail), min(n_range[1], avail)
        setup = per.get("regression_norm", 0.0) + row
        tasks[t] = {"available_mutants": avail, "n_low": lo, "n_high": hi, "seconds_per_mutant": round(row, 1),
                    "per_grader_s": {g: round(v, 1) for g, v in per.items()},
                    "sequential_s_low": round(setup + lo * row), "sequential_s_high": round(setup + hi * row)}
    tot_lo = sum(v["sequential_s_low"] for v in tasks.values())
    tot_hi = sum(v["sequential_s_high"] for v in tasks.values())
    return {"basis": {"pilot_task": pt, "scale_to_recorded_run": round(scale, 3), "rn_over_b1": round(rn_ratio, 3)},
            "tasks": tasks, "total_sequential_s": [tot_lo, tot_hi],
            "total_sequential_h": [round(tot_lo / 3600, 2), round(tot_hi / 3600, 2)],
            "total_two_workers_h": [round(tot_lo / 7200, 2), round(tot_hi / 7200, 2)],
            "pairs": [sum((v["n_low"] + 1) * len(graders) + 1 for v in tasks.values()),
                      sum((v["n_high"] + 1) * len(graders) + 1 for v in tasks.values())]}


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def _base(tdir: Path, root: str | None) -> Path:
    m = controlled_task(tdir)
    return (Path(root) if root else REPO / "snapshots").resolve() / m.task_id


def cmd_generate(a: argparse.Namespace) -> None:
    for t in a.tasks:
        tdir = Path(t).resolve()
        ms = generate(tdir, _base(tdir, a.snapshot_root))
        rep = ms.report()
        print(json.dumps(rep, indent=2))
        for x in ms.mutants[: a.show]:
            print(f"  {x.mutant_id} {x.operator:16s} {x.path}:{x.lineno} {x.before[:60]!r} -> {x.after[:60]!r}")
        if a.out:
            out = Path(a.out) / ms.task_id
            out.mkdir(parents=True, exist_ok=True)
            (out / "mutants.json").write_text(json.dumps({**rep, "operators": OPERATOR_RULES,
                                                          "mutants": [x.summary() for x in ms.mutants]}, indent=2) + "\n")


def cmd_grade(a: argparse.Namespace) -> None:
    tdir = Path(a.task).resolve()
    out = Path(a.out).resolve()
    for kept in ("tasks", "results"):
        if out.is_relative_to(REPO / kept):
            raise SystemExit(f"--out must not be under {kept}/: the probe never writes there")
    grade(tdir, _base(tdir, a.snapshot_root), out, max_mutants=a.max_mutants, seed=a.seed, workers=a.workers,
          budget_s=a.budget_s, pair_wall_s=a.pair_wall_s, include_reference=not a.no_reference, selection=a.selection)


def cmd_estimate(a: argparse.Namespace) -> None:
    pilot = json.loads((Path(a.pilot) / "summary.json").read_text(encoding="utf-8"))
    fresh = fresh_timings(Path(a.timing_run))
    available = {}
    for t in a.tasks:
        tdir = Path(t).resolve()
        available[tdir.name] = len(generate(tdir, _base(tdir, a.snapshot_root)).mutants)
    est = estimate(pilot, fresh, available, (a.n_low, a.n_high))
    print(json.dumps(est, indent=2))
    if a.out:
        Path(a.out).write_text(json.dumps(est, indent=2) + "\n")


def _out(a: argparse.Namespace) -> Path:
    out = Path(a.out).resolve()
    _refuse_out(out)
    return out


def cmd_population(a: argparse.Namespace) -> None:
    out = _out(a)
    records = {}
    for t in a.tasks:
        tdir = Path(t).resolve()
        items, drops = build_population(tdir, _base(tdir, a.snapshot_root))
        m = controlled_task(tdir)
        rec = population_record(m.task_id, items, drops, reference_candidate(tdir, m))
        (out / "population").mkdir(parents=True, exist_ok=True)
        (out / "population" / f"{m.task_id}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                                                             encoding="utf-8")
        records[m.task_id] = rec
        print(m.task_id, json.dumps(rec["counts"]), json.dumps(rec["drops"]))
    idx = population_index(records)
    path = out / "population" / "index.json"
    path.write_text(json.dumps(idx, indent=1, sort_keys=True) + "\n")
    print(f"population index: sha256 of the listing {idx['sha256']}; file sha256 {file_sha256(path)}")


def cmd_preflight(a: argparse.Namespace) -> None:
    tdir = Path(a.task).resolve()
    preflight(tdir, _base(tdir, a.snapshot_root), _out(a), pair_wall_s=a.pair_wall_s)


def cmd_lock(a: argparse.Namespace) -> None:
    write_lock(_out(a), Path(a.plan).resolve(), Path(a.check_map).resolve() if a.check_map else None)


def cmd_smoke(a: argparse.Namespace) -> None:
    tdir = Path(a.task).resolve()
    smoke(tdir, _base(tdir, a.snapshot_root), _out(a), pair_wall_s=a.pair_wall_s)


def cmd_audit(a: argparse.Namespace) -> None:
    tdir = Path(a.task).resolve()
    audit(tdir, _base(tdir, a.snapshot_root), _out(a), stage=a.stage, repeat=a.repeat, workers=a.workers,
          pair_wall_s=a.pair_wall_s, budget_s=a.budget_s, min_free_gb=a.min_free_gb, pilot=a.pilot,
          only=[x for x in (a.only or "").split(",") if x] or None,
          graders=[x for x in (a.graders or "").split(",") if x] or None)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="generate and list a task's mutants (offline, no Docker)")
    g.add_argument("tasks", nargs="+")
    g.add_argument("--snapshot-root", help="the directory holding <task id>/ base snapshots (default: <repo>/snapshots)")
    g.add_argument("--out", help="write <out>/<task id>/mutants.json")
    g.add_argument("--show", type=int, default=0, help="list the first N mutants")
    g.set_defaults(fn=cmd_generate)
    r = sub.add_parser("grade", help="grade selected mutants with every frozen verifier and label source")
    r.add_argument("task")
    r.add_argument("--out", required=True, help="output directory (scratch; never under tasks/ or results/)")
    r.add_argument("--snapshot-root")
    r.add_argument("--max-mutants", type=int, default=8)
    r.add_argument("--seed", default="0")
    r.add_argument("--selection", choices=SELECTIONS, default="stratified",
                   help="stratified: every operator before any twice; random: a seeded simple random sample")
    r.add_argument("--workers", type=int, default=1)
    r.add_argument("--budget-s", type=float, default=1200.0, help="no pair starts after this many seconds of grading, "
                   "and a pair's wall limit is capped at the time left")
    r.add_argument("--pair-wall-s", type=float, default=900.0, help="a pair's wall-clock limit (the lead run's: 900 s)")
    r.add_argument("--no-reference", action="store_true", help="do not grade the reference itself")
    r.set_defaults(fn=cmd_grade)
    e = sub.add_parser("estimate", help="estimate the grading time of 25-40 mutants per task from a pilot")
    e.add_argument("tasks", nargs="+")
    e.add_argument("--pilot", required=True, help="a grade output directory (its summary.json)")
    e.add_argument("--timing-run", default=str(REPO / "results" / "runs" / "fresh-v1"))
    e.add_argument("--snapshot-root")
    e.add_argument("--n-low", type=int, default=25)
    e.add_argument("--n-high", type=int, default=40)
    e.add_argument("--out")
    e.set_defaults(fn=cmd_estimate)

    p = sub.add_parser("population", help="CMA-v2 §5: write <out>/population/<task>.json and index.json (offline)")
    p.add_argument("tasks", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--snapshot-root")
    p.set_defaults(fn=cmd_population)
    f = sub.add_parser("preflight", help="CMA-v2 §12 step 5: the regression norm (2 runs) and the DX record on R (twice)")
    f.add_argument("task")
    f.add_argument("--out", required=True)
    f.add_argument("--snapshot-root")
    f.add_argument("--pair-wall-s", type=float, default=300.0)
    f.set_defaults(fn=cmd_preflight)
    k = sub.add_parser("lock", help="CMA-v2 §12 step 6: write <out>/prereg_lock.json and print its hashes")
    k.add_argument("--out", required=True)
    k.add_argument("--plan", required=True, help="the frozen plan (plan_frozen.md)")
    k.add_argument("--check-map", help="the merged check map of §4.3")
    k.set_defaults(fn=cmd_lock)
    s = sub.add_parser("smoke", help="CMA-v2 §7.5: the reference row with 1 and with 2 workers")
    s.add_argument("task")
    s.add_argument("--out", required=True)
    s.add_argument("--snapshot-root")
    s.add_argument("--pair-wall-s", type=float, default=300.0)
    s.set_defaults(fn=cmd_smoke)
    u = sub.add_parser("audit", help="CMA-v2 §7: grade one stage of one task for one repeat (resumable)")
    u.add_argument("task")
    u.add_argument("--out", required=True)
    u.add_argument("--stage", choices=("core", "gm"), required=True)
    u.add_argument("--repeat", type=int, choices=(1, 2), required=True)
    u.add_argument("--snapshot-root")
    u.add_argument("--workers", type=int, default=1)
    u.add_argument("--pair-wall-s", type=float, default=300.0)
    u.add_argument("--budget-s", type=float, default=5 * 3600.0, help="no pair starts after this many seconds")
    u.add_argument("--min-free-gb", type=float, default=1.0)
    u.add_argument("--pilot", action="store_true", help="grade without a lock; refuses a locked directory")
    u.add_argument("--only", help="comma-separated item ids (pilot use)")
    u.add_argument("--graders", help="comma-separated short names, e.g. DX,B1 (pilot use)")
    u.set_defaults(fn=cmd_audit)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
