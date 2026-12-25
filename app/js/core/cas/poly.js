/**
 * Polynomial and rational-function algebra over Q.
 *
 * Multivariate polynomials are sparse maps from monomials to exact rational
 * coefficients. Any sub-expression that is not itself a polynomial (sin(x),
 * sqrt(x), x^a, ...) is treated as an independent indeterminate, so the same
 * engine also simplifies and factors expressions such as sin(x)^2 - 1.
 *
 * Univariate factorisation over Q combines rational-root extraction,
 * quartic resolvent splitting, power decomposition and a bounded Kronecker
 * search; partial fractions build on the same complete univariate factor
 * list.
 */

import { CasError, LimitError } from './errors.js';
import {
  Rational,
  Q,
  RATIONAL_ZERO,
  RATIONAL_ONE,
  RATIONAL_MINUS_ONE,
  gcdBig,
  lcmBig,
  absBig,
  isqrtBig,
  irootExact,
  factorBigInt,
  divisorsBigInt,
  radicalDecompose,
} from './rational.js';
import {
  ZERO,
  ONE,
  NEG_ONE,
  num,
  sym,
  add,
  mul,
  pow,
  toNode,
  exprKey,
  exprEquals,
  isExpr,
} from './expr.js';

export const RAT_ZERO = RATIONAL_ZERO;
export const RAT_ONE = RATIONAL_ONE;
export const RAT_NEG_ONE = RATIONAL_MINUS_ONE;

const MAX_POLY_TERMS = 30000;

// ---------------------------------------------------------------------------
// Monomials
// ---------------------------------------------------------------------------

/** A monomial is a sorted array of [atomKey, positiveExponent]. */
function monoKey(mono) {
  if (mono.length === 0) return '';
  let out = '';
  for (const [k, e] of mono) out += `${k.length}#${k}^${e}|`;
  return out;
}

function monoFromMap(map) {
  const entries = [];
  for (const [k, e] of map.entries()) {
    if (e > 0) entries.push([k, e]);
  }
  entries.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  return entries;
}

function monoToMap(mono) {
  const m = new Map();
  for (const [k, e] of mono) m.set(k, e);
  return m;
}

function monoMul(a, b) {
  if (a.length === 0) return b;
  if (b.length === 0) return a;
  const map = monoToMap(a);
  for (const [k, e] of b) map.set(k, (map.get(k) || 0) + e);
  return monoFromMap(map);
}

function monoGcd(a, b) {
  const mapB = monoToMap(b);
  const out = [];
  for (const [k, e] of a) {
    const eb = mapB.get(k) || 0;
    if (eb > 0) out.push([k, Math.min(e, eb)]);
  }
  return out;
}

function monoDivideExact(a, b) {
  const map = monoToMap(a);
  for (const [k, e] of b) {
    const current = map.get(k) || 0;
    if (current < e) return null;
    const next = current - e;
    if (next === 0) map.delete(k);
    else map.set(k, next);
  }
  return monoFromMap(map);
}

function monoTotalDegree(mono) {
  let d = 0;
  for (const [, e] of mono) d += e;
  return d;
}

function monoPow(mono, n) {
  return mono.map(([k, e]) => [k, e * n]);
}

// ---------------------------------------------------------------------------
// Poly
// ---------------------------------------------------------------------------

export class Poly {
  constructor(terms = new Map(), atoms = new Map()) {
    this.terms = terms; // Map<monoKey, { mono, coeff }>
    this.atoms = atoms; // Map<atomKey, Expr>
  }

  static fromTerms(termsMap, atoms) {
    const used = new Set();
    for (const term of termsMap.values()) {
      if (term.coeff.isZero()) continue;
      for (const [k] of term.mono) used.add(k);
    }
    const filtered = new Map();
    for (const k of used) {
      const atom = atoms.get(k);
      if (!atom) throw new CasError('Internal polynomial atom error', 'internal_error');
      filtered.set(k, atom);
    }
    return new Poly(termsMap, filtered);
  }

  static zero() {
    return new Poly(new Map(), new Map());
  }

  static constant(c) {
    const coeff = Rational.of(c);
    if (coeff.isZero()) return Poly.zero();
    const terms = new Map();
    terms.set('', { mono: [], coeff });
    return new Poly(terms, new Map());
  }

  static atom(atomExpr) {
    const expr = isExpr(atomExpr) ? atomExpr : toNode(atomExpr);
    const key = exprKey(expr);
    const mono = [[key, 1]];
    const terms = new Map();
    terms.set(monoKey(mono), { mono, coeff: RATIONAL_ONE });
    const atoms = new Map();
    atoms.set(key, expr);
    return new Poly(terms, atoms);
  }

  clone() {
    const terms = new Map();
    for (const [k, t] of this.terms.entries()) terms.set(k, { mono: t.mono, coeff: t.coeff });
    return new Poly(terms, new Map(this.atoms));
  }

  isZero() {
    return this.terms.size === 0;
  }

  constantValue() {
    if (this.terms.size === 0) return RATIONAL_ZERO;
    if (this.terms.size === 1) {
      const t = this.terms.values().next().value;
      if (t.mono.length === 0) return t.coeff;
    }
    return null;
  }

  isConstant() {
    return this.constantValue() !== null;
  }

  neg() {
    const terms = new Map();
    for (const [k, t] of this.terms.entries()) terms.set(k, { mono: t.mono, coeff: t.coeff.neg() });
    return new Poly(terms, new Map(this.atoms));
  }

  scale(c) {
    const factor = Rational.of(c);
    if (factor.isZero() || this.isZero()) return Poly.zero();
    const terms = new Map();
    for (const [k, t] of this.terms.entries()) {
      const coeff = t.coeff.mul(factor);
      if (!coeff.isZero()) terms.set(k, { mono: t.mono, coeff });
    }
    return Poly.fromTerms(terms, this.atoms);
  }

  add(other) {
    const atoms = new Map(this.atoms);
    for (const [k, a] of other.atoms.entries()) atoms.set(k, a);
    const terms = new Map();
    for (const [k, t] of this.terms.entries()) terms.set(k, { mono: t.mono, coeff: t.coeff });
    for (const [k, t] of other.terms.entries()) {
      const existing = terms.get(k);
      if (existing) {
        const coeff = existing.coeff.add(t.coeff);
        if (coeff.isZero()) terms.delete(k);
        else terms.set(k, { mono: existing.mono, coeff });
      } else {
        terms.set(k, { mono: t.mono, coeff: t.coeff });
      }
      if (terms.size > MAX_POLY_TERMS) throw new LimitError('Polynomial has too many terms');
    }
    return Poly.fromTerms(terms, atoms);
  }

