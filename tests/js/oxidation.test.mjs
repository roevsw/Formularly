import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as O from '../../app/js/core/oxidation.js';
import { REFERENCE } from '../../app/js/core/oxidation_data.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..', '..');
const parityCases = JSON.parse(fs.readFileSync(path.join(HERE, '..', 'fixtures', 'oxidation_parity_cases.json'), 'utf8'));
const referenceJson = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'oxidation_reference.json'), 'utf8'));

function ox(formula) {
  const r = O.assignOxidationStates(formula);
  assert.equal(r.ok, true, `assignOxidationStates(${formula}) failed: ${r.error}`);
  assert.equal(r.sum.ok, true, `sum check failed for ${formula}`);
  return r;
}

function siteList(result) {
  return result.sites.map((s) => `${s.element}:${s.exact}x${s.count}${s.label ? `(${s.label})` : ''}`);
}

function hasSite(result, element, exact, count) {
  return result.sites.some((s) => s.element === element && s.exact === exact && s.count === count);
}

test('reference data is embedded verbatim and internally consistent', () => {
  assert.deepEqual(REFERENCE, referenceJson);
  assert.equal(REFERENCE.version, '1.0.0');
  assert.equal(REFERENCE.elements.length, 118);
  assert.equal(new Set(REFERENCE.elements).size, 118);
  assert.ok(REFERENCE.elements.includes('Og'));
  assert.ok(REFERENCE.sources.length >= 3);
  assert.ok(REFERENCE.sources.some((s) => /IUPAC/.test(s.source)));
  assert.ok(REFERENCE.sources.some((s) => /CRC/.test(s.source)));
  assert.ok(REFERENCE.sources.some((s) => /Pauling/.test(s.source)));
  assert.match(REFERENCE.licence, /MIT/);
  for (const el of ['H', 'C', 'N', 'O', 'F', 'S', 'Cl', 'Fe', 'Mn', 'U']) {
    assert.equal(typeof REFERENCE.electronegativity[el], 'number', el);
  }
  // Every reference entry's oxidation states must sum to its charge.
  for (const entry of [...REFERENCE.ions, ...REFERENCE.specialSpecies, ...REFERENCE.organicFixed]) {
    let total = O.Fraction.parse(0);
    for (const [el, v] of Object.entries(entry.states)) {
      total = total.add(O.Fraction.parse(v).mul(O.Fraction.parse(entry.elements[el])));
    }
    assert.equal(total.toString(), String(entry.charge || 0), `${entry.formula} (${entry.name})`);
  }
  // The generated ES module must stay in sync with the JSON source of truth.
  const gen = fs.readFileSync(path.join(ROOT, 'app', 'js', 'core', 'oxidation_data.js'), 'utf8');
  assert.ok(gen.includes('Generated from data/oxidation_reference.json'));
});

test('formula parser handles charges, hydrates, brackets, unicode, isotopes and states', () => {
  for (const f of ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe 2+', 'Fe²⁺']) {
    const p = O.parseFormula(f);
    assert.equal(p.ok, true, f);
    assert.deepEqual(p.elements, { Fe: 1 }, f);
    assert.equal(p.charge, 2, f);
  }
  for (const f of ['MnO4^-', 'MnO4-', '\\ce{MnO4^-}', 'MnO₄⁻']) {
    const p = O.parseFormula(f);
    assert.equal(p.ok, true, f);
    assert.deepEqual(p.elements, { Mn: 1, O: 4 }, f);
    assert.equal(p.charge, -1, f);
  }
  for (const f of ['SO4^2-', 'SO4^{2-}', 'SO4 2-', 'SO₄²⁻']) {
    const p = O.parseFormula(f);
    assert.equal(p.charge, -2, f);
    assert.deepEqual(p.elements, { S: 1, O: 4 }, f);
  }
  assert.deepEqual(O.parseFormula('[Fe(CN)6]^3-').elements, { Fe: 1, C: 6, N: 6 });
  assert.equal(O.parseFormula('[Fe(CN)6]^3-').charge, -3);
  assert.equal(O.parseFormula('[Fe(CN)6]3-').charge, -3);
  assert.deepEqual(O.parseFormula('K3[Fe(CN)6]').elements, { K: 3, Fe: 1, C: 6, N: 6 });
  assert.deepEqual(O.parseFormula('Ca3(PO4)2').elements, { Ca: 3, P: 2, O: 8 });
  assert.deepEqual(O.parseFormula('NH4+').elements, { N: 1, H: 4 });
  assert.equal(O.parseFormula('NH4+').charge, 1);
  assert.deepEqual(O.parseFormula('H3O+').elements, { H: 3, O: 1 });
  assert.equal(O.parseFormula('H3O+').charge, 1);
  for (const f of ['CuSO4·5H2O', 'CuSO4.5H2O']) {
    assert.deepEqual(O.parseFormula(f).elements, { Cu: 1, S: 1, O: 9, H: 10 });
    assert.equal(O.parseFormula(f).charge, 0);
  }
  const hydrated = O.parseFormula('Fe2+(aq)');
  assert.equal(hydrated.charge, 2);
  assert.equal(hydrated.state, 'aq');
  assert.equal(O.parseFormula('2H2O').coefficient, 2);
  assert.equal(O.parseFormula('5Fe2+').coefficient, 5);
  assert.equal(O.parseFormula('e-').charge, -1);
  assert.equal(O.parseFormula('e^-').charge, -1);
  assert.equal(O.parseFormula('2e-').coefficient, 2);
  assert.deepEqual(O.parseFormula('I3-').elements, { I: 3 });
  assert.equal(O.parseFormula('I3-').charge, -1);
  assert.deepEqual(O.parseFormula('Br3-').elements, { Br: 3 });
  assert.equal(O.parseFormula('Br3-').charge, -1);
  assert.deepEqual(O.parseFormula('^{238}_{92}U').elements, { U: 1 });
  assert.deepEqual(O.parseFormula('[238U]').elements, { U: 1 });
  const bad = O.parseFormula('Xx2+');
  assert.equal(bad.ok, false);
  assert.match(bad.error, /Unknown element/);
  assert.equal(O.parseFormula('').ok, false);
});

