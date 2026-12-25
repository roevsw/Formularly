/**
 * Formularly — calculator engine compatibility layer.
 *
 * The calculator panel, saved sessions and the history tape work with the
 * rational/float/complex value objects and the report shape this module has
 * always exposed. Parsing, evaluation, simplification, exact arithmetic and
 * numerical approximation all live in the unified computation core
 * (./calc-engine.js); this module translates between the panel contract and
 * that core and renders results for the display.
 *
 * Nothing here parses or evaluates mathematical expressions: every input is
 * normalised for compatibility, forwarded to the core, and mapped back into
 * the legacy report fields.
 */

import * as Core from './calc-engine.js';

export class CalcError extends Error {
  constructor(message, code = 'CALC_ERROR', position = null) {
    super(message);
    this.name = 'CalcError';
    this.code = code;
    this.position = position;
  }
}

// Function names recognised by the LaTeX command normaliser.
const FUNCTION_TABLE = Object.create(null);
for (const name of Core.FUNCTION_NAMES || []) FUNCTION_TABLE[String(name).toLowerCase()] = true;

export const DEFAULT_OPTIONS = Object.freeze({
  angleMode: 'deg',   // 'deg' | 'rad' | 'grad'
  exact: true,        // show exact fractions/radicals when available
  precision: 12,      // significant digits for decimal output
  format: 'normal',   // 'normal' | 'scientific' | 'engineering'
  complex: true,      // allow complex results (sqrt(-4) -> 2i)
});

// ---------------------------------------------------------------------------
// Rational helpers (legacy value objects)
// ---------------------------------------------------------------------------
export function gcdBig(a, b) {
  let x = a < 0n ? -a : a;
  let y = b < 0n ? -b : b;
  while (y) { const t = x % y; x = y; y = t; }
  return x;
}

/** Create a normalised rational {t:'rat', n, d} with d > 0. */
export function makeRat(n, d = 1n) {
  let num = typeof n === 'bigint' ? n : BigInt(n);
  let den = typeof d === 'bigint' ? d : BigInt(d);
  if (den === 0n) throw new CalcError('Division by zero', 'DIV_ZERO');
  if (den < 0n) { num = -num; den = -den; }
  if (num === 0n) return { t: 'rat', n: 0n, d: 1n };
  const g = gcdBig(num, den);
  return { t: 'rat', n: num / g, d: den / g };
}

const rat = (n, d = 1n) => makeRat(n, d);
const isRat = v => v && v.t === 'rat';
const isNum = v => v && v.t === 'num';
const isCplx = v => v && v.t === 'cplx';

export function ratToNumber(r) {
  if (isNum(r)) return r.v;
  if (!isRat(r)) throw new CalcError('Expected a real number', 'TYPE');
  if (r.d === 1n) {
    const n = Number(r.n);
    if (Number.isFinite(n)) return n;
    return r.n < 0n ? -Infinity : Infinity;
  }
  const n = Number(r.n);
  const d = Number(r.d);
  if (Number.isFinite(n) && Number.isFinite(d) && d !== 0) return n / d;
  return Number(ratToDecimalString(r, 17).text) || 0;
}

function numValue(v) {
  if (!Number.isFinite(v)) {
    if (Number.isNaN(v)) throw new CalcError('The result is not a number', 'DOMAIN');
    throw new CalcError('The result is too large to represent', 'OVERFLOW');
  }
  return { t: 'num', v };
}

/** Remove floating-point dust from transcendental results. */
export function cleanFloat(v) {
  if (!Number.isFinite(v)) return v;
  if (Math.abs(v) < 1e-13) return 0;
  const rounded = Math.round(v);
  const tol = 1e-12 * Math.max(1, Math.abs(v));
  if (Math.abs(v - rounded) < tol) return rounded;
  return v;
}

function decimalExponentOfRat(r) {
  const n = r.n < 0n ? -r.n : r.n;
  const d = r.d;
  let e = n.toString().length - d.toString().length;
  if (e >= 0) {
    if (n < d * 10n ** BigInt(e)) e -= 1;
  } else {
    if (n * 10n ** BigInt(-e) < d) e -= 1;
  }
  return e;
}

function scaledRoundRat(r, k) {
  const n = r.n < 0n ? -r.n : r.n;
  const d = r.d;
  const scale = 10n ** BigInt(Math.max(0, k));
  let q = (n * scale) / d;
  const rem = (n * scale) % d;
  if (rem * 2n >= d) q += 1n;
  return { q, exact: rem === 0n };
}

function digitsWithPoint(q, k) {
  let s = q.toString();
  if (k <= 0) return s + '0'.repeat(-k);
  if (s.length <= k) s = '0'.repeat(k - s.length + 1) + s;
  const intPart = s.slice(0, s.length - k);
  const frac = s.slice(s.length - k).replace(/0+$/, '');
  return frac ? `${intPart}.${frac}` : intPart;
}

/** Plain decimal expansion of a rational rounded to `precision` significant digits. */
export function ratToDecimalString(r, precision = 12) {
  const sig = Math.max(1, Math.min(15, Math.floor(precision)));
  if (r.n === 0n) return { text: '0', approximate: false };
  const negative = r.n < 0n;
  const abs = { t: 'rat', n: negative ? -r.n : r.n, d: r.d };
  if (abs.d === 1n) return { text: (negative ? '-' : '') + abs.n.toString(), approximate: false };
  const e = decimalExponentOfRat(abs);
  const k = Math.min(Math.max(0, sig - 1 - e), 400);
  const { q, exact } = scaledRoundRat(abs, k);
  const text = digitsWithPoint(q, k);
  return { text: (negative && text !== '0' ? '-' : '') + text, approximate: !exact };
}

