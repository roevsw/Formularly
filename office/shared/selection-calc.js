/**
 * Calculation engine behind the Word and PowerPoint task panes.
 *
 * The task panes share one pipeline:
 *   selection text / OMML / LaTeX  ->  classifyInput  ->  calculateSelection
 *     - local exact-rational evaluation for ordinary arithmetic (works offline)
 *     - local chemical equation balancing through the editor's chemistry engine
 *     - Formularly service tools for symbolic work, product prediction and molar mass
 *
 * Every failure is reported with a specific code and message; there is no generic
 * "could not reach the service" catch-all. Results keep both an exact form and a
 * decimal form so the interface can show 1/2 and 0.5 side by side.
 */
import { parseLatex } from '../../app/js/core/latex.js';
import { balanceChemicalEquation, isElement } from '../../app/js/core/chemistry.js';

export class CalcError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'CalcError';
    this.code = code;
  }
}

const ARROW_SRC = '(?:<=>|<->|<--|-->|<=|=>|->|<-|→|←|↔|⇌|⇄|⇒|⇐|⟺|⟹)';
const ARROW_RE = new RegExp(ARROW_SRC);

const FUNCTION_NAMES = new Set([
  'sin', 'cos', 'tan', 'sec', 'csc', 'cot',
  'asin', 'acos', 'atan', 'arcsin', 'arccos', 'arctan',
  'sinh', 'cosh', 'tanh', 'asinh', 'acosh', 'atanh',
  'sqrt', 'cbrt', 'exp', 'ln', 'log', 'log10', 'log2',
  'abs', 'floor', 'ceil', 'round', 'sign', 'mod',
  'gcd', 'lcm', 'min', 'max', 'ncr', 'npr', 'fact', 'factorial',
]);

function normalizeAngle(angle) {
  const a = String(angle || 'deg').toLowerCase();
  if (a === 'rad' || a === 'radian' || a === 'radians') return 'rad';
  if (a === 'grad' || a === 'gradian' || a === 'gradians' || a === 'gon') return 'grad';
  return 'deg';
}

// ---------------------------------------------------------------------------
// Input classification
// ---------------------------------------------------------------------------

export function stripMathDelimiters(text) {
  let s = String(text ?? '').trim();
  if (s.startsWith('$$') && s.endsWith('$$') && s.length >= 4) s = s.slice(2, -2).trim();
  else if (s.startsWith('$') && s.endsWith('$') && s.length >= 2) s = s.slice(1, -1).trim();
  else if (s.startsWith('\\(') && s.endsWith('\\)') && s.length >= 4) s = s.slice(2, -2).trim();
  else if (s.startsWith('\\[') && s.endsWith('\\]') && s.length >= 4) s = s.slice(2, -2).trim();
  return s;
}

/** True when every token in the text is a real element symbol, count, bracket or charge. */
export function looksLikeChemicalFormula(input) {
  let s = String(input ?? '').trim();
  if (!s) return false;
  s = s.replace(/^\\ce\{([\s\S]*)\}$/, '$1').replace(/\s+/g, '');
  if (!s) return false;
  s = s.replace(/\^\{[^}]*\}|\^[0-9+\-−]+/g, '').replace(/\((?:s|l|g|aq)\)/gi, '');
  s = s.replace(/^[0-9]+(?:\.[0-9]+)?/, '');
  let i = 0, elements = 0, digits = 0, other = 0;
  while (i < s.length) {
    const ch = s[i];
    if (/[A-Z]/.test(ch)) {
      let sym = ch;
      i++;
      if (i < s.length && /[a-z]/.test(s[i])) { sym += s[i]; i++; }
      if (!isElement(sym)) return false;
      elements++;
    } else if (/[0-9]/.test(ch)) {
      digits++;
      i++;
    } else if ('()[]·.*+-−₀₁₂₃₄₅₆₇₈₉'.includes(ch)) {
      other++;
      i++;
    } else {
      return false;
    }
  }
  return elements > 0 && (elements >= 2 || digits > 0 || other > 0);
}

/** True when the input is a constant expression the local evaluator can handle. */
export function isPureArithmetic(text) {
  const s = String(text ?? '').trim();
  if (!s) return false;
  if (/[=<>]/.test(s)) return false;
  if (/\\[A-Za-z]+/.test(s)) return false;
  const ids = s.match(/[A-Za-zπ]+/g) || [];
  for (const id of ids) {
    if (id === 'pi' || id === 'π' || id === 'e' || id === 'tau') continue;
    if (FUNCTION_NAMES.has(id.toLowerCase())) continue;
    return false;
  }
  return true;
}

/** Convert common plain-text maths into LaTeX for preview and typesetting. */
export function plainToLatex(input) {
  const src = String(input ?? '').trim();
  if (!src) return '';
  let out = '';
  let i = 0;
  const readBalanced = (start) => {
    let depth = 0;
    for (let j = start; j < src.length; j++) {
      if (src[j] === '(') depth++;
      else if (src[j] === ')') { depth--; if (depth === 0) return j; }
    }
    return -1;
  };
  while (i < src.length) {
    const ch = src[i];
    if (/[A-Za-z]/.test(ch)) {
      let j = i;
      while (j < src.length && /[A-Za-z]/.test(src[j])) j++;
      const word = src.slice(i, j);
      const lower = word.toLowerCase();
      let k = j;
      while (k < src.length && /\s/.test(src[k])) k++;
      if (src[k] === '(' && FUNCTION_NAMES.has(lower)) {
        const close = readBalanced(k);
        if (close !== -1) {
          const inner = plainToLatex(src.slice(k + 1, close));
          if (lower === 'sqrt') out += `\\sqrt{${inner}}`;
          else if (lower === 'cbrt') out += `\\sqrt[3]{${inner}}`;
          else if (lower === 'abs') out += `\\left|${inner}\\right|`;
          else out += `\\${lower}(${inner})`;
          i = close + 1;
          continue;
        }
      }
      if (word === 'pi') out += '\\pi ';
      else if (word === 'tau') out += '\\tau ';
      else if (FUNCTION_NAMES.has(lower)) out += `\\${lower} `;
      else out += word;
      i = j;
      continue;
    }
    if (ch === '*') { out += '\\cdot '; i++; continue; }
    if (ch === '×' || ch === '·' || ch === '∙') { out += '\\times '; i++; continue; }
    if (ch === '÷') { out += '\\div '; i++; continue; }
    if (ch === '−' || ch === '–') { out += '-'; i++; continue; }
    if (ch === '√') { out += '\\sqrt'; i++; continue; }
    if (ch === 'π') { out += '\\pi '; i++; continue; }
    if (ch === '>' && src[i + 1] === '=') { out += '\\ge '; i += 2; continue; }
    if (ch === '<' && src[i + 1] === '=') { out += '\\le '; i += 2; continue; }
    if (ch === '!' && src[i + 1] === '=') { out += '\\ne '; i += 2; continue; }
    if (ch === '-' && src[i + 1] === '>') { out += '\\to '; i += 2; continue; }
    if (ch === '<' && src[i + 1] === '-' && src[i + 2] === '>') { out += '\\leftrightarrow '; i += 3; continue; }
    if (ch === '<' && src[i + 1] === '=' && src[i + 2] === '>') { out += '\\rightleftharpoons '; i += 3; continue; }
    out += ch;
    i++;
  }
  return out.replace(/\s+/g, ' ').trim();
}

