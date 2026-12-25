/**
 * Formularly — scientific calculator keypad.
 *
 * A self-contained, dependency-free ES module that renders a classic-style
 * scientific keypad (mode bar, tabbed key groups, memory register, number and
 * angle modes) and forwards insertions/commands to a host through a small
 * adapter interface or DOM CustomEvents.
 *
 * The module has no DOM dependency at import time, so its key catalog, state
 * store, shortcut matcher and controller can be tested in Node directly.
 *
 * Quick start:
 *   import { CalculatorKeypad } from './ui/calculator-keypad.js';
 *   const keypad = new CalculatorKeypad('#calculator-keypad', {
 *     target: '#calculator-entry',
 *     notation: 'latex',
 *   });
 */

import { browserLocalStorage } from '../core/web-storage.js';

export const KEYPAD_VERSION = '0.4.1.0';
export const DEFAULT_STORAGE_KEY = 'formularly.calculator.keypad.v1';
export const CARET_MARKER = '@@';

export const PRECISION_MIN = 1;
export const PRECISION_MAX = 15;
export const PRECISION_PRESETS = Object.freeze([4, 6, 8, 10, 12, 15]);

export const ANGLES = Object.freeze([
  Object.freeze({ value: 'deg', label: 'Degrees', short: 'DEG', name: 'degrees' }),
  Object.freeze({ value: 'rad', label: 'Radians', short: 'RAD', name: 'radians' }),
  Object.freeze({ value: 'grad', label: 'Gradians', short: 'GRAD', name: 'gradians' }),
]);

export const FORMATS = Object.freeze([
  Object.freeze({ value: 'normal', label: 'Normal', short: 'Normal', name: 'normal notation' }),
  Object.freeze({ value: 'scientific', label: 'Scientific', short: 'Scientific', name: 'scientific notation' }),
  Object.freeze({ value: 'engineering', label: 'Engineering', short: 'Engineering', name: 'engineering notation' }),
]);

export const BASES = Object.freeze([
  Object.freeze({ value: 'dec', label: 'Decimal', short: 'DEC', name: 'decimal' }),
  Object.freeze({ value: 'hex', label: 'Hexadecimal', short: 'HEX', name: 'hexadecimal' }),
  Object.freeze({ value: 'oct', label: 'Octal', short: 'OCT', name: 'octal' }),
  Object.freeze({ value: 'bin', label: 'Binary', short: 'BIN', name: 'binary' }),
]);

export const DEFAULT_KEYPAD_STATE = Object.freeze({
  tab: 'basic',
  angle: 'deg',
  exact: true,
  format: 'normal',
  precision: 10,
  base: 'dec',
  complex: true,
  memory: 0,
});

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
const isThenable = value => value != null && typeof value.then === 'function';

export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function findOption(list, value) {
  return list.find(item => item.value === value) || null;
}

export function angleInfo(value) {
  return findOption(ANGLES, value) || ANGLES[0];
}

export function formatInfo(value) {
  return findOption(FORMATS, value) || FORMATS[0];
}

export function baseInfo(value) {
  return findOption(BASES, value) || BASES[0];
}

export function formatPrecision(precision) {
  const p = clamp(Math.round(Number(precision) || DEFAULT_KEYPAD_STATE.precision), PRECISION_MIN, PRECISION_MAX);
  return `${p} ${p === 1 ? 'digit' : 'digits'}`;
}

/**
 * Parse a calculator-style number. Returns null for anything that is not a
 * finite decimal or scientific-notation number.
 */
export function parseNumericValue(value) {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value !== 'string') return null;
  const text = value.trim().replace(/^[−–]/, '-');
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(text)) return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

function trimDecimalZeros(text) {
  if (!text.includes('.')) return text;
  return text.replace(/(\.\d*?[1-9])0+$/, '$1').replace(/\.0+$/, '');
}

function expandExponential(text) {
  const match = /^(-?)(\d+)(?:\.(\d+))?e([+-]?\d+)$/i.exec(text);
  if (!match) return text;
  const sign = match[1] || '';
  const intPart = match[2];
  const fracPart = match[3] || '';
  const exponent = parseInt(match[4], 10);
  const digits = intPart + fracPart;
  const point = intPart.length + exponent;
  if (point <= 0) return `${sign}0.${'0'.repeat(-point)}${digits}`;
  if (point >= digits.length) return `${sign}${digits}${'0'.repeat(point - digits.length)}`;
  return `${sign}${digits.slice(0, point)}.${digits.slice(point)}`;
}

/**
 * Format a number for the keypad display, memory recall and unit tests.
 * Normal output never shows floating point noise beyond `precision` significant
 * digits (0.1 + 0.2 displays as 0.3). Scientific and engineering output use
 * the compact `1.23e4` / `12.3e3` form accepted by calculator entries.
 */
export function formatNumber(value, opts = {}) {
  const format = opts.format || 'normal';
  const precision = clamp(
    Math.round(Number(opts.precision ?? DEFAULT_KEYPAD_STATE.precision)) || DEFAULT_KEYPAD_STATE.precision,
    PRECISION_MIN,
    PRECISION_MAX,
  );
  const requestedBase = opts.base || 'dec';
  const base = BASES.some(item => item.value === requestedBase) ? requestedBase : 'dec';
  let n;
  if (typeof value === 'number') n = value;
  else if (typeof value === 'string' && value.trim() !== '') n = Number(value.trim());
  else n = NaN;
  if (!Number.isFinite(n)) return String(value ?? '');
  if (n === 0) return '0';
  if (base !== 'dec' && Number.isInteger(n)) {
    const radix = base === 'hex' ? 16 : base === 'oct' ? 8 : 2;
    const prefix = base === 'hex' ? '0x' : base === 'oct' ? '0o' : '0b';
    const digits = Math.abs(n).toString(radix).toUpperCase();
    return `${n < 0 ? '-' : ''}${prefix}${digits}`;
  }
  if (format === 'scientific' || format === 'engineering') {
    const sign = n < 0 ? '-' : '';
    const abs = Math.abs(n);
    const expo = abs.toExponential(precision - 1);
    const [mantissaPart, exponentPart] = expo.split('e');
    const exponent10 = parseInt(exponentPart, 10);
    const step = format === 'engineering' ? 3 : 1;
    const exponent = format === 'engineering' ? Math.floor(exponent10 / 3) * 3 : exponent10;
    const shift = exponent10 - exponent;
    const mantissa = Number(mantissaPart) * 10 ** shift;
    const decimals = Math.max(0, precision - 1 - shift);
    const mantissaText = trimDecimalZeros(mantissa.toFixed(decimals));
    return `${sign}${mantissaText}e${exponent}`;
  }
  let text = n.toPrecision(precision);
  if (/e/i.test(text)) text = expandExponential(text);
  return trimDecimalZeros(text);
}

export function formatMemoryValue(state) {
  return formatNumber(state.memory, {
    format: state.format,
    precision: state.precision,
    base: state.base,
  });
}

// ---------------------------------------------------------------------------
// Keyboard shortcuts
// ---------------------------------------------------------------------------

const MODIFIER_ALIASES = Object.freeze({
  ctrl: 'Ctrl',
  control: 'Ctrl',
  alt: 'Alt',
  option: 'Alt',
  opt: 'Alt',
  shift: 'Shift',
  meta: 'Meta',
  cmd: 'Meta',
  command: 'Meta',
  super: 'Meta',
  win: 'Meta',
});

const NAMED_KEYS = Object.freeze({
  enter: 'Enter',
  return: 'Enter',
  backspace: 'Backspace',
  delete: 'Delete',
  del: 'Delete',
  escape: 'Escape',
  esc: 'Escape',
  space: 'Space',
  spacebar: 'Space',
  tab: 'Tab',
  arrowleft: 'ArrowLeft',
  arrowright: 'ArrowRight',
  arrowup: 'ArrowUp',
  arrowdown: 'ArrowDown',
  home: 'Home',
  end: 'End',
  pageup: 'PageUp',
  pagedown: 'PageDown',
  insert: 'Insert',
});

/**
 * Parse a shortcut string such as "Alt+Shift+S", "7", "+" or "Enter".
 * Returns null when the string is not a valid shortcut.
 */
export function parseShortcut(shortcut) {
  if (typeof shortcut !== 'string') return null;
  const raw = shortcut.trim();
  if (!raw) return null;
  if (raw === '+') return { ctrl: false, alt: false, shift: false, meta: false, key: '+', raw };
  const parts = raw.split('+').map(part => part.trim()).filter(Boolean);
  if (!parts.length) return null;
  let keyToken = parts.pop();
  if (keyToken === '') keyToken = '+';
  const mods = { ctrl: false, alt: false, shift: false, meta: false };
  for (const part of parts) {
    const canonical = MODIFIER_ALIASES[part.toLowerCase()];
    if (!canonical) return null;
    if (canonical === 'Ctrl') mods.ctrl = true;
    else if (canonical === 'Alt') mods.alt = true;
    else if (canonical === 'Shift') mods.shift = true;
    else if (canonical === 'Meta') mods.meta = true;
  }
  let key;
  if (keyToken.length === 1) {
    key = /[a-z]/i.test(keyToken) ? keyToken.toUpperCase() : keyToken;
  } else if (/^F(?:[1-9]|1[0-2])$/i.test(keyToken)) {
    key = keyToken.toUpperCase();
  } else {
    key = NAMED_KEYS[keyToken.toLowerCase()] || null;
  }
  if (!key) return null;
  return { ...mods, key, raw };
}

export function normalizeShortcut(shortcut) {
  let parsed;
  if (typeof shortcut === 'string') parsed = parseShortcut(shortcut);
  else if (shortcut && typeof shortcut === 'object' && typeof shortcut.key === 'string') parsed = shortcut;
  else return null;
  if (!parsed) return null;
  const mods = [];
  if (parsed.ctrl) mods.push('Ctrl');
  if (parsed.alt) mods.push('Alt');
  if (parsed.shift) mods.push('Shift');
  if (parsed.meta) mods.push('Meta');
  return [...mods, parsed.key].join('+');
}

export function shortcutHasModifier(shortcut) {
  const parsed = typeof shortcut === 'string' ? parseShortcut(shortcut) : shortcut;
  return !!(parsed && (parsed.ctrl || parsed.alt || parsed.meta));
}

/** Canonical shortcut string for a KeyboardEvent (for help overlays/tests). */
export function shortcutFromEvent(event) {
  if (!event) return null;
  let key = event.key;
  if (key === ' ' || key === 'Spacebar') key = 'Space';
  const chord = !!(event.ctrlKey || event.altKey || event.metaKey);
  if (chord && typeof event.code === 'string') {
    const letter = /^Key([A-Z])$/.exec(event.code);
    if (letter) key = letter[1];
    const digit = /^(?:Digit|Numpad)(\d)$/.exec(event.code);
    if (digit && !/[0-9]/.test(key || '')) key = digit[1];
  }
  if (typeof key === 'string' && key.length === 1 && /[a-z]/i.test(key)) key = key.toUpperCase();
  else if (typeof key === 'string' && NAMED_KEYS[key.toLowerCase()]) key = NAMED_KEYS[key.toLowerCase()];
  if (!key) return null;
  const mods = [];
  if (event.ctrlKey) mods.push('Ctrl');
  if (event.altKey) mods.push('Alt');
  // Shift is part of a symbol's identity (Shift+7 is &, Shift+= is +), so only
  // letters and named keys keep an explicit Shift modifier in the canonical form.
  const singleSymbol = typeof key === 'string' && key.length === 1 && !/[A-Za-z]/.test(key);
  if (event.shiftKey && !singleSymbol) mods.push('Shift');
  if (event.metaKey) mods.push('Meta');
  return [...mods, key].join('+');
}

