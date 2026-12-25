"""MCP-compatible JSON-RPC 2.0 server for the handwriting/OCR input pipeline.

Transports
----------
* stdio - newline-delimited JSON-RPC *or* LSP-style ``Content-Length`` framing
  (auto-detected per message; responses use the same framing)
* HTTP  - ``POST /mcp`` (also ``/`` and ``/rpc``) with JSON-RPC 2.0 bodies,
  ``GET /health`` and ``GET /tools``

Methods
-------
``initialize``, ``notifications/initialized``, ``ping``, ``tools/list``,
``tools/call``.  Tools: ``handwriting_to_equation``, ``ocr_equation``,
``list_handwriting_providers``, ``normalize_equation_latex``.

Tool execution failures are returned as MCP ``CallToolResult`` objects with
``isError: true`` (per the MCP specification); protocol failures (malformed
JSON, unknown method/tool, invalid params) are JSON-RPC errors.
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, BinaryIO, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from . import __version__
from .errors import (InvalidInputError, MethodNotFoundError, PipelineError,
                     ProtocolError, ToolNotFoundError)
from .models import (PROTOCOL_VERSION, RecognitionRequest, safe_json_dumps)
from .pipeline import convert, list_providers, normalize_latex_tool, prepare_request
from .providers import ProviderRegistry

SERVER_NAME = "wysiwyg-handwriting-pipeline"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
MAX_STDIO_MESSAGE_BYTES = 16 * 1024 * 1024
MAX_HTTP_BODY_BYTES = 16 * 1024 * 1024

OPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "domain": {"type": "string", "enum": ["math", "chemistry"], "default": "math"},
        "provider": {"type": "string"},
        "allow_fallback": {"type": "boolean", "default": True},
        "max_alternatives": {"type": "integer", "minimum": 0, "maximum": 5, "default": 3},
        "return_ast": {"type": "boolean", "default": True},
        "min_confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "timeout_ms": {"type": "integer", "minimum": 1, "maximum": 120000},
        "repair": {"type": "boolean", "default": True},
        "strict_ast": {"type": "boolean", "default": False},
        "chem_subscripts": {"type": "boolean"},
        "fix_ocr_confusions": {"type": "boolean", "default": False},
        "hints": {"type": "array", "items": {"type": "string", "maxLength": 128}, "maxItems": 32},
        "language": {"type": "string", "minLength": 2, "maxLength": 16},
    },
    "additionalProperties": False,
}

_COMMON_RECOGNITION_PROPERTIES: Dict[str, Any] = {
    "input": {
        "description": (
            "Flexible input: stroke list/object, SVG markup, image data URL, "
            "base64 image, LaTeX/plain math text, or an object with keys "
            "strokes/image_base64/image_data_url/svg/latex/text/payload."
        ),
    },
    "input_type": {
        "type": "string",
        "enum": ["auto", "strokes", "image", "svg", "text", "latex"],
        "default": "auto",
    },
    "payload": {"description": "Raw payload when input_type is supplied explicitly."},
    "mime_type": {"type": "string", "description": "Image MIME type (e.g. image/png)."},
    "strokes": {
        "type": "array",
        "description": "Stroke list: [[[x,y],...], ...] or [{'points': [[x,y],...]}, ...].",
    },
    "image_base64": {"type": "string", "description": "Base64-encoded PNG/PNM/BMP image."},
    "image_data_url": {"type": "string", "description": "data:image/...;base64,... URL."},
    "svg": {"type": "string", "description": "SVG markup containing vector strokes/paths."},
    "latex": {"type": "string", "description": "LaTeX input (for text/latex input types)."},
    "text": {"type": "string", "description": "Plain/Unicode math text input."},
    "domain": {"type": "string", "enum": ["math", "chemistry"], "default": "math"},
    "provider": {"type": "string", "description": "Preferred provider name; falls back if allowed."},
    "allow_fallback": {"type": "boolean", "default": True},
    "max_alternatives": {"type": "integer", "minimum": 0, "maximum": 5, "default": 3},
    "return_ast": {"type": "boolean", "default": True},
    "min_confidence": {"type": "number", "minimum": 0, "maximum": 1},
    "timeout_ms": {"type": "integer", "minimum": 1, "maximum": 120000},
    "repair": {"type": "boolean", "default": True},
    "strict_ast": {"type": "boolean", "default": False},
    "chem_subscripts": {"type": "boolean"},
    "fix_ocr_confusions": {"type": "boolean", "default": False},
    "hints": {"type": "array", "items": {"type": "string", "maxLength": 128}, "maxItems": 32},
    "language": {"type": "string", "minLength": 2, "maxLength": 16},
    "options": OPTION_SCHEMA,
    "request_id": {"type": "string", "minLength": 1, "maxLength": 128},
}

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "handwriting_to_equation",
        "description": (
            "Convert handwritten strokes, an image, an SVG, or noisy OCR text into a "
            "validated, canonical LaTeX equation plus an OpenMath-style AST. Offline "
            "deterministic recognizer by default; pluggable subprocess/HTTP/fixture "
            "providers are tried first when configured. Returns ranked candidates with "
            "confidence, warnings and (optionally) alternatives."
        ),
        "inputSchema": {
            "type": "object",
            "properties": _COMMON_RECOGNITION_PROPERTIES,
            "additionalProperties": False,
        },
    },
    {
        "name": "ocr_equation",
        "description": (
            "Equation OCR: convert an image (base64 or data URL), SVG, or raster "
            "bitmap into a validated LaTeX equation. Applies lighting, skew and "
            "noise correction, selects the best line of a multi-line crop, and "
            "reports confidence, warnings and alternatives. Same result schema as "
            "handwriting_to_equation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                k: v for k, v in _COMMON_RECOGNITION_PROPERTIES.items()
                if k not in ("input_type", "payload")
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_handwriting_providers",
        "description": (
            "List registered handwriting/OCR providers with capabilities, "
            "availability, priority and the default fallback chain."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "normalize_equation_latex",
        "description": (
            "Normalise/repair noisy LaTeX or Unicode math (OCR output), validate it with "
            "the LaTeX parser, and return canonical LaTeX, AST, optional OpenMath and "
            "diagnostics."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "latex": {"type": "string", "minLength": 1},
                "repair": {"type": "boolean", "default": True},
                "fix_ocr_confusions": {"type": "boolean", "default": False},
                "include_openmath": {"type": "boolean", "default": True},
                "strict": {"type": "boolean", "default": False},
            },
            "required": ["latex"],
            "additionalProperties": False,
        },
    },
]


def _tool_result_error(error: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps({"error": error}, ensure_ascii=False)}],
        "structuredContent": {"error": error, "ok": False},
        "isError": True,
    }


def call_tool(name: str, arguments: Any, *, registry: Optional[ProviderRegistry] = None,
              env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Execute one MCP tool and return a CallToolResult dictionary."""
    if name not in {t["name"] for t in TOOL_DEFINITIONS}:
        raise ToolNotFoundError(f"unknown tool {name!r}",
                                details={"available": [t["name"] for t in TOOL_DEFINITIONS]})
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise InvalidInputError("tool arguments must be a JSON object")
    try:
        if name == "handwriting_to_equation":
            result = convert(arguments, registry=registry, env=env)
            return result.to_mcp_tool_result(include_ast=bool(
                result.best is not None and result.best.ast is not None))
        if name == "ocr_equation":
            args2 = dict(arguments)
            if "input" in args2 and "image_base64" not in args2 and \
                    "image_data_url" not in args2 and "svg" not in args2:
                val = args2["input"]
                if isinstance(val, str):
                    stripped = val.strip()
                    if stripped.startswith("<") and "<svg" in stripped[:2000].lower():
                        args2["svg"] = val
                    elif stripped.startswith("data:"):
                        args2["image_data_url"] = val
                    else:
                        args2["image_base64"] = val
                    del args2["input"]
            result = convert(args2, registry=registry, env=env)
            return result.to_mcp_tool_result(include_ast=bool(
                result.best is not None and result.best.ast is not None))
        if name == "list_handwriting_providers":
            unknown = sorted(set(arguments))
            if unknown:
                raise InvalidInputError(f"unknown argument(s): {', '.join(unknown)}")
            data = list_providers(registry=registry, env=env)
            return {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "structuredContent": data,
                "isError": False,
            }
        if name == "normalize_equation_latex":
            data = normalize_latex_tool(arguments)
            return {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "structuredContent": data,
                "isError": False,
            }
    except PipelineError as exc:
        return _tool_result_error(exc.to_dict())
    except Exception as exc:  # keep the server alive on unexpected failures
        return _tool_result_error({"code": "internal_error",
                                   "message": f"{type(exc).__name__}: {exc}"})
    raise ToolNotFoundError(f"unknown tool {name!r}")  # pragma: no cover


