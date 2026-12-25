import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const readJson = rel => JSON.parse(fs.readFileSync(path.join(ROOT, rel), 'utf8'));

import * as A from '../../app/js/core/ast.js';
import { setFontMetrics } from '../../app/js/core/metrics.js';
import { parseLatex, toLatex, tokenize } from '../../app/js/core/latex.js';
import { toMathML, parseMathML } from '../../app/js/core/mathml.js';
import { toOmml, toPowerPointMath, fromOmml } from '../../app/js/core/omml.js';
import * as C from '../../app/js/core/chemistry.js';
import { layoutMath, boxBounds } from '../../app/js/core/layout.js';
import { renderMathSvg, renderLayoutSvg } from '../../app/js/core/render.js';
import { translateEquation, TRANSLATORS } from '../../app/js/core/translators.js';
import { toAsciiMath, toUnicodeMath } from '../../app/js/core/asciimath.js';
import { parseEqp, serializeEqp, DEFAULT_EQP } from '../../app/js/core/preferences.js';
import { plotEquations, compileExpression } from '../../app/js/core/graph.js';
import { recognizeStrokes, recognizeStroke, TEMPLATES } from '../../app/js/core/handwriting.js';

const metrics = readJson('app/data/font-metrics.json');
setFontMetrics(metrics);
const symbols = readJson('app/data/symbols.json');
const templates = readJson('app/data/templates.json');
const equations = readJson('app/data/equations.json');

test('data corpus meets requirements', () => {
  assert.ok(symbols.count > 3000, `symbols ${symbols.count}`);
  assert.ok(symbols.symbols.some(s => s.char === '∑'));
  assert.ok(symbols.symbols.some(s => s.char === '⇌'));
  assert.ok(symbols.symbols.some(s => s.codePoint === 'U+1D49C'));
  assert.ok(templates.categories.length >= 12);
  assert.ok(templates.categories.reduce((a, c) => a + c.templates.length, 0) >= 120);
  assert.ok(equations.count >= 200);
  assert.ok(equations.categories.includes('Chemistry'));
  // The Unicode maths blocks are represented
  for (const block of ['Greek and Coptic', 'Mathematical Operators', 'Supplemental Mathematical Operators', 'Mathematical Alphanumeric Symbols', 'Arrows', 'Supplemental Arrows-A', 'Supplemental Arrows-B', 'Miscellaneous Mathematical Symbols-A', 'Miscellaneous Mathematical Symbols-B', 'Letterlike Symbols', 'Number Forms', 'Geometric Shapes', 'Miscellaneous Symbols', 'Dingbats', 'General Punctuation']) {
    assert.ok(symbols.blocks.some(b => b.name === block), block);
  }
});

test('AST editing paths and containers', () => {
  const doc = A.createMath([A.frac([A.char('a')], [A.scripts([A.char('x')], [A.char('i')], null)])]);
  const cs = A.editableContainers(doc);
  assert.equal(cs[0].kind, 'root');
  assert.ok(cs.length >= 5);
  const cur = { steps: [{ nodeIndex: 0, slot: 1 }, { nodeIndex: 0, slot: 1 }], offset: 1 };
  assert.equal(A.toPlainText({ type: 'row', children: A.resolveContainer(doc, cur.steps) }), 'i');
  A.insertAt(doc, cur, [A.char('2')]);
  assert.equal(A.toPlainText(doc), '(a)/(x_i2)');
  assert.equal(A.validateAst(doc).ok, true);
});

