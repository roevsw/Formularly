import test from 'node:test';
import assert from 'node:assert/strict';
import * as engine from '../../app/js/core/chemistry-engine.js';

function close(actual, expected, tolerance = 1e-6) {
  assert.ok(Number.isFinite(actual), `expected a finite number, got ${actual}`);
  assert.ok(Math.abs(actual - expected) <= tolerance * Math.max(1, Math.abs(expected)),
    `${actual} != ${expected} (±${tolerance})`);
}

test('empirical formula from percentages, masses, flat maps and combustion data', () => {
  const cases = [
    [{ percent: { C: 40.0, H: 6.7, O: 53.3 } }, 'CH2O'],
    [{ percent: { C: 49.48, H: 5.19, N: 28.85, O: 16.48 } }, 'C4H5N2O'],
    [{ percent: { C: 74.87, H: 25.13 } }, 'CH4'],
    [{ percent: { H: 11.19, O: 88.81 } }, 'H2O'],
    [{ masses: { C: 72.066, H: 12.096, O: 95.994 } }, 'CH2O'],
    [{ C: 40.0, H: 6.7, O: 53.3 }, 'CH2O'],
    [{ combustion: { sampleMass: 0.1, co2Mass: 0.1466, h2oMass: 0.06 } }, 'CH2O'],
  ];
  for (const [input, expected] of cases) {
    const result = engine.empiricalFormula(input);
    assert.equal(result.ok, true);
    assert.equal(result.formula, expected);
  }
});

test('molecular formula from empirical formula and molar mass', () => {
  const cases = [
    [{ empirical: 'CH2O', molarMass: 180.16 }, 'C6H12O6'],
    [{ empirical: 'C4H5N2O', molarMass: 194.19 }, 'C8H10N4O2'],
    [{ empirical: 'CH', molarMass: 26.04 }, 'C2H2'],
  ];
  for (const [input, expected] of cases) {
    assert.equal(engine.molecularFormula(input).formula, expected);
  }
  assert.equal(engine.molecularFormula('CH2O', 180.16).formula, 'C6H12O6');
});

test('hydrate formula from anhydrous and water masses', () => {
  assert.equal(
    engine.hydrateFormula({ anhydrousFormula: 'MgSO4', anhydrousMass: 0.48836, waterMass: 0.51164 }).formula,
    'MgSO4·7H2O',
  );
  assert.equal(
    engine.hydrateFormula({ anhydrousFormula: 'BaCl2', anhydrousMass: 2.086, waterMass: 0.368 }).formula,
    'BaCl2·2H2O',
  );
});

test('reaction prediction covers combustion, neutralisation, replacement and decomposition', () => {
  const methane = engine.predictProducts({ reactants: 'CH4 + O2' });
  assert.equal(methane.equation, 'CH4 + 2O2 → CO2 + 2H2O');
  assert.equal(methane.type, 'combustion');
  assert.equal(methane.noReaction, false);

  const ethanol = engine.predictProducts({ reactants: 'C2H5OH + O2' });
  assert.equal(ethanol.equation, 'C2H5OH + 3O2 → 2CO2 + 3H2O');

  const neutral = engine.predictProducts({ reactants: 'HCl + NaOH' });
  assert.equal(neutral.type, 'neutralisation');

  const acidBase = engine.predictProducts({ reactants: 'H2SO4 + NaOH' });
  assert.equal(acidBase.equation, 'H2SO4 + 2NaOH → Na2SO4 + 2H2O');

  const replacement = engine.predictProducts({ reactants: 'Zn + CuSO4' });
  assert.equal(replacement.type, 'single replacement');
  assert.equal(replacement.equation, 'Zn + CuSO4 → ZnSO4 + Cu');

  const carbonate = engine.predictProducts({ reactants: 'CaCO3', condition: 'heat' });
  assert.equal(carbonate.equation, 'CaCO3 → CaO + CO2');
  assert.equal(carbonate.type, 'decomposition');

  const chlorate = engine.predictProducts({ reactants: 'KClO3', condition: 'heat' });
  assert.equal(chlorate.equation, '2KClO3 → 2KCl + 3O2');

  const peroxide = engine.predictProducts({ reactants: 'H2O2', condition: 'heat' });
  assert.equal(peroxide.equation, '2H2O2 → 2H2O + O2');
});

test('precipitation products carry the solid label and impossible reactions are flagged', () => {
  const silver = engine.predictProducts({ reactants: 'AgNO3 + NaCl' });
  assert.equal(silver.equation, 'AgNO3 + NaCl → AgCl(s) + NaNO3');
  assert.equal(silver.type, 'double replacement');

  const barium = engine.predictProducts({ reactants: 'BaCl2 + Na2SO4' });
  assert.equal(barium.equation, 'BaCl2 + Na2SO4 → BaSO4(s) + 2NaCl');

  const copper = engine.predictProducts({ reactants: 'Cu + HCl' });
  assert.equal(copper.noReaction, true);
  assert.equal(copper.equation, null);

  const silverMetal = engine.predictProducts({ reactants: 'Ag + CuSO4' });
  assert.equal(silverMetal.noReaction, true);
});

