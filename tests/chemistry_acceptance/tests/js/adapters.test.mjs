import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PACK = path.resolve(HERE, '../..');

process.env.FORMULARLY_CHEM_JS = path.join(PACK, 'tests', 'fixtures', 'mock_engine.js');
const { runCase, runCases, casesForLanguage } = await import('../../src/adapters.js');

const data = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'cases.json'), 'utf8'));
const jsCases = casesForLanguage(data.cases, 'js');

test('mock engine satisfies every JavaScript conformance case', async () => {
  const results = await runCases(jsCases);
  const bad = results.filter(r => !['pass', 'xpass'].includes(r.status));
  assert.deepEqual(bad, [], `unexpected case outcomes: ${JSON.stringify(bad.slice(0, 5), null, 2)}`);
  assert.ok(results.length >= 170, `only ${results.length} cases`);
  const passed = results.filter(r => r.status === 'pass').length;
  assert.ok(passed >= 150, `only ${passed} strict passes`);
});

test('a wrong expectation is reported as failure, not pass', async () => {
  const base = jsCases.find(c => c.id === 'core.molar-mass.H2O');
  const wrong = { ...base, id: 'probe.wrong-molar-mass', expect: { value: 99.999, formatted: '99.999 g/mol' } };
  const res = await runCase(wrong);
  assert.equal(res.status, 'fail');
  assert.match(res.detail, /99\.999/);
});

test('unknown capabilities are pending rather than passing', async () => {
  const res = await runCase({ id: 'probe.unknown', capability: 'doesNotExist', input: {}, expect: {} });
  assert.equal(res.status, 'pending');
  assert.match(res.detail, /no adapter/);
});

test('known-fault flag turns mismatches into xfail and matches into xpass', async () => {
  const base = jsCases.find(c => c.id === 'core.molar-mass.H2O');
  const xfailDef = { ...base, id: 'probe.xfail', knownFault: true, expect: { value: 99.999 } };
  const xfail = await runCase(xfailDef);
  assert.equal(xfail.status, 'xfail');
  assert.equal(xfail.knownFault, true);
  const xpassDef = { ...base, id: 'probe.xpass', knownFault: true };
  const xpass = await runCase(xpassDef);
  assert.equal(xpass.status, 'xpass');
  const langDef = { ...base, id: 'probe.xfail-lang', knownFaultLanguages: ['js'], expect: { value: 99.999 } };
  assert.equal((await runCase(langDef)).status, 'xfail');
  const otherLang = { ...base, id: 'probe.xfail-other-lang', knownFaultLanguages: ['py'], expect: { value: 99.999 } };
  assert.equal((await runCase(otherLang)).status, 'fail');
});
