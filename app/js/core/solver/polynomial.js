/**
 * Univariate polynomials over the exact rationals.
 *
 * Polynomials are arrays of rational coefficients in ascending degree order:
 * `[c0, c1, c2]` means c0 + c1*x + c2*x^2.  The zero polynomial is `[]`.
 */

import * as R from './rational.js';
import * as A from './ast.js';
import * as C from './complex.js';

export class NotPolynomial extends Error {
  constructor(reason, node = null) {
    super(reason);
    this.name = 'NotPolynomial';
    this.reason = reason;
    this.node = node;
  }
}

function toRat(value) {
  if (R.isRational(value)) return value;
  if (typeof value === 'bigint') return R.rational(value);
  if (typeof value === 'number') return R.fromNumber(value);
  if (typeof value === 'string') return R.parseRational(value);
  throw new TypeError(`Cannot convert ${typeof value} to a rational coefficient`);
}

function trim(coeffs) {
  const out = coeffs.slice();
  while (out.length && R.isZero(out[out.length - 1])) out.pop();
  return out;
}

export function poly(coeffs) {
  return trim(Array.from(coeffs, toRat));
}

export function zeroPoly() { return []; }
export function constPoly(value) {
  const r = toRat(value);
  return R.isZero(r) ? [] : [r];
}
export function xPoly() { return [R.ZERO, R.ONE]; }

export function degree(p) { return p.length - 1; }
export function isZeroPoly(p) { return p.length === 0; }
export function isConstantPoly(p) { return p.length <= 1; }
export function leading(p) { return p.length ? p[p.length - 1] : R.ZERO; }
export function coeff(p, i) { return i >= 0 && i < p.length ? p[i] : R.ZERO; }
export function clonePoly(p) { return p.map((c) => ({ n: c.n, d: c.d })); }

export function add(p, q) {
  const n = Math.max(p.length, q.length);
  const out = [];
  for (let i = 0; i < n; i += 1) out.push(R.add(coeff(p, i), coeff(q, i)));
  return trim(out);
}

export function sub(p, q) {
  const n = Math.max(p.length, q.length);
  const out = [];
  for (let i = 0; i < n; i += 1) out.push(R.sub(coeff(p, i), coeff(q, i)));
  return trim(out);
}

export function neg(p) { return p.map(R.neg); }

export function scale(p, c) {
  const k = toRat(c);
  if (R.isZero(k)) return [];
  return p.map((x) => R.mul(x, k));
}

export function mul(p, q) {
  if (p.length === 0 || q.length === 0) return [];
  const out = new Array(p.length + q.length - 1).fill(R.ZERO);
  for (let i = 0; i < p.length; i += 1) {
    if (R.isZero(p[i])) continue;
    for (let j = 0; j < q.length; j += 1) {
      if (R.isZero(q[j])) continue;
      out[i + j] = R.add(out[i + j], R.mul(p[i], q[j]));
    }
  }
  return trim(out);
}

export function pow(p, exponent) {
  const e = typeof exponent === 'bigint' ? Number(exponent) : exponent;
  if (!Number.isInteger(e) || e < 0) throw new RangeError('Polynomial exponent must be a non-negative integer');
  if (e > 2000) throw new RangeError('Polynomial exponent is too large');
  let result = [R.ONE];
  let base = clonePoly(p);
  let k = e;
  while (k > 0) {
    if (k & 1) result = mul(result, base);
    k >>= 1;
    if (k > 0) base = mul(base, base);
  }
  return result;
}

export function derivative(p) {
  if (p.length <= 1) return [];
  const out = [];
  for (let i = 1; i < p.length; i += 1) out.push(R.mul(p[i], R.rational(BigInt(i))));
  return trim(out);
}

export function evaluate(p, x) {
  const xr = toRat(x);
  let acc = R.ZERO;
  for (let i = p.length - 1; i >= 0; i -= 1) acc = R.add(R.mul(acc, xr), p[i]);
  return acc;
}

export function evaluateComplex(p, z) {
  let acc = { re: 0, im: 0 };
  for (let i = p.length - 1; i >= 0; i -= 1) {
    acc = C.mul(acc, z);
    acc = C.add(acc, { re: R.toNumber(p[i]), im: 0 });
  }
  return acc;
}

/**
 * Evaluate a polynomial with rational coefficients at a Gaussian rational
 * a + b*i using exact rational arithmetic.
 */
