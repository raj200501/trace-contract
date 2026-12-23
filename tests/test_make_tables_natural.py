"""paper/make_tables.py --natural: the natural arm's screening tables (the funnel, S10 and the Trace Commons screen).

The S9 extension has no S10 outcome: its S10 step was stopped at a usage limit, and its families are to be built again
for natural-pr-v2 (decision log D66, D75; protocol §20.2). The tables state that instead of printing a pending marker, so
the posted PDF holds no UNFILLED text; the numbers and the first sample's cells do not change.

The committed screening records under data/manifests/ are read, never written: the generator's outputs (``GEN``,
``LEDGER``) point at a temporary directory.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_tables_natural_screening", ROOT / "paper" / "make_tables.py")
mt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mt)


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> Path:
    paper = tmp_path_factory.mktemp("natural") / "paper"
    (paper / "generated").mkdir(parents=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mt, "GEN", paper / "generated")
        mp.setattr(mt, "LEDGER", paper / "evidence_ledger.md")
        mt.main(["--natural"])
    return paper / "generated" / "natural"


def test_no_table_prints_a_pending_or_unfilled_marker(made):
    for f in sorted(made.glob("*.tex")):  # numbers.tex names the lookup, which can print the marker, in a comment only
        text = "\n".join(ln for ln in f.read_text().splitlines() if not ln.startswith("%"))
        assert "\\unfilled" not in text and "pending" not in text, f.name


def test_the_extension_s_s10_is_stated_as_not_run(made):
    funnel = (made / "natural_funnel.tex").read_text()
    assert re.search(r"^S10 processed / passed / rejected & \d+ / \d+ / \d+ & not run \\\\$", funnel, re.MULTILINE)
    assert re.search(r"^S11 accepted for building & \d+ & -- \\\\$", funnel, re.MULTILINE)
    assert "so its S10 and S11 were not run (decision log D66, D75)" in " ".join(funnel.split())
    s10 = " ".join((made / "natural_s10.tex").read_text().split())
    assert "have no S10 outcome, not run: the extension's S10 step was stopped at a usage limit" in s10
    assert "\\texttt{natural-pr-v2} (decision log D66, D75; protocol \\S20.2)" in s10


def test_the_numbers_are_those_the_paper_uses(made):
    assert (made / "numbers.tex").read_text() == (ROOT / "paper" / "generated" / "natural" / "numbers.tex").read_text()


def test_the_funnel_says_the_intervals_treat_comments_as_independent_and_the_extension_is_no_sample(made):
    """The S9 shares' Wilson intervals treat the comments as independent draws, although the qualifying comments
    cluster by PR and repository (the table's row of qualifying PRs and repositories, from the manifests' summaries),
    and the extension is all the other S8a comments in comment-id order, not a sample (its manifest's recorded rule;
    protocol §19.2)."""
    first, ext = (json.loads((ROOT / mt.NATURAL_INPUTS[k]).read_text(encoding="utf-8")) for k in ("M9", "M9x"))
    a, b = first["summary"], ext["summary"]
    tex = (made / "natural_funnel.tex").read_text()
    cap = " ".join(tex.split())
    assert ("for the extension (all other S8a comments in comment-id order, not sampled; decided after the first "
            "sample's S10 yield was known, protocol \\S19)") in cap
    assert ("; Wilson intervals treat comments as independent, though qualifying ones cluster by PR and repository. "
            "First sample, judge") in cap
    row = (f"Qualifying PRs / repositories & {a['qualifying_distinct_prs']} / {a['qualifying_distinct_repositories']} & "
           f"{b['qualifying_distinct_prs']} / {b['qualifying_distinct_repositories']} \\\\")
    assert row in tex.splitlines() and row == "Qualifying PRs / repositories & 25 / 14 & 42 / 19 \\\\"
    assert "screened in ascending order of comment id, every one of them" in ext["sample"]["rule"]
    m0 = json.loads((ROOT / mt.NATURAL_INPUTS["M0"]).read_text())
    assert a["comments"] + b["comments"] == next(st["count"] for st in m0["stages"] if st["id"] == "S8a")
    assert "The S9 shares are model-judged screening yields, not prevalence." in cap


def test_the_funnel_refuses_an_extension_whose_recorded_rule_is_not_the_comment_id_order(tmp_path, monkeypatch):
    ext = json.loads((ROOT / mt.NATURAL_INPUTS["M9x"]).read_text(encoding="utf-8"))
    ext["sample"]["rule"] = "a random sample of the other S8a comments"
    (tmp_path / "s9x.json").write_text(json.dumps(ext))
    monkeypatch.setattr(mt, "NATURAL_INPUTS", {**mt.NATURAL_INPUTS, "M9x": str(tmp_path / "s9x.json")})
    out = tmp_path / "out"
    out.mkdir()
    led = mt.SectionLedger("t", "i")
    with pytest.raises(ValueError, match="screened in comment-id order"):
        mt.natural_tables(mt.natural_inputs(), led, mt.Numbers("nat", led), out)
