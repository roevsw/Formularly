import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

import { setFontMetrics } from '../../app/js/core/metrics.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { plotEquations } from '../../app/js/core/graph.js';

setFontMetrics(JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8')));

test('standard functions round-trip as LaTeX commands, not \\operatorname', () => {
  const cases = [
    ['\\sin x', '\\sin x'],
    ['\\sin(x)', '\\sin(x)'],
    ['\\sin^2 x + \\cos^2 x = 1', '\\sin^{2}x+\\cos^{2}x=1'],
    ['\\sin\\theta', '\\sin\\theta'],
    ['\\ln x', '\\ln x'],
    ['\\log_{2} 8 = 3', '\\log_{2}8=3'],
    ['\\operatorname{sin}(x)', '\\sin(x)'],
    ['\\operatorname{tan} x', '\\tan x'],
    ['\\exp(x) + \\cosh(x)', '\\exp(x)+\\cosh(x)'],
    ['\\sin x \\cos x', '\\sin x\\cos x'],
    ['2\\sin x', '2\\sin x'],
    ['\\sin^{2} x + \\cos^2 x', '\\sin^{2}x+\\cos^{2}x'],
  ];
  for (const [src, expected] of cases) {
    const parsed = parseLatex(src);
    assert.deepEqual(parsed.warnings, [], src);
    const out = toLatex(parsed.doc);
    assert.equal(out, expected, src);
    assert.equal(toLatex(parseLatex(out).doc), out, `unstable serialisation for ${src}`);
    assert.ok(!/\\operatorname\{(sin|cos|tan|cot|sec|csc|sinh|cosh|tanh|ln|log|exp|arcsin|arccos|arctan)\}/.test(out), out);
  }
});

test('function names stay readable next to letters and symbols', () => {
  assert.equal(toLatex(parseLatex('\\sin x + \\cos y').doc), '\\sin x+\\cos y');
  assert.equal(toLatex(parseLatex('\\sin x\\cos x').doc), '\\sin x\\cos x');
  assert.equal(toLatex(parseLatex('\\sin\\pi x').doc), '\\sin\\pi x');
  assert.equal(toLatex(parseLatex('\\ln e^2').doc), '\\ln e^{2}');
  assert.equal(toLatex(parseLatex('\\sin(x)\\cos(x)').doc), '\\sin(x)\\cos(x)');
  // A control word followed by a delimiter or script needs no space.
  assert.equal(toLatex(parseLatex('\\sin\\left( x \\right)').doc), '\\sin\\left( x \\right)');
  assert.equal(toLatex(parseLatex('\\sin^2 x').doc), '\\sin^{2}x');
});

test('names that are not LaTeX operators keep their \\operatorname wrapper', () => {
  assert.equal(toLatex(parseLatex('\\operatorname{mean}(1,2)').doc), '\\operatorname{mean}(1,2)');
  assert.equal(toLatex(parseLatex('\\operatorname{rank}(A)').doc), '\\operatorname{rank}(A)');
  assert.equal(toLatex(parseLatex('\\operatorname{sgn}(x)').doc), '\\operatorname{sgn}(x)');
  assert.equal(toLatex(parseLatex('\\operatorname{nCr}(10,3)').doc), '\\operatorname{nCr}(10,3)');
});

test('graph title and legend labels are typeset with stroke-free text', () => {
  const g = plotEquations('y = x*sin(x)', { title: 'y = x*sin(x)' });
  assert.ok(g.svg.includes('class="eqe-graph-title"'), 'title rendered as maths group');
  assert.ok(g.svg.includes('data-latex="y = x \\cdot \\sin\\left(x\\right)"'), 'title keeps its LaTeX source');
  assert.ok(!g.svg.includes('>y = x*sin(x)<'), 'raw input is not drawn as the title');
  assert.ok(g.svg.includes('class="eqe-graph-legend-label"'), 'legend label rendered as maths group');
  assert.ok(g.svg.includes('data-latex="y = x \\cdot \\sin\\left(x\\right)"'));
  // No text node may be outlined by a host stylesheet rule such as svg { stroke: currentColor }.
  const texts = [...g.svg.matchAll(/<text\b[^>]*>/g)].map(m => m[0]);
  assert.ok(texts.length >= 8, `expected tick labels and maths glyphs, got ${texts.length}`);
  for (const tag of texts) assert.ok(tag.includes('stroke="none"'), tag.slice(0, 120));
  // The tick numbers remain plain numeral labels.
  assert.ok(g.svg.includes('>-10</text>'), 'x tick labels stay text');
  // Curves and legend key lines keep their coloured strokes.
  assert.ok(g.svg.includes('stroke="#2563eb"'));
  assert.ok(g.svg.includes('stroke-width="1"'));
});

test('multi-curve graphs typeset every legend entry', () => {
  const g = plotEquations('y = sin(x), y = cos(x)', { title: 'y = sin(x), y = cos(x)' });
  const labels = [...g.svg.matchAll(/class="eqe-graph-legend-label" data-latex="([^"]*)"/g)].map(m => m[1]);
  assert.deepEqual(labels, ['y = \\sin\\left(x\\right)', 'y = \\cos\\left(x\\right)']);
  assert.ok(g.svg.includes('class="eqe-graph-title"'));
});

test('implicit and polar curves still render a legend', () => {
  const circle = plotEquations('x^2 + y^2 = 25');
  assert.ok(circle.svg.includes('class="eqe-graph-svg"'));
  const mixed = plotEquations('x^2 + y^2 = 25, y = 2x');
  const labels = [...mixed.svg.matchAll(/class="eqe-graph-legend-label" data-latex="([^"]*)"/g)].map(m => m[1]);
  assert.deepEqual(labels, ['x^{2} + y^{2} = 25', 'y = 2 x']);
  const rose = plotEquations('r = 2 cos(3 theta)', { xmin: -3, xmax: 3, title: 'r = 2 cos(3 theta)' });
  assert.ok(rose.svg.includes('data-latex="r = 2 \\cos\\left(3 \\theta \\right)"'));
});

test('graph wrapper stylesheet overrides the icon outline rule', () => {
  const css = fs.readFileSync(path.join(ROOT, 'app/styles/main.css'), 'utf8');
  const rule = /\.graph-wrap\s*>\s*svg\s*\{([^}]*)\}/.exec(css);
  assert.ok(rule, 'graph wrapper rule exists');
  assert.match(rule[1], /stroke:\s*none/);
});
