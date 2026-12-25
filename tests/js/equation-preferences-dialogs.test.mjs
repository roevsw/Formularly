import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex } from '../../app/js/core/latex.js';
import { DEFAULT_EQP, parseEqp, serializeEqp, mergeEqp, SPACING_UNITS } from '../../app/js/core/preferences.js';
import {
  SPACING_CATALOG, SPACING_GROUPS, SIZE_CATALOG, SIZE_INCREMENT, STYLE_CATALOG, STYLE_SIMPLE_GROUPS,
  FENCE_PLACEMENTS, FENCE_GROUPS, PLACEMENT_FIELDS, spacingEntry, spacingUnit,
} from '../../app/js/core/pref-catalog.js';
import { spacingPicture, fencePlacementPicture } from '../../app/js/core/pref-pictures.js';
import { FALLBACK_FONTS, enumerateInstalledFonts, fontListWithCurrent } from '../../app/js/ui/installed-fonts.js';
import * as F from '../../app/js/core/format-core.js';
import { ShortcutRegistry, parseCombo, comboId } from '../../app/js/core/keyboard.js';
import { DEFAULT_APP_SHORTCUTS, APP_SHORTCUT_GROUPS, installAppShortcuts } from '../../app/js/core/shortcut-map.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installEditorSelection } from '../../app/js/ui/editor-selection.js';
import { createFormatMenuSuite } from '../../app/js/ui/menu-format.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') globalThis.window = { addEventListener() {}, removeEventListener() {} };
if (typeof globalThis.getComputedStyle !== 'function') globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });

const clone = value => JSON.parse(JSON.stringify(value));

function makeEditor(latex = null) {
  const doc = installDom();
  const mount = doc.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32, functions: [...F.DEFAULT_FUNCTIONS] });
  if (latex != null) editor.setLatex(latex, { silent: true });
  installEditorSelection(editor);
  return { editor, mount, doc };
}

/** A window/document harness for the Format menu dialogs (modal containers live in the shim document). */
function makeDialogHost(options = {}) {
  const doc = installDom();
  const modalBody = doc.createElement('div');
  modalBody.id = 'modal-body';
  doc.body.appendChild(modalBody);
  const state = {
    prefs: clone(options.prefs || DEFAULT_EQP),
    newEquationPrefs: clone(options.newEquationPrefs || DEFAULT_EQP),
    uiPrefs: options.uiPrefs || {},
    editor: options.editor || null,
    objectSettings: null,
  };
  const applied = [];
  const toasts = [];
  let modal = null;
  let closed = 0;
  let saved = 0;
  let uiApplied = 0;
  const host = {
    document: doc,
    window: options.window || { navigator: {}, addEventListener() {}, removeEventListener() {} },
    getState: () => state,
    toast: (message, kind = 'info') => toasts.push({ message, kind }),
    openModal: (title, html, footer = '', opts = {}) => {
      modal = { title, html, footer, opts };
      modalBody.innerHTML = html;
      modalFooter().innerHTML = footer || '';
    },
    closeModal: () => { closed += 1; modalBody.innerHTML = ''; modalFooter().innerHTML = ''; },
    applyEquationPrefs: opts => { applied.push(opts || {}); },
    applyUiPrefs: () => { uiApplied += 1; },
    saveUiPrefs: () => { saved += 1; },
    refreshStatus: () => {},
    setDisplayStyle: () => {},
    translate: options.translate || null,
  };
  const modalFooter = () => doc.getElementById('modal-footer');
  const footerEl = doc.createElement('div');
  footerEl.id = 'modal-footer';
  doc.body.appendChild(footerEl);
  const suite = createFormatMenuSuite(host);
  const byId = id => doc.getElementById(id);
  const $all = sel => [...doc.querySelectorAll(sel)];
  return {
    suite, doc, state, byId, $all, applied, toasts,
    modal: () => modal,
    stats: () => ({ closed, saved, uiApplied }),
  };
}

function setInput(el, value) {
  el.value = String(value);
  el.dispatchEvent(new ShimEvent('input', { bubbles: true }));
}

function clickCheckbox(el, on) {
  el.checked = !!on;
  if (on) el.setAttribute('checked', ''); else el.removeAttribute('checked');
  el.dispatchEvent(new ShimEvent('change', { bubbles: true }));
}

// ---------------------------------------------------------------------------
// Spacing catalogue: plain names, units and pictures
// ---------------------------------------------------------------------------
test('the spacing catalogue lists the classic editor\'s thirty values and the user placement values with plain names and units', () => {
  const keys = SPACING_CATALOG.map(entry => entry.key);
  assert.equal(new Set(keys).size, keys.length, 'no key is listed twice');
  assert.equal(keys.length, Object.keys(DEFAULT_EQP.spacing).length, 'every spacing preference is in the dialog');
  const classicThirty = ['LineSpacing', 'MatrixRowSpacing', 'MatrixColSpacing', 'SuperscriptHeight', 'SubscriptDepth', 'SubSupGap', 'LimHeight', 'LimDepth', 'LimLineSpacing', 'NumerHeight', 'DenomDepth', 'FractBarOver', 'FractBarThick', 'SubFractBarThick', 'FractGap', 'FenceOver', 'OperSpacing', 'NonOperSpacing', 'CharWidth', 'MinGap', 'VertRadGap', 'HorizRadGap', 'RadWidth', 'EmbellGap', 'PrimeHeight', 'BoxStrokeThick', 'StrikeThruThick', 'MatrixLineThick', 'RadStrokeThick', 'HorizFenceGap'];
  for (const key of classicThirty) assert.ok(keys.includes(key), `${key} is shown`);
  for (const entry of SPACING_CATALOG) {
    assert.ok(entry.label && entry.label.length >= 3, `${entry.key} has a plain name`);
    assert.ok(!/^[A-Z][A-Za-z]+$/.test(entry.label), `the label of ${entry.key} is words, not the internal key (${entry.label})`);
    assert.notEqual(entry.label, entry.key, `${entry.key} shows a plain name`);
    assert.ok(entry.hint && entry.hint.length > 10, `${entry.key} explains what it measures`);
    const unit = spacingUnit(entry.key);
    assert.ok(['%', 'em', '% of normal'].includes(unit), `${entry.key} has a unit (${unit})`);
  }
  assert.equal(spacingUnit('OperSpacing'), '% of normal');
  assert.equal(spacingUnit('IntegralUpperGap'), 'em');
  assert.equal(spacingUnit('IntegralInlineBodyGap'), 'em');
  assert.equal(spacingUnit('SuperscriptHeight'), '%');
  assert.equal(SPACING_UNITS.IntegralBodyGap, 'em');
  // The chosen integral placement is the factory look, display and inline alike.
  assert.equal(DEFAULT_EQP.spacing.IntegralUpperGap, 0.03);
  assert.equal(DEFAULT_EQP.spacing.IntegralUpperHeight, 0.35);
  assert.equal(DEFAULT_EQP.spacing.IntegralLowerGap, 0.06);
  assert.equal(DEFAULT_EQP.spacing.IntegralLowerShift, 0);
  assert.equal(DEFAULT_EQP.spacing.IntegralBodyGap, 0.16);
  assert.equal(DEFAULT_EQP.spacing.IntegralInlineUpperGap, 0.03);
  assert.equal(DEFAULT_EQP.spacing.IntegralInlineUpperHeight, 0.35);
  assert.equal(DEFAULT_EQP.spacing.IntegralInlineBodyGap, 0.16);
  // Every value belongs to exactly one group.
  const grouped = SPACING_GROUPS.flatMap(group => group.keys);
  assert.deepEqual([...grouped].sort(), [...keys].sort());
  // Every value has its own picture with a highlighted measure.
  for (const key of keys) {
    const svg = spacingPicture(key);
    assert.ok(svg.startsWith('<svg') && svg.includes('fmt-pic-m'), `${key} has a measuring picture`);
  }
});

