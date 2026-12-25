"""The canonical Formularly equation object: payload model, hashes, validation.

An equation object is a small JSON document.  The same bytes are stored in the
picture that Word and PowerPoint display (PNG text chunk, SVG metadata), in the
embedded OLE object and as a mirror in the package's customXml store.  This
module owns that document: how it is built from editor data, how its four
hashes are computed, which fields are required, and how a stored copy is
compared with a live one.
"""
from __future__ import annotations

import copy
import datetime as _dt
import math
import secrets
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from . import constants as C
from .ast_schema import ast_stats, validate_ast
from .canonical import (CanonicalJSONError, ast_hash, canonical_json,
                        format_hash, payload_hash, semantic_hash)
from .report import ValidationReport

_HEX64 = set("0123456789abcdef")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def new_equation_id() -> str:
    """``eq_`` plus 60 bits of Crockford base32 entropy."""
    return "eq_" + "".join(secrets.choice(C.ID_ALPHABET) for _ in range(12))


def is_valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(C.ID_RE.match(value))


def utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_timestamp(value: Any) -> Optional[_dt.datetime]:
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = _dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(_dt.timezone.utc)


def round_half_up(value: float) -> int:
    """Round half away from zero for non-negative values (matches Office)."""
    if value >= 0:
        return int(math.floor(value + 0.5))
    return -int(math.floor(-value + 0.5))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(ch in _HEX64 for ch in value)


# ---------------------------------------------------------------------------
# Render metrics
# ---------------------------------------------------------------------------

