/**
 * Formularly — keyboard shortcut engine.
 *
 * Framework-free and DOM-independent: combinations are parsed into canonical
 * ids, matched against KeyboardEvent-like objects and dispatched through a
 * small registry with scopes, text-entry guards and help metadata. The same
 * module runs in the browser and under `node --test`.
 */

const PLATFORM_MAC = 'mac';

const MODIFIER_ALIASES = new Map([
  ['ctrl', 'ctrl'], ['control', 'ctrl'], ['ctl', 'ctrl'],
  ['cmd', 'meta'], ['command', 'meta'], ['meta', 'meta'], ['super', 'meta'], ['win', 'meta'],
  ['alt', 'alt'], ['option', 'alt'], ['opt', 'alt'],
  ['shift', 'shift'],
  ['mod', 'mod'],
]);

const KEY_ALIASES = new Map([
  ['esc', 'Escape'], ['escape', 'Escape'],
  ['return', 'Enter'], ['enter', 'Enter'],
  ['space', 'Space'], ['spacebar', 'Space'],
  ['backspace', 'Backspace'], ['bksp', 'Backspace'],
  ['del', 'Delete'], ['delete', 'Delete'],
  ['ins', 'Insert'], ['insert', 'Insert'],
  ['tab', 'Tab'],
  ['up', 'ArrowUp'], ['arrowup', 'ArrowUp'],
  ['down', 'ArrowDown'], ['arrowdown', 'ArrowDown'],
  ['left', 'ArrowLeft'], ['arrowleft', 'ArrowLeft'],
  ['right', 'ArrowRight'], ['arrowright', 'ArrowRight'],
  ['pageup', 'PageUp'], ['pagedown', 'PageDown'],
  ['home', 'Home'], ['end', 'End'],
  ['plus', '+'], ['minus', '-'], ['equal', '='], ['equals', '='],
  ['comma', ','], ['period', '.'], ['dot', '.'], ['slash', '/'], ['backslash', '\\'],
  ['semicolon', ';'], ['apostrophe', "'"], ['quote', "'"],
  ['bracketleft', '['], ['bracketright', ']'], ['grave', '`'], ['backtick', '`'],
  ['numpadadd', '+'], ['numpadsubtract', '-'], ['numpadmultiply', '*'], ['numpaddivide', '/'],
  ['numpaddecimal', '.'], ['numpadenter', 'Enter'],
]);

const CODE_KEYS = {
  Space: 'Space', Enter: 'Enter', NumpadEnter: 'Enter', Tab: 'Tab', Backspace: 'Backspace',
  Delete: 'Delete', Insert: 'Insert', Escape: 'Escape',
  ArrowUp: 'ArrowUp', ArrowDown: 'ArrowDown', ArrowLeft: 'ArrowLeft', ArrowRight: 'ArrowRight',
  Home: 'Home', End: 'End', PageUp: 'PageUp', PageDown: 'PageDown',
  Minus: '-', Equal: '=', BracketLeft: '[', BracketRight: ']', Backslash: '\\',
  Semicolon: ';', Quote: "'", Backquote: '`', Comma: ',', Period: '.', Slash: '/',
  NumpadAdd: '+', NumpadSubtract: '-', NumpadMultiply: '*', NumpadDivide: '/', NumpadDecimal: '.',
};

const KEY_DISPLAY = new Map([
  ['Escape', 'Esc'], ['ArrowUp', '↑'], ['ArrowDown', '↓'], ['ArrowLeft', '←'], ['ArrowRight', '→'],
  ['Space', 'Space'], ['Backspace', 'Backspace'], ['Enter', 'Enter'], ['Tab', 'Tab'],
  ['Delete', 'Delete'], ['Insert', 'Insert'], ['PageUp', 'PageUp'], ['PageDown', 'PageDown'],
  ['Home', 'Home'], ['End', 'End'],
]);

const TEXT_INPUT_TYPES = new Set([
  'text', 'search', 'email', 'url', 'tel', 'password', 'number',
  'date', 'datetime-local', 'month', 'time', 'week',
]);
const NON_TEXT_INPUT_TYPES = new Set([
  'button', 'submit', 'reset', 'checkbox', 'radio', 'range', 'color', 'file', 'image', 'hidden',
]);

