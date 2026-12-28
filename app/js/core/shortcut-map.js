/**
 * Formularly — remappable shortcut preferences.
 *
 * Keeps user-edited key combinations separate from the command defaults:
 * definitions describe every application and editor command, a
 * `ShortcutRegistry` dispatches them, and `ShortcutPreferences` stores only the
 * commands that differ from their defaults. Stored preferences are versioned
 * and migrated from older plain-map or full-binding layouts, and every change
 * is validated for syntax and conflicts before it reaches the registry.
 */

import {
  parseCombo,
  comboId,
  formatCombo,
  detectPlatform,
  storageCombo,
  DEFAULT_CALCULATOR_SHORTCUTS,
} from './keyboard.js';
import { browserLocalStorage } from './web-storage.js';

export const SHORTCUT_STORAGE_KEY = 'eqe.shortcuts';
export const SHORTCUT_SCHEMA_VERSION = 1;

/** Display order for shortcut groups in the settings dialog. */
export const APP_SHORTCUT_GROUPS = Object.freeze([
  'Accessibility', 'File', 'Editing', 'Format', 'Insert', 'View', 'Navigation', 'Calculator', 'Editor', 'General',
]);

/** Application and editor commands with their default key combinations. */
export const DEFAULT_APP_SHORTCUTS = Object.freeze([
  { id: 'app.save', command: 'save', combos: ['Mod+S'], label: 'Save equation', description: 'Save the current equation as an .eqe file.', group: 'File', scope: 'global', allowInInput: true, order: 10 },
  { id: 'app.close', command: 'closeDocument', combos: ['Mod+F4'], label: 'Close document', description: 'Close the current equation document.', group: 'File', scope: 'global', allowInInput: true, order: 12 },
  { id: 'app.print', command: 'printDocument', combos: ['Mod+P'], label: 'Print', description: 'Print the current equation.', group: 'File', scope: 'global', allowInInput: true, order: 14 },
  { id: 'app.exit', command: 'exitApplication', combos: ['Alt+F4'], label: 'Exit', description: 'Close Formularly.', group: 'File', scope: 'global', allowInInput: true, order: 16 },
  { id: 'app.open', command: 'open', combos: ['Mod+O'], label: 'Open equation', description: 'Open an equation file or import a supported format.', group: 'File', scope: 'global', order: 20, when: ctx => !ctx.inEditable },
  { id: 'app.new', command: 'newEquation', combos: ['Mod+N'], label: 'New equation', description: 'Start a blank equation.', group: 'File', scope: 'global', order: 30, when: ctx => !ctx.inEditable },
  { id: 'app.mathInput', command: 'openMathInputPanel', combos: ['Mod+Shift+M'], label: 'Open Math Input Panel', description: 'Open the Math Input Panel for typed or handwritten maths.', group: 'Insert', scope: 'global', allowInInput: true, order: 35 },
  { id: 'editor.undo', command: 'undo', combos: ['Mod+Z'], label: 'Undo', description: 'Undo the last edit in the equation.', group: 'Editing', scope: 'editor', order: 40 },
  { id: 'editor.redo', command: 'redo', combos: ['Mod+Shift+Z', 'Mod+Y'], label: 'Redo', description: 'Redo the last undone edit.', group: 'Editing', scope: 'editor', order: 50 },
  { id: 'editor.bold', command: 'bold', combos: ['Mod+B'], label: 'Bold vector style', description: 'Toggle the bold vector role on the previous character.', group: 'Editing', scope: 'editor', order: 60 },
  { id: 'editor.italic', command: 'italic', combos: ['Mod+I'], label: 'Italic variable style', description: 'Toggle the italic variable role on the previous character.', group: 'Editing', scope: 'editor', order: 70 },
  { id: 'edit.selectAll', command: 'selectAll', combos: ['Mod+A'], label: 'Select all', description: 'Select the whole equation.', group: 'Editing', scope: 'editor', order: 80 },
  { id: 'edit.cut', command: 'cut', combos: ['Mod+X'], label: 'Cut', description: 'Copy the selection to the clipboard and remove it from the equation.', group: 'Editing', scope: 'editor', order: 82 },
  { id: 'edit.copy', command: 'copy', combos: ['Mod+C'], label: 'Copy', description: 'Copy the selection or equation to the clipboard.', group: 'Editing', scope: 'editor', order: 84 },
  { id: 'edit.paste', command: 'paste', combos: ['Mod+V'], label: 'Paste', description: 'Paste the clipboard into the equation.', group: 'Editing', scope: 'editor', order: 86 },
  { id: 'editor.latex', command: 'latex', combos: ['Mod+Shift+E'], label: 'Focus Live LaTeX', description: 'Focus and select the Live LaTeX source box.', group: 'Editing', scope: 'global', allowInInput: true, order: 90 },
  { id: 'editor.symbols', command: 'symbols', combos: ['Mod+G'], label: 'Find Greek symbols', description: 'Switch the symbol palette to Greek and focus its search box.', group: 'Editing', scope: 'global', order: 100, when: ctx => !ctx.inEditable },
  { id: 'editor.fraction', command: 'fraction', combos: ['Mod+F'], label: 'Insert fraction', description: 'Insert a fraction template at the caret.', group: 'Insert', scope: 'editor', order: 110 },
  { id: 'editor.root', command: 'root', combos: ['Mod+R'], label: 'Insert square root', description: 'Insert a square-root template at the caret.', group: 'Insert', scope: 'editor', order: 120 },
  { id: 'editor.superscript', command: 'superscript', combos: ['Mod+H'], label: 'Start superscript', description: 'Start a superscript on the previous atom or slot.', group: 'Insert', scope: 'editor', order: 130 },
  { id: 'editor.subscript', command: 'subscript', combos: ['Mod+L'], label: 'Start subscript', description: 'Start a subscript on the previous atom or slot.', group: 'Insert', scope: 'editor', order: 140 },
  { id: 'editor.subsup', command: 'subsup', combos: ['Mod+J'], label: 'Start sub and superscript', description: 'Start a combined subscript and superscript.', group: 'Insert', scope: 'editor', order: 150 },
  { id: 'view.showAll', command: 'viewShowAll', combos: ['Mod+Shift+Y'], label: 'Show All', description: 'Show spaces and alignment marks in the equation.', group: 'View', scope: 'global', allowInInput: true, order: 170 },
  { id: 'view.showNesting', command: 'viewShowNesting', combos: ['Mod+Shift+N'], label: 'Show Nesting', description: 'Show the nested slot structure of the equation.', group: 'View', scope: 'global', allowInInput: true, order: 172 },
  { id: 'view.symbolPalettes', command: 'viewSymbolPalettes', combos: ['Mod+Alt+K'], label: 'Symbol Palettes', description: 'Show or hide the symbol palettes.', group: 'View', scope: 'global', allowInInput: true, order: 174 },
  { id: 'view.templatePalettes', command: 'viewTemplatePalettes', combos: ['Mod+Alt+T'], label: 'Template Palettes', description: 'Show or hide the template palettes.', group: 'View', scope: 'global', allowInInput: true, order: 176 },
  { id: 'view.smallBar', command: 'viewSmallBar', combos: ['Mod+Alt+F'], label: 'Small Bar', description: 'Show or hide the small bar.', group: 'View', scope: 'global', allowInInput: true, order: 178 },
  { id: 'view.largeTabbedBar', command: 'viewLargeTabbedBar', combos: ['Mod+Alt+L'], label: 'Large Tabbed Bar', description: 'Show or hide the large tabbed bar.', group: 'View', scope: 'global', allowInInput: true, order: 180 },
  { id: 'view.smallTabbedBar', command: 'viewSmallTabbedBar', combos: ['Mod+Alt+S'], label: 'Small Tabbed Bar', description: 'Show or hide the small tabbed bar.', group: 'View', scope: 'global', allowInInput: true, order: 182 },
  { id: 'view.toolbar', command: 'viewToolbar', combos: ['Mod+Alt+B'], label: 'Toolbar', description: 'Show or hide the editor toolbar.', group: 'View', scope: 'global', allowInInput: true, order: 184 },
  { id: 'view.ruler', command: 'viewRuler', combos: ['Mod+Alt+R'], label: 'Ruler', description: 'Show or hide the ruler.', group: 'View', scope: 'global', allowInInput: true, order: 186 },
  { id: 'view.zoom100', command: 'zoom100', combos: ['Mod+1'], label: 'Zoom 100%', description: 'Set the editor zoom to 100%.', group: 'View', scope: 'global', allowInInput: true, order: 188 },
  { id: 'view.zoom200', command: 'zoom200', combos: ['Mod+2'], label: 'Zoom 200%', description: 'Set the editor zoom to 200%.', group: 'View', scope: 'global', allowInInput: true, order: 190 },
  { id: 'view.zoom400', command: 'zoom400', combos: ['Mod+4'], label: 'Zoom 400%', description: 'Set the editor zoom to 400%.', group: 'View', scope: 'global', allowInInput: true, order: 192 },
  { id: 'view.zoom800', command: 'zoom800', combos: ['Mod+8'], label: 'Zoom 800%', description: 'Set the editor zoom to 800%.', group: 'View', scope: 'global', allowInInput: true, order: 194 },
  { id: 'app.preferences', command: 'preferences', combos: ['Mod+Shift+P'], label: 'Open preferences', description: 'Open the preferences dialog.', group: 'General', scope: 'global', allowInInput: true, order: 160 },
  { id: 'format.alignLeft', command: 'alignLeft', combos: ['Mod+Shift+L'], label: 'Align left', description: 'Align the lines of a pile or equation to the left.', group: 'Format', scope: 'global', order: 200, when: ctx => !ctx.inEditable },
  { id: 'format.alignCenter', command: 'alignCenter', combos: ['Mod+Shift+J'], label: 'Align center', description: 'Centre the lines of a pile or equation.', group: 'Format', scope: 'global', order: 210, when: ctx => !ctx.inEditable },
  { id: 'format.alignRight', command: 'alignRight', combos: ['Mod+Shift+R'], label: 'Align right', description: 'Align the lines of a pile or equation to the right.', group: 'Format', scope: 'global', order: 220, when: ctx => !ctx.inEditable },
  { id: 'format.cycleFenceAlignment', command: 'cycleFenceAlignment', combos: ['Mod+Shift+A'], label: 'Cycle fence alignment', description: 'Cycle the fence at the cursor or selection through the three placements.', group: 'Format', scope: 'global', order: 225, when: ctx => !ctx.inEditable },
  { id: 'style.function', command: 'styleFunction', combos: ['Mod+Shift+F'], label: 'Function style', description: 'Assign the Function style to the selection and to characters typed next.', group: 'Format', scope: 'global', order: 230, when: ctx => !ctx.inEditable },
  { id: 'style.variable', command: 'styleVariable', combos: ['Mod+Shift+V'], label: 'Variable style', description: 'Assign the Variable style to the selection and to characters typed next.', group: 'Format', scope: 'global', order: 240, when: ctx => !ctx.inEditable },
  { id: 'style.greek', command: 'styleGreek', combos: ['Mod+Shift+G'], label: 'Greek-Symbol style', description: 'Type Greek letters: a → α, b → β, and so on.', group: 'Format', scope: 'global', order: 250, when: ctx => !ctx.inEditable },
  { id: 'style.vector', command: 'styleVector', combos: ['Mod+Shift+B'], label: 'Vector-Matrix style', description: 'Assign the bold Vector-Matrix style.', group: 'Format', scope: 'global', order: 260, when: ctx => !ctx.inEditable },
  { id: 'style.user1', command: 'styleUser1', combos: ['Mod+Shift+U'], label: 'User 1 style', description: 'Assign the User 1 style.', group: 'Format', scope: 'global', order: 270, when: ctx => !ctx.inEditable },
  { id: 'style.user2', command: 'styleUser2', combos: ['Mod+Alt+Shift+U'], label: 'User 2 style', description: 'Assign the User 2 style.', group: 'Format', scope: 'global', order: 280, when: ctx => !ctx.inEditable },
  { id: 'size.smaller', command: 'smaller', combos: ['Mod+;'], label: 'Smaller', description: 'Decrease the size of the selected characters, or the equation size when nothing is selected.', group: 'Format', scope: 'global', order: 290, when: ctx => !ctx.inEditable },
  { id: 'size.larger', command: 'larger', combos: ['Mod+:'], label: 'Larger', description: 'Increase the size of the selected characters, or the equation size when nothing is selected.', group: 'Format', scope: 'global', order: 300, when: ctx => !ctx.inEditable },
]);

