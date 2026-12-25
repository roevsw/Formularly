/**
 * Physical-keyboard mapping for the calculator keypad.
 *
 * Shortcuts are written in a small combo language (`Mod+Shift+d`,
 * `Alt+Shift+s`, `!`, `Enter`, `Numpad7`). `Mod` is resolved to Ctrl on
 * Windows and Linux and to Meta (Command) on macOS. Printable symbols are
 * matched by the character the layout produces, so `!`, `%`, `^` and `(` work
 * on any keyboard layout without needing Shift in the binding.
 */

export class KeyboardError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'KeyboardError';
    this.code = code;
    Object.assign(this, details);
  }
}

const MODIFIER_ALIASES = Object.freeze({
  ctrl: 'Ctrl', control: 'Ctrl',
  alt: 'Alt', option: 'Alt', opt: 'Alt',
  shift: 'Shift',
  meta: 'Meta', cmd: 'Meta', command: 'Meta', win: 'Meta', super: 'Meta',
  mod: 'Mod',
});

const MODIFIER_ORDER = Object.freeze(['Ctrl', 'Alt', 'Shift', 'Meta', 'Mod']);

const NAMED_KEYS = new Map([
  ['enter', 'Enter'], ['return', 'Enter'],
  ['escape', 'Escape'], ['esc', 'Escape'],
  ['backspace', 'Backspace'],
  ['delete', 'Delete'], ['del', 'Delete'],
  ['insert', 'Insert'],
  ['tab', 'Tab'],
  ['space', 'Space'], ['spacebar', 'Space'],
  ['home', 'Home'], ['end', 'End'],
  ['pageup', 'PageUp'], ['pagedown', 'PageDown'],
  ['arrowup', 'ArrowUp'], ['up', 'ArrowUp'],
  ['arrowdown', 'ArrowDown'], ['down', 'ArrowDown'],
  ['arrowleft', 'ArrowLeft'], ['left', 'ArrowLeft'],
  ['arrowright', 'ArrowRight'], ['right', 'ArrowRight'],
  ['plus', '+'], ['minus', '-'],
]);

const NUMPAD_KEYS = Object.freeze({
  Numpad0: '0', Numpad1: '1', Numpad2: '2', Numpad3: '3', Numpad4: '4',
  Numpad5: '5', Numpad6: '6', Numpad7: '7', Numpad8: '8', Numpad9: '9',
  NumpadAdd: '+', NumpadSubtract: '-', NumpadMultiply: '*', NumpadDivide: '/',
  NumpadDecimal: '.', NumpadEnter: 'Enter', NumpadEqual: '=',
});

function uniqueOrdered(modifiers) {
  const set = new Set(modifiers);
  return MODIFIER_ORDER.filter(mod => set.has(mod));
}

function canonicalModifier(name) {
  const mod = MODIFIER_ALIASES[String(name).trim().toLowerCase()];
  if (!mod) throw new KeyboardError('INVALID_COMBO', `Unknown modifier: ${name}`);
  return mod;
}

export function normalizeKeyName(name) {
  if (typeof name !== 'string' || name.length === 0) {
    throw new KeyboardError('INVALID_COMBO', 'A key name is required.');
  }
  if (name === ' ') return 'Space';
  const lower = name.toLowerCase();
  if (NAMED_KEYS.has(lower)) return NAMED_KEYS.get(lower);
  if (/^[a-z]$/i.test(name)) return lower;
  if (/^f([1-9]|1[0-2])$/i.test(name)) return name.toUpperCase();
  if ([...name].length === 1) return name;
  throw new KeyboardError('INVALID_COMBO', `Unknown key name: ${name}`);
}

/** Parse a combo such as `Mod+Shift+d` or `!` into modifiers and a key. */
export function parseCombo(combo) {
  if (typeof combo !== 'string' || combo.trim() === '') {
    throw new KeyboardError('INVALID_COMBO', 'Shortcut must be a non-empty string.');
  }
  let rest = combo.trim();
  const modifiers = [];
  for (let guard = 0; guard < 8; guard += 1) {
    const match = /^([A-Za-z]+)\+(.+)$/.exec(rest);
    if (!match) break;
    const mod = MODIFIER_ALIASES[match[1].toLowerCase()];
    if (!mod) break;
    modifiers.push(mod);
    rest = match[2];
  }
  const key = normalizeKeyName(rest);
  return { modifiers: uniqueOrdered(modifiers), key };
}

/** Replace `Mod` with the platform's primary modifier and return a canonical combo. */
export function resolveModifiers(combo, options = {}) {
  const primary = canonicalModifier(options.primaryModifier || 'Ctrl');
  if (primary !== 'Ctrl' && primary !== 'Meta') {
    throw new KeyboardError('INVALID_COMBO', `primaryModifier must be Ctrl or Meta, got ${options.primaryModifier}`);
  }
  const parsed = parseCombo(combo);
  const modifiers = uniqueOrdered(parsed.modifiers.map(mod => (mod === 'Mod' ? primary : mod)));
  return modifiers.concat(parsed.key).join('+');
}

