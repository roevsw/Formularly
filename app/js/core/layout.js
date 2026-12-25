/**
 * TeX-inspired math layout engine.
 * Units are em at the root font size; the baseline is y = 0, y grows downward.
 * Every Box carries vector ops plus caret/container hit geometry for the editor.
 */
import * as A from './ast.js';
import { styledChar } from './styled.js';
import { sizeFactor, sizePercent, prefNumber } from './format-core.js';
import { DEFAULT_EQP, spacingNumber, spacingPref } from './preferences.js';
import { charWidth, textWidth, mathConstant, fontMetrics, charInk, charItalicCorrection } from './metrics.js';
import { parseElectronConfig, lewisStructure } from './chemistry.js';
import { parseSmiles, parseSmilesReaction, isSmilesReaction, splitResonanceSmiles, findAromaticRings } from './smiles.js';
import { findLineAnchor, horizontalOffsets, verticalExtent } from './lines-align.js';

const MU = 1 / 18;
const SPACING = {
  ord: { ord: 0, op: 3, bin: 4, rel: 5, open: 1.5, close: 0, punct: 0, inner: 3 },
  op: { ord: 3, op: 3, bin: 4, rel: 5, open: 0, close: 0, punct: 0, inner: 3 },
  bin: { ord: 4, op: 4, bin: 0, rel: 0, open: 4, close: 0, punct: 0, inner: 4 },
  rel: { ord: 5, op: 5, bin: 0, rel: 0, open: 5, close: 0, punct: 0, inner: 5 },
  open: { ord: 1.5, op: 0, bin: 0, rel: 0, open: 0, close: 0, punct: 0, inner: 0.5 },
  close: { ord: 0, op: 3, bin: 4, rel: 5, open: 0, close: 0, punct: 0, inner: 3 },
  punct: { ord: 3, op: 3, bin: 4, rel: 5, open: 3, close: 3, punct: 3, inner: 3 },
  inner: { ord: 3, op: 3, bin: 4, rel: 5, open: 3, close: 0, punct: 0, inner: 3 },
  space: { ord: 0, op: 0, bin: 0, rel: 0, open: 0, close: 0, punct: 0, inner: 0 },
};
const EMPTY_W = 0.42;

// Script sizes follow the classic book look: scripts 58 % of the base,
// scripts of scripts 42 % (the classic editor's Size > Define factory values).
export const STYLE_SCALE = { D: 1, T: 1, S: 0.58, SS: 0.42 };
export function styleSize(level, rootSize = 1, sizes = null) {
  const prefs = sizes ? { sizes } : null;
  let scale = 1;
  if (level === 'S') scale = sizePercent('sub', prefs) / 100;
  else if (level === 'SS') scale = sizePercent('subsub', prefs) / 100;
  return scale * rootSize;
}
function spacingOf(ctx, key) { return spacingPref(ctx.spacing, key); }
function spacingScale(ctx, key, factory) {
  const value = spacingOf(ctx, key);
  return Number.isFinite(value) && value >= 0 ? value / factory : 1;
}
function symbolSizeScale(ctx) {
  const pct = sizePercent('symbol', ctx.sizes ? { sizes: ctx.sizes } : null);
  return Number.isFinite(pct) && pct > 0 ? pct / 150 : 1;
}
function subSymbolSizeScale(ctx) {
  const pct = sizePercent('subsymbol', ctx.sizes ? { sizes: ctx.sizes } : null);
  return Number.isFinite(pct) && pct > 0 ? pct / 100 : 1;
}
function nextLevel(level, count = 1) {
  let l = level;
  for (let i = 0; i < count; i++) l = l === 'D' || l === 'T' ? 'S' : 'SS';
  return l;
}
function fracLevel(level) {
  if (level === 'D') return 'T';
  if (level === 'T') return 'S';
  return level;
}

function box(w = 0, h = 0, d = 0, ops = [], hits = [], containers = []) {
  return { w: Math.max(0, w), h, d, ops, hits, containers };
}

function shiftOp(op, dx, dy) {
  const out = { ...op };
  if (out.t === 'vline') {
    out.x = (out.x || 0) + dx; out.y0 = (out.y0 || 0) + dy; out.y1 = (out.y1 || 0) + dy;
    return out;
  }
  if (out.t === 'hline') {
    out.x0 = (out.x0 || 0) + dx; out.x1 = (out.x1 || 0) + dx; out.y = (out.y || 0) + dy;
    return out;
  }
  if (out.t === 'path' || out.t === 'group') {
    out.x = (out.x || 0) + dx; out.y = (out.y || 0) + dy;
    return out;
  }
  if (out.x != null) out.x = out.x + dx;
  if (out.y != null) out.y = out.y + dy;
  if (out.points) out.points = out.points.map(([x, y]) => [x + dx, y + dy]);
  return out;
}

/** Translate a box (ops + hit geometry) into a new box. */
export function shiftBox(b, dx, dy) {
  const out = box(b.w, b.h, b.d,
    b.ops.map(o => shiftOp(o, dx, dy)),
    b.hits.map(h => ({ ...h, x: h.x + dx, yTop: h.yTop + dy, yBottom: h.yBottom + dy })),
    b.containers.map(c => ({ ...c, x: c.x + dx, y: c.y + dy, hits: undefined })));
  return out;
}

/** Shift a laid-out pile, matrix or fence when its vertical alignment is not the baseline. */
function applyVerticalAlign(node, ctx, out) {
  // A matrix sits centred on the maths axis unless Format > Matrix chose
  // top or bottom (as in the classic editor and TeX); before, its first row sat on the
  // baseline and the other rows hung below the line.
  const where = node?.props?.vAlign || (node?.type === 'matrix' ? 'center' : undefined);
  if (!where || where === 'baseline') return out;
  const size = ctx.size;
  const h = out.h, d = out.d;
  let dy = 0;
  if (where === 'top') dy = h - 0.72 * size;
  else if (where === 'bottom') dy = -d;
  else if (where === 'center' || where === 'group') dy = -(mathConstant('AxisHeight', 0.258) * size) - (d - h) / 2;
  if (!dy) return out;
  const shifted = shiftBox(out, 0, dy);
  return box(out.w, Math.max(0, h - dy), Math.max(0, d + dy), shifted.ops, shifted.hits, shifted.containers);
}

function combine(parts, opts = {}) {
  // parts: [{box, dx, dy}] or boxes at origin
  let w = 0, h = -Infinity, d = -Infinity;
  const ops = [], hits = [], containers = [];
  for (const p of parts) {
    const b = p.box || p;
    const dx = p.dx || 0, dy = p.dy || 0;
    const sb = (dx || dy) ? shiftBox(b, dx, dy) : b;
    ops.push(...sb.ops);
    hits.push(...sb.hits);
    containers.push(...sb.containers);
    w = Math.max(w, dx + b.w);
    h = Math.max(h, b.h - dy);
    d = Math.max(d, b.d + dy);
  }
  if (h === -Infinity) h = 0;
  if (d === -Infinity) d = 0;
  return box(w, h, d, ops, hits, containers);
}

function baseCtx(doc, opts = {}) {
  let level = opts.level;
  let inline = false;
  if (!level) {
    const kind = opts.kind || (typeof opts.style === 'string' ? opts.style : null) || doc?.style;
    // The classic editor's Inline Equation keeps every size: fractions, big operators
    // and their limits look as in a display equation (measured in the classic editor).
    // An inline equation only keeps its own integral spacing values, no
    // automatic line breaks, and sits on the text line.
    inline = kind === 'inline';
    level = 'D';
  }
  if (!STYLE_SCALE[level]) level = 'D';
  return {
    level,
    inline,
    size: styleSize(level, opts.rootSize || 1, opts.sizes || null),
    rootSize: opts.rootSize || 1,
    display: level === 'D' && !inline,
    editing: opts.editing !== false,
    color: opts.color || null,
    maxWidth: opts.maxWidth || null,
    sizes: opts.sizes || null,
    spacing: opts.spacing || null,
    containersOut: [],
  };
}

function childCtx(ctx, level, extra = {}) {
  return { ...ctx, level, size: styleSize(level, ctx.rootSize || 1, ctx.sizes || null), ...extra };
}

function safeRole(node) { return node.role || A.classifyRole(node.value || ''); }

function charHeightDepth(ch, size, role) {
  if (/[0-9]/.test(ch)) return { h: 0.64 * size, d: 0.02 * size };
  if (/[gjpqy]/.test(ch) || /[βγζημξρφχψ]/u.test(ch)) return { h: 0.48 * size, d: 0.22 * size };
  if (/[A-Z]/.test(ch)) return { h: 0.68 * size, d: 0.02 * size };
  if (role === 'open' || role === 'close') return { h: 0.74 * size, d: 0.24 * size };
  if ('+=−-×÷·±∓≤≥≠≈≡∼≃≅∝<>'.includes(ch)) return { h: 0.56 * size, d: 0.06 * size };
  if (/[\u0370-\u03ff]/u.test(ch)) return { h: 0.48 * size, d: /[βγζημξρφχψ]/u.test(ch) ? 0.22 * size : 0.06 * size };
  if (['∑','∏','∐','∫','∬','∭','∮','∯','∰'].includes(ch)) return { h: 0.82 * size, d: 0.28 * size };
  if (/\p{Sm}|\p{So}/u.test(ch)) return { h: 0.66 * size, d: 0.08 * size };
  return { h: 0.66 * size, d: 0.14 * size };
}

function layoutChar(node, ctx) {
  const role = safeRole(node);
  let size = ctx.size * (node.size ? sizeFactor(node.size, { sizes: ctx.sizes }) : 1);
  if (role === 'symbol') {
    size *= symbolSizeScale(ctx);
    if (ctx.level === 'S' || ctx.level === 'SS') size *= subSymbolSizeScale(ctx);
  }
  if (node.props?.alignMark) return box(0.32 * size, 0, 0);
  const ch = node.value || '';
  if (!ch) return box(0, 0, 0);
  if (ch === ' ') return layoutSpace(A.space('custom', 0.25), ctx);
  const style = node.style || null;
  if (role !== 'text' && ARROW_CHAR_KINDS[ch]) {
    return layoutArrow({ type: 'arrow', props: { kind: ARROW_CHAR_KINDS[ch] }, slots: [[], []] }, ctx, [], 0);
  }
  const glyph = (ch === '-' && role !== 'text') ? '\u2212' : styledChar(ch, role, style);
  const widthScale = Math.max(0.02, 1 + spacingOf(ctx, 'CharWidth') / 100);
  const w = charWidth(glyph, ch) * size * widthScale;
  const { h, d } = charHeightDepth(ch, size, role);
  const color = node.color || ctx.color || null;
  const ops = [{ t: 'text', x: 0, y: 0, text: glyph, size, role, style, color, base: ch }];
  return box(w, h, d, ops);
}

function layoutText(node, ctx) {
  const size = ctx.size * (node.size ? sizeFactor(node.size, { sizes: ctx.sizes }) : 1);
  const role = node.role || 'text';
  const txt = node.text || '';
  if (!txt) return box(0, 0, 0);
  const widthScale = Math.max(0.02, 1 + spacingOf(ctx, 'CharWidth') / 100);
  const w = textWidth(txt) * size * widthScale;
  const color = node.color || ctx.color || null;
  const ops = [{ t: 'text', x: 0, y: 0, text: txt, size, role, color }];
  return box(w, 0.66 * size, 0.22 * size, ops);
}

const SPACE_EM = { thin: 3 / 18, medium: 4 / 18, thick: 5 / 18, quad: 1, negthin: -3 / 18 };
function layoutSpace(node, ctx) {
  const em = node.width === 'custom' ? (node.em ?? 0.25) : (SPACE_EM[node.width] ?? 0.1667);
  const w = em * ctx.size;
  if (node.width === 'negthin') return box(Math.max(0, w), 0, 0);
  return box(w, 0, 0);
}

function placeholderOps(x, y, w, h, ctx) {
  if (!ctx.editing) return [];
  return [{ t: 'placeholder', x, y, w: Math.max(w, 0.32 * ctx.size), h: Math.max(h, 0.5 * ctx.size), size: ctx.size }];
}

// ---------------------------------------------------------------------------
// Automatic line breaking (display equations)
// ---------------------------------------------------------------------------

/** Classes that give a natural break point: the operator starts the next line. */
const LINE_BREAK_BEFORE = new Set(['rel', 'bin', 'punct']);

// Multi-token symbols typed as ASCII (such as `<->` or `<=>`) must never be
// split across two lines: they are one operator as far as a reader is
// concerned.  Longest first so `<->` wins over `->`.
const MULTI_TOKEN_SEQUENCES = [
  '<<=>', '<=>>', '<==>', '<-->', '<=>', '<->', '<--', '-->',
  '->', '<-', '<=', '=>', '>=', '!=', '+-', '-+',
];
const MULTI_TOKEN_CHARS = new Set([...'<=>!+-−']);

function itemCharValue(item) {
  const n = item?.node;
  if (!n || n.type !== 'char') return null;
  const v = n.value;
  if (v === '−' || v === '-') return '-';
  return v;
}

/** Best multi-token sequence length starting at item index `at`, or 0. */
function multiTokenLength(items, at) {
  let raw = '';
  for (let k = at; k < items.length && raw.length < 4; k++) {
    const v = itemCharValue(items[k]);
    if (v == null || !MULTI_TOKEN_CHARS.has(v)) break;
    raw += v;
  }
  for (let len = raw.length; len >= 2; len--) {
    if (MULTI_TOKEN_SEQUENCES.includes(raw.slice(0, len))) return len;
  }
  return 0;
}

/** Partition items into single atoms or unbreakable multi-token symbols. */
function itemUnits(items) {
  const units = [];
  let i = 0;
  while (i < items.length) {
    const len = multiTokenLength(items, i);
    if (len > 1) {
      let w = 0;
      for (let k = 0; k < len; k++) {
        if (k > 0) w += items[i + k].gap;
        w += items[i + k].box.w;
      }
      units.push({ start: i, end: i + len, width: w, cls: items[i].cls, gap: items[i].gap });
      i += len;
    } else {
      units.push({ start: i, end: i + 1, width: items[i].box.w, cls: items[i].cls, gap: items[i].gap });
      i += 1;
    }
  }
  return units;
}

/** Greedy partition of measured items into lines no wider than maxWidth (em). */
function partitionLines(items, maxWidth) {
  const units = itemUnits(items);
  const lines = [];
  let startU = 0;
  while (startU < units.length) {
    let endU = startU;
    let width = 0;
    while (endU < units.length) {
      const add = (endU === startU ? 0 : units[endU].gap) + units[endU].width;
      if (endU > startU && width + add > maxWidth) break;
      width += add;
      endU += 1;
    }
    if (endU >= units.length) { lines.push({ start: units[startU].start, end: items.length }); break; }
    // The next unit overflowed: prefer the nearest relation, operator or
    // punctuation unit at or before it, never a unit inside a symbol sequence.
    let cutU = endU;
    for (let u = endU; u > startU; u--) {
      if (u < units.length && LINE_BREAK_BEFORE.has(units[u].cls)) { cutU = u; break; }
    }
    if (cutU <= startU) cutU = startU + 1; // a single unit wider than the line stands alone
    const lineStart = units[startU].start;
    const lineEnd = cutU < units.length ? units[cutU].start : items.length;
    lines.push({ start: lineStart, end: lineEnd });
    startU = cutU;
  }
  return lines;
}

/** Stack partitioned items on successive lines, keeping one caret hit per boundary. */
function layoutBrokenLines(items, lines, ctx, containerPath, size) {
  const lineGap = 0.34 * size * spacingScale(ctx, 'LineSpacing', 150);
  const measured = lines.map(line => {
    let x = 0, h = 0, d = 0;
    const xs = [];
    for (let k = line.start; k < line.end; k++) {
      if (k > line.start) x += items[k].gap;
      xs.push(x);
      x += items[k].box.w;
      h = Math.max(h, items[k].box.h);
      d = Math.max(d, items[k].box.d);
    }
    return { ...line, width: x, h, d, xs };
  });
  const blockW = measured.reduce((m, l) => Math.max(m, l.width), 0);
  let baseline = 0, top = 0, bottom = 0;
  measured.forEach((line, i) => {
    if (i > 0) baseline += measured[i - 1].d + lineGap + line.h;
    line.baseline = baseline;
    line.x0 = Math.max(0, (blockW - line.width) / 2);
    top = Math.max(top, line.h - baseline);
    bottom = Math.max(bottom, line.d + baseline);
  });
  const ops = [], hits = [], containers = [];
  const n = items.length;
  const itemX = new Array(n);
  const itemLine = new Array(n);
  measured.forEach((line, li) => {
    for (let k = line.start; k < line.end; k++) {
      const dx = line.x0 + line.xs[k - line.start];
      itemX[k] = dx;
      itemLine[k] = li;
      const sb = shiftBox(items[k].box, dx, line.baseline);
      ops.push(...sb.ops); hits.push(...sb.hits); containers.push(...sb.containers);
    }
  });
  // Boundary k sits before item k. A boundary that starts a new line belongs to that
  // line (so clicking the left edge of a continuation line lands before its first atom).
  const boundary = new Array(n + 1);
  for (let off = 0; off <= n; off++) {
    let li, bx, prevLi = 0, prevX = 0, nextLi = 0, nextX = 0;
    if (off === 0) {
      li = 0; bx = measured[0].x0;
    } else if (off === n) {
      li = itemLine[n - 1]; bx = itemX[n - 1] + items[n - 1].box.w;
    } else if (itemLine[off] !== itemLine[off - 1]) {
      li = itemLine[off]; bx = itemX[off];
    } else {
      li = itemLine[off]; bx = itemX[off] - items[off].gap;
    }
    if (off > 0) {
      prevLi = itemLine[off - 1];
      prevX = itemX[off - 1] + items[off - 1].box.w;
    } else { prevLi = li; prevX = bx; }
    if (off < n) {
      nextLi = itemLine[off];
      nextX = itemX[off];
    } else { nextLi = li; nextX = bx; }
    boundary[off] = { x: bx, line: li, prevLine: prevLi, prevX, nextLine: nextLi, nextX };
  }
  for (let off = 0; off <= n; off++) {
    const { x: bx, line: li, prevLine, prevX, nextLine, nextX } = boundary[off];
    const line = measured[li];
    hits.push({
      path: A.clone(containerPath), offset: off,
      x: bx, yTop: line.baseline - line.h, yBottom: line.baseline + line.d,
      left: off > 0 ? boundary[off - 1].x : bx - 0.15 * size,
      right: off < n ? boundary[off + 1].x : bx + 0.15 * size,
      line: li, prevLine, prevX, nextLine, nextX, empty: false,
    });
  }
  containers.push({
    path: A.clone(containerPath), x: 0, y: -top, w: Math.max(blockW, EMPTY_W * size), h: top, d: bottom,
    empty: false, count: n, lines: measured.length,
  });
  const out = box(blockW, top, bottom, ops, hits, containers);
  out.lineCount = measured.length;
  return out;
}

