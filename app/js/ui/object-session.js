/**
 * Editor session for Formularly equation objects.
 *
 * Binds the WYSIWYG editor to a canonical equation object payload: load an
 * object into the editor, track semantic and formatting edits, save with
 * revision/hash updates, reopen, duplicate, and run the optional
 * "Convert to Word equation" command. Also owns the persisted object
 * settings (open mode, default display style, conversion confirmation).
 */
import * as A from '../core/ast.js';
import { browserLocalStorage } from '../core/web-storage.js';
import {
  EquationObjectError,
  buildEquationObject,
  parseEquationObject,
  updateEquationObject,
  duplicateEquationObject,
  extractEquationFromText,
  renderEquationMetrics,
  normalizeStyle,
  toWordOmml,
  latexOf,
  formatHash,
  semanticHash,
} from '../core/equation-object.js';

export const OBJECT_SETTINGS_KEY = 'formularly.objectSettings.v1';

/** Default opening mode for the current platform: separate windows on Windows desktop, panel elsewhere. */
export function platformDefaultOpenMode(env = typeof globalThis !== 'undefined' ? globalThis : null) {
  const nav = env && env.navigator;
  if (!nav) return 'panel';
  const platform = String((nav.userAgentData && nav.userAgentData.platform) || nav.platform || nav.userAgent || '');
  return /win/i.test(platform) ? 'window' : 'panel';
}

export const DEFAULT_OBJECT_SETTINGS = Object.freeze({
  openMode: platformDefaultOpenMode(),
  confirmConvertToWord: true,
  defaultKind: 'display',
  defaultFontSize: 12,
  defaultColor: '#111827',
  showRevisions: false,
  autoSaveDraft: true,
});

const OPEN_MODES = new Set(['panel', 'window']);
const KINDS = new Set(['display', 'inline']);

export function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(key, String(value)); },
    removeItem(key) { map.delete(key); },
    clear() { map.clear(); },
    key(index) { return [...map.keys()][index] ?? null; },
    get length() { return map.size; },
  };
}

export function browserStorage() {
  return browserLocalStorage() || memoryStorage();
}

/** Validate and complete a settings patch or stored settings object. */
export function validateObjectSettings(input = {}, base = DEFAULT_OBJECT_SETTINGS) {
  const warnings = [];
  const source = input && typeof input === 'object' && !Array.isArray(input) ? input : {};
  const out = { ...DEFAULT_OBJECT_SETTINGS, ...(base && typeof base === 'object' ? base : {}) };
  for (const key of Object.keys(source)) {
    if (!(key in DEFAULT_OBJECT_SETTINGS)) {
      warnings.push(`Unknown setting "${key}" ignored`);
      continue;
    }
    const value = source[key];
    if (key === 'openMode') {
      if (OPEN_MODES.has(value)) out.openMode = value;
      else warnings.push(`openMode must be "panel" or "window"; using "${out.openMode}"`);
    } else if (key === 'defaultKind') {
      if (KINDS.has(value)) out.defaultKind = value;
      else warnings.push(`defaultKind must be "display" or "inline"; using "${out.defaultKind}"`);
    } else if (key === 'defaultFontSize') {
      const size = Number(value);
      if (Number.isFinite(size) && size >= 4 && size <= 144) out.defaultFontSize = Math.round(size * 100) / 100;
      else warnings.push(`defaultFontSize must be between 4 and 144; using ${out.defaultFontSize}`);
    } else if (key === 'defaultColor') {
      if (typeof value === 'string' && value.trim()) out.defaultColor = value.trim();
      else warnings.push('defaultColor must be a non-empty colour string');
    } else {
      if (typeof value === 'boolean') out[key] = value;
      else warnings.push(`${key} must be true or false; using ${out[key]}`);
    }
  }
  return { settings: out, warnings };
}

export class ObjectSettingsStore {
  constructor(opts = {}) {
    this.storage = opts.storage || browserStorage();
    this.key = opts.key || OBJECT_SETTINGS_KEY;
    this.warnings = [];
    this._settings = null;
  }

  load() {
    let raw = null;
    try {
      raw = this.storage.getItem(this.key);
    } catch {
      raw = null;
    }
    let parsed = {};
    if (raw) {
      try {
        parsed = JSON.parse(raw);
      } catch {
        parsed = {};
        this.warnings = ['Stored object settings were not valid JSON; defaults restored'];
      }
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) parsed = {};
    const result = validateObjectSettings(parsed);
    this._settings = result.settings;
    if (result.warnings.length) this.warnings = result.warnings;
    return { ...this._settings };
  }

