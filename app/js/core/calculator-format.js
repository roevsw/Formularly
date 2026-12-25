/**
 * Formularly — calculator result formatting and history store.
 *
 * Pure, dependency-free helpers used by the calculator result card and history
 * tape. Everything here works in the browser, inside the Word/PowerPoint task
 * panes and in Node (no DOM access), so the same code formats results offline
 * and in automated tests.
 *
 * Exact values are carried as rational strings ("3/10", "1/2", "42") or as
 * LaTeX/plain text for symbolic results. Decimal display is computed from the
 * exact rational with BigInt arithmetic, so 0.1 + 0.2 prints as 0.3 at every
 * precision and never exposes binary floating-point noise.
 */

import { browserLocalStorage } from './web-storage.js';

export const MAX_DIGITS = 15;
export const MIN_DIGITS = 1;
export const FORMATS = Object.freeze(['normal', 'scientific', 'engineering']);
export const ANGLE_MODES = Object.freeze(['deg', 'rad', 'grad']);
export const DEFAULT_SETTINGS = Object.freeze({
  exact: true,
  digits: 10,
  format: 'normal',
  angleMode: 'deg',
});

export const DEFAULT_HISTORY_KEY = 'eqe.calculator.history';
export const DEFAULT_SETTINGS_KEY = 'eqe.calculator.settings';
export const DEFAULT_MAX_HISTORY = 100;

export const ANGLE_LABELS = Object.freeze({ deg: 'DEG', rad: 'RAD', grad: 'GRAD' });
export const ANGLE_NAMES = Object.freeze({ deg: 'Degrees', rad: 'Radians', grad: 'Gradians' });

// ---------------------------------------------------------------------------
// Rational numbers (exact, arbitrary precision)
// ---------------------------------------------------------------------------

function absBig(x) { return x < 0n ? -x : x; }
function pow10(k) { return 10n ** BigInt(k); }

function bigGcd(a, b) {
  a = absBig(a); b = absBig(b);
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1n;
}

function normalizeRational(n, d) {
  if (d === 0n) return null;
  if (d < 0n) { n = -n; d = -d; }
  if (n === 0n) return { n: 0n, d: 1n };
  const g = bigGcd(n, d);
  return { n: n / g, d: d / g };
}

/** Round n/d (both non-negative) to the nearest integer, halves away from zero. */
function roundDiv(n, d) {
  const q = n / d;
  const r = n % d;
  return r * 2n >= d ? q + 1n : q;
}

/** Compare n/d with 10^k (n > 0, d > 0): -1 below, 0 equal, 1 above. */
function comparePow10(n, d, k) {
  if (k >= 0) {
    const rhs = d * pow10(k);
    return n < rhs ? -1 : n > rhs ? 1 : 0;
  }
  const lhs = n * pow10(-k);
  return lhs < d ? -1 : lhs > d ? 1 : 0;
}

/** floor(log10(n/d)) for positive n and d, computed exactly. */
function decimalExponent(n, d) {
  let k = String(n).length - String(d).length;
  while (comparePow10(n, d, k) < 0) k -= 1;
  while (comparePow10(n, d, k + 1) >= 0) k += 1;
  return k;
}

function parseDecimalParts(text) {
  const m = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(text);
  if (!m) return null;
  const sign = m[1] === '-' ? -1n : 1n;
  const intPart = m[2] || '';
  const fracPart = m[3] || '';
  if (!intPart && !fracPart) return null;
  const digits = `${intPart}${fracPart}`.replace(/^0+(?=\d)/, '');
  const mantissa = BigInt(digits || '0');
  const rawExp = m[4] ? parseInt(m[4], 10) : 0;
  if (!Number.isFinite(rawExp) || Math.abs(rawExp) > 10000) return null;
  const exp = rawExp - fracPart.length;
  const n = sign * mantissa;
  if (n === 0n) return { n: 0n, d: 1n };
  if (exp >= 0) return normalizeRational(n * pow10(exp), 1n);
  return normalizeRational(n, pow10(-exp));
}

