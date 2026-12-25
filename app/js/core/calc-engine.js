/**
 * Formularly calculator engine — exact and numeric computation core.
 *
 * Self-contained ES module that parses plain-text or editor-AST mathematics,
 * evaluates it with exact rational/Gaussian-rational arithmetic where possible,
 * falls back to symbolic expressions, and produces a uniform result report:
 *
 *   { ok: true, kind, exact, decimal, latex, steps, ... }
 *   { ok: false, error: { code, message, position? } }
 *
 * The same report contract is implemented by equation_editor/calc_engine.py so
 * the browser and the service return identical answers for the same input.
 *
 * Public API:
 *   evaluate(input, options)      evaluate a string, LaTeX or editor AST
 *   evaluateAst(doc, options)     evaluate an editor AST document
 *   parseInput(input, options)    parse to an internal expression tree
 *   formatValue(value, options)   format an internal value
 *   expressionToLatex(expr)       LaTeX for an internal expression tree
 *   expressionToText(expr)        canonical plain-text form
 *   CONSTANTS, FUNCTIONS          reference tables
 */

import { parseLatex } from './latex.js';
import { Decimal, DecimalContext } from './calculator/decimal.js';
import { Rational as CalcRational } from './calculator/rational.js';
import { formatDecimal as formatHighPrecisionDecimal } from './calculator/format.js';
import { normalizeRounding } from './calculator/rounding.js';
import {
  UnitError as UnitConversionError,
  Rational as UnitRational,
  Quantity as UnitQuantity,
  parseQuantity as parseUnitQuantity,
  parseUnit as parseConversionUnit,
  formatUnit as formatConversionUnit,
  formatNumber as formatConversionNumber,
  dimensionLabel as conversionDimensionLabel,
} from './units.js';

export const VERSION = '0.4.1.0';

export class CalcError extends Error {
  constructor(code, message, extra = {}) {
    super(message);
    this.name = 'CalcError';
    this.code = code;
    this.extra = extra;
  }
}

export const ERROR_CODES = Object.freeze({
  SYNTAX: 'syntax_error',
  UNEXPECTED_TOKEN: 'unexpected_token',
  UNBALANCED: 'unbalanced_parenthesis',
  UNDEFINED_SYMBOL: 'undefined_symbol',
  UNKNOWN_FUNCTION: 'unknown_function',
  WRONG_ARITY: 'wrong_arity',
  DIVISION_BY_ZERO: 'division_by_zero',
  DOMAIN: 'domain_error',
  COMPLEX_DISABLED: 'complex_not_enabled',
  DIMENSION: 'dimension_mismatch',
  SINGULAR_MATRIX: 'singular_matrix',
  NOT_SUPPORTED: 'not_supported',
  NO_SOLUTION: 'no_solution',
  INFINITE_SOLUTIONS: 'infinite_solutions',
  NO_CLOSED_FORM: 'no_closed_form',
  NOT_A_NUMBER: 'not_a_number',
  FREE_VARIABLE: 'free_variable',
  INVALID_ARGUMENT: 'invalid_argument',
  LIMIT_DOES_NOT_EXIST: 'limit_does_not_exist',
});

// ---------------------------------------------------------------------------
// BigInt helpers
// ---------------------------------------------------------------------------
const B0 = 0n;
const B1 = 1n;

function absB(x) { return x < B0 ? -x : x; }

function gcdB(a, b) {
  a = absB(a); b = absB(b);
  while (b) { const t = a % b; a = b; b = t; }
  return a;
}

function lcmB(a, b) {
  if (a === B0 || b === B0) return B0;
  return absB((a / gcdB(a, b)) * b);
}

function isqrtB(n) {
  if (n < B0) throw new CalcError(ERROR_CODES.DOMAIN, 'Square root of a negative integer');
  if (n < 2n) return n;
  const bits = n.toString(2).length;
  let x = B1 << BigInt(Math.ceil(bits / 2));
  while (true) {
    const y = (x + n / x) >> B1;
    if (y >= x) return x;
    x = y;
  }
}

function perfectSqrtB(n) {
  if (n < B0) return null;
  const r = isqrtB(n);
  return r * r === n ? r : null;
}

function powB(base, exp) {
  let result = B1;
  let b = base;
  let e = exp;
  while (e > B0) {
    if (e & B1) result *= b;
    b *= b;
    e >>= B1;
  }
  return result;
}