/** Whether a KeyboardEvent activates the given shortcut. */
export function matchShortcut(event, shortcut) {
  const want = typeof shortcut === 'string' ? parseShortcut(shortcut) : shortcut;
  if (!want || !event) return false;
  if (!!event.ctrlKey !== want.ctrl) return false;
  if (!!event.altKey !== want.alt) return false;
  if (!!event.metaKey !== want.meta) return false;
  const key = want.key;
  if (key.length === 1 && /[A-Z]/.test(key)) {
    if (!!event.shiftKey !== want.shift) return false;
    const eventKey = typeof event.key === 'string' && event.key.length === 1 ? event.key.toUpperCase() : '';
    const codeLetter = /^Key([A-Z])$/.exec(event.code || '')?.[1] || '';
    return eventKey === key || codeLetter === key;
  }
  if (key.length === 1) {
    if (want.shift && !event.shiftKey) return false;
    if (event.key === key) return true;
    const numpad = { '+': 'NumpadAdd', '-': 'NumpadSubtract', '*': 'NumpadMultiply', '/': 'NumpadDivide', '.': 'NumpadDecimal' }[key];
    if (numpad && event.code === numpad) return true;
    if (/[0-9]/.test(key) && !event.shiftKey) {
      if (event.code === `Digit${key}` || event.code === `Numpad${key}`) return true;
    }
    return false;
  }
  if (!!event.shiftKey !== want.shift) return false;
  const eventKey = event.key === ' ' || event.key === 'Spacebar' ? 'Space' : event.key;
  return eventKey === key;
}

// ---------------------------------------------------------------------------
// Key definitions
// ---------------------------------------------------------------------------

function insertAction(plain, latex = plain) {
  return { type: 'insert', plain, latex };
}

function commandAction(name, extra = {}) {
  const action = { type: 'command', name, payload: extra.payload ?? null };
  if (extra.fallback) {
    const fallback = typeof extra.fallback === 'string'
      ? { plain: extra.fallback, latex: extra.fallback }
      : { plain: extra.fallback.plain, latex: extra.fallback.latex ?? extra.fallback.plain };
    action.fallback = fallback;
  }
  return action;
}

const MATH_GLYPHS = /[π√∛∫ΣΠ∏∞ℏεμθφσ±×÷−≤≥≈²³ˣʸ⁻¹ⁿ₀ₐᵇᵀ⌊⌋⌈⌉]/;

function key(id, tab, group, label, ariaLabel, shortcut, action, extra = {}) {
  return {
    id,
    tab,
    group,
    label,
    ariaLabel,
    shortcut,
    action,
    math: extra.math ?? (MATH_GLYPHS.test(label) || /^(?:sin|cos|tan|ln|log|exp|lim|sum|prod|det|inv|rank|mean|arg|conj|mod|gcd|lcm|round|floor|ceil)/.test(label)),
    ...extra,
  };
}

const PHYSICAL_CONSTANT_DATA = [
  { id: 'c', symbol: 'c', symbolPlain: 'c', symbolLatex: 'c', name: 'Speed of light in vacuum', value: 299792458, valueText: '299792458', unit: 'm/s', exact: true },
  { id: 'G', symbol: 'G', symbolPlain: 'G', symbolLatex: 'G', name: 'Newtonian constant of gravitation', value: 6.6743e-11, valueText: '6.67430e-11', unit: 'm³/(kg·s²)', exact: false },
  { id: 'h', symbol: 'h', symbolPlain: 'h', symbolLatex: 'h', name: 'Planck constant', value: 6.62607015e-34, valueText: '6.62607015e-34', unit: 'J·s', exact: true },
  { id: 'hbar', symbol: 'ℏ', symbolPlain: 'hbar', symbolLatex: '\\hbar', name: 'Reduced Planck constant', value: 1.054571817e-34, valueText: '1.054571817e-34', unit: 'J·s', exact: false },
  { id: 'k_B', symbol: 'k_B', symbolPlain: 'k_B', symbolLatex: 'k_B', name: 'Boltzmann constant', value: 1.380649e-23, valueText: '1.380649e-23', unit: 'J/K', exact: true },
  { id: 'N_A', symbol: 'N_A', symbolPlain: 'N_A', symbolLatex: 'N_A', name: 'Avogadro constant', value: 6.02214076e23, valueText: '6.02214076e23', unit: 'mol⁻¹', exact: true },
  { id: 'R', symbol: 'R', symbolPlain: 'R', symbolLatex: 'R', name: 'Molar gas constant', value: 8.314462618, valueText: '8.314462618', unit: 'J/(mol·K)', exact: true },
  { id: 'e_c', symbol: 'e_c', symbolPlain: 'e_c', symbolLatex: 'e_c', name: 'Elementary charge', value: 1.602176634e-19, valueText: '1.602176634e-19', unit: 'C', exact: true },
  { id: 'm_e', symbol: 'm_e', symbolPlain: 'm_e', symbolLatex: 'm_e', name: 'Electron mass', value: 9.1093837015e-31, valueText: '9.1093837015e-31', unit: 'kg', exact: false },
  { id: 'm_p', symbol: 'm_p', symbolPlain: 'm_p', symbolLatex: 'm_p', name: 'Proton mass', value: 1.67262192369e-27, valueText: '1.67262192369e-27', unit: 'kg', exact: false },
  { id: 'epsilon_0', symbol: 'ε₀', symbolPlain: 'eps_0', symbolLatex: '\\varepsilon_0', name: 'Vacuum electric permittivity', value: 8.8541878128e-12, valueText: '8.8541878128e-12', unit: 'F/m', exact: false },
  { id: 'mu_0', symbol: 'μ₀', symbolPlain: 'mu_0', symbolLatex: '\\mu_0', name: 'Vacuum magnetic permeability', value: 1.25663706212e-6, valueText: '1.25663706212e-6', unit: 'N/A²', exact: false },
  { id: 'g', symbol: 'g', symbolPlain: 'g', symbolLatex: 'g', name: 'Standard acceleration of gravity', value: 9.80665, valueText: '9.80665', unit: 'm/s²', exact: true },
  { id: 'F', symbol: 'F', symbolPlain: 'F', symbolLatex: 'F', name: 'Faraday constant', value: 96485.33212, valueText: '96485.33212', unit: 'C/mol', exact: true },
  { id: 'sigma', symbol: 'σ', symbolPlain: 'sigma', symbolLatex: '\\sigma', name: 'Stefan–Boltzmann constant', value: 5.670374419e-8, valueText: '5.670374419e-8', unit: 'W/(m²·K⁴)', exact: false },
];

export const PHYSICAL_CONSTANTS = Object.freeze(
  PHYSICAL_CONSTANT_DATA.map(item => Object.freeze({
    ...item,
    display: `${item.valueText} ${item.unit}${item.exact ? ' (exact)' : ''}`,
    source: 'CODATA 2018',
  })),
);

const CONSTANT_BY_ID = Object.freeze(Object.fromEntries(PHYSICAL_CONSTANTS.map(c => [c.id, c])));

function latexFromValueText(text) {
  const match = /^([+-]?\d+(?:\.\d+)?)e([+-]?\d+)$/i.exec(text);
  if (!match) return text;
  return `${match[1]} \\times 10^{${parseInt(match[2], 10)}}`;
}

function constantKey(id, label, ariaLabel, shortcut, constantId) {
  const constant = CONSTANT_BY_ID[constantId];
  return key(
    id,
    'constants',
    'Physical constants (CODATA 2018)',
    label,
    ariaLabel,
    shortcut,
    insertAction(constant.valueText, latexFromValueText(constant.valueText)),
    {
      constant,
      math: true,
      description: `${constant.name} — ${constant.display}`,
    },
  );
}

export const KEYPAD_TABS = Object.freeze([
  Object.freeze({ id: 'basic', label: 'Basic', shortcut: 'Alt+1', columns: 5, description: 'Digits, operators and entry controls' }),
  Object.freeze({ id: 'functions', label: 'Functions', shortcut: 'Alt+2', columns: 5, description: 'Trigonometry, logarithms, powers and number theory' }),
  Object.freeze({ id: 'calculus', label: 'Calculus', shortcut: 'Alt+3', columns: 4, description: 'Calculus, matrices, statistics and complex numbers' }),
  Object.freeze({ id: 'constants', label: 'Constants', shortcut: 'Alt+4', columns: 4, description: 'Mathematical and physical constants' }),
  Object.freeze({ id: 'memory', label: 'Memory', shortcut: 'Alt+5', columns: 3, description: 'Memory register and previous answers' }),
  Object.freeze({ id: 'modes', label: 'Modes', shortcut: 'Alt+6', columns: 4, description: 'Angle, answer, format, precision and base modes' }),
]);