function scientificPartsRat(r, sig) {
  const neg = r.n < 0n;
  const abs = { t: 'rat', n: neg ? -r.n : r.n, d: r.d };
  let e = decimalExponentOfRat(abs);
  const k = Math.max(0, sig - 1 - e);
  let { q } = scaledRoundRat(abs, k);
  let digits = q.toString();
  if (k === 0 && digits.length > sig) {
    // Integer with more digits than the requested precision: round to `sig` digits.
    const keep = digits.slice(0, sig);
    const guard = digits.slice(sig);
    let rounded = keep;
    if (guard.length && Number(guard[0]) >= 5) {
      const arr = keep.split('').map(Number);
      let carry = 1;
      for (let i = arr.length - 1; i >= 0 && carry; i--) {
        arr[i] += carry;
        if (arr[i] >= 10) { arr[i] = 0; carry = 1; } else carry = 0;
      }
      if (carry) { rounded = '1' + '0'.repeat(sig - 1); e += 1; } else rounded = arr.join('');
    }
    digits = rounded;
  }
  if (digits.length < sig) digits = digits.padEnd(sig, '0');
  if (digits.length > sig) {
    // Rounding carried into a new leading digit (e.g. 9.99 -> 10.0)
    e += 1;
    digits = digits.slice(0, sig);
  }
  let mant = digits[0] + (digits.length > 1 ? '.' + digits.slice(1) : '');
  mant = mant.replace(/\.0+$/, '').replace(/(\.\d*?)0+$/, '$1');
  return { neg, mantissa: mant, exp: e };
}

function scientificPartsNum(v, sig) {
  const neg = v < 0;
  const abs = Math.abs(v);
  if (abs === 0) return { neg: false, mantissa: '0', exp: 0 };
  const str = abs.toExponential(Math.max(0, Math.min(15, sig) - 1));
  const m = /^([0-9])(?:\.([0-9]+))?e([+-]\d+)$/.exec(str);
  if (!m) return { neg, mantissa: String(abs), exp: 0 };
  const digits = (m[1] + (m[2] || '')).replace(/0+$/, '') || m[1];
  const exp = parseInt(m[3], 10);
  const mant = digits[0] + (digits.length > 1 ? '.' + digits.slice(1) : '');
  return { neg, mantissa: mant, exp };
}

function composeScientific(parts, format) {
  const { neg, mantissa, exp } = parts;
  if (format === 'engineering') {
    const e3 = Math.floor(exp / 3) * 3;
    const shift = exp - e3;
    const digits = mantissa.replace('.', '');
    const padded = digits.length < shift + 1 ? digits.padEnd(shift + 1, '0') : digits;
    const intPart = padded.slice(0, shift + 1) || '0';
    const frac = padded.slice(shift + 1).replace(/0+$/, '');
    const m = frac ? `${intPart}.${frac}` : intPart;
    return { text: `${neg ? '-' : ''}${m}e${e3 >= 0 ? '+' : ''}${e3}`, latex: `${neg ? '-' : ''}${m} \\times 10^{${e3}}` };
  }
  return {
    text: `${neg ? '-' : ''}${mantissa}e${exp >= 0 ? '+' : ''}${exp}`,
    latex: `${neg ? '-' : ''}${mantissa} \\times 10^{${exp}}`,
  };
}

function decimalFromNum(v, precision, format) {
  const sig = Math.max(1, Math.min(15, Math.floor(precision)));
  if (v === 0) return { text: '0', latex: '0', approximate: false };
  if (format === 'scientific' || format === 'engineering') {
    const out = composeScientific(scientificPartsNum(v, sig), format);
    return { text: out.text, latex: out.latex, approximate: false };
  }
  const abs = Math.abs(v);
  const e = Math.floor(Math.log10(abs));
  if (e >= Math.max(sig, 12) || e <= -7) {
    const out = composeScientific(scientificPartsNum(v, sig), 'scientific');
    return { text: out.text, latex: out.latex, approximate: false };
  }
  const decimals = Math.max(0, Math.min(100, sig - 1 - e));
  let text = v.toFixed(decimals);
  if (text.includes('.')) text = text.replace(/0+$/, '').replace(/\.$/, '');
  if (text === '-0') text = '0';
  return { text, latex: decimalTextToLatex(text), approximate: false };
}

function decimalFromRat(r, precision, format) {
  const sig = Math.max(1, Math.min(15, Math.floor(precision)));
  if (r.d === 1n) {
    const s = r.n.toString();
    if (format === 'normal' && s.replace('-', '').length <= Math.max(sig, 12)) {
      return { text: s, latex: s, approximate: false };
    }
    const out = composeScientific(scientificPartsRat(r, sig), format === 'normal' ? 'scientific' : format);
    return { text: out.text, latex: out.latex, approximate: format === 'normal' };
  }
  if (format === 'normal') {
    const e = decimalExponentOfRat({ t: 'rat', n: r.n < 0n ? -r.n : r.n, d: r.d });
    if (e >= Math.max(sig, 12) || e <= -7) {
      const out = composeScientific(scientificPartsRat(r, sig), 'scientific');
      return { text: out.text, latex: out.latex, approximate: true };
    }
    const res = ratToDecimalString(r, sig);
    return { text: res.text, latex: decimalTextToLatex(res.text), approximate: res.approximate };
  }
  const out = composeScientific(scientificPartsRat(r, sig), format);
  return { text: out.text, latex: out.latex, approximate: false };
}

function ratTerminates(r) {
  let d = r.d;
  while (d % 2n === 0n) d /= 2n;
  while (d % 5n === 0n) d /= 5n;
  return d === 1n;
}

function ratExactString(r, maxDigits = 40) {
  if (r.d === 1n) {
    const s = r.n.toString();
    return s.replace('-', '').length <= maxDigits ? s : null;
  }
  return `${r.n}/${r.d}`;
}