  get() {
    if (!this._settings) this.load();
    return { ...this._settings };
  }

  save(patch = {}) {
    const current = this.get();
    const result = validateObjectSettings(patch, current);
    this._settings = result.settings;
    this.warnings = result.warnings;
    try {
      this.storage.setItem(this.key, JSON.stringify(this._settings));
    } catch {
      this.warnings = [...this.warnings, 'Settings could not be persisted; kept for this session'];
    }
    return { ...this._settings };
  }

  reset() {
    this._settings = { ...DEFAULT_OBJECT_SETTINGS };
    this.warnings = [];
    try {
      this.storage.removeItem(this.key);
    } catch {
      /* ignore */
    }
    return { ...this._settings };
  }
}

/** Human-readable status line for a session status snapshot. */
export function objectStatusText(status) {
  if (!status || !status.hasObject) {
    return status && status.hasContent ? 'New equation (not saved)' : 'Empty editor';
  }
  const parts = [status.kind, `rev ${status.rev}`];
  if (status.semanticDirty) parts.push('edited');
  else if (status.formatDirty) parts.push('style changed');
  return `${status.id} · ${parts.join(' · ')}`;
}

export class EquationObjectSession {
  constructor(editor = null, opts = {}) {
    this.editor = editor;
    this.opts = { now: undefined, settings: null, renderPreview: true, ...opts };
    this.settings = opts.settings || new ObjectSettingsStore({
      storage: opts.storage,
      key: opts.settingsKey,
    });
    const defaults = this.settings.get();
    this._style = normalizeStyle({ fontSize: defaults.defaultFontSize, color: defaults.defaultColor });
    this._doc = null;
    this._kindOverride = null;
    this.object = null;
    this._listeners = new Map();
    this._attached = false;
    this._originalOnChange = null;
    this._lastStatusKey = null;
    this._lastSemanticDirty = null;
    this._attachEditor();
    this._emitStatus(true);
  }

  // -- editor adapter ------------------------------------------------------

  _attachEditor() {
    const ed = this.editor;
    if (!ed || typeof ed !== 'object' || this._attached) return;
    this._attached = true;
    const existing = typeof ed.onChange === 'function' ? ed.onChange : null;
    this._originalOnChange = existing;
    ed.onChange = (...args) => {
      if (existing) existing(...args);
      this._handleEditorChange(args[0]);
    };
  }

  detach() {
    const ed = this.editor;
    if (!ed || !this._attached) return;
    if (this._originalOnChange) ed.onChange = this._originalOnChange;
    this._attached = false;
  }

  _handleEditorChange() {
    const status = this.status();
    if (this._lastSemanticDirty !== status.semanticDirty) {
      this._lastSemanticDirty = status.semanticDirty;
      this._emit('change', status);
    }
    this._emitStatus();
  }

  refresh() {
    this._emitStatus(true);
    return this.status();
  }

  // -- event emitter -------------------------------------------------------

  on(event, handler) {
    if (typeof handler !== 'function') return () => {};
    if (!this._listeners.has(event)) this._listeners.set(event, new Set());
    this._listeners.get(event).add(handler);
    return () => this.off(event, handler);
  }

  off(event, handler) {
    const set = this._listeners.get(event);
    if (set) set.delete(handler);
  }

  _emit(event, payload) {
    const set = this._listeners.get(event);
    if (!set) return;
    for (const handler of [...set]) {
      try {
        handler(payload);
      } catch {
        /* listener errors must not break editing */
      }
    }
  }

  _emitStatus(force = false) {
    const status = this.status();
    const key = `${status.hasObject}:${status.id}:${status.rev}:${status.kind}:${status.dirty}:${status.semanticDirty}:${status.formatDirty}:${status.hasContent}`;
    if (force || key !== this._lastStatusKey) {
      this._lastStatusKey = key;
      this._emit('status', status);
    }
  }

  // -- document access -----------------------------------------------------

  currentDoc() {
    if (this.editor && this.editor.doc) return A.normalizeMath(this.editor.doc);
    return A.normalizeMath(this._doc || A.createMath([]));
  }