  sub(other) {
    return this.add(other.neg());
  }

  mul(other) {
    if (this.isZero() || other.isZero()) return Poly.zero();
    const atoms = new Map(this.atoms);
    for (const [k, a] of other.atoms.entries()) atoms.set(k, a);
    const terms = new Map();
    for (const ta of this.terms.values()) {
      for (const tb of other.terms.values()) {
        const mono = monoMul(ta.mono, tb.mono);
        const key = monoKey(mono);
        const coeff = ta.coeff.mul(tb.coeff);
        const existing = terms.get(key);
        if (existing) {
          const sum = existing.coeff.add(coeff);
          if (sum.isZero()) terms.delete(key);
          else terms.set(key, { mono: existing.mono, coeff: sum });
        } else if (!coeff.isZero()) {
          terms.set(key, { mono, coeff });
          if (terms.size > MAX_POLY_TERMS) throw new LimitError('Polynomial has too many terms');
        }
      }
    }
    return Poly.fromTerms(terms, atoms);
  }

  pow(n) {
    let exp = BigInt(n);
    if (exp < 0n) throw new CasError('Negative polynomial power', 'domain_error');
    if (exp === 0n) return Poly.constant(1);
    let result = Poly.constant(1);
    let base = this;
    let e = exp;
    while (e > 0n) {
      if (e & 1n) result = result.mul(base);
      e >>= 1n;
      if (e) base = base.mul(base);
    }
    return result;
  }

  /** A deterministic canonical key used to match equal factors. */
  key() {
    const items = [...this.terms.values()]
      .map((t) => `${monoKey(t.mono)}:${t.coeff.toString()}`)
      .sort();
    return items.join(';');
  }
}

// ---------------------------------------------------------------------------
// Expression <-> rational function conversion
// ---------------------------------------------------------------------------

function atomPoly(expr) {
  return Poly.atom(expr);
}

/**
 * Converts an expression to a quotient of polynomials. Non-polynomial
 * sub-expressions become indeterminates, and integer powers (including
 * negative ones) are expanded through polynomial arithmetic.
 */
export function exprToRational(expr) {
  const node = isExpr(expr) ? expr : toNode(expr);
  const convert = (e) => {
    switch (e.type) {
      case 'num':
        return { num: Poly.constant(e.value), den: Poly.constant(1) };
      case 'sym':
        return { num: atomPoly(e), den: Poly.constant(1) };
      case 'add': {
        let acc = { num: Poly.zero(), den: Poly.constant(1) };
        for (const term of e.terms) {
          const r = convert(term);
          const num = acc.num.mul(r.den).add(r.num.mul(acc.den));
          const den = acc.den.mul(r.den);
          acc = { num, den };
        }
        return acc;
      }
      case 'mul': {
        let num = Poly.constant(1);
        let den = Poly.constant(1);
        for (const factor of e.factors) {
          const r = convert(factor);
          num = num.mul(r.num);
          den = den.mul(r.den);
        }
        return { num, den };
      }
      case 'pow': {
        if (e.exp.type === 'num' && e.exp.value.isInteger()) {
          const n = e.exp.value.n;
          if (n >= 0n) {
            if (n > 1000n) throw new LimitError('Exponent is too large to expand');
            const base = convert(e.base);
            return { num: base.num.pow(n), den: base.den.pow(n) };
          }
          const base = convert(e.base);
          const positive = -n;
          if (positive > 1000n) throw new LimitError('Exponent is too large to expand');
          return { num: base.den.pow(positive), den: base.num.pow(positive) };
        }
        return { num: atomPoly(e), den: Poly.constant(1) };
      }
      case 'func':
        return { num: atomPoly(e), den: Poly.constant(1) };
      default:
        throw new CasError(`Cannot convert node type ${e.type}`, 'internal_error');
    }
  };
  return convert(node);
}

export function polyToExpr(poly) {
  if (poly.isZero()) return ZERO;
  const terms = [];
  for (const term of poly.terms.values()) {
    if (term.coeff.isZero()) continue;
    const factors = [];
    for (const [key, exp] of term.mono) {
      const atom = poly.atoms.get(key);
      if (!atom) throw new CasError('Missing atom while rendering polynomial', 'internal_error');
      factors.push(exp === 1 ? atom : pow(atom, num(exp)));
    }
    if (term.coeff.isOne() && factors.length === 0) {
      terms.push(ONE);
    } else if (factors.length === 0) {
      terms.push(num(term.coeff));
    } else {
      terms.push(mul(num(term.coeff), ...factors));
    }
  }
  if (terms.length === 0) return ZERO;
  return add(...terms);
}

export function rationalToExpr(rat) {
  const dc = rat.den.constantValue();
  if (dc !== null) {
    if (dc.isZero()) throw new CasError('Division by zero polynomial', 'division_by_zero');
    if (dc.isOne()) return polyToExpr(rat.num);
    return polyToExpr(rat.num.scale(dc.inv()));
  }
  return mul(polyToExpr(rat.num), pow(polyToExpr(rat.den), num(-1)));
}

// ---------------------------------------------------------------------------
// Content, primitive part, monomial extraction
// ---------------------------------------------------------------------------

/** Positive rational c such that every coeff/c is an integer with gcd 1. */
export function contentPositive(coeffs) {
  let l = 1n;
  let any = false;
  for (const c of coeffs) {
    if (c.isZero()) continue;
    any = true;
    l = lcmBig(l, c.d);
  }
  if (!any) return RATIONAL_ZERO;
  let g = 0n;
  for (const c of coeffs) {
    if (c.isZero()) continue;
    g = gcdBig(g, absBig(c.n) * (l / c.d));
  }
  return new Rational(g, l);
}

function compareMonomials(a, b) {
  const da = monoTotalDegree(a);
  const db = monoTotalDegree(b);
  if (da !== db) return da - db;
  const mapA = monoToMap(a);
  const mapB = monoToMap(b);
  const keys = new Set([...mapA.keys(), ...mapB.keys()]);
  const sorted = [...keys].sort();
  for (const k of sorted) {
    const ea = mapA.get(k) || 0;
    const eb = mapB.get(k) || 0;
    if (ea !== eb) return ea - eb;
  }
  return 0;
}