test('oxidation states: core KMnO4 and core rules', () => {
  const r = ox('KMnO4');
  assert.deepEqual(r.oxidationStatesExact, { K: '1', Mn: '7', O: '-2' });
  assert.equal(r.oxidationStates.Mn, 7);
  assert.deepEqual(r.sum, { computed: 0, exact: '0', charge: 0, ok: true });
  assert.ok(hasSite(r, 'Mn', '7', 1));
  assert.ok(hasSite(r, 'O', '-2', 4));
  assert.equal(O.formatOxidationStates('KMnO4'), 'K: +1, Mn: +7, O: -2');

  assert.deepEqual(ox('H2O').oxidationStatesExact, { H: '1', O: '-2' });
  assert.deepEqual(ox('H2O2').oxidationStatesExact, { H: '1', O: '-1' });
  assert.deepEqual(ox('Na2O2').oxidationStatesExact, { Na: '1', O: '-1' });
  assert.deepEqual(ox('KO2').oxidationStatesExact, { K: '1', O: '-1/2' });
  assert.deepEqual(ox('KO3').oxidationStatesExact, { K: '1', O: '-1/3' });
  assert.deepEqual(ox('OF2').oxidationStatesExact, { F: '-1', O: '2' });
  assert.deepEqual(ox('O2F2').oxidationStatesExact, { F: '-1', O: '1' });
  assert.deepEqual(ox('H2SO4').oxidationStatesExact, { H: '1', O: '-2', S: '6' });
  assert.deepEqual(ox('Fe2(SO4)3').oxidationStatesExact, { Fe: '3', O: '-2', S: '6' });
  assert.deepEqual(ox('ClO4^-').oxidationStatesExact, { Cl: '7', O: '-2' });
  assert.deepEqual(ox('ClO3^-').oxidationStatesExact, { Cl: '5', O: '-2' });
  assert.deepEqual(ox('ClO2^-').oxidationStatesExact, { Cl: '3', O: '-2' });
  assert.deepEqual(ox('ClO^-').oxidationStatesExact, { Cl: '1', O: '-2' });
  assert.deepEqual(ox('ClO2').oxidationStatesExact, { Cl: '4', O: '-2' });
  assert.deepEqual(ox('Cr2O7^2-').oxidationStatesExact, { Cr: '6', O: '-2' });
  assert.deepEqual(ox('MnO4^2-').oxidationStatesExact, { Mn: '6', O: '-2' });
  assert.deepEqual(ox('MnO4^-').oxidationStatesExact, { Mn: '7', O: '-2' });
  assert.deepEqual(ox('Fe2+').oxidationStatesExact, { Fe: '2' });
  assert.deepEqual(ox('Fe^2+').oxidationStatesExact, { Fe: '2' });
  assert.deepEqual(ox('Fe^{2+}').oxidationStatesExact, { Fe: '2' });
  assert.deepEqual(ox('Fe3+').oxidationStatesExact, { Fe: '3' });
  // Mixed-valence and multi-site species
  const nh4no3 = ox('NH4NO3');
  assert.ok(hasSite(nh4no3, 'N', '-3', 1));
  assert.ok(hasSite(nh4no3, 'N', '5', 1));
  assert.equal(nh4no3.oxidationStatesExact.N, '1');
  const fe3o4 = ox('Fe3O4');
  assert.equal(fe3o4.oxidationStatesExact.Fe, '8/3');
  assert.ok(hasSite(fe3o4, 'Fe', '2', 1));
  assert.ok(hasSite(fe3o4, 'Fe', '3', 2));
  const pb3o4 = ox('Pb3O4');
  assert.equal(pb3o4.oxidationStatesExact.Pb, '8/3');
  assert.ok(hasSite(pb3o4, 'Pb', '2', 2));
  assert.ok(hasSite(pb3o4, 'Pb', '4', 1));
  const u3o8 = ox('U3O8');
  assert.ok(hasSite(u3o8, 'U', '4', 1));
  assert.ok(hasSite(u3o8, 'U', '6', 2));
  const s2o3 = ox('Na2S2O3');
  assert.equal(s2o3.oxidationStatesExact.S, '2');
  assert.ok(hasSite(s2o3, 'S', '5', 1));
  assert.ok(hasSite(s2o3, 'S', '-1', 1));
  const s2o8 = ox('S2O8^2-');
  assert.equal(s2o8.oxidationStatesExact.S, '6');
  assert.ok(hasSite(s2o8, 'O', '-1', 2));
  assert.ok(hasSite(s2o8, 'O', '-2', 6));
  assert.deepEqual(ox('FeS2').oxidationStatesExact, { Fe: '2', S: '-1' });
  assert.deepEqual(ox('CuSO4·5H2O').oxidationStatesExact, { Cu: '2', H: '1', O: '-2', S: '6' });
  assert.deepEqual(ox('K3[Fe(CN)6]').oxidationStatesExact, { C: '2', Fe: '3', K: '1', N: '-3' });
  assert.deepEqual(ox('K4[Fe(CN)6]').oxidationStatesExact, { C: '2', Fe: '2', K: '1', N: '-3' });
  const prussian = ox('Fe4[Fe(CN)6]3');
  assert.ok(hasSite(prussian, 'Fe', '3', 4));
  assert.ok(hasSite(prussian, 'Fe', '2', 3));
  assert.deepEqual(ox('[Cu(NH3)4]^2+').oxidationStatesExact, { Cu: '2', H: '1', N: '-3' });
  assert.deepEqual(ox('Hg2^2+').oxidationStatesExact, { Hg: '1' });
  assert.deepEqual(ox('N3^-').oxidationStatesExact, { N: '-1/3' });
  assert.deepEqual(ox('O2').oxidationStatesExact, { O: '0' });
  assert.deepEqual(ox('O2^-').oxidationStatesExact, { O: '-1/2' });
  assert.deepEqual(ox('O2^2-').oxidationStatesExact, { O: '-1' });
  assert.deepEqual(ox('UO2^2+').oxidationStatesExact, { O: '-2', U: '6' });
  assert.deepEqual(ox('UO2').oxidationStatesExact, { O: '-2', U: '4' });
  // Organic condensed formulas
  const ethanol = ox('CH3CH2OH');
  assert.ok(hasSite(ethanol, 'C', '-3', 1));
  assert.ok(hasSite(ethanol, 'C', '-1', 1));
  assert.equal(ethanol.oxidationStatesExact.C, '-2');
  const acetic = ox('CH3COOH');
  assert.ok(hasSite(acetic, 'C', '-3', 1));
  assert.ok(hasSite(acetic, 'C', '3', 1));
  assert.equal(acetic.oxidationStatesExact.C, '0');
  assert.deepEqual(ox('CH3NO2').oxidationStatesExact, { C: '-2', H: '1', N: '3', O: '-2' });
  assert.deepEqual(ox('HCN').oxidationStatesExact, { C: '2', H: '1', N: '-3' });
  // Hydrides, silane, phosphine
  assert.deepEqual(ox('NaBH4').oxidationStatesExact, { B: '3', H: '-1', Na: '1' });
  assert.deepEqual(ox('LiAlH4').oxidationStatesExact, { Al: '3', H: '-1', Li: '1' });
  assert.deepEqual(ox('SiH4').oxidationStatesExact, { H: '-1', Si: '4' });
  assert.deepEqual(ox('PH3').oxidationStatesExact, { H: '1', P: '-3' });
  // Acetylide and peroxide special cases
  assert.deepEqual(ox('CaC2').oxidationStatesExact, { C: '-1', Ca: '2' });
  assert.deepEqual(ox('ZnO2').oxidationStatesExact, { O: '-1', Zn: '2' });
  assert.deepEqual(ox('C6H5OH').oxidationStatesExact.C, '-2/3');
});

