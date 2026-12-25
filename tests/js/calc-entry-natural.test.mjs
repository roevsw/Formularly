import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { renderLayoutSvg } from '../../app/js/core/render.js';
import {
  parseNaturalExpression, cleanAst, findIncomplete, collectStops, collectSlots, locateStopIndex,
  containerRange, rawOfBoundary, structuralDelete, insertRaw, astToNaturalText,
} from '../../app/js/ui/calc-natural.js';
import { CALC_TEMPLATES } from '../../app/js/ui/calc-entry.js';

setFontMetrics(metrics);

const parse = src => parseNaturalExpression(src);
const latexOf = src => toLatex(cleanAst(parse(src).doc));
const layoutOf = src => layoutMath(parse(src).doc, { editing: true, fontSize: 28 });
const hitFor = (layout, stop) => (layout.hits || []).find(h => h.offset === stop.offset && JSON.stringify(h.path) === JSON.stringify(stop.path));

function walkAll(node, fn, path = []) {
  if (!node || typeof node !== 'object') return;
  if (node.type) fn(node, path);
  if (Array.isArray(node.slots)) node.slots.forEach((slot, s) => (slot || []).forEach((c, i) => walkAll(c, fn, [...path, { slot: s, index: i }])));
  if (node.type === 'matrix') (node.rows || []).forEach((row, r) => (row.cells || []).forEach((cell, c) => cell.forEach((n, i) => walkAll(n, fn, [...path, { row: r, col: c, index: i }]))));
  if (node.type === 'pile') (node.rows || []).forEach((row, r) => row.forEach((n, i) => walkAll(n, fn, [...path, { row: r, index: i }])));
}

test('calculator syntax parses to the expected typeset structures', () => {
  const cases = [
    ['2+3*4', '2+3\\cdot 4'],
    ['0.1+0.2', '0.1+0.2'],
    ['1/3 + 1/6', '\\frac{1}{3}+\\frac{1}{6}'],
    ['sin(30)', '\\sin\\left( 30 \\right)'],
    ['ln(e^2)', '\\ln\\left( e^{2} \\right)'],
    ['10!', '10!'],
    ['nCr(10,3)', '\\operatorname{nCr}\\left( 10,3 \\right)'],
    ['(1+2i)(3-i)', '\\left( 1+2i \\right)\\left( 3-i \\right)'],
    ['sqrt(-4)', '\\sqrt{-4}'],
    ['0xFF', '0xFF'],
    ['x^2-5x+6=0', 'x^{2}-5x+6=0'],
    ['\\frac{1}{3}+\\frac{1}{6}', '\\frac{1}{3}+\\frac{1}{6}'],
    ['\\sqrt[3]{x^2+1}', '\\sqrt[3]{x^{2}+1}'],
    ['\\int_{0}^{1} x^2 dx', '\\int_{0}^{1} x^{2}dx'],
    ['[[1,2],[3,4]]', '\\begin{bmatrix} 1 & 2 \\\\ 3 & 4 \\end{bmatrix}'],
    ['abs(-3)', '\\left| -3 \\right|'],
    ['floor(2.7)', '\\left\\lfloor 2.7 \\right\\rfloor'],
    ['ceil(2.1)', '\\left\\lceil 2.1 \\right\\rceil'],
    ['root(3,8)', '\\sqrt[3]{8}'],
    ['frac(1,3)', '\\frac{1}{3}'],
    ['pow(2,3)', '2^{3}'],
    ['2^3^4', '2^{3^{4}}'],
    ['a_1^2', 'a_{1}^{2}'],
    ['x^{n+1}', 'x^{n+1}'],
    ["f'(x)", 'f^{\\prime }\\left( x \\right)'],
    ['√2 + ∛8', '\\sqrt{2}+\\sqrt[3]{8}'],
    ['x² + 3x − 1', 'x^{2}+3x-1'],
    ['2×3÷4', '\\frac{2\\cdot 3}{4}'],
    ['∫_0^1 x^2 dx', '\\int_{0}^{1} x^{2}dx'],
    ['5 mod 3', '5\\text{mod}3'],
  ];
  for (const [src, expected] of cases) {
    const r = parse(src);
    assert.deepEqual(r.errors, [], `${src}: ${JSON.stringify(r.errors)}`);
    assert.equal(toLatex(cleanAst(r.doc)), expected, src);
  }
});

