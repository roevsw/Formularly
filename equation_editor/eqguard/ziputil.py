"""Bounded OPC container intake, relationship target checks and safe extraction.

``open_package`` reads a ZIP/.docx/.pptx archive once, enforcing entry count,
per-entry and total size limits, compression-ratio limits, duplicate-name and
unsafe-path checks, and capping every read while it happens (a lying header
cannot make the reader allocate more than the limits allow).

``resolve_target`` applies OPC relationship resolution rules and refuses
targets that escape the package or use a URI scheme.  ``safe_extract`` writes
one part below a destination directory without following symlinks, rejecting
reserved Windows device names, and using an atomic replace.
"""
from __future__ import annotations

import io
import os
import stat
import posixpath
import re
import tempfile
import urllib.parse
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .errors import ArchiveError, ExtractionError
from .limits import ArchiveLimits, DEFAULT_LIMITS

_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_WINDOWS_FORBIDDEN = set('<>:"|?*')
_RESERVED_DEVICES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + ["COM%d" % i for i in range(1, 10)]
    + ["LPT%d" % i for i in range(1, 10)]
)
_CHUNK = 64 * 1024


@dataclass
class ZipEntry:
    name: str
    size: int
    compressed_size: int
    compress_type: int
    crc: int
    is_dir: bool
    data: bytes = b""


@dataclass
class ArchiveStats:
    entries: int = 0
    files: int = 0
    dirs: int = 0
    archive_bytes: int = 0
    compressed_bytes: int = 0
    uncompressed_bytes: int = 0
    max_ratio: float = 0.0

    def to_dict(self) -> dict:
        return {
            "entries": self.entries,
            "files": self.files,
            "dirs": self.dirs,
            "archive_bytes": self.archive_bytes,
            "compressed_bytes": self.compressed_bytes,
            "uncompressed_bytes": self.uncompressed_bytes,
            "max_ratio": round(self.max_ratio, 3),
        }


class BoundedPackage:
    """In-memory view of a validated OPC package."""

    def __init__(self, entries: Dict[str, ZipEntry], order: List[str],
                 limits: ArchiveLimits, stats: ArchiveStats):
        self._entries = entries
        self._order = order
        self.limits = limits
        self.stats = stats

    def names(self) -> List[str]:
        return list(self._order)

    def has(self, name: str) -> bool:
        return name in self._entries

    def read(self, name: str) -> bytes:
        try:
            return self._entries[name].data
        except KeyError as exc:
            raise KeyError(f"no such part: {name}") from exc

    read_bytes = read

    def entry(self, name: str) -> ZipEntry:
        return self._entries[name]

    def size(self, name: str) -> int:
        return self._entries[name].size

    def iter_entries(self) -> Iterable[ZipEntry]:
        for name in self._order:
            yield self._entries[name]

    def parts(self) -> Dict[str, bytes]:
        return {name: self._entries[name].data for name in self._order}


def _check_segment(segment: str, limits: ArchiveLimits) -> None:
    if len(segment) > 255:
        raise ArchiveError("zip.name_too_long", "path segment exceeds 255 characters")
    if segment.endswith(".") or segment.endswith(" "):
        raise ArchiveError("zip.unsafe_path", f"segment ends with dot or space: {segment!r}")
    for ch in segment:
        if ord(ch) < 0x20 or ord(ch) == 0x7F:
            raise ArchiveError("zip.unsafe_path", "control character in part name")
        if ch in _WINDOWS_FORBIDDEN:
            raise ArchiveError("zip.unsafe_path", f"forbidden character {ch!r} in part name")
    stem = segment.split(".", 1)[0].rstrip(" ").upper()
    if stem in _RESERVED_DEVICES:
        raise ArchiveError("zip.unsafe_path", f"reserved device name {segment!r}")