export function evaluateGaussian(p, a, b) {
  let re = R.ZERO;
  let im = R.ZERO;
  for (let i = p.length - 1; i >= 0; i -= 1) {
    // (re + im*i) * (a + b*i)
    const nextRe = R.sub(R.mul(re, a), R.mul(im, b));
    const nextIm = R.add(R.mul(re, b), R.mul(im, a));
    re = R.add(nextRe, p[i]);
    im = nextIm;
  }
  return { re, im };
}

/** Square-free part p / gcd(p, p') and whether p had repeated factors. */
export function squareFreePartPolynomial(p) {
  if (p.length <= 1) return { squareFree: clonePoly(p), hasRepeated: false };
  const d = derivative(p);
  const g = gcd(p, d);
  if (degree(g) <= 0) return { squareFree: clonePoly(p), hasRepeated: false };
  const sf = divideExact(p, g);
  if (!sf) return { squareFree: clonePoly(p), hasRepeated: false };
  return { squareFree: sf, hasRepeated: degree(sf) < degree(p) };
}

/**
 * Try to factor a monic quartic with integer coefficients into two monic
 * quadratics with integer coefficients over Q.  Returns `[q1, q2]` or null.
 */
export function factorQuartic(p) {
  if (p.length !== 5) return null;
  const lead = p[4];
  if (!R.isOne(lead)) return null;
  const ints = p.map((c) => (R.isInteger(c) ? c.n : null));
  if (ints.some((c) => c === null)) return null;
  const [a0, a1, a2, a3] = ints;
  if (a0 === 0n) return null; // zero roots are extracted beforehand
  const divisorsOfA0 = R.divisors(a0);
  if (!divisorsOfA0) return null;
  for (const q of divisorsOfA0) {
    for (const sq of [q, -q]) {
      const s = a0 / sq;
      // Need p + r = a3 and p*r = a2 - q - s.
      const prod = a2 - sq - s;
      const disc = a3 * a3 - 4n * prod;
      if (disc < 0n) continue;
      const rt = R.isqrt(disc);
      if (rt * rt !== disc) continue;
      for (const pCoef of [(a3 + rt) / 2n, (a3 - rt) / 2n]) {
        if ((a3 + rt) % 2n !== 0n || (a3 - rt) % 2n !== 0n) continue;
        const rCoef = a3 - pCoef;
        if (pCoef * rCoef !== prod) continue;
        if (pCoef * s + sq * rCoef !== a1) continue;
        const q1 = [R.rational(sq), R.rational(pCoef), R.ONE];
        const q2 = [R.rational(s), R.rational(rCoef), R.ONE];
        return [q1, q2];
      }
    }
  }
  return null;
}

export function monic(p) {
  if (p.length === 0) return [];
  const lead = p[p.length - 1];
  if (R.isOne(lead)) return clonePoly(p);
  return scale(p, R.inv(lead));
}

/** Polynomial division over Q: p = quotient*q + remainder, deg(remainder) < deg(q). */
export function divMod(p, q) {
  if (q.length === 0) throw new RangeError('Polynomial division by zero');
  if (p.length < q.length) return { quotient: [], remainder: clonePoly(p) };
  const rem = clonePoly(p);
  const quotient = new Array(p.length - q.length + 1).fill(R.ZERO);
  const leadQ = q[q.length - 1];
  for (let i = p.length - q.length; i >= 0; i -= 1) {
    const c = rem[i + q.length - 1];
    if (R.isZero(c)) continue;
    const factor = R.div(c, leadQ);
    quotient[i] = factor;
    for (let j = 0; j < q.length; j += 1) {
      rem[i + j] = R.sub(rem[i + j], R.mul(factor, q[j]));
    }
  }
  return { quotient: trim(quotient), remainder: trim(rem) };
}

/** Exact quotient when q divides p; returns null otherwise. */
export function divideExact(p, q) {
  const { quotient, remainder } = divMod(p, q);
  return remainder.length === 0 ? quotient : null;
}

export function gcd(p, q) {
  let a = trim(p);
  let b = trim(q);
  while (b.length > 0) {
    const { remainder } = divMod(a, b);
    a = b;
    b = remainder;
  }
  return monic(a);
}

/** Evaluate a polynomial at a rational or return null for missing values. */
export function isRootOf(p, x) {
  return R.isZero(evaluate(p, x));
}

// ---------------------------------------------------------------------------
// Expression -> polynomial / rational function
// ---------------------------------------------------------------------------