test('oxidation-state sum, charge and atom-count invariants over the corpus', () => {
  let count = 0;
  for (const formula of parityCases.assign) {
    const r = O.assignOxidationStates(formula);
    assert.equal(r.ok, true, formula);
    assert.equal(r.sum.ok, true, formula);
    assert.equal(r.sum.exact, String(r.sum.charge), formula);
    let totalAtoms = 0;
    let totalState = O.Fraction.parse(0);
    for (const s of r.sites) {
      totalAtoms += s.count;
      totalState = totalState.add(O.Fraction.parse(s.exact).mul(O.Fraction.parse(s.count)));
    }
    const expectedAtoms = Object.values(r.elements).reduce((a, b) => a + b, 0);
    assert.equal(totalAtoms, expectedAtoms, formula);
    assert.equal(totalState.toString(), String(r.charge), formula);
    count++;
  }
  assert.ok(count >= 200);
  assert.equal(O.assignOxidationStates('Xx').ok, false);
  assert.equal(O.assignOxidationStates('').ok, false);
});

test('redox analysis identifies oxidised/reduced elements, agents and electron balance', () => {
  const cases = [
    ['Zn + CuSO4 -> ZnSO4 + Cu', { e: 2, ox: ['Zn'], red: ['Cu'], oxAgent: 'CuSO4', redAgent: 'Zn' }],
    ['MnO4^- + 5Fe^2+ + 8H^+ -> Mn^2+ + 5Fe^3+ + 4H2O', { e: 5, ox: ['Fe'], red: ['Mn'], oxAgent: 'MnO4^-', redAgent: 'Fe^2+' }],
    ['Cr2O7^2- + 6Fe^2+ + 14H^+ -> 2Cr^3+ + 6Fe^3+ + 7H2O', { e: 6, ox: ['Fe'], red: ['Cr'], oxAgent: 'Cr2O7^2-', redAgent: 'Fe^2+' }],
    ['Fe2O3 + 3CO -> 2Fe + 3CO2', { e: 6, ox: ['C'], red: ['Fe'], oxAgent: 'Fe2O3', redAgent: 'CO' }],
    ['Cl2 + 2NaOH -> NaCl + NaClO + H2O', { e: 1, ox: ['Cl'], red: ['Cl'], oxAgent: 'Cl2', redAgent: 'Cl2' }],
    ['2H2O2 -> 2H2O + O2', { e: 2, ox: ['O'], red: ['O'], oxAgent: 'H2O2', redAgent: 'H2O2' }],
    ['2KClO3 -> 2KCl + 3O2', { e: 12, ox: ['O'], red: ['Cl'], oxAgent: 'KClO3', redAgent: 'KClO3' }],
    ['2Na + 2H2O -> 2NaOH + H2', { e: 2, ox: ['Na'], red: ['H'], oxAgent: 'H2O', redAgent: 'Na' }],
    ['Zn + 2HCl -> ZnCl2 + H2', { e: 2, ox: ['Zn'], red: ['H'], oxAgent: 'HCl', redAgent: 'Zn' }],
    ['2FeCl3 + 2KI -> 2FeCl2 + 2KCl + I2', { e: 2, ox: ['I'], red: ['Fe'], oxAgent: 'FeCl3', redAgent: 'KI' }],
    ['SO2 + 2H2S -> 3S + 2H2O', { e: 4, ox: ['S'], red: ['S'], oxAgent: 'SO2', redAgent: 'H2S' }],
    ['3Cu + 8HNO3 -> 3Cu(NO3)2 + 2NO + 4H2O', { e: 6, ox: ['Cu'], red: ['N'], oxAgent: 'HNO3', redAgent: 'Cu' }],
    ['2MnO4^- + 5H2O2 + 6H^+ -> 2Mn^2+ + 5O2 + 8H2O', { e: 10, ox: ['O'], red: ['Mn'], oxAgent: 'MnO4^-', redAgent: 'H2O2' }],
    ['2Al + 2NaOH + 6H2O -> 2Na[Al(OH)4] + 3H2', { e: 6, ox: ['Al'], red: ['H'], oxAgent: 'H2O', redAgent: 'Al' }],
    ['Cu + 4HNO3 -> Cu(NO3)2 + 2NO2 + 2H2O', { e: 2, ox: ['Cu'], red: ['N'], oxAgent: 'HNO3', redAgent: 'Cu' }],
    ['Fe + S -> FeS', { e: 2, ox: ['Fe'], red: ['S'], oxAgent: 'S', redAgent: 'Fe' }],
    ['2Na2O2 + 2H2O -> 4NaOH + O2', { e: 2, ox: ['O'], red: ['O'], oxAgent: 'Na2O2', redAgent: 'Na2O2' }],
  ];
  for (const [eq, exp] of cases) {
    const a = O.analyzeRedox(eq);
    assert.equal(a.ok, true, eq);
    assert.equal(a.balanced, true, eq);
    assert.equal(a.isRedox, true, eq);
    assert.equal(a.electronsTransferredExact, String(exp.e), eq);
    assert.deepEqual(a.oxidisedElements, exp.ox, eq);
    assert.deepEqual(a.reducedElements, exp.red, eq);
    assert.equal(a.electronBalance.balanced, true, eq);
    assert.deepEqual(a.oxidisingAgents.map((x) => x.formula), [exp.oxAgent], eq);
    assert.deepEqual(a.reducingAgents.map((x) => x.formula), [exp.redAgent], eq);
    for (const t of a.transitions) assert.ok(t.atomsExact > 0 && t.electronsExact > 0, eq);
  }
  for (const eq of ['HCl + NaOH -> NaCl + H2O', 'AgNO3 + NaCl -> AgCl + NaNO3', 'CaCO3 -> CaO + CO2']) {
    const a = O.analyzeRedox(eq);
    assert.equal(a.ok, true, eq);
    assert.equal(a.isRedox, false, eq);
    assert.equal(a.electronsTransferredExact, '0', eq);
    assert.deepEqual(a.transitions, [], eq);
  }
  const unbalanced = O.analyzeRedox('H2 + O2 -> H2O');
  assert.equal(unbalanced.ok, true);
  assert.equal(unbalanced.balanced, false);
  assert.equal(O.analyzeRedox('not an equation').ok, false);
});

