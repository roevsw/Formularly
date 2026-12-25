// Tests for app/js/core/thermo.js — run with: node --test tests/js/*.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import * as T from '../../app/js/core/thermo.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const close = (a, b, tol = 1e-6) => assert.ok(Math.abs(a - b) <= tol * Math.max(1, Math.abs(a), Math.abs(b)), `${a} != ${b}`);

test('data: canonical JSON and generated ES module agree', () => {
  const json = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'thermo.json'), 'utf8'));
  assert.deepEqual(T.THERMO_DATA, json);
  assert.ok(T.THERMO_DATA.species.length >= 150);
  assert.ok(T.THERMO_DATA.reductionPotentials.length >= 30);
  assert.ok(T.THERMO_DATA.specificHeats.length >= 15);
});

test('data: physical constants and molar volume', () => {
  close(T.CONSTANTS.R_J_per_mol_K, 8.314462618, 1e-9);
  close(T.CONSTANTS.F_C_per_mol, 96485.33212, 1e-5);
  close(T.CONSTANTS.standard_molar_volume_273K_1atm_L, 22.41396954, 1e-6);
  assert.equal(T.CONSTANTS.standard_molar_volume_273K_1atm_L.toFixed(1), '22.4');
});

test('data: sources cite NIST-JANAF and CRC with years', () => {
  const text = T.THERMO_DATA.meta.sources.map(s => `${s.citation} ${s.licence}`).join(' ');
  assert.match(text, /NIST/);
  assert.match(text, /1998/);
  assert.match(text, /CRC/);
  assert.match(text, /2016/);
  assert.match(text, /public domain/i);
});

test('formula parsing: charges, hydrates, brackets, states', () => {
  const cases = [
    ['Fe2+', { Fe: 1 }, 2],
    ['Fe^2+', { Fe: 1 }, 2],
    ['Fe^{2+}', { Fe: 1 }, 2],
    ['Fe²⁺', { Fe: 1 }, 2],
    ['MnO4-', { Mn: 1, O: 4 }, -1],
    ['MnO4^-', { Mn: 1, O: 4 }, -1],
    ['SO4^2-', { S: 1, O: 4 }, -2],
    ['SO₄²⁻', { S: 1, O: 4 }, -2],
    ['NH4+', { N: 1, H: 4 }, 1],
    ['Cr2O7^2-', { Cr: 2, O: 7 }, -2],
    ['[Fe(CN)6]3-', { Fe: 1, C: 6, N: 6 }, -3],
    ['Ca(OH)2', { Ca: 1, O: 2, H: 2 }, 0],
    ['Al2(SO4)3', { Al: 2, S: 3, O: 12 }, 0],
    ['K4[Fe(CN)6]', { K: 4, Fe: 1, C: 6, N: 6 }, 0],
    ['CuSO4·5H2O', { Cu: 1, S: 1, O: 9, H: 10 }, 0],
    ['CuSO4.5H2O', { Cu: 1, S: 1, O: 9, H: 10 }, 0],
    ['e-', {}, -1],
  ];
  for (const [formula, elements, charge] of cases) {
    const r = T.parseFormula(formula);
    assert.deepEqual(r.elements, elements, formula);
    assert.equal(r.charge, charge, formula);
  }
  assert.equal(T.parseFormula('H2O(l)').state, 'l');
  assert.equal(T.parseFormula('AgCl(s)').state, 's');
  assert.equal(T.parseFormula('Na+(aq, 1 M)').charge, 1);
  assert.throws(() => T.parseFormula('Xx2O'), T.ThermoError);
  assert.throws(() => T.parseFormula(''), T.ThermoError);
});

test('species lookup by name and phase', () => {
  assert.equal(T.speciesData('water').formula, 'H2O');
  assert.equal(T.speciesData('H2O').state, 'l');
  assert.equal(T.speciesData('H2O(g)').dHf, -241.82);
  assert.equal(T.speciesData('water(l)').dHf, -285.83);
  assert.equal(T.speciesData('OH-').dGf, -157.244);
  assert.throws(() => T.speciesData('H2O(s)'), T.ThermoError);
  assert.throws(() => T.speciesData('Unobtainium'), T.ThermoError);
});

test('balancing: combustion, redox, hydrates, fractional coefficients', () => {
  const cases = {
    'CH4 + O2 -> CO2 + H2O': [1, 2, 1, 2],
    'Fe2O3 + CO -> Fe + CO2': [1, 3, 2, 3],
    'C3H8 + O2 -> CO2 + H2O': [1, 5, 3, 4],
    'MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O': [1, 5, 8, 1, 5, 4],
    'Cr2O7^2- + Fe2+ + H+ -> Cr3+ + Fe3+ + H2O': [1, 6, 14, 2, 6, 7],
    'CuSO4·5H2O -> CuSO4 + H2O': [1, 1, 5],
    'Fe2+ + Cl2 -> Fe3+ + Cl-': [2, 1, 2, 2],
  };
  for (const [eq, expected] of Object.entries(cases)) {
    const r = T.balanceReaction(eq);
    assert.equal(r.verified, true, eq);
    assert.deepEqual(r.coefficients, expected, eq);
    assert.ok(r.latex.startsWith('\\ce{'));
  }
  const frac = T.parseReaction('H2 + 1/2 O2 -> H2O');
  assert.equal(frac.as_written_balanced, true);
  assert.deepEqual(frac.coefficients, [1, 0.5, 1]);
  assert.deepEqual(frac.integer_coefficients, [2, 1, 2]);
  assert.equal(frac.equation, 'H2 + 1/2 O2 -> H2O');
  assert.equal(frac.balanced_equation, '2H2 + O2 -> 2H2O');
  assert.match(T.balanceReaction('N2 + H2 ->[catalyst][heat] NH3').equation, /\[catalyst\]\[heat\]/);
  assert.throws(() => T.balanceReaction('NaCl + H2O -> NaOH + Cl2'), T.ThermoError);
});

