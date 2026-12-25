import test from 'node:test';
import assert from 'node:assert/strict';
import * as N from '../../app/js/core/nomenclature.js';
import * as RN from '../../app/js/core/reaction-names.js';
import * as R from '../../app/js/core/reaction.js';
import * as C from '../../app/js/core/chem-calculator.js';
import { reactionPayload, renderResultHtml, netIonicNameEntries } from '../../app/js/ui/chemistry-panel.js';

test('nomenclature formulaName names salts and returns null outside the tables', () => {
  assert.equal(N.formulaName('Na2SO4'), 'sodium sulfate');
  assert.equal(N.formulaName('BaSO4'), 'barium sulfate');
  assert.equal(N.formulaName('MgCl2'), 'magnesium chloride');
  assert.equal(N.formulaName('KCl'), 'potassium chloride');
  assert.equal(N.formulaName('Fe^2+'), 'iron(II) ion');
  assert.equal(N.formulaName('MnO4^-'), 'permanganate ion');
  assert.equal(N.formulaName(''), null);
  assert.equal(N.formulaName('Si(CO3)2'), null);
});

test('reaction naming adapter keeps formulas as fallback and builds records', () => {
  assert.equal(RN.nameForFormula('Na2SO4'), 'sodium sulfate');
  assert.equal(RN.nameForFormula('Si(CO3)2'), null);
  assert.deepEqual(RN.namesFor(['Na2SO4', 'Si(CO3)2']), ['sodium sulfate', 'Si(CO3)2']);
  const records = RN.recordsFor(['BaSO4', 'Si(CO3)2'], [2, 1], ['s', null]);
  assert.deepEqual(records, [
    { formula: 'BaSO4', name: 'barium sulfate', name_known: true, coefficient: 2, state: 's' },
    { formula: 'Si(CO3)2', name: 'Si(CO3)2', name_known: false, coefficient: 1, state: null },
  ]);
});

test('product prediction exposes nomenclature names and records', () => {
  const cases = [
    ['H2SO4 + NaOH', ['sodium sulfate', 'water']],
    ['BaCl2 + Na2SO4', ['barium sulfate', 'sodium chloride']],
    ['Mg + HCl', ['magnesium chloride', 'hydrogen']],
    ['AgNO3 + NaCl', ['silver chloride', 'sodium nitrate']],
  ];
  for (const [input, expected] of cases) {
    const result = R.predictProducts(input);
    assert.equal(result.outcome, 'reaction', input);
    assert.deepEqual(result.product_names, expected, input);
    assert.deepEqual(result.product_records.map((row) => row.name), expected, input);
    assert.ok(result.product_records.every((row) => row.name_known), input);
  }
  const chlorate = R.predictProducts('2KClO3', { heat: true });
  assert.deepEqual(chlorate.product_names, ['potassium chloride', 'oxygen']);
  assert.deepEqual(chlorate.product_records.map((row) => row.formula), ['KCl', 'O2']);
  assert.deepEqual(chlorate.product_records.map((row) => row.coefficient), [2, 3]);
});

test('net ionic results include ion and spectator names in both reaction engines', () => {
  const result = R.predictProducts('AgNO3 + NaCl');
  assert.equal(result.net_ionic.net_left[0].name, 'silver ion');
  assert.equal(result.net_ionic.net_right[0].name, 'silver chloride');
  assert.deepEqual(result.net_ionic.spectator_names, ['nitrate ion', 'sodium ion']);

  const panelResult = C.predictProducts('AgNO3 + NaCl');
  const net = C.netIonicEquation(panelResult);
  assert.equal(net.left[0].name, 'silver ion');
  assert.equal(net.left[1].name, 'chloride ion');
  assert.equal(net.right[0].name, 'silver chloride');
  assert.deepEqual(net.spectator_names, ['nitrate ion', 'sodium ion']);
  const balanced = C.balanceReaction('2KClO3 -> 2KCl + 3O2');
  assert.deepEqual(balanced.product_names, ['potassium chloride', 'oxygen']);
  assert.deepEqual(balanced.product_records.map((row) => row.name), ['potassium chloride', 'oxygen']);
});

