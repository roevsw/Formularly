import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as R from '../../app/js/core/reaction.js';
import { balanceReactionOrPredict } from '../../app/js/core/chem-calculator.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..', '..');

function conservation(result) {
  const totals = {};
  let charge = 0;
  const all = [
    ...result.reactants.map((f, i) => ({ f, c: result.reactant_coefficients[i], sign: -1 })),
    ...result.products.map((f, i) => ({ f, c: result.product_coefficients[i], sign: 1 })),
  ];
  for (const { f, c, sign } of all) {
    const p = R.parseFormula(f);
    for (const [el, cnt] of Object.entries(p.elements)) totals[el] = (totals[el] || 0) + sign * c * cnt;
    charge += sign * c * p.charge;
  }
  return { totals, charge };
}

// ---------------------------------------------------------------------------
// Notation: charges, hydrates, brackets, isotopes, coefficients, states
// ---------------------------------------------------------------------------
test('charges with numbers agree across notations', () => {
  for (const input of ['Fe2+', 'Fe^2+', 'Fe^{2+}']) {
    const p = R.parseFormula(input);
    assert.deepEqual(p.elements, { Fe: 1 });
    assert.equal(p.charge, 2, input);
  }
  assert.equal(R.parseFormula('Fe3+').charge, 3);
  assert.equal(R.parseFormula('Cu2+').charge, 2);
  assert.equal(R.parseFormula('O2-').charge, -2);
  assert.equal(R.parseFormula('Al3+').charge, 3);
});

test('mhchem caret charges inside and outside \\ce{}', () => {
  const p = R.parseFormula('MnO4^-');
  assert.deepEqual(p.elements, { Mn: 1, O: 4 });
  assert.equal(p.charge, -1);
  const p2 = R.parseFormula('\\ce{SO4^2-}');
  assert.deepEqual(p2.elements, { S: 1, O: 4 });
  assert.equal(p2.charge, -2);
  const p3 = R.parseFormula('SO4^{2-}');
  assert.equal(p3.charge, -2);
  assert.equal(R.parseFormula('NH4+').charge, 1);
  assert.equal(R.parseFormula('OH-').charge, -1);
  assert.equal(R.parseFormula('[Fe(CN)6]^3-').charge, -3);
  assert.deepEqual(R.parseFormula('[Fe(CN)6]^3-').elements, { Fe: 1, C: 6, N: 6 });
  assert.equal(R.parseFormula('[Fe(CN)6]3-').charge, -3);
  assert.equal(R.parseFormula('e^-').charge, -1);
  assert.equal(R.parseFormula('e-').charge, -1);
});

test('hydrates, nested groups, coefficients, states and isotopes', () => {
  const h = R.parseFormula('CuSO4·5H2O');
  assert.deepEqual(h.elements, { Cu: 1, S: 1, O: 9, H: 10 });
  assert.deepEqual(R.parseFormula('CuSO4.5H2O').elements, h.elements);
  assert.deepEqual(R.parseFormula('Al2(SO4)3').elements, { Al: 2, S: 3, O: 12 });
  assert.deepEqual(R.parseFormula('K4[Fe(CN)6]').elements, { K: 4, Fe: 1, C: 6, N: 6 });
  const c = R.parseFormula('2 H2O');
  assert.equal(c.coefficient, 2);
  assert.equal(c.formula, 'H2O');
  const s = R.parseFormula('AgCl(s)');
  assert.deepEqual(s.phases, ['s']);
  assert.equal(s.formula, 'AgCl');
  assert.equal(R.parseFormula('H2O(l)').phases[0], 'l');
  assert.equal(R.parseFormula('NaCl (aq)').phases[0], 'aq');
  assert.deepEqual(R.parseFormula('^{238}U').elements, { U: 1 });
  assert.deepEqual(R.parseFormula('Fe₂(SO₄)₃').elements, { Fe: 2, S: 3, O: 12 });
  assert.equal(R.parseFormula('SO₄²⁻').charge, -2);
  assert.equal(R.parseFormula('Fe²⁺').charge, 2);
  assert.throws(() => R.parseFormula('Xx2O'), /Unknown element/);
  assert.throws(() => R.parseFormula('H2(O'), /Unclosed/);
});

