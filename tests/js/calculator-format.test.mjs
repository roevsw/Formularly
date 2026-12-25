import test from 'node:test';
import assert from 'node:assert/strict';

import {
  ANGLE_LABELS,
  DEFAULT_SETTINGS,
  MAX_DIGITS,
  CalculatorTapeStore,
  buildInsertPayload,
  clampDigits,
  formatEntryTime,
  formatRational,
  formatRationalLatex,
  formatValue,
  normalizeAngleMode,
  normalizeResult,
  parseRational,
  prettyNumberText,
  rationalToLatex,
  rationalToString,
  resultViews,
  sanitizeSettings,
} from '../../app/js/core/calculator-format.js';

import {
  ansLabel,
  createCalculatorTape,
  escapeHtml,
  renderAnswersStrip,
  renderHistoryEmpty,
  renderHistoryItem,
  renderHistoryList,
  renderResultCard,
  renderShellMarkup,
  renderTapeMarkup,
  subscriptNumber,
} from '../../app/js/ui/calculator-tape.js';

const R = text => parseRational(text);
const fmt = (text, opts) => formatRational(R(text), opts);

class MemoryStorage {
  constructor(initial = {}) {
    this.map = new Map(Object.entries(initial));
    this.failWrites = false;
  }
  getItem(key) { return this.map.has(key) ? this.map.get(key) : null; }
  setItem(key, value) {
    if (this.failWrites) throw new Error('quota exceeded');
    this.map.set(key, String(value));
  }
  removeItem(key) { this.map.delete(key); }
  snapshot() { return Object.fromEntries(this.map); }
}

// ---------------------------------------------------------------------------
// Rational parsing
// ---------------------------------------------------------------------------

test('parseRational reads integers, decimals, fractions and scientific notation exactly', () => {
  assert.deepEqual(R('42'), { n: 42n, d: 1n });
  assert.deepEqual(R('0.1'), { n: 1n, d: 10n });
  assert.deepEqual(R('3/10'), { n: 3n, d: 10n });
  assert.deepEqual(R('6/12'), { n: 1n, d: 2n });
  assert.deepEqual(R('-3/4'), { n: -3n, d: 4n });
  assert.deepEqual(R('−1/2'), { n: -1n, d: 2n }, 'Unicode minus');
  assert.deepEqual(R('1.5e-3'), { n: 3n, d: 2000n });
  assert.deepEqual(R('2.5E+3'), { n: 2500n, d: 1n });
  assert.deepEqual(R('2×10^3'), { n: 2000n, d: 1n });
  assert.deepEqual(R('1.25*10^-2'), { n: 1n, d: 80n });
  assert.deepEqual(R('.5'), { n: 1n, d: 2n });
  assert.deepEqual(R('5.'), { n: 5n, d: 1n });
  assert.deepEqual(R('+7'), { n: 7n, d: 1n });
  assert.deepEqual(R('00012'), { n: 12n, d: 1n });
  assert.deepEqual(R('-0'), { n: 0n, d: 1n });
  assert.deepEqual(R(0.5), { n: 1n, d: 2n });
  assert.deepEqual(R(12n), { n: 12n, d: 1n });
  assert.deepEqual(R({ n: -2n, d: -4n }), { n: 1n, d: 2n });
  assert.deepEqual(R('0.1/0.2'), { n: 1n, d: 2n });
});

test('parseRational rejects symbolic or malformed input', () => {
  for (const bad of [null, undefined, '', '   ', 'π', '√2', 'x = 2, 3', '1/0', 'abc', '1//2', '--3', 'e5', '1e', NaN, Infinity, -Infinity]) {
    assert.equal(parseRational(bad), null, `expected null for ${String(bad)}`);
  }
});

test('rationalToString and rationalToLatex keep canonical forms', () => {
  assert.equal(rationalToString(R('6/8')), '3/4');
  assert.equal(rationalToString(R('4/2')), '2');
  assert.equal(rationalToString(R('-3/4')), '-3/4');
  assert.equal(rationalToLatex(R('3/4')), '\\frac{3}{4}');
  assert.equal(rationalToLatex(R('-3/4')), '-\\frac{3}{4}');
  assert.equal(rationalToLatex(R('5')), '5');
});

// ---------------------------------------------------------------------------
// Decimal formatting
// ---------------------------------------------------------------------------