const RAW_KEYS = [
  // -------------------------------------------------------------------------
  // Basic — laid out as a 5 x 6 calculator block (row order matters)
  // -------------------------------------------------------------------------
  key('digit7', 'basic', 'Entry', '7', '7', '7', insertAction('7')),
  key('digit8', 'basic', 'Entry', '8', '8', '8', insertAction('8')),
  key('digit9', 'basic', 'Entry', '9', '9', '9', insertAction('9')),
  key('divide', 'basic', 'Entry', '÷', 'Divide', '/', insertAction('÷', '\\div'), { tone: 'operator' }),
  key('backspace', 'basic', 'Entry', '⌫', 'Backspace', 'Backspace', commandAction('entry.backspace'), { tone: 'operator' }),

  key('digit4', 'basic', 'Entry', '4', '4', '4', insertAction('4')),
  key('digit5', 'basic', 'Entry', '5', '5', '5', insertAction('5')),
  key('digit6', 'basic', 'Entry', '6', '6', '6', insertAction('6')),
  key('multiply', 'basic', 'Entry', '×', 'Multiply', '*', insertAction('×', '\\times'), { tone: 'operator' }),
  key('clear', 'basic', 'Entry', 'C', 'Clear entry', 'Delete', commandAction('entry.clear'), { tone: 'danger' }),

  key('digit1', 'basic', 'Entry', '1', '1', '1', insertAction('1')),
  key('digit2', 'basic', 'Entry', '2', '2', '2', insertAction('2')),
  key('digit3', 'basic', 'Entry', '3', '3', '3', insertAction('3')),
  key('subtract', 'basic', 'Entry', '−', 'Subtract', '-', insertAction('-', '-'), { tone: 'operator' }),
  key('lparen', 'basic', 'Entry', '(', 'Open parenthesis', '(', insertAction('(')),

  key('digit0', 'basic', 'Entry', '0', '0', '0', insertAction('0')),
  key('decimal', 'basic', 'Entry', '.', 'Decimal point', '.', insertAction('.')),
  key('negate', 'basic', 'Entry', '±', 'Toggle sign', 'Alt+N', commandAction('entry.negate', { fallback: '-' })),
  key('add', 'basic', 'Entry', '+', 'Add', '+', insertAction('+'), { tone: 'operator' }),
  key('rparen', 'basic', 'Entry', ')', 'Close parenthesis', ')', insertAction(')')),

  key('square', 'basic', 'Entry', 'x²', 'Square', 'Alt+Q', insertAction('^2', '^{2}'), { tone: 'operator' }),
  key('sqrt', 'basic', 'Entry', '√x', 'Square root', 'Alt+R', insertAction('sqrt(@@)', '\\sqrt{@@}')),
  key('power', 'basic', 'Entry', 'xʸ', 'Power', 'Alt+Y', insertAction('^(@@)', '^{@@}')),
  key('evaluate', 'basic', 'Entry', '=', 'Evaluate', 'Enter', commandAction('calc.evaluate'), { tone: 'primary' }),
  key('ans', 'basic', 'Entry', 'Ans', 'Previous answer', 'Alt+A', insertAction('Ans', '\\mathrm{Ans}')),

  key('frac', 'basic', 'Entry', 'a/b', 'Fraction', 'Alt+F', insertAction('(@@)/()', '\\frac{@@}{}'), { math: true }),
  key('percent', 'basic', 'Entry', '%', 'Percent', '%', insertAction('%', '\\%')),
  key('pi', 'basic', 'Entry', 'π', 'Pi', 'Alt+P', insertAction('pi', '\\pi')),
  key('euler', 'basic', 'Entry', 'e', "Euler's number", 'Alt+E', insertAction('e', 'e'), { math: true }),
  key('reciprocal', 'basic', 'Entry', '1/x', 'Reciprocal', 'Alt+I', insertAction('1/(@@)', '\\frac{1}{@@}'), { math: true }),

  // -------------------------------------------------------------------------
  // Functions
  // -------------------------------------------------------------------------
  key('sin', 'functions', 'Trigonometry', 'sin', 'Sine', 'Alt+S', insertAction('sin(@@)', '\\sin(@@)')),
  key('cos', 'functions', 'Trigonometry', 'cos', 'Cosine', 'Alt+C', insertAction('cos(@@)', '\\cos(@@)')),
  key('tan', 'functions', 'Trigonometry', 'tan', 'Tangent', 'Alt+T', insertAction('tan(@@)', '\\tan(@@)')),
  key('asin', 'functions', 'Trigonometry', 'sin⁻¹', 'Inverse sine', 'Alt+Shift+S', insertAction('asin(@@)', '\\sin^{-1}(@@)')),
  key('acos', 'functions', 'Trigonometry', 'cos⁻¹', 'Inverse cosine', 'Alt+Shift+C', insertAction('acos(@@)', '\\cos^{-1}(@@)')),
  key('atan', 'functions', 'Trigonometry', 'tan⁻¹', 'Inverse tangent', 'Alt+Shift+T', insertAction('atan(@@)', '\\tan^{-1}(@@)')),
  key('sinh', 'functions', 'Trigonometry', 'sinh', 'Hyperbolic sine', 'Alt+H', insertAction('sinh(@@)', '\\sinh(@@)')),
  key('cosh', 'functions', 'Trigonometry', 'cosh', 'Hyperbolic cosine', 'Alt+J', insertAction('cosh(@@)', '\\cosh(@@)')),
  key('tanh', 'functions', 'Trigonometry', 'tanh', 'Hyperbolic tangent', 'Alt+K', insertAction('tanh(@@)', '\\tanh(@@)')),
  key('csc', 'functions', 'Trigonometry', 'csc', 'Cosecant', 'Alt+Shift+U', insertAction('csc(@@)', '\\csc(@@)')),
  key('sec', 'functions', 'Trigonometry', 'sec', 'Secant', 'Alt+Shift+V', insertAction('sec(@@)', '\\sec(@@)')),
  key('cot', 'functions', 'Trigonometry', 'cot', 'Cotangent', 'Alt+Shift+W', insertAction('cot(@@)', '\\cot(@@)')),
  key('asinh', 'functions', 'Trigonometry', 'sinh⁻¹', 'Inverse hyperbolic sine', 'Alt+Shift+H', insertAction('asinh(@@)', '\\sinh^{-1}(@@)')),
  key('acosh', 'functions', 'Trigonometry', 'cosh⁻¹', 'Inverse hyperbolic cosine', 'Alt+Shift+J', insertAction('acosh(@@)', '\\cosh^{-1}(@@)')),
  key('atanh', 'functions', 'Trigonometry', 'tanh⁻¹', 'Inverse hyperbolic tangent', 'Alt+Shift+K', insertAction('atanh(@@)', '\\tanh^{-1}(@@)')),

  key('ln', 'functions', 'Logarithms and exponentials', 'ln', 'Natural logarithm', 'Alt+L', insertAction('ln(@@)', '\\ln(@@)')),
  key('log10', 'functions', 'Logarithms and exponentials', 'log₁₀', 'Common logarithm base 10', 'Alt+G', insertAction('log10(@@)', '\\log_{10}(@@)')),
  key('logbase', 'functions', 'Logarithms and exponentials', 'log_b', 'Logarithm of any base', 'Alt+B', insertAction('log_b(@@)', '\\log_{b}(@@)')),
  key('exp', 'functions', 'Logarithms and exponentials', 'eˣ', 'Exponential e to the x', 'Alt+X', insertAction('exp(@@)', 'e^{@@}')),

  key('cbrt', 'functions', 'Powers and roots', '∛x', 'Cube root', 'Alt+Shift+R', insertAction('cbrt(@@)', '\\sqrt[3]{@@}')),
  key('nthroot', 'functions', 'Powers and roots', 'ⁿ√x', 'Nth root', 'Alt+Shift+Q', insertAction('root(@@, )', '\\sqrt[n]{@@}')),
  key('abs', 'functions', 'Powers and roots', '|x|', 'Absolute value', 'Alt+Shift+A', insertAction('abs(@@)', '\\left|@@\\right|')),

  key('factorial', 'functions', 'Number theory', 'n!', 'Factorial', 'Alt+Shift+F', insertAction('!', '!'), { math: true }),
  key('ncr', 'functions', 'Number theory', 'nCr', 'Combinations n choose r', 'Alt+N', insertAction('nCr(@@, )', '\\operatorname{nCr}(@@, )')),
  key('npr', 'functions', 'Number theory', 'nPr', 'Permutations n P r', 'Alt+Shift+N', insertAction('nPr(@@, )', '\\operatorname{nPr}(@@, )')),
  key('mod', 'functions', 'Number theory', 'mod', 'Modulo', 'Alt+M', insertAction(' mod ', '\\operatorname{mod} ')),
  key('gcd', 'functions', 'Number theory', 'gcd', 'Greatest common divisor', 'Alt+D', insertAction('gcd(@@, )', '\\operatorname{gcd}(@@, )')),
  key('lcm', 'functions', 'Number theory', 'lcm', 'Least common multiple', 'Alt+Shift+D', insertAction('lcm(@@, )', '\\operatorname{lcm}(@@, )')),
  key('floor', 'functions', 'Number theory', '⌊x⌋', 'Floor', 'Alt+Shift+L', insertAction('floor(@@)', '\\lfloor @@ \\rfloor')),
  key('ceil', 'functions', 'Number theory', '⌈x⌉', 'Ceiling', 'Alt+Shift+E', insertAction('ceil(@@)', '\\lceil @@ \\rceil')),
  key('round', 'functions', 'Number theory', 'round', 'Round to nearest integer', 'Alt+Shift+Y', insertAction('round(@@)', '\\operatorname{round}(@@)')),
  key('rand', 'functions', 'Number theory', 'rand', 'Random number between 0 and 1', 'Alt+Shift+Z', insertAction('rand()', '\\operatorname{rand}()')),
  key('randint', 'functions', 'Number theory', 'randint', 'Random integer between two bounds', 'Alt+Shift+I', insertAction('randint(@@, )', '\\operatorname{randint}(@@, )')),

  // -------------------------------------------------------------------------
  // Calculus, matrices, statistics and complex numbers
  // -------------------------------------------------------------------------
  key('diff', 'calculus', 'Calculus', 'd/dx', 'Derivative with respect to x', 'Alt+D', insertAction('diff(@@, x)', '\\frac{d}{dx}\\left(@@\\right)')),
  key('int', 'calculus', 'Calculus', '∫', 'Indefinite integral', 'Alt+I', insertAction('integrate(@@, x)', '\\int @@ \\, dx')),
  key('intdef', 'calculus', 'Calculus', '∫ₐᵇ', 'Definite integral', 'Alt+Shift+I', insertAction('integrate(@@, x, a, b)', '\\int_{a}^{b} @@ \\, dx')),
  key('limit', 'calculus', 'Calculus', 'lim', 'Limit', 'Alt+L', insertAction('limit(@@, x, 0)', '\\lim_{x \\to 0} @@')),
  key('sum', 'calculus', 'Calculus', 'Σ', 'Summation', 'Alt+S', insertAction('sum(@@, k, 1, n)', '\\sum_{k=1}^{n} @@')),
  key('prod', 'calculus', 'Calculus', '∏', 'Product', 'Alt+P', insertAction('product(@@, k, 1, n)', '\\prod_{k=1}^{n} @@')),
  key('solve', 'calculus', 'Calculus', 'Solve', 'Solve equation', 'Alt+V', insertAction('solve(@@)', '\\operatorname{solve}(@@)')),
  key('simplify', 'calculus', 'Calculus', 'Simplify', 'Simplify expression', 'Alt+F', insertAction('simplify(@@)', '\\operatorname{simplify}(@@)')),
  key('expand', 'calculus', 'Calculus', 'Expand', 'Expand expression', 'Alt+X', insertAction('expand(@@)', '\\operatorname{expand}(@@)')),
  key('factor', 'calculus', 'Calculus', 'Factor', 'Factor expression', 'Alt+Shift+F', insertAction('factor(@@)', '\\operatorname{factor}(@@)')),
  key('partfrac', 'calculus', 'Calculus', 'Partial fractions', 'Partial fraction decomposition', 'Alt+Shift+9', insertAction('partfrac(@@, x)', '\\operatorname{partfrac}(@@, x)')),

  key('matrix2', 'calculus', 'Matrices and vectors', '2×2', 'Two by two matrix', 'Alt+M', insertAction('[[@@, 0], [0, 1]]', '\\begin{pmatrix} @@ & 0 \\\\ 0 & 1 \\end{pmatrix}')),
  key('det', 'calculus', 'Matrices and vectors', 'det', 'Determinant', 'Alt+T', insertAction('det(@@)', '\\operatorname{det}(@@)')),
  key('inv', 'calculus', 'Matrices and vectors', 'inv', 'Matrix inverse', 'Alt+Shift+T', insertAction('inv(@@)', '\\operatorname{inv}(@@)')),
  key('transpose', 'calculus', 'Matrices and vectors', 'Aᵀ', 'Transpose', 'Alt+Shift+A', insertAction('transpose(@@)', '\\operatorname{transpose}(@@)')),
  key('rank', 'calculus', 'Matrices and vectors', 'rank', 'Matrix rank', 'Alt+Shift+R', insertAction('rank(@@)', '\\operatorname{rank}(@@)')),

  key('mean', 'calculus', 'Statistics', 'mean', 'Mean', 'Alt+Shift+N', insertAction('mean(@@)', '\\operatorname{mean}(@@)')),
  key('median', 'calculus', 'Statistics', 'median', 'Median', 'Alt+Shift+E', insertAction('median(@@)', '\\operatorname{median}(@@)')),
  key('stdev', 'calculus', 'Statistics', 's', 'Sample standard deviation', 'Alt+Shift+D', insertAction('stdev(@@)', '\\operatorname{stdev}(@@)')),
  key('stdevp', 'calculus', 'Statistics', 'σ', 'Population standard deviation', 'Alt+Shift+Q', insertAction('stdevp(@@)', '\\operatorname{stdevp}(@@)')),

  key('conj', 'calculus', 'Complex numbers', 'conj', 'Complex conjugate', 'Alt+J', insertAction('conj(@@)', '\\overline{@@}')),
  key('arg', 'calculus', 'Complex numbers', 'arg', 'Complex argument', 'Alt+Shift+J', insertAction('arg(@@)', '\\arg(@@)')),
  key('re', 'calculus', 'Complex numbers', 'Re', 'Real part', 'Alt+Shift+U', insertAction('re(@@)', '\\operatorname{Re}(@@)')),
  key('im', 'calculus', 'Complex numbers', 'Im', 'Imaginary part', 'Alt+Shift+W', insertAction('im(@@)', '\\operatorname{Im}(@@)')),

  // -------------------------------------------------------------------------
  // Constants
  // -------------------------------------------------------------------------
  key('const-pi', 'constants', 'Mathematical constants', 'π', 'Pi', 'Alt+P', insertAction('pi', '\\pi'), { description: '3.14159…' }),
  key('const-e', 'constants', 'Mathematical constants', 'e', "Euler's number", 'Alt+E', insertAction('e', 'e'), { description: '2.71828…', math: true }),
  key('const-i', 'constants', 'Mathematical constants', 'i', 'Imaginary unit', 'Alt+I', insertAction('i', 'i'), { description: '√(−1)', math: true }),
  key('const-phi', 'constants', 'Mathematical constants', 'φ', 'Golden ratio', 'Alt+Shift+F', insertAction('phi', '\\varphi'), { description: '1.61803…' }),
  key('const-inf', 'constants', 'Mathematical constants', '∞', 'Infinity', 'Alt+Shift+U', insertAction('inf', '\\infty')),

  constantKey('const-c', 'c', 'Speed of light in vacuum', 'Alt+C', 'c'),
  constantKey('const-G', 'G', 'Newtonian constant of gravitation', 'Alt+G', 'G'),
  constantKey('const-h', 'h', 'Planck constant', 'Alt+H', 'h'),
  constantKey('const-hbar', 'ℏ', 'Reduced Planck constant', 'Alt+Shift+H', 'hbar'),
  constantKey('const-kB', 'k_B', 'Boltzmann constant', 'Alt+K', 'k_B'),
  constantKey('const-NA', 'N_A', 'Avogadro constant', 'Alt+N', 'N_A'),
  constantKey('const-R', 'R', 'Molar gas constant', 'Alt+R', 'R'),
  constantKey('const-ec', 'e_c', 'Elementary charge', 'Alt+Shift+E', 'e_c'),
  constantKey('const-me', 'm_e', 'Electron mass', 'Alt+M', 'm_e'),
  constantKey('const-mp', 'm_p', 'Proton mass', 'Alt+Shift+J', 'm_p'),
  constantKey('const-eps0', 'ε₀', 'Vacuum electric permittivity', 'Alt+Shift+Z', 'epsilon_0'),
  constantKey('const-mu0', 'μ₀', 'Vacuum magnetic permeability', 'Alt+Shift+Y', 'mu_0'),
  constantKey('const-g', 'g', 'Standard acceleration of gravity', 'Alt+Shift+D', 'g'),
  constantKey('const-F', 'F', 'Faraday constant', 'Alt+Shift+A', 'F'),
  constantKey('const-sigma', 'σ', 'Stefan–Boltzmann constant', 'Alt+Shift+L', 'sigma'),

  // -------------------------------------------------------------------------
  // Memory
  // -------------------------------------------------------------------------
  key('memory-clear', 'memory', 'Memory register', 'MC', 'Memory clear', 'Alt+Shift+C', commandAction('memory.clear'), { tone: 'memory' }),
  key('memory-recall', 'memory', 'Memory register', 'MR', 'Memory recall', 'Alt+R', commandAction('memory.recall'), { tone: 'memory' }),
  key('memory-add', 'memory', 'Memory register', 'M+', 'Memory add', 'Alt+Shift+A', commandAction('memory.add'), { tone: 'memory' }),
  key('memory-subtract', 'memory', 'Memory register', 'M−', 'Memory subtract', 'Alt+Shift+S', commandAction('memory.subtract'), { tone: 'memory' }),
  key('memory-store', 'memory', 'Memory register', 'MS', 'Memory store', 'Alt+S', commandAction('memory.store'), { tone: 'memory' }),
  key('previous', 'memory', 'Memory register', 'Prev', 'Previous answer', 'Alt+P', commandAction('history.prev'), { tone: 'memory' }),

  // -------------------------------------------------------------------------
  // Modes
  // -------------------------------------------------------------------------
  key('mode-deg', 'modes', 'Angle', 'DEG', 'Degrees', 'Alt+D', commandAction('mode.angle.set', { payload: { value: 'deg' } }), { tone: 'mode' }),
  key('mode-rad', 'modes', 'Angle', 'RAD', 'Radians', 'Alt+R', commandAction('mode.angle.set', { payload: { value: 'rad' } }), { tone: 'mode' }),
  key('mode-grad', 'modes', 'Angle', 'GRAD', 'Gradians', 'Alt+G', commandAction('mode.angle.set', { payload: { value: 'grad' } }), { tone: 'mode' }),

  key('mode-exact', 'modes', 'Answer format', 'Exact', 'Exact answers', 'Alt+E', commandAction('mode.exact.set', { payload: { value: true } }), { tone: 'mode' }),
  key('mode-decimal', 'modes', 'Answer format', 'Decimal', 'Decimal answers', 'Alt+Shift+E', commandAction('mode.exact.set', { payload: { value: false } }), { tone: 'mode' }),

  key('mode-normal', 'modes', 'Number format', 'Normal', 'Normal number format', 'Alt+N', commandAction('mode.format.set', { payload: { value: 'normal' } }), { tone: 'mode' }),
  key('mode-scientific', 'modes', 'Number format', 'Scientific', 'Scientific notation', 'Alt+Shift+S', commandAction('mode.format.set', { payload: { value: 'scientific' } }), { tone: 'mode' }),
  key('mode-engineering', 'modes', 'Number format', 'Engineering', 'Engineering notation', 'Alt+Shift+N', commandAction('mode.format.set', { payload: { value: 'engineering' } }), { tone: 'mode' }),

  key('mode-precision-dec', 'modes', 'Precision', '−', 'Decrease precision', 'Alt+Shift+Q', commandAction('mode.precision.dec'), { tone: 'mode' }),
  key('mode-precision-inc', 'modes', 'Precision', '+', 'Increase precision', 'Alt+Shift+W', commandAction('mode.precision.inc'), { tone: 'mode' }),

  key('mode-base-dec', 'modes', 'Number base', 'DEC', 'Decimal base', 'Alt+Shift+J', commandAction('mode.base.set', { payload: { value: 'dec' } }), { tone: 'mode' }),
  key('mode-base-hex', 'modes', 'Number base', 'HEX', 'Hexadecimal base', 'Alt+Shift+H', commandAction('mode.base.set', { payload: { value: 'hex' } }), { tone: 'mode' }),
  key('mode-base-oct', 'modes', 'Number base', 'OCT', 'Octal base', 'Alt+Shift+Y', commandAction('mode.base.set', { payload: { value: 'oct' } }), { tone: 'mode' }),
  key('mode-base-bin', 'modes', 'Number base', 'BIN', 'Binary base', 'Alt+Shift+I', commandAction('mode.base.set', { payload: { value: 'bin' } }), { tone: 'mode' }),

  key('mode-complex', 'modes', 'Complex numbers', 'Complex', 'Complex numbers', 'Alt+Shift+Z', commandAction('mode.complex.toggle'), { tone: 'mode' }),
];

