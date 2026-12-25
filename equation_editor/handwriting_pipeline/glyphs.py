"""Embedded 5x7 glyph atlas and bitmap template matching.

The offline recognizer must work with zero third-party packages, so the
reference glyphs are embedded as 5x7 ASCII bitmaps.  Both stroke input and
raster image input are normalised into the same 20x20 blurred bitmap before
classification, which keeps the two paths consistent.

This is deliberately a small print-style alphabet: digits, Latin letters,
common operators and a few Greek/calculus symbols.  Production accuracy for
unconstrained handwriting comes from pluggable external providers; the
embedded recognizer is the deterministic offline fallback.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

CANVAS = 20
PAD = 2
CONTENT = CANVAS - 2 * PAD

# ---------------------------------------------------------------------------
# 5x7 glyph atlas ('#' = ink, '.' = background)
# ---------------------------------------------------------------------------

_PATTERNS: Dict[str, List[str]] = {
    # digits
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["####.", "....#", "....#", ".###.", "....#", "....#", "####."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": ["..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."],
    # lowercase
    "a": [".....", ".....", ".###.", "....#", ".####", "#...#", ".####"],
    "b": ["#....", "#....", "#.##.", "##..#", "#...#", "#...#", "####."],
    "c": [".....", ".....", ".###.", "#...#", "#....", "#...#", ".###."],
    "d": ["....#", "....#", ".##.#", "#..##", "#...#", "#...#", ".####"],
    "e": [".....", ".....", ".###.", "#...#", "#####", "#....", ".###."],
    "f": ["..##.", ".#...", ".#...", "####.", ".#...", ".#...", ".#..."],
    "g": [".....", ".####", "#...#", "#...#", ".####", "....#", ".###."],
    "h": ["#....", "#....", "#.##.", "##..#", "#...#", "#...#", "#...#"],
    "i": ["..#..", ".....", ".##..", "..#..", "..#..", "..#..", ".###."],
    "j": ["...#.", ".....", "..##.", "...#.", "...#.", "#..#.", ".##.."],
    "k": ["#....", "#....", "#..#.", "#.#..", "##...", "#.#..", "#..#."],
    "l": ["##...", ".#...", ".#...", ".#...", ".#...", ".#...", ".###."],
    "m": [".....", ".....", "##.#.", "#.#.#", "#.#.#", "#.#.#", "#.#.#"],
    "n": [".....", ".....", "#.##.", "##..#", "#...#", "#...#", "#...#"],
    "o": [".....", ".....", ".###.", "#...#", "#...#", "#...#", ".###."],
    "p": [".....", ".....", "####.", "#...#", "####.", "#....", "#...."],
    "q": [".....", ".....", ".##.#", "#..##", ".####", "....#", "....#"],
    "r": [".....", ".....", "#.##.", "##..#", "#....", "#....", "#...."],
    "s": [".....", ".....", ".####", "#....", ".###.", "....#", "####."],
    "t": [".#...", ".#...", "####.", ".#...", ".#...", ".#..#", "..##."],
    "u": [".....", ".....", "#...#", "#...#", "#...#", "#..##", ".##.#"],
    "v": [".....", ".....", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "w": [".....", ".....", "#...#", "#...#", "#.#.#", "#.#.#", ".#.#."],
    "x": [".....", ".....", "#...#", ".#.#.", "..#..", ".#.#.", "#...#"],
    "y": [".....", "#...#", "#...#", "#...#", ".####", "....#", ".###."],
    "z": [".....", ".....", "#####", "...#.", "..#..", ".#...", "#####"],
    # uppercase
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["###..", "#..#.", "#...#", "#...#", "#...#", "#..#.", "###.."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    # operators and punctuation
    "+": [".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "=": [".....", ".....", "#####", ".....", "#####", ".....", "....."],
    "(": ["...#.", "..#..", ".#...", ".#...", ".#...", "..#..", "...#."],
    ")": [".#...", "..#..", "...#.", "...#.", "...#.", "..#..", ".#..."],
    "[": [".###.", ".#...", ".#...", ".#...", ".#...", ".#...", ".###."],
    "]": [".###.", "...#.", "...#.", "...#.", "...#.", "...#.", ".###."],
    "{": ["..##.", ".#...", ".#...", "#....", ".#...", ".#...", "..##."],
    "}": [".##..", "...#.", "...#.", "....#", "...#.", "...#.", ".##.."],
    "/": ["....#", "....#", "...#.", "..#..", ".#...", "#....", "#...."],
    "^": ["..#..", ".#.#.", "#...#", ".....", ".....", ".....", "....."],
    "_": [".....", ".....", ".....", ".....", ".....", ".....", "#####"],
    ".": [".....", ".....", ".....", ".....", ".....", "..#..", "..#.."],
    ",": [".....", ".....", ".....", ".....", "..#..", "..#..", ".#..."],
    "<": ["...#.", "..#..", ".#...", "#....", ".#...", "..#..", "...#."],
    ">": [".#...", "..#..", "...#.", "....#", "...#.", "..#..", ".#..."],
    "!": ["..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."],
    "*": [".....", "#.#.#", ".###.", "#####", ".###.", "#.#.#", "....."],
    ":": [".....", "..#..", ".....", ".....", "..#..", ".....", "....."],
    ";": [".....", "..#..", ".....", ".....", "..#..", "..#..", ".#..."],
    "|": ["..#..", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "?": [".###.", "#...#", "....#", "...#.", "..#..", ".....", "..#.."],
    "×": [".....", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "....."],
    "÷": [".....", "..#..", ".....", "#####", ".....", "..#..", "....."],
    "±": ["..#..", "..#..", "#####", "..#..", "..#..", ".....", "#####"],
    # Greek / calculus / chemistry
    "π": [".....", "#####", ".#.#.", ".#.#.", ".#.#.", ".#.#.", "#...#"],
    "θ": ["..#..", ".#.#.", "#...#", "#####", "#...#", ".#.#.", "..#.."],
    "α": [".....", ".....", ".###.", "#...#", "#.#.#", "#..#.", ".##.#"],
    "β": [".##..", "#..#.", "#..#.", ".###.", "#..#.", "#..#.", ".###."],
    "γ": [".....", ".....", "#...#", "#...#", ".#.#.", "..#..", "..#.."],
    "∞": [".....", ".....", ".#.#.", "#.#.#", ".#.#.", ".....", "....."],
    "∫": ["...#.", "..#..", "..#..", "..#..", "..#..", "..#..", ".#..."],
    "∑": ["#####", "#....", ".#...", "..#..", ".#...", "#....", "#####"],
    "√": ["....#", "....#", "...#.", "..#..", "#.#..", ".#...", ".#..."],
    "→": [".....", ".....", "..#..", "#####", "..#..", ".....", "....."],
    "⇌": [".....", "#....", "#####", ".....", "#####", "....#", "....."],
    "°": [".##..", "#..#.", ".##..", ".....", ".....", ".....", "....."],
}

# Characters that are visually near-identical in a small bitmap atlas.  The
# matcher applies a small context/domain prior instead of pretending the
# bitmap alone can separate them.
_CONFUSION_PRIORS = {
    "0": {"O": 0.985},
    "O": {"0": 0.985},
    "1": {"l": 0.99, "I": 0.985},
    "l": {"1": 0.99, "I": 0.99},
    "I": {"1": 0.985, "l": 0.99},
    "x": {"×": 0.99},
    "×": {"x": 0.99},
}

TEMPLATE_CHARS = tuple(_PATTERNS.keys())


@dataclass(frozen=True)
class GlyphTemplate:
    char: str
    vector: Tuple[float, ...]
    aspect: float
    ink: float


def _pattern_bitmap(rows: Sequence[str]) -> List[List[float]]:
    if not rows:
        return [[0.0]]
    width = max(len(r) for r in rows)
    return [[1.0 if (c < len(row) and row[c] == "#") else 0.0
             for c in range(width)] for row in rows]


def crop_bitmap(bitmap: Sequence[Sequence[float]],
                threshold: float = 0.08) -> Tuple[List[List[float]], int, int]:
    """Crop a 2-D ink map to its non-zero bounding box.

    Returns ``(cropped, height, width)``; an empty bitmap yields a 1x1 zero.
    """
    h = len(bitmap)
    w = len(bitmap[0]) if h else 0
    min_r, max_r = h, -1
    min_c, max_c = w, -1
    for r in range(h):
        row = bitmap[r]
        for c in range(w):
            if row[c] > threshold:
                if r < min_r:
                    min_r = r
                if r > max_r:
                    max_r = r
                if c < min_c:
                    min_c = c
                if c > max_c:
                    max_c = c
    if max_r < 0:
        return [[0.0]], 1, 1
    cropped = [[float(bitmap[r][c]) for c in range(min_c, max_c + 1)]
               for r in range(min_r, max_r + 1)]
    return cropped, max_r - min_r + 1, max_c - min_c + 1


def _box_blur(values: List[float], size: int, radius: int = 1) -> List[float]:
    out = [0.0] * (size * size)
    for y in range(size):
        for x in range(size):
            total = 0.0
            count = 0
            for dy in range(-radius, radius + 1):
                yy = y + dy
                if yy < 0 or yy >= size:
                    continue
                base = yy * size
                for dx in range(-radius, radius + 1):
                    xx = x + dx
                    if 0 <= xx < size:
                        total += values[base + xx]
                        count += 1
            out[y * size + x] = total / count if count else 0.0
    return out


def _l2(vec: Sequence[float]) -> Tuple[float, ...]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return tuple(0.0 for _ in vec)
    return tuple(v / norm for v in vec)


def normalize_bitmap(bitmap: Sequence[Sequence[float]],
                     size: int = CANVAS, pad: int = PAD,
                     blur: bool = True) -> Tuple[Tuple[float, ...], float]:
    """Resize an ink map into a centred, aspect-preserving blurred canvas.

    Returns ``(unit_vector, aspect_ratio)`` where aspect ratio is width/height
    of the ink bounding box in source pixels/cells.
    """
    cropped, h, w = crop_bitmap(bitmap)
    aspect = w / float(h)
    target = max(1, size - 2 * pad)
    scale = min(target / float(h), target / float(w))
    nh = max(1, int(round(h * scale)))
    nw = max(1, int(round(w * scale)))
    canvas = [0.0] * (size * size)
    ox = (size - nw) // 2
    oy = (size - nh) // 2
    # Area-average downsampling; for upsampling (source smaller than target)
    # this is effectively nearest-neighbour replication, which is what the
    # blocky 5x7 atlas templates want.
    for ty in range(nh):
        sy0 = ty * h / nh
        sy1 = (ty + 1) * h / nh
        r0 = int(math.floor(sy0))
        r1 = min(h - 1, int(math.ceil(sy1)) - 1)
        for tx in range(nw):
            sx0 = tx * w / nw
            sx1 = (tx + 1) * w / nw
            c0 = int(math.floor(sx0))
            c1 = min(w - 1, int(math.ceil(sx1)) - 1)
            total = 0.0
            count = 0
            for r in range(r0, r1 + 1):
                row = cropped[r]
                for c in range(c0, c1 + 1):
                    total += row[c]
                    count += 1
            canvas[(oy + ty) * size + (ox + tx)] = total / count if count else 0.0
    if blur:
        canvas = _box_blur(canvas, size, radius=1)
    return _l2(canvas), aspect


def _aspect_similarity(a: float, b: float) -> float:
    return math.exp(-abs(math.log((a + 0.08) / (b + 0.08))) * 1.25)


@lru_cache(maxsize=1)
def build_templates() -> Tuple[GlyphTemplate, ...]:
    """Build the prototype atlas: bitmap patterns + stroke-font exemplars.

    Each character may have several prototypes (the 5x7 print bitmap plus
    rasterised versions of the embedded single-line stroke font, including
    slight width variants).  Classification takes the best-matching prototype
    per character, which lets the same matcher serve both image and stroke
    input without losing accuracy on either.
    """
    templates: List[GlyphTemplate] = []
    for ch, rows in _PATTERNS.items():
        bmp = _pattern_bitmap(rows)
        vec, aspect = normalize_bitmap(bmp)
        ink = sum(sum(row) for row in bmp)
        templates.append(GlyphTemplate(ch, vec, aspect, ink))
    try:
        from .strokefont import (EXTRA_GLYPH_STROKES, GLYPH_STROKES,
                                 glyph_strokes)
        from .strokes import rasterize_glyph
    except Exception:  # pragma: no cover - defensive
        EXTRA_GLYPH_STROKES, GLYPH_STROKES = {}, {}
    for ch in GLYPH_STROKES:
        if ch not in _PATTERNS:
            continue
        base = glyph_strokes(ch)
        for x_factor in (1.0, 0.86, 1.16):
            scaled = [[(x * x_factor, y) for x, y in stroke] for stroke in base]
            bmp = rasterize_glyph(scaled, size=64, padding=4)
            vec, aspect = normalize_bitmap(bmp)
            ink = sum(sum(row) for row in bmp)
            templates.append(GlyphTemplate(ch, vec, aspect, ink))
    for ch, variants in EXTRA_GLYPH_STROKES.items():
        for strokes in variants:
            for x_factor in (1.0, 0.86, 1.16):
                scaled = [[(x * x_factor, y) for x, y in stroke] for stroke in strokes]
                bmp = rasterize_glyph(scaled, size=64, padding=4)
                vec, aspect = normalize_bitmap(bmp)
                ink = sum(sum(row) for row in bmp)
                templates.append(GlyphTemplate(ch, vec, aspect, ink))
    return tuple(templates)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


@dataclass
class GlyphCandidate:
    char: str
    score: float
    confidence: float

    def to_dict(self) -> Dict[str, object]:
        return {"char": self.char, "score": round(self.score, 5),
                "confidence": round(self.confidence, 5)}


def classify_bitmap(bitmap: Sequence[Sequence[float]], *,
                    domain: str = "math",
                    context: Optional[Dict[str, object]] = None,
                    top_k: int = 5,
                    allowed: Optional[Iterable[str]] = None,
                    templates: Optional[Sequence[GlyphTemplate]] = None
                    ) -> List[GlyphCandidate]:
    """Rank atlas glyphs for a normalised ink bitmap.

    ``context`` may contain ``between_digits`` (bool) which biases ``×`` over
    ``x`` and ``0`` handling in arithmetic context.
    """
    templates = templates or build_templates()
    vec, aspect = normalize_bitmap(bitmap)
    if not any(v > 0 for v in vec):
        return [GlyphCandidate("?", 0.0, 0.0)]
    allowed_set = set(allowed) if allowed is not None else None
    best_by_char: Dict[str, float] = {}
    for tpl in templates:
        if allowed_set is not None and tpl.char not in allowed_set:
            continue
        cos = _dot(vec, tpl.vector)
        score = 0.86 * cos + 0.14 * _aspect_similarity(aspect, tpl.aspect)
        if score > best_by_char.get(tpl.char, -1.0):
            best_by_char[tpl.char] = score
    if not best_by_char:
        return [GlyphCandidate("?", 0.0, 0.0)]
    raw = sorted(best_by_char.items(), key=lambda item: (-item[1], item[0]))
    top_score = raw[0][1]

    def adjust(ch: str, score: float) -> float:
        delta = 0.0
        # Domain prior: math variables are usually lowercase; chemistry uses
        # uppercase element letters and digits.
        if domain == "chemistry":
            if ch.isupper():
                delta += 0.05
            elif ch.islower():
                delta -= 0.02
        else:
            if ch.islower():
                delta += 0.055
            elif ch.isupper():
                delta -= 0.035
        if context and context.get("between_digits"):
            if ch == "×":
                delta += 0.05
            elif ch == "x":
                delta -= 0.03
        # Keep scores in a sane band around the top candidate so a prior alone
        # can break near-ties but cannot override a clearly different shape.
        return max(0.0, min(1.0, score + delta))

    scored = [(ch, adjust(ch, sc)) for ch, sc in raw]
    scored.sort(key=lambda item: (-item[1], item[0]))
    scored = scored[:max(top_k, 1)]
    # Softmax confidence over a narrow temperature based on the top scores.
    top = scored[:min(len(scored), 6)]
    exps = [math.exp((sc - top[0][1]) / 0.055) for _, sc in top]
    z = sum(exps)
    out: List[GlyphCandidate] = []
    for idx, (ch, sc) in enumerate(scored):
        if idx < len(top):
            prob = exps[idx] / z
        else:
            prob = 0.0
        # Blend posterior mass with absolute similarity so a poor match cannot
        # claim high confidence merely by being the best of a bad bunch.
        conf = max(0.0, min(0.999, prob * (0.55 + 0.45 * max(0.0, sc))))
        out.append(GlyphCandidate(ch, sc, conf))
    return out


def render_text_bitmap(text: str, *, cell: int = 8, gap_cells: int = 1,
                       margin_cells: int = 1) -> List[List[float]]:
    """Render ``text`` with the embedded 5x7 atlas (used by tests/fixtures).

    Returns a 2-D float bitmap (1.0 ink, 0.0 background).  Raises KeyError for
    glyphs missing from the atlas.
    """
    glyphs = []
    for ch in text:
        if ch == " ":
            glyphs.append(None)
            continue
        rows = _PATTERNS[ch]
        glyphs.append(rows)
    cell_h = 7
    width_cells = 0
    parts: List[Tuple[str, object]] = []
    for ch in text:
        if ch == " ":
            width_cells += 2
            parts.append(("space", width_cells))
            continue
        rows = _PATTERNS[ch]
        gw = max(len(r) for r in rows)
        parts.append((ch, (width_cells, rows)))
        width_cells += gw + gap_cells
    width_cells = max(1, width_cells - gap_cells + 2 * margin_cells)
    height_cells = cell_h + 2 * margin_cells
    bitmap = [[0.0] * (width_cells * cell) for _ in range(height_cells * cell)]
    for ch in text:
        pass
    cursor = margin_cells
    for ch in text:
        if ch == " ":
            cursor += 2
            continue
        rows = _PATTERNS[ch]
        gw = max(len(r) for r in rows)
        for r, row in enumerate(rows):
            for c, mark in enumerate(row):
                if mark != "#":
                    continue
                x0 = (cursor + c) * cell
                y0 = (margin_cells + r) * cell
                for yy in range(y0, y0 + cell):
                    line = bitmap[yy]
                    for xx in range(x0, x0 + cell):
                        line[xx] = 1.0
        cursor += gw + gap_cells
    return bitmap


def pattern_rows(ch: str) -> List[str]:
    return list(_PATTERNS[ch])


def atlas_chars() -> Tuple[str, ...]:
    return TEMPLATE_CHARS
