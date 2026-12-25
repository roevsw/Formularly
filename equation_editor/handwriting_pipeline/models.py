"""Small, dependency-free data model shared by providers and adapters."""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .errors import InvalidInputError

# Hard limits enforced before any provider sees a payload.  These protect the
# server from memory exhaustion and oversized HTTP bodies.
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024
MAX_STROKES = 4000
MAX_POINTS_PER_STROKE = 8000
MAX_TOTAL_POINTS = 250000
MAX_LATEX_CHARS = 20000
MAX_ALTERNATIVES = 5
PROTOCOL_VERSION = "2025-06-18"

INPUT_TYPES = ("strokes", "image", "svg", "text", "latex")
IMAGE_MIME_TYPES = {
    "image/png": "png",
    "image/x-png": "png",
    "image/pnm": "pnm",
    "image/x-portable-pixmap": "pnm",
    "image/x-portable-anymap": "pnm",
    "image/bmp": "bmp",
    "image/x-ms-bmp": "bmp",
    "image/svg+xml": "svg",
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/gif": "gif",
    "image/webp": "webp",
}


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if value < lo else hi if value > hi else value


@dataclass(frozen=True)
class Capabilities:
    """Capability descriptor advertised by every provider."""

    name: str
    version: str = "1.0"
    input_types: Tuple[str, ...] = ("strokes", "image", "svg", "text")
    output_formats: Tuple[str, ...] = ("latex", "ast")
    offline: bool = True
    available: bool = True
    priority: int = 100
    description: str = ""
    max_payload_bytes: int = MAX_PAYLOAD_BYTES

    def supports(self, input_type: str) -> bool:
        return input_type in self.input_types

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "input_types": list(self.input_types),
            "output_formats": list(self.output_formats),
            "offline": self.offline,
            "available": self.available,
            "priority": self.priority,
            "description": self.description,
            "max_payload_bytes": self.max_payload_bytes,
        }


@dataclass
class Hypothesis:
    """A single recognition candidate."""

    latex: str
    confidence: float
    provider: str
    ast: Optional[Dict[str, Any]] = None
    valid: Optional[bool] = None
    alternatives: List["Hypothesis"] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.confidence = clamp(float(self.confidence))
        if not isinstance(self.latex, str):
            raise InvalidInputError("hypothesis latex must be a string")

    def to_dict(self, *, include_ast: bool = True,
                include_alternatives: bool = True) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "latex": self.latex,
            "confidence": round(self.confidence, 6),
            "provider": self.provider,
        }
        if self.valid is not None:
            out["valid"] = self.valid
        if include_ast and self.ast is not None:
            out["ast"] = self.ast
        if self.warnings:
            out["warnings"] = list(self.warnings)
        if self.metadata:
            out["metadata"] = dict(self.metadata)
        if include_alternatives and self.alternatives:
            out["alternatives"] = [
                a.to_dict(include_ast=include_ast, include_alternatives=False)
                for a in self.alternatives
            ]
        return out


@dataclass
class RecognitionRequest:
    input_type: str
    payload: Any
    options: Dict[str, Any] = field(default_factory=dict)
    request_id: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)
    mime_type: Optional[str] = None

    def option(self, key: str, default: Any = None) -> Any:
        return self.options.get(key, default)

    def fingerprint(self) -> str:
        """Stable hash of the semantic input, used by fixture providers."""
        payload = self.payload
        if self.input_type == "strokes":
            # Accept both a raw stroke list and {"strokes": [...]} forms.
            if isinstance(payload, dict) and "strokes" in payload:
                payload = {"strokes": payload["strokes"]}
            elif isinstance(payload, list):
                payload = {"strokes": payload}
        try:
            canonical = json.dumps(
                {"input_type": self.input_type, "payload": payload,
                 "domain": self.options.get("domain", "math")},
                sort_keys=True, separators=(",", ":"), default=str,
            )
        except (TypeError, ValueError, RecursionError):
            canonical = repr((self.input_type, payload))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class RecognitionResult:
    hypotheses: List[Hypothesis]
    provider_chain: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    elapsed_ms: float = 0.0
    request_id: Optional[str] = None
    input_type: Optional[str] = None

    @property
    def ok(self) -> bool:
        return bool(self.hypotheses)

    @property
    def best(self) -> Optional[Hypothesis]:
        return self.hypotheses[0] if self.hypotheses else None

    def to_dict(self, *, include_ast: bool = True) -> Dict[str, Any]:
        best = self.best
        out: Dict[str, Any] = {
            "ok": self.ok,
            "latex": best.latex if best else None,
            "confidence": round(best.confidence, 6) if best else 0.0,
            "provider": best.provider if best else None,
            "candidates": [
                h.to_dict(include_ast=include_ast, include_alternatives=False)
                for h in self.hypotheses
            ],
            "provider_chain": list(self.provider_chain),
            "elapsed_ms": round(self.elapsed_ms, 3),
        }
        if include_ast and best is not None and best.ast is not None:
            out["ast"] = best.ast
        if self.request_id is not None:
            out["request_id"] = self.request_id
        if self.input_type is not None:
            out["input_type"] = self.input_type
        if self.warnings:
            out["warnings"] = list(self.warnings)
        alts = list(self.hypotheses[1:])
        if not alts and best is not None:
            alts = list(best.alternatives)
        if alts:
            out["alternatives"] = [
                a.to_dict(include_ast=include_ast, include_alternatives=False)
                for a in alts
            ]
        return out

    def to_mcp_tool_result(self, *, include_ast: bool = True) -> Dict[str, Any]:
        """MCP ``tools/call`` result: text content plus structuredContent."""
        data = self.to_dict(include_ast=include_ast)
        return {
            "content": [{"type": "text",
                         "text": json.dumps({k: v for k, v in data.items()
                                             if k != "ast"}, ensure_ascii=False)}],
            "structuredContent": data,
            "isError": not self.ok,
        }


