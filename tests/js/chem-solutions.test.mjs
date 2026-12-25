import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';
import * as S from '../../app/js/core/chem_solutions.js';

const TESTS_DIR = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(TESTS_DIR, '..', '..');
const PARITY_DIR = path.resolve(TESTS_DIR, '..', 'fixtures', 'chem_solutions');

const approx = (actual, expected, tol = 1e-9, msg = '') => {
  assert.ok(Math.abs(actual - expected) <= tol * Math.max(1, Math.abs(expected)),
    `${msg} expected ${expected}, got ${actual}`);
};

const ok = res => {
  assert.equal(res.ok, true, `expected ok, got ${JSON.stringify(res.error || res)}`);
  return res;
};

const errCode = (res, code) => {
  assert.equal(res.ok, false, `expected failure, got ${JSON.stringify(res)}`);
  assert.equal(res.error.code, code);
  return res.error;
};

test('embedded atomic weights match data/atomic-weights.json and CIAAW values', () => {
  const data = JSON.parse(fs.readFileSync(path.join(ROOT, 'data/atomic-weights.json'), 'utf8'));
  assert.equal(data.elements.length, 118);
  assert.equal(S.ELEMENTS.length, 118);
  assert.match(data.source, /IUPAC\/CIAAW/);
  assert.match(data.source, /2024/);
  assert.match(data.licence, /attribution/i);
  const seenZ = new Set();
  const seenSym = new Set();
  data.elements.forEach((e, idx) => {
    assert.equal(e.z, idx + 1);
    assert.ok(!seenZ.has(e.z));
    assert.ok(!seenSym.has(e.symbol));
    seenZ.add(e.z);
    seenSym.add(e.symbol);
    const embedded = S.ELEMENTS[idx];
    assert.equal(embedded.symbol, e.symbol);
    assert.equal(embedded.name, e.name);
    assert.equal(embedded.weight, e.weight);
    assert.equal(embedded.standard, e.standard);
    assert.ok(/^\d/.test(e.weight));
  });
  assert.equal(S.ELEMENTS[0].weight, '1.008');
  assert.equal(S.ATOMIC_WEIGHTS.H, 1.008);
  assert.equal(S.ATOMIC_WEIGHTS.C, 12.011);
  assert.equal(S.ATOMIC_WEIGHTS.O, 15.999);
  assert.equal(S.ATOMIC_WEIGHTS.Na, 22.99);
  assert.equal(S.ATOMIC_WEIGHTS.Cl, 35.45);
  assert.equal(S.ATOMIC_WEIGHTS.Ca, 40.078);
  assert.equal(data.elements.filter(e => e.standard).length, 84);
  assert.equal(S.ELEMENT_SYMBOLS[117], 'Og');
  assert.equal(S.ATOMIC_WEIGHTS.Tc, 98);
});

test('constants file matches exported constants', () => {
  const data = JSON.parse(fs.readFileSync(path.join(ROOT, 'data/constants.json'), 'utf8'));
  assert.equal(data.constants.R_SI.value, S.CONSTANTS.R_SI);
  assert.equal(data.constants.R_L_atm.value, S.CONSTANTS.R_L_atm);
  assert.equal(data.constants.Kb_water.value, S.CONSTANTS.Kb_water);
  assert.equal(data.constants.Kf_water.value, S.CONSTANTS.Kf_water);
  approx(Number(S.CONSTANTS.R_SI) / 101.325, Number(S.CONSTANTS.R_L_atm), 1e-14);
});

test('formatNumber handles exact decimals and significant figures', () => {
  assert.equal(S.formatNumber('0.30000000000000004', 5), '0.30000');
  assert.equal(S.formatNumber('0.30000000000000004', 1), '0.3');
  assert.equal(S.formatNumber('0.1', 1), '0.1');
  assert.equal(S.formatNumber(12345678, 4), '1.235×10⁷');
  assert.equal(S.formatNumber(0.0001234, 3), '0.000123');
  assert.equal(S.formatNumber(0.00001234, 3), '1.23×10⁻⁵');
  assert.equal(S.formatNumber('2.5000', 5), '2.5');
  assert.equal(S.formatNumber('-0.500', 2), '-0.5');
  assert.equal(S.formatNumber(0, 5), '0');
  assert.equal(S.formatNumber('2.675', 3), '2.68');
  errCode(S.formatNumber('abc', 3), 'INVALID_INPUT');
  errCode(S.formatNumber('1', 0), 'INVALID_INPUT');
});

