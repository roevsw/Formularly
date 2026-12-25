// Access to Formularly's native window shell.
//
// The native window host injects `window.formularlyDesktop` before the page
// runs (see the formularly-window crate). These helpers keep the browser path
// unchanged: when the page runs in a normal browser `desktopBridge()` returns
// null and the caller keeps its download or file input behaviour.

/** Return the native bridge, or null in a browser. */
export function desktopBridge(env = globalThis) {
  const api = env && env.formularlyDesktop;
  return api && api.isNative === true ? api : null;
}

/** True when the page runs inside Formularly's native window. */
export function isNativeWindow(env = globalThis) {
  return desktopBridge(env) !== null;
}

/** Encode bytes as standard base64. */
export function bytesToBase64(bytes) {
  const view = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes || []);
  let binary = '';
  const chunk = 0x8000;
  for (let index = 0; index < view.length; index += chunk) {
    binary += String.fromCharCode.apply(null, view.subarray(index, index + chunk));
  }
  return btoa(binary);
}

/** Decode standard base64 to bytes. */
export function base64ToBytes(text) {
  const binary = atob(String(text || ''));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

/**
 * Save through the native save dialog. `data` may be a string (written as
 * UTF-8 text) or bytes (sent as base64). Returns `{ supported, ok, canceled,
 * path, error }`; `supported` is false in a browser.
 */
export async function saveWithNativeDialog(api, options = {}) {
  if (!api || typeof api.saveFile !== 'function') return { supported: false, ok: false, canceled: false };
  const data = options.data;
  let payloadData;
  let encoding;
  if (typeof data === 'string') {
    payloadData = data;
    encoding = 'utf8';
  } else if (data instanceof Uint8Array || data instanceof ArrayBuffer || ArrayBuffer.isView(data)) {
    payloadData = bytesToBase64(data);
    encoding = 'base64';
  } else {
    payloadData = String(data ?? '');
    encoding = 'utf8';
  }
  const payload = {
    suggestedName: String(options.suggestedName || 'equation.eqe'),
    title: String(options.title || 'Save'),
    filters: Array.isArray(options.filters) ? options.filters : [],
    data: payloadData,
    encoding,
  };
  let result;
  try {
    result = await api.saveFile(payload);
  } catch (error) {
    return { supported: true, ok: false, canceled: false, error: String((error && error.message) || error) };
  }
  if (!result || !result.ok) {
    const canceled = Boolean(result && result.canceled);
    return {
      supported: true,
      ok: false,
      canceled,
      error: canceled ? '' : String((result && result.error) || 'Could not save the file'),
    };
  }
  return { supported: true, ok: true, canceled: false, path: String(result.path || '') };
}

/**
 * Open files through the native open dialog. Returns `{ supported, ok,
 * canceled, files: [{ name, path, size, mime, bytes }], error }`.
 */
export async function openWithNativeDialog(api, options = {}) {
  if (!api || typeof api.openFile !== 'function') return { supported: false, ok: false, canceled: false, files: [] };
  const payload = {
    title: String(options.title || 'Open'),
    filters: Array.isArray(options.filters) ? options.filters : [],
    multiple: Boolean(options.multiple),
  };
  let result;
  try {
    result = await api.openFile(payload);
  } catch (error) {
    return { supported: true, ok: false, canceled: false, files: [], error: String((error && error.message) || error) };
  }
  if (!result || !result.ok) {
    const canceled = Boolean(result && result.canceled);
    return {
      supported: true,
      ok: false,
      canceled,
      files: [],
      error: canceled ? '' : String((result && result.error) || 'Could not open the file'),
    };
  }
  const files = (Array.isArray(result.files) ? result.files : []).map(entry => ({
    name: String(entry.name || 'file'),
    path: String(entry.path || ''),
    size: Number(entry.size || 0),
    mime: String(entry.mime || 'application/octet-stream'),
    bytes: base64ToBytes(entry.data),
  }));
  return { supported: true, ok: true, canceled: false, files };
}

/**
 * Open another native window for a relative or local address. Returns
 * `{ supported, ok, windowId, error }`.
 */
export async function openNativeWindow(api, pathOrOptions, options = {}) {
  if (!api || typeof api.openWindow !== 'function') return { supported: false, ok: false };
  const payload = typeof pathOrOptions === 'string'
    ? { url: pathOrOptions, ...options }
    : { ...(pathOrOptions || {}) };
  let result;
  try {
    result = await api.openWindow(payload);
  } catch (error) {
    return { supported: true, ok: false, error: String((error && error.message) || error) };
  }
  return { supported: true, ...(result && typeof result === 'object' ? result : { ok: false, error: 'No answer' }) };
}

/** Print the current window through the system print dialog. */
export async function printNative(api) {
  if (!api || typeof api.print !== 'function') return { supported: false, ok: false };
  const result = await api.print();
  return { supported: true, ...(result || { ok: false }) };
}

/** Close every Formularly window and exit. */
export async function exitNative(api) {
  if (!api || typeof api.exit !== 'function') return { supported: false, ok: false };
  const result = await api.exit();
  return { supported: true, ...(result || { ok: false }) };
}