export const KEY_DEFINITIONS = Object.freeze(
  RAW_KEYS.map(def => {
    const shortcut = normalizeShortcut(def.shortcut);
    if (!shortcut) throw new Error(`Invalid shortcut for key ${def.id}: ${def.shortcut}`);
    const title = def.description
      ? `${def.ariaLabel} — ${def.description} (${shortcut})`
      : `${def.ariaLabel} (${shortcut})`;
    const action = Object.freeze({ ...def.action });
    return Object.freeze({
      ...def,
      shortcut,
      title,
      math: !!def.math,
      action,
    });
  }),
);

export const KEYS_BY_ID = Object.freeze(Object.fromEntries(KEY_DEFINITIONS.map(item => [item.id, item])));

export const MODE_BAR_ITEMS = Object.freeze([
  Object.freeze({ id: 'bar-angle', label: 'Angle', command: 'mode.angle.cycle', shortcut: 'Alt+Shift+G', action: Object.freeze({ type: 'command', name: 'mode.angle.cycle', payload: null }) }),
  Object.freeze({ id: 'bar-exact', label: 'Answer', command: 'mode.exact.toggle', shortcut: 'Alt+Shift+X', action: Object.freeze({ type: 'command', name: 'mode.exact.toggle', payload: null }) }),
  Object.freeze({ id: 'bar-format', label: 'Format', command: 'mode.format.cycle', shortcut: 'Alt+Shift+O', action: Object.freeze({ type: 'command', name: 'mode.format.cycle', payload: null }) }),
  Object.freeze({ id: 'bar-precision', label: 'Digits', command: 'mode.precision.cycle', shortcut: 'Alt+Shift+P', action: Object.freeze({ type: 'command', name: 'mode.precision.cycle', payload: null }) }),
  Object.freeze({ id: 'bar-base', label: 'Base', command: 'mode.base.cycle', shortcut: 'Alt+Shift+B', action: Object.freeze({ type: 'command', name: 'mode.base.cycle', payload: null }) }),
  Object.freeze({ id: 'bar-memory', label: 'Memory', command: 'memory.recall', shortcut: 'Alt+Shift+M', action: Object.freeze({ type: 'command', name: 'memory.recall', payload: null }) }),
].map(item => Object.freeze({
  ...item,
  tab: null,
  modeBar: true,
  ariaLabel: item.label,
  title: `${item.label} — ${item.shortcut}`,
})));

export const MODE_BAR_BY_ID = Object.freeze(Object.fromEntries(MODE_BAR_ITEMS.map(item => [item.id, item])));

export function getKey(id) {
  return KEYS_BY_ID[id] || null;
}

export function getModeBarItem(id) {
  return MODE_BAR_BY_ID[id] || null;
}

export function getAnyKey(id) {
  return KEYS_BY_ID[id] || MODE_BAR_BY_ID[id] || null;
}

export function keysForTab(tabId) {
  return KEY_DEFINITIONS.filter(item => item.tab === tabId);
}

export function groupKeysForTab(tabId) {
  const groups = [];
  let current = null;
  for (const item of keysForTab(tabId)) {
    if (!current || current.group !== item.group) {
      current = { group: item.group, keys: [] };
      groups.push(current);
    }
    current.keys.push(item);
  }
  return groups;
}

/**
 * Flat list of every tab, mode-bar and key shortcut, ready for a help overlay
 * or command palette. Each entry has { id, kind, label, shortcut, tab, group? }.
 */
export function shortcutEntries() {
  return [
    ...KEYPAD_TABS.map(tab => ({
      id: `tab-${tab.id}`,
      kind: 'tab',
      label: `${tab.label} keys`,
      shortcut: tab.shortcut,
      tab: tab.id,
      group: 'Sections',
    })),
    ...MODE_BAR_ITEMS.map(item => ({
      id: item.id,
      kind: 'mode',
      label: item.label,
      shortcut: item.shortcut,
      tab: null,
      group: 'Mode bar',
    })),
    ...KEY_DEFINITIONS.map(item => ({
      id: item.id,
      kind: 'key',
      label: item.ariaLabel,
      shortcut: item.shortcut,
      tab: item.tab,
      group: item.group,
    })),
  ];
}

export function resolveTabShortcut(shortcut) {
  const wanted = normalizeShortcut(shortcut);
  if (!wanted) return null;
  return KEYPAD_TABS.find(tab => tab.shortcut === wanted) || null;
}

/**
 * Resolve a shortcut in the context of the active tab. The mode bar is always
 * available; the active tab wins over other tabs; a shortcut that appears in
 * exactly one place in any tab also resolves from any tab.
 */
