/**
 * Formularly — calculator accessibility wiring.
 *
 * One call connects a calculator panel to the accessibility layer: calculator
 * shortcuts (Enter, Escape, history, exact/decimal, angle mode, memory, copy,
 * insert), character typing when focus is outside a text field, roving
 * tabindex for the keypad, shortcut hints on text-labelled buttons and result
 * announcements through the shared live regions.
 */

import {
  ShortcutRegistry,
  installA11yLayer,
  installCalculatorShortcuts,
  createTypingKeyRouter,
  bindShortcutLabels,
  announceOutcome,
  RovingTabindex,
  isEditableTarget,
} from './a11y.js';

/**
 * Insert text at the caret of an input, textarea or contenteditable element.
 * Dispatches an `input` event so bound previews and validation update.
 */
export function insertAtCaret(element, text) {
  if (!element) return false;
  const value = String(text ?? '');
  const doc = element.ownerDocument || globalThis.document;
  const isField = typeof element.setRangeText === 'function' && typeof element.value === 'string';
  if (isField) {
    const start = Number.isFinite(element.selectionStart) ? element.selectionStart : element.value.length;
    const end = Number.isFinite(element.selectionEnd) ? element.selectionEnd : start;
    element.setRangeText(value, start, end, 'end');
    try {
      element.dispatchEvent(new Event('input', { bubbles: true }));
    } catch { /* environments without Event */ }
    return true;
  }
  if (element.isContentEditable) {
    const selection = doc?.getSelection?.();
    if (selection && selection.rangeCount > 0) {
      const range = selection.getRangeAt(0);
      if (element.contains(range.commonAncestorContainer)) {
        range.deleteContents();
        range.insertNode(doc.createTextNode(value));
        range.collapse(false);
        selection.removeAllRanges();
        selection.addRange(range);
        element.dispatchEvent(new Event('input', { bubbles: true }));
        return true;
      }
    }
    element.textContent = `${element.textContent || ''}${value}`;
    element.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  }
  return false;
}

function resolveElement(doc, value) {
  if (!value) return null;
  return typeof value === 'string' ? doc.querySelector(value) : value;
}

/**
 * Wire accessibility into a calculator panel.
 *
 * @param {object} options
 * @param {Element} options.panel        Root element of the calculator panel.
 * @param {Element} [options.entry]      Expression input/textarea/contenteditable.
 * @param {Element} [options.result]     Element whose text is the current result.
 * @param {Element|string} [options.keypad] Keypad container for roving tabindex.
 * @param {number} [options.keypadColumns=4] Number of columns in the keypad grid.
 * @param {string} [options.keypadOrientation='grid'] 'grid' | 'horizontal' | 'vertical' | 'both'.
 * @param {(key: string, event: Event|null, context: object) => void} [options.onKey]
 *        Called when a keypad button is activated with Enter or Space.
 * @param {object} [options.handlers]    Map of command names to functions (see
 *        DEFAULT_CALCULATOR_SHORTCUTS: evaluate, clearEntry, historyPrev,
 *        historyNext, toggleExact, cycleAngle, copyResult, insertIntoEditor,
 *        memoryAdd, memoryRecall, memoryClear, ans).
 * @param {object} [options.shortcuts]   Options passed to installCalculatorShortcuts.
 * @param {() => boolean} [options.isActive] Whether calculator shortcuts apply.
 * @param {boolean} [options.typing=true] Route printable keys typed outside a
 *        text field into the entry.
 * @param {Element} [options.labelRoot=panel] Elements with data-shortcut
 *        attributes inside this root receive aria-keyshortcuts and key hints.
 * @param {ShortcutRegistry} [options.registry] Existing registry to extend.
 * @param {object} [options.a11y]        Existing installA11yLayer result.
 * @param {Document} [options.document]  Document to wire.
 */
export function setupCalculatorA11y({
  panel,
  entry = null,
  result = null,
  keypad = null,
  keypadItems = null,
  keypadColumns = 4,
  keypadOrientation = 'grid',
  onKey = null,
  handlers = {},
  shortcuts = {},
  isActive = null,
  typing = true,
  labelRoot = null,
  registry = null,
  a11y = null,
  document: doc = globalThis.document,
  target = doc,
  helpCombos = ['F1', '?'],
  paletteCombos = ['Mod+/'],
  reducedMotion = true,
} = {}) {
  if (!panel) throw new TypeError('setupCalculatorA11y needs a calculator panel element.');
  if (!doc) throw new Error('setupCalculatorA11y requires a document.');

  const entryEl = resolveElement(doc, entry);
  const resultEl = resolveElement(doc, result);
  const keypadEl = resolveElement(doc, keypad);
  const ownsLayer = !a11y;
  const reg = registry || a11y?.registry || new ShortcutRegistry();

  const active = () => {
    if (typeof isActive === 'function') return !!isActive();
    if (panel.getAttribute?.('data-active') === 'true') return true;
    const focused = doc.activeElement;
    return !focused || focused === doc.body || focused === doc.documentElement || panel.contains(focused);
  };

  const layer = a11y || installA11yLayer({
    registry: reg,
    document: doc,
    target,
    context: event => {
      const base = { scopes: active() ? ['calculator', 'global'] : ['global'] };
      if (event?.target) base.target = event.target;
      return base;
    },
    helpCombos,
    paletteCombos,
    reducedMotion,
  });

  const disposers = [];
  const wrappedHandlers = { ...handlers };
  disposers.push(installCalculatorShortcuts(reg, wrappedHandlers, {
    scope: 'calculator',
    when: () => active(),
    ...shortcuts,
  }));

  let roving = null;
  if (keypadEl) {
    const items = keypadItems
      ? (typeof keypadItems === 'string' ? [...keypadEl.querySelectorAll(keypadItems)] : [...keypadItems])
      : [...keypadEl.querySelectorAll('button, [role="button"], [data-key]')];
    roving = new RovingTabindex(keypadEl, {
      items,
      orientation: keypadOrientation,
      columns: keypadColumns,
      onActivate: (button) => {
        const key = button.dataset?.key ?? button.dataset?.insert ?? button.getAttribute?.('data-key') ?? button.textContent?.trim() ?? '';
        if (typeof onKey === 'function') onKey(key, null, { source: 'keypad', button });
        else if (entryEl) insertAtCaret(entryEl, key);
      },
    });
  }

  let typingRouter = null;
  let detachTyping = null;
  if (typing && entryEl) {
    typingRouter = createTypingKeyRouter({
      onChar: char => {
        if (!active()) return false;
        if (isEditableTarget(doc.activeElement)) return false;
        entryEl.focus?.();
        insertAtCaret(entryEl, char);
        return true;
      },
    });
    detachTyping = typingRouter.attach(target);
  }

  const bindRoot = labelRoot || panel;
  if (bindRoot) bindShortcutLabels(bindRoot, reg);

  return {
    a11y: layer,
    registry: reg,
    announcer: layer.announcer,
    overlay: layer.overlay,
    reducedMotion: layer.reducedMotion,
    roving,
    typing: typingRouter,
    entry: entryEl,
    result: resultEl,
    announceResult(message) {
      return announceOutcome(layer.announcer, { ok: true, message });
    },
    announceError(error) {
      return announceOutcome(layer.announcer, { ok: false, error });
    },
    destroy() {
      for (const off of disposers.splice(0)) {
        try { off(); } catch { /* ignore */ }
      }
      roving?.destroy();
      detachTyping?.();
      typingRouter?.destroy();
      if (ownsLayer) layer.destroy();
    },
  };
}

export default setupCalculatorA11y;
