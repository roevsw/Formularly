/**
 * File-name helpers for downloads.
 *
 * Downloads are named after the equation title. An empty title, or a value
 * that is raw LaTeX source rather than a name, falls back to a plain default
 * name so the saved file never carries an encoded formula as its name.
 */

/** The equation title, or `Equation` when there is none. */
export function equationTitle(raw) {
  const text = String(raw ?? '').trim();
  if (!text) return 'Equation';
  if (/[\\^_{}]/.test(text) || text.length > 120) return 'Equation';
  return text;
}

/** Replace characters that are invalid in file names and append the extension. */
export function safeFilename(name, ext) {
  const base = String(name || 'equation').trim().replace(/[\\/:*?"<>|]+/g, '-').replace(/\s+/g, ' ') || 'equation';
  return `${base}.${ext}`;
}

/** Download file name for a title and extension. */
export function downloadName(rawTitle, ext) {
  return safeFilename(equationTitle(rawTitle), ext);
}

export default { equationTitle, safeFilename, downloadName };
