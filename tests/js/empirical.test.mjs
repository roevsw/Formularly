import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as E from '../../app/js/core/empirical.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const fixtures = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures.json'), 'utf8'));
const weightsFile = JSON.parse(fs.readFileSync(path.join(ROOT, 'data/empirical-atomic-weights.json'), 'utf8'));
const sourceText = fs.readFileSync(path.join(ROOT, 'app/js/core/empirical.js'), 'utf8');
const readmeText = fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8');

const FN_MAP = {
  analyzeFormula: E.analyzeFormula,
  molarMass: E.molarMass,
  percentComposition: E.percentComposition,
  empiricalFormula: E.empiricalFormula,
  molecularFormula: E.molecularFormula,
  combustionAnalysis: E.combustionAnalysis,
  combustionEquation: E.combustionEquation,
  hydrateFormula: E.hydrateFormula,
  hydrateWaterPercent: E.hydrateWaterPercent,
  formatFormula: E.formatFormula,
  formatFormulaUnicode: E.formatFormulaUnicode,
  toLatex: E.toLatex,
};

function approxEqual(a, b, tol = 1e-5) {
  return Math.abs(a - b) <= tol * Math.max(1, Math.abs(a), Math.abs(b));
}

function assertMatches(actual, expected, label, where = '') {
  if (typeof expected === 'number') {
    assert.equal(typeof actual, 'number', `${label}: ${where} is not a number (got ${typeof actual})`);
    assert.ok(approxEqual(actual, expected), `${label}: ${where} expected ${expected}, got ${actual}`);
    return;
  }
  if (Array.isArray(expected)) {
    assert.ok(Array.isArray(actual), `${label}: ${where} should be an array`);
    assert.equal(actual.length, expected.length, `${label}: ${where} length`);
    expected.forEach((value, index) => assertMatches(actual[index], value, label, `${where}[${index}]`));
    return;
  }
  if (expected !== null && typeof expected === 'object') {
    assert.ok(actual !== null && typeof actual === 'object' && !Array.isArray(actual), `${label}: ${where} should be an object`);
    for (const [key, value] of Object.entries(expected)) {
      assert.ok(Object.prototype.hasOwnProperty.call(actual, key), `${label}: missing ${where}.${key}`);
      assertMatches(actual[key], value, label, `${where}.${key}`);
    }
    return;
  }
  assert.deepEqual(actual, expected, `${label}: ${where}`);
}

function assertSteps(result, label) {
  assert.ok(Array.isArray(result.steps) && result.steps.length > 0, `${label}: steps missing`);
  for (const step of result.steps) {
    assert.equal(typeof step.rule, 'string', `${label}: step rule`);
    assert.equal(typeof step.detail, 'string', `${label}: step detail`);
    assert.ok(step.rule.length > 0 && step.detail.length > 0, `${label}: empty step`);
  }
  assert.equal(typeof result.summary, 'string', `${label}: summary`);
  assert.equal(typeof result.latex, 'string', `${label}: latex`);
  assert.ok(result.latex.startsWith('\\ce{'), `${label}: latex wrapper`);
  JSON.stringify(result);
}

// ---------------------------------------------------------------------------
// Atomic-weight data
// ---------------------------------------------------------------------------

test('atomic-weight table contains 118 elements and matches the shared JSON file', () => {
  const symbols = Object.keys(E.ATOMIC_WEIGHTS);
  assert.equal(symbols.length, 118);
  assert.equal(weightsFile.elements.length, 118);
  assert.equal(E.DATA_SOURCE.url, weightsFile.url);
  assert.ok(weightsFile.source.includes('CIAAW'));
  assert.ok(weightsFile.source.includes('2024'));
  for (const entry of weightsFile.elements) {
    assert.equal(E.ATOMIC_WEIGHTS[entry.symbol], entry.weight, entry.symbol);
    assert.equal(E.ELEMENT_NAMES[entry.symbol], entry.name, entry.symbol);
    assert.ok(entry.weight > 0, entry.symbol);
  }
  const radioactive = weightsFile.elements.filter(e => e.radioactive).map(e => e.symbol);
  assert.deepEqual([...E.RADIOACTIVE_ELEMENTS].sort(), radioactive.sort());
  assert.equal(E.ATOMIC_WEIGHTS.H, 1.008);
  assert.equal(E.ATOMIC_WEIGHTS.C, 12.011);
  assert.equal(E.ATOMIC_WEIGHTS.O, 15.999);
  assert.equal(E.ATOMIC_WEIGHTS.Na, 22.990);
  assert.equal(E.ATOMIC_WEIGHTS.Cl, 35.45);
  assert.equal(E.ATOMIC_WEIGHTS.Ca, 40.078);
  assert.equal(Object.isFrozen(E.ATOMIC_WEIGHTS), true);
  assert.equal(Object.isFrozen(E.ELEMENT_NAMES), true);
});

// ---------------------------------------------------------------------------
// Fixture table (195 reference cases)
// ---------------------------------------------------------------------------

