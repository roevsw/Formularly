/**
 * Calculator mode state.
 *
 * The calculator's behaviour is driven by a small, serializable set of modes:
 * angle unit, exact/decimal result policy, display precision, number format,
 * complex-number handling, number base and bit width. This module owns the
 * schema, validation, cycling, persistence and an observable store. It has no
 * DOM dependencies, so the same state can drive the keypad, the status bar and
 * the evaluator.
 *
 * Every mode state is a frozen plain object with a fixed key order
 * (`MODE_IDS`). Updates are immutable: `setMode`, `cycleMode` and
 * `toggleMode` return a new state and never modify the input.
 */

import { browserLocalStorage } from '../web-storage.js';

export const MODE_STATE_VERSION = 1;
export const MODE_STORAGE_KEY = 'eqe.calculator.modes';

export class ModeError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'ModeError';
    this.code = code;
    Object.assign(this, details);
  }
}

// ---------------------------------------------------------------------------
// Angle units
// ---------------------------------------------------------------------------

export const ANGLE_UNITS = Object.freeze({
  deg: Object.freeze({
    id: 'deg', label: 'Degrees', short: 'DEG', plural: 'degrees',
    radiansPerUnit: Math.PI / 180,
  }),
  rad: Object.freeze({
    id: 'rad', label: 'Radians', short: 'RAD', plural: 'radians',
    radiansPerUnit: 1,
  }),
  grad: Object.freeze({
    id: 'grad', label: 'Gradians', short: 'GRAD', plural: 'gradians',
    radiansPerUnit: Math.PI / 200,
  }),
});

export function getAngleUnit(id) {
  const unit = ANGLE_UNITS[id];
  if (!unit) {
    throw new ModeError('INVALID_ANGLE_UNIT', `Unknown angle unit: ${String(id)}`, { id });
  }
  return unit;
}

/** Convert an angle in the given unit to radians. */
export function angleToRadians(value, unit = 'rad') {
  return Number(value) * getAngleUnit(unit).radiansPerUnit;
}

/** Convert radians to the given angle unit. */
export function radiansToAngle(value, unit = 'rad') {
  return Number(value) / getAngleUnit(unit).radiansPerUnit;
}

// ---------------------------------------------------------------------------
// Mode definitions
// ---------------------------------------------------------------------------

const MODE_DEFINITIONS_RAW = [
  {
    id: 'angleUnit',
    label: 'Angle unit',
    description: 'Unit used by trigonometric functions and by inverse trigonometric results.',
    type: 'enum',
    defaultValue: 'deg',
    options: [
      { value: 'deg', label: 'Degrees', short: 'DEG', adjective: 'degrees' },
      { value: 'rad', label: 'Radians', short: 'RAD', adjective: 'radians' },
      { value: 'grad', label: 'Gradians', short: 'GRAD', adjective: 'gradians' },
    ],
  },
  {
    id: 'resultMode',
    label: 'Result mode',
    description: 'Prefer exact rational or radical results, or show decimal values.',
    type: 'enum',
    defaultValue: 'exact',
    options: [
      { value: 'exact', label: 'Exact', short: 'EXACT', adjective: 'exact results' },
      { value: 'decimal', label: 'Decimal', short: 'DECIMAL', adjective: 'decimal results' },
    ],
  },
  {
    id: 'precision',
    label: 'Precision',
    description: 'Significant digits shown for decimal results.',
    type: 'integer',
    defaultValue: 12,
    min: 1,
    max: 15,
    cycleValues: [6, 8, 10, 12, 15],
    formatShort: value => `${value} DIG`,
    formatLabel: value => `${value} significant digits`,
    formatAdjective: value => `${value} significant digits`,
  },
  {
    id: 'numberFormat',
    label: 'Number format',
    description: 'How large and small decimal results are written.',
    type: 'enum',
    defaultValue: 'normal',
    options: [
      { value: 'normal', label: 'Normal', short: 'NORMAL', adjective: 'normal notation' },
      { value: 'scientific', label: 'Scientific', short: 'SCI', adjective: 'scientific notation' },
      { value: 'engineering', label: 'Engineering', short: 'ENG', adjective: 'engineering notation' },
    ],
  },
  {
    id: 'complexMode',
    label: 'Complex numbers',
    description: 'Allow complex results, including the imaginary unit and roots of negative numbers.',
    type: 'boolean',
    defaultValue: false,
    trueLabel: 'Complex',
    falseLabel: 'Real',
    trueShort: 'COMPLEX',
    falseShort: 'REAL',
    trueAdjective: 'complex numbers allowed',
    falseAdjective: 'real numbers only',
  },
  {
    id: 'complexFormat',
    label: 'Complex format',
    description: 'Display form used for complex results.',
    type: 'enum',
    defaultValue: 'rectangular',
    options: [
      { value: 'rectangular', label: 'Rectangular', short: 'RECT', adjective: 'rectangular form (a+bi)' },
      { value: 'polar', label: 'Polar', short: 'POLAR', adjective: 'polar form (r∠θ)' },
    ],
  },
  {
    id: 'baseMode',
    label: 'Number base',
    description: 'Radix used for input and output of integer values.',
    type: 'enum',
    defaultValue: 'dec',
    options: [
      { value: 'dec', label: 'Decimal', short: 'DEC', adjective: 'decimal', radix: 10, prefix: '' },
      { value: 'bin', label: 'Binary', short: 'BIN', adjective: 'binary', radix: 2, prefix: '0b' },
      { value: 'oct', label: 'Octal', short: 'OCT', adjective: 'octal', radix: 8, prefix: '0o' },
      { value: 'hex', label: 'Hexadecimal', short: 'HEX', adjective: 'hexadecimal', radix: 16, prefix: '0x' },
    ],
  },
  {
    id: 'wordSize',
    label: 'Word size',
    description: 'Bit width used for bitwise operations and two\'s-complement display.',
    type: 'enum',
    defaultValue: 32,
    options: [
      { value: 8, label: '8-bit word', short: '8-BIT', adjective: '8-bit words' },
      { value: 16, label: '16-bit word', short: '16-BIT', adjective: '16-bit words' },
      { value: 32, label: '32-bit word', short: '32-BIT', adjective: '32-bit words' },
      { value: 64, label: '64-bit word', short: '64-BIT', adjective: '64-bit words' },
    ],
  },
];

function deepFreeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(value[key]);
  }
  return value;
}

export const MODE_DEFINITIONS = deepFreeze(MODE_DEFINITIONS_RAW);
export const MODE_IDS = Object.freeze(MODE_DEFINITIONS.map(def => def.id));
export const MODE_DEFINITION_BY_ID = Object.freeze(
  Object.fromEntries(MODE_DEFINITIONS.map(def => [def.id, def])),
);

export function getModeDefinition(id) {
  const def = MODE_DEFINITION_BY_ID[id];
  if (!def) {
    throw new ModeError('UNKNOWN_MODE', `Unknown calculator mode: ${String(id)}`, { id });
  }
  return def;
}

export function isModeId(id) {
  return Object.prototype.hasOwnProperty.call(MODE_DEFINITION_BY_ID, id);
}

// ---------------------------------------------------------------------------
// Values and labels
// ---------------------------------------------------------------------------

function optionFor(def, value) {
  return def.options.find(opt => opt.value === value);
}

/**
 * Validate and coerce a single mode value.
 * Enums accept their canonical value or short label, case-insensitively.
 */
export function coerceModeValue(id, value) {
  const def = getModeDefinition(id);
  if (def.type === 'enum') {
    let match = optionFor(def, value);
    if (match) return match.value;
    if (typeof value === 'string' || typeof value === 'number') {
      const text = String(value).trim().toLowerCase();
      match = def.options.find(opt => String(opt.value).toLowerCase() === text || opt.short.toLowerCase() === text);
      if (match) return match.value;
    }
    const allowed = def.options.map(opt => String(opt.value)).join(', ');
    throw new ModeError('INVALID_MODE_VALUE', `Invalid value for ${def.label}: ${JSON.stringify(value)}. Expected one of: ${allowed}.`, { id, value });
  }
  if (def.type === 'boolean') {
    if (typeof value === 'boolean') return value;
    if (value === 1 || value === 0) return value === 1;
    if (typeof value === 'string') {
      const text = value.trim().toLowerCase();
      if (['true', '1', 'on', 'yes'].includes(text)) return true;
      if (['false', '0', 'off', 'no'].includes(text)) return false;
    }
    throw new ModeError('INVALID_MODE_VALUE', `Invalid value for ${def.label}: ${JSON.stringify(value)}. Expected true or false.`, { id, value });
  }
  if (def.type === 'integer') {
    let num = value;
    if (typeof num === 'string' && num.trim() !== '') num = Number(num);
    if (typeof num !== 'number' || !Number.isFinite(num) || !Number.isInteger(num)) {
      throw new ModeError('INVALID_MODE_VALUE', `Invalid value for ${def.label}: ${JSON.stringify(value)}. Expected a whole number.`, { id, value });
    }
    if (num < def.min || num > def.max) {
      throw new ModeError('INVALID_MODE_VALUE', `Invalid value for ${def.label}: ${num}. Expected ${def.min} to ${def.max}.`, { id, value });
    }
    return num;
  }
  throw new ModeError('UNKNOWN_MODE_TYPE', `Mode ${id} has unsupported type ${def.type}.`, { id });
}