export function resolveKeyShortcut(shortcut, activeTab = DEFAULT_KEYPAD_STATE.tab) {
  const wanted = normalizeShortcut(shortcut);
  if (!wanted) return null;
  const modeItem = MODE_BAR_ITEMS.find(item => item.shortcut === wanted);
  if (modeItem) return modeItem;
  const inTab = KEY_DEFINITIONS.find(item => item.tab === activeTab && item.shortcut === wanted);
  if (inTab) return inTab;
  const matches = KEY_DEFINITIONS.filter(item => item.shortcut === wanted);
  return matches.length === 1 ? matches[0] : null;
}

/**
 * Turn a key's insert template into concrete text and a caret index.
 * `@@` marks the caret position and is removed from the inserted text.
 */
export function materializeInsert(keyOrAction, notation = 'latex', options = {}) {
  const isKey = keyOrAction && keyOrAction.action;
  const action = isKey ? keyOrAction.action : keyOrAction;
  if (!action || action.type !== 'insert') return null;
  let plain = action.plain;
  let latex = action.latex ?? action.plain;
  if (isKey && keyOrAction.constant && options.constantStyle === 'symbol') {
    plain = keyOrAction.constant.symbolPlain ?? keyOrAction.constant.symbol ?? plain;
    latex = keyOrAction.constant.symbolLatex ?? keyOrAction.constant.symbol ?? latex;
  }
  let raw = notation === 'plain' ? plain : latex;
  raw = raw == null ? '' : String(raw);
  const marker = raw.indexOf(CARET_MARKER);
  if (marker === -1) return { text: raw, caret: raw.length };
  return {
    text: raw.slice(0, marker) + raw.slice(marker + CARET_MARKER.length),
    caret: marker,
  };
}

// ---------------------------------------------------------------------------
// Persistent state (modes + memory)
// ---------------------------------------------------------------------------

function defaultStorage() {
  return browserLocalStorage();
}

export function sanitizeState(raw) {
  const out = {};
  if (!raw || typeof raw !== 'object') return out;
  if (findOption(ANGLES, raw.angle)) out.angle = raw.angle;
  if (typeof raw.exact === 'boolean') out.exact = raw.exact;
  if (findOption(FORMATS, raw.format)) out.format = raw.format;
  if (Number.isFinite(raw.precision)) out.precision = clamp(Math.round(raw.precision), PRECISION_MIN, PRECISION_MAX);
  if (findOption(BASES, raw.base)) out.base = raw.base;
  if (typeof raw.complex === 'boolean') out.complex = raw.complex;
  if (Number.isFinite(raw.memory)) out.memory = Object.is(raw.memory, -0) ? 0 : raw.memory;
  if (KEYPAD_TABS.some(tab => tab.id === raw.tab)) out.tab = raw.tab;
  return out;
}

function cleanMemoryNumber(value) {
  if (!Number.isFinite(value)) return value;
  if (value === 0) return 0;
  const cleaned = Number(value.toPrecision(15));
  return Number.isFinite(cleaned) ? cleaned : value;
}

export class KeypadState {
  constructor(options = {}) {
    this.storageKey = options.storageKey || DEFAULT_STORAGE_KEY;
    this.storage = options.storage !== undefined ? options.storage : defaultStorage();
    this._listeners = new Set();
    let stored = null;
    try {
      const raw = this.storage && typeof this.storage.getItem === 'function'
        ? this.storage.getItem(this.storageKey)
        : null;
      if (raw) stored = sanitizeState(JSON.parse(raw));
    } catch {
      stored = null;
    }
    const initial = sanitizeState(options.initial || options.state || null);
    this._state = { ...DEFAULT_KEYPAD_STATE, ...(stored || {}), ...initial };
    if (typeof options.tab === 'string' && KEYPAD_TABS.some(tab => tab.id === options.tab)) this._state.tab = options.tab;
  }

  snapshot() {
    return { ...this._state };
  }

  get(key) {
    return this._state[key];
  }

  _write() {
    if (!this.storage || typeof this.storage.setItem !== 'function') return;
    try {
      this.storage.setItem(this.storageKey, JSON.stringify(this._state));
    } catch {
      /* quota or privacy errors must never break the keypad */
    }
  }

  _emit(changed, previous) {
    if (!changed.length) return;
    const event = { state: this.snapshot(), changed: [...changed], previous };
    for (const listener of [...this._listeners]) {
      try {
        listener(event);
      } catch (err) {
        if (typeof console !== 'undefined' && console.error) console.error('calculator keypad listener failed', err);
      }
    }
  }

  onChange(listener) {
    if (typeof listener !== 'function') return () => {};
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  set(patch) {
    const clean = sanitizeState(patch || {});
    const previous = this.snapshot();
    const changed = [];
    for (const [key, value] of Object.entries(clean)) {
      if (!Object.is(this._state[key], value)) {
        this._state[key] = value;
        changed.push(key);
      }
    }
    if (changed.length) {
      this._write();
      this._emit(changed, previous);
    }
    return this.snapshot();
  }

  setTab(tabId) {
    if (!KEYPAD_TABS.some(tab => tab.id === tabId)) return this.snapshot();
    return this.set({ tab: tabId });
  }

  cycleAngle() {
    const current = ANGLES.findIndex(item => item.value === this._state.angle);
    const next = ANGLES[(current + 1) % ANGLES.length];
    return this.set({ angle: next.value });
  }

  setAngle(value) {
    if (!findOption(ANGLES, value)) return this.snapshot();
    return this.set({ angle: value });
  }

  toggleExact() {
    return this.set({ exact: !this._state.exact });
  }

  setExact(value) {
    return this.set({ exact: !!value });
  }

  cycleFormat() {
    const current = FORMATS.findIndex(item => item.value === this._state.format);
    const next = FORMATS[(current + 1) % FORMATS.length];
    return this.set({ format: next.value });
  }

  setFormat(value) {
    if (!findOption(FORMATS, value)) return this.snapshot();
    return this.set({ format: value });
  }

  setPrecision(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return this.snapshot();
    return this.set({ precision: clamp(Math.round(n), PRECISION_MIN, PRECISION_MAX) });
  }

  incPrecision() {
    return this.setPrecision(this._state.precision + 1);
  }

  decPrecision() {
    return this.setPrecision(this._state.precision - 1);
  }

  cyclePrecision() {
    const current = this._state.precision;
    const next = PRECISION_PRESETS.find(p => p > current) ?? PRECISION_PRESETS[0];
    return this.setPrecision(next);
  }

  cycleBase() {
    const current = BASES.findIndex(item => item.value === this._state.base);
    const next = BASES[(current + 1) % BASES.length];
    return this.set({ base: next.value });
  }

  setBase(value) {
    if (!findOption(BASES, value)) return this.snapshot();
    return this.set({ base: value });
  }

  toggleComplex() {
    return this.set({ complex: !this._state.complex });
  }

  setComplex(value) {
    return this.set({ complex: !!value });
  }

  memoryClear() {
    return this.set({ memory: 0 });
  }

  memoryStore(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return this.snapshot();
    return this.set({ memory: Object.is(value, -0) ? 0 : value });
  }

  memoryAdd(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return this.snapshot();
    return this.set({ memory: cleanMemoryNumber(this._state.memory + value) });
  }

  memorySubtract(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return this.snapshot();
    return this.set({ memory: cleanMemoryNumber(this._state.memory - value) });
  }

  memoryRecall() {
    return this._state.memory;
  }
}

// ---------------------------------------------------------------------------
// Mode bar text
// ---------------------------------------------------------------------------

export function modeBarValueText(itemId, snapshot = {}) {
  const state = { ...DEFAULT_KEYPAD_STATE, ...snapshot };
  switch (itemId) {
    case 'bar-angle': return angleInfo(state.angle).short;
    case 'bar-exact': return state.exact ? 'Exact' : 'Decimal';
    case 'bar-format': return formatInfo(state.format).short;
    case 'bar-precision': return String(state.precision);
    case 'bar-base': return baseInfo(state.base).short;
    case 'bar-memory': return formatMemoryValue(state);
    default: return '';
  }
}

export function modeBarAriaLabel(itemId, snapshot = {}) {
  const state = { ...DEFAULT_KEYPAD_STATE, ...snapshot };
  switch (itemId) {
    case 'bar-angle': {
      const index = ANGLES.findIndex(item => item.value === state.angle);
      const next = ANGLES[(index + 1) % ANGLES.length];
      return `Angle mode: ${angleInfo(state.angle).name}. Activate to switch to ${next.name}.`;
    }
    case 'bar-exact': {
      return state.exact
        ? 'Answer format: exact. Activate to switch to decimal answers.'
        : 'Answer format: decimal. Activate to switch to exact answers.';
    }
    case 'bar-format': {
      const index = FORMATS.findIndex(item => item.value === state.format);
      const next = FORMATS[(index + 1) % FORMATS.length];
      return `Number format: ${formatInfo(state.format).name}. Activate to switch to ${next.name}.`;
    }
    case 'bar-precision':
      return `Precision: ${formatPrecision(state.precision)}. Activate to cycle precision presets.`;
    case 'bar-base': {
      const index = BASES.findIndex(item => item.value === state.base);
      const next = BASES[(index + 1) % BASES.length];
      return `Number base: ${baseInfo(state.base).name}. Activate to switch to ${next.name}.`;
    }
    case 'bar-memory':
      return `Memory: ${formatMemoryValue(state)}. Activate to insert the memory value.`;
    default:
      return '';
  }
}

export function modeBarTitle(itemId, snapshot = {}) {
  const item = getModeBarItem(itemId);
  const label = item ? item.label : itemId;
  const shortcut = item ? item.shortcut : '';
  return `${label}: ${modeBarValueText(itemId, snapshot)} (${shortcut})`;
}

export function getPressedState(keyOrId, snapshot = {}) {
  const key = typeof keyOrId === 'string' ? getKey(keyOrId) : keyOrId;
  if (!key || !key.action || key.action.type !== 'command') return undefined;
  const state = { ...DEFAULT_KEYPAD_STATE, ...snapshot };
  const action = key.action;
  switch (action.name) {
    case 'mode.angle.set': return state.angle === action.payload?.value;
    case 'mode.exact.set': return !!state.exact === !!action.payload?.value;
    case 'mode.format.set': return state.format === action.payload?.value;
    case 'mode.base.set': return state.base === action.payload?.value;
    case 'mode.complex.toggle': return !!state.complex;
    default: return undefined;
  }
}

// ---------------------------------------------------------------------------
// Input adapter for plain <input> / <textarea> entry fields
// ---------------------------------------------------------------------------

export class InputHostAdapter {
  constructor(input) {
    this.input = input || null;
  }

  _value() {
    if (!this.input) return '';
    return typeof this.input.value === 'string' ? this.input.value : String(this.input.value ?? '');
  }

  _emitInput() {
    if (!this.input || typeof this.input.dispatchEvent !== 'function') return;
    try {
      const event = typeof Event === 'function'
        ? new Event('input', { bubbles: true })
        : null;
      if (event) this.input.dispatchEvent(event);
    } catch {
      /* synthetic events are best-effort */
    }
  }

  _selection() {
    const value = this._value();
    const rawStart = this.input && Number.isInteger(this.input.selectionStart) ? this.input.selectionStart : value.length;
    const start = clamp(rawStart, 0, value.length);
    const rawEnd = this.input && Number.isInteger(this.input.selectionEnd) ? this.input.selectionEnd : start;
    const end = clamp(rawEnd, start, value.length);
    return { start, end };
  }

  _setSelection(position) {
    if (!this.input || typeof this.input.setSelectionRange !== 'function') return;
    try {
      this.input.setSelectionRange(position, position);
    } catch {
      /* some input types do not expose a text selection */
    }
  }