test('reference fixture cases', async (t) => {
  for (const [index, item] of fixtures.cases.entries()) {
    const label = item.name || `${item.fn}#${index}`;
    await t.test(label, () => {
      const fn = FN_MAP[item.fn];
      assert.equal(typeof fn, 'function', `unknown fixture function ${item.fn}`);
      const result = fn(...(item.args || []));
      const actual = ['molarMass', 'percentComposition', 'formatFormula', 'formatFormulaUnicode', 'toLatex'].includes(item.fn)
        ? { value: result }
        : result;
      assertMatches(actual, item.expect, label);
      if (!['molarMass', 'percentComposition', 'formatFormula', 'formatFormulaUnicode', 'toLatex'].includes(item.fn)) {
        assert.equal(typeof result.ok, 'boolean', `${label}: ok flag`);
        if (result.ok) assertSteps(result, label);
        else assert.equal(typeof result.error, 'string', `${label}: error text`);
        JSON.stringify(result);
      }
    });
  }
});

// ---------------------------------------------------------------------------
// Molar mass and percent composition
// ---------------------------------------------------------------------------

test('molar masses and percent composition match reference values', () => {
  assert.equal(E.molarMass('H2O'), 18.015);
  assert.equal(E.molarMass('NaCl'), 58.44);
  assert.equal(E.molarMass('CaCO3').toFixed(2), '100.09');
  assert.equal(E.molarMass('C6H12O6').toFixed(2), '180.16');
  assert.ok(approxEqual(E.molarMass('CuSO4·5H2O'), 249.677));
  const h2o = E.percentComposition('H2O');
  assert.equal(h2o.length, 2);
  assert.equal(h2o[0].symbol, 'H');
  assert.equal(h2o[0].percent.toFixed(2), '11.19');
  assert.equal(h2o[1].symbol, 'O');
  assert.equal(h2o[1].percent.toFixed(2), '88.81');
  for (const formula of ['H2O', 'CaCO3', 'CuSO4·5H2O', 'C6H12O6', '(NH4)2SO4', 'Ca(OH)2']) {
    const total = E.percentComposition(formula).reduce((sum, row) => sum + row.percent, 0);
    assert.ok(Math.abs(total - 100) < 1e-6, `${formula} percentages sum to ${total}`);
    const analysis = E.analyzeFormula(formula);
    assert.equal(analysis.ok, true);
    assert.ok(approxEqual(analysis.molar_mass, E.molarMass(formula)));
  }
});

test('molarMass and percentComposition throw FormulaError on invalid input', () => {
  assert.throws(() => E.molarMass('Xx'), err => err instanceof E.FormulaError && err.code === 'UNKNOWN_ELEMENT');
  assert.throws(() => E.molarMass('H2O('), err => err instanceof E.FormulaError && err.code === 'BRACKET_MISMATCH');
  assert.throws(() => E.molarMass(''), err => err instanceof E.FormulaError && err.code === 'EMPTY_FORMULA');
  assert.throws(() => E.percentComposition('Xx'), err => err instanceof E.FormulaError && err.code === 'UNKNOWN_ELEMENT');
});

// ---------------------------------------------------------------------------
// Formula parsing and notation
// ---------------------------------------------------------------------------

test('formula parser handles nested groups, hydrates, charges, states and isotopes', () => {
  const caoh = E.analyzeFormula('Ca(OH)2');
  assert.deepEqual(caoh.counts, { Ca: 1, O: 2, H: 2 });
  assert.equal(caoh.formula_canonical, 'Ca(OH)2');
  assert.equal(caoh.formula_unicode, 'Ca(OH)₂');
  assert.ok(approxEqual(caoh.molar_mass, 74.092));

  const alum = E.analyzeFormula('Al2(SO4)3');
  assert.deepEqual(alum.counts, { Al: 2, S: 3, O: 12 });
  assert.ok(approxEqual(alum.molar_mass, 342.132));

  const ferric = E.analyzeFormula('Fe2(SO4)3');
  assert.deepEqual(ferric.counts, { Fe: 2, S: 3, O: 12 });

  const complexSalt = E.analyzeFormula('K4[Fe(CN)6]');
  assert.deepEqual(complexSalt.counts, { K: 4, Fe: 1, C: 6, N: 6 });
  assert.ok(approxEqual(complexSalt.molar_mass, 368.345));

  const hydrate = E.analyzeFormula('CuSO4·5H2O');
  assert.deepEqual(hydrate.counts, { Cu: 1, S: 1, O: 9, H: 10 });
  assert.equal(hydrate.hydrate.water_coefficient, 5);
  assert.equal(hydrate.hydrate.salt_coefficient, 1);
  assert.equal(hydrate.formula_unicode, 'CuSO₄·5H₂O');
  assert.equal(E.analyzeFormula('CuSO4.5H2O').formula_canonical, 'CuSO4·5H2O');
  assert.equal(E.analyzeFormula('\\ce{CuSO4·5H2O}').molar_mass, E.molarMass('CuSO4·5H2O'));

  const hemi = E.analyzeFormula('2CaSO4·H2O');
  assert.deepEqual(hemi.counts, { Ca: 2, S: 2, O: 9, H: 2 });
  assert.equal(hemi.hydrate.salt_coefficient, 2);
  assert.equal(hemi.hydrate.water_coefficient, 1);
  assert.ok(approxEqual(hemi.molar_mass, 290.283));

  const states = E.analyzeFormula('AgCl(s)');
  assert.deepEqual(states.phases, ['s']);
  assert.equal(states.formula, 'AgCl');
  assert.deepEqual(E.analyzeFormula('NaCl(aq)').phases, ['aq']);
  assert.deepEqual(E.analyzeFormula('H2O(l)').phases, ['l']);

  const isotope = E.analyzeFormula('^13C');
  assert.equal(isotope.ok, true);
  assert.equal(isotope.molar_mass, 12.011);
  assert.equal(isotope.isotopes[0].mass_number, 13);
  assert.ok(isotope.warnings.length === 1);
  assert.equal(E.analyzeFormula('^13C', { isotopeMasses: { 13: 13.003355 } }).molar_mass, 13.003355);
  assert.equal(E.analyzeFormula('^{13}C', { isotopeMasses: { 13: 13.003355 } }).molar_mass, 13.003355);
});