/**
 * Parse a number-like value into a reduced rational { n, d } (BigInt pair).
 * Accepts integers, decimals, fractions ("1/2", "-3/4"), scientific notation
 * ("1.5e-3") and "a×10^k" / "a*10^k" text. Returns null for symbolic values
 * such as "π", "√2" or "x = 2, 3".
 */
export function parseRational(value) {
  if (value == null) return null;
  if (typeof value === 'bigint') return { n: value, d: 1n };
  if (typeof value === 'object' && typeof value.n === 'bigint' && typeof value.d === 'bigint') {
    return normalizeRational(value.n, value.d);
  }
  let s;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null;
    s = String(value);
  } else {
    s = String(value).trim();
  }
  if (!s) return null;
  s = s.replace(/[\u2212\u2013\u2014]/g, '-').replace(/\s+/g, '');
  s = s.replace(/([\d.)])(?:[×*]|x)10\^?\(?([+-]?\d+)\)?/gi, '$1e$2');
  if (/^[+-]?(\d+(\.\d*)?|\.\d+)\/[+-]?(\d+(\.\d*)?|\.\d+)$/.test(s)) {
    const [a, b] = s.split('/');
    const ra = parseDecimalParts(a);
    const rb = parseDecimalParts(b);
    if (!ra || !rb || rb.n === 0n) return null;
    return normalizeRational(ra.n * rb.d, ra.d * rb.n);
  }
  return parseDecimalParts(s);
}

/** Canonical plain-text form of a rational: "3/4" or "5". */
export function rationalToString(r) {
  if (!r) return '';
  return r.d === 1n ? r.n.toString() : `${r.n}/${r.d}`;
}

/** LaTeX form of a rational: "\frac{3}{4}" or "5". */
export function rationalToLatex(r) {
  if (!r) return '';
  if (r.d === 1n) return r.n.toString();
  const sign = r.n < 0n ? '-' : '';
  return `${sign}\\frac{${absBig(r.n)}}{${r.d}}`;
}

// ---------------------------------------------------------------------------
// Decimal formatting: normal, scientific, engineering
// ---------------------------------------------------------------------------

function trimFraction(text) {
  if (!text.includes('.')) return text;
  return text.replace(/0+$/, '').replace(/\.$/, '');
}

function placeDecimal(significand, pointPos) {
  if (pointPos <= 0) return `0.${'0'.repeat(-pointPos)}${significand}`;
  if (pointPos >= significand.length) return significand + '0'.repeat(pointPos - significand.length);
  return `${significand.slice(0, pointPos)}.${significand.slice(pointPos)}`;
}

function roundSignificand(n, d, digits, exponent) {
  const shift = digits - 1 - exponent;
  let m;
  if (shift >= 0) m = roundDiv(n * pow10(shift), d);
  else m = roundDiv(n, d * pow10(-shift));
  if (m >= pow10(digits)) { m /= 10n; exponent += 1; }
  return { m, exponent };
}

export function clampDigits(value, fallback = DEFAULT_SETTINGS.digits) {
  if (value == null || value === '') return fallback;
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(MAX_DIGITS, Math.max(MIN_DIGITS, Math.trunc(n)));
}

export function normalizeFormat(format, fallback = 'normal') {
  const f = String(format || '').toLowerCase();
  return FORMATS.includes(f) ? f : fallback;
}

export function normalizeAngleMode(mode, fallback = 'deg') {
  const m = String(mode || '').toLowerCase();
  if (m === 'degree' || m === 'degrees' || m === 'd') return 'deg';
  if (m === 'radian' || m === 'radians' || m === 'r') return 'rad';
  if (m === 'gradian' || m === 'gradians' || m === 'g' || m === 'gon') return 'grad';
  return ANGLE_MODES.includes(m) ? m : fallback;
}

/**
 * Format a reduced rational with a fixed number of significant digits.
 *
 * @param {{n: bigint, d: bigint}} r
 * @param {{digits?: number, format?: 'normal'|'scientific'|'engineering'}} opts
 * @returns {string} ASCII-safe text ("0.5", "1.235e+4", "12.35e+3", "-7")
 */
