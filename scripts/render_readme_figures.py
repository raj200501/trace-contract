"""Render the paper's Figures 1 and 2 as the PNGs that the README shows, and check them.

Usage: .venv/bin/python scripts/render_readme_figures.py [--check]

GitHub does not show a PDF inline, so the README shows PNG copies of two figures that ``paper/make_figures.py``
generates:

* ``paper/generated/figures/design_example.pdf`` (the paper's Figure 1) as ``docs/figures/design_example.png``;
* ``paper/generated/figures/fresh_fa_fr_by_family.pdf`` (Figure 2) as ``docs/figures/fresh_fa_fr_by_family.png``.

Each is rendered with ``pdftocairo -png -r 200 -singlefile`` (poppler): an RGB image on a white background, with no
text or time chunk. Two runs with the same poppler give the same bytes; another poppler version may not, so the
version is recorded. ``docs/figures/social_preview.png`` is Figure 1 rendered 600 pixels high
(``pdftocairo -png -singlefile -scale-to-x -1 -scale-to-y 600``) and centred on a white 1280 x 640 canvas, for the
repository's social preview; this script writes the canvas itself (zlib, one sRGB chunk).

``docs/figures/figures.json`` records, for each PNG, the sha256 of its source PDF and of the figure's ``.tex`` (whose
caption the README quotes), the PNG's sha256 and size, the command, and the version of ``pdftocairo``.

``caption_markdown`` converts a figure's caption to Markdown: ``\\texttt`` becomes a code span, ``$U_1$`` becomes
U<sub>1</sub>, the diamond marker becomes ◇, ``~`` a space, and each ``\\ref`` the number it has in the release's PDF,
``paper/TraceContract-v0.1.0.pdf``, which the README links (``REFS``; rendering checks them against that PDF's text).
References to the paper's tables and sections say "paper". Any other LaTeX command in a caption is an error. The README
shows that caption with two changes (``readme_text``): the marker sentence at its end ("◇ Automated pilot; ..."),
whose caveats the README states before its first figure, is left out, and a caption that says "post hoc" gets the
repository's label for an analysis that was not pre-specified as an italic sentence of its own, "*Post hoc,
exploratory (not pre-specified).*", after the sentence that says it. The paper's caption keeps its marker. Each
caption is followed by the figure's ledger, as its ``.tex`` names it.

Without ``--check`` the script renders (it needs poppler's ``pdftocairo`` and ``pdftotext``), rewrites ``docs/figures/``
and then checks. Run it again whenever a figure, its caption or the poppler version changes. With ``--check`` it needs
no poppler: it compares the recorded hashes with the files, and checks that the README embeds each PNG and quotes each
caption. Problems go to stderr; the exit status is 1 if there is any.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FIGURE_DIR = "paper/generated/figures"
OUT_DIR = "docs/figures"
RECORD = f"{OUT_DIR}/figures.json"
README = "README.md"
RELEASE_PDF = "paper/TraceContract-v0.1.0.pdf"
DPI = 200
FIGURES = ((1, "design_example"), (2, "fresh_fa_fr_by_family"))
SOCIAL = {"name": "social_preview", "from": "design_example", "width": 1280, "height": 640, "figure_height": 600}
# The number of each label that the captions reference, in the release's PDF (render() checks them against its text).
REFS = {"tab:fresh-family": "3", "tab:fresh-behaviours": "4", "tab:fresh-cv": "15", "sec:intro": "1"}
LABEL = "*Post hoc, exploratory (not pre-specified).*"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_CAPTION = re.compile(r"\\caption\{")
_LEDGER = re.compile(r"Every value: (\S+?)\.?$", re.M)
_TEXTTT = re.compile(r"\\texttt\{([^{}]*)\}")
_SUBSCRIPT = re.compile(r"\$([A-Za-z])_\{?([A-Za-z0-9]+)\}?\$")
_DIAMOND = re.compile(r"\$\^\{\\diamond\}\$\s*")
_SECTION_REF = re.compile(r"\\S\\ref\{([^{}]*)\}")
_TABLE_REF = re.compile(r"\b(Tables?)~(?=\\ref)")
_REF = re.compile(r"\\ref\{([^{}]*)\}")
_COMMAND = re.compile(r"\\[A-Za-z]+|\$")
# The marker sentence that ends every generated caption, as caption_markdown converts it.
_MARKER = re.compile(r"\s*◇ [^◇]*?\(paper §\d+\)\.$")
# From "post hoc" to the end of its sentence: the first full stop followed by a space or the end of the text.
_POST_HOC_SENTENCE = re.compile(r"\bpost hoc\b.*?\.(?= |$)", re.IGNORECASE)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def caption_tex(tex: str) -> str:
    """The argument of the figure's ``\\caption``, braces balanced."""
    m = _CAPTION.search(tex)
    if not m:
        raise ValueError("no \\caption")
    depth, i = 1, m.end()
    while depth:
        if i >= len(tex):
            raise ValueError("unbalanced \\caption")
        depth += {"{": 1, "}": -1}.get(tex[i], 0) if tex[i - 1] != "\\" else 0
        i += 1
    return tex[m.end():i - 1]


