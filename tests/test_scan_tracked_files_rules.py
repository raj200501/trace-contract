"""The generic rules of scripts/scan_tracked_files.py, as decision log D107 lists them: the session-local paths of
the build environment in every form, the text that binary files hold (PDF objects and streams, PNG text chunks, the
printable runs of other binary files), GitHub's no-reply addresses, the private-key headers and the token formats of
the natural sanitiser, names wrapped over two lines, the exact exception of pytest's decorators and addresses joined
to an underscore.

Every planted value is synthetic and assembled at run time, so that this file holds nothing that the scan reports (the
scan of the repository reads this file too). Offline and fast.
"""

from __future__ import annotations

import importlib.util
import re
import struct
import subprocess
import zlib
from collections import Counter
from pathlib import Path

import pytest

from tracecontract.ingest import sanitize_natural

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("scan_tracked_files_rules", ROOT / "scripts" / "scan_tracked_files.py")
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)

AT = "@"
TMP = "/tmp/" + "claude-"  # the session's temporary directory, split as the scanner splits its own rule
HOME = "/root/" + ".claude/"  # the session records and configuration
SESSION = "0f0e0d0c-0b0a-4009-8008-070605040302"  # a synthetic session id
# The author's GitHub no-reply address, the author and committer of every commit of the repository.
NOREPLY = "65059626+raj200501" + AT + "users.noreply.github.com"
MARKER = re.compile("zebra" + "corn", re.IGNORECASE)  # a private marker, as --private-markers loads it


def _findings(capsys, text: str, where: str = "docs/notes.md", private=(), **kw) -> list[str]:
    """The findings of scan_text on ``text``, one per output line, after checking that the count matches."""
    n = scan.scan_text(text, where, list(private), **kw)
    out = capsys.readouterr().out.splitlines()
    assert n == len(out), out
    return out


# ------------------------------------------------------------------------------------------------- session-local paths

SESSION_PATHS = [
    f"{TMP}0/s/100000000001/scratchpad/notes/a.md",  # a scratch directory of the newer form (a synthetic id)
    f"see {TMP}0/s/100000000001/tasks/b1.output",  # a background task's output beside it
    f"{TMP}1000/-home-user-trace-contract/{SESSION}/scratchpad/a.txt",  # the older form, another uid
    f"{TMP}0/-home-user-trace-contract/{SESSION}/tasks/b2.output",
    f"{TMP}0/cache-break-state-{SESSION}.json",
    f"{TMP}0/bash-edit-diff/x.diff",
    f"{HOME}projects/-home-user-trace-contract/{SESSION}.jsonl",
    f"cat {HOME}todos/{SESSION}.json",
    f"`{HOME}settings.json`",
    "/home/user/" + ".claude/" + "sessions/1.json",  # a home named by its user
    "/Users/fx-person/" + ".claude/" + "todos/1.json",
]


def test_the_session_paths_here_are_synthetic():
    """No example names a real scratch directory: every id of the newer form is the synthetic one."""
    assert {i for t in SESSION_PATHS for i in re.findall(r"/s/(\d+)/", t)} == {"100000000001"}


@pytest.mark.parametrize("text", SESSION_PATHS + [
    p.replace("/", "\\/") for p in SESSION_PATHS[:2] + SESSION_PATHS[6:8]] + [  # JSON-escaped slashes
    p.replace("/", "\\\\\\/") for p in SESSION_PATHS[:1] + SESSION_PATHS[7:8]])  # escaped twice (JSON in JSON)
def test_every_form_of_a_session_local_path_is_reported(capsys, text):
    assert _findings(capsys, f'{{"x": "{text}"}}') == ['docs/notes.md:1: session-local path']


