/**
 * Offline handwritten-math recognizer.
 *
 * Single glyphs are matched with a point-sequence matcher: every stroke is
 * resampled by arc length, normalised into a common box (preserving aspect
 * ratio) and compared with the embedded stroke-font glyph set.  Either stroke
 * order and either drawing direction is tried, so a clean two-stroke "x" is
 * recognised whichever diagonal is drawn first.
 *
 * Multi-stroke input is grouped spatially (crossing strokes of one glyph,
 * stacked bars of "=", a fraction bar between numerator and denominator),
 * classified group by group, then laid out left to right with superscript,
 * subscript and fraction structure.  Messy or large-vocabulary handwriting
 * still belongs to an external provider via MCP.
 */
import { parseLatex } from './latex.js';

const RESAMPLE_COUNT = 40;

// Glyph strokes in a 4x6 box (x right, y down).  Each glyph is a list of pen
// strokes; curves are polylines, like stylus input.
const GLYPH_STROKES = {
  '0': [[[2,0.3],[3.2,0.8],[3.7,2],[3.7,4],[3.2,5.2],[2,5.7],[0.8,5.2],[0.3,4],[0.3,2],[0.8,0.8],[2,0.3]],[[0.9,4.4],[3.1,1.6]]],
  '1': [[[1.1,1.2],[2,0.4],[2,5.7]],[[1,5.7],[3,5.7]]],
  '2': [[[0.6,1.5],[1.3,0.6],[2.8,0.5],[3.5,1.4],[3.4,2.5],[0.5,5.7],[3.6,5.7]]],
  '3': [[[0.6,1],[1.6,0.4],[3,0.6],[3.4,1.6],[2.4,2.8],[1.4,2.9]],[[1.4,2.9],[2.8,3.1],[3.6,4.2],[3.2,5.3],[1.8,5.8],[0.6,5.2]]],
  '4': [[[2.8,5.7],[2.8,0.4],[0.4,4.2],[3.8,4.2]]],
  '5': [[[3.5,0.4],[0.8,0.4],[0.6,2.6],[2,2.3],[3.3,2.9],[3.7,4.2],[3.2,5.4],[1.8,5.8],[0.6,5.2]]],
  '6': [[[3.2,0.8],[1.8,0.5],[0.7,1.5],[0.5,4],[1.2,5.4],[2.6,5.7],[3.5,4.8],[3.4,3.5],[2.4,2.8],[1.1,3],[0.5,3.9]]],
  '7': [[[0.5,0.5],[3.6,0.5],[1.8,5.7]]],
  '8': [[[2,0.4],[3.2,0.8],[3.4,1.8],[2,2.8],[0.7,1.8],[0.8,0.8],[2,0.4]],[[2,2.8],[3.6,3.8],[3.5,5],[2,5.7],[0.6,5],[0.5,3.8],[2,2.8]]],
  '9': [[[3.4,2.8],[2.8,3.7],[1.5,3.9],[0.6,3.1],[0.7,1.7],[1.8,0.5],[3.1,0.7],[3.6,2],[3.5,4.2],[2.8,5.3],[1.5,5.8],[0.6,5.2]]],
  '+': [[[0.4,3],[3.6,3]],[[2,1.4],[2,4.6]]],
  '-': [[[0.4,3],[3.6,3]]],
  '=': [[[0.4,2.4],[3.6,2.4]],[[0.4,3.6],[3.6,3.6]]],
  '×': [[[0.4,1.4],[3.6,4.6]],[[3.6,1.4],[0.4,4.6]]],
  '÷': [[[0.4,3],[3.6,3]],[[2,1.4],[2.02,1.42]],[[2,4.6],[2.02,4.62]]],
  '(': [[[2.6,0.4],[1.5,1.5],[1,3],[1.5,4.5],[2.6,5.6]]],
  ')': [[[1.4,0.4],[2.5,1.5],[3,3],[2.5,4.5],[1.4,5.6]]],
  '[': [[[2.8,0.4],[1.4,0.4],[1.4,5.6],[2.8,5.6]]],
  ']': [[[1.2,0.4],[2.6,0.4],[2.6,5.6],[1.2,5.6]]],
  '/': [[[3.4,0.4],[0.6,5.6]]],
  '^': [[[0.6,2.6],[2,0.8],[3.4,2.6]]],
  '.': [[[2,5.2],[2.02,5.22]]],
  ',': [[[2,5.2],[1.6,6]]],
  '!': [[[2,0.5],[2,4.2]],[[2,5.3],[2.02,5.32]]],
  '?': [[[0.7,1.3],[1.5,0.5],[2.8,0.6],[3.4,1.6],[2.9,2.7],[2,3.2],[2,4.2]],[[2,5.3],[2.02,5.32]]],
  ':': [[[2,2.2],[2.02,2.22]],[[2,4.4],[2.02,4.42]]],
  'a': [[[0.7,2.2],[1.7,1.5],[2.9,1.8],[3.3,3],[3.1,4.6],[2.3,5.2],[1.1,5],[0.6,4],[0.9,2.8],[1.9,2.3],[3.3,2.5],[3.4,5.3]],[[3.4,1.5],[3.5,5.3]]],
  'b': [[[0.7,0.5],[0.7,5.5]],[[0.7,2.4],[1.8,1.6],[3.1,1.9],[3.5,3.3],[3.1,4.8],[1.9,5.4],[0.7,4.8]]],
  'c': [[[3.4,1.8],[2.4,1.3],[1.2,1.6],[0.5,3],[0.7,4.4],[1.7,5.3],[3,5.2],[3.5,4.5]]],
  'd': [[[0.7,2.3],[1.7,1.5],[3.1,1.8],[3.5,3.2],[3.1,4.7],[1.9,5.3],[0.8,4.8],[0.5,3.5],[0.9,2.3]],[[3.4,0.5],[3.4,5.5]]],
  'e': [[[0.7,3.2],[3.4,3.2],[3.2,1.9],[2.1,1.4],[0.9,1.9],[0.5,3.4],[0.9,4.8],[2.2,5.4],[3.4,4.8]]],
  'f': [[[1.4,5.6],[1.4,1.4],[2.2,0.6],[3,1]],[[0.6,2.5],[2.8,2.5]]],
  'g': [[[3.3,1.5],[2.3,1.3],[0.8,2],[0.6,3.6],[1.4,4.7],[2.6,4.6],[3.3,3.6]],[[3.4,1.5],[3.4,5],[2.7,5.8],[1.4,5.7],[0.7,5]]],
  'h': [[[0.7,0.5],[0.7,5.6]],[[0.7,2.6],[1.7,1.6],[2.9,1.8],[3.4,2.8],[3.4,5.6]]],
  'i': [[[2,1],[2.02,1.05]],[[2,2.2],[2,5.5]],[[1.2,5.5],[2.8,5.5]]],
  'j': [[[2.6,1],[2.62,1.05]],[[2.6,2.2],[2.6,5],[2.1,5.8],[1,5.7]]],
  'k': [[[0.7,0.5],[0.7,5.6]],[[3.3,1.5],[0.8,3.4],[3.4,5.5]]],
  'l': [[[1.5,0.5],[2,0.9],[2,5.4]],[[1.2,5.4],[2.8,5.4]]],
  'm': [[[0.5,1.5],[0.5,5.5]],[[0.5,2.4],[1.2,1.6],[1.9,2.4],[1.9,5.5]],[[1.9,2.4],[2.6,1.6],[3.4,2.4],[3.4,5.5]]],
  'n': [[[0.7,1.5],[0.7,5.5]],[[0.7,2.5],[1.7,1.6],[2.9,1.8],[3.4,2.8],[3.4,5.5]]],
  'o': [[[2,1.4],[3.2,1.8],[3.6,3.4],[3.1,5],[2,5.5],[0.9,5],[0.4,3.4],[0.8,1.8],[2,1.4]]],
  'p': [[[0.7,1.5],[0.7,5.9]],[[0.7,2.4],[1.8,1.5],[3.2,1.8],[3.6,3.2],[3.1,4.6],[1.9,5.1],[0.7,4.4]]],
  'q': [[[3.4,1.5],[3.4,5.9]],[[3.4,2.4],[2.3,1.5],[0.9,1.8],[0.5,3.2],[1,4.6],[2.2,5.1],[3.4,4.4]]],
  'r': [[[0.9,1.5],[0.9,5.5]],[[0.9,2.6],[1.8,1.6],[3.1,1.7],[3.5,2.4]]],
  's': [[[3.4,1.8],[2.6,1.3],[1.2,1.5],[0.7,2.4],[1.4,3.1],[2.7,3.4],[3.4,4.2],[2.9,5.2],[1.5,5.4],[0.6,4.7]]],
  't': [[[1.6,0.7],[1.6,4.9],[2.2,5.6],[3.2,5.3]],[[0.6,2.2],[3,2.2]]],
  'u': [[[0.6,1.5],[0.6,4.4],[1.2,5.3],[2.4,5.3],[3.3,4.4],[3.3,1.5]],[[3.3,1.5],[3.3,5.5]]],
  'v': [[[0.5,1.5],[2,5.6],[3.5,1.5]]],
  'w': [[[0.4,1.5],[1.1,5.5],[2,2.8],[2.9,5.5],[3.6,1.5]]],
  'x': [[[0.5,1.5],[3.5,4.8]],[[3.5,1.5],[0.5,4.8]]],
  'y': [[[0.6,1.4],[0.7,4.4],[1.5,5],[2.5,4.6],[3.3,1.4]],[[3.3,1.4],[2.9,4.6],[2.4,5.7],[1.2,5.9]]],
  'z': [[[0.6,1.5],[3.4,1.5],[0.6,5.5],[3.4,5.5]]],
  'A': [[[0.5,5.5],[2,0.5],[3.5,5.5]],[[1.1,3.8],[2.9,3.8]]],
  'B': [[[0.7,0.5],[0.7,5.5]],[[0.7,0.5],[2.6,0.6],[3.4,1.5],[2.9,2.8],[0.7,3]],[[0.7,3],[3,3.2],[3.6,4.3],[2.9,5.4],[0.7,5.5]]],
  'C': [[[3.4,1.4],[2.4,0.6],[1.2,0.7],[0.5,2.2],[0.5,3.9],[1.2,5.3],[2.4,5.5],[3.5,4.6]]],
  'D': [[[0.7,0.5],[0.7,5.5]],[[0.7,0.5],[2.7,0.8],[3.5,2.1],[3.5,3.9],[2.7,5.2],[0.7,5.5]]],
  'E': [[[3.4,0.6],[0.7,0.6],[0.7,5.5],[3.5,5.5]],[[0.7,3],[2.9,3]]],
  'F': [[[3.4,0.6],[0.7,0.6],[0.7,5.5]],[[0.7,3],[2.9,3]]],
  'G': [[[3.4,1.4],[2.4,0.6],[1.2,0.7],[0.5,2.2],[0.5,3.9],[1.2,5.3],[2.4,5.5],[3.5,4.8],[3.5,3.2],[2.4,3.2]]],
  'H': [[[0.7,0.5],[0.7,5.5]],[[3.3,0.5],[3.3,5.5]],[[0.7,3],[3.3,3]]],
  'I': [[[1,0.6],[3,0.6]],[[2,0.6],[2,5.5]],[[1,5.5],[3,5.5]]],
  'J': [[[3,0.6],[3,4.5],[2.4,5.4],[1.2,5.5],[0.6,4.5]]],
  'K': [[[0.7,0.5],[0.7,5.5]],[[3.4,0.7],[0.7,3.3],[3.5,5.5]]],
  'L': [[[0.8,0.5],[0.8,5.5],[3.4,5.5]]],
  'M': [[[0.6,5.5],[0.6,0.6],[2,3.4],[3.4,0.6],[3.4,5.5]]],
  'N': [[[0.7,5.5],[0.7,0.6],[3.3,5.5],[3.3,0.6]]],
  'O': [[[2,0.3],[3.2,0.8],[3.7,2],[3.7,4],[3.2,5.2],[2,5.7],[0.8,5.2],[0.3,4],[0.3,2],[0.8,0.8],[2,0.3]]],
  'P': [[[0.7,0.5],[0.7,5.5]],[[0.7,0.5],[2.8,0.7],[3.5,1.7],[3.2,2.9],[2.2,3.4],[0.7,3.4]]],
  'Q': [[[2,0.3],[3.2,0.8],[3.7,2],[3.7,4],[3.2,5.2],[2,5.7],[0.8,5.2],[0.3,4],[0.3,2],[0.8,0.8],[2,0.3]],[[2.2,4.2],[3.6,5.8]]],
  'R': [[[0.7,0.5],[0.7,5.5]],[[0.7,0.5],[2.8,0.7],[3.5,1.7],[3.2,2.9],[2.2,3.4],[0.7,3.4]],[[1.8,3.4],[3.5,5.5]]],
  'S': [[[3.4,1.3],[2.4,0.6],[1.2,0.7],[0.6,1.8],[1.4,2.8],[2.8,3.2],[3.5,4.2],[2.9,5.2],[1.6,5.5],[0.6,4.7]]],
  'T': [[[0.5,0.6],[3.5,0.6]],[[2,0.6],[2,5.5]]],
  'U': [[[0.7,0.6],[0.7,4.3],[1.3,5.3],[2.7,5.3],[3.3,4.3],[3.3,0.6]]],
  'V': [[[0.5,0.6],[2,5.5],[3.5,0.6]]],
  'W': [[[0.4,0.6],[1.1,5.5],[2,2.8],[2.9,5.5],[3.6,0.6]]],
  'X': [[[0.5,0.6],[3.5,5.5]],[[3.5,0.6],[0.5,5.5]]],
  'Y': [[[0.5,0.6],[2,3.2],[3.5,0.6]],[[2,3.2],[2,5.5]]],
  'Z': [[[0.6,0.6],[3.4,0.6],[0.6,5.5],[3.4,5.5]]],
  'π': [[[0.5,1.5],[3.5,1.5]],[[1.3,1.5],[1.2,5.5]],[[2.7,1.5],[2.8,5.5]]],
  'θ': [[[2,0.4],[3.1,1.3],[3.4,3],[3.1,4.8],[2,5.7],[0.9,4.8],[0.6,3],[0.9,1.3],[2,0.4]],[[0.7,3],[3.3,3]]],
  'α': [[[1,2],[2.2,1.5],[3.2,2.4],[3.2,4],[2.3,5.1],[1.1,4.8],[0.5,3.6],[0.9,2.3],[2,1.8],[3.2,2.6]],[[2.4,4.6],[3.6,5.5]]],
  'β': [[[0.8,1.2],[0.8,5.9]],[[0.8,1.6],[2.4,0.5],[3.4,1.2],[3.2,2.4],[2.2,2.9],[0.8,2.9]],[[2.2,2.9],[3.5,3.8],[3.4,5],[2.2,5.6],[0.8,5.2]]],
  'γ': [[[0.6,1.5],[1,3.8],[1.8,4.5],[2.7,3.9],[3.4,1.5]],[[2,4.2],[1.8,5.9]]],
  '∞': [[[2,3],[3,1.9],[3.6,2.4],[3.5,3.8],[2.8,4.3],[2,3.2],[1.2,2.1],[0.5,2.6],[0.4,4],[1,4.5],[2,3.4]]],
  '√': [[[0.3,3.5],[1,3],[1.8,5.5],[2.8,0.5],[3.8,0.5]]],
  '∫': [[[3,0.5],[2.2,0.6],[1.8,1.5],[2,3],[2,4.5],[1.6,5.5],[0.9,5.6]]],
  '∑': [[[3.5,0.5],[0.7,0.5],[2,3],[0.7,5.5],[3.5,5.5]]],
  '°': [[[2,0.6],[2.8,1.2],[2.8,2],[2,2.6],[1.2,2],[1.2,1.2],[2,0.6]]],
  '→': [[[0.5,3],[3.5,3]],[[2.5,1.8],[3.6,3],[2.5,4.2]]],
  '⇌': [[[0.5,2.4],[3.5,2.4]],[[2.7,1.4],[3.6,2.4],[2.7,3.4]],[[3.5,3.8],[0.5,3.8]],[[1.3,2.8],[0.4,3.8],[1.3,4.8]]],
  '\\': [[[0.8,0.5],[3.2,5.5]]]
};

