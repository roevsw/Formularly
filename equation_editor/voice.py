"""Speech-to-text handoff for the local service.

Browsers that provide the Web Speech API transcribe dictation themselves.
Firefox and most Linux builds do not provide it, so the voice dialog records
or accepts an audio file and posts it to ``/api/voice/transcribe``. The
endpoint tries ``VOICE_PROVIDER_URL`` when it is set, then whichever local
engine is installed (faster-whisper, whisper or SpeechRecognition with
PocketSphinx), and otherwise returns a clear message that the typed-phrase
path in the dialog still works.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import tempfile
import urllib.request
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional

MAX_AUDIO_BYTES = 25 * 1024 * 1024

LOCAL_ENGINES = (
    ('faster_whisper', 'faster-whisper'),
    ('whisper', 'whisper'),
    ('speech_recognition', 'speech-recognition'),
)

MIME_SUFFIXES = {
    'audio/webm': '.webm', 'video/webm': '.webm',
    'audio/ogg': '.ogg', 'audio/opus': '.ogg',
    'audio/wav': '.wav', 'audio/x-wav': '.wav', 'audio/wave': '.wav',
    'audio/mpeg': '.mp3', 'audio/mp3': '.mp3',
    'audio/mp4': '.m4a', 'audio/x-m4a': '.m4a',
    'audio/flac': '.flac', 'audio/x-flac': '.flac',
}

NO_ENGINE_ERROR = (
    'No speech-to-text engine is available. Install faster-whisper '
    '(pip install faster-whisper), set VOICE_PROVIDER_URL to a transcription '
    'service, or type the phrase in the voice dialog.'
)


def _default_module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _default_load_module(name: str) -> Any:
    return __import__(name)


def _default_post_json(url: str, payload: Dict[str, Any], timeout: float = 30.0) -> Any:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def voice_capabilities(env: Optional[Dict[str, str]] = None,
                       module_available: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """Report which transcription paths the service can use right now."""
    environment = os.environ if env is None else env
    available = module_available or _default_module_available
    providers: List[str] = []
    if environment.get('VOICE_PROVIDER_URL'):
        providers.append('external')
    for module, label in LOCAL_ENGINES:
        if not available(module):
            continue
        if module == 'speech_recognition' and not available('pocketsphinx'):
            continue
        providers.append(label)
    hint = '' if providers else NO_ENGINE_ERROR
    return {'available': bool(providers), 'providers': providers, 'hint': hint}


def _suffix_for(mime_type: str) -> str:
    mime = str(mime_type or '').split(';')[0].strip().lower()
    return MIME_SUFFIXES.get(mime, '.bin')


@contextmanager
def _temp_audio(data: bytes, mime_type: str) -> Iterator[str]:
    handle, path = tempfile.mkstemp(prefix='formularly-voice-', suffix=_suffix_for(mime_type))
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(data)
        yield path
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _provider_text(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ''
    text = payload.get('text') or payload.get('transcript') or ''
    if not text and isinstance(payload.get('result'), dict):
        text = payload['result'].get('text') or payload['result'].get('transcript') or ''
    return str(text).strip()


def _transcribe_faster_whisper(audio_bytes: bytes, mime_type: str, env: Dict[str, str],
                               load_module: Callable[[str], Any]) -> str:
    module = load_module('faster_whisper')
    model_name = env.get('VOICE_WHISPER_MODEL') or 'tiny'
    model = module.WhisperModel(model_name, device='cpu', compute_type='int8')
    with _temp_audio(audio_bytes, mime_type) as path:
        segments, _info = model.transcribe(path)
        return ''.join(str(getattr(segment, 'text', '') or '') for segment in segments).strip()


def _transcribe_whisper(audio_bytes: bytes, mime_type: str, env: Dict[str, str],
                        load_module: Callable[[str], Any]) -> str:
    module = load_module('whisper')
    model = module.load_model(env.get('VOICE_WHISPER_MODEL') or 'tiny')
    with _temp_audio(audio_bytes, mime_type) as path:
        result = model.transcribe(path)
    if isinstance(result, dict):
        return str(result.get('text') or '').strip()
    return str(result or '').strip()


def _transcribe_sphinx(audio_bytes: bytes, mime_type: str, env: Dict[str, str],
                       load_module: Callable[[str], Any]) -> str:
    module = load_module('speech_recognition')
    recognizer = module.Recognizer()
    with _temp_audio(audio_bytes, mime_type) as path:
        with module.AudioFile(path) as source:
            audio = recognizer.record(source)
    return str(recognizer.recognize_sphinx(audio) or '').strip()


def transcribe_audio(audio_bytes: bytes, mime_type: str = 'application/octet-stream', *,
                     env: Optional[Dict[str, str]] = None,
                     post_json: Optional[Callable[..., Any]] = None,
                     load_module: Optional[Callable[[str], Any]] = None,
                     module_available: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """Transcribe an audio payload with the provider or an installed local engine.

    Returns ``{'ok': True, 'text': ..., 'provider': ...}`` on success or
    ``{'ok': False, 'code': ..., 'error': ..., 'capabilities': ...}`` with a
    message that can be shown directly in the interface.
    """
    data = bytes(audio_bytes or b'')
    if not data:
        return {'ok': False, 'code': 'empty_audio', 'error': 'No audio was supplied.'}
    if len(data) > MAX_AUDIO_BYTES:
        return {'ok': False, 'code': 'too_large', 'error': 'Audio upload is too large.'}
    environment = os.environ if env is None else env
    poster = post_json or _default_post_json
    loader = load_module or _default_load_module
    available = module_available or _default_module_available
    errors: List[str] = []

    provider_url = environment.get('VOICE_PROVIDER_URL')
    if provider_url:
        try:
            payload = {
                'audio_base64': base64.b64encode(data).decode('ascii'),
                'mime_type': mime_type or 'application/octet-stream',
            }
            text = _provider_text(poster(provider_url, payload, 30.0))
            if text:
                return {'ok': True, 'text': text, 'provider': 'external'}
            errors.append('External provider returned no text')
        except Exception as exc:
            errors.append(f'External provider failed: {type(exc).__name__}: {exc}')

    attempts = (
        ('faster_whisper', 'faster-whisper', _transcribe_faster_whisper,
         lambda: available('faster_whisper')),
        ('whisper', 'whisper', _transcribe_whisper, lambda: available('whisper')),
        ('speech_recognition', 'speech-recognition', _transcribe_sphinx,
         lambda: available('speech_recognition') and available('pocketsphinx')),
    )
    for module_name, label, runner, ready in attempts:
        if not ready():
            continue
        try:
            text = runner(data, mime_type or 'application/octet-stream', environment, loader)
            if text:
                return {'ok': True, 'text': text, 'provider': label}
            errors.append(f'{label} returned no text')
        except Exception as exc:
            errors.append(f'{label} failed: {type(exc).__name__}: {exc}')

    capabilities = voice_capabilities(environment, module_available=available)
    if not errors:
        return {'ok': False, 'code': 'no_engine', 'error': NO_ENGINE_ERROR, 'capabilities': capabilities}
    return {
        'ok': False,
        'code': 'engine_failed',
        'error': 'Speech transcription failed: ' + '; '.join(errors),
        'capabilities': capabilities,
    }


__all__ = ['MAX_AUDIO_BYTES', 'NO_ENGINE_ERROR', 'transcribe_audio', 'voice_capabilities']
