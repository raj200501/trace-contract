"""``CITATION.cff`` and the package's project URLs.

The preferred citation is the manuscript: the title, author and date that ``paper/main.tex`` sets, the repository's
URL, no DOI or arXiv identifier, and a note on what kind of work it is. The software entry declares both licences, the
code's and the data's and text's, as SPDX identifiers. The project URLs point to files of the repository. No CFF
validator is a dependency, so the file is read here with a parser for its own simple layout;
``cffconvert --validate -i CITATION.cff`` validates it against CFF schema 1.2.0.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

R = Path(__file__).resolve().parents[1]
NOTE = "Preprint, not peer reviewed; an automated study with model-proposed labels"


def _unquote(v: str) -> str | int:
    v = v.strip()
    if v.startswith('"') and v.endswith('"'):
        return v[1:-1]
    return int(v) if v.isdigit() else v


def _cff() -> tuple[dict, dict]:
    """The top-level scalar fields, the top-level lists of scalars (``license``, ``keywords``) and the
    ``preferred-citation`` block (its ``authors`` a list of dicts)."""
    top: dict = {}
    pref: dict = {}
    lines = (R / "CITATION.cff").read_text(encoding="utf-8").splitlines()
    block = None
    for line in lines:
        if not line.startswith(" "):
            key, _, value = line.partition(":")
            block = key
            if value.strip() and value.strip() not in (">-", "|"):
                top[key] = _unquote(value)
            continue
        if block != "preferred-citation":
            m = re.fullmatch(r"  - ([^:]+)", line)
            if m:
                top.setdefault(block, []).append(_unquote(m.group(1)))
            continue
        m = re.fullmatch(r"  ([\w-]+):(.*)", line)
        if m:
            if m.group(1) == "authors":
                pref["authors"] = []
            else:
                pref[m.group(1)] = _unquote(m.group(2))
            continue
        m = re.fullmatch(r"    (- |  )([\w-]+): (.*)", line)
        assert m, f"unexpected line in preferred-citation: {line!r}"
        if m.group(1) == "- ":
            pref["authors"].append({})
        pref["authors"][-1][m.group(2)] = _unquote(m.group(3))
    return top, pref


def _main_tex() -> str:
    return (R / "paper" / "main.tex").read_text(encoding="utf-8")


def test_the_preferred_citation_is_the_manuscript():
    top, pref = _cff()
    tex = _main_tex()
    pdftitle = re.search(r"pdftitle=\{(.*?)\}", tex, re.S).group(1)
    title = " ".join(pdftitle.split())
    assert title == "When the First Request Is Not the Task: Verifiers of Session-Derived Coding Tasks and the Corrections They Miss"
    assert pref["type"] == "unpublished"
    assert pref["title"] == title
    author = re.search(r"\\author\{(.*?)\\\\(.*?)\\\\", tex)
    assert author.groups() == ("Raj Kashikar", "Cornell University")
    assert pref["authors"] == [{"family-names": "Kashikar", "given-names": "Raj", "affiliation": "Cornell University"}]
    assert re.search(r"\\date\{December \d+, 2026\}", tex)
    assert (pref["year"], pref["month"]) == (2026, 12)
    assert pref["url"] == top["repository-code"] == "https://github.com/raj200501/trace-contract"
    assert pref["notes"] == NOTE
    assert set(pref) == {"type", "title", "authors", "year", "month", "url", "notes"}  # no doi, no identifiers
    block = (R / "CITATION.cff").read_text(encoding="utf-8").split("preferred-citation:")[1]
    assert "arxiv" not in block.lower() and "doi" not in block.lower()


def test_the_software_entry_is_unchanged_in_kind():
    top, _ = _cff()
    assert top["cff-version"] == "1.2.0" and top["type"] == "software"
    assert top["title"].startswith("TraceContract: ") and top["version"] == "0.1.0"
    assert top["keywords"] == ["agent sessions", "coding tasks", "verifiers", "reward fidelity", "benchmarks"]


def test_the_licences_are_the_code_and_the_data_licence():
    """PL-05: GitHub's citation box shows the ``license`` field, so it lists both licences that the message names: MIT
    for the code (``LICENSE``, the package's licence in ``pyproject.toml``) and CC BY 4.0 for the data, documentation
    and text (``LICENSE-DATA``)."""
    top, _ = _cff()
    assert top["license"] == ["MIT", "CC-BY-4.0"]
    assert (R / "LICENSE").read_text(encoding="utf-8").startswith("MIT License\n")
    assert tomllib.loads((R / "pyproject.toml").read_text(encoding="utf-8"))["project"]["license"] == "MIT"
    data = " ".join((R / "LICENSE-DATA").read_text(encoding="utf-8").split())
    assert "Creative Commons Attribution 4.0 International licence (CC BY 4.0)" in data
    assert "https://creativecommons.org/licenses/by/4.0/" in data
    message = " ".join((R / "CITATION.cff").read_text(encoding="utf-8").split("message: >-")[1].split("title:")[0].split())
    assert "MIT licence (LICENSE)" in message and "CC BY 4.0 (LICENSE-DATA)" in message
    abstract = " ".join((R / "CITATION.cff").read_text(encoding="utf-8").split("abstract: >-")[1].split("type:")[0].split())
    _, pref = _cff()
    assert f'the manuscript "{pref["title"]}"' in abstract


def test_the_project_urls_point_to_repository_files():
    top, _ = _cff()
    urls = tomllib.loads((R / "pyproject.toml").read_text(encoding="utf-8"))["project"]["urls"]
    repo = top["repository-code"]
    assert urls == {"Repository": repo, "Documentation": f"{repo}/blob/main/docs/README.md",
                    "Changelog": f"{repo}/blob/main/CHANGELOG.md", "Issues": f"{repo}/issues"}
    for name in ("Documentation", "Changelog"):
        assert (R / urls[name].split("/blob/main/", 1)[1]).is_file(), name