function ratExactLatex(r, maxDigits = 40) {
  if (r.d === 1n) return ratExactString(r, maxDigits);
  const sign = r.n < 0n ? '-' : '';
  const n = r.n < 0n ? -r.n : r.n;
  return `${sign}\\frac{${n}}{${r.d}}`;
}

function formatRealPart(v, opts, preferFraction) {
  if (isNum(v)) {
    const d = decimalFromNum(v.v, opts.precision, opts.format);
    return { exact: null, decimal: d.text, display: d.text, displayAlt: null, latex: d.latex, approximate: d.approximate };
  }
  const exact = ratExactString(v);
  const dec = decimalFromRat(v, opts.precision, opts.format);
  const integer = v.d === 1n;
  let display, displayAlt;
  if (opts.exact && opts.format === 'normal') {
    if (integer) {
      display = exact ?? dec.text;
      displayAlt = dec.text !== display ? dec.text : null;
    } else if (preferFraction || !ratTerminates(v) || exact === null) {
      display = exact ?? dec.text;
      displayAlt = dec.text !== display ? dec.text : null;
    } else {
      display = dec.text;
      displayAlt = exact && exact !== display ? exact : null;
    }
  } else {
    display = dec.text;
    displayAlt = exact && !integer && exact !== display ? exact : null;
  }
  let latex;
  if (display === exact && exact !== null) latex = ratExactLatex(v);
  else latex = decimalFromRat(v, opts.precision, opts.format).latex;
  return { exact, decimal: dec.text, display, displayAlt, latex, approximate: dec.approximate };
}

function formatComplexValue(v, opts, preferFraction) {
  const reF = formatRealPart(v.re, opts, preferFraction);
  const imF = formatRealPart(v.im, opts, preferFraction);
  const compose = (reS, imS) => {
    const imZero = imS === '0' || imS === '-0';
    const reZero = reS === '0' || reS === '-0';
    if (imZero) return reS;
    const negIm = imS.startsWith('-');
    const absIm = negIm ? imS.slice(1) : imS;
    const imPart = absIm === '1' ? 'i' : `${absIm}i`;
    if (reZero) return (negIm ? '-' : '') + imPart;
    return `${reS}${negIm ? '-' : '+'}${imPart}`;
  };
  const display = compose(reF.display, imF.display);
  const decimal = compose(reF.decimal, imF.decimal);
  const exact = (reF.exact !== null && imF.exact !== null) ? compose(reF.exact, imF.exact) : null;
  const latex = compose(reF.latex, imF.latex);
  let displayAlt = null;
  if (opts.exact && opts.format === 'normal') {
    if (exact && exact !== display) displayAlt = exact;
    else if (decimal !== display) displayAlt = decimal;
  } else if (exact && exact !== display) displayAlt = exact;
  return { exact, decimal, display, displayAlt, latex, approximate: reF.approximate || imF.approximate };
}

/** Format an internal value object. */
export function formatValue(value, options = {}) {
  const opts = normalizeOptions(options);
  const preferFraction = opts.preferFraction !== false;
  if (value && value.t === 'bool') {
    const text = value.v ? 'true' : 'false';
    return { exact: text, decimal: text, display: text, displayAlt: null, latex: `\\text{${text}}`, approximate: false };
  }
  if (isCplx(value)) return formatComplexValue(value, opts, preferFraction);
  if (isRat(value) || isNum(value)) return formatRealPart(value, opts, preferFraction);
  throw new CalcError('Cannot format this value', 'TYPE');
}
// ---------------------------------------------------------------------------
// Input normalisation (LaTeX / Unicode -> calculator text)
// ---------------------------------------------------------------------------
function readBraceGroup(str, start) {
  if (str[start] !== '{') return null;
  let depth = 0;
  for (let i = start; i < str.length; i++) {
    if (str[i] === '{') depth++;
    else if (str[i] === '}') {
      depth--;
      if (depth === 0) return { content: str.slice(start + 1, i), next: i + 1 };
    }
  }
  throw new CalcError('Unbalanced braces in LaTeX input', 'PARSE', start);
}

function replaceLatexCommand(src, name, arity, build) {
  let out = '';
  let i = 0;
  const needle = '\\' + name;
  while (i < src.length) {
    const idx = src.indexOf(needle, i);
    if (idx < 0) { out += src.slice(i); break; }
    const after = src[idx + needle.length] || '';
    if (/[A-Za-z]/.test(after)) { out += src.slice(i, idx + needle.length); i = idx + needle.length; continue; }
    out += src.slice(i, idx);
    let j = idx + needle.length;
    const args = [];
    for (let k = 0; k < arity; k++) {
      while (j < src.length && /\s/.test(src[j])) j++;
      if (src[j] === '{') {
        const g = readBraceGroup(src, j);
        args.push(g.content);
        j = g.next;
      } else if (/[0-9]/.test(src[j] || '')) {
        args.push(src[j]);
        j += 1;
      } else {
        throw new CalcError(`Malformed \\${name} command`, 'PARSE', idx);
      }
    }
    out += build(args);
    i = j;
  }
  return out;
}

const LATEX_COMMAND_MAP = {
  cdot: '*', times: '*', ast: '*', div: '/', pm: '+', mp: '-',
  pi: 'pi', tau: 'tau', phi: 'phi', varphi: 'phi', infty: 'Infinity',
  le: '<=', leq: '<=', ge: '>=', geq: '>=', ne: '!=', neq: '!=',
  left: '', right: '', big: '', Big: '', bigg: '', Bigg: '',
  quad: ' ', qquad: ' ', ',': ' ', ';': ' ', ':': ' ', '!': ' ', ' ': ' ',
  displaystyle: '', textstyle: '', limits: '', nolimits: '',
  '{': '(', '}': ')',
};