function polyLeadingTerm(poly) {
  let best = null;
  for (const term of poly.terms.values()) {
    if (!best || compareMonomials(term.mono, best.mono) > 0) best = term;
  }
  return best;
}

/** Splits a polynomial into a signed rational scalar and a primitive integer polynomial. */
export function polyContentSigned(poly) {
  if (poly.isZero()) return { scalar: RATIONAL_ZERO, primitive: poly };
  const coeffs = [...poly.terms.values()].map((t) => t.coeff);
  const content = contentPositive(coeffs);
  let primitive = poly.scale(content.inv());
  const lead = polyLeadingTerm(primitive);
  let scalar = content;
  if (lead && lead.coeff.isNegative()) {
    primitive = primitive.neg();
    scalar = scalar.neg();
  }
  return { scalar, primitive };
}

function monomialGcd(poly) {
  if (poly.isZero()) return [];
  const first = poly.terms.values().next().value;
  const mins = monoToMap(first.mono);
  for (const term of poly.terms.values()) {
    const map = monoToMap(term.mono);
    for (const [k, e] of [...mins.entries()]) {
      const other = map.get(k) || 0;
      if (other < e) {
        if (other === 0) mins.delete(k);
        else mins.set(k, other);
      }
    }
  }
  return monoFromMap(mins);
}

function divideByMonomial(poly, mono) {
  const terms = new Map();
  for (const t of poly.terms.values()) {
    const nextMono = monoDivideExact(t.mono, mono);
    if (nextMono === null) throw new CasError('Monomial does not divide polynomial', 'internal_error');
    terms.set(monoKey(nextMono), { mono: nextMono, coeff: t.coeff });
  }
  return Poly.fromTerms(terms, poly.atoms);
}

// ---------------------------------------------------------------------------
// Dense univariate polynomials over Q (low degree first, zero = [])
// ---------------------------------------------------------------------------

function R(x) {
  return x instanceof Rational ? x : Rational.of(x);
}

export function uTrim(a) {
  let i = a.length - 1;
  while (i >= 0 && a[i].isZero()) i -= 1;
  return a.slice(0, i + 1);
}

export function uDeg(a) {
  return a.length - 1;
}

export function uIsZero(a) {
  return a.length === 0;
}

export function uAdd(a, b) {
  const n = Math.max(a.length, b.length);
  const out = [];
  for (let i = 0; i < n; i += 1) {
    out.push((a[i] || RAT_ZERO).add(b[i] || RAT_ZERO));
  }
  return uTrim(out);
}

export function uSub(a, b) {
  const n = Math.max(a.length, b.length);
  const out = [];
  for (let i = 0; i < n; i += 1) {
    out.push((a[i] || RAT_ZERO).sub(b[i] || RAT_ZERO));
  }
  return uTrim(out);
}

export function uNeg(a) {
  return a.map((c) => c.neg());
}

export function uScale(a, c) {
  const factor = R(c);
  if (factor.isZero()) return [];
  return uTrim(a.map((x) => x.mul(factor)));
}

export function uMul(a, b) {
  if (a.length === 0 || b.length === 0) return [];
  const out = new Array(a.length + b.length - 1).fill(RAT_ZERO);
  for (let i = 0; i < a.length; i += 1) {
    if (a[i].isZero()) continue;
    for (let j = 0; j < b.length; j += 1) {
      if (b[j].isZero()) continue;
      out[i + j] = out[i + j].add(a[i].mul(b[j]));
    }
  }
  return uTrim(out);
}

export function uPow(a, n) {
  let exp = BigInt(n);
  if (exp < 0n) throw new CasError('Negative univariate polynomial power', 'domain_error');
  let result = [RAT_ONE];
  let base = uTrim(a);
  let e = exp;
  while (e > 0n) {
    if (e & 1n) result = uMul(result, base);
    e >>= 1n;
    if (e) base = uMul(base, base);
  }
  return result;
}

export function uDivMod(a, b) {
  const divisor = uTrim(b);
  if (divisor.length === 0) throw new CasError('Polynomial division by zero', 'division_by_zero');
  let rem = uTrim(a);
  if (rem.length < divisor.length) return [[], rem];
  const q = new Array(rem.length - divisor.length + 1).fill(RAT_ZERO);
  const lead = divisor[divisor.length - 1];
  while (rem.length >= divisor.length && rem.length > 0) {
    const shift = rem.length - divisor.length;
    const coeff = rem[rem.length - 1].div(lead);
    q[shift] = coeff;
    for (let i = 0; i < divisor.length; i += 1) {
      const idx = i + shift;
      rem[idx] = rem[idx].sub(coeff.mul(divisor[i]));
    }
    rem = uTrim(rem);
  }
  return [uTrim(q), rem];
}

export function uMonic(a) {
  const p = uTrim(a);
  if (p.length === 0) return [];
  const lead = p[p.length - 1];
  if (lead.isOne()) return p;
  return uScale(p, lead.inv());
}

export function uGcd(a, b) {
  let x = uTrim(a);
  let y = uTrim(b);
  while (y.length > 0) {
    const [, r] = uDivMod(x, y);
    x = y;
    y = r;
  }
  return x.length ? uMonic(x) : [];
}

export function uEgcd(a, b) {
  let r0 = uTrim(a);
  let r1 = uTrim(b);
  let s0 = [RAT_ONE];
  let s1 = [];
  let t0 = [];
  let t1 = [RAT_ONE];
  while (r1.length > 0) {
    const [q, r] = uDivMod(r0, r1);
    [r0, r1] = [r1, r];
    [s0, s1] = [s1, uSub(s0, uMul(q, s1))];
    [t0, t1] = [t1, uSub(t0, uMul(q, t1))];
  }
  if (r0.length === 0) return [[], [], []];
  const lead = r0[r0.length - 1];
  const inv = lead.inv();
  return [uScale(r0, inv), uScale(s0, inv), uScale(t0, inv)];
}

export function uDerivative(a) {
  if (a.length <= 1) return [];
  const out = [];
  for (let i = 1; i < a.length; i += 1) {
    out.push(a[i].mul(new Rational(BigInt(i))));
  }
  return uTrim(out);
}