test('chemical equation balancing is exact and preserves state symbols', () => {
  const cases = [
    ['CH4 + O2 -> CO2 + H2O', 'CH4 + 2O2 -> CO2 + 2H2O', [1, 2, 1, 2]],
    ['C3H8 + O2 -> CO2 + H2O', 'C3H8 + 5O2 -> 3CO2 + 4H2O', [1, 5, 3, 4]],
    ['Fe2O3 + CO -> Fe + CO2', 'Fe2O3 + 3CO -> 2Fe + 3CO2', [1, 3, 2, 3]],
    ['Cu + HNO3 -> Cu(NO3)2 + NO + H2O', '3Cu + 8HNO3 -> 3Cu(NO3)2 + 2NO + 4H2O', [3, 8, 3, 2, 4]],
    ['KMnO4 + HCl -> KCl + MnCl2 + Cl2 + H2O', '2KMnO4 + 16HCl -> 2KCl + 2MnCl2 + 5Cl2 + 8H2O', [2, 16, 2, 2, 5, 8]],
    ['K2Cr2O7 + HCl -> KCl + CrCl3 + Cl2 + H2O', 'K2Cr2O7 + 14HCl -> 2KCl + 2CrCl3 + 3Cl2 + 7H2O', [1, 14, 2, 2, 3, 7]],
    ['Ca(OH)2 + H3PO4 -> Ca3(PO4)2 + H2O', '3Ca(OH)2 + 2H3PO4 -> Ca3(PO4)2 + 6H2O', [3, 2, 1, 6]],
    ['NH4NO3 -> N2O + H2O', 'NH4NO3 -> N2O + 2H2O', [1, 1, 2]],
    ['MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O', 'MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O', [1, 5, 8, 1, 5, 4]],
    ['C2O4^2- + MnO4^- + H+ -> CO2 + Mn^2+ + H2O', '5C2O4^2- + 2MnO4^- + 16H+ -> 10CO2 + 2Mn^2+ + 8H2O', [5, 2, 16, 10, 2, 8]],
    ['S2O3^2- + I2 -> S4O6^2- + I^-', '2S2O3^2- + I2 -> S4O6^2- + 2I^-', [2, 1, 1, 2]],
    ['Na + H2O -> NaOH + H2', '2Na + 2H2O -> 2NaOH + H2', [2, 2, 2, 1]],
    ['CaCO3 -> CaO + CO2', 'CaCO3 -> CaO + CO2', [1, 1, 1]],
    ['AgNO3 + NaCl -> AgCl(s) + NaNO3', 'AgNO3 + NaCl -> AgCl(s) + NaNO3', [1, 1, 1, 1]],
    ['Fe3O4 + CO -> Fe + CO2', 'Fe3O4 + 4CO -> 3Fe + 4CO2', [1, 4, 3, 4]],
    ['KClO3 -> KCl + O2', '2KClO3 -> 2KCl + 3O2', [2, 2, 3]],
    ['H2O2 -> H2O + O2', '2H2O2 -> O2 + 2H2O', [2, 2, 1]],
    ['P4O10 + H2O -> H3PO4', 'P4O10 + 6H2O -> 4H3PO4', [1, 6, 4]],
    ['C2H5OH + O2 -> CO2 + H2O', 'C2H5OH + 3O2 -> 2CO2 + 3H2O', [1, 3, 2, 3]],
    ['C6H12O6 + O2 -> CO2 + H2O', 'C6H12O6 + 6O2 -> 6CO2 + 6H2O', [1, 6, 6, 6]],
    ['FeS2 + O2 -> Fe2O3 + SO2', '4FeS2 + 11O2 -> 2Fe2O3 + 8SO2', [4, 11, 2, 8]],
    ['NH3 + O2 -> NO + H2O', '4NH3 + 5O2 -> 4NO + 6H2O', [4, 5, 4, 6]],
    ['NH3 + O2 -> N2 + H2O', '4NH3 + 3O2 -> 2N2 + 6H2O', [4, 3, 2, 6]],
  ];
  for (const [input, expected, coeffs] of cases) {
    const r = O.balanceChemicalEquation(input);
    assert.equal(r.ok, true, input);
    assert.equal(r.equation, expected, input);
    assert.deepEqual(r.coefficients, coeffs, input);
    assert.equal(r.verified, true, input);
    assert.equal(r.latex, `\\ce{${expected}}`, input);
    for (const el of Object.keys(r.atoms)) assert.equal(r.atoms[el].ok, true, `${input} ${el}`);
    assert.equal(r.charge.ok, true, input);
  }
  assert.equal(O.balanceChemicalEquation('CaCO3 ->[heat] CaO + CO2').equation, 'CaCO3 ->[heat] CaO + CO2');
  assert.equal(O.balanceChemicalEquation('CH4 + 2O2 ->[ignition][Δ] CO2 + 2H2O').equation, 'CH4 + 2O2 ->[ignition][Δ] CO2 + 2H2O');
  assert.equal(O.balanceChemicalEquation('H2 + O2 ->').ok, false);
  assert.equal(O.balanceChemicalEquation('H2 -> O2').ok, false);
});

