"""Single-instance IPC for the Formularly open dispatcher.

The first Formularly process acquires a per-user lock file and listens for
open requests; later launches (a double-click, a ``formularly://`` URL, a
document file) send a small JSON request over that endpoint and exit, so the
running window is focused and reused instead of a second copy starting.

Transport is chosen per system:

* Windows — a named pipe ``\\\\.\\pipe\\formularly-open-<id>``
  (``multiprocessing.connection`` with ``AF_PIPE``);
* Linux — an abstract-namespace Unix socket (no filesystem entry to go stale);
* macOS and other Unix — a Unix domain socket in the per-user runtime folder.

Every connection is authenticated with a random per-instance key stored in a
private ``instance.json`` file; the key is the ``authkey`` of the
``multiprocessing`` handshake. Requests are JSON objects with an ``action``
field; responses always contain ``ok``.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from multiprocessing.connection import AuthenticationError, Client, Listener

from .locks import FileLock
from .settings import atomic_write_text, config_dir, runtime_dir

SERVICE_NAME = "formularly-open"
PROTOCOL_VERSION = 1
DEFAULT_TIMEOUT = 3.0
MAX_REQUEST_BYTES = 1_048_576


class InstanceError(RuntimeError):
    """Base error for the single-instance transport."""


class AlreadyRunning(InstanceError):
    """Raised by :class:`InstanceServer` when another instance owns the lock."""


class InstanceTimeout(InstanceError):
    """The running instance accepted the request but did not answer in time."""


def _identity() -> str:
    seed = "|".join([
        os.name,
        str(config_dir()),
        os.environ.get("USER") or os.environ.get("USERNAME") or "",
        str(os.getuid()) if hasattr(os, "getuid") else "0",
    ])
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


def identity() -> str:
    """Stable per-user, per-config-directory identifier for IPC files."""
    return _identity()


def _family() -> str:
    return "AF_PIPE" if os.name == "nt" else "AF_UNIX"


def endpoint_address(identity: Optional[str] = None) -> str:
    ident = identity or _identity()
    if os.name == "nt":
        return rf"\\.\pipe\{SERVICE_NAME}-{ident}"
    if sys.platform.startswith("linux"):
        # Abstract socket: not a filesystem path, so no stale socket files and
        # no 108-byte path limit.
        return f"@{SERVICE_NAME}-{ident}"
    path = runtime_dir() / f"{SERVICE_NAME}-{ident}.sock"
    if len(str(path).encode("utf-8")) > 100:
        # Unix domain socket paths are limited to ~104 bytes on macOS; fall back
        # to a short per-user directory when the configuration path is deep.
        short = Path(tempfile.gettempdir()) / f"formularly-{os.getuid() if hasattr(os, 'getuid') else 'user'}"
        short.mkdir(parents=True, exist_ok=True)
        path = short / f"open-{ident}.sock"
    return str(path)


def connect_address(address: str) -> "str | bytes":
    if os.name != "nt" and address.startswith("@"):
        return b"\0" + address[1:].encode("ascii")
    return address


def instance_path(identity: Optional[str] = None) -> Path:
    return runtime_dir() / f"instance-{identity or _identity()}.json"


def lock_path(identity: Optional[str] = None) -> Path:
    return runtime_dir() / f"instance-{identity or _identity()}.lock"


def pending_path(identity: Optional[str] = None) -> Path:
    return runtime_dir() / f"pending-{identity or _identity()}.json"


@dataclass(frozen=True)
class InstanceRecord:
    pid: int
    address: str
    family: str
    secret: bytes
    started: float
    protocol: int = PROTOCOL_VERSION

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": 1, "service": SERVICE_NAME, "protocol": self.protocol,
            "pid": self.pid, "address": self.address, "family": self.family,
            "secret": base64.urlsafe_b64encode(self.secret).decode("ascii"),
            "started": self.started,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "InstanceRecord":
        if not isinstance(data, Mapping):
            raise InstanceError("Instance record is not an object")
        if data.get("service") != SERVICE_NAME:
            raise InstanceError("Instance record belongs to another service")
        try:
            pid = int(data["pid"])
            address = str(data["address"])
            family = str(data["family"])
            secret = base64.urlsafe_b64decode(str(data["secret"]).encode("ascii"))
            started = float(data.get("started", 0.0))
            protocol = int(data.get("protocol", PROTOCOL_VERSION))
        except (KeyError, TypeError, ValueError) as exc:
            raise InstanceError(f"Malformed instance record: {exc}") from exc
        if len(secret) != 32:
            raise InstanceError("Instance record has an invalid secret")
        if family not in ("AF_PIPE", "AF_UNIX"):
            raise InstanceError("Instance record has an unsupported transport")
        return cls(pid=pid, address=address, family=family, secret=secret, started=started, protocol=protocol)


def read_instance(path: Optional[Path] = None) -> Optional[InstanceRecord]:
    target = Path(path) if path is not None else instance_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise InstanceError(f"Could not read instance record: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise InstanceError(f"Instance record is not valid JSON: {exc}") from exc
    return InstanceRecord.from_dict(data)


def _remove_quietly(path: "str | Path | None") -> None:
    if not path:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass


def _socket_file_for(record_or_address: "InstanceRecord | str", family: str) -> Optional[Path]:
    address = record_or_address.address if isinstance(record_or_address, InstanceRecord) else record_or_address
    if family != "AF_UNIX" or address.startswith("@"):
        return None
    return Path(address)


def cleanup_stale(record: Optional[InstanceRecord] = None, *, instance_file: Optional[Path] = None,
                  lock_file: Optional[Path] = None) -> bool:
    """Remove instance files left by a dead process.

    Returns True when stale files were removed. The per-user lock decides:
    if another process still holds it, the record is alive and is left alone.
    """
    target = Path(instance_file) if instance_file is not None else instance_path()
    lock = Path(lock_file) if lock_file is not None else lock_path()
    guard = FileLock(lock, timeout=0.0)
    if not guard.acquire():
        return False
    try:
        rec = record
        if rec is None:
            try:
                rec = read_instance(target)
            except InstanceError:
                rec = None
        if rec is not None:
            sock = _socket_file_for(rec, rec.family)
            _remove_quietly(sock)
        _remove_quietly(target)
        return True
    finally:
        guard.release()


def encode_request(payload: Mapping[str, Any]) -> bytes:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_REQUEST_BYTES:
        raise InstanceError("Request is too large")
    return data


def send_to_instance(payload: Mapping[str, Any], *, timeout: float = DEFAULT_TIMEOUT,
                     instance_file: Optional[Path] = None,
                     lock_file: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Send one request to the running instance.

    Returns the response object, or ``None`` when no instance is reachable.
    Raises :class:`InstanceTimeout` when connected but no response arrived.
    """
    if not isinstance(payload, Mapping):
        raise InstanceError("Request must be a JSON object")
    encode_request(payload)  # size check before touching the socket
    target = Path(instance_file) if instance_file is not None else instance_path()
    try:
        record = read_instance(target)
    except InstanceError:
        cleanup_stale(None, instance_file=target, lock_file=lock_file)
        return None
    if record is None:
        return None
    try:
        conn = Client(connect_address(record.address), family=record.family, authkey=record.secret)
    except AuthenticationError:
        cleanup_stale(record, instance_file=target, lock_file=lock_file)
        return None
    except (FileNotFoundError, ConnectionRefusedError, ConnectionError, OSError, EOFError):
        cleanup_stale(record, instance_file=target, lock_file=lock_file)
        return None
    try:
        conn.send(dict(payload))
        if not conn.poll(timeout):
            raise InstanceTimeout("The running Formularly instance did not answer in time")
        response = conn.recv()
    except InstanceTimeout:
        raise
    except (AuthenticationError, EOFError, BrokenPipeError, ConnectionResetError, OSError):
        return None
    finally:
        try:
            conn.close()
        except OSError:
            pass
    if not isinstance(response, dict):
        raise InstanceError("Instance returned a non-object response")
    return response