const GLYPH_LABELS = { '√': 'sqrt', '∑': 'sum', 'π': 'pi', '∫': 'int', '∞': 'infty' };
const GLYPH_LATEX = {
  '√': '\\sqrt{}', '∑': '\\sum', 'π': '\\pi', '∫': '\\int', '∞': '\\infty',
  '×': '\\times', '÷': '\\div', 'θ': '\\theta', 'α': '\\alpha', 'β': '\\beta',
  'γ': '\\gamma', '→': '\\to', '⇌': '\\rightleftharpoons', '°': '^{\\circ}',
  '\\': '\\setminus',
};

// Symbols that act as binary operators and get spacing on both sides.
const OPERATOR_LATEX = new Set(['+', '-', '=', '/', '\\times', '\\div', '\\to', '\\rightleftharpoons', '\\setminus', '\\pm']);

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

function toPoint(p) {
  if (Array.isArray(p)) return { x: Number(p[0]), y: Number(p[1]) };
  if (p && typeof p === 'object') return { x: Number(p.x), y: Number(p.y) };
  return { x: NaN, y: NaN };
}

function cleanPoints(points) {
  const out = [];
  for (const raw of points || []) {
    const p = toPoint(raw);
    if (Number.isFinite(p.x) && Number.isFinite(p.y)) out.push(p);
  }
  return out;
}