test('charge notation is read consistently across plain, caret and braced forms', () => {
  for (const notation of ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe+2', 'Fe^{+2}']) {
    const res = E.analyzeFormula(notation);
    assert.equal(res.ok, true, notation);
    assert.equal(res.charge, 2, notation);
    assert.deepEqual(res.counts, { Fe: 1 }, notation);
    assert.equal(res.formula_canonical, 'Fe^2+', notation);
    assert.equal(res.formula_unicode, 'Fe²⁺', notation);
  }
  for (const notation of ['Fe3+', 'Fe^3+', 'Fe^{3+}']) {
    const res = E.analyzeFormula(notation);
    assert.equal(res.charge, 3, notation);
    assert.deepEqual(res.counts, { Fe: 1 }, notation);
    assert.equal(res.formula_canonical, 'Fe^3+', notation);
  }
  assert.equal(E.analyzeFormula('NH4+').charge, 1);
  assert.deepEqual(E.analyzeFormula('NH4+').counts, { N: 1, H: 4 });
  assert.equal(E.analyzeFormula('MnO4^-').charge, -1);
  assert.deepEqual(E.analyzeFormula('MnO4^-').counts, { Mn: 1, O: 4 });
  assert.equal(E.analyzeFormula('MnO4-').charge, -1);
  assert.equal(E.analyzeFormula('SO4^2-').charge, -2);
  assert.equal(E.analyzeFormula('SO42-').charge, -2);
  assert.deepEqual(E.analyzeFormula('SO42-').counts, { S: 1, O: 4 });
  assert.equal(E.analyzeFormula('[Fe(CN)6]3-').charge, -3);
  assert.deepEqual(E.analyzeFormula('[Fe(CN)6]3-').counts, { Fe: 1, C: 6, N: 6 });
  assert.equal(E.analyzeFormula('[Cu(NH3)4]2+').charge, 2);
  assert.equal(E.analyzeFormula('Cr2O72-').charge, -2);
  assert.deepEqual(E.analyzeFormula('Cr2O72-').counts, { Cr: 2, O: 7 });
  assert.equal(E.analyzeFormula('O2^2-').charge, -2);
  assert.deepEqual(E.analyzeFormula('O2^2-').counts, { O: 2 });
  assert.equal(E.analyzeFormula('Hg22+').charge, 2);
  assert.deepEqual(E.analyzeFormula('Hg22+').counts, { Hg: 2 });
  assert.equal(E.analyzeFormula('P2O74-').charge, -4);
  assert.equal(E.analyzeFormula('PO43-').charge, -3);
  assert.equal(E.analyzeFormula('CO32-').charge, -2);
});

test('formula parser reports invalid input without throwing from analyzeFormula', () => {
  const cases = [
    ['', 'EMPTY_FORMULA'],
    ['Xx', 'UNKNOWN_ELEMENT'],
    ['H2O(', 'BRACKET_MISMATCH'],
    ['Ca(OH]2', 'BRACKET_MISMATCH'],
    ['CuSO4·', 'INVALID_FORMULA'],
    ['C6H12O6)', 'BRACKET_MISMATCH'],
    ['H2O$', 'INVALID_CHARACTER'],
  ];
  for (const [input, code] of cases) {
    const res = E.analyzeFormula(input);
    assert.equal(res.ok, false, input);
    assert.equal(res.code, code, input);
    assert.equal(typeof res.error, 'string');
  }
});

test('formatFormula, formatFormulaUnicode and toLatex', () => {
  assert.equal(E.formatFormula({ C: 1, H: 2, O: 1 }), 'CH2O');
  assert.equal(E.formatFormula({ P: 2, O: 5 }), 'P2O5');
  assert.equal(E.formatFormula({ O: 5, P: 2 }, { order: 'hill' }), 'O5P2');
  assert.equal(E.formatFormula({ C: 1, H: 4 }, { order: 'empirical' }), 'CH4');
  assert.equal(E.formatFormula({ C: 6, H: 12, O: 6 }, { order: 'empirical' }), 'C6H12O6');
  assert.equal(E.formatFormula({ Cl: 1, Na: 1 }, { order: 'preserve' }), 'ClNa');
  assert.equal(E.formatFormulaUnicode('CuSO4·5H2O'), 'CuSO₄·5H₂O');
  assert.equal(E.formatFormulaUnicode('2CaSO4·H2O'), '2CaSO₄·H₂O');
  assert.equal(E.formatFormulaUnicode('Fe^2+'), 'Fe²⁺');
  assert.equal(E.formatFormulaUnicode('Ca(OH)2'), 'Ca(OH)₂');
  assert.equal(E.toLatex('MnO4^-'), '\\ce{MnO4^-}');
  assert.throws(() => E.formatFormula({ C: 1.5 }), err => err instanceof E.FormulaError && err.code === 'INVALID_COUNT');
  assert.throws(() => E.formatFormula({ Xx: 1 }), err => err instanceof E.FormulaError && err.code === 'UNKNOWN_ELEMENT');
});

