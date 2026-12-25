"""Random-access, bounded-memory reader for ZIP / OOXML packages.

The reader parses the end-of-central-directory record (including ZIP64),
loads entry metadata without decompressing content, validates local headers
once, and streams entry content on demand in fixed-size chunks.
"""
from __future__ import annotations

import os
import struct
import threading
import zlib
from pathlib import Path
from typing import BinaryIO, Iterator, List, Optional, Union

from .errors import (
    DuplicateEntryError,
    EncryptedEntryError,
    EntryNotFoundError,
    IntegrityError,
    PackageFormatError,
    SizeLimitError,
    UnsupportedCompressionError,
)
from .format import (
    CENTRAL_HEADER,
    EOCD,
    FLAG_DATA_DESCRIPTOR,
    FLAG_ENCRYPTED,
    LOCAL_HEADER,
    METHOD_DEFLATED,
    METHOD_STORED,
    SIG_CENTRAL,
    SIG_DESCRIPTOR,
    SIG_EOCD,
    SIG_LOCAL,
    SIG_ZIP64_EOCD,
    SIG_ZIP64_LOCATOR,
    ZIP64_EOCD,
    ZIP64_LOCATOR,
    Entry,
    decode_name,
    dos_to_datetime,
    iter_extra,
)

DEFAULT_CHUNK = 64 * 1024
MAX_EOCD_SEARCH = 22 + 0xFFFF


class _FileCursor:
    """Sequential reader over a file range with one bounded buffer."""

    def __init__(self, archive: "ZipArchive", offset: int, end: int, chunk_size: int):
        self._archive = archive
        self._pos = offset
        self._end = end
        self._chunk = chunk_size
        self._buf = bytearray()

    def read(self, n: int) -> bytes:
        while len(self._buf) < n and self._pos < self._end:
            take = min(self._chunk, self._end - self._pos)
            self._buf += self._archive._read_at(self._pos, take)
            self._pos += take
        if len(self._buf) < n:
            raise PackageFormatError("truncated central directory")
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def remaining(self) -> int:
        return (self._end - self._pos) + len(self._buf)


