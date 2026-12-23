"""Scan what a push would publish for credentials, session-local paths and e-mail addresses.

Usage: python scripts/scan_tracked_files.py [--private-markers <file.json>] [--all-history | --since <rev>]
                                             [--aidev-logins <dir>]
                                             [--natural-texts <dir> [--screening-texts <file.jsonl> ...]]

Scans (1) the working tree: tracked files plus untracked files that are not git-ignored
(what the next commit could add), and (2) every file version in the commits that a push
would send: the commits in ``@{upstream}..HEAD`` (all commits if the branch has no
upstream), in ``<rev>..HEAD`` with ``--since <rev>`` (scripts/check_all.py passes the release
commit, whose history was scanned before its publication), or in the whole history with
``--all-history`` (audit mode). A file removed in a later commit is still published by a push
of the commit that added it. It also scans
what a push publishes besides file contents: the file paths, the commit messages, author
and committer fields of the same commits, and the names and messages of tags and of the
current branch (decision log D46).

Generic rules, in every text:

* credentials: private-key headers (``-----BEGIN ... PRIVATE KEY-----``, PGP's ``PRIVATE KEY BLOCK`` and ``SECRET
  KEY BLOCK`` among them) and the formats that the natural sanitiser redacts by their shape
  (``src/tracecontract/ingest/sanitize_natural.py``, whose patterns ``RULES`` copies; a test keeps the two the same):
  GitHub, GitLab, Slack, AWS (``AKIA`` and ``ASIA`` key ids), Google, ``sk-``, Stripe, SendGrid, Twilio, npm, PyPI
  and Hugging Face tokens, JWTs, Slack and Discord webhook URLs, Azure storage keys, and a user and a password before
  the ``@`` of a URL. A match that ``ALLOW_MATCHES`` names, by file and text, is not reported;
* the session-local paths of the build environment (``SESSION_PATH``): a path into the temporary directory of its
  sessions, ``/tmp/<tool>-<uid>/`` (scratch directories, task outputs, its other files), or into the tool's hidden
  directory in a home named by its user (``/root``, ``/home/<user>``, ``/Users/<user>``: the session records and the
  configuration), also where escaped slashes (``\\/``, as JSON writes them, once or more) stand for its slashes. A
  name of a file or directory, with a letter or digit, must follow the directory, so that a sentence, a placeholder or
  a regex that names the directory itself is not a finding;
* e-mail addresses not on the allowlist ``ALLOW`` and not at a domain reserved for documentation (RFC 2606, RFC
  6761: ``example.com``, ``.test``, ``.invalid`` ...): a local part may hold ``_``, and a ``_`` after the address
  ends it (a file name ``notes_<address>_x.md``). Only a decorator of pytest (``x@pytest.mark.slow``,
  ``x@pytest.fixture``) and the anchor of a citation that biblatex names in a PDF (``cite.<n>@<key>``) are not
  addresses. The domain of GitHub's no-reply addresses (``FIELD_DOMAINS``) is allowed
  only in the author and committer fields of a commit, where a pull request from another account carries that
  account's no-reply address; everywhere else, the author's own no-reply address is allowed and no other.

``--private-markers`` adds case-insensitive regexes from a JSON file kept outside the repository
(``{"forbidden": [...]}``, the format of the prompt export's private redactions, which
also lists the build session id); their matches are reported by location and marker
number only, so the output repeats nothing private. Exit code 1 if anything is found.

A private marker, and an AIDev name (``--aidev-logins``), is found also where a line break of a text file splits it:
the lines are joined by one space, without the trailing whitespace of a line and the leading whitespace and comment or quote marker
(``#``, ``//``, ``%``, ``>``, ``*``, ``--``) of the next, within a paragraph (an empty line ends one); the finding
names the line where the match starts.

A binary file (one with a NUL byte) is read for its text, against the generic rules and the private markers; the AIDev
logins, @handles and natural checks below read text files only. Read: a PDF's own text (its objects, dictionaries
and trailer) and its streams, inflated where FlateDecode compresses them, and the strings of both decoded (octal
escapes, hex strings, UTF-16 with a byte-order mark): the document information dictionary and the XMP metadata among
them; a PNG's chunks, with the text of its tEXt, zTXt and iTXt chunks and its ICC profile inflated; and the runs of
four or more printable ASCII characters of any other binary file, of a PNG whose chunks do not parse and of the bytes
after a PNG's end. A stream or chunk that is not UTF-8 text is read as its printable runs too. Not read: a PNG's image
data (IDAT and fdAT chunks), a PDF's images, its font programs (but the clear text of a Type 1 font, before
``eexec``) and its cross-reference streams, which hold no text, and a stream with a filter other than FlateDecode
alone (LZW, ASCII85, a chain of filters) or one that does not inflate; the last line of the output counts them. A page's text is matched as its content stream stores it: a word that kerning splits
(``[(ab)-20(cd)]TJ``) or that a font draws with codes of its own is not put back together. A finding names the part
of the file, as ``[PDF stream at byte <n>]`` (``[PDF stream at byte <n>, string at byte <m>]`` for a string decoded
in it), ``[PDF text at byte <n>]``, ``[PDF string at byte <n>]``, ``[PNG <type> chunk at byte <n>]`` or ``[byte
<n>]`` (a printable run), and the line within it.

Not caught by these rules: a password or token without a shape of its own, which the natural sanitiser finds by its
context (after ``Bearer`` or ``Basic``, or as the value of a setting such as ``PASSWORD=``): in prose and code that
context also holds ordinary words (``basic tracecontract.verifier``) and placeholders; an address written another way
(``name at example dot org``); a session-local path whose slashes are percent-encoded or written otherwise; the
tool's hidden directory in a home written generically (``~``, ``$HOME``, ``/home/<you>``), as documentation names
it; the tool's hidden directory inside a project (the build's worktrees lie in the repository's, under the generic machine
path ``/home/user``, as in a frozen record of the CMA-v2 plan); and a name or marker that a hyphen splits over two
lines.

``--aidev-logins <dir>`` adds the checks of the natural PR-review screening (decision log
D47, D51). It reads the comment ids of the stage-S9 sample from
``data/manifests/screening_natural_aidev.json`` and loads, from the AIDev parquet files in
``<dir>`` at scan time and in memory only, every login connected to the PRs of those comments:
the authors of every review comment in those PRs, the PR authors, the authors of every issue
linked to them, the authors and committers of their commits, and the repository owners that act
as accounts in AIDev (the ``{owner}`` rule), plus the git author names in their commits that
contain a space. Bot and agent accounts and GitHub's web committer are left out: they are not
people, and the study's own text names them. This needs DuckDB (the ``data`` extra); run the
scan with ``python -I`` then, as the parquet files are third-party data. Any of these logins or
names, as a whole word or phrase in any case (a name also where a line break splits it, above), is reported by
location and number only. It also
reports @handle patterns in files under ``tasks/`` and ``data/``, except code (a decorator or
docstring tag, ``@name(``, ``@name.attr``, ``@name_x``, a template ``@NAME@``, a decorator line
in a Python file; :func:`tracecontract.ingest.pseudonymize_pr.is_code_at`), an npm package scope
in a registry URL, and the code words of ``HANDLE_ALLOW`` in the files it names. The logins of the
S9 extension's sample (protocol §19.2) are not loaded: decision log D84 keeps this scope until the
extension's S10 is redone, and loading them then needs a rule for organisation accounts (D66).

``--natural-texts <dir>`` (``data/natural/tasks``) adds the checks for the natural arm's material
(protocol §17.4, decision log D47; build plan WP-H), with the matchers of
:mod:`tracecontract.natural_privacy`, over the same file versions and push metadata. It reads every
task directory under ``<dir>`` (accepted, rejected and half-built families of both samples, the
extension's included) and the tasks' base snapshots (``snapshots`` beside ``<dir>``), and stops with an
error, scanning nothing, if a task's file exists but cannot be read, if no directory under ``<dir>``
holds a ``task.json`` or ``session.json`` (a root one level too high or too low), or if a base snapshot
that a task's ``snapshot.json`` records is missing or holds no code line:

* thread text: a window of 60 characters or of 8 words of any session event's text (the issue, the PR
  body, the commit messages, the diff hunk, the review comment, the replies) or contract quote of a task in
  ``<dir>``, in any file, also inside a JSON string (even one inside another), an HTML page (with or
  without its tags), numbered lines, a percent-encoded URL, LaTeX markup (``\\texttt{...}``,
  ``\\verb|...|``, accent commands) or decomposed (NFD) letters. A window must hold 4 words with a letter and
  span two whitespace-separated tokens (a path, URL or hash alone is not one), or hold 20 characters of a
  script written without spaces. Cut out of the texts, so that no window spans them: Python traceback
  frames of the standard library and of installed packages that are not the task's own (its base snapshot
  holds neither the frame's file nor a directory of the frame's package), the header lines of a traceback,
  pytest's banners and pip's resolver errors, and every line that the repository held at
  ``PRE_NATURAL_REV``, before any natural task existed (an import block, a pytest summary line). A text
  (or a part of one between the cuts) too short for a window of words is matched whole: all its words in a
  row, whatever the whitespace, case, punctuation or escaping between them. The minimum is 3 words with a
  letter in two whitespace-separated tokens and 12 characters, or 8 characters of a script written without
  spaces; a shorter text ("Looks good") is too generic to tell apart;
* ``--screening-texts <file.jsonl>`` (repeatable; the S9 and S9x sample texts that ``scripts/screen_aidev.py
  --texts-out`` wrote outside the repository) adds the same checks for the texts of every sampled comment,
  built or not: the comment, its issue, its PR's title and its diff hunk, but for one idiom rule (D72, as
  for code lines below; D81). A screened text (or a part of one between the cuts) with no window of words
  that a line of the repository at ``PRE_NATURAL_REV`` holds, as the line or within it, whitespace
  collapsed, case kept, also without a leading diff marker, and with no word character joined to either
  end (``from abc import ABC`` in ``from abc import ABC, abstractmethod``), is not looked for, and the last
  line of the output counts such texts. The natural tasks' own texts are all looked for. The files must
  hold every comment id of both screening manifests (``SCREENING_MANIFESTS``). Without them, the last line
  of the output says that the sampled comments that no natural task holds were not checked (the natural
  export guard and ``scripts/publish_natural_run.py`` require them);
* the natural tasks' repositories: the owner in the URL form ``/<owner>`` and the name in the forms that
  name a repository (``<owner>/<name>``, a URL path ``<host>/<account>/<name>``) in any file, and the name as
  a whole word in the natural arm's own files (:func:`bare_name_scope`: under ``NATURAL_SCOPES``, a path
  with a directory or file named for the natural arm or for a natural task, where natural material and
  natural run outputs are written, and the natural arm's records whose name does not say so,
  ``NATURAL_ARM_RECORDS``), or in any file if it holds a separator or a digit (``-``, ``_`` and ``.`` count
  as one). Other repository names are often ordinary words, so elsewhere (the controlled tasks, the first
  prompt export, the study's documents) only their repository forms are reported. Lines that are the
  record fields of ``NATURAL_RECORDS`` (the JSON member of that name) are not reported, neither for a
  repository's name nor for a base snapshot's line (a repository's URL);
* upstream code: the check ids of the natural tasks' verifiers (B1's upstream test names) in any file,
  and the lines of their candidates' patches and of their verifiers' files (B1's overlay) everywhere except
  the study's own code (:func:`study_code`) and the controlled tasks' material, where common idioms are
  expected. A line that the repository already held at ``PRE_NATURAL_REV`` (``from pathlib import Path``),
  or held within one of its lines (D72), is an idiom and is not used. The lines of every Python file of
  their base snapshots, whatever its size, are used too where they name something of their own (a word
  that at most one line of the repository at ``PRE_NATURAL_REV`` holds,
  :func:`tracecontract.natural_privacy.distinctive_line`), and are reported
  everywhere except the study's own code and the controlled arm's outputs (:func:`base_code_scope`). A file
  that cannot be read stops the scan; a file with a NUL byte holds no line of code, and the last line of
  the output counts such files;
* @handles are reported in ``results/`` and ``experiments/`` too, where (only there: ``tasks/`` and ``data/`` keep
  their rules) CSS at-rules of HTML and CSS files and template references (``NAME=@ref``) are code, and the natural
  prompts' own words for the forms they forbid (``@handles``) are allowed by ``HANDLE_ALLOW``; e-mail addresses are
  reported by the sha256 of the address.

Each finding names its location and the natural task (or screened comment), never the window, name,
code or address. Without ``--natural-texts`` the scan, its findings and its output are as before.

This is a manual step, not a git hook: the builder runs it with the private markers
before each push (decision log D44).
"""