@pytest.mark.parametrize("text", [
    f"the session directories ({TMP}0, /root) and {TMP}0 that cannot be read",  # the directory named, not a path in it
    f"{TMP}0/" + "[^/\\s'\"`]+/scratchpad",  # a regex source, as scripts/audit_eval_generators.py writes it
    f"{TMP}" + "\\d+/" + "[^/\\s]+",
    f'"{TMP}0/" + "-|/root/" + r"\\.claude/projects"',  # a pattern split into pieces
    f"{TMP}0/-|/root/\\" + ".claude/projects/",
    "/root/" + ".claude, ~/" + ".claude and the like",  # the directories named, not a path in them
    "~/" + ".claude/" + "projects/<project>/<session>.jsonl",  # a generic home, as documentation writes one
    "/home/<you>/" + ".claude/" + "projects/x and $HOME/" + ".claude/" + "settings.json",
    f"{TMP}0/<scratchpad>/notes.md and {HOME}<session-dir>",  # the export's placeholders
    "/home/user/trace-contract/" + ".claude/worktrees/wf_54700fe8-6c1-3",  # a worktree: the generic machine path
])
def test_what_is_not_a_session_local_path(capsys, text):
    assert _findings(capsys, text) == []


def test_the_files_that_write_the_rules_have_no_finding(capsys):
    """The scanner, its tests and the fixtures of the generator audit name the forms without matching them."""
    for rel in ("scripts/scan_tracked_files.py", "tests/test_scan_tracked_files_rules.py",
                "tests/test_scan_tracked_files_cli.py", "tests/test_generator_audit.py"):
        assert scan.scan_file(rel, (ROOT / rel).read_bytes(), [], []) == 0, capsys.readouterr().out


# ----------------------------------------------------------------------------------------------- text in binary files

def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def _png(*chunks: tuple[bytes, bytes], idat: bytes | None = None) -> bytes:
    """A 1x1 grey PNG with ``chunks`` after its header; ``idat``: the bytes of its image data chunk."""
    idat = zlib.compress(b"\x00\x00") if idat is None else idat
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + b"".join(_chunk(k, d) for k, d in chunks) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))


def _utf16_octal(text: str) -> bytes:
    """A PDF literal string in UTF-16BE with a byte-order mark, every byte as an octal escape (as hyperref writes one)."""
    return b"(" + b"".join(b"\\%03o" % b for b in b"\xfe\xff" + text.encode("utf-16-be")) + b")"


def _pdf(info: bytes, *streams: tuple[bytes, bytes]) -> bytes:
    """A small PDF: an Info dictionary, then each (dictionary entries, data) stream as an object."""
    out = [b"%PDF-1.5\n%\xd0\xd4\xc5\xd8\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"]
    for i, (entries, data) in enumerate(streams, 3):
        out.append(b"%d 0 obj\n<< %s /Length %d >>\nstream\n%s\nendstream\nendobj\n" % (i, entries, len(data), data))
    out.append(b"9 0 obj\n<< " + info + b" >>\nendobj\ntrailer\n<< /Root 1 0 R /Info 9 0 R >>\n%%EOF\n")
    return b"".join(out)


def test_text_chunks_of_a_png_are_read_and_its_image_data_is_not(capsys):
    addr = "jdoe.planted" + AT + "mail-fixture.io"
    token = "gh" + "p_" + "Ab3dE6gH9k" * 4
    png = _png((b"tEXt", b"Comment\0mail " + addr.encode()),
               (b"zTXt", b"Author\0\0" + zlib.compress(b"by " + MARKER.pattern.encode())),
               (b"iTXt", b"Source\0\1\0en\0\0" + zlib.compress(f"kept in {TMP}0/s/1/scratchpad/f.png".encode())),
               (b"eXIf", b"MM\0*\0\0\0\x08" + token.encode() + b"\0"),
               idat=b"\x00\x01mail " + addr.encode() + b"\x00")  # image data: compressed pixels, never read as text
    assert scan.scan_file("docs/figures/f.png", png, [MARKER], []) == 4
    out = capsys.readouterr().out
    assert f"docs/figures/f.png [PNG tEXt chunk at byte 33]:1: e-mail address {addr}\n" in out
    assert "docs/figures/f.png [PNG zTXt chunk at byte " in out and "]:1: private marker #0" in out
    assert "[PNG iTXt chunk at byte " in out and "]:1: session-local path" in out
    assert "[PNG eXIf chunk at byte " in out and "]:1: GitHub token" in out
    assert "IDAT" not in out and "zebra" not in out.lower() and token not in out


