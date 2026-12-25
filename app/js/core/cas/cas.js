/**
 * Symbolic engine: simplification, expansion, factoring, partial fractions,
 * substitution, differentiation and exact evaluation.
 */

import { CasError, LimitError, DivisionByZeroError } from './errors.js';
import {
  Rational,
  Q,
  RATIONAL_ZERO,
  RATIONAL_ONE,
  RATIONAL_MINUS_ONE,
  radicalDecompose,
  irootExact,
} from './rational.js';
import {
  ZERO,
  ONE,
  NEG_ONE,
  num,
  sym,
  add,
  sub,
  mul,
  div,
  pow,
  neg,
  func,
  isExpr,
  exprKey,
  exprEquals,
  freeSymbols,
  containsNegativePower,
  nodeCount,
  toNode,
} from './expr.js';
import { parse, parseEquation } from './parser.js';
import {
  Poly,
  exprToRational,
  polyToExpr,
  rationalToExpr,
  cancelRational,
  factorPoly,
  factorPolyToExpr,
  denseFromPoly,
  univariateToPoly,
  factorUnivariateDense,
  uDivMod,
  uMul,
  uAdd,
  uSub,
  uScale,
  uPow,
  uEgcd,
  uDeg,
  uTrim,
  uMonic,
} from './poly.js';
import { toLatex, toText } from './latex.js';

// ---------------------------------------------------------------------------
// Input coercion
// ---------------------------------------------------------------------------

function ensureExpr(input) {
  if (isExpr(input)) return input;
  if (input instanceof Rational) return num(input);
  if (typeof input === 'number' || typeof input === 'bigint') return num(input);
  if (typeof input === 'string') return parse(input);
  throw new CasError('Expected an expression or a string', 'type_error');
}

// ---------------------------------------------------------------------------
// Local helpers
// ---------------------------------------------------------------------------

function splitSignExpr(expr) {
  if (expr.type === 'num') {
    if (expr.value.isNegative()) return { negative: true, abs: num(expr.value.neg()) };
    return { negative: false, abs: expr };
  }
  if (expr.type === 'mul' && expr.factors[0].type === 'num' && expr.factors[0].value.isNegative()) {
    const c = expr.factors[0].value.neg();
    const rest = expr.factors.slice(1);
    const factors = c.isOne() ? rest : [num(c), ...rest];
    const abs = factors.length === 1 ? factors[0] : mul(...factors);
    return { negative: true, abs };
  }
  return { negative: false, abs: expr };
}

// splitCoeff is internal to expr.js; reproduce the tiny extraction here.
function splitCoeff(expr) {
  if (expr.type === 'num') return { coeff: expr.value, rest: null };
  if (expr.type === 'mul' && expr.factors[0].type === 'num') {
    const restFactors = expr.factors.slice(1);
    const rest = restFactors.length === 1 ? restFactors[0] : mul(...restFactors);
    return { coeff: expr.factors[0].value, rest };
  }
  return { coeff: RATIONAL_ONE, rest: expr };
}

function floorRational(r) {
  let q = r.n / r.d;
  const rem = r.n % r.d;
  if (rem !== 0n && r.n < 0n) q -= 1n;
  return q;
}

function ceilRational(r) {
  let q = r.n / r.d;
  const rem = r.n % r.d;
  if (rem !== 0n && r.n > 0n) q += 1n;
  return q;
}

function roundRational(r) {
  const negative = r.isNegative();
  const a = r.abs();
  let q = a.n / a.d;
  const rem = a.n % a.d;
  if (rem * 2n >= a.d) q += 1n;
  return negative ? -q : q;
}

function factorialBig(n) {
  if (n < 0n) throw new CasError('Factorial is undefined for negative integers', 'domain_error');
  if (n > 3000n) throw new LimitError('Factorial argument is too large');
  let result = 1n;
  for (let i = 2n; i <= n; i += 1n) result *= i;
  return result;
}

function binomialBig(n, k) {
  if (k < 0n || k > n) return 0n;
  let kk = k;
  if (kk > n - kk) kk = n - kk;
  let result = 1n;
  for (let i = 1n; i <= kk; i += 1n) {
    result = (result * (n - kk + i)) / i;
  }
  return result;
}

function permutationBig(n, k) {
  if (k < 0n || k > n) return 0n;
  let result = 1n;
  for (let i = 0n; i < k; i += 1n) result *= n - i;
  return result;
}

// ---------------------------------------------------------------------------
// Trigonometric special values
// ---------------------------------------------------------------------------

const HALF = new Rational(1n, 2n);
const ONE_THIRD = new Rational(1n, 3n);

function sqrtTerm(n) {
  return pow(num(n), num(HALF));
}

function halfSqrt(n) {
  return mul(num(HALF), sqrtTerm(n));
}

const SIN_TABLE = new Map([
  ['0/1', ZERO],
  ['1/6', num(HALF)],
  ['1/4', halfSqrt(2)],
  ['1/3', halfSqrt(3)],
  ['1/2', ONE],
  ['2/3', halfSqrt(3)],
  ['3/4', halfSqrt(2)],
  ['5/6', num(HALF)],
  ['1/1', ZERO],
  ['7/6', num(new Rational(-1n, 2n))],
  ['5/4', neg(halfSqrt(2))],
  ['4/3', neg(halfSqrt(3))],
  ['3/2', NEG_ONE],
  ['5/3', neg(halfSqrt(3))],
  ['7/4', neg(halfSqrt(2))],
  ['11/6', num(new Rational(-1n, 2n))],
]);

const SQRT2_OVER_2 = halfSqrt(2);
const SQRT3_OVER_2 = halfSqrt(3);
const SQRT3_OVER_3 = mul(num(ONE_THIRD), sqrtTerm(3));

function rationalKey(r) {
  return `${r.n}/${r.d}`;
}

function modTwo(c) {
  const mod = c.d * 2n;
  let rem = c.n % mod;
  if (rem < 0n) rem += mod;
  return new Rational(rem, c.d);
}

function asPiMultiple(arg) {
  if (arg.type === 'num' && arg.value.isZero()) return RATIONAL_ZERO;
  if (arg.type === 'sym' && arg.name === 'pi') return RATIONAL_ONE;
  if (arg.type === 'mul' && arg.factors.length === 2
      && arg.factors[0].type === 'num' && arg.factors[1].type === 'sym' && arg.factors[1].name === 'pi') {
    return arg.factors[0].value;
  }
  return null;
}

