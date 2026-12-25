// Browser/desktop hook for opening equations from signed links.
//
// Copy this file to app/js/ui/open-incoming.js and call installOpenIncoming()
// during app startup (see patches/app.js.diff). It reads `#open=<token>` (or
// `?open=<token>`) from the page URL, exchanges the single-use token at
// POST /api/open/consume, hands the result to the editor, reports the active
// equation at POST /api/open/active and removes the token from the address bar
// so a reload cannot replay it.
//
// openEquation() asks the local service to focus a running desktop instance
// (POST /api/open/launch) or opens the returned web URL when none is running.

const TOKEN_RE = /^fq1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;

function defaultFetch() {
  if (typeof fetch !== 'function') throw new Error('fetch is not available');
  return fetch.bind(globalThis);
}

function decodePart(value) {
  try { return decodeURIComponent(value); } catch { return value; }
}

/** Return the first valid open token found in the location hash or query. */
export function readOpenToken(locationLike = globalThis.location) {
  if (!locationLike) return null;
  const hash = String(locationLike.hash || '');
  if (hash.length > 1) {
    const body = hash.slice(1);
    for (const part of body.split('&')) {
      const eq = part.indexOf('=');
      if (eq < 0) continue;
      const key = part.slice(0, eq);
      if (key === 'open' || key === 'token') {
        const token = decodePart(part.slice(eq + 1));
        if (TOKEN_RE.test(token)) return token;
      }
    }
  }
  const search = String(locationLike.search || '');
  if (search.length > 1) {
    const params = new URLSearchParams(search);
    for (const key of ['open', 'token']) {
      const token = params.get(key);
      if (token && TOKEN_RE.test(token)) return token;
    }
  }
  return null;
}

/** Remove open/token parameters from the address bar without reloading. */
export function stripOpenToken(locationLike = globalThis.location, historyLike = globalThis.history) {
  if (!locationLike || !historyLike || typeof historyLike.replaceState !== 'function') return;
  const params = new URLSearchParams(locationLike.search || '');
  params.delete('open');
  params.delete('token');
  const search = params.toString();
  const kept = [];
  const hash = String(locationLike.hash || '');
  if (hash.length > 1) {
    for (const part of hash.slice(1).split('&')) {
      const key = part.split('=', 1)[0];
      if (key !== 'open' && key !== 'token') kept.push(part);
    }
  }
  const nextHash = kept.length ? '#' + kept.join('&') : '';
  const next = (locationLike.pathname || '/') + (search ? '?' + search : '') + nextHash;
  try { historyLike.replaceState(null, '', next); } catch { /* ignore */ }
}

async function postJson(fetchImpl, url, body) {
  const doFetch = fetchImpl || defaultFetch();
  const response = await doFetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok || !data || data.ok === false) {
    const message = (data && data.error) || `Request failed (${response.status})`;
    const error = new Error(message);
    error.code = (data && data.code) || 'request_failed';
    error.status = response.status;
    throw error;
  }
  return data;
}

/** Exchange a single-use token for the equation payload. */
export async function consumeOpenToken(fetchImpl, token, equationId = null) {
  if (!TOKEN_RE.test(String(token || ''))) {
    const error = new Error('Open token is malformed');
    error.code = 'malformed';
    throw error;
  }
  const body = equationId ? { token, equationId } : { token };
  return postJson(fetchImpl, '/api/open/consume', body);
}

/** Tell the local service which equation the editor now holds. */
export async function reportActiveEquation(fetchImpl, info = {}) {
  return postJson(fetchImpl, '/api/open/active', info);
}

/** Mint a signed token and URLs for an equation without consuming them. */
export async function requestOpenToken(fetchImpl, info = {}) {
  const payload = {
    equationId: info.equationId || info.id,
    document: info.document ?? info.doc ?? null,
    rev: info.rev ?? null,
    mode: info.mode || 'auto',
    host: info.host || 'web',
    action: info.action || 'open',
    source: info.source || 'app',
    payload: info.payload ?? null,
  };
  return postJson(fetchImpl, '/api/open/request', payload);
}

function defaultOpenWindow(url) {
  if (typeof globalThis.open === 'function') return globalThis.open(url, '_blank', 'noopener');
  return null;
}

/** Focus a running instance, or open the web URL in a window. */
export async function openEquation(fetchImpl, info = {}, options = {}) {
  const openWindow = options.openWindow || defaultOpenWindow;
  const launch = await postJson(fetchImpl, '/api/open/launch', {
    equationId: info.equationId || info.id,
    document: info.document ?? info.doc ?? null,
    rev: info.rev ?? null,
    mode: info.mode || 'auto',
    host: info.host || 'web',
    action: info.action || 'open',
    source: info.source || 'app',
    payload: info.payload ?? null,
  });
  if (launch.via === 'instance' || launch.launched) return launch;
  if (launch.webUrl) {
    openWindow(launch.webUrl);
    return { ...launch, openedWindow: true };
  }
  return launch;
}

/**
 * Install the open-link listener on the running app.
 *
 * `load(payload)` receives the consume response: `{ equationId, document, rev,
 * mode, payload }`, where `payload` is whatever the document host supplied
 * (`{ ast, latex, meta }` or null). It may be async.
 */
export function installOpenIncoming(options = {}) {
  const fetchImpl = options.fetchImpl || defaultFetch();
  const locationObj = options.locationObj || globalThis.location;
  const historyObj = options.historyObj || globalThis.history;
  const load = options.load || (() => {});
  const seen = new Set();
  let inFlight = null;

  async function handle(token) {
    if (!token || seen.has(token)) return null;
    seen.add(token);
    try {
      const result = await consumeOpenToken(fetchImpl, token);
      await load(result);
      try {
        await reportActiveEquation(fetchImpl, {
          equationId: result.equationId,
          document: result.document ?? null,
          rev: result.rev ?? null,
          mode: result.mode || null,
        });
      } catch { /* reporting is best effort */ }
      stripOpenToken(locationObj, historyObj);
      const doc = typeof document !== 'undefined' ? document.documentElement : null;
      if (doc && doc.dataset) doc.dataset.formularlyOpenMode = result.mode || '';
      if (typeof options.onOpened === 'function') options.onOpened(result);
      return result;
    } catch (error) {
      if (typeof options.onError === 'function') options.onError(error);
      return { ok: false, error: error.message, code: error.code || 'open_failed' };
    }
  }

  function run() {
    const token = readOpenToken(locationObj);
    if (!token) return Promise.resolve(null);
    inFlight = handle(token);
    return inFlight;
  }

  if (typeof globalThis.addEventListener === 'function') {
    globalThis.addEventListener('hashchange', () => { run(); });
  }
  return run();
}

export const __internal = { TOKEN_RE, postJson };
