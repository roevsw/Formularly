/**
 * Equation AST — JSON-serializable, versioned and lossless.
 *
 * Root: { version: 1, type: 'math', style: 'display'|'inline', children: Node[], metadata?: {} }
 * Every nested editable container is either:
 *   - node.slots: Node[][]   (templates, accents, fences, boxes, ...)
 *   - node.rows:  { cells: Node[][] }[]  (matrices)
 *   - node.rows:  Node[][]              (piles)
 * Nodes with no editable character content (chem-structure, orbital, lewis) keep data in props.
 */

export const AST_VERSION = 1;

export const ROLES = [
  'variable', 'function', 'number', 'text', 'vector', 'matrix', 'tensor',
  'symbol', 'operator', 'relation', 'open', 'close', 'punctuation', 'space',
  'chem', 'chem-state', 'mono', 'sans', 'blackboard', 'fraktur', 'script',
  'user1', 'user2',
];

const ROLE_BY_NAME = new Set(ROLES);
export const LINES_ALIGNS = new Set(['left', 'center', 'right', 'at=', 'at.']);
export const LINES_VALIGNS = new Set(['top', 'center', 'bottom']);


export const LINES_ALIGN_VALUES = Object.freeze(['left', 'center', 'right', 'at=', 'at.']);
export const LINES_VALIGN_VALUES = Object.freeze(['top', 'center', 'bottom']);
const LINES_ALIGN_ALIASES = { l: 'left', c: 'center', r: 'right', eq: 'at=', '=': 'at=', 'at=': 'at=', dot: 'at.', '.': 'at.', 'at.': 'at.', left: 'left', center: 'center', right: 'right' };
const LINES_VALIGN_ALIASES = { top: 'top', center: 'center', bottom: 'bottom', t: 'top', c: 'center', b: 'bottom', middle: 'center', baseline: 'top' };
export function normalizeLinesAlign(value, fallback = 'left') { return LINES_ALIGN_ALIASES[value] || fallback; }
export function normalizeLinesVAlign(value, fallback = 'center') { return LINES_VALIGN_ALIASES[value] || fallback; }

let _idCounter = 0;
export function uid(prefix = 'eq') {
  _idCounter += 1;
  return `${prefix}_${Date.now().toString(36)}_${_idCounter.toString(36)}`;
}

export function createMath(children = [], opts = {}) {
  return normalizeMath({
    version: AST_VERSION,
    type: 'math',
    style: opts.style || 'display',
    children: clone(children),
    ...(opts.metadata ? { metadata: clone(opts.metadata) } : {}),
  });
}

export function normalizeMath(doc) {
  if (!doc || typeof doc !== 'object') return createMath([]);
  if (doc.type !== 'math') {
    // Accept a bare array or a row node as an equation.
    if (Array.isArray(doc)) return createMath(doc);
    if (doc.type === 'row' && Array.isArray(doc.children)) return createMath(doc.children);
    return createMath([doc]);
  }
  const out = {
    version: AST_VERSION,
    type: 'math',
    style: doc.style === 'inline' ? 'inline' : 'display',
    children: Array.isArray(doc.children) ? doc.children.filter(Boolean).map(normalizeNode) : [],
  };
  if (doc.metadata && typeof doc.metadata === 'object') out.metadata = clone(doc.metadata);
  return out;
}

export function clone(value) {
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) return value.map(clone);
  const out = {};
  for (const k of Object.keys(value)) out[k] = clone(value[k]);
  return out;
}