// ---------------------------------------------------------------------------
// Scalar values
//   { k: 'q', n: BigInt, d: BigInt }             exact rational (d > 0)
//   { k: 'g', re: BigInt, im: BigInt, d: BigInt } exact Gaussian rational
//   { k: 'f', v: number }                         real float
//   { k: 'c', re: number, im: number }            complex float
//   { k: 's', e: Expr }                           symbolic expression
//   { k: 'm', rows: Value[][] }                   matrix
//   { k: 'v', items: Value[] }                    vector / list
//   { k: 't', s: string }                         text (bases)
//   { k: 'b', v: boolean }                        boolean
// ---------------------------------------------------------------------------
function Q(n, d = B1) {
  if (typeof n === 'number') n = BigInt(n);
  if (typeof d === 'number') d = BigInt(d);
  if (d === B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  if (d < B0) { n = -n; d = -d; }
  if (n === B0) return { k: 'q', n: B0, d: B1 };
  const g = gcdB(n, d);
  return { k: 'q', n: n / g, d: d / g };
}

function Qint(n) { return { k: 'q', n: BigInt(n), d: B1 }; }
function Qzero() { return { k: 'q', n: B0, d: B1 }; }
function Qone() { return { k: 'q', n: B1, d: B1 }; }

function Rat(n, d) { return Q(n, d); } // alias used by ports

function fromDecimalString(s) {
  let sign = 1n;
  let str = s.trim();
  if (str.startsWith('+')) str = str.slice(1);
  else if (str.startsWith('-')) { sign = -1n; str = str.slice(1); }
  let exp = 0;
  const m = str.match(/^(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/);
  if (!m) throw new CalcError(ERROR_CODES.SYNTAX, `Invalid number: ${s}`);
  const intPart = m[1] || '';
  const fracPart = m[2] || '';
  if (!intPart && !fracPart) throw new CalcError(ERROR_CODES.SYNTAX, `Invalid number: ${s}`);
  if (m[3]) exp = parseInt(m[3], 10);
  let digits = (intPart + fracPart).replace(/^0+(?=\d)/, '');
  let num = BigInt(digits || '0') * sign;
  let den = powB(10n, BigInt(fracPart.length));
  if (exp > 0) num *= powB(10n, BigInt(exp));
  else if (exp < 0) den *= powB(10n, BigInt(-exp));
  return Q(num, den);
}

function parseBaseLiteral(text) {
  const s = text.toLowerCase();
  if (s.startsWith('0x')) return Q(BigInt(s), B1);
  if (s.startsWith('0b')) return Q(BigInt(s), B1);
  if (s.startsWith('0o')) return Q(BigInt(s), B1);
  throw new CalcError(ERROR_CODES.SYNTAX, `Invalid base literal: ${text}`);
}

function G(re, im, d = B1) {
  if (d === B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  if (d < B0) { re = -re; im = -im; d = -d; }
  if (re === B0 && im === B0) return Qzero();
  const g = gcdB(gcdB(re, im), d);
  const rr = re / g, ii = im / g, dd = d / g;
  if (ii === B0) return Q(rr, dd);
  return { k: 'g', re: rr, im: ii, d: dd };
}

function GfromQ(q1, q2) {
  return G(q1.n * q2.d, q2.n * q1.d, q1.d * q2.d);
}

function F(v) {
  if (typeof v !== 'number') v = Number(v);
  if (Number.isNaN(v)) throw new CalcError(ERROR_CODES.DOMAIN, 'Result is not a number');
  return { k: 'f', v };
}

function C(re, im = 0) {
  if (!Number.isFinite(re) || !Number.isFinite(im)) throw new CalcError(ERROR_CODES.DOMAIN, 'Result is not finite');
  if (im === 0) return F(re);
  return { k: 'c', re, im };
}

function S(expr) { return { k: 's', e: expr }; }

function isExactReal(v) { return v && v.k === 'q'; }
function isReal(v) { return v && (v.k === 'q' || v.k === 'f'); }
function isComplexVal(v) { return v && (v.k === 'g' || v.k === 'c'); }
function isScalar(v) { return v && ['q', 'g', 'f', 'c', 's'].includes(v.k); }

function ratToNumber(q) {
  const n = Number(q.n), d = Number(q.d);
  if (Number.isFinite(n) && Number.isFinite(d)) return n / d;
  // Fall back to scaled division for very large integers.
  const neg = q.n < B0;
  let nAbs = absB(q.n);
  const shift = nAbs.toString(2).length > 900 ? BigInt(nAbs.toString(2).length - 900) : B0;
  const scaled = Number(nAbs >> shift) / Number(q.d >> shift);
  const v = scaled * Math.pow(2, Number(shift));
  return neg ? -v : v;
}

function scalarToFloat(v) {
  switch (v.k) {
    case 'q': return ratToNumber(v);
    case 'f': return v.v;
    case 'g': return ratToNumber(v) === 0 ? 0 : ratToNumber(Q(v.re, v.d));
    case 'c':
      if (Math.abs(v.im) > 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Expected a real number, got a complex number');
      return v.re;
    case 'b': return v.v ? 1 : 0;
    case 't': { const n = Number(v.s); if (Number.isNaN(n)) throw new CalcError(ERROR_CODES.NOT_A_NUMBER, `Cannot use text ${v.s} as a number`); return n; }
    default: throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Expected a number');
  }
}

function toComplexFloat(v) {
  switch (v.k) {
    case 'q': return { re: ratToNumber(v), im: 0 };
    case 'f': return { re: v.v, im: 0 };
    case 'g': return { re: ratToNumber(Q(v.re, v.d)), im: ratToNumber(Q(v.im, v.d)) };
    case 'c': return { re: v.re, im: v.im };
    case 's': {
      const n = evalFloatExpr(v.e, null, null);
      if (n === null) throw new CalcError(ERROR_CODES.FREE_VARIABLE, 'Expression contains a free variable');
      return n;
    }
    default: throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Expected a number');
  }
}

function isZeroVal(v) {
  if (!v) return false;
  if (v.k === 'q') return v.n === B0;
  if (v.k === 'f') return v.v === 0;
  if (v.k === 'g') return v.re === B0 && v.im === B0;
  if (v.k === 'c') return v.re === 0 && v.im === 0;
  if (v.k === 's') return v.e && v.e.op === 'q' && v.e.n === B0;
  return false;
}

function isOneVal(v) {
  if (!v) return false;
  if (v.k === 'q') return v.n === 1n && v.d === 1n;
  if (v.k === 'f') return v.v === 1;
  if (v.k === 'g') return v.re === 1n && v.im === 0n && v.d === 1n;
  if (v.k === 's') return v.e && v.e.op === 'q' && v.e.n === 1n && v.e.d === 1n;
  return false;
}

// ---------------------------------------------------------------------------
// Exact arithmetic
// ---------------------------------------------------------------------------
function addQ(a, b) { return Q(a.n * b.d + b.n * a.d, a.d * b.d); }
function subQ(a, b) { return Q(a.n * b.d - b.n * a.d, a.d * b.d); }
function mulQ(a, b) { return Q(a.n * b.n, a.d * b.d); }
function divQ(a, b) {
  if (b.n === B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  return Q(a.n * b.d, a.d * b.n);
}
function negQ(a) { return Q(-a.n, a.d); }
function powQ(a, n) { // n BigInt
  if (n === B0) return Qone();
  if (n < B0) {
    if (a.n === B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Zero cannot be raised to a negative power');
    return powQ(Q(a.d, a.n), -n);
  }
  return Q(powB(a.n, n), powB(a.d, n));
}

function asGauss(a) {
  if (a.k === 'g') return a;
  if (a.k === 'q') return { k: 'g', re: a.n, im: B0, d: a.d };
  return null;
}

function addG(a, b) {
  a = asGauss(a); b = asGauss(b);
  return G(a.re * b.d + b.re * a.d, a.im * b.d + b.im * a.d, a.d * b.d);
}
function subG(a, b) {
  a = asGauss(a); b = asGauss(b);
  return G(a.re * b.d - b.re * a.d, a.im * b.d - b.im * a.d, a.d * b.d);
}
function mulG(a, b) {
  a = asGauss(a); b = asGauss(b);
  return G(a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re, a.d * b.d);
}
function divG(a, b) {
  a = asGauss(a); b = asGauss(b);
  if (b.re === B0 && b.im === B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  const den = b.re * b.re + b.im * b.im;
  return G(a.re * b.re + a.im * b.im, a.im * b.re - a.re * b.im, a.d * den);
}
function negG(a) { a = asGauss(a); return G(-a.re, -a.im, a.d); }
function powG(a, n) {
  a = asGauss(a);
  if (n === B0) return Qone();
  if (n < B0) return powG(divG(Qone(), a), -n);
  let result = asGauss(Qone());
  let base = a;
  let e = n;
  while (e > B0) {
    if (e & B1) result = mulG(result, base);
    base = mulG(base, base);
    e >>= B1;
  }
  return result;
}

// ---------------------------------------------------------------------------
// Constants (CODATA 2018 / SI definitions and mathematical constants)
// ---------------------------------------------------------------------------
export const CONSTANTS = Object.freeze({
  pi: { value: Math.PI, text: 'pi', latex: '\\pi', unit: '', description: 'Ratio of a circle circumference to its diameter' },
  e: { value: Math.E, text: 'e', latex: 'e', unit: '', description: "Euler's number" },
  tau: { value: 2 * Math.PI, text: 'tau', latex: '\\tau', unit: '', description: '2 pi' },
  phi: { value: (1 + Math.sqrt(5)) / 2, text: 'phi', latex: '\\varphi', unit: '', description: 'Golden ratio' },
  i: { imaginary: true, text: 'i', latex: 'i', unit: '', description: 'Imaginary unit' },
  c_light: { value: 299792458, text: 'c_light', latex: 'c', unit: 'm/s', description: 'Speed of light in vacuum (exact)' },
  h_planck: { value: 6.62607015e-34, text: 'h_planck', latex: 'h', unit: 'J s', description: 'Planck constant (exact)' },
  hbar: { value: 1.054571817e-34, text: 'hbar', latex: '\\hbar', unit: 'J s', description: 'Reduced Planck constant' },
  G_grav: { value: 6.67430e-11, text: 'G_grav', latex: 'G', unit: 'm^3/(kg s^2)', description: 'Newtonian constant of gravitation' },
  g0: { value: 9.80665, text: 'g0', latex: 'g', unit: 'm/s^2', description: 'Standard acceleration of gravity (exact)' },
  N_A: { value: 6.02214076e23, text: 'N_A', latex: 'N_A', unit: '1/mol', description: 'Avogadro constant (exact)' },
  k_B: { value: 1.380649e-23, text: 'k_B', latex: 'k_B', unit: 'J/K', description: 'Boltzmann constant (exact)' },
  R_gas: { value: 8.31446261815324, text: 'R_gas', latex: 'R', unit: 'J/(mol K)', description: 'Molar gas constant (exact)' },
  q_e: { value: 1.602176634e-19, text: 'q_e', latex: 'e', unit: 'C', description: 'Elementary charge (exact)' },
  m_e: { value: 9.1093837015e-31, text: 'm_e', latex: 'm_e', unit: 'kg', description: 'Electron mass' },
  m_p: { value: 1.67262192369e-27, text: 'm_p', latex: 'm_p', unit: 'kg', description: 'Proton mass' },
  m_n: { value: 1.67492749804e-27, text: 'm_n', latex: 'm_n', unit: 'kg', description: 'Neutron mass' },
  eps_0: { value: 8.8541878128e-12, text: 'eps_0', latex: '\\varepsilon_0', unit: 'F/m', description: 'Vacuum electric permittivity' },
  mu_0: { value: 1.25663706212e-6, text: 'mu_0', latex: '\\mu_0', unit: 'N/A^2', description: 'Vacuum magnetic permeability' },
  F_faraday: { value: 96485.3321233100184, text: 'F_faraday', latex: 'F', unit: 'C/mol', description: 'Faraday constant' },
  sigma_SB: { value: 5.670374419e-8, text: 'sigma_SB', latex: '\\sigma', unit: 'W/(m^2 K^4)', description: 'Stefan-Boltzmann constant' },
  atm: { value: 101325, text: 'atm', latex: '\\mathrm{atm}', unit: 'Pa', description: 'Standard atmosphere (exact)' },
});

const CONSTANT_ALIASES = {
  PI: 'pi', Pi: 'pi', 'π': 'pi',
  'τ': 'tau', 'φ': 'phi', 'ϕ': 'phi',
  golden: 'phi', golden_ratio: 'phi',
  c: null, h: null, G: null, k: null, R: null, N_A: 'N_A', NA: 'N_A', kB: 'k_B', k_B: 'k_B',
  hbar: 'hbar', qe: 'q_e', q_e: 'q_e', me: 'm_e', mp: 'm_p', mn: 'm_n',
  eps0: 'eps_0', eps_0: 'eps_0', mu0: 'mu_0', mu_0: 'mu_0',
  F: 'F_faraday', F_faraday: 'F_faraday', sigma: 'sigma_SB', sigma_SB: 'sigma_SB',
  c_light: 'c_light', speed_of_light: 'c_light', h_planck: 'h_planck', planck: 'h_planck',
  G_grav: 'G_grav', g0: 'g0', g_gravity: 'g0', R_gas: 'R_gas', gas_constant: 'R_gas',
  avogadro: 'N_A', boltzmann: 'k_B', electron_mass: 'm_e', proton_mass: 'm_p', neutron_mass: 'm_n',
  elementary_charge: 'q_e', faraday: 'F_faraday', atm: 'atm', standard_atmosphere: 'atm',
};

function isConstantName(name) {
  if (Object.prototype.hasOwnProperty.call(CONSTANTS, name)) return true;
  return Object.prototype.hasOwnProperty.call(CONSTANT_ALIASES, name) && CONSTANT_ALIASES[name] !== null;
}

function canonicalConstant(name) {
  if (Object.prototype.hasOwnProperty.call(CONSTANTS, name)) return name;
  if (Object.prototype.hasOwnProperty.call(CONSTANT_ALIASES, name)) return CONSTANT_ALIASES[name];
  return null;
}

// ---------------------------------------------------------------------------
// Complex float arithmetic
// ---------------------------------------------------------------------------
const cAdd = (a, b) => ({ re: a.re + b.re, im: a.im + b.im });
const cSub = (a, b) => ({ re: a.re - b.re, im: a.im - b.im });
const cMul = (a, b) => ({ re: a.re * b.re - a.im * b.im, im: a.re * b.im + a.im * b.re });
function cDiv(a, b) {
  const d = b.re * b.re + b.im * b.im;
  if (d === 0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  return { re: (a.re * b.re + a.im * b.im) / d, im: (a.im * b.re - a.re * b.im) / d };
}
const cAbs = a => Math.hypot(a.re, a.im);
const cArg = a => Math.atan2(a.im, a.re);
function cExp(a) {
  const r = Math.exp(a.re);
  return { re: r * Math.cos(a.im), im: r * Math.sin(a.im) };
}
function cLn(a) {
  const r = cAbs(a);
  if (r === 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Logarithm of zero is undefined');
  return { re: Math.log(r), im: Math.atan2(a.im, a.re) };
}
function cSqrt(a) {
  const r = cAbs(a);
  if (r === 0) return { re: 0, im: 0 };
  const re = Math.sqrt((r + a.re) / 2);
  const im = Math.sign(a.im || 1) * Math.sqrt(Math.max(0, (r - a.re) / 2));
  return { re, im };
}
function cPow(a, b) {
  if (a.re === 0 && a.im === 0) {
    if (b.re === 0 && b.im === 0) return { re: 1, im: 0 };
    if (b.re > 0) return { re: 0, im: 0 };
    throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Zero cannot be raised to a negative power');
  }
  return cExp(cMul(b, cLn(a)));
}
function cSin(a) {
  return { re: Math.sin(a.re) * Math.cosh(a.im), im: Math.cos(a.re) * Math.sinh(a.im) };
}
function cCos(a) {
  return { re: Math.cos(a.re) * Math.cosh(a.im), im: -Math.sin(a.re) * Math.sinh(a.im) };
}
function cTan(a) { return cDiv(cSin(a), cCos(a)); }
function cSinh(a) {
  return { re: Math.sinh(a.re) * Math.cos(a.im), im: Math.cosh(a.re) * Math.sin(a.im) };
}
function cCosh(a) {
  return { re: Math.cosh(a.re) * Math.cos(a.im), im: Math.sinh(a.re) * Math.sin(a.im) };
}
function cTanh(a) { return cDiv(cSinh(a), cCosh(a)); }
function cAsin(a) {
  const i = { re: 0, im: 1 };
  const one = { re: 1, im: 0 };
  const z = cMul({ re: 0, im: -1 }, cLn(cAdd(cMul(i, a), cSqrt(cSub(one, cMul(a, a))))));
  return z;
}
function cAcos(a) {
  const i = { re: 0, im: 1 };
  const one = { re: 1, im: 0 };
  return cMul({ re: 0, im: -1 }, cLn(cAdd(a, cMul(i, cSqrt(cSub(one, cMul(a, a)))))));
}
function cAtan(a) {
  const i = { re: 0, im: 1 };
  const one = { re: 1, im: 0 };
  const z = cMul({ re: 0, im: 0.5 }, cSub(cLn(cSub(one, cMul(i, a))), cLn(cAdd(one, cMul(i, a)))));
  return z;
}

function complexToValue(z) {
  if (!Number.isFinite(z.re) || !Number.isFinite(z.im)) throw new CalcError(ERROR_CODES.DOMAIN, 'Result is not finite');
  if (Math.abs(z.im) < 1e-15 * Math.max(1, Math.abs(z.re))) return F(z.re);
  return C(z.re, z.im);
}

// ---------------------------------------------------------------------------
// Generic arithmetic on values
// ---------------------------------------------------------------------------
function isSymbolic(v) { return v.k === 's'; }

function numToExpr(v) {
  if (v.k === 'q') return { op: 'q', n: v.n, d: v.d };
  if (v.k === 'f') return { op: 'f', v: v.v };
  if (v.k === 'g') {
    const re = { op: 'q', n: v.re, d: v.d };
    const im = { op: 'q', n: v.im, d: v.d };
    const i = { op: 'const', name: 'i' };
    if (v.im === B0) return re;
    if (v.re === B0) return { op: 'mul', args: [im, i] };
    return { op: 'add', args: [re, { op: 'mul', args: [im, i] }] };
  }
  if (v.k === 'c') {
    const re = { op: 'f', v: v.re };
    const im = { op: 'f', v: v.im };
    const i = { op: 'const', name: 'i' };
    if (v.im === 0) return re;
    if (v.re === 0) return { op: 'mul', args: [im, i] };
    return { op: 'add', args: [re, { op: 'mul', args: [im, i] }] };
  }
  if (v.k === 's') return v.e;
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Expected a number');
}

function addV(a, b) {
  if (isSymbolic(a) || isSymbolic(b)) return S(simplifyExpr({ op: 'add', args: [numToExpr(a), numToExpr(b)] }));
  if (a.k === 'c' || b.k === 'c' || a.k === 'g' || b.k === 'g') {
    if (a.k === 'c' || b.k === 'c' || a.k === 'f' || b.k === 'f') {
      return complexToValue(cAdd(toComplexFloat(a), toComplexFloat(b)));
    }
    return addG(a, b);
  }
  if (a.k === 'f' || b.k === 'f') return F(scalarToFloat(a) + scalarToFloat(b));
  return addQ(a, b);
}

function subV(a, b) {
  if (isSymbolic(a) || isSymbolic(b)) return S(simplifyExpr({ op: 'add', args: [numToExpr(a), { op: 'mul', args: [{ op: 'q', n: -1n, d: 1n }, numToExpr(b)] }] }));
  if (a.k === 'c' || b.k === 'c' || a.k === 'g' || b.k === 'g') {
    if (a.k === 'c' || b.k === 'c' || a.k === 'f' || b.k === 'f') {
      return complexToValue(cSub(toComplexFloat(a), toComplexFloat(b)));
    }
    return subG(a, b);
  }
  if (a.k === 'f' || b.k === 'f') return F(scalarToFloat(a) - scalarToFloat(b));
  return subQ(a, b);
}

function mulV(a, b) {
  if (isSymbolic(a) || isSymbolic(b)) return S(simplifyExpr({ op: 'mul', args: [numToExpr(a), numToExpr(b)] }));
  if (a.k === 'c' || b.k === 'c' || a.k === 'g' || b.k === 'g') {
    if (a.k === 'c' || b.k === 'c' || a.k === 'f' || b.k === 'f') {
      return complexToValue(cMul(toComplexFloat(a), toComplexFloat(b)));
    }
    return mulG(a, b);
  }
  if (a.k === 'f' || b.k === 'f') return F(scalarToFloat(a) * scalarToFloat(b));
  return mulQ(a, b);
}

function divV(a, b) {
  if (isSymbolic(a) || isSymbolic(b)) {
    if (isZeroVal(b)) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
    return S(simplifyExpr({ op: 'div', args: [numToExpr(a), numToExpr(b)] }));
  }
  if (isZeroVal(b)) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  if (a.k === 'c' || b.k === 'c' || a.k === 'g' || b.k === 'g') {
    if (a.k === 'c' || b.k === 'c' || a.k === 'f' || b.k === 'f') {
      return complexToValue(cDiv(toComplexFloat(a), toComplexFloat(b)));
    }
    return divG(a, b);
  }
  if (a.k === 'f' || b.k === 'f') return F(scalarToFloat(a) / scalarToFloat(b));
  return divQ(a, b);
}

function negV(a) {
  if (a.k === 'q') return negQ(a);
  if (a.k === 'f') return F(-a.v);
  if (a.k === 'g') return negG(a);
  if (a.k === 'c') return C(-a.re, -a.im);
  if (a.k === 's') return S(simplifyExpr({ op: 'mul', args: [{ op: 'q', n: -1n, d: 1n }, a.e] }));
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Cannot negate this value');
}

// ---------------------------------------------------------------------------
// Symbolic expression tree
//   { op:'q', n, d } | { op:'f', v } | { op:'const', name } | { op:'var', name }
//   { op:'add', args } | { op:'mul', args } | { op:'div', args:[a,b] }
//   { op:'pow', base, exp } | { op:'call', name, args } | { op:'fact', arg }
//   { op:'eq', left, right } | { op:'cmp', name, left, right }
//   { op:'matrix', rows } | { op:'vector', items }
// Rational literal nodes keep BigInt numerator/denominator.
// ---------------------------------------------------------------------------
function eqQ(n, d = B1) {
  if (d === B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  if (d < B0) { n = -n; d = -d; }
  if (n === B0) return { op: 'q', n: B0, d: B1 };
  const g = gcdB(n, d);
  return { op: 'q', n: n / g, d: d / g };
}
const EQ0 = () => ({ op: 'q', n: B0, d: B1 });
const EQ1 = () => ({ op: 'q', n: B1, d: B1 });

function isEqQ(e) { return e && e.op === 'q'; }
function isEqNum(e) { return e && (e.op === 'q' || e.op === 'f'); }

function eqToNumber(e) {
  if (e.op === 'q') return Number(e.n) / Number(e.d);
  if (e.op === 'f') return e.v;
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Expected a number');
}

function eqQToValue(e) { return Q(e.n, e.d); }
function eqNumToValue(e) {
  if (e.op === 'q') return Q(e.n, e.d);
  if (e.op === 'f') return F(e.v);
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Expected a number');
}

function exprKey(e) {
  if (!e) return 'null';
  switch (e.op) {
    case 'q': return `q:${e.n}/${e.d}`;
    case 'f': return `f:${e.v}`;
    case 'const': return `c:${e.name}`;
    case 'var': return `v:${e.name}`;
    case 'add': return `a(${e.args.map(exprKey).join(',')})`;
    case 'mul': return `m(${e.args.map(exprKey).sort().join(',')})`;
    case 'div': return `d(${e.args.map(exprKey).join(',')})`;
    case 'pow': return `p(${exprKey(e.base)},${exprKey(e.exp)})`;
    case 'call': return `f:${e.name}(${e.args.map(exprKey).join(',')})`;
    case 'fact': return `!(${exprKey(e.arg)})`;
    case 'eq': return `eq(${exprKey(e.left)},${exprKey(e.right)})`;
    case 'cmp': return `cmp:${e.name}(${exprKey(e.left)},${exprKey(e.right)})`;
    case 'matrix': return `M(${e.rows.map(r => r.map(exprKey).join(';')).join('|')})`;
    case 'vector': return `V(${e.items.map(exprKey).join(';')})`;
    default: return JSON.stringify(e);
  }
}

function isZeroExpr(e) { return e && e.op === 'q' && e.n === B0; }
function isOneExpr(e) { return e && e.op === 'q' && e.n === 1n && e.d === 1n; }

function addNumExpr(a, b) {
  if (a.op === 'q' && b.op === 'q') return eqQ(a.n * b.d + b.n * a.d, a.d * b.d);
  return { op: 'f', v: eqToNumber(a) + eqToNumber(b) };
}
function mulNumExpr(a, b) {
  if (a.op === 'q' && b.op === 'q') return eqQ(a.n * b.n, a.d * b.d);
  return { op: 'f', v: eqToNumber(a) * eqToNumber(b) };
}

function makeMul(args) {
  const flat = [];
  for (const a of args) {
    if (a.op === 'mul') flat.push(...a.args);
    else flat.push(a);
  }
  return simplifyMul(flat);
}

function makeAdd(args) {
  const flat = [];
  for (const a of args) {
    if (a.op === 'add') flat.push(...a.args);
    else flat.push(a);
  }
  return simplifyAdd(flat);
}

function splitCoeff(term) {
  let coeff = EQ1();
  const rest = [];
  if (term.op === 'mul') {
    for (const f of term.args) {
      if (isEqNum(f)) coeff = mulNumExpr(coeff, f);
      else rest.push(f);
    }
  } else if (isEqNum(term)) {
    return { coeff: term, rest: null, key: '#num' };
  } else {
    rest.push(term);
  }
  if (rest.length === 0) return { coeff, rest: null, key: '#num' };
  const restExpr = rest.length === 1 ? rest[0] : { op: 'mul', args: rest };
  return { coeff, rest: restExpr, key: exprKey(restExpr) };
}

function buildCoeffTerm(coeff, rest) {
  if (rest === null) return coeff;
  if (isOneExpr(coeff)) return rest;
  return { op: 'mul', args: [coeff, rest] };
}

function simplifyAdd(args) {
  const flat = [];
  for (const a of args) {
    if (a.op === 'add') flat.push(...a.args);
    else flat.push(a);
  }
  const order = [];
  const table = new Map();
  let constant = null;
  for (const term of flat) {
    const { coeff, rest, key } = splitCoeff(term);
    if (isZeroExpr(coeff)) continue;
    if (rest === null) {
      constant = constant === null ? coeff : addNumExpr(constant, coeff);
      continue;
    }
    if (table.has(key)) {
      const entry = table.get(key);
      entry.coeff = addNumExpr(entry.coeff, coeff);
    } else {
      table.set(key, { coeff, rest });
      order.push(key);
    }
  }
  const out = [];
  for (const key of order) {
    const { coeff, rest } = table.get(key);
    if (isZeroExpr(coeff)) continue;
    out.push(buildCoeffTerm(coeff, rest));
  }
  if (constant !== null && !isZeroExpr(constant)) out.push(constant);
  if (out.length === 0) return EQ0();
  if (out.length === 1) return out[0];
  return { op: 'add', args: out };
}

function simplifyMul(args) {
  const flat = [];
  for (const a of args) {
    if (a.op === 'mul') flat.push(...a.args);
    else flat.push(a);
  }
  let coeff = EQ1();
  const nonNumeric = [];
  for (const f of flat) {
    if (isEqNum(f)) coeff = mulNumExpr(coeff, f);
    else nonNumeric.push(f);
  }
  if (isZeroExpr(coeff)) return EQ0();
  // Combine powers with equal bases.
  const order = [];
  const powers = new Map(); // key -> {base, exp}
  for (const f of nonNumeric) {
    let base = f;
    let exp = EQ1();
    if (f.op === 'pow') { base = f.base; exp = f.exp; }
    // constants cannot be bases of power merging except i; vars/calls can.
    const key = base.op === 'const' ? `c:${base.name}` : exprKey(base);
    if (base.op === 'const' && base.name !== 'i') {
      // keep separate; pi*pi stays pi*pi (could fold to pi^2, but keep simple)
      const k = `${key}#${order.length}`;
      order.push(k);
      powers.set(k, { base, exp });
      continue;
    }
    if (powers.has(key)) {
      const entry = powers.get(key);
      entry.exp = makeAdd([entry.exp, exp]);
    } else {
      powers.set(key, { base, exp });
      order.push(key);
    }
  }
  const factors = [];
  for (const key of order) {
    const { base, exp } = powers.get(key);
    if (isZeroExpr(exp)) continue;
    if (base.op === 'const' && base.name === 'i') {
      const eNum = exp.op === 'q' && exp.d === 1n ? exp.n : null;
      if (eNum !== null) {
        const mod = ((eNum % 4n) + 4n) % 4n;
        const whole = (eNum - mod) / 4n;
        if (whole !== B0) {
          // i^(4k) = 1, no numeric factor needed; i^(4k+2) = -1 handled below
        }
        if (mod === 0n) continue;
        if (mod === 2n) { coeff = mulNumExpr(coeff, eqQ(-1n)); continue; }
        if (mod === 1n) { factors.push(base); continue; }
        if (mod === 3n) { coeff = mulNumExpr(coeff, eqQ(-1n)); factors.push(base); continue; }
      }
    }
    if (isOneExpr(exp)) factors.push(base);
    else factors.push({ op: 'pow', base, exp });
  }
  if (isZeroExpr(coeff)) return EQ0();
  if (factors.length === 0) return coeff;
  if (isOneExpr(coeff)) {
    return factors.length === 1 ? factors[0] : { op: 'mul', args: factors };
  }
  return { op: 'mul', args: [coeff, ...factors] };
}

function simplifyPow(base, exp) {
  base = simplifyExpr(base);
  exp = simplifyExpr(exp);
  if (isOneExpr(exp)) return base;
  if (isZeroExpr(exp)) return EQ1();
  if (isZeroExpr(base)) {
    if (exp.op === 'q') return exp.n > 0n ? EQ0() : (() => { throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Zero cannot be raised to a negative power'); })();
    return { op: 'pow', base, exp };
  }
  if (isOneExpr(base)) return EQ1();
  if (base.op === 'q' && exp.op === 'q') {
    if (exp.d === 1n) {
      if (exp.n > 1000000n || exp.n < -1000000n) {
        const f = Math.pow(eqToNumber(base), Number(exp.n));
        return { op: 'f', v: f };
      }
      const v = powQ(eqQToValue(base), exp.n);
      return eqQ(v.n, v.d);
    }
    // Rational exponent: try exact roots for non-negative base.
    const r = exp;
    if (base.n >= B0) {
      const n = exp.n, d = exp.d;
      if (d <= 1000n && (n <= 1000n && n >= -1000n)) {
        const rn = perfectRootB(base.n, d);
        const rd = perfectRootB(base.d, d);
        if (rn !== null && rd !== null) {
          const root = eqQ(rn, rd);
          if (n >= B0) { const v = powQ(eqQToValue(root), n); return eqQ(v.n, v.d); }
          return simplifyPow(root, exp);
        }
      }
    }
    return { op: 'pow', base, exp };
  }
  if (base.op === 'f' && exp.op === 'q' && exp.d === 1n) {
    const n = exp.n;
    if (n >= -1000n && n <= 1000n) return { op: 'f', v: Math.pow(base.v, Number(n)) };
  }
  if (base.op === 'const' && base.name === 'i' && exp.op === 'q' && exp.d === 1n) {
    const mod = ((exp.n % 4n) + 4n) % 4n;
    if (mod === 0n) return EQ1();
    if (mod === 1n) return base;
    if (mod === 2n) return eqQ(-1n);
    return { op: 'mul', args: [eqQ(-1n), base] };
  }
  if (base.op === 'pow' && exp.op === 'q' && exp.d === 1n) {
    return simplifyPow(base.base, makeMul([base.exp, exp]));
  }
  return { op: 'pow', base, exp };
}

function perfectRootB(n, k) {
  // Integer k-th root of non-negative BigInt n, or null.
  if (n < B0) return null;
  if (n < 2n) return n;
  if (k === 1n) return n;
  if (k === 2n) return perfectSqrtB(n);
  if (k > 64n) return null;
  const kNum = Number(k);
  let lo = B1, hi = B1;
  const bits = n.toString(2).length;
  hi = B1 << BigInt(Math.ceil(bits / kNum) + 1);
  while (lo <= hi) {
    const mid = (lo + hi) >> B1;
    const p = powB(mid, k);
    if (p === n) return mid;
    if (p < n) lo = mid + B1; else hi = mid - B1;
  }
  return null;
}

function simplifyDiv(a, b) {
  a = simplifyExpr(a); b = simplifyExpr(b);
  if (isZeroExpr(b)) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  if (isZeroExpr(a)) return EQ0();
  if (isEqNum(b)) {
    if (b.op === 'q') {
      if (b.n === 1n && b.d === 1n) return a;
      return simplifyMul([a, eqQ(b.d, b.n)]);
    }
    return simplifyMul([a, { op: 'f', v: 1 / b.v }]);
  }
  if (isEqNum(a) && isEqNum(b)) {
    return { op: 'f', v: eqToNumber(a) / eqToNumber(b) };
  }
  if (exprKey(a) === exprKey(b)) return EQ1();
  // Pull a numeric factor out of a product denominator: a / (c * rest) = (1/c) * a / rest
  if (b.op === 'mul' && isEqNum(b.args[0])) {
    const c = b.args[0];
    const rest = b.args.slice(1);
    const restExpr = rest.length === 1 ? rest[0] : { op: 'mul', args: rest };
    return simplifyDiv(simplifyMul([a, isEqNum(c) && c.op === 'q' ? eqQ(c.d, c.n) : { op: 'f', v: 1 / eqToNumber(c) }]), restExpr);
  }
  return { op: 'div', args: [a, b] };
}

// Exact trig table for angles expressed as a rational multiple of pi (r * 180 degrees).
function trigExact(kind, r) {
  // r: Rational {n, d} of degrees/180; normalise to turns over 360.
  let degQ = Q(r.n * 180n, r.d);
  // reduce modulo 360
  const mod360 = (q) => {
    let n = q.n % (360n * q.d);
    if (n < 0n) n += 360n * q.d;
    return Q(n, q.d);
  };
  const deg = mod360(degQ);
  const key = `${deg.n}/${deg.d}`;
  const s2 = { op: 'div', args: [{ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 2n, d: 1n }] }, { op: 'q', n: 2n, d: 1n }] };
  const s3 = { op: 'div', args: [{ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] }, { op: 'q', n: 2n, d: 1n }] };
  const s3over3 = { op: 'div', args: [{ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] }, { op: 'q', n: 3n, d: 1n }] };
  // Table with exact rationals and symbolic radicals.
  const neg = (x) => (x === null ? null : (typeof x === 'number' ? -x : simplifyMul([eqQ(-1n), x])));
  const half = eqQ(1n, 2n);
  const minusHalf = eqQ(-1n, 2n);
  const rows = {
    '0/1': [EQ0(), EQ1(), EQ0()],
    '30/1': [half, s3, s3over3],
    '45/1': [s2, s2, EQ1()],
    '60/1': [s3, half, simplifyExpr({ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] })],
    '90/1': [EQ1(), EQ0(), null],
    '120/1': [s3, minusHalf, neg(simplifyExpr({ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] }))],
    '135/1': [s2, neg(s2), eqQ(-1n)],
    '150/1': [half, neg(s3), neg(s3over3)],
    '180/1': [EQ0(), eqQ(-1n), EQ0()],
    '210/1': [minusHalf, neg(s3), s3over3],
    '225/1': [neg(s2), neg(s2), EQ1()],
    '240/1': [neg(s3), minusHalf, simplifyExpr({ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] })],
    '270/1': [eqQ(-1n), EQ0(), null],
    '300/1': [neg(s3), half, neg(simplifyExpr({ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] }))],
    '315/1': [neg(s2), s2, eqQ(-1n)],
    '330/1': [minusHalf, s3, neg(s3over3)],
  };
  if (!Object.prototype.hasOwnProperty.call(rows, key)) return undefined;
  const row = rows[key];
  let out;
  if (kind === 'sin') out = row[0];
  else if (kind === 'cos') out = row[1];
  else if (kind === 'tan') out = row[2];
  else return undefined;
  if (out === null) throw new CalcError(ERROR_CODES.DOMAIN, `${kind} is undefined at ${deg.n}/${deg.d} degrees`);
  if (typeof out === 'number') out = eqQ(BigInt(out * 2), 2n);
  return simplifyExpr(out);
}

function piMultiple(e) {
  // Return rational multiple r (as Q) if e is r * pi, else null.
  if (!e) return null;
  if (e.op === 'const' && e.name === 'pi') return Qone();
  if (e.op === 'mul') {
    let r = Qone();
    let hasPi = false;
    for (const f of e.args) {
      if (f.op === 'const' && f.name === 'pi') {
        if (hasPi) return null;
        hasPi = true;
      } else if (f.op === 'q') {
        r = mulQ(r, f);
      } else return null;
    }
    return hasPi ? r : null;
  }
  if (e.op === 'div' && e.args[1].op === 'q') {
    const r = piMultiple(e.args[0]);
    if (!r) return null;
    return divQ(r, eqQToValue(e.args[1]));
  }
  return null;
}

function simplifyCall(name, args) {
  const lname = name.toLowerCase();
  if (lname === 'sqrt' || lname === 'cbrt' || lname === 'nthroot') {
    if (args.length === 0) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects an argument`);
    let x = args[0];
    let n = lname === 'cbrt' ? eqQ(3n) : (lname === 'nthroot' ? (args[1] || eqQ(2n)) : eqQ(2n));
    if (lname === 'sqrt') n = eqQ(2n);
    if (n.op !== 'q' || n.d !== 1n || n.n <= 0n) {
      if (x.op === 'q' || x.op === 'f') return simplifyPow(x, simplifyDiv(EQ1(), n));
      return { op: 'call', name: lname === 'nthroot' ? 'nthroot' : 'sqrt', args };
    }
    const k = n.n;
    if (x.op === 'q' && x.n >= B0) {
      // Fold perfect powers and pull out square factors for square roots.
      const rn = perfectRootB(x.n, k);
      const rd = perfectRootB(x.d, k);
      if (rn !== null && rd !== null) return eqQ(rn, rd);
      if (k === 2n) {
        let num = x.n, den = x.d;
        let outside = B1, insideN = B1, insideD = B1;
        const extract = (val) => {
          let out = B1, rest = B1;
          let tmp = val;
          for (let p = 2n; p * p <= tmp && p < 100000n; p += (p === 2n ? 1n : 2n)) {
            if (tmp % p === 0n) {
              let count = 0n;
              while (tmp % p === 0n) { tmp /= p; count += 1n; }
              out *= powB(p, count / 2n);
              if (count % 2n === 1n) rest *= p;
            }
          }
          if (tmp > 1n) rest *= tmp;
          return [out, rest];
        };
        const [outN, restN] = extract(num);
        const [outD, restD] = extract(den);
        outside = outN;
        insideN = restN; insideD = restD;
        const coeff = Q(outside, outD * insideD);
        const rad = eqQ(insideN * insideD, 1n);
        if (insideN === 1n && insideD === 1n) return eqQ(outside, outD);
        const radPow = simplifyPow(rad, eqQ(1n, 2n));
        if (coeff.n === 1n && coeff.d === 1n) return { op: 'call', name: 'sqrt', args: [rad] };
        return simplifyMul([eqQ(coeff.n, coeff.d), { op: 'call', name: 'sqrt', args: [rad] }]);
      }
      return { op: 'call', name: 'sqrt', args: [x] };
    }
    if ((x.op === 'q' && x.n < B0) || (x.op === 'f' && x.v < 0)) {
      // Principal branch: sqrt(-a) = i*sqrt(a)
      const pos = x.op === 'q' ? eqQ(-x.n, x.d) : { op: 'f', v: -x.v };
      const inner = simplifyCall('sqrt', [pos]);
      return simplifyMul([{ op: 'const', name: 'i' }, inner]);
    }
    return { op: 'call', name: lname === 'cbrt' ? 'cbrt' : 'sqrt', args };
  }
  if (lname === 'exp') {
    if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'exp expects one argument');
    const a = args[0];
    if (isZeroExpr(a)) return EQ1();
    if (a.op === 'call' && a.name === 'ln') return a.args[0];
    if (a.op === 'q') return simplifyPow({ op: 'const', name: 'e' }, a);
    return { op: 'call', name: 'exp', args };
  }
  if (lname === 'ln' || lname === 'log' || lname === 'lg' || lname === 'log10' || lname === 'log2') {
    if (args.length === 0) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects an argument`);
    const a = args[0];
    if (lname === 'ln') {
      if (isOneExpr(a)) return EQ0();
      if (a.op === 'const' && a.name === 'e') return EQ1();
      if (a.op === 'pow' && a.base.op === 'const' && a.base.name === 'e') return a.exp;
      if (a.op === 'call' && a.name === 'exp') return a.args[0];
      return { op: 'call', name: 'ln', args: [a] };
    }
    let baseExpr;
    if (lname === 'log2') baseExpr = eqQ(2n);
    else if (lname === 'lg' || lname === 'log10') baseExpr = eqQ(10n);
    else if (args.length > 1) baseExpr = args[1];
    else baseExpr = eqQ(10n);
    if (isOneExpr(a)) return EQ0();
    if (isEqQ(a) && isEqQ(baseExpr) && baseExpr.d === 1n && baseExpr.n > 1n) {
      const b = baseExpr.n;
      if (a.d === 1n) {
        let n = a.n, exp = 0n;
        while (n % b === 0n && n > 1n) { n /= b; exp += 1n; }
        if (n === 1n && a.n > 0n) return eqQ(exp);
      }
      if (a.n === 1n) {
        let d = a.d, k = 0n;
        while (d % b === 0n && d > 1n) { d /= b; k += 1n; }
        if (d === 1n) return eqQ(-k);
      }
    }
    if (lname === 'log2') return { op: 'call', name: 'log2', args: [a] };
    if (lname === 'log' && args.length === 1) return { op: 'call', name: 'log', args: [a] };
    if (lname === 'lg' || lname === 'log10') return { op: 'call', name: 'log', args: [a] };
    return { op: 'call', name: 'log', args: [a, baseExpr] };
  }
  if (['sin', 'cos', 'tan', 'cot', 'sec', 'csc'].includes(lname)) {
    if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects one argument`);
    const a = args[0];
    if (isZeroExpr(a)) {
      if (lname === 'sin' || lname === 'tan') return EQ0();
      if (lname === 'cos' || lname === 'sec') return EQ1();
      throw new CalcError(ERROR_CODES.DOMAIN, `${name} is undefined at zero`);
    }
    const r = piMultiple(a);
    if (r) {
      if (lname === 'sin' || lname === 'cos' || lname === 'tan') return trigExact(lname, r);
      if (lname === 'cot') return simplifyDiv(EQ1(), trigExact('tan', r));
      if (lname === 'sec') return simplifyDiv(EQ1(), trigExact('cos', r));
      if (lname === 'csc') return simplifyDiv(EQ1(), trigExact('sin', r));
    }
    return { op: 'call', name: lname, args: [a] };
  }
  if (lname === 'abs') {
    if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'abs expects one argument');
    const a = args[0];
    if (a.op === 'q') return eqQ(absB(a.n), a.d);
    if (a.op === 'f') return { op: 'f', v: Math.abs(a.v) };
    return { op: 'call', name: 'abs', args: [a] };
  }
  if (lname === 'fact' || lname === 'factorial') {
    return simplifyFact(args[0]);
  }
  return { op: 'call', name: lname, args };
}

function factorialQ(n) {
  if (n < B0) throw new CalcError(ERROR_CODES.DOMAIN, 'Factorial is defined for non-negative integers');
  if (n > 10000n) throw new CalcError(ERROR_CODES.DOMAIN, 'Factorial argument is too large');
  let r = B1;
  for (let i = 2n; i <= n; i += 1n) r *= i;
  return r;
}

function simplifyFact(a) {
  a = simplifyExpr(a);
  if (a.op === 'q' && a.d === 1n) return eqQ(factorialQ(a.n));
  if (a.op === 'f' && Number.isInteger(a.v) && a.v >= 0 && a.v <= 170) {
    let r = 1;
    for (let i = 2; i <= a.v; i++) r *= i;
    return { op: 'f', v: r };
  }
  return { op: 'fact', arg: a };
}

function simplifyExpr(e) {
  if (!e || typeof e !== 'object') return EQ0();
  switch (e.op) {
    case 'q': return eqQ(e.n, e.d);
    case 'f': return e;
    case 'const': return e;
    case 'var': return e;
    case 'matrix': return { op: 'matrix', rows: e.rows.map(r => r.map(simplifyExpr)) };
    case 'vector': return { op: 'vector', items: e.items.map(simplifyExpr) };
    case 'eq': return { op: 'eq', left: simplifyExpr(e.left), right: simplifyExpr(e.right) };
    case 'cmp': return { op: 'cmp', name: e.name, left: simplifyExpr(e.left), right: simplifyExpr(e.right) };
    case 'neg': return simplifyMul([eqQ(-1n), simplifyExpr(e.arg)]);
    case 'add': return simplifyAdd(e.args.map(simplifyExpr));
    case 'mul': return simplifyMul(e.args.map(simplifyExpr));
    case 'div': return simplifyDiv(e.args[0], e.args[1]);
    case 'pow': return simplifyPow(e.base, e.exp);
    case 'call': return simplifyCall(e.name, e.args.map(simplifyExpr));
    case 'fact': return simplifyFact(e.arg);
    default: return e;
  }
}

// ---------------------------------------------------------------------------
// Expression printing (canonical plain text and LaTeX)
// ---------------------------------------------------------------------------
function formatFloatSignificant(v, precision = 12) {
  if (!Number.isFinite(v)) return v > 0 ? 'infinity' : (v < 0 ? '-infinity' : 'NaN');
  if (v === 0) return '0';
  const neg = v < 0;
  const abs = Math.abs(v);
  // Use significant-digit rounding then trim.
  let s = abs.toPrecision(precision);
  if (s.includes('e')) {
    let [m, e] = s.split('e');
    m = trimDecimal(m);
    const exp = parseInt(e, 10);
    s = `${m}e${exp >= 0 ? '+' : ''}${exp}`;
  } else {
    s = trimDecimal(s);
  }
  return (neg ? '-' : '') + s;
}

function trimDecimal(s) {
  if (!s.includes('.')) return s;
  s = s.replace(/0+$/, '').replace(/\.$/, '');
  return s;
}

function formatDecimalPlain(v, precision = 12) {
  if (!Number.isFinite(v)) return String(v);
  if (v === 0) return '0';
  const neg = v < 0;
  const abs = Math.abs(v);
  if (abs >= 1e-6 && abs < 1e21) {
    let s = abs.toPrecision(precision);
    if (s.includes('e')) s = abs.toFixed(Math.max(0, precision - 1 - Math.floor(Math.log10(abs))));
    s = trimDecimal(s);
    return (neg ? '-' : '') + s;
  }
  const exp = Math.floor(Math.log10(abs));
  const mant = abs / Math.pow(10, exp);
  let m = trimDecimal(mant.toPrecision(precision));
  return `${neg ? '-' : ''}${m}e${exp >= 0 ? '+' : ''}${exp}`;
}

function latexFloat(v, precision = 12) {
  if (!Number.isFinite(v)) return v > 0 ? '\\infty' : (v < 0 ? '-\\infty' : '\\mathrm{NaN}');
  if (v === 0) return '0';
  const neg = v < 0;
  const abs = Math.abs(v);
  if (abs >= 1e-4 && abs < 1e6) {
    const s = trimDecimal(abs.toPrecision(precision));
    const [m, e] = s.includes('e') ? s.split('e') : [s, null];
    let body = m;
    if (e) {
      const exp = parseInt(e, 10);
      body = `${m} \\times 10^{${exp}}`;
    }
    return (neg ? '-' : '') + body;
  }
  const exp = Math.floor(Math.log10(abs));
  const mant = abs / Math.pow(10, exp);
  const m = trimDecimal(mant.toPrecision(precision));
  return `${neg ? '-' : ''}${m} \\times 10^{${exp}}`;
}

const CALL_LATEX = {
  sin: '\\sin', cos: '\\cos', tan: '\\tan', cot: '\\cot', sec: '\\sec', csc: '\\csc',
  asin: '\\arcsin', acos: '\\arccos', atan: '\\arctan', arcsin: '\\arcsin', arccos: '\\arccos', arctan: '\\arctan',
  sinh: '\\sinh', cosh: '\\cosh', tanh: '\\tanh', coth: '\\coth',
  asinh: '\\operatorname{arsinh}', acosh: '\\operatorname{arcosh}', atanh: '\\operatorname{artanh}',
  ln: '\\ln', log: '\\log', lg: '\\log', log2: '\\log_{2}', exp: '\\exp',
  max: '\\max', min: '\\min', gcd: '\\gcd', det: '\\det', arg: '\\arg', deg: '\\deg',
};

function textTerm(e) {
  // Returns {sign:'+'|'-', body:string} for a term inside an add.
  if (e.op === 'mul' && e.args.length > 0 && isEqNum(e.args[0])) {
    const c = e.args[0];
    const isNeg = c.op === 'q' ? c.n < 0n : c.v < 0;
    if (isNeg) {
      const posCoeff = c.op === 'q' ? eqQ(-c.n, c.d) : { op: 'f', v: -c.v };
      const rest = e.args.slice(1);
      const body = rest.length === 0
        ? exprToText(posCoeff)
        : (isOneExpr(posCoeff)
          ? exprToText(rest.length === 1 ? rest[0] : { op: 'mul', args: rest })
          : exprToText({ op: 'mul', args: [posCoeff, ...rest] }));
      return { sign: '-', body };
    }
  }
  if (e.op === 'q' && e.n < 0n) return { sign: '-', body: exprToText(eqQ(-e.n, e.d)) };
  if (e.op === 'f' && e.v < 0) return { sign: '-', body: exprToText({ op: 'f', v: -e.v }) };
  return { sign: '+', body: exprToText(e) };
}

function exprToText(e) {
  if (!e) return '';
  switch (e.op) {
    case 'q':
      if (e.d === 1n) return e.n.toString();
      return `${e.n}/${e.d}`;
    case 'f': return formatFloatSignificant(e.v, 12);
    case 'const': return (CONSTANTS[e.name] && CONSTANTS[e.name].text) || e.name;
    case 'var': return e.name;
    case 'add': {
      let out = '';
      e.args.forEach((term, i) => {
        const { sign, body } = textTerm(term);
        if (i === 0) out += (sign === '-' ? '-' : '') + body;
        else out += ` ${sign} ${body}`;
      });
      return out;
    }
    case 'mul': {
      if (e.args.length === 0) return '1';
      let sign = '';
      let factors = e.args;
      if (isEqNum(factors[0])) {
        const c = factors[0];
        const isNeg = c.op === 'q' ? c.n < 0n : c.v < 0;
        if (isNeg) {
          sign = '-';
          const pos = c.op === 'q' ? eqQ(-c.n, c.d) : { op: 'f', v: -c.v };
          if (isOneExpr(pos)) factors = factors.slice(1);
          else factors = [pos, ...factors.slice(1)];
        }
      }
      const parts = factors.map((f) => {
        const s = exprToText(f);
        if (f.op === 'add' || f.op === 'cmp' || f.op === 'eq' || (f.op === 'mul' && false)) return `(${s})`;
        if (f.op === 'div' || (f.op === 'q' && f.d !== 1n) || (f.op === 'f' && f.v < 0)) return `(${s})`;
        return s;
      });
      return sign + (parts.length ? parts.join('*') : '1');
    }
    case 'div': {
      const a = e.args[0], b = e.args[1];
      const sa = exprToText(a);
      const sb = exprToText(b);
      const wa = a.op === 'add' ? `(${sa})` : sa;
      const wb = (b.op === 'add' || b.op === 'mul' || b.op === 'div' || (b.op === 'q' && b.d !== 1n) || (b.op === 'f')) ? `(${sb})` : sb;
      return `${wa}/${wb}`;
    }
    case 'pow': {
      const base = e.base;
      let sb = exprToText(base);
      if (base.op === 'add' || base.op === 'mul' || base.op === 'div' || base.op === 'pow' || base.op === 'fact' || (base.op === 'q' && base.d !== 1n) || (base.op === 'q' && base.n < 0n) || (base.op === 'f' && base.v < 0)) sb = `(${sb})`;
      const ex = e.exp;
      const se = exprToText(ex);
      const wrapExp = ex.op === 'add' || ex.op === 'mul' || ex.op === 'div' || (ex.op === 'q' && (ex.d !== 1n || ex.n < 0n)) || (ex.op === 'f');
      return `${sb}^${wrapExp ? `(${se})` : se}`;
    }
    case 'call': {
      const args = e.args.map(exprToText).join(', ');
      if (e.name === 'sqrt') return `sqrt(${args})`;
      if (e.name === 'nthroot') return `nthroot(${args})`;
      return `${e.name}(${args})`;
    }
    case 'fact': {
      const inner = exprToText(e.arg);
      return (e.arg.op === 'add' || e.arg.op === 'mul' || e.arg.op === 'div') ? `(${inner})!` : `${inner}!`;
    }
    case 'eq': return `${exprToText(e.left)} = ${exprToText(e.right)}`;
    case 'cmp': return `${exprToText(e.left)} ${e.name} ${exprToText(e.right)}`;
    case 'matrix': return `[${e.rows.map(r => `[${r.map(exprToText).join(', ')}]`).join(', ')}]`;
    case 'vector': return `[${e.items.map(exprToText).join(', ')}]`;
    default: return String(e);
  }
}

function latexTerm(e) {
  if (e.op === 'mul' && e.args.length > 0 && isEqNum(e.args[0])) {
    const c = e.args[0];
    const isNeg = c.op === 'q' ? c.n < 0n : c.v < 0;
    if (isNeg) {
      const posCoeff = c.op === 'q' ? eqQ(-c.n, c.d) : { op: 'f', v: -c.v };
      const rest = e.args.slice(1);
      const body = rest.length === 0
        ? expressionToLatex(posCoeff)
        : (isOneExpr(posCoeff)
          ? expressionToLatex(rest.length === 1 ? rest[0] : { op: 'mul', args: rest })
          : expressionToLatex({ op: 'mul', args: [posCoeff, ...rest] }));
      return { sign: '-', body };
    }
  }
  if (e.op === 'q' && e.n < 0n) return { sign: '-', body: expressionToLatex(eqQ(-e.n, e.d)) };
  if (e.op === 'f' && e.v < 0) return { sign: '-', body: expressionToLatex({ op: 'f', v: -e.v }) };
  return { sign: '+', body: expressionToLatex(e) };
}

export function expressionToLatex(e) {
  if (!e) return '';
  switch (e.op) {
    case 'q':
      if (e.d === 1n) return e.n.toString();
      if (e.n < 0n) return `-\\frac{${-e.n}}{${e.d}}`;
      return `\\frac{${e.n}}{${e.d}}`;
    case 'f': return latexFloat(e.v, 12);
    case 'const': return (CONSTANTS[e.name] && CONSTANTS[e.name].latex) || e.name;
    case 'var': return e.name;
    case 'add': {
      let out = '';
      e.args.forEach((term, i) => {
        const { sign, body } = latexTerm(term);
        if (i === 0) out += (sign === '-' ? '-' : '') + body;
        else out += ` ${sign} ${body}`;
      });
      return out;
    }
    case 'mul': {
      if (e.args.length === 0) return '1';
      let sign = '';
      let factors = e.args;
      if (isEqNum(factors[0])) {
        const c = factors[0];
        const isNeg = c.op === 'q' ? c.n < 0n : c.v < 0;
        if (isNeg) {
          sign = '-';
          const pos = c.op === 'q' ? eqQ(-c.n, c.d) : { op: 'f', v: -c.v };
          if (isOneExpr(pos)) factors = factors.slice(1);
          else factors = [pos, ...factors.slice(1)];
        } else if (isOneExpr(c) && factors.length > 1) {
          factors = factors.slice(1);
        }
      }
      const parts = factors.map((f) => {
        const s = expressionToLatex(f);
        if (f.op === 'add' || f.op === 'cmp' || f.op === 'eq') return `\\left(${s}\\right)`;
        return s;
      });
      let joined;
      if (parts.length === 1) joined = parts[0];
      else {
        // No multiplication dot between a numeric coefficient and a following symbol/function.
        joined = parts[0];
        for (let i = 1; i < parts.length; i++) {
          const prev = factors[i - 1];
          const curr = factors[i];
          const prevNum = isEqNum(prev);
          const currNum = isEqNum(curr);
          if (prevNum && !currNum) joined += parts[i];
          else joined += ` \\cdot ${parts[i]}`;
        }
      }
      return sign + joined;
    }
    case 'div': return `\\frac{${expressionToLatex(e.args[0])}}{${expressionToLatex(e.args[1])}}`;
    case 'pow': {
      const base = expressionToLatex(e.base);
      const exp = expressionToLatex(e.exp);
      const wrapBase = e.base.op === 'add' || e.base.op === 'mul' || e.base.op === 'div' || e.base.op === 'pow' || (e.base.op === 'q' && (e.base.n < 0n || (e.base.d !== 1n && false)));
      return `${wrapBase ? `\\left(${base}\\right)` : base}^{${exp}}`;
    }
    case 'call': {
      const name = e.name;
      if (name === 'sqrt') return `\\sqrt{${expressionToLatex(e.args[0])}}`;
      if (name === 'cbrt') return `\\sqrt[3]{${expressionToLatex(e.args[0])}}`;
      if (name === 'nthroot') return `\\sqrt[${expressionToLatex(e.args[1])}]{${expressionToLatex(e.args[0])}}`;
      if (name === 'abs') return `\\left|${expressionToLatex(e.args[0])}\\right|`;
      if (name === 'log' && e.args.length === 2) return `\\log_{${expressionToLatex(e.args[1])}}\\left(${expressionToLatex(e.args[0])}\\right)`;
      if (CALL_LATEX[name]) return `${CALL_LATEX[name]}\\left(${e.args.map(expressionToLatex).join(', ')}\\right)`;
      return `\\operatorname{${name}}\\left(${e.args.map(expressionToLatex).join(', ')}\\right)`;
    }
    case 'fact': return `${expressionToLatex(e.arg)}!`;
    case 'eq': return `${expressionToLatex(e.left)} = ${expressionToLatex(e.right)}`;
    case 'cmp': {
      const map = { '<': '<', '>': '>', '<=': '\\le', '>=': '\\ge', '!=': '\\ne', '<=': '\\le' };
      return `${expressionToLatex(e.left)} ${map[e.name] || e.name} ${expressionToLatex(e.right)}`;
    }
    case 'matrix':
      return `\\begin{pmatrix}${e.rows.map(r => r.map(expressionToLatex).join(' & ')).join(' \\\\ ')}\\end{pmatrix}`;
    case 'vector':
      return `\\begin{pmatrix}${e.items.map(expressionToLatex).join(' \\\\ ')}\\end{pmatrix}`;
    default: return String(e);
  }
}

export function expressionToText(e) { return exprToText(e); }

// ---------------------------------------------------------------------------
// Algebraic manipulation helpers
// ---------------------------------------------------------------------------
function expandExpr(e) {
  if (!e) return EQ0();
  switch (e.op) {
    case 'add': return simplifyAdd(e.args.map(expandExpr));
    case 'mul': {
      let acc = [EQ1()];
      for (const f of e.args) {
        const fe = expandExpr(f);
        const terms = fe.op === 'add' ? fe.args : [fe];
        const next = [];
        for (const a of acc) for (const b of terms) next.push(simplifyMul([a, b]));
        acc = next;
      }
      return simplifyAdd(acc);
    }
    case 'pow': {
      const b = expandExpr(e.base);
      const ex = expandExpr(e.exp);
      if (ex.op === 'q' && ex.d === 1n && ex.n >= 0n && ex.n <= 32n && b.op === 'add') {
        let acc = [EQ1()];
        for (let i = 0n; i < ex.n; i += 1n) {
          const next = [];
          for (const a of acc) for (const t of b.args) next.push(simplifyMul([a, t]));
          acc = next;
        }
        return simplifyAdd(acc);
      }
      return simplifyPow(b, ex);
    }
    case 'div': return simplifyDiv(expandExpr(e.args[0]), expandExpr(e.args[1]));
    case 'call': return simplifyCall(e.name, e.args.map(expandExpr));
    case 'neg': return simplifyMul([eqQ(-1n), expandExpr(e.arg)]);
    default: return simplifyExpr(e);
  }
}

function substituteExpr(e, mapping) {
  if (!e) return EQ0();
  switch (e.op) {
    case 'var': return Object.prototype.hasOwnProperty.call(mapping, e.name) ? mapping[e.name] : e;
    case 'add': return simplifyAdd(e.args.map(a => substituteExpr(a, mapping)));
    case 'mul': return simplifyMul(e.args.map(a => substituteExpr(a, mapping)));
    case 'div': return simplifyDiv(substituteExpr(e.args[0], mapping), substituteExpr(e.args[1], mapping));
    case 'pow': return simplifyPow(substituteExpr(e.base, mapping), substituteExpr(e.exp, mapping));
    case 'call': return simplifyCall(e.name, e.args.map(a => substituteExpr(a, mapping)));
    case 'fact': return simplifyFact(substituteExpr(e.arg, mapping));
    case 'neg': return simplifyMul([eqQ(-1n), substituteExpr(e.arg, mapping)]);
    case 'eq': return { op: 'eq', left: substituteExpr(e.left, mapping), right: substituteExpr(e.right, mapping) };
    case 'cmp': return { op: 'cmp', name: e.name, left: substituteExpr(e.left, mapping), right: substituteExpr(e.right, mapping) };
    case 'matrix': return { op: 'matrix', rows: e.rows.map(r => r.map(x => substituteExpr(x, mapping))) };
    case 'vector': return { op: 'vector', items: e.items.map(x => substituteExpr(x, mapping)) };
    default: return e;
  }
}

function freeVars(e, out = new Set()) {
  if (!e || typeof e !== 'object') return out;
  switch (e.op) {
    case 'var': out.add(e.name); break;
    case 'add': case 'mul': for (const a of e.args) freeVars(a, out); break;
    case 'div': freeVars(e.args[0], out); freeVars(e.args[1], out); break;
    case 'pow': freeVars(e.base, out); freeVars(e.exp, out); break;
    case 'call': for (const a of e.args) freeVars(a, out); break;
    case 'fact': freeVars(e.arg, out); break;
    case 'neg': freeVars(e.arg, out); break;
    case 'eq': case 'cmp': freeVars(e.left, out); freeVars(e.right, out); break;
    case 'matrix': for (const r of e.rows) for (const x of r) freeVars(x, out); break;
    case 'vector': for (const x of e.items) freeVars(x, out); break;
    default: break;
  }
  return out;
}

function containsVar(e, name) { return freeVars(e).has(name); }

// ---------------------------------------------------------------------------
// Float evaluation of expressions (used for decimals, numeric integration/roots)
// ---------------------------------------------------------------------------
function erfApprox(x) {
  // Abramowitz & Stegun 7.1.26
  const sign = x < 0 ? -1 : 1;
  x = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * x);
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return sign * y;
}

function gammaApprox(x) {
  // Lanczos approximation (g=7, n=9); matches Python implementation.
  const g = 7;
  const p = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
    -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
  if (x < 0.5) return Math.PI / (Math.sin(Math.PI * x) * gammaApprox(1 - x));
  x -= 1;
  let a = p[0];
  const t = x + g + 0.5;
  for (let i = 1; i < p.length; i++) a += p[i] / (x + i);
  return Math.sqrt(2 * Math.PI) * Math.pow(t, x + 0.5) * Math.exp(-t) * a;
}

function angularToRad(x, ctx) {
  const mode = (ctx && ctx.angleMode) || 'rad';
  if (mode === 'deg') return x * Math.PI / 180;
  if (mode === 'grad') return x * Math.PI / 200;
  return x;
}

function radToAngular(x, ctx) {
  const mode = (ctx && ctx.angleMode) || 'rad';
  if (mode === 'deg') return x * 180 / Math.PI;
  if (mode === 'grad') return x * 200 / Math.PI;
  return x;
}

function floatCall(name, args, ctx) {
  const lname = name.toLowerCase();
  const a = args[0] || { re: 0, im: 0 };
  const isC = (z) => Math.abs(z.im) > 1e-15;
  const real = (z) => {
    if (isC(z)) throw new CalcError(ERROR_CODES.DOMAIN, `${name} expects a real argument`);
    return z.re;
  };
  const out = (z) => (z && typeof z === 'object' && 're' in z ? z : { re: z, im: 0 });
  const complexMode = !ctx || ctx.complex !== false;
  switch (lname) {
    case 'sin': if (isC(a)) return cSin(a); return out(Math.sin(angularToRad(a.re, ctx)));
    case 'cos': if (isC(a)) return cCos(a); return out(Math.cos(angularToRad(a.re, ctx)));
    case 'tan': if (isC(a)) return cTan(a); return out(Math.tan(angularToRad(a.re, ctx)));
    case 'cot': if (isC(a)) return cDiv({ re: 1, im: 0 }, cTan(a)); return out(1 / Math.tan(angularToRad(a.re, ctx)));
    case 'sec': if (isC(a)) return cDiv({ re: 1, im: 0 }, cCos(a)); return out(1 / Math.cos(angularToRad(a.re, ctx)));
    case 'csc': if (isC(a)) return cDiv({ re: 1, im: 0 }, cSin(a)); return out(1 / Math.sin(angularToRad(a.re, ctx)));
    case 'asin': case 'arcsin': {
      if (isC(a)) return cAsin(a);
      const x = real(a);
      if (x < -1 || x > 1) {
        if (!complexMode) throw new CalcError(ERROR_CODES.DOMAIN, 'asin argument is outside the real domain');
        return { re: x > 0 ? Math.PI / 2 : -Math.PI / 2, im: Math.acosh(Math.abs(x)) };
      }
      return out(radToAngular(Math.asin(x), ctx));
    }
    case 'acos': case 'arccos': {
      if (isC(a)) return cAcos(a);
      const x = real(a);
      if (x < -1 || x > 1) {
        if (!complexMode) throw new CalcError(ERROR_CODES.DOMAIN, 'acos argument is outside the real domain');
        return { re: x > 1 ? 0 : Math.PI, im: -Math.acosh(Math.abs(x)) };
      }
      return out(radToAngular(Math.acos(x), ctx));
    }
    case 'atan': case 'arctan': if (isC(a)) return cAtan(a); return out(radToAngular(Math.atan(real(a)), ctx));
    case 'atan2': return out(radToAngular(Math.atan2(real(a), real(args[1] || { re: 1, im: 0 })), ctx));
    case 'sinh': if (isC(a)) return cSinh(a); return out(Math.sinh(real(a)));
    case 'cosh': if (isC(a)) return cCosh(a); return out(Math.cosh(real(a)));
    case 'tanh': if (isC(a)) return cTanh(a); return out(Math.tanh(real(a)));
    case 'asinh': if (isC(a)) return cLn(cAdd(a, cSqrt(cAdd(cMul(a, a), { re: 1, im: 0 })))); return out(Math.asinh(real(a)));
    case 'acosh': if (isC(a)) return cLn(cAdd(a, cSqrt(cSub(cMul(a, a), { re: 1, im: 0 })))); return out(Math.acosh(real(a)));
    case 'atanh': if (isC(a)) return cMul({ re: 0.5, im: 0 }, cLn(cDiv(cAdd({ re: 1, im: 0 }, a), cSub({ re: 1, im: 0 }, a)))); return out(Math.atanh(real(a)));
    case 'exp': return cExp(a);
    case 'ln': {
      if (!isC(a) && a.re > 0) return out(Math.log(a.re));
      if (!isC(a) && a.re === 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Logarithm of zero is undefined');
      if (!isC(a) && a.re < 0 && !complexMode) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Logarithm of a negative number requires complex mode');
      return cLn(a);
    }
    case 'log': case 'lg': case 'log10': {
      const base = lname === 'log' && args.length > 1 ? args[1] : { re: 10, im: 0 };
      const lnA = floatCall('ln', [a], ctx);
      const lnB = floatCall('ln', [base], ctx);
      return cDiv(lnA, lnB);
    }
    case 'log2': return cDiv(floatCall('ln', [a], ctx), { re: Math.LN2, im: 0 });
    case 'sqrt': {
      if (!isC(a)) {
        if (a.re >= 0) return out(Math.sqrt(a.re));
        if (!complexMode) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Square root of a negative number requires complex mode');
        return { re: 0, im: Math.sqrt(-a.re) };
      }
      return cSqrt(a);
    }
    case 'cbrt': return out(Math.cbrt(real(a)));
    case 'abs': return out(isC(a) ? cAbs(a) : Math.abs(a.re));
    case 'floor': return out(Math.floor(real(a)));
    case 'ceil': return out(Math.ceil(real(a)));
    case 'round': return out(Math.round(real(a)));
    case 'trunc': return out(Math.trunc(real(a)));
    case 'sign': case 'sgn': { const x = real(a); return out(x > 0 ? 1 : x < 0 ? -1 : 0); }
    case 're': return out(a.re);
    case 'im': return out(a.im);
    case 'arg': return out(radToAngular(Math.atan2(a.im, a.re), ctx));
    case 'conj': return out({ re: a.re, im: -a.im });
    case 'cis': { const t = angularToRad(real(a), ctx); return { re: Math.cos(t), im: Math.sin(t) }; }
    case 'erf': return out(erfApprox(real(a)));
    case 'gamma': return out(gammaApprox(real(a)));
    case 'nthroot': {
      const n = real(args[1] || { re: 2, im: 0 });
      if (!isC(a) && (a.re >= 0 || Math.abs(n % 2) < 1e-12)) {
        if (a.re < 0) return out(-Math.pow(-a.re, 1 / n));
        return out(Math.pow(a.re, 1 / n));
      }
      return cPow(a, { re: 1 / n, im: 0 });
    }
    case 'mod': {
      const b = real(args[1]);
      if (b === 0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
      const x = real(a);
      return out(x - b * Math.floor(x / b));
    }
    case 'fact': case 'factorial': {
      const x = real(a);
      if (x < 0 || !Number.isInteger(x)) throw new CalcError(ERROR_CODES.DOMAIN, 'Factorial is defined for non-negative integers');
      if (x > 170) throw new CalcError(ERROR_CODES.DOMAIN, 'Factorial is too large');
      let r = 1;
      for (let i = 2; i <= x; i++) r *= i;
      return out(r);
    }
    case 'gcd': {
      let g = 0;
      for (const z of args) g = gcdNum(g, Math.abs(real(z)));
      return out(g);
    }
    case 'lcm': {
      let l = 1;
      for (const z of args) { const v = Math.abs(real(z)); if (v === 0) return out(0); l = Math.abs(l * v) / gcdNum(l, v); }
      return out(l);
    }
    case 'min': return out(Math.min(...args.map(real)));
    case 'max': return out(Math.max(...args.map(real)));
    case 'hypot': return out(Math.hypot(...args.map(real)));
    case 'sum': case 'mean': case 'median': case 'stdev': case 'stdevp': case 'variance': case 'varp':
    case 'mode': case 'normalpdf': case 'normalcdf': case 'binompdf': case 'binomcdf':
    case 'poissonpdf': case 'poissoncdf': case 'linreg': case 'ncr': case 'npr':
    case 'det': case 'inv': case 'inverse': case 'transpose': case 'rank': case 'trace':
    case 'eigenvalues': case 'eig': case 'solve_linear': case 'linsolve': case 'rref':
      throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `${name} cannot be evaluated numerically here`);
    default:
      throw new CalcError(ERROR_CODES.UNKNOWN_FUNCTION, `Unknown function: ${name}`);
  }
}

function gcdNum(a, b) {
  a = Math.abs(a); b = Math.abs(b);
  while (b) { const t = a % b; a = b; b = t; }
  return a;
}

function evalFloatExpr(e, ctx, opts) {
  // Returns {re, im} or null when the expression contains a free variable.
  if (!e) return null;
  const mode = (ctx && ctx.angleMode) || (opts && opts.angleMode) || 'rad';
  const localCtx = ctx || { angleMode: mode, complex: (opts && opts.complex) !== false };
  switch (e.op) {
    case 'q': return { re: eqToNumber(e), im: 0 };
    case 'f': return { re: e.v, im: 0 };
    case 'const': {
      const c = CONSTANTS[e.name];
      if (!c) return null;
      if (c.imaginary) return { re: 0, im: 1 };
      return { re: c.value, im: 0 };
    }
    case 'var': {
      const v = localCtx && localCtx.variables ? localCtx.variables[e.name] : undefined;
      if (v === undefined) return null;
      return toComplexFloat(v);
    }
    case 'add': {
      let acc = { re: 0, im: 0 };
      for (const a of e.args) {
        const v = evalFloatExpr(a, localCtx, opts);
        if (!v) return null;
        acc = cAdd(acc, v);
      }
      return acc;
    }
    case 'mul': {
      let acc = { re: 1, im: 0 };
      for (const a of e.args) {
        const v = evalFloatExpr(a, localCtx, opts);
        if (!v) return null;
        acc = cMul(acc, v);
      }
      return acc;
    }
    case 'div': {
      const a = evalFloatExpr(e.args[0], localCtx, opts);
      const b = evalFloatExpr(e.args[1], localCtx, opts);
      if (!a || !b) return null;
      return cDiv(a, b);
    }
    case 'pow': {
      const a = evalFloatExpr(e.base, localCtx, opts);
      const b = evalFloatExpr(e.exp, localCtx, opts);
      if (!a || !b) return null;
      if (b.im === 0 && Number.isInteger(b.re) && Math.abs(b.re) <= 1000) {
        let r = { re: 1, im: 0 };
        const n = Math.abs(b.re);
        let base = a;
        for (let i = 0; i < n; i++) r = cMul(r, base);
        if (b.re < 0) return cDiv({ re: 1, im: 0 }, r);
        return r;
      }
      if (a.im === 0 && b.im === 0) {
        if (a.re < 0 && !Number.isInteger(b.re)) {
          if (!localCtx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'A negative base with a fractional exponent requires complex mode');
          return cPow(a, b);
        }
        return { re: Math.pow(a.re, b.re), im: 0 };
      }
      return cPow(a, b);
    }
    case 'call': {
      const name = e.name.toLowerCase();
      if (localCtx.functions && Object.prototype.hasOwnProperty.call(localCtx.functions, name)) {
        const fn = localCtx.functions[name];
        if (e.args.length !== fn.params.length) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects ${fn.params.length} argument(s)`);
        const vals = e.args.map(a => evalFloatExpr(a, localCtx, opts));
        if (vals.some(v => !v)) return null;
        const subCtx = { ...localCtx, variables: { ...(localCtx.variables || {}) } };
        fn.params.forEach((p, i) => { subCtx.variables[p] = complexToValue(vals[i]); });
        return evalFloatExpr(fn.body, subCtx, opts);
      }
      const args = [];
      for (const a of e.args) {
        const v = evalFloatExpr(a, localCtx, opts);
        if (!v) return null;
        args.push(v);
      }
      return floatCall(e.name, args, localCtx);
    }
    case 'fact': {
      const a = evalFloatExpr(e.arg, localCtx, opts);
      if (!a) return null;
      return floatCall('fact', [a], localCtx);
    }
    default: return null;
  }
}

