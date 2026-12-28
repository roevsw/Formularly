/**
 * Formularly — application shell.
 * Wires the WYSIWYG editor, palette, live LaTeX, chemistry, CAS, graph,
 * handwriting, library, history, accessibility, export and plugin features.
 */
import * as A from './core/ast.js';
import { setFontMetrics } from './core/metrics.js';
import { parseLatex, toLatex } from './core/latex.js';
import { renderMathSvg, renderMathSvg as renderSvg, svgToPng } from './core/render.js';
import { toMathML, parseMathML } from './core/mathml.js';
import { toOmml } from './core/omml.js';
import { translateEquation, TRANSLATORS, TRANSLATOR_GROUPS, translatorMeta } from './core/translators.js';
import { parseTDL, createTDLTranslator } from './core/tdl.js';
import { toUnicodeMath, toAsciiMath } from './core/asciimath.js';
import { parseChemFormula, parseChemEquation, balanceChemicalEquation, parseElectronConfig, lewisStructure, smilesSummary } from './core/chemistry.js';
import { recognizeStrokes, TEMPLATES as HW_TEMPLATES } from './core/handwriting.js';
import { plotEquations, compileExpression } from './core/graph.js';
import { DEFAULT_EQP, PRESET_NAMES, parseEqp, serializeEqp, mergeEqp } from './core/preferences.js';
import { ShortcutRegistry, detectPlatform } from './core/keyboard.js';
import { APP_SHORTCUT_GROUPS, ShortcutPreferences, installAppShortcuts, windowShortcutCombos } from './core/shortcut-map.js';
import { orderSymbols, symbolRank } from './core/symbol-palette.js';
import { WysiwygEditor } from './ui/editor.js';
import { mountClassicToolbarForEditor } from './ui/classic-toolbar-wiring.js';
import { installOpenIncoming } from './ui/open-incoming.js';
import { desktopBridge, openWithNativeDialog, saveWithNativeDialog } from './ui/desktop-bridge.js';
import { EquationObjectSession, ObjectSettingsStore } from './ui/object-session.js';
import { createObjectPanel } from './ui/object-panel.js';
import { mountChemistryCalculator } from './ui/chemistry-panel.js';
import { initSolvePanel, callTool } from './ui/solve-panel.js';
import { initPresentationMode } from './ui/presentation-mode.js';
import { installCalculatorBridge } from './ui/calculator-bridge.js';
import { initCalculatorPanel } from './ui/calculator-integration.js';
import { mountPeriodicTable } from './ui/periodic-table.js';
import { initElementPickerPanel } from './ui/element-picker-panel.js';
import { detectVoiceCapabilities, voiceAvailabilityMessage, friendlyRecognitionError, createVoiceListener, spokenMathToLatex, transcribeAudioBlob, VOICE_EXAMPLES } from './core/voice-input.js';
import { latexToNaturalLanguage, naturalLanguageToLatex } from './core/natural-language.js';
import { initHandoff, isOpenedFile } from './handoff-client.js';
import { installOleSession } from './ui/ole-session.js';
import { equationTitle, safeFilename } from './core/download-name.js';
import { createPluginHost, validateManifest, describePermissions } from './core/plugin-sandbox.js';
import { SymbolShortcutStore, installSymbolShortcuts } from './ui/insert-symbol-dialog.js';
import { createPluginAnnouncer } from './core/plugin-notice.js';
import { clampZoom } from './core/zoom.js';
import { mountShortcutSettings } from './ui/shortcut-settings.js';
import { installAppMenus } from './ui/app-menus.js';
import { installEditorContextMenu } from './ui/editor-context-menu.js';
import { createFormatMenuSuite } from './ui/menu-format.js';
import { collectLinesNodes } from './core/lines-align.js';
import { configureStyleFonts } from './core/styled.js';
import * as F from './core/format-core.js';
import { CollabSession, createHttpTransport, createBroadcastTransport, makeReplicaId } from './core/collab.js';
import {
  FOCUS_TOOLS, focusToolMeta, parseFocusQuery, buildFocusUrl,
  makeFocusWindowId, focusWindowTargetName, focusWindowFeatures, effectiveAppearance,
  FOCUS_CHANNEL_NAME, readSavedAppearance, nextLocalTheme, nextLocalContrast,
} from './core/focus.js';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const fmtTime = ts => { const d = new Date(ts); const diff = Date.now() - ts; if (diff < 60000) return 'just now'; if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`; if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`; return d.toLocaleDateString(); };

const state = {
  symbols: null, metrics: null, templates: null, equations: null, editor: null,
  activeTemplateCategory: 'fences', activeSymbolFilter: 'All', symbolLimit: 120, symbolsViewed: 0,
  latexEditing: false, historyTimer: null, libraryLimit: 24, hwStrokes: [], hwResult: null,
  lastSolveResult: null, lastGraph: null, plugins: [], pluginHost: null, prefs: { ...DEFAULT_EQP }, newEquationPrefs: { ...DEFAULT_EQP }, room: null, roomSource: null,
  serverOnline: false, draftSavedAt: 0, tdlTranslators: [], classicToolbar: null,
  canUndo: false, canRedo: false, zoom: 1, appMenus: null, menuBar: null, formatMenus: null,
  focus: { active: false, tool: null, windowId: null, overrideTheme: null, overrideContrast: null, syncInstalled: false },
};

function tdlTranslatorFor(format) {
  return typeof format === 'string' && format.startsWith('tdl-') ? state.tdlTranslators.find(t => t.id === format) || null : null;
}

// ---------------------------------------------------------------------------
// Boot & utilities
// ---------------------------------------------------------------------------
async function fetchJson(url, fallback = null) {
  try { const r = await fetch(url); if (!r.ok) throw new Error(String(r.status)); return await r.json(); }
  catch (e) { console.warn('fetch failed', url, e); return fallback; }
}

function toast(message, type = 'info', ms = 2800) {
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = message;
  $('#toast-container').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateY(6px)'; el.style.transition = 'all .2s'; setTimeout(() => el.remove(), 220); }, ms);
}

const pluginAnnouncer = createPluginAnnouncer({ toast });

function downloadBlob(filename, data, mime = 'application/octet-stream') {
  const blob = data instanceof Blob ? data : new Blob([data], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}

async function copyText(text, label = 'Copied') {
  try {
    await navigator.clipboard.writeText(text);
    toast(label, 'success', 1600);
    return true;
  } catch {
    const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch { /* */ }
    ta.remove();
    toast(ok ? label : 'Copy failed — select the text manually', ok ? 'success' : 'error', 1800);
    return ok;
  }
}

function downloadTitle() {
  return equationTitle($('#doc-title')?.value);
}

function debounce(fn, ms) {
  let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

function scheduleIdle(fn, timeout = 800) {
  if (typeof requestIdleCallback === 'function') return requestIdleCallback(() => fn(), { timeout });
  return setTimeout(fn, 0);
}

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------
async function boot() {
  initFocusWindowFromLocation();
  initThemeAndPrefs();
  const [metrics, symbols, templates, equations] = await Promise.all([
    fetchJson('./data/font-metrics.json'), fetchJson('./data/symbols.json'),
    fetchJson('./data/templates.json'), fetchJson('./data/equations.json'),
  ]);
  state.metrics = metrics; state.symbols = symbols; state.templates = templates; state.equations = equations;
  if (metrics) setFontMetrics(metrics);
  loadPluginsFromStorage();
  initEditor();
  state.pluginHost = createPluginHost({
    api: window.EquationEditor.api,
    policy: { baseUrl: location.href },
    storage: pluginStorage(),
    onApproval: requestPluginApproval,
    onRegister: record => registerPluginRecord(record),
  });
  state.calcBridge = installCalculatorBridge({ editor: state.editor, toast });
  initTemplatePalette();
  initSymbolPalette();
  initTopbar();
  initEditorToolbar();
  initClassicToolbar();
  initLiveLatex();
  initPanels();
  initWorkspaceTabs();
  initInspector();
  initModals();
  loadHistory();
  initDefaultDocument();
  initFocusChrome();
  installDetachControls();
  applyFocusMode();
  initKeyboardShortcuts();
  state.appMenus = installAppMenus({
    state, A, $, $$, esc, toast, openModal, closeModal, copyText, downloadBlob,
    openHelpModal, openShortcutsModal, openOfficeGuide, openPrefsModal,
    openImageFile: ocrImageFile,
    applyPreferences: applyPresetToEditor,
    applyDisplayStyle,
    updateInspectorPreview,
    updateStatus,
    saveUiPrefs,
    applyUiPrefs,
    setZoom: applyEditorZoom,
    getZoom: () => state.zoom || 1,
    copyEquation: () => copyEquationForPaste(),
    readClipboardEquation,
    readClipboardText,
  });
  initFormatMenus();
  state.editorContextMenu = installEditorContextMenu({
    mount: state.editor?.mount,
    commands: {
      cut: () => state.appMenus?.cut?.(),
      copy: () => state.appMenus?.copy?.(),
      paste: () => state.appMenus?.paste?.(),
      clear: () => state.appMenus?.clear?.(),
      selectAll: () => state.appMenus?.selectAll?.(),
      hasContent: () => !!state.editor?.doc?.children?.length,
      readOnly: () => !!state.editor?.readOnly,
      focus: () => state.editor?.focus?.(),
    },
  });
  await checkServer();
  initHandoff({ loadDocument: loadHandoffDocument, toast, onStatus: updateHandoffStatus });
  initOleSession();
  registerServiceWorker();
  wireDragAndDrop();
  window.addEventListener('hashchange', loadFromHash);
  loadFromHash();
  installOpenIncoming({
    load: (result) => {
      const payload = result && result.payload ? result.payload : {};
      const ast = payload.ast || (result && result.ast) || null;
      if (ast) state.editor.setDoc(ast);
      else if (payload.latex) state.editor.setLatex(payload.latex);
      const title = payload.title || (payload.meta && payload.meta.title);
      if (title) $('#doc-title').value = title;
      updateInspectorPreview(state.editor.getLatex());
    },
    onError: (error) => toast(`Could not open equation: ${error.message}`, 'error', 3600),
  });
}

function isFocusWindow() {
  return !!(state.focus && state.focus.active);
}

function initFocusWindowFromLocation() {
  const request = parseFocusQuery(location.search);
  if (!request) return;
  state.focus = { active: true, tool: request.tool, windowId: request.windowId, overrideTheme: null, overrideContrast: null, syncInstalled: false };
  const meta = focusToolMeta(request.tool);
  document.documentElement.classList.add('focus-window');
  document.documentElement.dataset.focusTool = request.tool;
  if (request.windowId) document.documentElement.dataset.focusWindow = request.windowId;
  document.body.classList.add('focus-mode');
  document.body.dataset.focusTool = request.tool;
  document.title = `${meta ? meta.label : 'Focus'} — Formularly`;
}

function currentAppearance() {
  if (!state.uiPrefs) return { theme: 'light', contrast: false };
  return effectiveAppearance(
    { theme: state.uiPrefs.theme, contrast: state.uiPrefs.contrast },
    isFocusWindow() ? { theme: state.focus.overrideTheme, contrast: state.focus.overrideContrast } : {},
  );
}

function initThemeAndPrefs() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('eqe.prefs') || '{}'); } catch { /* */ }
  const systemDark = window.matchMedia?.('(prefers-color-scheme: dark)').matches;
  const theme = saved.theme === 'dark' ? 'dark' : saved.theme === 'light' ? 'light' : (systemDark ? 'dark' : 'light');
  document.documentElement.dataset.theme = theme;
  if (saved.contrast) { document.documentElement.dataset.contrast = 'high'; }
  if (saved.reduceMotion) { document.documentElement.dataset.motion = 'reduce'; }
  if (saved.eqp) state.prefs = mergeEqp(DEFAULT_EQP, saved.eqp);
  if (saved.newEqp) state.newEquationPrefs = mergeEqp(DEFAULT_EQP, saved.newEqp);
  state.uiPrefs = {
    theme, contrast: !!saved.contrast, reduceMotion: !!saved.reduceMotion, autoHistory: saved.autoHistory !== false, livePreview: saved.livePreview !== false,
    fontFamily: saved.fontFamily || 'STIX Two Math', baseFontSize: saved.baseFontSize || 32,
    draftAutosave: saved.draftAutosave !== false,
    menuColors: Array.isArray(saved.menuColors) ? saved.menuColors.filter(c => c && F.normalizeColor(c.value)).map(c => ({ name: String(c.name || 'Colour'), value: F.normalizeColor(c.value) })) : [],
    functions: Array.isArray(saved.functions) ? F.normalizeFunctions(saved.functions) : [...F.DEFAULT_FUNCTIONS],
    copy: F.normalizeCopyPrefs(saved.copy),
    cutCopy: F.normalizeCutCopyPrefs(saved.cutCopy),
    web: F.normalizeWebPrefs(saved.web),
  };
  state.uiPrefs.sizeBaseline = Number.isFinite(saved.sizeBaseline) ? saved.sizeBaseline : state.uiPrefs.baseFontSize;
  applyUiPrefs();
}

function applyUiPrefs() {
  const appearance = currentAppearance();
  if (appearance.contrast) document.documentElement.dataset.contrast = 'high'; else delete document.documentElement.dataset.contrast;
  if (state.uiPrefs?.reduceMotion) document.documentElement.dataset.motion = 'reduce'; else delete document.documentElement.dataset.motion;
  document.documentElement.dataset.theme = appearance.theme;
  updateThemeIcon();
  updateFocusChrome();
  const edit = $('#equation-editor');
  if (edit) edit.style.setProperty('--eq-font-size', `${state.uiPrefs?.baseFontSize || 32}px`);
  if (state.editor) {
    state.editor.opts.baseFontSize = state.uiPrefs?.baseFontSize || 32;
    state.editor.opts.color = state.uiPrefs?.color || null;
    state.editor.opts.sizes = F.resolveSizes(state.prefs?.sizes);
    state.editor.opts.spacing = F.resolveSpacing(state.prefs?.spacing);
    state.editor.opts.placement = F.resolvePlacement(state.prefs?.placement);
    state.editor.opts.functions = state.uiPrefs.functions || null;
    state.editor.opts.copyText = (ast, latex) => copyOutputFor(ast, latex).text;
    configureStyleFonts(state.prefs?.styles || {});
    state.editor.render();
  }
}

/** Apply the current equation preferences (sizes, styles, spacing) to the editor. */
function applyEquationPrefs({ baseSize = false } = {}) {
  if (baseSize) {
    state.uiPrefs.baseFontSize = F.baseFontSizeForPrefs(state.prefs);
    if (state.objectSession) state.objectSession.setStyle({ fontSize: F.fullSizePt(state.prefs) });
  }
  applyUiPrefs();
  saveUiPrefs();
}

/** Layout options carrying the current equation sizes and spacing preferences. */
function equationLayoutOptions(extra = {}) {
  return {
    ...extra,
    ...(state.prefs?.sizes ? { sizes: state.prefs.sizes } : {}),
    ...(state.prefs?.spacing ? { spacing: state.prefs.spacing } : {}),
  };
}

/** Pixel size for a preview/export drawn at the current Full size preference. */
function equationPreviewFontPx(base) {
  return base * (F.fullSizePt(state.prefs) / 12);
}

function updateThemeIcon() {
  const dark = document.documentElement.dataset.theme === 'dark';
  const btn = $('#btn-theme');
  const use = btn?.querySelector('use'); if (use) use.setAttribute('href', dark ? '#i-sun' : '#i-moon');
  if (btn) {
    const label = dark ? 'Switch to light theme' : 'Switch to dark theme';
    btn.title = label;
    btn.setAttribute('aria-label', label);
  }
}

function updateFocusChrome() {
  if (!isFocusWindow()) return;
  const dark = document.documentElement.dataset.theme === 'dark';
  const themeBtn = $('#focus-theme-btn');
  if (themeBtn) {
    const use = themeBtn.querySelector('use');
    if (use) use.setAttribute('href', dark ? '#i-sun' : '#i-moon');
    themeBtn.title = `${dark ? 'Switch to light theme' : 'Switch to dark theme'} (this window only)`;
    themeBtn.dataset.override = state.focus.overrideTheme ? 'true' : 'false';
    themeBtn.classList.toggle('is-local', !!state.focus.overrideTheme);
  }
  const contrastBtn = $('#focus-contrast-btn');
  if (contrastBtn) {
    const contrast = document.documentElement.dataset.contrast === 'high';
    contrastBtn.setAttribute('aria-pressed', String(contrast));
    contrastBtn.title = `High contrast ${contrast ? 'on' : 'off'} (this window only)`;
    const hasOverride = state.focus.overrideContrast !== null && state.focus.overrideContrast !== undefined;
    contrastBtn.dataset.override = hasOverride ? 'true' : 'false';
    contrastBtn.classList.toggle('is-local', hasOverride);
  }
}

function saveUiPrefs() {
  if (isFocusWindow()) return;
  try { localStorage.setItem('eqe.prefs', JSON.stringify({ ...state.uiPrefs, eqp: state.prefs, newEqp: state.newEquationPrefs })); } catch { /* */ }
  broadcastUiPrefs();
}

function broadcastUiPrefs() {
  if (isFocusWindow() || typeof BroadcastChannel !== 'function') return;
  try {
    if (!state.appearanceChannel) state.appearanceChannel = new BroadcastChannel(FOCUS_CHANNEL_NAME);
    state.appearanceChannel.postMessage({
      type: 'eqe-prefs',
      theme: state.uiPrefs.theme,
      contrast: !!state.uiPrefs.contrast,
      reduceMotion: !!state.uiPrefs.reduceMotion,
    });
  } catch { /* */ }
}

// ---------------------------------------------------------------------------
// Focus windows: one tool in its own resizable window
// ---------------------------------------------------------------------------
function initFocusChrome() {
  const themeBtn = $('#focus-theme-btn');
  const contrastBtn = $('#focus-contrast-btn');
  themeBtn?.addEventListener('click', () => {
    if (!isFocusWindow()) return;
    state.focus.overrideTheme = nextLocalTheme(currentAppearance().theme);
    applyUiPrefs();
    refreshThemeDependents();
  });
  contrastBtn?.addEventListener('click', () => {
    if (!isFocusWindow()) return;
    state.focus.overrideContrast = nextLocalContrast(currentAppearance().contrast);
    applyUiPrefs();
    refreshThemeDependents();
  });
  updateFocusChrome();
}

function refreshThemeDependents() {
  if ($('#graph-result')?.innerHTML) runGraph();
  state.redrawHandwriting?.();
}

function applyInheritedAppearance(prefs) {
  if (!isFocusWindow() || !prefs) return;
  if (prefs.theme === 'light' || prefs.theme === 'dark') state.uiPrefs.theme = prefs.theme;
  if (typeof prefs.contrast === 'boolean') state.uiPrefs.contrast = prefs.contrast;
  if (typeof prefs.reduceMotion === 'boolean') state.uiPrefs.reduceMotion = prefs.reduceMotion;
  applyUiPrefs();
  refreshThemeDependents();
}

function initFocusPrefsSync() {
  if (!isFocusWindow() || state.focus.syncInstalled) return;
  state.focus.syncInstalled = true;
  window.addEventListener('storage', event => {
    if (event.key !== 'eqe.prefs' || !event.newValue) return;
    const prefs = readSavedAppearance(event.newValue);
    if (prefs) applyInheritedAppearance(prefs);
  });
  if (typeof BroadcastChannel === 'function') {
    try {
      const channel = new BroadcastChannel(FOCUS_CHANNEL_NAME);
      channel.addEventListener('message', event => {
        if (event.data && event.data.type === 'eqe-prefs') applyInheritedAppearance(event.data);
      });
      state.focus.channel = channel;
      window.addEventListener('pagehide', () => { try { channel.close(); } catch { /* */ } });
    } catch { /* */ }
  }
}

function applyFocusMode() {
  if (!isFocusWindow()) return;
  const tool = state.focus.tool;
  const meta = focusToolMeta(tool);
  const bar = $('#focus-bar');
  if (bar) {
    bar.hidden = false;
    const title = $('#focus-bar-title');
    if (title) title.textContent = meta ? meta.label : tool;
    const icon = $('#focus-bar-icon');
    if (icon) icon.setAttribute('href', `#${meta ? meta.icon : 'i-braces'}`);
  }
  if (tool === 'equation') {
    $$('.panel-content').forEach(p => p.classList.toggle('active', p.dataset.panelContent === 'equation'));
  } else {
    ensurePanel(tool);
    $$('.panel-content').forEach(p => p.classList.toggle('active', p.dataset.panelContent === tool));
    $$('.mode-tab').forEach(t => {
      const on = t.dataset.panel === tool;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', String(on));
    });
    if (tool === 'library') renderLibrary();
    else if (tool === 'history') renderHistory();
    else if (tool === 'graph') runGraph();
    else if (tool === 'handwriting') initHandwritingPanel();
  }
  initFocusPrefsSync();
  updateFocusChrome();
  refreshThemeDependents();
  window.formularlyFocus = { tool, windowId: state.focus.windowId, label: meta ? meta.label : tool };
}