test('the sizes, styles and fence catalogues carry the factory values and groups', () => {
  assert.equal(SIZE_CATALOG.length, 7);
  const factory = Object.fromEntries(SIZE_CATALOG.map(def => [def.key, def.factory]));
  assert.deepEqual(factory, { Full: 12, Script: 58, ScriptScript: 42, Symbol: 150, SubSymbol: 100, User1: 75, User2: 150 });
  for (const def of SIZE_CATALOG) assert.ok(def.affects && def.affects.length > 8, `${def.key} says what it resizes`);
  assert.equal(SIZE_INCREMENT.factory, 1);
  assert.equal(STYLE_CATALOG.length, 11);
  assert.deepEqual(STYLE_SIMPLE_GROUPS.map(group => group.keys.length), [5, 4]);
  assert.equal(FENCE_PLACEMENTS.filter(p => p.classic).length, 3, 'The classic editor offers three placements');
  assert.equal(FENCE_GROUPS.length, 2, 'two groups of new fences');
  assert.equal(FENCE_GROUPS[0].prefKey, 'FencePointed');
  assert.equal(FENCE_GROUPS[1].prefKey, 'FenceOther');
  for (const placement of FENCE_PLACEMENTS) {
    const svg = fencePlacementPicture(placement.id);
    assert.ok(svg.startsWith('<svg') && svg.includes('stroke'), `${placement.id} has a picture`);
  }
});

// ---------------------------------------------------------------------------
// Define Spacing dialog
// ---------------------------------------------------------------------------
test('Define Spacing shows plain names, units and a picture for every value and applies with use-for-new', () => {
  const h = makeDialogHost();
  h.suite.dialogs.defineSpacing();
  assert.equal(h.modal().title, 'Define Spacing');
  const inputs = h.$all('[data-spacing-key]');
  assert.equal(inputs.length, 61, 'thirty classic values plus the user placement values');
  const body = h.modal().html;
  // Plain names, never the internal key, in the visible labels.
  assert.ok(body.includes('Line spacing'));
  assert.ok(body.includes('Upper limit gap from the hook'));
  assert.ok(body.includes('Inline space before the integrand'));
  assert.ok(body.includes('Space before the operand'));
  assert.ok(body.includes('Root index gap'));
  assert.ok(body.includes('Label gap'));
  assert.ok(body.includes('Fraction bar gap'));
  assert.ok(body.includes('Fence gap'));
  assert.ok(!/>SuperscriptHeight</.test(body), 'no internal key is shown as a label');
  // Units written next to each value.
  const row = key => h.$all(`[data-spacing-row="${key}"]`)[0];
  assert.ok(row('LineSpacing').textContent.includes('%'));
  assert.ok(row('IntegralUpperGap').textContent.includes('em'));
  assert.ok(row('OperSpacing').textContent.includes('% of normal'));
  // A picture per value.
  for (const entry of SPACING_CATALOG) {
    assert.ok(row(entry.key).querySelector('svg.fmt-pic'), `${entry.key} has a picture`);
  }
  // Factory values in the inputs.
  assert.equal(h.byId('fmt-sp-LineSpacing').value, '150');
  assert.equal(h.byId('fmt-sp-IntegralUpperHeight').value, '0.35');
  assert.equal(h.byId('fmt-sp-IntegralInlineBodyGap').value, '0.16');
  // Placement defaults for new equations are part of the dialog.
  const placementKeys = PLACEMENT_FIELDS.map(field => field.key);
  assert.deepEqual(placementKeys, ['IntegralLimits', 'IntegralInlineLimits', 'SumLimits']);
  for (const key of placementKeys) {
    const select = h.byId(`fmt-placement-${key}`);
    assert.ok(select, `${key} select present`);
    assert.deepEqual(select.querySelectorAll('option').map(o => o.value), ['beside', 'abovebelow']);
  }
  assert.ok(h.byId('fmt-spacing-defaults'), 'Factory settings button present');
  assert.ok(h.byId('fmt-spacing-save'), 'Apply button present');
  // Apply, current equation only (the box is not ticked).
  setInput(h.byId('fmt-sp-LineSpacing'), '170');
  setInput(h.byId('fmt-sp-IntegralUpperGap'), '0.05');
  setInput(h.byId('fmt-sp-SuperscriptHeight'), '50');
  h.byId('fmt-placement-SumLimits').value = 'beside';
  h.byId('fmt-spacing-save').click();
  assert.equal(h.state.prefs.spacing.LineSpacing, 170);
  assert.equal(h.state.prefs.spacing.IntegralUpperGap, 0.05);
  assert.equal(h.state.prefs.spacing.SuperscriptHeight, 50);
  assert.equal(h.state.prefs.placement.SumLimits, 'beside');
  assert.equal(h.state.newEquationPrefs.spacing.LineSpacing, 150, 'unticked: new-equation defaults are untouched');
  assert.equal(h.state.newEquationPrefs.placement.SumLimits, 'abovebelow');
  assert.deepEqual(h.applied.at(-1), { baseSize: false }, 'Apply redraws the equation');
  assert.equal(h.stats().closed, 1);
  // Ticked: the same values become the defaults for new equations too.
  h.suite.dialogs.defineSpacing();
  setInput(h.byId('fmt-sp-LineSpacing'), '190');
  setInput(h.byId('fmt-sp-IntegralInlineUpperHeight'), '0.4');
  clickCheckbox(h.byId('fmt-spacing-use-for-new'), true);
  h.byId('fmt-placement-IntegralLimits').value = 'abovebelow';
  h.byId('fmt-spacing-save').click();
  assert.equal(h.state.prefs.spacing.LineSpacing, 190);
  assert.equal(h.state.newEquationPrefs.spacing.LineSpacing, 190);
  assert.equal(h.state.newEquationPrefs.spacing.IntegralInlineUpperHeight, 0.4);
  assert.equal(h.state.newEquationPrefs.placement.IntegralLimits, 'abovebelow');
  // The use-for-new choice is remembered for the next dialog.
  assert.equal(h.state.uiPrefs.eqpUseForNew, true);
});