export function normalizeInput(input) {
  let s = String(input ?? '').replace(/\r/g, ' ');
  // A bare infinity cannot take part in arithmetic.
  if (/∞|\\infty\b/.test(s)) throw new CalcError('Infinity is not a finite value and cannot be used here', 'DOMAIN');
  // LaTeX fractions and roots (nested braces and nested fractions supported)
  s = s.replace(/\\(?:dfrac|tfrac|cfrac)\b/g, '\\frac');
  for (let pass = 0; pass < 6 && /\\frac\b/.test(s); pass++) {
    s = replaceLatexCommand(s, 'frac', 2, ([a, b]) => `((${a})/(${b}))`);
  }
  s = s.replace(/\\sqrt\s*\[([^\]]+)\]\s*\{([^{}]*)\}/g, (_, n, x) => `((${x})^(1/(${n})))`);
  for (let pass = 0; pass < 6 && /\\sqrt\b/.test(s); pass++) {
    s = replaceLatexCommand(s, 'sqrt', 1, ([x]) => `sqrt(${x})`);
  }
  // \operatorname{sin}, \mathrm{d}, \text{...}
  s = s.replace(/\\(?:operatorname|mathrm|mathit|mathbf|mathsf|mathtt)\*?\{([^{}]*)\}/g, (_, g) => g.trim());
  s = s.replace(/\\text\s*\{([^{}]*)\}/g, (_, g) => g.trim());
  // Remaining commands
  s = s.replace(/\\([A-Za-z]+|[^A-Za-z])/g, (m, name) => {
    if (name in LATEX_COMMAND_MAP) return LATEX_COMMAND_MAP[name];
    if (FUNCTION_TABLE[name.toLowerCase()]) return name.toLowerCase();
    return m;
  });
  // Braced scripts -> parenthesised exponents; subscripts are not calculator input
  s = s.replace(/\^\s*\{([^{}]*)\}/g, (_, g) => `^(${g})`);
  s = s.replace(/_\s*\{([^{}]*)\}/g, () => { throw new CalcError('Subscripts are not part of calculator input', 'PARSE'); });
  const leftover = /\\[A-Za-z]+/.exec(s);
  if (leftover) throw new CalcError(`Unsupported LaTeX command ${leftover[0]}`, 'PARSE', leftover.index);
  // Unicode operators and symbols
  s = s.replace(/√\s*(\d+(?:\.\d+)?|[A-Za-z]+|\([^()]*\))/g, (_, a) => `sqrt(${a})`);
  s = s.replace(/[×·∙⋅∗]/g, '*');
  s = s.replace(/÷/g, '/');
  s = s.replace(/[−–—]/g, '-');
  s = s.replace(/π/g, 'pi');
  s = s.replace(/≤/g, '<=').replace(/≥/g, '>=').replace(/≠/g, '!=');
  s = s.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹]+/g, m => '^(' + [...m].map(c => '⁰¹²³⁴⁵⁶⁷⁸⁹'.indexOf(c)).join('') + ')');
  s = s.replace(/\{/g, '(').replace(/\}/g, ')');
  return s.replace(/\s+/g, ' ').trim();
}

// ---------------------------------------------------------------------------
// Public options and helpers
// ---------------------------------------------------------------------------
export function normalizeOptions(options = {}) {
  const opts = { ...DEFAULT_OPTIONS, ...options };
  opts.angleMode = ['deg', 'rad', 'grad'].includes(opts.angleMode) ? opts.angleMode : 'deg';
  opts.format = ['normal', 'scientific', 'engineering'].includes(opts.format) ? opts.format : 'normal';
  const p = Number(opts.precision);
  opts.precision = Number.isFinite(p) ? Math.max(1, Math.min(15, Math.round(p))) : 12;
  opts.exact = opts.exact !== false;
  opts.complex = opts.complex !== false;
  return opts;
}

