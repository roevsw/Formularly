"""Canonical JSON, content digests and equation-payload classification.

The payload contract handled here is the JSON document stored next to a
Formularly equation (in ``customXml`` parts or in PNG/SVG text metadata)::

    {
      "format": "formularly-equation",
      "version": 1,
      "id": "eq_0123456789AB",
      "rev": 3,
      "kind": "inline",
      "ast": {"type": "math", "style": "inline", "children": []},
      "meta": {"width": 42.0, "height": 18.0, "baseline": 5.0},
      "sha256": "<64 hex digits>"
    }

``sha256`` is the SHA-256 of the canonical JSON serialisation of the record
with the digest fields removed.  Canonical JSON uses sorted keys, compact
separators, UTF-8 text without ASCII escaping, and integral floating-point
numbers written as integers so the same bytes are produced by the Python and
JavaScript serialisers.

Bare records (an object with an ``ast`` and no ``format``) are accepted as
unsigned payloads from older documents.  The digest is tamper evidence, not a
signature: anyone who can rewrite the document can compute a new digest, so
authenticity has to come from the document trust store.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Optional, Tuple

from .errors import PayloadError
from .limits import PayloadLimits, DEFAULT_LIMITS

FORMAT_NAME = "formularly-equation"
FORMAT_VERSION = 1
FORMAT_MARKERS = frozenset({"formularly-equation", "formularly", "eqe.equation/1"})
DIGEST_FIELDS = ("sha256", "integrity", "signature")
KINDS = frozenset({"inline", "display"})
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*\Z")
HEX64 = re.compile(r"^[0-9a-f]{64}\Z")
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_CANONICAL_INT_BITS = 4096
MAX_SAFE_FLOAT_INT = 2 ** 53


def canonicalize(value: Any, *, limits: Optional[PayloadLimits] = None) -> Any:
    """Return a JSON-safe copy normalised for hashing.

    Keys are sorted; integral floats within the exactly representable range
    become integers; ``-0.0`` becomes ``0``.
    """
    lim = limits or DEFAULT_LIMITS.payload
    return _normalize(value, 0, lim)


def _normalize(value: Any, depth: int, lim: PayloadLimits) -> Any:
    if depth > lim.max_depth:
        raise PayloadError("payload.too_deep", f"nesting deeper than {lim.max_depth}")
    if value is None or isinstance(value, (bool, str)):
        if isinstance(value, str) and len(value) > lim.max_string_length:
            raise PayloadError("payload.string_too_long", "string exceeds limit")
        return value
    if isinstance(value, int):
        if value.bit_length() > MAX_CANONICAL_INT_BITS:
            raise PayloadError("payload.number_too_large", "integer is too large")
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise PayloadError("payload.json.non_finite", "non-finite number")
        if value == 0:
            return 0
        if value.is_integer() and abs(value) <= MAX_SAFE_FLOAT_INT:
            return int(value)
        return value
    if isinstance(value, dict):
        if len(value) > lim.max_keys_per_object:
            raise PayloadError("payload.too_many_keys", "object has too many keys")
        out = {}
        for key in sorted(value, key=lambda k: str(k)):
            if not isinstance(key, str):
                raise PayloadError("payload.unsupported_type", "object keys must be strings")
            if len(key) > lim.max_key_length:
                raise PayloadError("payload.key_too_long", "key exceeds limit")
            out[key] = _normalize(value[key], depth + 1, lim)
        return out
    if isinstance(value, (list, tuple)):
        if len(value) > lim.max_array_items:
            raise PayloadError("payload.too_many_items", "array exceeds limit")
        return [_normalize(item, depth + 1, lim) for item in value]
    raise PayloadError("payload.unsupported_type", f"cannot serialise {type(value).__name__}")


def _canonical_number(value: Any) -> str:
    """Format a number the way the Python and JavaScript serialisers agree.

    Integers are written without a fractional part; floats use up to twelve
    decimal places with trailing zeros removed, matching ``toFixed(12)`` in the
    browser and the picture-payload serialiser.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(float(value)):
        raise PayloadError("payload.json.non_finite", "non-finite number")
    if value == 0:
        return "0"
    text = f"{float(value):.12f}".rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def _dumps_canonical(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return _canonical_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_dumps_canonical(item) for item in value) + "]"
    if isinstance(value, dict):
        parts = []
        for key in sorted(value):
            if not isinstance(key, str):
                raise PayloadError("payload.unsupported_type", "object keys must be strings")
            parts.append(json.dumps(key, ensure_ascii=False) + ":" + _dumps_canonical(value[key]))
        return "{" + ",".join(parts) + "}"
    raise PayloadError("payload.unsupported_type", f"cannot serialise {type(value).__name__}")


