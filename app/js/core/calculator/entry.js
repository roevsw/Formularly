/**
 * Entry-buffer editing helpers for the calculator keypad.
 *
 * The keypad component dispatches key activations; these helpers turn them
 * into edits of a plain `{ value, selectionStart, selectionEnd }` buffer.
 * Evaluation is deliberately not performed here: actions such as `evaluate`
 * and the memory commands are reported back to the caller with `handled: false`
 * so the calculator engine can execute them in its own context.
 */

import { getKey, resolveKey } from './keypad.js';

const MINUS = '−';

export function normalizeEntry(entry) {
  const value = typeof entry === 'string' ? entry : String(entry?.value ?? '');
  const length = value.length;
  const rawStart = entry && typeof entry === 'object' && Number.isFinite(entry.selectionStart)
    ? Math.trunc(entry.selectionStart)
    : length;
  const rawEnd = entry && typeof entry === 'object' && Number.isFinite(entry.selectionEnd)
    ? Math.trunc(entry.selectionEnd)
    : rawStart;
  const selectionStart = Math.max(0, Math.min(length, rawStart));
  const selectionEnd = Math.max(selectionStart, Math.min(length, rawEnd));
  return { value, selectionStart, selectionEnd };
}

function stepBack(value, index) {
  if (index <= 0) return 0;
  const code = value.charCodeAt(index - 1);
  if (code >= 0xDC00 && code <= 0xDFFF && index >= 2) {
    const high = value.charCodeAt(index - 2);
    if (high >= 0xD800 && high <= 0xDBFF) return index - 2;
  }
  return index - 1;
}

function stepForward(value, index) {
  if (index >= value.length) return value.length;
  const code = value.charCodeAt(index);
  if (code >= 0xD800 && code <= 0xDBFF && index + 1 < value.length) {
    const low = value.charCodeAt(index + 1);
    if (low >= 0xDC00 && low <= 0xDFFF) return index + 2;
  }
  return index + 1;
}

export function insertAtSelection(entry, text) {
  const state = normalizeEntry(entry);
  const insert = String(text ?? '');
  const value = state.value.slice(0, state.selectionStart) + insert + state.value.slice(state.selectionEnd);
  const caret = state.selectionStart + insert.length;
  return { value, selectionStart: caret, selectionEnd: caret };
}

export function backspaceEntry(entry) {
  const state = normalizeEntry(entry);
  if (state.selectionStart !== state.selectionEnd) {
    const value = state.value.slice(0, state.selectionStart) + state.value.slice(state.selectionEnd);
    return { value, selectionStart: state.selectionStart, selectionEnd: state.selectionStart };
  }
  if (state.selectionStart === 0) return state;
  const start = stepBack(state.value, state.selectionStart);
  const value = state.value.slice(0, start) + state.value.slice(state.selectionStart);
  return { value, selectionStart: start, selectionEnd: start };
}

export function deleteEntry(entry) {
  const state = normalizeEntry(entry);
  if (state.selectionStart !== state.selectionEnd) {
    const value = state.value.slice(0, state.selectionStart) + state.value.slice(state.selectionEnd);
    return { value, selectionStart: state.selectionStart, selectionEnd: state.selectionStart };
  }
  if (state.selectionStart >= state.value.length) return state;
  const end = stepForward(state.value, state.selectionStart);
  const value = state.value.slice(0, state.selectionStart) + state.value.slice(end);
  return { value, selectionStart: state.selectionStart, selectionEnd: state.selectionStart };
}

export function clearEntry() {
  return { value: '', selectionStart: 0, selectionEnd: 0 };
}

/**
 * Toggle a leading sign on the expression, ignoring leading whitespace.
 * `−x` becomes `x`, `x` becomes `−x` and `+x` becomes `−x`; caret and
 * selection positions are adjusted so they keep pointing at the same text.
 */
export function toggleSign(entry) {
  const state = normalizeEntry(entry);
  const { value } = state;
  const match = /\S/.exec(value);
  if (!match) {
    return { value: MINUS, selectionStart: 1, selectionEnd: 1 };
  }
  const index = match.index;
  const ch = value[index];
  if (ch === '+' ) {
    const next = `${value.slice(0, index)}${MINUS}${value.slice(index + 1)}`;
    return { value: next, selectionStart: state.selectionStart, selectionEnd: state.selectionEnd };
  }
  if (ch === MINUS || ch === '-') {
    const next = value.slice(0, index) + value.slice(index + 1);
    const adjust = pos => (pos > index ? pos - 1 : pos);
    return {
      value: next,
      selectionStart: Math.max(0, adjust(state.selectionStart)),
      selectionEnd: Math.max(0, adjust(state.selectionEnd)),
    };
  }
  const next = `${value.slice(0, index)}${MINUS}${value.slice(index)}`;
  const adjust = pos => (pos >= index ? pos + 1 : pos);
  return {
    value: next,
    selectionStart: Math.min(next.length, adjust(state.selectionStart)),
    selectionEnd: Math.min(next.length, adjust(state.selectionEnd)),
  };
}

/**
 * Apply one keypad key to an entry buffer.
 *
 * Options:
 *   - `format`: `'plain'` (default) inserts the key's plain text (`sin(`),
 *     `'latex'` inserts its LaTeX form (`\sin(`).
 *
 * The result contains the new buffer plus `type`, `keyId`, `action`,
 * `modeId`, `modeValue` and `handled`. Editing actions (`delete`, `clear`, `toggleSign`)
 * are handled here; `evaluate` and memory actions are left for the caller.
 */
export function applyKey(keyOrId, entry, options = {}) {
  const key = typeof keyOrId === 'string' ? getKey(keyOrId) : keyOrId;
  if (!key) throw new Error(`Unknown keypad key: ${String(keyOrId)}`);
  const state = normalizeEntry(entry);
  const resolved = resolveKey(key);
  const format = options.format === 'latex' ? 'latex' : 'plain';

  if (resolved.type === 'insert') {
    const text = format === 'latex' ? (resolved.latex ?? resolved.text) : resolved.text;
    const next = insertAtSelection(state, text);
    return { ...next, type: 'insert', keyId: key.id, action: null, modeId: null, handled: true };
  }

  if (resolved.type === 'action') {
    if (resolved.action === 'delete') {
      return { ...backspaceEntry(state), type: 'action', keyId: key.id, action: 'delete', modeId: null, handled: true };
    }
    if (resolved.action === 'clear') {
      return { ...clearEntry(), type: 'action', keyId: key.id, action: 'clear', modeId: null, handled: true };
    }
    if (resolved.action === 'toggleSign') {
      return { ...toggleSign(state), type: 'action', keyId: key.id, action: 'toggleSign', modeId: null, handled: true };
    }
    return {
      ...state, type: 'action', keyId: key.id, action: resolved.action, modeId: null, handled: false,
    };
  }

  return {
    ...state,
    type: 'mode',
    keyId: key.id,
    action: resolved.action,
    modeId: resolved.modeId,
    modeValue: resolved.value,
    handled: false,
  };
}

/** Apply a sequence of keys to an entry buffer and return the final buffer and per-key results. */
export function applyKeys(keyIds, entry, options = {}) {
  let state = normalizeEntry(entry);
  const results = [];
  for (const keyId of keyIds) {
    const result = applyKey(keyId, state, options);
    state = { value: result.value, selectionStart: result.selectionStart, selectionEnd: result.selectionEnd };
    results.push(result);
  }
  return { ...state, results };
}