/** Heuristic: does the text use LaTeX commands or script braces? */
export function looksLikeLatex(text) {
  const s = String(text || '');
  return /\\[A-Za-z]+/.test(s) || /\^\{|_\{/.test(s);
}

function failure(code, message, extra = {}) {
  return {
    ok: false,
    error: { code, message, ...extra },
    input: extra.input ?? '',
    display: null,
  };
}

// ---------------------------------------------------------------------------
// Value conversion between the panel contract and the computation core
// ---------------------------------------------------------------------------
const CORE_ZERO = { k: 'q', n: 0n, d: 1n };
const hasOwn = (obj, key) => !!obj && Object.prototype.hasOwnProperty.call(obj, key);

function legacyToCoreValue(v) {
  if (!v || typeof v !== 'object') throw new CalcError('Unsupported value', 'TYPE');
  if (typeof v.k === 'string') return v;
  switch (v.t) {
    case 'rat': return { k: 'q', n: BigInt(v.n), d: BigInt(v.d) };
    case 'num': return { k: 'f', v: Number(v.v) };
    case 'bool': return { k: 'b', v: !!v.v };
    case 'cplx': {
      const re = v.re, im = v.im;
      if (isRat(re) && isRat(im)) {
        const d = (re.d / gcdBig(re.d, im.d)) * im.d;
        return { k: 'g', re: re.n * (d / re.d), im: im.n * (d / im.d), d };
      }
      return { k: 'c', re: ratToNumber(re), im: ratToNumber(im) };
    }
    default: throw new CalcError('Unsupported value', 'TYPE');
  }
}

function coreValueToLegacy(v) {
  if (!v || typeof v !== 'object') throw new CalcError('Unsupported value', 'TYPE');
  switch (v.type) {
    case 'rational': return makeRat(BigInt(v.n), BigInt(v.d));
    case 'float': {
      const n = Number(v.value);
      if (!Number.isFinite(n)) throw new CalcError('The result is too large to represent', 'OVERFLOW');
      return { t: 'num', v: n };
    }
    case 'complex_rational': {
      const d = BigInt(v.d);
      return { t: 'cplx', re: makeRat(BigInt(v.re), d), im: makeRat(BigInt(v.im), d) };
    }
    case 'complex': {
      const re = Number(v.re), im = Number(v.im);
      if (!Number.isFinite(re) || !Number.isFinite(im)) throw new CalcError('The result is too large to represent', 'OVERFLOW');
      return { t: 'cplx', re: { t: 'num', v: re }, im: { t: 'num', v: im } };
    }
    case 'boolean': return { t: 'bool', v: !!v.value };
    case 'assignment': return coreValueToLegacy(v.value);
    default: throw new CalcError('This result needs the advanced calculator', 'TYPE');
  }
}

function realPartOf(v) { return isCplx(v) ? v.re : v; }
function imagPartOf(v) { return isCplx(v) ? v.im : makeRat(0n); }

function realCompareLegacy(a, b) {
  if (isRat(a) && isRat(b)) {
    const lhs = a.n * b.d, rhs = b.n * a.d;
    return lhs < rhs ? -1 : lhs > rhs ? 1 : 0;
  }
  const x = ratToNumber(a), y = ratToNumber(b);
  return x < y ? -1 : x > y ? 1 : 0;
}

function legacyValuesEqual(a, b) {
  if (a && a.t === 'bool' && b && b.t === 'bool') return a.v === b.v;
  if (isCplx(a) || isCplx(b)) {
    return realCompareLegacy(realPartOf(a), realPartOf(b)) === 0
      && realCompareLegacy(imagPartOf(a), imagPartOf(b)) === 0;
  }
  return realCompareLegacy(a, b) === 0;
}

function splitDecimalComplex(text) {
  const str = String(text ?? '').trim();
  if (!/i$/i.test(str)) return { re: str, im: null };
  const body = str.slice(0, -1).trim();
  if (body === '' || body === '+') return { re: null, im: '1' };
  if (body === '-') return { re: null, im: '-1' };
  let split = -1;
  for (let i = 1; i < body.length; i++) {
    const ch = body[i];
    if ((ch === '+' || ch === '-') && !/[eE]/.test(body[i - 1])) split = i;
  }
  if (split < 0) return { re: null, im: body };
  const rePart = body.slice(0, split).trim();
  let imPart = body.slice(split).trim();
  if (imPart === '+') imPart = '1';
  else if (imPart === '-') imPart = '-1';
  else if (imPart.startsWith('+')) imPart = imPart.slice(1).trim();
  return { re: rePart, im: imPart };
}

function parseCoreDecimalValue(text) {
  const parts = splitDecimalComplex(text);
  const toNum = (s) => {
    const n = Number(s);
    if (!Number.isFinite(n)) throw new CalcError('The result is too large to represent', 'OVERFLOW');
    return n;
  };
  if (parts.im === null) return { t: 'num', v: toNum(parts.re) };
  const im = toNum(parts.im);
  const re = parts.re === null || parts.re === '' ? 0 : toNum(parts.re);
  return { t: 'cplx', re: { t: 'num', v: re }, im: { t: 'num', v: im } };
}

// ---------------------------------------------------------------------------
// Error translation
// ---------------------------------------------------------------------------
const ERROR_CODE_MAP = Object.freeze({
  syntax_error: 'PARSE',
  unexpected_token: 'PARSE',
  unbalanced_parenthesis: 'PARSE',
  undefined_symbol: 'NAME',
  unknown_function: 'NAME',
  wrong_arity: 'ARITY',
  division_by_zero: 'DIV_ZERO',
  domain_error: 'DOMAIN',
  complex_not_enabled: 'DOMAIN',
  not_a_number: 'TYPE',
  free_variable: 'NAME',
  not_supported: 'NOT_SUPPORTED',
  no_solution: 'DOMAIN',
  infinite_solutions: 'DOMAIN',
  no_closed_form: 'NOT_SUPPORTED',
  dimension_mismatch: 'TYPE',
  singular_matrix: 'DOMAIN',
});

function mapCoreError(err, raw, normalized) {
  const coreCode = err && err.code ? String(err.code) : 'internal_error';
  let message = err && err.message ? String(err.message) : 'The expression could not be evaluated.';
  let code = ERROR_CODE_MAP[coreCode] || (coreCode === 'internal_error' ? 'INTERNAL' : 'ERROR');
  let position = null;
  if (coreCode === 'domain_error' && /not finite|too large/i.test(message)) code = 'OVERFLOW';
  const posMatch = /at position (\d+)/i.exec(message);
  if (posMatch) position = parseInt(posMatch[1], 10);
  if (coreCode === 'unknown_function') {
    const m = /^Unknown function: (.+)$/.exec(message);
    if (m) {
      message = `Unknown function “${m[1]}”`;
      const idx = String(normalized ?? raw ?? '').indexOf(m[1]);
      position = idx >= 0 ? idx : 0;
    }
  }
  if ((coreCode === 'syntax_error' || coreCode === 'unbalanced_parenthesis') && position === null) {
    position = String(normalized ?? raw ?? '').length;
  }
  if (coreCode === 'domain_error') {
    const tan = /^tan is undefined at ([^ ]+)\/1 degrees$/.exec(message);
    if (tan) message = `tan(${tan[1]}°) is undefined`;
  }
  return { code, message, position };
}

function legacyError(err, raw, normalized) {
  if (err instanceof CalcError) {
    const extra = { input: raw };
    if (err.position !== undefined && err.position !== null) extra.position = err.position;
    else if (err.code !== 'EMPTY') extra.position = null;
    return failure(err.code, err.message, extra);
  }
  if (err && (err.name === 'CalcError' || err.code)) {
    const mapped = mapCoreError(err, raw, normalized);
    return failure(mapped.code, mapped.message, { input: raw, position: mapped.position });
  }
  return failure('INTERNAL', err && err.message ? err.message : 'The expression could not be evaluated.', { input: raw });
}

// ---------------------------------------------------------------------------
// Input preparation for the core
// ---------------------------------------------------------------------------
function validateBaseLiterals(text) {
  const re = /0([bBoOxX])([0-9A-Za-z]+)/g;
  let m;
  while ((m = re.exec(text))) {
    const kind = m[1].toLowerCase();
    const body = m[2];
    const base = kind === 'x' ? 16 : kind === 'b' ? 2 : 8;
    const valid = base === 16 ? /^[0-9a-fA-F]+$/.test(body) : base === 2 ? /^[01]+$/.test(body) : /^[0-7]+$/.test(body);
    if (!valid) throw new CalcError(`Invalid base-${base} literal “${m[0]}”`, 'PARSE', m.index);
  }
}

const SPECIAL_NAME_RE = /(?<![A-Za-z0-9_])(ans\d*|memory|mem)(?![A-Za-z0-9_])/gi;

function rewriteSpecialNames(text, opts, coreVariables) {
  const vars = opts.vars && typeof opts.vars === 'object' ? opts.vars : {};
  const funcs = opts.funcs && typeof opts.funcs === 'object' ? opts.funcs : {};
  const ans = Array.isArray(opts.ans) ? opts.ans : [];
  return String(text ?? '').replace(SPECIAL_NAME_RE, (match) => {
    if (hasOwn(vars, match) || hasOwn(funcs, match)) return match;
    const lower = match.toLowerCase();
    const am = /^ans(\d*)$/.exec(lower);
    if (am) {
      const idx = am[1] ? parseInt(am[1], 10) - 1 : 0;
      if (idx >= 0 && idx < ans.length) {
        const key = `__ans${idx}`;
        coreVariables[key] = legacyToCoreValue(ans[idx]);
        return key;
      }
      throw new CalcError(idx === 0 ? 'There is no previous answer yet' : `Ans${idx + 1} is not available yet`, 'NAME');
    }
    if (lower === 'memory' || lower === 'mem') {
      const stored = opts.memory !== undefined && opts.memory !== null ? opts.memory : makeRat(0n);
      coreVariables.__memory = legacyToCoreValue(stored);
      return '__memory';
    }
    return match;
  });
}

function extractFunctionBody(def) {
  if (!def || typeof def !== 'object') return null;
  const params = Array.isArray(def.params) ? def.params.map(String) : null;
  let body = typeof def.body === 'string' ? def.body : null;
  if (!body && typeof def.source === 'string') {
    const m = /^\s*[A-Za-z_][A-Za-z0-9_]*\s*\(([^)]*)\)\s*=(?!=)([\s\S]+)$/.exec(def.source);
    if (m) {
      body = m[2];
      if (params) return { params, body };
      return { params: m[1].split(',').map(s => s.trim()).filter(Boolean), body };
    }
  }
  return body && params ? { params, body } : null;
}

function buildCoreContext(opts, normalized) {
  const coreVariables = {};
  const vars = opts.vars && typeof opts.vars === 'object' ? opts.vars : {};
  for (const [name, value] of Object.entries(vars)) {
    try { coreVariables[name] = legacyToCoreValue(value); } catch { /* ignore unreadable saved value */ }
  }
  const coreFunctions = {};
  const funcs = opts.funcs && typeof opts.funcs === 'object' ? opts.funcs : {};
  for (const [name, def] of Object.entries(funcs)) {
    const extracted = extractFunctionBody(def);
    if (!extracted) continue;
    try {
      coreFunctions[name] = {
        params: extracted.params,
        body: rewriteSpecialNames(extracted.body, opts, coreVariables),
      };
    } catch { /* definition stays unavailable until it can be parsed */ }
  }
  const rewritten = rewriteSpecialNames(normalized, opts, coreVariables);
  const previewVariables = { ...coreVariables };
  for (const m of String(normalized).matchAll(SPECIAL_NAME_RE)) {
    const token = m[0];
    if (hasOwn(previewVariables, token) || hasOwn(coreFunctions, token)) continue;
    const lower = token.toLowerCase();
    if (/^ans\d*$/.test(lower) || lower === 'memory' || lower === 'mem') previewVariables[token] = CORE_ZERO;
  }
  const coreOptions = {
    angleMode: opts.angleMode,
    precision: opts.precision,
    numberFormat: opts.format,
    complex: opts.complex,
    solve: false,
    realRoots: true,
    implicitMultiplication: 'left',
    variables: coreVariables,
    functions: coreFunctions,
  };
  return { rewritten, coreOptions, previewOptions: { ...coreOptions, variables: previewVariables } };
}

function coreExpressionLatex(text, coreOptions) {
  try {
    return Core.expressionToLatex(Core.parseInput(text, coreOptions));
  } catch {
    return null;
  }
}

function findUndefinedIdentifier(text, opts, coreOptions) {
  const known = new Set();
  for (const name of Core.FUNCTION_NAMES || []) {
    known.add(name);
    known.add(String(name).toLowerCase());
  }
  for (const name of Object.keys(Core.CONSTANTS || {})) {
    known.add(name);
    known.add(name.toLowerCase());
  }
  for (const name of Object.keys(opts.vars && typeof opts.vars === 'object' ? opts.vars : {})) known.add(name);
  for (const name of Object.keys(opts.funcs && typeof opts.funcs === 'object' ? opts.funcs : {})) known.add(name);
  for (const name of Object.keys((coreOptions && coreOptions.variables) || {})) known.add(name);
  for (const name of Object.keys((coreOptions && coreOptions.functions) || {})) known.add(name);
  const re = /(?:\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|0[xX][0-9a-fA-F]+|0[bB][01]+|0[oO][0-7]+)|([A-Za-z_][A-Za-z0-9_]*)/g;
  let m;
  while ((m = re.exec(String(text || '')))) {
    if (!m[1]) continue;
    const name = m[1];
    if (name.startsWith('__')) continue;
    if (known.has(name) || known.has(name.toLowerCase())) continue;
    return name;
  }
  return null;
}

function undefinedNameError(name) {
  return new CalcError(`“${name}” is not defined — assign it first, for example ${name} = 2`, 'NAME');
}

// ---------------------------------------------------------------------------
// Report construction
// ---------------------------------------------------------------------------
function preferFractionFor(raw) {
  const hasDecimalLiteral = /\d\.\d|\.\d/.test(raw);
  const hasDivision = /[/⁄÷]|\\[dt]?frac/.test(raw);
  return !hasDecimalLiteral || hasDivision;
}

function valueReport(value, raw, normalized, opts, meta, exprLatex) {
  const formatted = formatValue(value, { ...opts, preferFraction: preferFractionFor(raw) });
  const type = value && value.t === 'bool' ? 'boolean' : 'value';
  const expr = exprLatex || formatted.latex;
  return {
    ok: true,
    type,
    input: raw,
    normalized,
    display: formatted.display,
    displayAlt: formatted.displayAlt,
    exact: formatted.exact,
    decimal: formatted.decimal,
    latex: formatted.latex,
    exprLatex: expr,
    equationLatex: `${expr} = ${formatted.latex}`,
    value,
    approximate: formatted.approximate,
    assigned: null,
    meta,
    error: null,
  };
}

function splitTopLevelEquality(text) {
  let depth = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '(' || ch === '[' || ch === '{') depth++;
    else if (ch === ')' || ch === ']' || ch === '}') depth--;
    else if (ch === '=' && depth === 0 && text[i - 1] !== '=' && text[i + 1] !== '=' && !'!<>'.includes(text[i - 1] || '')) {
      return [text.slice(0, i), text.slice(i + 1)];
    }
  }
  return null;
}