def canonical_json(value: Any, *, limits: Optional[PayloadLimits] = None) -> bytes:
    """Canonical UTF-8 JSON bytes for ``value``."""
    normalised = canonicalize(value, limits=limits)
    return _dumps_canonical(normalised).encode("utf-8")


_EXPONENT_RE = re.compile(r"e([+-])0*(\d+)")


def _canonical_number_short(value: Any) -> str:
    """Format a number with the shortest exact decimal form.

    This matches the editor's canonical JSON: integral values lose the
    fractional part, other floats use Python's shortest representation with a
    lower-case exponent and no leading zero, and ``e+``/``e-`` keep their sign.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(float(value)):
        raise PayloadError("payload.json.non_finite", "non-finite number")
    if value == 0:
        return "0"
    if float(value).is_integer() and abs(float(value)) < 1e21:
        return str(int(value))
    text = repr(float(value))
    return _EXPONENT_RE.sub(
        lambda m: "e" + ("-" if m.group(1) == "-" else "+") + m.group(2), text)


def _dumps_short(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return _canonical_number_short(value)
    if isinstance(value, str):
        if "\x00" in value:
            raise PayloadError("payload.schema.nul", "NUL characters are not allowed in payload strings")
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_dumps_short(item) for item in value) + "]"
    if isinstance(value, dict):
        parts = []
        for key in sorted(value):
            if not isinstance(key, str):
                raise PayloadError("payload.unsupported_type", "object keys must be strings")
            if "\x00" in key:
                raise PayloadError("payload.schema.nul", "NUL characters are not allowed in object keys")
            parts.append(json.dumps(key, ensure_ascii=False) + ":" + _dumps_short(value[key]))
        return "{" + ",".join(parts) + "}"
    raise PayloadError("payload.unsupported_type", f"cannot serialise {type(value).__name__}")


def canonical_json_short(value: Any, *, limits: Optional[PayloadLimits] = None) -> bytes:
    """Canonical JSON bytes using the editor's shortest exact numbers."""
    normalised = canonicalize(value, limits=limits)
    return _dumps_short(normalised).encode("utf-8")


def ast_digest_short(ast: Any, *, limits: Optional[PayloadLimits] = None) -> str:
    """SHA-256 of the canonical AST with shortest exact numbers."""
    return sha256_hex(canonical_json_short(ast, limits=limits))


def payload_hash_short(record: dict, *, limits: Optional[PayloadLimits] = None) -> str:
    """SHA-256 of a record with ``hashes.payload`` removed (editor canonical form)."""
    body = dict(record)
    hashes = dict(body.get("hashes") or {})
    hashes.pop("payload", None)
    body["hashes"] = hashes
    return sha256_hex(canonical_json_short(body, limits=limits))


def sha256_hex(data: Any) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def ast_digest(ast: Any, *, limits: Optional[PayloadLimits] = None) -> str:
    """SHA-256 of the canonical AST alone."""
    return sha256_hex(canonical_json(ast, limits=limits))