test('equation splitting keeps charge plus signs apart from separators', () => {
  const eq = R.parseEquation('MnO4^- + Fe^2+ + H^+ -> Mn^2+ + Fe^3+ + H2O');
  assert.deepEqual(eq.reactants.map(r => r.formula), ['MnO4^-', 'Fe^2+', 'H^+']);
  assert.deepEqual(eq.products.map(r => r.formula), ['Mn^2+', 'Fe^3+', 'H2O']);
  assert.equal(eq.arrow, '→');
  const compact = R.parseEquation('CH4+O2->CO2+H2O');
  assert.deepEqual(compact.reactants.map(r => r.formula), ['CH4', 'O2']);
  const latex = R.parseEquation('\\ce{CaCO3 ->[\\Delta] CaO + CO2}');
  assert.equal(latex.conditions.heat, true);
  assert.deepEqual(latex.products.map(r => r.formula), ['CaO', 'CO2']);
  const cond = R.parseEquation('CaCO3 (heat)');
  assert.equal(cond.conditions.heat, true);
  assert.equal(cond.hasArrow, false);
});

// ---------------------------------------------------------------------------
// Acceptance checks for the calculator
// ---------------------------------------------------------------------------
test('CH4 + O2 predicts complete combustion', () => {
  const r = R.predictProducts('CH4 + O2');
  assert.equal(r.outcome, 'reaction');
  assert.equal(r.equation, 'CH4 + 2O2 → CO2 + 2H2O');
  assert.equal(r.reaction_type, 'combustion');
  assert.equal(r.confidence, 'high');
  assert.equal(r.verified, true);
  assert.deepEqual(r.products, ['CO2', 'H2O']);
  assert.equal(r.latex, '\\ce{CH4 + 2O2 ->[ignition] CO2 + 2H2O}');
  assert.equal(r.equation_with_states, 'CH4(g) + 2O2(g) → CO2(g) + 2H2O(l)');
  assert.deepEqual(conservation(r).totals, { C: 0, H: 0, O: 0 });
  const arrow = R.predictProducts('CH4 + O2 ->');
  assert.equal(arrow.equation, 'CH4 + 2O2 → CO2 + 2H2O');
});

test('HCl + NaOH predicts neutralisation', () => {
  const r = R.predictProducts('HCl + NaOH');
  assert.equal(r.equation, 'HCl + NaOH → NaCl + H2O');
  assert.equal(r.reaction_type, 'neutralisation');
  assert.ok(r.reaction_types.includes('acid_base'));
  assert.equal(r.net_ionic.display, 'H⁺ + OH⁻ → H₂O(l)');
});

test('Zn + CuSO4 predicts single replacement', () => {
  const r = R.predictProducts('Zn + CuSO4');
  assert.equal(r.equation, 'Zn + CuSO4 → ZnSO4 + Cu');
  assert.equal(r.reaction_type, 'single_replacement');
  assert.equal(r.net_ionic.display, 'Zn(s) + Cu²⁺ → Zn²⁺ + Cu(s)');
});

test('AgNO3 + NaCl predicts precipitation and net ionic equation', () => {
  const r = R.predictProducts('AgNO3 + NaCl');
  assert.equal(r.equation, 'AgNO3 + NaCl → AgCl + NaNO3');
  assert.equal(r.reaction_type, 'double_replacement');
  assert.equal(r.equation_with_states, 'AgNO3(aq) + NaCl(aq) → AgCl(s) + NaNO3(aq)');
  assert.ok(r.products_with_states.includes('AgCl(s)'));
  assert.equal(r.net_ionic.display, 'Ag⁺ + Cl⁻ → AgCl(s)');
  assert.equal(r.net_ionic.equation, 'Ag^+ + Cl^- → AgCl(s)');
  assert.equal(r.net_ionic.latex, '\\ce{Ag+ + Cl- -> AgCl(s)}');
  assert.ok(r.net_ionic.spectator_display.includes('Na⁺'));
  assert.ok(r.net_ionic.spectator_display.includes('NO₃⁻'));
});

test('Na + H2O predicts hydroxide and hydrogen', () => {
  const r = R.predictProducts('Na + H2O');
  assert.equal(r.equation, '2Na + 2H2O → 2NaOH + H2');
  assert.equal(r.reaction_type, 'single_replacement');
  assert.equal(r.confidence, 'high');
});

test('CaCO3 on heating decomposes to CaO and CO2', () => {
  for (const input of ['CaCO3', 'CaCO3 (heat)', 'CaCO3 ->[heat]']) {
    const r = R.predictProducts(input);
    assert.equal(r.outcome, 'reaction', input);
    assert.equal(r.equation, 'CaCO3 → CaO + CO2', input);
    assert.equal(r.reaction_type, 'decomposition', input);
    assert.equal(r.latex, '\\ce{CaCO3 ->[\\Delta] CaO + CO2}', input);
  }
  assert.equal(R.predictProducts('CaCO3', { heat: true }).equation, 'CaCO3 → CaO + CO2');
});

