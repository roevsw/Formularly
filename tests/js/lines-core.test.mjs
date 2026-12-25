import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));

import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { renderMathSvg, renderLayoutSvg } from '../../app/js/core/render.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { toOmml, fromOmml, toPowerPointMath } from '../../app/js/core/omml.js';
import { toMathML } from '../../app/js/core/mathml.js';
import { buildEquationObject, verifyEquationObject, semanticHash, canonicalJson } from '../../app/js/core/equation-object.js';

setFontMetrics(metrics);

const ch = (v, role) => A.char(v, role);
const text = s => A.textToNodes(s, 'variable');
const linesNode = (lines, opts = {}) => ({ type: 'lines', lines, ...opts });
const linesDoc = (lines, opts = {}) => A.createMath([linesNode(lines, opts)]);

function lineContainers(layout) {
  const out = [];
  for (const c of layout.containers || []) {
    if (c.path.length === 1 && c.path[0].nodeIndex === 0 && c.path[0].row != null) out[c.path[0].row] = c;
  }
  return out;
}

function opsByRow(layout) {
  const rows = new Map();
  const hits = (layout.hits || []).filter(h => h.path.length === 1 && h.path[0].row != null);
  const bands = new Map();
  for (const h of hits) {
    const row = h.path[0].row;
    if (!bands.has(row)) bands.set(row, { top: Infinity, bottom: -Infinity });
    bands.get(row).top = Math.min(bands.get(row).top, h.yTop);
    bands.get(row).bottom = Math.max(bands.get(row).bottom, h.yBottom);
  }
  for (const op of layout.ops || []) {
    if (op.t !== 'text') continue;
    let match = null;
    for (const [row, band] of bands) {
      if (op.y >= band.top - 1e-6 && op.y <= band.bottom + 1e-6) { match = row; break; }
    }
    if (match != null) {
      if (!rows.has(match)) rows.set(match, []);
      rows.get(match).push(op);
    }
  }
  return rows;
}

test('lines nodes normalize losslessly and expose editable line containers', () => {
  const raw = {
    type: 'lines',
    align: 'at=',
    props: { colourHint: 'x', valign: 'bottom' },
    lines: [
      [ch('x'), ch('=', 'relation'), ch('1')],
      [],
      [ch('y')],
    ],
  };
  const doc = A.normalizeMath({ type: 'math', children: [raw] });
  const node = doc.children[0];
  assert.equal(node.type, 'lines');
  assert.equal(node.align, 'at=');
  assert.equal(node.valign, 'bottom');
  assert.deepEqual(node.props, { colourHint: 'x' });
  assert.equal(node.lines.length, 3);
  assert.equal(node.lines[1].length, 0);
  assert.equal(A.validateAst(doc).ok, true);
  assert.equal(A.toPlainText(doc), 'x=1\n\ny');
  assert.equal(A.nodeChildren(node).length, 4);
  const containers = A.editableContainers(doc);
  const lineContainersOnly = containers.filter(c => c.kind === 'row');
  assert.equal(lineContainersOnly.length, 3);
  assert.deepEqual(lineContainersOnly.map(c => c.path), [
    [{ nodeIndex: 0, row: 0 }], [{ nodeIndex: 0, row: 1 }], [{ nodeIndex: 0, row: 2 }],
  ]);
  assert.equal(A.resolveContainer(doc, [{ nodeIndex: 0, row: 1 }]).length, 0);
  assert.equal(A.resolveContainer(doc, [{ nodeIndex: 0, row: 2 }]).length, 1);
  // Normalizing an already normalized tree is a no-op, and canonical JSON is stable.
  assert.equal(A.canonicalJson(A.normalizeMath(doc)), A.canonicalJson(doc));
  // An empty lines node always keeps one empty line; missing lines are rejected.
  assert.equal(A.normalizeNode({ type: 'lines', lines: [] }).lines.length, 1);
  assert.equal(A.validateAst({ version: 1, type: 'math', style: 'display', children: [{ type: 'lines' }] }).ok, false);
  // Unknown alignment values fall back to the documented defaults.
  assert.equal(A.normalizeNode({ type: 'lines', lines: [[]], align: 'sideways' }).align, 'left');
  assert.equal(A.normalizeNode({ type: 'lines', lines: [[]], valign: 'middle' }).valign, 'center');
});