test('fractions, roots, scripts, n-ary operators and matrices build real AST nodes', () => {
  const frac = cleanAst(parse('1/3').doc).children[0];
  assert.equal(frac.type, 'template');
  assert.equal(frac.template, 'frac');
  assert.equal(A.toPlainText(frac), '(1)/(3)');

  const root = cleanAst(parse('sqrt(2)').doc).children[0];
  assert.equal(root.template, 'root');
  assert.equal(root.props.index, false);

  const indexed = cleanAst(parse('root(3, 8)').doc).children[0];
  assert.equal(indexed.template, 'root');
  assert.equal(indexed.props.index, true);
  assert.equal(A.toPlainText(indexed.slots[1]), '3');
  assert.equal(A.toPlainText(indexed.slots[0]), '8');

  const power = cleanAst(parse('x^2').doc).children[0];
  assert.equal(power.template, 'scripts');
  assert.equal(power.props.hasSup, true);
  assert.equal(power.props.hasSub, false);

  const both = cleanAst(parse('a_1^2').doc).children[0];
  assert.equal(both.props.hasSub, true);
  assert.equal(both.props.hasSup, true);

  const integral = cleanAst(parse('\\int_{0}^{1} x^2 dx').doc).children[0];
  assert.equal(integral.template, 'nary');
  assert.equal(integral.props.op, '∫');
  assert.equal(integral.props.integral, true);
  assert.equal(A.toPlainText(integral.slots[1]), '0');
  assert.equal(A.toPlainText(integral.slots[2]), '1');

  const sum = cleanAst(parse('\\sum_{k=1}^{n} k^2').doc).children[0];
  assert.equal(sum.template, 'nary');
  assert.equal(sum.props.op, '∑');

  const matrix = cleanAst(parse('[[1,2],[3,4]]').doc).children[0];
  assert.equal(matrix.type, 'matrix');
  assert.equal(matrix.props.fence, 'bracket');
  assert.equal(matrix.rows.length, 2);
  assert.equal(matrix.rows[0].cells.length, 2);
  assert.equal(A.toPlainText(matrix.rows[1].cells[0]), '3');

  const pmatrix = cleanAst(parse('\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}').doc).children[0];
  assert.equal(pmatrix.type, 'matrix');
  assert.equal(pmatrix.props.fence, 'paren');
  assert.equal(pmatrix.rows[1].cells[1][0].value, 'd');

  const cases = cleanAst(parse('\\begin{cases} x^2 & x \\ge 0 \\\\ -x & x < 0 \\end{cases}').doc).children[0];
  assert.equal(cases.props.env, 'cases');
  assert.equal(cases.rows.length, 2);

  const aligned = cleanAst(parse('\\begin{aligned} x + y &= 1 \\\\ x - y &= 2 \\end{aligned}').doc).children[0];
  assert.equal(aligned.props.env, 'aligned');

  const array = cleanAst(parse('\\begin{array}{cc|c} a & b & c \\\\ d & e & f \\end{array}').doc).children[0];
  assert.equal(array.type, 'matrix');
  assert.deepEqual(array.props.colAligns, ['c', 'c', 'c']);
  assert.deepEqual(array.props.colLines, [{ after: 1, style: 'solid' }]);
});

test('chemistry input delegates to the equation engine and keeps inner spans', () => {
  const src = '\\ce{CH4 + O2 -> CO2 + 2H2O}';
  const r = parse(src);
  assert.deepEqual(r.errors, []);
  const node = r.doc.children[0];
  assert.equal(node.type, 'template');
  assert.equal(node.template, 'chem-equation');
  assert.ok(node.props.source.includes('CH4'));
  assert.deepEqual(node.parts, [{ start: 4, end: src.length - 1 }]);
  const stops = collectStops(r.doc, src.length);
  assert.deepEqual(stops.map(s => s.raw), [0, 4, src.length - 1, src.length]);

  const formula = parse('\\ce{H2O}');
  assert.deepEqual(formula.errors, []);
  assert.equal(formula.doc.children[0].template, 'chem-formula');

  const empty = parse('\\ce{}');
  assert.deepEqual(empty.errors, []);
  assert.deepEqual(collectStops(empty.doc, 5).map(s => s.raw), [0, 4, 5]);
});

