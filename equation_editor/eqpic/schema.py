"""Canonical Formularly equation picture payload.

A picture payload is the lossless record of one equation as it travels inside a
picture that Formularly drew (an SVG ``<metadata>`` element or a PNG ``iTXt``
chunk).  It carries the editor AST, the presentation metadata, the revision and
the exact rendered measurements, and is sealed with a SHA-256 digest so a
reader can tell an untouched picture from a damaged one.

The canonical JSON encoding (UTF-8, sorted keys, no insignificant whitespace,
no NaN/Infinity) is the single byte representation used for hashing and for
embedding.  All lengths are rounded to four decimal places of a point before
they are written, and the integer conversions (twips, EMU, half-points, the
baseline record in sixteenths of a point) are derived from those rounded
values, so every reader arrives at the same numbers.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

SCHEMA_ID = "formularly.equation.picture/1"
PICTURE_FORMAT = "formularly-equation"
PICTURE_VERSION = 1

EMU_PER_PT = 12700
TWIPS_PER_PT = 20
HALFPOINTS_PER_PT = 2
SIXTEENTHS_PER_PT = 16

PNG_KEYWORD = "formularly.equation"
PNG_METRICS_KEYWORD = "formularly.metrics"
PNG_SOFTWARE_KEYWORD = "Software"
SVG_METADATA_ID = "formularly-equation"

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class PayloadError(ValueError):
    """Raised when a picture payload is malformed, inconsistent or altered."""


def new_equation_id() -> str:
    """Stable, URL-safe, 12-char id: ``eq_`` + 60 bits of entropy."""
    return "eq_" + "".join(secrets.choice(_ALPHABET) for _ in range(12))


def round_half_up(value: float) -> int:
    """Round to nearest integer, halves away from zero (same as JavaScript)."""
    value = float(value)
    if value >= 0:
        return int(math.floor(value + 0.5))
    return -int(math.floor(-value + 0.5))


def round_metric(value: float, digits: int = 4) -> float:
    """Round a measurement half-up and normalise negative zero.

    Half-up rounding (the same as JavaScript's ``Math.round`` for positive
    numbers) keeps Python and browser exports byte-identical.
    """
    value = float(value)
    factor = 10 ** digits
    sign = -1.0 if value < 0 else 1.0
    v = math.floor(abs(value) * factor + 0.5) / factor * sign
    if v == 0:
        return 0.0
    return v


def _canonical_number(value: int | float) -> str:
    """Format a JSON number identically in Python and JavaScript.

    Integral values lose the trailing ``.0`` and fractions are written with
    up to twelve decimal places and no trailing zeros, matching
    ``Number.prototype.toFixed(12)`` in a browser.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if not math.isfinite(float(value)):
        raise ValueError("canonical JSON does not allow NaN or Infinity")
    if value == 0:
        return "0"
    text = f"{float(value):.12f}".rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def canonical_json(obj: Any) -> str:
    """Canonical JSON text: sorted keys, compact separators, shared numbers."""
    if obj is None:
        return "null"
    if obj is True:
        return "true"
    if obj is False:
        return "false"
    if isinstance(obj, (int, float)):
        return _canonical_number(obj)
    if isinstance(obj, str):
        return json.dumps(obj, ensure_ascii=False)
    if isinstance(obj, (list, tuple)):
        return "[" + ",".join(canonical_json(v) for v in obj) + "]"
    if isinstance(obj, dict):
        parts = []
        for key in sorted(obj.keys()):
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be strings")
            parts.append(json.dumps(key, ensure_ascii=False) + ":" + canonical_json(obj[key]))
        return "{" + ",".join(parts) + "}"
    raise TypeError(f"value of type {type(obj).__name__} is not JSON serialisable")


def canonical_json_bytes(obj: Any) -> bytes:
    return canonical_json(obj).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_ast_hash(ast: Optional[Dict[str, Any]]) -> str:
    """SHA-256 over the canonical AST (empty string when there is no AST)."""
    if ast is None:
        return ""
    return sha256_hex(canonical_json_bytes(ast))


def compute_payload_hash(payload: Dict[str, Any]) -> str:
    """SHA-256 over the canonical payload with the ``sha256`` field removed."""
    body = {k: v for k, v in payload.items() if k != "sha256"}
    return sha256_hex(canonical_json_bytes(body))