test('thermochemistry: methane combustion', () => {
  const eq = 'CH4(g) + 2O2(g) -> CO2(g) + 2H2O(l)';
  const h = T.reactionEnthalpy(eq);
  close(h.dH_kJ, -890.36, 1e-4);
  assert.equal(h.exothermic, true);
  close(T.reactionEntropy(eq).dS_J_per_mol_K, -243.0, 1e-4);
  const g = T.reactionGibbs(eq);
  close(g.dG_kJ, -817.91, 1e-4);
  close(g.dG_from_formation_kJ, -817.9, 1e-4);
  assert.equal(g.spontaneous, true);
  assert.equal(g.classification, 'spontaneous');
  assert.ok(g.steps.length >= 5);
  const gas = T.reactionEnthalpy('CH4(g) + 2O2(g) -> CO2(g) + 2H2O(g)').dH_kJ;
  close(gas - h.dH_kJ, 2 * 44.01, 1e-3);
});

test('thermochemistry: CaCO3 decomposition and crossover temperature', () => {
  const eq = 'CaCO3(s) -> CaO(s) + CO2(g)';
  close(T.reactionEnthalpy(eq).dH_kJ, 178.32, 1e-4);
  close(T.reactionEntropy(eq).dS_J_per_mol_K, 160.59, 1e-4);
  const g = T.reactionGibbs(eq);
  close(g.dG_kJ, 130.44, 1e-4);
  close(g.T_crossover_K, 1110.4, 1e-3);
  assert.equal(g.spontaneous, false);
  assert.equal(T.reactionGibbs(eq, 1200).spontaneous, true);
});

test('thermochemistry: ammonia synthesis, neutralisation, ethanol combustion', () => {
  const nh3 = T.reactionGibbs('N2(g) + 3H2(g) -> 2NH3(g)');
  close(nh3.dH_kJ, -91.88, 1e-4);
  close(nh3.dS_J_per_mol_K, -198.75, 1e-4);
  close(nh3.dG_kJ, -32.62, 3e-3);
  close(T.reactionEnthalpy('HCl(aq) + NaOH(aq) -> NaCl(aq) + H2O(l)').dH_kJ, -55.82, 5e-3);
  close(T.reactionEnthalpy('C2H5OH(l) + 3O2(g) -> 2CO2(g) + 3H2O(l)').dH_kJ, -1366.8, 1e-3);
  assert.throws(() => T.reactionEnthalpy('S(s) + 3F2(g) -> SF6(g)'), /SF6/);
});

test('gibbsFromDeltaHDeltaS: four spontaneity cases', () => {
  const r1 = T.gibbsFromDeltaHDeltaS(-100, 50, 298.15);
  assert.equal(r1.spontaneous, true);
  assert.equal('T_crossover_K' in r1, false);
  const r2 = T.gibbsFromDeltaHDeltaS(100, -50, 298.15);
  assert.equal(r2.spontaneous, false);
  assert.equal('T_crossover_K' in r2, false);
  const r3 = T.gibbsFromDeltaHDeltaS(100, 200, 298.15);
  close(r3.T_crossover_K, 500, 1e-9);
  assert.equal(r3.spontaneous, false);
  assert.equal(T.gibbsFromDeltaHDeltaS(100, 200, 600).spontaneous, true);
  const r4 = T.gibbsFromDeltaHDeltaS(-100, -200, 298.15);
  assert.equal(r4.spontaneous, true);
  assert.equal(T.gibbsFromDeltaHDeltaS(-100, -200, 600).spontaneous, false);
  close(T.gibbsFromDeltaHDeltaS(100, 200, 500).dG_kJ, 0, 1e-9);
});

test('equilibrium constant from thermo and back', () => {
  const r = T.equilibriumConstantFromThermo('N2(g) + 3H2(g) -> 2NH3(g)');
  close(r.K, Math.exp(-r.dG_kJ * 1000 / (T.CONSTANTS.R_J_per_mol_K * 298.15)), 1e-9);
  assert.ok(r.K > 1e5 && r.K < 1e6);
  const w = T.equilibriumConstantFromThermo('H2(g) + 1/2 O2(g) -> H2O(l)');
  close(w.dG_kJ, -237.13, 5e-4);
  assert.ok(w.K > 1e40);
  close(T.deltaGFromK(w.K).dG_kJ, w.dG_kJ, 1e-5);
  close(T.deltaGFromK(1).dG_kJ, 0, 1e-12);
});

test('Hess law: 2C + O2 -> 2CO and target scaling', () => {
  const terms = [
    { equation: 'C(s) + O2(g) -> CO2(g)', dH_kJ: -393.51, factor: 2 },
    { equation: 'CO(g) + 1/2 O2(g) -> CO2(g)', dH_kJ: -283.0, factor: -2 },
  ];
  const r = T.hessLaw(terms, '2C(s) + O2(g) -> 2CO(g)');
  assert.equal(r.equation, '2C(s) + O2(g) -> 2CO(g)');
  close(r.dH_kJ, -221.02, 1e-9);
  close(r.dH_target_kJ, -221.02, 1e-9);
  assert.equal(r.matches_target, true);
  close(T.hessLaw(terms, '4C(s) + 2O2(g) -> 4CO(g)').dH_target_kJ, -442.04, 1e-9);
  assert.throws(() => T.hessLaw(terms, 'C(s) + O2(g) -> CO2(g)'), T.ThermoError);
});