/** Shortcut commands exposed by the calculator panel, with their default bindings. */
export const DEFAULT_CALCULATOR_SHORTCUTS = Object.freeze([
  { id: 'calculator.evaluate', command: 'evaluate', combo: 'Enter', label: 'Evaluate expression', description: 'Calculate the current entry and add it to the history.', group: 'Calculator', allowInInput: true, order: 10 },
  { id: 'calculator.clearEntry', command: 'clearEntry', combo: 'Escape', label: 'Clear entry', description: 'Clear the expression without changing the history.', group: 'Calculator', allowInInput: true, order: 20 },
  { id: 'calculator.historyPrev', command: 'historyPrev', combo: 'ArrowUp', label: 'Previous history entry', description: 'Recall the previous expression into the entry.', group: 'Calculator', allowInInput: true, order: 30 },
  { id: 'calculator.historyNext', command: 'historyNext', combo: 'ArrowDown', label: 'Next history entry', description: 'Move forward through recalled expressions.', group: 'Calculator', allowInInput: true, order: 40 },
  { id: 'calculator.toggleExact', command: 'toggleExact', combo: 'Mod+Shift+D', label: 'Toggle exact / decimal', description: 'Switch the result between exact form and decimal approximation.', group: 'Calculator', order: 50 },
  { id: 'calculator.cycleAngle', command: 'cycleAngle', combo: 'Mod+Shift+G', label: 'Cycle angle mode', description: 'Switch between degrees, radians and gradians.', group: 'Calculator', order: 60 },
  { id: 'calculator.copyResult', command: 'copyResult', combo: 'Mod+Shift+C', label: 'Copy result', description: 'Copy the current result as LaTeX and plain text.', group: 'Calculator', order: 70 },
  { id: 'calculator.insertIntoEditor', command: 'insertIntoEditor', combo: 'Alt+Enter', label: 'Insert into editor', description: 'Insert the expression or result at the editor caret.', group: 'Calculator', order: 80 },
  { id: 'calculator.memoryAdd', command: 'memoryAdd', combo: 'Mod+Shift+M', label: 'Memory add', description: 'Add the current result to calculator memory.', group: 'Calculator', order: 90 },
  { id: 'calculator.memoryRecall', command: 'memoryRecall', combo: 'Mod+Shift+R', label: 'Memory recall', description: 'Insert the stored memory value into the entry.', group: 'Calculator', order: 100 },
  { id: 'calculator.memoryClear', command: 'memoryClear', combo: 'Mod+Shift+L', label: 'Memory clear', description: 'Clear the calculator memory.', group: 'Calculator', order: 110 },
  { id: 'calculator.ans', command: 'ans', combo: 'Mod+Shift+A', label: 'Insert previous answer', description: 'Insert Ans (the last result) into the entry.', group: 'Calculator', order: 120 },
]);

/** Detect the host platform from a navigator-like object. */
export function detectPlatform(nav = typeof navigator !== 'undefined' ? navigator : null) {
  if (!nav) return 'other';
  const source = String(nav.userAgentData?.platform || nav.platform || nav.userAgent || '');
  if (/mac|iphone|ipad|ipod/i.test(source)) return PLATFORM_MAC;
  if (/win/i.test(source)) return 'win';
  if (/linux|x11|cros/i.test(source)) return 'linux';
  return 'other';
}

/** Normalise a key name: letters become lower case, named keys get their canonical spelling. */
export function normalizeKey(rawKey) {
  if (rawKey == null) return '';
  const key = String(rawKey);
  if (key === ' ') return 'Space';
  const lower = key.toLowerCase();
  if (KEY_ALIASES.has(lower)) return KEY_ALIASES.get(lower);
  if (key.length === 1) return /[A-Za-z]/.test(key) ? lower : key;
  if (/^f([1-9]|1[0-9]|2[0-4])$/i.test(key)) return key.toUpperCase();
  return key;
}

function keyId(key) {
  return key.length === 1 && /[a-z]/i.test(key) ? key.toUpperCase() : key;
}

/** Canonical id for a parsed shortcut, e.g. `Ctrl+Shift+P` or `Cmd+Enter`. */
export function comboId(parsed) {
  const parts = [];
  if (parsed.ctrl) parts.push('Ctrl');
  if (parsed.meta) parts.push('Cmd');
  if (parsed.alt) parts.push('Alt');
  if (parsed.shift) parts.push('Shift');
  parts.push(keyId(parsed.key));
  return parts.join('+');
}

/**
 * Parse a shortcut written as text. `Mod` resolves to Ctrl on Windows/Linux and
 * to Cmd on macOS; every other token is matched case-insensitively.
 */
export function parseCombo(combo, platform = detectPlatform()) {
  if (typeof combo !== 'string') throw new TypeError('Shortcut must be a string such as "Mod+Shift+P".');
  let rest = combo.trim();
  if (!rest) throw new Error('Shortcut cannot be empty.');
  const parsed = { key: '', ctrl: false, meta: false, alt: false, shift: false };
  while (true) {
    const m = /^([A-Za-z]+)\+(.+)$/.exec(rest);
    if (!m) break;
    const mod = MODIFIER_ALIASES.get(m[1].toLowerCase());
    if (!mod) break;
    if (mod === 'mod') {
      if (platform === PLATFORM_MAC) parsed.meta = true;
      else parsed.ctrl = true;
    } else {
      parsed[mod] = true;
    }
    rest = m[2];
  }
  if (!rest) throw new Error(`Shortcut "${combo}" needs a non-modifier key.`);
  if (rest.endsWith('+') && rest !== '+') {
    throw new Error(`Shortcut "${combo}" needs a non-modifier key.`);
  }
  if (MODIFIER_ALIASES.has(rest.toLowerCase())) {
    throw new Error(`Shortcut "${combo}" needs a non-modifier key.`);
  }
  if (rest.length > 1 && rest.includes('+')) {
    throw new Error(`Shortcut "${combo}" contains more than one key.`);
  }
  parsed.key = normalizeKey(rest);
  return parsed;
}