export function modeOption(id, value) {
  const def = getModeDefinition(id);
  const normalized = coerceModeValue(id, value);
  if (def.type === 'enum') return optionFor(def, normalized);
  return null;
}

export function modeShortLabel(id, value) {
  const def = getModeDefinition(id);
  const normalized = coerceModeValue(id, value);
  if (def.type === 'enum') return optionFor(def, normalized).short;
  if (def.type === 'boolean') return normalized ? def.trueShort : def.falseShort;
  return def.formatShort ? def.formatShort(normalized) : String(normalized);
}

export function modeValueLabel(id, value) {
  const def = getModeDefinition(id);
  const normalized = coerceModeValue(id, value);
  if (def.type === 'enum') return optionFor(def, normalized).label;
  if (def.type === 'boolean') return normalized ? def.trueLabel : def.falseLabel;
  return def.formatLabel ? def.formatLabel(normalized) : String(normalized);
}

export function modeAdjective(id, value) {
  const def = getModeDefinition(id);
  const normalized = coerceModeValue(id, value);
  if (def.type === 'enum') {
    const opt = optionFor(def, normalized);
    return opt.adjective || opt.label.toLowerCase();
  }
  if (def.type === 'boolean') return normalized ? def.trueAdjective : def.falseAdjective;
  return def.formatAdjective ? def.formatAdjective(normalized) : `${normalized}`;
}

/** Return the value that follows `value` when a mode key cycles. */
export function nextModeValue(id, value, direction = 1) {
  const def = getModeDefinition(id);
  const current = coerceModeValue(id, value);
  const step = direction < 0 ? -1 : 1;
  if (def.type === 'boolean') return !current;
  if (def.type === 'enum') {
    const values = def.options.map(opt => opt.value);
    const index = values.indexOf(current);
    return values[(index + step + values.length) % values.length];
  }
  const cycle = def.cycleValues && def.cycleValues.length ? def.cycleValues : null;
  if (cycle) {
    const index = cycle.indexOf(current);
    if (index >= 0) return cycle[(index + step + cycle.length) % cycle.length];
    if (step > 0) return cycle.find(v => v > current) ?? cycle[0];
    return [...cycle].reverse().find(v => v < current) ?? cycle[cycle.length - 1];
  }
  let next = current + step;
  if (next > def.max) next = def.min;
  if (next < def.min) next = def.max;
  return next;
}

export function modeActionLabel(id, value) {
  const def = getModeDefinition(id);
  const current = coerceModeValue(id, value);
  const next = nextModeValue(id, current, 1);
  return `${def.label}: ${modeAdjective(id, current)}. Activate for ${modeAdjective(id, next)}.`;
}

// ---------------------------------------------------------------------------
// State operations
// ---------------------------------------------------------------------------

export function createModeState(initial = null) {
  return normalizeModes(initial);
}

/** Coerce an arbitrary object into a complete, valid, frozen mode state. */
export function normalizeModes(raw) {
  const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  const out = {};
  for (const def of MODE_DEFINITIONS) {
    const candidate = source[def.id];
    if (candidate === undefined || candidate === null) {
      out[def.id] = def.defaultValue;
      continue;
    }
    try {
      out[def.id] = coerceModeValue(def.id, candidate);
    } catch {
      out[def.id] = def.defaultValue;
    }
  }
  return Object.freeze(out);
}

export function modesEqual(a, b) {
  for (const id of MODE_IDS) {
    if (a?.[id] !== b?.[id]) return false;
  }
  return true;
}

export function validateModeState(state) {
  const errors = [];
  if (!state || typeof state !== 'object' || Array.isArray(state)) {
    return { ok: false, errors: [{ id: null, message: 'Mode state must be an object.' }] };
  }
  for (const def of MODE_DEFINITIONS) {
    if (!(def.id in state)) {
      errors.push({ id: def.id, message: `Missing mode value for ${def.label}.` });
      continue;
    }
    try {
      coerceModeValue(def.id, state[def.id]);
    } catch (err) {
      errors.push({ id: def.id, message: err.message });
    }
  }
  for (const key of Object.keys(state)) {
    if (!isModeId(key)) errors.push({ id: key, message: `Unknown calculator mode: ${key}.` });
  }
  return { ok: errors.length === 0, errors };
}

/** Return a new state with one mode set; returns the same frozen state when unchanged. */
export function setMode(state, id, value) {
  getModeDefinition(id);
  const current = normalizeModes(state);
  const next = coerceModeValue(id, value);
  if (current[id] === next) return Object.isFrozen(state) ? state : current;
  return Object.freeze({ ...current, [id]: next });
}

export function cycleMode(state, id, options = {}) {
  const direction = options && options.direction < 0 ? -1 : 1;
  const current = normalizeModes(state);
  const next = nextModeValue(id, current[id], direction);
  return next === current[id] ? current : Object.freeze({ ...current, [id]: next });
}

