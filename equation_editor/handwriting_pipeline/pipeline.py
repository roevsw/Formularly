"""High-level orchestration: request validation, provider chaining, ranking.

Public API::

    result = convert({"input": {"strokes": [...]}, "options": {"domain": "math"}})
    result = convert({"image_base64": "...", "mime_type": "image/png"})
    info   = normalize_latex_tool({"latex": "x^2 + 3x - 1 = 0"})
    providers = list_providers()

The same functions back the MCP adapter (:mod:`handwriting_pipeline.mcp_server`),
the CLI (:mod:`handwriting_pipeline.cli`) and direct Python use.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .errors import (InvalidInputError, PayloadTooLargeError, PipelineError,
                     ProviderNotFoundError, ProviderUnavailableError,
                     RecognitionError, UnsupportedInputError)
from .latex_ast import ParseResult, parse_latex, to_openmath
from .models import (Capabilities, Hypothesis, IMAGE_MIME_TYPES, INPUT_TYPES,
                     MAX_ALTERNATIVES, MAX_LATEX_CHARS, MAX_PAYLOAD_BYTES,
                     RecognitionRequest, RecognitionResult, clamp, normalize_options,
                     now_ms)
from .normalize import normalize_latex
from .providers import (HandwritingProvider, ProviderRegistry,
                        build_default_registry, default_provider_chain,
                        hypotheses_from_wire)
from .strokes import parse_strokes

ALLOWED_ARGS = {
    "input", "input_type", "payload", "mime_type", "strokes", "image_base64",
    "image_data_url", "svg", "latex", "text", "domain", "provider",
    "allow_fallback", "max_alternatives", "return_ast", "min_confidence",
    "timeout_ms", "repair", "hints", "language", "strict_ast",
    "chem_subscripts", "fix_ocr_confusions", "options", "request_id",
}
OPTION_KEYS = {
    "domain", "provider", "allow_fallback", "max_alternatives", "return_ast",
    "min_confidence", "timeout_ms", "repair", "hints", "language",
    "strict_ast", "chem_subscripts", "fix_ocr_confusions",
}
_DATA_URL_RE = re.compile(r"^data:([^;,]*)((?:;[^;,]*)*),(.*)$", re.DOTALL | re.IGNORECASE)


def _json_size(obj: Any) -> int:
    try:
        return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise InvalidInputError(f"payload is not JSON-serialisable: {exc}") from exc


def _decode_base64(data: str, *, what: str = "image_base64") -> bytes:
    if not isinstance(data, str):
        raise InvalidInputError(f"{what} must be a base64 string")
    cleaned = "".join(data.split())
    if len(cleaned) > (MAX_PAYLOAD_BYTES * 4) // 3 + 8:
        raise PayloadTooLargeError(
            f"{what} exceeds {MAX_PAYLOAD_BYTES} decoded bytes",
            details={"limit": MAX_PAYLOAD_BYTES})
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidInputError(f"{what} is not valid base64") from exc
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise PayloadTooLargeError(
            f"{what} exceeds {MAX_PAYLOAD_BYTES} decoded bytes",
            details={"limit": MAX_PAYLOAD_BYTES, "size": len(raw)})
    return raw


def _parse_data_url(url: str) -> Tuple[str, bytes]:
    if not isinstance(url, str):
        raise InvalidInputError("data URL must be a string")
    m = _DATA_URL_RE.match(url.strip())
    if not m:
        raise InvalidInputError("malformed data URL")
    mime = (m.group(1) or "application/octet-stream").lower()
    params = (m.group(2) or "").lower()
    body = m.group(3)
    if "base64" not in params:
        raise InvalidInputError("only base64 data URLs are supported")
    return mime, _decode_base64(body, what="data URL")


def _validate_mime(mime: Optional[str]) -> Optional[str]:
    if mime is None:
        return None
    if not isinstance(mime, str) or not mime:
        raise InvalidInputError("mime_type must be a non-empty string")
    m = mime.lower().split(";")[0].strip()
    if m.startswith("image/"):
        return m
    raise UnsupportedInputError(
        f"unsupported image MIME type {mime!r}",
        details={"supported": sorted(set(IMAGE_MIME_TYPES) | {"image/*"})})


def _normalize_image_payload(payload: Any, mime_type: Optional[str]) -> Tuple[bytes, Optional[str]]:
    if isinstance(payload, (bytes, bytearray)):
        raw = bytes(payload)
        if len(raw) > MAX_PAYLOAD_BYTES:
            raise PayloadTooLargeError("image payload too large")
        return raw, _validate_mime(mime_type)
    if isinstance(payload, str):
        s = payload.strip()
        if s.startswith("data:"):
            mime, raw = _parse_data_url(s)
            return raw, _validate_mime(mime_type or mime)
        raw = _decode_base64(s, what="image_base64")
        return raw, _validate_mime(mime_type)
    if isinstance(payload, dict):
        mime = payload.get("mime_type") or payload.get("mime") or mime_type
        if "data_url" in payload:
            dmime, raw = _parse_data_url(payload["data_url"])
            return raw, _validate_mime(mime or dmime)
        for key in ("base64", "data", "bytes_base64"):
            if key in payload:
                return _decode_base64(payload[key], what=f"image payload.{key}"), _validate_mime(mime)
    raise InvalidInputError(
        "image input must be base64 text, a data URL, or an object with "
        "'base64'/'data_url'/'mime_type'")


def _unwrap_strokes(obj: Any) -> Any:
    """Accept either a raw stroke list or ``{"strokes": [...]}``."""
    if isinstance(obj, dict) and "strokes" in obj:
        return obj["strokes"]
    return obj


def _extract_from_input_object(obj: Dict[str, Any]) -> Tuple[str, Any, Optional[str], Dict[str, Any], Optional[str]]:
    """Extract (input_type, payload, mime, extra_options, request_id) from ``input``."""
    extra: Dict[str, Any] = {}
    obj = {k: v for k, v in obj.items() if v is not None}
    if "options" in obj and isinstance(obj["options"], dict):
        extra.update(obj["options"])
    for key in OPTION_KEYS | {"request_id"}:
        if key in obj:
            extra[key] = obj[key]
    request_id = extra.pop("request_id", None)
    if "strokes" in obj:
        return "strokes", {"strokes": _unwrap_strokes(obj["strokes"])}, None, extra, request_id
    if "image_base64" in obj:
        return "image", obj["image_base64"], obj.get("mime_type"), extra, request_id
    if "image_data_url" in obj:
        return "image", obj["image_data_url"], obj.get("mime_type"), extra, request_id
    if "svg" in obj:
        return "svg", obj["svg"], None, extra, request_id
    if "latex" in obj:
        return "latex", obj["latex"], None, extra, request_id
    if "text" in obj:
        return "text", obj["text"], None, extra, request_id
    if "payload" in obj or "data" in obj:
        payload = obj["payload"] if "payload" in obj else obj["data"]
        it = obj.get("input_type") or obj.get("type") or "auto"
        return it, payload, obj.get("mime_type"), extra, request_id
    raise InvalidInputError(
        "input object must contain one of strokes/image_base64/image_data_url/svg/latex/text/payload")


def prepare_request(args: Any) -> RecognitionRequest:
    """Validate MCP/CLI arguments and coerce them into a RecognitionRequest."""
    if isinstance(args, RecognitionRequest):
        return args
    if not isinstance(args, dict):
        raise InvalidInputError("arguments must be a JSON object")
    # JSON clients commonly send explicit nulls for unused optional fields;
    # treat them as absent rather than as a second input source.
    args = {k: v for k, v in args.items() if v is not None}
    unknown = sorted(set(args) - ALLOWED_ARGS)
    if unknown:
        raise InvalidInputError(f"unknown argument(s): {', '.join(unknown)}",
                                details={"unknown_arguments": unknown})

    # Merge nested options with top-level option keys.
    options_raw: Dict[str, Any] = {}
    if "options" in args:
        if args["options"] is not None and not isinstance(args["options"], dict):
            raise InvalidInputError("options must be an object")
        options_raw.update(args.get("options") or {})
    for key in OPTION_KEYS:
        if key in args:
            options_raw[key] = args[key]
    options = normalize_options(options_raw)

    request_id = None
    if "request_id" in args and args["request_id"] is not None:
        if not isinstance(args["request_id"], str) or not 1 <= len(args["request_id"]) <= 128:
            raise InvalidInputError("request_id must be a string of 1..128 characters")
        request_id = args["request_id"]

    input_type_raw = args.get("input_type", "auto")
    if not isinstance(input_type_raw, str) or input_type_raw not in ("auto",) + INPUT_TYPES:
        raise InvalidInputError(
            "input_type must be one of auto, " + ", ".join(INPUT_TYPES))
    explicit_type = input_type_raw

    # Determine the raw input value.
    sources: List[str] = []
    if "input" in args:
        sources.append("input")
    for key in ("strokes", "image_base64", "image_data_url", "svg", "latex", "text"):
        if key in args:
            sources.append(key)
    if "payload" in args:
        sources.append("payload")
    if not sources:
        raise InvalidInputError(
            "no input provided: supply 'input', 'strokes', 'image_base64', "
            "'image_data_url', 'svg', 'latex', 'text' or 'payload'")
    if len(sources) > 1:
        raise InvalidInputError(
            f"multiple input sources provided: {', '.join(sources)}; give exactly one")

    mime = _validate_mime(args.get("mime_type"))
    raw_input = args.get("input")
    payload: Any
    lease_request_id = None

    if sources[0] == "input":
        if isinstance(raw_input, dict):
            it2, payload, mime2, extra_opts, rid2 = _extract_from_input_object(raw_input)
            if mime is None:
                mime = _validate_mime(mime2)
            # nested options merge (top-level explicit keys win)
            merged = dict(extra_opts)
            merged.update(options_raw)
            options = normalize_options(merged)
            if request_id is None:
                request_id = rid2
            if explicit_type == "auto":
                determined = it2
            else:
                determined = explicit_type
                if it2 != "auto" and it2 != determined:
                    raise InvalidInputError(
                        f"input_type {determined!r} conflicts with input object type {it2!r}")
        elif isinstance(raw_input, list):
            payload = raw_input
            determined = "strokes" if explicit_type == "auto" else explicit_type
        elif isinstance(raw_input, (bytes, bytearray)):
            payload = bytes(raw_input)
            determined = "image" if explicit_type == "auto" else explicit_type
        elif isinstance(raw_input, str):
            s = raw_input
            stripped = s.strip()
            if explicit_type != "auto":
                determined = explicit_type
                payload = s
            elif stripped.startswith("data:image/"):
                determined = "image"
                payload = s
            elif stripped.startswith("<") and ("<svg" in stripped[:2000].lower()):
                determined = "svg"
                payload = s
            else:
                determined = "text"
                payload = s
        else:
            raise InvalidInputError("unsupported 'input' value type")
    elif sources[0] == "strokes":
        determined = "strokes" if explicit_type == "auto" else explicit_type
        payload = {"strokes": _unwrap_strokes(args["strokes"])}
    elif sources[0] == "image_base64":
        determined = "image" if explicit_type == "auto" else explicit_type
        payload = {"base64": args["image_base64"], "mime_type": args.get("mime_type")}
    elif sources[0] == "image_data_url":
        determined = "image" if explicit_type == "auto" else explicit_type
        dmime, raw = _parse_data_url(args["image_data_url"])
        payload = raw
        if mime is None:
            mime = _validate_mime(dmime)
    elif sources[0] == "svg":
        determined = "svg" if explicit_type == "auto" else explicit_type
        payload = args["svg"]
    elif sources[0] == "latex":
        determined = "latex" if explicit_type == "auto" else explicit_type
        payload = args["latex"]
    elif sources[0] == "text":
        determined = "text" if explicit_type == "auto" else explicit_type
        payload = args["text"]
    else:  # payload
        determined = explicit_type
        payload = args["payload"]
        if determined == "auto":
            if isinstance(payload, (list, dict)) and not (
                    isinstance(payload, dict) and any(k in payload for k in
                                                      ("base64", "data_url", "svg", "latex", "text"))):
                determined = "strokes"
            elif isinstance(payload, str):
                stripped = payload.strip()
                if stripped.startswith("data:image/"):
                    determined = "image"
                elif stripped.startswith("<") and "<svg" in stripped[:2000].lower():
                    determined = "svg"
                else:
                    determined = "text"
            elif isinstance(payload, (bytes, bytearray)):
                determined = "image"
            else:
                raise InvalidInputError("cannot infer input_type from payload")

    if determined == "auto":
        raise InvalidInputError("could not determine input_type; specify it explicitly")

    # Type-specific validation & normalisation.
    if determined == "strokes":
        if isinstance(payload, dict) and "strokes" in payload:
            strokes_obj = _unwrap_strokes(payload["strokes"])
        else:
            strokes_obj = _unwrap_strokes(payload)
        # Validate structure/limits up-front (raises structured errors).
        parse_strokes(strokes_obj)
        if _json_size(strokes_obj) > MAX_PAYLOAD_BYTES:
            raise PayloadTooLargeError("stroke payload exceeds size limit",
                                       details={"limit": MAX_PAYLOAD_BYTES})
        payload = {"strokes": strokes_obj}
    elif determined == "image":
        payload, mime = _normalize_image_payload(payload, mime)
        if len(payload) > MAX_PAYLOAD_BYTES:
            raise PayloadTooLargeError("image payload exceeds size limit",
                                       details={"limit": MAX_PAYLOAD_BYTES})
        if mime == "image/svg+xml":
            determined = "svg"
            try:
                payload = payload.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise InvalidInputError("image/svg+xml payload is not valid UTF-8") from exc
            if "<" not in payload:
                raise InvalidInputError("SVG payload does not look like SVG markup")
    elif determined == "svg":
        if isinstance(payload, dict) and "svg" in payload:
            payload = payload["svg"]
        if not isinstance(payload, str) or not payload.strip():
            raise InvalidInputError("svg input must be a non-empty string")
        if len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise PayloadTooLargeError("SVG payload exceeds size limit")
        if "<" not in payload:
            raise InvalidInputError("svg input does not look like SVG/XML markup")
    elif determined in ("text", "latex"):
        if not isinstance(payload, str):
            raise InvalidInputError(f"{determined} input must be a string")
        if len(payload) > MAX_LATEX_CHARS:
            raise PayloadTooLargeError(
                f"{determined} input exceeds {MAX_LATEX_CHARS} characters",
                details={"limit": MAX_LATEX_CHARS, "length": len(payload)})
        if not payload.strip():
            raise InvalidInputError(f"{determined} input is empty")
    else:  # pragma: no cover - guarded above
        raise UnsupportedInputError(f"unsupported input_type {determined!r}")

    return RecognitionRequest(input_type=determined, payload=payload,
                              options=options, request_id=request_id,
                              raw=dict(args), mime_type=mime)


def _payload_size(request: RecognitionRequest) -> int:
    if isinstance(request.payload, (bytes, bytearray)):
        return len(request.payload)
    return _json_size(request.payload)


def _canonicalize_hypotheses(hypotheses: List[Hypothesis], request: RecognitionRequest,
                             warnings: List[str]) -> List[Hypothesis]:
    repair = request.options.get("repair", True)
    fix_ocr = request.options.get("fix_ocr_confusions", False)
    out: List[Hypothesis] = []
    seen: Dict[str, Hypothesis] = {}
    for hyp in hypotheses:
        latex = hyp.latex.strip()
        if not latex:
            continue
        if len(latex) > MAX_LATEX_CHARS:
            warnings.append(f"provider {hyp.provider}: hypothesis too long; dropped")
            continue
        parsed: ParseResult = parse_latex(latex, repair=repair,
                                          fix_ocr_confusions=fix_ocr)
        if parsed.valid and parsed.ast is not None:
            canon = parsed.latex
            valid = True
            ast = parsed.ast
            conf = hyp.confidence
            warns = list(hyp.warnings) + list(parsed.warnings)
        else:
            canon = latex
            valid = False
            ast = hyp.ast if isinstance(hyp.ast, dict) else None
            err = parsed.errors[0].get("message", "parse error") if parsed.errors else "parse error"
            warns = list(hyp.warnings) + [f"auto-validation failed: {err}"]
            conf = hyp.confidence * 0.55
            warnings.append(f"provider {hyp.provider}: candidate failed validation ({err})")
        new_hyp = Hypothesis(latex=canon, confidence=conf, provider=hyp.provider,
                             ast=ast, valid=valid, warnings=warns,
                             metadata=dict(hyp.metadata))
        prev = seen.get(canon)
        if prev is None or new_hyp.confidence > prev.confidence:
            seen[canon] = new_hyp
    out = sorted(seen.values(), key=lambda h: (-h.confidence, -len(h.latex), h.provider))
    return out


def convert(args: Any, *, registry: Optional[ProviderRegistry] = None,
            env: Optional[Dict[str, str]] = None,
            providers: Optional[List[HandwritingProvider]] = None) -> RecognitionResult:
    """Run the input pipeline and return ranked, validated hypotheses."""
    request = prepare_request(args)
    t0 = now_ms()
    reg = registry if registry is not None else build_default_registry(env)
    if providers is not None:
        # Explicit provider objects: temporary registry overlay.
        reg = ProviderRegistry()
        for p in providers:
            reg.register(p, replace=True)
    opts = request.options
    allow_fallback = bool(opts.get("allow_fallback", True))
    pinned = opts.get("provider")
    if pinned:
        if pinned not in reg.names():
            raise ProviderNotFoundError(
                f"unknown provider {pinned!r}",
                details={"available": reg.names()})
        chain = [pinned]
        if allow_fallback:
            for name in default_provider_chain(reg, env):
                if name not in chain:
                    chain.append(name)
    else:
        chain = default_provider_chain(reg, env)
        if not chain:
            raise ProviderNotFoundError("no providers are registered")
        if not allow_fallback:
            chain = chain[:1]

    warnings: List[str] = []
    attempts: List[Dict[str, Any]] = []
    selected: Optional[Tuple[str, List[Hypothesis]]] = None
    used_chain: List[str] = []
    size = _payload_size(request)

    for name in chain:
        try:
            provider = reg.get(name)
            caps = provider.capabilities()
        except PipelineError as exc:
            attempts.append({"provider": name, "error": exc.to_dict()})
            warnings.append(f"provider {name}: {exc.message}")
            if pinned == name and not allow_fallback:
                raise
            continue
        used_chain.append(name)
        if not caps.available:
            err = {"code": "provider_unavailable", "message": "provider is not available"}
            attempts.append({"provider": name, "error": err})
            warnings.append(f"provider {name}: not available")
            if pinned == name and not allow_fallback:
                raise ProviderUnavailableError(f"provider {name!r} is not available",
                                               details={"provider": name})
            continue
        if not caps.supports(request.input_type):
            err = {"code": "unsupported_input",
                   "message": f"provider does not support input_type {request.input_type!r}"}
            attempts.append({"provider": name, "error": err})
            warnings.append(f"provider {name}: unsupported input type {request.input_type}")
            if pinned == name and not allow_fallback:
                raise UnsupportedInputError(
                    f"provider {name!r} does not support {request.input_type!r}",
                    details={"supported": list(caps.input_types)})
            continue
        if size > caps.max_payload_bytes:
            err = {"code": "payload_too_large",
                   "message": f"payload {size} bytes exceeds provider limit {caps.max_payload_bytes}"}
            attempts.append({"provider": name, "error": err})
            warnings.append(f"provider {name}: payload too large")
            if pinned == name and not allow_fallback:
                raise PayloadTooLargeError(err["message"])
            continue
        try:
            hyps = provider.recognize(request)
        except PipelineError as exc:
            attempts.append({"provider": name, "error": exc.to_dict()})
            warnings.append(f"provider {name}: {exc.code}: {exc.message}")
            if pinned == name and not allow_fallback:
                raise
            continue
        except Exception as exc:  # defensive: never let a plugin crash the server
            err = {"code": "internal_error", "message": f"{type(exc).__name__}: {exc}"}
            attempts.append({"provider": name, "error": err})
            warnings.append(f"provider {name}: internal error")
            if pinned == name and not allow_fallback:
                raise PipelineError(f"provider {name!r} failed internally: {exc}",
                                    details={"provider": name}) from exc
            continue
        if not hyps:
            attempts.append({"provider": name, "error": {"code": "empty_result",
                                                          "message": "provider returned no hypotheses"}})
            warnings.append(f"provider {name}: returned no hypotheses")
            if pinned == name and not allow_fallback:
                raise RecognitionError(f"provider {name!r} returned no hypotheses",
                                       details={"provider": name})
            continue
        selected = (name, hyps)
        break

    if selected is None:
        if len(attempts) == 1 and pinned and allow_fallback:
            # A single pinned failure with no successful fallback: keep the
            # original error code when it is informative.
            pass
        raise RecognitionError("no provider produced a valid recognition result",
                               details={"attempts": attempts,
                                        "input_type": request.input_type})

    pname, raw_hyps = selected
    ranked = _canonicalize_hypotheses(raw_hyps, request, warnings)
    min_conf = float(opts.get("min_confidence", 0.0))
    filtered = [h for h in ranked if h.confidence >= min_conf]
    if not filtered:
        raise RecognitionError(
            f"no candidate met min_confidence={min_conf}",
            details={"best_confidence": ranked[0].confidence if ranked else 0.0,
                     "min_confidence": min_conf, "provider": pname})
    max_alts = int(opts.get("max_alternatives", 3))
    kept = filtered[:1 + max_alts]
    if not opts.get("return_ast", True):
        for h in kept:
            h.ast = None
    if opts.get("strict_ast", False):
        if not kept[0].valid:
            raise RecognitionError(
                "strict_ast requested but the best hypothesis failed validation",
                details={"latex": kept[0].latex,
                         "warnings": kept[0].warnings})
    elapsed = now_ms() - t0
    result = RecognitionResult(
        hypotheses=kept,
        provider_chain=used_chain or list(chain),
        warnings=warnings,
        elapsed_ms=elapsed,
        request_id=request.request_id,
        input_type=request.input_type,
    )
    if not opts.get("return_ast", True):
        # Also strip nested ASTs from to_dict via best.ast None already; ensure
        # every hypothesis is stripped.
        for h in result.hypotheses:
            h.ast = None
    return result


def list_providers(*, registry: Optional[ProviderRegistry] = None,
                   env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    reg = registry if registry is not None else build_default_registry(env)
    chain = default_provider_chain(reg, env)
    return {
        "providers": reg.describe(),
        "default_chain": chain,
        "input_types": list(INPUT_TYPES),
        "image_mime_types": sorted(IMAGE_MIME_TYPES),
    }


def normalize_latex_tool(args: Any) -> Dict[str, Any]:
    """Backing implementation for the ``normalize_equation_latex`` tool."""
    if not isinstance(args, dict):
        raise InvalidInputError("arguments must be a JSON object")
    allowed = {"latex", "repair", "fix_ocr_confusions", "include_openmath", "strict"}
    unknown = sorted(set(args) - allowed)
    if unknown:
        raise InvalidInputError(f"unknown argument(s): {', '.join(unknown)}")
    latex = args.get("latex")
    if not isinstance(latex, str) or not latex.strip():
        raise InvalidInputError("'latex' must be a non-empty string")
    repair = args.get("repair", True)
    fix = args.get("fix_ocr_confusions", False)
    include_openmath = args.get("include_openmath", True)
    strict = args.get("strict", False)
    for key, val in (("repair", repair), ("fix_ocr_confusions", fix),
                     ("include_openmath", include_openmath), ("strict", strict)):
        if not isinstance(val, bool):
            raise InvalidInputError(f"{key} must be boolean")
    norm = normalize_latex(latex, repair=repair, fix_ocr_confusions=fix)
    parsed = parse_latex(latex, repair=repair, fix_ocr_confusions=fix, strict=strict)
    out: Dict[str, Any] = {
        "input": latex,
        "latex": parsed.latex if parsed.valid else norm.latex,
        "normalized_latex": norm.latex,
        "valid": parsed.valid,
        "ast": parsed.ast,
        "quality": round(parsed.quality, 4),
        "warnings": list(norm.warnings) + list(parsed.warnings),
        "changes": list(norm.changes),
        "errors": list(parsed.errors),
    }
    if include_openmath:
        out["openmath"] = to_openmath(parsed.ast) if (parsed.valid and parsed.ast) else None
    return out


def fingerprint_request(args: Any) -> str:
    """Return the SHA-256 fingerprint used to match fixture provider entries."""
    return prepare_request(args).fingerprint()