test('calorimetry: q = mcΔT and solving any unknown', () => {
  const r = T.calorimetry({ mass_g: 100, cp_J_per_g_K: 4.184, delta_T_K: 25 });
  close(r.q_J, 10460, 1e-9);
  close(r.q_kJ, 10.46, 1e-9);
  assert.equal(r.solved_for, 'q_J');
  close(T.calorimetry({ q_J: 10460, cp_J_per_g_K: 4.184, delta_T_K: 25 }).mass_g, 100, 1e-9);
  close(T.calorimetry({ q_J: 10460, mass_g: 100, delta_T_K: 25 }).cp_J_per_g_K, 4.184, 1e-9);
  close(T.calorimetry({ q_J: 10460, mass_g: 100, cp_J_per_g_K: 4.184 }).delta_T_K, 25, 1e-9);
  close(T.calorimetry({ q_J: 10460, heat_capacity_J_per_K: 418.4 }).delta_T_K, 25, 1e-9);
  close(T.calorimetry({ heat_capacity_J_per_K: 418.4, delta_T_K: 25 }).q_J, 10460, 1e-9);
  assert.throws(() => T.calorimetry({ mass_g: 100, cp_J_per_g_K: 4.184, delta_T_K: 25, q_J: 10 }), T.ThermoError);
  const rc = T.reactionCalorimetry({ mass_g: 100, cp_J_per_g_K: 4.184, delta_T_K: 5, moles: 0.05 });
  close(rc.q_surroundings_J, 2092, 1e-9);
  close(rc.q_reaction_J, -2092, 1e-9);
  close(rc.dH_kJ_per_mol, -41.84, 1e-9);
  assert.throws(() => T.reactionCalorimetry({ mass_g: 100, delta_T_K: 5, moles: 0 }), T.ThermoError);
});

test('equilibrium expressions: Kc, Kp, solids omitted, Δn gas', () => {
  const r = T.equilibriumExpression('N2(g) + 3H2(g) <=> 2NH3(g)');
  assert.equal(r.kc_expression, '[NH3]^2 / ([N2][H2]^3)');
  assert.equal(r.kp_expression, 'P(NH3)^2 / (P(N2)P(H2)^3)');
  assert.equal(r.delta_n_gas, -2);
  const r2 = T.equilibriumExpression('CaCO3(s) <=> CaO(s) + CO2(g)');
  assert.equal(r2.kc_expression, '[CO2]');
  assert.equal(r2.kp_expression, 'P(CO2)');
  assert.equal(r2.delta_n_gas, 1);
  assert.equal(r2.omitted.length, 2);
  const r3 = T.equilibriumExpression('CH3COOH(aq) <=> H+(aq) + CH3COO-(aq)');
  assert.equal(r3.kc_expression, '[H+][CH3COO-] / [CH3COOH]');
  assert.equal(r3.delta_n_gas, 0);
  const r4 = T.equilibriumExpression('2H2(g) + O2(g) <=> 2H2O(g)');
  assert.equal(r4.kc_expression, '[H2O]^2 / ([H2]^2[O2])');
  assert.equal(r4.delta_n_gas, -1);
  assert.ok(r4.kc_latex.includes('\\frac'));
});

test('Kp <-> Kc conversion', () => {
  const r = T.kpFromKc(1, -2, 298.15);
  close(r.Kp, 1 / (0.082057366080960 * 298.15) ** 2, 1e-12);
  close(T.kcFromKp(r.Kp, -2, 298.15).Kc, 1, 1e-10);
  const bar = T.kpFromKc(1, -1, 298.15, 'bar').Kp;
  const atm = T.kpFromKc(1, -1, 298.15, 'atm').Kp;
  close(bar / atm, 1 / 1.01325, 1e-6);
  assert.throws(() => T.kpFromKc(1, 0, 298.15, 'torr'), T.ThermoError);
});

test('reaction quotient and direction', () => {
  const r = T.reactionQuotient('N2(g) + 3H2(g) <=> 2NH3(g)', { N2: 1, H2: 3, NH3: 0.5 });
  close(r.Q, 0.25 / 27, 1e-12);
  assert.equal(T.equilibriumDirection(r.Q, 0.5).direction, 'forward');
  assert.equal(T.equilibriumDirection(2.0, 0.5).direction, 'reverse');
  assert.equal(T.equilibriumDirection(0.5, 0.5).direction, 'equilibrium');
  const r0 = T.reactionQuotient('N2(g) + 3H2(g) <=> 2NH3(g)', { N2: 1, H2: 0, NH3: 0.5 });
  assert.equal(r0.Q, null);
  assert.equal(r0.infinite, true);
  assert.equal(T.equilibriumDirection(r0.Q, 0.5).direction, 'forward');
  assert.throws(() => T.reactionQuotient('N2(g) + 3H2(g) <=> 2NH3(g)', { N2: 1 }), T.ThermoError);
});

test('ICE: H2 + I2 <=> 2HI quadratic', () => {
  const r = T.solveICE('H2(g) + I2(g) <=> 2HI(g)', 50.0, { H2: 1, I2: 1 });
  assert.equal(r.method, 'quadratic');
  assert.equal(r.direction, 'forward');
  close(r.x, 0.7795187908, 1e-8);
  close(r.equilibrium['H2(g)'], 1 - r.x, 1e-12);
  close(r.equilibrium['HI(g)'], 2 * r.x, 1e-12);
  close(r.Q_equilibrium, 50, 1e-8);
  assert.ok(r.residual < 1e-10);
  assert.equal(r.quadratic.a, -46);
  assert.equal(r.ice.length, 3);
  assert.equal(r.ice[2].change, '+2x');
});