export function uEvaluate(a, x) {
  const point = R(x);
  let acc = RAT_ZERO;
  for (let i = a.length - 1; i >= 0; i -= 1) {
    acc = acc.mul(point).add(a[i]);
  }
  return acc;
}

export function uKey(a) {
  return a.map((c) => c.toString()).join(',');
}

/** Converts a Poly with at most one atom to dense univariate coefficients. */
export function denseFromPoly(poly) {
  if (poly.isZero()) return { atom: null, atomKey: null, coeffs: [] };
  if (poly.atoms.size === 0) {
    return { atom: null, atomKey: null, coeffs: [poly.constantValue()] };
  }
  if (poly.atoms.size > 1) throw new CasError('Polynomial is multivariate', 'domain_error');
  const [atomKey, atom] = poly.atoms.entries().next().value;
  let maxExp = 0;
  for (const t of poly.terms.values()) {
    for (const [k, e] of t.mono) {
      if (k !== atomKey) throw new CasError('Polynomial is multivariate', 'domain_error');
      if (e > maxExp) maxExp = e;
    }
  }
  const coeffs = new Array(maxExp + 1).fill(RAT_ZERO);
  for (const t of poly.terms.values()) {
    const exp = t.mono.length === 0 ? 0 : t.mono[0][1];
    coeffs[exp] = coeffs[exp].add(t.coeff);
  }
  return { atom, atomKey, coeffs: uTrim(coeffs) };
}

export function univariateToPoly(coeffs, atom) {
  const c = uTrim(coeffs);
  if (c.length === 0) return Poly.zero();
  if (!atom) return Poly.constant(c[0]);
  const key = exprKey(atom);
  const atoms = new Map([[key, atom]]);
  const terms = new Map();
  for (let i = 0; i < c.length; i += 1) {
    if (c[i].isZero()) continue;
    const mono = i === 0 ? [] : [[key, i]];
    terms.set(monoKey(mono), { mono, coeff: c[i] });
  }
  return Poly.fromTerms(terms, atoms);
}

function primitiveIntegerDense(coeffs) {
  const c = uTrim(coeffs);
  if (c.length === 0) return { ints: [], scale: RAT_ZERO };
  let l = 1n;
  for (const x of c) l = lcmBig(l, x.d);
  let ints = c.map((x) => new Rational(x.n * (l / x.d), 1n));
  let g = 0n;
  for (const x of ints) g = gcdBig(g, absBig(x.n));
  if (g > 1n) ints = ints.map((x) => new Rational(x.n / g, 1n));
  let scale = new Rational(g, l);
  if (ints[ints.length - 1].n < 0n) {
    ints = ints.map((x) => x.neg());
    scale = scale.neg();
  }
  return { ints, scale };
}

function rationalSqrt(q) {
  const v = R(q);
  if (v.isNegative()) return null;
  const rn = irootExact(v.n, 2n);
  const rd = irootExact(v.d, 2n);
  if (rn === null || rd === null) return null;
  return new Rational(rn, rd);
}

function rationalRootExact(c, n) {
  // Exact real n-th root of a rational, or null.
  const v = R(c);
  const index = BigInt(n);
  const rn = irootExact(v.n, index); // handles negative for odd index
  const rd = irootExact(v.d, index);
  if (rn === null || rd === null) return null;
  return new Rational(rn, rd);
}

// ---------------------------------------------------------------------------
// Univariate factorisation over Q
// ---------------------------------------------------------------------------

function findRationalRoot(f) {
  const poly = uTrim(f);
  const n = poly.length - 1;
  if (n <= 0) return null;
  const { ints } = primitiveIntegerDense(poly);
  if (ints[0].n === 0n) return RATIONAL_ZERO;
  let pDivs;
  let qDivs;
  try {
    pDivs = divisorsBigInt(absBig(ints[0].n), 20000);
    qDivs = divisorsBigInt(absBig(ints[n].n), 20000);
  } catch (err) {
    if (err instanceof LimitError || err.code === 'limit') return null;
    throw err;
  }
  for (const p of pDivs) {
    for (const q of qDivs) {
      if (gcdBig(p, q) !== 1n) continue;
      for (const sign of [1n, -1n]) {
        const candidate = new Rational(sign * p, q);
        if (uEvaluate(ints, candidate).isZero()) return candidate;
      }
    }
  }
  return null;
}

function interpolateDense(points) {
  // points: array of [x, y] Rational pairs
  let result = [];
  for (let i = 0; i < points.length; i += 1) {
    const [xi, yi] = points[i];
    let basis = [RAT_ONE];
    let denom = RAT_ONE;
    for (let j = 0; j < points.length; j += 1) {
      if (i === j) continue;
      const [xj] = points[j];
      basis = uMul(basis, [xj.neg(), RAT_ONE]);
      denom = denom.mul(xi.sub(xj));
    }
    const scale = yi.div(denom);
    result = uAdd(result, uScale(basis, scale));
  }
  return uTrim(result);
}

/**
 * Factors a monic quartic with no rational roots into two monic quadratics
 * over Q, when possible, using the cubic resolvent.
 */
function factorQuarticSplit(f) {
  const p = uTrim(f);
  if (p.length !== 5) return null;
  const lead = p[4];
  const B = p[3].div(lead);
  const C = p[2].div(lead);
  const D = p[1].div(lead);
  const E = p[0].div(lead);
  // u^3 - C u^2 + (B D - 4 E) u - (B^2 E - 4 C E + D^2)
  const r0 = B.mul(B).mul(E).sub(C.mul(E).mul(4)).add(D.mul(D)).neg();
  const r1 = B.mul(D).sub(E.mul(4));
  const r2 = C.neg();
  const resolvent = [r0, r1, r2, RAT_ONE];
  // Collect distinct rational roots of the resolvent.
  const roots = [];
  let rem = resolvent;
  for (let guard = 0; guard < 3 && uDeg(rem) > 0; guard += 1) {
    const root = findRationalRoot(rem);
    if (root === null) break;
    roots.push(root);
    rem = uDivMod(rem, [root.neg(), RAT_ONE])[0];
  }
  for (const u of roots) {
    const pr = C.sub(u);
    const disc1 = B.mul(B).sub(pr.mul(4));
    const s1 = rationalSqrt(disc1);
    if (s1 === null) continue;
    const disc2 = u.mul(u).sub(E.mul(4));
    const s2 = rationalSqrt(disc2);
    if (s2 === null) continue;
    const pcoef = B.add(s1).div(2);
    const rcoef = B.sub(s1).div(2);
    for (const sign of [1, -1]) {
      const s2signed = sign === 1 ? s2 : s2.neg();
      const qcoef = u.add(s2signed).div(2);
      const scoef = u.sub(s2signed).div(2);
      if (pcoef.mul(scoef).add(qcoef.mul(rcoef)).equals(D)) {
        const f1 = [qcoef, pcoef, RAT_ONE];
        const f2 = [scoef, rcoef, RAT_ONE];
        if (uDeg(f1) === 2 && uDeg(f2) === 2) return [uMonic(f1), uMonic(f2)];
      }
    }
  }
  return null;
}

