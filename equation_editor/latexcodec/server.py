"""Minimal MCP-compatible JSON-RPC 2.0 server for the latexcodec tools.

Transports
----------
* **stdio** (newline-delimited JSON-RPC 2.0, as used by MCP): ``--stdio``
* **HTTP** (POST JSON-RPC to ``/mcp`` or ``/``): ``--http --port 8765``

Only the standard library is used (``json``, ``sys``, ``http.server``).  The
handler layer lives in :mod:`latexcodec.mcp_handlers` so the same tools can be
mounted into a larger MCP server that owns all 16 editor tools.

Usage::

    python -m latexcodec.server --stdio
    python -m latexcodec.server --http --port 8765
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Union

from . import __version__
from .mcp_handlers import SERVER_NAME, SERVER_VERSION, call_tool, list_tools

SUPPORTED_PROTOCOL_VERSIONS = ["2024-11-05", "2025-03-26", "2025-06-18"]
DEFAULT_PROTOCOL_VERSION = "2024-11-05"


class JSONRPCError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _error_response(req_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _result_response(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


class MCPServer:
    """Stateless JSON-RPC request dispatcher implementing MCP tools."""

    def __init__(self, *, name: str = SERVER_NAME, version: str = SERVER_VERSION):
        self.name = name
        self.version = version

    # -- MCP methods -------------------------------------------------------
    def initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        protocol = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return {
            "protocolVersion": protocol,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": self.name, "version": self.version},
            "instructions": (
                "LaTeX/MathML/OpenMath equation codec. Use latex_to_equation to parse LaTeX "
                "into a validated AST (plus canonical LaTeX/MathML/OpenMath), and "
                "equation_to_latex to render any supported equation representation as LaTeX."
            ),
        }

    def tools_list(self) -> Dict[str, Any]:
        return {"tools": list_tools()}

    def tools_call(self, params: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(params, dict):
            raise JSONRPCError(-32602, "Invalid params: expected object")
        name = params.get("name")
        if not isinstance(name, str):
            raise JSONRPCError(-32602, "Invalid params: missing tool 'name'")
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise JSONRPCError(-32602, "Invalid params: 'arguments' must be an object")
        try:
            return call_tool(name, arguments)
        except KeyError:
            raise JSONRPCError(-32602, f"Unknown tool: {name}")

    # -- JSON-RPC dispatch -------------------------------------------------
    def dispatch(self, request: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(request, dict):
            return _error_response(None, -32600, "Invalid Request: expected a JSON object")
        req_id = request.get("id")
        method = request.get("method")
        is_notification = "id" not in request
        if request.get("jsonrpc") not in ("2.0", None):
            return _error_response(req_id, -32600, "Invalid Request: jsonrpc must be '2.0'")
        if not isinstance(method, str):
            return _error_response(req_id, -32600, "Invalid Request: missing method")
        params = request.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, (dict, list)):
            return _error_response(req_id, -32600, "Invalid Request: params must be object or array")
        try:
            if method == "initialize":
                result = self.initialize(params if isinstance(params, dict) else {})
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = self.tools_list()
            elif method == "tools/call":
                result = self.tools_call(params if isinstance(params, dict) else {})
            elif method in ("resources/list",):
                result = {"resources": []}
            elif method in ("prompts/list",):
                result = {"prompts": []}
            elif method.startswith("notifications/"):
                return None
            else:
                if is_notification:
                    return None
                return _error_response(req_id, -32601, f"Method not found: {method}")
        except JSONRPCError as exc:
            if is_notification:
                return None
            return _error_response(req_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # defensive
            if is_notification:
                return None
            return _error_response(req_id, -32603, f"Internal error: {type(exc).__name__}: {exc}")
        if is_notification:
            return None
        return _result_response(req_id, result)

    def handle_payload(self, payload: Any) -> Optional[Union[Dict[str, Any], List[Dict[str, Any]]]]:
        """Handle a single request, a batch, or invalid JSON already decoded."""
        if isinstance(payload, list):
            if not payload:
                return _error_response(None, -32600, "Invalid Request: empty batch")
            responses = [r for r in (self.dispatch(item) for item in payload) if r is not None]
            return responses if responses else None
        return self.dispatch(payload)

    def handle_json_line(self, line: str) -> Optional[str]:
        """Process one JSON-RPC line; returns the serialised response or None."""
        try:
            payload = json.loads(line)
        except Exception as exc:
            return json.dumps(_error_response(None, -32700, f"Parse error: {exc}"))
        response = self.handle_payload(payload)
        if response is None:
            return None
        return json.dumps(response, ensure_ascii=False)


def run_stdio(server: Optional[MCPServer] = None, stdin=None, stdout=None) -> int:
    """Serve newline-delimited JSON-RPC 2.0 on stdio until EOF."""
    srv = server or MCPServer()
    inp = stdin if stdin is not None else sys.stdin
    out = stdout if stdout is not None else sys.stdout
    for raw in inp:
        line = raw.strip()
        if not line:
            continue
        resp = srv.handle_json_line(line)
        if resp is not None:
            out.write(resp + "\n")
            out.flush()
    return 0


def make_http_handler(server: MCPServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send_json(self, status: int, obj: Any) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Mcp-Session-Id")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            self.end_headers()
            self.wfile.write(body)

        def _send_empty(self, status: int) -> None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._send_empty(204)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/health", "/healthz"):
                self._send_json(200, {"status": "ok", "server": server.name, "version": server.version})
            elif path in ("/tools", "/tools/list"):
                self._send_json(200, server.tools_list())
            else:
                self._send_json(404, {"error": "not found", "hint": "POST JSON-RPC to /mcp"})

        def do_POST(self) -> None:  # noqa: N802
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                self._send_json(200, _error_response(None, -32700, f"Parse error: {exc}"))
                return
            response = server.handle_payload(payload)
            if response is None:
                self._send_empty(202)
            else:
                self._send_json(200, response)

        def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
            return

    return Handler


def make_http_server(host: str = "127.0.0.1", port: int = 8765,
                     server: Optional[MCPServer] = None) -> ThreadingHTTPServer:
    srv = server or MCPServer()
    httpd = ThreadingHTTPServer((host, port), make_http_handler(srv))
    return httpd


def run_http(host: str = "127.0.0.1", port: int = 8765,
             server: Optional[MCPServer] = None) -> int:
    httpd = make_http_server(host, port, server)
    print(f"{SERVER_NAME} {SERVER_VERSION} listening on http://{host}:{port}/mcp", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m latexcodec.server",
                                     description="MCP JSON-RPC server for the latexcodec tools")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stdio", action="store_true", help="serve newline-delimited JSON-RPC on stdin/stdout (default)")
    group.add_argument("--http", action="store_true", help="serve JSON-RPC over HTTP")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if args.http:
        return run_http(args.host, args.port)
    return run_stdio()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