test('ICE: PCl5 dissociation quadratic', () => {
  const r = T.solveICE('PCl5(g) <=> PCl3(g) + Cl2(g)', 0.042, { PCl5: 1 });
  assert.equal(r.method, 'quadratic');
  close(r.x, (-0.042 + Math.sqrt(0.042 ** 2 + 4 * 0.042)) / 2, 1e-10);
  close(r.equilibrium['PCl3(g)'] ** 2 / r.equilibrium['PCl5(g)'], 0.042, 1e-9);
});

test('ICE: 0.10 M acetic acid, Ka = 1.8e-5 -> exact quadratic pH 2.88', () => {
  const r = T.solveICE('CH3COOH(aq) <=> H+(aq) + CH3COO-(aq)', 1.8e-5, { CH3COOH: 0.10 });
  assert.equal(r.method, 'quadratic');
  const h = r.equilibrium['H+(aq)'];
  close(h, 0.00133267, 1e-5);
  const ph = -Math.log10(h);
  close(ph, 2.8753, 1e-3);
  assert.equal(ph.toFixed(2), '2.88');
  const approx = -Math.log10(Math.sqrt(1.8e-5 * 0.10));
  assert.equal(approx.toFixed(2), '2.87');
});

test('ICE: N2 + 3H2 <=> 2NH3 quartic bisection', () => {
  const r = T.solveICE('N2(g) + 3H2(g) <=> 2NH3(g)', 0.10, { N2: 1, H2: 3 });
  assert.equal(r.method, 'bisection');
  assert.equal(r.polynomial_degree, 4);
  const x = r.x;
  close((2 * x) ** 2 / ((1 - x) * (3 - 3 * x) ** 3), 0.10, 1e-8);
  assert.ok(r.residual < 1e-8);
  close(r.equilibrium['N2(g)'], 1 - x, 1e-12);
  close(r.equilibrium['NH3(g)'], 2 * x, 1e-12);
});

test('ICE: reverse direction, solids, and validation', () => {
  const fwd = T.solveICE('H2(g) + I2(g) <=> 2HI(g)', 50, { H2: 1, I2: 1 });
  const rev = T.solveICE('H2(g) + I2(g) <=> 2HI(g)', 50, { HI: 2 });
  assert.equal(rev.direction, 'reverse');
  assert.ok(rev.x < 0);
  assert.equal(rev.Q0_infinite, true);
  for (const k of Object.keys(fwd.equilibrium)) close(fwd.equilibrium[k], rev.equilibrium[k], 1e-8);
  // CaCO3(s) <=> CaO(s) + CO2(g): K = [CO2]
  const solid = T.solveICE('CaCO3(s) <=> CaO(s) + CO2(g)', 0.005, { CO2: 0.02 });
  assert.equal(solid.direction, 'reverse');
  close(solid.x, -0.015, 1e-10);
  assert.deepEqual(Object.keys(solid.equilibrium), ['CO2(g)']);
  close(solid.equilibrium['CO2(g)'], 0.005, 1e-10);
  const fromZero = T.solveICE('CaCO3(s) <=> CaO(s) + CO2(g)', 0.005);
  close(fromZero.equilibrium['CO2(g)'], 0.005, 1e-10);
  assert.throws(() => T.solveICE('H2(g) + I2(g) <=> 2HI(g)', 0, { H2: 1 }), T.ThermoError);
  assert.throws(() => T.solveICE('H2O(s) <=> H2O(l)', 1), T.ThermoError);
  assert.throws(() => T.solveICE('H2(g) + I2(g) <=> 2HI(g)', 50, { H2: -1, I2: 1 }), T.ThermoError);
  assert.throws(() => T.solveICE('H2(g) + I2(g) <=> 2HI(g)', 50, { H2: 1, I2: 1, N2: 0.5 }), T.ThermoError);
});

test("van't Hoff forward, inverse and zero enthalpy", () => {
  const r = T.vanTHoff({ K1: 5.8e5, T1: 298.15, T2: 500, dH_kJ: -91.88 });
  assert.equal(r.solved_for, 'K2');
  close(r.K2, 5.8e5 * Math.exp((91880 / 8.314462618) * (1 / 500 - 1 / 298.15)), 1e-9);
  close(r.K2, 0.1841613, 1e-5);
  const back = T.vanTHoff({ K1: r.K1, K2: r.K2, T1: r.T1_K, dH_kJ: -91.88 });
  assert.equal(back.solved_for, 'T2');
  close(back.T2_K, 500, 1e-6);
  close(T.vanTHoff({ K2: r.K2, T1: 298.15, T2: 500, dH_kJ: -91.88 }).K1, 5.8e5, 1e-4);
  assert.ok(T.vanTHoff({ K1: 1, T1: 300, T2: 400, dH_kJ: 50 }).K2 > 1);
  close(T.vanTHoff({ K1: 2, T1: 300, T2: 400, dH_kJ: 0 }).K2, 2, 1e-12);
  assert.throws(() => T.vanTHoff({ K1: 1, T1: 300, dH_kJ: 10 }), T.ThermoError);
});

