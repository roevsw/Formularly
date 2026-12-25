import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as M from '../../app/js/core/chem_molar_mass.js';

const close = (a, b, eps = 1e-9) => {
  assert.ok(Math.abs(a - b) <= eps, `expected ${a} to be within ${eps} of ${b}`);
};

test('element table covers all 118 elements', () => {
  const els = M.allElements();
  assert.equal(els.length, 118);
  assert.deepEqual(els.map((e) => e.Z), Array.from({ length: 118 }, (_, i) => i + 1));
  const symbols = new Set();
  for (const el of els) {
    assert.match(el.symbol, /^[A-Z][a-z]?$/);
    assert.ok(el.name && el.name.length > 2);
    assert.ok(!symbols.has(el.symbol), `duplicate symbol ${el.symbol}`);
    symbols.add(el.symbol);
    const w = Number(el.weight);
    assert.ok(Number.isFinite(w) && w > 0, `bad weight for ${el.symbol}`);
  }
  assert.equal(M.atomicNumber('H'), 1);
  assert.equal(M.atomicNumber('Fe'), 26);
  assert.equal(M.atomicNumber('Og'), 118);
  assert.equal(M.atomicNumber('Xx'), 0);
  assert.equal(M.elementName('Au'), 'Gold');
  assert.equal(M.elementName('Xx'), 'Xx');
  assert.equal(M.elementByZ(26).symbol, 'Fe');
  assert.equal(M.elementByZ(119), null);
  assert.equal(M.elementBySymbol('Xx'), null);
  assert.equal(M.isElementSymbol('Cl'), true);
  assert.equal(M.isElementSymbol('cl'), false);
});

test('standard atomic weights match the CIAAW reference values used by the calculator', () => {
  assert.equal(M.atomicWeight('H'), 1.008);
  assert.equal(M.atomicWeight('C'), 12.011);
  assert.equal(M.atomicWeight('O'), 15.999);
  assert.equal(M.atomicWeight('Na'), 22.99);
  assert.equal(M.atomicWeight('Cl'), 35.45);
  assert.equal(M.atomicWeight('Ca'), 40.078);
  assert.equal(M.atomicWeightString('Na'), '22.990');
  assert.equal(M.atomicWeightString('Ca'), '40.078');
  assert.equal(M.atomicWeight('Xx'), null);
  assert.equal(M.isotopeMass('C', 13), 13.00335483507);
  assert.equal(M.isotopeMass('H', 2), 2.01410177812);
  assert.equal(M.isotopeMass('C', 99), null);
  assert.deepEqual(M.atomicWeightRange('Cl'), { low: 35.446, high: 35.457, kind: 'interval' });
  assert.deepEqual(M.atomicWeightRange('Fe'), { low: 55.843, high: 55.847, kind: 'uncertainty' });
  assert.deepEqual(M.atomicWeightRange('Tc'), { low: 98, high: 98, kind: 'mass-number' });
});

test('bundled ES data matches the shared JSON files', () => {
  const atomic = JSON.parse(readFileSync(new URL('../../data/atomic_weights.json', import.meta.url), 'utf8'));
  const isotopes = JSON.parse(readFileSync(new URL('../../data/isotope_masses.json', import.meta.url), 'utf8'));
  assert.deepEqual(M.ELEMENT_DATA, atomic.elements);
  assert.deepEqual(M.ISOTOPE_DATA, isotopes.isotopes);
  assert.equal(atomic.schema, 'formularly.atomic-weights/1');
  assert.equal(isotopes.schema, 'formularly.isotope-masses/1');
});

test('molar masses of the reference compounds', () => {
  assert.equal(M.formatMolarMass('H2O'), '18.015 g/mol');
  assert.equal(M.formatMolarMass('NaCl'), '58.44 g/mol');
  assert.equal(M.formatMolarMass('CaCO3'), '100.09 g/mol');
  assert.equal(M.molarMass('H2O'), 18.015);
  assert.equal(M.molarMass('NaCl'), 58.44);
  assert.equal(M.molarMass('CaCO3'), 100.086);
  assert.equal(M.molarMassString('CaCO3'), '100.09');
  const details = M.molarMassDetails('CaCO3');
  assert.equal(details.exact, '100.086');
  assert.equal(details.formatted, '100.09');
  assert.equal(details.display, '100.09 g/mol');
  assert.equal(details.unit, 'g/mol');
  assert.equal(details.rounded, 100.09);
  assert.equal(details.molarMass, 100.086);
  assert.equal(details.value, 100.086);
});