test('syntax errors are reported with positions while the display stays layoutable', () => {
  const cases = [
    ['(1+2', /closing/i],
    ['1/', /denominator/i],
    ['sqrt(', /closing/i],
    ['2^', /exponent/i],
    ['frac(1)', /two arguments/i],
    ['1 + )', /Unexpected/i],
    ['\\frac{1}', /denominator/i],
  ];
  for (const [src, re] of cases) {
    const r = parse(src);
    assert.ok(r.errors.length > 0, src);
    assert.match(r.errors[0].message, re, src);
    const layout = layoutMath(r.doc, { editing: true, fontSize: 26 });
    const svg = renderLayoutSvg(layout, { pxPerEm: 26, padding: 0.3, editing: true });
    assert.ok(svg.includes('<svg') && svg.includes('viewBox'), src);
  }
  // Incomplete templates are not errors: they are placeholders waiting for input.
  for (const src of ['', '()', '()/()', 'sqrt()', '()^()', '()_()^()', 'nthroot(,)', '[[,],[,]]', '\\int_{}^{}', '\\ce{}', '\\frac{d}{dx}()']) {
    assert.deepEqual(parse(src).errors, [], JSON.stringify(src));
  }
});

test('unfinished expressions are distinguished from syntax errors', () => {
  const incompleteCases = [
    ['2+', /ends with an operator/],
    ['2*', /ends with an operator/],
    ['()/()', /fraction/],
    ['x^()', /exponent/],
    ['sin()', /Empty parentheses/],
    ['sqrt()', /radicand/],
    ['[[1,2],[3,]]', /matrix cell/],
    ['\\ce{}', /formula or reaction/],
    ['\\int_{}^{}', /applies to|limits or the body/],
  ];
  for (const [src, re] of incompleteCases) {
    const r = parse(src);
    const inc = findIncomplete(r.doc);
    assert.ok(inc.length > 0, src);
    assert.match(inc[0].message, re, src);
  }
  const complete = ['2+3', '1/2', 'x^2', 'sin(30)', 'sqrt(2)', '[[1,2],[3,4]]', '\\ce{H2O}', '\\int_{0}^{1} x dx', '1/3 + 1/6', 'x^2-5x+6=0'];
  for (const src of complete) {
    assert.deepEqual(findIncomplete(parse(src).doc), [], src);
    assert.deepEqual(parse(src).errors, [], src);
  }
});

test('source spans are complete, ordered and in bounds', () => {
  const sources = [
    '1/3 + 1/6', '\\frac{1}{3}+\\frac{1}{6}', 'sqrt(2)', '\\sqrt[3]{x^2+1}', 'x^2-5x+6=0',
    '\\int_{0}^{1} x^2 dx', '\\sum_{k=1}^{n} k^2', '[[1,2],[3,4]]',
    '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}', '\\begin{cases} x^2 & x \\ge 0 \\\\ -x & x < 0 \\end{cases}',
    '\\ce{CH4 + O2 -> CO2 + 2H2O}', '\\left(\\frac{a}{b}\\right)^2', '(1+2i)(3-i)', 'f\'(x)',
  ];
  for (const src of sources) {
    const r = parse(src);
    const len = src.length;
    for (const node of r.doc.children) {
      walkAll(node, (n) => {
        if (!n.src) return;
        assert.ok(n.src.start >= 0 && n.src.end <= len && n.src.start <= n.src.end, `${src}: bad src ${JSON.stringify(n.src)}`);
        if (Array.isArray(n.parts)) {
          for (const part of n.parts) {
            if (!part) continue;
            assert.ok(part.start >= 0 && part.end <= len && part.start <= part.end, `${src}: bad part ${JSON.stringify(part)}`);
          }
        }
      });
    }
    const stops = collectStops(r.doc, len);
    assert.ok(stops.length >= 1, src);
    assert.equal(stops[0].raw, 0, src);
    for (let i = 1; i < stops.length; i++) assert.ok(stops[i].raw >= stops[i - 1].raw, `${src}: stops not ordered ${stops.map(s => s.raw)}`);
    for (const stop of stops) assert.equal(stop.raw, rawOfBoundary(r.doc, stop.path, stop.offset, len), `${src}: raw mismatch`);
  }
});