test('layout stacks lines and aligns them left, center, right and at anchors', () => {
  const sample = ['x=1.5', 'yy=22.25', 'z'];
  const layoutFor = align => layoutMath(linesDoc(sample.map(text), { align }), { editing: true, fontSize: 32 });

  const left = layoutFor('left');
  const leftC = lineContainers(left);
  assert.equal(leftC.length, 3);
  for (const c of leftC) assert.ok(Math.abs(c.x) < 1e-9, `left x ${c.x}`);

  const center = layoutFor('center');
  const centerC = lineContainers(center);
  const centreXs = centerC.map(c => c.x + c.w / 2);
  const width = Math.max(...centerC.map(c => c.w));
  for (const x of centreXs) assert.ok(Math.abs(x - width / 2) < 1e-6, `centre ${x} vs ${width / 2}`);
  assert.ok(centerC[0].x > 0 && centerC[2].x > 0);

  const right = layoutFor('right');
  const rightC = lineContainers(right);
  const rightEdges = rightC.map(c => c.x + c.w);
  for (const edge of rightEdges) assert.ok(Math.abs(edge - width) < 1e-6, `right ${edge} vs ${width}`);
  assert.ok(rightC[0].x > 0 && rightC[2].x > 0);

  const atEq = layoutFor('at=');
  const eqOps = atEq.ops.filter(o => o.t === 'text' && o.text === '=');
  assert.equal(eqOps.length, 2);
  assert.ok(Math.abs(eqOps[0].x - eqOps[1].x) < 1e-6, `equals ${eqOps[0].x} ${eqOps[1].x}`);
  const eqC = lineContainers(atEq);
  assert.ok(Math.abs(eqC[2].x) < 1e-9, 'line without a relation stays at the left edge');

  const atDot = layoutFor('at.');
  const dots = atDot.ops.filter(o => o.t === 'text' && o.text === '.');
  assert.equal(dots.length, 2);
  assert.ok(Math.abs(dots[0].x - dots[1].x) < 1e-6, `dots ${dots[0].x} ${dots[1].x}`);
  assert.ok(Math.abs(lineContainers(atDot)[2].x) < 1e-9);

  // Each line keeps its own container and caret hits for every offset.
  for (const layout of [left, center, right, atEq, atDot]) {
    const rows = layout.hits.filter(h => h.path.length === 1 && h.path[0].row != null);
    for (let r = 0; r < 3; r++) {
      const rowHits = rows.filter(h => h.path[0].row === r);
      assert.equal(rowHits.length, sample[r].length + 1, `row ${r} hits`);
      assert.deepEqual(rowHits.map(h => h.offset), Array.from({ length: sample[r].length + 1 }, (_, i) => i));
      for (const h of rowHits) assert.ok(h.yTop < h.yBottom);
    }
    const band0 = rows.filter(h => h.path[0].row === 0)[0];
    const band1 = rows.filter(h => h.path[0].row === 1)[0];
    const band2 = rows.filter(h => h.path[0].row === 2)[0];
    assert.ok(band1.yTop > band0.yBottom - 1e-6);
    assert.ok(band2.yTop > band1.yBottom - 1e-6);
  }
});

test('layout vertical alignment places the chosen line on the baseline', () => {
  const lines = [text('x'), text('y+1'), text('z')];
  const rowsY = layout => {
    const rows = opsByRow(layout);
    return [0, 1, 2].map(r => rows.get(r)[0].y);
  };
  const top = layoutMath(linesDoc(lines, { align: 'left', valign: 'top' }), { editing: true, fontSize: 32 });
  const topY = rowsY(top);
  assert.ok(Math.abs(topY[0]) < 1e-9 && topY[1] > 0 && topY[2] > topY[1]);

  const center = layoutMath(linesDoc(lines, { align: 'left', valign: 'center' }), { editing: true, fontSize: 32 });
  const centerY = rowsY(center);
  assert.ok(centerY[0] < 0 && Math.abs(centerY[1]) < 1e-9 && centerY[2] > 0);

  const bottom = layoutMath(linesDoc(lines, { align: 'left', valign: 'bottom' }), { editing: true, fontSize: 32 });
  const bottomY = rowsY(bottom);
  assert.ok(bottomY[0] < bottomY[1] && bottomY[1] < bottomY[2] && Math.abs(bottomY[2]) < 1e-9);

  // Even line counts centre the bounding box on the baseline.
  const even = layoutMath(linesDoc([text('x'), text('y'), text('z'), text('w')], { align: 'left', valign: 'center' }), { editing: true, fontSize: 32 });
  assert.ok(Math.abs(even.h - even.d) < 1e-6, `even centre h=${even.h} d=${even.d}`);
});

