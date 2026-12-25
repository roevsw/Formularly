"""Lossless Formularly equation payloads and their carriers in Word documents.

The automation layer exchanges one canonical record per equation:

    {
      "format": "eqe.payload/1",
      "id": "0f0c...-...", "rev": 3, "ast": {...}, "latex": "...",
      "display": false, "language": "...", "source": "editor",
      "origin": "editor", "host": "word", "updatedAt": "2026-...Z",
      "metrics": {"width_pt": 96.0, "height_pt": 35.0,
                  "baseline_pt": 12.0, "font_size_pt": 12.0, "dpi": 600},
      "sha256": "<sha256 of canonical AST JSON>"
    }

Three carriers carry the same record inside a Word document, in order of
precedence:

1. a ``customXml`` part rooted at ``<eqe:equation>`` in the per-equation
   namespace ``urn:eqe:equation:v1:<id>`` (or the document-wide
   ``urn:openmath:eq:1`` store written by older builds, read for compatibility);
2. the picture itself (PNG ``iTXt``/``tEXt`` or SVG ``<metadata>``), which is
   what survives a copy/paste of the picture alone;
3. the picture's alternative text, which always ends with the identity anchor
   ``[eqe:v1:<id>#r<rev>]`` and keeps the spoken form readable.

Everything here uses only the standard library.
"""
from __future__ import annotations

import base64
import binascii
import copy
import datetime as _dt
import hashlib
import json
import math
import re
import secrets
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape

PAYLOAD_FORMAT = "eqe.payload/1"
NATIVE_PAYLOAD_FORMAT = "formularly-equation"
NATIVE_PAYLOAD_VERSION = 1
SCHEMA_URI = "eqe.equation/1"
TAG_PREFIX = "eqe:v1:"
LEGACY_TAG_PREFIX = "meq:"
META_NS_PREFIX = "urn:eqe:equation:v1:"
LEGACY_STORE_NS = "urn:openmath:eq:1"
TOKEN_PREFIX = "eqe:p1:"
EQE_JSON_FORMAT = "eqe-json/1"
METRICS_FORMAT = "eqe-metrics/1"

EMU_PER_PT = 12700.0
EMU_PER_INCH = 914400

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_SHORT_ID_RE = re.compile(r"^eq_[0-9A-HJKMNP-TV-Z]{12}$")
EQPIC_SCHEMA = "formularly.equation.picture/1"
EQPIC_FORMAT = "formularly-equation"
_ID_PATTERN = r"(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}|eq_[0-9A-HJKMNP-TV-Z]{12})"
_ALT_REF_RE = re.compile(r"\[?eqe:v1:(" + _ID_PATTERN + r")(?:#r(\d+))?\]?")
_LEGACY_ALT_RE = re.compile(r"\[?meq:(" + _ID_PATTERN + r")(?:#r(\d+))?\]?")
_TAG_ID_RE = re.compile(r"^(?:eqe:v1:|meq:|eqe:)(" + _ID_PATTERN + r")$")
_NATIVE_ALT_RE = re.compile(r"Formularly\s+equation\s+(" + _ID_PATTERN + r")(?:\s+rev\s+(\d+))?", re.IGNORECASE)
_MARKER_ID_RE = re.compile(r"formularly:(?:eq:|(?://)?equation/)(" + _ID_PATTERN + r")")


class PayloadError(ValueError):
    """Raised when a payload or carrier cannot be read or validated."""


def utcnow() -> str:
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def new_equation_id() -> str:
    """A fresh ``eq_`` id with 12 Crockford base32 characters (60 bits)."""
    return "eq_" + "".join(secrets.choice(ID_ALPHABET) for _ in range(12))


def round_half_up(value: Any) -> int:
    """Round to the nearest integer, halves away from zero (matches JS/eqpic)."""
    v = float(value)
    if v >= 0:
        return int(math.floor(v + 0.5))
    return -int(math.floor(-v + 0.5))


def is_canonical_equation_id(value: Any) -> bool:
    """True for the canonical form: ``eq_`` plus 12 Crockford base32 characters."""
    return isinstance(value, str) and bool(_SHORT_ID_RE.match(value))


def is_valid_equation_id(value: Any) -> bool:
    """Canonical ids and legacy UUID ids written by earlier add-in builds."""
    if not isinstance(value, str):
        return False
    return bool(_SHORT_ID_RE.match(value) or _UUID_RE.match(value))


def require_equation_id(value: Any) -> str:
    if not is_valid_equation_id(value):
        raise PayloadError(f"invalid equation id: {value!r}")
    return value


def tag_for_id(eq_id: str) -> str:
    require_equation_id(eq_id)
    return TAG_PREFIX + eq_id


def id_from_tag(tag: Any) -> Optional[str]:
    """Read an identity tag in the canonical ``eqe:v1:`` or legacy ``meq:`` form."""
    if not isinstance(tag, str):
        return None
    m = _TAG_ID_RE.match(tag.strip())
    return m.group(1) if m else None


def bookmark_name(eq_id: str, *, number: bool = False) -> str:
    """Word bookmark name (<= 40 chars, starts with a letter, safe characters)."""
    require_equation_id(eq_id)
    core = eq_id.replace("eq_", "").replace("-", "")
    prefix = "meqnum_" if number else "meq_eq_"
    return (prefix + core)[:40]