/**
 * Defaults that differ in Formularly's own macOS window, where the usual Mac
 * keys are free. A web browser on a Mac keeps Cmd+W and Cmd+Q for itself, so
 * the page keeps the common defaults there.
 */
export const MAC_WINDOW_COMBOS = Object.freeze({
  'app.close': Object.freeze(['Mod+W']),
  'app.exit': Object.freeze(['Mod+Q']),
});

/** True for the bridge of Formularly's own window on macOS. */
export function isMacWindow(desktop) {
  return !!desktop && desktop.isNative === true && desktop.platform === 'macos';
}

/** Default bindings that apply to the window described by the desktop bridge. */
export function windowShortcutCombos(desktop) {
  return isMacWindow(desktop) ? MAC_WINDOW_COMBOS : {};
}

/** Legacy command names accepted when migrating stored shortcut maps. */
export const SHORTCUT_ALIASES = Object.freeze({
  save: 'app.save', saveEquation: 'app.save', saveFile: 'app.save',
  open: 'app.open', openEquation: 'app.open', openFile: 'app.open',
  new: 'app.new', newEquation: 'app.new',
  close: 'app.close', closeDocument: 'app.close', print: 'app.print', printDocument: 'app.print', exit: 'app.exit', exitApplication: 'app.exit',
  mathInput: 'app.mathInput', mathInputPanel: 'app.mathInput', openMathInputPanel: 'app.mathInput',
  preferences: 'app.preferences', prefs: 'app.preferences', settings: 'app.preferences',
  symbols: 'editor.symbols', greek: 'editor.symbols',
  undo: 'editor.undo', redo: 'editor.redo',
  bold: 'editor.bold', italic: 'editor.italic',
  end: 'edit.selectAll', selectAll: 'edit.selectAll', 'editor.end': 'edit.selectAll',
  cut: 'edit.cut', copy: 'edit.copy', paste: 'edit.paste',
  showAll: 'view.showAll', showNesting: 'view.showNesting', ruler: 'view.ruler', toolbar: 'view.toolbar',
  symbolPalettes: 'view.symbolPalettes', templatePalettes: 'view.templatePalettes', smallBar: 'view.smallBar',
  largeTabbedBar: 'view.largeTabbedBar', smallTabbedBar: 'view.smallTabbedBar',
  latex: 'editor.latex', liveLatex: 'editor.latex',
  fraction: 'editor.fraction', frac: 'editor.fraction',
  root: 'editor.root', sqrt: 'editor.root',
  superscript: 'editor.superscript', sup: 'editor.superscript',
  subscript: 'editor.subscript', sub: 'editor.subscript',
  subsup: 'editor.subsup', both: 'editor.subsup',
  evaluate: 'calculator.evaluate', clearEntry: 'calculator.clearEntry',
  historyPrev: 'calculator.historyPrev', historyNext: 'calculator.historyNext',
  toggleExact: 'calculator.toggleExact', cycleAngle: 'calculator.cycleAngle',
  copyResult: 'calculator.copyResult', insertIntoEditor: 'calculator.insertIntoEditor',
  memoryAdd: 'calculator.memoryAdd', memoryRecall: 'calculator.memoryRecall',
  memoryClear: 'calculator.memoryClear', ans: 'calculator.ans',
});

