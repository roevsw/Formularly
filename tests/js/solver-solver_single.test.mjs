import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { solve, solveEquation, solvePolynomial, solveNumeric, verifySolution } from '../../app/js/core/solver/index.js';
import { parseEquation, parseProblem } from '../../app/js/core/solver/parser.js';
import * as A from '../../app/js/core/solver/ast.js';
import * as R from '../../app/js/core/solver/rational.js';

const fixtures = JSON.parse(fs.readFileSync(new URL('../fixtures/solve-cases.json', import.meta.url), 'utf8'));

function checkResultShape(r) {
  assert.equal(typeof r.ok, 'boolean');
  if (!r.ok) return;
  for (const key of ['tool', 'type', 'status', 'solutions', 'solutions_latex', 'steps', 'verified', 'summary', 'latex']) {
    assert.ok(key in r, `missing result field ${key}`);
  }
  assert.ok(Array.isArray(r.solutions));
  assert.ok(Array.isArray(r.solutions_latex));
  assert.ok(Array.isArray(r.steps));
  for (const s of r.steps) {
    assert.equal(typeof s.rule, 'string');
    assert.ok(s.rule.length > 0);
    assert.equal(typeof s.detail, 'string');
    assert.equal(typeof s.latex, 'string');
    // Step details are plain prose, never raw LaTeX commands.
    assert.ok(!s.detail.includes('\\'), `raw LaTeX in step detail: ${s.detail}`);
  }
  assert.equal(typeof r.verified, 'boolean');
}

test('reference equation fixtures', () => {
  for (const c of fixtures.equations) {
    const r = solve(c.input);
    checkResultShape(r);
    assert.equal(r.ok, true, `${c.input}: ${r.error}`);
    assert.equal(r.status, c.status, c.input);
    assert.deepEqual(r.solutions, c.solutions ?? [], c.input);
    if (c.summary) assert.equal(r.summary, c.summary, c.input);
    if (c.latex) assert.equal(r.latex, c.latex, c.input);
    if (c.method) assert.equal(r.method, c.method, c.input);
    if (c.multiplicities) {
      assert.deepEqual(r.solution_details.map((d) => d.multiplicity), c.multiplicities, c.input);
    }
    if (r.solutions.length > 0) assert.equal(r.verified, true, `${c.input} should verify`);
  }
});

test('acceptance: x^2 - 5x + 6 = 0 with worked steps', () => {
  const r = solve('x^2-5x+6=0');
  assert.equal(r.ok, true);
  assert.equal(r.type, 'single');
  assert.equal(r.variable, 'x');
  assert.equal(r.status, 'solved');
  assert.deepEqual(r.solutions, ['2', '3']);
  assert.deepEqual(r.solutions_latex, ['2', '3']);
  assert.deepEqual(r.solutions_exact, ['2', '3']);
  assert.equal(r.summary, 'x = 2, 3');
  assert.equal(r.latex, 'x = 2, x = 3');
  assert.equal(r.verified, true);
  assert.equal(r.method, 'quadratic-formula');
  const rules = r.steps.map((s) => s.rule);
  for (const expected of ['Write in standard form', 'Identify coefficients', 'Compute the discriminant', 'Apply the quadratic formula', 'Factor the quadratic', 'State solutions', 'Check']) {
    assert.ok(rules.includes(expected), `missing step ${expected}`);
  }
  const disc = r.steps.find((s) => s.rule === 'Compute the discriminant');
  assert.equal(disc.latex, '\\Delta = 1');
  assert.match(disc.detail, /Δ = b² − 4ac/);
  assert.equal(r.solution_details[0].numeric.re, 2);
  assert.equal(r.solution_details[1].numeric.re, 3);
  assert.ok(r.solutions_numeric.every((z) => z.im === 0));
});

