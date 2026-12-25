/**
 * Atomic-weight parity tests for the browser modules.
 *
 * The canonical table is data/atomic_weights.json. Every generated view and
 * every JavaScript consumer must expose the same 118 weights and names.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import * as shared from '../../app/js/core/atomic-weights-data.js';
import { ATOMIC_WEIGHTS as CALC_WEIGHTS, ELEMENT_NAMES as CALC_NAMES } from '../../app/js/core/chem-calculator.js';
import * as EMPIRICAL from '../../app/js/core/empirical.js';
import * as STOICH from '../../app/js/core/stoichiometry/index.js';
import * as SOLUTIONS from '../../app/js/core/chem_solutions.js';
import * as ELEMENTS from '../../app/js/core/elements.js';
import * as MOLAR from '../../app/js/core/chem_molar_mass.js';
import { ELEMENTS as PICKER_ELEMENTS } from '../../app/js/core/element-picker-data.js';
import { PERIODIC_TABLE_ELEMENTS } from '../../app/js/ui/periodic-table-data.js';

const canonical = JSON.parse(readFileSync(new URL('../../data/atomic_weights.json', import.meta.url), 'utf8'));
const rows = canonical.elements;

test('canonical table has 118 ordered elements and the agreed reference values', () => {
  assert.equal(rows.length, 118);
  assert.deepEqual(rows.map((row) => row.Z), Array.from({ length: 118 }, (_, index) => index + 1));
  const bySymbol = Object.fromEntries(rows.map((row) => [row.symbol, row]));
  assert.equal(bySymbol.H.weight, '1.008');
  assert.equal(bySymbol.Na.weight, '22.990');
  assert.equal(bySymbol.Zr.weight, '91.222');
  assert.equal(bySymbol.Tc.weight, '98');
  assert.equal(bySymbol.Mc.weight, '286');
  assert.equal(bySymbol.Og.weight, '295');
  assert.equal(bySymbol.Tc.radioactive, true);
  assert.equal(rows.filter((row) => !row.radioactive).length, 84);
});

test('generated browser table matches the canonical weights and names', () => {
  assert.equal(shared.ATOMIC_WEIGHT_TABLE.length, 118);
  assert.equal(Object.keys(shared.ATOMIC_WEIGHTS).length, 118);
  assert.equal(Object.isFrozen(shared.ATOMIC_WEIGHTS), true);
  for (const row of rows) {
    assert.equal(shared.ATOMIC_WEIGHTS[row.symbol], Number(row.weight), row.symbol);
    assert.equal(shared.ELEMENT_NAMES[row.symbol], row.name, row.symbol);
    assert.equal(shared.ATOMIC_NUMBERS[row.symbol], row.Z, row.symbol);
  }
  assert.deepEqual([...shared.RADIOACTIVE_ELEMENTS], rows.filter((row) => row.radioactive).map((row) => row.symbol));
  const bySymbol = Object.fromEntries(shared.ATOMIC_WEIGHT_TABLE.map((row) => [row.symbol, row]));
  for (const row of rows) {
    assert.equal(bySymbol[row.symbol].weight, row.weight, row.symbol);
    assert.equal(bySymbol[row.symbol].standard, !row.radioactive, row.symbol);
  }
});

test('every JavaScript consumer uses the shared atomic weights', () => {
  for (const row of rows) {
    const symbol = row.symbol;
    const weight = Number(row.weight);
    assert.equal(CALC_WEIGHTS[symbol], weight, `chem-calculator weight ${symbol}`);
    assert.equal(CALC_NAMES[symbol], row.name, `chem-calculator name ${symbol}`);
    assert.equal(EMPIRICAL.ATOMIC_WEIGHTS[symbol], weight, `empirical weight ${symbol}`);
    assert.equal(EMPIRICAL.ELEMENT_NAMES[symbol], row.name, `empirical name ${symbol}`);
    assert.equal(STOICH.ATOMIC_WEIGHTS[symbol], weight, `stoichiometry weight ${symbol}`);
    assert.equal(STOICH.ELEMENT_NAMES[symbol], row.name, `stoichiometry name ${symbol}`);
    assert.equal(STOICH.ATOMIC_NUMBERS[symbol], row.Z, `stoichiometry Z ${symbol}`);
    assert.equal(MOLAR.atomicWeight(symbol), weight, `molar mass weight ${symbol}`);
  }
  for (const element of SOLUTIONS.ELEMENTS) {
    const entry = rows.find((row) => row.symbol === element.symbol);
    assert.ok(entry, element.symbol);
    assert.equal(element.weight, entry.weight, `chem_solutions weight ${element.symbol}`);
    assert.equal(element.name, entry.name, `chem_solutions name ${element.symbol}`);
  }
  assert.equal(SOLUTIONS.ELEMENTS.length, 118);
  assert.equal(ELEMENTS.atomicWeight('Tc'), 98);
  assert.equal(ELEMENTS.atomicWeight('Og'), 295);
  assert.deepEqual([...EMPIRICAL.RADIOACTIVE_ELEMENTS], shared.RADIOACTIVE_ELEMENTS);
});

test('element database and periodic-table views agree with the canonical table', () => {
  assert.equal(PERIODIC_TABLE_ELEMENTS.length, 118);
  assert.equal(PICKER_ELEMENTS.length, 118);
  const periodic = Object.fromEntries(PERIODIC_TABLE_ELEMENTS.map((element) => [element.symbol, element]));
  const picker = Object.fromEntries(PICKER_ELEMENTS.map((element) => [element.symbol, element]));
  for (const row of rows) {
    const symbol = row.symbol;
    assert.equal(periodic[symbol].atomicWeightText, row.weight, `periodic table ${symbol}`);
    assert.equal(periodic[symbol].atomicWeight, Number(row.weight), `periodic table value ${symbol}`);
    assert.equal(picker[symbol].weight, Number(row.weight), `element picker ${symbol}`);
    assert.equal(picker[symbol].name, row.name, `element picker name ${symbol}`);
    const expectedText = row.radioactive ? `[${row.weight}]` : row.abridged;
    assert.equal(picker[symbol].weightText, expectedText, `element picker text ${symbol}`);
    assert.equal(picker[symbol].massNumberOnly, row.radioactive, `element picker mass number ${symbol}`);
  }
});
