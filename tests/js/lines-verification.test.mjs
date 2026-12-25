/**
 * Independent checks for stacked `lines` equations: lossless payloads,
 * LaTeX round-trips, alignment geometry, SVG rendering, OMML conversion and
 * the canonical equation object.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('../..', import.meta.url));
const metrics = JSON.parse(fs.readFileSync(`${ROOT}app/data/font-metrics.json`, 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { toOmml, toPowerPointMath, fromOmml } from '../../app/js/core/omml.js';
import {
  buildEquationObject, parseEquationObject, verifyEquationObject, updateEquationObject,
  equationToOfficeMeta,
} from '../../app/js/core/equation-object.js';
import {
  ALIGN_VALUES, VALIGN_VALUES, linesNode, applyFormatAlignment, setLinesAlign, setLinesVAlign,
  FORMAT_ALIGN_COMMANDS,
} from '../../app/js/core/lines-align.js';
import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installDom } from './dom-shim.mjs';

setFontMetrics(metrics);
if (typeof globalThis.window === 'undefined') {
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
}
if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

const FIXED = { id: 'eq_0123456789AB', now: '2026-01-02T03:04:05Z' };

const chars = str => [...str].map(ch => A.char(ch));

function linesDoc(align, valign, rows = null) {
  const content = rows || [
    chars('x=1'),
    chars('12x+3=7'),
  ];
  const node = linesNode(content, { align, valign });
  return { version: 1, type: 'math', style: 'display', children: [node] };
}

function textOps(layout) {
  return (layout.ops || []).filter(o => o.t === 'text').map(o => ({
    x: o.x, y: o.y, base: o.base ?? o.text, text: o.text,
  }));
}

function lineOf(op) {
  return op.base;
}

test('lines AST normalization is lossless for every alignment value', () => {
  for (const align of ALIGN_VALUES) {
    for (const valign of VALIGN_VALUES) {
      const doc = linesDoc(align, valign, [
        chars('x=1'),
        [],
        chars('y=2'),
      ]);
      const normalized = A.normalizeMath(doc);
      assert.equal(normalized.children.length, 1);
      const node = normalized.children[0];
      assert.equal(node.type, 'lines');
      assert.equal(node.align, align);
      assert.equal(node.valign, valign);
      assert.equal(node.lines.length, 3);
      assert.equal(node.lines[1].length, 0, 'empty line stays an empty array');
      assert.equal(A.toPlainText(node), 'x=1\n\ny=2');
      const validation = A.validateAst(normalized);
      assert.equal(validation.ok, true, validation.errors.join('; '));
      assert.deepEqual(A.normalizeMath(JSON.parse(JSON.stringify(normalized))), normalized);
    }
  }
});

test('lines node survives a canonical equation object payload round trip', () => {
  for (const align of ALIGN_VALUES) {
    for (const valign of [VALIGN_VALUES[0], VALIGN_VALUES[2]]) {
      const doc = linesDoc(align, valign, [
        chars('x=1'),
        chars('y+2=3'),
      ]);
      const built = buildEquationObject(doc, { ...FIXED, });
      assert.equal(built.ast.children[0].type, 'lines');
      assert.equal(built.ast.children[0].align, align);
      assert.equal(built.ast.children[0].valign, valign);
      assert.equal(built.latex, toLatex(built.ast));
      const canonical = JSON.stringify(built);
      const parsed = parseEquationObject(canonical, { });
      assert.equal(parsed.ast.children[0].type, 'lines');
      assert.equal(parsed.ast.children[0].align, align);
      assert.equal(parsed.ast.children[0].valign, valign);
      assert.equal(parsed.ast.children[0].lines.length, 2);
      assert.equal(A.toPlainText(parsed.ast.children[0]), 'x=1\ny+2=3');
      const verified = verifyEquationObject(canonical);
      assert.equal(verified.ok, true);
      assert.equal(verified.hash_valid, true);
      const meta = equationToOfficeMeta(canonical, { host: 'word' });
      assert.equal(meta.ast.children[0].type, 'lines');
      assert.equal(meta.ast.children[0].align, align);
    }
  }
});

test('alignment command changes only alignment and therefore the payload hashes', () => {
  const doc = linesDoc('left', 'center');
  const before = buildEquationObject(doc, { ...FIXED, });
  const changed = applyFormatAlignment(doc, 'align-at-equals');
  assert.equal(changed.children[0].align, 'at=');
  assert.equal(doc.children[0].align, 'left');
  const after = buildEquationObject(changed, { ...FIXED, });
  assert.notEqual(after.hashes.ast, before.hashes.ast);
  assert.deepEqual(after.ast.children[0].lines, before.ast.children[0].lines);
  const updated = updateEquationObject(before, changed, { ...FIXED, });
  assert.equal(updated.object.ast.children[0].align, 'at=');
  assert.equal(updated.object.ast.children[0].lines.length, before.ast.children[0].lines.length);
});

test('editor save format (.eqe equation-editor JSON) keeps stacked lines and alignment', () => {
  const doc = linesDoc('at=', 'bottom');
  const built = buildEquationObject(doc, { ...FIXED, });
  const eqe = JSON.stringify({
    format: 'equation-editor', version: 1, title: 'Lines',
    latex: built.latex, ast: built.ast, savedAt: FIXED.now,
  });
  const parsed = parseEquationObject(eqe, { });
  assert.equal(parsed.ast.children[0].type, 'lines');
  assert.equal(parsed.ast.children[0].align, 'at=');
  assert.equal(parsed.ast.children[0].valign, 'bottom');
  assert.equal(A.toPlainText(parsed.ast.children[0]), 'x=1\n12x+3=7');
});

test('LaTeX aligned and gathered environments parse to lines and serialize back', () => {
  const aligned = parseLatex('\\begin{aligned} x &= 1 \\\\ y + 2 &= 3 \\end{aligned}').doc;
  const alignedNode = aligned.children[0];
  assert.equal(alignedNode.type, 'lines');
  assert.equal(alignedNode.lines.length, 2);
  assert.equal(alignedNode.align, 'at=');
  assert.equal(A.toPlainText(alignedNode.lines[0]), 'x=1');
  assert.equal(A.toPlainText(alignedNode.lines[1]), 'y+2=3');
  const alignedLatex = toLatex(aligned);
  assert.match(alignedLatex, /\\begin\{aligned\}/);
  assert.match(alignedLatex, /\\\\/);
  const reparsed = parseLatex(alignedLatex).doc.children[0];
  assert.equal(reparsed.type, 'lines');
  assert.equal(reparsed.lines.length, 2);
  assert.equal(reparsed.align, 'at=');
  assert.equal(A.toPlainText(reparsed.lines[0]), 'x=1');
  assert.equal(A.toPlainText(reparsed.lines[1]), 'y+2=3');

  const gathered = parseLatex('\\begin{gathered} a+b \\\\ c+d \\end{gathered}').doc;
  const gatheredNode = gathered.children[0];
  assert.equal(gatheredNode.type, 'lines');
  assert.equal(gatheredNode.lines.length, 2);
  assert.equal(gatheredNode.align, 'center');
  const gatheredLatex = toLatex(gathered);
  assert.match(gatheredLatex, /\\begin\{gathered\}/);
  const gatheredBack = parseLatex(gatheredLatex).doc.children[0];
  assert.equal(gatheredBack.type, 'lines');
  assert.equal(gatheredBack.lines.length, 2);
  assert.equal(gatheredBack.align, 'center');
  assert.equal(A.toPlainText(gatheredBack.lines[0]), 'a+b');
  assert.equal(A.toPlainText(gatheredBack.lines[1]), 'c+d');
});

test('each horizontal lines alignment emits matching round-trip LaTeX', () => {
  for (const align of ALIGN_VALUES) {
    const doc = linesDoc(align, 'center', [
      chars('x=1'),
      chars('123.4=5'),
    ]);
    const latexText = toLatex(doc);
    assert.ok(latexText.length > 0, align);
    const back = parseLatex(latexText).doc.children[0];
    assert.equal(back.type, 'lines', align);
    assert.equal(back.lines.length, 2, align);
    assert.equal(A.toPlainText(back.lines[0]), 'x=1', align);
    assert.equal(A.toPlainText(back.lines[1]), '123.4=5', align);
    assert.equal(back.align, align, align);
  }
});

test('layout aligns left, center and right lines', () => {
  const rows = () => [
    chars('x=1'),
    chars('abcdef=7'),
  ];
  const left = textOps(layoutMath(linesDoc('left', 'center', rows())));
  const leftRows = new Map();
  for (const op of left) leftRows.set(op.y.toFixed(3), [...(leftRows.get(op.y.toFixed(3)) || []), op]);
  const starts = [...leftRows.values()].map(r => Math.min(...r.map(o => o.x)));
  assert.ok(Math.abs(starts[0] - starts[1]) < 1e-6, `left starts ${starts}`);

  const right = textOps(layoutMath(linesDoc('right', 'center', rows())));
  const rightRows = new Map();
  for (const op of right) rightRows.set(op.y.toFixed(3), [...(rightRows.get(op.y.toFixed(3)) || []), op]);
  const ends = [...rightRows.values()].map(r => Math.max(...r.map(o => o.x + 0.5)));
  // Compare rightmost glyph positions instead of guessed widths: the last
  // glyph has the same character ('1'/'7' differ), so compare box right edge.
  const layout = layoutMath(linesDoc('right', 'center', rows()));
  const boxes = (layout.containers || []).filter(c => c.path.length === 1 && c.path[0].row != null);
  assert.equal(boxes.length, 2, 'one container per line');
  const rightEdges = boxes.map(c => c.x + c.w);
  assert.ok(Math.abs(rightEdges[0] - rightEdges[1]) < 1e-6, `right edges ${rightEdges}`);
  assert.ok(ends.length >= 2);

  const centerLayout = layoutMath(linesDoc('center', 'center', rows()));
  const centerBoxes = (centerLayout.containers || []).filter(c => c.path.length === 1 && c.path[0].row != null);
  const centers = centerBoxes.map(c => c.x + c.w / 2);
  assert.ok(Math.abs(centers[0] - centers[1]) < 1e-6, `centres ${centers}`);
});

test('layout aligns lines at the first relation and at the decimal point', () => {
  const eqOps = textOps(layoutMath(linesDoc('at=', 'center', [
    chars('x=1'),
    chars('12x+3=7'),
  ])));
  const eqs = eqOps.filter(o => lineOf(o) === '=').map(o => o.x);
  assert.ok(eqs.length >= 2, `two relation signs: ${JSON.stringify(eqOps)}`);
  assert.ok(Math.abs(eqs[0] - eqs[1]) < 1e-6, `relation x ${eqs}`);

  const dotOps = textOps(layoutMath(linesDoc('at.', 'center', [
    chars('3.14'),
    chars('12.5'),
  ])));
  const dots = dotOps.filter(o => lineOf(o) === '.').map(o => o.x);
  assert.ok(dots.length >= 2, `two decimal points: ${JSON.stringify(dotOps)}`);
  assert.ok(Math.abs(dots[0] - dots[1]) < 1e-6, `decimal x ${dots}`);
});

test('vertical alignment places top, middle or bottom line on the containing baseline', () => {
  const rows = () => [chars('a'), chars('b'), chars('c')];
  for (const [valign, expected] of [['top', 'a'], ['center', 'b'], ['bottom', 'c']]) {
    const doc = {
      version: 1, type: 'math', style: 'display',
      children: [linesNode(rows(), { align: 'left', valign }), A.char('+'), A.char('q')],
    };
    const ops = textOps(layoutMath(doc));
    const marker = ops.find(o => lineOf(o) === expected);
    const outside = ops.find(o => lineOf(o) === 'q');
    assert.ok(marker, `${valign}: marker ${expected} present`);
    assert.ok(outside, `${valign}: outside char present`);
    assert.ok(Math.abs(marker.y - outside.y) < 1e-6, `${valign}: line ${expected} y ${marker.y} vs baseline ${outside.y}`);
  }
});

test('layout keeps an empty line with a visible box while editing', () => {
  const doc = linesDoc('left', 'center', [
    chars('x'),
    [],
  ]);
  const editing = layoutMath(doc, { editing: true });
  assert.ok((editing.ops || []).some(o => o.t === 'placeholder'), 'empty line draws a placeholder box');
  const finished = layoutMath(doc, { editing: false });
  assert.ok(!(finished.ops || []).some(o => o.t === 'placeholder'), 'finished picture has no placeholder');
  assert.ok(finished.d > editing.h * 0.5, 'second line grows the block below the first baseline');
});

test('SVG rendering includes every line and grows in height', () => {
  const two = renderMathSvg(linesDoc('at=', 'center', [
    A.textToNodes('x=1'),
    chars('y=2'),
  ]), { fontSize: 24 });
  const one = renderMathSvg({ version: 1, type: 'math', style: 'display', children: [linesNode([A.textToNodes('x=1')])] }, { fontSize: 24 });
  assert.ok(two.svg.includes('<svg'));
  assert.ok(two.layout.d > one.layout.d * 0.8, `depth ${two.layout.d} vs ${one.layout.d}`);
  const countGlyphs = svg => (svg.match(/<text /g) || []).length;
  assert.ok(countGlyphs(two.svg) >= countGlyphs(one.svg) + 3, 'both lines are drawn');
});

test('OMML puts stacked lines in one m:eqArr and round-trips to lines', () => {
  const doc = linesDoc('at=', 'center');
  const omml = toOmml(doc);
  assert.match(omml, /<m:eqArr>/);
  const eqArr = omml.slice(omml.indexOf('<m:eqArr>'), omml.indexOf('</m:eqArr>') + '</m:eqArr>'.length);
  assert.equal((eqArr.match(/<m:e>/g) || []).length, 2, eqArr);
  assert.ok(eqArr.includes('>x<') && eqArr.includes('>7<'), eqArr);
  const back = fromOmml(omml);
  const node = back.children[0];
  assert.equal(node.type, 'lines', `OMML round trip gave ${node.type}`);
  assert.equal(node.lines.length, 2);
  assert.equal(A.toPlainText(node.lines[0]), 'x=1');
  assert.equal(A.toPlainText(node.lines[1]), '12x+3=7');
  assert.equal(node.align, 'at=');
  const ppt = toPowerPointMath(doc);
  assert.match(ppt, /<a14:m /);
  assert.match(ppt, /<m:eqArr>/);
});


test('align at = ignores relation signs inside template slots', () => {
  const nested = {
    type: 'template', template: 'frac', props: { variant: 'bar' },
    slots: [[A.char('a', 'variable'), A.char('=', 'relation'), A.char('b', 'variable')], [A.char('2', 'number')]],
  };
  const doc = {
    version: 1, type: 'math', style: 'display',
    children: [linesNode([
      [nested, A.char('+', 'operator'), A.char('x', 'variable'), A.char('=', 'relation'), A.char('1', 'number')],
      [A.char('y', 'variable'), A.char('=', 'relation'), A.char('2', 'number')],
    ], { align: 'at=', valign: 'center' })],
  };
  const layout = layoutMath(doc);
  const ops = textOps(layout);
  const eqs = ops.filter(o => lineOf(o) === '=');
  assert.equal(eqs.length, 3, `expected fraction = plus two top-level =: ${JSON.stringify(eqs)}`);
  // The two top-level relation signs are aligned with each other; the
  // fraction's relation is not on the alignment column.
  const aligned = [];
  for (let i = 0; i < eqs.length; i++) {
    for (let j = i + 1; j < eqs.length; j++) {
      if (Math.abs(eqs[i].x - eqs[j].x) < 1e-6) aligned.push([eqs[i], eqs[j]]);
    }
  }
  assert.equal(aligned.length, 1, `one aligned pair expected: ${JSON.stringify(eqs)}`);
  const inner = eqs.find(o => !aligned[0].includes(o));
  assert.ok(Math.abs(inner.x - aligned[0][0].x) > 0.5, `fraction relation stays left: ${JSON.stringify(eqs)}`);
});

test('vertical alignment works inside a containing expression', () => {
  const lineRows = () => [chars('a'), chars('b'), chars('c')];
  for (const [valign, expected] of [['top', 'a'], ['center', 'b'], ['bottom', 'c']]) {
    const doc = {
      version: 1, type: 'math', style: 'inline',
      children: [A.char('q'), linesNode(lineRows(), { align: 'left', valign }), A.char('z')],
    };
    const ops = textOps(layoutMath(doc));
    const marker = ops.find(o => lineOf(o) === expected);
    const q = ops.find(o => lineOf(o) === 'q');
    assert.ok(marker && q, `${valign}: markers ${JSON.stringify(ops)}`);
    assert.ok(Math.abs(marker.y - q.y) < 1e-6, `${valign}: y ${marker.y} vs ${q.y}`);
  }
});


test('editor Format alignment commands update the document and undo restores it', () => {
  installDom();
  const mount = document.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  editor.setDoc(linesDoc('left', 'center'), { silent: true });
  for (const command of FORMAT_ALIGN_COMMANDS) {
    const startAlign = command.property === 'align' && command.value === 'left' ? 'right' : 'left';
    const startValign = command.property === 'valign' && command.value === 'top' ? 'bottom' : 'top';
    editor.setDoc(linesDoc(startAlign, startValign), { silent: true });
    const ok = editor.applyAlignment(command.id);
    assert.equal(ok, true, command.id);
    const node = editor.doc.children[0];
    if (command.property === 'align') {
      assert.equal(node.align, command.value, command.id);
      assert.equal(node.valign, startValign, command.id);
    } else {
      assert.equal(node.valign, command.value, command.id);
      assert.equal(node.align, startAlign, command.id);
    }
    editor.undo();
    assert.equal(editor.doc.children[0].align, startAlign, `${command.id} undo align`);
    assert.equal(editor.doc.children[0].valign, startValign, `${command.id} undo valign`);
  }
  editor.setDoc(linesDoc('left', 'center'), { silent: true });
  assert.equal(editor.applyAlignment('align-at-equals'), true);
  assert.match(editor.getLatex(), /\\begin\{aligned\}/);
  assert.equal(editor.applyAlignment('align-at-equals'), false, 'no change is not queued');
  assert.equal(editor.applyAlignment('not-a-command'), false);
});

test('empty lines and single-line blocks still produce valid payloads and SVG', () => {
  for (const rows of [[[]], [[], []], [chars('x')]]) {
    const doc = { version: 1, type: 'math', style: 'display', children: [linesNode(rows, { align: 'at.', valign: 'top' })] };
    const built = buildEquationObject(doc, { ...FIXED, });
    assert.equal(verifyEquationObject(JSON.stringify(built)).ok, true);
    const svg = renderMathSvg(doc, { fontSize: 24 });
    assert.ok(svg.layout.w > 0 && svg.layout.h + svg.layout.d > 0);
    assert.ok(svg.svg.includes('<svg'));
    const omml = toOmml(doc);
    assert.match(omml, /<m:eqArr>/);
  }
});
