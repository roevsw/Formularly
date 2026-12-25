/**
 * Expression tree used by the parser, polynomial builder and LaTeX writer.
 *
 * Nodes are plain JSON objects:
 *   { type: 'num', value: { n, d } }       exact rational literal
 *   { type: 'var', name }                  free variable
 *   { type: 'const', name }                pi, e or i
 *   { type: 'add', args: [...] }           sum
 *   { type: 'mul', args: [...] }           product
 *   { type: 'div', num, den }              quotient
 *   { type: 'pow', base, exp }             power
 *   { type: 'neg', arg }                   unary minus
 *   { type: 'call', name, args: [...] }    named function call
 *   { type: 'factorial', arg }             postfix !
 *   { type: 'percent', arg }               postfix %
 *   { type: 'degree', arg }                postfix degree sign
 */

import * as R from './rational.js';
import * as C from './complex.js';

export const NODE_TYPES = Object.freeze([
  'num', 'var', 'const', 'add', 'mul', 'div', 'pow', 'neg', 'call', 'factorial', 'percent', 'degree',
]);

export const CONSTANTS = Object.freeze(['pi', 'e', 'i']);

export function isNode(x) {
  return !!x && typeof x === 'object' && typeof x.type === 'string';
}

export function num(value) {
  if (R.isRational(value)) return { type: 'num', value };
  if (typeof value === 'bigint') return { type: 'num', value: R.rational(value) };
  if (typeof value === 'number') return { type: 'num', value: R.fromNumber(value) };
  if (typeof value === 'string') return { type: 'num', value: R.parseRational(value) };
  throw new TypeError('Cannot build a number node from ' + typeof value);
}

export function int(k) {
  return { type: 'num', value: R.rational(BigInt(k)) };
}

export function rationalNode(n, d = 1n) {
  return { type: 'num', value: R.rational(n, d) };
}

export function variable(name) {
  return { type: 'var', name: String(name) };
}

export function constant(name) {
  if (!CONSTANTS.includes(name)) throw new Error(`Unknown constant: ${name}`);
  return { type: 'const', name };
}

export const PI = Object.freeze({ type: 'const', name: 'pi' });
export const E = Object.freeze({ type: 'const', name: 'e' });
export const IMAG = Object.freeze({ type: 'const', name: 'i' });

export function isNum(node) {
  return isNode(node) && node.type === 'num';
}

export function numValue(node) {
  return isNum(node) ? node.value : null;
}

export function add(...args) {
  return addList(args);
}

export function addList(list) {
  const terms = [];
  let numeric = R.ZERO;
  let hasNumeric = false;
  const flush = () => {
    if (hasNumeric && !R.isZero(numeric)) terms.push(num(numeric));
    numeric = R.ZERO;
    hasNumeric = false;
  };
  const consume = (item) => {
    if (!item) return;
    if (item.type === 'num') {
      numeric = R.add(numeric, item.value);
      hasNumeric = true;
    } else if (item.type === 'add') {
      for (const inner of item.args) consume(inner);
    } else {
      flush();
      terms.push(item);
    }
  };
  for (const item of list) consume(item);
  flush();
  if (terms.length === 0) return int(0);
  if (terms.length === 1) return terms[0];
  return { type: 'add', args: terms };
}

export function mul(...args) {
  return mulList(args);
}

export function mulList(list) {
  const factors = [];
  let total = R.ONE;
  for (const item of list) {
    if (!item) continue;
    if (item.type === 'num') {
      total = R.mul(total, item.value);
      if (R.isZero(total)) return int(0);
    } else if (item.type === 'mul') {
      for (const inner of item.args) {
        if (inner.type === 'num') {
          total = R.mul(total, inner.value);
          if (R.isZero(total)) return int(0);
        } else factors.push(inner);
      }
    } else factors.push(item);
  }
  if (factors.length === 0) return num(total);
  if (R.isZero(total)) return int(0);
  if (R.isOne(total)) {
    return factors.length === 1 ? factors[0] : { type: 'mul', args: factors };
  }
  if (R.eq(total, R.MINUS_ONE) && factors.length === 1) return neg(factors[0]);
  return { type: 'mul', args: [num(total), ...factors] };
}

export function neg(node) {
  if (node.type === 'num') return { type: 'num', value: R.neg(node.value) };
  if (node.type === 'neg') return node.arg;
  return { type: 'neg', arg: node };
}

export function sub(a, b) {
  return add(a, neg(b));
}

export function div(a, b) {
  if (isNum(b)) {
    if (R.isZero(b.value)) throw new RangeError('Division by zero');
    if (R.isOne(b.value)) return a;
    if (isNum(a)) return { type: 'num', value: R.div(a.value, b.value) };
  }
  if (isNum(a) && R.isZero(a.value)) {
    if (isNum(b) && R.isZero(b.value)) throw new RangeError('Division by zero');
    return int(0);
  }
  return { type: 'div', num: a, den: b };
}

