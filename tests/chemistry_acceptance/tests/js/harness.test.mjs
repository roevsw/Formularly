import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  canonicalChemText, normalizeType, isNoReaction, closeTo, compareCase, finalizeCase, summarize,
} from '../../src/harness.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PACK = path.resolve(HERE, '../..');
const CASES = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'cases.json'), 'utf8')).cases;
const byId = Object.fromEntries(CASES.map(c => [c.id, c]));

function withExpect(id, patch) {
  const base = byId[id];
  assert.ok(base, `missing case ${id}`);
  return { ...base, expect: { ...base.expect, ...patch } };
}

test('canonical chemistry text normalises arrows, scripts and wrappers', () => {
  assert.equal(canonicalChemText('CH4 + 2O2 → CO2 + 2H2O'), 'CH4+2O2->CO2+2H2O');
  assert.equal(canonicalChemText('CH4+2O2->CO2+2H2O'), 'CH4+2O2->CO2+2H2O');
  assert.equal(canonicalChemText('\\ce{CH4 + 2O2 -> CO2 + 2H2O}'), 'CH4+2O2->CO2+2H2O');
  assert.equal(canonicalChemText('Fe^{2+}'), canonicalChemText('Fe2+'));
  assert.equal(canonicalChemText('Fe²⁺'), canonicalChemText('Fe2+'));
  assert.equal(canonicalChemText('SO₄²⁻'), canonicalChemText('SO4^2-'));
  assert.equal(canonicalChemText('Ag⁺ + Cl⁻ → AgCl(s)'), canonicalChemText('Ag+ + Cl- -> AgCl(s)'));
  assert.equal(canonicalChemText('CuSO4·5H2O'), canonicalChemText('CuSO4.5H2O'));
  assert.notEqual(canonicalChemText('H2O'), canonicalChemText('H2O2'));
  assert.notEqual(canonicalChemText('2H2 + O2 -> 2H2O'), canonicalChemText('H2 + O2 -> H2O'));
});

test('reaction type normalisation accepts synonyms', () => {
  assert.equal(normalizeType('neutralization'), 'neutralisation');
  assert.equal(normalizeType('Neutralisation'), 'neutralisation');
  assert.equal(normalizeType('single displacement'), 'single replacement');
  assert.equal(normalizeType('double-displacement'), 'double replacement');
  assert.equal(normalizeType('precipitation'), 'double replacement');
  assert.equal(normalizeType('combination'), 'synthesis');
  assert.notEqual(normalizeType('combustion'), normalizeType('decomposition'));
});

test('no-reaction detection covers common result shapes', () => {
  assert.equal(isNoReaction({ noReaction: true }), true);
  assert.equal(isNoReaction({ reaction: 'no reaction' }), true);
  assert.equal(isNoReaction({ products: [] }), true);
  assert.equal(isNoReaction('No reaction'), true);
  assert.equal(isNoReaction({ equation: 'Cu + HCl -> CuCl + H' }), false);
  assert.equal(isNoReaction(null), false);
});

test('comparators accept correct values and reject wrong ones', () => {
  assert.equal(compareCase(byId['core.molar-mass.H2O'], { value: 18.015, formatted: '18.015 g/mol' }).pass, true);
  assert.equal(compareCase(byId['core.molar-mass.H2O'], { value: 18.015, formatted: '18.02 g/mol' }).pass, false);
  assert.equal(compareCase(byId['core.molar-mass.H2O'], 18.015).pass, false);
  assert.equal(compareCase(byId['core.molar-mass.H2O'], { value: 18.02, formatted: '18.015 g/mol' }).pass, false);

  assert.equal(compareCase(byId['core.parse.H2O'], { elements: { H: 2, O: 1 }, charge: 0 }).pass, true);
  assert.equal(compareCase(byId['core.parse.H2O'], { elements: { H: 2, O: 2 }, charge: 0 }).pass, false);
  assert.equal(compareCase(byId['core.parse.H2O'], { elements: { H: 2, O: 1 }, charge: 1 }).pass, false);

  assert.equal(compareCase(byId['core.balance.CH4'], { equation: 'CH4 + 2O2 → CO2 + 2H2O' }).pass, true);
  assert.equal(compareCase(byId['core.balance.CH4'], 'CH4 + 2O2 -> CO2 + 2H2O').pass, true);
  assert.equal(compareCase(byId['core.balance.CH4'], { equation: 'CH4 + O2 -> CO2 + H2O' }).pass, false);

  assert.equal(compareCase(byId['core.percent-composition.H2O'], { elements: { H: 11.19, O: 88.81 } }).pass, true);
  assert.equal(compareCase(byId['core.percent-composition.H2O'], { elements: { H: 11.2, O: 88.8 } }).pass, false);
  assert.equal(compareCase(byId['core.percent-composition.H2O'], { elements: { H: 11.19 } }).pass, false);
});

