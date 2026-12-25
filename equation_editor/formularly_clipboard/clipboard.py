"""Multi-flavour clipboard assembly and parsing for Formularly equations.

``build_flavours`` turns one equation payload into the full set of clipboard
representations a paste target may understand; ``parse_flavours`` picks the
best available one back.  Both sides are pure standard library and work with
plain ``{flavour: bytes}`` maps, so the same code serves the desktop app, the
server and tests.
"""
from __future__ import annotations

import base64
import copy
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import formats, html_clip, legacy, pngmeta, rtf_clip, svgmeta
from .payload import (
    EquationPayload,
    PayloadError,
    canonical_json_bytes,
    coerce_payload,
    reconcile_identity,
    same_content,
)

DRAG_FORMAT = "formularly-drag"
DRAG_VERSION = 1


@dataclass
class ParsedClipboard:
    """Result of reading a clipboard or drop payload."""

    payload: Optional[EquationPayload] = None
    source: Optional[str] = None
    lossless: bool = False
    carriers: List[str] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    legacy: Optional[Dict[str, Any]] = None
    intent: Optional[str] = None
    drag_source: Optional[Dict[str, Any]] = None

    def summary(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "found": self.payload is not None,
            "source": self.source,
            "lossless": self.lossless,
            "carriers": list(self.carriers),
            "issues": list(self.issues),
        }
        if self.payload is not None:
            out.update({
                "id": self.payload.id,
                "rev": self.payload.rev,
                "kind": self.payload.kind,
                "sha256": self.payload.sha256,
                "size": copy.deepcopy(self.payload.size),
                "latex": self.payload.latex,
            })
        if self.legacy is not None:
            out["legacy"] = {
                "kind": self.legacy.get("kind"),
                "bytes": len(self.legacy.get("data") or b""),
            }
        if self.intent is not None:
            out["intent"] = self.intent
        if self.drag_source is not None:
            out["dragSource"] = copy.deepcopy(self.drag_source)
        return out

    def to_json(self) -> str:
        return json.dumps(self.summary(), ensure_ascii=True, sort_keys=True, indent=2)


# ---------------------------------------------------------------------------
# Building clipboard flavours
# ---------------------------------------------------------------------------

def build_flavours(
    payload: Any,
    *,
    png: Optional[bytes] = None,
    svg: Optional[bytes] = None,
    system: str = "web",
    cf_html: Optional[bool] = None,
    include_editor_alias: bool = True,
    include_drag: bool = False,
    drag_intent: str = "copy",
    drag_source: Optional[Dict[str, Any]] = None,
    include_plain: bool = True,
    include_latex: bool = True,
) -> Dict[str, bytes]:
    """Return every clipboard flavour for one equation.

    ``png`` and ``svg`` are the rendered picture bytes (optional).  They are
    returned with the payload embedded in their metadata, so every picture
    flavour is self-describing.  ``system`` selects the Windows CF_HTML header
    by default; pass ``cf_html`` explicitly to override.
    """
    obj = coerce_payload(payload)
    pb = obj.to_json_bytes()
    doc = obj.to_dict()
    attached_png = None
    if png is not None:
        try:
            attached_png = pngmeta.attach_png_payload(png, pb)
        except pngmeta.PngFormatError:
            attached_png = None
    attached_svg = None
    if svg is not None:
        try:
            attached_svg = svgmeta.attach_svg_payload(svg, pb)
        except svgmeta.SvgFormatError:
            attached_svg = None

    out: Dict[str, bytes] = {}
    out[formats.MIME_JSON] = pb
    if include_editor_alias:
        # The editor's own document JSON is the AST itself; older editor builds
        # read this flavour directly.
        out[formats.MIME_EDITOR_JSON] = canonical_json_bytes(obj.ast)

    if cf_html is None:
        cf_html = str(system).lower() in ("windows", "win32")
    html_doc = html_clip.build_html_document(
        doc, pb, png_bytes=attached_png, svg_bytes=attached_svg, markers=bool(cf_html))
    out[formats.MIME_HTML] = (
        html_clip.build_cf_html(html_doc) if cf_html else html_doc.encode("utf-8"))

    out[formats.MIME_RTF] = rtf_clip.build_rtf(doc, pb, png_bytes=attached_png)
    if attached_png is not None:
        out[formats.MIME_PNG] = attached_png
    if attached_svg is not None:
        out[formats.MIME_SVG] = attached_svg
    if include_latex and obj.latex:
        out[formats.MIME_LATEX] = obj.latex.encode("utf-8")
    if include_plain:
        text = obj.latex if obj.latex else legacy.ast_plain_text(obj.ast)
        out[formats.MIME_PLAIN] = text.encode("utf-8")
    if include_drag:
        drag = {
            "format": DRAG_FORMAT,
            "version": DRAG_VERSION,
            "intent": drag_intent if drag_intent in ("copy", "move") else "copy",
            "source": copy.deepcopy(drag_source or {}),
            "equation": doc,
        }
        out[formats.MIME_DRAG] = canonical_json_bytes(drag)
    return formats.sort_flavours(out)