test('Define Spacing Factory settings restores the shipped values and rejects non-numbers', () => {
  const h = makeDialogHost();
  h.suite.dialogs.defineSpacing();
  setInput(h.byId('fmt-sp-LineSpacing'), '220');
  setInput(h.byId('fmt-sp-FenceGap'), '0.2');
  h.byId('fmt-placement-IntegralLimits').value = 'abovebelow';
  h.byId('fmt-spacing-defaults').click();
  assert.equal(h.byId('fmt-sp-LineSpacing').value, '150');
  assert.equal(h.byId('fmt-sp-FenceGap').value, '0.08');
  h.byId('fmt-spacing-save').click();
  assert.equal(h.state.prefs.spacing.LineSpacing, 150);
  assert.equal(h.state.prefs.spacing.FenceGap, 0.08);
  // A non-number is reported and nothing is saved.
  h.suite.dialogs.defineSpacing();
  h.byId('fmt-sp-LineSpacing').value = '';
  h.byId('fmt-spacing-save').click();
  assert.ok(h.toasts.at(-1).message.includes('Line spacing must be a number'), h.toasts.at(-1).message);
  assert.equal(h.stats().closed, 1, 'the dialog stays open for correction');
});

// ---------------------------------------------------------------------------
// Define Sizes dialog
// ---------------------------------------------------------------------------
test('Define Sizes shows the seven classic sizes, what each affects and a live preview', () => {
  const h = makeDialogHost();
  h.suite.dialogs.defineSizes();
  assert.equal(h.modal().title, 'Define Sizes');
  const expected = { Full: '12', Script: '58', ScriptScript: '42', Symbol: '150', SubSymbol: '100', User1: '75', User2: '150' };
  for (const [key, value] of Object.entries(expected)) {
    assert.equal(h.byId(`fmt-size-${key}`).value, value, `${key} factory value`);
    assert.ok(h.$all(`[data-size-row="${key}"]`)[0].textContent.includes('pt') || h.$all(`[data-size-row="${key}"]`)[0].textContent.includes('%'));
  }
  assert.equal(h.byId('fmt-size-SmallLargeIncr').value, '1');
  const row = h.$all('[data-size-row="Script"]')[0];
  assert.ok(row.textContent.includes('Superscripts and subscripts'), 'says what Subscript/Superscript resizes');
  assert.ok(row.textContent.includes('%'), 'shows the unit');
  assert.ok(h.byId('fmt-size-pt-Script').textContent.includes('58% = 6.96 pt'), h.byId('fmt-size-pt-Script').textContent);
  const preview = h.byId('fmt-sizes-preview');
  assert.ok(preview.innerHTML.includes('<svg'), 'preview drawn');
  const before = preview.innerHTML;
  setInput(h.byId('fmt-size-Script'), '80');
  assert.notEqual(preview.innerHTML, before, 'editing a value redraws the preview at once');
  assert.ok(h.byId('fmt-size-pt-Script').textContent.includes('9.6 pt'), h.byId('fmt-size-pt-Script').textContent);
  // Apply (unticked first): current equation only.
  setInput(h.byId('fmt-size-Full'), '14');
  setInput(h.byId('fmt-size-Script'), '65');
  setInput(h.byId('fmt-size-SmallLargeIncr'), '2');
  h.byId('fmt-sizes-save').click();
  assert.equal(h.state.prefs.sizes.Full.value, 14);
  assert.equal(h.state.prefs.sizes.Script.value, 65);
  assert.equal(h.state.prefs.sizes.SmallLargeIncr.value, 2);
  assert.equal(h.state.newEquationPrefs.sizes.Script.value, 58, 'unticked keeps new-equation sizes');
  assert.deepEqual(h.applied.at(-1), { baseSize: true }, 'Full size changes the equation size');
  // Ticked: new equations follow.
  h.suite.dialogs.defineSizes();
  setInput(h.byId('fmt-size-Symbol'), '170');
  clickCheckbox(h.byId('fmt-sizes-use-for-new'), true);
  h.byId('fmt-sizes-save').click();
  assert.equal(h.state.prefs.sizes.Symbol.value, 170);
  assert.equal(h.state.newEquationPrefs.sizes.Symbol.value, 170);
  // Factory settings puts the seven factory values back into the dialog.
  h.suite.dialogs.defineSizes();
  assert.equal(h.byId('fmt-size-Script').value, '65');
  h.byId('fmt-sizes-defaults').click();
  assert.equal(h.byId('fmt-size-Full').value, '12');
  assert.equal(h.byId('fmt-size-Script').value, '58');
  assert.equal(h.byId('fmt-size-ScriptScript').value, '42');
  assert.equal(h.byId('fmt-size-Symbol').value, '150');
  assert.equal(h.byId('fmt-size-SubSymbol').value, '100');
  assert.equal(h.byId('fmt-size-User1').value, '75');
  assert.equal(h.byId('fmt-size-User2').value, '150');
  h.byId('fmt-sizes-save').click();
  assert.equal(h.state.prefs.sizes.Script.value, 58);
});