/** Resample a polyline to `count` points spaced evenly along its arc length. */
function resamplePath(points, count = RESAMPLE_COUNT) {
  if (!points.length) return [];
  if (points.length === 1) return Array.from({ length: count }, () => ({ ...points[0] }));
  const cumulative = [0];
  for (let i = 1; i < points.length; i++) {
    cumulative.push(cumulative[i - 1] + Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y));
  }
  const total = cumulative[cumulative.length - 1];
  if (total < 1e-9) return Array.from({ length: count }, () => ({ ...points[0] }));
  const out = [];
  let seg = 0;
  for (let i = 0; i < count; i++) {
    const target = (total * i) / (count - 1);
    while (seg < points.length - 2 && cumulative[seg + 1] < target) seg++;
    const span = cumulative[seg + 1] - cumulative[seg] || 1e-12;
    const u = clamp((target - cumulative[seg]) / span, 0, 1);
    out.push({
      x: points[seg].x + (points[seg + 1].x - points[seg].x) * u,
      y: points[seg].y + (points[seg + 1].y - points[seg].y) * u,
    });
  }
  return out;
}

/** Resample one stroke for callers that want the normalised point list. */
export function normalizeStroke(points) {
  return resamplePath(cleanPoints(points), 48);
}

function bboxOf(strokes) {
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const stroke of strokes) {
    for (const p of stroke) {
      minX = Math.min(minX, p.x);
      maxX = Math.max(maxX, p.x);
      minY = Math.min(minY, p.y);
      maxY = Math.max(maxY, p.y);
    }
  }
  return { minX, maxX, minY, maxY, w: maxX - minX, h: maxY - minY, cx: (minX + maxX) / 2, cy: (minY + maxY) / 2 };
}

