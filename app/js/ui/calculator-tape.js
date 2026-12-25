/**
 * Formularly — calculator result card and history tape.
 *
 * A self-contained UI component for the calculator workspace. It renders:
 *   • a mode bar with Exact/Decimal display, significant digits, number format
 *     (normal, scientific, engineering) and an always-visible angle mode;
 *   • the current result card with copy / insert / reuse actions and typeset
 *     maths when a LaTeX renderer is supplied;
 *   • an Ans row with the most recent answers;
 *   • a persistent history tape with click-to-reuse, insert, copy and delete.
 *
 * All dynamic text is escaped. Every interactive control is a real button,
 * input or select with a visible text label (or an aria-label for +/− step
 * buttons), so the whole panel works from the keyboard and with screen
 * readers. Settings and history are stored in localStorage; when storage is
 * unavailable the component keeps working in memory.
 *
 * Usage:
 *   import { createCalculatorTape } from './ui/calculator-tape.js';
 *   const tape = createCalculatorTape({
 *     mount: document.getElementById('calculator-tape'),
 *     editor: state.editor,              // optional: insert nodes directly
 *     parseLatex,                        // optional: parser for insertion
 *     renderLatex: (latex, opts) => svg, // optional: typeset results
 *     input: document.getElementById('calc-entry'), // optional: reuse target
 *     onReuse: (text, info) => {},
 *     onInsert: (payload) => {},
 *     notify: (message, type) => {},
 *   });
 */

import {
  ANGLE_LABELS,
  ANGLE_MODES,
  ANGLE_NAMES,
  DEFAULT_MAX_HISTORY,
  FORMATS,
  MAX_DIGITS,
  MIN_DIGITS,
  CalculatorTapeStore,
  buildInsertPayload,
  clampDigits,
  formatEntryTime,
  normalizeAngleMode,
  normalizeResult,
  resultViews,
  sanitizeEntry,
} from '../core/calculator-format.js';

export {
  buildInsertPayload,
  formatRational,
  formatValue,
  parseRational,
  resultViews,
} from '../core/calculator-format.js';

let instanceCounter = 0;

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const SUBSCRIPT_DIGITS = ['₀', '₁', '₂', '₃', '₄', '₅', '₆', '₇', '₈', '₉'];
export function subscriptNumber(n) {
  return String(n).split('').map(ch => SUBSCRIPT_DIGITS[Number(ch)] ?? ch).join('');
}

export function ansLabel(index) {
  return index === 1 ? 'Ans' : `Ans${subscriptNumber(index)}`;
}

function kindLabel(kind) {
  const k = String(kind || '').toLowerCase();
  if (k === 'number' || k === 'math' || k === 'expression' || k === '') return '';
  if (k === 'equation') return 'Equation';
  if (k === 'chemistry') return 'Chemistry';
  if (k === 'matrix') return 'Matrix';
  if (k === 'calculus') return 'Calculus';
  return k.charAt(0).toUpperCase() + k.slice(1);
}

function renderTypeset(renderLatex, latex, plain, opts = {}) {
  if (typeof renderLatex === 'function' && latex) {
    try {
      const svg = renderLatex(latex, {
        fontSize: opts.fontSize || 30,
        display: true,
        color: 'currentColor',
      });
      if (typeof svg === 'string' && svg.trim()) {
        return `<span class="calc-typeset" role="img" aria-label="${escapeHtml(plain)}">${svg}</span>`;
      }
      if (svg && typeof svg.svg === 'string' && svg.svg.trim()) {
        return `<span class="calc-typeset" role="img" aria-label="${escapeHtml(plain)}">${svg.svg}</span>`;
      }
    } catch { /* fall back to plain maths text */ }
  }
  return `<span class="calc-math-text">${escapeHtml(plain)}</span>`;
}

// ---------------------------------------------------------------------------
// Pure markup builders (also exported for unit tests)
// ---------------------------------------------------------------------------