def build_windows_payload(
    payload: Any,
    *,
    png: Optional[bytes] = None,
    svg: Optional[bytes] = None,
    **kwargs: Any,
) -> Dict[str, bytes]:
    """Flavours named for the Windows clipboard (``HTML Format``, ``Unicode Text``...)."""
    flavours = build_flavours(payload, png=png, svg=svg, system="windows", **kwargs)
    return formats.to_windows_clipboard(flavours, ensure_cf_html=False)


def build_drag_flavours(
    payload: Any,
    *,
    intent: str = "copy",
    source: Optional[Dict[str, Any]] = None,
    png: Optional[bytes] = None,
    svg: Optional[bytes] = None,
    system: str = "web",
) -> Dict[str, bytes]:
    """Clipboard flavours plus the drag descriptor used by in-app drops."""
    return build_flavours(
        payload, png=png, svg=svg, system=system, include_drag=True,
        drag_intent=intent, drag_source=source)


# ---------------------------------------------------------------------------
# Parsing clipboard flavours
# ---------------------------------------------------------------------------

_LEGACY_FLAVOUR_KIND = {
    formats.MIME_OMML: "omml",
    formats.MIME_MATHML: "mathml",
    formats.MIME_LATEX: "latex",
    formats.MIME_PLAIN: "text",
}


def _normalise_input(flavours: Mapping[str, Any], platform: Optional[str]) -> Dict[str, bytes]:
    if platform:
        flavours = formats.from_platform(flavours, platform)
    out: Dict[str, bytes] = {}
    for raw_name, value in flavours.items():
        if value is None:
            continue
        if isinstance(value, str):
            data = value.encode("utf-8")
        elif isinstance(value, (bytes, bytearray, memoryview)):
            data = bytes(value)
        else:
            data = str(value).encode("utf-8")
        if formats.is_utf16_name(raw_name) and not isinstance(value, str):
            raw = data
            if raw.startswith(b"\xff\xfe"):
                raw = raw[2:]
            if len(raw) % 2:
                raw = raw[:-1]
            data = raw.decode("utf-16-le", "replace").rstrip("\x00").encode("utf-8")
        canonical = formats.normalise_flavour_name(raw_name)
        if canonical and canonical not in out:
            out[canonical] = data
    return out


def _payload_from_bytes(raw: bytes) -> EquationPayload:
    return EquationPayload.from_json(raw)


def _drag_details(data: bytes, result: ParsedClipboard) -> Optional[Tuple[bytes, Dict[str, Any]]]:
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        result.issues.append("drag: invalid JSON (%s)" % exc)
        return None
    if not isinstance(doc, dict) or doc.get("format") != DRAG_FORMAT:
        result.issues.append("drag: not a formularly drag descriptor")
        return None
    intent = doc.get("intent")
    if intent in ("copy", "move"):
        result.intent = intent
    else:
        result.intent = "copy"
    if isinstance(doc.get("source"), dict):
        result.drag_source = doc["source"]
    equation = doc.get("equation")
    if not isinstance(equation, dict):
        result.issues.append("drag: descriptor has no equation")
        return None
    try:
        raw = canonical_json_bytes(equation)
    except (TypeError, ValueError) as exc:
        result.issues.append("drag: equation is not serialisable (%s)" % exc)
        return None
    return raw, doc