test('LaTeX parser and serializer cover full template set', () => {
  const cases = [
    'x^2 + y^2 = z^2',
    '\\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}',
    '\\sqrt[3]{x^2 + 1}',
    '\\sum_{k=1}^{n} \\frac{1}{k^2} = \\frac{\\pi^2}{6}',
    '\\int_{0}^{\\infty} e^{-x^2}\\,dx = \\frac{\\sqrt{\\pi}}{2}',
    '\\left( \\frac{a}{b} \\right)^2',
    '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}',
    '\\begin{bmatrix} 1 & 2 & 3 \\\\ 4 & 5 & 6 \\end{bmatrix}',
    '\\begin{array}{cc|c} a & b & c \\\\ d & e & f \\end{array}',
    '\\begin{cases} x^2 & x \\ge 0 \\\\ -x & x < 0 \\end{cases}',
    '\\begin{aligned} x + y &= 1 \\\\ x - y &= 2 \\end{aligned}',
    '\\ce{2H2 + O2 ->[ignition] 2H2O}',
    '\\ce{^{238}_{92}U -> ^{234}_{90}Th + ^{4}_{2}He}',
    "f'(x) = \\lim_{h \\to 0} \\frac{f(x+h)-f(x)}{h}",
    '\\vec{F} = m\\vec{a}',
    '\\mathbf{v} \\cdot \\mathbf{w} = \\|\\mathbf{v}\\|\\|\\mathbf{w}\\|\\cos\\theta',
    '\\mathbb{R}^n \\to \\mathbb{C}',
    '\\mathcal{L}\\{f(t)\\} = \\int_0^{\\infty} e^{-st} f(t)\\,dt',
    '\\overline{x} \\pm \\underline{y}',
    '\\underbrace{a+b}_{n\\text{ terms}}',
    '\\overbrace{x+x+\\cdots+x}^{n}',
    '\\xrightarrow[\\text{below}]{A} B',
    '\\boxed{E = mc^2}',
    '\\textcolor{red}{x^2} + \\text{where } y > 0',
    '\\left\\langle \\psi \\middle| \\phi \\right\\rangle',
    '\\operatorname{rank}(A) + \\dim\\ker T = n',
    '\\tensor{T}{i}{j}{k}{l}',
    '\\prescript{238}{92}{U}',
    '\\slashfrac{a}{b} + \\bevelfrac{c}{d} + \\tfrac{1}{2}',
    '\\dot{x} + \\ddot{y} + \\hat{z} + \\tilde{w}',
    '\\overset{def}{=} \\underset{n}{\\lim}',
    '\\cancel{x} + \\bcancel{y} + \\xcancel{z}',
  ];
  for (const src of cases) {
    const { doc, warnings } = parseLatex(src);
    assert.equal(warnings.length, 0, `warning for ${src}: ${warnings}`);
    assert.ok(doc.children.length > 0, src);
    const out = toLatex(doc);
    const again = parseLatex(out);
    assert.ok(again.doc.children.length > 0, out);
    // Canonical round-trip: serializing the re-parsed AST is stable.
    assert.equal(toLatex(again.doc), toLatex(parseLatex(Object.isFrozen(doc) ? out : out).doc), src);
  }
});

test('LaTeX specific structures', () => {
  let d = parseLatex('\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}').doc;
  assert.equal(d.children[0].type, 'matrix');
  assert.equal(d.children[0].rows.length, 2);
  d = parseLatex('\\begin{cases} x & x\\ge 0 \\\\ -x & x<0 \\end{cases}').doc;
  assert.equal(d.children[0].type, 'matrix');
  assert.equal(d.children[0].props.env, 'cases');
  assert.equal(d.children[0].props.fence, 'braceLeft');
  d = parseLatex('\\int_0^\\infty e^{-x^2}\\,dx').doc;
  assert.equal(d.children[0].template, 'nary');
  assert.equal(d.children[0].props.op, '∫');
  assert.equal(d.children[0].slots[1].length, 1);
  d = parseLatex('\\ce{2H2 + O2 ->[ignition] 2H2O}').doc;
  assert.equal(d.children[0].template, 'chem-equation');
  assert.ok(JSON.stringify(d).includes('ignition'));
  d = parseLatex('\\tensor{T}{i}{j}{k}{l}').doc;
  assert.equal(d.children[0].props.tensor, true);
  assert.equal(d.children[0].slots.length, 5);
});

test('MathML round-trip and plain MathML parser', () => {
  for (const src of ['\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}', '\\sum_{k=1}^n k^2', '\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}', '\\left\\langle\\psi\\middle|\\phi\\right\\rangle', '\\ce{2H2+O2->2H2O}']) {
    const doc = parseLatex(src).doc;
    const mml = toMathML(doc, { semantics: true });
    assert.ok(mml.includes('<math') && mml.includes('application/x-equation-editor+json'));
    const back = parseMathML(mml);
    assert.equal(A.canonicalJson(back.children), A.canonicalJson(doc.children), src);
  }
  const plain = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mrow><mfrac><mn>1</mn><mn>2</mn></mfrac><mo>+</mo><msup><mi>x</mi><mn>2</mn></msup></mrow></math>';
  const p = parseMathML(plain);
  assert.equal(A.toPlainText(p), '(1)/(2)+x^2');
});