test('normal format uses significant digits and never leaks floating-point artefacts', () => {
  assert.equal(fmt('1/2'), '0.5');
  assert.equal(fmt('1/3'), '0.3333333333');
  assert.equal(fmt('1/3', { digits: 5 }), '0.33333');
  assert.equal(fmt('2/3', { digits: 5 }), '0.66667');
  assert.equal(fmt('1/7', { digits: 10 }), '0.1428571429');
  assert.equal(fmt('3/10', { digits: 15 }), '0.3');
  assert.equal(fmt('1/8'), '0.125');
  assert.equal(fmt('-1/3', { digits: 5 }), '-0.33333');
  assert.equal(fmt('42'), '42');
  assert.equal(fmt('0'), '0');
  assert.equal(fmt('100000000000000000000'), '100000000000000000000');
  assert.equal(fmt('999999', { digits: 3 }), '1000000');
  assert.equal(fmt('999.5', { digits: 3 }), '1000');
  assert.equal(fmt('0.0999', { digits: 2 }), '0.1');
  assert.equal(fmt('12345.678', { digits: 4 }), '12350');
  assert.equal(fmt('0.0001234', { digits: 3 }), '0.000123');
  assert.equal(fmt('1/3', { digits: 15 }), '0.333333333333333');
  // 0.1 + 0.2 = 3/10 in exact arithmetic
  assert.equal(fmt('3/10'), '0.3');
  assert.notEqual(fmt('3/10'), '0.30000000000000004');
});

test('scientific format normalises to one digit before the point', () => {
  assert.equal(fmt('12345.678', { format: 'scientific', digits: 4 }), '1.235e+4');
  assert.equal(fmt('1/2', { format: 'scientific', digits: 5 }), '5e-1');
  assert.equal(fmt('-0.0001234', { format: 'scientific', digits: 3 }), '-1.23e-4');
  assert.equal(fmt('1000', { format: 'scientific' }), '1e+3');
  assert.equal(fmt('9.99', { format: 'scientific', digits: 2 }), '1e+1');
  assert.equal(fmt('0', { format: 'scientific' }), '0');
  assert.equal(fmt('123456789', { format: 'scientific', digits: 5 }), '1.2346e+8');
});

test('engineering format uses exponents that are multiples of three', () => {
  assert.equal(fmt('12345.678', { format: 'engineering', digits: 4 }), '12.35e+3');
  assert.equal(fmt('1/2', { format: 'engineering', digits: 5 }), '500e-3');
  assert.equal(fmt('0.0001234', { format: 'engineering', digits: 3 }), '123e-6');
  assert.equal(fmt('999999', { format: 'engineering', digits: 3 }), '1e+6');
  assert.equal(fmt('1000', { format: 'engineering' }), '1e+3');
  assert.equal(fmt('-12345', { format: 'engineering', digits: 3 }), '-12.3e+3');
  assert.equal(fmt('0', { format: 'engineering' }), '0');
});

test('digit precision is clamped to the supported range', () => {
  assert.equal(clampDigits(0), 1);
  assert.equal(clampDigits(-5), 1);
  assert.equal(clampDigits(99), MAX_DIGITS);
  assert.equal(clampDigits('7'), 7);
  assert.equal(clampDigits('abc', 10), 10);
  assert.equal(clampDigits(''), 10);
  assert.equal(clampDigits('', 7), 7);
  assert.equal(fmt('1/3', { digits: 99 }), '0.333333333333333');
  assert.equal(fmt('1/3', { digits: 0 }), '0.3');
});

test('formatRationalLatex renders scientific and engineering powers', () => {
  assert.equal(formatRationalLatex(R('1/2'), { digits: 3 }), '0.5');
  assert.equal(formatRationalLatex(R('1/2'), { format: 'scientific', digits: 3 }), '5 \\times 10^{-1}');
  assert.equal(formatRationalLatex(R('12345.678'), { format: 'engineering', digits: 4 }), '12.35 \\times 10^{3}');
  assert.equal(formatRationalLatex(R('-1/3'), { digits: 4 }), '-0.3333');
  assert.equal(formatRationalLatex(R('0')), '0');
});

test('formatValue handles non-finite numbers and symbolic text', () => {
  assert.equal(formatValue(0.5), '0.5');
  assert.equal(formatValue(3), '3');
  assert.equal(formatValue(NaN), 'NaN');
  assert.equal(formatValue(Infinity), '∞');
  assert.equal(formatValue(-Infinity), '-∞');
  assert.equal(formatValue('√2'), '√2');
  assert.equal(formatValue('1/4', { digits: 3 }), '0.25');
  assert.equal(formatValue(null), '');
});

// ---------------------------------------------------------------------------
// Result views
// ---------------------------------------------------------------------------