test('Cu + HCl reports no reaction because copper is below hydrogen', () => {
  const r = R.predictProducts('Cu + HCl');
  assert.equal(r.ok, true);
  assert.equal(r.outcome, 'no_reaction');
  assert.equal(r.predicted, false);
  assert.equal(r.reason_code, 'metal_below_hydrogen');
  assert.equal(r.reaction_type, 'single_replacement');
  assert.match(r.explanation, /Copper lies below hydrogen/);
});

// ---------------------------------------------------------------------------
// Reaction rule coverage
// ---------------------------------------------------------------------------
const PREDICTION_TABLE = [
  ['C2H5OH + O2', {}, 'C2H5OH + 3O2 → 2CO2 + 3H2O', 'combustion'],
  ['Fe + O2', {}, '3Fe + 2O2 → Fe3O4', 'synthesis'],
  ['Na + Cl2', {}, '2Na + Cl2 → 2NaCl', 'synthesis'],
  ['CaO + H2O', {}, 'CaO + H2O → Ca(OH)2', 'synthesis'],
  ['SO3 + H2O', {}, 'SO3 + H2O → H2SO4', 'synthesis'],
  ['CaO + CO2', {}, 'CaO + CO2 → CaCO3', 'synthesis'],
  ['NH3 + HCl', {}, 'NH3 + HCl → NH4Cl', 'neutralisation'],
  ['2KClO3', { heat: true }, '2KClO3 → 2KCl + 3O2', 'decomposition'],
  ['H2O2', {}, '2H2O2 → 2H2O + O2', 'decomposition'],
  ['2NaHCO3', { heat: true }, '2NaHCO3 → Na2CO3 + CO2 + H2O', 'decomposition'],
  ['Cu(OH)2', { heat: true }, 'Cu(OH)2 → CuO + H2O', 'decomposition'],
  ['2HgO', { heat: true }, '2HgO → 2Hg + O2', 'decomposition'],
  ['2H2O', { electrolysis: true }, '2H2O → 2H2 + O2', 'decomposition'],
  ['2KMnO4', { heat: true }, '2KMnO4 → K2MnO4 + MnO2 + O2', 'decomposition'],
  ['Ca(NO3)2', { heat: true }, '2Ca(NO3)2 → 2CaO + 4NO2 + O2', 'decomposition'],
  ['NH4NO3', { heat: true }, 'NH4NO3 → N2O + 2H2O', 'decomposition'],
  ['H2CO3', {}, 'H2CO3 → CO2 + H2O', 'decomposition'],
  ['Zn + HCl', {}, 'Zn + 2HCl → ZnCl2 + H2', 'single_replacement'],
  ['Mg + H2SO4', {}, 'Mg + H2SO4 → MgSO4 + H2', 'single_replacement'],
  ['Fe + CuSO4', {}, 'Fe + CuSO4 → FeSO4 + Cu', 'single_replacement'],
  ['Cu + AgNO3', {}, 'Cu + 2AgNO3 → Cu(NO3)2 + 2Ag', 'single_replacement'],
  ['Cl2 + NaBr', {}, 'Cl2 + 2NaBr → 2NaCl + Br2', 'single_replacement'],
  ['Al + Fe2O3', {}, '2Al + Fe2O3 → Al2O3 + 2Fe', 'single_replacement'],
  ['H2 + CuO', { heat: true }, 'H2 + CuO → Cu + H2O', 'redox'],
  ['C + CuO', { heat: true }, 'C + 2CuO → 2Cu + CO2', 'redox'],
  ['3CO + Fe2O3', { heat: true }, '3CO + Fe2O3 → 2Fe + 3CO2', 'redox'],
  ['2HCl + Na2CO3', {}, '2HCl + Na2CO3 → 2NaCl + CO2 + H2O', 'double_replacement'],
  ['HCl + NaHCO3', {}, 'HCl + NaHCO3 → NaCl + CO2 + H2O', 'double_replacement'],
  ['HCl + CaCO3', {}, '2HCl + CaCO3 → CaCl2 + CO2 + H2O', 'double_replacement'],
  ['HCl + CuO', {}, '2HCl + CuO → CuCl2 + H2O', 'neutralisation'],
  ['FeCl3 + NaOH', {}, 'FeCl3 + 3NaOH → Fe(OH)3 + 3NaCl', 'double_replacement'],
  ['NH4Cl + NaOH', {}, 'NH4Cl + NaOH → NaCl + NH3 + H2O', 'double_replacement'],
  ['BaCl2 + Na2SO4', {}, 'BaCl2 + Na2SO4 → BaSO4 + 2NaCl', 'double_replacement'],
  ['Pb(NO3)2 + KI', {}, 'Pb(NO3)2 + 2KI → PbI2 + 2KNO3', 'double_replacement'],
  ['CO2 + NaOH', {}, 'CO2 + 2NaOH → Na2CO3 + H2O', 'neutralisation'],
  ['CO2 + Ca(OH)2', {}, 'CO2 + Ca(OH)2 → CaCO3 + H2O', 'neutralisation'],
  ['MnO4^- + Fe^2+ + H^+', {}, 'MnO4^- + 5Fe^2+ + 8H^+ → Mn^2+ + 5Fe^3+ + 4H2O', 'redox'],
  ['Cr2O7^2- + Fe^2+ + H^+', {}, 'Cr2O7^2- + 6Fe^2+ + 14H^+ → 2Cr^3+ + 6Fe^3+ + 7H2O', 'redox'],
  ['MnO4^- + H2O2 + H^+', {}, '2MnO4^- + 5H2O2 + 6H^+ → 2Mn^2+ + 5O2 + 8H2O', 'redox'],
  ['MnO4^- + C2O4^2- + H^+', {}, '2MnO4^- + 5C2O4^2- + 16H^+ → 2Mn^2+ + 10CO2 + 8H2O', 'redox'],
  ['MnO4^- + SO3^2- + OH^-', {}, '2MnO4^- + 3SO3^2- + H2O → 2MnO2 + 2OH^- + 3SO4^2-', 'redox'],
  ['KMnO4 + FeSO4 + H2SO4', {}, '2KMnO4 + 10FeSO4 + 8H2SO4 → 2MnSO4 + 5Fe2(SO4)3 + K2SO4 + 8H2O', 'redox'],
  ['K2Cr2O7 + FeSO4 + H2SO4', {}, 'K2Cr2O7 + 6FeSO4 + 7H2SO4 → Cr2(SO4)3 + 3Fe2(SO4)3 + K2SO4 + 7H2O', 'redox'],
  ['KMnO4 + HCl', {}, '2KMnO4 + 16HCl → 2MnCl2 + 2KCl + 5Cl2 + 8H2O', 'redox'],
  ['KMnO4 + H2O2 + H2SO4', {}, '2KMnO4 + 5H2O2 + 3H2SO4 → 2MnSO4 + K2SO4 + 5O2 + 8H2O', 'redox'],
  ['Cu + HNO3', { dilute: true }, '3Cu + 8HNO3 → 3Cu(NO3)2 + 2NO + 4H2O', 'redox'],
  ['Cu + HNO3', { concentrated: true }, 'Cu + 4HNO3 → Cu(NO3)2 + 2NO2 + 2H2O', 'redox'],
  ['Cu + H2SO4', { concentrated: true, heat: true }, 'Cu + 2H2SO4 → CuSO4 + SO2 + 2H2O', 'redox'],
  ['Cl2 + NaOH', {}, 'Cl2 + 2NaOH → NaCl + NaClO + H2O', 'redox'],
  ['3Cl2 + 6NaOH', { hot: true, concentrated: true }, '3Cl2 + 6NaOH → 5NaCl + NaClO3 + 3H2O', 'redox'],
  ['CaC2 + H2O', {}, 'CaC2 + 2H2O → Ca(OH)2 + C2H2', 'hydrolysis'],
  ['Na2O2 + H2O', {}, '2Na2O2 + 2H2O → 4NaOH + O2', 'redox'],
  ['CaCO3 + CO2 + H2O', {}, 'CaCO3 + CO2 + H2O → Ca(HCO3)2', 'synthesis'],
  ['CuSO4 + H2O', {}, 'CuSO4 + 5H2O → CuSO4·5H2O', 'hydration'],
  ['2SO2 + O2', { catalyst: 'V2O5' }, '2SO2 + O2 ⇌ 2SO3', 'synthesis'],
  ['2NO + O2', {}, '2NO + O2 → 2NO2', 'synthesis'],
];

