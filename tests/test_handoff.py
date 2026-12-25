"""Tests for the authenticated local handoff API, instance discovery and dispatcher."""
from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-handoff-test-")

from equation_editor import handoff
from equation_editor.handoff import (
    HandoffError, HandoffRegistry, build_handoff_url, parse_handoff_url,
    validate_document_path,
)
from equation_editor.server import make_server

EQE_PAYLOAD = {
    'format': 'equation-editor',
    'version': 1,
    'title': 'Quadratic formula',
    'latex': r'x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}',
    'ast': {'type': 'math', 'children': []},
    'description': 'Roots of a quadratic',
}


def write_eqe(path: Path, payload=None, encoding='utf-8') -> Path:
    path.write_text(json.dumps(payload or EQE_PAYLOAD, ensure_ascii=False), encoding=encoding)
    return path


def json_bytes(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode('utf-8')


def raw_request(port: int, method: str, path: str, body: bytes = None,
                headers: dict = None, timeout: float = 10.0):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        header_map = {key.lower(): value for key, value in response.getheaders()}
        return response.status, header_map, data
    finally:
        conn.close()


def json_request(port: int, method: str, path: str, payload=None, headers=None, timeout: float = 10.0):
    merged = {'Content-Type': 'application/json; charset=utf-8'}
    if headers:
        merged.update(headers)
    body = None if payload is None else json_bytes(payload)
    if body is not None:
        merged.setdefault('Content-Length', str(len(body)))
    status, header_map, data = raw_request(port, method, path, body=body, headers=merged, timeout=timeout)
    try:
        parsed = json.loads(data.decode('utf-8'))
    except Exception:
        parsed = None
    return status, header_map, parsed


class SSEReader:
    """Minimal SSE consumer for the event stream."""

    def __init__(self, port: int, client_id: str, origin: str = ''):
        self.events: 'queue.Queue[dict]' = queue.Queue()
        self._closed = threading.Event()
        self._conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        headers = {'Accept': 'text/event-stream'}
        if origin:
            headers['Origin'] = origin
        self._conn.request('GET', f'/api/handoff/events?client={client_id}', headers=headers)
        self.response = self._conn.getresponse()
        self.status = self.response.status
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def _read_loop(self):
        try:
            while not self._closed.is_set():
                line = self.response.readline()
                if not line:
                    break
                text = line.decode('utf-8', 'replace').rstrip('\r\n')
                if text.startswith('data: '):
                    try:
                        self.events.put(json.loads(text[6:]))
                    except json.JSONDecodeError:
                        pass
        except Exception:
            pass

    def next_event(self, timeout: float = 5.0) -> dict:
        return self.events.get(timeout=timeout)

    def close(self):
        self._closed.set()
        try:
            self.response.close()
        except Exception:
            pass
        try:
            self._conn.close()
        except Exception:
            pass


class HandoffTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._root = tempfile.mkdtemp(prefix='formularly-runtime-')
        cls._runtime = os.path.join(cls._root, 'runtime')
        cls._old_env = {
            key: os.environ.get(key)
            for key in (
                'FORMULARLY_RUNTIME_DIR', 'FORMULARLY_HOME', 'FORMULARLY_TLS_DIR',
                'FORMULARLY_TEMP_DIR', 'FORMULARLY_CONFIG_DIR', 'FORMULARLY_DATA_DIR',
                'FORMULARLY_CACHE_DIR', 'FORMULARLY_LOG_DIR',
            )
        }
        os.environ['FORMULARLY_RUNTIME_DIR'] = cls._runtime
        os.environ['FORMULARLY_HOME'] = os.path.join(cls._root, 'state')
        os.environ['FORMULARLY_TLS_DIR'] = os.path.join(cls._root, 'certificates')
        os.environ['FORMULARLY_TEMP_DIR'] = os.path.join(cls._root, 'tmp')
        os.environ['FORMULARLY_CONFIG_DIR'] = os.path.join(cls._root, 'config')
        os.environ['FORMULARLY_DATA_DIR'] = os.path.join(cls._root, 'data')
        os.environ['FORMULARLY_CACHE_DIR'] = os.path.join(cls._root, 'cache')
        os.environ['FORMULARLY_LOG_DIR'] = os.path.join(cls._root, 'logs')
        cls.srv = make_server('127.0.0.1', 0, quiet=True)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.port}'
        cls._keepalive_patch = mock.patch.object(handoff, 'SSE_KEEPALIVE_SECONDS', 0.2)
        cls._keepalive_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._keepalive_patch.stop()
        cls.srv.shutdown()
        cls.srv.server_close()
        for key, value in cls._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(cls._root, ignore_errors=True)

    def setUp(self):
        self.srv.handoffs = HandoffRegistry()
        self.tmp = tempfile.TemporaryDirectory(prefix='formularly-test-')
        self.addCleanup(self._cleanup_tmp)
        self.dir = Path(self.tmp.name)
        self.doc = write_eqe(self.dir / 'quadratic.eqe')
        self.token = self.srv.handoff_token

    def _cleanup_tmp(self):
        # On Windows a file can stay locked for a moment after the process
        # that wrote it exits; retry briefly before giving up.
        deadline = time.time() + 5.0
        while True:
            try:
                self.tmp.cleanup()
                return
            except PermissionError:
                if time.time() >= deadline:
                    self.tmp._finalizer.detach()  # type: ignore[attr-defined]
                    return
                time.sleep(0.1)
            except FileNotFoundError:
                return

    def auth(self, token=None, **extra):
        headers = {'Authorization': f'Bearer {token or self.token}'}
        headers.update(extra)
        return headers

    def open_payload(self, path=None, mode='panel', request_id=None, **extra):
        payload = {
            'request_id': request_id or handoff.uuid.uuid4().hex,
            'path': str(path or self.doc),
            'mode': mode,
            'issued_at': int(time.time()),
        }
        payload.update(extra)
        return payload

    def post_open(self, payload, headers=None, path='/api/handoff/open'):
        return json_request(self.port, 'POST', path, payload, headers=self.auth(**(headers or {})))


# ---------------------------------------------------------------------------
# Address parsing and path validation
# ---------------------------------------------------------------------------

