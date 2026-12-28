/**
 * Formularly — application menus, document commands and view controls.
 *
 * Builds the File, Edit, View and Help menus on top of the menu bar widget,
 * keeps the list of open documents and their saved state, and implements the
 * save/open/print/clipboard/view commands shared with the toolbar buttons and
 * the shortcut registry.
 */
import * as A from '../core/ast.js';
import { parseLatex } from '../core/latex.js';
import { parseMathML, toMathML } from '../core/mathml.js';
import { renderMathSvg } from '../core/render.js';
import { MIME, payloadFromAst, payloadFromText } from '../core/transfer.js';
import { formatMenuCombo, parseCombo, comboId, detectPlatform } from '../core/keyboard.js';
import { isMacWindow } from '../core/shortcut-map.js';
import { equationTitle } from '../core/download-name.js';
import { parseEqp, mergeEqp } from '../core/preferences.js';
import { ZOOM_MAX, ZOOM_MAX_PERCENT, ZOOM_MIN, ZOOM_MIN_PERCENT, ZOOM_STEP_PERCENT, parseZoomPercent } from '../core/zoom.js';
import * as F from '../core/format-core.js';
import { recognizeStrokes } from '../core/handwriting.js';
import { orderSymbols } from '../core/symbol-palette.js';
import { MenuBar } from './menu-bar.js';
import { mountInsertSymbolDialog } from './insert-symbol-dialog.js';
import {
  DocumentStore, UNTITLED_TITLE, basename, withoutExtension,
  isNamedTitle, documentTitleForFile, suggestedEqeName,
  buildEqeDocument, parseEqeText, documentSnapshot, snapshotsEqual,
} from '../core/document-model.js';
import * as fileService from '../core/file-service.js';

const VIEW_STORAGE_KEY = 'eqe.view';

const DEFAULT_VIEW = Object.freeze({
  showAll: false,
  showNesting: false,
  symbolPalettes: false,
  templatePalettes: false,
  smallBar: true,
  largeTabbedBar: true,
  smallTabbedBar: false,
  toolbar: true,
  ruler: true,
  barTab: 'algebra',
});

const VIEW_LABELS = Object.freeze({
  showAll: 'Show All',
  showNesting: 'Show Nesting',
  symbolPalettes: 'Symbol Palettes',
  templatePalettes: 'Template Palettes',
  smallBar: 'Small Bar',
  largeTabbedBar: 'Large Tabbed Bar',
  smallTabbedBar: 'Small Tabbed Bar',
  toolbar: 'Toolbar',
  ruler: 'Ruler',
});

const BAR_TABS = [
  { id: 'algebra', label: 'Algebra', category: 'Algebra' },
  { id: 'derivs', label: 'Derivs', category: 'Calculus' },
  { id: 'statistics', label: 'Statistics', category: 'Probability & Statistics' },
  { id: 'matrices', label: 'Matrices', category: 'Linear Algebra' },
  { id: 'sets', label: 'Sets', category: 'Discrete Mathematics & Logic' },
  { id: 'trig', label: 'Trig', category: 'Geometry & Trigonometry' },
];