function comboTexts(value) {
  if (value == null) return [];
  if (typeof value === 'string') return [value];
  if (Array.isArray(value)) return value.flatMap(item => comboTexts(item));
  if (typeof value === 'object') {
    if ('combo' in value) return comboTexts(value.combo);
    if ('combos' in value) return comboTexts(value.combos);
    if ('keys' in value) return comboTexts(value.keys);
    if ('shortcut' in value) return comboTexts(value.shortcut);
  }
  return [];
}

function defaultComboMap(definitions) {
  const map = {};
  if (!definitions) return map;
  if (Array.isArray(definitions)) {
    for (const def of definitions) {
      if (!def || !def.id) continue;
      map[def.id] = comboTexts(def.combos ?? def.combo);
    }
    return map;
  }
  for (const [id, value] of Object.entries(definitions)) map[id] = comboTexts(value);
  return map;
}

function canonicalIds(texts, platform) {
  const ids = [];
  for (const text of texts) {
    try { ids.push(comboId(parseCombo(text, platform))); } catch { /* the caller reports invalid text */ }
  }
  return ids;
}

function resolveCommandId(rawId, known, aliases) {
  if (rawId == null) return null;
  const id = String(rawId).trim();
  if (!id) return null;
  if (!known.size) return id;
  if (known.has(id)) return id;
  if (aliases && Object.prototype.hasOwnProperty.call(aliases, id)) {
    const mapped = aliases[id];
    if (known.has(mapped)) return mapped;
  }
  for (const prefix of ['app.', 'editor.', 'calculator.', 'a11y.']) {
    if (known.has(prefix + id)) return prefix + id;
  }
  return null;
}