def derive_render(width_pt: float, height_pt: float, depth_pt: float, *,
                  font_size_pt: float = 12.0, dpi: int = 600,
                  color: str = "#000000",
                  media: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Build the ``render`` record from point measurements.

    ``depth_pt`` is the distance from the maths baseline down to the bottom of
    the picture; it is what inline anchors use to lower the run.  Every other
    number in the record is derived from the three point measurements so a
    writer never has to round by hand.
    """
    width_pt = round(float(width_pt), 4)
    height_pt = round(float(height_pt), 4)
    depth_pt = round(float(depth_pt), 4)
    dpi = int(dpi)
    out: Dict[str, Any] = {
        "font_size_pt": round(float(font_size_pt), 4),
        "width_pt": width_pt,
        "height_pt": height_pt,
        "depth_pt": depth_pt,
        "width_twips": round_half_up(width_pt * C.TWIPS_PER_PT),
        "height_twips": round_half_up(height_pt * C.TWIPS_PER_PT),
        "depth_twips": round_half_up(depth_pt * C.TWIPS_PER_PT),
        "width_emu": round_half_up(width_pt * C.EMU_PER_PT),
        "height_emu": round_half_up(height_pt * C.EMU_PER_PT),
        "depth_emu": round_half_up(depth_pt * C.EMU_PER_PT),
        "baseline_half_points": -round_half_up(depth_pt * C.HALF_POINTS_PER_PT),
        "dpi": dpi,
        "pixel_width": max(1, round_half_up(width_pt / 72.0 * dpi)),
        "pixel_height": max(1, round_half_up(height_pt / 72.0 * dpi)),
        "color": color,
    }
    if media:
        out["media"] = dict(media)
    return out


_DERIVED_RENDER_KEYS = (
    "width_twips", "height_twips", "depth_twips",
    "width_emu", "height_emu", "depth_emu",
    "baseline_half_points", "pixel_width", "pixel_height",
)


def render_derivations(render: Dict[str, Any]) -> Dict[str, int]:
    """The integer anchor values implied by ``render`` (empty if points missing)."""
    if not isinstance(render, dict):
        return {}
    try:
        width_pt = float(render["width_pt"])
        height_pt = float(render["height_pt"])
        depth_pt = float(render["depth_pt"])
    except (KeyError, TypeError, ValueError):
        return {}
    dpi = int(render.get("dpi") or 600)
    return {
        "width_twips": round_half_up(width_pt * C.TWIPS_PER_PT),
        "height_twips": round_half_up(height_pt * C.TWIPS_PER_PT),
        "depth_twips": round_half_up(depth_pt * C.TWIPS_PER_PT),
        "width_emu": round_half_up(width_pt * C.EMU_PER_PT),
        "height_emu": round_half_up(height_pt * C.EMU_PER_PT),
        "depth_emu": round_half_up(depth_pt * C.EMU_PER_PT),
        "baseline_half_points": -round_half_up(depth_pt * C.HALF_POINTS_PER_PT),
        "pixel_width": max(1, round_half_up(width_pt / 72.0 * dpi)),
        "pixel_height": max(1, round_half_up(height_pt / 72.0 * dpi)),
    }


def normalise_render(render: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of ``render`` with every derived integer recomputed."""
    out = dict(render)
    derived = render_derivations(out)
    out.update(derived)
    return out


def validate_render(render: Any, rep: ValidationReport, *, path: str = "render",
                    strict: bool = True, eq_id: Optional[str] = None,
                    context: Optional[Dict[str, Any]] = None) -> None:
    if render is None:
        if strict:
            rep.error("render.missing", "the payload has no rendered size record", path)
        else:
            rep.warn("render.missing", "the payload has no rendered size record", path)
        return
    if not isinstance(render, dict):
        rep.error("render.not_object", "render must be an object", path)
        return
    base_ok = True
    for key in ("width_pt", "height_pt", "depth_pt", "font_size_pt"):
        if key not in render:
            rep.error("render.field_missing", f"render.{key} is required", f"{path}.{key}")
            base_ok = False
        elif not _is_number(render[key]) or not math.isfinite(float(render[key])):
            rep.error("render.field_invalid", f"render.{key} must be a finite number", f"{path}.{key}")
            base_ok = False
    if not base_ok:
        return
    width_pt = float(render["width_pt"])
    height_pt = float(render["height_pt"])
    depth_pt = float(render["depth_pt"])
    font_size = float(render["font_size_pt"])
    if width_pt <= 0:
        rep.error("render.width_nonpositive", "width_pt must be greater than zero", f"{path}.width_pt")
    if height_pt <= 0:
        rep.error("render.height_nonpositive", "height_pt must be greater than zero", f"{path}.height_pt")
    if depth_pt < 0:
        rep.error("render.depth_negative", "depth_pt must not be negative", f"{path}.depth_pt")
    if depth_pt > height_pt + 1e-6:
        rep.error("render.depth_exceeds_height", "depth_pt cannot exceed height_pt", f"{path}.depth_pt")
    if font_size <= 0:
        rep.error("render.font_size_nonpositive", "font_size_pt must be greater than zero", f"{path}.font_size_pt")

    dpi = render.get("dpi", 600)
    if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi <= 0:
        rep.error("render.dpi_invalid", "dpi must be a positive integer", f"{path}.dpi")

    derived = render_derivations(render)
    for key, want in derived.items():
        if key not in render:
            (rep.error if strict else rep.warn)(
                "render.derived_missing", f"render.{key} is missing", f"{path}.{key}")
            continue
        have = render[key]
        if isinstance(have, bool) or not isinstance(have, int):
            rep.error("render.derived_type", f"render.{key} must be an integer", f"{path}.{key}")
            continue
        if have != want:
            rep.error("render.derived_mismatch",
                      f"render.{key} is {have}, expected {want} from the point measurements",
                      f"{path}.{key}")

    color = render.get("color")
    if color is not None and (not isinstance(color, str) or not color):
        rep.error("render.color_invalid", "render.color must be a non-empty string", f"{path}.color")

    media = render.get("media")
    if media is not None:
        if not isinstance(media, dict):
            rep.error("render.media_invalid", "render.media must be an object", f"{path}.media")
        else:
            for key, part in media.items():
                mpath = f"{path}.media.{key}"
                if key not in ("png", "svg", "emf"):
                    rep.warn("render.media_unknown_kind", f"unknown media kind {key!r}", mpath)
                    continue
                if not isinstance(part, str) or not part:
                    rep.error("render.media_part_invalid", "media part must be a part name", mpath)
                    continue
                allowed = set()
                if eq_id and C.ID_RE.match(eq_id):
                    allowed = {C.media_part_name("word", eq_id, key),
                               C.media_part_name("powerpoint", eq_id, key)}
                if part not in allowed:
                    rep.error("render.media_part_name",
                              f"media part {part!r} is not a canonical eqe_<id>.{key} name", mpath)
            ctx = context or {}
            media_parts = ctx.get("media_parts")
            if media_parts is not None:
                for key, part in media.items():
                    if isinstance(part, str) and part not in media_parts:
                        rep.warn("render.media_part_missing",
                                 f"declared media part {part!r} is not in the package", f"{path}.media.{key}")
            carrier = ctx.get("carrier_part")
            carrier_host = ctx.get("host")
            if carrier and isinstance(carrier, str) and carrier.startswith(("word/media/", "ppt/media/")):
                if carrier not in media.values():
                    rep.warn("render.media_undeclared",
                             f"payload is carried by {carrier!r} but that part is not listed in render.media",
                             f"{path}.media")
            if carrier_host in ("word", "powerpoint") and isinstance(media, dict):
                for key, part in media.items():
                    if isinstance(part, str) and part.startswith(("word/", "ppt/")):
                        prefix = "word/" if carrier_host == "word" else "ppt/"
                        if not part.startswith(prefix):
                            rep.warn("render.media_host_stale",
                                     f"media part {part!r} names a different host prefix", f"{path}.media.{key}")


# ---------------------------------------------------------------------------
# Record validation pieces
# ---------------------------------------------------------------------------

def validate_numbering(numbering: Any, rep: ValidationReport, path: str = "numbering") -> None:
    if numbering is None:
        return
    if not isinstance(numbering, dict):
        rep.error("numbering.not_object", "numbering must be an object or null", path)
        return
    if "enabled" in numbering and not isinstance(numbering["enabled"], bool):
        rep.error("numbering.enabled", "enabled must be a boolean", f"{path}.enabled")
    seq = numbering.get("seq_name", numbering.get("seq"))
    if seq is not None and (not isinstance(seq, str) or not seq or len(seq) > 40 or not seq[0].isalpha()
                            or any(not (ch.isalnum() or ch == "_") for ch in seq)):
        rep.error("numbering.seq_name", "seq_name must be a Word field name (letters, digits, underscore)", f"{path}.seq_name")
    template = numbering.get("template")
    if template is not None:
        if not isinstance(template, str) or "{n}" not in template and "{counter}" not in template:
            rep.error("numbering.template", "template must contain {n} or {counter}", f"{path}.template")
        elif template.count("{n}") > 1:
            rep.error("numbering.template_repeat", "template may contain {n} only once", f"{path}.template")
    bookmark = numbering.get("bookmark")
    if bookmark is not None:
        if not isinstance(bookmark, str) or not bookmark.startswith(C.NUMBER_BOOKMARK_PREFIX) \
                or len(bookmark) > C.MAX_BOOKMARK_LENGTH:
            rep.error("numbering.bookmark", "bookmark must start with meqnum_ and fit in 40 characters", f"{path}.bookmark")
    value = numbering.get("value")
    if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
        rep.error("numbering.value", "value must be a positive integer", f"{path}.value")
    for key in ("chapter_sep", "chapter_style"):
        if key in numbering and numbering[key] is not None and not isinstance(numbering[key], str):
            rep.error(f"numbering.{key}", f"{key} must be a string", f"{path}.{key}")


def validate_metadata(metadata: Any, rep: ValidationReport, path: str = "metadata") -> None:
    if metadata is None:
        return
    if not isinstance(metadata, dict):
        rep.error("metadata.not_object", "metadata must be an object", path)
        return
    for key, value in metadata.items():
        if not isinstance(key, str):
            rep.error("metadata.key", "metadata keys must be strings", path)
            continue
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            try:
                canonical_json(value)
            except CanonicalJSONError as exc:
                rep.error("metadata.value", str(exc), f"{path}.{key}")
        elif not isinstance(value, (str, int, float, bool)):
            rep.error("metadata.value", f"unsupported value type {type(value).__name__}", f"{path}.{key}")


# ---------------------------------------------------------------------------
# Payload validation
# ---------------------------------------------------------------------------

_KNOWN_TOP_LEVEL = {
    "format", "version", "id", "rev", "kind", "source", "created", "updated",
    "ast", "latex", "style", "numbering", "render", "metadata", "assets",
    "extra", "hashes",
}

_HASH_KEYS = ("ast", "semantic", "format", "payload")


def validate_payload(payload: Any, *, strict: bool = True,
                     context: Optional[Dict[str, Any]] = None) -> ValidationReport:
    """Check a payload dictionary against the format rules.

    ``strict`` turns normalisation problems (missing role, missing render
    record, missing derived integers) into errors; readers that want to repair
    older documents call it with ``strict=False`` and inspect the warnings.
    ``context`` may carry ``host``, ``carrier_part`` and ``media_parts`` from a
    package scan.
    """
    rep = ValidationReport()
    if not isinstance(payload, dict):
        rep.error("payload.not_object", "payload must be a JSON object", "")
        return rep

    if payload.get("format") != C.PAYLOAD_FORMAT:
        rep.error("payload.format", f'payload format must be "{C.PAYLOAD_FORMAT}"', "format")
    version = payload.get("version")
    if version != C.PAYLOAD_VERSION or isinstance(version, bool):
        rep.error("payload.version", f"payload version must be {C.PAYLOAD_VERSION}", "version")

    eq_id = payload.get("id")
    if not is_valid_id(eq_id):
        rep.error("payload.id", "id must match eq_ followed by 12 Crockford base32 characters", "id")
        eq_id = None

    rev = payload.get("rev")
    if isinstance(rev, bool) or not isinstance(rev, int) or rev < 1:
        rep.error("payload.rev", "rev must be a positive integer", "rev")

    kind = payload.get("kind")
    if kind not in C.KINDS:
        rep.error("payload.kind", 'kind must be "inline" or "display"', "kind")

    source = payload.get("source")
    if source not in C.SOURCES:
        rep.error("payload.source", f"source must be one of {', '.join(C.SOURCES)}", "source")

    created = parse_timestamp(payload.get("created"))
    updated = parse_timestamp(payload.get("updated"))
    if created is None:
        rep.error("payload.created", "created must be an ISO-8601 UTC timestamp", "created")
    if updated is None:
        rep.error("payload.updated", "updated must be an ISO-8601 UTC timestamp", "updated")
    if created is not None and updated is not None and updated < created:
        rep.error("payload.updated_before_created", "updated is earlier than created", "updated")

    ast = payload.get("ast")
    ast_rep = validate_ast(ast, strict=strict)
    rep.extend(ast_rep)
    if isinstance(ast, dict) and kind in C.KINDS:
        ast_style = ast.get("style")
        if ast_style in C.KINDS and ast_style != kind:
            rep.warn("payload.kind_style_mismatch",
                     f"kind is {kind!r} but ast.style is {ast_style!r}", "ast.style")

    latex = payload.get("latex")
    if latex is not None and not isinstance(latex, str):
        rep.error("payload.latex", "latex must be a string or null", "latex")

    style = payload.get("style")
    if style is not None and not isinstance(style, dict):
        rep.error("payload.style", "style must be an object", "style")

    validate_numbering(payload.get("numbering"), rep)
    validate_metadata(payload.get("metadata"), rep)

    for key in ("assets", "extra"):
        value = payload.get(key)
        if value is not None and not isinstance(value, dict):
            rep.error(f"payload.{key}", f"{key} must be an object", key)

    render = payload.get("render")
    validate_render(render, rep, strict=strict, eq_id=eq_id, context=context)

    hashes = payload.get("hashes")
    if not isinstance(hashes, dict):
        (rep.error if strict else rep.warn)("payload.hashes_missing", "payload has no hashes object", "hashes")
    else:
        for key in _HASH_KEYS:
            value = hashes.get(key)
            if value is None:
                (rep.error if strict else rep.warn)(
                    "payload.hash_missing", f"hashes.{key} is missing", f"hashes.{key}")
            elif not _is_hex64(value):
                rep.error("payload.hash_invalid", f"hashes.{key} must be 64 lowercase hex digits", f"hashes.{key}")
        try:
            if _is_hex64(hashes.get("ast")) and ast_hash(ast) != hashes["ast"]:
                rep.error("hash.ast_mismatch", "stored ast hash does not match the AST", "hashes.ast")
            if _is_hex64(hashes.get("semantic")) and semantic_hash(ast) != hashes["semantic"]:
                rep.error("hash.semantic_mismatch", "stored semantic hash does not match the AST", "hashes.semantic")
            if _is_hex64(hashes.get("format")) and format_hash(ast, style=style, render=render) != hashes["format"]:
                rep.error("hash.format_mismatch", "stored format hash does not match the presentation", "hashes.format")
            if _is_hex64(hashes.get("payload")) and payload_hash(payload) != hashes["payload"]:
                rep.error("hash.payload_mismatch", "stored payload hash does not match the payload contents", "hashes.payload")
        except (CanonicalJSONError, TypeError, ValueError) as exc:
            rep.error("payload.serialisation", f"payload cannot be serialised: {exc}", "")

    unknown = sorted(k for k in payload if k not in _KNOWN_TOP_LEVEL)
    for key in unknown:
        rep.warn("payload.unknown_field", f"unrecognised top-level field {key!r} is preserved on read", key)

    try:
        size = len(canonical_json(payload).encode("utf-8"))
        if size > C.MAX_PAYLOAD_BYTES:
            rep.error("payload.too_large", f"canonical payload is {size} bytes; limit is {C.MAX_PAYLOAD_BYTES}", "")
    except CanonicalJSONError as exc:
        rep.error("payload.serialisation", str(exc), "")

    return rep


# ---------------------------------------------------------------------------
# The object
# ---------------------------------------------------------------------------

@dataclass
class EquationObject:
    id: str = field(default_factory=new_equation_id)
    rev: int = 1
    kind: str = "display"
    source: str = "editor"
    ast: Dict[str, Any] = field(default_factory=dict)
    latex: Optional[str] = None
    style: Dict[str, Any] = field(default_factory=dict)
    numbering: Optional[Dict[str, Any]] = None
    render: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created: str = field(default_factory=utcnow)
    updated: str = field(default_factory=utcnow)
    assets: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)
    hashes: Dict[str, str] = field(default_factory=dict)
    unknown: Dict[str, Any] = field(default_factory=dict)

    # -- construction ------------------------------------------------------
    @classmethod
    def build(cls, ast: Dict[str, Any], *, id: Optional[str] = None, rev: int = 1,
              kind: Optional[str] = None, source: str = "editor",
              latex: Optional[str] = None, style: Optional[Dict[str, Any]] = None,
              numbering: Optional[Dict[str, Any]] = None,
              render: Optional[Dict[str, Any]] = None,
              metadata: Optional[Dict[str, Any]] = None,
              assets: Optional[Dict[str, Any]] = None,
              extra: Optional[Dict[str, Any]] = None,
              created: Optional[str] = None, updated: Optional[str] = None,
              strict: bool = True) -> "EquationObject":
        if kind is None:
            kind = ast.get("style") if isinstance(ast, dict) and ast.get("style") in C.KINDS else "display"
        now = utcnow()
        obj = cls(
            id=id or new_equation_id(), rev=int(rev), kind=kind, source=source,
            ast=copy.deepcopy(ast), latex=latex, style=copy.deepcopy(style or {}),
            numbering=copy.deepcopy(numbering),
            render=normalise_render(copy.deepcopy(render)) if render else {},
            metadata=copy.deepcopy(metadata or {}),
            created=created or now, updated=updated or now,
            assets=copy.deepcopy(assets or {}), extra=copy.deepcopy(extra or {}),
        )
        rep = validate_ast(obj.ast, strict=strict)
        rep.raise_for_errors()
        obj.stamp()
        return obj

    @classmethod
    def from_payload(cls, payload: Dict[str, Any]) -> "EquationObject":
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        unknown = {k: copy.deepcopy(v) for k, v in payload.items() if k not in _KNOWN_TOP_LEVEL}
        return cls(
            id=str(payload.get("id") or ""), rev=int(payload.get("rev", 1) or 1),
            kind=str(payload.get("kind") or "display"), source=str(payload.get("source") or "editor"),
            ast=copy.deepcopy(payload.get("ast") or {}),
            latex=payload.get("latex"),
            style=copy.deepcopy(payload.get("style") or {}),
            numbering=copy.deepcopy(payload.get("numbering")),
            render=copy.deepcopy(payload.get("render") or {}),
            metadata=copy.deepcopy(payload.get("metadata") or {}),
            created=str(payload.get("created") or ""), updated=str(payload.get("updated") or ""),
            assets=copy.deepcopy(payload.get("assets") or {}),
            extra=copy.deepcopy(payload.get("extra") or {}),
            hashes=dict(payload.get("hashes") or {}),
            unknown=unknown,
        )

    # -- serialisation -----------------------------------------------------
    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "format": C.PAYLOAD_FORMAT,
            "version": C.PAYLOAD_VERSION,
            "id": self.id,
            "rev": int(self.rev),
            "kind": self.kind,
            "source": self.source,
            "created": self.created,
            "updated": self.updated,
            "ast": copy.deepcopy(self.ast),
        }
        if self.latex is not None:
            payload["latex"] = self.latex
        if self.style:
            payload["style"] = copy.deepcopy(self.style)
        if self.numbering is not None:
            payload["numbering"] = copy.deepcopy(self.numbering)
        if self.render:
            payload["render"] = copy.deepcopy(self.render)
        if self.metadata:
            payload["metadata"] = copy.deepcopy(self.metadata)
        if self.hashes:
            payload["hashes"] = {k: self.hashes[k] for k in _HASH_KEYS if k in self.hashes}
            for key, value in self.hashes.items():
                if key not in payload["hashes"]:
                    payload["hashes"][key] = value
        if self.assets:
            payload["assets"] = copy.deepcopy(self.assets)
        if self.extra:
            payload["extra"] = copy.deepcopy(self.extra)
        for key, value in self.unknown.items():
            if key not in payload:
                payload[key] = copy.deepcopy(value)
        return payload

    def to_json(self) -> str:
        return canonical_json(self.to_payload())

    def to_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")

    # -- hashing -----------------------------------------------------------
    def compute_hashes(self) -> Dict[str, str]:
        payload = self.to_payload()
        return {
            "ast": ast_hash(payload["ast"]),
            "semantic": semantic_hash(payload["ast"]),
            "format": format_hash(payload["ast"], style=payload.get("style"),
                                  render=payload.get("render")),
            "payload": payload_hash(payload),
        }

    def stamp(self) -> "EquationObject":
        if self.render:
            self.render = normalise_render(self.render)
        payload = self.to_payload()
        self.hashes = {
            "ast": ast_hash(payload["ast"]),
            "semantic": semantic_hash(payload["ast"]),
            "format": format_hash(payload["ast"], style=payload.get("style"),
                                  render=payload.get("render")),
        }
        payload["hashes"] = dict(self.hashes)
        self.hashes["payload"] = payload_hash(payload)
        return self

    # -- lifecycle ---------------------------------------------------------
    def bump(self, *, source: Optional[str] = None, now: Optional[str] = None) -> "EquationObject":
        self.rev = int(self.rev) + 1
        self.updated = now or utcnow()
        if source:
            self.source = source
        self.stamp()
        return self

    def rekey(self, *, host: Optional[str] = None, source: str = "clipboard",
              now: Optional[str] = None) -> "EquationObject":
        """Return a copy with a fresh identity, as made by copy/paste."""
        clone = EquationObject.from_payload(copy.deepcopy(self.to_payload()))
        clone.id = new_equation_id()
        clone.rev = 1
        clone.source = source
        stamp = now or utcnow()
        clone.created = stamp
        clone.updated = stamp
        if isinstance(clone.render, dict) and isinstance(clone.render.get("media"), dict):
            media = clone.render["media"]
            for ext in list(media):
                if ext in ("png", "svg", "emf"):
                    try:
                        media[ext] = C.media_part_name(host or "word", clone.id, ext)
                    except ValueError:
                        pass
        clone.stamp()
        return clone

    def clone(self) -> "EquationObject":
        return EquationObject.from_payload(copy.deepcopy(self.to_payload()))

    # -- validation --------------------------------------------------------
    def validate(self, *, strict: bool = True,
                 context: Optional[Dict[str, Any]] = None) -> ValidationReport:
        return validate_payload(self.to_payload(), strict=strict, context=context)

    def summary(self) -> Dict[str, Any]:
        stats = ast_stats(self.ast) if isinstance(self.ast, dict) else {"nodes": 0, "depth": 0, "characters": 0}
        return {
            "id": self.id, "rev": self.rev, "kind": self.kind, "source": self.source,
            "latex": self.latex, "nodes": stats["nodes"], "depth": stats["depth"],
            "width_pt": self.render.get("width_pt") if isinstance(self.render, dict) else None,
            "height_pt": self.render.get("height_pt") if isinstance(self.render, dict) else None,
            "depth_pt": self.render.get("depth_pt") if isinstance(self.render, dict) else None,
            "baseline_half_points": self.render.get("baseline_half_points") if isinstance(self.render, dict) else None,
            "payload_hash": self.hashes.get("payload"),
        }


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------

