"""Local automation service behind the Word integration.

The service turns a lossless equation payload into ready-to-insert files for a
Word host (SVG original + PNG fallback, both carrying the payload; a
``customXml`` part; a Flat OPC package) and recovers payloads from a selection.
It runs inside the existing local Formularly server or on its own::

    python -m formularly_word serve --port 8000

Everything uses only the standard library except the optional call into
``equation_editor.eqrender`` for drawing.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from . import flatopc as F
from . import payload as P
from . import protocol as PR
from . import rendering as RND

__version__ = "0.4.1.0"


class ServiceError(RuntimeError):
    """A request could not be completed; the text is shown to the user."""


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace")
    return str(value)


def _b64decode(value: Any) -> Optional[bytes]:
    if not value:
        return None
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    text = str(value).strip()
    if text.startswith("data:") and "," in text:
        text = text.split(",", 1)[1]
    try:
        return base64.b64decode(text, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise ServiceError(f"invalid base64 image data: {exc}") from exc


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._")
    return cleaned or "item"


def default_omml_converter(payload: P.EquationPayload, display: bool) -> str:
    """Convert through the editor's LaTeX-to-OMML emitter.

    The result is a WordprocessingML paragraph fragment holding the native
    equation, suitable for an explicit Convert to Word equation action.
    """
    latex = (payload.latex or "").strip()
    if not latex:
        raise ServiceError("the equation has no LaTeX source to convert")
    try:
        from lxml import etree  # type: ignore
        from equation_editor.eqbridge.latex_simple import latex_to_omml  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise ServiceError("native equation conversion is unavailable: " + str(exc)) from exc
    try:
        element = latex_to_omml(latex, display=bool(display))
        inner = etree.tostring(element, encoding="unicode")
    except Exception as exc:  # noqa: BLE001
        raise ServiceError(f"conversion to a native Word equation failed: {exc}") from exc
    # Reuse the conventional m: prefix declared on the wrapper paragraph.
    inner = re.sub(r'\s+xmlns:ns\d+="[^"]*"', "", inner)
    inner = re.sub(r"(</?|\s)ns\d+:", r"\1m:", inner)
    W = F.W
    M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:p xmlns:w="{W}" xmlns:m="{M}">{inner}</w:p>'
    )


class AutomationService:
    """File-backed implementation of the Word automation actions."""

    def __init__(
        self,
        root: Path | str,
        *,
        renderer: Optional[RND.Renderer] = None,
        omml_converter: Optional[Callable[[P.EquationPayload, bool], str]] = None,
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.renderer = renderer or RND.render_with_eqrender
        self.omml_converter = omml_converter or default_omml_converter
        self._lock = threading.Lock()

    # -- session folders ----------------------------------------------------
    def new_session_dir(self, prefix: str = "req") -> Path:
        name = f"{prefix}-{uuid.uuid4().hex[:12]}"
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _write(self, directory: Path, name: str, data: Any) -> str:
        target = directory / name
        if isinstance(data, (bytes, bytearray)):
            target.write_bytes(bytes(data))
        else:
            target.write_text(str(data), encoding="utf-8", newline="\n")
        return str(target.resolve())

    # -- render + embed -----------------------------------------------------
    def _resolve_asset(
        self,
        payload: P.EquationPayload,
        *,
        display: bool,
        options: Mapping[str, Any],
    ) -> Tuple[bytes, Optional[bytes], P.Metrics]:
        font_size = float(options.get("font_size_pt") or 12.0)
        dpi = int(options.get("dpi") or 600)
        color = str(options.get("color") or "#000000")
        svg_b64 = options.get("svg_b64")
        png_b64 = options.get("png_b64")
        if svg_b64 or png_b64:
            svg = _b64decode(svg_b64) if svg_b64 else b""
            png = _b64decode(png_b64) if png_b64 else None
            if not svg and not png:
                raise ServiceError("supplied image data is empty")
            raw_metrics = options.get("metrics") or (
                payload.metrics.to_dict() if payload.metrics is not None else None
            )
            if not raw_metrics:
                raise ServiceError("metrics are required when pictures are supplied directly")
            try:
                metrics = P.Metrics.from_dict(raw_metrics)
            except P.PayloadError as exc:
                raise ServiceError(str(exc)) from exc
            if not svg:
                # The vector original is the sharp picture Word should keep;
                # when only a raster is supplied the SVG slot stays empty.
                svg = b""
            return svg, png, metrics
        try:
            rendered = self.renderer(
                payload,
                display=display,
                font_size_pt=font_size,
                dpi=dpi,
                color=color,
            )
        except RND.RenderUnavailable as exc:
            raise ServiceError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise ServiceError(f"rendering failed: {exc}") from exc
        svg = bytes(rendered.svg or b"")
        png = bytes(rendered.png) if rendered.png else None
        if not svg and not png:
            raise ServiceError("renderer returned no picture data")
        try:
            metrics = P.Metrics(
                width_pt=float(rendered.width_pt),
                height_pt=float(rendered.height_pt),
                baseline_pt=float(rendered.baseline_pt or 0.0),
                font_size_pt=float(rendered.font_size_pt or font_size),
                dpi=int(rendered.dpi or dpi),
            )
        except P.PayloadError as exc:
            raise ServiceError(f"renderer metrics are invalid: {exc}") from exc
        if not payload.language and rendered.alt:
            payload.language = rendered.alt
        return svg, png, metrics

    # -- actions ------------------------------------------------------------
    def prepare(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        action = str(body.get("action") or "")
        if action not in PR.PREPARE_ACTIONS:
            raise ServiceError(f"unsupported prepare action: {action!r}")
        options = dict(body.get("options") or {})
        try:
            payload = P.payload_from_any(body.get("payload"))
        except P.PayloadError as exc:
            raise ServiceError(str(exc)) from exc
        inline = action == "insert-inline"
        display = not inline
        numbered = bool(options.get("numbered", action == "insert-numbered")) if display else False
        svg, png, metrics = self._resolve_asset(payload, display=display, options=options)
        payload.display = display
        payload.host = str(options.get("host") or "word")
        payload.metrics = metrics
        if options.get("alt_text"):
            payload.language = str(options["alt_text"])
        # Recompute the content hash and keep the revision the caller supplied.
        payload.sha256 = payload.computed_sha256()
        session = self.new_session_dir(action)
        if png is not None:
            png = P.embed_png_payload(png, payload)
        if svg:
            svg = P.embed_svg_payload(svg, payload)
        files: Dict[str, str] = {}
        if svg:
            files["svg"] = self._write(session, "equation.svg", svg)
        if png is not None:
            files["png"] = self._write(session, "equation.png", png)
        files["meta_xml"] = self._write(session, "meta.xml", P.build_meta_xml(payload))
        files["payload_json"] = self._write(session, "payload.json", payload.to_json())
        alt = P.build_alt_text(payload)
        files["alt_text"] = alt
        include_flatopc = body.get("include_flatopc", True)
        if include_flatopc and png is not None:
            flat = F.build_flat_opc(
                payload,
                png=png,
                svg=svg or None,
                inline=inline,
                numbered=numbered,
                embed_payload=False,
            )
            files["flatopc"] = self._write(session, "equation.flatopc.xml", flat)
        manifest: Dict[str, Any] = {
            "ok": True,
            "action": action,
            "id": payload.id,
            "rev": payload.rev,
            "inline": inline,
            "display": display,
            "numbered": numbered,
            "alt_text": alt,
            "session_dir": str(session.resolve()),
            "width_pt": round(metrics.width_pt, 4),
            "height_pt": round(metrics.height_pt, 4),
            "baseline_pt": round(metrics.baseline_pt, 4),
            "position_half_points": 0 if display else metrics.position_half_points,
            "width_emu": metrics.width_emu,
            "height_emu": metrics.height_emu,
        }
        manifest.update(files)
        return manifest

    def resolve_selection(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        alt_text = _as_text(body.get("alt_text"))
        custom_xml = _as_text(body.get("custom_xml"))
        word_openxml = _as_text(body.get("word_openxml"))
        if not custom_xml and body.get("custom_xml_path"):
            custom_xml = Path(str(body["custom_xml_path"])).read_text(encoding="utf-8", errors="replace")
        if not word_openxml and body.get("word_openxml_path"):
            word_openxml = Path(str(body["word_openxml_path"])).read_text(encoding="utf-8", errors="replace")
        eq_id = _as_text(body.get("eq_id")) or None
        ref = P.parse_alt_text(alt_text)
        if not eq_id and ref is not None:
            eq_id = ref.id
        payload: Optional[P.EquationPayload] = None
        # 1. Direct payload (used by the editor panel and by tests).
        if body.get("payload"):
            try:
                payload = P.payload_from_any(body["payload"])
            except P.PayloadError:
                payload = None
        # 2. customXml part content.
        if payload is None and custom_xml.strip():
            try:
                payload = P.parse_meta_xml(custom_xml, eq_id=eq_id)
            except P.PayloadError:
                payload = None
        # 3. Picture bytes inside Range.WordOpenXML.
        if payload is None and word_openxml.strip():
            try:
                flat = F.parse_flat_opc(word_openxml)
            except P.PayloadError as exc:
                raise ServiceError(f"WordOpenXML cannot be read: {exc}") from exc
            pictures = F.extract_pictures(flat)
            for pic in pictures:
                found = pic.recovered_payload()
                if found is not None and (not eq_id or found.id == eq_id):
                    payload = found
                    break
            if payload is None:
                for pic in pictures:
                    found = pic.recovered_payload()
                    if found is not None:
                        payload = found
                        break
        # 4. Self-contained token in the alternative text.
        if payload is None and alt_text:
            token = P.find_payload_token(alt_text)
            if token:
                try:
                    payload = P.decode_payload_token(token)
                except P.PayloadError:
                    payload = None
        if payload is None:
            raise ServiceError(
                "the selection carries no Formularly payload "
                "(customXml part, picture metadata or payload token)"
            )
        payload.host = str(body.get("host") or payload.host or "word")
        session = self.new_session_dir("resolve")
        manifest: Dict[str, Any] = {
            "ok": True,
            "action": "resolve-selection",
            "id": payload.id,
            "rev": payload.rev,
            "inline": not payload.display,
            "display": payload.display,
            "alt_text": P.build_alt_text(payload),
            "meta_xml": self._write(session, "meta.xml", P.build_meta_xml(payload)),
            "payload_json": self._write(session, "payload.json", payload.to_json()),
            "session_dir": str(session.resolve()),
        }
        if payload.metrics is not None:
            manifest.update(
                {
                    "width_pt": round(payload.metrics.width_pt, 4),
                    "height_pt": round(payload.metrics.height_pt, 4),
                    "baseline_pt": round(payload.metrics.baseline_pt, 4),
                    "position_half_points": 0 if payload.display else payload.metrics.position_half_points,
                    "width_emu": payload.metrics.width_emu,
                    "height_emu": payload.metrics.height_emu,
                }
            )
        return manifest

    def to_omml(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        try:
            payload = P.payload_from_any(body.get("payload"))
        except P.PayloadError as exc:
            raise ServiceError(str(exc)) from exc
        display = bool(body.get("display", payload.display))
        converter = self.omml_converter
        if converter is None:
            raise ServiceError("native equation conversion is not configured")
        try:
            fragment = converter(payload, display)
        except ServiceError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ServiceError(f"conversion to a native Word equation failed: {exc}") from exc
        text = _as_text(fragment).strip()
        if not text:
            raise ServiceError("converter returned no XML")
        try:
            F.ET.fromstring(re.sub(r"<\?xml[^>]*\?>", "", text, count=1).encode("utf-8"))
        except F.ET.ParseError as exc:
            raise ServiceError(f"converter returned malformed XML: {exc}") from exc
        if not re.search(r"oMath", text):
            raise ServiceError("converter output holds no OMML equation")
        session = self.new_session_dir("omml")
        return {
            "ok": True,
            "action": "to-omml",
            "id": payload.id,
            "rev": payload.rev,
            "display": display,
            "inline": not display,
            "omml": self._write(session, "equation.omml.xml", text),
            "session_dir": str(session.resolve()),
        }

    # -- staging queue ------------------------------------------------------
    def _stage_path(self, host: str, slot: str) -> Path:
        folder = self.root / "staged"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{_safe_name(host)}__{_safe_name(slot)}.json"

    def stage(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        try:
            payload = P.payload_from_any(body.get("payload"))
        except P.PayloadError as exc:
            raise ServiceError(str(exc)) from exc
        host = str(body.get("host") or "word")
        slot = str(body.get("slot") or "default")
        path = self._stage_path(host, slot)
        with self._lock:
            path.write_text(payload.to_json(), encoding="utf-8", newline="\n")
        return {
            "ok": True,
            "action": "stage",
            "id": payload.id,
            "rev": payload.rev,
            "slot": slot,
            "host": host,
        }

    def take(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        host = str(body.get("host") or "word")
        slot = str(body.get("slot") or "default")
        path = self._stage_path(host, slot)
        with self._lock:
            if not path.exists():
                raise ServiceError(f"no staged equation for {host}/{slot}")
            text = path.read_text(encoding="utf-8")
            path.unlink()
        try:
            payload = P.EquationPayload.from_json(text)
        except P.PayloadError as exc:
            raise ServiceError(f"staged equation is damaged: {exc}") from exc
        session = self.new_session_dir("take")
        manifest = {
            "ok": True,
            "action": "take",
            "id": payload.id,
            "rev": payload.rev,
            "inline": not payload.display,
            "display": payload.display,
            "alt_text": P.build_alt_text(payload),
            "meta_xml": self._write(session, "meta.xml", P.build_meta_xml(payload)),
            "payload_json": self._write(session, "payload.json", payload.to_json()),
            "session_dir": str(session.resolve()),
        }
        if payload.metrics is not None:
            manifest.update(
                {
                    "width_pt": round(payload.metrics.width_pt, 4),
                    "height_pt": round(payload.metrics.height_pt, 4),
                    "baseline_pt": round(payload.metrics.baseline_pt, 4),
                    "position_half_points": 0 if payload.display else payload.metrics.position_half_points,
                    "width_emu": payload.metrics.width_emu,
                    "height_emu": payload.metrics.height_emu,
                }
            )
        return manifest

    # -- dispatch -----------------------------------------------------------
    def dispatch(self, endpoint: str, body: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        body = dict(body or {})
        action = str(body.get("action") or endpoint)
        name = str(endpoint or "").strip().lower().replace("-", "_")
        if name in ("insert_inline", "insert_display", "insert_numbered", "prepare"):
            name = "prepare"
        if name in ("resolve_selection", "resolve"):
            name = "resolve"
        try:
            if name == "health":
                return {
                    "ok": True,
                    "protocol": PR.PROTOCOL,
                    "service": "formularly-word-automation",
                    "version": __version__,
                    "actions": ["health", "prepare", "resolve-selection", "to-omml", "stage", "take"],
                }
            if name == "prepare":
                return self.prepare(body)
            if name == "resolve":
                return self.resolve_selection(body)
            if name == "to_omml":
                return self.to_omml(body)
            if name == "stage":
                return self.stage(body)
            if name == "take":
                return self.take(body)
            raise ServiceError(f"unknown endpoint: {endpoint!r}")
        except ServiceError as exc:
            return {"ok": False, "action": action, "error": str(exc)}
        except PR.ProtocolError as exc:
            return {"ok": False, "action": action, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - never crash the host request
            return {"ok": False, "action": action, "error": f"internal error: {exc}"}


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

_ENDPOINT_BY_PATH = {path: name for name, path in PR.ENDPOINTS.items()}


class AutomationHandler(BaseHTTPRequestHandler):
    server_version = "FormularlyWord/" + __version__

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return

    @property
    def service(self) -> AutomationService:
        return self.server.service  # type: ignore[attr-defined]

    def _send(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _respond(self, result: Mapping[str, Any], wants_json: bool) -> None:
        if wants_json:
            data = json.dumps(result, ensure_ascii=False, sort_keys=True).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", data)
        else:
            data = PR.encode_manifest(result).encode("utf-8")
            self._send(200, "text/plain; charset=utf-8", data)

    def _own_page_blocked(self, method: str) -> bool:
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/automation/"):
            return False
        from equation_editor import own_page
        allowed, code, message = own_page.check_handler(self, method)
        if allowed:
            return False
        data = json.dumps({"ok": False, "code": code, "error": message}, ensure_ascii=False).encode("utf-8")
        self._send(403, "application/json; charset=utf-8", data)
        own_page.discard_unread_body(self)
        return True

    def do_GET(self) -> None:  # noqa: N802
        if self._own_page_blocked("GET"):
            return
        path = self.path.split("?", 1)[0]
        if path in ("/api/automation/health", "/health"):
            result = self.service.dispatch("health", {})
            wants_json = "format=json" in self.path
            self._respond(result, wants_json)
            return
        self._send(404, "text/plain; charset=utf-8", b"not found")

    def do_POST(self) -> None:  # noqa: N802
        if self._own_page_blocked("POST"):
            return
        path, _, query = self.path.partition("?")
        endpoint = _ENDPOINT_BY_PATH.get(path)
        if endpoint is None:
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        wants_json = "format=json" in query
        try:
            body = json.loads(raw.decode("utf-8")) if raw.strip() else {}
            if not isinstance(body, dict):
                raise ValueError("request body must be a JSON object")
        except Exception as exc:  # noqa: BLE001
            self._respond({"ok": False, "error": f"invalid JSON request: {exc}"}, wants_json)
            return
        if body.get("response_format") == "json":
            wants_json = True
        result = self.service.dispatch(endpoint, body)
        self._respond(result, wants_json)


class AutomationHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: Tuple[str, int], service: AutomationService):
        super().__init__(address, AutomationHandler)
        self.service = service


def make_automation_server(
    host: str = "127.0.0.1",
    port: int = 0,
    *,
    root: Optional[Path | str] = None,
    service: Optional[AutomationService] = None,
) -> AutomationHTTPServer:
    """Create a threaded HTTP server exposing the automation endpoints."""
    if service is None:
        base = Path(root) if root is not None else Path(tempfile.mkdtemp(prefix="formularly-word-"))
        service = AutomationService(base)
    return AutomationHTTPServer((host, int(port)), service)