// ---------------------------------------------------------------------------
// Tokenizer and parser for plain-text / Unicode mathematics
// ---------------------------------------------------------------------------
export const FUNCTION_NAMES = [
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'asin', 'acos', 'atan', 'arcsin', 'arccos', 'arctan', 'atan2',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch', 'asinh', 'acosh', 'atanh', 'arsinh', 'arcosh', 'artanh',
  'exp', 'ln', 'log', 'lg', 'log10', 'log2', 'sqrt', 'cbrt', 'nthroot', 'root', 'polar', 'abs', 'floor', 'ceil', 'round',
  'trunc', 'sign', 'sgn', 'mod', 'gcd', 'lcm', 'fact', 'factorial', 'nCr', 'nPr', 'comb', 'perm', 'min', 'max',
  're', 'im', 'arg', 'conj', 'cis', 'polar', 'rect', 'mean', 'average', 'median', 'mode', 'stdev', 'sd',
  'stdevp', 'sdp', 'variance', 'var', 'varp', 'variancep', 'sum', 'prod', 'product', 'linreg', 'normalpdf', 'normalcdf',
  'binompdf', 'binomcdf', 'poissonpdf', 'poissoncdf', 'det', 'inv', 'inverse', 'transpose', 'rank', 'trace',
  'eigenvalues', 'eig', 'solve_linear', 'linsolve', 'rref', 'identity', 'zeros', 'dot', 'cross', 'norm',
  'diff', 'derivative', 'integrate', 'integral', 'limit', 'series', 'solve', 'simplify', 'expand', 'factor',
  'partfrac', 'apart', 'partfractions', 'partialfraction', 'partialfractions', 'partial_fraction', 'partial_fractions',
  'substitute', 'subs', 'bin', 'oct', 'hex', 'base', 'and', 'or', 'xor', 'not', 'shl', 'shr', 'random',
  'randint', 'deg', 'degrees', 'radians',
];
const FUNCTION_SET = new Set(FUNCTION_NAMES.map(n => n.toLowerCase()));
const SYMBOLIC_FUNCTIONS = new Set(['solve', 'diff', 'derivative', 'integrate', 'integral', 'limit', 'series',
  'simplify', 'expand', 'factor', 'partfrac', 'apart', 'partfractions', 'partialfraction', 'partialfractions',
  'partial_fraction', 'partial_fractions', 'substitute', 'subs', 'sum', 'product', 'prod']);

const SUPERSCRIPT_MAP = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-', '⁼': '=', '⁽': '(', '⁾': ')', 'ⁿ': 'n', 'ⁱ': 'i' };
const SUBSCRIPT_MAP = { '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9', '₊': '+', '₋': '-', '₌': '=', '₍': '(', '₎': ')', 'ₓ': 'x', 'ₙ': 'n', 'ₐ': 'a', 'ₑ': 'e', 'ₒ': 'o', 'ₕ': 'h', 'ₖ': 'k', 'ₗ': 'l', 'ₘ': 'm', 'ₚ': 'p', 'ₛ': 's', 'ₜ': 't', 'ᵢ': 'i', 'ⱼ': 'j' };

function normalizeUnicodeInput(src) {
  let out = '';
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (Object.prototype.hasOwnProperty.call(SUPERSCRIPT_MAP, ch)) {
      let buf = '';
      while (i < src.length && Object.prototype.hasOwnProperty.call(SUPERSCRIPT_MAP, src[i])) {
        buf += SUPERSCRIPT_MAP[src[i]];
        i++;
      }
      out += `^(${buf})`;
      continue;
    }
    if (Object.prototype.hasOwnProperty.call(SUBSCRIPT_MAP, ch)) {
      let buf = '';
      while (i < src.length && Object.prototype.hasOwnProperty.call(SUBSCRIPT_MAP, src[i])) {
        buf += SUBSCRIPT_MAP[src[i]];
        i++;
      }
      out += `_(${buf})`;
      continue;
    }
    if (ch === '×' || ch === '·' || ch === '⋅' || ch === '∙') { out += '*'; i++; continue; }
    if (ch === '÷') { out += '/'; i++; continue; }
    if (ch === '−' || ch === '–' || ch === '—') { out += '-'; i++; continue; }
    if (ch === '≤') { out += '<='; i++; continue; }
    if (ch === '≥') { out += '>='; i++; continue; }
    if (ch === '≠') { out += '!='; i++; continue; }
    if (ch === 'π') { out += 'pi'; i++; continue; }
    if (ch === 'τ') { out += 'tau'; i++; continue; }
    if (ch === 'φ' || ch === 'ϕ') { out += 'phi'; i++; continue; }
    if (ch === '∞') { out += ' infinity '; i++; continue; }
    out += ch;
    i++;
  }
  return out;
}

function knownNameSet(ctx) {
  const names = new Set();
  for (const n of FUNCTION_NAMES) names.add(n);
  for (const n of Object.keys(CONSTANTS)) names.add(n);
  for (const n of Object.keys(CONSTANT_ALIASES)) if (CONSTANT_ALIASES[n] !== null) names.add(n);
  if (ctx && ctx.variables) for (const n of Object.keys(ctx.variables)) names.add(n);
  if (ctx && ctx.functions) for (const n of Object.keys(ctx.functions)) names.add(n);
  names.add('infinity'); names.add('inf');
  for (const n of ['and', 'or', 'xor', 'not', 'shl', 'shr', 'rol', 'ror']) names.add(n);
  // lower-case aliases for function names
  for (const n of FUNCTION_NAMES) names.add(n.toLowerCase());
  return names;
}

function tokenize(src, ctx) {
  const known = knownNameSet(ctx);
  const tokens = [];
  let i = 0;
  const s = src;
  const push = (t, v, pos) => tokens.push({ t, v, pos: pos === undefined ? i : pos });
  while (i < s.length) {
    const ch = s[i];
    if (/\s/.test(ch)) { i++; continue; }
    if (/[0-9]/.test(ch) || (ch === '.' && /[0-9]/.test(s[i + 1] || ''))) {
      if (ch === '0' && /[xXbBoO]/.test(s[i + 1] || '')) {
        const m = /^0[xX][0-9a-fA-F]+|^0[bB][01]+|^0[oO][0-7]+/.exec(s.slice(i));
        if (m) { push('num', parseBaseLiteral(m[0])); i += m[0].length; continue; }
      }
      const m = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(s.slice(i));
      if (!m) throw new CalcError(ERROR_CODES.SYNTAX, `Invalid number at position ${i}`, { position: i });
      push('num', fromDecimalString(m[0]));
      i += m[0].length;
      continue;
    }
    if (/[A-Za-z_]/.test(ch)) {
      let j = i + 1;
      while (j < s.length && /[A-Za-z0-9_]/.test(s[j])) j++;
      let word = s.slice(i, j);
      // Known function/constant/variable match, longest first.
      if (known.has(word)) {
        push('id', word); i = j; continue;
      }
      // Try the longest known prefix (e.g. sin30 or pi2 when the scanner absorbed digits).
      let matched = null;
      for (let len = word.length; len >= 1; len--) {
        const prefix = word.slice(0, len);
        if (known.has(prefix)) { matched = prefix; break; }
      }
      if (matched && matched.length > 1) {
        push('id', matched);
        i += matched.length;
        continue;
      }
      if (word.includes('_')) {
        push('id', word); i = j; continue;
      }
      const after = s.slice(j).trimStart();
      if (word.length > 1 && after.startsWith('(')) {
        push('id', word); i = j; continue;
      }
      // Split an unknown run of letters into single-letter variables.
      push('id', word[0]);
      i += 1;
      continue;
    }
    if (ch === '√') { push('op', '√'); i++; continue; }
    if (ch === '∛') { push('op', '∛'); i++; continue; }
    if (ch === '∫') { push('id', '∫'); i++; continue; }
    const two = s.slice(i, i + 2);
    if (two === '**') { push('op', '^'); i += 2; continue; }
    if (['<=', '>=', '!=', '==', '<<', '>>'].includes(two)) { push('op', two); i += 2; continue; }
    if ('+-*/^!%()[]{},;:'.includes(ch)) { push('op', ch); i++; continue; }
    if ('=<>|&~°∘∠'.includes(ch)) { push('op', ch); i++; continue; }
    if (ch === '_') { push('op', '_'); i++; continue; }
    throw new CalcError(ERROR_CODES.SYNTAX, `Unexpected character '${ch}' at position ${i}`, { position: i });
  }
  tokens.push({ t: 'eof', v: '', pos: s.length });
  return tokens;
}

class Parser {
  constructor(tokens, ctx) {
    this.tokens = tokens;
    this.pos = 0;
    this.ctx = ctx || {};
    this.stopAtBar = 0;
    this.knownFunctions = FUNCTION_SET;
    this.openStack = [];
  }
  peek(k = 0) { return this.tokens[this.pos + k]; }
  next() { return this.tokens[this.pos++]; }
  isOp(v) { const t = this.peek(); return t.t === 'op' && t.v === v; }
  eatOp(v) { if (this.isOp(v)) { this.pos++; return true; } return false; }
  expectOp(v) {
    if (!this.eatOp(v)) {
      const t = this.peek();
      if (t.t === 'eof') {
        const pos = (v === ')' || v === ']' || v === '}') && this.openStack.length
          ? this.openStack[this.openStack.length - 1]
          : t.pos;
        throw new CalcError(ERROR_CODES.UNBALANCED, `Expected '${v}' but reached the end of the expression`, { position: pos });
      }
      throw new CalcError(ERROR_CODES.UNEXPECTED_TOKEN, `Expected '${v}' but found '${t.v}'`, { position: t.pos });
    }
  }
  parse() {
    const e = this.parseRelation();
    const t = this.peek();
    if (t.t !== 'eof') {
      if (t.t === 'op' && t.v === ')') throw new CalcError(ERROR_CODES.UNBALANCED, 'Unbalanced parenthesis', { position: t.pos });
      throw new CalcError(ERROR_CODES.UNEXPECTED_TOKEN, `Unexpected token '${t.v}'`, { position: t.pos });
    }
    return e;
  }
  parseRelation() {
    const left = this.parseBitOr();
    const t = this.peek();
    if (t.t === 'op' && ['=', '==', '<', '>', '<=', '>=', '!='].includes(t.v)) {
      this.pos++;
      const right = this.parseBitOr();
      if (t.v === '=' || t.v === '==') return { op: 'eq', left, right };
      const name = t.v === '!=' ? '!=' : t.v;
      return { op: 'cmp', name, left, right };
    }
    return left;
  }
  isWordOperator(names) {
    const t = this.peek();
    return t.t === 'id' && names.includes(t.v.toLowerCase());
  }
  parseBitOr() {
    let left = this.parseBitXor();
    while (this.isWordOperator(['or'])) {
      this.pos++;
      const right = this.parseBitXor();
      left = { op: 'bit', name: 'or', args: [left, right] };
    }
    return left;
  }
  parseBitXor() {
    let left = this.parseBitAnd();
    while (this.isWordOperator(['xor'])) {
      this.pos++;
      const right = this.parseBitAnd();
      left = { op: 'bit', name: 'xor', args: [left, right] };
    }
    return left;
  }
  parseBitAnd() {
    let left = this.parseShift();
    while (this.isWordOperator(['and'])) {
      this.pos++;
      const right = this.parseShift();
      left = { op: 'bit', name: 'and', args: [left, right] };
    }
    return left;
  }
  parseShift() {
    let left = this.parseAdd();
    while (this.isWordOperator(['shl', 'shr', 'rol', 'ror'])) {
      const name = this.next().v.toLowerCase();
      const right = this.parseAdd();
      left = { op: 'bit', name, args: [left, right] };
    }
    return left;
  }
  parseAdd() {
    let left = this.parseMul();
    while (true) {
      if (this.isOp('+')) {
        this.pos++;
        const right = this.parseMul();
        left = left.op === 'add' ? { op: 'add', args: [...left.args, right] } : { op: 'add', args: [left, right] };
      } else if (this.isOp('-')) {
        this.pos++;
        const right = this.parseMul();
        left = left.op === 'add' ? { op: 'add', args: [...left.args, { op: 'mul', args: [eqQ(-1n), right] }] } : { op: 'add', args: [left, { op: 'mul', args: [eqQ(-1n), right] }] };
      } else break;
    }
    return left;
  }
  parseMul() {
    const leftAssoc = !!(this.ctx && this.ctx.implicitMultiplication === 'left');
    const operand = () => (leftAssoc ? this.parseUnary() : this.parseImplicit());
    let left = operand();
    while (true) {
      if (this.isOp('*')) {
        this.pos++;
        const right = operand();
        left = left.op === 'mul' ? { op: 'mul', args: [...left.args, right] } : { op: 'mul', args: [left, right] };
      } else if (this.isOp('/')) {
        this.pos++;
        const right = operand();
        left = { op: 'div', args: [left, right] };
      } else if (this.isOp('∠')) {
        this.pos++;
        const angle = this.parseImplicit();
        left = { op: 'call', name: 'polar', args: [left, angle] };
      } else if (leftAssoc && this.startsPrimary(this.peek())) {
        const right = this.parseUnary();
        left = left.op === 'mul' ? { op: 'mul', args: [...left.args, right] } : { op: 'mul', args: [left, right] };
      } else if (this.peek().t === 'id' && ['mod', 'nCr', 'nPr', 'ncr', 'npr'].includes(this.peek().v) && !(this.peek(1).t === 'op' && this.peek(1).v === '(')) {
        const op = this.next().v;
        const right = operand();
        const name = op.toLowerCase() === 'mod' ? 'mod' : (op.toLowerCase() === 'ncr' ? 'nCr' : 'nPr');
        left = { op: 'call', name, args: [left, right] };
      } else break;
    }
    return left;
  }
  startsPrimary(t) {
    if (!t) return false;
    if (t.t === 'num') return true;
    if (t.t === 'id') {
      if (['mod', 'nCr', 'nPr', 'ncr', 'npr', 'and', 'or', 'xor', 'not', 'shl', 'shr', 'rol', 'ror'].includes(t.v.toLowerCase())) return false;
      return true;
    }
    if (t.t === 'op' && ['(', '[', '√', '∛'].includes(t.v)) return true;
    if (t.t === 'op' && t.v === '|' && !this.stopAtBar) return true;
    return false;
  }
  parseImplicit() {
    let left = this.parseUnary();
    while (this.startsPrimary(this.peek())) {
      const right = this.parseUnary();
      left = left.op === 'mul' ? { op: 'mul', args: [...left.args, right] } : { op: 'mul', args: [left, right] };
    }
    return left;
  }
  parseUnary() {
    if (this.isOp('-')) { this.pos++; return { op: 'mul', args: [eqQ(-1n), this.parseUnary()] }; }
    if (this.isOp('+')) { this.pos++; return this.parseUnary(); }
    if (this.peek().t === 'id' && this.peek().v.toLowerCase() === 'not') {
      this.pos++;
      return { op: 'bit', name: 'not', args: [this.parseUnary()] };
    }
    if (this.isOp('√')) { this.pos++; return { op: 'call', name: 'sqrt', args: [this.parseUnary()] }; }
    if (this.isOp('∛')) { this.pos++; return { op: 'call', name: 'cbrt', args: [this.parseUnary()] }; }
    return this.parsePower();
  }
  parsePower() {
    const base = this.parsePostfix();
    if (this.isOp('^')) {
      this.pos++;
      const exp = this.parseUnary();
      return { op: 'pow', base, exp };
    }
    return base;
  }
  parsePostfix() {
    let e = this.parsePrimary();
    while (true) {
      if (this.isOp('!')) { this.pos++; e = { op: 'fact', arg: e }; }
      else if (this.isOp('%')) { this.pos++; e = { op: 'mul', args: [e, eqQ(1n, 100n)] }; }
      else if (this.isOp('°') || this.isOp('∘')) { this.pos++; e = { op: 'call', name: 'deg', args: [e] }; }
      else break;
    }
    return e;
  }
  parseArgs() {
    const openTok = this.peek();
    this.expectOp('(');
    this.openStack.push(openTok.pos);
    const args = [];
    if (this.eatOp(')')) { this.openStack.pop(); return args; }
    while (true) {
      args.push(this.parseRelation());
      if (this.eatOp(',')) continue;
      this.expectOp(')');
      this.openStack.pop();
      break;
    }
    return args;
  }
  parsePrimary() {
    const t = this.peek();
    if (t.t === 'num') {
      this.pos++;
      return { op: 'q', n: t.v.n, d: t.v.d };
    }
    if (t.t === 'id') {
      this.pos++;
      const name = t.v;
      const lower = name.toLowerCase();
      if (lower === 'infinity' || lower === 'inf') return { op: 'const', name: 'infinity' };
      const isLocalFn = this.ctx.functions && Object.prototype.hasOwnProperty.call(this.ctx.functions, name);
      const isLocalVar = this.ctx.variables && Object.prototype.hasOwnProperty.call(this.ctx.variables, name);
      const isConst = isConstantName(name) && !isLocalVar;
      const isFn = FUNCTION_SET.has(lower) || isLocalFn;
      if (this.isOp('(')) {
        if (!isFn && !isConst && !isLocalVar) {
          // Unknown callable — report at evaluation time so the message names it.
          const args = this.parseArgs();
          return { op: 'call', name, args, pos: t.pos };
        }
        if (isFn) {
          const args = this.parseArgs();
          return { op: 'call', name, args, pos: t.pos };
        }
        // constant or variable followed by parentheses: implicit multiplication
        const args = this.parseArgs();
        const base = isConst ? { op: 'const', name: canonicalConstant(name) } : { op: 'var', name };
        if (args.length === 0) return base;
        return { op: 'mul', args: [base, ...args] };
      }
      if (isFn) {
        // Function application without parentheses binds to the next unary expression.
        const arg = this.parseUnary();
        return { op: 'call', name, args: [arg], pos: t.pos };
      }
      if (isLocalVar) return { op: 'var', name };
      if (isConst) return { op: 'const', name: canonicalConstant(name) };
      return { op: 'var', name };
    }
    if (this.isOp('(')) {
      const openPos = t.pos;
      this.pos++;
      this.openStack.push(openPos);
      const e = this.parseRelation();
      this.expectOp(')');
      this.openStack.pop();
      return e;
    }
    if (this.isOp('[')) {
      return this.parseBracket();
    }
    if (this.isOp('|')) {
      const barPos = t.pos;
      this.pos++;
      this.stopAtBar += 1;
      const e = this.parseRelation();
      this.stopAtBar -= 1;
      if (!this.isOp('|')) {
        if (this.peek().t === 'eof') throw new CalcError(ERROR_CODES.UNBALANCED, 'Unbalanced absolute-value bars', { position: barPos });
        throw new CalcError(ERROR_CODES.UNEXPECTED_TOKEN, `Expected '|' but found '${this.peek().v}'`, { position: this.peek().pos });
      }
      this.pos++;
      return { op: 'call', name: 'abs', args: [e] };
    }
    if (t.t === 'eof') {
      const pos = this.openStack.length ? this.openStack[this.openStack.length - 1] : t.pos;
      throw new CalcError(ERROR_CODES.SYNTAX, 'Unexpected end of expression', { position: pos });
    }
    throw new CalcError(ERROR_CODES.UNEXPECTED_TOKEN, `Unexpected token '${t.v}'`, { position: t.pos });
  }
  parseBracket() {
    this.expectOp('[');
    if (this.eatOp(']')) return { op: 'vector', items: [] };
    const rows = [];
    let row = [];
    while (true) {
      const item = this.parseRelation();
      row.push(item);
      if (this.eatOp(',')) {
        if (this.isOp(']')) { this.pos++; break; }
        continue;
      }
      if (this.eatOp(';')) {
        rows.push(row);
        row = [];
        continue;
      }
      this.expectOp(']');
      break;
    }
    rows.push(row);
    if (rows.length === 1) {
      const items = rows[0];
      // Nested vectors form a matrix when every item is a vector of equal length.
      if (items.length > 0 && items.every(x => x.op === 'vector') && items.every(x => x.items.length === items[0].items.length)) {
        return { op: 'matrix', rows: items.map(x => x.items) };
      }
      return { op: 'vector', items };
    }
    // Rectangular check
    const width = rows[0].length;
    for (const r of rows) if (r.length !== width) throw new CalcError(ERROR_CODES.DIMENSION, 'Matrix rows must have the same number of entries');
    return { op: 'matrix', rows };
  }
}

// Split a source string at top-level separators (respecting (), [], {} and bars-free contexts).
function splitTopLevel(src, separators) {
  const out = [];
  let depth = 0;
  let current = '';
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (ch === '(' || ch === '[' || ch === '{') depth++;
    else if (ch === ')' || ch === ']' || ch === '}') depth--;
    if (depth === 0 && separators.includes(ch)) {
      out.push(current);
      current = '';
      continue;
    }
    current += ch;
  }
  out.push(current);
  return out;
}

function stripOuterParens(s) {
  let t = s.trim();
  while (t.startsWith('(') && t.endsWith(')')) {
    let depth = 0;
    let ok = true;
    for (let i = 0; i < t.length; i++) {
      if (t[i] === '(') depth++;
      else if (t[i] === ')') { depth--; if (depth === 0 && i !== t.length - 1) { ok = false; break; } }
    }
    if (!ok) break;
    t = t.slice(1, -1).trim();
  }
  return t;
}

function preprocessSpecial(src) {
  let s = src.trim();
  // Integral with script bounds: ∫_0^1 x^2 dx
  if (s.startsWith('∫')) {
    let rest = s.slice(1).trim();
    let lower = null, upper = null;
    const readScript = (prefix) => {
      if (!rest.startsWith(prefix)) return null;
      rest = rest.slice(1).trim();
      if (rest.startsWith('{')) {
        const end = rest.indexOf('}');
        if (end < 0) throw new CalcError(ERROR_CODES.UNBALANCED, 'Unbalanced braces in integral bounds');
        const val = rest.slice(1, end);
        rest = rest.slice(end + 1).trim();
        return val;
      }
      if (rest.startsWith('(')) {
        let depth = 0, end = -1;
        for (let i = 0; i < rest.length; i++) {
          if (rest[i] === '(') depth++;
          else if (rest[i] === ')') { depth--; if (depth === 0) { end = i; break; } }
        }
        if (end < 0) throw new CalcError(ERROR_CODES.UNBALANCED, 'Unbalanced parenthesis in integral bounds');
        const val = rest.slice(1, end);
        rest = rest.slice(end + 1).trim();
        return val;
      }
      const m = /^[^\s^]+/.exec(rest);
      if (!m) return null;
      rest = rest.slice(m[0].length).trim();
      return m[0];
    };
    lower = readScript('_');
    upper = readScript('^');
    const m = /^([\s\S]+?)\s*d\s*([A-Za-z])\s*$/.exec(rest);
    if (!m) {
      if (lower === null && upper === null) {
        return `integrate(${rest})`;
      }
      throw new CalcError(ERROR_CODES.SYNTAX, 'Could not read the integration variable; write it as dx at the end');
    }
    const body = stripOuterParens(m[1]);
    const variable = m[2];
    if (lower !== null && upper !== null) return `integrate((${body}), ${variable}, (${stripOuterParens(lower)}), (${stripOuterParens(upper)}))`;
    return `integrate((${body}), ${variable})`;
  }
  if (s.startsWith('∑') || s.startsWith('∏')) {
    const isSum = s.startsWith('∑');
    let rest = s.slice(1).trim();
    let lower = null, upper = null;
    const readScript = (prefix) => {
      if (!rest.startsWith(prefix)) return null;
      rest = rest.slice(1).trim();
      if (rest.startsWith('{')) {
        const end = rest.indexOf('}');
        if (end < 0) throw new CalcError(ERROR_CODES.UNBALANCED, 'Unbalanced braces');
        const val = rest.slice(1, end);
        rest = rest.slice(end + 1).trim();
        return val;
      }
      const m = /^[^\s^]+/.exec(rest);
      if (!m) return null;
      rest = rest.slice(m[0].length).trim();
      return m[0];
    };
    lower = readScript('_');
    upper = readScript('^');
    if (lower && lower.includes('=')) {
      const idx = lower.indexOf('=');
      const variable = lower.slice(0, idx).trim();
      const start = lower.slice(idx + 1).trim();
      const fn = isSum ? 'sum' : 'product';
      return `${fn}((${rest}), ${variable}, (${start}), (${upper || 'infinity'}))`;
    }
    throw new CalcError(ERROR_CODES.SYNTAX, 'Expected a lower bound such as k=1');
  }
  // Derivative operator: d/dx (...) or d^2/dx^2 (...)
  const dm = /^(?:d|∂)\s*(?:\^\s*(\d+))?\s*\/\s*(?:d|∂)\s*([A-Za-z])(?:\s*\^\s*(\d+))?\s*([\s\S]+)$/.exec(s);
  if (dm) {
    const order1 = dm[1] ? parseInt(dm[1], 10) : 1;
    const order2 = dm[3] ? parseInt(dm[3], 10) : 1;
    const order = Math.max(order1, order2);
    const variable = dm[2];
    const body = stripOuterParens(dm[4]);
    return order === 1 ? `diff((${body}), ${variable})` : `diff((${body}), ${variable}, ${order})`;
  }
  return s;
}

function parsePlain(src, ctx) {
  let prepared = preprocessSpecial(normalizeUnicodeInput(src));
  prepared = prepared.replace(/\^\s*(?:\{\s*(?:∘|\\circ)\s*\}|∘)/g, '°');
  // Textbook power notation: sin^2(x) is written after superscript normalisation as sin^(2)(x).
  prepared = prepared.replace(/\b(sin|cos|tan|cot|sec|csc|ln|log|log2|log10)\^\((\d+)\)\(([^()]*)\)/g, '($1($3))^($2)');
  const tokens = tokenize(prepared, ctx);
  const parser = new Parser(tokens, ctx);
  return parser.parse();
}

// ---------------------------------------------------------------------------
// Editor AST bridge (app/js/core/ast.js document or node)
// ---------------------------------------------------------------------------
function astPlainText(node) {
  if (!node) return '';
  if (typeof node === 'string') return node;
  if (Array.isArray(node)) return node.map(astPlainText).join('');
  switch (node.type) {
    case 'char': return String(node.value ?? node.char ?? '');
    case 'text': return String(node.text ?? '');
    case 'space': return ' ';
    case 'template': {
      if (node.template === 'scripts') {
        const [base, sub, sup] = node.slots || [];
        let s = astPlainText(base);
        if (sub && sub.length) s += '_' + astPlainText(sub);
        if (sup && sup.length) s += '^' + astPlainText(sup);
        return s;
      }
      return (node.slots || []).map(astPlainText).join('');
    }
    default: return '';
  }
}