/** Layout a sequence of sibling nodes in one editable container. */
function lastAtomClass(nodes) {
  for (let i = (nodes || []).length - 1; i >= 0; i--) {
    const n = nodes[i];
    if (!n || n.type === 'space') continue;
    return followingClass(n, A.atomClass(n));
  }
  return null;
}

/** Class of the atom a node leaves as its right neighbour for spacing. */
function followingClass(node, cls) {
  if (node?.type === 'template' && node.template === 'nary') {
    return lastAtomClass(node.slots?.[0]) ?? 'op';
  }
  if (node?.type === 'template' && node.template === 'style') {
    return lastAtomClass(node.slots?.[0]) ?? 'ord';
  }
  return cls;
}

/** Horizontal ink extent of a box that holds one glyph, or null. */
function singleGlyphInk(b) {
  if (!b || b.ops.length !== 1) return null;
  const op = b.ops[0];
  if (op.t !== 'text') return null;
  const chars = [...String(op.text ?? '')];
  if (chars.length !== 1) return null;
  const size = op.size || 1, sx = op.sx ?? 1;
  const ink = charInk(chars[0]);
  const x = op.x || 0;
  return { left: x + ink.left * size * sx, right: x + ink.right * size * sx };
}

function layoutSequence(nodes, ctx, containerPath = []) {
  const size = ctx.size;
  const items = [];
  let prevClass = null;
  let x = 0;
  const boundaries = [0];
  // Determine effective classes (unary +/- becomes ordinary)
  for (let i = 0; i < (nodes || []).length; i++) {
    const node = nodes[i];
    let cls = A.atomClass(node);
    if (cls === 'bin' && (prevClass == null || ['bin', 'rel', 'open', 'punct', 'op'].includes(prevClass))) cls = 'ord';
    if (cls === 'bin' && i === (nodes || []).length - 1) cls = 'ord';
    let b = layoutNode(node, ctx, i, containerPath);
    if (node?.nudge && (node.nudge.dx || node.nudge.dy)) {
      // Nudges are kept in the equation's own em (not the part's smaller em),
      // so one press moves a script or limit as far as a full-size letter.
      b = shiftBox(b, Number(node.nudge.dx) || 0, Number(node.nudge.dy) || 0);
    }
    let gap = 0;
    const suppressSpacing = ctx.level === 'S' || ctx.level === 'SS';
    if (!suppressSpacing && prevClass && !['space'].includes(cls) && !['space'].includes(prevClass)) {
      const mu = SPACING[prevClass]?.[cls] ?? 0;
      const aroundOperator = ['op', 'bin', 'rel'].includes(prevClass) || ['op', 'bin', 'rel'].includes(cls);
      const spacingFactor = aroundOperator
        ? spacingScale(ctx, 'OperSpacing', 100)
        : spacingScale(ctx, 'NonOperSpacing', 100);
      gap = mu * MU * size * spacingFactor;
      // Plain parentheses: space from the glyph ink, not from the advance
      // side bearings, so the two sides of a fence look equally open.
      const prevItem = items[items.length - 1];
      if (prevItem && ((prevClass === 'open' && cls === 'ord') || (prevClass === 'ord' && cls === 'close'))) {
        const a = singleGlyphInk(prevItem.box), c = singleGlyphInk(b);
        if (a && c) {
          const clearance = 0.10 * size * spacingScale(ctx, 'MinGap', 8);
          gap = Math.max(0, clearance - c.left - (prevItem.box.w - a.right));
        }
      }
    } else if (cls === 'space') {
      gap = 0;
    }
    items.push({ node, box: b, cls, gap, index: i });
    prevClass = followingClass(node, cls);
  }
  // Multi-token symbols are typeset as one operator: no gaps inside, and the
  // line breaker keeps their characters together.
  for (let i = 0; i < items.length;) {
    const len = multiTokenLength(items, i);
    if (len > 1) {
      for (let k = 1; k < len; k++) items[i + k].gap = 0;
      i += len;
    } else {
      i += 1;
    }
  }
  // Long display equations break automatically at top-level operators when a width is given.
  if (ctx.breakLines && containerPath.length === 0 && ctx.maxWidth && items.length > 1) {
    const lines = partitionLines(items, ctx.maxWidth);
    if (lines.length > 1) return layoutBrokenLines(items, lines, ctx, containerPath, size);
  }
  let maxH = 0, maxD = 0;
  const ops = [], hits = [], containers = [];
  const itemPositions = [];
  for (const it of items) {
    x += it.gap;
    itemPositions.push(x);
    const sb = shiftBox(it.box, x, 0);
    ops.push(...sb.ops); hits.push(...sb.hits); containers.push(...sb.containers);
    x += it.box.w;
    boundaries.push(x);
    maxH = Math.max(maxH, it.box.h);
    maxD = Math.max(maxD, it.box.d);
  }
  const empty = items.length === 0;
  const totalW = x;
  const h = empty ? 0.5 * size : maxH;
  const d = empty ? 0.16 * size : maxD;
  if (empty) {
    ops.push(...placeholderOps(0, -0.4 * size, EMPTY_W * size, 0.52 * size, ctx));
  }
  // Hit geometry for every cursor boundary in this container.
  for (let off = 0; off <= items.length; off++) {
    const bx = boundaries[off] ?? x;
    hits.push({
      path: A.clone(containerPath), offset: off,
      x: bx, yTop: -h, yBottom: d,
      left: off > 0 ? boundaries[off - 1] : bx - 0.15 * size,
      right: off < items.length ? boundaries[off + 1] : bx + 0.15 * size,
      empty,
    });
  }
  containers.push({
    path: A.clone(containerPath), x: 0, y: -h, w: Math.max(totalW, empty ? EMPTY_W * size : 0), h, d,
    empty, count: items.length,
  });
  const outBox = box(totalW, h, d, ops, hits, containers);
  outBox.itemPositions = itemPositions;
  return outBox;
}

function singleCharInk(nodes, ctx) {
  const arr = nodes || [];
  if (arr.length !== 1) return null;
  const n = arr[0];
  if (!n || n.type !== 'char' || n.props?.alignMark) return null;
  const ch = n.value || '';
  if (!ch || ch === ' ') return null;
  const role = n.role || A.classifyRole(ch);
  const glyph = (ch === '-' && role !== 'text') ? '\u2212' : styledChar(ch, role, n.style || null);
  return { ink: charInk(glyph, ch), italic: charItalicCorrection(glyph, ch) };
}

function layoutScripts(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const s = node.slots || [];
  // A script inserted with nothing before it has no base box: only the
  // script boxes are drawn, as in the classic editor.
  const noBase = !!p.noBase && !p.tensor && (s[0] || []).length === 0;
  const baseBox = noBase ? box(0, 0, 0) : layoutSequence(s[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const scriptCtx = childCtx(ctx, nextLevel(ctx.level));
  const size = ctx.size;
  const scriptSize = scriptCtx.size;
  const chemScript = [0, 1, 2].some(i => (s[i] || []).some(n => n?.role === 'chem'));
  const isTensor = p.tensor || (p.pre && s.length >= 5);
  let preSub = null, preSup = null, postSub = null, postSup = null;
  if (isTensor) {
    preSub = layoutSequence(s[1] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 1 }]);
    preSup = layoutSequence(s[2] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 2 }]);
    postSub = layoutSequence(s[3] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 3 }]);
    postSup = layoutSequence(s[4] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 4 }]);
  } else {
    postSub = layoutSequence(s[1] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 1 }]);
    postSup = layoutSequence(s[2] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 2 }]);
    if (p.pre) {
      preSub = postSub; preSup = postSup; postSub = null; postSup = null;
    }
  }
  // While editing, a script slot the node has is shown even when empty: its
  // placeholder box tells the user where the next character goes, and it
  // gives the cursor a place (otherwise the caret is drawn before the base).
  const editingSlot = flag => !!ctx.editing && (isTensor || !!flag);
  const hasSub = !!postSub && ((s[isTensor ? 3 : 1] || []).length > 0 || (!p.pre && editingSlot(p.hasSub)));
  const hasSup = !!postSup && ((s[isTensor ? 4 : 2] || []).length > 0 || (!p.pre && editingSlot(p.hasSup)));
  const hasPreSub = !!preSub && ((isTensor ? s[1] : s[1]) || []).length > 0 || (!!preSub && editingSlot(p.hasSub));
  const hasPreSup = !!preSup && ((isTensor ? s[2] : s[2]) || []).length > 0 || (!!preSup && editingSlot(p.hasSup));

  // Vertical shifts: the placement keys give the minimum raise, base
  // clearance and gap, while the percentage preferences scale the whole shift.
  const scriptMinH = spacingOf(ctx, 'ScriptMinHeight');
  const scriptMinD = spacingOf(ctx, 'ScriptMinDepth');
  const scriptGap = spacingOf(ctx, 'ScriptGap');
  const supShift = Math.max(0.4 * size, scriptMinH * baseBox.h + scriptGap * 1.6 * size)
    * spacingScale(ctx, 'SuperscriptHeight', 45);
  const subShift = Math.max(scriptMinD * size, scriptMinD * baseBox.d + scriptGap * 3 * size)
    * spacingScale(ctx, 'SubscriptDepth', 25);
  // Ensure superscript and subscript don't collide. The gap preference also
  // widens or narrows the separation of every sup/sub pair symmetrically.
  const factoryGap = 0.12 * size;
  const minGap = spacingOf(ctx, 'ScriptLineGap') * size * spacingScale(ctx, 'SubSupGap', 8);
  const gapDelta = minGap - factoryGap;
  let effSupShift = supShift + gapDelta / 2;
  let effSubShift = subShift + gapDelta / 2;
  if (hasSup && hasSub) {
    const need = (postSup.d + postSub.h + minGap);
    if (effSupShift + effSubShift < need) {
      effSupShift = Math.max(effSupShift, need - effSubShift);
    }
  }
  const baseInk = singleCharInk(s[0] || [], ctx);
  const baseInkRight = baseInk ? baseInk.ink.right * size : baseBox.w;
  const baseInkLeft = baseInk ? baseInk.ink.left * size : 0;
  const baseItalic = baseInk ? baseInk.italic * size : 0;
  const parts = [];
  let x = 0;
  let h = baseBox.h, d = baseBox.d;
  // An empty script box is drawn as a placeholder while editing but has no
  // advance of its own: give it the placeholder's width, so empty scripts
  // before the base are drawn at all and nothing after a script overlaps it.
  const slotW = (b, nodes) => Math.max(b?.w || 0, (ctx.editing && !(nodes || []).length) ? EMPTY_W * scriptSize : 0);
  // Pre-scripts stand clear of the base's left ink overhang.
  const preSubW = preSub && hasPreSub ? slotW(preSub, s[1]) : 0;
  const preSupW = preSup && hasPreSup ? slotW(preSup, s[2]) : 0;
  const preW = Math.max(preSubW, preSupW);
  if (preW) {
    if (preSub && hasPreSub) { parts.push({ box: preSub, dx: preW - preSubW, dy: effSubShift }); d = Math.max(d, effSubShift + preSub.d); }
    if (preSup && hasPreSup) { parts.push({ box: preSup, dx: preW - preSupW, dy: -effSupShift }); h = Math.max(h, effSupShift + preSup.h); }
    x += preW + (noBase ? 0.04 * scriptSize : Math.max(0, spacingOf(ctx, 'ScriptSideGap')) * size + Math.max(0, -baseInkLeft) + 0.04 * scriptSize);
  }
  parts.push({ box: baseBox, dx: x, dy: 0 });
  // An empty base is drawn as a placeholder box while editing but has no
  // advance of its own; give it the box's width plus a small gap so the
  // script boxes stand beside it instead of on top of it.
  const emptyBaseW = (!noBase && !!ctx.editing && (s[0] || []).length === 0 && baseBox.w === 0)
    ? Math.max(EMPTY_W * size, 0.32 * size) + 0.08 * size : 0;
  const baseW = baseBox.w + emptyBaseW;
  x += baseW;
  // Scripts sit right against the base advance; italic correction and real ink
  // overhang (italic f, X, A, ...) push them out just enough to stay clear.
  const scriptBaseX = Math.max(baseW, baseInkRight);
  const postDx = x - baseW + scriptBaseX;
  const postSupDx = postDx + Math.max(0, baseItalic);
  const hasPost = (postSub && hasSub) || (postSup && hasSup);
  let postW = 0;
  if (hasPost) {
    postW = Math.max(postSub && hasSub ? slotW(postSub, s[isTensor ? 3 : 1]) : 0,
      postSup && hasSup ? slotW(postSup, s[isTensor ? 4 : 2]) : 0) + 0.02 * size;
    if (postSub && hasSub) { parts.push({ box: postSub, dx: postDx, dy: effSubShift }); d = Math.max(d, effSubShift + postSub.d); }
    if (postSup && hasSup) { parts.push({ box: postSup, dx: postSupDx, dy: -effSupShift }); h = Math.max(h, effSupShift + postSup.h); }
    x = postSupDx + postW;
  } else if (chemScript) {
    x += 0;
  }
  // Empty script placeholder boxes are already recorded by layoutSequence.
  const out = combine(parts);
  out.w = Math.max(out.w, x);
  return box(x, Math.max(h, out.h), Math.max(d, out.d), out.ops, out.hits, out.containers);
}