export function normalizeNodeBase(node) {
  if (typeof node === 'string') return char(node);
  if (!node || typeof node !== 'object') return char('?');
  if (Array.isArray(node)) return { type: 'row', children: node.map(normalizeNode) };
  if (node.type === 'row') return { type: 'row', children: (node.children || []).map(normalizeNode) };
  if (node.type === 'char') {
    const ch = String(node.value ?? node.char ?? '');
    const role = ROLE_BY_NAME.has(node.role) ? node.role : classifyRole(ch);
    const out = { type: 'char', value: ch, role };
    if (node.style) out.style = node.style;
    if (node.color) out.color = node.color;
    if (node.props && Object.keys(node.props).length) out.props = clone(node.props);
    return out;
  }
  if (node.type === 'text') {
    return { type: 'text', text: String(node.text ?? ''), role: ROLE_BY_NAME.has(node.role) ? node.role : 'text', ...(node.color ? { color: node.color } : {}) };
  }
  if (node.type === 'space') {
    return { type: 'space', ...(node.width ? { width: node.width } : {}), ...(node.em != null ? { em: node.em } : {}), ...(node.props ? { props: clone(node.props) } : {}) };
  }
  if (node.type === 'template') {
    const slots = Array.isArray(node.slots) ? node.slots.map(s => (Array.isArray(s) ? s.map(normalizeNode) : [])) : [];
    const out = { type: 'template', template: node.template || 'frac', slots, props: clone(node.props || {}) };
    if (node.color) out.color = node.color;
    return out;
  }
  if (node.type === 'lines') {
    const lines = (Array.isArray(node.lines) ? node.lines : []).map(l => (Array.isArray(l) ? l.map(normalizeNode) : []));
    if (!lines.length) lines.push([]);
    const props = clone(node.props && typeof node.props === 'object' ? node.props : {});
    const propsAlign = props.align;
    const propsVAlign = props.valign;
    delete props.align;
    delete props.valign;
    const out = {
      type: 'lines',
      lines,
      align: normalizeLinesAlign(node.align ?? propsAlign ?? (LINES_ALIGNS.has(node.align) ? node.align : null)),
      valign: normalizeLinesVAlign(node.valign ?? propsVAlign ?? (LINES_VALIGNS.has(node.valign) ? node.valign : null)),
      props,
    };
    if (node.color) out.color = node.color;
    return out;
  }
  if (node.type === 'matrix' || node.type === 'pile') {
    let rows;
    if (node.type === 'matrix') {
      rows = (node.rows || []).map(r => ({ cells: (Array.isArray(r) ? r : r.cells || []).map(c => (Array.isArray(c) ? c.map(normalizeNode) : [])) }));
    } else {
      rows = (node.rows || []).map(r => (Array.isArray(r) ? r.map(normalizeNode) : []));
    }
    const out = { type: node.type, rows, props: clone(node.props || {}) };
    if (node.align) out.align = node.align;
    if (node.colAligns) out.colAligns = clone(node.colAligns);
    if (node.color) out.color = node.color;
    return out;
  }
  if (node.type === 'accent' || node.type === 'overunder' || node.type === 'fence' || node.type === 'arrow' || node.type === 'box' || node.type === 'strike') {
    const slots = Array.isArray(node.slots) ? node.slots.map(s => (Array.isArray(s) ? s.map(normalizeNode) : [])) : [];
    const out = { type: node.type, slots, props: clone(node.props || {}) };
    if (node.kind) out.kind = node.kind;
    if (node.color) out.color = node.color;
    return out;
  }
  if (['chem-structure', 'orbital', 'lewis'].includes(node.type)) {
    return { type: node.type, ...(node.props ? { props: clone(node.props) } : {}), ...(node.color ? { color: node.color } : {}) };
  }
  // Unknown node: preserve as opaque text so files never crash the editor.
  return { type: 'char', value: '?', role: 'symbol', props: { unknownNode: clone(node) } };
}

const SIZE_LEVELS = new Set(['full', 'sub', 'subsub', 'symbol', 'subsymbol', 'user1', 'user2']);

function normalizeSizeValue(size) {
  if (size == null) return null;
  if (typeof size === 'object') {
    const pct = Number(size.pct);
    return Number.isFinite(pct) && pct > 0 ? { pct: Math.min(400, Math.max(20, Math.round(pct))) } : null;
  }
  return SIZE_LEVELS.has(size) ? size : null;
}

function normalizeNudgeValue(nudge) {
  if (!nudge || typeof nudge !== 'object') return null;
  const dx = Number(nudge.dx) || 0;
  const dy = Number(nudge.dy) || 0;
  if (!dx && !dy) return null;
  // Root-em offsets, kept to nine decimals so a one-pixel step at high zoom
  // (for example 1/256 em at 800 %) is not rounded away.
  return { dx: Math.round(dx * 1e9) / 1e9, dy: Math.round(dy * 1e9) / 1e9 };
}

/** Normalise a node and keep its size level or explicit size, and any nudge offset. */
export function normalizeNode(node) {
  const out = normalizeNodeBase(node);
  if (node && typeof node === 'object' && !Array.isArray(node)) {
    if (out.type === 'char' || out.type === 'text') {
      const size = normalizeSizeValue(node.size);
      if (size != null) out.size = size;
    }
    const nudge = normalizeNudgeValue(node.nudge);
    if (nudge) out.nudge = nudge;
  }
  return out;
}

// ---------------------------------------------------------------------------
// Constructors
// ---------------------------------------------------------------------------
export function char(value, role = null, opts = {}) {
  const v = String(value ?? '');
  const out = { type: 'char', value: v, role: ROLE_BY_NAME.has(role) ? role : classifyRole(v) };
  if (opts.style) out.style = opts.style;
  if (opts.color) out.color = opts.color;
  if (opts.props && Object.keys(opts.props).length) out.props = clone(opts.props);
  return out;
}

export function text(value, role = 'text', opts = {}) {
  return { type: 'text', text: String(value ?? ''), role: ROLE_BY_NAME.has(role) ? role : 'text', ...(opts.color ? { color: opts.color } : {}) };
}

export function textToNodes(str, role = 'variable') {
  return [...String(str ?? '')].map(ch => {
    if (ch === ' ') return char('\u00a0', role === 'text' ? 'text' : 'space');
    return char(ch, role);
  });
}

export function space(width = 'thin', em = null) {
  const out = { type: 'space', width };
  if (em != null) out.em = Number(em);
  return out;
}

export function template(name, slots = [], props = {}, opts = {}) {
  const out = { type: 'template', template: name, slots: slots.map(s => (Array.isArray(s) ? s.map(normalizeNode) : [])), props: clone(props || {}) };
  if (opts.color) out.color = opts.color;
  return out;
}

export function frac(num = [], den = [], variant = 'bar', props = {}) {
  return template('frac', [num, den], { variant, ...props });
}

export function sqrt(radicand = [], index = null) {
  return template('root', index ? [radicand, index] : [radicand], { index: !!index });
}

