/**
 * Editing session client for equations opened from an embedded object.
 *
 * Word and PowerPoint hand an equation to Formularly through a private session
 * directory. The application is started with `?olesession=<id>` in its
 * address; when the equation opens in the window that is already running, the
 * window picks the session up from the local service's pending list instead.
 *
 * The module claims the session, loads the equation payload into the editor,
 * shows an Update / Cancel bar and posts the result document (updated payload
 * and picture, or the cancelled status) back to the local service, which
 * writes `result.json` into the session directory for the OLE server.
 */

export const OLE_SESSION_PARAM = 'olesession';
export const OLE_SESSION_ID_PATTERN = /^[0-9a-f]{32}$/;
export const DEFAULT_POLL_MS = 2000;
export const DEFAULT_BACKGROUND_POLL_MS = 60000;

export function isOleSessionId(value) {
  return typeof value === 'string' && OLE_SESSION_ID_PATTERN.test(value);
}

export function oleSessionIdFromSearch(search) {
  if (typeof search !== 'string' || !search) return null;
  try {
    const id = new URLSearchParams(search).get(OLE_SESSION_PARAM);
    return isOleSessionId(id) ? id : null;
  } catch {
    return null;
  }
}

export function cleanOleSessionAddress(href) {
  try {
    const url = new URL(href);
    url.searchParams.delete(OLE_SESSION_PARAM);
    return url.pathname + (url.search || '') + (url.hash || '');
  } catch {
    return href;
  }
}

/** Polling delay: fast while the editor is visible, sparse while it is hidden. */
export function effectivePollMs(visibilityState, pollMs = DEFAULT_POLL_MS, backgroundPollMs = DEFAULT_BACKGROUND_POLL_MS) {
  const foreground = Number.isFinite(pollMs) && pollMs > 0 ? pollMs : DEFAULT_POLL_MS;
  if (visibilityState === 'hidden') {
    const background = Number.isFinite(backgroundPollMs) && backgroundPollMs > 0 ? backgroundPollMs : DEFAULT_BACKGROUND_POLL_MS;
    return Math.max(foreground, background);
  }
  return foreground;
}

export function randomClientId(cryptoImpl) {
  const source = cryptoImpl || (typeof crypto !== 'undefined' ? crypto : null);
  const bytes = new Uint8Array(8);
  if (source && typeof source.getRandomValues === 'function') {
    source.getRandomValues(bytes);
  } else {
    for (let index = 0; index < bytes.length; index += 1) bytes[index] = Math.floor(Math.random() * 256);
  }
  return `w${Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')}`;
}

/** Encode picture bytes as base64 (browser or Node). */
export function bytesToBase64(bytes) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (typeof btoa === 'function') {
    let binary = '';
    const chunk = 0x8000;
    for (let offset = 0; offset < data.length; offset += chunk) {
      binary += String.fromCharCode.apply(null, data.subarray(offset, offset + chunk));
    }
    return btoa(binary);
  }
  if (typeof Buffer !== 'undefined') return Buffer.from(data).toString('base64');
  throw new Error('base64 encoding is unavailable');
}

function modeLabel(mode) {
  return mode === 'window' ? 'separate window' : 'panel beside the document';
}

export const DISCONNECTED_MESSAGE = 'The document is no longer connected. Your edit was not sent — save or copy the equation to keep it, then close this window.';

export function isConnectionLost(error, status) {
  if (status === 404 || status === 410) return true;
  const message = String((error && error.message) || error || '');
  return error instanceof TypeError || /failed to fetch|fetch failed|networkerror|load failed|network request failed/i.test(message);
}