test('electrochemistry: Zn|Zn2+||Cu2+|Cu -> 1.10 V', () => {
  const r = T.cellFromNotation('Zn | Zn2+ || Cu2+ | Cu');
  assert.equal(r.anode, 'Zn2+/Zn');
  assert.equal(r.cathode, 'Cu2+/Cu');
  close(r.E0_cell_V, 1.1037, 1e-9);
  assert.equal(r.E0_cell_display, '1.10 V');
  assert.equal(r.n_electrons, 2);
  assert.equal(r.verified, true);
  assert.equal(r.spontaneous, true);
  close(r.dG_kJ_per_mol, -212.982, 1e-4);
  assert.ok(r.K > 1e37);
  assert.deepEqual(r.equation.split(' -> ')[0].split(' + ').sort(), ['Cu2+', 'Zn(s)']);
  assert.deepEqual(r.equation.split(' -> ')[1].split(' + ').sort(), ['Cu(s)', 'Zn2+']);
  assert.ok(r.latex.startsWith('\\ce{'));
  assert.ok(r.summary.includes('1.10 V'));
});

test('electrochemistry: other cells, notation variants, reversed cell', () => {
  close(T.cellFromNotation('Zn(s) | Zn2+(aq) || Cu2+(aq) | Cu(s)').E0_cell_V, 1.1037, 1e-9);
  close(T.cellFromNotation('Zn | Zn2+(1 M) || Cu2+(1 M) | Cu').E0_cell_V, 1.1037, 1e-9);
  const cuag = T.cellPotential('Ag+/Ag', 'Cu2+/Cu');
  close(cuag.E0_cell_V, 0.4577, 1e-9);
  assert.equal(cuag.n_electrons, 2);
  assert.equal(cuag.equation, '2Ag+ + Cu(s) -> 2Ag(s) + Cu2+');
  const alcu = T.cellPotential('Cu2+/Cu', 'Al3+/Al');
  close(alcu.E0_cell_V, 0.3419 + 1.662, 1e-9);
  assert.equal(alcu.n_electrons, 6);
  assert.equal(alcu.equation, '3Cu2+ + 2Al(s) -> 3Cu(s) + 2Al3+');
  const feag = T.cellFromNotation('Pt | Fe2+, Fe3+ || Ag+ | Ag');
  close(feag.E0_cell_V, 0.7996 - 0.771, 1e-9);
  assert.equal(feag.n_electrons, 1);
  const mno4 = T.cellPotential('MnO4-/Mn2+', 'Fe3+/Fe2+');
  close(mno4.E0_cell_V, 1.507 - 0.771, 1e-9);
  assert.equal(mno4.n_electrons, 5);
  assert.equal(mno4.equation, 'MnO4- + 8H+ + 5Fe2+ -> Mn2+ + 4H2O(l) + 5Fe3+');
  assert.equal(mno4.verified, true);
  const cr2o7 = T.cellPotential('Cr2O7^2-/Cr3+', 'Fe3+/Fe2+');
  close(cr2o7.E0_cell_V, 1.33 - 0.771, 1e-9);
  assert.equal(cr2o7.n_electrons, 6);
  assert.equal(cr2o7.equation, 'Cr2O7^2- + 14H+ + 6Fe2+ -> 2Cr3+ + 7H2O(l) + 6Fe3+');
  assert.equal(cr2o7.verified, true);
  const rev = T.cellFromNotation('Cu | Cu2+ || Zn2+ | Zn');
  close(rev.E0_cell_V, -1.1037, 1e-9);
  assert.equal(rev.spontaneous, false);
  assert.equal(T.standardPotential('Cu2+ + 2e- -> Cu(s)').id, 'Cu2+/Cu');
  assert.throws(() => T.standardPotential('Unobtainium+/Unobtainium'), T.ThermoError);
});

test('Nernst equation and ΔG = -nFE consistency', () => {
  const r = T.nernst({ E0: 1.1037, n: 2, Q: 1e-4, T: 298.15 });
  close(r.E_V, 1.1037 - (8.314462618 * 298.15 / (2 * 96485.33212)) * Math.log(1e-4), 1e-12);
  close(r.E_V, 1.1037 + 4 * 0.0295797, 1e-5);
  close(r.slope_V_per_decade, 0.05916 / 2, 1e-4);
  close(T.nernst({ E0: 0.4577, n: 2, Q: 1 }).E_V, 0.4577, 1e-12);
  const e1 = T.nernst({ E0: 0.5, n: 2, Q: 1 }).E_V;
  const e2 = T.nernst({ E0: 0.5, n: 2, Q: 10 }).E_V;
  close(e1 - e2, 0.05916 / 2, 1e-4);
  const r2 = T.nernst({ E0: 1.1037, n: 2, equation: 'Zn(s) + Cu2+(aq) -> Zn2+(aq) + Cu(s)', concentrations: { 'Zn2+': 0.1, 'Cu2+': 1.0 } });
  close(r2.Q, 0.1, 1e-12);
  close(r2.E_V, 1.1037 - (0.0591593 / 2) * Math.log10(0.1), 1e-4);
  const r310 = T.nernst({ E0: 0.4577, n: 2, Q: 0.01, T: 310 });
  close(r310.E_V, 0.4577 - (8.314462618 * 310 / (2 * 96485.33212)) * Math.log(0.01), 1e-10);
  const cell = T.cellPotential('Cu2+/Cu', 'Zn2+/Zn');
  const dg = T.deltaGFromE({ n: cell.n_electrons, E: cell.E0_cell_V });
  close(dg.dG_kJ_per_mol, cell.dG_kJ_per_mol, 1e-4);
  close(Math.log(dg.K), Math.log(cell.K), 1e-4);
  assert.throws(() => T.nernst({ E0: 1, n: 2, Q: -1 }), T.ThermoError);
  assert.throws(() => T.nernst({ E0: 1, n: 0, Q: 1 }), T.ThermoError);
});

