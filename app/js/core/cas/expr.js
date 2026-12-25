/**
 * Canonical symbolic expression IR.
 *
 * Nodes are immutable plain objects:
 *   { type: 'num', value: Rational }
 *   { type: 'sym', name: string }
 *   { type: 'add', terms: Expr[] }
 *   { type: 'mul', factors: Expr[] }       // first factor is Num when the coefficient is not 1
 *   { type: 'pow', base: Expr, exp: Expr }
 *   { type: 'func', name: string, args: Expr[] }
 *
 * Sums and products are n-ary, flat, sorted deterministically, and combine
 * like terms and equal bases. All constructors return canonical nodes.
 */

import { CasError, DivisionByZeroError } from './errors.js';
import {
  Rational,
  Q,
  RATIONAL_ZERO,
  RATIONAL_ONE,
  RATIONAL_MINUS_ONE,
} from './rational.js';

const NODE_TYPES = new Set(['num', 'sym', 'add', 'mul', 'pow', 'func']);

export function isExpr(value) {
  return !!value && typeof value === 'object' && NODE_TYPES.has(value.type);
}

function freeze(node) {
  return Object.freeze(node);
}

function makeNumNode(value) {
  return freeze({ type: 'num', value });
}

export const ZERO = makeNumNode(RATIONAL_ZERO);
export const ONE = makeNumNode(RATIONAL_ONE);
export const NEG_ONE = makeNumNode(RATIONAL_MINUS_ONE);

export function num(value) {
  if (isExpr(value) && value.type === 'num') return value;
  const r = Rational.of(value);
  if (r.n === 0n) return ZERO;
  if (r.n === 1n && r.d === 1n) return ONE;
  if (r.n === -1n && r.d === 1n) return NEG_ONE;
  return makeNumNode(r);
}

const SYMBOL_CACHE = new Map();

export function sym(name) {
  const key = String(name);
  if (!key) throw new CasError('Empty symbol name', 'invalid_symbol');
  let node = SYMBOL_CACHE.get(key);
  if (!node) {
    node = freeze({ type: 'sym', name: key });
    SYMBOL_CACHE.set(key, node);
  }
  return node;
}

function makeRawMul(factors) {
  return freeze({ type: 'mul', factors: Object.freeze(factors.slice()) });
}

function makeRawAdd(terms) {
  return freeze({ type: 'add', terms: Object.freeze(terms.slice()) });
}

function makeRawPow(base, exp) {
  return freeze({ type: 'pow', base, exp });
}

export function toNode(value) {
  if (isExpr(value)) return value;
  if (value instanceof Rational || typeof value === 'bigint' || typeof value === 'number') return num(value);
  if (typeof value === 'string') return sym(value);
  throw new CasError(`Expected an expression or number, received ${typeof value}`, 'type_error');
}

// ---------------------------------------------------------------------------
// Structural keys and ordering
// ---------------------------------------------------------------------------

const keyCache = new WeakMap();

export function exprKey(expr) {
  const cached = keyCache.get(expr);
  if (cached !== undefined) return cached;
  let key;
  switch (expr.type) {
    case 'num':
      key = `N${expr.value.n}/${expr.value.d}`;
      break;
    case 'sym':
      key = `S${expr.name}`;
      break;
    case 'add':
      key = `+(${expr.terms.map(exprKey).join(',')})`;
      break;
    case 'mul':
      key = `*(${expr.factors.map(exprKey).join(',')})`;
      break;
    case 'pow':
      key = `^(${exprKey(expr.base)},${exprKey(expr.exp)})`;
      break;
    case 'func':
      key = `F${expr.name}(${expr.args.map(exprKey).join(',')})`;
      break;
    default:
      throw new CasError(`Unknown expression node type: ${expr.type}`, 'internal_error');
  }
  keyCache.set(expr, key);
  return key;
}

export function exprEquals(a, b) {
  return exprKey(a) === exprKey(b);
}

const degreeCache = new WeakMap();

