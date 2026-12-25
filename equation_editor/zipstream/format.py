"""ZIP record structures and helpers shared by the reader and the patcher.

The module works on classic ZIP records and ZIP64 extensions as used by
``.docx`` and ``.pptx`` packages.  Only the Python standard library is used.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, replace
from typing import Iterator, List, Tuple

from .errors import PackageFormatError

# Signatures -----------------------------------------------------------------
SIG_LOCAL = 0x04034B50
SIG_CENTRAL = 0x02014B50
SIG_EOCD = 0x06054B50
SIG_ZIP64_EOCD = 0x06064B50
SIG_ZIP64_LOCATOR = 0x07064B50
SIG_DESCRIPTOR = 0x08074B50

# General purpose bit flags --------------------------------------------------
FLAG_ENCRYPTED = 0x0001
FLAG_DATA_DESCRIPTOR = 0x0008
FLAG_UTF8 = 0x0800

# Compression methods --------------------------------------------------------
METHOD_STORED = 0
METHOD_DEFLATED = 8
SUPPORTED_METHODS = (METHOD_STORED, METHOD_DEFLATED)

# Limits ---------------------------------------------------------------------
# Keep offsets and sizes below the signed 32-bit ceiling so that readers that
# are strict about the classic fields never see a value that looks negative.
ZIP64_LIMIT = (1 << 31) - 1
ZIP64_COUNT_LIMIT = 0xFFFF
MAX_COMMENT = 0xFFFF
MAX_NAME = 0xFFFF

# Deterministic timestamp used for rewritten and new entries.
ZIP_EPOCH = (2020, 1, 1, 0, 0, 0)
DEFAULT_EXTERNAL_ATTR = 0o600 << 16
UNIX_VERSION = 3

# Struct layouts -------------------------------------------------------------
LOCAL_HEADER = struct.Struct("<IHHHHHIIIHH")      # 30 bytes
CENTRAL_HEADER = struct.Struct("<IHHHHHHIIIHHHHHII")  # 46 bytes
EOCD = struct.Struct("<IHHHHIIH")                  # 22 bytes
ZIP64_EOCD = struct.Struct("<IQHHIIQQQQ")          # 56 bytes
ZIP64_LOCATOR = struct.Struct("<IIQI")             # 20 bytes
ZIP64_EXTRA = struct.Struct("<HHQQQ")              # 28 bytes: id, len, 3 values
ZIP64_LOCAL_EXTRA = struct.Struct("<HHQQ")         # 20 bytes: id, len, 2 values

CENTRAL_EXTRA_FIELDS = {
    0x0001,  # ZIP64 extended information
    0x7075,  # Info-ZIP Unicode path
}


def dos_datetime(date_time: Tuple[int, int, int, int, int, int]) -> Tuple[int, int]:
    """Convert ``(year, month, day, hour, minute, second)`` to DOS time/date."""
    year, month, day, hour, minute, second = date_time
    if year < 1980:
        year = 1980
    if year > 2107:
        year = 2107
    month = min(max(int(month), 1), 12)
    day = min(max(int(day), 1), 31)
    hour = min(max(int(hour), 0), 23)
    minute = min(max(int(minute), 0), 59)
    second = min(max(int(second), 0), 59)
    dos_time = (hour << 11) | (minute << 5) | (second // 2)
    dos_date = ((year - 1980) << 9) | (month << 5) | day
    return dos_time, dos_date


def dos_to_datetime(dos_time: int, dos_date: int) -> Tuple[int, int, int, int, int, int]:
    """Convert DOS time/date words back to a tuple."""
    second = (dos_time & 0x1F) * 2
    minute = (dos_time >> 5) & 0x3F
    hour = (dos_time >> 11) & 0x1F
    day = dos_date & 0x1F
    month = (dos_date >> 5) & 0x0F
    year = ((dos_date >> 9) & 0x7F) + 1980
    return year, month, day, hour, minute, second


def iter_extra(extra: bytes) -> List[Tuple[int, bytes]]:
    """Split an extra-field blob into ``(field_id, payload)`` pairs."""
    out: List[Tuple[int, bytes]] = []
    pos = 0
    size = len(extra)
    while pos < size:
        if pos + 4 > size:
            raise PackageFormatError("truncated extra field header")
        field_id, length = struct.unpack_from("<HH", extra, pos)
        pos += 4
        if pos + length > size:
            raise PackageFormatError("truncated extra field payload")
        out.append((field_id, extra[pos:pos + length]))
        pos += length
    return out


def strip_extra(extra: bytes, field_ids) -> bytes:
    """Rebuild ``extra`` without the given field ids, preserving order."""
    if not extra:
        return b""
    out = bytearray()
    for field_id, payload in iter_extra(extra):
        if field_id in field_ids:
            continue
        out += struct.pack("<HH", field_id, len(payload))
        out += payload
    return bytes(out)


def decode_name(raw: bytes, flags: int, extra: bytes = b"") -> str:
    """Decode an entry name using the UTF-8 flag or the Info-ZIP Unicode path."""
    if flags & FLAG_UTF8:
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PackageFormatError(f"invalid UTF-8 entry name: {exc}") from exc
    try:
        fields = iter_extra(extra) if extra else []
    except PackageFormatError:
        fields = []
    for field_id, payload in fields:
        if field_id == 0x7075 and len(payload) >= 5:
            version = payload[0]
            name_crc = struct.unpack_from("<I", payload, 1)[0]
            if version == 1 and name_crc == (zlib.crc32(raw) & 0xFFFFFFFF):
                try:
                    return payload[5:].decode("utf-8")
                except UnicodeDecodeError:
                    break
    return raw.decode("cp437")


def encode_name(name: str) -> Tuple[bytes, int]:
    """Encode a new entry name; return ``(bytes, utf8_flag)``."""
    try:
        raw = name.encode("ascii")
        return raw, 0
    except UnicodeEncodeError:
        raw = name.encode("utf-8")
        if len(raw) > MAX_NAME:
            raise ValueError("entry name is too long for a ZIP record")
        return raw, FLAG_UTF8


def validate_part_name(name: str) -> str:
    """Check a part name for safe use as a new OOXML package part."""
    if not isinstance(name, str) or not name:
        raise ValueError("part name must be a non-empty string")
    if "\x00" in name:
        raise ValueError("part name contains a NUL byte")
    if "\\" in name:
        raise ValueError("part name must use forward slashes")
    if name.startswith("/") or name.endswith("/"):
        raise ValueError("part name must be relative and must not end with '/'")
    for segment in name.split("/"):
        if segment in ("", ".", ".."):
            raise ValueError(f"invalid segment {segment!r} in part name {name!r}")
    raw = name.encode("utf-8")
    if len(raw) > MAX_NAME:
        raise ValueError("part name is too long")
    return name


@dataclass
class Entry:
    """Metadata for one archive entry (central-directory view)."""

    name: str
    raw_name: bytes
    flags: int
    compress_type: int
    date_time: Tuple[int, int, int, int, int, int]
    crc32: int
    compress_size: int
    file_size: int
    local_header_offset: int
    internal_attr: int = 0
    external_attr: int = 0
    version_made_by: int = (UNIX_VERSION << 8) | 20
    version_needed: int = 20
    comment: bytes = b""
    extra: bytes = b""
    disk_start: int = 0

    # Derived from the local header; not stored in the central directory.
    data_offset: int = 0
    local_record_length: int = 0
    has_data_descriptor: bool = False
    zip64_sizes: bool = False

    @property
    def is_dir(self) -> bool:
        return self.name.endswith("/")

    def with_offset(self, offset: int) -> "Entry":
        shift = offset - self.local_header_offset
        return replace(
            self,
            local_header_offset=offset,
            data_offset=self.data_offset + shift,
        )

    def clone(self) -> "Entry":
        return replace(self)


def build_local_header(entry_name: bytes, flags: int, method: int, dose: Tuple[int, int],
                       crc: int, compress_size: int, file_size: int,
                       zip64: bool, version_needed: int) -> bytes:
    """Build a 30-byte local file header plus name and any extra field."""
    dos_time, dos_date = dose
    if zip64:
        extra = ZIP64_LOCAL_EXTRA.pack(0x0001, 16, file_size, compress_size)
        comp_field = 0xFFFFFFFF
        size_field = 0xFFFFFFFF
        version_needed = max(version_needed, 45)
    else:
        extra = b""
        comp_field = compress_size
        size_field = file_size
    header = LOCAL_HEADER.pack(
        SIG_LOCAL, version_needed, flags, method, dos_time, dos_date,
        crc, comp_field, size_field, len(entry_name), len(extra),
    )
    return header + entry_name + extra


def build_central_header(entry: Entry, offset: int, zip64_limit: int = ZIP64_LIMIT) -> bytes:
    """Build one central-directory record for ``entry`` at new offset."""
    raw_name = entry.raw_name or entry.name.encode("utf-8")
    extra = strip_extra(entry.extra, {0x0001}) if entry.extra else b""
    offset_field = offset
    size_field = entry.file_size
    comp_field = entry.compress_size
    needs_zip64 = (
        entry.file_size >= zip64_limit
        or entry.compress_size >= zip64_limit
        or offset >= zip64_limit
        or entry.disk_start > 0xFFFF
    )
    version_needed = entry.version_needed
    if needs_zip64:
        if entry.disk_start > 0xFFFF:
            raise PackageFormatError("multi-disk archives are not supported")
        extra = ZIP64_EXTRA.pack(
            0x0001, 24, entry.file_size, entry.compress_size, offset,
        ) + extra
        size_field = 0xFFFFFFFF
        comp_field = 0xFFFFFFFF
        offset_field = 0xFFFFFFFF
        version_needed = max(version_needed, 45)
    if len(raw_name) > MAX_NAME:
        raise PackageFormatError(f"entry name too long: {entry.name!r}")
    if len(extra) > 0xFFFF:
        raise PackageFormatError(f"extra field too long for {entry.name!r}")
    if len(entry.comment) > MAX_COMMENT:
        raise PackageFormatError(f"comment too long for {entry.name!r}")
    dos_time, dos_date = dos_datetime(entry.date_time)
    version_made_by = entry.version_made_by or ((UNIX_VERSION << 8) | 20)
    header = CENTRAL_HEADER.pack(
        SIG_CENTRAL,
        version_made_by & 0xFFFF,
        version_needed & 0xFFFF,
        entry.flags & 0xFFFF,
        entry.compress_type & 0xFFFF,
        dos_time,
        dos_date,
        entry.crc32 & 0xFFFFFFFF,
        comp_field,
        size_field,
        len(raw_name),
        len(extra),
        len(entry.comment),
        0,
        entry.internal_attr & 0xFFFF,
        entry.external_attr & 0xFFFFFFFF,
        offset_field,
    )
    return header + raw_name + extra + entry.comment


def iter_data_chunks(source, chunk_size: int) -> Iterator[bytes]:
    """Normalise bytes/file-like/iterable inputs to a chunk iterator."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        view = memoryview(source)
        for pos in range(0, len(view), chunk_size):
            yield bytes(view[pos:pos + chunk_size])
        return
    if hasattr(source, "read"):
        while True:
            chunk = source.read(chunk_size)
            if not chunk:
                return
            if not isinstance(chunk, (bytes, bytearray, memoryview)):
                raise TypeError("binary stream expected")
            yield bytes(chunk)
        return
    for chunk in source:
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise TypeError("iterable of bytes expected")
        if chunk:
            yield bytes(chunk)


def deflate_chunks(chunks: Iterator[bytes], level: int) -> Iterator[bytes]:
    """Raw-deflate a chunk stream deterministically."""
    compressor = zlib.compressobj(level, zlib.DEFLATED, -15)
    for chunk in chunks:
        out = compressor.compress(chunk)
        if out:
            yield out
    tail = compressor.flush()
    if tail:
        yield tail