export function pow(base, exp) {
  if (isNum(exp)) {
    const e = exp.value;
    if (R.isZero(e)) return int(1);
    if (R.eq(e, R.ONE)) return base;
    if (isNum(base) && R.isInteger(e) && R.isInteger(base.value)) {
      const k = e.n;
      if (k > 10000n || k < -10000n) throw new RangeError('Exponent is too large');
      if (R.isZero(base.value) && k < 0n) throw new RangeError('Division by zero');
      return { type: 'num', value: R.powInt(base.value, k) };
    }
  }
  if (isNum(base)) {
    if (R.isZero(base.value)) return int(0);
    if (R.isOne(base.value)) return int(1);
  }
  return { type: 'pow', base, exp };
}

export function call(name, args = []) {
  return { type: 'call', name: String(name), args: Array.isArray(args) ? args : [args] };
}

export function factorial(arg) {
  return { type: 'factorial', arg };
}

export function percent(arg) {
  return { type: 'percent', arg };
}

export function degree(arg) {
  return { type: 'degree', arg };
}

export function childrenOf(node) {
  if (!isNode(node)) return [];
  switch (node.type) {
    case 'add':
    case 'mul':
      return node.args || [];
    case 'div':
      return [node.num, node.den];
    case 'pow':
      return [node.base, node.exp];
    case 'neg':
    case 'factorial':
    case 'percent':
    case 'degree':
      return [node.arg];
    case 'call':
      return node.args || [];
    default:
      return [];
  }
}

/** Depth-first walk; the callback receives (node, parent, index). */
export function walk(node, fn, parent = null, index = 0) {
  if (!isNode(node)) return;
  fn(node, parent, index);
  if (node.type === 'div') {
    walk(node.num, fn, node, 0);
    walk(node.den, fn, node, 1);
  } else if (node.type === 'pow') {
    walk(node.base, fn, node, 0);
    walk(node.exp, fn, node, 1);
  } else if (node.type === 'neg' || node.type === 'factorial' || node.type === 'percent' || node.type === 'degree') {
    walk(node.arg, fn, node, 0);
  } else if (Array.isArray(node.args)) {
    node.args.forEach((child, i) => walk(child, fn, node, i));
  }
}

/** Sorted unique free variable names (pi, e and i are constants). */
export function freeVariables(node) {
  const names = new Set();
  walk(node, (n) => {
    if (n.type === 'var') names.add(n.name);
  });
  return [...names].sort((a, b) => a.localeCompare(b));
}

export function hasConstant(node, name) {
  let found = false;
  walk(node, (n) => {
    if (n.type === 'const' && n.name === name) found = true;
  });
  return found;
}

export function hasFunction(node, names) {
  const wanted = typeof names === 'string' ? new Set([names]) : new Set(names);
  let found = false;
  walk(node, (n) => {
    if (n.type === 'call' && wanted.has(n.name)) found = true;
  });
  return found;
}

export function functionsUsed(node) {
  const names = new Set();
  walk(node, (n) => {
    if (n.type === 'call') names.add(n.name);
  });
  return [...names].sort();
}

/** Structural key, invariant under argument ordering of + and *. */
export function nodeKey(node) {
  if (!isNode(node)) return String(node);
  switch (node.type) {
    case 'num': return R.toString(node.value);
    case 'var': return `v:${node.name}`;
    case 'const': return `c:${node.name}`;
    case 'add': return `(${node.args.map(nodeKey).sort().join('+')})`;
    case 'mul': return `(${node.args.map(nodeKey).sort().join('*')})`;
    case 'div': return `(${nodeKey(node.num)}/${nodeKey(node.den)})`;
    case 'pow': return `(${nodeKey(node.base)}^${nodeKey(node.exp)})`;
    case 'neg': return `(-${nodeKey(node.arg)})`;
    case 'call': return `${node.name}(${node.args.map(nodeKey).join(',')})`;
    case 'factorial': return `(${nodeKey(node.arg)}!)`;
    case 'percent': return `(${nodeKey(node.arg)}%)`;
    case 'degree': return `(${nodeKey(node.arg)}deg)`;
    default: return JSON.stringify(node);
  }
}

export function nodeEquals(a, b) {
  return nodeKey(a) === nodeKey(b);
}

export function cloneNode(node) {
  if (!isNode(node)) return node;
  switch (node.type) {
    case 'num': return { type: 'num', value: { n: node.value.n, d: node.value.d } };
    case 'var': return { type: 'var', name: node.name };
    case 'const': return { type: 'const', name: node.name };
    case 'div': return { type: 'div', num: cloneNode(node.num), den: cloneNode(node.den) };
    case 'pow': return { type: 'pow', base: cloneNode(node.base), exp: cloneNode(node.exp) };
    case 'neg': return { type: 'neg', arg: cloneNode(node.arg) };
    case 'factorial': return { type: 'factorial', arg: cloneNode(node.arg) };
    case 'percent': return { type: 'percent', arg: cloneNode(node.arg) };
    case 'degree': return { type: 'degree', arg: cloneNode(node.arg) };
    case 'call': return { type: 'call', name: node.name, args: node.args.map(cloneNode) };
    case 'add':
    case 'mul': return { type: node.type, args: node.args.map(cloneNode) };
    default: return { ...node };
  }
}