const KRONECKER_POINTS = [0n, 1n, -1n, 2n, -2n, 3n, -3n, 4n, -4n, 5n, -5n, 6n, -6n, 7n, -7n, 8n, -8n];
const KRONECKER_MAX_COMBOS = 40000;

function evalIntegerPoly(intCoeffs, x) {
  let acc = 0n;
  for (let i = intCoeffs.length - 1; i >= 0; i -= 1) {
    acc = acc * x + intCoeffs[i];
  }
  return acc;
}

function kroneckerSplit(f) {
  const poly = uTrim(f);
  const n = poly.length - 1;
  if (n < 4 || n > 16) return null;
  const { ints } = primitiveIntegerDense(poly);
  const intCoeffs = ints.map((c) => c.n); // leading positive
  const usable = [];
  for (const x of KRONECKER_POINTS) {
    const value = evalIntegerPoly(intCoeffs, x);
    if (value !== 0n) usable.push([x, value]);
  }
  if (usable.length < 2) return null;
  for (let d = 2; d <= Math.floor(n / 2); d += 1) {
    if (usable.length < d + 1) break;
    const chosen = usable.slice(0, d + 1);
    const divisorLists = [];
    let combos = 1n;
    let aborted = false;
    for (const [, value] of chosen) {
      let divs;
      try {
        divs = divisorsBigInt(absBig(value), 20000);
      } catch (err) {
        if (err instanceof LimitError || err.code === 'limit') {
          aborted = true;
          break;
        }
        throw err;
      }
      const signed = [];
      for (const dv of divs) {
        signed.push(dv);
        signed.push(-dv);
      }
      divisorLists.push(signed);
      combos *= BigInt(signed.length);
      if (combos > BigInt(KRONECKER_MAX_COMBOS)) {
        aborted = true;
        break;
      }
    }
    if (aborted) continue;

    const selected = new Array(chosen.length);
    let found = null;
    const search = (idx) => {
      if (found) return;
      if (idx === chosen.length) {
        const points = chosen.map(([x], i) => [new Rational(x), new Rational(selected[i])]);
        const candidate = interpolateDense(points);
        if (candidate.length < 2 || candidate.length - 1 > d) return;
        if (!candidate.every((c) => c.isInteger())) return;
        let G = candidate;
        if (G[G.length - 1].isNegative()) G = uScale(G, -1);
        const content = contentPositive(G);
        if (!content.isOne()) G = uScale(G, content.inv());
        // Primitive integer G must divide the primitive integer F.
        const [q, rem] = uDivMod(ints, G);
        if (rem.length !== 0) return;
        // Quotient may have rational coefficients; monic normalisation gives factors of poly.
        const Gmonic = uMonic(G);
        const Qmonic = uMonic(q);
        if (uDeg(Gmonic) >= 1 && uDeg(Qmonic) >= 1) {
          found = [Gmonic, Qmonic];
        }
        return;
      }
      for (const v of divisorLists[idx]) {
        selected[idx] = v;
        search(idx + 1);
        if (found) return;
      }
    };
    search(0);
    if (found) return found;
  }
  return null;
}

function exponentGcd(f) {
  let g = 0;
  for (let i = 1; i < f.length; i += 1) {
    if (!f[i].isZero()) g = g === 0 ? i : gcdInt(g, i);
  }
  return g;
}

function gcdInt(a, b) {
  let x = Math.abs(a);
  let y = Math.abs(b);
  while (y) {
    [x, y] = [y, x % y];
  }
  return x;
}

function integerDivisors(n) {
  if (n <= 0) return [];
  const out = [];
  for (let i = 1; i * i <= n; i += 1) {
    if (n % i === 0) {
      out.push(i);
      if (i * i !== n) out.push(n / i);
    }
  }
  out.sort((a, b) => a - b);
  return out;
}

function compressDense(f, d) {
  const out = [];
  for (let i = 0; i < f.length; i += d) out.push(f[i]);
  return uTrim(out);
}

function substituteXnDense(h, d) {
  if (h.length === 0) return [];
  const out = new Array((h.length - 1) * d + 1).fill(RAT_ZERO);
  for (let i = 0; i < h.length; i += 1) {
    if (!h[i].isZero()) out[i * d] = h[i];
  }
  return uTrim(out);
}

function factorMonic(fIn, allowDecompose, out, depth) {
  if (depth > 80) throw new LimitError('Factoring recursion depth exceeded');
  let f = uTrim(fIn);
  if (f.length <= 1) return;
  // Rational roots (linear factors).
  let guard = 0;
  while (uDeg(f) >= 1 && guard < 1000) {
    guard += 1;
    const root = findRationalRoot(f);
    if (root === null) break;
    out.push(uMonic([root.neg(), RAT_ONE]));
    f = uMonic(uDivMod(f, [root.neg(), RAT_ONE])[0]);
  }
  if (uDeg(f) <= 0) return;
  const n = uDeg(f);
  if (n === 1) {
    out.push(uMonic(f));
    return;
  }
  if (allowDecompose) {
    const g = exponentGcd(f);
    if (g > 1) {
      const divisors = integerDivisors(g).filter((d) => d > 1);
      for (const d of divisors) {
        const compressed = compressDense(f, d);
        if (uDeg(compressed) < 1) continue;
        const subFactors = [];
        factorMonic(uMonic(compressed), true, subFactors, depth + 1);
        if (subFactors.length > 1) {
          for (const h of subFactors) {
            const H = substituteXnDense(h, d);
            factorMonic(uMonic(H), false, out, depth + 1);
          }
          return;
        }
      }
    }
  }
  if (n === 2 || n === 3) {
    out.push(uMonic(f));
    return;
  }
  if (n === 4) {
    const split = factorQuarticSplit(uMonic(f));
    if (split) {
      factorMonic(split[0], false, out, depth + 1);
      factorMonic(split[1], false, out, depth + 1);
    } else {
      out.push(uMonic(f));
    }
    return;
  }
  const split = kroneckerSplit(uMonic(f));
  if (split) {
    factorMonic(split[0], false, out, depth + 1);
    factorMonic(split[1], false, out, depth + 1);
  } else {
    out.push(uMonic(f));
  }
}

