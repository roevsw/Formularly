/**
 * Alignment operations for stacked equations.
 *
 * A stacked equation is a `lines` node:
 *
 *   {
 *     type: 'lines',
 *     lines: Node[][],              // one editable container per displayed line
 *     align: 'left' | 'center' | 'right' | 'at=' | 'at.',
 *     valign: 'top' | 'center' | 'bottom',
 *   }
 *
 * `align` matches the classic editor's Format menu horizontal alignments:
 *   left / center / right — lines moved relative to each other;
 *   at=  — lines aligned at their first top-level relational symbol (=, <, ≤, ...);
 *   at.  — lines aligned at their first top-level decimal point.
 *
 * `valign` matches the classic editor's Format menu vertical alignments:
 *   top    — the top line sits on the line containing the equation;
 *   center — the middle line (or vertical centre of an even block) sits on it;
 *   bottom — the bottom line sits on it.
 *
 * Every function here is pure: inputs are never mutated and every operation
 * that returns an AST returns a new one. Line contents are untouched, so
 * alignment changes are lossless.
 */
import * as A from './ast.js';

export const LINES_ALIGN = Object.freeze({
  LEFT: 'left',
  CENTER: 'center',
  RIGHT: 'right',
  AT_RELATION: 'at=',
  AT_DECIMAL: 'at.',
});

export const LINES_VALIGN = Object.freeze({
  TOP: 'top',
  CENTER: 'center',
  BOTTOM: 'bottom',
});

export const ALIGN_VALUES = Object.freeze([
  LINES_ALIGN.LEFT,
  LINES_ALIGN.CENTER,
  LINES_ALIGN.RIGHT,
  LINES_ALIGN.AT_RELATION,
  LINES_ALIGN.AT_DECIMAL,
]);

export const VALIGN_VALUES = Object.freeze([
  LINES_VALIGN.TOP,
  LINES_VALIGN.CENTER,
  LINES_VALIGN.BOTTOM,
]);

export const DEFAULT_LINES_ALIGN = LINES_ALIGN.LEFT;
export const DEFAULT_LINES_VALIGN = LINES_VALIGN.CENTER;

const ALIGN_SET = new Set(ALIGN_VALUES);
const VALIGN_SET = new Set(VALIGN_VALUES);
const ALIGN_ALIASES = { l: 'left', c: 'center', r: 'right', left: 'left', center: 'center', right: 'right', al: 'at=', eq: 'at=', '=': 'at=', dot: 'at.', '.': 'at.' };
const VALIGN_ALIASES = { t: 'top', c: 'center', b: 'bottom', middle: 'center' };

/** Relational symbols that `Align at =` can align on. */
const RELATION_VALUES = new Set([...'=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺⇌⇄⇋⇆↼⇀↽⇁↕']);

export function isAlignValue(value) {
  return ALIGN_SET.has(value);
}

export function isVAlignValue(value) {
  return VALIGN_SET.has(value);
}

export function normalizeAlign(value, fallback = DEFAULT_LINES_ALIGN) {
  if (ALIGN_SET.has(value)) return value;
  return ALIGN_ALIASES[value] || fallback;
}

export function normalizeVAlign(value, fallback = DEFAULT_LINES_VALIGN) {
  if (VALIGN_SET.has(value)) return value;
  return VALIGN_ALIASES[value] || fallback;
}

/**
 * Format menu alignment commands, in the classic editor's order, with the labels and
 * shortcuts used by the menu bar.
 */