function displayKey(key) {
  if (key.length === 1 && /[a-z]/i.test(key)) return key.toUpperCase();
  return KEY_DISPLAY.get(key) || key;
}

/** Human-readable pieces of a shortcut, suitable for rendering as `<kbd>` tokens. */
export function comboParts(combo, platform = detectPlatform()) {
  const parsed = typeof combo === 'string' ? parseCombo(combo, platform) : combo;
  const parts = [];
  if (parsed.ctrl) parts.push('Ctrl');
  if (parsed.meta) parts.push(platform === PLATFORM_MAC ? 'Cmd' : 'Meta');
  if (parsed.alt) parts.push(platform === PLATFORM_MAC ? 'Option' : 'Alt');
  if (parsed.shift) parts.push('Shift');
  parts.push(displayKey(parsed.key));
  return parts;
}

/** Human-readable shortcut, e.g. `Ctrl+Shift+D`. */
export function formatCombo(combo, platform = detectPlatform()) {
  return comboParts(combo, platform).join('+');
}

const MAC_KEY_SYMBOLS = new Map([['Enter', '↩'], ['Backspace', '⌫'], ['Delete', '⌦'], ['Escape', '⎋'], ['Tab', '⇥']]);

/**
 * Shortcut as a menu shows it. macOS menus write the modifiers as symbols in a
 * fixed order (`⌥⇧⌘S`); other systems use the ordinary text.
 */
export function formatMenuCombo(combo, platform = detectPlatform()) {
  const parsed = typeof combo === 'string' ? parseCombo(combo, platform) : combo;
  if (platform !== PLATFORM_MAC) return formatCombo(parsed, platform);
  return [
    parsed.ctrl ? '⌃' : '',
    parsed.alt ? '⌥' : '',
    parsed.shift ? '⇧' : '',
    parsed.meta ? '⌘' : '',
    MAC_KEY_SYMBOLS.get(parsed.key) || displayKey(parsed.key),
  ].join('');
}

/** Value for the `aria-keyshortcuts` attribute, using WAI-ARIA key names. */
export function toAriaKeyShortcut(combo, platform = detectPlatform()) {
  const parsed = typeof combo === 'string' ? parseCombo(combo, platform) : combo;
  const parts = [];
  if (parsed.ctrl) parts.push('Control');
  if (parsed.meta) parts.push('Meta');
  if (parsed.alt) parts.push('Alt');
  if (parsed.shift) parts.push('Shift');
  let key = parsed.key;
  if (key.length === 1 && /[a-z]/i.test(key)) key = key.toUpperCase();
  parts.push(key);
  return parts.join('+');
}

/** Base key name for a KeyboardEvent.code value, independent of the active layout. */
export function keyFromCode(code) {
  if (!code) return '';
  if (CODE_KEYS[code]) return CODE_KEYS[code];
  let m = /^Key([A-Z])$/.exec(code);
  if (m) return m[1].toLowerCase();
  m = /^Digit([0-9])$/.exec(code);
  if (m) return m[1];
  m = /^Numpad([0-9])$/.exec(code);
  if (m) return m[1];
  m = /^F([1-9]|1[0-9]|2[0-4])$/.exec(code);
  if (m) return `F${m[1]}`;
  return '';
}

/**
 * Canonical combo ids that a keyboard event could mean. Shifted symbols are
 * reachable both by their character (`?`) and by the unshifted key (`Shift+/`).
 */
export function comboCandidates(event) {
  if (!event) return [];
  const mods = { ctrl: !!event.ctrlKey, meta: !!event.metaKey, alt: !!event.altKey, shift: !!event.shiftKey };
  const fromCode = keyFromCode(event.code);
  let raw = event.key;
  if (raw == null || raw === '' || raw === 'Unidentified' || raw === 'Process' || raw === 'Dead') raw = fromCode;
  if (!raw) return [];
  const key = normalizeKey(raw);
  if (!key) return [];
  const ids = [];
  const push = (candidateKey, candidateMods = mods) => {
    if (!candidateKey) return;
    const id = comboId({
      key: normalizeKey(candidateKey),
      ctrl: candidateMods.ctrl, meta: candidateMods.meta, alt: candidateMods.alt, shift: candidateMods.shift,
    });
    if (!ids.includes(id)) ids.push(id);
  };
  push(key);
  const printableSymbol = key.length === 1 && !/[a-z0-9]/i.test(key);
  if (fromCode) {
    const codeKey = normalizeKey(fromCode);
    if (codeKey !== key && (printableSymbol || mods.alt || key.length !== 1)) push(codeKey);
    if (mods.shift && printableSymbol) push(key, { ...mods, shift: false });
  } else if (mods.shift && printableSymbol) {
    push(key, { ...mods, shift: false });
  }
  return ids;
}