/**
 * Open one tool in its own window. A desktop shell can provide
 * `window.formularlyDesktop.openFocus(url, tool, windowId)`; otherwise the
 * browser opens a pop-up whose target name starts with `formularly-focus-`
 * and whose features start with the `formularly-focus` marker.
 */
function detachTool(toolId, options = {}) {
  const meta = focusToolMeta(toolId);
  if (!meta) return null;
  const windowId = options.windowId || makeFocusWindowId();
  const url = buildFocusUrl(options.baseHref || location.href, meta.id, { windowId });
  const name = focusWindowTargetName(meta.id, windowId);
  const features = focusWindowFeatures(meta.id, { windowId });
  const desktop = window.formularlyDesktop;
  if (desktop && typeof desktop.openFocus === 'function') {
    const report = message => toast(message || `Could not open the ${meta.label} window`, 'error', 4200);
    try {
      const handled = desktop.openFocus(url, meta.id, windowId);
      if (handled && typeof handled.then === 'function') {
        handled.then(result => {
          if (result && result.ok === false) report(result.error || `Could not open the ${meta.label} window`);
        }).catch(err => report(err && err.message ? `Could not open the ${meta.label} window: ${err.message}` : null));
        return { url, windowId, via: 'desktop' };
      }
      if (handled === false) {
        // Let the browser path below open the window.
      } else {
        if (handled && handled.ok === false) { report(handled.error); return null; }
        return { url, windowId, via: 'desktop' };
      }
    } catch (err) {
      toast(`Could not open the ${meta.label} window: ${err.message}`, 'error', 3600);
      return null;
    }
  }
  let opened = null;
  try { opened = window.open(url, name, features); } catch { opened = null; }
  if (!opened) {
    toast(`Could not open the ${meta.label} window. Allow pop-up windows for this site and try again.`, 'error', 4200);
    return null;
  }
  try { opened.focus(); } catch { /* window managers may refuse focus */ }
  return { url, windowId, via: 'window.open', window: opened };
}

function installDetachControls() {
  for (const meta of FOCUS_TOOLS) {
    let host = null;
    if (meta.id === 'equation') host = $('.editor-toolbar');
    else {
      const panel = $(`[data-panel-content="${meta.id}"]`);
      if (panel) host = panel.querySelector('.calc-head') || panel.querySelector('.chem-calc-header') || panel.querySelector('.card-header') || panel;
    }
    if (!host || host.querySelector(`[data-detach-tool="${meta.id}"]`)) continue;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = meta.id === 'equation' ? 'tool-btn text-btn detach-btn' : 'small-btn detach-btn';
    button.dataset.detachTool = meta.id;
    button.dataset.focusOpen = meta.id;
    button.title = `Detach ${meta.label} — open in its own window`;
    button.setAttribute('aria-label', `Detach ${meta.label} — open in its own window`);
    button.innerHTML = '<svg aria-hidden="true"><use href="#i-popout"/></svg><span>Detach</span>';
    button.addEventListener('click', () => detachTool(meta.id));
    host.appendChild(button);
  }
}

function initEditor() {
  const mount = $('#equation-editor');
  state.editor = new WysiwygEditor(mount, {
    baseFontSize: state.uiPrefs.baseFontSize || 32,
    zoom: 1,
    color: state.uiPrefs.color || null,
    sizes: F.resolveSizes(state.prefs?.sizes),
    spacing: F.resolveSpacing(state.prefs?.spacing),
    placement: F.resolvePlacement(state.prefs?.placement),
    functions: state.uiPrefs.functions || null,
    copyText: (ast, latex) => copyOutputFor(ast, latex).text,
    onChange: onEditorChange,
    onHistory: ({ canUndo, canRedo }) => { state.canUndo = canUndo; state.canRedo = canRedo; $('#btn-undo').disabled = !canUndo; $('#btn-redo').disabled = !canRedo; state.appMenus?.refresh?.(); },
    onCursor: () => { updateStatus(); if (state.collab?.connected) state.collab.updatePresenceCursor(state.editor.cursor); },
    onSave: () => state.appMenus?.saveDocument?.(),
    onCopy: info => queueNativeClipboardCopy(info),
    onTypingChange: () => updateStatus(),
    remappableShortcuts: true,
  });
  $('#btn-undo').addEventListener('click', () => state.editor.undo());
  $('#btn-redo').addEventListener('click', () => state.editor.redo());
  $('#btn-clear').addEventListener('click', () => { if (state.editor.readOnly) return; if (state.editor.doc.children.length) { state.editor.pushHistory(); state.editor.doc = A.createMath([]); state.editor.cursor = { steps: [], offset: 0 }; state.editor.render(); } });
  $('#color-pick').addEventListener('input', e => { state.uiPrefs.color = e.target.value; state.editor.opts.color = e.target.value; state.editor.render(); });
  initObjectPanel();
}

function initObjectPanel() {
  const mount = $('#object-panel-mount');
  if (!mount) return;
  state.objectSettings = new ObjectSettingsStore();
  state.objectSession = new EquationObjectSession(state.editor, { settings: state.objectSettings });
  state.objectPanel = createObjectPanel({
    mount,
    session: state.objectSession,
    settings: state.objectSettings,
    confirm: message => window.confirm(message),
    onConvert: result => copyText(result.omml, 'OMML copied for a Word equation'),
  });
}

function initDefaultDocument() {
  let draft = null;
  try { draft = JSON.parse(localStorage.getItem('eqe.draft') || 'null'); } catch { /* */ }
  if (draft && draft.ast) {
    $('#doc-title').value = draft.title || 'Untitled equation';
    state.editor.setDoc(draft.ast, { cursor: { steps: [], offset: (draft.ast.children || []).length } });
    toast('Restored your last draft', 'info', 1800);
  } else {
    const defaultLatex = 'x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}';
    $('#doc-title').value = 'Quadratic formula';
    state.editor.setLatex(defaultLatex);
  }
  state.editor.focus();
  updateInspectorPreview(state.editor.getLatex());
}

function onEditorChange(doc, latex, info) {
  const warnings = info?.warnings || [];
  if (!state.latexEditing) {
    const ta = $('#latex-input');
    if (ta.value !== latex) ta.value = latex;
    renderWarnings(warnings);
  }
  updateStatus(info);
  updateInspectorPreview(latex);
  updateSrStatus(latex);
  saveDraftDebounced();
  scheduleAutoHistory();
  if (state.collab) scheduleCollabSync();
  state.appMenus?.documentChanged?.();
}

function updateStatus(info) {
  const ed = state.editor; if (!ed) return;
  const l = info?.layout || ed.layout;
  const stats = ed.getStats();
  $('#status-nodes').textContent = `${stats.nodes} node${stats.nodes === 1 ? '' : 's'}`;
  $('#status-render').textContent = `${(stats.renderMs || 0).toFixed(1)} ms`;
  $('#status-size').textContent = `${Math.round(ed.fontSize)}px${ed.typingSize ? ` · ${F.sizeLabel(ed.typingSize, state.prefs)}` : ''}`;
  $('#status-mode').textContent = ed.doc.style === 'inline' ? 'Inline' : 'Display';
  $('#sb-mode').textContent = ed.doc.style === 'inline' ? 'WYSIWYG · inline' : 'WYSIWYG · display';
  const cur = ed.cursor;
  // Determine role at cursor for status
  let role = 'Equation';
  const container = A.resolveContainer(ed.doc, cur.steps);
  if (container) {
    const node = container[Math.max(0, cur.offset - 1)];
    if (node?.type === 'char') role = (node.role || 'symbol').replace(/^./, c => c.toUpperCase());
    else if (node?.type === 'text') role = 'Text';
    else if (node?.type === 'template') role = node.template.replace(/^./, c => c.toUpperCase());
    else if (node?.type === 'chem-structure') role = 'Structure';
    else if (node?.type === 'orbital') role = 'Orbital';
  }
  const typing = ed.typingStyle && ed.typingStyle !== 'math' ? ed.typingStyle : null;
  const typingLabel = typing ? (F.STYLE_BY_ID[typing]?.label || F.OTHER_STYLES.find(s => s.role === typing)?.label || typing) : null;
  $('#status-style').textContent = typingLabel ? `${typingLabel} (next)` : role;
}

function updateSrStatus(latex) {
  const el = $('#sr-status');
  if (el) el.textContent = latex ? `Equation updated: ${toUnicodeMath(state.editor.doc)}` : 'Equation cleared';
}

function renderWarnings(warnings) {
  const el = $('#latex-warnings');
  el.innerHTML = warnings?.length ? warnings.map(w => `<div>⚠ ${esc(w)}</div>`).join('') : '';
}

const saveDraftDebounced = debounce(() => {
  if (state.uiPrefs?.draftAutosave === false) return;
  try {
    localStorage.setItem('eqe.draft', JSON.stringify({ title: $('#doc-title').value, ast: state.editor.doc, time: Date.now() }));
    state.draftSavedAt = Date.now();
    if (state.appMenus) state.appMenus.updateDocumentStatus();
    else $('#save-state').textContent = 'Saved locally · ' + new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch { /* */ }
}, 500);

// ---------------------------------------------------------------------------
// Template palette
// ---------------------------------------------------------------------------
let templateTabsBound = false;
function initTemplatePalette() {
  const tabsEl = $('#template-tabs'), gridEl = $('#template-grid');
  const cats = [...(state.templates?.categories || [])];
  cats.push({ id: 'custom', name: 'My templates', icon: '★', templates: [] });
  state.templateCategories = cats;
  const custom = getCustomTemplates();
  cats[cats.length - 1].templates = custom.map(t => ({ ...t, custom: true }));
  $('#template-count').textContent = String(cats.reduce((a, c) => a + c.templates.length, 0));
  tabsEl.innerHTML = cats.map(c => `<button class="cat-tab ${c.id === state.activeTemplateCategory ? 'active' : ''}" data-cat="${esc(c.id)}" role="tab" aria-selected="${c.id === state.activeTemplateCategory}" title="${esc(c.name)}"><span class="cat-ico">${esc(c.icon || '＋')}</span>${esc(shortCatName(c.name))}</button>`).join('');
  if (!templateTabsBound) {
    templateTabsBound = true;
    tabsEl.addEventListener('click', e => {
      const b = e.target.closest('[data-cat]'); if (!b) return;
      state.activeTemplateCategory = b.dataset.cat;
      $$('.cat-tab', tabsEl).forEach(x => { const on = x.dataset.cat === state.activeTemplateCategory; x.classList.toggle('active', on); x.setAttribute('aria-selected', String(on)); });
      renderTemplateGrid();
    });
  }
  renderTemplateGrid();
}

function shortCatName(name) {
  return name.replace('Sums & Integrals', 'Sums/∫').replace('Over / Under', 'Over/Under').replace('Accents', 'Accents').replace('Fractions', 'Fractions');
}

function renderTemplateGrid() {
  const cat = state.templateCategories?.find(c => c.id === state.activeTemplateCategory) || state.templateCategories?.[0];
  const grid = $('#template-grid');
  if (!cat) { grid.innerHTML = ''; return; }
  if (cat.id === 'custom' && !cat.templates.length) {
    grid.innerHTML = `<div class="symbol-empty" style="grid-column:1/-1">No custom templates yet.<br>Build an equation and click <b>Template</b> in the toolbar to save it here.</div>`;
    return;
  }
  grid.innerHTML = cat.templates.map(spec => {
    let preview = '';
    try {
      let ast;
      if (spec.custom) ast = A.createMath(A.clone(spec.ast || []));
      else if (spec.plugin && spec.latex) ast = parseLatex(spec.latex).doc;
      else if (spec.plugin && spec.ast) ast = A.createMath(A.clone(spec.ast));
      else ast = A.createTemplateFromSpec(spec, {}, true);
      preview = renderMathSvg(ast, { fontSize: 16, editing: false, padding: 0.12, color: 'currentColor' }).svg;
    } catch (e) { preview = `<span style="font-size:10px;color:var(--muted)">${esc(spec.name)}</span>`; }
    return `<button class="template-btn" data-template-id="${esc(spec.id)}" title="${esc(spec.name)}${spec.latex ? ' — ' + esc(spec.latex) : ''}"><span class="template-preview">${preview}</span><span class="template-name">${esc(spec.name)}</span></button>`;
  }).join('');
  grid.onclick = e => {
    const btn = e.target.closest('[data-template-id]'); if (!btn) return;
    const spec = cat.templates.find(t => t.id === btn.dataset.templateId);
    if (!spec) return;
    if (spec.custom) {
      state.editor.insertNodes(A.clone(spec.ast || []));
    } else if (spec.plugin && spec.latex) {
      state.editor.insertNodes(parseLatex(spec.latex).doc.children);
    } else if (spec.plugin && spec.ast) {
      state.editor.insertNodes(A.clone(spec.ast));
    } else {
      state.editor.insertTemplate(spec);
    }
    state.editor.focus();
    toast(`Inserted ${spec.name}`, 'success', 1400);
  };
}

function getCustomTemplates() {
  try { return JSON.parse(localStorage.getItem('eqe.customTemplates') || '[]'); } catch { return []; }
}

function saveCurrentAsTemplate() {
  const doc = state.editor.doc;
  if (!doc.children.length) { toast('Build an equation first', 'error'); return; }
  const custom = getCustomTemplates();
  const title = $('#doc-title').value || 'Custom template';
  const item = { id: 'custom-' + Date.now().toString(36), name: title.length > 22 ? title.slice(0, 21) + '…' : title, ast: A.clone(doc.children), latex: state.editor.getLatex(), createdAt: Date.now() };
  custom.unshift(item);
  try { localStorage.setItem('eqe.customTemplates', JSON.stringify(custom.slice(0, 40))); } catch { /* */ }
  state.activeTemplateCategory = 'custom';
  initTemplatePalette();
  toast('Saved as a custom template', 'success');
}

// ---------------------------------------------------------------------------
// Symbol palette
// ---------------------------------------------------------------------------
const SYMBOL_FILTERS = [
  ['All', s => true],
  ['Greek', s => s.block === 'Greek and Coptic' || s.tags?.includes('greek')],
  ['Operators', s => /operator/i.test(s.block) || /operator|binary|plus|minus|times|divide|product|sum|integral/i.test(s.name)],
  ['Relations', s => /equal|less|greater|similar|proportional|congruent|subset|superset|element of|parallel|perpendicular|approx/i.test(s.name) || s.tags?.includes('set-theory')],
  ['Arrows', s => s.tags?.includes('arrows') || /arrow|harpoon|mapsto/i.test(s.name)],
  ['Sets & Logic', s => s.tags?.includes('set-theory') || s.tags?.includes('logic') || /union|intersection|set|logical|turnstile|therefore|because|forall|exist/i.test(s.name)],
  ['Calculus', s => s.tags?.includes('calculus') || /integral|sum|product|partial|nabla|infinity|differential/i.test(s.name)],
  ['Geometry', s => s.tags?.includes('geometry') || /angle|triangle|square|circle|parallel|perpendicular|arc/i.test(s.name)],
  ['Chemistry', s => s.tags?.includes('chemistry') || /chemical|equilibrium|reaction|benzene|arrow/i.test(s.name)],
  ['Letterlike', s => s.block === 'Letterlike Symbols' || s.tags?.includes('alphanumeric') || s.block === 'Number Forms'],
  ['Music', s => s.tags?.includes('music') || /music|note|flat|sharp|clef/i.test(s.name)],
  ['Spaces', s => s.tags?.includes('space') || /space|quad|em space|thin/i.test(s.name)],
];

function initSymbolPalette() {
  const symbols = state.symbols?.symbols || [];
  $('#symbol-count').textContent = symbols.length.toLocaleString();
  const filtersEl = $('#symbol-filters');
  filtersEl.innerHTML = SYMBOL_FILTERS.map(([name]) => `<button class="sym-chip ${name === state.activeSymbolFilter ? 'active' : ''}" data-filter="${esc(name)}">${esc(name)}</button>`).join('');
  filtersEl.addEventListener('click', e => {
    const b = e.target.closest('[data-filter]'); if (!b) return;
    state.activeSymbolFilter = b.dataset.filter; state.symbolLimit = 120;
    $$('.sym-chip', filtersEl).forEach(x => x.classList.toggle('active', x.dataset.filter === state.activeSymbolFilter));
    renderSymbolGrid();
  });
  const search = $('#symbol-search');
  search.addEventListener('input', debounce(() => { state.symbolLimit = 120; renderSymbolGrid(); }, 100));
  $('#symbol-more-btn').addEventListener('click', () => { state.symbolLimit += 140; renderSymbolGrid(); });
  renderSymbolGrid();
}

function filterSymbols() {
  const symbols = state.symbols?.symbols || [];
  const filter = SYMBOL_FILTERS.find(f => f[0] === state.activeSymbolFilter)?.[1] || (() => true);
  const q = ($('#symbol-search')?.value || '').trim().toLowerCase();
  let list = symbols.filter(filter);
  if (q) {
    const terms = q.split(/\s+/).filter(Boolean);
    list = symbols.filter(s => {
      const hay = `${s.name} ${s.char} ${s.codePoint} ${s.block} ${(s.latex || []).join(' ')} ${(s.tags || []).join(' ')} ${s.description || ''}`.toLowerCase();
      return terms.every(t => hay.includes(t));
    });
    // Rank exact char/name/command matches first
    const rank = s => {
      const c = s.char.toLowerCase(), n = s.name.toLowerCase();
      if (c === q) return 0;
      if ((s.latex || []).some(l => l.toLowerCase() === q || l.toLowerCase() === '\\' + q)) return 1;
      if (n === q) return 2;
      if (n.startsWith(q)) return 3;
      if ((s.latex || []).some(l => l.toLowerCase().includes(q))) return 4;
      return 5;
    };
    list = list.map((s, i) => ({ s, r: rank(s), i }))
      .sort((a, b) => a.r - b.r || symbolRank(a.s) - symbolRank(b.s) || a.i - b.i)
      .map(x => x.s);
  } else {
    list = orderSymbols(list);
  }
  return list;
}

function renderSymbolGrid() {
  const grid = $('#symbol-grid');
  const list = filterSymbols();
  const shown = list.slice(0, state.symbolLimit);
  if (!shown.length) { grid.innerHTML = `<div class="symbol-empty">No symbols match “${esc($('#symbol-search').value)}”. Try “arrow”, “integral”, “alpha” or “U+2200”.</div>`; $('#symbol-more-btn').hidden = true; return; }
  grid.innerHTML = shown.map(s => {
    const isSpace = s.tags?.includes('space') || s.category?.startsWith('Z');
    const display = isSpace ? ({ '\u2009': '␣', '\u2005': '␣', '\u2004': '␣', '\u2003': '␣', '\u2002': '␣', '\u205f': '␣', '\u200b': '∅' }[s.char] || '␣') : s.char;
    const cmd = (s.latex || [])[0] || '';
    return `<button class="symbol-btn" data-char="${esc(s.char)}" data-space="${isSpace ? '1' : '0'}" title="${esc(s.name)} · ${s.codePoint}${cmd ? ' · ' + esc(cmd) : ''}" aria-label="${esc(s.name)}">${esc(display)}</button>`;
  }).join('');
  const remaining = Math.max(0, list.length - shown.length);
  const moreBtn = $('#symbol-more-btn');
  moreBtn.hidden = remaining === 0;
  moreBtn.style.display = remaining === 0 ? 'none' : '';
  moreBtn.textContent = remaining ? `Show more symbols (${remaining} remaining)` : '';
  grid.onclick = e => {
    const b = e.target.closest('[data-char]'); if (!b) return;
    const ch = b.dataset.char;
    if (b.dataset.space === '1') {
      const em = { '\u2009': 3 / 18, '\u2005': 4 / 18, '\u2004': 5 / 18, '\u2003': 1, '\u2002': 0.5, '\u205f': 4 / 18, '\u200b': -3 / 18 }[ch] ?? 0.1667;
      state.editor.insertNodes([A.space(em < 0 ? 'negthin' : 'custom', Math.abs(em))]);
    } else state.editor.insertSymbol(ch);
    state.editor.focus();
  };
}

// ---------------------------------------------------------------------------
// Top bar
// ---------------------------------------------------------------------------
function initTopbar() {
  $('#btn-new').addEventListener('click', () => state.appMenus?.newDocument?.());
  $('#btn-open').addEventListener('click', () => { if (state.appMenus) state.appMenus.openDocument(); else $('#file-input').click(); });
  $('#btn-save').addEventListener('click', () => state.appMenus?.saveDocument?.());
  $('#btn-export').addEventListener('click', openExportModal);
  $('#btn-share').addEventListener('click', openShareModal);
  $('#btn-plugins').addEventListener('click', openPluginsModal);
  $('#btn-settings').addEventListener('click', openPrefsModal);
  $('#btn-theme').addEventListener('click', () => {
    state.uiPrefs.theme = state.uiPrefs.theme === 'dark' ? 'light' : 'dark';
    applyUiPrefs(); saveUiPrefs();
    if ($('#graph-result')?.innerHTML) runGraph();
  });
  $('#btn-help').addEventListener('click', openHelpModal);
  $('#file-input').addEventListener('change', handleFileOpen);
  $('#style-display').addEventListener('click', () => setDisplayStyle(false));
  $('#style-inline').addEventListener('click', () => setDisplayStyle(true));
  $('#zoom-in').addEventListener('click', () => applyEditorZoom((state.zoom || 1) + 0.1));
  $('#zoom-out').addEventListener('click', () => applyEditorZoom((state.zoom || 1) - 0.1));
  $('#zoom-range').addEventListener('input', e => applyEditorZoom(+e.target.value / 100));
  $('#doc-title').addEventListener('input', () => { saveDraftDebounced(); state.appMenus?.titleChanged?.(); });
}


// ---------------------------------------------------------------------------
// Format, Style, Size and Preferences menus (registered on the menu bar)
// ---------------------------------------------------------------------------
function initFormatMenus() {
  if (!window.FormularlyMenu || !window.Formularly?.host) return;
  const host = {
    ...window.Formularly.host,
    applyEquationPrefs,
    applyPresetToEditor,
    refreshStatus: () => updateStatus(),
    translate: (id, ast, latex) => {
      try { return translateEquation(id, ast, equationLayoutOptions({ fontSize: equationPreviewFontPx(28) })); }
      catch { return latex || ''; }
    },
  };
  state.formatMenus = createFormatMenuSuite(host);
  state.menuBar = window.FormularlyMenu;
  if (typeof window.Formularly.mountFormatMenus === 'function') window.Formularly.mountFormatMenus(state.formatMenus);
  else window.FormularlyMenu.registerSuite(state.formatMenus);
  window.EquationEditor = window.EquationEditor || {};
  window.EquationEditor.api = window.EquationEditor.api || {};
  const formatApi = {
    suite: state.formatMenus,
    run: id => state.formatMenus.run(id),
    isEnabled: id => state.formatMenus.isEnabled(id),
    isChecked: id => state.formatMenus.isChecked(id),
    list: () => state.formatMenus.menus.map(menu => ({ id: menu.id, label: menu.label, items: typeof menu.items === 'function' ? menu.items() : menu.items })),
  };
  window.EquationEditor.api.format = formatApi;
  if (window.EquationEditor.api.menus) window.EquationEditor.api.menus.format = formatApi;
  window.EquationEditor.api.lines = {
    align(mode, opts = {}) {
      const ed = state.editor;
      if (!ed || !collectLinesNodes(ed.doc).length) return false;
      const command = mode === 'at'
        ? ((opts.alignAt || '=') === '.' ? 'align-at-dot' : 'align-at-equals')
        : ({ l: 'align-left', c: 'align-center', r: 'align-right' }[mode]);
      if (!command) return false;
      return ed.applyAlignment(command, {});
    },
    valign(where, opts = {}) {
      const ed = state.editor;
      if (!ed || !collectLinesNodes(ed.doc).length) return false;
      const command = { top: 'align-at-top', center: 'align-at-center', bottom: 'align-at-bottom' }[where];
      if (!command) return false;
      return ed.applyAlignment(command, {});
    },
    available() { return !!(state.editor && collectLinesNodes(state.editor.doc).length); },
  };
  window.Formularly = Object.assign(window.Formularly || {}, { formatMenus: state.formatMenus, formatMenu: formatApi });
}

function applyEditorZoom(value) {
  const zoom = clampZoom(Number(value) || 1);
  state.zoom = zoom;
  state.editor.setZoom(zoom);
  const range = $('#zoom-range'); if (range) range.value = String(Math.round(zoom * 100));
  const label = $('#zoom-label'); if (label) label.textContent = Math.round(zoom * 100) + '%';
  state.appMenus?.zoomChanged?.(zoom);
  return zoom;
}

function setDisplayStyle(inline) { applyDisplayStyle(inline, { history: true }); }

function applyDisplayStyle(inline, { history = true } = {}) {
  if (history) state.editor.setDisplayStyle(inline);
  else if ((state.editor.doc.style === 'inline') !== inline) {
    state.editor.doc.style = inline ? 'inline' : 'display';
    state.editor.render();
  }
  $('#style-display').classList.toggle('active', !inline);
  $('#style-inline').classList.toggle('active', inline);
  $('#style-display').setAttribute('aria-pressed', String(!inline));
  $('#style-inline').setAttribute('aria-pressed', String(inline));
}

function newEquation() {
  return state.appMenus?.newDocument?.();
}

function saveEquationFile(options) {
  return state.appMenus?.saveDocument?.(options);
}

async function openEquationFile() {
  const api = desktopBridge();
  if (!api) { $('#file-input').click(); return; }
  const result = await openWithNativeDialog(api, {
    title: 'Open equation',
    filters: [
      { name: 'Formularly files', extensions: ['eqe', 'json', 'tex', 'latex', 'txt', 'mml', 'xml', 'eqp', 'svg', 'png', 'jpg', 'jpeg'] },
    ],
  });
  if (!result.supported) { $('#file-input').click(); return; }
  if (result.canceled) return;
  if (!result.ok) { toast(`Could not open the file: ${result.error}`, 'error', 3600); return; }
  for (const entry of result.files) {
    const file = new File([entry.bytes], entry.name, { type: entry.mime });
    await handleFileOpen({ target: { files: [file], value: '' } });
  }
}

async function handleFileOpen(e) {
  const file = e.target?.files?.[0];
  if (!file) return;
  e.target.value = '';
  if (!state.appMenus) { toast('The editor is still starting', 'info', 1600); return; }
  return state.appMenus.openFileObject(file);
}

function updateHandoffStatus(status = {}) {
  const el = $('#sb-handoff');
  if (!el) return;
  const state = String(status.state || 'idle');
  el.dataset.state = state;
  let label = 'Handoff: idle';
  if (state === 'connecting') label = 'Handoff: connecting…';
  else if (state === 'connected') label = 'Handoff: ready';
  else if (state === 'retrying') label = `Handoff: reconnecting${status.maxRetries ? ` (${status.attempt}/${status.maxRetries})` : ''}…`;
  else if (state === 'unavailable') label = 'Handoff: unavailable';
  else if (state === 'offline') label = 'Handoff: offline';
  else if (state === 'stopped') label = 'Handoff: off';
  el.textContent = label;
  el.title = state === 'offline'
    ? 'The local handoff channel stopped retrying. Focus this window to try again.'
    : state === 'unavailable'
      ? 'This server does not offer the local handoff channel.'
      : 'Equation handoff channel for requests from Word, PowerPoint and links.';
}

async function loadHandoffDocument(doc) {
  if (!doc || typeof doc.text !== 'string') throw new Error('Empty document');
  if (!isFocusWindow() && state.appMenus && isOpenedFile(doc, window.formularlyDesktop)) {
    const opened = await state.appMenus.openFileObject({ name: doc.name, path: doc.path, text: async () => doc.text });
    if (!opened?.ok) throw new Error(opened?.error || 'Not an equation file');
    return;
  }
  const fallbackTitle = doc.title || doc.name || 'Equation';
  if (doc.format === 'eqe') {
    const data = JSON.parse(doc.text);
    if (data.ast) {
      $('#doc-title').value = data.title || fallbackTitle;
      $('#alt-text').value = data.description || '';
      state.editor.setDoc(data.ast);
    } else if (data.type === 'math') {
      $('#doc-title').value = fallbackTitle;
      state.editor.setDoc(data);
    } else {
      throw new Error('Not an equation file');
    }
  } else if (doc.format === 'mathml') {
    $('#doc-title').value = fallbackTitle;
    state.editor.setDoc(parseMathML(doc.text));
  } else {
    $('#doc-title').value = fallbackTitle;
    const warnings = state.editor.setLatex(doc.text);
    if (warnings && warnings.length) toast(`Imported with ${warnings.length} warning(s)`, 'info');
  }
  state.editor.focus?.();
}

// Editing session for an equation opened from an embedded object in a
// document: the equation loads into the editor and Update / Cancel send the
// result back to the local service, which hands it to the OLE server.
function renderOlePreview(object) {
  const style = object && object.style && typeof object.style === 'object' ? object.style : {};
  const fontSize = Number(style.fontSize || style.size_pt || 24) || 24;
  const color = typeof style.color === 'string' && style.color ? style.color : '#111827';
  const body = { ast: object && object.ast ? object.ast : null, latex: object ? object.latex : null, font_size: fontSize, dpi: 600, color, title: (object && object.metadata && object.metadata.title) || 'Equation', preferences: state.prefs, ...equationLayoutOptions() };
  return fetch('/api/export/png', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'image/png' },
    body: JSON.stringify(body),
  }).then(async response => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return new Uint8Array(await response.arrayBuffer());
  });
}