test('percent composition of water and calcium carbonate', () => {
  assert.equal(M.formatPercentComposition('H2O'), 'H 11.19%, O 88.81%');
  const water = M.percentComposition('H2O');
  assert.equal(water.length, 2);
  assert.equal(water[0].element, 'H');
  assert.equal(water[0].name, 'Hydrogen');
  assert.equal(water[0].count, 2);
  assert.equal(water[0].percentText, '11.19');
  assert.equal(water[0].percent, 11.19);
  assert.equal(water[0].massText, '2.016');
  assert.equal(water[0].atomicWeightText, '1.008');
  assert.equal(water[1].element, 'O');
  assert.equal(water[1].percentText, '88.81');
  assert.equal(water[1].massText, '15.999');
  close(water[0].massFraction + water[1].massFraction, 1, 1e-12);
  close(water[0].massFraction, 2.016 / 18.015, 1e-12);
  const report = M.compositionReport('H2O');
  assert.equal(report.percentSumText, '100.00');
  assert.equal(report.percentSum, 100);
  assert.equal(report.percentResidual, 0);
  assert.deepEqual(M.percentCompositionMap('H2O'), { H: 11.19, O: 88.81 });
  close(M.massFractionMap('H2O').H, 2.016 / 18.015, 1e-12);

  assert.equal(M.formatPercentComposition('CaCO3'), 'Ca 40.04%, C 12.00%, O 47.96%');
  const caco3 = M.percentComposition('CaCO3');
  assert.deepEqual(caco3.map((e) => e.percentText), ['40.04', '12.00', '47.96']);
  assert.equal(caco3[1].massText, '12.011');
  assert.equal(caco3[2].massText, '47.997');
});

test('exact decimal arithmetic and half-up rounding', () => {
  assert.equal(M.analyzeFormula('H2O').exact, '18.015');
  assert.equal(M.analyzeFormula('NaCl').exact, '58.44');
  assert.equal(M.analyzeFormula('CaCO3').exact, '100.086');
  assert.equal(M.molarMassString('CaCO3', { sigFigs: 4 }), '100.1');
  assert.equal(M.molarMassString('H2O', { sigFigs: 4 }), '18.02');
  assert.equal(M.formatMolarMass('H2O', { decimals: 2 }), '18.02 g/mol');
  assert.equal(M.formatMolarMass('CaCO3', { decimals: 3 }), '100.086 g/mol');
  // 2 * 1.00825 + 15.999 = 18.0155 exactly -> 5 s.f. half-up gives 18.016
  assert.equal(M.molarMassString('H2O', { weights: { H: 1.00825, O: 15.999 } }), '18.016');
  assert.equal(M.analyzeFormula('H2O', { weights: { H: 1.00825, O: 15.999 } }).exact, '18.0155');
  // No binary floating-point residue in exact sums
  assert.equal(M.analyzeFormula('C6H12O6').exact, '180.156');
  assert.equal(M.analyzeFormula('Al2(SO4)3').exact, '342.132');
  assert.equal(M.analyzeFormula('Fe2O3').exact, '159.687');
});