/**
 * Canonical shortcut text that keeps the platform's primary modifier as `Mod`,
 * so saved preferences follow the user across operating systems.
 */
export function storageCombo(combo, platform = detectPlatform()) {
  const parsed = typeof combo === 'string' ? parseCombo(combo, platform) : combo;
  const parts = [];
  if (platform === PLATFORM_MAC) {
    if (parsed.meta) parts.push('Mod');
    if (parsed.ctrl) parts.push('Ctrl');
  } else {
    if (parsed.ctrl) parts.push('Mod');
    if (parsed.meta) parts.push('Meta');
  }
  if (parsed.alt) parts.push('Alt');
  if (parsed.shift) parts.push('Shift');
  parts.push(keyId(parsed.key));
  return parts.join('+');
}

/** Canonical shortcut text for a keyboard event, or an empty string. */
export function comboFromEvent(event, platform = detectPlatform()) {
  const candidates = comboCandidates(event);
  if (!candidates.length) return '';
  let chosen = candidates[0];
  const key = event?.key;
  const printableSymbol = typeof key === 'string' && [...key].length === 1 && !/[a-z0-9]/i.test(key);
  if (printableSymbol && event.shiftKey) {
    // Shift is already part of the produced symbol, so prefer "?" over "Shift+?".
    const plain = candidates.find(c => !/(^|\+)Shift\+/.test(c));
    if (plain) chosen = plain;
  }
  try { return storageCombo(chosen, platform); } catch { return ''; }
}

/** True when a keyboard event target accepts typed text (so plain-key shortcuts must not fire). */
export function isEditableTarget(target) {
  if (!target || typeof target !== 'object') return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (tag === 'INPUT') {
    const attrType = typeof target.getAttribute === 'function' ? target.getAttribute('type') : null;
    const type = String(attrType ?? target.type ?? 'text').toLowerCase();
    if (NON_TEXT_INPUT_TYPES.has(type)) return false;
    return TEXT_INPUT_TYPES.has(type) || type === '';
  }
  if (target.isContentEditable === true) return true;
  if (typeof target.getAttribute === 'function') {
    const editable = target.getAttribute('contenteditable');
    if (editable === '' || editable === 'true') return true;
    const role = target.getAttribute('role');
    if (role === 'textbox' || role === 'searchbox') return true;
  }
  return false;
}

function isFunctionKey(key) {
  return /^F([1-9]|1[0-9]|2[0-4])$/.test(key);
}

