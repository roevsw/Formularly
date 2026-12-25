/**
 * Formularly — open equation documents.
 *
 * Keeps the list of documents opened in this session, which one is active,
 * whether it has unsaved changes and where it was last saved. The module is
 * independent of the DOM so it can be tested under `node --test`.
 */
import { equationTitle, safeFilename } from './download-name.js';

export const EQE_FORMAT = 'equation-editor';
export const EQE_VERSION = 1;
export const UNTITLED_TITLE = 'Untitled equation';

/** Last path segment of a file path, accepting both slash styles. */
export function basename(path) {
  return String(path ?? '').split(/[\\/]/).filter(Boolean).pop() || '';
}

/** Strip the extension from a file name. */
export function withoutExtension(name) {
  return String(name ?? '').replace(/\.[^./\\]+$/, '');
}

/** True when a title names the equation rather than being the blank default. */
export function isNamedTitle(title) {
  const text = String(title ?? '').trim();
  return !!text && text !== UNTITLED_TITLE;
}

/**
 * Heading for a document that has a file: the stored title when it carries a
 * real name, otherwise the file's own name without its extension.
 */
export function documentTitleForFile(name, storedTitle = '') {
  const stored = String(storedTitle ?? '').trim();
  if (isNamedTitle(stored)) return stored;
  const stem = withoutExtension(basename(name)).trim();
  return stem || UNTITLED_TITLE;
}

/** Suggested .eqe file name for a document name or equation title. */
export function suggestedEqeName(doc) {
  const docName = doc && (doc.name || basename(doc.path));
  const base = docName ? withoutExtension(docName) : equationTitle(doc && doc.title);
  return safeFilename(base || 'Equation', 'eqe');
}

/** Build the JSON payload stored in an .eqe file. */
export function buildEqeDocument({
  title = UNTITLED_TITLE,
  latex = '',
  ast = null,
  description = '',
  preferences = null,
  savedAt = new Date().toISOString(),
} = {}) {
  return {
    format: EQE_FORMAT,
    version: EQE_VERSION,
    title: equationTitle(title),
    latex: String(latex ?? ''),
    ast,
    description: String(description ?? ''),
    preferences,
    savedAt,
  };
}

/** Parse an .eqe / equation JSON file. Throws when the text is not an equation. */
export function parseEqeText(text) {
  let data;
  try { data = JSON.parse(String(text ?? '')); }
  catch { throw new Error('Not an equation file'); }
  if (data && data.ast && typeof data.ast === 'object') {
    return {
      title: typeof data.title === 'string' ? data.title : '',
      ast: data.ast,
      latex: typeof data.latex === 'string' ? data.latex : null,
      description: typeof data.description === 'string' ? data.description : '',
      preferences: data.preferences && typeof data.preferences === 'object' ? data.preferences : null,
    };
  }
  if (data && data.type === 'math') {
    return { title: '', ast: data, latex: null, description: '', preferences: null };
  }
  throw new Error('Not an equation file');
}

/** Comparable snapshot of everything that marks a document as modified. */
export function documentSnapshot(source = {}) {
  return {
    title: String(source.title ?? ''),
    latex: String(source.latex ?? ''),
    astJson: JSON.stringify(source.ast ?? null),
    description: String(source.description ?? ''),
    style: String(source.style || 'display'),
  };
}

/** True when two snapshots hold the same document content. */
export function snapshotsEqual(a, b) {
  if (!a || !b) return false;
  return a.title === b.title
    && a.latex === b.latex
    && a.astJson === b.astJson
    && a.description === b.description
    && a.style === b.style;
}

/** In-memory list of open documents with one active document. */
export class DocumentStore {
  constructor({ untitled = UNTITLED_TITLE } = {}) {
    this._documents = [];
    this._activeId = null;
    this._nextId = 1;
    this.untitled = untitled;
  }

  get active() {
    return this._documents.find(doc => doc.id === this._activeId) || null;
  }

  get activeId() { return this._activeId; }
  get size() { return this._documents.length; }

  list() { return this._documents.slice(); }

  get(id) { return this._documents.find(doc => doc.id === id) || null; }

  add(fields = {}) {
    const id = fields.id || `doc-${this._nextId++}`;
    if (fields.id) {
      const numeric = Number(String(fields.id).replace(/\D+/g, ''));
      if (Number.isFinite(numeric)) this._nextId = Math.max(this._nextId, numeric + 1);
    }
    const doc = {
      id,
      name: fields.name || '',
      path: fields.path || '',
      title: fields.title || this.untitled,
      dirty: !!fields.dirty,
      handle: fields.handle || null,
      method: fields.method || '',
      savedAt: fields.savedAt || 0,
      ast: fields.ast || null,
      latex: fields.latex || '',
      description: fields.description || '',
      style: fields.style || 'display',
      baseline: fields.baseline || null,
    };
    this._documents.push(doc);
    this._activeId = doc.id;
    return doc;
  }

  setActive(id) {
    const doc = this.get(id);
    if (!doc) return null;
    this._activeId = id;
    return doc;
  }

  update(id, patch = {}) {
    const doc = this.get(id);
    if (!doc) return null;
    Object.assign(doc, patch);
    return doc;
  }

  markDirty(id, dirty = true) {
    const doc = this.get(id);
    if (!doc) return null;
    doc.dirty = !!dirty;
    return doc;
  }

  markClean(id, patch = {}) {
    const doc = this.get(id);
    if (!doc) return null;
    Object.assign(doc, patch);
    doc.dirty = false;
    doc.baseline = documentSnapshot(doc);
    return doc;
  }

  /** Remove a document and activate its neighbour. */
  remove(id) {
    const index = this._documents.findIndex(doc => doc.id === id);
    if (index < 0) return { removed: null, active: this.active };
    const [removed] = this._documents.splice(index, 1);
    if (this._activeId === id) {
      const next = this._documents[index] || this._documents[index - 1] || null;
      this._activeId = next ? next.id : null;
    }
    return { removed, active: this.active };
  }

  dirtyDocuments() { return this._documents.filter(doc => doc.dirty); }
}

export default {
  EQE_FORMAT,
  EQE_VERSION,
  UNTITLED_TITLE,
  basename,
  withoutExtension,
  isNamedTitle,
  documentTitleForFile,
  suggestedEqeName,
  buildEqeDocument,
  parseEqeText,
  documentSnapshot,
  snapshotsEqual,
  DocumentStore,
};
