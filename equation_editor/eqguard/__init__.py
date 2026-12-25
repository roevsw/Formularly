"""eqguard: defensive intake for Formularly equation objects in OOXML packages.

Public entry points:

* :func:`eqguard.scan.scan_package` - scan a .docx/.pptx for own, tampered,
  damaged and foreign equation objects and for unsafe package constructs.
* :func:`eqguard.canonical.verify_payload` / :func:`eqguard.canonical.seal_payload`
  - validate, hash and seal the lossless JSON payload.
* :func:`eqguard.ziputil.open_package` / :func:`eqguard.ziputil.safe_extract`
  - bounded ZIP handling and path-safe extraction.
* :func:`eqguard.xmlsafe.parse_xml` / :func:`eqguard.xmlsafe.walk_xml`
  - entity-free, bounded XML parsing.
* :func:`eqguard.pngsafe.extract_png_payloads` and
  :func:`eqguard.svgsafe.extract_svg_payloads` - picture payload extraction with
  SVG safety checks.
* :class:`eqguard.quarantine.QuarantineSink` - content-addressed storage for
  rejected blobs.
"""
from __future__ import annotations

from .canonical import (
    FORMAT_NAME, FORMAT_VERSION, PayloadVerdict, ast_digest, canonical_json,
    classify_bytes, extract_digest, record_digest, seal_payload,
    seal_payload_bytes, sha256_hex, strip_digest, verify_payload, verify_record,
)
from .errors import (
    ArchiveError, EqGuardError, ExtractionError, ImageError, PayloadError,
    QuarantineError, SvgError, XMLSecurityError,
)
from .limits import (
    ArchiveLimits, IntakeLimits, PayloadLimits, PngLimits, SvgLimits, XMLLimits,
    DEFAULT_LIMITS,
)
from .pngsafe import PngInfo, PngText, extract_png_payloads, inspect_png
from .quarantine import (
    EquationCandidate, Finding, PackageReport, QuarantineSink,
)
from .scan import scan_bytes, scan_file, scan_package
from .svgsafe import SvgVerdict, assert_svg_safe, check_svg, extract_svg_payloads
from .xmlsafe import XmlStats, check_xml, parse_xml, walk_xml
from .ziputil import (
    ArchiveStats, BoundedPackage, open_package, resolve_target, safe_extract,
    extract_parts, rels_part_name, source_from_rels, validate_part_name,
)

__all__ = [
    "ArchiveError", "ArchiveLimits", "ArchiveStats", "BoundedPackage",
    "DEFAULT_LIMITS", "EquationCandidate", "EqGuardError", "ExtractionError",
    "FORMAT_NAME", "FORMAT_VERSION", "Finding", "ImageError", "IntakeLimits",
    "PackageReport", "PayloadError", "PayloadLimits", "PayloadVerdict",
    "PngInfo", "PngLimits", "PngText", "QuarantineError", "QuarantineSink",
    "SvgError", "SvgLimits", "SvgVerdict", "XMLLimits", "XmlStats",
    "assert_svg_safe", "ast_digest", "canonical_json", "check_svg", "check_xml",
    "classify_bytes", "extract_digest", "extract_parts", "extract_png_payloads",
    "extract_svg_payloads", "inspect_png", "open_package", "parse_xml",
    "record_digest", "rels_part_name", "resolve_target", "safe_extract",
    "scan_bytes", "scan_file", "scan_package", "seal_payload",
    "seal_payload_bytes", "sha256_hex", "source_from_rels", "strip_digest",
    "validate_part_name", "verify_payload", "verify_record", "walk_xml",
]