def caption_markdown(tex: str, refs: dict[str, str] = REFS) -> str:
    """The caption of a generated figure ``.tex`` as one line of Markdown, as the module docstring describes."""
    text = caption_tex(tex)
    text = _TEXTTT.sub(r"`\1`", text)
    text = _SUBSCRIPT.sub(r"\1<sub>\2</sub>", text)
    text = _DIAMOND.sub("◇ ", text)
    text = _SECTION_REF.sub(lambda m: "paper §" + refs[m.group(1)], text)
    text = _TABLE_REF.sub(r"paper \1~", text)
    text = _REF.sub(lambda m: refs[m.group(1)], text)
    text = text.replace("~", " ")
    left = _COMMAND.findall(text)
    if left:
        raise ValueError(f"LaTeX left in the caption: {left}")
    return " ".join(text.split())


def readme_text(caption: str) -> str:
    """A converted caption as the README shows it: without its marker sentence, and with the post hoc label as an
    italic sentence of its own after the first sentence that says "post hoc". A caption without the marker is an
    error, so that a changed marker cannot reach the README unnoticed."""
    text, n = _MARKER.subn("", caption)
    if n != 1:
        raise ValueError("the caption does not end with the marker sentence ('◇ ... (paper §n).')")
    m = _POST_HOC_SENTENCE.search(text)
    if m:
        text = f"{text[:m.end()]} {LABEL}{text[m.end():]}"
    return text


def ledger(tex: str) -> str:
    """The evidence ledger that the figure's generated ``.tex`` names in its header comment."""
    m = _LEDGER.search(tex.splitlines()[0])
    if not m:
        raise ValueError("no 'Every value:' in the first line")
    return m.group(1)


def readme_caption(number: int, tex: str) -> str:
    """The caption paragraph that the README shows under the figure (whitespace aside)."""
    led, text = ledger(tex), readme_text(caption_markdown(tex))
    return f"**Figure {number}** (paper Figure {number}). {text} Every value: [`{led}`]({led})."


def png_chunks(data: bytes) -> list[tuple[str, bytes]]:
    if data[:8] != PNG_SIGNATURE:
        raise ValueError("not a PNG")
    out, i = [], 8
    while i < len(data):
        (n,) = struct.unpack(">I", data[i:i + 4])
        out.append((data[i + 4:i + 8].decode("ascii"), data[i + 8:i + 8 + n]))
        i += 12 + n
    return out


def png_header(data: bytes) -> dict:
    kind, payload = png_chunks(data)[0]
    if kind != "IHDR":
        raise ValueError("the first chunk is not IHDR")
    w, h, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", payload)
    return {"width": w, "height": h, "bit_depth": depth, "colour_type": colour, "interlace": interlace}


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)