test('comparators cover formulas, predictions, net ionic and oxidation states', () => {
  assert.equal(compareCase(byId['core.empirical.CH2O'], { formula: 'CH2O' }).pass, true);
  assert.equal(compareCase(byId['core.empirical.CH2O'], 'CH2O').pass, true);
  assert.equal(compareCase(byId['core.empirical.CH2O'], { formula: 'C2H4O2' }).pass, false);

  assert.equal(compareCase(byId['core.predict.CH4'], { equation: 'CH4 + 2O2 → CO2 + 2H2O', type: 'combustion' }).pass, true);
  assert.equal(compareCase(byId['core.predict.CH4'], { equation: 'CH4 + 2O2 -> CO2 + 2H2O', type: 'burning' }).pass, false);
  assert.equal(compareCase(byId['core.predict.CH4'], { equation: 'CH4 + O2 -> CO2 + H2O', type: 'combustion' }).pass, false);
  assert.equal(compareCase(byId['core.predict.CuHCl'], { reaction: 'no reaction' }).pass, true);
  assert.equal(compareCase(byId['core.predict.CuHCl'], { equation: 'Cu + 2HCl -> CuCl2 + H2' }).pass, false);
  assert.equal(compareCase(byId['core.predict.neutralisation'], { equation: 'HCl + NaOH -> NaCl + H2O', type: 'neutralization' }).pass, true);

  assert.equal(compareCase(byId['core.net-ionic.AgCl'], { equation: 'Ag⁺ + Cl⁻ → AgCl(s)' }).pass, true);
  assert.equal(compareCase(byId['core.net-ionic.AgCl'], 'Ag^+ + Cl^- -> AgCl(s)').pass, true);
  assert.equal(compareCase(byId['core.net-ionic.AgCl'], { equation: 'Ag+ + Cl- -> AgCl' }).pass, false);

  assert.equal(compareCase(byId['core.oxidation-state.KMnO4'], { states: { Mn: 7 } }).pass, true);
  assert.equal(compareCase(byId['core.oxidation-state.KMnO4'], { Mn: '+7' }).pass, true);
  assert.equal(compareCase(byId['core.oxidation-state.KMnO4'], [{ element: 'Mn', oxidationState: 7 }]).pass, true);
  assert.equal(compareCase(byId['core.oxidation-state.KMnO4'], { states: { Mn: 6 } }).pass, false);
  assert.equal(compareCase(byId['core.oxidation-state.KMnO4'], { states: { Fe: 7 } }).pass, false);
});

test('comparators cover stoichiometry, solutions, gases, pH and thermo', () => {
  assert.equal(compareCase(byId['core.stoichiometry.4g-H2'], { products: [{ formula: 'H2O', mass: 35.744 }] }).pass, true);
  assert.equal(compareCase(byId['core.stoichiometry.4g-H2'], { products: { H2O: 35.7 } }).pass, true);
  assert.equal(compareCase(byId['core.stoichiometry.4g-H2'], { products: { H2O: 30.0 } }).pass, false);
  assert.equal(compareCase(byId['core.stoichiometry.4g-H2'], { productMasses: { H2O: 35.7 } }).pass, true);

  const lim = byId['core.stoichiometry.limiting'];
  assert.equal(compareCase(lim, { limitingReagent: 'O2', products: [{ formula: 'H2O', mass: 36.03 }], excess: [{ formula: 'H2', mass: 5.97 }] }).pass, true);
  assert.equal(compareCase(lim, { limiting: 'H2', products: { H2O: 36.0 }, excess: { H2: 5.97 } }).pass, false);
  assert.equal(compareCase(lim, { limiting: 'O2', products: { H2O: 36.0 }, excess: { H2: 2.0 } }).pass, false);

  assert.equal(compareCase(byId['core.dilution'], { C1: 2, V1: 50, C2: 0.5, V2: 200 }).pass, true);
  assert.equal(compareCase(byId['core.dilution'], { V2: 100 }).pass, false);
  assert.equal(compareCase(byId['core.gas.STP'], { P: 1, V: 22.414, n: 1, T: 273.15 }).pass, true);
  assert.equal(compareCase(byId['core.gas.STP'], { V: 30 }).pass, false);
  assert.equal(compareCase(byId['core.pH.HCl'], { pH: 2.001 }).pass, true);
  assert.equal(compareCase(byId['core.pH.HCl'], { pH: 2.02 }).pass, false);
  assert.equal(compareCase(byId['core.pH.acetic-acid'], { pH: 2.875277 }).pass, true);
  assert.equal(compareCase(byId['core.pH.acetic-acid'], { pH: 2.872364 }).pass, false);
  assert.equal(compareCase(byId['core.electrochemistry.ZnCu'], { value: 1.1 }).pass, true);
  assert.equal(compareCase(byId['core.electrochemistry.ZnCu'], 1.56).pass, false);
  assert.equal(compareCase(byId['thermo.hess-methane'], { value: -890.36 }).pass, true);
  assert.equal(compareCase(byId['thermo.hess-methane'], { value: -800 }).pass, false);
  assert.equal(compareCase(byId['gas.dalton'], { partial: { N2: 0.78, O2: 0.21, Ar: 0.01 } }).pass, true);
  assert.equal(compareCase(byId['gas.dalton'], { partial: { N2: 0.8, O2: 0.2, Ar: 0.0 } }).pass, false);
  assert.equal(compareCase(byId['solutions.dilution-V2'], { V2: 600 }).pass, true);
  assert.equal(compareCase(byId['solutions.dilution-V2'], { V2: 300 }).pass, false);
});