test('resultViews switches between exact and decimal presentations', () => {
  const result = { input: '1/3 + 1/6', exact: '1/2', decimal: '0.5' };
  const exact = resultViews(result, { ...DEFAULT_SETTINGS, exact: true });
  assert.equal(exact.primaryForm, 'exact');
  assert.equal(exact.primaryText, '1/2');
  assert.equal(exact.primaryLatex, '\\frac{1}{2}');
  assert.equal(exact.secondaryLabel, 'Decimal');
  assert.equal(exact.secondaryText, '0.5');
  assert.equal(exact.hasExact, true);
  assert.equal(exact.hasDecimal, true);

  const decimal = resultViews(result, { ...DEFAULT_SETTINGS, exact: false });
  assert.equal(decimal.primaryForm, 'decimal');
  assert.equal(decimal.primaryText, '0.5');
  assert.equal(decimal.primaryLatex, '0.5');
  assert.equal(decimal.secondaryLabel, 'Exact');
  assert.equal(decimal.secondaryText, '1/2');
});

test('resultViews formats decimals from exact rationals at the chosen precision and format', () => {
  const result = { input: '1/3', exact: '1/3', exactLatex: '\\frac{1}{3}' };
  const digits3 = resultViews(result, { exact: false, digits: 3, format: 'normal', angleMode: 'deg' });
  assert.equal(digits3.primaryText, '0.333');
  assert.equal(digits3.secondaryText, '1/3');
  const digits5 = resultViews(result, { exact: false, digits: 5, format: 'normal', angleMode: 'deg' });
  assert.equal(digits5.primaryText, '0.33333');
  const sci = resultViews(result, { exact: false, digits: 4, format: 'scientific', angleMode: 'deg' });
  assert.equal(sci.primaryText, '3.333e-1');
  assert.equal(sci.primaryLatex, '3.333 \\times 10^{-1}');
  const eng = resultViews(result, { exact: false, digits: 4, format: 'engineering', angleMode: 'deg' });
  assert.equal(eng.primaryText, '333.3e-3');
});

test('resultViews removes binary noise from supplied decimal strings', () => {
  const noisy = { input: '0.1+0.2', exact: '3/10', decimal: '0.30000000000000004' };
  const views = resultViews(noisy, { exact: false, digits: 10, format: 'normal', angleMode: 'deg' });
  assert.equal(views.primaryText, '0.3');
  const views15 = resultViews(noisy, { exact: false, digits: 15, format: 'normal', angleMode: 'deg' });
  assert.equal(views15.primaryText, '0.3');
});

test('resultViews handles symbolic exact values and decimal-only results', () => {
  const sqrt2 = resultViews(
    { input: 'sqrt(2)', exact: '√2', decimal: '1.4142135624', exactLatex: '\\sqrt{2}' },
    { exact: true, digits: 5, format: 'normal', angleMode: 'deg' },
  );
  assert.equal(sqrt2.primaryText, '√2');
  assert.equal(sqrt2.primaryLatex, '\\sqrt{2}');
  assert.equal(sqrt2.secondaryText, '1.4142');

  const decimalOnly = resultViews({ input: 'sin(1)', decimal: '0.8414709848' }, { exact: true, digits: 6, format: 'normal', angleMode: 'deg' });
  assert.equal(decimalOnly.primaryForm, 'decimal');
  assert.equal(decimalOnly.primaryText, '0.841471');
  assert.equal(decimalOnly.secondaryText, null);

  const exactOnly = resultViews({ input: 'x^2=4', exact: 'x = -2, x = 2' }, { exact: true, angleMode: 'rad' });
  assert.equal(exactOnly.primaryText, 'x = -2, x = 2');
  assert.equal(exactOnly.secondaryText, null);
  assert.equal(exactOnly.angleMode, 'rad');

  assert.equal(resultViews(null, DEFAULT_SETTINGS), null);
  assert.equal(resultViews(undefined, DEFAULT_SETTINGS), null);
});

test('normalizeResult accepts aliases from computation engines', () => {
  const n = normalizeResult({
    expression: '2+3*4',
    value: 14,
    approx: '14.0',
    result_latex: '14',
    kind: 'number',
    angleMode: 'radians',
  });
  assert.equal(n.input, '2+3*4');
  assert.equal(n.exact, '14');
  assert.equal(n.decimal, '14.0');
  assert.equal(n.angleMode, 'rad');
  const alias = normalizeResult({ expr: 'x+1', display: 'x + 1', exactLatex: 'x+1' });
  assert.equal(alias.input, 'x+1');
  assert.equal(alias.exact, 'x + 1');
  assert.equal(alias.exactLatex, 'x+1');
  assert.equal(normalizeResult('7').exact, '7');
  assert.equal(normalizeResult(7).exact, '7');
});

test('entry angle mode is shown in the result card and answers', () => {
  const store = new CalculatorTapeStore({ storage: new MemoryStorage(), settings: { angleMode: 'rad' } });
  store.addEntry({ input: 'sin(30)', exact: '1/2', angleMode: 'deg', createdAt: 1000 });
  const views = resultViews(store.entries[0], store.settings);
  assert.equal(views.angleMode, 'deg');
  const ans = store.getAns(1);
  assert.equal(ans.index, 1);
  assert.equal(ans.text, '1/2');
});

