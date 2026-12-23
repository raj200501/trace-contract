"""Task cards (``tracecontract task-card``, decision log D88) and the human-review guide that points to them.

The cards in ``docs/task_cards/`` regenerate byte for byte from the tracked files, also one task at a time (the index
keeps every card's row); a task directory outside the repository is refused on one line; each card's gate section is
the acceptance gate's reasons, verbatim and counted; carding writes nothing under ``tasks/``; every command a card or
the guide gives parses; the guide's counts are the cards' and the review packet's; and no card names a model or a
provider. Offline; reads the controlled tasks and never changes them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import shutil
from collections import Counter
from pathlib import Path

import pytest

from tracecontract import taskcard
from tracecontract.cli import main
from tracecontract.contract import task_gate

REPO = Path(__file__).resolve().parents[1]
TASKS = sorted(p for p in (REPO / "tasks").glob("CS-0*") if (p / "task.json").is_file())
GUIDE = REPO / "docs" / "human_review.md"
# Names of model families, providers and agent products; the cards are generated, so none may slip in from a record.
NAMES = re.compile(r"(?i)\b(?:claude|anthropic|openai|chatgpt|gpt-?\d|gemini|sonnet|opus|haiku|llama|mistral|codex|"
                   r"copilot|deepseek|qwen)\b")


@pytest.fixture(scope="module")
def cards() -> dict[str, dict]:
    return {t.name: taskcard.build_card(t, REPO) for t in TASKS}


def test_the_four_controlled_tasks_are_carded():
    assert [t.name for t in TASKS] == ["CS-01", "CS-02", "CS-03", "CS-04"]


def test_the_cards_on_disk_regenerate_byte_for_byte():
    same = taskcard.write_cards(TASKS, REPO, REPO / taskcard.OUT, check=True)
    assert sorted(same) == sorted([f"{t.name}.{ext}" for t in TASKS for ext in ("json", "md")] + ["README.md"])
    assert all(same.values()), f"regenerate with `tracecontract task-card tasks/CS-0*`: {[f for f, ok in same.items() if not ok]}"


def test_the_cards_prose_wraps_at_the_documentations_width_and_keeps_code_spans_whole():
    """Every line of the cards and their index but the tables and the quoted user turns (which keep the task's lines)
    is at most 118 characters, and no line splits a code span."""
    for md in sorted((REPO / taskcard.OUT).glob("*.md")):
        for n, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
            if line.startswith(("|", ">")):
                continue
            assert len(line) <= taskcard.WIDTH and line.count("`") % 2 == 0, f"{md.name}:{n}: {line}"


@pytest.mark.parametrize("text, indent, lines", [
    ("short", "", ["short"]),
    ("a " * 58 + "`b c` d", "", [("a " * 58).rstrip(), "`b c` d"]),  # the span would end past the width: it moves whole
    ("a " * 59 + "- y", "", [("a " * 58).rstrip(), "a - y"]),  # no line may start a list item: '-' takes a word along
    ("* " + "w " * 57 + "z", "  ", ["* " + "w " * 57 + "z"]),
    ("* " + "w " * 58 + "z", "  ", ["* " + ("w " * 58).rstrip(), "  z"]),
])
def test_the_wrapper(text, indent, lines):
    assert taskcard._wrap(text, indent) == lines
    assert all(len(line) <= taskcard.WIDTH for line in lines)


def test_the_check_option_writes_nothing_and_fails_on_a_difference(tmp_path, capsys):
    main(["task-card", *map(str, TASKS), "--out", str(tmp_path)])
    capsys.readouterr()
    written = sorted(p.name for p in tmp_path.iterdir())
    assert len(written) == 2 * len(TASKS) + 1
    main(["task-card", *map(str, TASKS), "--out", str(tmp_path), "--check"])
    (tmp_path / "CS-01.md").write_text("edited by hand\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["task-card", *map(str, TASKS), "--out", str(tmp_path), "--check"])
    assert exc.value.code == 1
    assert (tmp_path / "CS-01.md").read_text(encoding="utf-8") == "edited by hand\n"


def test_one_task_is_carded_and_checked_alone(tmp_path, capsys):
    """The index lists every card in the output directory, so regenerating or checking one task keeps the others'
    rows: ``--check`` of one task passes on the committed cards, and carding one task into a copy of them changes no
    byte. In a new directory the index lists the cards written there."""
    main(["task-card", str(TASKS[0]), "--check"])  # returns: every file compared is unchanged
    assert json.loads(capsys.readouterr().out)["files"] == {"CS-01.json": True, "CS-01.md": True, "README.md": True}
    copy = tmp_path / "cards"
    shutil.copytree(REPO / taskcard.OUT, copy)
    main(["task-card", str(TASKS[0]), "--out", str(copy)])
    capsys.readouterr()
    assert {p.name: p.read_bytes() for p in copy.iterdir()} == {p.name: p.read_bytes()
                                                                for p in (REPO / taskcard.OUT).iterdir()}
    new = tmp_path / "new"
    new.mkdir()
    (new / "notes.json").write_text('{"not": "a card"}', encoding="utf-8")  # another JSON file is no card
    taskcard.write_cards(TASKS[1:3], REPO, new)
    rows = [line for line in (new / "README.md").read_text(encoding="utf-8").splitlines() if line.startswith("| [")]
    assert [r.split("]")[0] for r in rows] == ["| [CS-02", "| [CS-03"]
    taskcard.write_cards(TASKS[:1], REPO, new)
    rows = [line for line in (new / "README.md").read_text(encoding="utf-8").splitlines() if line.startswith("| [")]
    assert [r.split("]")[0] for r in rows] == ["| [CS-01", "| [CS-02", "| [CS-03"]


def test_a_task_outside_the_repository_is_refused_on_one_line(tmp_path, monkeypatch):
    from tracecontract import cli

    monkeypatch.setattr(cli, "_checkout_warning", lambda: None)
    copy = tmp_path / "CS-01"
    shutil.copytree(TASKS[0], copy)
    with pytest.raises(SystemExit) as exc:
        main(["task-card", str(copy), "--out", str(tmp_path / "cards")])
    assert exc.value.code == (f"task-card refused, nothing written: {copy.resolve()} is not under the repository "
                              f"{cli.REPO}, and a card names the task's files by their paths in it; give a task "
                              "directory such as tasks/CS-01")
    assert not (tmp_path / "cards").exists()


def test_carding_writes_nothing_under_tasks(tmp_path):
    def tree() -> dict[str, str]:
        return {p.relative_to(REPO).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted((REPO / "tasks").rglob("*")) if p.is_file() and "__pycache__" not in p.parts}

    before = tree()
    taskcard.write_cards(TASKS, REPO, tmp_path / "cards")
    assert tree() == before
    assert sorted(p.parent.name for p in (tmp_path / "cards").iterdir()) == ["cards"] * (2 * len(TASKS) + 1)


def test_a_card_gives_the_gates_reasons_verbatim_and_sorts_every_one(cards):
    for t in TASKS:
        c, gate = cards[t.name], task_gate(t, REPO)
        assert c["gate"]["reasons"] == gate.reasons
        assert c["gate"]["accepted"] is c["summary"]["accepted"] is False
        counts = c["gate"]["counts"]
        assert counts["other"] == 0 and c["needs_a_human"]["other"] == []
        assert sum(counts.values()) == len(gate.reasons) == c["summary"]["gate_reasons"] == c["needs_a_human"]["items"]
        n = c["needs_a_human"]
        assert counts["provenance"] == len(n["provenance"]["reasons"])
        assert counts["reference requirements"] == len(n["reference_requirements"])
        assert counts["condition-contract items"] == len(n["condition_contract_items"])
        listed = {r["req_id"] for r in n["reference_requirements"]}
        assert all(any(f" {rid}" in reason for reason in gate.reasons) for rid in listed)


def test_every_machine_check_passes_and_a_card_states_that_no_human_review_exists(cards):
    for c in cards.values():
        assert [x["ok"] for x in c["checks"]] == [True] * len(c["checks"]), [x["id"] for x in c["checks"] if not x["ok"]]
        assert [x["id"] for x in c["checks"]] == ["records", "transcript", "scenario", "turns", "contracts", "verifiers",
                                                  "reconstruction", "runs", "base"]
        human = c["labels"]["human_labels"] + sum("(human)" in rv for r in c["needs_a_human"]["reference_requirements"]
                                                  for rv in r["reviews"])
        assert c["summary"]["human_reviews_or_labels"] == human
        assert (c["needs_a_human"]["statement"] == taskcard.NO_HUMAN) is (human == 0)


def _parses(argv: list[str], monkeypatch) -> None:
    """``argv`` parses as a ``tracecontract`` command line; the command itself is not run."""
    orig = argparse.ArgumentParser.parse_args

    def parse_only(self, args=None, namespace=None):
        ns = orig(self, args, namespace)
        ns.fn = lambda _a: None
        return ns

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", parse_only)
    try:
        main(argv)
    except SystemExit as exc:  # argparse's exit on a bad command line
        pytest.fail(f"`tracecontract {shlex.join(argv)}` does not parse (exit {exc.code})")
    finally:
        monkeypatch.setattr(argparse.ArgumentParser, "parse_args", orig)


PLACEHOLDERS = {"FILE", "DIR", "PACKET", "KEY", "SEED"}


def _check_command(cmd: str, monkeypatch) -> None:
    words: list[str] = []
    for w in shlex.split(cmd.replace("<id>", "CS-01")):
        if w.split("/", 1)[0] in PLACEHOLDERS:
            words.append(w)  # a path in a placeholder directory, such as PACKET/*/labels_*.json, is a placeholder too
            continue
        words += sorted(p.relative_to(REPO).as_posix() for p in REPO.glob(w)) if "*" in w else [w]
    paths = [w for w in words[1:] if "/" in w and w.split("/", 1)[0] not in PLACEHOLDERS]
    assert all((REPO / w).exists() for w in paths), f"{cmd}: {[w for w in paths if not (REPO / w).exists()]}"
    if words[0] == "tracecontract":
        _parses(["1" if w == "SEED" else w for w in words[1:]], monkeypatch)
    else:
        assert words[0] in ("sha256sum", "python"), cmd
        assert (REPO / words[1]).is_file(), cmd


def test_every_command_a_card_gives_parses(cards, monkeypatch, capsys):
    seen = 0
    for c in cards.values():
        for cmd in [x["command"] for x in c["checks"]] + [y for x in c["not_checked_here"] for y in x["commands"]]:
            _check_command(cmd, monkeypatch)
            seen += 1
    assert seen >= 9 * len(cards)


def _guide_commands(text: str) -> list[str]:
    """The guide's commands: each line of its bash blocks, which run the command of the README's install
    (``.venv/bin/tracecontract``), and each inline ``tracecontract`` command, read without that prefix."""
    blocks = re.findall(r"```bash\n(.*?)```", text, re.DOTALL)
    fenced = [line.strip() for block in blocks for line in block.splitlines() if line.strip()]
    assert fenced and all(c.startswith(".venv/bin/tracecontract ") for c in fenced), fenced
    inline = re.findall(r"`(tracecontract [^`]+)`", text)
    return [c.removeprefix(".venv/bin/") for c in fenced] + inline


def test_every_command_the_review_guide_gives_parses(monkeypatch):
    cmds = _guide_commands(GUIDE.read_text(encoding="utf-8"))
    assert {c.split()[1] for c in cmds} >= {"review-packet", "merge-reviews", "accept-task", "task-card"}
    for cmd in cmds:
        _check_command(cmd, monkeypatch)


def _packet() -> tuple[dict[str, int], dict[str, int]]:
    """Candidates and items per task of the blinded packet over the task's own and the fresh-v1 attempts (as
    ``review.write_packet`` groups them: one item per distinct normalised diff)."""
    from tracecontract.analysis import _norm_patch
    from tracecontract.review import held_out, stratum_held_out

    cands, items = {}, {}
    for t in TASKS:
        every = held_out(t) + [c for _, _, c in stratum_held_out(t, ["fresh-v1"])[0]]
        cands[t.name], items[t.name] = len(every), len({_norm_patch(c.patch) for c in every})
    return cands, items


def test_the_review_guide_gives_the_cards_and_the_packets_counts(cards):
    text = re.sub(r"\s+", " ", GUIDE.read_text(encoding="utf-8"))
    per_task = [cards[t.name]["summary"]["gate_reasons"] for t in TASKS]
    assert f"gives {sum(per_task)} reasons" in text
    assert (f"{per_task[0]} for CS-01, {per_task[1]} for CS-02, {per_task[2]} for CS-03 and {per_task[3]} for CS-04"
            in text)
    total = Counter()
    for c in cards.values():
        total.update(c["gate"]["counts"])
    ref = [cards[t.name]["gate"]["counts"]["reference requirements"] for t in TASKS]
    status = Counter(r["status"] for c in cards.values() for r in c["needs_a_human"]["condition_contract_items"])
    assert f"| provenance | {total['provenance']} |" in text
    assert f"| reference requirements | {sum(ref)} ({', '.join(map(str, ref))}) |" in text
    assert (f"| condition-contract items | {total['condition-contract items']} ({status['inferred']} inferred, "
            f"{status['unresolved']} unresolved) |") in text
    assert sum(status.values()) == total["condition-contract items"]
    cands, items = _packet()
    assert f"holds {sum(items.values())} items for {sum(cands.values())} candidates" in text
    assert f"{', '.join(str(cands[t.name]) for t in TASKS[:-1])} and {cands[TASKS[-1].name]} per task" in text
    assert all(c["summary"]["human_reviews_or_labels"] == 0 for c in cards.values())
    assert "No human review or label exists." in text


def test_no_card_names_a_model_or_a_provider(tmp_path):
    taskcard.write_cards(TASKS, REPO, tmp_path)
    for p in sorted(tmp_path.iterdir()):
        found = NAMES.findall(p.read_text(encoding="utf-8"))
        assert not found, f"{p.name}: {sorted(set(found))}"


def test_a_task_of_another_population_is_refused(tmp_path):
    raw = json.loads((TASKS[0] / "task.json").read_text(encoding="utf-8"))
    raw["population"] = "fixture"
    (tmp_path / "task.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(taskcard.CardError, match="population is fixture"):
        taskcard.build_card(tmp_path, REPO)