export function renderShellMarkup(settings = {}) {
  const s = {
    exact: settings.exact !== false,
    digits: clampDigits(settings.digits),
    format: FORMATS.includes(settings.format) ? settings.format : 'normal',
    angleMode: normalizeAngleMode(settings.angleMode),
  };
  const id = `calc-tape-${++instanceCounter}`;
  return `
<section class="calc-tape" data-calc-tape aria-label="Calculator results and history">
  <header class="calc-tape-head">
    <div class="calc-tape-brand">
      <span class="calc-tape-mark" aria-hidden="true">e<sup>iπ</sup></span>
      <div class="calc-tape-heading">
        <h2>Result &amp; history</h2>
        <p>Exact and decimal results, ready to reuse</p>
      </div>
    </div>
    <span class="calc-tape-pill" data-role="history-count">0 saved</span>
  </header>

  <div class="calc-modebar" role="group" aria-label="Result format and angle mode">
    <div class="calc-control" role="group" aria-label="Result display">
      <span class="calc-control-label">Result</span>
      <div class="calc-segmented">
        <button type="button" data-action="set-exact" data-value="exact" aria-pressed="${s.exact ? 'true' : 'false'}" title="Show exact values such as fractions and surds">Exact</button>
        <button type="button" data-action="set-exact" data-value="decimal" aria-pressed="${s.exact ? 'false' : 'true'}" title="Show decimal values">Decimal</button>
      </div>
    </div>

    <div class="calc-control">
      <label class="calc-control-label" for="${id}-digits">Digits</label>
      <span class="calc-digits">
        <button type="button" class="calc-step" data-action="digits-down" aria-label="Decrease precision">−</button>
        <input id="${id}-digits" type="number" inputmode="numeric" min="${MIN_DIGITS}" max="${MAX_DIGITS}" step="1" data-role="digits" value="${s.digits}" aria-label="Precision in significant digits">
        <button type="button" class="calc-step" data-action="digits-up" aria-label="Increase precision">+</button>
      </span>
    </div>

    <label class="calc-control">
      <span class="calc-control-label">Format</span>
      <select data-role="format" aria-label="Number format">
        <option value="normal"${s.format === 'normal' ? ' selected' : ''}>Normal</option>
        <option value="scientific"${s.format === 'scientific' ? ' selected' : ''}>Scientific</option>
        <option value="engineering"${s.format === 'engineering' ? ' selected' : ''}>Engineering</option>
      </select>
    </label>

    <div class="calc-control calc-control-angle" role="group" aria-label="Angle mode">
      <span class="calc-control-label">Angle</span>
      <div class="calc-segmented calc-angle-seg">
        ${ANGLE_MODES.map(mode => `<button type="button" data-action="set-angle" data-value="${mode}" aria-pressed="${s.angleMode === mode ? 'true' : 'false'}" title="${ANGLE_NAMES[mode]}">${ANGLE_LABELS[mode]}</button>`).join('')}
      </div>
    </div>
  </div>

  <div class="calc-answers" data-role="answers" aria-label="Previous answers"></div>
  <div class="calc-result" data-role="result" aria-live="polite" aria-atomic="true"></div>
  <div class="calc-sr" data-role="announcer" role="status" aria-live="polite" aria-atomic="true"></div>

  <div class="calc-history-head">
    <h3>History</h3>
    <div class="calc-history-tools">
      <button type="button" class="calc-btn calc-btn-quiet" data-action="undo-clear" hidden>Undo clear</button>
      <button type="button" class="calc-btn calc-btn-quiet calc-btn-danger" data-action="clear-history" disabled>Clear history</button>
    </div>
  </div>
  <div class="calc-history-wrap" data-role="history-wrap"></div>
</section>`;
}

export function renderResultEmpty() {
  return `<div class="calc-result-empty">
    <strong>No result yet</strong>
    <span>Calculate an expression and its exact and decimal forms appear here, ready to copy or insert into the editor.</span>
  </div>`;
}

export function renderAnswersStrip(answers = []) {
  if (!answers.length) {
    return `<span class="calc-control-label">Ans</span><span class="calc-answers-empty">No previous answers yet</span>`;
  }
  const chips = answers.map(ans => {
    const label = ansLabel(ans.index);
    const text = ans.text || '';
    return `<button type="button" class="calc-ans-chip${ans.index === 1 ? ' calc-ans-chip-current' : ''}" data-action="reuse-answer" data-index="${ans.index}" title="Use ${escapeHtml(label)} = ${escapeHtml(text)}" aria-label="Use ${escapeHtml(label)}, ${escapeHtml(text)}, in the expression">${escapeHtml(label)} <span class="calc-ans-eq" aria-hidden="true">=</span> ${escapeHtml(text)}</button>`;
  }).join('');
  return `<span class="calc-control-label">Answers</span>${chips}`;
}