export function createOleSessionClient(options = {}) {
  const win = options.win || (typeof window !== 'undefined' ? window : null);
  const doc = options.doc || (typeof document !== 'undefined' ? document : null);
  const fetchImpl = options.fetch || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  const toast = typeof options.toast === 'function' ? options.toast : () => {};
  const loadEquation = typeof options.loadEquation === 'function' ? options.loadEquation : null;
  const snapshotEquation = typeof options.snapshotEquation === 'function' ? options.snapshotEquation : null;
  const renderPreview = typeof options.renderPreview === 'function' ? options.renderPreview : null;
  const saveEquation = typeof options.saveEquation === 'function' ? options.saveEquation : null;
  const copyEquation = typeof options.copyEquation === 'function' ? options.copyEquation : null;
  const clientId = options.clientId || randomClientId(options.crypto);
  const pollMs = Number.isFinite(options.pollMs) && options.pollMs > 0 ? options.pollMs : DEFAULT_POLL_MS;
  const backgroundPollMs = Number.isFinite(options.backgroundPollMs) && options.backgroundPollMs > 0 ? options.backgroundPollMs : DEFAULT_BACKGROUND_POLL_MS;
  const NavigatorImpl = options.navigator || (typeof navigator !== 'undefined' ? navigator : null);

  let active = null;
  let bar = null;
  let pollTimer = null;
  let pollTick = null;
  let polling = false;
  let stopped = false;
  let bound = false;
  let disconnected = false;

  async function requestJson(path, init = {}) {
    if (!fetchImpl) throw new Error('fetch is unavailable');
    const response = await fetchImpl(path, init);
    let body = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    return { response, body };
  }

  function postJson(path, payload, extra = {}) {
    return requestJson(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(payload || {}),
      ...extra,
    });
  }

  function make(tag, attrs = {}, text = null) {
    if (!doc || typeof doc.createElement !== 'function') return null;
    const node = doc.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else node.setAttribute(key, value === true ? '' : String(value));
    }
    if (text != null) node.textContent = text;
    return node;
  }

  function ensureBar() {
    if (bar) return bar;
    if (!doc || typeof doc.createElement !== 'function' || !doc.body) return null;
    const root = make('div', {
      class: 'frm-ole-session',
      'data-role': 'ole-session',
      role: 'region',
      'aria-label': 'Equation editing session',
    });
    if (!root) return null;
    root.style.position = 'fixed';
    root.style.right = '16px';
    root.style.bottom = '16px';
    root.style.zIndex = '1200';
    root.style.display = 'none';
    root.style.gap = '10px';
    root.style.alignItems = 'center';
    root.style.padding = '10px 14px';
    root.style.borderRadius = '10px';
    root.style.background = '#111827';
    root.style.color = '#f9fafb';
    root.style.boxShadow = '0 10px 30px rgba(15, 23, 42, .35)';
    root.style.font = '14px/1.35 system-ui, -apple-system, "Segoe UI", sans-serif';
    const status = make('span', { class: 'frm-ole-status', 'data-role': 'status', role: 'status', 'aria-live': 'polite' });
    const update = make('button', { type: 'button', class: 'frm-ole-update', 'data-action': 'update' }, 'Update equation');
    const cancel = make('button', { type: 'button', class: 'frm-ole-cancel', 'data-action': 'cancel' }, 'Cancel');
    const save = make('button', { type: 'button', class: 'frm-ole-save', 'data-action': 'save' }, 'Save equation');
    const copy = make('button', { type: 'button', class: 'frm-ole-copy', 'data-action': 'copy' }, 'Copy equation');
    update.style.padding = '6px 12px';
    update.style.borderRadius = '7px';
    update.style.border = '0';
    update.style.background = '#22c55e';
    update.style.color = '#052e16';
    update.style.fontWeight = '600';
    update.style.cursor = 'pointer';
    cancel.style.padding = '6px 12px';
    cancel.style.borderRadius = '7px';
    cancel.style.border = '1px solid rgba(249, 250, 251, .35)';
    cancel.style.background = 'transparent';
    cancel.style.color = '#f9fafb';
    cancel.style.cursor = 'pointer';
    for (const button of [save, copy]) {
      button.style.padding = '6px 12px';
      button.style.borderRadius = '7px';
      button.style.border = '1px solid rgba(249, 250, 251, .35)';
      button.style.background = 'transparent';
      button.style.color = '#f9fafb';
      button.style.cursor = 'pointer';
    }
    save.style.display = 'none';
    copy.style.display = 'none';
    root.appendChild(status);
    root.appendChild(update);
    root.appendChild(cancel);
    root.appendChild(save);
    root.appendChild(copy);
    doc.body.appendChild(root);
    update.addEventListener('click', () => { updateEquation(); });
    cancel.addEventListener('click', () => { cancelSession(); });
    save.addEventListener('click', () => { if (saveEquation) saveEquation(); });
    copy.addEventListener('click', () => { if (copyEquation) copyEquation(); });
    bar = { root, status, update, cancel, save, copy };
    return bar;
  }

  function setStatus(text) {
    if (!bar) return;
    bar.status.textContent = text || '';
  }

  function showBar(text) {
    const controls = ensureBar();
    if (!controls) return;
    disconnected = false;
    controls.root.style.display = 'flex';
    controls.update.disabled = false;
    controls.cancel.disabled = false;
    controls.cancel.textContent = 'Cancel';
    controls.save.style.display = 'none';
    controls.copy.style.display = 'none';
    setStatus(text);
  }

  function showDisconnected() {
    disconnected = true;
    const controls = ensureBar();
    if (!controls) return;
    controls.update.disabled = true;
    if (saveEquation) controls.save.style.display = '';
    if (copyEquation) controls.copy.style.display = '';
    setStatus(DISCONNECTED_MESSAGE);
  }

  function hideBar() {
    if (!bar) return;
    bar.root.style.display = 'none';
  }

  function clearAddress() {
    if (!win || !win.location) return;
    try {
      if (win.history && typeof win.history.replaceState === 'function') {
        win.history.replaceState(null, '', cleanOleSessionAddress(win.location.href));
      }
    } catch {
      /* Leaving the address alone is harmless. */
    }
  }

  function finish() {
    active = null;
    disconnected = false;
    hideBar();
    clearAddress();
  }

  /** Claim a session for this window and load its equation into the editor. */
  async function openSession(id) {
    if (!isOleSessionId(id)) return null;
    if (active && active.id === id) return active;
    if (active) await cancelSession();
    const claimed = await postJson(`/api/ole/sessions/${id}/claim`, { client_id: clientId });
    if (claimed.response.status === 409) {
      toast('The equation is already open in another Formularly window', 'info', 3200);
      return null;
    }
    if (!claimed.response.ok || !claimed.body || !claimed.body.ok) {
      toast('The equation session is no longer available', 'error', 3200);
      return null;
    }
    const { response, body } = await requestJson(`/api/ole/sessions/${id}`, { headers: { Accept: 'application/json' } });
    if (!response.ok || !body || !body.ok) {
      toast('The equation session is no longer available', 'error', 3200);
      return null;
    }
    const request = body.request && typeof body.request === 'object' ? body.request : {};
    const payload = request.payload;
    if (!payload || typeof payload !== 'object') {
      await postJson(`/api/ole/sessions/${id}/result`, { status: 'failed', error: 'the session has no equation payload' });
      toast('The equation session has no equation to edit', 'error', 3200);
      return null;
    }
    const mode = body.mode || request.mode || 'panel';
    active = { id, request, mode, title: body.title || request.equationId || 'equation' };
    try {
      if (loadEquation) loadEquation(payload, { request, equation: body.equation || null, mode });
    } catch (err) {
      const message = String((err && err.message) || err);
      await postJson(`/api/ole/sessions/${id}/result`, { status: 'failed', error: message });
      active = null;
      toast(`Could not open the equation: ${message}`, 'error', 3600);
      return null;
    }
    showBar(`Opened from your document (${modeLabel(mode)}). Update the equation to send the change back.`);
    return active;
  }

  /** Send the edited equation (and its picture) back to the document. */
  async function updateEquation() {
    if (!active) return { ok: false, error: 'no editing session is open' };
    const id = active.id;
    setStatus('Updating the equation…');
    try {
      const equation = snapshotEquation ? await snapshotEquation() : null;
      if (!equation || typeof equation !== 'object') throw new Error('the editor has no equation to update');
      let preview = null;
      if (renderPreview) {
        try {
          preview = await renderPreview(equation);
        } catch {
          preview = null;
        }
      }
      // Ask to keep the session: the user can go on editing and update the
      // same equation again as often as wanted.
      const payload = { status: 'saved', equation, keep_open: true };
      if (preview && preview.length) payload.preview = { kind: 'png', base64: bytesToBase64(preview) };
      const { response, body } = await postJson(`/api/ole/sessions/${id}/result`, payload);
      if (!response.ok || !body || !body.ok) {
        const error = new Error((body && body.error) || `HTTP ${response.status}`);
        error.status = response.status;
        throw error;
      }
      if (body.keep_open && active && active.id === id) {
        active.updates = (active.updates || 0) + 1;
        if (bar) bar.cancel.textContent = 'Close';
        setStatus('Updated in your document. Keep editing and update again any time; close this window when you are done.');
        toast('Equation updated in your document', 'success', 2600);
        return { ok: true, status: 'saved', sessionId: id, keepOpen: true };
      }
      finish();
      toast('Equation updated in your document', 'success', 2600);
      return { ok: true, status: 'saved', sessionId: id };
    } catch (err) {
      const message = String((err && err.message) || err);
      const status = Number(err && err.status) || 0;
      if (isConnectionLost(err, status)) {
        showDisconnected();
        return { ok: false, error: message, disconnected: true };
      }
      setStatus(`Could not update the equation: ${message}`);
      return { ok: false, error: message, disconnected: false };
    }
  }

  /** Close the session without changing the document. */
  async function cancelSession() {
    if (!active) return { ok: false };
    const id = active.id;
    // After an update the document already holds the last sent equation:
    // closing keeps it ('closed'); before any update it is a cancel.
    const status = active.updates ? 'closed' : 'cancelled';
    finish();
    try {
      await postJson(`/api/ole/sessions/${id}/result`, { status });
    } catch {
      /* The OLE server treats a closed editor without a result as cancelled. */
    }
    return { ok: true, status, sessionId: id };
  }

  function cancelOnLeave() {
    if (!active) return;
    const id = active.id;
    const body = JSON.stringify({ status: active.updates ? 'closed' : 'cancelled' });
    active = null;
    try {
      if (NavigatorImpl && typeof NavigatorImpl.sendBeacon === 'function' && typeof Blob === 'function') {
        const blob = new Blob([body], { type: 'application/json' });
        if (NavigatorImpl.sendBeacon(`/api/ole/sessions/${id}/result`, blob)) return;
      }
    } catch {
      /* Fall through to a keep-alive request. */
    }
    try {
      if (fetchImpl) {
        fetchImpl(`/api/ole/sessions/${id}/result`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body,
          keepalive: true,
        }).catch(() => {});
      }
    } catch {
      /* Nothing else can be done while the page is closing. */
    }
  }

  /** Ask the service for a session that opens in the running window. */
  async function pollPending() {
    if (stopped || !fetchImpl) return;
    try {
      const response = await fetchImpl('/api/ole/pending', { headers: { Accept: 'application/json' } });
      if (!response.ok) {
        const status = response.status;
        if (status === 403 || status === 404 || status === 501) stopPolling();
        return;
      }
      const body = await response.json();
      const waiting = Array.isArray(body && body.sessions) ? body.sessions : [];
      const next = waiting.find(item => item && item.mode === 'panel' && isOleSessionId(item.session_id));
      if (next && !active) await openSession(next.session_id);
    } catch {
      /* The service may be restarting; the next tick tries again. */
    }
  }

  function nextPollDelay() {
    return effectivePollMs(doc && doc.visibilityState, pollMs, backgroundPollMs);
  }

  function startPolling() {
    if (polling || stopped) return;
    polling = true;
    const tick = async () => {
      if (stopped || !polling) return;
      await pollPending();
      if (polling && !stopped) pollTimer = setTimeout(tick, nextPollDelay());
    };
    pollTick = tick;
    pollTimer = setTimeout(tick, Math.min(pollMs, 400));
  }

  function stopPolling() {
    polling = false;
    pollTick = null;
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function resumeVisiblePolling() {
    if (stopped || !polling || !pollTick || !doc || doc.visibilityState !== 'visible') return;
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = setTimeout(pollTick, 0);
  }

  function bindLifecycle() {
    if (bound) return;
    bound = true;
    if (win && typeof win.addEventListener === 'function') {
      win.addEventListener('pagehide', cancelOnLeave);
      win.addEventListener('beforeunload', cancelOnLeave);
    }
    if (doc && typeof doc.addEventListener === 'function') {
      doc.addEventListener('visibilitychange', resumeVisiblePolling);
    }
  }

  async function start() {
    bindLifecycle();
    const search = (win && win.location && win.location.search) || '';
    const id = options.initialId || oleSessionIdFromSearch(search);
    if (id) {
      const session = await openSession(id);
      if (session) clearAddress();
    }
    if (options.poll !== false) startPolling();
    return { clientId };
  }

  function stop() {
    stopped = true;
    stopPolling();
  }

  function status() {
    return {
      active: Boolean(active),
      sessionId: active ? active.id : null,
      mode: active ? active.mode : null,
      clientId,
      polling,
    };
  }

  return {
    clientId,
    start,
    stop,
    status,
    openSession,
    update: updateEquation,
    cancel: cancelSession,
    pollPending,
    stopPolling,
    elements: () => (bar ? { root: bar.root, status: bar.status, update: bar.update, cancel: bar.cancel, save: bar.save, copy: bar.copy } : null),
  };
}

/** Create the session client and start listening for opening requests. */
export function installOleSession(options = {}) {
  const client = createOleSessionClient(options);
  client.start().catch(() => {});
  return client;
}

export default { installOleSession, createOleSessionClient, oleSessionIdFromSearch, cleanOleSessionAddress, bytesToBase64, isOleSessionId, isConnectionLost, DISCONNECTED_MESSAGE };
