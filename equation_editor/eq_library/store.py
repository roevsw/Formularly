"""On-disk equation library: revisions, ETags, leases and search.

Layout under the library root::

    library.json                    format marker and creation time
    equations/<id>/meta.json        current snapshot (atomic replace)
    equations/<id>/revs/<n>.json    immutable revision snapshots
    leases/<id>.json                active edit lease
    trash/<id>-r<rev>-<token>/      deleted equation directories
    cache/previews/...              rendered preview cache
    .lock                           short-lived mutation lock

Snapshots use the same field names as ``eqbridge.model.EquationRecord`` so a
record can move between a document's customXml store and this library without
translation.  Revisions are immutable and numbered from 1; concurrent updates
are guarded by revision ETags and by the mutation lock.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .canonical import (
    ast_semantic_digest,
    ast_text,
    canonical_json,
    etag_for,
    etags_match,
    format_digest,
    sha256_hex,
    snapshot_digest,
)
from .errors import (
    Conflict,
    InvalidEquation,
    InvalidId,
    InvalidRevision,
    LeaseHeld,
    LeaseInvalid,
    LibraryError,
    NotFound,
    PreconditionFailed,
    PreconditionRequired,
)
from .locking import atomic_write_bytes, library_lock
from .previews import PreviewCache

LIBRARY_FORMAT = "formularly.library/1"
SNAPSHOT_FORMAT = "formularly.library.equation/1"

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REV_FILE_RE = re.compile(r"^(\d+)\.json$")

_KNOWN_FIELDS = (
    "id",
    "kind",
    "ast",
    "latex",
    "style",
    "numbering",
    "source",
    "title",
    "category",
    "description",
    "tags",
    "anchor",
    "assets",
    "extra",
)
_COMPUTED_FIELDS = frozenset(
    {
        "format",
        "rev",
        "created",
        "updated",
        "semantic_hash",
        "format_hash",
        "content_hash",
        "snapshot_hash",
        "etag",
    }
)
_INHERITED_FIELDS = (
    "kind",
    "ast",
    "latex",
    "style",
    "numbering",
    "source",
    "title",
    "category",
    "description",
    "tags",
    "anchor",
    "assets",
    "extra",
)


def new_equation_id() -> str:
    """Stable, URL-safe id: ``eq_`` plus 12 Crockford base32 characters."""
    return "eq_" + "".join(secrets.choice(_ALPHABET) for _ in range(12))


def utcnow() -> str:
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def validate_id(eq_id: Any) -> str:
    if not isinstance(eq_id, str) or not _ID_RE.match(eq_id) or ".." in eq_id:
        raise InvalidId("Invalid equation id: %r" % (eq_id,))
    return eq_id


def _as_mapping(record: Any) -> Dict[str, Any]:
    if record is None:
        return {}
    if hasattr(record, "to_dict") and callable(record.to_dict):
        record = record.to_dict()
    if not isinstance(record, dict):
        raise InvalidEquation("Equation record must be a JSON object")
    return dict(record)


def _json_copy(value: Any) -> Any:
    try:
        return json.loads(canonical_json(value))
    except (TypeError, ValueError) as exc:
        raise InvalidEquation("Equation record is not JSON serialisable: %s" % exc)


def normalize_snapshot(
    record: Any,
    *,
    eq_id: Optional[str] = None,
    rev: int = 1,
    created: Optional[str] = None,
    updated: Optional[str] = None,
    base: Optional[Dict[str, Any]] = None,
    clock: Callable[[], str] = utcnow,
) -> Dict[str, Any]:
    """Validate and complete an equation snapshot.

    Fields missing from *record* are inherited from *base* when given, which
    makes a save from an editor that only sends the changed AST preserve the
    library metadata.  Unknown keys are kept under ``extra["unmapped"]`` so a
    newer record written by another component survives a round trip.
    """
    data = _as_mapping(record)
    raw_id = eq_id if eq_id is not None else data.get("id")
    if raw_id is None and base is not None:
        raw_id = base.get("id")
    if raw_id is None:
        raw_id = new_equation_id()
    eq_id = validate_id(raw_id)
    if data.get("id") is not None and eq_id != data.get("id"):
        raise InvalidEquation("Record id %r does not match target id %r" % (data.get("id"), eq_id))

    source_data: Dict[str, Any] = {}
    for key in _INHERITED_FIELDS:
        if key in data:
            source_data[key] = data[key]
        elif base is not None and key in base:
            source_data[key] = base[key]

    kind = source_data.get("kind", "display")
    if not isinstance(kind, str) or kind not in ("display", "inline"):
        raise InvalidEquation("Equation kind must be 'display' or 'inline'")

    ast = source_data.get("ast")
    if ast is None:
        ast = {}
    if not isinstance(ast, dict):
        raise InvalidEquation("Equation ast must be a JSON object")

    latex = source_data.get("latex")
    if latex is not None and not isinstance(latex, str):
        raise InvalidEquation("Equation latex must be a string or null")
    if not ast and not (latex or "").strip():
        raise InvalidEquation("Equation needs a non-empty ast or latex")

    style = source_data.get("style")
    if style is None:
        style = {}
    if not isinstance(style, dict):
        raise InvalidEquation("Equation style must be a JSON object")
    numbering = source_data.get("numbering")
    if numbering is not None and not isinstance(numbering, dict):
        raise InvalidEquation("Equation numbering must be a JSON object or null")
    anchor = source_data.get("anchor")
    if anchor is None:
        anchor = {}
    if not isinstance(anchor, dict):
        raise InvalidEquation("Equation anchor must be a JSON object")
    assets = source_data.get("assets")
    if assets is None:
        assets = {}
    if not isinstance(assets, dict):
        raise InvalidEquation("Equation assets must be a JSON object")
    extra = source_data.get("extra")
    if extra is None:
        extra = {}
    if not isinstance(extra, dict):
        raise InvalidEquation("Equation extra must be a JSON object")

    source = source_data.get("source", "editor")
    if source is None:
        source = "editor"
    if not isinstance(source, str):
        raise InvalidEquation("Equation source must be a string")

    def _text_field(name: str) -> str:
        value = source_data.get(name, "")
        if value is None:
            return ""
        if not isinstance(value, str):
            raise InvalidEquation("Equation %s must be a string" % name)
        return value

    title = _text_field("title")
    category = _text_field("category")
    description = _text_field("description")

    tags_value = source_data.get("tags", [])
    if tags_value is None:
        tags_value = []
    if not isinstance(tags_value, (list, tuple)):
        raise InvalidEquation("Equation tags must be a list of strings")
    tags: List[str] = []
    for item in tags_value:
        if not isinstance(item, str):
            raise InvalidEquation("Equation tags must be strings")
        item = item.strip()
        if item and item not in tags:
            tags.append(item)

    unknown = {
        key: value
        for key, value in data.items()
        if key not in _KNOWN_FIELDS and key not in _COMPUTED_FIELDS
    }
    if unknown:
        extra = dict(extra)
        merged = dict(extra.get("unmapped") or {}) if isinstance(extra.get("unmapped"), dict) else {}
        merged.update(unknown)
        extra["unmapped"] = merged

    # Validate the complete JSON tree once (rejects NaN/Infinity and objects
    # that cannot be represented in the snapshot format).
    payload_check = {
        "ast": ast,
        "latex": latex,
        "style": style,
        "numbering": numbering,
        "anchor": anchor,
        "assets": assets,
        "extra": extra,
        "tags": tags,
    }
    _json_copy(payload_check)

    stamp = clock()
    created = created or (base or {}).get("created") or stamp
    updated = updated or stamp
    semantic_hash = ast_semantic_digest(ast, latex)
    format_hash = format_digest(kind, ast, latex, style, numbering)

    snapshot: Dict[str, Any] = {
        "format": SNAPSHOT_FORMAT,
        "id": eq_id,
        "rev": int(rev),
        "kind": kind,
        "ast": ast,
        "latex": latex,
        "style": style,
        "numbering": numbering,
        "source": source,
        "title": title,
        "category": category,
        "description": description,
        "tags": tags,
        "semantic_hash": semantic_hash,
        "format_hash": format_hash,
        "content_hash": format_hash,
        "created": created,
        "updated": updated,
        "anchor": anchor,
        "assets": assets,
        "extra": extra,
    }
    snapshot["snapshot_hash"] = snapshot_digest(snapshot)
    return snapshot


def to_equation_record(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Project a library snapshot onto the ``EquationRecord`` field set."""
    fields = (
        "id",
        "kind",
        "ast",
        "latex",
        "style",
        "numbering",
        "rev",
        "source",
        "semantic_hash",
        "format_hash",
        "created",
        "updated",
        "anchor",
        "assets",
        "extra",
    )
    return {name: snapshot.get(name) for name in fields}


