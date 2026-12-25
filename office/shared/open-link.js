// Link helpers shared by the Word and PowerPoint task panes.
//
// Copy this file to office/shared/open-link.js. A document stores either a
// compact marker (`formularly:eq:<id>` in alt text or a shape tag) or a
// clickable link. Clicking a link on the desktop hands it to Formularly
// through the OS protocol handler; inside a task pane (including Word and
// PowerPoint for the web) the helpers below talk to the local Formularly
// service instead, which keeps the same token, opening-mode and single-use
// rules.

export const OPEN_SCHEME = 'formularly';
export const MARKER_PREFIX = 'formularly:eq:';
export const ALT_TEXT_PREFIX = 'Formularly equation ';
const TOKEN_RE = /^fq1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
const CANONICAL_ID_RE = /^eq_[0-9A-HJKMNP-TV-Z]{12}$/;
const LEGACY_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$/;
const ID_PATTERN = '(?:eq_[0-9A-HJKMNP-TV-Z]{12}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12})';
const MARKER_RE = new RegExp('formularly:(?:eq:|(?://)?equation/)(' + ID_PATTERN + ')', 'g');
const ANCHOR_RE = new RegExp('\\[?eqe:v1:(' + ID_PATTERN + ')(?:#r(\\d+))?\\]?', 'g');
const LEGACY_ANCHOR_RE = new RegExp('\\[?meq:(' + ID_PATTERN + ')(?:#r(\\d+))?\\]?', 'g');
const NATIVE_ALT_RE = new RegExp('Formularly\\s+equation\\s+(' + ID_PATTERN + ')(?:\\s+rev\\s+(\\d+))?', 'gi');

function isKnownEquationId(id) {
  return CANONICAL_ID_RE.test(String(id || '')) || LEGACY_UUID_RE.test(String(id || ''));
}

function encodeId(id) {
  const value = String(id || '');
  if (!ID_RE.test(value) || value.includes('..')) throw new Error('Invalid equation id');
  return encodeURIComponent(value);
}

/** `formularly://open?token=<token>` for the OS URL handler. */
export function buildProtocolUrl(token) {
  if (!TOKEN_RE.test(String(token || ''))) throw new Error('Invalid open token');
  return `${OPEN_SCHEME}://open?token=${token}`;
}