export const FORMAT_ALIGN_COMMANDS = Object.freeze([
  Object.freeze({ id: 'align-left', label: 'Align Left', property: 'align', value: 'left', shortcut: 'Ctrl+Shift+L' }),
  Object.freeze({ id: 'align-center', label: 'Align Center', property: 'align', value: 'center', shortcut: 'Ctrl+Shift+J' }),
  Object.freeze({ id: 'align-right', label: 'Align Right', property: 'align', value: 'right', shortcut: 'Ctrl+Shift+R' }),
  Object.freeze({ id: 'align-at-equals', label: 'Align at =', property: 'align', value: 'at=' }),
  Object.freeze({ id: 'align-at-dot', label: 'Align at .', property: 'align', value: 'at.' }),
  Object.freeze({ id: 'align-at-top', label: 'Align at Top', property: 'valign', value: 'top' }),
  Object.freeze({ id: 'align-at-center', label: 'Align at Center', property: 'valign', value: 'center' }),
  Object.freeze({ id: 'align-at-bottom', label: 'Align at Bottom', property: 'valign', value: 'bottom' }),
]);

const COMMAND_BY_VALUE = new Map();
for (const command of FORMAT_ALIGN_COMMANDS) {
  COMMAND_BY_VALUE.set(command.id, command);
  COMMAND_BY_VALUE.set(command.value, command);
}

/** Resolve a command id (`align-left`) or alignment value (`left`). */
export function alignmentCommand(commandOrValue) {
  return COMMAND_BY_VALUE.get(commandOrValue) || null;
}

/** Create a canonical `lines` node. */
export function linesNode(lines = [[]], opts = {}) {
  const rows = (Array.isArray(lines) ? lines : [])
    .map(line => (Array.isArray(line) ? line.map(A.normalizeNode) : []));
  if (!rows.length) rows.push([]);
  const out = {
    type: 'lines',
    lines: rows,
    align: normalizeAlign(opts.align),
    valign: normalizeVAlign(opts.valign),
    props: A.clone(opts.props && typeof opts.props === 'object' ? opts.props : {}),
  };
  return out;
}

/** Alignment settings of a `lines` node, with defaults filled in. */
export function nodeAlignment(node) {
  if (!node || node.type !== 'lines') {
    return { align: DEFAULT_LINES_ALIGN, valign: DEFAULT_LINES_VALIGN };
  }
  return {
    align: normalizeAlign(node.align ?? node.props?.align),
    valign: normalizeVAlign(node.valign ?? node.props?.valign),
  };
}

/** Return a copy of a `lines` node with horizontal alignment set. */
export function setLinesAlign(node, align) {
  if (!node || node.type !== 'lines') return node;
  const value = normalizeAlign(align);
  const out = { ...A.clone(node), type: 'lines', align: value };
  if (!Array.isArray(out.lines)) out.lines = [];
  return out;
}

/** Return a copy of a `lines` node with vertical alignment set. */
export function setLinesVAlign(node, valign) {
  if (!node || node.type !== 'lines') return node;
  const value = normalizeVAlign(valign);
  const out = { ...A.clone(node), type: 'lines', valign: value };
  if (!Array.isArray(out.lines)) out.lines = [];
  return out;
}

/** Return a copy of a `lines` node with one or both alignments changed. */
export function setLinesAlignment(node, change = {}) {
  if (!node || node.type !== 'lines') return node;
  let out = A.clone(node);
  if (change.align != null && isAlignValue(change.align)) out = setLinesAlign(out, change.align);
  if (change.valign != null && isVAlignValue(change.valign)) out = setLinesVAlign(out, change.valign);
  return out;
}

/** Every `lines` node inside a node or document, in document order. */
export function collectLinesNodes(nodeOrDoc) {
  const found = [];
  if (!nodeOrDoc || typeof nodeOrDoc !== 'object') return found;
  if (nodeOrDoc.type === 'lines' && !Array.isArray(nodeOrDoc.lines)) return found;
  A.walk(nodeOrDoc, n => {
    if (n && n.type === 'lines' && Array.isArray(n.lines)) found.push(n);
  });
  return found;
}

/**
 * Apply a change to `lines` nodes. `target` may be a `lines` node, a `math`
 * document, or any node. On a `lines` node the node itself is changed; on a
 * document the first `lines` node in document order is changed unless
 * `opts.all` is true or `opts.index` selects another one.
 */
