import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fromEditorAst, toEditorAst, toEditorNodes, resultToEditorAst, buildInsertion, coerceToIR,
} from '../../app/js/core/calculator/adapters/calc-bridge.js';
import { parseCalculatorInput } from '../../app/js/core/calculator/adapters/calc-input.js';
import {
  serializeIR, toCanonicalText, num, sym, add, sub, mul, div, pow, call, root, matrix, solution,
  relation, integral, sum, derivative, chem, degree, factorial, subscript,
} from '../../app/js/core/calculator/adapters/calc-ir.js';
import { CalcAdapterError } from '../../app/js/core/calculator/adapters/calc-errors.js';
import { loadRepoModules } from './helpers/repo.mjs';

const repo = await loadRepoModules();
const skip = repo ? false : 'Formularly app modules are not available next to the tests';

function charDoc(text) {
  const nodes = [...text].map((c) => (c === ' ' ? { type: 'space', width: 'thin' } : { type: 'char', value: c, role: undefined }));
  for (const n of nodes) if (n.type === 'char' && n.role === undefined) delete n.role;
  return { version: 1, type: 'math', style: 'display', children: nodes };
}

function editorFromLatex(latex) {
  return repo.latex.parseLatex(latex).doc;
}

test('editor AST from latex: common expressions round-trip through IR', { skip }, () => {
  const samples = [
    '\\frac{1}{3}+\\frac{1}{6}',
    'x^2-5x+6=0',
    '\\sin(30^\\circ)',
    '\\sqrt[3]{x}',
    '\\sqrt{2}',
    '\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}',
    '\\begin{bmatrix}1&2\\\\3&4\\end{bmatrix}',
    '\\begin{vmatrix}a&b\\\\c&d\\end{vmatrix}',
    '\\begin{Vmatrix}a&b\\\\c&d\\end{Vmatrix}',
    '\\begin{Bmatrix}1&0\\\\0&1\\end{Bmatrix}',
    '\\begin{cases} x & x \\ge 0 \\\\ -x & x < 0 \\end{cases}',
    '\\begin{aligned} x &= 1 \\\\ y &= 2 \\end{aligned}',
    '\\int_0^1 x^2 \\, dx',
    '\\sum_{k=1}^{n} k^2',
    '\\prod_{k=1}^{n} k',
    '\\lim_{x \\to 0} \\frac{\\sin x}{x}',
    '\\lim_{h \\to 0} \\frac{(x+h)^2 - x^2}{h}',
    '\\frac{d}{dx}\\left(x\\sin x\\right)',
    '\\frac{d^2}{dx^2}\\left(x^3\\right)',
    '\\frac{\\partial f}{\\partial x}',
    '\\ce{2H2 + O2 -> 2H2O}',
    'x = 2, 3',
    '\\left|x\\right|+1',
    'nCr(10,3)',
    '(1+2i)(3-i)',
    '\\sqrt{-4}',
    'x_i^2',
    'a_{i,j}',
    '\\sin^{-1}(x)',
    '\\sin^2(x)+\\cos^2(x)=1',
    '2x + 3 = 7',
    '\\left\\langle 1, 2, 3 \\right\\rangle',
    '30^{\\circ}',
    '10!',
    '\\log_{10}(100)',
    '\\binom{5}{2}',
    '\\vec{v}',
    '\\overline{0.3}',
    '\\left(1+\\frac{1}{n}\\right)^n',
    '\\tan^2\\theta + 1 = \\sec^2\\theta',
  ];
  for (const sample of samples) {
    const doc = editorFromLatex(sample);
    const ir = fromEditorAst(doc);
    const doc2 = toEditorAst(ir);
    const ir2 = fromEditorAst(doc2);
    assert.equal(serializeIR(ir2), serializeIR(ir), `editor round-trip ${sample}`);
    assert.equal(toCanonicalText(ir2), toCanonicalText(ir));
    const tokens = parseCalculatorInput(toCanonicalText(ir));
    assert.equal(serializeIR(tokens), serializeIR(ir), `text round-trip ${sample}`);
    // layout must accept the produced document
    repo.layout.layoutMath(doc2, { fontSize: 16 });
  }
});