  insertText(text, { caret = String(text ?? '').length } = {}) {
    if (!this.input) return false;
    const value = this._value();
    const { start, end } = this._selection();
    const insert = String(text ?? '');
    this.input.value = value.slice(0, start) + insert + value.slice(end);
    const pos = start + clamp(Number(caret) || 0, 0, insert.length);
    this._setSelection(pos);
    this._emitInput();
    return { value: this.input.value, caret: pos };
  }

  backspace() {
    if (!this.input) return false;
    const value = this._value();
    const { start, end } = this._selection();
    if (start === 0 && end === 0) return true;
    const from = start === end ? start - 1 : start;
    this.input.value = value.slice(0, from) + value.slice(end);
    this._setSelection(from);
    this._emitInput();
    return true;
  }

  clear() {
    if (!this.input) return false;
    this.input.value = '';
    this._setSelection(0);
    this._emitInput();
    return true;
  }

  moveCaret(delta) {
    if (!this.input) return false;
    const value = this._value();
    const { start } = this._selection();
    this._setSelection(clamp(start + delta, 0, value.length));
    return true;
  }

  negate() {
    if (!this.input) return false;
    const value = this._value();
    const { start, end } = this._selection();
    if (start !== end) {
      const selection = value.slice(start, end);
      const replacement = selection.startsWith('-') ? selection.slice(1) : `-${selection}`;
      this.input.value = value.slice(0, start) + replacement + value.slice(end);
      this._setSelection(start + replacement.length);
      this._emitInput();
      return true;
    }
    const before = value.slice(0, start);
    const match = /(^|[^\w.])(\d*\.?\d+(?:[eE][+-]?\d+)?)$/.exec(before);
    if (match) {
      const tokenStart = before.length - match[2].length;
      if (tokenStart > 0 && value[tokenStart - 1] === '-') {
        this.input.value = value.slice(0, tokenStart - 1) + value.slice(tokenStart);
        this._setSelection(start - 1);
      } else {
        this.input.value = value.slice(0, tokenStart) + '-' + value.slice(tokenStart);
        this._setSelection(start + 1);
      }
      this._emitInput();
      return true;
    }
    this.insertText('-', { caret: 1 });
    return true;
  }

  getValue() {
    return this._value();
  }

  command(name) {
    switch (name) {
      case 'entry.backspace': return this.backspace();
      case 'entry.clear': return this.clear();
      case 'entry.negate': return this.negate();
      case 'entry.moveLeft': return this.moveCaret(-1);
      case 'entry.moveRight': return this.moveCaret(1);
      default: return false;
    }
  }
}

// ---------------------------------------------------------------------------
// Controller (no DOM required)
// ---------------------------------------------------------------------------

export class KeypadController {
  constructor(options = {}) {
    this.options = { notation: 'latex', constantStyle: 'value', ...options };
    this.notation = this.options.notation === 'plain' ? 'plain' : 'latex';
    this.constantStyle = this.options.constantStyle === 'symbol' ? 'symbol' : 'value';
    this.state = options.state instanceof KeypadState ? options.state : new KeypadState(options);
    this.host = options.host || null;
    let target = options.target || null;
    if (target && typeof target === 'string') {
      target = typeof document !== 'undefined' ? document.querySelector(target) : null;
    }
    this.target = target || null;
    if (this.host) {
      this.defaultAdapter = null;
    } else if (this.target) {
      this.defaultAdapter = typeof this.target.insertText === 'function' ? this.target : new InputHostAdapter(this.target);
    } else {
      this.defaultAdapter = null;
    }
    this.dispatch = typeof options.dispatch === 'function' ? options.dispatch : null;
    this._announceListeners = new Set();
    if (typeof options.onAnnounce === 'function') this._announceListeners.add(options.onAnnounce);
    this._stateUnsubscribe = this.state.onChange(event => this._handleStateChange(event));
  }

  destroy() {
    if (this._stateUnsubscribe) {
      this._stateUnsubscribe();
      this._stateUnsubscribe = null;
    }
    this._announceListeners.clear();
  }

  onAnnounce(listener) {
    if (typeof listener !== 'function') return () => {};
    this._announceListeners.add(listener);
    return () => this._announceListeners.delete(listener);
  }

  _announce(message) {
    const text = String(message ?? '');
    if (!text) return;
    for (const listener of [...this._announceListeners]) {
      try {
        listener(text);
      } catch {
        /* announcement listeners are best-effort */
      }
    }
  }

  _handleStateChange({ state, changed, previous }) {
    const modeKeys = changed.filter(key => key !== 'memory' && key !== 'tab');
    if (modeKeys.length) {
      const message = this._describeModeChange(modeKeys, state);
      if (typeof this.options.onModeChange === 'function') this.options.onModeChange(state, modeKeys, previous);
      if (message) this._announce(message);
    }
    if (changed.includes('memory')) {
      const text = formatMemoryValue(state);
      if (typeof this.options.onMemoryChange === 'function') this.options.onMemoryChange(state.memory, state, text);
      this._announce(`Memory ${text}`);
    }
    if (changed.includes('tab')) {
      if (typeof this.options.onTabChange === 'function') this.options.onTabChange(state.tab);
      const tab = KEYPAD_TABS.find(item => item.id === state.tab);
      if (tab) this._announce(`${tab.label} keys`);
    }
  }

  _describeModeChange(changed, state) {
    const parts = [];
    for (const key of changed) {
      if (key === 'angle') parts.push(`Angle mode: ${angleInfo(state.angle).name}`);
      else if (key === 'exact') parts.push(`Answer mode: ${state.exact ? 'exact' : 'decimal'}`);
      else if (key === 'format') parts.push(`Number format: ${formatInfo(state.format).name}`);
      else if (key === 'precision') parts.push(`Precision: ${formatPrecision(state.precision)}`);
      else if (key === 'base') parts.push(`Number base: ${baseInfo(state.base).name}`);
      else if (key === 'complex') parts.push(`Complex numbers: ${state.complex ? 'on' : 'off'}`);
    }
    return parts.join('. ');
  }

  switchTab(tabId) {
    const tab = KEYPAD_TABS.find(item => item.id === tabId);
    if (!tab) return { ok: false, kind: 'tab', tab: tabId, reason: 'unknown-tab' };
    if (this.state.get('tab') !== tabId) this.state.setTab(tabId);
    return { ok: true, kind: 'tab', tab: tabId };
  }

  press(keyId, meta = {}) {
    const key = getAnyKey(keyId);
    if (!key) return { ok: false, kind: 'unknown', keyId, reason: 'unknown-key' };
    const action = key.action;
    if (action.type === 'insert') {
      const template = materializeInsert(key, this.notation, { constantStyle: this.constantStyle });
      if (!template) return { ok: false, kind: 'insert', keyId, reason: 'empty-template' };
      return this._insert(template.text, template.caret, key, meta);
    }
    if (action.type === 'command') return this._command(action.name, action.payload, key, meta);
    return { ok: false, kind: 'unknown', keyId, reason: 'unknown-action' };
  }

  _insert(text, caret, key, meta = {}) {
    const detail = {
      text,
      caret,
      key,
      keyId: key?.id ?? null,
      notation: this.notation,
      viaShortcut: !!meta.viaShortcut,
    };
    const finish = (handledBy, result) => {
      this._announce(`Inserted ${key?.ariaLabel || text}`);
      return {
        ok: true,
        kind: 'insert',
        keyId: key?.id ?? null,
        text,
        caret,
        handledBy,
        ...(result && typeof result === 'object' ? { result } : {}),
      };
    };
    const fail = (err, handledBy) => {
      const message = err && err.message ? err.message : String(err);
      this._announce(`Insertion failed: ${message}`);
      return {
        ok: false,
        kind: 'insert',
        keyId: key?.id ?? null,
        text,
        caret,
        handledBy,
        reason: 'host-error',
        error: message,
      };
    };
    if (typeof this.options.onInsert === 'function') {
      try {
        const result = this.options.onInsert(text, detail);
        if (result !== false) return finish('callback', result);
      } catch (err) {
        return fail(err, 'callback');
      }
    }
    if (this.host && typeof this.host.insertText === 'function') {
      try {
        const result = this.host.insertText(text, {
          caret,
          key,
          notation: this.notation,
          viaShortcut: detail.viaShortcut,
        });
        if (result !== false) return finish('host', result);
      } catch (err) {
        return fail(err, 'host');
      }
    }
    if (this.defaultAdapter && typeof this.defaultAdapter.insertText === 'function') {
      try {
        const result = this.defaultAdapter.insertText(text, { caret, key, notation: this.notation });
        if (result !== false) return finish('target', result);
      } catch (err) {
        return fail(err, 'target');
      }
    }
    if (this.dispatch) {
      if (this.dispatch('calculator-keypad:insert', detail)) return finish('event');
    }
    this._announce(`No entry is connected to receive ${key?.ariaLabel || 'input'}.`);
    return { ok: false, kind: 'insert', keyId: key?.id ?? null, text, caret, reason: 'no-target' };
  }

  _command(name, payload, key, meta = {}) {
    const detail = {
      command: name,
      payload,
      key,
      keyId: key?.id ?? null,
      viaShortcut: !!meta.viaShortcut,
    };
    const fail = (err, handledBy) => {
      const message = err && err.message ? err.message : String(err);
      this._announce(`${key?.ariaLabel || name} failed: ${message}`);
      return {
        ok: false,
        kind: 'command',
        keyId: key?.id ?? null,
        command: name,
        handledBy,
        reason: 'host-error',
        error: message,
      };
    };
    // A host that keeps the authoritative calculator state can claim mode and
    // memory commands first; the keypad state stays a synchronised view.
    if (this.options.externalCommands && (name.startsWith('mode.') || name.startsWith('memory.'))) {
      if (typeof this.options.onCommand === 'function') {
        try {
          const result = this.options.onCommand(name, payload, key, detail);
          if (result !== false) {
            return { ok: true, kind: 'command', keyId: key?.id ?? null, command: name, handledBy: 'callback', result };
          }
        } catch (err) {
          return fail(err, 'callback');
        }
      }
    }
    if (name.startsWith('mode.')) return this._modeCommand(name, payload, key);
    if (name.startsWith('memory.')) return this._memoryCommand(name, payload, key);
    if (typeof this.options.onCommand === 'function') {
      try {
        const result = this.options.onCommand(name, payload, key, detail);
        if (result !== false) {
          return { ok: true, kind: 'command', keyId: key?.id ?? null, command: name, handledBy: 'callback', result };
        }
      } catch (err) {
        return fail(err, 'callback');
      }
    }
    if (this.host && typeof this.host.command === 'function') {
      try {
        const result = this.host.command(name, payload, key, detail);
        if (result !== false) {
          return { ok: true, kind: 'command', keyId: key?.id ?? null, command: name, handledBy: 'host', result };
        }
      } catch (err) {
        return fail(err, 'host');
      }
    }
    if (this.defaultAdapter && typeof this.defaultAdapter.command === 'function') {
      try {
        const result = this.defaultAdapter.command(name, payload, key, detail);
        if (result !== false && result !== undefined && result !== null) {
          return { ok: true, kind: 'command', keyId: key?.id ?? null, command: name, handledBy: 'target', result };
        }
      } catch (err) {
        return fail(err, 'target');
      }
    }
    if (this.dispatch) {
      if (this.dispatch('calculator-keypad:command', detail)) {
        return { ok: true, kind: 'command', keyId: key?.id ?? null, command: name, handledBy: 'event' };
      }
    }
    const action = key?.action;
    if (action && action.fallback) {
      const template = materializeInsert({ type: 'insert', ...action.fallback }, this.notation);
      if (template) return this._insert(template.text, template.caret, key, { ...meta, fallbackFor: name });
    }
    this._announce(`${key?.ariaLabel || name} is not connected.`);
    return { ok: false, kind: 'command', keyId: key?.id ?? null, command: name, reason: 'unhandled-command' };
  }

