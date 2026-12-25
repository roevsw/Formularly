"""Streaming incremental OOXML package reader, patcher and helpers.

Public API::

    from zipstream import ZipArchive, PackagePatcher, OoxmlPackage

    with PackagePatcher("paper.docx") as pkg:
        pkg.write_bytes("word/media/image9.svg", svg_bytes)
        pkg.commit()
"""
from __future__ import annotations

from .archive import EntryStream, ZipArchive
from .errors import (
    DuplicateEntryError,
    EncryptedEntryError,
    EntryNotFoundError,
    IntegrityError,
    PackageFormatError,
    SizeLimitError,
    UnsupportedCompressionError,
    ZipStreamError,
)
from .format import (
    DEFAULT_EXTERNAL_ATTR,
    METHOD_DEFLATED,
    METHOD_STORED,
    ZIP64_COUNT_LIMIT,
    ZIP64_LIMIT,
    ZIP_EPOCH,
    Entry,
    validate_part_name,
)
from .ooxml import (
    CT_NAME,
    CT_NS,
    CT_RELS,
    CT_XML,
    PR_NS,
    REL_NS,
    ContentTypes,
    OoxmlPackage,
    Relationships,
    relative_target,
    rels_part_name,
    resolve_part_name,
    source_from_rels,
)
from .patcher import PackageDiff, PackagePatcher, StagedPart

__all__ = [
    "ZipArchive", "EntryStream", "Entry",
    "PackagePatcher", "PackageDiff", "StagedPart",
    "OoxmlPackage", "ContentTypes", "Relationships",
    "ZipStreamError", "PackageFormatError", "EntryNotFoundError",
    "DuplicateEntryError", "UnsupportedCompressionError",
    "EncryptedEntryError", "SizeLimitError", "IntegrityError",
    "METHOD_DEFLATED", "METHOD_STORED", "ZIP_EPOCH",
    "ZIP64_LIMIT", "ZIP64_COUNT_LIMIT", "DEFAULT_EXTERNAL_ATTR",
    "validate_part_name", "rels_part_name", "source_from_rels",
    "resolve_part_name", "relative_target",
    "CT_NAME", "CT_NS", "PR_NS", "REL_NS", "CT_RELS", "CT_XML",
]

__version__ = "1.0.0"