test('empty lines keep a visible placeholder box and caret geometry', () => {
  const doc = linesDoc([[ch('x')], []], { align: 'left' });
  const layout = layoutMath(doc, { editing: true, fontSize: 32 });
  const placeholders = layout.ops.filter(o => o.t === 'placeholder');
  assert.ok(placeholders.length >= 1);
  const containers = lineContainers(layout);
  assert.ok(containers[1].empty);
  assert.ok(Math.abs(containers[1].w - 0.42) < 1e-6);
  const row1Hits = layout.hits.filter(h => h.path.length === 1 && h.path[0].row === 1);
  assert.equal(row1Hits.length, 1);
  assert.equal(row1Hits[0].offset, 0);
  assert.ok(row1Hits[0].yTop < row1Hits[0].yBottom);
  const svg = renderLayoutSvg(layout, { pxPerEm: 32, padding: 0.35, editing: true });
  assert.ok(svg.includes('eqe-placeholder-rect'));
});

test('editor and picture SVG render every line of a stacked equation', () => {
  const doc = linesDoc([text('x=1'), text('y=2')], { align: 'at=' });
  const rendered = renderMathSvg(doc, { fontSize: 24 });
  assert.ok(rendered.svg.includes('viewBox='));
  assert.ok(rendered.svg.includes('>1<') && rendered.svg.includes('>2<'));
  const single = renderMathSvg(linesDoc([text('x=1')], { align: 'left' }), { fontSize: 24 });
  assert.ok(rendered.height + rendered.depth > (single.height + single.depth) * 1.5, 'two lines are taller than one');
  const editorSvg = renderLayoutSvg(layoutMath(doc, { editing: true, fontSize: 32 }), { pxPerEm: 32, padding: 0.35, editing: true, className: 'eqe-editor-svg' });
  assert.ok(editorSvg.includes('eqe-editor-svg'));
});

test('LaTeX parses and serializes stacked lines with alignment', () => {
  const gathered = parseLatex('\\begin{gathered} a=1 \\\\ b=2 \\end{gathered}').doc;
  assert.equal(gathered.children[0].type, 'lines');
  assert.equal(gathered.children[0].align, 'center');
  assert.equal(toLatex(gathered), '\\begin{gathered} a=1 \\\\ b=2 \\end{gathered}');

  const multline = parseLatex('\\begin{multline} a \\\\ b \\end{multline}').doc;
  assert.equal(multline.children[0].type, 'lines');
  assert.equal(multline.children[0].align, 'left');
  assert.equal(toLatex(multline), '\\begin{array}{l} a \\\\ b \\end{array}');

  const singleArray = parseLatex('\\begin{array}{r} a \\\\ b \\end{array}').doc;
  assert.equal(singleArray.children[0].type, 'lines');
  assert.equal(singleArray.children[0].align, 'right');
  const multiArray = parseLatex('\\begin{array}{cc|c} a & b & c \\\\ d & e & f \\end{array}').doc;
  assert.equal(multiArray.children[0].type, 'matrix');
  const aligned = parseLatex('\\begin{aligned} x &= 1 \\\\ y &= 2 \\end{aligned}').doc;
  assert.equal(aligned.children[0].type, 'lines');
  assert.equal(aligned.children[0].align, 'at=');
  assert.equal(aligned.children[0].props.env, 'aligned');
  assert.equal(toLatex(aligned), '\\begin{aligned} x & =1 \\\\ y & =2 \\end{aligned}');

  for (const align of ['left', 'center', 'right', 'at=', 'at.']) {
    const doc = linesDoc([text('x=1.5'), text('y+2=10.25'), text('z=3')], { align });
    const out = toLatex(doc);
    const back = parseLatex(out).doc;
    assert.equal(toLatex(back), out, `LaTeX round-trip ${align}: ${out}`);
    const layout = layoutMath(back, { fontSize: 24 });
    assert.ok(layout.w > 0 && layout.h > 0, `layout after LaTeX parse ${align}`);
  }
  const atDoc = linesDoc([text('x=1'), text('y=2')], { align: 'at=' });
  assert.match(toLatex(atDoc), /&/);
});

