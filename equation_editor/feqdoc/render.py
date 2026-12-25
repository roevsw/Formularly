"""Picture rendering adapter: lossless payload into SVG + high-DPI PNG.

When Formularly's layout renderer (``equation_editor.eqrender``) is importable
it draws the equation as vector outlines with exact metrics.  Without it a
small vector fallback draws the TeX source in text so the document still shows
something readable; both paths embed the equation JSON in the pictures.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from . import pngmeta, svgpayload
from .contract import XML, clark
from .payload import EquationPayload, canonical_json
from . import ommlast

EMU_PER_PT = 12700
EMU_PER_INCH = 914400
DEFAULT_DPI = 600
MAX_FALLBACK_PX = 2400


@dataclass
class RenderedPicture:
    svg: bytes
    png: bytes
    width_pt: float
    height_pt: float
    ascent_pt: float
    descent_pt: float
    dpi: int = DEFAULT_DPI
    width_px: int = 0
    height_px: int = 0
    renderer: str = "fallback"

    def metrics(self) -> Dict[str, Any]:
        return {
            "width_pt": round(self.width_pt, 4),
            "height_pt": round(self.height_pt, 4),
            "ascent_pt": round(self.ascent_pt, 4),
            "descent_pt": round(self.descent_pt, 4),
            "dpi": int(self.dpi),
            "width_px": int(self.width_px),
            "height_px": int(self.height_px),
        }

    def extent_emu(self) -> tuple:
        cx = max(1, int(round(self.width_pt * EMU_PER_PT)))
        cy = max(1, int(round(self.height_pt * EMU_PER_PT)))
        return cx, cy


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _fallback_render(payload: EquationPayload, *, font_size_pt: float = 12.0,
                     color: str = "#000000", dpi: int = DEFAULT_DPI) -> RenderedPicture:
    source = payload.latex or ommlast.ast_to_latex(payload.ast) or ""
    visible = re.sub(r"\\[A-Za-z]+", lambda m: "x" * max(1, len(m.group(0)) // 3), source)
    visible = re.sub(r"[{}]", "", visible)
    n = max(1, len(visible))
    width_em = max(0.6, 0.5 * n + 0.2)
    height_em = 1.55
    depth_em = 0.45
    width_pt = width_em * font_size_pt
    height_pt = height_em * font_size_pt
    descent_pt = depth_em * font_size_pt
    ascent_pt = height_pt - descent_pt
    width_px = max(2, min(MAX_FALLBACK_PX, int(round(width_pt / 72.0 * dpi))))
    height_px = max(2, min(MAX_FALLBACK_PX, int(round(height_pt / 72.0 * dpi))))
    baseline_y = ascent_pt
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_pt:.4f}pt" '
        f'height="{height_pt:.4f}pt" viewBox="0 0 {width_pt:.4f} {height_pt:.4f}" '
        'preserveAspectRatio="xMinYMin meet">\n'
        f'  <metadata>{{"generator": "feqdoc-fallback", "width_pt": {width_pt:.4f}, '
        f'"height_pt": {height_pt:.4f}, "baseline_pt": {ascent_pt:.4f}, '
        f'"depth_pt": {descent_pt:.4f}, "font_size_pt": {font_size_pt}}}</metadata>\n'
        f'  <text x="0.5" y="{baseline_y:.4f}" font-family="STIXGeneral, \'Times New Roman\', serif" '
        f'font-size="{font_size_pt:.2f}" fill="{_esc(color)}" '
        f'xml:space="preserve">{_esc(source)}</text>\n'
        '</svg>\n'
    ).encode("utf-8")
    png = pngmeta.placeholder_png(width_px, height_px,
                                  ascent_ratio=ascent_pt / height_pt if height_pt else 0.78)
    return RenderedPicture(svg=svg, png=png, width_pt=width_pt, height_pt=height_pt,
                           ascent_pt=ascent_pt, descent_pt=descent_pt, dpi=dpi,
                           width_px=width_px, height_px=height_px, renderer="fallback")


def _omml_for(payload: EquationPayload):
    if payload.legacy_omml:
        try:
            from .ooxml import parse_xml
            el = parse_xml(payload.legacy_omml)
            if el.tag.rsplit("}", 1)[-1] in ("oMath", "oMathPara"):
                return el
        except Exception:  # noqa: BLE001
            pass
    if payload.ast:
        try:
            return ommlast.ast_to_omml(payload.ast, display=(payload.kind != "inline"))
        except Exception:  # noqa: BLE001
            pass
    if payload.latex:
        try:
            from equation_editor.eqbridge.latex_simple import latex_to_omml  # type: ignore
            el = latex_to_omml(payload.latex)
            if el is not None:
                return el
        except Exception:  # noqa: BLE001
            pass
    return None


def _repo_render(payload: EquationPayload, *, font_size_pt: float, color: str,
                 dpi: int) -> Optional[RenderedPicture]:
    omml = _omml_for(payload)
    if omml is None:
        return None
    try:
        from equation_editor.eqrender.render import render_omml  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    try:
        rendered = render_omml(omml, font_size_pt=font_size_pt, dpi=dpi,
                               display=(payload.kind != "inline"), color=color)
    except Exception:  # noqa: BLE001
        return None
    png = rendered.png
    width_pt = float(rendered.width_pt)
    height_pt = float(rendered.height_pt)
    descent_pt = float(rendered.depth_pt)
    ascent_pt = max(0.0, height_pt - descent_pt)
    if not png:
        width_px = max(1, int(round(width_pt / 72.0 * dpi)))
        height_px = max(1, int(round(height_pt / 72.0 * dpi)))
        png = pngmeta.placeholder_png(width_px, height_px,
                                      ascent_ratio=(ascent_pt / height_pt) if height_pt else 0.78)
    else:
        try:
            width_px, height_px = pngmeta.png_size(png)
        except Exception:  # noqa: BLE001
            width_px = max(1, int(round(width_pt / 72.0 * dpi)))
            height_px = max(1, int(round(height_pt / 72.0 * dpi)))
    return RenderedPicture(svg=bytes(rendered.svg), png=bytes(png),
                           width_pt=width_pt, height_pt=height_pt,
                           ascent_pt=ascent_pt, descent_pt=descent_pt, dpi=dpi,
                           width_px=width_px, height_px=height_px, renderer="eqrender")


def embed_in_picture(picture: RenderedPicture, payload: EquationPayload) -> RenderedPicture:
    """Embed the canonical payload JSON into the picture bytes in place."""
    text = payload.to_json()
    picture.svg = svgpayload.embed_svg_payload(picture.svg, text, eq_id=payload.id,
                                               rev=payload.rev)
    try:
        picture.png = pngmeta.write_png_text(picture.png, {"formularly.equation": text})
    except Exception:  # noqa: BLE001
        picture.png = pngmeta.placeholder_png(picture.width_px or 8,
                                              picture.height_px or 8)
        picture.png = pngmeta.write_png_text(picture.png, {"formularly.equation": text})
    return picture


def render_payload(payload: EquationPayload, *, renderer: Optional[Callable[..., RenderedPicture]] = None,
                   dpi: int = DEFAULT_DPI, embed: bool = True,
                   use_repo_renderer: bool = True) -> RenderedPicture:
    """Render an equation payload to SVG + PNG and embed its JSON in both."""
    style = payload.style or {}
    font_size = float(style.get("size_pt") or 12.0)
    color = str(style.get("color") or "#000000")
    if color and not color.startswith("#") and re.fullmatch(r"[0-9A-Fa-f]{6}", color):
        color = "#" + color
    picture: Optional[RenderedPicture] = None
    if renderer is not None:
        picture = renderer(payload, font_size_pt=font_size, color=color, dpi=dpi)
    if picture is None and use_repo_renderer:
        picture = _repo_render(payload, font_size_pt=font_size, color=color, dpi=dpi)
    if picture is None:
        picture = _fallback_render(payload, font_size_pt=font_size, color=color, dpi=dpi)
    if embed:
        embed_in_picture(picture, payload)
    return picture
