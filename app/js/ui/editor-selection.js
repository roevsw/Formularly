/**
 * Formularly — editor range selection.
 *
 * Adds keyboard (Shift+arrows, Ctrl+A), mouse-drag and clipboard range
 * selection to the WYSIWYG editor without changing its core module. Selected
 * ranges are extracted as real AST nodes (structure preserved) and can be
 * replaced or deleted in one undo step.
 */
import * as A from '../core/ast.js';
import { MIME, payloadFromAst, payloadFromText, astFromPayload, readDataTransfer, writeDataTransfer } from '../core/transfer.js';
import { extractEquationData } from '../core/format-core.js';
import { replaceTemplateNode, canReplaceTemplate } from '../core/template-replace.js';

export function stepKey(s) {
  if (!s) return '';
  if (s.slot != null) return `${s.nodeIndex}s${s.slot}`;
  if (s.col != null) return `${s.nodeIndex}r${s.row}c${s.col}`;
  if (s.row != null) return `${s.nodeIndex}r${s.row}`;
  return `${s.nodeIndex}`;
}

export function stepsKey(steps) {
  return (steps || []).map(stepKey).join('/');
}

/** Index every cursor boundary of the document in visual reading order. */
export function buildPositionIndex(doc) {
  const keyToRank = new Map();
  const rankToPos = [];
  const nodes = [];
  const containers = [];
  let rank = 0;
  const posKey = (steps, offset) => `${stepsKey(steps)}@${offset}`;
  const addPos = (steps, offset) => {
    const key = posKey(steps, offset);
    if (!keyToRank.has(key)) {
      keyToRank.set(key, rank);
      rankToPos.push({ steps: A.clone(steps), offset });
      rank += 1;
    }
    return keyToRank.get(key);
  };
  const visitContainer = (steps, container) => {
    const arr = Array.isArray(container) ? container : [];
    addPos(steps, 0);
    arr.forEach((node, i) => {
      if (node) visitNode(node, steps, i, arr);
      addPos(steps, i + 1);
    });
    containers.push({
      steps,
      container: arr,
      startRank: keyToRank.get(posKey(steps, 0)),
      endRank: keyToRank.get(posKey(steps, arr.length)),
    });
  };
  const visitNode = (node, parentSteps, index, parentArray) => {
    const info = {
      node, parentSteps, index, parentArray,
      startRank: keyToRank.get(posKey(parentSteps, index)),
      endRank: null,
    };
    nodes.push(info);
    if (node.type === 'matrix') {
      (node.rows || []).forEach((row, r) => (row.cells || []).forEach((cell, c) => {
        visitContainer([...parentSteps, { nodeIndex: index, row: r, col: c }], cell);
      }));
    } else if (node.type === 'pile') {
      (node.rows || []).forEach((row, r) => {
        visitContainer([...parentSteps, { nodeIndex: index, row: r }], row);
      });
    } else if (node.type === 'lines') {
      (node.lines || []).forEach((line, r) => {
        visitContainer([...parentSteps, { nodeIndex: index, row: r }], line);
      });
    } else if (Array.isArray(node.slots)) {
      const pr = node.props || {};
      const hiddenScriptSlot = s => (node.template === 'scripts' && !pr.tensor && !node.slots[s]?.length
        && ((s === 1 && pr.hasSub === false) || (s === 2 && pr.hasSup === false) || (s === 0 && pr.noBase)))
        || (node.template === 'arrow' && !node.slots[s]?.length
          && ((s === 0 && pr.hasAbove === false) || (s === 1 && pr.hasBelow === false)));
      node.slots.forEach((slot, s) => {
        if (hiddenScriptSlot(s)) return;
        visitContainer([...parentSteps, { nodeIndex: index, slot: s }], slot || []);
      });
    }
  };
  visitContainer([], doc?.children || []);
  for (const info of nodes) info.endRank = keyToRank.get(posKey(info.parentSteps, info.index + 1));
  const infoByNode = new Map(nodes.map(info => [info.node, info]));
  const containerByKey = new Map(containers.map(c => [stepsKey(c.steps), c]));
  return {
    keyToRank, rankToPos, nodes, containers, infoByNode, containerByKey,
    rankOf(steps, offset) {
      const r = keyToRank.get(posKey(steps || [], offset));
      return r == null ? null : r;
    },
  };
}

function samePos(a, b) {
  return a && b && a.offset === b.offset && stepsKey(a.steps) === stepsKey(b.steps);
}

/**
 * Bring the two ends of a selection (start before end) into the deepest box
 * that holds both. An end inside a structure moves to just before that
 * structure (start) or just after it (end), so the structure is selected
 * whole. Returns null when both ends already share a box.
 */
export function liftToCommonContainer(start, end) {
  const s = start?.steps || [];
  const e = end?.steps || [];
  let depth = 0;
  while (depth < s.length && depth < e.length && stepKey(s[depth]) === stepKey(e[depth])) depth += 1;
  if (depth === s.length && depth === e.length) return null;
  // Lines, piles and matrix cells keep their own row-by-row selection.
  if (depth < s.length && depth < e.length && s[depth].nodeIndex === e[depth].nodeIndex
    && (s[depth].row != null || e[depth].row != null)) return null;
  const common = s.slice(0, depth);
  const lift = (pos, side) => {
    if (pos.steps.length === depth) return { steps: A.clone(common), offset: pos.offset };
    const k = pos.steps[depth].nodeIndex;
    return { steps: A.clone(common), offset: side === 'start' ? k : k + 1 };
  };
  return { start: lift({ steps: s, offset: start.offset }, 'start'), end: lift({ steps: e, offset: end.offset }, 'end') };
}

// Templates that take a selection into their first slot, as in the classic editor:
// select x+1 and choose the square root to get √(x+1), the fraction to get
// (x+1)/□, a sum or integral to use it as the summand, a fence to bracket it.
const WRAP_TEMPLATES = new Set(['accent', 'overunder', 'strike', 'box', 'root', 'frac', 'nary', 'fence']);

// Structures whose Ctrl+click selects the whole structure as one item rather
// than the contents of its base box: accents and bars are the case the classic editor
// names, and boxes/strikes behave the same way because their frame belongs to
// the item.
const ITEM_WRAPPERS = new Set(['accent', 'box', 'strike']);
const ITEM_WRAPPER_OVERUNDER = new Set([
  'overline', 'underline', 'overbrace', 'underbrace',
  'overarrow', 'underarrow', 'overleftarrow', 'underleftarrow',
]);

