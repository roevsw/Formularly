// Request lists shared by the oracle parity test and the reference generator.
//
// The lists are pure data so every language harness (and the recorded
// reference in acceptance/parity-reference.json) uses exactly the same
// operations, inputs and order.

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const PACK_ROOT = path.resolve(HERE, '..');

export const FORMULA_CORPUS = JSON.parse(
  fs.readFileSync(path.join(PACK_ROOT, 'acceptance', 'formulas.json'), 'utf8'),
).formulas;

export const BALANCER_EQUATIONS = [
  'H2 + O2 -> H2O', 'CH4 + O2 -> CO2 + H2O', 'C3H8 + O2 -> CO2 + H2O',
  'Fe2O3 + CO -> Fe + CO2', 'KClO3 -> KCl + O2', 'N2 + H2 -> NH3',
  'Ca(OH)2 + H3PO4 -> Ca3(PO4)2 + H2O', 'MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O',
  'Cr2O7^2- + Fe2+ + H+ -> Cr3+ + Fe3+ + H2O', 'CuSO4·5H2O -> CuSO4 + H2O',
  'Na + H2O -> NaOH + H2', 'CaCO3 -> CaO + CO2', 'AgNO3 + NaCl -> AgCl + NaNO3',
  'Al2(SO4)3 + Ca(OH)2 -> Al(OH)3 + CaSO4', 'C2H5OH + O2 -> CO2 + H2O',
  'Cu + HNO3 -> Cu(NO3)2 + NO + H2O', 'NH3 + O2 -> NO + H2O',
  'H2O2 -> H2O + O2', 'Fe + CuSO4 -> FeSO4 + Cu', 'HCl + NaOH -> NaCl + H2O',
];

// The corpus is checked with the three operations that exercise formula
// parsing, composition and molar mass; the fixed list covers the remaining
// oracle entry points.
export function buildOracleRequests(formulas = FORMULA_CORPUS) {
  const requests = [];
  for (const formula of formulas) {
    requests.push({ op: 'parseFormula', formula });
    requests.push({ op: 'molarMass', formula });
    requests.push({ op: 'percentComposition', formula });
  }
  requests.push(
    { op: 'formatSig', value: 18.015, digits: 5 },
    { op: 'formatSig', value: 100.086, digits: 5 },
    { op: 'formatSig', value: 35.744, digits: 3 },
    { op: 'formatFixed', value: 11.1906744, decimals: 2 },
    { op: 'empirical', input: { percent: { C: 40.0, H: 6.7, O: 53.3 } } },
    { op: 'empirical', input: { combustion: { sampleMass: 0.1, co2Mass: 0.1466, h2oMass: 0.06 } } },
    { op: 'empirical', input: { percent: { C: 49.48, H: 5.19, N: 28.85, O: 16.48 } } },
    { op: 'molecular', empirical: 'CH2O', molarMass: 180.16 },
    { op: 'molecular', empirical: 'C4H5N2O', molarMass: 194.19 },
    { op: 'hydrate', anhydrousFormula: 'MgSO4', anhydrousMass: 0.48836, waterMass: 0.51164 },
    { op: 'stoichiometry', equation: '2H2 + O2 -> 2H2O', given: { H2: 4.0 } },
    { op: 'stoichiometry', equation: '2H2 + O2 -> 2H2O', given: { H2: 10.0, O2: 32.0 } },
    { op: 'stoichiometry', equation: 'CaCO3 -> CaO + CO2', given: { CaCO3: 100.0 } },
    { op: 'percentYield', actual: 30.0, theoretical: 36.0 },
    { op: 'dilution', C1: 2.0, V1: 50, C2: 0.5 },
    { op: 'dilution', V1: 10, C2: 0.1, V2: 250 },
    { op: 'molarityFromMass', mass: 5.844, molarMass: 58.44, volumeL: 0.5 },
    { op: 'molarityFromMassPercent', massPercent: 98, density: 1.84, molarMass: 98.072 },
    { op: 'mixSolutions', solutions: [{ C: 1.0, V: 100.0 }, { C: 2.0, V: 150.0 }] },
    { op: 'idealGas', n: 1.0, T: 273.15, P: 1.0 },
    { op: 'idealGas', V: 10.0, n: 2.0, T: 300.0 },
    { op: 'idealGas', P: 1.0, V: 22.414, n: 1.0 },
    { op: 'molarVolume', T: 298.15, P: 1.0 },
    { op: 'combinedGasLaw', P1: 1, V1: 2, T1: 300, P2: 2, T2: 300 },
    { op: 'dalton', totalPressure: 1.0, moleFractions: { N2: 0.78, O2: 0.21, Ar: 0.01 } },
    { op: 'gasDensity', molarMass: 44.009, T: 273.15, P: 1 },
    { op: 'molarMassFromDensity', density: 1.9635, T: 273.15, P: 1 },
    { op: 'graham', M1: 2.016, M2: 4.0026 },
    { op: 'vdwPressure', n: 1, V: 22.414, T: 273.15, a: 3.59, b: 0.0427 },
    { op: 'vdwVolume', n: 1, T: 273.15, P: 1, a: 3.59, b: 0.0427 },
    { op: 'convertPressure', value: 101325, unit: 'Pa' },
    { op: 'convertPressure', value: 760, unit: 'torr' },
    { op: 'convertVolume', value: 250, unit: 'mL' },
    { op: 'convertTemperature', value: 25, unit: 'C' },
    { op: 'strongAcidPH', C: 0.01 },
    { op: 'strongBasePH', C: 0.01 },
    { op: 'weakAcidPH', C: 0.1, Ka: 1.8e-5 },
    { op: 'weakBasePH', C: 0.1, Kb: 1.8e-5 },
    { op: 'bufferPH', acid: 0.1, base: 0.1, pKa: 4.7447 },
    { op: 'pKaFromKa', Ka: 1.8e-5 },
    { op: 'titrationStrong', Ca: 0.1, Va: 25, Cb: 0.1, Vb: 10 },
    { op: 'titrationStrong', Ca: 0.1, Va: 25, Cb: 0.1, Vb: 25 },
    { op: 'hess', products: [[1, -393.51], [2, -285.83]], reactants: [[1, -74.81], [2, 0]] },
    { op: 'qCalorimetry', mass: 100, c: 4.184, deltaT: 10 },
    { op: 'gibbs', dH: 100, dS: 200, T: 298.15 },
    { op: 'equilibriumFromGibbs', dG: -50, T: 298.15 },
    { op: 'gibbsFromK', K: 1e5, T: 298.15 },
    { op: 'cellPotentialFromGibbs', dG: -212.3, n: 2 },
    { op: 'eCell', cathode: 'Cu2+/Cu', anode: 'Zn2+/Zn' },
    { op: 'nernst', E0: 1.1, n: 2, Q: 10 },
    { op: 'faraday', current: 2, time: 1800, electrons: 2, molarMass: 63.546 },
  );
  return requests;
}