function evaluateEquationSide(src, opts, coreOptions, whole) {
  const text = src.trim();
  if (!text) throw new CalcError('Incomplete expression', 'PARSE', whole.length);
  const report = Core.evaluate(text, coreOptions);
  if (!report || !report.ok) {
    const mapped = mapCoreError((report && report.error) || { code: 'internal_error', message: 'The expression could not be evaluated.' }, text, text);
    throw new CalcError(mapped.message, mapped.code, mapped.position);
  }
  if (report.kind === 'symbolic') {
    if (report.decimal !== null && report.decimal !== undefined && report.decimal !== '') {
      return parseCoreDecimalValue(report.decimal);
    }
    const name = findUndefinedIdentifier(text, opts, coreOptions);
    if (name) throw undefinedNameError(name);
    throw new CalcError('This equation needs the advanced calculator', 'TYPE');
  }
  if (report.kind === 'number' || report.kind === 'complex' || report.kind === 'boolean') {
    return coreValueToLegacy(report.value);
  }
  throw new CalcError('This equation needs the advanced calculator', 'TYPE');
}

/**
 * Evaluate a calculator expression.
 *
 * @param {string} input Plain text, Unicode maths or a LaTeX subset.
 * @param {object} options { angleMode, exact, precision, format, complex, vars, funcs, ans, memory }
 */
