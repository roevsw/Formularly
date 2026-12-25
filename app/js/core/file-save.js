/**
 * Formularly — save text files through the best dialog the host offers.
 *
 * Order of preference:
 *   1. the desktop shell's native save dialog (`window.formularlyDesktop.saveFileDialog`),
 *   2. the browser's File System Access `showSaveFilePicker`,
 *   3. a regular browser download, reported to the caller so it can tell the user
 *      that the browser chose the folder.
 *
 * The result always says what happened: `{ ok, via, name, path, message }`.
 */

function baseName(name) {
  return String(name || '').split(/[\\/]/).pop();
}

function fallbackDownload(text, name, mime, doc, win) {
  try {
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = doc.createElement('a');
    a.href = url;
    a.download = name;
    doc.body.appendChild(a);
    a.click();
    a.remove();
    win.setTimeout?.(() => URL.revokeObjectURL(url), 3000);
    return true;
  } catch {
    return false;
  }
}

/**
 * Ask the user where to save `text` and write it there.
 *
 * @param {object} options
 * @param {string} options.text          File contents.
 * @param {string} [options.suggestedName] File name proposed in the dialog.
 * @param {string} [options.mime]        MIME type for the picker and the download.
 * @param {string} [options.description] Human-readable type name.
 * @param {string[]} [options.extensions] Accepted extensions such as `['.eqp']`.
 * @param {Window} [options.window]      Window that owns the picker.
 * @param {Document} [options.document]  Document used for the download fallback.
 */
export async function saveTextFile({
  text,
  suggestedName = 'equation.txt',
  mime = 'application/octet-stream',
  description = 'File',
  extensions = [],
  window: win = typeof window !== 'undefined' ? window : null,
  document: doc = typeof document !== 'undefined' ? document : null,
} = {}) {
  const name = baseName(suggestedName) || 'equation.txt';
  const content = String(text ?? '');
  const bridge = win?.formularlyDesktop;

  if (bridge && typeof bridge.saveFileDialog === 'function') {
    try {
      const answer = await bridge.saveFileDialog({
        suggestedName: name,
        defaultPath: name,
        name,
        description,
        extensions: extensions.length ? extensions : ['.txt'],
        mime,
        data: content,
        content,
      });
      if (answer === false || answer == null || answer?.cancelled || answer?.canceled) {
        return { ok: false, cancelled: true, via: 'native', message: 'Save cancelled.' };
      }
      const path = typeof answer === 'string' ? answer : (answer.path || answer.filePath || answer.name || name);
      if (answer && typeof answer === 'object' && answer.path && answer.written !== true && typeof bridge.writeFile === 'function') {
        await bridge.writeFile(answer.path, content);
      }
      const saved = baseName(path) || name;
      return { ok: true, via: 'native', name: saved, path, message: `Saved ${saved}` };
    } catch (error) {
      return { ok: false, via: 'native', message: `The save dialog could not save the file: ${error?.message || error}` };
    }
  }

  if (win && typeof win.showSaveFilePicker === 'function') {
    try {
      const acceptTypes = {};
      acceptTypes[mime] = extensions.length ? extensions : ['.txt'];
      const handle = await win.showSaveFilePicker({
        suggestedName: name,
        types: [{ description, accept: acceptTypes }],
      });
      const writable = await handle.createWritable();
      await writable.write(content);
      await writable.close();
      const saved = handle.name || name;
      return { ok: true, via: 'picker', name: saved, path: saved, message: `Saved ${saved}` };
    } catch (error) {
      if (error && (error.name === 'AbortError' || error.code === 20)) {
        return { ok: false, cancelled: true, via: 'picker', message: 'Save cancelled.' };
      }
      if (doc && fallbackDownload(content, name, mime, doc, win)) {
        return {
          ok: true, via: 'download', name, path: name,
          message: `The save dialog was not available (${error?.message || error}); ${name} was downloaded to the browser's Downloads folder instead.`,
        };
      }
      return { ok: false, via: 'picker', message: `Could not save the file: ${error?.message || error}` };
    }
  }

  if (doc && fallbackDownload(content, name, mime, doc, win)) {
    return {
      ok: true, via: 'download', name, path: name,
      message: `This browser has no save dialog, so ${name} was downloaded to its Downloads folder.`,
    };
  }
  return { ok: false, message: 'This browser cannot save files.' };
}

export default { saveTextFile };
