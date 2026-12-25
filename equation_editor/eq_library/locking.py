"""Small Windows-safe helpers: an exclusive lock file and atomic writes."""
from __future__ import annotations

import os
import secrets
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


@contextmanager
def library_lock(
    path: Path,
    *,
    timeout: float = 10.0,
    poll: float = 0.02,
    stale_after: float = 30.0,
) -> Iterator[None]:
    """Hold an exclusive lock file for the duration of the block.

    ``os.open(..., O_CREAT | O_EXCL)`` is atomic on POSIX and on Windows, so
    the same lock works on every supported system without native locking
    modules.  A lock file older than *stale_after* seconds is treated as left
    behind by a crashed process and removed.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(fd, ("%d %.6f\n" % (os.getpid(), time.time())).encode("ascii"))
            finally:
                os.close(fd)
            break
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
            except FileNotFoundError:
                continue
            if age > stale_after:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError("Timed out waiting for the library lock: %s" % path)
            time.sleep(poll)
    try:
        yield
    finally:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write *data* to *path* through a temporary sibling and ``os.replace``."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".%s.%d.%s.tmp" % (path.name, os.getpid(), secrets.token_hex(4)))
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                # Some filesystems do not support fsync on every descriptor.
                pass
        # On Windows a reader holding the target open can briefly block the
        # replace; retry a few times before giving up.
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.01 * (attempt + 1))
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))