function formatClock(ts) {
  if (!ts) return '';
  try { return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
  catch { return ''; }
}

function pathKey(steps) {
  return (steps || []).map(step => {
    if (step == null) return '';
    if (step.slot != null) return `${step.nodeIndex}s${step.slot}`;
    if (step.col != null) return `${step.nodeIndex}r${step.row}c${step.col}`;
    if (step.row != null) return `${step.nodeIndex}r${step.row}`;
    return `${step.nodeIndex}`;
  }).join('/');
}

export function installAppMenus(ctx) {
  const state = ctx.state;
  const doc = ctx.document || globalThis.document;
  const win = ctx.window || globalThis.window || globalThis;
  const $ = sel => doc.querySelector(sel);
  const $$ = sel => [...doc.querySelectorAll(sel)];
  const esc = ctx.esc || (value => String(value ?? ''));
  const toast = ctx.toast || (() => {});
  const store = new DocumentStore();
  let loadingDocument = false;
  let allowUnload = false;

  // -------------------------------------------------------------------------
  // View state, bars, ruler and overlays
  // -------------------------------------------------------------------------
  function loadViewState() {
    let saved = {};
    try { saved = JSON.parse(win.localStorage.getItem(VIEW_STORAGE_KEY) || '{}') || {}; } catch { saved = {}; }
    const view = { ...DEFAULT_VIEW };
    for (const key of Object.keys(DEFAULT_VIEW)) {
      if (typeof DEFAULT_VIEW[key] === 'boolean' && typeof saved[key] === 'boolean') view[key] = saved[key];
    }
    if (typeof saved.barTab === 'string' && BAR_TABS.some(tab => tab.id === saved.barTab)) view.barTab = saved.barTab;
    return view;
  }

  function saveViewState() {
    try { win.localStorage.setItem(VIEW_STORAGE_KEY, JSON.stringify(currentView)); } catch { /* storage unavailable */ }
  }

  const currentView = loadViewState();
  function ensureViewBars() {
    // The bars are drawn by the classic-style toolbar itself.
  }

  function renderRuler() {
    const ruler = $('#ruler');
    if (!ruler) return;
    const em = state.editor?.fontSize || 32;
    ruler.style.setProperty('--ruler-unit', `${em}px`);
    ruler.dataset.unit = `${Math.round(em)}px`;
  }

  function clearOverlayLayers() {
    const svg = state.editor?._svgEl;
    if (!svg) return;
    svg.querySelectorAll('.eqe-showall-layer, .eqe-nesting-layer').forEach(el => el.remove());
  }

  function renderOverlays() {
    clearOverlayLayers();
    const editor = state.editor;
    const svg = editor?._svgEl;
    const layout = editor?.layout;
    if (!svg || !layout) return;
    if (!currentView.showAll && !currentView.showNesting) return;
    const svgNS = 'http://www.w3.org/2000/svg';
    const S = editor.fontSize || 32;
    const pad = 0.35;
    const toX = x => (x + pad) * S;
    const toY = y => (y + layout.h + pad) * S;

    if (currentView.showNesting) {
      const layer = doc.createElementNS(svgNS, 'g');
      layer.setAttribute('class', 'eqe-nesting-layer');
      layer.setAttribute('pointer-events', 'none');
      for (const container of layout.containers || []) {
        if (!container || !Number.isFinite(container.x) || !Number.isFinite(container.w)) continue;
        const rect = doc.createElementNS(svgNS, 'rect');
        rect.setAttribute('class', 'eqe-nesting-rect');
        rect.setAttribute('x', String(toX(container.x)));
        rect.setAttribute('y', String(toY(container.y)));
        rect.setAttribute('width', String(Math.max(container.w * S, 4)));
        rect.setAttribute('height', String(Math.max((container.h + container.d) * S, 4)));
        rect.setAttribute('rx', '4');
        layer.appendChild(rect);
      }
      if (layer.childNodes.length) svg.insertBefore(layer, svg.firstChild);
    }

    if (currentView.showAll) {
      const layer = doc.createElementNS(svgNS, 'g');
      layer.setAttribute('class', 'eqe-showall-layer');
      layer.setAttribute('pointer-events', 'none');
      const hitsByKey = new Map();
      for (const hit of layout.hits || []) {
        const key = `${pathKey(hit.path)}@${hit.offset}`;
        if (!hitsByKey.has(key)) hitsByKey.set(key, hit);
      }
      const spaces = [];
      const piles = [];
      const walk = (nodes, path) => {
        (nodes || []).forEach((node, index) => {
          if (!node || typeof node !== 'object') return;
          if (node.type === 'space') spaces.push({ path, index, node });
          if (node.type === 'pile') piles.push({ path, index, node });
          if (node.type === 'matrix') {
            (node.rows || []).forEach((row, r) => (row.cells || []).forEach((cell, c) => walk(cell, [...path, { nodeIndex: index, row: r, col: c }])));
          } else if (node.type === 'pile') {
            (node.rows || []).forEach((row, r) => walk(row, [...path, { nodeIndex: index, row: r }]));
          } else if (Array.isArray(node.slots)) {
            node.slots.forEach((slot, s) => walk(slot, [...path, { nodeIndex: index, slot: s }]));
          }
        });
      };
      walk(editor.doc.children, []);
      for (const space of spaces) {
        const key = pathKey(space.path);
        const a = hitsByKey.get(`${key}@${space.index}`);
        const b = hitsByKey.get(`${key}@${space.index + 1}`);
        if (!a && !b) continue;
        const anchor = a || b;
        const x0 = a ? a.x : (b ? b.prevX ?? b.x : 0);
        const x1 = b ? b.x : x0 + 0.18;
        const left = toX(Math.min(x0, x1));
        const width = Math.max((Math.abs(x1 - x0)) * S, 6);
        const top = toY(anchor.yTop);
        const height = Math.max((anchor.yBottom - anchor.yTop) * S, 8);
        const mark = doc.createElementNS(svgNS, 'rect');
        mark.setAttribute('class', 'eqe-showall-mark');
        mark.setAttribute('x', String(left));
        mark.setAttribute('y', String(top));
        mark.setAttribute('width', String(width));
        mark.setAttribute('height', String(height));
        mark.setAttribute('rx', '2');
        layer.appendChild(mark);
        const label = doc.createElementNS(svgNS, 'text');
        label.setAttribute('class', 'eqe-showall-label');
        label.setAttribute('x', String(left + width / 2));
        label.setAttribute('y', String(top - 2));
        label.setAttribute('text-anchor', 'middle');
        label.setAttribute('font-size', String(Math.max(8, S * 0.24)));
        const widthName = space.node.width === 'custom' ? `${space.node.em ?? 0.25}em` : String(space.node.width || 'space');
        label.textContent = widthName;
        layer.appendChild(label);
      }
      for (const pile of piles) {
        const key = pathKey([...pile.path, { nodeIndex: pile.index, row: 0 }]);
        const hit = hitsByKey.get(`${key}@0`);
        if (!hit) continue;
        const label = doc.createElementNS(svgNS, 'text');
        label.setAttribute('class', 'eqe-showall-label');
        label.setAttribute('x', String(toX(hit.x) - 6));
        label.setAttribute('y', String(toY(hit.yTop) + 10));
        label.setAttribute('font-size', String(Math.max(9, S * 0.24)));
        label.textContent = '≡';
        layer.appendChild(label);
      }
      if (layer.childNodes.length) svg.insertBefore(layer, svg.firstChild);
    }
  }

  function applyViewState() {
    const setVisible = (visible, selectors) => {
      for (const selector of selectors) {
        $$(selector).forEach(element => { element.hidden = !visible; });
      }
    };
    setVisible(currentView.symbolPalettes, ['#symbol-palette']);
    setVisible(currentView.templatePalettes, ['#template-palette']);
    // The small bar and the tabbed bar are parts of the classic-style
    // toolbar; the tabbed bar shows large, small (compact: tabs and their
    // small bar, no expression pictures) or not at all.
    const toolbarHost = $('#classic-toolbar');
    if (toolbarHost) {
      toolbarHost.classList.toggle('mt-hide-smallbar', !currentView.smallBar);
      toolbarHost.classList.toggle('mt-hide-tabbed', !currentView.largeTabbedBar && !currentView.smallTabbedBar);
      toolbarHost.classList.toggle('mt-compact-tabbed', !!currentView.smallTabbedBar);
    }
    setVisible(currentView.toolbar, ['[data-view-part="toolbar"]']);
    setVisible(currentView.ruler, ['#ruler']);
    const divider = $('.palette-panel .palette-divider');
    if (divider) divider.hidden = !(currentView.symbolPalettes && currentView.templatePalettes);
    const palette = $('.palette-panel');
    const anyPalette = currentView.symbolPalettes || currentView.templatePalettes;
    if (palette) palette.hidden = !anyPalette;
    const workspace = $('.workspace');
    if (workspace) workspace.classList.toggle('no-palette', !anyPalette);
    if (state.editor?.mount) {
      state.editor.mount.classList.toggle('show-all', !!currentView.showAll);
      state.editor.mount.classList.toggle('show-nesting', !!currentView.showNesting);
    }
    ensureViewBars();
    renderRuler();
    renderOverlays();
  }

  function toggleViewPart(key) {
    if (!(key in DEFAULT_VIEW) || typeof DEFAULT_VIEW[key] !== 'boolean') return false;
    currentView[key] = !currentView[key];
    saveViewState();
    applyViewState();
    return currentView[key];
  }

  // -------------------------------------------------------------------------
  // Document store and status
  // -------------------------------------------------------------------------
  function editorStyle() {
    return state.editor?.doc?.style === 'inline' ? 'inline' : 'display';
  }

  function syncEditorSnapshot(target = store.active) {
    if (!target || !state.editor) return null;
    target.title = $('#doc-title')?.value ?? '';
    target.ast = A.clone(state.editor.doc);
    target.latex = state.editor.getLatex();
    target.description = $('#alt-text')?.value || '';
    target.style = editorStyle();
    return target;
  }

  function writeDraftTitle(title) {
    if (state.uiPrefs?.draftAutosave === false) return;
    try {
      const storage = win.localStorage;
      if (!storage) return;
      let draft = null;
      try { draft = JSON.parse(storage.getItem('eqe.draft') || 'null'); } catch { draft = null; }
      const next = draft && typeof draft === 'object' ? draft : {};
      next.title = title;
      next.ast = state.editor?.doc ?? next.ast ?? null;
      next.time = Date.now();
      storage.setItem('eqe.draft', JSON.stringify(next));
      state.draftSavedAt = next.time;
    } catch { /* storage unavailable */ }
  }

  function refreshDirty(target = store.active) {
    if (!target || loadingDocument) return target;
    if (!target.baseline) {
      target.baseline = documentSnapshot(target);
      target.dirty = false;
    } else {
      target.dirty = !snapshotsEqual(target.baseline, documentSnapshot(target));
    }
    return target;
  }

  function documentLabel(target) {
    return target.name || basename(target.path) || target.title || UNTITLED_TITLE;
  }

  function updateDocumentStatus() {
    const target = store.active;
    const badge = $('#save-state');
    const name = target ? documentLabel(target) : UNTITLED_TITLE;
    if (badge) {
      let text;
      if (target?.dirty) text = `${name} • Unsaved changes`;
      else if (target?.name || target?.path) text = target.savedAt ? `Saved · ${formatClock(target.savedAt)}` : 'Saved';
      else text = state.draftSavedAt ? `Saved locally · ${formatClock(state.draftSavedAt)}` : 'Saved locally';
      badge.textContent = text;
      badge.classList.toggle('dirty', !!target?.dirty);
      badge.title = target?.path ? target.path : (target?.name ? `File: ${target.name}` : 'Not saved to a file yet');
    }
    if (doc && doc.title !== undefined && !doc.documentElement?.classList?.contains('focus-window')) {
      doc.title = `${name}${target?.dirty ? ' •' : ''} — Formularly`;
    }
  }

  function documentChanged() {
    if (loadingDocument || !store.active) return;
    syncEditorSnapshot();
    refreshDirty();
    updateDocumentStatus();
    renderOverlays();
  }

  function isBlankDocument(target) {
    if (!target) return false;
    return !target.path && !target.name && !target.handle
      && !(target.ast?.children?.length) && !target.dirty;
  }

  function applyDisplayStyleToEditor(inline) {
    if (typeof ctx.applyDisplayStyle === 'function') ctx.applyDisplayStyle(inline, { history: false });
    else {
      const display = $('#style-display');
      const inlineBtn = $('#style-inline');
      display?.classList.toggle('active', !inline);
      inlineBtn?.classList.toggle('active', inline);
      display?.setAttribute('aria-pressed', String(!inline));
      inlineBtn?.setAttribute('aria-pressed', String(inline));
    }
  }

  function loadDocumentIntoEditor(target) {
    if (!target || !state.editor) return;
    loadingDocument = true;
    try {
      const titleInput = $('#doc-title');
      const heading = documentTitleForFile(target.name || target.path, target.title);
      target.title = heading;
      if (titleInput) titleInput.value = heading;
      const alt = $('#alt-text');
      if (alt) alt.value = target.description || '';
      state.editor.clearSelection?.();
      state.editor.setDoc(A.clone(target.ast || A.createMath([])), { silent: true });
      const inline = target.style === 'inline';
      if ((state.editor.doc.style === 'inline') !== inline) {
        state.editor.doc.style = inline ? 'inline' : 'display';
      }
      state.editor.history = [];
      state.editor.future = [];
      state.editor.onHistory?.({ canUndo: false, canRedo: false });
      state.editor.render();
      applyDisplayStyleToEditor(inline);
      ctx.updateInspectorPreview?.(state.editor.getLatex());
      state.editor.focus?.();
    } finally {
      loadingDocument = false;
    }
    updateDocumentStatus();
    renderRuler();
    renderOverlays();
  }

  function newDocument() {
    syncEditorSnapshot();
    refreshDirty();
    const current = store.active;
    if (current && isBlankDocument(current) && current.title === UNTITLED_TITLE && !(current.ast?.children?.length)) {
      current.title = UNTITLED_TITLE;
      current.ast = A.createMath([]);
      current.latex = '';
      current.description = '';
      current.style = 'display';
      current.baseline = documentSnapshot(current);
      current.dirty = false;
      loadDocumentIntoEditor(current);
      toast('New equation', 'info', 1200);
      return current;
    }
    const target = store.add({
      title: UNTITLED_TITLE,
      ast: A.createMath([]),
      latex: '',
      description: '',
      style: 'display',
    });
    target.baseline = documentSnapshot(target);
    target.dirty = false;
    loadDocumentIntoEditor(target);
    toast('New equation', 'info', 1200);
    return target;
  }

  function switchToDocument(id) {
    const target = store.get(id);
    if (!target || target.id === store.activeId) return false;
    syncEditorSnapshot();
    refreshDirty();
    store.setActive(id);
    loadDocumentIntoEditor(target);
    return true;
  }

  async function openFileObject(file) {
    if (!file) return { ok: false };
    const name = String(file.name || basename(file.path) || 'equation');
    const lower = name.toLowerCase();
    try {
      if (file.type && String(file.type).startsWith('image/')) {
        await ctx.openImageFile?.(file);
        return { ok: true, kind: 'image' };
      }
      const text = typeof file.text === 'function' ? await file.text() : String(file.text ?? '');
      if (lower.endsWith('.eqp')) {
        const incoming = parseEqp(text);
        state.prefs = mergeEqp(state.prefs, incoming);
        ctx.applyPreferences?.(state.prefs);
        toast(`Imported preferences: ${incoming.name}`, 'success');
        return { ok: true, kind: 'preferences' };
      }
      if (!/\.(eqe|fqeq)$/.test(lower) && state.objectSession && (text.trim().startsWith('{') || /<svg[\s>]/i.test(text))) {
        const loaded = state.objectSession.applyPasted(text);
        if (loaded?.ok) {
          const title = state.objectSession.object?.metadata?.title || withoutExtension(name);
          if ($('#doc-title')) $('#doc-title').value = title;
          syncEditorSnapshot();
          refreshDirty();
          updateDocumentStatus();
          toast('Equation object loaded', 'success');
          return { ok: true, kind: 'object' };
        }
      }
      let parsed = null;
      let kind = '';
      if (/\.(eqe|fqeq|json)$/.test(lower)) {
        const data = parseEqeText(text);
        parsed = {
          title: documentTitleForFile(name, data.title),
          ast: data.ast,
          description: data.description || '',
          latex: data.latex || '',
        };
        kind = 'eqe';
      } else if (lower.endsWith('.mml') || (lower.endsWith('.xml') && /<math[\s>]/i.test(text))) {
        parsed = { title: withoutExtension(name), ast: parseMathML(text), description: '', latex: '' };
        kind = 'mathml';
      } else if (lower.endsWith('.svg')) {
        toast('SVG files can be pasted into other apps; editing uses .eqe/.tex files.', 'info');
        return { ok: false, kind: 'svg' };
      } else if (lower.endsWith('.tex') || lower.endsWith('.latex') || lower.endsWith('.txt')) {
        const result = parseLatex(text);
        parsed = { title: withoutExtension(name), ast: result.doc, description: '', latex: text, warnings: result.warnings || [] };
        kind = 'latex';
      } else {
        const result = parseLatex(text);
        parsed = { title: withoutExtension(name), ast: result.doc, description: '', latex: text, warnings: result.warnings || [] };
        kind = 'latex';
      }
      if (!parsed) return { ok: false };
      const path = typeof file.path === 'string' ? file.path : '';
      const fileName = name || basename(path);
      const current = store.active;
      // The file may arrive while the last edit is still to be recorded.
      syncEditorSnapshot(current);
      refreshDirty(current);
      const style = parsed.ast?.style === 'inline' ? 'inline' : 'display';
      let target;
      if (current && isBlankDocument(current)) {
        target = store.update(current.id, {
          name: fileName,
          path,
          title: parsed.title || withoutExtension(fileName),
          ast: A.clone(parsed.ast),
          latex: parsed.latex || '',
          description: parsed.description || '',
          style,
          handle: null,
          method: '',
          savedAt: 0,
          dirty: false,
        });
        store.setActive(target.id);
      } else {
        target = store.add({
          name: fileName,
          path,
          title: parsed.title || withoutExtension(fileName),
          ast: A.clone(parsed.ast),
          latex: parsed.latex || '',
          description: parsed.description || '',
          style,
          dirty: false,
        });
      }
      loadDocumentIntoEditor(target);
      // Compare later edits with the equation as the editor holds it, which can
      // differ from the text of the file without any change by the user.
      syncEditorSnapshot(target);
      target.baseline = documentSnapshot(target);
      target.dirty = false;
      updateDocumentStatus();
      if (parsed.warnings?.length) toast(`Imported with ${parsed.warnings.length} warning(s)`, 'info');
      else if (kind === 'eqe') toast('Equation loaded', 'success');
      else if (kind === 'mathml') toast('MathML imported', 'success');
      else toast('LaTeX imported', 'success');
      return { ok: true, kind, doc: target };
    } catch (error) {
      toast(`Could not open file: ${error?.message || error}`, 'error', 3600);
      return { ok: false, error: error?.message || String(error) };
    }
  }

  async function openDocument() {
    const bridge = win.formularlyDesktop;
    if (bridge && (typeof bridge.openFileDialog === 'function' || typeof bridge.openFile === 'function')) {
      const result = await fileService.openWithBridge({}, win);
      if (result) {
        if (result.canceled) return false;
        if (!result.ok) {
          toast(`Could not open the file: ${result.error || 'unknown error'}`, 'error', 5000);
          return false;
        }
        const file = { name: result.name, path: result.path, type: result.type || '', text: async () => result.text };
        return openFileObject(file);
      }
    }
    const input = $('#file-input');
    if (input) {
      input.value = '';
      input.click();
      return true;
    }
    toast('No file chooser is available in this window', 'error');
    return false;
  }

  async function askUnsavedChanges(target, action) {
    return new Promise(resolve => {
      let settled = false;
      const finish = choice => {
        if (settled) return;
        settled = true;
        resolve(choice);
      };
      const name = documentLabel(target);
      ctx.openModal('Save changes?', `<div class="guide-section"><p>“${esc(name)}” has changes that are not saved. Save them before ${esc(action)}?</p></div>`, `
        <button class="btn secondary" id="unsaved-cancel" type="button">Cancel</button>
        <button class="btn secondary" id="unsaved-discard" type="button">Don't Save</button>
        <button class="btn primary" id="unsaved-save" type="button">Save</button>`, { onClose: () => finish('cancel') });
      $('#unsaved-save').onclick = () => { finish('save'); ctx.closeModal(); };
      $('#unsaved-discard').onclick = () => { finish('discard'); ctx.closeModal(); };
      $('#unsaved-cancel').onclick = () => { finish('cancel'); ctx.closeModal(); };
    });
  }

  async function saveDocument({ saveAs = false } = {}) {
    const target = store.active;
    if (!target) return { ok: false, canceled: false, error: 'There is no active document.' };
    syncEditorSnapshot(target);
    refreshDirty(target);
    const title = equationTitle($('#doc-title')?.value || target.title || UNTITLED_TITLE);
    const payload = buildEqeDocument({
      title,
      latex: state.editor.getLatex(),
      ast: state.editor.doc,
      description: $('#alt-text')?.value || '',
      preferences: state.prefs,
      savedAt: new Date().toISOString(),
    });
    const contents = JSON.stringify(payload, null, 2);
    const suggestedName = suggestedEqeName(target);
    const bridge = win.formularlyDesktop;

    let result = null;
    if (!saveAs) {
      if (target.handle && typeof target.handle.createWritable === 'function') {
        result = await fileService.writeWithHandle(target.handle, contents);
      } else if (target.path && bridge && typeof bridge.writeFile === 'function') {
        result = await fileService.writeWithBridge(bridge, target.path, contents);
      }
    }
    if (!result) {
      result = await fileService.saveTextFile({
        suggestedName,
        contents,
        mime: 'application/json',
        ext: 'eqe',
        title: saveAs ? 'Save equation as' : 'Save equation',
        defaultPath: target.path || '',
        filters: [{ name: 'Formularly equation', extensions: ['eqe'] }],
      }, win);
    }
    if (result.canceled) {
      toast('Save cancelled', 'info', 1600);
      return result;
    }
    if (!result.ok) {
      toast(`Could not save the file: ${result.error || 'unknown error'}`, 'error', 6000);
      return result;
    }
    const savedName = result.name || suggestedName;
    const previousName = target.name;
    target.name = savedName;
    if (result.path) target.path = result.path;
    if (result.handle) target.handle = result.handle;
    target.method = result.method || '';
    target.savedAt = new Date().toISOString();
    const currentTitle = $('#doc-title')?.value ?? target.title;
    if (saveAs || !previousName || previousName !== savedName || !isNamedTitle(currentTitle)) {
      const heading = documentTitleForFile(savedName);
      target.title = heading;
      const titleInput = $('#doc-title');
      if (titleInput && titleInput.value !== heading) titleInput.value = heading;
      writeDraftTitle(heading);
    }
    syncEditorSnapshot(target);
    target.baseline = documentSnapshot(target);
    target.dirty = false;
    updateDocumentStatus();
    if (result.method === 'download') {
      toast(`Downloaded ${savedName} — this browser does not provide a save dialog, so the file went to your Downloads folder.`, 'info', 5200);
    } else {
      toast(`Saved ${savedName}`, 'success', 1800);
    }
    return result;
  }

  function saveDocumentAs() {
    return saveDocument({ saveAs: true });
  }

  async function closeDocument() {
    const target = store.active;
    if (!target) return false;
    syncEditorSnapshot(target);
    refreshDirty(target);
    if (target.dirty) {
      const choice = await askUnsavedChanges(target, 'closing');
      if (choice === 'cancel') return false;
      if (choice === 'save') {
        const saved = await saveDocument({ saveAs: false });
        if (!saved?.ok) return false;
      }
    }
    const name = documentLabel(target);
    const { removed } = store.remove(target.id);
    const bridge = win.formularlyDesktop;
    if (store.active) {
      loadDocumentIntoEditor(store.active);
    } else if (isMacWindow(bridge) && typeof bridge.closeWindow === 'function') {
      // On macOS closing the last document closes its window.
      allowUnload = true;
      bridge.closeWindow();
      return true;
    } else {
      const fresh = store.add({ title: UNTITLED_TITLE, ast: A.createMath([]), latex: '', description: '', style: 'display', dirty: false });
      fresh.baseline = documentSnapshot(fresh);
      loadDocumentIntoEditor(fresh);
    }
    toast(`Closed ${removed ? documentLabel(removed) : name}`, 'info', 1500);
    return true;
  }

  /** Ask about every document with unsaved changes; false keeps the window open. */
  async function settleUnsavedDocuments(action) {
    syncEditorSnapshot();
    refreshDirty();
    const originalId = store.activeId;
    const dirty = store.dirtyDocuments();
    for (const entry of dirty) {
      if (store.activeId !== entry.id) {
        syncEditorSnapshot();
        refreshDirty();
        store.setActive(entry.id);
        loadDocumentIntoEditor(entry);
      }
      const choice = await askUnsavedChanges(entry, action);
      if (choice === 'cancel') {
        if (originalId && store.get(originalId) && store.activeId !== originalId) {
          syncEditorSnapshot();
          store.setActive(originalId);
          loadDocumentIntoEditor(store.get(originalId));
        }
        return false;
      }
      if (choice === 'save') {
        const saved = await saveDocument({ saveAs: false });
        if (!saved?.ok) return false;
      }
    }
    if (originalId && store.get(originalId) && store.activeId !== originalId) {
      syncEditorSnapshot();
      store.setActive(originalId);
      loadDocumentIntoEditor(store.get(originalId));
    }
    return true;
  }

  let closingWindow = false;
  /** The close button of Formularly's macOS window: ask to save, then close. */
  async function closeWindow() {
    if (closingWindow) return false;
    closingWindow = true;
    try {
      if (!await settleUnsavedDocuments('closing')) return false;
      allowUnload = true;
      await win.formularlyDesktop?.closeWindow?.();
      return true;
    } finally { closingWindow = false; }
  }

  async function exitApplication() {
    if (!await settleUnsavedDocuments('exiting')) return false;
    allowUnload = true;
    const bridge = win.formularlyDesktop;
    if (bridge && typeof bridge.exit === 'function') {
      try {
        const result = bridge.exit();
        if (result && typeof result.then === 'function') {
          result.then(() => { allowUnload = false; }, () => { allowUnload = false; });
        } else {
          win.setTimeout?.(() => { allowUnload = false; }, 500);
        }
        return true;
      } catch (error) {
        allowUnload = false;
        toast(`Could not close the window: ${error?.message || error}`, 'error', 4000);
        return false;
      }
    }
    let unloaded = false;
    try { win.addEventListener?.('beforeunload', () => { unloaded = true; }, { once: true }); } catch { /* */ }
    try { win.close?.(); } catch { /* */ }
    win.setTimeout?.(() => {
      if (!unloaded) {
        allowUnload = false;
        if (!win.closed) {
          toast('This browser does not allow a page to close itself. Close the window or tab with its close button.', 'info', 6000);
        }
      }
    }, 200);
    return true;
  }

  function printDocument() {
    syncEditorSnapshot();
    const bridge = win.formularlyDesktop;
    if (bridge && typeof bridge.print === 'function') {
      try { bridge.print(); toast('Print dialog opened', 'info', 1400); return true; }
      catch (error) { toast(`Printing failed: ${error?.message || error}`, 'error', 4000); return false; }
    }
    if (typeof win.print === 'function') {
      try { win.print(); return true; }
      catch (error) { toast(`Printing failed: ${error?.message || error}`, 'error', 4000); return false; }
    }
    toast('Printing is not available in this window', 'error');
    return false;
  }

  // -------------------------------------------------------------------------
  // Edit commands
  // -------------------------------------------------------------------------
  function hasContent() { return !!((state.editor?.doc?.children || []).length); }

  function currentSelectionAst() {
    const editor = state.editor;
    if (editor.hasSelection?.()) {
      const nodes = editor.getSelectionNodes?.() || [];
      return { ast: A.createMath(nodes), nodes, selection: true };
    }
    return { ast: editor.doc, nodes: editor.doc.children || [], selection: false };
  }

  async function writeClipboard(latex, mathml) {
    try {
      if (win.navigator?.clipboard?.write && typeof win.ClipboardItem !== 'undefined') {
        await win.navigator.clipboard.write([new win.ClipboardItem({
          'text/plain': new win.Blob([latex], { type: 'text/plain' }),
          'text/html': new win.Blob([mathml], { type: 'text/html' }),
        })]);
        return true;
      }
    } catch { /* use the plain-text writer below */ }
    try {
      if (win.navigator?.clipboard?.writeText) {
        await win.navigator.clipboard.writeText(latex);
        return true;
      }
    } catch { /* use the document copy command below */ }
    try {
      const area = doc.createElement('textarea');
      area.value = latex;
      area.style.position = 'fixed';
      area.style.opacity = '0';
      doc.body.appendChild(area);
      area.select();
      const ok = doc.execCommand('copy');
      area.remove();
      return ok;
    } catch { return false; }
  }

  async function copySelection() {
    const editor = state.editor;
    if (!editor) return false;
    // Copy puts Formularly's own equation object on the clipboard (Word and
    // PowerPoint paste it as an editable Formularly equation), like the Copy
    // equation button; the app supplies it. The LaTeX/MathML copy below is
    // what a host without that bridge gets.
    if (typeof ctx.copyEquation === 'function') return ctx.copyEquation();
    const { ast, selection } = currentSelectionAst();
    if (!(ast.children || []).length) { toast('There is nothing to copy', 'info', 1400); return false; }
    const latex = payloadFromAst(ast, { source: selection ? 'editor-selection' : 'editor' }).latex || '';
    let mathml = '';
    try { mathml = toMathML(ast, { semantics: true }); } catch { mathml = ''; }
    const ok = await writeClipboard(latex, mathml);
    if (!ok) { toast('Could not copy — the browser refused clipboard access', 'error', 4000); return false; }
    toast(selection ? 'Selection copied' : 'Equation copied', 'success', 1200);
    return true;
  }

  async function cutSelection() {
    const editor = state.editor;
    if (!editor || editor.readOnly) return false;
    const { ast } = currentSelectionAst();
    if (!(ast.children || []).length) { toast('There is nothing to cut', 'info', 1400); return false; }
    const ok = await copySelection();
    if (!ok) return false;
    if (editor.hasSelection?.()) editor.deleteSelection();
    else {
      editor.pushHistory();
      editor.doc = A.createMath([]);
      editor.cursor = { steps: [], offset: 0 };
      editor.render();
    }
    editor.focus?.();
    return true;
  }

  function stripHtml(html) {
    try {
      const parsed = new win.DOMParser().parseFromString(String(html || ''), 'text/html');
      return parsed.body?.textContent || '';
    } catch { return String(html || '').replace(/<[^>]+>/g, ' '); }
  }

  async function pasteIntoEditor() {
    const editor = state.editor;
    if (!editor || editor.readOnly) return false;
    // A Formularly copy carries no plain text (so Word pastes the object), so
    // its equation is read back through the app's own service first.
    if (typeof ctx.readClipboardEquation === 'function') {
      let nodes = null;
      try { nodes = await ctx.readClipboardEquation(); } catch { nodes = null; }
      if (Array.isArray(nodes) && nodes.length) {
        if (editor.hasSelection?.()) editor.replaceSelection(nodes);
        else editor.insertNodes(nodes);
        editor.focus?.();
        toast('Pasted', 'success', 1200);
        return 'formularly';
      }
    }
    let json = '';
    let html = '';
    let text = '';
    // WebKit refuses text from another program unless the user confirms it, so
    // Formularly's macOS window asks the app's own service for it.
    if (isMacWindow(win.formularlyDesktop) && typeof ctx.readClipboardText === 'function') {
      try { text = (await ctx.readClipboardText()) || ''; } catch { text = ''; }
    }
    try {
      if (!text && win.navigator?.clipboard?.read) {
        const items = await win.navigator.clipboard.read();
        for (const item of items) {
          if (!json && item.types.includes(MIME.EDITOR_AST)) json = await (await item.getType(MIME.EDITOR_AST)).text();
          if (!html && item.types.includes('text/html')) html = await (await item.getType('text/html')).text();
          if (!text && item.types.includes('text/plain')) text = await (await item.getType('text/plain')).text();
        }
      }
    } catch { /* permission denied or unsupported clipboard type */ }
    if (!json && !html && !text) {
      try {
        if (win.navigator?.clipboard?.readText) text = await win.navigator.clipboard.readText();
      } catch { /* permission denied */ }
    }
    if (!json && !html && !text) {
      toast('The clipboard is empty or the browser refused access to it', 'info', 2600);
      return false;
    }
    if (!json && !text && html && !/<math[\s>]/i.test(html)) text = stripHtml(html);
    let format = 'text';
    if (editor.hasSelection?.()) {
      let nodes;
      try {
        if (json) {
          const parsed = JSON.parse(json);
          nodes = parsed.children || parsed;
        } else if (html && /<math[\s>]/i.test(html)) {
          const match = html.match(/<math[\s\S]*<\/math>/i);
          nodes = parseMathML(match[0]).children;
        } else {
          const embedded = F.extractEquationData(text);
          if (embedded?.ast) nodes = (A.normalizeMath(embedded.ast).children) || [];
          else {
            const payload = payloadFromText(text);
            nodes = payload.ast?.children?.length ? payload.ast.children : [...text].map(ch => A.char(ch));
          }
        }
      } catch (error) {
        toast(`Could not paste: ${error?.message || error}`, 'error', 4000);
        return false;
      }
      editor.replaceSelection(nodes);
    } else {
      const result = editor.smartPaste({ json, html, text });
      if (result?.format === 'error') {
        toast(`Could not paste: ${result.error || 'unknown error'}`, 'error', 4000);
        return false;
      }
      format = result?.format || 'text';
    }
    editor.focus?.();
    toast('Pasted', 'success', 1200);
    return format;
  }

  function clearDocument() {
    const editor = state.editor;
    if (!editor || editor.readOnly) return false;
    if (editor.hasSelection?.()) {
      editor.deleteSelection();
      editor.focus?.();
      return true;
    }
    if (!hasContent()) return false;
    editor.pushHistory();
    editor.doc = A.createMath([]);
    editor.cursor = { steps: [], offset: 0 };
    editor.render();
    editor.focus?.();
    return true;
  }

  function selectAll() {
    const editor = state.editor;
    if (!editor || !hasContent()) return false;
    editor.selectAll?.();
    editor.focus?.();
    return !!editor.hasSelection?.();
  }

  // -------------------------------------------------------------------------
  // Dialogs: Insert Symbol, Math Input Panel, Zoom, About
  // -------------------------------------------------------------------------
  function insertSymbolFromDialog(symbol, flags = {}) {
    const editor = state.editor;
    if (!symbol || !symbol.char || !editor || editor.readOnly) return false;
    const style = flags.bold && flags.italic ? 'bolditalic' : flags.bold ? 'bold' : flags.italic ? 'italic' : '';
    const specialSpace = symbol.char === '\u2003' || symbol.char === '\u2009' || symbol.char === '\u200b';
    if (style && !specialSpace) editor.insertNodes([A.char(symbol.char, null, { style })]);
    else editor.insertSymbol(symbol.char);
    return true;
  }

  function openInsertSymbolDialog() {
    const symbols = state.symbols?.symbols || [];
    if (!symbols.length) { toast('The symbol table has not loaded yet', 'info', 1800); return; }
    let controller = null;
    let storage = null;
    try { storage = win.localStorage || null; } catch { storage = null; }
    ctx.openModal('Insert Symbol', '<div id="insert-symbol-host"></div>', '', {
      wide: true,
      onClose: () => { controller?.destroy?.(); controller = null; },
    });
    const host = $('#insert-symbol-host');
    controller = mountInsertSymbolDialog(host, {
      document: doc,
      symbols,
      blocks: state.symbols?.blocks || [],
      styles: state.prefs?.styles,
      platform: state.shortcutStore?.platform || detectPlatform(),
      storage,
      shortcutStore: state.symbolShortcutStore || null,
      registry: state.shortcutRegistry || null,
      onInsert: (symbol, flags) => {
        const inserted = insertSymbolFromDialog(symbol, flags || {});
        if (inserted) toast(`Inserted ${symbol.char}`, 'success', 900);
        return inserted;
      },
      onClose: () => ctx.closeModal?.(),
    });
  }

  function insertFromMathInput(src) {
    const source = String(src ?? '').trim();
    if (!source) { toast('Type or write an expression first', 'info', 1600); return false; }
    try {
      const parsed = parseLatex(source);
      state.editor.insertNodes(parsed.doc.children);
      state.editor.focus?.();
      toast('Math inserted', 'success', 1200);
      return true;
    } catch (error) {
      toast(`Could not use that expression: ${error?.message || error}`, 'error', 3600);
      return false;
    }
  }

  function openMathInputPanel() {
    const bridge = win.formularlyDesktop;
    if (bridge && typeof bridge.openMathInputPanel === 'function') {
      return Promise.resolve().then(async () => {
        try {
          const result = await bridge.openMathInputPanel();
          const latex = typeof result === 'string' ? result : (result && (result.latex || result.text)) || '';
          if (latex) {
            if (ctx.modalOpen?.()) ctx.closeModal?.();
            insertFromMathInput(latex);
          } else {
            toast('Math Input Panel opened', 'info', 1600);
          }
          return true;
        } catch (error) {
          toast(`Could not open the Math Input Panel: ${error?.message || error}`, 'error', 5000);
          return false;
        }
      });
    }
    const html = `<div class="math-input-panel">
      <div class="form-block"><label for="mip-text">Type or paste math</label><input id="mip-text" type="text" spellcheck="false" autocomplete="off" placeholder="e.g. \\frac{a}{b} + \\sqrt{x}"></div>
      <div id="mip-preview" class="mip-preview" aria-live="polite"><p class="muted">Type an expression or write it below.</p></div>
      <div class="mip-handwriting">
        <span class="field-label">Or write it with the pointer</span>
        <canvas id="mip-canvas" width="680" height="170" aria-label="Handwriting area"></canvas>
        <div class="row-btns"><button type="button" class="small-btn" id="mip-clear">Clear</button><button type="button" class="small-btn" id="mip-recognize">Recognize</button><span id="mip-status" class="muted"></span></div>
      </div>
    </div>`;
    ctx.openModal('Math Input Panel', html, `<button class="btn secondary" data-close-modal type="button">Cancel</button><button class="btn primary" id="mip-insert" type="button">Insert</button>`, { wide: true });
    const input = $('#mip-text');
    const preview = $('#mip-preview');
    const status = $('#mip-status');
    const canvas = $('#mip-canvas');
    const context = canvas?.getContext?.('2d');
    let strokes = [];
    let drawing = null;
    const redraw = () => {
      if (!context || !canvas) return;
      context.clearRect(0, 0, canvas.width, canvas.height);
      context.lineCap = 'round';
      context.lineJoin = 'round';
      const css = typeof win.getComputedStyle === 'function' ? win.getComputedStyle(doc.documentElement) : null;
      context.strokeStyle = (css?.getPropertyValue('--primary') || '').trim() || '#2563eb';
      context.lineWidth = 5;
      for (const stroke of strokes) {
        if (stroke.length < 2) continue;
        context.beginPath();
        context.moveTo(stroke[0].x, stroke[0].y);
        for (let i = 1; i < stroke.length - 1; i++) {
          const midX = (stroke[i].x + stroke[i + 1].x) / 2;
          const midY = (stroke[i].y + stroke[i + 1].y) / 2;
          context.quadraticCurveTo(stroke[i].x, stroke[i].y, midX, midY);
        }
        context.lineTo(stroke[stroke.length - 1].x, stroke[stroke.length - 1].y);
        context.stroke();
      }
    };
    const pointFrom = event => {
      const rect = canvas.getBoundingClientRect();
      return { x: (event.clientX - rect.left) * canvas.width / rect.width, y: (event.clientY - rect.top) * canvas.height / rect.height };
    };
    if (canvas) {
      canvas.addEventListener('pointerdown', event => {
        event.preventDefault();
        canvas.setPointerCapture?.(event.pointerId);
        drawing = [pointFrom(event)];
        strokes.push(drawing);
        redraw();
      });
      canvas.addEventListener('pointermove', event => {
        if (!drawing) return;
        drawing.push(pointFrom(event));
        redraw();
      });
      const endStroke = event => {
        if (!drawing) return;
        drawing = null;
        try { canvas.releasePointerCapture?.(event.pointerId); } catch { /* */ }
      };
      canvas.addEventListener('pointerup', endStroke);
      canvas.addEventListener('pointercancel', endStroke);
    }
    const updatePreview = () => {
      const source = input.value.trim();
      if (!source) { preview.innerHTML = '<p class="muted">Type an expression or write it below.</p>'; return; }
      try {
        const parsed = parseLatex(source);
        preview.innerHTML = renderMathSvg(parsed.doc, { fontSize: 26, editing: false, color: 'currentColor' }).svg;
      } catch (error) {
        preview.textContent = `Preview error: ${error?.message || error}`;
      }
    };
    input.addEventListener('input', updatePreview);
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter') {
        event.preventDefault();
        const value = input.value;
        if (!String(value || '').trim()) { toast('Type or write an expression first', 'info', 1600); return; }
        ctx.closeModal?.();
        insertFromMathInput(value);
      }
    });
    $('#mip-clear').onclick = () => { strokes = []; drawing = null; redraw(); status.textContent = 'Canvas cleared'; };
    $('#mip-recognize').onclick = () => {
      if (!strokes.length) { status.textContent = 'Draw something first'; return; }
      try {
        const result = recognizeStrokes(strokes);
        if (!result.latex) { status.textContent = 'Could not recognize strokes — try writing more clearly'; return; }
        input.value = result.latex;
        status.textContent = `Recognized (${Math.round((result.confidence || 0) * 100)}%)`;
        updatePreview();
      } catch (error) {
        status.textContent = `Could not recognize: ${error?.message || error}`;
      }
    };
    $('#mip-insert').onclick = () => {
      const value = input.value;
      if (!String(value || '').trim()) { toast('Type or write an expression first', 'info', 1600); return; }
      ctx.closeModal?.();
      insertFromMathInput(value);
    };
    updatePreview();
    win.requestAnimationFrame?.(() => input.focus());
  }

  function openZoomDialog() {
    const current = Math.round((state.zoom || ctx.getZoom?.() || 1) * 100);
    ctx.openModal('Zoom', `<div class="form-block"><label for="zoom-other-value">Zoom percentage (${ZOOM_MIN_PERCENT}–${ZOOM_MAX_PERCENT}%)</label><input id="zoom-other-value" type="number" min="${ZOOM_MIN_PERCENT}" max="${ZOOM_MAX_PERCENT}" step="${ZOOM_STEP_PERCENT}" value="${current}"><p class="fineprint" id="zoom-other-error" role="alert" hidden></p></div>`, `<button class="btn secondary" id="zoom-other-cancel" type="button">Cancel</button><button class="btn primary" id="zoom-other-apply" type="button">Apply</button>`);
    const cancel = $('#zoom-other-cancel');
    if (cancel) cancel.onclick = () => ctx.closeModal?.();
    const error = $('#zoom-other-error');
    const field = $('#zoom-other-value');
    if (field && error) field.addEventListener('input', () => { error.hidden = true; error.textContent = ''; });
    const apply = () => {
      const result = parseZoomPercent(field?.value);
      if (!result.ok) {
        if (error) { error.textContent = result.error; error.hidden = false; }
        field?.focus?.();
        return;
      }
      ctx.setZoom?.(result.value);
      ctx.closeModal?.();
    };
    const button = $('#zoom-other-apply');
    if (button) button.onclick = apply;
    if (field) {
      field.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); apply(); } });
      win.requestAnimationFrame?.(() => { field.focus(); field.select?.(); });
    }
  }

  function openAboutDialog() {
    const versionText = $('.inspector-footer span')?.textContent?.trim() || 'Formularly';
    ctx.openModal('About Formularly', `<div class="guide-section about-dialog">
      <div class="about-brand"><div class="brand-mark" aria-hidden="true"><span>e</span><sup>iπ</sup></div><div><h3>Formularly</h3><p class="muted">${esc(versionText)}</p></div></div>
      <p>Formularly is a free, open-source WYSIWYG mathematical and chemical equation editor with embedded equation objects for Word and PowerPoint, live LaTeX, symbolic solving, graphing, chemistry and handwriting recognition.</p>
      <p>Released under the MIT License, with the same equation engine in the browser, the desktop window and the command line.</p>
    </div>`, `<button class="btn primary" data-close-modal type="button">Close</button>`);
  }

  function viewInWolframAlpha() {
    const editor = state.editor;
    const selected = editor?.hasSelection?.() ? editor.getSelectionLatex?.() : '';
    const latex = selected || editor?.getLatex?.() || '';
    if (!latex.trim()) { toast('Write an equation first', 'info', 1600); return false; }
    const url = `https://www.wolframalpha.com/input?i=${encodeURIComponent(latex)}`;
    const opened = win.open(url, '_blank');
    if (opened) { try { opened.opener = null; } catch { /* */ } }
    else toast('The browser blocked the Wolfram Alpha window — allow pop-ups for Formularly', 'error', 4200);
    return true;
  }

  // -------------------------------------------------------------------------
  // Menu definitions
  // -------------------------------------------------------------------------
  function openDocumentsItems() {
    return store.list().map(target => {
      const name = documentLabel(target);
      const suffix = target.dirty ? ' •' : '';
      return {
        id: `open-doc-${target.id}`,
        label: `${name}${suffix}`,
        type: 'radio',
        checked: () => store.activeId === target.id,
        title: target.path || name,
        action: () => switchToDocument(target.id),
      };
    });
  }

  const editEnabled = () => hasContent();

  const FILE_MENU = {
    id: 'file',
    label: 'File',
    order: 10,
    items: [
      { id: 'app-new', label: 'New', command: 'app.new' },
      { id: 'app-open', label: 'Open…', command: 'app.open' },
      { id: 'app-close', label: 'Close', command: 'app.close' },
      { type: 'separator' },
      { id: 'app-save', label: 'Save', command: 'app.save' },
      { id: 'app-save-as', label: 'Save As…', action: () => saveDocumentAs() },
      { type: 'separator' },
      { id: 'app-print', label: 'Print…', command: 'app.print' },
      { type: 'separator' },
      { id: 'app-exit', label: 'Exit', command: 'app.exit' },
    ],
  };

  const EDIT_MENU = {
    id: 'edit',
    label: 'Edit',
    order: 20,
    items: [
      { id: 'edit-undo', label: 'Undo', command: 'editor.undo', disabled: () => !state.canUndo, title: 'Undo the last edit in the equation.' },
      { id: 'edit-redo', label: 'Redo', command: 'editor.redo', preferredCombo: detectPlatform() === 'mac' ? 'Mod+Shift+Z' : 'Mod+Y', disabled: () => !state.canRedo, title: 'Redo the last undone edit.' },
      { type: 'separator' },
      { id: 'edit-cut', label: 'Cut', command: 'edit.cut', disabled: () => !editEnabled() },
      { id: 'edit-copy', label: 'Copy', command: 'edit.copy', disabled: () => !editEnabled() },
      { id: 'edit-paste', label: 'Paste', command: 'edit.paste' },
      { id: 'edit-clear', label: 'Clear', action: () => clearDocument(), disabled: () => !editEnabled() },
      { type: 'separator' },
      { id: 'edit-insert-symbol', label: 'Insert Symbol…', action: () => openInsertSymbolDialog() },
      { id: 'edit-math-input', label: 'Open Math Input Panel…', command: 'app.mathInput' },
      { type: 'separator' },
      { id: 'edit-select-all', label: 'Select All', command: 'edit.selectAll' },
    ],
  };

  const zoomItem = (label, zoom, command = null) => ({
    id: `view-zoom-${Math.round(zoom * 100)}`,
    label,
    type: 'radio',
    ...(command ? { command } : {}),
    checked: () => Math.abs((state.zoom || 1) - zoom) < 0.001,
    ...(command ? {} : { action: () => { ctx.setZoom?.(zoom); } }),
  });

  const viewToggle = (id, label, command, key) => ({
    id,
    label,
    type: 'checkbox',
    command,
    checked: () => !!currentView[key],
  });

  const VIEW_MENU = {
    id: 'view',
    label: 'View',
    order: 30,
    items: () => [
      {
        id: 'view-zoom',
        label: 'Zoom',
        type: 'submenu',
        items: [
          { id: 'view-zoom-in', label: 'Zoom In', action: () => ctx.setZoom?.(Math.min(ZOOM_MAX, (state.zoom || 1) + 0.1)) },
          { id: 'view-zoom-out', label: 'Zoom Out', action: () => ctx.setZoom?.(Math.max(ZOOM_MIN, (state.zoom || 1) - 0.1)) },
          { id: 'view-zoom-reset', label: 'Reset to 100%', action: () => ctx.setZoom?.(1) },
          { type: 'separator' },
          zoomItem('100%', 1, 'view.zoom100'),
          zoomItem('150%', 1.5),
          zoomItem('200%', 2, 'view.zoom200'),
          zoomItem('300%', 3),
          zoomItem('400%', 4, 'view.zoom400'),
          zoomItem('800%', 8, 'view.zoom800'),
          { type: 'separator' },
          { id: 'view-zoom-other', label: 'Other…', action: () => openZoomDialog() },
        ],
      },
      viewToggle('view-show-all', 'Show All', 'view.showAll', 'showAll'),
      viewToggle('view-show-nesting', 'Show Nesting', 'view.showNesting', 'showNesting'),
      { type: 'separator' },
      viewToggle('view-symbol-palettes', 'Symbol Palettes', 'view.symbolPalettes', 'symbolPalettes'),
      viewToggle('view-template-palettes', 'Template Palettes', 'view.templatePalettes', 'templatePalettes'),
      viewToggle('view-small-bar', 'Small Bar', 'view.smallBar', 'smallBar'),
      viewToggle('view-large-tabbed-bar', 'Large Tabbed Bar', 'view.largeTabbedBar', 'largeTabbedBar'),
      viewToggle('view-small-tabbed-bar', 'Small Tabbed Bar', 'view.smallTabbedBar', 'smallTabbedBar'),
      viewToggle('view-toolbar', 'Toolbar', 'view.toolbar', 'toolbar'),
      viewToggle('view-ruler', 'Ruler', 'view.ruler', 'ruler'),
      { type: 'separator' },
      { id: 'view-wolfram', label: 'View in Wolfram Alpha', action: () => viewInWolframAlpha() },
      { type: 'separator' },
      { id: 'view-open-header', label: 'Open documents', disabled: true },
      ...openDocumentsItems(),
    ],
  };

  const HELP_MENU = {
    id: 'help',
    label: 'Help',
    order: 80,
    items: [
      { id: 'help-topics', label: 'Formularly Help', action: () => ctx.openHelpModal?.() },
      { id: 'help-shortcuts', label: 'Keyboard Shortcuts', action: () => ctx.openShortcutsModal?.() },
      { type: 'separator' },
      { id: 'help-office', label: 'Word & PowerPoint Setup', action: () => ctx.openOfficeGuide?.() },
      { type: 'separator' },
      { id: 'help-about', label: 'About Formularly', action: () => openAboutDialog() },
    ],
  };

  // -------------------------------------------------------------------------
  // Menu bar installation and command dispatch
  // -------------------------------------------------------------------------
  function resolveShortcut(raw) {
    const registry = state.shortcutRegistry;
    const platform = registry?.platform || detectPlatform();
    const commandId = raw?.command || raw?.shortcutId;
    if (commandId && registry?.has?.(commandId)) {
      const entry = registry.get(commandId);
      if (raw.preferredCombo) {
        try {
          const wanted = comboId(parseCombo(raw.preferredCombo, registry.platform));
          const match = entry.combos.find(combo => combo.comboId === wanted);
          if (match) return formatMenuCombo(match.parsed, registry.platform);
        } catch { /* use the first binding */ }
      }
      return entry.combos[0] ? formatMenuCombo(entry.combos[0].parsed, platform) : '';
    }
    const value = raw?.shortcut;
    const first = Array.isArray(value) ? value[0] : value;
    if (!first) return '';
    // Menu entries without a command of their own write the Windows key.
    const text = platform === 'mac' ? String(first).replace(/\bCtrl\+/g, String(first).includes(',') ? '⌃' : 'Mod+') : String(first);
    try { return formatMenuCombo(text, platform); }
    catch { return text; }
  }

  function runMenuCommand(command, raw, event) {
    const registry = state.shortcutRegistry;
    if (registry?.has?.(command)) {
      return registry.run(command, { event, inEditable: false });
    }
    return false;
  }

  const container = $('#menubar');
  const menuBar = new MenuBar({
    container: container || doc.createElement('div'),
    document: doc,
    window: win,
    resolveShortcut,
    runCommand: runMenuCommand,
    onError: error => toast(`Menu command failed: ${error?.message || error}`, 'error', 4200),
  });
  if (!container) {
    const fallback = doc.createElement('nav');
    fallback.id = 'menubar';
    fallback.className = 'menubar';
    doc.body.insertBefore(fallback, doc.body.firstChild);
    menuBar.container = fallback;
  }
  menuBar.registerMenu(FILE_MENU);
  menuBar.registerMenu(EDIT_MENU);
  menuBar.registerMenu(VIEW_MENU);
  menuBar.registerMenu(HELP_MENU);
  menuBar.mount();

  const menuApi = {
    bar: menuBar,
    registerMenu: definition => { menuBar.registerMenu(definition); return menuApi; },
    registerMenus: definitions => {
      for (const definition of definitions || []) menuBar.registerMenu(definition);
      return menuApi;
    },
    registerSuite: (suite, orders) => {
      menuBar.registerSuite(suite, { format: 40, style: 50, size: 60, preferences: 70, ...(orders || {}) });
      return menuApi;
    },
    unregisterMenu: id => menuBar.unregisterMenu(id),
    registerCommand: (id, handler) => menuBar.registerCommand(id, handler),
    open: id => menuBar.open(id),
    close: () => menuBar.close({ restoreFocus: true }),
    refresh: () => menuBar.refresh(),
    isOpen: () => menuBar.isOpen(),
    openMenuId: () => menuBar.openMenuId(),
    menuIds: () => menuBar.menuIds(),
    resolveShortcut,
  };
  win.FormularlyMenu = menuApi;

  // -------------------------------------------------------------------------
  // Initial document and global hooks
  // -------------------------------------------------------------------------
  const initial = store.add({
    title: $('#doc-title')?.value || UNTITLED_TITLE,
    ast: A.clone(state.editor.doc),
    latex: state.editor.getLatex(),
    description: $('#alt-text')?.value || '',
    style: editorStyle(),
    dirty: false,
  });
  initial.baseline = documentSnapshot(initial);
  initial.dirty = false;
  state.editor.history = [];
  state.editor.future = [];
  state.editor.onHistory?.({ canUndo: false, canRedo: false });

  win.addEventListener?.('beforeunload', event => {
    if (allowUnload) return undefined;
    syncEditorSnapshot();
    refreshDirty();
    if (store.dirtyDocuments().length) {
      event.preventDefault();
      event.returnValue = '';
      return '';
    }
    return undefined;
  });

  function documentSummary() {
    const target = store.active;
    if (!target) return null;
    return {
      id: target.id,
      name: target.name,
      path: target.path,
      title: target.title,
      dirty: target.dirty,
      method: target.method,
      savedAt: target.savedAt,
      hasHandle: !!target.handle,
      hasNativeHandle: typeof target.handle?.createWritable === 'function',
    };
  }

  const api = {
    store,
    menuBar,
    menuApi,
    viewState: () => ({ ...currentView }),
    applyViewState,
    toggleViewPart,
    renderOverlays,
    renderRuler,
    ensureViewBars,
    newDocument,
    openDocument,
    openFileObject,
    switchToDocument,
    saveDocument,
    saveDocumentAs,
    closeDocument,
    closeWindow,
    exitApplication,
    printDocument,
    copy: copySelection,
    cut: cutSelection,
    paste: pasteIntoEditor,
    clear: clearDocument,
    selectAll,
    openInsertSymbolDialog,
    openMathInputPanel,
    viewInWolframAlpha,
    documentChanged,
    titleChanged: documentChanged,
    descriptionChanged: documentChanged,
    updateDocumentStatus,
    zoomChanged: () => { renderRuler(); renderOverlays(); },
    refresh: () => menuBar.refresh(),
    syncEditorSnapshot,
    documentSummary,
    resolveShortcut,
  };

  const host = {
    getState: () => state,
    toast,
    openModal: ctx.openModal,
    closeModal: ctx.closeModal,
    downloadBlob: ctx.downloadBlob,
    copyText: ctx.copyText,
    openShortcutsModal: ctx.openShortcutsModal,
    saveUiPrefs: ctx.saveUiPrefs || (() => {}),
    applyUiPrefs: ctx.applyUiPrefs || (() => {}),
    applyEquationPrefs: ctx.applyPreferences || (() => {}),
    applyPresetToEditor: ctx.applyPreferences || (() => {}),
    setDisplayStyle: inline => ctx.applyDisplayStyle?.(inline, { history: true }),
    refreshStatus: () => ctx.updateStatus?.(),
    window: win,
    document: doc,
  };
  win.Formularly = Object.assign(win.Formularly || {}, {
    menuBar: menuApi,
    host,
    mountFormatMenus: suite => { menuApi.registerSuite(suite); return menuApi; },
    documents: store,
    documentState: documentSummary,
    newDocument,
    openDocument,
    openFileObject,
    saveDocument,
    saveAs: saveDocumentAs,
    closeDocument,
    closeWindow,
    printDocument,
    exitApplication,
    toggleViewPart,
    viewState: () => ({ ...currentView }),
    applyViewState,
    insertSymbol: openInsertSymbolDialog,
    openMathInputPanel,
    openFocusWindow: () => {
      try {
        const url = new win.URL(win.location.href);
        url.searchParams.set('focus', 'equation');
        url.hash = '';
        return win.open(url.toString(), 'formularly-equation', 'width=1180,height=820');
      } catch {
        return win.open('?focus=equation', 'formularly-equation', 'width=1180,height=820');
      }
    },
  });

  const equationApi = win.EquationEditor?.api;
  if (equationApi) {
    equationApi.files = {
      save: saveDocument,
      saveAs: saveDocumentAs,
      open: openDocument,
      openFileObject,
      newDocument,
      close: closeDocument,
      print: printDocument,
      exit: exitApplication,
      store,
      service: fileService,
    };
    equationApi.menus = menuApi;
    equationApi.view = {
      state: () => ({ ...currentView }),
      toggle: toggleViewPart,
      apply: applyViewState,
    };
    equationApi.document = {
      store,
      state: documentSummary,
      sync: syncEditorSnapshot,
    };
    equationApi.dialogs = {
      insertSymbol: openInsertSymbolDialog,
      mathInput: openMathInputPanel,
    };
  }

  applyViewState();
  updateDocumentStatus();
  return api;
}

export default { installAppMenus };