// ---------------------------------------------------------------------------
// Insert payloads
// ---------------------------------------------------------------------------

test('buildInsertPayload produces result, equation and expression payloads', () => {
  const entry = {
    id: 'e1',
    input: '1/3 + 1/6',
    inputLatex: '\\frac{1}{3} + \\frac{1}{6}',
    exact: '1/2',
    exactLatex: '\\frac{1}{2}',
    kind: 'number',
  };
  const settings = { exact: true, digits: 10, format: 'normal', angleMode: 'deg' };
  const result = buildInsertPayload(entry, 'result', settings);
  assert.equal(result.mode, 'result');
  assert.equal(result.text, '1/2');
  assert.equal(result.latex, '\\frac{1}{2}');
  assert.equal(result.ast, null);

  const equation = buildInsertPayload(entry, 'equation', settings);
  assert.equal(equation.mode, 'equation');
  assert.equal(equation.text, '1/3 + 1/6 = 1/2');
  assert.equal(equation.latex, '\\frac{1}{3} + \\frac{1}{6} = \\frac{1}{2}');

  const expression = buildInsertPayload(entry, 'expression', settings);
  assert.equal(expression.text, '1/3 + 1/6');
  assert.equal(expression.latex, '\\frac{1}{3} + \\frac{1}{6}');

  const decimal = buildInsertPayload(entry, 'result', { ...settings, exact: false });
  assert.equal(decimal.text, '0.5');
  assert.equal(decimal.latex, '0.5');

  const astEntry = { input: 'x^2', exact: 'x^2', ast: { type: 'math', children: [{ type: 'char', value: 'x' }] } };
  const withAst = buildInsertPayload(astEntry, 'result', settings);
  assert.equal(withAst.ast.children[0].value, 'x');

  // Inputs that are already relations use an arrow instead of a second "=".
  const solved = buildInsertPayload({
    input: 'x^2 - 5x + 6 = 0',
    inputLatex: 'x^2 - 5x + 6 = 0',
    exact: 'x = 2, x = 3',
    exactLatex: 'x = 2,\\quad x = 3',
    kind: 'equation',
  }, 'equation', settings);
  assert.equal(solved.text, 'x^2 - 5x + 6 = 0 ⇒ x = 2, x = 3');
  assert.equal(solved.latex, 'x^2 - 5x + 6 = 0 \\Rightarrow x = 2,\\quad x = 3');

  // Chemistry results already are complete equations.
  const chem = buildInsertPayload({
    input: '\\ce{CH4 + O2 ->}',
    inputLatex: '\\ce{CH4 + O2 ->}',
    exact: '\\ce{CH4 + 2O2 -> CO2 + 2H2O}',
    exactLatex: '\\ce{CH4 + 2O2 -> CO2 + 2H2O}',
    kind: 'chemistry',
  }, 'equation', settings);
  assert.equal(chem.text, '\\ce{CH4 + 2O2 -> CO2 + 2H2O}');
  assert.equal(chem.latex, '\\ce{CH4 + 2O2 -> CO2 + 2H2O}');

  const empty = buildInsertPayload({ input: '', exact: '7' }, 'equation', settings);
  assert.equal(empty.text, '7');
  assert.equal(buildInsertPayload(null, 'result', settings), null);
});

// ---------------------------------------------------------------------------
// Store, persistence and Ans
// ---------------------------------------------------------------------------

test('store starts with defaults and persists settings', () => {
  const storage = new MemoryStorage();
  const store = new CalculatorTapeStore({ storage });
  assert.deepEqual(store.getSettings(), DEFAULT_SETTINGS);
  assert.equal(store.entries.length, 0);
  assert.equal(store.storageAvailable, true);

  store.updateSettings({ exact: false, digits: 4, format: 'scientific', angleMode: 'grad' });
  assert.deepEqual(store.getSettings(), { exact: false, digits: 4, format: 'scientific', angleMode: 'grad' });
  const saved = JSON.parse(storage.getItem('eqe.calculator.settings'));
  assert.equal(saved.version, 1);
  assert.equal(saved.digits, 4);
  assert.equal(saved.format, 'scientific');
  assert.equal(saved.angleMode, 'grad');

  const reloaded = new CalculatorTapeStore({ storage });
  assert.deepEqual(reloaded.getSettings(), { exact: false, digits: 4, format: 'scientific', angleMode: 'grad' });

  // Invalid values are sanitized instead of stored.
  store.updateSettings({ digits: 999, format: 'hex', angleMode: 'turns' });
  assert.equal(store.getSettings().digits, MAX_DIGITS);
  assert.equal(store.getSettings().format, 'scientific');
  assert.equal(store.getSettings().angleMode, 'grad');
  assert.deepEqual(sanitizeSettings({ exact: 'yes', digits: '6', format: 'engineering', angleMode: 'radians' }), {
    exact: true, digits: 6, format: 'engineering', angleMode: 'rad',
  });
});

