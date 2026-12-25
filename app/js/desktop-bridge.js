/**
 * Focus-window bridge for Formularly.
 *
 * A detached tool opens in a window of its own that loads `?focus=<tool>`
 * (and an optional `&win=<id>`). The bridge uses the best window mechanism
 * available on the page:
 *
 * 1. A host-provided `window.formularlyDesktop.openFocus` (for example a
 *    desktop wrapper's preload script).
 * 2. Formularly's native window host: the injected `window.formularlyDesktop`
 *    bridge (`isNative`, `openWindow`) creates another native application
 *    window sized and titled for the tool. The desktop bridge adds
 *    `openFocus` to that injected object so the editor's detach control can
 *    call it.
 * 3. The local service (`POST /api/desktop/focus`), which relays the request
 *    to the desktop shell managing the page.
 * 4. A browser pop-up window (`window.open` with the `formularly-focus`
 *    feature name) when the page runs in a normal browser.
 *
 * Tool names, labels, sizes and the address shape match
 * `native/crates/formularly-core/src/focus.rs`.
 */

export const FOCUS_TOOLS = Object.freeze([
  'equation',
  'calculator',
  'chemistry',
  'solve',
  'graph',
  'handwriting',
  'library',
  'periodic',
  'history',
]);

export const FOCUS_TOOL_LABELS = Object.freeze({
  equation: 'Equation editor',
  calculator: 'Calculator',
  chemistry: 'Chemistry',
  solve: 'Solve & Steps',
  graph: 'Graph',
  handwriting: 'Handwriting',
  library: 'Library',
  periodic: 'Periodic table',
  history: 'History',
});

export const FOCUS_WINDOW_SIZES = Object.freeze({
  equation: Object.freeze([980, 760]),
  calculator: Object.freeze([620, 820]),
  chemistry: Object.freeze([920, 760]),
  solve: Object.freeze([960, 760]),
  graph: Object.freeze([960, 760]),
  handwriting: Object.freeze([960, 760]),
  library: Object.freeze([960, 760]),
  periodic: Object.freeze([1240, 840]),
  history: Object.freeze([760, 760]),
});

export const FOCUS_MIN_WIDTH = 320;
export const FOCUS_MIN_HEIGHT = 320;

const MAX_WINDOW_ID_LEN = 48;
const WINDOW_ID_PATTERN = /^[A-Za-z0-9_-]+$/;

export function isFocusTool(tool) {
  return typeof tool === 'string' && FOCUS_TOOLS.includes(tool);
}

export function focusToolLabel(tool) {
  return FOCUS_TOOL_LABELS[tool] || 'Formularly';
}

export function focusWindowTitle(tool) {
  return isFocusTool(tool) ? `${focusToolLabel(tool)} — Formularly` : 'Formularly';
}

/** Returns an error message for an invalid focus window id, or null. */
export function validateFocusWindowId(id) {
  if (typeof id !== 'string' || id.length === 0 || id.length > MAX_WINDOW_ID_LEN) {
    return `A focus window id must be 1 to ${MAX_WINDOW_ID_LEN} characters`;
  }
  if (!WINDOW_ID_PATTERN.test(id)) {
    return "A focus window id may contain letters, digits, '_' and '-'";
  }
  return null;
}

function baseUrl() {
  const href = typeof location !== 'undefined' && location && location.href ? String(location.href) : 'http://127.0.0.1/';
  try {
    return new URL('./', href);
  } catch {
    return new URL('http://127.0.0.1/');
  }
}

/** Address of the focus window for `tool`, relative to the current page. */
export function focusUrl(tool, windowId) {
  if (!isFocusTool(tool)) {
    throw new Error(`Unknown tool '${tool}'; expected one of: ${FOCUS_TOOLS.join(', ')}`);
  }
  const url = baseUrl();
  url.search = '';
  url.hash = '';
  url.searchParams.set('focus', tool);
  if (windowId !== undefined && windowId !== null && windowId !== '') {
    const problem = validateFocusWindowId(windowId);
    if (problem) throw new Error(problem);
    url.searchParams.set('win', windowId);
  }
  return url.toString();
}

/**
 * Accepts a tool name, a focus address (`?focus=calculator&win=w1`), an
 * object `{ tool, window }` or the desktop call shape `(url, tool, window)`.
 * Returns `{ tool, window }` or `{ error, code }`.
 */
export function normalizeFocusRequest(request, fallbackTool, fallbackWindow) {
  let tool = null;
  let windowId = null;
  if (typeof request === 'string') {
    const text = request.trim();
    if (text.includes('?') || text.includes('://') || text.startsWith('/') || text.startsWith('./')) {
      let url;
      try {
        url = new URL(text, baseUrl());
      } catch {
        return { error: `Invalid focus address '${request}'`, code: 'invalid_tool' };
      }
      tool = url.searchParams.get('focus');
      windowId = url.searchParams.get('win') ?? url.searchParams.get('window') ?? url.searchParams.get('id');
    } else {
      tool = text;
    }
  } else if (request && typeof request === 'object') {
    tool = typeof request.tool === 'string' ? request.tool : null;
    windowId = request.window !== undefined ? request.window : request.windowId;
  }
  if (!tool && typeof fallbackTool === 'string') tool = fallbackTool;
  if ((windowId === undefined || windowId === null || windowId === '') && typeof fallbackWindow === 'string') {
    windowId = fallbackWindow;
  }
  if (!isFocusTool(tool)) {
    return {
      error: `Unknown tool '${tool ?? ''}'; expected one of: ${FOCUS_TOOLS.join(', ')}`,
      code: 'invalid_tool',
    };
  }
  if (windowId === undefined || windowId === null || windowId === '') {
    windowId = null;
  } else if (typeof windowId !== 'string') {
    return { error: "'window' must be a string", code: 'invalid_window' };
  } else {
    const problem = validateFocusWindowId(windowId);
    if (problem) return { error: problem, code: 'invalid_window' };
  }
  return { tool, window: windowId };
}