  _setEditorDoc(doc, opts = {}) {
    const normalized = A.normalizeMath(A.clone(doc));
    if (this.editor && typeof this.editor.setDoc === 'function') {
      this.editor.setDoc(normalized, { silent: true, ...opts });
    } else {
      this._doc = normalized;
    }
  }

  hasContent(doc = this.currentDoc()) {
    return Boolean(doc && Array.isArray(doc.children) && doc.children.length > 0);
  }

  currentKind() {
    if (this.editor && this.editor.doc) {
      return this.editor.doc.style === 'inline' ? 'inline' : 'display';
    }
    if (this._doc) return this._doc.style === 'inline' ? 'inline' : 'display';
    if (this._kindOverride) return this._kindOverride;
    if (this.object) return this.object.kind;
    return this.settings.get().defaultKind === 'inline' ? 'inline' : 'display';
  }

  style() {
    return { ...this._style };
  }

  setStyle(patch = {}) {
    this._style = normalizeStyle({ ...this._style, ...(patch && typeof patch === 'object' ? patch : {}) });
    this._emit('change', this.status());
    this._emitStatus();
    return { ...this._style };
  }

  setKind(kind) {
    if (!KINDS.has(kind)) {
      return { ok: false, action: 'set-kind', code: 'invalid-kind', message: 'kind must be "display" or "inline"' };
    }
    if (this.editor && typeof this.editor.setDisplayStyle === 'function') {
      this.editor.setDisplayStyle(kind === 'inline');
    } else if (this.editor && this.editor.doc) {
      this.editor.doc.style = kind;
      if (typeof this.editor.render === 'function') this.editor.render();
    } else {
      this._kindOverride = kind;
      if (this._doc) this._doc.style = kind;
    }
    this._emitStatus();
    return { ok: true, action: 'set-kind', kind: this.currentKind() };
  }

  // -- dirty state ---------------------------------------------------------

  _formatRenderBits() {
    return { font_size_pt: this._style.fontSize, color: this._style.color, dpi: 600 };
  }

  semanticDirty() {
    const doc = this.currentDoc();
    if (!this.object) return this.hasContent(doc);
    const stored = this.object.hashes && this.object.hashes.semantic;
    return semanticHash(doc) !== stored;
  }

  formatDirty() {
    const doc = this.currentDoc();
    if (!this.object) return this.hasContent(doc);
    const stored = this.object.hashes && this.object.hashes.format;
    return formatHash(doc, this._style, this._formatRenderBits()) !== stored;
  }

  isDirty() {
    return this.semanticDirty() || this.formatDirty();
  }

  status() {
    const doc = this.currentDoc();
    const hasObject = Boolean(this.object);
    const semantic = this.semanticDirty();
    const format = this.formatDirty();
    return {
      hasObject,
      hasContent: this.hasContent(doc),
      id: hasObject ? this.object.id : null,
      rev: hasObject ? this.object.rev : 0,
      kind: this.currentKind(),
      dirty: semantic || format,
      semanticDirty: semantic,
      formatDirty: format,
      title: hasObject ? ((this.object.metadata && this.object.metadata.title) || '') : '',
      latex: hasObject ? (this.object.latex || '') : '',
      updated: hasObject ? this.object.updated : null,
    };
  }

  // -- payload lifecycle ---------------------------------------------------

  _now(opts = {}) {
    const value = opts.now !== undefined ? opts.now : this.opts.now;
    return typeof value === 'function' ? value() : value;
  }

  load(payload, opts = {}) {
    const object = parseEquationObject(payload, {
      assignMissingId: true,
      render: opts.render !== undefined ? opts.render : (this.opts.renderPreview === false ? false : undefined),
      now: this._now(opts),
      pxPerEm: opts.pxPerEm || this.opts.pxPerEm,
    });
    this.object = object;
    this._style = normalizeStyle(object.style);
    this._kindOverride = null;
    this._setEditorDoc(object.ast, opts);
    this._lastSemanticDirty = false;
    this._emit('load', { object });
    this._emitStatus(true);
    return object;
  }

  loadFrom(payload, opts = {}) {
    try {
      const object = this.load(payload, opts);
      return { ok: true, action: 'load', object, message: `Loaded ${object.id} (rev ${object.rev})` };
    } catch (err) {
      return this._error(err, 'load');
    }
  }