test('reaction rule coverage table', () => {
  for (const [input, options, equation, type] of PREDICTION_TABLE) {
    const r = R.predictProducts(input, options);
    assert.equal(r.outcome, 'reaction', `${input}: ${r.reason || r.error || ''}`);
    assert.equal(r.equation, equation, input);
    assert.equal(r.reaction_type, type, input);
    assert.equal(r.verified, true, input);
    const { totals, charge } = conservation(r);
    assert.ok(Object.values(totals).every(v => v === 0), `${input} atom balance`);
    assert.equal(charge, 0, `${input} charge balance`);
  }
});

test('no-reaction predictions are explicit', () => {
  for (const input of ['Cu + ZnSO4', 'I2 + KBr', 'NaCl + KNO3', 'HCl + NaNO3', 'NaOH + KCl', 'Cu + H2O', 'Au + O2', 'CuO + H2O', 'CO + H2O', 'SiO2 + H2O']) {
    const r = R.predictProducts(input);
    assert.equal(r.outcome, 'no_reaction', input);
    assert.equal(r.predicted, false, input);
    assert.ok(r.reason_code, input);
    assert.ok(r.explanation.length > 10, input);
  }
});

test('outside the rules returns cannot_predict with an explicit reason code', () => {
  const expected = {
    'CH4': 'no_decomposition_rule',
    'NaCl + H2O': 'dissolution_only',
    'Xe + F2': 'noble_gas_chemistry',
    'C2H5OH + Na': 'organic_reaction_unsupported',
    'Fe2O3 + H2O + NaCl': 'no_matching_rule',
  };
  for (const [input, code] of Object.entries(expected)) {
    const r = R.predictProducts(input);
    assert.equal(r.outcome, 'cannot_predict', input);
    assert.equal(r.predicted, false, input);
    assert.deepEqual(r.products, [], input);
    assert.equal(r.reason_code, code, input);
    assert.match(r.reason, /cannot be predicted/i, input);
  }
  const bad = R.predictProducts('H2 + Xx');
  assert.equal(bad.ok, false);
  assert.equal(bad.outcome, 'error');
  const medium = R.predictProducts('KMnO4 + FeSO4');
  assert.equal(medium.outcome, 'cannot_predict');
  assert.equal(medium.reason_code, 'redox_needs_medium');
  const stable = R.predictProducts('Na2CO3');
  assert.equal(stable.outcome, 'cannot_predict');
  assert.equal(stable.reason_code, 'stable_alkali_carbonate');
});