def _require_number(render: Dict[str, Any], key: str) -> float:
    value = render.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PayloadError(f"render.{key} must be a number")
    if not math.isfinite(float(value)):
        raise PayloadError(f"render.{key} must be finite")
    return float(value)


def _require_int(render: Dict[str, Any], key: str) -> int:
    value = render.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise PayloadError(f"render.{key} must be an integer")
    return value


@dataclass
class RenderMetrics:
    """Rendered geometry of one equation picture.

    ``depth_pt`` is the part below the maths baseline (the amount Word lowers
    an inline run by, and the value of the MTEF baseline record divided by
    16).  ``baseline_from_top_pt`` is the distance from the top edge down to
    the baseline, so ``baseline_from_top_pt + depth_pt == height_pt``.
    """

    width_pt: float
    height_pt: float
    depth_pt: float
    width_em: float
    height_em: float
    depth_em: float
    font_size_pt: float = 12.0
    dpi: int = 600
    px_width: int = 0
    px_height: int = 0
    color: str = "#000000"
    font: str = "STIXGeneral"
    engine: str = "formularly-eqrender"
    engine_version: str = "1"
    padding_em: float = 0.0

    @classmethod
    def from_box(cls, width_em: float, height_em: float, depth_em: float, *,
                 font_size_pt: float = 12.0, dpi: int = 600,
                 padding_em: float = 0.0, color: str = "#000000",
                 font: str = "STIXGeneral", engine: str = "formularly-eqrender",
                 engine_version: str = "1") -> "RenderMetrics":
        """Build metrics from a layout box (em units, y-up, baseline at 0).

        ``width_em`` / ``height_em`` / ``depth_em`` are the content box
        extents; ``padding_em`` is added on every side.
        """
        pad = float(padding_em)
        w_em = round_metric(width_em + 2 * pad)
        h_em = round_metric(height_em + depth_em + 2 * pad)
        d_em = round_metric(depth_em + pad)
        fs = float(font_size_pt)
        dpi_i = int(dpi)
        if fs <= 0:
            raise PayloadError("font_size_pt must be positive")
        if dpi_i <= 0:
            raise PayloadError("dpi must be positive")
        w_pt = round_metric(w_em * fs)
        h_pt = round_metric(h_em * fs)
        d_pt = round_metric(d_em * fs)
        px_w = max(1, round_half_up(w_pt / 72.0 * dpi_i))
        px_h = max(1, round_half_up(h_pt / 72.0 * dpi_i))
        return cls(
            width_pt=w_pt, height_pt=h_pt, depth_pt=d_pt,
            width_em=w_em, height_em=h_em, depth_em=d_em,
            font_size_pt=round_metric(fs), dpi=dpi_i,
            px_width=px_w, px_height=px_h,
            color=color, font=font, engine=engine,
            engine_version=engine_version, padding_em=round_metric(pad),
        )

    @property
    def baseline_from_top_pt(self) -> float:
        return round_metric(self.height_pt - self.depth_pt)

    @property
    def baseline_record_16ths(self) -> int:
        """Distance from the baseline to the bottom edge in 1/16 pt."""
        return round_half_up(self.depth_pt * SIXTEENTHS_PER_PT)

    @property
    def position_halfpoints(self) -> int:
        """Word ``w:position`` value (half-points); negative lowers the run."""
        return -round_half_up(self.depth_pt * HALFPOINTS_PER_PT)

    @property
    def width_twips(self) -> int:
        return round_half_up(self.width_pt * TWIPS_PER_PT)

    @property
    def height_twips(self) -> int:
        return round_half_up(self.height_pt * TWIPS_PER_PT)

    @property
    def width_emu(self) -> int:
        return round_half_up(self.width_pt * EMU_PER_PT)

    @property
    def height_emu(self) -> int:
        return round_half_up(self.height_pt * EMU_PER_PT)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "engine": self.engine,
            "engine_version": self.engine_version,
            "font": self.font,
            "font_size_pt": round_metric(self.font_size_pt),
            "dpi": int(self.dpi),
            "color": self.color,
            "padding_em": round_metric(self.padding_em),
            "width_pt": round_metric(self.width_pt),
            "height_pt": round_metric(self.height_pt),
            "depth_pt": round_metric(self.depth_pt),
            "baseline_from_top_pt": self.baseline_from_top_pt,
            "baseline_record_16ths": self.baseline_record_16ths,
            "position_halfpoints": self.position_halfpoints,
            "width_em": round_metric(self.width_em),
            "height_em": round_metric(self.height_em),
            "depth_em": round_metric(self.depth_em),
            "px_width": int(self.px_width),
            "px_height": int(self.px_height),
            "width_twips": self.width_twips,
            "height_twips": self.height_twips,
            "width_emu": self.width_emu,
            "height_emu": self.height_emu,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RenderMetrics":
        if not isinstance(data, dict):
            raise PayloadError("render must be an object")
        width_pt = _require_number(data, "width_pt")
        height_pt = _require_number(data, "height_pt")
        depth_pt = _require_number(data, "depth_pt")
        width_em = _require_number(data, "width_em")
        height_em = _require_number(data, "height_em")
        depth_em = _require_number(data, "depth_em")
        font_size_pt = _require_number(data, "font_size_pt")
        dpi = _require_int(data, "dpi")
        px_width = _require_int(data, "px_width")
        px_height = _require_int(data, "px_height")
        if width_pt <= 0 or height_pt <= 0:
            raise PayloadError("render width_pt and height_pt must be positive")
        if depth_pt < 0 or depth_pt > height_pt + 1e-9:
            raise PayloadError("render depth_pt must lie between 0 and height_pt")
        if width_em <= 0 or height_em <= 0 or depth_em < 0:
            raise PayloadError("render em extents are invalid")
        if font_size_pt <= 0:
            raise PayloadError("render.font_size_pt must be positive")
        if dpi <= 0 or dpi > 9600:
            raise PayloadError("render.dpi is out of range")
        exp_px_w = max(1, round_half_up(width_pt / 72.0 * dpi))
        exp_px_h = max(1, round_half_up(height_pt / 72.0 * dpi))
        if px_width != exp_px_w or px_height != exp_px_h:
            raise PayloadError(
                "render pixel size does not match width_pt/height_pt at dpi"
            )
        metrics = cls(
            width_pt=round_metric(width_pt), height_pt=round_metric(height_pt),
            depth_pt=round_metric(depth_pt), width_em=round_metric(width_em),
            height_em=round_metric(height_em), depth_em=round_metric(depth_em),
            font_size_pt=round_metric(font_size_pt), dpi=dpi,
            px_width=px_width, px_height=px_height,
            color=str(data.get("color", "#000000")),
            font=str(data.get("font", "STIXGeneral")),
            engine=str(data.get("engine", "formularly-eqrender")),
            engine_version=str(data.get("engine_version", "1")),
            padding_em=round_metric(float(data.get("padding_em", 0.0) or 0.0)),
        )
        # Derived fields are part of the canonical payload: reject drift so a
        # tampered or hand-edited picture cannot silently misalign in Word.
        derived = {
            "baseline_from_top_pt": (metrics.baseline_from_top_pt,
                                     data.get("baseline_from_top_pt")),
            "baseline_record_16ths": (metrics.baseline_record_16ths,
                                      data.get("baseline_record_16ths")),
            "position_halfpoints": (metrics.position_halfpoints,
                                    data.get("position_halfpoints")),
            "width_twips": (metrics.width_twips, data.get("width_twips")),
            "height_twips": (metrics.height_twips, data.get("height_twips")),
            "width_emu": (metrics.width_emu, data.get("width_emu")),
            "height_emu": (metrics.height_emu, data.get("height_emu")),
        }
        for name, (expected, stored) in derived.items():
            if stored is None:
                raise PayloadError(f"render.{name} is missing")
            if isinstance(stored, bool) or not isinstance(stored, (int, float)):
                raise PayloadError(f"render.{name} must be a number")
            if abs(float(stored) - float(expected)) > 1e-6:
                raise PayloadError(
                    f"render.{name} is inconsistent ({stored!r} != {expected!r})"
                )
        return metrics

    def metrics_chunk_text(self) -> str:
        """Compact ASCII record stored in the ``formularly.metrics`` tEXt chunk."""
        return canonical_json({
            "dpi": int(self.dpi),
            "px_width": int(self.px_width),
            "px_height": int(self.px_height),
            "width_pt": round_metric(self.width_pt),
            "height_pt": round_metric(self.height_pt),
            "depth_pt": round_metric(self.depth_pt),
            "baseline_record_16ths": self.baseline_record_16ths,
            "position_halfpoints": self.position_halfpoints,
            "width_emu": self.width_emu,
            "height_emu": self.height_emu,
            "width_twips": self.width_twips,
            "height_twips": self.height_twips,
        })