function defaultStorage() {
  return browserLocalStorage();
}

/**
 * Normalise stored shortcut data into the current schema.
 *
 * Accepts the current `{ version, overrides }` payload, strings of that JSON,
 * legacy plain `{ command: combo }` maps, arrays of `{ id, combo }` or
 * `[id, combo]` records, and `{ shortcuts: … }` / `{ bindings: … }` wrappers.
 * Unknown commands and invalid combinations are dropped with a warning;
 * entries equal to the defaults are removed so defaults can evolve.
 */
export function migrateShortcutData(raw, options = {}) {
  const platform = options.platform || detectPlatform();
  const defaults = defaultComboMap(options.defaults);
  const known = new Set(options.knownIds || Object.keys(defaults));
  const aliases = { ...SHORTCUT_ALIASES, ...(options.aliases || {}) };
  const warnings = [];
  const overrides = {};
  let migrated = false;
  if (raw == null || raw === '') {
    return { version: SHORTCUT_SCHEMA_VERSION, overrides, migrated, warnings };
  }
  let data = raw;
  if (typeof raw === 'string') {
    try { data = JSON.parse(raw); }
    catch {
      warnings.push('Stored shortcut preferences were not valid JSON; defaults are active.');
      return { version: SHORTCUT_SCHEMA_VERSION, overrides, migrated: true, warnings };
    }
  }
  if (data == null || typeof data !== 'object') {
    warnings.push('Stored shortcut preferences have an unexpected shape; defaults are active.');
    return { version: SHORTCUT_SCHEMA_VERSION, overrides, migrated: true, warnings };
  }
  const currentFormat = !Array.isArray(data)
    && data.version === SHORTCUT_SCHEMA_VERSION
    && data.overrides && typeof data.overrides === 'object' && !Array.isArray(data.overrides);
  if (!currentFormat) migrated = true;
  if (!Array.isArray(data) && typeof data.version === 'number' && data.version > SHORTCUT_SCHEMA_VERSION) {
    warnings.push('Stored shortcut preferences come from a newer format; recognised entries were kept.');
  }
  const source = Array.isArray(data) ? data
    : (data.overrides ?? data.shortcuts ?? data.bindings ?? data);
  let entries = [];
  if (Array.isArray(source)) {
    for (const item of source) {
      if (Array.isArray(item) && item.length >= 2) entries.push([item[0], item[1]]);
      else if (item && typeof item === 'object' && typeof item.id === 'string') {
        entries.push([item.id, item.combo ?? item.combos ?? item.keys ?? item.shortcut]);
      }
    }
  } else if (source && typeof source === 'object') {
    entries = Object.entries(source);
  }
  for (const [rawId, rawValue] of entries) {
    const id = resolveCommandId(rawId, known, aliases);
    if (!id) {
      warnings.push(`Unknown shortcut command “${rawId}” was ignored.`);
      migrated = true;
      continue;
    }
    const texts = comboTexts(rawValue).map(text => String(text).trim()).filter(Boolean);
    if (!texts.length) {
      warnings.push(`Shortcut “${String(rawValue)}” for ${id} is not valid and was ignored.`);
      migrated = true;
      continue;
    }
    const portable = [];
    for (const text of texts) {
      try {
        const normalized = storageCombo(parseCombo(text, platform), platform);
        if (!portable.includes(normalized)) portable.push(normalized);
      } catch {
        warnings.push(`Shortcut “${text}” for ${id} is not valid and was ignored.`);
        migrated = true;
      }
    }
    if (!portable.length) { migrated = true; continue; }
    if (Object.prototype.hasOwnProperty.call(overrides, id)) {
      warnings.push(`Shortcut for ${id} was listed more than once; the later value was used.`);
      migrated = true;
    }
    const defaultIds = canonicalIds(defaults[id] || [], platform);
    const portableIds = canonicalIds(portable, platform);
    if (defaultIds.length && defaultIds.join(' ') === portableIds.join(' ')) {
      delete overrides[id];
      migrated = true;
      continue;
    }
    if (portable.join('\u0000') !== texts.join('\u0000')) migrated = true;
    overrides[id] = portable.length === 1 ? portable[0] : portable;
  }
  return { version: SHORTCUT_SCHEMA_VERSION, overrides, migrated, warnings };
}

