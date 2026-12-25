"""Formularly equation clipboard interchange.

Public entry points::

    from formularly_clipboard import EquationPayload, build_flavours, parse_flavours

    payload = EquationPayload.create(ast, kind="inline", latex="x^2",
                                     size={"width": 30, "height": 14, "baseline": 3})
    flavours = build_flavours(payload, png=png_bytes, svg=svg_bytes)
    parsed = parse_flavours(flavours)
    assert parsed.payload == payload
"""
from __future__ import annotations

__version__ = "0.4.1.0"

from . import formats, html_clip, legacy, pngmeta, rtf_clip, svgmeta, winclip
from .clipboard import (
    DRAG_FORMAT,
    DRAG_VERSION,
    ParsedClipboard,
    adopt_for_paste,
    build_drag_flavours,
    build_flavours,
    build_windows_payload,
    fingerprints,
    flavours_from_wire,
    flavours_to_wire,
    merge_incoming,
    parse_drop,
    parse_flavours,
    rekey_duplicate,
    validate_payload,
)
from .payload import (
    EDITOR_MIME,
    FORMAT,
    KINDS,
    MIME,
    VERSION,
    EquationPayload,
    PayloadError,
    b64url_decode,
    b64url_encode,
    canonical_json,
    canonical_json_bytes,
    coerce_payload,
    content_hash,
    is_valid_id,
    new_equation_id,
    normalise_size,
    reconcile_identity,
    same_content,
    utcnow,
)

__all__ = [
    "__version__", "EquationPayload", "PayloadError", "ParsedClipboard",
    "FORMAT", "VERSION", "MIME", "EDITOR_MIME", "KINDS",
    "DRAG_FORMAT", "DRAG_VERSION",
    "new_equation_id", "is_valid_id", "content_hash", "canonical_json",
    "canonical_json_bytes", "b64url_encode", "b64url_decode", "coerce_payload",
    "normalise_size", "same_content", "reconcile_identity", "utcnow", "validate_payload",
    "build_flavours", "build_windows_payload", "build_drag_flavours",
    "parse_flavours", "parse_drop", "adopt_for_paste", "rekey_duplicate",
    "merge_incoming", "fingerprints", "flavours_to_wire", "flavours_from_wire",
    "formats", "html_clip", "rtf_clip", "pngmeta", "svgmeta", "legacy", "winclip",
]