function piMultiple(c) {
  const v = Rational.of(c);
  if (v.isZero()) return ZERO;
  return mul(num(v), sym('pi'));
}

function sinSpecial(c) {
  const r = modTwo(c);
  const val = SIN_TABLE.get(rationalKey(r));
  return val === undefined ? null : val;
}

function cosSpecial(c) {
  return sinSpecial(c.add(HALF));
}

function tanSpecial(c) {
  const s = sinSpecial(c);
  const co = cosSpecial(c);
  if (s === null || co === null) return null;
  if (co.type === 'num' && co.value.isZero()) return null;
  if (s.type === 'num' && s.value.isZero()) return ZERO;
  return div(s, co);
}

// ---------------------------------------------------------------------------
// Rewrite rules
// ---------------------------------------------------------------------------

function exactLog(x, b) {
  if (x.isZero() || x.isNegative() || b.isZero() || b.isNegative() || b.isOne()) return null;
  if (x.isOne()) return RATIONAL_ZERO;
  let current = RATIONAL_ONE;
  for (let k = 0; k <= 200; k += 1) {
    if (current.equals(x)) return new Rational(BigInt(k));
    current = current.mul(b);
    if (b.compare(1) > 0 && current.compare(x) > 0) break;
  }
  current = RATIONAL_ONE;
  for (let k = 1; k <= 200; k += 1) {
    current = current.div(b);
    if (current.equals(x)) return new Rational(-BigInt(k));
    if (b.compare(1) > 0 && current.compare(x) < 0) break;
  }
  return null;
}

function extractLogPower(arg) {
  if (arg.type === 'func' && arg.name === 'ln' && arg.args.length === 1) {
    return { base: arg.args[0], multiplier: ONE };
  }
  if (arg.type === 'mul') {
    const lnFactors = arg.factors.filter((f) => f.type === 'func' && f.name === 'ln' && f.args.length === 1);
    if (lnFactors.length === 1) {
      const rest = arg.factors.filter((f) => f !== lnFactors[0]);
      if (rest.length > 0) {
        return { base: lnFactors[0].args[0], multiplier: mul(...rest) };
      }
    }
  }
  return null;
}

function rewriteFunction(e) {
  const name = e.name;
  const args = e.args;
  const a0 = args[0];

  if (name === 'sqrt' && args.length === 1) return pow(a0, num(HALF));
  if (name === 'cbrt' && args.length === 1) return pow(a0, num(ONE_THIRD));
  if (name === 'log10' && args.length === 1) return func('log', a0, num(10));
  if (name === 'log2' && args.length === 1) return func('log', a0, num(2));

  if (name === 'abs' && args.length === 1) {
    if (a0.type === 'num') return num(a0.value.abs());
    const { negative, abs } = splitSignExpr(a0);
    if (negative) return func('abs', abs);
    return e;
  }

  if (name === 'sign' && args.length === 1 && a0.type === 'num') {
    return num(a0.value.sign());
  }

  if (name === 'floor' && args.length === 1 && a0.type === 'num') {
    return num(floorRational(a0.value));
  }
  if (name === 'ceil' && args.length === 1 && a0.type === 'num') {
    return num(ceilRational(a0.value));
  }
  if (name === 'round' && args.length === 1 && a0.type === 'num') {
    return num(roundRational(a0.value));
  }

  if (name === 'factorial' && args.length === 1 && a0.type === 'num') {
    if (a0.value.isInteger()) return num(factorialBig(a0.value.n));
    return e;
  }

  if ((name === 'gcd' || name === 'lcm') && args.length >= 1 && args.every((a) => a.type === 'num' && a.value.isInteger())) {
    const ints = args.map((a) => a.value.n);
    if (name === 'gcd') {
      let g = ints[0] < 0n ? -ints[0] : ints[0];
      for (let i = 1; i < ints.length; i += 1) {
        let b = ints[i] < 0n ? -ints[i] : ints[i];
        let x = g;
        while (b) {
          [x, b] = [b, x % b];
        }
        g = x;
      }
      return num(g);
    }
    let l = 1n;
    for (const v0 of ints) {
      const v = v0 < 0n ? -v0 : v0;
      if (v === 0n) return ZERO;
      let x = l;
      let y = v;
      while (y) {
        [x, y] = [y, x % y];
      }
      l = (l / x) * v;
    }
    return num(l);
  }

  if ((name === 'min' || name === 'max') && args.length >= 1 && args.every((a) => a.type === 'num')) {
    let best = a0.value;
    for (let i = 1; i < args.length; i += 1) {
      const v = args[i].value;
      if (name === 'min' ? v.compare(best) < 0 : v.compare(best) > 0) best = v;
    }
    return num(best);
  }

  if ((name === 'nCr' || name === 'nPr') && args.length === 2 && args[0].type === 'num' && args[1].type === 'num'
      && args[0].value.isInteger() && args[1].value.isInteger()) {
    const n = args[0].value.n;
    const k = args[1].value.n;
    if (n >= 0n && k >= 0n) {
      return num(name === 'nCr' ? binomialBig(n, k) : permutationBig(n, k));
    }
    return e;
  }

  if (name === 'ln' && args.length === 1) {
    if (a0.type === 'num' && a0.value.isOne()) return ZERO;
    if (a0.type === 'sym' && a0.name === 'e') return ONE;
    if (a0.type === 'func' && a0.name === 'exp' && a0.args.length === 1) return a0.args[0];
    if (a0.type === 'pow' && a0.base.type === 'sym' && a0.base.name === 'e') return a0.exp;
    return e;
  }

  if (name === 'exp' && args.length === 1) {
    if (a0.type === 'num' && a0.value.isZero()) return ONE;
    if (a0.type === 'func' && a0.name === 'ln' && a0.args.length === 1) return a0.args[0];
    if (a0.type === 'func' && a0.name === 'log' && a0.args.length === 2
        && a0.args[1].type === 'sym' && a0.args[1].name === 'e') {
      return a0.args[0];
    }
    const logPower = extractLogPower(a0);
    if (logPower) return pow(logPower.base, logPower.multiplier);
    return e;
  }

  if (name === 'log') {
    if (args.length === 1) return rewriteFunction(func('ln', a0));
    if (args.length === 2) {
      const [x, b] = args;
      if (b.type === 'sym' && b.name === 'e') return rewriteFunction(func('ln', x));
      if (x.type === 'num' && x.value.isOne()) return ZERO;
      if (exprEquals(x, b)) return ONE;
      if (x.type === 'pow' && exprEquals(x.base, b)) return x.exp;
      if (x.type === 'num' && b.type === 'num') {
        const k = exactLog(x.value, b.value);
        if (k !== null) return num(k);
      }
      return e;
    }
    return e;
  }

  if ((name === 'sin' || name === 'cos' || name === 'tan' || name === 'cot' || name === 'sec' || name === 'csc')
      && args.length === 1) {
    // Inverse compositions.
    if (a0.type === 'func' && a0.args.length === 1) {
      const inner = a0.args[0];
      if (name === 'sin' && a0.name === 'asin') return inner;
      if (name === 'cos' && a0.name === 'acos') return inner;
      if (name === 'tan' && a0.name === 'atan') return inner;
    }
    if (name === 'sin' || name === 'cos' || name === 'tan') {
      const mult = asPiMultiple(a0);
      if (mult !== null) {
        const value = name === 'sin' ? sinSpecial(mult) : name === 'cos' ? cosSpecial(mult) : tanSpecial(mult);
        if (value !== null) return value;
      }
    } else {
      const mult = asPiMultiple(a0);
      if (mult !== null) {
        const s = sinSpecial(mult);
        const co = cosSpecial(mult);
        if (s !== null && co !== null) {
          if (name === 'cot') {
            if (s.type === 'num' && s.value.isZero()) return e;
            return div(co, s);
          }
          if (name === 'sec') return div(ONE, co);
          if (name === 'csc') return div(ONE, s);
        }
      }
    }
    const { negative, abs } = splitSignExpr(a0);
    if (negative) {
      if (name === 'cos' || name === 'sec') return func(name, abs);
      return neg(func(name, abs));
    }
    return e;
  }

  if ((name === 'sinh' || name === 'cosh' || name === 'tanh') && args.length === 1) {
    if (a0.type === 'num' && a0.value.isZero()) {
      return name === 'cosh' ? ONE : ZERO;
    }
    const { negative, abs } = splitSignExpr(a0);
    if (negative) {
      if (name === 'cosh') return func(name, abs);
      return neg(func(name, abs));
    }
    return e;
  }

  if ((name === 'asin' || name === 'acos' || name === 'atan') && args.length === 1) {
    const { negative, abs } = splitSignExpr(a0);
    if (negative) {
      if (name === 'acos') return sub(piMultiple(RATIONAL_ONE), func('acos', abs));
      return neg(func(name, abs));
    }
    if (name === 'asin' || name === 'atan') {
      const key = a0.type === 'num' ? rationalKey(a0.value) : null;
      const simple = new Map([
        ['0/1', ZERO],
        ['1/1', name === 'asin' ? piMultiple(HALF) : piMultiple(new Rational(1n, 4n))],
        ['1/2', name === 'asin' ? piMultiple(new Rational(1n, 6n)) : null],
      ]);
      if (key !== null && simple.has(key) && simple.get(key) !== null) return simple.get(key);
      if (name === 'asin') {
        if (exprEquals(a0, SQRT2_OVER_2)) return piMultiple(new Rational(1n, 4n));
        if (exprEquals(a0, SQRT3_OVER_2)) return piMultiple(new Rational(1n, 3n));
      } else if (name === 'atan') {
        if (exprEquals(a0, SQRT3_OVER_3)) return piMultiple(new Rational(1n, 6n));
        if (exprEquals(a0, sqrtTerm(3))) return piMultiple(ONE_THIRD);
      }
      return e;
    }
    if (name === 'acos') {
      const key = a0.type === 'num' ? rationalKey(a0.value) : null;
      if (key === '0/1') return piMultiple(HALF);
      if (key === '1/1') return ZERO;
      if (key === '1/2') return piMultiple(ONE_THIRD);
      if (exprEquals(a0, SQRT2_OVER_2)) return piMultiple(new Rational(1n, 4n));
      if (exprEquals(a0, SQRT3_OVER_2)) return piMultiple(new Rational(1n, 6n));
      return e;
    }
  }

  return e;
}