test('net ionic equations cancel spectator ions', () => {
  const cases = [
    ['AgNO3 + NaCl -> AgCl + NaNO3', 'Ag^+ + Cl^- → AgCl(s)'],
    ['HCl + NaOH -> NaCl + H2O', 'H^+ + OH^- → H2O(l)'],
    ['Zn + CuSO4 -> ZnSO4 + Cu', 'Zn(s) + Cu^2+ → Zn^2+ + Cu(s)'],
  ];
  for (const [equation, expected] of cases) {
    const result = engine.netIonic(equation);
    assert.equal(result.ok, true);
    assert.equal(result.equation, expected);
  }
  assert.equal(engine.netIonic({ equation: 'AgNO3 + NaCl -> AgCl + NaNO3' }).equation, 'Ag^+ + Cl^- → AgCl(s)');
  const carbonate = engine.netIonic('CaCO3 -> CaO + CO2');
  assert.equal(carbonate.ionic, false);
  assert.equal(carbonate.equation, 'CaCO3(s) → CaO(s) + CO2(g)');
  assert.ok(!carbonate.equation.includes('Ca²⁺'));
});

test('oxidation states for common species and ions', () => {
  const cases = [
    ['KMnO4', 'Mn', 7],
    ['H2SO4', 'S', 6],
    ['NH4+', 'N', -3],
    ['Cr2O7^2-', 'Cr', 6],
    ['H2O2', 'O', -1],
    ['NaH', 'H', -1],
    ['OF2', 'O', 2],
    ['Fe2+', 'Fe', 2],
    ['CH4', 'C', -4],
    ['CO2', 'C', 4],
    ['Na2S2O3', 'S', 2],
    ['HClO4', 'Cl', 7],
    ['K2CrO4', 'Cr', 6],
    ['KClO3', 'Cl', 5],
    ['NO3-', 'N', 5],
    ['SO4^2-', 'S', 6],
    ['H3PO4', 'P', 5],
    ['MnO4^-', 'Mn', 7],
    ['Cr2O7^{2-}', 'Cr', 6],
    ['Na2O2', 'O', -1],
  ];
  for (const [formula, element, expected] of cases) {
    const result = engine.oxidationStates(formula);
    assert.equal(result.ok, true);
    assert.equal(result.states[element], expected);
  }
  assert.equal(engine.oxidationStates({ formula: 'KMnO4' }).states.Mn, 7);
});

test('stoichiometry reports limiting reagent, product masses and excess', () => {
  const single = engine.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { H2: 4.0 } });
  close(single.products.H2O, 35.744, 1e-3);
  assert.equal(single.limiting, 'H2');

  const singleObject = engine.stoichiometry({
    equation: '2H2 + O2 -> 2H2O',
    given: { species: 'H2', amount: 4.0, unit: 'g' },
  });
  close(singleObject.products.H2O, 35.744, 1e-3);
  const listed = engine.stoichiometry({
    equation: '2H2 + O2 -> 2H2O',
    given: [{ species: 'H2', amount: 4.0, unit: 'g' }],
  });
  close(listed.products.H2O, 35.744, 1e-3);

  const limiting = engine.stoichiometry({ equation: '2H2 + O2 -> 2H2O', given: { H2: 10.0, O2: 32.0 } });
  assert.equal(limiting.limiting, 'O2');
  close(limiting.products.H2O, 36.032, 1e-3);
  close(limiting.excess.H2, 5.968, 1e-3);

  const lime = engine.stoichiometry({ equation: 'CaCO3 -> CaO + CO2', given: { CaCO3: 100.0 } });
  close(lime.products.CaO, 56.029, 1e-3);
  close(lime.products.CO2, 43.971, 1e-3);

  const aluminium = engine.stoichiometry({ equation: '2Al + 6HCl -> 2AlCl3 + 3H2', given: { Al: 5.4, HCl: 21.9 } });
  assert.equal(aluminium.limiting, 'Al');
  close(aluminium.products.AlCl3, 26.684, 1e-3);
  close(aluminium.products.H2, 0.605, 1e-3);
  close(aluminium.excess.HCl, 0.0106, 1e-3);
});

test('percentage yield accepts an object or positional amounts', () => {
  const result = engine.percentYield({ actual: 30.0, theoretical: 36.0 });
  close(result.percent, 83.333333, 1e-6);
  close(result.value, 83.333333, 1e-6);
  close(engine.percentYield(12.5, 15.0).percent, 83.333333, 1e-6);
});