function reactionHasProducts(chemRaw) {
  const s = String(chemRaw || '');
  const m = s.match(ARROW_RE);
  if (!m || m.index == null) return true;
  let rest = s.slice(m.index + m[0].length).trim();
  rest = rest.replace(/^\[[^\]]*\]\s*/, '').replace(/^\[[^\]]*\]\s*/, '').trim();
  return rest.length > 0;
}

export function classifyInput(raw) {
  const original = String(raw ?? '');
  let text = stripMathDelimiters(original);
  const info = {
    kind: 'empty',
    raw: original,
    text,
    latex: '',
    chemRaw: null,
    hasArrow: false,
    hasEquals: false,
    isPureArithmetic: false,
    warnings: [],
  };
  if (!text) return info;

  // \ce{...} wrapper (mhchem)
  const ce = text.match(/^\\ce\{([\s\S]*)\}$/);
  if (ce) {
    info.kind = 'chemistry-latex';
    info.chemRaw = ce[1].trim();
    info.latex = `\\ce{${info.chemRaw}}`;
    info.hasArrow = ARROW_RE.test(info.chemRaw);
    info.hasEquals = /(?<![<>!=])=(?!=)/.test(info.chemRaw);
    return info;
  }

  // Plain reaction text using an arrow
  if (ARROW_RE.test(text) && !/\\[A-Za-z]+/.test(text)) {
    info.kind = 'chemistry';
    info.chemRaw = text;
    info.latex = `\\ce{${text}}`;
    info.hasArrow = true;
    return info;
  }

  // Reaction written with an equals sign: 2H2 + O2 = 2H2O
  if (/(?<![<>!=])=(?!=)/.test(text) && !text.includes('\\')) {
    const sides = text.split('=');
    if (sides.length === 2 && sides.every(side => side.split('+').every(part => looksLikeChemicalFormula(part)))) {
      info.kind = 'chemistry';
      info.chemRaw = `${sides[0].trim()} -> ${sides[1].trim()}`;
      info.latex = `\\ce{${info.chemRaw}}`;
      info.hasArrow = true;
      return info;
    }
  }

  // A single chemical formula, e.g. H2O or CuSO4·5H2O
  if (looksLikeChemicalFormula(text)) {
    info.kind = 'formula';
    info.chemRaw = text;
    info.latex = `\\ce{${text}}`;
    return info;
  }

  // LaTeX or caret/underscore maths
  if (/[\\^_{}]/.test(text)) {
    info.kind = 'latex';
    info.latex = text;
    info.hasEquals = /(?<![<>!=])=(?!=)/.test(text);
    info.isPureArithmetic = isPureArithmetic(text);
    return info;
  }

  info.kind = 'math';
  info.latex = plainToLatex(text);
  info.hasEquals = /(?<![<>!=])=(?!=)/.test(text);
  info.isPureArithmetic = isPureArithmetic(text);
  return info;
}

export function parsePreviewInput(raw) {
  const input = classifyInput(raw);
  if (input.kind === 'empty') {
    return { ok: false, input, latex: '', ast: null, warnings: [], error: { code: 'empty_input', message: '' } };
  }
  const latex = input.kind === 'chemistry' || input.kind === 'formula'
    ? `\\ce{${input.chemRaw}}`
    : input.latex;
  try {
    const parsed = parseLatex(latex, { style: 'display' });
    return { ok: true, input, latex, ast: parsed.doc, warnings: parsed.warnings || [], error: null };
  } catch (e) {
    return {
      ok: false, input, latex, ast: null, warnings: [],
      error: { code: 'parse_error', message: String(e?.message || e) },
    };
  }
}

// ---------------------------------------------------------------------------
// Exact rational arithmetic
// ---------------------------------------------------------------------------

function gcdBig(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) { [a, b] = [b, a % b]; }
  return a || 1n;
}

class Frac {
  constructor(n, d = 1n) {
    n = BigInt(n);
    d = BigInt(d);
    if (d === 0n) throw new CalcError('division_by_zero', 'Division by zero.');
    if (d < 0n) { n = -n; d = -d; }
    const g = gcdBig(n, d);
    this.n = n / g;
    this.d = d / g;
  }