export function setAlignment(target, change = {}, opts = {}) {
  if (!target || typeof target !== 'object') return target;
  const effective = change && typeof change === 'object' ? change : {};
  if (target.type === 'lines' && !opts.all && opts.index == null) {
    return setLinesAlignment(target, effective);
  }
  const copy = A.clone(target);
  const nodes = copy.type === 'lines' ? [copy] : collectLinesNodes(copy);
  if (!nodes.length) return copy;
  let selected;
  if (opts.all) selected = nodes;
  else if (opts.index != null) selected = nodes[opts.index] ? [nodes[opts.index]] : [];
  else selected = [nodes[0]];
  for (const node of selected) {
    const updated = setLinesAlignment(node, effective);
    for (const key of Object.keys(node)) delete node[key];
    Object.assign(node, updated);
  }
  return copy;
}

/** Set horizontal alignment on a `lines` node or document. */
export function alignLines(target, align, opts = {}) {
  return setAlignment(target, { align: normalizeAlign(align) }, opts);
}

/** Set vertical alignment on a `lines` node or document. */
export function valignLines(target, valign, opts = {}) {
  return setAlignment(target, { valign: normalizeVAlign(valign) }, opts);
}

/**
 * Run a Format menu alignment command (id or value) on a `lines` node or
 * document. Returns the original target's clone when it has no `lines` node.
 */
export function applyFormatAlignment(target, commandOrValue, opts = {}) {
  const command = alignmentCommand(commandOrValue);
  if (!command) return target && typeof target === 'object' ? A.clone(target) : target;
  return setAlignment(target, { [command.property]: command.value }, opts);
}

/**
 * Find the alignment anchor of one line.
 *
 * Only top-level nodes are considered: an alignment anchor inside a template
 * slot does not take part, matching the classic editor's rule that alignment symbols in
 * template slots do not work.
 *
 * Returns `{ index, kind, value }` or null when the line has no anchor.
 */
export function findLineAnchor(line, align) {
  if (!Array.isArray(line)) return null;
  if (align === LINES_ALIGN.AT_RELATION) {
    for (let i = 0; i < line.length; i++) {
      const node = line[i];
      if (!node || node.type !== 'char') continue;
      if (node.props?.alignMark) continue;
      const value = node.value ?? '';
      const role = node.role || A.classifyRole(value);
      if (role === 'relation' || RELATION_VALUES.has(value)) {
        return { index: i, kind: 'relation', value };
      }
    }
    return null;
  }
  if (align === LINES_ALIGN.AT_DECIMAL) {
    for (let i = 0; i < line.length; i++) {
      const node = line[i];
      if (!node || node.type !== 'char') continue;
      if (node.props?.alignMark) continue;
      const value = node.value ?? '';
      if (value === '.' && (node.role !== 'text')) {
        return { index: i, kind: 'decimal', value };
      }
    }
    return null;
  }
  return null;
}

/**
 * Horizontal offsets that align already-laid-out lines.
 *
 * widths:    width of each line box in layout units.
 * anchorXs:  for each line, the x offset of its anchor from the line's left
 *            edge, or null/undefined when the line has no anchor.
 * Returns { offsets, width } where `offsets[i]` is the x of line i inside the
 * block and `width` is the block width.
 *
 * For `at=` and `at.`, lines with an anchor are shifted so every anchor sits
 * at the same column (the rightmost anchor column among the lines); lines
 * without an anchor stay at the left edge.
 */
