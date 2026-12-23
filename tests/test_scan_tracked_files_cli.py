"""The command line of scripts/scan_tracked_files.py: argparse, so that an unknown, misspelled or abbreviated option,
or an option without its value, is a usage error (exit status 2) and never a narrower scan that passes; ``--help``;
``--since REV``; and the summary line, which the options leave as it was.

Offline and fast: the scan itself is replaced by a stub wherever a test reaches it.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("scan_tracked_files_cli", ROOT / "scripts" / "scan_tracked_files.py")
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


def _usage_error(capsys, *args: str) -> str:
    with pytest.raises(SystemExit) as exc:
        scan.main(*args)
    assert exc.value.code == 2
    return capsys.readouterr().err


def test_help_prints_the_options_and_exits_0(capsys):
    with pytest.raises(SystemExit) as exc:
        scan.main("--help")
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: scan_tracked_files.py")
    for option in ("--private-markers", "--all-history", "--since", "--aidev-logins", "--natural-texts",
                   "--screening-texts"):
        assert option in out


@pytest.mark.parametrize("args, message", [
    (("--natural-text", "data/natural/tasks"), "unrecognized arguments: --natural-text"),  # misspelled
    (("--all",), "unrecognized arguments: --all"),  # abbreviated: never --all-history
    (("--private-marker", "m.json"), "unrecognized arguments"),
    (("--no-such-option",), "unrecognized arguments: --no-such-option"),
    (("extra",), "unrecognized arguments: extra"),
    (("--private-markers",), "expected one argument"),
    (("--natural-texts",), "expected one argument"),
    (("--all-history", "--since", "HEAD"), "not allowed with argument"),
])
def test_an_unknown_option_or_a_missing_value_is_a_usage_error(capsys, monkeypatch, args, message):
    monkeypatch.setattr(scan, "scan_repository", lambda *a, **k: pytest.fail("the scan must not run"))
    err = _usage_error(capsys, *args)
    assert message in err and err.startswith("usage: scan_tracked_files.py")


def test_screening_texts_still_need_the_natural_texts(monkeypatch):
    monkeypatch.setattr(scan, "scan_repository", lambda *a, **k: pytest.fail("the scan must not run"))
    with pytest.raises(SystemExit, match="--screening-texts needs --natural-texts"):
        scan.main("--screening-texts", "a.jsonl")


def test_since_needs_a_commit_of_the_clone(monkeypatch):
    monkeypatch.setattr(scan, "scan_repository", lambda *a, **k: pytest.fail("the scan must not run"))
    with pytest.raises(SystemExit, match="--since no-such-revision: not a commit of this clone"):
        scan.main("--since", "no-such-revision")


def test_the_ranges_of_the_three_scopes():
    assert scan._push_range(True) == ["--all"]
    assert scan._push_range(False, "abc1234") == ["abc1234..HEAD"]
    default = scan._push_range(False)  # <upstream>..HEAD, or every commit of HEAD without an upstream
    assert default == ["HEAD"] or (len(default) == 1 and default[0].endswith("..HEAD"))


@pytest.mark.parametrize("args, scope", [
    ((), "the commits a push would send"),
    (("--all-history",), "the whole history"),
    (("--since", "HEAD"), "the commits since HEAD"),
])
def test_the_summary_line_is_unchanged_and_names_the_scope(capsys, monkeypatch, args, scope):
    seen = {}

    def stub(private, logins, natural, *, aidev, all_history, since=None):
        seen.update(all_history=all_history, since=since)
        return 0

    monkeypatch.setattr(scan, "scan_repository", stub)
    assert scan.main(*args) == 0
    assert capsys.readouterr().out == (f"scan: 0 finding(s) in the working tree and {scope} (contents, paths, commit "
                                       "messages and author fields, tags) (no private markers given)\n")
    assert seen == {"all_history": "--all-history" in args, "since": "HEAD" if "--since" in args else None}
    monkeypatch.setattr(scan, "scan_repository", lambda *a, **k: 2)
    assert scan.main(*args) == 1
    assert capsys.readouterr().out.startswith("scan: 2 finding(s) in the working tree and ")


def test_the_committer_of_githubs_own_commits_is_allowed(capsys):
    """GitHub commits web-interface merges and edits, and the merge commit of a pull_request run, as
    ``GitHub <noreply@github.com>``: a commit's metadata with that committer has no finding, and any other address still
    has one."""
    at = "@"
    record = f"Raj Kashikar <65059626+raj200501{at}users.noreply.github.com>\nGitHub <noreply{at}github.com>\nMerge\n"
    assert scan.scan_text(record, "commit 0123456789 [message and author fields]", []) == 0
    assert capsys.readouterr().out == ""
    assert scan.scan_text(f"Someone <someone{at}github.io>\n", "commit 0123456789", []) == 1
    assert "e-mail address" in capsys.readouterr().out