// ---------------------------------------------------------------------------
// Define Styles dialog
// ---------------------------------------------------------------------------
test('Define Styles has Simple and Advanced views, Bold/Italic boxes, a font list and the language setting', async () => {
  const fonts = ['Alpha Serif', 'Beta Sans'];
  const windowObj = { navigator: { languages: ['de-DE', 'en-US'] }, queryLocalFonts: async () => fonts.map(family => ({ family })) };
  const h = makeDialogHost({ window: windowObj });
  h.suite.dialogs.defineStyles();
  assert.equal(h.modal().title, 'Define Styles');
  // Simple view first.
  assert.equal(h.byId('fmt-styles-simple-view').hidden, false);
  assert.equal(h.byId('fmt-styles-advanced-view').hidden, true);
  // The shipped styles use a text font for Text/Number and a maths font for Function/Variable/Vector,
  // so they do not fit the Simple pattern and its font boxes are blank until one is chosen.
  assert.equal(h.byId('fmt-style-simple-primary').value, '');
  assert.equal(h.byId('fmt-style-simple-greek').value, '');
  assert.equal(h.byId('fmt-style-simple-mixed').hidden, false);
  assert.ok(h.byId('fmt-style-simple-italic-variables').hasAttribute('checked'), 'italic variables ticked by factory');
  assert.ok(h.byId('fmt-style-simple-italic-greek').hasAttribute('checked'), 'italic lower-case Greek ticked by factory');
  // Font list from the installed fonts (the enumaration is asynchronous) plus the fallback list.
  const dataList = h.byId('fmt-style-fonts');
  assert.ok(dataList.innerHTML.includes('STIX Two Math'), 'fallback fonts in the datalist');
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.ok(dataList.innerHTML.includes('Alpha Serif'), 'installed fonts listed');
  assert.ok(h.byId('fmt-style-Text-list').querySelectorAll('option').some(o => o.value === 'Alpha Serif'));
  assert.ok(h.byId('fmt-style-font-source').textContent.includes('installed on this computer'));
  // Advanced view: the eleven styles each have a font list and Bold and Italic boxes.
  h.byId('fmt-styles-view-advanced').click();
  assert.equal(h.byId('fmt-styles-simple-view').hidden, true);
  assert.equal(h.byId('fmt-styles-advanced-view').hidden, false);
  assert.equal(h.$all('[data-style-key]').length, 11);
  assert.equal(h.byId('fmt-style-Vector').value, 'STIX Two Math');
  assert.ok(h.byId('fmt-style-Vector-bold').hasAttribute('checked'), 'Vector-Matrix is bold by factory');
  assert.ok(!h.byId('fmt-style-Vector-italic').hasAttribute('checked'));
  assert.ok(h.byId('fmt-style-Variable-italic').hasAttribute('checked'), 'Variable is italic by factory');
  assert.ok(h.byId('fmt-style-LCGreek-italic').hasAttribute('checked'), 'lower-case Greek is italic by factory');
  assert.ok(!h.byId('fmt-style-UCGreek-italic').hasAttribute('checked'));
  for (const def of STYLE_CATALOG) {
    assert.ok(h.byId(`fmt-style-${def.key}-list`), `${def.key} has an installed-font list`);
    assert.ok(h.byId(`fmt-style-${def.key}-bold`), `${def.key} has a Bold box`);
    assert.ok(h.byId(`fmt-style-${def.key}-italic`), `${def.key} has an Italic box`);
  }
  // Pick a font from the list: it fills the style's font box.
  const list = h.byId('fmt-style-Text-list');
  list.value = 'Alpha Serif';
  list.dispatchEvent(new ShimEvent('change', { bubbles: true }));
  assert.equal(h.byId('fmt-style-Text').value, 'Alpha Serif');
  // Bold and Italic are stored in the existing "Family, B, I" form.
  clickCheckbox(h.byId('fmt-style-Text-bold'), true);
  clickCheckbox(h.byId('fmt-style-Text-italic'), true);
  setInput(h.byId('fmt-style-Text'), 'Alpha Serif');
  clickCheckbox(h.byId('fmt-style-Symbol-bold'), true);
  h.byId('fmt-style-lang-text').value = 'de-DE';
  h.byId('fmt-style-lang-math').value = 'en-US';
  clickCheckbox(h.byId('fmt-styles-use-for-new'), true);
  h.byId('fmt-styles-save').click();
  assert.equal(h.state.prefs.styles.Text, 'Alpha Serif, B, I');
  assert.equal(h.state.prefs.styles.Symbol, 'STIX Two Math, B');
  assert.equal(h.state.prefs.styles.Variable, 'STIX Two Math, I');
  assert.equal(h.state.newEquationPrefs.styles.Text, 'Alpha Serif, B, I');
  assert.deepEqual(h.state.prefs.language, { TextStyle: 'de-DE', MathStyles: 'en-US' });
  assert.equal(h.state.newEquationPrefs.language.TextStyle, 'de-DE');
  // The font names still work with the existing style-font mapping (suffixes do not hide the family).
  assert.ok(F.parseStyleFont(h.state.prefs.styles.Text).bold && F.parseStyleFont(h.state.prefs.styles.Text).italic);
  assert.equal(F.parseStyleFont(h.state.prefs.styles.Text).family, 'Alpha Serif');
  // Reopened dialog shows the language setting and the parsed fonts.
  h.suite.dialogs.defineStyles();
  const chosenOption = select => [...select.querySelectorAll('option')].find(option => option.hasAttribute('selected') || option.selected)?.value;
  assert.equal(chosenOption(h.byId('fmt-style-lang-text')), 'de-DE');
  assert.equal(chosenOption(h.byId('fmt-style-lang-math')), 'en-US');
  h.byId('fmt-styles-view-advanced').click();
  assert.equal(h.byId('fmt-style-Text').value, 'Alpha Serif');
  // Simple view applies the primary font to the five primary styles (Vector bold, variable italic from its box).
  h.byId('fmt-styles-view-simple').click();
  const mixed = h.byId('fmt-style-simple-mixed');
  assert.equal(mixed.hidden, false, 'advanced settings that do not fit the Simple pattern leave its boxes blank');
  setInput(h.byId('fmt-style-simple-primary'), 'DejaVu Serif');
  setInput(h.byId('fmt-style-simple-greek'), 'STIX Two Math');
  clickCheckbox(h.byId('fmt-style-simple-italic-variables'), true);
  h.byId('fmt-styles-save').click();
  assert.equal(h.state.prefs.styles.Text, 'DejaVu Serif');
  assert.equal(h.state.prefs.styles.Function, 'DejaVu Serif');
  assert.equal(h.state.prefs.styles.Number, 'DejaVu Serif');
  assert.equal(h.state.prefs.styles.Variable, 'DejaVu Serif, I');
  assert.equal(h.state.prefs.styles.Vector, 'DejaVu Serif, B');
  assert.equal(h.state.prefs.styles.LCGreek, 'STIX Two Math, I');
  assert.equal(h.state.prefs.styles.Symbol, 'STIX Two Math', 'the Simple Greek font clears the bold set in Advanced');
  // Reopened in Simple view the chosen primary font is shown; the Greek group still fits its simple pattern.
  h.suite.dialogs.defineStyles();
  assert.equal(h.byId('fmt-style-simple-primary').value, 'DejaVu Serif');
  assert.equal(h.byId('fmt-style-simple-greek').value, 'STIX Two Math');
  assert.equal(h.byId('fmt-style-simple-mixed').hidden, true);
  // Factory settings restores every box.
  h.suite.dialogs.defineStyles();
  h.byId('fmt-styles-view-advanced').click();
  h.byId('fmt-styles-defaults').click();
  assert.equal(h.byId('fmt-style-Text').value, 'STIX Two Text');
  assert.ok(h.byId('fmt-style-Vector-bold').checked === true || h.byId('fmt-style-Vector-bold').hasAttribute('checked'));
  assert.ok(!h.byId('fmt-style-Text-bold').checked && !h.byId('fmt-style-Text-bold').hasAttribute('checked'));
  h.byId('fmt-styles-save').click();
  assert.equal(h.state.prefs.styles.Text, 'STIX Two Text');
  assert.equal(h.state.prefs.styles.Vector, 'STIX Two Math, B');
  assert.equal(h.state.prefs.language.TextStyle, '');
});

