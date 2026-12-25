import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as R from '../../app/js/core/reaction.js';
import * as engine from '../../app/js/core/chemistry-engine.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const data = JSON.parse(fs.readFileSync(path.join(here, '..', 'fixtures', 'reaction_breadth_cases.json'), 'utf8'));

function conservation(result) {
  const totals = {};
  let charge = 0;
  const terms = [
    ...result.reactants.map((f, i) => ({ f, c: result.reactant_coefficients[i], sign: -1 })),
    ...result.products.map((f, i) => ({ f, c: result.product_coefficients[i], sign: 1 })),
  ];
  for (const { f, c, sign } of terms) {
    const p = R.parseFormula(f);
    for (const [el, cnt] of Object.entries(p.elements)) totals[el] = (totals[el] || 0) + sign * c * cnt;
    charge += sign * c * p.charge;
  }
  return { totals, charge };
}

function checkReaction(entry) {
  const r = R.predictProducts(entry.input, entry.options || {});
  assert.equal(r.outcome, 'reaction', `${entry.input}: ${r.reason || r.error || ''}`);
  assert.equal(r.equation, entry.equation, entry.input);
  assert.equal(r.reaction_type, entry.reaction_type, entry.input);
  assert.equal(r.verified, true, entry.input);
  assert.ok(Array.isArray(r.products) && r.products.length > 0, entry.input);
  assert.ok(r.reaction_types.includes(entry.reaction_type), entry.input);
  assert.ok(r.latex.startsWith('\\ce{') && r.latex.endsWith('}'), entry.input);
  const { totals, charge } = conservation(r);
  assert.ok(Object.values(totals).every(v => v === 0), `${entry.input} atom balance`);
  assert.equal(charge, 0, `${entry.input} charge balance`);
  return r;
}

test('redox breadth: halates, iron(III), copper(II), hypochlorite, thiosulfate and sulfur chemistry', () => {
  for (const entry of data.redox) checkReaction(entry);
});

test('coordination breadth: ammines, amphoteric hydroxides, thiocyanate, cyanide, hexacyanoferrates and photographic fixing', () => {
  for (const entry of data.coordination) checkReaction(entry);
});

test('explicit no-reaction outcomes for silver iodide and non-amphoteric hydroxides', () => {
  for (const entry of data.no_reaction) {
    const r = R.predictProducts(entry.input, entry.options || {});
    assert.equal(r.outcome, 'no_reaction', entry.input);
    assert.equal(r.predicted, false, entry.input);
    assert.equal(r.reason_code, entry.reason_code, entry.input);
    assert.ok(r.explanation.length > 10, entry.input);
  }
});

test('cannot-predict results state a specific reason code and never invent products', () => {
  for (const entry of data.cannot_predict) {
    const r = R.predictProducts(entry.input, entry.options || {});
    assert.equal(r.outcome, 'cannot_predict', entry.input);
    assert.equal(r.predicted, false, entry.input);
    assert.deepEqual(r.products, [], entry.input);
    assert.equal(r.reason_code, entry.reason_code, entry.input);
    assert.ok(typeof r.reason === 'string' && r.reason.length > 10, entry.input);
    if (!['redox_needs_medium', 'stable_alkali_carbonate'].includes(entry.reason_code)) {
      assert.match(r.reason, /cannot be predicted/i, entry.input);
    }
    assert.equal(r.equation, null, entry.input);
  }
});

test('reaction classes are reported through the unified chemistry engine', () => {
  const redox = engine.predictProducts({ reactants: 'FeCl3 + KI' });
  assert.equal(redox.outcome, 'reaction');
  assert.equal(redox.equation, '2FeCl3 + 2KI → 2FeCl2 + 2KCl + I2');
  assert.equal(redox.type, 'redox');
  assert.equal(redox.cannotPredict, false);
  const complex = engine.predictProducts({ reactants: 'CuSO4 + NH3' });
  assert.equal(complex.outcome, 'reaction');
  assert.equal(complex.equation, 'CuSO4 + 4NH3 → [Cu(NH3)4]SO4');
  assert.equal(complex.type, 'complexation');
  const chromate = engine.predictProducts({ reactants: 'K2CrO4 + H2SO4' });
  assert.equal(chromate.equation, '2K2CrO4 + H2SO4 ⇌ K2Cr2O7 + K2SO4 + H2O');
  assert.equal(chromate.arrow, '⇌');
  const unknown = engine.predictProducts({ reactants: 'C2H4 + Br2' });
  assert.equal(unknown.outcome, 'cannot_predict');
  assert.equal(unknown.cannotPredict, true);
  assert.equal(unknown.noReaction, false);
  assert.equal(unknown.reason_code, 'organic_reaction_unsupported');
  assert.deepEqual(unknown.products, []);
  const none = engine.predictProducts({ reactants: 'AgI + NH3' });
  assert.equal(none.outcome, 'no_reaction');
  assert.equal(none.noReaction, true);
  assert.equal(none.cannotPredict, false);
});

test('array and object inputs reach the new rules', () => {
  const a = R.predictProducts(['FeCl3', 'KI']);
  assert.equal(a.equation, '2FeCl3 + 2KI → 2FeCl2 + 2KCl + I2');
  const b = R.predictProducts({ reactants: ['AgNO3', 'KCN'], conditions: { excess: true } });
  assert.equal(b.equation, 'AgNO3 + 2KCN → K[Ag(CN)2] + KNO3');
  const c = R.predictProducts('CO2 + NaOH', { excess: true });
  assert.equal(c.equation, 'CO2 + NaOH → NaHCO3');
  const d = R.predictProducts('KIO3 + KI', {});
  assert.equal(d.outcome, 'cannot_predict');
  assert.equal(d.reason_code, 'halate_needs_acidic_medium');
});

test('reaction engine version is the product version', () => {
  assert.equal(R.VERSION, '0.4.1.0');
  assert.equal(R.REACTION_ENGINE_VERSION, '0.4.1.0');
});
