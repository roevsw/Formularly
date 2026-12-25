/**
 * Installed font lists for the Define Styles dialog.
 *
 * Browsers that offer the Local Font Access API (`queryLocalFonts`) return the
 * fonts installed on the machine; everywhere else, and while the list loads, a
 * fallback list of fonts that ship with common systems is offered.  A style's
 * current font is always added to the list so a saved choice is never lost.
 */
export const FALLBACK_FONTS = Object.freeze([
  'STIX Two Math', 'STIX Two Text', 'Latin Modern Math', 'Latin Modern Roman',
  'DejaVu Math TeX Gyre', 'DejaVu Sans', 'DejaVu Sans Mono', 'DejaVu Serif',
  'Liberation Mono', 'Liberation Sans', 'Liberation Serif',
  'Noto Sans', 'Noto Serif', 'Noto Sans Math', 'Noto Sans Mono',
  'FreeSerif', 'FreeSans', 'FreeMono',
  'Cambria Math', 'Cambria', 'Calibri', 'Times New Roman', 'Arial', 'Courier New',
  'Segoe UI', 'Georgia', 'Verdana', 'Tahoma', 'Consolas', 'Symbol', 'MT Extra',
  'System UI', 'Sans-serif', 'Serif', 'Monospace',
]);

/**
 * List installed font families.  Uses the browser's local font list when it
 * is available, and returns the fallback list when it is not (or refuses).
 * Never throws: the dialog stays usable with the fallback list.
 */
export async function enumerateInstalledFonts(win = globalThis) {
  const fallback = [...FALLBACK_FONTS];
  const query = win && typeof win.queryLocalFonts === 'function' ? win.queryLocalFonts.bind(win) : null;
  if (!query) return { fonts: fallback, source: 'fallback' };
  try {
    const records = await query();
    const families = [];
    const seen = new Set();
    for (const record of Array.isArray(records) ? records : []) {
      const family = String(record?.family || record || '').trim();
      if (!family) continue;
      const key = family.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      families.push(family);
    }
    if (!families.length) return { fonts: fallback, source: 'fallback' };
    families.sort((a, b) => a.localeCompare(b));
    const merged = [...families];
    const known = new Set(families.map(f => f.toLowerCase()));
    for (const font of fallback) if (!known.has(font.toLowerCase())) merged.push(font);
    return { fonts: merged, source: 'installed' };
  } catch {
    return { fonts: fallback, source: 'fallback' };
  }
}

/** The font list plus every font a style currently uses, so saved values stay selectable. */
export function fontListWithCurrent(fonts, styles = {}) {
  const out = [];
  const seen = new Set();
  const add = name => {
    const text = String(name || '').trim();
    if (!text) return;
    const key = text.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    out.push(text);
  };
  for (const font of Array.isArray(fonts) ? fonts : []) add(font);
  for (const value of Object.values(styles || {})) {
    const family = String(value || '').split(',')[0].trim();
    if (family) add(family);
  }
  return out;
}

export default { FALLBACK_FONTS, enumerateInstalledFonts, fontListWithCurrent };