/**
 * Register application/editor shortcut definitions against a registry.
 * `handlers` maps command names (or ids) to functions, matching the
 * calculator installer convention.
 */
export function installAppShortcuts(registry, handlers = {}, options = {}) {
  const { definitions = DEFAULT_APP_SHORTCUTS, scope = null, filter = null, combos = {} } = options;
  const disposers = [];
  const ids = [];
  for (const def of definitions) {
    const handler = handlers[def.command] ?? handlers[def.id];
    if (typeof handler !== 'function') continue;
    if (filter && !filter(def)) continue;
    const binding = combos[def.id] ?? combos[def.command] ?? def.combos ?? def.combo;
    if (!binding || (Array.isArray(binding) && !binding.length)) continue;
    disposers.push(registry.register(binding, (event, ctx, entry) => handler(event, ctx, entry), {
      id: def.id,
      label: def.label,
      description: def.description,
      group: def.group || 'General',
      scope: scope || def.scope || 'global',
      allowInInput: !!def.allowInInput,
      when: def.when || options.when,
      preventDefault: def.preventDefault !== false,
      order: def.order ?? 0,
    }));
    ids.push(def.id);
  }
  const dispose = () => { for (const off of disposers.splice(0)) off(); };
  dispose.ids = [...ids];
  return dispose;
}