export function toggleMode(state, id) {
  const def = getModeDefinition(id);
  if (def.type !== 'boolean') {
    throw new ModeError('INVALID_MODE_TYPE', `Mode ${def.label} is not a toggle.`, { id });
  }
  const current = normalizeModes(state);
  return Object.freeze({ ...current, [id]: !current[id] });
}

export function resetModes() {
  return normalizeModes(null);
}

/** Compact status-bar text, for example `DEG · EXACT · 12 DIG · NORMAL · REAL · RECT · DEC · 32-BIT`. */
export function modeSummary(state) {
  const normalized = normalizeModes(state);
  return MODE_IDS.map(id => modeShortLabel(id, normalized[id])).join(' · ');
}

// ---------------------------------------------------------------------------
// Serialization and persistence
// ---------------------------------------------------------------------------

export function serializeModes(state) {
  const normalized = normalizeModes(state);
  const payload = { version: MODE_STATE_VERSION };
  for (const id of MODE_IDS) payload[id] = normalized[id];
  return JSON.stringify(payload);
}

export function parseModes(input) {
  if (input === null || input === undefined || input === '') return resetModes();
  let raw = input;
  if (typeof input === 'string') {
    try {
      raw = JSON.parse(input);
    } catch (err) {
      throw new ModeError('INVALID_SERIALIZED_STATE', `Calculator mode state is not valid JSON: ${err.message}`);
    }
  }
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new ModeError('INVALID_SERIALIZED_STATE', 'Calculator mode state must be a JSON object.');
  }
  return normalizeModes(raw);
}

function defaultStorage() {
  return browserLocalStorage();
}

export function saveModes(state, storage = defaultStorage(), key = MODE_STORAGE_KEY) {
  if (!storage || typeof storage.setItem !== 'function') return false;
  try {
    storage.setItem(key, serializeModes(state));
    return true;
  } catch {
    return false;
  }
}

export function loadModes(storage = defaultStorage(), key = MODE_STORAGE_KEY) {
  if (!storage || typeof storage.getItem !== 'function') return resetModes();
  try {
    const raw = storage.getItem(key);
    return raw ? parseModes(raw) : resetModes();
  } catch {
    return resetModes();
  }
}

// ---------------------------------------------------------------------------
// Observable store
// ---------------------------------------------------------------------------

/**
 * Create a small observable mode store.
 *
 * `initial` may be null to load persisted state (when `options.persist` is
 * true and storage is available) or an object of overrides. Listeners receive
 * `(state, previousState, change)` where `change` is `{ id, value, previous }`
 * or null for whole-state replacements.
 */
export function createModeStore(initial = null, options = {}) {
  const storage = options.storage !== undefined ? options.storage : defaultStorage();
  const storageKey = options.storageKey || MODE_STORAGE_KEY;
  const persist = options.persist !== undefined ? Boolean(options.persist) : Boolean(storage);
  let state = initial !== null && initial !== undefined
    ? createModeState(initial)
    : (persist ? loadModes(storage, storageKey) : resetModes());
  const listeners = new Set();
  if (persist && storage) saveModes(state, storage, storageKey);

  function persistState(next) {
    if (persist && storage) saveModes(next, storage, storageKey);
  }

  function commit(next, change) {
    if (next === state) return state;
    const previous = state;
    state = next;
    persistState(state);
    for (const listener of [...listeners]) listener(state, previous, change);
    return state;
  }

  return {
    get() { return state; },
    getMode(id) {
      getModeDefinition(id);
      return state[id];
    },
    set(id, value) {
      const next = setMode(state, id, value);
      if (next === state) return state;
      return commit(next, { id, value: next[id], previous: state[id] });
    },
    cycle(id, opts) {
      const next = cycleMode(state, id, opts);
      if (next === state) return state;
      return commit(next, { id, value: next[id], previous: state[id] });
    },
    toggle(id) {
      const next = toggleMode(state, id);
      if (next === state) return state;
      return commit(next, { id, value: next[id], previous: state[id] });
    },
    reset() {
      const next = resetModes();
      if (modesEqual(next, state)) return state;
      const previous = state;
      state = next;
      persistState(state);
      for (const listener of [...listeners]) listener(state, previous, null);
      return state;
    },
    replace(value, { silent = false } = {}) {
      const next = createModeState(value);
      if (modesEqual(next, state)) return state;
      const previous = state;
      state = next;
      persistState(state);
      if (!silent) for (const listener of [...listeners]) listener(state, previous, null);
      return state;
    },
    subscribe(listener) {
      if (typeof listener !== 'function') throw new TypeError('Mode store listener must be a function.');
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    toJSON() { return { ...state }; },
    summary() { return modeSummary(state); },
  };
}