test('store adds, persists, caps, removes and restores entries', () => {
  const storage = new MemoryStorage();
  let now = 5000;
  const store = new CalculatorTapeStore({ storage, maxHistory: 3, clock: () => (now += 1000) });
  const first = store.addEntry({ input: '1+1', exact: '2' });
  assert.ok(first.id);
  assert.equal(first.createdAt, 6000);
  assert.equal(first.angleMode, 'deg');
  store.addEntry({ input: '2+2', exact: '4' });
  store.addEntry({ input: '3+3', exact: '6' });
  const fourth = store.addEntry({ input: '4+4', exact: '8' });
  assert.equal(store.entries.length, 3);
  assert.equal(store.entries[0].id, fourth.id, 'newest first');
  assert.equal(store.entries.some(e => e.id === first.id), false, 'oldest entry dropped');

  const persisted = JSON.parse(storage.getItem('eqe.calculator.history'));
  assert.equal(persisted.version, 1);
  assert.equal(persisted.entries.length, 3);
  assert.equal(persisted.entries[0].input, '4+4');

  const reloaded = new CalculatorTapeStore({ storage, maxHistory: 3 });
  assert.deepEqual(reloaded.entries.map(e => e.input), ['4+4', '3+3', '2+2']);

  assert.equal(reloaded.removeEntry(fourth.id), true);
  assert.equal(reloaded.removeEntry('missing'), false);
  assert.equal(reloaded.entries.length, 2);

  const removed = reloaded.clear();
  assert.equal(removed.length, 2);
  assert.equal(reloaded.entries.length, 0);
  assert.equal(JSON.parse(storage.getItem('eqe.calculator.history')).entries.length, 0);

  assert.equal(reloaded.restore(removed), 2);
  assert.deepEqual(reloaded.entries.map(e => e.input), ['3+3', '2+2']);
});

test('store subscribes to changes and returns answers for Ans tokens', () => {
  const store = new CalculatorTapeStore({ storage: new MemoryStorage() });
  const events = [];
  const unsubscribe = store.subscribe((change) => events.push(change.type));
  store.addEntry({ input: '1/3 + 1/6', exact: '1/2', decimal: '0.5' });
  store.addEntry({ input: '2^5', exact: '32' });
  store.updateSettings({ exact: false });
  store.removeEntry(store.entries[0].id);
  assert.deepEqual(events, ['add', 'add', 'settings', 'remove']);
  unsubscribe();
  const count = events.length;
  store.addEntry({ input: '9', exact: '9' });
  assert.equal(events.length, count, 'unsubscribe stops notifications');

  assert.equal(store.getAns(1).text, '9');
  assert.equal(store.getAns(2).text, '0.5', 'decimal mode is active at this point');
  assert.equal(store.getAns(2).exactText, '1/2');
  assert.equal(store.getAns(3), null);
  assert.equal(store.resolveAnsToken('Ans').text, '9');
  assert.equal(store.resolveAnsToken('ans(2)').text, '0.5');
  assert.equal(store.resolveAnsToken('Ans2').exactText, '1/2');
  assert.equal(store.resolveAnsToken('x'), null);

  // Precision changes reformat answers immediately.
  store.updateSettings({ digits: 3, exact: false });
  assert.equal(store.getAns(2).text, '0.5');
  store.addEntry({ input: '1/3', exact: '1/3' });
  assert.equal(store.getAns(1).text, '0.333');
});

test('store recovers from corrupt or unavailable storage', () => {
  const corrupt = new MemoryStorage({ 'eqe.calculator.settings': '{bad json', 'eqe.calculator.history': 'not json' });
  const store = new CalculatorTapeStore({ storage: corrupt });
  assert.deepEqual(store.getSettings(), DEFAULT_SETTINGS);
  assert.equal(store.entries.length, 0);
  store.addEntry({ input: '2+2', exact: '4' });
  assert.equal(store.entries.length, 1, 'still works in memory after writing back');

  const legacy = new MemoryStorage({
    'eqe.calculator.history': JSON.stringify([
      { input: '1+1', exact: '2' },
      { nope: true },
      'junk',
      { input: '3+3', exact: '6' },
    ]),
  });
  const legacyStore = new CalculatorTapeStore({ storage: legacy });
  assert.equal(legacyStore.entries.length, 2);
  assert.ok(legacyStore.entries.every(e => e.id && Number.isFinite(e.createdAt)));

  const failing = new MemoryStorage();
  failing.failWrites = true;
  const failingStore = new CalculatorTapeStore({ storage: failing });
  assert.doesNotThrow(() => failingStore.addEntry({ input: '5+5', exact: '10' }));
  assert.doesNotThrow(() => failingStore.updateSettings({ digits: 5 }));
  assert.equal(failingStore.storageAvailable, false);
  assert.equal(failingStore.entries.length, 1);
  assert.equal(failingStore.getSettings().digits, 5);

  const noStorage = new CalculatorTapeStore({ storage: null });
  assert.equal(noStorage.entries.length, 0);
  assert.doesNotThrow(() => noStorage.addEntry({ input: '1', exact: '1' }));
  assert.equal(noStorage.entries.length, 1);
});