function layoutFrac(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const variant = p.variant || 'bar';
  const size = ctx.size;
  const childLevel = variant === 'piece' ? (ctx.level === 'D' ? 'T' : ctx.level) : fracLevel(ctx.level);
  const cctx = childCtx(ctx, childLevel, { subFrac: true });
  const num = layoutSequence(node.slots?.[0] || [], cctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const den = layoutSequence(node.slots?.[1] || [], cctx, [...parentPath, { nodeIndex, slot: 1 }]);
  if (variant === 'slash' || variant === 'beveled') {
    const slashSize = cctx.size;
    const numB = shiftBox(num, 0.08 * size, -0.42 * size);
    const denB = shiftBox(den, 0.05 * size, 0.34 * size);
    const w = Math.max(num.w + den.w + 0.32 * size, 0.55 * size);
    const slashOp = { t: 'path', d: `M ${0.12 * size} ${0.34 * size + den.d} L ${w - 0.1 * size} ${-0.42 * size - num.h}`, stroke: ctx.color || 'currentColor', width: (variant === 'beveled' ? 0.085 : 0.055) * size, linecap: 'round' };
    const parts = [...shiftBox(numB, 0, 0).ops, ...shiftBox(denB, w - den.w, 0).ops, slashOp];
    // Use combine to preserve hits/containers
    const nb = shiftBox(num, 0.08 * size, -0.42 * size);
    const db = shiftBox(den, w - den.w + 0.02 * size, 0.34 * size);
    const combined = combine([{ box: nb }, { box: db }, { box: box(0, 0, 0, [slashOp]) }]);
    const h = Math.max(nb.h + 0.42 * size, Math.abs(-0.42 * size) + 0.42 * size, 0.86 * size);
    const d = Math.max(db.d + 0.34 * size, 0.5 * size);
    return box(w, Math.max(combined.h, h), Math.max(combined.d, d), combined.ops, combined.hits, combined.containers);
  }
  const axis = mathConstant('AxisHeight', 0.258) * size;
  const nestedBar = ctx.subFrac || ctx.level === 'S' || ctx.level === 'SS'
    ? spacingScale(ctx, 'SubFractBarThick', 2.5) : 1;
  const barT = Math.max(0.035 * size, mathConstant('FractionRuleThickness', 0.055) * size * (variant === 'piece' ? 0.7 : 1))
    * spacingScale(ctx, 'FractBarThick', 5) * nestedBar;
  const baseGap = spacingOf(ctx, variant === 'piece' ? 'PieceFractionGap' : 'FractionGap') * size
    * spacingScale(ctx, 'FractGap', 8);
  const numGap = baseGap * spacingScale(ctx, 'NumerHeight', 35);
  const denGap = baseGap * spacingScale(ctx, 'DenomDepth', 100);
  const gap = Math.max(numGap, denGap);
  const pad = spacingOf(ctx, 'FractionPad') * size * spacingScale(ctx, 'FractBarOver', 8);
  // Space outside the bar (TeX's null delimiter space) so neighbouring fractions do not touch.
  const margin = 0.1 * size;
  const w = Math.max(num.w, den.w) + 2 * pad;
  const numBaseline = -(axis + barT / 2 + numGap + num.d);
  const denBaseline = -axis + barT / 2 + denGap + den.h;
  const nb = shiftBox(num, margin + (w - num.w) / 2, numBaseline);
  const db = shiftBox(den, margin + (w - den.w) / 2, denBaseline);
  const bar = { t: 'rule', x: margin, y: -axis - barT / 2, w, h: barT, color: ctx.color || 'currentColor' };
  const combined = combine([{ box: nb }, { box: db }, { box: box(0, 0, 0, [bar]) }]);
  const h = Math.max(-(numBaseline - num.h), axis + barT / 2 + gap * 0.5);
  const d = Math.max(denBaseline + den.d, -(axis) + barT / 2 + gap * 0.5);
  return box(w + 2 * margin, h, d, combined.ops, combined.hits, combined.containers);
}

function layoutBinom(node, ctx, parentPath, nodeIndex) {
  const size = ctx.size;
  const totalH = 0.95 * size, totalD = 0.32 * size;
  const innerCtx = childCtx(ctx, ctx.level === 'D' ? 'T' : ctx.level);
  const num = layoutSequence(node.slots?.[0] || [], innerCtx, [...parentPath, { nodeIndex, slot: 0 }]);
  const den = layoutSequence(node.slots?.[1] || [], innerCtx, [...parentPath, { nodeIndex, slot: 1 }]);
  const axis = mathConstant('AxisHeight', 0.258) * size;
  const gap = 0.1 * size;
  const contentW = Math.max(num.w, den.w) + 0.2 * size;
  const numY = -(axis + gap + num.d), denY = -axis + gap + den.h;
  const parts = [
    { box: layoutDelimiter('(', totalH, totalD, size, ctx), dx: 0, dy: 0 },
    { box: num, dx: 0.42 * size + (contentW - num.w) / 2, dy: numY },
    { box: den, dx: 0.42 * size + (contentW - den.w) / 2, dy: denY },
  ];
  const right = layoutDelimiter(')', totalH, totalD, size, ctx);
  const totalW = 0.78 * size + contentW + right.w;
  parts.push({ box: right, dx: totalW - right.w, dy: 0 });
  const c = combine(parts);
  return box(totalW, Math.max(c.h, totalH, -numY + num.h), Math.max(c.d, totalD, denY + den.d), c.ops, c.hits, c.containers);
}

function layoutRoot(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const size = ctx.size;
  const hasIndex = p.index || (node.slots?.length || 0) > 1;
  const radCtx = childCtx(ctx, ctx.level === 'D' ? 'T' : ctx.level);
  const body = layoutSequence(node.slots?.[0] || [], radCtx, [...parentPath, { nodeIndex, slot: 0 }]);
  const index = hasIndex ? layoutSequence(node.slots?.[1] || [], childCtx(ctx, nextLevel(ctx.level, 2)), [...parentPath, { nodeIndex, slot: 1 }]) : null;
  const stroke = Math.max(0.045 * size, mathConstant('RadicalRuleThickness', 0.055) * size)
    * spacingScale(ctx, 'RadStrokeThick', 5);
  const padTop = 0.14 * size * spacingScale(ctx, 'VertRadGap', 17), padBottom = 0.1 * size;
  const bodyH = body.h + padTop, bodyD = body.d + padBottom;
  const totalH = Math.max(bodyH, 0.72 * size);
  const totalD = Math.max(bodyD, 0.26 * size);
  const signW = 0.58 * size * spacingScale(ctx, 'RadWidth', 100);
  const radBodyGap = 0.04 * size * spacingScale(ctx, 'HorizRadGap', 8);
  const indexW = index ? Math.max(0, index.w * 0.9) : 0;
  const indexGap = spacingOf(ctx, 'RootIndexGap') * size;
  const x0 = indexW ? index.w - indexGap : 0;
  const left = x0;
  // radical path: check mark + diagonal + overbar
  const topY = -totalH, botY = totalD;
  const d = `M ${left + 0.04 * size} ${-0.34 * size} L ${left + 0.16 * size} ${-0.44 * size} L ${left + 0.34 * size} ${botY - 0.08 * size} L ${left + signW} ${topY} L ${left + signW + body.w + 0.12 * size} ${topY}`;
  const path = { t: 'path', d, stroke: ctx.color || 'currentColor', width: stroke, linecap: 'round', linejoin: 'round', fill: 'none' };
  const bodyX = left + signW + radBodyGap;
  const parts = [{ box: body, dx: bodyX, dy: 0 }, { box: box(0, 0, 0, [path]) }];
  if (index) {
    parts.push({
      box: index,
      dx: 0,
      dy: -spacingOf(ctx, 'RootIndexRaise') * size,
    });
  }
  const c = combine(parts);
  const w = bodyX + body.w + 0.14 * size;
  return box(w, Math.max(totalH, c.h), Math.max(totalD, c.d), c.ops, c.hits, c.containers);
}

function layoutDelimiter(ch, totalH, totalD, size, ctx, opts = {}) {
  if (!ch) return box(0, totalH, totalD);
  const natural = charHeightDepth(ch, size, ch === '(' || ch === ')' || ch === '[' || ch === ']' || ch === '{' || ch === '}' || ch === '|' || ch === '‖' ? 'open' : 'symbol');
  const glyph = styledChar(ch, 'open', null);
  const glyphW = charWidth(glyph, ch) * size;
  const target = Math.max(totalH + totalD, natural.h + natural.d);
  const sy = target / (natural.h + natural.d);
  const sx = opts.sx ?? 1;
  const w = glyphW * sx;
  const asc = natural.h, desc = natural.d;
  const yBaseline = -totalH + asc * sy;
  const ops = [{ t: 'text', x: 0, y: yBaseline, text: glyph, size, sx, sy, role: 'open', color: ctx.color || null }];
  return box(w, totalH, totalD, ops);
}

function layoutFence(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const size = ctx.size;
  const slots = node.slots && node.slots.length ? node.slots : [[]];
  const segs = slots.map((slot, i) => layoutSequence(slot || [], ctx, [...parentPath, { nodeIndex, slot: i }]));
  let contentW = 0, contentH = 0, contentD = 0;
  const middle = p.middle || '|';
  const midBoxes = [];
  for (let i = 0; i < segs.length; i++) {
    contentW += segs[i].w; contentH = Math.max(contentH, segs[i].h); contentD = Math.max(contentD, segs[i].d);
    const middleGap = 0.05 * size;
    if (i < segs.length - 1) { const mb = layoutDelimiter(middle, 0, 0, size, ctx); midBoxes.push(mb); contentW += mb.w + 2 * middleGap; }
  }
  const pad = spacingOf(ctx, 'FencePad') * size * spacingScale(ctx, 'FenceOver', 8);
  let totalH = Math.max(contentH + pad, 0.75 * size);
  let totalD = Math.max(contentD + pad, 0.25 * size);
  const place = p.vAlign || 'baseline';
  if (place === 'center') {
    // The classic editor's first placement: the contents stay on the line's maths axis
    // and the fence alone grows symmetrically around the axis to cover them.
    const axis = mathConstant('AxisHeight', 0.258) * size;
    const half = Math.max(totalH - axis, totalD + axis);
    totalH = axis + half;
    totalD = half - axis;
  }
  const leftCh = p.left ?? '(', rightCh = p.right ?? ')';
  const left = layoutDelimiter(leftCh, totalH, totalD, size, ctx);
  const right = layoutDelimiter(rightCh, totalH, totalD, size, ctx);
  const parts = [];
  const fenceGap = spacingOf(ctx, 'FenceGap') * size * spacingScale(ctx, 'HorizFenceGap', 10);
  const matrixGap = spacingOf(ctx, 'FenceMatrixGap') * size;
  // A matrix inside the fence keeps the same room from the brackets as a
  // matrix with its own brackets, so its entries stay clear of them.
  const gridAt = (slot, last) => {
    const list = slot || [];
    const n = list[last ? list.length - 1 : 0];
    return n?.type === 'matrix';
  };
  const leftGap = gridAt(slots[0], false) ? matrixGap : fenceGap;
  const rightGap = gridAt(slots[slots.length - 1], true) ? matrixGap : fenceGap;
  let x = left.w > 0 ? left.w + leftGap : 0;
  if (left.w) parts.push({ box: left, dx: 0, dy: 0 });
  else { x = leftGap; }
  for (let i = 0; i < segs.length; i++) {
    parts.push({ box: segs[i], dx: x, dy: 0 });
    x += segs[i].w;
    if (i < midBoxes.length) {
      const mb = midBoxes[i];
      const middleGap = 0.05 * size;
      x += middleGap;
      parts.push({ box: mb, dx: x, dy: 0 });
      x += mb.w + middleGap;
    }
  }
  if (right.w) { x += rightGap; parts.push({ box: right, dx: x, dy: 0 }); x += right.w; }
  else x += rightGap;
  const c = combine(parts);
  const out = box(x, Math.max(totalH, c.h), Math.max(totalD, c.d), c.ops, c.hits, c.containers);
  if (place === 'baseline' || place === 'center') return out;
  return applyVerticalAlign(node, ctx, out);
}

function layoutCases(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const size = ctx.size;
  const rows = (node.slots || []).map((slot, i) => layoutSequence(slot || [], ctx, [...parentPath, { nodeIndex, slot: i }]));
  const gap = 0.22 * size;
  const rowW = Math.max(0.5 * size, ...rows.map(r => r.w));
  let y = 0, maxH = 0, maxD = 0;
  // compute row positions accurately
  let totalH = 0, totalD = 0;
  const rowMetrics = rows.map(r => ({ h: r.h, d: r.d }));
  if (rowMetrics.length) {
    totalH = rowMetrics[0].h;
    totalD = rowMetrics[rowMetrics.length - 1].d;
    for (let i = 1; i < rowMetrics.length; i++) {
      // distance between baselines
      const dist = rowMetrics[i - 1].d + gap + rowMetrics[i].h;
      totalD = totalD - rowMetrics[i - 1].h + dist + rowMetrics[i].d;
      totalH = Math.max(totalH, totalD + rowMetrics[i].h - (totalD - rowMetrics[i - 1].h + dist) + rowMetrics[i - 1].h);
    }
    // Simpler robust: baselines sequentially, calculate bounds
    let baseline = 0; let top = -rows[0].h, bottom = rows[0].d;
    let prev = rows[0];
    const positions = [0];
    for (let i = 1; i < rows.length; i++) {
      baseline += prev.d + gap + rows[i].h;
      positions.push(baseline);
      bottom = Math.max(bottom, baseline + rows[i].d);
      prev = rows[i];
    }
    totalH = -top; totalD = bottom;
    const left = layoutDelimiter(p.left ?? '{', totalH + 0.05 * size, totalD + 0.05 * size, size, ctx);
    const rightCh = p.right ?? '';
    const right = layoutDelimiter(rightCh, totalH, totalD, size, ctx);
    const parts = [{ box: left, dx: 0, dy: 0 }];
    const startX = left.w + 0.1 * size;
    rows.forEach((r, i) => parts.push({ box: r, dx: startX, dy: positions[i] }));
    let w = startX + rowW;
    if (right.w) { parts.push({ box: right, dx: w + 0.06 * size, dy: 0 }); w += 0.06 * size + right.w; }
    const c = combine(parts);
    return box(w, Math.max(c.h, totalH), Math.max(c.d, totalD), c.ops, c.hits, c.containers);
  }
  return layoutFence(A.fence(p.left ?? '{', p.right ?? '', []), ctx, parentPath, nodeIndex);
}

function layoutAccent(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const kind = p.kind || 'hat';
  const size = ctx.size;
  const base = layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const gap = 0.12 * size * spacingScale(ctx, 'EmbellGap', 12.5);
  const stroke = 0.055 * size;
  const color = ctx.color || 'currentColor';
  const w = Math.max(base.w, 0.32 * size);
  const cx = base.w / 2;
  const ops = [...base.ops];
  const parts = [{ box: base, dx: 0, dy: 0 }];
  let h = base.h, d = base.d;
  if (kind === 'not') {
    parts.push({ box: box(0, 0, 0, [{ t: 'path', d: `M ${0.06 * size} ${-base.h + 0.05 * size} L ${base.w - 0.04 * size} ${base.d - 0.05 * size}`, stroke: color, width: 0.055 * size, linecap: 'round' }]) });
  } else if (['dot', 'ddot', 'dddot', 'hat', 'widehat', 'tilde', 'widetilde', 'bar', 'vec', 'check', 'breve', 'ring', 'overrightarrow', 'overleftarrow', 'overleftrightarrow'].includes(kind)) {
    const top = -base.h - gap;
    let accOps = [];
    if (kind === 'bar') {
      accOps = [{ t: 'rule', x: 0, y: top - 0.035 * size, w: base.w, h: 0.055 * size, color }];
      h = Math.max(h, base.h + gap + 0.1 * size);
    } else if (['vec', 'overrightarrow', 'overleftarrow', 'overleftrightarrow'].includes(kind)) {
      const ay = top - 0.02 * size;
      const arrowW = Math.max(base.w, 0.5 * size);
      const x0 = (base.w - arrowW) / 2;
      let dstr = `M ${x0} ${ay} L ${x0 + arrowW} ${ay} M ${x0 + arrowW - 0.14 * size} ${ay - 0.07 * size} L ${x0 + arrowW} ${ay} L ${x0 + arrowW - 0.14 * size} ${ay + 0.07 * size}`;
      if (kind !== 'vec' && kind !== 'overrightarrow') dstr = `M ${x0 + 0.14 * size} ${ay} L ${x0} ${ay} M ${x0 + 0.14 * size} ${ay - 0.07 * size} L ${x0} ${ay} L ${x0 + 0.14 * size} ${ay + 0.07 * size} ` + (kind === 'overleftrightarrow' ? `M ${x0} ${ay} L ${x0 + arrowW} ${ay}` : '');
      if (kind === 'overleftrightarrow') dstr = `M ${x0} ${ay} L ${x0 + arrowW} ${ay} M ${x0 + 0.14 * size} ${ay - 0.07 * size} L ${x0} ${ay} L ${x0 + 0.14 * size} ${ay + 0.07 * size} M ${x0 + arrowW - 0.14 * size} ${ay - 0.07 * size} L ${x0 + arrowW} ${ay} L ${x0 + arrowW - 0.14 * size} ${ay + 0.07 * size}`;
      accOps = [{ t: 'path', d: dstr, stroke: color, width: stroke, linecap: 'round', linejoin: 'round' }];
      h = Math.max(h, base.h + gap + 0.16 * size);
    } else if (kind === 'dot' || kind === 'ddot' || kind === 'dddot') {
      const count = kind === 'dot' ? 1 : kind === 'ddot' ? 2 : 3;
      const r = 0.045 * size;
      for (let i = 0; i < count; i++) {
        const x = cx + (i - (count - 1) / 2) * 0.17 * size;
        accOps.push({ t: 'circle', x, y: top - 0.03 * size, r, color });
      }
      h = Math.max(h, base.h + gap + 0.1 * size);
    } else {
      const glyph = { hat: 'ˆ', widehat: 'ˆ', tilde: '˜', widetilde: '˜', check: 'ˇ', breve: '˘', ring: '˚' }[kind] || 'ˆ';
      const gw = charWidth(glyph) * size * 1.15;
      const sx = Math.max(1, (base.w * 0.95) / gw);
      // Spacing-modifier accents (U+02C6 etc.) have their ink ~0.535 em above their own baseline in STIX Two Math.
      const inkLift = 0.535 * 1.15 * size;
      accOps = [{ t: 'text', x: cx - (gw * sx) / 2, y: top + inkLift, text: glyph, size: size * 1.15, sx, sy: 1, role: 'symbol', color, accent: true }];
      h = Math.max(h, base.h + gap + 0.25 * size);
    }
    parts.push({ box: box(0, 0, 0, accOps) });
  } else if (['underdot', 'undertilde', 'underarrow', 'underleftarrow'].includes(kind)) {
    const bot = base.d + gap;
    let accOps = [];
    if (kind === 'underdot') accOps = [{ t: 'circle', x: cx, y: bot + 0.06 * size, r: 0.045 * size, color }];
    else if (kind === 'undertilde') accOps = [{ t: 'text', x: cx - 0.14 * size, y: bot + 0.15 * size, text: '˜', size: size * 1.25, role: 'symbol', color, accent: true }];
    else if (kind === 'underleftarrow') accOps = [{ t: 'path', d: `M ${0} ${bot} L ${base.w} ${bot} M ${0.14 * size} ${bot - 0.07 * size} L ${0} ${bot} L ${0.14 * size} ${bot + 0.07 * size}`, stroke: color, width: stroke, linecap: 'round', linejoin: 'round' }];
    else accOps = [{ t: 'path', d: `M ${0} ${bot} L ${base.w} ${bot} M ${base.w - 0.14 * size} ${bot - 0.07 * size} L ${base.w} ${bot} L ${base.w - 0.14 * size} ${bot + 0.07 * size}`, stroke: color, width: stroke, linecap: 'round', linejoin: 'round' }];
    parts.push({ box: box(base.w, 0, 0, accOps) });
    d = Math.max(d, base.d + gap + 0.16 * size);
  } else if (kind === 'prime') {
    const primeRaise = 0.42 * size * spacingScale(ctx, 'PrimeHeight', 45);
    const prime = layoutChar(A.char('′', 'symbol'), ctx);
    parts.push({ box: prime, dx: base.w + 0.02 * size, dy: -primeRaise });
    h = Math.max(h, primeRaise + prime.h);
  }
  const c = combine(parts);
  return box(Math.max(w, c.w), Math.max(h, c.h), Math.max(d, c.d), c.ops, c.hits, c.containers);
}

function bracePath(w, h, up, color, stroke) {
  // Horizontal curly brace with height h; up=true means centre tip points up (overbrace).
  const y0 = up ? 0 : 0;
  const dir = up ? -1 : 1;
  const x = w;
  const d = `M 0 ${y0} C ${0.12 * w} ${y0}, ${0.08 * w} ${dir * h * 0.5}, ${0.25 * w} ${dir * h * 0.5} L ${0.5 * w - 0.04 * w} ${dir * h * 0.5} C ${0.5 * w} ${dir * h * 0.5}, ${0.5 * w} ${dir * h}, ${0.5 * w} ${dir * h} C ${0.5 * w} ${dir * h}, ${0.5 * w} ${dir * h * 0.5}, ${0.5 * w + 0.04 * w} ${dir * h * 0.5} L ${0.75 * w} ${dir * h * 0.5} C ${0.92 * w} ${dir * h * 0.5}, ${0.88 * w} ${y0}, ${x} ${y0}`;
  return { t: 'path', d, stroke: color, width: stroke, fill: 'none', linecap: 'round', linejoin: 'round' };
}

function layoutOverunder(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const kind = p.kind || 'overline';
  const size = ctx.size;
  // An arrow character carrying a label stretches across the label, so the
  // label never overhangs a short arrow.
  const baseSlot = node.slots?.[0] || [];
  const arrowKinds = {
    '→': 'rightarrow', '⟶': 'longrightarrow', '←': 'leftarrow', '⟵': 'longleftarrow',
    '↔': 'leftrightarrow', '⟷': 'longleftrightarrow', '⇒': 'Rightarrow', '⇐': 'Leftarrow',
    '⇔': 'Leftrightarrow', '↦': 'mapsto',
  };
  if ((kind === 'overset' || kind === 'underset' || kind === 'stackrel')
      && baseSlot.length === 1 && baseSlot[0] && baseSlot[0].type === 'char' && arrowKinds[baseSlot[0].value]) {
    const arrowNode = {
      type: 'arrow',
      props: { kind: arrowKinds[baseSlot[0].value] },
      slots: kind === 'underset' ? [[], node.slots?.[1] || []] : [node.slots?.[1] || [], []],
    };
    return layoutArrow(arrowNode, ctx, parentPath, nodeIndex);
  }
  const base = layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const labelCtx = childCtx(ctx, nextLevel(ctx.level));
  // No label box when the node has no label slot (a brace chosen without one).
  const label = (node.slots || []).length > 1
    ? layoutSequence(node.slots[1] || [], labelCtx, [...parentPath, { nodeIndex, slot: 1 }])
    : box(0, 0, 0);
  const color = ctx.color || 'currentColor';
  const gap = 0.1 * size, stroke = 0.055 * size;
  const w = Math.max(base.w, label.w, 0.45 * size);
  const cx = w / 2;
  if (kind === 'overline' || kind === 'underline') {
    const top = kind === 'overline';
    const line = { t: 'rule', x: 0, y: top ? -base.h - gap : base.d + gap, w: base.w, h: stroke, color };
    const c = combine([{ box: base }, { box: box(0, 0, 0, [line]) }]);
    const h = top ? base.h + gap + stroke : base.h;
    const d = top ? base.d : base.d + gap + stroke;
    return box(base.w, Math.max(c.h, h), Math.max(c.d, d), c.ops, c.hits, c.containers);
  }
  if (kind === 'overbrace' || kind === 'underbrace') {
    const top = kind === 'overbrace';
    const bh = 0.16 * size;
    const braceLabelGap = spacingOf(ctx, 'LabelGap') * 1.2 * size;
    const baseY = top ? -base.h - gap : base.d + gap;
    const brace = bracePath(w, bh, top, color, stroke);
    // shift brace path coordinates by baseY (the path uses y around 0..±bh)
    brace.d = brace.d.replace(/(-?\d*\.?\d+)/g, (m) => m); // keep numeric
    // Wrap in group with translate via points? Use op.y offset supported for path? Add transform helper:
    const braceOp = { ...brace, x: 0, y: baseY, transform: `translate(${0},${baseY})` };
    // Simpler: generate path with y offset baked using SVG group op
    const groupOp = { t: 'group', x: 0, y: baseY, ops: [brace] };
    const labelY = top ? baseY - bh - braceLabelGap - label.d : baseY + bh + braceLabelGap + label.h;
    const labelX = (w - label.w) / 2;
    const parts = [{ box: base }, { box: box(0, 0, 0, [groupOp]) }, { box: label, dx: labelX, dy: labelY }];
    const c = combine(parts);
    const h = Math.max(base.h, top ? -(labelY - label.h) : 0, top ? -(baseY - bh) : 0);
    const d = Math.max(base.d, top ? 0 : labelY + label.d, top ? 0 : baseY + bh);
    return box(w, Math.max(c.h, h), Math.max(c.d, d), c.ops, c.hits, c.containers);
  }
  if (kind === 'overarrow' || kind === 'underarrow' || kind === 'overleftarrow' || kind === 'underleftarrow') {
    const top = kind.startsWith('over');
    const leftward = kind.endsWith('leftarrow');
    const ay = top ? -base.h - gap - 0.05 * size : base.d + gap + 0.05 * size;
    const aw = Math.max(base.w, 0.5 * size);
    const x0 = (base.w - aw) / 2;
    const tipX = leftward ? x0 : x0 + aw, tailX = leftward ? x0 + aw : x0;
    const dir = leftward ? 1 : -1;
    const dstr = `M ${tipX} ${ay} L ${tailX} ${ay} M ${tipX - dir * 0.14 * size} ${ay - 0.07 * size} L ${tipX} ${ay} L ${tipX - dir * 0.14 * size} ${ay + 0.07 * size}`;
    const c = combine([{ box: base }, { box: box(0, 0, 0, [{ t: 'path', d: dstr, stroke: color, width: stroke, linecap: 'round', linejoin: 'round' }]) }]);
    return box(Math.max(base.w, aw), top ? base.h + gap + 0.12 * size : base.h, top ? base.d : base.d + gap + 0.12 * size, c.ops, c.hits, c.containers);
  }
  // overset / underset / stackrel
  const over = kind === 'overset' || kind === 'stackrel';
  const newW = Math.max(base.w, label.w);
  const parts = [{ box: base, dx: (newW - base.w) / 2 }];
  let h = base.h, d = base.d;
  if (over) {
    const ly = -base.h - 0.08 * size - label.d;
    parts.push({ box: label, dx: (newW - label.w) / 2, dy: ly });
    h = Math.max(h, -(ly - label.h));
  } else {
    const ly = base.d + 0.08 * size + label.h;
    parts.push({ box: label, dx: (newW - label.w) / 2, dy: ly });
    d = Math.max(d, ly + label.d);
  }
  const c = combine(parts);
  return box(newW, Math.max(h, c.h), Math.max(d, c.d), c.ops, c.hits, c.containers);
}

// ---------------------------------------------------------------------------
// Arrows: reaction arrows, harpoons and relation arrows
// ---------------------------------------------------------------------------
const ARROW_KIND_ALIASES = {
  to: 'rightarrow', yields: 'rightarrow',
  gets: 'leftarrow', yieldsLeft: 'leftarrow',
  mesomerism: 'leftrightarrow', resonance: 'leftrightarrow',
  rightleftharpoons: 'equilibrium',
  yieldsLeftRight: 'rightleftarrows', rightLeftArrows: 'rightleftarrows',
  Longrightarrow: 'Longrightarrow', Longleftarrow: 'Longleftarrow',
  Longleftrightarrow: 'Longleftrightarrow',
};

const ARROW_MIN_WIDTH = {
  rightarrow: 0.95, leftarrow: 0.95, leftrightarrow: 1.15,
  longrightarrow: 1.6, longleftarrow: 1.6, longleftrightarrow: 1.6,
  Rightarrow: 1.05, Leftarrow: 1.05, Leftrightarrow: 1.2,
  Longrightarrow: 1.75, Longleftarrow: 1.75, Longleftrightarrow: 1.75,
  mapsto: 1.1,
  rightharpoonup: 1.1, leftharpoonup: 1.1,
  rightharpoondown: 1.1, leftharpoondown: 1.1,
  equilibrium: 1.35, leftrightharpoons: 1.35,
  equilibriumRight: 1.5, equilibriumLeft: 1.5,
  rightleftarrows: 1.35, leftrightarrows: 1.35,
  longequal: 1.2,
};

const ARROW_CHAR_KINDS = {
  '→': 'rightarrow', '←': 'leftarrow', '↔': 'leftrightarrow',
  '⟶': 'longrightarrow', '⟵': 'longleftarrow', '⟷': 'longleftrightarrow',
  '⇒': 'Rightarrow', '⇐': 'Leftarrow', '⇔': 'Leftrightarrow',
  '⟹': 'Longrightarrow', '⟸': 'Longleftarrow', '⟺': 'Longleftrightarrow',
  '⇌': 'equilibrium', '⇋': 'leftrightharpoons',
  '⇄': 'rightleftarrows', '⇆': 'leftrightarrows',
  '↦': 'mapsto', '⇀': 'rightharpoonup', '↼': 'leftharpoonup',
  '⇁': 'rightharpoondown', '↽': 'leftharpoondown',
};

export function canonicalArrowKind(kind) {
  const k = String(kind || 'rightarrow');
  return ARROW_KIND_ALIASES[k] || k;
}

function arrowNumber(v) {
  const r = Math.abs(v) < 0.00005 ? 0 : Math.round(v * 1000) / 1000;
  return Object.is(r, -0) ? '0' : String(r);
}

/**
 * Outline of an arrow relation centred on the maths axis.
 * Returns the SVG path data plus the horizontal span and vertical extent so
 * layout and tests share one description of the drawn glyph.
 */
export function arrowGeometry(kind, width, size = 1, axisY = 0) {
  const k = canonicalArrowKind(kind);
  const s = size;
  const x0 = 0.04 * s;
  const x1 = Math.max(x0 + 0.2 * s, width - 0.04 * s);
  const xm = (x0 + x1) / 2;
  const y = axisY;
  const headLen = 0.2 * s;
  const headHalf = 0.12 * s;
  const barbLen = 0.2 * s;
  const barbHigh = 0.125 * s;
  const shaftGap = 0.055 * s;
  const harpoonGap = 0.1 * s;
  const arrowGap = 0.16 * s;
  let d = '';
  const line = (xa, xb, yy) => {
    d += `M ${arrowNumber(xa)} ${arrowNumber(yy)} L ${arrowNumber(xb)} ${arrowNumber(yy)} `;
  };
  const fullHead = (tip, dir, yy) => {
    d += `M ${arrowNumber(tip - dir * headLen)} ${arrowNumber(yy - headHalf)} L ${arrowNumber(tip)} ${arrowNumber(yy)} L ${arrowNumber(tip - dir * headLen)} ${arrowNumber(yy + headHalf)} `;
  };
  const harpoon = (tip, dir, yy, barbUp) => {
    const side = barbUp ? -1 : 1;
    d += `M ${arrowNumber(tip - dir * barbLen)} ${arrowNumber(yy + side * barbHigh)} L ${arrowNumber(tip)} ${arrowNumber(yy)} `;
  };
  const fullRow = (dir, yy) => {
    line(x0, x1, yy);
    fullHead(dir > 0 ? x1 : x0, dir, yy);
  };
  let verticalExtent = headHalf;
  switch (k) {
    case 'leftarrow':
      fullRow(-1, y);
      break;
    case 'leftrightarrow':
      line(x0, x1, y);
      fullHead(x1, 1, y);
      fullHead(x0, -1, y);
      break;
    case 'longrightarrow':
    case 'longleftarrow':
    case 'longleftrightarrow':
      if (k === 'longleftarrow') {
        fullRow(-1, y);
      } else if (k === 'longleftrightarrow') {
        line(x0, x1, y);
        fullHead(x1, 1, y);
        fullHead(x0, -1, y);
      } else {
        fullRow(1, y);
      }
      break;
    case 'Rightarrow':
    case 'Leftarrow':
    case 'Leftrightarrow':
      line(x0, x1, y - shaftGap);
      line(x0, x1, y + shaftGap);
      if (k !== 'Rightarrow') fullHead(x0, -1, y);
      if (k !== 'Leftarrow') fullHead(x1, 1, y);
      verticalExtent = headHalf;
      break;
    case 'Longrightarrow':
    case 'Longleftarrow':
    case 'Longleftrightarrow':
      line(x0, x1, y - shaftGap);
      line(x0, x1, y + shaftGap);
      if (k !== 'Longrightarrow') fullHead(x0, -1, y);
      if (k !== 'Longleftarrow') fullHead(x1, 1, y);
      verticalExtent = headHalf;
      break;
    case 'mapsto':
      line(x0, x1, y);
      d += `M ${arrowNumber(x0)} ${arrowNumber(y - 0.08 * s)} L ${arrowNumber(x0)} ${arrowNumber(y + 0.08 * s)} `;
      d += `M ${arrowNumber(x1 - 0.14 * s)} ${arrowNumber(y - 0.07 * s)} L ${arrowNumber(x1)} ${arrowNumber(y)} L ${arrowNumber(x1 - 0.14 * s)} ${arrowNumber(y + 0.07 * s)} `;
      verticalExtent = 0.08 * s;
      break;
    case 'rightharpoonup':
      line(x0, x1, y);
      harpoon(x1, 1, y, true);
      verticalExtent = barbHigh;
      break;
    case 'rightharpoondown':
      line(x0, x1, y);
      harpoon(x1, 1, y, false);
      verticalExtent = barbHigh;
      break;
    case 'leftharpoonup':
      line(x0, x1, y);
      harpoon(x0, -1, y, true);
      verticalExtent = barbHigh;
      break;
    case 'leftharpoondown':
      line(x0, x1, y);
      harpoon(x0, -1, y, false);
      verticalExtent = barbHigh;
      break;
    case 'equilibrium':
      line(x0, x1, y - harpoonGap);
      harpoon(x1, 1, y - harpoonGap, true);
      line(x0, x1, y + harpoonGap);
      harpoon(x0, -1, y + harpoonGap, false);
      verticalExtent = harpoonGap + barbHigh;
      break;
    case 'leftrightharpoons':
      line(x0, x1, y - harpoonGap);
      harpoon(x0, -1, y - harpoonGap, true);
      line(x0, x1, y + harpoonGap);
      harpoon(x1, 1, y + harpoonGap, false);
      verticalExtent = harpoonGap + barbHigh;
      break;
    case 'equilibriumRight':
      line(x0, x1, y - harpoonGap);
      harpoon(x1, 1, y - harpoonGap, true);
      line(xm, x1, y + harpoonGap);
      harpoon(xm, -1, y + harpoonGap, false);
      verticalExtent = harpoonGap + barbHigh;
      break;
    case 'equilibriumLeft':
      line(x0, x1, y + harpoonGap);
      harpoon(x0, -1, y + harpoonGap, false);
      line(xm, x1, y - harpoonGap);
      harpoon(x1, 1, y - harpoonGap, true);
      verticalExtent = harpoonGap + barbHigh;
      break;
    case 'rightleftarrows':
      fullRow(1, y - arrowGap);
      fullRow(-1, y + arrowGap);
      verticalExtent = arrowGap + headHalf;
      break;
    case 'leftrightarrows':
      fullRow(-1, y - arrowGap);
      fullRow(1, y + arrowGap);
      verticalExtent = arrowGap + headHalf;
      break;
    case 'longequal':
      line(x0, x1, y - shaftGap);
      line(x0, x1, y + shaftGap);
      verticalExtent = shaftGap;
      break;
    default:
      fullRow(1, y);
      break;
  }
  return { kind: k, d, x0, x1, xm, y, verticalExtent };
}

function layoutArrow(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const kind = canonicalArrowKind(p.kind || 'rightarrow');
  const size = ctx.size;
  const above = layoutSequence(node.slots?.[0] || [], childCtx(ctx, nextLevel(ctx.level)), [...parentPath, { nodeIndex, slot: 0 }]);
  const below = layoutSequence(node.slots?.[1] || [], childCtx(ctx, nextLevel(ctx.level)), [...parentPath, { nodeIndex, slot: 1 }]);
  const minW = ARROW_MIN_WIDTH[kind] ?? 1.1;
  // A label box the choice offers (hasAbove / hasBelow) is drawn empty while
  // editing so there is a place to type; otherwise a label shows once filled.
  const hasAbove = (node.slots?.[0] || []).length > 0 || (!!ctx.editing && p.hasAbove === true);
  const hasBelow = (node.slots?.[1] || []).length > 0 || (!!ctx.editing && p.hasBelow === true);
  const labelSideGap = 0.24 * size;
  const labelGap = spacingOf(ctx, 'ArrowLabelGap') * size;
  const w = Math.max(minW * size, hasAbove ? above.w + labelSideGap : 0, hasBelow ? below.w + labelSideGap : 0);
  const axis = mathConstant('AxisHeight', 0.258) * size;
  const y = -axis;
  const stroke = 0.055 * size;
  const color = ctx.color || 'currentColor';
  const geo = arrowGeometry(kind, w, size, y);
  const half = geo.verticalExtent + stroke / 2;
  const arrowBox = box(w, axis + half, Math.max(0, half - axis), [{
    t: 'path', d: geo.d, stroke: color, width: stroke, fill: 'none',
    linecap: 'round', linejoin: 'round',
    role: 'relation-arrow', arrowKind: kind, axis: y,
  }]);
  const parts = [{ box: arrowBox }];
  let h = axis + half;
  let dep = Math.max(0, half - axis);
  if (hasAbove) {
    const ay = y - geo.verticalExtent - labelGap - above.d;
    parts.push({ box: above, dx: (w - above.w) / 2, dy: ay });
    h = Math.max(h, -(ay - above.h));
  }
  if (hasBelow) {
    const by = y + geo.verticalExtent + labelGap + below.h;
    parts.push({ box: below, dx: (w - below.w) / 2, dy: by });
    dep = Math.max(dep, by + below.d);
  }
  const c = combine(parts);
  return box(w, Math.max(h, c.h), Math.max(dep, c.d), c.ops, c.hits, c.containers);
}

function layoutMatrix(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const size = ctx.size;
  const cellCtx = childCtx(ctx, ctx.level === 'D' ? 'T' : ctx.level);
  const rows = (node.rows || []);
  const nRows = rows.length, nCols = Math.max(...rows.map(r => (r.cells || []).length), 1);
  const grid = [], metrics = [];
  for (let r = 0; r < nRows; r++) {
    const row = rows[r].cells || [];
    const cells = [];
    for (let c = 0; c < nCols; c++) {
      const b = layoutSequence(row[c] || [], cellCtx, [...parentPath, { nodeIndex, row: r, col: c }]);
      cells.push(b);
    }
    grid.push(cells);
    metrics.push({
      w: cells.map(b => b.w), h: Math.max(...cells.map(b => b.h), 0.5 * size), d: Math.max(...cells.map(b => b.d), 0.12 * size),
    });
  }
  const rowPct = spacingNumber(spacingOf(ctx, 'MatrixRowSpacing'), 150);
  const colPct = spacingNumber(spacingOf(ctx, 'MatrixColSpacing'), 100);
  const rowScale = (rowPct > 0 ? rowPct : 150) / 150;
  const colScale = (colPct > 0 ? colPct : 100) / 100;
  const colGap = (p.colGap ?? 0.42 * colScale) * size, rowGap = (p.rowGap ?? 0.24 * rowScale) * size;
  const aligns = p.colAligns && p.colAligns.length ? p.colAligns : Array(nCols).fill(p.align || p.colAligns?.[0] || 'c');
  // An empty cell is drawn as a placeholder box while editing but has no
  // width of its own; count the box's width, or the boxes hang half a box to
  // the right of their columns and touch the right bracket.
  const cellW = (r, c) => {
    const b = grid[r]?.[c];
    if (!b) return 0;
    const empty = !((rows[r]?.cells || [])[c] || []).length;
    return empty && ctx.editing ? Math.max(b.w, EMPTY_W * cellCtx.size) : b.w;
  };
  const colW = Array.from({ length: nCols }, (_, c) => Math.max(...grid.map((row, r) => cellW(r, c)), 0.35 * size));
  const rowH = metrics.map(m => m.h), rowD = metrics.map(m => m.d);
  const totalW = colW.reduce((a, b) => a + b, 0) + Math.max(0, nCols - 1) * colGap;
  const parts = [];
  let baseline = 0;
  const rowBaselines = [];
  for (let r = 0; r < nRows; r++) {
    if (r > 0) baseline += rowD[r - 1] + rowGap + rowH[r];
    rowBaselines.push(baseline);
    let x = 0;
    for (let c = 0; c < nCols; c++) {
      const b = grid[r]?.[c];
      if (b) {
        const a = aligns[c] || 'c';
        const w = cellW(r, c);
        const dx = a === 'l' ? x : a === 'r' ? x + colW[c] - w : x + (colW[c] - w) / 2;
        parts.push({ box: b, dx, dy: baseline });
      }
      x += colW[c] + colGap;
    }
  }
  // Partition lines
  const stroke = 0.04 * size * spacingScale(ctx, 'MatrixLineThick', 5);
  const lineColor = p.lineColor || ctx.color || 'currentColor';
  for (const cl of (p.colLines || [])) {
    const idx = Math.min(cl.after, nCols - 2);
    if (idx < 0) continue;
    const x = colW.slice(0, idx + 1).reduce((a, b) => a + b, 0) + idx * colGap + colGap / 2;
    parts.push({ box: box(0, 0, 0, [{ t: 'vline', x, y0: -(rowH[0] || 0.5 * size), y1: (rowBaselines[nRows - 1] || 0) + (rowD[nRows - 1] || 0.12 * size), color: lineColor, width: stroke, dash: cl.style || 'solid' }]) });
  }
  for (const rl of (p.rowLines || [])) {
    const idx = Math.min(rl.after, nRows - 2);
    if (idx < 0) continue;
    const y = (rowBaselines[idx] + rowD[idx] + rowBaselines[idx + 1] - rowH[idx + 1]) / 2;
    parts.push({ box: box(0, 0, 0, [{ t: 'hline', x0: 0, x1: totalW, y, color: lineColor, width: stroke, dash: rl.style || 'solid' }]) });
  }
  let cbox = combine(parts);
  const totalH = Math.max(cbox.h, rowH[0] || 0.5 * size);
  const totalD = Math.max(cbox.d, (rowBaselines[nRows - 1] || 0) + (rowD[nRows - 1] || 0.12 * size));
  let content = box(totalW, totalH, totalD, cbox.ops, cbox.hits, cbox.containers);
  if (p.fence) {
    const pad = 0.1 * size;
    const totalFenceH = totalH + pad, totalFenceD = totalD + pad;
    const [l, r] = { paren: ['(', ')'], bracket: ['[', ']'], brace: ['{', '}'], braceLeft: ['{', ''], braceRight: ['', '}'], bar: ['|', '|'], norm: ['‖', '‖'] }[p.fence] || ['(', ')'];
    const lb = layoutDelimiter(l, totalFenceH, totalFenceD, size, ctx);
    const rb = layoutDelimiter(r, totalFenceH, totalFenceD, size, ctx);
    // Keep the matrix numbers clear of the parenthesis ink on both sides.
    const fencePad = spacingOf(ctx, 'FenceMatrixGap') * size;
    const parts2 = [
      { box: lb, dx: 0, dy: 0 },
      { box: content, dx: lb.w + fencePad, dy: 0 },
      { box: rb, dx: lb.w + fencePad + totalW + fencePad, dy: 0 },
    ];
    const out = combine(parts2);
    return applyVerticalAlign(node, ctx, box(lb.w + fencePad + totalW + fencePad + rb.w, Math.max(totalFenceH, out.h), Math.max(totalFenceD, out.d), out.ops, out.hits, out.containers));
  }
  return applyVerticalAlign(node, ctx, content);
}

function layoutPile(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const align = p.align || node.align || 'c';
  const size = ctx.size;
  const rows = node.rows || [];
  const linePct = p.lineSpacing != null
    ? spacingNumber(p.lineSpacing, spacingOf(ctx, 'LineSpacing'))
    : spacingOf(ctx, 'LineSpacing');
  const lineScale = (Number.isFinite(linePct) && linePct > 0 ? linePct : 150) / 150;
  if (align === 'al') {
    // Split rows at alignment marks and align columns.
    const parsed = rows.map((row, r) => {
      const cells = [[]];
      (row || []).forEach((n, idx) => {
        if (n?.type === 'char' && n.props?.alignMark) cells.push([]);
        else cells[cells.length - 1].push(n);
      });
      // Preserve indices for paths: layout each segment as its own "slot-like" sequence is complex;
      // layout full row then position via cell widths. For editing paths, use row path with markers.
      return cells;
    });
    // Flatten cells into per-cell layout, recording sub-container paths as rows with col token? Use matrix-like path {nodeIndex,row,col}.
    const nCols = Math.max(...parsed.map(r => r.length), 1);
    const grid = parsed.map((cells, r) => Array.from({ length: nCols }, (_, c) => layoutSequence(cells[c] || [], ctx, [...parentPath, { nodeIndex, row: r, col: c }])));
    const colGap = 0.18 * size;
    const colW = Array.from({ length: nCols }, (_, c) => Math.max(0, ...grid.map(row => row[c]?.w || 0)));
    const rowGap = 0.22 * size * lineScale;
    const rowHeights = grid.map(row => Math.max(...row.map(b => b.h), 0.45 * size));
    const rowDepths = grid.map(row => Math.max(...row.map(b => b.d), 0.12 * size));
    const positions = [0];
    for (let r = 1; r < grid.length; r++) positions.push(positions[r - 1] + rowDepths[r - 1] + rowGap + rowHeights[r]);
    const width = colW.reduce((a, b) => a + b, 0) + Math.max(0, nCols - 1) * colGap;
    const parts = [];
    grid.forEach((row, r) => {
      let x = 0;
      row.forEach((b, c) => {
        const a = c % 2 === 0 ? 'r' : 'l';
        const dx = a === 'r' ? x + colW[c] - b.w : x;
        parts.push({ box: b, dx, dy: positions[r] });
        x += colW[c] + colGap;
      });
    });
    const comb = combine(parts);
    const totalH = Math.max(comb.h, rowHeights[0] || 0);
    const totalD = Math.max(comb.d, positions[positions.length - 1] + rowDepths[rowDepths.length - 1] || 0);
    return applyVerticalAlign(node, ctx, box(Math.max(width, comb.w), totalH, totalD, comb.ops, comb.hits, comb.containers));
  }
  const rowBoxes = rows.map((row, r) => layoutSequence(row || [], ctx, [...parentPath, { nodeIndex, row: r }]));
  const gap = 0.22 * size * lineScale;
  const width = Math.max(0.45 * size, ...rowBoxes.map(r => r.w));
  const heights = rowBoxes.map(r => r.h), depths = rowBoxes.map(r => r.d);
  const positions = [0];
  for (let r = 1; r < rowBoxes.length; r++) positions.push(positions[r - 1] + depths[r - 1] + gap + heights[r]);
  const parts = rowBoxes.map((b, r) => {
    const dx = align === 'l' ? 0 : align === 'r' ? width - b.w : (width - b.w) / 2;
    return { box: b, dx, dy: positions[r] };
  });
  const comb = combine(parts);
  const totalH = Math.max(comb.h, heights[0] || 0.45 * size);
  const totalD = Math.max(comb.d, rowBoxes.length ? positions[rowBoxes.length - 1] + depths[depths.length - 1] : 0.15 * size);
  return applyVerticalAlign(node, ctx, box(Math.max(width, comb.w), totalH, totalD, comb.ops, comb.hits, comb.containers));
}

// Measured ink extents of the large operator glyphs in the bundled STIX Two
// Math font, in em at a 1 em font size, relative to the text baseline. The
// extent is the ink box, not the advance box: limits must clear the ink and
// sit at an even distance from it in every renderer.
const NARY_INK = {
  '∫': { up: 0.73, down: 0.23 },
  '∬': { up: 0.73, down: 0.23 },
  '∭': { up: 0.73, down: 0.23 },
  '∮': { up: 0.73, down: 0.23 },
  '∯': { up: 0.73, down: 0.23 },
  '∰': { up: 0.73, down: 0.23 },
  '∱': { up: 0.73, down: 0.23 },
  '∲': { up: 0.73, down: 0.23 },
  '∳': { up: 0.73, down: 0.23 },
  '⨌': { up: 0.73, down: 0.23 },
  '∑': { up: 0.78, down: 0.25 },
  '∏': { up: 0.78, down: 0.25 },
  '∐': { up: 0.78, down: 0.25 },
  '⋃': { up: 0.79, down: 0.27 },
  '⋂': { up: 0.79, down: 0.27 },
  '⋁': { up: 0.78, down: 0.27 },
  '⋀': { up: 0.78, down: 0.27 },
  '⨁': { up: 0.78, down: 0.27 },
  '⨂': { up: 0.78, down: 0.27 },
  '⨀': { up: 0.78, down: 0.27 },
  '⨄': { up: 0.79, down: 0.27 },
  '⨆': { up: 0.78, down: 0.27 },
};
const NARY_DEFAULT_INK = { up: 0.78, down: 0.25 };
// Text operators (lim, max, sup, ...) share one box so their limits sit at
// the same height whatever the letters of the word are.
const TEXT_OPERATOR_INK = { up: 0.72, down: 0.24 };

/** Vertical ink of a text operator word relative to its baseline. */
function textVerticalInk(text, size) {
  let up = 0, down = 0;
  for (const ch of String(text || '')) {
    const ink = charInk(ch);
    up = Math.max(up, ink.up * size);
    down = Math.max(down, ink.down * size);
  }
  return { up, down };
}

/**
 * Vertical ink reach of a laid-out box relative to its baseline: `up` above
 * the baseline and `down` below it.  Returns null when the box contains an op
 * whose ink cannot be read from the glyph metrics, so the caller keeps the
 * box metrics.  Used to put limits at a fixed distance from the real ink.
 */
function boxVerticalInk(b) {
  let up = 0, down = 0, found = false;
  for (const op of b.ops || []) {
    if (op.t === 'text') {
      const size = op.size || 1, sy = op.sy ?? 1;
      const y = op.y || 0;
      for (const ch of String(op.text ?? '')) {
        const ink = charInk(ch);
        up = Math.max(up, -(y - ink.up * size * sy));
        down = Math.max(down, y + ink.down * size * sy);
        found = true;
      }
    } else if (op.t === 'rule' || op.t === 'rect') {
      const y = op.y || 0, h = op.h || 0;
      up = Math.max(up, -y); down = Math.max(down, y + h); found = true;
    } else if (op.t === 'circle') {
      const y = op.y || 0, r = op.r || 0;
      up = Math.max(up, -(y - r)); down = Math.max(down, y + r); found = true;
    } else if (op.t === 'vline') {
      const a = op.y0 || 0, c = op.y1 || 0;
      up = Math.max(up, -Math.min(a, c)); down = Math.max(down, Math.max(a, c)); found = true;
    } else if (op.t === 'hline') {
      const y = op.y || 0;
      up = Math.max(up, -y); down = Math.max(down, y); found = true;
    } else if (op.t === 'group') {
      const inner = boxVerticalInk({ ops: op.ops || [] });
      if (!inner) return null;
      const y = op.y || 0;
      up = Math.max(up, inner.up - y); down = Math.max(down, inner.down + y); found = true;
    } else {
      return null;
    }
  }
  return found ? { up, down } : null;
}

/**
 * Lay out an n-ary operator with its limits and body.
 *
 * Display style: an integral puts its limits beside the sign by default (TeX,
 * the classic editor and Word do); sums, products, unions, intersections, coproducts and
 * text operators such as lim put their limits above and below.  Inline style:
 * symbolic operators keep their limits beside the sign as scripts; text
 * operators keep them above and below.  `\\limits` and `\\nolimits` override
 * the default.  An integral's italic correction shifts the upper limit right
 * and the lower limit left so both follow the slant of the sign, whether they
 * are above/below or beside it.  Limits clear the sign's ink and the body
 * follows the sign column without touching it.  Above/below limits sit a
 * fixed distance from the sign's ink, whatever glyphs the limit holds, so the
 * gap above and below the sign matches in every renderer.
 */
function layoutLines(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const align = node.align || p.align || 'left';
  const valign = node.valign || p.valign || 'center';
  const size = ctx.size;
  const rows = Array.isArray(node.lines) ? node.lines : [];
  const lineBoxes = rows.map((line, r) => layoutSequence(line || [], ctx, [...parentPath, { nodeIndex, row: r }]));
  const n = lineBoxes.length;
  const linePct = p.lineSpacing != null
    ? spacingNumber(p.lineSpacing, spacingOf(ctx, 'LineSpacing'))
    : spacingOf(ctx, 'LineSpacing');
  const lineScale = (Number.isFinite(linePct) && linePct > 0 ? linePct : 150) / 150;
  // Each line keeps its full box height and depth (limits and scripts
  // included); the line spacing preference adds space on top of that.
  const gap = (p.rowGap != null ? p.rowGap : 0.22) * lineScale * size;
  const widths = lineBoxes.map(b => (b.w > 0 ? b.w : EMPTY_W * size));
  const anchorXs = lineBoxes.map((b, r) => {
    const anchor = findLineAnchor(rows[r] || [], align);
    if (!anchor) return null;
    const pos = b.itemPositions?.[anchor.index];
    return Number.isFinite(pos) ? pos : null;
  });
  const horiz = horizontalOffsets(widths, align, anchorXs);
  const baselines = [0];
  for (let r = 1; r < n; r++) baselines.push(baselines[r - 1] + lineBoxes[r - 1].d + gap + lineBoxes[r].h);
  const vert = verticalExtent(baselines, lineBoxes.map(b => b.h), lineBoxes.map(b => b.d), valign);
  const ops = [], hits = [], containers = [];
  let blockW = 0;
  lineBoxes.forEach((b, r) => {
    const dx = horiz.offsets[r] ?? 0;
    const dr = vert.offsets[r] ?? 0;
    const sb = shiftBox(b, dx, dr);
    ops.push(...sb.ops); hits.push(...sb.hits); containers.push(...sb.containers);
    blockW = Math.max(blockW, dx + widths[r]);
  });
  const out = box(Math.max(blockW, EMPTY_W * size), vert.h, vert.d, ops, hits, containers);
  out.lineCount = n;
  return out;
}

function layoutNary(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const op = p.op || '∑';
  const size = ctx.size;
  const isIntegral = op => /[∫∬∭∮∯∰∱∲∳⨌]/.test(op);
  const integral = p.integral ?? isIntegral(op);
  const operatorText = p.operatorText || op.length > 1;
  const display = ctx.level === 'D';
  const limitsMode = p.limits === 'abovebelow'
    ? 'abovebelow'
    : p.limits === 'scripts'
      ? 'scripts'
      : integral
        ? 'scripts'
        : operatorText
          ? 'abovebelow'
          : display ? 'abovebelow' : 'scripts';
  const scriptCtx = childCtx(ctx, nextLevel(ctx.level));
  const sub = layoutSequence(node.slots?.[1] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 1 }]);
  const sup = layoutSequence(node.slots?.[2] || [], scriptCtx, [...parentPath, { nodeIndex, slot: 2 }]);
  const bodyCtx = { ...ctx };
  const body = layoutSequence(node.slots?.[0] || [], bodyCtx, [...parentPath, { nodeIndex, slot: 0 }]);
  const color = ctx.color || 'currentColor';
  let opSize = operatorText ? 1.0 : (display ? (integral ? 1.7 : 1.45) : (integral ? 1.25 : 1.05));
  opSize *= symbolSizeScale(ctx);
  if (ctx.level === 'S' || ctx.level === 'SS') opSize *= subSymbolSizeScale(ctx);
  const opSizeAbs = opSize * size;
  const glyph = operatorText ? op : styledChar(op, 'symbol', null);
  const ink = operatorText ? TEXT_OPERATOR_INK : (NARY_INK[op] || NARY_DEFAULT_INK);
  const measuredInk = operatorText ? null : charInk(glyph, op);
  const inkUp = (measuredInk ? measuredInk.up : ink.up) * opSizeAbs;
  const inkDown = (measuredInk ? measuredInk.down : ink.down) * opSizeAbs;
  const inkLeft = (measuredInk ? measuredInk.left : 0) * opSizeAbs;
  const inkRight = (measuredInk ? measuredInk.right : charWidth(glyph, op)) * opSizeAbs;
  const axis = mathConstant('AxisHeight', 0.258) * size;
  // Centre the sign's ink on the maths axis.
  const opDy = operatorText ? 0 : (inkUp - inkDown) / 2 - axis;
  const natural = { h: inkUp - opDy, d: inkDown + opDy };
  const opW = operatorText
    ? Math.max(textWidth(op) * opSizeAbs, 0.5 * size)
    : Math.max(charWidth(glyph, op) * opSizeAbs, 0.55 * opSizeAbs);
  const signCentre = operatorText ? opW / 2 : (inkLeft + inkRight) / 2;
  const opBox = box(opW, natural.h, natural.d, [
    { t: 'text', x: 0, y: opDy, text: glyph, size: opSizeAbs, role: operatorText ? 'function' : 'symbol', color },
  ]);
  // While editing, the limit boxes the template offers (hasSub/hasSup) and
  // the body are drawn even when empty, so the user sees where to type.
  // Finished output (editing off) is unchanged: empty slots take no room.
  const hasSub = (node.slots?.[1] || []).length > 0 || (!!ctx.editing && !!p.hasSub);
  const hasSup = (node.slots?.[2] || []).length > 0 || (!!ctx.editing && !!p.hasSup);
  const hasBody = (node.slots?.[0] || []).length > 0 || !!ctx.editing;
  // Half the font's italic correction on each side of the sign centre: the
  // upper limit moves right, the lower limit moves left.
  const italic = operatorText ? 0 : (charItalicCorrection(glyph, op) || (integral ? 0.23 : 0));
  const slant = integral ? 0.5 * italic * opSizeAbs : 0;
  const aboveBelowBodyGap = spacingOf(ctx, 'OperatorBodyGap') * 0.75 * size;
  const limitSlant = (hasSub || hasSup) ? slant : 0;
  const parts = [];
  let h = natural.h, d = natural.d;
  if (limitsMode === 'abovebelow') {
    const limW = Math.max(opW, inkRight, hasSub ? sub.w : 0, hasSup ? sup.w : 0);
    const colW = limW + 2 * limitSlant;
    const signX = colW / 2 - signCentre;
    parts.push({ box: opBox, dx: signX, dy: 0 });
    const aboveGap = spacingOf(ctx, 'LimitAboveGap') * size * spacingScale(ctx, 'LimHeight', 25);
    const belowGap = spacingOf(ctx, 'LimitBelowGap') * size * spacingScale(ctx, 'LimDepth', 100);
    const supInk = hasSup ? boxVerticalInk(sup) : null;
    const subInk = hasSub ? boxVerticalInk(sub) : null;
    // Text operators keep their shared box for the sign, but their limits
    // clear the real ink of the word (lim, max, sup, ...) instead of the
    // box's reserved ascender and descender.
    const signUp = operatorText ? textVerticalInk(op, opSizeAbs).up : natural.h;
    const signDown = operatorText ? textVerticalInk(op, opSizeAbs).down : natural.d;
    if (hasSup) {
      const descent = supInk ? supInk.down : sup.d;
      const sy = -signUp - aboveGap - descent;
      parts.push({ box: sup, dx: colW / 2 + limitSlant - sup.w / 2, dy: sy });
      h = Math.max(h, -(sy - sup.h));
    }
    if (hasSub) {
      const ascent = subInk ? subInk.up : sub.h;
      const by = signDown + belowGap + ascent;
      parts.push({ box: sub, dx: colW / 2 - limitSlant - sub.w / 2, dy: by });
      d = Math.max(d, by + sub.d);
    }
    const bodyX = colW + aboveBelowBodyGap;
    if (hasBody) {
      parts.push({ box: body, dx: bodyX, dy: 0 });
      h = Math.max(h, body.h);
      d = Math.max(d, body.d);
    }
    const comb = combine(parts);
    return box(bodyX + (hasBody ? body.w : 0), Math.max(h, comb.h), Math.max(d, comb.d), comb.ops, comb.hits, comb.containers);
  }
  // scripts mode: upper limit at the top right and lower limit at the bottom
  // right of the sign, following the slant for integrals.
  const scriptGap = spacingOf(ctx, 'LimitBesideGap') * size;
  const scriptX = Math.max(opW, inkRight) + scriptGap;
  // The factory integral placement: the upper limit starts just after the
  // sign's top hook (about 0.03 em of white between the hook and the limit's
  // stroke) and stands above the sign; the lower limit is centred under the
  // sign; the body starts 0.16 em after the furthest-right part. Display and
  // inline integrals have their own values, equal at the factory settings.
  const intStyle = display && !ctx.inline ? { hook: 'IntegralUpperGap', height: 'IntegralUpperHeight', lower: 'IntegralLowerGap', shift: 'IntegralLowerShift', body: 'IntegralBodyGap' }
    : { hook: 'IntegralInlineUpperGap', height: 'IntegralInlineUpperHeight', lower: 'IntegralInlineLowerGap', shift: 'IntegralInlineLowerShift', body: 'IntegralInlineBodyGap' };
  // The hook-gap preference is calibrated so its factory value (0.03 em)
  // keeps the limit box 0.01 em before the sign ink ends.
  const upperHookGap = (spacingOf(ctx, intStyle.hook) - 0.04) * size;
  const upperRaise = integral ? Math.max(0, spacingOf(ctx, intStyle.height) - 0.05) * size : 0;
  const lowerShift = integral ? spacingOf(ctx, intStyle.shift) * size : 0;
  const besideUpperRaise = 0;
  const besideLowerDrop = 0;
  let supDx = integral ? inkRight + upperHookGap : scriptX;
  let subDx = integral ? signCentre - limitSlant + lowerShift - sub.w / 2 : scriptX;
  // Vertical placement: beside scripts hug the sign; an integral's lower
  // limit sits below the sign's ink so a wide lower bound never crosses it.
  let supShift = Math.max(spacingOf(ctx, 'LimitMinHeight') * size, natural.h - (hasSup ? sup.h : 0) + 0.05 * size)
    + upperRaise + besideUpperRaise;
  let subShift = integral
    ? natural.d + spacingOf(ctx, intStyle.lower) * size + (hasSub ? sub.h : 0)
    : Math.max(spacingOf(ctx, 'LimitMinDepth') * size, natural.d - (hasSub ? sub.d : 0) + 0.05 * size) + besideLowerDrop;
  if (!integral && !operatorText) {
    const limitLineScale = spacingScale(ctx, 'LimLineSpacing', 100);
    supShift *= limitLineScale;
    subShift *= limitLineScale;
  }
  if (hasSub && hasSup) {
    const minGap = 0.12 * size * spacingScale(ctx, 'LimLineSpacing', 100);
    const need = sup.d + sub.h + minGap;
    // Keep the upper limit clear of the lower one only when they share a column.
    const sameColumn = integral || Math.abs(supDx - subDx) < 0.2 * size;
    if (sameColumn && supShift + subShift < need) {
      const extra = (need - (supShift + subShift)) / 2;
      supShift = Math.max(supShift, supShift + extra);
      subShift = Math.max(subShift, subShift + extra);
    }
  }
  // Shift everything right if a wide lower limit extends past the origin.
  const minDx = Math.min(0, hasSub ? subDx : 0, hasSup ? supDx : 0);
  const shiftX = -minDx;
  supDx += shiftX;
  subDx += shiftX;
  parts.push({ box: opBox, dx: shiftX, dy: 0 });
  let x = shiftX + Math.max(opW, inkRight);
  if (hasSub) { parts.push({ box: sub, dx: subDx, dy: subShift }); d = Math.max(d, subShift + sub.d); }
  if (hasSup) { parts.push({ box: sup, dx: supDx, dy: -supShift }); h = Math.max(h, supShift + sup.h); }
  // The body starts one fixed gap after whatever reaches furthest right: the
  // sign or a limit. (It used to reserve the lower limit's width beside the
  // sign as well, although an integral's lower limit sits under the sign, so
  // the gap before f(x) grew and shrank with the limits.)
  x = Math.max(x, (hasSub ? subDx + sub.w : 0), (hasSup ? supDx + sup.w : 0));
  const bodyGap = integral
    ? spacingOf(ctx, intStyle.body) * size
    : spacingOf(ctx, 'OperatorBodyGap') * size;
  if (hasBody) {
    parts.push({ box: body, dx: x + bodyGap, dy: 0 });
    h = Math.max(h, body.h);
    d = Math.max(d, body.d);
    x += bodyGap + body.w;
  } else if (hasSub || hasSup) {
    x += 0.02 * size;
  }
  const comb = combine(parts);
  return box(x, Math.max(h, comb.h), Math.max(d, comb.d), comb.ops, comb.hits, comb.containers);
}