function copyEquationSource() {
  const title = downloadTitle();
  const data = {
    format: 'equation-editor', version: 1, title,
    latex: state.editor.getLatex(), ast: state.editor.doc,
    description: $('#alt-text').value || '', preferences: state.prefs, savedAt: new Date().toISOString(),
  };
  return copyText(JSON.stringify(data), 'Equation copied — paste it into Formularly to restore it');
}

/** Send an equation (or selection) to the native clipboard bridge; on systems without the OLE bridge this quietly does nothing. */
function queueNativeClipboardCopy(info = {}) {
  // The native bridge adds Formularly's equation object; a translation or application copy must not carry it.
  if (F.normalizeCutCopyPrefs(state.uiPrefs?.cutCopy).mode !== 'object') return;
  const payload = info.payload || {};
  const ast = payload.ast || info.ast || state.editor?.doc || null;
  const latex = payload.latex || info.latex || state.editor?.getLatex?.() || '';
  if (!ast || !latex) return;
  const title = downloadTitle();
  const body = JSON.stringify({ title, latex, ast, selection: !!info.selection, preferences: state.prefs, ...(state.prefs?.sizes ? { sizes: state.prefs.sizes } : {}), ...(state.prefs?.spacing ? { spacing: state.prefs.spacing } : {}) });
  // Let the browser finish writing its own clipboard data first; the native
  // clipboard item then adds the embedded OLE object and vector picture.
  setTimeout(() => {
    fetch('/api/clipboard/copy', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true,
    }).then(async response => {
      const result = await response.json().catch(() => null);
      if (response.ok && result?.ok) return;
      // Systems without the OLE bridge copy picture and text on purpose; any
      // other answer means the Word/PowerPoint object did not reach the clipboard.
      if (result?.code === 'bare_picture_only') return;
      toast(`Copied as text only — the equation object for Word could not be placed on the clipboard: ${result?.error || `HTTP ${response.status}`}`, 'error', 6000);
    }).catch(error => {
      toast(`Copied as text only — the Formularly service did not answer (${error?.message || error})`, 'error', 6000);
    });
  }, 60);
}

/**
 * The Formularly equation a Formularly copy left on the clipboard, as editor
 * nodes, or null. The copy carries no plain text (so Word pastes the object),
 * so the page asks its own service, which reads Formularly's clipboard format.
 */
async function readClipboardEquation() {
  let result = null;
  try {
    const response = await fetch('/api/clipboard/equation', { headers: { Accept: 'application/json' } });
    if (!response.ok) return null;
    result = await response.json();
  } catch { return null; }
  const payload = result?.ok ? result.payload : null;
  if (!payload || typeof payload !== 'object') return null;
  if (payload.ast && typeof payload.ast === 'object') {
    const doc = A.normalizeMath(payload.ast);
    if (doc.children?.length) return doc.children;
  }
  if (typeof payload.latex === 'string' && payload.latex.trim()) {
    const parsed = parseLatex(payload.latex);
    if (parsed?.doc?.children?.length) return parsed.doc.children;
  }
  return null;
}

/** The plain text on the clipboard as Formularly's own service reads it, or ''. */
async function readClipboardText() {
  try {
    const response = await fetch('/api/clipboard/text', { headers: { Accept: 'application/json' } });
    if (!response.ok) return '';
    const result = await response.json();
    return result?.ok && typeof result.text === 'string' ? result.text : '';
  } catch { return ''; }
}

/** What Cut, Copy or a drag out of the editor puts on the clipboard, following the Cut and Copy preferences. */
function copyOutputFor(ast, latex) {
  const translate = (id, doc, tex) => {
    try { return translateEquation(id, doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(28) })); }
    catch { return tex || ''; }
  };
  return F.buildCopyOutput(ast, latex, state.uiPrefs.copy, state.uiPrefs.cutCopy, { translate });
}

/** Put a translation (or application-formatted translation) on the clipboard as text and, for markup, HTML. */
async function copyTranslationOutput(output, label) {
  const plain = output.text;
  try {
    if (output.html && window.navigator?.clipboard?.write && typeof window.ClipboardItem !== 'undefined') {
      await window.navigator.clipboard.write([new window.ClipboardItem({
        'text/html': new window.Blob([output.html], { type: 'text/html' }),
        'text/plain': new window.Blob([plain], { type: 'text/plain' }),
      })]);
      toast(label, 'success', 1800);
      return true;
    }
  } catch { /* fall back to the plain text writer below */ }
  return copyText(plain, label);
}

/** Explicit "Copy equation" action: native OLE object where available, picture + text/LaTeX otherwise. */
async function copyEquationForPaste(override = null) {
  const selection = !override && state.editor?.hasSelection?.() ? state.editor.getSelectionPayload() : null;
  const ast = override?.ast || selection?.ast || state.editor.doc;
  const latex = override?.latex || selection?.latex || state.editor.getLatex();
  const title = override?.title || downloadTitle();
  if (!ast || !latex) { toast('There is no equation to copy', 'info', 1800); return false; }
  const copyPrefs = F.normalizeCopyPrefs(state.uiPrefs.copy);
  const webPrefs = F.normalizeWebPrefs(state.uiPrefs.web);
  const output = copyOutputFor(ast, latex);
  if (output.mode !== 'object') {
    const label = output.mode === 'application'
      ? `Copied for ${output.translator?.name || 'the chosen application'}`
      : `Copied as ${output.translator?.name || 'a translation'}`;
    return copyTranslationOutput(output, label);
  }
  const text = output.text;
  // Why the editable object could not be copied, shown with the picture copy
  // below; empty on systems that copy a picture by design.
  let objectProblem = '';
  if (copyPrefs.includeObject) {
    try {
      const response = await fetch('/api/clipboard/copy', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title, latex, ast, selection: !!selection, preferences: state.prefs, ...(state.prefs?.sizes ? { sizes: state.prefs.sizes } : {}), ...(state.prefs?.spacing ? { spacing: state.prefs.spacing } : {}) }),
      });
      const result = await response.json().catch(() => null);
      if (response.ok && result?.ok) {
        toast('Equation copied — paste it into Word or PowerPoint', 'success', 2600);
        return true;
      }
      if (result?.code !== 'bare_picture_only') objectProblem = result?.error || `HTTP ${response.status}`;
    } catch (error) {
      objectProblem = `the Formularly service did not answer (${error?.message || error})`;
    }
  }
  if (!copyPrefs.includePicture) {
    const ok = await copyText(text, objectProblem ? `Copied as text only — ${objectProblem}` : 'Equation copied as text');
    return ok;
  }
  const pictureNote = objectProblem
    ? `Copied as a picture and text only — the editable equation object could not be placed on the clipboard: ${objectProblem}`
    : `Equation copied as a picture and ${F.COPY_TEXT_FORMATS.find(f => f.id === copyPrefs.textFormat)?.label || 'LaTeX'}`;
  try {
    const svg = renderMathSvg(ast, equationLayoutOptions({ fontSize: equationPreviewFontPx(32), editing: false, color: '#111827' })).svg;
    const dataUrl = await svgToPng(svg, { scale: webPrefs.pngScale, background: '#ffffff' });
    const pngBlob = await (await fetch(dataUrl)).blob();
    const imgHtml = F.htmlFragment(webPrefs.htmlTemplate, { src: dataUrl, alt: esc(title), width: '', height: '' });
    const html = `<!--StartFragment--><div data-formularly-equation="1">${toMathML(ast, { semantics: true })}${imgHtml}</div><!--EndFragment-->`;
    if (navigator.clipboard?.write && window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({
        'image/png': pngBlob,
        'text/html': new Blob([html], { type: 'text/html' }),
        'text/plain': new Blob([text], { type: 'text/plain' }),
      })]);
      toast(pictureNote, objectProblem ? 'error' : 'success', objectProblem ? 6000 : 2400);
      return true;
    }
  } catch (error) {
    if (!objectProblem) objectProblem = `the browser refused the picture (${error?.message || error})`;
  }
  return copyText(text, objectProblem ? `Only the text was copied — ${objectProblem}` : 'Equation text copied');
}

function initOleSession() {
  if (!state.objectSession) return;
  state.oleSession = installOleSession({
    toast,
    loadEquation: (payload, context = {}) => {
      const object = state.objectSession.load(payload, { render: false });
      const container = (context && context.request && context.request.container) || {};
      const objectName = container.object ? String(container.object).split(/[\\/]/).pop() : '';
      const sourceLabel = objectName
        ? `Equation from ${objectName}`
        : (container.application ? `Equation from ${container.application}` : 'Equation');
      const metadataTitle = object.metadata && typeof object.metadata.title === 'string' ? object.metadata.title.trim() : '';
      const title = metadataTitle || sourceLabel;
      const titleInput = $('#doc-title');
      if (titleInput) titleInput.value = title;
      updateInspectorPreview(state.editor.getLatex());
      state.editor.focus?.();
    },
    snapshotEquation: () => {
      const result = state.objectSession.save();
      if (!result.ok) throw new Error(result.message || 'the editor has no equation to update');
      return result.object;
    },
    renderPreview: renderOlePreview,
    saveEquation: () => { saveEquationFile(); },
    copyEquation: () => { copyEquationSource(); },
  });
}

async function ocrImageFile(file) {
  toast('Reading equation image…', 'info');
  try {
    const fd = new FormData(); fd.append('image', file);
    const r = await fetch('/api/ocr', { method: 'POST', body: fd });
    const data = await r.json();
    if (!r.ok || !data.ok || !data.latex) throw new Error(data.error || 'No equation could be recognized');
    state.editor.setFromLatex(data.latex);
    const conf = Number(data.confidence) || 0;
    const pct = Math.max(0, Math.min(100, Math.round(conf * 100)));
    const low = data.valid === false || conf < 0.35;
    if (low) {
      toast(`Recognized with low confidence (${pct}%) — check the equation`, 'info', 3600);
    } else {
      toast(`Equation recognized from image (${pct}% confidence)`, 'success', 2000);
    }
    return;
  } catch (err) {
    openModal('Equation OCR', `<div class="guide-section"><p><b>Could not recognize this image.</b> ${esc(err.message || 'The local OCR endpoint is not available.')}</p><p>The offline recognizer works best on clean, evenly lit images of printed equations. For photographs, crop to a single equation and improve the lighting, or connect an external provider with <code>OCR_PROVIDER_URL</code>. You can also paste the image into the editor or type LaTeX directly.</p></div>`, `<button class="btn primary" data-close-modal>OK</button>`);
  }
}

function initEditorToolbar() {
  const quick = {
    frac: { template: 'frac', props: {}, slots: 2 }, sqrt: { template: 'root', props: {}, slots: 1 },
    // No limit boxes: the user chooses limits from the Sums & Integrals palette.
    sum: { template: 'nary', props: { op: '∑', limits: 'auto' }, slots: 4 },
    int: { template: 'nary', props: { op: '∫', limits: 'auto', integral: true }, slots: 4 },
    matrix: { template: 'matrix', props: { rows: 2, cols: 2, align: 'c', fence: 'paren' }, slots: 4 },
  };
  $$('[data-quick]').forEach(btn => btn.addEventListener('click', () => {
    const q = btn.dataset.quick;
    if (q === 'sup') state.editor.startScript('sup');
    else if (q === 'sub') state.editor.startScript('sub');
    else if (q === 'subsup') state.editor.startScript('both');
    else if (quick[q]) state.editor.insertTemplate(quick[q]);
    state.editor.focus();
  }));
  // Like the template buttons, the style buttons hand the keyboard back to the
  // equation so typing continues where it was.
  $('#btn-bold').addEventListener('click', () => { applyRoleToPrevious('vector'); state.editor.focus(); });
  $('#btn-italic').addEventListener('click', () => { applyRoleToPrevious('variable'); state.editor.focus(); });
  $('#btn-blackboard').addEventListener('click', () => { applyRoleToPrevious('blackboard'); state.editor.focus(); });
  $('#btn-save-template').addEventListener('click', saveCurrentAsTemplate);
  $('#btn-voice').addEventListener('click', startVoiceInput);
}

