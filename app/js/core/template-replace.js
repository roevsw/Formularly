/**
 * Replacing one template with another while keeping what was typed in it.
 *
 * Selecting a template (with its contents, nothing next to it) and Ctrl+clicking
 * a template choice on the toolbar replaces the old template with the chosen
 * one; the contents of the old boxes move into the matching boxes of the new
 * template. Matching is per family: limits and body of a large operator,
 * numerator and denominator of a fraction, the contents of a fence, the cells of
 * a matrix, the radicand and index of a root, the base and scripts of a script
 * node, the base (and label) of an accent or bar.
 */
import * as A from './ast.js';

const FRAC_LIKE = new Set(['frac', 'mixed', 'binom', 'longdiv']);
const DECORATIONS = new Set(['accent', 'overunder', 'strike', 'box']);

/** The template name of a node, for both `template` nodes and bare structure nodes. */
export function templateKind(node) {
  if (!node || typeof node !== 'object') return null;
  if (node.type === 'template') return node.template || null;
  if (['matrix', 'pile', 'lines', 'box', 'strike', 'accent', 'overunder', 'fence', 'arrow'].includes(node.type)) {
    return node.type;
  }
  return null;
}

function familyOf(kind) {
  if (kind === 'nary') return 'nary';
  if (FRAC_LIKE.has(kind)) return 'frac';
  if (kind === 'fence' || kind === 'cases') return 'fence';
  if (kind === 'matrix') return 'matrix';
  if (kind === 'pile' || kind === 'lines') return 'pile';
  if (kind === 'root') return 'root';
  if (kind === 'scripts') return 'scripts';
  if (kind === 'arrow') return 'arrow';
  if (DECORATIONS.has(kind)) return 'decor';
  return 'generic';
}

/** True when `node` is a template-like structure whose contents can be remapped. */
export function canReplaceTemplate(node) {
  if (!node || typeof node !== 'object') return false;
  if (node.type === 'matrix') return Array.isArray(node.rows);
  if (node.type === 'pile' || node.type === 'lines') return Array.isArray(node.rows) || Array.isArray(node.lines);
  return Array.isArray(node.slots);
}

function makeTarget(specOrNode) {
  if (specOrNode && typeof specOrNode === 'object' && specOrNode.type) {
    return A.normalizeNode(A.clone(specOrNode));
  }
  return A.createTemplateFromSpec(specOrNode);
}

function copyInto(target, index, nodes) {
  if (!nodes || !nodes.length || !Array.isArray(target.slots?.[index])) return;
  target.slots[index] = A.clone(nodes);
}

// -- large operators (integrals, sums, products, set operators) --------------
function mapNary(oldNode, target) {
  const p = { ...(target.props || {}) };
  copyInto(target, 0, oldNode.slots?.[0]);
  for (const [index, flag] of [[1, 'hasSub'], [2, 'hasSup']]) {
    const src = oldNode.slots?.[index] || [];
    if (!src.length) continue;
    copyInto(target, index, src);
    // A chosen template without that limit box still keeps the typed limit.
    if (p[flag] !== true) p[flag] = true;
  }
  for (const index of [3, 4]) copyInto(target, index, oldNode.slots?.[index]);
  target.props = p;
}

// -- fractions and fraction-like templates ----------------------------------
function nestedFrac(node) {
  const s1 = node.slots?.[1] || [];
  if (s1.length === 1 && s1[0] && s1[0].type === 'template' && s1[0].template === 'frac'
    && Array.isArray(s1[0].slots) && s1[0].slots.length >= 2) {
    return s1[0];
  }
  return null;
}

function fracParts(node) {
  const num = node.slots?.[0] || [];
  const den = node.slots?.[1] || [];
  const inner = node.props?.continued ? nestedFrac(node) : null;
  if (inner) return [num, inner.slots[1] || []];
  return [num, den];
}

function mapFrac(oldNode, target, oldKind, newKind) {
  if (oldKind === 'mixed' && newKind === 'mixed') {
    return mapGeneric(oldNode, target);
  }
  if (newKind === 'mixed') {
    // Mixed number boxes: whole, numerator, denominator.
    if (oldKind === 'mixed') return mapGeneric(oldNode, target);
    const [num, den] = fracParts(oldNode);
    copyInto(target, 1, num);
    copyInto(target, 2, den);
    return;
  }
  if (oldKind === 'mixed') {
    const whole = oldNode.slots?.[0] || [];
    const num = oldNode.slots?.[1] || [];
    const den = oldNode.slots?.[2] || [];
    if (whole.length) target.slots[0] = [...A.clone(whole), A.space('thin'), ...A.clone(num)];
    else copyInto(target, 0, num);
    copyInto(target, 1, den);
    return;
  }
  if (oldKind === 'frac' && newKind === 'frac') {
    const [num, den] = fracParts(oldNode);
    const targetInner = nestedFrac(target);
    if (targetInner) {
      // Continued fraction: a_0 + 1/(...); keep the entered denominator at the bottom.
      copyInto(target, 0, num);
      copyInto(targetInner, 1, den);
    } else {
      copyInto(target, 0, num);
      copyInto(target, 1, den);
    }
    return;
  }
  return mapGeneric(oldNode, target);
}

