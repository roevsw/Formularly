import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

import { UnitError, checkUnits, checkUnitsTool } from '../../app/js/core/units.js';

const fixtureUrl = new URL('../fixtures/unit-check-cases.json', import.meta.url);
const cases = JSON.parse(fs.readFileSync(fixtureUrl, 'utf8'));

test('dimensional consistency cases match the shared fixture', () => {
  for (const item of cases) {
    const result = checkUnits(item.equation);
    assert.equal(result.ok, true, item.equation);
    for (const key of ['has_units', 'consistent', 'verdict', 'verified']) {
      assert.deepEqual(result[key], item[key], `${item.equation}: ${key}`);
    }
    assert.deepEqual(result.units, item.units, item.equation);
    if (item.diagnostic_code) {
      assert.ok(result.diagnostics.some(diag => diag.code === item.diagnostic_code), item.equation);
    }
    assert.ok(result.summary, item.equation);
    assert.ok(Array.isArray(result.steps), item.equation);
  }
});

test('relations expose both sides, dimensions and value checks', () => {
  const result = checkUnits('10 m / 2 s = 5 m/s');
  assert.equal(result.relations.length, 1);
  const relation = result.relations[0];
  assert.equal(relation.consistent, true);
  assert.equal(relation.value_ok, true);
  assert.equal(relation.left_label, 'length · time^-1');
  assert.equal(relation.right_label, 'length · time^-1');
  assert.equal(relation.left, '10 m / 2 s');
  assert.equal(relation.right, '5 m/s');
});

test('malformed equations and missing input raise UnitError', () => {
  assert.throws(() => checkUnits('5 m + = 2 m'), (error) => error instanceof UnitError && error.code === 'CHECK_SYNTAX');
  assert.throws(() => checkUnits(''), (error) => error instanceof UnitError && error.code === 'QUANTITY_SYNTAX');
  assert.throws(() => checkUnitsTool({}), UnitError);
  const result = checkUnitsTool({ latex: '1 m = 100 cm' });
  assert.equal(result.tool, 'check_units');
  assert.equal(result.verdict, 'true');
});