def strip_digest(record: dict) -> dict:
    """Copy ``record`` without the digest fields that are excluded from hashing."""
    return {k: v for k, v in record.items() if k not in DIGEST_FIELDS}


def record_digest(record: dict, *, limits: Optional[PayloadLimits] = None) -> str:
    """SHA-256 of a record with its digest fields removed."""
    return sha256_hex(canonical_json(strip_digest(record), limits=limits))


def extract_digest(record: dict) -> Tuple[Optional[str], Optional[str]]:
    """Return ``(digest, problem_code)`` for the digest stored in ``record``."""
    found = []
    if "sha256" in record:
        value = record.get("sha256")
        if not isinstance(value, str):
            return None, "payload.digest_invalid"
        found.append(value.strip().lower())
    if "integrity" in record:
        integ = record.get("integrity")
        if not isinstance(integ, dict):
            return None, "payload.digest_invalid"
        alg = integ.get("algorithm", "sha256")
        if not isinstance(alg, str) or alg.lower().replace("-", "") != "sha256":
            return None, "payload.digest_algorithm"
        value = integ.get("digest", integ.get("sha256", integ.get("value")))
        if not isinstance(value, str):
            return None, "payload.digest_invalid"
        found.append(value.strip().lower())
    if "signature" in record:
        sig = record.get("signature")
        # A signature blob is not a SHA-256 digest; a string digest in that
        # field is still checked so old documents remain verifiable.
        if isinstance(sig, str) and HEX64.match(sig.strip().lower()):
            found.append(sig.strip().lower())
        elif sig not in (None, "", {}, []):
            return None, "payload.signature_unsupported"
    if not found:
        return None, None
    if len(set(found)) > 1:
        return None, "payload.digest_conflict"
    digest = found[0]
    if not HEX64.match(digest):
        return None, "payload.digest_invalid"
    return digest, None


def seal_payload(record: dict, *, limits: Optional[PayloadLimits] = None) -> dict:
    """Return a copy of ``record`` with a canonical ``sha256`` digest."""
    if not isinstance(record, dict):
        raise PayloadError("payload.schema.not_object", "payload must be a JSON object")
    out = dict(record)
    out.pop("integrity", None)
    out.pop("signature", None)
    out.pop("sha256", None)
    out.setdefault("format", FORMAT_NAME)
    out.setdefault("version", FORMAT_VERSION)
    out["sha256"] = record_digest(out, limits=limits)
    return out


def seal_payload_bytes(record: dict, *, limits: Optional[PayloadLimits] = None) -> bytes:
    """Canonical JSON bytes of :func:`seal_payload`."""
    return canonical_json(seal_payload(record, limits=limits), limits=limits)


# ---------------------------------------------------------------------------
# JSON parsing with limits
# ---------------------------------------------------------------------------

def _prescan_json_depth(text: str, max_depth: int) -> int:
    """Walk the JSON text once to reject pathological nesting before parsing."""
    depth = 0
    max_seen = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                raise PayloadError("payload.too_deep", f"nesting deeper than {max_depth}")
            if depth > max_seen:
                max_seen = depth
        elif ch in "}]":
            depth -= 1
    return max_seen


def _make_hooks(lim: PayloadLimits):
    def object_pairs_hook(pairs):
        if len(pairs) > lim.max_keys_per_object:
            raise PayloadError("payload.too_many_keys", "object has too many keys")
        out = {}
        for key, value in pairs:
            if len(key) > lim.max_key_length:
                raise PayloadError("payload.key_too_long", "key exceeds limit")
            if key in out:
                raise PayloadError("payload.json.duplicate_key", f"duplicate key {key!r}")
            out[key] = value
        return out

    def parse_int(text):
        digits = text.lstrip("+-")
        if len(digits) > lim.max_number_digits:
            raise PayloadError("payload.number_too_large", "integer has too many digits")
        return int(text)

    def parse_float(text):
        mantissa = re.split(r"[eE]", text, maxsplit=1)[0].lstrip("+-").replace(".", "")
        if len(mantissa) > lim.max_number_digits:
            raise PayloadError("payload.number_too_large", "number has too many digits")
        value = float(text)
        if not math.isfinite(value):
            raise PayloadError("payload.number_too_large", "number is out of range")
        return value

    def parse_constant(text):
        raise PayloadError("payload.json.non_finite", f"non-finite constant {text!r}")

    return object_pairs_hook, parse_int, parse_float, parse_constant


