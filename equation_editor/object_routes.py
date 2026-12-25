"""HTTP routes for Formularly equation objects.

``ObjectRoutesMixin`` adds JSON endpoints under ``/api/objects/`` to the
local Formularly server handler:

    GET  /api/objects                 capability + payload schema summary
    GET  /api/objects/settings        persisted object settings
    POST /api/objects/settings        patch settings (validated, warnings)
    POST /api/objects/parse           parse/normalise an object payload
    POST /api/objects/build           build a new object from an AST
    POST /api/objects/update          update an object (revision/hash rules)
    POST /api/objects/duplicate       copy an object under a fresh id
    POST /api/objects/convert-to-word AST/object -> Word OMML (confirmed)
    POST /api/objects/verify          structural and hash verification

Wire it into ``EditorHandler`` by inheriting from the mixin and calling
``self.try_object_route("GET")`` / ``self.try_object_route("POST")`` at the
start of ``do_GET`` / ``do_POST``.
"""
from __future__ import annotations

import urllib.parse
from typing import Any, Dict, Optional

from . import equation_object as eo

OBJECT_API_PREFIX = "/api/objects"


class ObjectRoutesMixin:
    """Mixin for an ``EditorHandler``-compatible request handler."""

    object_settings_store: Optional[eo.ObjectSettingsStore] = None

    # -- store plumbing -----------------------------------------------------

    def object_settings(self) -> eo.ObjectSettingsStore:
        store = getattr(self.server, "object_settings", None)
        if store is None:
            store = self.object_settings_store or eo.ObjectSettingsStore(path=None)
            try:
                self.server.object_settings = store
            except Exception:  # noqa: BLE001
                self.object_settings_store = store
        return store

    # -- response helpers ---------------------------------------------------

    def _object_error(self, http_status: int, code: str, message: str, **extra: Any) -> None:
        payload: Dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
        payload.update(extra)
        self._send_json(http_status, payload)

    def _object_read_body(self) -> Optional[Dict[str, Any]]:
        try:
            body = self._read_json()
        except Exception as exc:  # noqa: BLE001
            self._object_error(400, "invalid-json", str(exc))
            return None
        if not isinstance(body, dict):
            self._object_error(400, "invalid-body", "Request body must be a JSON object")
            return None
        return body

    # -- routing ------------------------------------------------------------

    def try_object_route(self, method: str) -> bool:
        """Handle an /api/objects request; return False when the path is not ours."""
        parsed = urllib.parse.urlparse(getattr(self, "path", ""))
        path = parsed.path.rstrip("/") or "/"
        if not (path == OBJECT_API_PREFIX or path.startswith(OBJECT_API_PREFIX + "/")):
            return False
        verb = method.upper()
        if verb in ("GET", "HEAD"):
            return self._object_get(path)
        if verb == "POST":
            return self._object_post(path)
        self._object_error(405, "method-not-allowed", f"{verb} is not supported for {path}")
        return True

    def _object_get(self, path: str) -> bool:
        if path in (OBJECT_API_PREFIX, f"{OBJECT_API_PREFIX}/info"):
            self._send_json(200, {
                "ok": True,
                "schema": eo.SCHEMA,
                "version": eo.PAYLOAD_VERSION,
                "mime": eo.EQUATION_MIME,
                "svg_metadata_id": eo.SVG_METADATA_ID,
                "settings": eo.DEFAULT_OBJECT_SETTINGS,
                "routes": [
                    "GET /api/objects/settings",
                    "POST /api/objects/settings",
                    "POST /api/objects/parse",
                    "POST /api/objects/build",
                    "POST /api/objects/update",
                    "POST /api/objects/duplicate",
                    "POST /api/objects/convert-to-word",
                    "POST /api/objects/verify",
                ],
            })
            return True
        if path == f"{OBJECT_API_PREFIX}/settings":
            store = self.object_settings()
            self._send_json(200, {"ok": True, "settings": store.get(), "warnings": list(store.warnings)})
            return True
        self._object_error(404, "not-found", f"No equation object route for {path}")
        return True

    def _object_post(self, path: str) -> bool:
        if path == f"{OBJECT_API_PREFIX}/settings":
            body = self._object_read_body()
            if body is None:
                return True
            patch = body.get("settings") if isinstance(body.get("settings"), dict) else body
            store = self.object_settings()
            settings = store.save(patch)
            self._send_json(200, {"ok": True, "settings": settings, "warnings": list(store.warnings)})
            return True

        if path == f"{OBJECT_API_PREFIX}/parse":
            body = self._object_read_body()
            if body is None:
                return True
            payload = body.get("payload", body.get("object", body.get("text")))
            if payload is None:
                self._object_error(400, "missing-payload", "Body needs a payload, object or text field")
                return True
            try:
                obj = eo.parse_equation_object(
                    payload,
                    assign_missing_id=bool(body.get("assignMissingId", False)),
                )
            except eo.EquationObjectError as exc:
                self._object_error(400, exc.code, exc.message, details=exc.details)
                return True
            self._send_json(200, {"ok": True, "object": obj, "summary": eo.describe_equation_object(obj)})
            return True

        if path == f"{OBJECT_API_PREFIX}/build":
            body = self._object_read_body()
            if body is None:
                return True
            if "ast" not in body:
                self._object_error(400, "missing-ast", "Body needs an ast field")
                return True
            try:
                obj = eo.build_equation_object(
                    body["ast"],
                    id=body.get("id"),
                    rev=body.get("rev", 1),
                    kind=body.get("kind"),
                    style=body.get("style"),
                    numbering=body.get("numbering"),
                    source=body.get("source") or "editor",
                    latex=body.get("latex"),
                    metadata=body.get("metadata"),
                    extra=body.get("extra"),
                    title=body.get("title"),
                    description=body.get("description"),
                    alt=body.get("alt"),
                    font_size=body.get("fontSize", body.get("font_size")),
                    color=body.get("color"),
                    assets=body.get("assets"),
                    created=body.get("created"),
                    updated=body.get("updated"),
                    now=body.get("now"),
                    render=body.get("render") if isinstance(body.get("render"), dict) else None,
                )
            except eo.EquationObjectError as exc:
                self._object_error(400, exc.code, exc.message, details=exc.details)
                return True
            self._send_json(200, {"ok": True, "object": obj, "summary": eo.describe_equation_object(obj)})
            return True

        if path == f"{OBJECT_API_PREFIX}/update":
            body = self._object_read_body()
            if body is None:
                return True
            if "object" not in body:
                self._object_error(400, "missing-object", "Body needs an object field")
                return True
            if "ast" not in body:
                self._object_error(400, "missing-ast", "Body needs an ast field")
                return True
            kwargs: Dict[str, Any] = {}
            for key in ("kind", "style", "source", "extra", "now", "assets", "latex",
                        "metadata", "title", "description", "alt", "numbering", "render"):
                if key in body:
                    kwargs[key] = body[key]
            if body.get("force") is True:
                kwargs["force"] = True
            try:
                result = eo.update_equation_object(body["object"], body["ast"], **kwargs)
            except eo.EquationObjectError as exc:
                self._object_error(400, exc.code, exc.message, details=exc.details)
                return True
            self._send_json(200, {"ok": True, **result})
            return True

        if path == f"{OBJECT_API_PREFIX}/duplicate":
            body = self._object_read_body()
            if body is None:
                return True
            if "object" not in body:
                self._object_error(400, "missing-object", "Body needs an object field")
                return True
            try:
                obj = eo.duplicate_equation_object(
                    body["object"], id=body.get("id"), now=body.get("now"),
                    host=body.get("host"), source=body.get("source"),
                )
            except eo.EquationObjectError as exc:
                self._object_error(400, exc.code, exc.message, details=exc.details)
                return True
            self._send_json(200, {"ok": True, "object": obj})
            return True

        if path == f"{OBJECT_API_PREFIX}/convert-to-word":
            body = self._object_read_body()
            if body is None:
                return True
            store = self.object_settings()
            settings = store.get()
            confirmed = body.get("confirmed") is True
            if settings.get("confirmConvertToWord", True) and not confirmed:
                self._object_error(
                    409,
                    "confirm-required",
                    "Convert to Word equation is optional. Send confirmed: true to proceed.",
                    confirmRequired=True,
                )
                return True
            source = body.get("object") if "object" in body else body.get("ast")
            if source is None:
                self._object_error(400, "missing-object", "Body needs an object or ast field")
                return True
            try:
                converted = eo.to_word_omml(
                    source,
                    display=body.get("display") if "display" in body else None,
                    wrap=body.get("wrap", True) is not False,
                )
            except eo.EquationObjectError as exc:
                self._object_error(400, exc.code, exc.message, details=exc.details)
                return True
            self._send_json(200, {"ok": True, **converted})
            return True

        if path == f"{OBJECT_API_PREFIX}/verify":
            body = self._object_read_body()
            if body is None:
                return True
            payload = body.get("object", body.get("payload"))
            if payload is None:
                self._object_error(400, "missing-object", "Body needs an object field")
                return True
            result = eo.verify_equation_object(payload)
            self._send_json(200, result)
            return True

        self._object_error(404, "not-found", f"No equation object route for {path}")
        return True


def attach_equation_object_routes(server: Any, settings_path: Optional[Any] = None) -> eo.ObjectSettingsStore:
    """Attach an :class:`ObjectSettingsStore` to a server instance."""
    store = eo.ObjectSettingsStore(path=settings_path)
    server.object_settings = store
    return store


__all__ = ["OBJECT_API_PREFIX", "ObjectRoutesMixin", "attach_equation_object_routes"]
