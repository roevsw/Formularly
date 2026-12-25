"""Rebuild the vector sources in assets/source/ from the bundled STEM font.

The icon sources are checked in as plain SVG with the ``e i pi`` glyphs
converted to outlines, so nothing downstream needs the font at render time.
This script documents where those outlines come from and regenerates them
when the mark's proportions change.

Run:  python3 scripts/extract_mark_svg.py
"""
from __future__ import annotations

import argparse
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]


def find_font() -> Path:
    """Locate the bundled font whether the script sits in the project or in a
    working copy beside it."""
    for base in [ROOT, *ROOT.parents]:
        candidate = base / "app" / "assets" / "fonts" / "STIXTwoMath-Regular.ttf"
        if candidate.exists():
            return candidate
    return ROOT / "app" / "assets" / "fonts" / "STIXTwoMath-Regular.ttf"

#: Layout of the wordmark inside the 512-unit design square.  The values
#: reproduce the proportions of the application's header mark: the base
#: letter at 320 units, the superscript at 133 units, baseline and left edge
#: placed so the group is optically centred in the tile.
MARK_GLYPHS = (
    ("e", 0.320, 128.1, 337.8),
    ("i", 0.133, 265.7, 251.5),
    ("π", 0.133, 303.6, 251.5),
)

#: The same group scaled into the page of the document icon.
DOC_SCALE = 0.62
DOC_CENTER = (256.0, 302.0)
MARK_CENTER = (259.5, 251.5)

GRADIENT = (
    '    <linearGradient id="bg" gradientUnits="userSpaceOnUse" '
    'x1="24.35" y1="-20.18" x2="487.65" y2="532.18">\n'
    '      <stop offset="0" stop-color="#2f63e8"/>\n'
    '      <stop offset="0.7" stop-color="#1741a8"/>\n'
    '      <stop offset="1" stop-color="#0d2c7a"/>\n'
    "    </linearGradient>\n"
)


def glyph_paths(font_path: Path) -> list[tuple[str, str]]:
    """Outline ``e``, ``i`` and ``pi`` in the mark's design space."""
    font = TTFont(str(font_path))
    glyph_set = font.getGlyphSet()
    cmap = font.getBestCmap()
    paths = []
    for character, scale, origin_x, origin_y in MARK_GLYPHS:
        name = cmap[ord(character)]
        pen = SVGPathPen(glyph_set, ntos=lambda value: f"{value:.2f}".rstrip("0").rstrip("."))
        transform = (scale, 0, 0, -scale, origin_x, origin_y)
        glyph_set[name].draw(TransformPen(pen, transform))
        commands = pen.getCommands()
        if not commands:
            raise RuntimeError(f"no outline for {character!r}")
        paths.append((character, commands))
    return paths


def _scaled(font_path: Path) -> list[tuple[str, str]]:
    """The wordmark group moved and scaled into the document page."""
    from fontTools.misc.transform import Transform
    from fontTools.pens.svgPathPen import SVGPathPen as _Pen
    from fontTools.pens.transformPen import TransformPen as _Transform

    font = TTFont(str(font_path))
    glyph_set = font.getGlyphSet()
    cmap = font.getBestCmap()
    ox = DOC_CENTER[0] - MARK_CENTER[0] * DOC_SCALE
    oy = DOC_CENTER[1] - MARK_CENTER[1] * DOC_SCALE
    result = []
    for character, scale, origin_x, origin_y in MARK_GLYPHS:
        pen = _Pen(glyph_set, ntos=lambda value: f"{value:.2f}".rstrip("0").rstrip("."))
        inner = Transform(scale, 0, 0, -scale, origin_x, origin_y)
        outer = Transform(DOC_SCALE, 0, 0, DOC_SCALE, ox, oy)
        glyph_set[cmap[ord(character)]].draw(_Transform(pen, outer.transform(inner)))
        result.append((character, pen.getCommands()))
    return result


def mark_svg(paths: list[tuple[str, str]]) -> str:
    body = "\n".join(f'      <path d="{data}"/>' for _, data in paths)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" '
        'role="img" aria-label="Formularly">\n'
        "  <defs>\n"
        f"{GRADIENT}"
        '    <clipPath id="tile"><rect x="0" y="0" width="512" height="512" rx="148.2"/></clipPath>\n'
        "  </defs>\n"
        '  <rect x="0" y="0" width="512" height="512" rx="148.2" fill="url(#bg)"/>\n'
        '  <rect x="0" y="0" width="512" height="13.47" fill="#ffffff" fill-opacity="0.25" clip-path="url(#tile)"/>\n'
        '  <g fill="#ffffff" data-weight="optical">\n'
        f"{body}\n"
        "  </g>\n"
        "</svg>\n"
    )


def document_svg(paths: list[tuple[str, str]]) -> str:
    body = "\n".join(f'      <path d="{data}"/>' for _, data in paths)
    page = (
        "M 104,40 H 328 L 448,160 V 432 Q 448,472 408,472 H 104 "
        "Q 64,472 64,432 V 80 Q 64,40 104,40 Z"
    )
    inner = (
        "M 122,72 H 314 L 416,174 V 414 Q 416,440 390,440 H 122 "
        "Q 96,440 96,414 V 98 Q 96,72 122,72 Z"
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" '
        'role="img" aria-label="Formularly equation">\n'
        "  <defs>\n"
        f"{GRADIENT}"
        "  </defs>\n"
        f'  <path d="{page}" fill="url(#bg)"/>\n'
        f'  <path d="{inner}" fill="#ffffff"/>\n'
        '  <path d="M 314,72 L 416,174 L 314,174 Z" fill="#c3d4fa"/>\n'
        '  <g fill="#1b47b3" data-weight="optical">\n'
        f"{body}\n"
        "  </g>\n"
        "</svg>\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--font",
        default=str(find_font()),
        help="STIX Two Math font file used for the glyph outlines",
    )
    parser.add_argument("--out", default=str(ROOT / "assets" / "source"))
    args = parser.parse_args()

    font_path = Path(args.font)
    if not font_path.exists():
        parser.error(f"font not found: {font_path}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    paths = glyph_paths(font_path)
    (out / "formularly-mark.svg").write_text(mark_svg(paths), encoding="utf-8", newline="\n")
    (out / "formularly-eqe.svg").write_text(document_svg(_scaled(font_path)), encoding="utf-8", newline="\n")
    print(f"wrote {out / 'formularly-mark.svg'}")
    print(f"wrote {out / 'formularly-eqe.svg'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