test('Faraday electrolysis calculations', () => {
  const r = T.faraday({ current_A: 2, time_s: 3600, n: 2, molarMass_g_per_mol: 63.546 });
  close(r.charge_C, 7200, 1e-9);
  close(r.moles_electrons, 7200 / 96485.33212, 1e-12);
  close(r.moles_substance, 3600 / 96485.33212, 1e-12);
  close(r.mass_g, (3600 / 96485.33212) * 63.546, 1e-9);
  close(r.mass_g, 2.370988, 1e-4);
  close(r.time_h, 1, 1e-12);
  const r2 = T.faraday({ mass_g: 1, molarMass_g_per_mol: 63.546, n: 2, current_A: 1 });
  const expectedQ = (1 / 63.546) * 2 * 96485.33212;
  close(r2.charge_C, expectedQ, 1e-9);
  close(r2.time_s, expectedQ, 1e-9);
  const r3 = T.faraday({ charge_C: 96485.33212, n: 2, molarMass_g_per_mol: 63.546 });
  close(r3.moles_electrons, 1, 1e-12);
  close(r3.moles_substance, 0.5, 1e-12);
  close(r3.mass_g, 63.546 / 2, 1e-9);
  const r4 = T.electrolysis({ current_A: 0.5, time_min: 10, n: 1, molarMass_g_per_mol: 107.8682 });
  assert.equal(r4.tool, 'electrolysis');
  close(r4.charge_C, 300, 1e-9);
  close(r4.time_s, 600, 1e-9);
  close(r4.mass_g, (300 / 96485.33212) * 107.8682, 1e-9);
  assert.throws(() => T.faraday({ current_A: 2, time_s: 3600, charge_C: 1000, n: 2 }), T.ThermoError);
  assert.throws(() => T.faraday({ current_A: 2, time_s: 3600 }), T.ThermoError);
});

function compare(a, b, pathStr, errs, ignore = new Set(['steps', 'summary', 'polynomial'])) {
  if (typeof a === 'boolean' || typeof b === 'boolean') {
    if (a !== b) errs.push(`${pathStr}: ${a} != ${b}`);
    return;
  }
  if (a === null || b === null) {
    if (a !== b) errs.push(`${pathStr}: ${a} != ${b}`);
    return;
  }
  if (typeof a === 'number' && typeof b === 'number') {
    if (Math.abs(a - b) > 1e-6 * Math.max(1, Math.abs(a), Math.abs(b))) errs.push(`${pathStr}: ${a} != ${b}`);
    return;
  }
  if (typeof a === 'string' && typeof b === 'string') {
    if (a !== b) errs.push(`${pathStr}: ${JSON.stringify(a)} != ${JSON.stringify(b)}`);
    return;
  }
  if (Array.isArray(a) && Array.isArray(b)) {
    if (a.length !== b.length) { errs.push(`${pathStr}: length ${a.length} != ${b.length}`); return; }
    a.forEach((x, i) => compare(x, b[i], `${pathStr}[${i}]`, errs, ignore));
    return;
  }
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    const ka = Object.keys(a).filter(k => !ignore.has(k));
    const kb = Object.keys(b).filter(k => !ignore.has(k));
    const missing = ka.filter(k => !kb.includes(k)).concat(kb.filter(k => !ka.includes(k)));
    if (missing.length) errs.push(`${pathStr}: keys differ ${missing.join(', ')}`);
    for (const k of ka.filter(k => kb.includes(k))) compare(a[k], b[k], `${pathStr}.${k}`, errs, ignore);
    return;
  }
  errs.push(`${pathStr}: type mismatch ${typeof a} vs ${typeof b}`);
}

test('reaction parser keeps charges before a parenthesised phase symbol', () => {
  const r = T.parseReaction('NH4+(aq) <=> H+(aq) + NH3(aq)');
  assert.deepEqual(r.integer_coefficients, [1, 1, 1]);
  assert.equal(r.reactants[0].parsed.state, 'aq');
  const r2 = T.parseReaction('Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)');
  assert.deepEqual(r2.integer_coefficients, [1, 2, 1]);
  assert.equal(r2.products[0].parsed.charge, 1);
  assert.equal(r2.products[0].parsed.elements.N, 2);
  assert.equal(r2.products[0].parsed.state, 'aq');
});

test('coupled equilibria: AgCl solubility with ammonia complexation', () => {
  const r = T.solveCoupledEquilibria([
    { label: 'dissolution', equation: 'AgCl(s) <=> Ag+(aq) + Cl-(aq)', K: 1.8e-10 },
    { label: 'complex', equation: 'Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)', K: 1.7e7 },
  ], { NH3: 0.10 });
  assert.equal(r.ok, true);
  assert.equal(r.tool, 'solve_coupled_equilibria');
  assert.equal(r.converged, true);
  assert.ok(r.residual < 1e-9);
  assert.ok(r.max_log_residual < 1e-9);
  const eq = r.equilibrium;
  close(eq['Ag+(aq)'] * eq['Cl-(aq)'] / 1.8e-10, 1, 1e-8);
  close(eq['Ag(NH3)2^+(aq)'] / (eq['Ag+(aq)'] * eq['NH3(aq)'] ** 2) / 1.7e7, 1, 1e-8);
  close(eq['NH3(aq)'] + 2 * eq['Ag(NH3)2^+(aq)'], 0.10, 1e-10);
  close(eq['Cl-(aq)'], eq['Ag(NH3)2^+(aq)'] + eq['Ag+(aq)'], 1e-10);
  assert.ok(eq['Cl-(aq)'] > 0.004);
  close(r.extents.dissolution, eq['Cl-(aq)'], 1e-10);
  assert.deepEqual(r.reactions.map(rx => rx.status), ['active', 'active']);
  assert.equal(r.reactions[0].direction, 'forward');
  assert.deepEqual(r.equations, [
    'AgCl(s) <=> Ag+(aq) + Cl-(aq)',
    'Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)',
  ]);
  assert.ok(r.steps.some(s => s.rule === 'Conservation laws'));
  assert.match(r.summary, /Ag\(NH3\)2\^\+\(aq\)/);
});

