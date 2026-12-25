import { setupCalculatorA11y } from '../../../app/js/ui/calculator-a11y.js';
import { announceOutcome, decorateMathElement, labelMathElements, speakMath } from '../../../app/js/ui/a11y.js';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const entry = $('#calc-entry');
const resultEl = $('#calc-result');
const statusEl = $('#demo-status');
const historyEl = $('#calc-history');
const editorEl = $('#editor-target');
const modeBadge = $('#mode-badge');
const mathPreview = $('#math-preview svg');

const state = {
  history: [],
  historyIndex: -1,
  ans: 0,
  memory: 0,
  exact: true,
  angleIndex: 0,
  angles: ['Degrees', 'Radians', 'Gradians'],
};

/** Small arithmetic evaluator used by the preview page (+, -, *, /, ^, parentheses). */
export function evaluateExpression(input) {
  const src = String(input ?? '')
    .replace(/×/g, '*').replace(/÷/g, '/').replace(/[−–—]/g, '-')
    .replace(/\s+/g, '');
  if (!src) throw new Error('Enter an expression first.');
  let pos = 0;
  const peek = () => src[pos];
  function parseExpression() {
    let value = parseTerm();
    while (peek() === '+' || peek() === '-') {
      const op = src[pos++];
      const rhs = parseTerm();
      value = op === '+' ? value + rhs : value - rhs;
    }
    return value;
  }
  function parseTerm() {
    let value = parseUnary();
    while (peek() === '*' || peek() === '/') {
      const op = src[pos++];
      const rhs = parseUnary();
      if (op === '/' && rhs === 0) throw new Error('Division by zero.');
      value = op === '*' ? value * rhs : value / rhs;
    }
    return value;
  }
  function parseUnary() {
    if (peek() === '+') { pos++; return parseUnary(); }
    if (peek() === '-') { pos++; return -parseUnary(); }
    return parsePower();
  }
  function parsePower() {
    const base = parsePrimary();
    if (peek() === '^') {
      pos++;
      const exponent = parseUnary();
      return Math.pow(base, exponent);
    }
    return base;
  }
  function parsePrimary() {
    const ch = peek();
    if (ch === '(') {
      pos++;
      const value = parseExpression();
      if (peek() !== ')') throw new Error('Missing closing parenthesis.');
      pos++;
      return value;
    }
    const m = /^[0-9]+(?:\.[0-9]+)?/.exec(src.slice(pos));
    if (!m) throw new Error(`Unexpected character “${ch ?? 'end of expression'}” at position ${pos + 1}.`);
    pos += m[0].length;
    return Number(m[0]);
  }
  const value = parseExpression();
  if (pos < src.length) throw new Error(`Unexpected character “${src[pos]}” at position ${pos + 1}.`);
  if (!Number.isFinite(value)) throw new Error('The result is not a finite number.');
  return value;
}

function formatNumber(value) {
  if (Number.isInteger(value)) return String(value);
  const rounded = Number(value.toPrecision(12));
  return String(rounded);
}

function updateBadge() {
  modeBadge.textContent = `${state.angles[state.angleIndex]} · ${state.exact ? 'Exact' : 'Decimal'}`;
}

function setStatus(text) {
  statusEl.textContent = text;
}

function renderHistory() {
  historyEl.textContent = '';
  if (!state.history.length) {
    const empty = document.createElement('li');
    empty.className = 'demo-history-empty';
    empty.textContent = 'No calculations yet.';
    historyEl.appendChild(empty);
    return;
  }
  state.history.forEach((item, index) => {
    const li = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'demo-history-btn';
    button.setAttribute('aria-label', `${item.expr} equals ${item.formatted}. Recall expression.`);
    const expr = document.createElement('span');
    expr.textContent = item.expr;
    const result = document.createElement('span');
    result.className = 'demo-history-res';
    result.textContent = `= ${item.formatted}`;
    button.append(expr, result);
    button.addEventListener('click', () => {
      entry.value = item.expr;
      entry.focus();
      entry.setSelectionRange?.(entry.value.length, entry.value.length);
      setStatus(`Recalled ${item.expr}`);
      a11y.announcer.announce(`Recalled ${item.expr}`);
    });
    li.appendChild(button);
    historyEl.appendChild(li);
  });
}