class ParseUrlTests(HandoffTestCase):
    def test_build_and_parse_roundtrip_special_characters(self):
        target = self.dir / 'My Eq+1 #2 é.eqe'
        write_eqe(target)
        url = build_handoff_url(str(target), mode='window', origin='word', title='A title')
        parsed = parse_handoff_url(url)
        self.assertEqual(parsed['path'], str(target.resolve()))
        self.assertEqual(parsed['mode'], 'window')
        self.assertEqual(parsed['origin'], 'word')
        self.assertEqual(parsed['title'], 'A title')
        self.assertIsNone(parsed['request_id'])

    def test_parse_accepts_open_action_and_path_alias(self):
        query = urllib.parse.urlencode({'path': str(self.doc), 'mode': 'PANEL'})
        parsed = parse_handoff_url(f'formularly://open?{query}')
        self.assertEqual(parsed['action'], 'open')
        self.assertEqual(parsed['mode'], 'panel')
        self.assertEqual(parsed['path'], str(self.doc.resolve()))

    def test_parse_defaults_to_panel(self):
        query = urllib.parse.urlencode({'file': str(self.doc)})
        self.assertEqual(parse_handoff_url(f'formularly://edit?{query}')['mode'], 'panel')
        self.assertEqual(parse_handoff_url(f'formularly://edit?{query}', default_mode='window')['mode'], 'window')

    def test_parse_strips_surrounding_quotes(self):
        url = '"' + build_handoff_url(str(self.doc)) + '"'
        self.assertEqual(parse_handoff_url(url)['path'], str(self.doc.resolve()))

    def test_parse_accepts_request_id(self):
        rid = 'a' * 32
        query = urllib.parse.urlencode({'file': str(self.doc), 'id': rid})
        self.assertEqual(parse_handoff_url(f'formularly://edit?{query}')['request_id'], rid)

    def test_parse_rejects_bad_inputs(self):
        good = urllib.parse.urlencode({'file': str(self.doc)})
        cases = [
            ('', 'invalid_url'),
            ('   ', 'invalid_url'),
            (f'http://edit?{good}', 'unsupported_scheme'),
            (f'file://{self.doc}', 'unsupported_scheme'),
            (f'formularly://save?{good}', 'invalid_action'),
            (f'formularly://user@edit?{good}', 'invalid_url'),
            (f'formularly://edit/x?{good}', 'invalid_url'),
            (f'formularly://edit?{good}#frag', 'invalid_url'),
            ('formularly://edit', 'missing_parameter'),
            ('formularly://edit?mode=panel', 'missing_parameter'),
            (f'formularly://edit?{good}&mode=panel&mode=window', 'duplicate_parameter'),
            (f'formularly://edit?{good}&extra=1', 'unknown_parameter'),
            (f'formularly://edit?{good}&path={urllib.parse.quote(str(self.doc))}', 'duplicate_parameter'),
            (f'formularly://edit?{good}&mode=sideways', 'invalid_mode'),
            (f'formularly://edit?id={good}', 'missing_parameter'),
            (f'formularly://edit?{good}&id=zzz', 'invalid_request_id'),
            (f'formularly://edit?file={urllib.parse.quote(str(self.doc))}&title=' + 'x' * 300, 'invalid_parameter'),
        ]
        for url, code in cases:
            with self.subTest(url=url[:80]):
                with self.assertRaises(HandoffError) as ctx:
                    parse_handoff_url(url)
                self.assertEqual(ctx.exception.code, code)

    def test_parse_rejects_relative_path_and_control_characters(self):
        query = urllib.parse.urlencode({'file': 'relative/eq.eqe'})
        with self.assertRaises(HandoffError) as ctx:
            parse_handoff_url(f'formularly://edit?{query}')
        self.assertEqual(ctx.exception.code, 'relative_path')
        with self.assertRaises(HandoffError) as ctx:
            parse_handoff_url(f'formularly://edit?file={self.doc}\x00')
        self.assertEqual(ctx.exception.code, 'invalid_url')
        with self.assertRaises(HandoffError) as ctx:
            parse_handoff_url(f'formularly://edit?file={self.doc}&title=a\nb')
        self.assertEqual(ctx.exception.code, 'invalid_url')

    def test_build_rejects_invalid_arguments(self):
        with self.assertRaises(HandoffError):
            build_handoff_url(str(self.doc), mode='bogus')
        with self.assertRaises(HandoffError):
            build_handoff_url(str(self.doc), action='bogus')


class ValidatePathTests(HandoffTestCase):
    def test_accepts_allowed_extensions(self):
        for ext in ('.eqe', '.json', '.tex', '.latex', '.txt', '.mml', '.xml', '.EQE'):
            target = self.dir / f'sample{ext}'
            target.write_text('x', encoding='utf-8')
            with self.subTest(ext=ext):
                self.assertEqual(validate_document_path(str(target)), target.resolve())

    def test_rejects_disallowed_extension(self):
        target = self.dir / 'payload.exe'
        target.write_bytes(b'MZ')
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path(str(target))
        self.assertEqual(ctx.exception.code, 'unsupported_file_type')
        self.assertEqual(ctx.exception.status, 415)

    def test_rejects_directory_and_missing_file(self):
        folder = self.dir / 'folder.eqe'
        folder.mkdir()
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path(str(folder))
        self.assertEqual(ctx.exception.code, 'not_a_file')
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path(str(self.dir / 'missing.eqe'))
        self.assertEqual(ctx.exception.code, 'file_not_found')
        self.assertEqual(ctx.exception.status, 404)

    def test_relative_path_rules(self):
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path('quadratic.eqe')
        self.assertEqual(ctx.exception.code, 'relative_path')
        self.assertEqual(validate_document_path('quadratic.eqe', allow_relative=True, base_dir=self.dir), self.doc.resolve())

    def test_file_urls(self):
        uri = self.doc.as_uri()
        self.assertEqual(validate_document_path(uri), self.doc.resolve())
        local = 'file://localhost' + uri[len('file:'):]
        self.assertEqual(validate_document_path(local), self.doc.resolve())
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path('file://remote.example/share/eq.eqe')
        self.assertEqual(ctx.exception.code, 'invalid_path')
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path(uri + '?download=1')
        self.assertEqual(ctx.exception.code, 'invalid_path')

    def test_rejects_control_characters_and_empty(self):
        for value in ('', str(self.doc) + '\x00', str(self.doc) + '\x01'):
            with self.subTest(value=repr(value)[:40]):
                with self.assertRaises(HandoffError) as ctx:
                    validate_document_path(value)
                self.assertEqual(ctx.exception.code, 'invalid_path')

    def test_rejects_oversize_document(self):
        with mock.patch.object(handoff, 'MAX_DOCUMENT_BYTES', 8):
            with self.assertRaises(HandoffError) as ctx:
                validate_document_path(str(self.doc))
            self.assertEqual(ctx.exception.code, 'file_too_large')
            self.assertEqual(ctx.exception.status, 413)

    def test_rejects_runtime_state_file(self):
        state = handoff.state_path()
        state.write_text('{}', encoding='utf-8')
        self.addCleanup(lambda: state.unlink() if state.exists() else None)
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path(str(state))
        self.assertEqual(ctx.exception.code, 'forbidden_path')
        self.assertEqual(ctx.exception.status, 403)

    def test_symlink_uses_resolved_extension(self):
        target = self.dir / 'secret.bin'
        target.write_bytes(b'data')
        link = self.dir / 'looks-like.eqe'
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest('symbolic links are not available')
        with self.assertRaises(HandoffError) as ctx:
            validate_document_path(str(link))
        self.assertEqual(ctx.exception.code, 'unsupported_file_type')

    def test_read_document_encoding_and_hash(self):
        raw = self.doc.read_bytes()
        text, digest, size = handoff.read_document(self.doc)
        self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
        self.assertEqual(size, len(raw))
        self.assertIn('Quadratic formula', text)
        bad = self.dir / 'bad.txt'
        bad.write_bytes(b'\xff\xfe\x00\x80')
        with self.assertRaises(HandoffError) as ctx:
            handoff.read_document(bad)
        self.assertEqual(ctx.exception.code, 'invalid_encoding')
        bom = self.dir / 'bom.eqe'
        bom.write_bytes(b'\xef\xbb\xbf' + json_bytes(EQE_PAYLOAD))
        text, _digest, _size = handoff.read_document(bom)
        self.assertFalse(text.startswith('\ufeff'))
        self.assertEqual(json.loads(text)['title'], 'Quadratic formula')

    def test_document_format(self):
        self.assertEqual(handoff.document_format('a.eqe'), 'eqe')
        self.assertEqual(handoff.document_format('a.JSON'), 'eqe')
        self.assertEqual(handoff.document_format('a.mml'), 'mathml')
        self.assertEqual(handoff.document_format('a.xml'), 'mathml')
        self.assertEqual(handoff.document_format('a.tex'), 'latex')