function layoutBoxNode(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const size = ctx.size;
  const body = layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const pad = 0.16 * size;
  const stroke = 0.045 * size * spacingScale(ctx, 'BoxStrokeThick', 5);
  const w = body.w + 2 * pad, h = body.h + pad, d = body.d + pad;
  const fill = p.fill || 'transparent';
  const strokeColor = p.stroke || p.border || ctx.color || 'currentColor';
  const shape = p.shape || 'rect';
  let frame;
  if (shape === 'rounded') frame = { t: 'rect', x: 0, y: -h, w, h: h + d, rx: 0.18 * size, ry: 0.18 * size, fill, stroke: strokeColor, width: stroke };
  else if (shape === 'circle') frame = { t: 'rect', x: 0, y: -h, w, h: h + d, rx: Math.min(w, h + d) / 2, ry: Math.min(w, h + d) / 2, fill, stroke: strokeColor, width: stroke };
  else frame = { t: 'rect', x: 0, y: -h, w, h: h + d, fill, stroke: strokeColor, width: stroke };
  const parts = [{ box: box(0, 0, 0, [frame]) }, { box: body, dx: pad, dy: 0 }];
  const c = combine(parts);
  return box(w, Math.max(h, c.h), Math.max(d, c.d), c.ops, c.hits, c.containers);
}

