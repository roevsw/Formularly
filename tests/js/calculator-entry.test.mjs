import test from 'node:test';
import assert from 'node:assert/strict';

import {
  normalizeEntry, insertAtSelection, backspaceEntry, deleteEntry, clearEntry,
  toggleSign, applyKey, applyKeys,
} from '../../app/js/core/calculator/entry.js';

test('entry normalization clamps selections and defaults to the end', () => {
  assert.deepEqual(normalizeEntry('abc'), { value: 'abc', selectionStart: 3, selectionEnd: 3 });
  assert.deepEqual(normalizeEntry({ value: 'abc', selectionStart: 1 }), { value: 'abc', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(normalizeEntry({ value: 'abc', selectionStart: -5, selectionEnd: 99 }), { value: 'abc', selectionStart: 0, selectionEnd: 3 });
  assert.deepEqual(normalizeEntry({ value: 'abc', selectionStart: 2, selectionEnd: 1 }), { value: 'abc', selectionStart: 2, selectionEnd: 2 });
  assert.deepEqual(normalizeEntry(null), { value: '', selectionStart: 0, selectionEnd: 0 });
  assert.deepEqual(normalizeEntry({ value: '12+34', selectionStart: 1.9, selectionEnd: 4.2 }), { value: '12+34', selectionStart: 1, selectionEnd: 4 });
});

test('insertion respects caret and replaces selections', () => {
  assert.deepEqual(
    insertAtSelection({ value: '2+4', selectionStart: 2, selectionEnd: 2 }, '×3'),
    { value: '2+×34', selectionStart: 4, selectionEnd: 4 },
  );
  assert.deepEqual(
    insertAtSelection({ value: '12+34', selectionStart: 1, selectionEnd: 4 }, '9'),
    { value: '194', selectionStart: 2, selectionEnd: 2 },
  );
  assert.deepEqual(insertAtSelection('', '7'), { value: '7', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(insertAtSelection('5', ''), { value: '5', selectionStart: 1, selectionEnd: 1 });
});

test('backspace and delete handle selections and surrogate pairs', () => {
  assert.deepEqual(backspaceEntry({ value: '123', selectionStart: 3 }), { value: '12', selectionStart: 2, selectionEnd: 2 });
  assert.deepEqual(backspaceEntry({ value: '123', selectionStart: 2, selectionEnd: 3 }), { value: '12', selectionStart: 2, selectionEnd: 2 });
  assert.deepEqual(backspaceEntry({ value: '123', selectionStart: 0 }), { value: '123', selectionStart: 0, selectionEnd: 0 });
  assert.deepEqual(deleteEntry({ value: '123', selectionStart: 1 }), { value: '13', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(deleteEntry({ value: '123', selectionStart: 1, selectionEnd: 2 }), { value: '13', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(deleteEntry({ value: '123', selectionStart: 3 }), { value: '123', selectionStart: 3, selectionEnd: 3 });
  // A supplementary-plane character is removed as one code point.
  assert.deepEqual(backspaceEntry({ value: 'a𝕏', selectionStart: 3 }), { value: 'a', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(deleteEntry({ value: '𝕏a', selectionStart: 0 }), { value: 'a', selectionStart: 0, selectionEnd: 0 });
  assert.deepEqual(clearEntry(), { value: '', selectionStart: 0, selectionEnd: 0 });
});

test('sign toggle keeps a single leading sign and adjusts the caret', () => {
  assert.deepEqual(toggleSign('5'), { value: '−5', selectionStart: 2, selectionEnd: 2 });
  assert.deepEqual(toggleSign('−5'), { value: '5', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(toggleSign('-5'), { value: '5', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(toggleSign('+2'), { value: '−2', selectionStart: 2, selectionEnd: 2 });
  assert.deepEqual(toggleSign('−x+1'), { value: 'x+1', selectionStart: 3, selectionEnd: 3 });
  assert.deepEqual(toggleSign(''), { value: '−', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(toggleSign('   '), { value: '−', selectionStart: 1, selectionEnd: 1 });
  assert.deepEqual(toggleSign({ value: '  3', selectionStart: 3 }), { value: '  −3', selectionStart: 4, selectionEnd: 4 });
  const toggled = toggleSign(toggleSign('sin(30)'));
  assert.equal(toggled.value, 'sin(30)');
  const selected = toggleSign({ value: 'ab', selectionStart: 0, selectionEnd: 2 });
  assert.deepEqual(selected, { value: '−ab', selectionStart: 1, selectionEnd: 3 });
});

test('applyKey inserts text, edits the buffer and reports unhandled actions', () => {
  let result = applyKey('digit-7', '');
  assert.deepEqual(result, { value: '7', selectionStart: 1, selectionEnd: 1, type: 'insert', keyId: 'digit-7', action: null, modeId: null, handled: true });

  result = applyKey('fn-sin', '');
  assert.equal(result.value, 'sin(');
  assert.equal(result.type, 'insert');
  assert.equal(applyKey('fn-sin', '', { format: 'latex' }).value, '\\sin(');
  assert.equal(applyKey('op-multiply', '2').value, '2×');
  assert.equal(applyKey('fn-ncr', '10').value, '10nCr(');

  result = applyKey('action-delete', '12');
  assert.deepEqual(result, { value: '1', selectionStart: 1, selectionEnd: 1, type: 'action', keyId: 'action-delete', action: 'delete', modeId: null, handled: true });
  result = applyKey('action-clear', '12+3');
  assert.deepEqual(result, { value: '', selectionStart: 0, selectionEnd: 0, type: 'action', keyId: 'action-clear', action: 'clear', modeId: null, handled: true });
  result = applyKey('action-sign', '12');
  assert.equal(result.value, '−12');
  assert.equal(result.handled, true);

  result = applyKey('action-equals', '1+1');
  assert.equal(result.type, 'action');
  assert.equal(result.action, 'evaluate');
  assert.equal(result.handled, false);
  assert.equal(result.value, '1+1');

  result = applyKey('mem-mplus', '5');
  assert.equal(result.action, 'memoryAdd');
  assert.equal(result.handled, false);
  assert.equal(result.value, '5');

  result = applyKey('mode-angle', '5');
  assert.equal(result.type, 'mode');
  assert.equal(result.modeId, 'angleUnit');
  assert.equal(result.action, 'cycle');
  assert.equal(result.handled, false);
  assert.equal(result.value, '5');

  result = applyKey('base-hex', 'FF');
  assert.equal(result.type, 'mode');
  assert.equal(result.modeId, 'baseMode');
  assert.equal(result.action, 'set');
  assert.equal(result.modeValue, 'hex');
  assert.equal(result.value, 'FF');

  assert.throws(() => applyKey('nope', ''), /Unknown keypad key/);
});

test('key sequences compose calculator expressions', () => {
  const arithmetic = applyKeys(['digit-2', 'op-plus', 'digit-3', 'op-multiply', 'digit-4'], '');
  assert.equal(arithmetic.value, '2+3×4');
  assert.equal(arithmetic.selectionStart, 5);
  assert.equal(arithmetic.results.length, 5);
  assert.ok(arithmetic.results.every(entry => entry.handled));

  const trig = applyKeys(['fn-sin', 'digit-3', 'digit-0', 'op-rparen'], '');
  assert.equal(trig.value, 'sin(30)');

  const withEvaluate = applyKeys(['digit-1', 'op-plus', 'digit-1', 'action-equals'], '');
  assert.equal(withEvaluate.value, '1+1');
  assert.equal(withEvaluate.results.at(-1).action, 'evaluate');
  assert.equal(withEvaluate.results.at(-1).handled, false);

  const latex = applyKeys(['fn-sqrt', 'digit-2', 'op-rparen'], '', { format: 'latex' });
  assert.equal(latex.value, '\\sqrt{2)');

  // Editing in the middle of an existing expression keeps the caret in place.
  const edited = applyKeys(['digit-9'], { value: '12+34', selectionStart: 1, selectionEnd: 4 });
  assert.equal(edited.value, '194');
  assert.equal(edited.selectionStart, 2);

  const sign = applyKeys(['action-sign', 'action-sign'], '7');
  assert.equal(sign.value, '7');
});
