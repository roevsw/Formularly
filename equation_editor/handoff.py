"""Authenticated local handoff between the OS protocol handler and a running Formularly server.

An external request -- a ``formularly://edit?...`` address, a ``file://``
address or an ``.eqe`` path -- is validated here and delivered to a running
server over a loopback-only HTTP API protected by a per-launch bearer token.
The server keeps a small registry of pending open requests.  Pages served by
the same server pick a request up from the event stream (panel mode) or load
it by id from a newly opened window (window mode), and the browser client
hands the document to the editor.

Only the Python standard library is used so the module works in a minimal
environment on Windows, macOS and Linux.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import __version__

PROTOCOL = 'formularly'
URL_HOSTS = ('edit', 'open')
OPEN_MODES = ('panel', 'window')
DEFAULT_OPEN_MODE = 'panel'
ALLOWED_EXTENSIONS = frozenset({'.eqe', '.json', '.tex', '.latex', '.txt', '.mml', '.xml'})
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_REQUEST_BYTES = 64 * 1024
MAX_PENDING_REQUESTS = 32
MAX_PENDING_BYTES = 32 * 1024 * 1024
REQUEST_TTL_SECONDS = 600
REPLAY_TTL_SECONDS = 900
CLOCK_SKEW_SECONDS = 300
STATE_FORMAT = 'formularly-instance-v1'
STATE_FILENAME = 'instance.json'
LOG_FILENAME = 'server.log'
HANDOFF_API_PREFIX = '/api/handoff/'
SSE_KEEPALIVE_SECONDS = 15.0

_REQUEST_ID_RE = re.compile(r'^[0-9a-f]{32}$')
_CLIENT_ID_RE = _REQUEST_ID_RE
_ORIGIN_RE = re.compile(r'^[A-Za-z0-9_.-]{1,40}$')
_LOOPBACK_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1'})
_TOKEN_QUERY_KEYS = frozenset({'token', 'access_token', 'api_key', 'key'})
_URL_PARAMETERS = frozenset({'file', 'path', 'mode', 'title', 'origin', 'id'})
_BODY_FIELDS = frozenset({'request_id', 'path', 'mode', 'title', 'origin', 'issued_at'})

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_RUNNING = 3
EXIT_DELIVERY = 4
EXIT_START = 5


class HandoffError(Exception):
    """An error with a stable code, a human message and an HTTP status."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ---------------------------------------------------------------------------
# Runtime directory and instance state
# ---------------------------------------------------------------------------

def ensure_private_dir(path: Path) -> Path:
    """Create *path* with private permissions and verify it is private."""
    path = Path(path)
    try:
        if path.is_symlink():
            raise HandoffError('unsafe_runtime_dir', f'Runtime directory is a symbolic link: {path}', 500)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    except HandoffError:
        raise
    except OSError as exc:
        raise HandoffError('runtime_dir_unavailable', f'Cannot create runtime directory {path}: {exc}', 500)
    if os.name != 'nt':
        try:
            os.chmod(path, 0o700)
            stat = path.stat()
        except OSError as exc:
            raise HandoffError('runtime_dir_unavailable', f'Cannot secure runtime directory {path}: {exc}', 500)
        if stat.st_uid != os.getuid():
            raise HandoffError('unsafe_runtime_dir', f'Runtime directory belongs to another user: {path}', 500)
        if stat.st_mode & 0o077:
            raise HandoffError('unsafe_runtime_dir', f'Runtime directory is accessible by other users: {path}', 500)
    return path


def runtime_dir(override: Optional[str] = None) -> Path:
    """Return the per-user directory that holds the instance state file."""
    if override:
        base = Path(override).expanduser()
    else:
        env = os.environ.get('FORMULARLY_RUNTIME_DIR')
        if env:
            base = Path(env).expanduser()
        elif os.name == 'nt':
            local = os.environ.get('LOCALAPPDATA')
            base = (Path(local) if local else Path.home() / 'AppData' / 'Local') / 'Formularly' / 'runtime'
        elif sys.platform == 'darwin':
            base = Path.home() / 'Library' / 'Application Support' / 'Formularly' / 'runtime'
        else:
            xdg = os.environ.get('XDG_RUNTIME_DIR')
            if xdg:
                base = Path(xdg) / 'formularly'
            else:
                state = os.environ.get('XDG_STATE_HOME')
                base = (Path(state) if state else Path.home() / '.local' / 'state') / 'formularly' / 'runtime'
    return ensure_private_dir(base)


def state_path(override: Optional[str] = None) -> Path:
    return runtime_dir(override) / STATE_FILENAME


@dataclass
class InstanceState:
    instance_id: str
    pid: int
    host: str
    port: int
    scheme: str
    token: str
    version: str
    started_at: float

    @property
    def base_url(self) -> str:
        host = self.host
        if ':' in host and not host.startswith('['):
            host = f'[{host}]'
        return f'{self.scheme}://{host}:{self.port}'

    def to_dict(self) -> Dict[str, Any]:
        return {
            'format': STATE_FORMAT,
            'instance_id': self.instance_id,
            'pid': self.pid,
            'host': self.host,
            'port': self.port,
            'scheme': self.scheme,
            'token': self.token,
            'version': self.version,
            'started_at': self.started_at,
        }


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    data = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
    fd, tmp_name = tempfile.mkstemp(prefix='.instance-', suffix='.tmp', dir=str(path.parent))
    try:
        if os.name != 'nt':
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        if os.name != 'nt':
            os.chmod(path, 0o600)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _check_owner_only_file(path: Path) -> os.stat_result:
    if path.is_symlink():
        raise HandoffError('unsafe_state_file', 'Instance state must not be a symbolic link', 403)
    try:
        stat = path.stat()
    except OSError as exc:
        raise HandoffError('state_unreadable', f'Cannot read instance state {path}: {exc}', 500)
    if not path.is_file():
        raise HandoffError('invalid_state_file', f'Instance state is not a regular file: {path}', 500)
    if os.name != 'nt':
        if stat.st_uid != os.getuid():
            raise HandoffError('unsafe_state_file', 'Instance state belongs to another user', 403)
        if stat.st_mode & 0o077:
            raise HandoffError('unsafe_state_file', 'Instance state is accessible by other users', 403)
    return stat