function layoutStrike(node, ctx, parentPath, nodeIndex) {
  const p = node.props || {};
  const size = ctx.size;
  const body = layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const y = -0.28 * size;
  const color = ctx.color || 'currentColor';
  const wide = Math.max(body.w, 0.3 * size);
  const strikeScale = spacingScale(ctx, 'StrikeThruThick', 5);
  const ops = [];
  if (p.kind === 'double') {
    ops.push({ t: 'path', d: `M 0 ${y - 0.04 * size} L ${wide} ${y - 0.04 * size} M 0 ${y + 0.04 * size} L ${wide} ${y + 0.04 * size}`, stroke: color, width: 0.045 * size * strikeScale });
  } else if (p.kind === 'cross') {
    ops.push({ t: 'path', d: `M 0 ${-body.h} L ${wide} ${body.d} M 0 ${body.d} L ${wide} ${-body.h}`, stroke: color, width: 0.045 * size * strikeScale });
  } else {
    ops.push({ t: 'path', d: `M 0 ${y} L ${wide} ${y}`, stroke: color, width: 0.05 * size * strikeScale });
  }
  const c = combine([{ box: body }, { box: box(0, 0, 0, ops) }]);
  return box(Math.max(body.w, wide), c.h, c.d, c.ops, c.hits, c.containers);
}