test('editor document shape matches ast.js conventions', { skip }, () => {
  const fracDoc = toEditorAst(div(num(1), num(3)));
  assert.equal(fracDoc.type, 'math');
  assert.equal(fracDoc.version, 1);
  const frac = fracDoc.children[0];
  assert.equal(frac.type, 'template');
  assert.equal(frac.template, 'frac');
  assert.equal(frac.slots.length, 2);
  assert.equal(frac.slots[0][0].value, '1');
  assert.equal(frac.slots[1][0].value, '3');
  // 1/3 + 1/6 keeps fractions as fractions (no slash characters)
  const sumDoc = toEditorAst(parseCalculatorInput('1/3 + 1/6'));
  assert.equal(sumDoc.children.filter((n) => n.type === 'template' && n.template === 'frac').length, 2);
  // roots keep their index slot
  const rootDoc = toEditorAst(root(sym('x'), num(3)));
  assert.equal(rootDoc.children[0].template, 'root');
  assert.equal(rootDoc.children[0].props.index, true);
  assert.equal(rootDoc.children[0].slots[1][0].value, '3');
  // scripts keep subscript and superscript together
  const scriptDoc = toEditorAst(parseCalculatorInput('x_i^2'));
  const script = scriptDoc.children[0];
  assert.equal(script.template, 'scripts');
  assert.equal(script.slots[0][0].value, 'x');
  assert.equal(script.slots[1][0].value, 'i');
  assert.equal(script.slots[2][0].value, '2');
  // solutions render as maths: x = 2, 3
  const solDoc = toEditorAst(solution('x', [num(2), num(3)]));
  assert.equal(repo.A.toPlainText(solDoc), 'x=2,3');
  // matrices keep their fence
  const matDoc = toEditorAst(matrix([[num(1), num(2)], [num(3), num(4)]], 'bracket'));
  assert.equal(matDoc.children[0].type, 'matrix');
  assert.equal(matDoc.children[0].props.fence, 'bracket');
  // chemistry uses the editor's chem template
  const chemDoc = toEditorAst(chem('2H2 + O2 -> 2H2O'));
  assert.equal(chemDoc.children[0].template, 'chem-equation');
  assert.equal(chemDoc.children[0].props.source, '2H2 + O2 -> 2H2O');
});

test('fractions, roots, scripts, matrices and solutions survive latex serialisation', { skip }, () => {
  const samples = [
    '\\frac{1}{3}+\\frac{1}{6}',
    'x^2-5x+6=0',
    '\\sqrt[3]{x}',
    '\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}',
    '\\begin{bmatrix}1&2\\\\3&4\\end{bmatrix}',
    'x_i^2',
    'x = 2, 3',
    '\\int_0^1 x^2 \\, dx',
    '\\sum_{k=1}^{n} k^2',
    '\\lim_{x \\to 0} \\frac{\\sin x}{x}',
    '\\frac{d}{dx}\\left(x\\sin x\\right)',
    '\\ce{2H2 + O2 -> 2H2O}',
    '\\sqrt{-4}',
    '10!',
    '\\sin(30^\\circ)',
    '\\frac{\\partial f}{\\partial x}',
  ];
  for (const sample of samples) {
    const ir = fromEditorAst(editorFromLatex(sample));
    const latex = repo.latex.toLatex(toEditorAst(ir));
    const ir2 = fromEditorAst(editorFromLatex(latex));
    assert.equal(serializeIR(ir2), serializeIR(ir), `latex round-trip ${sample} -> ${latex}`);
  }
});