def _parse_instance_state(payload: Any) -> InstanceState:
    if not isinstance(payload, dict):
        raise HandoffError('invalid_state_file', 'Instance state must be a JSON object', 500)
    if payload.get('format') != STATE_FORMAT:
        raise HandoffError('invalid_state_file', 'Unsupported instance state format', 500)
    instance_id = payload.get('instance_id')
    token = payload.get('token')
    host = payload.get('host')
    port = payload.get('port')
    scheme = payload.get('scheme')
    pid = payload.get('pid')
    version = payload.get('version') or ''
    started_at = payload.get('started_at')
    if not isinstance(instance_id, str) or not _REQUEST_ID_RE.match(instance_id):
        raise HandoffError('invalid_state_file', 'Instance id is malformed', 500)
    if not isinstance(token, str) or len(token) < 20 or any(ch.isspace() for ch in token):
        raise HandoffError('invalid_state_file', 'Instance token is malformed', 500)
    if host not in _LOOPBACK_HOSTS:
        raise HandoffError('invalid_state_file', 'Instance host is not a loopback address', 500)
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise HandoffError('invalid_state_file', 'Instance port is invalid', 500)
    if scheme not in ('http', 'https'):
        raise HandoffError('invalid_state_file', 'Instance scheme is invalid', 500)
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise HandoffError('invalid_state_file', 'Instance pid is invalid', 500)
    if not isinstance(started_at, (int, float)) or isinstance(started_at, bool):
        started_at = 0.0
    return InstanceState(instance_id=instance_id, pid=pid, host=host, port=port, scheme=scheme,
                         token=token, version=str(version), started_at=float(started_at))


def read_instance_state(override: Optional[str] = None) -> Optional[InstanceState]:
    """Read the instance state file, or return ``None`` when it does not exist."""
    path = state_path(override)
    if not path.exists() and not path.is_symlink():
        return None
    _check_owner_only_file(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise HandoffError('state_unreadable', f'Cannot read instance state {path}: {exc}', 500)
    if len(raw) > MAX_REQUEST_BYTES:
        raise HandoffError('invalid_state_file', 'Instance state file is too large', 500)
    try:
        payload = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HandoffError('invalid_state_file', f'Instance state is not valid JSON: {exc}', 500)
    return _parse_instance_state(payload)


def attach_handoff(server: Any, token: Optional[str] = None) -> None:
    """Attach handoff state to an HTTP server instance."""
    server.handoffs = HandoffRegistry()
    server.handoff_token = token or secrets.token_urlsafe(32)
    server.handoff_instance_id = uuid.uuid4().hex
    try:
        server.handoff_bind_host = str(server.server_address[0])
    except Exception:
        server.handoff_bind_host = '127.0.0.1'
    server.handoff_started_at = time.time()


def write_instance_state(server: Any, host: str, port: int, scheme: str = 'http',
                         override: Optional[str] = None) -> InstanceState:
    """Write the instance state file for *server* and return the state."""
    if not hasattr(server, 'handoff_token'):
        attach_handoff(server)
    bound = getattr(server, 'server_address', (host, port))
    actual_host = str(bound[0] or host)
    actual_port = int(bound[1] or port)
    state = InstanceState(
        instance_id=server.handoff_instance_id,
        pid=os.getpid(),
        host=actual_host if actual_host in _LOOPBACK_HOSTS else '127.0.0.1',
        port=actual_port,
        scheme=scheme,
        token=server.handoff_token,
        version=__version__,
        started_at=float(getattr(server, 'handoff_started_at', time.time())),
    )
    _atomic_write_json(state_path(override), state.to_dict())
    return state


def remove_instance_state(state: Optional[InstanceState], override: Optional[str] = None) -> bool:
    """Remove the state file only when it still belongs to *state*."""
    if state is None:
        return False
    path = state_path(override)
    try:
        current = read_instance_state(override)
    except HandoffError:
        return False
    if current is None:
        return False
    if current.instance_id != state.instance_id or current.token != state.token:
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _is_within(path: Path, parent: Path) -> bool:
    try:
        left = os.path.normcase(str(path))
        right = os.path.normcase(str(parent))
        return os.path.commonpath([left, right]) == right
    except ValueError:
        return False


def _clean_text(value: Any, *, limit: int, field: str,
                pattern: Optional[re.Pattern] = None) -> str:
    if not isinstance(value, str):
        raise HandoffError('invalid_parameter', f'{field} must be text')
    text = value.strip()
    if not text:
        raise HandoffError('invalid_parameter', f'{field} is empty')
    if len(text) > limit:
        raise HandoffError('invalid_parameter', f'{field} is too long')
    if any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in text):
        raise HandoffError('invalid_parameter', f'{field} contains control characters')
    if pattern is not None and not pattern.match(text):
        raise HandoffError('invalid_parameter', f'{field} has an invalid format')
    return text


def validate_document_path(raw: Any, *, allow_relative: bool = False,
                           base_dir: Optional[Path] = None) -> Path:
    """Resolve and validate a document path or file address."""
    if not isinstance(raw, str):
        raise HandoffError('invalid_path', 'Document path must be text')
    text = raw
    if not text:
        raise HandoffError('invalid_path', 'Document path is empty')
    if len(text) > 4096:
        raise HandoffError('invalid_path', 'Document path is too long')
    if any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in text):
        raise HandoffError('invalid_path', 'Document path contains control characters')
    if text.lower().startswith('file:'):
        parts = urllib.parse.urlsplit(text)
        if parts.scheme.lower() != 'file':
            raise HandoffError('invalid_path', 'Unsupported file address')
        if parts.netloc not in ('', 'localhost'):
            raise HandoffError('invalid_path', 'Only local file addresses are accepted')
        if parts.query or parts.fragment:
            raise HandoffError('invalid_path', 'File addresses cannot carry a query or fragment')
        decoded = urllib.parse.unquote(parts.path)
        if os.name == 'nt':
            text = urllib.request.url2pathname(decoded)
        else:
            text = decoded
        if not text:
            raise HandoffError('invalid_path', 'File address has no path')
    if not allow_relative and not Path(text).is_absolute():
        raise HandoffError('relative_path', 'Document path must be absolute')
    candidate = Path(text)
    if allow_relative and not candidate.is_absolute():
        candidate = (Path(base_dir) if base_dir else Path.cwd()) / candidate
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError:
        raise HandoffError('file_not_found', f'Document not found: {candidate.name}', 404)
    except OSError as exc:
        raise HandoffError('invalid_path', f'Cannot resolve document path: {exc}')
    if not resolved.is_file():
        raise HandoffError('not_a_file', 'Document path is not a regular file')
    suffix = resolved.suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HandoffError(
            'unsupported_file_type',
            f'Unsupported document type {suffix or "(none)"}; expected one of: {", ".join(sorted(ALLOWED_EXTENSIONS))}',
            415,
        )
    try:
        stat = resolved.stat()
    except OSError as exc:
        raise HandoffError('file_unreadable', f'Cannot read document: {exc}', 403)
    if stat.st_size > MAX_DOCUMENT_BYTES:
        raise HandoffError('file_too_large', f'Document is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MiB', 413)
    if _is_within(resolved, runtime_dir().resolve()):
        raise HandoffError('forbidden_path', 'Runtime state files cannot be opened as documents', 403)
    return resolved