test('installed fonts come from the browser when available and from a fallback list otherwise', async () => {
  const withApi = await enumerateInstalledFonts({ queryLocalFonts: async () => [{ family: 'Zeta' }, { family: 'alpha' }, { family: 'ALPHA' }] });
  assert.equal(withApi.source, 'installed');
  assert.deepEqual(withApi.fonts.slice(0, 2), ['alpha', 'Zeta']);
  assert.ok(withApi.fonts.includes('STIX Two Math'), 'fallback fonts stay available');
  const without = await enumerateInstalledFonts({});
  assert.equal(without.source, 'fallback');
  assert.ok(without.fonts.includes(FALLBACK_FONTS[0]));
  const refused = await enumerateInstalledFonts({ queryLocalFonts: async () => { throw new Error('denied'); } });
  assert.equal(refused.source, 'fallback');
  assert.deepEqual(fontListWithCurrent(['A'], { Text: 'Zed, I' }), ['A', 'Zed']);
});

// ---------------------------------------------------------------------------
// Fence alignment
// ---------------------------------------------------------------------------
test('Fence Alignment has the classic editor\'s three placements with pictures, the two new-fence defaults and Apply', () => {
  const { editor } = makeEditor('\\left(\\frac{a}{b}\\right)');
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 0 }], offset: 0 };
  const h = makeDialogHost({ editor });
  h.suite.dialogs.fenceAlignment();
  assert.equal(h.modal().title, 'Fence Alignment');
  const radios = h.$all('input[name="fmt-fence-valign"]');
  assert.deepEqual(radios.map(r => r.value), ['center', 'baseline', 'group', 'top', 'bottom'], 'three classic placements plus Formularly\'s extras');
  for (const id of ['center', 'baseline', 'group']) {
    const row = h.$all(`[data-fence-placement="${id}"]`)[0];
    assert.ok(row.querySelector('svg'), `${id} has a picture`);
    assert.ok(row.textContent.length > 20, `${id} has a description`);
  }
  // Defaults for new fences in the two groups.
  const pointed = h.byId('fmt-fence-default-pointed');
  const other = h.byId('fmt-fence-default-other');
  assert.deepEqual(pointed.querySelectorAll('option').map(o => o.value), ['center', 'baseline', 'group']);
  assert.deepEqual(other.querySelectorAll('option').map(o => o.value), ['center', 'baseline', 'group']);
  assert.ok(pointed.querySelectorAll('option').find(o => o.hasAttribute('selected')).value === 'center', 'pointed fences centre on the axis by factory');
  assert.ok(other.querySelectorAll('option').find(o => o.hasAttribute('selected')).value === 'baseline', 'other fences keep the current look by factory');
  // Choose a placement for the fence at the cursor and new defaults for both groups.
  for (const radio of radios) radio.checked = radio.value === 'group';
  h.byId('fmt-fence-default-pointed').value = 'group';
  h.byId('fmt-fence-default-other').value = 'center';
  h.byId('fmt-fence-apply').click();
  const fence = editor.doc.children[0];
  assert.equal(fence.props.vAlign, 'group');
  assert.equal(h.state.prefs.placement.FencePointed, 'group');
  assert.equal(h.state.prefs.placement.FenceOther, 'center');
  assert.equal(h.state.newEquationPrefs.placement.FencePointed, 'group');
  assert.equal(h.stats().closed, 1);
  // Factory settings puts the group defaults back.
  h.suite.dialogs.fenceAlignment();
  h.byId('fmt-fence-default-pointed').value = 'baseline';
  h.byId('fmt-fence-default-other').value = 'group';
  h.byId('fmt-fence-defaults').click();
  assert.equal(h.byId('fmt-fence-default-pointed').value, 'center');
  assert.equal(h.byId('fmt-fence-default-other').value, 'baseline');
});

test('fence groups, placement helpers and Ctrl+Shift+A cycling follow the classic editor', () => {
  assert.equal(F.fenceGroupOfChars('{', '}'), 'pointed');
  assert.equal(F.fenceGroupOfChars('⟨', '⟩'), 'pointed');
  assert.equal(F.fenceGroupOfChars('(', ')'), 'other');
  assert.equal(F.fenceGroupOfChars('[', ']'), 'other');
  assert.equal(F.fenceGroupOfChars('|', '|'), 'other');
  assert.equal(F.fenceGroupOfChars('‖', '‖'), 'other');
  assert.equal(F.defaultFencePlacement(DEFAULT_EQP, 'pointed'), 'center');
  assert.equal(F.defaultFencePlacement(DEFAULT_EQP, 'other'), 'baseline');
  const fence = { type: 'fence', props: { left: '{', right: '}' }, slots: [[]] };
  assert.equal(F.fenceGroupOfNode(fence), 'pointed');
  assert.equal(F.fencePlacementOf(fence), 'baseline');
  assert.equal(F.cycleFencePlacement(fence), 'center');
  assert.equal(fence.props.vAlign, 'center');
  assert.equal(F.cycleFencePlacement(fence), 'group');
  assert.equal(fence.props.vAlign, 'group');
  assert.equal(F.cycleFencePlacement(fence), 'baseline');
  assert.ok(!('vAlign' in fence.props), 'baseline is the stored default');
  assert.equal(F.cycleFencePlacement(fence), 'center');
  // Through the menu command on a real editor (the shortcut handler calls this command).
  const { editor } = makeEditor('\\left(\\frac{a}{b}\\right)');
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 0 }], offset: 0 };
  const h = makeDialogHost({ editor });
  assert.equal(h.suite.run('format.cycleFenceAlignment'), 'center');
  assert.equal(editor.doc.children[0].props.vAlign, 'center');
  assert.equal(h.suite.run('format.cycleFenceAlignment'), 'group');
  assert.equal(h.suite.run('format.cycleFenceAlignment'), 'baseline');
  // Keyboard: Ctrl+Shift+A is bound to the cycle command, with no conflict.
  const registry = new ShortcutRegistry({ platform: 'linux', groupOrder: APP_SHORTCUT_GROUPS });
  const ids = new Set(DEFAULT_APP_SHORTCUTS.map(d => d.id));
  assert.ok(ids.has('format.cycleFenceAlignment'));
  const handlers = Object.fromEntries(DEFAULT_APP_SHORTCUTS.map(d => [d.command, () => true]));
  installAppShortcuts(registry, handlers);
  assert.equal(registry.get('format.cycleFenceAlignment').combos[0].comboId, comboId(parseCombo('Mod+Shift+A', 'linux')));
  assert.deepEqual(registry.conflictsFor('new.command', ['Mod+Shift+A']).map(c => c.id), ['format.cycleFenceAlignment']);
  const appSource = fs.readFileSync(path.join(ROOT, 'app/js/app.js'), 'utf8');
  assert.ok(appSource.includes('cycleFenceAlignment'), 'the shortcut handler reaches the Format command');
});