def canonical_json(obj: Any) -> str:
    """Deterministic UTF-8 JSON: sorted keys, no insignificant whitespace."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def ast_sha256(ast: Any) -> str:
    return hashlib.sha256(canonical_json(ast).encode("utf-8")).hexdigest()


def _as_float(value: Any, name: str) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise PayloadError(f"{name} must be a number, got {value!r}") from exc
    if out != out or out in (float("inf"), float("-inf")):
        raise PayloadError(f"{name} must be finite")
    return out


@dataclass(frozen=True)
class Metrics:
    """Rendered geometry used to anchor the picture in Word.

    ``baseline_pt`` is the distance from the bottom edge of the picture up to
    the equation's baseline (the value recorded in the picture's baseline
    record).  Word places the bottom edge of an inline picture on the text
    baseline, so the run is lowered by that amount: ``w:position`` equals
    ``-round(baseline_pt * 2)`` half-points.
    """

    width_pt: float
    height_pt: float
    baseline_pt: float = 0.0
    font_size_pt: float = 12.0
    dpi: int = 300

    def __post_init__(self) -> None:
        w = _as_float(self.width_pt, "width_pt")
        h = _as_float(self.height_pt, "height_pt")
        b = _as_float(self.baseline_pt, "baseline_pt")
        fs = _as_float(self.font_size_pt, "font_size_pt")
        if w <= 0 or h <= 0:
            raise PayloadError("rendered width and height must be positive")
        if b < 0:
            raise PayloadError("baseline must not be negative")
        if b > h + 1e-6:
            raise PayloadError("baseline cannot exceed the picture height")
        if fs <= 0:
            raise PayloadError("font size must be positive")
        dpi = int(self.dpi)
        if dpi <= 0:
            raise PayloadError("dpi must be positive")

    @property
    def width_emu(self) -> int:
        return round_half_up(self.width_pt * EMU_PER_PT)

    @property
    def height_emu(self) -> int:
        return round_half_up(self.height_pt * EMU_PER_PT)

    @property
    def width_twips(self) -> int:
        return round_half_up(self.width_pt * 20)

    @property
    def height_twips(self) -> int:
        return round_half_up(self.height_pt * 20)

    @property
    def position_half_points(self) -> int:
        """Signed ``w:position`` value in half-points (negative lowers)."""
        return -round_half_up(self.baseline_pt * 2)

    @property
    def baseline_record_16ths(self) -> int:
        """Distance from the baseline to the bottom edge in 1/16 pt."""
        return round_half_up(self.baseline_pt * 16)

    @property
    def baseline_from_top_pt(self) -> float:
        return round(float(self.height_pt) - float(self.baseline_pt), 4)

    @property
    def depth_pt(self) -> float:
        return self.baseline_pt

    def to_dict(self) -> Dict[str, Any]:
        return {
            "width_pt": round(float(self.width_pt), 4),
            "height_pt": round(float(self.height_pt), 4),
            "baseline_pt": round(float(self.baseline_pt), 4),
            "font_size_pt": round(float(self.font_size_pt), 4),
            "dpi": int(self.dpi),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "Metrics":
        if isinstance(data, Metrics):
            return data
        if not isinstance(data, dict):
            raise PayloadError("metrics must be an object")
        # Accept the renderer's names as aliases used by other components.
        width = data.get("width_pt", data.get("width"))
        height = data.get("height_pt", data.get("height"))
        baseline = data.get(
            "baseline_pt",
            data.get("baseline", data.get("depth_pt", data.get("depth", 0.0))),
        )
        return cls(
            width_pt=width,
            height_pt=height,
            baseline_pt=baseline,
            font_size_pt=data.get("font_size_pt", data.get("fontSizePt", 12.0)),
            dpi=data.get("dpi", 300),
        )


@dataclass
class EquationPayload:
    """One Formularly equation object: lossless AST plus presentation metadata."""

    id: str = field(default_factory=new_equation_id)
    rev: int = 1
    ast: Dict[str, Any] = field(default_factory=dict)
    latex: str = ""
    display: bool = False
    language: str = ""
    source: str = "editor"
    origin: str = "editor"
    host: str = "word"
    updated_at: str = ""
    metrics: Optional[Metrics] = None
    sha256: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require_equation_id(self.id)
        if not isinstance(self.ast, dict):
            raise PayloadError("ast must be a JSON object")
        try:
            self.rev = int(self.rev)
        except (TypeError, ValueError) as exc:
            raise PayloadError("rev must be an integer") from exc
        if self.rev < 1:
            raise PayloadError("rev must be at least 1")
        self.display = bool(self.display)
        if isinstance(self.metrics, dict):
            self.metrics = Metrics.from_dict(self.metrics)
        if not self.updated_at:
            self.updated_at = utcnow()
        if not self.sha256:
            self.sha256 = ast_sha256(self.ast)

    @property
    def kind(self) -> str:
        return "display" if self.display else "inline"

    @property
    def namespace(self) -> str:
        return META_NS_PREFIX + self.id

    @property
    def tag(self) -> str:
        return TAG_PREFIX + self.id

    def computed_sha256(self) -> str:
        return ast_sha256(self.ast)

    def verify(self) -> bool:
        """True when the stored content hash matches the AST."""
        return not self.sha256 or self.sha256 == self.computed_sha256()

    def with_revision(self, rev: Optional[int] = None, **changes: Any) -> "EquationPayload":
        data = self.to_dict()
        data.pop("sha256", None)
        data.update(changes)
        data["rev"] = int(rev) if rev is not None else self.rev + 1
        data["updatedAt"] = utcnow()
        return EquationPayload.from_dict(data)

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "format": PAYLOAD_FORMAT,
            "id": self.id,
            "rev": int(self.rev),
            "ast": copy.deepcopy(self.ast),
            "latex": self.latex or "",
            "display": bool(self.display),
            "language": self.language or "",
            "source": self.source or "editor",
            "origin": self.origin or "editor",
            "host": self.host or "word",
            "updatedAt": self.updated_at or utcnow(),
            "sha256": self.computed_sha256(),
        }
        if self.metrics is not None:
            data["metrics"] = self.metrics.to_dict()
        if self.extra:
            data["extra"] = copy.deepcopy(self.extra)
        return data

    def to_json(self) -> str:
        return canonical_json(self.to_dict())

    @classmethod
    def from_dict(cls, data: Any) -> "EquationPayload":
        if isinstance(data, EquationPayload):
            return data
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError as exc:
                raise PayloadError(f"payload is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise PayloadError("payload must be a JSON object")
        # Unwrap common envelopes produced by the editor or transport layers.
        for key in ("payload", "equation", "eqe"):
            inner = data.get(key)
            if isinstance(inner, dict) and ("ast" in inner or "id" in inner):
                if not any(field in inner for field in ("id", "rev", "revision", "display", "kind")):
                    inner = dict(inner)
                    for inherited in ("id", "rev", "revision", "display", "kind"):
                        if inherited in data and inherited not in inner:
                            inner[inherited] = data[inherited]
                data = inner
                break
        if data.get("schema") == EQPIC_SCHEMA or data.get("format") == EQPIC_FORMAT:
            return cls._from_eqpic_dict(data)
        ast = data.get("ast")
        if isinstance(ast, str):
            try:
                ast = json.loads(ast)
            except json.JSONDecodeError as exc:
                raise PayloadError(f"ast is not valid JSON: {exc}") from exc
        if ast is None:
            raise PayloadError("payload is missing the ast field")
        if not isinstance(ast, dict):
            raise PayloadError("ast must be a JSON object")
        eq_id = data.get("id")
        if not eq_id:
            raise PayloadError("payload is missing the id field")
        display = data.get("display")
        if display is None:
            display = data.get("kind", "inline") == "display"
        metrics_raw = data.get("metrics") or data.get("render")
        metrics = Metrics.from_dict(metrics_raw) if metrics_raw else None
        known = {
            "format", "version", "id", "rev", "revision", "ast", "latex", "display",
            "kind", "language", "alt", "alt_text", "source", "origin", "host",
            "updatedAt", "updated_at", "metrics", "render", "sha256", "ommlSha256",
            "extra",
        }
        extra = dict(data.get("extra") or {})
        for key, value in data.items():
            if key not in known and value is not None:
                extra.setdefault(key, value)
        payload = cls(
            id=eq_id,
            rev=data.get("rev", data.get("revision", 1)),
            ast=ast,
            latex=str(data.get("latex") or ""),
            display=bool(display),
            language=str(data.get("language") or data.get("alt") or data.get("alt_text") or ""),
            source=str(data.get("source") or "editor"),
            origin=str(data.get("origin") or data.get("source") or "editor"),
            host=str(data.get("host") or "word"),
            updated_at=str(data.get("updatedAt") or data.get("updated_at") or ""),
            metrics=metrics,
            sha256=str(data.get("sha256") or ""),
            extra=extra,
        )
        if payload.sha256 and not payload.verify():
            raise PayloadError("payload sha256 does not match the AST")
        return payload

    @classmethod
    def _from_eqpic_dict(cls, data: Dict[str, Any]) -> "EquationPayload":
        """Read the picture payload schema emitted by the picture renderer."""
        ast = data.get("ast")
        if ast is None:
            raise PayloadError("picture payload is missing the ast field")
        if not isinstance(ast, dict):
            raise PayloadError("ast must be a JSON object")
        render = data.get("render") or {}
        metrics = None
        if isinstance(render, dict) and render.get("width_pt") and render.get("height_pt"):
            metrics = Metrics(
                width_pt=render["width_pt"],
                height_pt=render["height_pt"],
                baseline_pt=render.get("depth_pt", 0.0),
                font_size_pt=render.get("font_size_pt", 12.0),
                dpi=render.get("dpi", 300),
            )
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        language = str(
            metadata.get("alt") or metadata.get("description") or metadata.get("title") or ""
        )
        extra = dict(data.get("extra") or {})
        for key, value in data.items():
            if key in ("format", "version", "schema", "id", "rev", "kind", "source",
                       "latex", "ast", "created", "updated", "extra") or value is None:
                continue
            extra.setdefault(key, copy.deepcopy(value))
        extra.setdefault("picture_schema", data.get("schema"))
        if data.get("created"):
            extra.setdefault("created", data.get("created"))
        if data.get("ast_sha256"):
            extra.setdefault("ast_sha256", data.get("ast_sha256"))
        return cls(
            id=str(data.get("id") or ""),
            rev=data.get("rev", 1),
            ast=ast,
            latex=str(data.get("latex") or ""),
            display=str(data.get("kind") or "inline") == "display",
            language=language,
            source=str(data.get("source") or "editor"),
            origin=str(data.get("source") or "editor"),
            host=str((data.get("metadata") or {}).get("host") or "word") if isinstance(data.get("metadata"), dict) else "word",
            updated_at=str(data.get("updated") or ""),
            metrics=metrics,
            sha256="",
            extra=extra,
        )

    def to_canonical_payload(self) -> Dict[str, Any]:
        """Return the canonical ``formularly-equation`` version 1 record.

        Fields that the automation record does not model directly (style,
        numbering, metadata, assets, unknown top-level keys) are preserved in
        ``extra`` and carried back.  Hashes and the derived render integers are
        recomputed with the canonical object model so the result validates in
        every host.
        """
        try:
            from ..formularly_object.model import EquationObject, derive_render
        except Exception:  # pragma: no cover - package remains usable standalone
            EquationObject = None  # type: ignore[assignment]
            derive_render = None  # type: ignore[assignment]
        extra = self.extra if isinstance(self.extra, dict) else {}
        updated = self.updated_at or utcnow()
        created = str(extra.get("created") or updated)
        allowed_sources = {"editor", "word", "powerpoint", "import", "legacy-omml", "clipboard", "orphan"}
        source = self.source if self.source in allowed_sources else "editor"
        raw: Dict[str, Any] = {
            "format": NATIVE_PAYLOAD_FORMAT,
            "version": NATIVE_PAYLOAD_VERSION,
            "id": self.id,
            "rev": int(self.rev),
            "kind": "display" if self.display else "inline",
            "source": source,
            "created": created,
            "updated": updated,
            "ast": copy.deepcopy(self.ast),
            "latex": self.latex or "",
        }
        style = extra.get("style")
        if isinstance(style, dict) and style:
            raw["style"] = copy.deepcopy(style)
        if extra.get("numbering") is not None:
            raw["numbering"] = copy.deepcopy(extra.get("numbering"))
        render = extra.get("render")
        if isinstance(render, dict) and render:
            raw["render"] = copy.deepcopy(render)
            if self.metrics is not None:
                raw["render"].update({
                    "width_pt": self.metrics.width_pt,
                    "height_pt": self.metrics.height_pt,
                    "depth_pt": self.metrics.baseline_pt,
                    "font_size_pt": self.metrics.font_size_pt,
                    "dpi": int(self.metrics.dpi),
                })
        elif self.metrics is not None and derive_render is not None:
            raw["render"] = derive_render(
                self.metrics.width_pt, self.metrics.height_pt, self.metrics.baseline_pt,
                font_size_pt=self.metrics.font_size_pt, dpi=self.metrics.dpi,
            )
        metadata = extra.get("metadata")
        had_metadata = isinstance(metadata, dict) and bool(metadata)
        metadata = dict(metadata) if isinstance(metadata, dict) else {}
        if self.language and not had_metadata and "alt" not in metadata:
            metadata["alt"] = self.language
        if metadata:
            raw["metadata"] = metadata
        assets = extra.get("assets")
        if isinstance(assets, dict) and assets:
            raw["assets"] = copy.deepcopy(assets)
        handled = {
            "style", "numbering", "render", "metadata", "assets", "created",
            "hashes", "picture_schema", "ast_sha256", "picture_sha256",
        }
        passthrough = {
            key: copy.deepcopy(value) for key, value in extra.items()
            if key not in handled and key not in raw
        }
        if passthrough:
            raw["extra"] = passthrough
        if EquationObject is not None:
            obj = EquationObject.from_payload(raw)
            obj.stamp()
            return obj.to_payload()
        return raw

    @classmethod
    def from_json(cls, text: Any) -> "EquationPayload":
        return cls.from_dict(text)

    @classmethod
    def new(cls, ast: Dict[str, Any], *, latex: str = "", display: bool = False,
            language: str = "", metrics: Optional[Metrics] = None,
            id: Optional[str] = None, **kwargs: Any) -> "EquationPayload":
        return cls(
            id=id or new_equation_id(),
            ast=ast,
            latex=latex,
            display=display,
            language=language,
            metrics=metrics,
            **kwargs,
        )


# ---------------------------------------------------------------------------
# Custom XML part (<eqe:equation>) and legacy document store (<meq:equations>)
# ---------------------------------------------------------------------------

def _attr(value: Any) -> str:
    return '"' + _xml_escape(str(value), {'"': "&quot;", "'": "&apos;"}) + '"'


def build_meta_xml(payload: EquationPayload) -> str:
    """Serialise the record as the ``customXml`` part Word stores beside the picture."""
    p = payload
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<eqe:equation xmlns:eqe={_attr(p.namespace)}'
        f" id={_attr(p.id)} rev={_attr(p.rev)} schema={_attr(SCHEMA_URI)}"
        f" host={_attr(p.host or 'word')} display={_attr('true' if p.display else 'false')}"
        f" source={_attr(p.source or 'editor')} origin={_attr(p.origin or 'editor')}"
        f" updatedAt={_attr(p.updated_at)}>",
        f'<eqe:ast format={_attr(EQE_JSON_FORMAT)}>{_xml_escape(canonical_json(p.ast))}</eqe:ast>',
    ]
    if p.latex:
        parts.append(f"<eqe:latex>{_xml_escape(p.latex)}</eqe:latex>")
    if p.language:
        parts.append(f"<eqe:language>{_xml_escape(p.language)}</eqe:language>")
    if p.metrics is not None:
        parts.append(
            f'<eqe:metrics format={_attr(METRICS_FORMAT)}>{_xml_escape(canonical_json(p.metrics.to_dict()))}</eqe:metrics>'
        )
    if p.extra:
        parts.append(f'<eqe:extra format="eqe-json/1">{_xml_escape(canonical_json(p.extra))}</eqe:extra>')
    parts.append(f"<eqe:sha256>{_xml_escape(p.computed_sha256())}</eqe:sha256>")
    try:
        canonical = p.to_canonical_payload()
    except Exception:
        canonical = None
    if canonical:
        parts.append(
            f'<eqe:payload format="formularly-equation/1">{_xml_escape(canonical_json(canonical))}</eqe:payload>'
        )
    parts.append("</eqe:equation>")
    return "".join(parts)


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _find_local(el: ET.Element, name: str) -> Optional[ET.Element]:
    for child in list(el):
        if _local(child.tag) == name:
            return child
    return None


def _findall_local(el: ET.Element, name: str) -> List[ET.Element]:
    return [c for c in list(el) if _local(c.tag) == name]


def _attr_local(el: ET.Element, name: str, default: Optional[str] = None) -> Optional[str]:
    for key, value in el.attrib.items():
        if _local(key) == name:
            return value
    return default


def _text(el: Optional[ET.Element]) -> str:
    if el is None:
        return ""
    return "".join(el.itertext()).strip()


def _parse_xml(text: Any) -> ET.Element:
    if isinstance(text, (bytes, bytearray)):
        data = bytes(text)
    else:
        data = str(text).encode("utf-8")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise PayloadError(f"invalid XML: {exc}") from exc


def parse_meta_xml(xml: Any, *, eq_id: Optional[str] = None) -> EquationPayload:
    """Parse a per-equation ``<eqe:equation>`` part.

    Also accepts the document-wide ``<equations>`` store written by older
    builds; when it holds several records, ``eq_id`` selects one.
    """
    root = _parse_xml(xml)
    name = _local(root.tag)
    if name == "equations":
        records = parse_store_xml(xml)
        if eq_id:
            for rec in records:
                if rec.id == eq_id:
                    return rec
            raise PayloadError(f"equation {eq_id} is not in the customXml store")
        if not records:
            raise PayloadError("customXml store holds no equations")
        return records[0]
    if name != "equation":
        raise PayloadError(f"unexpected metadata root <{name}>")
    payload_text = _text(_find_local(root, "payload"))
    if payload_text:
        try:
            payload = EquationPayload.from_dict(payload_text)
        except PayloadError:
            payload = None
        if payload is not None and payload.ast:
            attr_id = _attr_local(root, "id")
            if attr_id and attr_id != payload.id and is_valid_equation_id(attr_id):
                payload.id = attr_id
            attr_rev = _attr_local(root, "rev")
            if attr_rev:
                try:
                    payload.rev = max(1, int(attr_rev))
                except ValueError:
                    pass
            return payload
    ident = _attr_local(root, "id") or ""
    ns = ""
    if isinstance(root.tag, str) and root.tag.startswith("{"):
        ns = root.tag[1:].split("}", 1)[0]
    if not ident and ns.startswith(META_NS_PREFIX):
        ident = ns[len(META_NS_PREFIX):]
    if not ident:
        raise PayloadError("metadata part has no equation id")
    ast_text = _text(_find_local(root, "ast"))
    if not ast_text:
        raise PayloadError("metadata part has no ast element")
    try:
        ast = json.loads(ast_text)
    except json.JSONDecodeError as exc:
        raise PayloadError(f"metadata ast is not valid JSON: {exc}") from exc
    latex = _text(_find_local(root, "latex"))
    language = _text(_find_local(root, "language"))
    metrics_text = _text(_find_local(root, "metrics"))
    metrics = None
    if metrics_text:
        try:
            metrics = Metrics.from_dict(json.loads(metrics_text))
        except json.JSONDecodeError as exc:
            raise PayloadError(f"metadata metrics is not valid JSON: {exc}") from exc
    extra_text = _text(_find_local(root, "extra"))
    extra: Dict[str, Any] = {}
    if extra_text:
        try:
            loaded = json.loads(extra_text)
            if isinstance(loaded, dict):
                extra = loaded
        except json.JSONDecodeError:
            extra = {}
    display_attr = (_attr_local(root, "display") or "").lower()
    kind_attr = (_attr_local(root, "kind") or "").lower()
    display = display_attr == "true" if display_attr else kind_attr == "display"
    sha = _text(_find_local(root, "sha256")) or _text(_find_local(root, "ommlSha256"))
    payload = EquationPayload(
        id=ident,
        rev=int(_attr_local(root, "rev") or 1),
        ast=ast,
        latex=latex,
        display=display,
        language=language,
        source=_attr_local(root, "source") or _attr_local(root, "origin") or "editor",
        origin=_attr_local(root, "origin") or _attr_local(root, "source") or "editor",
        host=_attr_local(root, "host") or "word",
        updated_at=_attr_local(root, "updatedAt") or _attr_local(root, "updated_at") or "",
        metrics=metrics,
        sha256=sha,
        extra=extra,
    )
    return payload


def parse_store_xml(xml: Any) -> List[EquationPayload]:
    """Read the document-wide ``urn:openmath:eq:1`` customXml store."""
    root = _parse_xml(xml)
    if _local(root.tag) != "equations":
        raise PayloadError("store root is not <equations>")
    out: List[EquationPayload] = []
    for eq in _findall_local(root, "equation"):
        payload_text = _text(_find_local(eq, "payload"))
        if payload_text:
            try:
                out.append(EquationPayload.from_dict(payload_text))
                continue
            except PayloadError:
                pass
        ident = _attr_local(eq, "id") or ""
        ast_text = _text(_find_local(eq, "ast"))
        if not ident or not ast_text:
            continue
        try:
            ast = json.loads(ast_text)
        except json.JSONDecodeError:
            continue
        metrics = None
        assets_text = _text(_find_local(eq, "assets"))
        if assets_text:
            try:
                assets = json.loads(assets_text)
                if isinstance(assets, dict) and assets.get("width_emu") and assets.get("height_emu"):
                    metrics = Metrics(
                        width_pt=float(assets["width_emu"]) / EMU_PER_PT,
                        height_pt=float(assets["height_emu"]) / EMU_PER_PT,
                        baseline_pt=float(assets.get("baseline_pt", 0.0) or 0.0),
                    )
            except (json.JSONDecodeError, PayloadError):
                metrics = None
        try:
            out.append(
                EquationPayload(
                    id=ident,
                    rev=int(_attr_local(eq, "rev") or 1),
                    ast=ast,
                    latex=_text(_find_local(eq, "latex")),
                    display=(_attr_local(eq, "kind") or "inline") == "display",
                    source=_attr_local(eq, "source") or "editor",
                    origin=_attr_local(eq, "source") or "editor",
                    updated_at=_attr_local(eq, "updated") or "",
                    metrics=metrics,
                )
            )
        except PayloadError:
            continue
    return out


# ---------------------------------------------------------------------------
# Alternative text and identity anchors
# ---------------------------------------------------------------------------

def _clean_line(text: str, limit: int) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) > limit:
        cleaned = cleaned[: max(1, limit - 1)].rstrip() + "\u2026"
    return cleaned


def build_alt_text(payload: EquationPayload, *, max_length: int = 220) -> str:
    """Readable alternative text ending in the identity anchor."""
    readable = payload.language or payload.latex or "Formularly equation"
    suffix = f" [eqe:v1:{payload.id}#r{payload.rev}]"
    room = max(24, max_length - len(suffix))
    return _clean_line(readable, room) + suffix


@dataclass(frozen=True)
class AltTextRef:
    id: str
    rev: Optional[int] = None
    legacy: bool = False
    text: str = ""


def parse_alt_text(value: Any) -> Optional[AltTextRef]:
    """Extract the identity anchor from alternative text, if present."""
    if not isinstance(value, str) or not value:
        return None
    m = _ALT_REF_RE.search(value)
    if m:
        rev = int(m.group(2)) if m.group(2) else None
        return AltTextRef(id=m.group(1), rev=rev, legacy=False, text=value[: m.start()].strip())
    m = _LEGACY_ALT_RE.search(value)
    if m:
        rev = int(m.group(2)) if m.group(2) else None
        return AltTextRef(id=m.group(1), rev=rev, legacy=True, text=value[: m.start()].strip())
    m = _NATIVE_ALT_RE.search(value)
    if m:
        rev = int(m.group(2)) if m.group(2) else None
        return AltTextRef(id=m.group(1), rev=rev, legacy=False, text=value[: m.start()].strip())
    m = _MARKER_ID_RE.search(value)
    if m:
        return AltTextRef(id=m.group(1), rev=None, legacy=False, text="")
    return None


def payload_identity(payload: EquationPayload) -> str:
    return f"{TAG_PREFIX}{payload.id}#r{payload.rev}"


# ---------------------------------------------------------------------------
# Compact transport token
# ---------------------------------------------------------------------------

def encode_payload_token(payload: EquationPayload) -> str:
    raw = canonical_json(payload.to_dict()).encode("utf-8")
    packed = zlib.compress(raw, 9)
    return TOKEN_PREFIX + base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")


_TOKEN_SEARCH_RE = re.compile(r"eqe:p1:[A-Za-z0-9_\-]+")


def find_payload_token(text: Any) -> Optional[str]:
    """Find the first compact payload token inside free text."""
    if not isinstance(text, str):
        return None
    m = _TOKEN_SEARCH_RE.search(text)
    return m.group(0) if m else None


def decode_payload_token(token: str) -> EquationPayload:
    if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX):
        raise PayloadError("not a Formularly payload token")
    body = token[len(TOKEN_PREFIX):]
    padding = "=" * ((4 - len(body) % 4) % 4)
    try:
        raw = zlib.decompress(base64.urlsafe_b64decode(body + padding))
    except (binascii.Error, zlib.error) as exc:
        raise PayloadError(f"damaged payload token: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PayloadError(f"payload token does not hold JSON: {exc}") from exc
    return EquationPayload.from_dict(data)


# ---------------------------------------------------------------------------
# Picture payloads: PNG text chunks and SVG metadata
# ---------------------------------------------------------------------------

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PAYLOAD_KEYWORDS = ("formularly.equation", "formularly", "formularly-eqe", "eqe", "equation")


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def iter_png_chunks(data: bytes) -> List[Tuple[bytes, bytes]]:
    if not data.startswith(_PNG_SIGNATURE):
        raise PayloadError("not a PNG image")
    chunks: List[Tuple[bytes, bytes]] = []
    offset = len(_PNG_SIGNATURE)
    while offset + 8 <= len(data):
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        kind = data[offset + 4 : offset + 8]
        start = offset + 8
        end = start + length
        if end + 4 > len(data):
            raise PayloadError("truncated PNG chunk")
        chunks.append((kind, data[start:end]))
        offset = end + 4
        if kind == b"IEND":
            break
    return chunks


def png_text_chunks(data: bytes) -> Dict[str, str]:
    """Return the textual metadata chunks of a PNG keyed by keyword."""
    out: Dict[str, str] = {}
    for kind, chunk in iter_png_chunks(data):
        try:
            if kind == b"tEXt":
                key, _, raw = chunk.partition(b"\x00")
                out[key.decode("latin-1")] = raw.decode("utf-8", "replace")
            elif kind == b"zTXt":
                key, _, rest = chunk.partition(b"\x00")
                if len(rest) < 2:
                    continue
                method = rest[0:1]
                payload = rest[1:]
                if method == b"\x00":
                    out[key.decode("latin-1")] = zlib.decompress(payload).decode("utf-8", "replace")
            elif kind == b"iTXt":
                key, _, rest = chunk.partition(b"\x00")
                if len(rest) < 2:
                    continue
                comp_flag = rest[0]
                comp_method = rest[1]
                rest = rest[2:]
                _lang, _, rest = rest.partition(b"\x00")
                _translated, _, text = rest.partition(b"\x00")
                if comp_flag == 1 and comp_method == 0:
                    text = zlib.decompress(text)
                out[key.decode("latin-1")] = text.decode("utf-8", "replace")
        except (zlib.error, UnicodeDecodeError):
            continue
    return out


def embed_png_payload(png: bytes, payload: EquationPayload, *, keyword: str = "formularly.equation") -> bytes:
    """Return a PNG with the payload stored in a UTF-8 ``iTXt`` chunk."""
    chunks = iter_png_chunks(png)
    text = canonical_json(payload.to_dict()).encode("utf-8")
    data = keyword.encode("latin-1") + b"\x00" + b"\x00\x00" + b"\x00" + b"\x00" + text
    new_chunk = _png_chunk(b"iTXt", data)
    out = bytearray(_PNG_SIGNATURE)
    inserted = False
    for kind, chunk in chunks:
        if kind == b"iTXt":
            key = chunk.partition(b"\x00")[0]
            if key.decode("latin-1", "replace") == keyword:
                continue
        if kind == b"IEND" and not inserted:
            out += new_chunk
            inserted = True
        out += struct.pack(">I", len(chunk)) + kind + chunk + struct.pack(
            ">I", zlib.crc32(kind + chunk) & 0xFFFFFFFF
        )
    if not inserted:
        out += new_chunk
    return bytes(out)


def _payload_from_json_text(text: str, *, eq_id: Optional[str] = None) -> Optional[EquationPayload]:
    text = (text or "").strip()
    if not text:
        return None
    if text.startswith(TOKEN_PREFIX):
        try:
            return decode_payload_token(text)
        except PayloadError:
            return None
    if not (text.startswith("{") or text.startswith("<")):
        return None
    if text.startswith("<"):
        try:
            root = _parse_xml(text)
        except PayloadError:
            return None
        if _local(root.tag) == "equation":
            try:
                return parse_meta_xml(text)
            except PayloadError:
                return None
        return None
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    candidate: Any = obj
    for key in ("eqe", "payload", "equation", "formularly"):
        if isinstance(obj.get(key), dict) and ("ast" in obj[key] or "id" in obj[key]):
            candidate = obj[key]
            break
    if not isinstance(candidate, dict) or "ast" not in candidate:
        return None
    if "id" not in candidate:
        if eq_id:
            candidate = dict(candidate, id=eq_id)
        else:
            return None
    try:
        return EquationPayload.from_dict(candidate)
    except PayloadError:
        return None


def extract_png_payload(data: bytes, *, eq_id: Optional[str] = None) -> Optional[EquationPayload]:
    try:
        chunks = png_text_chunks(data)
    except PayloadError:
        return None
    ordered = [k for k in chunks if k.lower() in _PAYLOAD_KEYWORDS]
    ordered += [k for k in chunks if k not in ordered]
    for key in ordered:
        payload = _payload_from_json_text(chunks[key], eq_id=eq_id)
        if payload is not None:
            return payload
    return None


_SVG_META_RE = re.compile(
    r"<metadata\b[^>]*\bid\s*=\s*[\"']formularly-(?:equation|eqe)[\"'][^>]*>(.*?)</metadata>",
    re.IGNORECASE | re.DOTALL,
)
_SVG_COMMENT_RE = re.compile(r"<!--\s*(?:eqe|formularly)\s*:\s*(\{.*?\})\s*-->", re.DOTALL | re.IGNORECASE)


def _xml_unescape_text(text: str) -> str:
    return (
        text.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&amp;", "&")
    )


def extract_svg_payload(data: bytes, *, eq_id: Optional[str] = None) -> Optional[EquationPayload]:
    text = data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else str(data)
    candidates: List[str] = []
    for m in _SVG_META_RE.finditer(text):
        candidates.append(_xml_unescape_text(m.group(1)))
    for m in _SVG_COMMENT_RE.finditer(text):
        candidates.append(m.group(1))
    try:
        root = _parse_xml(text)
        for meta in root.iter():
            if _local(meta.tag) == "metadata":
                candidates.append("".join(meta.itertext()))
        for key, value in root.attrib.items():
            if _local(key) in ("data-eqe", "data-formularly"):
                candidates.append(value)
    except PayloadError:
        pass
    for candidate in candidates:
        payload = _payload_from_json_text(candidate, eq_id=eq_id)
        if payload is not None:
            return payload
    return None


def embed_svg_payload(svg: bytes, payload: EquationPayload, *, metadata_id: str = "formularly-eqe") -> bytes:
    """Return an SVG with the payload stored in a ``<metadata>`` element.

    Only a metadata element with the same id is replaced; metadata written by
    another producer (for example the picture renderer's
    ``formularly-equation`` element) is left untouched beside it.
    """
    text = svg.decode("utf-8", "replace") if isinstance(svg, (bytes, bytearray)) else str(svg)
    body = canonical_json(payload.to_dict())
    element = (
        f'<metadata id="{metadata_id}" data-format="{EQE_JSON_FORMAT}">'
        f"{_xml_escape(body)}</metadata>"
    )
    own_re = re.compile(
        r"<metadata\b[^>]*\bid\s*=\s*[\"']" + re.escape(metadata_id) + r"[\"'][^>]*>(.*?)</metadata>",
        re.IGNORECASE | re.DOTALL,
    )
    if own_re.search(text):
        return own_re.sub(lambda _m: element, text, count=1).encode("utf-8")
    match = re.search(r"<svg\b[^>]*>", text, re.IGNORECASE)
    if not match:
        raise PayloadError("cannot embed metadata: no <svg> root element")
    insert_at = match.end()
    return (text[:insert_at] + "\n  " + element + text[insert_at:]).encode("utf-8")


def extract_picture_payload(data: bytes, *, eq_id: Optional[str] = None) -> Optional[EquationPayload]:
    """Recover the payload from PNG or SVG picture bytes; ``None`` if absent."""
    if not data:
        return None
    if data.startswith(_PNG_SIGNATURE):
        return extract_png_payload(data, eq_id=eq_id)
    head = data[:512].lstrip()
    if head.startswith(b"<svg") or head.startswith(b"<?xml") or b"<svg" in head:
        return extract_svg_payload(data, eq_id=eq_id)
    return None


def payload_from_any(value: Any, *, eq_id: Optional[str] = None) -> EquationPayload:
    """Read a payload from a dict, JSON string, metadata XML, token or picture bytes."""
    if isinstance(value, EquationPayload):
        return value
    if isinstance(value, dict):
        return EquationPayload.from_dict(value)
    if isinstance(value, (bytes, bytearray)):
        payload = extract_picture_payload(bytes(value), eq_id=eq_id)
        if payload is not None:
            return payload
        value = bytes(value).decode("utf-8", "replace")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise PayloadError("empty payload")
        if text.startswith(TOKEN_PREFIX):
            return decode_payload_token(text)
        if text.startswith("<"):
            root = _parse_xml(text)
            name = _local(root.tag)
            if name in ("equation", "equations"):
                return parse_meta_xml(text, eq_id=eq_id)
            raise PayloadError(f"XML root <{name}> is not an equation payload")
        return EquationPayload.from_json(text)
    raise PayloadError(f"unsupported payload value of type {type(value).__name__}")


def coalesce_payload(*sources: Tuple[str, Any], eq_id: Optional[str] = None) -> Optional[EquationPayload]:
    """Return the first readable payload from named ``(carrier, value)`` pairs."""
    errors: List[str] = []
    for name, value in sources:
        if value is None or value == "":
            continue
        try:
            payload = payload_from_any(value, eq_id=eq_id)
        except PayloadError as exc:
            errors.append(f"{name}: {exc}")
            continue
        if payload is not None:
            if eq_id and payload.id != eq_id and is_valid_equation_id(eq_id):
                # A picture payload authored for another id is still usable
                # only when the caller explicitly asks for that id.
                continue
            return payload
    return None