export function evaluate(input, options = {}) {
  const opts = normalizeOptions(options);
  const raw = String(input ?? '').trim();
  if (!raw) return failure('EMPTY', 'Enter an expression to calculate.', { input: '' });
  let normalized;
  try {
    normalized = normalizeInput(raw);
    if (!normalized) return failure('EMPTY', 'Enter an expression to calculate.', { input: raw });
    validateBaseLiterals(normalized);
  } catch (err) {
    return legacyError(err, raw, raw);
  }
  const meta = {
    angleMode: opts.angleMode,
    exact: opts.exact,
    precision: opts.precision,
    format: opts.format,
    complex: opts.complex,
  };
  let context;
  try {
    context = buildCoreContext(opts, normalized);
  } catch (err) {
    return legacyError(err, raw, normalized);
  }
  const { rewritten, coreOptions, previewOptions } = context;
  const exprLatex = coreExpressionLatex(normalized, previewOptions);
  try {
    const report = Core.evaluate(rewritten, coreOptions);
    if (!report || !report.ok) {
      const mapped = mapCoreError((report && report.error) || { code: 'internal_error', message: 'The expression could not be evaluated.' }, raw, normalized);
      return failure(mapped.code, mapped.message, { input: raw, position: mapped.position });
    }
    if (report.kind === 'equation') {
      const split = splitTopLevelEquality(rewritten);
      if (!split) throw new CalcError('Incomplete expression', 'PARSE', rewritten.length);
      const left = evaluateEquationSide(split[0], opts, coreOptions, rewritten);
      const right = evaluateEquationSide(split[1], opts, coreOptions, rewritten);
      return valueReport({ t: 'bool', v: legacyValuesEqual(left, right) }, raw, normalized, opts, meta, exprLatex);
    }
    if (report.kind === 'assignment') {
      const name = report.value && report.value.name;
      if (name && ['pi', 'tau', 'e', 'phi', 'i'].includes(String(name).toLowerCase())) {
        throw new CalcError(`“${name}” is a built-in constant and cannot be reassigned`, 'NAME');
      }
      const value = coreValueToLegacy(report.value && report.value.value);
      if (opts.vars && typeof opts.vars === 'object') opts.vars[name] = value;
      const formatted = formatValue(value, { ...opts, preferFraction: preferFractionFor(raw) });
      const expr = exprLatex || report.latex || String(name);
      return {
        ok: true,
        type: 'assignment',
        input: raw,
        normalized,
        display: formatted.display,
        displayAlt: formatted.displayAlt,
        exact: formatted.exact,
        decimal: formatted.decimal,
        latex: formatted.latex,
        exprLatex: expr,
        equationLatex: `${expr} = ${formatted.latex}`,
        value,
        approximate: formatted.approximate,
        assigned: { name, kind: 'variable' },
        meta,
        error: null,
      };
    }
    if (report.kind === 'definition') {
      const name = report.value && report.value.name;
      const params = Array.isArray(report.value && report.value.params) ? report.value.params.slice() : [];
      const def = report.functions && report.functions[name] ? report.functions[name] : null;
      if (opts.funcs && typeof opts.funcs === 'object') {
        opts.funcs[name] = { params, body: def && typeof def.body === 'string' ? def.body : null, source: raw };
      }
      const latex = report.latex || exprLatex || '';
      return {
        ok: true,
        type: 'function',
        input: raw,
        normalized,
        display: `${name}(${params.join(', ')}) defined`,
        displayAlt: null,
        exact: null,
        decimal: null,
        latex,
        exprLatex: latex,
        equationLatex: latex,
        value: null,
        approximate: false,
        assigned: { name, kind: 'function' },
        meta,
        error: null,
      };
    }
    if (report.kind === 'symbolic') {
      if (report.decimal !== null && report.decimal !== undefined && report.decimal !== '') {
        return valueReport(parseCoreDecimalValue(report.decimal), raw, normalized, opts, meta, exprLatex);
      }
      const name = findUndefinedIdentifier(normalized, opts, coreOptions);
      if (name) throw undefinedNameError(name);
      throw new CalcError('This result needs the advanced calculator', 'TYPE');
    }
    if (report.kind === 'number' || report.kind === 'complex' || report.kind === 'boolean') {
      return valueReport(coreValueToLegacy(report.value), raw, normalized, opts, meta, exprLatex);
    }
    if (report.kind === 'vector') {
      const comma = rewritten.indexOf(',');
      throw new CalcError('Unexpected “,”', 'PARSE', comma >= 0 ? comma : 0);
    }
    if (report.kind === 'matrix' || report.kind === 'solution' || report.kind === 'text') {
      throw new CalcError('This result needs the advanced calculator', 'TYPE');
    }
    return valueReport(coreValueToLegacy(report.value), raw, normalized, opts, meta, exprLatex);
  } catch (err) {
    return legacyError(err, raw, normalized);
  }
}