/** All built-in command definitions in display order. */
export function allDefaultShortcuts() {
  return [...DEFAULT_APP_SHORTCUTS, ...DEFAULT_CALCULATOR_SHORTCUTS];
}

/**
 * Persistent remapping layer over a ShortcutRegistry.
 *
 * Overrides are kept sparse (commands equal to their defaults are omitted) and
 * saved as versioned JSON. Invalid or conflicting entries in storage are
 * reported through `warnings` and skipped so the defaults stay usable.
 */
export class ShortcutPreferences {
  constructor({
    registry,
    storage = defaultStorage(),
    storageKey = SHORTCUT_STORAGE_KEY,
    platform = null,
    autoLoad = true,
  } = {}) {
    if (!registry) throw new TypeError('ShortcutPreferences needs a ShortcutRegistry.');
    this.registry = registry;
    this.platform = platform || registry.platform || detectPlatform();
    this.storage = storage;
    this.storageKey = storageKey;
    this.warnings = [];
    this._overrides = {};
    this._listeners = new Set();
    if (autoLoad) this.load();
  }

  /** Read, migrate and apply stored overrides; falls back to defaults on errors. */
  load() {
    this.warnings = [];
    let raw = null;
    try {
      raw = this.storage && typeof this.storage.getItem === 'function' ? this.storage.getItem(this.storageKey) : null;
    } catch {
      this.warnings.push('Shortcut preferences could not be read; defaults are active.');
    }
    const defaults = this.registry.defaults();
    const result = migrateShortcutData(raw, {
      platform: this.platform,
      defaults,
      knownIds: Object.keys(defaults),
    });
    this.warnings.push(...result.warnings);
    this.registry.resetAllBindings({ silent: true });
    const applied = {};
    let changed = result.migrated;
    for (const [id, value] of Object.entries(result.overrides)) {
      const texts = Array.isArray(value) ? value : [value];
      const check = this.registry.checkBinding(id, texts);
      if (!check.ok) {
        this.warnings.push(check.error);
        changed = true;
        continue;
      }
      try {
        this.registry.rebind(id, texts, { silent: true });
        applied[id] = Array.isArray(value) ? [...value] : value;
      } catch (error) {
        this.warnings.push(error.message);
        changed = true;
      }
    }
    this._overrides = applied;
    if (changed && raw != null) this.save();
    this._emit({ type: 'load', migrated: result.migrated });
    return this;
  }

  /** Versioned payload written to storage. */
  serialize() {
    const overrides = {};
    for (const [id, value] of Object.entries(this._overrides)) overrides[id] = Array.isArray(value) ? [...value] : value;
    return { version: SHORTCUT_SCHEMA_VERSION, overrides };
  }