/** Substitute variables with replacement nodes (deep, simultaneous). */
export function substitute(node, replacements) {
  const repl = replacements instanceof Map ? replacements : new Map(Object.entries(replacements));
  const visit = (n) => {
    if (n.type === 'var' && repl.has(n.name)) return cloneNode(repl.get(n.name));
    switch (n.type) {
      case 'add': return addList(n.args.map(visit));
      case 'mul': return mulList(n.args.map(visit));
      case 'div': return div(visit(n.num), visit(n.den));
      case 'pow': return pow(visit(n.base), visit(n.exp));
      case 'neg': return neg(visit(n.arg));
      case 'call': return call(n.name, n.args.map(visit));
      case 'factorial': return factorial(visit(n.arg));
      case 'percent': return percent(visit(n.arg));
      case 'degree': return degree(visit(n.arg));
      default: return cloneNode(n);
    }
  };
  return visit(node);
}

/**
 * Replace the first node matching `predicate` with one or more alternatives.
 * Returns `{ found, variants }`; each variant is a complete rewritten tree.
 */
export function rewriteFirst(node, predicate, replacer) {
  if (!isNode(node)) return { found: false, variants: [] };
  if (predicate(node)) {
    return { found: true, variants: replacer(node).map(cloneNode) };
  }
  const rebuild = (childResults) => {
    const variants = [];
    for (const res of childResults) {
      if (!res.found) continue;
      for (const v of res.variants) variants.push(v);
    }
    return variants;
  };
  switch (node.type) {
    case 'add':
    case 'mul': {
      for (let i = 0; i < node.args.length; i += 1) {
        const res = rewriteFirst(node.args[i], predicate, replacer);
        if (res.found) {
          const make = node.type === 'add' ? addList : mulList;
          return {
            found: true,
            variants: res.variants.map((v) => {
              const args = node.args.slice();
              args[i] = v;
              return make(args);
            }),
          };
        }
      }
      return { found: false, variants: [] };
    }
    case 'div': {
      let res = rewriteFirst(node.num, predicate, replacer);
      if (res.found) return { found: true, variants: res.variants.map((v) => div(v, node.den)) };
      res = rewriteFirst(node.den, predicate, replacer);
      if (res.found) return { found: true, variants: res.variants.map((v) => div(node.num, v)) };
      return { found: false, variants: [] };
    }
    case 'pow': {
      let res = rewriteFirst(node.base, predicate, replacer);
      if (res.found) return { found: true, variants: res.variants.map((v) => pow(v, node.exp)) };
      res = rewriteFirst(node.exp, predicate, replacer);
      if (res.found) return { found: true, variants: res.variants.map((v) => pow(node.base, v)) };
      return { found: false, variants: [] };
    }
    case 'neg': {
      const res = rewriteFirst(node.arg, predicate, replacer);
      return { found: res.found, variants: res.variants.map(neg) };
    }
    case 'factorial': {
      const res = rewriteFirst(node.arg, predicate, replacer);
      return { found: res.found, variants: res.variants.map(factorial) };
    }
    case 'percent': {
      const res = rewriteFirst(node.arg, predicate, replacer);
      return { found: res.found, variants: res.variants.map(percent) };
    }
    case 'degree': {
      const res = rewriteFirst(node.arg, predicate, replacer);
      return { found: res.found, variants: res.variants.map(degree) };
    }
    case 'call': {
      for (let i = 0; i < node.args.length; i += 1) {
        const res = rewriteFirst(node.args[i], predicate, replacer);
        if (res.found) {
          return {
            found: true,
            variants: res.variants.map((v) => {
              const args = node.args.slice();
              args[i] = v;
              return call(node.name, args);
            }),
          };
        }
      }
      return { found: false, variants: [] };
    }
    default:
      return { found: false, variants: rebuild([]) };
  }
}

/**
 * Distribute products and small positive integer powers over sums.  Radical
 * pairs such as sqrt(g)*sqrt(g) collapse to g.  Returns null when the
 * expansion would exceed `limit` nodes, so callers can fall back safely.
 */