export function scripts(base = [], sub = null, sup = null, props = {}) {
  const slots = [base];
  if (props.pre) {
    // canonical order for pre/tensor: [base, preSub, preSup, postSub, postSup]
    if (props.tensor) {
      slots.length = 0;
      slots.push(base, sub || [], sup || [], props.postSub || [], props.postSup || []);
    } else {
      slots.push(sub || [], sup || []);
    }
    return template('scripts', slots, { pre: true, hasSub: !!sub, hasSup: !!sup, ...stripSlotProps(props) });
  }
  slots.push(sub || [], sup || []);
  return template('scripts', slots, { hasSub: !!sub, hasSup: !!sup, ...stripSlotProps(props) });
}

export function nary(op = '∑', { body = [], sub = [], sup = [], preSub = [], preSup = [] } = {}, props = {}) {
  return template('nary', [body, sub, sup, preSub, preSup], { op, limits: 'auto', ...props });
}

export function fence(left = '(', right = ')', body = [], props = {}) {
  return template('fence', [body], { left, right, ...props });
}

export function accent(kind = 'hat', base = [], props = {}) {
  return template('accent', [base], { kind, ...props });
}

export function overunder(kind = 'overline', base = [], annotation = null, props = {}) {
  const slots = [base];
  if (annotation) slots.push(annotation);
  return template('overunder', slots, { kind, ...props });
}

export function matrix(rows = [['', '']], props = {}) {
  const m = Array.isArray(rows) ? rows : [];
  return {
    type: 'matrix',
    rows: m.map(row => ({ cells: row.map(c => (Array.isArray(c) ? c.map(normalizeNode) : [])) })),
    props: { align: 'c', fence: 'paren', ...props },
  };
}

export function pile(rows = [[''], ['']], props = {}) {
  return {
    type: 'pile',
    rows: (rows || []).map(r => (Array.isArray(r) ? r.map(normalizeNode) : [])),
    props: { align: 'c', ...props },
  };
}

export function lines(content = [[], []], opts = {}) {
  const rows = (Array.isArray(content) ? content : []).map(r => (Array.isArray(r) ? r.map(normalizeNode) : []));
  if (!rows.length) rows.push([]);
  const { align = 'left', valign = 'center', ...props } = opts || {};
  const out = {
    type: 'lines',
    lines: rows,
    align: LINES_ALIGNS.has(align) ? align : 'left',
    valign: LINES_VALIGNS.has(valign) ? valign : 'center',
    props: clone(props),
  };
  return out;
}

export function arrow(kind = 'rightarrow', above = [], below = [], props = {}) {
  return template('arrow', [above, below], { kind, ...props });
}

export function box(shape = 'rect', body = [], props = {}) {
  return { type: 'box', slots: [body], props: { shape, ...props } };
}

export function strike(kind = 'single', body = []) {
  return { type: 'strike', slots: [body], props: { kind } };
}

export function chemStructure(smiles = 'CCO', props = {}) {
  return { type: 'chem-structure', props: { smiles, ...props } };
}

export function orbital(config = '1s2 2s2 2p3', props = {}) {
  return { type: 'orbital', props: { config, ...props } };
}

export function lewis(element = 'O', props = {}) {
  return { type: 'lewis', props: { element, ...props } };
}

function stripSlotProps(props) {
  const out = { ...props };
  delete out.postSub;
  delete out.postSup;
  delete out.tensor;
  delete out.pre;
  return out;
}

// ---------------------------------------------------------------------------
// Character classification (math roles)
// ---------------------------------------------------------------------------
const BINARY = new Set([...'+−-±∓×÷·⋅∗*∘∙⊕⊖⊗⊘⊙∪∩∨∧∖⊎⊂⊃⊆⊇']);
const RELATION = new Set([...'=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺⇌⇄⇋⇆↼⇀↽⇁↕']);
const OPEN = new Set([...'([{⟨⌊⌈⟦‖|']);
const CLOSE = new Set([...')]}⟩⌋⌉⟧']);
const PUNCT = new Set([...',;:']);
const BIGOPS = new Set([...'∑∏∐∫∬∭∮∯∰∱∲∳⨌⋃⋂⋁⋀⨁⨂⨀⨄⨆']);
const GREEK_LOWER = /[\u03b1-\u03c9\u03d1\u03d5\u03d6\u03f0\u03f1\u03f5]/u;
const GREEK_UPPER = /[\u0391-\u03a9]/u;
const LETTER = /\p{L}/u;

export function classifyRole(value) {
  const ch = String(value ?? '');
  if (!ch) return 'symbol';
  if (ch === ' ') return 'space';
  if (/[0-9]/.test(ch)) return 'number';
  if (BIGOPS.has(ch)) return 'operator';
  if (BINARY.has(ch)) return 'operator';
  if (RELATION.has(ch)) return 'relation';
  if (OPEN.has(ch)) return 'open';
  if (CLOSE.has(ch)) return 'close';
  if (PUNCT.has(ch)) return 'punctuation';
  if (GREEK_LOWER.test(ch)) return 'variable';
  if (GREEK_UPPER.test(ch)) return 'variable';
  if (LETTER.test(ch)) return 'variable';
  return 'symbol';
}