// ---------------------------------------------------------------------------
// Cut and Copy Preferences and the copy output
// ---------------------------------------------------------------------------
test('Cut and Copy Preferences offers the equation object, a translation and an application format', () => {
  const h = makeDialogHost();
  h.suite.dialogs.cutCopy();
  assert.equal(h.modal().title, 'Cut and Copy Preferences');
  const modes = h.$all('input[name="fmt-cut-mode"]');
  assert.deepEqual(modes.map(m => m.value), ['object', 'translation', 'application']);
  assert.ok(modes.find(m => m.value === 'object').hasAttribute('checked'), 'equation object is the default');
  // Translators for MathML and TeX, plus the application/website list.
  const translators = [...h.byId('fmt-cut-translator').querySelectorAll('option')].map(o => o.value);
  assert.ok(translators.includes('latex') && translators.includes('mathml'), translators.join(','));
  const apps = [...h.byId('fmt-cut-application').querySelectorAll('option')].map(o => o.value);
  for (const id of ['gmail', 'google-docs', 'moodle', 'texvc', 'mathjax']) assert.ok(apps.includes(id), id);
  assert.ok(h.byId('fmt-cut-include-name'), 'Include translator name box');
  assert.ok(h.byId('fmt-cut-include-data'), 'Include the equation data box');
  assert.ok(h.byId('fmt-cut-include-data').hasAttribute('checked'), 'equation data included by default');
  // Formularly's own choices stay.
  assert.deepEqual([...h.byId('fmt-copy-format').querySelectorAll('option')].map(o => o.value), ['latex', 'mathml', 'unicodemath', 'asciimath']);
  assert.ok(h.byId('fmt-copy-object').hasAttribute('checked'));
  assert.ok(h.byId('fmt-copy-picture').hasAttribute('checked'));
  // Choosing Translation reveals its options; choosing an application reveals the application list.
  for (const mode of modes) mode.checked = mode.value === 'translation';
  modes.find(m => m.value === 'translation').dispatchEvent(new ShimEvent('change', { bubbles: true }));
  assert.equal(h.byId('fmt-cut-translation-options').hidden, false);
  assert.equal(h.byId('fmt-cut-application-options').hidden, true);
  assert.ok(h.byId('fmt-cut-preview').textContent.length > 0, 'preview shows what will be copied');
  for (const mode of modes) mode.checked = mode.value === 'application';
  modes.find(m => m.value === 'application').dispatchEvent(new ShimEvent('change', { bubbles: true }));
  assert.equal(h.byId('fmt-cut-translation-options').hidden, true);
  assert.equal(h.byId('fmt-cut-application-options').hidden, false);
  // Save a translation with translator name and equation data.
  for (const mode of modes) mode.checked = mode.value === 'translation';
  h.byId('fmt-cut-translator').value = 'mathml';
  clickCheckbox(h.byId('fmt-cut-include-name'), true);
  clickCheckbox(h.byId('fmt-cut-include-data'), true);
  h.byId('fmt-copy-save').click();
  assert.equal(h.state.uiPrefs.cutCopy.mode, 'translation');
  assert.equal(h.state.uiPrefs.cutCopy.translator, 'mathml');
  assert.equal(h.state.uiPrefs.cutCopy.includeTranslatorName, true);
  assert.equal(h.state.uiPrefs.cutCopy.includeEquationData, true);
  assert.deepEqual(h.state.uiPrefs.copy, { textFormat: 'latex', includeObject: true, includePicture: true }, 'Formularly\'s copy choices keep their stored shape');
  assert.ok(h.stats().saved >= 1 && h.stats().uiApplied >= 1);
  // Factory settings resets both halves of the dialog.
  h.suite.dialogs.cutCopy();
  h.byId('fmt-copy-defaults').click();
  assert.equal(h.state.uiPrefs.cutCopy.mode, 'translation', 'factory settings only changes the dialog until Apply');
  assert.ok(h.$all('input[name="fmt-cut-mode"]').find(m => m.value === 'object').checked);
  assert.ok(h.byId('fmt-cut-include-data').hasAttribute('checked') === false || h.byId('fmt-cut-include-data').checked === true);
  h.byId('fmt-copy-save').click();
  assert.equal(h.state.uiPrefs.cutCopy.mode, 'object');
  assert.equal(h.state.uiPrefs.cutCopy.includeTranslatorName, false);
  assert.equal(h.state.uiPrefs.cutCopy.includeEquationData, true);
});

test('the equation object stays the default copy output and translations follow the chosen options', () => {
  const ast = parseLatex('x^2').doc;
  const latex = 'x^2';
  // Default: the equation object, no HTML and no text translation.
  const defaultOutput = F.buildCopyOutput(ast, latex, {}, {});
  assert.equal(defaultOutput.mode, 'object');
  assert.equal(defaultOutput.object, true);
  assert.equal(defaultOutput.picture, true);
  assert.equal(defaultOutput.html, null);
  assert.equal(defaultOutput.translator, null);
  assert.equal(defaultOutput.text, 'x^2');
  // Legacy plain-text format still chooses the text of an object copy.
  assert.ok(F.buildCopyOutput(ast, latex, { textFormat: 'mathml' }, {}).text.includes('<math'));
  // A translation to MathML with translator name and equation data.
  const mathmlOutput = F.buildCopyOutput(ast, latex, {}, { mode: 'translation', translator: 'mathml', includeTranslatorName: true, includeEquationData: true });
  assert.equal(mathmlOutput.object, false);
  assert.equal(mathmlOutput.html !== null, true, 'MathML is markup, so an HTML clipboard part is produced');
  assert.ok(mathmlOutput.text.startsWith('<!-- Formularly translator: Presentation MathML 3 -->'), mathmlOutput.text.slice(0, 60));
  assert.ok(mathmlOutput.text.includes('<math'));
  assert.ok(mathmlOutput.text.includes('<!--formularly-equation-data:'));
  const embedded = F.extractEquationData(mathmlOutput.text);
  assert.deepEqual(embedded.ast.children.map(n => n.value ?? n.type), ast.children.map(n => n.value ?? n.type));
  assert.equal(embedded.latex, 'x^2');
  // TeX with a translator name and equation data: comments, so TeX still compiles.
  const texOutput = F.buildCopyOutput(ast, latex, {}, { mode: 'translation', translator: 'latex', includeTranslatorName: true, includeEquationData: true });
  assert.ok(texOutput.text.startsWith('% Formularly translator: LaTeX\n'));
  assert.ok(texOutput.text.includes('x^2'));
  assert.ok(texOutput.text.includes('% formularly-equation-data: '));
  assert.equal(texOutput.html, null);
  assert.ok(F.extractEquationData(texOutput.text));
  // Without the equation data the translation cannot be turned back into an equation.
  const bare = F.buildCopyOutput(ast, latex, {}, { mode: 'translation', translator: 'latex', includeEquationData: false });
  assert.equal(F.extractEquationData(bare.text), null);
  assert.equal(bare.text, 'x^2');
  // Application or website formats have their own delimiters.
  assert.equal(F.buildCopyOutput(ast, 'x', {}, { mode: 'application', application: 'moodle', includeEquationData: false }).text, '$$x$$');
  assert.equal(F.buildCopyOutput(ast, 'x', {}, { mode: 'application', application: 'texvc', includeEquationData: false }).text, '<math>x</math>');
  const gmail = F.buildCopyOutput(ast, 'x', {}, { mode: 'application', application: 'gmail', includeEquationData: false });
  assert.equal(gmail.mime, 'text/html');
  assert.ok(gmail.html.includes('data-translator="gmail"'));
  // An injected translator is used for application formats (the app supplies the translator engine).
  const custom = F.buildCopyOutput(ast, 'x', {}, { mode: 'application', application: 'moodle', includeEquationData: false }, { translate: id => `CUSTOM[${id}]` });
  assert.equal(custom.text, 'CUSTOM[moodle]');
  // Normalisation keeps only valid values.
  assert.deepEqual(F.normalizeCutCopyPrefs({ mode: 'bogus', translator: 'nope', application: 'nope', includeTranslatorName: 'yes' }), F.DEFAULT_CUT_COPY);
  assert.equal(F.normalizeCutCopyPrefs({ mode: 'translation' }).mode, 'translation');
});

