"""Adapters for the repository's picture renderer and record type.

The conversion engine works without any third-party modules.  When the
Formularly checkout is importable, these helpers connect it to the vector
picture renderer (``equation_editor.eqpic``) and the record type
(``equation_editor.eqbridge.model``), so documents converted inside the app
carry real Formularly-drawn SVG/PNG pictures and eqbridge records.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from .astmodel import OwnEquationObject


def eqpic_module() -> Any:
    try:
        from equation_editor import eqpic  # type: ignore
        return eqpic
    except Exception:
        try:
            import eqpic  # type: ignore
            return eqpic
        except Exception:
            return None


def eqpic_available() -> bool:
    return eqpic_module() is not None


def eqpic_renderer(obj: OwnEquationObject, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Render with the repository's vector picture renderer.

    Pass ``renderer=eqpic_renderer`` to :func:`formularly_omml.convert_document`
    to place Formularly-drawn SVG + PNG pictures in the document.
    """
    eqpic = eqpic_module()
    if eqpic is None:
        raise RuntimeError("equation_editor.eqpic is not available")
    opts = opts or {}
    record = obj.to_record_dict()
    picture = eqpic.render_picture(
        ast=obj.ast,
        record=record,
        font_size_pt=float(opts.get("font_size_pt", 12.0)),
        dpi=int(opts.get("dpi", 300)),
        color=str(opts.get("color", "#000000")),
        make_png=True,
        make_svg=True,
    )
    return {
        "svg": picture.svg,
        "png": picture.png,
        "width_pt": picture.width_pt,
        "height_pt": picture.height_pt,
        "baseline_pt": picture.depth_pt,
        "renderer": "eqpic",
    }


def picture_payload_from_bytes(data: bytes) -> Optional[OwnEquationObject]:
    """Recover an own object from a rendered picture (PNG or SVG bytes)."""
    eqpic = eqpic_module()
    payload: Optional[Dict[str, Any]] = None
    if eqpic is not None:
        try:
            payload = eqpic.payload_from_bytes(data)
        except Exception:
            payload = None
    if payload is None:
        from .png_meta import extract_png_payload, extract_svg_payload
        if data.startswith(b"\x89PNG"):
            payload = extract_png_payload(data)
        else:
            payload = extract_svg_payload(data)
    if payload is not None and not isinstance(payload, dict) and hasattr(payload, "to_dict"):
        try:
            payload = payload.to_dict()
        except Exception:
            payload = None
    if not isinstance(payload, dict):
        return None
    try:
        return OwnEquationObject.from_dict(payload)
    except Exception:
        return None


def to_eqbridge_record(obj: OwnEquationObject) -> Any:
    """Return an ``equation_editor.eqbridge.model.EquationRecord`` when present."""
    from equation_editor.eqbridge.model import EquationRecord  # type: ignore
    data = obj.to_record_dict()
    rec = EquationRecord(id=data["id"], kind=data["kind"], ast=data["ast"],
                         latex=data["latex"], style=data["style"],
                         numbering=data["numbering"], rev=data["rev"],
                         source=data["source"], semantic_hash=data["semantic_hash"],
                         format_hash=data["format_hash"], created=data["created"],
                         updated=data["updated"], anchor=data["anchor"],
                         assets=data["assets"], extra=data["extra"])
    return rec


def from_eqbridge_record(record: Any) -> OwnEquationObject:
    """Convert an eqbridge record (or its dict) into an own equation object."""
    data = record.to_dict() if hasattr(record, "to_dict") else dict(record)
    return OwnEquationObject.from_dict(data)


__all__ = [
    "eqpic_module", "eqpic_available", "eqpic_renderer", "picture_payload_from_bytes",
    "to_eqbridge_record", "from_eqbridge_record",
]