test('OMML emits an equation array and comes back as lines with alignment', () => {
  for (const align of ['left', 'center', 'right', 'at=', 'at.']) {
    for (const valign of ['top', 'center', 'bottom']) {
      const doc = linesDoc([text('x=1.5'), text('y+2=10.25')], { align, valign });
      const xml = toOmml(doc, { display: true });
      assert.ok(xml.includes('<m:eqArr>'), `eqArr ${align}`);
      assert.ok(xml.includes('<m:baseJc m:val="' + valign + '"/>'), `baseJc ${align}/${valign}`);
      if (align === 'at=' || align === 'at.') assert.ok(xml.includes('&amp;'), `alignment mark ${align}`);
      const back = fromOmml(xml);
      const node = back.children[0];
      assert.equal(node.type, 'lines', `round-trip type ${align}/${valign}`);
      assert.equal(node.align, align, `align ${align}/${valign}`);
      assert.equal(node.valign, valign, `valign ${align}/${valign}`);
      assert.equal(A.toPlainText(node), 'x=1.5\ny+2=10.25');
    }
  }
  const ppt = toPowerPointMath(linesDoc([text('x=1'), text('y=2')], { align: 'center' }));
  assert.ok(ppt.includes('a14:m') && ppt.includes('<m:eqArr>'));
  // A cases template keeps its rows through the equation-array path.
  const casesDoc = A.createMath([A.template('cases', [[text('x')], [text('y')]], { left: '{', right: '' })]);
  const casesBack = fromOmml(toOmml(casesDoc, { display: true }));
  assert.equal(casesBack.children[0].template, 'cases');
  assert.equal(casesBack.children[0].slots.length, 2);
  assert.equal(A.toPlainText(casesBack), 'xy');
});

test('MathML serializes stacked lines with alignment columns', () => {
  const ml = toMathML(linesDoc([text('x=1'), text('y=2')], { align: 'at=' }));
  assert.ok(ml.includes('<mtable'));
  assert.ok(ml.includes('columnalign="right left"'));
  assert.ok(ml.includes('<mtd>'));
  const mlRight = toMathML(linesDoc([text('x=1'), text('y=2')], { align: 'right' }));
  assert.ok(mlRight.includes('columnalign="right"'));
});

test('equation payload round-trips lines losslessly with valid hashes', () => {
  const doc = linesDoc([text('x=1'), text('y=2')], { align: 'at=', valign: 'bottom' });
  const obj = buildEquationObject(doc, { fontSize: 14, dpi: 300, id: 'eq_0123456789AB', now: '2026-01-02T03:04:05Z' });
  assert.equal(obj.ast.children[0].type, 'lines');
  assert.equal(obj.ast.children[0].align, 'at=');
  assert.equal(obj.ast.children[0].valign, 'bottom');
  assert.equal(verifyEquationObject(obj).ok, true, JSON.stringify(verifyEquationObject(obj).errors));
  assert.equal(verifyEquationObject(JSON.parse(JSON.stringify(obj))).ok, true);
  assert.equal(canonicalJson(JSON.parse(JSON.stringify(obj))), canonicalJson(obj));
  assert.ok(obj.render.height_pt > 14, 'two lines render taller than one line');
  const other = buildEquationObject(linesDoc([text('x=1'), text('y=2')], { align: 'right', valign: 'bottom' }), { fontSize: 14, dpi: 300, id: 'eq_0123456789AB', now: '2026-01-02T03:04:05Z' });
  assert.notEqual(semanticHash(obj.ast), semanticHash(other.ast), 'alignment is part of the semantic record');
  const oneLine = buildEquationObject(linesDoc([text('x=1')], { align: 'left' }), { fontSize: 14, dpi: 300, id: 'eq_0123456789AC', now: '2026-01-02T03:04:05Z' });
  assert.ok(obj.render.height_pt > oneLine.render.height_pt);
});