/** True when Ctrl+click inside this template's base selects the whole item. */
function isItemWrapper(node) {
  if (!node || node.type !== 'template') return false;
  if (ITEM_WRAPPERS.has(node.template)) return true;
  if (node.template === 'overunder') return ITEM_WRAPPER_OVERUNDER.has(node.props?.kind || 'overline');
  return false;
}

/** True when Ctrl+click inside this slot selects the whole slot contents (a part). */
function isPartSlot(node, slot) {
  if (!node || node.type !== 'template') return false;
  switch (node.template) {
    case 'frac':
    case 'binom':
    case 'mixed':
    case 'root':
    case 'longdiv':
    case 'fence':
    case 'cases':
      return true;
    case 'scripts':
      return slot !== 0;
    case 'nary':
      return slot !== 0;
    case 'arrow':
      return slot === 0 || slot === 1;
    case 'overunder':
      return slot === 1;
    default:
      return false;
  }
}

/** Templates whose first slot holds the formatted base (accents, boxes, over/under, strikes). */
export function isWrappingSpec(spec) {
  if (!spec || typeof spec !== 'object') return false;
  if (spec.type === 'template') return WRAP_TEMPLATES.has(spec.template);
  if (spec.type) return WRAP_TEMPLATES.has(spec.type);
  return WRAP_TEMPLATES.has(spec.template);
}

function makeWrapperNode(spec, nodes) {
  let wrapper;
  if (spec && spec.type) wrapper = A.normalizeNode(A.clone(spec));
  else wrapper = A.createTemplateFromSpec(spec);
  if (!Array.isArray(wrapper.slots) || !wrapper.slots.length) wrapper.slots = [[]];
  wrapper.slots[0] = nodes.map(A.normalizeNode);
  return wrapper;
}

/** Collect every character node inside a selection, descending into fractions, scripts and matrices. */
function collectChars(value, out = []) {
  if (Array.isArray(value)) { for (const item of value) collectChars(item, out); return out; }
  const node = value;
  if (!node || typeof node !== 'object') return out;
  if (node.type === 'char') { out.push(node); return out; }
  if (Array.isArray(node.slots)) for (const slot of node.slots) collectChars(slot || [], out);
  if (Array.isArray(node.children)) collectChars(node.children, out);
  if (Array.isArray(node.lines)) for (const line of node.lines) collectChars(line || [], out);
  if (Array.isArray(node.rows)) {
    for (const row of node.rows) {
      if (Array.isArray(row)) collectChars(row, out);
      else if (row && Array.isArray(row.cells)) for (const cell of row.cells) collectChars(cell || [], out);
    }
  }
  return out;
}

export class EditorSelection {
  constructor(editor) {
    this.editor = editor;
    this.selection = null; // { anchor, focus }
    this._suppressClick = false;
    this._mouse = null;
    this._bound = false;
    this._installWrappers();
    this._bindMouse();
  }

  // -- index / geometry ----------------------------------------------------
  _index() { return buildPositionIndex(this.editor.doc); }

  _rank(pos, index) {
    if (!pos) return null;
    return index.rankOf(pos.steps || [], pos.offset);
  }

  _pos(steps, offset) {
    return { steps: A.clone(steps || []), offset };
  }

  getRange() {
    if (!this.selection) return null;
    const index = this._index();
    const ar = this._rank(this.selection.anchor, index);
    const fr = this._rank(this.selection.focus, index);
    if (ar == null || fr == null || ar === fr) return null;
    const anchorFirst = ar < fr;
    let startPos = anchorFirst ? this.selection.anchor : this.selection.focus;
    let endPos = anchorFirst ? this.selection.focus : this.selection.anchor;
    let a = Math.min(ar, fr), b = Math.max(ar, fr);
    // A selection whose ends sit in different boxes covers whole structures:
    // dragging from x²dx past the integral sign selects the whole integral,
    // and dragging from a limit into the body selects the integral too.
    const lifted = liftToCommonContainer(startPos, endPos);
    if (lifted) {
      const la = this._rank(lifted.start, index);
      const lb = this._rank(lifted.end, index);
      if (la != null && lb != null && la < lb) {
        startPos = lifted.start;
        endPos = lifted.end;
        a = la;
        b = lb;
      }
    }
    return {
      anchor: A.clone(this.selection.anchor), focus: A.clone(this.selection.focus),
      start: A.clone(startPos), end: A.clone(endPos),
      a, b, index,
    };
  }

  hasSelection() { return !!this.getRange(); }

  getSelection() {
    const r = this.getRange();
    return r ? { anchor: r.anchor, focus: r.focus, start: r.start, end: r.end } : null;
  }

  setSelection(anchor, focus) {
    const index = this._index();
    if (!anchor || !focus) { this.clear(); return; }
    const ar = this._rank(anchor, index);
    const fr = this._rank(focus, index);
    if (ar == null || fr == null || ar === fr) { this.clear(); return; }
    this.selection = { anchor: this._pos(anchor.steps, anchor.offset), focus: this._pos(focus.steps, focus.offset) };
    this.editor.cursor = { steps: A.clone(focus.steps), offset: focus.offset };
    this.editor.updateCaret?.();
    this._renderOverlay();
    this.editor.onCursor?.(this.editor.cursor);
  }

  selectAll() {
    const doc = this.editor.doc;
    const len = (doc.children || []).length;
    if (!len) { this.clear(); return; }
    this.setSelection({ steps: [], offset: 0 }, { steps: [], offset: len });
  }

  clear(redraw = true) {
    if (!this.selection) return;
    this.selection = null;
    if (redraw) {
      this._renderOverlay();
      this.editor.updateCaret?.();
    }
  }

  _collect(range) {
    const { index, a, b } = range;
    const contained = [];
    for (const info of index.nodes) {
      if (!(info.startRank >= a && info.endRank <= b && info.endRank > info.startRank)) continue;
      const owner = A.containerOwner(this.editor.doc, info.parentSteps);
      const parentInfo = owner ? index.infoByNode.get(owner) : null;
      const parentInside = parentInfo && parentInfo.startRank >= a && parentInfo.endRank <= b;
      if (!parentInside) contained.push(info);
    }
    contained.sort((x, y) => x.startRank - y.startRank);
    return contained;
  }

  getNodes() {
    const range = this.getRange();
    if (!range) return [];
    const infos = this._collect(range);
    const rows = this._structuredRows(infos);
    if (rows) return [rows];
    return infos.map(info => A.clone(info.node));
  }