  applyPasted(text, opts = {}) {
    const payload = extractEquationFromText(text);
    if (!payload) {
      return {
        ok: false,
        action: 'load',
        code: 'no-equation-payload',
        message: 'The text does not contain a Formularly equation object.',
      };
    }
    return this.loadFrom(payload, opts);
  }

  snapshot(opts = {}) {
    const doc = this.currentDoc();
    if (this.object) {
      const editorPrefs = this._editorPreferences();
      const result = updateEquationObject(this.object, doc, {
        kind: this.currentKind(),
        style: this._style,
        title: opts.title,
        description: opts.description,
        source: opts.source,
        now: this._now(opts),
        render: opts.render,
        force: opts.force,
        pxPerEm: opts.pxPerEm || this.opts.pxPerEm,
        ...(editorPrefs ? { extra: { preferences: editorPrefs } } : {}),
      });
      return result.object;
    }
    const editorPrefs = this._editorPreferences();
    return buildEquationObject(doc, {
      id: opts.id,
      kind: opts.kind || this.currentKind(),
      style: this._style,
      source: opts.source || 'editor',
      title: opts.title,
      description: opts.description,
      now: this._now(opts),
      render: opts.render,
      pxPerEm: opts.pxPerEm || this.opts.pxPerEm,
      ...(editorPrefs ? { extra: { preferences: editorPrefs } } : {}),
    });
  }

  _editorPreferences() {
    const sizes = this.editor?.opts?.sizes || null;
    const spacing = this.editor?.opts?.spacing || null;
    return sizes || spacing ? { ...(sizes ? { sizes } : {}), ...(spacing ? { spacing } : {}) } : null;
  }

  preview(opts = {}) {
    const preferences = this._editorPreferences() || this.object?.extra?.preferences || null;
    return renderEquationMetrics(this.currentDoc(), {
      fontSize: opts.fontSize != null ? opts.fontSize : this._style.fontSize,
      color: opts.color != null ? opts.color : this._style.color,
      dpi: opts.dpi || this.opts.dpi || 600,
      ...(preferences ? { preferences } : {}),
    });
  }

  insert(opts = {}) {
    const doc = this.currentDoc();
    if (!this.hasContent(doc)) {
      return {
        ok: false,
        action: 'insert',
        code: 'empty-equation',
        message: 'The editor has no equation to insert.',
      };
    }
    try {
      const editorPrefs = this._editorPreferences();
      const object = buildEquationObject(doc, {
        id: opts.id,
        kind: opts.kind || this.currentKind(),
        style: { ...this._style, ...(opts.style || {}) },
        source: opts.source || 'editor',
        title: opts.title,
        description: opts.description,
        now: this._now(opts),
        render: opts.render,
        pxPerEm: opts.pxPerEm || this.opts.pxPerEm,
        ...(editorPrefs ? { extra: { preferences: editorPrefs } } : {}),
      });
      this.object = object;
      this._style = normalizeStyle(object.style);
      this._lastSemanticDirty = false;
      this._emit('save', { action: 'inserted', object, changed: true, revisionBumped: false, previousRev: 0 });
      this._emitStatus(true);
      return {
        ok: true,
        action: 'inserted',
        object,
        changed: true,
        formatChanged: true,
        metadataChanged: false,
        revisionBumped: false,
        previousRev: 0,
        message: `Inserted ${object.id}`,
      };
    } catch (err) {
      return this._error(err, 'insert');
    }
  }

  save(opts = {}) {
    const doc = this.currentDoc();
    if (!this.hasContent(doc)) {
      return {
        ok: false,
        action: 'update',
        code: 'empty-equation',
        message: 'The editor has no equation to save.',
      };
    }
    if (!this.object) return this.insert(opts);
    try {
      const editorPrefs = this._editorPreferences();
      const result = updateEquationObject(this.object, doc, {
        kind: this.currentKind(),
        style: this._style,
        title: opts.title,
        description: opts.description,
        source: opts.source,
        now: this._now(opts),
        render: opts.render,
        force: opts.force,
        pxPerEm: opts.pxPerEm || this.opts.pxPerEm,
        ...(editorPrefs ? { extra: { preferences: editorPrefs } } : {}),
      });
      this.object = result.object;
      const action = result.changed ? 'updated' : (result.formatChanged || result.metadataChanged ? 'formatted' : 'unchanged');
      const message = action === 'updated'
        ? `Updated to revision ${result.object.rev}`
        : (action === 'unchanged' ? 'No changes to save' : 'Formatting updated');
      this._emit('save', { action, object: this.object, ...result });
      this._emitStatus(true);
      return { ok: true, action, ...result, message };
    } catch (err) {
      return this._error(err, 'update');
    }
  }