test('every caret stop has layout geometry for click and arrow navigation', () => {
  const sources = [
    '1/3 + 1/6', '\\frac{1}{3}+\\frac{1}{6}', 'sqrt(2)', '\\sqrt[3]{x^2+1}', 'x^2-5x+6=0',
    '\\int_{0}^{1} x^2 dx', '\\sum_{k=1}^{n} k^2', '[[1,2],[3,4]]',
    '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}', '\\ce{CH4 + O2 -> CO2 + 2H2O}',
    '\\left(\\frac{a}{b}\\right)^2', '()/()', '()^()', '\\ce{}', 'sin(30)^2',
  ];
  for (const src of sources) {
    const r = parse(src);
    const layout = layoutMath(r.doc, { editing: true, fontSize: 28 });
    const stops = collectStops(r.doc, src.length);
    for (const stop of stops) {
      const hit = hitFor(layout, stop);
      if (!hit) {
        // The layout engine places no geometry for empty script slots; the
        // entry anchors their caret to the script base instead.
        const lastStep = stop.path[stop.path.length - 1];
        const isEmptyScriptSlot = lastStep && [1, 2, 3, 4].includes(lastStep.slot)
          && (A.resolveContainer(r.doc, stop.path) || []).length === 0;
        assert.ok(isEmptyScriptSlot, `${src}: no layout hit for stop ${JSON.stringify(stop)}`);
        continue;
      }
      assert.ok(Number.isFinite(hit.x) && Number.isFinite(hit.yTop) && Number.isFinite(hit.yBottom), src);
    }
    const slots = collectSlots(stops);
    for (const slot of slots) {
      assert.ok(slot.start <= slot.end, src);
      assert.ok(A.resolveContainer(r.doc, slot.path), `${src}: slot path does not resolve`);
    }
    // All offsets map back to a valid stop.
    for (let raw = 0; raw <= src.length; raw++) {
      const idx = locateStopIndex(stops, raw);
      assert.ok(idx >= 0 && idx < stops.length, `${src}@${raw}`);
    }
  }
});

test('structural backspace and delete remove whole structures', () => {
  const run = (text, raw, dir) => {
    const r = parse(text);
    const stops = collectStops(r.doc, text.length);
    const stop = stops[locateStopIndex(stops, raw)];
    return structuralDelete(r.doc, text, stop, dir);
  };
  assert.deepEqual(run('\\frac{1}{3}', 7, -1), { text: '\\frac{}{3}', caret: 6 });
  assert.deepEqual(run('\\frac{1}{3}', 6, -1), { text: '', caret: 0 });
  assert.deepEqual(run('sqrt(2)', 6, -1), { text: 'sqrt()', caret: 5 });
  assert.deepEqual(run('sqrt()', 5, -1), { text: '', caret: 0 });
  assert.deepEqual(run('x^2', 3, -1), { text: 'x^', caret: 2 });
  assert.deepEqual(run('x^', 2, -1), { text: '', caret: 0 });
  assert.deepEqual(run('2+3*4', 0, 1), { text: '+3*4', caret: 0 });
  assert.deepEqual(run('2+3*4', 5, -1), { text: '2+3*', caret: 4 });
  assert.deepEqual(run('[[1,2],[3,4]]', 2, 1), { text: '[[,2],[3,4]]', caret: 2 });
  assert.deepEqual(run('\\int_{0}^{1} x^2 dx', 7, -1), { text: '\\int_{}^{1} x^2 dx', caret: 6 });
  assert.equal(run('', 0, -1), null);
  assert.equal(run('', 0, 1), null);
});