test('formula parser covers groups, hydrates, charges and states', () => {
  assert.deepEqual(ok(S.parseFormula('H2O')).atoms, { H: 2, O: 1 });
  assert.deepEqual(ok(S.parseFormula('Ca(OH)2')).atoms, { Ca: 1, O: 2, H: 2 });
  assert.deepEqual(ok(S.parseFormula('Al2(SO4)3')).atoms, { Al: 2, S: 3, O: 12 });
  const hydrate = ok(S.parseFormula('CuSO4·5H2O'));
  assert.deepEqual(hydrate.atoms, { Cu: 1, S: 1, O: 9, H: 10 });
  assert.deepEqual(ok(S.parseFormula('CuSO4.5H2O')).atoms, hydrate.atoms);
  assert.deepEqual(ok(S.parseFormula('Fe2(SO4)3')).atoms, { Fe: 2, S: 3, O: 12 });
  assert.deepEqual(ok(S.parseFormula('[Fe(CN)6]^3-')).atoms, { Fe: 1, C: 6, N: 6 });
  assert.equal(ok(S.parseFormula('[Fe(CN)6]^3-')).charge, -3);
  assert.deepEqual(ok(S.parseFormula('2H2O')).atoms, { H: 4, O: 2 });
  assert.equal(ok(S.parseFormula('2H2O')).coefficient, 2);
  assert.equal(ok(S.parseFormula('NaCl(aq)')).state, 'aq');
  assert.deepEqual(ok(S.parseFormula('H₂O')).atoms, { H: 2, O: 1 });
  assert.deepEqual(ok(S.parseFormula('\\ce{SO4^{2-}}')).atoms, { S: 1, O: 4 });
  assert.equal(ok(S.parseFormula('\\ce{SO4^{2-}}')).charge, -2);

  assert.equal(ok(S.parseFormula('Na+')).charge, 1);
  const ca2 = ok(S.parseFormula('Ca2+'));
  assert.deepEqual(ca2.atoms, { Ca: 1 });
  assert.equal(ca2.charge, 2);
  const fe2 = ok(S.parseFormula('Fe2+'));
  assert.deepEqual(fe2.atoms, { Fe: 1 });
  assert.equal(fe2.charge, 2);
  assert.equal(ok(S.parseFormula('Fe^3+')).charge, 3);
  assert.equal(ok(S.parseFormula('Fe^{2+}')).charge, 2);
  assert.equal(ok(S.parseFormula('MnO4^-')).charge, -1);
  assert.deepEqual(ok(S.parseFormula('MnO4^-')).atoms, { Mn: 1, O: 4 });
  const so4 = ok(S.parseFormula('SO4^2-'));
  assert.deepEqual(so4.atoms, { S: 1, O: 4 });
  assert.equal(so4.charge, -2);
  assert.equal(ok(S.parseFormula('SO4^{2-}')).charge, -2);
  const so4plain = ok(S.parseFormula('SO42-'));
  assert.deepEqual(so4plain.atoms, { S: 1, O: 4 });
  assert.equal(so4plain.charge, -2);
  const nh4 = ok(S.parseFormula('NH4+'));
  assert.deepEqual(nh4.atoms, { N: 1, H: 4 });
  assert.equal(nh4.charge, 1);
  const acetate = ok(S.parseFormula('CH3COO-'));
  assert.deepEqual(acetate.atoms, { C: 2, H: 3, O: 2 });
  assert.equal(acetate.charge, -1);
  const superoxide = ok(S.parseFormula('O2^-'));
  assert.deepEqual(superoxide.atoms, { O: 2 });
  assert.equal(superoxide.charge, -1);
  const oxide = ok(S.parseFormula('O2-'));
  assert.deepEqual(oxide.atoms, { O: 1 });
  assert.equal(oxide.charge, -2);
  const unicodeFe = ok(S.parseFormula('Fe²⁺'));
  assert.deepEqual(unicodeFe.atoms, { Fe: 1 });
  assert.equal(unicodeFe.charge, 2);
  const unicodeSo4 = ok(S.parseFormula('SO₄²⁻'));
  assert.deepEqual(unicodeSo4.atoms, { S: 1, O: 4 });
  assert.equal(unicodeSo4.charge, -2);
  assert.equal(ok(S.parseFormula('MnO₄⁻')).charge, -1);
  assert.deepEqual(ok(S.parseFormula('CuSO4*5H2O')).atoms, { Cu: 1, S: 1, O: 9, H: 10 });

  errCode(S.parseFormula('Xx2'), 'UNKNOWN_ELEMENT');
  errCode(S.parseFormula('Ca(OH2'), 'INVALID_INPUT');
  errCode(S.parseFormula(''), 'INVALID_INPUT');
  errCode(S.parseFormula('H2O..'), 'INVALID_INPUT');
  errCode(S.parseFormula('H0'), 'INVALID_INPUT');
});

