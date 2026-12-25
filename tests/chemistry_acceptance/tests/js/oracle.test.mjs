import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as O from '../../src/oracle.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PACK = path.resolve(HERE, '../..');

test('core molar masses and formatting', () => {
  assert.equal(O.formatSig(O.molarMass('H2O')), '18.015');
  assert.equal(O.formatSig(O.molarMass('NaCl')), '58.44');
  assert.equal(O.formatSig(O.molarMass('CaCO3')), '100.09');
  assert.ok(Math.abs(O.molarMass('H2O') - 18.015) < 1e-12);
  assert.ok(Math.abs(O.molarMass('NaCl') - 58.44) < 1e-12);
  assert.ok(Math.abs(O.molarMass('CaCO3') - 100.086) < 1e-12);
});

test('core percent composition of water', () => {
  const { elements, molarMass } = O.percentComposition('H2O');
  assert.ok(Math.abs(molarMass - 18.015) < 1e-12);
  assert.equal(O.formatFixed(elements.H, 2), '11.19');
  assert.equal(O.formatFixed(elements.O, 2), '88.81');
  assert.ok(Math.abs(elements.H + elements.O - 100) < 1e-9);
});

test('core empirical, molecular and hydrate formulas', () => {
  assert.equal(O.empiricalFormula({ percent: { C: 40.0, H: 6.7, O: 53.3 } }).formula, 'CH2O');
  assert.equal(
    O.empiricalFormula({ combustion: { sampleMass: 0.1000, co2Mass: 0.1466, h2oMass: 0.0600 } }).formula,
    'CH2O',
  );
  assert.equal(O.molecularFormula({ empirical: 'CH2O', molarMass: 180.16 }).formula, 'C6H12O6');
  const hydrate = O.hydrateFromMassLoss({ anhydrousFormula: 'MgSO4', anhydrousMass: 0.48836, waterMass: 0.51164 });
  assert.equal(hydrate.formula, 'MgSO4·7H2O');
  assert.equal(hydrate.waters, 7);
});

test('core stoichiometry', () => {
  const r1 = O.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { H2: 4.0 } });
  assert.equal(r1.limiting, 'H2');
  assert.equal(O.formatSig(r1.products[0].mass, 3), '35.7');
  assert.ok(Math.abs(r1.products[0].mass - 35.744047619) < 1e-6);

  const r2 = O.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { H2: 10.0, O2: 32.0 } });
  assert.equal(r2.limiting, 'O2');
  assert.equal(O.formatSig(r2.products[0].mass, 3), '36');
  assert.ok(Math.abs(r2.products[0].mass - 36.03225) < 1e-4);
  assert.ok(Math.abs(r2.excess[0].mass - 5.96775) < 1e-4);
  assert.equal(r2.excess[0].formula, 'H2');

  assert.equal(O.percentYield({ actual: 30, theoretical: 36 }).percent.toFixed(2), '83.33');
});

test('core acid-base pH values', () => {
  assert.equal(O.strongAcidPH(0.010).pH.toFixed(2), '2.00');
  const weak = O.weakAcidPH(0.10, 1.8e-5);
  assert.equal(weak.pH.toFixed(2), '2.88');
  assert.ok(Math.abs(weak.pH - 2.875277) < 1e-5);
  assert.notEqual(weak.approximatePH.toFixed(2), weak.pH.toFixed(2));
  assert.equal(O.strongBasePH(0.010).pH.toFixed(2), '12.00');
  assert.equal(O.weakBasePH(0.10, 1.8e-5).pH.toFixed(2), '11.12');
  assert.equal(O.bufferPH({ acid: 0.10, base: 0.10, pKa: O.pKaFromKa(1.8e-5) }).pH.toFixed(2), '4.74');
  assert.equal(O.titrationStrong({ Ca: 0.100, Va: 25.0, Cb: 0.100, Vb: 10.0 }).pH.toFixed(2), '1.37');
  assert.equal(O.titrationStrong({ Ca: 0.100, Va: 25.0, Cb: 0.100, Vb: 25.0 }).pH, 7);
});

test('core gas molar volume and dilution', () => {
  const gas = O.idealGas({ n: 1.00, T: 273.15, P: 1.0 });
  assert.equal(O.formatSig(gas.V, 3), '22.4');
  assert.ok(Math.abs(gas.V - 22.4139695229) < 1e-9);
  assert.ok(Math.abs(O.molarVolume(273.15, 1) - gas.V) < 1e-12);

  const d = O.dilution({ C1: 2.0, V1: 50, C2: 0.50 });
  assert.equal(d.V2, 200);
  const d2 = O.dilution({ V1: 50, C2: 0.50, V2: 200 });
  assert.equal(d2.C1, 2.0);
});