def test_metadata_and_streams_of_a_pdf_are_read(capsys):
    addr = "jdoe.planted" + AT + "mail-fixture.io"
    key = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
    content = zlib.compress(b"BT /F1 9 Tf (contact " + addr.encode() + b") Tj ET\n")
    image = b"\x00\x9c\xff mail " + addr.encode() + b" \x00\x01"  # pixels of an image: never read as text
    xmp = b'<x:xmpmeta><dc:creator>built in ' + (TMP + "0/s/2/scratchpad/paper").encode() + b"</dc:creator></x:xmpmeta>"
    pdf = _pdf(b"/Author (Jane Planted) /Title <" + ("\ufeffby " + MARKER.pattern).encode("utf-16-be").hex().encode()
               + b"> /Subject " + _utf16_octal(f"key {key}"),
               (b"/Filter /FlateDecode", content), (b"/Type /XObject /Subtype /Image /Width 4 /Height 4", image),
               (b"/Type /Metadata /Subtype /XML", xmp))
    assert scan.scan_file("paper/p.pdf", pdf, [MARKER], []) == 4
    out = capsys.readouterr().out
    assert "paper/p.pdf [PDF stream at byte " in out and f"]:1: e-mail address {addr}\n" in out
    assert out.count(f"e-mail address {addr}") == 1  # the image's bytes are not read
    assert "]:1: session-local path" in out  # the uncompressed metadata stream
    assert "paper/p.pdf [PDF string at byte " in out and "]:1: private marker #0" in out and "]:1: AWS access key" in out
    assert "zebra" not in out.lower() and key not in out


def test_the_printable_runs_of_other_binary_files_are_read(capsys):
    addr = "jdoe.planted" + AT + "mail-fixture.io"
    data = b"\x00\x01\x02 owner " + addr.encode() + b"\x00\xff" + (HOME + "todos/x.json").encode() + b"\x00"
    assert scan.scan_file("data/blob.bin", data, [], []) == 2
    out = capsys.readouterr().out
    assert f"data/blob.bin [byte 3]:1: e-mail address {addr}\n" in out and "data/blob.bin [byte " in out
    assert "session-local path" in out


def test_what_a_binary_file_holds_besides_text_is_counted_and_not_read(capsys):
    """Images, font programs past their clear text, cross-reference streams, streams with another filter and data that
    does not inflate are left out, and counted for the last line of the output; a Type 1 font's clear text is read."""
    addr = "jdoe.planted" + AT + "mail-fixture.io"
    font = b"%!PS-AdobeFont-1.0: Planted\n/Notice (by " + addr.encode() + b") def\ncurrentfile eexec\n\x8f" + addr.encode()
    pdf = _pdf(b"/Producer (fixture)", (b"/Length1 10 /Length2 20 /Length3 0", font),
               (b"/Type /XRef /W [1 2 1]", b"\x00\x01" + addr.encode()), (b"/Filter /ASCII85Decode", addr.encode()),
               (b"/Filter /FlateDecode", b"not zlib " + addr.encode()), (b"/Subtype /Image", addr.encode()))
    assert sorted(scan.binary_texts(pdf)[1]) == [
        "PDF cross-reference stream(s)", "PDF font program(s) past the clear text", "PDF image(s)",
        "PDF stream(s) that do not inflate", "PDF stream(s) with another filter"]
    assert scan.scan_file("paper/f.pdf", pdf, [], []) == 1  # the font's notice, and nothing of what is left out
    assert "paper/f.pdf [PDF stream at byte " in (out := capsys.readouterr().out) and "]:2: e-mail address" in out
    png = _png((b"zTXt", b"Comment\0\0not zlib " + addr.encode()))
    assert scan.binary_texts(png)[1] == ["PNG chunk(s) that do not inflate", "PNG image data chunk(s)"]
    assert scan.scan_file("docs/figures/g.png", png, [], []) == 0
    assert scan.scan_file("docs/figures/g.png", png[:-15], [], []) == 1  # chunks that do not parse: printable runs
    assert "docs/figures/g.png [byte " in capsys.readouterr().out
    assert scan.binary_summary(Counter({"file": 2, "PNG image data chunk(s)": 3, "PDF image(s)": 1})) == (
        "; the text of 2 binary file version(s) (not read: 1 PDF image(s), 3 PNG image data chunk(s))")


