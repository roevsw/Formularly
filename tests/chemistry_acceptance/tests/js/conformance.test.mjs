import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { runCase } from '../../src/adapters.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PACK = path.resolve(HERE, '../..');
const data = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'cases.json'), 'utf8'));
const cases = data.cases.filter(c => !c.languages || c.languages.includes('js'));

test('case file is well formed', () => {
  const ids = new Set();
  for (const c of data.cases) {
    assert.ok(c.id && !ids.has(c.id), `duplicate id ${c.id}`);
    ids.add(c.id);
    assert.ok(c.capability, c.id);
    assert.ok(c.expect, c.id);
  }
  assert.ok(data.cases.filter(c => c.section === 'core').length >= 25, 'core coverage');
});

for (const def of cases) {
  test(`${def.id} [${def.capability}]`, async (t) => {
    const result = await runCase(def);
    if (result.status === 'pending') {
      t.skip(`pending: ${result.detail}`);
      return;
    }
    if (result.status === 'fail') {
      assert.fail(result.detail || 'conformance comparison failed');
    }
    if (result.status === 'xfail') {
      t.diagnostic(`known fault: ${result.detail}`);
      return;
    }
    if (result.status === 'xpass') {
      t.diagnostic('previously known fault now passes; remove knownFault from the case');
      return;
    }
    assert.equal(result.status, 'pass', result.detail);
  });
}