export function renderResultCard({
  views = null,
  error = null,
  settings = {},
  renderLatex = null,
} = {}) {
  if (error) {
    const input = error.input || '';
    const message = error.message || 'Could not calculate this expression.';
    const code = error.code ? String(error.code) : '';
    return `<article class="calc-card calc-result-card calc-result-error" role="alert" data-role="error-card">
      <div class="calc-card-top">
        <span class="calc-badge calc-badge-error">Error</span>
        <span class="calc-chip">Not added to history</span>
      </div>
      ${input ? `<div class="calc-expression"><span class="calc-field-label">Input</span><code>${escapeHtml(input)}</code></div>` : ''}
      <p class="calc-error-msg">${escapeHtml(message)}</p>
      ${code ? `<p class="calc-error-code">Code: <code>${escapeHtml(code)}</code></p>` : ''}
      <div class="calc-card-actions">
        <button type="button" class="calc-btn calc-btn-primary" data-action="reuse-current">Edit expression</button>
        <button type="button" class="calc-btn" data-action="copy-error">Copy message</button>
      </div>
    </article>`;
  }
  if (!views) return renderResultEmpty();

  const entry = views.entry;
  const kind = kindLabel(entry.kind);
  const angle = ANGLE_LABELS[views.angleMode] || String(views.angleMode || '').toUpperCase();
  const formLabel = views.primaryForm === 'decimal' ? 'Decimal' : 'Exact';
  const primary = views.primaryText || '';
  const typeBlock = renderTypeset(renderLatex, views.primaryLatex, primary, { fontSize: 30 });
  const time = entry.createdAt ? formatEntryTime(entry.createdAt) : '';
  const input = entry.input || '';

  return `<article class="calc-card calc-result-card" data-role="result-card" data-entry-id="${escapeHtml(entry.id || '')}" data-form="${escapeHtml(views.primaryForm)}">
    <div class="calc-card-top">
      <span class="calc-badge">Result</span>
      ${kind ? `<span class="calc-chip">${escapeHtml(kind)}</span>` : ''}
      <span class="calc-chip calc-chip-angle" title="Angle mode used for this result">${escapeHtml(angle)}</span>
      <span class="calc-chip calc-chip-form">${escapeHtml(formLabel)}</span>
      ${time ? `<span class="calc-history-time">${escapeHtml(time)}</span>` : ''}
    </div>
    ${input ? `<div class="calc-expression"><span class="calc-field-label">Input</span><code>${escapeHtml(input)}</code></div>` : ''}
    <div class="calc-value" data-role="primary" data-form="${escapeHtml(views.primaryForm)}" data-plain="${escapeHtml(primary)}">
      <span class="calc-sr">${escapeHtml(primary)}</span>
      ${typeBlock}
    </div>
    ${views.secondaryText ? `<div class="calc-secondary" data-role="secondary"><span class="calc-field-label">${escapeHtml(views.secondaryLabel || '')}</span><code>${escapeHtml(views.secondaryText)}</code></div>` : ''}
    <div class="calc-card-actions">
      <button type="button" class="calc-btn calc-btn-primary" data-action="insert-result">Insert result</button>
      <button type="button" class="calc-btn" data-action="insert-equation">Insert expression = result</button>
      <button type="button" class="calc-btn" data-action="insert-expression">Insert expression</button>
      <button type="button" class="calc-btn" data-action="copy-result">Copy result</button>
      ${views.primaryLatex ? `<button type="button" class="calc-btn" data-action="copy-latex">Copy LaTeX</button>` : ''}
      <button type="button" class="calc-btn" data-action="reuse-current">Reuse expression</button>
      <button type="button" class="calc-btn" data-action="reuse-result" title="Put the result into the calculator entry">Reuse result</button>
    </div>
  </article>`;
}

export function renderHistoryItem(entry, { settings = {}, now = Date.now() } = {}) {
  if (!entry) return '';
  const views = resultViews(entry, settings);
  if (!views) return '';
  const input = entry.input || '';
  const resultText = views.primaryText || '';
  const time = formatEntryTime(entry.createdAt, now);
  const kind = kindLabel(entry.kind);
  const angle = ANGLE_LABELS[views.angleMode] || '';
  const aria = input && resultText
    ? `Reuse expression ${input}, equals ${resultText}`
    : `Reuse expression ${input || resultText}`;
  const id = escapeHtml(entry.id);
  return `<li class="calc-history-item" data-entry-id="${id}">
    <button type="button" class="calc-history-main" data-action="reuse-entry" data-id="${id}" title="Use this expression again" aria-label="${escapeHtml(aria)}">
      <span class="calc-history-expr">${escapeHtml(input || 'Result')}</span>
      <span class="calc-history-result" data-form="${escapeHtml(views.primaryForm)}"><span class="calc-history-eq" aria-hidden="true">=</span> ${escapeHtml(resultText)}</span>
      <span class="calc-history-meta">
        ${kind ? `<span class="calc-chip">${escapeHtml(kind)}</span>` : ''}
        ${angle ? `<span class="calc-chip calc-chip-angle">${escapeHtml(angle)}</span>` : ''}
        ${time ? `<span class="calc-history-time">${escapeHtml(time)}</span>` : ''}
      </span>
    </button>
    <div class="calc-history-actions">
      <button type="button" class="calc-mini" data-action="insert-entry" data-id="${id}" title="Insert expression = result into the editor">Insert</button>
      <button type="button" class="calc-mini" data-action="copy-entry" data-id="${id}" title="Copy expression = result">Copy</button>
      <button type="button" class="calc-mini calc-mini-danger" data-action="delete-entry" data-id="${id}" aria-label="${escapeHtml(`Delete ${input || resultText}`)}" title="Delete from history">Delete</button>
    </div>
  </li>`;
}

export function renderHistoryEmpty() {
  return `<div class="calc-history-empty">
    <strong>No calculations yet</strong>
    <span>Results are saved in this browser and stay available after a reload.</span>
  </div>`;
}

export function renderHistoryList(entries = [], { settings = {}, now = Date.now() } = {}) {
  if (!entries.length) return renderHistoryEmpty();
  const items = entries.map(entry => renderHistoryItem(entry, { settings, now })).join('');
  return `<ol class="calc-history" data-role="history" aria-label="Calculation history">${items}</ol>`;
}

