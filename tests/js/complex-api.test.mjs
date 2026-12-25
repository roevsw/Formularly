import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

import * as api from '../../app/js/core/calculator/complex/index.js';
import {
  Complex,
  Rational,
  evaluate,
  formatComplex,
  formatPolar,
  toLatex,
  tryEvaluate,
} from '../../app/js/core/calculator/complex/index.js';

const sourceFiles = ['numeric.js', 'complex.js', 'format.js', 'parse.js', 'index.js'];
const rootUrl = new URL('../../app/js/core/calculator/complex/', import.meta.url);

function readSource(name) {
  return fs.readFileSync(new URL(name, rootUrl), 'utf8');
}

test('public exports are present', () => {
  const expected = [
    'Rational', 'Complex', 'NumericError', 'DivisionByZeroError', 'ComplexError',
    'ComplexParseError', 'ComplexEvalError', 'complex', 'fromPolar', 'cis',
    'evaluate', 'tryEvaluate', 'parseComplex', 'evaluateComplex', 'parse',
    'tokenize', 'builtinFunctionNames', 'formatComplex', 'formatPolar', 'toLatex',
    'formatRational', 'formatFloat', 'terminatingDecimalString', 'fractionString',
    'exactTrigFromDegrees', 'exactPolarDegrees', 'specialSinCosDegrees',
    'bigintAbs', 'bigintGcd', 'bigintSqrt', 'bigintNthRootFloor', 'bigintBitLength',
    'isPerfectSquareBigInt', 'isPerfectNthPowerBigInt', 'decimalExponent', 'pow10',
  ];
  for (const name of expected) {
    assert.notEqual(api[name], undefined, `missing export ${name}`);
  }
});

test('source modules have no external imports or dynamic code execution', () => {
  for (const file of sourceFiles) {
    const source = readSource(file);
    assert.ok(source.includes('export '), `${file} should be an ES module`);
    assert.equal(/\beval\s*\(/.test(source), false, `${file} must not call eval`);
    assert.equal(/new\s+Function\b/.test(source), false, `${file} must not use new Function`);
    assert.equal(/\brequire\s*\(/.test(source), false, `${file} must not call require`);
    const imports = [...source.matchAll(/from\s+['"]([^'"]+)['"]/g)].map((match) => match[1]);
    for (const specifier of imports) {
      assert.ok(specifier.startsWith('./'), `${file} imports non-relative module ${specifier}`);
    }
  }
});

test('exact rectangular formatting round-trips through the parser', () => {
  const samples = [
    new Complex(new Rational(1n, 2n), new Rational(-1n, 3n)),
    new Complex(new Rational(-7n, 5n), new Rational(3n, 4n)),
    new Complex(Rational.ZERO, new Rational(-2n, 3n)),
    new Complex(new Rational(5n, 1n), Rational.ZERO),
    new Complex(Rational.ZERO, Rational.ONE),
    new Complex(new Rational(-1n, 6n), new Rational(-1n, 1n)),
    new Complex(new Rational(13n, 10n), new Rational(27n, 8n)),
  ];
  for (const z of samples) {
    const text = formatComplex(z, { exact: 'fraction' });
    const parsed = evaluate(text);
    assert.equal(parsed.exact, true, text);
    assert.ok(parsed.equals(z), `${text} should parse back to the same exact value`);
  }
});

test('polar formatting round-trips approximately in degrees and radians', () => {
  const samples = [new Complex(3, 4), new Complex(-2, 5), new Complex(0.5, -1.25), new Complex(-1, -1)];
  for (const z of samples) {
    for (const unit of ['rad', 'deg']) {
      const text = formatPolar(z, { angleUnit: unit, precision: 15 });
      const parsed = evaluate(text, { angleMode: unit });
      assert.ok(parsed.approxEquals(z, 1e-10), `${text} (${unit}) -> ${parsed}`);
    }
  }
  for (const z of samples) {
    const latex = toLatex(z, { exact: 'decimal', precision: 12 });
    assert.ok(latex.length > 0);
    assert.equal(latex.includes('$'), false);
  }
});

test('algebraic identities hold across deterministic sample points', () => {
  let seed = 123456789;
  const nextReal = () => {
    seed = (1103515245 * seed + 12345) & 0x7fffffff;
    return (seed / 0x7fffffff) * 4 - 2;
  };
  const nextImag = () => {
    seed = (1103515245 * seed + 12345) & 0x7fffffff;
    return (seed / 0x7fffffff) * 2.4 - 1.2;
  };
  for (let i = 0; i < 25; i += 1) {
    const z = Complex.fromFloat(nextReal() || 0.25, nextImag() || -0.5);
    if (z.abs() < 0.05) continue;
    assert.ok(z.sqrt().mul(z.sqrt()).approxEquals(z, 1e-11), `sqrt identity at ${z}`);
    assert.ok(z.exp().ln().approxEquals(z, 1e-10), `exp/ln identity at ${z}`);
    assert.ok(z.sin().mul(z.sin()).add(z.cos().mul(z.cos())).approxEquals(Complex.ONE, 1e-11), `trig identity at ${z}`);
    assert.ok(z.sinh().asinh().approxEquals(z, 1e-10), `asinh identity at ${z}`);
    assert.ok(z.tanh().atanh().approxEquals(z, 1e-10), `atanh identity at ${z}`);
    const n = 3 + (i % 4);
    const roots = z.roots(n);
    let sum = Complex.ZERO;
    for (const root of roots) {
      sum = sum.add(root);
      assert.ok(root.powInt(n).approxEquals(z, 1e-9), `root power at ${z}`);
    }
    assert.ok(sum.approxEquals(Complex.ZERO, 1e-9), `root sum at ${z}`);
  }
});

test('error reporting is structured for interface use', () => {
  const bad = tryEvaluate('2/(1-i+i-1)');
  assert.equal(bad.ok, false);
  assert.ok(bad.error);
  assert.equal(bad.error.code, 'ERR_DIVISION_BY_ZERO');
  assert.equal(typeof bad.error.position, 'number');
  const good = tryEvaluate('(1+i)^2');
  assert.equal(good.ok, true);
  assert.equal(good.value.equals(new Complex(0, 2)), true);
});