  /**
   * A selection spanning more than one line of a multi-line node is kept as
   * a multi-line node (its lines stay separate lines when copied or cut).
   * Returns null when the selection does not span lines.
   */
  _structuredRows(infos) {
    if (infos.length < 2) return null;
    const doc = this.editor.doc;
    const groups = infos.map(info => {
      const last = info.parentSteps[info.parentSteps.length - 1];
      if (!last || last.row == null || last.col != null || last.slot != null) return null;
      const owner = A.containerOwner(doc, info.parentSteps);
      if (owner?.type !== 'lines' || !Array.isArray(owner.lines)) return null;
      return { info, owner, row: last.row };
    });
    if (groups.some(g => !g)) return null;
    const owner = groups[0].owner;
    if (!groups.every(g => g.owner === owner)) return null;
    const rowSet = new Set(groups.map(g => g.row));
    if (rowSet.size < 2) return null;
    const rowNumbers = [...rowSet].sort((a, b) => a - b);
    const outLines = [];
    for (let r = rowNumbers[0]; r <= rowNumbers[rowNumbers.length - 1]; r++) {
      const line = infos
        .filter((_, i) => groups[i].row === r)
        .slice()
        .sort((a, b) => a.index - b.index)
        .map(info => A.clone(info.node));
      outLines.push(line);
    }
    return A.normalizeNode({ type: 'lines', lines: outLines, align: owner.align, valign: owner.valign, props: A.clone(owner.props || {}) });
  }

  getLatex() {
    const nodes = this.getNodes();
    if (!nodes.length) return '';
    return payloadFromAst(A.createMath(nodes), { source: 'editor-selection' }).latex;
  }

  getPlainText() {
    const nodes = this.getNodes();
    return nodes.length ? A.toPlainText(A.createMath(nodes)) : '';
  }

  getPayload() {
    const nodes = this.getNodes();
    return payloadFromAst(A.createMath(nodes), { source: 'editor-selection' });
  }

  /**
   * Select one structure (the node at `index` in the container at `steps`),
   * as the classic editor does when Delete or Backspace meets a structure: the first
   * press selects it, the next press deletes it. `unwrapScripts` marks a
   * selection made by Backspace after x²: deleting it removes the scripts and
   * keeps the base, as the classic editor keeps the x.
   */
  selectNode(steps, index, opts = {}) {
    this.setSelection({ steps: A.clone(steps), offset: index }, { steps: A.clone(steps), offset: index + 1 });
    if (!this.selection) return false;
    if (opts.unwrapScripts) this.selection.unwrapScripts = true;
    return true;
  }

  /**
   * Select everything in one subscript or superscript box; deleting the
   * selection then removes that script altogether and keeps the base
   * (the classic editor selects the script, then deletes it, and never the base).
   */
  selectScriptSlot(nodeSteps, nodeIndex, slot) {
    const steps = [...A.clone(nodeSteps), { nodeIndex, slot }];
    const box = A.resolveContainer(this.editor.doc, steps) || [];
    this.setSelection({ steps, offset: 0 }, { steps: A.clone(steps), offset: box.length });
    if (!this.selection) return false;
    this.selection.removeScriptSlot = { steps: A.clone(nodeSteps), index: nodeIndex, slot };
    return true;
  }

  /** Select one whole node in a container (an accent, a character, a fraction…). */
  _selectNodeAt(steps, index) {
    const container = A.resolveContainer(this.editor.doc, steps);
    if (!container || index < 0 || index >= container.length) return false;
    this.setSelection({ steps: A.clone(steps), offset: index }, { steps: A.clone(steps), offset: index + 1 });
    return this.hasSelection();
  }

  /** Select the whole contents of one container (a limit, a script, a fraction part…). */
  _selectContainerContents(steps) {
    const container = A.resolveContainer(this.editor.doc, steps);
    if (!container || !container.length) return false;
    this.setSelection({ steps: A.clone(steps), offset: 0 }, { steps: A.clone(steps), offset: container.length });
    return this.hasSelection();
  }