const CONTROL_KEYS = new Set(['Enter', 'Space', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End', 'PageUp', 'PageDown', 'Tab']);

const ACTIVATION_SELECTOR = 'button, a[href], summary, [role="button"], [role="tab"], [role="option"], [role="menuitem"], [role="switch"], [role="checkbox"], [role="radio"], [role="link"]';

/** True for controls whose Enter/Space keys activate the control itself. */
export function isActivationControl(target) {
  if (!target || typeof target !== 'object') return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'BUTTON' || tag === 'SUMMARY' || tag === 'A') return true;
  if (tag === 'INPUT') {
    const attrType = typeof target.getAttribute === 'function' ? target.getAttribute('type') : null;
    const type = String(attrType ?? target.type ?? 'text').toLowerCase();
    return NON_TEXT_INPUT_TYPES.has(type) && type !== 'hidden';
  }
  if (typeof target.closest === 'function') {
    try { if (target.closest(ACTIVATION_SELECTOR)) return true; } catch { /* ignore selector errors */ }
  }
  const role = typeof target.getAttribute === 'function' ? target.getAttribute('role') : null;
  return ['button', 'tab', 'option', 'menuitem', 'switch', 'checkbox', 'radio', 'link'].includes(role);
}

function scopesOverlap(a, b) {
  if (a === b) return true;
  if (a === '*' || b === '*') return true;
  return a === 'global' || b === 'global';
}

/**
 * Shortcut registry with scopes, text-entry guards and searchable metadata.
 *
 * Registration options:
 *   id, label, description, group, scope ('global' by default, '*' matches all),
 *   allowInInput, preventDefault, stopPropagation, enabled, when(context),
 *   order, priority.
 *
 * While focus is in a text field, unmodified keys are ignored unless
 * `allowInInput` is set (function keys such as F1 always pass); modifier
 * shortcuts keep working so Copy, Save and similar commands stay available.
 */
export class ShortcutRegistry {
  constructor({ platform = detectPlatform(), groupOrder = ['Accessibility', 'Calculator', 'Editor', 'Navigation', 'Editing', 'General'] } = {}) {
    this.platform = platform;
    this.groupOrder = [...groupOrder];
    this._entries = new Map();
    this._byCombo = new Map();
    this._seq = 0;
    this._suspended = false;
    this._listeners = new Set();
  }

  register(combos, handler, options = {}) {
    if (typeof handler !== 'function') throw new TypeError('Shortcut handler must be a function.');
    const list = Array.isArray(combos) ? combos : [combos];
    if (!list.length) throw new Error('Register at least one key combination.');
    const parsedCombos = list.map(combo => {
      const parsed = parseCombo(combo, this.platform);
      return { input: combo, parsed, comboId: comboId(parsed) };
    });
    const id = options.id || `shortcut:${parsedCombos[0].comboId}`;
    const entry = {
      id,
      combos: parsedCombos,
      defaultCombos: parsedCombos.map(c => ({ input: c.input, parsed: { ...c.parsed }, comboId: c.comboId })),
      handler,
      label: String(options.label || id),
      description: String(options.description || ''),
      group: String(options.group || 'General'),
      scope: String(options.scope || 'global'),
      allowInInput: !!options.allowInInput,
      preventDefault: options.preventDefault !== false,
      stopPropagation: !!options.stopPropagation,
      enabled: options.enabled !== false,
      when: typeof options.when === 'function' ? options.when : null,
      order: Number(options.order ?? 0),
      priority: Number(options.priority ?? 0),
      seq: ++this._seq,
    };
    if (this._entries.has(id)) this.unregister(id);
    this._entries.set(id, entry);
    this._indexEntry(entry);
    this._notify({ type: 'register', id });
    return () => {
      if (this._entries.get(id) === entry) this.unregister(id);
    };
  }

  _indexEntry(entry) {
    for (const c of entry.combos) {
      let bucket = this._byCombo.get(c.comboId);
      if (!bucket) { bucket = []; this._byCombo.set(c.comboId, bucket); }
      if (!bucket.includes(entry)) bucket.push(entry);
    }
  }

  _unindexEntry(entry) {
    for (const c of entry.combos) {
      const bucket = this._byCombo.get(c.comboId);
      if (!bucket) continue;
      const next = bucket.filter(e => e !== entry);
      if (next.length) this._byCombo.set(c.comboId, next);
      else this._byCombo.delete(c.comboId);
    }
  }

  _notify(change) {
    if (!this._listeners.size) return;
    for (const listener of [...this._listeners]) {
      try { listener(change); } catch { /* listeners must not break dispatch */ }
    }
  }

  _parseCombos(combos) {
    const list = Array.isArray(combos) ? combos : [combos];
    if (!list.length) {
      throw Object.assign(new Error('A shortcut needs at least one key combination.'), { code: 'INVALID_COMBO' });
    }
    const parsed = [];
    const seen = new Set();
    for (const combo of list) {
      const isText = typeof combo === 'string';
      if (!isText && (!combo || typeof combo !== 'object')) {
        throw Object.assign(new Error('Shortcut must be a string such as "Mod+Shift+P".'), { code: 'INVALID_COMBO' });
      }
      const parsedCombo = isText ? parseCombo(combo, this.platform) : combo;
      const cid = comboId(parsedCombo);
      if (seen.has(cid)) {
        throw Object.assign(new Error(`Shortcut ${cid} is listed more than once.`), { code: 'DUPLICATE_SHORTCUT', comboId: cid });
      }
      seen.add(cid);
      parsed.push({ input: isText ? combo.trim() : cid, parsed: parsedCombo, comboId: cid });
    }
    return parsed;
  }

  _conflictsForParsed(id, parsed) {
    const entry = this._entries.get(id) || null;
    const scope = entry ? entry.scope : 'global';
    const conflicts = [];
    const seen = new Set();
    for (const c of parsed) {
      for (const other of this._byCombo.get(c.comboId) || []) {
        if (other === entry) continue;
        if (!scopesOverlap(scope, other.scope)) continue;
        const key = `${other.id}|${c.comboId}`;
        if (seen.has(key)) continue;
        seen.add(key);
        conflicts.push({
          id: other.id,
          label: other.label,
          group: other.group,
          combo: formatCombo(c.parsed, this.platform),
          comboId: c.comboId,
        });
      }
    }
    return conflicts;
  }

  /** Remove a command by id, or every command bound to a combination. */
  unregister(idOrCombo) {
    const entry = this._entries.get(idOrCombo);
    if (!entry) {
      let parsedId = null;
      try { parsedId = comboId(parseCombo(idOrCombo, this.platform)); } catch { /* not a combo */ }
      if (parsedId) {
        const matches = [...this._entries.values()].filter(e => e.combos.some(c => c.comboId === parsedId));
        for (const e of matches) this.unregister(e.id);
        return matches.length > 0;
      }
      return false;
    }
    this._entries.delete(entry.id);
    this._unindexEntry(entry);
    this._notify({ type: 'unregister', id: entry.id });
    return true;
  }

  get(id) {
    return this._entries.get(id) || null;
  }

  has(id) {
    return this._entries.has(id);
  }

  setEnabled(id, enabled = true) {
    const entry = this._entries.get(id);
    if (!entry) return false;
    entry.enabled = !!enabled;
    this._notify({ type: 'enabled', id });
    return true;
  }

  /** Other commands that would share a combo with `combos` for command `id`. */
  conflictsFor(id, combos) {
    let parsed;
    try { parsed = this._parseCombos(combos); } catch { return []; }
    return this._conflictsForParsed(id, parsed);
  }

  /** Validate a proposed binding without changing the registry. */
  checkBinding(id, combos) {
    if (!this._entries.has(id)) {
      return { ok: false, code: 'UNKNOWN_COMMAND', error: `Unknown shortcut command: ${id}`, conflicts: [] };
    }
    let parsed;
    try { parsed = this._parseCombos(combos); }
    catch (error) {
      return { ok: false, code: error.code || 'INVALID_COMBO', error: error.message, conflicts: [] };
    }
    const conflicts = this._conflictsForParsed(id, parsed);
    if (conflicts.length) {
      const first = conflicts[0];
      return { ok: false, code: 'CONFLICT', error: `Shortcut ${first.combo} is already used by “${first.label}”.`, conflicts };
    }
    return { ok: true, code: null, error: null, conflicts: [], combos: parsed.map(c => c.comboId) };
  }

  /** Replace a command's key combinations; refuses conflicts unless `force` is set. */
  rebind(id, combos, options = {}) {
    const entry = this._entries.get(id);
    if (!entry) throw Object.assign(new Error(`Unknown shortcut command: ${id}`), { code: 'UNKNOWN_COMMAND' });
    const parsed = this._parseCombos(combos);
    const conflicts = this._conflictsForParsed(id, parsed);
    if (conflicts.length && !options.force) {
      const first = conflicts[0];
      throw Object.assign(new Error(`Shortcut ${first.combo} is already used by “${first.label}”.`), { code: 'CONFLICT', conflicts });
    }
    this._unindexEntry(entry);
    entry.combos = parsed;
    this._indexEntry(entry);
    if (!options.silent) this._notify({ type: 'rebind', id });
    return this.describe(entry);
  }

  /** Restore one command's default combinations. */
  resetBinding(id, options = {}) {
    const entry = typeof id === 'string' ? this._entries.get(id) : null;
    if (!entry) return null;
    this._unindexEntry(entry);
    entry.combos = entry.defaultCombos.map(c => ({ input: c.input, parsed: { ...c.parsed }, comboId: c.comboId }));
    this._indexEntry(entry);
    if (!options.silent) this._notify({ type: 'reset', id: entry.id });
    return this.describe(entry);
  }

  /** Restore every command's default combinations. */
  resetAllBindings(options = {}) {
    for (const entry of this._entries.values()) {
      this._unindexEntry(entry);
      entry.combos = entry.defaultCombos.map(c => ({ input: c.input, parsed: { ...c.parsed }, comboId: c.comboId }));
      this._indexEntry(entry);
    }
    if (!options.silent) this._notify({ type: 'reset-all' });
    return this;
  }

  /** True when a command's current combinations differ from its defaults. */
  isCustomized(id) {
    const entry = typeof id === 'string' ? this._entries.get(id) : id;
    if (!entry) return false;
    return entry.combos.map(c => c.comboId).join(' ') !== entry.defaultCombos.map(c => c.comboId).join(' ');
  }

  /** Sparse map of commands whose bindings differ from their defaults. */
  bindingOverrides() {
    const overrides = {};
    for (const entry of this._entries.values()) {
      if (!this.isCustomized(entry)) continue;
      overrides[entry.id] = entry.combos.length === 1 ? entry.combos[0].input : entry.combos.map(c => c.input);
    }
    return overrides;
  }

  /** Default combinations for every registered command. */
  defaults() {
    const out = {};
    for (const entry of this._entries.values()) out[entry.id] = entry.defaultCombos.map(c => c.input);
    return out;
  }

  /** Subscribe to registry changes (register, unregister, rebind, reset). */
  onChange(listener) {
    if (typeof listener !== 'function') throw new TypeError('Shortcut change listener must be a function.');
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  suspend() { this._suspended = true; }
  resume() { this._suspended = false; }
  isSuspended() { return this._suspended; }

  /** Describe a command for menus, help overlays and `aria-keyshortcuts`. */
  describe(entry) {
    if (!entry) return null;
    const combos = entry.combos.map(c => formatCombo(c.parsed, this.platform));
    const keysList = entry.combos.map(c => comboParts(c.parsed, this.platform));
    const ariaList = entry.combos.map(c => toAriaKeyShortcut(c.parsed, this.platform));
    return {
      id: entry.id,
      label: entry.label,
      description: entry.description,
      group: entry.group,
      scope: entry.scope,
      enabled: entry.enabled,
      combo: combos[0] || '',
      combos,
      keys: keysList[0] || [],
      keysList,
      ariaKeyshortcuts: ariaList.join(' '),
    };
  }

  _groupRank(group) {
    const index = this.groupOrder.indexOf(group);
    return index === -1 ? this.groupOrder.length : index;
  }

  /** All registered commands in help order. */
  list({ scope = null, includeDisabled = true } = {}) {
    const entries = [...this._entries.values()].filter(entry => {
      if (!includeDisabled && !entry.enabled) return false;
      if (scope && entry.scope !== scope && entry.scope !== '*') return false;
      return true;
    });
    entries.sort((a, b) => {
      const ga = this._groupRank(a.group);
      const gb = this._groupRank(b.group);
      if (ga !== gb) return ga - gb;
      const byGroup = a.group.localeCompare(b.group);
      if (byGroup) return byGroup;
      if (a.order !== b.order) return a.order - b.order;
      return a.label.localeCompare(b.label);
    });
    return entries.map(entry => this.describe(entry));
  }

  /** Filter commands by words in the label, description, group, id or key combination. */
  search(query, options = {}) {
    const all = this.list(options);
    const tokens = String(query ?? '').trim().toLowerCase().split(/\s+/).filter(Boolean);
    const limit = Number.isFinite(options.limit) ? options.limit : Infinity;
    if (!tokens.length) return all.slice(0, limit);
    const scored = [];
    for (const item of all) {
      const haystack = [item.label, item.description, item.group, item.id, ...item.combos].join(' ').toLowerCase();
      if (!tokens.every(token => haystack.includes(token))) continue;
      const label = item.label.toLowerCase();
      let score = 0;
      for (const token of tokens) {
        if (label === token) score += 100;
        else if (label.startsWith(token)) score += 40;
        else if (label.includes(token)) score += 10;
      }
      scored.push({ item, score });
    }
    scored.sort((a, b) => b.score - a.score || a.item.label.localeCompare(b.item.label));
    return scored.slice(0, limit).map(s => s.item);
  }

  _resolveContext(context = {}) {
    const scopes = [];
    if (Array.isArray(context.scopes)) scopes.push(...context.scopes);
    else if (context.scope) scopes.push(context.scope);
    if (!scopes.includes('global')) scopes.push('global');
    if (!scopes.includes('*')) scopes.push('*');
    const inEditable = context.inEditable !== undefined ? !!context.inEditable : isEditableTarget(context.target);
    return { ...context, scopes, inEditable };
  }

  _canFire(entry, matchedCombo, ctx) {
    if (!entry.enabled || this._suspended) return false;
    if (ctx.inEditable && !entry.allowInInput) {
      const parsed = matchedCombo.parsed;
      const hasModifier = parsed.ctrl || parsed.meta || parsed.alt;
      if (!hasModifier && !isFunctionKey(parsed.key)) return false;
    }
    // Unmodified navigation and activation keys belong to the focused button,
    // tab, option, link or grid cell, so arrow keys keep moving within toolbars
    // and keypads instead of triggering global commands.
    const parsed = matchedCombo.parsed;
    const hasModifier = parsed.ctrl || parsed.meta || parsed.alt;
    if (!hasModifier && CONTROL_KEYS.has(parsed.key) && isActivationControl(ctx.target)) return false;
    if (entry.when) {
      try { if (!entry.when(ctx)) return false; } catch { return false; }
    }
    return true;
  }

  _resolve(event, context = {}) {
    if (!event || this._suspended) return [];
    const ctx = this._resolveContext({ ...context, target: context.target ?? event.target, event });
    const ids = comboCandidates(event);
    const seen = new Set();
    const found = [];
    ids.forEach((cid, candidateIndex) => {
      const bucket = this._byCombo.get(cid);
      if (!bucket) return;
      for (const entry of bucket) {
        if (seen.has(entry.id)) continue;
        seen.add(entry.id);
        const matched = entry.combos.find(c => c.comboId === cid);
        if (!matched) continue;
        if (entry.scope !== '*' && !ctx.scopes.includes(entry.scope)) continue;
        if (!this._canFire(entry, matched, ctx)) continue;
        found.push({ entry, combo: matched, context: ctx, candidateIndex });
      }
    });
    found.sort((a, b) => {
      if (a.entry.priority !== b.entry.priority) return b.entry.priority - a.entry.priority;
      const scopeA = a.entry.scope === '*' ? 1e6 : ctx.scopes.indexOf(a.entry.scope);
      const scopeB = b.entry.scope === '*' ? 1e6 : ctx.scopes.indexOf(b.entry.scope);
      if (scopeA !== scopeB) return scopeA - scopeB;
      if (a.candidateIndex !== b.candidateIndex) return a.candidateIndex - b.candidateIndex;
      return b.entry.seq - a.entry.seq;
    });
    return found;
  }

  /** Commands that would handle this event, most specific first. */
  match(event, context = {}) {
    return this._resolve(event, context).map(m => this.describe(m.entry));
  }

  /**
   * Dispatch a keyboard event. Returns true when a command handled it; a
   * handler that returns false lets the next matching binding try.
   */
  handleKeydown(event, context = {}) {
    if (!event || event.defaultPrevented) return false;
    const matches = this._resolve(event, context);
    for (const { entry, context: ctx } of matches) {
      const result = entry.handler(event, ctx, entry);
      if (result === false) continue;
      if (entry.preventDefault && event.cancelable !== false && typeof event.preventDefault === 'function') event.preventDefault();
      if (entry.stopPropagation && typeof event.stopPropagation === 'function') event.stopPropagation();
      return true;
    }
    return false;
  }

  /** Invoke a command by id (used by the command palette and menu items). */
  run(id, context = {}) {
    const entry = this._entries.get(id);
    if (!entry || !entry.enabled || this._suspended) return false;
    const ctx = this._resolveContext({ ...context, inEditable: context.inEditable !== undefined ? !!context.inEditable : false });
    if (entry.when) {
      try { if (!entry.when(ctx)) return false; } catch { return false; }
    }
    const result = entry.handler(context.event ?? null, ctx, entry);
    return result !== false;
  }

  /** Listen for shortcuts on a target (document by default). Returns a detach function. */
  attach(target = typeof document !== 'undefined' ? document : null, options = {}) {
    if (!target || typeof target.addEventListener !== 'function') {
      throw new TypeError('ShortcutRegistry.attach needs an EventTarget.');
    }
    const capture = options.capture !== false;
    const eventName = options.eventName || 'keydown';
    const contextOption = options.context;
    const listener = event => {
      const base = typeof contextOption === 'function' ? contextOption(event) : (contextOption || {});
      this.handleKeydown(event, { ...base, target: event.target, event });
    };
    target.addEventListener(eventName, listener, capture);
    return () => target.removeEventListener(eventName, listener, capture);
  }
}

/**
 * Register the default calculator shortcuts for whichever handlers exist.
 * `handlers` maps command names (`evaluate`, `clearEntry`, …) to functions.
 * Pass `options.combos` to override individual bindings by command id or name.
 */
export function installCalculatorShortcuts(registry, handlers = {}, options = {}) {
  const { scope = 'calculator', group = 'Calculator', combos = {}, when = null, filter = null } = options;
  const disposers = [];
  const ids = [];
  for (const def of DEFAULT_CALCULATOR_SHORTCUTS) {
    const fn = handlers[def.command] ?? handlers[def.id];
    if (typeof fn !== 'function') continue;
    if (filter && !filter(def)) continue;
    const combo = combos[def.id] ?? combos[def.command] ?? def.combo;
    if (!combo) continue;
    disposers.push(registry.register(combo, (event, ctx, entry) => fn(event, ctx, entry), {
      id: def.id,
      label: def.label,
      description: def.description,
      group: def.group || group,
      scope,
      allowInInput: !!def.allowInInput,
      when: def.when || when,
      preventDefault: def.preventDefault !== false,
      order: def.order ?? 0,
    }));
    ids.push(def.id);
  }
  const dispose = () => { for (const off of disposers.splice(0)) off(); };
  dispose.ids = [...ids];
  return dispose;
}

/**
 * Route printable characters to a callback when focus is outside a text field.
 * This is the "normal mode" typing layer for the calculator: with focus on the
 * panel or a key button, typing `2+3` inserts those characters into the entry.
 */
export function createTypingKeyRouter({
  onChar,
  when = null,
  allowInInput = false,
  preventDefault = true,
  capture = false,
} = {}) {
  if (typeof onChar !== 'function') throw new TypeError('createTypingKeyRouter needs an onChar callback.');
  const listeners = [];

  const handleKeydown = (event, context = {}) => {
    if (!event || event.defaultPrevented) return false;
    if (event.ctrlKey || event.metaKey || event.altKey) return false;
    if (event.isComposing || event.keyCode === 229) return false;
    const key = event.key;
    if (typeof key !== 'string' || key.length !== 1) return false;
    const target = context.target ?? event.target;
    const inEditable = context.inEditable !== undefined ? !!context.inEditable : isEditableTarget(target);
    if (inEditable && !allowInInput) return false;
    const ctx = { ...context, target, event, inEditable };
    if (typeof when === 'function') {
      try { if (!when(ctx)) return false; } catch { return false; }
    }
    const result = onChar(key, event, ctx);
    if (result === false) return false;
    if (preventDefault && event.cancelable !== false && typeof event.preventDefault === 'function') event.preventDefault();
    return true;
  };

  return {
    handleKeydown,
    attach(target = typeof document !== 'undefined' ? document : null, options = {}) {
      if (!target || typeof target.addEventListener !== 'function') {
        throw new TypeError('TypingKeyRouter.attach needs an EventTarget.');
      }
      const useCapture = options.capture ?? capture;
      const handler = event => {
        const base = typeof options.context === 'function' ? options.context(event) : (options.context || {});
        handleKeydown(event, { ...base, target: event.target, event });
      };
      let active = true;
      const detach = () => {
        if (!active) return;
        active = false;
        target.removeEventListener('keydown', handler, useCapture);
        const index = listeners.indexOf(detach);
        if (index >= 0) listeners.splice(index, 1);
      };
      target.addEventListener('keydown', handler, useCapture);
      listeners.push(detach);
      return detach;
    },
    destroy() {
      for (const detach of listeners.splice(0)) detach();
    },
  };
}
