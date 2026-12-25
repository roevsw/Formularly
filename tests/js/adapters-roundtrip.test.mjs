import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { parseCalculatorInput, tryParseCalculatorInput, normalizeCalculatorInput } from '../../app/js/core/calculator/adapters/calc-input.js';
import { fromEditorAst, toEditorAst, buildInsertion } from '../../app/js/core/calculator/adapters/calc-bridge.js';
import {
  serializeIR, canonicalize, toCanonicalText, num, sym, add, mul, div, pow, relation, solution,
} from '../../app/js/core/calculator/adapters/calc-ir.js';
import { loadRepoModules } from './helpers/repo.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const fixtures = JSON.parse(fs.readFileSync(path.resolve(here, '../fixtures/adapter-cases.json'), 'utf8'));
const repo = await loadRepoModules();
const skip = repo ? false : 'Formularly app modules are not available next to the tests';

test('shared fixtures: inputs produce the recorded IR and canonical text', () => {
  assert.ok(fixtures.inputCases.length >= 100);
  for (const c of fixtures.inputCases) {
    const ir = parseCalculatorInput(c.input, c.options || {});
    assert.equal(serializeIR(ir), JSON.stringify(sortDeep(c.ir)), `IR for ${c.name}`);
    assert.equal(toCanonicalText(ir), c.text, `canonical text for ${c.name}`);
    assert.equal(normalizeCalculatorInput(c.input, c.options || {}), c.text, `normalize for ${c.name}`);
  }
});

test('shared fixtures: error cases match code, position and message', () => {
  assert.ok(fixtures.errorCases.length >= 30);
  for (const c of fixtures.errorCases) {
    const res = tryParseCalculatorInput(c.input, c.options || {});
    assert.equal(res.ok, false, `expected failure for ${c.name}`);
    assert.equal(res.error.code, c.code, `code for ${c.name}`);
    assert.equal(res.error.position, c.position, `position for ${c.name}`);
    assert.equal(res.error.line, c.line, `line for ${c.name}`);
    assert.equal(res.error.column, c.column, `column for ${c.name}`);
    assert.equal(res.error.message, c.message, `message for ${c.name}`);
  }
});

test('shared fixtures: editor AST fixtures convert to the recorded IR', () => {
  assert.ok(fixtures.editorCases.length >= 30);
  for (const c of fixtures.editorCases) {
    const ir = fromEditorAst(c.editor);
    assert.equal(serializeIR(ir), JSON.stringify(sortDeep(c.ir)), `editor IR for ${c.name}`);
    assert.equal(toCanonicalText(ir), c.text, `editor text for ${c.name}`);
    const doc = toEditorAst(ir);
    assert.equal(serializeIR(fromEditorAst(doc)), serializeIR(ir), `editor re-render for ${c.name}`);
  }
});

test('shared fixtures: IR render cases produce the recorded editor AST', () => {
  assert.ok(fixtures.renderCases.length >= 50);
  for (const c of fixtures.renderCases) {
    const doc = toEditorAst(c.ir);
    assert.deepEqual(doc, c.editor, `render ${c.name}`);
    assert.equal(serializeIR(fromEditorAst(c.editor)), JSON.stringify(sortDeep(c.ir)), `render round-trip ${c.name}`);
  }
});