// ---------------------------------------------------------------------------
// Empirical formula
// ---------------------------------------------------------------------------

test('empirical formula from percent composition, masses, moles and text', () => {
  const reference = E.empiricalFormula({ C: 40.0, H: 6.7, O: 53.3 });
  assert.equal(reference.ok, true);
  assert.equal(reference.empirical_formula, 'CH2O');
  assert.equal(reference.formula, 'CH2O');
  assert.equal(reference.formula_unicode, 'CH₂O');
  assert.equal(reference.mode, 'percent');
  assert.deepEqual(reference.counts, { C: 1, H: 2, O: 1 });
  assert.equal(reference.multiplier, 1);
  assert.ok(approxEqual(reference.empirical_mass, 30.026));
  assert.equal(reference.element_data.length, 3);
  assert.deepEqual(reference.element_data.map(d => d.count), [1, 2, 1]);
  assertSteps(reference, 'CH2O');

  const variants = [
    'C 40.0%, H 6.7%, O 53.3%',
    '40.0% C, 6.7% H, 53.3% O',
    'C: 40.0, H: 6.7, O: 53.3',
    'C 40.0% H 6.7% O 53.3%',
    'Carbon 40.0%, Hydrogen 6.7%, Oxygen 53.3%',
    '{"C":40.0,"H":6.7,"O":53.3}',
  ];
  for (const text of variants) {
    const res = E.empiricalFormula(text);
    assert.equal(res.ok, true, text);
    assert.equal(res.empirical_formula, 'CH2O', text);
  }
  for (const [input, options] of [
    [{ C: 1.20, H: 0.20, O: 1.60 }, { unit: 'g' }],
    [{ C: 1200, H: 200, O: 1600 }, { unit: 'mg' }],
    [{ C: 0.0012, H: 0.0002, O: 0.0016 }, { unit: 'kg' }],
    [{ C: 0.100, H: 0.200, O: 0.100 }, { unit: 'mol' }],
    [{ C: 100, H: 200, O: 100 }, { unit: 'mmol' }],
    [{ C: 100000, H: 200000, O: 100000 }, { unit: 'umol' }],
    [[['C', 40.0, '%'], ['H', 6.7, '%'], ['O', 53.3, '%']]],
    [[{ element: 'C', percent: 40.0 }, { element: 'H', percent: 6.7 }, { element: 'O', percent: 53.3 }]],
    [{ percent: { C: 40.0, H: 6.7, O: 53.3 } }],
    [{ masses: { C: 1.2, H: 0.2, O: 1.6 } }],
    [{ composition: { C: 40.0, H: 6.7, O: 53.3 }, unit: '%' }],
  ]) {
    const res = E.empiricalFormula(input, options || {});
    assert.equal(res.ok, true, JSON.stringify(input));
    assert.equal(res.empirical_formula, 'CH2O', JSON.stringify(input));
  }
  assert.equal(E.empiricalFormula('1.20 g C, 0.20 g H, 1.60 g O').empirical_formula, 'CH2O');
  assert.equal(E.empiricalFormula('0.100 mol C, 0.200 mol H, 0.100 mol O').empirical_formula, 'CH2O');
});

test('empirical formula covers integer multipliers and common compounds', () => {
  const cases = [
    [{ Fe: 69.94, O: 30.06 }, 'Fe2O3', 2],
    [{ P: 43.64, O: 56.36 }, 'P2O5', 2],
    [{ C: 52.14, H: 13.13, O: 34.73 }, 'C2H6O', 1],
    [{ N: 30.45, O: 69.55 }, 'NO2', 1],
    [{ N: 36.85, O: 63.15 }, 'N2O3', 2],
    [{ N: 25.94, O: 74.06 }, 'N2O5', 2],
    [{ S: 40.05, O: 59.95 }, 'SO3', 1],
    [{ Na: 39.34, Cl: 60.66 }, 'NaCl', 1],
    [{ Ca: 40.04, C: 12.00, O: 47.96 }, 'CaCO3', 1],
    [{ N: 26.17, H: 7.47, Cl: 66.36 }, 'NH4Cl', 1],
    [{ C: 92.26, H: 7.74 }, 'CH', 1],
    [{ C: 85.63, H: 14.37 }, 'CH2', 1],
    [{ C: 1.0, H: 0.1259 }, 'C2H3', 2],
    [{ C: 1.0, H: 0.1049 }, 'C4H5', 4],
    [{ C: 1.0, H: 0.252 }, 'CH3', 1],
  ];
  for (const [input, formula, multiplier] of cases) {
    const res = E.empiricalFormula(input);
    assert.equal(res.ok, true, JSON.stringify(input));
    assert.equal(res.empirical_formula, formula, JSON.stringify(input));
    assert.equal(res.multiplier, multiplier, JSON.stringify(input));
    const analysis = E.analyzeFormula(res.empirical_formula);
    assert.ok(approxEqual(analysis.molar_mass, res.empirical_mass), `${formula} mass`);
    const percentTotal = res.percent_composition.reduce((sum, row) => sum + row.percent, 0);
    assert.ok(Math.abs(percentTotal - 100) < 1e-6, `${formula} percent sum`);
  }
});

