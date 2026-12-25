/**
 * Hand an equation to the local Formularly window from an Office add-in pane.
 *
 * The add-in pane is served by the same local server as the app, so it can
 * call the local handoff API directly. When the API is unavailable (for
 * example inside a cached pane) the formularly:// address can be handed to
 * the operating system instead, which starts or focuses Formularly and loads
 * the same file.
 */

export const REQUEST_ID_PATTERN = /^[0-9a-f]{32}$/;

export function randomRequestId(cryptoImpl) {
  const source = cryptoImpl || (typeof crypto !== 'undefined' ? crypto : null);
  const bytes = new Uint8Array(16);
  if (source && typeof source.getRandomValues === 'function') {
    source.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  }
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}

export function handoffUrlFor(path, options = {}) {
  if (!path || typeof path !== 'string') throw new Error('A document path is required');
  const mode = options.mode === 'window' ? 'window' : 'panel';
  const params = [['file', path], ['mode', mode]];
  if (options.origin) params.push(['origin', String(options.origin)]);
  if (options.title) params.push(['title', String(options.title)]);
  const query = params.map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`).join('&');
  return `formularly://edit?${query}`;
}

export async function openInFormularly(options = {}) {
  const {
    path, mode = 'panel', origin = 'word', title = '',
    fetchImpl = typeof fetch === 'function' ? fetch.bind(globalThis) : null,
    cryptoImpl = undefined, now = () => Date.now(), openWindow = null,
  } = options;
  if (!path) throw new Error('A document path is required');
  if (!fetchImpl) throw new Error('fetch is unavailable');
  const sessionResponse = await fetchImpl('/api/handoff/session', { headers: { Accept: 'application/json' } });
  let session = null;
  try { session = await sessionResponse.json(); } catch { session = null; }
  if (!sessionResponse.ok || !session || !session.ok || !session.token) {
    throw new Error((session && session.error) || 'The local Formularly service is not available');
  }
  const body = {
    request_id: randomRequestId(cryptoImpl),
    path,
    mode: mode === 'window' ? 'window' : 'panel',
    issued_at: Math.floor(now() / 1000),
  };
  if (origin) body.origin = String(origin);
  if (title) body.title = String(title);
  const response = await fetchImpl('/api/handoff/open', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${session.token}` },
    body: JSON.stringify(body),
  });
  let result = null;
  try { result = await response.json(); } catch { result = null; }
  if (!response.ok || !result || !result.ok) {
    throw new Error((result && result.error) || `HTTP ${response.status}`);
  }
  if (result.action === 'open_url' && result.window_url && typeof openWindow === 'function') {
    openWindow(result.window_url);
  }
  return result;
}