test('supplied products are balanced exactly', () => {
  const r = R.predictProducts('CH4 + O2 -> CO2 + H2O');
  assert.equal(r.outcome, 'reaction');
  assert.equal(r.predicted, false);
  assert.equal(r.given_products, true);
  assert.equal(r.equation, 'CH4 + 2O2 → CO2 + 2H2O');
  const bad = R.predictProducts('H2 + O2 -> H2O + CO2');
  assert.equal(bad.outcome, 'cannot_predict');
  assert.equal(bad.reason_code, 'balance_failed');
});

test('array and object inputs are accepted', () => {
  const a = R.predictProducts(['CH4', 'O2']);
  assert.equal(a.equation, 'CH4 + 2O2 → CO2 + 2H2O');
  const b = R.predictProducts({ reactants: ['CaCO3'], conditions: { heat: true } });
  assert.equal(b.equation, 'CaCO3 → CaO + CO2');
  const c = R.predictProducts({ reactants: ['Cu', 'HNO3'], conditions: { concentrated: true } });
  assert.equal(c.equation, 'Cu + 4HNO3 → Cu(NO3)2 + 2NO2 + 2H2O');
});

// ---------------------------------------------------------------------------
// Balancing and invariants
// ---------------------------------------------------------------------------
test('exact balancer handles atoms, charge and hydrates', () => {
  const r = R.balanceEquation('MnO4^- + Fe^2+ + H^+ -> Mn^2+ + Fe^3+ + H2O');
  assert.deepEqual(r.reactant_coefficients, [1, 5, 8]);
  assert.deepEqual(r.product_coefficients, [1, 5, 4]);
  assert.equal(r.verified, true);
  assert.equal(r.charged, true);
  const h = R.balanceEquation('CuSO4·5H2O -> CuSO4 + H2O');
  assert.deepEqual(h.product_coefficients, [1, 5]);
  const big = R.balanceEquation('KMnO4 + FeSO4 + H2SO4 -> MnSO4 + Fe2(SO4)3 + K2SO4 + H2O');
  assert.deepEqual(big.reactant_coefficients, [2, 10, 8]);
  assert.equal(big.latex, '\\ce{2KMnO4 + 10FeSO4 + 8H2SO4 -> 2MnSO4 + 5Fe2(SO4)3 + K2SO4 + 8H2O}');
});

test('balancer rejects impossible equations and reports why', () => {
  const bad = R.tryBalanceEquation('H2 + O2 -> H2O + CO2');
  assert.equal(bad.ok, false);
  assert.match(bad.error, /no non-trivial balanced solution|positive integer coefficients/i);
  const noArrow = R.tryBalanceEquation('H2 + O2');
  assert.equal(noArrow.ok, false);
  assert.match(noArrow.error, /arrow/i);
  const mismatched = R.tryBalanceEquation('Na -> Cl2');
  assert.equal(mismatched.ok, false);
});