test('store persists history when a result carries cyclic extra fields', () => {
  const storage = new MemoryStorage();
  const store = new CalculatorTapeStore({ storage });
  const cyclic = { input: '1/2', exact: '1/2', steps: [{ title: 'Simplify', latex: '\\frac{1}{2}' }], unit: 'm' };
  cyclic.self = cyclic;
  const entry = store.addEntry(cyclic);
  assert.equal(entry.self, undefined);
  assert.equal(entry.unit, 'm');
  assert.equal(entry.steps.length, 1);
  const saved = JSON.parse(storage.getItem('eqe.calculator.history'));
  assert.equal(saved.entries.length, 1);
  assert.equal(saved.entries[0].exact, '1/2');
  assert.equal(store.storageAvailable, true);
});

test('store deduplicates ids when loading history', () => {
  const entries = [
    { id: 'same', input: '1+1', exact: '2', createdAt: 1 },
    { id: 'same', input: '2+2', exact: '4', createdAt: 2 },
  ];
  const storage = new MemoryStorage({ 'eqe.calculator.history': JSON.stringify({ version: 1, entries }) });
  const store = new CalculatorTapeStore({ storage });
  assert.equal(store.entries.length, 2);
  assert.notEqual(store.entries[0].id, store.entries[1].id);
});

// ---------------------------------------------------------------------------
// Display helpers
// ---------------------------------------------------------------------------

test('entry timestamps and Ans labels format compactly', () => {
  const day = new Date(2024, 2, 8, 14, 5, 0).getTime();
  const sameDay = new Date(2024, 2, 8, 23, 59, 0).getTime();
  const otherDay = new Date(2024, 2, 9, 8, 0, 0).getTime();
  assert.equal(formatEntryTime(day, sameDay), '14:05');
  assert.equal(formatEntryTime(day, otherDay), '2024-03-08 14:05');
  assert.equal(formatEntryTime(null), '');
  assert.equal(ANGLE_LABELS.deg, 'DEG');
  assert.equal(subscriptNumber(123), '₁₂₃');
  assert.equal(ansLabel(1), 'Ans');
  assert.equal(ansLabel(2), 'Ans₂');
  assert.equal(ansLabel(12), 'Ans₁₂');
  assert.equal(prettyNumberText('1.235e+4'), '1.235×10^4');
  assert.equal(prettyNumberText('-0.5'), '−0.5');
  assert.equal(normalizeAngleMode('Degrees'), 'deg');
  assert.equal(normalizeAngleMode('RAD'), 'rad');
  assert.equal(normalizeAngleMode('gon'), 'grad');
});

// ---------------------------------------------------------------------------
// Markup builders
// ---------------------------------------------------------------------------

test('shell markup exposes labelled controls and always-visible angle modes', () => {
  const html = renderShellMarkup({ exact: false, digits: 7, format: 'engineering', angleMode: 'rad' });
  assert.ok(html.includes('data-action="set-exact"'));
  assert.ok(html.includes('data-value="exact" aria-pressed="false"'));
  assert.ok(html.includes('data-value="decimal" aria-pressed="true"'));
  assert.ok(html.includes('data-role="digits" value="7"'));
  assert.ok(html.includes('value="engineering" selected'));
  for (const mode of ['deg', 'rad', 'grad']) {
    assert.ok(html.includes(`data-action="set-angle" data-value="${mode}"`), mode);
  }
  assert.ok(html.includes('data-value="rad" aria-pressed="true"'));
  assert.ok(html.includes('aria-label="Angle mode"'));
  assert.ok(html.includes('role="status"') && html.includes('aria-live="polite"'));
  assert.ok(html.includes('data-action="clear-history"'));
  assert.ok(html.includes('>DEG<') && html.includes('>RAD<') && html.includes('>GRAD<'));
  assert.ok(html.includes('>Exact<') && html.includes('>Decimal<'));
  assert.ok(html.includes('>Normal<') && html.includes('>Scientific<') && html.includes('>Engineering<'));
  assert.ok(html.includes('iπ'), 'brand mark keeps the e^iπ logo');
});