export function normalizeCombo(combo, options = {}) {
  return resolveModifiers(combo, options);
}

function codeToKey(code) {
  if (!code) return null;
  if (NUMPAD_KEYS[code]) return NUMPAD_KEYS[code];
  if (/^Key[A-Z]$/.test(code)) return code.slice(3).toLowerCase();
  if (/^Digit[0-9]$/.test(code)) return code.slice(5);
  if (code === 'Enter' || code === 'NumpadEnter') return 'Enter';
  if (code === 'Backspace') return 'Backspace';
  if (code === 'Escape') return 'Escape';
  if (code === 'Delete') return 'Delete';
  if (code === 'Tab') return 'Tab';
  if (code === 'Space') return 'Space';
  if (code === 'ArrowUp' || code === 'ArrowDown' || code === 'ArrowLeft' || code === 'ArrowRight') return code;
  if (/^F([1-9]|1[0-2])$/.test(code)) return code;
  return null;
}

/**
 * Convert a keyboard event (or a plain object with `key`, `code` and modifier
 * flags) to a canonical combo string.
 */
export function eventToCombo(event) {
  if (!event) return null;
  let key = event.key;
  if ((key === undefined || key === null || key === '') && event.code) {
    key = codeToKey(event.code);
  }
  if (key === undefined || key === null || key === '') return null;
  if (['Dead', 'Unidentified', 'Process', 'Unidentified'].includes(key)) return null;
  if (event.code && NUMPAD_KEYS[event.code]) key = NUMPAD_KEYS[event.code];

  const codePoints = [...String(key)];
  if (codePoints.length === 0) return null;
  const isLetter = /^[A-Za-z]$/.test(key);
  const isSingleSymbol = codePoints.length === 1 && !isLetter;

  const modifiers = [];
  if (event.ctrlKey) modifiers.push('Ctrl');
  if (event.altKey) modifiers.push('Alt');
  // Shift is already reflected in the character produced by printable
  // symbols and digits, so only letters and named keys keep it explicitly.
  if (event.shiftKey && !isSingleSymbol) modifiers.push('Shift');
  if (event.metaKey) modifiers.push('Meta');

  let normalizedKey;
  try {
    normalizedKey = normalizeKeyName(key);
  } catch {
    return null;
  }
  return uniqueOrdered(modifiers).concat(normalizedKey).join('+');
}

const MAC_SYMBOLS = Object.freeze({ Ctrl: '⌃', Alt: '⌥', Shift: '⇧', Meta: '⌘' });

const DISPLAY_KEYS = Object.freeze({
  Enter: 'Enter', Escape: 'Esc', Backspace: 'Backspace', Delete: 'Del',
  Tab: 'Tab', Space: 'Space', Insert: 'Ins', Home: 'Home', End: 'End',
  PageUp: 'PgUp', PageDown: 'PgDn',
  ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→',
});

const MAC_DISPLAY_KEYS = Object.freeze({
  Enter: '↩', Escape: '⎋', Backspace: '⌫', Delete: '⌦', Tab: '⇥', Space: 'Space',
  Insert: 'Ins', Home: '↖', End: '↘', PageUp: '⇞', PageDown: '⇟',
  ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→',
});

/** Render a combo for tooltips and shortcut help on the given platform. */
export function formatCombo(combo, options = {}) {
  const platform = String(options.platform || 'win').toLowerCase();
  const isMac = ['mac', 'macos', 'darwin', 'ios'].includes(platform);
  const parsed = parseCombo(combo);
  const modifiers = parsed.modifiers.map(mod => {
    if (mod === 'Mod') return isMac ? 'Meta' : 'Ctrl';
    return mod;
  });
  const ordered = uniqueOrdered(modifiers);
  const named = isMac ? MAC_DISPLAY_KEYS : DISPLAY_KEYS;
  let keyLabel = named[parsed.key] || parsed.key;
  if (/^[a-z]$/.test(keyLabel)) keyLabel = keyLabel.toUpperCase();
  if (isMac) return ordered.map(mod => MAC_SYMBOLS[mod]).join('') + keyLabel;
  return ordered.concat(keyLabel).join('+');
}

export function formatShortcuts(shortcuts, options = {}) {
  return (shortcuts || []).map(combo => formatCombo(combo, options)).join(' / ');
}