test('half-reactions balance in acidic and basic media', () => {
  const cases = [
    ['MnO4^- -> Mn^2+', 'acidic', 'MnO4^- + 8H^+ + 5e^- -> Mn^2+ + 4H2O', 'reduction', 5],
    ['MnO4^- -> Mn^2+', 'basic', 'MnO4^- + 4H2O + 5e^- -> Mn^2+ + 8OH^-', 'reduction', 5],
    ['Cr2O7^2- -> Cr^3+', 'acidic', 'Cr2O7^2- + 14H^+ + 6e^- -> 2Cr^3+ + 7H2O', 'reduction', 6],
    ['Cr2O7^2- -> Cr^3+', 'basic', 'Cr2O7^2- + 7H2O + 6e^- -> 2Cr^3+ + 14OH^-', 'reduction', 6],
    ['MnO4^- -> MnO2', 'basic', 'MnO4^- + 2H2O + 3e^- -> MnO2 + 4OH^-', 'reduction', 3],
    ['O2 -> H2O', 'acidic', 'O2 + 4H^+ + 4e^- -> 2H2O', 'reduction', 4],
    ['NO3^- -> NO', 'acidic', 'NO3^- + 4H^+ + 3e^- -> NO + 2H2O', 'reduction', 3],
    ['H2O2 -> H2O', 'acidic', 'H2O2 + 2H^+ + 2e^- -> 2H2O', 'reduction', 2],
    ['Cl2 -> Cl^-', 'acidic', 'Cl2 + 2e^- -> 2Cl^-', 'reduction', 2],
    ['MnO4^- -> MnO4^2-', 'basic', 'MnO4^- + e^- -> MnO4^2-', 'reduction', 1],
    ['S2O8^2- -> SO4^2-', 'acidic', 'S2O8^2- + 2e^- -> 2SO4^2-', 'reduction', 2],
    ['Fe^2+ -> Fe^3+', 'acidic', 'Fe^2+ -> Fe^3+ + e^-', 'oxidation', 1],
    ['Zn -> Zn^2+', 'acidic', 'Zn -> Zn^2+ + 2e^-', 'oxidation', 2],
    ['H2 -> H^+', 'acidic', 'H2 -> 2H^+ + 2e^-', 'oxidation', 2],
    ['H2O2 -> O2', 'acidic', 'H2O2 -> O2 + 2H^+ + 2e^-', 'oxidation', 2],
    ['SO3^2- -> SO4^2-', 'basic', 'SO3^2- + 2OH^- -> SO4^2- + H2O + 2e^-', 'oxidation', 2],
    ['Cl2 -> ClO^-', 'basic', 'Cl2 + 4OH^- -> 2ClO^- + 2H2O + 2e^-', 'oxidation', 2],
    ['NO2^- -> NO3^-', 'acidic', 'NO2^- + H2O -> NO3^- + 2H^+ + 2e^-', 'oxidation', 2],
    ['NO2^- -> NO3^-', 'basic', 'NO2^- + 2OH^- -> NO3^- + H2O + 2e^-', 'oxidation', 2],
    ['NH4^+ -> NO3^-', 'acidic', 'NH4^+ + 3H2O -> NO3^- + 10H^+ + 8e^-', 'oxidation', 8],
    ['IO3^- -> I2', 'acidic', '2IO3^- + 12H^+ + 10e^- -> I2 + 6H2O', 'reduction', 10],
  ];
  for (const [input, medium, expected, type, electrons] of cases) {
    const r = O.balanceHalfReaction(input, { medium });
    assert.equal(r.ok, true, `${input} ${medium}: ${r.error}`);
    assert.equal(r.equation, expected, `${input} ${medium}`);
    assert.equal(r.type, type, `${input} ${medium}`);
    assert.equal(r.electronsExact, String(electrons), `${input} ${medium}`);
    assert.equal(r.verified, true, `${input} ${medium}`);
    assert.equal(r.acidic.verified, true, `${input} acidic form`);
    assert.equal(r.basic.verified, true, `${input} basic form`);
    assert.equal(r.latex, `\\ce{${r.equation}}`);
  }
  // Multi-species half-reaction
  const fes2 = O.balanceHalfReaction('FeS2 -> Fe^3+ + SO4^2-', { medium: 'acidic' });
  assert.equal(fes2.ok, true);
  assert.equal(fes2.type, 'oxidation');
  assert.equal(fes2.electronsExact, '15');
  assert.equal(fes2.verified, true);
  // Two half-reactions in one input must be rejected rather than combined silently
  const both = O.balanceHalfReaction('MnO4^- + Fe^2+ -> Mn^2+ + Fe^3+', { medium: 'acidic' });
  assert.equal(both.ok, false);
  assert.equal(O.balanceHalfReaction('no arrow', { medium: 'acidic' }).ok, false);
  assert.equal(O.balanceHalfReaction('Fe^2+ -> Fe^3+', { medium: 'neutral' }).ok, false);
});