export function formatRational(r, opts = {}) {
  if (!r) return '';
  const digits = clampDigits(opts.digits);
  const format = normalizeFormat(opts.format);
  if (r.n === 0n) return '0';
  const negative = r.n < 0n;
  const n = absBig(r.n);
  const d = r.d;
  const exponent = decimalExponent(n, d);
  const rounded = roundSignificand(n, d, digits, exponent);
  const m = rounded.m;
  const e = rounded.exponent;
  const s = m.toString();
  let out;
  if (format === 'scientific') {
    const mantissa = s.length === 1 ? s : `${s[0]}.${s.slice(1)}`;
    const expText = e >= 0 ? `e+${e}` : `e-${-e}`;
    out = `${trimFraction(mantissa)}${expText}`;
  } else if (format === 'engineering') {
    const engExp = Math.floor(e / 3) * 3;
    const intDigits = e - engExp + 1;
    const mantissa = trimFraction(placeDecimal(s, intDigits));
    const expText = engExp >= 0 ? `e+${engExp}` : `e-${-engExp}`;
    out = `${mantissa}${expText}`;
  } else {
    out = trimFraction(placeDecimal(s, e + 1));
  }
  return negative ? `-${out}` : out;
}

/** Format a rational as LaTeX (scientific/engineering become ×10^k). */
export function formatRationalLatex(r, opts = {}) {
  if (!r) return '';
  const digits = clampDigits(opts.digits);
  const format = normalizeFormat(opts.format);
  if (r.n === 0n) return '0';
  const negative = r.n < 0n;
  const n = absBig(r.n);
  const d = r.d;
  const exponent = decimalExponent(n, d);
  const rounded = roundSignificand(n, d, digits, exponent);
  const m = rounded.m;
  const e = rounded.exponent;
  const s = m.toString();
  let out;
  if (format === 'scientific') {
    const mantissa = s.length === 1 ? s : `${s[0]}.${s.slice(1)}`;
    out = `${trimFraction(mantissa)} \\times 10^{${e}}`;
  } else if (format === 'engineering') {
    const engExp = Math.floor(e / 3) * 3;
    const intDigits = e - engExp + 1;
    out = `${trimFraction(placeDecimal(s, intDigits))} \\times 10^{${engExp}}`;
  } else {
    out = trimFraction(placeDecimal(s, e + 1));
  }
  return negative ? `-${out}` : out;
}

/**
 * Format any number-like value (number, string, rational) using the same rules.
 * Non-finite numbers become "∞" / "-∞" / "NaN"; unparseable text is returned
 * unchanged.
 */
export function formatValue(value, opts = {}) {
  if (value == null) return '';
  if (typeof value === 'number') {
    if (Number.isNaN(value)) return 'NaN';
    if (value === Infinity) return '∞';
    if (value === -Infinity) return '-∞';
  }
  const r = parseRational(value);
  if (!r) return String(value);
  return formatRational(r, opts);
}

// ---------------------------------------------------------------------------
// Result normalisation and exact / decimal views
// ---------------------------------------------------------------------------

const hasText = v => v != null && String(v).trim() !== '';

/**
 * Normalise a calculator result into the shape stored in history.
 * Accepts the result object produced by the computation engine:
 *
 *   {
 *     input: '1/3 + 1/6',        // or expression / expr
 *     exact: '1/2',              // exact text (rational, surd, π, solution list)
 *     decimal: '0.5',            // optional decimal text/number; derived when omitted
 *     latex: '\\frac{1}{2}',     // LaTeX of the exact result
 *     exactLatex, decimalLatex, inputLatex, ast, inputAst,
 *     kind: 'number' | 'equation' | 'chemistry' | 'matrix' | 'expression',
 *     angleMode: 'deg' | 'rad' | 'grad',
 *     createdAt, id
 *   }
 */