function astNodeToSource(node) {
  if (!node) return '';
  if (typeof node === 'string') return node;
  if (Array.isArray(node)) return childrenToSource(node);
  switch (node.type) {
    case 'char': {
      const v = String(node.value ?? node.char ?? '');
      if (v === '×' || v === '·' || v === '⋅') return '*';
      if (v === '÷') return '/';
      if (v === '−' || v === '–') return '-';
      if (v === '≤') return '<=';
      if (v === '≥') return '>=';
      if (v === '≠') return '!=';
      if (v === 'π') return 'pi';
      if (v === '√') return 'sqrt';
      return v;
    }
    case 'text': return String(node.text ?? '');
    case 'space': return ' ';
    case 'template': return templateNodeToSource(node);
    case 'matrix': {
      const rows = (node.rows || []).map(r => (Array.isArray(r) ? r : (r.cells || [])));
      const body = rows.map(cells => `[${cells.map(c => astNodeToSource(c)).join(', ')}]`).join(', ');
      return `[${body}]`;
    }
    case 'fence': {
      const props = node.props || {};
      const inner = astNodeToSource((node.slots || [[]])[0] || []);
      const left = props.left || '(', right = props.right || ')';
      if (left === '|' && right === '|') return `abs(${inner})`;
      return `(${inner})`;
    }
    case 'accent': case 'overunder': case 'box': case 'strike': {
      const slots = node.slots || [];
      return astNodeToSource(slots[0] || []);
    }
    case 'arrow': {
      const slots = node.slots || [];
      return astNodeToSource(slots[0] || []);
    }
    default:
      throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Unsupported equation element: ${node.type}`);
  }
}

function templateNodeToSource(node) {
  const name = node.template;
  const slots = node.slots || [];
  const props = node.props || {};
  const conv = (slot) => astNodeToSource(slot || []);
  switch (name) {
    case 'frac':
      return `((${conv(slots[0])})/(${conv(slots[1])}))`;
    case 'root': {
      const radicand = conv(slots[0]);
      const hasIndex = props.index || (slots[1] && slots[1].length > 0);
      if (hasIndex) return `nthroot((${radicand}), (${conv(slots[1])}))`;
      return `sqrt(${radicand})`;
    }
    case 'sqrt':
      return `sqrt(${conv(slots[0])})`;
    case 'scripts': {
      const baseSrc = conv(slots[0]);
      const subSrc = conv(slots[1] || []);
      const supSrc = conv(slots[2] || []);
      const supPlain = astPlainText(slots[2] || []).trim();
      if (supPlain === '∘' || supPlain === '°' || supPlain === '\\circ') return `${baseSrc}°`;
      const baseText = astPlainText(slots[0] || []).trim();
      if (subSrc && !supSrc && /^[A-Za-z]$/.test(baseText) && /^[A-Za-z0-9]+$/.test(subSrc.trim())) {
        return `${baseText}_${subSrc.trim()}`;
      }
      let out = `(${baseSrc})`;
      if (supSrc) out += `^(${supSrc})`;
      if (subSrc) out += `_(${subSrc})`;
      return out;
    }
    case 'nary': {
      const op = props.op || '∑';
      const body = conv(slots[0]);
      const lower = conv(slots[1] || []);
      const upper = conv(slots[2] || []);
      if (op === '∫' || op === '∬' || op === '∭' || op === '∮') {
        const m = /d\s*([A-Za-z])\s*$/.exec(body);
        let variable = 'x';
        let integrand = body;
        if (m) { variable = m[1]; integrand = body.slice(0, m.index); }
        if (lower && upper) return `integrate((${integrand}), ${variable}, (${lower}), (${upper}))`;
        return `integrate((${integrand}), ${variable})`;
      }
      if (op === '∑' || op === '∏') {
        let variable = 'k';
        let start = '0';
        if (lower) {
          const eq = lower.indexOf('=');
          if (eq >= 0) { variable = lower.slice(0, eq).trim(); start = lower.slice(eq + 1).trim(); }
        }
        const fn = op === '∑' ? 'sum' : 'product';
        return `${fn}((${body}), ${variable}, (${start}), (${upper || 'infinity'}))`;
      }
      throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Unsupported large operator: ${op}`);
    }
    case 'binom':
      return `nCr((${conv(slots[0])}), (${conv(slots[1])}))`;
    case 'fence': {
      const inner = conv(slots[0]);
      const left = props.left || '(', right = props.right || ')';
      if (left === '|' && right === '|') return `abs(${inner})`;
      return `(${inner})`;
    }
    case 'accent': case 'overunder': case 'box': case 'strike': case 'arrow':
      return conv(slots[0]);
    case 'abs':
      return `abs(${conv(slots[0])})`;
    default:
      if (slots.length) return conv(slots[0]);
      throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Unsupported template: ${name}`);
  }
}

function derivativeFracInfo(node) {
  if (!node || node.type !== 'template' || node.template !== 'frac') return null;
  const slots = node.slots || [];
  const num = astPlainText(slots[0] || []).replace(/\s+/g, '');
  const den = astPlainText(slots[1] || []).replace(/\s+/g, '');
  let order = 1;
  let numMatch = /^(?:d|∂)(?:\^?\(?(\d+)\)?)?$/.exec(num);
  if (!numMatch) return null;
  if (numMatch[1]) order = parseInt(numMatch[1], 10);
  let varm = /^(?:d|∂)([A-Za-z])(?:\^?\(?(\d+)\)?)?$/.exec(den);
  if (!varm) return null;
  if (varm[2]) order = Math.max(order, parseInt(varm[2], 10));
  return { variable: varm[1], order };
}

function gatherDerivativeArgument(children, start) {
  const node = children[start];
  if (!node) throw new CalcError(ERROR_CODES.SYNTAX, 'Derivative operator is missing its argument');
  if (node.type === 'char' && (node.value === '(' || node.value === '[')) {
    const open = node.value;
    const close = open === '(' ? ')' : ']';
    let depth = 1;
    let j = start + 1;
    while (j < children.length && depth > 0) {
      const c = children[j];
      if (c.type === 'char' && c.value === open) depth++;
      else if (c.type === 'char' && c.value === close) depth--;
      if (depth === 0) break;
      j++;
    }
    if (depth !== 0) throw new CalcError(ERROR_CODES.UNBALANCED, 'Unbalanced parenthesis after the derivative operator');
    const inner = childrenToSource(children.slice(start + 1, j));
    return { src: `(${inner})`, nextIndex: j + 1 };
  }
  if (node.type === 'fence') {
    return { src: astNodeToSource(node), nextIndex: start + 1 };
  }
  if (node.type === 'template' && node.template === 'fence') {
    return { src: templateNodeToSource(node), nextIndex: start + 1 };
  }
  if (node.type === 'text' && node.role === 'function' && children[start + 1]) {
    const arg = children[start + 1];
    const argSrc = astNodeToSource(arg);
    return { src: `${node.text}(${argSrc})`, nextIndex: start + 2 };
  }
  return { src: astNodeToSource(node), nextIndex: start + 1 };
}

function childrenToSource(children) {
  let out = '';
  for (let i = 0; i < children.length; i++) {
    const node = children[i];
    const deriv = derivativeFracInfo(node);
    if (deriv) {
      const gathered = gatherDerivativeArgument(children, i + 1);
      const argSrc = gathered.src;
      i = gathered.nextIndex - 1;
      out += deriv.order === 1 ? ` diff((${argSrc}), ${deriv.variable}) ` : ` diff((${argSrc}), ${deriv.variable}, ${deriv.order}) `;
      continue;
    }
    if (node && node.type === 'template' && node.template === 'scripts') {
      const baseSlot = node.slots && node.slots[0] ? node.slots[0] : [];
      const basePlain = baseSlot.map(x => String((x && (x.value ?? x.text)) ?? '')).join('');
      if (/^\d+$/.test(basePlain)) {
        const m = /(\d+)$/.exec(out);
        if (m) {
          out = out.slice(0, m.index);
          const merged = { ...node, slots: [[{ type: 'char', value: m[1] + basePlain, role: 'number' }], ...node.slots.slice(1)] };
          out += astNodeToSource(merged);
          continue;
        }
      }
    }
    out += astNodeToSource(node);
  }
  return out;
}

function astToSource(input) {
  if (typeof input === 'string') return input;
  if (!input) return '';
  let doc = input;
  if (doc.doc && doc.doc.type === 'math') doc = doc.doc;
  if (Array.isArray(doc)) return childrenToSource(doc);
  if (doc.type === 'math') return childrenToSource(doc.children || []);
  if (doc.type === 'row') return childrenToSource(doc.children || []);
  return astNodeToSource(doc);
}

export function parseInput(input, options = {}) {
  const ctx = makeContext(options);
  if (input && typeof input === 'object' && !Array.isArray(input) && input.latex && !input.type) {
    return parseSourceToExpr(String(input.latex), ctx);
  }
  if (input && typeof input === 'object') {
    const src = astToSource(input);
    return parseSourceToExpr(src, ctx);
  }
  return parseSourceToExpr(String(input ?? ''), ctx);
}


function parseSourceToExpr(src, ctx) {
  let s = String(src ?? '').trim();
  if (!s) throw new CalcError(ERROR_CODES.SYNTAX, 'Empty expression');
  if (looksLikeLatex(s)) {
    let ast;
    try {
      ast = parseLatex(s).doc;
    } catch (err) {
      throw new CalcError(ERROR_CODES.SYNTAX, `Could not parse LaTeX: ${err.message || err}`);
    }
    return parsePlain(astToSource(ast), ctx);
  }
  return parsePlain(s, ctx);
}

// ---------------------------------------------------------------------------
// Evaluation context
// ---------------------------------------------------------------------------
function normalizeAngleMode(mode) {
  const m = String(mode || 'rad').toLowerCase();
  if (m === 'deg' || m === 'degree' || m === 'degrees') return 'deg';
  if (m === 'grad' || m === 'gradian' || m === 'gradians') return 'grad';
  return 'rad';
}

function coerceOptionValue(v) {
  if (v && typeof v === 'object' && v.k) return v;
  if (typeof v === 'bigint') return Q(v);
  if (typeof v === 'number') {
    if (Number.isInteger(v)) return Q(BigInt(v));
    return fromDecimalString(String(v));
  }
  if (typeof v === 'string') {
    const e = parsePlain(v, {});
    return evalExpr(e, { angleMode: 'rad', complex: true, variables: {}, functions: {} });
  }
  if (Array.isArray(v)) {
    const items = v.map(coerceOptionValue);
    if (items.length && items.every(x => x.k === 'v')) {
      return { k: 'm', rows: items.map(x => x.items) };
    }
    return { k: 'v', items };
  }
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Unsupported variable value');
}

function makeContext(options = {}) {
  const ctx = {
    angleMode: normalizeAngleMode(options.angleMode),
    complex: options.complex !== false,
    precision: Number.isFinite(options.precision) ? Math.max(1, Math.min(10000, Math.trunc(options.precision))) : 12,
    numberFormat: ['normal', 'scientific', 'engineering'].includes(options.numberFormat ?? options.format) ? (options.numberFormat ?? options.format) : 'normal',
    rounding: normalizeRoundingOption(options.rounding),
    exact: options.exact !== false,
    base: ['dec', 'bin', 'oct', 'hex'].includes(String(options.base ?? 'dec').toLowerCase()) ? String(options.base ?? 'dec').toLowerCase() : 'dec',
    wordSize: Number.isInteger(options.wordSize) && options.wordSize > 0 && options.wordSize <= 65536 ? options.wordSize : 32,
    variables: {},
    functions: {},
    seed: Number.isFinite(options.seed) ? (options.seed >>> 0) : 20240501,
    rngState: 0,
    realRoots: options.realRoots === true,
    implicitMultiplication: options.implicitMultiplication === 'left' ? 'left' : 'standard',
  };
  ctx.rngState = ctx.seed >>> 0;
  if (options.variables && typeof options.variables === 'object') {
    for (const [name, val] of Object.entries(options.variables)) {
      ctx.variables[name] = coerceOptionValue(val);
    }
  }
  if (options.functions && typeof options.functions === 'object') {
    for (const [name, def] of Object.entries(options.functions)) {
      if (def && typeof def === 'object' && Array.isArray(def.params)) {
        const body = typeof def.body === 'string' ? parsePlain(def.body, ctx) : def.body;
        ctx.functions[name] = { params: def.params.map(String), body };
      } else if (typeof def === 'string') {
        const m = /^\s*\(?([A-Za-z][A-Za-z0-9_,\s]*)\)?\s*(?:=|=>)\s*([\s\S]+)$/.exec(def);
        if (m) {
          const params = m[1].split(',').map(s => s.trim()).filter(Boolean);
          ctx.functions[name] = { params, body: parsePlain(m[2], ctx) };
        }
      }
    }
  }
  return ctx;
}

function evalConst(name, ctx) {
  const key = canonicalConstant(name) || name;
  if (key === 'infinity') return F(Infinity);
  const meta = CONSTANTS[key];
  if (!meta) throw new CalcError(ERROR_CODES.UNDEFINED_SYMBOL, `Undefined symbol: ${name}`);
  if (meta.imaginary) {
    if (!ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Complex numbers are disabled');
    return G(B0, B1, B1);
  }
  return S({ op: 'const', name: key });
}

function valueFromExpr(e) {
  const s = simplifyExpr(e);
  if (s.op === 'q') return Q(s.n, s.d);
  if (s.op === 'f') return F(s.v);
  return S(s);
}

// ---------------------------------------------------------------------------
// Roots and powers on values
// ---------------------------------------------------------------------------
function rootExactQ(q, n, ctx) {
  // n: BigInt >= 1; returns Value
  const nNum = Number(n);
  if (q.n === B0) return Qzero();
  if (n === 1n) return q;
  if (q.n < B0) {
    if (n % 2n === 1n) return negV(rootExactQ(Q(-q.n, q.d), n, ctx));
    if (!ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Even root of a negative number requires complex mode');
    if (n === 2n) {
      // Exact Gaussian when the magnitude is a perfect square.
      const mag = rootExactQ(Q(-q.n, q.d), 2n, ctx);
      if (mag.k === 'q') return G(B0, mag.n, mag.d);
      return valueFromExpr(simplifyMul([{ op: 'const', name: 'i' }, numToExpr(mag)]));
    }
    return complexToValue(cPow({ re: ratToNumber(q), im: 0 }, { re: 1 / nNum, im: 0 }));
  }
  if (n === 2n) {
    const rn = perfectSqrtB(q.n);
    const rd = perfectSqrtB(q.d);
    if (rn !== null && rd !== null) return Q(rn, rd);
    // Pull out square factors from small integers.
    const extract = (val) => {
      let out = B1, rest = B1, tmp = val;
      for (let p = 2n; p * p <= tmp && p < 100000n; p += (p === 2n ? 1n : 2n)) {
        if (tmp % p === 0n) {
          let count = 0n;
          while (tmp % p === 0n) { tmp /= p; count += 1n; }
          out *= powB(p, count / 2n);
          if (count % 2n === 1n) rest *= p;
        }
      }
      if (tmp > 1n) rest *= tmp;
      return [out, rest];
    };
    const [on, rn2] = extract(q.n);
    const [od, rd2] = extract(q.d);
    if (rn2 === 1n && rd2 === 1n) return Q(on, od);
    const coeff = Q(on, od * rd2);
    const rad = Q(rn2 * rd2, 1n);
    const radExpr = simplifyCall('sqrt', [{ op: 'q', n: rad.n, d: rad.d }]);
    if (coeff.n === 1n && coeff.d === 1n) return valueFromExpr(radExpr);
    return valueFromExpr(simplifyMul([{ op: 'q', n: coeff.n, d: coeff.d }, radExpr]));
  }
  const rn = perfectRootB(q.n, n);
  const rd = perfectRootB(q.d, n);
  if (rn !== null && rd !== null) return Q(rn, rd);
  return valueFromExpr({ op: 'call', name: 'nthroot', args: [{ op: 'q', n: q.n, d: q.d }, { op: 'q', n, d: 1n }] });
}

function rootV(a, nVal, ctx) {
  const nQ = nVal.k === 'q' ? nVal : (nVal.k === 'f' && Number.isInteger(nVal.v) ? Qint(nVal.v) : null);
  if (!nQ || nQ.d !== 1n || nQ.n <= 0n) throw new CalcError(ERROR_CODES.INVALID_ARGUMENT, 'Root index must be a positive integer');
  const n = nQ.n;
  if (a.k === 'q') return rootExactQ(a, n, ctx);
  if (a.k === 'f') {
    if (n === 2n) {
      if (a.v >= 0) return F(Math.sqrt(a.v));
      if (!ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Square root of a negative number requires complex mode');
      return C(0, Math.sqrt(-a.v));
    }
    if (a.v >= 0 || n % 2n === 1n) {
      const r = a.v < 0 ? -Math.pow(-a.v, 1 / Number(n)) : Math.pow(a.v, 1 / Number(n));
      return F(r);
    }
    if (!ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Even root of a negative number requires complex mode');
    return complexToValue(cPow({ re: a.v, im: 0 }, { re: 1 / Number(n), im: 0 }));
  }
  if (a.k === 'g' || a.k === 'c') {
    const z = toComplexFloat(a);
    if (n === 2n) return complexToValue(cSqrt(z));
    return complexToValue(cPow(z, { re: 1 / Number(n), im: 0 }));
  }
  if (a.k === 's') {
    if (n === 2n) return valueFromExpr(simplifyCall('sqrt', [a.e]));
    return valueFromExpr({ op: 'call', name: 'nthroot', args: [a.e, { op: 'q', n, d: 1n }] });
  }
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Cannot take a root of this value');
}

function powV(a, b, ctx) {
  if (a.k === 's' || b.k === 's') {
    return valueFromExpr(simplifyPow(numToExpr(a), numToExpr(b)));
  }
  if (b.k === 'g' || b.k === 'c') {
    if (!ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Complex exponents require complex mode');
    return complexToValue(cPow(toComplexFloat(a), toComplexFloat(b)));
  }
  if (b.k === 'q' && b.d === 1n) {
    const n = b.n;
    if (a.k === 'q') {
      if (n === B0) return Qone();
      if (a.n === B0 && n < B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Zero cannot be raised to a negative power');
      if (n > 100000n || n < -100000n) throw new CalcError(ERROR_CODES.DOMAIN, 'The exponent is too large');
      return powQ(a, n);
    }
    if (a.k === 'g') return powG(a, n);
    if (a.k === 'f') {
      if (a.v < 0 && !Number.isInteger(Number(n)) && !ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'A negative base requires complex mode');
      return F(Math.pow(a.v, Number(n)));
    }
    if (a.k === 'c') {
      return complexToValue(cPow({ re: a.re, im: a.im }, { re: Number(n), im: 0 }));
    }
    if (a.k === 'm') return matrixPow(a, n, ctx);
  }
  if (a.k === 'q' && b.k === 'q') {
    if (b.d === 2n) {
      const root = rootV(a, Qint(2), ctx);
      if (b.n === 1n) return root;
      return powV(root, Q(b.n, 1n), ctx);
    }
    if (a.n >= B0) {
      const root = rootExactQ(a, b.d, ctx);
      if (root.k === 'q') return powV(root, Q(b.n, 1n), ctx);
      return complexToValue(cPow(toComplexFloat(a), { re: ratToNumber(b), im: 0 }));
    }
    // Negative base with non-integer rational exponent.
    if (ctx.realRoots && (b.d & 1n) === 1n) {
      const absA = Q(-a.n, a.d);
      const root = rootExactQ(absA, b.d, ctx);
      if (root.k === 'q') {
        const magnitude = powV(root, Q(b.n, 1n), ctx);
        return (b.n & 1n) === 1n ? negV(magnitude) : magnitude;
      }
      const magnitude = Math.pow(ratToNumber(absA), ratToNumber(b));
      return F((b.n & 1n) === 1n ? -magnitude : magnitude);
    }
    if (!ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'A negative base requires complex mode');
    return complexToValue(cPow(toComplexFloat(a), { re: ratToNumber(b), im: 0 }));
  }
  if (a.k === 'f' && b.k === 'f') {
    if (a.v < 0 && !Number.isInteger(b.v)) {
      if (!ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'A negative base requires complex mode');
      return complexToValue(cPow({ re: a.v, im: 0 }, { re: b.v, im: 0 }));
    }
    return F(Math.pow(a.v, b.v));
  }
  if (a.k === 'f' && b.k === 'q' && a.v < 0 && ctx.realRoots && (b.d & 1n) === 1n) {
    const magnitude = Math.pow(-a.v, ratToNumber(b));
    return F((b.n & 1n) === 1n ? -magnitude : magnitude);
  }
  if ((a.k === 'g' || a.k === 'c' || a.k === 'f') && (b.k === 'f' || b.k === 'q')) {
    const z = toComplexFloat(a);
    const w = toComplexFloat(b);
    return complexToValue(cPow(z, w));
  }
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Unsupported power operation');
}

// ---------------------------------------------------------------------------
// Matrices and vectors
// ---------------------------------------------------------------------------
function asMatrixRows(v) {
  if (v.k === 'm') return v.rows;
  if (v.k === 'v') return v.items.map(x => [x]);
  throw new CalcError(ERROR_CODES.NOT_A_MATRIX || 'not_a_matrix', 'Expected a matrix');
}

function requireMatrix(v) {
  if (v.k !== 'm') throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Expected a matrix');
  return v.rows;
}

function matrixShape(rows) {
  const n = rows.length;
  const m = n ? rows[0].length : 0;
  for (const r of rows) if (r.length !== m) throw new CalcError(ERROR_CODES.DIMENSION, 'Matrix rows must have the same number of entries');
  return [n, m];
}

function matrixFromRows(rows) {
  matrixShape(rows);
  return { k: 'm', rows };
}

function scalarOpMatrix(a, b, op) {
  const fn = op === '+' ? addV : op === '-' ? subV : op === '*' ? mulV : divV;
  if (a.k === 'm' && isScalar(b)) return { k: 'm', rows: a.rows.map(r => r.map(x => fn(x, b))) };
  if (b.k === 'm' && isScalar(a)) return { k: 'm', rows: b.rows.map(r => r.map(x => fn(a, x))) };
  if (a.k === 'v' && isScalar(b)) return { k: 'v', items: a.items.map(x => fn(x, b)) };
  if (b.k === 'v' && isScalar(a)) return { k: 'v', items: b.items.map(x => fn(a, x)) };
  return null;
}

function matrixBinary(op, a, b, ctx) {
  if (op === 'add' || op === 'sub') {
    const fn = op === 'add' ? addV : subV;
    if (a.k === 'm' && b.k === 'm') {
      const [n, m] = matrixShape(a.rows);
      const [n2, m2] = matrixShape(b.rows);
      if (n !== n2 || m !== m2) throw new CalcError(ERROR_CODES.DIMENSION, 'Matrix dimensions do not match');
      return { k: 'm', rows: a.rows.map((r, i) => r.map((x, j) => fn(x, b.rows[i][j]))) };
    }
    if (a.k === 'v' && b.k === 'v') {
      if (a.items.length !== b.items.length) throw new CalcError(ERROR_CODES.DIMENSION, 'Vector dimensions do not match');
      return { k: 'v', items: a.items.map((x, i) => fn(x, b.items[i])) };
    }
    throw new CalcError(ERROR_CODES.DIMENSION, 'Cannot add these values');
  }
  if (op === 'div') {
    const res = scalarOpMatrix(a, b, '/') || scalarOpMatrix(b, a, '/');
    if (res) return res;
    throw new CalcError(ERROR_CODES.DIMENSION, 'Cannot divide these values');
  }
  if (op === 'mul') {
    if (isScalar(a) && isScalar(b)) return mulV(a, b);
    const sm = scalarOpMatrix(a, b, '*');
    if (sm) return sm;
    if (a.k === 'm' && b.k === 'm') {
      const [n, m] = matrixShape(a.rows);
      const [p, q] = matrixShape(b.rows);
      if (m !== p) throw new CalcError(ERROR_CODES.DIMENSION, `Cannot multiply ${n}x${m} by ${p}x${q} matrices`);
      const rows = [];
      for (let i = 0; i < n; i++) {
        const row = [];
        for (let j = 0; j < q; j++) {
          let acc = Qzero();
          for (let k = 0; k < m; k++) acc = addV(acc, mulV(a.rows[i][k], b.rows[k][j]));
          row.push(acc);
        }
        rows.push(row);
      }
      return { k: 'm', rows };
    }
    if (a.k === 'm' && b.k === 'v') {
      const [n, m] = matrixShape(a.rows);
      if (m !== b.items.length) throw new CalcError(ERROR_CODES.DIMENSION, 'Matrix and vector dimensions do not match');
      const items = [];
      for (let i = 0; i < n; i++) {
        let acc = Qzero();
        for (let k = 0; k < m; k++) acc = addV(acc, mulV(a.rows[i][k], b.items[k]));
        items.push(acc);
      }
      return { k: 'v', items };
    }
    if (a.k === 'v' && b.k === 'm') {
      const [n, m] = matrixShape(b.rows);
      if (a.items.length !== n) throw new CalcError(ERROR_CODES.DIMENSION, 'Vector and matrix dimensions do not match');
      const items = [];
      for (let j = 0; j < m; j++) {
        let acc = Qzero();
        for (let k = 0; k < n; k++) acc = addV(acc, mulV(a.items[k], b.rows[k][j]));
        items.push(acc);
      }
      return { k: 'v', items };
    }
    if (a.k === 'v' && b.k === 'v') {
      if (a.items.length !== b.items.length) throw new CalcError(ERROR_CODES.DIMENSION, 'Vector dimensions do not match');
      let acc = Qzero();
      for (let i = 0; i < a.items.length; i++) acc = addV(acc, mulV(a.items[i], b.items[i]));
      return acc;
    }
  }
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Unsupported operation on matrices or vectors');
}

function negateValue(a) {
  if (a.k === 'm') return { k: 'm', rows: a.rows.map(r => r.map(negV)) };
  if (a.k === 'v') return { k: 'v', items: a.items.map(negV) };
  return negV(a);
}

function matrixPow(a, n, ctx) {
  if (a.k !== 'm') throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Expected a square matrix');
  const [rows, cols] = matrixShape(a.rows);
  if (rows !== cols) throw new CalcError(ERROR_CODES.DIMENSION, 'Matrix power requires a square matrix');
  if (n === -1n) return matrixInverse(a);
  if (n < 0n) return matrixPow(matrixInverse(a), -n, ctx);
  let result = identityMatrix(rows);
  let base = a;
  let e = n;
  while (e > 0n) {
    if (e & 1n) result = matrixBinary('mul', result, base, ctx);
    base = matrixBinary('mul', base, base, ctx);
    e >>= 1n;
  }
  return result;
}

function identityMatrix(n) {
  const rows = [];
  for (let i = 0; i < n; i++) {
    const row = [];
    for (let j = 0; j < n; j++) row.push(i === j ? Qone() : Qzero());
    rows.push(row);
  }
  return { k: 'm', rows };
}

function matrixTranspose(a) {
  const rows = requireMatrix(a);
  const [n, m] = matrixShape(rows);
  const out = [];
  for (let j = 0; j < m; j++) {
    const row = [];
    for (let i = 0; i < n; i++) row.push(rows[i][j]);
    out.push(row);
  }
  return { k: 'm', rows: out };
}

function matrixTrace(a) {
  const rows = requireMatrix(a);
  const [n, m] = matrixShape(rows);
  if (n !== m) throw new CalcError(ERROR_CODES.DIMENSION, 'Trace requires a square matrix');
  let acc = Qzero();
  for (let i = 0; i < n; i++) acc = addV(acc, rows[i][i]);
  return acc;
}

function matrixDet(a) {
  const rows = requireMatrix(a).map(r => r.slice());
  const [n, m] = matrixShape(rows);
  if (n !== m) throw new CalcError(ERROR_CODES.DIMENSION, 'Determinant requires a square matrix');
  let sign = 1n;
  let det = Qone();
  for (let col = 0; col < n; col++) {
    let pivot = -1;
    for (let r = col; r < n; r++) if (!isZeroVal(rows[r][col])) { pivot = r; break; }
    if (pivot < 0) return Qzero();
    if (pivot !== col) {
      const tmp = rows[pivot]; rows[pivot] = rows[col]; rows[col] = tmp;
      sign = -sign;
    }
    const pv = rows[col][col];
    det = mulV(det, pv);
    for (let r = col + 1; r < n; r++) {
      if (isZeroVal(rows[r][col])) continue;
      const factor = divV(rows[r][col], pv);
      for (let c = col; c < n; c++) {
        rows[r][c] = subV(rows[r][c], mulV(factor, rows[col][c]));
      }
    }
  }
  return sign < 0n ? negV(det) : det;
}

function matrixRref(a) {
  const rows = requireMatrix(a).map(r => r.slice());
  const [n, m] = matrixShape(rows);
  let lead = 0;
  for (let r = 0; r < n && lead < m; r++) {
    let i = r;
    while (i < n && isZeroVal(rows[i][lead])) i++;
    if (i === n) { lead++; r--; continue; }
    const tmp = rows[i]; rows[i] = rows[r]; rows[r] = tmp;
    const lv = rows[r][lead];
    for (let c = 0; c < m; c++) rows[r][c] = divV(rows[r][c], lv);
    for (let i2 = 0; i2 < n; i2++) {
      if (i2 === r) continue;
      const f = rows[i2][lead];
      if (isZeroVal(f)) continue;
      for (let c = 0; c < m; c++) rows[i2][c] = subV(rows[i2][c], mulV(f, rows[r][c]));
    }
    lead++;
  }
  return { k: 'm', rows };
}

function matrixRank(a) {
  const rows = requireMatrix(a).map(r => r.slice());
  const [n, m] = matrixShape(rows);
  let rank = 0;
  let col = 0;
  while (rank < n && col < m) {
    let pivot = -1;
    for (let r = rank; r < n; r++) if (!isZeroVal(rows[r][col])) { pivot = r; break; }
    if (pivot < 0) { col++; continue; }
    const tmp = rows[pivot]; rows[pivot] = rows[rank]; rows[rank] = tmp;
    const pv = rows[rank][col];
    for (let r = rank + 1; r < n; r++) {
      if (isZeroVal(rows[r][col])) continue;
      const f = divV(rows[r][col], pv);
      for (let c = col; c < m; c++) rows[r][c] = subV(rows[r][c], mulV(f, rows[rank][c]));
    }
    rank++;
    col++;
  }
  return Qint(rank);
}

function matrixInverse(a) {
  const rows = requireMatrix(a);
  const [n, m] = matrixShape(rows);
  if (n !== m) throw new CalcError(ERROR_CODES.DIMENSION, 'Inverse requires a square matrix');
  const aug = rows.map((r, i) => [...r.slice(), ...Array.from({ length: n }, (_, j) => (i === j ? Qone() : Qzero()))]);
  for (let col = 0; col < n; col++) {
    let pivot = -1;
    for (let r = col; r < n; r++) if (!isZeroVal(aug[r][col])) { pivot = r; break; }
    if (pivot < 0) throw new CalcError(ERROR_CODES.SINGULAR_MATRIX, 'Matrix is singular and has no inverse');
    if (pivot !== col) { const tmp = aug[pivot]; aug[pivot] = aug[col]; aug[col] = tmp; }
    const pv = aug[col][col];
    for (let c = 0; c < 2 * n; c++) aug[col][c] = divV(aug[col][c], pv);
    for (let r = 0; r < n; r++) {
      if (r === col) continue;
      const f = aug[r][col];
      if (isZeroVal(f)) continue;
      for (let c = 0; c < 2 * n; c++) aug[r][c] = subV(aug[r][c], mulV(f, aug[col][c]));
    }
  }
  return { k: 'm', rows: aug.map(r => r.slice(n)) };
}

function solveLinearSystem(A, b) {
  const rows = requireMatrix(A).map(r => r.slice());
  const [n, m] = matrixShape(rows);
  if (n !== m) throw new CalcError(ERROR_CODES.DIMENSION, 'Linear system requires a square coefficient matrix');
  const rhs = b.k === 'v' ? b.items : (b.k === 'm' ? b.rows.map(r => r[0]) : null);
  if (!rhs || rhs.length !== n) throw new CalcError(ERROR_CODES.DIMENSION, 'Right-hand side has the wrong length');
  const aug = rows.map((r, i) => [...r.slice(), rhs[i]]);
  for (let col = 0; col < n; col++) {
    let pivot = -1;
    for (let r = col; r < n; r++) if (!isZeroVal(aug[r][col])) { pivot = r; break; }
    if (pivot < 0) {
      // Check consistency
      let allZero = true;
      for (let r = 0; r < n; r++) {
        let zeroRow = true;
        for (let c = 0; c < n; c++) if (!isZeroVal(aug[r][c])) { zeroRow = false; break; }
        if (zeroRow && !isZeroVal(aug[r][n])) { allZero = false; break; }
      }
      if (allZero) throw new CalcError(ERROR_CODES.INFINITE_SOLUTIONS, 'The system has infinitely many solutions');
      throw new CalcError(ERROR_CODES.NO_SOLUTION, 'The system has no solution');
    }
    if (pivot !== col) { const tmp = aug[pivot]; aug[pivot] = aug[col]; aug[col] = tmp; }
    const pv = aug[col][col];
    for (let c = 0; c <= n; c++) aug[col][c] = divV(aug[col][c], pv);
    for (let r = 0; r < n; r++) {
      if (r === col) continue;
      const f = aug[r][col];
      if (isZeroVal(f)) continue;
      for (let c = 0; c <= n; c++) aug[r][c] = subV(aug[r][c], mulV(f, aug[col][c]));
    }
  }
  return { k: 'v', items: aug.map(r => r[n]) };
}

function eigenvaluesValue(a) {
  const rows = requireMatrix(a);
  const [n, m] = matrixShape(rows);
  if (n !== m) throw new CalcError(ERROR_CODES.DIMENSION, 'Eigenvalues require a square matrix');
  if (n === 1) return { k: 'v', items: [rows[0][0]] };
  if (n === 2) {
    const tr = addV(rows[0][0], rows[1][1]);
    const det = subV(mulV(rows[0][0], rows[1][1]), mulV(rows[0][1], rows[1][0]));
    const disc = subV(mulV(tr, tr), mulV(Qint(4), det));
    const sq = rootV(disc, Qint(2), { complex: true });
    const two = Qint(2);
    const l1 = divV(addV(tr, sq), two);
    const l2 = divV(subV(tr, sq), two);
    return { k: 'v', items: sortValues([l1, l2]) };
  }
  // Faddeev-LeVerrier characteristic polynomial, then Durand-Kerner roots.
  const A = rows.map(r => r.map(x => toComplexFloat(x)));
  const coeffs = [1]; // leading coefficient
  let B = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => (i === j ? { re: 1, im: 0 } : { re: 0, im: 0 })));
  let prevB = null;
  const c = [];
  for (let k = 1; k <= n; k++) {
    // B_k = A * B_{k-1} + c_k I, c_k = -tr(A B_{k-1})/k
    const AB = prevB ? matMulC(A, prevB) : A;
    let tr = { re: 0, im: 0 };
    for (let i = 0; i < n; i++) tr = cAdd(tr, AB[i][i]);
    const ck = { re: -tr.re / k, im: -tr.im / k };
    c.push(ck);
    B = AB.map((row, i) => row.map((z, j) => (i === j ? cAdd(z, ck) : z)));
    prevB = B;
  }
  for (const ck of c) coeffs.push(ck.re);
  const roots = polyRootsComplex(coeffs);
  return { k: 'v', items: roots.map(z => complexToValue(z)) };
}

function matMulC(A, B) {
  const n = A.length;
  const out = [];
  for (let i = 0; i < n; i++) {
    const row = [];
    for (let j = 0; j < n; j++) {
      let acc = { re: 0, im: 0 };
      for (let k = 0; k < n; k++) acc = cAdd(acc, cMul(A[i][k], B[k][j]));
      row.push(acc);
    }
    out.push(row);
  }
  return out;
}

function polyRootsComplex(coeffs) {
  // coeffs[0] * x^n + ... + coeffs[n]; Durand-Kerner (Weierstrass) iteration.
  const n = coeffs.length - 1;
  const lead = coeffs[0];
  const a = coeffs.map(c => c / lead);
  if (n === 1) return [{ re: -a[1], im: 0 }];
  const evalP = (z) => {
    let acc = { re: 0, im: 0 };
    for (const c of a) acc = cAdd(cMul(acc, z), { re: c, im: 0 });
    return acc;
  };
  const roots = [];
  for (let k = 0; k < n; k++) {
    const angle = 2 * Math.PI * k / n + 0.4;
    roots.push({ re: Math.cos(angle), im: Math.sin(angle) });
  }
  const R = 1 + Math.max(...a.slice(1).map(c => Math.abs(c)));
  for (let iter = 0; iter < 200; iter++) {
    let maxDelta = 0;
    for (let i = 0; i < n; i++) {
      let denom = { re: 1, im: 0 };
      for (let j = 0; j < n; j++) if (j !== i) denom = cMul(denom, cSub(roots[i], roots[j]));
      if (cAbs(denom) < 1e-300) denom = { re: 1e-300, im: 0 };
      const delta = cDiv(evalP(roots[i]), denom);
      roots[i] = cSub(roots[i], delta);
      maxDelta = Math.max(maxDelta, cAbs(delta));
    }
    if (maxDelta < 1e-13 * Math.max(1, R)) break;
  }
  return roots;
}

function sortValues(items) {
  return items.slice().sort((a, b) => {
    const fa = toComplexFloat(a), fb = toComplexFloat(b);
    if (Math.abs(fa.im) < 1e-12 && Math.abs(fb.im) < 1e-12) {
      if (fa.re < fb.re) return -1;
      if (fa.re > fb.re) return 1;
      return 0;
    }
    if (fa.re !== fb.re) return fa.re - fb.re;
    return fa.im - fb.im;
  });
}

// ---------------------------------------------------------------------------
// Trigonometry helpers (exact special angles and inverse functions)
// ---------------------------------------------------------------------------
function trigExactDegrees(kind, degQ) {
  const r = divQ(degQ, Q(180n, 1n));
  try {
    return trigExact(kind, r);
  } catch (err) {
    throw err;
  }
}

function trigValue(kind, v, ctx) {
  if (v.k === 'q') {
    if (ctx.angleMode === 'deg') {
      const exact = trigExactDegrees(kind, v);
      if (exact !== undefined) return valueFromExpr(exact);
      return F(floatCall(kind, [toComplexFloat(v)], ctx).re);
    }
    if (ctx.angleMode === 'grad') {
      const degQ = mulQ(v, Q(9n, 10n));
      const exact = trigExactDegrees(kind, degQ);
      if (exact !== undefined) return valueFromExpr(exact);
      return F(floatCall(kind, [toComplexFloat(v)], ctx).re);
    }
    return F(floatCall(kind, [toComplexFloat(v)], ctx).re);
  }
  if (v.k === 'f') {
    const z = floatCall(kind, [{ re: v.v, im: 0 }], ctx);
    return complexToValue(z);
  }
  if (v.k === 's') {
    if (ctx.angleMode === 'rad') {
      const r = piMultiple(v.e);
      if (r) {
        try {
          const exact = trigExact(kind, r);
          if (exact !== undefined) return valueFromExpr(exact);
        } catch (err) { throw err; }
      }
      return S(simplifyCall(kind, [v.e]));
    }
    const num = evalFloatExpr(v.e, ctx, null);
    if (num === null) return S(simplifyCall(kind, [v.e]));
    return complexToValue(floatCall(kind, [num], ctx));
  }
  if (v.k === 'g' || v.k === 'c') {
    const z = toComplexFloat(v);
    return complexToValue(floatCall(kind, [z], ctx));
  }
  throw new CalcError(ERROR_CODES.NOT_A_NUMBER, `${kind} expects a number`);
}

function angleFromDegrees(degQ, ctx) {
  if (ctx.angleMode === 'deg') return Q(degQ.n, degQ.d);
  if (ctx.angleMode === 'grad') return mulQ(degQ, Q(10n, 9n));
  return valueFromExpr(simplifyMul([{ op: 'q', n: degQ.n, d: degQ.d * 180n }, { op: 'const', name: 'pi' }]));
}

function inverseTrigValue(kind, v, ctx) {
  const neg = (x) => ({ op: 'mul', args: [eqQ(-1n), x] });
  const s2 = simplifyExpr({ op: 'div', args: [{ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 2n, d: 1n }] }, { op: 'q', n: 2n, d: 1n }] });
  const s3 = simplifyExpr({ op: 'div', args: [{ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] }, { op: 'q', n: 2n, d: 1n }] });
  const s3o3 = simplifyExpr({ op: 'div', args: [{ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] }, { op: 'q', n: 3n, d: 1n }] });
  const s3v = simplifyExpr({ op: 'call', name: 'sqrt', args: [{ op: 'q', n: 3n, d: 1n }] });
  const candidates = [];
  const add = (expr, deg) => {
    const e = simplifyExpr(expr);
    if (Array.isArray(deg)) { candidates.push([e, deg[0]]); candidates.push([simplifyExpr(neg(e)), -deg[0]]); }
    else if (deg !== 0) { candidates.push([e, deg]); candidates.push([simplifyExpr(neg(e)), -deg]); }
    else candidates.push([e, 0]);
  };
  if (kind === 'asin' || kind === 'arcsin') {
    add(eqQ(1n, 2n), 30); add(s2, 45); add(s3, 60); add(eqQ(1n), 90); add(eqQ(0n), 0);
  } else if (kind === 'acos' || kind === 'arccos') {
    add(eqQ(1n), 0); add(s3, 30); add(s2, 45); add(eqQ(1n, 2n), 60); add(eqQ(0n), 90);
    add(eqQ(-1n), 180); add(eqQ(-1n, 2n), 120);
  } else if (kind === 'atan' || kind === 'arctan') {
    add(eqQ(0n), 0); add(s3o3, 30); add(eqQ(1n), 45); add(s3v, 60);
  }
  const targetKey = v.k === 's' ? exprKey(simplifyExpr(v.e)) : (v.k === 'q' ? exprKey({ op: 'q', n: v.n, d: v.d }) : null);
  if (targetKey !== null) {
    for (const [expr, deg] of candidates) {
      if (exprKey(expr) === targetKey) return angleFromDegrees(Qint(deg), ctx);
    }
  }
  if (v.k === 'q' || v.k === 'f') {
    const z = floatCall(kind, [toComplexFloat(v)], ctx);
    return complexToValue(z);
  }
  if (v.k === 'g' || v.k === 'c') return complexToValue(floatCall(kind, [toComplexFloat(v)], ctx));
  return S({ op: 'call', name: kind, args: [numToExpr(v)] });
}

// ---------------------------------------------------------------------------
// Statistics helpers
// ---------------------------------------------------------------------------
function collectNumbers(args) {
  let items = args;
  if (args.length === 1 && (args[0].k === 'v' || args[0].k === 'm')) {
    items = args[0].k === 'v' ? args[0].items : args[0].rows.flat();
  }
  const out = [];
  for (const it of items) {
    if (it.k === 'q' || it.k === 'f') out.push(it);
    else if (it.k === 'g' && it.im === B0) out.push(Q(it.re, it.d));
    else if (it.k === 'c' && it.im === 0) out.push(F(it.re));
    else throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'Statistics functions expect real numbers');
  }
  return out;
}

function allExact(items) { return items.every(x => x.k === 'q'); }

function compareRealValues(a, b) {
  const ca = toComplexFloat(a), cb = toComplexFloat(b);
  return ca.re < cb.re ? -1 : ca.re > cb.re ? 1 : 0;
}

function statSum(items) {
  let acc = Qzero();
  for (const x of items) acc = addV(acc, x);
  return acc;
}

function statVariance(items, sample) {
  const n = items.length;
  if (sample && n < 2) throw new CalcError(ERROR_CODES.DOMAIN, 'Sample variance needs at least two values');
  if (n === 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Empty data set');
  const mean = divV(statSum(items), Qint(n));
  let acc = Qzero();
  for (const x of items) {
    const d = subV(x, mean);
    acc = addV(acc, mulV(d, d));
  }
  return divV(acc, Qint(sample ? n - 1 : n));
}

function statsValue(name, args, ctx) {
  if (name === 'linreg') {
    if (args.length !== 2) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'linreg expects two lists of values');
    const xs = collectNumbers([args[0]]);
    const ys = collectNumbers([args[1]]);
    if (xs.length !== ys.length || xs.length < 2) throw new CalcError(ERROR_CODES.DOMAIN, 'linreg expects two lists of equal length (at least two points)');
    const m = xs.length;
    let sx = Qzero(), sy = Qzero(), sxx = Qzero(), sxy = Qzero();
    for (let i = 0; i < m; i++) {
      sx = addV(sx, xs[i]); sy = addV(sy, ys[i]);
      sxx = addV(sxx, mulV(xs[i], xs[i]));
      sxy = addV(sxy, mulV(xs[i], ys[i]));
    }
    const denom = subV(mulV(Qint(m), sxx), mulV(sx, sx));
    if (isZeroVal(denom)) throw new CalcError(ERROR_CODES.DOMAIN, 'All x values are identical; the regression line is undefined');
    const slope = divV(subV(mulV(Qint(m), sxy), mulV(sx, sy)), denom);
    const intercept = divV(subV(sy, mulV(slope, sx)), Qint(m));
    return { k: 'v', items: [slope, intercept] };
  }
  if (['normalpdf', 'normalcdf', 'binompdf', 'binomcdf', 'poissonpdf', 'poissoncdf'].includes(name)) {
    const nums = args.map(a => (a.k === 'q' || a.k === 'f') ? a : (() => { throw new CalcError(ERROR_CODES.NOT_A_NUMBER, `${name} expects numbers`); })());
    if (name === 'normalpdf' || name === 'normalcdf') return statsDistribution(name, nums);
    return distributionValue(name, nums, ctx);
  }
  const items = collectNumbers(args);
  const n = items.length;
  switch (name) {
    case 'sum': return statSum(items);
    case 'prod': case 'product': {
      let acc = Qone();
      for (const x of items) acc = mulV(acc, x);
      return acc;
    }
    case 'mean': case 'average': {
      if (n === 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Empty data set');
      return divV(statSum(items), Qint(n));
    }
    case 'median': {
      if (n === 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Empty data set');
      const sorted = items.slice().sort(compareRealValues);
      const mid = Math.floor(n / 2);
      if (n % 2 === 1) return sorted[mid];
      return divV(addV(sorted[mid - 1], sorted[mid]), Qint(2));
    }
    case 'mode': {
      if (n === 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Empty data set');
      const counts = new Map();
      const vals = new Map();
      for (const x of items) {
        const key = x.k === 'q' ? `${x.n}/${x.d}` : String(x.v);
        counts.set(key, (counts.get(key) || 0) + 1);
        vals.set(key, x);
      }
      let max = 0;
      for (const c of counts.values()) max = Math.max(max, c);
      const modes = [];
      for (const [key, c] of counts) if (c === max) modes.push(vals.get(key));
      modes.sort(compareRealValues);
      return modes.length === 1 ? modes[0] : { k: 'v', items: modes };
    }
    case 'variance': case 'var': return statVariance(items, true);
    case 'varp': return statVariance(items, false);
    case 'stdev': case 'sd': return rootV(statVariance(items, true), Qint(2), ctx);
    case 'stdevp': case 'sdp': return rootV(statVariance(items, false), Qint(2), ctx);
    default:
      throw new CalcError(ERROR_CODES.UNKNOWN_FUNCTION, `Unknown function: ${name}`);
  }
}

function statsDistribution(name, nums) {
  const x = scalarToFloat(nums[0]);
  const mu = nums.length > 1 ? scalarToFloat(nums[1]) : 0;
  const sigma = nums.length > 2 ? scalarToFloat(nums[2]) : 1;
  if (sigma <= 0) throw new CalcError(ERROR_CODES.DOMAIN, 'Standard deviation must be positive');
  if (name === 'normalpdf') {
    const z = (x - mu) / sigma;
    return F(Math.exp(-0.5 * z * z) / (sigma * Math.sqrt(2 * Math.PI)));
  }
  const z = (x - mu) / (sigma * Math.SQRT2);
  return F(0.5 * (1 + erfApprox(z)));
}

function distributionValue(name, args, ctx) {
  const floats = args.map(a => scalarToFloat(a));
  if (name === 'binompdf' || name === 'binomcdf') {
    const [k, nF, pF] = floats;
    const n = Math.round(nF);
    if (!Number.isInteger(k) || k < 0 || k > n) return F(0);
    const comb = (nn, kk) => {
      let r = 1;
      for (let i = 1; i <= kk; i++) r = r * (nn - kk + i) / i;
      return r;
    };
    const pmf = (kk) => comb(n, kk) * Math.pow(pF, kk) * Math.pow(1 - pF, n - kk);
    if (name === 'binompdf') return F(pmf(k));
    let acc = 0;
    for (let i = 0; i <= k; i++) acc += pmf(i);
    return F(acc);
  }
  if (name === 'poissonpdf' || name === 'poissoncdf') {
    const [k, lambda] = floats;
    const kInt = Math.round(k);
    if (kInt < 0) return F(0);
    const term = (i) => Math.exp(i * Math.log(lambda) - lambda - logFactorial(i));
    if (name === 'poissonpdf') return F(term(kInt));
    let acc = 0;
    for (let i = 0; i <= kInt; i++) acc += term(i);
    return F(acc);
  }
  throw new CalcError(ERROR_CODES.UNKNOWN_FUNCTION, `Unknown function: ${name}`);
}

function logFactorial(n) {
  let r = 0;
  for (let i = 2; i <= n; i++) r += Math.log(i);
  return r;
}

// ---------------------------------------------------------------------------
// Symbolic differentiation and integration
// ---------------------------------------------------------------------------
function derivativeOuter(name, u) {
  const call = (n, a) => ({ op: 'call', name: n, args: [a] });
  const one = () => EQ1();
  const div = (a, b) => simplifyDiv(a, b);
  const mul = (...xs) => simplifyMul(xs);
  const add = (...xs) => simplifyAdd(xs);
  const pow = (b, e) => simplifyPow(b, e);
  const neg = (x) => simplifyMul([eqQ(-1n), x]);
  switch (name) {
    case 'sin': return call('cos', u);
    case 'cos': return neg(call('sin', u));
    case 'tan': return div(one(), pow(call('cos', u), eqQ(2n)));
    case 'cot': return neg(div(one(), pow(call('sin', u), eqQ(2n))));
    case 'sec': return mul(call('sec', u), call('tan', u));
    case 'csc': return neg(mul(call('csc', u), call('cot', u)));
    case 'asin': case 'arcsin': return div(one(), call('sqrt', add(one(), neg(pow(u, eqQ(2n))))));
    case 'acos': case 'arccos': return neg(div(one(), call('sqrt', add(one(), neg(pow(u, eqQ(2n)))))));
    case 'atan': case 'arctan': return div(one(), add(one(), pow(u, eqQ(2n))));
    case 'sinh': return call('cosh', u);
    case 'cosh': return call('sinh', u);
    case 'tanh': return add(one(), neg(pow(call('tanh', u), eqQ(2n))));
    case 'asinh': return div(one(), call('sqrt', add(pow(u, eqQ(2n)), one())));
    case 'acosh': return div(one(), call('sqrt', add(pow(u, eqQ(2n)), eqQ(-1n))));
    case 'atanh': return div(one(), add(one(), neg(pow(u, eqQ(2n)))));
    case 'exp': return call('exp', u);
    case 'ln': return div(one(), u);
    case 'log': return div(one(), mul(u, call('ln', eqQ(10n))));
    case 'lg': case 'log10': return div(one(), mul(u, call('ln', eqQ(10n))));
    case 'log2': return div(one(), mul(u, call('ln', eqQ(2n))));
    case 'sqrt': return div(one(), mul(eqQ(2n), call('sqrt', u)));
    case 'cbrt': return div(one(), mul(eqQ(3n), pow(u, eqQ(2n, 3n))));
    case 'abs': return div(u, call('abs', u));
    case 'sign': case 'sgn': return EQ0();
    case 're': case 'im': return EQ0();
    default: return null;
  }
}

function derivativeExpr(e, v) {
  if (!e) return EQ0();
  switch (e.op) {
    case 'q': case 'f': case 'const': return EQ0();
    case 'var': return e.name === v ? EQ1() : EQ0();
    case 'add': return simplifyAdd(e.args.map(a => derivativeExpr(a, v)));
    case 'mul': {
      const terms = [];
      for (let i = 0; i < e.args.length; i++) {
        const d = derivativeExpr(e.args[i], v);
        if (isZeroExpr(d)) continue;
        const prod = e.args.map((a, j) => (j === i ? d : a));
        terms.push(simplifyMul(prod));
      }
      return simplifyAdd(terms);
    }
    case 'div': {
      const u = e.args[0], w = e.args[1];
      const du = derivativeExpr(u, v), dw = derivativeExpr(w, v);
      if (isZeroExpr(dw)) return simplifyDiv(du, w);
      return simplifyDiv(
        simplifyAdd([simplifyMul([du, w]), simplifyMul([eqQ(-1n), u, dw])]),
        simplifyPow(w, eqQ(2n))
      );
    }
    case 'pow': {
      const u = e.base, w = e.exp;
      const du = derivativeExpr(u, v), dw = derivativeExpr(w, v);
      if (isZeroExpr(dw)) {
        return simplifyMul([w, simplifyPow(u, makeAdd([w, eqQ(-1n)])), du]);
      }
      if (isZeroExpr(du)) {
        return simplifyMul([simplifyPow(u, w), { op: 'call', name: 'ln', args: [u] }, dw]);
      }
      return simplifyMul([
        simplifyPow(u, w),
        makeAdd([
          simplifyMul([dw, { op: 'call', name: 'ln', args: [u] }]),
          simplifyDiv(simplifyMul([w, du]), u),
        ]),
      ]);
    }
    case 'neg': return simplifyMul([eqQ(-1n), derivativeExpr(e.arg, v)]);
    case 'call': {
      const name = e.name.toLowerCase();
      const u = e.args[0];
      const du = derivativeExpr(u, v);
      if (name === 'log' && e.args.length === 2) {
        const b = e.args[1];
        const db = derivativeExpr(b, v);
        const term1 = simplifyDiv(du, simplifyMul([u, { op: 'call', name: 'ln', args: [b] }]));
        if (isZeroExpr(db)) return term1;
        const term2 = simplifyMul([
          eqQ(-1n),
          simplifyDiv(
            simplifyMul([simplifyMul([{ op: 'call', name: 'ln', args: [u] }]), db]),
            simplifyMul([b, simplifyPow({ op: 'call', name: 'ln', args: [b] }, eqQ(2n))])
          ),
        ]);
        return simplifyAdd([term1, term2]);
      }
      if (name === 'nthroot') {
        const n = e.args[1];
        if (n && n.op === 'q') {
          const inv = simplifyDiv(EQ1(), n);
          const outer = simplifyMul([inv, simplifyPow(u, makeAdd([inv, eqQ(-1n)]))]);
          return simplifyMul([outer, du]);
        }
        throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Derivative of nthroot with a symbolic index');
      }
      const outer = derivativeOuter(name, u);
      if (!outer) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `No derivative rule for ${e.name}`);
      return simplifyMul([outer, du]);
    }
    case 'fact': throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Derivative of a factorial is not supported');
    case 'eq': return { op: 'eq', left: simplifyExpr(derivativeExpr(e.left, v)), right: simplifyExpr(derivativeExpr(e.right, v)) };
    default: throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Cannot differentiate this expression');
  }
}

function linearIn(e, v) {
  // If e is linear in v (derivative free of v and nonzero), return its slope expr.
  const d = simplifyExpr(derivativeExpr(e, v));
  if (containsVar(d, v)) return null;
  if (isZeroExpr(d)) return null;
  // Verify the remainder is free of v.
  const rem = simplifyExpr(makeAdd([e, simplifyMul([eqQ(-1n), simplifyMul([d, { op: 'var', name: v }])])]));
  if (containsVar(rem, v)) return null;
  return { slope: d };
}

function antiDerivative(e, v) {
  // Returns an expression tree for ∫ e dv, or null.
  e = simplifyExpr(e);
  if (!containsVar(e, v)) return simplifyMul([e, { op: 'var', name: v }]);
  switch (e.op) {
    case 'add': {
      const parts = e.args.map(a => antiDerivative(a, v));
      if (parts.some(p => p === null)) return null;
      return simplifyAdd(parts);
    }
    case 'mul': {
      const free = e.args.filter(a => !containsVar(a, v));
      const dep = e.args.filter(a => containsVar(a, v));
      if (free.length > 0) {
        const inner = dep.length === 1 ? dep[0] : (dep.length === 0 ? EQ1() : { op: 'mul', args: dep });
        const r = antiDerivative(inner, v);
        if (r === null) return null;
        return simplifyMul([...free, r]);
      }
      // Basic integration by parts for x^n * (sin x, cos x, exp x)
      return integrationByParts(e, v);
    }
    case 'div': {
      const u = e.args[0], w = e.args[1];
      if (!containsVar(w, v)) {
        const r = antiDerivative(u, v);
        if (r === null) return null;
        return simplifyDiv(r, w);
      }
      if (!containsVar(u, v)) {
        if (w.op === 'var' && w.name === v) {
          return simplifyMul([u, { op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [w] }] }]);
        }
        const lin = linearIn(w, v);
        if (lin && w.op === 'var') {
          return simplifyDiv(simplifyMul([u, { op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [w] }] }]), lin.slope);
        }
      }
      if (w.op === 'var' && w.name === v && u.op === 'var' && u.name === v) return { op: 'var', name: v };
      if (w.op === 'var' && w.name === v && u.op === 'call' && u.name === 'cos') {
        // ∫ cos(v)/v dv is not elementary; fall through
      }
      return null;
    }
    case 'var':
      return simplifyDiv(simplifyPow(e, eqQ(2n)), eqQ(2n));
    case 'q': case 'f': case 'const':
      return simplifyMul([e, { op: 'var', name: v }]);
    case 'pow': {
      const u = e.base, w = e.exp;
      if (u.op === 'const' && u.name === 'e') {
        const du = simplifyExpr(derivativeExpr(w, v));
        if (!containsVar(du, v) && !isZeroExpr(du)) return simplifyDiv(e, du);
        return null;
      }
      if (!containsVar(w, v)) {
        if (u.op === 'var' && u.name === v) {
          if (w.op === 'q' && w.n === -1n && w.d === 1n) {
            return { op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [u] }] };
          }
          const next = makeAdd([w, EQ1()]);
          return simplifyMul([simplifyDiv(EQ1(), next), simplifyPow(u, next)]);
        }
        const lin = linearIn(u, v);
        if (lin) {
          if (w.op === 'q' && w.n === -1n && w.d === 1n) {
            return simplifyDiv({ op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [u] }] }, lin.slope);
          }
          const next = makeAdd([w, EQ1()]);
          return simplifyDiv(simplifyMul([simplifyDiv(EQ1(), next), simplifyPow(u, next)]), lin.slope);
        }
      }
      return null;
    }
    case 'call': {
      const name = e.name.toLowerCase();
      const u = e.args[0];
      const lin = linearIn(u, v);
      if (name === 'ln' && !lin) {
        if (u.op === 'var' && u.name === v) {
          return simplifyAdd([simplifyMul([u, { op: 'call', name: 'ln', args: [u] }]), simplifyMul([eqQ(-1n), u])]);
        }
        return null;
      }
      if (!lin) return null;
      const a = lin.slope;
      const div = (x) => simplifyDiv(x, a);
      switch (name) {
        case 'sin': return div(simplifyMul([eqQ(-1n), { op: 'call', name: 'cos', args: [u] }]));
        case 'cos': return div({ op: 'call', name: 'sin', args: [u] });
        case 'exp': return div({ op: 'call', name: 'exp', args: [u] });
        case 'tan': return div(simplifyMul([eqQ(-1n), { op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [{ op: 'call', name: 'cos', args: [u] }] }] }]));
        case 'cot': return div({ op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [{ op: 'call', name: 'sin', args: [u] }] }] });
        case 'sec': return div({ op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [{ op: 'add', args: [{ op: 'call', name: 'sec', args: [u] }, { op: 'call', name: 'tan', args: [u] }] }] }] });
        case 'csc': return div(simplifyMul([eqQ(-1n), { op: 'call', name: 'ln', args: [{ op: 'call', name: 'abs', args: [{ op: 'add', args: [{ op: 'call', name: 'csc', args: [u] }, { op: 'call', name: 'cot', args: [u] }] }] }] }]));
        case 'sqrt': return div(simplifyMul([eqQ(2n, 3n), simplifyPow(u, eqQ(3n, 2n))]));
        case 'ln': return div(simplifyAdd([simplifyMul([u, { op: 'call', name: 'ln', args: [u] }]), simplifyMul([eqQ(-1n), u])]));
        case 'sinh': return div({ op: 'call', name: 'cosh', args: [u] });
        case 'cosh': return div({ op: 'call', name: 'sinh', args: [u] });
        case 'tanh': return div({ op: 'call', name: 'ln', args: [{ op: 'call', name: 'cosh', args: [u] }] });
        default: return null;
      }
    }
    default: return null;
  }
}

function integrationByParts(e, v) {
  // Handles polynomials times sin, cos, exp with respect to v.
  const args = e.op === 'mul' ? e.args : [e];
  const polyFactors = [];
  let trig = null;
  for (const f of args) {
    if (f.op === 'call' && ['sin', 'cos', 'exp'].includes(f.name) && linearIn(f.args[0], v)) trig = f;
    else polyFactors.push(f);
  }
  if (!trig) return null;
  const poly = polyFactors.length === 1 ? polyFactors[0] : { op: 'mul', args: polyFactors };
  if (!polyHasOnlyNonnegIntegerPowers(poly, v)) return null;
  const lin = linearIn(trig.args[0], v);
  if (!lin) return null;
  const a = lin.slope;
  const u = trig.args[0];
  const oneOverA = simplifyDiv(EQ1(), a);
  // Repeated integration by parts using tabular method.
  let P = poly;
  let k = 0;
  const terms = [];
  while (P && !isZeroExpr(P) && k < 12) {
    const signs = k % 2 === 0 ? 1n : -1n;
    let anti;
    if (trig.name === 'sin') anti = k % 2 === 0 ? simplifyMul([eqQ(-1n), { op: 'call', name: 'cos', args: [u] }]) : { op: 'call', name: 'sin', args: [u] };
    else if (trig.name === 'cos') anti = k % 2 === 0 ? { op: 'call', name: 'sin', args: [u] } : { op: 'call', name: 'cos', args: [u] };
    else anti = { op: 'call', name: 'exp', args: [u] };
    // Each integration division by a accumulates
    let term = simplifyMul([P, anti]);
    for (let j = 0; j <= k; j++) term = simplifyDiv(term, a);
    term = simplifyMul([eqQ(signs), term]);
    terms.push(term);
    P = simplifyExpr(derivativeExpr(P, v));
    k++;
  }
  void oneOverA;
  return simplifyAdd(terms);
}

function polyHasOnlyNonnegIntegerPowers(e, v) {
  const poly = polyFromExpr(e, v);
  if (!poly) return false;
  // polyFromExpr already enforces non-negative integer powers.
  return true;
}

// ---------------------------------------------------------------------------
// Polynomial arithmetic over exact rationals
// ---------------------------------------------------------------------------
function qToExpr(q) { return { op: 'q', n: q.n, d: q.d }; }
function qToLatex(q) { return expressionToLatex(qToExpr(q)); }

function polyTrim(p) {
  const out = p.slice();
  while (out.length > 0 && out[out.length - 1].n === B0) out.pop();
  return out;
}
function polyIsZero(p) { return polyTrim(p).length === 0; }
function polyDegree(p) { return polyTrim(p).length - 1; }
function polyAdd(a, b) {
  const n = Math.max(a.length, b.length);
  const out = [];
  for (let i = 0; i < n; i++) {
    const x = i < a.length ? a[i] : Qzero();
    const y = i < b.length ? b[i] : Qzero();
    out.push(addQ(x, y));
  }
  return polyTrim(out);
}
function polySub(a, b) { return polyAdd(a, b.map(negQ)); }
function polyMul(a, b) {
  const aa = polyTrim(a), bb = polyTrim(b);
  if (aa.length === 0 || bb.length === 0) return [];
  const out = new Array(aa.length + bb.length - 1).fill(null).map(() => Qzero());
  for (let i = 0; i < aa.length; i++) {
    for (let j = 0; j < bb.length; j++) {
      out[i + j] = addQ(out[i + j], mulQ(aa[i], bb[j]));
    }
  }
  return polyTrim(out);
}
function polyScale(p, c) { return polyTrim(p.map(x => mulQ(x, c))); }
function polyDivMod(a, b) {
  const bb = polyTrim(b);
  if (bb.length === 0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero polynomial');
  let rem = polyTrim(a);
  const db = bb.length - 1;
  const lc = bb[db];
  const quot = new Array(Math.max(0, rem.length - bb.length + 1)).fill(null).map(() => Qzero());
  while (rem.length >= bb.length && rem.length > 0) {
    const dr = rem.length - 1;
    const factor = divQ(rem[dr], lc);
    const shift = dr - db;
    quot[shift] = addQ(quot[shift], factor);
    for (let i = 0; i <= db; i++) {
      rem[shift + i] = subQ(rem[shift + i], mulQ(factor, bb[i]));
    }
    rem = polyTrim(rem);
  }
  return { quotient: polyTrim(quot), remainder: rem };
}

function polyFromExpr(e, v) {
  if (!e) return null;
  switch (e.op) {
    case 'q': return polyTrim([Q(e.n, e.d)]);
    case 'f': return polyTrim([fromDecimalString(String(e.v))]);
    case 'var': return e.name === v ? [Qzero(), Qone()] : null;
    case 'const': return null;
    case 'add': {
      let acc = [];
      for (const a of e.args) {
        const p = polyFromExpr(a, v);
        if (p === null) return null;
        acc = polyAdd(acc, p);
      }
      return polyTrim(acc);
    }
    case 'mul': {
      let acc = [Qone()];
      for (const a of e.args) {
        const p = polyFromExpr(a, v);
        if (p === null) return null;
        acc = polyMul(acc, p);
        if (acc.length > 34) return null;
      }
      return polyTrim(acc);
    }
    case 'div': {
      const a = polyFromExpr(e.args[0], v);
      const b = polyFromExpr(e.args[1], v);
      if (a === null || b === null || polyIsZero(b)) return null;
      if (polyDegree(b) === 0) return polyScale(a, divQ(Qone(), b[0]));
      const { quotient, remainder } = polyDivMod(a, b);
      if (remainder.length === 0) return quotient;
      return null;
    }
    case 'pow': {
      if (e.exp.op !== 'q' || e.exp.d !== 1n) return null;
      const n = e.exp.n;
      if (n < 0n || n > 32n) return null;
      const base = polyFromExpr(e.base, v);
      if (base === null) return null;
      let acc = [Qone()];
      for (let i = 0n; i < n; i += 1n) acc = polyMul(acc, base);
      return acc;
    }
    case 'neg': {
      const p = polyFromExpr(e.arg, v);
      return p === null ? null : polyScale(p, Q(-1n));
    }
    default: return null;
  }
}

function polyToExpr(coeffs, v) {
  const p = polyTrim(coeffs);
  if (p.length === 0) return EQ0();
  const terms = [];
  for (let i = p.length - 1; i >= 0; i--) {
    const c = p[i];
    if (c.n === B0) continue;
    if (i === 0) { terms.push(qToExpr(c)); continue; }
    const vp = i === 1 ? { op: 'var', name: v } : { op: 'pow', base: { op: 'var', name: v }, exp: { op: 'q', n: BigInt(i), d: 1n } };
    if (c.n === 1n && c.d === 1n) terms.push(vp);
    else if (c.n === -1n && c.d === 1n) terms.push({ op: 'mul', args: [eqQ(-1n), vp] });
    else terms.push({ op: 'mul', args: [qToExpr(c), vp] });
  }
  if (terms.length === 0) return EQ0();
  if (terms.length === 1) return terms[0];
  return simplifyAdd(terms);
}

function polyToLatex(coeffs, v) { return expressionToLatex(polyToExpr(coeffs, v)); }

function integerDivisors(n) {
  n = absB(n);
  if (n === B0) return [B1];
  const divisors = [];
  for (let d = 1n; d * d <= n && d <= 1000000n; d += 1n) {
    if (n % d === 0n) {
      divisors.push(d);
      if (d * d !== n) divisors.push(n / d);
    }
  }
  if (divisors.length === 0) divisors.push(n);
  return divisors;
}

function rationalRootsQ(coeffs) {
  // coeffs: Q[] ascending. Returns list of {root: Q, qden: BigInt} exact rational roots.
  let p = polyTrim(coeffs);
  const roots = [];
  if (p.length <= 1) return roots;
  // Clear denominators
  let lcm = B1;
  for (const c of p) lcm = lcmB(lcm, c.d);
  let ints = p.map(c => (c.n * lcm) / c.d);
  let content = B0;
  for (const x of ints) content = gcdB(content, x);
  if (content === B0) return roots;
  ints = ints.map(x => x / content);
  // Factor out x = 0
  while (ints.length > 1 && ints[0] === B0) {
    roots.push({ root: Qzero(), qden: B1 });
    ints = ints.slice(1);
    p = p.slice(1);
  }
  if (ints.length <= 1) return roots;
  if (ints.length === 2) {
    const r = Q(-ints[0], ints[1]);
    roots.push({ root: r, qden: Q(absB(ints[1]), B1).n });
    return roots;
  }
  const a0 = absB(ints[0]);
  const an = absB(ints[ints.length - 1]);
  const ps = integerDivisors(a0);
  const qs = integerDivisors(an);
  const seen = new Set();
  const candidates = [];
  for (const pp of ps) for (const qq of qs) {
    if (qq === B0) continue;
    const g = gcdB(pp, qq);
    const pn = pp / g, qd = qq / g;
    for (const sign of [1n, -1n]) {
      const key = `${sign * pn}/${qd}`;
      if (seen.has(key)) continue;
      seen.add(key);
      candidates.push(Q(sign * pn, qd));
    }
  }
  let current = p;
  for (const cand of candidates) {
    while (current.length > 1) {
      let acc = Qzero();
      for (let i = current.length - 1; i >= 0; i--) acc = addQ(mulQ(acc, cand), current[i]);
      if (acc.n !== B0) break;
      roots.push({ root: cand, qden: Q(cand.d, B1).n });
      current = polyDivMod(current, [negQ(cand), Qone()]).quotient;
    }
  }
  return roots;
}

function dedupeValues(values) {
  const out = [];
  for (const v of values) {
    let dup = false;
    for (const o of out) {
      if (v.k === 'q' && o.k === 'q') {
        if (v.n === o.n && v.d === o.d) { dup = true; break; }
      } else {
        try {
          const a = toComplexFloat(v), b = toComplexFloat(o);
          if (Math.hypot(a.re - b.re, a.im - b.im) < 1e-7) { dup = true; break; }
        } catch (err) { /* ignore */ }
      }
    }
    if (!dup) out.push(v);
  }
  return out;
}

function solutionLatex(variable, values) {
  return values.map(v => `${variable} = ${expressionToLatex(numToExpr(v))}`).join(',\\quad ');
}
function solutionExact(variable, values) {
  return values.map(v => `${variable} = ${formatValueExact(v)}`).join(', ');
}

function solveQuadraticQ(a, b, c, variable, ctx) {
  // a x^2 + b x + c = 0 with Q coefficients. Returns { roots: Value[], steps }.
  const D = subQ(subQ(mulQ(b, b), mulQ(Qint(4), mulQ(a, c))), Qzero());
  const steps = [];
  steps.push({ title: 'Write the equation in standard form', latex: `${polyToLatex([c, b, a], variable)} = 0` });
  steps.push({ title: 'Identify the coefficients', latex: `a = ${qToLatex(a)},\\quad b = ${qToLatex(b)},\\quad c = ${qToLatex(c)}` });
  steps.push({ title: 'Compute the discriminant', latex: `\\Delta = b^{2} - 4ac = ${qToLatex(D)}` });
  if (D.n < 0n && !ctx.complex) {
    throw new CalcError(ERROR_CODES.NO_SOLUTION, `The equation has no real solutions (discriminant ${qToLatexPlain(D)})`);
  }
  const sqrtD = rootV(D, Qint(2), ctx);
  const twoA = mulV(Qint(2), a);
  const r1 = divV(addV(negV(b), sqrtD), twoA);
  const r2 = divV(subV(negV(b), sqrtD), twoA);
  const roots = sortValues(dedupeValues([r1, r2]));
  steps.push({ title: 'Apply the quadratic formula', latex: `${variable} = \\frac{-b \\pm \\sqrt{\\Delta}}{2a}` });
  steps.push({ title: 'Simplify the solutions', latex: solutionLatex(variable, roots) });
  return { roots, steps };
}

function qToLatexPlain(q) {
  if (q.d === 1n) return q.n.toString();
  return `${q.n}/${q.d}`;
}

function solvePolynomial(coeffs, variable, ctx) {
  const p = polyTrim(coeffs);
  const deg = p.length - 1;
  if (deg < 0) throw new CalcError(ERROR_CODES.INFINITE_SOLUTIONS, `Every value of ${variable} satisfies the equation`);
  if (deg === 0) throw new CalcError(ERROR_CODES.NO_SOLUTION, 'The equation has no solution');
  if (deg === 1) {
    const b = p[0], a = p[1];
    const root = valueFromExpr(simplifyDiv(qToExpr(negQ(b)), qToExpr(a)));
    const steps = [
      { title: 'Write the equation in standard form', latex: `${polyToLatex(p, variable)} = 0` },
      { title: 'Isolate the variable term', latex: `${expressionToLatex(simplifyMul([qToExpr(a), { op: 'var', name: variable }]))} = ${expressionToLatex(qToExpr(negQ(b)))}` },
      { title: 'Divide both sides by the coefficient', latex: `${variable} = ${expressionToLatex(qToExpr(root))}` },
    ];
    return { roots: [root], steps };
  }
  if (deg === 2) {
    return solveQuadraticQ(p[2], p[1], p[0], variable, ctx);
  }
  // Higher degree: extract rational roots, then solve the remaining factor.
  const rational = rationalRootsQ(p);
  const steps = [{ title: 'Write the equation in standard form', latex: `${polyToLatex(p, variable)} = 0` }];
  let current = p;
  const exactRoots = [];
  const factors = [];
  for (const { root } of rational) {
    let acc = Qzero();
    for (let i = current.length - 1; i >= 0; i--) acc = addQ(mulQ(acc, root), current[i]);
    if (acc.n !== 0n) continue;
    exactRoots.push(root);
    factors.push([negQ(root), Qone()]);
    current = polyDivMod(current, [negQ(root), Qone()]).quotient;
    if (current.length <= 1) break;
  }
  if (exactRoots.length > 0) {
    const factorLatex = factors.map(f => `\\left(${polyToLatex(f, variable)}\\right)`).join('');
    const rest = current.length > 1 ? polyToLatex(current, variable) : '';
    steps.push({ title: 'Factor the polynomial', latex: `${factorLatex}${rest ? `(${rest})` : ''} = 0` });
  }
  let roots = exactRoots.slice();
  const remDeg = current.length - 1;
  if (remDeg === 1) {
    roots.push(divQ(negQ(current[0]), current[1]));
  } else if (remDeg === 2) {
    const sub = solveQuadraticQ(current[2], current[1], current[0], variable, ctx);
    for (const r of sub.roots) roots.push(r);
  } else if (remDeg >= 3) {
    const floats = current.map(c => ratToNumber(c));
    const cplx = polyRootsComplex(floats);
    for (const z of cplx) {
      if (!ctx.complex && Math.abs(z.im) > 1e-8) continue;
      if (Math.abs(z.im) < 1e-9) roots.push(F(z.re));
      else roots.push(complexToValue(z));
    }
  }
  if (roots.length === 0) throw new CalcError(ERROR_CODES.NO_SOLUTION, 'The equation has no solution');
  const out = dedupeValues(sortValues(roots.map(r => (r.k === 'q' ? r : r))));
  steps.push({ title: 'List the solutions', latex: solutionLatex(variable, out) });
  return { roots: out, steps };
}

function numericRootsNonPolynomial(e, variable, ctx) {
  const f = (x) => {
    const localCtx = { ...ctx, variables: { ...ctx.variables, [variable]: F(x) } };
    const z = evalFloatExpr(e, localCtx, null);
    if (!z) throw new CalcError(ERROR_CODES.FREE_VARIABLE, 'Expression has additional free variables');
    if (Math.abs(z.im) > 1e-9) return NaN;
    return z.re;
  };
  const a = -20, b = 20, steps = 2000;
  const roots = [];
  let prevX = a, prevY = f(a);
  if (Math.abs(prevY) < 1e-12) roots.push(prevX);
  for (let i = 1; i <= steps; i++) {
    const x = a + (b - a) * i / steps;
    const y = f(x);
    if (!Number.isFinite(y)) { prevX = x; prevY = y; continue; }
    if (Math.abs(y) < 1e-12) {
      roots.push(x);
    } else if (Number.isFinite(prevY) && prevY * y < 0) {
      let lo = prevX, hi = x, flo = prevY;
      for (let it = 0; it < 80; it++) {
        const mid = (lo + hi) / 2;
        const fm = f(mid);
        if (flo * fm <= 0) { hi = mid; } else { lo = mid; flo = fm; }
      }
      roots.push((lo + hi) / 2);
    }
    prevX = x; prevY = y;
  }
  // Polish with Newton's method where possible
  const polished = [];
  for (const r of roots) {
    let x = r;
    for (let it = 0; it < 10; it++) {
      const fx = f(x);
      const h = 1e-7;
      const dfx = (f(x + h) - f(x - h)) / (2 * h);
      if (!Number.isFinite(dfx) || Math.abs(dfx) < 1e-14) break;
      const nx = x - fx / dfx;
      if (Math.abs(nx - x) < 1e-13) { x = nx; break; }
      x = nx;
    }
    polished.push(x);
  }
  const unique = [];
  for (const r of polished.sort((x, y) => x - y)) {
    if (unique.length === 0 || Math.abs(unique[unique.length - 1] - r) > 1e-6) unique.push(r);
  }
  return unique;
}

function solveSingleEquation(e, variable, ctx) {
  const coeffs = polyFromExpr(expandExpr(e), variable);
  if (coeffs !== null) {
    const { roots, steps } = solvePolynomial(coeffs, variable, ctx);
    return { roots, steps };
  }
  const roots = numericRootsNonPolynomial(e, variable, ctx);
  if (roots.length === 0) throw new CalcError(ERROR_CODES.NO_SOLUTION, `No solution found for ${variable} in [-20, 20]`);
  const steps = [
    { title: 'Write the equation', latex: `${expressionToLatex(e)} = 0` },
    { title: 'Solve numerically', latex: solutionLatex(variable, roots.map(r => F(r))) },
  ];
  return { roots: roots.map(r => F(r)), steps };
}

function matrixAugmentedLatex(rows, augCol) {
  const cols = augCol ? `${'c'.repeat(rows[0].length - 1)}|c` : 'c'.repeat(rows[0].length);
  const body = rows.map(r => r.map(cell => expressionToLatex(numToExpr(cell))).join(' & ')).join(' \\\\ ');
  return `\\begin{array}{${cols}}${body}\\end{array}`;
}

function solveSystemEquations(eqs, varNames, ctx) {
  const vars = varNames && varNames.length ? varNames : [...new Set(eqs.flatMap(eq => [...freeVars(eq)]))].sort();
  if (eqs.length !== vars.length) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'The number of equations must match the number of unknowns');
  const A = [];
  const b = [];
  const eqLatex = [];
  for (const eq of eqs) {
    const f = eq.op === 'eq' ? simplifyExpr(makeAdd([eq.left, makeMul([eqQ(-1n), eq.right])])) : simplifyExpr(eq);
    eqLatex.push(eq.op === 'eq' ? `${expressionToLatex(eq.left)} = ${expressionToLatex(eq.right)}` : `${expressionToLatex(f)} = 0`);
    const row = [];
    for (const v of vars) {
      const dv = simplifyExpr(derivativeExpr(f, v));
      if (containsVar(dv, v) || [...freeVars(dv)].some(name => vars.includes(name))) {
        throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Only linear systems are supported');
      }
      row.push(valueFromExpr(dv));
    }
    const mapping = {};
    for (const v of vars) mapping[v] = { op: 'q', n: B0, d: B1 };
    const cExpr = simplifyExpr(substituteExpr(f, mapping));
    for (const v of vars) if (containsVar(cExpr, v)) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Only linear systems are supported');
    const cVal = valueFromExpr(cExpr);
    if (cVal.k !== 'q' && cVal.k !== 'f') throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Only linear systems with numeric coefficients are supported');
    A.push(row);
    b.push(negV(cVal));
  }
  const sol = solveLinearSystem({ k: 'm', rows: A }, { k: 'v', items: b });
  const steps = [];
  steps.push({ title: 'Write the system of equations', latex: `\\begin{cases} ${eqLatex.join(' \\\\ ')} \\end{cases}` });
  const aug = A.map((row, i) => [...row, b[i]]);
  steps.push({ title: 'Write the augmented matrix', latex: matrixAugmentedLatex(aug, true) });
  const rref = matrixRref({ k: 'm', rows: aug }).rows;
  steps.push({ title: 'Reduce the matrix', latex: matrixAugmentedLatex(rref, true) });
  const solLatex = vars.map((v, i) => `${v} = ${expressionToLatex(numToExpr(sol.items[i]))}`).join(',\\quad ');
  steps.push({ title: 'Read the solution', latex: solLatex });
  return { variables: vars, values: sol.items, steps };
}

// ---------------------------------------------------------------------------
// Evaluation of expressions and function calls
// ---------------------------------------------------------------------------
function compareValues(a, b) {
  if (a.k === 'q' && b.k === 'q') {
    const diff = subQ(a, b);
    return diff.n < 0n ? -1 : diff.n > 0n ? 1 : 0;
  }
  const ca = toComplexFloat(a), cb = toComplexFloat(b);
  if (Math.abs(ca.im) > 1e-12 || Math.abs(cb.im) > 1e-12) {
    throw new CalcError(ERROR_CODES.DOMAIN, 'Order comparison requires real numbers');
  }
  const tol = 1e-12 * Math.max(1, Math.abs(ca.re), Math.abs(cb.re));
  if (Math.abs(ca.re - cb.re) <= tol) return 0;
  return ca.re < cb.re ? -1 : 1;
}

function asBigIntValue(v, name) {
  if (v.k === 'q' && v.d === 1n) return v.n;
  if (v.k === 'f' && Number.isInteger(v.v) && Math.abs(v.v) < 1e15) return BigInt(v.v);
  throw new CalcError(ERROR_CODES.DOMAIN, `${name} expects an integer`);
}

function nCrBig(n, r) {
  if (r < 0n || r > n) return B0;
  if (r > n - r) r = n - r;
  let acc = B1;
  for (let i = 1n; i <= r; i += 1n) acc = (acc * (n - r + i)) / i;
  return acc;
}

function nPrBig(n, r) {
  if (r < 0n || r > n) return B0;
  let acc = B1;
  for (let i = 0n; i < r; i += 1n) acc *= (n - i);
  return acc;
}

function floorDivB(a, b) {
  // b > 0
  let q = a / b;
  if (a % b !== 0n && a < 0n) q -= 1n;
  return q;
}

function toBaseString(n, base) {
  if (n === B0) return '0';
  const digits = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  const neg = n < B0;
  let x = absB(n);
  const b = BigInt(base);
  let s = '';
  while (x > 0n) {
    s = digits[Number(x % b)] + s;
    x /= b;
  }
  return (neg ? '-' : '') + s;
}

function nextRandom(ctx) {
  let t = (ctx.rngState + 0x6D2B79F5) >>> 0;
  ctx.rngState = t;
  t = Math.imul(t ^ (t >>> 15), t | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}

function evalExpr(e, ctx) {
  if (!e) throw new CalcError(ERROR_CODES.SYNTAX, 'Empty expression');
  switch (e.op) {
    case 'q': return Q(e.n, e.d);
    case 'f': return F(e.v);
    case 'const': return evalConst(e.name, ctx);
    case 'var': {
      if (Object.prototype.hasOwnProperty.call(ctx.variables, e.name)) return ctx.variables[e.name];
      if (e.name.length === 1 || e.name.includes('_')) return S({ op: 'var', name: e.name });
      throw new CalcError(ERROR_CODES.UNDEFINED_SYMBOL, `Undefined symbol: ${e.name}`);
    }
    case 'add': {
      let acc = Qzero();
      let started = false;
      for (const a of e.args) {
        const v = evalExpr(a, ctx);
        if (!started) { acc = v; started = true; continue; }
        if (['m', 'v'].includes(acc.k) || ['m', 'v'].includes(v.k)) acc = matrixBinary('add', acc, v, ctx);
        else acc = addV(acc, v);
      }
      return acc;
    }
    case 'mul': {
      let acc = Qone();
      let started = false;
      for (const a of e.args) {
        const v = evalExpr(a, ctx);
        if (!started) { acc = v; started = true; continue; }
        if (['m', 'v'].includes(acc.k) || ['m', 'v'].includes(v.k)) acc = matrixBinary('mul', acc, v, ctx);
        else acc = mulV(acc, v);
      }
      return acc;
    }
    case 'div': {
      const a = evalExpr(e.args[0], ctx);
      const b = evalExpr(e.args[1], ctx);
      if (['m', 'v'].includes(a.k) || ['m', 'v'].includes(b.k)) return matrixBinary('div', a, b, ctx);
      return divV(a, b);
    }
    case 'pow': {
      const a = evalExpr(e.base, ctx);
      const b = evalExpr(e.exp, ctx);
      return powV(a, b, ctx);
    }
    case 'fact': {
      const v = evalExpr(e.arg, ctx);
      if (v.k === 'q') return Qint(factorialQ(v.n));
      if (v.k === 's') return S(simplifyCall('fact', [v.e]));
      throw new CalcError(ERROR_CODES.DOMAIN, 'Factorial expects a non-negative integer');
    }
    case 'call': return evalCall(e.name, e.args, ctx, e);
    case 'bit': {
      const W = BigInt(ctx.wordSize || 32);
      const mask = (1n << W) - 1n;
      const asInt = (v) => {
        if (v.k === 'q' && v.d === 1n) return v.n;
        if (v.k === 'f' && Number.isInteger(v.v) && Math.abs(v.v) < 1e15) return BigInt(v.v);
        throw new CalcError(ERROR_CODES.DOMAIN, `${e.name} expects integers`);
      };
      if (e.name === 'not') return Qint(mask ^ (asInt(evalExpr(e.args[0], ctx)) & mask));
      const a = asInt(evalExpr(e.args[0], ctx));
      const b = asInt(evalExpr(e.args[1], ctx));
      if (e.name === 'and') return Qint(a & b);
      if (e.name === 'or') return Qint(a | b);
      if (e.name === 'xor') return Qint(a ^ b);
      if (e.name === 'shl') return Qint(a << b);
      if (e.name === 'shr') return Qint(a >> b);
      const width = Number(W);
      const shift = ((Number(b) % width) + width) % width;
      const unsigned = a & mask;
      if (e.name === 'rol') {
        if (shift === 0) return Qint(unsigned);
        return Qint((((unsigned << BigInt(shift)) | (unsigned >> BigInt(width - shift))) & mask));
      }
      if (e.name === 'ror') {
        if (shift === 0) return Qint(unsigned);
        return Qint((((unsigned >> BigInt(shift)) | (unsigned << BigInt(width - shift))) & mask));
      }
      throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Unknown bitwise operator: ${e.name}`);
    }
    case 'cmp': {
      const l = evalExpr(e.left, ctx), r = evalExpr(e.right, ctx);
      const c = compareValues(l, r);
      let ok = false;
      if (e.name === '<') ok = c < 0;
      else if (e.name === '>') ok = c > 0;
      else if (e.name === '<=') ok = c <= 0;
      else if (e.name === '>=') ok = c >= 0;
      else if (e.name === '!=') ok = c !== 0;
      return { k: 'b', v: ok };
    }
    case 'eq': return S(e);
    case 'matrix': return { k: 'm', rows: e.rows.map(r => r.map(x => evalExpr(x, ctx))) };
    case 'vector': return { k: 'v', items: e.items.map(x => evalExpr(x, ctx)) };
    case 'neg': return negateValue(evalExpr(e.arg, ctx));
    default:
      throw new CalcError(ERROR_CODES.SYNTAX, `Unsupported expression node: ${e.op}`);
  }
}