export function expandAlgebraic(node, limit = 4000) {
  let count = 0;
  const bump = (n = 1) => {
    count += n;
    if (count > limit) throw new RangeError('Expansion is too large');
  };
  const multiplyTerms = (a, b) => {
    if (a.type === 'add') return addList(a.args.map((x) => multiplyTerms(x, b)));
    if (b.type === 'add') return addList(b.args.map((y) => multiplyTerms(a, y)));
    const factors = [];
    const pushFactors = (x) => {
      if (x.type === 'neg') { factors.push(int(-1)); pushFactors(x.arg); return; }
      if (x.type === 'mul') { for (const arg of x.args) pushFactors(arg); return; }
      factors.push(x);
    };
    pushFactors(a);
    pushFactors(b);
    const radicalCounts = new Map();
    const rest = [];
    for (const f of factors) {
      if (f.type === 'call' && f.name === 'sqrt') {
        const k = nodeKey(f.args[0]);
        const cur = radicalCounts.get(k) || { arg: f.args[0], count: 0 };
        cur.count += 1;
        radicalCounts.set(k, cur);
      } else rest.push(f);
    }
    const out = rest.slice();
    for (const { arg, count: c } of radicalCounts.values()) {
      for (let i = 0; i < Math.floor(c / 2); i += 1) out.push(arg);
      if (c % 2 === 1) out.push(call('sqrt', [arg]));
    }
    bump(out.length);
    return mulList(out);
  };
  const expand = (n) => {
    bump();
    switch (n.type) {
      case 'add': return addList(n.args.map(expand));
      case 'mul': {
        let terms = [int(1)];
        for (const arg of n.args) {
          const factor = expand(arg);
          const fTerms = factor.type === 'add' ? factor.args : [factor];
          const next = [];
          for (const t of terms) for (const f of fTerms) { next.push(multiplyTerms(t, f)); bump(); }
          terms = next;
        }
        return addList(terms);
      }
      case 'neg': {
        const inner = expand(n.arg);
        if (inner.type === 'add') return addList(inner.args.map(neg));
        return neg(inner);
      }
      case 'pow': {
        const exp = expand(n.exp);
        const base = expand(n.base);
        if (exp.type === 'num' && exp.value.d === 1n && exp.value.n >= 0n && exp.value.n <= 8n) {
          const e = Number(exp.value.n);
          let terms = [int(1)];
          const fTerms = base.type === 'add' ? base.args : [base];
          for (let k = 0; k < e; k += 1) {
            const next = [];
            for (const t of terms) for (const f of fTerms) { next.push(multiplyTerms(t, f)); bump(); }
            terms = next;
          }
          return addList(terms);
        }
        return pow(base, exp);
      }
      case 'call': return call(n.name, n.args.map(expand));
      case 'factorial': return factorial(expand(n.arg));
      case 'percent': return percent(expand(n.arg));
      case 'degree': return degree(expand(n.arg));
      case 'div': return div(expand(n.num), expand(n.den));
      default: return cloneNode(n);
    }
  };
  try {
    return expand(node);
  } catch (err) {
    if (err instanceof RangeError) return null;
    throw err;
  }
}

// ---------------------------------------------------------------------------
// Exact evaluation
// ---------------------------------------------------------------------------

function toRationalArg(value) {
  if (value === null || value === undefined) return null;
  if (R.isRational(value)) return value;
  if (value && typeof value === 'object' && value.type === 'num' && R.isRational(value.value)) return value.value;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null;
    return R.fromNumber(value);
  }
  if (typeof value === 'bigint') return R.rational(value);
  return null;
}

function exactFactorial(r) {
  if (!r || !R.isInteger(r) || r.n < 0n || r.n > 2000n) return null;
  let acc = 1n;
  for (let i = 2n; i <= r.n; i += 1n) acc *= i;
  return R.rational(acc);
}

function exactCall(name, args) {
  if (args.length === 1) {
    const a = args[0];
    switch (name) {
      case 'sqrt': return R.sqrtExact(a);
      case 'cbrt': return R.nthRootExact(a, 3);
      case 'abs': return R.abs(a);
      case 'floor': return R.rational(a.n / a.d);
      case 'ceil': return R.rational(-((-a.n) / a.d));
      case 'round': {
        const half = a.d / 2n;
        if (a.n >= 0n) return R.rational((a.n + half) / a.d);
        return R.rational(-((-a.n + half) / a.d));
      }
      case 'sign': return R.rational(BigInt(R.sign(a)));
      case 'factorial': return exactFactorial(a);
      case 'percent': return R.div(a, R.rational(100n));
      default: return null;
    }
  }
  if (args.length === 2) {
    const [a, b] = args;
    switch (name) {
      case 'root': {
        if (!R.isInteger(a) || a.n <= 0n || a.n > 1000n) return null;
        return R.nthRootExact(b, Number(a.n));
      }
      case 'log': {
        if (R.isOne(b) || b.n <= 0n) return null;
        // Exact only for powers of the base, e.g. log_2(8) = 3.
        if (!R.isInteger(a) || a.n <= 0n || !R.isInteger(b) || b.n <= 1n) return null;
        let value = b.n;
        let base = a.n;
        let k = 0n;
        if (value === 1n) return R.ZERO;
        while (value % base === 0n) { value /= base; k += 1n; }
        return value === 1n ? R.rational(k) : null;
      }
      case 'min': return R.cmp(a, b) <= 0 ? a : b;
      case 'max': return R.cmp(a, b) >= 0 ? a : b;
      case 'gcd':
        if (!R.isInteger(a) || !R.isInteger(b)) return null;
        return R.rational(R.gcd(a.n, b.n));
      case 'lcm':
        if (!R.isInteger(a) || !R.isInteger(b)) return null;
        return R.rational(R.lcm(a.n, b.n));
      case 'mod': {
        if (R.isZero(b)) return null;
        const q = R.div(a, b);
        const f = R.rational(q.n / q.d);
        return R.sub(a, R.mul(b, f));
      }
      case 'nCr':
      case 'nPr': {
        if (!R.isInteger(a) || !R.isInteger(b) || b.n < 0n || a.n < 0n || b.n > a.n) return null;
        if (a.n > 2000n) return null;
        let num = 1n;
        let den = 1n;
        const k = name === 'nCr' ? (b.n < a.n - b.n ? b.n : a.n - b.n) : b.n;
        for (let i = 0n; i < k; i += 1n) {
          num *= a.n - i;
          den *= i + 1n;
        }
        return R.rational(name === 'nCr' ? num / den : num);
      }
      default: return null;
    }
  }
  return null;
}