  static parse(str) {
    const m = /^([+-]?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(String(str).trim());
    if (!m) throw new CalcError('parse_error', `Not a number: ${str}`);
    const sign = m[1] === '-' ? -1n : 1n;
    const fraction = m[3] || '';
    const exponent = m[4] ? parseInt(m[4], 10) : 0;
    let n = BigInt(m[2] + fraction) * sign;
    let d = 10n ** BigInt(fraction.length);
    if (exponent > 0) n *= 10n ** BigInt(exponent);
    else if (exponent < 0) d *= 10n ** BigInt(-exponent);
    return new Frac(n, d);
  }

  add(o) { return new Frac(this.n * o.d + o.n * this.d, this.d * o.d); }
  sub(o) { return new Frac(this.n * o.d - o.n * this.d, this.d * o.d); }
  mul(o) { return new Frac(this.n * o.n, this.d * o.d); }
  div(o) {
    if (o.n === 0n) throw new CalcError('division_by_zero', 'Division by zero.');
    return new Frac(this.n * o.d, this.d * o.n);
  }
  neg() { return new Frac(-this.n, this.d); }
  abs() { return this.n < 0n ? this.neg() : this; }
  isZero() { return this.n === 0n; }
  isInteger() { return this.d === 1n; }
  equals(o) { return this.n === o.n && this.d === o.d; }
  toNumber() { return Number(this.n) / Number(this.d); }

  pow(k) {
    let e = typeof k === 'bigint' ? k : BigInt(k);
    if (e === 0n) return new Frac(1n);
    const negative = e < 0n;
    if (negative) e = -e;
    if (e > 2000n) throw new CalcError('overflow', 'Exponent is too large for exact evaluation.');
    if (negative && this.n === 0n) throw new CalcError('division_by_zero', 'Zero cannot be raised to a negative power.');
    const n = this.n ** e;
    const d = this.d ** e;
    return negative ? new Frac(d, n) : new Frac(n, d);
  }

  isTerminating() {
    let d = this.d;
    while (d % 2n === 0n) d /= 2n;
    while (d % 5n === 0n) d /= 5n;
    return d === 1n;
  }

  toDecimalString(precision = 12) {
    if (this.d === 1n) return this.n.toString();
    if (this.isTerminating()) {
      const negative = this.n < 0n;
      const n = negative ? -this.n : this.n;
      const whole = n / this.d;
      let rem = n % this.d;
      let digits = '';
      let guard = 0;
      while (rem !== 0n && guard < 80) {
        rem *= 10n;
        digits += (rem / this.d).toString();
        rem %= this.d;
        guard++;
      }
      return (negative ? '-' : '') + whole.toString() + (digits ? '.' + digits : '');
    }
    return formatFloat(this.toNumber(), precision);
  }

  toLatex() {
    if (this.d === 1n) return this.n.toString();
    const negative = this.n < 0n;
    const n = negative ? -this.n : this.n;
    const body = `\\frac{${n}}{${this.d}}`;
    return negative ? `-${body}` : body;
  }
}

export function formatFloat(v, precision = 12) {
  if (!Number.isFinite(v)) throw new CalcError('math_error', 'The result is not a finite number.');
  if (v === 0) return '0';
  const abs = Math.abs(v);
  const p = Math.max(1, Math.min(15, Math.floor(precision) || 12));
  if (abs >= 1e15 || abs < 1e-9) {
    return v.toExponential(Math.max(0, Math.min(12, p - 1)))
      .replace(/e\+?(-?)0*(\d+)/, 'e$1$2')
      .replace(/\.?0+e/, 'e');
  }
  const rounded = Number(v.toPrecision(p));
  if (Number.isInteger(rounded)) return String(rounded);
  let s = String(rounded);
  if (s.includes('e')) s = rounded.toFixed(Math.max(0, p - 1 - Math.floor(Math.log10(abs))));
  return s;
}

// ---------------------------------------------------------------------------
// Local expression evaluator
// ---------------------------------------------------------------------------

function ratVal(f) { return { f, v: f.toNumber(), pi: null }; }
function intVal(n) { return ratVal(new Frac(BigInt(n))); }
function floatVal(v) { return { f: null, v, pi: null }; }
function piVal(f) {
  if (f.isZero()) return ratVal(f);
  return { f: null, v: f.toNumber() * Math.PI, pi: f };
}

function addVal(a, b) {
  if (a.pi || b.pi) {
    if (a.pi && b.pi) return piVal(a.pi.add(b.pi));
    return floatVal(a.v + b.v);
  }
  if (a.f && b.f) return ratVal(a.f.add(b.f));
  return floatVal(a.v + b.v);
}
function subVal(a, b) {
  if (a.pi || b.pi) {
    if (a.pi && b.pi) return piVal(a.pi.sub(b.pi));
    return floatVal(a.v - b.v);
  }
  if (a.f && b.f) return ratVal(a.f.sub(b.f));
  return floatVal(a.v - b.v);
}
function mulVal(a, b) {
  if (a.pi || b.pi) {
    if (a.pi && b.pi) return floatVal(a.v * b.v);
    const piv = a.pi || b.pi;
    const other = a.pi ? b : a;
    if (other.f) return piVal(other.f.mul(piv));
    return floatVal(a.v * b.v);
  }
  if (a.f && b.f) return ratVal(a.f.mul(b.f));
  return floatVal(a.v * b.v);
}
function divVal(a, b) {
  if (b.v === 0) throw new CalcError('division_by_zero', 'Division by zero.');
  if (a.pi || b.pi) {
    if (a.pi && b.pi) {
      if (b.pi.isZero()) throw new CalcError('division_by_zero', 'Division by zero.');
      return ratVal(a.pi.div(b.pi));
    }
    if (a.pi && b.f) return piVal(a.pi.div(b.f));
    return floatVal(a.v / b.v);
  }
  if (a.f && b.f) return ratVal(a.f.div(b.f));
  return floatVal(a.v / b.v);
}

function integerRoot(n, k) {
  if (n < 0n) return null;
  if (n < 2n) return n;
  if (k < 2 || k > 64) return null;
  const K = BigInt(k);
  let hi = 1n;
  while (hi ** K < n) hi *= 2n;
  let lo = 1n;
  while (lo <= hi) {
    const mid = (lo + hi) / 2n;
    const p = mid ** K;
    if (p === n) return mid;
    if (p < n) lo = mid + 1n;
    else hi = mid - 1n;
  }
  return null;
}

function exactRoot(frac, q) {
  const k = Number(q);
  if (!Number.isInteger(k) || k < 2 || k > 64) return null;
  if (frac.n < 0n && k % 2 === 0) return null;
  const sign = frac.n < 0n ? -1n : 1n;
  const rn = integerRoot(frac.n < 0n ? -frac.n : frac.n, k);
  const rd = integerRoot(frac.d, k);
  if (rn === null || rd === null) return null;
  return new Frac(sign * rn, rd);
}

function powVal(a, b) {
  if (b.pi) throw new CalcError('math_error', 'Exponents containing pi are not evaluated locally.');
  const exp = b.f;
  if (exp && exp.isInteger()) {
    const k = exp.n;
    if (a.pi) {
      if (k === 1n) return a;
      if (k === 0n) return intVal(1);
      return floatVal(Math.pow(a.v, Number(k)));
    }
    if (a.f) {
      if (k >= -2000n && k <= 2000n) return ratVal(a.f.pow(k));
      return floatVal(Math.pow(a.v, Number(k)));
    }
  }
  if (a.f && exp) {
    const root = exactRoot(a.f, exp.d);
    if (root) return ratVal(root.pow(exp.n));
  }
  const out = Math.pow(a.v, b.v);
  if (Number.isNaN(out)) throw new CalcError('math_error', 'The power is not a real number.');
  return floatVal(out);
}

function snapRational(x, tolerance = 1e-11) {
  if (!Number.isFinite(x)) return null;
  for (let q = 1; q <= 12; q++) {
    const p = Math.round(x * q);
    if (Math.abs(x - p / q) <= tolerance * Math.max(1, Math.abs(x))) return new Frac(BigInt(p), BigInt(q));
  }
  return null;
}

function snapValue(x) {
  const f = snapRational(x);
  return f ? ratVal(f) : floatVal(x);
}

function mod360(f) {
  const turns = f.div(new Frac(360n));
  let k = turns.n / turns.d;
  if (turns.n < 0n && turns.n % turns.d !== 0n) k -= 1n;
  return f.sub(new Frac(360n).mul(new Frac(k)));
}

const TRIG_EXACT = {
  sin: {
    '0': '0', '30': '1/2', '90': '1', '150': '1/2', '180': '0', '210': '-1/2', '270': '-1', '330': '-1/2',
  },
  cos: {
    '0': '1', '60': '1/2', '90': '0', '120': '-1/2', '180': '-1', '240': '-1/2', '270': '0', '300': '1/2',
  },
  tan: {
    '0': '0', '45': '1', '135': '-1', '180': '0', '225': '1', '315': '-1',
  },
};

function exactTrig(name, deg) {
  const reduced = mod360(deg);
  const key = reduced.isInteger() ? reduced.n.toString() : `${reduced.n}/${reduced.d}`;
  const table = TRIG_EXACT[name] || {};
  if (Object.prototype.hasOwnProperty.call(table, key)) {
    const [n, d = '1'] = table[key].split('/');
    return ratVal(new Frac(BigInt(n), BigInt(d)));
  }
  if (name === 'tan' && (reduced.equals(new Frac(90n)) || reduced.equals(new Frac(270n)))) {
    throw new CalcError('math_error', 'tan is undefined at 90 degrees.');
  }
  return null;
}

function trigVal(name, arg, angle) {
  let deg = null;
  if (angle === 'rad') {
    if (arg.pi) deg = arg.pi.mul(new Frac(180n));
  } else if (angle === 'grad') {
    if (arg.f) deg = arg.f.mul(new Frac(9n, 10n));
  } else if (arg.f) {
    deg = arg.f;
  }
  if (deg) {
    const exact = exactTrig(name, deg);
    if (exact) return exact;
  }
  const radians = arg.pi ? arg.v : (angle === 'rad' ? arg.v : (angle === 'grad' ? arg.v * 0.9 : arg.v) * Math.PI / 180);
  return snapValue(Math[name](radians));
}

function inverseTrigVal(name, arg, angle) {
  const fn = name === 'asin' || name === 'arcsin' ? 'asin' : (name === 'acos' || name === 'arccos' ? 'acos' : 'atan');
  if (fn !== 'atan' && (arg.v < -1 || arg.v > 1)) {
    throw new CalcError('math_error', `${name} is only defined for inputs between -1 and 1.`);
  }
  const radians = Math[fn](arg.v);
  const degrees = radians * 180 / Math.PI;
  if (angle === 'rad') {
    const f = snapRational(degrees / 180);
    if (f) return piVal(f);
    return floatVal(radians);
  }
  if (angle === 'grad') {
    const f = snapRational(degrees / 0.9);
    return f ? ratVal(f) : floatVal(degrees / 0.9);
  }
  const f = snapRational(degrees);
  return f ? ratVal(f) : floatVal(degrees);
}

function factorialBig(n) {
  if (!n.isInteger() || n.n < 0n) throw new CalcError('math_error', 'Factorial needs a non-negative integer.');
  if (n.n > 5000n) throw new CalcError('overflow', 'Factorial input is too large.');
  let out = 1n;
  for (let i = 2n; i <= n.n; i++) out *= i;
  return out;
}

function requireInt(val, label) {
  if (!val.f || !val.f.isInteger()) throw new CalcError('math_error', `${label} needs an integer.`);
  return val.f.n;
}

function callFunction(name, args, angle) {
  const lower = String(name || '').toLowerCase();
  const need = (min, max = min) => {
    if (args.length < min || args.length > max) {
      throw new CalcError('parse_error', `${name} expects ${min === max ? min : `${min} to ${max}`} argument${max === 1 ? '' : 's'}.`);
    }
  };
  switch (lower) {
    case 'sin': case 'cos': case 'tan': case 'sec': case 'csc': case 'cot': {
      need(1);
      if (lower === 'sec' || lower === 'csc' || lower === 'cot') {
        const base = lower === 'sec' ? 'cos' : (lower === 'csc' ? 'sin' : 'tan');
        return divVal(intVal(1), trigVal(base, args[0], angle));
      }
      return trigVal(lower, args[0], angle);
    }
    case 'asin': case 'acos': case 'atan': case 'arcsin': case 'arccos': case 'arctan':
      need(1);
      return inverseTrigVal(lower, args[0], angle);
    case 'sinh': case 'cosh': case 'tanh':
      need(1);
      return snapValue(Math[lower](args[0].v));
    case 'asinh': need(1); return snapValue(Math.asinh(args[0].v));
    case 'acosh': need(1); return snapValue(Math.acosh(args[0].v));
    case 'atanh': need(1); return snapValue(Math.atanh(args[0].v));
    case 'sqrt': {
      need(1);
      const x = args[0];
      if (x.f) {
        if (x.f.n < 0n) throw new CalcError('math_error', 'The square root of a negative number needs complex arithmetic, which is handled by the Formularly service.');
        const root = exactRoot(x.f, 2);
        return root ? ratVal(root) : floatVal(Math.sqrt(x.v));
      }
      if (x.v < 0) throw new CalcError('math_error', 'The square root of a negative number needs complex arithmetic, which is handled by the Formularly service.');
      return floatVal(Math.sqrt(x.v));
    }
    case 'cbrt': {
      need(1);
      const x = args[0];
      if (x.f) {
        const root = exactRoot(x.f, 3);
        if (root) return ratVal(root);
      }
      return floatVal(Math.cbrt(x.v));
    }
    case 'exp': need(1); return snapValue(Math.exp(args[0].v));
    case 'ln': {
      need(1);
      if (args[0].v <= 0) throw new CalcError('math_error', 'ln is defined for positive numbers.');
      if (args[0].f && args[0].f.equals(new Frac(1n))) return intVal(0);
      return snapValue(Math.log(args[0].v));
    }
    case 'log10': {
      need(1);
      if (args[0].v <= 0) throw new CalcError('math_error', 'log is defined for positive numbers.');
      return snapValue(Math.log10(args[0].v));
    }
    case 'log2': {
      need(1);
      if (args[0].v <= 0) throw new CalcError('math_error', 'log2 is defined for positive numbers.');
      return snapValue(Math.log2(args[0].v));
    }
    case 'log': {
      need(1, 2);
      if (args[0].v <= 0) throw new CalcError('math_error', 'log is defined for positive numbers.');
      if (args.length === 1) return snapValue(Math.log10(args[0].v));
      if (args[1].v <= 0 || args[1].v === 1) throw new CalcError('math_error', 'The logarithm base must be positive and not 1.');
      return snapValue(Math.log(args[0].v) / Math.log(args[1].v));
    }
    case 'abs': {
      need(1);
      const x = args[0];
      if (x.pi) return piVal(x.pi.abs());
      if (x.f) return ratVal(x.f.abs());
      return floatVal(Math.abs(x.v));
    }
    case 'floor': {
      need(1);
      if (args[0].f) {
        const f = args[0].f;
        let q = f.n / f.d;
        if (f.n < 0n && f.n % f.d !== 0n) q -= 1n;
        return ratVal(new Frac(q));
      }
      return floatVal(Math.floor(args[0].v));
    }
    case 'ceil': {
      need(1);
      if (args[0].f) {
        const f = args[0].f;
        let q = f.n / f.d;
        if (f.n > 0n && f.n % f.d !== 0n) q += 1n;
        return ratVal(new Frac(q));
      }
      return floatVal(Math.ceil(args[0].v));
    }
    case 'round': {
      need(1, 2);
      if (args.length === 2) {
        const digits = Number(requireInt(args[1], 'round digits'));
        const scale = 10 ** digits;
        return floatVal(Math.round(args[0].v * scale) / scale);
      }
      const f = args[0].f;
      if (f) {
        const neg = f.n < 0n;
        const n = neg ? -f.n : f.n;
        const q = (n * 2n + f.d) / (f.d * 2n);
        return ratVal(new Frac(neg ? -q : q));
      }
      return floatVal(Math.round(args[0].v));
    }
    case 'sign': {
      need(1);
      if (args[0].v === 0) return intVal(0);
      return intVal(args[0].v > 0 ? 1 : -1);
    }
    case 'mod': {
      need(2);
      const a = requireInt(args[0], 'mod');
      const b = requireInt(args[1], 'mod');
      if (b === 0n) throw new CalcError('division_by_zero', 'Division by zero.');
      return ratVal(new Frac(((a % b) + b) % b));
    }
    case 'gcd': {
      need(2, 8);
      let g = 0n;
      for (const a of args) g = gcdBig(g, requireInt(a, 'gcd'));
      return ratVal(new Frac(g));
    }
    case 'lcm': {
      need(2, 8);
      let l = 1n;
      for (const a of args) {
        const v = requireInt(a, 'lcm');
        l = (l / gcdBig(l, v)) * v;
      }
      return ratVal(new Frac(l));
    }
    case 'min': case 'max': {
      need(1, 8);
      return args.reduce((best, cur) => (lower === 'min' ? (cur.v < best.v ? cur : best) : (cur.v > best.v ? cur : best)));
    }
    case 'ncr': {
      need(2);
      const n = requireInt(args[0], 'nCr');
      const r = requireInt(args[1], 'nCr');
      if (n < 0n || r < 0n || r > n) throw new CalcError('math_error', 'nCr needs 0 <= r <= n.');
      let out = 1n;
      for (let i = 1n; i <= r; i++) out = (out * (n - r + i)) / i;
      return ratVal(new Frac(out));
    }
    case 'npr': {
      need(2);
      const n = requireInt(args[0], 'nPr');
      const r = requireInt(args[1], 'nPr');
      if (n < 0n || r < 0n || r > n) throw new CalcError('math_error', 'nPr needs 0 <= r <= n.');
      let out = 1n;
      for (let i = 0n; i < r; i++) out *= n - i;
      return ratVal(new Frac(out));
    }
    case 'fact': case 'factorial':
      need(1);
      if (!args[0].f) throw new CalcError('math_error', 'Factorial needs a non-negative integer.');
      return ratVal(new Frac(factorialBig(args[0].f)));
    default:
      throw new CalcError('unsupported', `Unknown function "${name}".`);
  }
}

function preprocessExpression(raw) {
  return String(raw ?? '')
    .replace(/[−–—]/g, '-')
    .replace(/[×·∙]/g, '*')
    .replace(/÷/g, '/')
    .replace(/π/g, ' pi ')
    .replace(/√/g, ' sqrt ')
    .replace(/\s+/g, ' ')
    .trim();
}

function tokenizeExpr(src) {
  const tokens = [];
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (/\s/.test(ch)) { i++; continue; }
    if (/[0-9.]/.test(ch)) {
      const m = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(src.slice(i));
      if (!m) throw new CalcError('parse_error', `Unexpected "${ch}" at position ${i + 1}.`);
      tokens.push({ type: 'num', value: m[0] });
      i += m[0].length;
      continue;
    }
    if (/[A-Za-z_]/.test(ch)) {
      const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(src.slice(i));
      tokens.push({ type: 'id', value: m[0] });
      i += m[0].length;
      continue;
    }
    if ('+-*/^%'.includes(ch)) { tokens.push({ type: 'op', value: ch }); i++; continue; }
    if (ch === '(' || ch === '[') { tokens.push({ type: 'lparen' }); i++; continue; }
    if (ch === ')' || ch === ']') { tokens.push({ type: 'rparen' }); i++; continue; }
    if (ch === ',') { tokens.push({ type: 'comma' }); i++; continue; }
    if (ch === '!') { tokens.push({ type: 'op', value: '!' }); i++; continue; }
    throw new CalcError('parse_error', `Unexpected character "${ch}" at position ${i + 1}.`);
  }
  return tokens;
}

