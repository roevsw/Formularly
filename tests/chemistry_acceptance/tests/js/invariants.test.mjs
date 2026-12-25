import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as O from '../../src/oracle.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PACK = path.resolve(HERE, '../..');
const FORMULAS = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'formulas.json'), 'utf8')).formulas;
const CASES = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'cases.json'), 'utf8')).cases;

function gcd(a, b) { while (b) [a, b] = [b, a % b]; return a; }

function reducedHill(formula) {
  const { elements, charge } = O.parseFormula(formula);
  const keys = O.hillOrder(elements);
  let g = 0;
  for (const k of keys) g = gcd(g, elements[k]);
  const counts = {};
  for (const k of keys) counts[k] = elements[k] / (g || 1);
  return { formula: O.formulaFromCounts(counts), charge, elements, reduced: counts };
}

test('formula corpus: counts are positive integers and mass fractions sum to 100', () => {
  assert.ok(FORMULAS.length >= 200, `corpus too small: ${FORMULAS.length}`);
  for (const f of FORMULAS) {
    const p = O.parseFormula(f);
    for (const [el, cnt] of Object.entries(p.elements)) {
      assert.ok(Number.isInteger(cnt) && cnt > 0, `${f}: ${el} count ${cnt}`);
    }
    assert.ok(Number.isInteger(p.charge) && Math.abs(p.charge) <= 8, `${f}: charge ${p.charge}`);
    const mm = O.molarMass(f);
    assert.ok(mm > 0 && Number.isFinite(mm), `${f}: molar mass ${mm}`);
    const comp = O.percentComposition(f);
    const sum = Object.values(comp.elements).reduce((a, b) => a + b, 0);
    assert.ok(Math.abs(sum - 100) < 1e-9, `${f}: percent sum ${sum}`);
    const entries = Object.entries(comp.elements);
    for (const [el, pct] of entries) {
      assert.ok(pct > 0 && pct <= 100, `${f}: ${el} ${pct}`);
      if (entries.length > 1) assert.ok(pct < 100, `${f}: ${el} ${pct}`);
    }
  }
});

test('molar mass is additive across hydrate dots and group expansion', () => {
  const pairs = [
    ['Ca(OH)2', 'CaO2H2'],
    ['Al2(SO4)3', 'Al2S3O12'],
    ['K4[Fe(CN)6]', 'K4FeC6N6'],
    ['CuSO4·5H2O', 'CuSO4H10O5'],
    ['(NH4)2SO4', 'N2H8SO4'],
    ['Ca3(PO4)2', 'Ca3P2O8'],
    ['Al2(SO4)3·18H2O', 'Al2S3O12H36O18'],
  ];
  for (const [a, b] of pairs) {
    assert.ok(Math.abs(O.molarMass(a) - O.molarMass(b)) < 1e-9, `${a} vs ${b}`);
  }
  assert.ok(Math.abs(O.molarMass('CuSO4·5H2O') - (O.molarMass('CuSO4') + 5 * O.molarMass('H2O'))) < 1e-9);
  assert.ok(Math.abs(O.molarMass('CuSO4·5H2O') - O.molarMass('CuSO4·H10O5')) < 1e-9);
});

test('hydrate dots are equivalent to explicit water addition', () => {
  for (const base of ['CuSO4', 'MgSO4', 'CaSO4', 'Na2CO3', 'BaCl2', 'CoCl2', 'FeSO4']) {
    for (const n of [1, 2, 3, 5, 6, 7, 10]) {
      const hydrate = n === 1 ? `${base}·H2O` : `${base}·${n}H2O`;
      const expected = O.molarMass(base) + n * O.molarMass('H2O');
      assert.ok(Math.abs(O.molarMass(hydrate) - expected) < 1e-9, hydrate);
      const parsed = O.parseFormula(hydrate);
      const baseParsed = O.parseFormula(base);
      for (const el of new Set([...Object.keys(baseParsed.elements), 'H', 'O'])) {
        const expectedCount = (baseParsed.elements[el] || 0) + (el === 'H' ? 2 * n : el === 'O' ? n : 0);
        assert.equal(parsed.elements[el] || 0, expectedCount, `${hydrate}: ${el}`);
      }
      assert.equal(parsed.charge, 0, hydrate);
    }
  }
});

