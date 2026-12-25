"""Paint a laid-out equation box into an alpha canvas or a PNG."""
from __future__ import annotations

from typing import Any, Optional, Sequence, Tuple

from . import raster
from .pngcodec import encode_rgba_png
from .schema import RenderMetrics


def _layout_module():
    from ._eqrender import load
    return load("layout")


def _glyph_paths(fm: Any, metric: Any) -> Tuple[Any, int]:
    return fm.glyph_path(metric)


def render_box_alpha(box: Any, metrics: RenderMetrics, *, fm: Any = None,
                     supersample: int = 4, curve_tolerance: float = 0.12,
                     padding_em: Optional[float] = None) -> bytearray:
    """Rasterise a layout ``Box`` into an 8-bit coverage canvas.

    The layout uses em units with y growing up and the baseline at zero; the
    canvas uses pixels with y growing down and the top-left corner at (0, 0).
    """
    if fm is None:
        from ._eqrender import load
        fm = load("fonts").default_font_manager()
    layout_mod = _layout_module()
    GlyphItem = layout_mod.GlyphItem
    RuleItem = layout_mod.RuleItem

    pad = float(metrics.padding_em if padding_em is None else padding_em)
    px_w = int(metrics.px_width)
    px_h = int(metrics.px_height)
    total_w_em = max(float(box.width) + 2.0 * pad, 1e-9)
    total_h_em = max(float(box.height) + float(box.depth) + 2.0 * pad, 1e-9)
    scale_x = px_w / total_w_em
    scale_y = px_h / total_h_em
    top_y_em = float(box.height) + pad

    alpha = bytearray(px_w * px_h)
    for item in box.items:
        if isinstance(item, GlyphItem):
            d, upem = _glyph_paths(fm, item.metric)
            if not d or upem <= 0:
                continue
            commands = raster.parse_path_commands(d)
            if not commands:
                continue
            a = item.size * item.sx / upem * scale_x
            dscale = -item.size * item.sy / upem * scale_y
            e = (item.x + pad) * scale_x
            f = (top_y_em - item.y) * scale_y
            matrix = (a, 0.0, 0.0, dscale, e, f)
            contours = raster.flatten_commands(commands, matrix, tol=curve_tolerance)
            if not contours:
                continue
            min_x = min(p[0] for c in contours for p in c)
            max_x = max(p[0] for c in contours for p in c)
            min_y = min(p[1] for c in contours for p in c)
            max_y = max(p[1] for c in contours for p in c)
            x0 = max(0, int(min_x) - 1)
            y0 = max(0, int(min_y) - 1)
            x1 = min(px_w, int(max_x) + 2)
            y1 = min(px_h, int(max_y) + 2)
            lw = x1 - x0
            lh = y1 - y0
            if lw <= 0 or lh <= 0:
                continue
            cov = raster.rasterize_contours(contours, x0, y0, lw, lh,
                                            supersample=supersample)
            raster.composite_coverage(alpha, px_w, px_h, x0, y0, lw, lh, cov)
        elif isinstance(item, RuleItem):
            x_left = (item.x + pad) * scale_x
            x_right = (item.x + item.w + pad) * scale_x
            y_top = (top_y_em - (item.y + item.h)) * scale_y
            y_bottom = (top_y_em - item.y) * scale_y
            raster.fill_rect_alpha(alpha, px_w, px_h, x_left, y_top, x_right, y_bottom)
        else:
            raise TypeError(f"unsupported layout item: {type(item).__name__}")
    return alpha


def render_box_rgba(box: Any, metrics: RenderMetrics, *, fm: Any = None,
                    background: Optional[str] = None,
                    supersample: int = 4, curve_tolerance: float = 0.12) -> bytes:
    """Paint a layout box to straight-alpha RGBA bytes."""
    fg = raster.parse_color(metrics.color)
    bg = raster.parse_color(background) if background else None
    alpha = render_box_alpha(box, metrics, fm=fm, supersample=supersample,
                             curve_tolerance=curve_tolerance)
    return raster.alpha_to_rgba(alpha, metrics.px_width, metrics.px_height,
                                foreground=fg, background=bg)


def render_box_png(box: Any, metrics: RenderMetrics, *, fm: Any = None,
                   background: Optional[str] = None,
                   supersample: int = 4, curve_tolerance: float = 0.12,
                   text: Sequence[Tuple[str, str]] = (),
                   itxt: Sequence[Tuple[str, str]] = ()) -> bytes:
    """Paint a layout box and encode it as a PNG with the given text chunks."""
    rgba = render_box_rgba(box, metrics, fm=fm, background=background,
                           supersample=supersample, curve_tolerance=curve_tolerance)
    return encode_rgba_png(metrics.px_width, metrics.px_height, rgba,
                           text=text, itxt=itxt)
