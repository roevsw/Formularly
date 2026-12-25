"""Attach a sealed payload to pictures produced elsewhere.

The Python renderer in :mod:`eqpic.picture` writes both the geometry and the
payload in one pass.  When a picture comes from another producer (for example
an SVG drawn by the editor in the browser, or a PNG rasterised from it), these
helpers insert or replace the payload chunks without touching the pixels or
the vector geometry.
"""
from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from typing import Any, Tuple
from xml.sax.saxutils import escape

from . import pngcodec
from .schema import (
    PNG_KEYWORD,
    PNG_METRICS_KEYWORD,
    PNG_SOFTWARE_KEYWORD,
    PicturePayload,
    PayloadError,
    SVG_METADATA_ID,
    round_half_up,
    validate_payload_dict,
)

SVG_NS = "http://www.w3.org/2000/svg"
XML_NS = "http://www.w3.org/XML/1998/namespace"
ET.register_namespace("", SVG_NS)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def embed_payload_in_svg(svg: bytes | str, payload: PicturePayload | dict, *,
                         verify_hash: bool = True) -> bytes:
    """Insert or replace the Formularly payload metadata in any SVG document."""
    data = payload.to_dict() if isinstance(payload, PicturePayload) else dict(payload)
    validate_payload_dict(data, verify_hash=verify_hash)
    raw = svg.encode("utf-8") if isinstance(svg, str) else bytes(svg)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise PayloadError(f"SVG is not well-formed XML: {exc}") from exc
    if _local(root.tag) != "svg":
        raise PayloadError("input is not an SVG document")
    json_text = _canonical(data)
    metadata = None
    for child in list(root):
        if _local(child.tag) == "metadata" and child.get("id") == SVG_METADATA_ID:
            metadata = child
            break
    if metadata is None:
        metadata = ET.Element(f"{{{SVG_NS}}}metadata", {"id": SVG_METADATA_ID})
        # Place the metadata after <title>/<desc> when present.
        insert_at = 0
        for idx, child in enumerate(list(root)):
            if _local(child.tag) in ("title", "desc"):
                insert_at = idx + 1
        root.insert(insert_at, metadata)
    metadata.text = json_text
    root.set("data-formularly-id", data["id"])
    root.set("data-formularly-rev", str(int(data["rev"])))
    root.set("data-formularly-kind", str(data["kind"]))
    body = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + body + b"\n"


def _canonical(data: dict) -> str:
    from .schema import canonical_json
    return canonical_json(data)


def _ihdr_size(png: bytes) -> Tuple[int, int]:
    chunks = pngcodec.iter_chunks(png)
    if not chunks or chunks[0].type != "IHDR" or len(chunks[0].data) < 8:
        raise PayloadError("PNG has no valid IHDR chunk")
    return struct.unpack(">II", chunks[0].data[:8])


def embed_payload_in_png(png: bytes, payload: PicturePayload | dict, *,
                         verify_hash: bool = True,
                         include_metrics_chunk: bool = True) -> bytes:
    """Insert or replace payload chunks in an existing PNG, keeping its pixels."""
    data = payload.to_dict() if isinstance(payload, PicturePayload) else dict(payload)
    validate_payload_dict(data, verify_hash=verify_hash)
    chunks = pngcodec.iter_chunks(png)
    width, height = _ihdr_size(png)
    render = data["render"]
    if (width, height) != (render["px_width"], render["px_height"]):
        raise PayloadError(
            "PNG pixel size disagrees with the payload render size"
        )
    new_text = [(PNG_SOFTWARE_KEYWORD, f"Formularly 0.4.1.0")]
    if include_metrics_chunk:
        new_text.append((PNG_METRICS_KEYWORD, _metrics_chunk_text(render)))
    new_itxt = [(PNG_KEYWORD, _canonical(data))]
    managed_text = {k for k, _ in new_text}
    managed_itxt = {k for k, _ in new_itxt}
    out = bytearray(pngcodec.PNG_SIGNATURE)
    inserted = False
    for chunk in chunks:
        if chunk.type == "tEXt":
            sep = chunk.data.find(b"\x00")
            key = chunk.data[:sep].decode("latin-1") if sep > 0 else ""
            if key in managed_text:
                continue
        elif chunk.type == "iTXt":
            sep = chunk.data.find(b"\x00")
            key = chunk.data[:sep].decode("latin-1") if sep > 0 else ""
            if key in managed_itxt:
                continue
        out.extend(pngcodec.make_chunk(chunk.type.encode("ascii"), chunk.data))
        if chunk.type == "IHDR" and not inserted:
            for keyword, value in new_text:
                out.extend(pngcodec.text_chunk(keyword, value))
            for keyword, value in new_itxt:
                out.extend(pngcodec.itxt_chunk(keyword, value, compressed=False))
            inserted = True
    return bytes(out)


def _metrics_chunk_text(render: dict) -> str:
    from .schema import RenderMetrics
    return RenderMetrics.from_dict(render).metrics_chunk_text()