  _modeCommand(name, payload, key) {
    const state = this.state;
    switch (name) {
      case 'mode.angle.cycle': state.cycleAngle(); break;
      case 'mode.angle.set': state.setAngle(payload?.value); break;
      case 'mode.exact.toggle': state.toggleExact(); break;
      case 'mode.exact.set': state.setExact(payload?.value); break;
      case 'mode.format.cycle': state.cycleFormat(); break;
      case 'mode.format.set': state.setFormat(payload?.value); break;
      case 'mode.precision.inc': state.incPrecision(); break;
      case 'mode.precision.dec': state.decPrecision(); break;
      case 'mode.precision.set': state.setPrecision(payload?.value); break;
      case 'mode.precision.cycle': state.cyclePrecision(); break;
      case 'mode.base.cycle': state.cycleBase(); break;
      case 'mode.base.set': state.setBase(payload?.value); break;
      case 'mode.complex.toggle': state.toggleComplex(); break;
      case 'mode.complex.set': state.setComplex(payload?.value); break;
      default:
        this._announce(`Unknown mode command: ${name}`);
        return { ok: false, kind: 'command', keyId: key?.id ?? null, command: name, reason: 'unknown-mode-command' };
    }
    return { ok: true, kind: 'command', keyId: key?.id ?? null, command: name, handledBy: 'internal' };
  }

  _memoryCommand(name, payload, key) {
    const state = this.state;
    switch (name) {
      case 'memory.clear':
        state.memoryClear();
        return { ok: true, kind: 'command', keyId: key?.id ?? null, command: name, handledBy: 'internal', memory: state.memoryRecall() };
      case 'memory.recall': {
        const text = formatMemoryValue(state.snapshot());
        const result = this._insert(text, text.length, key);
        return { ...result, command: name };
      }
      case 'memory.store':
      case 'memory.add':
      case 'memory.subtract': {
        const rawValue = this.getCurrentValue();
        if (isThenable(rawValue)) return Promise.resolve(rawValue).then(value => this._applyMemory(name, value, key));
        return this._applyMemory(name, rawValue, key);
      }
      default:
        return { ok: false, kind: 'command', keyId: key?.id ?? null, command: name, reason: 'unknown-memory-command' };
    }
  }

  _applyMemory(name, rawValue, key) {
    const value = parseNumericValue(rawValue);
    if (value == null) {
      this._announce('No numeric value is available for the memory register.');
      return { ok: false, kind: 'command', keyId: key?.id ?? null, command: name, reason: 'no-value' };
    }
    const state = this.state;
    if (name === 'memory.store') state.memoryStore(value);
    else if (name === 'memory.add') state.memoryAdd(value);
    else state.memorySubtract(value);
    return {
      ok: true,
      kind: 'command',
      keyId: key?.id ?? null,
      command: name,
      handledBy: 'internal',
      memory: state.memoryRecall(),
    };
  }

  getCurrentValue() {
    try {
      if (typeof this.options.getValue === 'function') {
        const value = this.options.getValue();
        if (value !== undefined) return value;
      }
      if (this.host && typeof this.host.getValue === 'function') {
        const value = this.host.getValue();
        if (value !== undefined) return value;
      }
      if (this.defaultAdapter && typeof this.defaultAdapter.getValue === 'function') {
        return this.defaultAdapter.getValue();
      }
    } catch {
      return null;
    }
    return null;
  }

  /**
   * Handle a KeyboardEvent against the active tab, the mode bar and tab
   * shortcuts. `ctx.editable` is true when focus is inside a text field (plain
   * characters are left to the field, chords and Enter still work);
   * `ctx.interactive` is true when focus is on a button or link (native
   * activation wins, only modifier chords are handled).
   */
  handleShortcut(event, ctx = {}) {
    if (!event || event.defaultPrevented || event.isComposing || event.repeat) return null;
    const editable = !!ctx.editable;
    const interactive = !!ctx.interactive;
    const hasModifier = !!(event.altKey || event.ctrlKey || event.metaKey);

    const tab = KEYPAD_TABS.find(item => matchShortcut(event, item.shortcut));
    if (tab) {
      if (!hasModifier) return null;
      this.switchTab(tab.id);
      return { ok: true, kind: 'tab', tab: tab.id };
    }

    let key = MODE_BAR_ITEMS.find(item => matchShortcut(event, item.shortcut)) || null;
    if (!key) {
      const activeTab = this.state.get('tab');
      key = keysForTab(activeTab).find(item => matchShortcut(event, item.shortcut)) || null;
      if (!key) {
        const matches = KEY_DEFINITIONS.filter(item => matchShortcut(event, item.shortcut));
        if (matches.length === 1) key = matches[0];
        else if (matches.length > 1) return null;
      }
    }
    if (!key) return null;
    if (interactive) {
      if (!hasModifier) return null;
    } else if (editable) {
      if (!hasModifier && !matchShortcut(event, 'Enter')) return null;
    }
    return this.press(key.id, { viaShortcut: true });
  }
}

// ---------------------------------------------------------------------------
// HTML rendering
// ---------------------------------------------------------------------------

function renderModeBarButton(item, snapshot) {
  const value = modeBarValueText(item.id, snapshot);
  const aria = modeBarAriaLabel(item.id, snapshot);
  const title = modeBarTitle(item.id, snapshot);
  return `<button type="button" class="ckp-mode-btn" data-mode-key="${escapeHtml(item.id)}" data-key="${escapeHtml(item.id)}" data-command="${escapeHtml(item.command)}" data-shortcut="${escapeHtml(item.shortcut)}" aria-keyshortcuts="${escapeHtml(item.shortcut)}" aria-label="${escapeHtml(aria)}" title="${escapeHtml(title)}">`
    + `<span class="ckp-mode-label">${escapeHtml(item.label)}</span>`
    + `<span class="ckp-mode-value" data-mode-value>${escapeHtml(value)}</span>`
    + `<kbd class="ckp-mode-kbd" aria-hidden="true">${escapeHtml(item.shortcut)}</kbd>`
    + `</button>`;
}

function renderTabButton(tab, active, prefix) {
  return `<button type="button" class="ckp-tab" role="tab" id="${escapeHtml(prefix)}-tab-${escapeHtml(tab.id)}" data-tab="${escapeHtml(tab.id)}" aria-controls="${escapeHtml(prefix)}-panel-${escapeHtml(tab.id)}" aria-selected="${active ? 'true' : 'false'}" tabindex="${active ? '0' : '-1'}" data-shortcut="${escapeHtml(tab.shortcut)}" aria-keyshortcuts="${escapeHtml(tab.shortcut)}" title="${escapeHtml(`${tab.label} — ${tab.description} (${tab.shortcut})`)}">`
    + `${escapeHtml(tab.label)}<kbd class="ckp-tab-kbd" aria-hidden="true">${escapeHtml(tab.shortcut)}</kbd>`
    + `</button>`;
}

function renderKeyButton(keyDef, snapshot) {
  const pressed = getPressedState(keyDef, snapshot);
  const attrs = [
    'type="button"',
    'class="ckp-key"',
    `data-key="${escapeHtml(keyDef.id)}"`,
    `data-shortcut="${escapeHtml(keyDef.shortcut)}"`,
    `aria-keyshortcuts="${escapeHtml(keyDef.shortcut)}"`,
    `aria-label="${escapeHtml(keyDef.ariaLabel)}"`,
    `title="${escapeHtml(keyDef.title)}"`,
  ];
  if (keyDef.tone) attrs.push(`data-tone="${escapeHtml(keyDef.tone)}"`);
  if (keyDef.math) attrs.push('data-math="true"');
  if (keyDef.wide) attrs.push(`style="grid-column: span ${clamp(Number(keyDef.wide) || 1, 1, 5)}"`);
  if (pressed !== undefined) attrs.push(`aria-pressed="${pressed ? 'true' : 'false'}"`);
  const shortcutBadge = keyDef.shortcut.length > 1
    ? `<kbd class="ckp-key-kbd" aria-hidden="true">${escapeHtml(keyDef.shortcut)}</kbd>`
    : '';
  return `<button ${attrs.join(' ')}><span class="ckp-key-label">${escapeHtml(keyDef.label)}</span>${shortcutBadge}</button>`;
}

function renderTabPanel(tab, snapshot, prefix) {
  const groups = groupKeysForTab(tab.id);
  const showTitles = groups.length > 1;
  const active = snapshot.tab === tab.id;
  let html = `<div class="ckp-panel" role="tabpanel" id="${escapeHtml(prefix)}-panel-${escapeHtml(tab.id)}" aria-labelledby="${escapeHtml(prefix)}-tab-${escapeHtml(tab.id)}" data-tab-panel="${escapeHtml(tab.id)}"${active ? '' : ' hidden'}>`;
  if (tab.id === 'memory') {
    html += `<div class="ckp-readout ckp-memory-readout" data-readout="memory">Memory: <strong>${escapeHtml(formatMemoryValue(snapshot))}</strong></div>`;
  }
  groups.forEach((group, index) => {
    const groupId = `${prefix}-group-${tab.id}-${index}`;
    const labelAttr = showTitles
      ? ` aria-labelledby="${escapeHtml(groupId)}"`
      : ` aria-label="${escapeHtml(`${tab.label} keys`)}"`;
    html += `<div class="ckp-group" role="group"${labelAttr}>`;
    if (showTitles) html += `<div class="ckp-group-title" id="${escapeHtml(groupId)}">${escapeHtml(group.group)}</div>`;
    if (tab.id === 'modes' && group.group === 'Precision') {
      html += `<div class="ckp-readout" data-readout="precision">Precision: <strong>${escapeHtml(formatPrecision(snapshot.precision))}</strong></div>`;
    }
    const columns = clamp(Number(tab.columns) || 5, 1, 8);
    html += `<div class="ckp-grid" style="--ckp-cols:${columns}">${group.keys.map(item => renderKeyButton(item, snapshot)).join('')}</div>`;
    html += '</div>';
  });
  html += '</div>';
  return html;
}

/**
 * Render the complete keypad markup for a state snapshot. The controller
 * calls this once and then patches values in place so keyboard focus is kept.
 */
export function renderKeypadHTML(snapshot = {}, options = {}) {
  const state = { ...DEFAULT_KEYPAD_STATE, ...sanitizeState(snapshot) };
  const prefix = options.idPrefix || 'ckp';
  const modeBar = MODE_BAR_ITEMS.map(item => renderModeBarButton(item, state)).join('');
  const tabs = KEYPAD_TABS.map(tab => renderTabButton(tab, tab.id === state.tab, prefix)).join('');
  const panels = KEYPAD_TABS.map(tab => renderTabPanel(tab, state, prefix)).join('');
  return `<div class="ckp-modebar" role="toolbar" aria-label="Calculator modes">${modeBar}</div>`
    + `<div class="ckp-tabs" role="tablist" aria-label="Keypad sections">${tabs}</div>`
    + `<div class="ckp-panels">${panels}</div>`
    + `<div class="ckp-announcer" role="status" aria-live="polite" aria-atomic="true"></div>`;
}

// ---------------------------------------------------------------------------
// DOM wrapper
// ---------------------------------------------------------------------------

function isEditableElement(el) {
  if (!el || typeof el !== 'object') return false;
  const tag = String(el.tagName || '').toUpperCase();
  if (tag === 'TEXTAREA') return true;
  if (tag === 'INPUT') {
    const type = String(el.type || 'text').toLowerCase();
    return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range', 'color', 'file', 'image'].includes(type);
  }
  return el.isContentEditable === true;
}

function isInteractiveElement(el) {
  if (!el || typeof el !== 'object') return false;
  const tag = String(el.tagName || '').toUpperCase();
  if (['BUTTON', 'A', 'SELECT', 'OPTION', 'SUMMARY'].includes(tag)) return true;
  const role = typeof el.getAttribute === 'function' ? el.getAttribute('role') : null;
  return role === 'tab' || role === 'button';
}

function scopeIsShowing(el) {
  if (!el || typeof el !== 'object') return false;
  if (el.hidden) return false;
  if (typeof el.getAttribute === 'function' && el.getAttribute('aria-hidden') === 'true') return false;
  if (typeof el.closest === 'function') {
    if (el.closest('[hidden]')) return false;
    const panel = el.closest('.panel-content');
    if (panel && panel.classList && typeof panel.classList.contains === 'function' && !panel.classList.contains('active')) return false;
  }
  return true;
}

export class CalculatorKeypad {
  constructor(mount, options = {}) {
    const root = typeof mount === 'string'
      ? (typeof document !== 'undefined' ? document.querySelector(mount) : null)
      : mount;
    if (!root) throw new Error('CalculatorKeypad: mount element not found');
    this.mount = root;
    this.options = {
      notation: 'latex',
      constantStyle: 'value',
      enableShortcuts: true,
      preserveFocus: true,
      shortcutScope: 'auto',
      ...options,
    };
    const targetSpec = this.options.target || this.mount.dataset?.keypadTarget || null;
    let target = targetSpec;
    if (typeof targetSpec === 'string' && typeof document !== 'undefined') target = document.querySelector(targetSpec);
    this.target = target || null;
    this._ownsController = !(this.options.controller instanceof KeypadController);
    this.controller = this.options.controller instanceof KeypadController
      ? this.options.controller
      : new KeypadController({
        ...this.options,
        target: this.target,
        dispatch: (name, detail) => this._dispatch(name, detail),
      });

    this._onClick = this._onClick.bind(this);
    this._onMouseDown = this._onMouseDown.bind(this);
    this._onKeyDown = this._onKeyDown.bind(this);
    this._onDocKeyDown = this._onDocKeyDown.bind(this);
    this._announceToggle = false;

    this.mount.classList?.add('ckp');
    this.mount.setAttribute('data-calculator-keypad', '');
    this._addedRole = !this.mount.hasAttribute('role');
    this._addedLabel = !this.mount.hasAttribute('aria-label');
    if (this._addedRole) this.mount.setAttribute('role', 'group');
    if (this._addedLabel) this.mount.setAttribute('aria-label', 'Scientific keypad');
    this.render();
    this.mount.addEventListener('click', this._onClick);
    this.mount.addEventListener('mousedown', this._onMouseDown);
    this.mount.addEventListener('keydown', this._onKeyDown);
    if (this.options.enableShortcuts && typeof document !== 'undefined') {
      document.addEventListener('keydown', this._onDocKeyDown);
    }
    this._unsubscribeState = this.controller.state.onChange(() => this._syncUI());
    this._unsubscribeAnnounce = this.controller.onAnnounce(message => this._announce(message));
  }