test('molar mass matches standard reference values', () => {
  const water = ok(S.molarMass('H2O'));
  assert.equal(water.value, 18.015);
  assert.equal(water.formatted, '18.015 g/mol');
  assert.equal(water.exact, '18.015');
  assert.deepEqual(water.atoms, { H: 2, O: 1 });
  assert.ok(water.steps.length >= 2);

  const salt = ok(S.molarMass('NaCl'));
  assert.equal(salt.value, 58.44);
  assert.equal(salt.formatted, '58.44 g/mol');

  const chalk = ok(S.molarMass('CaCO3'));
  assert.equal(chalk.value, 100.086);
  assert.equal(chalk.formatted, '100.09 g/mol');
  assert.equal(chalk.exact, '100.086');

  assert.equal(ok(S.molarMass('CuSO4·5H2O')).value, 249.677);
  assert.equal(ok(S.molarMass('CuSO4·5H2O')).formatted, '249.68 g/mol');
  assert.equal(ok(S.molarMass('Ca(OH)2')).value, 74.092);
  assert.equal(ok(S.molarMass('Al2(SO4)3')).value, 342.132);
  assert.equal(ok(S.molarMass('H2SO4')).value, 98.072);
  assert.equal(ok(S.molarMass('NaOH')).value, 39.997);
  assert.equal(ok(S.molarMass('KMnO4')).value, 158.032);
  assert.equal(ok(S.molarMass('KMnO4')).formatted, '158.03 g/mol');
  assert.equal(ok(S.molarMass('Fe2(SO4)3')).value, 399.858);
  assert.equal(ok(S.molarMass('C6H12O6')).formatted, '180.16 g/mol');
  assert.equal(ok(S.molarMass('SO4^2-')).value, 96.056);
  assert.equal(ok(S.molarMass('Na+')).value, 22.99);
  assert.equal(ok(S.molarMass('H2O', { sigFigs: 3 })).formatted, '18.0 g/mol');

  // additivity invariant
  approx(ok(S.molarMass('CuSO4')).value + 5 * ok(S.molarMass('H2O')).value,
    ok(S.molarMass('CuSO4·5H2O')).value, 1e-12);
  errCode(S.molarMass('Xx'), 'UNKNOWN_ELEMENT');
  errCode(S.molarMass('H2O', { sigFigs: 0 }), 'INVALID_INPUT');
});

test('percent composition matches reference values and sums to 100', () => {
  const water = ok(S.percentComposition('H2O'));
  assert.deepEqual(water.formattedLines, ['H 11.19%', 'O 88.81%']);
  assert.equal(water.composition.length, 2);
  approx(water.composition[0].percent, 11.19067443796836, 1e-12);
  approx(water.composition[1].percent, 88.80932556203165, 1e-12);
  assert.equal(water.composition[0].formatted, '11.19%');
  assert.equal(water.composition[1].formatted, '88.81%');
  assert.equal(water.molarMassFormatted, '18.015 g/mol');
  approx(water.composition.reduce((a, c) => a + c.massFraction, 0), 1, 1e-12);

  const methane = ok(S.percentComposition('CH4'));
  assert.deepEqual(methane.formattedLines, ['C 74.87%', 'H 25.13%']);
  const chalk = ok(S.percentComposition('CaCO3'));
  assert.equal(chalk.composition[0].formatted, '40.04%');
  assert.equal(chalk.composition[1].formatted, '12.00%');
  assert.equal(chalk.composition[2].formatted, '47.96%');
  const hydrate = ok(S.percentComposition('CuSO4·5H2O'));
  assert.equal(hydrate.composition[0].formatted, '25.45%');
  assert.equal(hydrate.composition.find(c => c.element === 'H').formatted, '4.037%');
  approx(hydrate.composition.reduce((a, c) => a + c.percent, 0), 100, 1e-9);
});

test('moles, molarity and solution amounts', () => {
  approx(ok(S.molesFromMass({ massG: 18.015, formula: 'H2O' })).value, 1, 1e-12);
  approx(ok(S.molesFromMass({ mass: '500 mg', molarMass: 100 })).value, 0.005, 1e-12);
  approx(ok(S.massFromMoles({ moles: 0.5, formula: 'NaCl' })).value, 29.22, 1e-12);

  const m = ok(S.molarity({ moles: 0.5, volumeML: 250 }));
  assert.equal(m.value, 2);
  assert.equal(m.formatted, '2 M');
  approx(ok(S.molarity({ moles: 0.1, volume: '200 mL' })).value, 0.5, 1e-12);
  errCode(S.molarity({ moles: 0.1, volumeL: 0 }), 'DIVIDE_BY_ZERO');
  errCode(S.molarity({ moles: -0.1, volumeL: 1 }), 'INVALID_INPUT');
  errCode(S.molarity({ moles: 0.1 }), 'INVALID_INPUT');

  approx(ok(S.molesFromMolarity({ molarity: '0.500 M', volumeML: 50 })).value, 0.025, 1e-12);
  approx(ok(S.molesFromMolarity({ molarity: 0.5, volumeL: 0.25 })).value, 0.125, 1e-12);
  approx(ok(S.molesFromMolarity({ concentration: '500 mM', volumeML: 100 })).value, 0.05, 1e-12);

  const mfm = ok(S.molarityFromMass({ massG: 11.688, formula: 'NaCl', volumeL: 0.5 }));
  assert.equal(mfm.value, 0.4);
  approx(ok(S.molarityFromMass({ massG: 5.85, formula: 'NaCl', volumeML: 500 })).value, 0.2002053388090349, 1e-12);

  approx(ok(S.massOfSolute({ molarity: 0.5, volumeL: 0.5, formula: 'NaCl' })).value, 14.61, 1e-12);
  approx(ok(S.massOfSolute({ concentration: '0.100 M', volumeML: 250, molarMass: 100 })).value, 2.5, 1e-12);

  const vfs = ok(S.volumeForSolution({ massG: 5.844, formula: 'NaCl', molarity: 0.5 }));
  assert.equal(vfs.unit, 'mL');
  approx(vfs.value, 200, 1e-12);
  approx(ok(S.volumeForSolution({ moles: 0.01, concentration: '20 mM', unit: 'L' })).value, 0.5, 1e-12);
  errCode(S.volumeForSolution({ moles: 0.01, molarity: 0, unit: 'L' }), 'DIVIDE_BY_ZERO');
});