function initClassicToolbar() {
  const host = $('#classic-toolbar');
  if (!host || state.classicToolbar) return;
  state.classicToolbar = mountClassicToolbarForEditor(host, {
    editor: state.editor,
    symbolsData: state.symbols,
    storage: (() => { try { return window.localStorage; } catch { return null; } })(),
    onToast: toast,
    getExpressionName: () => {
      const title = $('#doc-title')?.value?.trim() || '';
      return title && title !== 'Untitled equation' ? title : '';
    },
  });
}

function applyRoleToPrevious(role) {
  const ed = state.editor;
  if (ed?.hasSelection?.()) {
    const changed = ed.applyRoleToSelection(role);
    if (changed) toast(`Applied ${role} style to ${changed} character${changed === 1 ? '' : 's'}`, 'success', 1300);
    return;
  }
  const container = A.resolveContainer(ed.doc, ed.cursor.steps);
  if (!container || ed.cursor.offset === 0) { toast('Place the cursor after a character first', 'info'); return; }
  const node = container[ed.cursor.offset - 1];
  if (node?.type !== 'char') { toast('Select a single character first', 'info'); return; }
  ed.pushHistory();
  node.role = role;
  ed._commit();
  toast(`Applied ${role} style`, 'success', 1300);
}

// ---------------------------------------------------------------------------
// Live LaTeX
// ---------------------------------------------------------------------------
function initLiveLatex() {
  const ta = $('#latex-input');
  ta.addEventListener('focus', () => { state.latexEditing = true; });
  ta.addEventListener('blur', () => { state.latexEditing = false; });
  const applyLatex = () => {
    const src = ta.value;
    if (!src.trim()) { state.editor.setDoc(A.createMath([])); renderWarnings([]); return; }
    const parsed = parseLatex(src);
    state.latexEditing = true;
    state.editor.pushHistory();
    state.editor.doc = A.normalizeMath(parsed.doc);
    state.editor.cursor = { steps: [], offset: state.editor.doc.children.length };
    state.editor.warnings = parsed.warnings;
    renderWarnings(parsed.warnings);
    state.editor.render();
    state.latexEditing = false;
    $('#latex-sync-badge').textContent = parsed.warnings.length ? `${parsed.warnings.length} warning${parsed.warnings.length > 1 ? 's' : ''}` : 'synchronized';
  };
  ta.addEventListener('input', debounce(applyLatex, 180));
  $('#btn-apply-latex').addEventListener('click', () => { applyLatex(); state.editor.focus(); toast('LaTeX applied', 'success', 1400); });
  $('#btn-copy-latex').addEventListener('click', () => copyText(state.editor.getLatex(), 'LaTeX copied'));
  $('#btn-latex-examples').addEventListener('click', openLatexExamplesModal);
}

function openLatexExamplesModal() {
  const examples = [
    ['Quadratic formula', 'x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}'],
    ['Euler identity', 'e^{i\\pi} + 1 = 0'],
    ['Gaussian integral', '\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx = \\sqrt{\\pi}'],
    ['Basel problem', '\\sum_{n=1}^{\\infty} \\frac{1}{n^2} = \\frac{\\pi^2}{6}'],
    ['2×2 matrix', 'A = \\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}'],
    ['Piecewise function', 'f(x) = \\begin{cases} x^2 & x \\ge 0 \\\\ -x & x < 0 \\end{cases}'],
    ['Maxwell (Gauss)', '\\nabla \\cdot \\mathbf{E} = \\frac{\\rho}{\\varepsilon_0}'],
    ['Schrödinger equation', 'i\\hbar \\frac{\\partial \\psi}{\\partial t} = \\hat{H}\\psi'],
    ['Dirac bra-ket', '\\langle \\psi \\mid \\phi \\rangle'],
    ['Chemical reaction', '\\ce{2H2 + O2 ->[ignition] 2H2O}'],
    ['Aligned equations', '\\begin{aligned} (a+b)^2 &= a^2 + 2ab + b^2 \\\\ (a-b)^2 &= a^2 - 2ab + b^2 \\end{aligned}'],
    ['Continued fraction', 'a_0 + \\frac{1}{a_1 + \\frac{1}{a_2 + \\frac{1}{a_3}}}'],
  ];
  const html = `<p class="muted" style="margin-top:0">Click an example to load it into the editor. LaTeX updates live as you type.</p><div class="formula-list">${examples.map(([name, tex]) => `<button type="button" class="formula-item" data-example-latex="${esc(tex)}"><b>${esc(name)}</b><code>${esc(tex)}</code></button>`).join('')}</div>`;
  openModal('LaTeX examples', html, `<button class="btn secondary" data-close-modal>Close</button>`);
  $$('[data-example-latex]').forEach(el => el.addEventListener('click', () => {
    state.editor.setLatex(el.dataset.exampleLatex);
    state.editor.focus(); closeModal(); toast('Example loaded', 'success', 1300);
  }));
}

// ---------------------------------------------------------------------------
// Mode tabs & context panels
// ---------------------------------------------------------------------------
function ensurePanel(panel) {
  if (!panel || panel === 'equation') return;
  if (!state.initializedPanels) state.initializedPanels = new Set(['equation']);
  if (state.initializedPanels.has(panel)) return;
  state.initializedPanels.add(panel);
  if (panel === 'periodic') initElementPickerPanel();
}

function selectPanel(panel) {
  if (isFocusWindow()) {
    ensurePanel(state.focus.tool);
    return;
  }
  ensurePanel(panel);
  $$('.mode-tab').forEach(t => { const on = t.dataset.panel === panel; t.classList.toggle('active', on); t.setAttribute('aria-selected', String(on)); });
  $$('.panel-content').forEach(p => p.classList.toggle('active', p.dataset.panelContent === panel));
  if (panel === 'library') renderLibrary();
  if (panel === 'history') renderHistory();
  if (panel === 'graph' && !$('#graph-result').innerHTML) runGraph();
  if (panel === 'handwriting') initHandwritingPanel();
  state.revealWorkspaceTab?.(panel);
  state.updateWorkspaceTabs?.();
  $('#context-panel')?.scrollIntoView({ behavior: state.uiPrefs.reduceMotion ? 'auto' : 'smooth', block: 'nearest' });
}

function openPeriodicTable() {
  openModal('Periodic table', '<div id="periodic-table-host" class="periodic-table-host"></div>',
    '<button class="btn secondary" data-close-modal>Close</button>', { wide: true });
  const host = $('#periodic-table-host');
  if (!host) return;
  mountPeriodicTable(host, {
    onInsert(detail) {
      const symbol = detail && detail.symbol ? detail.symbol : '';
      if (!symbol) return;
      try {
        const latex = '\\ce{' + symbol + '}';
        const parsed = parseLatex(latex);
        state.editor.insertNodes(parsed.doc.children);
        state.editor.focus();
        if (typeof toast === 'function') toast(`Inserted ${detail.name || symbol} (${symbol})`, 'success', 1600);
      } catch (err) {
        if (typeof toast === 'function') toast('Could not insert ' + symbol, 'error');
      }
    },
  });
}

// Keeps every workspace mode reachable when the tab strip is narrower than its tabs.
function initWorkspaceTabs() {
  const wrap = $('#mode-tabs-wrap');
  const nav = $('.mode-tabs');
  const more = $('#mode-tabs-more');
  const menu = $('#mode-tabs-menu');
  if (!wrap || !nav || !more || !menu) return;
  let open = false;
  // Index of the first tab shown in the strip when not every tab fits.
  let windowStart = 0;

  const tabs = () => $$('.mode-tab', nav);
  const tabFor = panel => tabs().find(tab => tab.dataset.panel === panel) || null;

  // Width of the whole tabs in the strip, in content coordinates. The strip
  // shows only complete tabs: a tab cut by the edge is never left half
  // visible beside the More button.
  const measureTabs = () => {
    const style = getComputedStyle(nav);
    const padLeft = parseFloat(style.paddingLeft) || 0;
    const padRight = parseFloat(style.paddingRight) || 0;
    const gap = parseFloat(style.columnGap || style.gap) || 0;
    const list = tabs();
    const widths = list.map(tab => tab.getBoundingClientRect().width);
    const lefts = [];
    let x = padLeft;
    for (let i = 0; i < widths.length; i += 1) {
      lefts.push(x);
      x += widths[i] + gap;
    }
    const total = list.length ? x - gap + padRight : padLeft + padRight;
    return { list, widths, lefts, total, padLeft, padRight, gap };
  };

  // Width the strip may take in the top bar, measured from the row without
  // changing the current layout. On narrow screens the strip has its own row.
  const availableNavWidth = (moreWidth) => {
    const row = wrap.parentElement;
    const wrapStyle = getComputedStyle(wrap);
    const wrapGap = parseFloat(wrapStyle.columnGap || wrapStyle.gap) || 0;
    if (!row) return Math.max(0, nav.clientWidth);
    const rowStyle = getComputedStyle(row);
    const rowInner = row.clientWidth - (parseFloat(rowStyle.paddingLeft) || 0) - (parseFloat(rowStyle.paddingRight) || 0);
    if (String(wrapStyle.flexBasis || '').trim().endsWith('%')) {
      return Math.max(0, rowInner - wrapGap - moreWidth);
    }
    const rowGap = parseFloat(rowStyle.columnGap || rowStyle.gap) || 0;
    let used = 0;
    let count = 0;
    for (const child of row.children) {
      if (child === wrap) continue;
      const style = getComputedStyle(child);
      if (style.position === 'absolute' || style.display === 'none') continue;
      used += child.getBoundingClientRect().width;
      count += 1;
    }
    return Math.max(0, rowInner - used - rowGap * count - wrapGap - moreWidth);
  };

  /**
   * Refresh the tab strip.
   *
   * The strip shows a window of whole tabs only: it is exactly as wide as the
   * tabs in the window, so no sliver of the next tab is left visible beside
   * the More button. `anchorPanel` names a tab the window must contain (used
   * when a mode is chosen from the More menu or the keyboard); without an
   * anchor the window keeps its place and widens to the left while there is
   * room.
   */
  const update = (anchorPanel = null) => {
    const wrapGap = parseFloat(getComputedStyle(wrap).columnGap || getComputedStyle(wrap).gap) || 0;
    const wasHidden = more.hidden;
    more.hidden = false;
    const moreWidth = more.getBoundingClientRect().width;
    more.hidden = wasHidden;
    const geom = measureTabs();
    const navWithMore = availableNavWidth(moreWidth);
    const navNoMore = navWithMore + wrapGap + moreWidth;
    const needsMore = geom.total > navNoMore + 1;
    if (!needsMore) {
      windowStart = 0;
      nav.style.maxWidth = '';
    } else {
      const inner = Math.max(0, navWithMore - geom.padLeft - geom.padRight);
      const count = geom.list.length;
      let start = Math.min(Math.max(0, windowStart), Math.max(0, count - 1));
      if (anchorPanel) {
        const index = geom.list.findIndex(tab => tab.dataset.panel === anchorPanel);
        if (index >= 0) start = index;
      }
      // Extend the window to the right as far as it fits, then to the left.
      let end = start;
      let sum = 0;
      while (end < count) {
        const add = (end > start ? geom.gap : 0) + geom.widths[end];
        if (end > start && sum + add > inner + 0.5) break;
        sum += add;
        end += 1;
      }
      while (start > 0) {
        const add = geom.widths[start - 1] + geom.gap;
        if (sum + add > inner + 0.5) break;
        start -= 1;
        sum += add;
      }
      windowStart = start;
      // The strip shows exactly the window: its left edge sits at most one
      // tab gap before the first tab of the window and its right edge at the
      // last tab of the window (or at the end of the list), so neither edge
      // ever cuts through a tab.
      const leftPad = Math.min(geom.padLeft, geom.gap);
      const target = start === 0 ? 0 : Math.max(0, geom.lefts[start] - leftPad);
      const snapped = end === count
        ? Math.floor(geom.total - target)
        : Math.floor(geom.lefts[end] - target);
      const width = Math.min(navWithMore, Math.max(1, snapped));
      nav.style.maxWidth = width < navWithMore ? `${width}px` : '';
      if (Math.abs(nav.scrollLeft - target) > 0.5) nav.scrollLeft = target;
    }
    if (!needsMore && nav.scrollLeft !== 0) nav.scrollLeft = 0;
    const maxScroll = Math.max(0, nav.scrollWidth - nav.clientWidth);
    const overflowing = maxScroll > 1;
    more.hidden = !overflowing;
    wrap.classList.toggle('is-overflowing', overflowing);
    wrap.classList.toggle('can-scroll-left', nav.scrollLeft > 1);
    wrap.classList.toggle('can-scroll-right', overflowing && nav.scrollLeft < maxScroll - 1);
    if (!overflowing && open) setOpen(false, { focus: false });
  };

  const reveal = tab => {
    if (!tab) { update(); return; }
    const navRect = nav.getBoundingClientRect();
    const tabRect = tab.getBoundingClientRect();
    const fullyVisible = tabRect.left >= navRect.left - 0.5 && tabRect.right <= navRect.right + 0.5;
    if (fullyVisible) { update(); return; }
    update(tab.dataset.panel || null);
  };

  const buildMenu = () => {
    menu.innerHTML = '';
    for (const tab of tabs()) {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'mode-tabs-menu-item';
      item.setAttribute('role', 'menuitem');
      item.dataset.modePanel = tab.dataset.panel || '';
      item.innerHTML = `${tab.innerHTML}<svg class="mode-tabs-menu-check" aria-hidden="true"><use href="#i-check"/></svg>`;
      if (tab.classList.contains('active')) {
        item.classList.add('active');
        item.setAttribute('aria-current', 'true');
      }
      item.addEventListener('click', () => {
        const target = tabFor(item.dataset.modePanel);
        setOpen(false, { focus: false });
        if (target) {
          target.click();
          target.focus({ preventScroll: true });
        }
      });
      menu.appendChild(item);
    }
  };

  function setOpen(next, { focus = true } = {}) {
    open = !!next;
    if (open) buildMenu();
    menu.hidden = !open;
    more.setAttribute('aria-expanded', String(open));
    wrap.classList.toggle('menu-open', open);
    if (open && focus) {
      const items = $$('.mode-tabs-menu-item', menu);
      (items.find(item => item.classList.contains('active')) || items[0])?.focus();
    }
  }

  more.addEventListener('click', e => {
    e.stopPropagation();
    setOpen(!open);
  });
  more.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setOpen(true);
    }
  });
  menu.addEventListener('keydown', e => {
    const items = $$('.mode-tabs-menu-item', menu);
    const index = items.indexOf(document.activeElement);
    if (e.key === 'Escape') {
      e.preventDefault();
      setOpen(false, { focus: false });
      more.focus();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      items[(index + 1 + items.length) % items.length]?.focus();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      items[(index - 1 + items.length) % items.length]?.focus();
    } else if (e.key === 'Home') {
      e.preventDefault();
      items[0]?.focus();
    } else if (e.key === 'End') {
      e.preventDefault();
      items[items.length - 1]?.focus();
    } else if (e.key === 'Tab') {
      setOpen(false, { focus: false });
    }
  });
  document.addEventListener('click', e => {
    if (open && !wrap.contains(e.target)) setOpen(false, { focus: false });
  });
  document.addEventListener('keydown', e => {
    if (open && e.key === 'Escape' && !menu.contains(e.target)) {
      setOpen(false, { focus: false });
      more.focus();
    }
  });
  nav.addEventListener('click', () => {
    if (open) setOpen(false, { focus: false });
  });
  nav.addEventListener('scroll', () => update(), { passive: true });
  nav.addEventListener('wheel', e => {
    if (nav.scrollWidth <= nav.clientWidth + 1) return;
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
      e.preventDefault();
      nav.scrollLeft += e.deltaY;
    }
  }, { passive: false });
  if (typeof ResizeObserver === 'function') {
    const observer = new ResizeObserver(() => update());
    observer.observe(nav);
    observer.observe(wrap);
  }
  window.addEventListener('resize', () => update());
  window.addEventListener('load', () => update());
  document.fonts?.ready?.then(update).catch(() => {});
  if (typeof MutationObserver === 'function') {
    new MutationObserver(() => {
      update();
      if (open) buildMenu();
    }).observe(nav, { childList: true });
  }
  state.revealWorkspaceTab = panel => reveal(tabFor(panel));
  state.updateWorkspaceTabs = update;
  update();
}

function initPanels() {
  $$('.mode-tab').forEach(t => t.addEventListener('click', () => selectPanel(t.dataset.panel)));
  $$('[data-open-panel]').forEach(b => b.addEventListener('click', () => selectPanel(b.dataset.openPanel)));
  initChemistryPanel();
  initSolvePanel({ state, toast });
  initPresentationMode({ state, toast });
  initGraphPanel();
  initHandwritingPanel();
  initLibraryPanel();
  initHistoryPanel();
  initCalculatorPanel({ state, toast, copyText, selectPanel });
  state.initializedPanels = new Set(['equation']);
  $('#btn-periodic-table')?.addEventListener('click', openPeriodicTable);
}

