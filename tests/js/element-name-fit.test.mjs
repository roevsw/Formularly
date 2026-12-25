/**
 * Element names in the periodic table are never cut off: a name wider than its
 * cell is set smaller on one line; only if it still does not fit at the
 * smallest size does it wrap. The test DOM has no layout, so each name is a
 * stand-in whose width follows its font size.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { fitElementNames, NAME_MIN_PX } from '../../app/js/ui/element-picker.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

// A stand-in .ep-name span: text width = characters × 0.55 × font size.
function fakeName(text, cellWidth, { hidden = false } = {}) {
  const classes = new Set(['ep-name']);
  const node = {
    textContent: text,
    style: { fontSize: '' },
    classList: {
      add: c => classes.add(c),
      remove: c => classes.delete(c),
      contains: c => classes.has(c),
    },
    get clientWidth() { return hidden ? 0 : cellWidth; },
    get scrollWidth() {
      if (hidden) return 0;
      const size = parseFloat(this.style.fontSize) || 7;
      const oneLine = text.length * 0.55 * size;
      // Wrapped text fits the cell width by breaking anywhere.
      return classes.has('ep-name-wrap') ? Math.min(oneLine, cellWidth) : oneLine;
    },
    ownerDocument: { defaultView: { getComputedStyle: () => ({ fontSize: '7px' }) } },
  };
  return node;
}
const rootOf = names => ({ querySelectorAll: sel => (sel === '.ep-name' ? names : []) });

test('names that fit keep the normal size', () => {
  const iron = fakeName('Iron', 42);
  const result = fitElementNames(rootOf([iron]));
  assert.equal(iron.style.fontSize, '');
  assert.equal(iron.classList.contains('ep-name-wrap'), false);
  assert.deepEqual(result, { fitted: 0, wrapped: 0 });
});

test('a long name is set smaller on one line until it fits', () => {
  const pr = fakeName('Praseodymium', 42); // 12 × 0.55 × 7 = 46.2 px at 7 px
  const result = fitElementNames(rootOf([pr]));
  const size = parseFloat(pr.style.fontSize);
  assert.ok(size < 7 && size >= NAME_MIN_PX, `size ${size}`);
  assert.ok(pr.scrollWidth <= pr.clientWidth, `${pr.scrollWidth} > ${pr.clientWidth}`);
  assert.equal(pr.classList.contains('ep-name-wrap'), false);
  assert.deepEqual(result, { fitted: 1, wrapped: 0 });
});

test('a name too long even at the smallest size wraps instead of being cut', () => {
  const long = fakeName('Rutherfordium', 20); // 13 × 0.55 × 5 = 35.75 px > 20 px
  const result = fitElementNames(rootOf([long]));
  assert.equal(parseFloat(long.style.fontSize), NAME_MIN_PX);
  assert.equal(long.classList.contains('ep-name-wrap'), true);
  assert.deepEqual(result, { fitted: 1, wrapped: 1 });
});

test('refitting after the cell grows restores the normal size', () => {
  let width = 42;
  const pr = fakeName('Praseodymium', 0);
  Object.defineProperty(pr, 'clientWidth', { get: () => width });
  fitElementNames(rootOf([pr]));
  assert.ok(pr.style.fontSize);
  width = 80;
  fitElementNames(rootOf([pr]));
  assert.equal(pr.style.fontSize, '');
});

test('hidden names (narrow and compact layouts) are left alone', () => {
  const hidden = fakeName('Praseodymium', 42, { hidden: true });
  assert.deepEqual(fitElementNames(rootOf([hidden])), { fitted: 0, wrapped: 0 });
  assert.equal(hidden.style.fontSize, '');
});

test('the name style never cuts names off with an ellipsis', () => {
  const css = fs.readFileSync(path.join(ROOT, 'app/styles/element-picker.css'), 'utf8');
  const rule = css.match(/\n\.ep-name \{[^}]*\}/);
  assert.ok(rule, '.ep-name rule present');
  assert.doesNotMatch(rule[0], /text-overflow|overflow:\s*hidden/);
  assert.match(css, /\.ep-name\.ep-name-wrap \{[^}]*white-space:\s*normal/);
});

test('the selected element stays readable when the active filter excludes it', () => {
  const css = fs.readFileSync(path.join(ROOT, 'app/styles/element-picker.css'), 'utf8');
  // Not faded with the other non-matching elements.
  assert.match(css, /\n\.ep-el\.is-selected\[data-match="false"\] \{[^}]*opacity:\s*1/);
  // In high contrast it keeps the selected colours, after the non-matching rule
  // (which would otherwise give it the unselected background under selected text).
  const noMatch = css.indexOf('html[data-contrast="high"] .ep .ep-el[data-match="false"] {');
  const keep = css.indexOf('html[data-contrast="high"] .ep .ep-el.is-selected[data-match="false"] {');
  assert.ok(noMatch > 0 && keep > noMatch, `rule order ${noMatch} < ${keep}`);
  const rule = css.slice(keep, css.indexOf('}', keep));
  assert.match(rule, /background:\s*var\(--ep-primary\)/);
  assert.match(rule, /color:\s*var\(--ep-on-primary\)/);
});