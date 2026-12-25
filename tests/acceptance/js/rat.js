// Exact rational arithmetic over BigInt and parsers for canonical number and
// complex literals. Everything here avoids floating point so expectations such
// as "1/2" and "0.5" are compared exactly.

export function gcdBig(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b !== 0n) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a;
}

export class Rational {
  constructor(n, d = 1n) {
    if (typeof n !== 'bigint' || typeof d !== 'bigint') {
      throw new TypeError('Rational requires BigInt numerator and denominator');
    }
    if (d === 0n) throw new RangeError('Rational with zero denominator');
    if (d < 0n) {
      n = -n;
      d = -d;
    }
    const g = gcdBig(n, d);
    this.n = n / g;
    this.d = d / g;
  }

  add(o) { return new Rational(this.n * o.d + o.n * this.d, this.d * o.d); }
  sub(o) { return new Rational(this.n * o.d - o.n * this.d, this.d * o.d); }
  mul(o) { return new Rational(this.n * o.n, this.d * o.d); }
  div(o) {
    if (o.n === 0n) throw new RangeError('division by zero');
    return new Rational(this.n * o.d, this.d * o.n);
  }
  neg() { return new Rational(-this.n, this.d); }
  abs() { return this.n < 0n ? this.neg() : this; }
  inv() {
    if (this.n === 0n) throw new RangeError('inverse of zero');
    return new Rational(this.d, this.n);
  }
  pow(k) {
    if (typeof k !== 'bigint') throw new TypeError('exponent must be a BigInt');
    if (k === 0n) return new Rational(1n);
    if (k < 0n) return this.inv().pow(-k);
    let result = new Rational(1n);
    let base = this;
    let e = k;
    while (e > 0n) {
      if (e & 1n) result = result.mul(base);
      base = base.mul(base);
      e >>= 1n;
    }
    return result;
  }
  cmp(o) {
    const l = this.n * o.d;
    const r = o.n * this.d;
    return l < r ? -1 : l > r ? 1 : 0;
  }
  eq(o) { return this.n === o.n && this.d === o.d; }
  isZero() { return this.n === 0n; }
  sign() { return this.n < 0n ? -1 : this.n > 0n ? 1 : 0; }
  toNumber() { return Number(this.n) / Number(this.d); }
  toString() { return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`; }
  toJSON() { return this.toString(); }
}

export const ZERO = new Rational(0n);
export const ONE = new Rational(1n);

export function fromNumberStrict(value) {
  if (typeof value === 'bigint') return new Rational(value);
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new RangeError('non-finite number');
    // JSON numbers are IEEE doubles; their shortest decimal text is what the
    // author wrote in the fixture.
    return parseNumberLiteral(String(value));
  }
  return parseNumberLiteral(value);
}

const UNICODE_MINUS = /[\u2212\u2013\u2014]/g;
const UNICODE_TIMES = /[\u00d7\u00b7\u2219\u22c5]/g;

export function normalizeUnicodeMath(text) {
  return String(text)
    .replace(UNICODE_MINUS, '-')
    .replace(UNICODE_TIMES, '*')
    .replace(/\u00f7/g, '/')
    .replace(/\u00a0/g, ' ')
    .replace(/\\times\b/g, '*')
    .replace(/\\cdot\b/g, '*')
    .replace(/\\div\b/g, '/');
}

function pow10(k) {
  if (k >= 0) return { n: 10n ** BigInt(k), d: 1n };
  return { n: 1n, d: 10n ** BigInt(-k) };
}

function parseDecimalMantissa(s) {
  // s matches [+-]?(\d+(\.\d*)?|\.\d+)
  let sign = 1n;
  if (s.startsWith('+')) s = s.slice(1);
  else if (s.startsWith('-')) { sign = -1n; s = s.slice(1); }
  const dot = s.indexOf('.');
  let digits;
  let frac = 0;
  if (dot === -1) {
    digits = s;
  } else {
    digits = s.slice(0, dot) + s.slice(dot + 1);
    frac = s.length - dot - 1;
  }
  digits = digits.replace(/^0+(?=\d)/, '');
  if (digits === '') digits = '0';
  const n = sign * BigInt(digits);
  const { d } = pow10(-frac);
  return new Rational(n, d);
}

export function parseNumberLiteral(input) {
  try {
    if (typeof input === 'bigint') return new Rational(input);
    if (typeof input === 'number') {
      if (!Number.isFinite(input)) throw new RangeError('non-finite number');
      input = String(input);
    }
    if (typeof input !== 'string') throw new TypeError('expected a number literal');
    let s = normalizeUnicodeMath(input).replace(/\s+/g, '');
    if (!s) throw new SyntaxError('empty number literal');
    // Accept calculator display forms such as 1.2×10^3, 1.2*10^3 and 10^3.
    s = s.replace(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))[×xX*]10\^([+-]?\d+)$/, '$1e$2');
    s = s.replace(/^([+-]?)10\^([+-]?\d+)$/, (_, sign, exp) => `${sign || ''}1e${exp}`);
    s = s.replace(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))[eE]([+-]?\d+)$/, (_, mant, exp) => `${mant}e${exp}`);

    let m = /^([+-]?\d+)\/([+-]?\d+)$/.exec(s);
    if (m) {
      const den = BigInt(m[2]);
      if (den === 0n) throw new RangeError('zero denominator');
      return new Rational(BigInt(m[1]), den);
    }
    m = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))[eE]([+-]?\d+)$/.exec(s);
    if (m) {
      const mant = parseDecimalMantissa(m[1]);
      const exp = parseInt(m[2], 10);
      if (!Number.isSafeInteger(exp)) throw new RangeError('exponent out of range');
      const p = pow10(exp);
      return mant.mul(new Rational(p.n, p.d));
    }
    if (/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(s)) return parseDecimalMantissa(s);
    throw new SyntaxError(`not a number literal: ${input}`);
  } catch (err) {
    const wrapped = new SyntaxError(err && err.message ? err.message : String(err));
    wrapped.cause = err;
    throw wrapped;
  }
}

export function tryParseNumberLiteral(input) {
  try {
    return { ok: true, value: parseNumberLiteral(input) };
  } catch (err) {
    return { ok: false, reason: err.message };
  }
}

export function formatNumberLiteral(value) {
  return value.toString();
}

export function parseComplexLiteral(input) {
  try {
    if (typeof input === 'number') {
      if (!Number.isFinite(input)) throw new RangeError('non-finite number');
      return { re: parseNumberLiteral(String(input)), im: ZERO };
    }
    if (typeof input === 'bigint') return { re: new Rational(input), im: ZERO };
    if (typeof input !== 'string') throw new TypeError('expected a complex literal');
    let s = normalizeUnicodeMath(input).replace(/\s+/g, '').replace(/[jJ]/g, 'i');
    if (!s) throw new SyntaxError('empty complex literal');
    if (!s.includes('i')) return { re: parseNumberLiteral(s), im: ZERO };
    if (s.endsWith('*i')) s = `${s.slice(0, -2)}i`;
    if (!s.endsWith('i')) throw new SyntaxError(`not a complex literal: ${input}`);
    if ((s.match(/i/g) || []).length !== 1) throw new SyntaxError(`not a complex literal: ${input}`);
    const body = s.slice(0, -1);
    let split = -1;
    for (let k = 1; k < s.length - 1; k++) {
      const ch = s[k];
      if ((ch === '+' || ch === '-') && s[k - 1] !== 'e' && s[k - 1] !== 'E' && s[k - 1] !== '^') split = k;
    }
    if (split === -1) {
      if (body === '' || body === '+') return { re: ZERO, im: ONE };
      if (body === '-') return { re: ZERO, im: ONE.neg() };
      return { re: ZERO, im: parseNumberLiteral(body) };
    }
    const re = parseNumberLiteral(s.slice(0, split));
    const imagPart = s.slice(split, -1);
    const sign = imagPart[0] === '-' ? -1n : 1n;
    const rest = imagPart.slice(1);
    if (rest.startsWith('+') || rest.startsWith('-')) throw new SyntaxError(`not a complex literal: ${input}`);
    let im;
    if (rest === '' || rest === '*') im = ONE;
    else im = parseNumberLiteral(rest);
    if (sign < 0n) im = im.neg();
    return { re, im };
  } catch (err) {
    const wrapped = new SyntaxError(err && err.message ? err.message : String(err));
    wrapped.cause = err;
    throw wrapped;
  }
}

export function tryParseComplexLiteral(input) {
  try {
    return { ok: true, value: parseComplexLiteral(input) };
  } catch (err) {
    return { ok: false, reason: err.message };
  }
}

export function formatComplex(re, im) {
  const r = re instanceof Rational ? re : new Rational(BigInt(re), 1n);
  const i = im instanceof Rational ? im : new Rational(BigInt(im), 1n);
  if (i.isZero()) return r.toString();
  let imText;
  if (i.n === 1n && i.d === 1n) imText = 'i';
  else if (i.n === -1n && i.d === 1n) imText = '-i';
  else imText = `${i.toString()}i`;
  if (r.isZero()) return imText;
  if (i.sign() > 0) return `${r.toString()}+${imText}`;
  return `${r.toString()}${imText}`;
}

export function parseScientificText(text) {
  let s = normalizeUnicodeMath(String(text)).trim().replace(/\s+/g, '');
  s = s.replace(/([×xX*])10\^/g, 'e');
  const m = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))[eE]([+-]?\d+)$/.exec(s);
  if (!m) return null;
  return { mantissa: m[1], exponent: parseInt(m[2], 10) };
}

export function isScientificText(text) {
  const sci = parseScientificText(text);
  if (!sci) return false;
  const mant = sci.mantissa.replace(/^[+-]/, '');
  return /^[1-9](\.\d*)?$/.test(mant);
}

export function isEngineeringText(text) {
  const sci = parseScientificText(text);
  if (!sci) return false;
  if (((sci.exponent % 3) + 3) % 3 !== 0) return false;
  const mant = sci.mantissa.replace(/^[+-]/, '');
  return /^[1-9]\d{0,2}(\.\d*)?$/.test(mant);
}

export function countSignificantDigits(text) {
  const raw = String(text).trim();
  const sci = parseScientificText(raw);
  let s = sci ? sci.mantissa : normalizeUnicodeMath(raw).replace(/\s+/g, '');
  s = s.replace(/^[+-]/, '');
  if (s.includes('e') || s.includes('E')) s = s.split(/[eE]/)[0];
  s = s.replace(/\./g, '');
  s = s.replace(/^0+/, '');
  s = s.replace(/[^0-9]/g, '');
  return s.length;
}

// Canonical text used by value/string matchers: unicode operators are folded
// to ASCII, whitespace is removed and ** is written as ^.
export function canonicalText(text) {
  return normalizeUnicodeMath(String(text))
    .replace(/\s+/g, '')
    .replace(/\*\*/g, '^')
    .replace(/\u03c0/g, 'pi')
    .replace(/[jJ]/g, 'i');
}