test('linear equations are exact', () => {
  const r = solve('2x+3=7');
  assert.equal(r.method, 'linear');
  assert.deepEqual(r.solutions, ['2']);
  assert.ok(r.steps.some((s) => s.rule === 'Divide by the coefficient'));
  const frac = solve('x/3 + 1/6 = 1/2');
  assert.deepEqual(frac.solutions, ['1']);
  assert.equal(frac.latex, 'x = 1');
  const dec = solve('0.1x + 0.2 = 0.3');
  assert.deepEqual(dec.solutions, ['1']);
  assert.equal(dec.status, 'solved');
  const neg = solve('-2x = 6');
  assert.deepEqual(neg.latex, 'x = -3');
});

test('quadratic branches: repeated, complex, irrational and negative leading coefficient', () => {
  const repeated = solve('x^2-2x+1=0');
  assert.deepEqual(repeated.solutions, ['1']);
  assert.equal(repeated.solution_details[0].multiplicity, 2);
  assert.ok(repeated.steps.some((s) => /repeated real solution/.test(s.detail)));

  const complex = solve('x^2+2x+5=0');
  assert.deepEqual(complex.solutions, ['-1 - 2i', '-1 + 2i']);
  assert.equal(complex.latex, 'x = -1 - 2i, x = -1 + 2i');
  assert.equal(complex.status, 'solved');

  const radicalComplex = solve('x^2+3x+5=0');
  assert.deepEqual(radicalComplex.solutions, ['(-3 - i*sqrt(11))/2', '(-3 + i*sqrt(11))/2']);
  assert.equal(radicalComplex.latex, 'x = \\frac{-3 - i\\sqrt{11}}{2}, x = \\frac{-3 + i\\sqrt{11}}{2}');

  const neg = solve('-x^2+5x-6=0');
  assert.deepEqual(neg.solutions, ['2', '3']);
  assert.ok(neg.steps[0].detail.includes('multiply by −1'));
  const sq = solve('x^2-2=0');
  assert.equal(sq.latex, 'x = -\\sqrt{2}, x = \\sqrt{2}');
  const sq2 = solve('x^2+2x-1=0');
  assert.deepEqual(sq2.solutions, ['-1 - sqrt(2)', '-1 + sqrt(2)']);
  const perf = solve('4x^2-4x+1=0');
  assert.deepEqual(perf.solutions, ['1/2']);
});

test('higher-degree exact strategies', () => {
  const cubic = solve('x^3-6x^2+11x-6=0');
  assert.equal(cubic.method, 'rational-root-theorem');
  assert.deepEqual(cubic.solutions, ['1', '2', '3']);
  assert.ok(cubic.steps.some((s) => s.rule === 'Apply the rational root theorem'));

  const mult = solve('x^3-3x+2=0');
  assert.deepEqual(mult.solutions, ['-2', '1']);
  assert.deepEqual(mult.solution_details.map((d) => d.multiplicity), [1, 2]);

  const quartic = solve('x^4+4=0');
  assert.equal(quartic.method, 'quartic-factorisation');
  assert.deepEqual(quartic.solutions, ['-1 - i', '-1 + i', '1 - i', '1 + i']);

  const cyclo = solve('x^4+x^2+1=0');
  assert.deepEqual(cyclo.solutions, ['(-1 - i*sqrt(3))/2', '(-1 + i*sqrt(3))/2', '(1 - i*sqrt(3))/2', '(1 + i*sqrt(3))/2']);

  const sq = solve('x^4+2x^2+1=0');
  assert.deepEqual(sq.solutions, ['-i', 'i']);
  assert.deepEqual(sq.solution_details.map((d) => d.multiplicity), [2, 2]);

  const sq2 = solve('x^4-4x^2+4=0');
  assert.deepEqual(sq2.solutions, ['-sqrt(2)', 'sqrt(2)']);
  assert.deepEqual(sq2.solution_details.map((d) => d.multiplicity), [2, 2]);

  const sixth = solve('x^6-1=0');
  assert.equal(sixth.solutions.length, 6);
  assert.ok(sixth.solutions.includes('-1') && sixth.solutions.includes('1'));
  assert.equal(sixth.status, 'solved');
});

