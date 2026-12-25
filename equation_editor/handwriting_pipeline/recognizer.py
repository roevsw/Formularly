"""Deterministic offline recognizer for stroke and raster image input.

Pipeline::

    input -> normalise -> segment glyphs -> atlas classification
          -> 2-D layout analysis (fractions, scripts, numbers, functions)
          -> LaTeX -> parser validation/canonicalisation

The recogniser is intentionally conservative: every candidate is parsed with
:mod:`handwriting_pipeline.latex_ast` and invalid parses receive a confidence
penalty instead of being silently returned as if they were trustworthy.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .errors import InvalidInputError
from .glyphs import GlyphCandidate, classify_bitmap
from .image import Bitmap, Component, connected_components, decode_image, parse_svg_strokes
from .latex_ast import parse_latex
from .models import MAX_ALTERNATIVES
from .preprocess import (filter_components, group_line_bands,
                         preprocess_bitmap)
from .strokes import (BoxItem, GlyphGroup, Stroke, group_items, median,
                      normalize_strokes, parse_strokes, rasterize_glyph,
                      strokes_to_items)

FUNCTION_NAMES = ("arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
                  "sin", "cos", "tan", "cot", "sec", "csc", "log", "ln",
                  "exp", "lim", "max", "min", "sqrt")

_CHAR_LATEX = {
    "×": r"\times", "÷": r"\div", "π": r"\pi", "θ": r"\theta",
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "∞": r"\infty",
    "±": r"\pm", "∫": r"\int", "∑": r"\sum", "→": r"\to",
    "⇌": r"\rightleftharpoons", "°": r"^{\circ}",
    "√": r"\sqrt",
    "\\": r"\setminus",
}


@dataclass
class GlyphBox:
    char: str
    confidence: float
    x0: float
    y0: float
    x1: float
    y1: float
    candidates: List[Tuple[str, float]] = field(default_factory=list)
    bar_hint: bool = False

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0


@dataclass
class LayoutResult:
    latex: str
    raw_latex: str
    confidence: float
    valid: bool
    ast: Optional[Dict[str, Any]] = None
    warnings: List[str] = field(default_factory=list)
    alternatives: List[Tuple[str, float]] = field(default_factory=list)
    glyphs: int = 0

    def to_hypotheses(self, provider: str, max_alternatives: int = 3) -> List[Dict[str, Any]]:
        out = [{"latex": self.latex, "confidence": self.confidence,
                "ast": self.ast if self.valid else None,
                "valid": self.valid, "warnings": list(self.warnings)}]
        seen = {self.latex}
        for latex, conf in self.alternatives:
            if latex in seen:
                continue
            seen.add(latex)
            out.append({"latex": latex, "confidence": conf, "ast": None,
                        "valid": None, "warnings": []})
            if len(out) > max_alternatives:
                break
        return out


# ---------------------------------------------------------------------------
# Glyph classification adapters
# ---------------------------------------------------------------------------

def _classify_group_bitmap(bitmap: Sequence[Sequence[float]], *,
                           domain: str) -> Tuple[str, float, List[Tuple[str, float]]]:
    cands = classify_bitmap(bitmap, domain=domain, top_k=6)
    if not cands:
        return "?", 0.0, []
    top = cands[0]
    return top.char, top.confidence, [(c.char, c.confidence) for c in cands]


def classify_stroke_groups(groups: Sequence[GlyphGroup], *, domain: str = "math") -> List[GlyphBox]:
    glyphs: List[GlyphBox] = []
    for group in groups:
        stroke_lists = [item.payload for item in group.items]
        bitmap = rasterize_glyph(stroke_lists, size=64, padding=4)
        ch, conf, cands = _classify_group_bitmap(bitmap, domain=domain)
        glyphs.append(GlyphBox(ch, conf, group.x0, group.y0, group.x1, group.y1,
                               cands, group.bar_hint))
    return glyphs


def _component_group_bitmap(bitmap: Bitmap, group: GlyphGroup) -> List[List[float]]:
    x0 = max(0, int(round(group.x0)))
    y0 = max(0, int(round(group.y0)))
    x1 = min(bitmap.width - 1, int(round(group.x1)))
    y1 = min(bitmap.height - 1, int(round(group.y1)))
    w = max(1, x1 - x0 + 1)
    h = max(1, y1 - y0 + 1)
    out = [[0.0] * w for _ in range(h)]
    for item in group.items:
        comp: Component = item.payload
        for (px, py) in comp.pixels:
            rx, ry = px - x0, py - y0
            if 0 <= rx < w and 0 <= ry < h:
                out[ry][rx] = 1.0
    return out


def classify_image_groups(bitmap: Bitmap, groups: Sequence[GlyphGroup], *,
                          domain: str = "math") -> List[GlyphBox]:
    glyphs: List[GlyphBox] = []
    for group in groups:
        gbmp = _component_group_bitmap(bitmap, group)
        ch, conf, cands = _classify_group_bitmap(gbmp, domain=domain)
        glyphs.append(GlyphBox(ch, conf, group.x0, group.y0, group.x1, group.y1,
                               cands, group.bar_hint))
    return glyphs


# ---------------------------------------------------------------------------
# Layout analysis
# ---------------------------------------------------------------------------

def _quantile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    vals = sorted(values)
    idx = int(round(q * (len(vals) - 1)))
    return vals[max(0, min(len(vals) - 1, idx))]


def _combine_confidences(values: Sequence[float], *, min_weight: float = 0.35,
                         cap: float = 0.98) -> float:
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    mn = min(values)
    return max(0.0, min(cap, (1 - min_weight) * mean + min_weight * mn))


def _is_fraction_char(ch: str) -> bool:
    return ch in ("-", "_", "—", "–")


def _char_candidates(ch: str, candidates: Sequence[Tuple[str, float]]) -> set:
    return {ch} | {c for c, _ in candidates}


def _contextual_char(g: GlyphBox, prev_char: Optional[str], next_char: Optional[str],
                     domain: str) -> str:
    ch = g.char
    cands = _char_candidates(ch, g.candidates)
    prev_digit = prev_char is not None and prev_char.isdigit()
    next_digit = next_char is not None and next_char.isdigit()
    prev_alpha = prev_char is not None and prev_char.isalpha()
    next_alpha = next_char is not None and next_char.isalpha()
    op_chars = set("+-=×(*/^<>")
    if prev_digit and next_digit:
        if ch in ("x", "×") and "×" in cands:
            return "×"
        if domain == "math":
            if ch in ("O", "o") and "0" in cands:
                return "0"
            if ch in ("l", "I", "|") and "1" in cands:
                return "1"
    if domain == "math":
        # A hand-drawn cross is the variable x unless it sits between digits,
        # where it is the multiplication sign.
        if ch == "×" and not (prev_digit and next_digit) and "x" in cands:
            return "x"
        # A 1/l/I glyph is a digit unless it sits inside a letter run.
        if ch in ("l", "I", "|", "1") and "1" in cands:
            if prev_alpha and next_alpha and "i" in cands:
                return "i"          # si n / l i m -> i
            if (prev_alpha or next_alpha) and next_char in ("n", "g"):
                return "l"          # ln / log
            if not (prev_alpha and next_alpha):
                return "1"
        # i/l confusion inside a run of lowercase letters: prefer i when the
        # neighbours look like a word/function fragment.
        if ch in ("l", "I", "1") and "i" in cands and prev_alpha and next_alpha:
            return "i"
        # Leading l in ln/log/lim is frequently read as i by the atlas.
        if ch == "i" and "l" in cands and not prev_alpha and \
                next_char in ("o", "n", "m", "i"):
            return "l"
    if domain == "chemistry":
        # Formula letters are uppercase; keep O as oxygen.
        if ch == "0" and "O" in cands and (prev_char or "").isalpha():
            return "O"
    return ch


def _map_char(ch: str) -> str:
    if ch in _CHAR_LATEX:
        return _CHAR_LATEX[ch]
    return ch


def _merge_function_names(parts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge runs of single-letter tokens that spell a known function name."""
    out: List[Dict[str, Any]] = []
    i = 0
    n = len(parts)
    while i < n:
        part = parts[i]
        text = part["text"]
        if len(text) == 1 and text.isalpha():
            matched = None
            for name in FUNCTION_NAMES:
                if i + len(name) <= n:
                    chunk = parts[i:i + len(name)]
                    if all(len(p["text"]) == 1 and p["text"].isalpha()
                           and p.get("plain", True) for p in chunk):
                        if "".join(p["text"] for p in chunk) == name:
                            matched = name
                            break
            if matched:
                chunk = parts[i:i + len(matched)]
                conf = _combine_confidences([p["conf"] for p in chunk], cap=0.98)
                # Only treat sqrt as a function; it is post-processed separately.
                out.append({"text": "\\" + matched, "conf": conf * 0.98,
                            "plain": True, "glyphs": sum((p.get("glyphs", 1) for p in chunk), 0)})
                i += len(matched)
                continue
        out.append(part)
        i += 1
    return out