test('result card renders exact and decimal forms with action buttons', () => {
  const entry = normalizeResult({ id: 'e1', input: '1/3 + 1/6', exact: '1/2', decimal: '0.5', exactLatex: '\\frac{1}{2}', createdAt: 100 });
  const exactHtml = renderResultCard({ views: resultViews(entry, { exact: true, digits: 10, format: 'normal', angleMode: 'deg' }) });
  assert.ok(exactHtml.includes('data-plain="1/2"'));
  assert.ok(exactHtml.includes('data-form="exact"'));
  assert.ok(exactHtml.includes('Decimal'));
  assert.ok(exactHtml.includes('>0.5<'));
  assert.ok(exactHtml.includes('data-action="insert-result"'));
  assert.ok(exactHtml.includes('data-action="insert-equation"'));
  assert.ok(exactHtml.includes('data-action="insert-expression"'));
  assert.ok(exactHtml.includes('data-action="copy-result"'));
  assert.ok(exactHtml.includes('data-action="copy-latex"'));
  assert.ok(exactHtml.includes('data-action="reuse-current"'));
  assert.ok(exactHtml.includes('data-action="reuse-result"'));
  assert.ok(exactHtml.includes('>DEG<'));
  assert.ok(exactHtml.includes('>Exact<'));

  const decimalHtml = renderResultCard({ views: resultViews(entry, { exact: false, digits: 10, format: 'normal', angleMode: 'deg' }) });
  assert.ok(decimalHtml.includes('data-plain="0.5"'));
  assert.ok(decimalHtml.includes('data-form="decimal"'));
  assert.ok(decimalHtml.includes('>Exact<'));
  assert.ok(decimalHtml.includes('>1/2<'));
});

test('result card typesets LaTeX when a renderer is supplied and falls back safely', () => {
  const entry = normalizeResult({ input: '1/2', exact: '1/2', exactLatex: '\\frac{1}{2}' });
  const views = resultViews(entry, { exact: true });
  let received = null;
  const withRenderer = renderResultCard({
    views,
    renderLatex: (latex, opts) => { received = { latex, opts }; return '<svg class="eqe-svg" data-test="1"></svg>'; },
  });
  assert.equal(received.latex, '\\frac{1}{2}');
  assert.equal(received.opts.color, 'currentColor');
  assert.ok(withRenderer.includes('<svg class="eqe-svg" data-test="1"></svg>'));
  assert.ok(withRenderer.includes('role="img"'));

  const objectRenderer = renderResultCard({ views, renderLatex: () => ({ svg: '<svg data-object="1"></svg>' }) });
  assert.ok(objectRenderer.includes('<svg data-object="1"></svg>'));

  const broken = renderResultCard({ views, renderLatex: () => { throw new Error('no metrics'); } });
  assert.ok(broken.includes('calc-math-text'));
  assert.ok(broken.includes('1/2'));

  const emptyRenderer = renderResultCard({ views, renderLatex: () => '' });
  assert.ok(emptyRenderer.includes('calc-math-text'));

  const plain = renderResultCard({ views: resultViews({ exact: '√2' }, { exact: true }) });
  assert.ok(plain.includes('calc-math-text'));
  assert.ok(plain.includes('√2'));
});

test('result card reports errors without losing the input', () => {
  const html = renderResultCard({
    error: { input: '2 + <bad>', message: 'Unexpected token <bad>', code: 'parse_error' },
  });
  assert.ok(html.includes('role="alert"'));
  assert.ok(html.includes('calc-result-error'));
  assert.ok(html.includes('Unexpected token &lt;bad&gt;'));
  assert.ok(html.includes('2 + &lt;bad&gt;'));
  assert.ok(html.includes('parse_error'));
  assert.ok(html.includes('data-action="reuse-current"'));
  assert.ok(html.includes('data-action="copy-error"'));
  assert.ok(!html.includes('<bad>'));
});

test('empty result and empty history states are informative', () => {
  assert.ok(renderResultCard({}).includes('No result yet'));
  assert.ok(renderHistoryEmpty().includes('No calculations yet'));
  assert.ok(renderHistoryList([]).includes('No calculations yet'));
});