def png_rgb_rows(data: bytes) -> tuple[int, int, list[bytearray]]:
    """Decode an 8-bit, non-interlaced RGB or RGBA PNG into RGB rows (alpha composited on white)."""
    head = png_header(data)
    if head["bit_depth"] != 8 or head["interlace"] or head["colour_type"] not in (2, 6):
        raise ValueError(f"unsupported PNG: {head}")
    w, h, bpp = head["width"], head["height"], 3 if head["colour_type"] == 2 else 4
    raw = zlib.decompress(b"".join(p for k, p in png_chunks(data) if k == "IDAT"))
    stride, rows, prev = w * bpp, [], bytearray(w * bpp)
    for y in range(h):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b, c = prev[x], prev[x - bpp] if x >= bpp else 0
            line[x] = (line[x] + (0, a, b, (a + b) // 2, _paeth(a, b, c))[kind]) & 0xFF
        prev = line
        if bpp == 4:
            rgb = bytearray()
            for x in range(w):
                r, g, bl, al = line[4 * x:4 * x + 4]
                rgb += bytes(round((v * al + 255 * (255 - al)) / 255) for v in (r, g, bl))
            rows.append(rgb)
        else:
            rows.append(line)
    return w, h, rows


def png_write(w: int, h: int, rows: list[bytes]) -> bytes:
    """An 8-bit RGB PNG of the rows: IHDR, sRGB (perceptual), one IDAT (each row filtered with Sub) and IEND."""
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))
    body = bytearray()
    for row in rows:
        body.append(1)
        body += bytes(row[:3]) + bytes((row[x] - row[x - 3]) & 0xFF for x in range(3, len(row)))
    return (PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"sRGB", b"\x00")
            + chunk(b"IDAT", zlib.compress(bytes(body), 9)) + chunk(b"IEND", b""))


def centred_on_white(png: bytes, width: int, height: int) -> bytes:
    """The image of ``png``, centred on a white canvas of the given size."""
    w, h, rows = png_rgb_rows(png)
    if w > width or h > height:
        raise ValueError(f"{w}x{h} does not fit in {width}x{height}")
    left, top, white = (width - w) // 2, (height - h) // 2, b"\xff\xff\xff"
    canvas = [white * width] * top
    canvas += [white * left + bytes(r) + white * (width - w - left) for r in rows]
    canvas += [white * width] * (height - h - top)
    return png_write(width, height, canvas)


def _tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"{name} not found: rendering needs poppler (pdftocairo, pdftotext); --check does not")
    return path


def tool_version() -> str:
    out = subprocess.run([_tool("pdftocairo"), "-v"], capture_output=True, text=True, encoding="utf-8", check=False)
    first = (out.stderr or out.stdout).splitlines()[0]
    return first.replace(" version ", " ").strip()


def _plain(caption: str) -> str:
    """A Markdown caption as pdftotext prints the PDF's, for comparing the two."""
    text = caption.replace("paper Tables", "Tables")
    text = text.replace("paper Table", "Table").replace("paper §", "§").replace("`", "")
    text = re.sub(r"<sub>(.*?)</sub>", r"\1", text).replace("◇", "⋄")
    return text


def _normalise(text: str) -> str:
    text = text.replace("\u2019", "'").replace("\ufb01", "fi").replace("\ufb02", "fl")
    return re.sub(r"\s*([()])\s*", r"\1", " ".join(text.split()))


def check_refs(pdf_text: str, number: int, caption: str) -> list[str]:
    """Whether the release's PDF prints the figure's caption with the numbers of REFS."""
    text = " ".join(pdf_text.split())
    m = re.search(rf"Figure {number}: (.*?\(§\d+\)\.)", text)
    if not m:
        return [f"{RELEASE_PDF}: no caption of Figure {number}"]
    if _normalise(m.group(1)) != _normalise(_plain(caption)):
        return [(f"{RELEASE_PDF}: the caption of Figure {number} differs from the converted one:\n"
                 f"  PDF:       {m.group(1)}\n  converted: {_plain(caption)}")]
    return []