test('hydrates: counts, water of crystallisation and breakdown', () => {
  for (const text of ['CuSO4·5H2O', 'CuSO4.5H2O', 'CuSO₄·5H₂O', 'CuSO4*5H2O']) {
    const parsed = M.parseFormula(text);
    assert.deepEqual(parsed.elements, { Cu: 1, S: 1, O: 9, H: 10 });
    assert.equal(parsed.charge, 0);
    assert.equal(parsed.waterOfCrystallization, 5);
    assert.equal(M.molarMassString(text), '249.68');
    assert.equal(M.analyzeFormula(text).exact, '249.677');
  }
  const hyd = M.hydrateReport('CuSO4·5H2O');
  assert.equal(hyd.waterOfCrystallization, 5);
  assert.equal(hyd.anhydrousMassText, '159.602');
  assert.equal(hyd.waterMassText, '90.075');
  assert.equal(hyd.waterPercentText, '36.08');
  assert.equal(hyd.waterPercent, 36.08);
  assert.equal(hyd.components.length, 2);
  assert.equal(hyd.components[0].formula, 'CuSO4');
  assert.equal(hyd.components[0].percentText, '63.92');
  assert.equal(hyd.components[1].formula, 'H2O');
  assert.equal(hyd.components[1].coefficient, 5);
  assert.equal(hyd.components[1].percentText, '36.08');
  assert.equal(hyd.components[1].water, true);

  assert.equal(M.formatMolarMass('MgSO4·7H2O'), '246.47 g/mol');
  assert.equal(M.formatMolarMass('Na2CO3·10H2O'), '286.14 g/mol');
  assert.equal(M.formatMolarMass('KAl(SO4)2·12H2O'), '474.37 g/mol');
  const gypsum = M.parseFormula('CaSO4·2H2O');
  assert.deepEqual(gypsum.elements, { Ca: 1, S: 1, O: 6, H: 4 });
  assert.equal(gypsum.waterOfCrystallization, 2);
  assert.equal(M.formatMolarMass('CaSO4·2H2O'), '172.16 g/mol');
  assert.equal(M.hydrateReport('BaCl2·2H2O').waterOfCrystallization, 2);
  assert.throws(() => M.hydrateReport('H2O'), /does not contain water/);
});

test('nested groups and bracket complexes', () => {
  assert.deepEqual(M.parseFormula('Ca(OH)2').elements, { Ca: 1, O: 2, H: 2 });
  assert.deepEqual(M.parseFormula('Al2(SO4)3').elements, { Al: 2, S: 3, O: 12 });
  assert.deepEqual(M.parseFormula('Ca3(PO4)2').elements, { Ca: 3, P: 2, O: 8 });
  assert.deepEqual(M.parseFormula('(NH4)2SO4').elements, { N: 2, H: 8, S: 1, O: 4 });
  const ferri = M.parseFormula('K3[Fe(CN)6]');
  assert.deepEqual(ferri.elements, { K: 3, Fe: 1, C: 6, N: 6 });
  assert.equal(ferri.charge, 0);
  assert.equal(M.formatMolarMass('K3[Fe(CN)6]'), '329.25 g/mol');
  const ferro = M.parseFormula('K4[Fe(CN)6]');
  assert.deepEqual(ferro.elements, { K: 4, Fe: 1, C: 6, N: 6 });
  const complex = M.parseFormula('[Cu(NH3)4]SO4·H2O');
  assert.deepEqual(complex.elements, { Cu: 1, N: 4, H: 14, S: 1, O: 5 });
  assert.equal(complex.waterOfCrystallization, 1);
  assert.equal(M.formatMolarMass('[Cu(NH3)4]SO4·H2O'), '245.74 g/mol');
});