/**
 * Evaluate exactly over the rationals.  Returns a Rational, or null when the
 * expression involves irrational constants, the imaginary unit, an unbound
 * variable or a non-rational function value.
 */
export function evaluateExact(node, env = {}) {
  if (!isNode(node)) return null;
  switch (node.type) {
    case 'num': return node.value;
    case 'var': {
      const v = env[node.name];
      return toRationalArg(v);
    }
    case 'const': return null;
    case 'add': {
      let total = R.ZERO;
      for (const a of node.args) {
        const v = evaluateExact(a, env);
        if (v === null) return null;
        total = R.add(total, v);
      }
      return total;
    }
    case 'mul': {
      let total = R.ONE;
      for (const a of node.args) {
        const v = evaluateExact(a, env);
        if (v === null) return null;
        total = R.mul(total, v);
      }
      return total;
    }
    case 'div': {
      const a = evaluateExact(node.num, env);
      const b = evaluateExact(node.den, env);
      if (a === null || b === null || R.isZero(b)) return null;
      return R.div(a, b);
    }
    case 'neg': {
      const a = evaluateExact(node.arg, env);
      return a === null ? null : R.neg(a);
    }
    case 'pow': {
      const b = evaluateExact(node.base, env);
      const e = evaluateExact(node.exp, env);
      if (b === null || e === null) return null;
      if (R.isInteger(e)) {
        if (R.isZero(b) && e.n < 0n) return null;
        if (e.n > 10000n || e.n < -10000n) return null;
        return R.powInt(b, e.n);
      }
      // Try an exact radical: b^(p/q) = (b^p)^(1/q).
      if (e.d <= 100n && e.n >= 0n && e.n <= 1000n) {
        const top = R.powInt(b, e.n);
        return R.nthRootExact(top, Number(e.d));
      }
      return null;
    }
    case 'call': {
      const args = node.args.map((a) => evaluateExact(a, env));
      if (args.some((a) => a === null)) return null;
      return exactCall(node.name, args);
    }
    case 'factorial': {
      const a = evaluateExact(node.arg, env);
      return a === null ? null : exactFactorial(a);
    }
    case 'percent': {
      const a = evaluateExact(node.arg, env);
      return a === null ? null : R.div(a, R.rational(100n));
    }
    case 'degree':
      return null; // degrees introduce the irrational factor pi/180
    default:
      return null;
  }
}

// ---------------------------------------------------------------------------
// Floating-point evaluation (complex and real)
// ---------------------------------------------------------------------------

function toComplexValue(value) {
  if (value === null || value === undefined) return { re: NaN, im: NaN };
  if (typeof value === 'number') return { re: value, im: 0 };
  if (typeof value === 'bigint') return { re: Number(value), im: 0 };
  if (R.isRational(value)) return { re: R.toNumber(value), im: 0 };
  if (C.isComplex(value)) return { re: value.re, im: value.im };
  return { re: NaN, im: NaN };
}

function gammaComplex(z) {
  // Lanczos approximation (g = 7, n = 9) on the complex plane.
  if (z.im === 0 && z.re <= 0 && Number.isInteger(z.re)) return { re: NaN, im: NaN };
  const p = [
    0.99999999999980993, 676.5203681218851, -1259.1392167224028,
    771.32342877765313, -176.61502916214059, 12.507343278686905,
    -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7,
  ];
  if (z.re < 0.5) {
    // Reflection formula: Γ(z) = π / (sin(π z) Γ(1 - z))
    const s = cSin({ re: Math.PI * z.re, im: Math.PI * z.im });
    const g = gammaComplex({ re: 1 - z.re, im: -z.im });
    return C.div({ re: Math.PI, im: 0 }, C.mul(s, g));
  }
  const w = { re: z.re - 1, im: z.im };
  let x = { re: p[0], im: 0 };
  for (let i = 1; i < p.length; i += 1) {
    x = C.add(x, C.div({ re: p[i], im: 0 }, { re: w.re + i, im: w.im }));
  }
  const t = { re: w.re + 7.5, im: w.im };
  const half = Math.sqrt(2 * Math.PI);
  const powTerm = C.exp(C.mul(t, C.log(t)));
  return C.mul(C.mul({ re: half, im: 0 }, powTerm), C.mul(C.exp(C.neg(t)), x));
}

function cSin(z) {
  return { re: Math.sin(z.re) * Math.cosh(z.im), im: Math.cos(z.re) * Math.sinh(z.im) };
}
function cCos(z) {
  return { re: Math.cos(z.re) * Math.cosh(z.im), im: -Math.sin(z.re) * Math.sinh(z.im) };
}
function cTan(z) { return C.div(cSin(z), cCos(z)); }
function cSinh(z) {
  return { re: Math.sinh(z.re) * Math.cos(z.im), im: Math.cosh(z.re) * Math.sin(z.im) };
}
function cCosh(z) {
  return { re: Math.cosh(z.re) * Math.cos(z.im), im: Math.sinh(z.re) * Math.sin(z.im) };
}
function cTanh(z) { return C.div(cSinh(z), cCosh(z)); }