test('empirical formula invariants: scaling, unit equivalence and warnings', () => {
  const base = E.empiricalFormula({ C: 40.0, H: 6.7, O: 53.3 });
  const scaled = E.empiricalFormula({ C: 4.0, H: 0.67, O: 5.33 }, { unit: 'g' });
  assert.equal(scaled.empirical_formula, base.empirical_formula);
  assert.deepEqual(scaled.counts, base.counts);
  const moles = E.empiricalFormula({ C: 3.330280576, H: 6.646825397, O: 3.331456966 }, { unit: 'mol' });
  assert.equal(moles.empirical_formula, 'CH2O');
  const molesScale = E.empiricalFormula({ C: 0.100, H: 0.200, O: 0.100 }, { unit: 'mol' });
  const massScale = E.empiricalFormula({ C: 1.2011, H: 0.2016, O: 1.5999 }, { unit: 'g' });
  assert.equal(molesScale.empirical_formula, massScale.empirical_formula);
  const offSum = E.empiricalFormula({ C: 39.9, H: 6.7, O: 53.3 });
  assert.equal(offSum.empirical_formula, 'CH2O');
  assert.ok(offSum.warnings.length === 1);
  const approximate = E.empiricalFormula({ C: 40.0, H: 6.7, O: 53.3 }, { tolerance: 0.001, allowApproximate: true });
  assert.equal(approximate.ok, true);
  assert.equal(approximate.approximate, true);
  assert.equal(approximate.empirical_formula, 'CH2O');
  const strict = E.empiricalFormula({ C: 40.0, H: 6.7, O: 53.3 }, { tolerance: 0.001 });
  assert.equal(strict.ok, false);
  assert.equal(strict.code, 'NO_INTEGER_RATIO');
  assert.equal(strict.nearest_formula, 'CH2O');
});

test('empirical formula validation failures are explicit', () => {
  const cases = [
    ['', {}, 'EMPTY_INPUT'],
    [{}, {}, 'EMPTY_INPUT'],
    [{ Xx: 50, H: 50 }, {}, 'UNKNOWN_ELEMENT'],
    [{ C: -5, H: 105 }, {}, 'INVALID_VALUE'],
    [{ C: 0, H: 100 }, {}, 'INVALID_VALUE'],
    ['C 40 g, H 6.7%', {}, 'MIXED_UNITS'],
    ['C 40 zz, H 60 zz', {}, 'UNKNOWN_UNIT'],
    [{ C: 40, H: 6.7, O: 53.3, unit: 'zz' }, {}, 'UNKNOWN_UNIT'],
    [{ C: 1.0, H: 0.1259 }, { maxMultiplier: 1, tolerance: 0.0001 }, 'NO_INTEGER_RATIO'],
  ];
  for (const [input, options, code] of cases) {
    const res = E.empiricalFormula(input, options);
    assert.equal(res.ok, false, JSON.stringify(input));
    assert.equal(res.code, code, JSON.stringify(input));
    assert.equal(typeof res.error, 'string');
    assert.equal(res.tool, 'empirical_formula');
  }
});

// ---------------------------------------------------------------------------
// Molecular formula
// ---------------------------------------------------------------------------

test('molecular formula from empirical formula, composition and molar mass', () => {
  const glucose = E.molecularFormula('CH2O', 180.16);
  assert.equal(glucose.ok, true);
  assert.equal(glucose.empirical_formula, 'CH2O');
  assert.equal(glucose.molecular_formula, 'C6H12O6');
  assert.equal(glucose.multiplier, 6);
  assert.equal(glucose.formula_unicode, 'C₆H₁₂O₆');
  assertSteps(glucose, 'glucose');
  assert.ok(approxEqual(E.molarMass(glucose.molecular_formula), glucose.formula_mass, 1e-6));

  assert.equal(E.molecularFormula('CH', 78.11).molecular_formula, 'C6H6');
  assert.equal(E.molecularFormula('CH2O', 30.026).molecular_formula, 'CH2O');
  assert.equal(E.molecularFormula('C6H12O6', 180.156).molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula('C2H6', 30.07).molecular_formula, 'C2H6');
  assert.equal(E.molecularFormula('S8', 256.52).molecular_formula, 'S8');
  assert.equal(E.molecularFormula('O2', 31.998).molecular_formula, 'O2');
  assert.equal(E.molecularFormula('CH2O, 180.16 g/mol').molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula('CH2O', '180.16').molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula({ C: 40, H: 6.7, O: 53.3, molar_mass: 180.16 }).molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula('CH2O 180.16').molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula({ empirical_formula: 'CH2O', molar_mass: 180.16 }).molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula({ composition: { C: 40, H: 6.7, O: 53.3 }, molar_mass: 180.16 }).molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula({ C: 40, H: 6.7, O: 53.3 }, 180.16).molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula({ C: 40, H: 6.7, O: 53.3 }, { molar_mass: 180.16 }).molecular_formula, 'C6H12O6');
  assert.equal(E.molecularFormula('NO3^-', 62.004).molecular_formula, 'NO3^-');
  assert.equal(E.molecularFormula('NH4^+', 18.039).molecular_formula, 'NH4^+');
  assert.equal(E.molecularFormula('CuSO4·5H2O', 249.677).molecular_formula, 'CuSO4·5H2O');
});

