"""Content-addressed cache for rendered equation previews (SVG/PNG/...).

Cache entries are keyed by the equation content hash, the image format and a
canonical parameter object (font size, colour, DPI).  Older entries can be
pruned by total size or age; reading an entry refreshes its modification time
so pruning behaves like least-recently-used eviction.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .canonical import content_digest, sha256_hex
from .locking import atomic_write_bytes

_FMT_RE = re.compile(r"^[a-z0-9]{1,8}$")

_CONTENT_TYPES = {
    "svg": "image/svg+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "pdf": "application/pdf",
}


def content_type_for(fmt: str) -> str:
    return _CONTENT_TYPES.get(fmt.lower(), "application/octet-stream")


class PreviewCache:
    def __init__(self, root: Path | str, *, max_bytes: Optional[int] = None):
        self.root = Path(root)
        self.dir = self.root / "cache" / "previews"
        self.max_bytes = max_bytes

    # -- keys and paths ---------------------------------------------------
    @staticmethod
    def _check_fmt(fmt: str) -> str:
        fmt = str(fmt or "").lower()
        if not _FMT_RE.match(fmt):
            raise ValueError("Unsupported preview format: %r" % (fmt,))
        return fmt

    def key_for(self, content_hash: str, fmt: str, params: Optional[Dict[str, Any]] = None) -> str:
        fmt = self._check_fmt(fmt)
        payload = {
            "content_hash": str(content_hash),
            "fmt": fmt,
            "params": params or {},
        }
        return sha256_hex(content_digest(payload).encode("ascii"))

    def path_for(
        self, content_hash: str, fmt: str, params: Optional[Dict[str, Any]] = None
    ) -> Path:
        fmt = self._check_fmt(fmt)
        key = self.key_for(content_hash, fmt, params)
        return self.dir / key[:2] / ("%s.%s" % (key, fmt))

    # -- entries ----------------------------------------------------------
    def put(
        self,
        content_hash: str,
        fmt: str,
        data: bytes,
        *,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        fmt = self._check_fmt(fmt)
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("Preview data must be bytes")
        raw = bytes(data)
        path = self.path_for(content_hash, fmt, params)
        # Reuse the existing file when the content is already identical so
        # repeated renders do not rewrite the cache.
        if not (path.exists() and path.read_bytes() == raw):
            atomic_write_bytes(path, raw)
        return {
            "key": path.name.rsplit(".", 1)[0],
            "format": fmt,
            "content_type": content_type_for(fmt),
            "bytes": len(raw),
            "sha256": sha256_hex(raw),
            "path": str(path),
        }

    def get(
        self, content_hash: str, fmt: str, params: Optional[Dict[str, Any]] = None
    ) -> Optional[bytes]:
        path = self.path_for(content_hash, fmt, params)
        try:
            data = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None
        try:
            os.utime(path, None)
        except OSError:
            pass
        return data

    def get_with_info(
        self, content_hash: str, fmt: str, params: Optional[Dict[str, Any]] = None
    ) -> Optional[Tuple[bytes, Dict[str, Any]]]:
        fmt = self._check_fmt(fmt)
        path = self.path_for(content_hash, fmt, params)
        try:
            data = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None
        try:
            os.utime(path, None)
        except OSError:
            pass
        return data, {
            "key": path.name.rsplit(".", 1)[0],
            "format": fmt,
            "content_type": content_type_for(fmt),
            "bytes": len(data),
            "sha256": sha256_hex(data),
        }

    def delete(
        self, content_hash: str, fmt: str, params: Optional[Dict[str, Any]] = None
    ) -> bool:
        path = self.path_for(content_hash, fmt, params)
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False

    # -- maintenance ------------------------------------------------------
    def _files(self):
        if not self.dir.exists():
            return []
        return sorted(p for p in self.dir.rglob("*") if p.is_file())

    def stats(self) -> Dict[str, Any]:
        files = self._files()
        return {
            "files": len(files),
            "bytes": sum(p.stat().st_size for p in files),
            "max_bytes": self.max_bytes,
        }

    def prune(
        self,
        *,
        max_bytes: Optional[int] = None,
        max_age: Optional[float] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Drop entries beyond *max_age* seconds or above *max_bytes*.

        Least-recently-read entries are removed first.  Returns counts of what
        was removed and the remaining cache size.
        """
        limit = self.max_bytes if max_bytes is None else int(max_bytes)
        clock = time.time() if now is None else float(now)
        files = self._files()
        entries = []
        total = 0
        for path in files:
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            entries.append((stat.st_mtime, path, stat.st_size))
            total += stat.st_size
        entries.sort(key=lambda item: (item[0], str(item[1])))
        removed_files = 0
        removed_bytes = 0

        kept = []
        for mtime, path, size in entries:
            if max_age is not None and (clock - mtime) > float(max_age):
                try:
                    path.unlink()
                    removed_files += 1
                    removed_bytes += size
                    total -= size
                except FileNotFoundError:
                    pass
            else:
                kept.append((mtime, path, size))

        if limit is not None:
            for mtime, path, size in kept:
                if total <= limit:
                    break
                try:
                    path.unlink()
                    removed_files += 1
                    removed_bytes += size
                    total -= size
                except FileNotFoundError:
                    pass
        return {
            "removed_files": removed_files,
            "removed_bytes": removed_bytes,
            "files": len(self._files()),
            "bytes": self.stats()["bytes"],
        }