def document_format(name: str) -> str:
    suffix = Path(str(name)).suffix.lower()
    if suffix in ('.eqe', '.json'):
        return 'eqe'
    if suffix in ('.mml', '.xml'):
        return 'mathml'
    return 'latex'


def read_document(path: Path) -> Tuple[str, str, int]:
    """Return ``(text, sha256_hex, size_bytes)`` for a validated document."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise HandoffError('file_unreadable', f'Cannot read document: {exc}', 403)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise HandoffError('file_too_large', f'Document is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MiB', 413)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise HandoffError('invalid_encoding', 'Document is not valid UTF-8 text', 422)
    return text, hashlib.sha256(raw).hexdigest(), len(raw)


def parse_handoff_url(url: str, *, base_dir: Optional[Path] = None,
                      default_mode: Optional[str] = None) -> Dict[str, Any]:
    """Parse and validate a ``formularly://edit?...`` address."""
    if not isinstance(url, str):
        raise HandoffError('invalid_url', 'Address must be text')
    text = url.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
        text = text[1:-1].strip()
    if not text:
        raise HandoffError('invalid_url', 'Address is empty')
    if len(text) > 8192:
        raise HandoffError('invalid_url', 'Address is too long')
    if any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in text):
        raise HandoffError('invalid_url', 'Address contains control characters')
    parts = urllib.parse.urlsplit(text)
    if parts.scheme.lower() != PROTOCOL:
        raise HandoffError('unsupported_scheme', f'Expected a {PROTOCOL}:// address')
    if parts.username is not None or parts.password is not None:
        raise HandoffError('invalid_url', 'Credentials are not allowed in an edit address')
    action = parts.netloc.lower()
    if action not in URL_HOSTS:
        raise HandoffError('invalid_action', f'Unknown action {action!r}; expected one of: {", ".join(URL_HOSTS)}')
    if parts.path not in ('', '/'):
        raise HandoffError('invalid_url', 'Unexpected path in edit address; pass the document in the file parameter')
    if parts.fragment:
        raise HandoffError('invalid_url', 'Fragments are not allowed in an edit address')
    if not parts.query:
        raise HandoffError('missing_parameter', "Missing 'file' parameter")
    params: Dict[str, str] = {}
    for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True, strict_parsing=False):
        if key in params:
            raise HandoffError('duplicate_parameter', f"Parameter '{key}' is given more than once")
        params[key] = value
    unknown = sorted(set(params) - _URL_PARAMETERS)
    if unknown:
        raise HandoffError('unknown_parameter', f"Unknown parameter(s): {', '.join(unknown)}")
    if 'file' in params and 'path' in params:
        raise HandoffError('duplicate_parameter', "Use either 'file' or 'path', not both")
    raw_path = params.get('file', params.get('path'))
    if raw_path is None or raw_path == '':
        raise HandoffError('missing_parameter', "Missing 'file' parameter")
    mode = (params.get('mode') or default_mode or DEFAULT_OPEN_MODE).strip().lower()
    if mode not in OPEN_MODES:
        raise HandoffError('invalid_mode', f"Unknown mode {mode!r}; expected 'panel' or 'window'")
    title = params.get('title')
    if title is not None and title.strip():
        title = _clean_text(title, limit=200, field='title')
    else:
        title = ''
    origin = params.get('origin')
    if origin is not None and origin.strip():
        origin = _clean_text(origin, limit=40, field='origin', pattern=_ORIGIN_RE)
    else:
        origin = ''
    request_id = params.get('id')
    if request_id is not None and request_id.strip():
        request_id = request_id.strip().lower()
        if not _REQUEST_ID_RE.match(request_id):
            raise HandoffError('invalid_request_id', "Parameter 'id' must be 32 hexadecimal characters")
    else:
        request_id = None
    resolved = validate_document_path(raw_path, allow_relative=False, base_dir=base_dir)
    return {'action': action, 'path': str(resolved), 'mode': mode, 'title': title,
            'origin': origin, 'request_id': request_id}


def build_handoff_url(path: str, *, mode: str = DEFAULT_OPEN_MODE, origin: str = '',
                      title: str = '', action: str = 'edit') -> str:
    """Build a percent-encoded ``formularly://`` address for *path*."""
    if action not in URL_HOSTS:
        raise HandoffError('invalid_action', f'Unknown action {action!r}')
    if mode not in OPEN_MODES:
        raise HandoffError('invalid_mode', f"Unknown mode {mode!r}; expected 'panel' or 'window'")
    params = [('file', str(path))]
    params.append(('mode', mode))
    if origin:
        params.append(('origin', origin))
    if title:
        params.append(('title', title))
    query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote, safe='')
    return f'{PROTOCOL}://{action}?{query}'


# ---------------------------------------------------------------------------
# Pending request registry and event subscribers
# ---------------------------------------------------------------------------

@dataclass
class HandoffRecord:
    id: str
    path: str
    name: str
    title: str
    mode: str
    origin: str
    format: str
    size: int
    sha256: str
    text: str
    created_at: float
    expires_at: float
    claimed_by: Optional[str] = None

    def public(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'name': self.name,
            'title': self.title,
            'mode': self.mode,
            'origin': self.origin,
            'format': self.format,
            'size': self.size,
            'sha256': self.sha256,
            'created_at': self.created_at,
        }

    def document(self) -> Dict[str, Any]:
        payload = self.public()
        payload['text'] = self.text
        payload['path'] = self.path
        return payload


@dataclass
class _Subscriber:
    client_id: str
    inbox: 'queue.Queue[Optional[Dict[str, Any]]]' = field(default_factory=lambda: queue.Queue(maxsize=64))
    connected_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    closed: bool = False

    def enqueue(self, event: Dict[str, Any]) -> bool:
        try:
            self.inbox.put_nowait(event)
            return True
        except queue.Full:
            try:
                self.inbox.get_nowait()
            except queue.Empty:
                pass
            try:
                self.inbox.put_nowait(event)
                return True
            except queue.Full:
                return False

    def close(self) -> None:
        self.closed = True
        try:
            self.inbox.put_nowait(None)
        except queue.Full:
            try:
                self.inbox.get_nowait()
                self.inbox.put_nowait(None)
            except (queue.Empty, queue.Full):
                pass