/** Opens a focus window as a browser pop-up. */
export function openFocusPopup(tool, windowId = null) {
  const url = focusUrl(tool, windowId);
  const size = FOCUS_WINDOW_SIZES[tool] || [900, 700];
  const features = `formularly-focus,popup,width=${size[0]},height=${size[1]},resizable=yes,scrollbars=yes`;
  const host = typeof window !== 'undefined' ? window : null;
  let popup = null;
  try {
    const target = `formularly-focus-${tool}${windowId ? `-${windowId}` : ''}`;
    popup = host && typeof host.open === 'function' ? host.open(url, target, features) : null;
  } catch {
    popup = null;
  }
  if (!popup) {
    return {
      ok: false,
      code: 'popup_blocked',
      error: 'The browser blocked the focus window. Allow pop-ups for Formularly and try again.',
      url,
    };
  }
  try {
    if (typeof popup.focus === 'function') popup.focus();
  } catch {
    /* the browser may refuse focus */
  }
  return { ok: true, url, opened: 'popup' };
}

function currentHost() {
  return typeof window !== 'undefined' && window ? window.formularlyDesktop : null;
}

/**
 * Opens `request` in a focus window. Resolves to
 * `{ ok, url, opened }` or `{ ok: false, code, error }`.
 */
export async function openFocus(request, fallbackTool, fallbackWindow) {
  const normalized = normalizeFocusRequest(request, fallbackTool, fallbackWindow);
  if (normalized.error) {
    return { ok: false, code: normalized.code, error: normalized.error };
  }
  const { tool, window: windowId } = normalized;
  const url = focusUrl(tool, windowId);
  const host = currentHost();

  // A host-provided focus hook (for example a desktop wrapper's preload).
  if (host && typeof host.openFocus === 'function' && host.openFocus !== openFocus) {
    try {
      const handled = await host.openFocus(url, tool, windowId);
      return handled && typeof handled === 'object' ? handled : { ok: true, url, opened: 'app' };
    } catch (error) {
      return { ok: false, code: 'focus_failed', error: String((error && error.message) || error) };
    }
  }

  // Formularly's native window host: another native window for the tool.
  if (host && host.isNative === true && typeof host.openWindow === 'function') {
    const size = FOCUS_WINDOW_SIZES[tool] || [900, 700];
    let result;
    try {
      result = await host.openWindow({
        url,
        width: size[0],
        height: size[1],
        minWidth: FOCUS_MIN_WIDTH,
        minHeight: FOCUS_MIN_HEIGHT,
        resizable: true,
        title: focusWindowTitle(tool),
      });
    } catch (error) {
      return { ok: false, code: 'focus_failed', error: String((error && error.message) || error) };
    }
    if (result && result.ok) {
      const outcome = { ok: true, url, opened: 'app' };
      if (result.windowId !== undefined && result.windowId !== null) outcome.windowId = result.windowId;
      return outcome;
    }
    return {
      ok: false,
      code: 'focus_failed',
      error: String((result && result.error) || 'The focus window could not be opened'),
    };
  }

  // A desktop shell managing this service.
  if (typeof fetch === 'function') {
    let response = null;
    let data = null;
    try {
      const payload = windowId ? { tool, window: windowId } : { tool };
      response = await fetch('/api/desktop/focus', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      data = await response.json().catch(() => null);
    } catch {
      response = null;
      data = null;
    }
    if (response && response.ok && data && data.ok) {
      return data;
    }
    if (response && data && data.code && data.code !== 'desktop_unavailable') {
      return {
        ok: false,
        code: data.code,
        error: data.error || 'The focus window could not be opened',
      };
    }
    // A standalone service, a static host or an unreachable endpoint: use a
    // browser pop-up window instead.
  }
  return openFocusPopup(tool, windowId);
}

// Register on the page. A native window host injects a non-writable
// `window.formularlyDesktop` object; its properties can still be extended, so
// the detach control finds `openFocus` there too. A host that already has its
// own `openFocus` keeps it.
if (typeof window !== 'undefined' && window) {
  const existing = window.formularlyDesktop;
  if (existing && typeof existing === 'object') {
    if (typeof existing.openFocus !== 'function') {
      try {
        existing.openFocus = openFocus;
        if (typeof existing.focusUrl !== 'function') existing.focusUrl = focusUrl;
        if (!Array.isArray(existing.focusTools)) existing.focusTools = FOCUS_TOOLS;
      } catch {
        /* a host object that refuses new properties keeps its own calls */
      }
    }
  } else if (!existing) {
    window.formularlyDesktop = {
      openFocus,
      openFocusPopup,
      focusUrl,
      focusTools: FOCUS_TOOLS,
    };
  }
}