function evalCall(name, argExprs, ctx, node) {
  const lname = name.toLowerCase();
  // User-defined functions
  if (ctx.functions && Object.prototype.hasOwnProperty.call(ctx.functions, name)) {
    return callUserFunction(name, ctx.functions[name], argExprs, ctx);
  }
  if (ctx.functions && Object.prototype.hasOwnProperty.call(ctx.functions, lname)) {
    return callUserFunction(lname, ctx.functions[lname], argExprs, ctx);
  }
  if (SYMBOLIC_FUNCTIONS.has(lname)) {
    if (['sum', 'product', 'prod'].includes(lname)) {
      const hasVariableArg = (argExprs.length === 4 || argExprs.length === 3)
        && argExprs[1] && argExprs[1].op === 'var' && !!varNameFromArg(argExprs[1]);
      if (hasVariableArg) return evalSymbolicCall(lname, argExprs, ctx);
    } else if (lname !== 'sum' && lname !== 'prod' && lname !== 'product') {
      return evalSymbolicCall(lname, argExprs, ctx);
    }
  }
  const args = argExprs.map(a => evalExpr(a, ctx));
  return applyFunctionValue(name, args, ctx, node);
}

function callUserFunction(name, fn, argExprs, ctx) {
  if (argExprs.length !== fn.params.length) {
    throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects ${fn.params.length} argument(s)`);
  }
  const args = argExprs.map(a => evalExpr(a, ctx));
  const subCtx = { ...ctx, variables: { ...ctx.variables } };
  fn.params.forEach((p, i) => { subCtx.variables[p] = args[i]; });
  return evalExpr(fn.body, subCtx);
}

function applyFunctionValue(name, args, ctx, node) {
  let lname = name.toLowerCase();
  const alias = {
    arcsin: 'asin', arccos: 'acos', arctan: 'atan', arsinh: 'asinh', arcosh: 'acosh', artanh: 'atanh',
    ncr: 'nCr', comb: 'nCr', npr: 'nPr', perm: 'nPr', sd: 'stdev', sdp: 'stdevp', var: 'variance',
    average: 'mean', inverse: 'inv', eig: 'eigenvalues', linsolve: 'solve_linear', subs: 'substitute', variancep: 'varp',
    factorial: 'fact', integral: 'integrate', derivative: 'diff', lg: 'log10', root: 'nthroot',
  };
  const orig = lname;
  if (alias[lname]) lname = alias[lname];
  if (!FUNCTION_SET.has(orig) && !FUNCTION_SET.has(lname) && !['ncr', 'npr', 'arcsin', 'arccos', 'arctan'].includes(orig)) {
    throw new CalcError(ERROR_CODES.UNKNOWN_FUNCTION, `Unknown function: ${name}`, node && Number.isInteger(node.pos) ? { position: node.pos } : {});
  }
  const requireArgs = (n) => {
    if (args.length !== n) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects ${n} argument(s)`);
  };
  switch (lname) {
    case 'sin': case 'cos': case 'tan': case 'cot': case 'sec': case 'csc': {
      requireArgs(1);
      return trigValue(lname, args[0], ctx);
    }
    case 'asin': case 'acos': case 'atan': {
      requireArgs(1);
      return inverseTrigValue(lname, args[0], ctx);
    }
    case 'atan2': {
      requireArgs(2);
      const z = floatCall('atan2', [toComplexFloat(args[0]), toComplexFloat(args[1])], ctx);
      return complexToValue(z);
    }
    case 'exp': {
      requireArgs(1);
      const a = args[0];
      if (a.k === 's') return valueFromExpr(simplifyCall('exp', [a.e]));
      if (a.k === 'q') return valueFromExpr(simplifyCall('exp', [qToExpr(a)]));
      if (a.k === 'f') return complexToValue(cExp({ re: a.v, im: 0 }));
      return complexToValue(cExp(toComplexFloat(a)));
    }
    case 'ln': case 'log10': case 'log2': case 'log': case 'lg': {
      if (lname === 'log' && args.length === 1) {
        if (args[0].k === 'q') {
          if (args[0].n === B0) throw new CalcError(ERROR_CODES.DOMAIN, 'Logarithm of zero is undefined');
          if (args[0].n < B0 && !ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Logarithm of a negative number requires complex mode');
        }
        if (args[0].k === 's' || args[0].k === 'q') return valueFromExpr(simplifyCall('log', [numToExpr(args[0])]));
        return complexToValue(floatCall('log', args.map(toComplexFloat), ctx));
      }
      const minArgs = lname === 'log' ? 1 : 1;
      if (args.length < minArgs || args.length > (lname === 'log' ? 2 : 1)) {
        throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects ${lname === 'log' ? 'one or two' : 'one'} argument(s)`);
      }
      if (args[0].k === 'q') {
        const q = args[0];
        if (q.n === B0) throw new CalcError(ERROR_CODES.DOMAIN, 'Logarithm of zero is undefined');
        if (q.n < B0 && !ctx.complex) throw new CalcError(ERROR_CODES.COMPLEX_DISABLED, 'Logarithm of a negative number requires complex mode');
      }
      if (args.every(a => a.k === 'q' || a.k === 's')) {
        const callName = lname === 'lg' ? 'log' : lname;
        return valueFromExpr(simplifyCall(callName, args.map(numToExpr)));
      }
      return complexToValue(floatCall(lname, args.map(toComplexFloat), ctx));
    }
    case 'sqrt': case 'cbrt': {
      requireArgs(1);
      return rootV(args[0], Qint(lname === 'sqrt' ? 2 : 3), ctx);
    }
    case 'nthroot': case 'root': {
      requireArgs(2);
      return rootV(args[0], args[1], ctx);
    }
    case 'polar': {
      if (args.length === 1) {
        const a = args[0];
        return { k: 'v', items: [applyFunctionValue('abs', [a], ctx), applyFunctionValue('arg', [a], ctx)] };
      }
      requireArgs(2);
      const r = toComplexFloat(args[0]);
      const th = toComplexFloat(args[1]);
      const unit = ctx.angleMode || 'rad';
      const rad = unit === 'deg' ? (th.re * Math.PI) / 180 : unit === 'grad' ? (th.re * Math.PI) / 200 : th.re;
      const re = r.re * Math.cos(rad) - r.im * Math.sin(rad);
      const im = r.re * Math.sin(rad) + r.im * Math.cos(rad);
      return complexToValue({ re, im });
    }
    case 'abs': {
      requireArgs(1);
      const a = args[0];
      if (a.k === 'q') return Q(absB(a.n), a.d);
      if (a.k === 'f') return F(Math.abs(a.v));
      if (a.k === 'g') {
        const re = Q(a.re, a.d), im = Q(a.im, a.d);
        const sq = addQ(mulQ(re, re), mulQ(im, im));
        return rootV(Q(sq.n, sq.d), Qint(2), ctx);
      }
      if (a.k === 'c') return F(Math.hypot(a.re, a.im));
      if (a.k === 's') return valueFromExpr(simplifyCall('abs', [a.e]));
      throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'abs expects a number');
    }
    case 'floor': case 'ceil': case 'round': case 'trunc': {
      if (lname === 'round' && args.length === 2) {
        const digitsArg = args[1];
        const digits = digitsArg.k === 'q' && digitsArg.d === 1n
          ? Number(digitsArg.n)
          : (digitsArg.k === 'f' && Number.isInteger(digitsArg.v) ? digitsArg.v : null);
        if (!Number.isInteger(digits)) throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'round digits must be a whole number');
        if (Math.abs(digits) > 100) throw new CalcError(ERROR_CODES.DOMAIN, 'round digits are out of range');
        const value = args[0];
        const scale = 10n ** BigInt(Math.abs(digits));
        const roundHalfAway = (n, d) => {
          const negative = n < 0n;
          const absN = negative ? -n : n;
          const q = (2n * absN + d) / (2n * d);
          return negative ? -q : q;
        };
        if (value.k === 'q') {
          if (digits >= 0) return Q(roundHalfAway(value.n * scale, value.d), scale);
          return Q(roundHalfAway(value.n, value.d * scale) * scale, 1n);
        }
        if (value.k === 'f') {
          const factor = 10 ** digits;
          const scaled = value.v * factor;
          return F((scaled >= 0 ? Math.floor(scaled + 0.5) : Math.ceil(scaled - 0.5)) / factor);
        }
        throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'round expects a real number');
      }
      requireArgs(1);
      const a = args[0];
      if (a.k === 'q') {
        let r;
        if (lname === 'floor') r = floorDivB(a.n, a.d);
        else if (lname === 'ceil') r = -floorDivB(-a.n, a.d);
        else if (lname === 'trunc') r = a.n / a.d;
        else {
          if (a.n >= 0n) r = floorDivB(a.n + a.d / 2n, a.d);
          else r = -floorDivB(-a.n + a.d / 2n, a.d);
        }
        return Qint(r);
      }
      if (a.k === 'f') {
        if (lname === 'floor') return Qint(BigInt(Math.floor(a.v)));
        if (lname === 'ceil') return Qint(BigInt(Math.ceil(a.v)));
        if (lname === 'trunc') return Qint(BigInt(Math.trunc(a.v)));
        return Qint(BigInt(a.v >= 0 ? Math.floor(a.v + 0.5) : Math.ceil(a.v - 0.5)));
      }
      if (a.k === 's') return S({ op: 'call', name: lname, args: [a.e] });
      throw new CalcError(ERROR_CODES.NOT_A_NUMBER, `${name} expects a real number`);
    }
    case 'sign': case 'sgn': {
      requireArgs(1);
      const c = compareValues(args[0], Qzero());
      return Qint(c > 0 ? 1 : c < 0 ? -1 : 0);
    }
    case 'mod': {
      requireArgs(2);
      const a = args[0], b = args[1];
      if (a.k === 'q' && b.k === 'q') {
        if (b.n === B0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
        const q = floorDivB(a.n * b.d, a.d * b.n);
        return subQ(a, mulQ(b, Q(q)));
      }
      const z = floatCall('mod', [toComplexFloat(a), toComplexFloat(b)], ctx);
      return complexToValue(z);
    }
    case 'gcd': case 'lcm': {
      if (args.length < 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects at least one argument`);
      const ints = args.map(a => asBigIntValue(a, name));
      if (ints.some(x => x < 0n)) throw new CalcError(ERROR_CODES.DOMAIN, `${name} expects non-negative integers`);
      let acc = ints[0];
      for (let i = 1; i < ints.length; i++) acc = lname === 'gcd' ? gcdB(acc, ints[i]) : lcmB(acc, ints[i]);
      return Qint(acc);
    }
    case 'fact': {
      requireArgs(1);
      const n = asBigIntValue(args[0], 'fact');
      return Qint(factorialQ(n));
    }
    case 'nCr': case 'nPr': {
      requireArgs(2);
      const n = asBigIntValue(args[0], name), r = asBigIntValue(args[1], name);
      if (n < 0n || r < 0n) throw new CalcError(ERROR_CODES.INVALID_ARGUMENT, `${name} expects non-negative integers`);
      if (r > n) throw new CalcError(ERROR_CODES.INVALID_ARGUMENT, `${name} expects r <= n`);
      return Qint(lname === 'nCr' ? nCrBig(n, r) : nPrBig(n, r));
    }
    case 'min': case 'max': {
      if (args.length === 0) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects at least one argument`);
      let items = args;
      if (args.length === 1 && (args[0].k === 'v' || args[0].k === 'm')) items = args[0].k === 'v' ? args[0].items : args[0].rows.flat();
      let best = items[0];
      for (let i = 1; i < items.length; i++) {
        const c = compareValues(items[i], best);
        if ((lname === 'min' && c < 0) || (lname === 'max' && c > 0)) best = items[i];
      }
      return best;
    }
    case 'mean': case 'median': case 'mode': case 'stdev': case 'stdevp': case 'variance': case 'varp':
    case 'linreg': case 'sum': case 'prod': case 'product': case 'normalpdf': case 'normalcdf':
    case 'binompdf': case 'binomcdf': case 'poissonpdf': case 'poissoncdf':
      return statsValue(lname, args, ctx);
    case 're': case 'im': {
      requireArgs(1);
      const a = args[0];
      if (a.k === 'q' || a.k === 'f') return lname === 're' ? a : Qzero();
      if (a.k === 'g') return Q(lname === 're' ? a.re : a.im, a.d);
      if (a.k === 'c') return F(lname === 're' ? a.re : a.im);
      if (a.k === 's') return S({ op: 'call', name: lname, args: [a.e] });
      throw new CalcError(ERROR_CODES.NOT_A_NUMBER, `${name} expects a number`);
    }
    case 'conj': {
      requireArgs(1);
      const a = args[0];
      if (a.k === 'q' || a.k === 'f') return a;
      if (a.k === 'g') return G(a.re, -a.im, a.d);
      if (a.k === 'c') return C(a.re, -a.im);
      if (a.k === 's') return S({ op: 'call', name: 'conj', args: [a.e] });
      throw new CalcError(ERROR_CODES.NOT_A_NUMBER, 'conj expects a number');
    }
    case 'arg': {
      requireArgs(1);
      const a = args[0];
      if (a.k === 'q' || a.k === 'g') {
        const g = asGauss(a.k === 'q' ? Q(a.n, a.d) : a);
        const re = g.re, im = g.im;
        if (re === B0 && im === B0) throw new CalcError(ERROR_CODES.DOMAIN, 'The argument of zero is undefined');
        let deg = null;
        if (re === B0) deg = im > B0 ? 90 : -90;
        else if (im === B0) deg = re > B0 ? 0 : 180;
        else if (absB(re) === absB(im)) deg = re > B0 ? (im > B0 ? 45 : -45) : (im > B0 ? 135 : -135);
        if (deg !== null) return angleFromDegrees(Qint(deg), ctx);
      }
      const z = toComplexFloat(a);
      return F(radToAngular(Math.atan2(z.im, z.re), ctx));
    }
    case 'cis': case 'rect': {
      requireArgs(1);
      const theta = args[0];
      const cosV = trigValue('cos', theta, ctx);
      const sinV = trigValue('sin', theta, ctx);
      return addV(cosV, mulV(sinV, G(B0, B1, B1)));
    }
    case 'deg': case 'degrees': {
      requireArgs(1);
      const a = args[0];
      if (ctx.angleMode === 'deg') return a;
      const factorExpr = ctx.angleMode === 'grad' ? { op: 'q', n: 10n, d: 9n } : simplifyDiv({ op: 'const', name: 'pi' }, eqQ(180n));
      if (a.k === 's') return valueFromExpr(simplifyMul([a.e, factorExpr]));
      return mulV(a, valueFromExpr(factorExpr));
    }
    case 'radians': {
      requireArgs(1);
      const a = args[0];
      if (ctx.angleMode === 'rad') return a;
      const factorExpr = ctx.angleMode === 'grad' ? { op: 'q', n: 10n, d: 9n } : simplifyDiv(eqQ(180n), { op: 'const', name: 'pi' });
      if (a.k === 's') return valueFromExpr(simplifyMul([a.e, factorExpr]));
      return mulV(a, valueFromExpr(factorExpr));
    }
    case 'bin': case 'oct': case 'hex': {
      requireArgs(1);
      const n = asBigIntValue(args[0], name);
      if (lname === 'bin') return { k: 't', s: (n < 0n ? '-' : '') + '0b' + toBaseString(absB(n), 2) };
      if (lname === 'oct') return { k: 't', s: (n < 0n ? '-' : '') + '0o' + toBaseString(absB(n), 8) };
      return { k: 't', s: (n < 0n ? '-' : '') + '0x' + toBaseString(absB(n), 16) };
    }
    case 'base': {
      requireArgs(2);
      const n = asBigIntValue(args[0], 'base');
      const b = Number(asBigIntValue(args[1], 'base'));
      if (b < 2 || b > 36) throw new CalcError(ERROR_CODES.DOMAIN, 'Base must be between 2 and 36');
      return { k: 't', s: toBaseString(n, b) };
    }
    case 'and': case 'or': case 'xor': {
      if (args.length < 2) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects at least two arguments`);
      const ints = args.map(a => asBigIntValue(a, name));
      let acc = ints[0];
      for (let i = 1; i < ints.length; i++) {
        if (lname === 'and') acc &= ints[i];
        else if (lname === 'or') acc |= ints[i];
        else acc ^= ints[i];
      }
      return Qint(acc);
    }
    case 'not': {
      requireArgs(1);
      return Qint(~asBigIntValue(args[0], 'not'));
    }
    case 'shl': case 'shr': {
      requireArgs(2);
      const a = asBigIntValue(args[0], name);
      const n = asBigIntValue(args[1], name);
      if (n < 0n) throw new CalcError(ERROR_CODES.DOMAIN, 'Shift count must be non-negative');
      return Qint(lname === 'shl' ? a << n : a >> n);
    }
    case 'det': case 'inv': case 'transpose': case 'rank': case 'trace': case 'rref':
    case 'eigenvalues': case 'solve_linear': case 'identity': case 'zeros': case 'dot': case 'cross': case 'norm': {
      return matrixFunction(lname, args, ctx);
    }
    case 'random': {
      if (args.length !== 0) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'random expects no arguments');
      return F(nextRandom(ctx));
    }
    case 'randint': {
      requireArgs(2);
      const lo = asBigIntValue(args[0], 'randint'), hi = asBigIntValue(args[1], 'randint');
      if (hi < lo) throw new CalcError(ERROR_CODES.DOMAIN, 'randint lower bound exceeds upper bound');
      const span = hi - lo + 1n;
      const r = nextRandom(ctx);
      return Qint(lo + BigInt(Math.floor(r * Number(span))));
    }
    case 'hypot': {
      if (args.length === 0) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'hypot expects at least one argument');
      const z = floatCall('hypot', args.map(toComplexFloat), ctx);
      return complexToValue(z);
    }
    case 'sinh': case 'cosh': case 'tanh': case 'asinh': case 'acosh': case 'atanh': case 'coth': case 'sech': case 'csch': {
      requireArgs(1);
      const a = args[0];
      if (a.k === 'q' && a.n === B0) return lname === 'cosh' ? Qone() : Qzero();
      if (a.k === 's') return S({ op: 'call', name: lname, args: [a.e] });
      return complexToValue(floatCall(lname, args.map(toComplexFloat), ctx));
    }
    default: {
      if (!FUNCTION_SET.has(lname)) throw new CalcError(ERROR_CODES.UNKNOWN_FUNCTION, `Unknown function: ${name}`);
      if (args.some(a => a.k === 's')) {
        return S({ op: 'call', name: lname, args: args.map(numToExpr) });
      }
      return complexToValue(floatCall(lname, args.map(toComplexFloat), ctx));
    }
  }
}