def now_ms() -> float:
    return time.perf_counter() * 1000.0


def safe_json_dumps(obj: Any, *, limit: int = 2_000_000) -> str:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    if len(text) > limit:
        raise InvalidInputError("JSON output exceeds safety limit")
    return text


def normalize_options(raw: Any) -> Dict[str, Any]:
    """Validate and coerce the small, documented option surface."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise InvalidInputError("options must be an object")
    known = {
        "domain", "provider", "allow_fallback", "max_alternatives",
        "return_ast", "min_confidence", "timeout_ms", "repair", "hints",
        "language", "strict_ast", "chem_subscripts", "fix_ocr_confusions",
    }
    unknown = sorted(set(raw) - known)
    if unknown:
        # Unknown options are rejected: silent typos in options are a common
        # integration bug and MCP clients validate schemas strictly.
        raise InvalidInputError(f"unknown option(s): {', '.join(unknown)}",
                                details={"unknown_options": unknown})
    opts: Dict[str, Any] = {}
    domain = raw.get("domain", "math")
    if domain not in ("math", "chemistry"):
        raise InvalidInputError("domain must be 'math' or 'chemistry'")
    opts["domain"] = domain
    if "provider" in raw and raw["provider"] is not None:
        if not isinstance(raw["provider"], str) or not raw["provider"]:
            raise InvalidInputError("provider must be a non-empty string")
        opts["provider"] = raw["provider"]
    for key in ("allow_fallback", "return_ast", "repair", "strict_ast",
                "chem_subscripts", "fix_ocr_confusions"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise InvalidInputError(f"option {key!r} must be boolean")
            opts[key] = raw[key]
    if "max_alternatives" in raw:
        val = raw["max_alternatives"]
        if isinstance(val, bool) or not isinstance(val, int):
            raise InvalidInputError("max_alternatives must be an integer")
        if not 0 <= val <= MAX_ALTERNATIVES:
            raise InvalidInputError(f"max_alternatives must be 0..{MAX_ALTERNATIVES}")
        opts["max_alternatives"] = val
    if "min_confidence" in raw:
        val = raw["min_confidence"]
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise InvalidInputError("min_confidence must be a number")
        if not 0.0 <= float(val) <= 1.0:
            raise InvalidInputError("min_confidence must be within [0, 1]")
        opts["min_confidence"] = float(val)
    if "timeout_ms" in raw:
        val = raw["timeout_ms"]
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise InvalidInputError("timeout_ms must be a number")
        if not 1 <= float(val) <= 120000:
            raise InvalidInputError("timeout_ms must be within 1..120000")
        opts["timeout_ms"] = int(val)
    if "hints" in raw:
        hints = raw["hints"]
        if isinstance(hints, str):
            hints = [hints]
        if not isinstance(hints, list) or len(hints) > 32 or not all(
                isinstance(h, str) and len(h) <= 128 for h in hints):
            raise InvalidInputError("hints must be a list of at most 32 short strings")
        opts["hints"] = list(hints)
    if "language" in raw:
        lang = raw["language"]
        if not isinstance(lang, str) or not 2 <= len(lang) <= 16:
            raise InvalidInputError("language must be a short language tag")
        opts["language"] = lang
    # defaults
    opts.setdefault("domain", "math")
    opts.setdefault("allow_fallback", True)
    opts.setdefault("max_alternatives", 3)
    opts.setdefault("return_ast", True)
    opts.setdefault("min_confidence", 0.0)
    opts.setdefault("repair", True)
    opts.setdefault("strict_ast", False)
    return opts
