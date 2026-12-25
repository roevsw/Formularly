"""MCP tool adapter for ``graph_equation`` (JSON Schema + handler + stdio).

The adapter is dependency-free and follows the Model Context Protocol's
JSON-RPC 2.0 conventions:

* ``tools/list`` returns the ``graph_equation`` tool definition with a JSON
  Schema (draft 2020-12) for its inputs.
* ``tools/call`` returns an MCP ``CallToolResult``:
  ``{"content": [...], "structuredContent": {...}, "isError": false}``.
  SVG is returned as an embedded ``resource`` block (``image/svg+xml``) and
  PNG as an ``image`` block (base64 ``image/png``); a JSON text block carries
  the structured summary for clients that do not read ``structuredContent``.
* Parameter-validation failures become JSON-RPC ``-32602`` errors in the
  dispatcher, while execution failures inside the handler are returned as an
  ``isError: true`` tool result (matching MCP guidance).

``serve_stdio`` speaks newline-delimited JSON-RPC over stdin/stdout and also
understands ``Content-Length`` framing for older clients.  It is intended both
as a standalone single-tool server and as a drop-in handler module for a
larger multi-tool server (import :func:`handle_graph_equation` and
:data:`GRAPH_EQUATION_TOOL`).
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import threading
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, IO

from .errors import EqGraphError, ValidationError
from .render import GraphOptions, graph_equation, parse_options

SERVER_NAME = "eqgraph"
SERVER_VERSION = "0.4.1.0"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

GRAPH_EQUATION_TOOL: dict[str, Any] = {
    "name": "graph_equation",
    "description": (
        "Graph a math or chemistry-style equation offline and deterministically. "
        "Accepts explicit functions (y = f(x) or bare f(x)), implicit relations "
        "(x^2 + y^2 = 25), polar curves (r = 1 + cos(theta)), parametric pairs "
        "(x = cos(t), y = sin(t)), and LaTeX-lite input. Returns a publication-quality "
        "SVG and/or PNG image plus structured numeric analysis (roots, extrema, "
        "intersections, asymptotes, definite integral) and viewport metadata. "
        "Pure standard-library implementation: no network, no SymPy, no matplotlib."
    ),
    "inputSchema": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["equation"],
        "properties": {
            "equation": {
                "description": (
                    "Equation or expression string, a list of them for multiple "
                    "series, or a structured curve object "
                    "({type:'parametric', x:'cos(t)', y:'sin(t)'} or "
                    "{type:'polar', r:'1+cos(theta)'}). Separate multiple curves "
                    "with a newline or ';' when passing a single string."
                ),
                "oneOf": [
                    {"type": "string", "minLength": 1, "maxLength": 4000},
                    {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 12,
                        "items": {
                            "oneOf": [
                                {"type": "string", "minLength": 1, "maxLength": 4000},
                                {"type": "object"},
                            ]
                        },
                    },
                    {"type": "object"},
                ],
            },
            "equation_type": {
                "type": "string",
                "enum": ["auto", "explicit", "implicit", "parametric", "polar"],
                "default": "auto",
                "description": "Curve family; 'auto' infers it from the equation.",
            },
            "variable": {
                "type": "string",
                "pattern": "^[A-Za-z][A-Za-z0-9_]*$",
                "default": "x",
                "description": "Independent variable for explicit expressions.",
            },
            "x_min": {"type": "number", "description": "Left viewport bound (must be paired with x_max)."},
            "x_max": {"type": "number", "description": "Right viewport bound (must be paired with x_min)."},
            "y_min": {"type": "number", "description": "Bottom viewport bound (must be paired with y_max)."},
            "y_max": {"type": "number", "description": "Top viewport bound (must be paired with y_min)."},
            "t_min": {"type": "number", "description": "Parameter/angle lower bound for parametric and polar curves."},
            "t_max": {"type": "number", "description": "Parameter/angle upper bound for parametric and polar curves."},
            "width": {
                "type": "integer", "minimum": 64, "maximum": 4096, "default": 640,
                "description": "Image width in pixels.",
            },
            "height": {
                "type": "integer", "minimum": 64, "maximum": 4096, "default": 480,
                "description": "Image height in pixels.",
            },
            "format": {
                "type": "string", "enum": ["svg", "png", "both"], "default": "svg",
                "description": "Output format(s) to return as MCP content blocks.",
            },
            "title": {
                "type": ["string", "null"], "maxLength": 200,
                "description": "Optional chart title rendered above the plot.",
            },
            "x_label": {
                "type": ["string", "null"], "maxLength": 200, "default": "x",
                "description": "Horizontal axis label; null or empty string hides it.",
            },
            "y_label": {
                "type": ["string", "null"], "maxLength": 200, "default": "y",
                "description": "Vertical axis label; null or empty string hides it.",
            },
            "theme": {
                "type": "string", "enum": ["light", "dark"], "default": "light",
                "description": "Colour theme.",
            },
            "show_grid": {
                "type": "boolean", "default": True,
                "description": "Draw major grid lines at tick positions.",
            },
            "show_minor_grid": {
                "type": "boolean", "default": True,
                "description": "Draw minor grid lines (5 subdivisions per major step).",
            },
            "show_features": {
                "type": "boolean", "default": False,
                "description": "Overlay roots, extrema, intersections and asymptotes.",
            },
            "show_legend": {
                "type": ["boolean", "null"], "default": None,
                "description": "Legend visibility; null = auto (on for multiple series).",
            },
            "include_samples": {
                "type": "boolean", "default": False,
                "description": "Include sampled polylines in structuredContent.",
            },
            "samples": {
                "type": "integer", "minimum": 16, "maximum": 4096, "default": None,
                "description": "Base sampling density (intervals).",
            },
            "implicit_resolution": {
                "type": "integer", "minimum": 16, "maximum": 601, "default": 161,
                "description": "Marching-squares grid resolution along x for implicit curves.",
            },
            "equal_aspect": {
                "type": ["boolean", "null"], "default": None,
                "description": "Force equal data units per pixel; null = auto for implicit/polar/parametric.",
            },
            "analyze": {
                "type": "boolean", "default": True,
                "description": "Compute roots/extrema/integral/asymptote metadata.",
            },
        },
    },
    "annotations": {
        "title": "Graph Equation",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
}


def _tool_error(message: str, code: str = "tool_error", details: dict | None = None) -> dict:
    payload: dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
    if details:
        payload["error"]["details"] = details
    text = json.dumps(payload, indent=2, sort_keys=True)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
        "isError": True,
    }


# --------------------------------------------------------------------------
# Content-addressed artifact cache (makes eqgraph:// resource URIs readable)
# --------------------------------------------------------------------------
_CACHE_LOCK = threading.Lock()
_ARTIFACT_CACHE: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
_MAX_CACHE_ENTRIES = 32


def _cache_put(uri: str, entry: dict[str, Any]) -> None:
    with _CACHE_LOCK:
        _ARTIFACT_CACHE[uri] = entry
        _ARTIFACT_CACHE.move_to_end(uri)
        while len(_ARTIFACT_CACHE) > _MAX_CACHE_ENTRIES:
            _ARTIFACT_CACHE.popitem(last=False)


def _cache_get(uri: str) -> dict[str, Any] | None:
    with _CACHE_LOCK:
        entry = _ARTIFACT_CACHE.get(uri)
        if entry is not None:
            _ARTIFACT_CACHE.move_to_end(uri)
        return entry


def cached_resources() -> list[dict[str, Any]]:
    """List artifacts currently cached by this process (most recent first)."""
    with _CACHE_LOCK:
        items = list(_ARTIFACT_CACHE.items())
    out = []
    for uri, entry in reversed(items):
        out.append({
            "uri": uri,
            "name": entry["name"],
            "description": entry.get("description", ""),
            "mimeType": entry["mimeType"],
        })
    return out


def _summary_for_text(metadata: dict) -> dict:
    """Compact summary for the text content block (drops sample arrays)."""
    summary = dict(metadata)
    summary["series"] = [
        {k: v for k, v in s.items() if k != "sample_segments"}
        for s in metadata.get("series", [])
    ]
    return summary


def handle_graph_equation(arguments: dict[str, Any], *,
                          raise_on_invalid: bool = False) -> dict[str, Any]:
    """Execute the ``graph_equation`` MCP tool.

    Returns an MCP ``CallToolResult`` dictionary.  With
    ``raise_on_invalid=True``, validation errors are raised as
    :class:`ValidationError` so a transport can emit JSON-RPC ``-32602``.
    """
    try:
        options = parse_options(arguments)
    except ValidationError as exc:
        if raise_on_invalid:
            raise
        return _tool_error(str(exc), code=exc.code, details={"position": exc.position} if exc.position else None)
    except EqGraphError as exc:
        if raise_on_invalid:
            raise
        return _tool_error(str(exc), code=exc.code)

    try:
        result = graph_equation(options)
    except EqGraphError as exc:
        return _tool_error(str(exc), code=exc.code)
    except ValueError as exc:
        return _tool_error(str(exc), code="invalid_value")
    except MemoryError:
        return _tool_error("out of memory while rendering graph", code="resource_exhausted")
    except Exception as exc:  # pragma: no cover - defensive barrier
        return _tool_error(f"internal rendering error: {type(exc).__name__}: {exc}", code="internal_error")

    meta = result.metadata
    content: list[dict[str, Any]] = []
    structured: dict[str, Any] = {
        "ok": True,
        "tool": "graph_equation",
        "tool_version": SERVER_VERSION,
        "metadata": meta,
        "artifacts": {},
    }

    if result.svg is not None:
        digest = hashlib.sha256(result.svg.encode("utf-8")).hexdigest()[:16]
        uri = f"eqgraph://graph/{digest}.svg"
        structured["artifacts"]["svg"] = {
            "uri": uri,
            "mimeType": "image/svg+xml",
            "chars": len(result.svg),
            "sha256": hashlib.sha256(result.svg.encode("utf-8")).hexdigest(),
        }
        _cache_put(uri, {
            "name": "graph.svg",
            "description": "SVG graph rendered by eqgraph",
            "mimeType": "image/svg+xml",
            "text": result.svg,
        })
        content.append({
            "type": "resource",
            "resource": {
                "uri": uri,
                "mimeType": "image/svg+xml",
                "text": result.svg,
            },
        })
    if result.png is not None:
        b64 = base64.b64encode(result.png).decode("ascii")
        png_sha = hashlib.sha256(result.png).hexdigest()
        structured["artifacts"]["png"] = {
            "uri": f"eqgraph://graph/{png_sha[:16]}.png",
            "mimeType": "image/png",
            "bytes": len(result.png),
            "base64_chars": len(b64),
            "sha256": png_sha,
        }
        _cache_put(f"eqgraph://graph/{structured['artifacts']['png']['sha256'][:16]}.png", {
            "name": "graph.png",
            "description": "PNG graph rendered by eqgraph",
            "mimeType": "image/png",
            "blob": b64,
        })
        content.append({
            "type": "image",
            "data": b64,
            "mimeType": "image/png",
        })

    text_payload = _summary_for_text(meta)
    text_payload["ok"] = True
    text_payload["artifacts"] = structured["artifacts"]
    content.insert(0, {
        "type": "text",
        "text": json.dumps(text_payload, indent=2, sort_keys=True, default=str),
    })
    return {
        "content": content,
        "structuredContent": structured,
        "isError": False,
    }


# --------------------------------------------------------------------------
# Minimal JSON-RPC 2.0 dispatcher
# --------------------------------------------------------------------------
def _jsonrpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _jsonrpc_result(req_id: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def dispatch(request: Any) -> dict | None:
    """Handle one decoded JSON-RPC request. Returns None for notifications."""
    if not isinstance(request, dict):
        return _jsonrpc_error(None, -32600, "Invalid Request")
    if request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return _jsonrpc_error(request.get("id"), -32600, "Invalid Request")
    method = request["method"]
    req_id = request.get("id")
    is_notification = "id" not in request
    params = request.get("params")
    if params is None:
        params = {}

    if method == "initialize":
        if not isinstance(params, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid params")
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "eqgraph exposes graph_equation: offline SVG/PNG plotting with "
                "numeric analysis for explicit, implicit, polar and parametric curves."
            ),
        }
        return None if is_notification else _jsonrpc_result(req_id, result)

    if method in {"notifications/initialized", "initialized", "notifications/cancelled"}:
        return None

    if method == "ping":
        return None if is_notification else _jsonrpc_result(req_id, {})

    if method == "tools/list":
        return None if is_notification else _jsonrpc_result(req_id, {"tools": [GRAPH_EQUATION_TOOL]})

    if method == "resources/list":
        return None if is_notification else _jsonrpc_result(req_id, {"resources": cached_resources()})

    if method == "resources/read":
        if not isinstance(params, dict) or not isinstance(params.get("uri"), str):
            return _jsonrpc_error(req_id, -32602, "Invalid params: 'uri' is required")
        uri = params["uri"]
        entry = _cache_get(uri)
        if entry is None:
            return None if is_notification else _jsonrpc_error(req_id, -32002, f"Resource not found: {uri}")
        if "text" in entry:
            content = {"uri": uri, "mimeType": entry["mimeType"], "text": entry["text"]}
        else:
            content = {"uri": uri, "mimeType": entry["mimeType"], "blob": entry["blob"]}
        return None if is_notification else _jsonrpc_result(req_id, {"contents": [content]})

    if method == "prompts/list":
        return None if is_notification else _jsonrpc_result(req_id, {"prompts": []})

    if method == "tools/call":
        if not isinstance(params, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid params")
        name = params.get("name")
        arguments = params.get("arguments", {})
        if name != "graph_equation":
            return _jsonrpc_error(req_id, -32602, f"Unknown tool: {name!r}")
        if not isinstance(arguments, dict):
            return _jsonrpc_error(req_id, -32602, "Tool arguments must be an object")
        try:
            parse_options(arguments)
        except ValidationError as exc:
            err = _jsonrpc_error(req_id, -32602, f"Invalid params: {exc}", data=exc.to_dict())
            return None if is_notification else err
        result = handle_graph_equation(arguments, raise_on_invalid=True)
        return None if is_notification else _jsonrpc_result(req_id, result)

    return None if is_notification else _jsonrpc_error(req_id, -32601, f"Method not found: {method}")


# --------------------------------------------------------------------------
# stdio transport
# --------------------------------------------------------------------------
def _read_message(stream: IO[str]) -> tuple[bool, str | None]:
    """Read one message. Returns (ok, line) where line=None means EOF."""
    line = stream.readline()
    if line == "":
        return False, None
    stripped = line.strip()
    if not stripped:
        return True, ""
    if stripped.lower().startswith("content-length:"):
        try:
            length = int(stripped.split(":", 1)[1].strip())
        except ValueError:
            return True, stripped
        # Consume remaining headers until blank line.
        while True:
            hdr = stream.readline()
            if hdr in ("", "\r\n", "\n"):
                break
        body = stream.read(length)
        return True, body
    return True, line


def serve_stdio(in_stream: IO[str] | None = None, out_stream: IO[str] | None = None,
                err_stream: IO[str] | None = None) -> int:
    """Serve MCP requests over stdio until EOF. Returns process exit code."""
    in_stream = in_stream or sys.stdin
    out_stream = out_stream or sys.stdout
    err_stream = err_stream or sys.stderr
    while True:
        try:
            ok, line = _read_message(in_stream)
        except KeyboardInterrupt:  # pragma: no cover
            break
        if not ok:
            break
        if line is None:
            break
        if not line.strip():
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            response = _jsonrpc_error(None, -32700, f"Parse error: {exc.msg}")
        else:
            if isinstance(request, list):
                if not request:
                    response = _jsonrpc_error(None, -32600, "Invalid Request")
                else:
                    responses = [r for r in (dispatch(item) for item in request) if r is not None]
                    response = responses if responses else None
            else:
                response = dispatch(request)
        if response is not None:
            out_stream.write(json.dumps(response, separators=(",", ":"), ensure_ascii=False) + "\n")
            out_stream.flush()
    return 0


# --------------------------------------------------------------------------
# Minimal HTTP transport (JSON-RPC 2.0 over POST; stdlib only)
# --------------------------------------------------------------------------
MAX_HTTP_BODY = 1_048_576  # 1 MiB


def _handle_http_payload(payload: Any) -> tuple[int, Any | None]:
    """Dispatch a decoded JSON payload; returns (status, response_or_None)."""
    if isinstance(payload, list):
        if not payload:
            return 200, _jsonrpc_error(None, -32600, "Invalid Request")
        responses = [r for r in (dispatch(item) for item in payload) if r is not None]
        if not responses:
            return 202, None
        return 200, responses
    response = dispatch(payload)
    if response is None:
        return 202, None
    return 200, response


class MCPRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler exposing JSON-RPC on POST /mcp and health on GET /health."""

    protocol_version = "HTTP/1.1"
    server_version = f"{SERVER_NAME}/{SERVER_VERSION}"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        # Keep stdout clean for stdio use; route access logs to stderr only if
        # EQGRAPH_HTTP_LOG is set.
        import os

        if os.environ.get("EQGRAPH_HTTP_LOG"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in {"/health", "/healthz"}:
            self._send_json(200, {"status": "ok", "server": SERVER_NAME, "version": SERVER_VERSION})
            return
        if path in {"/tools", "/mcp/tools"}:
            self._send_json(200, {"tools": [GRAPH_EQUATION_TOOL]})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in {"/", "/mcp", "/rpc"}:
            self._send_json(404, {"error": "not found; POST JSON-RPC to /mcp"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "invalid Content-Length"})
            return
        if length < 0 or length > MAX_HTTP_BODY:
            self._send_json(413, {"error": "request body too large"})
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json(200, _jsonrpc_error(None, -32700, f"Parse error: {exc}"))
            return
        status, response = _handle_http_payload(payload)
        if response is None:
            self._send_empty(status)
        else:
            self._send_json(status, response)


def make_http_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """Create (but do not start) a ThreadingHTTPServer for the MCP endpoint."""
    return ThreadingHTTPServer((host, port), MCPRequestHandler)


def serve_http(host: str = "127.0.0.1", port: int = 8765) -> int:  # pragma: no cover
    server = make_http_server(host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI shim
    return serve_stdio()