class ExprParser {
  constructor(tokens, opts) {
    this.tokens = tokens;
    this.i = 0;
    this.opts = opts || {};
  }

  peek() { return this.tokens[this.i]; }
  next() { return this.tokens[this.i++]; }

  parse() {
    if (!this.tokens.length) throw new CalcError('parse_error', 'Nothing to evaluate.');
    const value = this.parseExpr();
    if (this.i < this.tokens.length) {
      const t = this.peek();
      throw new CalcError('parse_error', `Unexpected ${t.type === 'id' ? `"${t.value}"` : t.value || t.type} in the expression.`);
    }
    return value;
  }

  parseExpr() {
    let left = this.parseTerm();
    for (;;) {
      const t = this.peek();
      if (!t || t.type !== 'op' || (t.value !== '+' && t.value !== '-')) break;
      this.next();
      const right = this.parseTerm();
      left = t.value === '+' ? addVal(left, right) : subVal(left, right);
    }
    return left;
  }

  parseTerm() {
    let left = this.parseUnary();
    for (;;) {
      const t = this.peek();
      if (!t) break;
      if (t.type === 'op' && (t.value === '*' || t.value === '/')) {
        this.next();
        const right = this.parseUnary();
        left = t.value === '*' ? mulVal(left, right) : divVal(left, right);
        continue;
      }
      if (t.type === 'num' || t.type === 'id' || t.type === 'lparen') {
        const right = this.parseUnary();
        left = mulVal(left, right);
        continue;
      }
      break;
    }
    return left;
  }