test('empirical formula round-trips percent composition and masses for the corpus', () => {
  let checked = 0;
  for (const f of FORMULAS) {
    const p = O.parseFormula(f);
    if (p.charge !== 0 || 'e' in p.elements) continue;
    if (Object.keys(p.elements).length === 1 && p.elements[Object.keys(p.elements)[0]] === 1) continue;
    const reduced = reducedHill(f).formula;
    const comp = O.percentComposition(f).elements;
    let total = 0;
    for (const v of Object.values(comp)) total += v;
    const percent = {};
    for (const [el, v] of Object.entries(comp)) percent[el] = (v / total) * 100;
    const emp = O.empiricalFormula({ percent });
    assert.equal(emp.formula, reduced, `${f}: percent -> ${emp.formula}`);
    const masses = {};
    for (const [el, cnt] of Object.entries(p.elements)) masses[el] = cnt * O.ATOMIC_WEIGHTS[el];
    const empMass = O.empiricalFormula({ masses });
    assert.equal(empMass.formula, reduced, `${f}: masses -> ${empMass.formula}`);
    checked++;
  }
  assert.ok(checked >= 150, `checked only ${checked} neutral formulas`);
});

test('combustion analysis recovers empirical formulas of C/H/O compounds', () => {
  const compounds = ['CH4', 'C2H6', 'C3H8', 'C4H10', 'C2H4', 'C2H2', 'C6H6', 'C2H5OH', 'CH3COOH', 'C6H12O6', 'C12H22O11', 'CH3OH', 'HCOOH', 'H2CO3'];
  const mCO2 = O.ATOMIC_WEIGHTS.C + 2 * O.ATOMIC_WEIGHTS.O;
  const mH2O = 2 * O.ATOMIC_WEIGHTS.H + O.ATOMIC_WEIGHTS.O;
  for (const f of compounds) {
    const { elements } = O.parseFormula(f);
    const M = O.molarMass(f);
    const sample = 0.1000;
    const n = sample / M;
    const co2 = n * elements.C * mCO2;
    const h2o = n * (elements.H / 2) * mH2O;
    const emp = O.empiricalFormula({ combustion: { sampleMass: sample, co2Mass: co2, h2oMass: h2o } });
    assert.equal(emp.formula, reducedHill(f).formula, f);
    assert.equal(emp.exact, true, `${f}: ratio search not exact`);
  }
});

test('stoichiometry conserves mass and scales linearly', () => {
  const r = O.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { H2: 10.0, O2: 32.0 } });
  const consumed = r.reactants.reduce((acc, sp) => acc + sp.massUsed, 0);
  const produced = r.products.reduce((acc, sp) => acc + sp.mass, 0);
  assert.ok(Math.abs(consumed - produced) < 1e-9, `${consumed} vs ${produced}`);
  assert.ok(r.excess.every(e => e.mass >= 0));
  assert.equal(r.limiting, 'O2');

  const double = O.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { H2: 20.0, O2: 64.0 } });
  assert.ok(Math.abs(double.products[0].mass - 2 * r.products[0].mass) < 1e-9);
  assert.ok(Math.abs(double.excess[0].mass - 2 * r.excess[0].mass) < 1e-9);

  // Every balanced equation in the case file must pass the conservation check.
  for (const c of CASES) {
    if (c.capability !== 'balanceEquation') continue;
    const res = O.checkConservation(c.expect.equation);
    assert.equal(res.balanced, true, `${c.id}: ${JSON.stringify(res)}`);
  }
});