/** Whole-tape markup for static previews and snapshot tests. */
export function renderTapeMarkup({
  settings = {},
  entries = [],
  current = null,
  error = null,
  renderLatex = null,
  now = Date.now(),
} = {}) {
  const views = !error && current ? resultViews(current, settings) : null;
  return renderShellMarkup(settings)
    .replace(/<div class="calc-answers"[^>]*><\/div>/, `<div class="calc-answers" data-role="answers" aria-label="Previous answers">${renderAnswersStrip(entries.slice(0, 4).map((entry, i) => {
      const v = resultViews(entry, settings);
      return v && v.primaryText ? { index: i + 1, text: v.primaryText, entry } : null;
    }).filter(Boolean))}</div>`)
    .replace(/<div class="calc-result"[^>]*><\/div>/, `<div class="calc-result" data-role="result" aria-live="polite" aria-atomic="true">${renderResultCard({ views, error, settings, renderLatex })}</div>`)
    .replace(/<div class="calc-history-wrap"[^>]*><\/div>/, `<div class="calc-history-wrap" data-role="history-wrap">${renderHistoryList(entries, { settings, now })}</div>`);
}

// ---------------------------------------------------------------------------
// Browser helpers
// ---------------------------------------------------------------------------

async function defaultCopyText(text) {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall back to execCommand */ }
  if (typeof document === 'undefined') return false;
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = typeof document.execCommand === 'function' ? document.execCommand('copy') : false;
    ta.remove();
    return !!ok;
  } catch { return false; }
}

async function resolveParser(parser) {
  if (typeof parser === 'function') return parser;
  const mod = await import('../core/latex.js');
  return mod.parseLatex;
}

