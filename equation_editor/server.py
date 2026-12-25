"""Local web/API server for Formularly.

Serves the installable web app and exposes JSON endpoints for MCP tools,
document export, OCR, presets, collaboration and user-supplied TDL translator
files. Uses only the Python standard library; SymPy/lxml are optional for
compute and Office export.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import queue
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from email.parser import BytesParser
from email.policy import default as email_policy
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from . import __version__, paths
from .resources import resource_root
from . import collab
from .tools import TOOLS, invoke_tool
from . import voice as voice_mod
from .mcp_server import make_http_server as make_mcp_http_server, SERVER_NAME as MCP_NAME, SERVER_VERSION as MCP_VERSION
from .handoff import (attach_handoff, handle_get as handle_handoff_get, handle_post as handle_handoff_post,
                      remove_instance_state, write_instance_state)
from .eq_library.http_api import LibraryHTTP
from .eq_library.store import EquationLibrary, default_library_dir
from .object_routes import ObjectRoutesMixin, attach_equation_object_routes
from . import own_page

HERE = Path(__file__).resolve().parent
ROOT = resource_root()
APP_DIR = ROOT / 'app'
PRESETS_DIR = ROOT / 'data' / 'presets'

ROOMS: Dict[str, collab.CollabRoom] = {}
ROOMS_LOCK = threading.Lock()

LIBRARY_ROOT = Path(os.environ.get('FORMULARLY_LIBRARY_DIR') or default_library_dir())
_LIBRARY: Optional[EquationLibrary] = None
_LIBRARY_LOCK = threading.Lock()


def get_library() -> EquationLibrary:
    """Open the local equation library lazily on the first library request."""
    global _LIBRARY
    if _LIBRARY is None:
        with _LIBRARY_LOCK:
            if _LIBRARY is None:
                _LIBRARY = EquationLibrary(LIBRARY_ROOT)
    return _LIBRARY


def library_http() -> LibraryHTTP:
    return LibraryHTTP(get_library())


def _json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, default=str).encode('utf-8')


class _CountingReader:
    """Wraps a request's input stream and counts the body bytes read from it."""

    def __init__(self, raw):
        self._raw = raw
        self.count = 0

    def read(self, *args):
        data = self._raw.read(*args)
        self.count += len(data)
        return data

    def readline(self, *args):
        data = self._raw.readline(*args)
        self.count += len(data)
        return data

    def __getattr__(self, name):
        return getattr(self._raw, name)


