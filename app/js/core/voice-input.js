/**
 * Voice input helpers for the editor.
 *
 * The Web Speech API is only present in some browsers (Chromium-based
 * browsers and Safari); Firefox and most Linux builds do not provide it.
 * This module keeps the capability check, the spoken-maths parser and the
 * audio handoff independent of the DOM so every path can be tested with
 * injected browser objects.
 */

import { naturalLanguageToLatex } from './natural-language.js';

export const VOICE_EXAMPLES = [
  'the integral of x squared from 0 to 1',
  'x squared plus 5 x minus 6 equals 0',
  'the square root of x plus 1',
  'the limit of sine x over x as x approaches 0',
  'the sum of k squared from k equals 1 to n',
  'fraction 1 over 2',
  'open parenthesis x plus 1 close parenthesis squared',
  'f of x equals x squared plus one',
  'start fraction 1 over start square root x end square root end fraction',
];

/**
 * Convert an English maths phrase into LaTeX using the shared parser.
 * Mirrors the service-side parser so the preview in the voice dialog matches
 * what the editor inserts even when the local service is offline.
 */
export function spokenMathToLatex(text) {
  const result = naturalLanguageToLatex(text);
  if (!result.ok) {
    return {
      ok: false,
      latex: '',
      pattern: 'empty',
      normalized: String(text ?? ''),
      error: result.error || 'Enter a phrase to convert.',
    };
  }
  return {
    ok: true,
    latex: result.latex,
    pattern: result.pattern,
    normalized: result.normalized ?? String(text ?? ''),
  };
}

/**
 * Inspect the browser environment without touching the microphone.
 */
export function detectVoiceCapabilities(env = globalThis) {
  const nav = (env && env.navigator) || {};
  const ua = String(nav.userAgent || '');
  const recognitionCtor = env?.SpeechRecognition || env?.webkitSpeechRecognition || null;
  const mediaRecorderCtor = env?.MediaRecorder || env?.webkitMediaRecorder || null;
  const mediaDevices = nav.mediaDevices || null;
  const browser = /\bFirefox\//.test(ua) ? 'firefox'
    : /\bEdg\//.test(ua) ? 'edge'
      : /\b(?:Chrome|Chromium|CriOS)\//.test(ua) ? 'chromium'
        : /\bSafari\//.test(ua) ? 'safari' : 'other';
  const platform = /Windows/i.test(ua) ? 'windows'
    : /Android/i.test(ua) ? 'android'
      : /Linux/i.test(ua) ? 'linux'
        : /Macintosh|Mac OS X/i.test(ua) ? 'macos' : 'other';
  const recording = !!(mediaDevices && typeof mediaDevices.getUserMedia === 'function' && mediaRecorderCtor);
  return {
    recognition: !!recognitionCtor,
    recognitionCtor,
    recording,
    mediaRecorderCtor,
    browser,
    platform,
    secureContext: env?.isSecureContext !== false,
  };
}

export function voiceAvailabilityMessage(caps) {
  if (caps?.recognition) {
    const caveat = caps.platform === 'linux'
      ? ' On Linux the browser speech service can be unavailable; the typed phrase below works either way.'
      : '';
    return `Speech recognition is available in this browser. Press Start listening, or type the phrase below.${caveat}`;
  }
  const where = caps?.browser === 'firefox' ? 'Firefox does not include the Web Speech API'
    : caps?.platform === 'linux' ? 'Most Linux browsers do not include the Web Speech API'
      : 'This browser does not include the Web Speech API';
  const audio = caps?.recording
    ? ' You can also record audio or choose an audio file when a speech engine is configured on the local service.'
    : '';
  return `${where}. Type the phrase below and press Insert: it is converted to LaTeX in every browser, with no microphone required.${audio}`;
}

export function friendlyRecognitionError(code) {
  const messages = {
    'not-allowed': 'Microphone permission was blocked. Allow the microphone for this page, or type the phrase below.',
    'service-not-allowed': 'Speech recognition is disabled on this system. Type the phrase below instead.',
    network: 'The browser speech service could not be reached (common on Linux and offline networks). Type the phrase below instead.',
    'audio-capture': 'No microphone was found. Connect a microphone or type the phrase below.',
    'no-speech': 'No speech was detected. Try the microphone again or type the phrase below.',
    'language-not-supported': 'This language is not supported by the browser speech service. Type the phrase below instead.',
    aborted: 'Listening stopped. Type the phrase below or press Start listening again.',
    'start-failed': 'The microphone could not be started. Check the browser permission or type the phrase below.',
  };
  return messages[code] || `Speech recognition failed (${code || 'unknown error'}). Type the phrase below instead.`;
}