# ---------------------------------------------------------------------------
# Instance state file
# ---------------------------------------------------------------------------

class StateFileTests(HandoffTestCase):
    def test_write_read_ping_remove_roundtrip(self):
        state = handoff.write_instance_state(self.srv, '127.0.0.1', self.port, 'http')
        path = handoff.state_path()
        try:
            self.assertTrue(path.exists())
            if os.name != 'nt':
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            loaded = handoff.read_instance_state()
            self.assertEqual(loaded.instance_id, state.instance_id)
            self.assertEqual(loaded.token, self.token)
            self.assertEqual(loaded.port, self.port)
            self.assertEqual(loaded.version, handoff.__version__)
            self.assertTrue(handoff.ping_instance(loaded))
            self.assertEqual(handoff.discover_instance().instance_id, state.instance_id)
        finally:
            removed = handoff.remove_instance_state(state)
        self.assertTrue(removed)
        self.assertFalse(path.exists())
        self.assertIsNone(handoff.read_instance_state())
        self.assertIsNone(handoff.discover_instance())

    def test_atomic_write_leaves_only_state_file(self):
        state = handoff.write_instance_state(self.srv, '127.0.0.1', self.port, 'http')
        self.addCleanup(lambda: handoff.remove_instance_state(state))
        entries = sorted(p.name for p in handoff.runtime_dir().iterdir())
        self.assertEqual(entries, [handoff.STATE_FILENAME])

    @unittest.skipIf(os.name == 'nt', 'POSIX permission bits')
    def test_rejects_world_readable_state_file(self):
        state = handoff.write_instance_state(self.srv, '127.0.0.1', self.port, 'http')
        self.addCleanup(lambda: handoff.remove_instance_state(state))
        os.chmod(handoff.state_path(), 0o644)
        with self.assertRaises(HandoffError) as ctx:
            handoff.read_instance_state()
        self.assertEqual(ctx.exception.code, 'unsafe_state_file')
        with self.assertRaises(HandoffError) as ctx:
            handoff.discover_instance()
        self.assertEqual(ctx.exception.code, 'unsafe_state_file')

    def test_rejects_symlinked_state_file(self):
        target = self.dir / 'elsewhere.json'
        target.write_text('{}', encoding='utf-8')
        path = handoff.state_path()
        path.unlink(missing_ok=True)
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest('symbolic links are not available')
        self.addCleanup(lambda: path.unlink() if path.exists() or path.is_symlink() else None)
        with self.assertRaises(HandoffError) as ctx:
            handoff.read_instance_state()
        self.assertEqual(ctx.exception.code, 'unsafe_state_file')

    def test_invalid_state_contents(self):
        path = handoff.state_path()
        self.addCleanup(lambda: path.unlink() if path.exists() else None)
        path.write_text('not json', encoding='utf-8')
        if os.name != 'nt':
            os.chmod(path, 0o600)
        with self.assertRaises(HandoffError) as ctx:
            handoff.read_instance_state()
        self.assertEqual(ctx.exception.code, 'invalid_state_file')
        self.assertIsNone(handoff.discover_instance())

        base = {
            'format': handoff.STATE_FORMAT, 'instance_id': 'b' * 32, 'pid': 1234,
            'host': '127.0.0.1', 'port': 8760, 'scheme': 'http',
            'token': 'x' * 40, 'version': '0.4.1.0', 'started_at': 1.0,
        }
        bad_variants = [
            {**base, 'format': 'other'},
            {**base, 'instance_id': 'short'},
            {**base, 'token': 'tiny'},
            {**base, 'host': 'example.com'},
            {**base, 'port': 0},
            {**base, 'port': 70000},
            {**base, 'scheme': 'ftp'},
            {**base, 'pid': 0},
        ]
        for payload in bad_variants:
            with self.subTest(payload=payload):
                path.write_text(json.dumps(payload), encoding='utf-8')
                if os.name != 'nt':
                    os.chmod(path, 0o600)
                with self.assertRaises(HandoffError) as ctx:
                    handoff.read_instance_state()
                self.assertEqual(ctx.exception.code, 'invalid_state_file')

    def test_remove_does_not_delete_newer_instance(self):
        original_token = self.srv.handoff_token
        original_id = self.srv.handoff_instance_id
        self.addCleanup(setattr, self.srv, 'handoff_token', original_token)
        self.addCleanup(setattr, self.srv, 'handoff_instance_id', original_id)
        first = handoff.write_instance_state(self.srv, '127.0.0.1', self.port, 'http')
        self.srv.handoff_token = 'tok-' + 'y' * 40
        self.srv.handoff_instance_id = 'c' * 32
        second = handoff.write_instance_state(self.srv, '127.0.0.1', self.port, 'http')
        self.addCleanup(lambda: handoff.remove_instance_state(second))
        self.assertFalse(handoff.remove_instance_state(first))
        self.assertTrue(handoff.state_path().exists())
        self.assertTrue(handoff.remove_instance_state(second))
        self.assertFalse(handoff.state_path().exists())

    def test_tokens_are_unique_per_server(self):
        other = make_server('127.0.0.1', 0, quiet=True)
        try:
            self.assertNotEqual(other.handoff_token, self.srv.handoff_token)
            self.assertGreaterEqual(len(other.handoff_token), 32)
            self.assertNotEqual(other.handoff_instance_id, self.srv.handoff_instance_id)
        finally:
            other.server_close()

    def test_dead_instance_is_not_discovered(self):
        dead = handoff.InstanceState(instance_id='e' * 32, pid=999999, host='127.0.0.1', port=1,
                                    scheme='http', token='z' * 40, version=handoff.__version__,
                                    started_at=0.0)
        handoff._atomic_write_json(handoff.state_path(), dead.to_dict())
        self.addCleanup(lambda: handoff.state_path().unlink() if handoff.state_path().exists() else None)
        self.assertFalse(handoff.ping_instance(dead, timeout=0.3))
        self.assertIsNone(handoff.discover_instance())