  parseUnary() {
    const t = this.peek();
    if (t && t.type === 'op' && (t.value === '+' || t.value === '-')) {
      this.next();
      const v = this.parseUnary();
      return t.value === '-' ? subVal(intVal(0), v) : v;
    }
    return this.parsePower();
  }

  parsePower() {
    const base = this.parsePostfix();
    const t = this.peek();
    if (t && t.type === 'op' && t.value === '^') {
      this.next();
      const exponent = this.parseUnary();
      return powVal(base, exponent);
    }
    return base;
  }

  parsePostfix() {
    let v = this.parsePrimary();
    for (;;) {
      const t = this.peek();
      if (!t || t.type !== 'op') break;
      if (t.value === '!') {
        this.next();
        if (!v.f) throw new CalcError('math_error', 'Factorial needs a non-negative integer.');
        v = ratVal(new Frac(factorialBig(v.f)));
        continue;
      }
      if (t.value === '%') {
        this.next();
        v = divVal(v, intVal(100));
        continue;
      }
      break;
    }
    return v;
  }

  parsePrimary() {
    const t = this.next();
    if (!t) throw new CalcError('parse_error', 'Unexpected end of expression.');
    if (t.type === 'num') return ratVal(Frac.parse(t.value));
    if (t.type === 'lparen') {
      const v = this.parseExpr();
      const close = this.next();
      if (!close || close.type !== 'rparen') throw new CalcError('parse_error', 'Missing closing parenthesis.');
      return v;
    }
    if (t.type === 'id') {
      const name = t.value;
      const lower = name.toLowerCase();
      if (this.peek()?.type === 'lparen') {
        this.next();
        const args = [];
        if (this.peek()?.type !== 'rparen') {
          args.push(this.parseExpr());
          while (this.peek()?.type === 'comma') {
            this.next();
            args.push(this.parseExpr());
          }
        }
        const close = this.next();
        if (!close || close.type !== 'rparen') {
          throw new CalcError('parse_error', `Missing closing parenthesis after ${name}(.`);
        }
        return callFunction(name, args, this.opts.angle || 'deg');
      }
      if (name === 'pi') return piVal(new Frac(1n));
      if (name === 'tau') return piVal(new Frac(2n));
      if (name === 'e') return floatVal(Math.E);
      if (FUNCTION_NAMES.has(lower)) {
        const arg = this.parseUnary();
        return callFunction(name, [arg], this.opts.angle || 'deg');
      }
      throw new CalcError('unsupported', `Unknown symbol "${name}". Local evaluation handles numbers, constants (pi, e) and standard functions; use the Formularly service for symbolic variables.`);
    }
    throw new CalcError('parse_error', `Unexpected ${t.value || t.type}.`);
  }
}

