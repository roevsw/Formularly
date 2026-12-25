"""Browser checks for the voice input dialog and its Firefox/Linux fallback.

Starts the local service, drives the editor in headless Chromium and covers:
- a browser without the Web Speech API (Firefox/Linux browser signature): honest
  capability message, typed phrase preview and insertion, example chips,
  audio handoff messages for both a missing engine and a successful
  transcription;
- a browser with the Web Speech API: dictation result inserts an equation;
- a browser whose speech service fails with a network error (common on
  Linux): the dialog stays open with the reason and the typed fallback.

Playwright and its Chromium build are optional; the script exits with status 0
and a SKIP line when they are not installed.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import route_fixtures_async, route_fixtures_sync, running_server, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FIREFOX_LINUX_UA = (
    'Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0'
)

NO_SPEECH_SCRIPT = """
Object.defineProperty(window, 'SpeechRecognition', { value: undefined, configurable: true });
Object.defineProperty(window, 'webkitSpeechRecognition', { value: undefined, configurable: true });
"""

FAKE_RECOGNITION_SCRIPT = """
class FakeSpeechRecognition {
  constructor() {
    this.lang = '';
    this.interimResults = false;
    this.maxAlternatives = 1;
    this.continuous = false;
  }
  start() {
    setTimeout(() => {
      if (this.onstart) this.onstart();
      const result = [{ transcript: 'x squared plus one' }];
      result.isFinal = true;
      if (this.onresult) this.onresult({ resultIndex: 0, results: [result] });
      if (this.onend) this.onend();
    }, 40);
  }
  stop() { if (this.onend) this.onend(); }
  abort() {}
}
window.SpeechRecognition = FakeSpeechRecognition;
window.webkitSpeechRecognition = FakeSpeechRecognition;
"""

NETWORK_FAILURE_SCRIPT = """
class FailingSpeechRecognition {
  constructor() {
    this.lang = '';
    this.interimResults = false;
    this.maxAlternatives = 1;
    this.continuous = false;
  }
  start() {
    setTimeout(() => {
      if (this.onerror) this.onerror({ error: 'network' });
      if (this.onend) this.onend();
    }, 20);
  }
  stop() {}
  abort() {}
}
window.SpeechRecognition = FailingSpeechRecognition;
window.webkitSpeechRecognition = FailingSpeechRecognition;
"""


def free_port():
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


async def run_checks(base: str, shots: Path):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            # 1) Firefox/Linux: no Web Speech API, typed phrase and audio handoff.
            context = await browser.new_context(
                viewport={'width': 1440, 'height': 960}, accept_downloads=True, user_agent=FIREFOX_LINUX_UA)
            await context.add_init_script(NO_SPEECH_SCRIPT)
            page = await context.new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on('pageerror', lambda exc: errors.append(f'pageerror: {exc}'))
            page.on('console', lambda msg: errors.append(f'console: {msg.text}') if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
            await page.goto(base + '/', wait_until='load')
            await page.wait_for_selector('#equation-editor svg')
            await page.wait_for_function("() => (document.querySelector('#sb-server')?.textContent || '').includes('Local compute service')")
            await page.wait_for_timeout(250)
            await page.screenshot(path=str(shots / 'voice-firefox-before.png'))

            await page.locator('#btn-clear').click()
            await page.locator('#btn-voice').click()
            await page.wait_for_selector('#voice-phrase', state='visible')
            status = await page.locator('#voice-status').inner_text()
            assert 'Firefox does not include the Web Speech API' in status, status
            assert 'Type the phrase below' in status, status
            assert not await page.locator('#voice-listen').is_visible()
            assert await page.locator('#voice-phrase').is_visible()
            await page.screenshot(path=str(shots / 'voice-firefox-dialog.png'))

            await page.locator('#voice-phrase').fill('the integral of x squared from 0 to 1')
            preview = await page.locator('#voice-preview').inner_text()
            assert '\\int_{0}^{1}' in preview, preview
            await page.locator('#voice-insert').click()
            await page.wait_for_selector('#modal-backdrop', state='hidden')
            latex = await page.locator('#latex-input').input_value()
            assert '\\int_{0}^{1}' in latex and 'dx' in latex, latex

            # Example chips fill the field and insert.
            await page.locator('#btn-clear').click()
            await page.locator('#btn-voice').click()
            await page.wait_for_selector('#voice-phrase', state='visible')
            await page.locator('.voice-example').nth(1).click()
            assert await page.locator('#voice-phrase').input_value() == 'x squared plus 5 x minus 6 equals 0'
            assert 'x^2' in await page.locator('#voice-preview').inner_text()
            await page.locator('#voice-insert').click()
            await page.wait_for_selector('#modal-backdrop', state='hidden')
            latex = await page.locator('#latex-input').input_value()
            assert 'x^{2}' in latex and '-6' in latex, latex

            # Audio file handoff: server reports no engine, dialog explains and keeps typed input.
            await page.locator('#btn-voice').click()
            await page.wait_for_selector('#voice-phrase', state='visible')
            await page.route('**/api/voice/transcribe', lambda route: route.fulfill(
                status=501, content_type='application/json',
                body=json.dumps({'ok': False, 'code': 'no_engine', 'error': 'No speech-to-text engine is configured on the local service. Install faster-whisper or set VOICE_PROVIDER_URL, or type the phrase below.'})))
            await page.locator('#voice-audio-file').set_input_files(
                {'name': 'clip.webm', 'mimeType': 'audio/webm', 'buffer': b'audio-bytes'})
            await page.wait_for_function("() => (document.querySelector('#voice-status')?.textContent || '').includes('No speech-to-text engine')")
            assert await page.locator('#voice-phrase').is_visible()
            await page.unroute('**/api/voice/transcribe')

            # Audio file handoff: a configured engine returns text and the phrase is inserted.
            await page.route('**/api/voice/transcribe', lambda route: route.fulfill(
                status=200, content_type='application/json',
                body=json.dumps({'ok': True, 'text': 'fraction 1 over 2', 'provider': 'stub-engine'})))
            await page.locator('#voice-audio-file').set_input_files(
                {'name': 'clip.webm', 'mimeType': 'audio/webm', 'buffer': b'audio-bytes'})
            await page.wait_for_selector('#modal-backdrop', state='hidden')
            latex = await page.locator('#latex-input').input_value()
            assert '\\frac{1}{2}' in latex or '\\dfrac{1}{2}' in latex, latex
            await page.unroute('**/api/voice/transcribe')
            await page.screenshot(path=str(shots / 'voice-firefox-after.png'))
            assert not errors, f'Firefox/Linux page errors: {errors}'
            await context.close()

            # 2) Web Speech API available: dictation result inserts an equation.
            context = await browser.new_context(viewport={'width': 1440, 'height': 960}, accept_downloads=True)
            await context.add_init_script(FAKE_RECOGNITION_SCRIPT)
            page = await context.new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on('pageerror', lambda exc: errors.append(f'pageerror: {exc}'))
            page.on('console', lambda msg: errors.append(f'console: {msg.text}') if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
            await page.goto(base + '/', wait_until='load')
            await page.wait_for_selector('#equation-editor svg')
            await page.wait_for_function("() => (document.querySelector('#sb-server')?.textContent || '').includes('Local compute service')")
            await page.wait_for_timeout(250)
            await page.locator('#btn-clear').click()
            await page.locator('#btn-voice').click()
            await page.wait_for_selector('#voice-phrase', state='visible')
            status = await page.locator('#voice-status').inner_text()
            assert 'Speech recognition is available' in status, status
            assert await page.locator('#voice-listen').is_visible()
            await page.screenshot(path=str(shots / 'voice-chromium-dialog.png'))
            await page.locator('#voice-listen').click()
            await page.wait_for_selector('#modal-backdrop', state='hidden')
            latex = await page.locator('#latex-input').input_value()
            assert ('x^2' in latex or 'x^{2}' in latex) and '1' in latex, latex
            assert not errors, f'Chromium page errors: {errors}'
            await context.close()

            # 3) Native API present but the Linux speech service fails: clear reason + typed fallback.
            context = await browser.new_context(viewport={'width': 1440, 'height': 960}, accept_downloads=True)
            await context.add_init_script(NETWORK_FAILURE_SCRIPT)
            page = await context.new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on('pageerror', lambda exc: errors.append(f'pageerror: {exc}'))
            page.on('console', lambda msg: errors.append(f'console: {msg.text}') if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
            await page.goto(base + '/', wait_until='load')
            await page.wait_for_selector('#equation-editor svg')
            await page.wait_for_function("() => (document.querySelector('#sb-server')?.textContent || '').includes('Local compute service')")
            await page.wait_for_timeout(250)
            await page.locator('#btn-clear').click()
            await page.locator('#btn-voice').click()
            await page.wait_for_selector('#voice-phrase', state='visible')
            await page.locator('#voice-listen').click()
            await page.wait_for_function("() => (document.querySelector('#voice-status')?.textContent || '').includes('could not be reached')")
            status = await page.locator('#voice-status').inner_text()
            assert 'Linux' in status, status
            assert await page.evaluate("document.activeElement && document.activeElement.id") == 'voice-phrase'
            await page.locator('#voice-phrase').fill('the square root of x plus 1')
            await page.locator('#voice-insert').click()
            await page.wait_for_selector('#modal-backdrop', state='hidden')
            latex = await page.locator('#latex-input').input_value()
            assert '\\sqrt' in latex and 'x' in latex, latex
            await page.screenshot(path=str(shots / 'voice-network-fallback.png'))
            assert not errors, f'network-failure page errors: {errors}'
            await context.close()
        finally:
            await browser.close()


def main() -> int:
    try:
        import playwright  # noqa: F401
    except Exception:
        print('SKIP: playwright not installed')
        return 0
    shots = ROOT / '.work' / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    with running_server(ROOT, label='voice_fallback') as server:
        print(server_summary(server))
        try:
            asyncio.run(run_checks(server.base, shots))
        except Exception as exc:
            text = str(exc)
            if 'Executable doesn' in text or 'BrowserType.launch' in text:
                print('SKIP: chromium is not installed for Playwright:', exc)
                return 0
            raise
    print('Voice input fallback checks passed')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