def test_the_published_binaries_are_read_and_have_no_finding(capsys):
    """The PDFs and PNGs of the repository: their text is read (the PDFs' producer and the author's published address
    among it) and the scan reports nothing in it."""
    files = subprocess.run(["git", "ls-files", "-z", "*.pdf", "*.png"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split("\0")
    files = [f for f in files if f]
    assert len(files) >= 6
    for rel in files:
        data = (ROOT / rel).read_bytes()
        segments, _skipped = scan.binary_texts(data)
        text = "\n".join(t for _, t in segments)
        if rel.endswith(".pdf"):
            assert "pdfTeX" in text or "TeX" in text, rel  # the producer, in the metadata
        assert scan.scan_file(rel, data, [], []) == 0, capsys.readouterr().out
    paper = "\n".join(t for _, t in scan.binary_texts((ROOT / "paper" / "TraceContract-v0.1.0.pdf").read_bytes())[0])
    assert any(a in paper for a in scan.ALLOW)  # the author line's address is read, and allowed


# -------------------------------------------------------------------------------------------- GitHub no-reply addresses

def test_only_the_authors_own_noreply_address_is_allowed_in_contents(capsys):
    assert _findings(capsys, f"The Author <{NOREPLY}>") == []
    other = "12345678+someone-else" + AT + "users.noreply.github.com"
    lookalike = "65059626+raj200501" + AT + "evilusers.noreply.github.com"
    for addr in (other, lookalike):
        assert _findings(capsys, f"thanks to <{addr}>") == [f"docs/notes.md:1: e-mail address {addr}"]


def test_a_noreply_domain_is_allowed_only_in_the_author_and_committer_fields_of_a_commit(capsys):
    other = "12345678+someone-else" + AT + "users.noreply.github.com"
    lookalike = "1+x" + AT + "evilusers.noreply.github.com"
    where = "commit 0123456789 [message and author fields]"
    record = f"Someone Else <{other}>\nGitHub <noreply{AT}github.com>\nMerge pull request 7\n"
    assert _findings(capsys, record, where, fields=2) == []  # a pull request from another account
    assert _findings(capsys, record, where) == [f"{where}:1: e-mail address {other}"]  # not a commit's fields
    assert _findings(capsys, f"A <{lookalike}>\nB <{NOREPLY}>\nmsg\n", where, fields=2) == [
        f"{where}:1: e-mail address {lookalike}"]  # a dot boundary: no look-alike domain
    assert _findings(capsys, f"A <{NOREPLY}>\nB <{NOREPLY}>\nCo-authored-by: C <{other}>\n", where, fields=2) == [
        f"{where}:3: e-mail address {other}"]  # the message is not a field


@pytest.mark.requires_history
def test_the_commit_records_mark_their_two_fields():
    records = scan.pushed_metadata(False, "HEAD~1")
    assert any(where.startswith("commit ") for where, _text, _fields in records)
    for where, text, fields in records:  # a commit's record: its author and committer fields, then its message
        assert fields == (2 if where.startswith("commit ") else 0)
        assert not fields or len(text.splitlines()) >= 2


# ----------------------------------------------------------------------------- private keys and the sanitiser's tokens

TOKENS = [
    ("-----BEGIN PGP " + "PRIVATE KEY BLOCK-----", "private key"),
    ("-----BEGIN OPENSSH " + "PRIVATE KEY-----", "private key"),
    ("-----BEGIN " + "PRIVATE KEY-----", "private key"),
    ("-----BEGIN PGP " + "SECRET KEY BLOCK-----", "private key"),
    ("AS" + "IA" + "ABCDEFGHIJKLMNOP", "AWS access key"),
    ("AK" + "IA" + "ABCDEFGHIJKLMNOP", "AWS access key"),
    ("gh" + "p_" + "Ab3dE6gH9k" * 4, "GitHub token"),
    ("github" + "_pat_" + "a1" * 12, "GitHub token"),
    ("glpat" + "-" + "c" * 20, "GitLab token"),
    ("xo" + "xb-" + "1234567890-abc", "Slack token"),
    ("AI" + "za" + "x" * 35, "Google API key"),
    ("ya29" + "." + "d" * 20, "Google OAuth token"),
    ("sk" + "-ant-" + "e" * 24, "API key (sk-)"),
    ("sk" + "-proj-" + "f" * 24, "API key (sk-)"),
    ("sk" + "_live_" + "a1" * 10, "Stripe key"),
    ("SG" + "." + "e" * 16 + "." + "f" * 16, "SendGrid key"),
    ("SK" + "0123456789abcdef" * 2, "Twilio key"),
    ("npm" + "_" + "a" * 36, "npm token"),
    ("pypi" + "-AgE" + "b" * 50, "PyPI token"),
    ("hf" + "_" + "g" * 34, "Hugging Face token"),
    ("eyJ" + "hbGciOiJI" + "." + "eyJ" + "zdWIiOiIx" + "." + "abcdefghij", "JWT"),
    ("https://hooks.slack.com/" + "services/T000/B000/XXXX", "webhook URL"),
    ("https://discord.com/" + "api/webhooks/123/abc", "webhook URL"),
    ("AccountKey" + "=" + "A" * 44, "Azure storage key"),
    ("postgres://" + "admin:s3cret" + AT + "db:5432/x", "credentials in a URL"),
]


@pytest.mark.parametrize("token, kind", TOKENS)
def test_private_keys_and_the_sanitisers_token_formats_are_reported(capsys, token, kind):
    out = _findings(capsys, f"value: {token} (end)")
    assert out == [f"docs/notes.md:1: {kind}"] and token not in "".join(out)
    # The sanitiser redacts it too, but for PGP's key blocks, whose header its private-key pattern does not match.
    assert sanitize_natural.sanitize_text(token) != token or token.startswith("-----BEGIN PGP ")


def test_the_token_rules_are_the_sanitisers():
    """The fixed formats of src/tracecontract/ingest/sanitize_natural.py are the scanner's rules, pattern for pattern
    (the scanner keeps its own copy, so that it runs without the package): its provider tokens, JWTs, webhook URLs,
    Azure storage keys and credentials in a URL."""
    assert scan.TOKEN_FORMATS == sanitize_natural._SECRETS[2][1].pattern
    patterns = {p.pattern for _, p in scan.RULES}
    for i in (1, 3, 4, 6):
        assert sanitize_natural._SECRETS[i][1].pattern in patterns, sanitize_natural._SECRETS[i][1].pattern


def test_every_rule_has_a_planted_value_and_its_hint():
    """A line is searched only if it holds one of RULE_HINTS: every rule has a value planted here (so a rule added
    without one fails), and each planted value holds a hint (so a rule whose hint is missing fails too)."""
    planted = [(p, "session-local path") for p in SESSION_PATHS] + TOKENS
    assert {kind for _, kind in planted} == {name for name, _ in scan.RULES}
    for value, kind in planted:
        assert any(h in value for h in scan.RULE_HINTS), kind


def test_a_synthetic_credential_is_allowed_only_where_its_allowance_names_it(capsys):
    ((path, value), _why), = scan.ALLOW_MATCHES.items()
    assert value in (ROOT / path).read_text(encoding="utf-8")
    assert _findings(capsys, f"URL={value}db/x", path) == []
    assert _findings(capsys, f"URL={value}db/x", f"{path} (blob 0123456789)") == []
    assert _findings(capsys, f"URL={value}db/x") == ["docs/notes.md:1: credentials in a URL"]


# ------------------------------------------------------------------------------------------- names wrapped over lines

def test_a_name_wrapped_over_two_lines_is_reported(capsys):
    logins = scan.login_patterns(["Quinn Planted", "fx-rev-1"])
    assert _findings(capsys, "thanks to Quinn\nPlanted for the review", logins=logins) == ["docs/notes.md:1: aidev login #0"]
    assert _findings(capsys, "thanks to Quinn  \n  > Planted, again", logins=logins) == ["docs/notes.md:1: aidev login #0"]
    assert _findings(capsys, "# by Quinn\n# Planted\n", "x.py", logins=logins) == ["x.py:1: aidev login #0"]
    assert _findings(capsys, "Quinn Planted and\nQuinn\nPlanted\n", logins=logins) == [
        "docs/notes.md:1: aidev login #0", "docs/notes.md:2: aidev login #0"]  # one finding per line and name
    assert _findings(capsys, "Quinn Planted\nis Quinn Planted", logins=logins) == [
        "docs/notes.md:1: aidev login #0", "docs/notes.md:2: aidev login #0"]
    assert _findings(capsys, "by fx-\nrev-1 and Quinn\n\nPlanted", logins=logins) == []  # a blank line ends a paragraph


def test_a_private_marker_wrapped_over_two_lines_is_reported(capsys):
    marker = re.compile("quinn planted", re.IGNORECASE)
    assert _findings(capsys, "notes by Quinn\nPlanted", private=[marker]) == ["docs/notes.md:1: private marker #0"]
    assert _findings(capsys, "notes by Quinn Planted\nand Quinn Planted", private=[marker]) == [
        "docs/notes.md:1: private marker #0", "docs/notes.md:2: private marker #0"]


# --------------------------------------------------------------------------- pytest's decorators and an underscore after

def test_the_pytest_exception_is_exact(capsys):
    for code in ("x@pytest.mark.parametrize(1)", "x@pytest.fixture", "+@pytest.mark.slow", "x@pytest.mark.skipif(a)"):
        assert _findings(capsys, code, "t.py") == [], code
    for addr in ("ann" + AT + "pytest.org", "x" + AT + "pytest.markets.io", "y" + AT + "pytest.fixtures.dev"):
        assert _findings(capsys, f"from {addr}") == [f"docs/notes.md:1: e-mail address {addr}"], addr


def test_the_anchor_of_a_citation_in_a_pdf_is_not_an_address(capsys):
    """biblatex names a citation's anchor cite.<refsection>@<key> for hyperref; a key with a dot reads as an address."""
    assert _findings(capsys, "/Names [(cite.0" + AT + "smith.etal) 583 0 R]", "paper/p.pdf [PDF stream at byte 9]") == []
    for addr in ("cite.0x" + AT + "smith.etal", "xcite.0" + AT + "smith.etal", "cite" + AT + "smith.etal"):
        assert _findings(capsys, f"({addr})") == [f"docs/notes.md:1: e-mail address {addr}"], addr


def test_an_address_joined_to_an_underscore_is_reported_whole(capsys):
    addr = "notes_judy.planted" + AT + "mail-fixture.io"
    assert _findings(capsys, f"docs/{addr}_zebra.md") == [f"docs/notes.md:1: e-mail address {addr}"]
    near = "x_git" + AT + "github.com"  # an allowed address behind an underscore is another address
    assert _findings(capsys, f"from {near}") == [f"docs/notes.md:1: e-mail address {near}"]
    assert _findings(capsys, f"from git{AT}github.com_") == []
