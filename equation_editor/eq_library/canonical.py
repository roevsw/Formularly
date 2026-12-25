"""Canonical JSON encoding and content hashing for equation snapshots.

The canonical form matches ``app/js/core/ast.js:canonicalJson``: object keys are
sorted, separators are compact, and non-ASCII text is kept as UTF-8.  Hashes
are SHA-256 over the canonical UTF-8 bytes and are written with a ``sha256:``
prefix so other formats can be added without ambiguity.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, Optional


def canonical_json(value: Any) -> str:
    """Return the deterministic JSON text for *value*.

    ``NaN`` and infinities are rejected because they are not valid JSON and
    would make a content hash ambiguous.
    """
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_digest(value: Any) -> str:
    """``sha256:<hex>`` digest of the canonical JSON form of *value*."""
    return "sha256:" + sha256_hex(canonical_bytes(value))


def ast_semantic_digest(ast: Any, latex: Optional[str] = None) -> str:
    """Digest of the mathematical meaning of an equation.

    The editor AST is authoritative when it carries nodes; otherwise the LaTeX
    source is used so imported library entries still have a stable identity.
    """
    if isinstance(ast, dict) and ast:
        return content_digest(ast)
    return content_digest({"latex": latex or ""})


def format_digest(
    kind: str,
    ast: Any,
    latex: Optional[str],
    style: Any,
    numbering: Any,
) -> str:
    """Digest of everything that affects the rendered result."""
    return content_digest(
        {
            "ast": ast or {},
            "kind": kind,
            "latex": latex or "",
            "numbering": numbering,
            "style": style or {},
        }
    )


_DIGEST_EXCLUDED = frozenset(
    {
        "rev",
        "created",
        "updated",
        "etag",
        "semantic_hash",
        "format_hash",
        "content_hash",
        "snapshot_hash",
    }
)


def snapshot_digest(snapshot: Dict[str, Any]) -> str:
    """Digest of a snapshot ignoring revision and timestamp bookkeeping."""
    payload = {k: v for k, v in snapshot.items() if k not in _DIGEST_EXCLUDED}
    return content_digest(payload)


def etag_for(snapshot: Dict[str, Any]) -> str:
    """Strong ETag for a stored snapshot, for example ``"3-a1b2c3d4e5f60718"``."""
    digest = snapshot.get("snapshot_hash") or snapshot_digest(snapshot)
    if digest.startswith("sha256:"):
        digest = digest[len("sha256:") :]
    rev = int(snapshot.get("rev", 1))
    return '"%d-%s"' % (rev, digest[:16])


def _clean_etag(token: str) -> str:
    token = token.strip()
    if token.startswith("W/"):
        token = token[2:].strip()
    return token


def etags_match(header_value: Optional[str], current: Optional[str]) -> bool:
    """Compare an ``If-Match``/``If-None-Match`` header with the current ETag.

    Supports ``*``, weak prefixes and comma separated lists.
    """
    if header_value is None or current is None:
        return False
    header_value = header_value.strip()
    if header_value == "*":
        return True
    current_clean = _clean_etag(current)
    for part in header_value.split(","):
        if not part.strip():
            continue
        if _clean_etag(part) == current_clean:
            return True
    return False


def _iter_strings(value: Any) -> Iterable[str]:
    """Yield every string or number in a JSON tree for text search."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, (int, float)):
        yield str(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)


def ast_text(ast: Any) -> str:
    """Flatten an AST to searchable text (values and node keys)."""
    return " ".join(_iter_strings(ast))