test('insertRaw replaces the caret range', () => {
  assert.deepEqual(insertRaw('2+', 2, '3'), { text: '2+3', caret: 3 });
  assert.deepEqual(insertRaw('abc', 1, 'X'), { text: 'aXbc', caret: 2 });
  assert.deepEqual(insertRaw('abcdef', 1, 'X', 4), { text: 'aXef', caret: 2 });
  assert.deepEqual(insertRaw('ab', 2, '\u0000'), { text: 'ab\u0000', caret: 3 });
});

test('AST to natural source round-trips editor equations', () => {
  const normalize = s => s
    .replace(/\\[,;:!]/g, '')
    .replace(/\\ /g, '')
    .replace(/\\(left|right|middle|bigl|bigr|Bigl|Bigr|big|Big)/g, '')
    .replace(/\\vert/g, '|')
    .replace(/\\Vert/g, '‖')
    .replace(/\\lfloor/g, '⌊')
    .replace(/\\rfloor/g, '⌋')
    .replace(/\\lceil/g, '⌈')
    .replace(/\\rceil/g, '⌉')
    .replace(/\\langle/g, '⟨')
    .replace(/\\rangle/g, '⟩')
    .replace(/\s+/g, '');
  const corpus = [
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
    "f'(x) = \\lim_{h \\to 0} \\frac{f(x+h)-f(x)}{h}",
    '\\vec{F} = m\\vec{a}',
    '\\mathbf{v} \\cdot \\mathbf{w} = \\|\\mathbf{v}\\|\\|\\mathbf{w}\\|\\cos\\theta',
    '\\mathbb{R}^n \\to \\mathbb{C}',
    '\\overline{x} \\pm \\underline{y}',
    '\\underbrace{a+b}_{n\\text{ terms}}',
    '\\overbrace{x+x+\\cdots+x}^{n}',
    '\\xrightarrow[\\text{below}]{A} B',
    '\\frac{1}{3}+\\frac{1}{6}',
    '\\sin^2 x + \\cos^2 x = 1',
    '\\log_{2} 8 = 3',
    '\\sqrt{2}',
  ];
  for (const src of corpus) {
    const coreDoc = parseLatex(src).doc;
    const natural = astToNaturalText(coreDoc);
    const r = parseNaturalExpression(natural);
    assert.deepEqual(r.errors, [], `${src} -> ${JSON.stringify(natural)}`);
    const ours = toLatex(cleanAst(r.doc));
    const core = toLatex(coreDoc);
    assert.equal(normalize(ours), normalize(core), `${src}\n  natural: ${natural}\n  core:    ${core}\n  ours:    ${ours}`);
  }
});

test('natural source -> AST -> natural source is stable', () => {
  const inputs = [
    '1/3 + 1/6', 'sqrt(2)', 'x^2-5x+6=0', '(1+2i)(3-i)', '0xFF', '10!',
    'nCr(10,3)', 'abs(-3)', '[[1,2],[3,4]]', '\\int_{0}^{1} x^2 dx',
  ];
  for (const src of inputs) {
    const first = cleanAst(parse(src).doc);
    const natural = astToNaturalText(first);
    const second = cleanAst(parseNaturalExpression(natural).doc);
    assert.equal(toLatex(second), toLatex(first), `${src} -> ${natural}`);
  }
});

