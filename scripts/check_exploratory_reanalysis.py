"""Check that the post hoc, exploratory re-analysis of pilot-v0.3.3 regenerates byte for byte, writing no tracked file.

Usage: .venv/bin/python scripts/check_exploratory_reanalysis.py [--no-simulation] [--out DIR]

``scripts/exploratory_reanalysis.py`` (decision log D49) writes, in place: ``analysis.json``, ``analysis.md`` and
``planning_simulation.json`` in ``results/analyses/pilot-v0.3.3-exploratory/``, 13 tables in
``paper/generated/exploratory/`` and ``paper/evidence_ledger_exploratory.md``. Its ``analysis.json`` records the
current git revision, so the plain command modifies that committed file, and its ``--out`` moves only the three
analysis files: the tables and the ledger are still rewritten in place. This check runs the same functions of that
script, which it leaves unchanged, into a temporary directory (``--out DIR``: a new or empty directory, kept), and
compares the result with the committed files:

* ``analysis.json``: byte for byte apart from the git revision it records;
* ``analysis.md`` and the ledger: byte for byte;
* the tables: the same file names, each byte for byte;
* ``planning_simulation.json``: byte for byte apart from the Python version it records. The simulation takes about
  70 seconds; ``--no-simulation`` reads the committed file instead, as the script's own ``--no-simulation`` does, and
  the planning tables are then compared as read from it.

The ledger names the committed files as its sources, as the script's own run does. The script itself is never edited:
its ``analysis.json`` records the sha256 of the script (``meta.inputs_sha256``), so an edit would make the recorded
analysis differ from any regeneration (``src/tracecontract/stats.py`` keeps a copy of its sign-flip test for the same
reason). Exit status 0 when everything matches, 1 on a difference, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import re
import sys
import tempfile
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "exploratory_reanalysis.py"
# The two recorded fields that a regeneration does not reproduce: the git revision of the checkout (analysis.json)
# and the version of the Python that ran the simulation (planning_simulation.json).
_REVISION = re.compile(rb'"git_revision": (?:null|"[^"]*")')
_PYTHON = re.compile(rb'"python": "[^"]*"')
TABLES = "tables"  # the subdirectory of the output directory that receives the tables
LEDGER_NAME = "evidence_ledger_exploratory.md"


def load_script() -> ModuleType:
    """``scripts/exploratory_reanalysis.py`` as a module (one already loaded from that file is reused)."""
    mod = sys.modules.get("exploratory_reanalysis")
    if mod is not None and Path(getattr(mod, "__file__", "") or "").resolve() == SCRIPT:
        return mod
    spec = importlib.util.spec_from_file_location("exploratory_reanalysis", SCRIPT)
    if spec is None or spec.loader is None:
        raise SystemExit(f"check_exploratory_reanalysis: cannot load {SCRIPT}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses resolve their annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


def regenerate(er: ModuleType, out: Path, *, run: Path, tasks: Path, audits: Path, simulation: Path | None,
               sources: Path) -> None:
    """Write what ``scripts/exploratory_reanalysis.py`` writes into ``out``, with the script's own functions and in
    its order: ``analysis.json``, ``analysis.md``, ``planning_simulation.json`` (when ``simulation`` is None; otherwise
    that file is read, as the script's ``--no-simulation`` reads the one in its ``--out``), the tables in
    ``out/tables/`` and the ledger, which names ``sources`` as the directory of the analysis and the simulation."""
    p = er.load_pilot(run, tasks, audits)
    a = er.build_analysis(p)
    out.mkdir(parents=True, exist_ok=True)
    er.write_json(a, out / "analysis.json")
    (out / "analysis.md").write_text(er.to_markdown(a), encoding="utf-8")
    if simulation is None:
        er.write_json(er.run_simulation(a, tasks), out / "planning_simulation.json")
        sim = json.loads((out / "planning_simulation.json").read_text(encoding="utf-8"))
    else:
        sim = json.loads(simulation.read_text(encoding="utf-8")) if simulation.exists() else None
    saved = er.GEN  # write_tables writes into the module's GEN and clears the .tex files there first
    er.GEN = out / TABLES
    try:
        led = er.write_tables(a, sim, sources)
    finally:
        er.GEN = saved
    (out / LEDGER_NAME).write_text("\n".join(led.lines) + "\n", encoding="utf-8")


def _first_difference(new: bytes, old: bytes, name: str, n: int = 6) -> list[str]:
    """The first lines of a unified diff of two texts (committed first), for the report."""
    diff = difflib.unified_diff(old.decode("utf-8", "replace").splitlines(), new.decode("utf-8", "replace").splitlines(),
                                f"committed {name}", f"regenerated {name}", n=0, lineterm="")
    return ["    " + line[:160] for line in list(diff)[:n]]


def _differences(name: str, new_path: Path, old_path: Path, ignore: re.Pattern[bytes] | None = None) -> list[str]:
    """Why the regenerated ``new_path`` differs from the committed ``old_path`` (empty when they agree): a missing file,
    or the first lines of their difference. ``ignore``: a field that must occur exactly once in each and is left out."""
    if not old_path.is_file():
        return [f"{name}: the committed file {old_path} does not exist"]
    new, old = new_path.read_bytes(), old_path.read_bytes()
    if ignore is not None:
        if len(ignore.findall(new)) != 1 or len(ignore.findall(old)) != 1:
            return [f"{name}: the field {ignore.pattern.decode()} is not found exactly once"]
        new, old = ignore.sub(b"", new), ignore.sub(b"", old)
    if new == old:
        return []
    return [f"{name} does not regenerate byte for byte"] + _first_difference(new, old, name)


def compare(out: Path, *, committed: Path, tables: Path, ledger: Path, simulate: bool) -> tuple[list[str], list[str]]:
    """``(matched, problems)``: each regenerated file in ``out`` against its committed version; the lines of a
    difference that are indented continue the problem above them."""
    matched: list[str] = []
    problems: list[str] = []
    files = [("analysis.json", out / "analysis.json", committed / "analysis.json", _REVISION,
              " (apart from the git revision it records)"),
             ("analysis.md", out / "analysis.md", committed / "analysis.md", None, "")]
    if simulate:
        files.append(("planning_simulation.json", out / "planning_simulation.json",
                      committed / "planning_simulation.json", _PYTHON, " (apart from the Python version it records)"))
    for name, new_path, old_path, ignore, note in files:
        found = _differences(name, new_path, old_path, ignore)
        problems += found
        if not found:
            matched.append(name + note)
    new_tables = {p.name for p in (out / TABLES).glob("*.tex")}
    old_tables = {p.name for p in tables.glob("*.tex")}
    found = [f"{tables.name}/{name}: committed, but not written by the regeneration"
             for name in sorted(old_tables - new_tables)]
    found += [f"{tables.name}/{name}: written by the regeneration, but not committed"
              for name in sorted(new_tables - old_tables)]
    for name in sorted(new_tables & old_tables):
        found += _differences(f"{tables.name}/{name}", out / TABLES / name, tables / name)
    problems += found
    if not found:
        matched.append(f"the {len(new_tables)} tables in {tables.name}/")
    found = _differences(ledger.name, out / LEDGER_NAME, ledger)
    problems += found
    if not found:
        matched.append(ledger.name)
    return matched, problems


def check_exploratory(*, simulate: bool = True, out: Path | None = None, run: Path | None = None,
                      tasks: Path | None = None, audits: Path | None = None, committed: Path | None = None,
                      tables: Path | None = None, ledger: Path | None = None) -> int:
    """Regenerate into ``out`` (a temporary directory if None) and compare with the committed files (by default the
    script's own locations); print what matched and every difference; 0 if everything matches, else 1."""
    er = load_script()
    run = run or er.DEFAULT_RUN
    tasks = tasks or ROOT / "tasks"
    audits = audits or ROOT / "results" / "audits"
    committed = committed or er.DEFAULT_OUT
    tables = tables or er.GEN
    ledger = ledger or er.LEDGER

    def regenerate_and_compare(target: Path) -> tuple[list[str], list[str]]:
        # The committed ledger names the script's own output directory as the source of every value.
        regenerate(er, target, run=run, tasks=tasks, audits=audits, sources=er.DEFAULT_OUT,
                   simulation=None if simulate else committed / "planning_simulation.json")
        return compare(target, committed=committed, tables=tables, ledger=ledger, simulate=simulate)

    if out is None:
        with tempfile.TemporaryDirectory(prefix="tc_exploratory_") as tmp:
            matched, problems = regenerate_and_compare(Path(tmp))
    else:
        matched, problems = regenerate_and_compare(out)
        print(f"wrote the regeneration to {out}")
    for line in problems:
        print(line)
    rel = er._rel
    if not simulate:
        print(f"not simulated (--no-simulation): the planning tables were made from the committed "
              f"{rel(committed / 'planning_simulation.json')}")
    if problems:
        print(f"FAIL: {sum(not p.startswith(' ') for p in problems)} difference(s) from the committed files in "
              f"{rel(committed)}, {rel(tables)} and {rel(ledger)}")
        return 1
    print("OK: the exploratory re-analysis regenerates byte for byte: " + ", ".join(matched))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--no-simulation", action="store_true",
                    help="read the committed planning_simulation.json instead of running the simulation (about 70 s)")
    ap.add_argument("--out", type=Path, help="write the regeneration into this new or empty directory and keep it")
    a = ap.parse_args(argv)
    out = None
    if a.out is not None:
        out = a.out.resolve()
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            ap.error(f"--out {a.out}: not a new or empty directory; nothing was written")
    return check_exploratory(simulate=not a.no_simulation, out=out)


if __name__ == "__main__":
    sys.exit(main())
