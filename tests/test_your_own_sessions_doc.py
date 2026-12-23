"""``docs/your_own_sessions.md``: its walk-through runs again here, and every output it shows is the real one.

Each ``bash`` block of the guide is run line by line (``tracecontract`` commands in process, the scratch directory
``$W`` as a temporary directory, the proposals file from its heredoc); a ``json`` block that follows must equal the
last command's output, and a ``text`` block must be that output with the lines marked ``...`` left out. The prose
claims that no block shows (the corrected quote, the rationale rule, the length of the full render, the gate's
reasons) are checked from the same commands, and every command and flag that the guide names must exist. The
transcripts are the synthetic fixture and the committed controlled ones; this tests the guide, not research claims.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest

from tracecontract import cli

R = Path(__file__).resolve().parents[1]
DOC = R / "docs" / "your_own_sessions.md"
FENCE = re.compile(r"^```(\w*)\n(.*?)^```\n", re.M | re.S)
CLI = ".venv/bin/tracecontract "
ECHO = '; echo "exit $?"'


def _doc() -> str:
    return DOC.read_text(encoding="utf-8")


def _blocks() -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2)) for m in FENCE.finditer(_doc())]


def _prose() -> list[str]:
    return FENCE.sub("", _doc()).splitlines()


def _logical_lines(body: str) -> list[str]:
    out: list[str] = []
    for line in body.splitlines():
        if out and out[-1].endswith("\\"):
            out[-1] = out[-1][:-1].rstrip() + " " + line.strip()
        else:
            out.append(line)
    return out


def _run(capsys, argv: list[str]) -> tuple[int, str]:
    """``(exit code, stdout)`` of ``tracecontract argv`` run in process."""
    try:
        cli.main(argv)
        code = 0
    except SystemExit as exc:
        code = 0 if exc.code is None else exc.code if isinstance(exc.code, int) else 1
    return code, capsys.readouterr().out


def _matches_trimmed(shown: str, real: str) -> bool:
    """Whether ``shown`` is ``real`` with runs of lines replaced by a line ``...``."""
    lines, want = real.splitlines(), shown.splitlines()
    segments: list[list[str]] = [[]]
    for line in want:
        if line == "...":
            segments.append([])
        else:
            segments[-1].append(line)
    pos = 0
    for k, seg in enumerate(segments):
        if not seg:
            continue
        starts = [i for i in range(pos, len(lines) - len(seg) + 1) if lines[i:i + len(seg)] == seg]
        if not starts or (k == 0 and starts[0] != 0):
            return False
        pos = starts[0] + len(seg)
    return want[-1] == "..." or pos == len(lines)


@pytest.fixture
def walk(capsys, tmp_path, monkeypatch):
    """Run the guide's walk-through; return ``[(command, (language, shown output) or None, real output)]`` and the
    scratch directory."""
    monkeypatch.chdir(R)
    w = tmp_path / "W"
    w.mkdir()
    steps: list[tuple[str, tuple[str, str] | None, str]] = []
    blocks = _blocks()
    for i, (lang, body) in enumerate(blocks):
        if lang != "bash":
            continue
        lines, last = _logical_lines(body), None
        while lines:
            line = lines.pop(0)
            if line == "W=$(mktemp -d)":
                continue
            heredoc = re.fullmatch(r"cat > \"\$W/([\w.]+)\" <<'EOF'", line)
            if heredoc:
                end = lines.index("EOF")
                (w / heredoc.group(1)).write_text("\n".join(lines[:end]) + "\n", encoding="utf-8")
                del lines[:end + 1]
                continue
            assert line.startswith(CLI), f"the test does not run this line of the guide: {line!r}"
            command, echo = (line[: -len(ECHO)], True) if line.endswith(ECHO) else (line, False)
            argv = [a.replace("$W", str(w)) for a in shlex.split(command[len(CLI):])]
            code, out = _run(capsys, argv)
            if echo:
                out += f"exit {code}\n"
            else:
                assert code == 0, (line, out)
            last = (line, out.replace(str(w), "$W"))
        nxt = blocks[i + 1] if i + 1 < len(blocks) else ("", "")
        if last is not None:
            steps.append((last[0], nxt if nxt[0] in ("json", "text") else None, last[1]))
    return steps, w


def test_every_output_shown_is_the_commands_output(walk):
    steps, _ = walk
    shown = [s for s in steps if s[1] is not None]
    assert len(steps) == len(shown) == 8  # every command block is followed by its output
    for command, (lang, block), real in shown:
        if "..." in block.splitlines():  # trimmed: the lines shown, in order, with the runs marked ... left out
            assert lang == "text" and _matches_trimmed(block, real), (command, real)
        elif lang == "json":
            assert json.loads(block) == json.loads(real), command
        else:
            assert block == real, command
    trimmed = [c for c, (_, block), _ in shown if "..." in block.splitlines()]
    assert len(trimmed) == 2  # render-session and accept-task


def test_the_correction_is_found_only_with_task(walk):
    steps, _ = walk
    by_command = {c: json.loads(real) for c, _, real in steps if "triage data/" in c}
    plain, with_task = by_command.values()
    assert plain["correction_proposals"] == [] and len(plain["warnings"]) == 1
    sidecar = json.loads((R / "tasks/CS-04/triage.json").read_text(encoding="utf-8"))
    assert [p[0] for p in with_task["correction_proposals"]] == sidecar["triage"]["correction_event_ids"]


def test_the_prose_claims_about_the_proposals(walk, capsys):
    _, w = walk
    proposals = json.loads((w / "proposals.json").read_text(encoding="utf-8"))
    assert [p["req_id"] for p in proposals] == ["R-verbose", "R-default", "R-short-flag", "R-quiet"]
    loose, exact = "keep -v as the short form", "keep `-v` working as the short form"
    assert "``" + exact + "``" in _doc()

    def check(props) -> tuple[int, dict]:
        f = w / "variant.json"
        f.write_text(json.dumps(props), encoding="utf-8")
        code, out = _run(capsys, ["check-proposals", str(w / "session.json"), str(f), "--variant", "full_session",
                                  "--proposer", "example"])
        return code, json.loads(out)

    fixed = json.loads(json.dumps(proposals).replace(loose, exact))
    code, out = check(fixed)
    assert code == 0 and out["n_requirements"] == 4 and out["rejected_proposals"] == [] and out["warnings"] == []
    with_rationale = [dict(p, rationale="the user asked for it") if p["req_id"] == "R-short-flag" else p
                      for p in proposals]
    code, out = check(with_rationale)
    assert code == 0 and out["n_requirements"] == 4 and out["rejected_proposals"] == []
    assert "R-short-flag: no valid evidence; downgraded explicit -> inferred" in out["warnings"]


def test_the_prose_claims_about_the_full_render_and_the_gate(walk, capsys):
    _, w = walk
    code, out = _run(capsys, ["render-session", "tasks/CS-04", "--out", str(w / "full.txt")])
    assert code == 0
    chars = json.loads(out)["chars"]
    assert f"whole session ({chars:,} characters for CS-04)" in " ".join(_doc().split())
    assert "[CS-04-session/L000107.00] USER:" in (w / "full.txt").read_text(encoding="utf-8")
    code, out = _run(capsys, ["accept-task", "tasks/CS-04", "--dry-run"])
    reasons = json.loads(out)["reasons"]
    assert code == 1 and len(reasons) == 11
    assert sum(r.startswith("provenance: ") for r in reasons) == 1
    assert sum("needs_human_review" in r for r in reasons) == 9
    assert [r for r in reasons if "unresolved" in r] == ["contract initial_only: unresolved: R5 must be resolved or removed"]
    text = " ".join(_doc().split())
    for phrase in ("The gate lists eleven reasons for CS-04", "nine requirements have no human review",
                   "one requirement of the initial-only contract is unresolved"):
        assert phrase in text


def test_the_prose_claim_about_validate_task_without_the_snapshot(capsys, tmp_path, monkeypatch):
    """Without the base snapshot, validate-task reports it as not built and exits 0 (a mismatch would exit 1)."""
    monkeypatch.setattr(cli, "SNAPSHOTS", tmp_path / "snapshots")  # as before `tracecontract snapshot` has run
    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    code, out = _run(capsys, ["validate-task", str(R / "tasks" / "CS-04")])
    report = json.loads(out)
    assert code == 0 and report["snapshot_matches"] == "not built"
    assert all(v["hash_matches"] and v["checks_hash_matches"] for v in report["verifiers"].values())
    assert ("Without it, `validate-task` reports the snapshot as not built and still exits 0; it exits 1 when the "
            "snapshot, or a verifier's test files or check list, differ from their recorded hashes.") in " ".join(
        _doc().split())


class _Parsed(Exception):
    """Raised in place of parsing, carrying the parser that ``cli.main`` built."""


def _parser_commands(monkeypatch) -> dict[str, set[str]]:
    """Every ``tracecontract`` subcommand with its option strings, from the parser that ``cli.main`` builds."""
    import argparse

    def capture(self, args=None, namespace=None):
        raise _Parsed(self)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture)
    with pytest.raises(_Parsed) as caught:
        cli.main([])
    monkeypatch.undo()
    parser = caught.value.args[0]
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return {name: {o for a in sub._actions for o in a.option_strings} for s in subs for name, sub in s.choices.items()}


def test_every_command_and_flag_named_exists(monkeypatch):
    commands = _parser_commands(monkeypatch)
    text = _doc()
    named = set(re.findall(r"tracecontract ([a-z][a-z-]+)", text)) - {"command"}
    assert named and named <= set(commands), named - set(commands)
    options = set().union(*commands.values())
    flags = {f for line in _prose() for f in re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", line)}
    assert flags and flags <= options, flags - options
    for path in set(re.findall(r"`((?:scripts|src|tests|tasks|experiments)/[\w./-]+?)[` ]", text)):
        if "*" not in path and "<" not in path:
            assert (R / path).exists(), path
    for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text):
        assert (DOC.parent / target).exists(), target


def test_prose_is_wrapped_and_keeps_code_spans_whole():
    for line in _prose():
        assert len(line) <= 118, line
        assert line.count("`") % 2 == 0, line
