import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parse,
  simplify,
  expand,
  factor,
  partialFractions,
  substitute,
  evaluate,
  toLatex,
  toText,
  exprKey,
  sub,
  mul,
  add,
  pow,
  func,
  num,
  sym,
  Rational,
  Q,
  ZERO,
} from '../../app/js/core/cas/index.js';

function makeRng(seed) {
  let a = seed >>> 0;
  return () => {
    a += 0x6d2b79f5;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const pick = (rng, arr) => arr[Math.floor(rng() * arr.length) % arr.length];

function isZeroExpr(expr) {
  const s = simplify(expr);
  return s.type === 'num' && s.value.isZero();
}

function genExpr(rng, depth) {
  if (depth <= 0 || rng() < 0.32) {
    const kind = rng();
    if (kind < 0.45) {
      const n = Math.floor(rng() * 11) - 5;
      const d = pick(rng, [1, 1, 2, 3, 4]);
      return num(new Rational(BigInt(n), BigInt(d)));
    }
    if (kind < 0.95) return sym(pick(rng, ['x', 'y', 'z', 'a', 'b', 'theta']));
    return sym(pick(rng, ['pi', 'e']));
  }
  const op = rng();
  if (op < 0.22) return add(genExpr(rng, depth - 1), genExpr(rng, depth - 1));
  if (op < 0.38) return mul(genExpr(rng, depth - 1), genExpr(rng, depth - 1));
  if (op < 0.48) {
    const right = genExpr(rng, depth - 1);
    try {
      return mul(genExpr(rng, depth - 1), pow(right, num(-1)));
    } catch {
      return right;
    }
  }
  if (op < 0.62) {
    const exp = pick(rng, [-2, -1, 2, 3, 1 / 2]);
    const base = genExpr(rng, depth - 1);
    try {
      return pow(base, num(exp));
    } catch {
      return base;
    }
  }
  if (op < 0.72) return func('sin', genExpr(rng, depth - 1));
  if (op < 0.80) return func('cos', genExpr(rng, depth - 1));
  if (op < 0.86) return func('ln', genExpr(rng, depth - 1));
  if (op < 0.92) return func('exp', genExpr(rng, depth - 1));
  if (op < 0.96) return func('abs', genExpr(rng, depth - 1));
  return func('factorial', genExpr(rng, depth - 1));
}

test('property: generated expressions round-trip through toText and toLatex', () => {
  const rng = makeRng(0xc0ffee);
  let checked = 0;
  for (let i = 0; i < 120; i += 1) {
    let e;
    try {
      e = genExpr(rng, 3);
    } catch {
      continue;
    }
    const text = toText(e);
    const fromText = parse(text);
    if (exprKey(fromText) !== exprKey(e)) {
      assert.ok(isZeroExpr(sub(fromText, e)), `text round-trip: ${text} -> ${toText(fromText)} vs ${toText(e)}`);
    }
    const latex = toLatex(e);
    const fromLatex = parse(latex);
    if (exprKey(fromLatex) !== exprKey(e)) {
      assert.ok(isZeroExpr(sub(fromLatex, e)), `latex round-trip: ${latex} -> ${toText(fromLatex)} vs ${toText(e)}`);
    }
    checked += 1;
  }
  assert.ok(checked > 80, `checked only ${checked} generated expressions`);
});

test('property: factoring expanded random univariate products recovers the factors', () => {
  const rng = makeRng(0x5eed1234);
  for (let trial = 0; trial < 24; trial += 1) {
    const degree = 2 + Math.floor(rng() * 4); // up to 5 linear factors
    let product = num(1);
    const roots = [];
    for (let i = 0; i < degree; i += 1) {
      const r = Math.floor(rng() * 9) - 4;
      roots.push(r);
      const linear = add(sym('x'), num(-r));
      product = mul(product, linear);
    }
    const scalar = pick(rng, [1, 1, 2, -1, 3]);
    product = mul(num(scalar), product);
    const expanded = expand(product);
    const factored = factor(expanded);
    assert.ok(isZeroExpr(sub(factored, product)), `factor(expand(${toText(product)})) = ${toText(factored)}`);
    // Evaluate at a sample point to catch sign/constant mistakes independently.
    for (const x of [-2, 0, 3]) {
      assert.equal(
        evaluate(factored, { x }).toString(),
        evaluate(product, { x }).toString(),
        `trial ${trial} x=${x}: ${toText(product)} vs ${toText(factored)}`,
      );
    }
  }
});

test('property: factoring expanded products with irreducible quadratics', () => {
  const rng = makeRng(0x1234abcd);
  for (let trial = 0; trial < 16; trial += 1) {
    const a = 1 + Math.floor(rng() * 4);
    const b = -3 + Math.floor(rng() * 7);
    const c = 1 + Math.floor(rng() * 6);
    const quad = add(add(pow(sym('x'), num(2)), mul(num(b), sym('x'))), num(c > 0 ? c : 1));
    const linearRoot = Math.floor(rng() * 7) - 3;
    const linear = add(mul(num(a), sym('x')), num(-a * linearRoot));
    const product = mul(quad, linear);
    const expanded = expand(product);
    const factored = factor(expanded);
    assert.ok(isZeroExpr(sub(factored, product)), `factor mismatch: ${toText(factored)} vs ${toText(product)}`);
  }
});

test('property: partial fractions of random proper rational functions sum back', () => {
  const rng = makeRng(0xfeedbeef);
  for (let trial = 0; trial < 12; trial += 1) {
    const r1 = Math.floor(rng() * 7) - 3;
    const r2 = r1 + 1 + Math.floor(rng() * 4);
    const b = -2 + Math.floor(rng() * 5);
    const c = 1 + Math.floor(rng() * 5);
    const denom = mul(add(sym('x'), num(-r1)), add(sym('x'), num(-r2)));
    const quadDen = add(add(pow(sym('x'), num(2)), mul(num(b), sym('x'))), num(c));
    const numerator = add(mul(num(1 + Math.floor(rng() * 4)), sym('x')), num(Math.floor(rng() * 7) - 3));
    for (const den of [denom, quadDen, mul(denom, add(sym('x'), num(-r1)))]) {
      let expr;
      try {
        expr = mul(numerator, pow(den, num(-1)));
      } catch {
        continue;
      }
      const pf = partialFractions(expr);
      assert.ok(isZeroExpr(sub(expr, pf)), `partial fraction mismatch for ${toText(expr)} -> ${toText(pf)}`);
    }
  }
});

test('property: exact evaluation agrees with floating evaluation on rational points', () => {
  const rng = makeRng(42);
  for (let trial = 0; trial < 30; trial += 1) {
    let e;
    try {
      e = genExpr(rng, 2);
    } catch {
      continue;
    }
    const env = { x: '3/2', y: '-2', z: '1/3', a: '5', b: '-1/4', theta: '7/5' };
    let exact;
    try {
      exact = evaluate(e, env);
    } catch {
      continue;
    }
    const numericEnv = Object.fromEntries(Object.entries(env).map(([k, v]) => [k, Rational.parse(v).toNumber()]));
    let approx;
    try {
      approx = evaluateFloat(e, numericEnv);
    } catch {
      continue;
    }
    if (!Number.isFinite(approx)) continue;
    assert.ok(Math.abs(exact.toNumber() - approx) < 1e-8 * Math.max(1, Math.abs(approx)), `${toText(e)}: ${exact} vs ${approx}`);
  }
});

function evaluateFloat(expr, env) {
  const map = new Map(Object.entries(env));
  const ev = (node) => {
    switch (node.type) {
      case 'num': return node.value.toNumber();
      case 'sym':
        if (node.name === 'pi') return Math.PI;
        if (node.name === 'e') return Math.E;
        if (map.has(node.name)) return map.get(node.name);
        throw new Error('unknown');
      case 'add': return node.terms.reduce((a, t) => a + ev(t), 0);
      case 'mul': return node.factors.reduce((a, f) => a * ev(f), 1);
      case 'pow': return Math.pow(ev(node.base), ev(node.exp));
      case 'func':
        if (node.name === 'sin') return Math.sin(ev(node.args[0]));
        if (node.name === 'cos') return Math.cos(ev(node.args[0]));
        if (node.name === 'ln') return Math.log(ev(node.args[0]));
        if (node.name === 'exp') return Math.exp(ev(node.args[0]));
        if (node.name === 'abs') return Math.abs(ev(node.args[0]));
        if (node.name === 'factorial') {
          const n = ev(node.args[0]);
          if (!Number.isInteger(n) || n < 0 || n > 170) throw new Error('factorial');
          let acc = 1;
          for (let i = 2; i <= n; i += 1) acc *= i;
          return acc;
        }
        throw new Error('func');
      default: throw new Error('node');
    }
  };
  return ev(expr);
}