test('charges: caret forms, trailing signs and complex ions', () => {
  for (const text of ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe²⁺']) {
    const p = M.parseFormula(text);
    assert.deepEqual(p.elements, { Fe: 1 }, text);
    assert.equal(p.charge, 2, text);
  }
  assert.deepEqual(M.parseFormula('Fe3+').elements, { Fe: 1 });
  assert.equal(M.parseFormula('Fe3+').charge, 3);
  assert.equal(M.parseFormula('Fe^3+').charge, 3);
  assert.equal(M.parseFormula('Fe^{3+}').charge, 3);
  for (const text of ['MnO4^-', 'MnO4-', 'MnO₄⁻', 'MnO4^{1-}']) {
    const p = M.parseFormula(text);
    assert.deepEqual(p.elements, { Mn: 1, O: 4 }, text);
    assert.equal(p.charge, -1, text);
  }
  for (const text of ['SO4^2-', 'SO4^{2-}', 'SO42-', 'SO4-2', 'SO₄²⁻']) {
    const p = M.parseFormula(text);
    assert.deepEqual(p.elements, { S: 1, O: 4 }, text);
    assert.equal(p.charge, -2, text);
  }
  const ammonium = M.parseFormula('NH4+');
  assert.deepEqual(ammonium.elements, { N: 1, H: 4 });
  assert.equal(ammonium.charge, 1);
  assert.equal(M.parseFormula('NH4^+').charge, 1);
  const ferricyanide = M.parseFormula('[Fe(CN)6]3-');
  assert.deepEqual(ferricyanide.elements, { Fe: 1, C: 6, N: 6 });
  assert.equal(ferricyanide.charge, -3);
  assert.equal(M.parseFormula('[Fe(CN)6]^3-').charge, -3);
  assert.equal(M.parseFormula('[Fe(CN)6]^{3-}').charge, -3);
  assert.equal(M.parseFormula('Cr2O7^2-').charge, -2);
  assert.deepEqual(M.parseFormula('Cr2O7^2-').elements, { Cr: 2, O: 7 });
  const uranyl = M.parseFormula('UO22+');
  assert.deepEqual(uranyl.elements, { U: 1, O: 2 });
  assert.equal(uranyl.charge, 2);
  assert.equal(M.parseFormula('OH-').charge, -1);
  assert.deepEqual(M.parseFormula('OH-').elements, { O: 1, H: 1 });
  const acetate = M.parseFormula('CH3COO-');
  assert.deepEqual(acetate.elements, { C: 2, H: 3, O: 2 });
  assert.equal(acetate.charge, -1);
  assert.equal(M.parseFormula('Na+Cl-').charge, 0);
  assert.equal(M.parseFormula('Fe+++').charge, 3);
  assert.equal(M.parseFormula('SO4--').charge, -2);
  assert.equal(M.parseFormula('Fe+3').charge, 3);
  const diiron = M.parseFormula('Fe_2^2+');
  assert.deepEqual(diiron.elements, { Fe: 2 });
  assert.equal(diiron.charge, 2);
  const electron = M.parseFormula('e-');
  assert.deepEqual(electron.elements, {});
  assert.equal(electron.charge, -1);
  assert.equal(M.molarMassString('e-'), '0.00054858');
  // Ionic charge does not change the molar mass (electron mass is neglected)
  assert.equal(M.molarMass('Fe3+'), M.molarMass('Fe'));
  assert.equal(M.molarMass('SO4^2-'), M.molarMass('SO4'));
});

test('isotopes: deuterium, carbon-13, uranium-238 and fallback masses', () => {
  const heavy = M.analyzeFormula('D2O');
  assert.deepEqual(heavy.elements, { H: 2, O: 1 });
  assert.deepEqual(heavy.counts, { 'H-2': 2, O: 1 });
  assert.equal(heavy.exact, '20.02720355624');
  assert.equal(heavy.formatted, '20.027');
  assert.equal(heavy.display, '20.027 g/mol');
  assert.equal(M.parseFormula('H2O').hasIsotopes, false);
  assert.equal(heavy.hasIsotopes, true);
  assert.deepEqual(heavy.isotopes, [{ element: 'H', massNumber: 2, count: 2, label: 'D' }]);

  assert.deepEqual(M.parseFormula('^2H2O').counts, { 'H-2': 2, O: 1 });
  assert.deepEqual(M.parseFormula('[2H]2O').counts, { 'H-2': 2, O: 1 });
  assert.deepEqual(M.parseFormula('T2O').counts, { 'H-3': 2, O: 1 });

  const co2 = M.analyzeFormula('^13CO2');
  assert.deepEqual(co2.counts, { 'C-13': 1, O: 2 });
  assert.equal(co2.exact, '45.00135483507');
  assert.equal(co2.formatted, '45.001');
  assert.deepEqual(M.parseFormula('^{13}_{6}C').counts, { 'C-13': 1 });
  assert.deepEqual(M.parseFormula('[13C]O2').counts, { 'C-13': 1, O: 2 });
  assert.deepEqual(M.parseFormula('^{13}C^{18}O2').counts, { 'C-13': 1, 'O-18': 2 });

  const uranium = M.analyzeFormula('^{238}_{92}U');
  assert.equal(uranium.exact, '238.0507884');
  assert.deepEqual(M.parseFormula('U-238').counts, { 'U-238': 1 });
  assert.deepEqual(M.parseFormula('[238U]').counts, { 'U-238': 1 });
  assert.deepEqual(M.parseFormula('UO2^2+').elements, { U: 1, O: 2 });

  const unknown = M.analyzeFormula('^99Tc');
  assert.equal(unknown.formatted, '99');
  assert.equal(unknown.approximateIsotopes, true);
  assert.equal(unknown.warnings.length, 1);
  assert.match(unknown.warnings[0], /Tc-99/);
});