def validate_part_name(name: str, limits: Optional[ArchiveLimits] = None,
                       *, allow_dir: bool = False) -> str:
    """Validate one ZIP/OPC part name; return it unchanged or raise ArchiveError."""
    lim = limits or DEFAULT_LIMITS.archive
    if not isinstance(name, str) or not name:
        raise ArchiveError("zip.unsafe_path", "empty part name")
    if len(name) > lim.max_name_length:
        raise ArchiveError("zip.name_too_long", f"part name longer than {lim.max_name_length}")
    for ch in name:
        code = ord(ch)
        if code < 0x20 or code == 0x7F:
            raise ArchiveError("zip.unsafe_path", "control character in part name")
        if ch == "\\":
            raise ArchiveError("zip.unsafe_path", "backslash in part name")
    if name.startswith("/"):
        raise ArchiveError("zip.unsafe_path", "absolute part name")
    if name.endswith("/"):
        if not allow_dir:
            raise ArchiveError("zip.unsafe_path", "directory entry used as a part name")
        core = name[:-1]
    else:
        core = name
    if not core:
        raise ArchiveError("zip.unsafe_path", "empty part name")
    segments = core.split("/")
    if len(segments) > lim.max_path_depth:
        raise ArchiveError("zip.path_too_deep", "part name has too many segments")
    decoded = name
    if "%" in name:
        try:
            decoded = urllib.parse.unquote(name, encoding="utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise ArchiveError("zip.unsafe_path", "invalid percent encoding") from exc
        if decoded != name:
            if decoded.count("/") != name.count("/") or "\\" in decoded:
                raise ArchiveError("zip.unsafe_path", "encoded path separator in part name")
    core_decoded = decoded[:-1] if decoded.endswith("/") else decoded
    decoded_segments = core_decoded.split("/")
    if len(decoded_segments) != len(segments):
        raise ArchiveError("zip.unsafe_path", "encoded path separator in part name")
    for raw_seg, seg in zip(segments, decoded_segments):
        if seg in ("", ".", ".."):
            raise ArchiveError("zip.unsafe_path", f"unsafe path segment {seg!r}")
        if re.match(r"^[A-Za-z]:", seg) or _SCHEME_RE.match(seg):
            raise ArchiveError("zip.unsafe_path", "drive or scheme prefix in part name")
        _check_segment(seg, lim)
        if raw_seg != seg:
            _check_segment(raw_seg, lim)
    return name


def _read_source(source: Any, lim: ArchiveLimits) -> bytes:
    if isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
        if len(raw) > lim.max_archive_bytes:
            raise ArchiveError("zip.package_too_large",
                               f"archive exceeds {lim.max_archive_bytes} bytes")
        return raw
    if isinstance(source, (str, os.PathLike)):
        path = Path(source)
        try:
            with path.open("rb") as fh:
                raw = fh.read(lim.max_archive_bytes + 1)
        except OSError as exc:
            raise ArchiveError("zip.unreadable", str(exc)) from exc
        if len(raw) > lim.max_archive_bytes:
            raise ArchiveError("zip.package_too_large",
                               f"archive exceeds {lim.max_archive_bytes} bytes")
        return raw
    if hasattr(source, "read"):
        try:
            raw = source.read(lim.max_archive_bytes + 1)
        except Exception as exc:  # noqa: BLE001
            raise ArchiveError("zip.unreadable", str(exc)) from exc
        if not isinstance(raw, (bytes, bytearray)):
            raise ArchiveError("zip.invalid_input", "file object must be opened in binary mode")
        raw = bytes(raw)
        if len(raw) > lim.max_archive_bytes:
            raise ArchiveError("zip.package_too_large",
                               f"archive exceeds {lim.max_archive_bytes} bytes")
        return raw
    raise ArchiveError("zip.invalid_input", "expected bytes, a path or a binary file object")


def bounded_package_from_parts(parts: Dict[str, bytes],
                               limits: Optional[ArchiveLimits] = None) -> BoundedPackage:
    """Wrap an in-memory part map with the same validation as ``open_package``."""
    lim = limits or DEFAULT_LIMITS.archive
    entries: Dict[str, ZipEntry] = {}
    order: List[str] = []
    seen: Dict[str, str] = {}
    stats = ArchiveStats()
    total = 0
    for name, data in parts.items():
        validate_part_name(name, lim)
        key = name.casefold()
        if key in seen:
            raise ArchiveError("zip.duplicate_entry", f"duplicate entry {name!r}")
        seen[key] = name
        raw = bytes(data)
        if len(raw) > lim.max_entry_bytes:
            raise ArchiveError("zip.entry_too_large", f"entry {name!r} exceeds per-entry limit")
        total += len(raw)
        if total > lim.max_total_bytes:
            raise ArchiveError("zip.package_too_large", "contents exceed limit")
        stats.files += 1
        stats.uncompressed_bytes += len(raw)
        entries[name] = ZipEntry(name=name, size=len(raw), compressed_size=len(raw),
                                 compress_type=zipfile.ZIP_STORED, crc=zlib.crc32(raw) & 0xFFFFFFFF,
                                 is_dir=False, data=raw)
        order.append(name)
    stats.entries = stats.files
    stats.archive_bytes = total
    return BoundedPackage(entries, order, lim, stats)


def open_package(source: Any, limits: Optional[ArchiveLimits] = None) -> BoundedPackage:
    """Open a ZIP/OOXML package under bounded, defensive rules."""
    lim = limits or DEFAULT_LIMITS.archive
    raw = _read_source(source, lim)
    entries: Dict[str, ZipEntry] = {}
    order: List[str] = []
    seen: Dict[str, str] = {}
    stats = ArchiveStats(archive_bytes=len(raw))
    total = 0
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception as exc:  # noqa: BLE001 - hostile archives raise several types
        raise ArchiveError("zip.invalid", str(exc)) from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > lim.max_entries:
            raise ArchiveError("zip.too_many_entries",
                               f"archive has more than {lim.max_entries} entries")
        stats.entries = len(infos)
        for info in infos:
            name = info.filename
            is_dir = info.is_dir() or name.endswith("/")
            validate_part_name(name, lim, allow_dir=is_dir)
            key = name.casefold()
            if key in seen:
                raise ArchiveError("zip.duplicate_entry", f"duplicate entry {name!r}")
            seen[key] = name
            if info.flag_bits & 0x41 and not lim.allow_encrypted:
                raise ArchiveError("zip.encrypted", f"encrypted entry {name!r}")
            if info.flag_bits & 0x40:
                raise ArchiveError("zip.encrypted", f"strong encryption in {name!r}")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                if not lim.allow_unsupported_compression:
                    raise ArchiveError("zip.unsupported_compression",
                                       f"compression method {info.compress_type} for {name!r}")
            if info.file_size < 0 or info.compress_size < 0:
                raise ArchiveError("zip.invalid", f"negative size in header for {name!r}")
            mode = info.external_attr >> 16
            if mode and stat.S_ISLNK(mode):
                raise ArchiveError("zip.symlink_entry", f"symlink entry {name!r}")
            if is_dir:
                if info.file_size:
                    raise ArchiveError("zip.invalid", f"directory entry with data: {name!r}")
                stats.dirs += 1
                continue
            if info.file_size > lim.max_entry_bytes:
                raise ArchiveError("zip.entry_too_large",
                                   f"entry {name!r} declares {info.file_size} bytes")
            if total + info.file_size > lim.max_total_bytes:
                raise ArchiveError("zip.package_too_large", "declared contents exceed limit")
            if info.file_size >= lim.ratio_check_min_bytes:
                if info.compress_size <= 0:
                    raise ArchiveError("zip.compression_ratio",
                                       f"entry {name!r} has no compressed bytes")
                ratio = info.file_size / info.compress_size
                if ratio > lim.max_compression_ratio:
                    raise ArchiveError("zip.compression_ratio",
                                       f"entry {name!r} ratio {ratio:.1f} exceeds limit")
            allowed = min(lim.max_entry_bytes, lim.max_total_bytes - total)
            chunks: List[bytes] = []
            got = 0
            try:
                with zf.open(info, "r") as fh:
                    while True:
                        want = min(_CHUNK, allowed - got + 1)
                        chunk = fh.read(want)
                        if not chunk:
                            break
                        got += len(chunk)
                        if got > allowed:
                            if got > lim.max_entry_bytes:
                                raise ArchiveError("zip.entry_too_large",
                                                   f"entry {name!r} exceeds per-entry limit")
                            raise ArchiveError("zip.package_too_large",
                                               "uncompressed contents exceed limit")
                        chunks.append(chunk)
            except ArchiveError:
                raise
            except Exception as exc:  # noqa: BLE001 - zlib/zipfile/struct/encryption errors
                msg = str(exc)
                if "encrypt" in msg.lower():
                    code = "zip.encrypted"
                elif "CRC" in msg:
                    code = "zip.crc"
                else:
                    code = "zip.invalid"
                raise ArchiveError(code, f"{name!r}: {msg}") from exc
            data = b"".join(chunks)
            if len(data) != info.file_size:
                raise ArchiveError("zip.size_mismatch",
                                   f"entry {name!r} declared {info.file_size} bytes, read {len(data)}")
            total += len(data)
            stats.files += 1
            stats.compressed_bytes += info.compress_size
            stats.uncompressed_bytes += len(data)
            if info.compress_size:
                stats.max_ratio = max(stats.max_ratio, len(data) / info.compress_size)
            entry = ZipEntry(name=name, size=len(data), compressed_size=info.compress_size,
                             compress_type=info.compress_type, crc=info.CRC,
                             is_dir=False, data=data)
            entries[name] = entry
            order.append(name)
    return BoundedPackage(entries, order, lim, stats)


# ---------------------------------------------------------------------------
# Relationship targets
# ---------------------------------------------------------------------------

def rels_part_name(part: str) -> str:
    if not part:
        return "_rels/.rels"
    d, b = posixpath.split(part)
    return posixpath.join(d, "_rels", b + ".rels") if d else posixpath.join("_rels", b + ".rels")


def source_from_rels(rels_name: str) -> Optional[str]:
    if rels_name == "_rels/.rels":
        return ""
    d, b = posixpath.split(rels_name)
    if posixpath.basename(d) != "_rels" or not b.endswith(".rels"):
        return None
    parent = posixpath.dirname(d)
    base = b[: -len(".rels")]
    return posixpath.join(parent, base) if parent else base


def resolve_target(source_part: str, target: str, *,
                   limits: Optional[ArchiveLimits] = None,
                   allow_external: bool = False) -> Optional[str]:
    """Resolve one relationship target; return the part name or None for external."""
    lim = limits or DEFAULT_LIMITS.archive
    if not isinstance(target, str) or not target:
        raise ArchiveError("rel.empty_target", "relationship target is empty")
    if target != target.strip() or len(target) > 4096:
        raise ArchiveError("rel.invalid_target", "relationship target has whitespace or is too long")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in target):
        raise ArchiveError("rel.unsafe_target", "control character in relationship target")
    if "\\" in target:
        raise ArchiveError("rel.unsafe_target", "backslash in relationship target")
    if target.startswith("//"):
        raise ArchiveError("rel.unsafe_target", "network path in relationship target")
    scheme = _SCHEME_RE.match(target)
    if scheme:
        name = scheme.group(0)[:-1].lower()
        if allow_external and name in ("http", "https", "mailto"):
            return None
        raise ArchiveError("rel.unsafe_scheme", f"URI scheme {name!r} in relationship target")
    if "#" in target or "?" in target:
        raise ArchiveError("rel.invalid_target", "query or fragment in relationship target")
    try:
        decoded = urllib.parse.unquote(target, encoding="utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ArchiveError("rel.unsafe_target", "invalid percent encoding") from exc
    if decoded != target:
        if decoded.count("/") != target.count("/") or "\\" in decoded:
            raise ArchiveError("rel.unsafe_target", "encoded path separator in relationship target")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded):
        raise ArchiveError("rel.unsafe_target", "control character in relationship target")
    if decoded.startswith("/"):
        resolved = decoded[1:]
        if resolved.startswith("/") or not resolved:
            raise ArchiveError("rel.invalid_target", "invalid absolute part reference")
    else:
        base = posixpath.dirname(source_part) if source_part else ""
        joined = posixpath.join(base, decoded) if base else decoded
        resolved = posixpath.normpath(joined)
        if resolved in (".", "..") or resolved.startswith("../") or resolved.startswith("/"):
            raise ArchiveError("rel.path_traversal",
                               f"target {target!r} escapes the package root")
    validate_part_name(resolved, lim)
    return resolved