function normalizeGroup(strokes) {
  const all = strokes.flat();
  if (!all.length) return [];
  const b = bboxOf(strokes);
  const scale = 100 / Math.max(b.w || 1, b.h || 1);
  const cx = (b.minX + b.maxX) / 2;
  const cy = (b.minY + b.maxY) / 2;
  return strokes.map(stroke => resamplePath(stroke, RESAMPLE_COUNT).map(p => ({
    x: (p.x - cx) * scale,
    y: (p.y - cy) * scale,
  })));
}

function sequenceDistance(a, b) {
  let sum = 0;
  for (let i = 0; i < a.length; i++) sum += Math.hypot(a[i].x - b[i].x, a[i].y - b[i].y);
  return sum / a.length;
}

function permutations(items) {
  if (items.length <= 1) return [items.slice()];
  const out = [];
  for (let i = 0; i < items.length; i++) {
    const rest = items.slice(0, i).concat(items.slice(i + 1));
    for (const tail of permutations(rest)) out.push([items[i], ...tail]);
  }
  return out;
}

/** Distance between two normalised stroke groups, trying every stroke order and direction. */
function groupDistance(input, template) {
  const k = input.length;
  const reversed = input.map(s => s.slice().reverse());
  const orders = permutations(input.map((_, i) => i));
  let best = Infinity;
  for (const order of orders) {
    for (let mask = 0; mask < (1 << k); mask++) {
      let total = 0;
      for (let i = 0; i < k; i++) {
        const source = (mask & (1 << i)) ? reversed[order[i]] : input[order[i]];
        total += sequenceDistance(source, template[i]);
      }
      const mean = total / k;
      if (mean < best) best = mean;
    }
  }
  return best;
}