def render(repo: Path = REPO) -> list[str]:
    cairo, out = _tool("pdftocairo"), repo / OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    # pdftotext writes UTF-8 whatever the locale; the text is compared with the captions, so the decoding is strict.
    pdf_text = subprocess.run([_tool("pdftotext"), str(repo / RELEASE_PDF), "-"], capture_output=True, text=True,
                              encoding="utf-8", check=True).stdout
    problems, record = [], {
        "generated_by": "python scripts/render_readme_figures.py",
        "tool": tool_version(),
        "refs": {"source": RELEASE_PDF, "numbers": REFS},
        "figures": [],
    }
    for number, name in FIGURES:
        pdf, tex = repo / FIGURE_DIR / f"{name}.pdf", repo / FIGURE_DIR / f"{name}.tex"
        command = ["pdftocairo", "-png", "-r", str(DPI), "-singlefile", f"{FIGURE_DIR}/{name}.pdf", f"{OUT_DIR}/{name}"]
        subprocess.run([cairo, *command[1:]], cwd=repo, check=True)
        png = out / f"{name}.png"
        head = png_header(png.read_bytes())
        caption = caption_markdown(tex.read_text(encoding="utf-8"))
        problems += check_refs(pdf_text, number, caption)
        record["figures"].append({
            "figure": number, "source": f"{FIGURE_DIR}/{name}.pdf", "source_sha256": sha256(pdf),
            "caption_source": f"{FIGURE_DIR}/{name}.tex", "caption_source_sha256": sha256(tex),
            "png": f"{OUT_DIR}/{name}.png", "png_sha256": sha256(png), "width": head["width"],
            "height": head["height"], "dpi": DPI, "command": " ".join(command), "caption": caption,
        })
    with tempfile.TemporaryDirectory() as tmp:
        src = f"{FIGURE_DIR}/{SOCIAL['from']}.pdf"
        command = ["pdftocairo", "-png", "-singlefile", "-scale-to-x", "-1", "-scale-to-y",
                   str(SOCIAL["figure_height"]), src, str(Path(tmp) / "figure")]
        subprocess.run([cairo, *command[1:]], cwd=repo, check=True)
        png = centred_on_white((Path(tmp) / "figure.png").read_bytes(), SOCIAL["width"], SOCIAL["height"])
    social = out / f"{SOCIAL['name']}.png"
    social.write_bytes(png)
    record["social_preview"] = {
        "source": src, "source_sha256": sha256(repo / src), "png": f"{OUT_DIR}/{SOCIAL['name']}.png",
        "png_sha256": sha256(social), "width": SOCIAL["width"], "height": SOCIAL["height"],
        "command": " ".join([*command[:-1], "<tmp>/figure"]) + f"; centred on a white {SOCIAL['width']}x"
                   f"{SOCIAL['height']} canvas by this script",
    }
    (repo / RECORD).write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return problems


def check(repo: Path = REPO) -> list[str]:
    """Every difference between docs/figures/figures.json, the files it names and the README."""
    try:
        record = json.loads((repo / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"{RECORD}: {e}"]
    problems = []
    entries = [*record.get("figures", []), record.get("social_preview", {})]
    for e in entries:
        for path_key, hash_key in (("source", "source_sha256"), ("caption_source", "caption_source_sha256"),
                                   ("png", "png_sha256")):
            if path_key not in e:
                continue
            path = repo / e[path_key]
            if not path.is_file():
                problems.append(f"{e[path_key]}: missing")
            elif sha256(path) != e[hash_key]:
                problems.append(f"{e[path_key]}: sha256 {sha256(path)[:12]}, recorded {e[hash_key][:12]} "
                                f"(run scripts/render_readme_figures.py)")
    if [f["figure"] for f in record.get("figures", [])] != [n for n, _ in FIGURES]:
        problems.append(f"{RECORD}: the figures recorded are not {[n for n, _ in FIGURES]}")
    if record.get("refs", {}).get("numbers") != REFS:
        problems.append(f"{RECORD}: the recorded reference numbers are not REFS")
    readme = " ".join((repo / README).read_text(encoding="utf-8").split())
    for f in record.get("figures", []):
        tex = (repo / f["caption_source"]).read_text(encoding="utf-8")
        if f["caption"] != caption_markdown(tex):
            problems.append(f"{RECORD}: the caption of Figure {f['figure']} is not its .tex's")
        if f"]({f['png']})" not in readme:
            problems.append(f"{README}: does not show {f['png']}")
        if readme_caption(f["figure"], tex) not in readme:
            problems.append(f"{README}: does not quote the caption of Figure {f['figure']} ({f['caption_source']})")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="compare the recorded hashes and the README; no poppler")
    a = ap.parse_args(argv)
    problems = check() if a.check else render() + check()
    for p in problems:
        print(p, file=sys.stderr)
    print(f"{RECORD}: {'OK' if not problems else f'{len(problems)} problem(s)'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