test('every prediction fixture conserves atoms and charge', () => {
  const cases = JSON.parse(fs.readFileSync(path.join(here, '..', 'fixtures', 'reaction_cases.json'), 'utf8'));
  let reactions = 0;
  for (const c of cases) {
    if (c.op !== 'predict') continue;
    const r = R.predictProducts(c.input, c.options || {});
    if (r.outcome !== 'reaction' || r.given_products) continue;
    reactions += 1;
    assert.equal(r.verified, true, c.input);
    assert.equal(r.reactants.length, r.reactant_coefficients.length, c.input);
    assert.equal(r.products.length, r.product_coefficients.length, c.input);
    assert.equal(r.products_with_states.length, r.products.length, c.input);
    for (const k of [...r.reactant_coefficients, ...r.product_coefficients]) {
      assert.ok(Number.isInteger(k) && k > 0, `${c.input} coefficient ${k}`);
    }
    const { totals, charge } = conservation(r);
    assert.ok(Object.values(totals).every(v => v === 0), `${c.input} atoms`);
    assert.equal(charge, 0, `${c.input} charge`);
    assert.ok(r.equation.includes(' → ') || r.equation.includes(' ⇌ '), c.input);
    assert.ok(r.latex.startsWith('\\ce{') && r.latex.endsWith('}'), c.input);
    assert.equal(r.ast.type, 'math', c.input);
    assert.ok(r.ast.children.length > 0, c.input);
  }
  assert.ok(reactions > 150, `expected many balanced reactions, got ${reactions}`);
});

// ---------------------------------------------------------------------------
// Net ionic equations
// ---------------------------------------------------------------------------
test('net ionic conversion, spectators and no-reaction detection', () => {
  const r = R.netIonicEquation('AgNO3 + NaCl -> AgCl(s) + NaNO3');
  assert.equal(r.outcome, 'reaction');
  assert.equal(r.display, 'Ag⁺ + Cl⁻ → AgCl(s)');
  assert.equal(r.complete_ionic.display, 'Ag⁺ + NO₃⁻ + Na⁺ + Cl⁻ → AgCl(s) + Na⁺ + NO₃⁻');
  assert.deepEqual(r.spectators, ['NO3^-', 'Na^+']);
  const n = R.netIonicEquation('HCl + NaOH -> NaCl + H2O');
  assert.equal(n.display, 'H⁺ + OH⁻ → H₂O(l)');
  const p = R.netIonicEquation('CaCO3 + 2HCl -> CaCl2 + CO2 + H2O');
  assert.equal(p.display, 'CaCO₃(s) + 2H⁺ → Ca²⁺ + CO₂(g) + H₂O(l)');
  const nr = R.netIonicEquation('NaCl + KNO3 -> NaNO3 + KCl');
  assert.equal(nr.outcome, 'no_reaction');
  const non = R.netIonicEquation('CH4 + 2O2 -> CO2 + 2H2O');
  assert.equal(non.ionic, false);
  assert.equal(non.outcome, 'not_ionic');
  const dry = R.netIonicEquation('CaCO3 -> CaO + CO2');
  assert.equal(dry.ionic, false);
  assert.equal(dry.outcome, 'not_ionic');
  assert.equal(dry.display, 'CaCO₃(s) → CaO(s) + CO₂(g)');
  const oxide = R.netIonicEquation('Na2O + CO2 -> Na2CO3');
  assert.ok(oxide.complete_ionic.display.startsWith('Na₂O(s) + CO₂(g)'));
  assert.ok(!oxide.complete_ionic.display.includes('O²⁻'));
});

