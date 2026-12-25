import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { equationTitle, safeFilename, downloadName } from '../../app/js/core/download-name.js';

test('download names use the equation title and a plain default when there is none', () => {
  assert.equal(equationTitle('Quadratic formula'), 'Quadratic formula');
  assert.equal(equationTitle('  Basel problem  '), 'Basel problem');
  assert.equal(equationTitle(''), 'Equation');
  assert.equal(equationTitle('   '), 'Equation');
  assert.equal(equationTitle(null), 'Equation');
  // Raw LaTeX source is not a title.
  assert.equal(equationTitle(String.raw`-\int_{-\infty }^{\infty } e^{-x^{2}}\,dx=\sqrt{\pi }`), 'Equation');
  assert.equal(equationTitle('x^2 + 1'), 'Equation');
  assert.equal(safeFilename('Quadratic formula', 'docx'), 'Quadratic formula.docx');
  assert.equal(safeFilename('a/b:c', 'png'), 'a-b-c.png');
  assert.equal(safeFilename('', 'svg'), 'equation.svg');
  assert.equal(downloadName('Quadratic formula', 'docx'), 'Quadratic formula.docx');
  assert.equal(downloadName('', 'png'), 'Equation.png');
  assert.equal(downloadName(String.raw`\frac{a}{b}`, 'png'), 'Equation.png');
});


test('Word and PowerPoint download wording describes Formularly objects and Protected View', () => {
  const app = fs.readFileSync(new URL('../../app/js/app.js', import.meta.url), 'utf8');
  assert.ok(!/Building \$\{kind\.toUpperCase\(\)\} with editable OMML/.test(app));
  assert.match(app, /Formularly's own equation object/);
  assert.match(app, /Protected View/);
  assert.match(app, /Enable Editing/);
});


test('copy action uses the native equation-object clipboard bridge and exposes per-equation copy', () => {
  const app = fs.readFileSync(new URL('../../app/js/app.js', import.meta.url), 'utf8');
  const html = fs.readFileSync(new URL('../../app/index.html', import.meta.url), 'utf8');
  assert.match(app, /\/api\/clipboard\/copy/);
  assert.match(app, /copyEquationForPaste/);
  assert.match(app, /onCopy: info => queueNativeClipboardCopy\(info\)/);
  assert.match(app, /data-copy-history/);
  assert.match(app, /data-copy-eq/);
  assert.match(html, /id="qa-copy-equation"/);
  assert.match(html, /Paste into Word or PowerPoint/);
});