function evaluate() {
  const expr = entry.value.trim();
  if (!expr) {
    resultEl.textContent = '0';
    setStatus('Enter an expression first.');
    announceOutcome(announcer, { ok: false, error: 'Enter an expression first.' });
    return;
  }
  try {
    const value = evaluateExpression(expr);
    const formatted = formatNumber(value);
    state.history.unshift({ expr, value, formatted });
    if (state.history.length > 40) state.history.pop();
    state.historyIndex = -1;
    state.ans = value;
    resultEl.textContent = formatted;
    setStatus(`${expr} = ${formatted}`);
    announceOutcome(announcer, { ok: true, message: `${expr} equals ${formatted}` });
    if (mathPreview) {
      mathPreview.setAttribute('data-latex', expr.replace(/×/g, '\\times ').replace(/÷/g, '\\div '));
      decorateMathElement(mathPreview, { label: speakMath(expr) ? `${speakMath(expr)} equals ${formatted}` : formatted });
    }
    renderHistory();
  } catch (error) {
    resultEl.textContent = 'Error';
    setStatus(error.message);
    announceOutcome(announcer, { ok: false, error: error.message });
  }
}

function clearEntry() {
  entry.value = '';
  resultEl.textContent = '0';
  setStatus('Entry cleared');
  announcer.announce('Entry cleared');
}

function historyPrev() {
  if (!state.history.length) return;
  state.historyIndex = Math.min(state.historyIndex + 1, state.history.length - 1);
  entry.value = state.history[state.historyIndex].expr;
  entry.focus();
  entry.setSelectionRange?.(entry.value.length, entry.value.length);
  setStatus(`History: ${entry.value}`);
}

function historyNext() {
  if (!state.history.length || state.historyIndex < 0) return;
  state.historyIndex -= 1;
  if (state.historyIndex < 0) entry.value = '';
  else entry.value = state.history[state.historyIndex].expr;
  entry.focus();
  entry.setSelectionRange?.(entry.value.length, entry.value.length);
  setStatus(state.historyIndex < 0 ? 'History: current entry' : `History: ${entry.value}`);
}

function toggleExact() {
  state.exact = !state.exact;
  updateBadge();
  setStatus(state.exact ? 'Exact form' : 'Decimal form');
  announcer.announce(state.exact ? 'Exact form' : 'Decimal form');
}

function cycleAngle() {
  state.angleIndex = (state.angleIndex + 1) % state.angles.length;
  updateBadge();
  const label = state.angles[state.angleIndex];
  setStatus(`Angle mode: ${label}`);
  announcer.announce(`Angle mode ${label}`);
}

function copyResult() {
  const text = resultEl.textContent;
  try { navigator.clipboard?.writeText(text).catch(() => {}); } catch { /* clipboard unavailable */ }
  setStatus(`Copied ${text}`);
  announcer.announce(`Copied result ${text}`);
}

function insertIntoEditor() {
  const expr = entry.value.trim() || resultEl.textContent;
  const token = document.createElement('span');
  token.className = 'token';
  token.textContent = entry.value.trim() ? `${expr} = ${resultEl.textContent}` : resultEl.textContent;
  editorEl.appendChild(token);
  setStatus('Inserted into editor');
  announcer.announce(`Inserted ${token.textContent} into the editor`);
}

function memoryAdd() {
  const value = Number(resultEl.textContent);
  state.memory += Number.isFinite(value) ? value : 0;
  setStatus(`Memory = ${formatNumber(state.memory)}`);
  announcer.announce(`Memory is ${formatNumber(state.memory)}`);
}

function memoryRecall() {
  entry.value += formatNumber(state.memory);
  entry.focus();
  entry.setSelectionRange?.(entry.value.length, entry.value.length);
  setStatus(`Recalled memory ${formatNumber(state.memory)}`);
}

