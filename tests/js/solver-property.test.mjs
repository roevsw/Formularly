import test from 'node:test';
import assert from 'node:assert/strict';
import { solve, solveSystem, solvePolynomial, verifySolution } from '../../app/js/core/solver/index.js';
import { parseExpression } from '../../app/js/core/solver/parser.js';
import { toLatex } from '../../app/js/core/solver/latex.js';
import * as A from '../../app/js/core/solver/ast.js';
import * as R from '../../app/js/core/solver/rational.js';

function lcg(seed) {
  let state = seed >>> 0;
  return () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 0x100000000;
  };
}

function randInt(rng, lo, hi) {
  return lo + Math.floor(rng() * (hi - lo + 1));
}

test('random quadratics: solution count, reality and residuals', () => {
  const rng = lcg(20240517);
  for (let k = 0; k < 60; k += 1) {
    const a = randInt(rng, -6, 6) || 1;
    const b = randInt(rng, -9, 9);
    const c = randInt(rng, -9, 9);
    const disc = b * b - 4 * a * c;
    const r = solvePolynomial([c, b, a]);
    assert.equal(r.ok, true);
    if (disc === 0) {
      assert.equal(r.solutions.length, 1);
      assert.equal(r.solution_details[0].multiplicity, 2);
    } else {
      assert.equal(r.solutions.length, 2);
    }
    assert.equal(r.verified, true);
    for (const z of r.solutions_numeric) {
      const val = A.evaluateComplex(parseExpression(`${a}*x^2+${b}*x+${c}`), { x: z });
      const scale = Math.max(1, Math.abs(a * z.re * z.re), Math.abs(b * z.re), Math.abs(c));
      assert.ok(Math.hypot(val.re, val.im) <= 1e-7 * scale, `residual for ${a}x^2+${b}x+${c} at ${JSON.stringify(z)}`);
      const real = Math.abs(z.im) <= 1e-9;
      assert.equal(real, disc > 0 || disc === 0, `reality mismatch for ${a}x^2+${b}x+${c}`);
    }
  }
});

test('random cubics built from integer roots are solved exactly', () => {
  const rng = lcg(77123);
  for (let k = 0; k < 40; k += 1) {
    const roots = [randInt(rng, -5, 5), randInt(rng, -5, 5), randInt(rng, -5, 5)];
    // Expand (x - r1)(x - r2)(x - r3) = x^3 + b x^2 + c x + d.
    const [r1, r2, r3] = roots;
    const b = -(r1 + r2 + r3);
    const c = r1 * r2 + r1 * r3 + r2 * r3;
    const d = -r1 * r2 * r3;
    const r = solvePolynomial([d, c, b, 1]);
    assert.equal(r.ok, true);
    assert.equal(r.status, 'solved');
    assert.equal(r.verified, true);
    const unique = [...new Set(roots)].sort((p, q) => p - q);
    const gotValues = r.solution_details
      .filter((s) => s.exact)
      .map((s) => Math.round(s.numeric.re))
      .sort((p, q) => p - q);
    assert.deepEqual(gotValues, unique, `roots for ${roots.join(',')}`);
    const mults = new Map();
    for (const root of roots) mults.set(root, (mults.get(root) ?? 0) + 1);
    for (const detail of r.solution_details) {
      assert.equal(detail.multiplicity, mults.get(Math.round(detail.numeric.re)));
    }
  }
});

test('random invertible 2x2 systems are solved exactly', () => {
  const rng = lcg(998877);
  for (let k = 0; k < 30; k += 1) {
    const a = randInt(rng, -5, 5);
    const b = randInt(rng, -5, 5);
    const c = randInt(rng, -5, 5);
    const d = randInt(rng, -5, 5);
    const det = a * d - b * c;
    if (det === 0) continue;
    const px = randInt(rng, -4, 4);
    const py = randInt(rng, -4, 4);
    const e = a * px + b * py;
    const f = c * px + d * py;
    const r = solveSystem(`${a}x+${b}y=${e}, ${c}x+${d}y=${f}`);
    assert.equal(r.status, 'solved');
    assert.equal(r.solutions.length, 1);
    const sx = R.parseRational(r.solutions[0].x);
    const sy = R.parseRational(r.solutions[0].y);
    assert.equal(R.toString(sx), String(px));
    assert.equal(R.toString(sy), String(py));
    assert.equal(r.verified, true);
  }
});

test('LaTeX serialization round-trips through the parser', () => {
  const exprs = ['x^2 - 5x + 6', '(x + 1)/(x - 2)', 'sqrt(x^2 + 1)', '1/(2x + 3)', 'x^(2/3)', '|x - 1|', '2sin(x) + cos(2x)'];
  for (const src of exprs) {
    const node = parseExpression(src);
    const tex = toLatex(node);
    const back = parseExpression(tex, { latex: true });
    for (const x of [-1.25, 0.4, 2.1]) {
      const v1 = A.evaluateReal(node, { x });
      const v2 = A.evaluateReal(back, { x });
      if (Number.isNaN(v1)) assert.ok(Number.isNaN(v2), `${src} -> ${tex}`);
      else assert.ok(Math.abs(v1 - v2) < 1e-9, `${src} -> ${tex} at x=${x}: ${v1} vs ${v2}`);
    }
  }
});

test('every generated solution verifies against its equation', () => {
  const inputs = ['x^2-5x+6=0', 'x^3-6x^2+11x-6=0', 'x^4+4=0', 'sqrt(x+3)=x-1', '|x-2|=3', '2^x=8', '1/x + 1/(x+1) = 1'];
  for (const input of inputs) {
    const r = solve(input);
    assert.equal(r.ok, true);
    for (let i = 0; i < r.solutions.length; i += 1) {
      const check = verifySolution(input, r.variable, r.solution_details[i].expression);
      assert.equal(check.ok, true, `${input} :: ${r.solution_details[i].expression}`);
      assert.equal(check.valid, true, `${input} :: ${r.solution_details[i].expression}`);
    }
  }
});