def _jsonrpc_error(msg_id: Any, code: int, message: str,
                   data: Optional[Any] = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


class McpDispatcher:
    """Stateless JSON-RPC 2.0 / MCP message dispatcher."""

    def __init__(self, *, registry: Optional[ProviderRegistry] = None,
                 env: Optional[Dict[str, str]] = None) -> None:
        self.registry = registry
        self.env = env
        self._lock = threading.Lock()

    def handle(self, message: Any) -> Optional[Any]:
        if isinstance(message, list):
            if not message:
                return _jsonrpc_error(None, -32600, "Invalid Request: empty batch")
            responses = []
            for item in message:
                resp = self._handle_one(item)
                if resp is not None:
                    responses.append(resp)
            return responses if responses else None
        return self._handle_one(message)

    def _handle_one(self, message: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(message, dict):
            return _jsonrpc_error(None, -32600, "Invalid Request: expected an object")
        has_id = "id" in message
        msg_id = message.get("id")
        if has_id and not (isinstance(msg_id, (str, int, float)) or msg_id is None):
            return _jsonrpc_error(None, -32600, "Invalid Request: bad id")
        if msg_id is None and has_id:
            # JSON-RPC allows null id but discourages it; treat as request.
            pass
        if message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(msg_id if has_id else None, -32600,
                                  "Invalid Request: jsonrpc must be '2.0'")
        method = message.get("method")
        if not isinstance(method, str) or not method:
            return _jsonrpc_error(msg_id if has_id else None, -32600,
                                  "Invalid Request: method must be a non-empty string")
        params = message.get("params")
        if params is not None and not isinstance(params, (dict, list)):
            return _jsonrpc_error(msg_id if has_id else None, -32602,
                                  "Invalid params: expected object or array")
        is_notification = not has_id

        try:
            result = self._dispatch(method, params)
        except PipelineError as exc:
            if is_notification:
                return None
            return _jsonrpc_error(msg_id, exc.jsonrpc_code, exc.message,
                                  exc.details or None)
        except Exception as exc:  # pragma: no cover - defensive
            if is_notification:
                return None
            return _jsonrpc_error(msg_id, -32603, f"Internal error: {type(exc).__name__}")
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _dispatch(self, method: str, params: Any) -> Any:
        if method == "initialize":
            p = params if isinstance(params, dict) else {}
            requested = p.get("protocolVersion")
            version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
            return {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
                "instructions": (
                    "Handwriting/OCR input pipeline: handwriting_to_equation, "
                    "ocr_equation, normalize_equation_latex, list_handwriting_providers. "
                    "Works offline; external providers are configured by the operator."
                ),
            }
        if method in ("notifications/initialized", "notifications/cancelled"):
            return {}
        if method == "ping":
            return {}
        if method == "logging/setLevel":
            return {}
        if method == "tools/list":
            if isinstance(params, dict) and params.get("cursor") not in (None, ""):
                raise InvalidInputError("unknown pagination cursor")
            return {"tools": TOOL_DEFINITIONS}
        if method == "tools/call":
            if not isinstance(params, dict):
                raise InvalidInputError("tools/call params must be an object")
            name = params.get("name")
            if not isinstance(name, str) or not name:
                raise InvalidInputError("tools/call requires a tool 'name'")
            arguments = params.get("arguments", {})
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                raise InvalidInputError("tools/call 'arguments' must be an object")
            return call_tool(name, arguments, registry=self.registry, env=self.env)
        raise MethodNotFoundError(f"method not found: {method}")


# ---------------------------------------------------------------------------
# Stdio transport
# ---------------------------------------------------------------------------

def _read_message(stream: BinaryIO) -> Optional[Tuple[bytes, str]]:
    """Read one JSON-RPC message; returns ``(raw_bytes, framing)`` or None on EOF."""
    while True:
        line = stream.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            continue
        lower = line.lower()
        if lower.startswith(b"content-length:"):
            try:
                length = int(line.split(b":", 1)[1].strip())
            except ValueError:
                return line, "content-length"
            # consume headers until blank line
            while True:
                hdr = stream.readline()
                if not hdr:
                    return None
                if hdr in (b"\r\n", b"\n"):
                    break
            if length < 0 or length > MAX_STDIO_MESSAGE_BYTES:
                return b"", "content-length"
            body = stream.read(length)
            return body, "content-length"
        return line, "line"


def _write_message(stream: BinaryIO, payload: Any, framing: str) -> None:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framing == "content-length":
        header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
        stream.write(header + body)
    else:
        stream.write(body + b"\n")
    stream.flush()


def serve_stdio(stdin: Optional[BinaryIO] = None, stdout: Optional[BinaryIO] = None,
                *, dispatcher: Optional[McpDispatcher] = None) -> None:
    """Serve JSON-RPC over stdio until EOF."""
    in_stream = stdin if stdin is not None else sys.stdin.buffer
    out_stream = stdout if stdout is not None else sys.stdout.buffer
    disp = dispatcher or McpDispatcher()
    while True:
        item = _read_message(in_stream)
        if item is None:
            break
        raw, framing = item
        out_framing = "content-length" if framing == "content-length" else "line"
        if not raw.strip():
            _write_message(out_stream, _jsonrpc_error(None, -32700, "Parse error"), out_framing)
            continue
        try:
            message = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            _write_message(out_stream, _jsonrpc_error(None, -32700, f"Parse error: {exc}"),
                           out_framing)
            continue
        response = disp.handle(message)
        if response is not None:
            _write_message(out_stream, response, out_framing)


# ---------------------------------------------------------------------------
# HTTP transport
# ---------------------------------------------------------------------------

class _McpHttpHandler(BaseHTTPRequestHandler):
    server_version = SERVER_NAME + "/" + __version__
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    # -- helpers ---------------------------------------------------------
    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, Mcp-Session-Id")
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self._cors_headers()
        self.end_headers()

    def _path(self) -> str:
        return urlsplit(self.path).path or "/"

    # -- verbs -----------------------------------------------------------
    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_empty(204)

    def do_GET(self) -> None:  # noqa: N802
        path = self._path()
        if path in ("/health", "/healthz", "/"):
            self._send_json(200, {
                "status": "ok",
                "name": SERVER_NAME,
                "version": __version__,
                "protocolVersion": PROTOCOL_VERSION,
                "tools": [t["name"] for t in TOOL_DEFINITIONS],
            })
            return
        if path == "/tools":
            self._send_json(200, {"tools": TOOL_DEFINITIONS})
            return
        self._send_json(404, _jsonrpc_error(None, -32601, f"not found: {path}"))

    def do_POST(self) -> None:  # noqa: N802
        path = self._path()
        if path not in ("/", "/mcp", "/rpc"):
            self._send_json(404, _jsonrpc_error(None, -32601, f"not found: {path}"))
            return
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type and content_type not in ("application/json", "application/json-rpc"):
            self._send_json(415, _jsonrpc_error(None, -32600,
                                                "Content-Type must be application/json"))
            return
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            self._send_json(411, _jsonrpc_error(None, -32600, "Content-Length required"))
            return
        try:
            length = int(length_header)
        except ValueError:
            self._send_json(400, _jsonrpc_error(None, -32600, "invalid Content-Length"))
            return
        if length < 0 or length > MAX_HTTP_BODY_BYTES:
            self._send_json(413, _jsonrpc_error(None, -32600,
                                                f"request body exceeds {MAX_HTTP_BODY_BYTES} bytes"))
            return
        body = self.rfile.read(length) if length else b""
        if not body.strip():
            self._send_json(400, _jsonrpc_error(None, -32700, "Parse error: empty body"))
            return
        try:
            message = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            self._send_json(400, _jsonrpc_error(None, -32700, f"Parse error: {exc}"))
            return
        dispatcher: McpDispatcher = self.server.dispatcher  # type: ignore[attr-defined]
        response = dispatcher.handle(message)
        if response is None:
            self._send_empty(202)
            return
        self._send_json(200, response)


class McpHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: Tuple[str, int],
                 dispatcher: Optional[McpDispatcher] = None,
                 verbose: bool = False) -> None:
        super().__init__(server_address, _McpHttpHandler)
        self.dispatcher = dispatcher or McpDispatcher()
        self.verbose = verbose


def make_http_server(host: str = "127.0.0.1", port: int = 8765,
                     *, dispatcher: Optional[McpDispatcher] = None,
                     verbose: bool = False) -> McpHttpServer:
    return McpHttpServer((host, port), dispatcher=dispatcher, verbose=verbose)


def main(argv: Optional[List[str]] = None) -> int:
    """Minimal entry point: serve stdio by default, HTTP with --http."""
    import argparse
    parser = argparse.ArgumentParser(prog="handwriting_pipeline.mcp_server")
    parser.add_argument("--http", action="store_true", help="serve HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if args.http:
        srv = make_http_server(args.host, args.port)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return 0
    serve_stdio()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