/**
 * Complete factorisation of a univariate polynomial over Q.
 * Returns { scalar, factors: [{ poly, mult }] } with primitive integer
 * factors having positive leading coefficients.
 */
export function factorUnivariateDense(coeffs) {
  const c = uTrim(coeffs);
  if (c.length === 0) return { scalar: RAT_ZERO, factors: [] };
  if (c.length === 1) return { scalar: c[0], factors: [] };

  let content = contentPositive(c);
  let p = uScale(c, content.inv()); // primitive integer polynomial
  let scalar = content;
  if (p[p.length - 1].isNegative()) {
    p = uScale(p, -1);
    scalar = scalar.neg();
  }

  let k = 0;
  while (p.length > 1 && p[0].isZero()) {
    p = p.slice(1);
    k += 1;
  }
  const rawFactors = [];
  if (k > 0) rawFactors.push([RAT_ZERO, RAT_ONE]); // x, multiplied k times below
  const multiplicity = new Map();
  if (k > 0) {
    const xPoly = [RAT_ZERO, RAT_ONE];
    multiplicity.set(uKey(xPoly), { poly: xPoly, mult: k });
  }
  if (p.length > 1) {
    const leading = p[p.length - 1];
    scalar = scalar.mul(leading);
    const monic = uMonic(p);
    const monicFactors = [];
    factorMonic(monic, true, monicFactors, 0);
    for (const f of monicFactors) {
      const cc = contentPositive(f);
      const prim = uScale(f, cc.inv());
      scalar = scalar.mul(cc);
      const key = uKey(prim);
      const existing = multiplicity.get(key);
      if (existing) existing.mult += 1;
      else multiplicity.set(key, { poly: prim, mult: 1 });
    }
  }
  const factors = [...multiplicity.values()].sort((a, b) => {
    const ka = uKey(a.poly);
    const kb = uKey(b.poly);
    return ka < kb ? -1 : ka > kb ? 1 : 0;
  });
  return { scalar, factors };
}

// ---------------------------------------------------------------------------
// Multivariate factorisation helpers
// ---------------------------------------------------------------------------

function polyKey(poly) {
  return poly.key();
}

function termMonoMap(term) {
  return monoToMap(term.mono);
}

function monoToPoly(atomMap, mono, coeff = RAT_ONE) {
  let p = Poly.constant(coeff);
  for (const [key, exp] of mono) {
    const atom = atomMap.get(key);
    p = p.mul(Poly.atom(atom).pow(exp));
  }
  return p;
}

function perfectPowerMonomial(poly, atomMap, n) {
  if (poly.terms.size !== 1) return null;
  const term = poly.terms.values().next().value;
  const rootCoeff = rationalRootExact(term.coeff, n);
  if (rootCoeff === null) return null;
  const rootMono = [];
  for (const [k, e] of term.mono) {
    if (e % n !== 0) return null;
    rootMono.push([k, e / n]);
  }
  return { poly: monoToPoly(atomMap, rootMono, rootCoeff), coeff: rootCoeff, mono: rootMono };
}

function tryDifferenceOfSquares(p) {
  if (p.terms.size !== 2) return null;
  const terms = [...p.terms.values()];
  const [a, b] = terms;
  if (a.coeff.sign() === b.coeff.sign()) return null;
  const pos = a.coeff.isPositive() ? a : b;
  const neg = a.coeff.isNegative() ? a : b;
  const atoms = p.atoms;
  const A = perfectPowerMonomial(new Poly(new Map([['x', pos]]), atoms), atoms, 2);
  const negativeTerm = { mono: neg.mono, coeff: neg.coeff.neg() };
  const B = perfectPowerMonomial(new Poly(new Map([['x', negativeTerm]]), atoms), atoms, 2);
  if (!A || !B) return null;
  const AP = A.poly;
  const BP = B.poly;
  const product = AP.sub(BP).mul(AP.add(BP));
  if (product.key() !== p.key()) return null;
  return [AP.sub(BP), AP.add(BP)];
}

function trySumDifferenceOfCubes(p) {
  if (p.terms.size !== 2) return null;
  const terms = [...p.terms.values()];
  const [a, b] = terms;
  const A = perfectPowerMonomial(new Poly(new Map([['x', a]]), p.atoms), p.atoms, 3);
  const B = perfectPowerMonomial(new Poly(new Map([['x', b]]), p.atoms), p.atoms, 3);
  if (!A || !B) return null;
  const AP = A.poly;
  const BP = B.poly;
  // A^3 + B^3 = (A + B)(A^2 - A B + B^2) holds for signed A and B.
  const f1 = AP.add(BP);
  const f2 = AP.pow(2).sub(AP.mul(BP)).add(BP.pow(2));
  if (f1.mul(f2).key() !== p.key()) return null;
  return [f1, f2];
}

function tryPerfectSquareTrinomial(p) {
  if (p.terms.size !== 3) return null;
  const terms = [...p.terms.values()];
  const squares = [];
  for (const t of terms) {
    if (!t.coeff.isPositive()) continue;
    const rootCoeff = rationalSqrt(t.coeff);
    if (rootCoeff === null) continue;
    let even = true;
    const rootMono = [];
    for (const [k, e] of t.mono) {
      if (e % 2 !== 0) {
        even = false;
        break;
      }
      rootMono.push([k, e / 2]);
    }
    if (!even) continue;
    squares.push({ term: t, rootCoeff, rootMono });
  }
  if (squares.length < 2) return null;
  for (let i = 0; i < squares.length; i += 1) {
    for (let j = i + 1; j < squares.length; j += 1) {
      const s1 = squares[i];
      const s2 = squares[j];
      const A = monoToPoly(p.atoms, s1.rootMono, s1.rootCoeff);
      const B = monoToPoly(p.atoms, s2.rootMono, s2.rootCoeff);
      const twoAB = A.mul(B).scale(2);
      const negTwoAB = twoAB.neg();
      const remaining = terms.find((t) => t !== s1.term && t !== s2.term);
      const remPoly = new Poly(new Map([['x', remaining]]), p.atoms);
      if (remPoly.key() === twoAB.key()) {
        const F = A.add(B);
        return [F, F];
      }
      if (remPoly.key() === negTwoAB.key()) {
        const F = A.sub(B);
        return [F, F];
      }
    }
  }
  return null;
}

