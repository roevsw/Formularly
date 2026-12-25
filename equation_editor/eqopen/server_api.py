"""Local HTTP API for opening Formularly equations.

Routes (all under ``/api/open/``):

===================================  ==================================================
``POST /api/open/request``           Mint a signed token for an equation and return its
                                     ``formularly://`` and web URLs.
``POST /api/open/launch``            Mint a token, forward it to a running Formularly
                                     instance over single-instance IPC, or leave it
                                     pending and return the web URL to open.
``POST /api/open/consume``           Exchange a token for the equation payload and make
                                     it the active equation (single use).
``GET  /api/open/resolve?token=...`` Inspect a token without consuming it.
``GET  /api/open/active``            The equation currently loaded in the editor.
``POST /api/open/active``            Report the equation the editor just loaded.
``GET  /api/open/mode``              ``panel`` or ``window`` opening mode.
``POST /api/open/mode``              Persist the opening mode.
``GET  /api/open/pending``           Opens recorded while the app was closed.
``POST /api/open/pending/take``      Return and clear the pending list.
``POST /api/open/pending/clear``     Clear the pending list.
``POST /api/open/cancel``            Cancel a pending request by token.
``GET  /api/open/health``            Service status.
===================================  ==================================================

The module plugs into the existing local server without editing request
handling: ``install(EditorHandler, api)`` wraps the class's ``do_GET`` /
``do_POST`` / ``do_OPTIONS`` once, and ``make_open_server(api)`` provides a
standalone server for tests and headless setups.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Mapping, Optional

from . import __version__
from .broker import BrokerError, OpenBroker
from .instance import InstanceError, InstanceTimeout, send_to_instance
from .links import is_loopback_host
from .settings import SettingsError, SettingsStore

API_PREFIX = "/api/open/"
MAX_BODY_BYTES = 2 * 1024 * 1024


def parse_query(path: str) -> tuple[str, Dict[str, str]]:
    parts = urllib.parse.urlsplit(path)
    query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
    flat = {key: values[-1] for key, values in query.items() if values}
    return parts.path, flat


def _origin_matches(origin: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
        if re.match(regex, origin):
            return True
    return False


class OpenApi:
    """Route logic, independent of the HTTP server class it is attached to."""

    def __init__(self, broker: Optional[OpenBroker] = None, *,
                 settings_store: Optional[SettingsStore] = None,
                 launcher: Optional[Callable[[Dict[str, Any]], Any]] = None,
                 on_open: Optional[Callable[[Dict[str, Any]], Any]] = None):
        self.broker = broker or OpenBroker()
        self.settings_store = settings_store or self.broker.settings_store
        self.launcher = launcher
        self.on_open = on_open
        self._listener: Optional[Callable[[Dict[str, Any]], Any]] = None

    # -- origin / host checks ---------------------------------------------
    def request_allowed(self, headers: Mapping[str, str], client_host: Optional[str] = None) -> tuple[bool, str]:
        if client_host is not None and not is_loopback_host(client_host):
            return False, "Requests are accepted from the local machine only"
        settings = self.settings_store.load()
        host_header = ""
        for key, value in headers.items():
            if key.lower() == "host":
                host_header = value
                break
        if host_header:
            hostname = host_header.split("]", 1)[0].lstrip("[") if host_header.startswith("[") else host_header.split(":", 1)[0]
            if not (is_loopback_host(hostname) or hostname == settings.host):
                return False, "Host header is not a local Formularly address"
        origin = ""
        for key, value in headers.items():
            if key.lower() == "origin":
                origin = value.strip()
                break
        if origin:
            if not _origin_matches(origin, settings.allowed_origins):
                return False, "Origin is not allowed to call the local service"
        return True, ""

    # -- handlers ----------------------------------------------------------
    def handle(self, method: str, path: str, body: Optional[Mapping[str, Any]] = None) -> tuple[int, Dict[str, Any]]:
        route, query = parse_query(path)
        name = route[len(API_PREFIX):].strip("/")
        data: Mapping[str, Any] = body if isinstance(body, Mapping) else {}
        try:
            if name == "health" and method == "GET":
                active = self.broker.active()
                pending = self.broker.file_pending()
                return 200, {
                    "ok": True, "service": "eqopen", "version": __version__,
                    "openMode": active.get("openMode"), "active": active.get("active"),
                    "pending": len(pending),
                }
            if name == "request" and method == "POST":
                return 200, self.broker.request_open(**self._request_fields(data))
            if name == "consume" and method == "POST":
                token = self._require_token(data.get("token"))
                result = self.broker.consume(token, expect_equation_id=data.get("equationId"))
                if callable(self.on_open):
                    try:
                        self.on_open(result)
                    except Exception:
                        pass  # notification only; the token is already consumed
                return 200, result
            if name == "resolve" and method in ("GET", "POST"):
                token = self._require_token(data.get("token") if method == "POST" else query.get("token"))
                return 200, self.broker.resolve(token)
            if name == "active" and method == "GET":
                return 200, self.broker.active()
            if name == "active" and method == "POST":
                if data.get("clear"):
                    return 200, self.broker.clear_active()
                eq_id = data.get("equationId") or data.get("id")
                return 200, self.broker.set_active(
                    equation_id=eq_id, document=data.get("document") or data.get("doc"),
                    rev=self._optional_int(data.get("rev")), mode=data.get("mode"),
                    window_id=data.get("windowId"),
                )
            if name == "mode" and method == "GET":
                return 200, self.broker.get_mode()
            if name == "mode" and method == "POST":
                return 200, self.broker.set_mode(str(data.get("mode", "")))
            if name == "pending" and method == "GET":
                return 200, {"ok": True, "pending": self.broker.file_pending()}
            if name == "pending/take" and method == "POST":
                return 200, {"ok": True, "taken": self.broker.take_file_pending()}
            if name == "pending/clear" and method == "POST":
                return 200, {"ok": True, "cleared": self.broker.clear_file_pending()}
            if name == "cancel" and method == "POST":
                token = self._require_token(data.get("token"))
                return 200, self.broker.cancel(token)
            if name == "launch" and method == "POST":
                return 200, self._launch(data)
            return 404, {"ok": False, "error": "Unknown open endpoint", "code": "not_found"}
        except BrokerError as exc:
            return exc.status, {"ok": False, "error": exc.message, "code": exc.code}
        except SettingsError as exc:
            return 500, {"ok": False, "error": str(exc), "code": "settings_error"}
        except InstanceError as exc:
            return 503, {"ok": False, "error": str(exc), "code": "instance_error"}

    def _launch(self, data: Mapping[str, Any]) -> Dict[str, Any]:
        fields = self._request_fields(data)
        fields["persist"] = True
        minted = self.broker.request_open(**fields)
        forwarded: Optional[Dict[str, Any]] = None
        try:
            reuse = self.settings_store.load().reuse_instance
        except SettingsError as exc:
            raise BrokerError("settings_error", str(exc), 500) from exc
        if reuse:
            try:
                forwarded = send_to_instance({"action": "open", "token": minted["token"],
                                              "excludeWindow": bool(data.get("excludeWindow", False))})
            except InstanceTimeout as exc:
                raise BrokerError("instance_timeout", str(exc), 504) from exc
            except InstanceError:
                forwarded = None
        if forwarded and forwarded.get("ok"):
            try:
                self.broker.pending_store.remove_token(minted["token"])
            except Exception:
                pass
            return {
                "ok": True, "launched": False, "via": "instance",
                "focused": bool(forwarded.get("focused", True)),
                "equationId": minted["equationId"], "document": minted["document"],
                "rev": minted["rev"], "mode": minted["mode"],
                "url": minted["url"], "webUrl": minted["webUrl"], "token": minted["token"],
            }
        launched = False
        if callable(self.launcher):
            try:
                self.launcher(minted)
                launched = True
            except Exception as exc:  # report instead of pretending it opened
                raise BrokerError("launch_failed", f"Could not start Formularly: {exc}", 502) from exc
        return {
            "ok": True, "launched": launched,
            "via": "launcher" if launched else "pending",
            "focused": False,
            "equationId": minted["equationId"], "document": minted["document"],
            "rev": minted["rev"], "mode": minted["mode"],
            "url": minted["url"], "webUrl": minted["webUrl"], "token": minted["token"],
        }

    @staticmethod
    def _optional_int(value: Any) -> Optional[int]:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise BrokerError("invalid_field", "Revision must be an integer", 400)
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise BrokerError("invalid_field", "Revision must be an integer", 400) from exc

    @staticmethod
    def _require_token(value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            raise BrokerError("missing_token", "A token is required", 400)
        return value.strip()

    @staticmethod
    def _request_fields(data: Mapping[str, Any]) -> Dict[str, Any]:
        eq_id = data.get("equationId") or data.get("id")
        if not eq_id:
            raise BrokerError("missing_equation_id", "equationId is required", 400)
        document = data.get("document") if "document" in data else data.get("doc")
        rev = data.get("rev")
        if isinstance(rev, str) and rev.strip().isdigit():
            rev = int(rev.strip())
        return {
            "equation_id": eq_id,
            "document": document,
            "rev": rev,
            "mode": data.get("mode"),
            "host": data.get("host") or "web",
            "action": data.get("action") or "open",
            "source": data.get("source") or "api",
            "payload": data.get("payload"),
            "ttl": data.get("ttl"),
            "web_base": data.get("webBase") or data.get("web_base"),
        }


# -- HTTP glue -------------------------------------------------------------

def _write_json(handler, status: int, obj: Mapping[str, Any], headers: Optional[Dict[str, str]] = None) -> None:
    body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Cache-Control", "no-store")
    for key, value in (headers or {}).items():
        handler.send_header(key, value)
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass


def _cors_headers(handler, api: OpenApi) -> Dict[str, str]:
    origin = ""
    for key, value in handler.headers.items():
        if key.lower() == "origin":
            origin = value.strip()
            break
    if not origin:
        return {}
    settings = api.settings_store.load()
    if not _origin_matches(origin, settings.allowed_origins):
        return {}
    return {
        "Access-Control-Allow-Origin": origin,
        "Vary": "Origin",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, X-Formularly-Client",
        "Access-Control-Max-Age": "600",
    }


def _read_json_body(handler) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        return None, "Invalid Content-Length"
    if length > MAX_BODY_BYTES:
        return None, "Request body is too large"
    if length == 0:
        return {}, None
    raw = handler.rfile.read(length)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        return None, f"Invalid JSON body: {exc}"
    if not isinstance(data, dict):
        return None, "Request body must be a JSON object"
    return data, None


def dispatch_http(handler, method: str, api: OpenApi) -> None:
    """Handle one ``/api/open/*`` request on an arbitrary BaseHTTPRequestHandler."""
    client_host = handler.client_address[0] if getattr(handler, "client_address", None) else None
    cors = _cors_headers(handler, api)
    allowed, reason = api.request_allowed(handler.headers, client_host)
    if not allowed:
        _write_json(handler, 403, {"ok": False, "error": reason, "code": "forbidden"}, cors)
        return
    if method == "OPTIONS":
        if cors:
            handler.send_response(204)
            for key, value in cors.items():
                handler.send_header(key, value)
            handler.send_header("Content-Length", "0")
            handler.end_headers()
        else:
            _write_json(handler, 403, {"ok": False, "error": "Origin is not allowed", "code": "origin_not_allowed"})
        return
    body: Optional[Dict[str, Any]] = {}
    if method == "POST":
        body, error = _read_json_body(handler)
        if error is not None:
            _write_json(handler, 400, {"ok": False, "error": error, "code": "bad_request"}, cors)
            return
    status, payload = api.handle(method, handler.path, body)
    _write_json(handler, status, payload, cors)


def _is_open_path(path: str) -> bool:
    return urllib.parse.urlsplit(path).path.startswith(API_PREFIX)


def api_for(handler_cls: type) -> OpenApi:
    """Return the OpenApi attached to ``handler_cls``, creating the default once."""
    api = getattr(handler_cls, "_eqopen_api", None)
    if api is None:
        api = OpenApi()
        handler_cls._eqopen_api = api
    return api


def install(handler_cls: type, api: Optional[OpenApi] = None) -> type:
    """Attach the ``/api/open/*`` routes to an existing request handler class.

    Idempotent: calling it twice keeps the first wrapper and only replaces the
    attached :class:`OpenApi` when one is given.
    """
    if getattr(handler_cls, "_eqopen_installed", False):
        if api is not None:
            handler_cls._eqopen_api = api
        return handler_cls
    original_get = getattr(handler_cls, "do_GET", None)
    original_post = getattr(handler_cls, "do_POST", None)
    original_options = getattr(handler_cls, "do_OPTIONS", None)

    def _not_found(self):  # type: ignore[no-untyped-def]
        _write_json(self, 404, {"ok": False, "error": "Not found", "code": "not_found"})

    def do_GET(self):  # type: ignore[no-untyped-def]
        if _is_open_path(self.path):
            return dispatch_http(self, "GET", api_for(handler_cls))
        if original_get is None:
            return self._not_found()
        return original_get(self)

    def do_POST(self):  # type: ignore[no-untyped-def]
        if _is_open_path(self.path):
            return dispatch_http(self, "POST", api_for(handler_cls))
        if original_post is None:
            return self._not_found()
        return original_post(self)

    def do_OPTIONS(self):  # type: ignore[no-untyped-def]
        if _is_open_path(self.path):
            return dispatch_http(self, "OPTIONS", api_for(handler_cls))
        if original_options is not None:
            return original_options(self)
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    handler_cls.do_GET = do_GET
    handler_cls.do_POST = do_POST
    handler_cls.do_OPTIONS = do_OPTIONS
    handler_cls._eqopen_api = api
    handler_cls._eqopen_installed = True
    return handler_cls


def instance_handler(broker: OpenBroker, *, focus: Optional[Callable[[Dict[str, Any]], Any]] = None,
                     on_shutdown: Optional[Callable[[], Any]] = None) -> Callable[[Dict[str, Any]], Dict[str, Any]]:
    """Build the request handler for :class:`eqopen.instance.InstanceServer`.

    ``focus`` is called with the open result so the desktop shell can raise
    its panel or window; ``on_shutdown`` lets ``eqopen instance stop`` ask the
    application to exit.
    """
    def handler(request: Dict[str, Any]) -> Dict[str, Any]:
        action = request.get("action")
        if action == "shutdown":
            if callable(on_shutdown):
                on_shutdown()
            return {"ok": True, "stopping": True}
        return broker.handle_instance_request(request, focus=focus)

    return handler


def start_instance_server(broker: OpenBroker, *, focus: Optional[Callable[[Dict[str, Any]], Any]] = None,
                          on_shutdown: Optional[Callable[[], Any]] = None, **kwargs: Any):
    """Start the single-instance listener wired to ``broker``."""
    from .instance import InstanceServer

    return InstanceServer(instance_handler(broker, focus=focus, on_shutdown=on_shutdown), **kwargs).start()


class OpenApiHandler(BaseHTTPRequestHandler):
    """Minimal standalone handler exposing only the open endpoints."""

    server_version = f"FormularlyOpen/{__version__}"

    def _api(self) -> OpenApi:
        return self.server.eqopen_api  # type: ignore[attr-defined]

    def do_GET(self):  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if not path.startswith(API_PREFIX) and path not in ("/api/health", "/health"):
            _write_json(self, 404, {"ok": False, "error": "Not found", "code": "not_found"})
            return
        if path in ("/api/health", "/health"):
            api = self._api()
            status, payload = api.handle("GET", API_PREFIX + "health", {})
            _write_json(self, status, payload, _cors_headers(self, api))
            return
        dispatch_http(self, "GET", self._api())

    def do_POST(self):  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if not path.startswith(API_PREFIX):
            _write_json(self, 404, {"ok": False, "error": "Not found", "code": "not_found"})
            return
        dispatch_http(self, "POST", self._api())

    def do_OPTIONS(self):  # noqa: N802
        dispatch_http(self, "OPTIONS", self._api())

    def log_message(self, fmt, *args):  # noqa: A003
        if getattr(self.server, "quiet", True):
            return
        sys.stderr.write("[eqopen] " + (fmt % args) + "\n")


def make_open_server(api: Optional[OpenApi] = None, host: str = "127.0.0.1", port: int = 0,
                     *, quiet: bool = True) -> ThreadingHTTPServer:
    """Create (do not start) a standalone server for the open endpoints."""
    attached = api or OpenApi()

    class ReusableServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    server = ReusableServer((host, port), OpenApiHandler)
    server.eqopen_api = attached  # type: ignore[attr-defined]
    server.quiet = quiet  # type: ignore[attr-defined]
    return server