export function exprDegree(expr) {
  const cached = degreeCache.get(expr);
  if (cached !== undefined) return cached;
  let d;
  switch (expr.type) {
    case 'num':
      d = 0;
      break;
    case 'sym':
      d = 1;
      break;
    case 'func':
      d = 1;
      break;
    case 'pow':
      if (expr.exp.type === 'num' && expr.exp.value.isInteger() && expr.exp.value.isPositive()) {
        d = exprDegree(expr.base) * Number(expr.exp.value.n);
      } else if (expr.exp.type === 'num' && expr.exp.value.isZero()) {
        d = 0;
      } else {
        d = 1;
      }
      break;
    case 'mul':
      d = expr.factors.reduce((sum, f) => sum + exprDegree(f), 0);
      break;
    case 'add':
      d = expr.terms.reduce((max, t) => Math.max(max, exprDegree(t)), 0);
      break;
    default:
      d = 0;
  }
  degreeCache.set(expr, d);
  return d;
}

const FACTOR_RANK = { sym: 0, pow: 1, func: 2, add: 3, mul: 4, num: 5 };

function compareStrings(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}

export function compareMulFactors(a, b) {
  const ra = FACTOR_RANK[a.type] ?? 9;
  const rb = FACTOR_RANK[b.type] ?? 9;
  if (ra !== rb) return ra - rb;
  return compareStrings(exprKey(a), exprKey(b));
}

function termMonomialSignature(expr) {
  // Returns a map from atom key to exponent for display ordering, or null
  // when the term is not monomial-like.
  if (expr.type === 'num') return new Map();
  if (expr.type === 'sym') return new Map([[exprKey(expr), 1]]);
  if (expr.type === 'pow' && expr.exp.type === 'num' && expr.exp.value.isInteger() && expr.exp.value.isPositive()) {
    const n = Number(expr.exp.value.n);
    return new Map([[exprKey(expr.base), n]]);
  }
  if (expr.type === 'mul') {
    const map = new Map();
    for (const f of expr.factors) {
      if (f.type === 'num') continue;
      if (f.type === 'sym') {
        const k = exprKey(f);
        map.set(k, (map.get(k) || 0) + 1);
      } else if (f.type === 'pow' && f.exp.type === 'num' && f.exp.value.isInteger() && f.exp.value.isPositive()) {
        const k = exprKey(f.base);
        map.set(k, (map.get(k) || 0) + Number(f.exp.value.n));
      } else {
        const k = exprKey(f);
        map.set(k, (map.get(k) || 0) + 1);
      }
    }
    return map;
  }
  return new Map([[exprKey(expr), 1]]);
}

function compareTermSignatures(a, b) {
  const mapA = termMonomialSignature(a);
  const mapB = termMonomialSignature(b);
  let degA = 0;
  for (const e of mapA.values()) degA += e;
  let degB = 0;
  for (const e of mapB.values()) degB += e;
  if (degA !== degB) return degB - degA;
  const keys = [...new Set([...mapA.keys(), ...mapB.keys()])].sort();
  for (const k of keys) {
    const ea = mapA.get(k) || 0;
    const eb = mapB.get(k) || 0;
    if (ea !== eb) return eb - ea;
  }
  return 0;
}

function isPureImaginaryTerm(expr) {
  if (expr.type === 'sym' && expr.name === 'i') return true;
  if (expr.type === 'mul') {
    const nonNum = expr.factors.filter((f) => f.type !== 'num');
    return nonNum.length === 1 && nonNum[0].type === 'sym' && nonNum[0].name === 'i';
  }
  return false;
}

export function compareAddTerms(a, b) {
  if (a.type === 'num' && b.type !== 'num') {
    return isPureImaginaryTerm(b) ? -1 : 1;
  }
  if (b.type === 'num' && a.type !== 'num') {
    return isPureImaginaryTerm(a) ? 1 : -1;
  }
  const sig = compareTermSignatures(a, b);
  if (sig !== 0) return sig;
  return compareStrings(exprKey(a), exprKey(b));
}

// ---------------------------------------------------------------------------
// Sums and products
// ---------------------------------------------------------------------------

function flattenInputs(inputs) {
  const out = [];
  const visit = (v) => {
    if (Array.isArray(v)) {
      for (const item of v) visit(item);
    } else {
      out.push(toNode(v));
    }
  };
  for (const input of inputs) visit(input);
  return out;
}

function splitCoeff(expr) {
  if (expr.type === 'num') return { coeff: expr.value, rest: null };
  if (expr.type === 'mul' && expr.factors[0].type === 'num') {
    const restFactors = expr.factors.slice(1);
    const rest = restFactors.length === 1 ? restFactors[0] : makeRawMul(restFactors);
    return { coeff: expr.factors[0].value, rest };
  }
  return { coeff: RATIONAL_ONE, rest: expr };
}

