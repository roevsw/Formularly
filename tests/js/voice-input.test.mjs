import test from 'node:test';
import assert from 'node:assert/strict';
import {
  VOICE_EXAMPLES, FALLBACK_ERROR_CODES, detectVoiceCapabilities, voiceAvailabilityMessage,
  friendlyRecognitionError, spokenMathToLatex, createVoiceListener, transcribeAudioBlob,
} from '../../app/js/core/voice-input.js';

const FIREFOX_LINUX = {
  navigator: {
    userAgent: 'Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0',
    language: 'en-GB',
    mediaDevices: { getUserMedia: async () => ({}) },
  },
  MediaRecorder: class { constructor() { this.state = 'inactive'; } },
  isSecureContext: true,
};

const CHROMIUM_WINDOWS = {
  navigator: {
    userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
    language: 'en-US',
  },
  webkitSpeechRecognition: class {},
  isSecureContext: true,
};

test('detectVoiceCapabilities reports native recognition where it exists and its absence on Firefox/Linux', () => {
  const firefox = detectVoiceCapabilities(FIREFOX_LINUX);
  assert.equal(firefox.recognition, false);
  assert.equal(firefox.recognitionCtor, null);
  assert.equal(firefox.recording, true);
  assert.equal(firefox.browser, 'firefox');
  assert.equal(firefox.platform, 'linux');

  const chromium = detectVoiceCapabilities(CHROMIUM_WINDOWS);
  assert.equal(chromium.recognition, true);
  assert.equal(typeof chromium.recognitionCtor, 'function');
  assert.equal(chromium.recording, false);
  assert.equal(chromium.browser, 'chromium');
  assert.equal(chromium.platform, 'windows');

  const bare = detectVoiceCapabilities({ navigator: { userAgent: '' } });
  assert.equal(bare.recognition, false);
  assert.equal(bare.recording, false);
  assert.equal(bare.browser, 'other');
  assert.equal(bare.platform, 'other');
});

test('voiceAvailabilityMessage explains Firefox and Linux without pretending speech recognition works', () => {
  const firefox = voiceAvailabilityMessage(detectVoiceCapabilities(FIREFOX_LINUX));
  assert.match(firefox, /Firefox does not include the Web Speech API/);
  assert.match(firefox, /Type the phrase below/);
  assert.match(firefox, /converted to LaTeX/);

  const linux = voiceAvailabilityMessage({ recognition: false, browser: 'chromium', platform: 'linux', recording: false });
  assert.match(linux, /Most Linux browsers do not include the Web Speech API/);

  const other = voiceAvailabilityMessage({ recognition: false, browser: 'other', platform: 'other', recording: false });
  assert.match(other, /This browser does not include the Web Speech API/);

  const supported = voiceAvailabilityMessage({ recognition: true, browser: 'chromium', platform: 'windows', recording: false });
  assert.match(supported, /Press Start listening/);
  assert.doesNotMatch(supported, /Linux/);

  const linuxChromium = voiceAvailabilityMessage({ recognition: true, browser: 'chromium', platform: 'linux', recording: true });
  assert.match(linuxChromium, /Press Start listening/);
  assert.match(linuxChromium, /On Linux the browser speech service can be unavailable/);
});

test('friendlyRecognitionError names the real cause and offers the typed fallback', () => {
  for (const code of FALLBACK_ERROR_CODES) {
    const message = friendlyRecognitionError(code);
    assert.ok(message.length > 20, code);
    assert.match(message, /type the phrase|Start listening/i, code);
  }
  assert.match(friendlyRecognitionError('not-allowed'), /permission/i);
  assert.match(friendlyRecognitionError('network'), /Linux/);
  assert.match(friendlyRecognitionError('audio-capture'), /microphone/i);
  assert.match(friendlyRecognitionError('weird-code'), /weird-code/);
});