test('combining half-reactions equalises electrons and cancels medium species', () => {
  const cases = [
    ['Fe^2+ -> Fe^3+', 'MnO4^- -> Mn^2+', 'acidic', '5Fe^2+ + MnO4^- + 8H^+ -> 5Fe^3+ + Mn^2+ + 4H2O', 5],
    ['Zn -> Zn^2+', 'Cu^2+ -> Cu', 'acidic', 'Zn + Cu^2+ -> Zn^2+ + Cu', 2],
    ['Cr2O7^2- -> Cr^3+', 'Fe^2+ -> Fe^3+', 'acidic', '6Fe^2+ + Cr2O7^2- + 14H^+ -> 6Fe^3+ + 2Cr^3+ + 7H2O', 6],
    ['SO3^2- -> SO4^2-', 'MnO4^- -> MnO2', 'basic', '3SO3^2- + 2MnO4^- + H2O -> 3SO4^2- + 2MnO2 + 2OH^-', 6],
    ['Cl2 -> ClO^-', 'Cl2 -> Cl^-', 'basic', 'Cl2 + 2OH^- -> ClO^- + Cl^- + H2O', 1],
  ];
  for (const [a, b, medium, expected, e] of cases) {
    const r = O.combineHalfReactions(a, b, { medium });
    assert.equal(r.ok, true, `${a} + ${b}: ${r.error}`);
    assert.equal(r.equation, expected, `${a} + ${b}`);
    assert.equal(r.verified, true);
    assert.equal(r.electronsTransferredExact, String(e));
    assert.equal(r.latex, `\\ce{${expected}}`);
  }
  // Order of arguments is accepted either way when one is oxidation and one reduction.
  const swapped = O.combineHalfReactions('MnO4^- -> Mn^2+', 'Fe^2+ -> Fe^3+', { medium: 'acidic' });
  assert.equal(swapped.ok, true);
  assert.equal(swapped.equation, '5Fe^2+ + MnO4^- + 8H^+ -> 5Fe^3+ + Mn^2+ + 4H2O');
  // Accepts result objects from balanceHalfReaction()
  const ox = O.balanceHalfReaction('Fe^2+ -> Fe^3+', { medium: 'acidic' });
  const red = O.balanceHalfReaction('MnO4^- -> Mn^2+', { medium: 'acidic' });
  const combined = O.combineHalfReactions(ox, red, { medium: 'acidic' });
  assert.equal(combined.ok, true);
  assert.equal(combined.equation, '5Fe^2+ + MnO4^- + 8H^+ -> 5Fe^3+ + Mn^2+ + 4H2O');
  // Two oxidations or two reductions must be rejected.
  assert.equal(O.combineHalfReactions('Zn -> Zn^2+', 'Fe^2+ -> Fe^3+', { medium: 'acidic' }).ok, false);
});

