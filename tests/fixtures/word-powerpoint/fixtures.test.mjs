/**
 * Node test entry point for the Word/PowerPoint fixtures.
 *
 * Run with:
 *   node --test tests/fixtures/word-powerpoint/fixtures.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  validateDocxSection, validatePptxSection, validateEqeSection, validateLinksSection, EXPECTED,
} from './validate.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));

function report(result) {
  if (!result.ok) {
    throw new Error(`${result.failed} of ${result.checks} checks failed:\n` + result.failures.slice(0, 20).join('\n'));
  }
}

test('own-equations.docx structure and OLE anchors', () => {
  const result = validateDocxSection(HERE);
  report(result);
  assert.equal(result.equations, EXPECTED.docx.length);
});

test('own-equations.pptx slides, OLE frames and tags', () => {
  const result = validatePptxSection(HERE);
  report(result);
  assert.equal(result.equations, EXPECTED.pptx.length);
});

test('.eqe files match the JavaScript parser output', async () => {
  const result = await validateEqeSection(HERE);
  report(result);
  assert.equal(result.files, EXPECTED.eqe.length);
});

test('formularly:// link examples', () => {
  const result = validateLinksSection(HERE);
  report(result);
  assert.equal(result.cases, EXPECTED.links);
});

test('make-links.mjs expands every case to a formularly:// address', () => {
  const out = execFileSync(process.execPath, [join(HERE, 'make-links.mjs'), '--json'], { encoding: 'utf8' });
  const data = JSON.parse(out);
  assert.equal(data.cases.length, EXPECTED.links);
  for (const c of data.cases) {
    assert.ok(c.url.startsWith('formularly://') || c.url.startsWith('https://'), c.name);
    assert.ok(!c.url.includes('{'), c.name);
  }
  const single = execFileSync(process.execPath, [join(HERE, 'make-links.mjs'), '--name', 'edit-panel-word'], { encoding: 'utf8' }).trim();
  assert.ok(single.startsWith('formularly://edit?file='));
});