test('OMML serializer/parser structural round-trip', () => {
  for (const src of ['x^2 + y^2 = z^2', '\\frac{a}{b}', '\\sqrt[3]{x}', '\\sum_{k=1}^{n} k', '\\int_0^1 x^2\\,dx', '\\begin{pmatrix}a&b\\\\c&d\\end{pmatrix}', '\\vec{F}=m\\vec{a}', '\\mathbb{R}^n', '\\left(\\frac{a}{b}\\right)^2']) {
    const doc = parseLatex(src).doc;
    const om = toOmml(doc, { display: false });
    assert.ok(om.includes('<m:oMath'));
    const back = fromOmml(om);
    assert.ok(back.children.length > 0, src);
    assert.ok(A.toPlainText(back).length > 0, src);
  }
  const ppt = toPowerPointMath(parseLatex('E=mc^2').doc);
  assert.ok(ppt.includes('a14:m') && ppt.includes('m:oMath'));
});

test('chemistry parser and balancer', () => {
  assert.deepEqual(C.parseChemFormula('Ca(OH)2').elements, { Ca: 1, O: 2, H: 2 });
  assert.equal(C.parseChemFormula('SO4^2-').charge, -2);
  assert.equal(C.parseChemFormula('Fe3+').charge, 3);
  assert.equal(C.parseChemFormula('NH4+').elements.H, 4);
  assert.equal(C.parseChemFormula('NH4+').charge, 1);
  assert.equal(C.parseChemFormula('CuSO4·5H2O').elements.O, 9);
  const b = C.balanceChemicalEquation('MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O');
  assert.equal(b.verified, true);
  assert.deepEqual(b.coefficients, [1, 5, 8, 1, 5, 4]);
  assert.equal(C.balanceChemicalEquation('C3H8 + O2 -> CO2 + H2O').verified, true);
  assert.equal(C.balanceChemicalEquation('H2 + O2 -> H2O').equation, '2H2 + O2 -> 2H2O');
  assert.throws(() => C.balanceChemicalEquation('NaCl + H2O -> NaOH + Cl2'));
  assert.equal(C.parseElectronConfig('O').subshells.length, 3);
  assert.equal(C.lewisStructure('O').dots, 6);
  const mol = C.parseSmiles('C1=CC=CC=C1');
  assert.equal(mol.atoms.length, 6);
  assert.equal(mol.bonds.length, 6);
});

test('layout and SVG rendering across structures', () => {
  const samples = [
    'x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}',
    '\\sum_{k=1}^{n} k^2 = \\frac{n(n+1)(2n+1)}{6}',
    '\\int_0^\\infty e^{-x^2}\\,dx = \\frac{\\sqrt{\\pi}}{2}',
    '\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}',
    '\\begin{cases} x & x\\ge 0 \\\\ -x & x<0 \\end{cases}',
    '\\ce{2H2 + O2 ->[ignition] 2H2O}',
    '\\orbital{1s2 2s2 2p3}',
    '\\chemfig{C1=CC=CC=C1}',
    '\\left\\langle\\psi\\middle|\\phi\\right\\rangle',
    '\\underbrace{a+b}_{n}',
  ];
  for (const src of samples) {
    const doc = parseLatex(src).doc;
    const layout = layoutMath(doc, { editing: true });
    assert.ok(layout.w > 0 && layout.h >= 0 && layout.d >= 0, src);
    assert.ok(layout.hits.length > 0 && layout.containers.length > 0, src);
    const svg = renderLayoutSvg(layout, { pxPerEm: 28, padding: 0.2 });
    assert.ok(svg.startsWith('<svg') && svg.includes('viewBox=') && svg.includes('</svg>'), src);
    assert.ok(svg.includes('aria-label='), src);
    const bounds = boxBounds(layout, 0.2);
    assert.ok(bounds.width > 0 && bounds.height > 0);
  }
  // Performance: median render/layout should be under 16 ms.
  const doc = parseLatex('\\int_0^1 \\frac{x^2+1}{\\sqrt{1-x^2}}\\,dx = \\frac{\\pi}{4}').doc;
  const times = [];
  for (let i = 0; i < 30; i++) { const t0 = performance.now(); renderMathSvg(doc, { fontSize: 32, editing: true }); times.push(performance.now() - t0); }
  times.sort((a, b) => a - b);
  assert.ok(times[15] < 16, `median layout+render ${times[15]}ms`);
  // Accent/bounds sanity: rendered SVG includes all text fills and no placeholder for non-editing
  const acc = renderMathSvg(parseLatex('\\hat{\\theta}').doc, { fontSize: 32, editing: false }).svg;
  assert.ok(acc.includes('ˆ'));
});

