import test from 'node:test';
import assert from 'node:assert/strict';
import { insertAtCaret, setupCalculatorA11y } from '../../app/js/ui/calculator-a11y.js';

function fakeInput(value, start, end = start) {
  return {
    value,
    selectionStart: start,
    selectionEnd: end,
    events: [],
    setRangeText(text, from, to, mode) {
      this.value = this.value.slice(0, from) + text + this.value.slice(to);
      this.selectionStart = this.selectionEnd = from + text.length;
      this.mode = mode;
    },
    dispatchEvent(event) {
      this.events.push(event.type);
      return true;
    },
  };
}

test('insertAtCaret inserts at the caret and replaces a selection', () => {
  const field = fakeInput('12', 1);
  assert.equal(insertAtCaret(field, '+'), true);
  assert.equal(field.value, '1+2');
  assert.equal(field.selectionStart, 2);
  assert.deepEqual(field.events, ['input']);

  const selected = fakeInput('1234', 1, 3);
  assert.equal(insertAtCaret(selected, 'x'), true);
  assert.equal(selected.value, '1x4');
  assert.equal(selected.selectionStart, 2);

  const atEnd = fakeInput('5', 1);
  assert.equal(insertAtCaret(atEnd, '0'), true);
  assert.equal(atEnd.value, '50');

  assert.equal(insertAtCaret(null, '1'), false);
  assert.equal(insertAtCaret({}, '1'), false);
});

test('insertAtCaret appends to contenteditable elements', () => {
  const editable = {
    isContentEditable: true,
    textContent: 'x+',
    events: [],
    dispatchEvent(event) { this.events.push(event.type); return true; },
  };
  assert.equal(insertAtCaret(editable, '1'), true);
  assert.equal(editable.textContent, 'x+1');
  assert.deepEqual(editable.events, ['input']);
});

test('setupCalculatorA11y validates its panel argument', () => {
  assert.throws(() => setupCalculatorA11y({}), TypeError);
});
