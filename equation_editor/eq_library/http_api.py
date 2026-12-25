"""HTTP routes for the local equation library.

``LibraryHTTP.handle(handler, method, path, query)`` works with the existing
``equation_editor.server.EditorHandler`` request helpers (``_send``,
``_send_json``, ``_read_json``).  It returns ``True`` when the path belongs to
the library so the host handler can stop routing.

Endpoints (all under ``/api/library``):

``GET    /health``
``GET    /categories`` · ``GET /tags`` · ``GET /stats``
``GET    /equations?q=&category=&tag=&kind=&source=&sort=&order=&limit=&offset=&full=1``
``POST   /equations``
``GET    /equations/<id>[?rev=N]`` (ETag / If-None-Match)
``PUT    /equations/<id>`` (If-Match required, optional X-Lease-Token)
``DELETE /equations/<id>`` (If-Match required, optional X-Lease-Token)
``GET    /equations/<id>/history``
``POST   /equations/<id>/restore``
``GET    /equations/<id>/lease`` · ``POST /equations/<id>/lease``
``POST   /equations/<id>/lease/renew`` · ``DELETE /equations/<id>/lease``
``GET    /search?q=``
``POST   /previews`` · ``GET /previews?content_hash=&fmt=&params=`` · ``DELETE /previews``
``POST   /cache/prune``
"""
from __future__ import annotations

import base64
import binascii
import json
import urllib.parse
from typing import Any, Dict, Optional, Tuple

from .canonical import etags_match
from .errors import InvalidEquation, LibraryError, NotFound
from .previews import PreviewCache
from .store import LIBRARY_FORMAT, EquationLibrary

PREFIX = "/api/library"


def _truthy(value: Optional[str]) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _first(query: Dict[str, list], name: str, default: Optional[str] = None) -> Optional[str]:
    values = query.get(name)
    if not values:
        return default
    return values[0]