export function normalizeResult(result) {
  if (result == null) return null;
  if (typeof result === 'string' || typeof result === 'number' || typeof result === 'bigint') {
    return {
      id: null,
      input: '',
      exact: String(result),
      decimal: null,
      exactLatex: null,
      decimalLatex: null,
      latex: null,
      inputLatex: null,
      ast: null,
      inputAst: null,
      kind: 'number',
      angleMode: null,
      createdAt: null,
    };
  }
  if (typeof result !== 'object') return null;
  const r = { ...result };
  const input = hasText(r.input) ? String(r.input)
    : hasText(r.expression) ? String(r.expression)
    : hasText(r.expr) ? String(r.expr) : '';
  let exact = hasText(r.exact) ? String(r.exact)
    : hasText(r.exactText) ? String(r.exactText)
    : hasText(r.display) ? String(r.display)
    : hasText(r.text) ? String(r.text) : null;
  let decimal = (hasText(r.decimal) || typeof r.decimal === 'number') ? r.decimal
    : (hasText(r.decimalText) || typeof r.decimalText === 'number') ? r.decimalText
    : (hasText(r.approx) || typeof r.approx === 'number') ? r.approx : null;
  if (exact == null && (hasText(r.value) || typeof r.value === 'number')) exact = String(r.value);
  if (exact == null && decimal == null) {
    if (hasText(r.result)) exact = String(r.result);
    else if (hasText(r.latex)) exact = String(r.latex);
  }
  if (decimal != null && typeof decimal !== 'string') decimal = String(decimal);
  const latex = hasText(r.latex) ? String(r.latex) : null;
  const exactLatex = hasText(r.exactLatex) ? String(r.exactLatex) : latex;
  const decimalLatex = hasText(r.decimalLatex) ? String(r.decimalLatex) : null;
  const inputLatex = hasText(r.inputLatex) ? String(r.inputLatex) : null;
  const kind = hasText(r.kind) ? String(r.kind) : 'number';
  const angleMode = hasText(r.angleMode) ? normalizeAngleMode(r.angleMode, 'deg') : null;
  const createdAt = Number.isFinite(r.createdAt) ? Number(r.createdAt) : null;
  const out = {
    id: hasText(r.id) ? String(r.id) : null,
    input,
    exact,
    decimal,
    exactLatex,
    decimalLatex,
    latex,
    inputLatex,
    ast: r.ast ?? null,
    inputAst: r.inputAst ?? null,
    kind,
    angleMode,
    createdAt,
  };
  // Keep a few optional engine fields that are useful to callers and JSON-safe,
  // without copying arbitrary (possibly cyclic) object graphs into history.
  if (Array.isArray(r.steps)) out.steps = r.steps;
  if (hasText(r.unit)) out.unit = String(r.unit);
  if (r.meta && typeof r.meta === 'object' && !Array.isArray(r.meta)) out.meta = r.meta;
  if (typeof r.ok === 'boolean') out.ok = r.ok;
  return out;
}

/**
 * Compute the exact/decimal display for a result under the current settings.
 * Returns primary/secondary text and LaTeX plus labels used by the UI.
 */