test('molality and solvent mass', () => {
  assert.equal(ok(S.molality({ moles: 0.5, solventMassKg: 2.0 })).value, 0.25);
  assert.equal(ok(S.molality({ moles: 0.2, solventMass: '500 g' })).value, 0.4);
  assert.equal(ok(S.molality({ moles: 0.1, solventMassG: 100 })).formatted, '1 mol/kg');
  approx(ok(S.molesFromMolality({ molality: 0.5, solventMassG: 500 })).value, 0.25, 1e-12);
  approx(ok(S.molesFromMolality({ molality: '500 mmol/kg', solventMassKg: 2 })).value, 1, 1e-12);
  assert.equal(ok(S.solventMassForMolality({ molality: 0.25, moles: 0.5 })).value, 2);
  assert.equal(ok(S.solventMassForMolality({ molality: 0.25, moles: 0.5, unit: 'g' })).value, 2000);
  errCode(S.molality({ moles: 0.5, solventMassKg: 0 }), 'DIVIDE_BY_ZERO');
  errCode(S.solventMassForMolality({ molality: 0, moles: 1 }), 'INVALID_INPUT');
});

test('mass percent, volume percent, mole fraction and ppm/ppb', () => {
  assert.equal(ok(S.massPercent({ soluteMassG: 10, solutionMassG: 100 })).value, 10);
  assert.equal(ok(S.massPercent({ soluteMass: '5 g', solutionMass: '50 g' })).value, 10);
  assert.equal(ok(S.massPercent({ soluteMassG: 10, solutionMassG: 100 })).formatted, '10%');
  assert.equal(ok(S.soluteMassFromPercent({ massPercent: 25, solutionMassG: 200 })).value, 50);
  assert.equal(ok(S.solutionMassFromPercent({ percent: '10%', soluteMassG: 5 })).value, 50);
  errCode(S.massPercent({ soluteMassG: 110, solutionMassG: 100 }), 'INVALID_INPUT');
  errCode(S.massPercent({ soluteMassG: 1, solutionMassG: 0 }), 'DIVIDE_BY_ZERO');
  errCode(S.solutionMassFromPercent({ percent: 0, soluteMassG: 5 }), 'INVALID_INPUT');
  errCode(S.massPercent({ soluteMassG: 1 }), 'INVALID_INPUT');

  assert.equal(ok(S.volumePercent({ soluteVolumeML: 25, solutionVolumeML: 100 })).value, 25);
  assert.equal(ok(S.volumePercent({ soluteVolumeML: 250, solutionVolume: '1 L' })).value, 25);
  assert.equal(ok(S.massVolumePercent({ soluteMassG: 5, solutionVolumeML: 100 })).value, 5);
  const mvp = ok(S.massVolumePercent({ soluteMassG: 5, solutionVolumeML: 250 }));
  assert.equal(mvp.value, 2);
  assert.equal(mvp.gramsPerL, 20);
  errCode(S.volumePercent({ soluteVolumeML: 101, solutionVolumeML: 100 }), 'INVALID_INPUT');

  const mf = ok(S.moleFraction({ molesA: 1, molesB: 9 }));
  approx(mf.value, 0.1, 1e-12);
  assert.equal(mf.fractions.length, 2);
  approx(mf.fractions[0].moleFraction, 0.1, 1e-12);
  approx(mf.fractions[1].moleFraction, 0.9, 1e-12);
  const mf3 = ok(S.moleFraction({ components: [{ name: 'a', moles: 1 }, { name: 'b', moles: 2 }, { name: 'c', moles: 1 }] }));
  approx(mf3.fractions[1].moleFraction, 0.5, 1e-12);
  errCode(S.moleFraction({ molesA: 0, molesB: 0 }), 'DIVIDE_BY_ZERO');

  const ppm = ok(S.ppm({ soluteMassG: 0.001, solutionMassG: 1000 }));
  assert.equal(ppm.value, 1);
  assert.equal(ppm.formatted, '1 ppm');
  assert.equal(ok(S.ppb({ soluteMassG: 0.001, solutionMassG: 1000 })).value, 1000);
});