class InstanceServer:
    """Owns the single-instance lock and serves requests until :meth:`stop`.

    ``handler`` is called with a request dict and must return a response dict.
    The server adds ``ping`` and ``state`` handling only if the handler does
    not provide it.
    """

    def __init__(self, handler: Callable[[Dict[str, Any]], Dict[str, Any]], *,
                 address: Optional[str] = None, instance_file: Optional[Path] = None,
                 lock_file: Optional[Path] = None, family: Optional[str] = None,
                 identity: Optional[str] = None):
        if not callable(handler):
            raise InstanceError("InstanceServer needs a handler callable")
        self.handler = handler
        self.identity = identity or _identity()
        self.address = address or endpoint_address(self.identity)
        self.family = family or _family()
        self.instance_file = Path(instance_file) if instance_file is not None else instance_path(self.identity)
        self.lock_file = Path(lock_file) if lock_file is not None else lock_path(self.identity)
        self.secret = secrets.token_bytes(32)
        self.started_at = 0.0
        self.requests_handled = 0
        self._listener: Optional[Listener] = None
        self._lock: Optional[FileLock] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._state_lock = threading.RLock()

    @property
    def running(self) -> bool:
        return self._running

    @property
    def record(self) -> InstanceRecord:
        return InstanceRecord(pid=os.getpid(), address=self.address, family=self.family,
                              secret=self.secret, started=self.started_at)

    def start(self) -> "InstanceServer":
        if self._running:
            return self
        runtime_dir(create=True)
        lock = FileLock(self.lock_file, timeout=0.0)
        if not lock.acquire():
            raise AlreadyRunning("Another Formularly instance holds the single-instance lock")
        self._lock = lock
        try:
            sock_file = _socket_file_for(self.address, self.family)
            if sock_file is not None:
                _remove_quietly(sock_file)
            self._listener = Listener(connect_address(self.address), family=self.family, authkey=self.secret)
            # Give the accept loop a short poll so stop() returns promptly.
            inner = getattr(self._listener, "_listener", None)
            sock = getattr(inner, "_socket", None)
            if sock is not None:
                try:
                    sock.settimeout(0.25)
                except OSError:
                    pass
            self.started_at = time.time()
            atomic_write_text(self.instance_file,
                              json.dumps(self.record.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
            self._running = True
            self._thread = threading.Thread(target=self._accept_loop, name="formularly-open-ipc", daemon=True)
            self._thread.start()
            return self
        except BaseException:
            self._release()
            raise

    def _accept_loop(self) -> None:
        while self._running:
            try:
                conn = self._listener.accept()
            except AuthenticationError:
                continue
            except (TimeoutError, socket.timeout, BlockingIOError):
                continue
            except (OSError, EOFError, ValueError):
                break
            thread = threading.Thread(target=self._serve_connection, args=(conn,), daemon=True)
            thread.start()

    def _serve_connection(self, conn) -> None:
        try:
            request = conn.recv()
        except (EOFError, OSError, ValueError):
            try:
                conn.close()
            except OSError:
                pass
            return
        response = self._dispatch(request)
        try:
            conn.send(response)
        except (OSError, EOFError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _dispatch(self, request: Any) -> Dict[str, Any]:
        if not isinstance(request, dict):
            return {"ok": False, "code": "bad_request", "error": "Request must be a JSON object"}
        action = request.get("action")
        if not isinstance(action, str) or not action:
            return {"ok": False, "code": "bad_request", "error": "Request is missing an action"}
        with self._state_lock:
            self.requests_handled += 1
        try:
            response = self.handler(dict(request))
        except Exception as exc:  # handler errors become a normal error response
            return {"ok": False, "code": getattr(exc, "code", "handler_error"),
                    "error": str(exc) or type(exc).__name__}
        if not isinstance(response, dict):
            return {"ok": False, "code": "handler_error", "error": "Handler returned a non-object response"}
        response.setdefault("ok", True)
        response.setdefault("pid", os.getpid())
        return response

    def _release(self) -> None:
        self._running = False
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.close()
            except Exception:
                pass
        if self.started_at:
            try:
                current = read_instance(self.instance_file)
                if current is not None and current.pid == os.getpid() and current.started == self.started_at:
                    _remove_quietly(self.instance_file)
            except InstanceError:
                pass
        sock_file = _socket_file_for(self.address, self.family)
        if sock_file is not None:
            _remove_quietly(sock_file)
        if self._lock is not None:
            self._lock.release()
            self._lock = None
        self._running = False

    def stop(self) -> None:
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            if self.family == "AF_UNIX":
                # A raw connection (no auth handshake) nudges a blocked
                # accept() without depending on another thread answering it.
                try:
                    raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    raw.settimeout(0.2)
                    raw.connect(connect_address(self.address))
                    raw.close()
                except OSError:
                    pass
                self._running = False
                thread.join(timeout=1.5)
            else:
                # Named pipes have no accept timeout; connect once while the
                # loop is still running so a blocked accept returns.
                def wake() -> None:
                    try:
                        conn = Client(connect_address(self.address), family=self.family, authkey=self.secret)
                        conn.close()
                    except Exception:
                        pass

                waker = threading.Thread(target=wake, daemon=True)
                waker.start()
                waker.join(timeout=1.0)
                self._running = False
                thread.join(timeout=1.5)
        self._running = False
        self._release()

    def __enter__(self) -> "InstanceServer":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()


class PendingStore:
    """Small file-backed queue for opens that arrived while the app was closed."""

    def __init__(self, path: Optional[Path] = None, *, clock=time.time):
        self.path = Path(path) if path is not None else pending_path()
        self.lock_path = Path(str(self.path) + ".lock")
        self._clock = clock

    def _read(self) -> List[Dict[str, Any]]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise InstanceError(f"Could not read pending opens: {exc}") from exc
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise InstanceError(f"Pending opens file is not valid JSON: {exc}") from exc
        if not isinstance(data, list):
            raise InstanceError("Pending opens file must contain a JSON array")
        return [item for item in data if isinstance(item, dict)]

    def _write(self, entries: List[Dict[str, Any]]) -> None:
        atomic_write_text(self.path, json.dumps(entries, ensure_ascii=False, indent=2, sort_keys=True) + "\n")

    def _prune(self, entries: List[Dict[str, Any]], now: Optional[float] = None) -> List[Dict[str, Any]]:
        current = self._clock() if now is None else now
        kept = []
        for entry in entries:
            expires = entry.get("expiresAt")
            if isinstance(expires, (int, float)) and expires < current - 60:
                continue
            kept.append(entry)
        return kept

    def list(self) -> List[Dict[str, Any]]:
        return self._prune(self._read())

    def append(self, entry: Mapping[str, Any]) -> Dict[str, Any]:
        if not isinstance(entry, Mapping):
            raise InstanceError("Pending entry must be an object")
        record = dict(entry)
        record.setdefault("createdAt", time.time())
        with FileLock(self.lock_path, timeout=2.0):
            entries = self._prune(self._read())
            entries.append(record)
            self._write(entries)
        return record

    def take(self) -> List[Dict[str, Any]]:
        with FileLock(self.lock_path, timeout=2.0):
            entries = self._prune(self._read())
            self._write([])
        return entries

    def pop_token(self, token: str) -> Optional[Dict[str, Any]]:
        """Remove and return the entry matching ``token``, if present."""
        with FileLock(self.lock_path, timeout=2.0):
            entries = self._prune(self._read())
            found: Optional[Dict[str, Any]] = None
            kept: List[Dict[str, Any]] = []
            for entry in entries:
                if found is None and entry.get("token") == token:
                    found = entry
                else:
                    kept.append(entry)
            if found is not None:
                self._write(kept)
        return found

    def remove_token(self, token: str) -> bool:
        return self.pop_token(token) is not None

    def clear(self) -> int:
        with FileLock(self.lock_path, timeout=2.0):
            entries = self._read()
            self._write([])
        return len(entries)