test('acid-base invariants', () => {
  for (const C of [0.1, 0.01, 0.001, 0.25]) {
    const acid = O.strongAcidPH(C);
    const base = O.strongBasePH(C);
    assert.ok(Math.abs(acid.pH + base.pH - 14) < 1e-9);
    assert.ok(Math.abs(acid.H * acid.OH - 1e-14) < 1e-24);
  }
  const Ka = 1.8e-5;
  const weak = O.weakAcidPH(0.10, Ka);
  assert.ok(weak.pH > O.strongAcidPH(0.10).pH);
  assert.ok(weak.degree > 0 && weak.degree < 1);
  assert.ok(O.weakAcidPH(0.10, Ka).pH < O.weakAcidPH(0.10, Ka / 10).pH);
  assert.ok(O.weakAcidPH(0.010, Ka).pH > O.weakAcidPH(0.10, Ka).pH);
  assert.ok(Math.abs(O.weakAcidPH(0.10, Ka).H * O.weakAcidPH(0.10, Ka).OH - 1e-14) < 1e-22);
  // Exact quadratic must satisfy x^2 + Ka x - Ka C = 0.
  const x = weak.H;
  assert.ok(Math.abs(x * x + Ka * x - Ka * 0.10) < 1e-16);
  assert.ok(Math.abs(O.bufferPH({ acid: 1, base: 1, pKa: 4.76 }).pH - 4.76) < 1e-12);
  assert.ok(O.bufferPH({ acid: 1, base: 10, pKa: 4.76 }).pH > 4.76);
  const eq = O.titrationStrong({ Ca: 0.1, Va: 20, Cb: 0.1, Vb: 20 });
  assert.equal(eq.pH, 7);
  const before = O.titrationStrong({ Ca: 0.1, Va: 20, Cb: 0.1, Vb: 10 });
  const after = O.titrationStrong({ Ca: 0.1, Va: 20, Cb: 0.1, Vb: 30 });
  assert.ok(before.pH < 7 && after.pH > 7);
});

test('gas-law invariants', () => {
  const R = O.CONSTANTS.R_L_ATM;
  for (const [n, T, P] of [[1, 273.15, 1], [2, 300, 1.5], [0.5, 350, 2.0], [3, 250, 0.75]]) {
    const { V } = O.idealGas({ n, T, P });
    assert.ok(Math.abs((P * V) / (n * T) - R) < 1e-12);
    const solvedV = O.idealGas({ n, T, P });
    assert.ok(Math.abs(solvedV.V - V) < 1e-12);
    assert.ok(Math.abs(O.idealGas({ V, T, P }).n - n) < 1e-9);
    assert.ok(Math.abs(O.idealGas({ n, V, P }).T - T) < 1e-9);
    assert.ok(Math.abs(O.idealGas({ n, V, T }).P - P) < 1e-12);
  }
  const combined = O.combinedGasLaw({ P1: 1.2, V1: 3.0, T1: 300, P2: 0.8, T2: 350 });
  assert.ok(Math.abs((1.2 * 3.0) / 300 - (0.8 * combined.V2) / 350) < 1e-12);
  assert.ok(Math.abs(O.graham({ M1: 2, M2: 8 }) * O.graham({ M1: 8, M2: 2 }) - 1) < 1e-12);
  for (const M of [2.016, 28.014, 44.009]) {
    const rho = O.gasDensity({ molarMass: M, T: 298.15, P: 1 });
    assert.ok(Math.abs(O.molarMassFromDensity({ density: rho, T: 298.15, P: 1 }) - M) < 1e-9);
  }
  assert.ok(Math.abs(O.temperatureToKelvin(0, 'C') - 273.15) < 1e-12);
  assert.ok(Math.abs(O.pressureToAtm(760, 'mmHg') - 1) < 1e-12);
  assert.ok(Math.abs(O.volumeToLitre(1, 'm3') - 1000) < 1e-12);
  const real = O.vdwPressure({ n: 1, V: 22.414, T: 273.15, a: 3.59, b: 0.0427 });
  const ideal = O.idealGas({ n: 1, V: 22.414, T: 273.15 }).P;
  assert.ok(real < ideal);
});