test('molecular formula tolerances and failures', () => {
  const mismatch = E.molecularFormula('CH2O', 100.0);
  assert.equal(mismatch.ok, false);
  assert.equal(mismatch.code, 'MOLAR_MASS_MISMATCH');
  assert.equal(mismatch.nearest_multiplier, 3);
  assert.equal(mismatch.nearest_formula, 'C3H6O3');
  assert.ok(approxEqual(mismatch.deviation_percent, 9.922, 1e-3));
  const approx = E.molecularFormula('CH2O', 100.0, { allowApproximate: true });
  assert.equal(approx.ok, true);
  assert.equal(approx.molecular_formula, 'C3H6O3');
  assert.ok(approx.warnings.length >= 1);
  assert.equal(E.molecularFormula('CH2O', 10.0).code, 'MOLAR_MASS_TOO_SMALL');
  assert.equal(E.molecularFormula('CH2O').code, 'MOLAR_MASS_REQUIRED');
  assert.equal(E.molecularFormula('NH4^+', 36.078).code, 'CHARGE_SCALING_UNSUPPORTED');
  assert.equal(E.molecularFormula('CuSO4·5H2O', 499.354).code, 'HYDRATE_SCALING_UNSUPPORTED');
  assert.equal(E.molecularFormula('CH2O', 180.16, { tolerancePercent: 0.001 }).code, 'MOLAR_MASS_MISMATCH');
  assert.equal(E.molecularFormula('CH2O', 180.16, { tolerancePercent: 0.01 }).ok, true);
});

// ---------------------------------------------------------------------------
// Combustion analysis and combustion equations
// ---------------------------------------------------------------------------

function parseEquationSide(side) {
  const totals = {};
  for (const rawTerm of side.split(' + ')) {
    const term = rawTerm.trim();
    const match = term.match(/^(\d+)(?=[A-Z])/);
    const coefficient = match ? Number(match[1]) : 1;
    const formula = match ? term.slice(match[1].length) : term;
    const info = E.analyzeFormula(formula);
    assert.equal(info.ok, true, `could not parse equation term ${term}`);
    for (const [symbol, count] of Object.entries(info.counts)) {
      totals[symbol] = (totals[symbol] || 0) + coefficient * count;
    }
  }
  return totals;
}

function assertBalancedEquation(equation) {
  const [left, right] = equation.split(' → ');
  assert.ok(left && right, `bad equation ${equation}`);
  assert.deepEqual(parseEquationSide(left), parseEquationSide(right), equation);
}

test('combustion analysis derives formulas and checks mass balance', () => {
  const glucose = E.combustionAnalysis({ sample: 1.0, co2: 1.4657, h2o: 0.6, molar_mass: 180.16 });
  assert.equal(glucose.ok, true);
  assert.equal(glucose.empirical_formula, 'CH2O');
  assert.equal(glucose.molecular_formula, 'C6H12O6');
  assert.equal(glucose.multiplier, 6);
  assert.equal(glucose.combustion_equation, 'CH2O + O2 → CO2 + H2O');
  assert.equal(glucose.molecular_combustion_equation, 'C6H12O6 + 6O2 → 6CO2 + 6H2O');
  assertBalancedEquation(glucose.combustion_equation);
  assertBalancedEquation(glucose.molecular_combustion_equation);
  assertSteps(glucose, 'combustion glucose');
  const sum = glucose.element_masses.C + glucose.element_masses.H + glucose.element_masses.O;
  assert.ok(Math.abs(sum - glucose.sample_mass) < 1e-9);

  const methane = E.combustionAnalysis({ sample: 0.1, co2: 0.2743, h2o: 0.2246 });
  assert.equal(methane.ok, true);
  assert.equal(methane.empirical_formula, 'CH4');
  assert.equal(methane.oxygen_mass, 0);

  for (const formula of ['CH4', 'C2H6O', 'C6H12O6', 'C8H18', 'C2H2', 'C6H6', 'C12H22O11']) {
    const info = E.analyzeFormula(formula);
    const sample = 0.5000;
    const c = info.counts.C || 0;
    const h = info.counts.H || 0;
    const mCO2 = c * (E.ATOMIC_WEIGHTS.C + 2 * E.ATOMIC_WEIGHTS.O);
    const mH2O = (h / 2) * (2 * E.ATOMIC_WEIGHTS.H + E.ATOMIC_WEIGHTS.O);
    const co2 = Number((sample * mCO2 / info.molar_mass).toFixed(6));
    const h2o = Number((sample * mH2O / info.molar_mass).toFixed(6));
    const res = E.combustionAnalysis({ sample, co2, h2o, molar_mass: info.molar_mass });
    assert.equal(res.ok, true, formula);
    assert.equal(res.formula, formula, formula);
    assertBalancedEquation(res.combustion_equation);
    assertBalancedEquation(res.molecular_combustion_equation);
  }
});

