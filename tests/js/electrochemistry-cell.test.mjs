import test from 'node:test';
import assert from 'node:assert/strict';
import { electrochemistry } from '../../app/js/core/chem-calculator.js';
import * as thermo from '../../app/js/core/thermo.js';
import * as engine from '../../app/js/core/chemistry-engine.js';

function close(actual, expected, tolerance = 1e-6) {
  assert.ok(Number.isFinite(actual), `expected a finite number, got ${actual}`);
  assert.ok(Math.abs(actual - expected) <= tolerance * Math.max(1, Math.abs(expected)),
    `${actual} != ${expected} (±${tolerance})`);
}

test('copper-silver cell balances electrons and half-reactions', () => {
  for (const cell of ['Cu | Cu2+ || Ag+ | Ag', 'Cu | Cu²⁺ ‖ Ag⁺ | Ag', 'Cu | Cu²⁺ ∥ Ag⁺ | Ag']) {
    const result = electrochemistry({ cell });
    assert.equal(result.anode.metal, 'Cu');
    assert.equal(result.cathode.metal, 'Ag');
    assert.equal(result.electrons, 2);
    assert.equal(result.balancedElectrons, 2);
    close(result.eCell, 0.46, 1e-12);
    assert.equal(result.spontaneous, true);
    assert.equal(result.halfReactions.oxidation, 'Cu → Cu²⁺ + 2e⁻');
    assert.equal(result.halfReactions.reduction, '2Ag⁺ + 2e⁻ → 2Ag');
    assert.equal(result.overallReaction, 'Cu + 2Ag⁺ → Cu²⁺ + 2Ag');
    assert.equal(result.halfReactions.oxidationAscii, 'Cu -> Cu2+ + 2e-');
    assert.equal(result.halfReactions.reductionAscii, '2Ag+ + 2e- -> 2Ag');
    assert.equal(result.overallReactionAscii, 'Cu + 2Ag+ -> Cu2+ + 2Ag');
    assert.equal(result.overallLatex, '\\ce{Cu + 2Ag^+ -> Cu^2+ + 2Ag}');
  }
});

test('cell balancing scales factors to the lowest common electron count', () => {
  const zincCopper = electrochemistry({ cell: 'Zn | Zn2+ || Cu2+ | Cu' });
  close(zincCopper.eCell, 1.1, 1e-12);
  assert.equal(zincCopper.halfReactions.oxidation, 'Zn → Zn²⁺ + 2e⁻');
  assert.equal(zincCopper.halfReactions.reduction, 'Cu²⁺ + 2e⁻ → Cu');
  assert.equal(zincCopper.overallReaction, 'Zn + Cu²⁺ → Zn²⁺ + Cu');

  const aluminiumCopper = electrochemistry({ cell: 'Al | Al3+ || Cu2+ | Cu' });
  assert.equal(aluminiumCopper.electrons, 6);
  assert.equal(aluminiumCopper.balancedElectrons, 6);
  close(aluminiumCopper.eCell, 2.0, 1e-12);
  assert.equal(aluminiumCopper.halfReactions.oxidation, '2Al → 2Al³⁺ + 6e⁻');
  assert.equal(aluminiumCopper.halfReactions.reduction, '3Cu²⁺ + 6e⁻ → 3Cu');
  assert.equal(aluminiumCopper.overallReaction, '2Al + 3Cu²⁺ → 2Al³⁺ + 3Cu');

  const zincSilver = electrochemistry({ cell: 'Zn | Zn²⁺ ‖ Ag⁺ | Ag' });
  close(zincSilver.eCell, 1.56, 1e-12);
  assert.equal(zincSilver.electrons, 2);
  assert.equal(zincSilver.halfReactions.reduction, '2Ag⁺ + 2e⁻ → 2Ag');
  assert.equal(zincSilver.overallReaction, 'Zn + 2Ag⁺ → Zn²⁺ + 2Ag');
});

test('Nernst quotient uses the balanced electron count', () => {
  const result = electrochemistry({ cell: 'Cu | Cu²⁺ ‖ Ag⁺ | Ag', Q: 1e-4 });
  assert.ok(result.nernst);
  assert.equal(result.nernst.Q, 1e-4);
  close(result.nernst.E25, 0.46 - (0.05916 / 2) * Math.log10(1e-4), 1e-9);
  assert.equal(result.nernst.formatted, '0.58 V');
});

test('unified engine accepts cell notation and reports balanced half-reactions', () => {
  for (const input of [{ cell: 'Cu | Cu²⁺ ‖ Ag⁺ | Ag' }, 'Cu | Cu2+ || Ag+ | Ag']) {
    const result = engine.eCell(input);
    close(result.value, 0.4577, 1e-9);
    assert.equal(result.equation, '2Ag+ + Cu(s) -> 2Ag(s) + Cu2+');
    assert.equal(result.half_reactions.oxidation, 'Cu(s) -> Cu2+ + 2e-');
    assert.equal(result.half_reactions.reduction, '2Ag+ + 2e- -> 2Ag(s)');
    assert.equal(result.oxidation_half_reaction, 'Cu(s) -> Cu2+ + 2e-');
    assert.equal(result.reduction_half_reaction, '2Ag+ + 2e- -> 2Ag(s)');
  }
  const couple = engine.eCell({ cathode: 'Ag+/Ag', anode: 'Cu2+/Cu' });
  assert.equal(couple.equation, '2Ag+ + Cu(s) -> 2Ag(s) + Cu2+');
  assert.equal(couple.n_electrons, 2);
});

test('thermo cell notation handles unicode bars and reports balanced half-reactions', () => {
  const plain = thermo.cellFromNotation('Cu | Cu2+ || Ag+ | Ag');
  const unicode = thermo.cellFromNotation('Cu | Cu²⁺ ‖ Ag⁺ | Ag');
  for (const result of [plain, unicode]) {
    assert.equal(result.n_electrons, 2);
    assert.equal(result.equation, '2Ag+ + Cu(s) -> 2Ag(s) + Cu2+');
    assert.equal(result.half_reactions.oxidation, 'Cu(s) -> Cu2+ + 2e-');
    assert.equal(result.half_reactions.reduction, '2Ag+ + 2e- -> 2Ag(s)');
    assert.ok(result.steps.some(step => step.detail.includes('2Ag+ + 2e- -> 2Ag(s)')));
    assert.ok(result.steps.some(step => step.detail.includes('Cu(s) -> Cu2+ + 2e-')));
  }
});
