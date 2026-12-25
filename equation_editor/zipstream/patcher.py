"""Incremental, streaming patch writer for ZIP / OOXML packages.

Untouched entries are copied from the source archive as raw compressed bytes
in bounded chunks; only rewritten or new entries are compressed.  Saving
writes a temporary file next to the destination, verifies its central
directory and CRCs, and atomically replaces the destination.
"""
from __future__ import annotations

import io
import os
import shutil
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator, List, Optional, Union

from .archive import DEFAULT_CHUNK, ZipArchive
from .errors import (
    EntryNotFoundError,
    IntegrityError,
    SizeLimitError,
    ZipStreamError,
)
from .format import (
    DEFAULT_EXTERNAL_ATTR,
    EOCD,
    METHOD_DEFLATED,
    METHOD_STORED,
    SIG_EOCD,
    SIG_ZIP64_EOCD,
    SIG_ZIP64_LOCATOR,
    UNIX_VERSION,
    ZIP64_COUNT_LIMIT,
    ZIP64_EOCD,
    ZIP64_LIMIT,
    ZIP64_LOCATOR,
    ZIP_EPOCH,
    Entry,
    build_central_header,
    build_local_header,
    deflate_chunks,
    dos_datetime,
    encode_name,
    iter_data_chunks,
    validate_part_name,
)

PathLike = Union[str, os.PathLike]


@dataclass(frozen=True)
class PackageDiff:
    """Names that differ between the source archive and the current state."""

    added: tuple = ()
    modified: tuple = ()
    removed: tuple = ()
    comment_changed: bool = False

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.modified or self.removed or self.comment_changed)

    def as_dict(self) -> dict:
        return {
            "added": list(self.added),
            "modified": list(self.modified),
            "removed": list(self.removed),
            "comment_changed": self.comment_changed,
        }