test('formula parser covers ions, groups, hydrates and isotopes', () => {
  const cases = [
    ['H2O', { H: 2, O: 1 }, 0],
    ['CuSO4·5H2O', { Cu: 1, S: 1, O: 9, H: 10 }, 0],
    ['CuSO4.5H2O', { Cu: 1, S: 1, O: 9, H: 10 }, 0],
    ['Al2(SO4)3', { Al: 2, S: 3, O: 12 }, 0],
    ['Ca(OH)2', { Ca: 1, O: 2, H: 2 }, 0],
    ['K4[Fe(CN)6]', { K: 4, Fe: 1, C: 6, N: 6 }, 0],
    ['Fe2+', { Fe: 1 }, 2],
    ['Fe^2+', { Fe: 1 }, 2],
    ['Fe^{2+}', { Fe: 1 }, 2],
    ['Fe+2', { Fe: 1 }, 2],
    ['MnO4^-', { Mn: 1, O: 4 }, -1],
    ['MnO4-', { Mn: 1, O: 4 }, -1],
    ['SO4^2-', { S: 1, O: 4 }, -2],
    ['SO4^{2-}', { S: 1, O: 4 }, -2],
    ['Cr2O7^2-', { Cr: 2, O: 7 }, -2],
    ['NH4+', { N: 1, H: 4 }, 1],
    ['OH-', { O: 1, H: 1 }, -1],
    ['[Fe(CN)6]^3-', { Fe: 1, C: 6, N: 6 }, -3],
    ['Hg2^2+', { Hg: 2 }, 2],
    ['O2^-', { O: 2 }, -1],
    ['O2-', { O: 1 }, -2],
    ['^{238}U', { U: 1 }, 0],
    ['^{14}_{6}C', { C: 1 }, 0],
    ['\\ce{MnO4^-}', { Mn: 1, O: 4 }, -1],
    ['H2O(l)', { H: 2, O: 1 }, 0],
    ['e-', {}, -1],
  ];
  for (const [formula, elements, charge] of cases) {
    const parsed = O.parseFormula(formula);
    assert.deepEqual(parsed.elements, elements, formula);
    assert.equal(parsed.charge, charge, formula);
  }
  assert.throws(() => O.parseFormula('Xx2O'), /Unknown element/);
  assert.throws(() => O.parseFormula('Ca(OH2'), /Unclosed group/);
  assert.throws(() => O.parseFormula(''), /Empty formula/);
});