// ---------------------------------------------------------------------------
// Chemistry panel
// ---------------------------------------------------------------------------
function initChemistryPanel() {
  $$('[data-chem]').forEach(b => b.addEventListener('click', () => {
    $('#chem-input').value = b.dataset.chem;
    if (b.dataset.chem.includes('->') || b.dataset.chem.includes('<=>')) runChem('balance');
    else if (/^\d[spdf]/.test(b.dataset.chem)) runChem('orbital');
    else if (/^[A-Za-z0-9=#@()\[\]\\/]+$/.test(b.dataset.chem) && /[=#]|C1=/.test(b.dataset.chem)) runChem('structure');
    else runChem('parse');
  }));
  $$('[data-chem-action]').forEach(b => b.addEventListener('click', () => runChem(b.dataset.chemAction)));
  state.chemCalculator = mountChemistryCalculator($('#chem-calc-root'), { editor: state.editor, copyText });
}

function runChem(action) {
  const input = $('#chem-input').value.trim();
  const out = $('#chem-result');
  try {
    if (!input) throw new Error('Enter a formula, reaction or SMILES string first.');
    if (action === 'balance') {
      const bal = balanceChemicalEquation(input);
      const latex = bal.latex;
      const ast = parseLatex(latex).doc;
      state.lastChem = { latex, ast };
      out.innerHTML = `<div class="result-section"><div class="result-label">Balanced equation</div><div class="result-value">${esc(bal.equation)}</div></div>
        <div class="result-section"><div class="result-label">Preview</div><div class="eqe-render">${renderMathSvg(ast, { fontSize: 26, editing: false, color: 'currentColor' }).svg}</div></div>
        <div class="result-meta"><span class="meta-chip">${bal.verified ? '✓ Atom &amp; charge balanced' : 'Check balance'}</span><span class="meta-chip">${bal.elements.length} elements</span><span class="meta-chip">${bal.charged ? 'Charge conserved' : 'Neutral'}</span><span class="meta-chip">Coefficients: ${bal.coefficients.join(', ')}</span></div>
        <div class="row-btns"><button class="small-btn" data-chem-insert>Insert into editor</button><button class="small-btn" data-copy-value="${esc(latex)}">Copy LaTeX</button></div>`;
    } else if (action === 'parse') {
      const hasArrow = /(->|<-|<=>|<->|→|←|⇌)/.test(input);
      let nodes, latex, note;
      if (hasArrow) {
        const eq = parseChemEquation(input); nodes = eq.children;
        const ast = A.createMath(nodes); latex = toLatex(ast); note = 'Reaction equation';
      } else {
        const f = parseChemFormula(input); nodes = f.nodes;
        const ast = A.createMath([A.template('chem-formula', [nodes], { source: input })]);
        latex = `\\ce{${input}}`; note = `Formula · charge ${f.charge >= 0 ? '+' : ''}${f.charge} · elements: ${Object.entries(f.elements).map(([k, v]) => `${k}${v > 1 ? v : ''}`).join(', ')}`;
      }
      const ast = A.createMath(nodes.map(A.normalizeNode));
      state.lastChem = { latex, ast: A.createMath([A.template(hasArrow ? 'chem-equation' : 'chem-formula', [nodes], { source: input })]) };
      out.innerHTML = `<div class="result-section"><div class="result-label">${esc(note)}</div><div class="eqe-render">${renderMathSvg(ast, { fontSize: 26, editing: false, color: 'currentColor' }).svg}</div></div>
        <div class="row-btns"><button class="small-btn" data-chem-insert>Insert into editor</button><button class="small-btn" data-copy-value="${esc(latex)}">Copy LaTeX</button></div>`;
    } else if (action === 'orbital') {
      const cfg = parseElectronConfig(input);
      const node = A.orbital(input);
      const ast = A.createMath([node]);
      const latex = `\\orbital{${input}}`;
      state.lastChem = { latex, ast };
      out.innerHTML = `<div class="result-section"><div class="result-label">Orbital diagram · ${cfg.totalElectrons} electrons</div><div class="eqe-render">${renderMathSvg(ast, { fontSize: 26, editing: false, color: 'currentColor' }).svg}</div></div>
        <div class="result-meta">${cfg.subshells.map(s => `<span class="meta-chip">${esc(s.label)}: ${s.electrons} e⁻</span>`).join('')}</div>
        <div class="row-btns"><button class="small-btn" data-chem-insert>Insert into editor</button><button class="small-btn" data-copy-value="${esc(latex)}">Copy LaTeX</button></div>`;
    } else if (action === 'lewis') {
      const info = lewisStructure(input);
      const node = A.lewis(info.element);
      const ast = A.createMath([node]);
      state.lastChem = { latex: `\\ce{[${info.element}]}`, ast };
      out.innerHTML = `<div class="result-section"><div class="result-label">${esc(info.name)} · ${info.dots} valence electron${info.dots === 1 ? '' : 's'}</div><div class="eqe-render">${renderMathSvg(ast, { fontSize: 26, editing: false, color: 'currentColor' }).svg}</div></div>
        <div class="row-btns"><button class="small-btn" data-chem-insert>Insert into editor</button></div>`;
    } else if (action === 'structure') {
      const summary = smilesSummary(input);
      const node = A.chemStructure(input);
      const ast = A.createMath([node]);
      const latex = `\\chemfig{${input}}`;
      state.lastChem = { latex, ast };
      let label;
      let chips;
      if (summary.kind === 'reaction') {
        label = `Reaction scheme · ${summary.atoms} atoms, ${summary.bonds} bonds, ${summary.components} components`;
        chips = [`Reactants: ${summary.reactants}`, `Products: ${summary.products}`];
        if (summary.reagents) chips.push(`Reagents: ${summary.reagents}`);
      } else if (summary.kind === 'resonance') {
        label = `Resonance structures · ${summary.forms} forms`;
        chips = [`Resonance forms: ${summary.forms}`, `${summary.atoms} atoms`];
      } else {
        const g = summary.graph;
        label = `Structural formula · ${g.atoms.length} atoms, ${g.bonds.length} bonds`;
        chips = [`Atoms: ${[...new Set(g.atoms.map(a => a.element))].join(', ')}`];
        if (summary.stereocenters) chips.push(`Stereocentres: ${summary.stereocenters}`);
        if (summary.aromaticRings) chips.push(`Aromatic rings: ${summary.aromaticRings}`);
        if (summary.repeatUnits) chips.push(`Repeat units: ${summary.repeatUnits}`);
      }
      chips.push(`SMILES: ${input}`);
      out.innerHTML = `<div class="result-section"><div class="result-label">${esc(label)}</div><div class="eqe-render">${renderMathSvg(ast, { fontSize: 26, editing: false, color: 'currentColor' }).svg}</div></div>
        <div class="result-meta">${chips.map(c => `<span class="meta-chip">${esc(c)}</span>`).join('')}</div>
        <div class="row-btns"><button class="small-btn" data-chem-insert>Insert into editor</button><button class="small-btn" data-copy-value="${esc(latex)}">Copy LaTeX</button></div>`;
    } else if (action === 'insert') {
      if (!state.lastChem) throw new Error('Run Parse, Balance or another action first.');
      state.editor.insertNodes(state.lastChem.ast.children);
      state.editor.focus();
      toast('Inserted into editor', 'success');
      return;
    }
    bindResultActions(out);
  } catch (err) {
    out.innerHTML = `<div class="result-error"><b>Chemistry error:</b> ${esc(err.message)}</div>`;
  }
}

function bindResultActions(root) {
  $$('[data-chem-insert]', root).forEach(b => b.onclick = () => {
    if (state.lastChem) { state.editor.insertNodes(state.lastChem.ast.children); state.editor.focus(); toast('Inserted into editor', 'success'); }
  });
  $$('[data-copy-value]', root).forEach(b => b.onclick = () => copyText(b.dataset.copyValue, 'Copied'));
}

// ---------------------------------------------------------------------------
// Graph panel
// ---------------------------------------------------------------------------
function initGraphPanel() {
  $('#graph-run').addEventListener('click', runGraph);
  $('#graph-use-current').addEventListener('click', () => {
    let tex = state.editor.getLatex().replace(/^\\ce\{[\s\S]*\}$/, '').trim();
    const eq = state.editor.doc.children.some(n => n.type === 'char' && n.value === '=');
    if (!eq) tex = `y = ${tex}`;
    $('#graph-input').value = tex;
    runGraph();
  });
  $('#graph-examples').addEventListener('click', e => {
    const b = e.target.closest('[data-graph]'); if (!b) return;
    $('#graph-input').value = b.dataset.graph; $('#graph-xmin').value = b.dataset.graph.includes('r =') ? '-3' : '-5'; $('#graph-xmax').value = b.dataset.graph.includes('r =') ? '3' : '5';
    runGraph();
  });
  $('#graph-download-svg').addEventListener('click', () => {
    if (!state.lastGraph) { toast('Plot something first', 'info'); return; }
    downloadBlob(safeFilename($('#doc-title').value || 'graph', 'svg'), state.lastGraph.svg, 'image/svg+xml');
    toast('Graph SVG downloaded', 'success');
  });
  // Sync editor content into graph input when switching to graph panel if default untouched
  const origSelectPanel = selectPanel;
}

function runGraph() {
  const input = $('#graph-input').value.trim() || 'y = x^2';
  const opts = {
    xmin: $('#graph-xmin').value !== '' ? +$('#graph-xmin').value : undefined,
    xmax: $('#graph-xmax').value !== '' ? +$('#graph-xmax').value : undefined,
    ymin: $('#graph-ymin').value !== '' ? +$('#graph-ymin').value : undefined,
    ymax: $('#graph-ymax').value !== '' ? +$('#graph-ymax').value : undefined,
    theme: document.documentElement.dataset.theme,
    title: input.length > 64 ? input.slice(0, 63) + '…' : input,
  };
  const out = $('#graph-result');
  try {
    const res = plotEquations(input, opts);
    state.lastGraph = res;
    out.innerHTML = `${res.svg}<div class="graph-info"><span>View: x ∈ [${res.view.xmin}, ${res.view.xmax}], y ∈ [${res.view.ymin.toFixed(2)}, ${res.view.ymax.toFixed(2)}]</span><span>${res.curves.length} curve${res.curves.length === 1 ? '' : 's'} · SVG vector</span></div>`;
  } catch (err) {
    out.innerHTML = `<div class="result-error"><b>Graph error:</b> ${esc(err.message)}</div>`;
  }
}

// ---------------------------------------------------------------------------
// Handwriting
// ---------------------------------------------------------------------------
let hwCanvasReady = false;
function initHandwritingPanel() {
  if (hwCanvasReady) return;
  hwCanvasReady = true;
  const canvas = $('#hw-canvas');
  const ctx = canvas.getContext('2d');
  let drawing = null;
  const redraw = () => {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--primary').trim() || '#2563eb'; ctx.lineWidth = 5;
    for (const s of state.hwStrokes) {
      if (s.length < 2) continue;
      ctx.beginPath(); ctx.moveTo(s[0].x, s[0].y);
      for (let i = 1; i < s.length - 1; i++) {
        const mx = (s[i].x + s[i + 1].x) / 2, my = (s[i].y + s[i + 1].y) / 2;
        ctx.quadraticCurveTo(s[i].x, s[i].y, mx, my);
      }
      ctx.lineTo(s[s.length - 1].x, s[s.length - 1].y); ctx.stroke();
    }
  };
  state.redrawHandwriting = redraw;
  const pos = e => { const r = canvas.getBoundingClientRect(); return { x: (e.clientX - r.left) * canvas.width / r.width, y: (e.clientY - r.top) * canvas.height / r.height }; };
  canvas.addEventListener('pointerdown', e => {
    e.preventDefault(); canvas.setPointerCapture(e.pointerId);
    drawing = [pos(e)]; state.hwStrokes.push(drawing); redraw();
  });
  canvas.addEventListener('pointermove', e => { if (!drawing) return; drawing.push(pos(e)); redraw(); });
  const end = e => { if (!drawing) return; drawing = null; try { canvas.releasePointerCapture(e.pointerId); } catch { /* */ } };
  canvas.addEventListener('pointerup', end); canvas.addEventListener('pointercancel', end);
  $('#hw-clear').addEventListener('click', () => { state.hwStrokes = []; state.hwResult = null; redraw(); $('#hw-insert').disabled = true; $('#hw-result').innerHTML = '<p class="muted">Canvas cleared.</p>'; });
  $('#hw-undo').addEventListener('click', () => { state.hwStrokes.pop(); redraw(); });
  $('#hw-recognize').addEventListener('click', () => {
    if (!state.hwStrokes.length) { toast('Draw something first', 'info'); return; }
    const res = recognizeStrokes(state.hwStrokes);
    state.hwResult = res;
    const out = $('#hw-result');
    if (!res.latex) { out.innerHTML = '<div class="result-error">Could not recognize strokes. Try writing more clearly.</div>'; return; }
    let preview = '';
    try { preview = renderSvg(parseLatex(res.latex).doc, { fontSize: 24, editing: false, color: 'currentColor' }).svg; } catch { /* */ }
    out.innerHTML = `<div class="result-label">Recognized · ${Math.round(res.confidence * 100)}% confidence</div><div class="result-value">${esc(res.latex)}</div>${preview ? `<div class="eqe-render">${preview}</div>` : ''}<div class="result-meta">${res.tokens.slice(0, 8).map(t => `<span class="meta-chip">${esc(t.label)} ${Math.round((t.confidence || 0) * 100)}%</span>`).join('')}</div>`;
    $('#hw-insert').disabled = !res.latex;
  });
  $('#hw-insert').addEventListener('click', () => {
    if (!state.hwResult?.latex) return;
    try { const p = parseLatex(state.hwResult.latex); state.editor.insertNodes(p.doc.children); state.editor.focus(); toast('Handwriting inserted', 'success'); selectPanel('equation'); }
    catch (e) { toast('Recognition result could not be parsed', 'error'); }
  });
}

// ---------------------------------------------------------------------------
// Equation library
// ---------------------------------------------------------------------------
function initLibraryPanel() {
  const sel = $('#library-category');
  const cats = state.equations?.categories || [];
  sel.innerHTML = `<option value="all">All categories (${state.equations?.count || 0})</option>` + cats.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
  sel.addEventListener('change', () => { state.libraryLimit = 24; renderLibrary(); });
  $('#library-search').addEventListener('input', debounce(() => { state.libraryLimit = 24; renderLibrary(); }, 120));
  $('#library-more').addEventListener('click', () => { state.libraryLimit += 24; renderLibrary(); });
}

function filteredLibrary() {
  const list = state.equations?.equations || [];
  const cat = $('#library-category')?.value || 'all';
  const q = ($('#library-search')?.value || '').trim().toLowerCase();
  return list.filter(e => (cat === 'all' || e.category === cat) && (!q || `${e.title} ${e.latex} ${e.description} ${e.category} ${(e.tags || []).join(' ')}`.toLowerCase().includes(q)));
}

function renderLibrary() {
  const list = filteredLibrary();
  const shown = list.slice(0, state.libraryLimit);
  $('#library-count').textContent = `${list.length} equation${list.length === 1 ? '' : 's'}`;
  $('#library-more').hidden = list.length <= shown.length;
  const grid = $('#library-grid');
  if (!shown.length) { grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><strong>No equations found</strong>Try another keyword or category.</div>`; return; }
  grid.innerHTML = shown.map(e => {
    let svg = '';
    try { svg = renderMathSvg(parseLatex(e.latex).doc, { fontSize: 18, editing: false, padding: 0.14, color: 'currentColor' }).svg; } catch { svg = `<span class="muted">${esc(e.latex)}</span>`; }
    return `<article class="library-item" data-eq-id="${esc(e.id)}"><div class="lib-preview">${svg}</div><div class="lib-title">${esc(e.title)}</div><div class="lib-desc">${esc(e.description || '')}</div><div class="lib-foot"><span class="lib-cat">${esc(e.category)}</span><button class="lib-copy" data-copy-eq="${esc(e.id)}" title="Copy equation for Word or PowerPoint">Copy</button><button class="lib-insert" data-insert-eq="${esc(e.id)}">Insert →</button></div></article>`;
  }).join('');
  grid.onclick = e => {
    const btn = e.target.closest('[data-insert-eq]'); const card = e.target.closest('[data-eq-id]');
    const copyBtn = e.target.closest('[data-copy-eq]');
    const id = copyBtn?.dataset.copyEq || btn?.dataset.insertEq || card?.dataset.eqId; if (!id) return;
    const entry = state.equations.equations.find(x => x.id === id); if (!entry) return;
    if (copyBtn) {
      try { const doc = parseLatex(entry.latex).doc; copyEquationForPaste({ ast: doc, latex: entry.latex, title: entry.title }); }
      catch (err) { toast('Could not copy equation: ' + err.message, 'error'); }
      return;
    }
    try { state.editor.insertEquationEntry(entry); state.editor.focus(); toast(`Inserted “${entry.title}”`, 'success'); }
    catch (err) { toast('Could not insert equation: ' + err.message, 'error'); }
  };
}

// ---------------------------------------------------------------------------
// History
// ---------------------------------------------------------------------------
function loadHistory() {
  try { state.history = JSON.parse(localStorage.getItem('eqe.history') || '[]'); } catch { state.history = []; }
}

function saveHistoryStore() {
  try { localStorage.setItem('eqe.history', JSON.stringify(state.history.slice(0, 80))); } catch { /* */ }
}

function initHistoryPanel() {
  $('#history-search').addEventListener('input', debounce(renderHistory, 120));
  $('#history-clear').addEventListener('click', () => {
    if (!state.history.length) return;
    if (!confirm('Clear all equation history?')) return;
    state.history = []; saveHistoryStore(); renderHistory(); toast('History cleared', 'info');
  });
}

function scheduleAutoHistory() {
  if (state.uiPrefs?.autoHistory === false) return;
  clearTimeout(state.historyTimer);
  state.historyTimer = setTimeout(recordHistory, 1400);
}

function recordHistory() {
  if (!state.editor || !state.editor.doc.children.length) return;
  const latex = state.editor.getLatex();
  if (!latex.trim()) return;
  if (state.history[0]?.latex === latex) return;
  const entry = { id: 'h-' + Date.now().toString(36), title: $('#doc-title').value || 'Untitled equation', latex, ast: A.clone(state.editor.doc), time: Date.now() };
  state.history.unshift(entry);
  state.history = state.history.slice(0, 80);
  saveHistoryStore();
  const hi = $('#history-indicator'); if (hi) { hi.style.color = 'var(--green-ink)'; setTimeout(() => { hi.style.color = ''; }, 600); }
  if ($('[data-panel-content="history"]')?.classList.contains('active')) renderHistory();
}

function historyPreviewHtml(entry) {
  try {
    const doc = entry.ast && entry.ast.children ? entry.ast : parseLatex(entry.latex || '').doc;
    const svg = renderMathSvg(doc, { fontSize: 18, editing: false, padding: 0.08, color: 'currentColor' }).svg;
    return `<span class="history-typeset" aria-hidden="true">${svg}</span><span class="history-latex" hidden>${esc(entry.latex)}</span>`;
  } catch {
    return `<span class="history-latex">${esc(entry.latex)}</span>`;
  }
}

function renderHistory() {
  const q = ($('#history-search')?.value || '').trim().toLowerCase();
  const list = (state.history || []).filter(h => !q || `${h.title} ${h.latex}`.toLowerCase().includes(q));
  const wrap = $('#history-list');
  if (!list.length) { wrap.innerHTML = `<div class="empty-state"><strong>${state.history.length ? 'No matching entries' : 'No history yet'}</strong>${state.history.length ? 'Try a different search.' : 'Equations you edit are saved here automatically.'}</div>`; return; }
  wrap.innerHTML = list.map(h => `<div class="history-item" data-history-id="${esc(h.id)}"><button type="button" class="history-main" data-load-history><span class="history-title">${esc(h.title)}<span class="history-time">${fmtTime(h.time)}</span></span>${historyPreviewHtml(h)}</button><div class="history-actions"><button class="icon-btn" style="width:26px;height:26px" data-copy-history title="Copy equation" aria-label="Copy ${esc(h.title)}"><svg><use href="#i-copy"/></svg></button><button class="icon-btn" style="width:26px;height:26px" data-load-history title="Open" aria-label="Open ${esc(h.title)}"><svg><use href="#i-open"/></svg></button><button class="icon-btn" style="width:26px;height:26px" data-delete-history title="Delete" aria-label="Delete ${esc(h.title)}"><svg><use href="#i-trash"/></svg></button></div></div>`).join('');
  wrap.onclick = e => {
    const item = e.target.closest('[data-history-id]'); if (!item) return;
    const id = item.dataset.historyId; const entry = state.history.find(x => x.id === id); if (!entry) return;
    if (e.target.closest('[data-copy-history]')) {
      copyEquationForPaste({ ast: entry.ast, latex: entry.latex, title: entry.title }); return;
    }
    if (e.target.closest('[data-delete-history]')) {
      state.history = state.history.filter(x => x.id !== id); saveHistoryStore(); renderHistory(); return;
    }
    if (e.target.closest('[data-load-history]')) {
      $('#doc-title').value = entry.title; state.editor.setDoc(A.clone(entry.ast)); state.editor.focus(); toast('Loaded from history', 'success', 1400);
    }
  };
}

// ---------------------------------------------------------------------------
// Inspector
// ---------------------------------------------------------------------------
function initInspector() {
  const sel = $('#inspector-format');
  const groups = TRANSLATOR_GROUPS;
  sel.innerHTML = groups.map(g => `<optgroup label="${esc(g)}">${TRANSLATORS.filter(t => t.group === g).map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join('')}</optgroup>`).join('');
  sel.value = 'latex';
  sel.addEventListener('change', () => { $('#format-badge').textContent = translatorMeta(sel.value)?.name || sel.value; updateInspectorPreview(); });
  $('#inspector-copy').addEventListener('click', () => copyFormat(sel.value));
  $('#inspector-download').addEventListener('click', () => downloadFormat(sel.value));
  $('#qa-mathml').addEventListener('click', () => copyText(translateEquation('mathml-annotation', state.editor.doc), 'MathML copied'));
  $('#qa-omml').addEventListener('click', () => copyText(toOmml(state.editor.doc), 'OMML copied'));
  $('#qa-copy-equation')?.addEventListener('click', () => copyEquationForPaste());
  $('#qa-png').addEventListener('click', () => downloadPng());
  $('#qa-docx').addEventListener('click', () => downloadOffice('docx'));
  $('#qa-pptx').addEventListener('click', () => downloadOffice('pptx'));
  $('#qa-print').addEventListener('click', printEquation);
  $('#btn-office-guide').addEventListener('click', openOfficeGuide);
  $('#btn-describe').addEventListener('click', describeCurrent);
  $('#btn-speak').addEventListener('click', speakEquation);
  $('#alt-text')?.addEventListener('input', () => state.appMenus?.descriptionChanged?.());
  $('#btn-shortcuts').addEventListener('click', openShortcutsModal);
  $('#toggle-contrast').addEventListener('click', () => toggleSwitch('contrast', 'toggle-contrast'));
  $('#toggle-motion').addEventListener('click', () => toggleSwitch('reduceMotion', 'toggle-motion'));
  $('#toggle-contrast').setAttribute('aria-checked', String(!!state.uiPrefs.contrast));
  $('#toggle-motion').setAttribute('aria-checked', String(!!state.uiPrefs.reduceMotion));
  updateInspectorPreview();
}

function toggleSwitch(key, id) {
  state.uiPrefs[key] = !state.uiPrefs[key];
  $(`#${id}`).setAttribute('aria-checked', String(state.uiPrefs[key]));
  applyUiPrefs(); saveUiPrefs();
  toast(`${key === 'contrast' ? 'High contrast' : 'Reduced motion'} ${state.uiPrefs[key] ? 'enabled' : 'disabled'}`, 'info', 1400);
}

let lastPreviewAt = 0;
function updateInspectorPreview(latexOverride) {
  if (!state.editor) return;
  const fmt = $('#inspector-format')?.value || 'latex';
  const pre = $('#inspector-preview'); if (!pre) return;
  const doc = state.editor.doc;
  if (!doc.children.length) { pre.textContent = 'Your equation preview appears here.'; return; }
  try {
    const text = translateEquation(fmt, doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(24) }));
    pre.textContent = text.length > 4000 ? text.slice(0, 4000) + '\n… (' + (text.length - 4000) + ' more characters)' : text;
  } catch (err) { pre.textContent = `Preview unavailable: ${err.message}`; }
}

async function previewTextFor(format) {
  const doc = state.editor.doc;
  const tdl = tdlTranslatorFor(format);
  if (tdl) return tdl.translator.translate(doc, { inline: doc.style === 'inline' });
  if (format === 'png') return await state.editor.exportPng(2, '#ffffff');
  if (format === 'pdf') return '% PDF export opens the print dialog in the app.';
  if (format === 'docx' || format === 'pptx') return `Binary Office package (${format.toUpperCase()}) with Formularly's own embedded equation objects, vector pictures and lossless equation data.`;
  return translateEquation(format, doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(28) }));
}