test('density and concentration interconversions', () => {
  const rho = ok(S.density({ massG: 50, volumeML: 25 }));
  assert.equal(rho.value, 2);
  assert.equal(rho.kgPerM3, 2000);
  approx(ok(S.density({ mass: '1.5 kg', volume: '1.0 L' })).value, 1.5, 1e-12);
  errCode(S.density({ massG: 1, volumeML: 0 }), 'DIVIDE_BY_ZERO');

  const hcl = ok(S.molarityFromMassPercent({ percent: 37, densityGPerML: 1.19, formula: 'HCl' }));
  approx(hcl.value, 12.076910417466674, 1e-12);
  assert.equal(hcl.formatted, '12.077 M');
  const nacl10 = ok(S.molarityFromMassPercent({ massPercent: 10, density: '1.07 g/mL', formula: 'NaCl' }));
  approx(nacl10.value, 1.8309377138945928, 1e-12);

  const w = ok(S.massPercentFromMolarity({ molarity: 1.0, densityGPerML: 1.04, formula: 'NaCl' }));
  approx(w.value, 5.619230769230769, 1e-12);
  const m = ok(S.molalityFromMolarity({ molarity: 1.0, densityGPerML: 1.04, formula: 'NaCl' }));
  approx(m.value, 1.0187864216145728, 1e-12);
  const back = ok(S.molarityFromMolality({ molality: m.value, densityGPerML: 1.04, formula: 'NaCl' }));
  approx(back.value, 1.0, 1e-12);

  const m10 = ok(S.molalityFromMassPercent({ percent: 10, formula: 'NaCl' }));
  approx(m10.value, 1.901285268841737, 1e-12);
  const w10 = ok(S.massPercentFromMolality({ molality: m10.value, formula: 'NaCl' }));
  approx(w10.value, 10, 1e-12);

  errCode(S.molarityFromMassPercent({ percent: 10, formula: 'NaCl' }), 'MISSING_DATA');
  errCode(S.massPercentFromMolarity({ molarity: 1, formula: 'NaCl' }), 'MISSING_DATA');
  errCode(S.molalityFromMassPercent({ percent: 100, formula: 'NaCl' }), 'INVALID_INPUT');
  errCode(S.molalityFromMolarity({ molarity: 20, densityGPerML: 1.0, formula: 'NaCl' }), 'INVALID_INPUT');
});

test('convertConcentration, convertVolume and convertMass', () => {
  assert.equal(ok(S.convertConcentration({ value: 2, from: 'M', to: 'mM' })).value, 2000);
  assert.equal(ok(S.convertConcentration({ value: '2 M', to: 'µM' })).value, 2000000);
  assert.equal(ok(S.convertConcentration({ value: 2, from: 'M', to: 'g/L', formula: 'NaCl' })).value, 116.88);
  approx(ok(S.convertConcentration({ value: 1, from: 'g/L', to: 'M', formula: 'NaCl' })).value, 1 / 58.44, 1e-12);
  approx(ok(S.convertConcentration({ value: 10, from: '%', to: 'M', formula: 'NaCl', densityGPerML: 1.07 })).value, 1.8309377138945928, 1e-12);
  assert.equal(ok(S.convertConcentration({ value: 10, from: '%', to: 'g/L', densityGPerML: 1.07 })).value, 107);
  assert.equal(ok(S.convertConcentration({ value: 1, from: 'ppm', to: 'ppb' })).value, 1000);
  assert.equal(ok(S.convertConcentration({ value: 1, from: 'ppm', to: 'ppq' })).value, 1000000000);
  approx(ok(S.convertConcentration({ value: 1, from: 'mol/kg', to: '%', formula: 'NaCl' })).value, 5.5213332829447115, 1e-12);
  approx(ok(S.convertConcentration({ value: 1, from: 'mol/kg', to: 'g/L', formula: 'NaCl', densityGPerML: 1.04 })).value, 57.42186614262499, 1e-12);
  assert.equal(ok(S.convertConcentration({ value: 5, from: '%w/v', to: 'g/L' })).value, 50);
  assert.equal(ok(S.convertConcentration({ value: 25, from: '%v/v', to: 'fraction' })).value, 0.25);
  assert.equal(ok(S.convertConcentration({ value: 0.25, from: 'fraction', to: '%v/v' })).value, 25);
  approx(ok(S.convertConcentration({ value: 25, from: '%v/v', to: 'g/L', soluteDensityGPerML: 0.789 })).value, 197.25, 1e-12);
  errCode(S.convertConcentration({ value: 2, from: 'M', to: 'g/L' }), 'MISSING_DATA');
  errCode(S.convertConcentration({ value: 10, from: '%', to: 'M', formula: 'NaCl' }), 'MISSING_DATA');
  errCode(S.convertConcentration({ value: 1, from: 'furlongs', to: 'M' }), 'UNKNOWN_UNIT');
  errCode(S.convertConcentration({ value: -1, from: 'M', to: 'mM' }), 'INVALID_INPUT');

  const vol = ok(S.convertVolume({ value: '250 mL', to: 'L' }));
  assert.equal(vol.value, 0.25);
  assert.equal(vol.unit, 'L');
  assert.equal(ok(S.convertVolume({ value: 2, from: 'L', to: 'mL' })).value, 2000);
  assert.equal(ok(S.convertVolume({ value: 1, from: 'm³', to: 'L' })).value, 1000);
  const mass = ok(S.convertMass({ value: 500, from: 'g', to: 'kg' }));
  assert.equal(mass.value, 0.5);
  assert.equal(ok(S.convertMass({ value: '2 mg', to: 'g' })).value, 0.002);
  assert.equal(ok(S.convertMass({ value: 1, from: 'kg', to: 'g' })).value, 1000);
});