function constantValue(node) {
  // Returns an exact rational for variable-free constant expressions.
  if (A.freeVariables(node).length > 0) return null;
  return A.evaluateExact(node, {});
}

/**
 * Convert an expression AST to a polynomial in `varName`.
 * Returns `{ ok: true, poly }` or `{ ok: false, reason }`.
 */
export function fromNode(node, varName = 'x') {
  try {
    return { ok: true, poly: toPoly(node, varName) };
  } catch (err) {
    if (err instanceof NotPolynomial) return { ok: false, reason: err.reason };
    throw err;
  }
}

function toPoly(node, varName) {
  if (!A.isNode(node)) throw new NotPolynomial('not an expression');
  switch (node.type) {
    case 'num':
      return constPoly(node.value);
    case 'var':
      if (node.name === varName) return xPoly();
      throw new NotPolynomial(`contains another variable '${node.name}'`);
    case 'const':
      throw new NotPolynomial(`contains the constant '${node.name}'`);
    case 'add': {
      let acc = zeroPoly();
      for (const arg of node.args) acc = add(acc, toPoly(arg, varName));
      return acc;
    }
    case 'mul': {
      let acc = [R.ONE];
      for (const arg of node.args) acc = mul(acc, toPoly(arg, varName));
      return acc;
    }
    case 'neg':
      return neg(toPoly(node.arg, varName));
    case 'div': {
      const den = toPoly(node.den, varName);
      if (den.length > 1) throw new NotPolynomial('contains a division by a polynomial');
      if (den.length === 0 || R.isZero(den[0])) throw new NotPolynomial('division by zero');
      return scale(toPoly(node.num, varName), R.inv(den[0]));
    }
    case 'pow': {
      const exp = constantValue(node.exp);
      if (exp === null) throw new NotPolynomial('has a variable exponent');
      if (!R.isInteger(exp)) throw new NotPolynomial('has a non-integer exponent');
      if (exp.n < 0n) throw new NotPolynomial('has a negative exponent');
      if (exp.n > 1000n) throw new NotPolynomial('has too large an exponent');
      return pow(toPoly(node.base, varName), Number(exp.n));
    }
    case 'call': {
      if (node.name === 'abs') {
        const inner = constantValue(node.args[0]);
        if (inner !== null) return constPoly(R.abs(inner));
        throw new NotPolynomial('contains an absolute value of a variable expression');
      }
      const cv = constantValue(node);
      if (cv !== null) return constPoly(cv);
      throw new NotPolynomial(`contains the non-polynomial function '${node.name}'`);
    }
    case 'factorial':
    case 'percent':
    case 'degree': {
      const cv = constantValue(node);
      if (cv !== null) return constPoly(cv);
      if (node.type === 'percent') return scale(toPoly(node.arg, varName), R.rational(1n, 100n));
      throw new NotPolynomial(`contains '${node.type}' of a variable expression`);
    }
    default:
      throw new NotPolynomial(`unsupported expression node '${node.type}'`);
  }
}

/**
 * Convert an expression AST to a reduced rational function in `varName`.
 * `domainDen` is the product of every denominator encountered before
 * cancellation; its roots are excluded from the domain of the original
 * equation and are used to reject extraneous solutions.
 */
export function rationalFunctionFromNode(node, varName = 'x') {
  try {
    const res = toRationalFunction(node, varName);
    let num = res.num;
    let den = res.den;
    let domainDen = res.domainDen.length ? res.domainDen : [R.ONE];
    if (den.length === 0) return { ok: false, reason: 'division by zero' };
    if (num.length === 0) {
      // 0 / den: keep the domain restrictions.
      return { ok: true, num: [], den: [R.ONE], domainDen };
    }
    const g = gcd(num, den);
    if (degree(g) > 0) {
      const n2 = divideExact(num, g);
      const d2 = divideExact(den, g);
      if (n2 && d2) { num = n2; den = d2; }
    }
    // Normalise the denominator to a positive leading coefficient.
    if (den.length && R.sign(den[den.length - 1]) < 0) {
      num = neg(num);
      den = neg(den);
    }
    return { ok: true, num, den, domainDen };
  } catch (err) {
    if (err instanceof NotPolynomial) return { ok: false, reason: err.reason };
    throw err;
  }
}