def parse_flavours(
    flavours: Mapping[str, Any],
    *,
    converters: Optional[Dict[str, Callable[[Any], Any]]] = None,
    platform: Optional[str] = None,
) -> ParsedClipboard:
    """Recover the best equation from a clipboard flavour map.

    Lossless carriers are tried in priority order: the custom JSON flavour,
    the drag descriptor, HTML carriers, RTF, SVG metadata and PNG metadata.
    Legacy OMML/MathML/LaTeX/plain text is reported in ``legacy``; when a
    converter is supplied under the matching key it is called with the raw
    bytes (or text for LaTeX/plain) and the result becomes the payload.
    """
    result = ParsedClipboard()
    normalised = _normalise_input(flavours, platform)
    converters = converters or {}

    order = [name for name in formats.PRIORITY if name in normalised]
    order.extend(name for name in normalised if name not in formats.PRIORITY)

    best: Optional[Tuple[str, EquationPayload]] = None
    payloads: Dict[str, EquationPayload] = {}
    legacy_info: Optional[Dict[str, Any]] = None

    for flavour in order:
        data = normalised[flavour]
        found: List[Tuple[str, bytes]] = []
        if flavour == formats.MIME_JSON:
            found.append(("json", data))
        elif flavour == formats.MIME_EDITOR_JSON:
            found.append(("editor-json", data))
        elif flavour == formats.MIME_DRAG:
            details = _drag_details(data, result)
            if details is not None:
                found.append(("drag", details[0]))
        elif flavour == formats.MIME_HTML:
            extraction = html_clip.extract_html(data)
            if extraction.payload_bytes is not None:
                found.append((extraction.source or "html", extraction.payload_bytes))
            if extraction.legacy and legacy_info is None:
                legacy_info = {"kind": extraction.legacy, "flavour": flavour, "data": data}
        elif flavour == formats.MIME_RTF:
            extraction = rtf_clip.extract_rtf(data)
            if extraction.payload_bytes is not None:
                found.append((extraction.source or "rtf", extraction.payload_bytes))
            elif legacy_info is None:
                text = rtf_clip.rtf_to_text(data)
                kind = legacy.detect_legacy_text(text)
                if kind and kind != "text":
                    legacy_info = {"kind": kind, "flavour": flavour, "data": text.encode("utf-8")}
        elif flavour == formats.MIME_SVG:
            try:
                raw = svgmeta.extract_svg_payload(data)
            except svgmeta.SvgFormatError:
                raw = None
            if raw is not None:
                found.append(("svg-metadata", raw))
        elif flavour == formats.MIME_PNG:
            raw = pngmeta.extract_png_payload(data)
            if raw is not None:
                found.append(("png-itxt", raw))
        elif flavour in _LEGACY_FLAVOUR_KIND:
            kind = _LEGACY_FLAVOUR_KIND[flavour]
            if flavour == formats.MIME_PLAIN:
                decoded = legacy.decode_text(data)
                kind = legacy.detect_legacy_text(decoded) or "text"
                data = decoded.encode("utf-8")
            if legacy_info is None:
                legacy_info = {"kind": kind, "flavour": flavour, "data": data}

        for label, raw in found:
            try:
                payload = _payload_from_bytes(raw)
            except PayloadError as exc:
                result.issues.append("%s: %s" % (label, exc))
                continue
            result.carriers.append(label)
            payloads.setdefault(label, payload)
            if best is None:
                best = (label, payload)
            elif not same_content(best[1], payload):
                result.issues.append("conflicting payload in %s" % label)

    if best is not None:
        result.payload = best[1]
        result.source = best[0]
        result.lossless = True
        return result

    if legacy_info is not None:
        kind = legacy_info["kind"]
        converter = converters.get(kind)
        if converter is not None:
            raw_data = legacy_info["data"]
            argument: Any = raw_data
            if kind in ("latex", "text"):
                argument = legacy.decode_text(raw_data)
            try:
                converted = converter(argument)
                payload = _as_payload(converted)
            except Exception as exc:  # noqa: BLE001 - report converter failures
                result.issues.append("legacy %s converter failed: %s" % (kind, exc))
                payload = None
            if payload is not None:
                if not payload.metadata.get("convertedFrom"):
                    payload.metadata = dict(payload.metadata)
                    payload.metadata["convertedFrom"] = kind
                result.payload = payload
                result.source = "legacy-" + kind
                result.lossless = False
                result.issues.append("converted from legacy %s" % kind)
                result.legacy = None
                return result
        result.legacy = legacy_info
    return result


def _as_payload(value: Any) -> Optional[EquationPayload]:
    if value is None:
        return None
    if isinstance(value, EquationPayload):
        return value.copy()
    if isinstance(value, dict):
        if "ast" in value:
            return EquationPayload.from_dict(value)
        if value.get("type") == "math":
            return EquationPayload.create(value, source="import")
    if isinstance(value, (str, bytes, bytearray)):
        return EquationPayload.from_json(value)
    raise PayloadError("converter returned an unsupported value")


