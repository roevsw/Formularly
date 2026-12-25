/**
 * Formularly — Format, Style, Size and Preferences menus.
 *
 * Builds the menu models for the four menus and implements every command and
 * dialog behind them: run alignment, colours, line spacing, matrix editing,
 * fence alignment, inline/display style, nudging, equation styles and sizes,
 * function recognition, clipboard and image preferences, object editing
 * preferences, workspace preferences and equation preference files.
 *
 * The suite receives a small host object from the window it is mounted in, so
 * the same menus work in the main window and in an equation editor window.
 */
import * as A from '../core/ast.js';
import { DEFAULT_EQP, parseEqp, serializeEqp, mergeEqp, PRESET_NAMES } from '../core/preferences.js';
import { saveTextFile } from '../core/file-save.js';
import * as F from '../core/format-core.js';
import { SPACING_GROUPS as SPACING_GROUP_DEFS, SIZE_CATALOG, SIZE_INCREMENT, STYLE_CATALOG, FENCE_PLACEMENTS, FENCE_GROUPS, PLACEMENT_FIELDS, spacingEntry, spacingUnit } from '../core/pref-catalog.js';
import { spacingPicture, fencePlacementPicture } from '../core/pref-pictures.js';
import { FALLBACK_FONTS, enumerateInstalledFonts, fontListWithCurrent } from './installed-fonts.js';
import { layoutMath } from '../core/layout.js';
import { renderLayoutSvg } from '../core/render.js';