export function atomClass(node) {
  if (!node) return 'ord';
  if (node.type === 'space') return 'space';
  if (node.type === 'text') return node.role === 'function' ? 'op' : 'ord';
  if (node.type === 'char') {
    if (node.role === 'function') return 'op';
    if (node.role === 'operator') return 'bin';
    if (node.role === 'relation') return 'rel';
    if (node.role === 'open') return 'open';
    if (node.role === 'close') return 'close';
    if (node.role === 'punctuation') return 'punct';
    if (node.role === 'space') return 'space';
    return 'ord';
  }
  if (node.type === 'template') {
    const t = node.template;
    if (t === 'nary') return 'op';
    if (t === 'fence') return 'inner';
    if (t === 'arrow') return 'rel';
    if (t === 'scripts') return atomClass(node.slots?.[0]?.[0]);
    if (t === 'style') return atomClass(node.slots?.[0]?.[0]);
    return 'ord';
  }
  if (node.type === 'accent' || node.type === 'overunder' || node.type === 'strike' || node.type === 'box') {
    return node.type === 'accent' ? atomClass(node.slots?.[0]?.[0]) : 'ord';
  }
  if (node.type === 'lines') return 'ord';
  return 'ord';
}

// ---------------------------------------------------------------------------
// Trees, paths and editing helpers
// ---------------------------------------------------------------------------

/** Depth-first traversal. Callback may return false to skip children. */
export function walk(nodeOrDoc, fn, parent = null, path = []) {
  if (!nodeOrDoc) return;
  if (Array.isArray(nodeOrDoc)) {
    nodeOrDoc.forEach((n, i) => walk(n, fn, parent, [...path, i]));
    return;
  }
  const res = fn(nodeOrDoc, parent, path);
  if (res === false) return;
  const kids = childArrays(nodeOrDoc);
  for (const { key, value } of kids) {
    if (Array.isArray(value)) {
      // value is Node[] or Node[][] ...
      walkGeneric(value, fn, nodeOrDoc, [...path, key]);
    }
  }
}

function walkGeneric(value, fn, parent, path) {
  if (!Array.isArray(value)) return;
  for (let i = 0; i < value.length; i++) {
    const item = value[i];
    if (Array.isArray(item)) walkGeneric(item, fn, parent, [...path, i]);
    else if (item && typeof item === 'object') {
      const res = fn(item, parent, [...path, i]);
      if (res === false) continue;
      for (const { key, value: v } of childArrays(item)) {
        if (Array.isArray(v)) walkGeneric(v, fn, item, [...path, i, key]);
      }
    }
  }
}

/** Return named arrays that contain child nodes / rows. */
export function childArrays(node) {
  if (!node || typeof node !== 'object') return [];
  const out = [];
  if (Array.isArray(node.slots)) out.push({ key: 'slots', value: node.slots });
  if (Array.isArray(node.children)) out.push({ key: 'children', value: node.children });
  if (Array.isArray(node.rows)) out.push({ key: 'rows', value: node.rows });
  if (Array.isArray(node.lines)) out.push({ key: 'lines', value: node.lines });
  return out;
}

export function nodeChildren(node) {
  const out = [];
  if (!node) return out;
  if (node.type === 'math' || node.type === 'row') return node.children || [];
  if (node.type === 'matrix') {
    for (const r of node.rows || []) for (const c of r.cells || []) out.push(...c);
    return out;
  }
  if (node.type === 'pile') {
    for (const r of node.rows || []) out.push(...r);
    return out;
  }
  if (node.type === 'lines') {
    for (const r of node.lines || []) out.push(...r);
    return out;
  }
  if (Array.isArray(node.slots)) for (const s of node.slots) out.push(...(s || []));
  return out;
}

/**
 * True for a slot the editor does not offer: an empty script box that the
 * chosen script form does not have, an unoffered arrow label, or an empty
 * large-operator limit box the template does not draw.
 */
function editableSlotHidden(node, s) {
  const pr = node.props || {};
  const empty = !(node.slots?.[s] || []).length;
  return (node.template === 'scripts' && !pr.tensor && empty
    && ((s === 1 && pr.hasSub === false) || (s === 2 && pr.hasSup === false) || (s === 0 && pr.noBase)))
    // A labelled arrow's label box that the choice does not offer.
    || (node.template === 'arrow' && empty
      && ((s === 0 && pr.hasAbove === false) || (s === 1 && pr.hasBelow === false)))
    || (node.template === 'nary' && empty
      && ((s === 1 && !pr.hasSub) || (s === 2 && !pr.hasSup) || s >= 3));
}

/**
 * Editable containers in document order.
 * A cursor path is a list of tokens relative to the current container:
 *   { nodeIndex, slot }        → template/unary node slot
 *   { nodeIndex, row, col }    → matrix cell
 *   { nodeIndex, row }         → pile row
 * The final `offset` is a boundary index inside the resolved container array.
 */
export function editableContainers(doc) {
  const out = [];
  const root = doc?.children || [];
  out.push({ path: [], container: root, kind: 'root' });
  const visitNode = (node, nodeIndex, parentPath) => {
    if (!node) return;
    if (node.type === 'matrix') {
      (node.rows || []).forEach((row, r) => {
        (row.cells || []).forEach((cell, c) => {
          const p = [...parentPath, { nodeIndex, row: r, col: c }];
          out.push({ path: p, container: cell, kind: 'cell', row: r, col: c });
          cell.forEach((child, idx) => visitNode(child, idx, p));
        });
      });
      return;
    }
    if (node.type === 'pile') {
      (node.rows || []).forEach((row, r) => {
        const p = [...parentPath, { nodeIndex, row: r }];
        out.push({ path: p, container: row, kind: 'row', row: r });
        row.forEach((child, idx) => visitNode(child, idx, p));
      });
      return;
    }
    if (node.type === 'lines') {
      (node.lines || []).forEach((line, r) => {
        const p = [...parentPath, { nodeIndex, row: r }];
        out.push({ path: p, container: line, kind: 'row', row: r, line: r });
        line.forEach((child, idx) => visitNode(child, idx, p));
      });
      return;
    }
    if (Array.isArray(node.slots)) {
      node.slots.forEach((slot, s) => {
        if (editableSlotHidden(node, s)) return;
        const p = [...parentPath, { nodeIndex, slot: s }];
        out.push({ path: p, container: slot, kind: 'slot', slot: s });
        slot.forEach((child, idx) => visitNode(child, idx, p));
      });
    }
  };
  root.forEach((child, idx) => visitNode(child, idx, []));
  return out;
}