async function copyFormat(format) {
  try {
    const tdl = tdlTranslatorFor(format);
    if (tdl) { await copyText(tdl.translator.translate(state.editor.doc, { inline: state.editor.doc.style === 'inline' }), `${tdl.name} copied`); return; }
    if (format === 'png') {
      const dataUrl = await state.editor.exportPng(2, '#ffffff');
      const blob = await (await fetch(dataUrl)).blob();
      if (navigator.clipboard?.write && window.ClipboardItem) {
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
        toast('PNG copied to clipboard', 'success'); return;
      }
      openModal('PNG image', `<p>Clipboard image write is not supported by this browser. Download the PNG instead.</p><div style="text-align:center"><img src="${dataUrl}" style="max-width:100%;border:1px solid var(--border);border-radius:10px;background:white;padding:12px"></div>`, `<button class="btn primary" id="dl-png-modal">Download PNG</button>`);
      $('#dl-png-modal').onclick = async () => { const blob = await (await fetch(dataUrl)).blob(); downloadBlob(safeFilename(downloadTitle(), 'png'), blob, 'image/png'); closeModal(); };
      return;
    }
    if (format === 'docx' || format === 'pptx' || format === 'pdf') { downloadFormat(format); return; }
    await copyText(translateEquation(format, state.editor.doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(28) })), `${translatorMeta(format)?.name || format} copied`);
  } catch (err) { toast(`Copy failed: ${err.message}`, 'error'); }
}

async function downloadFormat(format) {
  try {
    const tdl = tdlTranslatorFor(format);
    if (tdl) {
      const text = tdl.translator.translate(state.editor.doc, { inline: state.editor.doc.style === 'inline' });
      downloadBlob(safeFilename(downloadTitle(), 'txt'), text, 'text/plain; charset=utf-8');
      toast(`${tdl.name} downloaded`, 'success'); return;
    }
    if (format === 'docx' || format === 'pptx') return await downloadOffice(format);
    if (format === 'png') return await downloadPng();
    if (format === 'pdf') return printEquation();
    if (format === 'svg') {
      let svg = translateEquation('svg', state.editor.doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(32), color: '#111827' }));
      const embed = $('#export-embed-font') ? $('#export-embed-font').checked : state.uiPrefs.web?.embedFont !== false;
      if (embed) svg = await embedFontInSvg(svg);
      downloadBlob(safeFilename(downloadTitle(), 'svg'), svg, 'image/svg+xml'); toast('SVG downloaded', 'success'); return;
    }
    const meta = translatorMeta(format) || { ext: 'txt', mime: 'text/plain' };
    const data = translateEquation(format, state.editor.doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(28) }));
    downloadBlob(safeFilename(downloadTitle(), meta.ext), data, meta.mime);
    toast(`${meta.name || format} downloaded`, 'success');
  } catch (err) { toast(`Download failed: ${err.message}`, 'error', 3200); }
}

async function embedFontInSvg(svg) {
  try {
    if (svg.includes('data:font/ttf')) return svg;
    const buf = await (await fetch('./assets/fonts/STIXTwoMath-Regular.ttf')).arrayBuffer();
    let bin = ''; const bytes = new Uint8Array(buf); const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    const b64 = btoa(bin);
    const css = `@font-face{font-family:'STIX Two Math';src:url(data:font/ttf;base64,${b64}) format('truetype');}`;
    return svg.replace('<style>', `<style>${css}`).replace('<style></style>', `<style>${css}</style>`);
  } catch { return svg; }
}

async function downloadPng() {
  const web = F.normalizeWebPrefs(state.uiPrefs.web);
  const box = $('#export-transparent');
  const transparent = box ? !!box.checked : web.transparent;
  const dataUrl = await state.editor.exportPng(web.pngScale, transparent ? undefined : '#ffffff', { transparent });
  const blob = await (await fetch(dataUrl)).blob();
  downloadBlob(safeFilename(downloadTitle(), 'png'), blob, 'image/png');
  toast('PNG downloaded', 'success');
}

async function downloadOffice(kind) {
  toast(`Building ${kind.toUpperCase()} with Formularly's own equation object…`, 'info', 1800);
  try {
    const r = await fetch(`/api/export/${kind}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: downloadTitle(), latex: state.editor.getLatex(), ast: state.editor.doc, description: $('#alt-text').value || '', preferences: state.prefs, ...(state.prefs?.sizes ? { sizes: state.prefs.sizes } : {}), ...(state.prefs?.spacing ? { spacing: state.prefs.spacing } : {}) }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`);
    const blob = await r.blob();
    downloadBlob(safeFilename(downloadTitle(), kind), blob);
    toast(`${kind.toUpperCase()} downloaded — open it in Office to edit the equation`, 'success', 3600);
  } catch (err) {
    openModal(`Word / PowerPoint export unavailable`, `<div class="guide-section"><p>The local service is not reachable, so the editable <code>.${kind}</code> package could not be generated.</p><p>Start Formularly from a terminal:</p><pre class="code-preview">formularly serve --open</pre><p>Then click <b>${kind.toUpperCase()}</b> again. You can also create documents from the command line:</p><pre class="code-preview">formularly export --format ${kind} --latex "${esc(state.editor.getLatex())}" --out equation.${kind}</pre></div>`, `<button class="btn primary" data-close-modal>OK</button>`);
  }
}

function printEquation() {
  const win = window.open('', '_blank', 'width=900,height=700');
  if (!win) { toast('Allow pop-ups to print', 'error'); return; }
  const { svg } = renderMathSvg(state.editor.doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(36), editing: false, color: '#000000' }));
  win.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>${esc($('#doc-title').value || 'Equation')}</title><style>@font-face{font-family:'STIX Two Math';src:url('${location.origin}${location.pathname.replace(/[^/]*$/, '')}assets/fonts/STIXTwoMath-Regular.ttf') format('truetype')}body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;font-family:'STIX Two Math',serif;flex-direction:column;gap:24px;padding:40px;box-sizing:border-box}h1{font:600 16px system-ui;color:#444;margin:0}p{font:12px system-ui;color:#888;margin:0}svg{max-width:100%;height:auto}</style></head><body><h1>${esc($('#doc-title').value || 'Equation')}</h1>${svg}<p>${esc(state.editor.getLatex())}</p><script>window.onload=()=>setTimeout(()=>window.print(),350)<\/script></body></html>`);
  win.document.close();
}

async function describeCurrent() {
  const doc = state.editor.doc;
  const latex = state.editor.getLatex();
  if (!doc.children.length) { toast('Nothing to describe', 'info'); return; }
  let text = '';
  try {
    const res = await callTool('equation_to_natural_language', { latex, ast: doc });
    text = res.natural_language || res.description || res.text || (typeof res === 'string' ? res : '');
  } catch { /* fallback */ }
  if (!text) text = localDescribe(doc, latex);
  $('#alt-text').value = text;
  saveDraftDebounced();
  toast('Description generated', 'success', 1500);
}

function localDescribe(doc, latex) {
  try {
    const described = latexToNaturalLanguage(doc, latex ? { latex } : {});
    if (described.ok && described.natural_language) return described.natural_language;
  } catch { /* fall back to the plain-text rendering */ }
  const plain = toUnicodeMath(doc) || A.toPlainText(doc);
  return `The equation ${plain || latex}.`;
}

function speakEquation() {
  const text = $('#alt-text').value.trim() || localDescribe(state.editor.doc, state.editor.getLatex());
  if (!('speechSynthesis' in window)) { toast('Speech synthesis is not supported in this browser', 'error'); return; }
  try {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.rate = 0.95; u.pitch = 1;
    speechSynthesis.speak(u);
    toast('Reading equation aloud…', 'info', 1600);
  } catch (e) { toast('Could not start speech synthesis', 'error'); }
}

function startVoiceInput() {
  const caps = detectVoiceCapabilities(window);
  let listener = null;
  let recorder = null;
  let recorderStream = null;
  let recorderChunks = [];
  let closed = false;

  const status = (message, kind = 'info') => {
    const el = $('#voice-status');
    if (!el) return;
    el.textContent = message;
    el.dataset.kind = kind;
  };
  const input = () => $('#voice-phrase');

  const exampleButtons = VOICE_EXAMPLES
    .map(phrase => `<button type="button" class="small-btn voice-example" data-phrase="${esc(phrase)}">${esc(phrase)}</button>`)
    .join('');
  const html = `
    <div class="voice-dialog">
      <p id="voice-status" class="voice-status" role="status" aria-live="polite">${esc(voiceAvailabilityMessage(caps))}</p>
      <div class="voice-row">
        <button class="btn primary" id="voice-listen" type="button" ${caps.recognition ? '' : 'hidden'}><svg><use href="#i-mic"/></svg>Start listening</button>
        <span class="fineprint" id="voice-listen-note">${caps.recognition ? 'Uses the browser speech service (Chrome/Edge/Safari).' : 'Typing works everywhere; no microphone is needed.'}</span>
      </div>
      <div class="form-block">
        <label class="field-label" for="voice-phrase">Spoken phrase</label>
        <input id="voice-phrase" type="text" autocomplete="off" spellcheck="false" placeholder="the integral of x squared from 0 to 1" aria-describedby="voice-help">
        <p id="voice-help" class="fineprint">Speak or type a phrase. It is converted to LaTeX and inserted at the cursor.</p>
      </div>
      <div id="voice-preview" class="voice-preview" aria-live="polite"></div>
      <div class="voice-examples" aria-label="Example phrases">${exampleButtons}</div>
      <div class="voice-audio">
        <label class="field-label" for="voice-audio-file">Audio recording or file</label>
        <div class="row-btns">
          <input id="voice-audio-file" type="file" accept="audio/*,video/webm" aria-describedby="voice-audio-status">
          <button class="btn secondary" id="voice-record" type="button" ${caps.recording ? '' : 'hidden'}><svg><use href="#i-mic"/></svg><span>Record audio</span></button>
        </div>
        <p id="voice-audio-status" class="fineprint">${caps.recording ? 'Recorded or chosen audio is sent to the local service for transcription when a speech engine is configured.' : 'Audio recording is not available in this browser; typing the phrase above still works.'}</p>
      </div>
    </div>`;
  const footer = '<button class="btn secondary" data-close-modal type="button">Cancel</button><button class="btn primary" id="voice-insert" type="button">Insert equation</button>';

  function updatePreview() {
    const el = $('#voice-preview');
    const field = input();
    if (!el || !field) return;
    const phrase = field.value.trim();
    if (!phrase) { el.innerHTML = ''; return; }
    // A phrase is there now: drop a "type a phrase first" note from before.
    const note = $('#voice-status');
    if (note && note.dataset.kind === 'error') status(voiceAvailabilityMessage(caps), 'info');
    const parsed = spokenMathToLatex(phrase);
    el.innerHTML = parsed.ok
      ? `<span class="fineprint">LaTeX preview</span> <code class="voice-latex">${esc(parsed.latex)}</code>`
      : '<span class="fineprint">No equation recognised yet — try an example below.</span>';
  }

  async function resolveLatex(phrase) {
    const local = naturalLanguageToLatex(phrase);
    if (local && local.ok && local.latex) return local.latex;
    if (state.serverOnline) {
      try {
        const res = await callTool('natural_language_to_equation', { text: phrase });
        const remote = res && (res.latex || res.result_latex);
        if (remote) return remote;
      } catch { /* use the local parser */ }
    }
    return spokenMathToLatex(phrase).latex;
  }

  async function insertPhrase(phrase) {
    const text = String(phrase ?? '').trim();
    if (!text) { status('Type or say a phrase first.', 'error'); input()?.focus(); return false; }
    const latex = await resolveLatex(text);
    if (!latex) { status('Could not turn that phrase into an equation. Try an example below.', 'error'); input()?.focus(); return false; }
    try {
      state.editor.insertNodes(parseLatex(latex).doc.children);
      toast('Voice input inserted', 'success');
      closeModal();
      state.editor.focus();
      return true;
    } catch (err) {
      status(`The phrase produced LaTeX that could not be inserted: ${err.message || latex}`, 'error');
      return false;
    }
  }

  async function handleAudio(blob, filename) {
    status('Transcribing audio…', 'info');
    const res = await transcribeAudioBlob(blob, { filename });
    if (closed) return;
    if (!res.ok) {
      status(res.error || 'Audio transcription failed. Type the phrase below instead.', 'warning');
      input()?.focus();
      return;
    }
    const field = input();
    if (field) field.value = res.text;
    updatePreview();
    status(`Transcribed with ${res.provider || 'the configured engine'}: “${res.text}”`, 'success');
    await insertPhrase(res.text);
  }

  function updateListenButton(listening) {
    const btn = $('#voice-listen');
    if (!btn) return;
    btn.innerHTML = listening
      ? '<svg><use href="#i-mic"/></svg>Stop listening'
      : '<svg><use href="#i-mic"/></svg>Start listening';
  }

  function cleanup() {
    closed = true;
    try { listener?.abort(); } catch { /* */ }
    listener = null;
    try { if (recorder && recorder.state !== 'inactive') recorder.stop(); } catch { /* */ }
    recorder = null;
    try { recorderStream?.getTracks?.().forEach(track => track.stop()); } catch { /* */ }
    recorderStream = null;
  }

  openModal('Voice input', html, footer, { onClose: cleanup });

  const field = input();
  field.addEventListener('input', updatePreview);
  field.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); insertPhrase(field.value); } });
  $$('.voice-example').forEach(btn => btn.addEventListener('click', () => {
    field.value = btn.dataset.phrase || '';
    updatePreview();
    field.focus();
  }));
  $('#voice-insert').addEventListener('click', () => insertPhrase(field.value));
  $('#voice-listen')?.addEventListener('click', () => {
    if (listener) {
      try { listener.stop(); } catch { /* */ }
      listener = null;
      updateListenButton(false);
      status(voiceAvailabilityMessage(caps), 'info');
      return;
    }
    if (!caps.recognitionCtor) return;
    listener = createVoiceListener(caps.recognitionCtor, {
      lang: navigator.language || 'en-US',
      onStart: () => {
        updateListenButton(true);
        status('Listening… say e.g. “the integral of x squared from zero to one”.', 'info');
      },
      onResult: ({ transcript, isFinal }) => {
        if (!transcript) return;
        field.value = transcript;
        updatePreview();
        if (isFinal) {
          const active = listener;
          listener = null;
          updateListenButton(false);
          try { active?.abort(); } catch { /* */ }
          insertPhrase(transcript);
        }
      },
      onError: code => {
        listener = null;
        updateListenButton(false);
        status(friendlyRecognitionError(code), 'warning');
        field.focus();
      },
      onEnd: () => {
        listener = null;
        updateListenButton(false);
      },
    });
    if (listener) {
      status('Starting the microphone…', 'info');
      listener.start();
    } else {
      status(friendlyRecognitionError('start-failed'), 'warning');
      field.focus();
    }
  });
  $('#voice-audio-file')?.addEventListener('change', e => {
    const file = e.target.files && e.target.files[0];
    if (file) handleAudio(file, file.name);
  });
  $('#voice-record')?.addEventListener('click', async () => {
    if (recorder && recorder.state !== 'inactive') {
      try { recorder.stop(); } catch { /* */ }
      return;
    }
    if (!caps.recording) return;
    try {
      recorderStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      recorderChunks = [];
      const activeRecorder = new caps.mediaRecorderCtor(recorderStream);
      recorder = activeRecorder;
      activeRecorder.ondataavailable = ev => { if (ev.data && ev.data.size) recorderChunks.push(ev.data); };
      activeRecorder.onstop = () => {
        const blob = new Blob(recorderChunks, { type: activeRecorder.mimeType || 'audio/webm' });
        try { recorderStream?.getTracks?.().forEach(track => track.stop()); } catch { /* */ }
        recorderStream = null;
        recorder = null;
        const btn = $('#voice-record');
        if (btn) btn.innerHTML = '<svg><use href="#i-mic"/></svg><span>Record audio</span>';
        if (blob.size) handleAudio(blob, 'voice-recording.webm');
      };
      activeRecorder.onerror = () => {
        status('Audio recording failed. Type the phrase below instead.', 'warning');
        field.focus();
      };
      activeRecorder.start();
      const btn = $('#voice-record');
      if (btn) btn.innerHTML = '<svg><use href="#i-mic"/></svg><span>Stop recording</span>';
      status('Recording… press Stop recording when finished.', 'info');
    } catch (err) {
      status('Microphone access is unavailable. Allow the microphone or type the phrase below.', 'warning');
      field.focus();
    }
  });
  requestAnimationFrame(() => {
    if (closed) return;
    (caps.recognition ? $('#voice-listen') : field)?.focus();
  });
}