const $ = (sel, root = globalThis.document) => root.querySelector(sel);
const $$ = (sel, root = globalThis.document) => [...root.querySelectorAll(sel)];
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const cloneJson = value => JSON.parse(JSON.stringify(value));
const safeFileName = name => String(name || 'equation-preferences').replace(/[\\/:*?"<>|\s]+/g, '-').replace(/^-+|-+$/g, '') || 'equation-preferences';

const MATRIX_FENCES = [
  { id: 'paren', label: 'Parentheses ( )' },
  { id: 'bracket', label: 'Brackets [ ]' },
  { id: 'brace', label: 'Braces { }' },
  { id: 'braceLeft', label: 'Left brace only' },
  { id: 'bar', label: 'Vertical bars | |' },
  { id: 'norm', label: 'Double bars ‖ ‖' },
  { id: '', label: 'No fence' },
];

const PREFS_FIELDS = [
  { id: 'theme', label: 'Theme', kind: 'select', options: [['light', 'Light'], ['dark', 'Dark']] },
  { id: 'fontFamily', label: 'Math font', kind: 'select', options: [['STIX Two Math', 'STIX Two Math'], ['Latin Modern Math', 'Latin Modern Math']] },
  { id: 'baseFontSize', label: 'Equation size (px)', kind: 'number', min: 16, max: 120, step: 2 },
  { id: 'autoHistory', label: 'Keep automatic equation history', kind: 'switch' },
  { id: 'livePreview', label: 'Live preview in the output inspector', kind: 'switch' },
  { id: 'draftAutosave', label: 'Restore the last draft when Formularly opens', kind: 'switch' },
  { id: 'contrast', label: 'High contrast', kind: 'switch' },
  { id: 'reduceMotion', label: 'Reduce motion', kind: 'switch' },
];

/**
 * Create the Format, Style, Size and Preferences menu suite.
 *
 * @param {object} host Window adapter: `getState`, `toast`, `openModal`, `closeModal`,
 *   `saveUiPrefs`, `applyUiPrefs`, `applyEquationPrefs`, `applyPresetToEditor`,
 *   `setDisplayStyle`, `openShortcutsModal`, `refreshStatus` and `window`.
 */
export function createFormatMenuSuite(host = {}) {
  const state = () => host.getState?.() || {};
  const editor = () => state().editor || null;
  const prefs = () => state().prefs || DEFAULT_EQP;
  const ui = () => state().uiPrefs || {};
  const toast = (message, kind = 'info', ms = 2400) => host.toast?.(message, kind, ms);
  const doc = () => host.document || globalThis.document;
  const win = () => host.window || globalThis.window || null;
  const byId = id => (doc()?.getElementById ? doc().getElementById(id) : $(`#${id}`));
  const syncBar = () => { try { state().menuBar?.refresh?.(); } catch { /* menu refresh must never break a command */ } };

  // -------------------------------------------------------------------------
  // Equation-preference dialog helpers
  // -------------------------------------------------------------------------
  function qa(selector, root) {
    const scope = root || doc();
    return scope && typeof scope.querySelectorAll === 'function' ? [...scope.querySelectorAll(selector)] : [];
  }

  /** Checkbox state for both the browser and the test document shim. */
  function boxChecked(el) {
    if (!el) return false;
    return typeof el.checked === 'boolean' ? el.checked : !!el.hasAttribute?.('checked');
  }

  function radioValue(name, fallback = '') {
    const found = qa(`input[name="${name}"]`).find(el => boxChecked(el));
    return found ? found.value : fallback;
  }

  function mergeEqpSections(base, patch) {
    const out = cloneJson(base || {});
    for (const [section, values] of Object.entries(patch || {})) {
      out[section] = { ...(out[section] || {}), ...cloneJson(values) };
    }
    return out;
  }

  /**
   * Save changed equation preferences and redraw.  With `useForNew` the same
   * values also become the defaults of new equations; without it only the
   * current equation changes.
   */
  function commitEquationPrefs(patch, { useForNew = false, baseSize = false } = {}) {
    state().prefs = mergeEqpSections(prefs(), patch);
    if (useForNew) {
      const saved = state().newEquationPrefs && typeof state().newEquationPrefs === 'object' ? state().newEquationPrefs : DEFAULT_EQP;
      const next = mergeEqpSections(mergeEqp(DEFAULT_EQP, saved), patch);
      next.name = next.name || 'New equations';
      state().newEquationPrefs = next;
    }
    host.applyEquationPrefs?.({ baseSize });
    host.refreshStatus?.();
    return state().prefs;
  }

  function selectionNodes() {
    const ed = editor();
    if (!ed?.hasSelection?.()) return [];
    try { return ed.getSelectionNodes?.() || []; } catch { return []; }
  }

  function linesApi() {
    const api = win()?.EquationEditor?.api;
    return api?.lines && typeof api.lines.align === 'function' ? api.lines : null;
  }

  function alignTarget() {
    const ed = editor();
    if (!ed) return null;
    return F.alignmentTarget(ed.doc, ed.cursor, ed.hasSelection?.() ? selectionNodes() : null);
  }

  function matrixTarget() {
    const target = alignTarget();
    return target && target.kind === 'matrix' ? target : null;
  }

  function matrixCell() {
    const ed = editor();
    const target = matrixTarget();
    let row = 0, col = 0;
    if (target?.step) {
      row = Number(target.step.row) || 0;
      col = Number(target.step.col) || 0;
    }
    return { target, row, col };
  }

  function hasAnyNudge() {
    const ed = editor();
    return !!ed && (F.hasNudge([ed.doc]) || (ed.hasSelection?.() && F.hasNudge(selectionNodes())));
  }

  function currentColorValue() {
    const ed = editor();
    if (ed?.hasSelection?.()) {
      const nodes = F.findNodes(selectionNodes(), n => (n.type === 'char' || n.type === 'text') && n.color);
      return nodes.length ? nodes[0].color : null;
    }
    return F.normalizeColor(ui().color) || null;
  }

  // -------------------------------------------------------------------------
  // Format ▸ alignment
  // -------------------------------------------------------------------------
  function alignLabels(mode) {
    return { l: 'Aligned left', c: 'Aligned center', r: 'Aligned right' }[mode] || 'Aligned';
  }

  function alignLines(mode) {
    const ed = editor();
    if (!ed) return false;
    const api = linesApi();
    if (api) {
      try {
        const handled = api.align(mode, { cursor: ed.cursor });
        if (handled !== false) { toast(alignLabels(mode), 'success', 1500); return true; }
      } catch (error) { toast(`Could not align the lines: ${error.message || error}`, 'error', 3200); return false; }
    }
    const target = alignTarget();
    if (target) {
      ed.pushHistory();
      const result = target.kind === 'pile' ? F.setPileAlignment(target.node, mode) : F.setMatrixAlignment(target.node, mode);
      ed._commit();
      toast(result ? alignLabels(mode) : 'Could not align this item', result ? 'success' : 'error', 1500);
      return !!result;
    }
    ed.pushHistory();
    ed.doc.metadata = { ...(ed.doc.metadata || {}), alignment: { mode } };
    ed._commit();
    toast(`${alignLabels(mode)} for the lines of this equation`, 'success', 1800);
    return true;
  }

  function alignAt(atChar) {
    const ed = editor();
    if (!ed) return false;
    const target = alignTarget();
    const api = linesApi();
    if (api && !(target && target.kind === 'pile')) {
      try {
        const handled = api.align('at', { alignAt: atChar, cursor: ed.cursor });
        if (handled !== false) { toast(`Aligned at ${atChar}`, 'success', 1500); return true; }
      } catch (error) { toast(`Could not align the lines: ${error.message || error}`, 'error', 3200); return false; }
    }
    if (target && target.kind === 'matrix') {
      toast(`Align at ${atChar} applies to a pile of lines, not to a matrix`, 'info', 3200);
      return false;
    }
    if (target && target.kind === 'pile') {
      ed.pushHistory();
      const result = F.setPileAlignment(target.node, 'at', atChar);
      ed._commit();
      const marked = result?.marked ?? 0;
      const total = target.node.rows?.length || 0;
      if (marked === 0) toast(`No ${atChar} was found on the lines of this pile`, 'info', 3000);
      else toast(`Aligned ${marked} of ${total} line${total === 1 ? '' : 's'} at ${atChar}`, 'success', 1800);
      return true;
    }
    ed.pushHistory();
    ed.doc.metadata = { ...(ed.doc.metadata || {}), alignment: { mode: 'at', at: atChar } };
    ed._commit();
    toast(`Aligned at ${atChar} for the lines of this equation`, 'success', 1800);
    return true;
  }

  function alignVertical(where) {
    const ed = editor();
    if (!ed) return false;
    const api = linesApi();
    if (api && typeof api.valign === 'function') {
      try {
        const handled = api.valign(where, { cursor: ed.cursor });
        if (handled !== false) { toast(`Aligned at ${where === 'center' ? 'center' : where}`, 'success', 1500); return true; }
      } catch (error) { toast(`Could not align the lines: ${error.message || error}`, 'error', 3200); return false; }
    }
    const target = alignTarget();
    if (!target) { toast('Place the cursor in a pile or matrix to align it on the line', 'info', 2600); return false; }
    ed.pushHistory();
    const result = F.setVerticalAlignment(target.node, where);
    ed._commit();
    toast(result ? `Aligned at ${where === 'center' ? 'center' : where}` : 'Could not align this item', result ? 'success' : 'error', 1500);
    return !!result;
  }

  // -------------------------------------------------------------------------
  // Format ▸ colour
  // -------------------------------------------------------------------------
  function applyColorCommand(value) {
    const ed = editor();
    if (!ed) return 0;
    const colour = value == null ? null : F.normalizeColor(value);
    if (value != null && !colour) { toast('That colour value is not recognised', 'error', 2200); return 0; }
    const selection = ed.hasSelection?.();
    let count = 0;
    if (selection) count = ed.applyToSelection(nodes => F.applyColor(nodes, colour));
    ui().color = colour;
    ed.opts.color = colour;
    const pick = byId('color-pick');
    if (pick && colour) pick.value = colour;
    host.saveUiPrefs?.();
    if (!selection) ed.render();
    const name = colour ? ([...F.BASIC_COLORS, ...(ui().menuColors || [])].find(c => c.value === colour)?.name || colour) : 'default';
    toast(selection ? `Colour ${name} applied to ${count} item${count === 1 ? '' : 's'}` : `Colour set to ${name} for the characters you type`, 'success', 1800);
    return count;
  }

  function colorMenuItems() {
    const current = currentColorValue();
    const items = [
      { id: 'format.colorDefault', label: 'Default colour', type: 'radio', checked: current === null, run: () => applyColorCommand(null) },
      { type: 'separator' },
    ];
    for (const colour of [...F.BASIC_COLORS, ...(ui().menuColors || [])]) {
      items.push({
        id: `format.color:${colour.value}`, label: colour.name, type: 'radio',
        checked: current === colour.value,
        run: () => applyColorCommand(colour.value),
      });
    }
    items.push({ type: 'separator' });
    items.push({ id: 'format.colorOther', label: 'Other…', run: () => run('format.colorOther') });
    items.push({ id: 'format.colorEditMenu', label: 'Edit Color Menu…', run: () => run('format.colorEditMenu') });
    return items;
  }

  function openOtherColorDialog() {
    const initial = currentColorValue() || '#dc2626';
    openDialog('Other Color', `
      <div class="guide-section">
        <p>Choose a colour for the selected items, or for the characters you type next.</p>
        <div class="pref-grid">
          <div class="form-block"><label for="fmt-colour-pick">Colour</label><input id="fmt-colour-pick" type="color" value="${esc(initial)}"></div>
          <div class="form-block"><label for="fmt-colour-hex">Value</label><input id="fmt-colour-hex" type="text" value="${esc(initial)}" spellcheck="false" autocomplete="off"></div>
        </div>
        <p class="fineprint" id="fmt-colour-error" role="status"></p>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-colour-apply">Apply</button>`);
    const pick = byId('fmt-colour-pick'), hex = byId('fmt-colour-hex'), error = byId('fmt-colour-error');
    pick?.addEventListener('input', () => { hex.value = pick.value; error.textContent = ''; });
    hex?.addEventListener('input', () => { const c = F.normalizeColor(hex.value); if (c) { pick.value = c; error.textContent = ''; } else error.textContent = 'Use a hex value such as #1d4ed8.'; });
    byId('fmt-colour-apply')?.addEventListener('click', () => {
      const c = F.normalizeColor(hex.value);
      if (!c) { error.textContent = 'Use a hex value such as #1d4ed8.'; return; }
      applyColorCommand(c);
      host.closeModal?.();
    });
  }

  function openEditColorMenuDialog() {
    const rows = () => [...F.BASIC_COLORS.map(c => ({ ...c, basic: true })), ...(ui().menuColors || []).map(c => ({ ...c, basic: false }))];
    const render = () => rows().map((c, i) => `
      <div class="pref-row" data-colour-row="${i}">
        <span class="row-btns">
          <input type="color" value="${esc(c.value)}" data-colour-value="${i}" aria-label="Colour ${esc(c.name)}">
          <input type="text" value="${esc(c.name)}" data-colour-name="${i}" aria-label="Name ${esc(c.name)}" ${c.basic ? 'readonly' : ''}>
          <code>${esc(c.value)}</code>
        </span>
        ${c.basic ? '<span class="muted">Basic colour</span>' : `<button class="small-btn danger" type="button" data-colour-remove="${i}">Remove</button>`}
      </div>`).join('');
    openDialog('Edit Color Menu', `
      <div class="guide-section">
        <p>The basic colours always stay in the Format ▸ Color menu. Add your own colour to the list below.</p>
        <div id="fmt-colour-rows">${render()}</div>
        <div class="row-btns" style="margin-top:10px">
          <button class="small-btn" type="button" id="fmt-colour-add">Add a colour</button>
          <button class="small-btn" type="button" id="fmt-colour-reset">Remove all custom colours</button>
        </div>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-colours-save">Save</button>`);
    const custom = () => cloneJson(ui().menuColors || []);
    let working = custom();
    const draw = () => {
      const all = [...F.BASIC_COLORS.map(c => ({ ...c, basic: true })), ...working.map(c => ({ ...c, basic: false }))];
      byId('fmt-colour-rows').innerHTML = all.map((c, i) => `
        <div class="pref-row" data-colour-row="${i}">
          <span class="row-btns">
            <input type="color" value="${esc(c.value)}" data-colour-value="${i}" aria-label="Colour ${esc(c.name)}">
            <input type="text" value="${esc(c.name)}" data-colour-name="${i}" aria-label="Name ${esc(c.name)}" ${c.basic ? 'readonly' : ''}>
            <code>${esc(c.value)}</code>
          </span>
          ${c.basic ? '<span class="muted">Basic colour</span>' : `<button class="small-btn danger" type="button" data-colour-remove="${i}">Remove</button>`}
        </div>`).join('');
    };
    byId('fmt-colour-rows')?.addEventListener('input', event => {
      const target = event.target;
      const index = Number(target.dataset.colourValue ?? target.dataset.colourName);
      if (!Number.isFinite(index)) return;
      const offset = F.BASIC_COLORS.length;
      if (index < offset) return;
      const item = working[index - offset];
      if (!item) return;
      if (target.dataset.colourValue != null) item.value = F.normalizeColor(target.value) || item.value;
      else item.name = target.value.trim() || item.name;
    });
    byId('fmt-colour-rows')?.addEventListener('click', event => {
      const btn = event.target?.closest?.('[data-colour-remove]');
      if (!btn) return;
      const index = Number(btn.dataset.colourRemove) - F.BASIC_COLORS.length;
      working.splice(index, 1);
      draw();
    });
    byId('fmt-colour-add')?.addEventListener('click', () => {
      working.push({ name: `Custom ${working.length + 1}`, value: '#7c3aed' });
      draw();
    });
    byId('fmt-colour-reset')?.addEventListener('click', () => { working = []; draw(); });
    byId('fmt-colours-save')?.addEventListener('click', () => {
      ui().menuColors = working.map(c => ({ name: String(c.name || 'Colour').slice(0, 40), value: F.normalizeColor(c.value) || '#000000' }));
      host.saveUiPrefs?.();
      host.closeModal?.();
      toast('Colour menu saved', 'success', 1600);
    });
  }

  // -------------------------------------------------------------------------
  // Format ▸ line spacing, fence alignment, spacing definitions
  // -------------------------------------------------------------------------
  function openLineSpacingDialog() {
    const target = alignTarget();
    const pile = target && target.kind === 'pile' ? target.node : null;
    const initial = F.pileLineSpacing(pile, prefs());
    openDialog('Line Spacing', `
      <div class="guide-section">
        <p>Distance between the lines of a pile, as a percentage of the full size. 150% is the factory value.</p>
        <div class="form-block"><label for="fmt-line-spacing">Line spacing (%)</label><input id="fmt-line-spacing" type="number" min="${F.LINE_SPACING_RANGE.min}" max="${F.LINE_SPACING_RANGE.max}" step="5" value="${initial}"></div>
        <p class="fineprint">${pile ? 'Applies to the pile at the cursor.' : 'Applies to every pile in this equation.'}</p>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-line-spacing-apply">Apply</button>`);
    byId('fmt-line-spacing-apply')?.addEventListener('click', () => {
      const ed = editor();
      if (!ed) return;
      const value = F.clampLineSpacing(byId('fmt-line-spacing').value);
      const current = alignTarget();
      ed.pushHistory();
      const count = F.setLineSpacing(ed.doc, value, current && current.kind === 'pile' ? current : null);
      ed._commit();
      host.closeModal?.();
      toast(`Line spacing set to ${value}%${count ? ` for ${count} pile${count === 1 ? '' : 's'}` : ''}`, 'success', 2000);
    });
  }

  function fenceTarget() {
    const ed = editor();
    if (!ed) return null;
    return F.fenceTarget(ed.doc, ed.cursor, ed.hasSelection?.() ? selectionNodes() : null);
  }

  function openFenceAlignmentDialog() {
    const target = fenceTarget();
    const placement = F.resolvePlacement(prefs().placement);
    const current = target ? F.fencePlacementOf(target.node) : placement.FenceOther;
    const option = item => `
      <label class="fmt-radio-row" data-fence-placement="${esc(item.id)}">
        <input type="radio" name="fmt-fence-valign" value="${esc(item.id)}" ${item.id === current ? 'checked' : ''}>
        <span class="fmt-fence-picture">${fencePlacementPicture(item.id)}</span>
        <span><b>${esc(item.label)}</b><br><span class="muted">${esc(item.note)}</span></span>
      </label>`;
    const mathsType = FENCE_PLACEMENTS.filter(item => item.classic).map(option).join('');
    const extras = FENCE_PLACEMENTS.filter(item => !item.classic).map(option).join('');
    const defaults = FENCE_GROUPS.map(group => `
      <div class="form-block">
        <label for="fmt-fence-default-${esc(group.id)}">${esc(group.label)}</label>
        <select id="fmt-fence-default-${esc(group.id)}" data-fence-group="${esc(group.id)}" class="select full">
          ${FENCE_PLACEMENTS.filter(item => item.classic).map(item => `<option value="${esc(item.id)}" ${item.id === (placement[group.prefKey] || group.factory) ? 'selected' : ''}>${esc(item.label)}</option>`).join('')}
        </select>
      </div>`).join('');
    openDialog('Fence Alignment', `
      <div class="guide-section">
        <p>How a fence brackets tall contents. Choose a placement for the fence at the cursor or in the selection, and the default for new fences in each of the two groups.</p>
        <div class="fmt-radio-list">${mathsType}</div>
        <p class="fmt-more">More placements</p><div class="fmt-radio-list">${extras}</div>
        <fieldset class="fmt-fieldset"><legend>Default for new fences</legend><div class="pref-grid">${defaults}</div></fieldset>
        <label class="fmt-check-row"><input id="fmt-fence-use-for-new" type="checkbox" checked><span>Use for new equations</span></label>
        <p class="fineprint">${target ? 'The placement applies to the fence at the cursor or in the selection.' : 'No fence is at the cursor: the placement applies to every fence in this equation.'} Ctrl+Shift+A cycles the fence at the cursor through the three standard placements.</p>
      </div>`, `<button class="btn secondary" type="button" id="fmt-fence-defaults">Factory settings</button><button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-fence-apply">Apply</button>`, { wide: true });
    byId('fmt-fence-defaults')?.addEventListener('click', () => {
      for (const group of FENCE_GROUPS) {
        const select = byId(`fmt-fence-default-${group.id}`);
        if (select) select.value = group.factory;
      }
    });
    byId('fmt-fence-apply')?.addEventListener('click', () => {
      const ed = editor();
      const chosen = radioValue('fmt-fence-valign', current);
      const useForNew = boxChecked(byId('fmt-fence-use-for-new'));
      const nextPlacement = {
        FencePointed: byId('fmt-fence-default-pointed')?.value || placement.FencePointed,
        FenceOther: byId('fmt-fence-default-other')?.value || placement.FenceOther,
      };
      const patch = useForNew ? { placement: nextPlacement } : {};
      let count = 0;
      if (ed) {
        const currentTarget = fenceTarget();
        ed.pushHistory();
        count = F.setFencePlacement(ed.doc, chosen, currentTarget || null);
        ed._commit();
      }
      commitEquationPrefs(patch, { useForNew, baseSize: false });
      ui().eqpUseForNew = useForNew;
      host.closeModal?.();
      const label = FENCE_PLACEMENTS.find(item => item.id === chosen)?.label || chosen;
      if (!count) toast(`Fence alignment set to “${label}” for new fences; there is no fence in this equation`, 'info', 2800);
      else toast(`Fence alignment set to “${label}” for ${count} fence${count === 1 ? '' : 's'}`, 'success', 2200);
    });
  }

  /** Ctrl+Shift+A: cycle the fence at the cursor or selection through the classic editor's three placements. */
  function cycleFenceAlignment() {
    const ed = editor();
    if (!ed) return null;
    const target = fenceTarget();
    if (!target) { toast('Place the cursor in a fence to change its alignment', 'info', 2400); return null; }
    ed.pushHistory();
    const next = F.cycleFencePlacement(target.node);
    ed._commit();
    const label = FENCE_PLACEMENTS.find(item => item.id === next)?.label || next;
    toast(`Fence alignment: ${label}`, 'success', 1600);
    return next;
  }

  function openDefineSpacingDialog() {
    const spacing = F.resolveSpacing(prefs().spacing);
    const placement = F.resolvePlacement(prefs().placement);
    const groups = SPACING_GROUP_DEFS.map(group => `
      <fieldset class="fmt-fieldset">
        <legend>${esc(group.title)}</legend>
        <div class="fmt-spacing-rows">
          ${group.keys.map(key => {
            const entry = spacingEntry(key);
            const unit = spacingUnit(key);
            const value = spacing[key];
            return `<div class="fmt-spacing-row" data-spacing-row="${esc(key)}">
              <span class="fmt-spacing-pic" data-spacing-picture="${esc(key)}">${spacingPicture(key)}</span>
              <label class="fmt-spacing-label" for="fmt-sp-${esc(key)}"><span class="fmt-spacing-name">${esc(entry.label)}</span><small class="fmt-spacing-hint">${esc(entry.hint)}</small></label>
              <span class="fmt-spacing-field"><input id="fmt-sp-${esc(key)}" data-spacing-key="${esc(key)}" data-spacing-unit="${esc(unit)}" class="fmt-spacing-input" type="number" step="0.01" value="${esc(fmtSpacingInput(value))}"><span class="fmt-spacing-unit">${esc(unit)}</span></span>
            </div>`;
          }).join('')}
        </div>
      </fieldset>`).join('');
    const placementFields = PLACEMENT_FIELDS.map(field => `
      <div class="form-block"><label for="fmt-placement-${esc(field.key)}">${esc(field.label)}</label>
        <select id="fmt-placement-${esc(field.key)}" data-placement-key="${esc(field.key)}" class="select full">
          ${field.options.map(option => `<option value="${esc(option.id)}" ${option.id === placement[field.key] ? 'selected' : ''}>${esc(option.label)}</option>`).join('')}
        </select></div>`).join('');
    const wantsNew = !!ui().eqpUseForNew;
    openDialog('Define Spacing', `
      <div class="guide-section">
        <p>Every spacing value and placement rule an equation uses. The picture beside each value shows what it measures and the unit is shown next to it: percentages follow the full size, the placement values are distances in em, and the spacing factors are percentages of the normal spacing.</p>
        <div class="fmt-spacing-scroll">${groups}</div>
        <fieldset class="fmt-fieldset"><legend>Placement for new equations</legend><div class="pref-grid">${placementFields}</div></fieldset>
        <label class="fmt-check-row"><input id="fmt-spacing-use-for-new" type="checkbox" ${wantsNew ? 'checked' : ''}><span>Use for new equations</span></label>
        <p class="fineprint">Ticked, the values apply to this equation and become the defaults for every new equation. Unticked, they apply to this equation only.</p>
      </div>`, `<button class="btn secondary" type="button" id="fmt-spacing-defaults">Factory settings</button><button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-spacing-save">Apply</button>`, { wide: true });
    byId('fmt-spacing-defaults')?.addEventListener('click', () => {
      for (const input of qa('[data-spacing-key]')) {
        const key = input.dataset.spacingKey;
        input.value = fmtSpacingInput(DEFAULT_EQP.spacing[key]);
      }
      for (const field of PLACEMENT_FIELDS) {
        const select = byId(`fmt-placement-${field.key}`);
        if (select) select.value = field.factory;
      }
    });
    byId('fmt-spacing-save')?.addEventListener('click', () => {
      const nextSpacing = { ...(prefs().spacing || {}) };
      for (const input of qa('[data-spacing-key]')) {
        const key = input.dataset.spacingKey;
        const n = Number(input.value);
        if (input.value.trim() === '' || !Number.isFinite(n)) {
          toast(`${spacingEntry(key).label} must be a number`, 'error', 2800);
          return;
        }
        nextSpacing[key] = Math.round(n * 1000) / 1000;
      }
      const nextPlacement = { ...(prefs().placement || {}) };
      for (const field of PLACEMENT_FIELDS) {
        const select = byId(`fmt-placement-${field.key}`);
        if (select && select.value) nextPlacement[field.key] = select.value;
      }
      const useForNew = boxChecked(byId('fmt-spacing-use-for-new'));
      ui().eqpUseForNew = useForNew;
      commitEquationPrefs({ spacing: nextSpacing, placement: nextPlacement }, { useForNew, baseSize: false });
      host.closeModal?.();
      toast(useForNew ? 'Spacing applied to this equation and to new equations' : 'Spacing applied to this equation', 'success', 1800);
    });
  }

  function fmtSpacingInput(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return '';
    return String(Math.round(n * 1000) / 1000);
  }

  // -------------------------------------------------------------------------
  // Format ▸ Matrix
  // -------------------------------------------------------------------------
  function matrixCommand(kind) {
    const ed = editor();
    const { target, row, col } = matrixCell();
    if (!ed || !target) { toast('Place the cursor in a matrix first', 'info', 2200); return false; }
    const matrix = target.node;
    ed.pushHistory();
    let moved = null;
    if (kind === 'addRowAbove') moved = F.matrixAddRow(matrix, row, 'above');
    else if (kind === 'addRowBelow') moved = F.matrixAddRow(matrix, row, 'below');
    else if (kind === 'addColLeft') moved = F.matrixAddColumn(matrix, col, 'left');
    else if (kind === 'addColRight') moved = F.matrixAddColumn(matrix, col, 'right');
    else if (kind === 'deleteRow') moved = F.matrixDeleteRow(matrix, row);
    else if (kind === 'deleteCol') moved = F.matrixDeleteColumn(matrix, col);
    if (!moved) { ed.history.pop(); toast(kind === 'deleteRow' ? 'A matrix needs at least one row' : 'A matrix needs at least one column', 'info', 2400); return false; }
    const nodeIndex = target.step?.nodeIndex;
    const parentSteps = (ed.cursor.steps || []).slice(0, -1);
    const nextRow = moved.row != null ? moved.row : row + (kind === 'addRowAbove' || kind === 'addRowBelow' ? 0 : 0);
    const nextCol = moved.col != null ? moved.col : col;
    ed.cursor = { steps: [...parentSteps, { nodeIndex, row: nextRow, col: nextCol }], offset: 0 };
    ed._commit();
    const labels = { addRowAbove: 'Row added above', addRowBelow: 'Row added below', addColLeft: 'Column added to the left', addColRight: 'Column added to the right', deleteRow: 'Row deleted', deleteCol: 'Column deleted' };
    toast(labels[kind] || 'Matrix changed', 'success', 1500);
    return true;
  }

  function openChangeMatrixDialog() {
    const { target } = matrixCell();
    if (!target) { toast('Place the cursor in a matrix first', 'info', 2200); return; }
    const matrix = target.node;
    const dims = F.matrixDimensions(matrix);
    const align = matrix.colAligns?.[0] || matrix.props?.align || 'c';
    const fence = matrix.props?.fence ?? 'paren';
    openDialog('Change Matrix', `
      <div class="guide-section">
        <div class="pref-grid">
          <div class="form-block"><label for="fmt-matrix-rows">Rows</label><input id="fmt-matrix-rows" type="number" min="1" max="20" step="1" value="${dims.rowCount}"></div>
          <div class="form-block"><label for="fmt-matrix-cols">Columns</label><input id="fmt-matrix-cols" type="number" min="1" max="20" step="1" value="${dims.colCount}"></div>
          <div class="form-block"><label for="fmt-matrix-align">Column alignment</label><select id="fmt-matrix-align" class="select full">
            <option value="l" ${align === 'l' ? 'selected' : ''}>Left</option>
            <option value="c" ${align === 'c' || align === 'al' ? 'selected' : ''}>Center</option>
            <option value="r" ${align === 'r' ? 'selected' : ''}>Right</option>
          </select></div>
          <div class="form-block"><label for="fmt-matrix-fence">Fence</label><select id="fmt-matrix-fence" class="select full">
            ${MATRIX_FENCES.map(f => `<option value="${esc(f.id)}" ${f.id === fence ? 'selected' : ''}>${esc(f.label)}</option>`).join('')}
          </select></div>
          <div class="form-block"><label for="fmt-matrix-rowgap">Row gap (em, empty = automatic)</label><input id="fmt-matrix-rowgap" type="number" min="0" max="4" step="0.02" value="${matrix.props?.rowGap ?? ''}"></div>
          <div class="form-block"><label for="fmt-matrix-colgap">Column gap (em, empty = automatic)</label><input id="fmt-matrix-colgap" type="number" min="0" max="4" step="0.02" value="${matrix.props?.colGap ?? ''}"></div>
        </div>
        <p class="fineprint">Existing elements stay in place; removed rows and columns are dropped when you apply.</p>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-matrix-apply">Apply</button>`);
    byId('fmt-matrix-apply')?.addEventListener('click', () => {
      const ed = editor();
      const current = matrixCell();
      if (!ed || !current.target) { host.closeModal?.(); return; }
      const rows = Number(byId('fmt-matrix-rows').value);
      const cols = Number(byId('fmt-matrix-cols').value);
      const nextAlign = byId('fmt-matrix-align').value;
      const nextFence = byId('fmt-matrix-fence').value;
      const rowGap = byId('fmt-matrix-rowgap').value.trim();
      const colGap = byId('fmt-matrix-colgap').value.trim();
      ed.pushHistory();
      const node = current.target.node;
      F.resizeMatrix(node, rows, cols);
      node.props = { ...(node.props || {}), align: nextAlign, fence: nextFence || null };
      node.colAligns = Array.from({ length: Math.max(1, cols) }, () => nextAlign);
      if (rowGap !== '' && Number.isFinite(Number(rowGap))) node.props.rowGap = Number(rowGap); else delete node.props.rowGap;
      if (colGap !== '' && Number.isFinite(Number(colGap))) node.props.colGap = Number(colGap); else delete node.props.colGap;
      ed.cursor = { steps: [...(ed.cursor.steps || []).slice(0, -1), { nodeIndex: current.target.step?.nodeIndex, row: Math.min(current.row, (node.rows.length || 1) - 1), col: Math.min(current.col, Math.max(0, cols - 1)) }], offset: 0 };
      ed._commit();
      host.closeModal?.();
      toast(`Matrix changed to ${node.rows.length}×${Math.max(1, ...node.rows.map(r => r.cells.length))}`, 'success', 1800);
    });
  }

  // -------------------------------------------------------------------------
  // Format ▸ Inline Equation, Reset Nudge
  // -------------------------------------------------------------------------
  function toggleInlineEquation() {
    const ed = editor();
    if (!ed) return false;
    const inline = ed.doc.style === 'inline';
    host.setDisplayStyle?.(!inline);
    toast(!inline ? 'Inline equation' : 'Display equation', 'success', 1500);
    return true;
  }

  function resetNudgeCommand() {
    const ed = editor();
    if (!ed) return 0;
    if (ed.hasSelection?.()) {
      const count = ed.applyToSelection(nodes => F.resetNudge(nodes));
      toast(count ? `Removed nudging from ${count} item${count === 1 ? '' : 's'}` : 'The selection has no nudging', count ? 'success' : 'info', 1800);
      return count;
    }
    ed.pushHistory();
    const count = F.resetNudge([ed.doc]);
    ed._commit();
    toast(count ? `Removed nudging from ${count} item${count === 1 ? '' : 's'}` : 'This equation has no nudging', count ? 'success' : 'info', 1800);
    return count;
  }

  // -------------------------------------------------------------------------
  // Style menu
  // -------------------------------------------------------------------------
  function styleCommand(styleId) {
    const ed = editor();
    const def = F.STYLE_BY_ID[styleId];
    if (!ed || !def) return 0;
    let count = 0;
    let scope = 'typing';
    if (ed.hasSelection?.()) {
      count = ed.applyToSelection(nodes => F.applyStyle(nodes, styleId));
      scope = 'selection';
    } else {
      const container = A.resolveContainer(ed.doc, ed.cursor.steps);
      const node = container && ed.cursor.offset > 0 ? container[ed.cursor.offset - 1] : null;
      if (node) {
        ed.pushHistory();
        count = F.applyStyle([node], styleId);
        ed._commit();
        scope = 'previous';
      }
    }
    ed.setTypingStyle(def.typing);
    host.refreshStatus?.();
    if (count) {
      toast(`${def.label} style applied to ${count} character${count === 1 ? '' : 's'}`, 'success', 1600);
    } else {
      toast(`${def.label} style — the characters you type now use this style`, 'info', 2000);
    }
    return scope === 'typing' ? 0 : count;
  }

  function openOtherStyleDialog() {
    const ed = editor();
    const current = ed?.typingStyle || 'math';
    openDialog('Other Style', `
      <div class="guide-section">
        <p>Assign a character style to the selected characters or to the characters you type next.</p>
        <div class="form-block"><label for="fmt-other-style">Style</label><select id="fmt-other-style" class="select full">
          ${F.OTHER_STYLES.map(s => `<option value="${s.role}" ${s.role === current ? 'selected' : ''}>${esc(s.label)}</option>`).join('')}
        </select></div>
        <p class="fineprint">The style stays active for the characters you type until you choose another style from the Style menu.</p>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-other-style-apply">Apply</button>`);
    byId('fmt-other-style-apply')?.addEventListener('click', () => {
      const chosen = byId('fmt-other-style').value;
      const option = F.OTHER_STYLES.find(s => s.role === chosen);
      applyOtherStyle(option);
      host.closeModal?.();
    });
  }

  function applyOtherStyle(option) {
    const ed = editor();
    if (!ed || !option) return 0;
    let count = 0;
    if (ed.hasSelection?.()) count = ed.applyToSelection(nodes => F.applyRole(nodes, option.role));
    else {
      const container = A.resolveContainer(ed.doc, ed.cursor.steps);
      const node = container && ed.cursor.offset > 0 ? container[ed.cursor.offset - 1] : null;
      if (node) { ed.pushHistory(); count = F.applyRole([node], option.role); ed._commit(); }
    }
    ed.setTypingStyle(option.role);
    host.refreshStatus?.();
    toast(count ? `${option.label} applied to ${count} character${count === 1 ? '' : 's'}` : `${option.label} style — the characters you type now use this style`, 'success', 1800);
    return count;
  }

  function fontOptionsHtml(fonts) {
    return fonts.map(font => `<option value="${esc(font)}"></option>`).join('');
  }

  function fillStyleFontLists(fonts) {
    const currentFamilies = {};
    for (const def of STYLE_CATALOG) {
      const input = byId(`fmt-style-${def.key}`);
      const family = F.parseStyleFont(input ? input.value : (prefs().styles?.[def.key] ?? def.factory)).family;
      if (family) currentFamilies[def.key] = family;
    }
    const all = fontListWithCurrent(fonts, currentFamilies);
    const dataList = byId('fmt-style-fonts');
    if (dataList) dataList.innerHTML = fontOptionsHtml(all);
    for (const def of STYLE_CATALOG) {
      const select = byId(`fmt-style-${def.key}-list`);
      if (!select) continue;
      const family = currentFamilies[def.key] || '';
      select.innerHTML = all.map(font => `<option value="${esc(font)}" ${font === family ? 'selected' : ''}>${esc(font)}</option>`).join('');
    }
  }

  /** Keyboard languages offered for linking a keyboard to the Text style or the maths styles. */
  function keyboardLanguageOptions() {
    const labels = {
      '': 'Not linked', 'en-US': 'English (United States)', 'en-GB': 'English (United Kingdom)',
      'de-DE': 'German (Germany)', 'fr-FR': 'French (France)', 'es-ES': 'Spanish (Spain)',
      'it-IT': 'Italian (Italy)', 'pt-BR': 'Portuguese (Brazil)', 'ru-RU': 'Russian (Russia)',
      'el-GR': 'Greek (Greece)', 'pl-PL': 'Polish (Poland)', 'tr-TR': 'Turkish (Turkey)',
      'zh-CN': 'Chinese (China)', 'ja-JP': 'Japanese (Japan)', 'ar-SA': 'Arabic (Saudi Arabia)',
    };
    const nav = win()?.navigator;
    const seen = new Set();
    const out = [];
    const add = code => {
      const tag = String(code || '').trim();
      if (!tag || seen.has(tag)) return;
      seen.add(tag);
      out.push([tag, labels[tag] || tag]);
    };
    add('');
    for (const code of Array.isArray(nav?.languages) ? nav.languages : []) add(code);
    for (const code of Object.keys(labels)) add(code);
    return out;
  }

  function openDefineStylesDialog() {
    const parsed = F.parseStyles(prefs().styles);
    const simple = F.simpleStyleState(prefs().styles);
    const language = prefs().language || {};
    const langOptions = keyboardLanguageOptions();
    const keyboardLanguageRow = (id, label, value) => `
      <div class="form-block"><label for="${esc(id)}">${esc(label)}</label>
        <select id="${esc(id)}" class="select full">
          ${langOptions.map(([code, text]) => `<option value="${esc(code)}" ${code === (value || '') ? 'selected' : ''}>${esc(text)}</option>`).join('')}
        </select></div>`;
    const simpleRow = (id, label, value) => `
      <div class="form-block"><label for="${esc(id)}">${esc(label)}</label>
        <input id="${esc(id)}" data-font-input="1" type="text" list="fmt-style-fonts" value="${esc(value)}" placeholder="${simple.mixed ? 'Advanced settings differ' : ''}" spellcheck="false" autocomplete="off">
      </div>`;
    const advancedRows = STYLE_CATALOG.map(def => {
      const entry = parsed[def.key];
      return `<div class="fmt-style-row" data-style-row="${esc(def.key)}">
        <span class="fmt-style-sample" aria-hidden="true">Aa</span>
        <label class="fmt-style-name" for="fmt-style-${esc(def.key)}">${esc(def.label)}</label>
        <input id="fmt-style-${esc(def.key)}" data-style-key="${esc(def.key)}" data-font-input="1" type="text" list="fmt-style-fonts" value="${esc(entry.family || DEFAULT_EQP.styles[def.key] || '')}" spellcheck="false" autocomplete="off" aria-label="${esc(def.label)} font">
        <select id="fmt-style-${esc(def.key)}-list" data-style-list="${esc(def.key)}" class="select fmt-style-list" aria-label="${esc(def.label)} installed fonts"></select>
        <label class="fmt-check-inline"><input id="fmt-style-${esc(def.key)}-bold" data-style-bold="${esc(def.key)}" type="checkbox" ${entry.bold ? 'checked' : ''}><span>Bold</span></label>
        <label class="fmt-check-inline"><input id="fmt-style-${esc(def.key)}-italic" data-style-italic="${esc(def.key)}" type="checkbox" ${entry.italic ? 'checked' : ''}><span>Italic</span></label>
      </div>`;
    }).join('');
    const wantsNew = !!ui().eqpUseForNew;
    openDialog('Define Styles', `
      <div class="guide-section">
        <div class="fmt-view-tabs" role="tablist" aria-label="Define Styles view">
          <button type="button" class="btn secondary fmt-view-tab" id="fmt-styles-view-simple" role="tab" aria-selected="true">Simple</button>
          <button type="button" class="btn secondary fmt-view-tab" id="fmt-styles-view-advanced" role="tab" aria-selected="false">Advanced</button>
        </div>
        <div id="fmt-styles-simple-view">
          <p>One primary font for text, functions, variables, numbers and vectors, and one font for Greek letters and symbols.</p>
          <p class="fineprint" id="fmt-style-simple-mixed" ${simple.mixed ? '' : 'hidden'}>The advanced settings do not fit the Simple view, so these boxes are blank. Change one here or use the Advanced view.</p>
          <div class="pref-grid">
            ${simpleRow('fmt-style-simple-primary', 'Primary font', simple.primary)}
            ${simpleRow('fmt-style-simple-greek', 'Greek and math fonts', simple.greek)}
          </div>
          <label class="fmt-check-row"><input id="fmt-style-simple-italic-variables" type="checkbox" ${simple.italicVariables ? 'checked' : ''}><span>Italic variables</span></label>
          <label class="fmt-check-row"><input id="fmt-style-simple-italic-greek" type="checkbox" ${simple.italicGreek ? 'checked' : ''}><span>Italic lower-case Greek</span></label>
        </div>
        <div id="fmt-styles-advanced-view" hidden>
          <p>Each of the eleven styles has its own font and Bold and Italic boxes. Fonts are listed from the fonts installed on this computer.</p>
          <div class="fmt-style-rows">${advancedRows}</div>
        </div>
        <p class="fineprint" id="fmt-style-font-source">Font lists show the fonts Formularly knows.${typeof win()?.queryLocalFonts === 'function' ? '' : ' This browser does not list the installed fonts, so the built-in list is shown.'}</p>
        <fieldset class="fmt-fieldset"><legend>Language/Keyboard</legend>
          <p class="fineprint">With more than one keyboard language installed, link a keyboard language to the Text style and another to the maths styles: switching the keyboard switches the style.</p>
          <div class="pref-grid">
            ${keyboardLanguageRow('fmt-style-lang-text', 'Text style keyboard language', language.TextStyle)}
            ${keyboardLanguageRow('fmt-style-lang-math', 'Maths styles keyboard language', language.MathStyles)}
          </div>
        </fieldset>
        <label class="fmt-check-row"><input id="fmt-styles-use-for-new" type="checkbox" ${wantsNew ? 'checked' : ''}><span>Use for new equations</span></label>
        <datalist id="fmt-style-fonts">${fontOptionsHtml(fontListWithCurrent(FALLBACK_FONTS, Object.fromEntries(Object.entries(parsed).map(([k, v]) => [k, v.family]))))}</datalist>
        <p class="fineprint">Ticked, the styles apply to this equation and become the defaults for every new equation. Unticked, they apply to this equation only.</p>
      </div>`, `<button class="btn secondary" type="button" id="fmt-styles-defaults">Factory settings</button><button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-styles-save">Apply</button>`, { wide: true });
    let view = 'simple';
    const showView = next => {
      view = next;
      const simpleView = byId('fmt-styles-simple-view');
      const advancedView = byId('fmt-styles-advanced-view');
      if (simpleView) simpleView.hidden = view !== 'simple';
      if (advancedView) advancedView.hidden = view !== 'advanced';
      byId('fmt-styles-view-simple')?.setAttribute('aria-selected', String(view === 'simple'));
      byId('fmt-styles-view-advanced')?.setAttribute('aria-selected', String(view === 'advanced'));
      byId('fmt-styles-view-simple')?.classList.toggle('is-active', view === 'simple');
      byId('fmt-styles-view-advanced')?.classList.toggle('is-active', view === 'advanced');
    };
    byId('fmt-styles-view-simple')?.addEventListener('click', () => showView('simple'));
    byId('fmt-styles-view-advanced')?.addEventListener('click', () => showView('advanced'));
    showView('simple');
    // A font list picked next to a style writes into that style's font box.
    for (const select of qa('[data-style-list]')) {
      select.addEventListener('change', () => {
        const input = byId(`fmt-style-${select.dataset.styleList}`);
        if (input && select.value) input.value = select.value;
      });
    }
    fillStyleFontLists(FALLBACK_FONTS);
    const fontsPromise = enumerateInstalledFonts(win());
    if (fontsPromise && typeof fontsPromise.then === 'function') {
      fontsPromise.then(result => {
        if (!byId('fmt-styles-save')) return; // the dialog was closed meanwhile
        fillStyleFontLists(result.fonts);
        const note = byId('fmt-style-font-source');
        if (note) note.textContent = result.source === 'installed'
          ? 'Font lists come from the fonts installed on this computer.'
          : 'Font lists show the fonts Formularly knows; this browser does not list the installed fonts, so the built-in list is shown.';
      }).catch(() => { /* keep the fallback list */ });
    }
    byId('fmt-styles-defaults')?.addEventListener('click', () => {
      const defaults = F.parseStyles(DEFAULT_EQP.styles);
      for (const def of STYLE_CATALOG) {
        const input = byId(`fmt-style-${def.key}`);
        if (input) input.value = defaults[def.key].family;
        const bold = byId(`fmt-style-${def.key}-bold`);
        if (bold) bold.checked = defaults[def.key].bold;
        const italic = byId(`fmt-style-${def.key}-italic`);
        if (italic) italic.checked = defaults[def.key].italic;
      }
      const simpleDefaults = F.simpleStyleState(DEFAULT_EQP.styles);
      const primary = byId('fmt-style-simple-primary');
      if (primary) primary.value = simpleDefaults.primary;
      const greek = byId('fmt-style-simple-greek');
      if (greek) greek.value = simpleDefaults.greek;
      const iv = byId('fmt-style-simple-italic-variables');
      if (iv) iv.checked = simpleDefaults.italicVariables;
      const ig = byId('fmt-style-simple-italic-greek');
      if (ig) ig.checked = simpleDefaults.italicGreek;
      const note = byId('fmt-style-simple-mixed');
      if (note) note.hidden = !simpleDefaults.mixed;
      const langText = byId('fmt-style-lang-text');
      if (langText) langText.value = '';
      const langMath = byId('fmt-style-lang-math');
      if (langMath) langMath.value = '';
      fillStyleFontLists(FALLBACK_FONTS);
    });
    byId('fmt-styles-save')?.addEventListener('click', () => {
      const currentStyles = prefs().styles || {};
      let nextStyles;
      if (view === 'simple') {
        nextStyles = F.applySimpleStyle(currentStyles, {
          primary: byId('fmt-style-simple-primary')?.value.trim() || '',
          greek: byId('fmt-style-simple-greek')?.value.trim() || '',
          italicVariables: boxChecked(byId('fmt-style-simple-italic-variables')),
          italicGreek: boxChecked(byId('fmt-style-simple-italic-greek')),
        });
      } else {
        nextStyles = { ...currentStyles };
        for (const def of STYLE_CATALOG) {
          const currentEntry = F.parseStyleFont(currentStyles[def.key] ?? DEFAULT_EQP.styles[def.key]);
          const input = byId(`fmt-style-${def.key}`);
          const family = input ? input.value.trim() : '';
          nextStyles[def.key] = F.composeStyleFont(family || currentEntry.family || DEFAULT_EQP.styles[def.key], {
            bold: boxChecked(byId(`fmt-style-${def.key}-bold`)),
            italic: boxChecked(byId(`fmt-style-${def.key}-italic`)),
          });
        }
      }
      const nextLanguage = {
        TextStyle: byId('fmt-style-lang-text')?.value || '',
        MathStyles: byId('fmt-style-lang-math')?.value || '',
      };
      const useForNew = boxChecked(byId('fmt-styles-use-for-new'));
      ui().eqpUseForNew = useForNew;
      commitEquationPrefs({ styles: nextStyles, language: nextLanguage }, { useForNew, baseSize: false });
      host.closeModal?.();
      toast(useForNew ? 'Styles applied to this equation and to new equations' : 'Styles applied to this equation', 'success', 1800);
    });
  }

  // -------------------------------------------------------------------------
  // Size menu
  // -------------------------------------------------------------------------
  function sizeCommand(level) {
    const ed = editor();
    const def = F.SIZE_BY_ID[level];
    if (!ed || !def) return 0;
    let count = 0;
    if (ed.hasSelection?.()) {
      count = ed.applyToSelection(nodes => F.applySize(nodes, level));
      toast(`${def.label} size applied to ${count} character${count === 1 ? '' : 's'}`, 'success', 1800);
    } else {
      toast(`${def.label} size — the characters you type now use this size`, 'info', 1800);
    }
    ed.setTypingSize(level);
    host.refreshStatus?.();
    return count;
  }

  function sizeStep(direction) {
    const ed = editor();
    if (!ed) return 0;
    const p = prefs();
    const stepPct = F.sizeIncrementPct(p);
    const stepPx = F.sizeIncrementPx(p);
    if (ed.hasSelection?.()) {
      const count = ed.applyToSelection(nodes => {
        let changed = 0;
        for (const node of F.textNodes(nodes)) {
          const current = F.nodeSizePercent(node, p);
          const next = Math.min(400, Math.max(20, Math.round(current + direction * stepPct)));
          if (next === 100) delete node.size; else node.size = { pct: next };
          changed += 1;
        }
        return changed;
      });
      toast(`${direction < 0 ? 'Smaller' : 'Larger'}: ${count} character${count === 1 ? '' : 's'} (${Math.round(stepPct)}%)`, 'success', 1800);
      return count;
    }
    const settings = ui();
    if (!Number.isFinite(settings.sizeBaseline)) settings.sizeBaseline = settings.baseFontSize || 32;
    settings.baseFontSize = Math.max(8, Math.min(200, (settings.baseFontSize || 32) + direction * stepPx));
    host.applyUiPrefs?.();
    host.saveUiPrefs?.();
    host.refreshStatus?.();
    toast(`Equation size: ${Math.round(settings.baseFontSize)}px`, 'success', 1500);
    return 1;
  }

  function resetSizeStep() {
    const ed = editor();
    if (!ed) return 0;
    if (ed.hasSelection?.()) {
      const count = ed.applyToSelection(nodes => F.applySize(nodes, 'full'));
      toast(`Reset to full size for ${count} character${count === 1 ? '' : 's'}`, 'success', 1800);
      return count;
    }
    const settings = ui();
    const base = F.baseFontSizeForPrefs(prefs());
    settings.baseFontSize = base;
    settings.sizeBaseline = base;
    host.applyUiPrefs?.();
    host.saveUiPrefs?.();
    host.refreshStatus?.();
    toast(`Equation size reset to ${base}px`, 'success', 1800);
    return 1;
  }

  function fullSizePoints() {
    return F.sizePercent('full', prefs()) === 100 ? Number(prefs().sizes?.Full?.value ?? prefs().sizes?.Full ?? 12) || 12 : 12;
  }

  function openOtherSizeDialog() {
    const ed = editor();
    const fullPt = fullSizePoints();
    const selected = ed?.hasSelection?.() ? F.textNodes(selectionNodes())[0] : null;
    const currentPct = selected ? F.nodeSizePercent(selected, prefs()) : 100;
    const initialPt = Math.round((fullPt * currentPct) / 100 * 2) / 2;
    openDialog('Other Size', `
      <div class="guide-section">
        <p>Enter an exact size in points. The full size is ${esc(String(fullPt))} pt, so a percentage is calculated from it.</p>
        <div class="pref-grid">
          <div class="form-block"><label for="fmt-other-size-pt">Size (pt)</label><input id="fmt-other-size-pt" type="number" min="1" max="200" step="0.5" value="${initialPt}"></div>
          <div class="form-block"><label for="fmt-other-size-pct">Percentage of full size</label><input id="fmt-other-size-pct" type="number" min="20" max="400" step="5" value="${Math.round(currentPct)}"></div>
        </div>
        <p class="fineprint">${selected ? 'Applies to the selected characters and to the characters you type next.' : 'Applies to the characters you type next, or select characters to resize them now.'}</p>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-other-size-apply">Apply</button>`);
    const pt = byId('fmt-other-size-pt'), pct = byId('fmt-other-size-pct');
    pt?.addEventListener('input', () => { pct.value = String(Math.round((Number(pt.value) / fullPt) * 100)); });
    pct?.addEventListener('input', () => { pt.value = String(Math.round((Number(pct.value) / 100) * fullPt * 2) / 2); });
    byId('fmt-other-size-apply')?.addEventListener('click', () => {
      const value = Math.min(400, Math.max(20, Number(pct.value) || 100));
      const e = editor();
      let count = 0;
      if (e?.hasSelection?.()) count = e.applyToSelection(nodes => F.applyExplicitSize(nodes, value));
      e?.setTypingSize(value === 100 ? 'full' : { pct: value });
      host.refreshStatus?.();
      host.closeModal?.();
      toast(count ? `Size ${value}% applied to ${count} character${count === 1 ? '' : 's'}` : `Size set to ${value}% for the characters you type`, 'success', 1800);
    });
  }

  function sizePreviewDoc() {
    const mark = (value, role, size) => {
      const node = A.char(value, role);
      if (size) node.size = size;
      return node;
    };
    return A.createMath([
      mark('x', 'variable'), mark('+', 'bin'),
      mark('y', 'variable', 'sub'), mark('+', 'bin'),
      mark('z', 'variable', 'subsub'), mark('+', 'bin'),
      mark('∑', 'symbol', 'symbol'), mark('a', 'variable', 'subsymbol'), mark('+', 'bin'),
      mark('U', 'user1', 'user1'), mark('+', 'bin'), mark('W', 'user2', 'user2'),
    ]);
  }

  function openDefineSizesDialog() {
    const sizes = F.resolveSizes(prefs().sizes);
    const fullPt = sizes.Full || 12;
    const rows = SIZE_CATALOG.map(def => {
      const value = sizes[def.key] ?? def.factory;
      return `<div class="fmt-size-row" data-size-row="${esc(def.key)}">
        <span class="fmt-size-pic" data-size-picture="${esc(def.key)}"></span>
        <label class="fmt-size-label" for="fmt-size-${esc(def.key)}"><span class="fmt-size-name">${esc(def.label)}</span><small class="fmt-size-affects">${esc(def.affects)}</small></label>
        <span class="fmt-spacing-field"><input id="fmt-size-${esc(def.key)}" data-size-key="${esc(def.key)}" data-size-unit="${esc(def.unit)}" class="fmt-spacing-input" type="number" min="1" max="400" step="${def.unit === 'pt' ? '0.5' : '1'}" value="${esc(String(value))}"><span class="fmt-spacing-unit">${esc(def.unit)}</span></span>
        <span class="fmt-size-pt" id="fmt-size-pt-${esc(def.key)}"></span>
      </div>`;
    }).join('');
    const incr = sizes.SmallLargeIncr ?? SIZE_INCREMENT.factory;
    openDialog('Define Sizes', `
      <div class="guide-section">
        <p>Point size for the whole equation and the percentage of it used by each type size. The Smaller and Larger commands use the step below.</p>
        <div class="fmt-size-rows">${rows}
          <div class="fmt-size-row" data-size-row="SmallLargeIncr">
            <span class="fmt-size-pic"></span>
            <label class="fmt-size-label" for="fmt-size-SmallLargeIncr"><span class="fmt-size-name">${esc(SIZE_INCREMENT.label)}</span><small class="fmt-size-affects">How much one press of Smaller or Larger changes the size.</small></label>
            <span class="fmt-spacing-field"><input id="fmt-size-SmallLargeIncr" data-size-key="${SIZE_INCREMENT.key}" data-size-unit="pt" class="fmt-spacing-input" type="number" min="0.25" max="12" step="0.25" value="${esc(String(incr))}"><span class="fmt-spacing-unit">pt</span></span>
            <span class="fmt-size-pt"></span>
          </div>
        </div>
        <div class="fmt-size-preview-wrap"><h3>Preview</h3><div id="fmt-sizes-preview" class="fmt-sizes-preview" aria-label="Preview of the seven sizes"></div>
          <p class="fineprint">x full · y subscript · z sub-subscript · ∑ symbol · a sub-symbol · U User 1 · W User 2 — redrawn from the values in this dialog.</p></div>
        <label class="fmt-check-row"><input id="fmt-sizes-use-for-new" type="checkbox" ${ui().eqpUseForNew ? 'checked' : ''}><span>Use for new equations</span></label>
        <p class="fineprint">Ticked, the sizes apply to this equation and become the defaults for every new equation. Unticked, they apply to this equation only.</p>
      </div>`, `<button class="btn secondary" type="button" id="fmt-sizes-defaults">Factory settings</button><button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-sizes-save">Apply</button>`, { wide: true });

    const dialogSizes = () => {
      const out = {};
      for (const def of SIZE_CATALOG) out[def.key] = Number(byId(`fmt-size-${def.key}`)?.value) || def.factory;
      out.SmallLargeIncr = Number(byId('fmt-size-SmallLargeIncr')?.value) || SIZE_INCREMENT.factory;
      return out;
    };
    const drawSizePreview = () => {
      const values = dialogSizes();
      for (const def of SIZE_CATALOG) {
        const cell = byId(`fmt-size-pt-${def.key}`);
        if (!cell) continue;
        const pct = def.key === 'Full' ? 100 : values[def.key];
        cell.textContent = def.key === 'Full' ? `${values.Full} pt` : `${Math.round(pct * 100) / 100}% = ${Math.round(values.Full * pct) / 100} pt`;
      }
      const preview = byId('fmt-sizes-preview');
      if (!preview) return;
      try {
        const px = Math.max(18, Math.min(48, Math.round(values.Full * 2)));
        const layout = layoutMath(sizePreviewDoc(), { editing: false, fontSize: px, sizes: { ...values } });
        preview.innerHTML = renderLayoutSvg(layout, { fontSize: px });
      } catch { preview.textContent = ''; }
    };
    for (const input of qa('[data-size-key]')) input.addEventListener('input', drawSizePreview);
    drawSizePreview();
    byId('fmt-sizes-defaults')?.addEventListener('click', () => {
      for (const def of SIZE_CATALOG) {
        const input = byId(`fmt-size-${def.key}`);
        if (input) input.value = String(def.factory);
      }
      const step = byId('fmt-size-SmallLargeIncr');
      if (step) step.value = String(SIZE_INCREMENT.factory);
      drawSizePreview();
    });
    byId('fmt-sizes-save')?.addEventListener('click', () => {
      const next = { ...(prefs().sizes || {}) };
      for (const input of qa('[data-size-key]')) {
        const key = input.dataset.sizeKey;
        const n = Number(input.value);
        if (input.value.trim() === '' || !Number.isFinite(n) || n <= 0) {
          const label = SIZE_CATALOG.find(def => def.key === key)?.label || SIZE_INCREMENT.label;
          toast(`${label} must be a positive number`, 'error', 2600);
          return;
        }
        const unit = input.dataset.sizeUnit;
        next[key] = key === 'Full' || key === 'SmallLargeIncr'
          ? { value: Math.round(n * 100) / 100, unit }
          : { value: Math.round(n * 10) / 10, unit };
      }
      const useForNew = boxChecked(byId('fmt-sizes-use-for-new'));
      ui().eqpUseForNew = useForNew;
      commitEquationPrefs({ sizes: next }, { useForNew, baseSize: true });
      host.closeModal?.();
      toast(useForNew ? 'Size definitions applied to this equation and to new equations' : 'Size definitions applied to this equation', 'success', 1800);
    });
  }

  // -------------------------------------------------------------------------
  // Preferences ▸ dialogs
  // -------------------------------------------------------------------------
  function openCutCopyPrefsDialog() {
    const copy = F.normalizeCopyPrefs(ui().copy);
    const cutCopy = F.normalizeCutCopyPrefs(ui().cutCopy);
    const radio = mode => `<label class="fmt-radio-row" data-copy-mode="${esc(mode.id)}">
        <input type="radio" name="fmt-cut-mode" value="${esc(mode.id)}" ${cutCopy.mode === mode.id ? 'checked' : ''}>
        <span><b>${esc(mode.label)}</b><br><span class="muted">${esc(mode.note)}</span></span>
      </label>`;
    const translatorOptions = (list) => list.map(item => `<option value="${esc(item.id)}" ${item.id === (list === F.APPLICATION_TRANSLATORS ? cutCopy.application : cutCopy.translator) ? 'selected' : ''}>${esc(item.name)}</option>`).join('');
    openDialog('Cut and Copy Preferences', `
      <div class="guide-section">
        <p>What Cut, Copy and dragging out of the editor put on the clipboard.</p>
        <div class="fmt-radio-list" id="fmt-cut-modes">
          ${F.CUT_COPY_MODES.map(radio).join('')}
        </div>
        <div id="fmt-cut-translation-options" class="fmt-cut-options">
          <div class="form-block"><label for="fmt-cut-translator">Translator</label><select id="fmt-cut-translator" class="select full">${translatorOptions(F.TRANSLATION_TRANSLATORS)}</select></div>
          <label class="fmt-check-row"><input id="fmt-cut-include-name" type="checkbox" ${cutCopy.includeTranslatorName ? 'checked' : ''}><span>Include translator name</span></label>
          <label class="fmt-check-row"><input id="fmt-cut-include-data" type="checkbox" ${cutCopy.includeEquationData ? 'checked' : ''}><span>Include the equation data so it pastes back as an editable equation</span></label>
        </div>
        <div id="fmt-cut-application-options" class="fmt-cut-options">
          <div class="form-block"><label for="fmt-cut-application">Application or website</label><select id="fmt-cut-application" class="select full">${translatorOptions(F.APPLICATION_TRANSLATORS)}</select></div>
        </div>
        <fieldset class="fmt-fieldset"><legend>Formularly's own copy choices</legend>
          <div class="form-block"><label for="fmt-copy-format">Plain-text format</label><select id="fmt-copy-format" class="select full">
            ${F.COPY_TEXT_FORMATS.map(f => `<option value="${f.id}" ${f.id === copy.textFormat ? 'selected' : ''}>${esc(f.label)}</option>`).join('')}
          </select></div>
          <label class="fmt-check-row"><input id="fmt-copy-object" type="checkbox" ${copy.includeObject ? 'checked' : ''}><span>Copy Formularly's editable equation object for Word and PowerPoint</span></label>
          <label class="fmt-check-row"><input id="fmt-copy-picture" type="checkbox" ${copy.includePicture ? 'checked' : ''}><span>Copy a picture of the equation for other applications</span></label>
        </fieldset>
        <p class="fineprint" id="fmt-cut-mode-note"></p>
        <pre class="code-preview small" id="fmt-cut-preview"></pre>
      </div>`, `<button class="btn secondary" type="button" id="fmt-copy-defaults">Factory settings</button><button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-copy-save">Apply</button>`, { wide: true });

    const formCutCopy = () => F.normalizeCutCopyPrefs({
      mode: radioValue('fmt-cut-mode', cutCopy.mode),
      translator: byId('fmt-cut-translator')?.value || cutCopy.translator,
      application: byId('fmt-cut-application')?.value || cutCopy.application,
      includeTranslatorName: boxChecked(byId('fmt-cut-include-name')),
      includeEquationData: boxChecked(byId('fmt-cut-include-data')),
    });
    const formCopy = () => F.normalizeCopyPrefs({
      textFormat: byId('fmt-copy-format')?.value || copy.textFormat,
      includeObject: boxChecked(byId('fmt-copy-object')),
      includePicture: boxChecked(byId('fmt-copy-picture')),
    });
    const sampleDoc = A.createMath([A.char('x', 'variable'), A.char('+', 'bin'), A.char('1', 'number')]);
    const translate = (id, ast, latex) => (typeof host.translate === 'function' ? host.translate(id, ast, latex) : undefined);
    const refreshCutCopy = () => {
      const nextCut = formCutCopy();
      const translationBox = byId('fmt-cut-translation-options');
      const applicationBox = byId('fmt-cut-application-options');
      if (translationBox) translationBox.hidden = nextCut.mode !== 'translation';
      if (applicationBox) applicationBox.hidden = nextCut.mode !== 'application';
      const note = byId('fmt-cut-mode-note');
      const preview = byId('fmt-cut-preview');
      try {
        const output = F.buildCopyOutput(sampleDoc, 'x+1', formCopy(), nextCut, { translate: (id, ast, latex) => translate(id, ast, latex) });
        if (note) note.textContent = output.mode === 'object'
          ? (output.object ? 'Copies the editable equation object' + (output.picture ? ' and a picture' : '') + ' — the default, so Word and PowerPoint paste an editable equation with no HTML or text.' : 'Copies the plain-text format chosen above.')
          : `Copies a translation with ${output.translator?.name || 'the chosen translator'}${output.includeTranslatorName ? ', with the translator name' : ''}${output.includeEquationData ? ', with the equation data for pasting back' : ''}.`;
        if (preview) preview.textContent = output.text.length > 400 ? `${output.text.slice(0, 400)}…` : output.text;
      } catch (error) {
        if (preview) preview.textContent = `Preview failed: ${error.message || error}`;
      }
    };
    const cutControls = [
      ...qa('#fmt-cut-modes input'), byId('fmt-cut-translator'), byId('fmt-cut-application'),
      byId('fmt-cut-include-name'), byId('fmt-cut-include-data'), byId('fmt-copy-format'),
      byId('fmt-copy-object'), byId('fmt-copy-picture'),
    ].filter(Boolean);
    for (const el of cutControls) el.addEventListener('change', refreshCutCopy);
    refreshCutCopy();
    byId('fmt-copy-defaults')?.addEventListener('click', () => {
      const defaults = F.DEFAULT_CUT_COPY;
      for (const el of qa('input[name="fmt-cut-mode"]')) {
        const on = el.value === defaults.mode;
        el.checked = on;
        if (on) el.setAttribute('checked', ''); else el.removeAttribute('checked');
      }
      const translator = byId('fmt-cut-translator'); if (translator) translator.value = defaults.translator;
      const application = byId('fmt-cut-application'); if (application) application.value = defaults.application;
      const name = byId('fmt-cut-include-name'); if (name) name.checked = defaults.includeTranslatorName;
      const data = byId('fmt-cut-include-data'); if (data) data.checked = defaults.includeEquationData;
      const format = byId('fmt-copy-format'); if (format) format.value = F.DEFAULT_COPY_PREFS.textFormat;
      const object = byId('fmt-copy-object'); if (object) object.checked = F.DEFAULT_COPY_PREFS.includeObject;
      const picture = byId('fmt-copy-picture'); if (picture) picture.checked = F.DEFAULT_COPY_PREFS.includePicture;
      refreshCutCopy();
    });
    byId('fmt-copy-save')?.addEventListener('click', () => {
      ui().copy = formCopy();
      ui().cutCopy = formCutCopy();
      host.applyUiPrefs?.();
      host.saveUiPrefs?.();
      host.closeModal?.();
      toast('Cut and copy preferences saved', 'success', 1800);
    });
  }

  function openWebGifPrefsDialog() {
    const web = F.normalizeWebPrefs(ui().web);
    const preview = () => F.htmlFragment(byId('fmt-web-template')?.value, { src: 'equation.png', alt: 'Quadratic formula', width: '320', height: '64' });
    openDialog('Web and GIF Preferences', `
      <div class="guide-section">
        <p>Settings for equation pictures saved or copied as images, and the HTML fragment written around them.</p>
        <div class="pref-grid">
          <div class="form-block"><label for="fmt-web-scale">PNG resolution (× device pixels)</label><input id="fmt-web-scale" type="number" min="1" max="4" step="0.5" value="${web.pngScale}"></div>
        </div>
        <label class="fmt-check-row"><input id="fmt-web-transparent" type="checkbox" ${web.transparent ? 'checked' : ''}><span>Transparent PNG background</span></label>
        <label class="fmt-check-row"><input id="fmt-web-embed" type="checkbox" ${web.embedFont ? 'checked' : ''}><span>Embed the STIX font in SVG files</span></label>
        <div class="form-block"><label for="fmt-web-template">HTML fragment for saved pictures</label>
          <textarea id="fmt-web-template" rows="2" spellcheck="false">${esc(web.htmlTemplate)}</textarea></div>
        <p class="fineprint">Placeholders: <code>{src}</code>, <code>{alt}</code>, <code>{width}</code>, <code>{height}</code>.</p>
        <pre class="code-preview small" id="fmt-web-preview">${esc(preview())}</pre>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-web-save">Apply</button>`);
    byId('fmt-web-template')?.addEventListener('input', () => { byId('fmt-web-preview').textContent = preview(); });
    byId('fmt-web-save')?.addEventListener('click', () => {
      ui().web = F.normalizeWebPrefs({
        pngScale: Number(byId('fmt-web-scale').value),
        transparent: byId('fmt-web-transparent').checked,
        embedFont: byId('fmt-web-embed').checked,
        htmlTemplate: byId('fmt-web-template').value,
      });
      host.saveUiPrefs?.();
      host.closeModal?.();
      toast('Web and GIF preferences saved', 'success', 1800);
    });
  }

  function openFunctionsDialog() {
    const list = ui().functions || [...F.DEFAULT_FUNCTIONS];
    openDialog('Functions Recognized', `
      <div class="guide-section">
        <p>Function names that Formularly recognises while you type in Math style. Type one name per line (or separate them with commas); recognised names are set upright with function spacing.</p>
        <div class="form-block"><label for="fmt-functions">Recognised functions</label>
          <textarea id="fmt-functions" rows="10" spellcheck="false">${esc(list.join('\n'))}</textarea></div>
        <label class="fmt-check-row"><input id="fmt-functions-apply-now" type="checkbox"><span>Also recognise these names in the current equation</span></label>
      </div>`, `<button class="btn secondary" type="button" id="fmt-functions-defaults">Factory list</button><button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-functions-save">Apply</button>`, { wide: true });
    byId('fmt-functions-defaults')?.addEventListener('click', () => { byId('fmt-functions').value = F.DEFAULT_FUNCTIONS.join('\n'); });
    byId('fmt-functions-save')?.addEventListener('click', () => {
      const functions = F.normalizeFunctions(byId('fmt-functions').value);
      ui().functions = functions;
      host.applyUiPrefs?.();
      host.saveUiPrefs?.();
      const ed = editor();
      if (byId('fmt-functions-apply-now').checked && ed) {
        ed.pushHistory();
        const count = F.recogniseFunctionsEverywhere(ed.doc, functions);
        ed._commit();
        toast(`Saved ${functions.length} function names; recognised ${count} name${count === 1 ? '' : 's'} in this equation`, 'success', 2400);
      } else {
        toast(`Saved ${functions.length} recognised function name${functions.length === 1 ? '' : 's'}`, 'success', 2000);
      }
      host.closeModal?.();
    });
  }

  function openWorkspacePrefsDialog() {
    const settings = ui();
    const rows = PREFS_FIELDS.map(field => {
      const value = settings[field.id];
      if (field.kind === 'select') {
        return `<div class="form-block"><label for="fmt-pref-${field.id}">${esc(field.label)}</label><select id="fmt-pref-${field.id}" data-pref="${field.id}" class="select full">${field.options.map(([v, l]) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>`;
      }
      if (field.kind === 'number') {
        return `<div class="form-block"><label for="fmt-pref-${field.id}">${esc(field.label)}</label><input id="fmt-pref-${field.id}" data-pref="${field.id}" type="number" min="${field.min}" max="${field.max}" step="${field.step}" value="${esc(String(value ?? 32))}"></div>`;
      }
      return `<div class="pref-row full"><span id="fmt-pref-${field.id}-label">${esc(field.label)}</span><button class="switch" id="fmt-pref-${field.id}" data-pref="${field.id}" role="switch" aria-checked="${value !== false && !!value}" aria-labelledby="fmt-pref-${field.id}-label"><span></span></button></div>`;
    }).join('');
    openDialog('Workspace Preferences', `
      <div class="guide-section">
        <p>Settings that shape the Formularly workspace. They are stored in this browser for this profile.</p>
        <div class="pref-grid">${rows}</div>
      </div>`, `<button class="btn secondary" type="button" id="fmt-pref-reset">Factory values</button><button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-pref-save">Apply</button>`, { wide: true });
    for (const el of $$('[data-pref]')) {
      if (el.classList.contains('switch')) {
        el.addEventListener('click', () => el.setAttribute('aria-checked', el.getAttribute('aria-checked') === 'true' ? 'false' : 'true'));
      }
    }
    byId('fmt-pref-reset')?.addEventListener('click', () => {
      const defaults = { theme: 'light', fontFamily: 'STIX Two Math', baseFontSize: 32, autoHistory: true, livePreview: true, draftAutosave: true, contrast: false, reduceMotion: false };
      for (const el of $$('[data-pref]')) {
        const key = el.dataset.pref;
        if (el.classList.contains('switch')) el.setAttribute('aria-checked', String(!!defaults[key]));
        else el.value = String(defaults[key]);
      }
    });
    byId('fmt-pref-save')?.addEventListener('click', () => {
      const next = {};
      for (const el of $$('[data-pref]')) {
        const key = el.dataset.pref;
        if (el.classList.contains('switch')) next[key] = el.getAttribute('aria-checked') === 'true';
        else if (el.type === 'number') next[key] = Math.max(16, Math.min(120, Number(el.value) || 32));
        else next[key] = el.value;
      }
      Object.assign(ui(), next);
      if (next.baseFontSize === (ui().sizeBaseline ?? ui().baseFontSize)) { /* keep baseline in step */ }
      host.applyUiPrefs?.();
      host.saveUiPrefs?.();
      host.closeModal?.();
      toast('Workspace preferences applied', 'success', 1800);
    });
  }

  function openObjectEditingPrefsDialog() {
    const store = state().objectSettings;
    const current = store?.get?.() || {};
    const field = (id, label, value) => `<div class="form-block"><label for="fmt-obj-${id}">${esc(label)}</label><input id="fmt-obj-${id}" type="number" value="${esc(String(value))}"></div>`;
    openDialog('Object Editing Preferences', `
      <div class="guide-section">
        <p>How Formularly equations behave inside Word, PowerPoint and other OLE applications.</p>
        <div class="pref-grid">
          <div class="form-block"><label for="fmt-obj-openMode">Open equations in</label><select id="fmt-obj-openMode" class="select full">
            <option value="panel" ${current.openMode === 'panel' ? 'selected' : ''}>Panel beside the document</option>
            <option value="window" ${current.openMode === 'window' ? 'selected' : ''}>Separate window</option>
          </select></div>
          <div class="form-block"><label for="fmt-obj-defaultKind">New equation display</label><select id="fmt-obj-defaultKind" class="select full">
            <option value="display" ${current.defaultKind !== 'inline' ? 'selected' : ''}>Display</option>
            <option value="inline" ${current.defaultKind === 'inline' ? 'selected' : ''}>Inline</option>
          </select></div>
          ${field('defaultFontSize', 'Default font size (pt)', current.defaultFontSize ?? 12)}
          <div class="form-block"><label for="fmt-obj-defaultColor">Default colour</label><input id="fmt-obj-defaultColor" type="text" value="${esc(current.defaultColor || '#111827')}" spellcheck="false"></div>
        </div>
        <label class="fmt-check-row"><input id="fmt-obj-confirmConvertToWord" type="checkbox" ${current.confirmConvertToWord !== false ? 'checked' : ''}><span>Confirm before converting to a Word equation</span></label>
        <label class="fmt-check-row"><input id="fmt-obj-showRevisions" type="checkbox" ${current.showRevisions ? 'checked' : ''}><span>Show revision details of an equation object</span></label>
        <label class="fmt-check-row"><input id="fmt-obj-autoSaveDraft" type="checkbox" ${current.autoSaveDraft !== false ? 'checked' : ''}><span>Save a draft while editing</span></label>
      </div>`, `<button class="btn secondary" data-close-modal>Cancel</button><button class="btn primary" id="fmt-obj-save">Apply</button>`, { wide: true });
    byId('fmt-obj-save')?.addEventListener('click', () => {
      const patch = {
        openMode: byId('fmt-obj-openMode').value,
        defaultKind: byId('fmt-obj-defaultKind').value,
        defaultFontSize: Number(byId('fmt-obj-defaultFontSize').value) || 12,
        defaultColor: byId('fmt-obj-defaultColor').value.trim() || '#111827',
        confirmConvertToWord: byId('fmt-obj-confirmConvertToWord').checked,
        showRevisions: byId('fmt-obj-showRevisions').checked,
        autoSaveDraft: byId('fmt-obj-autoSaveDraft').checked,
      };
      const result = store?.save?.(patch);
      state().objectPanel?.refresh?.();
      host.closeModal?.();
      const warnings = store?.warnings || [];
      toast(warnings.length ? `Saved with notes: ${warnings.join('; ')}` : 'Object editing preferences applied', warnings.length ? 'info' : 'success', warnings.length ? 3600 : 1800);
      return result;
    });
  }

  // -------------------------------------------------------------------------
  // Preferences ▸ Equation Preferences
  // -------------------------------------------------------------------------
  function loadFactorySettings() {
    state().prefs = cloneJson(DEFAULT_EQP);
    state().prefs.name = 'Factory settings';
    host.applyEquationPrefs?.({ baseSize: true });
    toast('Factory equation preferences loaded for this equation', 'success', 2200);
  }

  function loadNewEquationPreferences() {
    const saved = state().newEquationPrefs;
    state().prefs = cloneJson(saved && typeof saved === 'object' ? saved : DEFAULT_EQP);
    host.applyEquationPrefs?.({ baseSize: true });
    toast('Loaded the preferences for new equations', 'success', 2200);
  }

  function saveNewEquationPreferences() {
    state().newEquationPrefs = cloneJson(prefs());
    state().newEquationPrefs.name = state().newEquationPrefs.name || 'New equations';
    host.saveUiPrefs?.();
    host.refreshStatus?.();
    toast('Saved as the preferences for new equations', 'success', 2200);
  }

  function openLoadEqpDialog() {
    const current = prefs();
    openDialog('Load Equation Preferences', `
      <div class="guide-section">
        <p>Load sizes, styles and spacing from an <code>.eqp</code> equation preference file.</p>
        <div class="form-block"><label for="fmt-eqp-file">Preference file</label><input id="fmt-eqp-file" type="file" accept=".eqp,text/plain"></div>
        <label class="fmt-check-row"><input id="fmt-eqp-also-new" type="checkbox" checked><span>Also use these preferences for new equations</span></label>
        <p class="fineprint" id="fmt-eqp-status" role="status">Current preferences: ${esc(current.name || 'Custom')} — full size ${esc(String(current.sizes?.Full?.value ?? 12))} pt.</p>
      </div>`, `<button class="btn secondary" data-close-modal>Close</button>`);
    byId('fmt-eqp-file')?.addEventListener('change', async event => {
      const file = event.target.files?.[0];
      if (!file) return;
      try {
        const text = await file.text();
        const incoming = parseEqp(text);
        const merged = mergeEqp(prefs(), incoming);
        merged.name = incoming.name && incoming.name !== 'Imported' ? incoming.name : file.name.replace(/\.eqp$/i, '');
        state().prefs = merged;
        if (byId('fmt-eqp-also-new').checked) state().newEquationPrefs = cloneJson(merged);
        host.applyEquationPrefs?.({ baseSize: true });
        const status = byId('fmt-eqp-status');
        if (status) status.textContent = `Loaded ${file.name}: full size ${merged.sizes?.Full?.value ?? 12} pt, ${Object.keys(merged.styles || {}).length} styles, ${Object.keys(merged.spacing || {}).length} spacing values.`;
        toast(`Equation preferences loaded from ${file.name}`, 'success', 2600);
      } catch (error) {
        toast(`Could not read ${file.name}: ${error.message || error}`, 'error', 3600);
      }
    });
  }

  async function saveEqpToFile() {
    const p = prefs();
    const text = serializeEqp(p);
    const name = safeFileName(p.name || 'equation-preferences');
    const result = await saveTextFile({
      text, suggestedName: `${name}.eqp`, mime: 'text/plain',
      description: 'Equation preferences (.eqp)', extensions: ['.eqp'],
      window: win(), document: doc(),
    });
    if (result.ok) {
      toast(result.message, result.via === 'download' ? 'info' : 'success', result.via === 'download' ? 5200 : 2200);
    } else if (result.cancelled) {
      toast('Save cancelled', 'info', 1400);
    } else {
      toast(result.message || 'The preferences could not be saved', 'error', 3600);
    }
    return result;
  }

  // -------------------------------------------------------------------------
  // Dialog plumbing
  // -------------------------------------------------------------------------
  function openDialog(title, html, footer, opts) {
    host.openModal?.(title, html, footer, opts);
  }

  // -------------------------------------------------------------------------
  // Command table
  // -------------------------------------------------------------------------
  const commands = {
    'format.alignLeft': { run: () => alignLines('l'), enabled: () => true },
    'format.alignCenter': { run: () => alignLines('c'), enabled: () => true },
    'format.alignRight': { run: () => alignLines('r'), enabled: () => true },
    'format.alignAtEquals': { run: () => alignAt('='), enabled: () => alignTarget()?.kind !== 'matrix' },
    'format.alignAtDot': { run: () => alignAt('.'), enabled: () => alignTarget()?.kind !== 'matrix' },
    'format.alignTop': { run: () => alignVertical('top'), enabled: () => !!alignTarget() },
    'format.alignCenterV': { run: () => alignVertical('center'), enabled: () => !!alignTarget() },
    'format.alignBottom': { run: () => alignVertical('bottom'), enabled: () => !!alignTarget() },
    'format.colorDefault': { run: () => applyColorCommand(null), enabled: () => true },
    'format.colorOther': { run: () => openOtherColorDialog(), enabled: () => true },
    'format.colorEditMenu': { run: () => openEditColorMenuDialog(), enabled: () => true },
    'format.lineSpacing': { run: () => openLineSpacingDialog(), enabled: () => true },
    'format.matrixAddRowAbove': { run: () => matrixCommand('addRowAbove'), enabled: () => !!matrixTarget() },
    'format.matrixAddRowBelow': { run: () => matrixCommand('addRowBelow'), enabled: () => !!matrixTarget() },
    'format.matrixAddColLeft': { run: () => matrixCommand('addColLeft'), enabled: () => !!matrixTarget() },
    'format.matrixAddColRight': { run: () => matrixCommand('addColRight'), enabled: () => !!matrixTarget() },
    'format.matrixDeleteRow': { run: () => matrixCommand('deleteRow'), enabled: () => { const t = matrixTarget(); return !!t && (t.node.rows?.length || 0) > 1; } },
    'format.matrixDeleteCol': { run: () => matrixCommand('deleteCol'), enabled: () => { const t = matrixTarget(); return !!t && F.matrixDimensions(t.node).colCount > 1; } },
    'format.changeMatrix': { run: () => openChangeMatrixDialog(), enabled: () => !!matrixTarget() },
    'format.fenceAlignment': { run: () => openFenceAlignmentDialog(), enabled: () => true },
    'format.cycleFenceAlignment': { run: () => cycleFenceAlignment(), enabled: () => !!editor() },
    'format.inlineEquation': { run: () => toggleInlineEquation(), enabled: () => !!editor(), checked: () => editor()?.doc?.style === 'inline' },
    'format.resetNudge': { run: () => resetNudgeCommand(), enabled: () => hasAnyNudge() },
    'format.defineSpacing': { run: () => openDefineSpacingDialog(), enabled: () => true },

    'style.math': { run: () => styleCommand('math'), enabled: () => !!editor(), checked: () => (editor()?.typingStyle || 'math') === 'math' },
    'style.text': { run: () => styleCommand('text'), enabled: () => !!editor(), checked: () => editor()?.typingStyle === 'text' },
    'style.function': { run: () => styleCommand('function'), enabled: () => !!editor(), checked: () => editor()?.typingStyle === 'function' },
    'style.variable': { run: () => styleCommand('variable'), enabled: () => !!editor(), checked: () => editor()?.typingStyle === 'variable' },
    'style.greek': { run: () => styleCommand('greek'), enabled: () => !!editor(), checked: () => editor()?.typingStyle === 'greek' },
    'style.vector': { run: () => styleCommand('vector'), enabled: () => !!editor(), checked: () => editor()?.typingStyle === 'vector' },
    'style.user1': { run: () => styleCommand('user1'), enabled: () => !!editor(), checked: () => editor()?.typingStyle === 'user1' },
    'style.user2': { run: () => styleCommand('user2'), enabled: () => !!editor(), checked: () => editor()?.typingStyle === 'user2' },
    'style.other': { run: () => openOtherStyleDialog(), enabled: () => !!editor() },
    'style.define': { run: () => openDefineStylesDialog(), enabled: () => true },

    'size.full': { run: () => sizeCommand('full'), enabled: () => !!editor(), checked: () => !editor()?.typingSize },
    'size.sub': { run: () => sizeCommand('sub'), enabled: () => !!editor(), checked: () => editor()?.typingSize === 'sub' },
    'size.subsub': { run: () => sizeCommand('subsub'), enabled: () => !!editor(), checked: () => editor()?.typingSize === 'subsub' },
    'size.symbol': { run: () => sizeCommand('symbol'), enabled: () => !!editor(), checked: () => editor()?.typingSize === 'symbol' },
    'size.subsymbol': { run: () => sizeCommand('subsymbol'), enabled: () => !!editor(), checked: () => editor()?.typingSize === 'subsymbol' },
    'size.user1': { run: () => sizeCommand('user1'), enabled: () => !!editor(), checked: () => editor()?.typingSize === 'user1' },
    'size.user2': { run: () => sizeCommand('user2'), enabled: () => !!editor(), checked: () => editor()?.typingSize === 'user2' },
    'size.other': { run: () => openOtherSizeDialog(), enabled: () => !!editor() },
    'size.smaller': { run: () => sizeStep(-1), enabled: () => !!editor() },
    'size.larger': { run: () => sizeStep(1), enabled: () => !!editor() },
    'size.resetSmallerLarger': { run: () => resetSizeStep(), enabled: () => !!editor() },
    'size.define': { run: () => openDefineSizesDialog(), enabled: () => true },

    'prefs.cutCopy': { run: () => openCutCopyPrefsDialog(), enabled: () => true },
    'prefs.webGif': { run: () => openWebGifPrefsDialog(), enabled: () => true },
    'prefs.functions': { run: () => openFunctionsDialog(), enabled: () => true },
    'prefs.workspace': { run: () => openWorkspacePrefsDialog(), enabled: () => true },
    'prefs.customizeKeyboard': { run: () => host.openShortcutsModal?.(), enabled: () => !!state().shortcutStore && typeof host.openShortcutsModal === 'function' },
    'prefs.objectEditing': { run: () => openObjectEditingPrefsDialog(), enabled: () => !!state().objectSettings },
    'eqp.loadFactory': { run: () => loadFactorySettings(), enabled: () => true },
    'eqp.loadNew': { run: () => loadNewEquationPreferences(), enabled: () => true },
    'eqp.loadFile': { run: () => openLoadEqpDialog(), enabled: () => true },
    'eqp.saveNew': { run: () => saveNewEquationPreferences(), enabled: () => true },
    'eqp.saveFile': { run: () => saveEqpToFile(), enabled: () => true },
  };

  function run(commandId) {
    const entry = commands[commandId];
    if (!entry) return false;
    if (entry.enabled && !entry.enabled()) return false;
    const result = entry.run();
    syncBar();
    return result;
  }

  function isEnabled(commandId) {
    const entry = commands[commandId];
    if (!entry) return false;
    return entry.enabled ? !!entry.enabled() : true;
  }

  function isChecked(commandId) {
    const entry = commands[commandId];
    return entry?.checked ? !!entry.checked() : null;
  }

  // -------------------------------------------------------------------------
  // Menu models
  // -------------------------------------------------------------------------
  const cmd = (id, label, extra = {}) => ({ id, label, run: () => run(id), enabled: () => isEnabled(id), ...extra });
  const radio = (id, label, extra = {}) => cmd(id, label, { type: 'radio', checked: () => isChecked(id), ...extra });
  const check = (id, label, extra = {}) => cmd(id, label, { type: 'check', checked: () => isChecked(id), ...extra });
  const sep = { type: 'separator' };

  const formatMenu = {
    id: 'format', label: 'Format', accessKey: 'o',
    items: () => [
      cmd('format.alignLeft', 'Align Left', { shortcutId: 'format.alignLeft' }),
      cmd('format.alignCenter', 'Align Center', { shortcutId: 'format.alignCenter' }),
      cmd('format.alignRight', 'Align Right', { shortcutId: 'format.alignRight' }),
      sep,
      cmd('format.alignAtEquals', 'Align at =', { enabled: () => isEnabled('format.alignAtEquals'), description: alignAtDescription('=') }),
      cmd('format.alignAtDot', 'Align at .', { enabled: () => isEnabled('format.alignAtDot'), description: alignAtDescription('.') }),
      sep,
      cmd('format.alignTop', 'Align at Top', { description: 'Place the pile or matrix at the top of its line.', enabled: () => isEnabled('format.alignTop') }),
      cmd('format.alignCenterV', 'Align at Center', { description: 'Centre the pile or matrix on the maths axis.', enabled: () => isEnabled('format.alignCenterV') }),
      cmd('format.alignBottom', 'Align at Bottom', { description: 'Place the bottom of the pile or matrix on the baseline.', enabled: () => isEnabled('format.alignBottom') }),
      sep,
      { id: 'format.color', label: 'Color', submenu: () => colorMenuItems() },
      cmd('format.lineSpacing', 'Line Spacing…'),
      { id: 'format.matrix', label: 'Matrix', enabled: () => !!matrixTarget(), description: 'Place the cursor in a matrix to change it.', submenu: () => matrixSubmenu() },
      cmd('format.fenceAlignment', 'Fence Alignment…', { shortcutId: 'format.cycleFenceAlignment', description: 'How the fence brackets sit on the line. Ctrl+Shift+A cycles the fence at the cursor.' }),
      check('format.inlineEquation', 'Inline Equation'),
      cmd('format.resetNudge', 'Reset Nudge', { description: hasAnyNudge() ? 'Remove the nudge offsets from the selection or the equation.' : 'Select nudged items first; Ctrl+Arrow nudges the selected items.' }),
      cmd('format.defineSpacing', 'Define Spacing…'),
    ],
  };

  function alignAtDescription(char) {
    return `Align the lines of a pile at the first ${char}.`;
  }

  function matrixSubmenu() {
    const t = matrixTarget();
    return [
      cmd('format.matrixAddRowAbove', 'Add Row Above', { shortcut: 'Ctrl+M, A' }),
      cmd('format.matrixAddRowBelow', 'Add Row Below', { shortcut: 'Ctrl+M, B' }),
      cmd('format.matrixAddColLeft', 'Add Column to Left', { shortcut: 'Ctrl+M, L' }),
      cmd('format.matrixAddColRight', 'Add Column to Right', { shortcut: 'Ctrl+M, R' }),
      sep,
      cmd('format.matrixDeleteRow', 'Delete Row', { shortcut: 'Ctrl+M, D', description: t && (t.node.rows?.length || 0) <= 1 ? 'A matrix needs at least one row.' : '' }),
      cmd('format.matrixDeleteCol', 'Delete Column', { shortcut: 'Ctrl+M, Shift+D', description: t && F.matrixDimensions(t.node).colCount <= 1 ? 'A matrix needs at least one column.' : '' }),
      sep,
      cmd('format.changeMatrix', 'Change Matrix…'),
    ];
  }

  const styleMenu = {
    id: 'style', label: 'Style', accessKey: 'y',
    items: () => [
      radio('style.math', 'Math'),
      radio('style.text', 'Text'),
      radio('style.function', 'Function', { shortcutId: 'style.function' }),
      radio('style.variable', 'Variable', { shortcutId: 'style.variable' }),
      radio('style.greek', 'Greek-Symbol', { shortcutId: 'style.greek' }),
      radio('style.vector', 'Vector-Matrix', { shortcutId: 'style.vector' }),
      radio('style.user1', 'User 1', { shortcutId: 'style.user1' }),
      radio('style.user2', 'User 2', { shortcutId: 'style.user2' }),
      sep,
      cmd('style.other', 'Other…'),
      cmd('style.define', 'Define…'),
    ],
  };

  const sizeMenu = {
    id: 'size', label: 'Size', accessKey: 's',
    items: () => [
      radio('size.full', 'Full'),
      radio('size.sub', 'Subscript'),
      radio('size.subsub', 'Sub-Subscript'),
      radio('size.symbol', 'Symbol'),
      radio('size.subsymbol', 'Sub-Symbol'),
      radio('size.user1', 'User 1'),
      radio('size.user2', 'User 2'),
      cmd('size.other', 'Other…'),
      sep,
      cmd('size.smaller', 'Smaller', { shortcutId: 'size.smaller' }),
      cmd('size.larger', 'Larger', { shortcutId: 'size.larger' }),
      cmd('size.resetSmallerLarger', 'Reset Smaller/Larger'),
      sep,
      cmd('size.define', 'Define…'),
    ],
  };

  const preferencesMenu = {
    id: 'preferences', label: 'Preferences', accessKey: 'p',
    items: () => [
      cmd('prefs.cutCopy', 'Cut and Copy Preferences…'),
      cmd('prefs.webGif', 'Web and GIF Preferences…'),
      cmd('prefs.functions', 'Functions Recognized…'),
      cmd('prefs.workspace', 'Workspace Preferences…'),
      cmd('prefs.customizeKeyboard', 'Customize Keyboard…'),
      cmd('prefs.objectEditing', 'Object Editing Preferences…'),
      sep,
      {
        id: 'prefs.equationPreferences', label: 'Equation Preferences',
        submenu: () => [
          cmd('eqp.loadFactory', 'Load from Factory Settings…'),
          cmd('eqp.loadNew', 'Load from Preferences for New Equations'),
          cmd('eqp.loadFile', 'Load from File…'),
          sep,
          cmd('eqp.saveNew', 'Save to Preferences for New Equations'),
          cmd('eqp.saveFile', 'Save to File…'),
        ],
      },
    ],
  };

  return {
    menus: [formatMenu, styleMenu, sizeMenu, preferencesMenu],
    menuById: Object.fromEntries([formatMenu, styleMenu, sizeMenu, preferencesMenu].map(m => [m.id, m])),
    commands,
    run,
    isEnabled,
    isChecked,
    // dialog and command entry points used by tests and other parts of the app
    dialogs: {
      otherColor: openOtherColorDialog, editColorMenu: openEditColorMenuDialog,
      lineSpacing: openLineSpacingDialog, fenceAlignment: openFenceAlignmentDialog,
      defineSpacing: openDefineSpacingDialog, changeMatrix: openChangeMatrixDialog,
      otherStyle: openOtherStyleDialog, defineStyles: openDefineStylesDialog,
      otherSize: openOtherSizeDialog, defineSizes: openDefineSizesDialog,
      cutCopy: openCutCopyPrefsDialog, webGif: openWebGifPrefsDialog,
      functions: openFunctionsDialog, workspace: openWorkspacePrefsDialog,
      objectEditing: openObjectEditingPrefsDialog, loadEqp: openLoadEqpDialog,
    },
    actions: {
      alignLines, alignAt, alignVertical, applyColorCommand, matrixCommand, toggleInlineEquation,
      resetNudgeCommand, styleCommand, sizeCommand, sizeStep, resetSizeStep, cycleFenceAlignment, commitEquationPrefs,
      loadFactorySettings, loadNewEquationPreferences, saveNewEquationPreferences, saveEqpToFile,
    },
  };
}

export default { createFormatMenuSuite };
