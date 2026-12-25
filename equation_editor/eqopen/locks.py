"""Advisory per-user file locks used by the single-instance guard and replay guard.

Uses ``fcntl.flock`` on POSIX and ``msvcrt.locking`` on Windows, so the same
code path elects the primary instance on every supported system. Locks are
released by the operating system when the process exits, which keeps a crash
from blocking later starts.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Optional

if os.name == "nt":  # pragma: no cover - exercised on Windows only
    import msvcrt

    def _try_lock(fd: int) -> bool:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass

    def _prepare_fd(fd: int) -> None:
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)

else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass

    def _prepare_fd(fd: int) -> None:
        pass


class FileLock:
    """Non-reentrant exclusive lock on a file, with an optional wait timeout."""

    def __init__(self, path: "str | os.PathLike[str]", *, timeout: float = 0.0, poll: float = 0.025):
        self.path = Path(path)
        self.timeout = max(0.0, float(timeout))
        self.poll = max(0.005, float(poll))
        self._fd: Optional[int] = None
        self._locked = False

    @property
    def locked(self) -> bool:
        return self._locked

    def acquire(self) -> bool:
        if self._locked:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(str(self.path), flags, 0o600)
        try:
            if os.name == "nt":  # pragma: no cover - Windows only
                _prepare_fd(fd)
            deadline = time.monotonic() + self.timeout
            while True:
                if _try_lock(fd):
                    self._fd = fd
                    self._locked = True
                    return True
                if time.monotonic() >= deadline:
                    os.close(fd)
                    return False
                time.sleep(self.poll)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

    def release(self) -> None:
        if self._fd is not None:
            try:
                _unlock(self._fd)
            finally:
                try:
                    os.close(self._fd)
                except OSError:
                    pass
                self._fd = None
                self._locked = False

    def __enter__(self) -> "FileLock":
        if not self.acquire():
            raise TimeoutError(f"Could not lock {self.path}")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()

    def __del__(self):  # pragma: no cover - interpreter shutdown safety
        try:
            self.release()
        except Exception:
            pass