test('combustion analysis options, text input and failures', () => {
  assert.equal(E.combustionAnalysis('sample 0.1000 g, CO2 0.1463 g, H2O 0.0599 g').empirical_formula, 'CH2O');
  assert.equal(E.combustionAnalysis('0.1000 g sample; 0.1463 g CO2; 0.0599 g H2O; molar mass 60.05 g/mol').molecular_formula, 'C2H4O2');
  const mg = E.combustionAnalysis({ sample: 1000, co2: 1465.7, h2o: 600, molar_mass: 180.16, unit: 'mg' });
  assert.equal(mg.molecular_formula, 'C6H12O6');
  assert.equal(mg.sample_mass, 1.0);
  const consistent = E.combustionAnalysis({ sample: 1.0, co2: 1.4657, h2o: 0.6, o2: 1.0657 });
  assert.equal(consistent.o2_check.consistent, true);
  const inconsistent = E.combustionAnalysis({ sample: 1.0, co2: 1.4657, h2o: 0.6, o2: 1.0 });
  assert.equal(inconsistent.o2_check.consistent, false);
  assert.ok(inconsistent.warnings.some(w => w.includes('O2')));
  const directO = E.combustionAnalysis({ sample: 0.1, co2: 0.1463, h2o: 0.0599, o_mass: 0.0533 });
  assert.equal(directO.oxygen_by_difference, false);
  assert.equal(directO.empirical_formula, 'CH2O');
  const failures = [
    [{ sample: 1.0, co2: 4.0, h2o: 0.5 }, 'INCONSISTENT_MASSES'],
    [{ co2: 1.0, h2o: 0.5 }, 'MISSING_SAMPLE_MASS'],
    [{ sample: 1.0 }, 'MISSING_PRODUCT_MASS'],
    [{ sample: 1.0, co2: 1.4657, h2o: 0.6, molar_mass: 100.0 }, 'MOLAR_MASS_MISMATCH'],
  ];
  for (const [input, code] of failures) {
    const res = E.combustionAnalysis(input);
    assert.equal(res.ok, false, JSON.stringify(input));
    assert.equal(res.code, code, JSON.stringify(input));
    assert.equal(res.tool, 'combustion_analysis');
  }
});

test('combustionEquation balances C/H/O fuels and rejects impossible input', () => {
  const expected = [
    ['CH4', 'CH4 + 2O2 → CO2 + 2H2O'],
    ['C2H5OH', 'C2H5OH + 3O2 → 2CO2 + 3H2O'],
    ['C6H12O6', 'C6H12O6 + 6O2 → 6CO2 + 6H2O'],
    ['C8H18', '2C8H18 + 25O2 → 16CO2 + 18H2O'],
    ['C2H2', '2C2H2 + 5O2 → 4CO2 + 2H2O'],
    ['CH2O', 'CH2O + O2 → CO2 + H2O'],
    ['C2H4O2', 'C2H4O2 + 2O2 → 2CO2 + 2H2O'],
    ['C', 'C + O2 → CO2'],
    ['H2', '2H2 + O2 → 2H2O'],
    ['C6H6', '2C6H6 + 15O2 → 12CO2 + 6H2O'],
    ['C12H22O11', 'C12H22O11 + 12O2 → 12CO2 + 11H2O'],
  ];
  for (const [formula, equation] of expected) {
    const res = E.combustionEquation(formula);
    assert.equal(res.ok, true, formula);
    assert.equal(res.equation, equation, formula);
    assertBalancedEquation(res.equation);
  }
  assert.equal(E.combustionEquation('H2O').code, 'NO_OXYGEN_CONSUMPTION');
  assert.equal(E.combustionEquation('H2O2').code, 'NO_OXYGEN_CONSUMPTION');
  assert.equal(E.combustionEquation('NaCl').code, 'UNSUPPORTED_ELEMENT');
  assert.equal(E.combustionEquation('CH4+').code, 'CHARGED_SPECIES');
});

// ---------------------------------------------------------------------------
// Hydrates
// ---------------------------------------------------------------------------