function tryHomogeneousQuadratic(p) {
  if (p.atoms.size !== 2 || p.terms.size !== 3) return null;
  const atoms = [...p.atoms.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  const [xKey, xExpr] = atoms[0];
  const [yKey, yExpr] = atoms[1];
  let A = null;
  let B = null;
  let C = null;
  for (const t of p.terms.values()) {
    if (t.mono.length > 2) return null;
    let ex = 0;
    let ey = 0;
    for (const [k, e] of t.mono) {
      if (k === xKey) ex = e;
      else if (k === yKey) ey = e;
      else return null;
    }
    if (ex + ey !== 2) return null;
    if (ex === 2) A = t.coeff;
    else if (ex === 1 && ey === 1) B = t.coeff;
    else if (ey === 2) C = t.coeff;
    else return null;
  }
  if (!A || !B || !C) return null;
  const disc = B.mul(B).sub(A.mul(C).mul(4));
  const sq = rationalSqrt(disc);
  if (sq === null) return null;
  const twoA = A.mul(2);
  const r1 = B.neg().add(sq).div(twoA);
  const r2 = B.neg().sub(sq).div(twoA);
  const X = Poly.atom(xExpr);
  const Y = Poly.atom(yExpr);
  const F1 = X.sub(Y.scale(r1));
  const F2 = X.scale(A).sub(Y.scale(A.mul(r2)));
  if (F1.mul(F2).key() !== p.key()) return null;
  return [F1, F2];
}

function tryHomogeneousBivariate(p) {
  if (p.atoms.size !== 2 || p.terms.size < 2) return null;
  const atoms = [...p.atoms.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  const [xKey, xExpr] = atoms[0];
  const [yKey, yExpr] = atoms[1];
  let D = null;
  const exps = new Map();
  for (const t of p.terms.values()) {
    let ex = 0;
    let ey = 0;
    for (const [k, e] of t.mono) {
      if (k === xKey) ex = e;
      else if (k === yKey) ey = e;
      else return null;
    }
    if (D === null) D = ex + ey;
    else if (ex + ey !== D) return null;
    if (exps.has(ex)) return null;
    exps.set(ex, t.coeff);
  }
  if (D === null || D < 2) return null;
  const dense = new Array(D + 1).fill(RAT_ZERO);
  for (const [ex, coeff] of exps.entries()) dense[ex] = coeff;
  const factored = factorUnivariateDense(uTrim(dense));
  if (factored.factors.length < 1) return null;
  const factors = [];
  for (const f of factored.factors) {
    const coeffs = f.poly;
    const k = uDeg(coeffs);
    if (k < 1) continue;
    let hom = Poly.zero();
    for (let i = 0; i < coeffs.length; i += 1) {
      if (coeffs[i].isZero()) continue;
      const mono = [];
      if (i > 0) mono.push([xKey, i]);
      if (k - i > 0) mono.push([yKey, k - i]);
      hom = hom.add(monoToPoly(p.atoms, mono, coeffs[i]));
    }
    for (let m = 0; m < f.mult; m += 1) factors.push(hom);
  }
  if (factors.length < 2) return null;
  if (!factored.scalar.isOne()) {
    factors[0] = factors[0].scale(factored.scalar);
  }
  let product = Poly.constant(1);
  for (const f of factors) product = product.mul(f);
  if (product.key() !== p.key()) return null;
  return factors;
}

function tryGrouping(p) {
  const entries = [...p.terms.entries()];
  const n = entries.length;
  if (n < 3 || n > 8) return null;
  const full = (1 << n) - 1;
  const build = (mask) => {
    const terms = new Map();
    for (let i = 0; i < n; i += 1) {
      if (mask & (1 << i)) {
        const [k, t] = entries[i];
        terms.set(k, { mono: t.mono, coeff: t.coeff });
      }
    }
    return Poly.fromTerms(terms, p.atoms);
  };
  for (let mask = 1; mask < full; mask += 1) {
    if ((mask & 1) === 0) continue; // each unordered partition is visited once
    const A = build(mask);
    const B = build(full ^ mask);
    if (A.isZero() || B.isZero() || A.isConstant() || B.isConstant()) continue;
    const mgA = monomialGcd(A);
    const mgB = monomialGcd(B);
    const divA = divideByMonomial(A, mgA);
    const divB = divideByMonomial(B, mgB);
    const cA = polyContentSigned(divA);
    const cB = polyContentSigned(divB);
    if (cA.primitive.isConstant() || cB.primitive.isConstant()) continue;
    if (cA.primitive.key() !== cB.primitive.key()) continue;
    const gA = monoToPoly(p.atoms, mgA, cA.scalar);
    const gB = monoToPoly(p.atoms, mgB, cB.scalar);
    const F1 = gA.add(gB);
    const F2 = cA.primitive;
    if (F1.isConstant() || F2.isConstant()) continue;
    if (F1.mul(F2).key() !== p.key()) continue;
    return [F1, F2];
  }
  return null;
}

function factorMultivarPrimitive(p) {
  if (p.isZero()) return { scalar: RAT_ZERO, factors: [] };
  const c = p.constantValue();
  if (c !== null) return { scalar: c, factors: [] };
  let identity = null;
  if (p.terms.size === 2) {
    identity = tryDifferenceOfSquares(p) || trySumDifferenceOfCubes(p);
  } else if (p.terms.size === 3) {
    identity = tryPerfectSquareTrinomial(p) || tryHomogeneousQuadratic(p);
  }
  if (!identity && p.atoms.size === 2) {
    identity = tryHomogeneousBivariate(p);
  }
  if (!identity && p.terms.size >= 4 && p.terms.size <= 8) {
    identity = tryGrouping(p);
  }
  if (!identity) {
    return { scalar: RAT_ONE, factors: [{ poly: p, mult: 1 }] };
  }
  let scalar = RAT_ONE;
  const factors = [];
  const addResult = (res) => {
    scalar = scalar.mul(res.scalar);
    for (const f of res.factors) factors.push(f);
  };
  for (const factor of identity) {
    addResult(factorPoly(factor));
  }
  return { scalar, factors };
}

function combineFactors(factors) {
  const map = new Map();
  for (const f of factors) {
    if (f.poly.isConstant()) continue;
    const key = polyKey(f.poly);
    const existing = map.get(key);
    if (existing) existing.mult += f.mult;
    else map.set(key, { poly: f.poly, mult: f.mult });
  }
  const out = [...map.values()];
  out.sort((a, b) => {
    const ka = polyKey(a.poly);
    const kb = polyKey(b.poly);
    return ka < kb ? -1 : ka > kb ? 1 : 0;
  });
  return out;
}

/**
 * Factors a polynomial over Q. Univariate polynomials are factored
 * completely; multivariate polynomials are factored by content, monomial
 * factors, difference of squares, sum/difference of cubes and perfect-square
 * trinomials, with each factor factored recursively.
 */
export function factorPoly(poly) {
  if (poly.isZero()) return { scalar: RAT_ZERO, factors: [] };
  const cval = poly.constantValue();
  if (cval !== null) return { scalar: cval, factors: [] };
  if (poly.atoms.size <= 1) {
    const { atom, coeffs } = denseFromPoly(poly);
    const res = factorUnivariateDense(coeffs);
    const factors = res.factors.map((f) => ({
      poly: univariateToPoly(f.poly, atom),
      mult: f.mult,
    }));
    return { scalar: res.scalar, factors: combineFactors(factors) };
  }

  const { scalar: contentScalar, primitive } = polyContentSigned(poly);
  let scalar = contentScalar;
  const factors = [];
  let p = primitive;
  const mg = monomialGcd(p);
  if (mg.length > 0) {
    p = divideByMonomial(p, mg);
    for (const [key, exp] of mg) {
      const atom = p.atoms.get(key) || primitive.atoms.get(key);
      const atomPoly = Poly.atom(atom).pow(exp);
      factors.push({ poly: atomPoly, mult: 1 });
    }
  }
  if (!p.isZero() && !p.isConstant()) {
    const sub = factorMultivarPrimitive(p);
    scalar = scalar.mul(sub.scalar);
    for (const f of sub.factors) factors.push(f);
  }
  return { scalar, factors: combineFactors(factors) };
}

/** Renders a factored polynomial as a canonical expression. */
export function factorPolyToExpr(poly) {
  if (poly.isZero()) return ZERO;
  const { scalar, factors } = factorPoly(poly);
  if (scalar.isZero()) return ZERO;
  const parts = [];
  if (!scalar.isOne()) parts.push(num(scalar));
  for (const f of factors) {
    const base = polyToExpr(f.poly);
    parts.push(f.mult === 1 ? base : pow(base, num(f.mult)));
  }
  if (parts.length === 0) return num(scalar);
  return mul(...parts);
}

function polyFromFactorList(factors) {
  let p = Poly.constant(1);
  for (const f of factors) p = p.mul(f.poly.pow(f.mult));
  return p;
}

/** Cancels common content, monomial factors and polynomial factors in num/den. */
export function cancelRational(rat) {
  let num = rat.num;
  let den = rat.den;
  if (den.isZero()) throw new CasError('Division by zero polynomial', 'division_by_zero');
  if (num.isZero()) return { num: Poly.zero(), den: Poly.constant(1) };

  // Scalar content.
  const cN = contentPositive([...num.terms.values()].map((t) => t.coeff));
  const cD = contentPositive([...den.terms.values()].map((t) => t.coeff));
  let scalar = cN.div(cD);
  let n = num.scale(cN.inv());
  let d = den.scale(cD.inv());

  // Common monomial factor.
  const commonMono = monoGcd(monomialGcd(n), monomialGcd(d));
  if (commonMono.length > 0) {
    n = divideByMonomial(n, commonMono);
    d = divideByMonomial(d, commonMono);
  }

  // Polynomial content.
  const atomsUnion = new Set([...n.atoms.keys(), ...d.atoms.keys()]);
  if (atomsUnion.size <= 1) {
    const atom = n.atoms.values().next().value || d.atoms.values().next().value || null;
    const dn = denseFromPoly(n).coeffs;
    const dd = denseFromPoly(d).coeffs;
    if (dn.length > 0 && dd.length > 0) {
      const g = uGcd(dn, dd);
      if (uDeg(g) > 0) {
        n = univariateToPoly(uDivMod(dn, g)[0], atom);
        d = univariateToPoly(uDivMod(dd, g)[0], atom);
      }
    }
  } else {
    const fn = factorPoly(n);
    const fd = factorPoly(d);
    scalar = scalar.mul(fn.scalar).div(fd.scalar);
    const denMap = new Map();
    for (const f of fd.factors) denMap.set(polyKey(f.poly), { poly: f.poly, mult: f.mult });
    const numRemain = [];
    for (const f of fn.factors) {
      const key = polyKey(f.poly);
      const match = denMap.get(key);
      if (match) {
        const c = Math.min(f.mult, match.mult);
        if (f.mult > c) numRemain.push({ poly: f.poly, mult: f.mult - c });
        if (match.mult > c) denMap.set(key, { poly: match.poly, mult: match.mult - c });
        else denMap.delete(key);
      } else {
        numRemain.push(f);
      }
    }
    n = polyFromFactorList(numRemain);
    d = polyFromFactorList([...denMap.values()]);
  }

  // Normalise: denominator is a primitive integer polynomial with positive lead.
  const dConst = d.constantValue();
  if (dConst !== null) {
    if (dConst.isZero()) throw new CasError('Division by zero polynomial', 'division_by_zero');
    return { num: n.scale(scalar.div(dConst)), den: Poly.constant(1) };
  }
  const ds = polyContentSigned(d);
  const numCurr = n.scale(scalar.div(ds.scalar));
  return { num: numCurr, den: ds.primitive };
}

export default {
  Poly,
  exprToRational,
  polyToExpr,
  rationalToExpr,
  factorPoly,
  factorPolyToExpr,
  cancelRational,
  factorUnivariateDense,
  contentPositive,
  polyContentSigned,
  denseFromPoly,
  univariateToPoly,
};