def _apply_sqrt(parts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    i = 0
    while i < len(parts):
        part = parts[i]
        if part["text"] == "\\sqrt":
            if i + 1 < len(parts):
                nxt = parts[i + 1]["text"]
                inner = nxt
                if inner.startswith("(") and inner.endswith(")") and len(inner) >= 2:
                    inner = inner[1:-1]
                out.append({"text": "\\sqrt{" + inner + "}",
                            "conf": min(part["conf"], parts[i + 1]["conf"]) * 0.96})
                i += 2
                continue
            out.append({"text": "\\sqrt{}", "conf": part["conf"] * 0.8})
            i += 1
            continue
        out.append(part)
        i += 1
    return out


def apply_chemistry_subscripts(raw: str) -> str:
    """Convert formula digits to subscripts in chemistry mode."""
    # Only apply when the text looks like a formula (letters + digits/parens,
    # no operators other than + - and parentheses).
    if not re.search(r"[A-Za-z]", raw):
        return raw
    if re.search(r"[=<>^\\]", raw):
        return raw
    s = raw.replace(" ", "")
    # digits following a letter or closing paren -> subscript
    s = re.sub(r"(?<=[A-Za-z\)])(\d+)", r"_{\1}", s)
    return s


def _layout(glyphs: List[GlyphBox], depth: int = 0, *,
            domain: str = "math") -> Tuple[str, float, List[str]]:
    if not glyphs:
        return "", 1.0, []
    if depth > 12:
        return " ".join(_map_char(g.char) for g in sorted(glyphs, key=lambda g: g.x0)), 0.25, [
            "layout nesting limit reached"]
    heights = [g.height for g in glyphs if g.height > 1e-6]
    ref_h = max(heights) if heights and len(heights) <= 4 else _quantile(heights, 0.72)
    if ref_h <= 1e-6:
        ref_h = 1.0
    # Tiny ink blobs are dots (decimal points / periods), never letters.
    adjusted: List[GlyphBox] = []
    changed_tiny = False
    for g in glyphs:
        if max(g.width, g.height) <= 0.32 * ref_h and g.char != "-" and g.bar_hint is False:
            if g.char != ".":
                changed_tiny = True
            adjusted.append(replace(g, char=".", confidence=max(g.confidence, 0.8),
                                    candidates=[(".", 0.85), (",", 0.3)]))
        else:
            adjusted.append(g)
    if changed_tiny:
        glyphs = adjusted
    warnings: List[str] = []

    # ---- fraction detection -------------------------------------------
    bar_candidates = [
        g for g in glyphs
        if g.bar_hint or (
            _is_fraction_char(g.char) and g.width >= 1.8 * ref_h
            and g.height <= 0.5 * g.width)
    ]
    bar_candidates.sort(key=lambda g: -g.width)
    for bar in bar_candidates:
        if bar.width < 1.4 * ref_h and not bar.bar_hint:
            continue
        tol = 0.12 * bar.width
        above: List[GlyphBox] = []
        below: List[GlyphBox] = []
        left: List[GlyphBox] = []
        right: List[GlyphBox] = []
        for g in glyphs:
            if g is bar:
                continue
            if (bar.x0 - tol) <= g.cx <= (bar.x1 + tol):
                if g.cy < bar.cy - 0.06 * ref_h:
                    above.append(g)
                elif g.cy > bar.cy + 0.06 * ref_h:
                    below.append(g)
                else:
                    (left if g.cx < bar.cx else right).append(g)
            else:
                (left if g.cx < bar.cx else right).append(g)
        if above and below:
            content_x0 = min(g.x0 for g in above + below)
            content_x1 = max(g.x1 for g in above + below)
            if bar.width >= 0.55 * max(1e-6, content_x1 - content_x0):
                ltxt, lconf, lw = _layout(left, depth + 1, domain=domain) if left else ("", 1.0, [])
                ntxt, nconf, nw = _layout(above, depth + 1, domain=domain)
                dtxt, dconf, dw = _layout(below, depth + 1, domain=domain)
                rtxt, rconf, rw = _layout(right, depth + 1, domain=domain) if right else ("", 1.0, [])
                conf = _combine_confidences(
                    [bar.confidence] + [g.confidence for g in above + below], cap=0.98) * 0.985
                pieces = [p for p in (ltxt, "\\frac{" + ntxt + "}{" + dtxt + "}", rtxt) if p]
                raw = " ".join(pieces)
                warnings.extend(lw + nw + dw + rw)
                return raw, conf, warnings
            # fall through to regular layout if bar does not span content

    # ---- script detection ---------------------------------------------
    # Baseline is estimated from the tallest glyphs (the main line); a glyph
    # is a script when it is vertically displaced from that baseline and is
    # not dramatically larger than the base line.  Note that a superscript
    # digit can be nearly as tall as a lowercase x-height base (e.g. x^2), so
    # displacement -- not just relative height -- is the primary signal.
    max_h = max((g.height for g in glyphs), default=ref_h)
    baseline_glyphs = [g for g in glyphs if g.height >= 0.92 * max_h]
    baseline_cy = median([g.cy for g in baseline_glyphs],
                         default=median([g.cy for g in glyphs], default=0.0))

    def script_kind(g: GlyphBox) -> Optional[str]:
        if g.char in (".", ",", ":", ";", "'", "-", "_", "—"):
            return None
        if g.height > 1.3 * ref_h:
            return None
        dy = g.cy - baseline_cy
        if dy < -0.22 * ref_h:
            return "sup"
        if dy > 0.22 * ref_h:
            return "sub"
        return None

    ordered = sorted(glyphs, key=lambda g: (g.x0, g.y0))
    parts: List[Dict[str, Any]] = []
    i = 0
    n = len(ordered)
    while i < n:
        g = ordered[i]
        # Explicit caret/underscore glyphs force the following glyph into a
        # script even when it was written at normal size.
        if g.char in ("^", "_") and i + 1 < n:
            kind_char = "sup" if g.char == "^" else "sub"
            j = i + 1
            group: List[GlyphBox] = []
            if j < n and ordered[j].char not in ("^", "_"):
                group.append(ordered[j])
                j += 1
                while j < n and script_kind(ordered[j]) == kind_char:
                    group.append(ordered[j])
                    j += 1
            if group:
                sub_raw, sub_conf, sub_warn = _layout(group, depth + 1, domain=domain)
                warnings.extend(sub_warn)
                suffix = ("^{" if kind_char == "sup" else "_{") + sub_raw + "}"
                if parts:
                    parts[-1]["text"] += suffix
                    parts[-1]["conf"] = min(parts[-1]["conf"], sub_conf) * 0.97
                else:
                    parts.append({"text": suffix, "conf": sub_conf * 0.85})
                i = j
                continue
        kind = script_kind(g)
        if kind is not None:
            group: List[GlyphBox] = []
            j = i
            while j < n and script_kind(ordered[j]) == kind:
                group.append(ordered[j])
                j += 1
            sub_raw, sub_conf, sub_warn = _layout(group, depth + 1, domain=domain)
            warnings.extend(sub_warn)
            # Compact a trailing sign for simple numeric scripts ("3 +" is not
            # a valid expression; "3+" is only meaningful as chemistry text).
            suffix = ("^{" if kind == "sup" else "_{") + sub_raw + "}"
            if parts:
                parts[-1]["text"] = parts[-1]["text"] + suffix
                parts[-1]["conf"] = min(parts[-1]["conf"], sub_conf) * 0.99
            else:
                parts.append({"text": "{}{{{}}}".format(kind, sub_raw),
                              "conf": sub_conf * 0.85})
                parts[-1]["text"] = ("{}^{" if kind == "sup" else "{}_{") + sub_raw + "}"
            i = j
            continue
        # normal glyph: gather neighbours for contextual repair
        prev_ch = ordered[i - 1].char if i > 0 and script_kind(ordered[i - 1]) is None else None
        next_ch = ordered[i + 1].char if i + 1 < n and script_kind(ordered[i + 1]) is None else None
        ch = _contextual_char(g, prev_ch, next_ch, domain)
        text = _map_char(ch)

        if domain == "chemistry" and ch.isalpha():
            # Merge letters of an element/formula symbol into one token.
            if parts and re.fullmatch(r"[A-Za-z()]+", parts[-1]["text"]) \
                    and not parts[-1].get("scripted"):
                parts[-1]["text"] += ch
                parts[-1]["conf"] = min(parts[-1]["conf"], g.confidence)
            else:
                parts.append({"text": ch, "conf": g.confidence, "plain": True})
            i += 1
            continue

        # Multi-digit numbers and decimal points
        if ch.isdigit():
            prev_text = parts[-1]["text"] if parts else ""
            can_append = False
            if parts and parts[-1].get("plain") and re.fullmatch(r"\d+(?:\.\d*)?", prev_text) and i > 0:
                max_gap = 1.25 * ref_h if prev_text.endswith(".") else 0.65 * ref_h
                can_append = (g.x0 - ordered[i - 1].x1) <= max_gap
            if can_append:
                parts[-1]["text"] += ch
                parts[-1]["conf"] = min(parts[-1]["conf"], g.confidence)
                parts[-1]["glyphs"] = parts[-1].get("glyphs", 1) + 1
            else:
                parts.append({"text": ch, "conf": g.confidence, "plain": True, "glyphs": 1})
            i += 1
            continue
        if ch == "." and parts and re.fullmatch(r"\d+", parts[-1]["text"]) \
                and i + 1 < n and ordered[i + 1].char.isdigit():
            parts[-1]["text"] += "."
            parts[-1]["conf"] = min(parts[-1]["conf"], g.confidence)
            i += 1
            continue
        parts.append({"text": text, "conf": g.confidence, "plain": True, "glyphs": 1})
        i += 1

    parts = _merge_function_names(parts)
    parts = _apply_sqrt(parts)
    raw = " ".join(p["text"] for p in parts).strip()
    confs = [p["conf"] for p in parts]
    conf = _combine_confidences(confs) if confs else 0.0
    return raw, conf, warnings


# ---------------------------------------------------------------------------
# Post-processing & alternatives
# ---------------------------------------------------------------------------

def _canonicalize(raw: str, confidence: float, warnings: List[str], *,
                  domain: str, chem_subscripts: bool = True,
                  repair: bool = True) -> LayoutResult:
    text = raw
    if domain == "chemistry" and chem_subscripts:
        text = apply_chemistry_subscripts(text)
    res = parse_latex(text, repair=repair)
    all_warnings = list(warnings)
    if res.valid and res.ast is not None:
        if res.warnings:
            all_warnings.extend(res.warnings)
        return LayoutResult(latex=res.latex, raw_latex=raw,
                            confidence=max(0.0, min(0.98, confidence)),
                            valid=True, ast=res.ast, warnings=all_warnings)
    if res.errors:
        msg = res.errors[0].get("message", "parse error")
        all_warnings.append("auto-validation failed: " + str(msg))
    return LayoutResult(latex=text.strip(), raw_latex=raw,
                        confidence=max(0.0, min(0.98, confidence * 0.55)),
                        valid=False, ast=None, warnings=all_warnings)


def _alternatives(glyphs: Sequence[GlyphBox], base_latex: str, base_conf: float,
                  *, domain: str, chem_subscripts: bool, repair: bool,
                  limit: int = 4) -> List[Tuple[str, float]]:
    scored: List[Tuple[float, int, str, float]] = []
    for idx, g in enumerate(glyphs):
        if not g.candidates:
            continue
        top_char, top_conf = g.candidates[0]
        for alt_char, alt_conf in g.candidates[1:3]:
            if alt_char == top_char or alt_char == g.char:
                continue
            if alt_conf < 0.10:
                continue
            ratio = alt_conf / max(top_conf, 1e-6)
            if ratio < 0.18:
                continue
            scored.append((ratio, idx, alt_char, alt_conf))
    scored.sort(key=lambda t: -t[0])
    results: List[Tuple[str, float]] = []
    seen = {base_latex}
    used_idx = set()
    for ratio, idx, alt_char, alt_conf in scored:
        if idx in used_idx:
            continue
        used_idx.add(idx)
        if len(results) >= limit:
            break
        alt_glyphs = [replace(g) if j == idx else g for j, g in enumerate(glyphs)]
        alt_glyphs[idx].char = alt_char
        alt_glyphs[idx].confidence = alt_conf
        raw, conf, _ = _layout(alt_glyphs, domain=domain)
        res = _canonicalize(raw, conf * 0.92, [], domain=domain,
                            chem_subscripts=chem_subscripts, repair=repair)
        if not res.valid or res.latex in seen or not res.latex:
            continue
        seen.add(res.latex)
        results.append((res.latex, min(base_conf * 0.9, res.confidence)))
    results.sort(key=lambda t: -t[1])
    return results


def layout_glyphs(glyphs: List[GlyphBox], *, domain: str = "math",
                  chem_subscripts: bool = True, repair: bool = True,
                  max_alternatives: int = 3) -> LayoutResult:
    """Public layout entry point (also convenient for unit tests)."""
    if not glyphs:
        raise InvalidInputError("no glyphs to lay out")
    raw, conf, warnings = _layout(glyphs, domain=domain)
    result = _canonicalize(raw, conf, warnings, domain=domain,
                           chem_subscripts=chem_subscripts, repair=repair)
    if max_alternatives > 0:
        result.alternatives = _alternatives(
            glyphs, result.latex, result.confidence, domain=domain,
            chem_subscripts=chem_subscripts, repair=repair,
            limit=min(max_alternatives, MAX_ALTERNATIVES))
    return result


# ---------------------------------------------------------------------------
# Public recognisers
# ---------------------------------------------------------------------------

def recognize_strokes(payload: Any, *, domain: str = "math",
                      chem_subscripts: bool = True, repair: bool = True,
                      max_alternatives: int = 3) -> LayoutResult:
    strokes = parse_strokes(payload)
    strokes = normalize_strokes(strokes)
    items = strokes_to_items(strokes)
    groups = group_items(items)
    glyphs = classify_stroke_groups(groups, domain=domain)
    result = layout_glyphs(glyphs, domain=domain, chem_subscripts=chem_subscripts,
                           repair=repair, max_alternatives=max_alternatives)
    result.glyphs = len(glyphs)
    return result


def _layout_component_band(bitmap: Bitmap, comps: Sequence[Component], *,
                           domain: str, chem_subscripts: bool, repair: bool,
                           max_alternatives: int) -> LayoutResult:
    items = [BoxItem(c.x0, c.y0, c.x1, c.y1, payload=c, source="image")
             for c in comps]
    groups = group_items(items)
    glyphs = classify_image_groups(bitmap, groups, domain=domain)
    result = layout_glyphs(glyphs, domain=domain, chem_subscripts=chem_subscripts,
                           repair=repair, max_alternatives=max_alternatives)
    result.glyphs = len(glyphs)
    return result


def recognize_image_bytes(data: bytes, mime_type: Optional[str] = None, *,
                          domain: str = "math", chem_subscripts: bool = True,
                          repair: bool = True, max_alternatives: int = 3) -> LayoutResult:
    bitmap = decode_image(data, mime_type)
    bitmap, report = preprocess_bitmap(bitmap)
    comps = connected_components(bitmap, min_area=2)
    comps = filter_components(comps)
    if not comps:
        raise InvalidInputError("image contains no ink")
    bands = group_line_bands(comps)
    if len(bands) <= 1:
        result = _layout_component_band(bitmap, bands[0] if bands else comps,
                                       domain=domain, chem_subscripts=chem_subscripts,
                                       repair=repair,
                                       max_alternatives=max_alternatives)
        result.warnings = list(report.applied) + list(result.warnings)
        return result
    results: List[LayoutResult] = []
    for band in bands:
        try:
            results.append(_layout_component_band(
                bitmap, band, domain=domain, chem_subscripts=chem_subscripts,
                repair=repair, max_alternatives=0))
        except InvalidInputError:
            continue
    if not results:
        raise InvalidInputError("image contains no ink")

    def score(res: LayoutResult) -> float:
        return res.confidence if res.valid else res.confidence * 0.55

    best_idx = max(range(len(results)),
                   key=lambda i: (score(results[i]), results[i].glyphs))
    best = results[best_idx]
    warnings = list(report.applied)
    warnings.append(
        f"multiple text lines detected; recognized line {best_idx + 1} of {len(results)}")
    best.warnings = warnings + list(best.warnings)
    seen = {best.latex}
    alt_limit = max_alternatives if max_alternatives > 0 else MAX_ALTERNATIVES
    for i, res in enumerate(results):
        if i == best_idx or not res.latex or res.latex in seen:
            continue
        if len(best.alternatives) >= alt_limit:
            break
        seen.add(res.latex)
        best.alternatives.append((res.latex, min(res.confidence, best.confidence * 0.85)))
    return best


def recognize_svg(svg_text: str, *, domain: str = "math",
                  chem_subscripts: bool = True, repair: bool = True,
                  max_alternatives: int = 3) -> LayoutResult:
    raw_strokes = parse_svg_strokes(svg_text)
    payload = [[[float(x), float(y)] for x, y in poly] for poly in raw_strokes]
    return recognize_strokes(payload, domain=domain, chem_subscripts=chem_subscripts,
                             repair=repair, max_alternatives=max_alternatives)


_chem_script_transform = apply_chemistry_subscripts