def parse_drop(flavours: Mapping[str, Any], *,
               converters: Optional[Dict[str, Callable[[Any], Any]]] = None,
               platform: Optional[str] = None) -> ParsedClipboard:
    """Parse a drag-and-drop payload map (same carriers plus a drag descriptor)."""
    return parse_flavours(flavours, converters=converters, platform=platform)


# ---------------------------------------------------------------------------
# Paste identity policy
# ---------------------------------------------------------------------------

def adopt_for_paste(
    payload: Any,
    *,
    document_id: Optional[str],
    mode: str = "copy",
    source_document_id: Optional[str] = None,
    keep_identity: bool = False,
) -> EquationPayload:
    """Decide the identity of an equation that is being pasted or dropped.

    Moving an equation inside one document keeps its id and revision.  Pasting
    a copy, or pasting into another document, gives the object a new id at
    revision 1 and records the source identity in ``lineage``.
    """
    obj = coerce_payload(payload)
    if mode not in ("copy", "move"):
        raise ValueError("mode must be 'copy' or 'move'")
    if keep_identity:
        return obj.copy()
    same_document = source_document_id is not None and document_id is not None \
        and source_document_id == document_id
    if mode == "move" and (same_document or source_document_id is None):
        return obj.copy()
    return obj.duplicate(document_id=document_id)


def rekey_duplicate(payload: Any, *, document_id: Optional[str] = None) -> EquationPayload:
    """Give a pasted equation a fresh id (copy semantics)."""
    return coerce_payload(payload).duplicate(document_id=document_id)


def merge_incoming(local: Any, incoming: Any, *,
                   prefer_incoming: bool = True) -> Tuple[EquationPayload, str]:
    """Resolve a clipboard revision against a stored copy with the same id.

    Returns the chosen payload and a status string: ``unchanged``,
    ``incoming_newer``, ``local_newer``, ``newer_revision_same_content``,
    ``older_revision_same_content``, ``conflict`` or ``different_identity``.
    """
    local_obj = coerce_payload(local)
    incoming_obj = coerce_payload(incoming)
    verdict = reconcile_identity(local_obj, incoming_obj)
    status = verdict["status"]
    if status == "conflict":
        choose_incoming = prefer_incoming
    elif status == "different_identity":
        choose_incoming = True
    else:
        choose_incoming = verdict["choose"] == "incoming"
    chosen = incoming_obj.copy() if choose_incoming else local_obj.copy()
    return chosen, status


def validate_payload(payload: Any) -> List[Dict[str, str]]:
    """Validation issues for a payload (empty list when valid)."""
    return coerce_payload(payload).issues()


def flavours_to_wire(flavours: Mapping[str, Any], *, platform: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """JSON-safe representation of a flavour map for HTTP or process transport."""
    normalised = _normalise_input(flavours, platform)
    ordered = sorted(normalised, key=lambda name: (formats.flavour_rank(name), name))
    out: Dict[str, Dict[str, Any]] = {}
    for name in ordered:
        data = normalised[name]
        out[name] = {"base64": base64.b64encode(data).decode("ascii"), "bytes": len(data)}
    return out


def flavours_from_wire(wire: Mapping[str, Any], *, platform: Optional[str] = None) -> Dict[str, bytes]:
    """Inverse of :func:`flavours_to_wire`; accepts plain strings and base64 objects."""
    out: Dict[str, bytes] = {}
    for name, entry in (wire or {}).items():
        if isinstance(entry, str):
            data = entry.encode("utf-8")
        elif isinstance(entry, (bytes, bytearray, memoryview)):
            data = bytes(entry)
        elif isinstance(entry, Mapping):
            token = entry.get("base64")
            if token is None:
                token = entry.get("data")
            if token is None:
                continue
            try:
                data = base64.b64decode(str(token), validate=False)
            except Exception:  # noqa: BLE001 - skip malformed entries
                continue
        else:
            continue
        canonical = formats.normalise_flavour_name(name)
        if canonical and canonical not in out:
            out[canonical] = data
    if platform:
        out = formats.from_platform(out, platform)
    return out


def fingerprints(flavours: Mapping[str, Any], *, platform: Optional[str] = None) -> Dict[str, str]:
    """Which flavours carry a readable payload, and the content hash of each."""
    normalised = _normalise_input(flavours, platform)
    out: Dict[str, str] = {}
    for flavour, data in normalised.items():
        parsed = parse_flavours({flavour: data})
        if parsed.payload is not None:
            out[flavour] = parsed.payload.sha256
    return out