function formatValue(val, opts = {}) {
  const precision = opts.precision ?? 12;
  if (val.f) {
    const frac = val.f;
    const exact = frac.d === 1n ? frac.n.toString() : `${frac.n}/${frac.d}`;
    const exactLatex = frac.toLatex();
    const decimal = frac.toDecimalString(precision);
    return {
      exact,
      exactLatex,
      decimal,
      latex: exactLatex,
      plain: exact,
      value: frac.toNumber(),
    };
  }
  const decimal = formatFloat(val.v, precision);
  return { exact: null, exactLatex: null, decimal, latex: decimal, plain: decimal, value: val.v };
}

export function evaluateExpression(raw, opts = {}) {
  const text = String(raw ?? '').trim();
  if (!text) {
    return { ok: false, mode: 'evaluate', error: { code: 'empty_input', message: 'Enter an expression to calculate.' } };
  }
  try {
    const src = preprocessExpression(text);
    const tokens = tokenizeExpr(src);
    const parser = new ExprParser(tokens, { angle: normalizeAngle(opts.angle) });
    const val = parser.parse();
    if (!Number.isFinite(val.v)) throw new CalcError('math_error', 'The result is not a finite number.');
    const formatted = formatValue(val, { precision: opts.precision });
    const summary = formatted.exact && formatted.decimal && formatted.exact !== formatted.decimal
      ? `${formatted.exact} = ${formatted.decimal}`
      : formatted.plain;
    return {
      ok: true,
      mode: 'evaluate',
      source: 'local',
      result: {
        latex: formatted.latex,
        exact: formatted.exact,
        decimal: formatted.decimal,
        plain: formatted.plain,
        summary,
        steps: [],
        verified: true,
        value: formatted.value,
        input: text,
      },
    };
  } catch (e) {
    const code = e instanceof CalcError ? e.code : 'math_error';
    return { ok: false, mode: 'evaluate', error: { code, message: String(e?.message || e) } };
  }
}

// ---------------------------------------------------------------------------
// Chemistry balancing (local, offline)
// ---------------------------------------------------------------------------

export function normalizeSteps(steps) {
  if (!Array.isArray(steps)) return [];
  const out = [];
  steps.forEach((s, i) => {
    if (s == null) return;
    if (typeof s === 'string') {
      const text = s.trim();
      if (text) out.push({ rule: `Step ${i + 1}`, detail: '', latex: text });
      return;
    }
    const rawRule = String(s.rule || s.strategy || s.kind || s.title || `Step ${i + 1}`).trim();
    const rule = /^[a-z0-9_]+$/.test(rawRule)
      ? rawRule.replace(/_/g, ' ').replace(/^./, ch => ch.toUpperCase())
      : rawRule;
    const detail = String(s.detail || s.explanation || s.description || s.formula || s.text || '').trim();
    const latex = String(s.latex || s.result_latex || s.derivative_latex || s.expression_latex || s.result || s.expression || '').trim();
    out.push({ rule: rule || `Step ${i + 1}`, detail, latex });
  });
  return out;
}

export function balanceChemistryLocal(input) {
  const raw = String(input ?? '').trim();
  if (!raw) return { ok: false, error: { code: 'empty_input', message: 'Enter a chemical reaction to balance.' } };
  try {
    const res = balanceChemicalEquation(raw);
    if (!res || !res.equation) throw new Error('The balancer returned no equation.');
    if (res.verified === false) {
      return {
        ok: false,
        error: { code: 'balance_unverified', message: `The balancer produced ${res.equation}, but the atom and charge check failed. Check the formulas.` },
      };
    }
    const latex = res.latex || `\\ce{${res.equation}}`;
    const steps = [
      { rule: 'Balance atoms and charge', detail: `Coefficients: ${res.coefficients.join(', ')}`, latex: '' },
      { rule: 'Balanced equation', detail: res.equation, latex },
    ];
    return {
      ok: true,
      mode: 'balance',
      source: 'local',
      result: {
        latex,
        exact: res.equation,
        decimal: null,
        plain: res.equation,
        summary: `Balanced equation: ${res.equation}`,
        steps,
        verified: true,
        coefficients: res.coefficients,
        raw: res,
      },
    };
  } catch (e) {
    return { ok: false, mode: 'balance', error: { code: 'chemistry_error', message: String(e?.message || e) } };
  }
}

