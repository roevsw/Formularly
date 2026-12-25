"""Lossless equation payload: canonical JSON, tolerant reader, hashing.

The payload is the stored copy of a Formularly equation object.  It is written
verbatim into customXml, PNG text chunks, SVG metadata and the OLE ``Equation``
stream, so the canonical serialisation is deterministic (sorted keys, compact
separators, UTF-8) and the reader accepts the field-name aliases used by
earlier builds.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .contract import (EQ_ID_RE, PAYLOAD_FORMAT, new_equation_id, utcnow)

KINDS = ("display", "inline")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _as_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _first(d: Dict[str, Any], *names: str) -> Any:
    for n in names:
        if n in d and d[n] is not None:
            return d[n]
    return None


def _load_jsonish(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except Exception:  # noqa: BLE001
            return None
    return value


def normalize_rendered(raw: Any) -> Dict[str, Any]:
    """Return canonical rendered metrics: pt sizes, ascent (top->baseline), descent."""
    if not isinstance(raw, dict):
        return {}
    d = dict(raw)
    out: Dict[str, Any] = {}

    width = _as_float(_first(d, "width_pt", "width", "w_pt"))
    if width is None:
        emu = _as_float(_first(d, "width_emu", "cx"))
        if emu is not None:
            width = emu / 12700.0
    height = _as_float(_first(d, "height_pt", "height", "h_pt"))
    if height is None:
        emu = _as_float(_first(d, "height_emu", "cy"))
        if emu is not None:
            height = emu / 12700.0

    ascent = _as_float(_first(d, "ascent_pt", "baseline_from_top_pt", "baseline_pt",
                              "baseline", "base_pt"))
    descent = _as_float(_first(d, "descent_pt", "depth_pt", "depth", "below_pt"))
    if height is not None:
        if ascent is None and descent is not None:
            ascent = height - descent
        if descent is None and ascent is not None:
            descent = height - ascent
        if ascent is None and descent is None:
            ascent = height * 0.78
            descent = height - ascent
    if width is not None:
        out["width_pt"] = round(width, 4)
    if height is not None:
        out["height_pt"] = round(height, 4)
    if ascent is not None:
        out["ascent_pt"] = round(ascent, 4)
    if descent is not None:
        out["descent_pt"] = round(descent, 4)

    dpi = _as_float(_first(d, "dpi"))
    if dpi is not None and dpi > 0:
        out["dpi"] = int(round(dpi))
    for key, aliases in (("width_px", ("width_px", "px_width")),
                         ("height_px", ("height_px", "px_height"))):
        val = _as_float(_first(d, *aliases))
        if val is not None and val > 0:
            out[key] = int(round(val))
    for key in ("position_halfpoints", "baseline_record_16ths"):
        val = _as_float(d.get(key))
        if val is not None:
            out[key] = int(round(val))
    for key in ("width_twips", "height_twips"):
        val = _as_float(d.get(key))
        if val is not None:
            out[key] = int(round(val))
    if "width_px" not in out and width is not None and out.get("dpi"):
        out["width_px"] = max(1, int(round(width / 72.0 * out["dpi"])))
    if "height_px" not in out and height is not None and out.get("dpi"):
        out["height_px"] = max(1, int(round(height / 72.0 * out["dpi"])))
    font_size = _as_float(_first(d, "font_size_pt", "fontSize", "size_pt"))
    if font_size is not None:
        out["font_size_pt"] = round(font_size, 4)
    for key in ("scale", "display"):
        if key in d and not isinstance(d[key], (dict, list)):
            out[key] = d[key]
    return out


def normalize_style(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Any] = {}
    size = _as_float(_first(raw, "size_pt", "font_size_pt", "fontSize", "size"))
    if size is not None and size > 0:
        out["size_pt"] = round(size, 3)
    color = _first(raw, "color", "colour")
    if isinstance(color, str) and color.strip():
        out["color"] = color.strip()
    font = _first(raw, "font", "family")
    if isinstance(font, str) and font.strip():
        out["font"] = font.strip()
    for key in ("bold", "italic"):
        if key in raw and raw[key] is not None:
            out[key] = bool(raw[key])
    for key, value in raw.items():
        if key not in out and key not in ("size", "font_size_pt", "fontSize", "colour", "family"):
            out[key] = copy.deepcopy(value)
    return out


def normalize_numbering(raw: Any) -> Optional[Dict[str, Any]]:
    raw = _load_jsonish(raw)
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return None
    if raw == {}:
        return None
    out: Dict[str, Any] = {}
    for key, value in raw.items():
        out[key] = copy.deepcopy(value)
    if "value" in out:
        try:
            out["value"] = int(out["value"])
        except (TypeError, ValueError):
            pass
    if "enabled" in out:
        out["enabled"] = bool(out["enabled"])
    return out


@dataclass
class EquationPayload:
    id: str = field(default_factory=new_equation_id)
    rev: int = 1
    kind: str = "display"
    ast: Dict[str, Any] = field(default_factory=dict)
    latex: Optional[str] = None
    source: str = "editor"
    style: Dict[str, Any] = field(default_factory=dict)
    rendered: Dict[str, Any] = field(default_factory=dict)
    numbering: Optional[Dict[str, Any]] = None
    semantic_hash: str = ""
    format_hash: str = ""
    created: str = ""
    updated: str = ""
    legacy_omml: Optional[str] = None
    format: str = PAYLOAD_FORMAT
    extra: Dict[str, Any] = field(default_factory=dict)

    # -- serialisation ------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "format": self.format,
            "id": self.id,
            "rev": int(self.rev),
            "kind": self.kind if self.kind in KINDS else "display",
            "ast": copy.deepcopy(self.ast) if self.ast else {},
            "source": self.source or "editor",
            "style": normalize_style(self.style),
            "rendered": normalize_rendered(self.rendered),
        }
        if self.latex is not None:
            out["latex"] = self.latex
        if self.numbering is not None:
            out["numbering"] = copy.deepcopy(self.numbering)
        if self.semantic_hash:
            out["semantic_hash"] = self.semantic_hash
        if self.format_hash:
            out["format_hash"] = self.format_hash
        if self.created:
            out["created"] = self.created
        if self.updated:
            out["updated"] = self.updated
        if self.legacy_omml:
            out["legacy_omml"] = self.legacy_omml
        for key, value in self.extra.items():
            if key not in out:
                out[key] = copy.deepcopy(value)
        return out

    def to_json(self) -> str:
        return canonical_json(self.to_dict())

    @classmethod
    def from_dict(cls, raw: Any) -> "EquationPayload":
        raw = _load_jsonish(raw)
        if not isinstance(raw, dict):
            return cls()
        d = dict(raw)
        known = {
            "format", "id", "equation_id", "rev", "revision", "kind", "display",
            "ast", "ast_json", "latex", "source", "style", "rendered", "render",
            "dimensions", "metrics", "box", "numbering", "semantic_hash",
            "format_hash", "created", "updated", "legacy_omml", "omml",
        }
        eq_id = _first(d, "id", "equation_id") or new_equation_id()
        eq_id = str(eq_id)
        rev_raw = _first(d, "rev", "revision", "version")
        try:
            rev = max(1, int(rev_raw))
        except (TypeError, ValueError):
            rev = 1
        kind = _first(d, "kind")
        if kind is None:
            disp = d.get("display")
            kind = "display" if disp is None or bool(disp) else "inline"
        kind = "inline" if str(kind).lower() == "inline" else "display"
        ast = _load_jsonish(_first(d, "ast", "ast_json"))
        if not isinstance(ast, dict):
            ast = {} if ast is None else {"value": ast}
        latex = _first(d, "latex")
        if latex is not None and not isinstance(latex, str):
            latex = str(latex)
        rendered_raw = _first(d, "rendered", "render", "dimensions", "metrics", "box")
        rendered = normalize_rendered(rendered_raw)
        # some records keep metrics beside the style or at top level
        top_metrics = {k: d[k] for k in (
            "width_pt", "height_pt", "ascent_pt", "descent_pt", "baseline_pt",
            "depth_pt", "width_emu", "height_emu", "width_px", "height_px", "dpi",
        ) if k in d}
        if top_metrics:
            merged = normalize_rendered(top_metrics)
            for k, v in merged.items():
                rendered.setdefault(k, v)
        style = normalize_style(d.get("style"))
        top_style = {k: d[k] for k in (
            "size_pt", "size", "font_size_pt", "fontSize", "color", "colour",
            "font", "family", "bold", "italic") if k in d}
        if top_style:
            merged_style = normalize_style(top_style)
            for k, v in merged_style.items():
                style.setdefault(k, v)
        numbering = normalize_numbering(d.get("numbering"))
        legacy = _first(d, "legacy_omml", "omml")
        if legacy is not None and not isinstance(legacy, str):
            legacy = str(legacy)
        extra = {k: copy.deepcopy(v) for k, v in d.items() if k not in known}
        p = cls(
            id=eq_id, rev=rev, kind=kind, ast=ast, latex=latex,
            source=str(d.get("source") or "editor"), style=style,
            rendered=rendered, numbering=numbering,
            semantic_hash=str(d.get("semantic_hash") or ""),
            format_hash=str(d.get("format_hash") or ""),
            created=str(d.get("created") or ""), updated=str(d.get("updated") or ""),
            legacy_omml=legacy,
            format=str(d.get("format") or PAYLOAD_FORMAT), extra=extra,
        )
        return p

    @classmethod
    def from_json(cls, text: Any) -> "EquationPayload":
        try:
            data = json.loads(text)
        except Exception:  # noqa: BLE001
            return cls()
        return cls.from_dict(data)

    # -- identity / revision ------------------------------------------------
    def clone(self) -> "EquationPayload":
        return EquationPayload.from_dict(self.to_dict())

    def bump(self, *, source: Optional[str] = None, updated: Optional[str] = None) -> "EquationPayload":
        p = self.clone()
        p.rev = int(self.rev) + 1
        p.updated = updated or utcnow()
        if source:
            p.source = source
        if not p.created:
            p.created = p.updated
        p.recompute_hashes()
        return p

    def touch(self, *, source: Optional[str] = None) -> "EquationPayload":
        p = self.clone()
        p.updated = utcnow()
        if source:
            p.source = source
        if not p.created:
            p.created = p.updated
        p.recompute_hashes()
        return p

    # -- hashes ---------------------------------------------------------------
    def semantic_basis(self) -> Any:
        if self.ast:
            return self.ast
        if self.latex is not None:
            return {"latex": self.latex}
        if self.legacy_omml:
            return {"omml": self.legacy_omml}
        return {}

    def recompute_hashes(self) -> "EquationPayload":
        self.semantic_hash = hashlib.sha256(
            canonical_json(self.semantic_basis()).encode("utf-8")).hexdigest()
        self.format_hash = hashlib.sha256(
            canonical_json(self.style).encode("utf-8")).hexdigest()
        return self

    def fingerprint(self) -> str:
        """Hash of the content copies must agree on (ignores rev and timestamps)."""
        basis = self.to_dict()
        for key in ("rev", "created", "updated", "semantic_hash", "format_hash"):
            basis.pop(key, None)
        return hashlib.sha256(canonical_json(basis).encode("utf-8")).hexdigest()

    # -- validation -----------------------------------------------------------
    def validate(self) -> List[str]:
        issues: List[str] = []
        if not EQ_ID_RE.match(self.id or ""):
            issues.append(f"invalid equation id: {self.id!r}")
        if int(self.rev) < 1:
            issues.append("revision must be >= 1")
        if self.kind not in KINDS:
            issues.append(f"invalid kind: {self.kind!r}")
        if self.ast is not None and not isinstance(self.ast, dict):
            issues.append("ast must be an object")
        if self.rendered:
            w = self.rendered.get("width_pt")
            h = self.rendered.get("height_pt")
            a = self.rendered.get("ascent_pt")
            d = self.rendered.get("descent_pt")
            if w is not None and w <= 0:
                issues.append("rendered width must be positive")
            if h is not None and h <= 0:
                issues.append("rendered height must be positive")
            if a is not None and a < 0:
                issues.append("ascent must be non-negative")
            if d is not None and d < 0:
                issues.append("descent must be non-negative")
            if None not in (h, a, d) and abs((a + d) - h) > 0.05:
                issues.append("ascent + descent must equal height")
        return issues


def ensure_rendered(payload: EquationPayload, *, width_pt: float, height_pt: float,
                    ascent_pt: float, descent_pt: float, dpi: int = 600,
                    width_px: Optional[int] = None,
                    height_px: Optional[int] = None) -> EquationPayload:
    """Set canonical rendered metrics on a payload copy."""
    p = payload.clone()
    p.rendered = normalize_rendered({
        "width_pt": width_pt, "height_pt": height_pt,
        "ascent_pt": ascent_pt, "descent_pt": descent_pt, "dpi": dpi,
        "width_px": width_px, "height_px": height_px,
    })
    return p