test('hydrate formula from masses, percentages and text, with water content checks', () => {
  const copper = E.hydrateFormula({ anhydrous: 'CuSO4', anhydrous_mass: 0.6393, water_mass: 0.3607 });
  assert.equal(copper.ok, true);
  assert.equal(copper.formula, 'CuSO4·5H2O');
  assert.equal(copper.salt_coefficient, 1);
  assert.equal(copper.water_coefficient, 5);
  assert.equal(copper.water_per_salt, 5);
  assert.ok(approxEqual(copper.molar_mass, 249.677));
  assert.ok(approxEqual(copper.water_percent, 36.076610981));
  assert.equal(copper.formula_unicode, 'CuSO₄·5H₂O');
  assertSteps(copper, 'hydrate copper');

  const fromPercent = E.hydrateFormula({ anhydrous: 'CuSO4', water_percent: 36.08 });
  assert.equal(fromPercent.formula, 'CuSO4·5H2O');
  assert.equal(E.hydrateFormula({ anhydrous: 'MgSO4', water_percent: 51.17 }).formula, 'MgSO4·7H2O');
  assert.equal(E.hydrateFormula({ anhydrous: 'BaCl2', anhydrous_mass: 0.85, water_mass: 0.15 }).formula, 'BaCl2·2H2O');
  const hemi = E.hydrateFormula({ anhydrous: 'CaSO4', anhydrous_mass: 0.9, water_mass: 0.0596 });
  assert.equal(hemi.formula, '2CaSO4·H2O');
  assert.equal(hemi.salt_coefficient, 2);
  assert.equal(hemi.water_coefficient, 1);
  assert.equal(hemi.water_per_salt, 0.5);
  assert.ok(approxEqual(hemi.water_percent, 6.206012753));
  assert.equal(E.hydrateFormula('CuSO4, 36.08% water').formula, 'CuSO4·5H2O');
  assert.equal(E.hydrateFormula('CuSO4: 0.6393 g anhydrous, 0.3607 g water').formula, 'CuSO4·5H2O');
  assert.equal(E.hydrateFormula('1.000 g hydrate, 0.6393 g anhydrous, CuSO4').formula, 'CuSO4·5H2O');
  assert.equal(E.hydrateFormula({ anhydrous: 'CuSO4', hydrate_mass: 1000, anhydrous_mass: 639.3, unit: 'mg' }).formula, 'CuSO4·5H2O');
  assert.equal(E.hydrateFormula({ anhydrous: 'CuSO4', hydrate_mass: 1.0, water_mass: 0.3607 }).formula, 'CuSO4·5H2O');

  for (const [formula, pct, wc, sc] of [
    ['CuSO4·5H2O', 36.076610981, 5, 1],
    ['MgSO4·7H2O', 51.165272289, 7, 1],
    ['BaCl2·2H2O', 14.75067551, 2, 1],
    ['Na2CO3·10H2O', 62.959131608, 10, 1],
    ['2CaSO4·H2O', 6.206012753, 1, 2],
  ]) {
    const res = E.hydrateWaterPercent(formula);
    assert.equal(res.ok, true, formula);
    assert.ok(approxEqual(res.water_percent, pct), `${formula} water percent`);
    assert.equal(res.water_coefficient, wc, formula);
    assert.equal(res.salt_coefficient, sc, formula);
    assert.equal(res.formula_canonical, formula, formula);
    assertSteps(res, formula);
  }
  assert.equal(E.hydrateWaterPercent('CuSO4').code, 'NOT_A_HYDRATE');
});

test('hydrate formula failures are explicit', () => {
  const cases = [
    [{ anhydrous: 'CuSO4' }, 'MISSING_DATA'],
    [{ anhydrous: 'CuSO4', water_percent: 36.08, anhydrous_mass: 0.6393 }, 'AMBIGUOUS_INPUT'],
    [{ anhydrous: 'CuSO4·5H2O', water_percent: 36.08 }, 'ANHYDROUS_FORMULA_REQUIRED'],
    [{ anhydrous: 'CaSO4', anhydrous_mass: 0.9, water_mass: 0.1 }, 'NON_INTEGER_HYDRATE'],
    [{ anhydrous: 'CuSO4', water_percent: 0 }, 'INVALID_VALUE'],
    [{ anhydrous: 'CuSO4', water_percent: 100 }, 'INVALID_VALUE'],
    [{ anhydrous: 'CuSO4', hydrate_mass: 0.5, anhydrous_mass: 0.6 }, 'INVALID_VALUE'],
    [{ water_percent: 36.08 }, 'MISSING_FORMULA'],
  ];
  for (const [input, code] of cases) {
    const res = E.hydrateFormula(input);
    assert.equal(res.ok, false, JSON.stringify(input));
    assert.equal(res.code, code, JSON.stringify(input));
    assert.equal(res.tool, 'hydrate_formula');
  }
});

// ---------------------------------------------------------------------------
// Source hygiene and packaging
// ---------------------------------------------------------------------------

test('module is self-contained and free of dynamic evaluation or external imports', () => {
  assert.ok(!/\beval\s*\(/.test(sourceText), 'eval found');
  assert.ok(!/new\s+Function\s*\(/.test(sourceText), 'new Function found');
  assert.ok(!/\brequire\s*\(/.test(sourceText), 'require found');
  assert.ok(!/from\s+['"]node:/.test(sourceText), 'node: import found');
  assert.ok(!/from\s+['"]https?:/.test(sourceText), 'remote import found');
  assert.ok(!/\bfetch\s*\(/.test(sourceText), 'fetch found');
  assert.ok(sourceText.includes('CIAAW Abridged Standard Atomic Weights 2024'));
});