/**
 * The slot indices of a node in the classic editor's Tab order: the slot order, so a
 * large operator visits its body, then its lower and upper limit, a root its
 * radicand and then its index, and every other template runs left to right /
 * top to bottom.
 */
export function tabSlotIndices(node) {
  const count = Array.isArray(node?.slots) ? node.slots.length : 0;
  const offered = [];
  for (let s = 0; s < count; s++) if (!editableSlotHidden(node, s)) offered.push(s);
  // The classic editor's order (measured in the classic editor itself): the main box first, where a
  // new template puts the cursor (integral/sum body, radicand), then the
  // limits or the index, then out of the template. That is the slot order.
  return offered;
}

/** Direct editable container steps of a node in Tab order (without nodeIndex). */
function tabNodeEntries(node) {
  if (!node) return [];
  if (node.type === 'matrix') {
    const out = [];
    (node.rows || []).forEach((row, r) => (row.cells || []).forEach((_, c) => out.push({ row: r, col: c })));
    return out;
  }
  if (node.type === 'pile') return (node.rows || []).map((_, r) => ({ row: r }));
  if (node.type === 'lines') return (node.lines || []).map((_, r) => ({ row: r }));
  if (Array.isArray(node.slots)) return tabSlotIndices(node).map(s => ({ slot: s }));
  return [];
}

function entryMatchesStep(entry, step) {
  return (entry.slot ?? null) === (step.slot ?? null)
    && (entry.row ?? null) === (step.row ?? null)
    && (entry.col ?? null) === (step.col ?? null);
}

function firstContainerOfNode(doc, node, parentSteps, nodeIndex) {
  const entries = tabNodeEntries(node);
  if (!entries.length) return null;
  const steps = [...parentSteps, { nodeIndex, ...entries[0] }];
  return { steps, offset: 0 };
}

function lastContainerOfNode(doc, node, parentSteps, nodeIndex) {
  const entries = tabNodeEntries(node);
  if (!entries.length) return null;
  const steps = [...parentSteps, { nodeIndex, ...entries[entries.length - 1] }];
  const container = resolveContainer(doc, steps) || [];
  return { steps, offset: container.length };
}

function siblingEntry(node, currentStep, dir) {
  const entries = tabNodeEntries(node);
  const idx = entries.findIndex(e => entryMatchesStep(e, currentStep));
  if (idx === -1) return null;
  return entries[idx + dir] || null;
}

function tabExitForward(doc, steps) {
  if (!steps.length) return null;
  const last = steps[steps.length - 1];
  const parentSteps = steps.slice(0, -1);
  const parentContainer = resolveContainer(doc, parentSteps);
  if (!Array.isArray(parentContainer) || !Number.isInteger(last.nodeIndex)) return null;
  const owner = parentContainer[last.nodeIndex];
  const next = owner ? siblingEntry(owner, last, 1) : null;
  if (next) return { steps: [...parentSteps, { nodeIndex: last.nodeIndex, ...next }], offset: 0 };
  for (let j = last.nodeIndex + 1; j < parentContainer.length; j++) {
    const target = firstContainerOfNode(doc, parentContainer[j], parentSteps, j);
    if (target) return target;
  }
  return tabExitForward(doc, parentSteps);
}

function tabExitBackward(doc, steps) {
  if (!steps.length) return null;
  const last = steps[steps.length - 1];
  const parentSteps = steps.slice(0, -1);
  const parentContainer = resolveContainer(doc, parentSteps);
  if (!Array.isArray(parentContainer) || !Number.isInteger(last.nodeIndex)) return null;
  const owner = parentContainer[last.nodeIndex];
  const prev = owner ? siblingEntry(owner, last, -1) : null;
  if (prev) {
    const nextSteps = [...parentSteps, { nodeIndex: last.nodeIndex, ...prev }];
    const container = resolveContainer(doc, nextSteps) || [];
    return { steps: nextSteps, offset: container.length };
  }
  for (let j = last.nodeIndex - 1; j >= 0; j--) {
    const target = lastContainerOfNode(doc, parentContainer[j], parentSteps, j);
    if (target) return target;
  }
  return tabExitBackward(doc, parentSteps);
}

/**
 * The next (dir = 1) or previous (dir = -1) slot stop for Tab/Shift+Tab.
 * Slots of a template are visited once each in the classic editor's order; nested
 * templates are visited at their position inside their slot, so Tab at the
 * end of a body leaves the template instead of going back into a power.
 * Returns null when Tab leaves the equation.
 */