def _digest_hex(digest: Any) -> str:
    text = str(digest or "")
    if text.startswith("sha256:"):
        text = text[len("sha256:") :]
    text = text.lower()
    if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
        raise InvalidEquation("Invalid content digest: %r" % (digest,))
    return text


def _with_etag(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(snapshot)
    out["etag"] = etag_for(snapshot)
    return out


def reference_for(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Compact reference a document or panel can store for a snapshot."""
    return {
        "id": snapshot["id"],
        "rev": int(snapshot.get("rev", 1)),
        "etag": etag_for(snapshot),
        "content_hash": snapshot.get("content_hash", ""),
        "semantic_hash": snapshot.get("semantic_hash", ""),
        "format_hash": snapshot.get("format_hash", ""),
    }


def verify_snapshot(snapshot: Dict[str, Any]) -> List[str]:
    """Return a list of integrity problems found in *snapshot*."""
    problems: List[str] = []
    if not isinstance(snapshot, dict):
        return ["snapshot is not an object"]
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        problems.append("unexpected format marker: %r" % (snapshot.get("format"),))
    if not isinstance(snapshot.get("id"), str) or not snapshot.get("id"):
        problems.append("missing id")
    try:
        if int(snapshot.get("rev", 0)) < 1:
            problems.append("revision must be at least 1")
    except (TypeError, ValueError):
        problems.append("revision is not an integer")
    kind = snapshot.get("kind")
    if kind not in ("display", "inline"):
        problems.append("invalid kind: %r" % (kind,))
    ast = snapshot.get("ast")
    latex = snapshot.get("latex")
    style = snapshot.get("style")
    numbering = snapshot.get("numbering")
    if not isinstance(ast, dict):
        problems.append("ast is not an object")
        ast = {}
    if latex is not None and not isinstance(latex, str):
        problems.append("latex is not a string")
        latex = None
    if not ast and not (latex or "").strip():
        problems.append("equation has no content")
    try:
        expected_semantic = ast_semantic_digest(ast, latex)
        expected_format = format_digest(kind if isinstance(kind, str) else "", ast, latex, style, numbering)
        expected_snapshot = snapshot_digest(snapshot)
    except (TypeError, ValueError) as exc:
        problems.append("snapshot is not canonical JSON: %s" % exc)
        return problems
    if snapshot.get("semantic_hash") != expected_semantic:
        problems.append("semantic_hash does not match content")
    if snapshot.get("format_hash") != expected_format:
        problems.append("format_hash does not match content")
    if snapshot.get("content_hash") != expected_format:
        problems.append("content_hash does not match content")
    if snapshot.get("snapshot_hash") != expected_snapshot:
        problems.append("snapshot_hash does not match content")
    return problems


def _summary(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "format",
        "id",
        "rev",
        "kind",
        "title",
        "category",
        "description",
        "tags",
        "latex",
        "source",
        "created",
        "updated",
        "semantic_hash",
        "format_hash",
        "content_hash",
        "snapshot_hash",
    )
    out = {key: snapshot.get(key) for key in keys}
    out["etag"] = etag_for(snapshot)
    return out


def default_library_dir() -> Path:
    """Default library location: ``$FORMULARLY_LIBRARY_DIR`` or the per-user data folder."""
    configured = os.environ.get("FORMULARLY_LIBRARY_DIR")
    if configured and configured.strip():
        return Path(configured).expanduser()
    from .. import paths

    return paths.data_dir() / "library"


def _split_terms(query: str) -> List[str]:
    terms: List[str] = []
    for phrase, word in re.findall(r'"([^"]+)"|([^\s"]+)', query.casefold()):
        value = (phrase or word or "").strip()
        if value and value not in terms:
            terms.append(value)
    return terms


def _search_score(snapshot: Dict[str, Any], terms: Iterable[str]) -> int:
    terms = list(terms)
    if not terms:
        return 1
    fields = (
        (str(snapshot.get("title") or "").casefold(), 8),
        (" ".join(snapshot.get("tags") or []).casefold(), 5),
        (str(snapshot.get("category") or "").casefold(), 4),
        (str(snapshot.get("description") or "").casefold(), 3),
        (str(snapshot.get("latex") or "").casefold(), 2),
        (ast_text(snapshot.get("ast")).casefold(), 1),
    )
    score = 0
    for term in terms:
        matched = False
        for text, weight in fields:
            if term in text:
                matched = True
                score += weight
        if not matched:
            return 0
    return score


class EquationLibrary:
    """File-backed equation library with revisions, ETags and leases."""

    def __init__(
        self,
        root: Path | str,
        *,
        clock: Optional[Callable[[], str]] = None,
        time_fn: Optional[Callable[[], float]] = None,
        lock_timeout: float = 10.0,
    ):
        self.root = Path(root)
        self.equations_dir = self.root / "equations"
        self.leases_dir = self.root / "leases"
        self.trash_dir = self.root / "trash"
        self.blobs_dir = self.root / "blobs" / "sha256"
        self._lock_path = self.root / ".lock"
        self._clock = clock or utcnow
        self._time = time_fn or time.time
        self._lock_timeout = float(lock_timeout)
        self.previews = PreviewCache(self.root)
        self._ensure_layout()

    # -- layout -----------------------------------------------------------
    def _ensure_layout(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.equations_dir.mkdir(parents=True, exist_ok=True)
        self.leases_dir.mkdir(parents=True, exist_ok=True)
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        marker = self.root / "library.json"
        if not marker.exists():
            info = {
                "format": LIBRARY_FORMAT,
                "created": self._clock(),
                "generator": "eq_library",
            }
            self._write_json(marker, info)

    def _lock(self):
        return library_lock(self._lock_path, timeout=self._lock_timeout)

    # -- paths and raw io -------------------------------------------------
    def _eq_dir(self, eq_id: str) -> Path:
        return self.equations_dir / validate_id(eq_id)

    def _meta_path(self, eq_id: str) -> Path:
        return self._eq_dir(eq_id) / "meta.json"

    def _revs_dir(self, eq_id: str) -> Path:
        return self._eq_dir(eq_id) / "revs"

    def _rev_path(self, eq_id: str, rev: int) -> Path:
        return self._revs_dir(eq_id) / ("%06d.json" % int(rev))

    def _lease_path(self, eq_id: str) -> Path:
        return self.leases_dir / (validate_id(eq_id) + ".json")

    def _blob_path_for_hex(self, hex_digest: str) -> Path:
        return self.blobs_dir / hex_digest[:2] / (hex_digest + ".json")

    def blob_path(self, digest: str) -> Path:
        return self._blob_path_for_hex(_digest_hex(digest))

    def get_blob(self, digest: str) -> Optional[bytes]:
        """Return the canonical snapshot bytes stored for *digest*."""
        path = self.blob_path(digest)
        try:
            return path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None

    @staticmethod
    def _write_json(path: Path, value: Any) -> None:
        atomic_write_bytes(path, (canonical_json(value) + "\n").encode("utf-8"))

    @staticmethod
    def _read_json(path: Path) -> Optional[Any]:
        try:
            raw = path.read_text(encoding="utf-8")
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None
        return json.loads(raw)

    def _load_meta(self, eq_id: str) -> Optional[Dict[str, Any]]:
        value = self._read_json(self._meta_path(eq_id))
        if not isinstance(value, dict):
            return None
        return value

    def _revision_numbers(self, eq_id: str) -> List[int]:
        directory = self._revs_dir(eq_id)
        if not directory.exists():
            return []
        numbers: List[int] = []
        for entry in directory.iterdir():
            match = _REV_FILE_RE.match(entry.name)
            if match:
                numbers.append(int(match.group(1)))
        numbers.sort()
        return numbers

    # -- public reads -----------------------------------------------------
    def exists(self, eq_id: str) -> bool:
        try:
            return self._meta_path(eq_id).is_file()
        except InvalidId:
            return False

    def get(self, eq_id: str, rev: Optional[int] = None) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        current = self._load_meta(eq_id)
        if current is None:
            raise NotFound("Equation not found: %s" % eq_id)
        if rev is None:
            return _with_etag(current)
        try:
            rev_int = int(rev)
        except (TypeError, ValueError):
            raise InvalidRevision("Invalid revision: %r" % (rev,))
        if rev_int < 1 or rev_int > int(current.get("rev", 1)):
            raise InvalidRevision("Revision %s not found for %s" % (rev, eq_id))
        snapshot = self._read_json(self._rev_path(eq_id, rev_int))
        if not isinstance(snapshot, dict):
            raise InvalidRevision("Revision %s not found for %s" % (rev, eq_id))
        return _with_etag(snapshot)

    def resolve(self, reference: Any) -> Dict[str, Any]:
        """Load the snapshot named by a compact reference.

        A reference is the object returned by :func:`reference_for` or a plain
        equation id.  When ``etag`` or ``content_hash`` is present it must
        match the stored snapshot.
        """
        if isinstance(reference, str):
            reference = {"id": reference}
        if not isinstance(reference, dict) or not reference.get("id"):
            raise InvalidEquation("Reference needs an equation id")
        eq_id = validate_id(reference["id"])
        rev = reference.get("rev")
        snapshot = self.get(eq_id, rev)
        expected_etag = reference.get("etag")
        if expected_etag is not None and not etags_match(str(expected_etag), snapshot["etag"]):
            raise PreconditionFailed(
                "Reference ETag does not match the stored snapshot",
                extra={"current_etag": snapshot["etag"]},
            )
        expected_hash = reference.get("content_hash")
        if expected_hash is not None and expected_hash != snapshot.get("content_hash"):
            raise PreconditionFailed(
                "Reference content hash does not match the stored snapshot",
                extra={"current_etag": snapshot["etag"]},
            )
        return snapshot

    def verify(self, eq_id: Optional[str] = None) -> Dict[str, Any]:
        """Recompute stored hashes and report any mismatch for current data."""
        problems: List[Dict[str, Any]] = []
        checked = 0
        if eq_id is not None:
            eq_id = validate_id(eq_id)
            if not self._meta_path(eq_id).exists():
                raise NotFound("Equation not found: %s" % eq_id)
            targets = [eq_id]
        else:
            targets = sorted(
                entry.name for entry in self.equations_dir.iterdir() if entry.is_dir()
            )
        for target in targets:
            current = self._load_meta(target)
            if current is None:
                problems.append({"id": target, "rev": None, "problem": "missing meta.json"})
                continue
            current_rev = int(current.get("rev", 1))
            if current.get("id") != target:
                problems.append({"id": target, "rev": current_rev, "problem": "snapshot id does not match directory"})
            for number in self._revision_numbers(target):
                if number > current_rev:
                    continue
                snapshot = self._read_json(self._rev_path(target, number))
                checked += 1
                if not isinstance(snapshot, dict):
                    problems.append({"id": target, "rev": number, "problem": "revision file is not a JSON object"})
                    continue
                for issue in verify_snapshot(snapshot):
                    problems.append({"id": target, "rev": number, "problem": issue})
                if snapshot.get("id") != target or int(snapshot.get("rev", 0)) != number:
                    problems.append({"id": target, "rev": number, "problem": "revision header does not match file name"})
                problems.extend(self._verify_blob(target, number, snapshot))
            checked += 1
            for issue in verify_snapshot(current):
                problems.append({"id": target, "rev": current_rev, "problem": issue})
            problems.extend(self._verify_blob(target, current_rev, current))
        return {"ok": not problems, "checked": checked, "problems": problems}

    def _verify_blob(self, eq_id: str, rev: int, snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
        digest = snapshot.get("snapshot_hash")
        if not isinstance(digest, str):
            return [{"id": eq_id, "rev": rev, "problem": "missing snapshot_hash"}]
        try:
            blob = self.get_blob(digest)
        except InvalidEquation:
            return [{"id": eq_id, "rev": rev, "problem": "invalid snapshot_hash"}]
        if blob is None:
            return [{"id": eq_id, "rev": rev, "problem": "content-addressed blob missing"}]
        try:
            parsed = json.loads(blob.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return [{"id": eq_id, "rev": rev, "problem": "content-addressed blob is not valid JSON"}]
        if not isinstance(parsed, dict) or parsed.get("snapshot_hash") != digest:
            return [{"id": eq_id, "rev": rev, "problem": "content-addressed blob hash mismatch"}]
        if snapshot_digest(parsed) != digest:
            return [{"id": eq_id, "rev": rev, "problem": "content-addressed blob content mismatch"}]
        return []

    def history(self, eq_id: str) -> List[Dict[str, Any]]:
        eq_id = validate_id(eq_id)
        current = self._load_meta(eq_id)
        if current is None:
            raise NotFound("Equation not found: %s" % eq_id)
        current_rev = int(current.get("rev", 1))
        revisions: List[Dict[str, Any]] = []
        for number in self._revision_numbers(eq_id):
            if number > current_rev:
                continue  # orphan file left by an interrupted write
            snapshot = self._read_json(self._rev_path(eq_id, number))
            if not isinstance(snapshot, dict):
                continue
            item = _summary(snapshot)
            item["rev"] = number
            item["current"] = number == current_rev
            revisions.append(item)
        return revisions

    # -- queries ----------------------------------------------------------
    def _all_current(self) -> List[Dict[str, Any]]:
        if not self.equations_dir.exists():
            return []
        records: List[Dict[str, Any]] = []
        for entry in sorted(self.equations_dir.iterdir(), key=lambda p: p.name):
            if not entry.is_dir():
                continue
            meta = entry / "meta.json"
            try:
                value = self._read_json(meta)
            except (OSError, ValueError):
                continue
            if isinstance(value, dict):
                records.append(value)
        return records

    def list(
        self,
        *,
        q: Optional[str] = None,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        kind: Optional[str] = None,
        source: Optional[str] = None,
        sort: str = "updated",
        order: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        full: bool = False,
    ) -> Dict[str, Any]:
        terms = _split_terms(q or "")
        category_key = category.casefold() if category else None
        tag_key = tag.casefold() if tag else None
        kind_key = kind.lower() if kind else None
        source_key = source.casefold() if source else None

        matches: List[Tuple[Dict[str, Any], int]] = []
        for snapshot in self._all_current():
            if category_key is not None and str(snapshot.get("category") or "").casefold() != category_key:
                continue
            if tag_key is not None:
                tags = [str(t).casefold() for t in (snapshot.get("tags") or [])]
                if tag_key not in tags:
                    continue
            if kind_key is not None and str(snapshot.get("kind") or "").lower() != kind_key:
                continue
            if source_key is not None and str(snapshot.get("source") or "").casefold() != source_key:
                continue
            score = _search_score(snapshot, terms)
            if terms and score <= 0:
                continue
            matches.append((snapshot, score))

        sort_key = (sort or "updated").lower()
        if sort_key not in ("updated", "created", "title", "id", "rev"):
            raise InvalidEquation("Unsupported sort field: %s" % sort)
        reverse = (order or "").lower() == "desc" if order else sort_key in ("updated", "created")

        def primary_key(item: Tuple[Dict[str, Any], int]):
            snapshot = item[0]
            if sort_key in ("updated", "created"):
                return str(snapshot.get(sort_key) or "")
            if sort_key == "title":
                return str(snapshot.get("title") or "").casefold()
            if sort_key == "rev":
                return int(snapshot.get("rev", 0))
            return str(snapshot.get("id") or "")

        # Sort by id first, then stable-sort on the primary key so equal keys
        # stay in id order regardless of direction.
        matches.sort(key=lambda item: str(item[0].get("id") or ""))
        matches.sort(key=primary_key, reverse=reverse)

        total = len(matches)
        limit = max(0, int(limit))
        offset = max(0, int(offset))
        page = matches[offset : offset + limit] if limit else []
        items = []
        for snapshot, score in page:
            if full:
                item = _with_etag(snapshot)
            else:
                item = _summary(snapshot)
            if terms:
                item["score"] = score
            items.append(item)
        return {"equations": items, "total": total, "limit": limit, "offset": offset}

    def search(self, q: str, *, limit: int = 50, offset: int = 0, full: bool = False) -> Dict[str, Any]:
        terms = _split_terms(q or "")
        if not terms:
            return {"query": q or "", "results": [], "total": 0, "limit": limit, "offset": offset}
        matches: List[Tuple[int, Dict[str, Any]]] = []
        for snapshot in self._all_current():
            score = _search_score(snapshot, terms)
            if score > 0:
                matches.append((score, snapshot))
        matches.sort(
            key=lambda item: (
                -item[0],
                str(item[1].get("title") or "").casefold(),
                str(item[1].get("id") or ""),
            )
        )
        total = len(matches)
        limit = max(0, int(limit))
        offset = max(0, int(offset))
        page = matches[offset : offset + limit] if limit else []
        results = []
        for score, snapshot in page:
            item = _with_etag(snapshot) if full else _summary(snapshot)
            item["score"] = score
            results.append(item)
        return {"query": q or "", "results": results, "total": total, "limit": limit, "offset": offset}

    def categories(self) -> List[Dict[str, Any]]:
        counts: Dict[str, int] = {}
        for snapshot in self._all_current():
            name = str(snapshot.get("category") or "")
            if name:
                counts[name] = counts.get(name, 0) + 1
        return [{"name": name, "count": counts[name]} for name in sorted(counts, key=lambda n: (n.casefold(), n))]

    def tags(self) -> List[Dict[str, Any]]:
        counts: Dict[str, int] = {}
        for snapshot in self._all_current():
            for tag in snapshot.get("tags") or []:
                name = str(tag)
                if name:
                    counts[name] = counts.get(name, 0) + 1
        return [{"name": name, "count": counts[name]} for name in sorted(counts, key=lambda n: (n.casefold(), n))]

    def stats(self) -> Dict[str, Any]:
        current = self._all_current()
        revisions = sum(len(self._revision_numbers(str(s.get("id")))) for s in current)
        trash = [p for p in self.trash_dir.iterdir() if p.is_dir()] if self.trash_dir.exists() else []
        total_bytes = 0
        for path in self.root.rglob("*"):
            if path.is_file():
                try:
                    total_bytes += path.stat().st_size
                except OSError:
                    pass
        blobs = [p for p in self.blobs_dir.rglob("*.json") if p.is_file()] if self.blobs_dir.exists() else []
        return {
            "format": LIBRARY_FORMAT,
            "equations": len(current),
            "revisions": revisions,
            "blobs": len(blobs),
            "trash": len(trash),
            "bytes": total_bytes,
            "previews": self.previews.stats(),
        }

    # -- mutations --------------------------------------------------------
    def create(self, record: Any, *, eq_id: Optional[str] = None) -> Dict[str, Any]:
        data = _as_mapping(record)
        target_id = eq_id if eq_id is not None else data.get("id")
        if target_id is None:
            target_id = new_equation_id()
        target_id = validate_id(target_id)
        with self._lock():
            if self._meta_path(target_id).exists():
                raise Conflict("Equation already exists: %s" % target_id, extra={"id": target_id})
            now = self._clock()
            snapshot = normalize_snapshot(
                data, eq_id=target_id, rev=1, created=now, updated=now, clock=lambda: now
            )
            self._write_revision(snapshot)
            self._write_json(self._meta_path(target_id), snapshot)
        return _with_etag(snapshot)

    def _write_revision(self, snapshot: Dict[str, Any]) -> None:
        eq_id = snapshot["id"]
        rev = int(snapshot["rev"])
        data = (canonical_json(snapshot) + "\n").encode("utf-8")
        self._write_json(self._rev_path(eq_id, rev), snapshot)
        # Keep a library-wide content-addressed copy keyed by snapshot_hash.
        blob = self._blob_path_for_hex(_digest_hex(snapshot["snapshot_hash"]))
        if not blob.exists():
            atomic_write_bytes(blob, data)

    def _check_preconditions(
        self,
        current: Dict[str, Any],
        if_match: Optional[str],
        *,
        force: bool = False,
    ) -> None:
        current_etag = etag_for(current)
        if if_match is None:
            if force:
                return
            raise PreconditionRequired(
                "An If-Match revision ETag is required to update this equation",
                extra={"current_etag": current_etag},
            )
        if not etags_match(if_match, current_etag):
            raise PreconditionFailed(
                "Equation revision changed (ETag mismatch)",
                extra={"current_etag": current_etag},
            )

    def _active_lease_locked(self, eq_id: str) -> Optional[Dict[str, Any]]:
        path = self._lease_path(eq_id)
        lease = self._read_json(path)
        if not isinstance(lease, dict):
            return None
        if float(lease.get("expires_at", 0)) <= self._time():
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            return None
        return lease

    def _enforce_lease_locked(self, eq_id: str, lease_token: Optional[str]) -> None:
        lease = self._active_lease_locked(eq_id)
        if lease is None:
            return
        if not lease_token or lease_token != lease.get("token"):
            raise LeaseHeld(
                "Equation is leased by %s" % lease.get("owner", "another editor"),
                extra={"owner": lease.get("owner"), "expires_at": lease.get("expires_at")},
            )

    def put(
        self,
        eq_id: str,
        record: Any,
        *,
        if_match: Optional[str] = None,
        lease: Optional[str] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        data = _as_mapping(record)
        with self._lock():
            current = self._load_meta(eq_id)
            if current is None:
                raise NotFound("Equation not found: %s" % eq_id)
            self._enforce_lease_locked(eq_id, lease)
            self._check_preconditions(current, if_match, force=force)
            now = self._clock()
            new_rev = int(current.get("rev", 1)) + 1
            snapshot = normalize_snapshot(
                data,
                eq_id=eq_id,
                rev=new_rev,
                created=current.get("created"),
                updated=now,
                base=current,
                clock=lambda: now,
            )
            if snapshot.get("snapshot_hash") == current.get("snapshot_hash"):
                return _with_etag(current)
            self._write_revision(snapshot)
            self._write_json(self._meta_path(eq_id), snapshot)
        return _with_etag(snapshot)

    def restore(
        self,
        eq_id: str,
        rev: int,
        *,
        if_match: Optional[str] = None,
        lease: Optional[str] = None,
    ) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        try:
            source_rev = int(rev)
        except (TypeError, ValueError):
            raise InvalidRevision("Invalid revision: %r" % (rev,))
        with self._lock():
            current = self._load_meta(eq_id)
            if current is None:
                raise NotFound("Equation not found: %s" % eq_id)
            self._enforce_lease_locked(eq_id, lease)
            self._check_preconditions(current, if_match)
            if source_rev < 1 or source_rev > int(current.get("rev", 1)):
                raise InvalidRevision("Revision %s not found for %s" % (rev, eq_id))
            historical = self._read_json(self._rev_path(eq_id, source_rev))
            if not isinstance(historical, dict):
                raise InvalidRevision("Revision %s not found for %s" % (rev, eq_id))
            now = self._clock()
            new_rev = int(current.get("rev", 1)) + 1
            snapshot = normalize_snapshot(
                historical,
                eq_id=eq_id,
                rev=new_rev,
                created=current.get("created"),
                updated=now,
                base=current,
                clock=lambda: now,
            )
            if snapshot.get("snapshot_hash") == current.get("snapshot_hash"):
                return _with_etag(current)
            self._write_revision(snapshot)
            self._write_json(self._meta_path(eq_id), snapshot)
        return _with_etag(snapshot)

    def delete(
        self,
        eq_id: str,
        *,
        if_match: Optional[str] = None,
        lease: Optional[str] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        with self._lock():
            current = self._load_meta(eq_id)
            if current is None:
                raise NotFound("Equation not found: %s" % eq_id)
            self._enforce_lease_locked(eq_id, lease)
            self._check_preconditions(current, if_match, force=force)
            rev = int(current.get("rev", 1))
            stamp = _dt.datetime.fromtimestamp(self._time(), _dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            target = self.trash_dir / ("%s-r%d-%s-%s" % (eq_id, rev, stamp, secrets.token_hex(3)))
            shutil.move(str(self._eq_dir(eq_id)), str(target))
            lease_path = self._lease_path(eq_id)
            try:
                lease_path.unlink()
            except FileNotFoundError:
                pass
        return {"ok": True, "id": eq_id, "rev": rev, "trash": target.name}

    # -- leases -----------------------------------------------------------
    def acquire_lease(self, eq_id: str, owner: str, ttl: float = 300.0) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        if not isinstance(owner, str) or not owner.strip():
            raise InvalidEquation("Lease owner must be a non-empty string")
        ttl = float(ttl)
        if ttl <= 0 or ttl > 86400:
            raise InvalidEquation("Lease ttl must be between 0 and 86400 seconds")
        with self._lock():
            if not self._meta_path(eq_id).exists():
                raise NotFound("Equation not found: %s" % eq_id)
            now = self._time()
            existing = self._read_json(self._lease_path(eq_id))
            if isinstance(existing, dict) and float(existing.get("expires_at", 0)) > now:
                if existing.get("owner") != owner:
                    raise LeaseHeld(
                        "Equation is leased by %s" % existing.get("owner"),
                        extra={"owner": existing.get("owner"), "expires_at": existing.get("expires_at")},
                    )
            lease = {
                "id": eq_id,
                "owner": owner,
                "token": secrets.token_urlsafe(18),
                "acquired_at": now,
                "expires_at": now + ttl,
                "ttl": ttl,
            }
            self._write_json(self._lease_path(eq_id), lease)
            return dict(lease)

    def lease_status(self, eq_id: str) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        with self._lock():
            lease = self._active_lease_locked(eq_id)
            if lease is None:
                return {"id": eq_id, "active": False}
            return {
                "id": eq_id,
                "active": True,
                "owner": lease.get("owner"),
                "expires_at": lease.get("expires_at"),
                "ttl": lease.get("ttl"),
            }

    def renew_lease(self, eq_id: str, token: str, ttl: Optional[float] = None) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        with self._lock():
            lease = self._active_lease_locked(eq_id)
            if lease is None or not token or lease.get("token") != token:
                raise LeaseInvalid("Lease token is missing, expired or does not match")
            new_ttl = float(ttl) if ttl is not None else float(lease.get("ttl", 300))
            if new_ttl <= 0 or new_ttl > 86400:
                raise InvalidEquation("Lease ttl must be between 0 and 86400 seconds")
            lease = dict(lease)
            lease["ttl"] = new_ttl
            lease["expires_at"] = self._time() + new_ttl
            self._write_json(self._lease_path(eq_id), lease)
            return lease

    def release_lease(
        self, eq_id: str, *, token: Optional[str] = None, owner: Optional[str] = None
    ) -> Dict[str, Any]:
        eq_id = validate_id(eq_id)
        with self._lock():
            lease = self._active_lease_locked(eq_id)
            if lease is None:
                return {"id": eq_id, "released": False}
            token_ok = bool(token) and token == lease.get("token")
            owner_ok = bool(owner) and owner == lease.get("owner")
            if not (token_ok or owner_ok):
                raise LeaseInvalid("Lease token or owner does not match")
            try:
                self._lease_path(eq_id).unlink()
            except FileNotFoundError:
                pass
            return {"id": eq_id, "released": True}

    # -- bulk import/export ----------------------------------------------
    def import_equations_json(self, path: Path | str, *, replace: bool = False) -> Dict[str, Any]:
        source = Path(path)
        data = json.loads(source.read_text(encoding="utf-8"))
        entries = data.get("equations") if isinstance(data, dict) else data
        if not isinstance(entries, list):
            raise InvalidEquation("Expected a JSON list of equations or an object with an 'equations' list")
        imported = 0
        replaced = 0
        unchanged = 0
        skipped = 0
        errors: List[Dict[str, Any]] = []
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                errors.append({"index": index, "error": "entry is not an object"})
                continue
            raw_id = entry.get("id") or new_equation_id()
            try:
                eq_id = validate_id(raw_id)
            except InvalidId as exc:
                errors.append({"index": index, "id": raw_id, "error": exc.message})
                continue
            record = {
                "kind": entry.get("kind", "display"),
                "ast": entry.get("ast") or {},
                "latex": entry.get("latex"),
                "style": entry.get("style") or {},
                "numbering": entry.get("numbering"),
                "source": entry.get("source", "library"),
                "title": entry.get("title", ""),
                "category": entry.get("category", ""),
                "description": entry.get("description", ""),
                "tags": entry.get("tags") or [],
                "extra": entry.get("extra") or {},
            }
            try:
                if self.exists(eq_id):
                    if not replace:
                        skipped += 1
                        continue
                    current = self.get(eq_id)
                    updated = self.put(eq_id, record, if_match=current["etag"])
                    if updated["etag"] == current["etag"]:
                        unchanged += 1
                    else:
                        replaced += 1
                else:
                    self.create(record, eq_id=eq_id)
                    imported += 1
            except LibraryError as exc:
                errors.append({"index": index, "id": eq_id, "code": exc.code, "error": exc.message})
        return {
            "ok": not errors,
            "total": len(entries),
            "imported": imported,
            "replaced": replaced,
            "unchanged": unchanged,
            "skipped": skipped,
            "errors": errors,
        }

    def export_equations_json(self, output: Optional[Path | str] = None) -> Dict[str, Any]:
        listing = self.list(sort="id", order="asc", limit=10**9, offset=0, full=True)
        equations = []
        for snapshot in listing["equations"]:
            equations.append(
                {
                    "id": snapshot["id"],
                    "title": snapshot.get("title", ""),
                    "latex": snapshot.get("latex") or "",
                    "category": snapshot.get("category", ""),
                    "description": snapshot.get("description", ""),
                    "tags": list(snapshot.get("tags") or []),
                }
            )
        categories = [item["name"] for item in self.categories()]
        document = {
            "version": 1,
            "count": len(equations),
            "categories": categories,
            "equations": equations,
        }
        if output is not None:
            atomic_write_bytes(
                Path(output),
                (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            )
        return document


__all__ = [
    "EquationLibrary",
    "LIBRARY_FORMAT",
    "SNAPSHOT_FORMAT",
    "default_library_dir",
    "new_equation_id",
    "normalize_snapshot",
    "reference_for",
    "to_equation_record",
    "utcnow",
    "validate_id",
    "verify_snapshot",
]
