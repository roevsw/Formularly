"""The canonical Formularly equation payload used on the clipboard.

Every clipboard flavour is a view of one of these payloads.  The JSON form is
canonical (sorted keys, compact separators, UTF-8) so two programs that hold
the same equation produce identical bytes and the same content hash.

Layout::

    {
      "format": "formularly-equation",
      "version": 1,
      "id": "eq_7K3M9Q2XAB4C",
      "rev": 4,
      "kind": "inline",
      "ast": { ... editor AST ... },
      "latex": "x=\\\\frac{-b\\\\pm\\\\sqrt{b^2-4ac}}{2a}",
      "sha256": "<64 hex characters>",
      "size": {"width": 96.3, "height": 34.6, "baseline": 12.0, "unit": "pt"},
      "source": "editor",
      "created": "2026-01-02T03:04:05Z",
      "updated": "2026-01-02T03:04:05Z",
      "metadata": {"title": "...", "description": "..."}
    }

``size.baseline`` is the distance in points from the bottom edge of the
rendered picture to the text baseline, i.e. how far an inline picture has to
be lowered to sit on the baseline.  Unknown top-level keys are preserved and
written back unchanged.
"""
from __future__ import annotations

import base64
import copy
import datetime as _dt
import hashlib
import json
import math
import re
import secrets
from typing import Any, Dict, List, Optional

FORMAT = "formularly-equation"
VERSION = 1
MIME = "application/x-formularly-equation+json"
EDITOR_MIME = "application/x-equation-editor+json"

KINDS = ("inline", "display")

_ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

# Keys that have a defined meaning in the payload; everything else is kept in
# ``extra`` and written back at the top level.
_KNOWN_KEYS = (
    "format", "version", "id", "rev", "kind", "ast", "latex", "sha256",
    "size", "source", "created", "updated", "style", "numbering", "metadata",
)

_UNSET = object()


class PayloadError(ValueError):
    """Raised when a value cannot be read as an equation payload."""

    def __init__(self, message: str, issues: Optional[List[Dict[str, str]]] = None):
        super().__init__(message)
        self.issues = list(issues or [])


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def utcnow() -> str:
    """Current UTC time as ``YYYY-MM-DDTHH:MM:SSZ``."""
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_equation_id() -> str:
    """A new stable, URL-safe equation id: ``eq_`` plus 12 Crockford characters."""
    return "eq_" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(12))


def is_valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_ID_RE.match(value))


def b64url_encode(data: bytes) -> str:
    """Base64url without padding; safe inside attributes, RTF and PNG text."""
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_decode(text: Any) -> bytes:
    """Decode base64url or standard base64, with or without padding."""
    if isinstance(text, bytes):
        text = text.decode("ascii", "strict")
    cleaned = "".join(str(text).split())
    if not cleaned:
        raise ValueError("empty base64 payload")
    cleaned = cleaned.replace("-", "+").replace("_", "/").rstrip("=")
    pad = (-len(cleaned)) % 4
    try:
        return base64.b64decode(cleaned + "=" * pad, validate=True)
    except Exception as exc:  # noqa: BLE001 - re-raised as ValueError
        raise ValueError("invalid base64 payload") from exc