function callComplex(name, args) {
  const a0 = args[0];
  const n = args.length;
  switch (name) {
    case 'sin': return cSin(a0);
    case 'cos': return cCos(a0);
    case 'tan': return cTan(a0);
    case 'cot': return C.div(C.ONE, cTan(a0));
    case 'sec': return C.div(C.ONE, cCos(a0));
    case 'csc': return C.div(C.ONE, cSin(a0));
    case 'sinh': return cSinh(a0);
    case 'cosh': return cCosh(a0);
    case 'tanh': return cTanh(a0);
    case 'coth': return C.div(C.ONE, cTanh(a0));
    case 'sech': return C.div(C.ONE, cCosh(a0));
    case 'csch': return C.div(C.ONE, cSinh(a0));
    case 'asin': case 'arcsin': {
      const i = C.I;
      const one = C.ONE;
      return C.mul(C.neg(i), C.log(C.add(C.mul(i, a0), C.sqrt(C.sub(one, C.mul(a0, a0))))));
    }
    case 'acos': case 'arccos': {
      const i = C.I;
      const one = C.ONE;
      return C.mul(C.neg(i), C.log(C.add(a0, C.mul(i, C.sqrt(C.sub(one, C.mul(a0, a0)))))));
    }
    case 'atan': case 'arctan': {
      const i = C.I;
      const one = C.ONE;
      const iz = C.mul(i, a0);
      return C.mul(C.div(i, { re: 2, im: 0 }), C.sub(C.log(C.sub(one, iz)), C.log(C.add(one, iz))));
    }
    case 'asinh': case 'arcsinh': {
      return C.log(C.add(a0, C.sqrt(C.add(C.mul(a0, a0), C.ONE))));
    }
    case 'acosh': case 'arccosh': {
      return C.log(C.add(a0, C.sqrt(C.sub(C.mul(a0, a0), C.ONE))));
    }
    case 'atanh': case 'arctanh': {
      return C.mul({ re: 0.5, im: 0 }, C.log(C.div(C.add(C.ONE, a0), C.sub(C.ONE, a0))));
    }
    case 'exp': return C.exp(a0);
    case 'ln': return C.log(a0);
    case 'log': {
      if (n === 1) return C.log(a0);
      if (n === 2) return C.div(C.log(a0), C.log(args[1]));
      return { re: NaN, im: NaN };
    }
    case 'log10': return C.div(C.log(a0), { re: Math.LN10, im: 0 });
    case 'log2': return C.div(C.log(a0), { re: Math.LN2, im: 0 });
    case 'sqrt': return C.sqrt(a0);
    case 'cbrt': {
      if (a0.im === 0 && a0.re < 0) return { re: -Math.cbrt(-a0.re), im: 0 };
      return C.pow(a0, { re: 1 / 3, im: 0 });
    }
    case 'root': {
      if (n !== 2) return { re: NaN, im: NaN };
      const degree = a0.re;
      if (args[1].im === 0 && args[1].re < 0 && Number.isInteger(degree) && degree % 2 === 1) {
        return { re: -Math.pow(-args[1].re, 1 / degree), im: 0 };
      }
      return C.pow(args[1], { re: 1 / degree, im: 0 });
    }
    case 'abs': return { re: C.abs(a0), im: 0 };
    case 'arg': return { re: C.arg(a0), im: 0 };
    case 're': return { re: a0.re, im: 0 };
    case 'im': return { re: a0.im, im: 0 };
    case 'conj': case 'conjugate': return C.conj(a0);
    case 'floor': return { re: Math.floor(a0.re), im: 0 };
    case 'ceil': case 'ceiling': return { re: Math.ceil(a0.re), im: 0 };
    case 'round': return { re: Math.round(a0.re), im: 0 };
    case 'sign': case 'sgn': return { re: Math.sign(a0.re), im: 0 };
    case 'factorial': return gammaComplex(C.add(a0, C.ONE));
    case 'gamma': return gammaComplex(a0);
    case 'nCr': case 'nPr': {
      if (n !== 2) return { re: NaN, im: NaN };
      const N = Math.round(a0.re);
      const K = Math.round(args[1].re);
      if (K < 0 || N < 0 || K > N) return { re: NaN, im: NaN };
      if (name === 'nCr') {
        let r = 1;
        for (let i = 1; i <= Math.min(K, N - K); i += 1) r = r * (N - K + i) / i;
        return { re: Math.round(r), im: 0 };
      }
      let r = 1;
      for (let i = 0; i < K; i += 1) r *= N - i;
      return { re: r, im: 0 };
    }
    case 'gcd': case 'lcm': case 'mod': {
      if (n !== 2) return { re: NaN, im: NaN };
      const x = a0.re;
      const y = args[1].re;
      if (name === 'mod') return { re: ((x % y) + y) % y, im: 0 };
      const g = (a, b) => (b === 0 ? Math.abs(a) : g(b, a % b));
      if (name === 'gcd') return { re: g(x, y), im: 0 };
      return { re: Math.abs(x * y) / (g(x, y) || 1), im: 0 };
    }
    case 'min': return { re: Math.min(...args.map((v) => v.re)), im: 0 };
    case 'max': return { re: Math.max(...args.map((v) => v.re)), im: 0 };
    default: return { re: NaN, im: NaN };
  }
}

