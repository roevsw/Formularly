/**
 * Test fixture: a contract-shaped engine backed by the reference oracle.
 *
 * tests/js/adapters.test.mjs loads this module through FORMULARLY_CHEM_JS to
 * verify that the adapter layer, result normalisers and comparators accept a
 * complete implementation. Reaction prediction, net ionic equations and
 * oxidation states are table lookups because they are not part of the oracle.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as O from '../../src/oracle.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CASES = JSON.parse(fs.readFileSync(path.join(HERE, '..', '..', 'acceptance', 'cases.json'), 'utf8')).cases;
const byCap = cap => CASES.filter(c => c.capability === cap);

const BALANCE = new Map(byCap('balanceEquation').map(c => [c.input.equation, c.expect.equation]));
const PREDICT = new Map(byCap('predictProducts').map(c => [JSON.stringify(c.input), c.expect]));
const NET_IONIC = new Map(byCap('netIonic').map(c => [c.input.equation, c.expect.equation]));
const OXIDATION = new Map(byCap('oxidationStates').map(c => [c.input.formula, c.expect.states]));

export function parseFormula(formula) {
  return O.parseFormula(formula);
}

export function balanceEquation(equation) {
  const expected = BALANCE.get(equation);
  if (!expected) throw new Error(`No balance fixture for ${equation}`);
  return { equation: expected };
}

export function molarMass(formula) {
  const mm = O.molarMass(formula);
  return { value: mm, formatted: `${O.formatSig(mm, 5)} g/mol` };
}

export function percentComposition(formula) {
  return { elements: O.percentComposition(formula).elements };
}

export function empiricalFormula(input) {
  return { formula: O.empiricalFormula(input).formula };
}

export function molecularFormula(input) {
  return { formula: O.molecularFormula(input).formula };
}

export function hydrateFormula(input) {
  return { formula: O.hydrateFromMassLoss(input).formula };
}

export function predictProducts(input) {
  const expected = PREDICT.get(JSON.stringify(input));
  if (!expected) throw new Error(`No prediction fixture for ${JSON.stringify(input)}`);
  return { ...expected };
}

export function netIonic(input) {
  const equation = typeof input === 'string' ? input : input.equation;
  const expected = NET_IONIC.get(equation);
  if (!expected) throw new Error(`No net ionic fixture for ${equation}`);
  return { equation: expected };
}

export function oxidationStates(input) {
  const formula = typeof input === 'string' ? input : input.formula;
  const states = OXIDATION.get(formula);
  if (!states) throw new Error(`No oxidation fixture for ${formula}`);
  return { states };
}

export function stoichiometry(input) {
  return O.stoichiometry(input);
}

export function percentYield(a, theoretical) {
  const input = (a && typeof a === 'object') ? a : { actual: a, theoretical };
  return { percent: O.percentYield(input).percent };
}

export function idealGas(a, V, n, T) {
  const inp = (a && typeof a === 'object') ? a : { P: a, V, n, T };
  return O.idealGas(inp);
}

export function molarVolume(a, P) {
  const inp = (a && typeof a === 'object') ? a : { T: a, P };
  return { V: O.molarVolume(inp.T ?? 273.15, inp.P ?? 1) };
}

export function combinedGasLaw(a, V1, T1, P2, V2, T2) {
  const inp = (a && typeof a === 'object') ? a : { P1: a, V1, T1, P2, V2, T2 };
  return O.combinedGasLaw(inp);
}

export function gasDensity(a, T, P) {
  const inp = (a && typeof a === 'object') ? a : { molarMass: a, T, P };
  return { value: O.gasDensity(inp) };
}

export function molarMassFromDensity(a, T, P) {
  const inp = (a && typeof a === 'object') ? a : { density: a, T, P };
  return { value: O.molarMassFromDensity(inp) };
}

export function graham(a, M2) {
  const inp = (a && typeof a === 'object') ? a : { M1: a, M2 };
  return { value: O.graham(inp) };
}

export function dalton(a, moleFractions) {
  const inp = (a && typeof a === 'object') ? a : { totalPressure: a, moleFractions };
  return O.dalton(inp);
}

export function convertPressure(value, unit) {
  const inp = (value && typeof value === 'object') ? value : { value, unit };
  return { value: O.pressureToAtm(inp.value, inp.unit) };
}

export function convertVolume(value, unit) {
  const inp = (value && typeof value === 'object') ? value : { value, unit };
  return { value: O.volumeToLitre(inp.value, inp.unit) };
}

export function convertTemperature(value, unit) {
  const inp = (value && typeof value === 'object') ? value : { value, unit };
  return { value: O.temperatureToKelvin(inp.value, inp.unit) };
}

export function dilution(a, V1, C2, V2) {
  const inp = (a && typeof a === 'object') ? a : { C1: a, V1, C2, V2 };
  return O.dilution(inp);
}

export function molarityFromMass(a, molarMassValue, volumeL) {
  const inp = (a && typeof a === 'object') ? a : { mass: a, molarMass: molarMassValue, volumeL };
  return { value: O.molarityFromMass(inp) };
}

export function molarityFromMassPercent(a, density, molarMassValue) {
  const inp = (a && typeof a === 'object') ? a : { massPercent: a, density, molarMass: molarMassValue };
  return { value: O.molarityFromMassPercent(inp) };
}

export function mixSolutions(a) {
  const inp = Array.isArray(a) ? a : (a && a.solutions) || [];
  return { value: O.mixSolutions(inp).C };
}

export function molality(a, molarMassValue, massSolventKg) {
  const inp = (a && typeof a === 'object') ? a : { massSolute: a, molarMass: molarMassValue, massSolventKg };
  return { value: O.molalityFromMass(inp) };
}

export function massPercent(a, massSolution) {
  const inp = (a && typeof a === 'object') ? a : { massSolute: a, massSolution };
  return { value: O.massPercent(inp) };
}

export function moleFraction(a, molesB) {
  const inp = (a && typeof a === 'object') ? a : { molesA: a, molesB };
  return { value: O.moleFraction(inp) };
}

export function ppm(a, massSolution) {
  const inp = (a && typeof a === 'object') ? a : { massSolute: a, massSolution };
  return { value: O.ppm(inp) };
}

export function strongAcidPH(a) {
  const C = (a && typeof a === 'object') ? a.C : a;
  return O.strongAcidPH(C);
}

export function strongBasePH(a) {
  const C = (a && typeof a === 'object') ? a.C : a;
  return O.strongBasePH(C);
}

export function weakAcidPH(a, Ka) {
  if (a && typeof a === 'object') return O.weakAcidPH(a.C, a.Ka);
  return O.weakAcidPH(a, Ka);
}

export function weakBasePH(a, Kb) {
  if (a && typeof a === 'object') return O.weakBasePH(a.C, a.Kb);
  return O.weakBasePH(a, Kb);
}

export function bufferPH(a, base, pKa) {
  const inp = (a && typeof a === 'object') ? a : { acid: a, base, pKa };
  return O.bufferPH(inp);
}

export function titrationStrong(a, Va, Cb, Vb) {
  const inp = (a && typeof a === 'object') ? a : { Ca: a, Va, Cb, Vb };
  return O.titrationStrong(inp);
}

export function eCell(a, anode) {
  const inp = (a && typeof a === 'object') ? a : { cathode: a, anode };
  return { value: O.eCell(inp) };
}

export function nernst(a, n, Q, T) {
  const inp = (a && typeof a === 'object') ? a : { E0: a, n, Q, T };
  return { value: O.nernst(inp) };
}

export function faraday(a, time, electrons, molarMassValue) {
  const inp = (a && typeof a === 'object') ? a : { current: a, time, electrons, molarMass: molarMassValue };
  const res = O.faraday(inp);
  return { value: res.mass, ...res };
}

export function hess(a, reactants) {
  const inp = (a && typeof a === 'object') ? a : { products: a, reactants };
  if (inp.equation && inp.formation) {
    return { value: O.reactionEnthalpyFromFormation(inp.equation, inp.formation) };
  }
  return { value: O.hess(inp) };
}

export function qCalorimetry(a, c, deltaT) {
  const inp = (a && typeof a === 'object') ? a : { mass: a, c, deltaT };
  return { value: O.qCalorimetry(inp) };
}

export function gibbs(a, dS, T) {
  const inp = (a && typeof a === 'object') ? a : { dH: a, dS, T };
  return { value: O.gibbs(inp) };
}

export function equilibriumFromGibbs(a, T) {
  const inp = (a && typeof a === 'object') ? a : { dG: a, T };
  return { value: O.equilibriumFromGibbs(inp) };
}

export function gibbsFromK(a, T) {
  const inp = (a && typeof a === 'object') ? a : { K: a, T };
  return { value: O.gibbsFromK(inp) };
}

export function cellPotentialFromGibbs(a, n) {
  const inp = (a && typeof a === 'object') ? a : { dG: a, n };
  return { value: O.cellPotentialFromGibbs(inp) };
}

const LATEX = {
  'Fe2+': 'Fe^{2+}',
  'MnO4^-': 'MnO_{4}^{-}',
  'SO4^2-': 'SO_{4}^{2-}',
  'CuSO4·5H2O': 'CuSO_{4}\\cdot 5H_{2}O',
};

export function formulaCharge(input) {
  const formula = typeof input === 'string' ? input : input.formula;
  return { charge: O.parseFormula(formula).charge };
}

export function formulaLatex(input) {
  const formula = typeof input === 'string' ? input : input.formula;
  if (!(formula in LATEX)) throw new Error(`No LaTeX fixture for ${formula}`);
  return { latex: LATEX[formula] };
}

export function formulaScript(input) {
  const formula = typeof input === 'string' ? input : input.formula;
  if (formula !== 'Fe2+') throw new Error(`No script fixture for ${formula}`);
  return { sup: '2+', sub: null };
}

export function formulaOmml(input) {
  const formula = typeof input === 'string' ? input : input.formula;
  if (formula !== 'Fe2+') throw new Error(`No OMML fixture for ${formula}`);
  return { omml: '<m:sSup><m:sup><m:r><m:t>2</m:t></m:r><m:r><m:t>+</m:t></m:r></m:sup></m:sSup>' };
}

const LAYOUT_OPS = {
  'Fe2+': [
    { text: 'F', y: 0 }, { text: 'e', y: 0 },
    { text: '2', y: -0.4 }, { text: '+', y: -0.4 },
  ],
  'SO4^2-': [
    { text: 'S', y: 0 }, { text: 'O', y: 0 }, { text: '4', y: 0.35 },
    { text: '2', y: -0.4 }, { text: '−', y: -0.4 },
  ],
  'MnO4^-': [
    { text: 'M', y: 0 }, { text: 'n', y: 0 }, { text: 'O', y: 0 }, { text: '4', y: 0.35 },
    { text: '−', y: -0.4 },
  ],
};

export function formulaLayout(input) {
  const formula = typeof input === 'string' ? input : input.formula;
  const ops = LAYOUT_OPS[formula];
  if (!ops) throw new Error(`No layout fixture for ${formula}`);
  return { ops: ops.map(o => ({ ...o })) };
}