function layoutLongdiv(node, ctx, parentPath, nodeIndex) {
  const size = ctx.size;
  const dividend = layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const divisor = layoutSequence(node.slots?.[1] || [], childCtx(ctx, nextLevel(ctx.level)), [...parentPath, { nodeIndex, slot: 1 }]);
  const pad = 0.15 * size;
  const w = Math.max(dividend.w, 1.0 * size) + 0.4 * size;
  const h = Math.max(dividend.h, 0.8 * size) + 0.25 * size;
  const d = Math.max(dividend.d, 0.2 * size);
  const x0 = divisor.w + 0.12 * size;
  const path = `M ${x0} ${0.05 * size} Q ${x0 + 0.22 * size} ${0.02 * size}, ${x0 + 0.4 * size} ${-0.18 * size} L ${x0 + 0.55 * size} ${-h} L ${x0 + w - 0.05 * size} ${-h}`;
  const parts = [
    { box: divisor, dx: 0, dy: -0.2 * size },
    { box: dividend, dx: x0 + 0.62 * size, dy: 0 },
    { box: box(0, 0, 0, [{ t: 'path', d: path, stroke: ctx.color || 'currentColor', width: 0.065 * size, fill: 'none', linejoin: 'round' }]) },
  ];
  const c = combine(parts);
  return box(x0 + w, Math.max(h, c.h), Math.max(d, c.d), c.ops, c.hits, c.containers);
}

function layoutMixed(node, ctx, parentPath, nodeIndex) {
  const size = ctx.size;
  const whole = layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
  const f = layoutFrac(A.frac(node.slots?.[1] || [], node.slots?.[2] || [], 'bar'), ctx, parentPath, nodeIndex);
  // Note: direct frac layout path would conflict with mixed slots; use slot paths by re-laying out.
  const num = layoutSequence(node.slots?.[1] || [], childCtx(ctx, fracLevel(ctx.level)), [...parentPath, { nodeIndex, slot: 1 }]);
  const den = layoutSequence(node.slots?.[2] || [], childCtx(ctx, fracLevel(ctx.level)), [...parentPath, { nodeIndex, slot: 2 }]);
  const axis = mathConstant('AxisHeight', 0.258) * size;
  const barT = 0.05 * size * spacingScale(ctx, 'FractBarThick', 5);
  const baseGap = spacingOf(ctx, 'FractionGap') * 0.8 * size * spacingScale(ctx, 'FractGap', 8);
  const numGap = baseGap * spacingScale(ctx, 'NumerHeight', 35);
  const denGap = baseGap * spacingScale(ctx, 'DenomDepth', 100);
  const pad = spacingOf(ctx, 'FractionPad') * (10 / 14) * size * spacingScale(ctx, 'FractBarOver', 8);
  const fw = Math.max(num.w, den.w) + 2 * pad;
  const numY = -(axis + barT / 2 + numGap + num.d), denY = -axis + barT / 2 + denGap + den.h;
  const bar = { t: 'rule', x: whole.w + 0.06 * size, y: -axis - barT / 2, w: fw, h: barT, color: ctx.color || 'currentColor' };
  const parts = [
    { box: whole, dx: 0, dy: 0 },
    { box: num, dx: whole.w + 0.06 * size + (fw - num.w) / 2, dy: numY },
    { box: den, dx: whole.w + 0.06 * size + (fw - den.w) / 2, dy: denY },
    { box: box(0, 0, 0, [bar]) },
  ];
  const c = combine(parts);
  return box(whole.w + 0.06 * size + fw, Math.max(c.h, whole.h), Math.max(c.d, whole.d), c.ops, c.hits, c.containers);
}

// ---------------------------------------------------------------------------
// Chemistry layouts
// ---------------------------------------------------------------------------
function moleculeAdjacency(graph) {
  const adj = Array.from({ length: graph.atoms.length }, () => []);
  graph.bonds.forEach((bond, idx) => {
    adj[bond.a].push({ to: bond.b, idx, bond });
    adj[bond.b].push({ to: bond.a, idx, bond });
  });
  for (const list of adj) list.sort((a, b) => a.idx - b.idx);
  return adj;
}

function collectSideAtoms(adj, start, blockedBond, forbidden) {
  const seen = new Set([start]);
  const queue = [start];
  const comp = [];
  while (queue.length) {
    const u = queue.shift();
    comp.push(u);
    for (const { to, idx } of adj[u]) {
      if (idx === blockedBond || seen.has(to)) continue;
      if (forbidden.has(to)) return null;
      seen.add(to);
      queue.push(to);
    }
  }
  return comp;
}

function reflectAcrossLine(positions, ids, a, b) {
  const dx = positions[b].x - positions[a].x;
  const dy = positions[b].y - positions[a].y;
  const len2 = dx * dx + dy * dy || 1;
  for (const id of ids) {
    const px = positions[id].x - positions[a].x;
    const py = positions[id].y - positions[a].y;
    const t = (px * dx + py * dy) / len2;
    const qx = positions[a].x + t * dx;
    const qy = positions[a].y + t * dy;
    positions[id].x = 2 * qx - positions[id].x;
    positions[id].y = 2 * qy - positions[id].y;
  }
}

function relaxDoubleBondGeometry(graph, positions) {
  const adj = moleculeAdjacency(graph);
  const sideOf = (u, v, p) => Math.sign(
    (positions[v].x - positions[u].x) * (p.y - positions[u].y) -
    (positions[v].y - positions[u].y) * (p.x - positions[u].x),
  );
  const directionalSubstituent = (atomId, otherEnd, doubleIdx) => {
    for (const { to, idx, bond } of adj[atomId]) {
      if (idx === doubleIdx || to === otherEnd) continue;
      if (bond.stereo === '/' || bond.stereo === '\\') {
        const hint = (bond.a === atomId ? 1 : -1) * (bond.stereo === '/' ? 1 : -1);
        return { atom: to, hint };
      }
    }
    return null;
  };
  for (let pass = 0; pass < 3; pass++) {
    let changed = false;
    graph.bonds.forEach((bond, idx) => {
      if (bond.order !== 2) return;
      const u = bond.a;
      const v = bond.b;
      const sx = directionalSubstituent(u, v, idx);
      const sy = directionalSubstituent(v, u, idx);
      if (!sx || !sy) return;
      const desiredCis = sx.hint === sy.hint;
      const sideX = sideOf(u, v, positions[sx.atom]);
      const sideY = sideOf(u, v, positions[sy.atom]);
      if (sideX !== 0 && sideY !== 0 && (sideX * sideY > 0) === desiredCis) return;
      const compX = collectSideAtoms(adj, sx.atom, idx, new Set([v]));
      const compY = collectSideAtoms(adj, sy.atom, idx, new Set([u]));
      const target = compX && compY ? (compX.length <= compY.length ? compX : compY) : (compX || compY);
      if (!target) return;
      reflectAcrossLine(positions, target, u, v);
      changed = true;
    });
    if (!changed) break;
  }
}

