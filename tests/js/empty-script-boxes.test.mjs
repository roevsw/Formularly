import test from 'node:test';
import assert from 'node:assert/strict';
import * as A from '../../app/js/core/ast.js';
import { renderMathSvg } from '../../app/js/core/render.js';

// Sub + superscript on an empty base: while editing, the script boxes stand
// beside the base box, never on top of it.

function placeholders(node) {
  const { svg } = renderMathSvg({ type: 'math', children: [node] }, { fontSize: 32, editing: true });
  return [...svg.matchAll(/<rect[^>]*class="eqe-placeholder-rect"[^>]*>/g)].map((m) => {
    const get = (k) => Number((m[0].match(new RegExp(`\\b${k}="([-\\d.]+)"`)) || [])[1]);
    return { x: get('x'), y: get('y'), w: get('width'), h: get('height') };
  });
}

test('empty base with sub and sup: the script boxes start right of the base box', () => {
  const boxes = placeholders(A.template('scripts', [[], [], []], { hasSub: true, hasSup: true }));
  assert.equal(boxes.length, 3);
  const [base, ...scripts] = [...boxes].sort((a, b) => a.x - b.x || b.h - a.h);
  for (const script of scripts) {
    assert.ok(script.x >= base.x + base.w + 1, `script box at ${script.x} overlaps the base box ending at ${base.x + base.w}`);
  }
});

test('empty base with only a subscript or only a superscript stands clear too', () => {
  for (const flags of [{ hasSub: true }, { hasSup: true }]) {
    const boxes = placeholders(A.template('scripts', [[], [], []], flags));
    assert.equal(boxes.length, 2, JSON.stringify(flags));
    const [base, script] = [...boxes].sort((a, b) => a.x - b.x);
    assert.ok(script.x >= base.x + base.w + 1, JSON.stringify(flags));
  }
});

test('a real base keeps its scripts where they were', () => {
  const node = A.template('scripts', [[{ type: 'symbol', value: 'x' }], [], []], { hasSub: true, hasSup: true });
  const boxes = placeholders(node);
  assert.equal(boxes.length, 2);
  for (const box of boxes) assert.ok(Math.abs(box.x - 14.4) < 0.2, `script box moved to ${box.x}`);
});

test('finished output (not editing) draws no boxes for an empty base', () => {
  const node = A.template('scripts', [[], [{ type: 'char', value: 'n' }], []], { hasSub: true });
  const { svg } = renderMathSvg({ type: 'math', children: [node] }, { fontSize: 32, editing: false });
  assert.equal((svg.match(/eqe-placeholder-rect/g) || []).length, 0);
});
