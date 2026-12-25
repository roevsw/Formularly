"""Tests for the voice-input transcription handoff (server module and HTTP API)."""
from __future__ import annotations

import base64
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-voice-test-")

from equation_editor import voice


class TestVoiceCapabilities(unittest.TestCase):
    def test_no_engine_reports_hint(self):
        caps = voice.voice_capabilities({}, module_available=lambda name: False)
        self.assertFalse(caps['available'])
        self.assertEqual(caps['providers'], [])
        self.assertIn('No speech-to-text engine', caps['hint'])

    def test_provider_and_local_engine_detection(self):
        caps = voice.voice_capabilities({'VOICE_PROVIDER_URL': 'http://example.invalid/transcribe'}, module_available=lambda name: False)
        self.assertTrue(caps['available'])
        self.assertEqual(caps['providers'], ['external'])
        self.assertEqual(caps['hint'], '')

        available = {'faster_whisper', 'speech_recognition', 'pocketsphinx'}
        caps = voice.voice_capabilities({}, module_available=lambda name: name in available)
        self.assertEqual(caps['providers'], ['faster-whisper', 'speech-recognition'])

        # SpeechRecognition without PocketSphinx cannot transcribe offline.
        caps = voice.voice_capabilities({}, module_available=lambda name: name == 'speech_recognition')
        self.assertEqual(caps['providers'], [])