function labelPrior(template) {
  let prior = 0;
  const ch = template.char;
  if (ch && ch.length === 1) {
    if (/[a-z]/.test(ch)) prior += 0.02;
    else if (/[A-Z]/.test(ch)) prior -= 0.02;
    if (ch === '1') prior += 0.03;
    if (ch === '|') prior -= 0.03;
    // A hand-drawn cross is taken as the variable x; between digits it is
    // turned back into \times during layout.
    if (ch === '×') prior -= 0.5;
    if (ch === 'X') prior -= 0.6;
  }
  if (template.legacy) prior -= 0.05;
  return prior;
}

function scoreTemplate(input, template) {
  const distance = groupDistance(input, template.norm);
  return { distance, score: Math.exp(-distance / 18) + labelPrior(template) };
}

function buildTemplates() {
  const primary = [];
  const add = (char, rawStrokes) => {
    const strokes = rawStrokes.map(stroke => stroke.map(([x, y]) => ({ x, y })));
    const label = GLYPH_LABELS[char] || char;
    const latex = GLYPH_LATEX[char] || char;
    const points = strokes.flat();
    primary.push({ char, label, latex, strokes, points, legacy: false });
  };
  for (const [char, rawStrokes] of Object.entries(GLYPH_STROKES)) add(char, rawStrokes);
  // A plain vertical stroke is the common way to write 1.
  add('1', [[[2.0, 0.5], [2.0, 5.5]]]);
  const withNorms = primary.map(t => ({ ...t, norm: normalizeGroup(t.strokes) }));
  // One-stroke variants let a glyph written without lifting the pen (and the
  // template point lists used by callers) match the same glyph set.
  const legacy = [];
  for (const t of withNorms) {
    if (t.strokes.length > 1) {
      const single = [t.points];
      legacy.push({ ...t, strokes: single, norm: normalizeGroup(single), legacy: true });
    }
  }
  return { primary: withNorms, single: [...withNorms.filter(t => t.strokes.length === 1), ...legacy] };
}