test('coupled equilibria: complexation with weak base', () => {
  const r = T.solveCoupledEquilibria([
    { label: 'complex', equation: 'Ag+(aq) + 2NH3(aq) <=> Ag(NH3)2^+(aq)', K: 1.7e7 },
    { label: 'base', equation: 'NH3(aq) + H2O(l) <=> NH4+(aq) + OH-(aq)', K: 1.8e-5 },
  ], { 'Ag+': 0.01, NH3: 0.10 });
  const eq = r.equilibrium;
  assert.ok(r.residual < 1e-9);
  close(eq['Ag(NH3)2^+(aq)'] / (eq['Ag+(aq)'] * eq['NH3(aq)'] ** 2) / 1.7e7, 1, 1e-8);
  close(eq['NH4+(aq)'] * eq['OH-(aq)'] / eq['NH3(aq)'] / 1.8e-5, 1, 1e-8);
  close(eq['Ag+(aq)'] + eq['Ag(NH3)2^+(aq)'], 0.01, 1e-10);
  close(eq['NH3(aq)'] + eq['NH4+(aq)'] + 2 * eq['Ag(NH3)2^+(aq)'], 0.10, 1e-10);
  close(eq['Ag+(aq)'] + eq['Ag(NH3)2^+(aq)'] + eq['NH4+(aq)'] - eq['OH-(aq)'], 0.01, 1e-10);
});

test('coupled equilibria: diprotic and triprotic acids', () => {
  const d = T.solveCoupledEquilibria([
    { equation: 'H2CO3(aq) <=> H+(aq) + HCO3-(aq)', K: 4.3e-7 },
    { equation: 'HCO3-(aq) <=> H+(aq) + CO3^2-(aq)', K: 4.7e-11 },
  ], { H2CO3: 0.1 });
  const de = d.equilibrium;
  close(de['H2CO3(aq)'] + de['HCO3-(aq)'] + de['CO3^2-(aq)'], 0.1, 1e-10);
  close(de['HCO3-(aq)'] * de['H+(aq)'] / de['H2CO3(aq)'] / 4.3e-7, 1, 1e-8);
  close(de['CO3^2-(aq)'] * de['H+(aq)'] / de['HCO3-(aq)'] / 4.7e-11, 1, 1e-8);
  close(de['HCO3-(aq)'] + 2 * de['CO3^2-(aq)'], de['H+(aq)'], 1e-10);
  assert.ok(de['CO3^2-(aq)'] < 1e-9);
  assert.equal(d.method, 'Newton-Raphson in log-concentrations with conservation laws');
  assert.ok(d.iterations >= 1);

  const t = T.solveCoupledEquilibria([
    { equation: 'H3PO4(aq) <=> H+(aq) + H2PO4-(aq)', K: 7.1e-3 },
    { equation: 'H2PO4-(aq) <=> H+(aq) + HPO4^2-(aq)', K: 6.3e-8 },
    { equation: 'HPO4^2-(aq) <=> H+(aq) + PO4^3-(aq)', K: 4.5e-13 },
  ], { H3PO4: 0.1 });
  const te = t.equilibrium;
  close(te['H3PO4(aq)'] + te['H2PO4-(aq)'] + te['HPO4^2-(aq)'] + te['PO4^3-(aq)'], 0.1, 1e-10);
  close(te['H+(aq)'] * te['H2PO4-(aq)'] / te['H3PO4(aq)'] / 7.1e-3, 1, 1e-6);
  close(te['H+(aq)'] * te['HPO4^2-(aq)'] / te['H2PO4-(aq)'] / 6.3e-8, 1, 1e-6);
  close(te['H+(aq)'] * te['PO4^3-(aq)'] / te['HPO4^2-(aq)'] / 4.5e-13, 1, 1e-6);
  assert.ok(t.residual < 1e-9);
});