class HandoffRegistry:
    """Thread-safe store of pending open requests and connected windows."""

    def __init__(self, *, ttl: float = REQUEST_TTL_SECONDS,
                 replay_ttl: float = REPLAY_TTL_SECONDS):
        self._lock = threading.RLock()
        self._records: Dict[str, HandoffRecord] = {}
        self._seen: Dict[str, float] = {}
        self._subscribers: Dict[str, _Subscriber] = {}
        self._ttl = float(ttl)
        self._replay_ttl = float(replay_ttl)

    def _purge_locked(self, now: float) -> None:
        for rid in [key for key, record in self._records.items() if record.expires_at <= now]:
            self._records.pop(rid, None)
        for rid in [key for key, expiry in self._seen.items() if expiry <= now]:
            self._seen.pop(rid, None)

    def _candidate_targets_locked(self) -> List[_Subscriber]:
        active = [sub for sub in self._subscribers.values() if not sub.closed]
        return sorted(active, key=lambda sub: (sub.last_active, sub.connected_at), reverse=True)

    def submit(self, *, path: Path, mode: str, title: str, origin: str,
               request_id: str, issued_at: Any,
               now: Optional[float] = None) -> Tuple[HandoffRecord, int, Optional[str]]:
        now = time.time() if now is None else float(now)
        if not isinstance(request_id, str) or not _REQUEST_ID_RE.match(request_id):
            raise HandoffError('invalid_request_id', "Field 'request_id' must be 32 hexadecimal characters")
        if isinstance(issued_at, bool) or not isinstance(issued_at, (int, float)):
            raise HandoffError('invalid_issued_at', "Field 'issued_at' must be a Unix timestamp")
        if abs(now - float(issued_at)) > CLOCK_SKEW_SECONDS:
            raise HandoffError('request_expired', 'The open request is outside the accepted time window')
        if mode not in OPEN_MODES:
            raise HandoffError('invalid_mode', "Field 'mode' must be 'panel' or 'window'")
        if title:
            title = _clean_text(title, limit=200, field='title')
        if origin:
            origin = _clean_text(origin, limit=40, field='origin', pattern=_ORIGIN_RE)
        resolved = validate_document_path(str(path))
        text, digest, size = read_document(resolved)
        with self._lock:
            self._purge_locked(now)
            if request_id in self._seen or request_id in self._records:
                raise HandoffError('replayed_request', 'This open request has already been used', 409)
            active_bytes = sum(record.size for record in self._records.values())
            if len(self._records) >= MAX_PENDING_REQUESTS or active_bytes + size > MAX_PENDING_BYTES:
                raise HandoffError('too_many_requests', 'Too many pending open requests; close one first', 429)
            record = HandoffRecord(
                id=request_id, path=str(resolved), name=resolved.name,
                title=title or resolved.stem, mode=mode, origin=origin,
                format=document_format(resolved.name), size=size, sha256=digest,
                text=text, created_at=now, expires_at=now + self._ttl,
            )
            self._records[request_id] = record
            self._seen[request_id] = now + self._replay_ttl
            delivered = 0
            target_id: Optional[str] = None
            if mode == 'panel':
                event = {
                    'type': 'open',
                    'request': record.public(),
                    'url': f'/?handoff={record.id}',
                }
                for target in self._candidate_targets_locked():
                    if target.enqueue(event):
                        record.claimed_by = target.client_id
                        delivered = 1
                        target_id = target.client_id
                        break
            return record, delivered, target_id

    def get(self, request_id: str, *, now: Optional[float] = None) -> HandoffRecord:
        if not isinstance(request_id, str) or not _REQUEST_ID_RE.match(request_id):
            raise HandoffError('invalid_request_id', 'Malformed request id')
        now = time.time() if now is None else float(now)
        with self._lock:
            self._purge_locked(now)
            record = self._records.get(request_id)
            if record is None:
                raise HandoffError('unknown_request', 'The open request is unknown or has expired', 404)
            if record.expires_at <= now:
                self._records.pop(request_id, None)
                raise HandoffError('unknown_request', 'The open request is unknown or has expired', 404)
            return record

    def ack(self, request_id: str) -> bool:
        if not isinstance(request_id, str) or not _REQUEST_ID_RE.match(request_id):
            raise HandoffError('invalid_request_id', 'Malformed request id')
        with self._lock:
            return self._records.pop(request_id, None) is not None

    def subscribe(self, client_id: Optional[str] = None) -> _Subscriber:
        client_id = client_id or uuid.uuid4().hex
        if not isinstance(client_id, str) or not _CLIENT_ID_RE.match(client_id):
            raise HandoffError('invalid_client_id', 'Client id must be 32 hexadecimal characters')
        with self._lock:
            existing = self._subscribers.get(client_id)
            if existing is not None and not existing.closed:
                existing.close()
            sub = _Subscriber(client_id=client_id)
            self._subscribers[client_id] = sub
            return sub

    def unsubscribe(self, client_id: str, subscriber: Optional[_Subscriber] = None) -> None:
        with self._lock:
            current = self._subscribers.get(client_id)
            if current is None:
                return
            if subscriber is not None and current is not subscriber:
                return
            self._subscribers.pop(client_id, None)
        subscriber = subscriber or current
        subscriber.close()

    def touch(self, client_id: str, *, now: Optional[float] = None) -> bool:
        if not isinstance(client_id, str) or not _CLIENT_ID_RE.match(client_id):
            raise HandoffError('invalid_client_id', 'Client id must be 32 hexadecimal characters')
        now = time.time() if now is None else float(now)
        with self._lock:
            sub = self._subscribers.get(client_id)
            if sub is None or sub.closed:
                return False
            sub.last_active = now
            return True

    def pending_count(self) -> int:
        with self._lock:
            self._purge_locked(time.time())
            return len(self._records)

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)


# ---------------------------------------------------------------------------
# HTTP glue (called from EditorHandler)
# ---------------------------------------------------------------------------

def _server_handoff(handler: Any) -> Tuple[Optional[HandoffRegistry], Optional[str]]:
    server = getattr(handler, 'server', None)
    registry = getattr(server, 'handoffs', None)
    token = getattr(server, 'handoff_token', None)
    if registry is None or not token:
        return None, None
    return registry, token


