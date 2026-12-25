/**
 * Unit and acceptance tests for the stoichiometry engine (Node test runner).
 *
 * Run with:  node --test tests/stoichiometry.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as S from '../../app/js/core/stoichiometry/index.js';

const fixture = JSON.parse(readFileSync(new URL('../fixtures/stoichiometry-parity-cases.json', import.meta.url), 'utf8'));
const atomicJson = JSON.parse(readFileSync(new URL('../../data/stoichiometry-atomic-weights.json', import.meta.url), 'utf8'));

function assertClose(actual, expected, rel = 1e-9, message = '') {
  const tolerance = rel * Math.max(1, Math.abs(expected));
  assert.ok(
    typeof actual === 'number' && Number.isFinite(actual) && Math.abs(actual - expected) <= tolerance,
    `${message}: expected ${expected}, received ${actual}`,
  );
}

test('atomic-weight table: all 118 elements, IUPAC/CIAAW 2024 values and provenance', () => {
  assert.equal(S.ELEMENTS.length, 118);
  assert.equal(Object.keys(S.ATOMIC_WEIGHTS).length, 118);
  assert.equal(S.ELEMENTS[0].symbol, 'H');
  assert.equal(S.ELEMENTS[117].symbol, 'Og');
  S.ELEMENTS.forEach((el, i) => {
    assert.equal(el.z, i + 1);
    assert.ok(el.weight > 0, `${el.symbol} weight must be positive`);
    assert.equal(S.ATOMIC_WEIGHTS[el.symbol], el.weight);
    assert.equal(S.ATOMIC_NUMBERS[el.symbol], el.z);
  });
  // Values quoted in the acceptance table.
  assert.equal(S.ATOMIC_WEIGHTS.H, 1.008);
  assert.equal(S.ATOMIC_WEIGHTS.C, 12.011);
  assert.equal(S.ATOMIC_WEIGHTS.O, 15.999);
  assert.equal(S.ATOMIC_WEIGHTS.Na, 22.99);
  assert.equal(S.ATOMIC_WEIGHTS.Cl, 35.45);
  assert.equal(S.ATOMIC_WEIGHTS.Ca, 40.078);
  assert.equal(S.ATOMIC_WEIGHT_SOURCE.year, 2024);
  assert.match(S.ATOMIC_WEIGHT_SOURCE.source, /ciaaw\.org/);
  // Shared JSON data agrees with the embedded JavaScript table.
  assert.equal(atomicJson.elements.length, 118);
  assert.equal(atomicJson.schema, 'formularly.atomic-weights/1');
  for (const row of atomicJson.elements) {
    assert.equal(S.ATOMIC_WEIGHTS[row.symbol], Number(row.weight), row.symbol);
    assert.equal(S.ELEMENT_NAMES[row.symbol], row.name, row.symbol);
  }
  // Exact SI constants and derived molar volumes.
  assert.equal(S.AVOGADRO, 6.02214076e23);
  assertClose(S.STP_MOLAR_VOLUME, 22.413969545014, 1e-9);
  assertClose(S.SATP_MOLAR_VOLUME, 24.789570296024, 1e-9);
  assert.throws(() => S.atomicWeight('Xx'), /Unknown element/);
});

test('formula parser: notation round-trip, charges, hydrates, groups, isotopes and unicode', () => {
  const cases = [
    ['H2O', { H: 2, O: 1 }, 0, 1, null],
    ['NaCl', { Na: 1, Cl: 1 }, 0, 1, null],
    ['CaCO3', { Ca: 1, C: 1, O: 3 }, 0, 1, null],
    ['Ca(OH)2', { Ca: 1, O: 2, H: 2 }, 0, 1, null],
    ['Al2(SO4)3', { Al: 2, S: 3, O: 12 }, 0, 1, null],
    ['K4[Fe(CN)6]', { K: 4, Fe: 1, C: 6, N: 6 }, 0, 1, null],
    ['CuSO4·5H2O', { Cu: 1, S: 1, O: 9, H: 10 }, 0, 1, null],
    ['CuSO4.5H2O', { Cu: 1, S: 1, O: 9, H: 10 }, 0, 1, null],
    ['CaSO4·2H2O', { Ca: 1, S: 1, O: 6, H: 4 }, 0, 1, null],
    ['Fe2(SO4)3', { Fe: 2, S: 3, O: 12 }, 0, 1, null],
    ['C6H12O6', { C: 6, H: 12, O: 6 }, 0, 1, null],
    ['CH3CH2OH', { C: 2, H: 6, O: 1 }, 0, 1, null],
    ['[Cu(NH3)4]SO4·H2O', { Cu: 1, N: 4, H: 14, S: 1, O: 5 }, 0, 1, null],
    ['NH4+', { N: 1, H: 4 }, 1, 1, null],
    ['Fe2+', { Fe: 1 }, 2, 1, null],
    ['Fe3+', { Fe: 1 }, 3, 1, null],
    ['Fe^2+', { Fe: 1 }, 2, 1, null],
    ['Fe^{2+}', { Fe: 1 }, 2, 1, null],
    ['MnO4^-', { Mn: 1, O: 4 }, -1, 1, null],
    ['MnO4-', { Mn: 1, O: 4 }, -1, 1, null],
    ['SO4^2-', { S: 1, O: 4 }, -2, 1, null],
    ['SO4^{2-}', { S: 1, O: 4 }, -2, 1, null],
    ['Cr2O7^2-', { Cr: 2, O: 7 }, -2, 1, null],
    ['[Fe(CN)6]3-', { Fe: 1, C: 6, N: 6 }, -3, 1, null],
    ['[Fe(CN)6]^3-', { Fe: 1, C: 6, N: 6 }, -3, 1, null],
    ['O2^2-', { O: 2 }, -2, 1, null],
    ['O2^-', { O: 2 }, -1, 1, null],
    ['H3O+', { H: 3, O: 1 }, 1, 1, null],
    ['OH-', { O: 1, H: 1 }, -1, 1, null],
    ['H+', { H: 1 }, 1, 1, null],
    ['^{238}_{92}U', { U: 1 }, 0, 1, null],
    ['^238U', { U: 1 }, 0, 1, null],
    ['[238U]', { U: 1 }, 0, 1, null],
    ['D2O', { H: 2, O: 1 }, 0, 1, null],
    ['^2H2O', { H: 2, O: 1 }, 0, 1, null],
    ['H₂O', { H: 2, O: 1 }, 0, 1, null],
    ['SO₄²⁻', { S: 1, O: 4 }, -2, 1, null],
    ['Fe²⁺', { Fe: 1 }, 2, 1, null],
    ['NH₄⁺', { N: 1, H: 4 }, 1, 1, null],
    ['\\ce{MnO4^-}', { Mn: 1, O: 4 }, -1, 1, null],
    ['\\mathrm{H_2O}', { H: 2, O: 1 }, 0, 1, null],
    ['2H2O', { H: 2, O: 1 }, 0, 2, null],
    ['CuSO4·5H2O(s)', { Cu: 1, S: 1, O: 9, H: 10 }, 0, 1, 's'],
    ['H2O(l)', { H: 2, O: 1 }, 0, 1, 'l'],
    ['e-', {}, -1, 1, null],
  ];
  for (const [input, elements, charge, coefficient, state] of cases) {
    const parsed = S.parseFormula(input);
    assert.deepEqual(parsed.elements, elements, input);
    assert.equal(parsed.charge, charge, input);
    assert.equal(parsed.coefficient, coefficient, input);
    assert.equal(parsed.state, state, input);
  }
  // The three plain/caret spellings of iron(II) and the unicode form share a key.
  const keys = ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe²⁺'].map(f => S.parseFormula(f).key);
  assert.deepEqual(new Set(keys).size, 1);
  assert.equal(S.parseFormula('Fe2+').key, S.parseFormula('Fe^2+').key);
  // Hydrate written with a middle dot or a period is the same composition.
  assert.equal(S.parseFormula('CuSO4·5H2O').key, S.parseFormula('CuSO4.5H2O').key);
  // Canonical Hill notation.
  assert.equal(S.canonicalFormula('H2O'), 'H2O');
  assert.equal(S.canonicalFormula('C6H12O6'), 'C6H12O6');
  assert.equal(S.canonicalFormula('Fe^2+'), 'Fe^2+');
  // Deuterium / tritium and isotopes.
  assert.deepEqual(S.parseFormula('D2O').isotopes, [{ symbol: 'H', massNumber: 2, count: 2 }]);
  assert.deepEqual(S.parseFormula('^{238}U').isotopes, [{ symbol: 'U', massNumber: 238, count: 1 }]);
});

test('formula parser: invalid input throws a FormulaError with a clear reason', () => {
  for (const bad of ['Xx2', 'H2O(', 'H2O)', '2', '', 'NaCl)', 'Ca(OH', '2+']) {
    assert.throws(() => S.parseFormula(bad), (error) => {
      assert.ok(error instanceof S.FormulaError, `${bad}: expected FormulaError, got ${error.name}`);
      assert.equal(error.code, 'FORMULA_ERROR');
      return true;
    }, bad);
  }
});

test('molar mass and percent composition match the acceptance values', () => {
  const cases = [
    ['H2O', 18.015, '18.015'],
    ['NaCl', 58.44, '58.44'],
    ['CaCO3', 100.086, '100.09'],
    ['H2SO4', 98.072, '98.072'],
    ['C6H12O6', 180.156, '180.16'],
    ['CuSO4·5H2O', 249.677, '249.68'],
    ['Ca(OH)2', 74.092, '74.092'],
    ['KMnO4', 158.032, '158.03'],
    ['NH4NO3', 80.043, '80.043'],
    ['Fe2(SO4)3', 399.858, '399.86'],
    ['D2O', 19.999, '19.999'],
    ['^{238}U', 238, '238'],
  ];
  for (const [formula, value, formatted] of cases) {
    const mm = S.molarMass(formula);
    assertClose(mm.value, value, 1e-9, formula);
    assert.equal(mm.formatted, formatted, formula);
    assert.equal(mm.unit, 'g/mol');
    assert.equal(`${mm.formatted} g/mol`, S.formatMolarMass(formula));
  }
  assertClose(S.molarMass('e-').value, 0.000548579909065, 1e-12);

  const water = S.percentComposition('H2O');
  assertClose(water.byElement.H, 11.19067443796836, 1e-9);
  assertClose(water.byElement.O, 88.80932556203163, 1e-9);
  assert.deepEqual(water.composition.map(c => c.percentFormatted), ['11.19 %', '88.81 %']);
  assert.equal(water.formatted, 'H 11.19 %, O 88.81 %');
  assertClose(water.composition.reduce((sum, c) => sum + c.percent, 0), 100, 1e-9);

  // Molar mass is additive over formula components.
  assertClose(S.molarMass('CuSO4·5H2O').value, S.molarMass('CuSO4').value + 5 * S.molarMass('H2O').value, 1e-12);
  assertClose(S.molarMass('Al2(SO4)3').value, 2 * S.ATOMIC_WEIGHTS.Al + 3 * S.molarMass('SO4').value, 1e-12);
  // Charged species keep the sum of atomic weights (electron mass is negligible).
  assertClose(S.molarMass('NH4+').value, S.molarMass('NH4').value, 1e-12);
});

test('number formatting: significant figures, scientific notation and trimming', () => {
  assert.equal(S.formatSignificant(35.744, 3), '35.7');
  assert.equal(S.formatSignificant(36.032, 3), '36.0');
  assert.equal(S.formatSignificant(22.41397, 3), '22.4');
  assert.equal(S.formatSignificant(200, 3), '200');
  assert.equal(S.formatSignificant(6.022e23, 3), '6.02×10^23');
  assert.equal(S.formatSignificant(0.0001234, 3), '0.000123');
  assert.equal(S.formatSignificant(1.234e-5, 3), '1.23×10^-5');
  assert.equal(S.formatSignificant(58.44, 5, { trim: true }), '58.44');
  assert.equal(S.formatSignificant(18.015, 5, { trim: true }), '18.015');
  assert.equal(S.formatSignificant(100.086, 5, { trim: true }), '100.09');
  assert.equal(S.formatSignificant(1234.5, 4), '1235');
  assert.equal(S.formatSignificant(9.9999, 3), '10.0');
  assert.equal(S.formatSignificant(0, 3), '0');
  assert.equal(S.formatPercent(11.19067), '11.19 %');
  assert.equal(S.formatQuantity(35.744, 'g', 3), '35.7 g');
  assert.throws(() => S.formatSignificant(Number.NaN, 3), TypeError);
  assert.throws(() => S.formatSignificant(1, 0), RangeError);
});

test('equation parsing and exact balancing: molecular, ionic, redox, hydrates, conditions and states', () => {
  const cases = [
    ['H2 + O2 -> H2O', [2, 1, 2], '2H2 + O2 → 2H2O'],
    ['2H2 + O2 -> 2H2O', [2, 1, 2], '2H2 + O2 → 2H2O'],
    ['CH4 + O2 -> CO2 + H2O', [1, 2, 1, 2], 'CH4 + 2O2 → CO2 + 2H2O'],
    ['C3H8 + O2 -> CO2 + H2O', [1, 5, 3, 4], 'C3H8 + 5O2 → 3CO2 + 4H2O'],
    ['Fe + Cl2 -> FeCl3', [2, 3, 2], '2Fe + 3Cl2 → 2FeCl3'],
    ['MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O', [1, 5, 8, 1, 5, 4], 'MnO4- + 5Fe2+ + 8H+ → Mn2+ + 5Fe3+ + 4H2O'],
    ['CuSO4·5H2O -> CuSO4 + H2O', [1, 1, 5], 'CuSO4·5H2O → CuSO4 + 5H2O'],
    ['NH4+ + OH- -> NH3 + H2O', [1, 1, 1, 1], 'NH4+ + OH- → NH3 + H2O'],
    ['C6H12O6 + O2 -> CO2 + H2O', [1, 6, 6, 6], 'C6H12O6 + 6O2 → 6CO2 + 6H2O'],
    ['N2 + 3H2 <=> 2NH3', [1, 3, 2], 'N2 + 3H2 ⇌ 2NH3'],
    ['N2 + H2 ->[catalyst][heat] NH3', [1, 3, 2], 'N2 + 3H2 →[catalyst][heat] 2NH3'],
    ['Zn + CuSO4 -> ZnSO4 + Cu', [1, 1, 1, 1], 'Zn + CuSO4 → ZnSO4 + Cu'],
    ['AgNO3 + NaCl -> AgCl(s) + NaNO3', [1, 1, 1, 1], 'AgNO3 + NaCl → AgCl(s) + NaNO3'],
    ['Na + H2O -> NaOH + H2', [2, 2, 2, 1], '2Na + 2H2O → 2NaOH + H2'],
    ['Cu + HNO3 -> Cu(NO3)2 + NO + H2O', [3, 8, 3, 2, 4], '3Cu + 8HNO3 → 3Cu(NO3)2 + 2NO + 4H2O'],
    ['KMnO4 + HCl -> KCl + MnCl2 + Cl2 + H2O', [2, 16, 2, 2, 5, 8], '2KMnO4 + 16HCl → 2KCl + 2MnCl2 + 5Cl2 + 8H2O'],
    ['Cr2O7^2- + Fe^2+ + H^+ -> Cr^3+ + Fe^3+ + H2O', [1, 6, 14, 2, 6, 7], 'Cr2O7^2- + 6Fe^2+ + 14H^+ → 2Cr^3+ + 6Fe^3+ + 7H2O'],
    ['Ca3(PO4)2 + H2SO4 -> CaSO4 + H3PO4', [1, 3, 3, 2], 'Ca3(PO4)2 + 3H2SO4 → 3CaSO4 + 2H3PO4'],
    ['H2O2 -> H2O + O2', [2, 2, 1], '2H2O2 → 2H2O + O2'],
    ['KClO3 -> KCl + O2', [2, 2, 3], '2KClO3 → 2KCl + 3O2'],
    ['C2H5OH + O2 -> CO2 + H2O', [1, 3, 2, 3], 'C2H5OH + 3O2 → 2CO2 + 3H2O'],
    ['NH3 + O2 -> NO + H2O', [4, 5, 4, 6], '4NH3 + 5O2 → 4NO + 6H2O'],
    ['P4 + O2 -> P4O10', [1, 5, 1], 'P4 + 5O2 → P4O10'],
    ['C4H10 + O2 -> CO2 + H2O', [2, 13, 8, 10], '2C4H10 + 13O2 → 8CO2 + 10H2O'],
    ['Fe2O3 + CO -> Fe + CO2', [1, 3, 2, 3], 'Fe2O3 + 3CO → 2Fe + 3CO2'],
    ['CaCO3 ->[Δ] CaO + CO2', [1, 1, 1], 'CaCO3 →[Δ] CaO + CO2'],
    ['\\ce{2H2 + O2 -> 2H2O}', [2, 1, 2], '2H2 + O2 → 2H2O'],
    ['2H2 + O2 \\rightarrow 2H2O', [2, 1, 2], '2H2 + O2 → 2H2O'],
    ['H2 + O2 = H2O', [2, 1, 2], '2H2 + O2 → 2H2O'],
    ['CH4+O2->CO2+2H2O', [1, 2, 1, 2], 'CH4 + 2O2 → CO2 + 2H2O'],
    ['H₂ + O₂ → H₂O', [2, 1, 2], '2H2 + O2 → 2H2O'],
  ];
  for (const [input, coefficients, equation] of cases) {
    const result = S.balanceEquation(input);
    assert.deepEqual(result.coefficients, coefficients, input);
    assert.equal(result.equation, equation, input);
    assert.equal(result.verified, true, input);
    assert.equal(result.balanced, true, input);
    assert.equal(result.latex, `\\ce{${result.equation.replaceAll('→', '->').replaceAll('⇌', '<=>')}}`, input);
    assert.equal(result.balance.charge, 0, input);
    for (const residual of Object.values(result.balance.elements)) assert.equal(residual, 0, input);
    assert.ok(result.steps.length >= 4, input);
  }
  const permanganate = S.balanceEquation('MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O');
  assert.deepEqual(permanganate.reactantCoefficients, [1, 5, 8]);
  assert.deepEqual(permanganate.productCoefficients, [1, 5, 4]);
  assert.equal(permanganate.charged, true);
  assert.deepEqual(permanganate.elements, ['Fe', 'H', 'Mn', 'O']);

  const withStates = S.parseEquation('AgNO3 + NaCl -> AgCl(s) + NaNO3');
  assert.equal(withStates.balanced, true);
  assert.deepEqual(withStates.terms.map(t => t.state), [null, null, 's', null]);
  assert.deepEqual(withStates.terms.map(t => t.side), ['reactant', 'reactant', 'product', 'product']);

  const conditions = S.parseEquation('N2 + H2 ->[catalyst][heat] NH3');
  assert.deepEqual(conditions.conditions, { above: 'catalyst', below: 'heat' });
  assert.equal(conditions.balanced, false);
  assert.equal(S.balanceEquation('N2 + H2 ->[catalyst][heat] NH3').equation, 'N2 + 3H2 →[catalyst][heat] 2NH3');
  assert.equal(S.balanceEquation('N2 + 3H2 <=> 2NH3').latex, '\\ce{N2 + 3H2 <=> 2NH3}');

  // parseEquation checks supplied coefficients rather than silently fixing them.
  assert.equal(S.parseEquation('H2 + O2 -> H2O').balanced, false);
  assert.equal(S.parseEquation('2H2 + O2 -> 2H2O').balanced, true);
  assert.throws(
    () => S.parseEquation('H2 + O2 -> H2O', { requireBalanced: true }),
    (error) => error instanceof S.EquationError && error.code === 'EQUATION_ERROR',
  );
  // Round-trip: balancing a balanced equation gives the same coefficients.
  for (const [input] of cases) {
    const balanced = S.balanceEquation(input);
    const reparsed = S.parseEquation(balanced.equation);
    assert.equal(reparsed.balanced, true, input);
    assert.deepEqual(reparsed.coefficients, balanced.coefficients, input);
  }
});

test('balancing rejects impossible, malformed and duplicate equations with explicit errors', () => {
  const badEquations = [
    'NaCl + H2O -> NaOH + Cl2',
    'H2 + O2 H2O',
    'H2 + O2 ->',
    '-> H2O',
    'H2 + O2 -> H2O + H2O',
    'Xx2 + O2 -> XxO',
  ];
  for (const eq of badEquations) {
    assert.throws(() => S.balanceEquation(eq), (error) => {
      assert.ok(error instanceof S.ChemError, `${eq}: expected ChemError, got ${error.name}`);
      assert.ok(['EQUATION_ERROR', 'FORMULA_ERROR'].includes(error.code), eq);
      assert.ok(error.message.length > 5, eq);
      return true;
    }, eq);
  }
  assert.throws(() => S.parseEquation(''), S.EquationError);
});

test('stoichiometry acceptance checks: 4.0 g H2 gives 35.7 g H2O and 10.0 g H2 + 32.0 g O2 gives 36.0 g H2O', () => {
  const first = S.stoichiometry({
    equation: '2H2 + O2 -> 2H2O',
    given: { species: 'H2', mass: 4.0 },
    find: 'H2O',
  });
  assert.equal(first.ok, true);
  assert.equal(first.equation, '2H2 + O2 → 2H2O');
  assert.equal(first.target.formatted, '35.7 g');
  assertClose(first.target.mass, 35.74404761904762, 1e-12);
  assertClose(first.target.moles, 1.9841269841269842, 1e-12);
  assertClose(first.given.moles, 1.9841269841269842, 1e-12);
  assertClose(first.given.mass, 4.0, 1e-12);
  assert.equal(first.target.unit, 'g');
  assert.equal(first.result.formatted, '35.7 g');
  assert.equal(first.wasBalanced, true);
  assert.ok(first.steps.length >= 5);
  assert.match(first.steps[1].detail, /2\.016 g\/mol/);
  assert.match(first.steps[1].detail, /18\.015 g\/mol/);
  assert.match(first.steps[4].detail, /35\.7 g/);

  const second = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: [{ species: 'H2', mass: 10.0 }, { species: 'O2', mass: 32.0 }],
    product: 'H2O',
  });
  assert.deepEqual(second.limiting, ['O2']);
  assert.equal(second.limitingSpecies, 'O2');
  assert.equal(second.limitingTied, false);
  assert.equal(second.product.formatted, '36.0 g');
  assertClose(second.product.quantity.value, 36.032252015750984, 1e-12);
  assertClose(second.theoreticalYield.mass, 36.032252015750984, 1e-12);
  assert.equal(second.excess.length, 1);
  assert.equal(second.excess[0].species, 'H2');
  assert.equal(second.excess[0].formatted, '5.97 g');
  assertClose(second.excess[0].remainingMass, 5.967747984249016, 1e-12);
  const reactantH2 = second.reactants.find(r => r.species === 'H2');
  const reactantO2 = second.reactants.find(r => r.species === 'O2');
  assert.equal(reactantH2.limiting, false);
  assert.equal(reactantO2.limiting, true);
  assert.equal(reactantO2.remainingMoles, 0);
  assertClose(reactantH2.remainingMoles, 2.9601924525044723, 1e-12);
  assert.ok(second.steps.length >= 6);
  assert.match(second.steps[3].detail, /O2 is the limiting reagent/);
  assert.match(second.steps[4].detail, /36\.0 g/);

  // The same result through the generic entry point and a reactant map.
  const generic = S.stoichiometry({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '10.0 g', O2: '32.0 g' },
    product: 'H2O',
  });
  assert.deepEqual(generic.limiting, ['O2']);
  assert.equal(generic.product.formatted, '36.0 g');

  // Percent yield: 30.0 g obtained from a theoretical 36.032 g.
  const yielded = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '10.0 g', O2: '32.0 g' },
    product: 'H2O',
    actualYield: '30.0 g',
  });
  assertClose(yielded.yield.percent, 83.25874271440466, 1e-12);
  assert.equal(yielded.yield.percentFormatted, '83.3 %');
  assertClose(yielded.yield.actual.mass, 30.0, 1e-12);
  assert.equal(yielded.yield.exceedsTheoretical, false);
  assert.equal(yielded.steps.length, 7);

  // A percentage yield supplied directly gives the actual amount.
  const fromPercent = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '10.0 g', O2: '32.0 g' },
    product: 'H2O',
    percentYield: 85,
  });
  assert.equal(fromPercent.yield.percent, 85);
  assertClose(fromPercent.yield.actual.mass, yielded.theoreticalYield.mass * 0.85, 1e-10);

  // Above 100 % is reported, not hidden.
  const over = S.percentYield({ theoretical: 36.0, actual: 40.0 });
  assertClose(over.percent, 111.1111111111111, 1e-9);
  assert.equal(over.formatted, '111 %');
  assert.equal(over.exceedsTheoretical, true);
});

test('stoichiometry supports moles, particles, gas volumes, unit targets and unbalanced input', () => {
  const base = { equation: '2H2 + O2 -> 2H2O' };
  const byMoles = S.stoichiometry({ ...base, given: { species: 'H2', moles: 2.0 }, find: 'H2O' });
  assert.equal(byMoles.target.formatted, '36.0 g');
  assertClose(byMoles.target.mass, 36.03, 1e-12);

  const byParticles = S.stoichiometry({
    ...base,
    given: { species: 'H2', particles: S.AVOGADRO },
    find: 'H2O',
  });
  assert.equal(byParticles.target.formatted, '18.0 g');
  assertClose(byParticles.given.moles, 1.0, 1e-12);

  const byVolume = S.stoichiometry({
    ...base,
    given: { species: 'O2', volume: 22.4, unit: 'L' },
    find: 'H2O',
  });
  assert.equal(byVolume.target.formatted, '36.0 g');
  assertClose(byVolume.given.moles, 22.4 / S.STP_MOLAR_VOLUME, 1e-12);

  const findMoles = S.stoichiometry({ ...base, given: { species: 'H2', mass: 4.0 }, find: { species: 'H2O', kind: 'moles' } });
  assert.equal(findMoles.target.formatted, '1.98 mol');
  assert.equal(findMoles.target.unit, 'mol');
  assertClose(findMoles.target.value, 1.9841269841269842, 1e-12);

  const findParticles = S.stoichiometry({ ...base, given: { species: 'H2', mass: 4.0 }, find: { species: 'H2O', kind: 'particles' } });
  assert.equal(findParticles.target.formatted, '1.19×10^24 particles');
  assert.equal(findParticles.target.unit, 'particles');
  assertClose(findParticles.target.value, 1.1948691984126985e24, 1e-12);

  const findO2Volume = S.stoichiometry({ ...base, given: { species: 'H2', mass: 4.0 }, find: { species: 'O2', kind: 'volume' } });
  assert.equal(findO2Volume.target.formatted, '22.2 L');
  assertClose(findO2Volume.target.value, 22.23608089783148, 1e-12);

  const findMl = S.stoichiometry({ ...base, given: { species: 'H2', mass: 4.0 }, find: { species: 'O2', unit: 'mL' } });
  assert.equal(findMl.target.formatted, '22200 mL');
  assert.equal(findMl.target.unit, 'mL');
  assertClose(findMl.target.value, 22236.08089783148, 1e-12);

  const findKg = S.stoichiometry({ ...base, given: { species: 'H2', mass: 4.0 }, find: { species: 'H2O', unit: 'kg' } });
  assert.equal(findKg.target.formatted, '0.0357 kg');
  assertClose(findKg.target.value, 0.03574404761904762, 1e-12);

  // Strings and colon notation.
  assert.equal(S.stoichiometry({ ...base, given: '4.0 g H2', find: 'H2O' }).target.formatted, '35.7 g');
  assert.equal(S.stoichiometry({ ...base, given: 'H2: 4.0 g', find: 'H2O:mol' }).target.formatted, '1.98 mol');

  // Unbalanced input is completed and reported.
  const methane = S.stoichiometry({
    equation: 'CH4 + O2 -> CO2 + H2O',
    given: { species: 'CH4', mass: 16.04 },
    find: 'H2O',
  });
  assert.equal(methane.wasBalanced, false);
  assert.equal(methane.equation, 'CH4 + 2O2 → CO2 + 2H2O');
  assert.equal(methane.target.formatted, '36.0 g');
  assert.ok(methane.assumptions.some(a => /completed automatically/.test(a)));

  assert.throws(
    () => S.stoichiometry({ equation: 'H2 + O2 -> H2O', given: { species: 'H2', mass: 4.0 }, find: 'H2O', autoBalance: false }),
    (error) => error instanceof S.StoichiometryError && /not balanced/.test(error.message),
  );

  // Decomposition, single replacement and neutralisation-style examples.
  assert.equal(
    S.stoichiometry({ equation: 'CaCO3 -> CaO + CO2', given: { species: 'CaCO3', mass: 100.0 }, find: 'CaO' }).target.formatted,
    '56.0 g',
  );
  assert.equal(
    S.stoichiometry({ equation: 'Zn + 2HCl -> ZnCl2 + H2', given: { species: 'Zn', mass: 6.54 }, find: 'H2' }).target.formatted,
    '0.202 g',
  );
  assert.equal(
    S.massVolume({ equation: 'Zn + 2HCl -> ZnCl2 + H2', given: { species: 'Zn', mass: 6.54 }, find: 'H2' }).target.formatted,
    '2.24 L',
  );
  assert.equal(
    S.volumeMass({ equation: 'N2 + 3H2 -> 2NH3', given: { species: 'N2', volume: 10.0, unit: 'L' }, find: 'NH3' }).target.formatted,
    '15.2 g',
  );
  assert.equal(
    S.volumeVolume({ equation: 'N2 + 3H2 -> 2NH3', given: { species: 'N2', volume: 10.0, unit: 'L' }, find: 'NH3' }).target.formatted,
    '20.0 L',
  );
  assert.equal(
    S.moleMass({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', moles: 2.0 }, find: 'H2O' }).target.formatted,
    '36.0 g',
  );
  assert.equal(
    S.massMole({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', mass: 4.0 }, find: 'H2O' }).target.formatted,
    '1.98 mol',
  );
  assert.equal(
    S.moleMole({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', moles: 2.0 }, find: 'H2O' }).target.formatted,
    '2.00 mol',
  );
});

test('limiting reagent: ties, single amounts, volume targets and independent extent checks', () => {
  const tie = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '4.032 g', O2: '31.998 g' },
  });
  assert.deepEqual(tie.limiting, ['H2', 'O2']);
  assert.equal(tie.limitingTied, true);
  assert.equal(tie.limitingSpecies, null);
  assert.deepEqual(tie.excess, []);
  assert.equal(tie.product.formatted, '36.0 g');
  assertClose(tie.theoreticalYield.mass, 2 * 18.015, 1e-12);

  const single = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: [{ species: 'H2', mass: 4.0 }],
  });
  assert.deepEqual(single.limiting, ['H2']);
  assert.deepEqual(single.assumedExcess, ['O2']);
  assert.equal(single.product.formatted, '35.7 g');
  assert.equal(single.reactants.find(r => r.species === 'O2').assumedExcess, true);
  assert.equal(single.reactants.find(r => r.species === 'O2').given, null);

  const ammonia = S.limitingReagent({
    equation: 'N2 + 3H2 -> 2NH3',
    reactants: { N2: '28.0 g', H2: '6.0 g' },
    product: 'NH3',
  });
  assert.deepEqual(ammonia.limiting, ['H2']);
  assert.equal(ammonia.product.formatted, '33.8 g');
  assert.equal(ammonia.excess[0].species, 'N2');
  assert.equal(ammonia.excess[0].formatted, '0.208 g');

  const volumeProduct = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '10.0 g', O2: '32.0 g' },
    product: { species: 'H2O', kind: 'volume' },
  });
  assert.equal(volumeProduct.product.formatted, '44.8 L');
  assert.equal(volumeProduct.product.quantity.unit, 'L');
  assertClose(volumeProduct.product.quantity.value, 2.0001250078 * S.STP_MOLAR_VOLUME, 1e-9);

  // Independent invariant check on a less obvious reaction.
  const rust = S.limitingReagent({
    equation: 'Fe2O3 + 3CO -> 2Fe + 3CO2',
    reactants: [{ species: 'Fe2O3', mass: 159.69 }, { species: 'CO', mass: 84.03 }],
    product: 'Fe',
  });
  const mFe2O3 = S.molarMass('Fe2O3').value;
  const mCO = S.molarMass('CO').value;
  const extentFe2O3 = (159.69 / mFe2O3) / 1;
  const extentCO = (84.03 / mCO) / 3;
  const minExtent = Math.min(extentFe2O3, extentCO);
  assertClose(rust.product.quantity.value, 2 * minExtent * S.molarMass('Fe').value, 1e-9);
  assert.equal(rust.limiting[0], extentFe2O3 <= extentCO ? 'Fe2O3' : 'CO');
  for (const r of rust.reactants) {
    assertClose(r.consumedMoles, r.coefficient * minExtent, 1e-12);
    assert.ok(r.remainingMoles >= 0);
    assertClose(r.remainingMass, r.remainingMoles * r.molarMass, 1e-12);
  }

  assert.throws(
    () => S.limitingReagent({ equation: '2H2 + O2 -> 2H2O', reactants: [{ species: 'CH4', mass: 4.0 }] }),
    (error) => error instanceof S.StoichiometryError && /not in the equation/.test(error.message),
  );
  assert.throws(
    () => S.limitingReagent({ equation: '2H2 + O2 -> 2H2O', reactants: [] }),
    S.StoichiometryError,
  );
});

test('extra reaction forms, target aliases, limiting delegation and yield inputs', () => {
  // Common acid-base, precipitation and synthesis equations.
  assert.equal(S.balanceEquation('CH3COOH + NaOH -> CH3COONa + H2O').equation, 'CH3COOH + NaOH → CH3COONa + H2O');
  assert.deepEqual(S.balanceEquation('2MnO4^- + 5C2O4^2- + 16H+ -> 2Mn2+ + 10CO2 + 8H2O').coefficients, [2, 5, 16, 2, 10, 8]);
  assert.deepEqual(S.balanceEquation('2S2O3^2- + I2 -> S4O6^2- + 2I-').coefficients, [2, 1, 1, 2]);
  assert.deepEqual(S.balanceEquation('4FeS2 + 11O2 -> 2Fe2O3 + 8SO2').coefficients, [4, 11, 2, 8]);
  assert.deepEqual(S.balanceEquation('Al4C3 + 12H2O -> 4Al(OH)3 + 3CH4').coefficients, [1, 12, 4, 3]);
  assert.deepEqual(S.balanceEquation('Fe3+ + 6CN- -> [Fe(CN)6]3-').coefficients, [1, 6, 1]);
  assert.equal(S.balanceEquation('Fe3+ + 6CN- -> [Fe(CN)6]3-').equation, 'Fe3+ + 6CN- → [Fe(CN)6]3-');
  assert.equal(S.balanceEquation('N2 + H2 -> [catalyst][heat] NH3').equation, 'N2 + 3H2 →[catalyst][heat] 2NH3');
  assert.equal(S.balanceEquation('CaCO3 -> [Δ] CaO + CO2').equation, 'CaCO3 →[Δ] CaO + CO2');
  assert.deepEqual(S.balanceEquation('Fe2+ + 2OH- -> Fe(OH)2(s)').coefficients, [1, 2, 1]);
  assert.deepEqual(S.balanceEquation('NH3 + HCl -> NH4Cl').coefficients, [1, 1, 1]);
  assert.deepEqual(S.balanceEquation('Cu + 2H2SO4 -> CuSO4 + SO2 + 2H2O').coefficients, [1, 2, 1, 1, 2]);
  assert.deepEqual(S.balanceEquation('5Fe2+ + MnO4- + 8H+ -> 5Fe3+ + Mn2+ + 4H2O').coefficients, [5, 1, 8, 5, 1, 4]);
  assert.deepEqual(S.balanceEquation('2 H2 + O2 -> 2 H2O').coefficients, [2, 1, 2]);
  assert.deepEqual(S.balanceEquation('2Al + Fe2O3 -> Al2O3 + 2Fe').coefficients, [2, 1, 1, 2]);

  // `target` is accepted as an alias for `find`.
  const alias = S.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', mass: 4.0 }, target: 'H2O' });
  assert.equal(alias.target.formatted, '35.7 g');

  // An array of several given amounts delegates to the limiting-reagent solver.
  const delegated = S.stoichiometry({
    equation: '2H2 + O2 -> 2H2O',
    given: [{ species: 'H2', mass: 10.0 }, { species: 'O2', mass: 32.0 }],
    find: 'H2O',
  });
  assert.equal(delegated.kind, 'limiting-reagent');
  assert.deepEqual(delegated.limiting, ['O2']);
  assert.equal(delegated.product.formatted, '36.0 g');
  // A one-element array is treated as a single given amount.
  const one = S.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: [{ species: 'H2', mass: 4.0 }], find: 'H2O' });
  assert.equal(one.kind, 'stoichiometry');
  assert.equal(one.target.formatted, '35.7 g');

  // Yield inputs in moles, as a percentage string and as an actual amount.
  const molesYield = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '10.0 g', O2: '32.0 g' },
    product: 'H2O',
    actualYield: { moles: 1.0 },
  });
  assertClose(molesYield.yield.percent, 1.0 / 2.0001250078 * 100, 1e-9);
  assertClose(molesYield.yield.actual.mass, 18.015, 1e-12);
  const stringPercent = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '10.0 g', O2: '32.0 g' },
    product: 'H2O',
    percentYield: '85%',
  });
  assert.equal(stringPercent.yield.percent, 85);
  assert.equal(stringPercent.yield.percentFormatted, '85.0 %');
  // `find` is accepted in the limiting-reagent solver as the product selector.
  const findProduct = S.limitingReagent({
    equation: '2H2 + O2 -> 2H2O',
    reactants: { H2: '10.0 g', O2: '32.0 g' },
    find: 'H2O',
  });
  assert.equal(findProduct.product.formatted, '36.0 g');

  // Custom weights, isotope masses and molar mass options.
  assertClose(S.molarMass('H2O', { weights: { H: 1.0 } }).value, 17.999, 1e-12);
  assertClose(S.molarMass('^2H2O').value, 19.999, 1e-12);
  assertClose(S.molarMass('^2H2O').value, S.molarMass('D2O').value, 1e-12);

  // Temperature and pressure strings, plus direct quantity helpers.
  assert.equal(S.resolveTemperature('25 °C'), 298.15);
  assert.equal(S.resolveTemperature('77 °F'), 298.15);
  assertClose(S.resolvePressure('760 mmHg'), 1.0, 1e-12);
  assertClose(S.resolvePressure('101.325 kPa'), 1.0, 1e-12);
  assertClose(S.molarVolume({ temperature: '25 °C' }), 24.465403697038127, 1e-12);
  assert.equal(S.molesToQuantity(1.0, 'volume', 'O2').value, S.STP_MOLAR_VOLUME);
  assert.equal(S.molesToQuantity(1.0, 'moles', 'H2O').value, 1.0);
  assertClose(S.quantityToMoles({ mass: 18.015 }, 'H2O').moles, 1.0, 1e-12);
  assertClose(S.parseQuantity('1.2e24 molecules').value, 1.2e24, 1e-12);
  assertClose(S.parseQuantity('4.0 grams of H2').value, 4.0, 1e-12);
  assert.equal(S.parseQuantity('4.0 grams of H2').species, 'H2');
  assert.equal(S.parseQuantity('250 mL').unit, 'L');

  // All main results survive a JSON round-trip.
  const results = [
    S.molarMass('H2O'),
    S.percentComposition('H2O'),
    S.balanceEquation('CH4 + O2 -> CO2 + H2O'),
    S.parseEquation('AgNO3 + NaCl -> AgCl(s) + NaNO3'),
    S.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', mass: 4.0 }, find: 'H2O' }),
    S.limitingReagent({ equation: '2H2 + O2 -> 2H2O', reactants: { H2: '10.0 g', O2: '32.0 g' }, product: 'H2O', actualYield: '30.0 g' }),
    S.convertQuantity({ formula: 'O2', value: 1.0, from: 'mol', to: 'L' }),
    S.percentYield({ theoretical: 36.0, actual: 30.0 }),
  ];
  for (const result of results) {
    const text = JSON.stringify(result);
    assert.ok(typeof text === 'string' && text.length > 20);
    assert.deepEqual(JSON.parse(text), JSON.parse(JSON.stringify(result)));
  }
});

test('quantity conversions and the ideal-gas molar volume at STP', () => {
  assertClose(S.molarVolume(), 22.413969545014133, 1e-12);
  assertClose(S.molarVolume({ standard: 'SATP' }), 24.78957029602388, 1e-12);
  assert.equal(S.formatSignificant(S.molesToGasVolume(1.0), 3) + ' L', '22.4 L');

  const oneMol = S.convertQuantity({ formula: 'O2', value: 1.0, from: 'mol', to: 'L' });
  assert.equal(oneMol.formatted, '22.4 L');
  assertClose(oneMol.value, 22.413969545014133, 1e-12);
  assert.equal(S.convertQuantity({ formula: 'O2', value: 1.0, from: 'mol', to: 'L', standard: 'SATP' }).formatted, '24.8 L');
  assert.equal(S.convertQuantity({ formula: 'O2', value: 1.0, from: 'mol', to: 'L', temperature: 25, temperatureUnit: 'C' }).formatted, '24.5 L');
  assert.equal(S.convertQuantity({ formula: 'O2', value: 1.0, from: 'mol', to: 'L', pressure: 1, pressureUnit: 'bar' }).formatted, '22.7 L');

  const water = S.convertQuantity({ formula: 'H2O', value: 18.015, from: 'g', to: 'mol' });
  assertClose(water.value, 1.0, 1e-12);
  assert.equal(water.formatted, '1.00 mol');
  assert.equal(S.convertQuantity({ formula: 'H2O', value: 18.015, from: 'g', to: 'particles' }).formatted, '6.02×10^23 particles');
  assert.equal(S.convertQuantity({ formula: 'H2O', value: 3.011e23, from: 'particles', to: 'mol' }).formatted, '0.500 mol');
  assert.equal(S.convertQuantity({ formula: 'O2', value: 32.0, from: 'g', to: 'L' }).formatted, '22.4 L');
  assert.equal(S.convertQuantity({ formula: 'CO2', value: 250, from: 'mL', to: 'mol' }).formatted, '0.0112 mol');
  assert.equal(S.convertQuantity({ formula: 'NaCl', value: 2.5, from: 'kg', to: 'mol' }).formatted, '42.8 mol');
  assert.equal(S.convertQuantity({ formula: 'H2O', value: 1.0, from: 'mol', to: 'mL' }).formatted, '22400 mL');
  assert.equal(S.convertQuantity({ formula: 'H2O', value: 1.0, from: 'mol', to: 'kg' }).formatted, '0.0180 kg');

  // Lower-level helpers round-trip.
  assertClose(S.gramsToMoles(18.015, 'H2O'), 1.0, 1e-12);
  assertClose(S.molesToGrams(0.5, 'H2O'), 9.0075, 1e-12);
  assertClose(S.molesToParticles(0.5), 0.5 * 6.02214076e23, 1e-12);
  assertClose(S.particlesToMoles(S.molesToParticles(0.5)), 0.5, 1e-12);
  assertClose(S.gasVolumeToMoles(S.molesToGasVolume(0.5)), 0.5, 1e-12);
  assertClose(S.gasVolumeToMoles(22.4), 22.4 / S.STP_MOLAR_VOLUME, 1e-12);
  assertClose(S.molarVolume({ temperature: 298.15, pressure: 1, pressureUnit: 'atm' }), 24.465403697038127, 1e-12);

  assert.throws(() => S.convertQuantity({ formula: 'O2', value: 1, from: 'mol', to: 'bogus' }), S.StoichiometryError);
  assert.throws(() => S.gramsToMoles(-1, 'H2O'), S.StoichiometryError);
  assert.throws(() => S.molarVolume({ temperature: -10 }), S.StoichiometryError);
});

test('quantity parsing accepts numbers, strings, objects and rejects nonsense', () => {
  const g = S.parseQuantity('4.0 g');
  assert.equal(g.kind, 'mass');
  assert.equal(g.value, 4.0);
  assert.equal(g.originalUnit, 'g');
  const ml = S.parseQuantity('250 mL');
  assert.equal(ml.kind, 'volume');
  assertClose(ml.value, 0.25, 1e-12);
  assert.equal(ml.originalUnit, 'mL');
  const mol = S.parseQuantity('0.50 mol');
  assert.equal(mol.kind, 'moles');
  assert.equal(mol.value, 0.5);
  const particles = S.parseQuantity('6.022e23 particles');
  assert.equal(particles.kind, 'particles');
  assert.equal(particles.value, 6.022e23);
  const species = S.parseQuantity('4.0 g H2');
  assert.equal(species.species, 'H2');
  const object = S.parseQuantity({ mass: 4.0, unit: 'kg' });
  assert.equal(object.kind, 'mass');
  assert.equal(object.value, 4000);
  assert.equal(object.originalUnit, 'kg');
  const objectMoles = S.parseQuantity({ moles: 0.25 });
  assert.equal(objectMoles.kind, 'moles');
  assert.equal(objectMoles.value, 0.25);
  assert.equal(S.resolveKind('moles'), 'moles');
  assert.equal(S.resolveKind('mL'), 'volume');
  assert.equal(S.baseUnitForKind('mass'), 'g');
  assert.throws(() => S.parseQuantity('4.0 bananas'), S.StoichiometryError);
  assert.throws(() => S.parseQuantity({ mass: 4, unit: 'L' }), S.StoichiometryError);
  assert.throws(() => S.parseQuantity(-2), S.StoichiometryError);
  assert.throws(() => S.parseQuantity('not a quantity'), S.StoichiometryError);
});

test('formula and equation invariants: atom/charge conservation, mass conservation and molar-mass additivity', () => {
  const equations = [
    'CH4 + 2O2 -> CO2 + 2H2O',
    '2Na + 2H2O -> 2NaOH + H2',
    'MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O',
    'Cr2O7^2- + 6Fe^2+ + 14H^+ -> 2Cr^3+ + 6Fe^3+ + 7H2O',
    '2KClO3 -> 2KCl + 3O2',
    'Ca3(PO4)2 + 3H2SO4 -> 3CaSO4 + 2H3PO4',
  ];
  for (const eq of equations) {
    const balanced = S.balanceEquation(eq);
    let leftMass = 0;
    let rightMass = 0;
    const atomsLeft = {};
    const atomsRight = {};
    let chargeLeft = 0;
    let chargeRight = 0;
    for (const term of balanced.terms) {
      const mm = S.molarMass(term.formula).value;
      const factor = term.coefficient * mm;
      if (term.side === 'reactant') {
        leftMass += factor;
        chargeLeft += term.coefficient * term.charge;
        for (const [el, n] of Object.entries(term.elements)) atomsLeft[el] = (atomsLeft[el] || 0) + n * term.coefficient;
      } else {
        rightMass += factor;
        chargeRight += term.coefficient * term.charge;
        for (const [el, n] of Object.entries(term.elements)) atomsRight[el] = (atomsRight[el] || 0) + n * term.coefficient;
      }
    }
    assertClose(leftMass, rightMass, 1e-10, eq);
    assert.deepEqual(atomsLeft, atomsRight, eq);
    assert.equal(chargeLeft, chargeRight, eq);
    assert.equal(balanced.verified, true, eq);
  }
  // Stoichiometry conserves mass between given and target: m_given / M_given * ratio * M_target = m_target.
  const r = S.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', mass: 4.0 }, find: 'H2O' });
  const expected = 4.0 / S.molarMass('H2').value * (2 / 2) * S.molarMass('H2O').value;
  assertClose(r.target.mass, expected, 1e-12);
  // Percent composition sums to 100.
  for (const formula of ['H2O', 'CaCO3', 'CuSO4·5H2O', 'C6H12O6', 'Fe2(SO4)3']) {
    const pc = S.percentComposition(formula);
    assertClose(pc.composition.reduce((sum, c) => sum + c.percent, 0), 100, 1e-9, formula);
  }
});

test('errors carry stable codes and never return a fabricated answer', () => {
  const checks = [
    [() => S.parseFormula('Qq2'), 'FORMULA_ERROR'],
    [() => S.balanceEquation('H2 + O2 H2O'), 'EQUATION_ERROR'],
    [() => S.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { species: 'CH4', mass: 4 }, find: 'H2O' }), 'STOICHIOMETRY_ERROR'],
    [() => S.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', mass: -1 }, find: 'H2O' }), 'STOICHIOMETRY_ERROR'],
    [() => S.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { species: 'H2', mass: 4 } }), 'STOICHIOMETRY_ERROR'],
    [() => S.convertQuantity({ formula: 'H2O', value: 1, from: 'mol', to: 'parsec' }), 'STOICHIOMETRY_ERROR'],
  ];
  for (const [fn, code] of checks) {
    assert.throws(fn, (error) => {
      assert.ok(error instanceof S.ChemError, `expected ChemError, got ${error.name}`);
      assert.equal(error.code, code);
      return true;
    });
  }
});

test('shared parity fixture: every case matches the JavaScript engine', () => {
  for (const item of fixture.formulas) {
    const parsed = S.parseFormula(item.input);
    assert.deepEqual(parsed.elements, item.elements, item.input);
    assert.equal(parsed.charge, item.charge, item.input);
    assert.equal(parsed.coefficient, item.coefficient, item.input);
    assert.equal(parsed.atomCount, item.atomCount, item.input);
    assert.equal(parsed.key, item.key, item.input);
    assert.equal(parsed.state, item.state, item.input);
  }
  for (const bad of fixture.formulaErrors) assert.throws(() => S.parseFormula(bad));
  for (const item of fixture.molarMasses) {
    const mm = S.molarMass(item.formula);
    assertClose(mm.value, item.value, 1e-9, item.formula);
    assert.equal(mm.formatted, item.formatted, item.formula);
    assert.deepEqual(mm.composition.map(c => c.percentFormatted), item.percentFormatted, item.formula);
  }
  for (const item of fixture.balancing) {
    const r = S.balanceEquation(item.input);
    assert.deepEqual(r.coefficients, item.coefficients, item.input);
    assert.equal(r.equation, item.equation, item.input);
    assert.equal(r.latex, item.latex, item.input);
    assert.deepEqual(r.elements, item.elements, item.input);
    assert.equal(r.charged, item.charged, item.input);
    assert.equal(r.verified, item.verified, item.input);
  }
  for (const bad of fixture.balancingErrors) assert.throws(() => S.balanceEquation(bad));
  for (const item of fixture.parseEquations) {
    const r = S.parseEquation(item.input);
    assert.equal(r.equation, item.equation, item.input);
    assert.equal(r.balanced, item.balanced, item.input);
    assert.deepEqual(r.coefficients, item.coefficients, item.input);
    assert.deepEqual(r.reactants, item.reactants, item.input);
    assert.deepEqual(r.products, item.products, item.input);
    assert.deepEqual(r.terms.map(t => t.state), item.states, item.input);
    assert.deepEqual(r.conditions, item.conditions, item.input);
  }
  for (const item of fixture.stoichiometry) {
    const r = S.stoichiometry(item.input);
    assertClose(r.target.value, item.value, 1e-9, JSON.stringify(item.input));
    assertClose(r.target.moles, item.moles, 1e-9, JSON.stringify(item.input));
    assertClose(r.target.mass, item.mass, 1e-9, JSON.stringify(item.input));
    assert.equal(r.target.unit, item.unit, JSON.stringify(item.input));
    assert.equal(r.target.formatted, item.formatted, JSON.stringify(item.input));
    assert.equal(r.wasBalanced, item.wasBalanced, JSON.stringify(item.input));
    assert.equal(r.equation, item.equation, JSON.stringify(item.input));
    assert.equal(r.steps.length, item.steps, JSON.stringify(item.input));
  }
  for (const item of fixture.limiting) {
    const r = S.limitingReagent(item.input);
    assert.equal(r.equation, item.equation);
    assert.deepEqual(r.limiting, item.limiting);
    assert.equal(r.limitingTied, item.tied);
    assertClose(r.product.quantity.value, item.productValue, 1e-9);
    assert.equal(r.product.quantity.unit, item.productUnit);
    assert.equal(r.product.formatted, item.productFormatted);
    assert.deepEqual(r.excess.map(x => ({ species: x.species, formatted: x.formatted })), item.excess.map(x => ({ species: x.species, formatted: x.formatted })));
    assert.deepEqual(r.assumedExcess, item.assumedExcess);
    if (item.yieldPercent === null) assert.equal(r.yield, null);
    else {
      assertClose(r.yield.percent, item.yieldPercent, 1e-9);
      assert.equal(r.yield.percentFormatted, item.yieldFormatted);
    }
  }
  for (const item of fixture.conversions) {
    const r = S.convertQuantity(item.input);
    assertClose(r.value, item.value, 1e-9, JSON.stringify(item.input));
    assert.equal(r.unit, item.unit);
    assert.equal(r.formatted, item.formatted);
    assertClose(r.moles, item.moles, 1e-9);
  }
  for (const item of fixture.percentYields) {
    const r = S.percentYield(item.input);
    assertClose(r.percent, item.percent, 1e-9);
    assert.equal(r.formatted, item.formatted);
    assert.equal(r.exceedsTheoretical, item.exceedsTheoretical);
  }
  for (const item of fixture.formatting) {
    assert.equal(S.formatSignificant(item.value, item.sigFigs, { trim: Boolean(item.trim) }), item.expected, JSON.stringify(item));
  }
});