  save() {
    if (!this.storage || typeof this.storage.setItem !== 'function') return false;
    try {
      this.storage.setItem(this.storageKey, JSON.stringify(this.serialize()));
      return true;
    } catch {
      this.warnings.push('Shortcut preferences could not be saved.');
      return false;
    }
  }

  /** Snapshot of the sparse overrides currently applied. */
  overrides() {
    const out = {};
    for (const [id, value] of Object.entries(this._overrides)) out[id] = Array.isArray(value) ? [...value] : value;
    return out;
  }

  _syncOverrides() {
    const overrides = {};
    for (const [id, value] of Object.entries(this.registry.bindingOverrides())) {
      const texts = (Array.isArray(value) ? value : [value]).map(text => {
        try { return storageCombo(text, this.platform); } catch { return text; }
      });
      overrides[id] = texts.length === 1 ? texts[0] : texts;
    }
    this._overrides = overrides;
  }

  /** Validate and apply a new combination for one command. */
  assign(id, combo) {
    if (!this.registry.has(id)) {
      return { ok: false, code: 'UNKNOWN_COMMAND', error: `Unknown shortcut command: ${id}`, conflicts: [] };
    }
    const inputs = (Array.isArray(combo) ? combo : [combo]).map(text => String(text ?? '').trim());
    if (!inputs.length || inputs.some(text => !text)) {
      return { ok: false, code: 'INVALID_COMBO', error: 'Shortcut cannot be empty.', conflicts: [] };
    }
    let normalized;
    try {
      normalized = inputs.map(text => storageCombo(parseCombo(text, this.platform), this.platform));
    } catch (error) {
      return { ok: false, code: error.code || 'INVALID_COMBO', error: error.message, conflicts: [] };
    }
    const check = this.registry.checkBinding(id, normalized);
    if (!check.ok) return check;
    let desc;
    try { desc = this.registry.rebind(id, normalized); }
    catch (error) {
      return { ok: false, code: error.code || 'INVALID_COMBO', error: error.message, conflicts: error.conflicts || [] };
    }
    this._syncOverrides();
    this.save();
    this._emit({ type: 'assign', id });
    return { ok: true, code: null, error: null, conflicts: [], id, combo: desc.combo, combos: desc.combos, keys: desc.keys };
  }

  /** Restore one command to its default combinations. */
  reset(id) {
    if (!this.registry.has(id)) {
      return { ok: false, code: 'UNKNOWN_COMMAND', error: `Unknown shortcut command: ${id}`, conflicts: [] };
    }
    const desc = this.registry.resetBinding(id);
    this._syncOverrides();
    this.save();
    this._emit({ type: 'reset', id });
    return { ok: true, code: null, error: null, conflicts: [], id, combo: desc.combo, combos: desc.combos, keys: desc.keys };
  }

  /** Restore every command to its default combinations. */
  resetAll() {
    this.registry.resetAllBindings();
    this._overrides = {};
    this.save();
    this._emit({ type: 'reset-all' });
    return { ok: true };
  }

  /** Commands with display names and default/current combinations for settings UI. */
  list() {
    return this.registry.list().map(item => {
      const entry = this.registry.get(item.id);
      const defaults = entry ? entry.defaultCombos.map(c => formatCombo(c.parsed, this.platform)) : [];
      return {
        ...item,
        defaultCombo: defaults[0] || '',
        defaultCombos: defaults,
        isCustom: this.registry.isCustomized(item.id),
      };
    });
  }

  subscribe(listener) {
    if (typeof listener !== 'function') throw new TypeError('Shortcut listener must be a function.');
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  _emit(change) {
    for (const listener of [...this._listeners]) {
      try { listener(change); } catch { /* listeners must not break preference updates */ }
    }
  }

  destroy() {
    this._listeners.clear();
  }
}

export default {
  SHORTCUT_STORAGE_KEY,
  SHORTCUT_SCHEMA_VERSION,
  APP_SHORTCUT_GROUPS,
  DEFAULT_APP_SHORTCUTS,
  SHORTCUT_ALIASES,
  migrateShortcutData,
  installAppShortcuts,
  allDefaultShortcuts,
  ShortcutPreferences,
};