/** Resolve every key's shortcuts into a list, rejecting duplicate bindings. */
export function collectBindings(keypad, options = {}) {
  if (!keypad || !keypad.keys) throw new TypeError('collectBindings expects a keypad definition.');
  const primaryModifier = options.primaryModifier || 'Ctrl';
  const seen = new Map();
  const bindings = [];
  for (const key of Object.values(keypad.keys)) {
    for (const shortcut of key.shortcuts || []) {
      const combo = normalizeCombo(shortcut, { primaryModifier });
      if (seen.has(combo)) {
        const other = seen.get(combo);
        throw new KeyboardError('DUPLICATE_SHORTCUT', `Shortcut ${combo} is bound to both ${other.id} and ${key.id}.`, { combo, keyIds: [other.id, key.id] });
      }
      seen.set(combo, key);
      bindings.push({ combo, keyId: key.id, key, shortcut });
    }
  }
  return bindings;
}

export function buildKeyboardMap(keypad, options = {}) {
  const map = new Map();
  for (const binding of collectBindings(keypad, options)) map.set(binding.combo, binding.key);
  return map;
}

export function resolveKeyEvent(event, keypadOrMap, options = {}) {
  const combo = eventToCombo(event);
  if (!combo) return null;
  const map = keypadOrMap instanceof Map ? keypadOrMap : buildKeyboardMap(keypadOrMap, options);
  return map.get(combo) || null;
}

export function isEditableTarget(target) {
  if (!target || typeof target !== 'object') return false;
  if (target.isContentEditable === true) return true;
  const tag = typeof target.tagName === 'string' ? target.tagName.toUpperCase() : '';
  if (tag === 'INPUT') {
    const type = String(target.type || 'text').toLowerCase();
    if (['button', 'submit', 'reset', 'checkbox', 'radio', 'range', 'color', 'file', 'image'].includes(type)) return false;
    return true;
  }
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (typeof target.getAttribute === 'function') {
    const editable = target.getAttribute('contenteditable');
    if (editable !== null && editable !== 'false') return true;
  }
  return false;
}

/**
 * Match a keyboard event against a keypad, respecting editable targets.
 * Plain-letter and navigation shortcuts are ignored while typing in an input,
 * textarea, select or contenteditable element unless `allowInEditable` is set;
 * shortcuts with Ctrl, Alt or Meta still fire.
 */
export function matchKeyboardEvent(event, keypad, options = {}) {
  const combo = eventToCombo(event);
  if (!combo) return null;
  const map = options.map || buildKeyboardMap(keypad, { primaryModifier: options.primaryModifier || 'Ctrl' });
  const key = map.get(combo);
  if (!key) return null;
  const target = options.editableTarget !== undefined ? options.editableTarget : event.target;
  const editable = options.isEditable ? options.isEditable(target) : isEditableTarget(target);
  const modifiers = combo.split('+').slice(0, -1);
  const hasCommandModifier = modifiers.some(mod => mod === 'Ctrl' || mod === 'Alt' || mod === 'Meta');
  if (editable && !options.allowInEditable && !hasCommandModifier) return null;
  return { key, combo, preventDefault: true };
}

export function detectPlatform(navigatorLike = typeof navigator !== 'undefined' ? navigator : null) {
  if (!navigatorLike) return 'linux';
  const source = `${navigatorLike.userAgentData?.platform || ''} ${navigatorLike.platform || ''} ${navigatorLike.userAgent || ''}`;
  if (/mac|iphone|ipad|ipod/i.test(source)) return 'mac';
  if (/win/i.test(source)) return 'win';
  return 'linux';
}

export function primaryModifierFor(platform) {
  return ['mac', 'macos', 'darwin', 'ios'].includes(String(platform || '').toLowerCase()) ? 'Meta' : 'Ctrl';
}

/** Attach a keydown listener that dispatches matched keypad keys. */
export function createKeyboardController(options = {}) {
  const target = options.target || (typeof document !== 'undefined' ? document : null);
  if (!target || typeof target.addEventListener !== 'function') {
    throw new TypeError('createKeyboardController requires an event target.');
  }
  const keypad = options.keypad;
  if (!keypad || !keypad.keys) throw new TypeError('createKeyboardController requires a keypad definition.');
  const primaryModifier = options.primaryModifier || 'Ctrl';
  const map = buildKeyboardMap(keypad, { primaryModifier });
  const capture = Boolean(options.capture);
  const onKey = typeof options.onKey === 'function' ? options.onKey : () => {};

  function handle(event) {
    if (!event || event.defaultPrevented) return null;
    const match = matchKeyboardEvent(event, keypad, {
      map,
      allowInEditable: Boolean(options.allowInEditable),
      isEditable: options.isEditable,
    });
    if (!match) return null;
    if (match.preventDefault && typeof event.preventDefault === 'function') event.preventDefault();
    onKey(match.key, { source: 'keyboard', combo: match.combo, event });
    return match;
  }

  const controller = {
    map,
    target,
    handle,
    attach() {
      target.addEventListener('keydown', handle, capture);
      return controller;
    },
    detach() {
      target.removeEventListener('keydown', handle, capture);
      return controller;
    },
  };
  if (options.attach !== false) controller.attach();
  return controller;
}