def _server_scheme(handler: Any) -> str:
    connection = getattr(handler, 'connection', None)
    try:
        if isinstance(connection, ssl.SSLSocket):
            return 'https'
    except Exception:
        pass
    return 'http'


def _server_port(handler: Any) -> int:
    try:
        return int(handler.server.server_address[1])
    except Exception:
        return 0


def _bind_is_loopback(handler: Any) -> bool:
    host = getattr(handler.server, 'handoff_bind_host', None)
    if not host:
        try:
            host = handler.server.server_address[0]
        except Exception:
            host = ''
    return str(host).lower() in _LOOPBACK_HOSTS


def _parse_host_header(value: str) -> Tuple[Optional[str], Optional[int]]:
    if not value:
        return None, None
    value = value.strip()
    if value.startswith('['):
        end = value.find(']')
        if end <= 0:
            return None, None
        host = value[1:end].lower()
        rest = value[end + 1:]
        if rest.startswith(':'):
            port_text = rest[1:]
        elif rest == '':
            port_text = ''
        else:
            return None, None
    else:
        if value.count(':') > 1:
            return None, None
        if ':' in value:
            host, _, port_text = value.partition(':')
        else:
            host, port_text = value, ''
        host = host.lower()
    if host not in _LOOPBACK_HOSTS:
        return None, None
    if port_text == '':
        return host, None
    if not port_text.isdigit():
        return None, None
    return host, int(port_text)


def _host_ok(handler: Any) -> bool:
    header = handler.headers.get('Host', '') if getattr(handler, 'headers', None) is not None else ''
    host, port = _parse_host_header(header)
    return host is not None and port == _server_port(handler)


def _allowed_origins(handler: Any) -> frozenset:
    scheme = _server_scheme(handler)
    port = _server_port(handler)
    return frozenset({
        f'{scheme}://127.0.0.1:{port}',
        f'{scheme}://localhost:{port}',
        f'{scheme}://[::1]:{port}',
    })


def _same_origin_request(handler: Any) -> bool:
    """Reject browser requests that do not come from the app's own origin."""
    if not _host_ok(handler):
        return False
    headers = handler.headers
    site = (headers.get('Sec-Fetch-Site') or '').strip().lower()
    if site and site not in ('same-origin', 'none'):
        return False
    allowed = _allowed_origins(handler)
    origin = (headers.get('Origin') or '').strip()
    if origin:
        return origin.rstrip('/').lower() in allowed
    referer = (headers.get('Referer') or '').strip()
    if referer:
        parts = urllib.parse.urlsplit(referer)
        ref_origin = f'{parts.scheme}://{parts.netloc}'.lower()
        return ref_origin in allowed
    return True


def _bearer_ok(handler: Any, token: str) -> bool:
    header = handler.headers.get('Authorization') or ''
    scheme, _, value = header.partition(' ')
    if scheme.lower() != 'bearer':
        return False
    value = value.strip()
    if not value:
        return False
    return hmac.compare_digest(value.encode('utf-8'), token.encode('utf-8'))


def _send_json(handler: Any, status: int, obj: Dict[str, Any],
               headers: Optional[Dict[str, str]] = None) -> None:
    body = json.dumps(obj, ensure_ascii=False, default=str).encode('utf-8')
    sender = getattr(handler, '_send', None)
    if sender is not None:
        sender(status, body, 'application/json; charset=utf-8', headers)
        return
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    for key, value in (headers or {}).items():
        handler.send_header(key, value)
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
        pass


def _send_error(handler: Any, exc: HandoffError) -> None:
    headers: Dict[str, str] = {}
    if exc.status == 401:
        headers['WWW-Authenticate'] = 'Bearer realm="Formularly"'
    _send_json(handler, exc.status, {'ok': False, 'code': exc.code, 'error': exc.message}, headers)


def _read_json_body(handler: Any, limit: int) -> Any:
    raw_length = handler.headers.get('Content-Length')
    if raw_length is None:
        raise HandoffError('length_required', 'Content-Length header is required', 411)
    try:
        length = int(raw_length)
    except (TypeError, ValueError):
        raise HandoffError('invalid_content_length', 'Invalid Content-Length header')
    if length < 0:
        raise HandoffError('invalid_content_length', 'Invalid Content-Length header')
    if length > limit:
        raise HandoffError('request_too_large', f'Request body exceeds {limit} bytes', 413)
    raw = handler.rfile.read(length) if length else b''
    handler._handoff_body_read = True
    if len(raw) != length:
        raise HandoffError('incomplete_body', 'Request body ended early')
    if not raw:
        raise HandoffError('invalid_json', 'Request body is empty')
    try:
        return json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HandoffError('invalid_json', f'Invalid JSON body: {exc}')


def _write_sse(handler: Any, event: Dict[str, Any]) -> None:
    payload = json.dumps(event, ensure_ascii=False, default=str)
    handler.wfile.write(f'data: {payload}\n\n'.encode('utf-8'))
    handler.wfile.flush()


def _stream_events(handler: Any, registry: HandoffRegistry, query: str) -> None:
    params = dict(urllib.parse.parse_qsl(query or '', keep_blank_values=True))
    client_id = params.get('client') or uuid.uuid4().hex
    if not _CLIENT_ID_RE.match(client_id):
        raise HandoffError('invalid_client_id', 'Client id must be 32 hexadecimal characters')
    subscriber = registry.subscribe(client_id)
    try:
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        handler.send_header('Cache-Control', 'no-store')
        handler.send_header('X-Content-Type-Options', 'nosniff')
        handler.send_header('Connection', 'close')
        handler.end_headers()
        _write_sse(handler, {
            'type': 'hello',
            'client_id': subscriber.client_id,
            'instance_id': getattr(handler.server, 'handoff_instance_id', ''),
            'pending': registry.pending_count(),
        })
        last_write = time.time()
        while True:
            try:
                event = subscriber.inbox.get(timeout=1.0)
            except queue.Empty:
                event = None
                if subscriber.closed:
                    break
                if time.time() - last_write >= SSE_KEEPALIVE_SECONDS:
                    handler.wfile.write(b': keepalive\n\n')
                    handler.wfile.flush()
                    last_write = time.time()
                continue
            if event is None:
                break
            _write_sse(handler, event)
            last_write = time.time()
    except Exception:
        pass
    finally:
        registry.unsubscribe(client_id, subscriber)


