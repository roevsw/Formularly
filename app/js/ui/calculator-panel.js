/**
 * Formularly — calculator workspace panel controller.
 *
 * Mounts the scientific calculator inside the workspace "Calculator" tab:
 * natural-display entry preview, exact/decimal result card, the full
 * 128-key scientific keypad (mode bar, section tabs and memory register),
 * history tape, angle/precision/format controls and optional editor insertion.
 *
 * The controller is DOM-first and framework-free. All buttons carry text
 * labels, the entry and result regions are labelled for assistive technology,
 * and every action is also reachable from the keyboard.
 */
import { parseLatex } from '../core/latex.js';
import { renderMathSvg } from '../core/render.js';
import * as Calc from '../core/calculator-engine.js';
import * as Advanced from '../core/calc-engine.js';
import * as CAS from '../core/cas/index.js';
import { browserLocalStorage } from '../core/web-storage.js';
import {
  CalculatorKeypad,
  KeypadState,
  InputHostAdapter,
  ANGLES,
  FORMATS,
  BASES,
  PRECISION_PRESETS,
  KEYPAD_TABS,
} from './calculator-keypad.js';

const STORAGE_PREFIX = 'fml.calculator.v1';
const HISTORY_LIMIT = 100;

// ---------------------------------------------------------------------------
// Markup
// ---------------------------------------------------------------------------
export const CALCULATOR_PANEL_HTML = `
<div class="calc-panel" data-calc-root role="region" aria-label="Scientific calculator">
  <div class="calc-head">
    <div class="calc-title">
      <span class="calc-brand" aria-hidden="true">e<sup>iπ</sup></span>
      <div class="calc-title-text">
        <strong>Scientific calculator</strong>
        <span class="calc-sub">Exact arithmetic · works offline</span>
      </div>
    </div>
    <div class="calc-modes" role="group" aria-label="Calculator modes">
      <div class="calc-seg" role="group" aria-label="Angle mode">
        <button type="button" class="calc-seg-btn" data-calc-angle="deg" aria-pressed="true" title="Degrees">DEG</button>
        <button type="button" class="calc-seg-btn" data-calc-angle="rad" aria-pressed="false" title="Radians">RAD</button>
        <button type="button" class="calc-seg-btn" data-calc-angle="grad" aria-pressed="false" title="Gradians">GRAD</button>
      </div>
      <div class="calc-seg" role="group" aria-label="Result representation">
        <button type="button" class="calc-seg-btn" data-calc-exact="true" aria-pressed="true" title="Show exact fractions where possible">Exact</button>
        <button type="button" class="calc-seg-btn" data-calc-exact="false" aria-pressed="false" title="Show decimal results">Decimal</button>
      </div>
      <button type="button" class="calc-chip" data-calc-complex aria-pressed="true" title="Allow complex results such as 2i">Complex</button>
    </div>
  </div>

  <div class="calc-body">
    <div class="calc-main">
      <div class="calc-display" data-calc-display>
        <div class="calc-preview" data-calc-preview aria-hidden="true"><span class="calc-preview-empty">Natural display preview</span></div>
        <div class="calc-entry-row">
          <label class="sr-only" for="calc-entry">Calculator entry</label>
          <input id="calc-entry" class="calc-entry" data-calc-entry data-calc-input type="text" inputmode="text" autocomplete="off" autocapitalize="off" spellcheck="false"
                 placeholder="Type 2+3×4, 1/3+1/6 or \\frac{1}{2}" aria-label="Calculator entry" aria-describedby="calc-hint">
          <button type="button" class="calc-eq-btn" data-calc-run="true" title="Evaluate (Enter)" aria-label="Evaluate expression">=</button>
        </div>
        <div class="calc-result" data-calc-result role="status" aria-live="polite" aria-atomic="true">
          <div class="calc-result-typeset" data-calc-result-typeset hidden></div>
          <div class="calc-result-main" data-calc-result-main>0</div>
          <div class="calc-result-alt" data-calc-result-alt></div>
        </div>
        <div class="calc-meta" data-calc-meta>
          <span class="meta-chip" data-calc-meta-angle>DEG</span>
          <span class="meta-chip" data-calc-meta-exact>Exact</span>
          <span class="meta-chip" data-calc-meta-precision>12 digits</span>
          <span class="meta-chip" data-calc-meta-format>Normal</span>
          <span class="meta-chip" data-calc-meta-memory>M = 0</span>
        </div>
        <div class="calc-error" data-calc-error role="alert" hidden></div>
        <div class="calc-actions" role="group" aria-label="Result actions">
          <button type="button" class="small-btn" data-calc-action="copy" title="Copy the result">Copy result</button>
          <button type="button" class="small-btn" data-calc-action="copy-eq" title="Copy expression = result">Copy expression = result</button>
          <button type="button" class="small-btn primary-soft" data-calc-action="insert" title="Insert the result into the equation editor">Insert into editor</button>
          <button type="button" class="small-btn" data-calc-action="insert-eq" title="Insert expression = result into the equation editor">Insert expression = result</button>
          <button type="button" class="small-btn" data-calc-action="reuse" title="Put the result back into the entry">Reuse in entry</button>
        </div>
        <p class="fineprint" id="calc-hint">Plain text, Unicode maths (<code>×</code>, <code>÷</code>, <code>√</code>, <code>π</code>) and LaTeX (<code>\\frac{1}{3}</code>) all work. Press <kbd>Enter</kbd> to calculate.</p>
      </div>

      <div class="calc-keypad" data-calc-keypad aria-label="Calculator keypad"></div>
    </div>

    <aside class="calc-side" aria-label="Calculator history and display options">
      <div class="calc-side-block">
        <div class="calc-side-title">
          <h3>History</h3>
          <button type="button" class="small-btn danger" data-calc-clear-history>Clear history</button>
        </div>
        <div class="calc-history" data-calc-history role="list" aria-label="Calculation history"></div>
      </div>
      <div class="calc-side-block">
        <h3>Display options</h3>
        <div class="calc-option-row">
          <label for="calc-precision">Precision (digits)</label>
          <input id="calc-precision" data-calc-precision type="number" min="1" max="15" step="1" value="12">
        </div>
        <div class="calc-option-row">
          <label for="calc-format">Number format</label>
          <select id="calc-format" data-calc-format>
            <option value="normal">Normal</option>
            <option value="scientific">Scientific</option>
            <option value="engineering">Engineering</option>
          </select>
        </div>
        <div class="calc-option-row">
          <span>Memory</span>
          <span class="calc-memory-value" data-calc-memory>0</span>
        </div>
        <div class="calc-status" data-calc-status role="status" aria-live="polite"></div>
        <p class="fineprint">Variables such as <code>a = 5</code> and functions such as <code>f(x) = x^2 + 1</code> are remembered between calculations. <code>Ans</code>, <code>Ans1</code>, <code>Ans2</code> … refer to previous results.</p>
      </div>
    </aside>
  </div>
</div>`;