/** `https://host/#open=<token>` for Word/PowerPoint for the web. */
export function buildWebDeepLink(token, base = 'https://localhost:8443') {
  if (!TOKEN_RE.test(String(token || ''))) throw new Error('Invalid open token');
  const root = String(base || '').replace(/\/+$/, '');
  if (!/^https?:\/\//i.test(root)) throw new Error('Base URL must be absolute');
  return `${root}/#open=${token}`;
}

/** Stable link stored in a hyperlink, tag or alt text. */
export function buildEquationLink(equationId) {
  return `${OPEN_SCHEME}://equation/${encodeId(equationId)}`;
}

/** Alt text that names the equation so a picture can be recognised again. */
export function buildAltText(equationId, rev = null) {
  const value = String(equationId || '');
  if (!ID_RE.test(value) || value.includes('..')) throw new Error('Invalid equation id');
  const number = Number(rev);
  return Number.isInteger(number) && number > 0
    ? `${ALT_TEXT_PREFIX}${value} rev ${number}`
    : ALT_TEXT_PREFIX + value;
}

/** Parse formularly:// and web deep links. Returns null for anything else. */
export function parseOpenLink(url) {
  const raw = String(url || '').trim();
  if (!raw || raw.length > 4096) return null;
  if (/^formularly:/i.test(raw)) {
    let rest = raw.slice(OPEN_SCHEME.length + 1);
    if (rest.startsWith('//')) rest = rest.slice(2);
    const qIndex = rest.indexOf('?');
    const before = qIndex >= 0 ? rest.slice(0, qIndex) : rest;
    const query = qIndex >= 0 ? rest.slice(qIndex + 1) : '';
    const parts = before.split('/').filter(Boolean);
    const action = (parts.shift() || '').toLowerCase();
    const params = new URLSearchParams(query);
    if (action === 'open') {
      const token = params.get('token');
      if (token && TOKEN_RE.test(token)) return { kind: 'protocol', action: 'open', token };
      const id = params.get('id');
      if (id && ID_RE.test(id)) {
        return {
          kind: 'id', action: 'open', equationId: id,
          document: params.get('doc'), rev: params.get('rev') ? Number(params.get('rev')) : null,
          mode: params.get('mode'),
        };
      }
      return null;
    }
    if (action === 'equation' && parts.length === 1 && ID_RE.test(parts[0])) {
      return {
        kind: 'id', action: 'equation', equationId: parts[0],
        document: params.get('doc'), rev: params.get('rev') ? Number(params.get('rev')) : null,
        mode: params.get('mode'),
      };
    }
    return null;
  }
  if (/^https?:\/\//i.test(raw)) {
    let parsed;
    try { parsed = new URL(raw); } catch { return null; }
    if (parsed.username || parsed.password) return null;
    let token = null;
    if (parsed.hash.startsWith('#open=') || parsed.hash.startsWith('#token=')) {
      token = decodeURIComponent(parsed.hash.slice(parsed.hash.indexOf('=') + 1));
    }
    if (!token) {
      token = parsed.searchParams.get('open') || parsed.searchParams.get('token');
    }
    if (token && TOKEN_RE.test(token)) return { kind: 'web', action: 'open', token, webBase: parsed.origin + parsed.pathname };
  }
  return null;
}

/** Extract equation ids from markers, anchors or native alt text. */
export function equationIdsFromText(text) {
  const value = String(text || '');
  const found = [];
  const add = (id) => { if (isKnownEquationId(id) && !found.includes(id)) found.push(id); };
  MARKER_RE.lastIndex = 0;
  for (const match of value.matchAll(MARKER_RE)) add(match[1]);
  for (const re of [ANCHOR_RE, LEGACY_ANCHOR_RE]) {
    re.lastIndex = 0;
    for (const match of value.matchAll(re)) add(match[1]);
  }
  NATIVE_ALT_RE.lastIndex = 0;
  for (const match of value.matchAll(NATIVE_ALT_RE)) add(match[1]);
  const alt = ALT_TEXT_PREFIX.trim();
  if (value.startsWith(alt)) {
    const candidate = value.slice(alt.length).trim().split(/\s+/)[0];
    add(candidate);
  }
  return found;
}

/**
 * Inspect a selection-like object (`hyperlink`, `altText`, `tag`, `title`,
 * `text`) and return the first equation id or open link found.
 */
export function findOpenTarget(source) {
  if (!source) return null;
  const values = [];
  if (typeof source === 'string') values.push(source);
  else {
    for (const key of ['hyperlink', 'altText', 'alt', 'tag', 'title', 'name', 'text']) {
      if (typeof source[key] === 'string') values.push(source[key]);
    }
  }
  for (const value of values) {
    const link = parseOpenLink(value);
    if (link) return link;
    const ids = equationIdsFromText(value);
    if (ids.length) return { kind: 'id', action: 'open', equationId: ids[0] };
  }
  return null;
}

async function postJson(fetchImpl, base, path, body) {
  const root = String(base || '').replace(/\/+$/, '');
  const response = await fetchImpl(root + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok || !data || data.ok === false) {
    const error = new Error((data && data.error) || `Request failed (${response.status})`);
    error.code = (data && data.code) || 'request_failed';
    error.status = response.status;
    throw error;
  }
  return data;
}

/** POST /api/open/request — mint a signed token and URLs. */
export function requestOpen(fetchImpl, base, info = {}) {
  return postJson(fetchImpl, base, '/api/open/request', {
    equationId: info.equationId || info.id,
    document: info.document ?? info.doc ?? null,
    rev: info.rev ?? null,
    mode: info.mode || 'auto',
    host: info.host || 'word',
    action: info.action || 'open',
    source: info.source || 'office',
    payload: info.payload ?? null,
    ttl: info.ttl ?? null,
  });
}

/** Default local service base for a task pane (the pane is loaded from it). */
export function defaultOpenBase(baseUrl = '') {
  if (baseUrl) return String(baseUrl).replace(/\/+$/, '');
  if (typeof location !== 'undefined' && typeof location.origin === 'string' && location.origin.startsWith('http')) {
    return location.origin.replace(/\/+$/, '');
  }
  return 'https://localhost:8443';
}

/**
 * Ask the local service to open an equation in Formularly and open the web
 * link when the service could only queue it for the browser (`via: "pending"`).
 * The caller supplies `openWindow(url)` so tests can observe the navigation.
 */
export async function openEquationInFormularly(fetchImpl, info = {}) {
  const base = defaultOpenBase(info.baseUrl || '');
  const result = await launchOpen(fetchImpl, base, {
    equationId: info.equationId || info.id,
    document: info.document ?? info.doc ?? null,
    rev: info.rev ?? null,
    mode: info.mode || 'auto',
    host: info.host || 'word',
    action: info.action || 'edit',
    source: info.source || 'office-pane',
    payload: info.payload ?? null,
  });
  const openWindow = typeof info.openWindow === 'function' ? info.openWindow : null;
  if (openWindow && result && result.webUrl && result.via === 'pending') openWindow(result.webUrl);
  return result;
}

/** POST /api/open/launch — focus a running instance or prepare a web link. */
export function launchOpen(fetchImpl, base, info = {}) {
  return postJson(fetchImpl, base, '/api/open/launch', {
    equationId: info.equationId || info.id,
    document: info.document ?? info.doc ?? null,
    rev: info.rev ?? null,
    mode: info.mode || 'auto',
    host: info.host || 'word',
    action: info.action || 'open',
    source: info.source || 'office',
    payload: info.payload ?? null,
  });
}

/** POST /api/open/consume — exchange a token for the stored equation payload. */
export function consumeOpen(fetchImpl, base, token, equationId = null) {
  return postJson(fetchImpl, base, '/api/open/consume',
    equationId ? { token, equationId } : { token });
}

/** POST /api/open/active — report the equation loaded in the task pane. */
export function setActiveEquation(fetchImpl, base, info = {}) {
  return postJson(fetchImpl, base, '/api/open/active', info);
}