function toRationalFunction(node, varName) {
  if (!A.isNode(node)) throw new NotPolynomial('not an expression');
  const constResult = (val) => ({ num: constPoly(val), den: [R.ONE], domainDen: [R.ONE] });
  switch (node.type) {
    case 'num':
      return constResult(node.value);
    case 'var':
      if (node.name === varName) return { num: xPoly(), den: [R.ONE], domainDen: [R.ONE] };
      throw new NotPolynomial(`contains another variable '${node.name}'`);
    case 'const':
      throw new NotPolynomial(`contains the constant '${node.name}'`);
    case 'add': {
      let num = [];
      let den = [R.ONE];
      let domainDen = [R.ONE];
      for (const arg of node.args) {
        const r = toRationalFunction(arg, varName);
        num = add(mul(num, r.den), mul(r.num, den));
        den = mul(den, r.den);
        domainDen = mul(domainDen, r.domainDen);
      }
      return { num, den, domainDen };
    }
    case 'mul': {
      let num = [R.ONE];
      let den = [R.ONE];
      let domainDen = [R.ONE];
      for (const arg of node.args) {
        const r = toRationalFunction(arg, varName);
        num = mul(num, r.num);
        den = mul(den, r.den);
        domainDen = mul(domainDen, r.domainDen);
      }
      return { num, den, domainDen };
    }
    case 'neg': {
      const r = toRationalFunction(node.arg, varName);
      return { num: neg(r.num), den: r.den, domainDen: r.domainDen };
    }
    case 'div': {
      const a = toRationalFunction(node.num, varName);
      const b = toRationalFunction(node.den, varName);
      if (b.num.length === 0) throw new NotPolynomial('division by zero');
      return {
        num: mul(a.num, b.den),
        den: mul(a.den, b.num),
        domainDen: mul(mul(a.domainDen, b.domainDen), b.num),
      };
    }
    case 'pow': {
      const exp = constantValue(node.exp);
      if (exp === null) throw new NotPolynomial('has a variable exponent');
      if (!R.isInteger(exp)) throw new NotPolynomial('has a non-integer exponent');
      if (exp.n > 200n || exp.n < -200n) throw new NotPolynomial('has too large an exponent');
      const base = toRationalFunction(node.base, varName);
      if (exp.n >= 0n) {
        return { num: pow(base.num, Number(exp.n)), den: pow(base.den, Number(exp.n)), domainDen: base.domainDen };
      }
      if (base.num.length === 0) throw new NotPolynomial('division by zero');
      const k = Number(-exp.n);
      return {
        num: pow(base.den, k),
        den: pow(base.num, k),
        domainDen: mul(base.domainDen, pow(base.num, k)),
      };
    }
    case 'call': {
      if (node.name === 'abs') {
        const cv = constantValue(node);
        if (cv !== null) return constResult(cv);
        throw new NotPolynomial('contains an absolute value of a variable expression');
      }
      const cv = constantValue(node);
      if (cv !== null) return constResult(cv);
      throw new NotPolynomial(`contains the non-polynomial function '${node.name}'`);
    }
    case 'factorial':
    case 'percent':
    case 'degree': {
      if (node.type === 'percent') {
        const r = toRationalFunction(node.arg, varName);
        return { num: scale(r.num, R.rational(1n, 100n)), den: r.den, domainDen: r.domainDen };
      }
      const cv = constantValue(node);
      if (cv !== null) return constResult(cv);
      throw new NotPolynomial(`contains '${node.type}' of a variable expression`);
    }
    default:
      throw new NotPolynomial(`unsupported expression node '${node.type}'`);
  }
}

// ---------------------------------------------------------------------------
// Integer coefficients and the rational root theorem
// ---------------------------------------------------------------------------

/** Clear denominators: returns integer coefficients and the multiplier used. */
export function toIntegerPoly(p) {
  if (p.length === 0) return { coeffs: [], content: R.ONE };
  let l = 1n;
  for (const c of p) l = R.lcm(l, c.d);
  let ints = p.map((c) => c.n * (l / c.d));
  let g = 0n;
  for (const v of ints) g = R.gcd(g, v);
  if (g === 0n) g = 1n;
  ints = ints.map((v) => v / g);
  if (ints[ints.length - 1] < 0n) ints = ints.map((v) => -v);
  // Content is the rational multiplier that maps the primitive integer
  // polynomial back to the original.
  const content = R.rational(g, l);
  return { coeffs: ints, content };
}

function rationalKey(r) { return `${r.n}/${r.d}`; }

