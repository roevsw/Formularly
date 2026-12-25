/**
 * Formularly — saving and opening equation files.
 *
 * Save order: the desktop bridge (`window.formularlyDesktop.saveFileDialog`)
 * when present, then the File System Access `showSaveFilePicker`, then a
 * browser download when no dialog is available. Every failure is reported to
 * the caller with a message; nothing pretends that a file was saved.
 */
import { basename } from './document-model.js';

/** Which save mechanism this window offers. */
export function saveMechanism(env = globalThis) {
  const win = env?.window || env || {};
  const bridge = win.formularlyDesktop || env?.formularlyDesktop || null;
  if (bridge && (typeof bridge.saveFileDialog === 'function' || typeof bridge.saveFile === 'function')) return 'native';
  if (typeof win.showSaveFilePicker === 'function') return 'fs-access';
  return 'download';
}

function bridgeFrom(env = globalThis) {
  const win = env?.window || env || {};
  return win.formularlyDesktop || env?.formularlyDesktop || null;
}

function winFrom(env = globalThis) {
  return env?.window || env || {};
}

/**
 * Call the desktop save dialog. The bridge receives the file contents so it
 * may write the file itself; when it returns only a path and exposes
 * `writeFile`, the contents are written through that method instead.
 */
async function saveWithBridge(bridge, options) {
  const { title, suggestedName, defaultPath, filters, contents, mime } = options;
  let result;
  try {
    result = await bridge.saveFileDialog({ title, suggestedName, defaultPath, filters, contents, mime });
  } catch (error) {
    return { ok: false, canceled: false, method: 'native', error: error?.message || String(error) };
  }
  if (result === null || result === undefined || result === false) {
    return { ok: false, canceled: true, method: 'native' };
  }
  if (typeof result === 'object' && (result.canceled || result.cancelled)) {
    return { ok: false, canceled: true, method: 'native' };
  }
  if (typeof result === 'object' && result.ok === false) {
    return { ok: false, canceled: false, method: 'native', error: result.error || 'The save dialog failed.' };
  }
  const resultPath = typeof result === 'string'
    ? result
    : (result.path || result.filePath || result.file || '');
  const written = typeof result === 'object' && result.written === true;
  const name = (typeof result === 'object' && result.name) || basename(resultPath) || suggestedName;
  if (!resultPath && !written) {
    return { ok: false, canceled: false, method: 'native', error: 'The save dialog did not return a file path.' };
  }
  if (!written && typeof bridge.writeFile === 'function') {
    try {
      await bridge.writeFile(resultPath, contents);
    } catch (error) {
      return { ok: false, canceled: false, method: 'native', error: error?.message || String(error) };
    }
  }
  return { ok: true, canceled: false, method: 'native', path: resultPath || name, name };
}

/**
 * Save through the native window host's `saveFile` method, which shows the
 * native save dialog and writes the file itself.
 */
async function saveWithNativeBridge(bridge, options) {
  const { title, suggestedName, filters, contents } = options;
  let result;
  try {
    result = await bridge.saveFile({ title, suggestedName, data: contents, filters });
  } catch (error) {
    return { ok: false, canceled: false, method: 'native', error: error?.message || String(error) };
  }
  if (result === null || result === undefined || result === false) {
    return { ok: false, canceled: true, method: 'native' };
  }
  if (typeof result === 'object' && (result.canceled || result.cancelled)) {
    return { ok: false, canceled: true, method: 'native' };
  }
  if (typeof result === 'object' && result.ok === false) {
    return { ok: false, canceled: false, method: 'native', error: result.error || 'The save dialog failed.' };
  }
  const resultPath = typeof result === 'string' ? result : (result.path || '');
  const written = typeof result === 'object' && (result.written === true || result.ok === true);
  if (!resultPath && !written) {
    return { ok: false, canceled: false, method: 'native', error: 'The save dialog did not return a file path.' };
  }
  return { ok: true, canceled: false, method: 'native', path: resultPath, name: basename(resultPath) || suggestedName };
}

/** Rewrite an already chosen File System Access handle without a new dialog. */
export async function writeWithHandle(handle, contents) {
  try {
    const writable = await handle.createWritable();
    await writable.write(contents);
    await writable.close();
    return { ok: true, canceled: false, method: 'fs-access', name: handle.name || '', path: '', handle };
  } catch (error) {
    return { ok: false, canceled: false, method: 'fs-access', error: error?.message || String(error), handle };
  }
}

/** Write through the desktop bridge when it exposes `writeFile`. */
export async function writeWithBridge(bridge, path, contents) {
  if (!bridge || typeof bridge.writeFile !== 'function') return null;
  try {
    await bridge.writeFile(path, contents);
    return { ok: true, canceled: false, method: 'native', path, name: basename(path) };
  } catch (error) {
    return { ok: false, canceled: false, method: 'native', error: error?.message || String(error), path };
  }
}

async function saveWithPicker(win, options) {
  const { suggestedName, contents, mime, ext, dialogDescription } = options;
  let handle;
  try {
    handle = await win.showSaveFilePicker({
      suggestedName,
      types: [{ description: dialogDescription || 'Formularly equation', accept: { [mime || 'application/json']: [`.${ext || 'eqe'}`] } }],
    });
  } catch (error) {
    if (error?.name === 'AbortError') return { ok: false, canceled: true, method: 'fs-access' };
    return { ok: false, canceled: false, method: 'fs-access', error: error?.message || String(error) };
  }
  return writeWithHandle(handle, contents);
}