test('irreducible higher-degree polynomials fall back to numeric roots', () => {
  const r = solve('x^5-x-1=0');
  assert.equal(r.ok, true);
  assert.equal(r.status, 'approximate');
  assert.equal(r.solutions.length, 5);
  assert.equal(r.verified, true);
  const eq = parseEquation('x^5-x-1=0');
  const diff = A.sub(eq.lhs, eq.rhs);
  for (const z of r.solutions_numeric) {
    const val = A.evaluateComplex(diff, { x: z });
    assert.ok(Math.hypot(val.re, val.im) < 1e-5, `residual too large for ${JSON.stringify(z)}`);
  }
  assert.equal(r.solution_details.filter((d) => d.exact).length, 0);
  const cubic = solve('x^3-x-2=0');
  assert.equal(cubic.solutions.length, 3);
  assert.equal(cubic.solutions_numeric.filter((z) => Math.abs(z.im) < 1e-9).length, 1);
  const cube = solve('x^3-2=0');
  assert.equal(cube.solutions.length, 3);
  assert.ok(cube.solutions_numeric.some((z) => Math.abs(z.im) < 1e-9 && Math.abs(z.re - Math.cbrt(2)) < 1e-6));
  // A numeric root that happens to be rational is promoted and verified.
  const rat = solve('x^3-6x^2+11x-6=0');
  assert.equal(rat.status, 'solved');
});

test('rational equations and extraneous roots', () => {
  const r = solve('1/(x-1)=2');
  assert.deepEqual(r.solutions, ['3/2']);
  assert.equal(r.method, 'rational-equation');
  assert.ok(r.steps.some((s) => s.rule === 'State the domain restriction'));

  const ext = solve('(x^2-1)/(x-1)=2');
  assert.equal(ext.status, 'no_solution');
  assert.equal(ext.extraneous.length, 1);
  assert.equal(ext.extraneous[0].value, '1');
  assert.match(ext.extraneous[0].reason, /denominator/);
  assert.match(ext.summary, /No solution/);
  assert.ok(ext.steps.some((s) => s.rule === 'Reject excluded values'));

  const golden = solve('1/x + 1/(x+1) = 1');
  assert.deepEqual(golden.solutions, ['(1 - sqrt(5))/2', '(1 + sqrt(5))/2']);
  assert.equal(golden.verified, true);
  const inf = solve('1/(x-1) + 1/(x+1) = 2/(x^2-1)');
  assert.equal(inf.status, 'no_solution');
  assert.ok(inf.steps.some((s) => /2 = 0/.test(s.detail)));
});

test('radical equations verify candidates and reject extraneous roots', () => {
  const r = solve('sqrt(2x+3)=x');
  assert.deepEqual(r.solutions, ['3']);
  assert.equal(r.verified, true);
  assert.ok(r.extraneous.some((e) => e.value === '-1'));

  const r2 = solve('sqrt(x+3)=x-1');
  assert.deepEqual(r2.solutions, ['(3 + sqrt(17))/2']);
  assert.equal(r2.latex, 'x = \\frac{3 + \\sqrt{17}}{2}');
  assert.ok(r2.extraneous.some((e) => e.value === '(3 - sqrt(17))/2'));

  const two = solve('sqrt(x+1) - sqrt(x-1) = 1');
  assert.deepEqual(two.solutions, ['5/4']);

  const none = solve('sqrt(x) = -1');
  assert.equal(none.status, 'no_solution');
  assert.ok(none.extraneous.length >= 1);

  const sq = solve('sqrt(x) = x - 2');
  assert.deepEqual(sq.solutions, ['4']);
  assert.ok(sq.extraneous.some((e) => e.value === '1'));

  const cbrt = solve('cbrt(x) = 2');
  assert.deepEqual(cbrt.solutions, ['8']);
  assert.equal(cbrt.status, 'solved');

  const ident = solve('sqrt(x^2) = 2');
  assert.deepEqual(ident.solutions, ['-2', '2']);
  const inf = solve('sqrt(x^2) = x');
  assert.equal(inf.status, 'infinite');
});