test('a translation with equation data pastes back as an editable equation', () => {
  const source = parseLatex('x^2+1').doc;
  const output = F.buildCopyOutput(source, 'x^2+1', {}, { mode: 'translation', translator: 'latex', includeEquationData: true });
  const { editor } = makeEditor('');
  const result = editor.smartPaste({ text: output.text });
  assert.equal(result.format, 'equation-data');
  assert.ok(editor.doc.children.length > 0, 'the equation was inserted');
  assert.equal(editor.doc.children.map(n => n.value ?? n.type).join('|'), source.children.map(n => n.value ?? n.type).join('|'));
  // Drag out of the editor writes the same entries as Copy.
  const objectEntries = F.dragEntriesFor(F.buildCopyOutput(source, 'x^2+1', {}, {}));
  assert.deepEqual(objectEntries, [{ type: 'text/plain', data: 'x^2+1' }]);
  const translationEntries = F.dragEntriesFor(F.buildCopyOutput(source, 'x^2+1', {}, { mode: 'translation', translator: 'mathml', includeEquationData: false }));
  assert.deepEqual(translationEntries.map(e => e.type), ['text/html', 'text/plain']);
  assert.ok(translationEntries[0].data.includes('<math'));
});

// ---------------------------------------------------------------------------
// .eqp files: new sections, existing keys unchanged
// ---------------------------------------------------------------------------
test('.eqp files round-trip the placement defaults, the user placement values and the language setting', () => {
  const custom = clone(DEFAULT_EQP);
  custom.name = 'Class book';
  custom.spacing.LineSpacing = 180;
  custom.spacing.IntegralUpperGap = 0.05;
  custom.spacing.IntegralInlineBodyGap = 0.2;
  custom.placement.IntegralLimits = 'abovebelow';
  custom.placement.SumLimits = 'beside';
  custom.placement.FencePointed = 'group';
  custom.placement.FenceOther = 'center';
  custom.language = { TextStyle: 'de-DE', MathStyles: 'en-US' };
  const text = serializeEqp(custom);
  assert.ok(text.includes('[Placement]'), 'placement section written');
  assert.ok(text.includes('[Language]'), 'language section written');
  assert.ok(text.includes('IntegralUpperGap=0.05 em'), 'user placement values keep their em unit');
  assert.ok(text.includes('LineSpacing=180 %'), 'classic values keep their percent unit');
  assert.ok(text.includes('OperSpacing=100 %\n'), 'spacing factors are stored as percentages in the file');
  assert.ok(text.includes('NonOperSpacing=100 %\n'));
  const parsed = parseEqp(text);
  assert.equal(parsed.placement.IntegralLimits, 'abovebelow');
  assert.equal(parsed.placement.FencePointed, 'group');
  assert.equal(parsed.language.TextStyle, 'de-DE');
  assert.equal(parsed.spacing.IntegralUpperGap.value, 0.05);
  assert.equal(parsed.spacing.IntegralUpperGap.unit, 'em');
  assert.equal(parsed.spacing.OperSpacing.value, 100);
  assert.equal(parsed.spacing.OperSpacing.unit, '%');
  assert.equal(F.resolveSpacing(parseEqp(serializeEqp(DEFAULT_EQP)).spacing).OperSpacing, 100);
  assert.equal(parsed.styles.Variable, 'STIX Two Math, I', 'the style keys and format are unchanged');
  assert.equal(parsed.sizes.Full.value, 12);
  const merged = mergeEqp(DEFAULT_EQP, parsed);
  assert.equal(merged.placement.SumLimits, 'beside');
  assert.equal(merged.placement.IntegralInlineLimits, 'beside', 'missing placement keys fall back to the factory value');
  assert.equal(merged.language.MathStyles, 'en-US');
  // Resolved values are plain numbers for the drawing code; loaded .eqp objects take effect.
  const resolved = F.resolveSpacing(merged.spacing);
  assert.equal(resolved.LineSpacing, 180);
  assert.equal(resolved.IntegralUpperGap, 0.05);
  assert.equal(resolved.IntegralInlineBodyGap, 0.2);
  assert.equal(resolved.FenceGap, 0.08, 'a value not in the file keeps its factory value');
  assert.equal(resolved.OperSpacing, 100);
  assert.equal(resolved.IntegralUpperHeight, 0.35);
  // Placement defaults are validated when read.
  assert.equal(F.resolvePlacement({ IntegralLimits: 'sideways', FencePointed: 'nope' }).IntegralLimits, 'beside');
  assert.equal(F.resolvePlacement({ FencePointed: 'nope' }).FencePointed, 'center');
  assert.equal(F.limitPlacementDefault({ placement: { SumLimits: 'beside' } }, 'sum'), 'beside');
  assert.equal(F.limitPlacementDefault(DEFAULT_EQP, 'integral'), 'beside');
  assert.equal(F.limitPlacementDefault(DEFAULT_EQP, 'integralInline'), 'beside');
  assert.equal(F.limitPlacementDefault(DEFAULT_EQP, 'sum'), 'abovebelow');
  // A classic-style file without the new sections keeps loading.
  const mtefFile = ['[Styles]', 'Text=Times New Roman', '', '[Sizes]', 'Full=12 pt', 'Script=58 %', '', '[Spacing]', 'LineSpacing=200 %', 'IntegralUpperGap=0.07 em', ''].join('\n');
  const loaded = mergeEqp(DEFAULT_EQP, parseEqp(mtefFile));
  assert.equal(F.resolveSpacing(loaded.spacing).LineSpacing, 200);
  assert.equal(F.resolveSpacing(loaded.spacing).IntegralUpperGap, 0.07);
  assert.equal(loaded.styles.Text, 'Times New Roman');
});