export function resultViews(result, settings = {}) {
  const entry = normalizeResult(result);
  if (!entry) return null;
  const exactMode = settings.exact !== false;
  const digits = clampDigits(settings.digits);
  const format = normalizeFormat(settings.format);
  const fmt = { digits, format };

  const exactText = hasText(entry.exact) ? entry.exact : null;
  const hasExact = exactText != null;

  const exactRational = exactText != null ? parseRational(exactText) : null;
  const decimalProvided = entry.decimal != null && String(entry.decimal).trim() !== '';
  const decimalRational = decimalProvided ? parseRational(entry.decimal) : exactRational;

  let decimalText = null;
  if (decimalProvided) {
    decimalText = decimalRational ? formatRational(decimalRational, fmt) : String(entry.decimal);
  } else if (decimalRational) {
    decimalText = formatRational(decimalRational, fmt);
  }
  const hasDecimal = hasText(decimalText);

  let exactLatex = entry.exactLatex || null;
  if (!exactLatex && exactRational) exactLatex = rationalToLatex(exactRational);
  let decimalLatex = entry.decimalLatex || null;
  if (!decimalLatex && decimalRational) decimalLatex = formatRationalLatex(decimalRational, fmt);

  let primaryForm;
  let primaryText;
  let primaryLatex;
  let secondaryLabel = null;
  let secondaryText = null;

  if (exactMode && hasExact) {
    primaryForm = 'exact';
    primaryText = exactText;
    primaryLatex = exactLatex;
    if (hasDecimal && decimalText !== exactText) {
      secondaryLabel = 'Decimal';
      secondaryText = decimalText;
    }
  } else if (hasDecimal) {
    primaryForm = 'decimal';
    primaryText = decimalText;
    primaryLatex = decimalLatex;
    if (hasExact && exactText !== decimalText) {
      secondaryLabel = 'Exact';
      secondaryText = exactText;
    }
  } else {
    primaryForm = 'exact';
    primaryText = exactText ?? '';
    primaryLatex = exactLatex;
  }

  const angleMode = entry.angleMode || normalizeAngleMode(settings.angleMode);
  return {
    entry,
    settings: { exact: exactMode, digits, format, angleMode: normalizeAngleMode(settings.angleMode) },
    exactMode,
    digits,
    format,
    angleMode,
    hasExact,
    hasDecimal,
    exactText,
    decimalText,
    exactLatex,
    decimalLatex,
    primaryForm,
    primaryText,
    primaryLatex,
    secondaryLabel,
    secondaryText,
  };
}

/**
 * Build the payload handed to the editor bridge for "Insert result",
 * "Insert expression = result" and "Insert expression".
 *
 * mode: 'result' | 'equation' | 'expression'
 * The payload carries plain text, LaTeX and (when the engine supplied one)
 * the original AST, so fractions, roots, scripts, matrices and chemistry
 * wrappers survive the trip into the editor.
 */
export function buildInsertPayload(result, mode = 'result', settings = {}) {
  const views = resultViews(result, settings);
  if (!views) return null;
  const entry = views.entry;
  const input = entry.input || '';
  const resultText = views.primaryText || '';
  const resultLatex = views.primaryLatex || null;
  let text;
  let latex;
  let ast = null;
  if (mode === 'expression') {
    text = input;
    latex = entry.inputLatex || null;
    ast = entry.inputAst || null;
  } else if (mode === 'equation') {
    const kind = String(entry.kind || '').toLowerCase();
    const hasRelation = /(?:^|[^<>!=])(?:=|≤|≥|<|>|->|→|⇌)/.test(input);
    if (kind === 'chemistry') {
      // A chemistry result already is the complete equation; never append "= …".
      text = resultText;
      latex = resultLatex;
      ast = entry.ast || null;
    } else if (input && hasRelation && resultText) {
      // Input is already a relation (solve, check, chemistry-like): use an arrow.
      text = `${input} ⇒ ${resultText}`;
      const leftLatex = entry.inputLatex || input;
      const rightLatex = resultLatex || resultText;
      latex = `${leftLatex} \\Rightarrow ${rightLatex}`;
    } else {
      text = input ? `${input} = ${resultText}` : resultText;
      const leftLatex = entry.inputLatex || input;
      const rightLatex = resultLatex || resultText;
      latex = leftLatex && rightLatex ? `${leftLatex} = ${rightLatex}` : (rightLatex || leftLatex || null);
    }
    ast = entry.equationAst || ast || null;
  } else {
    text = resultText;
    latex = resultLatex;
    ast = entry.ast || null;
  }
  return {
    mode,
    text,
    latex,
    ast,
    input,
    result: resultText,
    entry,
    views,
  };
}

// ---------------------------------------------------------------------------
// Settings and history persistence
// ---------------------------------------------------------------------------

export function sanitizeSettings(input, base = DEFAULT_SETTINGS) {
  const out = { ...base };
  if (!input || typeof input !== 'object') return { ...out };
  if (typeof input.exact === 'boolean') out.exact = input.exact;
  if (input.digits != null) out.digits = clampDigits(input.digits, base.digits);
  if (FORMATS.includes(input.format)) out.format = input.format;
  if (typeof input.angleMode === 'string') {
    const mode = normalizeAngleMode(input.angleMode, null);
    if (mode) out.angleMode = mode;
  }
  return out;
}