def _int_param(query: Dict[str, list], name: str, default: int) -> int:
    raw = _first(query, name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise InvalidEquation("Query parameter %s must be an integer" % name, code="invalid_query")


def _params_from_query(query: Dict[str, list]) -> Dict[str, Any]:
    raw = _first(query, "params")
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise InvalidEquation("Query parameter params is not valid JSON: %s" % exc, code="invalid_query")
    if not isinstance(value, dict):
        raise InvalidEquation("Query parameter params must be a JSON object", code="invalid_query")
    return value


class LibraryHTTP:
    def __init__(self, library: EquationLibrary, previews: Optional[PreviewCache] = None):
        self.library = library
        self.previews = previews or library.previews

    # -- response helpers -------------------------------------------------
    @staticmethod
    def _send_json(handler, status: int, obj: Any, headers: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        handler._send(status, body, "application/json; charset=utf-8", headers or {})

    def _error(self, handler, exc: LibraryError) -> None:
        self._send_json(handler, exc.status, exc.to_dict())

    @staticmethod
    def _body(handler) -> Any:
        try:
            return handler._read_json()
        except ValueError as exc:
            raise InvalidEquation(str(exc), code="invalid_json", status=400)

    @staticmethod
    def _header(handler, name: str) -> Optional[str]:
        headers = getattr(handler, "headers", None)
        if headers is None:
            return None
        value = headers.get(name)
        return value if value not in (None, "") else None

    def _control(self, handler, query: Dict[str, list], body: Any, name: str, header: str) -> Optional[str]:
        value = self._header(handler, header)
        if value is not None:
            return value
        query_value = _first(query, name)
        if query_value:
            return query_value
        if isinstance(body, dict) and body.get(name):
            return str(body[name])
        return None

    @staticmethod
    def _record_body(body: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Return ``(record, controls)`` from a POST/PUT body."""
        if not isinstance(body, dict):
            raise InvalidEquation("Equation body must be a JSON object")
        controls: Dict[str, Any] = {}
        inner = body.get("equation")
        if isinstance(inner, dict):
            for key in ("if_match", "lease"):
                if key in body:
                    controls[key] = body[key]
            record = dict(inner)
            if "id" in body and "id" not in record:
                record["id"] = body["id"]
            return record, controls
        record = dict(body)
        for key in ("if_match", "lease"):
            if key in record:
                controls[key] = record.pop(key)
        return record, controls

    # -- routing ----------------------------------------------------------
    def handle(self, handler, method: str, path: str, query: str = "") -> bool:
        if path != PREFIX and not path.startswith(PREFIX + "/"):
            return False
        from equation_editor import own_page
        allowed, code, message = own_page.check_handler(handler, method)
        if not allowed:
            self._send_json(handler, 403, {"ok": False, "code": code, "error": message})
            return True
        try:
            self._dispatch(handler, method.upper(), path, urllib.parse.parse_qs(query or "", keep_blank_values=True))
        except LibraryError as exc:
            self._error(handler, exc)
        except Exception as exc:  # noqa: BLE001 - report unexpected failures as JSON
            self._send_json(handler, 500, {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc), "code": "internal_error"})
        return True

    def _dispatch(self, handler, method: str, path: str, query: Dict[str, list]) -> None:
        rest = path[len(PREFIX) :]
        segments = [urllib.parse.unquote(part) for part in rest.strip("/").split("/") if part]

        if not segments or segments == ["health"]:
            if method != "GET":
                raise InvalidEquation("Method not allowed", code="method_not_allowed", status=405)
            listing = self.library.list(limit=0)
            self._send_json(
                handler,
                200,
                {
                    "ok": True,
                    "name": "Formularly equation library",
                    "format": LIBRARY_FORMAT,
                    "equations": listing["total"],
                },
            )
            return

        head = segments[0]
        if head == "categories" and len(segments) == 1 and method == "GET":
            self._send_json(handler, 200, {"ok": True, "categories": self.library.categories()})
            return
        if head == "tags" and len(segments) == 1 and method == "GET":
            self._send_json(handler, 200, {"ok": True, "tags": self.library.tags()})
            return
        if head == "stats" and len(segments) == 1 and method == "GET":
            self._send_json(handler, 200, {"ok": True, "library": self.library.stats()})
            return
        if head == "verify" and len(segments) == 1 and method == "GET":
            result = self.library.verify()
            self._send_json(handler, 200 if result["ok"] else 409, result)
            return
        if head == "search" and len(segments) == 1:
            if method != "GET":
                raise InvalidEquation("Method not allowed", code="method_not_allowed", status=405)
            q = _first(query, "q", "") or ""
            result = self.library.search(
                q,
                limit=_int_param(query, "limit", 50),
                offset=_int_param(query, "offset", 0),
                full=_truthy(_first(query, "full")),
            )
            payload = {"ok": True}
            payload.update(result)
            self._send_json(handler, 200, payload)
            return
        if head == "equations":
            self._equations(handler, method, segments[1:], query)
            return
        if head == "blobs" and len(segments) == 2 and method == "GET":
            digest = segments[1]
            data = self.library.get_blob(digest)
            if data is None:
                raise NotFound("Content-addressed snapshot not found", code="not_found")
            hex_digest = digest[len("sha256:") :] if digest.startswith("sha256:") else digest
            handler._send(
                200,
                data,
                "application/json; charset=utf-8",
                {"ETag": '"%s"' % hex_digest.lower()},
            )
            return
        if head == "previews":
            self._previews(handler, method, query)
            return
        if head == "cache" and len(segments) == 2:
            self._cache(handler, method, segments[1], query)
            return
        raise NotFound("Unknown library endpoint: /%s" % "/".join(segments), code="not_found")

    def _equations(self, handler, method: str, tail: list, query: Dict[str, list]) -> None:
        if not tail:
            if method == "GET":
                result = self.library.list(
                    q=_first(query, "q"),
                    category=_first(query, "category"),
                    tag=_first(query, "tag"),
                    kind=_first(query, "kind"),
                    source=_first(query, "source"),
                    sort=_first(query, "sort", "updated") or "updated",
                    order=_first(query, "order"),
                    limit=_int_param(query, "limit", 50),
                    offset=_int_param(query, "offset", 0),
                    full=_truthy(_first(query, "full")),
                )
                payload = {"ok": True}
                payload.update(result)
                self._send_json(handler, 200, payload)
                return
            if method == "POST":
                body = self._body(handler)
                record, _controls = self._record_body(body)
                snapshot = self.library.create(record)
                etag = snapshot["etag"]
                self._send_json(
                    handler,
                    201,
                    {"ok": True, "equation": snapshot, "etag": etag},
                    {
                        "ETag": etag,
                        "Location": "%s/equations/%s" % (PREFIX, urllib.parse.quote(snapshot["id"])),
                    },
                )
                return
            raise InvalidEquation("Method not allowed", code="method_not_allowed", status=405)

        eq_id = tail[0]
        if len(tail) == 1:
            self._equation_item(handler, method, eq_id, query)
            return
        action = tail[1]
        if action == "history" and len(tail) == 2 and method == "GET":
            revisions = self.library.history(eq_id)
            self._send_json(handler, 200, {"ok": True, "id": eq_id, "revisions": revisions})
            return
        if action == "verify" and len(tail) == 2 and method == "GET":
            result = self.library.verify(eq_id)
            self._send_json(handler, 200 if result["ok"] else 409, result)
            return
        if action == "restore" and len(tail) == 2 and method == "POST":
            body = self._body(handler)
            if not isinstance(body, dict):
                raise InvalidEquation("Restore body must be a JSON object")
            if "rev" not in body:
                raise InvalidEquation("Restore body needs a rev number", code="invalid_query")
            try:
                rev_number = int(body["rev"])
            except (TypeError, ValueError):
                raise InvalidEquation("Restore rev must be an integer", code="invalid_query")
            if_match = self._control(handler, query, body, "if_match", "If-Match")
            lease = self._control(handler, query, body, "lease", "X-Lease-Token")
            snapshot = self.library.restore(eq_id, rev_number, if_match=if_match, lease=lease)
            self._send_json(handler, 200, {"ok": True, "equation": snapshot, "etag": snapshot["etag"]}, {"ETag": snapshot["etag"]})
            return
        if action == "lease":
            self._lease(handler, method, eq_id, tail[2:], query)
            return
        raise NotFound("Unknown equation endpoint: /equations/%s/%s" % (eq_id, "/".join(tail[1:])))

    def _equation_item(self, handler, method: str, eq_id: str, query: Dict[str, list]) -> None:
        if method == "GET":
            rev_raw = _first(query, "rev")
            rev = _int_param(query, "rev", 0) if rev_raw not in (None, "") else None
            snapshot = self.library.get(eq_id, rev)
            etag = snapshot["etag"]
            if_match_none = self._header(handler, "If-None-Match")
            if etag_match_header(if_match_none, etag):
                handler._send(304, b"", "application/json; charset=utf-8", {"ETag": etag})
                return
            self._send_json(handler, 200, {"ok": True, "equation": snapshot, "etag": etag}, {"ETag": etag})
            return
        if method == "PUT":
            body = self._body(handler)
            record, controls = self._record_body(body)
            if_match = self._control(handler, query, body, "if_match", "If-Match")
            lease = self._control(handler, query, body, "lease", "X-Lease-Token")
            snapshot = self.library.put(eq_id, record, if_match=if_match, lease=lease)
            self._send_json(handler, 200, {"ok": True, "equation": snapshot, "etag": snapshot["etag"]}, {"ETag": snapshot["etag"]})
            return
        if method == "DELETE":
            body = {}
            if_match = self._control(handler, query, body, "if_match", "If-Match")
            lease = self._control(handler, query, body, "lease", "X-Lease-Token")
            result = self.library.delete(eq_id, if_match=if_match, lease=lease)
            self._send_json(handler, 200, result)
            return
        raise InvalidEquation("Method not allowed", code="method_not_allowed", status=405)

    def _lease(self, handler, method: str, eq_id: str, tail: list, query: Dict[str, list]) -> None:
        if not tail:
            if method == "GET":
                status = self.library.lease_status(eq_id)
                status["ok"] = True
                self._send_json(handler, 200, status)
                return
            if method == "POST":
                body = self._body(handler)
                if not isinstance(body, dict):
                    raise InvalidEquation("Lease body must be a JSON object")
                owner = body.get("owner")
                ttl = body.get("ttl", 300)
                lease = self.library.acquire_lease(eq_id, owner, ttl)
                self._send_json(handler, 200, {"ok": True, "lease": lease, "token": lease["token"]})
                return
            if method == "DELETE":
                token = self._header(handler, "X-Lease-Token") or _first(query, "token")
                owner = _first(query, "owner")
                result = self.library.release_lease(eq_id, token=token, owner=owner)
                result["ok"] = True
                self._send_json(handler, 200, result)
                return
            raise InvalidEquation("Method not allowed", code="method_not_allowed", status=405)
        if tail == ["renew"] and method == "POST":
            body = self._body(handler)
            if not isinstance(body, dict):
                raise InvalidEquation("Lease body must be a JSON object")
            token = self._header(handler, "X-Lease-Token") or body.get("token") or _first(query, "token")
            ttl = body.get("ttl")
            lease = self.library.renew_lease(eq_id, token, ttl)
            self._send_json(handler, 200, {"ok": True, "lease": lease, "token": lease["token"]})
            return
        raise NotFound("Unknown lease endpoint")

    def _previews(self, handler, method: str, query: Dict[str, list]) -> None:
        if method == "GET":
            content_hash = _first(query, "content_hash")
            fmt = _first(query, "fmt")
            if not content_hash or not fmt:
                raise InvalidEquation("content_hash and fmt are required", code="invalid_query")
            params = _params_from_query(query)
            found = self.previews.get_with_info(content_hash, fmt, params)
            if found is None:
                raise NotFound("Preview not cached", code="not_found")
            data, info = found
            handler._send(
                200,
                data,
                info["content_type"],
                {"ETag": '"%s"' % info["sha256"], "X-Content-SHA256": info["sha256"]},
            )
            return
        if method == "POST":
            body = self._body(handler)
            if not isinstance(body, dict):
                raise InvalidEquation("Preview body must be a JSON object")
            content_hash = body.get("content_hash")
            fmt = body.get("fmt")
            if not content_hash or not fmt:
                raise InvalidEquation("content_hash and fmt are required")
            encoded = body.get("data_base64")
            if not isinstance(encoded, str):
                raise InvalidEquation("data_base64 must be a base64 string")
            try:
                data = base64.b64decode(encoded.encode("ascii"), validate=True)
            except (ValueError, binascii.Error) as exc:
                raise InvalidEquation("Invalid base64 preview data: %s" % exc)
            try:
                info = self.previews.put(content_hash, fmt, data, params=body.get("params") or {})
            except ValueError as exc:
                raise InvalidEquation(str(exc))
            info["ok"] = True
            self._send_json(handler, 201, info)
            return
        if method == "DELETE":
            content_hash = _first(query, "content_hash")
            fmt = _first(query, "fmt")
            if not content_hash or not fmt:
                raise InvalidEquation("content_hash and fmt are required", code="invalid_query")
            params = _params_from_query(query)
            deleted = self.previews.delete(content_hash, fmt, params)
            self._send_json(handler, 200, {"ok": True, "deleted": deleted})
            return
        raise InvalidEquation("Method not allowed", code="method_not_allowed", status=405)

    def _cache(self, handler, method: str, action: str, query: Dict[str, list]) -> None:
        if action == "stats" and method == "GET":
            payload = {"ok": True}
            payload.update(self.previews.stats())
            self._send_json(handler, 200, payload)
            return
        if action == "prune" and method == "POST":
            body = self._body(handler)
            if not isinstance(body, dict):
                raise InvalidEquation("Prune body must be a JSON object")
            max_bytes = body.get("max_bytes")
            max_age = body.get("max_age")
            result = self.previews.prune(
                max_bytes=None if max_bytes is None else int(max_bytes),
                max_age=None if max_age is None else float(max_age),
            )
            result["ok"] = True
            self._send_json(handler, 200, result)
            return
        raise NotFound("Unknown cache endpoint")


def etag_match_header(header_value: Optional[str], current: str) -> bool:
    if header_value is None:
        return False
    return etags_match(header_value, current)


def make_library_handler(api: LibraryHTTP, base_class=None):
    """Build a request handler class that serves library routes then falls back."""
    if base_class is None:
        from equation_editor.server import EditorHandler as base_class  # type: ignore

    class LibraryEditorHandler(base_class):
        library_api = api

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if self.library_api.handle(self, "GET", parsed.path, parsed.query):
                return
            return super().do_GET()

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if self.library_api.handle(self, "POST", parsed.path, parsed.query):
                return
            return super().do_POST()

        def do_PUT(self):
            parsed = urllib.parse.urlparse(self.path)
            if self.library_api.handle(self, "PUT", parsed.path, parsed.query):
                return
            self.send_error(501, "Unsupported method (%r)" % self.command)

        def do_DELETE(self):
            parsed = urllib.parse.urlparse(self.path)
            if self.library_api.handle(self, "DELETE", parsed.path, parsed.query):
                return
            self.send_error(501, "Unsupported method (%r)" % self.command)

    return LibraryEditorHandler


def make_library_server(
    library_or_api,
    host: str = "127.0.0.1",
    port: int = 0,
    *,
    quiet: bool = True,
    server_class=None,
):
    """Create a ``ThreadingHTTPServer`` serving the app plus library routes."""
    from http.server import ThreadingHTTPServer

    api = library_or_api if isinstance(library_or_api, LibraryHTTP) else LibraryHTTP(library_or_api)
    handler_cls = make_library_handler(api)
    if server_class is None:
        class _Server(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        server_class = _Server
    server = server_class((host, port), handler_cls)
    server.quiet = quiet
    server.library_api = api
    return server


__all__ = ["LibraryHTTP", "make_library_handler", "make_library_server", "PREFIX"]