class TestTranscribeAudio(unittest.TestCase):
    def test_empty_and_oversized_audio(self):
        self.assertEqual(voice.transcribe_audio(b'', env={}, module_available=lambda name: False)['code'], 'empty_audio')
        big = b'x' * (voice.MAX_AUDIO_BYTES + 1)
        self.assertEqual(voice.transcribe_audio(big, env={}, module_available=lambda name: False)['code'], 'too_large')

    def test_no_engine_message_is_actionable(self):
        result = voice.transcribe_audio(b'audio-bytes', 'audio/webm', env={}, module_available=lambda name: False)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'no_engine')
        self.assertIn('faster-whisper', result['error'])
        self.assertIn('type the phrase', result['error'])
        self.assertFalse(result['capabilities']['available'])

    def test_external_provider_receives_base64_and_returns_text(self):
        calls = []

        def fake_post(url, payload, timeout=30.0):
            calls.append((url, payload, timeout))
            return {'result': {'transcript': '  x squared plus one  '}}

        result = voice.transcribe_audio(
            b'\x01\x02\x03', 'audio/webm', env={'VOICE_PROVIDER_URL': 'http://provider.test/voice'},
            post_json=fake_post, module_available=lambda name: False,
        )
        self.assertTrue(result['ok'])
        self.assertEqual(result['text'], 'x squared plus one')
        self.assertEqual(result['provider'], 'external')
        self.assertEqual(calls[0][0], 'http://provider.test/voice')
        self.assertEqual(base64.b64decode(calls[0][1]['audio_base64']), b'\x01\x02\x03')
        self.assertEqual(calls[0][1]['mime_type'], 'audio/webm')

    def test_provider_failure_falls_back_to_local_whisper(self):
        seen = {}

        class FakeModel:
            def transcribe(self, path):
                with open(path, 'rb') as handle:
                    seen['bytes'] = handle.read()
                seen['path'] = path
                return {'text': ' sine x '}

        class FakeWhisper:
            @staticmethod
            def load_model(name):
                seen['model'] = name
                return FakeModel()

        def failing_post(url, payload, timeout=30.0):
            raise OSError('connection refused')

        result = voice.transcribe_audio(
            b'audio-data', 'audio/mpeg', env={'VOICE_PROVIDER_URL': 'http://provider.test/voice', 'VOICE_WHISPER_MODEL': 'base'},
            post_json=failing_post, load_module=lambda name: FakeWhisper,
            module_available=lambda name: name == 'whisper',
        )
        self.assertTrue(result['ok'])
        self.assertEqual(result['provider'], 'whisper')
        self.assertEqual(result['text'], 'sine x')
        self.assertEqual(seen['bytes'], b'audio-data')
        self.assertEqual(seen['model'], 'base')
        self.assertTrue(seen['path'].endswith('.mp3'))
        self.assertFalse(os.path.exists(seen['path']))

    def test_faster_whisper_joins_segments_and_cleans_temp_file(self):
        seen = {}

        class Segment:
            def __init__(self, text):
                self.text = text

        class FakeModel:
            def __init__(self, name, device=None, compute_type=None):
                seen['init'] = (name, device, compute_type)

            def transcribe(self, path):
                with open(path, 'rb') as handle:
                    seen['bytes'] = handle.read()
                seen['path'] = path
                return [Segment(' x squared'), Segment(' plus one')], None

        class FakeModule:
            WhisperModel = FakeModel

        result = voice.transcribe_audio(
            b'webm-bytes', 'audio/webm', env={'VOICE_WHISPER_MODEL': 'small'},
            load_module=lambda name: FakeModule, module_available=lambda name: name == 'faster_whisper',
        )
        self.assertTrue(result['ok'])
        self.assertEqual(result['provider'], 'faster-whisper')
        self.assertEqual(result['text'], 'x squared plus one')
        self.assertEqual(seen['init'], ('small', 'cpu', 'int8'))
        self.assertEqual(seen['bytes'], b'webm-bytes')
        self.assertTrue(seen['path'].endswith('.webm'))
        self.assertFalse(os.path.exists(seen['path']))

    def test_speech_recognition_sphinx_path(self):
        seen = {}

        class FakeAudioFile:
            def __init__(self, path):
                self.path = path

            def __enter__(self):
                with open(self.path, 'rb') as handle:
                    seen['bytes'] = handle.read()
                return self

            def __exit__(self, *exc):
                return False

        class FakeRecognizer:
            def record(self, source):
                return 'recorded'

            def recognize_sphinx(self, audio):
                seen['audio'] = audio
                return ' square root of x '

        class FakeSR:
            Recognizer = FakeRecognizer

            @staticmethod
            def AudioFile(path):
                return FakeAudioFile(path)

        result = voice.transcribe_audio(
            b'wav-bytes', 'audio/wav', env={},
            load_module=lambda name: FakeSR,
            module_available=lambda name: name in ('speech_recognition', 'pocketsphinx'),
        )
        self.assertTrue(result['ok'])
        self.assertEqual(result['provider'], 'speech-recognition')
        self.assertEqual(result['text'], 'square root of x')
        self.assertEqual(seen['bytes'], b'wav-bytes')
        self.assertEqual(seen['audio'], 'recorded')

    def test_engine_exception_is_reported_not_swallowed(self):
        class BrokenWhisper:
            @staticmethod
            def load_model(name):
                raise RuntimeError('model files missing')

        result = voice.transcribe_audio(
            b'data', 'audio/webm', env={}, load_module=lambda name: BrokenWhisper,
            module_available=lambda name: name == 'whisper',
        )
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'engine_failed')
        self.assertIn('whisper failed: RuntimeError: model files missing', result['error'])


def _multipart(field: str, filename: str, content_type: str, payload: bytes, boundary: str = 'VoiceBoundary7MA4YWxk') -> tuple[bytes, str]:
    body = (
        f'--{boundary}\r\n'
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f'Content-Type: {content_type}\r\n\r\n'
    ).encode('utf-8') + payload + f'\r\n--{boundary}--\r\n'.encode('ascii')
    return body, f'multipart/form-data; boundary={boundary}'


