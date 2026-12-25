"""Self-contained SVG output for equation pictures, with embedded payload."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Optional
from xml.sax.saxutils import escape

from .schema import (
    PicturePayload,
    PayloadError,
    SCHEMA_ID,
    SVG_METADATA_ID,
    validate_payload_dict,
)


def fmt_number(value: float, digits: int = 4) -> str:
    """Stable decimal formatting (no exponent, no trailing zeros, no '-0')."""
    text = f"{float(value):.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def _esc_text(text: str) -> str:
    return escape(str(text))


def _esc_attr(text: str) -> str:
    return escape(str(text), {'"': "&quot;", "'": "&apos;"})


def svg_from_box(box: Any, payload: PicturePayload | dict, *, fm: Any = None,
                 lang: str = "en", include_metadata: bool = True) -> bytes:
    """Emit an SVG whose glyphs are outlines and whose metadata is the payload."""
    if fm is None:
        from ._eqrender import load
        fm = load("fonts").default_font_manager()
    from ._eqrender import load
    layout_mod = load("layout")
    GlyphItem = layout_mod.GlyphItem
    RuleItem = layout_mod.RuleItem

    data = payload.to_dict() if isinstance(payload, PicturePayload) else dict(payload)
    validate_payload_dict(data)
    metrics = data["render"]
    pad = float(metrics.get("padding_em", 0.0) or 0.0)
    fs = float(metrics["font_size_pt"])
    width_pt = float(metrics["width_pt"])
    height_pt = float(metrics["height_pt"])
    color = str(metrics.get("color", "#000000"))
    top_y_em = float(box.height) + pad

    def pt(v: float) -> str:
        return fmt_number(v, 4)

    body = []
    for item in box.items:
        if isinstance(item, GlyphItem):
            d, upem = fm.glyph_path(item.metric)
            if not d or upem <= 0:
                continue
            x_pt = (item.x + pad) * fs
            y_pt = (top_y_em - item.y) * fs
            sx = item.size * fs * item.sx / upem
            sy = item.size * fs * item.sy / upem
            body.append(
                f'<path transform="translate({pt(x_pt)} {pt(y_pt)}) '
                f'scale({pt(sx)} {pt(-sy)})" d="{_esc_attr(d)}"/>'
            )
        elif isinstance(item, RuleItem):
            x_pt = (item.x + pad) * fs
            y_pt = (top_y_em - (item.y + item.h)) * fs
            w_pt = item.w * fs
            h_pt = item.h * fs
            if w_pt <= 0 or h_pt <= 0:
                continue
            body.append(
                f'<rect x="{pt(x_pt)}" y="{pt(y_pt)}" width="{pt(w_pt)}" '
                f'height="{pt(h_pt)}"/>'
            )

    metadata = data["metadata"] if isinstance(data.get("metadata"), dict) else {}
    title_txt = metadata.get("title") or metadata.get("alt") or "Equation"
    desc_txt = metadata.get("alt") or metadata.get("description") or title_txt
    payload_json = json.dumps(data, ensure_ascii=False, sort_keys=True,
                              separators=(",", ":"), allow_nan=False)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>']
    lines.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{pt(width_pt)}pt" '
        f'height="{pt(height_pt)}pt" viewBox="0 0 {pt(width_pt)} {pt(height_pt)}" '
        f'role="img" aria-labelledby="eqtitle eqdesc" xml:lang="{_esc_attr(lang)}" '
        f'preserveAspectRatio="xMinYMin meet" '
        f'data-formularly-id="{_esc_attr(str(data.get("id", "")))}" '
        f'data-formularly-rev="{int(data.get("rev", 1))}" '
        f'data-formularly-kind="{_esc_attr(str(data.get("kind", "display")))}">'
    )
    lines.append(f'  <title id="eqtitle">{_esc_text(title_txt)}</title>')
    lines.append(f'  <desc id="eqdesc">{_esc_text(desc_txt)}</desc>')
    if include_metadata:
        lines.append(
            f'  <metadata id="{SVG_METADATA_ID}">{escape(payload_json)}</metadata>'
        )
    lines.append(f'  <g fill="{_esc_attr(color)}" stroke="none">')
    for entry in body:
        lines.append(f"    {entry}")
    lines.append("  </g>")
    lines.append("</svg>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def payload_from_svg(svg: bytes | str, *, verify_hash: bool = True,
                     require_ast: bool = False) -> PicturePayload:
    """Extract and validate the Formularly payload from an SVG document."""
    raw = svg.encode("utf-8") if isinstance(svg, str) else bytes(svg)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise PayloadError(f"SVG is not well-formed XML: {exc}") from exc
    found = None
    for el in root.iter():
        if _local(el.tag) != "metadata":
            continue
        if el.get("id") != SVG_METADATA_ID and not (el.text or "").lstrip().startswith("{"):
            continue
        text = (el.text or "").strip()
        if not text.startswith("{"):
            continue
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("schema") == SCHEMA_ID:
            found = obj
            break
    if found is None:
        raise PayloadError("SVG carries no Formularly equation payload")
    payload = PicturePayload.from_dict(found, verify_hash=verify_hash,
                                       require_ast=require_ast)
    # Cross-check the convenience attributes on the root element.
    root_id = root.get("data-formularly-id")
    root_rev = root.get("data-formularly-rev")
    if root_id and root_id != payload.id:
        raise PayloadError("SVG data-formularly-id disagrees with metadata payload")
    if root_rev:
        try:
            parsed_rev = int(root_rev)
        except ValueError as exc:
            raise PayloadError("invalid data-formularly-rev attribute") from exc
        if parsed_rev != payload.rev:
            raise PayloadError("SVG data-formularly-rev disagrees with metadata payload")
    return payload


def svg_size_pt(svg: bytes | str) -> tuple[float, float]:
    """Read the width/height attributes of an SVG (in points)."""
    raw = svg.encode("utf-8") if isinstance(svg, str) else bytes(svg)
    root = ET.fromstring(raw)
    w = root.get("width") or ""
    h = root.get("height") or ""
    m = re.match(r"^\s*([0-9.]+)\s*(pt|px)?\s*$", w)
    m2 = re.match(r"^\s*([0-9.]+)\s*(pt|px)?\s*$", h)
    if not m or not m2:
        raise PayloadError("SVG width/height attributes are missing or unitless")
    scale_w = 0.75 if m.group(2) == "px" else 1.0
    scale_h = 0.75 if m2.group(2) == "px" else 1.0
    return float(m.group(1)) * scale_w, float(m2.group(1)) * scale_h