def reconcile(stored: Optional[Dict[str, Any]], live: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Compare the stored payload with the copy found in the live document.

    Presentation-only edits (colours, box fill, font size) are reported as
    ``format_only`` and never as an external edit: Word and PowerPoint rewrite
    run formatting on every save, which says nothing about the maths.  Only a
    change to the semantic projection is an ``external_edit``.
    """
    if stored is None and live is None:
        return {"state": C.RECONCILE_ERROR, "reason": "both payloads are missing"}
    if stored is None:
        return {"state": C.RECONCILE_ORPHAN, "reason": "live object has no stored record",
                "id": (live or {}).get("id"), "rev": (live or {}).get("rev")}
    if live is None:
        return {"state": C.RECONCILE_MISSING, "reason": "stored record has no live object",
                "id": stored.get("id"), "rev": stored.get("rev")}

    for label, payload in (("stored", stored), ("live", live)):
        if not isinstance(payload, dict):
            return {"state": C.RECONCILE_ERROR, "reason": f"{label} payload is not an object"}

    stored_hashes = stored.get("hashes") or {}
    live_hashes = live.get("hashes") or {}
    if _is_hex64(stored_hashes.get("payload")) and payload_hash(stored) != stored_hashes["payload"]:
        return {"state": C.RECONCILE_CORRUPT, "reason": "stored payload hash does not match its contents",
                "id": stored.get("id"), "rev": stored.get("rev")}
    if _is_hex64(live_hashes.get("payload")) and payload_hash(live) != live_hashes["payload"]:
        return {"state": C.RECONCILE_CORRUPT, "reason": "live payload hash does not match its contents",
                "id": live.get("id"), "rev": live.get("rev")}

    stored_sem = semantic_hash(stored.get("ast") or {})
    live_sem = semantic_hash(live.get("ast") or {})
    stored_fmt = format_hash(stored.get("ast") or {}, style=stored.get("style"),
                             render=stored.get("render"))
    live_fmt = format_hash(live.get("ast") or {}, style=live.get("style"),
                           render=live.get("render"))

    if stored_sem != live_sem:
        return {"state": C.RECONCILE_EXTERNAL_EDIT, "reason": "the mathematics changed",
                "id": stored.get("id"), "rev": stored.get("rev"), "live_rev": live.get("rev"),
                "stored_semantic": stored_sem, "live_semantic": live_sem}
    if stored_fmt != live_fmt:
        return {"state": C.RECONCILE_FORMAT_ONLY, "reason": "only presentation attributes changed",
                "id": stored.get("id"), "rev": stored.get("rev"),
                "stored_format": stored_fmt, "live_format": live_fmt}
    if payload_hash(stored) != payload_hash(live):
        # Same maths and same formatting: geometry, revision or metadata moved.
        return {"state": C.RECONCILE_IDENTICAL, "reason": "same mathematics; only metadata or geometry changed",
                "id": stored.get("id"), "rev": stored.get("rev"), "live_rev": live.get("rev"),
                "payload_equal": False}
    return {"state": C.RECONCILE_IDENTICAL, "reason": "payloads are byte-identical",
            "id": stored.get("id"), "rev": stored.get("rev"), "payload_equal": True}


def adopt_live(stored: Dict[str, Any], live: Dict[str, Any], *,
               source: str = "word", now: Optional[str] = None) -> Dict[str, Any]:
    """Apply an external edit: keep identity, take the live AST, bump revision."""
    if not isinstance(stored, dict) or not isinstance(live, dict):
        raise ValueError("both payloads must be objects")
    obj = EquationObject.from_payload(copy.deepcopy(stored))
    obj.ast = copy.deepcopy(live.get("ast") or {})
    if "latex" in live:
        obj.latex = live.get("latex")
    if "style" in live:
        obj.style = copy.deepcopy(live.get("style") or {})
    if "render" in live:
        obj.render = normalise_render(copy.deepcopy(live.get("render") or {}))
    obj.source = source
    return obj.bump(source=source, now=now).to_payload()


def retarget_copy(payload: Dict[str, Any], *, host: str, now: Optional[str] = None) -> Dict[str, Any]:
    """Fresh identity for a pasted copy, with media part names for ``host``."""
    obj = EquationObject.from_payload(copy.deepcopy(payload))
    return obj.rekey(host=host, source="clipboard", now=now).to_payload()