// ---------------------------------------------------------------------------
// Solubility, activity series and formatting helpers
// ---------------------------------------------------------------------------
test('solubility rules', () => {
  const cases = [
    ['NaCl', 'soluble'], ['AgNO3', 'soluble'], ['NH4Cl', 'soluble'], ['CaCO3', 'insoluble'],
    ['AgCl', 'insoluble'], ['BaSO4', 'insoluble'], ['PbI2', 'insoluble'], ['Cu(OH)2', 'insoluble'],
    ['CaSO4', 'slightly_soluble'], ['Ca(OH)2', 'slightly_soluble'], ['Ag2SO4', 'slightly_soluble'],
    ['PbCl2', 'slightly_soluble'], ['KClO4', 'slightly_soluble'], ['HCl', 'soluble'],
    ['CaO', 'insoluble'], ['Na2O', 'insoluble'], ['Na2O2', 'insoluble'], ['Mg3N2', 'insoluble'],
  ];
  for (const [f, cat] of cases) assert.equal(R.solubility(f).category, cat, f);
  assert.equal(R.dissociateSpecies(R.parseFormula('CaO')), null);
  assert.equal(R.dissociateSpecies(R.parseFormula('Na2O')), null);
  assert.equal(R.decomposeIonic('Al2(SO4)3').cation.charge, 3);
  assert.equal(R.decomposeIonic('Al2(SO4)3').anion_count, 3);
  assert.equal(R.formatIonic({ formula: 'Al', charge: 3, polyatomic: false }, { formula: 'SO4', charge: -2, polyatomic: true }), 'Al2(SO4)3');
  assert.equal(R.formatIonic({ formula: 'NH4', charge: 1, polyatomic: true }, { formula: 'SO4', charge: -2, polyatomic: true }), '(NH4)2SO4');
});

test('activity series ordering', () => {
  assert.equal(R.isMetalAbove('Zn', 'Cu'), true);
  assert.equal(R.isMetalAbove('Cu', 'Zn'), false);
  assert.equal(R.isMetalAbove('Cu', 'H'), false);
  assert.equal(R.isMetalAbove('Na', 'H'), true);
  assert.equal(R.isHalogenAbove('Cl2', 'Br2'), true);
  assert.equal(R.isHalogenAbove('I2', 'Cl2'), false);
});

test('formatting helpers: Unicode and mhchem', () => {
  assert.equal(R.toUnicodeFormula('Fe^2+'), 'Fe²⁺');
  assert.equal(R.toUnicodeFormula('SO4^2-'), 'SO₄²⁻');
  assert.equal(R.toUnicodeFormula('Al2(SO4)3'), 'Al₂(SO₄)₃');
  assert.equal(R.toUnicodeFormula('AgCl(s)'), 'AgCl(s)');
  assert.equal(R.toMhchemFormula('Na^+'), 'Na+');
  assert.equal(R.toMhchemFormula('SO4^2-'), 'SO4^2-');
  assert.equal(R.toMhchemFormula('Fe^2+'), 'Fe^2+');
  assert.equal(R.toMhchemFormula('AgCl(s)'), 'AgCl(s)');
});

test('equation AST nodes use the shared chemistry roles', () => {
  const ast = R.equationToAst('CH4 + 2O2 -> CO2 + 2H2O');
  assert.equal(ast.version, 1);
  assert.equal(ast.type, 'math');
  const texts = [];
  const walk = (node) => {
    if (!node || typeof node !== 'object') return;
    if (node.type === 'char') texts.push(node.value);
    if (node.type === 'text') texts.push(node.text);
    if (Array.isArray(node.children)) node.children.forEach(walk);
    if (Array.isArray(node.slots)) node.slots.forEach(slot => slot.forEach(walk));
  };
  walk(ast);
  assert.ok(texts.join('').includes('CH4'));
  assert.ok(ast.children.some(n => n.type === 'template' && n.template === 'arrow' && n.props.kind === 'rightarrow'));
  const fe = R.formulaToAstNodes('Fe^2+');
  assert.equal(fe.length, 1);
  assert.equal(fe[0].template, 'scripts');
  assert.equal(fe[0].props.hasSup, true);
  const agcl = R.formulaToAstNodes('AgCl(s)');
  assert.equal(agcl[agcl.length - 1].role, 'chem-state');
  assert.equal(agcl[agcl.length - 1].text, '(s)');
});

test('generated reaction-data.js matches the shared JSON file', () => {
  const json = JSON.parse(fs.readFileSync(path.join(root, 'data', 'reaction_rules.json'), 'utf8'));
  assert.deepEqual(R.REACTION_DATA, json);
  assert.equal(R.REACTION_DATA.elements.length, 118);
  assert.equal(R.REACTION_DATA.solubility.overrides.length > 80, true);
});

