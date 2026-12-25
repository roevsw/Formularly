/**
 * Formularly — equation style, size, colour and alignment operations.
 *
 * Pure helpers behind the Format, Style, Size and Preferences menus. They work
 * on plain AST nodes and the EQP-style preference object so the same commands
 * run in the main window, in an equation editor window and in unit tests.
 */
import * as A from './ast.js';
import { DEFAULT_EQP, spacingNumber, spacingPref } from './preferences.js';
import { STYLE_CATALOG, STYLE_SIMPLE_GROUPS, FENCE_PLACEMENTS } from './pref-catalog.js';
import { toMathML } from './mathml.js';
import { toUnicodeMath, toAsciiMath } from './asciimath.js';

// ---------------------------------------------------------------------------
// Style definitions (the classic editor's Style menu)
// ---------------------------------------------------------------------------
export const STYLE_DEFS = Object.freeze([
  { id: 'math', label: 'Math', role: null, typing: 'math', note: 'Automatic: variables, functions, numbers and symbols are recognised as you type.' },
  { id: 'text', label: 'Text', role: 'text', typing: 'text', note: 'Upright text for words and sentences; spaces are kept.' },
  { id: 'function', label: 'Function', role: 'function', typing: 'function', note: 'Upright function names such as sin, log or a function you define.' },
  { id: 'variable', label: 'Variable', role: 'variable', typing: 'variable', note: 'Italic mathematical variables.' },
  { id: 'greek', label: 'Greek-Symbol', role: null, typing: 'greek', note: 'Typed letters become Greek: a → α, b → β, and so on.' },
  { id: 'vector', label: 'Vector-Matrix', role: 'vector', typing: 'vector', note: 'Bold vectors and matrices.' },
  { id: 'user1', label: 'User 1', role: 'user1', typing: 'user1', note: 'Your first custom style (monospace by default).' },
  { id: 'user2', label: 'User 2', role: 'user2', typing: 'user2', note: 'Your second custom style.' },
]);

export const STYLE_BY_ID = Object.freeze(Object.fromEntries(STYLE_DEFS.map(def => [def.id, def])));
export const TYPING_STYLES = Object.freeze(['math', ...STYLE_DEFS.map(def => def.typing).filter(id => id !== 'math')]);

/** Styles offered by the Other Style dialog. */
export const OTHER_STYLES = Object.freeze([
  { id: 'text', label: 'Text', role: 'text' },
  { id: 'italic', label: 'Italic (variable)', role: 'variable' },
  { id: 'bold', label: 'Bold (vector)', role: 'vector' },
  { id: 'bolditalic', label: 'Bold italic (tensor)', role: 'tensor' },
  { id: 'blackboard', label: 'Blackboard bold', role: 'blackboard' },
  { id: 'fraktur', label: 'Fraktur', role: 'fraktur' },
  { id: 'script', label: 'Script', role: 'script' },
  { id: 'sans', label: 'Sans-serif', role: 'sans' },
  { id: 'mono', label: 'Monospace', role: 'mono' },
]);

const GREEK_LOWER = {
  a: 'α', b: 'β', c: 'χ', d: 'δ', e: 'ε', f: 'φ', g: 'γ', h: 'η', i: 'ι', j: 'ϕ',
  k: 'κ', l: 'λ', m: 'μ', n: 'ν', o: 'ο', p: 'π', q: 'θ', r: 'ρ', s: 'σ', t: 'τ',
  u: 'υ', w: 'ω', x: 'ξ', y: 'ψ', z: 'ζ',
};
const GREEK_UPPER = {
  A: 'Α', B: 'Β', C: 'Χ', D: 'Δ', E: 'Ε', F: 'Φ', G: 'Γ', H: 'Η', I: 'Ι', J: 'ϑ',
  K: 'Κ', L: 'Λ', M: 'Μ', N: 'Ν', O: 'Ο', P: 'Π', Q: 'Θ', R: 'Ρ', S: 'Σ', T: 'Τ',
  U: 'Υ', W: 'Ω', X: 'Ξ', Y: 'Ψ', Z: 'Ζ',
};

/** Greek letter typed for a Latin key in Greek-Symbol style (unchanged otherwise). */
export function greekLetter(ch) {
  return GREEK_LOWER[ch] || GREEK_UPPER[ch] || ch;
}

// ---------------------------------------------------------------------------
// Size definitions (the classic editor's Size menu)
// ---------------------------------------------------------------------------
export const SIZE_DEFS = Object.freeze([
  { id: 'full', label: 'Full', key: 'Full', percent: 100 },
  { id: 'sub', label: 'Subscript', key: 'Script', percent: 58 },
  { id: 'subsub', label: 'Sub-Subscript', key: 'ScriptScript', percent: 42 },
  { id: 'symbol', label: 'Symbol', key: 'Symbol', percent: 150 },
  { id: 'subsymbol', label: 'Sub-Symbol', key: 'SubSymbol', percent: 100 },
  { id: 'user1', label: 'User 1', key: 'User1', percent: 75 },
  { id: 'user2', label: 'User 2', key: 'User2', percent: 150 },
]);
export const SIZE_BY_ID = Object.freeze(Object.fromEntries(SIZE_DEFS.map(def => [def.id, def])));
const SIZE_KEY_TO_ID = Object.freeze({ Full: 'full', Script: 'sub', ScriptScript: 'subsub', Symbol: 'symbol', SubSymbol: 'subsymbol', User1: 'user1', User2: 'user2' });