test('solution invariants', () => {
  for (const [C1, V1, C2] of [[2.0, 50, 0.5], [6.0, 25, 0.25], [1.0, 100, 0.1], [0.5, 10, 0.05]]) {
    const d = O.dilution({ C1, V1, C2 });
    assert.ok(Math.abs(d.C1 * d.V1 - d.C2 * d.V2) < 1e-9);
    assert.ok(d.V2 > V1);
  }
  const mixed = O.mixSolutions([{ C: 0.5, V: 100 }, { C: 2.5, V: 300 }]);
  assert.ok(mixed.C >= 0.5 && mixed.C <= 2.5);
  assert.ok(Math.abs(mixed.totalMoles - (0.5 * 100 + 2.5 * 300)) < 1e-9);
  const m = O.molarityFromMass({ mass: 10, molarMass: 100, volumeL: 0.25 });
  assert.ok(Math.abs(m * 0.25 * 100 - 10) < 1e-12);
  assert.ok(Math.abs(O.massPercent({ massSolute: 5, massSolution: 20 }) - 25) < 1e-12);
  assert.ok(Math.abs(O.moleFraction({ molesA: 1, molesB: 3 }) - 0.25) < 1e-12);
  assert.ok(Math.abs(O.ppm({ massSolute: 0.001, massSolution: 1 }) - 1000) < 1e-9);
  const fromPct = O.molarityFromMassPercent({ massPercent: 10, density: 1.0, molarMass: 100 });
  assert.ok(Math.abs(fromPct - 1.0) < 1e-12);
});

test('thermochemistry and electrochemistry invariants', () => {
  const R = O.CONSTANTS.R_SI;
  const F = O.CONSTANTS.F;
  assert.ok(Math.abs(O.gibbs({ dH: 50, dS: 100, T: 0 }) - 50) < 1e-12);
  assert.ok(O.gibbs({ dH: 50, dS: 100, T: 1000 }) < 0);
  for (const K of [0.01, 1, 1e5, 1e10]) {
    const dG = O.gibbsFromK({ K, T: 298.15 });
    assert.ok(Math.abs(O.equilibriumFromGibbs({ dG, T: 298.15 }) - K) / K < 1e-9);
  }
  for (const T of [200, 298.15, 500]) {
    for (const Q of [0.1, 1, 10, 100]) {
      const E = O.nernst({ E0: 1.10, n: 2, Q, T });
      assert.ok(Math.abs(E - (1.10 - (R * T / (2 * F)) * Math.log(Q))) < 1e-12);
      if (Q === 1) assert.ok(Math.abs(E - 1.10) < 1e-12);
    }
  }
  assert.ok(Math.abs(O.eCell({ cathode: 'Zn2+/Zn', anode: 'Cu2+/Cu' }) + O.eCell({ cathode: 'Cu2+/Cu', anode: 'Zn2+/Zn' })) < 1e-12);
  const f1 = O.faraday({ current: 1, time: 1000, electrons: 2, molarMass: 63.546 });
  const f2 = O.faraday({ current: 2, time: 1000, electrons: 2, molarMass: 63.546 });
  assert.ok(Math.abs(f2.mass - 2 * f1.mass) < 1e-12);
  assert.ok(Math.abs(f1.charge - 1000) < 1e-12);
  assert.ok(Math.abs(f1.molesElectrons * F - 1000) < 1e-9);
  assert.ok(Math.abs(O.cellPotentialFromGibbs({ dG: O.gibbsFromK({ K: 1e5, T: 298.15 }), n: 2 }) - 28.54005 * 1000 / (2 * 96485.33212)) < 1e-6);
});