test('acid-base pH for strong, weak, buffer and titration cases', () => {
  close(engine.strongAcidPH({ C: 0.01 }).pH, 2.0, 1e-9);
  close(engine.strongBasePH({ C: 0.01 }).pH, 12.0, 1e-9);
  close(engine.weakAcidPH({ C: 0.1, Ka: 1.8e-5 }).pH, 2.875277, 1e-5);
  close(engine.weakBasePH({ C: 0.1, Kb: 1.8e-5 }).pH, 11.124723, 1e-5);
  close(engine.bufferPH({ acid: 0.1, base: 0.1, pKa: 4.7447274948966935 }).pH, 4.744884, 1e-5);
  close(engine.bufferPH({ acid: 0.2, base: 0.1, pKa: 4.7447 }).pH, 4.443904, 1e-5);
  close(engine.weakAcidPH(0.1, 1.8e-5).pH, 2.875277, 1e-5);
  close(engine.weakBasePH(0.1, 1.8e-5).pH, 11.124723, 1e-5);
  close(engine.bufferPH(0.2, 0.1, 4.7447).pH, 4.443904, 1e-5);
  close(engine.titrationStrong(0.1, 25.0, 0.1, 10.0).pH, 1.367977, 1e-5);
  close(engine.titrationStrong({ Ca: 0.1, Va: 25.0, Cb: 0.1, Vb: 10.0 }).pH, 1.367977, 1e-5);
  close(engine.titrationStrong({ Ca: 0.1, Va: 25.0, Cb: 0.1, Vb: 25.0 }).pH, 7.0, 1e-9);
  close(engine.titrationStrong({ Ca: 0.1, Va: 25.0, Cb: 0.1, Vb: 40.0 }).pH, 12.363178, 1e-5);
});

test('electrochemistry cell potential, Nernst equation and Faraday mass', () => {
  const cell = engine.eCell({ cathode: 'Cu2+/Cu', anode: 'Zn2+/Zn' });
  close(cell.value, 1.1037, 1e-4);
  close(cell.E0_cell_V, 1.1037, 1e-4);
  close(engine.eCell({ cathode: 'Ag+/Ag', anode: 'Zn2+/Zn' }).value, 1.5614, 1e-4);
  close(engine.eCell({ cathode: 'Zn2+/Zn', anode: 'Cu2+/Cu' }).value, -1.1037, 1e-4);
  close(engine.nernst({ E0: 1.1, n: 2, Q: 10.0 }).value, 1.0704203, 1e-6);
  const copper = engine.faraday({ current: 2.0, time: 1800.0, electrons: 2, molarMass: 63.546 });
  close(copper.value, 1.1854941832789745, 1e-9);
  close(copper.mass_g, 1.1854941832789745, 1e-9);
  close(engine.faraday({ current: 1.0, time: 3600.0, electrons: 1, molarMass: 107.87 }).value, 4.024777564293676, 1e-9);
});

test('thermochemistry Hess law, calorimetry, Gibbs energy and equilibrium relations', () => {
  const hess = engine.hess({
    equation: 'CH4 + 2O2 -> CO2 + 2H2O',
    formation: { CH4: -74.81, O2: 0.0, CO2: -393.51, H2O: -285.83 },
  });
  close(hess.value, -890.36, 1e-9);
  close(hess.dH_kJ, -890.36, 1e-9);
  close(engine.qCalorimetry({ mass: 100.0, c: 4.184, deltaT: 10.0 }).value, 4184.0, 1e-9);
  close(engine.gibbs({ dH: 100.0, dS: 200.0, T: 298.15 }).value, 40.37, 1e-9);
  close(engine.equilibriumFromGibbs({ dG: -50.0, T: 298.15 }).value, 574938003.485542, 1e-6);
  close(engine.gibbsFromK({ K: 100000.0, T: 298.15 }).value, -28.540047512150284, 1e-9);
  close(engine.cellPotentialFromGibbs({ dG: -212.3, n: 2 }).value, 1.100167224049972, 1e-9);
});

test('contract aliases and structured failures', () => {
  const names = [
    'empiricalFormula', 'molecularFormula', 'hydrateFormula', 'predictProducts',
    'netIonic', 'netIonicEquation', 'oxidationStates', 'stoichiometry', 'percentYield',
    'strongAcidPH', 'strongBasePH', 'weakAcidPH', 'weakBasePH', 'bufferPH', 'titrationStrong',
    'eCell', 'nernst', 'faraday', 'hess', 'qCalorimetry', 'gibbs',
    'equilibriumFromGibbs', 'gibbsFromK', 'cellPotentialFromGibbs',
  ];
  for (const name of names) assert.equal(typeof engine[name], 'function', name);
  assert.throws(() => engine.hess({ equation: 'H2 + O2 -> H2O', formation: { H2: 0.0 } }));
  assert.throws(() => engine.stoichiometry({ equation: 'H2 + O2 -> H2O' }));
  const failed = engine.predictProducts({ reactants: 'not a formula !!' });
  assert.equal(failed.ok, false);
  assert.ok(failed.error);
});