export function horizontalOffsets(widths, align, anchorXs = []) {
  const list = (widths || []).map(w => (Number.isFinite(w) ? Math.max(0, w) : 0));
  const n = list.length;
  if (!n) return { offsets: [], width: 0 };
  const widest = Math.max(...list);
  if (align === LINES_ALIGN.CENTER) {
    return { offsets: list.map(w => (widest - w) / 2), width: widest };
  }
  if (align === LINES_ALIGN.RIGHT) {
    return { offsets: list.map(w => widest - w), width: widest };
  }
  if (align === LINES_ALIGN.AT_RELATION || align === LINES_ALIGN.AT_DECIMAL) {
    const anchors = list.map((_, i) => {
      const a = anchorXs?.[i];
      return Number.isFinite(a) ? a : null;
    });
    const column = anchors.reduce((m, a) => (a != null && a > m ? a : m), 0);
    const offsets = list.map((_, i) => (anchors[i] != null ? column - anchors[i] : 0));
    const width = list.reduce((m, w, i) => Math.max(m, offsets[i] + w), 0);
    return { offsets, width };
  }
  return { offsets: list.map(() => 0), width: widest };
}

/**
 * Vertical placement of stacked lines around a containing baseline.
 *
 * baselines: baseline of each line measured from the top line's baseline
 *            (0 for the top line, growing downward).
 * heights:   height above the baseline of each line box.
 * depths:    depth below the baseline of each line box.
 * valign:    'top' | 'center' | 'bottom'.
 *
 * Returns { offsets, h, d } where `offsets[i]` is the new baseline position of
 * line i relative to the containing baseline (y = 0), `h` the block height
 * above that baseline and `d` its depth below it.
 */
export function verticalExtent(baselines, heights, depths, valign) {
  const n = (baselines || []).length;
  if (!n) return { offsets: [], h: 0, d: 0 };
  const bs = baselines.map(v => (Number.isFinite(v) ? v : 0));
  const hs = bs.map((_, i) => (Number.isFinite(heights?.[i]) ? Math.max(0, heights[i]) : 0));
  const ds = bs.map((_, i) => (Number.isFinite(depths?.[i]) ? Math.max(0, depths[i]) : 0));
  let pivot;
  if (valign === LINES_VALIGN.BOTTOM) {
    pivot = bs[n - 1];
  } else if (valign === LINES_VALIGN.TOP) {
    pivot = bs[0];
  } else if (n % 2 === 1) {
    pivot = bs[(n - 1) / 2];
  } else {
    const top = Math.min(...bs.map((b, i) => b - hs[i]));
    const bottom = Math.max(...bs.map((b, i) => b + ds[i]));
    pivot = (top + bottom) / 2;
  }
  const offsets = bs.map(b => b - pivot);
  const h = Math.max(...offsets.map((b, i) => hs[i] - b));
  const d = Math.max(...offsets.map((b, i) => ds[i] + b));
  return { offsets, h, d };
}

/** Validate a `lines` node; returns the list of problems (empty when valid). */
export function validateLinesNode(node) {
  const errors = [];
  if (!node || typeof node !== 'object') return ['lines node must be an object'];
  if (node.type !== 'lines') errors.push('type must be "lines"');
  if (!Array.isArray(node.lines)) errors.push('lines must be an array');
  else if (!node.lines.length) errors.push('lines must contain at least one line');
  else node.lines.forEach((line, i) => {
    if (!Array.isArray(line)) errors.push(`line ${i} must be an array of nodes`);
  });
  if (node.align != null && !isAlignValue(node.align)) errors.push(`unknown align: ${node.align}`);
  if (node.valign != null && !isVAlignValue(node.valign)) errors.push(`unknown valign: ${node.valign}`);
  return errors;
}

export default {
  LINES_ALIGN,
  LINES_VALIGN,
  ALIGN_VALUES,
  VALIGN_VALUES,
  DEFAULT_LINES_ALIGN,
  DEFAULT_LINES_VALIGN,
  FORMAT_ALIGN_COMMANDS,
  isAlignValue,
  isVAlignValue,
  normalizeAlign,
  normalizeVAlign,
  alignmentCommand,
  linesNode,
  nodeAlignment,
  setLinesAlign,
  setLinesVAlign,
  setLinesAlignment,
  collectLinesNodes,
  setAlignment,
  alignLines,
  valignLines,
  applyFormatAlignment,
  findLineAnchor,
  horizontalOffsets,
  verticalExtent,
  validateLinesNode,
};
