import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as K from '../../app/js/core/kinetics.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const readJson = (rel) => JSON.parse(fs.readFileSync(path.join(ROOT, rel), 'utf8'));

const constants = readJson('data/kinetics_constants.json');
const fixture = readJson('tests/data/kinetics_cases.json');

function checkSubset(actual, expected, tol, where = 'result') {
  if (expected === null || typeof expected === 'string' || typeof expected === 'boolean') {
    assert.deepStrictEqual(actual, expected, `${where}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
    return;
  }
  if (typeof expected === 'number') {
    assert.equal(typeof actual, 'number', `${where}: expected a number, got ${typeof actual}`);
    const diff = Math.abs(actual - expected);
    assert.ok(diff <= tol * Math.max(1, Math.abs(actual), Math.abs(expected)), `${where}: ${actual} differs from ${expected}`);
    return;
  }
  if (Array.isArray(expected)) {
    assert.ok(Array.isArray(actual), `${where}: expected an array`);
    assert.equal(actual.length, expected.length, `${where}: array length`);
    expected.forEach((item, index) => checkSubset(actual[index], item, tol, `${where}[${index}]`));
    return;
  }
  assert.ok(actual && typeof actual === 'object', `${where}: expected an object, got ${JSON.stringify(actual)}`);
  for (const [key, value] of Object.entries(expected)) {
    assert.ok(key in actual, `${where}.${key}: missing key`);
    checkSubset(actual[key], value, tol, `${where}.${key}`);
  }
}

test('physical constants mirror data/kinetics_constants.json and CODATA 2018', () => {
  assert.deepStrictEqual(K.KINETICS_CONSTANTS, constants);
  assert.equal(K.R_J_PER_MOL_K, 8.31446261815324);
  assert.ok(Math.abs(K.R_J_PER_MOL_K - constants.constants.boltzmann_J_per_K * constants.constants.avogadro_per_mol) < 1e-20);
  assert.equal(constants.licence.startsWith('Factual physical constants'), true);
  assert.match(constants.source, /CODATA 2018/);
});

test('version and reference rate-law forms', () => {
  assert.equal(K.KINETICS_VERSION, '0.4.1.0');
  assert.deepStrictEqual(K.RATE_LAW_FORMS.map((f) => f.order), [0, 1, 2]);
  assert.equal(K.RATE_LAW_FORMS[1].halfLife, 't1/2 = ln 2 / k');
  assert.equal(K.RATE_LAW_FORMS[2].plot, '1/[A] versus t');
  for (const form of K.RATE_LAW_FORMS) {
    for (const key of ['name', 'rateLaw', 'integrated', 'linearForm', 'plot', 'slope', 'halfLife', 'unitsOfK']) {
      assert.equal(typeof form[key], 'string', key);
    }
  }
});

test('default export exposes the complete public surface', () => {
  const expected = [
    'KINETICS_VERSION', 'KINETICS_CONSTANTS', 'R_J_PER_MOL_K', 'RATE_LAW_FORMS', 'formatNumber', 'formatExponent',
    'speciesToLatex', 'kUnitForOrder', 'convertK', 'convertRate', 'parseEquation', 'rateLaw', 'evaluateRateLaw',
    'rateChangeFactor', 'averageRate', 'stoichiometricRates', 'ordersFromInitialRates', 'halfLife', 'integratedRateLaw',
    'timeToFraction', 'fitIntegratedRateLaw', 'determineOrder', 'orderFromRateData', 'orderFromHalfLives',
    'arrheniusSolve', 'arrheniusTwoPoint', 'arrheniusFit', 'catalystFactor', 'elementaryRateLaw', 'analyzeMechanism',
  ];
  for (const name of expected) {
    assert.ok(name in K.default, `default export missing ${name}`);
    assert.ok(name in K, `named export missing ${name}`);
  }
});

test('shared acceptance cases (inputs and expected values)', () => {
  assert.ok(fixture.cases.length >= 60);
  for (const testCase of fixture.cases) {
    const fn = K[testCase.function];
    assert.equal(typeof fn, 'function', testCase.name);
    let result;
    assert.doesNotThrow(() => { result = fn(testCase.input); }, testCase.name);
    const tol = testCase.tolerance ?? fixture.tolerance;
    checkSubset(result, testCase.expect, tol, testCase.name);
    assert.deepStrictEqual(JSON.parse(JSON.stringify(result)), result, `${testCase.name}: result must be JSON-serialisable`);
  }
});

test('formatting helpers produce stable numbers, exponents and LaTeX', () => {
  assert.equal(K.formatNumber(0), '0');
  assert.equal(K.formatNumber(2), '2');
  assert.equal(K.formatNumber(0.5), '0.5');
  assert.equal(K.formatNumber(5e-5, 6), '5.00000e-5');
  assert.equal(K.formatNumber(12345.678, 4), '1.235e4');
  assert.equal(K.formatNumber(-0.00012345, 3), '-0.000123');
  assert.equal(K.formatExponent(2), '2');
  assert.equal(K.formatExponent(-0.5), '-1/2');
  assert.equal(K.formatExponent(0.5), '1/2');
  assert.equal(K.formatExponent(1.5), '3/2');
  assert.equal(K.speciesToLatex('NO'), '\\mathrm{NO}');
  assert.equal(K.speciesToLatex('H2O'), '\\mathrm{H_2O}');
  assert.equal(K.speciesToLatex('C6H12O6'), '\\mathrm{C_6H_{12}O_6}');
  assert.equal(K.speciesToLatex('SO4^2-'), '\\mathrm{SO_4^{2-}}');
  assert.equal(K.speciesToLatex('NH4+'), '\\mathrm{NH_4^{+}}');
  assert.equal(K.speciesToLatex('H2O2'), '\\mathrm{H_2O_2}');
  assert.equal(K.speciesToLatex('[Fe(CN)6]3-'), '\\mathrm{[Fe(CN)_6]^{3-}}');
});

test('rate-constant units and unit conversions', () => {
  assert.equal(K.kUnitForOrder(0).symbol, 'M·s^-1');
  assert.equal(K.kUnitForOrder(1).symbol, 's^-1');
  assert.equal(K.kUnitForOrder(2).symbol, 'M^-1·s^-1');
  assert.equal(K.kUnitForOrder(1.5).symbol, 'M^(-1/2)·s^-1');
  assert.equal(K.kUnitForOrder(2, { timeUnit: 'min', concentrationUnit: 'mM' }).symbol, 'mM^-1·min^-1');
  assert.equal(K.kUnitForOrder(1, { timeUnit: 'h' }).symbol, 'h^-1');
  assert.equal(K.kUnitForOrder(1, { timeUnit: 'fortnight' }).ok, false);
  assert.equal(K.kUnitForOrder(1, { concentrationUnit: 'mol/kg' }).code, 'UNKNOWN_UNIT');
  const forward = K.convertK({ k: 0.5, order: 2, from: { timeUnit: 's', concentrationUnit: 'M' }, to: { timeUnit: 'min', concentrationUnit: 'mM' } });
  assert.equal(forward.ok, true);
  assert.ok(Math.abs(forward.value - 0.03) < 1e-12);
  const back = K.convertK({ k: forward.value, order: 2, from: { timeUnit: 'min', concentrationUnit: 'mM' }, to: { timeUnit: 's', concentrationUnit: 'M' } });
  assert.ok(Math.abs(back.value - 0.5) < 1e-12);
  const rate = K.convertRate({ rate: 0.1, from: { timeUnit: 's', concentrationUnit: 'M' }, to: { timeUnit: 'min', concentrationUnit: 'mM' } });
  assert.ok(Math.abs(rate.value - 6000) < 1e-9);
});

test('arrhenius relationships agree with direct formulas', () => {
  const R = 8.31446261815324;
  const A = 2.5e12;
  const Ea = 87.5;
  const T = 315.0;
  const expectedK = A * Math.exp(-Ea * 1000 / (R * T));
  const solved = K.arrheniusSolve({ A, Ea, T, energyUnit: 'kJ/mol' });
  assert.equal(solved.ok, true);
  assert.ok(Math.abs(solved.k - expectedK) / expectedK < 1e-10);
  const solvedEa = K.arrheniusSolve({ k: expectedK, A, T, energyUnit: 'kJ/mol' });
  assert.ok(Math.abs(solvedEa.Ea - Ea) < 1e-8);
  const solvedT = K.arrheniusSolve({ k: expectedK, A, Ea, energyUnit: 'kJ/mol' });
  assert.ok(Math.abs(solvedT.T_K - T) < 1e-7);
  const twoPoint = K.arrheniusTwoPoint({ k1: expectedK, T1: T, T2: 340, Ea, energyUnit: 'kJ/mol' });
  assert.ok(Math.abs(twoPoint.k2 - A * Math.exp(-Ea * 1000 / (R * 340))) / twoPoint.k2 < 1e-10);
  assert.ok(twoPoint.k2 > expectedK);
  const backEa = K.arrheniusTwoPoint({ k1: expectedK, T1: T, k2: twoPoint.k2, T2: 340 });
  assert.ok(Math.abs(backEa.Ea - Ea) < 1e-8);
  const kAt = (temp) => A * Math.exp(-Ea * 1000 / (R * temp));
  const fit = K.arrheniusFit({ data: [[300, kAt(300)], [315, kAt(315)], [330, kAt(330)]] });
  assert.equal(fit.ok, true);
  assert.ok(Math.abs(fit.Ea - Ea) < 1e-6);
  assert.ok(Math.abs(fit.A - A) / A < 1e-6);
});

test('integrated rate laws invert consistently across orders', () => {
  const R = (() => {
    let seed = 123456789;
    return () => {
      seed = (1103515245 * seed + 12345) % 2147483648;
      return seed / 2147483648;
    };
  })();
  for (let i = 0; i < 60; i += 1) {
    const order = i % 3 === 0 ? 0 : i % 3 === 1 ? 1 : 0.5 + 2 * R();
    const k = 0.02 + 0.5 * R();
    const c0 = 0.05 + R();
    const t = 0.1 + 4 * R();
    const forward = K.integratedRateLaw({ order, k, c0, t });
    assert.equal(forward.ok, true);
    if (forward.depleted) continue;
    const solvedT = K.integratedRateLaw({ order, k, c0, c: forward.c });
    assert.equal(solvedT.ok, true);
    assert.ok(Math.abs(solvedT.t - t) <= 1e-6 * Math.max(1, t), `order ${order}: t ${solvedT.t} vs ${t}`);
    const solvedK = K.integratedRateLaw({ order, c0, c: forward.c, t });
    assert.equal(solvedK.ok, true);
    assert.ok(Math.abs(solvedK.k - k) <= 1e-6 * Math.max(1, k), `order ${order}: k ${solvedK.k} vs ${k}`);
    const solvedC0 = K.integratedRateLaw({ order, k, c: forward.c, t });
    assert.equal(solvedC0.ok, true);
    assert.ok(Math.abs(solvedC0.c0 - c0) <= 1e-6 * Math.max(1, c0), `order ${order}: c0 ${solvedC0.c0} vs ${c0}`);
    if (forward.halfLife > 0) {
      const atHalf = K.integratedRateLaw({ order, k, c0, t: forward.halfLife });
      assert.ok(Math.abs(atHalf.c - c0 / 2) <= 1e-6 * Math.max(1, c0), `order ${order}: half-life concentration ${atHalf.c}`);
    }
  }
});

test('rate-law evaluation matches direct multiplication', () => {
  const orders = { A: 2, B: 0.5, C: -1 };
  const conc = { A: 0.15, B: 0.04, C: 0.2 };
  const k = 0.03;
  const direct = k * Math.pow(conc.A, 2) * Math.pow(conc.B, 0.5) * Math.pow(conc.C, -1);
  const res = K.evaluateRateLaw({ k, orders, concentrations: conc });
  assert.equal(res.ok, true);
  assert.ok(Math.abs(res.rate - direct) <= 1e-12 * Math.max(1, direct));
  const doubled = K.rateChangeFactor({ orders, changes: { A: 2, B: 4, C: 0.5 }, rate: direct });
  assert.ok(Math.abs(doubled.factor - 2 ** 2 * 4 ** 0.5 * 0.5 ** -1) < 1e-12);
  assert.ok(Math.abs(doubled.newRate - doubled.factor * direct) < 1e-12);
});

test('orders are recovered from synthetic initial-rate data', () => {
  const k = 0.004;
  const experiments = [];
  for (const [a, b] of [[0.10, 0.10], [0.20, 0.10], [0.40, 0.10], [0.20, 0.20], [0.20, 0.30]]) {
    experiments.push({ A: a, B: b, rate: k * a ** 1.5 * b ** 1 });
  }
  const res = K.ordersFromInitialRates({ experiments });
  assert.equal(res.ok, true);
  assert.ok(Math.abs(res.orders.A - 1.5) < 1e-9);
  assert.ok(Math.abs(res.orders.B - 1) < 1e-9);
  assert.ok(Math.abs(res.k - k) / k < 1e-9);
  assert.equal(res.method, 'ratios');
  assert.equal(res.overallOrder, 2.5);
});

test('determineOrder selects the generating order from clean data', () => {
  const make = (order, k, c0, times) => times.map((t) => {
    if (order === 0) return [t, c0 - k * t];
    if (order === 1) return [t, c0 * Math.exp(-k * t)];
    return [t, 1 / (1 / c0 + k * t)];
  });
  const times = [0, 5, 10, 15, 20];
  assert.equal(K.determineOrder({ data: make(0, 0.012, 0.30, times) }).order, 0);
  assert.equal(K.determineOrder({ data: make(1, 0.08, 0.9, times) }).order, 1);
  assert.equal(K.determineOrder({ data: make(2, 0.4, 0.5, times) }).order, 2);
  const fits = K.determineOrder({ data: make(1, 0.08, 0.9, times) });
  assert.ok(Math.abs(fits.k - 0.08) < 1e-9);
  assert.ok(Math.abs(fits.r2 - 1) < 1e-9);
  assert.deepStrictEqual(fits.fits.map((f) => f.order), [0, 1, 2]);
});

test('mechanisms combine steps, classify species and derive pre-equilibrium rate laws', () => {
  const r = K.analyzeMechanism({ steps: ['2NO ⇌ N2O2', 'N2O2 + H2 → N2O + H2O', 'N2O + H2 → N2 + H2O'], slowStep: 2 });
  assert.equal(r.ok, true);
  assert.equal(r.overall.equation, '2NO + 2H2 → 2H2O + N2');
  assert.deepStrictEqual(r.intermediates, ['N2O2', 'N2O']);
  assert.deepStrictEqual(r.catalysts, []);
  assert.equal(r.rateLaw.expression, 'rate = k_obs[NO]^2[H2]');
  assert.equal(r.rateLaw.constantFactor.text, 'k_obs = k2·K1');
  assert.equal(r.rateLaw.orders.NO, 2);
  assert.equal(r.rateLaw.orders.H2, 1);
  assert.equal(r.rateLaw.overallOrder, 3);

  const catalytic = K.analyzeMechanism({ steps: ['H2O2 + I- → H2O + IO-', 'H2O2 + IO- → H2O + O2 + I-'], slowStep: 1 });
  assert.deepStrictEqual(catalytic.catalysts, ['I-']);
  assert.deepStrictEqual(catalytic.intermediates, ['IO-']);
  assert.equal(catalytic.overall.equation, '2H2O2 → 2H2O + O2');
  assert.equal(catalytic.rateLaw.expression, 'rate = k_obs[H2O2][I-]');

  const flagged = K.analyzeMechanism({ steps: [{ equation: 'NO2 + F2 → NO2F + F', slow: true }, 'F + NO2 → NO2F'] });
  assert.equal(flagged.slowStep, 1);
  assert.equal(flagged.overall.equation, '2NO2 + F2 → 2NO2F');

  const notDerivable = K.analyzeMechanism({ steps: ['A → B', 'B + C → D'], slowStep: 2 });
  assert.equal(notDerivable.ok, true);
  assert.equal(notDerivable.rateLawDerived, false);
  assert.equal(notDerivable.rateLaw, null);
  assert.match(notDerivable.note, /steady-state/i);

  const conflicting = K.analyzeMechanism({ steps: [{ equation: 'A → B', slow: true }, { equation: 'B → C', slow: true }] });
  assert.equal(conflicting.ok, false);
  assert.equal(conflicting.code, 'INVALID_INPUT');
});

test('fractional coefficients in elementary steps are rejected', () => {
  const r = K.elementaryRateLaw({ equation: '0.5 O2 + CO -> CO2' });
  assert.equal(r.ok, false);
  assert.equal(r.code, 'PARSE_ERROR');
});

test('invalid input returns structured failures and never throws', () => {
  const badCalls = [
    () => K.parseEquation(''),
    () => K.parseEquation(42),
    () => K.rateLaw(null),
    () => K.rateLaw({}),
    () => K.rateLaw({ orders: { A: NaN } }),
    () => K.evaluateRateLaw(null),
    () => K.evaluateRateLaw({ k: -1, orders: { A: 1 }, concentrations: { A: 1 } }),
    () => K.rateChangeFactor({ orders: { A: 1 }, changes: null }),
    () => K.averageRate({ from: { t: 1, c: 1 }, to: { t: 0, c: 0 } }),
    () => K.stoichiometricRates({ reaction: 'A -> B', given: { species: 'C', rate: 1 } }),
    () => K.ordersFromInitialRates({ experiments: [] }),
    () => K.ordersFromInitialRates({ experiments: [{ A: 0.1, rate: -1 }, { A: 0.2, rate: 2 }] }),
    () => K.halfLife({ order: 2, k: 0.1 }),
    () => K.integratedRateLaw({ order: 1 }),
    () => K.integratedRateLaw({ order: -1, k: 1, c0: 1, t: 1 }),
    () => K.timeToFraction({ order: 1, k: 1, c0: 1, fraction: 2 }),
    () => K.determineOrder({ data: [[0, 1]] }),
    () => K.fitIntegratedRateLaw({ data: [[0, 1], [1, 2]] }),
    () => K.orderFromRateData({ data: [[0, 0.1], [1, 0.2]] }),
    () => K.orderFromHalfLives({ data: [[0.1, 20]] }),
    () => K.arrheniusSolve({}),
    () => K.arrheniusSolve({ A: 1e13, Ea: 100, T: -5 }),
    () => K.arrheniusTwoPoint({ k1: 1, T1: 300 }),
    () => K.arrheniusFit({ data: [[300, -1], [310, 2]] }),
    () => K.catalystFactor({ EaUncatalyzed: 80, EaCatalyzed: 100, T: 300 }),
    () => K.elementaryRateLaw({ equation: 'A ->' }),
    () => K.analyzeMechanism({ steps: [] }),
    () => K.analyzeMechanism({ steps: ['A -> B'], slowStep: 0 }),
    () => K.convertK({ k: 1, order: 1 }),
    () => K.convertRate({ rate: -1, from: { timeUnit: 's' }, to: { timeUnit: 's' } }),
  ];
  for (const call of badCalls) {
    let result;
    assert.doesNotThrow(() => { result = call(); });
    assert.equal(result.ok, false, JSON.stringify(result));
    assert.equal(typeof result.code, 'string');
    assert.equal(typeof result.error, 'string');
    assert.ok(result.error.length > 0);
  }
});

test('LaTeX output is balanced and always braces superscripts', () => {
  const latexStrings = [];
  const collect = (value) => {
    if (typeof value === 'string') {
      latexStrings.push(value);
    } else if (Array.isArray(value)) {
      value.forEach(collect);
    } else if (value && typeof value === 'object') {
      Object.values(value).forEach(collect);
    }
  };
  for (const testCase of fixture.cases) {
    const result = K[testCase.function](testCase.input);
    if (result.ok) collect(result.latex);
  }
  assert.ok(latexStrings.length >= 8);
  for (const latex of latexStrings) {
    assert.ok((latex.match(/\{/g) || []).length === (latex.match(/\}/g) || []).length, `unbalanced braces: ${latex}`);
    assert.ok(!/\^(?!\{)/.test(latex), `superscript without braces: ${latex}`);
  }
});

test('module is self-contained: no imports, eval or Function constructor', () => {
  const source = fs.readFileSync(path.join(ROOT, 'app/js/core/kinetics.js'), 'utf8');
  assert.ok(!/^\s*import\s/m.test(source), 'module should not import other modules');
  assert.ok(!/\beval\s*\(/.test(source), 'eval is not allowed');
  assert.ok(!/new\s+Function\s*\(/.test(source), 'Function constructor is not allowed');
  assert.ok(!/\brequire\s*\(/.test(source), 'CommonJS require is not allowed');
});