/** Candidate rational roots ±p/q with p | a0 and q | an. */
export function rationalRootCandidates(p) {
  if (p.length <= 1) return [];
  const { coeffs } = toIntegerPoly(p);
  const a0 = coeffs[0];
  const an = coeffs[coeffs.length - 1];
  if (a0 === 0n) return [R.ZERO];
  const ps = R.divisors(a0);
  const qs = R.divisors(an);
  if (!ps || !qs) return null;
  if (ps.length * qs.length > 4000) return null;
  const seen = new Map();
  for (const num of ps) {
    for (const den of qs) {
      for (const sgn of [1n, -1n]) {
        const cand = R.rational(sgn * num, den);
        seen.set(rationalKey(cand), cand);
      }
    }
  }
  const list = [...seen.values()];
  list.sort((a, b) => R.cmp(a, b));
  return list;
}

/**
 * Extract all rational roots with multiplicity by the rational root theorem
 * and exact deflation.  `remaining` has no rational roots when
 * `candidatesComplete` is true (it may still be non-constant).
 */
export function extractRationalRoots(p) {
  let remaining = clonePoly(p);
  const roots = [];
  if (remaining.length === 0) return { roots, remaining, candidatesComplete: true };
  // Factor out x = 0 first.
  let zeroMult = 0;
  while (remaining.length > 1 && R.isZero(remaining[0])) {
    remaining = remaining.slice(1);
    zeroMult += 1;
  }
  if (zeroMult > 0) roots.push({ root: R.ZERO, multiplicity: zeroMult });
  if (remaining.length <= 1) return { roots, remaining, candidatesComplete: true };

  const candidates = rationalRootCandidates(remaining);
  if (candidates === null) {
    return { roots, remaining, candidatesComplete: false };
  }
  for (const cand of candidates) {
    if (R.isZero(cand)) continue;
    let mult = 0;
    while (remaining.length > 1 && R.isZero(evaluate(remaining, cand))) {
      const q = [R.neg(cand), R.ONE];
      const div = divMod(remaining, q);
      if (div.remainder.length !== 0) break;
      remaining = div.quotient;
      mult += 1;
    }
    if (mult > 0) roots.push({ root: cand, multiplicity: mult });
  }
  roots.sort((a, b) => R.cmp(a.root, b.root));
  return { roots, remaining, candidatesComplete: true };
}

// ---------------------------------------------------------------------------
// Display helpers
// ---------------------------------------------------------------------------

export function polyToNode(p, varName = 'x') {
  if (p.length === 0) return A.int(0);
  const terms = [];
  for (let i = p.length - 1; i >= 0; i -= 1) {
    const c = p[i];
    if (R.isZero(c)) continue;
    const variablePart = i === 0 ? null : (i === 1 ? A.variable(varName) : A.pow(A.variable(varName), A.int(i)));
    if (!variablePart) terms.push(A.num(c));
    else if (R.isOne(c)) terms.push(variablePart);
    else if (R.eq(c, R.MINUS_ONE)) terms.push(A.neg(variablePart));
    else terms.push(A.mul(A.num(c), variablePart));
  }
  if (terms.length === 0) return A.int(0);
  return A.addList(terms);
}

export function polyToString(p, varName = 'x') {
  if (p.length === 0) return '0';
  const parts = [];
  for (let i = p.length - 1; i >= 0; i -= 1) {
    const c = p[i];
    if (R.isZero(c)) continue;
    const negative = c.n < 0n;
    const abs = R.abs(c);
    const absStr = R.toString(abs);
    let body;
    if (i === 0) body = absStr;
    else {
      const v = i === 1 ? varName : `${varName}^${i}`;
      if (R.isOne(abs)) body = v;
      else if (abs.d === 1n) body = `${absStr}${v}`;
      else body = `(${absStr})${v}`;
    }
    if (parts.length === 0) parts.push(negative ? `-${body}` : body);
    else parts.push(negative ? ` - ${body}` : ` + ${body}`);
  }
  return parts.join('');
}

export default {
  NotPolynomial, poly, zeroPoly, constPoly, xPoly, degree, isZeroPoly, isConstantPoly, leading,
  coeff, clonePoly, add, sub, neg, scale, mul, pow, derivative, evaluate, evaluateComplex,
  monic, divMod, divideExact, gcd, isRootOf, evaluateGaussian, squareFreePartPolynomial, factorQuartic, fromNode, rationalFunctionFromNode,
  toIntegerPoly, rationalRootCandidates, extractRationalRoots, polyToNode, polyToString,
};
