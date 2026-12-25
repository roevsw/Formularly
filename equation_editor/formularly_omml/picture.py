"""Equation picture assets (SVG + PNG) with embedded payload.

The picture is drawn as vector text in SVG and rasterised for the PNG
fallback.  Both formats carry the canonical equation payload (SVG
``<metadata>``, PNG ``iTXt``) so a copied picture can restore the equation.
A document pipeline can supply its own renderer with the same return shape;
the converter accepts such a callback.
"""
from __future__ import annotations

import base64
import io
import math
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple
from xml.sax.saxutils import escape as _xml_escape

from .astmodel import OwnEquationObject
from .png_meta import embed_png_payload, embed_svg_payload, make_solid_png

DEFAULT_FONT_STACK = "Cambria Math, STIX Two Math, DejaVu Serif, Times New Roman, serif"


@dataclass
class PictureAsset:
    svg: bytes
    png: bytes
    width_pt: float
    height_pt: float
    baseline_pt: float
    renderer: str = "formularly-svg-text"

    def metrics(self) -> Dict[str, float]:
        return {"width_pt": round(self.width_pt, 3), "height_pt": round(self.height_pt, 3),
                "baseline_pt": round(self.baseline_pt, 3)}


def picture_text(obj: OwnEquationObject) -> str:
    text = obj.linear_text().strip()
    if not text:
        text = obj.latex_text().strip()
    return text or "(empty equation)"


def _estimate_width_pt(text: str, font_size_pt: float) -> float:
    units = 0.0
    for ch in text:
        if ch in "ilI.,:;'|!":
            units += 0.28
        elif ch in "mwMW":
            units += 0.82
        elif ord(ch) > 0x2E80:
            units += 1.0
        elif ch == " ":
            units += 0.28
        else:
            units += 0.56
    return max(units * font_size_pt + 0.5 * font_size_pt, font_size_pt)


def _svg_document(text: str, width_pt: float, height_pt: float, baseline_pt: float,
                  font_size_pt: float, color: str) -> str:
    pad = 0.25 * font_size_pt
    baseline_from_top = height_pt - baseline_pt
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_pt:.3f}pt" '
        f'height="{height_pt:.3f}pt" viewBox="0 0 {width_pt:.3f} {height_pt:.3f}" '
        f'role="img" aria-label="{_xml_escape(text)}">'
        f'<title>{_xml_escape(text)}</title>'
        f'<text x="{pad:.3f}" y="{baseline_from_top:.3f}" '
        f'font-family="{DEFAULT_FONT_STACK}" font-size="{font_size_pt:.3f}" '
        f'fill="{color}" xml:space="preserve">{_xml_escape(text)}</text>'
        '</svg>'
    )


def _render_png_with_pillow(text: str, width_pt: float, height_pt: float,
                            baseline_pt: float, font_size_pt: float,
                            color: str, dpi: int = 300) -> Optional[bytes]:
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except Exception:
        return None
    scale = dpi / 72.0
    px_w = max(1, int(round(width_pt * scale)))
    px_h = max(1, int(round(height_pt * scale)))
    img = Image.new("RGBA", (px_w, px_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font_px = max(1, int(round(font_size_pt * scale)))
    font = None
    for candidate in ("DejaVuSans.ttf", "DejaVuSerif.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(candidate, font_px)
            break
        except Exception:
            continue
    if font is None:
        try:
            font = ImageFont.load_default()
        except Exception:
            return None
    baseline_px = int(round((height_pt - baseline_pt) * scale))
    pad_px = int(round(0.25 * font_size_pt * scale))
    rgb = _parse_color(color)
    try:
        draw.text((pad_px, baseline_px), text, font=font, fill=rgb, anchor="ls")
    except Exception:
        draw.text((pad_px, pad_px), text, font=font, fill=rgb)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def _parse_color(color: str) -> Tuple[int, int, int, int]:
    c = (color or "#000000").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) == 6:
        try:
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255
        except ValueError:
            pass
    return 0, 0, 0, 255


def render_equation_picture(obj: OwnEquationObject, *, font_size_pt: float = 12.0,
                            color: str = "#111827", dpi: int = 300) -> PictureAsset:
    """Render an SVG picture and PNG fallback carrying the equation payload."""
    text = picture_text(obj)
    font_size_pt = float(font_size_pt or 12.0)
    width_pt = _estimate_width_pt(text, font_size_pt)
    height_pt = 1.3 * font_size_pt
    baseline_pt = 0.28 * font_size_pt
    payload_json = obj.to_json()
    svg_text = _svg_document(text, width_pt, height_pt, baseline_pt, font_size_pt, color)
    svg = embed_svg_payload(svg_text, payload_json)
    png = _render_png_with_pillow(text, width_pt, height_pt, baseline_pt, font_size_pt, color, dpi)
    if png is None:
        scale = dpi / 72.0
        png = make_solid_png(max(1, int(round(width_pt * scale))),
                             max(1, int(round(height_pt * scale))), (0, 0, 0, 0))
    png = embed_png_payload(png, payload_json)
    asset = PictureAsset(svg=svg, png=png, width_pt=width_pt, height_pt=height_pt,
                         baseline_pt=baseline_pt)
    obj.rendered = {**obj.rendered, **asset.metrics(), "dpi": dpi,
                    "renderer": asset.renderer}
    return asset


def normalise_rendered(result: Any) -> PictureAsset:
    """Accept a PictureAsset, mapping or object from a renderer callback."""
    if isinstance(result, PictureAsset):
        return result
    if isinstance(result, dict):
        svg = result["svg"]
        png = result["png"]
        if isinstance(svg, str):
            svg = svg.encode("utf-8")
        return PictureAsset(svg=bytes(svg), png=bytes(png),
                            width_pt=float(result["width_pt"]),
                            height_pt=float(result["height_pt"]),
                            baseline_pt=float(result.get("baseline_pt", 0.0)),
                            renderer=str(result.get("renderer", "custom")))
    raise TypeError("renderer must return PictureAsset or a mapping")


__all__ = ["PictureAsset", "render_equation_picture", "normalise_rendered", "picture_text"]