/** Parse only, without evaluating: returns { ok, latex, error }. */
export function expressionToLatex(input) {
  const raw = String(input ?? '').trim();
  if (!raw) return { ok: false, latex: '', error: 'Empty expression' };
  try {
    const normalized = normalizeInput(raw);
    const options = { solve: false, realRoots: true, implicitMultiplication: 'left', angleMode: 'deg' };
    return { ok: true, latex: Core.expressionToLatex(Core.parseInput(normalized, options)), error: null };
  } catch (err) {
    return { ok: false, latex: '', error: err instanceof CalcError ? err.message : String((err && err.message) || err) };
  }
}

/** Serialise a result value to LaTeX. */
export function valueToLatex(value, options = {}) {
  return formatValue(value, options).latex;
}

function coreArithmeticPair(a, b) {
  const left = legacyToCoreValue(a);
  const right = legacyToCoreValue(b);
  if (left.k === 'g' && right.k === 'c') {
    return [{ k: 'c', re: ratToNumber(makeRat(left.re, left.d)), im: ratToNumber(makeRat(left.im, left.d)) }, right];
  }
  if (left.k === 'c' && right.k === 'g') {
    return [left, { k: 'c', re: ratToNumber(makeRat(right.re, right.d)), im: ratToNumber(makeRat(right.im, right.d)) }];
  }
  return [left, right];
}

/** Arithmetic helpers used by the calculator's memory and history features. */
export function addValues(a, b) {
  try {
    const [left, right] = coreArithmeticPair(a, b);
    return coreValueToLegacy(Core.serializeValueObject(Core.addValues(left, right)));
  } catch (err) {
    if (err instanceof CalcError) throw err;
    throw new CalcError(err && err.message ? err.message : 'The values could not be added', 'TYPE');
  }
}

export function subtractValues(a, b) {
  try {
    const [left, right] = coreArithmeticPair(a, b);
    return coreValueToLegacy(Core.serializeValueObject(Core.subtractValues(left, right)));
  } catch (err) {
    if (err instanceof CalcError) throw err;
    throw new CalcError(err && err.message ? err.message : 'The values could not be subtracted', 'TYPE');
  }
}

export function zeroValue() { return rat(0n); }

/** Plain-text representation of a result value. */
export function valueToText(value, options = {}) {
  return formatValue(value, options).display;
}

/** Convert a decimal string such as "1.5e+3" to LaTeX. */
export function decimalTextToLatex(text) {
  const s = String(text ?? '');
  const m = /^(-?[0-9.]+)e([+-]?\d+)$/.exec(s);
  if (!m) return s;
  return `${m[1]} \\times 10^{${parseInt(m[2], 10)}}`;
}

/** LaTeX for an expression node. Canonical expression nodes come from parseInput. */
export function astToLatex(node) {
  if (node && typeof node.op === 'string') return Core.expressionToLatex(node);
  throw new CalcError('Unsupported expression node', 'TYPE');
}

/** Canonical report for advanced work (solving, matrices, calculus, statistics). */
export function evaluateAdvanced(input, options = {}) {
  return Core.evaluate(input, options);
}

/** Convert a canonical value object to the panel value shape and back. */
export function toCoreValue(value) { return legacyToCoreValue(value); }
export function fromCoreValue(value) { return coreValueToLegacy(value); }

export const __internals = {
  normalizeInput,
  ratTerminates,
  decimalExponentOfRat,
  core: Core,
};