test('absolute value equations split into cases', () => {
  const r = solve('|x-2|=3');
  assert.deepEqual(r.solutions, ['-1', '5']);
  assert.equal(r.method, 'absolute-value-cases');
  assert.ok(r.steps.some((s) => s.rule === 'Split the absolute value'));

  assert.deepEqual(solve('|x-1|=|x+1|').solutions, ['0']);
  assert.deepEqual(solve('|x|+|x-1|=3').solutions, ['-1', '2']);
  const none = solve('|x|=-1');
  assert.equal(none.status, 'no_solution');
  const inf = solve('|x|=x');
  assert.equal(inf.status, 'infinite');
  const folded = solve('abs(-2)*x = 6');
  assert.deepEqual(folded.solutions, ['3']);
});

test('transcendental equations use verified numerical root finding', () => {
  const pow = solve('2^x=8');
  assert.deepEqual(pow.solutions, ['3']);
  assert.equal(pow.status, 'solved');
  const exp0 = solve('e^x=1');
  assert.deepEqual(exp0.solutions, ['0']);
  const ln = solve('ln(x)=2');
  assert.equal(ln.status, 'approximate');
  assert.ok(Math.abs(ln.solutions_numeric[0].re - Math.exp(2)) < 1e-7);
  assert.equal(ln.verified, true);
  const trig = solve('sin(x)=0.5', { bracket: [0, 2] });
  assert.equal(trig.solutions.length, 1);
  assert.ok(Math.abs(trig.solutions_numeric[0].re - Math.PI / 6) < 1e-9);
  assert.equal(trig.verified, true);
  const scan = solve('sin(x)=0', { range: [1, 4], samples: 200 });
  assert.ok(scan.solutions_numeric.some((z) => Math.abs(z.re - Math.PI) < 1e-7));
  const noBracket = solve('exp(x)=-1', { bracket: [-2, 2] });
  assert.equal(noBracket.status, 'no_solution');
  assert.ok(noBracket.warnings.length > 0);
});

test('identity and contradiction detection', () => {
  assert.equal(solve('x^2=x^2').status, 'identity');
  assert.equal(solve('x^2=x^2+1').status, 'no_solution');
  assert.equal(solve('2+2=4').status, 'identity');
  assert.equal(solve('2+2=5').status, 'no_solution');
  const expr = solve('x^2-5x+6');
  assert.deepEqual(expr.solutions, ['2', '3']);
  assert.equal(expr.type, 'single');
});

test('real-only mode filters complex solutions', () => {
  const r = solve('x^2+1=0', { realOnly: true });
  assert.equal(r.status, 'no_solution');
  assert.deepEqual(r.solutions, []);
  assert.equal(r.filtered_complex.length, 2);
  assert.match(r.summary, /complex/);
  assert.equal(r.verified, false);
  const r2 = solve('x^2-2=0', { realOnly: true });
  assert.equal(r2.status, 'solved');
  assert.deepEqual(r2.solutions, ['-sqrt(2)', 'sqrt(2)']);
  const r3 = solve('x^3-6x^2+11x-6=0', { realOnly: true });
  assert.deepEqual(r3.solutions, ['1', '2', '3']);
});

test('input variants and LaTeX syntax', () => {
  assert.deepEqual(solve('\\frac{1}{2}x^2 - \\frac{5}{2}x + 3 = 0').solutions, ['2', '3']);
  assert.deepEqual(solve('x²−5x+6=0').solutions, ['2', '3']);
  assert.deepEqual(solve('solve x^2-5x+6=0 for x').solutions, ['2', '3']);
  assert.deepEqual(solve('$x^2-5x+6=0$').solutions, ['2', '3']);
  assert.deepEqual(solve('$$x^2-5x+6=0$$').solutions, ['2', '3']);
  assert.deepEqual(solve('x_1^2=4').solutions, ['-2', '2']);
  assert.deepEqual(solve('x_1^2=4').latex, 'x_{1} = -2, x_{1} = 2');
  const eq = parseEquation('x^2-5x+6=0');
  assert.deepEqual(solveEquation(eq).solutions, ['2', '3']);
  assert.deepEqual(solveEquation(eq.lhs).solutions, ['2', '3']);
  const parsed = parseProblem('2x+3=7');
  assert.deepEqual(solveEquation(parsed.equation).solutions, ['2']);
});