/** Start a browser download; returns the file name used. */
export function downloadText(filename, contents, mime = 'application/octet-stream', env = globalThis) {
  const win = winFrom(env);
  const doc = win.document || env?.document;
  if (!doc) throw new Error('No document is available for the download fallback.');
  const BlobCtor = win.Blob || env?.Blob || globalThis.Blob;
  const URLImpl = win.URL || env?.URL || globalThis.URL;
  const blob = new BlobCtor([contents], { type: mime });
  const url = URLImpl.createObjectURL(blob);
  const link = doc.createElement('a');
  link.href = url;
  link.download = filename;
  link.rel = 'noopener';
  link.style.display = 'none';
  (doc.body || doc.documentElement).appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => { try { URLImpl.revokeObjectURL(url); } catch { /* already released */ } }, 4000);
  return filename;
}

/**
 * Save text to a file chosen by the user.
 * Resolves to { ok, canceled, method, name, path?, handle?, error?, fallback? }.
 */
export async function saveTextFile(options = {}, env = globalThis) {
  const {
    suggestedName = 'equation.eqe',
    contents = '',
    mime = 'application/json',
    ext = 'eqe',
    title = 'Save equation',
    defaultPath = '',
    filters = [{ name: 'Formularly equation', extensions: [ext] }],
    dialogDescription = 'Formularly equation',
  } = options;
  const win = winFrom(env);
  const bridge = bridgeFrom(env);
  if (bridge && typeof bridge.saveFileDialog === 'function') {
    return saveWithBridge(bridge, { title, suggestedName, defaultPath, filters, contents, mime });
  }
  if (bridge && typeof bridge.saveFile === 'function') {
    return saveWithNativeBridge(bridge, { title, suggestedName, defaultPath, filters, contents, mime });
  }
  if (typeof win.showSaveFilePicker === 'function') {
    return saveWithPicker(win, { suggestedName, contents, mime, ext, dialogDescription });
  }
  downloadText(suggestedName, contents, mime, env);
  return { ok: true, canceled: false, method: 'download', name: suggestedName, path: '', fallback: true };
}

/**
 * Open a file through the desktop bridge when it exposes `openFileDialog`.
 * Returns null when the bridge does not offer the dialog, so the caller can
 * fall back to the file input.
 */
export async function openWithBridge(options = {}, env = globalThis) {
  const bridge = bridgeFrom(env);
  if (!bridge) return null;
  const { title = 'Open equation', filters = [{ name: 'Formularly equation', extensions: ['eqe', 'json', 'tex', 'latex', 'txt', 'xml', 'mml', 'eqp', 'svg'] }] } = options;
  if (typeof bridge.openFileDialog !== 'function') {
    if (typeof bridge.openFile !== 'function') return null;
    let result;
    try {
      result = await bridge.openFile({ title, filters, multiple: false });
    } catch (error) {
      return { ok: false, canceled: false, error: error?.message || String(error) };
    }
    if (result === null || result === undefined || result === false
      || (typeof result === 'object' && (result.canceled || result.cancelled))) {
      return { ok: false, canceled: true };
    }
    if (typeof result === 'object' && result.ok === false) {
      return { ok: false, canceled: false, error: result.error || 'The open dialog failed.' };
    }
    const entry = Array.isArray(result?.files) ? result.files[0] : null;
    if (!entry) return { ok: false, canceled: true };
    const path = typeof entry.path === 'string' ? entry.path : '';
    const name = entry.name || basename(path) || 'equation';
    if (typeof entry.text === 'string') {
      return { ok: true, canceled: false, name, path, text: entry.text, type: entry.mime || '' };
    }
    if (typeof entry.data === 'string') {
      try {
        let text;
        if (entry.encoding === 'base64' && typeof atob === 'function') {
          const binary = atob(entry.data);
          const bytes = new Uint8Array(binary.length);
          for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
          text = new TextDecoder('utf-8').decode(bytes);
        } else {
          text = entry.data;
        }
        return { ok: true, canceled: false, name, path, text, type: entry.mime || '' };
      } catch (error) {
        return { ok: false, canceled: false, error: error?.message || String(error) };
      }
    }
    return { ok: false, canceled: false, error: 'The open dialog did not return file contents.' };
  }
  let result;
  try {
    result = await bridge.openFileDialog({ title, filters });
  } catch (error) {
    return { ok: false, canceled: false, error: error?.message || String(error) };
  }
  if (result === null || result === undefined || result === false
    || (typeof result === 'object' && (result.canceled || result.cancelled))) {
    return { ok: false, canceled: true };
  }
  if (typeof result === 'object' && result.ok === false) {
    return { ok: false, canceled: false, error: result.error || 'The open dialog failed.' };
  }
  if (typeof result === 'string') {
    if (typeof bridge.readFile !== 'function') {
      return { ok: false, canceled: false, error: 'The open dialog returned a path but the desktop bridge has no readFile.' };
    }
    try {
      const text = await bridge.readFile(result);
      return { ok: true, canceled: false, name: basename(result), path: result, text: String(text ?? ''), type: '' };
    } catch (error) {
      return { ok: false, canceled: false, error: error?.message || String(error) };
    }
  }
  const path = typeof result.path === 'string' ? result.path : '';
  if (typeof result.text !== 'string') {
    if (path && typeof bridge.readFile === 'function') {
      try {
        const text = await bridge.readFile(path);
        return { ok: true, canceled: false, name: result.name || basename(path), path, text: String(text ?? ''), type: result.type || '' };
      } catch (error) {
        return { ok: false, canceled: false, error: error?.message || String(error) };
      }
    }
    return { ok: false, canceled: false, error: 'The open dialog did not return file contents.' };
  }
  return {
    ok: true,
    canceled: false,
    name: result.name || basename(path) || 'equation',
    path,
    text: result.text,
    type: result.type || '',
  };
}

export default {
  saveMechanism,
  saveTextFile,
  writeWithHandle,
  writeWithBridge,
  downloadText,
  openWithBridge,
};