def measure_json(value: Any, limits: Optional[PayloadLimits] = None) -> dict:
    """Validate node/string limits and return statistics for a parsed value."""
    lim = limits or DEFAULT_LIMITS.payload
    nodes = 0
    max_depth = 0
    max_string = 0
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > lim.max_nodes:
            raise PayloadError("payload.too_many_nodes", f"more than {lim.max_nodes} nodes")
        if depth > lim.max_depth:
            raise PayloadError("payload.too_deep", f"nesting deeper than {lim.max_depth}")
        if depth > max_depth:
            max_depth = depth
        if isinstance(item, dict):
            if len(item) > lim.max_keys_per_object:
                raise PayloadError("payload.too_many_keys", "object has too many keys")
            for key, value in item.items():
                if len(key) > lim.max_key_length:
                    raise PayloadError("payload.key_too_long", "key exceeds limit")
                if len(key) > max_string:
                    max_string = len(key)
                stack.append((value, depth + 1))
        elif isinstance(item, list):
            if len(item) > lim.max_array_items:
                raise PayloadError("payload.too_many_items", "array exceeds limit")
            for value in item:
                stack.append((value, depth + 1))
        elif isinstance(item, str):
            if len(item) > lim.max_string_length:
                raise PayloadError("payload.string_too_long", "string exceeds limit")
            if len(item) > max_string:
                max_string = len(item)
        elif isinstance(item, int) and not isinstance(item, bool):
            if item.bit_length() > MAX_CANONICAL_INT_BITS:
                raise PayloadError("payload.number_too_large", "integer is too large")
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise PayloadError("payload.json.non_finite", "non-finite number")
    return {"nodes": nodes, "max_depth": max_depth, "max_string": max_string}


def parse_json_payload(data: Any, limits: Optional[PayloadLimits] = None) -> Any:
    """Decode JSON bytes/str under the payload limits."""
    lim = limits or DEFAULT_LIMITS.payload
    if isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
        if len(raw) > lim.max_bytes:
            raise PayloadError("payload.too_large", f"payload exceeds {lim.max_bytes} bytes")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PayloadError("payload.encoding", f"payload is not UTF-8: {exc}") from exc
    elif isinstance(data, str):
        text = data
        if len(text.encode("utf-8", "surrogatepass")) > lim.max_bytes:
            raise PayloadError("payload.too_large", f"payload exceeds {lim.max_bytes} bytes")
    else:
        raise PayloadError("payload.encoding", "payload must be bytes or text")
    if text.startswith("\ufeff"):
        text = text[1:]
    _prescan_json_depth(text, lim.max_depth)
    hook, parse_int, parse_float, parse_constant = _make_hooks(lim)
    try:
        value = json.loads(text, object_pairs_hook=hook, parse_int=parse_int,
                           parse_float=parse_float, parse_constant=parse_constant)
    except PayloadError:
        raise
    except (json.JSONDecodeError, RecursionError, UnicodeError) as exc:
        raise PayloadError("payload.json.invalid", str(exc)) from exc
    except ValueError as exc:
        raise PayloadError("payload.json.invalid", str(exc)) from exc
    measure_json(value, lim)
    return value


# ---------------------------------------------------------------------------
# Schema checks and verdicts
# ---------------------------------------------------------------------------