const TEMPLATE_SET = buildTemplates();
const MULTI_TEMPLATES = new Map();
for (const t of [...TEMPLATE_SET.primary, ...TEMPLATE_SET.single.filter(t => t.legacy)]) {
  const count = t.strokes.length;
  if (!MULTI_TEMPLATES.has(count)) MULTI_TEMPLATES.set(count, []);
  MULTI_TEMPLATES.get(count).push(t);
}

/** Exported glyph templates (label, latex, flattened points and stroke lists). */
export const TEMPLATES = TEMPLATE_SET.primary.map(t => ({
  label: t.label, latex: t.latex, points: t.points, strokes: t.strokes, char: t.char,
}));

function rankCandidates(input, templates, limit = 5) {
  const ranked = [];
  for (const t of templates) {
    const { distance, score } = scoreTemplate(input, t);
    ranked.push({ label: t.label, latex: t.latex, score, distance });
  }
  ranked.sort((a, b) => b.score - a.score);
  const unique = [];
  for (const item of ranked) {
    if (!unique.some(u => u.label === item.label)) unique.push(item);
  }
  const top = unique[0];
  const second = unique[1];
  const confidence = top ? clamp(0.5 + (top.score - (second ? second.score : 0)) * 1.6, 0, 1) : 0;
  return { top, unique: unique.slice(0, limit), confidence };
}

/** Recognise a single stroke against the template set. */
export function recognizeStroke(points, limit = 5) {
  const clean = cleanPoints(points);
  if (!clean.length) return { label: '', latex: '', confidence: 0, alternatives: [], width: 0, height: 0, bbox: null };
  const input = normalizeGroup([clean])[0];
  const templates = TEMPLATE_SET.single.filter(t => t.norm.length === 1);
  const { top, unique, confidence } = rankCandidates([input], templates.map(t => ({ ...t, norm: [t.norm[0]] })), limit);
  const bbox = bboxOf([clean]);
  return {
    label: top.label, latex: top.latex, confidence,
    alternatives: unique.map(u => ({ label: u.label, latex: u.latex, score: u.score })),
    width: bbox.w, height: bbox.h, bbox: { minX: bbox.minX, maxX: bbox.maxX, minY: bbox.minY, maxY: bbox.maxY },
  };
}