class _StubProvider(BaseHTTPRequestHandler):
    received = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        payload = json.loads(self.rfile.read(length).decode('utf-8'))
        _StubProvider.received.append(payload)
        body = json.dumps({'text': 'x squared plus one'}).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestVoiceHttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from equation_editor.server import make_server
        cls.srv = make_server('127.0.0.1', 0, quiet=True)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.port}'

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request_json(self, path, payload=None, content_type='application/json', raw_body=None):
        data = raw_body if raw_body is not None else (json.dumps(payload).encode('utf-8') if payload is not None else None)
        headers = {'X-Formularly-Client': 'local'}
        if data is not None:
            headers['Content-Type'] = content_type
        request = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode('utf-8'))

    def test_health_reports_voice_capabilities(self):
        status, health = self.request_json('/api/health')
        self.assertEqual(status, 200)
        self.assertTrue(health['ok'])
        self.assertIn('voice', health['capabilities'])
        self.assertIsInstance(health['capabilities']['voice']['available'], bool)
        self.assertIsInstance(health['capabilities']['voice']['providers'], list)

    def test_missing_audio_is_rejected(self):
        status, body = self.request_json('/api/voice/transcribe', {'audio_base64': ''})
        self.assertEqual(status, 400)
        self.assertFalse(body['ok'])
        self.assertIn('No audio', body['error'])

    def test_invalid_base64_is_rejected(self):
        status, body = self.request_json('/api/voice/transcribe', {'audio_base64': 'not base64!!'})
        self.assertEqual(status, 400)
        self.assertIn('base64', body['error'])

    def test_no_engine_returns_501_with_capabilities(self):
        canned = {
            'ok': False, 'code': 'no_engine', 'error': voice.NO_ENGINE_ERROR,
            'capabilities': {'available': False, 'providers': [], 'hint': voice.NO_ENGINE_ERROR},
        }
        body_bytes, content_type = _multipart('audio', 'clip.webm', 'audio/webm', b'raw-audio')
        with mock.patch.object(voice, 'transcribe_audio', return_value=canned) as patched:
            status, body = self.request_json('/api/voice/transcribe', content_type=content_type, raw_body=body_bytes)
        self.assertEqual(status, 501)
        self.assertFalse(body['ok'])
        self.assertEqual(body['code'], 'no_engine')
        self.assertIn('No speech-to-text engine', body['error'])
        self.assertFalse(body['capabilities']['available'])
        patched.assert_called_once()
        self.assertEqual(patched.call_args.args[0], b'raw-audio')
        self.assertEqual(patched.call_args.args[1], 'audio/webm')

    def test_json_base64_success(self):
        canned = {'ok': True, 'text': 'the integral of x squared', 'provider': 'faster-whisper'}
        with mock.patch.object(voice, 'transcribe_audio', return_value=canned) as patched:
            status, body = self.request_json('/api/voice/transcribe', {
                'audio_base64': base64.b64encode(b'json-audio').decode('ascii'),
                'mime_type': 'audio/ogg',
            })
        self.assertEqual(status, 200)
        self.assertEqual(body, {'ok': True, 'text': 'the integral of x squared', 'provider': 'faster-whisper'})
        self.assertEqual(patched.call_args.args[0], b'json-audio')
        self.assertEqual(patched.call_args.args[1], 'audio/ogg')

    def test_data_url_audio_success(self):
        canned = {'ok': True, 'text': 'fraction 1 over 2', 'provider': 'external'}
        data_url = 'data:audio/wav;base64,' + base64.b64encode(b'wav-data').decode('ascii')
        with mock.patch.object(voice, 'transcribe_audio', return_value=canned) as patched:
            status, body = self.request_json('/api/voice/transcribe', {'audio': data_url})
        self.assertEqual(status, 200)
        self.assertEqual(body['text'], 'fraction 1 over 2')
        self.assertEqual(patched.call_args.args[0], b'wav-data')
        self.assertEqual(patched.call_args.args[1], 'audio/wav')

    def test_provider_end_to_end_over_http(self):
        provider = ThreadingHTTPServer(('127.0.0.1', 0), _StubProvider)
        provider.daemon_threads = True
        provider_thread = threading.Thread(target=provider.serve_forever, daemon=True)
        provider_thread.start()
        provider_url = f'http://127.0.0.1:{provider.server_address[1]}/transcribe'
        try:
            _StubProvider.received = []
            body_bytes, content_type = _multipart('audio', 'voice.webm', 'audio/webm', b'end-to-end-audio')
            with mock.patch.dict('os.environ', {'VOICE_PROVIDER_URL': provider_url}):
                status, body = self.request_json('/api/voice/transcribe', content_type=content_type, raw_body=body_bytes)
            self.assertEqual(status, 200, body)
            self.assertEqual(body['text'], 'x squared plus one')
            self.assertEqual(body['provider'], 'external')
            self.assertEqual(len(_StubProvider.received), 1)
            self.assertEqual(base64.b64decode(_StubProvider.received[0]['audio_base64']), b'end-to-end-audio')
        finally:
            provider.shutdown()
            provider.server_close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