/** Evaluate over the complex plane (principal branches). */
export function evaluateComplex(node, env = {}) {
  if (!isNode(node)) return { re: NaN, im: NaN };
  switch (node.type) {
    case 'num': return { re: R.toNumber(node.value), im: 0 };
    case 'var': return toComplexValue(env[node.name]);
    case 'const': {
      if (node.name === 'pi') return { re: Math.PI, im: 0 };
      if (node.name === 'e') return { re: Math.E, im: 0 };
      if (node.name === 'i') return { re: 0, im: 1 };
      return { re: NaN, im: NaN };
    }
    case 'add': {
      let acc = { re: 0, im: 0 };
      for (const a of node.args) acc = C.add(acc, evaluateComplex(a, env));
      return acc;
    }
    case 'mul': {
      let acc = { re: 1, im: 0 };
      for (const a of node.args) acc = C.mul(acc, evaluateComplex(a, env));
      return acc;
    }
    case 'div': return C.div(evaluateComplex(node.num, env), evaluateComplex(node.den, env));
    case 'neg': return C.neg(evaluateComplex(node.arg, env));
    case 'pow': {
      const b = evaluateComplex(node.base, env);
      const e = evaluateComplex(node.exp, env);
      if (e.im === 0 && Number.isInteger(e.re) && Math.abs(e.re) <= 1e6) {
        return C.powInt(b, e.re);
      }
      if (b.im === 0 && b.re >= 0) {
        if (b.re === 0) return e.re > 0 ? { re: 0, im: 0 } : { re: NaN, im: NaN };
        return { re: Math.pow(b.re, e.re), im: 0 };
      }
      return C.pow(b, e);
    }
    case 'call': return callComplex(node.name, node.args.map((a) => evaluateComplex(a, env)));
    case 'factorial': return gammaComplex(C.add(evaluateComplex(node.arg, env), C.ONE));
    case 'percent': return C.div(evaluateComplex(node.arg, env), { re: 100, im: 0 });
    case 'degree': return C.mul(evaluateComplex(node.arg, env), { re: Math.PI / 180, im: 0 });
    default: return { re: NaN, im: NaN };
  }
}

function rationalExponentIsInteger(e) {
  return R.isInteger(e);
}

function realPow(base, expNode, env) {
  const e = evaluateExact(expNode, env);
  if (e !== null) {
    if (R.isInteger(e)) {
      if (R.isZero(base) && e.n < 0n) return NaN;
      if (e.n > 10000n || e.n < -10000n) return NaN;
      return Math.pow(base, R.toNumber(e));
    }
    // Rational exponent p/q: allow odd-denominator real roots of negatives.
    if (base < 0) {
      if (e.d % 2n === 0n) return NaN;
      if (e.d > 1000n) return NaN;
      const magnitude = Math.pow(-base, Number(e.n) / Number(e.d));
      return e.n % 2n === 0n ? magnitude : -magnitude;
    }
    if (base === 0) return e.n > 0n ? 0 : NaN;
    return Math.pow(base, Number(e.n) / Number(e.d));
  }
  const ev = evaluateReal(expNode, env);
  if (!Number.isFinite(ev)) return NaN;
  if (base < 0) {
    if (Number.isInteger(ev)) return Math.pow(base, ev);
    return NaN;
  }
  if (base === 0) return ev > 0 ? 0 : NaN;
  return Math.pow(base, ev);
}