test('template specs insert source whose caret offset is a real slot', () => {
  assert.ok(Object.keys(CALC_TEMPLATES).length >= 15);
  for (const [name, spec] of Object.entries(CALC_TEMPLATES)) {
    assert.ok(typeof spec.label === 'string' && spec.label.length > 0, `${name}: missing text label`);
    if (spec.text != null) {
      const r = parse(spec.text);
      const stops = collectStops(r.doc, spec.text.length);
      if (spec.caret != null) {
        assert.ok(stops.some(s => s.raw === spec.caret), `${name}: caret ${spec.caret} not in stops ${stops.map(s => s.raw)} for ${JSON.stringify(spec.text)}`);
      }
      if (!['factorial', 'percent'].includes(name)) {
        assert.deepEqual(r.errors, [], `${name}: ${JSON.stringify(spec.text)} -> ${JSON.stringify(r.errors)}`);
      }
    }
    if (spec.baseAware) {
      for (const [text, caret] of [[spec.withBase, spec.caretWithBase], [spec.withoutBase, spec.caretWithoutBase]]) {
        const r = parse(text);
        assert.deepEqual(r.errors, [], `${name}: ${text}`);
        const stops = collectStops(r.doc, text.length);
        assert.ok(stops.some(s => s.raw === caret), `${name}: caret ${caret} not in stops ${stops.map(s => s.raw)} for ${text}`);
      }
    }
    if (spec.wrap) {
      const wrapped = spec.wrap('x+1');
      const r = parse(wrapped);
      assert.deepEqual(r.errors, [], `${name}: wrap -> ${wrapped}`);
    }
  }
  // Postfix templates work right after a value.
  for (const text of ['10!', '50%']) {
    assert.deepEqual(parse(text).errors, [], text);
  }
});

test('layout and SVG render every structure with usable geometry', () => {
  const sources = [
    '2+3*4', '1/3 + 1/6', 'sqrt(2)', '\\sqrt[3]{x^2+1}', 'x^2-5x+6=0', 'sin(30)',
    '\\int_{0}^{1} x^2 dx', '\\sum_{k=1}^{n} k^2', '[[1,2],[3,4]]',
    '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}', '\\ce{CH4 + O2 -> CO2 + 2H2O}',
    '\\frac{d}{dx}(x\\sin x)', '(1+2i)(3-i)',
  ];
  for (const src of sources) {
    const r = parse(src);
    const layout = layoutMath(r.doc, { editing: true, fontSize: 28 });
    const svg = renderLayoutSvg(layout, { pxPerEm: 28, padding: 0.3, editing: true, color: 'currentColor' });
    assert.ok(svg.startsWith('<svg'), src);
    assert.ok(svg.includes('viewBox="0 0 '), src);
    assert.ok(layout.w > 0 && layout.h + layout.d > 0, `${src}: w=${layout.w}`);
    assert.ok((layout.ops || []).length > 0, src);
    const width = Number((/width="([0-9.]+)"/.exec(svg) || [])[1]);
    const height = Number((/height="([0-9.]+)"/.exec(svg) || [])[1]);
    assert.ok(width > 10 && height > 10, `${src}: ${width}x${height}`);
  }
  // Fraction, root and integral produce the expected drawing primitives.
  const fracOps = layoutMath(parse('1/3').doc, { editing: true, fontSize: 28 }).ops;
  assert.ok(fracOps.some(o => o.t === 'rule'), 'fraction bar');
  const rootOps = layoutMath(parse('sqrt(2)').doc, { editing: true, fontSize: 28 }).ops;
  assert.ok(rootOps.some(o => o.t === 'path'), 'radical sign');
  const intOps = layoutMath(parse('\\int_{0}^{1} x dx').doc, { editing: true, fontSize: 28 }).ops;
  assert.ok(intOps.some(o => o.t === 'text' && o.text === '∫'), 'integral glyph');
});

test('word gaps in natural source stay visible in the entry layout', () => {
  const spaced = parse('5 km to m');
  assert.ok(spaced.doc.children.some(node => node.type === 'space'));
  assert.equal(astToNaturalText(spaced.doc), '5 km to m');
  assert.equal(latexOf('5 km to m'), latexOf('5kmtom'));
  assert.equal(latexOf('2 + 3'), latexOf('2+3'));
  const tight = parse('5kmtom');
  assert.ok(!tight.doc.children.some(node => node.type === 'space'));
  const wSpaced = layoutOf('5 km to m').w;
  const wTight = layoutOf('5kmtom').w;
  assert.ok(wSpaced > wTight, `expected a wider layout with word gaps (${wSpaced} vs ${wTight})`);
  assert.equal(layoutOf('5 km to m').ops.filter(op => op.t === 'text').length, 6);
});