// ---------------------------------------------------------------------------
// Modals
// ---------------------------------------------------------------------------
let modalOpener = null;
let shortcutSettingsController = null;
let modalCleanup = null;
function openModal(title, html, footer = '', opts = {}) {
  const previousCleanup = modalCleanup;
  modalCleanup = typeof opts.onClose === 'function' ? opts.onClose : null;
  if (previousCleanup) { try { previousCleanup(); } catch { /* */ } }
  modalOpener = document.activeElement;
  $('#modal-title').textContent = title;
  $('#modal-body').innerHTML = html;
  $('#modal-footer').innerHTML = footer || '';
  $('.modal').classList.toggle('wide', !!opts.wide);
  $('#modal-backdrop').hidden = false;
  requestAnimationFrame(() => { const first = $('#modal-body input, #modal-body select, #modal-body button, #modal-footer button'); (first || $('#modal-close')).focus(); });
}
function closeModal() {
  shortcutSettingsController?.destroy?.();
  shortcutSettingsController = null;
  const cleanup = modalCleanup;
  modalCleanup = null;
  try { cleanup?.(); } catch { /* */ }
  $('#modal-backdrop').hidden = true;
  $('#modal-body').innerHTML = ''; $('#modal-footer').innerHTML = '';
  modalOpener?.focus?.();
}
function initModals() {
  $('#modal-close').addEventListener('click', closeModal);
  $('#modal-backdrop').addEventListener('click', e => { if (e.target.id === 'modal-backdrop') closeModal(); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('#modal-backdrop').hidden) { closeModal(); return; }
    if (e.key === 'Tab' && !$('#modal-backdrop').hidden) {
      const focusables = $$('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]', $('.modal')).filter(el => el.offsetParent !== null);
      if (!focusables.length) return;
      const first = focusables[0], last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  document.addEventListener('click', e => { if (e.target.closest('[data-close-modal]')) closeModal(); });
}

function openExportModal() {
  const tpl = $('#tpl-export').content.cloneNode(true);
  openModal('Export equation', '', '', { wide: true });
  const body = $('#modal-body'); body.innerHTML = ''; body.appendChild(tpl);
  const sel = $('#export-format', body);
  sel.innerHTML = TRANSLATOR_GROUPS.map(g => `<optgroup label="${esc(g)}">${TRANSLATORS.filter(t => t.group === g).map(t => `<option value="${t.id}">${esc(t.name)} (${t.ext})</option>`).join('')}</optgroup>`).join('');
  sel.value = 'latex';
  if (state.tdlTranslators.length) {
    const group = document.createElement('optgroup'); group.label = 'User translators';
    for (const item of state.tdlTranslators) { const opt = document.createElement('option'); opt.value = item.id; opt.textContent = `${item.name} (.tdl)`; group.appendChild(opt); }
    sel.appendChild(group);
  }
  const tdlInput = $('#export-tdl-files', body);
  if (tdlInput) tdlInput.addEventListener('change', async () => {
    const chosen = [...(tdlInput.files || [])];
    if (!chosen.length) return;
    const files = new Map();
    for (const file of chosen) { const text = await file.text(); files.set(file.name, text); if (file.webkitRelativePath) files.set(file.webkitRelativePath, text); }
    const included = new Set();
    for (const source of files.values()) for (const match of source.matchAll(/^\s*include\s+"([^"]+)"/gm)) included.add(match[1]);
    const added = [];
    for (const file of chosen) {
      if (!file.name.toLowerCase().endsWith('.tdl') || included.has(file.name)) continue;
      try {
        const document = parseTDL(files.get(file.name), { filename: file.name, files });
        if (!document.rules.size) continue;
        const item = { id: `tdl-${state.tdlTranslators.length + 1}`, name: document.header?.title || file.name, filename: file.name, translator: createTDLTranslator(document, { filename: file.name }) };
        state.tdlTranslators.push(item); added.push(item);
      } catch (err) { toast(`${file.name}: ${err.message}`, 'error', 3600); }
    }
    if (!added.length) { toast('No usable output translator found in the selected files', 'error'); return; }
    let group = $('#export-format optgroup[label="User translators"]', body);
    if (!group) { group = document.createElement('optgroup'); group.label = 'User translators'; sel.appendChild(group); }
    for (const item of added) { const opt = document.createElement('option'); opt.value = item.id; opt.textContent = `${item.name} (.tdl)`; group.appendChild(opt); }
    sel.value = added[added.length - 1].id;
    await refresh();
    toast(`Loaded ${added.length} translator${added.length === 1 ? '' : 's'}`, 'success');
  });
  const refresh = async () => {
    const fmt = sel.value;
    const meta = translatorMeta(fmt);
    $('#export-embed-font', body).closest('label').style.display = fmt === 'svg' ? '' : 'none';
    $('#export-transparent', body).closest('label').style.display = fmt === 'png' ? '' : 'none';
    $('#export-include-meta', body).closest('label').style.display = ['svg', 'html', 'html-svg', 'docx', 'pptx'].includes(fmt) ? '' : 'none';
    const code = $('#export-code', body), prev = $('#export-preview', body);
    try {
      const text = await previewTextFor(fmt);
      code.textContent = text.length > 5000 ? text.slice(0, 5000) + `\n… (${text.length} chars)` : text;
      if (fmt === 'svg') prev.innerHTML = renderMathSvg(state.editor.doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(30), editing: false, color: 'currentColor' })).svg;
      else if (fmt === 'png') { const transparent = $('#export-transparent', body).checked; const url = await state.editor.exportPng(2, transparent ? undefined : '#ffffff', { transparent }); prev.innerHTML = `<img src="${url}" alt="PNG preview" style="background:${transparent ? 'repeating-conic-gradient(#ccc 0% 25%, #fff 0% 50%) 50% / 16px 16px' : 'transparent'}">`; }
      else if (['docx', 'pptx', 'pdf'].includes(fmt)) prev.innerHTML = renderMathSvg(state.editor.doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(32), editing: false, color: 'currentColor' })).svg;
      else prev.innerHTML = renderMathSvg(state.editor.doc, equationLayoutOptions({ fontSize: equationPreviewFontPx(32), editing: false, color: 'currentColor' })).svg;
      $$('svg', prev).forEach(s => s.removeAttribute('width'));
    } catch (err) { code.textContent = `Preview error: ${err.message}`; prev.innerHTML = ''; }
  };
  sel.addEventListener('change', refresh);
  $('#export-transparent', body).addEventListener('change', refresh);
  refresh();
  $('#export-download', body).addEventListener('click', () => downloadFormat(sel.value));
  $('#export-copy', body).addEventListener('click', () => copyFormat(sel.value));
}

function openPrefsModal() {
  const families = ['STIX Two Math', 'Latin Modern Math'];
  const html = `<div class="pref-grid">
    <div class="form-block"><label for="pref-theme">Theme</label><select id="pref-theme" class="select full"><option value="light">Light</option><option value="dark">Dark</option></select></div>
    <div class="form-block"><label for="pref-preset">EQP preset</label><select id="pref-preset" class="select full"><option value="">Custom / current</option>${PRESET_NAMES.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join('')}</select></div>
    <div class="form-block"><label for="pref-size">Base equation size (<span id="pref-size-val">${state.uiPrefs.baseFontSize || 32}px</span>)</label><input id="pref-size" type="range" min="20" max="64" step="2" value="${state.uiPrefs.baseFontSize || 32}"></div>
    <div class="form-block"><label for="pref-mathfont">Math font</label><select id="pref-mathfont" class="select full">${families.map(f => `<option value="${f}" ${f === state.uiPrefs.fontFamily ? 'selected' : ''}>${f}</option>`).join('')}</select></div>
    <div class="pref-row full"><span id="pref-auto-history-label">Automatic equation history</span><button class="switch" id="pref-auto-history" role="switch" aria-checked="${state.uiPrefs.autoHistory !== false}" aria-labelledby="pref-auto-history-label"><span></span></button></div>
    <div class="pref-row full"><span id="pref-live-preview-label">Live preview in inspector</span><button class="switch" id="pref-live-preview" role="switch" aria-checked="${state.uiPrefs.livePreview !== false}" aria-labelledby="pref-live-preview-label"><span></span></button></div>
    <div class="pref-row full"><span id="pref-contrast-label">High contrast mode</span><button class="switch" id="pref-contrast" role="switch" aria-checked="${!!state.uiPrefs.contrast}" aria-labelledby="pref-contrast-label"><span></span></button></div>
    <div class="pref-row full"><span id="pref-motion-label">Reduce motion</span><button class="switch" id="pref-motion" role="switch" aria-checked="${!!state.uiPrefs.reduceMotion}" aria-labelledby="pref-motion-label"><span></span></button></div>
    <div class="pref-row full"><span>Keyboard shortcuts</span><button class="small-btn" id="pref-shortcuts">Customize…</button></div>
    <div class="full"><label class="field-label">Preferences file (.eqp)</label><div class="row-btns"><button class="small-btn" id="pref-export-eqp">Download current .eqp</button><label class="small-btn" style="cursor:pointer">Import .eqp<input type="file" id="pref-import-eqp" accept=".eqp" hidden></label></div></div>
  </div>`;
  openModal('Preferences', html, `<button class="btn secondary" data-close-modal>Close</button><button class="btn primary" id="pref-apply">Apply</button>`);
  $('#pref-theme').value = state.uiPrefs.theme;
  $('#pref-size').addEventListener('input', e => { $('#pref-size-val').textContent = e.target.value + 'px'; });
  const bindSwitch = (id, key) => { const el = $(`#${id}`); el.addEventListener('click', () => { const v = el.getAttribute('aria-checked') !== 'true'; el.setAttribute('aria-checked', String(v)); state.uiPrefs[key] = v; }); };
  bindSwitch('pref-auto-history', 'autoHistory'); bindSwitch('pref-live-preview', 'livePreview'); bindSwitch('pref-contrast', 'contrast'); bindSwitch('pref-motion', 'reduceMotion');
  $('#pref-shortcuts').addEventListener('click', () => { closeModal(); openShortcutsModal(); });
  $('#pref-import-eqp').addEventListener('change', async e => {
    const f = e.target.files?.[0]; if (!f) return;
    state.prefs = mergeEqp(state.prefs, parseEqp(await f.text()));
    applyPresetToEditor(state.prefs); toast('EQP preferences imported', 'success');
  });
  $('#pref-export-eqp').addEventListener('click', () => downloadBlob(safeFilename(state.prefs.name || 'custom', 'eqp'), serializeEqp(state.prefs), 'text/plain'));
  $('#pref-preset').addEventListener('change', async e => {
    if (!e.target.value) return;
    try {
      const r = await fetch(`/presets/${encodeURIComponent(e.target.value + '.eqp')}`);
      if (!r.ok) throw new Error('HTTP ' + r.status);
      state.prefs = mergeEqp(DEFAULT_EQP, parseEqp(await r.text()));
      applyPresetToEditor(state.prefs); toast(`Preset “${e.target.value}” applied`, 'success');
    } catch { toast('Preset files are served by the local server', 'info'); }
  });
  $('#pref-apply').addEventListener('click', () => {
    state.uiPrefs.theme = $('#pref-theme').value;
    state.uiPrefs.baseFontSize = +$('#pref-size').value;
    state.uiPrefs.fontFamily = $('#pref-mathfont').value;
    applyUiPrefs(); saveUiPrefs(); closeModal(); toast('Preferences applied', 'success');
  });
}

function applyPresetToEditor(prefs) {
  const pt = F.fullSizePt(prefs);
  state.uiPrefs.baseFontSize = Math.max(22, Math.min(64, Math.round(pt * 2.4)));
  if (state.objectSession) state.objectSession.setStyle({ fontSize: pt });
  applyUiPrefs(); saveUiPrefs();
}

function openHelpModal() {
  const html = `<div class="guide-section">
    <h3>Start editing</h3>
    <p>Type directly in the equation canvas. Use the <b>template palette</b> on the left or toolbar buttons to insert structures. Press <kbd>Tab</kbd> to jump between slots, and click any part of the equation to place the caret. The <b>Live LaTeX</b> box stays in sync both ways.</p>
    <h3>Quick formulas</h3>
    <div class="formula-list">${[['Fraction', '\\frac{a}{b}'], ['Root', '\\sqrt[n]{x}'], ['Sum', '\\sum_{k=1}^{n} a_k'], ['Integral', '\\int_a^b f(x)\\,dx'], ['Matrix', '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}'], ['Cases', '\\begin{cases} x & x\\ge 0 \\\\ -x & x<0 \\end{cases}'], ['Chemistry', '\\ce{2H2 + O2 -> 2H2O}'], ['Labeled arrow', '\\xrightarrow[below]{above}']].map(([n, t]) => `<button type="button" class="formula-item" data-help-insert="${esc(t)}"><b>${n}</b><code>${esc(t)}</code></button>`).join('')}</div>
    <h3>Calculator commands</h3>
    <p>Type these in the Calculator entry: <code>partfrac(1/(x^2-1), x)</code> splits a rational expression into partial fractions (also <code>apart(...)</code>, <code>partial_fraction(...)</code> and <code>partial_fractions(...)</code>); <code>simplify(expr)</code>, <code>expand(expr)</code> and <code>factor(expr)</code> rewrite expressions; <code>solve(eq, x)</code>, <code>diff(expr, x)</code>, <code>integrate(expr, x)</code>, <code>limit(expr, x, a)</code> and <code>series(expr, x, a, n)</code> handle equations and calculus. The Calculus keypad tab has a button for each command.</p>
    <h3>Word &amp; PowerPoint round-trip</h3>
    <p>Inserted equations are Formularly's own embedded objects: a vector picture for display and printing plus the lossless equation data, so they reopen for editing in Formularly. The Word add-in (in <code>office/word-addin/</code>) exposes ribbon buttons to insert and edit equations; PowerPoint embeds the same objects as floating frames. Generated <code>.docx</code>/<code>.pptx</code> files can be edited again days later. Documents downloaded from the internet open in Word's Protected View, where Word does not start embedded-object servers; click <b>Enable Editing</b> first, then double-click the equation.</p>
    <h3>Handwriting &amp; voice</h3>
    <p>Draw symbols in the Handwriting panel (offline recognizer), or open the <b>Voice</b> toolbar dialog. Chromium-based browsers and Safari can listen with the Web Speech API; every browser can type a spoken phrase, and Firefox or Linux can record or choose an audio file when a speech engine is configured on the local service.</p>
    <h3>Presentation mode</h3>
    <p>After a solve, choose <b>Present steps</b> (or press <kbd>Alt</kbd>+<kbd>P</kbd>) to open a full-screen walkthrough. Advance with <kbd>→</kbd>/<kbd>Space</kbd>, play automatically with <kbd>P</kbd>, and add a note to any step in the notes box; notes are saved in this browser and can be shown or hidden with <kbd>A</kbd>.</p>
  </div>`;
  openModal('Help & quick reference', html, `<button class="btn secondary" id="help-shortcuts">Keyboard shortcuts</button><button class="btn primary" data-close-modal>Got it</button>`, { wide: true });
  $('#help-shortcuts').onclick = openShortcutsModal;
  $$('[data-help-insert]').forEach(el => el.addEventListener('click', () => { state.editor.insertNodes(parseLatex(el.dataset.helpInsert).doc.children); closeModal(); state.editor.focus(); }));
}

function openShortcutsModal() {
  if (!state.shortcutStore) return;
  openModal('Keyboard shortcuts', '', `<button class="btn primary" data-close-modal>Close</button>`, { wide: true });
  shortcutSettingsController?.destroy?.();
  shortcutSettingsController = mountShortcutSettings($('#modal-body'), state.shortcutStore, { document });
}

function openOfficeGuide() {
  const html = `<div class="guide-section">
    <h3>1 · Word &amp; PowerPoint add-ins (Office.js)</h3>
    <p>Manifests and task panes are in <code>office/word-addin/</code> and <code>office/powerpoint-addin/</code>. Serve the app over HTTPS, then sideload the manifest:</p>
    <pre class="code-preview">formularly serve --https --port 8443
# Word: Insert → Get Add-ins → My Add-ins → Upload My Add-in → office/word-addin/manifest.xml
# PowerPoint: same, using office/powerpoint-addin/manifest.xml</pre>
    <p>In Word, use <b>Insert Equation</b> or place the cursor in an existing equation and click <b>Edit Equation</b>. Every equation is an embedded <code>Formularly.Equation</code> OLE object with a vector picture and the stored AST in its payload, mirrored in the package's <code>customXml</code> store; no Word equation markup and no content control is written.</p>
    <h3>2 · Document round-trip (.docx / .pptx)</h3>
    <p>Click <b>Export → Microsoft Word (.docx)</b> or use the CLI. Generated packages are valid OOXML ZIP archives with embedded Formularly equations (<code>word/embeddings/eqe_*.bin</code> and <code>word/media/eqe_*.emf</code>), custom XML (<code>customXml/item2.xml</code>), and numbered equations with <code>SEQ</code> fields and bookmarks.</p>
    <pre class="code-preview">formularly export --format docx --title "Quadratic formula" --latex "x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}" --out quadratic.docx
formularly inspect quadratic.docx</pre>
    <h3>3 · Google Docs &amp; LibreOffice</h3>
    <p>Google Workspace add-on sources live in <code>integrations/google-docs/</code> (Apps Script sidebar using inline images + document properties for round-trip JSON). LibreOffice UNO extension sources live in <code>integrations/libreoffice/</code>.</p>
    <h3>4 · Desktop &amp; offline</h3>
    <p>The web app is installable as a PWA and ships with the native desktop shell (<code>formularly-desktop</code>). Everything except the optional handwriting/voice providers works offline.</p>
  </div>`;
  openModal('Word, PowerPoint & desktop integration', html, `<button class="btn secondary" id="guide-copy-cli">Copy CLI command</button><button class="btn primary" data-close-modal>Close</button>`, { wide: true });
  $('#guide-copy-cli').onclick = () => copyText(`formularly export --format docx --title "${$('#doc-title').value}" --latex "${state.editor.getLatex()}" --out equation.docx`, 'CLI command copied');
}

function openPluginsModal() {
  const all = window.EquationEditor?.plugins || [];
  const rows = all.map(p => {
    const permissions = p.permissions || p.manifest?.permissions || [];
    const kind = p.sandboxed ? 'Sandboxed' : (p.kind === 'json' ? 'Data only' : 'Built-in');
    return `<div class="plugin-item"><div><strong>${esc(p.manifest?.name || p.name || 'Plugin')}</strong><span>${esc(p.manifest?.version || p.version || '1.0')} · ${esc(p.manifest?.description || p.description || '')}</span><span class="plugin-meta">${esc(kind)}${permissions.length ? ' · ' + esc(permissions.join(', ')) : ''}</span></div><span class="badge green">${esc(p.sandboxed ? 'Sandboxed' : 'Loaded')}</span></div>`;
  }).join('');
  const html = `<div class="guide-section"><p>Plugins can add templates, symbol packs and equations through <code>window.EquationEditor.registerPlugin(...)</code>. Plugins loaded by URL run in an isolated sandbox with only the permissions listed in their manifest.</p></div>
    <div class="plugin-list">${rows || `<div class="empty-state">No plugins loaded yet.</div>`}</div>
    <div class="share-room" style="margin-top:12px"><input id="plugin-url" type="text" placeholder="./plugins/physics-pack.js or https://…"><button class="btn secondary" id="plugin-load">Load plugin</button></div>
    <p class="fineprint">Bundled example: <code>./plugins/physics-pack.js</code> adds physics constants and templates. URL plugins are fetched, shown with their requested permissions, and run once in a sandbox to register their templates and symbols. See <code>docs/PLUGINS.md</code>.</p>`;
  openModal('Plugins', html, `<button class="btn primary" data-close-modal>Close</button>`, { wide: false });
  $('#plugin-load').onclick = async () => {
    const url = $('#plugin-url').value.trim(); if (!url) return;
    const button = $('#plugin-load');
    if (button) { button.disabled = true; button.textContent = 'Loading…'; }
    try {
      await state.pluginHost.loadFromUrl(url);
      closeModal();
    } catch (error) {
      if (error?.code !== 'E_DENIED') toast('Plugin failed: ' + (error?.message || error), 'error', 3600);
      if (button) { button.disabled = false; button.textContent = 'Load plugin'; }
    }
  };
}

function requestPluginApproval(info) {
  return new Promise(resolve => {
    let settled = false;
    const finish = ok => { if (settled) return; settled = true; resolve(ok); };
    const permissions = describePermissions(info.permissions).map(p => `<li><code>${esc(p.id)}</code><span>${esc(p.description)}</span></li>`).join('');
    const name = info.manifest?.name || 'Plugin';
    const version = info.manifest?.version ? ' ' + info.manifest.version : '';
    const author = info.manifest?.author ? ' by ' + info.manifest.author : '';
    const html = `<div class="guide-section"><p><strong>${esc(name)}</strong>${esc(version)}${esc(author)} from <code>${esc(info.sourceUrl)}</code> asks for these permissions:</p>
      <ul class="plugin-permissions">${permissions || '<li>No permissions requested</li>'}</ul>
      <p class="fineprint">Sandboxed plugins run in an isolated worker without access to the page, cookies or browser storage. Network access and document edits are limited to the permissions above.</p></div>`;
    openModal('Load plugin?', html, `<button class="btn secondary" id="plugin-cancel">Cancel</button><button class="btn primary" id="plugin-approve">Load plugin</button>`, { onClose: () => finish(false) });
    $('#plugin-approve').onclick = () => { finish(true); closeModal(); };
    $('#plugin-cancel').onclick = () => { finish(false); closeModal(); };
  });
}

function openShareModal() {
  const roomId = state.room || Math.random().toString(36).slice(2, 8) + '-' + Math.random().toString(36).slice(2, 6);
  const token = state.collabToken || '';
  const url = `${location.origin}${location.pathname}?room=${encodeURIComponent(roomId)}${token ? `&token=${encodeURIComponent(token)}` : ''}`;
  const connected = !!state.collab?.connected;
  const role = connected ? state.collab.role : 'not connected';
  const locked = (state.collabPermissions?.mode === 'restricted');
  const roomOwner = connected && state.collab.role === 'owner';
  const peers = state.collabPeers || [];
  const peerChips = peers.length
    ? peers.map(p => `<span class="presence-chip"><span class="presence-dot" style="background:${esc(p.color || '#2563eb')}"></span>${esc(p.name || 'Guest')}</span>`).join('')
    : '<span class="fineprint">No other participants yet.</span>';
  const permissionRow = roomOwner
    ? `<div class="row-btns" style="margin-top:8px"><button class="btn secondary" id="share-lock">${locked ? 'Unlock room' : 'Lock room (invite only)'}</button><button class="btn secondary" id="share-viewer-link">Copy viewer link</button></div>`
    : '';
  const html = `<div class="guide-section"><p>Share this room link with collaborators. Edits merge live through the local server (SSE); in static mode, tabs in the same browser sync through BroadcastChannel. Simultaneous edits in different places are kept, and each peer sees the others' cursors.</p>
    <div class="share-room"><input id="share-url" readonly value="${esc(url)}"><button class="btn primary" id="share-copy">Copy link</button></div>
    <div class="row-btns"><button class="btn secondary" id="share-start">Start live session</button><button class="btn secondary" id="share-leave" ${connected ? '' : 'disabled'}>Stop sharing</button></div>
    <p class="fineprint" id="share-status">${connected ? `Connected to room ${esc(roomId)} as ${esc(role)}` : 'Not connected yet.'}</p>
    <div class="presence-row" aria-label="Participants">${peerChips}</div>
    <p class="fineprint">Role: <strong>${esc(role)}</strong> · Room mode: <strong>${locked ? 'locked' : 'open'}</strong></p>
    ${permissionRow}
    <p class="fineprint">Tip: anyone with the link can also open the equation via the URL fragment if the server is not running.</p></div>`;
  openModal('Collaborate', html, `<button class="btn secondary" data-close-modal>Close</button>`);
  $('#share-copy').onclick = () => copyText($('#share-url').value, 'Room link copied');
  $('#share-start').onclick = () => startCollab(roomId);
  $('#share-leave').onclick = () => stopCollab();
  if (roomOwner) {
    $('#share-lock').onclick = async () => {
      const res = await state.collab?.setPermissions({ mode: locked ? 'open' : 'restricted' });
      if (res && res.ok !== false) { toast(locked ? 'Room unlocked' : 'Room locked — use viewer and editor links', 'success'); openShareModal(); }
      else toast(res?.error || 'Could not update room permissions', 'error');
    };
    $('#share-viewer-link').onclick = async () => {
      const res = await state.collab?.setPermissions({ grant: { role: 'viewer' } });
      if (res && res.ok !== false && res.grantedToken) {
        const link = `${location.origin}${location.pathname}?room=${encodeURIComponent(roomId)}&token=${encodeURIComponent(res.grantedToken)}`;
        copyText(link, 'Viewer link copied');
        openShareModal();
      } else toast(res?.error || 'Could not create a viewer link', 'error');
    };
  }
}