  /** Pick the node in `container` whose laid-out span is nearest a point. */
  _nodeIndexAtPoint(steps, container, pt, fallbackOffset = 0) {
    const n = container.length;
    if (!n) return -1;
    if (n === 1) return 0;
    const key = stepsKey(steps);
    const byOffset = new Map();
    for (const h of this.editor.layout?.hits || []) {
      if (stepsKey(h.path) === key) byOffset.set(h.offset, h);
    }
    if (pt && Number.isFinite(pt.x) && byOffset.size >= 2) {
      let best = -1, bestDist = Infinity;
      for (let i = 0; i < n; i++) {
        const a = byOffset.get(i), b = byOffset.get(i + 1);
        if (!a || !b) continue;
        const x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x);
        const dist = pt.x < x0 ? x0 - pt.x : pt.x > x1 ? pt.x - x1 : 0;
        if (dist < bestDist) { bestDist = dist; best = i; }
        if (dist === 0) return i;
      }
      if (best >= 0) return best;
    }
    const o = Number(fallbackOffset);
    if (!Number.isFinite(o)) return 0;
    return Math.max(0, Math.min(n - 1, o >= n ? n - 1 : o));
  }

  /**
   * Ctrl+click selection: select the item under the hit position — a
   * character or a whole accent/bar, a limit or script box, a fraction part,
   * a matrix cell or pile row — so Ctrl+Arrow nudges that part alone.
   */
  selectItemAt(pos, pt = null) {
    if (!pos) return false;
    const steps = A.clone(pos.steps || []);
    const container = A.resolveContainer(this.editor.doc, steps);
    if (!container) return false;
    if (steps.length) {
      const last = steps[steps.length - 1];
      const parentSteps = steps.slice(0, -1);
      const parent = A.resolveContainer(this.editor.doc, parentSteps) || [];
      const owner = parent[last.nodeIndex];
      if (owner) {
        if (last.slot != null) {
          if (last.slot === 0 && isItemWrapper(owner)) {
            return this._selectNodeAt(parentSteps, last.nodeIndex);
          }
          if (isPartSlot(owner, last.slot)) {
            if (this._selectContainerContents(steps)) return true;
            return this._selectNodeAt(parentSteps, last.nodeIndex);
          }
        } else if (last.row != null || last.line != null) {
          if (this._selectContainerContents(steps)) return true;
          return this._selectNodeAt(parentSteps, last.nodeIndex);
        }
      }
    }
    const index = this._nodeIndexAtPoint(steps, container, pt, pos.offset);
    if (index < 0) return false;
    return this._selectNodeAt(steps, index);
  }

  /** Ctrl+click selection from a point in equation em units. */
  selectItemAtPoint(pt) {
    if (!pt || typeof this.editor._hitAtPoint !== 'function') return false;
    const pos = this.editor._hitAtPoint(pt);
    return pos ? this.selectItemAt(pos, pt) : false;
  }

  /** Ctrl+click selection from a DOM mouse event. */
  selectItemAtEvent(e) {
    const ed = this.editor;
    if (!ed.layout || !ed._svgEl || typeof ed._eventToEm !== 'function') return false;
    const pt = ed._eventToEm(e);
    if (!pt) return false;
    return this.selectItemAtPoint(pt);
  }

  // -- editing -------------------------------------------------------------
  deleteSelection(opts = {}) {
    const range = this.getRange();
    if (!range) return false;
    const removeSlot = this.selection?.removeScriptSlot;
    if (removeSlot && typeof this.editor._removeScriptSlot === 'function') {
      const parent = A.resolveContainer(this.editor.doc, removeSlot.steps);
      const node = parent?.[removeSlot.index];
      if (node?.type === 'template' && node.template === 'scripts') {
        this.selection = null;
        this.editor._removeScriptSlot(node, removeSlot.steps, removeSlot.index, removeSlot.slot, { history: opts.history !== false });
        return true;
      }
    }
    const infos = this._collect(range);
    if (this.selection?.unwrapScripts && infos.length === 1) {
      const info = infos[0];
      const n = info.node;
      const base = n?.slots?.[0] || [];
      if (n?.type === 'template' && n.template === 'scripts' && !n.props?.pre && !n.props?.tensor
        && base.length && info.parentArray?.[info.index] === n) {
        if (opts.history !== false) this.editor.pushHistory();
        info.parentArray.splice(info.index, 1, ...base);
        this.selection = null;
        this.editor.cursor = { steps: A.clone(info.parentSteps), offset: info.index + base.length };
        this.editor._commit();
        return true;
      }
    }
    if (opts.history !== false) this.editor.pushHistory();
    for (const info of infos.slice().sort((x, y) => y.startRank - x.startRank)) {
      const arr = info.parentArray;
      if (arr && arr[info.index] === info.node) arr.splice(info.index, 1);
    }
    this.selection = null;
    this.editor.cursor = { steps: A.clone(range.start.steps), offset: range.start.offset };
    this.editor._commit();
    return true;
  }

  replaceSelection(nodes, opts = {}) {
    const range = this.getRange();
    const list = (Array.isArray(nodes) ? nodes : [nodes]).map(A.normalizeNode).filter(Boolean);
    if (!range) return this._origInsertNodes(list, opts);
    this.editor.pushHistory();
    const infos = this._collect(range);
    for (const info of infos.slice().sort((x, y) => y.startRank - x.startRank)) {
      const arr = info.parentArray;
      if (arr && arr[info.index] === info.node) arr.splice(info.index, 1);
    }
    const container = A.resolveContainer(this.editor.doc, range.start.steps) || this.editor.doc.children;
    const at = Math.max(0, Math.min(range.start.offset, container.length));
    container.splice(at, 0, ...list);
    this.selection = null;
    this.editor.cursor = { steps: A.clone(range.start.steps), offset: at + list.length };
    if (opts.cursor) this.editor.cursor = opts.cursor(this.editor.cursor, list);
    this.editor._commit();
    return this.editor.cursor;
  }

  insertOrReplace(nodes, opts = {}) {
    if (this.hasSelection()) return this.replaceSelection(nodes, opts);
    return this._origInsertNodes(nodes, opts);
  }

  /**
   * Replace the selected template with another choice, keeping what was typed
   * in its boxes (the classic editor's Ctrl+click on a toolbar template while a template
   * is selected). The selection must cover exactly one template-like node;
   * returns the new node, or null when the selection is not one template.
   * The replacement stays selected so another Ctrl+click can replace it again.
   */
  replaceSelectedTemplate(specOrNode, opts = {}) {
    const range = this.getRange();
    if (!range) return null;
    const infos = this._collect(range);
    if (infos.length !== 1) return null;
    const info = infos[0];
    if (!canReplaceTemplate(info.node)) return null;
    const replacement = replaceTemplateNode(info.node, specOrNode, opts);
    if (!replacement) return null;
    this.editor.pushHistory();
    const arr = info.parentArray;
    if (!arr || arr[info.index] !== info.node) return null;
    arr.splice(info.index, 1, replacement);
    // Keep the selection on the new node (same container offsets).
    this.selection = {
      anchor: this._pos(info.parentSteps, info.index),
      focus: this._pos(info.parentSteps, info.index + 1),
    };
    this.editor.cursor = { steps: A.clone(info.parentSteps), offset: info.index + 1 };
    this.editor._commit();
    return replacement;
  }

  // -- range formatting ------------------------------------------------------
  _selectedTopNodes() {
    const range = this.getRange();
    if (!range) return [];
    return this._collect(range).map(info => info.node);
  }

  /** Toggle a maths role (vector, variable, blackboard, …) over every selected character. */
  applyRole(role) {
    const chars = collectChars(this._selectedTopNodes());
    if (!chars.length) return 0;
    this.editor.pushHistory();
    const all = chars.every(n => (n.role || A.classifyRole(n.value)) === role);
    for (const n of chars) {
      if (all) n.role = A.classifyRole(n.value);
      else n.role = role;
    }
    this.editor._commit();
    return chars.length;
  }

  /** Apply an AST change to the selected top-level nodes as one undo step. */
  mapSelected(apply) {
    const nodes = this._selectedTopNodes();
    if (!nodes.length) return 0;
    this.editor.pushHistory();
    const count = apply(nodes, this.editor) || 0;
    this.editor._commit();
    return count;
  }

  /** Toggle a character style (bold, italic, …) over every selected character. */
  toggleStyle(style) {
    const chars = collectChars(this._selectedTopNodes());
    if (!chars.length) return 0;
    this.editor.pushHistory();
    const all = chars.every(n => n.style === style);
    for (const n of chars) {
      if (all) delete n.style;
      else n.style = style;
    }
    this.editor._commit();
    return chars.length;
  }

  /**
   * Wrap the selected range in an accent, box, strike or over/under template.
   * Runs of selected siblings are wrapped in place; a selection spanning several
   * containers (for example numerator and denominator) wraps each run.
   */
  wrapSelection(spec, opts = {}) {
    const range = this.getRange();
    if (!range) return null;
    const infos = this._collect(range);
    if (!infos.length) return null;
    const groups = new Map();
    for (const info of infos) {
      const key = stepsKey(info.parentSteps);
      if (!groups.has(key)) groups.set(key, { parentSteps: info.parentSteps, parentArray: info.parentArray, indices: [] });
      groups.get(key).indices.push(info.index);
    }
    this.editor.pushHistory();
    let cursorTarget = null;
    for (const group of groups.values()) {
      const indices = [...new Set(group.indices)].sort((x, y) => x - y);
      const runs = [];
      let runStart = indices[0], runEnd = indices[0];
      for (let i = 1; i < indices.length; i++) {
        if (indices[i] === runEnd + 1) runEnd = indices[i];
        else { runs.push({ start: runStart, end: runEnd }); runStart = runEnd = indices[i]; }
      }
      runs.push({ start: runStart, end: runEnd });
      const wrappers = new Array(runs.length);
      // Replace from the end of the container so earlier indices stay valid.
      for (let r = runs.length - 1; r >= 0; r--) {
        const run = runs[r];
        const arr = group.parentArray;
        const selected = arr.slice(run.start, run.end + 1);
        if (!selected.length) continue;
        const wrapper = makeWrapperNode(spec, selected);
        arr.splice(run.start, run.end - run.start + 1, wrapper);
        wrappers[r] = wrapper;
      }
      const lastRun = runs[runs.length - 1];
      const lastWrapper = wrappers[runs.length - 1];
      if (lastWrapper) {
        cursorTarget = {
          parentSteps: group.parentSteps,
          start: lastRun.start,
          wrapper: lastWrapper,
        };
      }
    }
    this.selection = null;
    if (cursorTarget) {
      // A wrapped numerator leaves the denominator to fill; everything else
      // continues after the wrapped content.
      const isFraction = cursorTarget.wrapper.template === 'frac' && cursorTarget.wrapper.slots?.length > 1;
      const slot = isFraction ? 1 : 0;
      const inner = cursorTarget.wrapper.slots?.[slot] || [];
      this.editor.cursor = {
        steps: [...A.clone(cursorTarget.parentSteps), { nodeIndex: cursorTarget.start, slot }],
        offset: inner.length,
      };
    }
    this.editor._commit();
    return cursorTarget ? cursorTarget.wrapper : null;
  }

  /**
   * Make a selected run the base of a superscript, subscript or both
   * (select x+1, choose x² and type 2 to get {x+1}²). Only a run of siblings
   * in one container can be a base; anything else returns null.
   */
  wrapSelectionAsBase(kind) {
    const range = this.getRange();
    if (!range) return null;
    const infos = this._collect(range);
    if (!infos.length) return null;
    const key = stepsKey(infos[0].parentSteps);
    if (infos.some(info => stepsKey(info.parentSteps) !== key)) return null;
    const indices = [...new Set(infos.map(info => info.index))].sort((x, y) => x - y);
    if (indices.some((value, i) => i > 0 && value !== indices[i - 1] + 1)) return null;
    const { parentSteps, parentArray } = infos[0];
    const start = indices[0];
    const selected = parentArray.slice(start, indices[indices.length - 1] + 1).map(A.normalizeNode);
    this.editor.pushHistory();
    // Several nodes become one base inside parentheses: x+1 selected and
    // squared is (x+1)², never x+1² (which reads as x + 1²).
    const base = selected.length > 1 ? [A.fence('(', ')', selected)] : selected;
    const node = A.template('scripts', [base, [], []], {
      hasSub: kind === 'sub' || kind === 'both',
      hasSup: kind === 'sup' || kind === 'both',
    });
    parentArray.splice(start, indices.length, node);
    this.selection = null;
    const slot = kind === 'sup' ? 2 : 1;
    this.editor.cursor = { steps: [...A.clone(parentSteps), { nodeIndex: start, slot }], offset: 0 };
    this.editor._commit();
    return node;
  }

  // -- clipboard -----------------------------------------------------------
  copyToEvent(e) {
    const payload = this.getPayload();
    writeDataTransfer(e.clipboardData, payload);
    const copyText = this.editor.opts?.copyText;
    if (copyText && e.clipboardData?.setData) {
      try {
        const text = copyText(payload.ast, payload.latex || '');
        if (text) e.clipboardData.setData('text/plain', text);
      } catch { /* keep the payload's own text */ }
    }
    this.editor.opts?.onCopy?.({ latex: payload.latex, mathml: this.editor.getMathML?.() || '', payload, selection: true });
    return payload;
  }

  // -- overlay -------------------------------------------------------------
  _renderOverlay() {
    const svg = this.editor._svgEl;
    if (!svg) return;
    let layer = svg.querySelector('.eqe-selection-layer');
    const range = this.getRange();
    if (!range || !this.editor.layout) { if (layer) layer.remove(); return; }
    const infos = this._collect(range);
    const hits = new Map();
    for (const h of this.editor.layout.hits || []) hits.set(`${stepsKey(h.path)}@${h.offset}`, h);
    // Merge adjacent selected nodes that share a container into one highlight.
    const groups = [];
    for (const info of infos) {
      const key = stepsKey(info.parentSteps);
      const last = groups[groups.length - 1];
      if (last && last.key === key && last.endIndex === info.index) last.endIndex = info.index + 1;
      else groups.push({ key, parentSteps: info.parentSteps, startIndex: info.index, endIndex: info.index + 1 });
    }
    const S = this.editor.fontSize, pad = 0.35, L = this.editor.layout;
    const rects = [];
    const pushRect = (x0, x1, yTop, yBot) => {
      const x = (x0 + pad) * S, y = (yTop + L.h + pad) * S;
      const w = Math.max((x1 - x0) * S, 2), h = Math.max((yBot - yTop) * S, S * 0.62);
      rects.push(`<rect class="eqe-selection-rect" x="${x.toFixed(2)}" y="${y.toFixed(2)}" width="${w.toFixed(2)}" height="${h.toFixed(2)}" rx="${(0.12 * S).toFixed(2)}"/>`);
    };
    for (const g of groups) {
      // Walk node boundaries so a run can continue across an automatic line break.
      let seg = null;
      const flush = () => { if (seg) { pushRect(seg.x0, seg.x1, seg.top, seg.bot); seg = null; } };
      for (let off = g.startIndex; off < g.endIndex; off++) {
        const a = hits.get(`${g.key}@${off}`);
        const b = hits.get(`${g.key}@${off + 1}`);
        if (!a || !b) { flush(); continue; }
        const line = a.line ?? 0;
        const x0 = a.x;
        const x1 = (b.line ?? 0) === line ? b.x : (b.prevX ?? b.x);
        if (seg && seg.line === line && Math.abs(Math.min(x0, x1) - seg.x1) < 0.01) {
          seg.x1 = Math.max(seg.x1, Math.max(x0, x1));
          seg.top = Math.min(seg.top, a.yTop); seg.bot = Math.max(seg.bot, a.yBottom);
        } else {
          flush();
          seg = { line, x0: Math.min(x0, x1), x1: Math.max(x0, x1), top: a.yTop, bot: a.yBottom };
        }
      }
      flush();
    }
    if (!layer) {
      layer = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      layer.setAttribute('class', 'eqe-selection-layer');
      layer.setAttribute('pointer-events', 'none');
      svg.insertBefore(layer, svg.firstChild);
    }
    layer.innerHTML = rects.join('');
  }

  _afterRender() {
    if (this.selection) {
      const index = this._index();
      const ar = this._rank(this.selection.anchor, index);
      const fr = this._rank(this.selection.focus, index);
      if (ar == null || fr == null || ar === fr) this.selection = null;
    }
    this._renderOverlay();
  }

  // -- mouse ---------------------------------------------------------------
  _posFromEvent(e) {
    const ed = this.editor;
    if (!ed.layout || !ed._svgEl) return null;
    const pt = ed._eventToEm(e);
    if (!pt) return null;
    if (typeof ed._hitAtPoint === 'function') {
      const hit = ed._hitAtPoint(pt);
      return hit ? { steps: A.clone(hit.steps), offset: hit.offset } : null;
    }
    let bestCont = null, bestArea = Infinity;
    for (const c of ed.layout.containers || []) {
      const top = c.y, bottom = c.y + c.h + c.d;
      const x0 = c.x - 0.1, x1 = c.x + c.w + 0.1;
      if (pt.x >= x0 && pt.x <= x1 && pt.y >= top && pt.y <= bottom) {
        const area = Math.max(0.05, c.w) * Math.max(0.05, c.h + c.d);
        const depth = c.path.length;
        const bestDepth = bestCont ? bestCont.path.length : -1;
        if (depth > bestDepth || (depth === bestDepth && area < bestArea)) { bestCont = c; bestArea = area; }
      }
    }
    const candidates = (ed.layout.hits || []).filter(h => (bestCont ? stepsKey(h.path) === stepsKey(bestCont.path) : true));
    let chosen = null, bd = Infinity;
    for (const h of candidates) {
      const verticalPenalty = (pt.y < h.yTop ? h.yTop - pt.y : pt.y > h.yBottom ? pt.y - h.yBottom : 0) * 0.5;
      const d = Math.abs(pt.x - h.x) + verticalPenalty;
      if (d < bd) { bd = d; chosen = h; }
    }
    return chosen ? { steps: A.clone(chosen.path), offset: chosen.offset } : null;
  }

  _bindMouse() {
    if (this._bound) return;
    this._bound = true;
    const mount = this.editor.mount;
    this._onMouseDown = e => {
      if (e.button !== 0 || !this.editor.layout) return;
      // Ctrl+click selects the item under the pointer (an accent or bar as a
      // whole, a limit or script, a fraction part, a matrix cell…).
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault?.();
        this._mouse = null;
        if (this.selectItemAtEvent(e)) {
          this._suppressClick = true;
          this.editor.mount.focus?.({ preventScroll: true });
          if (typeof setTimeout === 'function') setTimeout(() => { this._suppressClick = false; }, 0);
        }
        return;
      }
      // A press on the highlighted selection drags the selection out (to a
      // document or the calculator); any other press and drag selects.
      if (this._pointOnSelection(e)) {
        this._mouse = null;
        this._setDragOut(true);
        return;
      }
      this._setDragOut(false);
      const pos = this._posFromEvent(e);
      if (!pos) return;
      this._mouse = { anchor: pos, moved: false, x: e.clientX, y: e.clientY };
    };
    this._onMouseMove = e => {
      const m = this._mouse;
      if (!m) return;
      if (!m.moved && Math.hypot(e.clientX - m.x, e.clientY - m.y) < 5) return;
      const pos = this._posFromEvent(e);
      if (!pos) return;
      m.moved = true;
      this.setSelection(m.anchor, pos);
      e.preventDefault();
    };
    this._onMouseUp = () => {
      const m = this._mouse;
      this._mouse = null;
      if (!m) return;
      if (m.moved) {
        this._suppressClick = true;
        this.editor.mount.focus?.({ preventScroll: true });
        setTimeout(() => { this._suppressClick = false; }, 0);
      } else {
        this.clear();
      }
    };
    mount.addEventListener('mousedown', this._onMouseDown);
    window.addEventListener('mousemove', this._onMouseMove);
    window.addEventListener('mouseup', this._onMouseUp);

    // A selection dragged out of the editor and let go over the editor itself
    // changes nothing: the drop is refused instead of pasting a second copy.
    const doc = mount.ownerDocument;
    if (!doc || typeof doc.addEventListener !== 'function') return;
    const overOwnEditor = e => {
      const card = mount.closest?.('.editor-card') || mount;
      return !!(e.target && typeof card.contains === 'function' && card.contains(e.target));
    };
    this._onDragStart = e => { this._selfDrag = !!(e.target && mount.contains?.(e.target)); };
    this._onDragEnd = () => { this._selfDrag = false; };
    this._onSelfDragOver = e => {
      if (!this._selfDrag || !overOwnEditor(e)) return;
      e.stopPropagation();
      try { e.dataTransfer.dropEffect = 'none'; } catch { /* read-only in some browsers */ }
    };
    this._onSelfDrop = e => {
      if (!this._selfDrag || !overOwnEditor(e)) return;
      e.preventDefault();
      e.stopPropagation();
    };
    mount.addEventListener('dragstart', this._onDragStart);
    doc.addEventListener('dragend', this._onDragEnd, true);
    for (const type of ['dragenter', 'dragover']) doc.addEventListener(type, this._onSelfDragOver, true);
    doc.addEventListener('drop', this._onSelfDrop, true);
  }

  /** True when the pointer is on the highlighted selection. */
  _pointOnSelection(e) {
    if (!this.hasSelection()) return false;
    const layer = this.editor._svgEl?.querySelector?.('.eqe-selection-layer');
    if (!layer || typeof layer.querySelectorAll !== 'function') return false;
    for (const rect of layer.querySelectorAll('.eqe-selection-rect')) {
      const r = rect.getBoundingClientRect?.();
      if (r && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) return true;
    }
    return false;
  }

  /**
   * The editor can be dragged out only from its selection, so a press and
   * drag anywhere else makes a selection instead of moving the equation.
   */
  _setDragOut(on) {
    const mount = this.editor.mount;
    if (!mount || typeof mount.getAttribute !== 'function') return;
    if (this._dragOut == null) this._dragOut = mount.getAttribute('draggable') === 'true';
    if (!this._dragOut) return;
    mount.setAttribute('draggable', on ? 'true' : 'false');
  }

  // -- keyboard ------------------------------------------------------------
  _verticalPos(dir) {
    const ed = this.editor;
    if (!ed.layout || !this.selection) return null;
    if (typeof ed._verticalTarget === 'function') {
      const saved = ed.cursor;
      const savedGoal = ed._verticalGoalX;
      try {
        ed.cursor = { steps: A.clone(this.selection.focus.steps), offset: this.selection.focus.offset };
        if (ed._verticalGoalX == null) {
          const cur = ed._findHit(ed.cursor.steps, ed.cursor.offset);
          if (cur) ed._verticalGoalX = cur.x;
        }
        const target = ed._verticalTarget(dir);
        return target ? { steps: A.clone(target.path), offset: target.offset } : null;
      } finally {
        ed.cursor = saved;
        ed._verticalGoalX = savedGoal;
      }
    }
    const focus = this.selection.focus;
    const cur = ed._findHit(focus.steps, focus.offset);
    if (!cur) return null;
    const cx = cur.x, cy = (cur.yTop + cur.yBottom) / 2;
    let best = null, score = Infinity;
    for (const h of ed.layout.hits || []) {
      const hy = (h.yTop + h.yBottom) / 2;
      const dy = (hy - cy) * dir;
      if (dy <= 0.12) continue;
      const d = dy + Math.abs(h.x - cx) * 0.55;
      if (d < score) { score = d; best = h; }
    }
    return best ? { steps: A.clone(best.path), offset: best.offset } : null;
  }

  _extendByKey(key, index) {
    if (!this.selection) {
      const cur = { steps: A.clone(this.editor.cursor.steps), offset: this.editor.cursor.offset };
      if (this._rank(cur, index) == null) {
        cur.steps = [];
        cur.offset = Math.min(cur.offset, (this.editor.doc.children || []).length);
      }
      this.selection = { anchor: cur, focus: { ...cur } };
    }
    const focus = this.selection.focus;
    const rank = this._rank(focus, index);
    let next = null;
    if (key === 'ArrowLeft') next = index.rankToPos[Math.max(0, rank - 1)];
    else if (key === 'ArrowRight') next = index.rankToPos[Math.min(index.rankToPos.length - 1, rank + 1)];
    else if (key === 'ArrowUp' || key === 'ArrowDown') next = this._verticalPos(key === 'ArrowUp' ? -1 : 1);
    else if (key === 'Home') next = { steps: A.clone(focus.steps), offset: 0 };
    else if (key === 'End') {
      const cont = A.resolveContainer(this.editor.doc, focus.steps);
      next = { steps: A.clone(focus.steps), offset: cont ? cont.length : 0 };
    }
    if (!next) return;
    this.selection.focus = this._pos(next.steps, next.offset);
    if (samePos(this.selection.anchor, this.selection.focus)) this.selection = null;
    const active = this.selection ? this.selection.focus : next;
    this.editor.cursor = { steps: A.clone(active.steps), offset: active.offset };
    this.editor.updateCaret?.();
    this._renderOverlay();
    this.editor.onCursor?.(this.editor.cursor);
  }

  _onKeyDown(e) {
    const mod = e.ctrlKey || e.metaKey;
    const key = e.key;
    const index = this._index();
    if (mod && !e.shiftKey && !e.altKey && key.toLowerCase() === 'a') {
      e.preventDefault();
      this.selectAll();
      return true;
    }
    if (e.shiftKey && !mod && !e.altKey && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(key)) {
      e.preventDefault();
      this._extendByKey(key, index);
      return true;
    }
    if (!this.hasSelection()) return false;
    if (key === 'Escape') { e.preventDefault(); this.clear(); return true; }
    if (key === 'Backspace' || key === 'Delete') { e.preventDefault(); this.deleteSelection(); return true; }
    if (key === 'Enter' && !mod && !e.altKey) {
      e.preventDefault();
      this.deleteSelection();
      if (typeof this.editor.enterNewLine === 'function') this.editor.enterNewLine();
      return true;
    }
    if (!mod && !e.altKey && key.length === 1) {
      e.preventDefault();
      if (key === '^') { this.deleteSelection(); this.editor.startScript('sup'); return true; }
      if (key === '_') { this.deleteSelection(); this.editor.startScript('sub'); return true; }
      const nodes = typeof this.editor.typedNodes === 'function'
        ? this.editor.typedNodes(key)
        : [A.char(key === ' ' ? '\u00a0' : key, key === ' ' ? 'space' : null)];
      this.replaceSelection(nodes);
      this.editor._recogniseTypedFunction?.();
      return true;
    }
    if (!mod && !e.altKey && (key === 'ArrowLeft' || key === 'ArrowRight')) {
      const range = this.getRange();
      if (!range) return false;
      e.preventDefault();
      const pos = key === 'ArrowLeft' ? range.start : range.end;
      this.selection = null;
      this.editor.cursor = { steps: A.clone(pos.steps), offset: pos.offset };
      this.editor.updateCaret?.();
      this._renderOverlay();
      this.editor.onCursor?.(this.editor.cursor);
      return true;
    }
    if (!mod && ['ArrowUp', 'ArrowDown', 'Home', 'End', 'Tab', 'Enter'].includes(key)) {
      this.clear();
      return false;
    }
    return false;
  }

  // -- monkey patches on the editor instance --------------------------------
  _installWrappers() {
    const ed = this.editor;
    const origInsertNodes = ed.insertNodes.bind(ed);
    this._origInsertNodes = origInsertNodes;

    const origRender = ed.render.bind(ed);
    ed.render = (...args) => {
      const out = origRender(...args);
      this._afterRender();
      return out;
    };

    const origSetDoc = ed.setDoc.bind(ed);
    ed.setDoc = (doc, opts = {}) => {
      this.selection = null;
      return origSetDoc(doc, opts);
    };

    ed.insertNodes = (nodes, opts = {}) => {
      if (this.hasSelection()) return this.replaceSelection(nodes, opts);
      return origInsertNodes(nodes, opts);
    };

    const collapseToRangeStart = () => {
      const range = this.getRange();
      if (!range) return false;
      ed.cursor = { steps: A.clone(range.start.steps), offset: range.start.offset };
      this.selection = null;
      this._renderOverlay();
      return true;
    };

    const origInsertTemplate = ed.insertTemplate.bind(ed);
    ed.insertTemplate = (nodeOrSpec, opts = {}) => {
      if (this.hasSelection()) {
        if (opts && opts.replace) {
          const replaced = this.replaceSelectedTemplate(nodeOrSpec, opts);
          if (replaced) return replaced;
        }
        if (isWrappingSpec(nodeOrSpec)) {
          const wrapped = this.wrapSelection(nodeOrSpec, opts);
          if (wrapped) return wrapped;
        }
        collapseToRangeStart();
      }
      return origInsertTemplate(nodeOrSpec, opts);
    };

    const origStartScript = ed.startScript.bind(ed);
    ed.startScript = kind => {
      if (this.hasSelection()) {
        const wrapped = this.wrapSelectionAsBase(kind);
        if (wrapped) return wrapped;
        collapseToRangeStart();
      }
      return origStartScript(kind);
    };

    const origUndo = ed.undo.bind(ed);
    ed.undo = () => {
      this.selection = null;
      return origUndo();
    };

    const origRedo = ed.redo.bind(ed);
    ed.redo = () => {
      this.selection = null;
      return origRedo();
    };

    const origClick = ed._handleClick.bind(ed);
    ed._handleClick = e => {
      if (this._suppressClick) {
        this._suppressClick = false;
        e.preventDefault?.();
        ed.mount.focus?.({ preventScroll: true });
        return;
      }
      origClick(e);
    };

    const origKeyDown = ed._handleKeyDown.bind(ed);
    ed._handleKeyDown = e => {
      if (this._onKeyDown(e)) return;
      origKeyDown(e);
    };

    const origCopy = ed._handleCopy.bind(ed);
    ed._handleCopy = e => {
      if (this.hasSelection()) {
        e.preventDefault?.();
        this.copyToEvent(e);
        return;
      }
      origCopy(e);
    };

    const origCut = ed._handleCut.bind(ed);
    ed._handleCut = e => {
      if (this.hasSelection()) {
        e.preventDefault?.();
        this.copyToEvent(e);
        this.deleteSelection();
        return;
      }
      origCut(e);
    };

    const origPaste = ed._handlePaste.bind(ed);
    ed._handlePaste = e => {
      if (!e.clipboardData) { origPaste(e); return; }
      const hasSel = this.hasSelection();
      const get = t => { try { return e.clipboardData.getData(t); } catch { return ''; } };
      const rich = get(MIME.AST) || get(MIME.LATEX) || get(MIME.CHEM);
      if (!hasSel) {
        // Copy from the calculator carries our AST/LaTeX MIME types; insert it directly.
        if (rich) {
          const payload = readDataTransfer(e.clipboardData);
          if (payload && payload.kind !== 'files' && payload.kind !== 'empty') {
            const doc = astFromPayload(payload);
            if (doc.children.length) { e.preventDefault(); origInsertNodes(doc.children, {}); return; }
          }
        }
        origPaste(e);
        return;
      }
      e.preventDefault();
      const payload = readDataTransfer(e.clipboardData);
      if (payload && payload.kind !== 'files' && payload.kind !== 'empty') {
        const doc = astFromPayload(payload);
        if (doc.children.length) { this.replaceSelection(doc.children); return; }
      }
      const text = e.clipboardData.getData('text/plain');
      if (text) {
        const embedded = extractEquationData(text);
        if (embedded?.ast) {
          const doc = A.normalizeMath(embedded.ast);
          if (doc.children?.length) { this.replaceSelection(doc.children); return; }
        }
        const p = payloadFromText(text);
        const doc = astFromPayload(p);
        const nodes = doc.children.length ? doc.children : [...text].map(ch => A.char(ch));
        this.replaceSelection(nodes);
      }
    };

    const origSmartPaste = ed.smartPaste.bind(ed);
    ed.smartPaste = data => {
      if (data?.json || (data?.html && /<math[\s>]/i.test(data.html))) return origSmartPaste(data);
      const raw = String(data?.text ?? '').trim();
      if (raw) {
        const embedded = extractEquationData(raw);
        if (embedded?.ast) {
          const doc = A.normalizeMath(embedded.ast);
          if (doc.children?.length) { origInsertNodes(doc.children, {}); return { format: 'equation-data' }; }
        }
        try {
          const p = payloadFromText(raw);
          if (p.ast && p.ast.children.length) {
            origInsertNodes(p.ast.children, {});
            return { format: p.kind };
          }
        } catch { /* fall back to the built-in paste */ }
      }
      return origSmartPaste(data);
    };

    ed.hasSelection = () => this.hasSelection();
    ed.getSelection = () => this.getSelection();
    ed.getSelectionNodes = () => this.getNodes();
    ed.getSelectionLatex = () => this.getLatex();
    ed.getSelectionPayload = () => this.getPayload();
    ed.selectAll = () => this.selectAll();
    ed.selectNode = (steps, index, opts) => this.selectNode(steps, index, opts);
    ed.selectScriptSlot = (steps, index, slot) => this.selectScriptSlot(steps, index, slot);
    ed.selectItemAt = (pos, pt) => this.selectItemAt(pos, pt);
    ed.selectItemAtPoint = pt => this.selectItemAtPoint(pt);
    ed.clearSelection = () => this.clear();
    ed.deleteSelection = () => this.deleteSelection();
    ed.replaceSelection = (nodes, opts) => this.replaceSelection(nodes, opts);
    ed.insertOrReplace = (nodes, opts) => this.insertOrReplace(nodes, opts);
    ed.replaceSelectedTemplate = (specOrNode, opts) => this.replaceSelectedTemplate(specOrNode, opts);
    ed.applyRoleToSelection = role => this.applyRole(role);
    ed.applyToSelection = apply => this.mapSelected(apply);
    ed.toggleStyleOnSelection = style => this.toggleStyle(style);
    ed.wrapSelection = (spec, opts) => this.wrapSelection(spec, opts);
  }

  destroy() {
    const mount = this.editor.mount;
    if (this._onMouseDown) mount.removeEventListener('mousedown', this._onMouseDown);
    if (this._onMouseMove) window.removeEventListener('mousemove', this._onMouseMove);
    if (this._onMouseUp) window.removeEventListener('mouseup', this._onMouseUp);
    const doc = mount.ownerDocument;
    if (this._onDragStart) mount.removeEventListener('dragstart', this._onDragStart);
    if (doc && this._onSelfDrop) {
      doc.removeEventListener('dragend', this._onDragEnd, true);
      for (const type of ['dragenter', 'dragover']) doc.removeEventListener(type, this._onSelfDragOver, true);
      doc.removeEventListener('drop', this._onSelfDrop, true);
    }
    this.selection = null;
  }
}

export function installEditorSelection(editor) {
  if (!editor) throw new Error('installEditorSelection requires an editor instance');
  if (editor._selection) return editor._selection;
  const ctrl = new EditorSelection(editor);
  editor._selection = ctrl;
  return ctrl;
}

export default { installEditorSelection, EditorSelection, buildPositionIndex, stepsKey, stepKey };