const PARITY_CASES = [
  ['the integral of x squared from 0 to 1', '\\int_{0}^{1} x^2\\, dx', 'integral'],
  ['the integral of sine x from zero to pi', '\\int_{0}^{\\pi} \\sin(x)\\, dx', 'integral'],
  ['integral of x squared dx', '\\int x^2\\, dx', 'indefinite_integral'],
  ['the derivative of x cubed with respect to x', '\\frac{d}{dx}\\left(x^3\\right)', 'derivative'],
  ['differentiate sine x with respect to x', '\\frac{d}{dx}\\left(\\sin(x)\\right)', 'derivative'],
  ['the limit of sine x over x as x approaches 0', '\\lim_{x \\to 0} \\sin(x) / x', 'limit'],
  ['the sum of k squared from k equals 1 to n', '\\sum_{k=1}^{n} k^2', 'sum'],
  ['the product of i from i equals 1 to n', '\\prod_{i=1}^{n} i', 'product'],
  ['fraction 1 over 2', '\\frac{1}{2}', 'fraction'],
  ['fraction x plus 1 over x minus 1', '\\frac{x + 1}{x - 1}', 'fraction'],
  ['the square root of x plus 1', '\\sqrt{x + 1}', 'root'],
  ['the cube root of 8', '\\sqrt[3]{8}', 'root'],
  ['the absolute value of x minus 3', '\\left|x - 3\\right|', 'absolute'],
  ['x squared plus 5 x minus 6 equals 0', 'x^2 + 5x - 6 = 0', 'generic'],
  ['x squared plus five x minus six equals zero', 'x^2 + 5 x - 6 = 0', 'generic'],
  ['sine of thirty degrees', '\\sin(30) °', 'generic'],
  ['two plus three times four', '2 + 3 \\times 4', 'generic'],
  ['a squared plus b squared equals c squared', 'a^2 + b^2 = c^2', 'generic'],
  ['y equals x times sine x', 'y = x \\times \\sin(x)', 'generic'],
  ['what is the integral from 0 to 2 of 3 x squared d x please', '\\int_{0}^{2} 3x^2\\, dx', 'integral'],
  ['the square root of x squared plus 1', '\\sqrt{x^2 + 1}', 'root'],
];

test('spokenMathToLatex matches the service-side natural-language parser', () => {
  for (const [phrase, latex, pattern] of PARITY_CASES) {
    const result = spokenMathToLatex(phrase);
    assert.equal(result.ok, true, phrase);
    assert.equal(result.latex, latex, phrase);
    assert.equal(result.pattern, pattern, phrase);
  }
  assert.equal(spokenMathToLatex('').ok, false);
  assert.equal(spokenMathToLatex('   ').ok, false);
});

test('every example phrase in the voice dialog parses to a usable equation', () => {
  assert.ok(VOICE_EXAMPLES.length >= 5);
  for (const phrase of VOICE_EXAMPLES) {
    const result = spokenMathToLatex(phrase);
    assert.equal(result.ok, true, phrase);
    assert.ok(result.latex.length > 0, phrase);
  }
  assert.equal(spokenMathToLatex(VOICE_EXAMPLES[0]).latex, '\\int_{0}^{1} x^2\\, dx');
  assert.equal(spokenMathToLatex(VOICE_EXAMPLES[5]).latex, '\\frac{1}{2}');
});

class FakeRecognition {
  static instances = [];
  constructor() {
    this.started = 0; this.stopped = 0; this.aborted = 0;
    FakeRecognition.instances.push(this);
  }
  start() { this.started += 1; }
  stop() { this.stopped += 1; }
  abort() { this.aborted += 1; }
}