// ---------------------------------------------------------------------------
// Collaboration (mergeable operations, presence cursors and room permissions)
// ---------------------------------------------------------------------------
function getCollabReplica() {
  if (state.collabReplica) return state.collabReplica;
  let id = null;
  try { id = sessionStorage.getItem('eqe.collab.replica'); } catch { /* storage disabled */ }
  if (!id) {
    id = makeReplicaId('u');
    try { sessionStorage.setItem('eqe.collab.replica', id); } catch { /* storage disabled */ }
  }
  state.collabReplica = id;
  return id;
}

function updateCollabStatus() {
  const el = $('#share-status');
  if (!el) return;
  if (!state.collab?.connected) { el.textContent = state.collab ? 'Connecting…' : 'Not connected yet.'; return; }
  const role = state.collab.role || state.collabRole || 'editor';
  const peers = state.collabPeers?.length || 0;
  const locked = (state.collabPermissions?.mode === 'restricted');
  el.textContent = `Connected to room ${state.room} as ${role} · ${peers} peer${peers === 1 ? '' : 's'} · ${locked ? 'locked' : 'open'}`;
}

const scheduleCollabSync = debounce(() => {
  const session = state.collab;
  if (!session?.connected) return;
  if (!session.canEdit) {
    state.editor?.setReadOnly?.(true);
    updateCollabStatus();
    return;
  }
  session.updateLocalDoc(state.editor.doc);
}, 220);

async function startCollab(roomId, opts = {}) {
  stopCollab();
  state.room = roomId;
  if (opts.token) state.collabToken = opts.token;
  const transport = state.serverOnline ? createHttpTransport() : createBroadcastTransport(roomId);
  const session = new CollabSession({
    room: roomId,
    replica: getCollabReplica(),
    name: opts.name || state.collabName || 'Guest',
    token: state.collabToken || opts.token || null,
    doc: state.editor?.doc,
    transport,
    getLocalDoc: () => state.editor?.doc,
    onDoc: doc => {
      if (!state.editor || !doc) return;
      const normalized = A.normalizeMath(doc);
      const cursor = A.clone(state.editor.cursor);
      state.editor.setDoc(normalized, { silent: true, cursor });
    },
    onPresence: peers => {
      state.collabPeers = peers || [];
      state.editor?.setPeers?.(state.collabPeers);
      updateCollabStatus();
    },
    onPermissions: permissions => {
      state.collabPermissions = permissions || { mode: 'open' };
      updateCollabStatus();
    },
    onStatus: status => {
      state.collabStatus = status;
      if (state.collab) {
        state.collabRole = state.collab.role;
        if (!state.collab.connected && status?.state === 'connecting') state.editor?.setReadOnly?.(true);
        else state.editor?.setReadOnly?.(state.collab.connected && !state.collab.canEdit);
      }
      updateCollabStatus();
    },
  });
  state.collab = session;
  state.editor?.setReadOnly?.(true);
  const res = await session.connect();
  if (!res || res.ok === false) {
    toast(`Could not join room: ${res?.error || 'access denied'}`, 'error', 3200);
    try { session.transport?.close?.(); } catch { /* ignore */ }
    state.collab = null; state.room = null; state.collabRole = null;
    state.editor?.setReadOnly?.(false);
    updateCollabStatus();
    return null;
  }
  state.collabRole = session.role;
  state.collabToken = session.token || state.collabToken;
  state.collabPermissions = session.permissions || { mode: 'open' };
  state.editor?.setReadOnly?.(!session.canEdit);
  updateCollabStatus();
  const s = $('#share-status');
  if (s) s.textContent = `Connected to room ${roomId} as ${session.role}`;
  const b = $('#share-leave'); if (b) b.disabled = false;
  toast(`Live session started: ${roomId}`, 'success');
  return session;
}

function stopCollab() {
  const session = state.collab;
  state.collab = null;
  state.room = null;
  state.collabRole = null;
  state.collabPeers = [];
  state.collabPermissions = { mode: 'open' };
  if (session) {
    try { session.disconnect(); } catch { /* ignore */ }
    try { session.transport?.close?.(); } catch { /* ignore */ }
  }
  state.editor?.setPeers?.([]);
  state.editor?.setReadOnly?.(false);
  updateCollabStatus();
}

// ---------------------------------------------------------------------------
// Plugins API
// ---------------------------------------------------------------------------
window.EquationEditor = window.EquationEditor || {};
window.EquationEditor.plugins = [];
window.EquationEditor.api = {
  get doc() { return state.editor?.doc; },
  get latex() { return state.editor?.getLatex(); },
  get classicToolbar() { return state.classicToolbar?.toolbar || null; },
  insertLatex(src) { state.editor?.insertNodes(parseLatex(src).doc.children); },
  insertTemplate(spec) { state.editor?.insertTemplate(spec); },
  mountClassicToolbar(host, options = {}) {
    return mountClassicToolbarForEditor(host, {
      editor: state.editor,
      symbolsData: state.symbols,
      storage: (() => { try { return window.localStorage; } catch { return null; } })(),
      onToast: toast,
      ...options,
    });
  },
  registerTemplate(spec) { addPluginTemplate(spec); },
  registerSymbol(sym) { state.symbols?.symbols?.push(sym); if (state.symbols) { state.symbols.count = state.symbols.symbols.length; } renderSymbolGrid(); },
  translate(format, doc) { return translateEquation(format, doc || state.editor.doc); },
  render(doc) { return renderMathSvg(doc || state.editor.doc, { fontSize: 24 }).svg; },
  openFocusWindow(tool, options) { return detachTool(tool, options); },
  focusTools: FOCUS_TOOLS.map(t => ({ id: t.id, label: t.label })),
  toast,
};

function pluginStorage() {
  try { return window.localStorage; } catch { return undefined; }
}

function rememberPlugin(id) {
  try {
    const saved = JSON.parse(localStorage.getItem('eqe.plugins') || '[]');
    if (!saved.includes(id)) { saved.push(id); localStorage.setItem('eqe.plugins', JSON.stringify(saved)); }
  } catch { /* storage unavailable */ }
}

function registerPluginRecord(record) {
  window.EquationEditor.plugins = window.EquationEditor.plugins.filter(p => (p.manifest?.id || p.id) !== record.manifest.id);
  window.EquationEditor.plugins.push(record);
  state.plugins = window.EquationEditor.plugins;
  rememberPlugin(record.manifest.id);
  pluginAnnouncer.announce(record.manifest);
}

window.EquationEditor.registerPlugin = function registerPlugin(plugin, options = {}) {
  const validation = validateManifest(plugin && plugin.manifest);
  if (!validation.ok) {
    toast('Plugin failed: ' + validation.errors.join('; '), 'error', 3200);
    return false;
  }
  const manifest = validation.manifest;
  if (window.EquationEditor.plugins.some(p => p.manifest?.id === manifest.id)) return false;
  const permissions = new Set(manifest.permissions);
  const record = { ...plugin, manifest, permissions: [...permissions], sandboxed: false, kind: 'module' };
  window.EquationEditor.plugins.push(record);
  state.plugins = window.EquationEditor.plugins;
  try { plugin.install?.(window.EquationEditor.api); } catch (e) { console.error('Plugin install failed', e); }
  if (permissions.has('templates')) {
    let added = false;
    for (const t of plugin.templates || []) { addPluginTemplate(t, { refresh: false }); added = true; }
    if (added) initTemplatePalette();
  } else if (plugin.templates?.length) toast('Plugin templates were not registered: missing templates permission', 'error');
  if (permissions.has('symbols')) for (const s of plugin.symbols || []) state.symbols?.symbols?.push(s);
  else if (plugin.symbols?.length) toast('Plugin symbols were not registered: missing symbols permission', 'error');
  renderSymbolGrid();
  rememberPlugin(manifest.id);
  if (!options.silent) pluginAnnouncer.announce(manifest);
  return true;
};

window.EquationEditor.loadPlugin = async (url, options = {}) => {
  if (!state.pluginHost) throw new Error('The plugin host is not ready yet');
  return state.pluginHost.loadFromUrl(url, options);
};

function addPluginTemplate(spec, { refresh = true } = {}) {
  if (!state.templates) return;
  let cat = state.templates.categories.find(c => c.id === (spec.category || 'plugins'));
  if (!cat) { cat = { id: spec.category || 'plugins', name: spec.categoryName || 'Plugins', icon: '✦', templates: [] }; state.templates.categories.push(cat); }
  cat.templates.push({ ...spec, plugin: true });
  if (refresh) initTemplatePalette();
}

function loadPluginsFromStorage() {
  // The bundled example loads directly as trusted code; plugins entered by URL use the sandboxed loader.
  scheduleIdle(() => {
    import('../plugins/physics-pack.js').then(m => { const p = m.default || m.plugin; if (p) window.EquationEditor.registerPlugin(p, { silent: true }); }).catch(() => { /* optional */ });
  });
}

// ---------------------------------------------------------------------------
// Server status, service worker, hash, defaults
// ---------------------------------------------------------------------------
async function checkServer() {
  try {
    const r = await fetch('/api/health');
    if (!r.ok) throw new Error();
    const data = await r.json();
    state.serverOnline = true;
    $('#sb-server').textContent = `Local compute service · v${data.version || '1'}`;
    $('#sb-engine').textContent = 'Engine ready · CAS online';
  } catch {
    state.serverOnline = false;
    $('#sb-server').textContent = 'Static mode · local features';
    $('#sb-engine').textContent = 'Engine ready · offline';
  }
}

function registerServiceWorker() {
  if ('serviceWorker' in navigator && location.protocol.startsWith('http')) {
    // updateViaCache: 'none' makes the browser revalidate sw.js on every load,
    // so a new release replaces the cached shell without a forced reload.
    scheduleIdle(() => {
      navigator.serviceWorker.register('./sw.js', { updateViaCache: 'none' }).catch(() => { /* */ });
    }, 1500);
  }
}

function editorHasFocus() {
  const mount = $('#equation-editor');
  const active = document.activeElement;
  return !!mount && (active === mount || (typeof mount.contains === 'function' && mount.contains(active)));
}

function initKeyboardShortcuts() {
  const registry = new ShortcutRegistry({ platform: detectPlatform(), groupOrder: APP_SHORTCUT_GROUPS });
  const handlers = {
    save: () => state.appMenus?.saveDocument?.(),
    open: () => state.appMenus?.openDocument?.(),
    newEquation: () => state.appMenus?.newDocument?.(),
    closeDocument: () => state.appMenus?.closeDocument?.(),
    printDocument: () => state.appMenus?.printDocument?.(),
    exitApplication: () => state.appMenus?.exitApplication?.(),
    openMathInputPanel: () => state.appMenus?.openMathInputPanel?.(),
    cut: (event, ctx) => (ctx?.inEditable ? false : (state.appMenus?.cut?.() ?? false)),
    copy: (event, ctx) => (ctx?.inEditable ? false : (state.appMenus?.copy?.() ?? false)),
    paste: (event, ctx) => (ctx?.inEditable ? false : (state.appMenus?.paste?.() ?? false)),
    selectAll: (event, ctx) => (ctx?.inEditable ? false : (state.appMenus?.selectAll?.() ?? false)),
    viewShowAll: () => state.appMenus?.toggleViewPart?.('showAll'),
    viewShowNesting: () => state.appMenus?.toggleViewPart?.('showNesting'),
    viewSymbolPalettes: () => state.appMenus?.toggleViewPart?.('symbolPalettes'),
    viewTemplatePalettes: () => state.appMenus?.toggleViewPart?.('templatePalettes'),
    viewSmallBar: () => state.appMenus?.toggleViewPart?.('smallBar'),
    viewLargeTabbedBar: () => state.appMenus?.toggleViewPart?.('largeTabbedBar'),
    viewSmallTabbedBar: () => state.appMenus?.toggleViewPart?.('smallTabbedBar'),
    viewToolbar: () => state.appMenus?.toggleViewPart?.('toolbar'),
    viewRuler: () => state.appMenus?.toggleViewPart?.('ruler'),
    zoom100: () => applyEditorZoom(1),
    zoom200: () => applyEditorZoom(2),
    zoom400: () => applyEditorZoom(4),
    zoom800: () => applyEditorZoom(8),
    preferences: () => openPrefsModal(),
    symbols: () => {
      state.activeSymbolFilter = 'Greek';
      $$('.sym-chip').forEach(x => x.classList.toggle('active', x.dataset.filter === 'Greek'));
      renderSymbolGrid();
      $('#symbol-search')?.focus();
    },
    fraction: () => state.editor.insertTemplate({ id: 'frac', template: 'frac', props: {}, slots: 2 }),
    root: () => state.editor.insertTemplate({ id: 'sqrt', template: 'root', props: {}, slots: 1 }),
    superscript: () => state.editor.startScript('sup'),
    subscript: () => state.editor.startScript('sub'),
    subsup: () => state.editor.startScript('both'),
    bold: () => state.editor.togglePreviousStyle('bold'),
    italic: () => state.editor.togglePreviousStyle('italic'),
    latex: () => { const ta = $('#latex-input'); if (ta) { ta.focus(); ta.select(); } },
    end: () => { state.editor.cursor = { steps: [], offset: state.editor.doc.children.length }; state.editor.updateCaret(); },
    selectAll: (event, ctx) => { if (ctx?.inEditable) return false; return state.appMenus?.selectAll?.() ?? false; },
    undo: () => state.editor.undo(),
    redo: () => state.editor.redo(),
    alignLeft: () => state.formatMenus?.run('format.alignLeft'),
    alignCenter: () => state.formatMenus?.run('format.alignCenter'),
    alignRight: () => state.formatMenus?.run('format.alignRight'),
    smaller: () => state.formatMenus?.run('size.smaller'),
    larger: () => state.formatMenus?.run('size.larger'),
    styleFunction: () => state.formatMenus?.run('style.function'),
    styleVariable: () => state.formatMenus?.run('style.variable'),
    styleGreek: () => state.formatMenus?.run('style.greek'),
    styleVector: () => state.formatMenus?.run('style.vector'),
    styleUser1: () => state.formatMenus?.run('style.user1'),
    styleUser2: () => state.formatMenus?.run('style.user2'),
    cycleFenceAlignment: () => state.formatMenus?.run('format.cycleFenceAlignment'),
  };
  installAppShortcuts(registry, handlers, { combos: windowShortcutCombos(window.formularlyDesktop) });
  const symbolShortcuts = new SymbolShortcutStore();
  installSymbolShortcuts({
    registry,
    store: symbolShortcuts,
    symbols: state.symbols?.symbols || [],
    onInsert: symbol => {
      const editor = state.editor;
      if (editor && !editor.readOnly) editor.insertSymbol(symbol.char);
    },
  });
  const store = new ShortcutPreferences({ registry });
  state.shortcutRegistry = registry;
  state.shortcutStore = store;
  state.symbolShortcutStore = symbolShortcuts;
  state.detachShortcuts = registry.attach(document, {
    capture: true,
    context: event => {
      const target = event?.target;
      const mount = $('#equation-editor');
      const insideEditor = !!(mount && target && (mount === target || (typeof mount.contains === 'function' && mount.contains(target))));
      const ctx = { scopes: editorHasFocus() ? ['editor', 'global'] : ['global'], target };
      // The equation editor is an application editing surface with its own key
      // handler; text-input shortcuts still apply inside real text fields.
      if (insideEditor) ctx.inEditable = false;
      return ctx;
    },
  });
  window.EquationEditor = window.EquationEditor || {};
  window.EquationEditor.api = window.EquationEditor.api || {};
  window.EquationEditor.api.shortcuts = {
    registry,
    store,
    openSettings: () => openShortcutsModal(),
    remap: (id, combo) => store.assign(id, combo),
    reset: id => store.reset(id),
    resetAll: () => store.resetAll(),
    list: () => store.list(),
  };
  updateShortcutHints();
  store.subscribe(() => { updateShortcutHints(); state.appMenus?.refresh?.(); });
  state.appMenus?.refresh?.();
  if (store.warnings.length) console.warn('Shortcut preferences:', store.warnings.join(' '));
}

function updateShortcutHints() {
  const registry = state.shortcutRegistry;
  if (!registry) return;
  $$('[data-shortcut]').forEach(el => {
    const id = el.getAttribute('data-shortcut') || '';
    const entry = registry.get(id);
    if (!entry) return;
    const desc = registry.describe(entry);
    const base = el.dataset.shortcutTitle || (el.getAttribute('title') || '').replace(/\s*\([^()]*\)\s*$/, '');
    if (base) {
      if (!el.dataset.shortcutTitle) el.dataset.shortcutTitle = base;
      el.setAttribute('title', `${base} (${desc.combos.join(' / ')})`);
    }
    el.setAttribute('aria-keyshortcuts', desc.ariaKeyshortcuts);
  });
}

function wireDragAndDrop() {
  const ed = $('#equation-editor');
  // Dragging out of the editor follows the same Cut and Copy rules as Copy.
  ed.setAttribute('draggable', 'true');
  ed.addEventListener('dragstart', e => {
    const editor = state.editor;
    if (!editor || !e.dataTransfer) return;
    const selection = editor.hasSelection?.() ? editor.getSelectionPayload() : null;
    const ast = selection?.ast || editor.doc;
    const latex = selection?.latex || editor.getLatex();
    if (!ast || !(ast.children || []).length) return;
    const output = copyOutputFor(ast, latex);
    for (const entry of F.dragEntriesFor(output)) {
      try { e.dataTransfer.setData(entry.type, entry.data); } catch { /* the browser refused one type */ }
    }
    try { e.dataTransfer.setData(MIME.EDITOR_AST, JSON.stringify(ast)); } catch { /* */ }
    try { e.dataTransfer.effectAllowed = 'copy'; } catch { /* */ }
  });
  ['dragover', 'drop'].forEach(ev => ed.addEventListener(ev, e => e.preventDefault()));
  ed.addEventListener('drop', async e => {
    e.preventDefault();
    const f = e.dataTransfer?.files?.[0];
    if (f) { const dt = new DataTransfer(); dt.items.add(f); const input = $('#file-input'); input.files = dt.files; handleFileOpen({ target: input }); return; }
    const text = e.dataTransfer?.getData('text/plain');
    if (text) state.editor.smartPaste({ text });
  });
}

function loadFromHash() {
  const hash = location.hash || '';
  const m = hash.match(/^#latex=(.+)$/);
  if (m) {
    try { const latex = decodeURIComponent(m[1]); $('#doc-title').value = 'Shared equation'; state.editor.setLatex(latex); }
    catch { /* */ }
  }
  const params = new URLSearchParams(location.search);
  const room = params.get('room');
  const token = params.get('token');
  if (room) {
    if (token) state.collabToken = token;
    startCollab(room, { token: token || undefined });
  }
}

window.addEventListener('error', e => { console.error('App error', e.error || e.message); });

boot().catch(err => {
  console.error(err);
  document.body.insertAdjacentHTML('beforeend', `<div style="position:fixed;inset:auto 20px 20px 20px;background:#991b1b;color:white;padding:14px 18px;border-radius:12px;z-index:999;font-family:system-ui">Failed to start the editor: ${esc(err.message)}</div>`);
});
