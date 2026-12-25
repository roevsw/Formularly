"""MCP (Model Context Protocol) server for Formularly.

Speaks JSON-RPC 2.0 over stdio (newline-delimited or Content-Length framed) and
HTTP (POST /mcp, GET /health, GET /tools). Exposes the 16 core equation /
chemistry / AI tools plus extras.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

from .tools import TOOLS, mcp_call_tool, invoke_tool, normalize_tool_name

SERVER_NAME = 'formularly-mcp'
SERVER_VERSION = '0.4.1.0'
DEFAULT_PROTOCOL = '2025-06-18'
SUPPORTED_PROTOCOLS = ('2025-06-18', '2025-03-26', '2024-11-05', '2024-10-07')
MAX_BODY = 2 * 1024 * 1024


def _ok(req_id: Any, result: Any) -> Dict[str, Any]:
    return {'jsonrpc': '2.0', 'id': req_id, 'result': result}


def _err(req_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    e: Dict[str, Any] = {'code': code, 'message': message}
    if data is not None:
        e['data'] = data
    return {'jsonrpc': '2.0', 'id': req_id, 'error': e}


def handle_message(msg: Any) -> Optional[Dict[str, Any]]:
    if isinstance(msg, list):
        if not msg:
            return _err(None, -32600, 'Invalid Request: empty batch')
        out = []
        for item in msg:
            r = handle_message(item)
            if r is not None:
                out.append(r)
        return out if out else None
    if not isinstance(msg, dict):
        return _err(None, -32600, 'Invalid Request')
    req_id = msg.get('id')
    is_notification = 'id' not in msg
    if msg.get('jsonrpc') != '2.0' or not isinstance(msg.get('method'), str):
        return None if is_notification else _err(req_id, -32600, 'Invalid Request')
    method = msg['method']
    params = msg.get('params') or {}
    if not isinstance(params, dict):
        return None if is_notification else _err(req_id, -32602, 'Invalid params')
    if method.startswith('notifications/'):
        return None
    if method == 'initialize':
        requested = params.get('protocolVersion')
        proto = requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return _ok(req_id, {
            'protocolVersion': proto,
            'capabilities': {'tools': {'listChanged': False}, 'resources': {'listChanged': False}, 'prompts': {'listChanged': False}},
            'serverInfo': {'name': SERVER_NAME, 'version': SERVER_VERSION},
            'instructions': (
                'Tools for a WYSIWYG math/chemistry equation editor: solve/check/simplify/expand/factor, '
                'differentiate/integrate with steps, LaTeX↔AST/MathML/OpenMath, natural language, handwriting/OCR, '
                'chemical equation balancing and product prediction, molar mass, stoichiometry, pH, gas laws, '
                'oxidation states, electrochemistry, exact calculator arithmetic, graphing, unit conversion, '
                'matrix operations and rendering.'
            ),
        })
    if method == 'ping':
        return _ok(req_id, {})
    if method == 'tools/list':
        return _ok(req_id, {'tools': TOOLS})
    if method == 'tools/call':
        name = params.get('name')
        if not isinstance(name, str) or not name.strip():
            return None if is_notification else _err(req_id, -32602, "Invalid params: 'name' is required")
        args = params.get('arguments') or {}
        if not isinstance(args, dict):
            return None if is_notification else _err(req_id, -32602, "Invalid params: 'arguments' must be an object")
        valid = {t['name'] for t in TOOLS}
        if normalize_tool_name(name) not in valid:
            return None if is_notification else _err(req_id, -32602, f'Unknown tool: {name}')
        try:
            result = mcp_call_tool(name, args)
        except Exception as exc:  # defensive
            result = {'content': [{'type': 'text', 'text': json.dumps({'ok': False, 'error': str(exc)})}], 'isError': True}
        return None if is_notification else _ok(req_id, result)
    if method == 'resources/list':
        return _ok(req_id, {'resources': []})
    if method == 'prompts/list':
        return _ok(req_id, {'prompts': []})
    if method == 'resources/read':
        return _err(req_id, -32002, 'Resource not found')
    return None if is_notification else _err(req_id, -32601, f'Method not found: {method}')


def _write_response(stream, resp: Any, framing: str = 'newline') -> None:
    if resp is None:
        return
    data = json.dumps(resp, ensure_ascii=False, separators=(',', ':'))
    if framing == 'content-length':
        payload = data.encode('utf-8')
        stream.write(f'Content-Length: {len(payload)}\r\n\r\n'.encode('ascii') + payload)
    else:
        stream.write((data + '\n').encode('utf-8'))
    stream.flush()


def serve_stdio(instream=None, outstream=None) -> None:
    instream = instream or sys.stdin.buffer
    outstream = outstream or sys.stdout.buffer
    framing = 'newline'
    while True:
        line = instream.readline()
        if not line:
            break
        raw = line.decode('utf-8', errors='replace').strip()
        if not raw:
            continue
        # Content-Length framing detection
        if raw.lower().startswith('content-length:'):
            try:
                length = int(raw.split(':', 1)[1].strip())
            except Exception:
                _write_response(outstream, _err(None, -32700, 'Parse error: bad Content-Length'), 'content-length'); continue
            # consume headers until blank line
            while True:
                h = instream.readline()
                if not h or h in (b'\r\n', b'\n'):
                    break
            body = instream.read(length)
            framing = 'content-length'
            try:
                msg = json.loads(body.decode('utf-8'))
            except Exception as exc:
                _write_response(outstream, _err(None, -32700, f'Parse error: {exc}'), framing); continue
            try:
                resp = handle_message(msg)
            except Exception as exc:
                resp = _err(msg.get('id') if isinstance(msg, dict) else None, -32603, f'Internal error: {exc}')
            _write_response(outstream, resp, framing)
            continue
        try:
            msg = json.loads(raw)
        except Exception as exc:
            _write_response(outstream, _err(None, -32700, f'Parse error: {exc}'), framing)
            continue
        try:
            resp = handle_message(msg)
        except Exception as exc:
            resp = _err(msg.get('id') if isinstance(msg, dict) else None, -32603, f'Internal error: {exc}')
        _write_response(outstream, resp, framing)


def make_http_server(host: str = '127.0.0.1', port: int = 8765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = f'{SERVER_NAME}/{SERVER_VERSION}'
        def log_message(self, fmt, *args):
            if getattr(self.server, 'quiet', False):
                return
            sys.stderr.write('[mcp-http] ' + (fmt % args) + '\n')
        def _send_json(self, code: int, obj: Any):
            data = json.dumps(obj, ensure_ascii=False, default=str).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, Mcp-Session-Id, Accept')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.end_headers()
            self.wfile.write(data)
        def _own_page_blocked(self, method: str) -> bool:
            from equation_editor import own_page
            port = int(self.server.server_address[1])
            allowed, code, message = own_page.check_request(method, 'http', port, self.headers)
            if allowed:
                return False
            self._send_json(403, {'ok': False, 'code': code, 'error': message})
            own_page.discard_unread_body(self)
            return True
        def do_OPTIONS(self):
            if self._own_page_blocked('OPTIONS'):
                return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, Mcp-Session-Id, Accept')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.end_headers()
        def do_GET(self):
            if self._own_page_blocked('GET'):
                return
            path = self.path.split('?', 1)[0]
            if path in ('/health', '/healthz'):
                self._send_json(200, {'ok': True, 'server': SERVER_NAME, 'version': SERVER_VERSION, 'tools': len(TOOLS), 'protocol': DEFAULT_PROTOCOL})
            elif path in ('/tools', '/api/tools'):
                self._send_json(200, {'tools': TOOLS})
            elif path in ('/mcp', '/'):
                # SSE-like info for clients probing GET
                self._send_json(200, {'ok': True, 'transport': 'http-json-rpc', 'post': '/mcp', 'protocol': DEFAULT_PROTOCOL})
            else:
                self._send_json(404, {'error': 'not_found'})
        def do_POST(self):
            if self._own_page_blocked('POST'):
                return
            path = self.path.split('?', 1)[0]
            if path not in ('/mcp', '/', '/rpc'):
                self._send_json(404, {'error': 'not_found'}); return
            try:
                length = int(self.headers.get('Content-Length') or 0)
            except Exception:
                self._send_json(400, {'error': 'bad_content_length'}); return
            if length > MAX_BODY:
                self._send_json(413, {'error': 'request_too_large'}); return
            body = self.rfile.read(length) if length else b''
            try:
                msg = json.loads(body.decode('utf-8'))
            except Exception as exc:
                self._send_json(200, _err(None, -32700, f'Parse error: {exc}')); return
            try:
                resp = handle_message(msg)
            except Exception as exc:
                resp = _err(msg.get('id') if isinstance(msg, dict) else None, -32603, f'Internal error: {exc}')
            if resp is None:
                self.send_response(202)
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            self._send_json(200, resp)
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    srv.quiet = False
    return srv


def serve_http(host: str = '127.0.0.1', port: int = 8765, quiet: bool = False) -> None:
    srv = make_http_server(host, port)
    srv.quiet = quiet
    if not quiet:
        sys.stderr.write(f'{SERVER_NAME} {SERVER_VERSION} listening on http://{host}:{port}/mcp ({len(TOOLS)} tools)\n')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()



def _print_json(obj: Any, indent: int = 2) -> None:
    """Print JSON without crashing on consoles that cannot encode Unicode."""
    text = json.dumps(obj, indent=indent, ensure_ascii=False, default=str)
    try:
        print(text)
    except UnicodeEncodeError:
        print(json.dumps(obj, indent=indent, ensure_ascii=True, default=str))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Formularly MCP server')
    ap.add_argument('--stdio', action='store_true', help='Serve newline/Content-Length JSON-RPC on stdio')
    ap.add_argument('--http', action='store_true', help='Serve JSON-RPC over HTTP')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--list-tools', action='store_true')
    ap.add_argument('--call', nargs=2, metavar=('TOOL', 'JSON_ARGS'))
    ap.add_argument('--quiet', action='store_true')
    args = ap.parse_args(argv)
    if args.list_tools:
        _print_json(TOOLS); return 0
    if args.call:
        name, raw = args.call
        try:
            arguments = json.loads(raw)
        except Exception as exc:
            _print_json({'error': f'Invalid JSON arguments: {exc}'}); return 2
        res = invoke_tool(name, arguments)
        _print_json(res)
        return 0 if res.get('ok') else 1
    if args.stdio or not args.http:
        serve_stdio(); return 0
    serve_http(args.host, args.port, quiet=args.quiet); return 0


if __name__ == '__main__':
    raise SystemExit(main())