function memoryClear() {
  state.memory = 0;
  setStatus('Memory cleared');
  announcer.announce('Memory cleared');
}

function insertAns() {
  entry.value += formatNumber(state.ans);
  entry.focus();
  entry.setSelectionRange?.(entry.value.length, entry.value.length);
}

// One call wires shortcuts, typing, keypad roving, shortcut hints and announcements.
const calculator = setupCalculatorA11y({
  panel: $('#calculator-panel'),
  entry: '#calc-entry',
  result: '#calc-result',
  keypad: '#calc-keypad',
  keypadColumns: 5,
  keypadOrientation: 'grid',
  onKey: key => pressKey(key),
  handlers: {
    evaluate,
    clearEntry,
    historyPrev,
    historyNext,
    toggleExact,
    cycleAngle,
    copyResult,
    insertIntoEditor,
    memoryAdd,
    memoryRecall,
    memoryClear,
    ans: insertAns,
  },
  isActive: () => true,
  labelRoot: document,
  document,
  target: document,
});
const a11y = calculator.a11y;
const { registry, announcer } = calculator;

// Roving tabindex across the keypad handles keyboard activation; clicks remain on the buttons.
function pressKey(key) {
  if (key === 'C') { clearEntry(); return; }
  if (key === 'backspace') {
    entry.value = entry.value.slice(0, -1);
    return;
  }
  if (key === 'ans') {
    entry.value += formatNumber(state.ans);
    return;
  }
  entry.value += key;
  setStatus(`Entry: ${entry.value}`);
}

$$('#calc-keypad button').forEach(button => {
  button.addEventListener('click', () => pressKey(button.dataset.key || button.textContent));
});

$('[data-action="evaluate"]')?.addEventListener('click', evaluate);
$('[data-action="copy"]')?.addEventListener('click', copyResult);
$('[data-action="insert"]')?.addEventListener('click', insertIntoEditor);
$('#clear-history')?.addEventListener('click', () => {
  state.history = [];
  state.historyIndex = -1;
  renderHistory();
  setStatus('History cleared');
  announcer.announce('History cleared');
});
$('#open-shortcuts')?.addEventListener('click', () => a11y.openHelp());

// Theme and motion controls.
const toggleTheme = $('#toggle-theme');
const toggleContrast = $('#toggle-contrast');
const toggleMotion = $('#toggle-motion');

toggleTheme?.addEventListener('click', () => {
  const dark = document.documentElement.dataset.theme !== 'dark';
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  toggleTheme.setAttribute('aria-pressed', String(dark));
  toggleTheme.textContent = dark ? 'Light mode' : 'Dark mode';
});
toggleContrast?.addEventListener('click', () => {
  const high = document.documentElement.dataset.contrast !== 'high';
  if (high) document.documentElement.dataset.contrast = 'high';
  else delete document.documentElement.dataset.contrast;
  toggleContrast.setAttribute('aria-pressed', String(high));
});
const syncMotionButton = () => {
  if (!toggleMotion || !a11y.reducedMotion) return;
  const reduced = a11y.reducedMotion.reduced;
  toggleMotion.setAttribute('aria-pressed', String(reduced));
};
toggleMotion?.addEventListener('click', () => {
  a11y.reducedMotion?.toggle();
  syncMotionButton();
  announcer.announce(a11y.reducedMotion?.reduced ? 'Reduced motion on' : 'Reduced motion off');
});
a11y.reducedMotion?.subscribe(syncMotionButton);
syncMotionButton();

// Improve the built-in equation preview's spoken label.
labelMathElements(document);
renderHistory();
updateBadge();

entry?.addEventListener('keydown', event => {
  // Let the registry handle shortcuts; this listener only keeps the demo status in sync.
  if (event.key === 'Enter' && !event.defaultPrevented) event.preventDefault();
});

window.demoApp = {
  a11y,
  state,
  evaluateExpression,
  formatNumber,
};

export { a11y, state, formatNumber };