function numericPref(value, fallback) {
  const n = typeof value === 'object' && value !== null ? Number(value.value) : Number(value);
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

/** Percentage of the full size for a size level id ('sub', 'symbol', 'user1', …). */
export function sizePercent(level, prefs = null) {
  const def = SIZE_BY_ID[level] || SIZE_BY_ID.full;
  if (def.id === 'full') return 100;
  const sizes = prefs?.sizes || DEFAULT_EQP.sizes;
  return numericPref(sizes?.[def.key], def.percent);
}

/** Scale factor (1 = full size) for a node's `size` property. */
export function sizeFactor(size, prefs = null) {
  if (!size) return 1;
  if (typeof size === 'object') {
    const pct = Number(size.pct);
    if (!Number.isFinite(pct) || pct <= 0) return 1;
    return Math.min(4, Math.max(0.2, pct / 100));
  }
  return Math.min(4, Math.max(0.2, sizePercent(size, prefs) / 100));
}

/** Display label for a node size value, e.g. "Subscript (70%)". */
export function sizeLabel(size, prefs = null) {
  if (!size) return 'Full';
  if (typeof size === 'object') return `${Math.round(Number(size.pct) || 100)}%`;
  const def = SIZE_BY_ID[size] || SIZE_BY_ID.full;
  const pct = Math.round(sizePercent(def.id, prefs));
  return def.id === 'full' ? 'Full' : `${def.label} (${pct}%)`;
}

/** Base equation size in points from the Full size preference. */
export function fullSizePt(prefs = null) {
  return numericPref(prefs?.sizes?.Full, 12);
}

/** Physical size factor relative to the 12 pt factory Full size. */
export function fullSizeScale(prefs = null) {
  return fullSizePt(prefs) / 12;
}

/** Base equation size in pixels derived from the Full size in points. */
export function baseFontSizeForPrefs(prefs, min = 22, max = 64) {
  return Math.max(min, Math.min(max, Math.round(fullSizePt(prefs) * 2.4)));
}

/** Small/Larger increment in pixels for the current equation preferences. */
export function sizeIncrementPx(prefs) {
  const pt = numericPref(prefs?.sizes?.SmallLargeIncr, 1);
  return Math.max(0.5, Math.round(pt * (96 / 72)));
}

export function sizeIncrementPct(prefs) {
  const pt = numericPref(prefs?.sizes?.SmallLargeIncr, 1);
  const full = numericPref(prefs?.sizes?.Full?.value ?? prefs?.sizes?.Full, 12);
  return Math.max(1, (pt / full) * 100);
}

// ---------------------------------------------------------------------------
// Colours
// ---------------------------------------------------------------------------
export const BASIC_COLORS = Object.freeze([
  { name: 'Black', value: '#000000' },
  { name: 'Red', value: '#ff0000' },
  { name: 'Green', value: '#008000' },
  { name: 'Blue', value: '#0000ff' },
  { name: 'Cyan', value: '#00ffff' },
  { name: 'Magenta', value: '#ff00ff' },
  { name: 'Yellow', value: '#ffff00' },
]);

export function normalizeColor(value) {
  const raw = String(value ?? '').trim();
  if (!raw) return null;
  if (/^#[0-9a-fA-F]{6}$/.test(raw)) return raw.toLowerCase();
  if (/^#[0-9a-fA-F]{3}$/.test(raw)) return ('#' + raw.slice(1).split('').map(c => c + c).join('')).toLowerCase();
  const named = BASIC_COLORS.find(c => c.name.toLowerCase() === raw.toLowerCase());
  if (named) return named.value;
  return null;
}

// ---------------------------------------------------------------------------
// Tree walking
// ---------------------------------------------------------------------------
const COLORABLE = new Set(['char', 'text', 'template', 'matrix', 'pile', 'accent', 'overunder', 'fence', 'arrow', 'box', 'strike', 'chem-structure', 'orbital', 'lewis']);

/** Visit every node below `nodes`, depth first (containers and leaves). */
export function eachNode(nodes, visit, parent = null) {
  const list = Array.isArray(nodes) ? nodes : [nodes];
  for (const node of list) {
    if (!node || typeof node !== 'object') continue;
    visit(node, parent);
    if (Array.isArray(node.children)) eachNode(node.children, visit, node);
    if (Array.isArray(node.slots)) for (const slot of node.slots) eachNode(slot || [], visit, node);
    if (Array.isArray(node.rows)) {
      for (const row of node.rows) {
        if (Array.isArray(row)) eachNode(row, visit, node);
        else if (row && Array.isArray(row.cells)) for (const cell of row.cells) eachNode(cell || [], visit, node);
      }
    }
  }
}

/** Character and text nodes below `nodes` (the nodes that carry glyphs). */
export function textNodes(nodes) {
  const out = [];
  eachNode(nodes, node => { if (node.type === 'char' || node.type === 'text') out.push(node); });
  return out;
}

/** All nodes below `nodes` matching a predicate. */
export function findNodes(nodes, predicate) {
  const out = [];
  eachNode(nodes, node => { if (predicate(node)) out.push(node); });
  return out;
}

// ---------------------------------------------------------------------------
// Style operations
// ---------------------------------------------------------------------------
/**
 * Assign a style from the Style menu to every character below `nodes`.
 * Returns the number of characters changed. `math` returns to automatic roles.
 */
export function applyStyle(nodes, styleId) {
  const def = STYLE_BY_ID[styleId];
  if (!def) return 0;
  let changed = 0;
  eachNode(nodes, node => {
    if (node.type === 'text') {
      if (styleId === 'math') { node.role = 'text'; changed += 1; return; }
      if (def.role) { node.role = def.role; changed += 1; }
      else if (styleId === 'greek') { node.text = [...node.text].map(greekLetter).join(''); changed += 1; }
      return;
    }
    if (node.type !== 'char') return;
    if (styleId === 'math') {
      delete node.style;
      node.role = A.classifyRole(node.value);
      changed += 1;
      return;
    }
    if (styleId === 'greek') {
      const next = greekLetter(node.value);
      if (next !== node.value) node.value = next;
      node.role = A.classifyRole(node.value);
      delete node.style;
      changed += 1;
      return;
    }
    delete node.style;
    node.role = def.role;
    changed += 1;
  });
  return changed;
}

/** Assign an explicit role (Other Style dialog) to every character below `nodes`. */
export function applyRole(nodes, role) {
  if (!A.ROLES.includes(role)) return 0;
  let changed = 0;
  eachNode(nodes, node => {
    if (node.type === 'char') { delete node.style; node.role = role; changed += 1; }
    else if (node.type === 'text') { node.role = role; changed += 1; }
  });
  return changed;
}

// ---------------------------------------------------------------------------
// Size operations
// ---------------------------------------------------------------------------
/** Set a named size level on every character below `nodes`; 'full' clears it. */
export function applySize(nodes, level) {
  if (!SIZE_BY_ID[level]) return 0;
  let changed = 0;
  eachNode(nodes, node => {
    if (node.type !== 'char' && node.type !== 'text') return;
    if (level === 'full') { delete node.size; changed += 1; }
    else { node.size = level; changed += 1; }
  });
  return changed;
}

/** Set an explicit percentage of the full size on every character below `nodes`. */
export function applyExplicitSize(nodes, pct) {
  const value = Math.round(Math.min(400, Math.max(20, Number(pct) || 100)));
  let changed = 0;
  eachNode(nodes, node => {
    if (node.type !== 'char' && node.type !== 'text') return;
    if (value === 100) delete node.size; else node.size = { pct: value };
    changed += 1;
  });
  return changed;
}

/** Current effective size percentage of a node (100 when unset). */
export function nodeSizePercent(node, prefs = null) {
  return Math.round(sizeFactor(node?.size, prefs) * 100);
}

// ---------------------------------------------------------------------------
// Colour operations
// ---------------------------------------------------------------------------
/** Set (or clear, with `null`) the colour of every node below `nodes`. */
export function applyColor(nodes, color) {
  const value = color == null ? null : normalizeColor(color);
  if (color != null && !value) return 0;
  let changed = 0;
  eachNode(nodes, node => {
    if (!COLORABLE.has(node.type)) return;
    if (value == null) { if ('color' in node) delete node.color; changed += 1; }
    else { node.color = value; changed += 1; }
  });
  return changed;
}

// ---------------------------------------------------------------------------
// Nudging (Ctrl+Arrow keys move the selected items; Reset Nudge removes it)
// ---------------------------------------------------------------------------
const roundNudge = n => Math.round(n * 1e9) / 1e9;

/** Move each node in `nodes` by (dx, dy) em; offsets accumulate. */
export function addNudge(nodes, dx, dy) {
  let changed = 0;
  for (const node of nodes || []) {
    if (!node || typeof node !== 'object') continue;
    const prev = node.nudge || { dx: 0, dy: 0 };
    const next = { dx: roundNudge((Number(prev.dx) || 0) + dx), dy: roundNudge((Number(prev.dy) || 0) + dy) };
    if (!next.dx && !next.dy) { if ('nudge' in node) delete node.nudge; }
    else node.nudge = next;
    changed += 1;
  }
  return changed;
}

/** Remove nudging from every node below `nodes`. Returns how many were moved back. */
export function resetNudge(nodes) {
  let count = 0;
  eachNode(nodes, node => { if (node.nudge) { delete node.nudge; count += 1; } });
  return count;
}

/** True when any node below `nodes` carries a nudge offset. */
export function hasNudge(nodes) {
  return findNodes(nodes, node => !!node.nudge).length > 0;
}

// ---------------------------------------------------------------------------
// Alignment
// ---------------------------------------------------------------------------
const ALIGN_MODES = new Set(['l', 'c', 'r', 'al']);

/** Resolve the chain of nodes named by a cursor path. */
export function cursorLineage(doc, steps = []) {
  const out = [];
  let container = doc?.children || [];
  for (const step of steps || []) {
    if (!step || step.nodeIndex == null) break;
    const node = container?.[step.nodeIndex];
    if (!node) break;
    out.push({ node, step });
    if (step.col != null) container = node.rows?.[step.row]?.cells?.[step.col];
    else if (step.row != null) container = node.rows?.[step.row];
    else if (step.slot != null) container = node.slots?.[step.slot];
    else if (Array.isArray(node.children)) container = node.children;
    else container = null;
    if (!container) break;
  }
  return out;
}

/** The innermost pile or matrix that contains the cursor, if any. */
export function alignmentTarget(doc, cursor = null, selectedNodes = null) {
  const lineage = cursorLineage(doc, cursor?.steps || []);
  for (let i = lineage.length - 1; i >= 0; i--) {
    const node = lineage[i].node;
    if (node.type === 'pile' || node.type === 'matrix') return { node, kind: node.type, step: lineage[i].step };
  }
  for (const node of selectedNodes || []) {
    if (node?.type === 'pile' || node?.type === 'matrix') return { node, kind: node.type, step: null };
  }
  return null;
}

/** The innermost fence template that contains the cursor, or a selected fence. */
export function fenceTarget(doc, cursor = null, selectedNodes = null) {
  const lineage = cursorLineage(doc, cursor?.steps || []);
  for (let i = lineage.length - 1; i >= 0; i--) {
    const node = lineage[i].node;
    if (node.type === 'fence' || (node.type === 'template' && node.template === 'fence')) return { node, step: lineage[i].step };
  }
  for (const node of selectedNodes || []) {
    if (node?.type === 'fence' || (node?.type === 'template' && node?.template === 'fence')) return { node, step: null };
  }
  return null;
}

function alignMarkNode() {
  return { type: 'char', value: '&', role: 'space', props: { alignMark: true } };
}

function isAlignMark(node) {
  return !!node?.props?.alignMark;
}

/**
 * Place an alignment mark before the first occurrence of `atChar` in every row
 * of a pile. Rows without the character keep no mark. Returns rows marked.
 */
export function placeAlignMarks(pile, atChar = '=') {
  const rows = pile?.rows || [];
  let marked = 0;
  for (const row of rows) {
    if (!Array.isArray(row)) continue;
    for (let i = row.length - 1; i >= 0; i--) if (isAlignMark(row[i])) row.splice(i, 1);
    let at = -1;
    for (let i = 0; i < row.length; i++) {
      const node = row[i];
      if (node?.type === 'char' && !isAlignMark(node) && node.value === atChar) { at = i; break; }
    }
    if (at >= 0) { row.splice(at, 0, alignMarkNode()); marked += 1; }
  }
  return marked;
}

function alignmentResult(kind, mode, extra = {}) {
  return { kind, mode, ...extra };
}

/**
 * Align the lines of a pile: 'l', 'c', 'r' or 'at' (at a character).
 * For 'at' an alignment mark is placed before the first `atChar` of each row.
 */
export function setPileAlignment(pile, mode, atChar = '=') {
  if (pile?.type !== 'pile') return null;
  pile.props = { ...(pile.props || {}) };
  if (mode === 'at') {
    pile.props.align = 'al';
    pile.props.alignAt = atChar;
    const marked = placeAlignMarks(pile, atChar);
    return alignmentResult('pile', 'at', { at: atChar, marked });
  }
  if (!ALIGN_MODES.has(mode)) return null;
  pile.props.align = mode;
  delete pile.props.alignAt;
  if (mode !== 'al') {
    for (const row of pile.rows || []) {
      if (!Array.isArray(row)) continue;
      for (let i = row.length - 1; i >= 0; i--) if (isAlignMark(row[i])) row.splice(i, 1);
    }
  }
  return alignmentResult('pile', mode);
}

/** Align the columns of a matrix left, centre or right. */
export function setMatrixAlignment(matrix, mode) {
  if (matrix?.type !== 'matrix' || !['l', 'c', 'r'].includes(mode)) return null;
  const cols = Math.max(1, ...(matrix.rows || []).map(r => (r.cells || []).length));
  matrix.props = { ...(matrix.props || {}), align: mode };
  matrix.colAligns = Array.from({ length: cols }, () => mode);
  return alignmentResult('matrix', mode);
}

/** Vertical placement of a pile or matrix on its line: 'top', 'center' or 'bottom'. */
export function setVerticalAlignment(node, where) {
  if (!node || (node.type !== 'pile' && node.type !== 'matrix')) return null;
  if (!['top', 'center', 'bottom'].includes(where)) return null;
  node.props = { ...(node.props || {}), vAlign: where };
  return alignmentResult(node.type, where);
}

/** Current alignment of a pile or matrix: 'l' | 'c' | 'r' | 'at'. */
export function currentAlignment(node) {
  if (!node) return null;
  if (node.type === 'pile') {
    const mode = node.props?.align || 'c';
    return mode === 'al' ? 'at' : mode;
  }
  if (node.type === 'matrix') {
    const mode = node.colAligns?.[0] || node.props?.align || 'c';
    return ['l', 'c', 'r'].includes(mode) ? mode : 'c';
  }
  return null;
}

/** Current vertical alignment of a pile or matrix. */
export function currentVerticalAlignment(node) {
  // A matrix without a choice is drawn centred (see layout.js applyVerticalAlign).
  return node?.props?.vAlign || (node?.type === 'matrix' ? 'center' : null);
}

// ---------------------------------------------------------------------------
// Matrix operations (Format ▸ Matrix)
// ---------------------------------------------------------------------------
function matrixShape(matrix) {
  const rows = matrix?.rows || [];
  const rowCount = rows.length;
  const colCount = Math.max(0, ...rows.map(r => (r.cells || []).length));
  return { rowCount, colCount };
}

export function matrixDimensions(matrix) {
  return matrixShape(matrix);
}

export function matrixAddRow(matrix, rowIndex = 0, where = 'below') {
  if (matrix?.type !== 'matrix') return null;
  const { colCount } = matrixShape(matrix);
  const cols = Math.max(1, colCount);
  const at = Math.max(0, Math.min(matrix.rows.length, where === 'above' ? rowIndex : rowIndex + 1));
  matrix.rows.splice(at, 0, { cells: Array.from({ length: cols }, () => []) });
  return { row: at, col: null };
}

export function matrixAddColumn(matrix, colIndex = 0, where = 'right') {
  if (matrix?.type !== 'matrix') return null;
  const { colCount } = matrixShape(matrix);
  const at = Math.max(0, Math.min(colCount, where === 'left' ? colIndex : colIndex + 1));
  for (const row of matrix.rows) {
    if (!Array.isArray(row.cells)) row.cells = [];
    while (row.cells.length < colCount) row.cells.push([]);
    row.cells.splice(at, 0, []);
  }
  if (Array.isArray(matrix.colAligns)) matrix.colAligns.splice(at, 0, matrix.colAligns[Math.min(at, matrix.colAligns.length - 1)] || matrix.props?.align || 'c');
  return { row: null, col: at };
}

export function matrixDeleteRow(matrix, rowIndex = 0) {
  if (matrix?.type !== 'matrix' || matrix.rows.length <= 1) return null;
  const at = Math.max(0, Math.min(matrix.rows.length - 1, rowIndex));
  matrix.rows.splice(at, 1);
  return { row: Math.min(at, matrix.rows.length - 1), col: null };
}

export function matrixDeleteColumn(matrix, colIndex = 0) {
  if (matrix?.type !== 'matrix') return null;
  const { colCount } = matrixShape(matrix);
  if (colCount <= 1) return null;
  const at = Math.max(0, Math.min(colCount - 1, colIndex));
  for (const row of matrix.rows) {
    if (!Array.isArray(row.cells)) row.cells = [];
    while (row.cells.length < colCount) row.cells.push([]);
    row.cells.splice(at, 1);
  }
  if (Array.isArray(matrix.colAligns)) matrix.colAligns.splice(at, 1);
  return { row: null, col: Math.min(at, colCount - 2) };
}

/** Grow or shrink a matrix, keeping the existing elements where they fit. */
export function resizeMatrix(matrix, rows, cols) {
  if (matrix?.type !== 'matrix') return false;
  const wantRows = Math.max(1, Math.min(20, Math.round(Number(rows) || 1)));
  const wantCols = Math.max(1, Math.min(20, Math.round(Number(cols) || 1)));
  const currentCols = Math.max(1, matrixShape(matrix).colCount);
  while (matrix.rows.length > wantRows) matrix.rows.pop();
  while (matrix.rows.length < wantRows) matrix.rows.push({ cells: Array.from({ length: currentCols }, () => []) });
  for (const row of matrix.rows) {
    if (!Array.isArray(row.cells)) row.cells = [];
    while (row.cells.length > wantCols) row.cells.pop();
    while (row.cells.length < wantCols) row.cells.push([]);
  }
  if (Array.isArray(matrix.colAligns)) {
    matrix.colAligns = Array.from({ length: wantCols }, (_, i) => matrix.colAligns[i] || matrix.props?.align || 'c');
  }
  return true;
}

// ---------------------------------------------------------------------------
// Fence and line spacing
// ---------------------------------------------------------------------------
export const FENCE_VALIGN = Object.freeze([
  { id: 'baseline', label: 'Baseline (default)', note: 'The fence brackets the expression on the line.' },
  { id: 'top', label: 'Top', note: 'The top of the fence sits at the height of the surrounding letters.' },
  { id: 'center', label: 'Center', note: 'The centre of the fence sits on the maths axis.' },
  { id: 'bottom', label: 'Bottom', note: 'The bottom of the fence sits on the baseline.' },
]);

export function setFenceVerticalAlignment(doc, vAlign, target = null) {
  if (!FENCE_VALIGN.some(v => v.id === vAlign)) return 0;
  const fences = target ? [target.node] : findNodes([doc], node => node.type === 'fence' || (node.type === 'template' && node.template === 'fence'));
  let changed = 0;
  for (const fence of fences) {
    fence.props = { ...(fence.props || {}) };
    if (vAlign === 'baseline') delete fence.props.vAlign; else fence.props.vAlign = vAlign;
    changed += 1;
  }
  return changed;
}

export const LINE_SPACING_DEFAULT = 150;
export const LINE_SPACING_RANGE = Object.freeze({ min: 50, max: 400 });

export function clampLineSpacing(pct) {
  const n = Number(pct);
  if (!Number.isFinite(n)) return LINE_SPACING_DEFAULT;
  return Math.round(Math.min(LINE_SPACING_RANGE.max, Math.max(LINE_SPACING_RANGE.min, n)));
}

/** Current line spacing (percent) of a pile, with fall-back to preferences. */
export function pileLineSpacing(pile, prefs = null) {
  if (pile?.props?.lineSpacing != null) return clampLineSpacing(spacingNumber(pile.props.lineSpacing, LINE_SPACING_DEFAULT));
  return clampLineSpacing(spacingPref(prefs?.spacing, 'LineSpacing'));
}

/** Set line spacing on the pile at the cursor, or on every pile of the equation. */
export function setLineSpacing(doc, pct, target = null) {
  const value = clampLineSpacing(pct);
  const piles = target && target.kind === 'pile' ? [target.node]
    : findNodes([doc], node => node.type === 'pile');
  for (const pile of piles) pile.props = { ...(pile.props || {}), lineSpacing: value };
  return piles.length;
}

// ---------------------------------------------------------------------------
// Functions recognised while typing
// ---------------------------------------------------------------------------
export const DEFAULT_FUNCTIONS = Object.freeze([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan', 'arccot',
  'sinh', 'cosh', 'tanh', 'coth', 'log', 'ln', 'lg', 'exp', 'lim', 'max', 'min',
  'sup', 'inf', 'det', 'dim', 'ker', 'deg', 'gcd', 'lcm', 'hom', 'arg', 'sgn', 'mod',
]);

export function normalizeFunctions(list) {
  const seen = new Set();
  const out = [];
  for (const item of Array.isArray(list) ? list : String(list ?? '').split(/[\s,;]+/)) {
    const name = String(item).trim();
    if (!name || seen.has(name.toLowerCase())) continue;
    if (!/^\p{L}[\p{L}\p{N}]*$/u.test(name)) continue;
    seen.add(name.toLowerCase());
    out.push(name);
  }
  return out;
}

/**
 * If the letters just before the caret end with a recognised function name,
 * mark those characters as a function. Returns the matched name or null.
 */
export function recogniseFunctionAtCaret(container, offset, functions) {
  if (!Array.isArray(container) || !functions || !functions.length) return null;
  const end = Math.max(0, Math.min(container.length, offset));
  let start = end;
  while (start > 0) {
    const node = container[start - 1];
    if (node?.type === 'char' && !isAlignMark(node) && /^\p{L}$/u.test(node.value || '')) start -= 1;
    else break;
  }
  const run = container.slice(start, end);
  if (!run.length || run.some(n => n.role === 'function')) return null;
  const word = run.map(n => n.value).join('');
  const lower = word.toLowerCase();
  const names = functions.map(f => String(f)).filter(Boolean).sort((a, b) => b.length - a.length);
  for (const name of names) {
    if (lower.endsWith(name.toLowerCase())) {
      const matched = run.slice(run.length - name.length);
      for (const node of matched) node.role = 'function';
      return name;
    }
  }
  return null;
}

/** Mark every recognised function name written as letters in `container`. */
export function recogniseFunctionsIn(container, functions) {
  const names = (functions || []).map(f => String(f).toLowerCase()).filter(Boolean);
  if (!names.length || !Array.isArray(container)) return 0;
  let count = 0;
  for (let i = 0; i < container.length;) {
    const node = container[i];
    if (node?.type === 'char' && !isAlignMark(node) && /^\p{L}$/u.test(node.value || '')) {
      let j = i;
      while (j < container.length && container[j]?.type === 'char' && /^\p{L}$/u.test(container[j].value || '')) j += 1;
      const word = container.slice(i, j).map(n => n.value).join('').toLowerCase();
      if (names.includes(word)) {
        for (let k = i; k < j; k++) container[k].role = 'function';
        count += 1;
      }
      i = j;
    } else i += 1;
  }
  return count;
}

/** Mark recognised function names in every editable container of `doc`. */
export function recogniseFunctionsEverywhere(doc, functions) {
  let count = 0;
  const visitContainer = arr => {
    if (!Array.isArray(arr)) return;
    count += recogniseFunctionsIn(arr, functions);
    for (const node of arr) {
      if (!node || typeof node !== 'object') continue;
      if (Array.isArray(node.children)) visitContainer(node.children);
      if (Array.isArray(node.slots)) for (const slot of node.slots) visitContainer(slot || []);
      if (Array.isArray(node.rows)) {
        for (const row of node.rows) {
          if (Array.isArray(row)) visitContainer(row);
          else if (row && Array.isArray(row.cells)) for (const cell of row.cells) visitContainer(cell || []);
        }
      }
    }
  };
  visitContainer(doc?.children || []);
  return count;
}

// ---------------------------------------------------------------------------
// Clipboard and image preferences (Preferences ▸ Cut and Copy, Web and GIF)
// ---------------------------------------------------------------------------
export const COPY_TEXT_FORMATS = Object.freeze([
  { id: 'latex', label: 'LaTeX' },
  { id: 'mathml', label: 'MathML' },
  { id: 'unicodemath', label: 'UnicodeMath' },
  { id: 'asciimath', label: 'ASCIIMath' },
]);

export const DEFAULT_COPY_PREFS = Object.freeze({
  textFormat: 'latex',
  includeObject: true,
  includePicture: true,
});

export const DEFAULT_WEB_PREFS = Object.freeze({
  pngScale: 2,
  transparent: false,
  embedFont: true,
  htmlTemplate: '<img src="{src}" alt="{alt}" style="vertical-align:middle">',
});

export function normalizeCopyPrefs(input = {}) {
  const base = { ...DEFAULT_COPY_PREFS };
  const src = input && typeof input === 'object' ? input : {};
  if (COPY_TEXT_FORMATS.some(f => f.id === src.textFormat)) base.textFormat = src.textFormat;
  if (typeof src.includeObject === 'boolean') base.includeObject = src.includeObject;
  if (typeof src.includePicture === 'boolean') base.includePicture = src.includePicture;
  return base;
}

export function normalizeWebPrefs(input = {}) {
  const base = { ...DEFAULT_WEB_PREFS };
  const src = input && typeof input === 'object' ? input : {};
  const scale = Number(src.pngScale);
  if (Number.isFinite(scale)) base.pngScale = Math.min(4, Math.max(1, Math.round(scale * 2) / 2));
  if (typeof src.transparent === 'boolean') base.transparent = src.transparent;
  if (typeof src.embedFont === 'boolean') base.embedFont = src.embedFont;
  if (typeof src.htmlTemplate === 'string' && src.htmlTemplate.trim()) base.htmlTemplate = src.htmlTemplate;
  return base;
}

/** Plain-text clipboard representation of `ast` in the chosen format. */
export function clipboardText(ast, copyPrefs = null, latex = '') {
  const prefs = normalizeCopyPrefs(copyPrefs);
  try {
    if (prefs.textFormat === 'mathml') return toMathML(ast, { semantics: true });
    if (prefs.textFormat === 'unicodemath') return toUnicodeMath(ast);
    if (prefs.textFormat === 'asciimath') return toAsciiMath(ast);
  } catch { /* fall back to LaTeX */ }
  return latex;
}

/** Fill the HTML fragment template used when an equation picture is saved or copied. */
export function htmlFragment(template, values = {}) {
  const source = typeof template === 'string' && template.trim() ? template : DEFAULT_WEB_PREFS.htmlTemplate;
  return source.replace(/\{(src|alt|width|height)\}/g, (_, key) => String(values[key] ?? ''));
}


// ---------------------------------------------------------------------------
// Equation preference resolution (spacing, sizes, placement, styles)
// ---------------------------------------------------------------------------
/** Numeric value of a preference entry stored as a number or `{ value, unit }`. */
export function prefNumber(value, fallback = 0) {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    const n = Number(value.value);
    return Number.isFinite(n) ? n : fallback;
  }
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

/** All spacing values as plain numbers, with the factory value for any missing key. */
export function resolveSpacing(spacing = null) {
  const src = spacing && typeof spacing === 'object' ? spacing : {};
  const out = {};
  for (const [key, factory] of Object.entries(DEFAULT_EQP.spacing)) {
    out[key] = prefNumber(src[key], factory);
  }
  return out;
}

/** Sizes as plain percentages of the full size (Full itself in points). */
export function resolveSizes(sizes = null) {
  const src = sizes && typeof sizes === 'object' ? sizes : {};
  const out = {};
  for (const [key, factory] of Object.entries(DEFAULT_EQP.sizes)) {
    out[key] = prefNumber(src[key], prefNumber(factory, 1));
  }
  return out;
}

const LIMIT_MODES = new Set(['beside', 'abovebelow']);

/** Validated placement defaults for new equations. */
export function resolvePlacement(placement = null) {
  const src = placement && typeof placement === 'object' ? placement : {};
  const pick = (key, allowed) => (allowed.has(src[key]) ? src[key] : DEFAULT_EQP.placement[key]);
  const fenceIds = new Set(FENCE_PLACEMENTS.map(p => p.id));
  return {
    IntegralLimits: pick('IntegralLimits', LIMIT_MODES),
    IntegralInlineLimits: pick('IntegralInlineLimits', LIMIT_MODES),
    SumLimits: pick('SumLimits', LIMIT_MODES),
    FencePointed: pick('FencePointed', fenceIds),
    FenceOther: pick('FenceOther', fenceIds),
  };
}

/** The sizes, spacing and placement values the drawing code reads, all resolved. */
export function layoutOptionsFromPrefs(prefs = null) {
  return {
    sizes: resolveSizes(prefs?.sizes || null),
    spacing: resolveSpacing(prefs?.spacing || null),
    placement: resolvePlacement(prefs?.placement || null),
  };
}

/** Placement default for a new integral ('integral', 'integralInline') or sum ('sum'). */
export function limitPlacementDefault(prefs, kind = 'integral') {
  const placement = resolvePlacement(prefs?.placement || null);
  if (kind === 'sum') return placement.SumLimits;
  if (kind === 'integralInline') return placement.IntegralInlineLimits;
  return placement.IntegralLimits;
}

// ---------------------------------------------------------------------------
// Fence alignment (the classic editor's three placements and Formularly's two extras)
// ---------------------------------------------------------------------------
const POINTED_CHARS = '{}⟨⟩〈〉《》「」『』⟪⟫';
const FENCE_PLACEMENT_IDS = new Set(FENCE_PLACEMENTS.map(p => p.id));

/** 'pointed' for braces and angle brackets, 'other' for parentheses, brackets and bars. */
export function fenceGroupOfChars(left = '', right = '') {
  const chars = `${left || ''}${right || ''}`;
  if (!chars) return 'other';
  for (const ch of chars) if (POINTED_CHARS.includes(ch)) return 'pointed';
  return 'other';
}

export function fenceGroupOfNode(node) {
  const p = node?.props || {};
  return fenceGroupOfChars(p.left ?? '(', p.right ?? ')');
}

/** Classic placement id for a fence node: 'center' | 'baseline' | 'group' | 'top' | 'bottom'. */
export function fencePlacementOf(fence) {
  const v = fence?.props?.vAlign;
  return FENCE_PLACEMENT_IDS.has(v) ? v : 'baseline';
}

/** Default placement for a new fence in one of the two groups, from the preferences. */
export function defaultFencePlacement(prefs, group = 'other') {
  const placement = resolvePlacement(prefs?.placement || null);
  return group === 'pointed' ? placement.FencePointed : placement.FenceOther;
}

/** Set the fence alignment of the fence at the cursor/selection, or of every fence. */
export function setFencePlacement(doc, placement, target = null) {
  if (!FENCE_PLACEMENT_IDS.has(placement)) return 0;
  const fences = target ? [target.node] : findNodes([doc], node => node.type === 'fence' || (node.type === 'template' && node.template === 'fence'));
  let changed = 0;
  for (const fence of fences) {
    fence.props = { ...(fence.props || {}) };
    if (placement === 'baseline') delete fence.props.vAlign; else fence.props.vAlign = placement;
    changed += 1;
  }
  return changed;
}

const FENCE_CYCLE = Object.freeze(['baseline', 'center', 'group']);

/** Ctrl+Shift+A: cycle a fence through the classic editor's three placements. */
export function cycleFencePlacement(fence) {
  if (!fence) return null;
  const current = fencePlacementOf(fence);
  const index = FENCE_CYCLE.indexOf(current);
  const next = FENCE_CYCLE[(index + 1) % FENCE_CYCLE.length];
  fence.props = { ...(fence.props || {}) };
  if (next === 'baseline') delete fence.props.vAlign; else fence.props.vAlign = next;
  return next;
}

// ---------------------------------------------------------------------------
// Styles: font name plus Bold and Italic, stored as "Family, B, I"
// ---------------------------------------------------------------------------
/** Split a stored style value into its font family and Bold/Italic flags. */
export function parseStyleFont(value) {
  const raw = String(value ?? '').trim();
  if (!raw) return { family: '', bold: false, italic: false };
  const parts = raw.split(',').map(part => part.trim()).filter(Boolean);
  const familyParts = [];
  let bold = false, italic = false;
  for (const part of parts) {
    const flag = part.toUpperCase();
    if (flag === 'B' || flag === 'BOLD') bold = true;
    else if (flag === 'I' || flag === 'ITALIC') italic = true;
    else familyParts.push(part);
  }
  return { family: familyParts.join(', '), bold, italic };
}

/** Compose a style value in the stored form ("Family", "Family, B", "Family, I", "Family, B, I"). */
export function composeStyleFont(family, { bold = false, italic = false } = {}) {
  const name = String(family ?? '').trim();
  const flags = [];
  if (bold) flags.push('B');
  if (italic) flags.push('I');
  return flags.length ? `${name}, ${flags.join(', ')}` : name;
}

/** Every style key mapped to its parsed font and flags. */
export function parseStyles(styles = null) {
  const src = styles && typeof styles === 'object' ? styles : DEFAULT_EQP.styles;
  const out = {};
  for (const def of STYLE_CATALOG) {
    const raw = src[def.key] ?? DEFAULT_EQP.styles[def.key] ?? '';
    out[def.key] = parseStyleFont(raw);
  }
  return out;
}

/** Simple view state: the two shared fonts and the two italic boxes, or blanks when advanced settings differ. */
export function simpleStyleState(styles = null) {
  const parsed = parseStyles(styles);
  const primaryKeys = STYLE_SIMPLE_GROUPS[0].keys;
  const greekKeys = STYLE_SIMPLE_GROUPS[1].keys;
  const primary = parsed.Text.family;
  const greek = parsed.Symbol.family;
  const fitsPrimary = primaryKeys.every(key => parsed[key].family === primary)
    && primaryKeys.every(key => (key === 'Vector' ? parsed[key].bold : !parsed[key].bold))
    && primaryKeys.every(key => (key === 'Variable' ? true : !parsed[key].italic));
  const fitsGreek = greekKeys.every(key => parsed[key].family === greek)
    && greekKeys.every(key => !parsed[key].bold)
    && greekKeys.every(key => (key === 'LCGreek' ? true : !parsed[key].italic));
  if (!fitsPrimary || !fitsGreek) {
    return { primary: '', greek: '', italicVariables: parsed.Variable.italic, italicGreek: parsed.LCGreek.italic, mixed: true };
  }
  return { primary, greek, italicVariables: parsed.Variable.italic, italicGreek: parsed.LCGreek.italic, mixed: false };
}

/** Apply the Simple view: primary font, Greek and math font, italic variables, italic lower-case Greek. */
export function applySimpleStyle(styles = null, simple = {}) {
  const current = parseStyles(styles);
  const next = { ...(styles || {}) };
  if (simple.primary) {
    for (const key of STYLE_SIMPLE_GROUPS[0].keys) {
      next[key] = composeStyleFont(simple.primary, {
        bold: key === 'Vector',
        italic: key === 'Variable' ? !!simple.italicVariables : false,
      });
    }
  }
  if (simple.greek) {
    for (const key of STYLE_SIMPLE_GROUPS[1].keys) {
      next[key] = composeStyleFont(simple.greek, {
        bold: false,
        italic: key === 'LCGreek' ? !!simple.italicGreek : false,
      });
    }
  } else if (simple.primary) {
    // Keep the Greek group's current font; only the italic box may have changed.
    if (current.LCGreek.family) next.LCGreek = composeStyleFont(current.LCGreek.family, { italic: !!simple.italicGreek });
  }
  return next;
}

// ---------------------------------------------------------------------------
// Cut and Copy: object, translation or application-formatted translation
// ---------------------------------------------------------------------------
export const CUT_COPY_MODES = Object.freeze([
  { id: 'object', label: 'Equation object', note: 'Pastes into Word and PowerPoint as an editable equation and elsewhere as a picture.' },
  { id: 'translation', label: 'Translation', note: 'MathML or TeX text from the chosen translator.' },
  { id: 'application', label: 'Translation for an application or website', note: 'A translation formatted with the delimiters the chosen application or website expects.' },
]);

/** Translators offered for a plain translation (TeX, MathML, Office maths, text). */
export const TRANSLATION_TRANSLATORS = Object.freeze([
  { id: 'latex', name: 'LaTeX', mime: 'text/x-latex' },
  { id: 'amslatex', name: 'AMS-LaTeX', mime: 'text/x-latex' },
  { id: 'plaintex', name: 'Plain TeX', mime: 'text/x-tex' },
  { id: 'markdown', name: 'Markdown ($$…$$)', mime: 'text/markdown' },
  { id: 'latex-delimited', name: 'LaTeX with \\( delimiters', mime: 'text/x-latex' },
  { id: 'mathml', name: 'Presentation MathML 3', mime: 'application/mathml+xml' },
  { id: 'mathml-annotation', name: 'MathML 3 + AST annotation', mime: 'application/mathml+xml' },
  { id: 'mathml-nonamespace', name: 'MathML (no namespace)', mime: 'application/mathml+xml' },
  { id: 'mathml-m', name: 'MathML (m: namespace prefix)', mime: 'application/mathml+xml' },
  { id: 'mathml-maple', name: 'MathML (Maple)', mime: 'application/mathml+xml' },
  { id: 'mathml-mathematica', name: 'MathML (Mathematica)', mime: 'application/mathml+xml' },
  { id: 'omml', name: 'Office Math (OMML)', mime: 'application/xml' },
  { id: 'omml-pptx', name: 'PowerPoint a14:m Math', mime: 'application/xml' },
  { id: 'asciimath', name: 'AsciiMath', mime: 'text/plain' },
  { id: 'unicode', name: 'Unicode math text', mime: 'text/plain' },
  { id: 'plain', name: 'Plain text', mime: 'text/plain' },
]);

/** Translators formatted for an application or website, with their own delimiters. */
export const APPLICATION_TRANSLATORS = Object.freeze([
  { id: 'gmail', name: 'Gmail / email HTML', mime: 'text/html' },
  { id: 'outlook', name: 'Outlook HTML', mime: 'text/html' },
  { id: 'google-docs', name: 'Google Docs', mime: 'text/html' },
  { id: 'evernote', name: 'Evernote ENML', mime: 'text/html' },
  { id: 'blackboard', name: 'Blackboard', mime: 'text/html' },
  { id: 'webassign', name: 'WebAssign', mime: 'text/plain' },
  { id: 'moodle', name: 'Moodle TeX filter', mime: 'text/plain' },
  { id: 'texvc', name: 'Texvc / Wikipedia', mime: 'text/plain' },
  { id: 'wikibooks', name: 'Wikibooks', mime: 'text/plain' },
  { id: 'wikidot', name: 'Wikidot', mime: 'text/plain' },
  { id: 'wikispaces', name: 'Wikispaces', mime: 'text/plain' },
  { id: 'artofproblemsolving', name: 'Art of Problem Solving', mime: 'text/plain' },
  { id: 'mathjax', name: 'MathJax HTML', mime: 'text/html' },
  { id: 'katex', name: 'KaTeX HTML', mime: 'text/html' },
  { id: 'zoho', name: 'Zoho Writer', mime: 'text/html' },
  { id: 'springnote', name: 'Springnote', mime: 'text/html' },
]);

export const DEFAULT_CUT_COPY = Object.freeze({
  mode: 'object',
  translator: 'latex',
  application: 'gmail',
  includeTranslatorName: false,
  includeEquationData: true,
});

/** Normalise the classic Cut and Copy preferences (keep legacy copy prefs separate). */
export function normalizeCutCopyPrefs(input = {}) {
  const base = { ...DEFAULT_CUT_COPY };
  const src = input && typeof input === 'object' ? input : {};
  if (CUT_COPY_MODES.some(m => m.id === src.mode)) base.mode = src.mode;
  if (TRANSLATION_TRANSLATORS.some(t => t.id === src.translator)) base.translator = src.translator;
  if (APPLICATION_TRANSLATORS.some(t => t.id === src.application)) base.application = src.application;
  if (typeof src.includeTranslatorName === 'boolean') base.includeTranslatorName = src.includeTranslatorName;
  if (typeof src.includeEquationData === 'boolean') base.includeEquationData = src.includeEquationData;
  return base;
}

/** Encode the equation so a text translation can paste back as an editable equation. */
export function encodeEquationData(ast, latex = '') {
  try {
    const payload = { format: 'equation-editor', version: 1, latex: String(latex ?? ''), ast };
    return encodeURIComponent(JSON.stringify(payload));
  } catch { return ''; }
}

const DATA_MARKER = /(?:<!--\s*formularly-equation-data:\s*([^\s>]+?)\s*-->)|(?:%\s*formularly-equation-data:\s*([^\s]+))/;

/** The equation hidden inside a copied translation, or null. */
export function extractEquationData(text) {
  const match = DATA_MARKER.exec(String(text ?? ''));
  if (!match) return null;
  try {
    const payload = JSON.parse(decodeURIComponent(match[1] || match[2]));
    if (payload && payload.ast && typeof payload.ast === 'object') return payload;
    return null;
  } catch { return null; }
}

const isMarkupMime = mime => /html|xml/i.test(String(mime || ''));

/** The line that names the translator at the top of a copied translation. */
export function translatorNameHeader(name, mime = 'text/plain') {
  return isMarkupMime(mime) ? `<!-- Formularly translator: ${name} -->` : `% Formularly translator: ${name}`;
}

function appendEquationData(text, ast, latex, mime) {
  const data = encodeEquationData(ast, latex);
  if (!data) return text;
  return isMarkupMime(mime)
    ? `${text}\n<!--formularly-equation-data:${data}-->`
    : `${text}\n% formularly-equation-data: ${data}`;
}

function defaultTranslate(id, ast, latex) {
  try {
    if (id === 'latex' || id === 'plaintex' || id === 'amslatex') return latex;
    if (id === 'latex-delimited') return `\\(${latex}\\)`;
    if (id === 'markdown') return `$$\n${latex}\n$$`;
    if (id.startsWith('mathml')) return toMathML(ast, { semantics: id === 'mathml-annotation' });
    if (id === 'asciimath') return toAsciiMath(ast);
    if (id === 'unicode') return toUnicodeMath(ast);
    if (id === 'plain') return A.toPlainText(ast);
    if (id === 'moodle') return `$$${latex}$$`;
    if (id === 'webassign') return `<eqn>${latex}</eqn>`;
    if (['texvc', 'wikibooks', 'wikidot', 'wikispaces', 'artofproblemsolving'].includes(id)) return `<math>${latex}</math>`;
    if (['gmail', 'outlook', 'google-docs', 'evernote', 'blackboard', 'mathjax', 'katex', 'zoho', 'springnote'].includes(id)) {
      const inner = toMathML(ast, { semantics: false });
      return `<div data-translator="${id}" data-latex="${String(latex).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')}">${inner}</div>`;
    }
  } catch { /* fall back to the LaTeX text */ }
  return latex;
}

/**
 * What a Cut, Copy or drag out of the editor puts on the clipboard.
 *
 * `copyPrefs` holds Formularly's own choices (plain-text format, equation
 * object, picture); `cutCopy` holds the equation-object / translation /
 * application choice.  The equation object stays the default, so a plain copy
 * carries no text or HTML.
 */
export function buildCopyOutput(ast, latex, copyPrefs = null, cutCopyPrefs = null, opts = {}) {
  const copy = normalizeCopyPrefs(copyPrefs);
  const cutCopy = normalizeCutCopyPrefs(cutCopyPrefs);
  const translate = typeof opts.translate === 'function' ? opts.translate : (id, doc, tex) => defaultTranslate(id, doc, tex);
  if (cutCopy.mode === 'object') {
    return {
      mode: 'object',
      object: copy.includeObject,
      picture: copy.includePicture,
      text: clipboardText(ast, copy, latex),
      html: null,
      mime: 'text/plain',
      translator: null,
      includeTranslatorName: false,
      includeEquationData: false,
      plainTextFormat: copy.textFormat,
    };
  }
  const list = cutCopy.mode === 'application' ? APPLICATION_TRANSLATORS : TRANSLATION_TRANSLATORS;
  const wanted = cutCopy.mode === 'application' ? cutCopy.application : cutCopy.translator;
  const meta = list.find(t => t.id === wanted) || list[0];
  let text = '';
  try { text = String(translate(meta.id, ast, latex) ?? ''); }
  catch (error) { text = latex; }
  const mime = meta.mime || 'text/plain';
  if (cutCopy.includeTranslatorName) text = `${translatorNameHeader(meta.name, mime)}\n${text}`;
  if (cutCopy.includeEquationData) text = appendEquationData(text, ast, latex, mime);
  return {
    mode: cutCopy.mode,
    object: false,
    picture: false,
    text,
    html: isMarkupMime(mime) ? text : null,
    mime,
    translator: { id: meta.id, name: meta.name },
    includeTranslatorName: cutCopy.includeTranslatorName,
    includeEquationData: cutCopy.includeEquationData,
    plainTextFormat: copy.textFormat,
  };
}

/** Clipboard entries a drag out of the editor writes, following the same copy rules. */
export function dragEntriesFor(output) {
  const entries = [];
  if (!output) return entries;
  if (output.mode === 'object') {
    entries.push({ type: 'text/plain', data: output.text });
    return entries;
  }
  entries.push({ type: output.html ? 'text/html' : 'text/plain', data: output.text });
  if (output.html) entries.push({ type: 'text/plain', data: output.text });
  return entries;
}

export default {
  STYLE_DEFS, STYLE_BY_ID, SIZE_DEFS, SIZE_BY_ID, BASIC_COLORS, OTHER_STYLES,
  greekLetter, sizePercent, sizeFactor, sizeLabel, fullSizePt, fullSizeScale, baseFontSizeForPrefs, sizeIncrementPx, sizeIncrementPct,
  normalizeColor, eachNode, textNodes, findNodes, applyStyle, applyRole, applySize, applyExplicitSize,
  nodeSizePercent, applyColor, addNudge, resetNudge, hasNudge, cursorLineage, alignmentTarget, fenceTarget,
  placeAlignMarks, setPileAlignment, setMatrixAlignment, setVerticalAlignment, currentAlignment,
  currentVerticalAlignment, matrixDimensions, matrixAddRow, matrixAddColumn, matrixDeleteRow,
  matrixDeleteColumn, resizeMatrix, FENCE_VALIGN, setFenceVerticalAlignment, clampLineSpacing,
  pileLineSpacing, setLineSpacing, DEFAULT_FUNCTIONS, normalizeFunctions, recogniseFunctionAtCaret,
  recogniseFunctionsIn, recogniseFunctionsEverywhere, COPY_TEXT_FORMATS, DEFAULT_COPY_PREFS, DEFAULT_WEB_PREFS, normalizeCopyPrefs,
  normalizeWebPrefs, clipboardText, htmlFragment,
  prefNumber, resolveSpacing, resolveSizes, resolvePlacement, layoutOptionsFromPrefs, limitPlacementDefault,
  fenceGroupOfChars, fenceGroupOfNode, fencePlacementOf, defaultFencePlacement, setFencePlacement, cycleFencePlacement,
  parseStyleFont, composeStyleFont, parseStyles, simpleStyleState, applySimpleStyle,
  CUT_COPY_MODES, TRANSLATION_TRANSLATORS, APPLICATION_TRANSLATORS, DEFAULT_CUT_COPY, normalizeCutCopyPrefs,
  encodeEquationData, extractEquationData, translatorNameHeader, buildCopyOutput, dragEntriesFor,
};
