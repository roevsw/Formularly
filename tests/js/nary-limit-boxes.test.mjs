import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));
const templates = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/templates.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { naturalLanguageToLatex } from '../../app/js/core/natural-language.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installDom } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const spec = id => templates.categories.find(c => c.id === 'nary').templates.find(t => t.id === id);
const placeholders = (doc, editing = true) =>
  layoutMath(doc, { editing, fontSize: 32 }).ops.filter(o => o.t === 'placeholder').length;
const slotStops = doc => A.editableContainers(doc).filter(c => c.kind === 'slot').map(c => c.slot);

test('the palette offers integrals without limits, with limits beside, above/below and lower only', () => {
  assert.equal(spec('int').name, 'Integral (no limits)');
  assert.equal(spec('int-def').name, 'Integral with limits');
  assert.equal(spec('int-def-abovebelow').name, 'Integral (above / below)');
  assert.equal(spec('int-lower').name, 'Integral (lower limit)');
  assert.equal(spec('int-def-abovebelow').props.limits, 'abovebelow');
  for (const id of ['sum', 'prod', 'int-def', 'iint', 'oint']) {
    assert.equal(spec(id).props.hasSub, true, id);
    assert.equal(spec(id).props.hasSup, true, id);
  }
  assert.equal(spec('int-lower').props.hasSub, true);
  assert.equal(spec('int-lower').props.hasSup, undefined);
  assert.equal(spec('int').props.hasSub, undefined);
});

test('an inserted integral with limits shows boxes for the body and both limits while editing', () => {
  const doc = A.createMath([A.createTemplateFromSpec(spec('int-def'))]);
  assert.equal(placeholders(doc), 3);
  assert.deepEqual(slotStops(doc), [0, 1, 2]);
  // Finished output is unchanged: empty slots draw nothing.
  assert.equal(placeholders(doc, false), 0);
});

test('lower-limit and no-limit integrals offer only the boxes they have', () => {
  const lower = A.createMath([A.createTemplateFromSpec(spec('int-lower'))]);
  assert.equal(placeholders(lower), 2);
  assert.deepEqual(slotStops(lower), [0, 1]);
  const none = A.createMath([A.createTemplateFromSpec(spec('int'))]);
  assert.equal(placeholders(none), 1);
  assert.deepEqual(slotStops(none), [0]);
});

test('palette pictures of integrals show their limits as a and b', () => {
  const pic = A.createTemplateFromSpec(spec('int-def'), {}, true);
  assert.equal(toLatex(A.createMath([pic])).replace(/\s+/g, ''), '\\int_{a}^{b}f(x)\\,dx');
  const lowerPic = A.createTemplateFromSpec(spec('int-lower'), {}, true);
  assert.equal(lowerPic.slots[2].length, 0);
  const plainPic = A.createTemplateFromSpec(spec('int'), {}, true);
  assert.equal(plainPic.slots[1].length + plainPic.slots[2].length, 0);
});

test('a typed integral fills body, lower and upper limit with Tab', () => {
  installDom();
  const editor = new WysiwygEditor(globalThis.document.createElement('div'), { baseFontSize: 32 });
  editor.insertTemplate(spec('int-def'));
  editor.insertText('x');
  assert.equal(editor.moveTab(1), true);
  editor.insertText('0');
  assert.equal(editor.moveTab(1), true);
  editor.insertText('1');
  assert.equal(toLatex(editor.doc).replace(/\s+/g, ''), '\\int_{0}^{1}x');
});

test('deleting the last character of a limit keeps its box and the cursor in it', () => {
  installDom();
  const editor = new WysiwygEditor(globalThis.document.createElement('div'), { baseFontSize: 32 });
  editor.setLatex('\\int_{0}^{1} x\\,dx', { silent: true });
  editor.cursor = { steps: [{ nodeIndex: 0, slot: 1 }], offset: 1 };
  editor.deleteBackward();
  assert.deepEqual(editor.cursor, { steps: [{ nodeIndex: 0, slot: 1 }], offset: 0 });
  assert.ok(slotStops(editor.doc).includes(1));
  assert.equal(placeholders(editor.doc), 1);
});

test('integrals typed as LaTeX without limits gain no limit boxes', () => {
  const doc = parseLatex('\\int x\\,dx').doc;
  assert.equal(placeholders(doc), 0);
  assert.deepEqual(slotStops(doc), [0]);
});

test('a power spoken after an exponent belongs to the exponent', () => {
  const cases = {
    'e to the minus x squared': 'e^{-x^2}',
    'e to the x squared': 'e^{x^2}',
    'e to the minus x cubed': 'e^{-x^3}',
    'e to the minus x': 'e^{-x}',
    'x squared plus y squared': 'x^2 + y^2',
    'integral of e to the minus x squared from minus infinity to infinity': '\\int_{- \\infty}^{\\infty} e^{-x^2}\\, dx',
  };
  for (const [phrase, latex] of Object.entries(cases)) {
    assert.equal(naturalLanguageToLatex(phrase).latex, latex, phrase);
  }
});