test('coefficients and state symbols', () => {
  const two = M.parseFormula('2H2O');
  assert.equal(two.coefficient, 2);
  assert.deepEqual(two.elements, { H: 2, O: 1 });
  assert.equal(M.molarMass('2H2O'), 18.015);
  const half = M.parseFormula('0.5O2');
  assert.equal(half.coefficient, 0.5);
  assert.deepEqual(half.elements, { O: 2 });
  assert.equal(M.parseFormula('NaCl(aq)').state, 'aq');
  assert.equal(M.parseFormula('CuSO4·5H2O(s)').state, 's');
  assert.equal(M.parseFormula('H2O(g)').state, 'g');
  assert.equal(M.parseFormula('Fe(s)').state, 's');
  assert.equal(M.parseFormula('Br2(l)').state, 'l');
  assert.deepEqual(M.parseFormula('CuSO4·5H2O(s)').elements, { Cu: 1, S: 1, O: 9, H: 10 });
  assert.equal(M.parseFormula('H2O(l)').formula, 'H2O');
  assert.deepEqual(M.parseFormula('CaCO3(s)').states, ['s']);
});

test('Unicode and LaTeX input normalisation', () => {
  assert.deepEqual(M.parseFormula('H₂O').elements, { H: 2, O: 1 });
  assert.deepEqual(M.parseFormula('SO₄²⁻').elements, { S: 1, O: 4 });
  assert.equal(M.parseFormula('SO₄²⁻').charge, -2);
  assert.equal(M.parseFormula('Fe²⁺').charge, 2);
  assert.equal(M.parseFormula('MnO₄⁻').charge, -1);
  assert.deepEqual(M.parseFormula('CuSO₄·5H₂O').elements, { Cu: 1, S: 1, O: 9, H: 10 });
  assert.deepEqual(M.parseFormula('\\ce{CH4}').elements, { C: 1, H: 4 });
  assert.equal(M.parseFormula('\\ce{Fe^{2+}}').charge, 2);
  assert.deepEqual(M.parseFormula('\\ce{SO4^2-}').elements, { S: 1, O: 4 });
  assert.equal(M.parseFormula('\\ce{SO4^2-}').charge, -2);
  assert.equal(M.parseFormula('\\ce{MnO4^-}').charge, -1);
  assert.deepEqual(M.parseFormula('\\mathrm{SO_4^{2-}}').elements, { S: 1, O: 4 });
  assert.deepEqual(M.parseFormula('H_2O').elements, { H: 2, O: 1 });
  assert.deepEqual(M.parseFormula('^{238}U').counts, { 'U-238': 1 });
  assert.deepEqual(M.parseFormula('²³⁸U').counts, { 'U-238': 1 });
  assert.equal(M.formatMolarMass('\\ce{H2O}'), '18.015 g/mol');
  assert.equal(M.formatMolarMass('  H2O  '), '18.015 g/mol');
});

test('mass fractions and element masses', () => {
  assert.equal(M.massFraction('H2O', 'H') + M.massFraction('H2O', 'O'), 1);
  close(M.massFraction('H2O', 'H'), 2.016 / 18.015, 1e-12);
  close(M.massOfElement('H2O', 'H', 100), 11.19067443796836, 1e-9);
  close(M.massOfElement('CaCO3', 'Ca', 50), 50 * 40.078 / 100.086, 1e-9);
  assert.throws(() => M.massFraction('H2O', 'Na'), /not present/);
  assert.throws(() => M.massOfElement('H2O', 'H', Number.NaN), /sampleMass/);
});

test('object, Map and count-map inputs', () => {
  assert.equal(M.molarMass({ H: 2, O: 1 }), 18.015);
  assert.equal(M.molarMass({ elements: { H: 2, O: 1 }, charge: 0 }), 18.015);
  assert.equal(M.molarMass(new Map([['H', 2], ['O', 1]])), 18.015);
  assert.equal(M.molarMassFromCounts({ Na: 1, Cl: 1 }), 58.44);
  assert.equal(M.formulaFromCounts({ H: 2, O: 1 }), 'H2O');
  assert.equal(M.formulaFromCounts({ Na: 1, Cl: 1 }), 'NaCl');
  assert.equal(M.hillFormula({ C: 1, H: 2, O: 1 }), 'CH2O');
  assert.equal(M.hillFormula({ O: 1, H: 2 }), 'H2O');
  assert.equal(M.hillFormula({ C: 2, H: 6, O: 1 }), 'C2H6O');
  assert.deepEqual(M.analyzeFormula({ H: 2, O: 1 }).elements, { H: 2, O: 1 });
  assert.throws(() => M.molarMass({ Xx: 2 }), /Unknown element/);
  assert.throws(() => M.molarMass({ H: 1.5 }), /whole number/);
  assert.throws(() => M.molarMass({ H: -1 }), /Invalid count/);
  assert.throws(() => M.molarMass(42), /Expected a formula/);
});