// ---------------------------------------------------------------------------
// Formularly service client
// ---------------------------------------------------------------------------

export function extractErrorMessage(data) {
  if (!data) return '';
  const candidates = [
    data.error,
    data.result?.error,
    data.result?.error_message,
    data.error_message,
    data.message,
    data.result?.message,
    data.result?.detail,
  ];
  for (const c of candidates) {
    if (typeof c === 'string' && c.trim()) return c.trim();
    if (c && typeof c === 'object') {
      const m = c.message || c.detail || c.error;
      if (typeof m === 'string' && m.trim()) return m.trim();
      if (m && typeof m === 'object' && typeof m.message === 'string' && m.message.trim()) return m.message.trim();
    }
  }
  return '';
}

function extractErrorCode(data) {
  if (!data) return '';
  const candidates = [data.result?.error, data.error, data.result];
  for (const c of candidates) {
    if (c && typeof c === 'object' && typeof c.code === 'string' && c.code.trim()) return c.code.trim();
  }
  return '';
}

function fail(code, message, detail = null) {
  return { ok: false, error: { code: code || 'compute_error', message: String(message || 'The calculation failed.'), detail } };
}

export async function callServiceTool(name, args = {}, opts = {}) {
  const {
    fetchImpl = null,
    baseUrl = '',
    timeoutMs = 25000,
  } = opts;
  const fetchFn = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  const url = `${String(baseUrl || '').replace(/\/$/, '')}/api/tools/call`;
  if (!fetchFn) {
    return fail('server_unavailable', `No HTTP client is available to reach the Formularly service at ${url}.`);
  }
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, Math.max(100, Number(timeoutMs) || 25000));
  try {
    const res = await fetchFn(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, arguments: args || {} }),
      signal: controller.signal,
    });
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = null; }
    if (!res.ok) {
      const msg = extractErrorMessage(data) || (text && text.trim().slice(0, 300)) || res.statusText || `HTTP ${res.status}`;
      return fail('http_error', `The Formularly service returned HTTP ${res.status}: ${msg}`);
    }
    if (!data || typeof data !== 'object') {
      return fail('bad_response', 'The Formularly service returned a response that is not valid JSON.');
    }
    if (data.ok === false) {
      const code = extractErrorCode(data) || 'compute_error';
      const msg = extractErrorMessage(data) || 'The Formularly service could not compute this input.';
      return fail(code, msg, data);
    }
    const result = data.result ?? data;
    if (result == null || (typeof result === 'object' && Object.keys(result).length === 0)) {
      return fail('no_result', 'The Formularly service reported success but returned an empty result.');
    }
    return { ok: true, result };
  } catch (e) {
    if (timedOut || e?.name === 'AbortError' || /\baborted\b/i.test(String(e?.message || ''))) {
      return fail('timeout', `The Formularly service did not answer within ${Math.round((Number(timeoutMs) || 25000) / 1000)} s.`);
    }
    const detail = String(e?.message || e || 'network error');
    return fail(
      'server_unavailable',
      `The Formularly service is not reachable at ${url}. Start it with "formularly serve --https --port 8443" and try again.`,
      detail,
    );
  } finally {
    clearTimeout(timer);
  }
}

// ---------------------------------------------------------------------------
// Mode resolution and result normalisation
// ---------------------------------------------------------------------------

export function resolveMode(classified, requested = 'auto') {
  const mode = String(requested || 'auto').toLowerCase();
  if (mode && mode !== 'auto') return mode;
  const isChem = classified.kind === 'chemistry' || classified.kind === 'chemistry-latex';
  if (isChem) {
    if (!classified.hasArrow) return 'molar_mass';
    return reactionHasProducts(classified.chemRaw) ? 'balance' : 'predict';
  }
  if (classified.kind === 'formula') return 'molar_mass';
  const text = classified.text || '';
  if (/(?<![<>!=])=(?!=)/.test(text)) return 'solve';
  if (/\\int|∫/.test(text)) return 'integrate';
  if (/\\frac\{\s*d\s*\}|\\mathrm\{d\}\s*\/\s*d|(?:^|\s)d\s*\/\s*d[a-zA-Z]|\\diff\b|derivative/i.test(text)) return 'differentiate';
  if (classified.isPureArithmetic || isPureArithmetic(text)) return 'evaluate';
  return 'simplify';
}

function pickLatex(r, mode) {
  if (!r || typeof r !== 'object') return '';
  const direct = r.latex || r.result_latex || r.derivative_latex || r.antiderivative_latex
    || r.integral_latex || r.equation_latex || r.simplified_latex || '';
  if (direct) return String(direct).trim();
  if (Array.isArray(r.solutions_latex) && r.solutions_latex.length) return r.solutions_latex.join(', ');
  if (mode === 'balance' && r.equation) return `\\ce{${r.equation}}`;
  if (typeof r.result === 'string' && /[\\^_{}=]/.test(r.result)) return r.result;
  return '';
}

function normalizeToolResult(mode, r, input) {
  const raw = r || {};
  const latex = pickLatex(raw, mode);
  const summary = String(raw.summary || raw.message || raw.explanation || '').trim();
  const steps = normalizeSteps(raw.steps);
  if (mode === 'balance') {
    const equation = String(raw.equation || raw.balanced || raw.result || '').replace(/^\\ce\{([\s\S]*)\}$/, '$1').trim();
    const plain = equation || String(latex || '').replace(/^\\ce\{([\s\S]*)\}$/, '$1').trim();
    return {
      latex: latex || (equation ? `\\ce{${equation}}` : ''),
      exact: plain || null,
      decimal: null,
      plain,
      summary: summary || (plain ? `Balanced equation: ${plain}` : ''),
      steps,
      verified: raw.verified ?? null,
      coefficients: raw.coefficients ?? null,
      raw,
    };
  }
  if (mode === 'predict') {
    const equation = String(raw.equation || raw.balanced || raw.reaction || '').replace(/^\\ce\{([\s\S]*)\}$/, '$1').trim();
    const plain = equation || String(latex || '').replace(/^\\ce\{([\s\S]*)\}$/, '$1').trim();
    return {
      latex: latex || (equation ? `\\ce{${equation}}` : ''),
      exact: plain || null,
      decimal: null,
      plain,
      summary: summary || (plain ? `Predicted reaction: ${plain}` : ''),
      steps,
      verified: raw.verified ?? null,
      confidence: raw.confidence ?? raw.certainty ?? null,
      reactionType: raw.reaction_type ?? raw.type ?? null,
      raw,
    };
  }
  if (mode === 'molar_mass') {
    const value = raw.molar_mass ?? raw.molarMass ?? raw.value ?? raw.result ?? '';
    const unit = raw.unit || 'g/mol';
    const plain = value !== '' && value != null ? `${value}${raw.formatted ? '' : ' ' + unit}` : String(latex || '');
    return {
      latex: latex || String(value ?? ''),
      exact: value !== '' && value != null ? String(value) : null,
      decimal: value !== '' && value != null ? String(value) : null,
      plain,
      summary: summary || (plain ? `Molar mass: ${plain}` : ''),
      steps,
      verified: raw.verified ?? null,
      raw,
    };
  }
  const plain = String(raw.result ?? raw.value ?? '').trim() || String(latex || '').trim() || (input?.chemRaw || input?.text || '');
  return {
    latex,
    exact: raw.exact ?? null,
    decimal: raw.decimal ?? null,
    plain,
    summary,
    steps,
    verified: raw.verified ?? null,
    raw,
  };
}