function scaleTerm(coeff, rest) {
  if (rest === null) return num(coeff);
  if (coeff.isOne()) return rest;
  if (rest.type === 'mul') return makeRawMul([num(coeff), ...rest.factors]);
  return makeRawMul([num(coeff), rest]);
}

export function add(...inputs) {
  const terms = flattenInputs(inputs);
  const groups = new Map();
  const addTo = (key, rest, coeff) => {
    const g = groups.get(key);
    if (g) g.coeff = g.coeff.add(coeff);
    else groups.set(key, { rest, coeff });
  };
  for (const term of terms) {
    if (term.type === 'add') {
      for (const inner of term.terms) {
        const { coeff, rest } = splitCoeff(inner);
        addTo(rest === null ? '#num' : exprKey(rest), rest, coeff);
      }
    } else {
      const { coeff, rest } = splitCoeff(term);
      addTo(rest === null ? '#num' : exprKey(rest), rest, coeff);
    }
  }
  const out = [];
  for (const g of groups.values()) {
    if (g.coeff.isZero()) continue;
    out.push(scaleTerm(g.coeff, g.rest));
  }
  if (out.length === 0) return ZERO;
  if (out.length === 1) return out[0];
  out.sort(compareAddTerms);
  return makeRawAdd(out);
}

export function neg(expr) {
  return mul(NEG_ONE, toNode(expr));
}

export function sub(a, b) {
  return add(toNode(a), neg(toNode(b)));
}

function addGroup(groups, base, exp) {
  const key = exprKey(base);
  let g = groups.get(key);
  if (!g) {
    g = { base, exps: [] };
    groups.set(key, g);
  }
  g.exps.push(exp);
}

function evalPow(base, exp) {
  if (exp.type === 'num') {
    const v = exp.value;
    if (v.isZero()) {
      if (base.type === 'num' && base.value.isZero()) {
        throw new CasError('0^0 is undefined', 'domain_error');
      }
      return ONE;
    }
    if (v.isOne()) return base;
    if (base.type === 'num') {
      if (base.value.isZero()) {
        if (v.isPositive()) return ZERO;
        throw new DivisionByZeroError('Zero cannot be raised to a negative power');
      }
      const exact = base.value.powRational(v);
      if (exact !== null) return num(exact);
      return makeRawPow(base, exp);
    }
    if (base.type === 'pow' && v.isInteger()) {
      const nextExp = mul(base.exp, exp);
      return pow(base.base, nextExp);
    }
    if (base.type === 'mul' && v.isInteger()) {
      return mul(...base.factors.map((f) => pow(f, exp)));
    }
    return makeRawPow(base, exp);
  }
  if (base.type === 'num') {
    if (base.value.isZero()) return makeRawPow(base, exp);
    if (base.value.isOne()) return ONE;
  }
  return makeRawPow(base, exp);
}

export function pow(base, exp) {
  const b = toNode(base);
  const e = toNode(exp);
  return evalPow(b, e);
}

export function mul(...inputs) {
  let coeff = RATIONAL_ONE;
  let pending = [];
  let generated = false;

  const pushExpr = (e) => {
    if (e.type === 'num') {
      coeff = coeff.mul(e.value);
    } else if (e.type === 'mul') {
      for (const f of e.factors) pushExpr(f);
    } else {
      pending.push(e);
    }
  };

  for (const input of inputs) {
    if (Array.isArray(input)) {
      for (const item of input) pushExpr(toNode(item));
    } else {
      pushExpr(toNode(input));
    }
  }
  if (coeff.isZero()) return ZERO;

  let guard = 0;
  while (pending.length > 0) {
    if (++guard > 200) throw new CasError('Product simplification did not converge', 'internal_error');
    const groups = new Map();
    for (const f of pending) {
      if (f.type === 'pow') addGroup(groups, f.base, f.exp);
      else addGroup(groups, f, ONE);
    }
    pending = [];
    generated = false;
    for (const g of groups.values()) {
      const exp = g.exps.length === 1 ? g.exps[0] : add(...g.exps);
      if (exp.type === 'num' && exp.value.isZero()) continue;
      if (exp.type === 'num' && exp.value.isOne()) {
        if (g.base.type === 'num') {
          coeff = coeff.mul(g.base.value);
          generated = true;
        } else if (g.base.type === 'mul') {
          for (const f of g.base.factors) pushExpr(f);
          generated = true;
        } else {
          pending.push(g.base);
        }
        continue;
      }
      const p = evalPow(g.base, exp);
      if (p.type === 'num') {
        coeff = coeff.mul(p.value);
        generated = true;
      } else if (p.type === 'mul') {
        for (const f of p.factors) pushExpr(f);
        generated = true;
      } else if (p.type === 'pow' && exprKey(p.base) === exprKey(g.base)) {
        pending.push(p);
      } else {
        pending.push(p);
        generated = true;
      }
    }
    if (coeff.isZero()) return ZERO;
    if (!generated) break;
  }

  if (pending.length === 0) return num(coeff);
  pending.sort(compareMulFactors);
  if (coeff.isOne() && pending.length === 1) return pending[0];
  const factors = coeff.isOne() ? pending : [num(coeff), ...pending];
  if (factors.length === 1) return factors[0];
  return makeRawMul(factors);
}