test('errors are explicit and positioned', () => {
  const bad = solve('x^2 + * 3 = 0');
  assert.equal(bad.ok, false);
  assert.equal(bad.code, 'parse_error');
  assert.ok(bad.position >= 0);
  assert.ok(bad.snippet.includes('^'));
  const multi = solve('x + y = 1');
  assert.equal(multi.ok, false);
  assert.equal(multi.code, 'multiple_variables');
  assert.match(multi.error, /more than one variable/);
  const multi2 = solveEquation('x + y = 1', { variable: 'x' });
  assert.equal(multi2.ok, false);
  assert.equal(multi2.code, 'multiple_variables');
  const high = solve('x^100=1');
  assert.equal(high.ok, false);
  assert.equal(high.code, 'degree_too_high');
  const big = solve('10001! = 0');
  assert.equal(big.code, 'parse_error');
  const huge = solve('x^99999 = 1');
  assert.equal(huge.ok, false);
});

test('solvePolynomial direct API', () => {
  const a = solvePolynomial([6, -5, 1], { variable: 'x' });
  assert.equal(a.ok, true);
  assert.deepEqual(a.solutions, ['2', '3']);
  assert.equal(a.type, 'polynomial');
  const b = solvePolynomial([1, -5, 6], { order: 'descending' });
  assert.deepEqual(b.solutions, ['2', '3']);
  const c = solvePolynomial({ coefficients: [1, 0, 1], variable: 't' });
  assert.deepEqual(c.solutions, ['-i', 'i']);
  assert.equal(c.variable, 't');
  assert.equal(c.latex, 't = -i, t = i');
  const d = solvePolynomial('x^3 - 6x^2 + 11x - 6');
  assert.deepEqual(d.solutions, ['1', '2', '3']);
  const z = solvePolynomial([0, 0]);
  assert.equal(z.status, 'identity');
  assert.equal(z.verified, true);
  const bad = solvePolynomial([0, 0, 1, 1].map((n) => n));
  assert.equal(bad.ok, true);
  const notPoly = solvePolynomial('sin(x)');
  assert.equal(notPoly.ok, false);
  assert.equal(notPoly.code, 'not_polynomial');
  const invalid = solvePolynomial('nonsense((');
  assert.equal(invalid.ok, false);
});

test('verifySolution checks exact and floating candidates', () => {
  const exact = verifySolution('x^2-5x+6=0', 'x', 2);
  assert.equal(exact.ok, true);
  assert.equal(exact.valid, true);
  assert.equal(exact.exact, true);
  const invalid = verifySolution('x^2-5x+6=0', 'x', 4);
  assert.equal(invalid.valid, false);
  assert.equal(invalid.residual, 2);
  const frac = verifySolution('2x+3=7', 'x', '2');
  assert.equal(frac.valid, true);
  const complex = verifySolution('x^2+1=0', 'x', 'i');
  assert.equal(complex.valid, true);
  const approx = verifySolution('sin(x)=0.5', 'x', Math.PI / 6);
  assert.equal(approx.valid, true);
  const bad = verifySolution('x = @', 'x', 1);
  assert.equal(bad.ok, false);
});

test('results are JSON-serializable', () => {
  for (const input of ['x^2-5x+6=0', 'x^3-x-2=0', '2^x=8', '|x-2|=3', '2x+y=5, x-y=1']) {
    const r = solve(input);
    const json = JSON.stringify(r);
    assert.ok(json.length > 20);
    assert.deepEqual(JSON.parse(json), r);
  }
});

test('no-root numeric searches explain their search interval', () => {
  const r = solve('sin(x)=2');
  assert.equal(r.status, 'no_solution');
  assert.match(r.summary, /No sign change was found on \[-10, 10\]/);
  assert.ok(r.warnings.length > 0);
  const r2 = solve('exp(x)=-1', { bracket: [-1, 1] });
  assert.equal(r2.status, 'no_solution');
  assert.match(r2.summary, /same sign/);
});

