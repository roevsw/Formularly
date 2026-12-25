import test from 'node:test';
import assert from 'node:assert/strict';
import {
  simplify,
  factor,
  partialFractions,
  differentiate,
  toLatex,
  parse,
} from '../../app/js/core/cas/index.js';

const latexModuleUrl = new URL('../../app/js/core/latex.js', import.meta.url);

async function loadFormularlyLatex(t) {
  try {
    return await import(latexModuleUrl.href);
  } catch {
    t.skip('Formularly app modules are not present next to this package');
    return null;
  }
}

test('Formularly LaTeX parser accepts our serialized output', async (t) => {
  const mod = await loadFormularlyLatex(t);
  if (!mod) return;
  const expressions = [
    simplify('(x^2-1)/(x-1)'),
    simplify('(x^2-5x+6)/(x-3)'),
    simplify('1/(x^2-1)'),
    simplify('1/(x^2-1) + 1/(x+1)'),
    simplify('sqrt(8)'),
    simplify('sin(pi/6)'),
    simplify('(x^2-y^2)/(x-y)'),
    simplify('2*pi/3'),
    simplify('abs(x-1)'),
    simplify('theta + alpha'),
    simplify('x_1 + 1'),
    simplify('(1+2i)*(3-i)'),
    simplify('nCr(10,3)'),
    simplify('floor(3/2)'),
    simplify('sqrt(-4)'),
    simplify('sin(x)^2 + cos(x)^2'),
    simplify('(x+1)^2 - x^2 - 2x'),
    simplify('x^(2/3)'),
    simplify('1/(2*(x-1))'),
    simplify('log(x, 10)'),
    simplify('exp(2*x)'),
    simplify('x^(-1/2)'),
    simplify('(x+1)*(x-1)*(x+2)'),
    simplify('factorial(x+1)'),
    factor('x^2-5x+6'),
    factor('x^4+4'),
    factor('x^2-y^2'),
    partialFractions('1/(x^2-1)'),
    partialFractions('x^2/(x^2+1)'),
    partialFractions('(3x+2)/(x^2-1)'),
    differentiate('x*sin(x)'),
    differentiate('sin(x^2)'),
    differentiate('ln(x^2)'),
    differentiate('x^x'),
  ];
  for (const expr of expressions) {
    const latex = toLatex(expr);
    const result = mod.parseLatex(latex);
    assert.ok(result && result.doc, `parseLatex returned no document for ${latex}`);
    assert.equal(result.doc.type, 'math');
    assert.ok(result.doc.children.length > 0, `empty AST for ${latex}`);
    assert.deepEqual(result.warnings, [], `warnings for ${latex}: ${JSON.stringify(result.warnings)}`);
  }
});

test('direct LaTeX input from the editor parses with our parser', async (t) => {
  const mod = await loadFormularlyLatex(t);
  if (!mod) return;
  const samples = [
    '\\frac{1}{3}+\\frac{1}{6}',
    'x^2-5x+6=0',
    '\\sqrt{2}',
    '\\sin(x)^2+\\cos(x)^2',
    '\\left(x+1\\right)^2',
    '\\frac{d}{dx}',
  ];
  // Only the expression subset is our contract; check the ones we support.
  for (const src of samples.slice(0, 5)) {
    const parsedByFormularly = mod.parseLatex(src);
    assert.ok(parsedByFormularly.doc.children.length > 0);
  }
  assert.equal(simplify('\\frac{1}{3}+\\frac{1}{6}').value.toString(), '1/2');
  assert.equal(simplify('\\sqrt{2}').type, 'pow');
  assert.equal(simplify('\\sin(x)^2+\\cos(x)^2').value.toString(), '1');
  assert.equal(simplify('\\left(x+1\\right)^2 - x^2 - 2x').value.toString(), '1');
  assert.equal(parse('\\frac{1}{3}+\\frac{1}{6}').type, 'num');
});