function rewriteTrigPythagorean(e) {
  if (e.type !== 'add') return e;
  const entries = e.terms.map((term) => {
    const { coeff, rest } = splitCoeff(term);
    let kind = null;
    let argKey = null;
    let arg = null;
    if (rest && rest.type === 'pow' && rest.exp.type === 'num' && rest.exp.value.equals(new Rational(2n))
        && rest.base.type === 'func' && rest.base.args.length === 1
        && (rest.base.name === 'sin' || rest.base.name === 'cos')) {
      kind = rest.base.name;
      arg = rest.base.args[0];
      argKey = exprKey(arg);
    }
    return { term, coeff, rest, kind, argKey, arg };
  });
  const byArg = new Map();
  for (let i = 0; i < entries.length; i += 1) {
    const entry = entries[i];
    if (!entry.kind) continue;
    let group = byArg.get(entry.argKey);
    if (!group) {
      group = { sin: [], cos: [] };
      byArg.set(entry.argKey, group);
    }
    group[entry.kind].push(i);
  }
  let changed = false;
  const additions = [];
  for (const group of byArg.values()) {
    if (group.sin.length !== 1 || group.cos.length !== 1) continue;
    const iSin = group.sin[0];
    const iCos = group.cos[0];
    const eSin = entries[iSin];
    const eCos = entries[iCos];
    if (!eSin || !eCos) continue;
    if (eSin.coeff.sign() !== eCos.coeff.sign()) continue;
    const sign = eSin.coeff.sign();
    let m;
    if (sign > 0) m = eSin.coeff.compare(eCos.coeff) <= 0 ? eSin.coeff : eCos.coeff;
    else m = eSin.coeff.compare(eCos.coeff) >= 0 ? eSin.coeff : eCos.coeff;
    if (m.isZero()) continue;
    eSin.coeff = eSin.coeff.sub(m);
    eCos.coeff = eCos.coeff.sub(m);
    if (eSin.coeff.isZero()) entries[iSin] = null;
    if (eCos.coeff.isZero()) entries[iCos] = null;
    additions.push(num(m));
    changed = true;
  }
  if (!changed) return e;
  const newTerms = [];
  for (const entry of entries) {
    if (!entry) continue;
    if (entry.coeff.isZero()) continue;
    if (entry.rest === null) newTerms.push(num(entry.coeff));
    else if (entry.coeff.isOne()) newTerms.push(entry.rest);
    else if (entry.rest.type === 'mul') newTerms.push(mul(num(entry.coeff), ...entry.rest.factors));
    else newTerms.push(mul(num(entry.coeff), entry.rest));
  }
  newTerms.push(...additions);
  return add(...newTerms);
}