// -- fences and cases --------------------------------------------------------
function flattenSlots(node, separator = null) {
  const out = [];
  (node.slots || []).forEach((slot, i) => {
    if (i > 0 && separator) out.push(A.clone(separator));
    out.push(...A.clone(slot || []));
  });
  return out;
}

function mapFence(oldNode, target) {
  const oldSlots = oldNode.slots || [];
  const newCount = target.slots?.length || 0;
  if (!newCount) return target;
  if (oldSlots.length <= newCount) {
    oldSlots.forEach((slot, i) => copyInto(target, i, slot));
    return target;
  }
  for (let i = 0; i < newCount - 1; i++) copyInto(target, i, oldSlots[i]);
  const rest = oldSlots.slice(newCount - 1);
  const sep = oldNode.props?.middle
    ? A.char(oldNode.props.middle, 'symbol')
    : A.space('thin');
  const joined = [];
  rest.forEach((slot, i) => {
    if (i > 0) joined.push(A.clone(sep));
    joined.push(...A.clone(slot || []));
  });
  copyInto(target, newCount - 1, joined);
  return target;
}

// -- base decorations: accents, bars, boxes, strikes ------------------------
function mapDecor(oldNode, target) {
  copyInto(target, 0, oldNode.slots?.[0]);
  const annotation = oldNode.slots?.[1] || [];
  if (!annotation.length) return target;
  if (target.slots?.length > 1) {
    copyInto(target, 1, annotation);
  } else {
    // The chosen decoration offers no second box (for example an overbrace
    // without a label): keep the typed label by giving it its box again.
    target.slots.push(A.clone(annotation));
    if (target.props?.hasLabel === false) delete target.props.hasLabel;
  }
  return target;
}

// -- arrows ------------------------------------------------------------------
function mapArrow(oldNode, target) {
  const p = { ...(target.props || {}) };
  for (const [index, flag] of [[0, 'hasAbove'], [1, 'hasBelow']]) {
    const src = oldNode.slots?.[index] || [];
    if (!src.length) continue;
    copyInto(target, index, src);
    if (p[flag] === false || p[flag] === undefined) p[flag] = true;
  }
  target.props = p;
  return target;
}

// -- roots -------------------------------------------------------------------
function mapRoot(oldNode, target) {
  copyInto(target, 0, oldNode.slots?.[0]);
  if ((target.slots?.length || 0) > 1) {
    const index = oldNode.slots?.[1] || [];
    // A chosen cube root carries its 3 only when no typed index replaces it.
    if (index.length) copyInto(target, 1, index);
  }
  return target;
}

// -- scripts (sub/superscripts, pre-scripts, tensors) -----------------------
function scriptParts(node) {
  const slots = node.slots || [];
  const tensor = !!node.props?.tensor || slots.length >= 5;
  if (tensor) {
    return {
      tensor: true,
      pre: true,
      base: slots[0] || [],
      preSub: slots[1] || [],
      preSup: slots[2] || [],
      postSub: slots[3] || [],
      postSup: slots[4] || [],
    };
  }
  return {
    tensor: false,
    pre: !!node.props?.pre,
    base: slots[0] || [],
    sub: slots[1] || [],
    sup: slots[2] || [],
  };
}

function mapScripts(oldNode, target) {
  const p = { ...(target.props || {}) };
  const old = scriptParts(oldNode);
  const targetTensor = !!p.tensor || (target.slots?.length || 0) >= 5;
  if (targetTensor) {
    if (!Array.isArray(target.slots) || target.slots.length < 5) {
      target.slots = [target.slots?.[0] || [], [], [], [], []];
    }
    copyInto(target, 0, old.base);
    if (old.tensor) {
      copyInto(target, 1, old.preSub);
      copyInto(target, 2, old.preSup);
      copyInto(target, 3, old.postSub);
      copyInto(target, 4, old.postSup);
    } else if (old.pre) {
      copyInto(target, 1, old.sub);
      copyInto(target, 2, old.sup);
    } else {
      copyInto(target, 3, old.sub);
      copyInto(target, 4, old.sup);
    }
    target.props = p;
    return target;
  }
  if (!Array.isArray(target.slots)) target.slots = [[], [], []];
  while (target.slots.length < 3) target.slots.push([]);
  copyInto(target, 0, old.base);
  let sub = [];
  let sup = [];
  if (old.tensor) {
    sub = old.postSub.length ? old.postSub : old.preSub;
    sup = old.postSup.length ? old.postSup : old.preSup;
  } else {
    sub = old.sub;
    sup = old.sup;
  }
  if (sub.length) {
    copyInto(target, 1, sub);
    if (p.hasSub !== true) p.hasSub = true;
  }
  if (sup.length) {
    copyInto(target, 2, sup);
    if (p.hasSup !== true) p.hasSup = true;
  }
  if (oldNode.props?.noBase && !(target.slots[0] || []).length) p.noBase = true;
  target.props = p;
  return target;
}