class EntryStream:
    """Chunked, CRC-checked stream over one archive entry."""

    def __init__(self, archive: "ZipArchive", entry: Entry, *,
                 chunk_size: Optional[int] = None,
                 verify_crc: bool = True,
                 max_entry_size: Optional[int] = None):
        self.archive = archive
        self.entry = entry
        self.chunk_size = chunk_size or archive.chunk_size
        self.verify_crc = verify_crc
        limits = [v for v in (archive.max_entry_size, max_entry_size) if v is not None]
        self.max_entry_size = min(limits) if limits else None
        self._gen = self._chunks()
        self._closed = False
        self._pending = b""

    def __enter__(self) -> "EntryStream":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._gen.close()
            except Exception:  # noqa: BLE001 - closing must not mask errors
                pass

    def chunks(self) -> Iterator[bytes]:
        for chunk in self._gen:
            yield chunk

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            parts: List[bytes] = []
            if self._pending:
                parts.append(self._pending)
                self._pending = b""
            for chunk in self._gen:
                parts.append(chunk)
            return b"".join(parts)
        if n == 0:
            return b""
        parts: List[bytes] = []
        remaining = n
        if self._pending:
            take = self._pending[:remaining]
            parts.append(take)
            self._pending = self._pending[len(take):]
            remaining -= len(take)
        while remaining > 0:
            try:
                chunk = next(self._gen)
            except StopIteration:
                break
            if len(chunk) > remaining:
                parts.append(chunk[:remaining])
                self._pending = chunk[remaining:]
                remaining = 0
            else:
                parts.append(chunk)
                remaining -= len(chunk)
        return b"".join(parts)

    def _chunks(self) -> Iterator[bytes]:
        entry = self.entry
        if entry.flags & FLAG_ENCRYPTED:
            raise EncryptedEntryError(f"encrypted entry: {entry.name}")
        if entry.compress_type not in (METHOD_STORED, METHOD_DEFLATED):
            raise UnsupportedCompressionError(
                f"{entry.name}: compression method {entry.compress_type} is not supported")
        if self.max_entry_size is not None and entry.file_size > self.max_entry_size:
            raise SizeLimitError(
                f"{entry.name}: uncompressed size {entry.file_size} exceeds limit "
                f"{self.max_entry_size}")
        total_out = 0
        crc = 0
        remaining = entry.compress_size
        pos = entry.data_offset
        if remaining == 0:
            if entry.file_size != 0:
                raise IntegrityError(f"{entry.name}: empty data but size {entry.file_size}")
            if self.verify_crc and entry.crc32 != 0:
                raise IntegrityError(f"{entry.name}: empty data but non-zero CRC")
            return
        if entry.compress_type == METHOD_STORED:
            while remaining > 0:
                take = min(self.chunk_size, remaining)
                chunk = self.archive._read_at(pos, take)
                pos += take
                remaining -= take
                total_out += len(chunk)
                if self.max_entry_size is not None and total_out > self.max_entry_size:
                    raise SizeLimitError(f"{entry.name}: expands past limit")
                crc = zlib.crc32(chunk, crc)
                yield chunk
        else:
            dec = zlib.decompressobj(-15)
            while remaining > 0:
                take = min(self.chunk_size, remaining)
                raw = self.archive._read_at(pos, take)
                pos += take
                remaining -= take
                try:
                    out = dec.decompress(raw)
                except zlib.error as exc:
                    raise IntegrityError(f"{entry.name}: deflate error: {exc}") from exc
                if out:
                    total_out += len(out)
                    if self.max_entry_size is not None and total_out > self.max_entry_size:
                        raise SizeLimitError(f"{entry.name}: expands past limit")
                    crc = zlib.crc32(out, crc)
                    yield out
            try:
                tail = dec.flush()
            except zlib.error as exc:
                raise IntegrityError(f"{entry.name}: deflate error: {exc}") from exc
            if tail:
                total_out += len(tail)
                if self.max_entry_size is not None and total_out > self.max_entry_size:
                    raise SizeLimitError(f"{entry.name}: expands past limit")
                crc = zlib.crc32(tail, crc)
                yield tail
            if not dec.eof:
                raise IntegrityError(f"{entry.name}: truncated deflate stream")
            if dec.unused_data:
                raise IntegrityError(f"{entry.name}: trailing bytes after deflate stream")
        if total_out != entry.file_size:
            raise IntegrityError(
                f"{entry.name}: size mismatch (got {total_out}, expected {entry.file_size})")
        if self.verify_crc and (crc & 0xFFFFFFFF) != (entry.crc32 & 0xFFFFFFFF):
            raise IntegrityError(
                f"{entry.name}: CRC mismatch (got {crc & 0xFFFFFFFF:08x}, "
                f"expected {entry.crc32:08x})")


def _safe_extract_path(dest: Path, name: str) -> Path:
    if not name or name.startswith("/") or "\\" in name or "\x00" in name:
        raise ValueError(f"unsafe archive name: {name!r}")
    if len(name) >= 2 and name[1] == ":":
        raise ValueError(f"unsafe archive name: {name!r}")
    trimmed = name[:-1] if name.endswith("/") else name
    parts = trimmed.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"unsafe archive name: {name!r}")
    root = dest.resolve()
    target = (root / trimmed).resolve()
    if root != target and root not in target.parents:
        raise ValueError(f"archive entry escapes destination: {name!r}")
    return target