function rewriteMul(e) {
  const expArgs = [];
  const others = [];
  for (const f of e.factors) {
    if (f.type === 'func' && f.name === 'exp' && f.args.length === 1) expArgs.push(f.args[0]);
    else others.push(f);
  }
  if (expArgs.length >= 2) {
    return mul(...others, func('exp', add(...expArgs)));
  }
  return e;
}

function rewritePow(e) {
  const { base, exp } = e;
  if (base.type === 'sym' && base.name === 'e') {
    const logPower = extractLogPower(exp);
    if (logPower) return pow(logPower.base, logPower.multiplier);
  }
  if (base.type === 'sym' && base.name === 'i' && exp.type === 'num' && exp.value.isInteger()) {
    const mod = ((exp.value.n % 4n) + 4n) % 4n;
    if (mod === 0n) return ONE;
    if (mod === 1n) return sym('i');
    if (mod === 2n) return NEG_ONE;
    return neg(sym('i'));
  }
  if (base.type === 'num' && exp.type === 'num' && !exp.value.isInteger()) {
    if (base.value.isNegative() && exp.value.equals(HALF)) {
      const dec = radicalDecompose(base.value.neg(), exp.value);
      if (dec) {
        const radical = dec.radicand.isOne() ? ONE : pow(num(dec.radicand), num(HALF));
        return mul(sym('i'), num(dec.coeff), radical);
      }
    }
    const dec = radicalDecompose(base.value, exp.value);
    if (dec) {
      if (dec.radicand.isOne()) return num(dec.coeff);
      const rootExp = new Rational(1n, BigInt(dec.rootIndex));
      const leftover = pow(num(dec.radicand), num(rootExp));
      const result = mul(num(dec.coeff), leftover);
      if (exprKey(result) !== exprKey(e)) return result;
    }
    return e;
  }
  if (base.type === 'func' && base.name === 'exp' && base.args.length === 1
      && exp.type === 'num' && exp.value.isInteger()) {
    return func('exp', mul(base.args[0], exp));
  }
  return e;
}

function applyLocalRules(e) {
  switch (e.type) {
    case 'func':
      return rewriteFunction(e);
    case 'add':
      return rewriteTrigPythagorean(e);
    case 'mul':
      return rewriteMul(e);
    case 'pow':
      return rewritePow(e);
    default:
      return e;
  }
}

function rewriteOnce(expr) {
  let e;
  switch (expr.type) {
    case 'add':
      e = add(...expr.terms.map(rewriteOnce));
      break;
    case 'mul':
      e = mul(...expr.factors.map(rewriteOnce));
      break;
    case 'pow':
      e = pow(rewriteOnce(expr.base), rewriteOnce(expr.exp));
      break;
    case 'func':
      e = func(expr.name, ...expr.args.map(rewriteOnce));
      break;
    default:
      return expr;
  }
  return applyLocalRules(e);
}

export function rewriteAll(expr, maxIterations = 200) {
  let current = ensureExpr(expr);
  for (let i = 0; i < maxIterations; i += 1) {
    const next = rewriteOnce(current);
    if (exprKey(next) === exprKey(current)) return next;
    current = next;
  }
  return current;
}

// ---------------------------------------------------------------------------
// Expansion
// ---------------------------------------------------------------------------

function distributeProduct(a, b, maxTerms) {
  if (a.type === 'add' && b.type === 'add') {
    const terms = [];
    for (const ta of a.terms) {
      for (const tb of b.terms) {
        terms.push(mul(ta, tb));
        if (terms.length > maxTerms) throw new LimitError('Expansion produces too many terms');
      }
    }
    return add(...terms);
  }
  if (a.type === 'add') {
    const terms = a.terms.map((t) => mul(t, b));
    if (terms.length > maxTerms) throw new LimitError('Expansion produces too many terms');
    return add(...terms);
  }
  if (b.type === 'add') {
    const terms = b.terms.map((t) => mul(a, t));
    if (terms.length > maxTerms) throw new LimitError('Expansion produces too many terms');
    return add(...terms);
  }
  return mul(a, b);
}

function expandCore(expr, opts = {}) {
  const maxTerms = opts.maxTerms ?? 10000;
  const maxExponent = opts.maxExponent ?? 100;
  const expandRec = (e) => {
    switch (e.type) {
      case 'num':
      case 'sym':
        return e;
      case 'add':
        return add(...e.terms.map(expandRec));
      case 'mul': {
        const factors = e.factors.map(expandRec);
        const numeratorFactors = [];
        const denominatorFactors = [];
        for (const f of factors) {
          if (f.type === 'pow' && f.exp.type === 'num' && f.exp.value.isNegative()) {
            denominatorFactors.push(f);
          } else {
            numeratorFactors.push(f);
          }
        }
        let product = ONE;
        for (const f of numeratorFactors) {
          product = distributeProduct(product, f, maxTerms);
        }
        if (denominatorFactors.length === 0) return product;
        return mul(product, ...denominatorFactors);
      }
      case 'pow': {
        const base = expandRec(e.base);
        const exp = expandRec(e.exp);
        if (exp.type === 'num' && exp.value.isInteger() && exp.value.isPositive()) {
          const n = exp.value.n;
          if (n > BigInt(maxExponent)) throw new LimitError(`Exponent ${n} is too large to expand`);
          if (base.type === 'add') {
            let product = ONE;
            for (let i = 0n; i < n; i += 1n) {
              product = distributeProduct(product, base, maxTerms);
            }
            return product;
          }
        }
        return pow(base, exp);
      }
      case 'func':
        return func(e.name, ...e.args.map(expandRec));
      default:
        return e;
    }
  };
  return expandRec(expr);
}

export function expand(input, opts = {}) {
  const e = ensureExpr(input);
  return rewriteAll(expandCore(e, opts));
}

// ---------------------------------------------------------------------------
// Gaussian rational evaluation (complex arithmetic with i)
// ---------------------------------------------------------------------------

function gaussianAdd(a, b) {
  return { re: a.re.add(b.re), im: a.im.add(b.im) };
}