from __future__ import annotations

import argparse
import bisect
import functools
import hashlib
import io
import json
import re
import struct
import subprocess
import sys
import tarfile
import zlib
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tracecontract.natural_privacy import NaturalMaterial

R = Path(__file__).resolve().parents[1]

# A local part may hold "_" (and end with it); the address ends where no letter, digit or "-" follows, so that a "_"
# after it (a file name notes_<address>_x.md) ends it too.
EMAIL = re.compile(r"[A-Za-z0-9_.%+-]*[A-Za-z0-9_]@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![A-Za-z0-9-])")
# The forms of an address that are code: a decorator of pytest after a word character, "x@pytest.mark.slow", and the
# name of a citation's anchor that biblatex gives hyperref in a PDF, "cite.<refsection>@<key>" (a key with a dot in it
# would read as an address).
PYTEST_DECORATOR = re.compile(r"pytest\.(?:fixture|mark(?:\.\w+)*)")
BIBLATEX_ANCHOR = re.compile(r"cite\.\d+")
# The session-local paths: a name of a file or directory (a letter or digit in it: not a regex, not a placeholder)
# inside the temporary directory of the build's sessions or inside the build tool's hidden directory in a home named
# by its user (not ~, not a placeholder such as <you>: documentation's generic forms). Split so that the rules' own
# source does not match them.
_NAME = r"[A-Za-z0-9_.-]*[A-Za-z0-9]"
SESSION_PATH = re.compile("/tmp/claude-" + r"\d+/" + _NAME
                          + r"|(?:/root|/home/[A-Za-z0-9._-]+|/Users/[A-Za-z0-9._-]+)/\." + "claude/" + _NAME)
