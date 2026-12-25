/**
 * Font metrics provider. Loads app/data/font-metrics.json at boot; provides
 * deterministic TeX-like measurements for layout/SVG export and Node tests.
 */
let DATA = null;
const FALLBACK_WIDTHS = {
  space: 0.25, ' ': 0.25, i: 0.28, l: 0.28, j: 0.28, f: 0.32, t: 0.34, r: 0.38,
  m: 0.82, w: 0.72, M: 0.88, W: 0.98, A: 0.72, B: 0.68, C: 0.7, D: 0.72, E: 0.64,
  F: 0.6, G: 0.74, H: 0.74, I: 0.38, J: 0.52, K: 0.72, L: 0.62, N: 0.76, O: 0.76,
  P: 0.66, Q: 0.78, R: 0.7, S: 0.64, T: 0.66, U: 0.74, V: 0.72, X: 0.72, Y: 0.68, Z: 0.68,
  '0': 0.5, '1': 0.5, '2': 0.5, '3': 0.5, '4': 0.5, '5': 0.5, '6': 0.5, '7': 0.5, '8': 0.5, '9': 0.5,
  '+': 0.68, '-': 0.68, '−': 0.68, '=': 0.68, '<': 0.68, '>': 0.68, '≤': 0.68, '≥': 0.68, '≠': 0.68,
  '(': 0.38, ')': 0.38, '[': 0.42, ']': 0.42, '{': 0.5, '}': 0.5, '|': 0.28, '‖': 0.42,
  ',': 0.28, ';': 0.3, ':': 0.28, '.': 0.28, '/': 0.5, '·': 0.282, '⋅': 0.293, '∑': 0.95, '∏': 0.95, '∫': 0.62,
  '√': 0.85, '∞': 0.9, '∂': 0.55, '∇': 0.75, 'π': 0.56, 'α': 0.6, 'β': 0.6, 'γ': 0.58,
};
const DEFAULT_MATH = {
  AxisHeight: 0.258, FractionRuleThickness: 0.068, SuperscriptShiftUp: 0.36, SubscriptShiftDown: 0.21,
  SupSuperscriptGapMin: 0.13, RadicalRuleThickness: 0.068, RadicalVerticalGap: 0.085,
  AccentBaseHeight: 0.48, DisplayOperatorMinHeight: 1.0, OverbarRuleThickness: 0.068,
  OverbarVerticalGap: 0.12, UnderbarVerticalGap: 0.12, ScriptPercentScaleDown: 0.7,
  ScriptScriptPercentScaleDown: 0.5, SpaceAfterScript: 0.05,
};

export function setFontMetrics(data) {
  DATA = data || null;
  defaultExport.data = DATA;
}

export function getMetricsData() { return DATA; }

export function mathConstant(name, fallback) {
  const v = DATA?.math?.[name];
  return typeof v === 'number' ? v : (DEFAULT_MATH[name] ?? fallback ?? 0);
}

export function charWidth(ch, fallbackChar = null) {
  if (!ch) return 0;
  const cp = ch.codePointAt(0);
  if (DATA?.widths) {
    const direct = DATA.widths[String(cp)];
    if (typeof direct === 'number') return direct;
  }
  if (FALLBACK_WIDTHS[ch] != null) return FALLBACK_WIDTHS[ch];
  if (fallbackChar && fallbackChar !== ch) {
    const fb = charWidth(fallbackChar);
    if (fb) return fb;
  }
  if (/\p{Script=Han}/u.test(ch)) return 1.0;
  if (/\p{L}/u.test(ch)) return 0.55;
  if (/[0-9]/.test(ch)) return 0.5;
  if (/\p{Sm}|\p{So}|\p{Sk}/u.test(ch)) return 0.7;
  return 0.45;
}

export function textWidth(text, baseChar = null) {
  let w = 0;
  for (const ch of String(text || '')) w += ch === ' ' ? 0.28 : charWidth(ch, baseChar);
  return w;
}

/**
 * Ink bounding box of a glyph in em relative to its origin and baseline:
 * `{ left, right, up, down }`, where `up` is above the baseline and `down`
 * below it. Used to keep limits, scripts and delimiters clear of real ink.
 */
export function charInk(ch, fallbackChar = null) {
  if (!ch) return { left: 0, right: 0, up: 0, down: 0 };
  const cp = ch.codePointAt(0);
  const box = DATA?.ink?.[String(cp)];
  if (Array.isArray(box) && box.length === 4) {
    return { left: box[0], right: box[2], up: box[3], down: -box[1] };
  }
  const w = charWidth(ch, fallbackChar);
  return { left: 0, right: w, up: 0.7, down: 0.2 };
}

/** Italic correction of a glyph in em (0 when the font gives none). */
export function charItalicCorrection(ch, fallbackChar = null) {
  if (!ch) return 0;
  const cp = ch.codePointAt(0);
  const direct = DATA?.italic?.[String(cp)];
  if (typeof direct === 'number') return direct;
  if (fallbackChar && fallbackChar !== ch) {
    const fb = DATA?.italic?.[String(fallbackChar.codePointAt(0))];
    if (typeof fb === 'number') return fb;
  }
  return 0;
}

export function fontMetrics() {
  return {
    ascent: DATA?.ascent ?? 0.762, descent: DATA?.descent ?? 0.238,
    xHeight: DATA?.xHeight ?? 0.473, capHeight: DATA?.capHeight ?? 0.657,
    axis: mathConstant('AxisHeight', 0.258),
  };
}

const defaultExport = { setFontMetrics, getMetricsData, charWidth, textWidth, mathConstant, fontMetrics, charInk, charItalicCorrection };
export default defaultExport;