export const FALLBACK_ERROR_CODES = [
  'not-allowed', 'service-not-allowed', 'network', 'audio-capture', 'no-speech',
  'language-not-supported', 'aborted', 'start-failed',
];

function extractTranscript(event) {
  const results = event && event.results;
  if (!results) return { transcript: '', isFinal: false, alternatives: [] };
  const start = Number.isFinite(event.resultIndex) ? event.resultIndex : 0;
  let transcript = '';
  let isFinal = false;
  const alternatives = [];
  for (let i = start; i < results.length; i++) {
    const result = results[i];
    if (!result) continue;
    const first = result[0];
    const text = first && first.transcript ? String(first.transcript) : '';
    if (i === start) {
      for (let k = 0; k < (result.length || 0); k++) {
        const alt = result[k];
        if (alt && alt.transcript) alternatives.push(String(alt.transcript));
      }
    }
    transcript += text;
    if (result.isFinal) isFinal = true;
  }
  return { transcript: transcript.trim(), isFinal, alternatives };
}

/**
 * Wrap a SpeechRecognition constructor so the dialog can attach handlers and
 * every error (including Linux network failures) reaches the caller.
 */
export function createVoiceListener(RecognitionCtor, handlers = {}, env = globalThis) {
  if (typeof RecognitionCtor !== 'function') return null;
  const rec = new RecognitionCtor();
  rec.lang = handlers.lang || (env?.navigator && env.navigator.language) || 'en-US';
  rec.interimResults = handlers.interimResults !== false;
  rec.maxAlternatives = 3;
  rec.continuous = false;
  const emit = (name, ...args) => {
    try { handlers[name]?.(...args); } catch { /* keep the recognizer alive */ }
  };
  rec.onstart = () => emit('onStart');
  rec.onresult = event => {
    const { transcript, isFinal, alternatives } = extractTranscript(event);
    emit('onResult', { transcript, isFinal, alternatives });
  };
  rec.onerror = event => emit('onError', event && event.error ? event.error : 'unknown', event);
  rec.onend = () => emit('onEnd');
  return {
    get raw() { return rec; },
    start() {
      try { rec.start(); return true; }
      catch (err) { emit('onError', 'start-failed', err); return false; }
    },
    stop() { try { rec.stop(); } catch { /* ignore */ } },
    abort() { try { rec.abort(); } catch { /* ignore */ } },
  };
}

/**
 * Upload a recording to the local service. The server answers with plain JSON
 * in every case so the dialog can show the real reason instead of failing
 * silently when no transcription engine is installed.
 */
export async function transcribeAudioBlob(blob, options = {}) {
  const fetchImpl = options.fetchImpl || (typeof fetch === 'function' ? fetch : null);
  if (!fetchImpl) {
    return { ok: false, code: 'no_fetch', error: 'This browser cannot upload audio to the local service. Type the phrase below instead.' };
  }
  if (!blob) return { ok: false, code: 'empty_audio', error: 'No audio was recorded or selected.' };
  const FormDataCtor = options.FormDataCtor || (typeof FormData === 'function' ? FormData : null);
  if (!FormDataCtor) {
    return { ok: false, code: 'no_formdata', error: 'This browser cannot upload audio files. Type the phrase below instead.' };
  }
  const form = new FormDataCtor();
  const filename = options.filename || blob.name || 'voice-recording.webm';
  try { form.append('audio', blob, filename); }
  catch { form.append('audio', blob); }
  let response;
  try {
    response = await fetchImpl(options.endpoint || '/api/voice/transcribe', { method: 'POST', body: form });
  } catch {
    return { ok: false, code: 'network', error: 'The local service is not reachable. Start Formularly or open the desktop app, or type the phrase below.' };
  }
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  const text = data && (data.text || data.transcript);
  if (response.ok && text) {
    return { ok: true, text: String(text).trim(), provider: data.provider || '', raw: data };
  }
  const fallback = response.status === 501
    ? 'No speech-to-text engine is configured on the local service. Install faster-whisper or set VOICE_PROVIDER_URL, or type the phrase below.'
    : `Audio transcription failed (HTTP ${response.status}). Type the phrase below instead.`;
  return {
    ok: false,
    code: (data && data.code) || (response.status === 501 ? 'no_engine' : 'failed'),
    status: response.status,
    error: (data && data.error) || fallback,
    capabilities: data && data.capabilities,
    raw: data,
  };
}