// Identifiers used by the compact keypad that the panel rendered earlier.
// The controller API still accepts them and maps each one to its key in the
// scientific keypad catalogue.
export const LEGACY_KEY_ALIASES = Object.freeze({
  mc: 'memory-clear', mr: 'memory-recall', 'm+': 'memory-add', 'm-': 'memory-subtract', ms: 'memory-store',
  '0': 'digit0', '1': 'digit1', '2': 'digit2', '3': 'digit3', '4': 'digit4',
  '5': 'digit5', '6': 'digit6', '7': 'digit7', '8': 'digit8', '9': 'digit9',
  div: 'divide', mul: 'multiply', sub: 'subtract', add: 'add', dot: 'decimal',
  open: 'lparen', close: 'rparen', ac: 'clear', del: 'backspace', eq: 'evaluate',
  e: 'euler', log: 'log10', sq: 'square', pow: 'power', inv: 'reciprocal',
  fact: 'factorial', pct: 'percent', i: 'const-i',
});

function esc(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// ---------------------------------------------------------------------------
// Value serialisation for persistence (BigInt-safe)
// ---------------------------------------------------------------------------
function encodeValue(v) {
  if (!v || typeof v !== 'object') return null;
  if (v.t === 'rat') return { t: 'rat', n: v.n.toString(), d: v.d.toString() };
  if (v.t === 'num') return { t: 'num', v: v.v };
  if (v.t === 'bool') return { t: 'bool', v: !!v.v };
  if (v.t === 'cplx') return { t: 'cplx', re: encodeValue(v.re), im: encodeValue(v.im) };
  return null;
}

function decodeValue(v) {
  if (!v || typeof v !== 'object') return null;
  if (v.t === 'rat') { try { return Calc.makeRat(BigInt(v.n), BigInt(v.d)); } catch { return null; } }
  if (v.t === 'num' && Number.isFinite(v.v)) return { t: 'num', v: v.v };
  if (v.t === 'bool') return { t: 'bool', v: !!v.v };
  if (v.t === 'cplx') {
    const re = decodeValue(v.re), im = decodeValue(v.im);
    if (re && im) return { t: 'cplx', re, im };
  }
  return null;
}

// ---------------------------------------------------------------------------
// Clipboard helper
// ---------------------------------------------------------------------------
async function defaultCopyText(text) {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through to execCommand */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

/** Add any missing closing parentheses (keypad-friendly entry). */
export function balanceParens(text) {
  let depth = 0;
  for (const ch of String(text || '')) {
    if (ch === '(') depth++;
    else if (ch === ')') depth = Math.max(0, depth - 1);
  }
  return depth > 0 ? String(text) + ')'.repeat(depth) : String(text);
}

// ---------------------------------------------------------------------------
// Controller
// ---------------------------------------------------------------------------
/**
 * Mount the calculator panel.
 *
 * @param {Element|string} target Element or selector of the mount point.
 * @param {object} [options] See README for the full option list.
 * @returns {object} controller API
 */
export function mountCalculatorPanel(target, options = {}) {
  const doc = options.document || (typeof document !== 'undefined' ? document : null);
  if (!doc) throw new Error('mountCalculatorPanel needs a document');
  const host = typeof target === 'string' ? doc.querySelector(target) : target;
  if (!host) throw new Error('Calculator mount point was not found');
  if (!host.querySelector('[data-calc-root]')) host.innerHTML = CALCULATOR_PANEL_HTML;
  const scope = host.matches('[data-calc-root]') ? host : host.querySelector('[data-calc-root]');
  const $ = sel => scope.querySelector(sel);
  const $$ = sel => [...scope.querySelectorAll(sel)];

  const engine = options.engine || Calc;
  const storage = options.storage || browserLocalStorage();
  const storageKey = options.storageKey || STORAGE_PREFIX;
  const prefsKey = `${storageKey}.prefs`;
  const historyKey = `${storageKey}.history`;
  const historyLimit = Math.max(1, Number(options.historyLimit) || HISTORY_LIMIT);
  const copyText = options.copyText || defaultCopyText;
  const toast = options.toast || null;
  const renderLatex = options.renderLatex || ((latex, fontSize) => {
    const parsed = parseLatex(latex);
    return renderMathSvg(parsed.doc, { fontSize, editing: false, color: 'currentColor' }).svg;
  });

  const listeners = new Map();
  const abort = new AbortController();
  const signal = abort.signal;

  // ---- state -------------------------------------------------------------
  const state = {
    angleMode: Calc.DEFAULT_OPTIONS.angleMode,
    exact: Calc.DEFAULT_OPTIONS.exact,
    precision: Calc.DEFAULT_OPTIONS.precision,
    format: Calc.DEFAULT_OPTIONS.format,
    complex: Calc.DEFAULT_OPTIONS.complex,
    base: 'dec',
    keypadTab: 'basic',
    memory: engine.zeroValue ? engine.zeroValue() : { t: 'rat', n: 0n, d: 1n },
    vars: {},
    funcs: {},
    ans: [],
    history: [],
    lastResult: null,
    recallIndex: -1,
    recallDraft: '',
    statusTimer: null,
  };

  function readJson(key, fallback) {
    try {
      const raw = storage && storage.getItem(key);
      if (!raw) return fallback;
      return JSON.parse(raw);
    } catch { return fallback; }
  }

  function writeJson(key, value) {
    try { if (storage) storage.setItem(key, JSON.stringify(value)); } catch { /* storage may be disabled */ }
  }

  function savePrefs() {
    writeJson(prefsKey, {
      angleMode: state.angleMode,
      exact: state.exact,
      precision: state.precision,
      format: state.format,
      complex: state.complex,
      base: state.base,
      keypadTab: state.keypadTab,
      memory: encodeValue(state.memory),
      vars: Object.fromEntries(Object.entries(state.vars).map(([k, v]) => [k, encodeValue(v)]).filter(([, v]) => v)),
      funcs: Object.values(state.funcs).map(def => def.source).filter(Boolean),
      ans: state.ans.slice(0, 12).map(encodeValue).filter(Boolean),
    });
  }

  function saveHistory() {
    writeJson(historyKey, state.history.slice(0, historyLimit));
  }

  function normalizePrefs(raw) {
    const out = { ...Calc.DEFAULT_OPTIONS };
    if (!raw || typeof raw !== 'object') return out;
    if (['deg', 'rad', 'grad'].includes(raw.angleMode)) out.angleMode = raw.angleMode;
    out.exact = raw.exact !== false;
    const p = Number(raw.precision);
    if (Number.isFinite(p)) out.precision = Math.max(1, Math.min(15, Math.round(p)));
    if (['normal', 'scientific', 'engineering'].includes(raw.format)) out.format = raw.format;
    out.complex = raw.complex !== false;
    if (BASES.some(item => item.value === raw.base)) out.base = raw.base;
    if (KEYPAD_TABS.some(tab => tab.id === raw.keypadTab)) out.keypadTab = raw.keypadTab;
    return out;
  }

  function restore() {
    const saved = readJson(prefsKey, null);
    Object.assign(state, normalizePrefs(saved));
    if (saved && typeof saved === 'object') {
      const mem = decodeValue(saved.memory);
      if (mem) state.memory = mem;
      if (saved.vars && typeof saved.vars === 'object') {
        for (const [name, enc] of Object.entries(saved.vars)) {
          const dec = decodeValue(enc);
          if (dec) state.vars[name] = dec;
        }
      }
      if (Array.isArray(saved.funcs)) {
        for (const source of saved.funcs) {
          try { engine.evaluate(String(source), scopeOptions()); } catch { /* ignore broken definition */ }
        }
      }
      if (Array.isArray(saved.ans)) {
        state.ans = saved.ans.map(decodeValue).filter(Boolean).slice(0, 50);
      }
    }
    const hist = readJson(historyKey, []);
    if (Array.isArray(hist)) {
      state.history = hist.filter(h => h && typeof h.input === 'string').slice(0, historyLimit);
    }
  }

  // ---- DOM references ----------------------------------------------------
  const els = {
    entry: $('[data-calc-entry]'),
    preview: $('[data-calc-preview]'),
    result: $('[data-calc-result]'),
    resultMain: $('[data-calc-result-main]'),
    resultAlt: $('[data-calc-result-alt]'),
    resultTypeset: $('[data-calc-result-typeset]'),
    error: $('[data-calc-error]'),
    metaAngle: $('[data-calc-meta-angle]'),
    metaExact: $('[data-calc-meta-exact]'),
    metaPrecision: $('[data-calc-meta-precision]'),
    metaFormat: $('[data-calc-meta-format]'),
    metaMemory: $('[data-calc-meta-memory]'),
    memoryText: $('[data-calc-memory]'),
    keypad: $('[data-calc-keypad]'),
    history: $('[data-calc-history]'),
    precision: $('[data-calc-precision]'),
    format: $('[data-calc-format]'),
    status: $('[data-calc-status]'),
    clearHistory: $('[data-calc-clear-history]'),
  };
  if (!els.keypad) throw new Error('Calculator markup is missing the keypad container');

  restore();
  if (options.keypad === false) els.keypad.hidden = true;
  if (options.history === false) {
    const block = els.history && els.history.closest('.calc-side-block');
    if (block) block.hidden = true;
  }

  // ---- scientific keypad -------------------------------------------------
  let keypad = null;
  let entrySync = null;
  let syncingKeypadState = false;
  const entryAdapter = new InputHostAdapter(els.entry);

  function zeroMemoryValue() {
    return engine.zeroValue ? engine.zeroValue() : { t: 'rat', n: 0n, d: 1n };
  }

  function valueToKeypadNumber(value) {
    if (value === null || value === undefined) return 0;
    if (typeof value === 'number') return Number.isFinite(value) ? value : 0;
    if (value.t === 'num') return Number.isFinite(value.v) ? value.v : 0;
    if (value.t === 'bool') return value.v ? 1 : 0;
    if (value.t === 'rat') {
      try {
        const n = typeof engine.ratToNumber === 'function' ? engine.ratToNumber(value) : Calc.ratToNumber(value);
        return Number.isFinite(n) ? n : 0;
      } catch { return 0; }
    }
    if (value.t === 'cplx') {
      const im = value.im;
      const imZero = im && ((im.t === 'rat' && im.n === 0n) || (im.t === 'num' && im.v === 0));
      return imZero ? valueToKeypadNumber(value.re) : 0;
    }
    return 0;
  }

  function valueFromKeypadNumber(n) {
    if (!Number.isFinite(n)) return zeroMemoryValue();
    const make = typeof engine.makeRat === 'function' ? engine.makeRat : Calc.makeRat;
    if (Number.isInteger(n) && Number.isSafeInteger(n)) return make(BigInt(n), 1n);
    const m = /^(-?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(String(n));
    if (m) {
      try {
        const sign = m[1] === '-' ? -1n : 1n;
        const intPart = m[2];
        const fracPart = m[3] || '';
        const exp = parseInt(m[4] || '0', 10);
        const numerator = BigInt(intPart + fracPart) * sign;
        const scale = fracPart.length - exp;
        if (scale >= 0) return make(numerator, 10n ** BigInt(scale));
        return make(numerator * 10n ** BigInt(-scale), 1n);
      } catch { /* fall through to a numeric value */ }
    }
    return { t: 'num', v: n };
  }

  function formatValueInBase(value) {
    if (!value || state.base === 'dec') return null;
    const radix = state.base === 'hex' ? 16 : state.base === 'oct' ? 8 : state.base === 'bin' ? 2 : 0;
    if (!radix) return null;
    const prefix = state.base === 'hex' ? '0x' : state.base === 'oct' ? '0o' : '0b';
    if (value.t === 'rat' && value.d === 1n) {
      const n = value.n;
      const digits = (n < 0n ? -n : n).toString(radix).toUpperCase();
      return `${n < 0n ? '-' : ''}${prefix}${digits}`;
    }
    if (value.t === 'num' && Number.isFinite(value.v) && Number.isInteger(value.v)) {
      const n = value.v;
      const digits = Math.abs(n).toString(radix).toUpperCase();
      return `${n < 0 ? '-' : ''}${prefix}${digits}`;
    }
    return null;
  }

  function applyDisplayMode(result) {
    if (!result || typeof result !== 'object') return result;
    const baseDisplay = formatValueInBase(result.value);
    if (baseDisplay === null || baseDisplay === result.display) return result;
    return { ...result, display: baseDisplay, displayAlt: null, approximate: false, exact: baseDisplay, latex: baseDisplay };
  }

  function panelKeypadSnapshot() {
    return {
      angle: state.angleMode,
      exact: state.exact,
      format: state.format,
      precision: state.precision,
      base: state.base,
      complex: state.complex,
      memory: valueToKeypadNumber(state.memory),
    };
  }

  function syncKeypadFromPanel() {
    if (!keypad) return;
    syncingKeypadState = true;
    try { keypadState.set(panelKeypadSnapshot()); } finally { syncingKeypadState = false; }
  }

  const keypadState = new KeypadState({
    storage: null,
    initial: {
      angle: state.angleMode,
      exact: state.exact,
      format: state.format,
      precision: state.precision,
      base: state.base,
      complex: state.complex,
      tab: state.keypadTab,
      memory: valueToKeypadNumber(state.memory),
    },
  });

  keypad = new CalculatorKeypad(els.keypad, {
    state: keypadState,
    notation: 'plain',
    constantStyle: 'value',
    preserveFocus: true,
    enableShortcuts: true,
    shortcutScope: scope,
    externalCommands: true,
    onInsert(text, detail) {
      const insert = String(text ?? '');
      const caret = detail && Number.isFinite(detail.caret) ? detail.caret : insert.length;
      insertTextWithCaret(insert, caret);
      return true;
    },
    onCommand(name, payload) { return handleKeypadCommand(name, payload); },
    getValue() {
      const value = currentValue();
      if (value === null || value === undefined) return null;
      const n = valueToKeypadNumber(value);
      return Number.isFinite(n) ? n : null;
    },
    onAnnounce(message) { statusOnly(message); },
  });

  const offKeypadState = keypadState.onChange(({ state: snapshot, changed }) => {
    if (syncingKeypadState) return;
    const patch = {};
    if (changed.includes('angle')) patch.angleMode = snapshot.angle;
    if (changed.includes('exact')) patch.exact = snapshot.exact;
    if (changed.includes('format')) patch.format = snapshot.format;
    if (changed.includes('precision')) patch.precision = snapshot.precision;
    if (changed.includes('base')) patch.base = snapshot.base;
    if (changed.includes('complex')) patch.complex = snapshot.complex;
    if (changed.includes('tab')) {
      state.keypadTab = snapshot.tab;
      savePrefs();
    }
    if (changed.includes('memory')) {
      state.memory = valueFromKeypadNumber(snapshot.memory);
      savePrefs();
      syncModeControls();
    }
    if (Object.keys(patch).length) setMode(patch);
  });

  // ---- events ------------------------------------------------------------
  function on(event, handler) {
    if (!listeners.has(event)) listeners.set(event, new Set());
    listeners.get(event).add(handler);
    return () => listeners.get(event)?.delete(handler);
  }
  function emit(event, payload) {
    for (const fn of listeners.get(event) || []) {
      try { fn(payload); } catch (err) { console.error('calculator listener failed', err); }
    }
  }

  function announce(message, type = 'info') {
    if (els.status) els.status.textContent = message;
    if (toast) { try { toast(message, type); } catch { /* host toast is optional */ } }
    emit('status', { message, type });
  }

  function scopeOptions() {
    return {
      angleMode: state.angleMode,
      exact: state.exact,
      precision: state.precision,
      format: state.format,
      complex: state.complex,
      base: state.base,
      vars: state.vars,
      funcs: state.funcs,
      ans: state.ans,
      memory: state.memory,
    };
  }

  // ---- rendering ---------------------------------------------------------
  function formatNumberForDisplay(value, opts = {}) {
    try {
      const baseDisplay = formatValueInBase(value);
      if (baseDisplay !== null) return baseDisplay;
      return engine.formatValue(value, { ...scopeOptions(), ...opts }).display;
    } catch {
      return '0';
    }
  }

  function syncModeControls() {
    $$('[data-calc-angle]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.calcAngle === state.angleMode)));
    $$('[data-calc-exact]').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.calcExact === 'true') === state.exact)));
    const complexBtn = $('[data-calc-complex]');
    if (complexBtn) complexBtn.setAttribute('aria-pressed', String(state.complex));
    if (els.precision) els.precision.value = String(state.precision);
    if (els.format) els.format.value = state.format;
    if (els.metaAngle) els.metaAngle.textContent = state.angleMode.toUpperCase();
    if (els.metaExact) els.metaExact.textContent = state.exact ? 'Exact' : 'Decimal';
    if (els.metaPrecision) els.metaPrecision.textContent = `${state.precision} digits`;
    if (els.metaFormat) els.metaFormat.textContent = state.format === 'normal' ? 'Normal' : state.format === 'scientific' ? 'Scientific' : 'Engineering';
    const memText = formatNumberForDisplay(state.memory);
    if (els.metaMemory) els.metaMemory.textContent = `M = ${memText}`;
    if (els.memoryText) els.memoryText.textContent = memText;
  }

  function renderPreview() {
    if (!els.preview) return;
    const raw = els.entry.value.trim();
    if (!raw) {
      els.preview.innerHTML = '<span class="calc-preview-empty">Natural display preview</span>';
      return;
    }
    let latex = null;
    if (Calc.looksLikeLatex(raw)) latex = raw;
    else {
      const converted = engine.expressionToLatex(raw);
      if (converted.ok) latex = converted.latex;
    }
    if (!latex) {
      try {
        const rep = Advanced.evaluate(raw, advancedOptions());
        if (rep && rep.ok && rep.latex) latex = rep.latex;
      } catch { /* ignore preview errors */ }
    }
    if (!latex) { els.preview.textContent = raw; return; }
    try {
      els.preview.innerHTML = renderLatex(latex, 24);
    } catch {
      els.preview.textContent = raw;
    }
  }

  function clearError() {
    if (!els.error) return;
    els.error.hidden = true;
    els.error.textContent = '';
  }

  function showError(error) {
    const message = error && error.message ? error.message : 'The expression could not be evaluated.';
    const where = error && Number.isFinite(error.position) ? ` (at character ${error.position + 1})` : '';
    if (els.error) {
      els.error.hidden = false;
      els.error.textContent = `${message}${where}`;
    }
    if (els.resultMain) els.resultMain.textContent = '—';
    if (els.resultAlt) els.resultAlt.textContent = '';
    if (els.resultTypeset) { els.resultTypeset.hidden = true; els.resultTypeset.innerHTML = ''; }
    state.lastResult = null;
    updateActionState();
    announce(message, 'error');
  }

  function updateActionState() {
    const ready = !!state.lastResult;
    $$('[data-calc-action]').forEach(btn => {
      if (['copy', 'copy-eq', 'insert', 'insert-eq', 'reuse'].includes(btn.dataset.calcAction)) btn.disabled = !ready;
    });
  }

  function showResult(result) {
    clearError();
    state.lastResult = result;
    if (els.resultMain) els.resultMain.textContent = result.display ?? '';
    const alt = result.displayAlt && result.displayAlt !== result.display
      ? `${result.approximate ? '≈' : '='} ${result.displayAlt}`
      : (result.approximate ? '≈' : '');
    if (els.resultAlt) els.resultAlt.textContent = alt;
    if (els.resultTypeset) {
      const latex = result.latex;
      if (latex && /[\\^_{}]/.test(latex)) {
        try {
          els.resultTypeset.innerHTML = renderLatex(latex, 28);
          els.resultTypeset.hidden = false;
        } catch {
          els.resultTypeset.hidden = true;
          els.resultTypeset.innerHTML = '';
        }
      } else {
        els.resultTypeset.hidden = true;
        els.resultTypeset.innerHTML = '';
      }
    }
    updateActionState();
    const spoken = `${result.display}${alt ? ` ${alt.replace('=', 'equals')}` : ''}`;
    if (els.status) els.status.textContent = result.type === 'function' ? result.display : `= ${spoken}`;
  }

  function resetResultDisplay() {
    state.lastResult = null;
    if (els.resultMain) els.resultMain.textContent = '0';
    if (els.resultAlt) els.resultAlt.textContent = '';
    if (els.resultTypeset) { els.resultTypeset.hidden = true; els.resultTypeset.innerHTML = ''; }
    clearError();
    updateActionState();
  }

  function historyTimeLabel(ts) {
    try {
      return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch { return ''; }
  }

  function renderHistory() {
    if (!els.history) return;
    if (!state.history.length) {
      els.history.innerHTML = '<div class="empty-state calc-history-empty"><strong>No calculations yet</strong>Results you calculate appear here, ready to reuse or insert into the editor.</div>';
      return;
    }
    els.history.innerHTML = state.history.map(item => {
      const alt = item.displayAlt && item.displayAlt !== item.display ? ` (${item.displayAlt})` : '';
      return `<div class="calc-history-item" role="listitem" data-history-id="${esc(item.id)}">
        <button type="button" class="calc-history-main" data-history-load title="Load this expression into the entry" aria-label="Load ${esc(item.input)}">
          <span class="calc-history-expr">${esc(item.input)}</span>
          <span class="calc-history-result">= ${esc(item.display)}<span class="calc-history-alt">${esc(alt)}</span></span>
          <span class="calc-history-time">${esc(historyTimeLabel(item.time))}${item.meta && item.meta.angleMode ? ` · ${esc(item.meta.angleMode.toUpperCase())}` : ''}</span>
        </button>
        <div class="calc-history-actions">
          <button type="button" class="small-btn" data-history-insert title="Insert expression = result into the editor">Insert</button>
          <button type="button" class="small-btn" data-history-copy title="Copy expression = result">Copy</button>
          <button type="button" class="small-btn danger" data-history-delete aria-label="Delete history entry ${esc(item.input)}" title="Delete this history entry">×</button>
        </div>
      </div>`;
    }).join('');
  }

  function pushHistory(result) {
    const item = {
      id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`,
      input: result.input,
      display: result.display,
      displayAlt: result.displayAlt || null,
      exact: result.exact || null,
      decimal: result.decimal || null,
      latex: result.latex || '',
      exprLatex: result.exprLatex || '',
      equationLatex: result.equationLatex || '',
      type: result.type,
      time: Date.now(),
      meta: result.meta || { angleMode: state.angleMode, exact: state.exact, precision: state.precision, format: state.format },
    };
    state.history.unshift(item);
    if (state.history.length > historyLimit) state.history.length = historyLimit;
    saveHistory();
    renderHistory();
    emit('history', state.history);
  }

  // ---- offline symbolic CAS commands (simplify, expand, factor, ...) ------
  const PARTIAL_FRACTION_COMMANDS = new Set([
    'partfrac', 'apart', 'partfractions', 'partialfraction', 'partialfractions', 'partial_fraction', 'partial_fractions',
  ]);

  function splitCommandArgs(text) {
    const args = [];
    let depth = 0;
    let start = 0;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (ch === '(' || ch === '[' || ch === '{') depth += 1;
      else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
      else if (ch === ',' && depth === 0) {
        args.push(text.slice(start, i));
        start = i + 1;
      }
    }
    args.push(text.slice(start));
    return args;
  }

  function evaluateCasCommand(raw) {
    const m = /^\s*(simplify|expand|factor|cancel|combine|partfrac|apart|partfractions|partialfraction|partialfractions|partial_fraction|partial_fractions)\s*\(([\s\S]+)\)\s*$/i.exec(raw);
    if (!m) return null;
    const cmd = m[1].toLowerCase();
    const isPartial = PARTIAL_FRACTION_COMMANDS.has(cmd);
    const name = isPartial ? 'partialFractions' : cmd;
    const fn = CAS[name];
    if (typeof fn !== 'function') return null;
    try {
      let node;
      if (isPartial) {
        const args = splitCommandArgs(m[2]);
        const exprText = (args[0] || '').trim();
        if (!exprText) throw new Error('partfrac expects an expression');
        if (args.length > 2) throw new Error('partfrac expects an expression and an optional variable');
        const opts = {};
        if (args[1] !== undefined) {
          const variable = args[1].trim();
          if (!/^[A-Za-z][A-Za-z0-9_]*$/.test(variable)) throw new Error('partfrac expects a variable as its second argument');
          opts.variable = variable;
        }
        node = fn(exprText, opts);
      } else {
        node = fn(m[2].trim());
      }
      const text = CAS.toText(node);
      const latex = CAS.toLatex(node);
      return {
        ok: true, input: raw, display: text, displayAlt: null, approximate: false,
        exact: text, decimal: null, latex, exprLatex: latex, equationLatex: '',
        type: 'symbolic', value: null, steps: [],
        meta: { angleMode: state.angleMode, exact: state.exact, precision: state.precision, format: state.format },
      };
    } catch (err) {
      return { ok: false, error: { message: err && err.message ? err.message : String(err), code: err && err.name ? err.name : 'CAS_ERROR' } };
    }
  }

  // ---- advanced engine fallback (matrices, solving, calculus, statistics) --
  function advancedOptions() {
    return {
      angleMode: state.angleMode,
      complex: state.complex,
      precision: state.precision,
      numberFormat: state.format === 'normal' ? 'normal' : state.format,
      solve: true,
    };
  }

  function formatAdvancedReport(report, raw) {
    const exact = report.exact ?? '';
    const decimal = report.decimal ?? '';
    let display = '';
    let displayAlt = null;
    let approximate = false;
    if (report.kind === 'solution' || report.kind === 'equation') {
      display = exact || decimal || report.latex || '';
    } else if (report.kind === 'symbolic') {
      display = exact || report.latex || '';
      if (report.latex && report.latex !== display) displayAlt = report.latex;
    } else if (report.kind === 'matrix' || report.kind === 'vector') {
      display = exact || decimal || report.latex || '';
    } else if (state.exact) {
      display = exact || decimal;
      if (decimal && decimal !== display) displayAlt = decimal;
    } else {
      display = decimal || exact;
      if (exact && exact !== display) displayAlt = exact;
      approximate = !!decimal && !!exact && decimal !== exact;
    }
    if (!display) display = report.latex || '';
    return {
      ok: true,
      input: raw,
      display,
      displayAlt,
      approximate,
      exact: exact || null,
      decimal: decimal || null,
      latex: report.latex || '',
      exprLatex: report.latex || '',
      equationLatex: '',
      type: report.kind || 'number',
      value: report.value,
      steps: Array.isArray(report.steps) ? report.steps : [],
      meta: { angleMode: state.angleMode, exact: state.exact, precision: state.precision, format: state.format },
    };
  }

  function evaluateAdvanced(raw) {
    try {
      const report = Advanced.evaluate(raw, advancedOptions());
      if (!report || report.ok === false) return null;
      return formatAdvancedReport(report, raw);
    } catch { return null; }
  }

  // ---- evaluation --------------------------------------------------------
  function run(inputOverride) {
    let raw = String(inputOverride ?? els.entry.value ?? '').trim();
    if (!raw) {
      showError({ message: 'Enter an expression to calculate.', code: 'EMPTY' });
      return { ok: false, error: { code: 'EMPTY', message: 'Enter an expression to calculate.' } };
    }
    const balanced = balanceParens(raw);
    if (balanced !== raw && inputOverride === undefined) {
      raw = balanced;
      setEntryValue(balanced, balanced.length);
      renderPreview();
    }
    const casResult = evaluateCasCommand(raw);
    if (casResult) {
      if (!casResult.ok) {
        showError(casResult.error);
        emit('error', casResult.error);
        return casResult;
      }
      showResult(casResult);
      pushHistory(casResult);
      savePrefs();
      emit('calculate', casResult);
      return casResult;
    }
    let result;
    try {
      result = engine.evaluate(raw, scopeOptions());
    } catch (err) {
      result = { ok: false, error: { message: err && err.message ? err.message : String(err), code: err && err.code ? err.code : 'ERROR' } };
    }
    if (!result || !result.ok) {
      const fallback = evaluateAdvanced(raw);
      if (fallback) result = fallback;
    }
    if (!result || !result.ok) {
      const error = (result && result.error) || { message: 'The expression could not be evaluated.', code: 'ERROR' };
      showError(error);
      emit('error', error);
      return { ok: false, error };
    }
    result = applyDisplayMode(result);
    if (result.value !== null && result.value !== undefined) {
      state.ans.unshift(result.value);
      if (state.ans.length > 50) state.ans.length = 50;
    }
    showResult(result);
    pushHistory(result);
    savePrefs();
    emit('calculate', result);
    return result;
  }

  // ---- entry editing -----------------------------------------------------
  function onEntryInput() {
    clearError();
    state.recallIndex = -1;
    renderPreview();
  }

  function setEntryValue(text, caret) {
    const input = els.entry;
    const next = String(text ?? '');
    const pos = caret === null || caret === undefined
      ? next.length
      : Math.max(0, Math.min(next.length, Math.round(Number(caret)) || 0));
    if (entrySync) entrySync(next, pos);
    else input.value = next;
    try { input.setSelectionRange(pos, pos); } catch { /* ignore */ }
    return pos;
  }

  function insertTextWithCaret(text, caret) {
    const input = els.entry;
    const value = String(input.value ?? '');
    const start = Number.isInteger(input.selectionStart) ? input.selectionStart : value.length;
    const end = Number.isInteger(input.selectionEnd) ? input.selectionEnd : start;
    const insert = String(text ?? '');
    const next = value.slice(0, start) + insert + value.slice(end);
    const offset = caret === null || caret === undefined
      ? insert.length
      : Math.max(0, Math.min(insert.length, Math.round(Number(caret)) || 0));
    setEntryValue(next, start + offset);
    input.focus();
    onEntryInput();
  }

  function insertText(text, back = 0) {
    const insert = String(text ?? '');
    const offset = Math.max(0, Math.min(insert.length, Number(back) || 0));
    insertTextWithCaret(insert, insert.length - offset);
  }

  function deleteBack() {
    const input = els.entry;
    const value = String(input.value ?? '');
    const start = Number.isInteger(input.selectionStart) ? input.selectionStart : value.length;
    const end = Number.isInteger(input.selectionEnd) ? input.selectionEnd : start;
    let next = value;
    let pos = start;
    if (start !== end) {
      next = value.slice(0, start) + value.slice(end);
      pos = start;
    } else if (start > 0) {
      next = value.slice(0, start - 1) + value.slice(start);
      pos = start - 1;
    }
    setEntryValue(next, pos);
    input.focus();
    onEntryInput();
  }

  function clearEntry() {
    setEntryValue('', 0);
    state.recallIndex = -1;
    resetResultDisplay();
    renderPreview();
    els.entry.focus();
  }

  function recall(direction) {
    if (!state.history.length) return;
    if (state.recallIndex === -1) state.recallDraft = els.entry.value;
    let idx = state.recallIndex + direction;
    if (idx < -1) idx = -1;
    if (idx >= state.history.length) idx = state.history.length - 1;
    state.recallIndex = idx;
    const next = idx === -1 ? state.recallDraft : state.history[idx].input;
    setEntryValue(next, String(next ?? '').length);
    clearError();
    renderPreview();
  }

  function currentValue() {
    if (state.lastResult && state.lastResult.value !== null && state.lastResult.value !== undefined) return state.lastResult.value;
    if (!els.entry.value.trim()) return null;
    const res = run();
    return res && res.ok ? res.value : null;
  }

  // ---- editor insertion --------------------------------------------------
  function editorApi() {
    if (options.editor) return options.editor;
    if (typeof window !== 'undefined' && window.EquationEditor && window.EquationEditor.api) return window.EquationEditor.api;
    return null;
  }

  function insertIntoLatex(latex, payload) {
    if (!latex) { announce('There is no result to insert yet.', 'info'); return false; }
    const payloadOut = { ...payload, latex };
    const handled = typeof options.onInsert === 'function' ? options.onInsert(payloadOut) : undefined;
    if (handled === true) { emit('insert', payloadOut); return true; }
    if (handled === false) { announce('The editor is not available in this view.', 'error'); return false; }
    const api = editorApi();
    if (api && typeof api.insertLatex === 'function') {
      try {
        api.insertLatex(latex);
        if (options.onInserted) options.onInserted(payloadOut);
        emit('insert', payloadOut);
        return true;
      } catch (err) {
        announce(`Could not insert into the editor: ${err && err.message ? err.message : err}`, 'error');
        return false;
      }
    }
    // No editor attached: dispatch an event and copy the LaTeX so nothing is lost.
    let eventHandled = false;
    if (typeof CustomEvent !== 'undefined' && typeof doc.dispatchEvent === 'function') {
      const ev = new CustomEvent('calculator:insert', { detail: payloadOut, cancelable: true });
      eventHandled = !doc.dispatchEvent(ev);
    }
    if (!eventHandled) {
      copyText(latex);
      announce('No editor is connected — the LaTeX was copied to the clipboard instead.', 'info');
    }
    emit('insert', payloadOut);
    return true;
  }

  function insertResult(kind = 'result') {
    const res = state.lastResult;
    if (!res) { announce('Calculate a result first.', 'info'); return false; }
    if (kind === 'equation') {
      return insertIntoLatex(res.equationLatex || res.latex, { kind: 'equation', latex: res.equationLatex, text: `${res.input} = ${res.display}`, result: res });
    }
    if (kind === 'expression') {
      return insertIntoLatex(res.exprLatex || res.latex, { kind: 'expression', latex: res.exprLatex, text: res.input, result: res });
    }
    return insertIntoLatex(res.latex, { kind: 'result', latex: res.latex, text: res.display, result: res });
  }

  function statusOnly(message) {
    if (els.status) els.status.textContent = message;
    emit('status', { message, type: 'info' });
  }

  async function copyAction(kind) {
    const res = state.lastResult;
    if (!res) return false;
    const text = kind === 'equation' ? `${res.input} = ${res.display}` : res.display;
    const ok = await copyText(text);
    const message = ok ? 'Copied to the clipboard' : 'Copy failed — select the text manually';
    // A host-provided copyText usually reports success itself; avoid duplicate toasts.
    if (options.copyText) statusOnly(message);
    else announce(message, ok ? 'success' : 'error');
    return ok;
  }

  // ---- keypad commands ---------------------------------------------------
  function handleKeypadCommand(name, payload) {
    if (name.startsWith('mode.')) return applyKeypadModeCommand(name, payload);
    if (name.startsWith('memory.')) return applyKeypadMemoryCommand(name);
    switch (name) {
      case 'calc.evaluate': run(); return true;
      case 'entry.clear': clearEntry(); return true;
      case 'entry.backspace': deleteBack(); return true;
      case 'entry.negate': negateEntry(); return true;
      case 'history.prev': recall(1); return true;
      default: return false;
    }
  }

  function applyKeypadModeCommand(name, payload) {
    const cycle = (list, current) => list[(list.indexOf(current) + 1) % list.length];
    const angleValues = ANGLES.map(item => item.value);
    const formatValues = FORMATS.map(item => item.value);
    const baseValues = BASES.map(item => item.value);
    const patch = {};
    switch (name) {
      case 'mode.angle.cycle': patch.angleMode = cycle(angleValues, state.angleMode); break;
      case 'mode.angle.set': if (angleValues.includes(payload?.value)) patch.angleMode = payload.value; break;
      case 'mode.exact.toggle': patch.exact = !state.exact; break;
      case 'mode.exact.set': patch.exact = !!payload?.value; break;
      case 'mode.format.cycle': patch.format = cycle(formatValues, state.format); break;
      case 'mode.format.set': if (formatValues.includes(payload?.value)) patch.format = payload.value; break;
      case 'mode.precision.inc': patch.precision = Math.min(15, state.precision + 1); break;
      case 'mode.precision.dec': patch.precision = Math.max(1, state.precision - 1); break;
      case 'mode.precision.set': patch.precision = payload?.value; break;
      case 'mode.precision.cycle': patch.precision = PRECISION_PRESETS.find(p => p > state.precision) ?? PRECISION_PRESETS[0]; break;
      case 'mode.base.cycle': patch.base = cycle(baseValues, state.base); break;
      case 'mode.base.set': if (baseValues.includes(payload?.value)) patch.base = payload.value; break;
      case 'mode.complex.toggle': patch.complex = !state.complex; break;
      case 'mode.complex.set': patch.complex = !!payload?.value; break;
      default: return false;
    }
    setMode(patch);
    return true;
  }

  function applyKeypadMemoryCommand(name) {
    switch (name) {
      case 'memory.clear':
        state.memory = zeroMemoryValue();
        syncKeypadFromPanel();
        savePrefs();
        syncModeControls();
        announce('Memory cleared');
        return true;
      case 'memory.recall':
        insertText(formatNumberForDisplay(state.memory).replace(/,/g, ''));
        return true;
      case 'memory.store': {
        const v = currentValue();
        if (v === null || v === undefined) { announce('Nothing to store in memory yet.', 'info'); return true; }
        state.memory = v;
        syncKeypadFromPanel();
        savePrefs();
        syncModeControls();
        announce('Stored in memory');
        return true;
      }
      case 'memory.add': case 'memory.subtract': {
        const v = currentValue();
        if (v === null || v === undefined) { announce('Nothing to add to memory yet.', 'info'); return true; }
        try {
          state.memory = name === 'memory.add' ? engine.addValues(state.memory, v) : engine.subtractValues(state.memory, v);
          syncKeypadFromPanel();
          savePrefs();
          syncModeControls();
          announce(name === 'memory.add' ? 'Added to memory' : 'Subtracted from memory');
        } catch (err) {
          announce(err && err.message ? err.message : 'Memory update failed', 'error');
        }
        return true;
      }
      default: return false;
    }
  }

  function negateEntry() {
    try {
      entryAdapter.negate();
    } catch {
      insertText('-');
      return;
    }
    if (entrySync) entrySync(els.entry.value, els.entry.selectionStart ?? els.entry.value.length);
    els.entry.focus();
    onEntryInput();
  }

  /** Route a keypad identifier (including compact-keypad aliases) to the keypad. */
  function handleKey(key) {
    const raw = String(key ?? '');
    if (!raw) return;
    const id = LEGACY_KEY_ALIASES[raw] || raw;
    if (keypad) keypad.press(id);
  }

  // ---- event bindings ----------------------------------------------------
  els.entry.addEventListener('input', onEntryInput, { signal });
  els.entry.addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      if (e.ctrlKey || e.metaKey) { e.preventDefault(); if (insertResult('result')) announce('Inserted into the editor', 'success'); return; }
      e.preventDefault();
      run();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      if (els.entry.value) clearEntry(); else clearError();
    } else if (e.key === 'ArrowUp') {
      if (state.history.length) { e.preventDefault(); recall(1); }
    } else if (e.key === 'ArrowDown') {
      if (state.recallIndex >= 0) { e.preventDefault(); recall(-1); }
    }
  }, { signal });

  // Panel-level keyboard support when focus is not in a form control
  scope.addEventListener('keydown', e => {
    const tag = (e.target && e.target.tagName || '').toLowerCase();
    if (['input', 'select', 'textarea', 'button'].includes(tag)) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Enter') { e.preventDefault(); run(); }
    else if (e.key === 'Escape') { e.preventDefault(); clearEntry(); }
    else if (e.key === 'Backspace') { e.preventDefault(); deleteBack(); }
    else if (e.key.length === 1) { e.preventDefault(); els.entry.focus(); insertText(e.key); }
  }, { signal });

  scope.addEventListener('click', e => {
    if (e.target.closest('[data-calc-run]')) { run(); return; }
    const angleBtn = e.target.closest('[data-calc-angle]');
    if (angleBtn) { setMode({ angleMode: angleBtn.dataset.calcAngle }); return; }
    const exactBtn = e.target.closest('[data-calc-exact]');
    if (exactBtn) { setMode({ exact: exactBtn.dataset.calcExact === 'true' }); return; }
    const complexBtn = e.target.closest('[data-calc-complex]');
    if (complexBtn) { setMode({ complex: complexBtn.getAttribute('aria-pressed') !== 'true' }); return; }
    const actionBtn = e.target.closest('[data-calc-action]');
    if (actionBtn) {
      const action = actionBtn.dataset.calcAction;
      if (action === 'copy') copyAction('result');
      else if (action === 'copy-eq') copyAction('equation');
      else if (action === 'insert') { if (insertResult('result')) announce('Inserted into the editor', 'success'); }
      else if (action === 'insert-eq') { if (insertResult('equation')) announce('Inserted expression and result into the editor', 'success'); }
      else if (action === 'reuse') {
        const res = state.lastResult;
        if (!res) return;
        if (res.type === 'function') { announce('A function definition has no value to reuse.', 'info'); return; }
        const text = res.type === 'boolean' ? res.display : (res.exact || res.decimal || res.display || '');
        if (!text) return;
        setEntryValue(String(text), String(text).length);
        els.entry.focus();
        renderPreview();
      }
      return;
    }
    const histLoad = e.target.closest('[data-history-load]');
    if (histLoad) {
      const id = histLoad.closest('[data-history-id]')?.dataset.historyId;
      const item = state.history.find(h => h.id === id);
      if (!item) return;
      setEntryValue(item.input, String(item.input ?? '').length);
      els.entry.focus();
      clearError();
      renderPreview();
      return;
    }
    const histInsert = e.target.closest('[data-history-insert]');
    if (histInsert) {
      const id = histInsert.closest('[data-history-id]')?.dataset.historyId;
      const item = state.history.find(h => h.id === id);
      if (!item) return;
      insertIntoLatex(item.equationLatex || item.latex, { kind: 'equation', latex: item.equationLatex || item.latex, text: `${item.input} = ${item.display}`, historyItem: item });
      return;
    }
    const histCopy = e.target.closest('[data-history-copy]');
    if (histCopy) {
      const id = histCopy.closest('[data-history-id]')?.dataset.historyId;
      const item = state.history.find(h => h.id === id);
      if (!item) return;
      copyText(`${item.input} = ${item.display}`).then(ok => announce(ok ? 'Copied to the clipboard' : 'Copy failed', ok ? 'success' : 'error'));
      return;
    }
    const histDel = e.target.closest('[data-history-delete]');
    if (histDel) {
      const id = histDel.closest('[data-history-id]')?.dataset.historyId;
      state.history = state.history.filter(h => h.id !== id);
      saveHistory();
      renderHistory();
      emit('history', state.history);
      return;
    }
  }, { signal });

  els.precision.addEventListener('change', () => {
    const p = Number(els.precision.value);
    setMode({ precision: Number.isFinite(p) ? Math.max(1, Math.min(15, Math.round(p))) : 12 });
  }, { signal });

  els.format.addEventListener('change', () => setMode({ format: els.format.value }), { signal });

  els.clearHistory.addEventListener('click', () => {
    state.history = [];
    saveHistory();
    renderHistory();
    announce('History cleared');
    emit('history', state.history);
  }, { signal });

  function setMode(patch) {
    if (!patch || typeof patch !== 'object') return;
    if (patch.angleMode !== undefined && ANGLES.some(item => item.value === patch.angleMode)) state.angleMode = patch.angleMode;
    if (patch.exact !== undefined) state.exact = !!patch.exact;
    if (patch.precision !== undefined) state.precision = Math.max(1, Math.min(15, Math.round(Number(patch.precision) || 12)));
    if (patch.format !== undefined && FORMATS.some(item => item.value === patch.format)) state.format = patch.format;
    if (patch.base !== undefined && BASES.some(item => item.value === patch.base)) state.base = patch.base;
    if (patch.complex !== undefined) state.complex = !!patch.complex;
    syncKeypadFromPanel();
    syncModeControls();
    savePrefs();
    renderPreview();
    if (state.lastResult) {
      const res = engine.evaluate(state.lastResult.input, scopeOptions());
      if (res.ok) showResult(applyDisplayMode(res));
    }
    emit('mode', getState());
  }

  // ---- public controller -------------------------------------------------
  function getState() {
    return {
      angleMode: state.angleMode,
      exact: state.exact,
      precision: state.precision,
      format: state.format,
      base: state.base,
      complex: state.complex,
      keypadTab: state.keypadTab,
      memory: formatNumberForDisplay(state.memory),
      expression: els.entry.value,
      result: state.lastResult ? { ...state.lastResult } : null,
      history: state.history.map(h => ({ ...h })),
      vars: Object.keys(state.vars),
      funcs: Object.keys(state.funcs),
    };
  }

  const controller = {
    root: scope,
    evaluate(input) { return run(input); },
    submit() { return run(); },
    setExpression(text) {
      const next = String(text ?? '');
      setEntryValue(next, next.length);
      clearError();
      renderPreview();
      return controller;
    },
    getExpression() { return els.entry.value; },
    clearEntry,
    focus() { els.entry.focus(); return controller; },
    insertText(text, back = 0) { insertText(String(text ?? ''), back); return controller; },
    /** Mirror entry text and caret into an attached natural-display entry. */
    setEntryTextSync(fn) {
      entrySync = typeof fn === 'function' ? fn : null;
      return controller;
    },
    handleKey(key) { handleKey(String(key)); return controller; },
    deleteBack,
    setMode,
    getState,
    insertResult,
    copyResult() { return copyAction('result'); },
    copyEquation() { return copyAction('equation'); },
    clearHistory() { state.history = []; saveHistory(); renderHistory(); emit('history', state.history); },
    getHistory() { return state.history.map(h => ({ ...h })); },
    setHistory(entries) {
      state.history = Array.isArray(entries) ? entries.filter(h => h && typeof h.input === 'string').slice(0, historyLimit) : [];
      saveHistory();
      renderHistory();
      emit('history', state.history);
      return controller;
    },
    on,
    destroy() {
      abort.abort();
      listeners.clear();
      if (typeof offKeypadState === 'function') offKeypadState();
      if (keypad) {
        keypad.destroy();
        keypad = null;
      }
      entrySync = null;
    },
  };

  syncModeControls();
  updateActionState();
  renderHistory();
  renderPreview();
  return controller;
}

export default { mountCalculatorPanel, CALCULATOR_PANEL_HTML, LEGACY_KEY_ALIASES, balanceParens };
