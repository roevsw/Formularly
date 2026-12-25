"""Exception hierarchy for the streaming OOXML package layer."""
from __future__ import annotations


class ZipStreamError(Exception):
    """Base class for every error raised by :mod:`zipstream`."""


class PackageFormatError(ZipStreamError):
    """The archive structure is malformed or unsupported."""


class EntryNotFoundError(ZipStreamError, KeyError):
    """A requested part does not exist in the package."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"no such part: {self.name}"


class DuplicateEntryError(PackageFormatError):
    """Two archive entries share a name."""


class UnsupportedCompressionError(ZipStreamError):
    """The entry uses a compression method we cannot decode."""


class EncryptedEntryError(ZipStreamError):
    """The entry is encrypted; encrypted packages are not supported."""


class SizeLimitError(ZipStreamError):
    """Reading the entry would exceed a configured size limit."""


class IntegrityError(ZipStreamError):
    """A CRC, size or structural check failed."""
