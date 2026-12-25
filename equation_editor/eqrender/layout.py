"""TeX-like box layout for presentation MathML.

Coordinates are in *em units of the base font size* (1.0 == 12 pt when the
caller asks for 12 pt), y-up, with the origin on the baseline at the left edge
of the box.  Each :class:`Box` carries its ink extent (``height`` above the
baseline, ``depth`` below it) and a flat display list of primitives that both
renderers (SVG and PNG) consume.

The layout rules follow the relevant parts of TeX's Appendix G: atom classes
and inter-atom spacing (18 mu table), script/scriptscript sizes, fraction and
radical clearances, centred limits, and stretchy delimiter selection from the
STIX size fonts with piece assembly as a fallback.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .fonts import FontManager, GlyphMetric, default_font_manager
from . import mathml as _M

# Re-exported for tests / renderers
AXIS = 0.25          # math axis height (em)
RULE = 0.04          # default rule thickness (em)
THIN = 3.0 / 18.0
MED = 4.0 / 18.0
THICK = 5.0 / 18.0

ACCENT_CHARS = set("ˆ^˜~¯‾_˙¨ˇ˘˚´`′″‴→←↔⟶⟵⟷⇀↼⃗⃐⃑⃖⏞⏟⏠⏡")


@dataclass
class GlyphItem:
    x: float
    y: float
    metric: GlyphMetric
    size: float          # font size in base-em units
    sx: float = 1.0
    sy: float = 1.0


@dataclass
class RuleItem:
    x: float
    y: float             # bottom edge
    w: float
    h: float


@dataclass
class Box:
    width: float = 0.0
    height: float = 0.0
    depth: float = 0.0
    items: list = field(default_factory=list)

    def add(self, other: "Box", dx: float = 0.0, dy: float = 0.0) -> None:
        for it in other.items:
            if isinstance(it, GlyphItem):
                self.items.append(GlyphItem(it.x + dx, it.y + dy, it.metric, it.size, it.sx, it.sy))
            else:
                self.items.append(RuleItem(it.x + dx, it.y + dy, it.w, it.h))

    def place(self, other: "Box", dx: float, dy: float) -> None:
        self.add(other, dx, dy)


@dataclass(frozen=True)
class Ctx:
    font_size: float = 1.0
    display: bool = False
    level: int = 0

    def script(self) -> "Ctx":
        return Ctx(self.font_size * (0.58 if self.level == 0 else 0.42), False, min(2, self.level + 1))

    def frac(self) -> "Ctx":
        # Display fractions keep text style (same size, same script level);
        # inline/script fractions step down to the next script size.
        if self.display:
            return Ctx(self.font_size, False, self.level)
        return Ctx(self.font_size * (0.58 if self.level == 0 else 0.42), False, min(2, self.level + 1))


# ---------------------------------------------------------------------------
# Token / text layout
# ---------------------------------------------------------------------------
def _glyph_box(m: GlyphMetric, size: float, char: str = "") -> Box:
    b = Box(width=m.advance * size, height=max(0.0, m.bbox[3] * size) if m.bbox else 0.0,
            depth=max(0.0, -m.bbox[1] * size) if m.bbox else 0.0)
    b.items.append(GlyphItem(0.0, 0.0, m, size))
    return b


def layout_text(text: str, style: str, size: float, fm: FontManager,
                variant: Optional[str] = None, split_runs: bool = False) -> Box:
    """Lay out a text token.  ``variant`` maps ASCII to math alphanumerics."""
    box = Box()
    x = 0.0
    for ch in text:
        if ch in ("\u200b", "\ufeff"):
            continue
        if ch in (" ", "\u00a0", "\u2002", "\u2003", "\u2009", "\u200a"):
            w = fm.metric(" ", "regular").advance * size
            if ch == "\u2002":
                w = 0.5 * size
            elif ch == "\u2003":
                w = 1.0 * size
            elif ch == "\u2009":
                w = 3.0 / 18.0 * size
            x += w
            continue
        mapped, st = (ch, style)
        if variant and variant not in ("normal", "regular"):
            mapped, vstyle = _M.map_math_alnum(ch, variant)
            st = vstyle if ch.isascii() and ch.isalnum() else style
        m = fm.metric(mapped, st)
        box.items.append(GlyphItem(x, 0.0, m, size))
        x += m.advance * size
        if m.bbox:
            box.height = max(box.height, m.bbox[3] * size)
            box.depth = max(box.depth, -m.bbox[1] * size)
    box.width = x
    return box


def _variant_for(node: _M.MNode, default_style: Optional[str] = None) -> tuple[str, Optional[str]]:
    """Return (base_style, mathvariant) for a token node."""
    v = node.get("mathvariant")
    if v:
        _, st = _M.map_math_alnum("A", v)
        return st, v
    if default_style is not None:
        return default_style, None
    return _M.token_style(node), None


# ---------------------------------------------------------------------------
# Stretchy delimiters / radicals / accents
# ---------------------------------------------------------------------------
def _assemble_pieces(ch: str, target_h: float, axis: float, ctx: Ctx, fm: FontManager,
                    bold: bool = False) -> Optional[Box]:
    """Assemble a delimiter from top/middle/bottom pieces, exact target height."""
    S = ctx.font_size
    pm = fm.piece_metrics(ch, bold)
    if not pm:
        return None
    top, mid, bot = pm["top"], pm["mid"], pm["bottom"]
    ht, hm, hb = top.ink_height * S, mid.ink_height * S, bot.ink_height * S
    if ht <= 0 or hb <= 0 or hm <= 0:
        return None
    if target_h <= ht + hb:
        # Two pieces already suffice; scale them to the target
        sy_t = (target_h / 2.0) / ht
        sy_b = (target_h / 2.0) / hb
        n_mid = 0
        each = 0.0
        top_h, bot_h = target_h / 2.0, target_h / 2.0
    else:
        n_mid = max(1, int(round((target_h - ht - hb) / hm)))
        mid_total = max(target_h - ht - hb, 0.0)
        each = mid_total / n_mid
        sy_t = sy_b = 1.0
        top_h, bot_h = ht, hb
        # If rounding leaves a gap, stretch the middle pieces
        if n_mid * hm < mid_total - 1e-6:
            each = mid_total / n_mid
    adv = max(top.advance, mid.advance, bot.advance) * S
    bx = Box(width=adv)
    ys: list[float] = []

    def emit(m: GlyphMetric, y_top: float, ink_h: float) -> float:
        h = m.ink_height * S
        sy = ink_h / h if h > 0 else 1.0
        ymax = m.bbox[3] * S * sy
        ymin = m.bbox[1] * S * sy
        y = y_top - ymax
        x = (adv - m.advance * S) / 2.0
        bx.items.append(GlyphItem(x, y, m, S, 1.0, sy))
        ys.extend([y + ymax, y + ymin])
        return y + ymin

    y_top = axis + target_h / 2.0
    y_bottom_of_top = emit(top, y_top, top_h)
    yy = y_bottom_of_top
    for _ in range(n_mid):
        yy = emit(mid, yy, each)
    # Bottom piece: ink top is at (axis - target_h/2 + bot_h)
    emit(bot, axis - target_h / 2.0 + bot_h, bot_h)
    bx.height = max(0.0, max(ys)) if ys else 0.0
    bx.depth = max(0.0, -min(ys)) if ys else 0.0
    return bx


def stretch_delim(ch: str, target_h: float, axis: float, ctx: Ctx, fm: FontManager,
                  bold: bool = False) -> Box:
    """Choose the smallest variant tall enough; assemble pieces or scale."""
    size = ctx.font_size
    variants = [v for v in fm.variants(ch, bold) if v.ink_height > 0]
    if not variants:
        return layout_text(ch, "bold" if bold else "regular", size, fm)
    smallest = variants[0]
    chosen = None
    if target_h <= smallest.ink_height * size * 1.02:
        chosen = smallest
    else:
        for v in variants:
            if v.ink_height * size >= target_h - 1e-9:
                chosen = v
                break
    if chosen is not None:
        # If a size variant overshoots by a lot, prefer exact piece assembly.
        if chosen is not smallest and chosen.ink_height * size > target_h * 1.08:
            assembled = _assemble_pieces(ch, target_h, axis, ctx, fm, bold)
            if assembled is not None:
                return assembled
        sy = 1.0
        if chosen is not smallest and chosen.ink_height * size > target_h * 1.02:
            sy = target_h / (chosen.ink_height * size)
        sx = 1.0
    else:
        assembled = _assemble_pieces(ch, target_h, axis, ctx, fm, bold)
        if assembled is not None:
            return assembled
        chosen = variants[-1]
        sy = target_h / max(chosen.ink_height * size, 1e-6)
        sx = 1.0
    ymin = (chosen.bbox[1] if chosen.bbox else 0.0) * size * sy
    ymax = (chosen.bbox[3] if chosen.bbox else 0.0) * size * sy
    center = (ymin + ymax) / 2.0
    y = axis - center
    b = Box(width=chosen.advance * size * sx,
            height=max(0.0, y + ymax), depth=max(0.0, -(y + ymin)))
    b.items.append(GlyphItem(0.0, y, chosen, size, sx, sy))
    return b

def layout_radical(content: Box, ctx: Ctx, fm: FontManager, index: Optional[Box] = None) -> Box:
    """Surd glyph + overbar; optional nth-root index."""
    S = ctx.font_size
    gap = 0.12 * S
    t = max(0.035 * S, 1.0 / 16.0 * S * 0.6)
    content_h = content.height
    content_d = content.depth
    # Reserve space for the index (top-left)
    idx_w = index.width + 0.08 * S if index is not None else 0.0
    target = content_h + content_d + gap + t + 0.12 * S
    # Pick a surd variant; allow scaling if needed
    variants = [v for v in fm.variants("\u221a", False) if v.ink_height > 0]
    chosen = None
    for v in variants:
        if v.ink_height * S >= target * 0.9:
            chosen = v
            break
    if chosen is None:
        chosen = variants[-1]
    sy = target / max(chosen.ink_height * S, 1e-6)
    ymin = (chosen.bbox[1] if chosen.bbox else 0.0) * S * sy
    ymax = (chosen.bbox[3] if chosen.bbox else 0.0) * S * sy
    bottom_target = -max(content_d, 0.08 * S)
    y = bottom_target - ymin
    adv = chosen.advance * S
    content_x = adv - 0.10 * S
    bar_x0 = content_x + 0.06 * S
    bar_x1 = content_x + content.width
    bar_y = content_h + gap
    b = Box()
    b.items.append(GlyphItem(idx_w * 0, 0.0, chosen, S, 1.0, sy))  # fixed below
    b.items[-1].x = 0.0
    b.items[-1].y = y
    if bar_x1 > bar_x0:
        b.items.append(RuleItem(bar_x0, bar_y, bar_x1 - bar_x0, t))
    b.add(content, content_x, 0.0)
    b.width = content_x + content.width
    b.height = max(bar_y + t, y + ymax, content_h)
    b.depth = max(content_d, -(y + ymin))
    if index is not None:
        # Index sits in the upper-left notch, before the surd body
        idx_y = max(0.0, content_h + gap + t - index.height - index.depth)
        b.items.append(GlyphItem(0.0, idx_y, fm.metric("\u221a", "regular"), 0.0)) if False else None
        # shift everything right by idx_w and put index in the freed notch
        shifted = Box(b.width + idx_w, b.height, b.depth)
        for it in b.items:
            if isinstance(it, GlyphItem):
                shifted.items.append(GlyphItem(it.x + idx_w, it.y, it.metric, it.size, it.sx, it.sy))
            else:
                shifted.items.append(RuleItem(it.x + idx_w, it.y, it.w, it.h))
        index_dx = 0.0
        index_dy = content_h + gap * 0.5 - index.depth
        shifted.add(index, index_dx, index_dy)
        shifted.width = b.width + idx_w
        shifted.height = max(b.height, index_dy + index.height)
        shifted.depth = max(b.depth, -(index_dy - index.depth))
        return shifted
    return b


def make_overline(base: Box, ctx: Ctx, below: bool = False) -> Box:
    S = ctx.font_size
    t = RULE * S
    gap = 0.09 * S
    b = Box(width=base.width, height=base.height, depth=base.depth)
    b.add(base, 0.0, 0.0)
    if not below:
        y = base.height + gap
        b.items.append(RuleItem(0.0, y, base.width, t))
        b.height = y + t
    else:
        y = -(base.depth + gap + t)
        b.items.append(RuleItem(0.0, y, base.width, t))
        b.depth = base.depth + gap + t
    return b


def make_accent(base: Box, ch: str, ctx: Ctx, fm: FontManager, below: bool = False) -> Box:
    """Place an accent/arrow/bar over (or under) a base box."""
    S = ctx.font_size
    ch = {"^": "\u02c6", "~": "\u02dc", "\u2302": "\u02c6"}.get(ch, ch)
    if ch in ("\u00af", "\u203e", "_", "\u2017"):
        return make_overline(base, ctx, below=below)
    if ch in ("\u2192", "\u2190", "\u2194", "\u27f6", "\u27f5", "\u27f7", "\u21c0", "\u21bc"):
        # stretch a horizontal arrow to the base width
        try:
            m = fm.metric(ch, "regular")
        except KeyError:
            m = fm.metric("\u2192", "regular")
            ch = "\u2192"
        width = max(base.width, 0.45 * S)
        sx = max(1.0, width / max(m.advance * S, 1e-6))
        ink_h = max(m.ink_height, 0.1) * S
        gap = 0.08 * S
        b = Box()
        b.add(base, 0.0, 0.0)
        if not below:
            y = base.height + gap - m.bbox[1] * S
            b.items.append(GlyphItem((base.width - m.advance * S * sx) / 2.0, y, m, S, sx, 1.0))
            b.height = max(base.height, y + m.bbox[3] * S)
        else:
            y = -(base.depth + gap) - m.bbox[3] * S
            b.items.append(GlyphItem((base.width - m.advance * S * sx) / 2.0, y, m, S, sx, 1.0))
            b.depth = max(base.depth, -(y + m.bbox[1] * S))
        b.width = max(base.width, m.advance * S * sx)
        return b
    # Ordinary accent glyph (hat, tilde, dot, ddot, check, breve, ring, prime ...)
    try:
        m = fm.metric(ch, "regular")
    except KeyError:
        m = fm.metric("\u02c6", "regular")
    # Prefer a wider size variant when the base is wide
    variants = [v for v in fm.variants(ch, False) if v.ink_width > 0]
    if variants and base.width > variants[0].ink_width * S * 0.9:
        for v in variants:
            if v.ink_width * S >= base.width * 0.85:
                m = v
                break
    sx = 1.0
    if base.width > m.ink_width * S * 1.05 and m.advance > 0:
        # Horizontal stretch for wide bases
        sx = min(2.5, (base.width * 0.95) / max(m.advance * S, 1e-6))
    gap = 0.06 * S
    ymin = (m.bbox[1] if m.bbox else 0.0) * S
    ymax = (m.bbox[3] if m.bbox else 0.0) * S
    b = Box(width=max(base.width, m.advance * S * sx), height=base.height, depth=base.depth)
    b.add(base, 0.0, 0.0)
    x = (b.width - m.advance * S * sx) / 2.0
    if not below:
        y = base.height + gap - ymin
        b.items.append(GlyphItem(x, y, m, S, sx, 1.0))
        b.height = max(base.height, y + ymax)
    else:
        y = -(base.depth + gap) - ymax
        b.items.append(GlyphItem(x, y, m, S, sx, 1.0))
        b.depth = max(base.depth, -(y + ymin))
    return b


# ---------------------------------------------------------------------------
# Core layout dispatch
# ---------------------------------------------------------------------------
def layout_node(node: _M.MNode, ctx: Ctx, fm: FontManager) -> Box:
    tag = node.tag
    if tag in ("math", "mrow", "mstyle", "maction", "merror", "mpadded", "menclose",
               "semantics", "mphantom", "mfenced", "mtable", "mtr", "mtd", "mfrac"):
        pass
    if tag == "math":
        disp = node.get("display") == "block" or ctx.display
        return layout_row(node.children, Ctx(ctx.font_size, disp, ctx.level), fm)
    if tag == "mrow":
        return layout_row(node.children, ctx, fm)
    if tag == "mstyle":
        disp = ctx.display
        if node.get("displaystyle") in ("true", "1"):
            disp = True
        elif node.get("displaystyle") in ("false", "0"):
            disp = False
        return layout_row(node.children, Ctx(ctx.font_size, disp, ctx.level), fm)
    if tag in ("semantics", "maction"):
        for c in node.children:
            if c.tag not in ("annotation", "annotation-xml"):
                return layout_node(c, ctx, fm)
        return Box()
    if tag in ("annotation", "annotation-xml"):
        return Box()
    if tag == "mphantom":
        b = layout_node(node.children[0], ctx, fm) if node.children else Box()
        return Box(b.width, b.height, b.depth, [])
    if tag == "mpadded":
        b = layout_row(node.children, ctx, fm)
        w = _M.parse_length_em(node.get("width"), b.width)
        h = _M.parse_length_em(node.get("height"), b.height)
        d = _M.parse_length_em(node.get("depth"), b.depth)
        return Box(max(w, 0.0), max(h, 0.0), max(d, 0.0), b.items)
    if tag == "mi":
        style, variant = _variant_for(node)
        text = node.text or ""
        b = layout_text(text, style, ctx.font_size, fm, variant)
        if style == "italic" and len(text) == 1:
            b.width += 0.02 * ctx.font_size
        return b
    if tag == "mn":
        style, variant = _variant_for(node, "regular")
        return layout_text(node.text or "", style, ctx.font_size, fm, variant)
    if tag == "mtext":
        style, variant = _variant_for(node, "regular")
        b = layout_text(node.text or "", style, ctx.font_size, fm, variant)
        # A little padding so words do not collide with neighbours
        if b.width > 0:
            b.width += 0.05 * ctx.font_size
        return b
    if tag == "ms":
        return layout_text('"' + (node.text or "") + '"', "regular", ctx.font_size, fm)
    if tag == "mo":
        text = (node.text or "").strip()
        style, variant = _variant_for(node, "regular")
        if not text:
            # invisible operator such as U+2061; give a tiny width
            return Box(width=0.0)
        large = (len(text) == 1 and text in _M.LARGE_OPS) or node.get("largeop") == "true"
        size = ctx.font_size * ((1.4 if ctx.display else 1.1) if large else 1.0)
        b = layout_text(text, style, size, fm, variant)
        if large:
            # Centre a large operator on the math axis
            axis = AXIS * size
            ymin = min((gm.bbox[1] * size for gm in []), default=None)
        return b
    if tag == "mspace":
        w = _M.parse_length_em(node.get("width"), 0.0)
        h = _M.parse_length_em(node.get("height"), 0.0)
        d = _M.parse_length_em(node.get("depth"), 0.0)
        return Box(w, h, d, [])
    if tag == "mfrac":
        return layout_frac(node, ctx, fm)
    if tag in ("msqrt", "mroot"):
        content = layout_row(node.children, ctx, fm) if tag == "msqrt" else Box()
        if tag == "mroot":
            kids = [c for c in node.children if c.tag not in ("annotation", "annotation-xml")]
            if len(kids) >= 2:
                base = layout_node(kids[0], ctx, fm)
                index = layout_node(kids[1], ctx.script(), fm)
                return layout_radical(base, ctx, fm, index=index)
            content = layout_node(kids[0], ctx, fm) if kids else Box()
        return layout_radical(content, ctx, fm)
    if tag in ("msup", "msub", "msubsup"):
        kids = [c for c in node.children if c.tag not in ("annotation", "annotation-xml")]
        base = layout_node(kids[0], ctx, fm) if kids else Box()
        sup = layout_node(kids[1], ctx.script(), fm) if tag in ("msup", "msubsup") and len(kids) > 1 else None
        sub = layout_node(kids[-1] if tag == "msub" else (kids[2] if len(kids) > 2 else None),
                          ctx.script(), fm) if tag in ("msub", "msubsup") else None
        if tag == "msub" and len(kids) > 1:
            sub = layout_node(kids[1], ctx.script(), fm)
        return layout_scripts(base, sup, sub, ctx, fm)
    if tag in ("munder", "mover", "munderover"):
        kids = [c for c in node.children if c.tag not in ("annotation", "annotation-xml")]
        base = layout_node(kids[0], ctx, fm) if kids else Box()
        under = over = None
        if tag == "munder" and len(kids) > 1:
            under = layout_node(kids[1], ctx.script(), fm)
        elif tag == "mover" and len(kids) > 1:
            over = layout_node(kids[1], ctx.script(), fm)
        elif tag == "munderover":
            under = layout_node(kids[1], ctx.script(), fm) if len(kids) > 1 else None
            over = layout_node(kids[2], ctx.script(), fm) if len(kids) > 2 else None
        # Accent detection: explicit accent attr or single accent char over a
        # non-largeop base (or under).
        base_is_op = kids and (kids[0].tag == "mo" and ((kids[0].text or "").strip() in _M.LARGE_OPS
                              or kids[0].get("largeop") == "true"))
        accent_attr = (node.get("accent") == "true") or (node.get("accentunder") == "true")
        over_ch = (kids[1].text or "").strip() if tag == "mover" and len(kids) > 1 else ""
        under_ch = (kids[1].text or "").strip() if tag == "munder" and len(kids) > 1 else ""
        def is_accent_char(s: str) -> bool:
            return len(s) == 1 and (s in ACCENT_CHARS or s in ("\u02c6", "\u02dc", "\u00af", "\u203e"))
        if tag == "mover" and over is not None and (accent_attr or (is_accent_char(over_ch) and not base_is_op)):
            b = make_accent(base, over_ch, ctx, fm, below=False)
            if under is not None:
                return layout_limits(base, under, over, ctx, fm)
            return b
        if tag == "munder" and under is not None and (accent_attr or (is_accent_char(under_ch) and not base_is_op)):
            return make_accent(base, under_ch, ctx, fm, below=True)
        return layout_limits(base, under, over, ctx, fm)
    if tag == "mmultiscripts":
        return layout_multiscripts(node, ctx, fm)
    if tag == "mfenced":
        return layout_mfenced(node, ctx, fm)
    if tag == "mtable":
        return layout_table(node, ctx, fm)
    if tag == "mtr":
        return layout_row([c for c in node.children if c.tag == "mtd"], ctx, fm)
    if tag == "mtd":
        return layout_row(node.children, ctx, fm)
    if tag == "menclose":
        return layout_menclose(node, ctx, fm)
    # Unknown element: lay out children, never drop content
    if node.children:
        return layout_row(node.children, ctx, fm)
    if node.text:
        return layout_text(node.text, "regular", ctx.font_size, fm)
    return Box()


def layout_row(nodes: list[_M.MNode], ctx: Ctx, fm: FontManager) -> Box:
    """Lay out a horizontal row with TeX inter-atom spacing and fences."""
    if not nodes:
        return Box()
    S = ctx.font_size
    # Flatten transparent wrappers that do not change spacing (mrow/mstyle can
    # stay as atoms; keeping them is fine and preserves grouping).
    classes = [_M.classify(n) for n in nodes]
    for i, c in enumerate(classes):
        if c == "bin":
            prev = classes[i - 1] if i > 0 else None
            nxt = classes[i + 1] if i + 1 < len(classes) else None
            if prev in (None, "bin", "op", "rel", "open", "punct") or nxt in (None, "rel", "close", "punct"):
                classes[i] = "ord"
    box = Box()
    x = 0.0
    prev_cls: Optional[str] = None
    i = 0
    n = len(nodes)
    while i < n:
        node = nodes[i]
        cls = classes[i]
        # Fence pair: stretch delimiters to the enclosed row
        if node.tag == "mo" and node.get("stretchy") != "false":
            t = (node.text or "").strip()
            if t in _M.FENCE_PAIRS and t not in (")", "]", "}"):
                close_ch = _M.FENCE_PAIRS[t]
                depth = 0
                j = -1
                for k in range(i + 1, n):
                    nk = nodes[k]
                    if nk.tag == "mo" and nk.get("stretchy") != "false":
                        tk = (nk.text or "").strip()
                        if tk in _M.FENCE_PAIRS and tk not in (")", "]", "}"):
                            depth += 1
                        elif tk in _M.FENCE_PAIRS.values() or tk in (")", "]", "}"):
                            if depth == 0:
                                if tk == close_ch or close_ch == "\u2980":
                                    j = k
                                    break
                                # mismatched: still close at the first close
                                j = k
                                break
                            depth -= 1
                if j > i:
                    interior = layout_row(nodes[i + 1:j], ctx, fm)
                    target = interior.height + interior.depth + 0.14 * S
                    axis = AXIS * S
                    # Centre the delimiter assembly on the content's vertical centre
                    c_axis = (interior.height - interior.depth) / 2.0
                    ob = stretch_delim(t, target, c_axis, ctx, fm)
                    cb = stretch_delim((nodes[j].text or "").strip(), target, c_axis, ctx, fm)
                    sp = _M.tex_space_em(prev_cls, "open") if prev_cls else 0.0
                    x += sp
                    box.add(ob, x, 0.0)
                    x += ob.width
                    box.add(interior, x, 0.0)
                    x += interior.width
                    box.add(cb, x, 0.0)
                    x += cb.width
                    box.height = max(box.height, ob.height, cb.height, interior.height)
                    box.depth = max(box.depth, ob.depth, cb.depth, interior.depth)
                    prev_cls = "close"
                    i = j + 1
                    continue
        child = layout_node(node, ctx, fm)
        sp = _M.tex_space_em(prev_cls, cls) if prev_cls is not None else 0.0
        x += sp
        box.add(child, x, 0.0)
        x += child.width
        box.height = max(box.height, child.height)
        box.depth = max(box.depth, child.depth)
        prev_cls = cls
        i += 1
    box.width = x
    return box


def layout_scripts(base: Box, sup: Optional[Box], sub: Optional[Box], ctx: Ctx, fm: FontManager) -> Box:
    S = ctx.font_size
    gap = 0.03 * S
    x_script = base.width + 0.02 * S
    sup_shift = 0.0
    sub_shift = 0.0
    if sup is not None:
        sup_shift = max(0.45 * S, base.height - 0.25 * S)
        # Ensure a little air above a tall base
        sup_shift = max(sup_shift, base.height + 0.04 * S - sup.depth) if False else sup_shift
        if sup_shift + sup.depth < base.height * 0.2:
            sup_shift = base.height * 0.2
        # If the superscript has a descender, make sure it clears the base top
        if sup_shift - sup.depth < base.height + 0.02 * S and base.height > 0.5 * S:
            sup_shift = base.height + 0.02 * S + sup.depth
    if sub is not None:
        sub_shift = max(0.25 * S, base.depth + 0.2 * S)
        if sub_shift - sub.height > -(base.depth) - 0.0 and base.depth > 0.5 * S:
            sub_shift = base.depth + 0.05 * S + sub.height
    # Avoid sup/sub collision
    if sup is not None and sub is not None:
        sup_bottom = sup_shift - sup.depth
        sub_top = -sub_shift + sub.height
        if sup_bottom < sub_top + gap:
            delta = (sub_top + gap) - sup_bottom
            sup_shift += delta
    w_scripts = max(sup.width if sup else 0.0, sub.width if sub else 0.0)
    b = Box(width=x_script + w_scripts,
            height=max(base.height, (sup_shift + sup.height) if sup else 0.0),
            depth=max(base.depth, (sub_shift + sub.depth) if sub else 0.0))
    b.add(base, 0.0, 0.0)
    if sup is not None:
        b.add(sup, x_script, sup_shift)
    if sub is not None:
        b.add(sub, x_script, -sub_shift)
    return b


def layout_limits(base: Box, under: Optional[Box], over: Optional[Box], ctx: Ctx, fm: FontManager) -> Box:
    S = ctx.font_size
    gap = 0.08 * S
    width = max(base.width, under.width if under else 0.0, over.width if over else 0.0)
    over_baseline = 0.0
    under_baseline = 0.0
    height = base.height
    depth = base.depth
    if over is not None:
        over_baseline = base.height + gap + over.depth
        height = max(height, over_baseline + over.height)
    if under is not None:
        under_baseline = -(base.depth + gap + under.height)
        depth = max(depth, -(under_baseline - under.depth))
    b = Box(width=width, height=height, depth=depth)
    b.add(base, (width - base.width) / 2.0, 0.0)
    if over is not None:
        b.add(over, (width - over.width) / 2.0, over_baseline)
    if under is not None:
        b.add(under, (width - under.width) / 2.0, under_baseline)
    return b


def layout_frac(node: _M.MNode, ctx: Ctx, fm: FontManager) -> Box:
    S = ctx.font_size
    kids = [c for c in node.children if c.tag not in ("annotation", "annotation-xml")]
    num_node = kids[0] if kids else _M.MNode("mrow")
    den_node = kids[1] if len(kids) > 1 else _M.MNode("mrow")
    fctx = ctx.frac()
    num = layout_node(num_node, fctx, fm)
    den = layout_node(den_node, fctx, fm)
    t = RULE * S
    lt = node.get("linethickness")
    if lt is not None:
        if lt.strip() in ("0", "0pt", "0em", "0px"):
            t = 0.0
        else:
            v = _M.parse_length_em(lt, 0.0)
            if v > 0:
                t = max(t, v * S)
    gap = 0.11 * S
    axis = AXIS * S
    side = 0.08 * S
    bar_bottom = axis - t / 2.0
    bar_top = axis + t / 2.0
    num_baseline = bar_top + gap + num.depth
    den_baseline = bar_bottom - gap - den.height
    inner_w = max(num.width, den.width)
    width = inner_w + 2 * side
    height = max(num_baseline + num.height, bar_top)
    depth = max(-(den_baseline - den.depth), -bar_bottom if t > 0 else 0.0)
    b = Box(width=width, height=height, depth=depth)
    b.add(num, side + (inner_w - num.width) / 2.0, num_baseline)
    b.add(den, side + (inner_w - den.width) / 2.0, den_baseline)
    if t > 0:
        b.items.append(RuleItem(0.0, axis - t / 2.0, width, t))
    return b


def layout_multiscripts(node: _M.MNode, ctx: Ctx, fm: FontManager) -> Box:
    kids = [c for c in node.children if c.tag not in ("annotation", "annotation-xml")]
    if not kids:
        return Box()
    base = layout_node(kids[0], ctx, fm)
    rest = kids[1:]
    prescripts: list = []
    postscripts: list = []
    target = postscripts
    i = 0
    while i < len(rest):
        if rest[i].tag == "mprescripts":
            target = prescripts
            i += 1
            continue
        nxt = rest[i + 1] if i + 1 < len(rest) and rest[i + 1].tag not in ("mprescripts",) else None
        if rest[i].tag == "none":
            sub = None
        else:
            sub = layout_node(rest[i], ctx.script(), fm)
        if nxt is not None and nxt.tag == "none":
            sup = None
        elif nxt is not None:
            sup = layout_node(nxt, ctx.script(), fm)
        else:
            sup = None
        target.append((sub, sup))
        i += 2 if nxt is not None else 1
    # Pre-scripts on the left (render as a compact stack)
    pre_w = 0.0
    if prescripts:
        pre_w = max(max((s.width if s else 0.0) for s, _ in prescripts),
                    max((s.width if s else 0.0) for _, s in prescripts))
        pre_w += 0.03 * ctx.font_size
    b = Box()
    b.add(base, pre_w, 0.0)
    b.height, b.depth = base.height, base.depth
    b.width = pre_w + base.width
    if prescripts:
        sub, sup = prescripts[0]
        x = 0.0
        if sup:
            b.add(sup, x, max(0.45 * ctx.font_size, base.height - 0.25 * ctx.font_size))
            b.height = max(b.height, max(0.45 * ctx.font_size, base.height - 0.25 * ctx.font_size) + sup.height)
        if sub:
            sh = max(0.25 * ctx.font_size, base.depth + 0.2 * ctx.font_size)
            b.add(sub, x, -sh)
            b.depth = max(b.depth, sh + sub.depth)
    # Post-scripts: render each pair stacked
    x = pre_w + base.width
    for sub, sup in postscripts:
        pair = layout_scripts(Box(), sup, sub, ctx, fm)
        b.add(pair, x + 0.02 * ctx.font_size, 0.0)
        x += 0.02 * ctx.font_size + pair.width
        b.height = max(b.height, pair.height)
        b.depth = max(b.depth, pair.depth)
    b.width = x
    return b


def layout_mfenced(node: _M.MNode, ctx: Ctx, fm: FontManager) -> Box:
    S = ctx.font_size
    op = node.get("open", "(")
    cl = node.get("close", ")")
    sep = node.get("separators", ",")
    kids = [c for c in node.children if c.tag not in ("annotation", "annotation-xml")]
    if sep is None:
        sep = ","
    seps = list(sep)
    # Build interior row with separators between children
    interior_nodes: list[_M.MNode] = []
    for idx, k in enumerate(kids):
        if idx > 0 and seps:
            interior_nodes.append(_M.MNode("mo", text=seps[min(idx - 1, len(seps) - 1)]))
        interior_nodes.append(k)
    interior = layout_row(interior_nodes, ctx, fm)
    target = interior.height + interior.depth + 0.14 * S
    c_axis = (interior.height - interior.depth) / 2.0
    ob = stretch_delim(op, target, c_axis, ctx, fm) if op not in ("", None) else Box()
    cb = stretch_delim(cl, target, c_axis, ctx, fm) if cl not in ("", None) else Box()
    b = Box(width=ob.width + interior.width + cb.width,
            height=max(interior.height, ob.height, cb.height),
            depth=max(interior.depth, ob.depth, cb.depth))
    b.add(ob, 0.0, 0.0)
    b.add(interior, ob.width, 0.0)
    b.add(cb, ob.width + interior.width, 0.0)
    return b


def layout_table(node: _M.MNode, ctx: Ctx, fm: FontManager) -> Box:
    S = ctx.font_size
    rows_nodes = [c for c in node.children if c.tag in ("mtr", "mlabeledtr")]
    if not rows_nodes:
        # children may be mtd directly (one row)
        mtds = [c for c in node.children if c.tag == "mtd"]
        if mtds:
            rows_nodes = [_M.MNode("mtr", children=mtds)]
    rows: list[list[_M.MNode]] = []
    for r in rows_nodes:
        cells = [c for c in r.children if c.tag == "mtd"]
        rows.append(cells)
    if not rows:
        return Box()
    ncols = max(len(r) for r in rows)
    col_aligns = (node.get("columnalign") or "center").split()
    while len(col_aligns) < ncols:
        col_aligns += col_aligns or ["center"]
    row_gap = _M.parse_length_em((node.get("rowspacing") or "0.35em").split()[0], 0.35 * S)
    col_gap = _M.parse_length_em((node.get("columnspacing") or "0.8em").split()[0], 0.8 * S)
    # Layout cells
    cell_boxes: list[list[Optional[Box]]] = []
    col_w = [0.0] * ncols
    row_h = [0.0] * len(rows)
    row_d = [0.0] * len(rows)
    for ri, row in enumerate(rows):
        rb: list[Optional[Box]] = []
        for ci in range(ncols):
            if ci < len(row):
                cb = layout_node(row[ci], ctx, fm)
                rb.append(cb)
                col_w[ci] = max(col_w[ci], cb.width)
                row_h[ri] = max(row_h[ri], cb.height)
                row_d[ri] = max(row_d[ri], cb.depth)
            else:
                rb.append(None)
        cell_boxes.append(rb)
    total_w = sum(col_w) + col_gap * max(0, ncols - 1)
    total_h = sum(row_h) + row_gap * max(0, len(rows) - 1)
    # Vertical centring on the math axis
    axis = AXIS * S
    top_y = axis + total_h / 2.0
    b = Box(width=total_w, height=top_y, depth=max(0.0, total_h - top_y))
    y_top = top_y
    for ri, rb in enumerate(cell_boxes):
        row_baseline = y_top - row_h[ri]
        x = 0.0
        for ci in range(ncols):
            cb = rb[ci]
            if cb is not None:
                align = col_aligns[ci]
                if align == "left":
                    dx = 0.0
                elif align == "right":
                    dx = col_w[ci] - cb.width
                else:
                    dx = (col_w[ci] - cb.width) / 2.0
                b.add(cb, x + dx, row_baseline)
            x += col_w[ci] + col_gap
        y_top -= row_h[ri] + row_gap
    return b


def layout_menclose(node: _M.MNode, ctx: Ctx, fm: FontManager) -> Box:
    S = ctx.font_size
    notation = (node.get("notation") or "box").split()
    content = layout_row([c for c in node.children if c.tag not in ("annotation", "annotation-xml")], ctx, fm)
    pad = 0.1 * S
    t = RULE * S
    box_needed = any(n in ("box", "roundedbox", "circle") for n in notation)
    left = "left" in notation or box_needed
    right = "right" in notation or box_needed
    top = "top" in notation or box_needed
    bottom = "bottom" in notation or box_needed
    dx = pad if left else 0.0
    d_top = pad if top else 0.0
    d_bot = pad if bottom else 0.0
    width = content.width + dx + (pad if right else 0.0)
    height = content.height + d_top
    depth = content.depth + d_bot
    b = Box(width=width, height=height, depth=depth)
    b.add(content, dx, 0.0)
    x0, x1 = 0.0, width
    y0, y1 = -depth, height
    if left:
        b.items.append(RuleItem(x0, y0, t, y1 - y0))
    if right:
        b.items.append(RuleItem(x1 - t, y0, t, y1 - y0))
    if top:
        b.items.append(RuleItem(x0, y1 - t, x1 - x0, t))
    if bottom:
        b.items.append(RuleItem(x0, y0, x1 - x0, t))
    # Strikes (diagonals drawn as a chain of small rules approximated by a
    # thick line using a helper below; renderers support only axis-aligned rules,
    # so we approximate with a polyline of steps).
    if "updiagonalstrike" in notation or "downdiagonalstrike" in notation:
        # Build a diagonal as a sequence of small horizontal rules (cheap and
        # renderer-independent).  48 steps look smooth at 600 dpi.
        steps = 48
        thick = t
        if "updiagonalstrike" in notation:
            for k in range(steps):
                u0 = k / steps
                u1 = (k + 1) / steps
                xa = x0 + u0 * (x1 - x0)
                ya = y0 + u0 * (y1 - y0)
                xb = x0 + u1 * (x1 - x0)
                yb = y0 + u1 * (y1 - y0)
                xm = (xa + xb) / 2.0
                ym = (ya + yb) / 2.0
                b.items.append(RuleItem(xm - abs(xb - xa) / 2.0 - thick, ym - thick / 2.0,
                                        abs(xb - xa) + 2 * thick, thick))
        if "downdiagonalstrike" in notation:
            for k in range(steps):
                u0 = k / steps
                u1 = (k + 1) / steps
                xa = x0 + u0 * (x1 - x0)
                ya = y1 + u0 * (y0 - y1)
                xb = x0 + u1 * (x1 - x0)
                yb = y1 + u1 * (y0 - y1)
                xm = (xa + xb) / 2.0
                ym = (ya + yb) / 2.0
                b.items.append(RuleItem(xm - abs(xb - xa) / 2.0 - thick, ym - thick / 2.0,
                                        abs(xb - xa) + 2 * thick, thick))
    if "verticalstrike" in notation:
        b.items.append(RuleItem(width / 2.0 - t / 2.0, y0, t, y1 - y0))
    if "horizontalstrike" in notation:
        b.items.append(RuleItem(x0, (y0 + y1) / 2.0 - t / 2.0, x1 - x0, t))
    return b