function gaussianMul(a, b) {
  return {
    re: a.re.mul(b.re).sub(a.im.mul(b.im)),
    im: a.re.mul(b.im).add(a.im.mul(b.re)),
  };
}

function gaussianDiv(a, b) {
  const norm = b.re.mul(b.re).add(b.im.mul(b.im));
  if (norm.isZero()) return null;
  return {
    re: a.re.mul(b.re).add(a.im.mul(b.im)).div(norm),
    im: a.im.mul(b.re).sub(a.re.mul(b.im)).div(norm),
  };
}

function gaussianOf(node) {
  switch (node.type) {
    case 'num':
      return { re: node.value, im: RATIONAL_ZERO };
    case 'sym':
      if (node.name === 'i') return { re: RATIONAL_ZERO, im: RATIONAL_ONE };
      return null;
    case 'add': {
      let acc = { re: RATIONAL_ZERO, im: RATIONAL_ZERO };
      for (const term of node.terms) {
        const value = gaussianOf(term);
        if (!value) return null;
        acc = gaussianAdd(acc, value);
      }
      return acc;
    }
    case 'mul': {
      let acc = { re: RATIONAL_ONE, im: RATIONAL_ZERO };
      for (const factor of node.factors) {
        const value = gaussianOf(factor);
        if (!value) return null;
        acc = gaussianMul(acc, value);
      }
      return acc;
    }
    case 'pow': {
      if (node.exp.type !== 'num' || !node.exp.value.isInteger()) return null;
      const base = gaussianOf(node.base);
      if (!base) return null;
      let exp = node.exp.value.n;
      let invert = false;
      if (exp < 0n) {
        exp = -exp;
        invert = true;
      }
      let result = { re: RATIONAL_ONE, im: RATIONAL_ZERO };
      let b = base;
      let e = exp;
      while (e > 0n) {
        if (e & 1n) result = gaussianMul(result, b);
        e >>= 1n;
        if (e) b = gaussianMul(b, b);
      }
      if (invert) return gaussianDiv({ re: RATIONAL_ONE, im: RATIONAL_ZERO }, result);
      return result;
    }
    default:
      return null;
  }
}

function gaussianToExpr(value) {
  const real = num(value.re);
  const imag = mul(num(value.im), sym('i'));
  if (value.im.isZero()) return real;
  if (value.re.isZero()) return imag;
  return add(real, imag);
}

// ---------------------------------------------------------------------------
// Rationalising a single square-root denominator in Q(sqrt(n))
// ---------------------------------------------------------------------------

function reduceModuloSquare(coeffs, n) {
  const c = coeffs.map((x) => x);
  while (c.length < 2) c.push(RATIONAL_ZERO);
  for (let i = c.length - 1; i >= 2; i -= 1) {
    const coeff = c[i];
    if (!coeff.isZero()) c[i - 2] = c[i - 2].add(coeff.mul(n));
    c[i] = RATIONAL_ZERO;
  }
  return [c[0] || RATIONAL_ZERO, c[1] || RATIONAL_ZERO];
}

function radicalDenominatorCandidate(expr) {
  let rat;
  try {
    rat = exprToRational(expr);
  } catch {
    return null;
  }
  const keys = new Set([...rat.num.atoms.keys(), ...rat.den.atoms.keys()]);
  if (keys.size !== 1) return null;
  const atom = rat.num.atoms.values().next().value || rat.den.atoms.values().next().value;
  if (!atom || atom.type !== 'pow' || atom.exp.type !== 'num' || !atom.exp.value.equals(HALF)) return null;
  if (!atom.base || atom.base.type !== 'num' || !atom.base.value.isInteger() || !atom.base.value.isPositive()) return null;
  const n = atom.base.value;
  if (irootExact(n.n, 2n) !== null) return null;
  if (rat.den.isConstant()) return null;
  const numDense = denseFromPoly(rat.num).coeffs;
  const denDense = denseFromPoly(rat.den).coeffs;
  const [A, B] = reduceModuloSquare(numDense, n);
  const [C, D] = reduceModuloSquare(denDense, n);
  const norm = C.mul(C).sub(D.mul(D).mul(n));
  if (norm.isZero()) return null;
  const real = A.mul(C).sub(B.mul(D).mul(n)).div(norm);
  const imag = B.mul(C).sub(A.mul(D)).div(norm);
  return add(num(real), mul(num(imag), atom));
}

// ---------------------------------------------------------------------------
// Complexity scoring and simplification
// ---------------------------------------------------------------------------

export function complexity(expr) {
  return nodeCount(expr);
}

export function simplify(input, opts = {}) {
  const original = ensureExpr(input);
  const structural = rewriteAll(original);
  let expandedCandidate = null;
  let rationalCandidate = null;
  let gaussianCandidate = null;
  let radicalCandidate = null;

  try {
    expandedCandidate = rewriteAll(expandCore(structural, opts));
  } catch (err) {
    if (!(err instanceof LimitError)) throw err;
  }
  try {
    const rat = exprToRational(structural);
    const cancelled = cancelRational(rat);
    rationalCandidate = rewriteAll(rationalToExpr(cancelled));
  } catch (err) {
    if (!(err instanceof LimitError)) throw err;
  }
  try {
    const g = gaussianOf(structural);
    if (g) gaussianCandidate = rewriteAll(gaussianToExpr(g));
  } catch {
    gaussianCandidate = null;
  }
  try {
    const r = radicalDenominatorCandidate(structural);
    if (r) radicalCandidate = rewriteAll(r);
  } catch {
    radicalCandidate = null;
  }

  const candidates = [structural];
  if (expandedCandidate) candidates.push(expandedCandidate);
  if (rationalCandidate) candidates.push(rationalCandidate);
  if (gaussianCandidate) candidates.push(gaussianCandidate);
  if (radicalCandidate) candidates.push(radicalCandidate);

  let best = candidates[0];
  let bestScore = complexity(best);
  for (const candidate of candidates.slice(1)) {
    const score = complexity(candidate);
    if (score < bestScore || (score === bestScore && exprKey(candidate) < exprKey(best))) {
      best = candidate;
      bestScore = score;
    }
  }

  const hadDivision = containsNegativePower(original) || containsNegativePower(structural);
  if (hadDivision && rationalCandidate) {
    if (gaussianCandidate && complexity(gaussianCandidate) <= complexity(rationalCandidate)) {
      return gaussianCandidate;
    }
    if (radicalCandidate && complexity(radicalCandidate) <= complexity(rationalCandidate)) {
      return radicalCandidate;
    }
    const rScore = complexity(rationalCandidate);
    if (rScore <= complexity(structural) * 3 + 12) return rationalCandidate;
  }
  return best;
}