test('acceptance table: maths inputs map to the expected forms', () => {
  const checks = [
    ['2+3×4', '2 + 3 * 4'],
    ['0.1+0.2', '0.1 + 0.2'],
    ['1/3 + 1/6', '1 / 3 + 1 / 6'],
    ['sin(30)', 'sin(30)'],
    ['ln(e^2)', 'ln(e^2)'],
    ['10!', '10!'],
    ['nCr(10,3)', 'nCr(10, 3)'],
    ['(1+2i)(3−i)', '(1 + 2 * i) * (3 - i)'],
    ['√(−4)', 'sqrt(-4)'],
    ['0xFF', '255'],
    ['x²−5x+6=0', 'x^2 - 5 * x + 6 = 0'],
    ['x = 2, 3', 'x = 2, 3'],
    ['2x+y=5, x−y=1', '2 * x + y = 5, x - y = 1'],
    ['∫₀¹ x² dx', '\\int_{0}^{1} {x^2} \\, dx'],
    ['d/dx (x·sin x)', '\\frac{d}{dx} {x * sin(x)}'],
    ['\\frac{1}{3}+\\frac{1}{6}', '1 / 3 + 1 / 6'],
    ['\\sqrt{-4}', 'sqrt(-4)'],
    ['x^2-5x+6=0', 'x^2 - 5 * x + 6 = 0'],
  ];
  for (const [input, expected] of checks) {
    assert.equal(normalizeCalculatorInput(input), expected, input);
  }
  // 0.1 + 0.2 stays an exact decimal addition, never a float artifact
  const ir = parseCalculatorInput('0.1+0.2');
  assert.equal(ir.args[0].value, '0.1');
  assert.equal(ir.args[1].value, '0.2');
  assert.equal(JSON.stringify(ir).includes('30000000000000004'), false);
  // 1/3 + 1/6 remains a fraction sum
  const frac = parseCalculatorInput('1/3 + 1/6');
  assert.equal(frac.op, '+');
  assert.equal(frac.args[0].op, '/');
  assert.equal(frac.args[1].op, '/');
  // x²−5x+6=0 is an equation in x
  const quad = parseCalculatorInput('x²−5x+6=0');
  assert.equal(quad.type, 'relation');
  assert.equal(quad.op, '=');
  assert.equal(toCanonicalText(quad.right), '0');
});

test('acceptance integration: editor -> calculator -> editor', { skip }, () => {
  // \frac{1}{3}+\frac{1}{6} in the editor -> 1/2 -> insert as a real fraction
  const editorDoc = repo.latex.parseLatex('\\frac{1}{3}+\\frac{1}{6}').doc;
  const ir = fromEditorAst(editorDoc);
  assert.equal(toCanonicalText(ir), '1 / 3 + 1 / 6');
  const inserted = buildInsertion(ir, '1/2', { mode: 'result' });
  assert.equal(repo.latex.toLatex(inserted.doc), '\\frac{1}{2}');
  assert.equal(repo.A.toPlainText(inserted.doc), '(1)/(2)');
  const equation = buildInsertion(ir, '1/2', { mode: 'equation' });
  assert.equal(repo.latex.toLatex(equation.doc), '\\frac{1}{3}+\\frac{1}{6}=\\frac{1}{2}');

  // x^2-5x+6=0 pasted from the editor -> solve -> x = 2, 3 inserted back
  const quadDoc = repo.latex.parseLatex('x^2-5x+6=0').doc;
  const quadIr = fromEditorAst(quadDoc);
  const sol = buildInsertion(quadIr, 'x = 2, 3');
  assert.equal(sol.mode, 'result');
  assert.equal(repo.latex.toLatex(sol.doc), 'x=2,3');
  assert.equal(repo.A.toPlainText(sol.doc), 'x=2,3');
  assert.deepEqual(fromEditorAst(sol.doc), solution('x', [num(2), num(3)]));

  // a matrix written in the editor keeps its shape when it goes out
  const matDoc = repo.latex.parseLatex('\\begin{bmatrix}1&2\\\\3&4\\end{bmatrix}').doc;
  const matIr = fromEditorAst(matDoc);
  assert.equal(matIr.type, 'matrix');
  assert.equal(matIr.fence, 'bracket');
  const matBack = toEditorAst(matIr);
  assert.equal(matBack.children[0].props.fence, 'bracket');
  assert.equal(repo.A.toPlainText(matBack), '1, 2; 3, 4');
});