test('additional compounds, solutions, gases and electrochemistry', () => {
  assert.equal(O.formatSig(O.molarMass('CuSO4·5H2O')), '249.68');
  assert.equal(O.formatSig(O.molarMass('C6H12O6')), '180.16');
  const comp = O.percentComposition('H2SO4').elements;
  assert.ok(Math.abs(comp.H + comp.S + comp.O - 100) < 1e-9);

  assert.equal(O.molarityFromMass({ mass: 5.844, molarMass: 58.44, volumeL: 0.500 }), 0.2);
  assert.ok(Math.abs(O.molarityFromMassPercent({ massPercent: 98, density: 1.84, molarMass: 98.072 }) - 18.38649) < 1e-4);
  assert.equal(O.mixSolutions([{ C: 1, V: 100 }, { C: 2, V: 150 }]).C, 1.6);
  assert.ok(Math.abs(O.molalityFromMass({ massSolute: 0.50, molarMass: 58.44, massSolventKg: 0.25 }) - 0.0342231) < 1e-6);
  assert.equal(O.massPercent({ massSolute: 25, massSolution: 125 }), 20);
  assert.equal(O.moleFraction({ molesA: 0.25, molesB: 0.75 }), 0.25);
  assert.equal(O.ppm({ massSolute: 0.005, massSolution: 1 }), 5000);

  const combined = O.combinedGasLaw({ P1: 1, V1: 2, T1: 300, P2: 2, T2: 300 });
  assert.ok(Math.abs(combined.V2 - 1) < 1e-12);
  assert.ok(Math.abs(O.gasDensity({ molarMass: 44.009, T: 273.15, P: 1 }) - 1.9635) < 1e-3);
  assert.ok(Math.abs(O.molarMassFromDensity({ density: 1.9635, T: 273.15, P: 1 }) - 44.009) < 1e-2);
  assert.ok(Math.abs(O.graham({ M1: 2.016, M2: 4.0026 }) - Math.sqrt(4.0026 / 2.016)) < 1e-12);
  const dalton = O.dalton({ totalPressure: 1.0, moleFractions: { N2: 0.78, O2: 0.21, Ar: 0.01 } });
  assert.ok(Math.abs(dalton.partial.N2 - 0.78) < 1e-12);
  assert.ok(Math.abs(O.pressureToAtm(101325, 'Pa') - 1) < 1e-12);
  assert.ok(Math.abs(O.pressureToAtm(760, 'torr') - 1) < 1e-12);
  assert.equal(O.volumeToLitre(250, 'mL'), 0.25);
  assert.equal(O.temperatureToKelvin(25, 'C'), 298.15);

  const vdW = O.vdwPressure({ n: 1, V: 22.414, T: 273.15, a: 3.59, b: 0.0427 });
  assert.ok(vdW < O.idealGas({ n: 1, V: 22.414, T: 273.15 }).P);
  const vSolved = O.vdwVolume({ n: 1, T: 273.15, P: 1, a: 3.59, b: 0.0427 });
  assert.ok(Math.abs(O.vdwPressure({ n: 1, V: vSolved, T: 273.15, a: 3.59, b: 0.0427 }) - 1) < 1e-9);

  assert.equal(O.eCell({ cathode: 'Cu2+/Cu', anode: 'Zn2+/Zn' }), 1.1);
  assert.ok(Math.abs(O.nernst({ E0: 1.10, n: 2, Q: 10 }) - 1.07042) < 1e-4);
  const far = O.faraday({ current: 2.0, time: 1800, electrons: 2, molarMass: 63.546 });
  assert.ok(Math.abs(far.charge - 3600) < 1e-12);
  assert.ok(Math.abs(far.mass - 1.18549) < 1e-4);

  assert.ok(Math.abs(O.hess({ products: [[1, -393.51], [2, -285.83]], reactants: [[1, -74.81], [2, 0]] }) + 890.36) < 1e-9);
  assert.equal(O.qCalorimetry({ mass: 100, c: 4.184, deltaT: 10 }), 4184);
  assert.ok(Math.abs(O.gibbs({ dH: 100, dS: 200, T: 298.15 }) - 40.37) < 1e-9);
  assert.ok(Math.abs(O.equilibriumFromGibbs({ dG: -50, T: 298.15 }) - 574938003.49) < 1);
  assert.ok(Math.abs(O.gibbsFromK({ K: 1e5, T: 298.15 }) + 28.54005) < 1e-4);
  assert.ok(Math.abs(O.cellPotentialFromGibbs({ dG: -212.3, n: 2 }) - 1.10017) < 1e-4);
});

test('number formatting helpers', () => {
  assert.equal(O.formatSig(18.015, 5), '18.015');
  assert.equal(O.formatSig(58.44, 5), '58.44');
  assert.equal(O.formatSig(100.086, 5), '100.09');
  assert.equal(O.formatSig(35.744, 3), '35.7');
  assert.equal(O.formatSig(36.032, 3), '36');
  assert.equal(O.formatSig(22.4139695229, 3), '22.4');
  assert.equal(O.formatFixed(11.19067, 2), '11.19');
  assert.equal(O.formatFixed(88.80932, 2), '88.81');
  assert.equal(O.formatSig(0), '0');
});

test('batch CLI returns per-request results', () => {
  const requests = [
    { op: 'molarMass', formula: 'H2O' },
    { op: 'weakAcidPH', C: 0.10, Ka: 1.8e-5 },
    { op: 'dilution', C1: 2.0, V1: 50, C2: 0.50 },
    { op: 'molarMass', formula: 'Xx2O' },
  ];
  const proc = spawnSync(process.execPath, [path.join(PACK, 'src', 'oracle.js'), '--batch'], {
    input: JSON.stringify(requests),
    encoding: 'utf8',
  });
  assert.equal(proc.status, 0, proc.stderr);
  const out = JSON.parse(proc.stdout);
  assert.equal(out.length, 4);
  assert.equal(out[0].ok, true);
  assert.equal(out[0].value, 18.015);
  assert.ok(Math.abs(out[1].value.pH - 2.875277) < 1e-5);
  assert.equal(out[2].value.V2, 200);
  assert.equal(out[3].ok, false);
  assert.match(out[3].error, /Unknown element/);
});
