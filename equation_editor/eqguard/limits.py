"""Limit tables for guarded intake.

All limits are expressed in bytes, characters or element counts and are plain
dataclasses so callers can tighten them per document class or relax them for
trusted batch jobs.  ``DEFAULT_LIMITS`` is sized for ordinary Word and
PowerPoint files: large enough for real documents, small enough that a hostile
package cannot exhaust memory or CPU.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

KIB = 1024
MIB = 1024 * 1024


@dataclass(frozen=True)
class ArchiveLimits:
    """Limits applied while opening a ZIP/OOXML container."""

    max_archive_bytes: int = 192 * MIB
    max_entries: int = 4096
    max_entry_bytes: int = 64 * MIB
    max_total_bytes: int = 192 * MIB
    max_compression_ratio: float = 200.0
    ratio_check_min_bytes: int = 64 * KIB
    max_name_length: int = 512
    max_path_depth: int = 16
    allow_encrypted: bool = False
    allow_unsupported_compression: bool = False


@dataclass(frozen=True)
class XMLLimits:
    """Limits applied while parsing one XML part."""

    max_bytes: int = 32 * MIB
    max_depth: int = 128
    max_elements: int = 2_000_000
    max_attributes_per_element: int = 256
    max_attribute_length: int = 64 * KIB
    max_text_chunk: int = 8 * MIB
    max_total_text: int = 64 * MIB
    max_comment_bytes: int = 1 * MIB
    max_comments: int = 4096


@dataclass(frozen=True)
class PayloadLimits:
    """Limits applied while decoding an equation JSON payload."""

    max_bytes: int = 4 * MIB
    max_depth: int = 64
    max_nodes: int = 200_000
    max_string_length: int = 1 * MIB
    max_key_length: int = 256
    max_keys_per_object: int = 1024
    max_array_items: int = 100_000
    max_number_digits: int = 64
    max_id_length: int = 128
    max_rev: int = 2 ** 31 - 1


@dataclass(frozen=True)
class PngLimits:
    """Limits applied while inspecting a PNG picture and its text chunks."""

    max_bytes: int = 32 * MIB
    max_chunks: int = 8192
    max_chunk_bytes: int = 16 * MIB
    max_text_bytes: int = 4 * MIB
    max_total_text: int = 16 * MIB
    max_text_chunks: int = 64
    max_width: int = 32768
    max_height: int = 32768


@dataclass(frozen=True)
class SvgLimits:
    """Limits applied while checking an SVG picture."""

    max_bytes: int = 8 * MIB
    max_elements: int = 200_000
    max_depth: int = 64
    max_attributes_per_element: int = 256
    max_attribute_length: int = 64 * KIB
    max_text_chunk: int = 2 * MIB
    max_total_text: int = 8 * MIB


@dataclass(frozen=True)
class IntakeLimits:
    """Aggregate limits used by the package scanner and CLI."""

    archive: ArchiveLimits = field(default_factory=ArchiveLimits)
    xml: XMLLimits = field(default_factory=XMLLimits)
    payload: PayloadLimits = field(default_factory=PayloadLimits)
    png: PngLimits = field(default_factory=PngLimits)
    svg: SvgLimits = field(default_factory=SvgLimits)
    # XML parts parsed into a tree by the scanner (customXml items) are smaller
    # than the main document part; the streaming document scan keeps the full
    # xml limits.
    max_customxml_bytes: int = 16 * MIB
    max_candidates: int = 8192
    max_anchors: int = 8192

    def with_archive(self, **changes) -> "IntakeLimits":
        return replace(self, archive=replace(self.archive, **changes))


DEFAULT_LIMITS = IntakeLimits()


def xml_limits_for_svg(svg: SvgLimits) -> XMLLimits:
    """Map SVG limits onto the XML parser limits used for the same document."""
    return XMLLimits(
        max_bytes=svg.max_bytes,
        max_depth=svg.max_depth,
        max_elements=svg.max_elements,
        max_attributes_per_element=svg.max_attributes_per_element,
        max_attribute_length=svg.max_attribute_length,
        max_text_chunk=svg.max_text_chunk,
        max_total_text=svg.max_total_text,
        max_comment_bytes=256 * KIB,
        max_comments=1024,
    )
