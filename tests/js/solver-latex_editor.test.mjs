import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { solve, solveSystem } from '../../app/js/core/solver/index.js';
import { toLatex, toPlain, equationToLatex, solutionsToLatex, matrixToLatex } from '../../app/js/core/solver/latex.js';
import { parseExpression, parseEquation } from '../../app/js/core/solver/parser.js';

test('LaTeX serialization of expressions', () => {
  assert.equal(toLatex(parseExpression('1/2')), '\\frac{1}{2}');
  assert.equal(toLatex(parseExpression('-3/4')), '-\\frac{3}{4}');
  assert.equal(toLatex(parseExpression('x^2 - 5x + 6')), 'x^{2} - 5x + 6');
  assert.equal(toLatex(parseExpression('sqrt(17)')), '\\sqrt{17}');
  assert.equal(toLatex(parseExpression('\\sqrt[3]{x}')), '\\sqrt[3]{x}');
  assert.equal(toLatex(parseExpression('x^(1/2)')), '\\sqrt{x}');
  assert.equal(toLatex(parseExpression('|x - 2|')), '\\left|x - 2\\right|');
  assert.equal(toLatex(parseExpression('x!')), 'x!');
  assert.equal(toLatex(parseExpression('50%')), '50\\%');
  assert.equal(toLatex(parseExpression('30°')), '30^{\\circ}');
  assert.equal(toLatex(parseExpression('x^2 + 1')), 'x^{2} + 1');
  assert.equal(toLatex(parseExpression('1 + 2i')), '1 + 2i');
  assert.equal(equationToLatex(parseEquation('x^2 = 4')), 'x^{2} = 4');
  assert.equal(solutionsToLatex('x', [parseExpression('2'), parseExpression('3')]), 'x = 2, x = 3');
  assert.equal(matrixToLatex([[1, 2], [3, 4]]), '\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}');
});

test('plain text serialization', () => {
  assert.equal(toPlain(parseExpression('1/2')), '1/2');
  assert.equal(toPlain(parseExpression('x^2 - 5x + 6')), 'x^2 - 5x + 6');
  assert.equal(toPlain(parseExpression('(x - 1)(x - 2)')), '(x - 1)*(x - 2)');
  assert.equal(toPlain(parseExpression('sqrt(2)')), 'sqrt(2)');
  assert.equal(toPlain(parseExpression('2x')), '2x');
  assert.equal(toPlain(parseExpression('-1/2')), '-1/2');
});

const editorLatexPath = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../app/js/core/latex.js');
const editorAvailable = fs.existsSync(editorLatexPath);

test('generated LaTeX parses in the Formularly editor', async (t) => {
  if (!editorAvailable) {
    t.skip('Formularly editor LaTeX parser is not present at the expected relative path');
    return;
  }
  const editor = await import(pathToFileURL(editorLatexPath).href);
  const inputs = [
    'x^2-5x+6=0', 'x^2+1=0', 'x^2-2=0', 'x^2+2x+5=0', 'x^2+3x+5=0', 'x^3-6x^2+11x-6=0',
    'x^4+4=0', 'x^4+2x^2+1=0', 'x^6-1=0', '1/(x-1)=2', '(x^2-1)/(x-1)=2', 'sqrt(2x+3)=x',
    'sqrt(x+3)=x-1', '|x-2|=3', '2^x=8', 'x^3-x-2=0', 'x^5-x-1=0', 'x^2=x^2', 'x^2=x^2+1',
  ];
  const results = inputs.map((i) => solve(i));
  results.push(solveSystem('2x+y=5, x-y=1'));
  results.push(solveSystem('x+y=3'));
  results.push(solveSystem('x^2+y^2=25, x-y=1'));
  results.push(solveSystem('x+y=2, x+y=3'));
  results.push(solveSystem('x+y+z=6, x-y=1'));

  let checked = 0;
  for (const r of results) {
    if (!r.ok) continue;
    const strings = [r.latex, r.equation_latex, ...r.steps.map((s) => s.latex)].filter((s) => s && s.trim());
    for (const tex of strings) {
      checked += 1;
      const parsed = editor.parseLatex(tex);
      const round = editor.toLatex(parsed.doc);
      assert.ok(round.length > 0, `editor produced empty output for ${tex}`);
    }
  }
  assert.ok(checked > 60, `expected many LaTeX fragments, checked ${checked}`);
});

test('solution LaTeX keeps fractions and commas as maths', async (t) => {
  if (!editorAvailable) {
    t.skip('Formularly editor LaTeX parser is not present at the expected relative path');
    return;
  }
  const editor = await import(pathToFileURL(editorLatexPath).href);
  const r = solve('x^2-5x+6=0');
  const parsed = editor.parseLatex(r.latex);
  const html = editor.toLatex(parsed.doc);
  assert.equal(html.replace(/\s+/g, ''), 'x=2,x=3');
  const frac = editor.toLatex(editor.parseLatex('x = \\frac{1}{2}').doc);
  assert.equal(frac.replace(/\s+/g, ''), 'x=\\frac{1}{2}');
});