# ---------------------------------------------------------------------------
# Registry unit tests
# ---------------------------------------------------------------------------

class RegistryTests(HandoffTestCase):
    def registry(self, **kwargs):
        return HandoffRegistry(**kwargs)

    def test_submit_get_ack(self):
        reg = self.registry()
        rid = handoff.uuid.uuid4().hex
        record, delivered, client = reg.submit(path=self.doc, mode='panel', title='', origin='word',
                                               request_id=rid, issued_at=time.time())
        self.assertEqual(record.id, rid)
        self.assertEqual(delivered, 0)
        self.assertIsNone(client)
        self.assertEqual(record.format, 'eqe')
        self.assertEqual(record.sha256, hashlib.sha256(self.doc.read_bytes()).hexdigest())
        fetched = reg.get(rid)
        self.assertEqual(fetched.text, self.doc.read_text(encoding='utf-8'))
        self.assertTrue(reg.ack(rid))
        self.assertFalse(reg.ack(rid))
        with self.assertRaises(HandoffError) as ctx:
            reg.get(rid)
        self.assertEqual(ctx.exception.status, 404)

    def test_replay_and_stale_clock(self):
        reg = self.registry()
        rid = handoff.uuid.uuid4().hex
        now = time.time()
        reg.submit(path=self.doc, mode='panel', title='', origin='', request_id=rid, issued_at=now)
        with self.assertRaises(HandoffError) as ctx:
            reg.submit(path=self.doc, mode='panel', title='', origin='', request_id=rid, issued_at=now)
        self.assertEqual(ctx.exception.code, 'replayed_request')
        self.assertEqual(ctx.exception.status, 409)
        for issued in (now - handoff.CLOCK_SKEW_SECONDS - 50, now + handoff.CLOCK_SKEW_SECONDS + 50):
            with self.assertRaises(HandoffError) as ctx:
                reg.submit(path=self.doc, mode='panel', title='', origin='',
                           request_id=handoff.uuid.uuid4().hex, issued_at=issued)
            self.assertEqual(ctx.exception.code, 'request_expired')
        for bad in ('xyz', 'A' * 32, 123):
            with self.assertRaises(HandoffError) as ctx:
                reg.submit(path=self.doc, mode='panel', title='', origin='', request_id=bad, issued_at=now)
            self.assertEqual(ctx.exception.code, 'invalid_request_id')
        with self.assertRaises(HandoffError) as ctx:
            reg.submit(path=self.doc, mode='panel', title='', origin='',
                       request_id=handoff.uuid.uuid4().hex, issued_at='now')
        self.assertEqual(ctx.exception.code, 'invalid_issued_at')

    def test_record_expiry_and_replay_expiry(self):
        reg = self.registry(ttl=0.05, replay_ttl=0.12)
        rid = handoff.uuid.uuid4().hex
        now = time.time()
        reg.submit(path=self.doc, mode='panel', title='', origin='', request_id=rid, issued_at=now)
        time.sleep(0.08)
        with self.assertRaises(HandoffError) as ctx:
            reg.get(rid)
        self.assertEqual(ctx.exception.code, 'unknown_request')
        self.assertEqual(reg.pending_count(), 0)
        time.sleep(0.1)
        reg.submit(path=self.doc, mode='panel', title='', origin='', request_id=rid, issued_at=now)
        self.assertEqual(reg.get(rid).id, rid)

    def test_pending_limits(self):
        reg = self.registry()
        with mock.patch.object(handoff, 'MAX_PENDING_REQUESTS', 2):
            ids = []
            for _ in range(2):
                rid = handoff.uuid.uuid4().hex
                ids.append(rid)
                reg.submit(path=self.doc, mode='panel', title='', origin='', request_id=rid, issued_at=time.time())
            with self.assertRaises(HandoffError) as ctx:
                reg.submit(path=self.doc, mode='panel', title='', origin='',
                           request_id=handoff.uuid.uuid4().hex, issued_at=time.time())
            self.assertEqual(ctx.exception.code, 'too_many_requests')
            self.assertEqual(ctx.exception.status, 429)
        with mock.patch.object(handoff, 'MAX_PENDING_BYTES', 8):
            reg2 = self.registry()
            with self.assertRaises(HandoffError) as ctx:
                reg2.submit(path=self.doc, mode='panel', title='', origin='',
                            request_id=handoff.uuid.uuid4().hex, issued_at=time.time())
            self.assertEqual(ctx.exception.code, 'too_many_requests')

    def test_panel_targets_most_recently_active_window(self):
        reg = self.registry()
        first = reg.subscribe('1' * 32)
        second = reg.subscribe('2' * 32)
        self.assertEqual(reg.subscriber_count(), 2)
        self.assertTrue(reg.touch('1' * 32))
        self.assertFalse(reg.touch('3' * 32))
        rid = handoff.uuid.uuid4().hex
        record, delivered, client = reg.submit(path=self.doc, mode='panel', title='', origin='',
                                               request_id=rid, issued_at=time.time())
        self.assertEqual(delivered, 1)
        self.assertEqual(client, '1' * 32)
        event = first.inbox.get_nowait()
        self.assertEqual(event['type'], 'open')
        self.assertEqual(event['request']['id'], rid)
        self.assertTrue(second.inbox.empty())
        self.assertEqual(record.claimed_by, '1' * 32)

    def test_closed_subscriber_is_skipped(self):
        reg = self.registry()
        first = reg.subscribe('7' * 32)
        second = reg.subscribe('8' * 32)
        self.assertTrue(reg.touch('7' * 32))
        first.closed = True
        rid = handoff.uuid.uuid4().hex
        _record, delivered, client = reg.submit(path=self.doc, mode='panel', title='', origin='',
                                                request_id=rid, issued_at=time.time())
        self.assertEqual(delivered, 1)
        self.assertEqual(client, '8' * 32)
        self.assertTrue(first.inbox.empty())
        self.assertEqual(second.inbox.get_nowait()['request']['id'], rid)

    def test_window_mode_returns_open_url_without_delivery(self):
        reg = self.registry()
        sub = reg.subscribe('4' * 32)
        rid = handoff.uuid.uuid4().hex
        record, delivered, client = reg.submit(path=self.doc, mode='window', title='', origin='',
                                               request_id=rid, issued_at=time.time())
        self.assertEqual(delivered, 0)
        self.assertIsNone(client)
        self.assertIsNone(record.claimed_by)
        self.assertTrue(sub.inbox.empty())

    def test_subscriber_reconnect_and_close(self):
        reg = self.registry()
        first = reg.subscribe('5' * 32)
        second = reg.subscribe('5' * 32)
        self.assertTrue(first.closed)
        self.assertEqual(reg.subscriber_count(), 1)
        reg.unsubscribe('5' * 32, first)
        self.assertEqual(reg.subscriber_count(), 1)
        reg.unsubscribe('5' * 32, second)
        self.assertEqual(reg.subscriber_count(), 0)
        with self.assertRaises(HandoffError) as ctx:
            reg.subscribe('not-a-client')
        self.assertEqual(ctx.exception.code, 'invalid_client_id')

    def test_queue_overflow_keeps_latest_events(self):
        reg = self.registry()
        sub = reg.subscribe('6' * 32)
        for index in range(70):
            self.assertTrue(sub.enqueue({'type': 'tick', 'n': index}))
        items = []
        while not sub.inbox.empty():
            items.append(sub.inbox.get_nowait())
        self.assertEqual(len(items), 64)
        self.assertEqual(items[-1]['n'], 69)

    def test_concurrent_submit_same_request_id(self):
        reg = self.registry()
        rid = handoff.uuid.uuid4().hex
        barrier = threading.Barrier(8)
        outcomes = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            try:
                reg.submit(path=self.doc, mode='panel', title='', origin='', request_id=rid, issued_at=time.time())
                outcome = 'ok'
            except HandoffError as exc:
                outcome = exc.code
            with lock:
                outcomes.append(outcome)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(outcomes.count('ok'), 1)
        self.assertEqual(outcomes.count('replayed_request'), 7)