// -- matrices and piles ------------------------------------------------------
function mapMatrix(oldNode, target) {
  const oldRows = oldNode.rows || [];
  const newRows = target.rows || [];
  let maxRows = newRows.length;
  let maxCols = Math.max(0, ...newRows.map(row => (row.cells || []).length));
  oldRows.forEach((row, r) => {
    (row.cells || []).forEach((cell, c) => {
      if (cell && cell.length && (r >= maxRows || c >= maxCols)) {
        maxRows = Math.max(maxRows, r + 1);
        maxCols = Math.max(maxCols, c + 1);
      }
    });
  });
  // Do not drop typed cells that fall outside the chosen grid: grow it to fit.
  while (target.rows.length < maxRows) target.rows.push({ cells: Array.from({ length: maxCols }, () => []) });
  for (const row of target.rows) {
    while ((row.cells || []).length < maxCols) row.cells.push([]);
  }
  oldRows.forEach((row, r) => {
    (row.cells || []).forEach((cell, c) => {
      if (!cell || !cell.length) return;
      const dest = target.rows[r]?.cells?.[c];
      if (dest) target.rows[r].cells[c] = A.clone(cell);
    });
  });
  if (target.props) {
    target.props.rows = target.rows.length;
    target.props.cols = target.rows[0]?.cells?.length || 0;
  }
  return target;
}

function mapPile(oldNode, target) {
  const oldRows = oldNode.rows || [];
  let maxRows = target.rows.length;
  oldRows.forEach((row, r) => {
    if (row && row.length && r >= maxRows) maxRows = r + 1;
  });
  while (target.rows.length < maxRows) target.rows.push([]);
  oldRows.forEach((row, r) => {
    if (row && row.length) target.rows[r] = A.clone(row);
  });
  if (target.props) target.props.rows = target.rows.length;
  return target;
}

function flattenContent(node) {
  if (Array.isArray(node.slots)) return flattenSlots(node, null);
  if (Array.isArray(node.rows)) {
    const out = [];
    for (const row of node.rows) {
      if (Array.isArray(row)) out.push(...A.clone(row));
      else if (row && Array.isArray(row.cells)) for (const cell of row.cells) out.push(...A.clone(cell || []));
    }
    return out;
  }
  if (Array.isArray(node.lines)) return node.lines.flatMap(line => A.clone(line || []));
  return [];
}

// -- everything else: matching slot order -----------------------------------
function mapGeneric(oldNode, target) {
  if (target.type === 'matrix') {
    const content = flattenContent(oldNode);
    if (content.length && target.rows?.[0]?.cells?.[0]) target.rows[0].cells[0] = content;
    return target;
  }
  if (target.type === 'pile' && Array.isArray(target.rows)) {
    const content = flattenContent(oldNode);
    if (content.length && Array.isArray(target.rows[0])) target.rows[0] = content;
    return target;
  }
  if (Array.isArray(target.slots)) {
    const oldSlots = oldNode.slots || [];
    const count = target.slots.length;
    for (let i = 0; i < count; i++) copyInto(target, i, oldSlots[i]);
    if (oldSlots.length > count && count > 0) {
      const extra = [];
      for (let i = count; i < oldSlots.length; i++) extra.push(...A.clone(oldSlots[i] || []));
      if (extra.length) target.slots[count - 1] = [...target.slots[count - 1], ...extra];
    }
    return target;
  }
  return target;
}

/**
 * Build the replacement for `oldNode` from a template spec (or an AST node).
 * Returns the new node with the old contents in the matching boxes, or null
 * when `oldNode` is not a template-like structure.
 */
export function replaceTemplateNode(oldNode, specOrNode, opts = {}) {
  if (!canReplaceTemplate(oldNode)) return null;
  const target = makeTarget(specOrNode);
  if (!canReplaceTemplate(target)) return null;
  const oldKind = templateKind(oldNode);
  const newKind = templateKind(target);
  const oldFamily = familyOf(oldKind);
  const newFamily = familyOf(newKind);
  if (oldFamily === 'nary' && newFamily === 'nary') mapNary(oldNode, target);
  else if (oldFamily === 'frac' && newFamily === 'frac') mapFrac(oldNode, target, oldKind, newKind);
  else if (oldFamily === 'fence' && newFamily === 'fence') mapFence(oldNode, target);
  else if (oldFamily === 'decor' && newFamily === 'decor') mapDecor(oldNode, target);
  else if (oldFamily === 'arrow' && newFamily === 'arrow') mapArrow(oldNode, target);
  else if (oldFamily === 'root' && newFamily === 'root') mapRoot(oldNode, target);
  else if (oldFamily === 'scripts' && newFamily === 'scripts') mapScripts(oldNode, target);
  else if (oldFamily === 'matrix' && newFamily === 'matrix') mapMatrix(oldNode, target);
  else if (oldFamily === 'pile' && newFamily === 'pile') mapPile(oldNode, target);
  else mapGeneric(oldNode, target);
  if (oldNode.color && !target.color) target.color = oldNode.color;
  return target;
}

export default { replaceTemplateNode, canReplaceTemplate, templateKind };