# ---------------------------------------------------------------------------
# Safe extraction
# ---------------------------------------------------------------------------

def safe_extract(package: BoundedPackage, part_name: str, dest_dir: Any, *,
                 overwrite: bool = False) -> Path:
    """Write one package part below ``dest_dir`` without escaping it."""
    if not isinstance(package, BoundedPackage):
        raise ExtractionError("extract.invalid_package", "expected a BoundedPackage")
    validate_part_name(part_name, package.limits)
    if not package.has(part_name):
        raise ExtractionError("extract.missing_part", f"no such part: {part_name}")
    root = Path(dest_dir)
    if root.exists() and root.is_symlink():
        raise ExtractionError("extract.symlink", "destination directory is a symlink")
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExtractionError("extract.io", str(exc)) from exc
    if root.is_symlink():
        raise ExtractionError("extract.symlink", "destination directory is a symlink")
    root_resolved = root.resolve()
    segments = part_name.split("/")
    current = root
    for seg in segments[:-1]:
        nxt = current / seg
        try:
            if nxt.is_symlink():
                raise ExtractionError("extract.symlink", f"symlink in path: {nxt}")
            nxt.mkdir(exist_ok=True)
        except ExtractionError:
            raise
        except OSError as exc:
            raise ExtractionError("extract.io", str(exc)) from exc
        if not nxt.is_dir() or nxt.is_symlink():
            raise ExtractionError("extract.unsafe_target", f"not a directory: {nxt}")
        current = nxt
    target = current / segments[-1]
    if target.is_symlink():
        raise ExtractionError("extract.symlink", f"refusing to replace symlink: {target}")
    if target.exists() and target.is_dir():
        raise ExtractionError("extract.unsafe_target", f"target is a directory: {target}")
    if target.exists() and not overwrite:
        raise ExtractionError("extract.exists", f"target already exists: {target}")
    try:
        resolved_target = target.resolve()
    except OSError as exc:
        raise ExtractionError("extract.io", str(exc)) from exc
    if root_resolved not in resolved_target.parents:
        raise ExtractionError("extract.path_escape", "target escapes the destination directory")
    try:
        if root_resolved not in current.resolve().parents:
            raise ExtractionError("extract.path_escape", "target directory escaped the destination")
    except OSError as exc:
        raise ExtractionError("extract.io", str(exc)) from exc
    data = package.read(part_name)
    tmp_name = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".eqguard-", dir=str(current))
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, target)
        tmp_name = None
    except OSError as exc:
        raise ExtractionError("extract.io", str(exc)) from exc
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return target


def extract_parts(package: BoundedPackage, dest_dir: Any, names: Optional[Iterable[str]] = None,
                  *, overwrite: bool = False) -> List[Path]:
    chosen = list(names) if names is not None else package.names()
    return [safe_extract(package, name, dest_dir, overwrite=overwrite) for name in chosen]