test('chemistry panel net ionic result keeps solid oxides molecular', () => {
  const molecular = C.predictProducts('CaCO3 (heat)');
  assert.equal(molecular.equation, 'CaCO3 → CaO + CO2');
  const net = C.netIonicEquation(molecular);
  assert.equal(net.ok, true);
  assert.equal(net.ionic, false);
  assert.equal(net.outcome, 'not_ionic');
  assert.equal(net.equation, 'CaCO3 → CaO + CO2');
  assert.equal(net.latex, '\\ce{CaCO3 -> CaO + CO2}');
  assert.ok(!/[⁺⁻]/.test(net.equation));
  assert.deepEqual(net.right.map((item) => item.formula), ['CaO', 'CO2']);
  assert.equal(reactionPayload(molecular).extras.length, 0);

  const oxide = C.netIonicEquation(C.predictProducts('Na2O + H2O'));
  assert.equal(oxide.ionic, true);
  assert.ok(!oxide.equation.includes('O²⁻'));
  assert.ok(oxide.left.some((item) => item.formula === 'Na2O' && item.molecular));

  const silver = C.netIonicEquation(C.predictProducts('AgNO3 + NaCl'));
  assert.equal(silver.ionic, true);
  assert.equal(silver.outcome, 'reaction');
  assert.equal(silver.equation, 'Ag⁺ + Cl⁻ → AgCl(s)');
});

test('chemistry panel reaction result renders product names and net ionic extra names', () => {
  const payload = reactionPayload(C.predictProducts('H2SO4 + NaOH'));
  assert.deepEqual(payload.names.map((entry) => entry.name), ['sodium sulfate', 'water']);
  const html = renderResultHtml(payload);
  assert.match(html, /data-chem-names/);
  assert.match(html, /sodium sulfate/);
  assert.match(html, /water/);

  const silver = reactionPayload(C.predictProducts('AgNO3 + NaCl'));
  const silverHtml = renderResultHtml(silver);
  assert.match(silverHtml, /silver chloride/);
  assert.match(silverHtml, /sodium nitrate/);
  assert.equal(silver.extras.length, 1);
  assert.ok(silver.extras[0].names.some((entry) => entry.name === 'silver ion'));
  assert.ok(silver.extras[0].names.some((entry) => entry.name === 'nitrate ion'));
  assert.match(silverHtml, /nitrate ion/);
});

test('reaction text lines use Unicode subscripts and superscript charges', () => {
  assert.equal(C.speciesDisplayFormula('MnO4^-', -1), 'MnO₄⁻');
  assert.equal(C.speciesDisplayFormula('Fe2+', 2), 'Fe²⁺');
  assert.equal(C.speciesDisplayFormula('Fe^2+', 2), 'Fe²⁺');
  assert.equal(C.speciesDisplayFormula('H+', 1), 'H⁺');
  assert.equal(C.speciesDisplayFormula('H2O', 0), 'H₂O');
  assert.equal(C.molarMass('Fe2+').displayFormula, 'Fe²⁺');
  assert.equal(C.molarMass('SO4^2-').displayFormula, 'SO₄²⁻');
  assert.equal(C.molarMass('MnO4^-').displayFormula, 'MnO₄⁻');

  const reaction = C.predictProducts('MnO4^- + Fe2+ + H+');
  assert.equal(reaction.equation, 'MnO4^- + 5Fe2+ + 8H+ → Mn2+ + 5Fe3+ + 4H2O');
  const display = C.reactionDisplayText(reaction);
  assert.equal(display, 'MnO₄⁻ + 5Fe²⁺ + 8H⁺ → Mn²⁺ + 5Fe³⁺ + 4H₂O');
  assert.ok(!/\^/.test(display));
  assert.ok(!/\d[+-](?![⁺⁻])/.test(display.replace(/H₂O/g, '')));
  assert.equal(reactionPayload(reaction).text, display);
  assert.equal(C.reactionDisplayText(C.predictProducts('CaCO3 (heat)')), 'CaCO₃ → CaO + CO₂ (heat)');
});