function graphComponents(graph) {
  const adj = moleculeAdjacency(graph);
  const seen = new Set();
  const components = [];
  for (let start = 0; start < graph.atoms.length; start++) {
    if (seen.has(start)) continue;
    const comp = [];
    const queue = [start];
    seen.add(start);
    while (queue.length) {
      const u = queue.shift();
      comp.push(u);
      for (const { to } of adj[u]) {
        if (seen.has(to)) continue;
        seen.add(to);
        queue.push(to);
      }
    }
    components.push(comp.sort((a, b) => a - b));
  }
  return components;
}

function graphRings(graph, adj, allowed) {
  const rings = new Map();
  const maxSize = 8;
  const starts = [...allowed].sort((a, b) => a - b);
  for (const start of starts) {
    if (rings.size >= 24) break;
    const path = [start];
    const used = new Set([start]);
    const walk = (u) => {
      if (path.length > maxSize || rings.size >= 24) return;
      for (const { to: v } of adj[u]) {
        if (!allowed.has(v)) continue;
        if (v === start && path.length >= 3) {
          const key = [...path].sort((a, b) => a - b).join(',');
          if (!rings.has(key)) rings.set(key, [...path]);
        } else if (v > start && !used.has(v) && path.length < maxSize) {
          used.add(v);
          path.push(v);
          walk(v);
          path.pop();
          used.delete(v);
        }
      }
    };
    walk(start);
  }
  return [...rings.values()].sort((a, b) => Math.min(...a) - Math.min(...b) || a.length - b.length);
}

function placeChainAtom(parent, child, graph, pos, adj, allowed) {
  const P = pos[parent];
  if (!P) return;
  const used = [];
  for (const { to } of adj[parent]) {
    if (to === child || !pos[to] || (allowed && !allowed.has(to))) continue;
    used.push(Math.atan2(pos[to].y - P.y, pos[to].x - P.x));
  }
  const bond = graph.bonds.find(b => (b.a === parent && b.b === child) || (b.b === parent && b.a === child));
  const preferred = [];
  if (bond && bond.order === 3 && used.length) {
    preferred.push(used[0] + Math.PI);
  } else if (used.length === 1) {
    preferred.push(used[0] + (2 * Math.PI) / 3, used[0] - (2 * Math.PI) / 3);
  } else if (used.length === 2) {
    const mid = Math.atan2(Math.sin(used[0]) + Math.sin(used[1]), Math.cos(used[0]) + Math.cos(used[1]));
    preferred.push(mid + Math.PI, mid + Math.PI / 3, mid - Math.PI / 3);
  }
  const candidates = [];
  for (let k = 0; k < 24; k++) {
    const angle = (k * Math.PI) / 12;
    let minSep = Math.PI;
    for (const u of used) {
      let d = Math.abs(angle - u);
      d = Math.min(d, 2 * Math.PI - d);
      minSep = Math.min(minSep, d);
    }
    if (used.length && minSep < Math.PI / 3 - 1e-6) continue;
    const x = P.x + Math.cos(angle);
    const y = P.y + Math.sin(angle);
    let clearance = 4;
    for (let j = 0; j < graph.atoms.length; j++) {
      if (j === parent || !pos[j] || (allowed && !allowed.has(j))) continue;
      clearance = Math.min(clearance, Math.hypot(x - pos[j].x, y - pos[j].y));
    }
    let preference = 0;
    for (const pref of preferred) {
      let d = Math.abs(angle - pref);
      d = Math.min(d, 2 * Math.PI - d);
      preference = Math.max(preference, Math.max(0, 1 - d / 0.35));
    }
    candidates.push({ angle, score: clearance + preference * 0.6, order: k });
  }
  candidates.sort((a, b) => b.score - a.score || a.order - b.order);
  const chosen = candidates[0].angle;
  pos[child] = { x: P.x + Math.cos(chosen), y: P.y + Math.sin(chosen) };
}

function placeRingPolygon(ring, pos, anchor) {
  const n = ring.length;
  const sideLength = anchor && anchor.sideLength ? anchor.sideLength : 1;
  const radius = sideLength / (2 * Math.sin(Math.PI / n));
  if (anchor && anchor.center) {
    const { center, startAngle, angleStep } = anchor;
    const idx = ring.indexOf(anchor.pivot);
    for (let k = 0; k < n; k++) {
      const id = ring[(idx + k) % n];
      if (pos[id]) continue;
      const angle = startAngle + k * angleStep;
      pos[id] = { x: center.x + Math.cos(angle) * radius, y: center.y + Math.sin(angle) * radius };
    }
    return true;
  }
  for (let k = 0; k < n; k++) {
    const angle = -Math.PI / 2 + (2 * Math.PI * k) / n;
    pos[ring[k]] = { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius };
  }
  return true;
}

function placeRingFromPlaced(ring, pos, graph, adj, allowed) {
  const n = ring.length;
  const shared = ring.filter(id => pos[id]);
  if (!shared.length || shared.length === n) return false;
  if (shared.length === 1) {
    const pivot = shared[0];
    const P = pos[pivot];
    let dx = 0;
    let dy = 0;
    for (const { to } of adj[pivot]) {
      if (!pos[to] || !allowed.has(to)) continue;
      dx += P.x - pos[to].x;
      dy += P.y - pos[to].y;
    }
    let len = Math.hypot(dx, dy);
    if (len < 1e-6) { dx = 1; dy = 0; len = 1; }
    const radius = 1 / (2 * Math.sin(Math.PI / n));
    const center = { x: P.x + (dx / len) * radius, y: P.y + (dy / len) * radius };
    const startAngle = Math.atan2(P.y - center.y, P.x - center.x);
    return placeRingPolygon(ring, pos, {
      pivot,
      center,
      startAngle,
      angleStep: (2 * Math.PI) / n,
    });
  }
  let pairIndex = -1;
  for (let i = 0; i < n; i++) {
    if (pos[ring[i]] && pos[ring[(i + 1) % n]]) { pairIndex = i; break; }
  }
  if (pairIndex === -1) return false;
  const idP = ring[pairIndex];
  const idQ = ring[(pairIndex + 1) % n];
  const P = pos[idP];
  const Q = pos[idQ];
  const ex = Q.x - P.x;
  const ey = Q.y - P.y;
  const sideLength = Math.hypot(ex, ey);
  if (sideLength < 1e-6) return false;
  const apothem = sideLength / (2 * Math.tan(Math.PI / n));
  const mx = (P.x + Q.x) / 2;
  const my = (P.y + Q.y) / 2;
  const nx = -ey / sideLength;
  const ny = ex / sideLength;
  let rx = 0;
  let ry = 0;
  let rc = 0;
  const inRing = new Set(ring);
  for (const id of allowed) {
    if (!pos[id] || inRing.has(id)) continue;
    rx += pos[id].x;
    ry += pos[id].y;
    rc++;
  }
  const c1 = { x: mx + nx * apothem, y: my + ny * apothem };
  const c2 = { x: mx - nx * apothem, y: my - ny * apothem };
  let center = c1;
  if (rc > 0) {
    const refX = rx / rc;
    const refY = ry / rc;
    center = Math.hypot(c1.x - refX, c1.y - refY) >= Math.hypot(c2.x - refX, c2.y - refY) ? c1 : c2;
  }
  const angleP = Math.atan2(P.y - center.y, P.x - center.x);
  const angleQ = Math.atan2(Q.y - center.y, Q.x - center.x);
  let delta = angleQ - angleP;
  while (delta > Math.PI) delta -= 2 * Math.PI;
  while (delta < -Math.PI) delta += 2 * Math.PI;
  const angleStep = (delta >= 0 ? 1 : -1) * (2 * Math.PI) / n;
  const radius = sideLength / (2 * Math.sin(Math.PI / n));
  for (let k = 2; k < n; k++) {
    const id = ring[(pairIndex + k) % n];
    if (pos[id]) continue;
    const angle = angleP + k * angleStep;
    pos[id] = { x: center.x + Math.cos(angle) * radius, y: center.y + Math.sin(angle) * radius };
  }
  return true;
}

function moleculePositions(graph) {
  const n = graph.atoms.length;
  if (!n) return [];
  const adj = moleculeAdjacency(graph);
  const components = graphComponents(graph);
  const allRings = graphRings(graph, adj, new Set(graph.atoms.map(a => a.id)));
  const pos = new Array(n).fill(null);
  let cursorX = 0;
  for (const comp of components) {
    const allowed = new Set(comp);
    const rings = allRings.filter(ring => allowed.has(ring[0]));
    const local = new Array(n).fill(null);
    if (rings.length) {
      placeRingPolygon(rings[0], local);
      let progress = true;
      while (progress) {
        progress = false;
        for (const ring of rings) {
          if (ring.every(id => local[id])) continue;
          if (ring.some(id => local[id])) {
            if (placeRingFromPlaced(ring, local, graph, adj, allowed)) progress = true;
            continue;
          }
          let anchored = false;
          for (const id of ring) {
            for (const { to } of adj[id]) {
              if (!allowed.has(to) || !local[to]) continue;
              placeChainAtom(to, id, graph, local, adj, allowed);
              if (placeRingFromPlaced(ring, local, graph, adj, allowed)) progress = true;
              anchored = true;
              break;
            }
            if (anchored) break;
          }
        }
      }
    }
    const queue = comp.filter(id => local[id]);
    if (!queue.length) {
      local[comp[0]] = { x: 0, y: 0 };
      queue.push(comp[0]);
    }
    for (let qi = 0; qi < queue.length; qi++) {
      const u = queue[qi];
      for (const { to } of adj[u]) {
        if (!allowed.has(to) || local[to]) continue;
        placeChainAtom(u, to, graph, local, adj, allowed);
        queue.push(to);
      }
    }
    let minX = Infinity;
    let maxX = -Infinity;
    for (const id of comp) {
      const p = local[id] || { x: 0, y: 0 };
      local[id] = p;
      minX = Math.min(minX, p.x);
      maxX = Math.max(maxX, p.x);
    }
    const shift = cursorX - minX;
    for (const id of comp) pos[id] = { x: local[id].x + shift, y: local[id].y };
    cursorX = maxX + shift + 0.75;
  }
  relaxDoubleBondGeometry(graph, pos);
  return pos;
}

function assignStereoBonds(graph) {
  const map = new Map();
  const adj = moleculeAdjacency(graph);
  for (const atom of graph.atoms) {
    if (!atom.chirality) continue;
    const incident = adj[atom.id];
    const order = atom.neighbors && atom.neighbors.length ? atom.neighbors : incident.map(e => e.to);
    const ordered = [];
    for (const neighbor of order) {
      const entry = incident.find(e => e.to === neighbor && !ordered.includes(e));
      if (entry) ordered.push(entry);
    }
    for (const entry of incident) if (!ordered.includes(entry)) ordered.push(entry);
    if (ordered.length < 3) continue;
    const wedgeFirst = atom.chirality === '@';
    const last = ordered[ordered.length - 1];
    if (!map.has(last.idx)) map.set(last.idx, { style: wedgeFirst ? 'wedge' : 'hash', center: atom.id });
    if (ordered.length >= 4) {
      const second = ordered[ordered.length - 2];
      if (!map.has(second.idx)) map.set(second.idx, { style: wedgeFirst ? 'hash' : 'wedge', center: atom.id });
    }
  }
  return map;
}

function atomLabelRadius(atom, size) {
  const visible = atom.element !== 'C' || atom.charge || atom.isotope != null || atom.wildcard;
  if (!visible) {
    if (atom.hydrogens != null && atom.hydrogens > 0) return 0.2 * size;
    return 0.05 * size;
  }
  const label = atom.element === '*' ? '*' : atom.element;
  return Math.min(0.42 * size, textWidth(label) * 0.4 * size + 0.06 * size);
}

function wedgePath(tip, wide, nx, ny, size) {
  const tipW = 0.015 * size;
  const wideW = 0.085 * size;
  const p1 = [tip.x + nx * tipW, tip.y + ny * tipW];
  const p2 = [wide.x + nx * wideW, wide.y + ny * wideW];
  const p3 = [wide.x - nx * wideW, wide.y - ny * wideW];
  const p4 = [tip.x - nx * tipW, tip.y - ny * tipW];
  return `M ${p1[0]} ${p1[1]} L ${p2[0]} ${p2[1]} L ${p3[0]} ${p3[1]} L ${p4[0]} ${p4[1]} Z`;
}

function hashPath(tip, wide, nx, ny, size) {
  const segments = 6;
  const dx = wide.x - tip.x;
  const dy = wide.y - tip.y;
  let d = '';
  for (let k = 1; k <= segments; k++) {
    const t = k / (segments + 0.4);
    const cx = tip.x + dx * t;
    const cy = tip.y + dy * t;
    const half = (0.018 + 0.068 * (k / segments)) * size;
    d += `M ${cx + nx * half} ${cy + ny * half} L ${cx - nx * half} ${cy - ny * half} `;
  }
  return d.trim();
}

function layoutGraphBox(graph, ctx) {
  const size = ctx.size;
  const color = ctx.color || 'currentColor';
  const n = graph.atoms.length;
  if (!n) return box(0, 0, 0);
  const pos = moleculePositions(graph);
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of pos) {
    minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x);
    minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
  }
  let bondTotal = 0;
  let bondCount = 0;
  for (const b of graph.bonds) {
    bondTotal += Math.hypot(pos[b.b].x - pos[b.a].x, pos[b.b].y - pos[b.a].y);
    bondCount++;
  }
  const averageBond = bondCount ? bondTotal / bondCount : 1;
  const unit = averageBond > 1e-3 ? (0.95 * size) / averageBond : 0.8 * size;
  const leftPad = 0.32 * size;
  const midY = (minY + maxY) / 2;
  const pts = pos.map(p => ({
    x: (p.x - minX) * unit + leftPad,
    y: (p.y - midY) * unit,
  }));

  const ops = [];
  const stereoMap = assignStereoBonds(graph);
  const radii = graph.atoms.map(atom => atomLabelRadius(atom, size));

  graph.bonds.forEach((bond, idx) => {
    const a = pts[bond.a];
    const z = pts[bond.b];
    if (!a || !z) return;
    const dx = z.x - a.x;
    const dy = z.y - a.y;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const nx = -uy;
    const ny = ux;
    const shortenA = Math.min(radii[bond.a], len * 0.45);
    const shortenB = Math.min(radii[bond.b], len * 0.45);
    const start = { x: a.x + ux * shortenA, y: a.y + uy * shortenA };
    const end = { x: z.x - ux * shortenB, y: z.y - uy * shortenB };
    const stereo = stereoMap.get(idx);
    if (stereo) {
      const tipIsA = stereo.center === bond.a;
      const tip = tipIsA ? start : end;
      const wide = tipIsA ? end : start;
      if (stereo.style === 'wedge') {
        ops.push({
          t: 'path', d: wedgePath(tip, wide, nx, ny, size),
          fill: color, stroke: 'none', role: 'stereo-wedge', bond: idx,
        });
      } else {
        ops.push({
          t: 'path', d: hashPath(tip, wide, nx, ny, size),
          stroke: color, width: 0.042 * size, fill: 'none', linecap: 'round',
          role: 'stereo-hash', bond: idx,
        });
      }
      return;
    }
    const order = bond.order === 4 ? 1 : bond.order;
    const offsets = order === 1 ? [0] : order === 2 ? [-0.055 * size, 0.055 * size] : [-0.085 * size, 0, 0.085 * size];
    for (const off of offsets) {
      const sx = start.x + nx * off;
      const sy = start.y + ny * off;
      const ex = end.x + nx * off;
      const ey = end.y + ny * off;
      ops.push({
        t: 'path', d: `M ${sx} ${sy} L ${ex} ${ey}`,
        stroke: color, width: (order === 1 ? 0.052 : 0.046) * size,
        linecap: 'round', role: 'bond', bond: idx, order: bond.order,
      });
    }
  });

  if (graph.bonds.some(b => b.order === 4)) {
    for (const ring of findAromaticRings(graph)) {
      const ringPts = ring.atoms.map(id => pts[id]).filter(Boolean);
      if (ringPts.length < 5) continue;
      const cx = ringPts.reduce((sum, p) => sum + p.x, 0) / ringPts.length;
      const cy = ringPts.reduce((sum, p) => sum + p.y, 0) / ringPts.length;
      let minEdge = Infinity;
      for (let i = 0; i < ringPts.length; i++) {
        const p = ringPts[i];
        const q = ringPts[(i + 1) % ringPts.length];
        const vx = q.x - p.x;
        const vy = q.y - p.y;
        const segLen = Math.hypot(vx, vy) || 1;
        const dist = Math.abs(vx * (cy - p.y) - vy * (cx - p.x)) / segLen;
        minEdge = Math.min(minEdge, dist);
      }
      const radius = minEdge * 0.58;
      if (Number.isFinite(radius) && radius > 0.07 * size) {
        ops.push({
          t: 'circle', x: cx, y: cy, r: radius,
          stroke: color, width: 0.035 * size, fill: 'none',
          role: 'aromatic-ring', atoms: [...ring.atoms],
        });
      }
    }
  }

  for (let i = 0; i < n; i++) {
    const atom = graph.atoms[i];
    const p = pts[i];
    const el = atom.element;
    const label = el === '*' ? '*' : el;
    const showEl = el !== 'C' || atom.charge || atom.isotope != null || atom.wildcard;
    const textSize = 0.8 * size;
    let labelW = 0;
    if (showEl) {
      labelW = textWidth(label) * textSize;
      ops.push({
        t: 'text', x: p.x - labelW / 2, y: p.y + 0.28 * size,
        text: label, size: textSize, role: 'chem', color, atom: i,
        atomX: p.x, atomY: p.y,
      });
    }
    if (atom.hydrogens != null && atom.hydrogens > 0) {
      const hs = atom.hydrogens === 1 ? 'H' : `H${atom.hydrogens}`;
      const hSize = 0.64 * size;
      const hx = showEl ? p.x + labelW / 2 + 0.02 * size : p.x + 0.08 * size;
      ops.push({
        t: 'text', x: hx, y: p.y + 0.28 * size,
        text: hs, size: hSize, role: 'chem', color, atom: i, hydrogens: true,
        atomX: p.x, atomY: p.y,
      });
    }
    if (atom.isotope != null) {
      const iso = String(atom.isotope);
      const isoSize = 0.5 * size;
      ops.push({
        t: 'text', x: p.x - labelW / 2 - textWidth(iso) * isoSize - 0.01 * size,
        y: p.y - 0.18 * size, text: iso, size: isoSize, role: 'chem', color, atom: i, isotope: true,
      });
    }
    if (atom.charge) {
      const ct = `${Math.abs(atom.charge) > 1 ? Math.abs(atom.charge) : ''}${atom.charge > 0 ? '+' : '−'}`;
      const cSize = 0.58 * size;
      const baseX = showEl ? p.x + labelW / 2 + 0.01 * size : p.x + 0.08 * size;
      ops.push({
        t: 'text', x: baseX, y: p.y - 0.24 * size,
        text: ct, size: cSize, role: 'chem', color, atom: i, charge: true,
      });
    }
  }

  let maxRight = maxX + (0.32 * size);
  let topEdge = -0.75 * size;
  let bottomEdge = 0.62 * size;
  for (const p of pts) {
    maxRight = Math.max(maxRight, p.x + 0.38 * size);
    topEdge = Math.min(topEdge, p.y - 0.75 * size);
    bottomEdge = Math.max(bottomEdge, p.y + 0.62 * size);
  }
  for (const unit of graph.repeats || []) {
    const unitPts = unit.atoms.map(id => pts[id]).filter(Boolean);
    if (!unitPts.length) continue;
    const x0 = Math.min(...unitPts.map(p => p.x)) - 0.22 * size;
    const x1 = Math.max(...unitPts.map(p => p.x)) + 0.22 * size;
    const y0 = Math.min(...unitPts.map(p => p.y)) - 0.32 * size;
    const y1 = Math.max(...unitPts.map(p => p.y)) + 0.38 * size;
    const tick = 0.1 * size;
    ops.push({
      t: 'path',
      d: `M ${x0 + tick} ${y0} L ${x0} ${y0} L ${x0} ${y1} L ${x0 + tick} ${y1}`,
      stroke: color, width: 0.04 * size, fill: 'none', linecap: 'round', linejoin: 'round',
      role: 'polymer-bracket', side: 'left',
    });
    ops.push({
      t: 'path',
      d: `M ${x1 - tick} ${y0} L ${x1} ${y0} L ${x1} ${y1} L ${x1 - tick} ${y1}`,
      stroke: color, width: 0.04 * size, fill: 'none', linecap: 'round', linejoin: 'round',
      role: 'polymer-bracket', side: 'right',
    });
    const cSize = 0.62 * size;
    const countText = String(unit.count);
    ops.push({
      t: 'text', x: x1 + 0.08 * size, y: y1 + 0.02 * size,
      text: countText, size: cSize, role: 'chem', color, repeat: true,
    });
    maxRight = Math.max(maxRight, x1 + 0.08 * size + textWidth(countText) * cSize + 0.08 * size);
    topEdge = Math.min(topEdge, y0);
    bottomEdge = Math.max(bottomEdge, y1);
  }

  const result = box(maxRight, Math.max(0.3 * size, -topEdge), Math.max(0.3 * size, bottomEdge), ops);
  result.chem = {
    kind: 'molecule',
    atoms: pts.map((p, id) => ({
      id,
      element: graph.atoms[id].element,
      x: p.x,
      y: p.y,
      chirality: graph.atoms[id].chirality,
    })),
    bonds: graph.bonds.map((b, idx) => ({ ...b, index: idx })),
    repeats: (graph.repeats || []).map(unit => ({ ...unit, atoms: [...unit.atoms] })),
  };
  return result;
}