function median(values) {
  if (!values.length) return 0;
  const sorted = values.slice().sort((a, b) => a - b);
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/** Group strokes that belong to one glyph; fraction bars stay separate. */
function groupStrokes(strokes) {
  const items = strokes.map((pts, idx) => ({ pts, bbox: bboxOf([pts]), idx }));
  if (!items.length) return [];
  const nominal = Math.max(1e-6, median(items.map(it => Math.max(it.bbox.w, it.bbox.h))));
  const glyphSized = (it) => Math.max(it.bbox.w, it.bbox.h) >= 0.35 * nominal;
  const isBar = items.map(it => {
    const b = it.bbox;
    if (b.w < 0.6 * nominal || b.h > 0.3 * Math.max(b.w, 1e-6)) return false;
    if (b.w >= 1.9 * nominal) return true;
    const above = items.some(o => o !== it && glyphSized(o) && o.bbox.maxY <= b.minY + 0.1 * nominal && o.bbox.cx >= b.minX && o.bbox.cx <= b.maxX);
    const below = items.some(o => o !== it && glyphSized(o) && o.bbox.minY >= b.maxY - 0.1 * nominal && o.bbox.cx >= b.minX && o.bbox.cx <= b.maxX);
    return above && below;
  });
  const bars = items.filter((_, i) => isBar[i]);
  const normal = items.filter((_, i) => !isBar[i]);
  const parent = normal.map((_, i) => i);
  const find = i => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const union = (a, b) => { const ra = find(a), rb = find(b); if (ra !== rb) parent[rb] = ra; };
  const hTol = 0.06 * nominal;
  const vTol = 0.42 * nominal;
  const looksLikeScript = (it, other) => other.bbox.w > 1e-6 && other.bbox.h > 1e-6
    && it.bbox.w <= other.bbox.w * 1.1 && it.bbox.h <= other.bbox.h * 0.85
    && Math.abs(it.bbox.cy - other.bbox.cy) > 0.25 * other.bbox.h
    && it.bbox.cx > other.bbox.cx + 0.25 * other.bbox.w;
  for (let i = 0; i < normal.length; i++) {
    for (let j = i + 1; j < normal.length; j++) {
      const a = normal[i].bbox, b = normal[j].bbox;
      if (looksLikeScript(normal[i], normal[j]) || looksLikeScript(normal[j], normal[i])) continue;
      const dotI = Math.max(a.w, a.h) <= 0.25 * nominal;
      const dotJ = Math.max(b.w, b.h) <= 0.25 * nominal;
      if (dotI !== dotJ) {
        const dot = dotI ? a : b;
        const other = dotI ? b : a;
        if (dot.cy < other.cy && dot.cx >= other.minX - 0.15 * nominal && dot.cx <= other.maxX + 0.15 * nominal) {
          union(i, j);
          continue;
        }
      }
      const xOverlap = Math.min(a.maxX, b.maxX) - Math.max(a.minX, b.minX);
      const yOverlap = Math.min(a.maxY, b.maxY) - Math.max(a.minY, b.minY);
      const hGap = Math.max(0, -xOverlap);
      const vGap = Math.max(0, -yOverlap);
      let merge = hGap <= hTol && vGap <= hTol;
      if (!merge && vGap <= vTol && xOverlap >= 0.25 * Math.min(a.w, b.w)) {
        const upper = a.cy <= b.cy ? a : b;
        const lower = a.cy <= b.cy ? b : a;
        const blocked = bars.some(bar => bar.bbox.cy > upper.cy && bar.bbox.cy < lower.cy
          && Math.min(bar.bbox.maxX, Math.max(a.maxX, b.maxX)) - Math.max(bar.bbox.minX, Math.min(a.minX, b.minX)) > 0);
        merge = !blocked;
      }
      if (merge) union(i, j);
    }
  }
  const clusters = new Map();
  normal.forEach((it, i) => {
    const root = find(i);
    if (!clusters.has(root)) clusters.set(root, []);
    clusters.get(root).push(it);
  });
  const groups = [];
  for (const cluster of clusters.values()) {
    const groupStrokes = cluster.map(it => it.pts);
    groups.push({ strokes: groupStrokes, bbox: bboxOf(groupStrokes), barHint: false, idx: Math.min(...cluster.map(it => it.idx)) });
  }
  for (const bar of bars) groups.push({ strokes: [bar.pts], bbox: bar.bbox, barHint: true, idx: bar.idx });
  groups.sort((a, b) => a.bbox.minX - b.bbox.minX || a.bbox.minY - b.bbox.minY);
  return groups;
}

function classifyGroup(group) {
  const strokes = group.strokes;
  if (strokes.length === 1) {
    const b = group.bbox;
    if (Math.max(b.w, b.h) < 1e-9) return { label: '.', latex: '.', confidence: 0.8, score: 1 };
  }
  const input = normalizeGroup(strokes);
  const options = MULTI_TEMPLATES.get(strokes.length);
  if (options && options.length) {
    const ranked = rankCandidates(input, options);
    if (ranked.top) {
      return { label: ranked.top.label, latex: ranked.top.latex, confidence: ranked.confidence, score: ranked.top.score };
    }
  }
  // No template with this stroke count: fall back to recognising each stroke.
  const parts = strokes.map(stroke => {
    const single = rankCandidates(normalizeGroup([stroke]), MULTI_TEMPLATES.get(1) || []);
    return single.top ? { label: single.top.label, latex: single.top.latex, confidence: single.confidence, score: single.top.score } : null;
  }).filter(Boolean);
  if (!parts.length) return { label: '', latex: '', confidence: 0.2, score: 0.2 };
  return {
    label: parts.map(p => p.label).join(''),
    latex: parts.map(p => p.latex).join(''),
    confidence: clamp(parts.reduce((sum, p) => sum + p.confidence, 0) / parts.length * 0.8, 0.2, 0.9),
    score: parts.reduce((sum, p) => sum + p.score, 0) / parts.length,
  };
}

function unionBox(boxes) {
  const b = {
    minX: Math.min(...boxes.map(x => x.minX)), maxX: Math.max(...boxes.map(x => x.maxX)),
    minY: Math.min(...boxes.map(x => x.minY)), maxY: Math.max(...boxes.map(x => x.maxY)),
  };
  b.w = b.maxX - b.minX; b.h = b.maxY - b.minY;
  b.cx = (b.minX + b.maxX) / 2; b.cy = (b.minY + b.maxY) / 2;
  return b;
}

function buildFractions(tokens) {
  const nominal = Math.max(1e-6, median(tokens.map(t => Math.max(t.bbox.w, t.bbox.h))));
  const used = new Set();
  const fractions = [];
  tokens.forEach((bar, i) => {
    if (used.has(i)) return;
    const isFractionBar = (bar.barHint || bar.label === '-') && bar.bbox.w > 1.2 * Math.max(bar.bbox.h, 0.2 * nominal);
    if (!isFractionBar) return;
    const above = [];
    const below = [];
    tokens.forEach((t, j) => {
      if (j === i || used.has(j)) return;
      const cx = t.bbox.cx;
      if (cx < bar.bbox.minX - 0.1 * bar.bbox.w || cx > bar.bbox.maxX + 0.1 * bar.bbox.w) return;
      const sized = Math.max(t.bbox.w, t.bbox.h) >= 0.35 * nominal;
      if (!sized) return;
      if (t.bbox.maxY <= bar.bbox.minY + 0.35 * nominal) above.push(j);
      else if (t.bbox.minY >= bar.bbox.maxY - 0.35 * nominal) below.push(j);
    });
    if (!above.length || !below.length) return;
    const join = list => list.sort((a, b) => tokens[a].bbox.minX - tokens[b].bbox.minX).map(j => tokens[j].latex).join('');
    used.add(i);
    above.forEach(j => used.add(j));
    below.forEach(j => used.add(j));
    const boxes = [tokens[i].bbox, ...above.map(j => tokens[j].bbox), ...below.map(j => tokens[j].bbox)];
    const confidence = Math.min(0.9, (tokens[i].confidence + Math.min(...above.concat(below).map(j => tokens[j].confidence))) / 2);
    fractions.push({
      label: 'frac', latex: `\\frac{${join(above)}}{${join(below)}}`, confidence,
      bbox: unionBox(boxes),
    });
  });
  return { fractions, used };
}

function assembleLatex(tokens) {
  let latex = '';
  for (let i = 0; i < tokens.length; i++) {
    const token = tokens[i];
    const prev = tokens[i - 1];
    const isOperator = OPERATOR_LATEX.has(token.latex) || token.label === 'frac';
    const smaller = prev && token.bbox.h <= prev.bbox.h * 0.85;
    const raised = smaller && token.bbox.cy < prev.bbox.cy - 0.15 * prev.bbox.h
      && token.bbox.maxY <= prev.bbox.maxY - 0.35 * prev.bbox.h && token.bbox.cx > prev.bbox.cx;
    const lowered = smaller && token.bbox.cy > prev.bbox.cy + 0.15 * prev.bbox.h
      && token.bbox.minY >= prev.bbox.minY + 0.35 * prev.bbox.h && token.bbox.cx > prev.bbox.cx;
    if (!isOperator && raised) {
      latex += `^{${token.latex}}`;
    } else if (!isOperator && lowered) {
      latex += `_{${token.latex}}`;
    } else if (OPERATOR_LATEX.has(token.latex)) {
      latex += (latex && !latex.endsWith('{') ? ' ' : '') + token.latex + ' ';
    } else {
      latex += token.latex;
    }
  }
  return latex.replace(/\s+/g, ' ').trim();
}

/**
 * Recognise a list of strokes (each an array of {x, y} or [x, y] points).
 * Multi-stroke heuristics: crossing diagonals -> x, crossed horizontal and
 * vertical strokes -> +, stacked horizontals -> =, bar with items above and
 * below -> fraction.
 */
export function recognizeStrokes(strokes, opts = {}) {
  const cleaned = (strokes || []).map(cleanPoints).filter(s => s.length >= 1);
  if (!cleaned.length) return { latex: '', tokens: [], confidence: 0, alternatives: [] };
  const groups = groupStrokes(cleaned);
  let tokens = groups.map(group => {
    const result = classifyGroup(group);
    return { ...result, bbox: group.bbox, barHint: group.barHint, strokes: group.strokes };
  });
  const { fractions, used } = buildFractions(tokens);
  tokens = tokens.filter((_, i) => !used.has(i)).concat(fractions);
  tokens.sort((a, b) => a.bbox.minX - b.bbox.minX || a.bbox.minY - b.bbox.minY);
  for (let i = 1; i < tokens.length - 1; i++) {
    const token = tokens[i];
    if (token.label !== 'x') continue;
    const left = tokens[i - 1];
    const right = tokens[i + 1];
    const digit = t => t.label.length === 1 && t.label >= '0' && t.label <= '9';
    if (digit(left) && digit(right)) {
      token.label = '×';
      token.latex = '\\times';
    }
  }
  const latex = assembleLatex(tokens);
  const confidence = tokens.length
    ? tokens.reduce((sum, t) => sum + (t.confidence || 0), 0) / tokens.length
    : 0;
  let ast = null;
  try { ast = parseLatex(latex).doc; } catch { /* leave null */ }
  return {
    latex,
    tokens: tokens.map(t => ({ label: t.label, latex: t.latex, confidence: t.confidence })),
    confidence,
    ast,
    alternatives: [],
  };
}

export default { recognizeStroke, recognizeStrokes, normalizeStroke, TEMPLATES };
