"""Lossless payload embedding in the SVG picture.

The vector picture is drawn by Formularly and stays editable in any SVG
viewer; the equation JSON rides along in a ``<metadata>`` element so a copied
picture can be turned back into an equation without the package copy.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional, Tuple

from lxml import etree

from .contract import SVG_METADATA_ID

_SVG_NS = "http://www.w3.org/2000/svg"
_LEN_RE = re.compile(r"^\s*([0-9.]+)\s*(pt|px|mm|cm|in)?\s*$")
_UNIT_TO_PT = {"pt": 1.0, "px": 0.75, "mm": 72.0 / 25.4, "cm": 72.0 / 2.54,
               "in": 72.0, None: 1.0}


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) and "}" in tag else str(tag)


def _parse_len(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    m = _LEN_RE.match(text)
    if not m:
        return None
    try:
        return float(m.group(1)) * _UNIT_TO_PT.get(m.group(2), 1.0)
    except ValueError:
        return None


def embed_svg_payload(svg: bytes, payload_json: str, *, eq_id: Optional[str] = None,
                      rev: Optional[int] = None) -> bytes:
    """Return SVG bytes carrying ``payload_json`` in a metadata element."""
    parser = etree.XMLParser(remove_blank_text=False, recover=True, huge_tree=True)
    root = etree.fromstring(svg, parser)
    for attr in list(root.attrib):
        if _local(attr).startswith("data-feq-"):
            del root.attrib[attr]
    if eq_id:
        root.set("data-feq-id", eq_id)
    if rev is not None:
        root.set("data-feq-rev", str(int(rev)))
    ns = root.nsmap.get(None) or _SVG_NS
    meta = None
    for el in root.iter():
        if _local(el.tag) == "metadata" and el.get("id") == SVG_METADATA_ID:
            meta = el
            break
    if meta is None:
        meta = etree.SubElement(root, "{%s}metadata" % ns)
        meta.set("id", SVG_METADATA_ID)
        # keep metadata ahead of the drawing group so text-first readers see it
        root.remove(meta)
        insert_at = 0
        for i, child in enumerate(root):
            if _local(child.tag) in ("title", "desc"):
                insert_at = i + 1
        root.insert(insert_at, meta)
    meta.text = payload_json
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def extract_svg_payload(svg: bytes) -> Tuple[Optional[Any], Dict[str, Any]]:
    """Return (raw payload object or None, metrics from SVG metadata)."""
    try:
        root = etree.fromstring(svg, etree.XMLParser(recover=True, huge_tree=True))
    except Exception:  # noqa: BLE001
        return None, {}
    metrics: Dict[str, Any] = {}
    payload: Optional[Any] = None
    candidates = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if _local(el.tag) == "metadata":
            text = (el.text or "").strip()
            if text:
                candidates.append((el.get("id") or "", text))
    # explicit id first
    candidates.sort(key=lambda item: 0 if item[0] == SVG_METADATA_ID else 1)
    for _ident, text in candidates:
        try:
            data = json.loads(text)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        for key in ("formularly", "payload", "equation"):
            if isinstance(data.get(key), dict):
                payload = data[key]
                break
        if payload is None and ("id" in data or "ast" in data or "latex" in data):
            payload = data
        # eqrender metadata: width_pt, height_pt, baseline_pt, depth_pt
        if "width_pt" in data or "height_pt" in data:
            for k in ("width_pt", "height_pt", "baseline_pt", "depth_pt",
                      "font_size_pt", "dpi"):
                if k in data and k not in metrics:
                    metrics[k] = data[k]
            if "baseline_pt" in data and "ascent_pt" not in metrics:
                metrics["ascent_pt"] = data["baseline_pt"]
            if "depth_pt" in data and "descent_pt" not in metrics:
                metrics["descent_pt"] = data["depth_pt"]
        if payload is not None:
            break
    if not metrics:
        w = _parse_len(root.get("width"))
        h = _parse_len(root.get("height"))
        if w is None or h is None:
            vb = root.get("viewBox")
            if vb:
                parts = vb.replace(",", " ").split()
                if len(parts) == 4:
                    try:
                        w = w if w is not None else float(parts[2])
                        h = h if h is not None else float(parts[3])
                    except ValueError:
                        pass
        if w is not None:
            metrics["width_pt"] = round(w, 4)
        if h is not None:
            metrics["height_pt"] = round(h, 4)
    return payload, metrics


def svg_size_pt(svg: bytes) -> Tuple[Optional[float], Optional[float]]:
    _, metrics = extract_svg_payload(svg)
    return metrics.get("width_pt"), metrics.get("height_pt")