function matrixFunction(lname, args, ctx) {
  const matArg = (v) => {
    if (v.k !== 'm') throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `${lname} expects a matrix`);
    return v;
  };
  switch (lname) {
    case 'det': { if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'det expects one matrix'); return matrixDet(matArg(args[0])); }
    case 'inv': { if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'inv expects one matrix'); return matrixInverse(matArg(args[0])); }
    case 'transpose': { if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'transpose expects one matrix'); return matrixTranspose(matArg(args[0])); }
    case 'rank': { if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'rank expects one matrix'); return matrixRank(matArg(args[0])); }
    case 'trace': { if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'trace expects one matrix'); return matrixTrace(matArg(args[0])); }
    case 'rref': { if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'rref expects one matrix'); return matrixRref(matArg(args[0])); }
    case 'eigenvalues': { if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'eigenvalues expects one matrix'); return eigenvaluesValue(matArg(args[0])); }
    case 'solve_linear': {
      if (args.length !== 2) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'solve_linear expects a matrix and a vector');
      return solveLinearSystem(matArg(args[0]), args[1]);
    }
    case 'identity': {
      if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'identity expects one argument');
      const n = Number(asBigIntValue(args[0], 'identity'));
      if (n < 1 || n > 20) throw new CalcError(ERROR_CODES.DOMAIN, 'identity size must be between 1 and 20');
      return identityMatrix(n);
    }
    case 'zeros': {
      if (args.length < 1 || args.length > 2) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'zeros expects one or two arguments');
      const n = Number(asBigIntValue(args[0], 'zeros'));
      const m = args.length === 2 ? Number(asBigIntValue(args[1], 'zeros')) : n;
      if (n < 1 || m < 1 || n > 50 || m > 50) throw new CalcError(ERROR_CODES.DOMAIN, 'zeros size is out of range');
      const rows = [];
      for (let i = 0; i < n; i++) rows.push(new Array(m).fill(null).map(() => Qzero()));
      return { k: 'm', rows };
    }
    case 'dot': {
      if (args.length !== 2) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'dot expects two vectors');
      if (args[0].k !== 'v' || args[1].k !== 'v') throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'dot expects two vectors');
      return matrixBinary('mul', args[0], args[1], ctx);
    }
    case 'cross': {
      if (args.length !== 2) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'cross expects two vectors');
      const a = args[0], b = args[1];
      if (a.k !== 'v' || b.k !== 'v' || a.items.length !== 3 || b.items.length !== 3) throw new CalcError(ERROR_CODES.DIMENSION, 'cross expects two 3-dimensional vectors');
      const [a1, a2, a3] = a.items, [b1, b2, b3] = b.items;
      return {
        k: 'v',
        items: [
          subV(mulV(a2, b3), mulV(a3, b2)),
          subV(mulV(a3, b1), mulV(a1, b3)),
          subV(mulV(a1, b2), mulV(a2, b1)),
        ],
      };
    }
    case 'norm': {
      if (args.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'norm expects one vector');
      const a = args[0];
      if (a.k !== 'v') throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'norm expects a vector');
      let acc = Qzero();
      for (const x of a.items) acc = addV(acc, mulV(x, x));
      return rootV(acc, Qint(2), ctx);
    }
    default:
      throw new CalcError(ERROR_CODES.UNKNOWN_FUNCTION, `Unknown function: ${lname}`);
  }
}