export function tabMove(doc, steps, offset, dir) {
  const curSteps = Array.isArray(steps) ? steps : [];
  const curOffset = Number.isFinite(offset) ? offset : 0;
  const container = resolveContainer(doc, curSteps);
  if (dir > 0) {
    if (Array.isArray(container)) {
      const from = Math.max(0, Math.min(curOffset, container.length));
      for (let i = from; i < container.length; i++) {
        const target = firstContainerOfNode(doc, container[i], curSteps, i);
        if (target) return target;
      }
    }
    return tabExitForward(doc, curSteps);
  }
  if (Array.isArray(container)) {
    const from = Math.max(0, Math.min(curOffset, container.length)) - 1;
    for (let i = from; i >= 0; i--) {
      const target = lastContainerOfNode(doc, container[i], curSteps, i);
      if (target) return target;
    }
  }
  return tabExitBackward(doc, curSteps);
}

/** Resolve a container array from a cursor path. */
export function resolveContainer(doc, steps) {
  let container = doc?.children;
  if (!Array.isArray(container)) return null;
  for (const s of steps || []) {
    if (s == null || s.nodeIndex == null) return null;
    const node = container[s.nodeIndex];
    if (!node) return null;
    if (s.slot != null) {
      container = node.slots?.[s.slot];
    } else if (s.row != null && s.col != null) {
      container = node.rows?.[s.row]?.cells?.[s.col];
    } else if (s.row != null || s.line != null) {
      const rowIndex = s.row != null ? s.row : s.line;
      container = node.type === 'lines' ? node.lines?.[rowIndex] : node.rows?.[rowIndex];
    } else {
      return null;
    }
    if (!Array.isArray(container)) return null;
  }
  return container;
}

/** Resolve the node that owns a container path (null for the root). */
export function containerOwner(doc, steps) {
  if (!steps || !steps.length) return doc;
  const last = steps[steps.length - 1];
  const parentContainer = resolveContainer(doc, steps.slice(0, -1));
  return parentContainer?.[last.nodeIndex] || null;
}

export function cursor(doc, steps = [], offset = 0) {
  const container = resolveContainer(doc, steps) || doc.children;
  return { steps: clone(steps), offset: Math.max(0, Math.min(offset, container.length)) };
}

/** Insert nodes at cursor; returns new cursor. */
export function insertAt(doc, cur, nodes) {
  const container = resolveContainer(doc, cur.steps);
  if (!container) return cur;
  const list = Array.isArray(nodes) ? nodes.map(normalizeNode) : [normalizeNode(nodes)];
  const at = Math.max(0, Math.min(cur.offset, container.length));
  container.splice(at, 0, ...list);
  return { steps: clone(cur.steps), offset: at + list.length };
}

export function deleteBefore(doc, cur) {
  const container = resolveContainer(doc, cur.steps);
  if (!container) return cur;
  if (cur.offset > 0) {
    container.splice(cur.offset - 1, 1);
    return { steps: clone(cur.steps), offset: cur.offset - 1 };
  }
  return cur;
}

export function deleteAfter(doc, cur) {
  const container = resolveContainer(doc, cur.steps);
  if (!container) return cur;
  if (cur.offset < container.length) {
    container.splice(cur.offset, 1);
    return cur;
  }
  return cur;
}

export function getNodeAt(doc, steps, offset) {
  const container = resolveContainer(doc, steps);
  return container?.[offset] || null;
}

/** Flatten to plain text (Unicode) for copy/counting. */
export function toPlainText(nodeOrDoc) {
  if (!nodeOrDoc) return '';
  if (typeof nodeOrDoc === 'string') return nodeOrDoc;
  if (Array.isArray(nodeOrDoc)) return nodeOrDoc.map(toPlainText).join('');
  switch (nodeOrDoc.type) {
    case 'math':
    case 'row': return (nodeOrDoc.children || []).map(toPlainText).join('');
    case 'char': return nodeOrDoc.value || '';
    case 'text': return nodeOrDoc.text || '';
    case 'space': return ' ';
    case 'matrix': return (nodeOrDoc.rows || []).map(r => r.cells.map(toPlainText).join(', ')).join('; ');
    case 'pile': return (nodeOrDoc.rows || []).map(toPlainText).join('\n');
    case 'lines': return (nodeOrDoc.lines || []).map(line => (line || []).map(toPlainText).join('')).join('\n');
    case 'template': {
      const t = nodeOrDoc.template;
      if (t === 'frac') return `(${toPlainText(nodeOrDoc.slots[0])})/(${toPlainText(nodeOrDoc.slots[1])})`;
      if (t === 'root') return `√(${toPlainText(nodeOrDoc.slots[0])})`;
      if (t === 'scripts') {
        const b = toPlainText(nodeOrDoc.slots[0]);
        const sub = toPlainText(nodeOrDoc.slots[1]);
        const sup = toPlainText(nodeOrDoc.slots[2]);
        return `${b}${sub ? '_' + sub : ''}${sup ? '^' + sup : ''}`;
      }
      if (t === 'nary') return `${nodeOrDoc.props?.op || '∑'}(${toPlainText(nodeOrDoc.slots[0])})`;
      if (t === 'fence') return `${nodeOrDoc.props?.left || ''}${toPlainText(nodeOrDoc.slots[0])}${nodeOrDoc.props?.right || ''}`;
      return (nodeOrDoc.slots || []).map(toPlainText).join('');
    }
    case 'accent':
    case 'overunder':
    case 'fence':
    case 'arrow':
    case 'box':
    case 'strike':
      return (nodeOrDoc.slots || []).map(toPlainText).join('');
    case 'chem-structure': return nodeOrDoc.props?.smiles || '';
    case 'orbital': return nodeOrDoc.props?.config || '';
    case 'lewis': return nodeOrDoc.props?.element || '';
    default: return '';
  }
}