test('history item exposes reuse, insert, copy and delete actions', () => {
  const entry = normalizeResult({
    id: 'h1',
    input: 'x^2 - 5x + 6 = 0',
    exact: 'x = 2, x = 3',
    kind: 'equation',
    angleMode: 'deg',
    createdAt: new Date(2024, 2, 8, 14, 5).getTime(),
  });
  const html = renderHistoryItem(entry, { settings: { exact: true }, now: new Date(2024, 2, 8, 15, 0).getTime() });
  assert.ok(html.includes('data-entry-id="h1"'));
  assert.ok(html.includes('data-action="reuse-entry" data-id="h1"'));
  assert.ok(html.includes('data-action="insert-entry" data-id="h1"'));
  assert.ok(html.includes('data-action="copy-entry" data-id="h1"'));
  assert.ok(html.includes('data-action="delete-entry" data-id="h1"'));
  assert.ok(html.includes('x^2 - 5x + 6 = 0'));
  assert.ok(html.includes('x = 2, x = 3'));
  assert.ok(html.includes('Equation'));
  assert.ok(html.includes('>DEG<'));
  assert.ok(html.includes('14:05'));
  assert.ok(html.includes('aria-label='));
  assert.ok(html.includes('title="Use this expression again"'));
});

test('history result text follows the exact/decimal setting', () => {
  const entry = { id: 'h2', input: '1/3', exact: '1/3', decimal: '0.3333333333', createdAt: 1 };
  const exactHtml = renderHistoryItem(entry, { settings: { exact: true, digits: 10, format: 'normal', angleMode: 'deg' } });
  assert.ok(exactHtml.includes('=</span> 1/3'));
  const decimalHtml = renderHistoryItem(entry, { settings: { exact: false, digits: 4, format: 'normal', angleMode: 'deg' } });
  assert.ok(decimalHtml.includes('=</span> 0.3333'));
});

test('markup escapes user-supplied expressions and messages', () => {
  const evil = '<img src=x onerror="alert(1)"> & <script>alert(2)</script>';
  const entry = normalizeResult({ id: 'e"vil', input: evil, exact: evil, kind: evil, createdAt: 1 });
  const settings = { exact: true, digits: 10, format: 'normal', angleMode: 'deg' };
  const card = renderResultCard({ views: resultViews(entry, settings) });
  const item = renderHistoryItem(entry, { settings });
  const answers = renderAnswersStrip([{ index: 1, text: evil, entry }]);
  const shell = renderShellMarkup(settings);
  for (const html of [card, item, answers, shell]) {
    assert.ok(!html.includes('<img'), 'raw img tag must not appear');
    assert.ok(!html.includes('<script>'), 'raw script tag must not appear');
  }
  assert.ok(card.includes('&lt;img src=x onerror=&quot;alert(1)&quot;&gt;'));
  assert.ok(item.includes('data-entry-id="e&quot;vil"'));
  assert.equal(escapeHtml('a & b < c > d "e" \'f\''), 'a &amp; b &lt; c &gt; d &quot;e&quot; &#39;f&#39;');
});

test('answers strip lists Ans and previous answers as chips', () => {
  const answers = [
    { index: 1, text: '1/2' },
    { index: 2, text: '0.5' },
    { index: 3, text: '<b>7</b>' },
  ];
  const html = renderAnswersStrip(answers);
  assert.ok(html.includes('data-action="reuse-answer" data-index="1"'));
  assert.ok(html.includes('Ans <span class="calc-ans-eq" aria-hidden="true">=</span> 1/2'));
  assert.ok(html.includes('Ans₂'));
  assert.ok(html.includes('data-index="3"'));
  assert.ok(html.includes('&lt;b&gt;7&lt;/b&gt;'));
  assert.ok(!html.includes('<b>7</b>'));
  assert.ok(renderAnswersStrip([]).includes('No previous answers yet'));
});

test('history list and full tape snapshot include every region', () => {
  const entries = [
    normalizeResult({ id: 'a', input: '1+1', exact: '2', createdAt: 1000 }),
    normalizeResult({ id: 'b', input: '2+2', exact: '4', createdAt: 2000 }),
  ];
  const settings = { exact: true, digits: 10, format: 'normal', angleMode: 'deg' };
  const list = renderHistoryList(entries, { settings, now: 3000 });
  assert.ok(list.includes('<ol class="calc-history"'));
  assert.equal((list.match(/class="calc-history-item"/g) || []).length, 2);

  const tape = renderTapeMarkup({ settings, entries, current: entries[0], now: 3000 });
  assert.ok(tape.includes('data-calc-tape'));
  assert.ok(tape.includes('data-plain="2"'));
  assert.ok(tape.includes('data-action="reuse-answer" data-index="1"'));
  assert.ok(tape.includes('data-entry-id="a"') && tape.includes('data-entry-id="b"'));
  assert.ok(!tape.includes('<div class="calc-result" data-role="result" aria-live="polite" aria-atomic="true"></div>'));
  assert.ok(tape.includes('No result yet') === false);
});

// ---------------------------------------------------------------------------
// Component guard rails (no DOM required)
// ---------------------------------------------------------------------------

test('createCalculatorTape requires a mount element', () => {
  assert.throws(() => createCalculatorTape({}), /mount element/);
  assert.throws(() => createCalculatorTape({ mount: null }), /mount element/);
});