// ---------------------------------------------------------------------------
// Symbolic call handlers: diff, integrate, limit, series, solve, simplify, ...
// ---------------------------------------------------------------------------
const GL16_X = [0.0950125098376374, 0.2816035507792589, 0.4580167776572274, 0.6178762444026438,
  0.7554044083550030, 0.8656312023878318, 0.9445750230732326, 0.9894009349916499];
const GL16_W = [0.1894506104550685, 0.1826034150449236, 0.1691565193950025, 0.1495959888165767,
  0.1246289712555339, 0.0951585116824928, 0.0622535239386479, 0.0271524594117541];

function gaussLegendre16(f, a, b) {
  const mid = (a + b) / 2;
  const half = (b - a) / 2;
  let sum = 0;
  for (let i = 0; i < 8; i++) {
    const dx = half * GL16_X[i];
    sum += GL16_W[i] * (f(mid + dx) + f(mid - dx));
  }
  return sum * half;
}

function definiteIntegralNumeric(e, v, lo, hi, ctx) {
  const a = evalFloatExpr(lo, ctx, null);
  const b = evalFloatExpr(hi, ctx, null);
  if (!a || !b || Math.abs(a.im) > 1e-12 || Math.abs(b.im) > 1e-12) {
    throw new CalcError(ERROR_CODES.DOMAIN, 'Integration limits must be real numbers');
  }
  const f = (x) => {
    const localCtx = { ...ctx, variables: { ...ctx.variables, [v]: F(x) } };
    const z = evalFloatExpr(e, localCtx, null);
    if (!z) throw new CalcError(ERROR_CODES.FREE_VARIABLE, 'The integrand contains free variables');
    if (Math.abs(z.im) > 1e-9) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Numeric integration of complex values is not supported');
    return z.re;
  };
  return F(gaussLegendre16(f, a.re, b.re));
}

function definiteIntegral(e, v, lo, hi, ctx) {
  const anti = antiDerivative(e, v);
  if (anti) {
    const Fb = simplifyExpr(substituteExpr(anti, { [v]: hi }));
    const Fa = simplifyExpr(substituteExpr(anti, { [v]: lo }));
    const diff = simplifyExpr(makeAdd([Fb, simplifyMul([eqQ(-1n), Fa])]));
    if (freeVars(diff).size === 0) {
      try {
        const val = evalExpr(diff, ctx);
        if (val.k !== 's' || freeVars(val.e).size === 0) return { value: val, anti };
      } catch (err) { /* fall back to numeric */ }
    }
  }
  return { value: definiteIntegralNumeric(e, v, lo, hi, ctx), anti: anti || null };
}

function limitExpr(e, v, pointExpr, direction, ctx) {
  // Limits at +-infinity (Richardson extrapolation from two large arguments)
  if (pointExpr && pointExpr.op === 'const' && pointExpr.name === 'infinity') {
    const sign = direction === 'left' ? -1 : 1;
    const probe = (x) => {
      const localCtx = { ...ctx, variables: { ...ctx.variables, [v]: F(x) } };
      return evalFloatExpr(e, localCtx, null);
    };
    try {
      const z1 = probe(sign * 1e5);
      const z2 = probe(sign * 2e5);
      if (!z1 || !z2 || !Number.isFinite(z1.re) || !Number.isFinite(z2.re)) {
        throw new CalcError(ERROR_CODES.DOMAIN, 'The limit does not exist');
      }
      const re = 2 * z2.re - z1.re;
      const im = 2 * z2.im - z1.im;
      if (!Number.isFinite(re)) throw new CalcError(ERROR_CODES.DOMAIN, 'The limit does not exist');
      if (Math.abs(im) <= 1e-12 * Math.max(1, Math.abs(re))) {
        if (Math.abs(re) < 1e-12) return F(0);
        return F(re);
      }
      return complexToValue({ re, im });
    } catch (err) {
      if (err instanceof CalcError) throw err;
      throw new CalcError(ERROR_CODES.DOMAIN, 'Limit point must be a real number');
    }
  }
  // Direct substitution
  try {
    const direct = simplifyExpr(substituteExpr(e, { [v]: pointExpr }));
    if (freeVars(direct).size === 0) {
      const val = evalExpr(direct, ctx);
      const z = toComplexFloat(val);
      if (Number.isFinite(z.re) && Number.isFinite(z.im)) return val;
    }
  } catch (err) { /* indeterminate form or pole — continue */ }
  // L'Hopital for 0/0
  if (e.op === 'div') {
    const u = e.args[0], w = e.args[1];
    try {
      const u0 = evalExpr(simplifyExpr(substituteExpr(u, { [v]: pointExpr })), ctx);
      const w0 = evalExpr(simplifyExpr(substituteExpr(w, { [v]: pointExpr })), ctx);
      if (isZeroVal(u0) && isZeroVal(w0)) {
        const e2 = simplifyDiv(derivativeExpr(u, v), derivativeExpr(w, v));
        return limitExpr(e2, v, pointExpr, direction, ctx);
      }
    } catch (err) { /* continue to numeric */ }
  }
  const p = evalFloatExpr(pointExpr, ctx, null);
  if (!p || Math.abs(p.im) > 1e-12) throw new CalcError(ERROR_CODES.DOMAIN, 'Limit point must be a real number');
  const point = p.re;
  const evalAt = (x) => {
    const localCtx = { ...ctx, variables: { ...ctx.variables, [v]: F(x) } };
    return evalFloatExpr(e, localCtx, null);
  };
  const h = 1e-5;
  try {
    if (direction === 'left') {
      const l = evalAt(point - h);
      if (!l) throw new CalcError(ERROR_CODES.FREE_VARIABLE, 'The expression contains free variables');
      return complexToValue(l);
    }
    if (direction === 'right') {
      const r = evalAt(point + h);
      if (!r) throw new CalcError(ERROR_CODES.FREE_VARIABLE, 'The expression contains free variables');
      return complexToValue(r);
    }
    const l = evalAt(point - h), r = evalAt(point + h);
    if (!l || !r) throw new CalcError(ERROR_CODES.FREE_VARIABLE, 'The expression contains free variables');
    const scale = Math.max(1, Math.hypot(l.re, l.im));
    if (Math.hypot(l.re - r.re, l.im - r.im) < 1e-2 * scale) {
      return complexToValue({ re: (l.re + r.re) / 2, im: (l.im + r.im) / 2 });
    }
    throw new CalcError(ERROR_CODES.LIMIT_DOES_NOT_EXIST, 'The limit does not exist');
  } catch (err) {
    if (err instanceof CalcError) throw err;
    throw new CalcError(ERROR_CODES.LIMIT_DOES_NOT_EXIST, 'The limit does not exist');
  }
}

function seriesExpr(e, v, pointExpr, order, ctx) {
  const terms = [];
  let deriv = e;
  let fact = B1;
  for (let k = 0; k <= order; k++) {
    const at = simplifyExpr(substituteExpr(deriv, { [v]: pointExpr }));
    if (freeVars(at).size === 0) {
      try {
        const coeffVal = evalExpr(at, ctx);
        const coeffExpr = numToExpr(coeffVal);
        let term = simplifyDiv(coeffExpr, { op: 'q', n: fact, d: B1 });
        if (k > 0) {
          const diff = simplifyAdd([{ op: 'var', name: v }, simplifyMul([eqQ(-1n), pointExpr])]);
          term = simplifyMul([term, simplifyPow(diff, { op: 'q', n: BigInt(k), d: B1 })]);
        }
        terms.push(term);
      } catch (err) { /* skip non-numeric derivative at this order */ }
    }
    if (k < order) {
      deriv = simplifyExpr(derivativeExpr(deriv, v));
      fact *= BigInt(k + 1);
    }
  }
  if (terms.length === 0) return null;
  return simplifyAdd(terms);
}

function faulhaber(degree, nExpr) {
  const n = nExpr;
  const one = EQ1();
  if (degree === 0) return n;
  if (degree === 1) return simplifyDiv(simplifyMul([n, simplifyAdd([n, one])]), eqQ(2n));
  if (degree === 2) return simplifyDiv(simplifyMul([n, simplifyAdd([n, one]), simplifyAdd([simplifyMul([eqQ(2n), n]), one])]), eqQ(6n));
  if (degree === 3) return simplifyPow(simplifyDiv(simplifyMul([n, simplifyAdd([n, one])]), eqQ(2n)), eqQ(2n));
  return null;
}

function symbolicSumProduct(kind, body, varName, startExpr, endExpr, ctx) {
  let startV = null, endV = null;
  try { startV = evalExpr(startExpr, ctx); } catch (err) { startV = null; }
  try { endV = evalExpr(endExpr, ctx); } catch (err) { endV = null; }
  const asInt = (v) => (v && v.k === 'q' && v.d === 1n ? v.n : null);
  const s = asInt(startV), e = asInt(endV);
  if (s !== null && e !== null) {
    if (e - s > 10000n) throw new CalcError(ERROR_CODES.DOMAIN, 'The iteration count is too large');
    let acc = kind === 'sum' ? Qzero() : Qone();
    for (let k = s; k <= e; k += 1n) {
      const sub = simplifyExpr(substituteExpr(body, { [varName]: { op: 'q', n: k, d: 1n } }));
      const val = evalExpr(sub, ctx);
      acc = kind === 'sum' ? addV(acc, val) : mulV(acc, val);
    }
    return acc;
  }
  if (kind === 'sum' && endExpr.op === 'var' && s !== null) {
    const poly = polyFromExpr(expandExpr(body), varName);
    if (poly) {
      let acc = EQ0();
      for (let i = 0; i < poly.length; i++) {
        const c = poly[i];
        if (c.n === B0) continue;
        const formula = faulhaber(i, endExpr);
        if (!formula) return null;
        acc = simplifyAdd([acc, simplifyMul([qToExpr(c), formula])]);
      }
      if (s > 1n) {
        let subTotal = EQ0();
        for (let i = 0; i < poly.length; i++) {
          const c = poly[i];
          if (c.n === B0) continue;
          let total = B0;
          for (let k = 1n; k <= s - 1n; k += 1n) total += powB(k, BigInt(i));
          subTotal = simplifyAdd([subTotal, simplifyMul([qToExpr(c), { op: 'q', n: total, d: 1n }])]);
        }
        acc = simplifyAdd([acc, simplifyMul([eqQ(-1n), subTotal])]);
      }
      return valueFromExpr(acc);
    }
  }
  return null;
}

function factorExpr(e, ctx) {
  const expanded = simplifyExpr(expandExpr(e));
  const fv = [...freeVars(expanded)];
  if (fv.length !== 1) return expanded;
  const v = fv[0];
  const poly = polyFromExpr(expanded, v);
  if (!poly || poly.length <= 2) return expanded;
  const rational = rationalRootsQ(poly);
  if (rational.length === 0) return expanded;
  let current = poly;
  const roots = [];
  for (const { root } of rational) {
    let acc = Qzero();
    for (let i = current.length - 1; i >= 0; i--) acc = addQ(mulQ(acc, root), current[i]);
    if (acc.n !== 0n) continue;
    roots.push(root);
    current = polyDivMod(current, [negQ(root), Qone()]).quotient;
  }
  if (roots.length === 0) return expanded;
  // P = current(x) * prod(x - p_i/q_i) = current(x) / prod(q_i) * prod(q_i x - p_i)
  let qprod = B1;
  for (const r of roots) qprod *= r.d;
  const restScaled = polyScale(current, Q(B1, qprod));
  const out = [];
  for (const r of roots) {
    // q x - p (reduced): r.n may be negative, r.d positive.
    out.push(polyToExpr([Q(-r.n, 1n), Q(r.d, 1n)], v));
  }
  if (polyDegree(restScaled) > 0) out.push(polyToExpr(restScaled, v));
  else if (restScaled.length === 1 && !(restScaled[0].n === 1n && restScaled[0].d === 1n)) out.unshift(qToExpr(restScaled[0]));
  return simplifyMul(out);
}


// ---------------------------------------------------------------------------
// Partial fractions over the rationals
// ---------------------------------------------------------------------------
function qEquals(a, b) { return a.n * b.d === b.n * a.d; }

function polyMonicQ(p) {
  const t = polyTrim(p);
  if (t.length === 0) return t;
  return polyScale(t, divQ(Qone(), t[t.length - 1]));
}

function polyContentPositiveQ(p) {
  const t = polyTrim(p);
  if (t.length === 0) return Qzero();
  let lcm = B1;
  for (const c of t) lcm = lcmB(lcm, c.d);
  let g = B0;
  for (const c of t) g = gcdB(g, absB(c.n * (lcm / c.d)));
  if (g === B0) return Qzero();
  return Q(g, lcm);
}

function polyPrimitivePartsQ(p) {
  const t = polyTrim(p);
  if (t.length === 0) return { scalar: Qzero(), poly: [] };
  const content = polyContentPositiveQ(t);
  let prim = t.map(c => Q(c.n * (content.d / c.d), content.n));
  let scalar = content;
  if (prim[prim.length - 1].n < B0) {
    prim = prim.map(c => negQ(c));
    scalar = negQ(scalar);
  }
  return { scalar, poly: polyTrim(prim) };
}

function polyGcdQ(a, b) {
  let x = polyTrim(a), y = polyTrim(b);
  while (y.length > 0) {
    const r = polyDivMod(x, y).remainder;
    x = y; y = r;
  }
  return x.length > 0 ? polyMonicQ(x) : [];
}

function polyPowQ(p, n) {
  let acc = [Qone()];
  for (let i = 0; i < n; i++) acc = polyMul(acc, p);
  return acc;
}

function polyExtendedGcdQ(a, b) {
  let oldR = polyTrim(a), r = polyTrim(b);
  let oldS = [Qone()], s = [];
  let oldT = [], t = [Qone()];
  while (r.length > 0) {
    const dm = polyDivMod(oldR, r);
    const q = dm.quotient;
    const nextR = dm.remainder;
    const nextS = polySub(oldS, polyMul(q, s));
    const nextT = polySub(oldT, polyMul(q, t));
    oldR = r; r = nextR;
    oldS = s; s = nextS;
    oldT = t; t = nextT;
  }
  return { g: oldR, s: oldS, t: oldT };
}

function polyInverseModQ(a, modulus) {
  const { g, s } = polyExtendedGcdQ(a, modulus);
  if (polyDegree(g) !== 0) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Partial fraction factors are not coprime');
  return polyScale(s, divQ(Qone(), g[0]));
}

function rationalFromExpr(e, v) {
  const cap = 40;
  const ok = (r) => (r && r.num.length <= cap && r.den.length <= cap ? r : null);
  if (!e) return null;
  switch (e.op) {
    case 'q': return { num: polyTrim([Q(e.n, e.d)]), den: [Qone()] };
    case 'f': return { num: polyTrim([fromDecimalString(String(e.v))]), den: [Qone()] };
    case 'var': return e.name === v ? { num: [Qzero(), Qone()], den: [Qone()] } : null;
    case 'neg': {
      const r = rationalFromExpr(e.arg, v);
      return r ? ok({ num: polyScale(r.num, Q(-1n)), den: r.den }) : null;
    }
    case 'add': {
      let acc = { num: [], den: [Qone()] };
      for (const a of e.args) {
        const r = rationalFromExpr(a, v);
        if (!r) return null;
        acc = ok({ num: polyAdd(polyMul(acc.num, r.den), polyMul(r.num, acc.den)), den: polyMul(acc.den, r.den) });
        if (!acc) return null;
      }
      return acc;
    }
    case 'mul': {
      let acc = { num: [Qone()], den: [Qone()] };
      for (const a of e.args) {
        const r = rationalFromExpr(a, v);
        if (!r) return null;
        acc = ok({ num: polyMul(acc.num, r.num), den: polyMul(acc.den, r.den) });
        if (!acc) return null;
      }
      return acc;
    }
    case 'div': {
      const a = rationalFromExpr(e.args[0], v);
      const b = rationalFromExpr(e.args[1], v);
      if (!a || !b || polyIsZero(b.num)) return null;
      return ok({ num: polyMul(a.num, b.den), den: polyMul(a.den, b.num) });
    }
    case 'pow': {
      if (e.exp.op !== 'q' || e.exp.d !== 1n) return null;
      const n = e.exp.n;
      if (n > 32n || n < -32n) return null;
      const b = rationalFromExpr(e.base, v);
      if (!b) return null;
      if (n >= 0n) return ok({ num: polyPowQ(b.num, Number(n)), den: polyPowQ(b.den, Number(n)) });
      if (polyIsZero(b.num)) return null;
      return ok({ num: polyPowQ(b.den, Number(-n)), den: polyPowQ(b.num, Number(-n)) });
    }
    default: return null;
  }
}

function rationalSqrtQ(q) {
  if (q.n < B0) return null;
  const rn = perfectSqrtB(q.n), rd = perfectSqrtB(q.d);
  if (rn === null || rd === null) return null;
  return Q(rn, rd);
}

function factorQuarticSplitQ(f) {
  const p = polyTrim(f);
  if (p.length !== 5) return null;
  const lead = p[4];
  const B = divQ(p[3], lead), C = divQ(p[2], lead), D = divQ(p[1], lead), E = divQ(p[0], lead);
  const r0 = addQ(subQ(mulQ(mulQ(C, E), Q(4n)), mulQ(mulQ(B, B), E)), negQ(mulQ(D, D)));
  const r1 = subQ(mulQ(B, D), mulQ(E, Q(4n)));
  const r2 = negQ(C);
  const resolvent = [r0, r1, r2, Qone()];
  const roots = [];
  const seen = new Set();
  for (const item of rationalRootsQ(resolvent)) {
    const key = `${item.root.n}/${item.root.d}`;
    if (seen.has(key)) continue;
    seen.add(key);
    roots.push(item.root);
  }
  for (const u of roots) {
    const pr = subQ(C, u);
    const disc1 = subQ(mulQ(B, B), mulQ(pr, Q(4n)));
    const s1 = rationalSqrtQ(disc1);
    if (!s1) continue;
    const disc2 = subQ(mulQ(u, u), mulQ(E, Q(4n)));
    const s2 = rationalSqrtQ(disc2);
    if (!s2) continue;
    const pcoef = divQ(addQ(B, s1), Q(2n));
    const rcoef = divQ(subQ(B, s1), Q(2n));
    for (const sign of [1, -1]) {
      const s2s = sign === 1 ? s2 : negQ(s2);
      const qcoef = divQ(addQ(u, s2s), Q(2n));
      const scoef = divQ(subQ(u, s2s), Q(2n));
      if (qEquals(addQ(mulQ(pcoef, scoef), mulQ(qcoef, rcoef)), D)) {
        const f1 = [qcoef, pcoef, Qone()];
        const f2 = [scoef, rcoef, Qone()];
        if (polyDegree(f1) === 2 && polyDegree(f2) === 2) return [polyMonicQ(f1), polyMonicQ(f2)];
      }
    }
  }
  return null;
}

function factorMonicQ(f) {
  let p = polyTrim(f);
  const out = [];
  if (p.length <= 1) return out;
  for (const item of rationalRootsQ(p)) {
    const lin = [negQ(item.root), Qone()];
    const dm = polyDivMod(p, lin);
    if (dm.remainder.length === 0) {
      out.push(lin);
      p = dm.quotient;
    }
  }
  p = polyTrim(p);
  const n = polyDegree(p);
  if (n <= 0) return out;
  const monic = polyMonicQ(p);
  if (n <= 3) { out.push(monic); return out; }
  if (n === 4) {
    const split = factorQuarticSplitQ(monic);
    if (split) {
      out.push(...factorMonicQ(split[0]));
      out.push(...factorMonicQ(split[1]));
      return out;
    }
  }
  out.push(monic);
  return out;
}

function polyFactorKey(prim) {
  return prim.slice().reverse().map(c => `${c.n}/${c.d}`).join(',');
}

function factorPolynomialQ(qpoly) {
  const t = polyTrim(qpoly);
  if (t.length === 0) return { scalar: Qzero(), factors: [] };
  if (t.length === 1) return { scalar: t[0], factors: [] };
  const parts = polyPrimitivePartsQ(t);
  let scalar = parts.scalar;
  let p = parts.poly;
  const map = new Map();
  const addFactor = (f) => {
    const fp = polyPrimitivePartsQ(f);
    scalar = mulQ(scalar, fp.scalar);
    const key = polyFactorKey(fp.poly);
    const existing = map.get(key);
    if (existing) existing.mult += 1;
    else map.set(key, { poly: fp.poly, mult: 1 });
  };
  let kx = 0;
  while (p.length > 1 && p[0].n === B0) { p = p.slice(1); kx += 1; }
  if (kx > 0) map.set(polyFactorKey([Qzero(), Qone()]), { poly: [Qzero(), Qone()], mult: kx });
  if (p.length > 1) {
    const lead = p[p.length - 1];
    scalar = mulQ(scalar, lead);
    const monic = polyScale(p, divQ(Qone(), lead));
    for (const f of factorMonicQ(monic)) addFactor(f);
  }
  const factors = [...map.values()].sort((a, b) => {
    const ka = polyFactorKey(a.poly), kb = polyFactorKey(b.poly);
    return ka < kb ? -1 : ka > kb ? 1 : 0;
  });
  return { scalar, factors };
}

function partialFractionExpr(e, variable) {
  const rat = rationalFromExpr(e, variable);
  if (!rat) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Partial fractions require a rational function of a single variable');
  let P = polyTrim(rat.num), Qd = polyTrim(rat.den);
  if (Qd.length === 0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  if (P.length === 0) return EQ0();
  const g = polyGcdQ(P, Qd);
  if (polyDegree(g) > 0) {
    P = polyDivMod(P, g).quotient;
    Qd = polyDivMod(Qd, g).quotient;
  }
  const norm = polyPrimitivePartsQ(Qd);
  if (norm.poly.length === 0) throw new CalcError(ERROR_CODES.DIVISION_BY_ZERO, 'Division by zero');
  P = polyScale(P, divQ(Qone(), norm.scalar));
  Qd = norm.poly;
  if (Qd.length === 1) {
    return simplifyExpr(polyToExpr(polyScale(P, divQ(Qone(), Qd[0])), variable));
  }
  const dm = polyDivMod(P, Qd);
  const polynomialPart = dm.quotient.length ? polyToExpr(dm.quotient, variable) : EQ0();
  if (dm.remainder.length === 0) return simplifyExpr(polynomialPart);
  const factored = factorPolynomialQ(Qd);
  const Prem = polyScale(dm.remainder, divQ(Qone(), factored.scalar));
  let Qprod = [Qone()];
  for (const f of factored.factors) Qprod = polyMul(Qprod, polyPowQ(f.poly, f.mult));
  const terms = [];
  for (const f of factored.factors) {
    const fp = f.poly, m = f.mult;
    const Qi = polyPowQ(fp, m);
    const Mi = polyDivMod(Qprod, Qi).quotient;
    const Si = polyInverseModQ(Mi, Qi);
    let T = polyDivMod(polyMul(Prem, Si), Qi).remainder;
    const cj = [];
    for (let j = 0; j < m; j++) {
      const step = polyDivMod(T, fp);
      cj.push(step.remainder);
      T = step.quotient;
    }
    for (let j = 0; j < m; j++) {
      let numP = polyTrim(cj[j]);
      if (numP.length === 0) continue;
      const power = m - j;
      const negative = numP[numP.length - 1].n < B0;
      if (negative) numP = numP.map(c => negQ(c));
      const numExpr = polyToExpr(numP, variable);
      let denExpr = polyToExpr(fp, variable);
      if (power !== 1) denExpr = simplifyPow(denExpr, { op: 'q', n: BigInt(power), d: 1n });
      let term = simplifyDiv(numExpr, denExpr);
      if (negative) term = simplifyMul([eqQ(-1n), term]);
      terms.push(term);
    }
  }
  const partsOut = [];
  if (!isZeroExpr(polynomialPart)) partsOut.push(polynomialPart);
  partsOut.push(...terms);
  return simplifyAdd(partsOut);
}

function varNameFromArg(e) {
  if (!e) return null;
  if (e.op === 'var') return e.name;
  return null;
}

function solveEquationsList(eqExprs, varNames, ctx) {
  const vars = varNames && varNames.length ? varNames : [...new Set(eqExprs.flatMap(eq => [...freeVars(eq)]))].sort();
  if (eqsAreIdentitySet(eqExprs, vars)) {
    const values = [];
    const variable = vars[0];
    for (const eq of eqExprs) {
      const side = eq.left.op === 'var' && eq.left.name === variable ? eq.right : eq.left;
      values.push(evalExpr(side, ctx));
    }
    return { k: 'solution', solutions: values.map(value => ({ variable: vars[0], value })), steps: [] };
  }
  const res = solveSystemEquations(eqExprs, vars, ctx);
  return {
    k: 'solution',
    solutions: res.variables.map((v, i) => ({ variable: v, value: res.values[i] })),
    steps: res.steps,
  };
}

function eqsAreIdentitySet(eqExprs, vars) {
  if (vars.length !== 1) return false;
  const variable = vars[0];
  return eqExprs.every(eq => {
    if (eq.op !== 'eq') return false;
    const lVar = eq.left.op === 'var' && eq.left.name === variable && !containsVar(eq.right, variable);
    const rVar = eq.right.op === 'var' && eq.right.name === variable && !containsVar(eq.left, variable);
    return lVar || rVar;
  });
}

function evalSymbolicCall(lname, argExprs, ctx) {
  const name = lname.toLowerCase();
  switch (name) {
    case 'diff': case 'derivative': {
      if (argExprs.length < 1 || argExprs.length > 3) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'diff expects an expression, an optional variable and an optional order');
      const expr = argExprs[0];
      let variable = varNameFromArg(argExprs[1]);
      if (!variable) {
        const fv = [...freeVars(expr)];
        if (fv.length === 1) variable = fv[0];
        else if (fv.length === 0) variable = 'x';
        else throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Specify the variable to differentiate with respect to (found ${fv.join(', ')})`);
      }
      let order = 1;
      if (argExprs[2]) {
        const ov = evalExpr(argExprs[2], ctx);
        if (ov.k !== 'q' || ov.d !== 1n || ov.n < 1n) throw new CalcError(ERROR_CODES.DOMAIN, 'Derivative order must be a positive integer');
        order = Number(ov.n);
        if (order > 10) throw new CalcError(ERROR_CODES.DOMAIN, 'Derivative order is too large');
      }
      let d = expr;
      for (let i = 0; i < order; i++) d = derivativeExpr(d, variable);
      d = simplifyExpr(d);
      return valueFromExpr(d);
    }
    case 'integrate': case 'integral': {
      if (argExprs.length < 1 || argExprs.length > 4) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'integrate expects an expression and optional variable and limits');
      const expr = argExprs[0];
      let variable = null;
      let lower = null, upper = null;
      if (argExprs.length === 2 && argExprs[1].op === 'vector') {
        const items = argExprs[1].items;
        variable = varNameFromArg(items[0]);
        lower = items[1] || null;
        upper = items[2] || null;
      } else {
        variable = varNameFromArg(argExprs[1]);
        lower = argExprs[2] || null;
        upper = argExprs[3] || null;
      }
      if (!variable) {
        const fv = [...freeVars(expr)];
        if (fv.length === 1) variable = fv[0];
        else if (fv.length === 0) variable = 'x';
        else throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Specify the integration variable (found ${fv.join(', ')})`);
      }
      if (lower && upper) {
        const res = definiteIntegral(expr, variable, lower, upper, ctx);
        const steps = [];
        if (res.anti && [...freeVars(res.anti)].every(name => name === variable)) {
          steps.push({
            title: 'Find an antiderivative',
            latex: `\\int ${expressionToLatex(expr)} \\, d${variable} = ${expressionToLatex(res.anti)} + C`,
          });
          steps.push({
            title: 'Evaluate between the limits',
            latex: `\\left[${expressionToLatex(res.anti)}\\right]_{${expressionToLatex(lower)}}^{${expressionToLatex(upper)}} = ${expressionToLatex(numToExpr(res.value))}`,
          });
        } else {
          steps.push({
            title: 'Integrate numerically',
            latex: `\\int_{${expressionToLatex(lower)}}^{${expressionToLatex(upper)}} ${expressionToLatex(expr)} \\, d${variable} \\approx ${expressionToLatex(numToExpr(res.value))}`,
          });
        }
        res.value.steps = steps;
        return res.value;
      }
      const anti = antiDerivative(expr, variable);
      if (anti === null) throw new CalcError(ERROR_CODES.NO_CLOSED_FORM, 'No closed-form antiderivative was found');
      const out = valueFromExpr(anti);
      out.steps = [{ title: 'Find an antiderivative', latex: `\\int ${expressionToLatex(expr)} \\, d${variable} = ${expressionToLatex(anti)} + C` }];
      return out;
    }
    case 'limit': {
      if (argExprs.length < 3) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'limit expects an expression, a variable and a point');
      const variable = varNameFromArg(argExprs[1]);
      if (!variable) throw new CalcError(ERROR_CODES.SYNTAX, 'limit expects a variable as its second argument');
      let direction = null;
      if (argExprs[3]) direction = varNameFromArg(argExprs[3]) || (argExprs[3].op === 'text' ? argExprs[3].text : null);
      return limitExpr(argExprs[0], variable, argExprs[2], direction, ctx);
    }
    case 'series': {
      if (argExprs.length < 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'series expects an expression');
      const expr = argExprs[0];
      let variable = varNameFromArg(argExprs[1]);
      if (!variable) {
        const fv = [...freeVars(expr)];
        variable = fv.length === 1 ? fv[0] : 'x';
      }
      const point = argExprs[2] || EQ0();
      let order = 5;
      if (argExprs[3]) {
        const ov = evalExpr(argExprs[3], ctx);
        if (ov.k !== 'q' || ov.d !== 1n || ov.n < 0n || ov.n > 30n) throw new CalcError(ERROR_CODES.DOMAIN, 'Series order must be an integer between 0 and 30');
        order = Number(ov.n);
      }
      const s = seriesExpr(expr, variable, point, order, ctx);
      if (s === null) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Could not compute the series expansion');
      return valueFromExpr(s);
    }
    case 'solve': {
      if (argExprs.length < 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'solve expects an equation');
      const first = argExprs[0];
      if (first.op === 'vector') {
        const eqs = first.items;
        let vars = null;
        if (argExprs[1]) {
          if (argExprs[1].op === 'vector') vars = argExprs[1].items.map(varNameFromArg).filter(Boolean);
          else { const vn = varNameFromArg(argExprs[1]); if (vn) vars = [vn]; }
        }
        return solveEquationsList(eqs, vars, ctx);
      }
      if (argExprs.length >= 2 && argExprs.every(a => a.op === 'eq')) {
        return solveEquationsList(argExprs, null, ctx);
      }
      const eqExpr = first;
      let variable = varNameFromArg(argExprs[1]);
      if (!variable && argExprs[1] && argExprs[1].op === 'vector') variable = varNameFromArg(argExprs[1].items[0]);
      let body;
      if (eqExpr.op === 'eq') body = simplifyExpr(makeAdd([eqExpr.left, simplifyMul([eqQ(-1n), eqExpr.right])]));
      else body = simplifyExpr(eqExpr);
      if (!variable) {
        const fv = [...freeVars(body)];
        if (fv.length === 1) variable = fv[0];
        else if (fv.length === 0) variable = 'x';
        else throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Specify the variable to solve for (found ${fv.join(', ')})`);
      }
      const { roots, steps } = solveSingleEquation(body, variable, ctx);
      return { k: 'solution', solutions: roots.map(value => ({ variable, value })), steps };
    }
    case 'simplify': {
      if (argExprs.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'simplify expects one expression');
      return valueFromExpr(simplifyExpr(argExprs[0]));
    }
    case 'expand': {
      if (argExprs.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'expand expects one expression');
      return valueFromExpr(expandExpr(argExprs[0]));
    }
    case 'factor': {
      if (argExprs.length !== 1) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'factor expects one expression');
      return valueFromExpr(factorExpr(argExprs[0], ctx));
    }
    case 'partfrac': case 'apart': case 'partfractions': case 'partialfraction':
    case 'partialfractions': case 'partial_fraction': case 'partial_fractions': {
      if (argExprs.length < 1 || argExprs.length > 2) {
        throw new CalcError(ERROR_CODES.WRONG_ARITY, 'partfrac expects an expression and an optional variable');
      }
      const expr = argExprs[0];
      let variable = null;
      if (argExprs[1]) {
        variable = varNameFromArg(argExprs[1]);
        if (!variable) throw new CalcError(ERROR_CODES.SYNTAX, 'partfrac expects a variable as its second argument');
      }
      const vars = [...freeVars(expr)];
      if (variable) {
        if (vars.some(name => name !== variable)) {
          throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Partial fractions require a rational function of a single variable');
        }
      } else if (vars.length > 1) {
        throw new CalcError(ERROR_CODES.NOT_SUPPORTED, 'Partial fractions require a rational function of a single variable');
      } else {
        variable = vars.length === 1 ? vars[0] : 'x';
      }
      return valueFromExpr(partialFractionExpr(expr, variable));
    }
    case 'substitute': case 'subs': {
      if (argExprs.length < 3) throw new CalcError(ERROR_CODES.WRONG_ARITY, 'substitute expects an expression, a variable and a value');
      const mapping = {};
      for (let i = 1; i + 1 < argExprs.length; i += 2) {
        const vn = varNameFromArg(argExprs[i]);
        if (!vn) throw new CalcError(ERROR_CODES.SYNTAX, 'substitute expects variable names');
        mapping[vn] = argExprs[i + 1];
      }
      return valueFromExpr(simplifyExpr(substituteExpr(argExprs[0], mapping)));
    }
    case 'sum': case 'product': case 'prod': {
      if (argExprs.length < 4) throw new CalcError(ERROR_CODES.WRONG_ARITY, `${name} expects an expression, a variable and two bounds`);
      const variable = varNameFromArg(argExprs[1]);
      if (!variable) throw new CalcError(ERROR_CODES.SYNTAX, `${name} expects a variable as its second argument`);
      const res = symbolicSumProduct(name === 'sum' ? 'sum' : 'product', argExprs[0], variable, argExprs[2], argExprs[3], ctx);
      if (res === null) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Could not evaluate the ${name}`);
      return res;
    }
    default:
      throw new CalcError(ERROR_CODES.UNKNOWN_FUNCTION, `Unknown function: ${name}`);
  }
}

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------
function normalizeRoundingOption(mode) {
  if (mode === undefined || mode === null) return 'half-up';
  const raw = String(mode).trim();
  const compact = raw.toLowerCase().replace(/[-_\s]/g, '');
  if (compact === 'halfawayfromzero' || compact === 'halfup' || compact === 'awayfromzero') return 'half-up';
  if (compact === 'halfeven' || compact === 'halfevenrounding' || compact === 'bankers') return 'half-even';
  if (compact === 'truncate' || compact === 'trunc' || compact === 'towardzero') return 'trunc';
  return 'half-up';
}