test('mole and mass conversions', () => {
  close(M.molesFromMass('H2O', 18.015), 1, 1e-12);
  close(M.molesFromMass('CaCO3', 100.086), 1, 1e-12);
  close(M.massFromMoles('H2O', 2), 36.03, 1e-12);
  close(M.massFromMoles('NaCl', 0.5), 29.22, 1e-12);
});

test('formatting options and percentage adjustment', () => {
  assert.equal(M.formatMolarMass('H2O', { weights: { H: 1, O: 16 } }), '18 g/mol');
  assert.equal(M.molarMass('H2O', { weights: { H: 1, O: 16 } }), 18);
  assert.equal(M.formatPercentComposition('H2O', { percentDecimals: 3 }), 'H 11.191%, O 88.809%');
  const glucose = M.analyzeFormula('C6H12O6');
  assert.equal(glucose.percentSumText, '99.99');
  assert.equal(glucose.percentResidual, 0.01);
  const adjusted = M.analyzeFormula('C6H12O6', { adjustTo100: true });
  assert.equal(adjusted.percentSumText, '100.00');
  assert.deepEqual(adjusted.composition.map((e) => e.percentText), ['40.00', '6.71', '53.29']);
  assert.equal(M.formatPercentComposition('C6H12O6', { adjustTo100: true }), 'C 40.00%, H 6.71%, O 53.29%');
});

test('molar mass uncertainty interval', () => {
  const water = M.molarMassInterval('H2O');
  assert.equal(water.low, 18.01471);
  assert.equal(water.high, 18.01599);
  assert.equal(water.lowText, '18.015');
  assert.equal(water.highText, '18.016');
  assert.ok(water.low < 18.015 && 18.015 < water.high);
  assert.equal(water.approximateIsotopes, false);
  const fe = M.molarMassInterval('Fe');
  assert.equal(fe.low, 55.843);
  assert.equal(fe.high, 55.847);
  assert.equal(M.molarMassInterval('D2O').low, 20.02723355624);
  assert.equal(M.molarMassInterval('D2O').high, 20.02797355624);
});

test('parse errors are explicit', () => {
  assert.throws(() => M.parseFormula(''), M.FormulaParseError);
  assert.throws(() => M.parseFormula('   '), /Empty formula/);
  assert.throws(() => M.parseFormula('Xx2'), /Unknown element symbol "Xx"/);
  assert.throws(() => M.parseFormula('H2O('), /Unclosed bracket/);
  assert.throws(() => M.parseFormula('H2O)'), /Unexpected character/);
  assert.throws(() => M.parseFormula('Ca(OH]2'), /Mismatched bracket/);
  assert.throws(() => M.parseFormula('H2O -> H2 + O2'), /single species/);
  assert.throws(() => M.parseFormula('2'), /coefficient must be followed/);
  assert.throws(() => M.parseFormula('abc'), /Unexpected character/);
  assert.throws(() => M.parseFormula(42), TypeError);
});

test('known compounds across the periodic table', () => {
  const cases = [
    ['KMnO4', '158.032', '158.03'],
    ['H2SO4', '98.072', '98.072'],
    ['C6H12O6', '180.156', '180.16'],
    ['NH4NO3', '80.043', '80.043'],
    ['CH4', '16.043', '16.043'],
    ['CO2', '44.009', '44.009'],
    ['H2O2', '34.014', '34.014'],
    ['Fe2O3', '159.687', '159.69'],
    ['Ca(OH)2', '74.092', '74.092'],
    ['Al2(SO4)3', '342.132', '342.13'],
    ['C8H18', '114.232', '114.23'],
    ['SF6', '146.048', '146.05'],
    ['XeF4', '207.282', '207.28'],
    ['UF6', '352.018', '352.02'],
    ['CH4N2O', '60.056', '60.056'],
    ['NaHCO3', '84.006', '84.006'],
    ['H3PO4', '97.994', '97.994'],
    ['BaCl2', '208.23', '208.23'],
    ['C2H5OH', '46.069', '46.069'],
  ];
  for (const [formula, exact, formatted] of cases) {
    const report = M.analyzeFormula(formula);
    assert.equal(report.exact, exact, formula);
    assert.equal(report.formatted, formatted, formula);
    assert.equal(report.display, `${formatted} g/mol`, formula);
  }
});