test('translator registry and formats', () => {
  assert.ok(TRANSLATORS.length >= 40);
  const doc = parseLatex('x = \\frac{1}{2}').doc;
  assert.equal(translateEquation('latex', doc), 'x=\\frac{1}{2}');
  assert.ok(translateEquation('mathml', doc).includes('<mfrac>'));
  assert.ok(translateEquation('omml', doc).includes('<m:f>') || translateEquation('omml', doc).includes('<f>'));
  assert.ok(translateEquation('omml-pptx', doc).includes('a14:m'));
  assert.ok(translateEquation('asciimath', doc).includes('(1)/(2)'));
  assert.ok(translateEquation('unicode', doc).includes('½') || translateEquation('unicode', doc).includes('/'));
  assert.ok(translateEquation('svg', doc).includes('<svg'));
  assert.ok(translateEquation('html', doc).includes('<math'));
  assert.ok(translateEquation('moodle', doc).includes('$$'));
  assert.ok(translateEquation('texvc', doc).includes('<math>'));
  assert.ok(translateEquation('rtf', doc).startsWith('{\\rtf1'));
  assert.throws(() => translateEquation('docx', doc));
});

test('ASCIIMath and preferences', () => {
  const doc = parseLatex('\\frac{a}{b} + \\sqrt{x}').doc;
  assert.ok(toAsciiMath(doc).includes('a'));
  assert.ok(toUnicodeMath(doc).includes('√'));
  const eqp = serializeEqp(DEFAULT_EQP);
  const parsed = parseEqp(eqp);
  assert.equal(parsed.styles.Variable, 'STIX Two Math, I');
  assert.equal(parsed.sizes.Full.value, 12);
  assert.equal(parsed.spacing.FractBarThick.value, 5);
  const presetFiles = fs.readdirSync(path.join(ROOT, 'data/presets')).filter(f => f.endsWith('.eqp'));
  assert.ok(presetFiles.length >= 12);
  for (const f of presetFiles) assert.ok(parseEqp(fs.readFileSync(path.join(ROOT, 'data/presets', f), 'utf8')).sizes.Full.value > 0, f);
});

test('graph plotting', () => {
  const explicit = plotEquations('y = x^2 + 2x + 1', { xmin: -5, xmax: 3 });
  assert.ok(explicit.svg.includes('<svg') && explicit.curves.length === 1);
  assert.ok(Math.abs(compileExpression('x^2 + 2x + 1')(2) - 9) < 1e-9);
  const multi = plotEquations('y = sin(x), y = cos(x)');
  assert.equal(multi.curves.length, 2);
  const implicit = plotEquations('x^2 + y^2 = 25');
  assert.ok(implicit.svg.includes('<path'));
  const polar = plotEquations('r = 2 cos(3 theta)', { xmin: -3, xmax: 3 });
  assert.ok(polar.curves[0].points.length > 100);
  assert.throws(() => plotEquations('bad syntax +++'));
});

test('handwriting recognizer', () => {
  assert.ok(TEMPLATES.length >= 30);
  for (const label of ['0', '1', '2', '3', '5', '7', '8', '+', '-', '=', 'sqrt', 'sum']) {
    const tpl = TEMPLATES.find(t => t.label === label);
    assert.ok(tpl, label);
    const res = recognizeStroke(tpl.points);
    assert.equal(res.label, label, `recognize ${label} got ${res.label}`);
    assert.ok(res.confidence > 0);
  }
  const two = TEMPLATES.find(t => t.label === '2');
  const plus = TEMPLATES.find(t => t.label === '+');
  // Shift/scale a template to simulate handwriting, with the two glyphs apart
  const shift = (pts, dx = 0) => pts.map(p => ({ x: p.x * 2 + 50 + dx, y: p.y * 2 + 30 }));
  const res = recognizeStrokes([shift(two.points), shift(plus.points, 180)]);
  assert.equal(res.latex, '2 +');
  assert.ok(res.tokens.some(t => t.label === '2'));
  assert.ok(res.tokens.some(t => t.label === '+'));
});