@dataclass
class StagedPart:
    name: str
    compress_type: int
    file_size: int
    crc32: int
    data: Optional[bytes] = None
    spill_path: Optional[Path] = None

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        if self.data is not None:
            for pos in range(0, len(self.data), chunk_size):
                yield self.data[pos:pos + chunk_size]
            return
        assert self.spill_path is not None
        with open(self.spill_path, "rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    return
                yield chunk

    def read_all(self) -> bytes:
        if self.data is not None:
            return self.data
        assert self.spill_path is not None
        with open(self.spill_path, "rb") as fh:
            return fh.read()

    def cleanup(self) -> None:
        if self.spill_path is not None:
            try:
                self.spill_path.unlink()
            except OSError:
                pass
            self.spill_path = None
        self.data = None


class PackagePatcher:
    """Open a package, stage part changes and commit them incrementally."""

    def __init__(self, source: Optional[Union[PathLike, BinaryIO]] = None, *,
                 chunk_size: int = DEFAULT_CHUNK,
                 spill_threshold: int = 1 << 20,
                 temp_dir: Optional[PathLike] = None,
                 zip64_limit: int = ZIP64_LIMIT,
                 zip64_count_limit: int = ZIP64_COUNT_LIMIT,
                 compression_level: int = 6,
                 max_entry_size: Optional[int] = None):
        self._chunk_size = max(4096, int(chunk_size))
        self._spill_threshold = max(0, int(spill_threshold))
        self._temp_dir = Path(temp_dir) if temp_dir is not None else None
        self._zip64_limit = int(zip64_limit)
        self._zip64_count_limit = int(zip64_count_limit)
        if not 0 <= compression_level <= 9:
            raise ValueError("compression_level must be between 0 and 9")
        self._compression_level = int(compression_level)
        self._max_entry_size = max_entry_size

        self._source_path: Optional[Path] = None
        self._source_fileobj: Optional[BinaryIO] = None
        self._archive: Optional[ZipArchive] = None
        self._original_entries: List[Entry] = []
        self._original_by_name: dict = {}
        self._order: List[str] = []
        self._staged: dict = {}
        self._removed: set = set()
        self._comment = b""
        self._original_comment = b""
        self._spill_dir: Optional[Path] = None
        self._closed = False

        if source is not None:
            if isinstance(source, (str, os.PathLike)):
                self._source_path = Path(source)
            elif hasattr(source, "read") and hasattr(source, "seek"):
                self._source_fileobj = source
            else:
                raise TypeError("source must be a path or a seekable binary file")
            archive = self._open_archive()
            self._adopt_archive(archive)

    @classmethod
    def from_bytes(cls, data: bytes, **kwargs) -> "PackagePatcher":
        return cls(io.BytesIO(data), **kwargs)

    # -- archive plumbing --------------------------------------------------
    def _open_archive(self) -> ZipArchive:
        if self._source_path is not None:
            return ZipArchive(self._source_path, chunk_size=self._chunk_size,
                              max_entry_size=self._max_entry_size)
        if self._source_fileobj is not None:
            return ZipArchive(self._source_fileobj, chunk_size=self._chunk_size,
                              max_entry_size=self._max_entry_size)
        raise ZipStreamError("package has no source archive")

    def _ensure_archive(self) -> ZipArchive:
        if self._archive is None:
            self._archive = self._open_archive()
        return self._archive

    def _close_archive(self) -> None:
        if self._archive is not None:
            self._archive.close()
            self._archive = None

    def _adopt_archive(self, archive: ZipArchive) -> None:
        self._archive = archive
        self._original_entries = [e.clone() for e in archive.entries]
        self._original_by_name = {e.name: e for e in self._original_entries}
        self._order = [e.name for e in self._original_entries]
        self._comment = archive.comment
        self._original_comment = archive.comment

    # -- state helpers -----------------------------------------------------
    def _spill_directory(self) -> Path:
        if self._spill_dir is None:
            if self._temp_dir is not None:
                self._temp_dir.mkdir(parents=True, exist_ok=True)
            self._spill_dir = Path(tempfile.mkdtemp(
                prefix="zipstream-",
                dir=str(self._temp_dir) if self._temp_dir is not None else None,
            ))
        return self._spill_dir

    def _new_spill_path(self, suffix: str = ".bin") -> Path:
        directory = self._spill_directory()
        fd, name = tempfile.mkstemp(prefix="part-", suffix=suffix, dir=str(directory))
        os.close(fd)
        return Path(name)

    def _cleanup_spill_dir(self) -> None:
        if self._spill_dir is not None:
            shutil.rmtree(self._spill_dir, ignore_errors=True)
            self._spill_dir = None

    # -- queries -----------------------------------------------------------
    def names(self, include_dirs: bool = False) -> List[str]:
        return [n for n in self._order
                if n not in self._removed and (include_dirs or not n.endswith("/"))]

    def has(self, name: str) -> bool:
        if name in self._removed:
            return False
        return name in self._staged or name in self._original_by_name

    def stat(self, name: str) -> dict:
        if not self.has(name):
            raise EntryNotFoundError(name)
        if name in self._staged:
            part = self._staged[name]
            return {
                "name": name,
                "file_size": part.file_size,
                "compress_size": None,
                "compress_type": part.compress_type,
                "crc32": part.crc32,
                "date_time": ZIP_EPOCH,
                "modified": name in self._original_by_name,
                "added": name not in self._original_by_name,
            }
        entry = self._original_by_name[name]
        return {
            "name": name,
            "file_size": entry.file_size,
            "compress_size": entry.compress_size,
            "compress_type": entry.compress_type,
            "crc32": entry.crc32,
            "date_time": entry.date_time,
            "modified": False,
            "added": False,
        }

    def changes(self) -> PackageDiff:
        added = []
        modified = []
        for name in self._order:
            if name not in self._staged:
                continue
            if name in self._original_by_name:
                modified.append(name)
            else:
                added.append(name)
        removed = [
            name for name in self._order
            if name in self._removed and name in self._original_by_name
        ]
        comment_changed = self._comment != self._original_comment
        return PackageDiff(tuple(added), tuple(modified), tuple(removed), comment_changed)

    def changed_names(self) -> List[str]:
        diff = self.changes()
        return list(diff.added) + list(diff.modified) + list(diff.removed)

    # -- reading -----------------------------------------------------------
    def read_bytes(self, name: str, *, max_bytes: Optional[int] = None,
                   verify_crc: bool = True) -> bytes:
        if not self.has(name):
            raise EntryNotFoundError(name)
        if name in self._staged:
            part = self._staged[name]
            if max_bytes is not None and part.file_size > max_bytes:
                raise SizeLimitError(
                    f"{name}: size {part.file_size} exceeds limit {max_bytes}")
            return part.read_all()
        return self._ensure_archive().read_bytes(
            name, verify_crc=verify_crc, max_bytes=max_bytes)

    def iter_chunks(self, name: str, *, chunk_size: Optional[int] = None,
                    verify_crc: bool = True,
                    max_entry_size: Optional[int] = None) -> Iterator[bytes]:
        if not self.has(name):
            raise EntryNotFoundError(name)
        size = chunk_size or self._chunk_size
        if name in self._staged:
            part = self._staged[name]
            limits = [v for v in (max_entry_size,) if v is not None]
            if limits and part.file_size > min(limits):
                raise SizeLimitError(f"{name}: size exceeds limit")
            yield from part.iter_chunks(size)
            return
        yield from self._ensure_archive().iter_chunks(
            name, chunk_size=size, verify_crc=verify_crc,
            max_entry_size=max_entry_size)

    def read_file(self, name: str, dest: PathLike, *,
                  overwrite: bool = False) -> Path:
        if not self.has(name):
            raise EntryNotFoundError(name)
        target = Path(dest)
        if target.exists() and not overwrite:
            raise FileExistsError(str(target))
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as fh:
            for chunk in self.iter_chunks(name):
                fh.write(chunk)
        return target

    # -- writing -----------------------------------------------------------
    def write_bytes(self, name: str, data: Union[bytes, bytearray, memoryview],
                    *, compress_type: int = METHOD_DEFLATED) -> bool:
        validate_part_name(name)
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("data must be bytes-like")
        return self._stage(name, data, compress_type)

    def write_stream(self, name: str, chunks,
                     *, compress_type: int = METHOD_DEFLATED) -> bool:
        validate_part_name(name)
        return self._stage(name, chunks, compress_type)

    def write_file(self, name: str, source: Union[PathLike, BinaryIO],
                   *, compress_type: int = METHOD_DEFLATED) -> bool:
        validate_part_name(name)
        if isinstance(source, (str, os.PathLike)):
            with open(source, "rb") as fh:
                return self._stage(name, fh, compress_type)
        return self._stage(name, source, compress_type)

    def _stage(self, name: str, source, compress_type: int) -> bool:
        if compress_type not in (METHOD_STORED, METHOD_DEFLATED):
            raise ValueError(f"unsupported compression method: {compress_type}")
        crc = 0
        total = 0
        buffer = bytearray()
        spill_path: Optional[Path] = None
        spill_fh = None
        try:
            for chunk in iter_data_chunks(source, self._chunk_size):
                crc = zlib.crc32(chunk, crc)
                total += len(chunk)
                if spill_fh is None:
                    buffer.extend(chunk)
                    if len(buffer) > self._spill_threshold:
                        spill_path = self._new_spill_path(".raw")
                        spill_fh = open(spill_path, "wb")
                        spill_fh.write(buffer)
                        buffer.clear()
                else:
                    spill_fh.write(chunk)
            if spill_fh is not None:
                spill_fh.close()
                spill_fh = None
            crc &= 0xFFFFFFFF
            original = self._original_by_name.get(name)
            if (original is not None and not original.is_dir
                    and original.file_size == total and original.crc32 == crc):
                # Writing the original bytes back is a no-op; keep the source
                # record untouched so it is copied verbatim on commit.
                if spill_path is not None:
                    spill_path.unlink(missing_ok=True)
                old = self._staged.pop(name, None)
                if old is not None:
                    old.cleanup()
                self._removed.discard(name)
                return False
            if spill_path is None:
                data: Optional[bytes] = bytes(buffer)
                spill_path = None
            else:
                data = None
            old = self._staged.pop(name, None)
            if old is not None:
                old.cleanup()
            self._staged[name] = StagedPart(
                name=name,
                compress_type=compress_type,
                file_size=total,
                crc32=crc,
                data=data,
                spill_path=spill_path,
            )
            if name not in self._order:
                self._order.append(name)
            self._removed.discard(name)
            return True
        except Exception:
            if spill_fh is not None:
                try:
                    spill_fh.close()
                except Exception:  # noqa: BLE001
                    pass
            if spill_path is not None:
                try:
                    spill_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def delete(self, name: str) -> bool:
        if name in self._staged:
            part = self._staged.pop(name)
            part.cleanup()
            if name in self._original_by_name:
                self._removed.add(name)
            else:
                if name in self._order:
                    self._order.remove(name)
            return True
        if name in self._original_by_name and name not in self._removed:
            self._removed.add(name)
            return True
        return False

    remove = delete

    def set_comment(self, comment: Union[str, bytes, None]) -> None:
        if comment is None:
            self._comment = b""
        elif isinstance(comment, str):
            self._comment = comment.encode("utf-8")
        elif isinstance(comment, (bytes, bytearray)):
            self._comment = bytes(comment)
        else:
            raise TypeError("comment must be str, bytes or None")
        if len(self._comment) > 0xFFFF:
            raise ValueError("archive comment is too long")

    # -- commit ------------------------------------------------------------
    def _deflate_memory(self, data: bytes) -> bytes:
        compressor = zlib.compressobj(self._compression_level, zlib.DEFLATED, -15)
        out = bytearray()
        for chunk in iter_data_chunks(data, self._chunk_size):
            piece = compressor.compress(chunk)
            if piece:
                out += piece
        tail = compressor.flush()
        if tail:
            out += tail
        return bytes(out)

    def _deflate_to_file(self, src: Path, dst: Path) -> int:
        with open(src, "rb") as sf, open(dst, "wb") as df:
            def reader() -> Iterator[bytes]:
                while True:
                    chunk = sf.read(self._chunk_size)
                    if not chunk:
                        return
                    yield chunk
            for chunk in deflate_chunks(reader(), self._compression_level):
                df.write(chunk)
            return df.tell()

    def _copy_file_to(self, path: Path, out_fh: BinaryIO) -> None:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(self._chunk_size)
                if not chunk:
                    return
                out_fh.write(chunk)

    def _write_staged(self, out_fh: BinaryIO, part: StagedPart, offset: int) -> Entry:
        raw_name, utf8_flag = encode_name(part.name)
        flags = utf8_flag
        method = part.compress_type
        dose = dos_datetime(ZIP_EPOCH)
        crc = part.crc32 & 0xFFFFFFFF
        file_size = part.file_size
        temp_comp: Optional[Path] = None
        comp_bytes: Optional[bytes] = None
        try:
            if method == METHOD_STORED:
                comp_size = file_size
            elif part.data is not None:
                comp_bytes = self._deflate_memory(part.data)
                comp_size = len(comp_bytes)
            else:
                assert part.spill_path is not None
                temp_comp = self._new_spill_path(".deflate")
                comp_size = self._deflate_to_file(part.spill_path, temp_comp)
            zip64 = (file_size >= self._zip64_limit
                     or comp_size >= self._zip64_limit)
            version_made = (UNIX_VERSION << 8) | (45 if zip64 else 20)
            version_needed = 45 if zip64 else 20
            header = build_local_header(
                raw_name, flags, method, dose, crc, comp_size, file_size,
                zip64, version_needed)
            out_fh.write(header)
            data_offset = offset + len(header)
            if method == METHOD_STORED:
                for chunk in part.iter_chunks(self._chunk_size):
                    out_fh.write(chunk)
            elif comp_bytes is not None:
                out_fh.write(comp_bytes)
            else:
                assert temp_comp is not None
                self._copy_file_to(temp_comp, out_fh)
            return Entry(
                name=part.name,
                raw_name=raw_name,
                flags=flags,
                compress_type=method,
                date_time=ZIP_EPOCH,
                crc32=crc,
                compress_size=comp_size,
                file_size=file_size,
                local_header_offset=offset,
                internal_attr=0,
                external_attr=DEFAULT_EXTERNAL_ATTR,
                version_made_by=version_made,
                version_needed=version_needed,
                comment=b"",
                extra=b"",
                disk_start=0,
                data_offset=data_offset,
                local_record_length=len(header) + comp_size,
                has_data_descriptor=False,
                zip64_sizes=zip64,
            )
        finally:
            if temp_comp is not None:
                try:
                    temp_comp.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        if os.name == "nt":
            return
        try:
            fd = os.open(str(directory), os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)

    def _cleanup_staged(self) -> None:
        for part in self._staged.values():
            part.cleanup()

    def commit(self, output: Optional[PathLike] = None, *,
               verify: bool = True, comment: Optional[Union[str, bytes]] = None,
               fsync: bool = True) -> Path:
        if self._closed:
            raise ZipStreamError("package is closed")
        target = Path(output) if output is not None else self._source_path
        if target is None:
            raise ValueError("an output path is required for a new package")
        if comment is not None:
            self.set_comment(comment)
        same = False
        if self._source_path is not None:
            try:
                same = target.exists() and os.path.samefile(target, self._source_path)
            except OSError:
                same = target.resolve() == self._source_path.resolve()
        diff = self.changes()
        if same and diff.is_empty:
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        archive = self._ensure_archive() if self._original_entries else None
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
        tmp_path = Path(tmp_name)
        new_comment = self._comment
        if len(new_comment) > 0xFFFF:
            os.close(fd)
            tmp_path.unlink(missing_ok=True)
            raise ValueError("archive comment is too long")
        try:
            with os.fdopen(fd, "wb") as out_fh:
                offset = 0
                new_entries: List[Entry] = []
                for name in self._order:
                    if name in self._removed:
                        continue
                    if name in self._staged:
                        entry = self._write_staged(out_fh, self._staged[name], offset)
                    else:
                        original = self._original_by_name[name]
                        assert archive is not None
                        archive.copy_range(
                            out_fh, original.local_header_offset,
                            original.local_record_length, self._chunk_size)
                        entry = original.with_offset(offset)
                        entry.local_record_length = original.local_record_length
                        entry.data_offset = (offset
                                             + (original.data_offset
                                                - original.local_header_offset))
                    new_entries.append(entry)
                    offset += entry.local_record_length
                cd_offset = offset
                cd_size = 0
                for entry in new_entries:
                    record = build_central_header(
                        entry, entry.local_header_offset, self._zip64_limit)
                    out_fh.write(record)
                    cd_size += len(record)
                count = len(new_entries)
                needs_zip64 = (
                    count >= self._zip64_count_limit
                    or cd_size >= self._zip64_limit
                    or cd_offset >= self._zip64_limit
                )
                if needs_zip64:
                    z64_offset = out_fh.tell()
                    out_fh.write(ZIP64_EOCD.pack(
                        SIG_ZIP64_EOCD, 44, (UNIX_VERSION << 8) | 45, 45,
                        0, 0, count, count, cd_size, cd_offset))
                    out_fh.write(ZIP64_LOCATOR.pack(
                        SIG_ZIP64_LOCATOR, 0, z64_offset, 1))
                    out_fh.write(EOCD.pack(
                        SIG_EOCD, 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF,
                        len(new_comment)))
                else:
                    out_fh.write(EOCD.pack(
                        SIG_EOCD, 0, 0, count, count, cd_size, cd_offset,
                        len(new_comment)))
                if new_comment:
                    out_fh.write(new_comment)
                out_fh.flush()
                if fsync:
                    os.fsync(out_fh.fileno())
            self._close_archive()
            if verify:
                with ZipArchive(tmp_path, chunk_size=self._chunk_size,
                                max_entry_size=self._max_entry_size) as check:
                    report = check.verify(check_crc=True)
                if not report["ok"]:
                    raise IntegrityError(
                        "written package failed verification: "
                        + "; ".join(report["errors"][:5]))
            os.replace(tmp_path, target)
            tmp_path = None  # type: ignore[assignment]
            if fsync:
                self._fsync_directory(target.parent)
            self._source_path = target
            self._source_fileobj = None
            new_archive = self._open_archive()
            self._cleanup_staged()
            self._staged.clear()
            self._removed.clear()
            self._cleanup_spill_dir()
            self._adopt_archive(new_archive)
            return target
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    save = commit

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cleanup_staged()
        self._staged.clear()
        self._cleanup_spill_dir()
        self._close_archive()

    def __enter__(self) -> "PackagePatcher":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None and self._source_path is not None and not self.changes().is_empty:
                self.commit()
        finally:
            self.close()

    def __del__(self):  # pragma: no cover - best effort cleanup
        try:
            self.close()
        except Exception:  # noqa: BLE001
            pass