# The token formats that the natural sanitiser redacts by their shape (the provider tokens of
# src/tracecontract/ingest/sanitize_natural.py), one rule per kind so that a finding names it; joined, they are the
# sanitiser's pattern (TOKEN_FORMATS; tests/test_scan_tracked_files_rules.py compares the two).
TOKEN_KINDS = (
    ("GitHub token", r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}"),
    ("GitLab token", r"glpat-[A-Za-z0-9_-]{20,}"),
    ("Slack token", r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    ("AWS access key", r"(?:AKIA|ASIA)[0-9A-Z]{16}"),
    ("Google API key", r"AIza[0-9A-Za-z_-]{35}"),
    ("Google OAuth token", r"ya29\.[0-9A-Za-z_-]{20,}"),
    ("API key (sk-)", r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    ("Stripe key", r"(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}"),
    ("SendGrid key", r"SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"),
    ("Twilio key", r"(?:SK|AC)[0-9a-fA-F]{32}"),
    ("npm token", r"npm_[A-Za-z0-9]{36}"),
    ("PyPI token", r"pypi-AgE[A-Za-z0-9_-]{50,}"),
    ("Hugging Face token", r"hf_[A-Za-z0-9]{30,}"),
)
TOKEN_FORMATS = r"\b(?:" + "|".join(p for _, p in TOKEN_KINDS) + r")\b"
RULES = [
    ("session-local path", SESSION_PATH),
    ("private key", re.compile(r"-----BEGIN [A-Z0-9 ]*(?:PRIVATE|SECRET) KEY(?: BLOCK)?-----")),
    *((kind, re.compile(r"\b(?:" + p + r")\b")) for kind, p in TOKEN_KINDS),
    # The sanitiser's other shapes, as it writes them: JWTs, webhook URLs, Azure storage keys, credentials in a URL.
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("webhook URL", re.compile(r"https://(?:hooks\.slack\.com/services|(?:discord|discordapp)\.com/api/webhooks)/[\w/-]+")),
    ("Azure storage key", re.compile(r"(AccountKey=)[A-Za-z0-9+/=]{40,}")),
    ("credentials in a URL", re.compile(r"\b([a-z][a-z0-9+.-]{1,20}://)[^\s:/@'\"]+:[^\s@/'\"]+@")),
]
# Every match of RULES holds one of these strings: a line without them is not searched (a substring test is much faster
# than the rules, most of which start with \b, where the regex engine has no literal to skip to).
RULE_HINTS = (
    "/tmp/claude-", "/.claude/", "-----BEGIN ", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "glpat-", "xoxa-",
    "xoxb-", "xoxp-", "xoxr-", "xoxs-", "AKIA", "ASIA", "AIza", "ya29.", "sk-", "_live_", "_test_", "SG.", "SK", "AC",
    "npm_", "pypi-AgE", "hf_", "eyJ", "hooks.slack.com/services/", "/api/webhooks/", "AccountKey=", "://",
)
_ANY_RULE = re.compile("|".join(f"(?:{p.pattern})" for _, p in RULES))  # one search per line before the rules
_SLASHES = re.compile(r"\\+/")  # escaped slashes (JSON writes "\/", JSON inside JSON "\\\/")
# Matches of RULES that may stay, by file and matched text, each with the reason (the text split, so that this
# source does not match the rule).
ALLOW_MATCHES = {
    ("tests/test_sanitize_natural.py", "postgres://" + "admin:pa55word@"):
        "the synthetic connection string of the natural sanitiser's test, which checks that the sanitiser removes its "
        "credentials",
}
# Public strings that look like e-mail addresses, each with the reason it may stay.
ALLOW = {
    "markus@m-siemens.de": "upstream copyright notice in THIRD_PARTY_LICENSES/tinydb.txt, embedded in the HTML reports "
                           "(the MIT licence requires the notice)",
    "jane.doe@example.com": "synthetic address in a redaction test",
    "git@github.com": "SSH host name in a repository URL",
    "noreply@anthropic.com": "co-author trailer that the session's attribution rules add to every commit message",
    "noreply@github.com": "committer of the commits that GitHub itself makes: merges and edits in its web interface, "
                          "and the merge commit that a pull_request run of the workflow checks out",
    "rsk239@cornell.edu": "the author's published contact address, given by the owner for publication (decision "
                          "log D84): the author lines of the paper and README.md, CITATION.cff, pyproject.toml, "
                          "the records of that decision and the scan's test",
    "65059626+raj200501@users.noreply.github.com": "the author's GitHub no-reply address: the author and committer of "
                                                   "every commit of the repository, and the scan's tests",
}
# Allowed by domain, in the author and committer fields of a commit only (the first two lines of its record): GitHub's
# no-reply addresses, which a pull request from another account, and the merge commit that GitHub makes for its run of
# the workflow, carry in those fields. In a commit message and in a file, an address there is reported unless ALLOW
# names it.
FIELD_DOMAINS = ("users.noreply.github.com",)
# Domains reserved for documentation and testing (RFC 2606, RFC 6761): no address there belongs to anyone.
RESERVED_DOMAINS = ("example.com", "example.org", "example.net", "example", "invalid", "test", "localhost")


def _in_domains(addr: str, domains: Sequence[str]) -> bool:
    """Whether the domain of ``addr`` is one of ``domains`` or a subdomain of one (a dot boundary: no look-alike)."""
    domain = addr.rsplit("@", 1)[1].lower()
    return any(domain == d or domain.endswith("." + d) for d in domains)


def _reserved(addr: str) -> bool:
    return _in_domains(addr, RESERVED_DOMAINS)


def _allowed_address(addr: str, *, field: bool = False) -> bool:
    """Whether ``addr`` may stay: on ``ALLOW``, at a reserved domain, or (``field``: in a commit's author or committer
    field) at a domain of ``FIELD_DOMAINS``."""
    return addr.lower() in ALLOW or _reserved(addr) or (field and _in_domains(addr, FIELD_DOMAINS))
# --aidev-logins: the screening manifest with the sampled comment ids, the files whose @handles are reported, and the
# public forms of @name allowed there (code; an npm package scope in a registry URL).
AIDEV_MANIFEST = R / "data" / "manifests" / "screening_natural_aidev.json"
AIDEV_TABLES = ("pull_request", "pr_review_comments", "pr_commits", "related_issue", "issue")
# --screening-texts: the manifests whose sampled comments the screening texts must all hold (the S9 sample and its
# extension, protocol §19.2). Only the S9 sample's logins are loaded by --aidev-logins (D66).
SCREENING_MANIFESTS = (AIDEV_MANIFEST, R / "data" / "manifests" / "screening_natural_aidev_s9x.json")
HANDLE_SCOPES = ("tasks/", "data/")
HANDLE = re.compile(r"(?<![A-Za-z0-9._%+-])@[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}(?:\[bot\])?")
NPM_SCOPE = re.compile(r"(?:registry\.npmjs\.org|npmjs\.com/package)/$")
# Code words written as @word that no general rule recognises: (path prefix, word) -> why it may stay.
HANDLE_ALLOW = {
    ("tasks/CS-04/", "consumer"): "the more_itertools.consumer decorator, named in a comment of the upstream tests/test_more.py",
    ("experiments/prompts/workflows/tracecontract-brief-verification__wf_7df3c712-ef2.js", "misc"):
        "the BibTeX entry type @misc, named in a prompt that asks for BibTeX entries",
    **{("experiments/prompts/natural/", w): "the natural workflows' own privacy rules name the forms they forbid "
                                           "(\"no logins, @handles or e-mail addresses\"): a word, not a handle"
       for w in ("handle", "handles", "mention", "mentions")},
}
# --natural-texts: the further @handle scopes, where the files whose @-rules are CSS and the template references
# NAME=@ref (the natural templates) are code; tasks/ and data/ keep the rules above.
NATURAL_HANDLE_SCOPES = ("results/", "experiments/")
CSS_FILES = (".html", ".htm", ".css", ".svg")
CSS_AT_RULES = frozenset({"media", "import", "font-face", "keyframes", "supports", "page", "charset", "namespace", "layer",
                          "container", "property", "counter-style", "font-feature-values", "font-palette-values",
                          "starting-style", "scope", "document", "viewport"})
# --natural-texts: where a natural repository's name counts as a whole word: the natural arm's own files under the
# directories where natural material and natural run outputs are written (bare_name_scope), and the JSON members that
# name natural repositories by design, per file, with the reason.
NATURAL_SCOPES = ("tasks/", "data/", "results/", "experiments/")
# A directory or file named for the natural arm ("natural" as a word of its name: data/natural/, results/runs/natural-*,
# experiments/prompts/natural/, natural_tasks_index.json, screening_natural_aidev.json) or for a natural task (NP-03).
NATURAL_NAME = re.compile(r"(?:^|[^a-z])natural(?:$|[^a-z])|^np-\d+$")
# The natural arm's records whose name does not say so: the rejection ledger holds the S9 and S10 rows of the natural
# comments and families. The licence record (third_party_downloads.json) is not one of them: it names every natural
# repository by design (its url lines, NATURAL_RECORDS), so a bare name there says nothing that its URLs do not.
NATURAL_ARM_RECORDS = ("data/manifests/rejection_ledger.json",)
NATURAL_RECORDS = {
    "data/manifests/third_party_downloads.json": ("url", ("the record of the repositories fetched for the natural arm "
                                                          "names each by its URL, as the licence record requires (D50)")),
    "data/manifests/screening_natural_aidev.json": ("path", ("the S9 sample records each comment's file path (D48), "
                                                             "whose directories often bear the repository's or owner's name")),
}
# --natural-texts: where a natural task's code lines are not reported: the study's own code and the controlled tasks'
# material, which hold common idioms that upstream code shares (check ids are reported there too). The study's own code
# is its code directories (CODE_EXEMPT), and its code files elsewhere (CODE_FILES: the paper's table and figure scripts,
# the unfinished packages kept as patches). PRE_NATURAL_REV is the frozen revision of scripts/verify_frozen_inputs.py,
# from before any natural task existed (D47): a line that the repository held then is an idiom, not a natural
# repository's code.
CODE_EXEMPT = ("src/", "scripts/", "tests/", "tasks/CS-", "data/controlled/")
CODE_FILES = (("paper/", ".py"), ("docs/wip/", ".patch"))
PRE_NATURAL_REV = "c5ede4c"
# --natural-texts: where, besides the study's own code, a line of a natural task's base snapshot is not reported: the
# controlled arm's outputs (its runs' records and reports, the fresh-agent round's records, the harness validation),
# which show the controlled tasks' code and the study's tools at work, with lines that a natural repository's code
# shares (a library's traceback frame, a call of the same API). A natural run's outputs (results/runs/natural-*) are
# not among them.
CONTROLLED_OUTPUTS = ("results/runs/", "results/harbor_validation/", "data/fresh/")


def _emails(line: str):
    for m in EMAIL.finditer(line):
        addr = m.group(0)
        if m.start() > 0 and line[m.start() - 1] == "\\":
            addr = addr[1:]  # an escape sequence such as "\nalice@..." in JSON text: drop the escape letter
            if not EMAIL.fullmatch(addr):
                continue
        local, domain = addr.split("@", 1)
        if PYTEST_DECORATOR.fullmatch(domain) or BIBLATEX_ANCHOR.fullmatch(local):
            continue  # a decorator such as "x@pytest.mark.parametrize", or the anchor "cite.0@key.x", not an address
        yield addr


def _file_of(where: str) -> str:
    """The repository path of a location (``path``, ``path (blob <id>)``, ``path [part]``), for ``ALLOW_MATCHES``."""
    return where.split(" (blob ", 1)[0].split(" [", 1)[0]


# The start of a line that continues the one before: whitespace, and a comment or quote marker.
_CONTINUATION = re.compile(r"\s*(?:(?:#+|//+|%+|>+|\*+|-{2,})\s*)*")


def _split_matches(lines: list[str], private: list[re.Pattern],
                   logins: list[tuple[int, str, re.Pattern]]) -> dict[int, set[tuple[str, int]]]:
    """The private markers and logins (index, prefilter, pattern) that a line break splits: the lines are joined by one
    space, without the trailing whitespace of a line and the leading whitespace and comment or quote marker of the next
    (``_CONTINUATION``), and by a NUL around an empty line (a paragraph's end), and a match over a join counts. Returns
    {number of the line where the match starts: {("private" or "login", index)}}."""
    parts: list[str] = []
    joins: list[int] = []  # where the separator before each line after the first stands in the joined text
    pos, blank_before = 0, False
    for k, line in enumerate(lines):
        s = line.rstrip()
        if k:
            s = s[_CONTINUATION.match(s).end():]
        blank = not s.strip()
        if k:
            parts.append("\0" if blank or blank_before else " ")
            joins.append(pos)
            pos += 1
        parts.append(s)
        pos += len(s)
        blank_before = blank
    joined = "".join(parts)
    found: dict[int, set[tuple[str, int]]] = {}

    def note(m: re.Match, key: tuple[str, int]) -> None:
        j = bisect.bisect_left(joins, m.start())  # the separators before the match's start: its line is j + 1
        if j < len(joins) and joins[j] < m.end():  # it covers the separator after that line
            found.setdefault(j + 1, set()).add(key)

    for i, pat in enumerate(private):
        for m in pat.finditer(joined):
            note(m, ("private", i))
    low = joined.lower() if logins else ""
    for i, login, pat in logins:
        if login in low:
            for m in pat.finditer(joined):
                note(m, ("login", i))
    return found


def _code_handle(line: str, m: re.Match, *, decorators: bool, allow: frozenset[str], css: bool = False,
                 assignments: bool = False) -> bool:
    """An @word that is code or a public form, not a handle. ``css``: a CSS at-rule (an HTML or CSS file);
    ``assignments``: a template reference ``NAME=@ref``."""
    from tracecontract.ingest.pseudonymize_pr import in_decorator_position, is_code_at

    at = m.start()
    return (is_code_at(line, at, m.end()) or m.group(0)[1:].lower() in allow
            or (decorators and in_decorator_position(line, at)) or bool(NPM_SCOPE.search(line, 0, at))
            or (css and m.group(0)[1:].lower() in CSS_AT_RULES)
            or (assignments and at >= 2 and line[at - 1] == "=" and (line[at - 2].isalnum() or line[at - 2] == "_")))


def handle_scope(path: str, *, natural: bool = False) -> tuple[bool, frozenset[str]]:
    """Whether @handles are reported in ``path`` (with ``natural``, also under ``NATURAL_HANDLE_SCOPES``), and the code
    words allowed there."""
    scopes = HANDLE_SCOPES + (NATURAL_HANDLE_SCOPES if natural else ())
    return path.startswith(scopes), frozenset(w for (prefix, w) in HANDLE_ALLOW if path.startswith(prefix))


def email_hash(addr: str) -> str:
    """How a finding names an e-mail address under --natural-texts: the start of the sha256 of the address, lower-cased."""
    return hashlib.sha256(addr.lower().encode("utf-8")).hexdigest()[:16]


def scan_text(text: str, where: str, private: list[re.Pattern], logins: list[tuple[str, re.Pattern]] | None = None,
              handles: bool = False, *, decorators: bool = False, allow: frozenset[str] = frozenset(),
              hash_emails: bool = False, css: bool = False, assignments: bool = False, fields: int = 0,
              wrapped: bool = True) -> int:
    """Report and count the findings in ``text``; ``decorators``: a Python file, whose decorator lines are code.

    ``fields``: how many first lines are a commit's author and committer fields, where an address at a domain of
    ``FIELD_DOMAINS`` is allowed. ``wrapped``: also report a private marker or login that a line break splits
    (:func:`_split_matches`); off for the text of a binary file, whose lines are not a paragraph's.

    ``hash_emails``, ``css`` and ``assignments`` are the refinements of --natural-texts: an e-mail address is named by
    :func:`email_hash`; a CSS at-rule and a template reference ``NAME=@ref`` are code (:func:`_code_handle`)."""
    hits = 0
    lines = text.splitlines()
    low_text = text.lower() if logins else ""
    present = [(i, login, pat) for i, (login, pat) in enumerate(logins or []) if login in low_text]
    # A login of one word cannot match over a line break, which the joined text replaces by a space; a name can.
    names = [x for x in present if r"\s+" in x[2].pattern]
    split = _split_matches(lines, private, names) if wrapped and len(lines) > 1 and (private or names) else {}
    file = _file_of(where)
    plain_text = _SLASHES.sub("/", text) if "\\" in text else text  # escaped slashes stand for slashes
    hints = [h for h in RULE_HINTS if h in plain_text]
    for n, line in enumerate(lines, 1):
        plain = _SLASHES.sub("/", line) if "\\" in line else line
        if hints and any(h in plain for h in hints) and _ANY_RULE.search(plain):
            for name, pat in RULES:
                if any((file, m.group(0)) not in ALLOW_MATCHES for m in pat.finditer(plain)):
                    print(f"{where}:{n}: {name}")
                    hits += 1
        for addr in _emails(line) if "@" in line else ():
            if not _allowed_address(addr, field=n <= fields):
                print(f"{where}:{n}: e-mail address " + (f"(sha256 {email_hash(addr)})" if hash_emails else addr))
                hits += 1
        found = split.get(n, ())
        for i, pat in enumerate(private):
            if pat.search(line) or (plain is not line and pat.search(plain)) or ("private", i) in found:
                print(f"{where}:{n}: private marker #{i}")
                hits += 1
        low = line.lower() if present else ""
        for i, login, pat in present:
            if (login in low and pat.search(line)) or ("login", i) in found:
                print(f"{where}:{n}: aidev login #{i}")
                hits += 1
        if handles:
            for m in HANDLE.finditer(line):
                if not _code_handle(line, m, decorators=decorators, allow=allow, css=css, assignments=assignments):
                    print(f"{where}:{n}: @handle")  # the handle itself is not repeated
                    hits += 1
    return hits


def bare_name_scope(path: str) -> bool:
    """Whether a natural repository's name counts as a whole word in ``path``: a path under ``NATURAL_SCOPES`` with a
    directory or file named for the natural arm or for a natural task (``NATURAL_NAME``), or one of the natural arm's
    records whose name does not say so (``NATURAL_ARM_RECORDS``)."""
    return path in NATURAL_ARM_RECORDS or (
        path.startswith(NATURAL_SCOPES) and any(NATURAL_NAME.search(part.lower()) for part in path.split("/")))


def study_code(path: str) -> bool:
    """Whether ``path`` is the study's own code or the controlled tasks' material, where a natural task's code lines are
    not reported (``CODE_EXEMPT``, ``CODE_FILES``)."""
    return path.startswith(CODE_EXEMPT) or any(path.startswith(d) and path.endswith(s) for d, s in CODE_FILES)


def base_code_scope(path: str | None) -> bool:
    """Whether a line of a natural task's base snapshot is reported in ``path`` (None: commit metadata): everywhere but
    the study's own code (:func:`study_code`) and the controlled arm's outputs (``CONTROLLED_OUTPUTS``), a natural
    run's outputs excepted."""
    if path is None:
        return True
    return not study_code(path) and not (path.startswith(CONTROLLED_OUTPUTS) and not bare_name_scope(path))


def sampled_comment_ids(manifests: Sequence[Path] | None = None) -> list[int]:
    """The sampled comment ids that the screening manifests record (default ``SCREENING_MANIFESTS``): the S9 funnel
    manifest's ``sample.rows`` and the extension manifest's ``rows``, in order, each once."""
    out: dict[int, None] = {}
    for m in SCREENING_MANIFESTS if manifests is None else manifests:
        d = json.loads(Path(m).read_text(encoding="utf-8"))
        sample = d.get("sample") if isinstance(d.get("sample"), dict) else {}
        rows = sample["rows"] if "rows" in sample else d["rows"]
        out.update((int(r["comment_id"]), None) for r in rows)
    return list(out)


@functools.lru_cache(maxsize=4)
def pre_natural_lines(rev: str = PRE_NATURAL_REV) -> frozenset[str] | None:
    """The lines of the repository at ``rev`` (:func:`tracecontract.natural_privacy.generic_lines`), read with ``git
    archive`` once per process; None if git cannot read ``rev`` (a clone without that commit)."""
    from tracecontract.natural_privacy import generic_lines

    try:
        tar = subprocess.run(["git", "archive", "--format=tar", rev], cwd=R, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    texts = []
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        for member in tf:
            f = tf.extractfile(member) if member.isfile() else None
            data = f.read() if f is not None else b""
            if data and b"\0" not in data:
                texts.append(data.decode("utf-8", errors="replace"))
    return generic_lines(texts)


def natural_material(tasks_root: str | Path, screening: Iterable[str | Path] = (), *,
                     manifests: Sequence[Path] | None = None, distinctive_base: bool = True) -> NaturalMaterial:
    """The windows, short texts, repositories, code lines and check ids of every task directory under ``tasks_root``
    (relative to the repository or absolute), with those of the screening text files ``screening``; the lines that the
    repository held at ``PRE_NATURAL_REV`` are cut out of the texts and are no code line; ``distinctive_base``: only the
    base snapshots' lines that name something of their own are looked for (the scan's rule). With ``screening``, the files
    must hold every comment id of ``manifests`` (default ``SCREENING_MANIFESTS``). The checks fail closed:
    FileNotFoundError without a task directory or when no directory holds a task; ValueError on a task file or
    screening text file that cannot be read, on a base snapshot that a task records but that is missing or holds no code
    line, and on screening texts that lack a sampled comment; each message names the option."""
    from tracecontract.natural_privacy import MaterialError, NaturalMaterial

    root = Path(tasks_root)
    files = [Path(p) if Path(p).is_absolute() else R / p for p in screening]
    try:
        nm = NaturalMaterial.load(root if root.is_absolute() else R / root, screening=files,
                                  generic=pre_natural_lines() or frozenset(), distinctive_base=distinctive_base)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"--natural-texts: {exc}") from None
    except MaterialError as exc:
        raise ValueError(f"--natural-texts: {exc}") from None
    except ValueError as exc:
        raise ValueError(f"--screening-texts: {exc}") from None
    if files:
        manifests = SCREENING_MANIFESTS if manifests is None else manifests
        missing = [c for c in sampled_comment_ids(manifests) if c not in nm.screened]
        if missing:
            raise ValueError(f"--screening-texts: the texts lack {len(missing)} sampled comment(s) of "
                             f"{', '.join(Path(m).name for m in manifests)}; give the texts of every sample")
    return nm


def _record_line(line: str, key: str) -> bool:
    """``line`` is the JSON member ``"<key>": "<string>"`` alone (a record field of ``NATURAL_RECORDS``)."""
    return re.fullmatch(rf'\s*"{re.escape(key)}"\s*:\s*"(?:[^"\\]|\\.)*"\s*,?\s*', line) is not None


def scan_natural(text: str, where: str, path: str | None, natural: NaturalMaterial) -> int:
    """Report and count the natural material in ``text`` (--natural-texts): windows and short texts of the natural
    texts, the natural repositories' owners and names, and the natural tasks' code lines (of their patches and
    verifiers, and of their base snapshots) and check ids. ``path`` (None for commit metadata) decides whether a bare
    repository name counts (:func:`bare_name_scope`), which lines are records (``NATURAL_RECORDS``, where neither a
    repository's name nor a base snapshot's line is reported) and whether code lines are reported (:func:`study_code`,
    :func:`base_code_scope`). One finding per line and kind (a line of a patch is not reported again as its base
    snapshot's); the window, name, owner or code is not repeated."""
    from tracecontract.natural_privacy import line_number, text_views

    hits = 0
    reported: set[tuple[int, str]] = set()
    lines: list[str] | None = None
    views = text_views(text)

    def report_line(n: int, what: str) -> None:
        nonlocal hits
        if (n, what) not in reported:
            reported.add((n, what))
            print(f"{where}:{n}: {what}")
            hits += 1

    def report(offset: int, what: str) -> None:
        report_line(line_number(text, offset), what)

    windows: dict[tuple[int, str], bool] = {}  # (line, natural text's source) -> whether a window, not a whole text
    for offset, kind, source in natural.windows.find(text, views):
        key = (line_number(text, offset), source)
        windows[key] = windows.get(key, False) or kind != "whole"
    for (n, source), window in sorted(windows.items()):  # one finding per line and source
        report_line(n, f"natural {'text window' if window else 'short text'} ({source})")
    record = NATURAL_RECORDS.get(path or "")
    for offset, kind, repo in natural.repos.find(text, bare=path is not None and bare_name_scope(path)):
        if record is not None:
            lines = text.splitlines() if lines is None else lines
            if _record_line(lines[line_number(text, offset) - 1], record[0]):
                continue
        what = "natural repository owner in a URL" if kind == "owner" else "natural repository name"
        report(offset, f"{what} ({', '.join(repo.task_ids)})")
    for offset, task in natural.check_ids.find(text, views):
        report(offset, f"check id of a natural task ({task})")
    code: set[tuple[int, str]] = set()  # (line, task): a patch's line is often its base snapshot's line too
    if path is None or not study_code(path):
        for offset, task in natural.code.find(text, views):
            code.add((line_number(text, offset), task))
            report(offset, f"code line of a natural task ({task})")
    if base_code_scope(path):
        for offset, task in natural.base_code.find(text, views):
            n = line_number(text, offset)
            if (n, task) in code:
                continue
            if record is not None:  # a record field that names the repository by design (its URL) is no code of it
                lines = text.splitlines() if lines is None else lines
                if _record_line(lines[n - 1], record[0]):
                    continue
            report_line(n, f"code line of a natural task's base snapshot ({task})")
    return hits


# --------------------------------------------------------------------------------------------- the text of binary files

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# The chunks of a PNG that hold its image data (compressed pixels, also an animated PNG's frames): not text.
PNG_IMAGE_CHUNKS = (b"IDAT", b"fdAT")
PRINTABLE_RUN = re.compile(rb"[\x20-\x7e]{4,}")  # as strings(1) reads a binary file: 4 or more printable ASCII bytes
_CONTROL = re.compile(rb"[\x00-\x08\x0e-\x1f\x7f]")
_PDF_STREAM = re.compile(rb">>\s*stream(?:\r\n|\r|\n)")  # a stream's data starts after its dictionary
_PDF_OBJ = re.compile(rb"\b\d+\s+\d+\s+obj\b")  # the header of an object
_PDF_LENGTH = re.compile(rb"/Length\s+(\d+)\b(?!\s+\d+\s+R\b)")  # a direct length (an indirect one is not read)
_PDF_FILTER = re.compile(rb"/Filter\s*(\[[^\]]*\]|/[^\s/\[\]<>()]+)")
_PDF_IMAGE = re.compile(rb"/Subtype\s*/Image\b")
_PDF_FONT = re.compile(rb"/Length[123]\b|/Subtype\s*/(?:Type1C|CIDFontType0C|OpenType)\b")
_PDF_XREF = re.compile(rb"/Type\s*/XRef\b")
_PDF_LITERAL = re.compile(rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)", re.DOTALL)  # one level of nested parentheses
_PDF_HEX = re.compile(rb"(?<!<)<([0-9A-Fa-f\s]+)>(?!>)")
_PDF_ESCAPES = {ord("n"): b"\n", ord("r"): b"\r", ord("t"): b"\t", ord("b"): b"\b", ord("f"): b"\f", 10: b"", 13: b""}
# Counts of what the scan read in binary files and what it left out, for the last line of the output (main resets it).
BINARY: Counter = Counter()


def _text_of(data: bytes) -> str:
    """``data`` as text: decoded, if it is UTF-8 (ASCII included) without control characters other than whitespace;
    else its printable runs (``PRINTABLE_RUN``), one per line."""
    if not _CONTROL.search(data):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            pass
    return "\n".join(m.group().decode("ascii") for m in PRINTABLE_RUN.finditer(data))


def _inflate(data: bytes) -> bytes | None:
    """zlib data inflated (bytes after its end are left out), or None if it does not inflate."""
    try:
        return zlib.decompressobj().decompress(data)
    except zlib.error:
        return None


def _pdf_decode(raw: bytes) -> str:
    """A PDF string's bytes as text: UTF-16 or UTF-8 after a byte-order mark, else PDFDocEncoding (read as Latin-1)."""
    if raw.startswith((b"\xfe\xff", b"\xff\xfe")):
        return raw[2:].decode("utf-16-be" if raw[0] == 0xFE else "utf-16-le", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    return raw.decode("latin-1")


def _pdf_literal(body: bytes) -> bytes:
    """The bytes of a literal string (``body``: without its parentheses): its escapes resolved."""
    out, i = bytearray(), 0
    while i < len(body):
        if body[i] != 0x5C or i + 1 == len(body):  # not a backslash
            out.append(body[i])
            i += 1
            continue
        j = i + 1
        while j < len(body) and j < i + 4 and 0x30 <= body[j] <= 0x37:  # up to three octal digits
            j += 1
        if j > i + 1:
            out.append(int(body[i + 1:j], 8) & 0xFF)
            i = j
        else:
            out += _PDF_ESCAPES.get(body[i + 1], body[i + 1:i + 2])
            i += 2
    return bytes(out)


def _pdf_strings(data: bytes, label: str, base: int | None) -> list[tuple[str, str]]:
    """The strings of PDF syntax in ``data`` whose text differs from their bytes (a literal string with an escape, a hex
    string), decoded: (location, text). ``base``: where ``data`` starts in the file (None in an inflated stream, whose
    strings are named by the stream and their place in its data)."""
    found = [(m.start(), _pdf_literal(m.group()[1:-1])) for m in _PDF_LITERAL.finditer(data) if b"\\" in m.group()]
    for m in _PDF_HEX.finditer(data):
        digits = re.sub(rb"\s", b"", m.group(1))
        found.append((m.start(), bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode("ascii"))))
    out = []
    for at, raw in sorted(found):
        text = _pdf_decode(raw)
        if text.strip():
            out.append((f"PDF string at byte {base + at}" if base is not None else f"{label}, string at byte {at}",
                        text))
    return out


def _pdf_texts(data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """The text of a PDF (see the module docstring), and what was left out."""
    segments: list[tuple[str, str]] = []
    skipped: list[str] = []

    def own_text(start: int, end: int) -> None:  # the PDF's own text: objects, dictionaries, cross-reference, trailer
        chunk = data[start:end]
        if chunk.strip():
            segments.append((f"PDF text at byte {start}", _text_of(chunk)))
            segments.extend(_pdf_strings(chunk, "", start))

    pos = 0
    while (m := _PDF_STREAM.search(data, pos)) is not None:
        start = m.end()
        headers = list(_PDF_OBJ.finditer(data, pos, m.start()))
        head = data[headers[-1].end() if headers else pos:m.end()]  # the stream's dictionary, after "<n> <g> obj"
        end = None
        if (length := _PDF_LENGTH.search(head)) is not None:
            e = start + int(length.group(1))
            if re.match(rb"\s*endstream", data[e:e + 32]):
                end = e
        if end is None:  # an indirect or wrong length: up to the next endstream, without the line break before it
            e = data.find(b"endstream", start)
            end = len(data) if e < 0 else e - (2 if data[e - 2:e] == b"\r\n" else 1 if data[e - 1:e] in b"\r\n" else 0)
        own_text(pos, start)
        _pdf_stream(head, data[start:end], start, segments, skipped)
        pos = end
    own_text(pos, len(data))
    return segments, skipped


def _pdf_stream(head: bytes, body: bytes, at: int, segments: list[tuple[str, str]], skipped: list[str]) -> None:
    """Add the text of one stream (its dictionary ``head``, its data ``body`` at byte ``at``), or what it is that was
    left out: an image, a font program (but a Type 1 font's clear text), a cross-reference stream, a filter that is not
    FlateDecode alone, data that does not inflate."""
    label = f"PDF stream at byte {at}"
    if _PDF_IMAGE.search(head):
        skipped.append("PDF image(s)")
        return
    if _PDF_XREF.search(head):
        skipped.append("PDF cross-reference stream(s)")
        return
    f = _PDF_FILTER.search(head)
    filters = re.findall(rb"/([^\s/\[\]<>()]+)", f.group(1)) if f else []
    if filters not in ([], [b"FlateDecode"]):
        skipped.append("PDF stream(s) with another filter")
        return
    decoded = _inflate(body) if filters else body
    if decoded is None:
        skipped.append("PDF stream(s) that do not inflate")
        return
    if _PDF_FONT.search(head):
        cut = decoded.find(b"eexec")
        if cut < 0:
            skipped.append("PDF font program(s)")
            return
        skipped.append("PDF font program(s) past the clear text")
        decoded = decoded[:cut]
    segments.append((label, _text_of(decoded)))
    segments.extend(_pdf_strings(decoded, label, None))


def _png_chunk_text(kind: bytes, body: bytes) -> str | None:
    """The text of one PNG chunk: a text chunk's keyword and text (inflated where compressed), an ICC profile's name and
    inflated profile, any other chunk's data (:func:`_text_of`); None if compressed text does not inflate."""
    key, _, rest = body.partition(b"\0")
    if kind == b"tEXt":
        return f"{key.decode('latin-1')}: {rest.decode('latin-1')}"
    if kind in (b"zTXt", b"iCCP"):
        inflated = _inflate(rest[1:])  # after the compression method
        if inflated is None:
            return None
        return (f"{key.decode('latin-1')}: {inflated.decode('latin-1')}" if kind == b"zTXt"
                else f"{key.decode('latin-1')}\n{_text_of(inflated)}")
    if kind == b"iTXt":
        compressed, rest = rest[:1] == b"\1", rest[2:]  # the compression flag and method
        _lang, _, rest = rest.partition(b"\0")
        translated, _, text = rest.partition(b"\0")
        if compressed and (text := _inflate(text)) is None:
            return None
        name = key.decode("latin-1") + (f" ({translated.decode('utf-8', errors='replace')})" if translated else "")
        return f"{name}: {text.decode('utf-8', errors='replace')}"
    return _text_of(body)


def _png_texts(data: bytes) -> tuple[list[tuple[str, str]], list[str]] | None:
    """The text of a PNG's chunks (see the module docstring), and what was left out; None if the chunks do not parse."""
    segments: list[tuple[str, str]] = []
    skipped: list[str] = []
    i = len(PNG_SIGNATURE)
    while i < len(data):
        if i + 12 > len(data):
            return None
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        if not kind.isalpha() or i + 12 + n > len(data):
            return None
        body = data[i + 8:i + 8 + n]
        if kind in PNG_IMAGE_CHUNKS:
            skipped.append("PNG image data chunk(s)")
        elif (text := _png_chunk_text(kind, body)) is None:
            skipped.append("PNG chunk(s) that do not inflate")
        elif text.strip():
            segments.append((f"PNG {kind.decode('ascii')} chunk at byte {i}", text))
        i += 12 + n
        if kind == b"IEND":
            segments.extend(_runs(data, i))  # bytes after the end of the image
            break
    return segments, skipped


def _runs(data: bytes, start: int = 0) -> list[tuple[str, str]]:
    """The printable runs of ``data`` from byte ``start``, each named by the byte where it starts."""
    return [(f"byte {m.start()}", m.group().decode("ascii")) for m in PRINTABLE_RUN.finditer(data, start)]


def binary_texts(data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """The text that a binary file holds, as (location, text) parts, and the parts left out, one entry each (see the
    module docstring): a PDF's text and streams, a PNG's chunks, the printable runs of any other binary file."""
    if b"%PDF-" in data[:1024]:  # readers accept other bytes before the header, within the first 1024
        return _pdf_texts(data)
    if data.startswith(PNG_SIGNATURE) and (png := _png_texts(data)) is not None:
        return png
    return _runs(data), []


def scan_file(where: str, data: bytes, private: list[re.Pattern], logins: list[tuple[str, re.Pattern]],
              natural: NaturalMaterial | None = None, *, aidev: bool = False) -> int:
    """Report and count the findings in one file version at ``where`` (a repository path, or a path and a blob id): its
    path, then its text; the text of a binary file (:func:`binary_texts`) with the generic rules and the private
    markers only. ``aidev``: --aidev-logins was given; ``natural``: --natural-texts."""
    path = where.split(" (blob ")[0]
    ext = natural is not None
    hits = scan_text(path, f"{where} [path]", private, logins, hash_emails=ext)
    if natural is not None:
        hits += scan_natural(path, f"{where} [path]", path, natural)
    if b"\0" in data:
        segments, skipped = binary_texts(data)
        BINARY["file"] += 1
        BINARY.update(skipped)
        for label, text in segments:
            hits += scan_text(text, f"{where} [{label}]", private, hash_emails=ext, wrapped=False)
        return hits
    in_scope, allow = handle_scope(path, natural=ext)
    added = ext and path.startswith(NATURAL_HANDLE_SCOPES)  # the scopes --natural-texts adds, with their code forms
    text = data.decode("utf-8", errors="replace")
    hits += scan_text(text, where, private, logins, handles=(aidev or ext) and in_scope,
                      decorators=path.endswith((".py", ".pyi")), allow=allow, hash_emails=ext,
                      css=added and path.endswith(CSS_FILES), assignments=added)
    if natural is not None:
        hits += scan_natural(text, where, path, natural)
    return hits


def login_patterns(logins: list[str]) -> list[tuple[str, re.Pattern]]:
    """(lower-case prefilter, whole-word pattern in any case) per login or name; a login inside a longer login or
    identifier does not count, and the words of a name may be separated by any whitespace. The plain substring test
    of the prefilter (the login, or a name's first word) runs first, as it is much faster than the pattern."""
    out = []
    for x in logins:
        words = x.split()
        body = r"\s+".join(map(re.escape, words))
        out.append((words[0].lower(), re.compile(r"(?<![A-Za-z0-9_-])" + body + r"(?![A-Za-z0-9_-])", re.IGNORECASE)))
    return out


def aidev_logins(data_dir: str | Path, manifest: Path = AIDEV_MANIFEST) -> list[str]:
    """Every login and git author name connected to the PRs of the sampled comments (see the module docstring),
    read from the parquet files now and kept in memory only; one spelling per login or name, sorted."""
    import duckdb  # the data extra; needed only with --aidev-logins

    from tracecontract.ingest.pseudonymize_pr import AGENT_HANDLES

    ids = [r["comment_id"] for r in json.loads(manifest.read_text(encoding="utf-8"))["sample"]["rows"]]
    con = duckdb.connect()
    for t in AIDEV_TABLES:
        src = (Path(data_dir) / f"{t}.parquet").as_posix().replace("'", "''")
        con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet('{src}')")
    bots = {b for (b,) in con.execute("""SELECT DISTINCT lower("user") FROM pr_review_comments
                                         WHERE user_type = 'Bot' AND "user" IS NOT NULL""").fetchall()}
    con.execute("""CREATE TEMP TABLE prs AS SELECT DISTINCT p.id AS pr_id, p."user" AS pr_user, p.repo_url, p.number
        FROM pr_review_comments c JOIN pull_request p ON c.pull_request_url = p.repo_url || '/pulls/' || p.number::VARCHAR
        WHERE c.id IN (SELECT unnest(?::BIGINT[]))""", [ids])
    rows = con.execute("""SELECT x FROM (
            SELECT c."user" AS x FROM pr_review_comments c
                JOIN prs ON c.pull_request_url = prs.repo_url || '/pulls/' || prs.number::VARCHAR
            UNION SELECT pr_user FROM prs
            UNION SELECT i."user" FROM related_issue r JOIN issue i ON i.id = r.issue_id WHERE r.pr_id IN (SELECT pr_id FROM prs)
            UNION SELECT author FROM pr_commits WHERE pr_id IN (SELECT pr_id FROM prs)
            UNION SELECT committer FROM pr_commits WHERE pr_id IN (SELECT pr_id FROM prs)
            UNION SELECT owner FROM (SELECT DISTINCT split_part(repo_url, '/', 5) AS owner FROM prs)
                WHERE lower(owner) IN (SELECT lower("user") FROM pull_request UNION SELECT lower("user") FROM pr_review_comments
                                       UNION SELECT lower("user") FROM issue UNION SELECT lower(author) FROM pr_commits
                                       UNION SELECT lower(committer) FROM pr_commits))
        WHERE x IS NOT NULL AND trim(x) <> ''""").fetchall()
    out: dict[str, str] = {}
    for (x,) in rows:
        key = " ".join(x.split()).lower()
        if key.endswith("[bot]") or key in bots or key.removesuffix("[bot]") in AGENT_HANDLES or key == "web-flow":
            continue
        out.setdefault(key, " ".join(x.split()))
    return sorted(out.values(), key=str.lower)


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=R, capture_output=True, check=True).stdout


def working_tree() -> list[tuple[str, bytes]]:
    out = _git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    files = []
    for p in out.decode().split("\0"):
        f = R / p
        if p and f.is_file():
            files.append((p, f.read_bytes()))
    return files


def pushed_blobs(all_history: bool, since: str | None = None) -> list[tuple[str, bytes]]:
    rng = _push_range(all_history, since)
    seen, out = set(), []
    for line in _git("rev-list", "--objects", *rng).decode().splitlines():
        parts = line.split(" ", 1)
        if len(parts) != 2 or parts[0] in seen:
            continue
        sha, path = parts
        if _git("cat-file", "-t", sha).strip() != b"blob":
            continue
        seen.add(sha)
        out.append((f"{path} (blob {sha[:10]})", _git("cat-file", "blob", sha)))
    return out


def _push_range(all_history: bool, since: str | None = None) -> list[str]:
    if all_history:
        return ["--all"]
    if since is not None:
        return [f"{since}..HEAD"]
    up = subprocess.run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], cwd=R,
                        capture_output=True, text=True, check=False)
    return [f"{up.stdout.strip()}..HEAD"] if up.returncode == 0 and up.stdout.strip() else ["HEAD"]


def pushed_metadata(all_history: bool, since: str | None = None) -> list[tuple[str, str, int]]:
    """Commit messages and author/committer fields of the pushed commits, tag names and messages, the branch name, as
    (location, text, number of first lines that are a commit's author and committer fields)."""
    out = []
    log = _git("log", "--format=%H%x00%an <%ae>%n%cn <%ce>%n%B%x01",
               *_push_range(all_history, since)).decode("utf-8", errors="replace")
    for rec in log.split("\x01"):
        if "\x00" in rec:
            sha, text = rec.strip().split("\x00", 1)
            out.append((f"commit {sha[:10]} [message and author fields]", text, 2))
    tags = _git("for-each-ref", "--format=%(refname)%0a%(contents)", "refs/tags").decode("utf-8", errors="replace")
    if tags.strip():
        out.append(("tags [names and messages]", tags, 0))
    out.append(("current branch [name]", _git("rev-parse", "--abbrev-ref", "HEAD").decode().strip(), 0))
    return out


def load_private(path: str | Path) -> list[re.Pattern]:
    """The private markers of ``--private-markers`` (``{"forbidden": [regex, ...]}``), case-insensitive."""
    return [re.compile(x, re.IGNORECASE) for x in json.loads(Path(path).read_text(encoding="utf-8")).get("forbidden", [])]


def parser() -> argparse.ArgumentParser:
    """The command line. Unknown options, options abbreviated or misspelled, and options without their value are usage
    errors (exit status 2), so that a mistyped option of the full scan never leaves a narrower scan that passes."""
    ap = argparse.ArgumentParser(prog="scan_tracked_files.py", description=__doc__.split("\n\n")[0],
                                 allow_abbrev=False)
    ap.add_argument("--private-markers", metavar="FILE",
                    help='a JSON file {"forbidden": [regex, ...]} kept outside the repository')
    scope = ap.add_mutually_exclusive_group()
    scope.add_argument("--all-history", action="store_true",
                       help="scan every commit of every branch, not only the commits a push would send (audit mode)")
    scope.add_argument("--since", metavar="REV",
                       help="scan the commits in REV..HEAD instead of the commits a push would send")
    ap.add_argument("--aidev-logins", metavar="DIR",
                    help="the directory of the AIDev parquet files: add the logins of the first S9 sample's PRs")
    ap.add_argument("--natural-texts", metavar="DIR", help="the natural tasks (data/natural/tasks): add their checks")
    ap.add_argument("--screening-texts", metavar="FILE", action="append", default=[],
                    help="a JSONL file of sampled comment texts (repeatable; needs --natural-texts)")
    return ap


def scan_repository(private: list[re.Pattern], logins: list[tuple[str, re.Pattern]], natural: NaturalMaterial | None,
                    *, aidev: bool, all_history: bool, since: str | None = None) -> int:
    """Report and count the findings in the working tree, the file versions a push would send (the whole history with
    ``all_history``, the commits in ``since..HEAD`` with ``since``) and the push metadata (see the module docstring)."""
    hits = 0
    for where, data in working_tree() + pushed_blobs(all_history, since):
        hits += scan_file(where, data, private, logins, natural, aidev=aidev)
    for where, text, fields in pushed_metadata(all_history, since):
        hits += scan_text(text, where, private, logins, hash_emails=natural is not None, fields=fields)
        if natural is not None:
            hits += scan_natural(text, where, None, natural)
    return hits


def binary_summary(counts: Counter) -> str:
    """What the scan read in binary files and what it left out (``BINARY``), for the last line of the output."""
    left = sorted((k, n) for k, n in counts.items() if k != "file")
    return (f"; the text of {counts['file']} binary file version(s)"
            + (" (not read: " + ", ".join(f"{n} {k}" for k, n in left) + ")" if left else ""))


def natural_summary(natural: NaturalMaterial) -> str:
    """What the natural checks read, for the scan's last line."""
    w = natural.windows
    return (f"natural texts of {len(natural.task_ids)} task(s) and {len(natural.screened)} screened comment(s) "
            f"({w.n_texts} text(s), {w.n_char_windows} character and {w.n_word_windows} word window(s), {w.n_whole} short "
            f"text(s) matched whole"
            + (f", {w.n_idioms} screened short text(s) left out as idioms of the repository at {PRE_NATURAL_REV}"
               if w.n_idioms else "")
            + f"), {len(natural.repos.repos)} natural repositories, {natural.code.n_needles} code "
            f"line(s) of patches and verifiers, {natural.base_code.n_needles} code line(s) of "
            f"{len(natural.base_snapshots)} base snapshot(s) and {natural.check_ids.n_needles} check id(s)"
            + (f" ({len(natural.binary)} binary file(s) not read as code)" if natural.binary else "")
            + ("" if natural.screened else " (no screening texts given: the sampled comments that no natural task holds "
                                           "were not checked)"))


def main(*args: str) -> int:
    a = parser().parse_args(list(args))
    private: list[re.Pattern] = load_private(a.private_markers) if a.private_markers is not None else []
    screening = a.screening_texts
    if screening and a.natural_texts is None:
        raise SystemExit("scan_tracked_files: --screening-texts needs --natural-texts")
    aidev = a.aidev_logins is not None
    logins = login_patterns(aidev_logins(a.aidev_logins)) if aidev else []
    natural = None
    if a.natural_texts is not None:
        try:
            natural = natural_material(a.natural_texts, screening)
        except (FileNotFoundError, ValueError) as exc:  # fail closed: nothing is scanned against less than the tasks hold
            raise SystemExit(f"scan_tracked_files: {exc}") from None
    if a.since is not None and subprocess.run(["git", "cat-file", "-e", f"{a.since}^{{commit}}"], cwd=R,
                                              capture_output=True, check=False).returncode != 0:
        raise SystemExit(f"scan_tracked_files: --since {a.since}: not a commit of this clone "
                         "(a shallow clone needs git fetch --unshallow)")
    BINARY.clear()
    hits = scan_repository(private, logins, natural, aidev=aidev, all_history=a.all_history, since=a.since)
    commits = "the whole history" if a.all_history else \
        f"the commits since {a.since}" if a.since is not None else "the commits a push would send"
    scope = f"the working tree and {commits} (contents, paths, commit messages and author fields, tags)"
    scope += binary_summary(BINARY) if BINARY["file"] else ""
    extra = (f"; {len(logins)} AIDev login(s) and name(s) connected to the sampled PRs, @handles in "
             f"{' and '.join(HANDLE_SCOPES)}") if aidev and natural is None else ""
    if aidev and natural is not None:
        extra = f"; {len(logins)} AIDev login(s) and name(s) connected to the sampled PRs"
    if natural is not None:
        extra += f"; {natural_summary(natural)}, @handles in {', '.join(HANDLE_SCOPES + NATURAL_HANDLE_SCOPES)}"
    print(f"scan: {hits} finding(s) in {scope}" + ("" if private else " (no private markers given)") + extra)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