@dataclass
class PayloadVerdict:
    status: str                      # own | tampered | damaged | foreign | unknown
    reasons: Tuple[str, ...] = ()
    integrity: str = "absent"        # verified | mismatch | absent | invalid
    digest: Optional[str] = None     # computed canonical digest
    stored_digest: Optional[str] = None
    id: Optional[str] = None
    rev: Optional[int] = None
    kind: Optional[str] = None
    bytes_in: int = 0
    record: Optional[dict] = field(default=None, repr=False)
    details: Tuple[str, ...] = ()

    @property
    def safe_record(self) -> Optional[dict]:
        """The decoded record, only when the verdict is ``own``."""
        return self.record if self.status == "own" else None

    @property
    def trusted(self) -> bool:
        return self.status == "own"

    def to_dict(self, *, include_record: bool = False) -> dict:
        out = {
            "status": self.status,
            "reasons": list(self.reasons),
            "integrity": self.integrity,
            "digest": self.digest,
            "stored_digest": self.stored_digest,
            "id": self.id,
            "rev": self.rev,
            "kind": self.kind,
            "bytes": self.bytes_in,
        }
        if self.details:
            out["details"] = list(self.details)
        if include_record and self.record is not None:
            out["record"] = self.record
        return out


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_record(record: dict, lim: PayloadLimits, *, strict: bool) -> list:
    issues = []

    def add(code, msg=""):
        issues.append((code, msg))

    fmt = record.get("format")
    if fmt is not None:
        if not isinstance(fmt, str) or not (fmt in FORMAT_MARKERS or fmt.startswith("formularly-")):
            add("payload.format_unknown", f"unknown format {fmt!r}")
    if "version" in record:
        ver = record.get("version")
        if not isinstance(ver, int) or isinstance(ver, bool) or not (1 <= ver <= 99):
            add("payload.schema.version", "version must be an integer between 1 and 99")
    if "id" in record:
        ident = record.get("id")
        if (not isinstance(ident, str) or not (1 <= len(ident) <= lim.max_id_length)
                or not ID_PATTERN.match(ident)):
            add("payload.schema.id", "id must be a short identifier")
    elif strict:
        add("payload.schema.id_missing", "id is required")
    if "rev" in record:
        rev = record.get("rev")
        if not isinstance(rev, int) or isinstance(rev, bool) or not (0 <= rev <= lim.max_rev):
            add("payload.schema.rev", "rev must be a non-negative integer")
    elif strict:
        add("payload.schema.rev_missing", "rev is required")
    if "kind" in record:
        if record.get("kind") not in KINDS:
            add("payload.schema.kind", "kind must be inline or display")
    elif strict:
        add("payload.schema.kind_missing", "kind is required")
    ast = record.get("ast")
    if not isinstance(ast, dict):
        add("payload.schema.ast", "ast must be a JSON object")
    else:
        ast_type = ast.get("type")
        if ast_type is not None and ast_type != "math":
            add("payload.schema.ast_type", "ast root type must be math")
        if "children" in ast and not isinstance(ast.get("children"), list):
            add("payload.schema.ast_children", "ast children must be a list")
        if "version" in ast and (not isinstance(ast.get("version"), int)
                                 or isinstance(ast.get("version"), bool)):
            add("payload.schema.ast_version", "ast version must be an integer")
        for key in ("width", "height"):
            if key in ast:
                add("payload.schema.ast_layout", "layout numbers belong in meta")
    for key in ("meta", "metadata", "style", "anchor", "assets", "extra", "render"):
        if key in record and not isinstance(record.get(key), dict):
            add("payload.schema.meta", f"{key} must be a JSON object")
    if "numbering" in record and record.get("numbering") is not None \
            and not isinstance(record.get("numbering"), dict):
        add("payload.schema.meta", "numbering must be a JSON object or null")
    for key in ("latex",):
        if key in record and record.get(key) is not None and not isinstance(record.get(key), str):
            add("payload.schema.text", f"{key} must be a string or null")
    for key in ("created", "updated"):
        if key in record and not isinstance(record.get(key), str):
            add("payload.schema.text", f"{key} must be a string")
    if "schema" in record and not isinstance(record.get("schema"), str):
        add("payload.schema.version", "schema must be a string")
    if "ast_sha256" in record:
        stored_ast = record.get("ast_sha256")
        if not isinstance(stored_ast, str) or not HEX64.match(stored_ast.lower()):
            add("payload.schema.ast_hash", "ast_sha256 must be a SHA-256 hex digest")
        elif isinstance(ast := record.get("ast"), dict):
            try:
                if ast_digest(ast, limits=lim) != stored_ast.lower():
                    add("payload.ast_hash_mismatch", "ast_sha256 does not match the AST")
            except PayloadError as exc:
                add(exc.code, str(exc))
    for key in ("width", "height", "baseline"):
        container = record.get("meta") if isinstance(record.get("meta"), dict) else {}
        for source in (record, container):
            if key in source:
                val = source[key]
                if not _is_number(val) or not math.isfinite(val) or val < 0 or val > 1e7:
                    add("payload.schema.size", f"{key} must be a finite non-negative number")
    if "source" in record:
        src = record.get("source")
        if not isinstance(src, str) or len(src) > 128:
            add("payload.schema.source", "source must be a short string")
    for key in ("semantic_hash", "format_hash", "ommlSha256"):
        if key in record and record.get(key) not in (None, ""):
            val = record.get(key)
            if not isinstance(val, str) or not HEX64.match(val.lower()):
                add("payload.schema.hash", f"{key} must be a SHA-256 hex digest")
    return issues