export function isEmptyNode(node) {
  if (!node) return true;
  if (node.type === 'char') return !node.value;
  if (node.type === 'text') return !node.text;
  if (node.type === 'space') return false;
  if (node.type === 'template' || node.type === 'fence' || node.type === 'accent' || node.type === 'overunder' || node.type === 'arrow' || node.type === 'box' || node.type === 'strike') {
    return (node.slots || []).every(s => !s || s.length === 0 || s.every(isEmptyNode));
  }
  if (node.type === 'lines') return (node.lines || []).every(line => !line || line.every(isEmptyNode));
  return false;
}

export function countNodes(nodeOrDoc) {
  let n = 0;
  walk(nodeOrDoc, () => { n += 1; });
  return n;
}

export function astStats(doc) {
  const counts = {};
  walk(doc, node => { counts[node.type] = (counts[node.type] || 0) + 1; });
  return { nodes: Object.values(counts).reduce((a, b) => a + b, 0), counts };
}

/** Canonical JSON for caching/hashing. */
export function canonicalJson(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ':' + canonicalJson(value[k])).join(',') + '}';
}

export function validateAst(doc) {
  const errors = [];
  if (!doc || doc.type !== 'math') errors.push('root must be type "math"');
  if (!Array.isArray(doc?.children)) errors.push('root.children must be an array');
  walk(doc || {}, (n, parent, path) => {
    if (!n.type) {
      // Matrix rows are containers ({ cells }) rather than nodes.
      if (!Array.isArray(n.cells)) errors.push(`node at ${path.join('.')} missing type`);
      return;
    }
    if (n.type === 'char' && typeof n.value !== 'string') errors.push(`char at ${path.join('.')} has non-string value`);
    if (n.type === 'template' && !Array.isArray(n.slots)) errors.push(`template at ${path.join('.')} missing slots`);
    if (n.type === 'lines') {
      if (!Array.isArray(n.lines) || !n.lines.length) errors.push(`lines at ${path.join('.')} missing lines`);
      else if (n.lines.some(l => !Array.isArray(l))) errors.push(`lines at ${path.join('.')} has non-array line`);
      if (n.align != null && !LINES_ALIGNS.has(n.align)) errors.push(`lines at ${path.join('.')} has unknown align`);
      if (n.valign != null && !LINES_VALIGNS.has(n.valign)) errors.push(`lines at ${path.join('.')} has unknown valign`);
    }
  });
  return { ok: errors.length === 0, errors };
}