export function cancel(input) {
  const e = ensureExpr(input);
  return rewriteAll(rationalToExpr(cancelRational(exprToRational(e))));
}

export function combine(input) {
  const e = ensureExpr(input);
  return rewriteAll(rationalToExpr(cancelRational(exprToRational(e))));
}

// ---------------------------------------------------------------------------
// Factoring
// ---------------------------------------------------------------------------

export function factor(input) {
  const e = ensureExpr(input);
  const rat = exprToRational(e);
  const numExpr = factorPolyToExpr(rat.num);
  const denExpr = factorPolyToExpr(rat.den);
  const result = div(numExpr, denExpr);
  return rewriteAll(result);
}

// ---------------------------------------------------------------------------
// Partial fractions
// ---------------------------------------------------------------------------

function uInverseMod(a, modulus) {
  if (uDeg(modulus) < 1) throw new CasError('Modulus must be non-constant', 'internal_error');
  const [g, s] = uEgcd(a, modulus);
  if (uDeg(g) !== 0) throw new CasError('Partial fraction factors are not coprime', 'internal_error');
  const inv = g.length ? g[0].inv() : null;
  if (inv === null) throw new CasError('Modular inverse does not exist', 'internal_error');
  return uScale(s, inv);
}

function buildPartialFractionData(input, opts = {}) {
  const e = ensureExpr(input);
  const rat = exprToRational(e);
  const atomKeys = new Set([...rat.num.atoms.keys(), ...rat.den.atoms.keys()]);
  if (atomKeys.size === 0) {
    return {
      variable: null,
      polynomial: rationalToExpr(cancelRational(rat)),
      terms: [],
      expression: rationalToExpr(cancelRational(rat)),
    };
  }
  if (atomKeys.size > 1) {
    throw new CasError('Partial fractions require a rational function of a single variable', 'multivariate');
  }
  const atom = rat.num.atoms.values().next().value || rat.den.atoms.values().next().value;
  if (opts.variable && atom.type === 'sym' && atom.name !== opts.variable) {
    throw new CasError(`Expression is not a rational function of ${opts.variable}`, 'multivariate');
  }
  const numDense = denseFromPoly(rat.num).coeffs;
  const denDense = denseFromPoly(rat.den).coeffs;
  if (denDense.length === 0) throw new DivisionByZeroError('Division by zero polynomial');

  const [quotient, remainder] = uDivMod(numDense, denDense);
  const polynomialExpr = quotient.length
    ? polyToExpr(univariateToPoly(quotient, atom))
    : ZERO;
  if (remainder.length === 0) {
    return { variable: atom, polynomial: polynomialExpr, terms: [], expression: polynomialExpr };
  }

  const factored = factorUnivariateDense(denDense);
  const factors = factored.factors;
  const scalar = factored.scalar; // denDense = scalar * product(factor^mult)
  let Q = [RATIONAL_ONE];
  for (const f of factors) Q = uMul(Q, uPow(f.poly, f.mult));
  // P = remainder / scalar, and remainder/den = P / Q.
  const P = uScale(remainder, scalar.inv());

  const rawTerms = [];
  for (const factor of factors) {
    const fPoly = factor.poly;
    const m = factor.mult;
    const Qi = uPow(fPoly, m);
    const [Mi, remExact] = uDivMod(Q, Qi);
    if (remExact.length !== 0) throw new CasError('Internal error building partial fractions', 'internal_error');
    const Si = uInverseMod(Mi, Qi);
    const Ti = uDivMod(uMul(P, Si), Qi)[1];
    let rem = Ti;
    const cj = [];
    for (let j = 0; j < m; j += 1) {
      const [qj, rj] = uDivMod(rem, fPoly);
      cj.push(rj);
      rem = qj;
    }
    if (rem.length !== 0) throw new CasError('Internal error expanding partial fraction numerator', 'internal_error');
    for (let j = 0; j < m; j += 1) {
      const coeffs = uTrim(cj[j]);
      if (coeffs.length === 0) continue;
      const power = m - j;
      const numeratorExpr = polyToExpr(univariateToPoly(coeffs, atom));
      const factorExpr = polyToExpr(univariateToPoly(fPoly, atom));
      const denominatorExpr = power === 1 ? factorExpr : pow(factorExpr, num(power));
      const termExpr = div(numeratorExpr, denominatorExpr);
      rawTerms.push({
        numerator: numeratorExpr,
        numeratorCoeffs: coeffs,
        denominator: factorExpr,
        denominatorCoeffs: uTrim(fPoly),
        power,
        expression: termExpr,
      });
    }
  }
  const termExprs = rawTerms.map((t) => t.expression);
  const expression = add(polynomialExpr, ...termExprs);
  return { variable: atom, polynomial: polynomialExpr, terms: rawTerms, expression };
}

/** Structured partial fraction decomposition. */
export function partialFractionTerms(input, opts = {}) {
  const data = buildPartialFractionData(input, opts);
  return {
    variable: data.variable,
    polynomial: data.polynomial,
    terms: data.terms.map((t) => ({
      numerator: t.numerator,
      denominator: t.denominator,
      power: t.power,
      expression: t.expression,
    })),
    expression: data.expression,
  };
}

/** Partial fraction decomposition as a canonical expression. */
export function partialFractions(input, opts = {}) {
  return buildPartialFractionData(input, opts).expression;
}

// ---------------------------------------------------------------------------
// Substitution
// ---------------------------------------------------------------------------

function envValueToExpr(value) {
  if (isExpr(value)) return value;
  if (value instanceof Rational || typeof value === 'number' || typeof value === 'bigint') return num(value);
  if (typeof value === 'string') return parse(value);
  throw new CasError(`Invalid substitution value for ${typeof value}`, 'type_error');
}