test('plain character documents convert to IR', () => {
  assert.deepEqual(fromEditorAst(charDoc('1/3+1/6')), add(div(num(1), num(3)), div(num(1), num(6))));
  assert.deepEqual(fromEditorAst(charDoc('x=2,3')), solution('x', [num(2), num(3)]));
  assert.deepEqual(fromEditorAst(charDoc('0xFF')), num(255));
  assert.deepEqual(fromEditorAst(charDoc('2π')), mul(num(2), sym('pi')));
  assert.deepEqual(fromEditorAst(charDoc('sin(30)')), call('sin', [num(30)]));
  assert.deepEqual(fromEditorAst(charDoc('x^2-5x+6=0')), relation('=', add(sub(pow(sym('x'), num(2)), mul(num(5), sym('x'))), num(6)), num(0)));
  assert.deepEqual(fromEditorAst(charDoc('d/dx x^2')), derivative(pow(sym('x'), num(2)), { variable: 'x' }));
  assert.deepEqual(fromEditorAst(charDoc('y=2x+1')), relation('=', sym('y'), add(mul(num(2), sym('x')), num(1))));
  assert.deepEqual(fromEditorAst(charDoc('50%')), { type: 'percent', arg: num(50) });
  // multi-letter variables can be declared
  assert.deepEqual(fromEditorAst(charDoc('total+1'), { variables: ['total'] }), add(sym('total'), num(1)));
  assert.deepEqual(fromEditorAst(charDoc('ab')), mul(sym('a'), sym('b')));
});

test('solution rendering options: x = 2, 3 and x = 2, x = 3', { skip }, () => {
  const sol = solution('x', [num(2), num(3)]);
  const plain = toEditorAst(sol);
  assert.equal(repo.A.toPlainText(plain), 'x=2,3');
  assert.deepEqual(fromEditorAst(plain), sol);
  const repeated = toEditorAst(sol, { repeatVariable: true });
  assert.equal(repo.A.toPlainText(repeated), 'x=2,x=3');
  assert.deepEqual(fromEditorAst(repeated), sol);
  assert.equal(repo.latex.toLatex(plain), 'x=2,3');
  // negative and fractional solution values
  const sol2 = solution('x', [num(-1), div(num(1), num(2))]);
  const doc = toEditorAst(sol2);
  assert.deepEqual(fromEditorAst(doc), sol2);
  const sol3 = solution('theta', [degree(num(30)), degree(num(150))]);
  assert.deepEqual(fromEditorAst(toEditorAst(sol3)), sol3);
});

test('editor AST conversion errors are descriptive', { skip }, () => {
  assert.throws(() => fromEditorAst({ version: 1, type: 'math', children: [] }), (err) => err instanceof CalcAdapterError && err.code === 'empty_input');
  assert.throws(() => fromEditorAst('1+2'), (err) => err.code === 'invalid_editor_ast');
  assert.throws(() => fromEditorAst(null), (err) => err.code === 'invalid_editor_ast');
  const unknownTemplate = { type: 'math', children: [{ type: 'template', template: 'mystery', slots: [[]], props: {} }] };
  assert.throws(() => fromEditorAst(unknownTemplate), (err) => err.code === 'unsupported_node' && /mystery/.test(err.message));
  const chemStruct = { type: 'math', children: [{ type: 'chem-structure', props: { smiles: 'CCO' } }] };
  assert.throws(() => fromEditorAst(chemStruct), (err) => err.code === 'unsupported_node');
  const bad = { type: 'math', children: [{ type: 'char', value: '±' }] };
  assert.throws(() => fromEditorAst(bad), (err) => err.code === 'unexpected_character');
  const ellipsis = { type: 'math', children: [{ type: 'char', value: 'x' }, { type: 'char', value: '⋯' }, { type: 'char', value: 'y' }] };
  assert.throws(() => fromEditorAst(ellipsis), (err) => err.code === 'unsupported_token');
  const emptyCell = { type: 'matrix', rows: [{ cells: [[{ type: 'char', value: '1' }], []] }], props: { fence: 'paren' } };
  assert.throws(() => fromEditorAst({ type: 'math', children: [emptyCell] }), (err) => err.code === 'empty_input');
  const malformed = { type: 'math', children: ['2', '+'].map((v) => ({ type: 'char', value: v })) };
  assert.throws(() => fromEditorAst(malformed), (err) => err.code === 'unexpected_end');
});