class EditorHandler(ObjectRoutesMixin, SimpleHTTPRequestHandler):
    server_version = f'Formularly/{__version__}'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(APP_DIR), **kwargs)

    def parse_request(self):
        ok = super().parse_request()
        if ok:
            # Count the body bytes each route reads, so the unread rest can be
            # dropped after the reply (see handle_one_request).
            raw = getattr(self, '_raw_rfile', None) or self.rfile
            self._raw_rfile = raw
            self.rfile = _CountingReader(raw)
        return ok

    def handle_one_request(self):
        super().handle_one_request()
        reader = self.rfile
        if isinstance(reader, _CountingReader):
            # A refused or unknown request answered before its body was read
            # would otherwise be reset by Windows and the reply lost.
            own_page.discard_unread_body(self, reader.count)
        if isinstance(reader, _CountingReader):
            self.rfile = reader._raw

    def translate_path(self, path):
        parsed = urllib.parse.urlparse(path)
        url_path = urllib.parse.unquote(parsed.path)
        base = None
        if url_path.startswith('/office/'):
            rel = url_path[len('/office/'):]
            base = ROOT / 'office'
        elif url_path.startswith('/app/'):
            rel = url_path[len('/app/'):]
            base = APP_DIR
        if base is not None:
            target = (base / rel).resolve()
            try:
                target.relative_to(base.resolve())
            except ValueError:
                return str(base / '__forbidden__')
            return str(target)
        return super().translate_path(path)

    def log_message(self, fmt, *args):
        if getattr(self.server, 'quiet', False):
            return
        line = fmt % args
        if '/api/handoff/' in line and '?' in line:
            head, _, tail = line.partition('?')
            rest = tail.split(' ', 1)[1] if ' ' in tail else ''
            line = head + '?[redacted]' + (' ' + rest if rest else '')
        sys.stderr.write('[server] ' + line + '\n')

    def _library_route(self, method: str) -> bool:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != '/api/library' and not parsed.path.startswith('/api/library/'):
            return False
        return library_http().handle(self, method, parsed.path, parsed.query)

    # -- HTTP caching -----------------------------------------------------
    def _cache_control_for_request(self) -> str:
        """Revalidate static files on every use; never store API responses."""
        path = urllib.parse.urlparse(self.path).path
        if path.startswith('/api/'):
            return 'no-store'
        return 'no-cache'

    def _etag_for_path(self) -> Optional[str]:
        try:
            target = Path(self.translate_path(self.path))
            st = target.stat()
        except OSError:
            return None
        if not target.is_file():
            return None
        return f'"{st.st_mtime_ns:x}-{st.st_size:x}"'

    def send_response(self, code, message=None):
        self._status_code = code
        self._sent_headers = set()
        super().send_response(code, message)

    def send_header(self, keyword, value):
        if not hasattr(self, '_sent_headers'):
            self._sent_headers = set()
        name = keyword.lower()
        super().send_header(keyword, value)
        self._sent_headers.add(name)
        if name == 'last-modified' and 'etag' not in self._sent_headers:
            etag = self._etag_for_path()
            if etag:
                self._sent_headers.add('etag')
                super().send_header('ETag', etag)

    def end_headers(self):
        headers = getattr(self, '_sent_headers', set())
        if 'cache-control' not in headers:
            headers.add('cache-control')
            self._sent_headers = headers
            super().send_header('Cache-Control', self._cache_control_for_request())
        if getattr(self, '_status_code', None) == HTTPStatus.NOT_MODIFIED and 'etag' not in headers:
            etag = self._etag_for_path()
            if etag:
                headers.add('etag')
                super().send_header('ETag', etag)
        super().end_headers()

    def send_head(self):
        # SimpleHTTPRequestHandler only evaluates If-Modified-Since; honour
        # ETags as well so revalidation stays cheap.
        inm = self.headers.get('If-None-Match')
        if inm:
            etag = self._etag_for_path()
            if etag:
                candidates = {tag.strip().lstrip('W/') for tag in inm.split(',')}
                if '*' in candidates or etag.strip('"') in {c.strip('"') for c in candidates}:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    self.send_header('ETag', etag)
                    self.end_headers()
                    return None
        return super().send_head()

    # -- helpers ----------------------------------------------------------
    def _send(self, code: int, body: bytes, content_type: str = 'application/octet-stream', headers: Optional[Dict[str, str]] = None):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store' if self.path.startswith('/api/') else 'no-cache')
        self.send_header('Connection', 'close')
        if headers:
            for k, v in headers.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _send_json(self, code: int, obj: Any):
        self._send(code, _json_bytes(obj), 'application/json; charset=utf-8')

    def _read_json(self) -> Any:
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except Exception:
            length = 0
        if length > 30 * 1024 * 1024:
            raise ValueError('Request body too large')
        raw = self.rfile.read(length) if length else b'{}'
        try:
            return json.loads(raw.decode('utf-8'))
        except Exception as exc:
            raise ValueError(f'Invalid JSON body: {exc}')

    def _api_error(self, code: int, message: str, extra: Optional[Dict[str, Any]] = None):
        obj = {'ok': False, 'error': message}
        if extra:
            obj.update(extra)
        self._send_json(code, obj)

    # -- own-page guard ---------------------------------------------------
    def _own_page_blocked(self, method: str) -> bool:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not path.startswith('/api/'):
            return False
        if path.startswith('/api/handoff/') or path.startswith('/api/open/'):
            return False
        allowed, code, message = own_page.check_handler(self, method)
        if allowed:
            return False
        self._send_json(403, {'ok': False, 'code': code, 'error': message})
        return True

    # -- GET --------------------------------------------------------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if self._own_page_blocked('GET'):
            return
        if handle_handoff_get(self, path, parsed.query):
            return
        if self._library_route('GET'):
            return
        if self.try_object_route('GET'):
            return
        if path == '/api/health' or path == '/health':
            try:
                from .eqrender.render import png_backend_name
                png_backend = png_backend_name()
            except Exception:
                png_backend = 'python'
            self._send_json(200, {'ok': True, 'name': 'Formularly', 'version': __version__, 'tools': len(TOOLS),
                                  'mcp': {'name': MCP_NAME, 'version': MCP_VERSION},
                                  'capabilities': {'tdl': True, 'sympy': _has('sympy'), 'lxml': _has('lxml'),
                                                   'cairo': _has('cairosvg'), 'png': True,
                                                   'png_backend': png_backend,
                                                   'voice': voice_mod.voice_capabilities()}})
            return
        if path == '/api/tools':
            self._send_json(200, {'ok': True, 'tools': TOOLS})
            return
        if path == '/api/presets':
            names = sorted(p.stem for p in PRESETS_DIR.glob('*.eqp')) if PRESETS_DIR.exists() else []
            self._send_json(200, {'ok': True, 'presets': names})
            return
        if path.startswith('/presets/'):
            name = urllib.parse.unquote(path[len('/presets/'):])
            if '/' in name or '\\' in name or '..' in name:
                self._api_error(400, 'Invalid preset name'); return
            f = PRESETS_DIR / name
            if not f.exists() and not f.name.endswith('.eqp'):
                f = PRESETS_DIR / (name + '.eqp')
            if not f.exists() or not f.is_file():
                self._api_error(404, 'Preset not found'); return
            self._send(200, f.read_bytes(), 'text/plain; charset=utf-8'); return
        if path.startswith('/api/collab/') and path.endswith('/events'):
            room = urllib.parse.unquote(path[len('/api/collab/'):-len('/events')])
            self._collab_events(room); return
        if path.startswith('/api/collab/') and path.endswith('/snapshot'):
            room = urllib.parse.unquote(path[len('/api/collab/'):-len('/snapshot')])
            self._collab_snapshot(room); return
        if path.startswith('/api/collab/') and path.endswith('/permissions'):
            room = urllib.parse.unquote(path[len('/api/collab/'):-len('/permissions')])
            self._collab_get_permissions(room); return
        if path.startswith('/api/collab/'):
            room = urllib.parse.unquote(path[len('/api/collab/'):])
            self._collab_get_room(room); return
        # Static app
        if path in ('', '/'):
            self.path = '/index.html'
        return super().do_GET()

    def do_HEAD(self):
        if self._own_page_blocked('HEAD'):
            return
        return super().do_HEAD()

    # -- PUT / DELETE (equation library) ---------------------------------
    def do_PUT(self):
        if self._own_page_blocked('PUT'):
            return
        if self._library_route('PUT'):
            return
        self._api_error(405, 'Method not allowed')

    def do_DELETE(self):
        if self._own_page_blocked('DELETE'):
            return
        if self._library_route('DELETE'):
            return
        self._api_error(405, 'Method not allowed')

    # -- POST -------------------------------------------------------------
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if self._own_page_blocked('POST'):
            return
        if handle_handoff_post(self, path, parsed):
            return
        if self._library_route('POST'):
            return
        if self.try_object_route('POST'):
            return
        try:
            if path in ('/api/tools/call', '/api/tools'):
                data = self._read_json()
                name = data.get('name')
                args = data.get('arguments') or data.get('args') or {}
                if not name:
                    self._api_error(400, "Missing 'name'"); return
                res = invoke_tool(name, args if isinstance(args, dict) else {})
                err = res.get('error')
                if isinstance(err, dict):
                    err_msg = err.get('message') or str(err)
                    err_code = err.get('code') or 'tool_error'
                else:
                    err_msg = str(err) if err else None
                    err_code = res.get('error_code') or ('tool_error' if err_msg else None)
                # `error` stays a plain string for existing clients; `error_code`
                # and `tool` let the interface tell a parse error from a transport
                # failure without parsing the message text.
                self._send_json(200, {
                    'ok': bool(res.get('ok', False)),
                    'result': res,
                    'tool': res.get('tool') or str(name),
                    'error': err_msg,
                    'error_code': err_code,
                })
                return
            if path in ('/api/export/docx', '/api/export/pptx'):
                data = self._read_json()
                from .documents import build_docx, build_pptx
                fmt = 'docx' if path.endswith('docx') else 'pptx'
                equations = data.get('equations') or [{'latex': data.get('latex'), 'ast': data.get('ast'), 'description': data.get('description', ''), 'numbered': data.get('numbered', False)}]
                opts = {'numbered': bool(data.get('numbered', False)), 'render_fallback': bool(data.get('render_fallback', False)),
                        'description': data.get('description', '')}
                if data.get('fontsize'):
                    opts['fontsize'] = data['fontsize']
                if fmt == 'docx':
                    res = build_docx(data.get('title', 'Equation'), equations, opts)
                else:
                    res = build_pptx(data.get('title', 'Equation'), equations, opts)
                fname = _safe_filename(data.get('title') or 'equation', fmt)
                mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' if fmt == 'docx' else 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
                self._send(200, res['bytes'], mime, {'Content-Disposition': f'attachment; filename="{fname}"', 'X-Equation-Validation': json.dumps(res.get('validation', {}))})
                return
            if path in ('/api/export/svg', '/api/export/png'):
                data = self._read_json()
                from .documents import render_equation_svg
                want_png = path.endswith('png')
                res = render_equation_svg(latex=data.get('latex'), ast=data.get('ast'), font_size=float(data.get('font_size', 24) or 24), color=str(data.get('color', '#111827')), png=want_png)
                if want_png:
                    filename = _safe_filename(data.get('title') or 'equation', 'png')
                    if res.get('png'):
                        self._send(200, res['png'], 'image/png', {'Content-Disposition': f'attachment; filename="{filename}"'}); return
                    # last resort: rasterise the returned SVG with the built-in renderer
                    try:
                        from .eqrender.render import rasterize_svg
                        png = rasterize_svg(res['svg'].encode('utf-8'), dpi=300, backend='python')
                        self._send(200, png, 'image/png', {'Content-Disposition': f'attachment; filename="{filename}"'}); return
                    except Exception as exc:
                        self._api_error(500, f'PNG rendering unavailable: {exc}'); return
                self._send(200, res['svg'].encode('utf-8'), 'image/svg+xml', {'Content-Disposition': f'attachment; filename="{_safe_filename(data.get("title") or "equation", "svg")}"'}); return
            if path == '/api/ocr':
                self._handle_ocr(); return
            if path == '/api/tdl/translate':
                self._handle_tdl_translate(); return
            if path == '/api/voice/transcribe':
                self._handle_voice_transcribe(); return
            if path.startswith('/api/collab/'):
                rest = path[len('/api/collab/'):]
                if rest.endswith('/join'):
                    self._collab_join(urllib.parse.unquote(rest[:-len('/join')])); return
                if rest.endswith('/ops'):
                    self._collab_ops(urllib.parse.unquote(rest[:-len('/ops')])); return
                if rest.endswith('/presence'):
                    self._collab_presence(urllib.parse.unquote(rest[:-len('/presence')])); return
                if rest.endswith('/leave'):
                    self._collab_leave(urllib.parse.unquote(rest[:-len('/leave')])); return
                if rest.endswith('/permissions'):
                    self._collab_update_permissions(urllib.parse.unquote(rest[:-len('/permissions')])); return
                room = urllib.parse.unquote(rest)
                data = self._read_json()
                self._collab_publish(room, data); return
            self._api_error(404, 'Not found')
        except ValueError as exc:
            self._api_error(400, str(exc))
        except Exception as exc:
            self._api_error(500, f'{type(exc).__name__}: {exc}')

    # -- TDL translators --------------------------------------------------
    def _handle_tdl_translate(self):
        data = self._read_json()
        from .tdl import TDLError, TDLParseError, TDLUnsupportedError, translate_payload
        try:
            result = translate_payload(data)
        except (TDLParseError, TDLUnsupportedError) as exc:
            self._api_error(400, str(exc), {'error_code': getattr(exc, 'code', 'tdl_parse_error')}); return
        except TDLError as exc:
            self._api_error(422, str(exc), {'error_code': getattr(exc, 'code', 'tdl_error')}); return
        except ValueError as exc:
            self._api_error(400, str(exc), {'error_code': 'invalid_input'}); return
        self._send_json(200, result)

    # -- OCR --------------------------------------------------------------
    def _handle_ocr(self):
        ctype = self.headers.get('Content-Type', '')
        image_bytes = None; mime = None; b64 = None
        if ctype.startswith('multipart/form-data'):
            length = int(self.headers.get('Content-Length') or 0)
            body = self.rfile.read(length)
            msg = BytesParser(policy=email_policy).parsebytes(b'Content-Type: ' + ctype.encode('latin-1') + b'\r\nMIME-Version: 1.0\r\n\r\n' + body)
            for part in msg.iter_parts():
                disp = part.get('Content-Disposition', '')
                if 'name="image"' in disp or part.get_content_type().startswith('image/'):
                    payload = part.get_payload(decode=True)
                    if payload:
                        image_bytes = payload; mime = part.get_content_type(); break
        else:
            data = self._read_json()
            b64 = data.get('image_base64') or data.get('image')
            if b64 and ',' in b64 and b64.startswith('data:'):
                b64 = b64.split(',', 1)[1]
        args: Dict[str, Any] = {}
        if b64:
            args['image_base64'] = b64
            if b64.startswith('data:'):
                args['image_data_url'] = b64
        elif image_bytes:
            args['image_base64'] = base64.b64encode(image_bytes).decode('ascii')
            args['mime_type'] = mime or 'image/png'
        else:
            self._api_error(400, 'No image supplied'); return
        # External OCR provider hook
        provider_url = os.environ.get('OCR_PROVIDER_URL')
        if provider_url:
            try:
                import urllib.request
                req = urllib.request.Request(provider_url, data=json.dumps(args).encode(), headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    out = json.loads(resp.read().decode())
                if out.get('latex'):
                    self._send_json(200, {'ok': True, 'latex': out['latex'], 'provider': 'external', 'raw': out}); return
            except Exception as exc:
                self._send_json(422, {'ok': False, 'error': f'External OCR provider failed: {exc}'}); return
        res = invoke_tool('ocr_equation', args)
        if res.get('ok'):
            candidates = res.get('candidates') or []
            warnings = list(res.get('warnings') or [])
            best = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
            for w in best.get('warnings') or []:
                if w not in warnings:
                    warnings.append(w)
            payload = {'ok': True, 'latex': res.get('latex'), 'confidence': res.get('confidence'),
                       'candidates': candidates, 'provider': res.get('provider'),
                       'valid': best.get('valid')}
            if warnings:
                payload['warnings'] = warnings
            self._send_json(200, payload)
        else:
            err = res.get('error') or {}
            msg = err.get('message') if isinstance(err, dict) else str(err)
            lowered = (msg or '').lower()
            if 'no ink' in lowered:
                msg = 'No ink was found in the image.'
            elif 'unsupported image format' in lowered:
                msg = 'Unsupported image format. Use PNG, PNM, BMP or SVG; JPEG needs Pillow.'
            self._send_json(422, {'ok': False, 'error': msg or 'OCR failed'})

    # -- voice transcription ----------------------------------------------
    def _handle_voice_transcribe(self):
        ctype = self.headers.get('Content-Type', '')
        audio_bytes = None
        mime = None
        if ctype.startswith('multipart/form-data'):
            length = int(self.headers.get('Content-Length') or 0)
            if length > voice_mod.MAX_AUDIO_BYTES + 1024 * 1024:
                self._api_error(413, 'Audio upload is too large'); return
            body = self.rfile.read(length)
            msg = BytesParser(policy=email_policy).parsebytes(
                b'Content-Type: ' + ctype.encode('latin-1') + b'\r\nMIME-Version: 1.0\r\n\r\n' + body)
            for part in msg.iter_parts():
                disp = part.get('Content-Disposition', '')
                part_type = part.get_content_type() or ''
                filename = part.get_filename()
                if 'name="audio"' in disp or part_type.startswith('audio/') or part_type.startswith('video/webm') or filename:
                    payload = part.get_payload(decode=True)
                    if payload:
                        audio_bytes = payload
                        mime = part_type or 'application/octet-stream'
                        break
        else:
            data = self._read_json()
            raw = data.get('audio_base64') or data.get('audio')
            if isinstance(raw, str) and raw.startswith('data:'):
                header, _, raw = raw.partition(',')
                mime = header[5:].split(';')[0] or None
            if raw:
                if not isinstance(raw, str):
                    self._api_error(400, 'Audio data must be base64 text'); return
                try:
                    audio_bytes = base64.b64decode(raw, validate=True)
                except Exception:
                    self._api_error(400, 'Audio data is not valid base64'); return
                mime = data.get('mime_type') or mime or 'application/octet-stream'
        if not audio_bytes:
            self._api_error(400, 'No audio was supplied'); return
        try:
            res = voice_mod.transcribe_audio(audio_bytes, mime or 'application/octet-stream')
        except Exception as exc:
            self._api_error(500, f'Voice transcription failed: {type(exc).__name__}: {exc}'); return
        if res.get('ok'):
            self._send_json(200, {'ok': True, 'text': res.get('text', ''), 'provider': res.get('provider', '')})
            return
        code = res.get('code') or 'failed'
        status = 501 if code == 'no_engine' else 413 if code == 'too_large' else 422 if code in ('engine_failed', 'provider_failed') else 400
        capabilities = res.get('capabilities') or voice_mod.voice_capabilities()
        self._send_json(status, {'ok': False, 'error': res.get('error') or 'Speech transcription failed', 'code': code, 'capabilities': capabilities})

    # -- collaboration ----------------------------------------------------
    def _collab_token(self, data: Any = None) -> Optional[str]:
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        token = query.get('token', [None])[0]
        header = self.headers.get('X-Collab-Token') if self.headers else None
        if header:
            token = header
        if token is None and isinstance(data, dict):
            value = data.get('token')
            if isinstance(value, str) and value:
                token = value
        return token or None

    def _collab_request_data(self) -> Dict[str, Any]:
        data = self._read_json()
        if not isinstance(data, dict):
            data = {}
        token = self._collab_token(data)
        if token and not data.get('token'):
            data = dict(data)
            data['token'] = token
        return data

    def _room_locked(self, room: str) -> collab.CollabRoom:
        r = ROOMS.get(room)
        if r is None:
            r = collab.CollabRoom(room)
            ROOMS[room] = r
        return r

    def _collab_broadcast(self, room_obj: collab.CollabRoom, events: Any) -> None:
        for event in events or []:
            for q in list(room_obj.subscribers):
                try:
                    q.put_nowait(event)
                except Exception:
                    pass

    def _collab_get_room(self, room: str):
        token = self._collab_token()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                self._send_json(200, {
                    'ok': True, 'room': room, 'state': None, 'version': 0,
                    'snapshot': None, 'presence': [],
                    'permissions': collab.public_permissions(collab.default_permissions()),
                    'protocol': collab.PROTOCOL_VERSION,
                })
                return
            role = r.resolve_read_role({'token': token})
            if role is None:
                self._api_error(403, 'Room access denied', {'code': 'access_denied'}); return
            payload = r.snapshot_payload(role)
            payload['state'] = r.legacy_state
            payload['legacy'] = r.legacy_state
            payload['presence'] = r.presence_list()
            payload['permissions'] = r.permissions_view(role)
        self._send_json(200, payload)

    def _collab_snapshot(self, room: str):
        token = self._collab_token()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                self._api_error(404, 'Room not found', {'code': 'not_found'}); return
            role = r.resolve_read_role({'token': token})
            if role is None:
                self._api_error(403, 'Room access denied', {'code': 'access_denied'}); return
            payload = r.snapshot_payload(role)
        self._send_json(200, payload)

    def _collab_get_permissions(self, room: str):
        token = self._collab_token()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                self._api_error(404, 'Room not found', {'code': 'not_found'}); return
            role = r.resolve_read_role({'token': token})
            if role is None:
                self._api_error(403, 'Room access denied', {'code': 'access_denied'}); return
            payload = {
                'ok': True, 'room': room, 'role': role,
                'permissions': r.permissions_view(role),
                'public': collab.public_permissions(r.permissions),
            }
        self._send_json(200, payload)

    def _collab_join(self, room: str):
        data = self._collab_request_data()
        with ROOMS_LOCK:
            r = self._room_locked(room)
            code, payload, events = r.join(data)
            self._collab_broadcast(r, events)
        self._send_json(code, payload)

    def _collab_ops(self, room: str):
        data = self._collab_request_data()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                self._api_error(404, 'Room not found', {'code': 'not_found'}); return
            code, payload, events = r.publish_ops(data)
            self._collab_broadcast(r, events)
        self._send_json(code, payload)

    def _collab_presence(self, room: str):
        data = self._collab_request_data()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                self._api_error(404, 'Room not found', {'code': 'not_found'}); return
            code, payload, events = r.update_presence(data)
            self._collab_broadcast(r, events)
        self._send_json(code, payload)

    def _collab_leave(self, room: str):
        data = self._collab_request_data()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                self._send_json(200, {'ok': True, 'room': room, 'left': False}); return
            code, payload, events = r.leave(data)
            self._collab_broadcast(r, events)
        self._send_json(code, payload)

    def _collab_update_permissions(self, room: str):
        data = self._collab_request_data()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                self._api_error(404, 'Room not found', {'code': 'not_found'}); return
            code, payload, events = r.update_permissions(data)
            self._collab_broadcast(r, events)
        self._send_json(code, payload)

    def _collab_publish(self, room: str, data: Any):
        token = self._collab_token(data if isinstance(data, dict) else None)
        with ROOMS_LOCK:
            r = self._room_locked(room)
            code, payload, events = r.publish_legacy(data, token=token)
            self._collab_broadcast(r, events)
        self._send_json(code, payload)

    def _collab_events(self, room: str):
        token = self._collab_token()
        with ROOMS_LOCK:
            r = ROOMS.get(room)
            if r is None:
                r = self._room_locked(room)
            role = r.resolve_read_role({'token': token})
            if role is None:
                self._api_error(403, 'Room access denied', {'code': 'access_denied'}); return
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        q: 'queue.Queue' = queue.Queue(maxsize=64)

        def write_event(event: Any) -> None:
            self.wfile.write(('data: ' + json.dumps(event, ensure_ascii=False) + '\n\n').encode('utf-8'))
            self.wfile.flush()

        with ROOMS_LOCK:
            r = self._room_locked(room)
            r.subscribers.append(q)
            initial = r.initial_events()
        try:
            for event in initial:
                write_event(event)
            last = time.time()
            while True:
                try:
                    item = q.get(timeout=15)
                    write_event(item)
                    last = time.time()
                except queue.Empty:
                    if time.time() - last >= 15:
                        self.wfile.write(b': keepalive\n\n'); self.wfile.flush(); last = time.time()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with ROOMS_LOCK:
                r = ROOMS.get(room)
                if r and q in r.subscribers:
                    r.subscribers.remove(q)
                if (r and not r.subscribers and r.version == 0
                        and r.legacy_state is None and not r.presence):
                    ROOMS.pop(room, None)


def _has(name: str) -> bool:
    try:
        __import__(name); return True
    except Exception:
        return False


def _safe_filename(name: str, ext: str) -> str:
    import re
    base = re.sub(r'[\\/:*?"<>|]+', '-', str(name or 'equation')).strip() or 'equation'
    return f'{base[:80]}.{ext}'


def make_server(host: str = '127.0.0.1', port: int = 8000, use_https: bool = False, quiet: bool = False, mcp_port: Optional[int] = None):
    class ReusableServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True
    srv = ReusableServer((host, port), EditorHandler)
    attach_handoff(srv)
    srv.quiet = quiet
    attach_equation_object_routes(srv, os.environ.get('FORMULARLY_OBJECT_SETTINGS'))
    if use_https:
        cert, key = _ensure_cert()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        try:
            ctx.load_cert_chain(certfile=cert, keyfile=key)
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        except Exception as exc:
            srv.server_close()
            raise RuntimeError(f'Could not start HTTPS with certificate {cert}: {exc}') from exc
        srv.cert_path = cert
    if mcp_port:
        mcp_srv = make_mcp_http_server(host, mcp_port)
        mcp_srv.quiet = quiet
        t = threading.Thread(target=mcp_srv.serve_forever, daemon=True)
        t.start()
        srv.mcp_server = mcp_srv
    return srv


def _restrict_key(path: Path) -> None:
    """Limit a private key to the current user where the OS supports it."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _cert_pair_loads(cert: Path, key: Path) -> bool:
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
        return True
    except (OSError, ssl.SSLError, ValueError):
        return False


def _temp_dir_inside(parent: Path, prefix: str) -> Path:
    try:
        return Path(tempfile.mkdtemp(prefix=prefix, dir=str(parent)))
    except OSError as exc:
        raise RuntimeError(
            f'Cannot write to {parent}: {exc}. '
            'Set FORMULARLY_HOME or FORMULARLY_TLS_DIR to a writable directory.'
        ) from exc


def _generate_cert(cert: Path, key: Path) -> tuple[str, str]:
    cert_dir = paths.ensure_dir(cert.parent)
    openssl = shutil.which('openssl')
    if openssl is None:
        raise RuntimeError(
            'Cannot generate an HTTPS certificate because OpenSSL was not found on PATH. '
            'Install OpenSSL, or supply an existing pair with FORMULARLY_TLS_CERT and FORMULARLY_TLS_KEY.'
        )
    tmp_dir = _temp_dir_inside(cert_dir, '.openssl-')
    try:
        tmp_cert = tmp_dir / cert.name
        tmp_key = tmp_dir / key.name
        cmd = [openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
               '-keyout', str(tmp_key), '-out', str(tmp_cert), '-days', '825',
               '-subj', '/CN=localhost',
               '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1']
        try:
            proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        except FileNotFoundError as exc:
            raise RuntimeError(
                'Cannot generate an HTTPS certificate because OpenSSL was not found. '
                'Install OpenSSL, or supply an existing pair with FORMULARLY_TLS_CERT and FORMULARLY_TLS_KEY.'
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f'OpenSSL timed out while generating a certificate in {cert_dir}.') from exc
        if proc.returncode != 0 or not tmp_cert.is_file() or not tmp_key.is_file():
            detail = proc.stderr.decode('utf-8', errors='replace').strip()
            raise RuntimeError(
                f'OpenSSL could not generate an HTTPS certificate in {cert_dir}: '
                f'{detail or "exit code " + str(proc.returncode)}'
            )
        _restrict_key(tmp_key)
        try:
            os.chmod(tmp_cert, 0o644)
        except OSError:
            pass
        try:
            os.replace(tmp_cert, cert)
            os.replace(tmp_key, key)
        except OSError as exc:
            raise RuntimeError(
                f'Could not install the HTTPS certificate in {cert_dir}: {exc}. '
                'Set FORMULARLY_HOME or FORMULARLY_TLS_DIR to a writable directory.'
            ) from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return str(cert), str(key)


def _ensure_cert():
    """Return ``(cert_path, key_path)`` for the local HTTPS server.

    ``FORMULARLY_TLS_CERT`` and ``FORMULARLY_TLS_KEY`` select an existing
    pair. Otherwise the pair is kept in the per-user certificate directory and
    created there on first use.
    """
    custom = paths.custom_tls_pair()
    if custom is not None:
        cert, key = custom
        for label, filename in (('Certificate', cert), ('Key', key)):
            if not filename.is_file():
                raise RuntimeError(
                    f'{label} file not found: {filename}. '
                    'Check FORMULARLY_TLS_CERT and FORMULARLY_TLS_KEY.'
                )
        if not _cert_pair_loads(cert, key):
            raise RuntimeError(
                f'The HTTPS certificate {cert} and key {key} could not be loaded; '
                'check that they are a matching PEM pair.'
            )
        return str(cert), str(key)

    cert, key = paths.tls_pair()
    if cert.is_file() and key.is_file() and _cert_pair_loads(cert, key):
        _restrict_key(key)
        return str(cert), str(key)

    return _generate_cert(cert, key)


def serve(host: str = '127.0.0.1', port: int = 8000, use_https: bool = False, open_browser: bool = False, quiet: bool = False, mcp_port: Optional[int] = None) -> int:
    srv = make_server(host, port, use_https=use_https, quiet=quiet, mcp_port=mcp_port)
    bound_port = srv.server_address[1]
    scheme = 'https' if use_https else 'http'
    url = f'{scheme}://{host}:{bound_port}/'
    instance = None
    try:
        instance = write_instance_state(srv, host, bound_port, scheme)
    except Exception as exc:
        if not quiet:
            print(f'  Warning: instance state file not written: {exc}')
    if not quiet:
        print(f'Formularly {__version__} -> {url}', flush=True)
        print(f'  MCP tools: {len(TOOLS)} | API: /api/health', flush=True)
        if mcp_port:
            print(f'  MCP HTTP endpoint: http://{host}:{mcp_port}/mcp', flush=True)
        if use_https:
            print('  HTTPS uses a self-signed development certificate (accept the browser warning).', flush=True)
            if getattr(srv, 'cert_path', None):
                print(f'  Certificate: {srv.cert_path}', flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nShutting down...')
    finally:
        srv.server_close()
        remove_instance_state(instance)
        if getattr(srv, 'mcp_server', None):
            srv.mcp_server.shutdown()
    return 0


# Signed equation links, opening mode and single-instance hand-off.
from .eqopen.server_api import api_for as open_api_for, install as install_open_routes
install_open_routes(EditorHandler)

__all__ = ['serve', 'make_server', 'EditorHandler']