test('dilution: 50 mL of 2.0 M diluted to 0.50 M gives 200 mL', () => {
  const d = ok(S.dilution({ c1: 2.0, v1: 50, c2: 0.50 }));
  assert.equal(d.value, 200);
  assert.equal(d.unit, 'mL');
  assert.equal(d.formatted, '200 mL');
  assert.equal(d.exact, '200');
  assert.equal(d.quantities.v2.formatted, '200 mL');
  assert.ok(d.steps.some(s => s.includes('C1V1 = C2V2')));
  assert.ok(d.steps.some(s => s.includes('200 mL')));
  assert.ok(d.steps.length >= 3);

  // Solve each of the four variables in turn.
  approx(ok(S.dilution({ c2: 0.5, v2: 200, v1: 50 })).value, 2, 1e-12);
  approx(ok(S.dilution({ c1: 2, v1: 50, v2: 200 })).value, 0.5, 1e-12);
  approx(ok(S.dilution({ c1: 2, c2: 0.5, v2: 200 })).value, 50, 1e-12);
  assert.equal(ok(S.dilution({ c1: 2, v1: '50 mL', c2: 0.5, vUnit: 'L' })).value, 0.2);
  assert.equal(ok(S.dilution({ c1: '2 M', v1: 50, v2: 200, cUnit: 'mM' })).value, 500);
  approx(ok(S.dilution({ c1: 2.0, v1: '50 mL', c2: '500 mM' })).value, 200, 1e-12);
  approx(ok(S.dilution({ c1: '12 M', c2: '0.5 M', v2: '1 L' })).value, 41.666666666666664, 1e-12);
  // Moles are conserved.
  const d2 = ok(S.dilution({ c1: 12, v1: 25, c2: 0.5 }));
  approx(d2.quantities.c1.value * d2.quantities.v1.value / 1000,
    d2.quantities.c2.value * d2.quantities.v2.value / 1000, 1e-12);

  errCode(S.dilution({ c1: 2, v1: 50 }), 'INVALID_INPUT');
  errCode(S.dilution({ c1: 2, v1: 50, c2: 0.5, v2: 200 }), 'INVALID_INPUT');
  errCode(S.dilution({ c1: 2, v1: 50, c2: 0 }), 'DIVIDE_BY_ZERO');
});

test('mixing solutions and mass percent mixing', () => {
  const mix = ok(S.mixSolutions([{ concentration: '2 M', volume: '100 mL' }, { concentration: '0 M', volume: '300 mL' }]));
  assert.equal(mix.value, 0.5);
  assert.equal(mix.formatted, '0.5 M');
  approx(mix.finalVolume.value, 400, 1e-12);
  assert.equal(mix.finalVolume.unit, 'mL');
  approx(mix.totalMoles, 0.2, 1e-12);
  // Conservation of solute
  approx(mix.value * mix.finalVolume.value / 1000, 2 * 0.1, 1e-12);

  const mix2 = ok(S.mixSolutions({ solutions: [{ concentration: 1, volume: 100 }, { concentration: 3, volume: 100 }], cUnit: 'mM' }));
  assert.equal(mix2.value, 2);
  assert.equal(mix2.unit, 'mM');
  const mix3 = ok(S.mixSolutions([{ c: 1, v: 1 }, { c: 3, v: 1 }]));
  assert.equal(mix3.value, 2);
  errCode(S.mixSolutions([]), 'INVALID_INPUT');
  errCode(S.mixSolutions([{ concentration: 1, volume: 0 }]), 'DIVIDE_BY_ZERO');

  const mp = ok(S.mixMassPercent({ parts: [{ percent: 10, massG: 100 }, { percent: 30, mass: '200 g' }] }));
  approx(mp.value, 70 / 3, 1e-12);
  approx(mp.totalMassG, 300, 1e-12);
  const mp2 = ok(S.mixMassPercent({ parts: [{ massFraction: 0.1, massG: 100 }, { massFraction: 0.3, massG: 100 }] }));
  approx(mp2.value, 20, 1e-12);
  errCode(S.mixMassPercent({ parts: [] }), 'INVALID_INPUT');
});

test('prepareDilution from concentrated stock', () => {
  const p = ok(S.prepareDilution({ stockPercent: 37, stockDensityGPerML: 1.19, formula: 'HCl', targetMolarity: 1.0, targetVolumeML: 500 }));
  approx(p.stockMolarity, 12.076910417466674, 1e-12);
  approx(p.stockVolumeML, 41.401317283670224, 1e-12);
  approx(p.solventVolumeML, 458.5986827163298, 1e-12);
  assert.equal(p.finalVolumeML, 500);
  approx(p.stockVolumeML + p.solventVolumeML, 500, 1e-12);
  assert.equal(p.unit, 'mL');
  const p2 = ok(S.prepareDilution({ stockMolarity: 2.0, targetMolarity: 0.5, targetVolumeML: 200 }));
  approx(p2.stockVolumeML, 50, 1e-12);
  approx(p2.solventVolumeML, 150, 1e-12);
  errCode(S.prepareDilution({ stockMolarity: 0.5, targetMolarity: 1, targetVolumeML: 100 }), 'INVALID_INPUT');
  errCode(S.prepareDilution({ stockMolarity: 2, targetVolumeML: 100 }), 'INVALID_INPUT');
});