test('net ionic equations accept an equation already written with ions', () => {
  const predicted = C.predictProducts('MnO4^- + Fe2+ + H+');
  const fromPrediction = C.netIonicEquation(predicted);
  assert.equal(fromPrediction.ok, true);
  assert.equal(fromPrediction.ionic, true);
  assert.equal(fromPrediction.outcome, 'reaction');
  assert.equal(fromPrediction.alreadyIonic, true);
  assert.equal(fromPrediction.display, 'MnO₄⁻ + 5Fe²⁺ + 8H⁺ → Mn²⁺ + 5Fe³⁺ + 4H₂O');
  assert.equal(fromPrediction.text, fromPrediction.display);
  assert.match(fromPrediction.steps[0], /already written as ions/);
  assert.match(fromPrediction.steps.at(-1), /MnO₄⁻ \+ 5Fe²⁺ \+ 8H⁺ → Mn²⁺ \+ 5Fe³⁺ \+ 4H₂O$/);
  assert.equal(fromPrediction.note, undefined);

  const typed = C.netIonicEquation('MnO4^- + 5Fe^2+ + 8H^+ -> Mn^2+ + 5Fe^3+ + 4H2O');
  assert.equal(typed.ionic, true);
  assert.equal(typed.outcome, 'reaction');
  assert.equal(typed.display, 'MnO₄⁻ + 5Fe²⁺ + 8H⁺ → Mn²⁺ + 5Fe³⁺ + 4H₂O');
  assert.equal(typed.left[0].formula, 'MnO4');
  assert.equal(typed.left[0].charge, -1);
  assert.equal(typed.right.at(-1).formula, 'H2O');
  assert.equal(typed.right.at(-1).molecular, true);

  const heavy = C.netIonicEquation('CaCO3 + 2HCl -> CaCl2 + CO2 + H2O');
  assert.equal(heavy.ionic, true);
  assert.equal(heavy.alreadyIonic, false);
  assert.equal(heavy.display, 'CaCO₃ + 2H⁺ → Ca²⁺ + CO₂ + H₂O');

  const molecularOnly = C.netIonicEquation(C.predictProducts('CaCO3 (heat)'));
  assert.equal(molecularOnly.ionic, false);
  assert.equal(molecularOnly.outcome, 'not_ionic');
  assert.equal(molecularOnly.equation, 'CaCO3 → CaO + CO2');
  assert.equal(molecularOnly.display, 'CaCO₃ → CaO + CO₂');
  assert.ok(molecularOnly.note);
});


test('permanganate species labels and molecular equation use Unicode formulas', () => {
  const predicted = C.predictProducts('MnO4^- + Fe2+ + H+');
  const net = C.netIonicEquation(predicted);
  const names = netIonicNameEntries(net);
  const display = Object.fromEntries(names.map((entry) => [entry.name, entry.displayFormula]));
  assert.equal(display['permanganate ion'], 'MnO₄⁻');
  assert.equal(display['iron(II) ion'], 'Fe²⁺');
  assert.equal(display['hydrogen ion'], 'H⁺');
  assert.equal(display['manganese(II) ion'], 'Mn²⁺');
  assert.equal(display['water'], 'H₂O');
  const payload = reactionPayload(predicted);
  assert.equal(payload.text, 'MnO₄⁻ + 5Fe²⁺ + 8H⁺ → Mn²⁺ + 5Fe³⁺ + 4H₂O');
  assert.ok(!/\^/.test(payload.text));
});