test('balanceRedoxEquation prefers half-reactions, falls back to exact linear balance, and verifies', () => {
  const cases = [
    ['H2O2 + MnO4^- + H+ -> Mn^2+ + O2 + H2O', 'acidic', '5H2O2 + 2MnO4^- + 6H^+ -> 5O2 + 2Mn^2+ + 8H2O', 'half-reactions'],
    ['MnO4^- + Fe2+ + H+ -> Mn^2+ + Fe3+ + H2O', 'acidic', '5Fe2+ + MnO4^- + 8H^+ -> 5Fe3+ + Mn^2+ + 4H2O', 'half-reactions'],
    ['Cr2O7^2- + Fe2+ + H^+ -> Cr^3+ + Fe^3+ + H2O', 'acidic', '6Fe2+ + Cr2O7^2- + 14H^+ -> 6Fe^3+ + 2Cr^3+ + 7H2O', 'half-reactions'],
    ['CH4 + O2 -> CO2 + H2O', 'acidic', 'CH4 + 2O2 -> CO2 + 2H2O', 'half-reactions'],
    ['C2H4 + O2 -> CO2 + H2O', 'acidic', 'C2H4 + 3O2 -> 2CO2 + 2H2O', 'half-reactions'],
    ['Fe2O3 + CO -> Fe + CO2', 'acidic', '3CO + Fe2O3 -> 3CO2 + 2Fe', 'half-reactions'],
    ['Zn + Cu^2+ -> Zn^2+ + Cu', 'acidic', 'Zn + Cu^2+ -> Zn^2+ + Cu', 'half-reactions'],
    ['MnO4^- + SO3^2- + H2O -> MnO2 + SO4^2- + OH^-', 'basic', '3SO3^2- + 2MnO4^- + H2O -> 3SO4^2- + 2MnO2 + 2OH^-', 'half-reactions'],
    ['H2O2 -> H2O + O2', 'acidic', '2H2O2 -> O2 + 2H2O', 'half-reactions'],
    ['C2O4^2- + MnO4^- + H^+ -> CO2 + Mn^2+ + H2O', 'acidic', '5C2O4^2- + 2MnO4^- + 16H^+ -> 10CO2 + 2Mn^2+ + 8H2O', 'half-reactions'],
    ['Cu + HNO3 -> Cu(NO3)2 + NO + H2O', 'acidic', '3Cu + 8HNO3 -> 3Cu(NO3)2 + 2NO + 4H2O', 'linear-system'],
    ['KMnO4 + HCl -> KCl + MnCl2 + Cl2 + H2O', 'acidic', '2KMnO4 + 16HCl -> 2KCl + 2MnCl2 + 5Cl2 + 8H2O', 'linear-system'],
    ['Cl2 + NaOH -> NaCl + NaClO + H2O', 'basic', 'Cl2 + 2NaOH -> NaCl + NaClO + H2O', 'linear-system'],
  ];
  for (const [input, medium, expected, method] of cases) {
    const r = O.balanceRedoxEquation(input, { medium });
    assert.equal(r.ok, true, `${input}: ${r.error}`);
    assert.equal(r.equation, expected, input);
    assert.equal(r.method, method, input);
    assert.equal(r.verified, true, input);
    assert.equal(r.analysis.isRedox, true, input);
    assert.equal(r.analysis.electronBalance.balanced, true, input);
    assert.equal(r.latex, `\\ce{${r.equation}}`, input);
    for (const t of r.analysis.transitions) assert.ok(t.electronsExact > 0, input);
  }
  // Half-reactions attached when derivation succeeds
  const r = O.balanceRedoxEquation('MnO4^- + Fe2+ + H+ -> Mn^2+ + Fe3+ + H2O', { medium: 'acidic' });
  assert.equal(r.halfReactions.ok, true);
  assert.equal(r.halfReactions.matchesInput, true);
  assert.equal(r.halfReactions.oxidation.equation, 'Fe2+ -> Fe3+ + e^-');
  assert.equal(r.halfReactions.equation, r.equation);
  // Molecular spectators make the split ambiguous: explicitly reported, not invented
  const cu = O.balanceRedoxEquation('Cu + HNO3 -> Cu(NO3)2 + NO + H2O', { medium: 'acidic' });
  assert.equal(cu.halfReactions, null);
  assert.match(cu.halfReactionsError, /net ionic|half-reaction/i);
  // State symbols survive
  const stateful = O.balanceRedoxEquation('MnO4^-(aq) + Fe2+(aq) + H+(aq) -> Mn2+(aq) + Fe3+(aq) + H2O(l)', { medium: 'acidic' });
  assert.equal(stateful.ok, true);
  assert.ok(stateful.equation.includes('(aq)'));
  assert.equal(O.balanceRedoxEquation('nonsense', { medium: 'acidic' }).ok, false);
  assert.equal(O.balanceRedoxEquation('H2 + O2 -> H2O', { medium: 'neutral' }).ok, false);
});

