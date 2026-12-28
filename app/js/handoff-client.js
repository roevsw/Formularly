/**
 * Local handoff client.
 *
 * Picks up an equation sent by the OS protocol handler (formularly://edit...)
 * or by opening an .eqe file. The local server keeps pending open requests;
 * this module loads one either from the address (?handoff=<id>) when a window
 * is opened for it, or from the event stream when the app is already open
 * (panel mode). A request is acknowledged after it has been handed to the
 * editor so the server can release it.
 *
 * The event stream reconnects with exponential backoff and stops after a
 * bounded number of failed attempts; the connection state is reported through
 * the optional onStatus callback so the interface can show it.
 */

import { isMacWindow } from './core/shortcut-map.js';

export const REQUEST_ID_PATTERN = /^[0-9a-f]{32}$/;

export const DEFAULT_RETRY_BASE_MS = 1000;
export const DEFAULT_RETRY_MAX_MS = 30000;
export const DEFAULT_MAX_RETRIES = 5;

export function isRequestId(value) {
  return typeof value === 'string' && REQUEST_ID_PATTERN.test(value);
}

/**
 * True for an equation file the user opened from Finder. Formularly's macOS
 * window opens it as File > Open does: as a document of its own that keeps its
 * file name and folder for Save. Equations from Word or PowerPoint carry an
 * origin, and data links are temporary files; both load into the current
 * document.
 */
export function isOpenedFile(doc, desktop) {
  const path = String(doc?.path || '');
  return isMacWindow(desktop) && !doc?.origin && /\.(eqe|fqeq)$/i.test(path) && !/\/incoming\/[0-9a-f]{32}-[^/]*$/.test(path);
}

export function handoffIdFromSearch(search) {
  if (typeof search !== 'string' || !search) return null;
  try {
    const id = new URLSearchParams(search).get('handoff');
    return isRequestId(id) ? id : null;
  } catch {
    return null;
  }
}

export function formatForName(name) {
  const value = String(name || '').toLowerCase();
  if (value.endsWith('.eqe') || value.endsWith('.fqeq') || value.endsWith('.json')) return 'eqe';
  if (value.endsWith('.mml') || value.endsWith('.xml')) return 'mathml';
  return 'latex';
}

export function cleanHandoffAddress(href) {
  try {
    const url = new URL(href);
    url.searchParams.delete('handoff');
    return url.pathname + (url.search || '') + (url.hash || '');
  } catch {
    return href;
  }
}

export function randomClientId(cryptoImpl) {
  const source = cryptoImpl || (typeof crypto !== 'undefined' ? crypto : null);
  const bytes = new Uint8Array(16);
  if (source && typeof source.getRandomValues === 'function') {
    source.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  }
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}

export function originLabel(origin) {
  const value = String(origin || '').toLowerCase();
  if (value === 'word') return 'Word';
  if (value === 'powerpoint') return 'PowerPoint';
  if (value === 'web') return 'Office for the web';
  if (value === 'desktop') return 'the desktop app';
  return '';
}