function placeDigits(neg, digits, e, style) {
  let out;
  if (style === 'normal') {
    if (e >= 0) {
      if (e + 1 >= digits.length) out = digits + '0'.repeat(e + 1 - digits.length);
      else out = digits.slice(0, e + 1) + '.' + digits.slice(e + 1);
    } else {
      out = '0.' + '0'.repeat(-e - 1) + digits;
    }
    if (out.includes('.')) out = out.replace(/0+$/, '').replace(/\.$/, '');
  } else {
    const expOut = style === 'engineering' ? Math.floor(e / 3) * 3 : e;
    const intDigits = e - expOut + 1;
    let mant;
    if (intDigits <= 0) mant = '0.' + '0'.repeat(-intDigits) + digits;
    else if (intDigits >= digits.length) mant = digits + '0'.repeat(intDigits - digits.length);
    else mant = digits.slice(0, intDigits) + '.' + digits.slice(intDigits);
    if (mant.includes('.')) mant = mant.replace(/0+$/, '').replace(/\.$/, '');
    out = `${mant}e${expOut >= 0 ? '+' : ''}${expOut}`;
  }
  return (neg ? '-' : '') + out;
}

function roundDivB(num, den, mode = 'half-up') {
  // num >= 0, den > 0
  const q = num / den;
  const r = num % den;
  if (r === 0n) return q;
  if (mode === 'trunc') return q;
  const twice = 2n * r;
  if (twice < den) return q;
  if (twice > den) return q + 1n;
  if (mode === 'half-even') return q % 2n === 0n ? q : q + 1n;
  return q + 1n;
}

function formatFromRational(q, precision, style, rounding = 'half-up') {
  if (q.n === B0) return '0';
  const neg = q.n < 0n;
  const n = absB(q.n);
  const d = q.d;
  let e = n.toString().length - d.toString().length;
  const cmpPow = (k) => {
    if (k >= 0) {
      const rhs = d * powB(10n, BigInt(k));
      return n < rhs ? -1 : n > rhs ? 1 : 0;
    }
    const lhs = n * powB(10n, BigInt(-k));
    return lhs < d ? -1 : lhs > d ? 1 : 0;
  };
  while (cmpPow(e) < 0) e -= 1;
  while (cmpPow(e + 1) >= 0) e += 1;
  let useStyle = style;
  if (style === 'normal' && (e >= 21 || e <= -10)) useStyle = 'scientific';
  const p = Math.max(1, precision);
  let k = p - 1 - e;
  let scaled;
  if (k >= 0) scaled = roundDivB(n * powB(10n, BigInt(k)), d, rounding);
  else scaled = roundDivB(n, d * powB(10n, BigInt(-k)), rounding);
  const limit = powB(10n, BigInt(p));
  if (scaled >= limit) {
    if (useStyle === 'normal') {
      scaled = scaled / 10n;
      e += 1;
    } else {
      scaled = scaled / 10n;
      e += 1;
    }
  }
  let digits = scaled.toString();
  if (digits.length > p) digits = digits.slice(0, p);
  digits = digits.padEnd(p, '0');
  return placeDigits(neg, digits, e, useStyle);
}

function formatFromFloat(v, precision, style) {
  if (v === 0) return '0';
  const neg = v < 0;
  const p = Math.max(1, precision);
  let s = Math.abs(v).toExponential(p - 1);
  let [mant, expStr] = s.split('e');
  let e = parseInt(expStr, 10);
  let digits = mant.replace('.', '');
  if (digits.length < p) digits = digits.padEnd(p, '0');
  if (digits.length > p) digits = digits.slice(0, p);
  let useStyle = style;
  if (style === 'normal' && (e >= 21 || e <= -10)) useStyle = 'scientific';
  // Re-normalise if rounding produced a carry (e.g. 9.99 -> 10.0)
  if (digits.length > p) {
    digits = digits.slice(0, p);
    e += 1;
  }
  return placeDigits(neg, digits, e, useStyle);
}

function formatRationalDecimal(q, precision = 12, style = 'normal', rounding = 'half-up') {
  return formatFromRational(q, precision, style, rounding);
}
function formatFloatDecimal(v, precision = 12, style = 'normal', rounding = 'half-up') {
  return formatFromFloat(v, precision, style, rounding);
}

function formatQExact(q) {
  if (q.d === 1n) return q.n.toString();
  return `${q.n}/${q.d}`;
}

function complexExactString(reQ, imQ) {
  if (imQ.n === 0n) return formatQExact(reQ);
  const imAbsQ = Q(absB(imQ.n), imQ.d);
  const imStr = formatQExact(imAbsQ);
  const imPart = imStr === '1' ? 'i' : `${imStr}i`;
  if (reQ.n === 0n) return (imQ.n < 0n ? '-' : '') + imPart;
  return `${formatQExact(reQ)}${imQ.n < 0n ? '-' : '+'}${imPart}`;
}

function complexDecimalString(reQ, imQ, precision, style, rounding = 'half-up') {
  if (imQ.n === 0n) return formatRationalDecimal(reQ, precision, style, rounding);
  const imAbsQ = Q(absB(imQ.n), imQ.d);
  const imStr = formatRationalDecimal(imAbsQ, precision, style, rounding);
  const imPart = imStr === '1' ? 'i' : `${imStr}i`;
  if (reQ.n === 0n) return (imQ.n < 0n ? '-' : '') + imPart;
  return `${formatRationalDecimal(reQ, precision, style, rounding)}${imQ.n < 0n ? '-' : '+'}${imPart}`;
}

function formatValueExact(v) {
  switch (v.k) {
    case 'q': return formatQExact(v);
    case 'f': return formatFloatDecimal(v.v, 12, 'normal');
    case 'g': return complexExactString(Q(v.re, v.d), Q(v.im, v.d));
    case 'c': {
      const reStr = formatFloatDecimal(v.re, 12, 'normal');
      const imAbs = formatFloatDecimal(Math.abs(v.im), 12, 'normal');
      const imPart = imAbs === '1' ? 'i' : `${imAbs}i`;
      if (v.re === 0) return (v.im < 0 ? '-' : '') + imPart;
      return `${reStr}${v.im < 0 ? '-' : '+'}${imPart}`;
    }
    case 's': return exprToText(v.e);
    case 'b': return v.v ? 'true' : 'false';
    case 't': return v.s;
    case 'v': return `[${v.items.map(formatValueExact).join(', ')}]`;
    case 'm': return `[${v.rows.map(r => `[${r.map(formatValueExact).join(', ')}]`).join(', ')}]`;
    case 'solution': return v.solutions.map(s => `${s.variable} = ${formatValueExact(s.value)}`).join(', ');
    default: return String(v);
  }
}

function decimalFromExpr(e, dctx, W) {
  const rec = (node) => {
    if (!node) return null;
    switch (node.op) {
      case 'q': return Decimal.fromRational(new CalcRational(node.n, node.d), W + 10, 'half-even');
      case 'f': { try { return Decimal.fromNumber(node.v); } catch { return null; } }
      case 'const': {
        if (node.name === 'pi') return dctx.pi();
        if (node.name === 'e') return dctx.e();
        if (node.name === 'tau') return dctx.mul(dctx.pi(), Decimal.TWO);
        if (node.name === 'phi') return dctx.div(dctx.add(Decimal.ONE, dctx.sqrt(Decimal.TWO)), Decimal.TWO);
        return null;
      }
      case 'var': return null;
      case 'neg': { const a = rec(node.arg); return a === null ? null : a.neg(); }
      case 'add': {
        let acc = Decimal.ZERO;
        for (const a of node.args) { const v = rec(a); if (v === null) return null; acc = dctx.add(acc, v); }
        return acc;
      }
      case 'mul': {
        let acc = Decimal.ONE;
        for (const a of node.args) { const v = rec(a); if (v === null) return null; acc = dctx.mul(acc, v); }
        return acc;
      }
      case 'div': {
        const a = rec(node.args[0]), b = rec(node.args[1]);
        if (a === null || b === null || b.isZero()) return null;
        return dctx.div(a, b);
      }
      case 'pow': {
        const a = rec(node.base), b = rec(node.exp);
        if (a === null || b === null) return null;
        try { return dctx.pow(a, b); } catch { return null; }
      }
      case 'fact': {
        const a = rec(node.arg);
        if (a === null || !a.isInteger()) return null;
        const n = Number(a.toString());
        if (!Number.isFinite(n) || n < 0 || n > 170) return null;
        let f = Decimal.ONE;
        for (let i = 2; i <= n; i++) f = dctx.mul(f, Decimal.fromInt(i));
        return f;
      }
      case 'call': {
        const name = node.name.toLowerCase();
        const args = node.args.map(rec);
        if (args.some(x => x === null)) return null;
        try {
          if (name === 'sqrt') return dctx.sqrt(args[0]);
          if (name === 'cbrt') return dctx.cbrt(args[0]);
          if (name === 'nthroot') {
            const n = Number(args[1].toString());
            if (!Number.isInteger(n) || n <= 0) return null;
            return dctx.nthRoot(args[0], n);
          }
          if (name === 'exp') return dctx.exp(args[0]);
          if (name === 'ln') return dctx.ln(args[0]);
          if (name === 'log10' || name === 'lg') return dctx.log10(args[0]);
          if (name === 'log') return args.length > 1 ? dctx.log(args[0], args[1]) : dctx.log10(args[0]);
          if (name === 'abs') return args[0].abs();
          if (name === 'sin') return dctx.sin(args[0], 'rad');
          if (name === 'cos') return dctx.cos(args[0], 'rad');
          if (name === 'tan') return dctx.tan(args[0], 'rad');
          return null;
        } catch { return null; }
      }
      default: return null;
    }
  };
  try { return rec(e); } catch { return null; }
}

function formatSymbolicHighPrecision(e, precision, style, rounding) {
  try {
    const W = precision + 25;
    const dctx = new DecimalContext({ precision: W, rounding: 'half-even', guardDigits: 20 });
    const value = decimalFromExpr(e, dctx, W);
    if (value === null) return null;
    const notation = style === 'normal' ? 'normal' : style;
    return formatHighPrecisionDecimal(value, { notation, precision, rounding, trim: true });
  } catch { return null; }
}

function formatValueDecimal(v, precision, style, rounding = 'half-up') {
  switch (v.k) {
    case 'q': return formatRationalDecimal(v, precision, style, rounding);
    case 'f': return formatFloatDecimal(v.v, precision, style, rounding);
    case 'g': return complexDecimalString(Q(v.re, v.d), Q(v.im, v.d), precision, style, rounding);
    case 'c': {
      const reStr = formatFloatDecimal(v.re, precision, style);
      const imAbs = formatFloatDecimal(Math.abs(v.im), precision, style);
      const imPart = imAbs === '1' ? 'i' : `${imAbs}i`;
      if (v.re === 0) return (v.im < 0 ? '-' : '') + imPart;
      return `${reStr}${v.im < 0 ? '-' : '+'}${imPart}`;
    }
    case 's': {
      if (freeVars(v.e).size > 0) return null;
      if (precision > 15) {
        const high = formatSymbolicHighPrecision(v.e, precision, style, rounding);
        if (high !== null) return high;
      }
      try {
        const z = evalFloatExpr(v.e, { angleMode: 'rad', complex: true, variables: {}, functions: {} }, null);
        if (!z) return null;
        const absIm = Math.abs(z.im);
        const scale = Math.max(1, Math.abs(z.re));
        if (absIm < 1e-12 * scale) return formatFloatDecimal(z.re, precision, style);
        const reStr = formatFloatDecimal(z.re, precision, style);
        const imAbs = formatFloatDecimal(absIm, precision, style);
        const imPart = imAbs === '1' ? 'i' : `${imAbs}i`;
        if (Math.abs(z.re) < 1e-300) return (z.im < 0 ? '-' : '') + imPart;
        return `${reStr}${z.im < 0 ? '-' : '+'}${imPart}`;
      } catch (err) { return null; }
    }
    case 'b': return v.v ? 'true' : 'false';
    case 't': return v.s;
    case 'v': return `[${v.items.map(x => formatValueDecimal(x, precision, style)).join(', ')}]`;
    case 'm': return `[${v.rows.map(r => `[${r.map(x => formatValueDecimal(x, precision, style)).join(', ')}]`).join(', ')}]`;
    case 'solution': return v.solutions.map(s => `${s.variable} = ${formatValueDecimal(s.value, precision, style)}`).join(', ');
    default: return String(v);
  }
}

function formatValueLatex(v) {
  switch (v.k) {
    case 'q': return expressionToLatex(qToExpr(v));
    case 'f': return latexFloat(v.v, 12);
    case 'g': {
      const reQ = Q(v.re, v.d), imQ = Q(v.im, v.d);
      if (imQ.n === B0) return expressionToLatex(qToExpr(reQ));
      const imAbs = Q(absB(imQ.n), imQ.d);
      const imStr = formatQExact(imAbs);
      const imLatex = imStr === '1' ? 'i' : `${expressionToLatex(qToExpr(imAbs))}i`;
      if (reQ.n === B0) return (imQ.n < 0n ? '-' : '') + imLatex;
      return `${expressionToLatex(qToExpr(reQ))} ${imQ.n < 0n ? '-' : '+'} ${imLatex}`;
    }
    case 'c': {
      const re = latexFloat(v.re, 12);
      const imAbs = latexFloat(Math.abs(v.im), 12);
      const imPart = imAbs === '1' ? 'i' : `${imAbs}i`;
      if (v.re === 0) return (v.im < 0 ? '-' : '') + imPart;
      return `${re} ${v.im < 0 ? '-' : '+'} ${imPart}`;
    }
    case 's': return expressionToLatex(v.e);
    case 'b': return v.v ? '\\mathrm{true}' : '\\mathrm{false}';
    case 't': return `\\text{${v.s}}`;
    case 'v': return `\\begin{pmatrix}${v.items.map(formatValueLatex).join(' \\\\ ')}\\end{pmatrix}`;
    case 'm': return `\\begin{pmatrix}${v.rows.map(r => r.map(formatValueLatex).join(' & ')).join(' \\\\ ')}\\end{pmatrix}`;
    case 'solution': return v.solutions.map(s => `${s.variable} = ${formatValueLatex(s.value)}`).join(',\\quad ');
    default: return String(v);
  }
}

function valueKind(v) {
  switch (v.k) {
    case 'q': case 'f': return 'number';
    case 'g': case 'c': return (v.k === 'g' ? v.im !== B0 : v.im !== 0) ? 'complex' : 'number';
    case 's': return v.e.op === 'eq' ? 'equation' : 'symbolic';
    case 'b': return 'boolean';
    case 't': return 'text';
    case 'v': return 'vector';
    case 'm': return 'matrix';
    case 'solution': return 'solution';
    default: return 'value';
  }
}

function serializeValue(v) {
  switch (v.k) {
    case 'q': return { type: 'rational', n: v.n.toString(), d: v.d.toString() };
    case 'f': return { type: 'float', value: v.v };
    case 'g': return { type: 'complex_rational', re: v.re.toString(), im: v.im.toString(), d: v.d.toString() };
    case 'c': return { type: 'complex', re: v.re, im: v.im };
    case 's': return { type: 'symbolic', text: exprToText(v.e), latex: expressionToLatex(v.e) };
    case 'b': return { type: 'boolean', value: v.v };
    case 't': return { type: 'text', value: v.s };
    case 'v': return { type: 'vector', items: v.items.map(serializeValue) };
    case 'm': return { type: 'matrix', rows: v.rows.map(r => r.map(serializeValue)) };
    case 'solution': return { type: 'solution', solutions: v.solutions.map(s => ({ variable: s.variable, value: serializeValue(s.value) })) };
    default: return { type: 'value' };
  }
}

export function formatValue(v, options = {}) {
  const precision = Number.isFinite(options.precision) ? Math.max(1, Math.min(10000, Math.trunc(options.precision))) : 12;
  const style = ['normal', 'scientific', 'engineering'].includes(options.numberFormat) ? options.numberFormat : 'normal';
  const rounding = normalizeRoundingOption(options.rounding);
  return {
    kind: valueKind(v),
    exact: formatValueExact(v),
    decimal: formatValueDecimal(v, precision, style, rounding),
    latex: formatValueLatex(v),
    value: serializeValue(v),
  };
}

// ---------------------------------------------------------------------------
// Top-level evaluation API
// ---------------------------------------------------------------------------

function serializeVariableValue(v) {
  switch (v.k) {
    case 'q': return formatQExact(v);
    case 'f': return formatFloatDecimal(v.v, 15, 'normal');
    case 'g': return complexExactString(Q(v.re, v.d), Q(v.im, v.d));
    case 'c': return `(${v.re}) + (${v.im})i`;
    case 's': return exprToText(v.e);
    case 'v': return v.items.map(serializeVariableValue);
    case 'm': return v.rows.map(r => r.map(serializeVariableValue));
    default: return formatValueExact(v);
  }
}

function splitStatements(src) {
  const out = [];
  let depth = 0;
  let cur = '';
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (ch === '(' || ch === '[' || ch === '{') depth++;
    else if (ch === ')' || ch === ']' || ch === '}') depth--;
    if (depth === 0 && (ch === ';' || ch === '\n')) {
      out.push(cur);
      cur = '';
      continue;
    }
    cur += ch;
  }
  out.push(cur);
  return out;
}

function looksLikeLatex(s) {
  const t = s.trim();
  if (t.startsWith('$') || t.startsWith('\\(') || t.startsWith('\\[')) return true;
  if (/\\[A-Za-z]+/.test(t)) return true;
  if (/\^\{|_\{/.test(t)) return true;
  return false;
}

// ---------------------------------------------------------------------------
// Unit conversion queries ("5 km to m", "72 °F in °C", "convert(5 km, m)")
// ---------------------------------------------------------------------------

const UNIT_SEPARATOR_RE = /\s+(?:into|in|to|as)\s+|\s*(?:->|→|⟶)\s*/gi;

function unitConversionError(error) {
  if (!(error instanceof UnitConversionError)) return error;
  const details = error.details && typeof error.details === 'object' ? error.details : {};
  if (error.code === 'UNKNOWN_UNIT') {
    const unit = details.unit ? `“${details.unit}”` : '';
    return new CalcError(ERROR_CODES.INVALID_ARGUMENT, unit ? `Unknown unit ${unit}` : 'Unknown unit');
  }
  if (error.code === 'INCOMPATIBLE_DIMENSIONS' || error.code === 'TEMPERATURE_KIND') {
    return new CalcError(ERROR_CODES.DIMENSION, String(error.message || 'Incompatible units'));
  }
  return new CalcError(ERROR_CODES.SYNTAX, String(error.message || 'Could not parse the unit conversion'));
}

function unitRationalLatex(r) {
  if (r.d === 1n) return r.n.toString();
  const sign = r.n < 0n ? '-' : '';
  const abs = r.n < 0n ? -r.n : r.n;
  return `${sign}\\frac{${abs}}{${r.d}}`;
}

function unitLatexInner(unit) {
  let text = formatConversionUnit(unit, { unicode: false });
  text = text.replace(/\*/g, '\\cdot ');
  text = text.replace(/%/g, '\\%');
  return text;
}

function joinUnitText(numberText, unitText) {
  if (!unitText) return numberText;
  const noSpace = unitText === '%' || unitText === '‰' || unitText === '°' || unitText === '′' || unitText === '″';
  return noSpace ? `${numberText}${unitText}` : `${numberText} ${unitText}`;
}

function unitConversionReport(inputValue, fromUnit, toUnit, convertedValue, ctx) {
  const fromText = formatConversionUnit(fromUnit);
  const toText = formatConversionUnit(toUnit);
  const fromLatex = unitLatexInner(fromUnit);
  const toLatex = unitLatexInner(toUnit);
  const exactNumber = convertedValue.toString();
  const exactLatex = unitRationalLatex(convertedValue);
  const rounding = ctx.rounding === 'trunc' ? 'truncate' : (ctx.rounding || 'half-up');
  const decimalNumber = formatConversionNumber(convertedValue, {
    sigfigs: ctx.precision,
    format: ctx.numberFormat || 'normal',
    rounding,
  });
  const approximate = !convertedValue.isTerminatingDecimal()
    || fromUnit.exactFactor === false
    || toUnit.exactFactor === false;
  const exact = joinUnitText(exactNumber, toText);
  const decimal = joinUnitText(decimalNumber, toText);
  return {
    ok: true,
    kind: 'quantity',
    exact,
    decimal,
    latex: `${exactLatex}\\ \\mathrm{${toLatex}}`,
    steps: [
      { title: 'Identify the units', latex: `\\mathrm{${fromLatex}}\\ \\to\\ \\mathrm{${toLatex}}` },
      { title: `Convert to ${toText}`, latex: `${exactLatex}\\ \\mathrm{${toLatex}}` },
    ],
    approximate,
    value: {
      type: 'quantity',
      n: convertedValue.n.toString(),
      d: convertedValue.d.toString(),
      unit: toText,
      from_unit: fromText,
      to_unit: toText,
      input_value: inputValue.toString(),
      dimensions: toUnit.dims,
      dimension_label: conversionDimensionLabel(toUnit.dims),
      approximate,
    },
    angleMode: ctx.angleMode,
    precision: ctx.precision,
    numberFormat: ctx.numberFormat,
  };
}

function convertFromQuantityText(leftText, rightText, ctx) {
  let quantity;
  try {
    quantity = parseUnitQuantity(leftText);
  } catch (error) {
    throw unitConversionError(error);
  }
  let target;
  try {
    target = parseConversionUnit(rightText);
  } catch (error) {
    throw unitConversionError(error);
  }
  let converted;
  try {
    converted = quantity.to(target);
  } catch (error) {
    throw unitConversionError(error);
  }
  return unitConversionReport(quantity.value, quantity.unit, target, converted.value, ctx);
}

function convertFunctionReport(text, ctx) {
  const open = text.indexOf('(');
  let depth = 0;
  let close = -1;
  for (let i = open; i < text.length; i++) {
    const ch = text[i];
    if (ch === '(') depth++;
    else if (ch === ')') {
      depth--;
      if (depth === 0) { close = i; break; }
    }
  }
  if (close < 0) throw new CalcError(ERROR_CODES.UNBALANCED, 'Missing closing parenthesis in convert(...)');
  if (text.slice(close + 1).trim() !== '') return null;
  const args = splitTopLevel(text.slice(open + 1, close), ',').map(part => part.trim());
  if (args.length === 2) {
    if (!args[0] || !args[1]) {
      throw new CalcError(ERROR_CODES.INVALID_ARGUMENT, 'convert expects a quantity and a target unit, for example convert(5 km, m)');
    }
    return convertFromQuantityText(args[0], args[1], ctx);
  }
  if (args.length === 3) {
    if (!args[0] || !args[1] || !args[2]) {
      throw new CalcError(ERROR_CODES.INVALID_ARGUMENT, 'convert expects a value, a source unit and a target unit, for example convert(5, km, m)');
    }
    let inputValue;
    try {
      inputValue = UnitRational.fromString(args[0]);
    } catch (error) {
      throw unitConversionError(error);
    }
    let fromUnit;
    let toUnit;
    try {
      fromUnit = parseConversionUnit(args[1]);
      toUnit = parseConversionUnit(args[2]);
    } catch (error) {
      throw unitConversionError(error);
    }
    let converted;
    try {
      converted = new UnitQuantity(inputValue, fromUnit).to(toUnit);
    } catch (error) {
      throw unitConversionError(error);
    }
    return unitConversionReport(inputValue, fromUnit, toUnit, converted.value, ctx);
  }
  throw new CalcError(ERROR_CODES.WRONG_ARITY, 'convert expects a quantity and a target unit, for example convert(5 km, m)');
}

function topLevelUnitSeparators(text) {
  const matches = [];
  UNIT_SEPARATOR_RE.lastIndex = 0;
  let match;
  while ((match = UNIT_SEPARATOR_RE.exec(text)) !== null) {
    if (match[0].length === 0) { UNIT_SEPARATOR_RE.lastIndex++; continue; }
    let depth = 0;
    for (let i = 0; i < match.index; i++) {
      const ch = text[i];
      if (ch === '(' || ch === '[' || ch === '{') depth++;
      else if (ch === ')' || ch === ']' || ch === '}') depth--;
    }
    if (depth === 0) matches.push({ index: match.index, end: match.index + match[0].length, raw: match[0].trim() });
  }
  return matches;
}

function tryUnitConversion(text, ctx) {
  const trimmed = text.trim();
  if (/^convert\s*\(/i.test(trimmed)) return convertFunctionReport(trimmed, ctx);
  let body = trimmed;
  let prefixed = false;
  const prefix = /^convert\s+/i.exec(body);
  if (prefix) {
    body = body.slice(prefix[0].length).trim();
    prefixed = true;
  }
  if (!body) return null;
  const separators = topLevelUnitSeparators(body);
  if (!separators.length) return null;
  const first = separators[0];
  const numericLeft = /^[+-]?(?:\d|\.\d)/.test(body.slice(0, first.index).trim());
  if (!numericLeft) {
    if (prefixed) throw new CalcError(ERROR_CODES.SYNTAX, 'Could not parse the unit conversion. Try “10 km to miles” or “72 °F in °C”.');
    return null;
  }
  let deferredDimension = null;
  let deferredUnknown = null;
  let sawQuantity = false;
  for (const separator of separators) {
    const left = body.slice(0, separator.index).trim();
    const right = body.slice(separator.end).trim();
    if (!left) continue;
    let quantity;
    try {
      quantity = parseUnitQuantity(left);
    } catch (error) {
      if (error instanceof UnitConversionError && error.code === 'UNKNOWN_UNIT' && deferredUnknown === null) deferredUnknown = error;
      continue;
    }
    if (quantity.unit.isDimensionless()) continue;
    sawQuantity = true;
    if (!right) {
      throw new CalcError(ERROR_CODES.SYNTAX, `Missing unit after “${separator.raw}”`);
    }
    let target;
    try {
      target = parseConversionUnit(right);
    } catch (error) {
      if (error instanceof UnitConversionError) {
        if (error.code === 'UNKNOWN_UNIT' && deferredUnknown === null) deferredUnknown = error;
        else if (deferredDimension === null && error.code !== 'UNKNOWN_UNIT') deferredDimension = error;
      }
      continue;
    }
    try {
      const converted = quantity.to(target);
      return unitConversionReport(quantity.value, quantity.unit, target, converted.value, ctx);
    } catch (error) {
      if (error instanceof UnitConversionError) {
        if (deferredDimension === null && (error.code === 'INCOMPATIBLE_DIMENSIONS' || error.code === 'TEMPERATURE_KIND' || error.code === 'AFFINE_TEMPERATURE')) {
          deferredDimension = error;
        }
        continue;
      }
      throw error;
    }
  }
  if (deferredDimension !== null) throw unitConversionError(deferredDimension);
  if (deferredUnknown !== null) throw unitConversionError(deferredUnknown);
  if (sawQuantity) throw new CalcError(ERROR_CODES.SYNTAX, 'Could not parse the unit conversion. Try “10 km to miles” or “72 °F in °C”.');
  if (prefixed) throw new CalcError(ERROR_CODES.SYNTAX, 'Could not parse the unit conversion. Try “10 km to miles” or “72 °F in °C”.');
  return null;
}

function evaluateStatement(src, ctx, options) {
  let text = src.trim();
  if (!text) throw new CalcError(ERROR_CODES.SYNTAX, 'Empty expression');
  const conversion = tryUnitConversion(text, ctx);
  if (conversion) return conversion;
  // Braced system: { eq1, eq2 }
  if (text.startsWith('{') && text.endsWith('}')) {
    const inner = text.slice(1, -1);
    const parts = splitTopLevel(inner, ',').map(p => p.trim()).filter(Boolean);
    if (parts.length > 1) {
      const exprs = parts.map(p => parseSourceToExpr(p, ctx));
      if (exprs.every(e => e.op === 'eq')) {
        const sol = solveEquationsList(exprs, null, ctx);
        return formatReport(sol, ctx, options);
      }
    }
  }
  // Function definition: f(x) = expression
  let fnMatch = /^([A-Za-z][A-Za-z0-9_]*)\s*\(([A-Za-z][A-Za-z0-9_,\s]*)\)\s*=(?!=)([\s\S]+)$/.exec(text);
  if (fnMatch && (FUNCTION_SET.has(fnMatch[1].toLowerCase()) || isConstantName(fnMatch[1]))) {
    // Known function names on the left of '=' are equations, not definitions.
    fnMatch = null;
  }
  if (fnMatch) {
    const name = fnMatch[1];
    const params = fnMatch[2].split(',').map(s => s.trim()).filter(Boolean);
    const body = parseSourceToExpr(fnMatch[3], ctx);
    ctx.functions[name] = { params, body };
    const exact = `${name}(${params.join(', ')}) = ${exprToText(body)}`;
    const latex = `${name}\\left(${params.join(', ')}\\right) = ${expressionToLatex(body)}`;
    return {
      ok: true, kind: 'definition', exact, decimal: exact, latex, steps: [], value: { type: 'function', name, params },
    };
  }
  // Top-level comma list: system of equations or a tuple of values
  const commaParts = splitTopLevel(text, ',').map(p => p.trim()).filter(Boolean);
  if (commaParts.length > 1) {
    const exprs = commaParts.map(p => parseSourceToExpr(p, ctx));
    if (exprs.some(e => e.op === 'eq')) {
      if (!exprs.every(e => e.op === 'eq')) throw new CalcError(ERROR_CODES.SYNTAX, 'A system must be a comma-separated list of equations');
      const vars = [...new Set(exprs.flatMap(e => [...freeVars(e)]))].sort();
      if (vars.length === 0) {
        let allTrue = true;
        for (const e of exprs) {
          const l = evalExpr(e.left, ctx), r = evalExpr(e.right, ctx);
          if (compareValues(l, r) !== 0) allTrue = false;
        }
        const val = { k: 'b', v: allTrue };
        return formatReport(val, ctx, options);
      }
      const sol = solveEquationsList(exprs, vars, ctx);
      return formatReport(sol, ctx, options);
    }
    const items = exprs.map(e => evalExpr(e, ctx));
    return formatReport({ k: 'v', items }, ctx, options);
  }
  // Assignment: name = value (a relation whose left side is a plain name)
  const assignMatch = /^([A-Za-z][A-Za-z0-9_]*)\s*=(?!=)([\s\S]+)$/.exec(text);
  if (assignMatch) {
    const name = assignMatch[1];
    const rhs = parseSourceToExpr(assignMatch[2], ctx);
    if (rhs.op === 'eq') throw new CalcError(ERROR_CODES.SYNTAX, 'Chained assignments are not supported');
    const value = evalExpr(rhs, ctx);
    ctx.variables[name] = value;
    const exact = `${name} = ${formatValueExact(value)}`;
    const decimal = `${name} = ${formatValueDecimal(value, ctx.precision, ctx.numberFormat)}`;
    const latex = `${name} = ${formatValueLatex(value)}`;
    return {
      ok: true, kind: 'assignment', exact, decimal: decimal || exact, latex, steps: [],
      value: { type: 'assignment', name, value: serializeValue(value) },
    };
  }
  const node = parseSourceToExpr(text, ctx);
  if (node.op === 'eq') {
    if (options && options.solve === false) {
      const exact = `${exprToText(node.left)} = ${exprToText(node.right)}`;
      return { ok: true, kind: 'equation', exact, decimal: exact, latex: `${expressionToLatex(node.left)} = ${expressionToLatex(node.right)}`, steps: [], value: { type: 'equation' } };
    }
    const vars = [...new Set([...freeVars(node.left), ...freeVars(node.right)])].sort();
    if (vars.length === 0) {
      const l = evalExpr(node.left, ctx), r = evalExpr(node.right, ctx);
      const val = { k: 'b', v: compareValues(l, r) === 0 };
      return formatReport(val, ctx, options);
    }
    if (vars.length > 1) throw new CalcError(ERROR_CODES.NOT_SUPPORTED, `Specify a single variable to solve for (found ${vars.join(', ')})`);
    const body = simplifyExpr(makeAdd([node.left, simplifyMul([eqQ(-1n), node.right])]));
    const { roots, steps } = solveSingleEquation(body, vars[0], ctx);
    const sol = { k: 'solution', solutions: roots.map(value => ({ variable: vars[0], value })), steps };
    return formatReport(sol, ctx, options);
  }
  const value = evalExpr(node, ctx);
  return formatReport(value, ctx, options);
}

function formatReport(value, ctx, options) {
  const formatted = formatValue(value, { precision: ctx.precision, numberFormat: ctx.numberFormat, rounding: ctx.rounding });
  const report = {
    ok: true,
    kind: formatted.kind,
    exact: formatted.exact,
    decimal: formatted.decimal,
    latex: formatted.latex,
    steps: value.steps || [],
    value: formatted.value,
    angleMode: ctx.angleMode,
    precision: ctx.precision,
    numberFormat: ctx.numberFormat,
  };
  void options;
  return report;
}

function serializeContext(ctx) {
  const vars = {};
  for (const [k, v] of Object.entries(ctx.variables)) vars[k] = serializeVariableValue(v);
  const fns = {};
  for (const [k, fn] of Object.entries(ctx.functions)) fns[k] = { params: fn.params, body: exprToText(fn.body) };
  return { variables: vars, functions: fns };
}

function evaluateInput(input, ctx, options) {
  if (input && typeof input === 'object' && !Array.isArray(input) && input.latex && !input.type) {
    input = String(input.latex);
  }
  if (input && typeof input === 'object') {
    const src = astToSource(input);
    return evaluateStatements(src, ctx, options);
  }
  const src = String(input ?? '').trim();
  if (!src) throw new CalcError(ERROR_CODES.SYNTAX, 'Empty expression');
  if (looksLikeLatex(src)) {
    let astDoc;
    try {
      astDoc = parseLatex(src).doc;
    } catch (err) {
      throw new CalcError(ERROR_CODES.SYNTAX, `Could not parse LaTeX: ${err.message || err}`);
    }
    const plain = astToSource(astDoc);
    return evaluateStatements(plain, ctx, options);
  }
  return evaluateStatements(src, ctx, options);
}

function evaluateStatements(src, ctx, options) {
  const statements = splitStatements(src).map(s => s.trim()).filter(Boolean);
  if (statements.length === 0) throw new CalcError(ERROR_CODES.SYNTAX, 'Empty expression');
  let last = null;
  for (const st of statements) {
    last = evaluateStatement(st, ctx, options);
    if (last && last.ok === false) return last;
  }
  const serialized = serializeContext(ctx);
  if (Object.keys(serialized.variables).length) last.variables = serialized.variables;
  if (Object.keys(serialized.functions).length) last.functions = serialized.functions;
  return last;
}

export function evaluate(input, options = {}) {
  try {
    const ctx = makeContext(options);
    return evaluateInput(input, ctx, options);
  } catch (err) {
    return errorReport(err);
  }
}

export function errorReport(err) {
  if (err instanceof CalcError) {
    const error = { code: err.code, message: err.message };
    const position = err.extra && err.extra.position;
    if (Number.isInteger(position) && position >= 0) error.position = position;
    return { ok: false, error };
  }
  return { ok: false, error: { code: 'internal_error', message: String((err && err.message) || err) } };
}

export function evaluateAst(doc, options = {}) {
  return evaluate(doc, options);
}

export function describeConstants() {
  return Object.entries(CONSTANTS).map(([name, meta]) => ({
    name, value: meta.value, unit: meta.unit || '', description: meta.description || '', latex: meta.latex || name,
  }));
}

export function addValues(a, b) { return addV(a, b); }
export function subtractValues(a, b) { return subV(a, b); }
export function serializeValueObject(v) { return serializeValue(v); }

export default {
  evaluate, evaluateAst, parseInput, formatValue, expressionToLatex, expressionToText,
  CONSTANTS, FUNCTION_NAMES, ERROR_CODES, VERSION, CalcError, describeConstants,
  addValues, subtractValues, serializeValueObject,
};