async function insertWithEditor(editor, payload, parser) {
  let nodes = null;
  const ast = payload?.ast;
  if (Array.isArray(ast)) nodes = ast;
  else if (ast && Array.isArray(ast.children)) nodes = ast.children;
  if (!nodes || !nodes.length) {
    const parse = await resolveParser(parser);
    const source = payload?.latex || payload?.text;
    if (!source) return false;
    const parsed = parse(source);
    nodes = parsed?.doc?.children || parsed?.children || [];
  }
  if (!nodes || !nodes.length) return false;
  if (typeof editor.insertNodes === 'function') editor.insertNodes(nodes);
  else if (typeof editor.insertEquationEntry === 'function') editor.insertEquationEntry({ ast: { type: 'math', children: nodes } });
  else throw new Error('The editor does not accept inserted equations');
  if (typeof editor.focus === 'function') editor.focus();
  return true;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function createCalculatorTape(options = {}) {
  const mount = options.mount;
  if (!mount || typeof mount !== 'object') {
    throw new Error('createCalculatorTape needs a mount element');
  }
  const clock = typeof options.clock === 'function' ? options.clock : () => Date.now();
  const store = new CalculatorTapeStore({
    storage: options.storage,
    settingsKey: options.settingsKey,
    historyKey: options.historyKey,
    maxHistory: options.maxHistory || DEFAULT_MAX_HISTORY,
    clock,
    settings: options.settings,
  });

  const state = {
    current: store.entries[0] || null,
    error: null,
    armed: false,
    armTimer: null,
    undo: null,
    undoTimer: null,
  };
  let suppress = false;
  let destroyed = false;
  let root = null;
  let refs = {};

  mount.classList?.add?.('calc-tape-host');
  mount.innerHTML = renderShellMarkup(store.settings);
  root = mount.querySelector('.calc-tape');
  refs = {
    root,
    count: root.querySelector('[data-role="history-count"]'),
    answers: root.querySelector('[data-role="answers"]'),
    result: root.querySelector('[data-role="result"]'),
    announcer: root.querySelector('[data-role="announcer"]'),
    historyWrap: root.querySelector('[data-role="history-wrap"]'),
    digits: root.querySelector('[data-role="digits"]'),
    format: root.querySelector('[data-role="format"]'),
    clearBtn: root.querySelector('[data-action="clear-history"]'),
    undoBtn: root.querySelector('[data-action="undo-clear"]'),
  };

  function emit(name, detail) {
    try {
      if (typeof CustomEvent === 'function' && typeof root.dispatchEvent === 'function') {
        root.dispatchEvent(new CustomEvent(name, { detail, bubbles: true }));
      }
    } catch { /* event dispatch is best-effort */ }
  }

  function notify(message, type = 'info', ms = 2200) {
    if (typeof options.notify === 'function') { options.notify(message, type, ms); return; }
    if (typeof document === 'undefined') return;
    const container = document.getElementById?.('toast-container');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transition = 'opacity .2s';
      setTimeout(() => el.remove(), 220);
    }, ms);
  }

  function announce(text) {
    if (!refs.announcer || !text) return;
    refs.announcer.textContent = '';
    refs.announcer.textContent = text;
  }

  function syncControls() {
    const s = store.settings;
    root.querySelectorAll('[data-action="set-exact"]').forEach(btn => {
      btn.setAttribute('aria-pressed', String((btn.dataset.value === 'exact') === s.exact));
    });
    root.querySelectorAll('[data-action="set-angle"]').forEach(btn => {
      btn.setAttribute('aria-pressed', String(btn.dataset.value === s.angleMode));
    });
    if (refs.digits && typeof document !== 'undefined' && document.activeElement !== refs.digits) {
      refs.digits.value = String(s.digits);
    }
    if (refs.format) refs.format.value = s.format;
  }

  function focusDescriptor() {
    if (typeof document === 'undefined') return null;
    const el = document.activeElement;
    if (!el || !root.contains(el)) return null;
    const item = el.closest?.('[data-entry-id]');
    return {
      action: el.dataset?.action || null,
      id: el.dataset?.id || null,
      entryId: item?.dataset?.entryId || null,
    };
  }

  function restoreFocus(desc) {
    if (!desc) return;
    const sel = v => String(v).replace(/["\\]/g, '\\$&');
    let target = null;
    if (desc.action && desc.id) target = root.querySelector(`[data-action="${sel(desc.action)}"][data-id="${sel(desc.id)}"]`);
    if (!target && desc.action && desc.entryId) target = root.querySelector(`[data-entry-id="${sel(desc.entryId)}"] [data-action="${sel(desc.action)}"]`);
    if (!target && desc.action) target = root.querySelector(`[data-action="${sel(desc.action)}"]`);
    if (!target && desc.entryId) target = root.querySelector(`[data-entry-id="${sel(desc.entryId)}"] [data-action="reuse-entry"]`);
    if (!target && store.entries[0]) target = root.querySelector(`[data-entry-id="${sel(store.entries[0].id)}"] [data-action="reuse-entry"]`);
    if (target && typeof target.focus === 'function') target.focus();
  }

  function refresh({ preserveFocus = false } = {}) {
    if (destroyed || !root) return;
    const desc = preserveFocus ? focusDescriptor() : null;
    syncControls();

    const answers = store.getAnswers(4);
    if (refs.answers) refs.answers.innerHTML = renderAnswersStrip(answers);

    const views = !state.error && state.current ? resultViews(state.current, store.settings) : null;
    if (refs.result) {
      refs.result.innerHTML = renderResultCard({
        views,
        error: state.error,
        settings: store.settings,
        renderLatex: options.renderLatex,
      });
    }

    if (refs.historyWrap) {
      const previousList = refs.historyWrap.querySelector('.calc-history');
      const scrollTop = previousList ? previousList.scrollTop : 0;
      refs.historyWrap.innerHTML = renderHistoryList(store.entries, { settings: store.settings, now: clock() });
      const nextList = refs.historyWrap.querySelector('.calc-history');
      if (nextList && scrollTop) nextList.scrollTop = scrollTop;
    }

    const count = store.entries.length;
    if (refs.count) refs.count.textContent = `${count} saved`;
    if (refs.clearBtn) {
      refs.clearBtn.disabled = count === 0;
      refs.clearBtn.textContent = state.armed ? 'Click again to clear' : 'Clear history';
      refs.clearBtn.classList.toggle('calc-btn-armed', state.armed && count > 0);
      refs.clearBtn.setAttribute('aria-label', state.armed ? 'Confirm clear history' : 'Clear history');
    }
    if (refs.undoBtn) {
      refs.undoBtn.hidden = !(state.undo && state.undo.length);
      refs.undoBtn.textContent = state.undo && state.undo.length ? `Undo clear (${state.undo.length})` : 'Undo clear';
    }
    if (desc) restoreFocus(desc);
  }

  function mutate(fn) {
    suppress = true;
    try { return fn(); }
    finally { suppress = false; }
  }

  function resetArmed() {
    if (state.armTimer) { clearTimeout(state.armTimer); state.armTimer = null; }
    state.armed = false;
  }

  // -- settings ------------------------------------------------------------

  function updateSettings(patch = {}) {
    const changed = Object.keys(patch);
    const settings = mutate(() => store.updateSettings(patch));
    refresh();
    if (changed.length) {
      if (typeof options.onSettingsChange === 'function') options.onSettingsChange(settings, changed);
      emit('calculator-tape:settings', { settings, changed, angleMode: settings.angleMode });
    }
    return settings;
  }

  function setExact(exact) { return updateSettings({ exact: !!exact }); }
  function setDigits(digits) { return updateSettings({ digits: clampDigits(digits, store.settings.digits) }); }
  function setFormat(format) { return updateSettings({ format }); }
  function setAngleMode(mode) { return updateSettings({ angleMode: normalizeAngleMode(mode, store.settings.angleMode) }); }

  // -- reuse / copy / insert ----------------------------------------------

  function reuseText(text, info = {}) {
    const value = String(text ?? '');
    const inputEl = options.input;
    let filled = false;
    if (inputEl && 'value' in inputEl) {
      inputEl.value = value;
      filled = true;
      try {
        if (typeof Event === 'function' && typeof inputEl.dispatchEvent === 'function') {
          inputEl.dispatchEvent(new Event('input', { bubbles: true }));
        }
      } catch { /* ignore */ }
      try { inputEl.focus?.(); } catch { /* ignore */ }
    }
    let handled = false;
    if (typeof options.onReuse === 'function') {
      options.onReuse(value, info);
      handled = true;
    }
    emit('calculator-tape:reuse', { text: value, ...info, handled });
    if (filled && info.source === 'answer') notify(`${ansLabel(info.index || 1)} inserted`, 'info', 1200);
    else if (filled) notify('Expression loaded', 'info', 1200);
    return handled || filled;
  }

  function reuseEntry(id) {
    const entry = store.getEntry(id) || (state.current && state.current.id === id ? state.current : null);
    if (!entry) return false;
    return reuseText(entry.input || entry.exact || '', { source: 'history', entry, id: entry.id });
  }

  function reuseResult() {
    const entry = state.current;
    if (!entry) return false;
    const views = resultViews(entry, store.settings);
    if (!views || !views.primaryText) return false;
    return reuseText(views.primaryText, { source: 'result', entry, id: entry.id });
  }

  async function insertPayload(payload) {
    if (!payload) return false;
    let handled = false;
    try {
      if (typeof options.onInsert === 'function') {
        const res = await options.onInsert(payload);
        handled = res !== false;
      } else if (options.editor) {
        const ok = await insertWithEditor(options.editor, payload, options.parseLatex);
        handled = ok;
        if (ok) notify('Inserted into editor', 'success', 1600);
      } else {
        // Loose coupling: use the editor bridge when one is installed, then
        // fall back to the document-level event the bridge listens for.
        const bridge = globalThis.FormularlyBridge || globalThis.FormularlyCalculatorBridge || null;
        if (bridge && typeof bridge.insertPayload === 'function') {
          const res = await bridge.insertPayload(payload);
          handled = res !== false;
        } else if (typeof document !== 'undefined' && typeof CustomEvent === 'function' && typeof document.dispatchEvent === 'function') {
          const event = new CustomEvent('formularly:insert-into-editor', {
            detail: { payload },
            bubbles: true,
            cancelable: true,
          });
          document.dispatchEvent(event);
          handled = !!event.defaultPrevented;
        }
        if (handled) notify('Inserted into editor', 'success', 1600);
      }
    } catch (err) {
      const message = String(err?.message || err);
      notify(`Could not insert into editor: ${message}`, 'error', 3200);
      emit('calculator-tape:error', { message, phase: 'insert', payload });
      handled = false;
    }
    emit('calculator-tape:insert', { payload, handled });
    return handled;
  }

  function insertEntry(id, mode = 'equation') {
    const entry = store.getEntry(id) || (state.current && state.current.id === id ? state.current : null);
    if (!entry) { notify('Nothing to insert yet', 'info', 1400); return Promise.resolve(false); }
    const payload = buildInsertPayload(entry, mode, store.settings);
    return insertPayload(payload);
  }

  function insertCurrent(mode = 'result') {
    if (!state.current) { notify('Nothing to insert yet', 'info', 1400); return Promise.resolve(false); }
    return insertEntry(state.current.id, mode);
  }

  async function copy(text, label = 'Copied') {
    if (!text) { notify('Nothing to copy', 'info', 1400); return false; }
    let ok = false;
    try {
      if (typeof options.copyText === 'function') ok = await options.copyText(text, label);
      else ok = await defaultCopyText(text);
    } catch { ok = false; }
    notify(ok ? label : 'Copy failed — select the text manually', ok ? 'success' : 'error', 1600);
    emit('calculator-tape:copy', { text, ok, label });
    return !!ok;
  }

  function copyCurrent(mode = 'result') {
    const entry = state.current;
    if (!entry) { notify('Nothing to copy yet', 'info', 1400); return Promise.resolve(false); }
    if (mode === 'latex') {
      const views = resultViews(entry, store.settings);
      return copy(views?.primaryLatex || '', 'LaTeX copied');
    }
    const payload = buildInsertPayload(entry, mode, store.settings);
    const label = mode === 'equation' ? 'Expression and result copied' : mode === 'expression' ? 'Expression copied' : 'Result copied';
    return copy(payload?.text || '', label);
  }

  function copyEntry(id, mode = 'equation') {
    const entry = store.getEntry(id);
    if (!entry) return Promise.resolve(false);
    const payload = buildInsertPayload(entry, mode, store.settings);
    return copy(payload?.text || '', mode === 'equation' ? 'Expression and result copied' : 'Copied');
  }

  // -- results & history ---------------------------------------------------

  function showResult(result, { addToHistory = true, announce: shouldAnnounce = true } = {}) {
    let entry = null;
    if (addToHistory) {
      entry = mutate(() => store.addEntry(result));
    } else {
      const normalized = normalizeResult(result);
      entry = normalized ? sanitizeEntry({
        ...normalized,
        createdAt: clock(),
        angleMode: normalized.angleMode || store.settings.angleMode,
      }) : null;
    }
    if (!entry) return null;
    state.current = entry;
    state.error = null;
    resetArmed();
    refresh();
    const views = resultViews(entry, store.settings);
    if (shouldAnnounce && views) {
      const parts = [`Result ${views.primaryText}`];
      if (views.secondaryText) parts.push(`${views.secondaryLabel} ${views.secondaryText}`);
      if (views.angleMode) parts.push(ANGLE_NAMES[views.angleMode] || views.angleMode);
      announce(`${parts.join('. ')}.`);
    }
    if (typeof options.onResult === 'function') options.onResult(entry, views);
    emit('calculator-tape:result', { entry, views });
    return entry;
  }

  function showError(error = {}) {
    const input = error.input != null ? String(error.input)
      : (options.input && 'value' in options.input ? String(options.input.value || '') : '');
    state.error = {
      input,
      message: String(error.message || error.error || 'Could not calculate this expression.'),
      code: error.code ? String(error.code) : null,
    };
    announce(`Error: ${state.error.message}`);
    refresh();
    emit('calculator-tape:error', { error: state.error });
    return state.error;
  }

  function clearResult() {
    state.current = null;
    state.error = null;
    refresh();
  }

  function deleteEntry(id) {
    const entry = store.getEntry(id);
    const index = Math.max(0, store.entries.findIndex(e => e.id === id));
    const desc = focusDescriptor();
    mutate(() => store.removeEntry(id));
    if (state.current && state.current.id === id) state.current = store.entries[0] || null;
    refresh();
    // Keep keyboard focus near the removed entry instead of jumping to the top.
    if (desc && desc.action === 'reuse-entry') {
      const mains = [...root.querySelectorAll('.calc-history-main')];
      if (mains.length) mains[Math.min(index, mains.length - 1)].focus();
    } else if (desc && desc.action === 'delete-entry') {
      const buttons = [...root.querySelectorAll('[data-action="delete-entry"]')];
      if (buttons.length) buttons[Math.min(index, buttons.length - 1)].focus();
      else root.querySelector('.calc-history-main')?.focus?.();
    }
    if (entry) announce('History entry deleted.');
    emit('calculator-tape:history', { action: 'delete', id, entry });
    return !!entry;
  }

  function clearHistory() {
    resetArmed();
    const removed = mutate(() => store.clear());
    state.current = null;
    state.error = null;
    if (removed && removed.length) {
      state.undo = removed;
      if (state.undoTimer) clearTimeout(state.undoTimer);
      state.undoTimer = setTimeout(() => {
        state.undo = null;
        state.undoTimer = null;
        refresh();
      }, 8000);
    }
    refresh();
    if (removed && removed.length) announce(`History cleared. ${removed.length} ${removed.length === 1 ? 'entry' : 'entries'} removed. Undo is available.`);
    emit('calculator-tape:history', { action: 'clear', count: removed ? removed.length : 0 });
    return removed;
  }

  function undoClearHistory() {
    if (!state.undo || !state.undo.length) return 0;
    const entries = state.undo;
    state.undo = null;
    if (state.undoTimer) { clearTimeout(state.undoTimer); state.undoTimer = null; }
    mutate(() => store.restore(entries));
    state.current = store.entries[0] || null;
    state.error = null;
    refresh();
    announce(`Restored ${entries.length} history ${entries.length === 1 ? 'entry' : 'entries'}.`);
    emit('calculator-tape:history', { action: 'undo-clear', count: entries.length });
    return entries.length;
  }

  function handleClearClick() {
    if (!store.entries.length) return;
    if (!state.armed) {
      state.armed = true;
      refresh();
      if (state.armTimer) clearTimeout(state.armTimer);
      state.armTimer = setTimeout(() => {
        state.armTimer = null;
        state.armed = false;
        refresh();
      }, 4000);
      return;
    }
    clearHistory();
  }

  // -- events --------------------------------------------------------------

  function onClick(event) {
    const btn = event.target?.closest?.('[data-action]');
    if (!btn || !root.contains(btn)) return;
    const action = btn.dataset.action;
    const id = btn.dataset.id || btn.closest?.('[data-entry-id]')?.dataset?.entryId || state.current?.id || null;
    switch (action) {
      case 'set-exact':
        setExact(btn.dataset.value !== 'decimal');
        break;
      case 'digits-up':
        setDigits(store.settings.digits + 1);
        break;
      case 'digits-down':
        setDigits(store.settings.digits - 1);
        break;
      case 'set-angle':
        setAngleMode(btn.dataset.value);
        break;
      case 'reuse-answer': {
        const ans = store.getAns(Number(btn.dataset.index));
        if (ans) reuseText(ans.text, { source: 'answer', index: ans.index, entry: ans.entry });
        break;
      }
      case 'reuse-current':
        if (state.error) reuseText(state.error.input || '', { source: 'error' });
        else if (state.current) reuseEntry(state.current.id);
        break;
      case 'reuse-result':
        reuseResult();
        break;
      case 'copy-error':
        if (state.error) copy(state.error.message, 'Message copied');
        break;
      case 'copy-result':
        copyCurrent('result');
        break;
      case 'copy-latex':
        copyCurrent('latex');
        break;
      case 'copy-equation':
        copyCurrent('equation');
        break;
      case 'insert-result':
        insertCurrent('result');
        break;
      case 'insert-equation':
        insertCurrent('equation');
        break;
      case 'insert-expression':
        insertCurrent('expression');
        break;
      case 'reuse-entry':
        if (id) reuseEntry(id);
        break;
      case 'insert-entry':
        if (id) insertEntry(id, 'equation');
        break;
      case 'copy-entry':
        if (id) copyEntry(id, 'equation');
        break;
      case 'delete-entry':
        if (id) deleteEntry(id);
        break;
      case 'clear-history':
        handleClearClick();
        break;
      case 'undo-clear':
        undoClearHistory();
        break;
      default:
        break;
    }
  }

  function onChange(event) {
    const t = event.target;
    if (!t || !t.dataset) return;
    if (t.dataset.role === 'format') {
      setFormat(t.value);
    } else if (t.dataset.role === 'digits') {
      setDigits(t.value);
      t.value = String(store.settings.digits);
    }
  }

  function onInput(event) {
    const t = event.target;
    if (!t || t.dataset?.role !== 'digits') return;
    const raw = t.value;
    if (raw === '' || raw === '-') return;
    const n = Number(raw);
    if (!Number.isFinite(n)) return;
    const clamped = clampDigits(n, store.settings.digits);
    if (clamped !== store.settings.digits) updateSettings({ digits: clamped });
  }

  function onKeyDown(event) {
    const t = event.target;
    if (t?.dataset?.role === 'digits') {
      if (event.key === 'ArrowUp') { event.preventDefault(); setDigits(store.settings.digits + 1); t.value = String(store.settings.digits); }
      else if (event.key === 'ArrowDown') { event.preventDefault(); setDigits(store.settings.digits - 1); t.value = String(store.settings.digits); }
      else if (event.key === 'Enter') { event.preventDefault(); t.blur?.(); }
      return;
    }
    const actionBtn = t?.closest?.('[data-action]');
    if (actionBtn?.dataset?.action === 'reuse-entry') {
      if (event.key === 'Delete' || event.key === 'Backspace') {
        const id = actionBtn.dataset.id;
        if (id) { event.preventDefault(); deleteEntry(id); }
        return;
      }
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        const mains = [...root.querySelectorAll('.calc-history-main')];
        const index = mains.indexOf(actionBtn);
        const next = mains[index + (event.key === 'ArrowDown' ? 1 : -1)];
        if (next) { event.preventDefault(); next.focus(); }
        return;
      }
    }
    if (event.key === 'Escape' && state.armed) {
      resetArmed();
      refresh();
    }
  }

  function onStorage(event) {
    if (!event || event.key == null) return;
    if (event.key !== store.settingsKey && event.key !== store.historyKey) return;
    store.reload();
    if (state.current && !store.getEntry(state.current.id)) state.current = store.entries[0] || null;
    if (state.error && !store.entries.length) { /* keep error card visible */ }
    refresh();
    emit('calculator-tape:settings', { settings: store.getSettings(), changed: ['storage'] });
  }

  root.addEventListener('click', onClick);
  root.addEventListener('change', onChange);
  root.addEventListener('input', onInput);
  root.addEventListener('keydown', onKeyDown);
  const hasWindowEvents = typeof globalThis.addEventListener === 'function';
  if (hasWindowEvents) globalThis.addEventListener('storage', onStorage);

  const unsubscribe = store.subscribe((change) => {
    if (suppress || destroyed) return;
    if (change?.type === 'clear') { state.current = null; state.undo = change.removed || null; }
    refresh();
  });

  refresh();

  const api = {
    el: root,
    mount,
    store,
    showResult,
    showError,
    clearResult,
    getSettings: () => store.getSettings(),
    updateSettings,
    setExact,
    setDigits,
    setFormat,
    setAngleMode,
    getHistory: () => store.entries.slice(),
    getEntry: id => store.getEntry(id),
    getAns: (index = 1) => store.getAns(index),
    getAnswers: (limit = 4) => store.getAnswers(limit),
    resolveAnsToken: token => store.resolveAnsToken(token),
    formatResult: result => resultViews(result, store.settings),
    reuseText,
    reuseEntry,
    reuseResult,
    insertEntry,
    insertCurrent,
    copyCurrent,
    copyEntry,
    deleteEntry,
    clearHistory,
    undoClearHistory,
    refresh,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      resetArmed();
      if (state.undoTimer) { clearTimeout(state.undoTimer); state.undoTimer = null; }
      unsubscribe();
      root.removeEventListener('click', onClick);
      root.removeEventListener('change', onChange);
      root.removeEventListener('input', onInput);
      root.removeEventListener('keydown', onKeyDown);
      if (hasWindowEvents) globalThis.removeEventListener('storage', onStorage);
      mount.classList?.remove?.('calc-tape-host');
      mount.innerHTML = '';
    },
  };
  return api;
}

export default createCalculatorTape;