export function substitute(input, env = {}, opts = {}) {
  const e = ensureExpr(input);
  const replacements = new Map();
  for (const [key, value] of Object.entries(env || {})) {
    replacements.set(String(key), envValueToExpr(value));
  }
  const replace = (node) => {
    switch (node.type) {
      case 'sym':
        return replacements.has(node.name) ? replacements.get(node.name) : node;
      case 'add':
        return add(...node.terms.map(replace));
      case 'mul':
        return mul(...node.factors.map(replace));
      case 'pow':
        return pow(replace(node.base), replace(node.exp));
      case 'func':
        return func(node.name, ...node.args.map(replace));
      default:
        return node;
    }
  };
  const result = replace(e);
  if (opts.simplify === false) return result;
  return simplify(result, opts);
}

// ---------------------------------------------------------------------------
// Differentiation
// ---------------------------------------------------------------------------

function dependsOn(expr, name) {
  return freeSymbols(expr).has(name);
}

export function differentiate(input, variable = 'x') {
  const e = ensureExpr(input);
  const varName = isExpr(variable) ? variable.name : String(variable);
  if (!varName) throw new CasError('A differentiation variable is required', 'invalid_arguments');

  const diff = (node) => {
    switch (node.type) {
      case 'num':
        return ZERO;
      case 'sym':
        return node.name === varName ? ONE : ZERO;
      case 'add':
        return add(...node.terms.map(diff));
      case 'mul': {
        const factors = node.factors;
        const terms = [];
        for (let i = 0; i < factors.length; i += 1) {
          const d = diff(factors[i]);
          if (d.type === 'num' && d.value.isZero()) continue;
          const others = factors.filter((_, j) => j !== i);
          terms.push(mul(d, ...others));
        }
        return terms.length === 0 ? ZERO : add(...terms);
      }
      case 'pow': {
        const { base, exp } = node;
        const baseHasVar = dependsOn(base, varName);
        const expHasVar = dependsOn(exp, varName);
        if (!baseHasVar && !expHasVar) return ZERO;
        if (!expHasVar) {
          return mul(exp, pow(base, sub(exp, ONE)), diff(base));
        }
        if (!baseHasVar) {
          return mul(node, func('ln', base), diff(exp));
        }
        if (base.type === 'sym' && base.name === 'e') {
          return mul(node, diff(exp));
        }
        if (base.type === 'func' && base.name === 'exp' && base.args.length === 1) {
          // (exp(u))^v = exp(u*v)
          const rewritten = func('exp', mul(base.args[0], exp));
          return diff(rewritten);
        }
        // General power rule: u^v * (v' ln u + v u'/u)
        const term1 = mul(diff(exp), func('ln', base));
        const term2 = mul(exp, diff(base), pow(base, NEG_ONE));
        return mul(node, add(term1, term2));
      }
      case 'func': {
        const name = node.name;
        const args = node.args;
        if (name === 'log' && args.length === 2) {
          const [u, base] = args;
          if (dependsOn(base, varName)) {
            throw new CasError('Cannot differentiate log with a variable base yet', 'unsupported');
          }
          const du = diff(u);
          if (du.type === 'num' && du.value.isZero()) return ZERO;
          return div(div(du, u), func('ln', base));
        }
        if (name === 'log' && args.length === 1) {
          const du = diff(args[0]);
          if (du.type === 'num' && du.value.isZero()) return ZERO;
          return div(du, args[0]);
        }
        if (args.length !== 1) throw new CasError(`Cannot differentiate ${name} with ${args.length} arguments`, 'unsupported');
        const u = args[0];
        const du = diff(u);
        if (du.type === 'num' && du.value.isZero()) return ZERO;
        switch (name) {
          case 'sin': return mul(func('cos', u), du);
          case 'cos': return neg(mul(func('sin', u), du));
          case 'tan': return mul(du, pow(func('cos', u), num(-2)));
          case 'cot': return neg(mul(du, pow(func('sin', u), num(-2))));
          case 'sec': return mul(func('sec', u), func('tan', u), du);
          case 'csc': return neg(mul(func('csc', u), func('cot', u), du));
          case 'asin': return mul(du, pow(sub(ONE, pow(u, num(2))), num(new Rational(-1n, 2n))));
          case 'acos': return neg(mul(du, pow(sub(ONE, pow(u, num(2))), num(new Rational(-1n, 2n)))));
          case 'atan': return div(du, add(ONE, pow(u, num(2))));
          case 'sinh': return mul(func('cosh', u), du);
          case 'cosh': return mul(func('sinh', u), du);
          case 'tanh': return div(du, pow(func('cosh', u), num(2)));
          case 'ln': return div(du, u);
          case 'exp': return mul(func('exp', u), du);
          case 'abs': return mul(func('sign', u), du);
          default:
            throw new CasError(`Cannot differentiate function '${name}'`, 'unsupported');
        }
      }
      default:
        throw new CasError(`Cannot differentiate node type ${node.type}`, 'unsupported');
    }
  };

  return simplify(diff(e));
}

// ---------------------------------------------------------------------------
// Exact and numeric evaluation
// ---------------------------------------------------------------------------

function evalExactNode(node, env) {
  switch (node.type) {
    case 'num':
      return node.value;
    case 'sym': {
      if (env.has(node.name)) {
        const v = env.get(node.name);
        if (v instanceof Rational) return v;
        if (typeof v === 'number' || typeof v === 'bigint' || typeof v === 'string') return Rational.of(v);
        if (isExpr(v) && v.type === 'num') return v.value;
        throw new CasError(`Substitution for '${node.name}' is not an exact rational`, 'not_exact');
      }
      throw new CasError(`Unknown variable '${node.name}'`, 'unknown_variable');
    }
    case 'add': {
      let acc = RATIONAL_ZERO;
      for (const t of node.terms) acc = acc.add(evalExactNode(t, env));
      return acc;
    }
    case 'mul': {
      let acc = RATIONAL_ONE;
      for (const f of node.factors) acc = acc.mul(evalExactNode(f, env));
      return acc;
    }
    case 'pow': {
      const base = evalExactNode(node.base, env);
      const exp = evalExactNode(node.exp, env);
      if (base.isZero() && exp.isNegative()) throw new DivisionByZeroError();
      const result = base.powRational(exp);
      if (result === null) throw new CasError('Power is not an exact rational', 'not_exact');
      return result;
    }
    case 'func': {
      const vals = node.args.map((a) => evalExactNode(a, env));
      const rebuilt = func(node.name, ...vals.map((v) => num(v)));
      const simplified = rewriteAll(rebuilt);
      if (simplified.type === 'num') return simplified.value;
      throw new CasError('Function value is not an exact rational', 'not_exact');
    }
    default:
      throw new CasError(`Cannot evaluate node type ${node.type}`, 'internal_error');
  }
}

