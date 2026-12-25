/**
 * Focus-window routing and per-window appearance state.
 *
 * A focus window is the same application addressed with `?focus=<tool>` and
 * an optional `&win=<id>`. It shows one tool only. The appearance chosen in a
 * focus window belongs to that window alone: the values inherited from the
 * main window are tracked separately from the window's own overrides, so a
 * focus window can follow the main window and still override light/dark or
 * high contrast locally without writing the global preference.
 */

export const FOCUS_CHANNEL_NAME = 'formularly-focus-appearance';

export const FOCUS_TOOLS = Object.freeze([
  { id: 'equation', label: 'Equation editor', shortLabel: 'Editor', icon: 'i-braces' },
  { id: 'calculator', label: 'Calculator', shortLabel: 'Calculator', icon: 'i-calc' },
  { id: 'chemistry', label: 'Chemistry', shortLabel: 'Chemistry', icon: 'i-flask' },
  { id: 'solve', label: 'Solve & Steps', shortLabel: 'Solve & Steps', icon: 'i-sigma' },
  { id: 'graph', label: 'Graph', shortLabel: 'Graph', icon: 'i-graph' },
  { id: 'handwriting', label: 'Handwriting', shortLabel: 'Handwriting', icon: 'i-hand' },
  { id: 'library', label: 'Library', shortLabel: 'Library', icon: 'i-library' },
  { id: 'periodic', label: 'Periodic table', shortLabel: 'Periodic table', icon: 'i-periodic' },
  { id: 'history', label: 'History', shortLabel: 'History', icon: 'i-history' },
]);

export const FOCUS_TOOL_IDS = Object.freeze(FOCUS_TOOLS.map(tool => tool.id));

const TOOL_ALIASES = Object.freeze({
  editor: 'equation',
  'equation-editor': 'equation',
  equationeditor: 'equation',
  'solve-steps': 'solve',
  'solve-and-steps': 'solve',
  'periodic-table': 'periodic',
  'periodictable': 'periodic',
});

const WINDOW_SIZES = Object.freeze({
  equation: [980, 760],
  calculator: [620, 820],
  chemistry: [920, 760],
  solve: [960, 760],
  graph: [960, 760],
  handwriting: [960, 760],
  library: [960, 760],
  periodic: [1240, 840],
  history: [760, 760],
});

/** Normalize a tool name from a query string or API call; returns null when unknown. */
export function normalizeFocusTool(value) {
  if (typeof value !== 'string') return null;
  const raw = value.trim().toLowerCase();
  if (!raw) return null;
  const id = TOOL_ALIASES[raw] || raw;
  return FOCUS_TOOL_IDS.includes(id) ? id : null;
}

/** Look up the descriptor of a focus tool. */
export function focusToolMeta(value) {
  const id = normalizeFocusTool(value);
  return id ? FOCUS_TOOLS.find(tool => tool.id === id) || null : null;
}

/** Keep a window id short and safe for attributes, window names and URLs. */
export function sanitizeWindowId(value) {
  if (value === null || value === undefined) return null;
  const text = String(value).trim();
  if (!text) return null;
  const clean = text.replace(/[^A-Za-z0-9_-]/g, '').slice(0, 48);
  return clean || null;
}

/** Create a distinct id for a newly opened focus window. */
export function makeFocusWindowId(now = Date.now(), rand = Math.random) {
  const stamp = Math.max(0, Math.floor(Number(now) || 0)).toString(36);
  const noise = Math.floor((Number(rand()) || 0) * 0x10000).toString(36).padStart(3, '0');
  return `${stamp}${noise}`;
}

/**
 * Read the focus request from a location query string.
 * Returns `{ tool, windowId }` or null when the page is not a focus window.
 */
export function parseFocusQuery(search = '') {
  let params;
  if (search instanceof URLSearchParams) params = search;
  else params = new URLSearchParams(String(search || ''));
  const tool = normalizeFocusTool(params.get('focus') || '');
  if (!tool) return null;
  const rawId = params.get('win') ?? params.get('window') ?? params.get('id');
  return { tool, windowId: sanitizeWindowId(rawId) };
}

/**
 * Build the address of a focus window from any application address.
 * Query and hash data of the main window (open tokens, collaboration rooms,
 * shared LaTeX) are intentionally not copied to the new window.
 */
export function buildFocusUrl(baseHref, tool, { windowId } = {}) {
  const id = normalizeFocusTool(tool);
  if (!id) throw new Error(`Unknown focus tool: ${String(tool)}`);
  const url = new URL(String(baseHref || 'http://localhost/'));
  url.search = '';
  url.hash = '';
  const params = new URLSearchParams();
  params.set('focus', id);
  const win = sanitizeWindowId(windowId);
  if (win) params.set('win', win);
  url.search = params.toString();
  return url.toString();
}

/** Window target name; the `formularly-focus-` prefix marks pop-ups for a desktop shell. */
export function focusWindowTargetName(tool, windowId) {
  const id = normalizeFocusTool(tool) || 'tool';
  const win = sanitizeWindowId(windowId);
  return `formularly-focus-${id}${win ? `-${win}` : ''}`;
}

/**
 * Pop-up window features. The leading `formularly-focus` marker lets a native
 * shell recognise the request in its new-window handler.
 */
export function focusWindowFeatures(tool, { windowId } = {}) {
  const id = normalizeFocusTool(tool) || 'equation';
  const [width, height] = WINDOW_SIZES[id] || WINDOW_SIZES.equation;
  void windowId;
  return `formularly-focus,popup=yes,width=${width},height=${height}`;
}

/**
 * Effective appearance of a window.
 *
 * `globalPrefs` holds the latest appearance of the main window (`theme`,
 * `contrast`); `local` holds this focus window's own choices, where null (or
 * undefined) means "follow the main window".
 */
export function effectiveAppearance(globalPrefs = {}, local = {}) {
  const globalTheme = globalPrefs.theme === 'dark' ? 'dark' : 'light';
  const theme = local.theme === 'light' || local.theme === 'dark' ? local.theme : globalTheme;
  const contrast = typeof local.contrast === 'boolean' ? local.contrast : !!globalPrefs.contrast;
  return { theme, contrast };
}

/** Read the appearance fields saved under the application preference key. */
export function readSavedAppearance(raw) {
  if (!raw) return null;
  try {
    const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
    if (!parsed || typeof parsed !== 'object') return null;
    return {
      theme: parsed.theme === 'dark' ? 'dark' : parsed.theme === 'light' ? 'light' : undefined,
      contrast: typeof parsed.contrast === 'boolean' ? parsed.contrast : undefined,
      reduceMotion: typeof parsed.reduceMotion === 'boolean' ? parsed.reduceMotion : undefined,
    };
  } catch {
    return null;
  }
}

/** Next value of a local override button: invert what is visible right now. */
export function nextLocalTheme(currentEffectiveTheme) {
  return currentEffectiveTheme === 'dark' ? 'light' : 'dark';
}

/** Next value of the local high-contrast button. */
export function nextLocalContrast(currentEffectiveContrast) {
  return !currentEffectiveContrast;
}