def _claims_own(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    fmt = obj.get("format")
    if isinstance(fmt, str) and (fmt in FORMAT_MARKERS or fmt.startswith("formularly")):
        return True
    if "ast" in obj or "equation" in obj:
        return True
    return False


def verify_record(record: Any, *, limits: Optional[PayloadLimits] = None,
                  expected_digest: Optional[str] = None) -> PayloadVerdict:
    """Validate a decoded payload record and check its stored digest."""
    lim = limits or DEFAULT_LIMITS.payload
    if not isinstance(record, dict):
        return PayloadVerdict("damaged", ("payload.schema.not_object",))
    strict = isinstance(record.get("format"), str) and record.get("format") in FORMAT_MARKERS
    issues = _validate_record(record, lim, strict=strict)
    reasons = [code for code, _ in issues]
    details = [msg for _, msg in issues if msg]
    stored, problem = extract_digest(record)
    if problem:
        reasons.append(problem)
    computed = None
    try:
        computed = record_digest(record, limits=lim)
    except PayloadError as exc:
        reasons.append(exc.code)
        details.append(str(exc))
    integrity = "absent"
    hashes = record.get("hashes")
    hashes_payload = None
    if hashes is not None and not isinstance(hashes, dict):
        reasons.append("payload.schema.hash")
    if isinstance(hashes, dict):
        for key in ("ast", "semantic", "format", "payload"):
            if key in hashes and not (isinstance(hashes.get(key), str)
                                      and HEX64.match(hashes.get(key).lower())):
                reasons.append("payload.schema.hash")
        hp = hashes.get("payload")
        if isinstance(hp, str) and HEX64.match(hp.lower()):
            hashes_payload = hp.lower()
            try:
                short_digest = payload_hash_short(record, limits=lim)
            except PayloadError as exc:
                reasons.append(exc.code)
                details.append(str(exc))
            else:
                if short_digest != hashes_payload:
                    reasons.append("payload.digest_mismatch")
                    integrity = "mismatch"
                elif integrity != "mismatch":
                    integrity = "verified"
                if stored is None:
                    stored = hashes_payload
                    computed = short_digest
        ha = hashes.get("ast")
        if (isinstance(ha, str) and HEX64.match(ha.lower())
                and isinstance(record.get("ast"), dict)):
            try:
                short_ast = ast_digest_short(record["ast"], limits=lim)
            except PayloadError as exc:
                reasons.append(exc.code)
            else:
                if short_ast != ha.lower():
                    reasons.append("payload.ast_hash_mismatch")
    expected = None
    if expected_digest is not None:
        if not isinstance(expected_digest, str) or not HEX64.match(expected_digest.strip().lower()):
            reasons.append("payload.digest_invalid")
        else:
            expected = expected_digest.strip().lower()
    target = stored or expected
    if target is not None and computed is not None and stored is not None and expected is not None:
        if stored != expected:
            reasons.append("payload.digest_conflict")
    if target is not None and computed is not None:
        if computed == target and not problem:
            integrity = "verified"
        elif computed != target:
            integrity = "mismatch"
            reasons.append("payload.digest_mismatch")
        else:
            integrity = "invalid"
    elif problem:
        integrity = "invalid"

    ident = record.get("id") if isinstance(record.get("id"), str) else None
    rev = record.get("rev") if isinstance(record.get("rev"), int) and not isinstance(record.get("rev"), bool) else None
    kind = record.get("kind") if record.get("kind") in KINDS else None
    if reasons:
        # A digest or AST-hash mismatch is tampered evidence when the structure
        # is otherwise valid; schema and malformed-digest problems are damage.
        structural = [r for r in reasons
                      if r not in ("payload.digest_mismatch", "payload.ast_hash_mismatch")]
        status = "tampered" if integrity == "mismatch" and not structural and not problem else "damaged"
        return PayloadVerdict(status, tuple(dict.fromkeys(reasons)), integrity,
                              computed, stored or expected, ident, rev, kind, 0, record,
                              tuple(details))
    return PayloadVerdict("own", (), integrity, computed, stored or expected, ident, rev,
                          kind, 0, record, tuple(details))


def classify_bytes(data: Any, *, limits: Optional[PayloadLimits] = None,
                   expected_digest: Optional[str] = None) -> PayloadVerdict:
    """Classify bytes (or text) as an own, tampered, damaged or foreign payload."""
    lim = limits or DEFAULT_LIMITS.payload
    if isinstance(data, str):
        raw = data.encode("utf-8", "replace")
    elif isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    else:
        return PayloadVerdict("unknown", ("payload.unsupported_input",))
    size = len(raw)
    if size == 0:
        return PayloadVerdict("unknown", ("payload.empty",), bytes_in=0)
    stripped = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
    # Foreign containers are recognised before the JSON decoder sees them.
    if stripped.startswith(OLE_MAGIC):
        reasons = ["payload.foreign.ole"]
        if ("Formularly.Equation".encode("utf-16le") in raw
                or b"Formularly.Equation" in raw):
            reasons.append("payload.foreign.ole_formularly")
        if ("Equation.DSMT4".encode("utf-16le") in raw or b"Equation.DSMT4" in raw
                or b"Equation Native" in raw or b"\x4d\x61\x74\x68\x54\x79\x70\x65" in raw):
            reasons.append("payload.foreign.mtef")
        return PayloadVerdict("foreign", tuple(reasons), bytes_in=size)
    if stripped.startswith(b"PK\x03\x04"):
        return PayloadVerdict("foreign", ("payload.foreign.zip",), bytes_in=size)
    if stripped[:5] == b"{\\rtf":
        return PayloadVerdict("foreign", ("payload.foreign.rtf",), bytes_in=size)
    head = _sniff_text(raw).lstrip()
    if head.startswith("<"):
        low = head[:8192].lower()
        if "<html" in low or "<!doctype html" in low:
            return PayloadVerdict("foreign", ("payload.foreign.html",), bytes_in=size)
        if "omath" in low or "officedocument/2006/math" in low:
            return PayloadVerdict("foreign", ("payload.foreign.omml",), bytes_in=size)
        if "<svg" in low:
            return PayloadVerdict("foreign", ("payload.foreign.svg",), bytes_in=size)
        return PayloadVerdict("foreign", ("payload.foreign.xml",), bytes_in=size)
    if size > lim.max_bytes:
        return PayloadVerdict("damaged", ("payload.too_large",), bytes_in=size)
    try:
        obj = parse_json_payload(raw, lim)
    except PayloadError as exc:
        reason = exc.code
        if reason in ("payload.too_large", "payload.too_deep", "payload.too_many_nodes",
                      "payload.string_too_long", "payload.key_too_long",
                      "payload.too_many_keys", "payload.too_many_items",
                      "payload.number_too_large"):
            return PayloadVerdict("damaged", (reason,), bytes_in=size, details=(str(exc),))
        text = stripped[:2048].decode("utf-8", "ignore")
        if _claims_own_text(text) or stripped[:1] in (b"{", b"["):
            return PayloadVerdict("damaged", (reason,), bytes_in=size, details=(str(exc),))
        return PayloadVerdict("unknown", (reason,), bytes_in=size, details=(str(exc),))
    if not isinstance(obj, dict):
        if isinstance(obj, list):
            return PayloadVerdict("unknown", ("payload.unknown_json",), bytes_in=size)
        return PayloadVerdict("unknown", ("payload.unknown_json",), bytes_in=size)
    # A wrapper envelope may carry the record under "payload".
    inner = obj.get("payload")
    fmt = obj.get("format")
    if (isinstance(inner, dict) and isinstance(fmt, str)
            and (fmt in FORMAT_MARKERS or fmt.startswith("formularly-"))
            and "ast" not in obj):
        outer_problem = None
        stored_outer, problem = extract_digest(obj)
        if problem:
            outer_problem = problem
        elif stored_outer is not None:
            try:
                computed_outer = record_digest(obj, limits=lim)
            except PayloadError as exc:
                outer_problem = exc.code
            else:
                if computed_outer != stored_outer:
                    verdict = verify_record(inner, limits=lim, expected_digest=expected_digest)
                    reasons = ("envelope.digest_mismatch",) + verdict.reasons
                    return PayloadVerdict("tampered", tuple(dict.fromkeys(reasons)), "mismatch",
                                          verdict.digest, stored_outer, verdict.id, verdict.rev,
                                          verdict.kind, size, inner, verdict.details)
        if outer_problem:
            return PayloadVerdict("damaged", (outer_problem,), bytes_in=size, record=inner)
        verdict = verify_record(inner, limits=lim, expected_digest=expected_digest)
        verdict.bytes_in = size
        return verdict
    if not _claims_own(obj):
        if isinstance(fmt, str):
            return PayloadVerdict("foreign", ("payload.foreign.json",), bytes_in=size)
        return PayloadVerdict("unknown", ("payload.unknown_json",), bytes_in=size)
    verdict = verify_record(obj, limits=lim, expected_digest=expected_digest)
    verdict.bytes_in = size
    return verdict


def _sniff_text(raw: bytes) -> str:
    """Decode enough of a byte string to recognise XML/HTML in UTF-8 or UTF-16."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw[:16384].decode("utf-16", "ignore")
    if raw[:3] == b"\xef\xbb\xbf":
        raw = raw[3:]
    return raw[:8192].decode("utf-8", "ignore")


def _claims_own_text(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in ('"ast"', '"format"', '"schema"', '"payload"', '"equation"'))


def verify_payload(data: Any, *, limits: Optional[PayloadLimits] = None,
                   expected_digest: Optional[str] = None) -> PayloadVerdict:
    """Classify bytes, text or an already-decoded record."""
    if isinstance(data, dict):
        return verify_record(data, limits=limits, expected_digest=expected_digest)
    return classify_bytes(data, limits=limits, expected_digest=expected_digest)