export function createHandoffClient(options = {}) {
  const win = options.win || (typeof window !== 'undefined' ? window : null);
  const fetchImpl = options.fetch || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  const EventSourceImpl = options.EventSource || (typeof EventSource !== 'undefined' ? EventSource : null);
  const loadDocument = options.loadDocument;
  const toast = typeof options.toast === 'function' ? options.toast : () => {};
  const onStatus = typeof options.onStatus === 'function' ? options.onStatus : null;
  const clientId = options.clientId || randomClientId(options.crypto);
  const retryBaseMs = Math.max(1, Number(options.retryBaseMs ?? DEFAULT_RETRY_BASE_MS) || DEFAULT_RETRY_BASE_MS);
  const retryMaxMs = Math.max(retryBaseMs, Number(options.retryMaxMs ?? DEFAULT_RETRY_MAX_MS) || DEFAULT_RETRY_MAX_MS);
  const maxRetries = Math.max(0, Math.floor(Number(options.maxRetries ?? DEFAULT_MAX_RETRIES) || 0));
  let source = null;
  let reconnectTimer = null;
  let stopped = false;
  let connected = false;
  let attempts = 0;
  let exhausted = false;
  let lastStatusKey = '';

  function setStatus(state, detail = {}) {
    const status = { state, attempt: attempts, maxRetries, ...detail };
    const key = JSON.stringify(status);
    if (key === lastStatusKey) return;
    lastStatusKey = key;
    if (!onStatus) return;
    try { onStatus(status); } catch { /* Status reporting must not break handoff. */ }
  }

  function clearReconnect() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  async function postJson(path, body) {
    if (!fetchImpl) throw new Error('fetch is unavailable');
    const response = await fetchImpl(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  async function claim(id, { focus = true } = {}) {
    if (!isRequestId(id)) throw new Error('Invalid handoff id');
    if (!fetchImpl) throw new Error('fetch is unavailable');
    const response = await fetchImpl(`/api/handoff/requests/${id}/document`, {
      headers: { Accept: 'application/json' },
    });
    let doc = null;
    try { doc = await response.json(); } catch { doc = null; }
    if (!response.ok || !doc || !doc.ok) {
      throw new Error((doc && doc.error) || `HTTP ${response.status}`);
    }
    if (typeof loadDocument === 'function') await loadDocument(doc);
    try {
      await postJson(`/api/handoff/requests/${id}/ack`, {});
    } catch {
      /* Releasing the pending request is best effort. */
    }
    if (focus && win && typeof win.focus === 'function') {
      try { win.focus(); } catch { /* Window managers may refuse focus. */ }
    }
    const label = originLabel(doc.origin);
    const name = doc.name || doc.title || 'equation';
    toast(label ? `Opened ${name} from ${label}` : `Opened ${name}`, 'success');
    return doc;
  }

  async function handleMessage(raw) {
    let message = null;
    try { message = JSON.parse(String(raw || '')); } catch { return; }
    if (!message || typeof message !== 'object') return;
    if (message.type === 'hello') {
      connected = true;
      attempts = 0;
      exhausted = false;
      clearReconnect();
      setStatus('connected', { clientId: message.client_id || clientId, pending: Number(message.pending) || 0 });
      reportActivity();
      return;
    }
    if (message.type !== 'open' || !message.request || !isRequestId(message.request.id)) return;
    const id = message.request.id;
    try {
      await claim(id);
    } catch (err) {
      toast(`Could not open the equation: ${err && err.message ? err.message : err}`, 'error', 4000);
    }
  }

  function reportActivity() {
    if (!fetchImpl || (!source && !connected)) return;
    try {
      const pending = fetchImpl('/api/handoff/activity', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: clientId }),
      });
      if (pending && typeof pending.then === 'function') {
        pending.then(response => {
          if (response && typeof response.text === 'function') return response.text();
          return null;
        }).catch(() => {});
      }
    } catch {
      /* Activity reporting is optional. */
    }
  }

  function scheduleFailure(reason) {
    if (stopped) return;
    connected = false;
    attempts += 1;
    if (attempts > maxRetries) {
      exhausted = true;
      setStatus('offline', { reason });
      return;
    }
    const delay = Math.min(retryBaseMs * (2 ** (attempts - 1)), retryMaxMs);
    setStatus('retrying', { reason, nextDelayMs: delay });
    clearReconnect();
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect(attempts).catch(() => {});
    }, delay);
  }

  async function connect(attempt = 0) {
    if (stopped || source || !fetchImpl || !EventSourceImpl) return null;
    if (attempt === 0) {
      if (exhausted || attempts) {
        exhausted = false;
        attempts = 0;
        clearReconnect();
      }
    } else if (exhausted) {
      return null;
    }
    if (!connected) setStatus(attempt > 0 ? 'retrying' : 'connecting', { attempt });
    let response = null;
    try {
      response = await fetchImpl('/api/handoff/ping', { headers: { Accept: 'application/json' } });
    } catch {
      response = null;
    }
    if (stopped || source) return null;
    if (!response) {
      scheduleFailure('network');
      return null;
    }
    if (!response.ok) {
      const status = response.status;
      if (status === 403 || status === 404 || status === 501) {
        exhausted = true;
        connected = false;
        setStatus('unavailable', { httpStatus: status });
        return null;
      }
      scheduleFailure(`http-${status}`);
      return null;
    }
    let stream = null;
    try {
      stream = new EventSourceImpl(`/api/handoff/events?client=${clientId}`);
    } catch {
      scheduleFailure('eventsource');
      return null;
    }
    source = stream;
    stream.onopen = () => {
      if (source !== stream) return;
      connected = true;
      attempts = 0;
      exhausted = false;
      setStatus('connected', { clientId });
    };
    stream.onmessage = event => { handleMessage(event && event.data); };
    stream.onerror = () => {
      if (source !== stream) return;
      try { stream.close(); } catch { /* */ }
      source = null;
      scheduleFailure('stream-error');
    };
    reportActivity();
    return null;
  }

  function handleWake() {
    reportActivity();
    if (!stopped && !source && !reconnectTimer && exhausted) {
      exhausted = false;
      attempts = 0;
      connect(0).catch(() => {});
    }
  }

  async function start() {
    if (!win || !fetchImpl) return null;
    const search = (win.location && win.location.search) || '';
    const id = options.initialId || handoffIdFromSearch(search);
    if (id) {
      try {
        await claim(id);
        if (win.history && typeof win.history.replaceState === 'function' && win.location) {
          try { win.history.replaceState(null, '', cleanHandoffAddress(win.location.href)); } catch { /* */ }
        }
      } catch (err) {
        toast(`Could not open the equation: ${err && err.message ? err.message : err}`, 'error', 4000);
      }
    }
    if (win.addEventListener) {
      win.addEventListener('focus', handleWake);
    }
    if (typeof document !== 'undefined' && document.addEventListener) {
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') handleWake();
      });
    }
    connect(0).catch(() => {});
    return { clientId, claim, reportActivity, stop };
  }

  function stop() {
    stopped = true;
    clearReconnect();
    if (source && typeof source.close === 'function') {
      try { source.close(); } catch { /* */ }
    }
    source = null;
    connected = false;
    setStatus('stopped');
  }

  return { clientId, start, connect, claim, stop, reportActivity };
}

export function initHandoff({ loadDocument, toast, onStatus } = {}) {
  const client = createHandoffClient({ loadDocument, toast, onStatus });
  client.start().catch(() => {});
  return client;
}