def _dispatch_get(handler: Any, path: str, query: str) -> None:
    registry, token = _server_handoff(handler)
    if registry is None or token is None:
        raise HandoffError('handoff_disabled', 'The handoff API is not available on this server', 404)
    if not _bind_is_loopback(handler):
        raise HandoffError('non_loopback_bind', 'Handoff requests are only accepted on a loopback listener', 403)
    if not _host_ok(handler):
        raise HandoffError('host_not_allowed', 'Unexpected Host header', 403)
    if path == HANDOFF_API_PREFIX + 'ping':
        _send_json(handler, 200, {
            'ok': True, 'name': 'Formularly', 'version': __version__,
            'instance_id': getattr(handler.server, 'handoff_instance_id', ''),
            'pid': os.getpid(), 'handoff': 1,
            'pending': registry.pending_count(), 'subscribers': registry.subscriber_count(),
        })
        return
    if path == HANDOFF_API_PREFIX + 'events':
        if not _same_origin_request(handler):
            raise HandoffError('forbidden_origin', 'Cross-origin requests are not allowed', 403)
        _stream_events(handler, registry, query)
        return
    if path == HANDOFF_API_PREFIX + 'session':
        if not _same_origin_request(handler):
            raise HandoffError('forbidden_origin', 'Cross-origin requests are not allowed', 403)
        _send_json(handler, 200, {
            'ok': True, 'token': token,
            'instance_id': getattr(handler.server, 'handoff_instance_id', ''),
            'pid': os.getpid(), 'port': _server_port(handler),
        })
        return
    match = re.match(r'^/api/handoff/requests/([^/]+)/document$', path)
    if match:
        if not _same_origin_request(handler):
            raise HandoffError('forbidden_origin', 'Cross-origin requests are not allowed', 403)
        request_id = urllib.parse.unquote(match.group(1))
        record = registry.get(request_id)
        payload = {'ok': True, 'request_id': record.id}
        payload.update(record.document())
        _send_json(handler, 200, payload)
        return
    raise HandoffError('unknown_endpoint', 'Unknown handoff endpoint', 404)