@dataclass
class PicturePayload:
    """Lossless record carried inside an equation picture."""

    id: str = field(default_factory=new_equation_id)
    rev: int = 1
    kind: str = "display"
    ast: Optional[Dict[str, Any]] = None
    latex: Optional[str] = None
    style: Dict[str, Any] = field(default_factory=dict)
    numbering: Optional[Dict[str, Any]] = None
    source: str = "editor"
    created: str = ""
    updated: str = ""
    semantic_hash: str = ""
    format_hash: str = ""
    anchor: Dict[str, Any] = field(default_factory=dict)
    assets: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    render: Dict[str, Any] = field(default_factory=dict)
    ast_sha256: str = ""
    schema: str = SCHEMA_ID
    version: int = PICTURE_VERSION
    format: str = PICTURE_FORMAT
    sha256: str = ""

    def __post_init__(self) -> None:
        if not self.ast_sha256:
            self.ast_sha256 = compute_ast_hash(self.ast)

    # ``RenderMetrics`` convenience -------------------------------------
    @property
    def metrics(self) -> RenderMetrics:
        return RenderMetrics.from_dict(self.render)

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "schema": self.schema,
            "version": self.version,
            "format": self.format,
            "id": self.id,
            "rev": int(self.rev),
            "kind": self.kind,
            "source": self.source,
            "created": self.created,
            "updated": self.updated,
            "latex": self.latex,
            "ast": self.ast,
            "ast_sha256": self.ast_sha256 or compute_ast_hash(self.ast),
            "style": self.style,
            "numbering": self.numbering,
            "semantic_hash": self.semantic_hash,
            "format_hash": self.format_hash,
            "anchor": self.anchor,
            "assets": self.assets,
            "extra": self.extra,
            "metadata": self.metadata,
            "render": self.render,
        }
        data["sha256"] = compute_payload_hash(data)
        return data

    def to_json(self) -> str:
        return canonical_json(self.to_dict())

    def to_json_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")

    @classmethod
    def from_dict(cls, data: Dict[str, Any], *, verify_hash: bool = True,
                  require_ast: bool = False) -> "PicturePayload":
        validate_payload_dict(data, verify_hash=verify_hash, require_ast=require_ast)
        return cls(
            id=str(data["id"]), rev=int(data["rev"]), kind=str(data["kind"]),
            ast=data.get("ast"), latex=data.get("latex"),
            style=dict(data.get("style") or {}),
            numbering=data.get("numbering"),
            source=str(data.get("source", "editor")),
            created=str(data.get("created", "")),
            updated=str(data.get("updated", "")),
            semantic_hash=str(data.get("semantic_hash", "")),
            format_hash=str(data.get("format_hash", "")),
            anchor=dict(data.get("anchor") or {}),
            assets=dict(data.get("assets") or {}),
            extra=dict(data.get("extra") or {}),
            metadata=dict(data.get("metadata") or {}),
            render=dict(data.get("render") or {}),
            ast_sha256=str(data.get("ast_sha256", "")),
            schema=str(data["schema"]), version=int(data["version"]),
            format=str(data["format"]), sha256=str(data.get("sha256", "")),
        )

    @classmethod
    def from_json_bytes(cls, data: bytes, *, verify_hash: bool = True,
                        require_ast: bool = False) -> "PicturePayload":
        try:
            obj = json.loads(data.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise PayloadError(f"payload is not valid UTF-8 JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise PayloadError("payload must be a JSON object")
        return cls.from_dict(obj, verify_hash=verify_hash, require_ast=require_ast)


def validate_payload_dict(data: Any, *, verify_hash: bool = True,
                          require_ast: bool = False) -> None:
    """Raise :class:`PayloadError` unless ``data`` is a complete valid payload."""
    if not isinstance(data, dict):
        raise PayloadError("payload must be an object")
    if data.get("schema") != SCHEMA_ID:
        raise PayloadError(f"unsupported payload schema: {data.get('schema')!r}")
    if data.get("version") != PICTURE_VERSION:
        raise PayloadError(f"unsupported payload version: {data.get('version')!r}")
    if data.get("format") != PICTURE_FORMAT:
        raise PayloadError(f"unsupported payload format: {data.get('format')!r}")
    eq_id = data.get("id")
    if not isinstance(eq_id, str) or not _ID_RE.match(eq_id):
        raise PayloadError(f"invalid equation id: {eq_id!r}")
    rev = data.get("rev")
    if isinstance(rev, bool) or not isinstance(rev, int) or rev < 1:
        raise PayloadError("rev must be a positive integer")
    if data.get("kind") not in ("inline", "display"):
        raise PayloadError("kind must be 'inline' or 'display'")
    ast = data.get("ast")
    if ast is not None and not isinstance(ast, dict):
        raise PayloadError("ast must be an object or null")
    if require_ast and not ast:
        raise PayloadError("a Formularly own equation payload must carry its AST")
    latex = data.get("latex")
    if latex is not None and not isinstance(latex, str):
        raise PayloadError("latex must be a string or null")
    for name in ("style", "anchor", "assets", "extra", "metadata", "render"):
        if not isinstance(data.get(name), dict):
            raise PayloadError(f"{name} must be an object")
    if data.get("numbering") is not None and not isinstance(data.get("numbering"), dict):
        raise PayloadError("numbering must be an object or null")
    expected_ast = compute_ast_hash(ast)
    stored_ast = data.get("ast_sha256")
    if not isinstance(stored_ast, str) or stored_ast != expected_ast:
        raise PayloadError("ast_sha256 does not match the stored AST")
    RenderMetrics.from_dict(data.get("render") or {})
    if verify_hash:
        stored = data.get("sha256")
        if not isinstance(stored, str) or not _HEX64_RE.match(stored):
            raise PayloadError("sha256 is missing or malformed")
        actual = compute_payload_hash(data)
        if actual != stored:
            raise PayloadError("payload sha256 does not match its contents")


def seal_payload(data: Dict[str, Any], *, require_ast: bool = False) -> Dict[str, Any]:
    """Fill in ``ast_sha256`` and ``sha256`` and validate the result."""
    out = dict(data)
    out.setdefault("schema", SCHEMA_ID)
    out.setdefault("version", PICTURE_VERSION)
    out.setdefault("format", PICTURE_FORMAT)
    out["ast_sha256"] = compute_ast_hash(out.get("ast"))
    out["sha256"] = ""
    out["sha256"] = compute_payload_hash(out)
    validate_payload_dict(out, verify_hash=True, require_ast=require_ast)
    return out


def record_to_payload_dict(record: Dict[str, Any], render: Dict[str, Any], *,
                           metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Convert an ``EquationRecord``-shaped mapping plus metrics to a sealed payload."""
    if not isinstance(record, dict):
        raise PayloadError("record must be a mapping")
    data: Dict[str, Any] = {
        "id": record.get("id") or new_equation_id(),
        "rev": int(record.get("rev", 1) or 1),
        "kind": record.get("kind", "display") or "display",
        "source": str(record.get("source", "editor") or "editor"),
        "created": str(record.get("created", "") or ""),
        "updated": str(record.get("updated", "") or ""),
        "latex": record.get("latex"),
        "ast": record.get("ast"),
        "style": dict(record.get("style") or {}),
        "numbering": record.get("numbering"),
        "semantic_hash": str(record.get("semantic_hash", "") or ""),
        "format_hash": str(record.get("format_hash", "") or ""),
        "anchor": dict(record.get("anchor") or {}),
        "assets": dict(record.get("assets") or {}),
        "extra": dict(record.get("extra") or {}),
        "metadata": dict(metadata or {}),
        "render": render,
    }
    return seal_payload(data)


def payload_to_record(payload: PicturePayload | Dict[str, Any]) -> Dict[str, Any]:
    """Return an ``EquationRecord``-compatible mapping from a picture payload."""
    data = payload.to_dict() if isinstance(payload, PicturePayload) else payload
    validate_payload_dict(data, verify_hash=True)
    return {
        "id": data["id"],
        "kind": data["kind"],
        "ast": data.get("ast") or {},
        "latex": data.get("latex"),
        "style": dict(data.get("style") or {}),
        "numbering": data.get("numbering"),
        "rev": int(data["rev"]),
        "source": data.get("source", "editor"),
        "semantic_hash": data.get("semantic_hash", ""),
        "format_hash": data.get("format_hash", ""),
        "created": data.get("created", ""),
        "updated": data.get("updated", ""),
        "anchor": dict(data.get("anchor") or {}),
        "assets": dict(data.get("assets") or {}),
        "extra": dict(data.get("extra") or {}),
    }