/** Evaluate over the reals; domain violations return NaN. */
export function evaluateReal(node, env = {}) {
  if (!isNode(node)) return NaN;
  switch (node.type) {
    case 'num': return R.toNumber(node.value);
    case 'var': {
      const v = env[node.name];
      if (typeof v === 'number') return v;
      if (R.isRational(v)) return R.toNumber(v);
      if (v && typeof v === 'object' && 're' in v) return v.im === 0 ? v.re : NaN;
      return NaN;
    }
    case 'const': {
      if (node.name === 'pi') return Math.PI;
      if (node.name === 'e') return Math.E;
      return NaN;
    }
    case 'add': {
      let s = 0;
      for (const a of node.args) s += evaluateReal(a, env);
      return s;
    }
    case 'mul': {
      let p = 1;
      for (const a of node.args) p *= evaluateReal(a, env);
      return p;
    }
    case 'div': {
      const b = evaluateReal(node.den, env);
      const a = evaluateReal(node.num, env);
      return b === 0 ? NaN : a / b;
    }
    case 'neg': return -evaluateReal(node.arg, env);
    case 'pow': return realPow(evaluateReal(node.base, env), node.exp, env);
    case 'call': {
      const args = node.args.map((a) => evaluateReal(a, env));
      const a0 = args[0];
      const n = args.length;
      switch (node.name) {
        case 'sin': return Math.sin(a0);
        case 'cos': return Math.cos(a0);
        case 'tan': return Math.tan(a0);
        case 'cot': return 1 / Math.tan(a0);
        case 'sec': return 1 / Math.cos(a0);
        case 'csc': return 1 / Math.sin(a0);
        case 'sinh': return Math.sinh(a0);
        case 'cosh': return Math.cosh(a0);
        case 'tanh': return Math.tanh(a0);
        case 'coth': return 1 / Math.tanh(a0);
        case 'sech': return 1 / Math.cosh(a0);
        case 'csch': return 1 / Math.sinh(a0);
        case 'asin': case 'arcsin': return Math.abs(a0) <= 1 ? Math.asin(a0) : NaN;
        case 'acos': case 'arccos': return Math.abs(a0) <= 1 ? Math.acos(a0) : NaN;
        case 'atan': case 'arctan': return Math.atan(a0);
        case 'acot': case 'arccot': return Math.atan(1 / a0);
        case 'asec': case 'arcsec': return Math.abs(a0) >= 1 ? Math.acos(1 / a0) : NaN;
        case 'acsc': case 'arccsc': return Math.abs(a0) >= 1 ? Math.asin(1 / a0) : NaN;
        case 'asinh': case 'arcsinh': return Math.asinh(a0);
        case 'acosh': case 'arccosh': return a0 >= 1 ? Math.acosh(a0) : NaN;
        case 'atanh': case 'arctanh': return Math.abs(a0) < 1 ? Math.atanh(a0) : NaN;
        case 'exp': return Math.exp(a0);
        case 'ln': return a0 > 0 ? Math.log(a0) : NaN;
        case 'log': {
          if (n === 1) return a0 > 0 ? Math.log(a0) : NaN;
          if (n === 2) return a0 > 0 && args[1] > 0 && args[1] !== 1 ? Math.log(a0) / Math.log(args[1]) : NaN;
          return NaN;
        }
        case 'log10': return a0 > 0 ? Math.log10(a0) : NaN;
        case 'log2': return a0 > 0 ? Math.log2(a0) : NaN;
        case 'sqrt': return a0 >= 0 ? Math.sqrt(a0) : NaN;
        case 'cbrt': return Math.cbrt(a0);
        case 'root': {
          if (n !== 2) return NaN;
          const degree = args[0];
          if (!Number.isInteger(degree) || degree <= 0) return NaN;
          const x = args[1];
          if (x < 0) return degree % 2 === 1 ? -Math.pow(-x, 1 / degree) : NaN;
          return Math.pow(x, 1 / degree);
        }
        case 'abs': return Math.abs(a0);
        case 'floor': return Math.floor(a0);
        case 'ceil': case 'ceiling': return Math.ceil(a0);
        case 'round': return Math.round(a0);
        case 'sign': case 'sgn': return Math.sign(a0);
        case 'factorial': {
          if (!Number.isInteger(a0) || a0 < 0 || a0 > 170) return NaN;
          let r = 1;
          for (let i = 2; i <= a0; i += 1) r *= i;
          return r;
        }
        case 'gamma': return gammaComplex({ re: a0, im: 0 }).re;
        case 'nCr': case 'nPr': {
          if (n !== 2) return NaN;
          const N = args[0];
          const K = args[1];
          if (!Number.isInteger(N) || !Number.isInteger(K) || K < 0 || N < 0 || K > N) return NaN;
          if (node.name === 'nCr') {
            let r = 1;
            for (let i = 1; i <= Math.min(K, N - K); i += 1) r = (r * (N - K + i)) / i;
            return Math.round(r);
          }
          let r = 1;
          for (let i = 0; i < K; i += 1) r *= N - i;
          return r;
        }
        case 'gcd': case 'lcm': {
          if (n !== 2 || !Number.isInteger(args[0]) || !Number.isInteger(args[1])) return NaN;
          const g = (a, b) => (b === 0 ? Math.abs(a) : g(b, a % b));
          if (node.name === 'gcd') return g(args[0], args[1]);
          return Math.abs(args[0] * args[1]) / (g(args[0], args[1]) || 1);
        }
        case 'mod': {
          if (n !== 2 || args[1] === 0) return NaN;
          return ((args[0] % args[1]) + args[1]) % args[1];
        }
        case 'min': return Math.min(...args);
        case 'max': return Math.max(...args);
        default: return NaN;
      }
    }
    case 'factorial': {
      const a = evaluateReal(node.arg, env);
      if (!Number.isInteger(a) || a < 0 || a > 170) return NaN;
      let r = 1;
      for (let i = 2; i <= a; i += 1) r *= i;
      return r;
    }
    case 'percent': return evaluateReal(node.arg, env) / 100;
    case 'degree': return evaluateReal(node.arg, env) * (Math.PI / 180);
    default: return NaN;
  }
}

export default {
  NODE_TYPES, CONSTANTS, isNode, num, int, rationalNode, variable, constant, PI, E, IMAG,
  isNum, numValue, add, addList, mul, mulList, neg, sub, div, pow, call, factorial, percent,
  degree, childrenOf, walk, freeVariables, hasConstant, hasFunction, functionsUsed, nodeKey,
  nodeEquals, cloneNode, substitute, rewriteFirst, expandAlgebraic, evaluateExact, evaluateComplex, evaluateReal,
};