def _dispatch_post(handler: Any, path: str, parsed: urllib.parse.ParseResult) -> None:
    registry, token = _server_handoff(handler)
    if registry is None or token is None:
        raise HandoffError('handoff_disabled', 'The handoff API is not available on this server', 404)
    if not _bind_is_loopback(handler):
        raise HandoffError('non_loopback_bind', 'Handoff requests are only accepted on a loopback listener', 403)
    if not _host_ok(handler):
        raise HandoffError('host_not_allowed', 'Unexpected Host header', 403)
    if path == HANDOFF_API_PREFIX + 'open':
        query_keys = {key for key, _ in urllib.parse.parse_qsl(parsed.query or '', keep_blank_values=True)}
        if query_keys & _TOKEN_QUERY_KEYS:
            raise HandoffError('token_in_url', 'Bearer tokens must be sent in the Authorization header, not in the URL')
        if not _bearer_ok(handler, token):
            _send_json(handler, 401, {
                'ok': False, 'code': 'authentication_failed',
                'error': 'Missing or invalid bearer token',
            }, {'WWW-Authenticate': 'Bearer realm="Formularly"'})
            return
        if not _same_origin_request(handler):
            raise HandoffError('forbidden_origin', 'Cross-origin requests are not allowed', 403)
        content_type = (handler.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
        if content_type != 'application/json':
            raise HandoffError('unsupported_media_type', 'Content-Type must be application/json', 415)
        payload = _read_json_body(handler, MAX_REQUEST_BYTES)
        if not isinstance(payload, dict):
            raise HandoffError('invalid_body', 'Request body must be a JSON object')
        unknown = sorted(set(payload) - _BODY_FIELDS)
        if unknown:
            raise HandoffError('unknown_field', f"Unknown field(s): {', '.join(unknown)}")
        for required in ('request_id', 'path', 'issued_at'):
            if required not in payload:
                raise HandoffError('missing_field', f"Missing '{required}'")
        if not isinstance(payload['path'], str):
            raise HandoffError('invalid_path', "Field 'path' must be text")
        mode = str(payload.get('mode') or DEFAULT_OPEN_MODE).strip().lower()
        title = payload.get('title') or ''
        origin = payload.get('origin') or ''
        if not isinstance(title, str):
            raise HandoffError('invalid_parameter', "Field 'title' must be text")
        if not isinstance(origin, str):
            raise HandoffError('invalid_parameter', "Field 'origin' must be text")
        record, delivered, client_id = registry.submit(
            path=Path(payload['path']), mode=mode, title=title, origin=origin,
            request_id=payload['request_id'], issued_at=payload['issued_at'],
        )
        port = _server_port(handler)
        window_url = f'{_server_scheme(handler)}://127.0.0.1:{port}/?handoff={record.id}'
        _send_json(handler, 200, {
            'ok': True, 'request_id': record.id, 'mode': record.mode,
            'action': 'delivered' if delivered else 'open_url',
            'delivered': delivered, 'client_id': client_id,
            'window_url': window_url,
            'document_url': f'/api/handoff/requests/{record.id}/document',
        })
        return
    if path == HANDOFF_API_PREFIX + 'activity':
        if not _same_origin_request(handler):
            raise HandoffError('forbidden_origin', 'Cross-origin requests are not allowed', 403)
        content_type = (handler.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
        if content_type != 'application/json':
            raise HandoffError('unsupported_media_type', 'Content-Type must be application/json', 415)
        payload = _read_json_body(handler, MAX_REQUEST_BYTES)
        if not isinstance(payload, dict) or set(payload) - {'client_id'}:
            raise HandoffError('invalid_body', "Expected a JSON object with only 'client_id'")
        client_id = payload.get('client_id')
        known = registry.touch(client_id) if isinstance(client_id, str) else False
        _send_json(handler, 200, {'ok': True, 'known': known})
        return
    match = re.match(r'^/api/handoff/requests/([^/]+)/ack$', path)
    if match:
        if not _same_origin_request(handler):
            raise HandoffError('forbidden_origin', 'Cross-origin requests are not allowed', 403)
        request_id = urllib.parse.unquote(match.group(1))
        removed = registry.ack(request_id)
        _send_json(handler, 200, {'ok': True, 'request_id': request_id, 'removed': removed})
        return
    raise HandoffError('unknown_endpoint', 'Unknown handoff endpoint', 404)


def handle_get(handler: Any, path: str, query: str) -> bool:
    """Handle a GET request when it targets the handoff API."""
    if not path.startswith(HANDOFF_API_PREFIX):
        return False
    try:
        _dispatch_get(handler, path, query)
    except HandoffError as exc:
        _send_error(handler, exc)
    except Exception as exc:  # keep the server alive and report a structured error
        _send_error(handler, HandoffError('internal_error', f'{type(exc).__name__}: {exc}', 500))
    return True


# The most of an unread request body that is read and dropped after a reply.
DISCARD_BODY_LIMIT = 1 << 20


def _discard_unread_body(handler: Any) -> None:
    """Read the request body a refused request left unread.

    A reply such as 401 or 403 is sent before the body is read. When the
    connection then closes with the body still waiting, Windows resets it and
    the client can lose the reply (error 10053). Reading the body first lets
    the connection close normally. A body larger than the limit is not read;
    the connection is closed after the reply instead.
    """
    if getattr(handler, '_handoff_body_read', True):
        return
    handler._handoff_body_read = True
    headers = getattr(handler, 'headers', None)
    try:
        length = int((headers.get('Content-Length') if headers is not None else None) or 0)
    except (TypeError, ValueError):
        return
    if length <= 0:
        return
    if length > DISCARD_BODY_LIMIT:
        handler.close_connection = True
        return
    try:
        handler.rfile.read(length)
    except OSError:
        # The client has gone; there is nothing left to protect.
        handler.close_connection = True


def handle_post(handler: Any, path: str, parsed: urllib.parse.ParseResult) -> bool:
    """Handle a POST request when it targets the handoff API."""
    if not path.startswith(HANDOFF_API_PREFIX):
        return False
    handler._handoff_body_read = False
    try:
        _dispatch_post(handler, path, parsed)
    except HandoffError as exc:
        _send_error(handler, exc)
    except Exception as exc:
        _send_error(handler, HandoffError('internal_error', f'{type(exc).__name__}: {exc}', 500))
    _discard_unread_body(handler)
    return True


# ---------------------------------------------------------------------------
# Client side: discovery, delivery, CLI
# ---------------------------------------------------------------------------

def _loopback_context(scheme: str) -> Optional[ssl.SSLContext]:
    if scheme == 'https':
        return ssl._create_unverified_context()
    return None


def ping_instance(state: InstanceState, timeout: float = 1.5) -> bool:
    """Return True when *state* describes a live handoff-capable server."""
    url = f'{state.base_url}/api/handoff/ping'
    try:
        request = urllib.request.Request(url, headers={'Accept': 'application/json'})
        with urllib.request.urlopen(request, timeout=timeout, context=_loopback_context(state.scheme)) as response:
            payload = json.loads(response.read(MAX_REQUEST_BYTES).decode('utf-8'))
        return bool(payload.get('ok')) and payload.get('instance_id') == state.instance_id
    except Exception:
        return False


def discover_instance(override: Optional[str] = None) -> Optional[InstanceState]:
    """Find a live server instance, or return ``None`` when none is running."""
    try:
        state = read_instance_state(override)
    except HandoffError as exc:
        if exc.code in ('unsafe_state_file', 'unsafe_runtime_dir'):
            raise
        return None
    if state is None:
        return None
    if ping_instance(state):
        return state
    return None


def _post_json(state: InstanceState, path: str, body: Dict[str, Any],
               timeout: float = 5.0, token: Optional[str] = None) -> Dict[str, Any]:
    data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    headers = {
        'Authorization': f'Bearer {token or state.token}',
        'Content-Type': 'application/json; charset=utf-8',
        'Accept': 'application/json',
    }
    last_error: Optional[BaseException] = None
    for attempt in range(4):
        request = urllib.request.Request(f'{state.base_url}{path}', data=data, headers=headers, method='POST')
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=_loopback_context(state.scheme)) as response:
                return json.loads(response.read(MAX_REQUEST_BYTES).decode('utf-8'))
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode('utf-8'))
            except Exception:
                payload = {}
            code = payload.get('code') or 'http_error'
            message = payload.get('error') or f'Server returned HTTP {exc.code}'
            raise HandoffError(code, message, exc.code)
        except (urllib.error.URLError, OSError) as exc:
            # A freshly started server can reset the first connection while it
            # finishes binding or on a platform that reports a carried-over
            # AcceptEx reset (10054/10053).  Retry briefly before reporting
            # the server as unreachable.
            last_error = exc
            if attempt < 3:
                time.sleep(0.15 * (attempt + 1))
                continue
    if isinstance(last_error, urllib.error.URLError):
        raise HandoffError('server_unreachable', f'Could not reach Formularly at {state.base_url}: {last_error.reason}', 503)
    raise HandoffError('server_unreachable', f'Could not reach Formularly at {state.base_url}: {last_error}', 503)


def send_open_request(state: InstanceState, request: Dict[str, Any], *,
                      request_id: Optional[str] = None, timeout: float = 5.0) -> Dict[str, Any]:
    """Deliver a validated open request to a running server."""
    body: Dict[str, Any] = {
        'request_id': request_id or request.get('request_id') or uuid.uuid4().hex,
        'path': request['path'],
        'mode': request.get('mode') or DEFAULT_OPEN_MODE,
        'issued_at': int(time.time()),
    }
    if request.get('title'):
        body['title'] = request['title']
    if request.get('origin'):
        body['origin'] = request['origin']
    return _post_json(state, HANDOFF_API_PREFIX + 'open', body, timeout=timeout)


def _package_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _spawn_command(port: int) -> List[str]:
    if getattr(sys, 'frozen', False):
        return [sys.executable, 'serve', '--host', '127.0.0.1', '--port', str(int(port)), '--quiet']
    return [sys.executable, '-m', 'equation_editor', 'serve', '--host', '127.0.0.1',
            '--port', str(int(port)), '--quiet']