let idCounter = 0;
export function newEntryId() {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  } catch { /* fall through */ }
  idCounter += 1;
  return `calc-${Date.now().toString(36)}-${idCounter.toString(36)}`;
}

export function sanitizeEntry(raw, now = Date.now()) {
  if (!raw || typeof raw !== 'object') return null;
  const entry = normalizeResult(raw);
  if (!entry) return null;
  const hasAny = hasText(entry.input) || hasText(entry.exact) || hasText(entry.decimal) || hasText(entry.exactLatex);
  if (!hasAny) return null;
  if (!entry.id) entry.id = newEntryId();
  if (!Number.isFinite(entry.createdAt)) entry.createdAt = now;
  return entry;
}

function safeStorage(storage) {
  if (storage) return storage;
  return browserLocalStorage();
}

function readJson(storage, key) {
  if (!storage) return null;
  try {
    const raw = storage.getItem(key);
    if (raw == null) return null;
    return JSON.parse(raw);
  } catch { return null; }
}

function writeJson(storage, key, value) {
  if (!storage) return false;
  try { storage.setItem(key, JSON.stringify(value)); return true; }
  catch { return false; }
}

/**
 * Persistent settings + history store.
 *
 * Storage layout (both JSON, versioned):
 *   eqe.calculator.settings -> { version: 1, exact, digits, format, angleMode }
 *   eqe.calculator.history  -> { version: 1, entries: [entry, ...] }  newest first
 *
 * The store never throws when storage is missing, full or corrupted: it falls
 * back to in-memory state and reports storageAvailable = false.
 */
export class CalculatorTapeStore {
  constructor(opts = {}) {
    this.storage = safeStorage(opts.storage);
    this.settingsKey = opts.settingsKey || DEFAULT_SETTINGS_KEY;
    this.historyKey = opts.historyKey || DEFAULT_HISTORY_KEY;
    this.maxHistory = Math.max(1, Math.trunc(Number(opts.maxHistory) || DEFAULT_MAX_HISTORY));
    this.clock = typeof opts.clock === 'function' ? opts.clock : () => Date.now();
    this._listeners = new Set();
    this.entries = [];
    this.settings = { ...DEFAULT_SETTINGS };
    this.storageAvailable = !!this.storage;
    this._load(opts.settings);
  }

  _load(overrides) {
    const storedSettings = readJson(this.storage, this.settingsKey);
    if (storedSettings && typeof storedSettings === 'object') {
      this.settings = sanitizeSettings({ ...(overrides || {}), ...storedSettings });
    } else {
      this.settings = sanitizeSettings(overrides);
    }
    const storedHistory = readJson(this.storage, this.historyKey);
    let rawEntries = [];
    if (Array.isArray(storedHistory)) rawEntries = storedHistory;
    else if (storedHistory && Array.isArray(storedHistory.entries)) rawEntries = storedHistory.entries;
    const seen = new Set();
    const entries = [];
    for (const raw of rawEntries) {
      const entry = sanitizeEntry(raw);
      if (!entry) continue;
      if (seen.has(entry.id)) entry.id = newEntryId();
      seen.add(entry.id);
      entries.push(entry);
      if (entries.length >= this.maxHistory) break;
    }
    this.entries = entries;
  }

  _emit(change = {}) {
    for (const fn of this._listeners) {
      try { fn(change, this); } catch { /* listener errors must not break the tape */ }
    }
  }