test('property: random IR survives canonical text and editor round-trips', { skip }, () => {
  let seed = 0x5eed1234;
  const rnd = () => {
    seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
    return seed / 0x7fffffff;
  };
  const pick = (arr) => arr[Math.floor(rnd() * arr.length)];
  const syms = ['x', 'y', 'z', 'a', 'b', 'n', 'theta', 'pi', 'e', 'i', 'ans'];
  const fns = ['sin', 'cos', 'tan', 'ln', 'exp', 'abs', 'sqrt', 'floor', 'ceil', 'sign', 'asin', 'log10'];
  const ops = ['+', '-', '*', '/', '^', 'mod'];
  const gen = (depth = 0) => {
    const r = rnd();
    if (depth > 3 || r < 0.3) {
      const t = rnd();
      if (t < 0.45) return { type: 'num', value: pick(['0', '1', '2', '3', '10', '0.5', '1.25', '-2', '100', '0.001']) };
      if (t < 0.8) return { type: 'sym', name: pick(syms) };
      if (t < 0.9) return { type: 'call', name: 'abs', args: [gen(depth + 1)] };
      return { type: 'root', index: rnd() < 0.3 ? { type: 'num', value: '3' } : null, radicand: gen(depth + 1) };
    }
    const k = rnd();
    if (k < 0.34) return { type: 'op', op: pick(ops), args: [gen(depth + 1), gen(depth + 1)] };
    if (k < 0.44) return { type: 'neg', arg: gen(depth + 1) };
    if (k < 0.52) return { type: 'call', name: pick(fns), args: [gen(depth + 1)] };
    if (k < 0.58) return { type: 'factorial', arg: gen(depth + 1) };
    if (k < 0.62) return { type: 'percent', arg: gen(depth + 1) };
    if (k < 0.66) return { type: 'degree', arg: gen(depth + 1) };
    if (k < 0.72) return { type: 'sub', base: { type: 'sym', name: pick(['x', 'a', 'v']) }, sub: pick([{ type: 'num', value: '1' }, { type: 'sym', name: 'i' }]) };
    if (k < 0.77) return { type: 'call', name: 'nCr', args: [gen(depth + 1), gen(depth + 1)] };
    if (k < 0.82) return { type: 'vector', items: [gen(depth + 1), gen(depth + 1)] };
    if (k < 0.88) return { type: 'matrix', fence: pick(['paren', 'bracket']), rows: [[gen(depth + 1), gen(depth + 1)], [gen(depth + 1), gen(depth + 1)]] };
    if (k < 0.93) return { type: 'relation', op: pick(['=', '<', '<=', '!=', '≈']), left: gen(depth + 1), right: gen(depth + 1) };
    if (k < 0.97) return { type: 'integral', lower: rnd() < 0.5 ? gen(depth + 1) : null, upper: rnd() < 0.5 ? gen(depth + 1) : null, variable: rnd() < 0.7 ? 'x' : null, integrand: gen(depth + 1) };
    return { type: 'solution', variable: pick(['x', 'y']), values: [gen(depth + 1), gen(depth + 1)] };
  };
  let checked = 0;
  let attempts = 0;
  while (checked < 300 && attempts < 900) {
    attempts += 1;
    let ir;
    try {
      ir = canonicalize(gen());
      serializeIR(ir);
    } catch {
      continue;
    }
    const key = serializeIR(ir);
    const text = toCanonicalText(ir);
    assert.equal(serializeIR(parseCalculatorInput(text)), key, `text round-trip: ${text}`);
    const doc = toEditorAst(ir);
    assert.equal(serializeIR(fromEditorAst(doc)), key, `editor round-trip: ${text}`);
    repo.layout.layoutMath(doc, { fontSize: 14 });
    checked += 1;
  }
  assert.equal(checked, 300);
});

function sortDeep(value) {
  if (Array.isArray(value)) return value.map(sortDeep);
  if (value && typeof value === 'object') {
    const out = {};
    for (const key of Object.keys(value).sort()) out[key] = sortDeep(value[key]);
    return out;
  }
  return value;
}