test('toEditorAst rejects invalid IR', () => {
  assert.throws(() => toEditorAst({ type: 'nope' }), (err) => err.code === 'invalid_ir');
  assert.throws(() => toEditorNodes({ type: 'op', op: '+', args: [num(1)] }), (err) => err.code === 'invalid_ir');
});

test('coerceToIR and resultToEditorAst accept IR, text, LaTeX, numbers and wrappers', () => {
  assert.deepEqual(coerceToIR('1/2'), div(num(1), num(2)));
  assert.deepEqual(coerceToIR('\\frac{1}{4}'), div(num(1), num(4)));
  assert.deepEqual(coerceToIR(14), num(14));
  assert.deepEqual(coerceToIR(0.5), num('0.5'));
  assert.deepEqual(coerceToIR([1, 2, 3]), { type: 'list', items: [num(1), num(2), num(3)] });
  assert.deepEqual(coerceToIR({ ir: solution('x', [num(2), num(3)]) }), solution('x', [num(2), num(3)]));
  assert.deepEqual(coerceToIR({ exact: '1/2' }), div(num(1), num(2)));
  assert.deepEqual(coerceToIR({ latex: '\\sqrt{2}' }), root(num(2)));
  assert.deepEqual(coerceToIR({ value: 'x = 2, 3' }), solution('x', [num(2), num(3)]));
  assert.throws(() => coerceToIR(null), (err) => err.code === 'invalid_result');
  assert.throws(() => coerceToIR({ nothing: true }), (err) => err.code === 'invalid_result');
  const doc = resultToEditorAst({ latex: '\\frac{9}{2}' });
  assert.deepEqual(fromEditorAst(doc), div(num(9), num(2)));
});

test('buildInsertion covers expression, result and equation modes', { skip }, () => {
  const eq = buildInsertion('1/3+1/6', '1/2', { mode: 'equation' });
  assert.equal(eq.mode, 'equation');
  assert.equal(repo.latex.toLatex(eq.doc), '\\frac{1}{3}+\\frac{1}{6}=\\frac{1}{2}');
  assert.deepEqual(fromEditorAst(eq.doc), eq.ir);
  assert.equal(repo.A.toPlainText(eq.doc), '(1)/(3)+(1)/(6)=(1)/(2)');

  const autoSolution = buildInsertion('x^2-5x+6=0', 'x = 2, 3');
  assert.equal(autoSolution.mode, 'result');
  assert.deepEqual(autoSolution.ir, solution('x', [num(2), num(3)]));
  assert.equal(repo.A.toPlainText(autoSolution.doc), 'x=2,3');
  assert.deepEqual(fromEditorAst(autoSolution.doc), autoSolution.ir);

  const autoSolutionIr = buildInsertion('x^2-5x+6=0', solution('x', [num(2), num(3)]));
  assert.equal(autoSolutionIr.mode, 'result');
  assert.deepEqual(autoSolutionIr.ir, solution('x', [num(2), num(3)]));

  const autoExpr = buildInsertion('2+3*4', '14');
  assert.equal(autoExpr.mode, 'equation');
  assert.deepEqual(autoExpr.ir, relation('=', add(num(2), mul(num(3), num(4))), num(14)));
  assert.equal(repo.latex.toLatex(autoExpr.doc), '2+3\\times 4=14');

  const resultOnly = buildInsertion('1/3+1/6', '1/2', { mode: 'result' });
  assert.deepEqual(resultOnly.ir, div(num(1), num(2)));
  assert.equal(repo.latex.toLatex(resultOnly.doc), '\\frac{1}{2}');

  const exprOnly = buildInsertion('1/3+1/6', null, { mode: 'expression' });
  assert.equal(repo.latex.toLatex(exprOnly.doc), '\\frac{1}{3}+\\frac{1}{6}');
  assert.equal(exprOnly.mode, 'expression');

  const system = buildInsertion('2x+y=5, x-y=1', 'x = 2, y = 1');
  assert.equal(system.mode, 'result');
  assert.equal(repo.latex.toLatex(system.doc), 'x=2,y=1');
  assert.deepEqual(fromEditorAst(system.doc), system.ir);

  const fractionResult = buildInsertion('\\frac{1}{2}+\\frac{1}{4}', { exact: '3/4' }, { mode: 'equation' });
  assert.equal(repo.latex.toLatex(fractionResult.doc), '\\frac{1}{2}+\\frac{1}{4}=\\frac{3}{4}');

  const inline = buildInsertion('2+2', 4, { mode: 'equation', style: 'inline' });
  assert.equal(inline.doc.style, 'inline');

  assert.throws(() => buildInsertion(null, null), (err) => err.code === 'empty_insertion');
  assert.throws(() => buildInsertion('1+1', '2', { mode: 'sideways' }), (err) => err.code === 'invalid_mode');
  assert.throws(() => buildInsertion('1+1', null, { mode: 'result' }), (err) => err.code === 'empty_insertion');
  // a list cannot be glued into an equation
  assert.throws(() => buildInsertion('1, 2', '3, 4', { mode: 'equation' }), (err) => err.code === 'invalid_equation');
});