class ZipArchive:
    """Read-only view of a ZIP file with random access and streaming reads."""

    def __init__(self, source: Union[str, os.PathLike, BinaryIO], *,
                 chunk_size: int = DEFAULT_CHUNK,
                 max_entry_size: Optional[int] = None,
                 max_total_size: Optional[int] = None,
                 verify_local_headers: bool = True):
        self.chunk_size = max(1024, int(chunk_size))
        self.max_entry_size = max_entry_size
        self.max_total_size = max_total_size
        self._lock = threading.RLock()
        self._owned = False
        self._path: Optional[Path] = None
        if isinstance(source, (str, os.PathLike)):
            self._path = Path(source)
            self._fh = open(self._path, "rb")
            self._owned = True
        else:
            if not (hasattr(source, "read") and hasattr(source, "seek")):
                raise TypeError("source must be a path or a seekable binary file")
            self._fh = source
        try:
            self._fh.seek(0, os.SEEK_END)
            self._file_size = self._fh.tell()
            self._fh.seek(0)
            if self._file_size < EOCD.size:
                raise PackageFormatError("file is too small to be a ZIP archive")
            self.entries: List[Entry] = []
            self._by_name: dict[str, Entry] = {}
            self.comment = b""
            self._parse_archive()
            if verify_local_headers:
                self._validate_local_headers()
            self._check_duplicates()
        except Exception:
            self.close()
            raise

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        if self._owned:
            try:
                self._fh.close()
            except Exception:  # noqa: BLE001
                pass
            self._owned = False

    def __enter__(self) -> "ZipArchive":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- low level ---------------------------------------------------------
    @property
    def file_size(self) -> int:
        return self._file_size

    def _read_at(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0 or offset + length > self._file_size:
            raise PackageFormatError(
                f"read out of bounds at {offset}+{length} (file size {self._file_size})")
        with self._lock:
            self._fh.seek(offset)
            data = self._fh.read(length)
        if len(data) != length:
            raise PackageFormatError("truncated archive")
        return data

    def _find_eocd_offset(self) -> int:
        tail_len = min(self._file_size, MAX_EOCD_SEARCH)
        start = self._file_size - tail_len
        tail = self._read_at(start, tail_len)
        pos = tail.rfind(b"PK\x05\x06")
        while pos != -1:
            if pos + EOCD.size <= tail_len:
                comment_len = struct.unpack_from("<H", tail, pos + 20)[0]
                if pos + EOCD.size + comment_len == tail_len:
                    return start + pos
            pos = tail.rfind(b"PK\x05\x06", 0, pos)
        raise PackageFormatError("missing end of central directory record")

    def _parse_archive(self) -> None:
        eocd_offset = self._find_eocd_offset()
        raw_eocd = self._read_at(eocd_offset, EOCD.size)
        (sig, disk_no, cd_disk, entries_disk, entries_total,
         cd_size, cd_offset, comment_len) = EOCD.unpack(raw_eocd)
        if sig != SIG_EOCD:
            raise PackageFormatError("bad end of central directory signature")
        self.comment = self._read_at(eocd_offset + EOCD.size, comment_len)
        z64_offset = None
        z64 = None
        if eocd_offset >= ZIP64_LOCATOR.size:
            loc = self._read_at(eocd_offset - ZIP64_LOCATOR.size, ZIP64_LOCATOR.size)
            (lsig, z_disk, z_off, z_disks) = ZIP64_LOCATOR.unpack(loc)
            if lsig == SIG_ZIP64_LOCATOR:
                if z_disk != 0 or z_disks not in (0, 1):
                    raise PackageFormatError("multi-disk archives are not supported")
                if z_off + ZIP64_EOCD.size > self._file_size:
                    raise PackageFormatError("ZIP64 end of central directory out of range")
                rec = self._read_at(z_off, ZIP64_EOCD.size)
                (zsig, zsize, z_made, z_needed, z_disk_no, z_cd_disk,
                 z_entries_disk, z_entries_total, z_cd_size, z_cd_offset) = \
                    ZIP64_EOCD.unpack(rec)
                if zsig != SIG_ZIP64_EOCD:
                    raise PackageFormatError("bad ZIP64 end of central directory signature")
                if zsize < 44 or z_off + 12 + zsize > self._file_size:
                    raise PackageFormatError("invalid ZIP64 end of central directory size")
                z64_offset = z_off
                z64 = (z_disk_no, z_cd_disk, z_entries_disk, z_entries_total,
                       z_cd_size, z_cd_offset)
        if z64 is not None:
            (disk_no, cd_disk, entries_disk, entries_total,
             cd_size, cd_offset) = z64
        elif (entries_disk == 0xFFFF or entries_total == 0xFFFF
              or cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF):
            raise PackageFormatError("ZIP64 archive is missing its locator record")
        if disk_no != 0 or cd_disk != 0 or entries_disk != entries_total:
            raise PackageFormatError("multi-disk archives are not supported")
        if entries_total > 10_000_000:
            raise PackageFormatError("unreasonable central directory entry count")
        if cd_offset + cd_size > self._file_size:
            raise PackageFormatError("central directory out of range")
        cursor = _FileCursor(self, cd_offset, cd_offset + cd_size, self.chunk_size)
        for _ in range(entries_total):
            header = cursor.read(CENTRAL_HEADER.size)
            fields = CENTRAL_HEADER.unpack(header)
            (csig, version_made_by, version_needed, flags, method,
             dos_time, dos_date, crc, comp_size, uncomp_size,
             name_len, extra_len, comment_len, disk_start,
             internal_attr, external_attr, local_offset) = fields
            if csig != SIG_CENTRAL:
                raise PackageFormatError("bad central directory record signature")
            blob = cursor.read(name_len + extra_len + comment_len)
            raw_name = blob[:name_len]
            extra = blob[name_len:name_len + extra_len]
            comment = blob[name_len + extra_len:]
            name = decode_name(raw_name, flags, extra)
            zip64_sizes = False
            if (comp_size == 0xFFFFFFFF or uncomp_size == 0xFFFFFFFF
                    or local_offset == 0xFFFFFFFF or disk_start == 0xFFFF):
                zdata = None
                for fid, payload in iter_extra(extra):
                    if fid == 0x0001:
                        zdata = payload
                        break
                if zdata is None:
                    raise PackageFormatError(f"{name}: missing ZIP64 extra field")
                zp = 0

                def take64() -> int:
                    nonlocal zp
                    if zp + 8 > len(zdata):
                        raise PackageFormatError(f"{name}: truncated ZIP64 extra field")
                    value = struct.unpack_from("<Q", zdata, zp)[0]
                    zp += 8
                    return value

                if uncomp_size == 0xFFFFFFFF:
                    uncomp_size = take64()
                    zip64_sizes = True
                if comp_size == 0xFFFFFFFF:
                    comp_size = take64()
                    zip64_sizes = True
                if local_offset == 0xFFFFFFFF:
                    local_offset = take64()
                if disk_start == 0xFFFF:
                    if zp + 4 > len(zdata):
                        raise PackageFormatError(f"{name}: truncated ZIP64 disk field")
                    disk_start = struct.unpack_from("<I", zdata, zp)[0]
            if disk_start != 0:
                raise PackageFormatError("multi-disk archives are not supported")
            if flags & FLAG_ENCRYPTED:
                raise EncryptedEntryError(f"encrypted entry: {name}")
            entry = Entry(
                name=name,
                raw_name=raw_name,
                flags=flags,
                compress_type=method,
                date_time=dos_to_datetime(dos_time, dos_date),
                crc32=crc,
                compress_size=comp_size,
                file_size=uncomp_size,
                local_header_offset=local_offset,
                internal_attr=internal_attr,
                external_attr=external_attr,
                version_made_by=version_made_by,
                version_needed=version_needed,
                comment=comment,
                extra=extra,
                disk_start=disk_start,
                zip64_sizes=zip64_sizes,
            )
            self.entries.append(entry)
        if cursor.remaining() != 0:
            # Trailing padding inside the declared central-directory size is
            # unusual but harmless; ignore it.
            pass

    def _validate_local_headers(self) -> None:
        for entry in self.entries:
            off = entry.local_header_offset
            if off + LOCAL_HEADER.size > self._file_size:
                raise PackageFormatError(f"{entry.name}: local header out of range")
            raw = self._read_at(off, LOCAL_HEADER.size)
            (lsig, _ver, _lflags, lmethod, _ltime, _ldate, _lcrc,
             _lcomp, _luncomp, lname_len, lextra_len) = LOCAL_HEADER.unpack(raw)
            if lsig != SIG_LOCAL:
                raise PackageFormatError(f"{entry.name}: bad local header signature")
            if lmethod != entry.compress_type:
                raise PackageFormatError(
                    f"{entry.name}: local compression method differs from central directory")
            header_end = off + LOCAL_HEADER.size + lname_len + lextra_len
            if header_end + entry.compress_size > self._file_size:
                raise PackageFormatError(f"{entry.name}: local record out of range")
            local_name = self._read_at(off + LOCAL_HEADER.size, lname_len)
            if local_name != entry.raw_name:
                raise PackageFormatError(f"{entry.name}: local and central names differ")
            entry.data_offset = header_end
            desc_len = 0
            entry.has_data_descriptor = bool(entry.flags & FLAG_DATA_DESCRIPTOR)
            if entry.flags & FLAG_DATA_DESCRIPTOR:
                end = header_end + entry.compress_size
                avail = min(28, self._file_size - end)
                tail = self._read_at(end, avail) if avail > 0 else b""
                pos = 0
                if len(tail) >= 4 and struct.unpack_from("<I", tail, 0)[0] == SIG_DESCRIPTOR:
                    pos = 4

                def match(width: int) -> Optional[int]:
                    need = pos + 4 + 2 * width
                    if need > len(tail):
                        return None
                    crc = struct.unpack_from("<I", tail, pos)[0]
                    fmt = "<II" if width == 4 else "<QQ"
                    cs, us = struct.unpack_from(fmt, tail, pos + 4)
                    if crc == entry.crc32 and cs == entry.compress_size and us == entry.file_size:
                        return need
                    return None

                widths = (8, 4) if entry.zip64_sizes else (4, 8)
                found = None
                for width in widths:
                    found = match(width)
                    if found is not None:
                        break
                if found is None:
                    raise PackageFormatError(
                        f"{entry.name}: data descriptor does not match central directory")
                desc_len = found
            entry.local_record_length = header_end + entry.compress_size + desc_len - off

    def _check_duplicates(self) -> None:
        for entry in self.entries:
            if entry.name in self._by_name:
                raise DuplicateEntryError(f"duplicate archive entry: {entry.name}")
            self._by_name[entry.name] = entry

    # -- public API --------------------------------------------------------
    def names(self, include_dirs: bool = False) -> List[str]:
        return [e.name for e in self.entries if include_dirs or not e.is_dir]

    def infos(self, include_dirs: bool = True) -> List[Entry]:
        return [e for e in self.entries if include_dirs or not e.is_dir]

    def has(self, name: str) -> bool:
        return name in self._by_name

    def get(self, name: str) -> Entry:
        try:
            return self._by_name[name]
        except KeyError:
            raise EntryNotFoundError(name) from None

    def open_stream(self, name: str, *, verify_crc: bool = True,
                    max_entry_size: Optional[int] = None,
                    chunk_size: Optional[int] = None) -> EntryStream:
        return EntryStream(self, self.get(name), chunk_size=chunk_size,
                           verify_crc=verify_crc, max_entry_size=max_entry_size)

    def iter_chunks(self, name: str, *, chunk_size: Optional[int] = None,
                    verify_crc: bool = True,
                    max_entry_size: Optional[int] = None) -> Iterator[bytes]:
        with self.open_stream(name, chunk_size=chunk_size, verify_crc=verify_crc,
                              max_entry_size=max_entry_size) as stream:
            for chunk in stream.chunks():
                yield chunk

    def read_bytes(self, name: str, *, verify_crc: bool = True,
                   max_bytes: Optional[int] = None) -> bytes:
        with self.open_stream(name, verify_crc=verify_crc,
                              max_entry_size=max_bytes) as stream:
            return stream.read()

    read = read_bytes

    def copy_range(self, dst_fh: BinaryIO, offset: int, length: int,
                   chunk_size: Optional[int] = None) -> int:
        """Copy raw bytes from the archive to ``dst_fh`` in bounded chunks."""
        size = chunk_size or self.chunk_size
        pos = offset
        remaining = length
        while remaining > 0:
            take = min(size, remaining)
            dst_fh.write(self._read_at(pos, take))
            pos += take
            remaining -= take
        return length

    def extract(self, name: str, dest: Union[str, os.PathLike],
                *, overwrite: bool = False) -> Path:
        entry = self.get(name)
        dest_root = Path(dest)
        target = _safe_extract_path(dest_root, entry.name)
        if entry.is_dir:
            target.mkdir(parents=True, exist_ok=True)
            return target
        if target.exists() and not overwrite:
            raise FileExistsError(str(target))
        target.parent.mkdir(parents=True, exist_ok=True)
        with self.open_stream(name) as stream, open(target, "wb") as fh:
            for chunk in stream.chunks():
                fh.write(chunk)
        return target

    def extract_all(self, dest: Union[str, os.PathLike], *,
                    overwrite: bool = False,
                    max_total_size: Optional[int] = None) -> List[Path]:
        root = Path(dest)
        root.mkdir(parents=True, exist_ok=True)
        limit = max_total_size if max_total_size is not None else self.max_total_size
        total = 0
        out: List[Path] = []
        for entry in self.entries:
            target = _safe_extract_path(root, entry.name)
            if entry.is_dir:
                target.mkdir(parents=True, exist_ok=True)
                continue
            if target.exists() and not overwrite:
                raise FileExistsError(str(target))
            target.parent.mkdir(parents=True, exist_ok=True)
            with self.open_stream(entry.name) as stream, open(target, "wb") as fh:
                for chunk in stream.chunks():
                    total += len(chunk)
                    if limit is not None and total > limit:
                        raise SizeLimitError("archive expands past the configured total limit")
                    fh.write(chunk)
            out.append(target)
        return out

    def verify(self, *, check_crc: bool = True,
               max_total_size: Optional[int] = None) -> dict:
        errors: List[str] = []
        warnings: List[str] = []
        limit = max_total_size if max_total_size is not None else self.max_total_size
        seen_lower: dict[str, str] = {}
        for entry in self.entries:
            low = entry.name.lower()
            if low in seen_lower and seen_lower[low] != entry.name:
                warnings.append(
                    f"part names differ only by case: {seen_lower[low]!r} / {entry.name!r}")
            seen_lower.setdefault(low, entry.name)
        ordered = sorted(self.entries, key=lambda e: e.local_header_offset)
        prev = None
        for entry in ordered:
            if prev is not None and entry.local_header_offset < prev.local_header_offset + prev.local_record_length:
                errors.append(
                    f"overlapping records: {prev.name!r} and {entry.name!r}")
            prev = entry
        total = 0
        files = 0
        for entry in self.entries:
            if entry.is_dir:
                continue
            files += 1
            try:
                with self.open_stream(entry.name, verify_crc=check_crc) as stream:
                    for chunk in stream.chunks():
                        total += len(chunk)
                        if limit is not None and total > limit:
                            raise SizeLimitError("archive expands past the configured total limit")
            except SizeLimitError as exc:
                errors.append(f"{entry.name}: {exc}")
                break
            except Exception as exc:  # noqa: BLE001 - collect every failure
                errors.append(f"{entry.name}: {exc}")
        return {
            "ok": not errors,
            "entries": files,
            "bytes": total,
            "errors": errors,
            "warnings": warnings,
        }