test('composition invariants over a broad formula set', () => {
  const formulas = [
    'H2O', 'NaCl', 'CaCO3', 'CuSO4·5H2O', 'KMnO4', 'C6H12O6', 'H2SO4', 'Ca(OH)2',
    'Al2(SO4)3', 'Fe2O3', 'NH4NO3', 'CH3COOH', 'MgSO4·7H2O', 'Na2CO3·10H2O',
    'K3[Fe(CN)6]', '[Cu(NH3)4]SO4·H2O', 'KAl(SO4)2·12H2O', 'Ca3(PO4)2', 'C8H18',
    'SF6', 'XeF4', 'UF6', 'C60', 'H2O2', 'NaHCO3', 'BaCl2', 'H3PO4', 'C2H5OH',
  ];
  for (const f of formulas) {
    const r = M.analyzeFormula(f);
    assert.ok(r.molarMass > 0, f);
    const total = r.composition.reduce((acc, e) => acc + e.massFraction, 0);
    close(total, 1, 1e-12);
    assert.ok(Math.abs(r.percentSum - 100) <= 0.02, `${f}: ${r.percentSum}`);
    const adjusted = M.analyzeFormula(f, { adjustTo100: true });
    assert.equal(adjusted.percentSumText, '100.00', f);
    for (const e of r.composition) {
      assert.ok(e.percent >= 0 && e.percent <= 100, f);
      assert.ok(e.massFraction > 0 && e.massFraction <= 1, f);
      assert.equal(Number(e.massText), e.mass, f);
    }
  }
});

test('molar mass is additive over formula components', () => {
  close(M.molarMass('CuSO4·5H2O'), M.molarMass('CuSO4') + 5 * M.molarMass('H2O'), 1e-9);
  close(M.molarMass('KAl(SO4)2·12H2O'), M.molarMass('KAl(SO4)2') + 12 * M.molarMass('H2O'), 1e-9);
  close(M.molarMass('CaSO4·2H2O'), M.molarMass('CaSO4') + 2 * M.molarMass('H2O'), 1e-9);
  close(M.molarMass('(NH4)2SO4'), 2 * M.molarMass('NH3') + M.molarMass('H2SO4'), 1e-9);
  close(M.molarMass('K3[Fe(CN)6]'), 3 * M.molarMass('KCN') + M.molarMass('Fe(CN)3'), 1e-9);
});

test('every element symbol round-trips through the parser and molar mass', () => {
  for (const el of M.allElements()) {
    const p = M.parseFormula(el.symbol);
    assert.deepEqual(p.elements, { [el.symbol]: 1 }, el.symbol);
    assert.equal(p.charge, 0, el.symbol);
    assert.equal(M.molarMass(el.symbol), Number(el.weight), el.symbol);
    const doubled = M.parseFormula(`${el.symbol}2`);
    assert.deepEqual(doubled.elements, { [el.symbol]: 2 }, el.symbol);
    close(M.molarMass(`${el.symbol}2`), 2 * Number(el.weight), 1e-9);
    const single = M.percentComposition(el.symbol);
    assert.equal(single.length, 1, el.symbol);
    assert.equal(single[0].percentText, '100.00', el.symbol);
  }
});

test('default export exposes the public API', () => {
  for (const name of [
    'parseFormula', 'normalizeFormula', 'analyzeFormula', 'molarMass', 'formatMolarMass',
    'percentComposition', 'formatPercentComposition', 'massFraction', 'massOfElement',
    'molarMassFromCounts', 'formulaFromCounts', 'hillFormula', 'hydrateReport',
    'molarMassInterval', 'atomicWeight', 'atomicNumber', 'elementName',
  ]) {
    assert.equal(typeof M[name], 'function', name);
    assert.equal(M.default[name], M[name], name);
  }
});