def start_server(*, port: int = 0, state_dir: Optional[str] = None,
                 timeout: float = 20.0) -> Tuple[InstanceState, subprocess.Popen]:
    """Start a detached Formularly server and wait for its state file."""
    base = runtime_dir(state_dir)
    log_path = base / LOG_FILENAME
    env = os.environ.copy()
    env['FORMULARLY_RUNTIME_DIR'] = str(base)
    if not getattr(sys, 'frozen', False):
        root = str(_package_root())
        env['PYTHONPATH'] = root + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    flags = 0
    if os.name == 'nt':
        flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    fd = os.open(str(log_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        log_handle = os.fdopen(fd, 'ab')
    except Exception:
        os.close(fd)
        raise
    try:
        kwargs: Dict[str, Any] = {
            'stdin': subprocess.DEVNULL, 'stdout': log_handle, 'stderr': subprocess.STDOUT,
            'env': env, 'cwd': str(_package_root()),
        }
        if os.name == 'nt':
            kwargs['creationflags'] = flags
        else:
            kwargs['start_new_session'] = True
        process = subprocess.Popen(_spawn_command(port), **kwargs)
    except OSError as exc:
        raise HandoffError('server_start_failed', f'Could not start Formularly: {exc}', 500)
    finally:
        try:
            log_handle.close()
        except Exception:
            pass
    def _reap(proc: subprocess.Popen, grace: float = 5.0) -> None:
        """Wait until the child has fully exited and released its files."""
        try:
            proc.wait(timeout=grace)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=grace)
            except Exception:
                pass

    deadline = time.time() + float(timeout)
    while time.time() < deadline:
        if process.poll() is not None:
            # Reap the exited child before reporting so its log handle is
            # closed when the caller cleans up the state folder.
            _reap(process)
            raise HandoffError('server_start_failed',
                               f'Formularly exited during startup ({process.returncode}); see {log_path}', 500)
        try:
            state = read_instance_state(str(base))
        except HandoffError:
            state = None
        if state is not None and state.pid == process.pid and ping_instance(state, timeout=1.0):
            return state, process
        if state is not None and state.pid != process.pid and ping_instance(state, timeout=0.5):
            # Another instance won the race; stop the duplicate and use it.
            try:
                process.terminate()
            except OSError:
                pass
            _reap(process)
            return state, process
        time.sleep(0.15)
    try:
        process.terminate()
    except OSError:
        pass
    _reap(process)
    raise HandoffError('server_start_timeout',
                       f'Formularly did not start within {timeout:.0f}s; see {log_path}', 500)


def _open_browser(url: str) -> bool:
    try:
        return bool(webbrowser.open_new(url))
    except Exception:
        return False


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='equation_editor open',
        description='Open an equation in a running Formularly window, or start Formularly first.',
    )
    parser.add_argument('target', help='formularly:// edit address, file:// address, or .eqe path')
    parser.add_argument('--mode', choices=OPEN_MODES, default=None,
                        help='panel loads in the existing window; window opens a separate window')
    parser.add_argument('--origin', default='', help='Label recorded with the request (for example word)')
    parser.add_argument('--no-start', action='store_true', help='Fail when Formularly is not already running')
    parser.add_argument('--port', type=int, default=0, help='Port used when starting Formularly (0 picks a free port)')
    parser.add_argument('--state-dir', default=None, help='Directory that holds the instance state file')
    parser.add_argument('--timeout', type=float, default=20.0, help='Seconds to wait for a started server')
    parser.add_argument('--print-url', action='store_true', help='Print the address instead of opening a window')
    parser.add_argument('--no-browser', action='store_true', help='Never open a browser window')
    parser.add_argument('--json', action='store_true', dest='as_json', help='Print one JSON result object')
    return parser


def build_request(target: str, *, mode_override: Optional[str] = None,
                  origin_override: str = '', base_dir: Optional[Path] = None) -> Dict[str, Any]:
    text = str(target or '').strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
        text = text[1:-1].strip()
    if not text:
        raise HandoffError('invalid_target', 'No equation address or file was given')
    if text.lower().startswith(PROTOCOL + ':'):
        request = parse_handoff_url(text, base_dir=base_dir)
    else:
        resolved = validate_document_path(text, allow_relative=True, base_dir=base_dir or Path.cwd())
        request = {'action': 'open', 'path': str(resolved), 'mode': DEFAULT_OPEN_MODE,
                   'title': '', 'origin': '', 'request_id': None}
    if mode_override:
        request['mode'] = mode_override
    if origin_override:
        request['origin'] = _clean_text(origin_override, limit=40, field='origin', pattern=_ORIGIN_RE)
    return request


def _exit_code_for(exc: HandoffError) -> int:
    if exc.code == 'not_running':
        return EXIT_NOT_RUNNING
    if exc.code in ('server_start_failed', 'server_start_timeout'):
        return EXIT_START
    if exc.status in (400, 404, 405, 409, 413, 415, 422):
        return EXIT_USAGE
    return EXIT_DELIVERY


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            try:
                stream.reconfigure(errors='replace')
            except Exception:
                pass
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        request = build_request(args.target, mode_override=args.mode, origin_override=args.origin)
        state = discover_instance(args.state_dir)
        if state is None:
            if args.no_start:
                raise HandoffError('not_running', 'Formularly is not running. Start Formularly first, or omit --no-start.', 3)
            state, _process = start_server(port=args.port, state_dir=args.state_dir, timeout=args.timeout)
        try:
            response = send_open_request(state, request)
        except HandoffError as exc:
            if exc.status in (401, 403) or exc.code in ('server_unreachable', 'unknown_instance'):
                fresh = discover_instance(args.state_dir)
                if fresh is None or fresh.instance_id == state.instance_id:
                    raise
                state = fresh
                response = send_open_request(state, request)
            else:
                raise
        action = response.get('action') or 'open_url'
        window_url = response.get('window_url') or ''
        result: Dict[str, Any] = {
            'ok': True, 'action': action, 'request_id': response.get('request_id'),
            'mode': request['mode'], 'url': window_url,
            'instance': {'pid': state.pid, 'port': state.port},
        }
        opened = False
        if action == 'open_url' and window_url and not args.print_url and not args.no_browser:
            opened = _open_browser(window_url)
        result['opened_browser'] = opened
        if args.as_json:
            print(json.dumps(result, ensure_ascii=True))
        elif action == 'delivered':
            print('Formularly: focused the running window')
        elif args.print_url or not opened:
            print(window_url)
        else:
            print(f'Formularly: opened {window_url}')
        return EXIT_OK
    except HandoffError as exc:
        if args.as_json:
            print(json.dumps({'ok': False, 'code': exc.code, 'error': exc.message}, ensure_ascii=True))
        else:
            print(f'Formularly: {exc.message}', file=sys.stderr)
        return _exit_code_for(exc)


__all__ = [
    'HandoffError', 'HandoffRegistry', 'InstanceState', 'attach_handoff',
    'build_handoff_url', 'build_request', 'discover_instance', 'document_format',
    'handle_get', 'handle_post', 'main', 'parse_handoff_url', 'ping_instance',
    'read_document', 'read_instance_state', 'remove_instance_state', 'runtime_dir',
    'send_open_request', 'start_server', 'state_path', 'validate_document_path',
    'write_instance_state',
]
