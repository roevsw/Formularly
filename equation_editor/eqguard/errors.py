"""Exception types used by eqguard.

Every exception carries a stable ``code`` string (for example ``zip.compression_ratio``)
so callers can classify failures without parsing human-readable text.  The
exceptions inherit from ``ValueError`` where the surrounding OPC code already
raises ``ValueError`` for malformed input.
"""
from __future__ import annotations


class EqGuardError(Exception):
    """Base class for guarded-intake failures."""

    def __init__(self, code: str, message: str = "", *, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {message}" if message else code)


class ArchiveError(EqGuardError, ValueError):
    """The ZIP container or one of its part names is not acceptable."""


class XMLSecurityError(EqGuardError, ValueError):
    """An XML part violates the parsing limits or uses forbidden constructs."""


class PayloadError(EqGuardError, ValueError):
    """An equation JSON payload is malformed or over its limits."""


class ImageError(EqGuardError, ValueError):
    """A PNG image is malformed or over its limits."""


class SvgError(EqGuardError, ValueError):
    """An SVG picture is malformed or contains active content."""


class ExtractionError(EqGuardError, ValueError):
    """A part cannot be extracted safely."""


class QuarantineError(EqGuardError, ValueError):
    """The quarantine sink cannot accept more data."""