export function div(a, b) {
  return mul(toNode(a), pow(toNode(b), NEG_ONE));
}

export function inv(expr) {
  return pow(toNode(expr), NEG_ONE);
}

// ---------------------------------------------------------------------------
// Functions
// ---------------------------------------------------------------------------

const FUNCTION_ALIASES = {
  arcsin: 'asin',
  arccos: 'acos',
  arctan: 'atan',
  arccot: 'acot',
  arcsec: 'asec',
  arccsc: 'acsc',
  sgn: 'sign',
  lb: 'log2',
  lg: 'log10',
  ncr: 'nCr',
  npr: 'nPr',
};

export function canonicalFunctionName(name) {
  const raw = String(name);
  const lower = raw.toLowerCase();
  return FUNCTION_ALIASES[lower] || lower;
}

export function func(name, ...args) {
  let list = args;
  if (args.length === 1 && Array.isArray(args[0])) list = args[0];
  const canonical = canonicalFunctionName(name);
  const nodes = list.map(toNode);
  return freeze({ type: 'func', name: canonical, args: Object.freeze(nodes) });
}

// ---------------------------------------------------------------------------
// Traversal helpers
// ---------------------------------------------------------------------------

export function childrenOf(expr) {
  switch (expr.type) {
    case 'add': return expr.terms;
    case 'mul': return expr.factors;
    case 'pow': return [expr.base, expr.exp];
    case 'func': return expr.args;
    default: return [];
  }
}

export function rebuildExpr(expr, newChildren) {
  switch (expr.type) {
    case 'add': return add(...newChildren);
    case 'mul': return mul(...newChildren);
    case 'pow': return pow(newChildren[0], newChildren[1]);
    case 'func': return func(expr.name, ...newChildren);
    default: return expr;
  }
}

export function mapExpr(expr, fn) {
  switch (expr.type) {
    case 'add': return add(...expr.terms.map((t) => fn(t)));
    case 'mul': return mul(...expr.factors.map((f) => fn(f)));
    case 'pow': return pow(fn(expr.base), fn(expr.exp));
    case 'func': return func(expr.name, ...expr.args.map((a) => fn(a)));
    default: return fn(expr);
  }
}

export function freeSymbols(expr) {
  const names = new Set();
  const visit = (e) => {
    if (e.type === 'sym') names.add(e.name);
    else if (e.type === 'add') e.terms.forEach(visit);
    else if (e.type === 'mul') e.factors.forEach(visit);
    else if (e.type === 'pow') { visit(e.base); visit(e.exp); }
    else if (e.type === 'func') e.args.forEach(visit);
  };
  visit(expr);
  return names;
}

export function hasType(expr, type) {
  if (expr.type === type) return true;
  for (const child of childrenOf(expr)) {
    if (hasType(child, type)) return true;
  }
  return false;
}

export function containsNegativePower(expr) {
  if (expr.type === 'pow' && expr.exp.type === 'num' && expr.exp.value.isNegative()) return true;
  for (const child of childrenOf(expr)) {
    if (containsNegativePower(child)) return true;
  }
  return false;
}

export function nodeCount(expr) {
  let count = 1;
  for (const child of childrenOf(expr)) count += nodeCount(child);
  return count;
}

export default {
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
  inv,
  neg,
  func,
  toNode,
  isExpr,
  exprKey,
  exprEquals,
  exprDegree,
  freeSymbols,
  childrenOf,
  mapExpr,
  hasType,
  nodeCount,
};