  subscribe(listener) {
    if (typeof listener !== 'function') return () => {};
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  reload() {
    this._load();
    this._emit({ type: 'reload' });
  }

  saveSettings() {
    const ok = writeJson(this.storage, this.settingsKey, { version: 1, ...this.settings });
    if (!ok && this.storage) this.storageAvailable = false;
    return ok;
  }

  saveHistory() {
    const ok = writeJson(this.storage, this.historyKey, { version: 1, entries: this.entries });
    if (!ok && this.storage) this.storageAvailable = false;
    return ok;
  }

  getSettings() { return { ...this.settings }; }

  updateSettings(patch = {}) {
    const next = sanitizeSettings({ ...this.settings, ...patch }, this.settings);
    const changed = Object.keys(next).filter(k => next[k] !== this.settings[k]);
    if (!changed.length) return this.getSettings();
    this.settings = next;
    this.saveSettings();
    this._emit({ type: 'settings', changed });
    return this.getSettings();
  }

  addEntry(result) {
    const entry = sanitizeEntry({ ...(typeof result === 'object' && result ? result : { exact: result }), createdAt: undefined }, this.clock());
    if (!entry) return null;
    if (entry.angleMode == null) entry.angleMode = this.settings.angleMode;
    if (!entry.id) entry.id = newEntryId();
    this.entries = [entry, ...this.entries.filter(e => e.id !== entry.id)].slice(0, this.maxHistory);
    this.saveHistory();
    this._emit({ type: 'add', entry });
    return entry;
  }

  getEntry(id) {
    return this.entries.find(e => e.id === id) || null;
  }

  removeEntry(id) {
    const idx = this.entries.findIndex(e => e.id === id);
    if (idx < 0) return false;
    this.entries = this.entries.filter(e => e.id !== id);
    this.saveHistory();
    this._emit({ type: 'remove', id });
    return true;
  }

  clear() {
    const removed = this.entries;
    this.entries = [];
    this.saveHistory();
    this._emit({ type: 'clear', removed });
    return removed;
  }

  restore(entries) {
    const list = Array.isArray(entries) ? entries : [];
    const clean = [];
    for (const raw of list) {
      const entry = sanitizeEntry(raw);
      if (entry) clean.push(entry);
    }
    // Restore in chronological order: the snapshot was newest-first.
    for (let i = clean.length - 1; i >= 0; i--) {
      const entry = clean[i];
      this.entries = [entry, ...this.entries.filter(e => e.id !== entry.id)].slice(0, this.maxHistory);
    }
    this.saveHistory();
    this._emit({ type: 'restore', count: clean.length });
    return clean.length;
  }

  /** Answer index 1 is Ans (the newest result); 2 is the previous answer, etc. */
  getAnswers(limit = 5) {
    const out = [];
    for (const entry of this.entries) {
      const views = resultViews(entry, this.settings);
      if (!views) continue;
      const text = views.primaryText;
      if (!text) continue;
      out.push({
        index: out.length + 1,
        text,
        latex: views.primaryLatex,
        exactText: views.exactText,
        decimalText: views.decimalText,
        entry,
        views,
      });
      if (out.length >= limit) break;
    }
    return out;
  }

  getAns(index = 1) {
    const n = Math.max(1, Math.trunc(Number(index) || 1));
    const answers = this.getAnswers(n);
    return answers[n - 1] || null;
  }

  /** Expand "Ans", "ans", "Ans2" or "Ans(2)" to an answer record, or null. */
  resolveAnsToken(token) {
    const m = /^ans(?:\(?(\d+)\)?)?$/i.exec(String(token ?? '').trim());
    if (!m) return null;
    return this.getAns(m[1] ? Number(m[1]) : 1);
  }
}

export function createCalculatorTapeStore(opts = {}) {
  return new CalculatorTapeStore(opts);
}

// ---------------------------------------------------------------------------
// Small display helpers shared with the view layer
// ---------------------------------------------------------------------------

const pad2 = n => String(n).padStart(2, '0');

/** Compact local timestamp: "14:05" today, "2025-03-08 14:05" otherwise. */
export function formatEntryTime(ts, now = Date.now()) {
  if (!Number.isFinite(ts)) return '';
  const d = new Date(ts);
  const n = new Date(now);
  const hm = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  const sameDay = d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
  return sameDay ? hm : `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${hm}`;
}

/** Digits-only pretty display: ASCII minus and e-notation become typeset-friendly. */
export function prettyNumberText(text) {
  return String(text ?? '')
    .replace(/-/g, '\u2212')
    .replace(/e\+?(-?\d+)$/i, (_, exp) => `×10^${exp}`);
}