test('deriveHalfReactions splits clean equations and refuses ambiguous ones', () => {
  for (const [eq, medium] of parityCases.derive) {
    const d = O.deriveHalfReactions(eq, medium);
    if (eq.startsWith('Cl2 + 2NaOH')) {
      assert.equal(d.ok, false);
      assert.match(d.error, /net ionic|half-reaction/i);
    } else {
      assert.equal(d.ok, true, `${eq}: ${d.error}`);
      assert.equal(d.matchesInput, true, eq);
      assert.equal(d.verified, true, eq);
      assert.equal(d.oxidation.input.includes('->'), true);
      assert.equal(d.reduction.input.includes('->'), true);
    }
  }
});

test('formatting helpers and exact fraction arithmetic', () => {
  assert.equal(O.formatOxidationStates('KMnO4'), 'K: +1, Mn: +7, O: -2');
  assert.equal(O.formatOxidationStates('Fe3O4'), 'Fe: +3 (Fe(III)), +2 (Fe(II)), O: -2');
  assert.equal(O.formatOxidationStates('KO2'), 'K: +1, O: -1/2');
  assert.equal(O.oxidationStatesToLatex('KMnO4'), '\\mathrm{K}^{+1}, \\mathrm{Mn}^{+7}, \\mathrm{O}^{-2}');
  assert.equal(O.toLatex('H2 + O2 -> H2O'), '\\ce{H2 + O2 -> H2O}');
  assert.equal(O.toLatex('\\ce{H2O}'), '\\ce{H2O}');
  const text = O.formatRedoxAnalysis('Zn + CuSO4 -> ZnSO4 + Cu');
  assert.match(text, /Zn: 0 → 2 \(oxidation\)/);
  assert.match(text, /Cu: 2 → 0 \(reduction\)/);
  assert.match(text, /Electrons transferred: 2/);
  assert.match(text, /Reducing agent\(s\): Zn/);
  assert.match(text, /Oxidising agent\(s\): CuSO4/);
  assert.match(O.formatRedoxAnalysis('HCl + NaOH -> NaCl + H2O'), /Not a redox/);
  assert.equal(O.Fraction.parse('1/3').add(O.Fraction.parse('1/6')).toString(), '1/2');
  assert.equal(O.Fraction.parse('-1/2').toString(), '-1/2');
  assert.equal(O.Fraction.parse('8/3').isInteger(), false);
  assert.equal(O.Fraction.parse('6/3').toString(), '2');
  assert.equal(O.Fraction.parse('0.5').toString(), '1/2');
});
