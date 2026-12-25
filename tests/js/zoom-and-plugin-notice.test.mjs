/**
 * Zoom presets up to 800%, the Other… dialog range and validation, the
 * Ctrl+1 / Ctrl+2 / Ctrl+4 / Ctrl+8 shortcuts, and the one-time plugin load
 * notice.
 *
 * Run with `node --test tests/js/zoom-and-plugin-notice.test.mjs`.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { installDom, ShimEvent } from './dom-shim.mjs';
import { setFontMetrics } from '../../app/js/core/metrics.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installAppMenus } from '../../app/js/ui/app-menus.js';
import { DEFAULT_EQP } from '../../app/js/core/preferences.js';
import { ShortcutRegistry, parseCombo, comboId } from '../../app/js/core/keyboard.js';
import { DEFAULT_APP_SHORTCUTS, APP_SHORTCUT_GROUPS, installAppShortcuts } from '../../app/js/core/shortcut-map.js';
import {
  ZOOM_MIN_PERCENT, ZOOM_MAX_PERCENT, ZOOM_MIN, ZOOM_MAX, clampZoom, parseZoomPercent,
} from '../../app/js/core/zoom.js';
import { createPluginAnnouncer } from '../../app/js/core/plugin-notice.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const read = rel => readFileSync(path.join(ROOT, rel), 'utf8');
const metrics = JSON.parse(read('app/data/font-metrics.json'));
setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') globalThis.window = { addEventListener() {}, removeEventListener() {} };
if (typeof globalThis.getComputedStyle !== 'function') globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });

// ---------------------------------------------------------------------------
// Zoom range and parsing
// ---------------------------------------------------------------------------
test('zoom limits run from 25% to 800% and clamp invalid values', () => {
  assert.equal(ZOOM_MIN_PERCENT, 25);
  assert.equal(ZOOM_MAX_PERCENT, 800);
  assert.equal(ZOOM_MIN, 0.25);
  assert.equal(ZOOM_MAX, 8);
  assert.equal(clampZoom(1), 1);
  assert.equal(clampZoom(3), 3);
  assert.equal(clampZoom(4), 4);
  assert.equal(clampZoom(8), 8);
  assert.equal(clampZoom(9), 8);
  assert.equal(clampZoom(0.1), 0.25);
  assert.equal(clampZoom('nonsense'), 1);
  assert.equal(clampZoom(undefined), 1);
});

test('the Zoom percentage parser accepts 25–800% and reports anything else', () => {
  assert.deepEqual(parseZoomPercent('150'), { ok: true, value: 1.5, percent: 150 });
  assert.deepEqual(parseZoomPercent(' 25 '), { ok: true, value: 0.25, percent: 25 });
  assert.deepEqual(parseZoomPercent('800'), { ok: true, value: 8, percent: 800 });
  for (const bad of ['', '   ', 'abc', '24', '801', '-5', '0']) {
    const result = parseZoomPercent(bad);
    assert.equal(result.ok, false, `${JSON.stringify(bad)} is refused`);
    assert.match(result.error, /25% and 800%/, result.error);
  }
});

// ---------------------------------------------------------------------------
// Editor renders at 800%
// ---------------------------------------------------------------------------
test('the editor zooms to 800% and clamps the zoom range', () => {
  const doc = installDom();
  const mount = doc.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  editor.setLatex('x^2 + 1 = 0', { silent: true });
  editor.setZoom(8);
  assert.equal(editor.opts.zoom, 8);
  assert.equal(editor.fontSize, 256);
  const wide = /width="(\d+)"/.exec(editor.svg);
  const high = /height="(\d+)"/.exec(editor.svg);
  assert.ok(Number(wide[1]) > 1000, `800% renders the full-size SVG (width ${wide[1]})`);
  assert.ok(Number(high[1]) > 350, `800% renders the full-size SVG (height ${high[1]})`);
  editor.setZoom(99);
  assert.equal(editor.opts.zoom, 8, 'zoom stops at 800%');
  editor.setZoom(0.01);
  assert.equal(editor.opts.zoom, 0.25, 'zoom stops at 25%');
  // The zoomed SVG takes its rendered size (the editor scrolls instead of
  // shrinking it) and the minimum wrap measure keeps high zoom readable.
  const css = read('app/styles/main.css');
  const rule = css.split('\n').find(line => line.startsWith('.equation-editor .eqe-editor-svg'));
  assert.ok(rule, 'editor SVG rule exists');
  assert.ok(!/max-height\s*:\s*310px/.test(rule), 'no 310px cap hides high zoom');
  assert.ok(!/max-width\s*:\s*100%/.test(rule), 'no max-width shrinks the zoomed SVG');
  assert.ok(/margin\s*:\s*auto/.test(rule), 'centred SVG stays scrollable when it overflows');
});

// ---------------------------------------------------------------------------
// Shortcuts and View → Zoom menu
// ---------------------------------------------------------------------------
function keyEvent(init = {}) {
  return {
    key: '', code: '', ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
    defaultPrevented: false, cancelable: true,
    preventDefault() { this.defaultPrevented = true; },
    stopPropagation() {},
    ...init,
  };
}

test('Ctrl+1, Ctrl+2, Ctrl+4 and Ctrl+8 set the zoom presets', () => {
  const defs = new Map(DEFAULT_APP_SHORTCUTS.map(def => [def.id, def]));
  const expected = { 'view.zoom100': ['Mod+1', 1], 'view.zoom200': ['Mod+2', 2], 'view.zoom400': ['Mod+4', 4], 'view.zoom800': ['Mod+8', 8] };
  for (const [id, [combo, value]] of Object.entries(expected)) {
    const def = defs.get(id);
    assert.ok(def, `${id} is defined`);
    assert.deepEqual(def.combos, [combo], `${id} uses ${combo}`);
    assert.equal(def.group, 'View');
  }
  const registry = new ShortcutRegistry({ platform: 'win', groupOrder: APP_SHORTCUT_GROUPS });
  const calls = [];
  const handlers = Object.fromEntries(DEFAULT_APP_SHORTCUTS.map(def => [def.command, () => { calls.push(def.command); return true; }]));
  installAppShortcuts(registry, handlers);
  // No conflicts anywhere, including the new zoom commands.
  for (const def of DEFAULT_APP_SHORTCUTS) {
    const check = registry.checkBinding(def.id, def.combos);
    assert.equal(check.ok, true, `${def.id}: ${check.error || ''}`);
  }
  assert.equal(registry.get('view.zoom400').combos[0].comboId, comboId(parseCombo('Ctrl+4', 'win')));
  assert.equal(registry.handleKeydown(keyEvent({ key: '4', code: 'Digit4', ctrlKey: true }), { scopes: ['global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: '8', code: 'Digit8', ctrlKey: true }), { scopes: ['global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: '1', code: 'Digit1', ctrlKey: true }), { scopes: ['global'] }), true);
  assert.equal(registry.handleKeydown(keyEvent({ key: '2', code: 'Digit2', ctrlKey: true }), { scopes: ['global'] }), true);
  assert.deepEqual(calls, ['zoom400', 'zoom800', 'zoom100', 'zoom200']);
});

function makeMenusHost() {
  const doc = installDom();
  const add = (tag, id) => { const el = doc.createElement(tag); if (id) el.id = id; doc.body.appendChild(el); return el; };
  add('div', 'menubar');
  const title = add('input', 'doc-title'); title.value = '';
  add('input', 'alt-text');
  add('button', 'style-display');
  add('button', 'style-inline');
  add('span', 'save-state');
  const win = {
    localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
    addEventListener() {}, removeEventListener() {}, navigator: {},
  };
  let zoom = 1;
  let modal = null;
  let closed = 0;
  const state = {
    zoom: 1,
    editor: { doc: { type: 'math', children: [] }, fontSize: 32, getLatex() { return ''; }, render() {}, mount: null },
    prefs: { ...DEFAULT_EQP }, uiPrefs: {},
  };
  const setZoom = value => { zoom = clampZoom(value); state.zoom = zoom; };
  const api = installAppMenus({
    state, document: doc, window: win,
    $: sel => doc.querySelector(sel), $$: sel => [...doc.querySelectorAll(sel)],
    esc: s => String(s ?? ''), toast: () => {},
    openModal: (modalTitle, html, footer = '') => {
      modal = { title: modalTitle, html, footer };
      const body = doc.createElement('div'); body.id = 'modal-body'; doc.body.appendChild(body); body.innerHTML = html;
      const foot = doc.createElement('div'); foot.id = 'modal-footer'; doc.body.appendChild(foot); foot.innerHTML = footer;
    },
    closeModal: () => { closed += 1; },
    copyText: async () => {}, downloadBlob: () => {}, openHelpModal: () => {}, openShortcutsModal: () => {},
    openOfficeGuide: () => {}, openPrefsModal: () => {}, applyPreferences: () => {}, applyDisplayStyle: () => {},
    updateInspectorPreview: () => {}, updateStatus: () => {}, saveUiPrefs: () => {}, applyUiPrefs: () => {},
    setZoom, getZoom: () => state.zoom, copyEquation: () => {}, readClipboardEquation: async () => null,
  });
  // Wire the command ids used by the menu items to the same zoom setter.
  const registry = new ShortcutRegistry({ platform: 'win', groupOrder: APP_SHORTCUT_GROUPS });
  installAppShortcuts(registry, {
    zoom100: () => setZoom(1), zoom200: () => setZoom(2), zoom400: () => setZoom(4), zoom800: () => setZoom(8),
  });
  state.shortcutRegistry = registry;
  const viewMenu = () => api.menuBar._menus.find(menu => menu.id === 'view').items();
  const zoomItems = () => viewMenu().find(item => item.id === 'view-zoom').items;
  const item = id => zoomItems().find(entry => entry.id === id);
  return { doc, api, state, setZoom, registry, modal: () => modal, closed: () => closed, zoomItems, item };
}

test('View → Zoom lists 400% and 800% with their shortcuts and sets them', () => {
  const h = makeMenusHost();
  const labels = h.zoomItems().filter(entry => entry.type !== 'separator').map(entry => entry.label);
  assert.deepEqual(labels, ['Zoom In', 'Zoom Out', 'Reset to 100%', '100%', '150%', '200%', '300%', '400%', '800%', 'Other…']);
  assert.equal(h.item('view-zoom-400').command, 'view.zoom400');
  assert.equal(h.item('view-zoom-800').command, 'view.zoom800');
  for (const [id, zoom] of [['view-zoom-400', 4], ['view-zoom-800', 8]]) {
    h.api.menuBar._invoke(h.item(id), {});
    assert.equal(h.state.zoom, zoom);
  }
  // Zoom In / Zoom Out / Reset keep working around the enlarged range.
  h.api.menuBar._invoke(h.item('view-zoom-in'), {});
  assert.equal(h.state.zoom, 8, 'Zoom In stops at 800%');
  h.api.menuBar._invoke(h.item('view-zoom-reset'), {});
  assert.equal(h.state.zoom, 1);
  h.setZoom(0.25);
  h.api.menuBar._invoke(h.item('view-zoom-out'), {});
  assert.equal(h.state.zoom, 0.25, 'Zoom Out stops at 25%');
});

test('the Other… zoom dialog accepts up to 800% and refuses out-of-range values with a message', () => {
  const h = makeMenusHost();
  h.api.menuBar._invoke(h.item('view-zoom-other'), {});
  assert.equal(h.modal().title, 'Zoom');
  const field = h.doc.querySelector('#zoom-other-value');
  const error = h.doc.querySelector('#zoom-other-error');
  const apply = h.doc.querySelector('#zoom-other-apply');
  assert.ok(field && error && apply, 'dialog fields exist');
  assert.equal(field.getAttribute('min'), '25');
  assert.equal(field.getAttribute('max'), '800');
  assert.equal(field.getAttribute('step'), '5');
  assert.equal(error.hidden, true);
  assert.ok(h.modal().html.includes('Zoom percentage (25–800%)'));
  // A value above 800% is refused with a visible message; the dialog stays open.
  field.value = '801';
  apply.onclick();
  assert.equal(error.hidden, false);
  assert.match(error.textContent, /between 25% and 800%/);
  assert.equal(h.state.zoom, 1, 'zoom is not changed');
  assert.equal(h.closed(), 0, 'the dialog stays open for correction');
  // Typing hides the old message; 800% applies and closes the dialog.
  field.value = '800';
  field.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(error.hidden, true);
  apply.onclick();
  assert.equal(h.state.zoom, 8);
  assert.equal(h.closed(), 1);
  // Below 25% and non-numeric input are also refused visibly.
  h.api.menuBar._invoke(h.item('view-zoom-other'), {});
  const field2 = h.doc.querySelector('#zoom-other-value');
  const error2 = h.doc.querySelector('#zoom-other-error');
  const apply2 = h.doc.querySelector('#zoom-other-apply');
  for (const bad of ['24', 'abc', '']) {
    field2.value = bad;
    error2.hidden = true;
    apply2.onclick();
    assert.equal(error2.hidden, false, `${JSON.stringify(bad)} shows a message`);
    assert.match(error2.textContent, /25% and 800%/);
  }
  assert.equal(h.state.zoom, 8);
  field2.value = '150';
  apply2.onclick();
  assert.equal(h.state.zoom, 1.5);
});

test('the shell and zoom control carry the 800% range', () => {
  const html = read('app/index.html');
  const range = /<input id="zoom-range"[^>]*>/.exec(html);
  assert.ok(range, 'zoom slider exists');
  assert.ok(/min="25"/.test(range[0]) && /max="800"/.test(range[0]), range[0]);
  const app = read('app/js/app.js');
  for (const line of ['zoom100: () => applyEditorZoom(1)', 'zoom200: () => applyEditorZoom(2)', 'zoom400: () => applyEditorZoom(4)', 'zoom800: () => applyEditorZoom(8)']) {
    assert.ok(app.includes(line), `shortcut handler ${line}`);
  }
  assert.ok(app.includes('clampZoom('), 'applyEditorZoom uses the shared zoom clamp');
});

// ---------------------------------------------------------------------------
// Plugin load notice
// ---------------------------------------------------------------------------
test('a plugin load notice is shown once per plugin and never for the quiet start-up load', () => {
  const toasts = [];
  const announcer = createPluginAnnouncer({ toast: (message, kind) => toasts.push({ message, kind }) });
  assert.equal(announcer.announce({ id: 'physics-pack', name: 'Physics Pack' }), true);
  assert.equal(announcer.announce({ id: 'physics-pack', name: 'Physics Pack' }), false);
  assert.deepEqual(toasts, [{ message: 'Plugin loaded: Physics Pack', kind: 'success' }]);
  assert.equal(announcer.hasAnnounced('physics-pack'), true);
  assert.equal(announcer.announce({}), false, 'a manifest without an id is not announced');
  assert.equal(toasts.length, 1);

  const app = read('app/js/app.js');
  assert.ok(app.includes("import('../plugins/physics-pack.js')"), 'the bundled example is loaded at start-up');
  assert.match(app, /registerPlugin\(p,\s*\{\s*silent:\s*true\s*\}\)/, 'the bundled start-up load registers silently');
  assert.ok(app.includes('if (!options.silent) pluginAnnouncer.announce(manifest)'), 'only an explicit load announces');
  assert.ok(app.includes('pluginAnnouncer.announce(record.manifest)'), 'the plugin dialog announces user-loaded plugins');
  assert.ok(!/toast\(`Plugin loaded: \$\{record\.manifest\.name\}`/.test(app), 'no unconditional start-up toast');
  assert.ok(!/toast\(`Plugin loaded: \$\{manifest\.name\}`/.test(app), 'no unconditional registration toast');
  const bundled = read('app/plugins/physics-pack.js');
  assert.ok(!/api\.toast/.test(bundled), 'the bundled example does not toast on every new window');
});