/** Exact rational evaluation; throws CasError when the value is not rational. */
export function evaluate(input, env = {}) {
  const e = ensureExpr(input);
  const map = new Map();
  for (const [k, v] of Object.entries(env || {})) map.set(String(k), v);
  try {
    return evalExactNode(e, map);
  } catch (err) {
    if (!(err instanceof CasError)) throw err;
    let simplified;
    try {
      simplified = simplify(substitute(e, env, { simplify: false }));
    } catch {
      throw err;
    }
    if (simplified.type === 'num') return simplified.value;
    if (err.code === 'unknown_variable') {
      const remaining = [...freeSymbols(simplified)].filter((name) => name !== 'pi' && name !== 'e');
      if (remaining.length > 0) {
        throw new CasError(`Unknown variable '${remaining[0]}'`, 'unknown_variable');
      }
    }
    throw new CasError('Expression is not an exact rational', 'not_exact');
  }
}

const FLOAT_FUNCTIONS = {
  sin: Math.sin,
  cos: Math.cos,
  tan: Math.tan,
  cot: (x) => 1 / Math.tan(x),
  sec: (x) => 1 / Math.cos(x),
  csc: (x) => 1 / Math.sin(x),
  asin: Math.asin,
  acos: Math.acos,
  atan: Math.atan,
  asinh: Math.asinh,
  acosh: Math.acosh,
  atanh: Math.atanh,
  sinh: Math.sinh,
  cosh: Math.cosh,
  tanh: Math.tanh,
  coth: (x) => 1 / Math.tanh(x),
  sech: (x) => 1 / Math.cosh(x),
  csch: (x) => 1 / Math.sinh(x),
  ln: Math.log,
  log: Math.log,
  log10: Math.log10,
  log2: Math.log2,
  exp: Math.exp,
  sqrt: Math.sqrt,
  cbrt: Math.cbrt,
  abs: Math.abs,
  sign: Math.sign,
  floor: Math.floor,
  ceil: Math.ceil,
  round: Math.round,
};

/** Floating-point evaluation (radians) for plotting and numeric checks. */
export function evaluateNumeric(input, env = {}) {
  const e = ensureExpr(input);
  const map = new Map();
  for (const [k, v] of Object.entries(env || {})) {
    if (v instanceof Rational) map.set(String(k), v.toNumber());
    else if (typeof v === 'number') map.set(String(k), v);
    else if (typeof v === 'bigint') map.set(String(k), Number(v));
    else if (typeof v === 'string') {
      try {
        map.set(String(k), Rational.parse(v).toNumber());
      } catch {
        map.set(String(k), Number(v));
      }
    } else map.set(String(k), Number(v));
  }
  const evalNode = (node) => {
    switch (node.type) {
      case 'num':
        return node.value.toNumber();
      case 'sym':
        if (node.name === 'pi') return Math.PI;
        if (node.name === 'e') return Math.E;
        if (map.has(node.name)) return map.get(node.name);
        throw new CasError(`Unknown variable '${node.name}'`, 'unknown_variable');
      case 'add':
        return node.terms.reduce((acc, t) => acc + evalNode(t), 0);
      case 'mul':
        return node.factors.reduce((acc, f) => acc * evalNode(f), 1);
      case 'pow': {
        const b = evalNode(node.base);
        const ex = evalNode(node.exp);
        return Math.pow(b, ex);
      }
      case 'func': {
        const name = node.name;
        if (name === 'log' && node.args.length === 2) {
          return Math.log(evalNode(node.args[0])) / Math.log(evalNode(node.args[1]));
        }
        if (name === 'factorial' && node.args.length === 1) {
          const n = evalNode(node.args[0]);
          if (!Number.isInteger(n) || n < 0) throw new CasError('Factorial needs a non-negative integer', 'domain_error');
          let acc = 1;
          for (let i = 2; i <= n; i += 1) acc *= i;
          return acc;
        }
        if (name === 'gcd' || name === 'lcm') {
          const nums = node.args.map((a) => Math.abs(Math.trunc(evalNode(a))));
          const gcd2 = (a, b) => {
            let x = a;
            let y = b;
            while (y) [x, y] = [y, x % y];
            return x;
          };
          if (name === 'gcd') return nums.reduce(gcd2);
          return nums.reduce((acc, v) => (acc === 0 || v === 0 ? 0 : (acc / gcd2(acc, v)) * v), 1);
        }
        if (name === 'nCr' || name === 'nPr') {
          const n = Math.trunc(evalNode(node.args[0]));
          const k = Math.trunc(evalNode(node.args[1]));
          if (k < 0 || k > n || n < 0) return 0;
          let acc = 1;
          for (let i = 0; i < k; i += 1) acc = (acc * (n - i)) / (i + 1);
          return name === 'nCr' ? Math.round(acc) : Math.round(acc * factorialFloat(k));
        }
        if (name === 'min' || name === 'max') {
          const vals = node.args.map(evalNode);
          return name === 'min' ? Math.min(...vals) : Math.max(...vals);
        }
        const fn = FLOAT_FUNCTIONS[name];
        if (!fn) throw new CasError(`Unknown numeric function '${name}'`, 'unsupported');
        return fn(...node.args.map(evalNode));
      }
      default:
        throw new CasError(`Cannot evaluate node type ${node.type}`, 'internal_error');
    }
  };
  return evalNode(e);
}

function factorialFloat(k) {
  let acc = 1;
  for (let i = 2; i <= k; i += 1) acc *= i;
  return acc;
}

// ---------------------------------------------------------------------------
// Equation helpers
// ---------------------------------------------------------------------------

export function simplifyEquation(input, opts = {}) {
  const { lhs, rhs } = parseEquation(input, opts);
  const l = simplify(lhs, opts);
  const r = simplify(rhs, opts);
  return {
    lhs: l,
    rhs: r,
    text: `${toText(l)} = ${toText(r)}`,
    latex: `${toLatex(l)} = ${toLatex(r)}`,
  };
}

export default {
  parse,
  parseEquation,
  simplify,
  expand,
  factor,
  cancel,
  combine,
  partialFractions,
  partialFractionTerms,
  substitute,
  differentiate,
  evaluate,
  evaluateNumeric,
  simplifyEquation,
  toLatex,
  toText,
  rewriteAll,
};