function wrapOk(input, mode, source, result) {
  return { ok: true, mode, input, source, result, error: null };
}

function wrapErr(input, mode, error) {
  const e = error && typeof error === 'object' ? error : { code: 'compute_error', message: String(error || 'Calculation failed.') };
  return {
    ok: false,
    mode,
    input,
    source: null,
    result: null,
    error: { code: e.code || 'compute_error', message: String(e.message || e), detail: e.detail ?? null },
  };
}

function combineBalanceErrors(local, service) {
  const lm = local?.message || 'The local balancer could not balance this reaction.';
  const sm = service?.message || 'The service could not balance this reaction.';
  if (service?.code === 'server_unavailable') {
    return { code: local?.code || 'chemistry_error', message: `${lm} (${sm})` };
  }
  return { code: service?.code || local?.code || 'chemistry_error', message: `${lm} ${sm}` };
}

async function runServiceMode(input, mode, opts) {
  const tools = {
    solve: 'solve_equation',
    simplify: 'simplify_expression',
    differentiate: 'differentiate',
    integrate: 'integrate',
    limit: 'limit',
    series: 'series',
  };
  const tool = tools[mode];
  if (!tool) return wrapErr(input, mode, { code: 'unsupported', message: `The action "${mode}" is not supported.` });
  const text = input.text;
  const args = { latex: text, equation: text, expression: text, input: text };
  if (mode === 'differentiate' || mode === 'limit' || mode === 'series') args.variable = opts.variable || 'x';
  if (mode === 'integrate') {
    const bounds = String(text).match(/\\int_\{([^{}]+)\}\^\{([^{}]+)\}/);
    if (bounds) {
      args.lower = bounds[1];
      args.upper = bounds[2];
    }
  }
  if (mode === 'series') args.order = opts.order || 6;
  const svc = await callServiceTool(tool, args, opts);
  if (!svc.ok) return wrapErr(input, mode, svc.error);
  const result = normalizeToolResult(mode, svc.result, input);
  if (!result.latex && !result.plain) {
    return wrapErr(input, mode, {
      code: 'no_result',
      message: `The Formularly service returned a ${mode} response without a result expression.`,
    });
  }
  return wrapOk(input, mode, 'service', result);
}

export async function calculateSelection(raw, opts = {}) {
  const input = classifyInput(raw);
  const mode = resolveMode(input, opts.mode || 'auto');
  if (input.kind === 'empty') {
    return wrapErr(input, mode, { code: 'empty_input', message: 'Select or type an equation or reaction to calculate.' });
  }
  const isChem = input.kind === 'chemistry' || input.kind === 'chemistry-latex' || input.kind === 'formula';
  const chemRaw = input.chemRaw ?? input.text;

  try {
    if (mode === 'evaluate') {
      const local = evaluateExpression(input.text, { angle: opts.angle, precision: opts.precision });
      if (local.ok) return wrapOk(input, mode, 'local', local.result);
      if ((opts.mode || 'auto') !== 'auto') return wrapErr(input, mode, local.error);
      return await runServiceMode(input, 'simplify', opts);
    }

    if (mode === 'balance') {
      if (!isChem) {
        return wrapErr(input, mode, {
          code: 'not_chemistry',
          message: 'Balancing needs a chemical reaction with an arrow, for example "CH4 + O2 -> CO2 + H2O".',
        });
      }
      const local = balanceChemistryLocal(chemRaw);
      if (local.ok) return wrapOk(input, mode, 'local', local.result);
      const svc = await callServiceTool('balance_chemical_equation', {
        equation: input.kind === 'chemistry-latex' ? input.latex : chemRaw,
        input: chemRaw,
      }, opts);
      if (svc.ok) return wrapOk(input, mode, 'service', normalizeToolResult('balance', svc.result, input));
      return wrapErr(input, mode, combineBalanceErrors(local.error, svc.error));
    }

    if (mode === 'predict') {
      if (!isChem) {
        return wrapErr(input, mode, {
          code: 'not_chemistry',
          message: 'Product prediction needs reactants, for example "CH4 + O2 ->".',
        });
      }
      if (reactionHasProducts(chemRaw) && opts.forcePredict !== true) {
        const local = balanceChemistryLocal(chemRaw);
        if (local.ok) {
          return wrapOk(input, 'balance', 'local', {
            ...local.result,
            summary: `${local.result.summary} The equation already lists products, so it was balanced.`,
          });
        }
      }
      const svc = await callServiceTool('predict_products', { reactants: chemRaw, equation: chemRaw }, opts);
      if (svc.ok) return wrapOk(input, mode, 'service', normalizeToolResult('predict', svc.result, input));
      const err = { ...svc.error };
      if (err.code === 'unknown_tool') {
        err.message = 'Product prediction is not available in this Formularly service build (the "predict_products" tool is missing). Write the products after the arrow to balance the reaction instead.';
      }
      return wrapErr(input, mode, err);
    }

    if (mode === 'molar_mass') {
      if (!isChem) {
        return wrapErr(input, mode, { code: 'not_chemistry', message: 'Molar mass needs a chemical formula, for example "H2O" or "CuSO4·5H2O".' });
      }
      const svc = await callServiceTool('molar_mass', { formula: chemRaw }, opts);
      if (svc.ok) return wrapOk(input, mode, 'service', normalizeToolResult('molar_mass', svc.result, input));
      const err = { ...svc.error };
      if (err.code === 'unknown_tool') {
        err.message = 'Molar mass is not available in this Formularly service build (the "molar_mass" tool is missing).';
      }
      return wrapErr(input, mode, err);
    }

    return await runServiceMode(input, mode, opts);
  } catch (e) {
    return wrapErr(input, mode, { code: e instanceof CalcError ? e.code : 'internal_error', message: String(e?.message || e) });
  }
}

export const __testing = {
  Frac,
  formatValue,
  tokenizeExpr,
  ExprParser,
  reactionHasProducts,
};
