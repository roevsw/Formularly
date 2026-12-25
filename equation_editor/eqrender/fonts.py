"""Font metrics and glyph outlines for the equation renderer.

The renderer ships STIX fonts (STIXGeneral + STIXSizeOne..Five, taken from
matplotlib's ``mpl-data/fonts/ttf``; see fonts/LICENSE_STIX).  All measurements
are returned in em units (1.0 == the current font size), y-up, with the origin
on the baseline at the left edge of the glyph.

The STIX fonts are used for both output backends:
  * SVG emits glyph outlines as paths (fontTools SVGPathPen), so the fallback
    image is self-contained and rendering is identical on any machine.
  * PNG is produced by rasterising that SVG with the built-in pure-Python
    rasteriser (rsvg-convert is used as an optional accelerator); no system
    fonts are consulted either.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

FONT_DIR = Path(__file__).parent / "fonts"

STYLE_FILES = {
    "regular": "STIXGeneral.ttf",
    "italic": "STIXGeneralItalic.ttf",
    "bold": "STIXGeneralBol.ttf",
    "bolditalic": "STIXGeneralBolIta.ttf",
}
# Size variants, ordered small -> large.  These contain the real stretchy
# glyphs (delimiters, radicals, big operators) used by TeX-style layout.
_SIZE_FILES_REG = [
    "STIXSizOneSymReg.ttf",
    "STIXSizTwoSymReg.ttf",
    "STIXSizThreeSymReg.ttf",
    "STIXSizFourSymReg.ttf",
    "STIXSizFiveSymReg.ttf",
]
_SIZE_FILES_BOL = [
    "STIXSizOneSymBol.ttf",
    "STIXSizTwoSymBol.ttf",
    "STIXSizThreeSymBol.ttf",
    "STIXSizFourSymBol.ttf",
]
# Last-resort fallbacks (bundled, or common on Linux).
_EXTRA_FALLBACKS = [
    "STIXNonUni.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
]

# Delimiter pieces for vertical assembly (top, middle, bottom) from the STIX
# size fonts.  Keys are the logical delimiter characters.
PIECES = {
    "(": ("\u239b", "\u239c", "\u239d"),
    ")": ("\u239e", "\u239f", "\u23a0"),
    "[": ("\u23a1", "\u23a2", "\u23a3"),
    "]": ("\u23a4", "\u23a5", "\u23a6"),
    "{": ("\u23a7", "\u23a8", "\u23a9"),
    "}": ("\u23ab", "\u23ac", "\u23ad"),
}
# Upper/lower halves for braces; the middle piece is repeated.
BRACE_EXT = {
    "{": ("\u23a7", "\u23a8", "\u23a9"),
    "}": ("\u23ab", "\u23ac", "\u23ad"),
}


@dataclass(frozen=True)
class GlyphMetric:
    file: str          # basename under FONT_DIR, or absolute path
    glyph: str
    advance: float     # em
    bbox: Optional[tuple[float, float, float, float]]  # xmin, ymin, xmax, ymax (em)

    @property
    def height(self) -> float:
        return max(0.0, self.bbox[3]) if self.bbox else 0.0

    @property
    def depth(self) -> float:
        return max(0.0, -self.bbox[1]) if self.bbox else 0.0

    @property
    def ink_height(self) -> float:
        if not self.bbox:
            return 0.0
        return self.bbox[3] - self.bbox[1]

    @property
    def ink_width(self) -> float:
        if not self.bbox:
            return 0.0
        return self.bbox[2] - self.bbox[0]


class _LoadedFont:
    __slots__ = ("path", "tt", "glyphset", "cmap", "upem", "hmtx", "name")

    def __init__(self, path: Path):
        self.path = path
        self.tt = TTFont(str(path), lazy=True)
        self.glyphset = self.tt.getGlyphSet()
        self.cmap = self.tt.getBestCmap() or {}
        self.upem = self.tt["head"].unitsPerEm
        self.hmtx = self.tt["hmtx"].metrics
        self.name = self.tt["name"].getDebugName(4) or path.name

    def glyph_name(self, ch: str) -> Optional[str]:
        return self.cmap.get(ord(ch))

    def advance(self, glyph: str) -> float:
        return self.hmtx[glyph][0] / self.upem

    def bounds(self, glyph: str) -> Optional[tuple[float, float, float, float]]:
        pen = BoundsPen(self.glyphset)
        try:
            self.glyphset[glyph].draw(pen)
        except Exception:
            return None
        if pen.bounds is None:
            return None
        u = self.upem
        return tuple(v / u for v in pen.bounds)  # type: ignore[return-value]


class FontManager:
    def __init__(self, font_dir: Path | str = FONT_DIR):
        self.font_dir = Path(font_dir)
        self._fonts: dict[str, _LoadedFont] = {}
        self._path_cache: dict[str, Optional[GlyphMetric]] = {}
        self._path_d_cache: dict[tuple[str, str], tuple[str, int]] = {}
        self._variants_cache: dict[tuple[str, bool], list[GlyphMetric]] = {}
        self._resolve_cache: dict[tuple[str, str], Optional[GlyphMetric]] = {}

    # -- loading -----------------------------------------------------------
    def _load(self, file: str) -> Optional[_LoadedFont]:
        if file in self._fonts:
            return self._fonts[file]
        p = Path(file)
        if not p.is_absolute():
            p = self.font_dir / file
        if not p.exists():
            self._fonts[file] = None  # type: ignore[assignment]
            return None
        f = _LoadedFont(p)
        self._fonts[file] = f
        return f

    def _candidates(self, style: str) -> list[str]:
        style = style or "regular"
        primary = STYLE_FILES.get(style, STYLE_FILES["regular"])
        cand = [primary, STYLE_FILES["regular"]]
        if style in ("bold", "bolditalic"):
            cand.append(STYLE_FILES["bold"])
        cand.append("STIXSizOneSymReg.ttf")
        cand.extend(_EXTRA_FALLBACKS)
        # dedupe preserving order
        seen = set()
        return [c for c in cand if not (c in seen or seen.add(c))]

    # -- metrics -----------------------------------------------------------
    def metric(self, ch: str, style: str = "regular", file: Optional[str] = None) -> GlyphMetric:
        """Metric for one character, with deterministic font fallback."""
        key = (ch, style if file is None else f"@{file}")
        if key in self._resolve_cache:
            got = self._resolve_cache[key]
            if got is not None:
                return got
        if file is not None:
            files = [file]
        else:
            files = self._candidates(style)
        for fn in files:
            f = self._load(fn)
            if f is None:
                continue
            gn = f.glyph_name(ch)
            if gn is not None:
                m = GlyphMetric(fn, gn, f.advance(gn), f.bounds(gn))
                self._resolve_cache[key] = m
                return m
        # Replacement glyph: try box, then '?'
        for repl in ("\u25a1", "?"):
            for fn in (STYLE_FILES["regular"],):
                f = self._load(fn)
                if f and f.glyph_name(repl):
                    gn = f.glyph_name(repl)
                    m = GlyphMetric(fn, gn, f.advance(gn), f.bounds(gn))
                    self._resolve_cache[key] = m
                    return m
        raise KeyError(f"no glyph available for U+{ord(ch):04X} {ch!r}")

    def has_char(self, ch: str, style: str = "regular") -> bool:
        for fn in self._candidates(style):
            f = self._load(fn)
            if f and f.glyph_name(ch):
                return True
        return False

    def advance(self, ch: str, style: str = "regular") -> float:
        return self.metric(ch, style).advance

    def text_width(self, text: str, style: str = "regular", size: float = 1.0) -> float:
        return sum(self.metric(c, style).advance for c in text) * size

    # -- size variants / stretchy pieces ----------------------------------
    def variants(self, ch: str, bold: bool = False) -> list[GlyphMetric]:
        key = (ch, bold)
        if key in self._variants_cache:
            return self._variants_cache[key]
        files = [STYLE_FILES["bold" if bold else "regular"]]
        files += _SIZE_FILES_BOL if bold else _SIZE_FILES_REG
        files += [STYLE_FILES["regular"], "STIXSizOneSymReg.ttf"]
        out: list[GlyphMetric] = []
        seen = set()
        for fn in files:
            f = self._load(fn)
            if f is None:
                continue
            gn = f.glyph_name(ch)
            if gn is None or (fn, gn) in seen:
                continue
            seen.add((fn, gn))
            out.append(GlyphMetric(fn, gn, f.advance(gn), f.bounds(gn)))
        out.sort(key=lambda m: (m.ink_height, m.advance))
        self._variants_cache[key] = out
        return out

    def piece_metrics(self, ch: str, bold: bool = False) -> Optional[dict[str, GlyphMetric]]:
        """Top / middle / bottom piece metrics for a brace-like delimiter."""
        pieces = PIECES.get(ch)
        if not pieces:
            return None
        files = _SIZE_FILES_BOL if bold else _SIZE_FILES_REG
        out: dict[str, GlyphMetric] = {}
        for label, pc in zip(("top", "mid", "bottom"), pieces):
            for fn in files + [STYLE_FILES["regular"]]:
                f = self._load(fn)
                if f and f.glyph_name(pc):
                    gn = f.glyph_name(pc)
                    out[label] = GlyphMetric(fn, gn, f.advance(gn), f.bounds(gn))
                    break
        return out if len(out) == 3 else None

    # -- outlines ----------------------------------------------------------
    def glyph_path(self, metric: GlyphMetric) -> tuple[str, int]:
        """SVG path data for a glyph in font units (y-up) and its upem."""
        key = (metric.file, metric.glyph)
        if key in self._path_d_cache:
            return self._path_d_cache[key]
        f = self._load(metric.file)
        assert f is not None
        pen = SVGPathPen(f.glyphset)
        f.glyphset[metric.glyph].draw(pen)
        d = pen.getCommands()
        self._path_d_cache[key] = (d, f.upem)
        return d, f.upem

    def space_width(self, size: float = 1.0) -> float:
        return self.metric(" ", "regular").advance * size


_DEFAULT: Optional[FontManager] = None


def default_font_manager() -> FontManager:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = FontManager()
    return _DEFAULT