# ---------------------------------------------------------------------------
# HTTP API: authentication, origin, host and validation
# ---------------------------------------------------------------------------

class HttpApiTests(HandoffTestCase):
    def test_ping_and_host_header(self):
        status, _headers, payload = json_request(self.port, 'GET', '/api/handoff/ping', headers={})
        self.assertEqual(status, 200)
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['instance_id'], self.srv.handoff_instance_id)
        self.assertEqual(payload['version'], handoff.__version__)
        status, _headers, payload = raw_request(self.port, 'GET', '/api/handoff/ping',
                                                headers={'Host': f'evil.example:{self.port}'})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(payload)['code'], 'host_not_allowed')
        status, _headers, payload = raw_request(self.port, 'GET', '/api/handoff/ping',
                                                headers={'Host': f'127.0.0.1:{self.port + 1}'})
        self.assertEqual(status, 403)
        status, _headers, payload = raw_request(self.port, 'GET', '/api/handoff/ping',
                                                headers={'Host': f'localhost:{self.port}'})
        self.assertEqual(status, 200)

    def test_open_requires_bearer_token(self):
        payload = self.open_payload()
        cases = [
            {},
            {'Authorization': 'Bearer wrong-token-value'},
            {'Authorization': 'Basic dXNlcjpwYXNz'},
            {'Authorization': 'Bearer '},
            {'Authorization': self.token},
        ]
        for headers in cases:
            with self.subTest(headers=headers):
                status, header_map, body = json_request(self.port, 'POST', '/api/handoff/open', payload, headers=headers)
                self.assertEqual(status, 401)
                self.assertEqual(body['code'], 'authentication_failed')
                self.assertIn('bearer', header_map.get('www-authenticate', '').lower())

    def test_open_rejects_token_in_query(self):
        payload = self.open_payload()
        status, _headers, body = json_request(
            self.port, 'POST', f'/api/handoff/open?token={self.token}', payload,
            headers=self.auth())
        self.assertEqual(status, 400)
        self.assertEqual(body['code'], 'token_in_url')
        self.assertEqual(self.srv.handoffs.pending_count(), 0)

    def test_open_rejects_foreign_origin_headers(self):
        payload = self.open_payload()
        bad_headers = [
            {'Origin': 'http://evil.example'},
            {'Origin': 'null'},
            {'Origin': f'http://127.0.0.1:{self.port + 1}'},
            {'Referer': 'http://evil.example/page'},
            {'Sec-Fetch-Site': 'cross-site'},
            {'Sec-Fetch-Site': 'same-site'},
        ]
        for extra in bad_headers:
            with self.subTest(extra=extra):
                status, _headers, body = self.post_open(payload, headers=extra)
                self.assertEqual(status, 403)
                self.assertEqual(body['code'], 'forbidden_origin')
        good = {'Origin': f'http://127.0.0.1:{self.port}', 'Sec-Fetch-Site': 'same-origin'}
        status, _headers, body = self.post_open(payload, headers=good)
        self.assertEqual(status, 200, body)
        self.assertTrue(body['ok'])
        good_localhost = {'Origin': f'http://localhost:{self.port}'}
        status, _headers, body = self.post_open(self.open_payload(), headers=good_localhost)
        self.assertEqual(status, 200, body)

    def test_refused_requests_always_receive_their_reply(self):
        # A refusal is sent before the body is read; the server must still
        # read the body so the connection is not reset and the reply is lost
        # (measured on Windows: 4-30 % of these replies were lost).
        payload = self.open_payload(pad='p' * 20000)
        for _ in range(100):
            status, _headers, body = self.post_open(payload, headers={'Origin': 'http://evil.example'})
            self.assertEqual(status, 403)
            self.assertEqual(body['code'], 'forbidden_origin')
            status, _headers, body = self.post_open(payload, headers={'Authorization': 'Bearer wrong'})
            self.assertEqual(status, 401)
            self.assertEqual(body['code'], 'authentication_failed')

    def test_unread_body_is_discarded_within_its_limit(self):
        def fake(length, read=False):
            return types.SimpleNamespace(
                headers={'Content-Length': str(length)}, rfile=io.BytesIO(b'x' * length),
                close_connection=False, _handoff_body_read=read)
        small = fake(5000)
        handoff._discard_unread_body(small)
        self.assertEqual(small.rfile.tell(), 5000)
        self.assertFalse(small.close_connection)
        already = fake(5000, read=True)
        handoff._discard_unread_body(already)
        self.assertEqual(already.rfile.tell(), 0)
        large = fake(handoff.DISCARD_BODY_LIMIT + 1)
        handoff._discard_unread_body(large)
        self.assertEqual(large.rfile.tell(), 0)
        self.assertTrue(large.close_connection)

    def test_preflight_is_not_granted(self):
        status, header_map, _body = raw_request(
            self.port, 'OPTIONS', '/api/handoff/open',
            headers={'Origin': 'http://evil.example', 'Access-Control-Request-Method': 'POST',
                     'Access-Control-Request-Headers': 'authorization, content-type'})
        self.assertNotEqual(status, 200)
        self.assertNotIn('access-control-allow-origin', header_map)

    def test_open_content_type_and_json_validation(self):
        body = json_bytes(self.open_payload())
        for ctype in ('text/plain', 'application/x-www-form-urlencoded', ''):
            headers = self.auth(**{'Content-Type': ctype})
            status, _hm, data = raw_request(self.port, 'POST', '/api/handoff/open', body=body, headers=headers)
            self.assertEqual(status, 415, ctype)
            self.assertEqual(json.loads(data)['code'], 'unsupported_media_type')
        cases = [
            (b'not json', 'invalid_json'),
            (b'', 'invalid_json'),
            (b'[]', 'invalid_body'),
            (b'"text"', 'invalid_body'),
        ]
        for raw, code in cases:
            headers = self.auth(**{'Content-Type': 'application/json'})
            status, _hm, data = raw_request(self.port, 'POST', '/api/handoff/open', body=raw, headers=headers)
            self.assertEqual(status, 400, raw)
            self.assertEqual(json.loads(data)['code'], code)

    def test_open_field_validation(self):
        base = self.open_payload()
        cases = [
            ({**base, 'extra': 1}, 'unknown_field'),
            ({k: v for k, v in base.items() if k != 'request_id'}, 'missing_field'),
            ({k: v for k, v in base.items() if k != 'path'}, 'missing_field'),
            ({k: v for k, v in base.items() if k != 'issued_at'}, 'missing_field'),
            ({**base, 'path': 42}, 'invalid_path'),
            ({**base, 'mode': 'popup'}, 'invalid_mode'),
            ({**base, 'title': 7}, 'invalid_parameter'),
            ({**base, 'origin': 'bad origin!'}, 'invalid_parameter'),
            ({**base, 'issued_at': int(time.time()) - 3600}, 'request_expired'),
            ({**base, 'issued_at': 'yesterday'}, 'invalid_issued_at'),
            ({**base, 'request_id': 'ABC'}, 'invalid_request_id'),
        ]
        for payload, code in cases:
            with self.subTest(code=code, payload=payload):
                status, _headers, body = self.post_open(payload)
                self.assertEqual(status, 400, body)
                self.assertEqual(body['code'], code)

    def test_open_path_errors_map_to_status_codes(self):
        disallowed = self.dir / 'payload.exe'
        disallowed.write_bytes(b'MZ')
        cases = [
            (str(self.dir / 'missing.eqe'), 404, 'file_not_found'),
            (str(disallowed), 415, 'unsupported_file_type'),
            ('relative.eqe', 400, 'relative_path'),
            (str(self.doc) + '\x00', 400, 'invalid_path'),
        ]
        for path, status_expected, code in cases:
            with self.subTest(path=path[:60]):
                status, _headers, body = self.post_open(self.open_payload(path=path))
                self.assertEqual(status, status_expected, body)
                self.assertEqual(body['code'], code)

    def test_open_rejects_oversize_and_missing_length(self):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.putrequest('POST', '/api/handoff/open', skip_host=True)
            conn.putheader('Host', f'127.0.0.1:{self.port}')
            conn.putheader('Authorization', f'Bearer {self.token}')
            conn.putheader('Content-Type', 'application/json')
            conn.putheader('Content-Length', str(handoff.MAX_REQUEST_BYTES + 10))
            conn.endheaders()
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, 413)
            self.assertEqual(json.loads(data)['code'], 'request_too_large')
        finally:
            conn.close()
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.putrequest('POST', '/api/handoff/open', skip_host=True)
            conn.putheader('Host', f'127.0.0.1:{self.port}')
            conn.putheader('Authorization', f'Bearer {self.token}')
            conn.putheader('Content-Type', 'application/json')
            conn.endheaders()
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, 411)
            self.assertEqual(json.loads(data)['code'], 'length_required')
        finally:
            conn.close()

    def test_open_replay_is_rejected(self):
        payload = self.open_payload()
        status, _headers, body = self.post_open(payload)
        self.assertEqual(status, 200, body)
        status, _headers, body = self.post_open(payload)
        self.assertEqual(status, 409)
        self.assertEqual(body['code'], 'replayed_request')
        status, _headers, body = self.post_open(self.open_payload())
        self.assertEqual(status, 200, body)

    def test_panel_delivery_document_and_ack_flow(self):
        client_id = 'a1' * 16
        reader = SSEReader(self.port, client_id, origin=f'http://127.0.0.1:{self.port}')
        self.addCleanup(reader.close)
        self.assertEqual(reader.status, 200)
        hello = reader.next_event()
        self.assertEqual(hello['type'], 'hello')
        self.assertEqual(hello['client_id'], client_id)

        status, _headers, body = self.post_open(self.open_payload(mode='panel', origin='word'))
        self.assertEqual(status, 200, body)
        self.assertEqual(body['action'], 'delivered')
        self.assertEqual(body['delivered'], 1)
        self.assertEqual(body['client_id'], client_id)
        request_id = body['request_id']
        self.assertEqual(body['window_url'], f'http://127.0.0.1:{self.port}/?handoff={request_id}')

        event = reader.next_event()
        self.assertEqual(event['type'], 'open')
        self.assertEqual(event['request']['id'], request_id)
        self.assertEqual(event['request']['origin'], 'word')
        self.assertEqual(event['request']['name'], 'quadratic.eqe')
        self.assertNotIn('text', event['request'])

        status, _headers, doc = json_request(
            self.port, 'GET', f'/api/handoff/requests/{request_id}/document',
            headers={'Origin': f'http://127.0.0.1:{self.port}'})
        self.assertEqual(status, 200, doc)
        self.assertTrue(doc['ok'])
        self.assertEqual(doc['format'], 'eqe')
        self.assertEqual(json.loads(doc['text'])['title'], 'Quadratic formula')
        self.assertEqual(doc['sha256'], hashlib.sha256(self.doc.read_bytes()).hexdigest())
        self.assertEqual(doc['path'], str(self.doc.resolve()))

        status, _headers, ack = json_request(self.port, 'POST', f'/api/handoff/requests/{request_id}/ack', {},
                                             headers={'Origin': f'http://127.0.0.1:{self.port}'})
        self.assertEqual(status, 200)
        self.assertTrue(ack['removed'])
        status, _headers, body = json_request(self.port, 'GET', f'/api/handoff/requests/{request_id}/document')
        self.assertEqual(status, 404)
        self.assertEqual(body['code'], 'unknown_request')
        status, _headers, ack = json_request(self.port, 'POST', f'/api/handoff/requests/{request_id}/ack', {})
        self.assertFalse(ack['removed'])

    def test_open_without_window_returns_open_url(self):
        status, _headers, body = self.post_open(self.open_payload(mode='panel'))
        self.assertEqual(status, 200, body)
        self.assertEqual(body['action'], 'open_url')
        self.assertEqual(body['delivered'], 0)
        self.assertEqual(body['window_url'], f'http://127.0.0.1:{self.port}/?handoff={body["request_id"]}')

    def test_window_mode_always_opens_url(self):
        reader = SSEReader(self.port, 'b2' * 16)
        self.addCleanup(reader.close)
        reader.next_event()
        status, _headers, body = self.post_open(self.open_payload(mode='window'))
        self.assertEqual(status, 200, body)
        self.assertEqual(body['action'], 'open_url')
        self.assertEqual(body['mode'], 'window')
        with self.assertRaises(queue.Empty):
            reader.next_event(timeout=0.4)

    def test_activity_selects_target_window(self):
        first_id, second_id = 'c3' * 16, 'd4' * 16
        first = SSEReader(self.port, first_id)
        second = SSEReader(self.port, second_id)
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        first.next_event()
        second.next_event()
        status, _headers, body = json_request(
            self.port, 'POST', '/api/handoff/activity', {'client_id': first_id},
            headers={'Origin': f'http://127.0.0.1:{self.port}'})
        self.assertEqual(status, 200, body)
        self.assertTrue(body['known'])
        status, _headers, body = self.post_open(self.open_payload(mode='panel'))
        self.assertEqual(body['client_id'], first_id)
        self.assertEqual(first.next_event()['request']['id'], body['request_id'])
        with self.assertRaises(queue.Empty):
            second.next_event(timeout=0.3)

        status, _headers, body = json_request(
            self.port, 'POST', '/api/handoff/activity', {'client_id': second_id},
            headers={'Origin': f'http://127.0.0.1:{self.port}'})
        self.assertTrue(body['known'])
        status, _headers, body = self.post_open(self.open_payload(mode='panel'))
        self.assertEqual(body['client_id'], second_id)
        self.assertEqual(second.next_event()['request']['id'], body['request_id'])

    def test_activity_and_document_endpoints_require_same_origin(self):
        status, _headers, body = json_request(
            self.port, 'POST', '/api/handoff/activity', {'client_id': 'e5' * 16},
            headers={'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)
        self.assertEqual(body['code'], 'forbidden_origin')
        status, _headers, body = json_request(
            self.port, 'POST', '/api/handoff/activity', {'client_id': 'e5' * 16},
            headers={'Origin': f'http://127.0.0.1:{self.port}', 'Content-Type': 'text/plain'})
        self.assertEqual(status, 415)
        status, _headers, body = json_request(self.port, 'POST', '/api/handoff/activity', {'client_id': 'e5' * 16},
                                              headers={'Content-Type': 'application/json'})
        self.assertEqual(status, 200)
        self.assertFalse(body['known'])

        status, _headers, body = self.post_open(self.open_payload())
        self.assertEqual(status, 200)
        request_id = body['request_id']
        status, _headers, body = json_request(
            self.port, 'GET', f'/api/handoff/requests/{request_id}/document',
            headers={'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)
        status, _headers, body = json_request(
            self.port, 'POST', f'/api/handoff/requests/{request_id}/ack', {},
            headers={'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)
        status, _headers, body = raw_request(
            self.port, 'GET', f'/api/handoff/requests/{request_id}/document',
            headers={'Host': 'evil.example'})
        self.assertEqual(status, 403)

    def test_malformed_request_ids_and_unknown_endpoints(self):
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/requests/../etc/document')
        self.assertEqual(status, 404)
        self.assertEqual(body['code'], 'unknown_endpoint')
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/requests/..%2f..%2fetc/document')
        self.assertEqual(status, 400)
        self.assertEqual(body['code'], 'invalid_request_id')
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/requests/' + 'A' * 32 + '/document')
        self.assertEqual(status, 400)
        self.assertEqual(body['code'], 'invalid_request_id')
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/requests/' + 'f' * 32 + '/document')
        self.assertEqual(status, 404)
        self.assertEqual(body['code'], 'unknown_request')
        status, _headers, body = json_request(self.port, 'POST', '/api/handoff/requests/' + 'f' * 32 + '/ack', {})
        self.assertEqual(status, 200)
        self.assertFalse(body['removed'])
        status, _headers, body = json_request(self.port, 'POST', '/api/handoff/unknown', {})
        self.assertEqual(status, 404)
        self.assertEqual(body['code'], 'unknown_endpoint')
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/unknown')
        self.assertEqual(status, 404)

    def test_session_endpoint_is_same_origin_only(self):
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/session',
                                              headers={'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/session',
                                              headers={'Origin': f'http://127.0.0.1:{self.port}'})
        self.assertEqual(status, 200)
        self.assertEqual(body['token'], self.token)
        self.assertEqual(body['port'], self.port)
        status, _headers, body = json_request(self.port, 'GET', '/api/handoff/events?client=bad',
                                              headers={'Origin': f'http://127.0.0.1:{self.port}'})
        self.assertEqual(status, 400)
        self.assertEqual(body['code'], 'invalid_client_id')

    def test_normal_server_endpoints_still_work(self):
        status, _headers, body = json_request(self.port, 'GET', '/api/health', headers={'X-Formularly-Client': 'local'})
        self.assertEqual(status, 200)
        self.assertTrue(body['ok'])
        status, _headers, data = raw_request(self.port, 'GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'Formularly', data)

    def test_utf8_document_roundtrip(self):
        payload = dict(EQE_PAYLOAD, title='Équation 二次', latex=r'\alpha + \beta')
        doc = write_eqe(self.dir / 'unicode.eqe', payload)
        status, _headers, body = self.post_open(self.open_payload(path=str(doc)))
        self.assertEqual(status, 200, body)
        status, _headers, fetched = json_request(
            self.port, 'GET', f'/api/handoff/requests/{body["request_id"]}/document')
        self.assertEqual(status, 200)
        parsed = json.loads(fetched['text'])
        self.assertEqual(parsed['title'], 'Équation 二次')
        self.assertEqual(parsed['latex'], r'\alpha + \beta')

    def test_host_header_parser(self):
        parse = handoff._parse_host_header
        self.assertEqual(parse(f'127.0.0.1:{self.port}'), ('127.0.0.1', self.port))
        self.assertEqual(parse(f'LOCALHOST:{self.port}'), ('localhost', self.port))
        self.assertEqual(parse(f'[::1]:{self.port}'), ('::1', self.port))
        self.assertEqual(parse('127.0.0.1'), ('127.0.0.1', None))
        for bad in ('', 'evil.example:80', 'evil.example', '127.0.0.1:abc', '::1:80', '127.0.0.1:80:90'):
            self.assertEqual(parse(bad), (None, None), bad)


class NonLoopbackBindTests(unittest.TestCase):
    def test_handoff_rejected_when_bound_to_all_interfaces(self):
        try:
            srv = make_server('0.0.0.0', 0, quiet=True)
        except OSError:
            self.skipTest('cannot bind 0.0.0.0')
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            port = srv.server_address[1]
            status, _headers, data = raw_request(port, 'GET', '/api/handoff/ping')
            self.assertEqual(status, 403)
            self.assertEqual(json.loads(data)['code'], 'non_loopback_bind')
        finally:
            srv.shutdown()
            srv.server_close()


# ---------------------------------------------------------------------------
# Dispatcher CLI
# ---------------------------------------------------------------------------

class DispatcherTests(HandoffTestCase):
    def setUp(self):
        super().setUp()
        self.state = handoff.write_instance_state(self.srv, '127.0.0.1', self.port, 'http')

    def tearDown(self):
        handoff.remove_instance_state(self.state)
        super().tearDown()

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = handoff.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_panel_without_window_returns_url(self):
        code, out, err = self.run_main([str(self.doc), '--json', '--print-url'])
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip())
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['action'], 'open_url')
        self.assertEqual(payload['mode'], 'panel')
        self.assertIn('?handoff=', payload['url'])
        request_id = payload['url'].split('?handoff=', 1)[1]
        status, _headers, doc = json_request(self.port, 'GET', f'/api/handoff/requests/{request_id}/document')
        self.assertEqual(status, 200)
        self.assertEqual(doc['name'], 'quadratic.eqe')

    def test_cli_panel_delivers_to_connected_window(self):
        reader = SSEReader(self.port, 'f6' * 16)
        self.addCleanup(reader.close)
        reader.next_event()
        code, out, err = self.run_main([str(self.doc)])
        self.assertEqual(code, 0, err)
        self.assertIn('focused the running window', out)
        event = reader.next_event()
        self.assertEqual(event['type'], 'open')
        self.assertEqual(event['request']['name'], 'quadratic.eqe')

    def test_cli_url_target_with_origin_and_mode(self):
        reader = SSEReader(self.port, 'a7' * 16)
        self.addCleanup(reader.close)
        reader.next_event()
        url = build_handoff_url(str(self.doc), mode='panel', origin='word', title='From Word')
        code, out, err = self.run_main([url, '--json'])
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip())
        self.assertEqual(payload['action'], 'delivered')
        event = reader.next_event()
        self.assertEqual(event['request']['origin'], 'word')
        self.assertEqual(event['request']['title'], 'From Word')

        code, out, err = self.run_main([url, '--mode', 'window', '--json', '--print-url'])
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip())
        self.assertEqual(payload['action'], 'open_url')
        self.assertEqual(payload['mode'], 'window')

    def test_cli_print_url_without_json(self):
        code, out, err = self.run_main([str(self.doc), '--print-url'])
        self.assertEqual(code, 0, err)
        self.assertTrue(out.strip().startswith(f'http://127.0.0.1:{self.port}/?handoff='))

    def test_cli_invalid_targets(self):
        cases = [
            [str(self.dir / 'missing.eqe')],
            [str(self.dir / 'payload.exe')],
            ['formularly://edit?mode=panel'],
            ['formularly://save?file=x.eqe'],
            ['--mode', 'bogus', str(self.doc)],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                code, out, err = self.run_main(argv + ['--json'])
                self.assertEqual(code, 2, (out, err))
                if out.strip():
                    payload = json.loads(out.strip())
                    self.assertFalse(payload['ok'])

    def test_cli_relative_path_target(self):
        rel = os.path.relpath(self.doc, self.dir)
        old_cwd = os.getcwd()
        os.chdir(self.dir)
        try:
            code, out, err = self.run_main([rel, '--json', '--print-url'])
        finally:
            os.chdir(old_cwd)
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out.strip())['ok'])

    def test_cli_not_running_exit_code(self):
        state = handoff.write_instance_state(self.srv, '127.0.0.1', 1, 'http')
        handoff.remove_instance_state(state)
        code, out, err = self.run_main([str(self.doc), '--no-start', '--json'])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out.strip())['code'], 'not_running')

    def test_cli_stale_state_is_ignored(self):
        stale = handoff.InstanceState(instance_id='d' * 32, pid=999999, host='127.0.0.1', port=1,
                                      scheme='http', token='t' * 40, version='0.4.1.0', started_at=0.0)
        handoff._atomic_write_json(handoff.state_path(), stale.to_dict())
        code, out, err = self.run_main([str(self.doc), '--no-start', '--json'])
        self.assertEqual(code, 3)

    @unittest.skipIf(os.name == 'nt', 'POSIX permission bits')
    def test_cli_unsafe_state_file_is_reported(self):
        os.chmod(handoff.state_path(), 0o644)
        code, out, err = self.run_main([str(self.doc), '--json'])
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(out.strip())['code'], 'unsafe_state_file')

    def test_python_module_entry_point(self):
        root = Path(handoff.__file__).resolve().parent.parent
        env = os.environ.copy()
        existing = env.get('PYTHONPATH')
        env['PYTHONPATH'] = str(root) + (os.pathsep + existing if existing else '')
        env['FORMULARLY_RUNTIME_DIR'] = str(handoff.runtime_dir())
        result = subprocess.run(
            [sys.executable, '-m', 'equation_editor', 'open', str(self.doc), '--json', '--print-url'],
            cwd=str(root), env=env, capture_output=True, text=True, encoding='utf-8',
            errors='replace', timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertTrue(payload['ok'])
        self.assertIn('handoff=', payload['url'])

    def test_start_server_end_to_end(self):
        state_dir = self.dir / 'state'
        code, out, err = self.run_main([str(self.doc), '--json', '--print-url', '--state-dir', str(state_dir),
                                        '--port', '0', '--timeout', '40'])
        pid = None
        try:
            self.assertEqual(code, 0, (out, err))
            payload = json.loads(out.strip())
            self.assertTrue(payload['ok'])
            self.assertEqual(payload['action'], 'open_url')
            state = handoff.read_instance_state(str(state_dir))
            self.assertIsNotNone(state)
            pid = state.pid
            self.assertEqual(payload['instance']['port'], state.port)
            if os.name != 'nt':
                self.assertEqual((state_dir / handoff.STATE_FILENAME).stat().st_mode & 0o777, 0o600)
            request_id = payload['url'].split('?handoff=', 1)[1]
            status, _headers, doc = json_request(
                state.port, 'GET', f'/api/handoff/requests/{request_id}/document')
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(doc['text'])['title'], 'Quadratic formula')
            status, _headers, health = json_request(state.port, 'GET', '/api/health', headers={'X-Formularly-Client': 'local'})
            self.assertEqual(status, 200)
            self.assertTrue(health['ok'])
            self.assertTrue((state_dir / handoff.LOG_FILENAME).exists())
        finally:
            if pid:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
                deadline = time.time() + 8
                while time.time() < deadline:
                    if handoff.discover_instance(str(state_dir)) is None:
                        break
                    time.sleep(0.1)
        if pid:
            self.assertIsNone(handoff.discover_instance(str(state_dir)))
            code, out, err = self.run_main([str(self.doc), '--no-start', '--json', '--state-dir', str(state_dir)])
            self.assertEqual(code, 3)

    def test_start_server_reports_failure_for_bad_port(self):
        state_dir = self.dir / 'state-bad'
        code, out, err = self.run_main([str(self.doc), '--json', '--state-dir', str(state_dir),
                                        '--port', '70000', '--timeout', '5'])
        self.assertIn(code, (2, 5), (out, err))
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertFalse(payload['ok'])


class LogRedactionTests(unittest.TestCase):
    def test_handoff_query_strings_are_redacted_in_logs(self):
        from equation_editor.server import EditorHandler
        dummy = types.SimpleNamespace(server=types.SimpleNamespace(quiet=False))
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer):
            EditorHandler.log_message(dummy, '"%s" %s %s',
                                      'POST /api/handoff/open?token=secret-value HTTP/1.1', '400', '-')
            EditorHandler.log_message(dummy, '"%s" %s %s', 'GET /api/health HTTP/1.1', '200', '17')
        output = buffer.getvalue()
        self.assertNotIn('secret-value', output)
        self.assertIn('/api/handoff/open?[redacted]', output)
        self.assertIn('/api/health', output)


if __name__ == '__main__':
    unittest.main(verbosity=2)