test('coupled equilibria: inactive reaction, single reaction and water autoionization', () => {
  const inactive = T.solveCoupledEquilibria([
    { label: 'iodine', equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50.0 },
    { label: 'bromine', equation: 'H2(g) + Br2(g) <=> 2HBr(g)', K: 1e6 },
  ], { H2: 1.0, I2: 1.0 });
  assert.deepEqual(inactive.inactive_reactions, ['bromine']);
  assert.equal(inactive.reactions[1].status, 'inactive');
  assert.equal(inactive.reactions[1].direction, 'inactive');
  assert.equal(inactive.reactions[1].extent, 0);
  assert.equal(inactive.reactions[1].Q, null);
  assert.equal(inactive.reactions[1].residual, null);
  assert.equal(inactive.equilibrium['Br2(g)'], 0);
  assert.equal(inactive.equilibrium['HBr(g)'], 0);
  const ie = inactive.equilibrium;
  close(ie['HI(g)'] ** 2 / (ie['H2(g)'] * ie['I2(g)']), 50.0, 1e-7);

  const ice = T.solveICE('H2(g) + I2(g) <=> 2HI(g)', 50.0, { H2: 1, I2: 1 });
  const single = T.solveCoupledEquilibria([{ equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50.0 }], { H2: 1, I2: 1 });
  close(single.extents.R1, ice.x, 1e-8);
  for (const sp of Object.keys(ice.equilibrium)) close(single.equilibrium[sp], ice.equilibrium[sp], 1e-8);
  assert.equal(single.reactions[0].direction, ice.direction);
  close(single.reactions[0].Q, 50.0, 1e-6);
  for (const sp of Object.keys(ice.equilibrium)) close(ie[sp], ice.equilibrium[sp], 1e-7);

  const water = T.solveCoupledEquilibria([{ equation: 'H2O(l) <=> H+(aq) + OH-(aq)', K: 1e-14 }]);
  close(water.equilibrium['H+(aq)'], 1e-7, 1e-7);
  close(water.equilibrium['OH-(aq)'], 1e-7, 1e-7);
  close(water.reactions[0].Q / 1e-14, 1, 1e-9);
});

test('coupled equilibria: dead system, input forms and validation', () => {
  const dead = T.solveCoupledEquilibria([{ equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50.0 }], {});
  assert.deepEqual(dead.equilibrium, { 'H2(g)': 0, 'I2(g)': 0, 'HI(g)': 0 });
  assert.equal(dead.iterations, 0);
  assert.equal(dead.residual, 0);
  assert.deepEqual(dead.inactive_reactions, ['R1']);
  assert.equal(dead.reactions[0].direction, 'inactive');

  const tuple = T.solveCoupledEquilibria([['H2(g) + I2(g) <=> 2HI(g)', 50.0]], { H2: 1, I2: 1 });
  const named = T.solveCoupledEquilibria({ formation: { equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50.0 } }, { H2: 1, I2: 1 });
  const options = T.solveCoupledEquilibria({ equilibria: [{ equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50.0 }], initial: { H2: 1, I2: 1 } });
  close(tuple.equilibrium['HI(g)'], 1.55903758, 1e-6);
  close(named.equilibrium['HI(g)'], 1.55903758, 1e-6);
  close(options.equilibrium['HI(g)'], 1.55903758, 1e-6);
  assert.deepEqual(Object.keys(tuple.extents), ['R1']);
  assert.deepEqual(Object.keys(named.extents), ['formation']);

  assert.throws(() => T.solveCoupledEquilibria([]), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria([{ equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 0 }]), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria([{ equation: 'H2(g) + I2(g) <=> 2HI(g)', K: -1 }]), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria([{ equation: 'H2O(s) <=> H2O(l)', K: 1 }]), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria([{ equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50 }], { N2: 1 }), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria([{ equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50 }], { H2: -1 }), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria([
    { equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50 },
    { equation: '2H2(g) + 2I2(g) <=> 4HI(g)', K: 2500 },
  ], { H2: 1, I2: 1 }), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria([
    { label: 'same', equation: 'H2(g) + I2(g) <=> 2HI(g)', K: 50 },
    { label: 'same', equation: 'H2(g) + Br2(g) <=> 2HBr(g)', K: 1e6 },
  ]), T.ThermoError);
  assert.throws(() => T.solveCoupledEquilibria(['H2(g) + I2(g) <=> 2HI(g)']), T.ThermoError);

  const merged = T.solveCoupledEquilibria([
    { equation: 'Ag+ + 2NH3 <=> Ag(NH3)2^+', K: 1.7e7 },
    { equation: 'AgCl(s) <=> Ag+(aq) + Cl-(aq)', K: 1.8e-10 },
  ], { NH3: 0.10 });
  assert.ok(Object.prototype.hasOwnProperty.call(merged.equilibrium, 'Ag+(aq)'));
  close(merged.equilibrium['Cl-(aq)'], 0.0049807, 1e-4);
});

test('JS and Python engines agree on all shared parity cases', () => {
  const pyRunner = path.join(ROOT, 'tests', 'parity_runner.py');
  const jsRunner = path.join(ROOT, 'tests', 'js', 'parity_runner.mjs');
  const cases = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests', 'parity_cases.json'), 'utf8'));
  assert.ok(cases.length >= 60);
  const pythonCmd = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  const py = spawnSync(pythonCmd, [pyRunner], { cwd: ROOT, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, env: { ...process.env, PYTHONUTF8: '1' } });
  assert.equal(py.status, 0, `python runner failed: ${py.stderr}`);
  const js = spawnSync(process.execPath, [jsRunner], { cwd: ROOT, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  assert.equal(js.status, 0, `js runner failed: ${js.stderr}`);
  const pyOut = JSON.parse(py.stdout);
  const jsOut = JSON.parse(js.stdout);
  const errs = [];
  for (const c of cases) {
    const pa = pyOut[c.id];
    const pb = jsOut[c.id];
    assert.ok(pa, `missing python result for ${c.id}`);
    assert.ok(pb, `missing js result for ${c.id}`);
    if (!pa.ok || !pb.ok) {
      assert.equal(pa.ok, pb.ok, `${c.id}: ${JSON.stringify(pa)} vs ${JSON.stringify(pb)}`);
      continue;
    }
    compare(pa.result, pb.result, c.id, errs);
  }
  assert.deepEqual(errs, [], `JS/Python mismatches:\n${errs.slice(0, 30).join('\n')}`);
});