test('solution stoichiometry and titration', () => {
  const eq = '2NaOH + H2SO4 -> Na2SO4 + 2H2O';
  const r = ok(S.solutionStoichiometry({
    equation: eq,
    given: { species: 'H2SO4', concentration: '0.100 M', volume: '25.0 mL' },
    target: { species: 'NaOH', concentration: '0.200 M' },
  }));
  assert.equal(r.unit, 'mL');
  approx(r.value, 25, 1e-12);
  approx(r.molesGiven, 0.0025, 1e-12);
  approx(r.molesTarget, 0.005, 1e-12);
  approx(r.massTargetG, 0.199985, 1e-12);
  approx(r.targetMolarity, 0.2, 1e-12);
  approx(r.volumeTargetL, 0.025, 1e-12);
  assert.equal(r.coefficientRatio, 2);

  const massRes = ok(S.solutionStoichiometry({
    equation: 'HCl + NaOH -> NaCl + H2O',
    given: { species: 'HCl', molarity: 1.0, volumeL: 0.1 },
    target: { species: 'NaOH', unit: 'g' },
  }));
  approx(massRes.value, 3.9997, 1e-12);
  assert.equal(massRes.unit, 'g');

  const mmolRes = ok(S.solutionStoichiometry({
    equation: 'HCl + NaOH -> NaCl + H2O',
    given: { species: 'HCl', molarity: 0.1, volumeML: 20 },
    target: { species: 'NaOH', unit: 'mmol' },
  }));
  approx(mmolRes.value, 2, 1e-12);
  assert.equal(mmolRes.unit, 'mmol');

  const saltRes = ok(S.solutionStoichiometry({
    equation: eq,
    given: { species: 'H2SO4', molarity: 0.1, volumeML: 25 },
    target: { species: 'Na2SO4', unit: 'g' },
  }));
  approx(saltRes.value, 0.35509, 1e-12);

  const ionic = ok(S.solutionStoichiometry({
    equation: 'Ag+ + Cl- -> AgCl',
    given: { species: 'Ag+', moles: 0.01 },
    target: { species: 'AgCl', unit: 'g' },
  }));
  approx(ionic.value, 1.4332, 1e-12);
  assert.equal(ionic.coefficientRatio, 1);

  const redox = ok(S.solutionStoichiometry({
    equation: 'Cu^2+ + 2e- -> Cu',
    given: { species: 'Cu^2+', moles: 0.1 },
    target: { species: 'Cu', unit: 'g' },
  }));
  approx(redox.value, 6.3546, 1e-12);

  const ionicState = ok(S.solutionStoichiometry({
    equation: 'Ag+(aq) + Cl-(aq) -> AgCl(s)',
    given: { species: 'Ag+', moles: 0.01 },
    target: { species: 'AgCl', unit: 'g' },
  }));
  approx(ionicState.value, 1.4332, 1e-12);

  const hydrate = ok(S.solutionStoichiometry({
    equation: 'CuSO4·5H2O -> CuSO4 + 5H2O',
    given: { species: 'CuSO4·5H2O', moles: 0.1 },
    target: { species: 'H2O', unit: 'g' },
  }));
  approx(hydrate.value, 9.0075, 1e-12);

  const latexArrow = ok(S.solutionStoichiometry({
    equation: '\\ce{2NaOH + H2SO4 \\rightarrow Na2SO4 + 2H2O}',
    given: { species: 'H2SO4', molarity: 0.1, volumeML: 25 },
    target: { species: 'NaOH', concentration: '0.200 M' },
  }));
  approx(latexArrow.value, 25, 1e-12);

  const tit = ok(S.titration({
    equation: eq,
    analyte: { species: 'H2SO4', concentration: '0.100 M', volume: '25.0 mL' },
    titrant: { species: 'NaOH', concentration: '0.200 M' },
  }));
  assert.equal(tit.kind, 'titration');
  approx(tit.value, 25, 1e-12);

  const bad = errCode(S.solutionStoichiometry({
    equation: 'H2 + O2 -> H2O',
    given: { species: 'H2', moles: 1 },
    target: { species: 'H2O' },
  }), 'UNBALANCED_EQUATION');
  assert.match(bad.message, /O has 2 on the left and 1 on the right/);
  errCode(S.solutionStoichiometry({
    equation: 'HCl + NaOH -> NaCl + H2O',
    given: { species: 'KCl', moles: 1 },
    target: { species: 'NaOH' },
  }), 'UNKNOWN_SPECIES');
  errCode(S.solutionStoichiometry({
    equation: 'HCl + NaOH -> NaCl + H2O',
    given: { species: 'HCl', moles: 1 },
    target: { species: 'NaOH', unit: 'mL' },
  }), 'MISSING_DATA');
  errCode(S.solutionStoichiometry({
    equation: 'HCl + NaOH -> NaCl + H2O',
    given: { species: 'HCl', moles: 1 },
    target: { species: 'NaOH', unit: 'furlong' },
  }), 'UNKNOWN_UNIT');
  errCode(S.solutionStoichiometry({
    equation: 'HCl + NaOH -> NaCl + H2O',
    given: { species: 'HCl' },
    target: { species: 'NaOH' },
  }), 'INVALID_INPUT');
});