test('notation comparator and unknown capabilities', () => {
  assert.equal(compareCase(byId['notation.Fe2-latex'], { latex: 'Fe^{2+}' }).pass, true);
  assert.equal(compareCase(byId['notation.Fe2-latex'], { latex: 'Fe_{2}^{+}' }).pass, false);
  assert.equal(compareCase(byId['notation.Fe2-ast-superscript'], { sup: '2+', sub: null }).pass, true);
  assert.equal(compareCase(byId['notation.Fe2-ast-superscript'], { sup: '2+', sub: '2' }).pass, false);
  assert.equal(compareCase(byId['notation.Fe2-omml-sup'], { omml: '<m:sSup><m:t>2</m:t><m:t>+</m:t></m:sSup>' }).pass, true);
  assert.equal(compareCase(byId['notation.Fe2-omml-sup'], { omml: '<m:sSub><m:t>2</m:t></m:sSub>' }).pass, false);
  assert.equal(compareCase(byId['notation.Fe2-layout-js'], {
    ops: [{ text: 'F', y: 0 }, { text: 'e', y: 0 }, { text: '2', y: -0.4 }, { text: '+', y: -0.4 }],
  }).pass, true);
  assert.equal(compareCase(byId['notation.Fe2-layout-js'], {
    ops: [{ text: 'F', y: 0 }, { text: 'e', y: 0 }, { text: '2', y: 0.35 }, { text: '+', y: 0.35 }],
  }).pass, false);
  assert.equal(compareCase(byId['notation.SO4-caret-layout-js'], {
    ops: [{ text: 'S', y: 0 }, { text: 'O', y: 0 }, { text: '4', y: 0.35 }, { text: '2', y: -0.4 }, { text: '−', y: -0.4 }],
  }).pass, true);
  assert.equal(compareCase(byId['notation.SO4-caret-layout-js'], {
    ops: [{ text: 'S', y: 0 }, { text: 'O', y: 0 }, { text: '4', y: 0.35 }, { text: '^', y: 0 }, { text: '2', y: 0 }],
  }).pass, false);
  assert.equal(compareCase(byId['notation.Fe2-charge-js'], { charge: 2 }).pass, true);
  assert.equal(compareCase(byId['notation.Fe2-charge-js'], { charge: 1 }).pass, false);
  assert.equal(compareCase({ capability: 'mystery', expect: {} }, 1).pass, false);
});

test('finalizeCase and summarize report every state explicitly', () => {
  const def = byId['core.molar-mass.H2O'];
  assert.equal(finalizeCase(def, { status: 'ok', value: { value: 18.015, formatted: '18.015 g/mol' } }).status, 'pass');
  assert.equal(finalizeCase(def, { status: 'ok', value: { value: 1, formatted: '1 g/mol' } }).status, 'fail');
  assert.equal(finalizeCase(def, { status: 'pending', reason: 'not wired' }).status, 'pending');
  const xf = { ...def, knownFault: true };
  assert.equal(finalizeCase(xf, { status: 'ok', value: { value: 1, formatted: '1 g/mol' } }).status, 'xfail');
  assert.equal(finalizeCase(xf, { status: 'ok', value: { value: 18.015, formatted: '18.015 g/mol' } }).status, 'xpass');
  const lang = { ...def, knownFaultLanguages: ['js'] };
  assert.equal(finalizeCase(lang, { status: 'ok', value: { value: 1 } }, 'js').status, 'xfail');
  assert.equal(finalizeCase(lang, { status: 'ok', value: { value: 1 } }, 'py').status, 'fail');
  const counts = summarize([
    { status: 'pass' }, { status: 'pass' }, { status: 'fail' },
    { status: 'pending' }, { status: 'xfail' }, { status: 'xpass' },
  ]);
  assert.deepEqual(counts, { pass: 2, fail: 1, pending: 1, xfail: 1, xpass: 1, total: 6 });
  assert.equal(closeTo(1, 1.0000001, 1e-6), true);
  assert.equal(closeTo(1, 1.1, 1e-6), false);
  assert.equal(closeTo('18.015 g/mol', 18.015, 1e-6), true);
});