test('toEditorAst output uses valid editor roles and node types', { skip }, () => {
  const doc = toEditorAst(parseCalculatorInput('2x^2 - 3/4 + |y| = 10!'));
  const validTypes = new Set(['math', 'row', 'char', 'text', 'space', 'template', 'matrix', 'pile']);
  const validRoles = new Set(repo.A.ROLES);
  repo.A.walk(doc, (node) => {
    assert.ok(validTypes.has(node.type), `node type ${node.type}`);
    if (node.type === 'char') assert.ok(validRoles.has(node.role), `char role ${node.role}`);
    if (node.type === 'template') {
      assert.equal(typeof node.template, 'string');
      assert.ok(Array.isArray(node.slots));
    }
  });
  // every generated document survives the editor layout engine
  const corpus = [
    '1/2+1/3', 'x^2-5x+6=0', '\\sqrt[3]{8}', '|x-1|', '[[1,2],[3,4]]', '[1,2,3]',
    '\\int_0^1 x^2 dx', '\\sum_{k=1}^{n} k', '\\lim_{x \\to 0} \\frac{\\sin x}{x}',
    '\\frac{d}{dx} x^2', 'x = 2, 3', '30°', '50%', 'nCr(10,3)', '\\ce{H2O}',
    '\\begin{cases} x & x \\ge 0 \\\\ -x & x < 0 \\end{cases}',
  ];
  for (const input of corpus) {
    const ir = parseCalculatorInput(input);
    repo.layout.layoutMath(toEditorAst(ir), { fontSize: 14 });
  }
});

test('chemRenderer hook typesets chemistry nodes', { skip }, () => {
  const doc = toEditorAst(chem('2H2 + O2 -> 2H2O'), {
    chemRenderer: (raw) => [{ type: 'text', text: raw, role: 'chem' }],
  });
  assert.equal(doc.children[0].template, 'chem-equation');
  assert.deepEqual(doc.children[0].slots[0], [{ type: 'text', text: '2H2 + O2 -> 2H2O', role: 'chem' }]);
  assert.equal(doc.children[0].props.source, '2H2 + O2 -> 2H2O');
  assert.deepEqual(fromEditorAst(doc), chem('2H2 + O2 -> 2H2O'));
  repo.layout.layoutMath(doc, { fontSize: 14 });
});