test('colligative properties', () => {
  assert.equal(ok(S.vanHoffFactor('NaCl')).value, 2);
  assert.equal(ok(S.vanHoffFactor('CaCl2')).value, 3);
  assert.equal(ok(S.vanHoffFactor('Al2(SO4)3')).value, 5);
  assert.equal(ok(S.vanHoffFactor('C6H12O6')).value, 1);
  assert.equal(ok(S.vanHoffFactor({ formula: 'Xx', i: 2 })).value, 2);
  errCode(S.vanHoffFactor('Na2SiO3'), 'UNKNOWN_SPECIES');
  errCode(S.vanHoffFactor('Xx'), 'UNKNOWN_ELEMENT');
  errCode(S.vanHoffFactor({}), 'INVALID_INPUT');

  const bp = ok(S.boilingPointElevation({ molality: 1.0, formula: 'NaCl' }));
  approx(bp.value, 1.024, 1e-12);
  approx(bp.boilingPointC, 101.024, 1e-12);
  approx(ok(S.boilingPointElevation({ molality: 1.0, formula: 'C6H12O6' })).value, 0.512, 1e-12);
  approx(ok(S.boilingPointElevation({ molality: 0.5, i: 2, kb: 0.52 })).value, 0.52, 1e-12);
  errCode(S.boilingPointElevation({ molality: 1.0 }), 'MISSING_DATA');

  const fp = ok(S.freezingPointDepression({ molality: 1.0, formula: 'NaCl' }));
  approx(fp.value, 3.72, 1e-12);
  approx(fp.freezingPointC, -3.72, 1e-12);
  approx(ok(S.freezingPointDepression({ molality: 0.5, i: 1, kf: 5.12 })).value, 2.56, 1e-12);

  const osm = ok(S.osmoticPressure({ molarity: 0.1, temperatureK: 298.15, i: 1 }));
  approx(osm.value, 2.4465403697038224, 1e-12);
  approx(osm.kPa, 247.89570296023982, 1e-9);
  approx(ok(S.osmoticPressure({ concentration: '0.100 M', formula: 'NaCl', temperatureK: 310 })).value, 5.08755669701952, 1e-12);
  errCode(S.osmoticPressure({ molarity: 0.1 }), 'MISSING_DATA');
});

test('worked steps and JSON-ready results are present', () => {
  const results = [
    S.molarMass('H2O'),
    S.percentComposition('H2O'),
    S.dilution({ c1: 2, v1: 50, c2: 0.5 }),
    S.molarity({ moles: 0.5, volumeML: 250 }),
    S.massPercent({ soluteMassG: 10, solutionMassG: 100 }),
    S.convertConcentration({ value: 2, from: 'M', to: 'mM' }),
    S.solutionStoichiometry({
      equation: 'HCl + NaOH -> NaCl + H2O',
      given: { species: 'HCl', molarity: 1, volumeL: 0.1 },
      target: { species: 'NaOH', unit: 'g' },
    }),
  ];
  for (const r of results) {
    assert.equal(r.ok, true);
    assert.equal(typeof r.kind, 'string');
    assert.ok(Array.isArray(r.steps) && r.steps.length >= 1);
    assert.doesNotThrow(() => JSON.stringify(r));
  }
  assert.ok(results[2].steps.length >= 3);
});

test('JavaScript and Python engines agree on every parity case', t => {
  const pythonCmd = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  let python;
  try {
    python = execFileSync(pythonCmd, ['--version'], { encoding: 'utf8' }).trim();
  } catch {
    t.skip(`${pythonCmd} not available`);
    return;
  }
  assert.match(python, /Python 3/);
  const script = `
import json, sys
sys.path.insert(0, ${JSON.stringify(ROOT)})
from equation_editor import chem_solutions as S
cases = json.load(open(${JSON.stringify(path.join(PARITY_DIR, 'parity_cases.json'))}, encoding='utf-8'))
out = []
for name, args in cases:
    out.append({'case': name, 'result': getattr(S, name)(*args)})
sys.stdout.write(json.dumps(out, ensure_ascii=False))
`;
  const pyOut = JSON.parse(execFileSync(pythonCmd, ['-c', script], { encoding: 'utf8', cwd: ROOT, env: { ...process.env, PYTHONUTF8: '1' } }));
  const cases = JSON.parse(fs.readFileSync(path.join(PARITY_DIR, 'parity_cases.json'), 'utf8'));
  const jsOut = cases.map(([name, args]) => ({ case: name, result: S[name](...args) }));
  assert.equal(jsOut.length, pyOut.length);
  for (let i = 0; i < cases.length; i++) {
    assert.deepEqual(jsOut[i], pyOut[i], `parity mismatch in case ${i}: ${JSON.stringify(cases[i])}`);
  }
});