// ---------------------------------------------------------------------------
// Template catalogue factories (maps data/templates.json ids to AST)
// ---------------------------------------------------------------------------
export function createTemplateFromSpec(spec, defaults = {}, preview = false) {
  const t = spec.template;
  const p = { ...(spec.props || {}) };
  const slotCount = spec.slots || 0;
  const emptySlots = Array.from({ length: slotCount }, () => []);
  const previewDefaults = { dividend: '12', divisor: '4', condition: 'cond', 'a+b': 'a+b', def: 'def' };
  const def = s => {
    if (defaults[s] != null) return textToNodes(String(defaults[s]), 'variable');
    if (!preview) return [];
    if (spec.example != null && !Array.isArray(spec.example)) return textToNodes(String(spec.example), 'variable');
    return textToNodes(previewDefaults[s] ?? s, 'variable');
  };
  switch (t) {
    case 'frac': {
      if (p.variant === 'continued') {
        return frac(def('a_0'), [frac([char('1', 'number')], [])], 'bar');
      }
      return frac(def('a'), def('b'), p.variant || 'bar', p.continued ? { continued: true } : {});
    }
    case 'mixed':
      return template('mixed', [def('a'), def('b'), def('c')], {});
    case 'binom':
      return template('binom', [def('n'), def('k')], {});
    case 'root':
      if (p.index) return template('root', [def('x'), p.indexValue ? textToNodes(p.indexValue, 'number') : def('n')], { index: true });
      return template('root', [def('x')], { index: false });
    case 'longdiv':
      return template('longdiv', [def('dividend'), def('divisor')], {});
    case 'scripts': {
      const base = def('x');
      if (p.tensor || p.post) {
        return template('scripts', [base, def('i'), def('j'), def('k'), def('l')],
          { pre: true, tensor: true, hasSub: true, hasSup: true });
      }
      if (p.pre) {
        const hasSub = !!p.hasSub;
        const hasSup = !!p.hasSup;
        return template('scripts', [base, hasSub ? def('a') : [], hasSup ? def('b') : []],
          { pre: true, hasSub, hasSup });
      }
      const hasSub = !!p.hasSub;
      const hasSup = !!p.hasSup;
      const props = { hasSub, hasSup };
      if (p.stacked) props.stacked = true;
      return template('scripts', [base, hasSub ? def('i') : [], hasSup ? def('n') : []], props);
    }
    case 'nary': {
      const op = p.op || '∑';
      // Example content only in the palette preview: an inserted template has
      // empty slots for the user to fill, as in the classic editor.
      // hasSub/hasSup mark the limit boxes the template offers: they are shown
      // empty while editing so the user can see and click them.
      const props = {
        op, limits: p.limits || 'auto',
        ...(p.integral ? { integral: true } : {}),
        ...(p.hasSub ? { hasSub: true } : {}),
        ...(p.hasSup ? { hasSup: true } : {}),
      };
      if (!preview) return template('nary', [[], [], [], [], []], props);
      const integral = !!p.integral || /[∫∬∭∮∯∰∱∲∳⨌]/.test(op);
      const body = integral ? [char('f', 'variable'), char('(', 'open'), char('x', 'variable'), char(')', 'close'), space('thin'), char('d', 'variable'), char('x', 'variable')] : [char('a', 'variable'), char('k', 'variable')];
      const sub = !p.hasSub ? [] : integral ? [char('a', 'variable')] : [char('k', 'variable'), char('=', 'relation'), char('1', 'number')];
      const sup = !p.hasSup ? [] : integral ? [char('b', 'variable')] : [char('n', 'variable')];
      return template('nary', [body, sub, sup, [], []], props);
    }
    case 'fence': {
      const count = Math.max(1, slotCount || 1);
      const slots = Array.from({ length: count }, (_, i) => def(['x', 'y', 'z'][i] || `x${i}`));
      const props = { left: p.left ?? '(', right: p.right ?? ')' };
      if (p.middle != null) props.middle = p.middle;
      return template('fence', slots, props);
    }
    case 'cases':
      return matrix(preview ? [
        [[char('x', 'variable'), char('+', 'operator'), char('y', 'variable'), char('=', 'relation'), char('1', 'number')], [char('x', 'variable'), char('≥', 'relation'), char('0', 'number')]],
        [[char('x', 'variable'), char('−', 'operator'), char('y', 'variable'), char('=', 'relation'), char('2', 'number')], [char('x', 'variable'), char('<', 'relation'), char('0', 'number')]],
      ] : [[[], []], [[], []]], { fence: 'braceLeft', align: 'l', colAligns: ['l', 'l'], env: 'cases', colGap: 0.85 });
    case 'accent':
      return accent(p.kind || 'hat', def('x'));
    case 'overunder': {
      if (p.kind === 'overbrace' || p.kind === 'underbrace') {
        // A brace chosen without a label has no label box.
        if (p.hasLabel === false) return overunder(p.kind, def('a+b'), null, { hasLabel: false });
        return overunder(p.kind, def('a+b'), def('n'));
      }
      if (p.kind === 'overset' || p.kind === 'underset' || p.kind === 'stackrel') return overunder(p.kind, def('='), def('def'));
      return overunder(p.kind || 'overline', def('x'));
    }
    case 'strike':
      return strike(p.kind || 'single', def('x'));
    case 'arrow': {
      // hasAbove / hasBelow mark the label boxes the choice offers (label
      // above, below or both); without them the labels show once filled.
      const flags = {};
      if (p.hasAbove !== undefined) flags.hasAbove = !!p.hasAbove;
      if (p.hasBelow !== undefined) flags.hasBelow = !!p.hasBelow;
      const above = preview && p.hasAbove !== false ? [text('a')] : [];
      const below = preview && p.hasBelow ? [text('b')] : [];
      return arrow(p.kind || 'rightarrow', above, below, flags);
    }
    case 'box':
      return box(p.shape || 'rect', def('E = mc^2'), { ...(p.fill ? { fill: p.fill } : {}), ...(p.stroke ? { stroke: p.stroke } : {}) });
    case 'matrix': {
      const rows = p.rows || 2, cols = p.cols || 2;
      const letters = 'abcdefghijklmnopqrstuvwxyz';
      const grid = Array.from({ length: rows }, (_, r) => Array.from({ length: cols }, (_, c) => (preview ? [char(letters[(r * cols + c) % letters.length], 'variable')] : [])));
      return matrix(grid, { ...p });
    }
    case 'pile': {
      const rows = p.rows || 2;
      return pile(Array.from({ length: rows }, (_, i) => (preview ? [char('x', 'variable'), char('=', 'relation'), char(String(i + 1), 'number')] : [])), { ...p });
    }
    case 'space':
      return space(p.width || 'thin', p.em);
    case 'chem-formula':
      return { type: 'template', template: 'chem-formula', slots: [[char('H', 'chem'), scriptNode('2'), char('O', 'chem')]], props: { mode: p.mode || 'formula' } };
    case 'chem-equation':
      return { type: 'template', template: 'chem-equation', slots: [[text('2H₂ + O₂ → 2H₂O', 'chem')]], props: {} };
    case 'chem-structure':
      return chemStructure(p.smiles || 'CCO', p);
    case 'lewis':
      return lewis(p.element || 'O', p);
    case 'orbital':
      return orbital(p.config || '1s2 2s2 2p3', p);
    default:
      return template(t, emptySlots, p);
  }
}

function scriptNode(n) {
  return template('scripts', [[], [char(String(n), 'number')], []], { hasSub: true });
}

export default {
  AST_VERSION, ROLES, uid, createMath, normalizeMath, normalizeNode, clone, char, text, textToNodes,
  space, template, frac, sqrt, scripts, nary, fence, accent, overunder, matrix, pile, lines, arrow, box,
  strike, chemStructure, orbital, lewis, classifyRole, atomClass, walk, nodeChildren, editableContainers,
  tabSlotIndices, tabMove,
  resolveContainer, cursor, insertAt, deleteBefore, deleteAfter, getNodeAt, toPlainText, isEmptyNode,
  countNodes, astStats, canonicalJson, validateAst, createTemplateFromSpec,
};