test('user-defined functions expand before solving', () => {
  const r = solve('f(x)=5', { functions: { f: 'x^2+1' } });
  assert.equal(r.ok, true);
  assert.deepEqual(r.solutions, ['-2', '2']);
  assert.equal(r.equation_latex, '\\operatorname{f}\\left(x\\right) = 5');
  const r2 = solve('f(x+1)=6', { functions: { f: 'x^2+2' } });
  assert.deepEqual(r2.solutions, ['-3', '1']);
  const r3 = solve('f(x)=2x+1', { functions: { f: { params: ['x'], body: 'x^2' } } });
  assert.deepEqual(r3.solutions, ['1 - sqrt(2)', '1 + sqrt(2)']);
  const nested = solve('g(x)=5', { functions: { f: 'x^2', g: 'f(x)+1' } });
  assert.deepEqual(nested.solutions, ['-2', '2']);
  const identity = solve('f(2)=5', { functions: { f: 'x^2+1' } });
  assert.equal(identity.status, 'identity');
  const arity = solve('f(x)=5', { functions: { f: { params: ['x', 'y'], body: 'x+y' } } });
  assert.equal(arity.ok, false);
  assert.equal(arity.code, 'invalid_function');
  assert.match(arity.error, /expects 2 arguments/);
  const unknown = solve('h(x)=0');
  assert.equal(unknown.ok, false);
  assert.equal(unknown.code, 'unknown_function');
  assert.match(unknown.error, /Unknown function: h/);
  const check = verifySolution('f(x)=5', 'x', 2, { functions: { f: 'x^2+1' } });
  assert.equal(check.valid, true);
  assert.equal(check.exact, true);
});

test('multi-radical equations expand and verify', () => {
  assert.deepEqual(solve('sqrt(x)+sqrt(x+1)=1').solutions, ['0']);
  const r = solve('sqrt(x)+sqrt(2x+1)=1');
  assert.deepEqual(r.solutions, ['0']);
  assert.ok(r.extraneous.some((e) => e.value === '4'));
  assert.deepEqual(solve('sqrt(x-1)+sqrt(x-2)=1').solutions, ['2']);
  assert.deepEqual(solve('sqrt(x+1)+sqrt(x-1)=2').solutions, ['5/4']);
});

test('rational identities report their excluded values', () => {
  const r = solve('(x^2-4)/(x-2)=x+2');
  assert.equal(r.status, 'identity');
  assert.match(r.summary, /Identity except where x - 2 = 0/);
  const r2 = solve('1/x=1/x');
  assert.equal(r2.status, 'identity');
  assert.match(r2.summary, /x\^2 = 0/);
});

test('unicode inequalities are reported as such', () => {
  for (const src of ['x ≤ 2', 'x ≥ 1', 'x ≠ 0']) {
    const r = solve(src);
    assert.equal(r.ok, false);
    assert.equal(r.code, 'parse_error');
    assert.match(r.error, /Inequality/);
  }
});

test('identities with radicals, quotients and trigonometry are recognised', () => {
  const trig = solve('sin(x)^2+cos(x)^2=1');
  assert.equal(trig.status, 'identity');
  assert.equal(trig.verified, true);
  const same = solve('sin(x)=sin(x)');
  assert.equal(same.status, 'identity');
  const quot = solve('x/x=1');
  assert.equal(quot.status, 'identity');
  assert.match(quot.summary, /x = 0/);
  const radical = solve('sqrt(x)^2=x');
  assert.equal(radical.status, 'infinite');
  const radicalVal = solve('sqrt(x)^2=4');
  assert.deepEqual(radicalVal.solutions, ['4']);
});

test('interval solutions and complex-coefficient errors are explicit', () => {
  const step = solve('floor(x)=2');
  assert.equal(step.ok, true);
  assert.equal(step.status, 'infinite');
  assert.match(step.summary, /interval/);
  const noComplex = solve('i*x=1');
  assert.equal(noComplex.ok, false);
  assert.equal(noComplex.code, 'complex_coefficients');
  assert.match(noComplex.error, /imaginary unit i/);
  const sinMany = solve('sin(10x)=0');
  assert.ok(sinMany.solutions.length > 10);
  assert.equal(sinMany.status, 'approximate');
});