test('createVoiceListener configures recognition and reports results, errors and end', () => {
  FakeRecognition.instances = [];
  const seen = {};
  const listener = createVoiceListener(FakeRecognition, {
    lang: 'fr-FR',
    onStart: () => { seen.start = true; },
    onResult: value => { seen.result = value; },
    onError: code => { seen.error = code; },
    onEnd: () => { seen.end = true; },
  }, { navigator: { language: 'en-US' } });
  const rec = FakeRecognition.instances[0];
  assert.equal(rec.lang, 'fr-FR');
  assert.equal(rec.interimResults, true);
  assert.equal(rec.maxAlternatives, 3);
  assert.equal(rec.continuous, false);
  assert.equal(listener.start(), true);
  assert.equal(rec.started, 1);
  rec.onstart();
  assert.equal(seen.start, true);
  const hit = Object.assign([{ transcript: 'x plus one' }, { transcript: 'x plus 1' }], { isFinal: true });
  rec.onresult({ resultIndex: 0, results: [hit] });
  assert.deepEqual(seen.result, { transcript: 'x plus one', isFinal: true, alternatives: ['x plus one', 'x plus 1'] });
  rec.onerror({ error: 'network' });
  assert.equal(seen.error, 'network');
  rec.onend();
  assert.equal(seen.end, true);
  listener.stop();
  listener.abort();
  assert.equal(rec.stopped, 1);
  assert.equal(rec.aborted, 1);
  assert.equal(createVoiceListener(null, {}), null);
});

test('createVoiceListener turns a throwing start() into a visible start-failed error', () => {
  FakeRecognition.instances = [];
  const seen = {};
  const listener = createVoiceListener(FakeRecognition, { onError: code => { seen.error = code; } }, {});
  FakeRecognition.instances[0].start = () => { throw new Error('microphone busy'); };
  assert.equal(listener.start(), false);
  assert.equal(seen.error, 'start-failed');
});

test('transcribeAudioBlob posts the recording and returns the transcript', async () => {
  const calls = [];
  const blob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: 'audio/webm' });
  const result = await transcribeAudioBlob(blob, {
    filename: 'clip.webm',
    fetchImpl: async (url, init) => {
      calls.push({ url, init });
      return { ok: true, status: 200, json: async () => ({ ok: true, text: 'x squared plus one', provider: 'faster-whisper' }) };
    },
  });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/api/voice/transcribe');
  assert.equal(calls[0].init.method, 'POST');
  assert.ok(calls[0].init.body instanceof FormData);
  const uploaded = calls[0].init.body.get('audio');
  assert.ok(uploaded, 'audio field is present');
  assert.equal(uploaded.name, 'clip.webm');
  assert.deepEqual(result, { ok: true, text: 'x squared plus one', provider: 'faster-whisper', raw: { ok: true, text: 'x squared plus one', provider: 'faster-whisper' } });
});

test('transcribeAudioBlob reports a missing engine, HTTP errors and offline service clearly', async () => {
  const blob = new Blob([new Uint8Array([9])], { type: 'audio/webm' });
  const noEngine = await transcribeAudioBlob(blob, {
    fetchImpl: async () => ({ ok: false, status: 501, json: async () => ({ ok: false, code: 'no_engine', error: 'No speech-to-text engine is available.', capabilities: { available: false, providers: [] } }) }),
  });
  assert.equal(noEngine.ok, false);
  assert.equal(noEngine.code, 'no_engine');
  assert.equal(noEngine.status, 501);
  assert.match(noEngine.error, /No speech-to-text engine/);
  assert.deepEqual(noEngine.capabilities, { available: false, providers: [] });

  const failed = await transcribeAudioBlob(blob, {
    fetchImpl: async () => ({ ok: false, status: 500, json: async () => { throw new Error('not json'); } }),
  });
  assert.equal(failed.ok, false);
  assert.match(failed.error, /HTTP 500/);

  const offline = await transcribeAudioBlob(blob, {
    fetchImpl: async () => { throw new Error('connection refused'); },
  });
  assert.equal(offline.ok, false);
  assert.equal(offline.code, 'network');
  assert.match(offline.error, /local service is not reachable/);

  const empty = await transcribeAudioBlob(null, { fetchImpl: async () => { throw new Error('should not be called'); } });
  assert.equal(empty.ok, false);
  assert.equal(empty.code, 'empty_audio');
});