test('Load from Factory Settings changes the current equation only, not the new-equation defaults', () => {
  const h = makeDialogHost();
  h.suite.dialogs.defineSpacing();
  setInput(h.byId('fmt-sp-LineSpacing'), '200');
  clickCheckbox(h.byId('fmt-spacing-use-for-new'), true);
  h.byId('fmt-spacing-save').click();
  assert.equal(h.state.newEquationPrefs.spacing.LineSpacing, 200);
  h.suite.actions.loadFactorySettings();
  assert.equal(h.state.prefs.spacing.LineSpacing, 150);
  assert.equal(h.state.newEquationPrefs.spacing.LineSpacing, 200, 'new equations keep their saved preference');
  h.suite.actions.loadNewEquationPreferences();
  assert.equal(h.state.prefs.spacing.LineSpacing, 200);
});

test('Loading an .eqp file through Equation Preferences puts its spacing, sizes and placement into effect', async () => {
  const h = makeDialogHost();
  h.suite.dialogs.loadEqp();
  const input = h.byId('fmt-eqp-file');
  const text = [
    '[Styles]', 'Text=Latin Modern Roman', '',
    '[Sizes]', 'Full=14 pt', 'Script=62 %', '',
    '[Spacing]', 'LineSpacing=185 %', 'IntegralUpperGap=0.08 em', 'IntegralInlineBodyGap=0.24 em', '',
    '[Placement]', 'IntegralLimits=abovebelow', 'SumLimits=beside', '',
  ].join('\n');
  input.files = [{ name: 'class-book.eqp', text: async () => text }];
  input.dispatchEvent(new ShimEvent('change', { bubbles: true }));
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal(h.state.prefs.spacing.LineSpacing.value, 185);
  assert.equal(h.state.prefs.spacing.LineSpacing.unit, '%');
  assert.equal(h.state.prefs.spacing.IntegralUpperGap.value, 0.08);
  assert.equal(h.state.prefs.spacing.IntegralUpperGap.unit, 'em');
  assert.equal(h.state.prefs.placement.IntegralLimits, 'abovebelow');
  assert.equal(h.state.prefs.placement.SumLimits, 'beside');
  assert.equal(h.state.prefs.sizes.Script.value, 62);
  // The resolved values handed to the drawing code are plain numbers and include the loaded placement values.
  const resolved = F.resolveSpacing(h.state.prefs.spacing);
  assert.equal(resolved.LineSpacing, 185);
  assert.equal(resolved.IntegralUpperGap, 0.08);
  assert.equal(resolved.IntegralInlineBodyGap, 0.24);
  assert.equal(resolved.IntegralLowerGap, 0.06, 'values not in the file keep the factory setting');
  assert.equal(F.limitPlacementDefault(h.state.prefs, 'integral'), 'abovebelow');
  // Reopened Define Spacing shows the loaded values and placement choices.
  h.suite.dialogs.defineSpacing();
  assert.equal(h.byId('fmt-sp-LineSpacing').value, '185');
  assert.equal(h.byId('fmt-sp-IntegralUpperGap').value, '0.08');
  assert.equal(h.byId('fmt-sp-IntegralInlineBodyGap').value, '0.24');
  const chosen = select => [...select.querySelectorAll('option')].find(option => option.hasAttribute('selected'))?.value;
  assert.equal(chosen(h.byId('fmt-placement-IntegralLimits')), 'abovebelow');
  assert.equal(chosen(h.byId('fmt-placement-SumLimits')), 'beside');
  assert.equal(h.applied.length >= 1, true, 'loading redraws the equation');
});

test('Fence Alignment without a fence at the cursor applies to every fence and keeps the new-fence defaults', () => {
  const doc = A.createMath([
    A.fence('(', ')', [[A.char('a')]]),
    A.fence('{', '}', [[A.char('b')]]),
  ]);
  const h = makeDialogHost();
  h.state.editor = {
    doc,
    cursor: { steps: [], offset: 0 },
    hasSelection: () => false,
    getSelectionNodes: () => [],
    pushHistory() {},
    _commit() {},
  };
  h.suite.dialogs.fenceAlignment();
  const radios = h.$all('input[name="fmt-fence-valign"]');
  for (const radio of radios) radio.checked = radio.value === 'center';
  h.byId('fmt-fence-apply').click();
  assert.equal(doc.children[0].props.vAlign, 'center');
  assert.equal(doc.children[1].props.vAlign, 'center');
  assert.equal(h.state.prefs.placement.FencePointed, 'center');
  assert.equal(h.state.prefs.placement.FenceOther, 'baseline');
  // Unticking "Use for new equations" changes the fences only.
  h.suite.dialogs.fenceAlignment();
  for (const radio of h.$all('input[name="fmt-fence-valign"]')) radio.checked = radio.value === 'group';
  clickCheckbox(h.byId('fmt-fence-use-for-new'), false);
  h.byId('fmt-fence-default-pointed').value = 'baseline';
  h.byId('fmt-fence-apply').click();
  assert.equal(doc.children[0].props.vAlign, 'group');
  assert.equal(h.state.prefs.placement.FencePointed, 'center', 'unticked: new-fence defaults are untouched');
});

test('the copy path, the editor and dragging out of the editor all read the Cut and Copy preferences', () => {
  const app = fs.readFileSync(path.join(ROOT, 'app/js/app.js'), 'utf8');
  const editorSource = fs.readFileSync(path.join(ROOT, 'app/js/ui/editor.js'), 'utf8');
  const selectionSource = fs.readFileSync(path.join(ROOT, 'app/js/ui/editor-selection.js'), 'utf8');
  assert.ok(app.includes('function copyOutputFor('), 'copy output is built from the preferences');
  assert.ok(app.includes('F.buildCopyOutput('));
  assert.ok(app.includes('F.normalizeCutCopyPrefs('));
  assert.ok(app.includes("addEventListener('dragstart'"), 'dragging out of the editor follows the copy rules');
  assert.ok(app.includes('F.dragEntriesFor('));
  assert.ok(app.includes('copyText: (ast, latex) => copyOutputFor(ast, latex).text'));
  assert.ok(app.includes("if (F.normalizeCutCopyPrefs(state.uiPrefs?.cutCopy).mode !== 'object') return;"), 'a translation copy does not add the equation object');
  const menusSource = fs.readFileSync(path.join(ROOT, 'app/js/ui/app-menus.js'), 'utf8');
  assert.ok(menusSource.includes('F.extractEquationData('), 'pasting into a selection recognises the equation data');
  assert.ok(editorSource.includes('extractEquationData(raw)'));
  assert.ok(selectionSource.includes('extractEquationData(raw)'));
  const html = fs.readFileSync(path.join(ROOT, 'app/index.html'), 'utf8');
  assert.ok(html.includes('styles/preference-dialogs.css'), 'the dialog stylesheet is loaded');
});
