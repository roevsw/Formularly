"""Own-page check for the local HTTP API.

Every ``/api/`` route that changes state or reveals data must be reached from
Formularly's own page, or by an explicit local client (command line, desktop
shell, native window host, tests):

* the ``Host`` header names a loopback address with our own port;
* a present ``Origin`` is our exact same origin;
* a present ``Referer`` has our origin;
* a present ``Sec-Fetch-Site`` is ``same-origin`` or ``none``;
* a request without ``Origin``, ``Referer`` and ``Sec-Fetch-Site`` must carry
  ``X-Formularly-Client: local`` or the instance bearer token.

Same-origin browser ``POST`` carries ``Origin``; same-origin ``GET`` carries
``Referer`` and ``Sec-Fetch-Site: same-origin``; a typed address carries
``Sec-Fetch-Site: none``. Headerless requests are non-browser local clients
and need the explicit marker, which a foreign page cannot add without a
preflight the server does not grant.
"""
from __future__ import annotations

import hmac
import ssl
import urllib.parse
from typing import Any, Mapping, Optional, Tuple

CLIENT_HEADER = 'X-Formularly-Client'
CLIENT_VALUE = 'local'
_LOOPBACK_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1'})


def header_value(headers: Any, name: str) -> str:
    """Case-insensitive header lookup over a mapping or Message."""
    if headers is None:
        return ''
    try:
        value = headers.get(name)
    except Exception:
        value = None
    if value is not None:
        return str(value)
    wanted = name.lower()
    try:
        items = headers.items()
    except Exception:
        return ''
    for key, item in items:
        if str(key).lower() == wanted and item is not None:
            return str(item)
    return ''


def parse_loopback_host(value: str) -> Tuple[Optional[str], Optional[int]]:
    """Return ``(host, port)`` for a loopback ``Host`` header with a port."""
    if not value:
        return None, None
    value = value.strip()
    if value.startswith('['):
        end = value.find(']')
        if end <= 0:
            return None, None
        host = value[1:end].lower()
        rest = value[end + 1:]
        if not rest.startswith(':'):
            return None, None
        port_text = rest[1:]
    else:
        if value.count(':') != 1:
            return None, None
        host, _, port_text = value.partition(':')
        host = host.lower()
    if host not in _LOOPBACK_HOSTS:
        return None, None
    if not port_text or not port_text.isdigit():
        return None, None
    return host, int(port_text)


def allowed_origins(scheme: str, port: int) -> frozenset:
    return frozenset({
        f'{scheme}://127.0.0.1:{port}',
        f'{scheme}://localhost:{port}',
        f'{scheme}://[::1]:{port}',
    })


def _normalize_origin(value: str) -> str:
    return value.strip().rstrip('/').lower()


def _origin_allowed(origin: str, scheme: str, port: int) -> bool:
    return _normalize_origin(origin) in allowed_origins(scheme, port)


def _referer_allowed(referer: str, scheme: str, port: int) -> bool:
    parts = urllib.parse.urlsplit(referer.strip())
    if not parts.scheme or not parts.netloc:
        return False
    return _origin_allowed(f'{parts.scheme}://{parts.netloc}', scheme, port)


def _bearer_ok(headers: Any, token: Optional[str]) -> bool:
    if not token:
        return False
    value = header_value(headers, 'Authorization')
    scheme, _, credential = value.partition(' ')
    if scheme.lower() != 'bearer':
        return False
    credential = credential.strip()
    if not credential:
        return False
    return hmac.compare_digest(credential.encode('utf-8'), str(token).encode('utf-8'))


def check_request(
    method: str,
    scheme: str,
    port: int,
    headers: Any,
    bearer_token: Optional[str] = None,
) -> Tuple[bool, str, str]:
    """Return ``(ok, code, message)`` for one `/api/` request."""
    host, header_port = parse_loopback_host(header_value(headers, 'Host'))
    if host is None or header_port != port:
        return False, 'host_not_allowed', 'Requests must use Formularly\'s loopback Host address and port'
    site = header_value(headers, 'Sec-Fetch-Site').strip().lower()
    if site and site not in ('same-origin', 'none'):
        return False, 'forbidden_origin', 'Cross-origin requests are not allowed; use Formularly\'s own page'
    origin = header_value(headers, 'Origin').strip()
    if origin and not _origin_allowed(origin, scheme, port):
        return False, 'forbidden_origin', 'Cross-origin requests are not allowed; use Formularly\'s own page'
    referer = header_value(headers, 'Referer').strip()
    if referer and not _referer_allowed(referer, scheme, port):
        return False, 'forbidden_origin', 'Cross-origin requests are not allowed; use Formularly\'s own page'
    if header_value(headers, CLIENT_HEADER).strip().lower() == CLIENT_VALUE or _bearer_ok(headers, bearer_token):
        return True, '', ''
    if origin or referer or site in ('same-origin', 'none'):
        return True, '', ''
    _ = method
    return False, 'forbidden_origin', (
        'Missing Origin: requests without same-origin browser headers must identify as a local client'
    )


def server_scheme(handler: Any) -> str:
    connection = getattr(handler, 'connection', None)
    try:
        if isinstance(connection, ssl.SSLSocket):
            return 'https'
    except Exception:
        pass
    return 'http'


def server_port(handler: Any) -> int:
    try:
        return int(handler.server.server_address[1])
    except Exception:
        return 0


def check_handler(handler: Any, method: str) -> Tuple[bool, str, str]:
    token = getattr(getattr(handler, 'server', None), 'handoff_token', None)
    return check_request(
        method,
        server_scheme(handler),
        server_port(handler),
        getattr(handler, 'headers', None),
        bearer_token=token if isinstance(token, str) else None,
    )


__all__ = [
    'CLIENT_HEADER', 'CLIENT_VALUE', 'header_value', 'parse_loopback_host',
    'allowed_origins', 'check_request', 'check_handler', 'server_scheme', 'server_port',
]


# The most of an unread request body that is read and dropped after a reply.
DISCARD_BODY_LIMIT = 1 << 20


def discard_unread_body(handler: Any, already_read: int = 0) -> None:
    """Read and drop the part of a request body that was not read.

    A reply (403, 404, ...) can be sent before the body is read. When the
    connection then closes with the body still waiting, Windows resets it and
    the client can lose the reply (error 10053). Reading the rest first lets
    the connection close normally. A larger body is not read; the connection
    is closed after the reply instead.
    """
    headers = getattr(handler, 'headers', None)
    try:
        length = int((headers.get('Content-Length') if headers is not None else None) or 0)
    except (TypeError, ValueError):
        return
    left = length - max(0, int(already_read or 0))
    if left <= 0:
        return
    if left > DISCARD_BODY_LIMIT:
        handler.close_connection = True
        return
    try:
        handler.rfile.read(left)
    except OSError:
        handler.close_connection = True
