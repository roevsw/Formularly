"""Local equation library and revision store for Formularly.

The package keeps Formularly equation objects in a content-addressed local
store with immutable revisions, optimistic concurrency (ETags), edit leases,
search, preview caching and an HTTP API that plugs into the existing
``equation_editor.server`` handler.
"""
from __future__ import annotations

from .canonical import (
    ast_semantic_digest,
    canonical_bytes,
    canonical_json,
    content_digest,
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
from .previews import PreviewCache
from .store import (
    LIBRARY_FORMAT,
    SNAPSHOT_FORMAT,
    EquationLibrary,
    default_library_dir,
    new_equation_id,
    normalize_snapshot,
    reference_for,
    to_equation_record,
    utcnow,
    verify_snapshot,
)

__version__ = "0.4.1.0"

__all__ = [
    "Conflict",
    "EquationLibrary",
    "InvalidEquation",
    "InvalidId",
    "InvalidRevision",
    "LIBRARY_FORMAT",
    "LeaseHeld",
    "LeaseInvalid",
    "LibraryError",
    "NotFound",
    "PreconditionFailed",
    "PreconditionRequired",
    "PreviewCache",
    "SNAPSHOT_FORMAT",
    "__version__",
    "ast_semantic_digest",
    "canonical_bytes",
    "canonical_json",
    "content_digest",
    "default_library_dir",
    "etag_for",
    "etags_match",
    "format_digest",
    "new_equation_id",
    "normalize_snapshot",
    "reference_for",
    "sha256_hex",
    "snapshot_digest",
    "to_equation_record",
    "utcnow",
    "verify_snapshot",
]