  render() {
    this.mount.innerHTML = renderKeypadHTML(this.controller.state.snapshot(), this.options);
    this._els = {
      announcer: this.mount.querySelector('.ckp-announcer'),
    };
    this._syncUI();
  }

  _dispatch(name, detail) {
    let event;
    try {
      event = new CustomEvent(name, { detail, bubbles: true, cancelable: true });
    } catch {
      return false;
    }
    this.mount.dispatchEvent(event);
    return event.defaultPrevented;
  }

  _onClick(event) {
    const target = event.target;
    if (!target || typeof target.closest !== 'function') return;
    const tabButton = target.closest('[data-tab]');
    if (tabButton && this.mount.contains(tabButton)) {
      this._activateTab(tabButton.dataset.tab, false);
      return;
    }
    const keyButton = target.closest('[data-key]');
    if (keyButton && this.mount.contains(keyButton)) {
      this.controller.press(keyButton.dataset.key);
    }
  }

  _onMouseDown(event) {
    if (this.options.preserveFocus === false) return;
    const target = event.target;
    if (!target || typeof target.closest !== 'function') return;
    if (target.closest('button')) event.preventDefault();
  }

  _onKeyDown(event) {
    const target = event.target;
    if (!target || typeof target.closest !== 'function') return;

    // Grid navigation inside a key group: arrows move focus between keys.
    const keyButton = target.closest('.ckp-key');
    if (keyButton) {
      const group = keyButton.closest('.ckp-group') || keyButton.closest('[data-tab-panel]');
      const panel = keyButton.closest('[data-tab-panel]');
      const keys = group ? [...group.querySelectorAll('.ckp-key')] : [];
      const index = keys.indexOf(keyButton);
      if (index !== -1) {
        const tabDef = panel ? KEYPAD_TABS.find(tab => tab.id === panel.dataset.tabPanel) : null;
        const columns = clamp(Number(tabDef?.columns) || 5, 1, 8);
        let nextIndex = null;
        if (event.key === 'ArrowRight') nextIndex = index + 1 < keys.length ? index + 1 : index;
        else if (event.key === 'ArrowLeft') nextIndex = index > 0 ? index - 1 : index;
        else if (event.key === 'ArrowDown') nextIndex = index + columns < keys.length ? index + columns : index;
        else if (event.key === 'ArrowUp') nextIndex = index - columns >= 0 ? index - columns : index;
        else if (event.key === 'Home') nextIndex = 0;
        else if (event.key === 'End') nextIndex = keys.length - 1;
        if (nextIndex != null) {
          event.preventDefault();
          const nextKey = keys[nextIndex];
          if (nextKey && nextKey !== keyButton && typeof nextKey.focus === 'function') nextKey.focus();
          return;
        }
      }
    }

    const tabButton = target.closest('[role="tab"]');
    if (!tabButton) return;
    const tabs = [...this.mount.querySelectorAll('[role="tab"]')];
    const index = tabs.indexOf(tabButton);
    if (index === -1) return;
    let nextIndex = null;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length;
    else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = tabs.length - 1;
    if (nextIndex == null) return;
    event.preventDefault();
    const next = tabs[nextIndex];
    this._activateTab(next.dataset.tab, true);
  }

  _shortcutScopeAllows() {
    if (this.options.shortcutScope === 'document') return true;
    const active = typeof document !== 'undefined' ? document.activeElement : null;
    const scope = this.options.shortcutScope;
    if (scope && typeof scope === 'object') {
      if (active && (scope === active || (typeof scope.contains === 'function' && scope.contains(active)))) return true;
      // When focus rests on the page background, shortcuts belong to the
      // scope only while it is showing (its workspace panel is active).
      if (!active || active === document.body || active === document.documentElement) return scopeIsShowing(scope);
      return false;
    }
    if (scope === 'keypad') {
      return !active || active === document.body || this.mount.contains(active);
    }
    if (!active || active === document.body || active === document.documentElement) return true;
    if (this.mount.contains(active)) return true;
    if (this.target && (this.target === active || (typeof this.target.contains === 'function' && this.target.contains(active)))) return true;
    return false;
  }

  _onDocKeyDown(event) {
    if (!this.options.enableShortcuts) return;
    if (!this._shortcutScopeAllows()) return;
    const target = event.target;
    const editable = isEditableElement(target);
    const interactive = !editable && isInteractiveElement(target);
    const result = this.controller.handleShortcut(event, { editable, interactive });
    if (result) event.preventDefault();
  }

  _activateTab(tabId, focus) {
    this.controller.switchTab(tabId);
    this._syncUI();
    if (focus) {
      const tabs = [...this.mount.querySelectorAll('[role="tab"]')];
      const next = tabs.find(tab => tab.dataset.tab === tabId);
      if (next && typeof next.focus === 'function') next.focus();
    }
  }

  _syncUI() {
    const snapshot = this.controller.state.snapshot();
    for (const button of this.mount.querySelectorAll('[data-mode-key]')) {
      const id = button.dataset.modeKey;
      const item = getModeBarItem(id);
      if (!item) continue;
      const valueEl = button.querySelector('[data-mode-value]');
      if (valueEl) valueEl.textContent = modeBarValueText(id, snapshot);
      button.setAttribute('aria-label', modeBarAriaLabel(id, snapshot));
      button.setAttribute('title', modeBarTitle(id, snapshot));
    }
    for (const tab of this.mount.querySelectorAll('[role="tab"]')) {
      const active = tab.dataset.tab === snapshot.tab;
      tab.setAttribute('aria-selected', active ? 'true' : 'false');
      tab.tabIndex = active ? 0 : -1;
    }
    for (const panel of this.mount.querySelectorAll('[data-tab-panel]')) {
      if (panel.dataset.tabPanel === snapshot.tab) panel.removeAttribute('hidden');
      else panel.setAttribute('hidden', '');
    }
    for (const button of this.mount.querySelectorAll('.ckp-key[data-key]')) {
      const keyDef = getKey(button.dataset.key);
      if (!keyDef) continue;
      const pressed = getPressedState(keyDef, snapshot);
      if (pressed !== undefined) button.setAttribute('aria-pressed', pressed ? 'true' : 'false');
    }
    const precisionReadout = this.mount.querySelector('[data-readout="precision"]');
    if (precisionReadout) precisionReadout.innerHTML = `Precision: <strong>${escapeHtml(formatPrecision(snapshot.precision))}</strong>`;
    const memoryReadout = this.mount.querySelector('[data-readout="memory"]');
    if (memoryReadout) memoryReadout.innerHTML = `Memory: <strong>${escapeHtml(formatMemoryValue(snapshot))}</strong>`;
  }

  _announce(message) {
    if (!this._els || !this._els.announcer) return;
    const text = String(message ?? '');
    if (!text) return;
    this._announceToggle = !this._announceToggle;
    this._els.announcer.textContent = this._announceToggle ? text : `${text}\u200b`;
  }

  press(keyId) {
    return this.controller.press(keyId);
  }

  setTab(tabId) {
    return this.controller.switchTab(tabId);
  }

  getState() {
    return this.controller.state.snapshot();
  }

  setState(patch) {
    return this.controller.state.set(patch);
  }

  focus() {
    const activeTab = this.mount.querySelector('[role="tab"][aria-selected="true"]');
    const firstKey = activeTab && this.mount.querySelector(`[data-tab-panel="${activeTab.dataset.tab}"] .ckp-key`);
    const target = firstKey || this.mount.querySelector('.ckp-key');
    if (target && typeof target.focus === 'function') target.focus();
  }

  destroy() {
    this.mount.removeEventListener('click', this._onClick);
    this.mount.removeEventListener('mousedown', this._onMouseDown);
    this.mount.removeEventListener('keydown', this._onKeyDown);
    if (typeof document !== 'undefined') document.removeEventListener('keydown', this._onDocKeyDown);
    if (this._unsubscribeState) this._unsubscribeState();
    if (this._unsubscribeAnnounce) this._unsubscribeAnnounce();
    if (this._ownsController) this.controller.destroy();
    this.mount.innerHTML = '';
    this.mount.classList?.remove('ckp');
    this.mount.removeAttribute('data-calculator-keypad');
    if (this._addedRole) this.mount.removeAttribute('role');
    if (this._addedLabel) this.mount.removeAttribute('aria-label');
  }
}

export function createKeypad(mount, options = {}) {
  return new CalculatorKeypad(mount, options);
}

export default { CalculatorKeypad, KeypadController, KeypadState, InputHostAdapter, createKeypad };