// ---------------------------------------------------------------------------
// State symbols
// ---------------------------------------------------------------------------
test('heated solid decompositions label salts as solids', () => {
  const cases = [
    ['2KClO3', { heat: true }, '2KClO3(s) → 2KCl(s) + 3O2(g)'],
    ['KClO3', { heat: true }, '2KClO3(s) → 2KCl(s) + 3O2(g)'],
    ['RbClO3', { heat: true }, '2RbClO3(s) → 2RbCl(s) + 3O2(g)'],
    ['2KMnO4', { heat: true }, '2KMnO4(s) → K2MnO4(s) + MnO2(s) + O2(g)'],
    ['CaCO3', { heat: true }, 'CaCO3(s) → CaO(s) + CO2(g)'],
    ['2NaHCO3', { heat: true }, '2NaHCO3(s) → Na2CO3(s) + CO2(g) + H2O(l)'],
    ['Cu(OH)2', { heat: true }, 'Cu(OH)2(s) → CuO(s) + H2O(l)'],
    ['2HgO', { heat: true }, '2HgO(s) → 2Hg(l) + O2(g)'],
    ['CuSO4·5H2O', { heat: true }, 'CuSO4·5H2O(s) → CuSO4(s) + 5H2O(g)'],
  ];
  for (const [input, options, expected] of cases) {
    const r = R.predictProducts(input, options);
    assert.equal(r.equation_with_states, expected, input);
    assert.ok(!r.equation_with_states.includes('(aq)'), input);
  }
});

test('dry synthesis products are solids and aqueous reactions keep aqueous salts', () => {
  const cases = [
    ['Fe + Cl2', {}, '2Fe(s) + 3Cl2(g) → 2FeCl3(s)'],
    ['2Na + Cl2', {}, '2Na(s) + Cl2(g) → 2NaCl(s)'],
    ['Fe + S', {}, 'Fe(s) + S(s) → FeS(s)'],
    ['AgNO3 + NaCl', {}, 'AgNO3(aq) + NaCl(aq) → AgCl(s) + NaNO3(aq)'],
    ['Zn + HCl', {}, 'Zn(s) + 2HCl(aq) → ZnCl2(aq) + H2(g)'],
    ['CaCO3 + CO2 + H2O', {}, 'CaCO3(s) + CO2(g) + H2O(l) → Ca(HCO3)2(aq)'],
    ['NaH + H2O', {}, 'NaH(s) + H2O(l) → NaOH(aq) + H2(g)'],
  ];
  for (const [input, options, expected] of cases) {
    assert.equal(R.predictProducts(input, options).equation_with_states, expected, input);
  }
});

test('stateFor falls back to ambient states for salts and elements', () => {
  assert.equal(R.stateFor('KCl'), 's');
  assert.equal(R.stateFor('RbCl'), 's');
  assert.equal(R.stateFor('KClO4'), 's');
  assert.equal(R.stateFor('K2MnO4'), 's');
  assert.equal(R.stateFor('FeCl3'), 's');
  assert.equal(R.stateFor('CuSO4·5H2O'), 's');
  assert.equal(R.stateFor('Na2O2'), 's');
  assert.equal(R.stateFor('Hg'), 'l');
  assert.equal(R.stateFor('Br2'), 'l');
  assert.equal(R.stateFor('O2'), 'g');
  assert.equal(R.stateFor('Na+'), null);
});

test('balanceReactionOrPredict predicts and balances reactant-only input', () => {
  const predicted = [
    ['CH4 + O2', 'CH4 + 2O2 → CO2 + 2H2O'],
    ['HCl + NaOH', 'HCl + NaOH → NaCl + H2O'],
    ['Zn + CuSO4', 'Zn + CuSO4 → ZnSO4 + Cu'],
    ['AgNO3 + NaCl', 'AgNO3 + NaCl → AgCl(s) + NaNO3'],
    ['Na + H2O', '2Na + 2H2O → 2NaOH + H2'],
    ['CaCO3', 'CaCO3 → CaO + CO2'],
  ];
  for (const [input, expected] of predicted) {
    const result = balanceReactionOrPredict(input);
    assert.equal(result.equation, expected, input);
    assert.equal(result.predictedProducts, true, input);
    assert.ok(Array.isArray(result.reactants) && result.reactants.length >= 1, input);
    assert.ok(Array.isArray(result.products) && result.products.length >= 1, input);
  }
  const alreadyComplete = balanceReactionOrPredict('H2 + O2 -> H2O');
  assert.equal(alreadyComplete.equation, '2H2 + O2 → 2H2O');
  assert.equal(alreadyComplete.predictedProducts, false);
  const noReaction = balanceReactionOrPredict('Cu + HCl');
  assert.equal(noReaction.noReaction, true);
  assert.equal(noReaction.equation, 'No reaction');
  assert.throws(() => balanceReactionOrPredict('Zz + Qq'), /Could not predict products/);
  assert.throws(() => balanceReactionOrPredict(''), /Enter a reaction or reactants first/);
  assert.throws(() => balanceReactionOrPredict('-> H2O'), /Both sides of the reaction/);
});