  reopen() {
    if (!this.object) {
      return { ok: false, action: 'reopen', code: 'no-object', message: 'No equation object is loaded.' };
    }
    this._style = normalizeStyle(this.object.style);
    this._setEditorDoc(this.object.ast, { silent: true });
    this._lastSemanticDirty = false;
    this._emit('load', { object: this.object });
    this._emitStatus(true);
    return { ok: true, action: 'reopen', object: this.object, message: `Restored ${this.object.id} (rev ${this.object.rev})` };
  }

  duplicate(opts = {}) {
    if (!this.object) {
      return { ok: false, action: 'duplicate', code: 'no-object', message: 'No equation object is loaded.' };
    }
    try {
      const object = duplicateEquationObject(this.object, {
        id: opts.id,
        now: this._now(opts),
        render: opts.render,
        pxPerEm: opts.pxPerEm || this.opts.pxPerEm,
      });
      this.object = object;
      this._style = normalizeStyle(object.style);
      this._setEditorDoc(object.ast, { silent: true });
      this._lastSemanticDirty = false;
      this._emit('save', { action: 'duplicated', object });
      this._emitStatus(true);
      return { ok: true, action: 'duplicated', object, message: `Duplicated as ${object.id}` };
    } catch (err) {
      return this._error(err, 'duplicate');
    }
  }

  convertToWordEquation(opts = {}) {
    const settings = this.settings.get();
    if (settings.confirmConvertToWord !== false && opts.confirmed !== true) {
      return {
        ok: false,
        action: 'convert-to-word',
        code: 'confirm-required',
        needsConfirmation: true,
        message: 'Convert to Word equation is optional and replaces the Formularly equation with a plain Word equation. Confirm to continue.',
      };
    }
    const doc = this.currentDoc();
    if (!this.hasContent(doc)) {
      return {
        ok: false,
        action: 'convert-to-word',
        code: 'empty-equation',
        message: 'The editor has no equation to convert.',
      };
    }
    try {
      const display = opts.display != null ? Boolean(opts.display) : this.currentKind() === 'display';
      const converted = toWordOmml(doc, { display, wrap: opts.wrap !== false });
      return {
        ok: true,
        action: 'convert-to-word',
        omml: converted.omml,
        display: converted.display,
        latex: converted.latex,
        message: 'Converted to a Word equation',
      };
    } catch (err) {
      return this._error(err, 'convert-to-word');
    }
  }

  _error(err, action) {
    if (err instanceof EquationObjectError) {
      return {
        ok: false,
        action,
        code: err.code,
        message: err.message,
        details: err.details || {},
      };
    }
    return {
      ok: false,
      action,
      code: 'error',
      message: String((err && err.message) || err),
    };
  }
}

/** Run one named object command against a session. */
export function runObjectCommand(session, name, args = {}) {
  if (!session || typeof session !== 'object') {
    return { ok: false, action: String(name), code: 'no-session', message: 'No editor session is available.' };
  }
  switch (name) {
    case 'insert': return session.insert(args);
    case 'update':
    case 'save': return session.save(args);
    case 'reopen': return session.reopen();
    case 'duplicate': return session.duplicate(args);
    case 'load': return session.loadFrom(args.payload !== undefined ? args.payload : args.text, args);
    case 'convert-to-word': return session.convertToWordEquation(args);
    case 'preview': return { ok: true, action: 'preview', render: session.preview(args) };
    case 'status': return { ok: true, action: 'status', status: session.status() };
    case 'set-style': {
      const style = session.setStyle(args.style || args);
      return { ok: true, action: 'set-style', style };
    }
    case 'set-kind': return session.setKind(args.kind);
    case 'latex': return { ok: true, action: 'latex', latex: latexOf(session.currentDoc()) };
    default:
      return {
        ok: false,
        action: String(name),
        code: 'unknown-command',
        message: `Unknown object command: ${String(name)}`,
      };
  }
}

export default {
  EquationObjectSession,
  ObjectSettingsStore,
  DEFAULT_OBJECT_SETTINGS,
  OBJECT_SETTINGS_KEY,
  validateObjectSettings,
  objectStatusText,
  runObjectCommand,
  memoryStorage,
  browserStorage,
};