function layoutPlusBox(ctx) {
  const size = ctx.size;
  const color = ctx.color || 'currentColor';
  const w = textWidth('+') * 0.85 * size;
  return box(w, 0.52 * size, 0.08 * size, [
    { t: 'text', x: 0, y: 0, text: '+', size: 0.85 * size, role: 'chem', color },
  ]);
}

function arrowStrokeBox(kind, width, ctx) {
  const size = ctx.size;
  const color = ctx.color || 'currentColor';
  const y = -0.28 * size;
  const x0 = 0;
  const x1 = width;
  const headLen = 0.16 * size;
  const headHalf = 0.075 * size;
  let d = `M ${x0} ${y} L ${x1} ${y}`;
  d += ` M ${x1 - headLen} ${y - headHalf} L ${x1} ${y} L ${x1 - headLen} ${y + headHalf}`;
  if (kind === 'resonance') {
    d += ` M ${x0 + headLen} ${y - headHalf} L ${x0} ${y} L ${x0 + headLen} ${y + headHalf}`;
  }
  return box(width, 0.32 * size, 0.34 * size, [
    {
      t: 'path', d, stroke: color, width: 0.045 * size, fill: 'none',
      linecap: 'round', linejoin: 'round',
      role: kind === 'reaction' ? 'reaction-arrow' : 'resonance-arrow',
    },
  ]);
}

function layoutSideBox(graphs, ctx) {
  if (!graphs.length) return box(0, 0, 0);
  if (graphs.length === 1) return layoutGraphBox(graphs[0], ctx);
  const size = ctx.size;
  const gap = 0.12 * size;
  const parts = [];
  let x = 0;
  graphs.forEach((graph, index) => {
    const b = layoutGraphBox(graph, ctx);
    if (index > 0) {
      const plus = layoutPlusBox(ctx);
      parts.push({ box: plus, dx: x + gap, dy: (plus.h - plus.d) / 2 });
      x += gap + plus.w + gap;
    }
    parts.push({ box: b, dx: x, dy: (b.h - b.d) / 2 });
    x += b.w;
  });
  return combine(parts);
}

function layoutReactionBox(reaction, ctx) {
  const size = ctx.size;
  const left = layoutSideBox(reaction.reactants, ctx);
  const right = layoutSideBox(reaction.products, ctx);
  const arrowW = Math.max(1.0 * size, 0.85 * size);
  const gap = 0.22 * size;
  const arrow = arrowStrokeBox('reaction', arrowW, ctx);
  let combined = combine([
    { box: left, dx: 0, dy: (left.h - left.d) / 2 },
    { box: arrow, dx: left.w + gap, dy: 0 },
    { box: right, dx: left.w + gap + arrowW + gap, dy: (right.h - right.d) / 2 },
  ]);
  if (reaction.reagents && reaction.reagents.length) {
    const reagentCtx = { ...ctx, size: size * 0.62 };
    const reagents = layoutSideBox(reaction.reagents, reagentCtx);
    const ax = left.w + gap + (arrowW - reagents.w) / 2;
    const reagentShift = -0.44 * size - reagents.d;
    combined = combine([
      { box: combined, dx: 0, dy: 0 },
      { box: reagents, dx: Math.max(0, ax), dy: reagentShift },
    ]);
  }
  combined.chem = { kind: 'reaction', reactants: reaction.reactants.length, products: reaction.products.length, reagents: reaction.reagents.length };
  return combined;
}

function layoutResonanceBox(graphs, ctx) {
  const size = ctx.size;
  const arrowW = 0.85 * size;
  const gap = 0.16 * size;
  const parts = [];
  let x = 0;
  graphs.forEach((graph, index) => {
    const b = layoutGraphBox(graph, ctx);
    if (index > 0) {
      const arrow = arrowStrokeBox('resonance', arrowW, ctx);
      parts.push({ box: arrow, dx: x + gap, dy: 0 });
      x += gap + arrowW + gap;
    }
    parts.push({ box: b, dx: x, dy: (b.h - b.d) / 2 });
    x += b.w;
  });
  const combined = combine(parts);
  combined.chem = { kind: 'resonance', forms: graphs.length };
  return combined;
}

function layoutMolecule(node, ctx) {
  const raw = String(node.props?.smiles || '').trim();
  if (!raw) return layoutText(A.text('', 'chem'), ctx);
  try {
    if (isSmilesReaction(raw)) {
      return layoutReactionBox(parseSmilesReaction(raw), ctx);
    }
    const forms = splitResonanceSmiles(raw);
    if (forms.length > 1) {
      return layoutResonanceBox(forms.map(part => parseSmiles(part)), ctx);
    }
    return layoutGraphBox(parseSmiles(raw), ctx);
  } catch {
    return layoutText(A.text(raw, 'chem'), ctx);
  }
}

function layoutOrbital(node, ctx) {
  const size = ctx.size;
  let cfg;
  try { cfg = parseElectronConfig(node.props?.config || '1s2 2s2 2p3'); }
  catch { return layoutText(A.text(node.props?.config || '', 'chem'), ctx); }
  const boxSize = 0.46 * size, gap = 0.07 * size, groupGap = 0.28 * size;
  const color = ctx.color || 'currentColor';
  const ops = [];
  let x = 0.1 * size;
  const baseY = -0.75 * size;
  for (const sub of cfg.subshells) {
    const groupW = sub.boxes.length * boxSize + (sub.boxes.length - 1) * gap;
    ops.push({ t: 'text', x: x + groupW / 2 - textWidth(sub.label) * size * 0.34 / 2, y: -1.08 * size, text: sub.label, size: size * 0.62, role: 'chem', color });
    sub.boxes.forEach((b, i) => {
      const bx = x + i * (boxSize + gap);
      ops.push({ t: 'rect', x: bx, y: baseY, w: boxSize, h: boxSize, fill: 'none', stroke: color, width: 0.04 * size });
      if (b.up) ops.push({ t: 'path', d: `M ${bx + boxSize / 2} ${baseY + boxSize * 0.84} L ${bx + boxSize / 2} ${baseY + boxSize * 0.16} M ${bx + boxSize / 2 - 0.08 * size} ${baseY + boxSize * 0.34} L ${bx + boxSize / 2} ${baseY + boxSize * 0.16} L ${bx + boxSize / 2 + 0.08 * size} ${baseY + boxSize * 0.34}`, stroke: color, width: 0.04 * size, linecap: 'round', linejoin: 'round' });
      if (b.down) ops.push({ t: 'path', d: `M ${bx + boxSize / 2} ${baseY + boxSize * 0.16} L ${bx + boxSize / 2} ${baseY + boxSize * 0.84} M ${bx + boxSize / 2 - 0.08 * size} ${baseY + boxSize * 0.66} L ${bx + boxSize / 2} ${baseY + boxSize * 0.84} L ${bx + boxSize / 2 + 0.08 * size} ${baseY + boxSize * 0.66}`, stroke: color, width: 0.04 * size, linecap: 'round', linejoin: 'round' });
    });
    x += groupW + groupGap;
  }
  return box(x + 0.1 * size, 1.2 * size, 0.18 * size, ops);
}

function layoutLewis(node, ctx) {
  const size = ctx.size;
  let info;
  try { info = lewisStructure(node.props?.element || 'O'); }
  catch { return layoutText(A.text(node.props?.element || '?', 'chem'), ctx); }
  const color = ctx.color || 'currentColor';
  const sym = info.element;
  const w = Math.max(0.75 * size, textWidth(sym) * size + 0.25 * size);
  const h = 0.55 * size, d = 0.08 * size;
  const ops = [{ t: 'text', x: (w - textWidth(sym) * size) / 2, y: 0, text: sym, size, role: 'chem', color }];
  const dots = info.dots;
  const positions = [
    [-0.06 * size, -h - 0.08 * size], [0, -h - 0.08 * size],
    [w + 0.08 * size, -0.25 * size], [w + 0.08 * size, -0.08 * size],
    [w * 0.65, 0.14 * size], [w * 0.35, 0.14 * size],
    [-0.08 * size, -0.25 * size], [-0.08 * size, -0.08 * size],
  ];
  // Distribute unpaired first (Hund-like): top, right, bottom, left, then pairs.
  const slots = [0, 2, 4, 6, 1, 3, 5, 7];
  for (let i = 0; i < Math.min(dots, 8); i++) {
    const [dx, dy] = positions[slots[i]];
    ops.push({ t: 'circle', x: dx, y: dy, r: 0.045 * size, color, fill: color });
  }
  return box(w + 0.16 * size, h + 0.16 * size, d + 0.12 * size, ops);
}

function layoutTemplate(node, ctx, parentPath) {
  const t = node.template;
  const p = node.props || {};
  switch (t) {
    case 'frac': return null; // handled with index
    case 'chem-formula':
    case 'chem-equation': {
      // lay out wrapped chemistry nodes as a sequence using a synthetic slot path
      return layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex: 0, slot: 0 }]);
    }
    default: return null;
  }
}

// ---------------------------------------------------------------------------
// Main dispatcher
// ---------------------------------------------------------------------------
function layoutNode(node, ctx, nodeIndex = 0, parentPath = []) {
  if (!node) return box(0, 0, 0);
  switch (node.type) {
    case 'char': return layoutChar(node, ctx);
    case 'text': return layoutText(node, ctx);
    case 'space': return layoutSpace(node, ctx);
    case 'row': return layoutSequence(node.children || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
    case 'template':
      switch (node.template) {
        case 'frac': return layoutFrac(node, ctx, parentPath, nodeIndex);
        case 'mixed': return layoutMixed(node, ctx, parentPath, nodeIndex);
        case 'binom': return layoutBinom(node, ctx, parentPath, nodeIndex);
        case 'root': return layoutRoot(node, ctx, parentPath, nodeIndex);
        case 'longdiv': return layoutLongdiv(node, ctx, parentPath, nodeIndex);
        case 'scripts': return layoutScripts(node, ctx, parentPath, nodeIndex);
        case 'nary': return layoutNary(node, ctx, parentPath, nodeIndex);
        case 'style': {
          const lvl = node.props?.level || 'D';
          return layoutSequence(node.slots?.[0] || [], childCtx(ctx, lvl), [...parentPath, { nodeIndex, slot: 0 }]);
        }
        case 'fence': return layoutFence(node, ctx, parentPath, nodeIndex);
        case 'cases': return layoutCases(node, ctx, parentPath, nodeIndex);
        case 'accent': return layoutAccent(node, ctx, parentPath, nodeIndex);
        case 'overunder': return layoutOverunder(node, ctx, parentPath, nodeIndex);
        case 'arrow': return layoutArrow(node, ctx, parentPath, nodeIndex);
        case 'box': return layoutBoxNode(node, ctx, parentPath, nodeIndex);
        case 'strike': return layoutStrike(node, ctx, parentPath, nodeIndex);
        case 'space': return layoutSpace(node, ctx);
        case 'phantom': {
          const b = layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
          return box(b.w, b.h, b.d, [], b.hits, b.containers);
        }
        case 'chem-formula':
        case 'chem-equation':
          return layoutSequence(node.slots?.[0] || [], ctx, [...parentPath, { nodeIndex, slot: 0 }]);
        default:
          return layoutSequence((node.slots || []).flat(), ctx, parentPath);
      }
    case 'fence': return layoutFence(node, ctx, parentPath, nodeIndex);
    case 'accent': return layoutAccent(node, ctx, parentPath, nodeIndex);
    case 'overunder': return layoutOverunder(node, ctx, parentPath, nodeIndex);
    case 'arrow': return layoutArrow(node, ctx, parentPath, nodeIndex);
    case 'box': return layoutBoxNode(node, ctx, parentPath, nodeIndex);
    case 'strike': return layoutStrike(node, ctx, parentPath, nodeIndex);
    case 'matrix': return layoutMatrix(node, ctx, parentPath, nodeIndex);
    case 'pile': return layoutPile(node, ctx, parentPath, nodeIndex);
    case 'lines': return layoutLines(node, ctx, parentPath, nodeIndex);
    case 'chem-structure': return layoutMolecule(node, ctx);
    case 'orbital': return layoutOrbital(node, ctx);
    case 'lewis': return layoutLewis(node, ctx);
    default: return layoutSequence([], ctx, parentPath);
  }
}

/** Lay out a SMILES structure, reaction scheme or resonance series on its own. */
export function layoutStructure(smiles, opts = {}) {
  const ctx = {
    level: opts.level || 'D',
    size: opts.rootSize || 1,
    rootSize: opts.rootSize || 1,
    display: true,
    editing: false,
    color: opts.color || null,
    maxWidth: null,
    sizes: opts.sizes || null,
    spacing: opts.spacing || null,
    containersOut: [],
  };
  return layoutMolecule({ props: { smiles: String(smiles ?? '') } }, ctx);
}

/** Layout a whole equation document. */
export function layoutMath(docOrNode, opts = {}) {
  const doc = docOrNode?.type === 'math' ? docOrNode : A.createMath(Array.isArray(docOrNode) ? docOrNode : [docOrNode]);
  const ctx = baseCtx(doc, opts);
  ctx.breakLines = opts.breakLines !== false && Number.isFinite(opts.maxWidth) && opts.maxWidth > 0 && ctx.display;
  const b = layoutSequence(doc.children || [], ctx, []);
  const fullPref = opts.sizes?.Full ?? doc?.sizes?.Full;
  const fullValue = fullPref && typeof fullPref === 'object' ? Number(fullPref.value) : Number(fullPref);
  const fullPt = Number.isFinite(fullValue) && fullValue > 0 ? fullValue : 12;
  return {
    ...b,
    lineCount: b.lineCount || 1,
    rootSize: opts.rootSize || 1,
    fontSize: opts.fontSize ?? fullPt * 2,
    fullSizePt: fullPt,
    sizes: opts.sizes || null,
    spacing: opts.spacing || null,
    level: ctx.level,
    display: ctx.display,
    inline: ctx.inline,
    doc,
  };
}

/** Compute a tight viewBox for a laid-out box (in em units). */
export function boxBounds(b, padding = 0.25) {
  let minX = -padding, maxX = b.w + padding, minY = -b.h - padding, maxY = b.d + padding;
  // account for any ops outside (accents, arrows etc. already reflected in h/d mostly)
  return { minX, minY, width: maxX - minX, height: maxY - minY };
}

export default { layoutMath, layoutStructure, shiftBox, boxBounds, STYLE_SCALE };
