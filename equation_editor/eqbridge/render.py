"""Fallback equation images for Office packages and clipboard payloads.

LaTeX is converted to OMML with the same converter the document writers use,
laid out by :mod:`equation_editor.eqrender` and rasterised with the built-in
pure-Python renderer, so PNG/SVG fallbacks are identical on every platform
and need neither matplotlib nor an external SVG renderer.  If the conversion
or layout fails (for example on an exotic construct), matplotlib's mathtext
is tried next and a small deterministic placeholder image is the last resort.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

EMU_PER_PT = 12700
EMU_PER_INCH = 914400

# 1x1 transparent PNG (fallback of last resort)
_TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


@dataclass
class RenderedImage:
    data: bytes
    width_emu: int
    height_emu: int
    width_px: int = 0
    height_px: int = 0
    dpi: int = 0


def _matplotlib():
    try:
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.backends.backend_svg import FigureCanvasSVG
        return matplotlib, Figure, FigureCanvasAgg, FigureCanvasSVG
    except Exception:  # noqa: BLE001
        return None


def _eqrender(latex: str, *, fontsize: float, dpi: int, color: str, want_png: bool) -> RenderedImage:
    """Render through the equation layout engine (works without optional deps)."""
    from ..eqrender import render_mathml
    from ..eqrender.omml import omml_to_mathml_node
    from .latex_simple import latex_to_omml
    omml = latex_to_omml(latex, display=True)
    node = omml_to_mathml_node(omml, display=True)
    rendered = render_mathml(node, font_size_pt=fontsize, dpi=dpi, make_png=want_png,
                             color=color)
    if want_png:
        if not rendered.png:
            raise RuntimeError("layout engine returned no PNG data")
        return RenderedImage(data=rendered.png, width_emu=rendered.width_emu,
                             height_emu=rendered.height_emu,
                             width_px=rendered.png_width_px,
                             height_px=rendered.png_height_px, dpi=dpi)
    return RenderedImage(data=rendered.svg, width_emu=rendered.width_emu,
                         height_emu=rendered.height_emu, dpi=dpi)


def render_png(latex: str, *, fontsize: float = 12.0, dpi: int = 220,
               color: str = "black") -> RenderedImage:
    try:
        return _eqrender(latex, fontsize=fontsize, dpi=dpi, color=color, want_png=True)
    except Exception:  # noqa: BLE001 - mathtext/placeholder are the safety net
        pass
    mpl = _matplotlib()
    if mpl is not None:
        matplotlib, Figure, FigureCanvasAgg, _ = mpl
        try:
            with matplotlib.rc_context({"mathtext.fontset": "cm"}):
                fig = Figure(figsize=(0.01, 0.01), dpi=dpi)
                FigureCanvasAgg(fig)
                fig.text(0, 0, f"${latex}$", fontsize=fontsize, color=color)
                buf = io.BytesIO()
                fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight",
                            pad_inches=0.02, transparent=True)
            data = buf.getvalue()
            from ..eqrender.raster import decode_png
            w, h, _channels, _pixels = decode_png(data)
            return RenderedImage(data=data, width_emu=int(w / dpi * EMU_PER_INCH),
                                 height_emu=int(h / dpi * EMU_PER_INCH),
                                 width_px=w, height_px=h, dpi=dpi)
        except Exception:  # noqa: BLE001 - mathtext cannot render every construct
            pass
    return _placeholder_png(fontsize)


def render_svg(latex: str, *, fontsize: float = 12.0,
               color: str = "black") -> RenderedImage:
    try:
        return _eqrender(latex, fontsize=fontsize, dpi=96, color=color, want_png=False)
    except Exception:  # noqa: BLE001
        pass
    mpl = _matplotlib()
    if mpl is not None:
        matplotlib, Figure, _, FigureCanvasSVG = mpl
        try:
            with matplotlib.rc_context({"mathtext.fontset": "cm", "svg.fonttype": "path"}):
                fig = Figure(figsize=(0.01, 0.01))
                FigureCanvasSVG(fig)
                fig.text(0, 0, f"${latex}$", fontsize=fontsize, color=color)
                buf = io.BytesIO()
                fig.savefig(buf, format="svg", bbox_inches="tight", pad_inches=0.02,
                            transparent=True)
            data = buf.getvalue()
            m = re.search(rb'width="([0-9.]+)pt"', data)
            m2 = re.search(rb'height="([0-9.]+)pt"', data)
            w_pt = float(m.group(1)) if m else 0.0
            h_pt = float(m2.group(1)) if m2 else 0.0
            return RenderedImage(data=data, width_emu=int(w_pt * EMU_PER_PT),
                                 height_emu=int(h_pt * EMU_PER_PT))
        except Exception:  # noqa: BLE001
            pass
    return _placeholder_svg(latex, fontsize)


def _placeholder_svg(latex: str, fontsize: float) -> RenderedImage:
    """Valid, accessible placeholder used only when all renderers fail."""
    from xml.sax.saxutils import escape
    w = max(40.0, fontsize * 6.0)
    h = max(20.0, fontsize * 2.0)
    label = escape((latex or "equation").strip()[:120])
    data = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{w:g}pt' height='{h:g}pt' "
        f"viewBox='0 0 {w:g} {h:g}' role='img' aria-labelledby='eqtitle eqdesc' xml:lang='en'>"
        "<title id='eqtitle'>Equation preview unavailable</title>"
        f"<desc id='eqdesc'>{label}</desc>"
        f"<rect x='0.5' y='0.5' width='{w - 1:g}' height='{h - 1:g}' fill='none' stroke='#3c3c3c'/>"
        f"<path d='M4 {h / 2:g} H{w - 4:g}' stroke='#3c3c3c'/>"
        "</svg>"
    ).encode("utf-8")
    return RenderedImage(data=data, width_emu=int(w * EMU_PER_PT),
                         height_emu=int(h * EMU_PER_PT), width_px=int(w), height_px=int(h),
                         dpi=96)


def _placeholder_png(fontsize: float) -> RenderedImage:
    """Draw a simple outlined box with a rule, using the built-in encoder."""
    try:
        from ..eqrender.raster import encode_png
        w = max(40, int(fontsize * 6))
        h = max(20, int(fontsize * 2))
        buf = bytearray(w * h * 4)
        ink = bytes((60, 60, 60, 255))

        def px(x: int, y: int) -> None:
            if 0 <= x < w and 0 <= y < h:
                idx = (y * w + x) * 4
                buf[idx:idx + 4] = ink

        for x in range(1, w - 1):
            px(x, 1)
            px(x, h - 2)
        for y in range(1, h - 1):
            px(1, y)
            px(w - 2, y)
        for x in range(4, w - 4):
            px(x, h // 2)
        data = encode_png(w, h, bytes(buf), dpi=96)
        return RenderedImage(data=data, width_emu=int(w * 9525), height_emu=int(h * 9525),
                             width_px=w, height_px=h, dpi=96)
    except Exception:  # noqa: BLE001
        return RenderedImage(data=_TINY_PNG, width_emu=9525, height_emu=9525,
                             width_px=1, height_px=1, dpi=96)