def _normalise_numbers(value: Any) -> Any:
    """Make floats with integral values integers so Python and JS agree byte for byte."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite number in equation payload")
        if value.is_integer():
            return int(value)
        return value
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("equation payload keys must be strings")
            out[key] = _normalise_numbers(item)
        return out
    if isinstance(value, (list, tuple)):
        return [_normalise_numbers(item) for item in value]
    raise TypeError("value of type %s is not JSON serialisable" % type(value).__name__)


def canonical_json(value: Any) -> str:
    """Deterministic compact JSON (sorted keys, UTF-8 friendly, no NaN)."""
    return json.dumps(
        _normalise_numbers(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_json_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def content_hash(ast: Any, kind: str = "display") -> str:
    """SHA-256 over the semantic content (AST + inline/display kind)."""
    if kind not in KINDS:
        kind = "display"
    body = canonical_json_bytes({"ast": ast, "kind": kind})
    return hashlib.sha256(body).hexdigest()


def _fmt_issue(code: str, path: str, message: str) -> Dict[str, str]:
    return {"code": code, "path": path, "message": message}


# ---------------------------------------------------------------------------
# Size record
# ---------------------------------------------------------------------------

_SIZE_ALIASES = {
    "width": "width", "w": "width",
    "height": "height", "h": "height",
    "baseline": "baseline", "depth": "baseline", "drop": "baseline",
    "unit": "unit", "units": "unit",
}


def normalise_size(size: Any, issues: Optional[List[Dict[str, str]]] = None) -> Optional[Dict[str, Any]]:
    """Normalise a rendered-size record; returns ``None`` when it is unusable."""
    if size is None:
        return None
    if not isinstance(size, dict):
        if issues is not None:
            issues.append(_fmt_issue("bad_size", "size", "size must be an object"))
        return None
    values: Dict[str, Any] = {}
    for key, value in size.items():
        canonical = _SIZE_ALIASES.get(str(key).lower())
        if canonical is None:
            continue
        values[canonical] = value
    out: Dict[str, Any] = {}
    ok = True
    for field in ("width", "height"):
        raw = values.get(field)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(float(raw)) or raw < 0:
            ok = False
            if issues is not None:
                issues.append(_fmt_issue("bad_size", "size." + field, "%s must be a non-negative number" % field))
            break
        out[field] = raw
    if not ok:
        return None
    baseline = values.get("baseline", 0)
    if isinstance(baseline, bool) or not isinstance(baseline, (int, float)) \
            or not math.isfinite(float(baseline)) or baseline < 0:
        if issues is not None:
            issues.append(_fmt_issue("bad_size", "size.baseline", "baseline must be a non-negative number"))
        baseline = 0
    if baseline > out["height"] + 0.01:
        if issues is not None:
            issues.append(_fmt_issue("baseline_exceeds_height", "size.baseline",
                                     "baseline is larger than the picture height"))
    out["baseline"] = baseline
    unit = values.get("unit", "pt")
    if unit != "pt":
        if issues is not None:
            issues.append(_fmt_issue("bad_unit", "size.unit", "size unit must be pt"))
    out["unit"] = "pt"
    return out


# ---------------------------------------------------------------------------
# The payload object
# ---------------------------------------------------------------------------

class EquationPayload:
    """One lossless Formularly equation, independent of any clipboard flavour."""

    def __init__(
        self,
        ast: Dict[str, Any],
        *,
        id: Optional[str] = None,
        rev: int = 1,
        kind: str = "display",
        latex: Optional[str] = None,
        size: Optional[Dict[str, Any]] = None,
        sha256: Optional[str] = None,
        source: str = "editor",
        created: Optional[str] = None,
        updated: Optional[str] = None,
        style: Optional[Dict[str, Any]] = None,
        numbering: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        extra: Optional[Dict[str, Any]] = None,
    ):
        if not isinstance(ast, dict):
            raise PayloadError("an equation payload needs an AST object")
        if kind not in KINDS:
            kind = "display"
        self.id: str = id or new_equation_id()
        self.rev: int = int(rev) if isinstance(rev, int) and not isinstance(rev, bool) and rev >= 1 else 1
        self.kind: str = kind
        self.ast: Dict[str, Any] = copy.deepcopy(ast)
        self.latex: Optional[str] = latex if isinstance(latex, str) else None
        self.size: Optional[Dict[str, Any]] = normalise_size(size)
        self.source: str = source if isinstance(source, str) and source else "editor"
        now = utcnow()
        self.created: str = created if isinstance(created, str) and created else now
        self.updated: str = updated if isinstance(updated, str) and updated else self.created
        self.style: Dict[str, Any] = copy.deepcopy(style) if isinstance(style, dict) else {}
        self.numbering: Optional[Dict[str, Any]] = copy.deepcopy(numbering) if isinstance(numbering, dict) else None
        self.metadata: Dict[str, Any] = copy.deepcopy(metadata) if isinstance(metadata, dict) else {}
        self.extra: Dict[str, Any] = {}
        for key, value in (extra or {}).items():
            if key not in _KNOWN_KEYS:
                self.extra[str(key)] = copy.deepcopy(value)
        computed = content_hash(self.ast, self.kind)
        self.sha256: str = computed
        if isinstance(sha256, str) and _HEX64_RE.match(sha256.lower()):
            self.sha256 = sha256.lower()
        elif sha256 is not None:
            self.sha256 = computed

    # -- construction -----------------------------------------------------

    @classmethod
    def create(
        cls,
        ast: Dict[str, Any],
        *,
        kind: Optional[str] = None,
        id: Optional[str] = None,
        rev: int = 1,
        latex: Optional[str] = None,
        size: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        source: str = "editor",
        style: Optional[Dict[str, Any]] = None,
        numbering: Optional[Dict[str, Any]] = None,
        extra: Optional[Dict[str, Any]] = None,
        created: Optional[str] = None,
        updated: Optional[str] = None,
    ) -> "EquationPayload":
        """Create a fresh equation, taking inline/display from the AST when omitted."""
        if kind is None:
            kind = cls.kind_from_ast(ast)
        return cls(
            ast, id=id, rev=rev, kind=kind, latex=latex, size=size,
            metadata=metadata, source=source, style=style, numbering=numbering,
            extra=extra, created=created, updated=updated,
        )

    @staticmethod
    def kind_from_ast(ast: Any) -> str:
        if isinstance(ast, dict) and ast.get("style") in KINDS:
            return str(ast["style"])
        return "display"

    @classmethod
    def from_dict(cls, data: Dict[str, Any], *, strict: bool = False,
                  repair_hash: bool = True) -> "EquationPayload":
        """Read a payload, ``.eqe`` document, bare AST or sidecar record."""
        if not isinstance(data, dict):
            raise PayloadError("equation payload must be a JSON object")
        return _from_mapping(data, strict=strict, repair_hash=repair_hash)

    @classmethod
    def from_json(cls, text: Any, *, strict: bool = False) -> "EquationPayload":
        if isinstance(text, (bytes, bytearray, memoryview)):
            raw = bytes(text)
            if raw.startswith(b"\xef\xbb\xbf"):
                raw = raw[3:]
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise PayloadError("equation payload is not UTF-8") from exc
        if not isinstance(text, str):
            raise PayloadError("equation payload must be text or bytes")
        stripped = text.strip()
        if not stripped:
            raise PayloadError("empty equation payload")
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise PayloadError("equation payload is not valid JSON: %s" % exc) from exc
        return cls.from_dict(data, strict=strict)

    # -- views ------------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "format": FORMAT,
            "version": VERSION,
            "id": self.id,
            "rev": self.rev,
            "kind": self.kind,
            "ast": self.ast,
            "sha256": self.sha256,
        }
        if self.latex is not None:
            out["latex"] = self.latex
        if self.size is not None:
            out["size"] = self.size
        if self.source:
            out["source"] = self.source
        if self.created:
            out["created"] = self.created
        if self.updated:
            out["updated"] = self.updated
        if self.style:
            out["style"] = self.style
        if self.numbering is not None:
            out["numbering"] = self.numbering
        if self.metadata:
            out["metadata"] = self.metadata
        for key, value in self.extra.items():
            if key not in out:
                out[key] = value
        return out

    def to_json(self) -> str:
        return canonical_json(self.to_dict())

    def to_json_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")

    def copy(self) -> "EquationPayload":
        return EquationPayload.from_dict(self.to_dict())

    # -- validation -------------------------------------------------------

    def issues(self) -> List[Dict[str, str]]:
        found: List[Dict[str, str]] = []
        if not is_valid_id(self.id):
            found.append(_fmt_issue("bad_id", "id", "id must be 1-64 URL-safe characters"))
        if isinstance(self.rev, bool) or not isinstance(self.rev, int) or self.rev < 1:
            found.append(_fmt_issue("bad_rev", "rev", "rev must be a positive integer"))
        if self.kind not in KINDS:
            found.append(_fmt_issue("bad_kind", "kind", "kind must be inline or display"))
        if not isinstance(self.ast, dict):
            found.append(_fmt_issue("missing_ast", "ast", "ast must be an object"))
        else:
            if "type" in self.ast and self.ast.get("type") != "math":
                found.append(_fmt_issue("bad_ast_type", "ast.type", "root AST node must be math"))
            if "children" in self.ast and not isinstance(self.ast.get("children"), list):
                found.append(_fmt_issue("bad_ast_children", "ast.children", "children must be a list"))
        if not _HEX64_RE.match(self.sha256 or ""):
            found.append(_fmt_issue("bad_hash", "sha256", "sha256 must be 64 lowercase hex characters"))
        elif self.sha256 != content_hash(self.ast, self.kind):
            found.append(_fmt_issue("hash_mismatch", "sha256", "sha256 does not match the AST content"))
        if self.size is not None:
            check: List[Dict[str, str]] = []
            normalise_size(self.size, check)
            found.extend(check)
        if not isinstance(self.metadata, dict):
            found.append(_fmt_issue("bad_metadata", "metadata", "metadata must be an object"))
        return found

    def validate(self, *, strict: bool = True) -> List[Dict[str, str]]:
        """Return validation issues; raise :class:`PayloadError` when strict."""
        found = self.issues()
        if strict and found:
            raise PayloadError("invalid equation payload: %s" % ", ".join(i["code"] for i in found), found)
        return found

    def verify_hash(self) -> bool:
        return self.sha256 == content_hash(self.ast, self.kind)

    # -- edits ------------------------------------------------------------

    def with_ast(self, ast: Dict[str, Any], *, latex: Any = _UNSET, size: Any = _UNSET,
                 bump: bool = True) -> "EquationPayload":
        """Return a revised copy after an edit; the content hash is recomputed."""
        if not isinstance(ast, dict):
            raise PayloadError("an equation payload needs an AST object")
        new = self.copy()
        new.ast = copy.deepcopy(ast)
        if latex is not _UNSET:
            new.latex = latex if isinstance(latex, str) else None
        if size is not _UNSET:
            new.size = normalise_size(size)
        if bump:
            new.rev = self.rev + 1
            new.updated = utcnow()
        new.sha256 = content_hash(new.ast, new.kind)
        return new

    def bump(self, *, updated: Optional[str] = None) -> "EquationPayload":
        new = self.copy()
        new.rev = self.rev + 1
        new.updated = updated or utcnow()
        return new

    def duplicate(self, new_id: Optional[str] = None, *,
                  document_id: Optional[str] = None) -> "EquationPayload":
        """A copy with a new identity, ready to be pasted as a separate object."""
        new = self.copy()
        source_id, source_rev = self.id, self.rev
        new.id = new_id or new_equation_id()
        new.rev = 1
        now = utcnow()
        new.created = now
        new.updated = now
        lineage = {"sourceId": source_id, "sourceRev": source_rev, "duplicatedAt": now}
        if document_id is not None:
            lineage["documentId"] = document_id
        new.extra = dict(new.extra)
        new.extra["lineage"] = lineage
        return new

    def with_size(self, width: float, height: float, baseline: float = 0.0) -> "EquationPayload":
        new = self.copy()
        new.size = normalise_size({"width": width, "height": height, "baseline": baseline})
        return new

    # -- sidecar record compatibility -------------------------------------

    def to_record(self) -> Dict[str, Any]:
        """Project onto the ``equation_editor.eqbridge.model.EquationRecord`` shape."""
        record: Dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "ast": copy.deepcopy(self.ast),
            "latex": self.latex,
            "style": copy.deepcopy(self.style),
            "numbering": copy.deepcopy(self.numbering),
            "rev": self.rev,
            "source": self.source,
            "semantic_hash": self.sha256,
            "format_hash": "",
            "created": self.created,
            "updated": self.updated,
            "anchor": {},
            "assets": {},
            "extra": {},
        }
        assets = record["assets"]
        if self.size is not None:
            assets["size"] = copy.deepcopy(self.size)
        if self.metadata:
            assets["metadata"] = copy.deepcopy(self.metadata)
        record["extra"] = copy.deepcopy(self.extra)
        return record

    @classmethod
    def from_record(cls, record: Dict[str, Any], *, strict: bool = False) -> "EquationPayload":
        if not isinstance(record, dict) or not isinstance(record.get("ast"), dict):
            raise PayloadError("sidecar record needs an ast object")
        extra = dict(record.get("extra") or {}) if isinstance(record.get("extra"), dict) else {}
        assets = record.get("assets") if isinstance(record.get("assets"), dict) else {}
        size = record.get("size") if isinstance(record.get("size"), dict) else assets.get("size")
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else assets.get("metadata")
        for key in ("anchor", "format_hash"):
            if key in record and record[key] not in (None, {}, ""):
                extra.setdefault(key, copy.deepcopy(record[key]))
        if record.get("semantic_hash") and record.get("semantic_hash") != content_hash(record.get("ast"), record.get("kind", "display")):
            extra.setdefault("recordedHash", record.get("semantic_hash"))
        sha = record.get("sha256")
        return cls(
            record["ast"],
            id=record.get("id") if is_valid_id(record.get("id")) else None,
            rev=record.get("rev", 1) if isinstance(record.get("rev"), int) and not isinstance(record.get("rev"), bool) else 1,
            kind=record.get("kind") if record.get("kind") in KINDS else cls.kind_from_ast(record.get("ast")),
            latex=record.get("latex"),
            size=size,
            sha256=sha if isinstance(sha, str) else None,
            source=record.get("source") or "editor",
            created=record.get("created"),
            updated=record.get("updated"),
            style=record.get("style"),
            numbering=record.get("numbering"),
            metadata=metadata,
            extra=extra,
        )

    # -- .eqe document compatibility --------------------------------------

    @classmethod
    def from_eqe(cls, doc: Dict[str, Any]) -> "EquationPayload":
        ast = doc.get("ast")
        if not isinstance(ast, dict):
            raise PayloadError("equation document has no ast object")
        metadata: Dict[str, Any] = {}
        if isinstance(doc.get("title"), str) and doc["title"]:
            metadata["title"] = doc["title"]
        if isinstance(doc.get("description"), str) and doc["description"]:
            metadata["description"] = doc["description"]
        if isinstance(doc.get("savedAt"), str) and doc["savedAt"]:
            metadata["savedAt"] = doc["savedAt"]
        extra: Dict[str, Any] = {}
        if "preferences" in doc:
            extra["preferences"] = copy.deepcopy(doc["preferences"])
        known = {"format", "version", "title", "latex", "ast", "description", "preferences", "savedAt"}
        for key, value in doc.items():
            if key not in known:
                extra[key] = copy.deepcopy(value)
        return cls(
            ast,
            kind=cls.kind_from_ast(ast),
            latex=doc.get("latex") if isinstance(doc.get("latex"), str) else None,
            metadata=metadata,
            source="eqe",
            extra=extra,
        )

    def to_eqe(self) -> Dict[str, Any]:
        metadata = self.metadata or {}
        doc: Dict[str, Any] = {
            "format": "equation-editor",
            "version": 1,
            "title": metadata.get("title", ""),
            "latex": self.latex or "",
            "ast": copy.deepcopy(self.ast),
            "description": metadata.get("description", ""),
            "preferences": copy.deepcopy(self.extra.get("preferences", {})),
            "savedAt": metadata.get("savedAt") or self.updated,
        }
        return doc

    # -- misc -------------------------------------------------------------

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, EquationPayload):
            return NotImplemented
        return self.to_json() == other.to_json()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "EquationPayload(id=%r, rev=%r, kind=%r, sha256=%r)" % (
            self.id, self.rev, self.kind, self.sha256[:12])


# ---------------------------------------------------------------------------
# Reading arbitrary mappings
# ---------------------------------------------------------------------------

def _from_mapping(data: Dict[str, Any], *, strict: bool, repair_hash: bool) -> EquationPayload:
    fmt = data.get("format")
    if fmt == "equation-editor":
        return EquationPayload.from_eqe(data)
    if "ast" not in data and data.get("type") == "math":
        return EquationPayload.create(data)
    if "ast" not in data:
        raise PayloadError("JSON object is not an equation payload (no ast field)")
    if fmt not in (None, FORMAT):
        raise PayloadError("unsupported equation payload format %r" % (fmt,))

    issues: List[Dict[str, str]] = []
    ast = data.get("ast")
    if not isinstance(ast, dict):
        raise PayloadError("equation payload ast must be an object")
    kind = data.get("kind")
    if kind is None:
        kind = EquationPayload.kind_from_ast(ast)
    if kind not in KINDS:
        issues.append(_fmt_issue("bad_kind", "kind", "kind must be inline or display"))
        kind = EquationPayload.kind_from_ast(ast)

    raw_id = data.get("id")
    if raw_id is None:
        eq_id = new_equation_id()
        issues.append(_fmt_issue("missing_id", "id", "id was missing and has been generated"))
    elif is_valid_id(raw_id):
        eq_id = raw_id
    else:
        eq_id = new_equation_id()
        issues.append(_fmt_issue("bad_id", "id", "id is not URL-safe and has been replaced"))

    raw_rev = data.get("rev", 1)
    if isinstance(raw_rev, bool) or not isinstance(raw_rev, int) or raw_rev < 1:
        if isinstance(raw_rev, float) and raw_rev.is_integer() and raw_rev >= 1:
            rev = int(raw_rev)
        else:
            issues.append(_fmt_issue("bad_rev", "rev", "rev must be a positive integer"))
            rev = 1
    else:
        rev = raw_rev

    latex = data.get("latex")
    if latex is not None and not isinstance(latex, str):
        issues.append(_fmt_issue("bad_latex", "latex", "latex must be a string"))
        latex = str(latex)

    size_input = data.get("size")
    render = data.get("render")
    if size_input is None and isinstance(render, dict) and "width_pt" in render and "height_pt" in render:
        size_input = {
            "width": render.get("width_pt"),
            "height": render.get("height_pt"),
            "baseline": render.get("depth_pt", 0),
        }
    size_issues: List[Dict[str, str]] = []
    size = normalise_size(size_input, size_issues)
    issues.extend(size_issues)

    metadata = data.get("metadata", {})
    if metadata is None:
        metadata = {}
    elif not isinstance(metadata, dict):
        issues.append(_fmt_issue("bad_metadata", "metadata", "metadata must be an object"))
        metadata = {}

    style = data.get("style", {})
    if style is None:
        style = {}
    elif not isinstance(style, dict):
        issues.append(_fmt_issue("bad_style", "style", "style must be an object"))
        style = {}

    numbering = data.get("numbering")
    if numbering is not None and not isinstance(numbering, dict):
        issues.append(_fmt_issue("bad_numbering", "numbering", "numbering must be an object"))
        numbering = None

    extra = {k: copy.deepcopy(v) for k, v in data.items() if k not in _KNOWN_KEYS}
    is_picture_payload = isinstance(data.get("schema"), str) \
        and data["schema"].startswith("formularly.equation.picture")
    computed = content_hash(ast, kind)
    if is_picture_payload and isinstance(data.get("sha256"), str):
        # Picture payloads seal the whole object; keep their seal alongside the
        # clipboard content hash so nothing is lost on the way through.  A
        # payload that already carries the content hash needs no second copy.
        seal = data["sha256"].lower()
        if seal != computed and _HEX64_RE.match(seal):
            extra["pictureSeal"] = seal

    raw_hash = None if is_picture_payload else data.get("sha256")
    if raw_hash is None:
        sha = computed
    elif isinstance(raw_hash, str) and _HEX64_RE.match(raw_hash.lower()):
        sha = raw_hash.lower()
        if sha != computed:
            issues.append(_fmt_issue("hash_mismatch", "sha256", "sha256 does not match the AST content"))
            if repair_hash:
                sha = computed
    else:
        issues.append(_fmt_issue("bad_hash", "sha256", "sha256 must be 64 hex characters"))
        sha = computed

    if strict and issues:
        raise PayloadError("invalid equation payload: %s" % ", ".join(i["code"] for i in issues), issues)

    payload = EquationPayload(
        ast,
        id=eq_id,
        rev=rev,
        kind=kind,
        latex=latex,
        size=None,  # already normalised; assign below to keep the exact record
        sha256=sha,
        source=data.get("source") if isinstance(data.get("source"), str) and data.get("source") else "editor",
        created=data.get("created") if isinstance(data.get("created"), str) else None,
        updated=data.get("updated") if isinstance(data.get("updated"), str) else None,
        style=style,
        numbering=numbering,
        metadata=metadata,
        extra=extra,
    )
    if size is not None:
        payload.size = size
    return payload


def coerce_payload(value: Any, *, strict: bool = False) -> EquationPayload:
    """Accept a payload object, mapping, JSON text or bytes."""
    if isinstance(value, EquationPayload):
        if strict:
            value.validate(strict=True)
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return EquationPayload.from_json(value, strict=strict)
    if isinstance(value, str):
        return EquationPayload.from_json(value, strict=strict)
    if isinstance(value, dict):
        return EquationPayload.from_dict(value, strict=strict)
    raise PayloadError("cannot read an equation from %s" % type(value).__name__)


def same_content(a: EquationPayload, b: EquationPayload) -> bool:
    return a.sha256 == b.sha256 and a.kind == b.kind


def reconcile_identity(local: EquationPayload, incoming: EquationPayload) -> Dict[str, str]:
    """Compare two payloads that claim the same equation id."""
    if local.id != incoming.id:
        return {"status": "different_identity", "choose": "incoming"}
    if same_content(local, incoming):
        if incoming.rev > local.rev:
            return {"status": "newer_revision_same_content", "choose": "incoming"}
        if incoming.rev < local.rev:
            return {"status": "older_revision_same_content", "choose": "local"}
        return {"status": "unchanged", "choose": "local"}
    if incoming.rev > local.rev:
        return {"status": "incoming_newer", "choose": "incoming"}
    if incoming.rev < local.rev:
        return {"status": "local_newer", "choose": "local"}
    return {"status": "conflict", "choose": "local"}
