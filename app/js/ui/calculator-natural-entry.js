/**
 * Natural-display entry adapter for the calculator panel.
 *
 * Mounts the editor-engine entry line (fractions, roots, powers, integrals,
 * matrices) above the calculator's raw input and keeps the two in sync in both
 * directions. The underlying input element stays the single source of truth for
 * the panel controller, so keypad clicks, history recall, mode changes and
 * editor insertion keep working unchanged.
 */
import { CalcEntry } from './calc-entry.js';

export function attachNaturalEntry(controller, panel, options = {}) {
  if (!controller || !panel) return null;
  const doc = panel.ownerDocument || document;
  const display = panel.querySelector('[data-calc-display]');
  const input = panel.querySelector('[data-calc-entry]');
  if (!display || !input) return null;
  if (display.querySelector('[data-calc-natural-host]')) return null;

  const preview = display.querySelector('[data-calc-preview]');
  if (preview) preview.hidden = true;
  const legacyRow = display.querySelector('.calc-entry-row');
  if (legacyRow) legacyRow.classList.add('calc-legacy-row');

  const host = doc.createElement('div');
  host.className = 'calc-natural-host';
  host.dataset.calcNaturalHost = '';
  display.insertBefore(host, legacyRow || display.firstChild);

  const actions = doc.createElement('div');
  actions.className = 'calc-natural-actions';
  const evalBtn = doc.createElement('button');
  evalBtn.type = 'button';
  evalBtn.className = 'btn primary calc-natural-eval';
  evalBtn.dataset.naturalEval = 'true';
  evalBtn.textContent = 'Calculate';
  const evalHint = doc.createElement('kbd');
  evalHint.className = 'a11y-key-hint';
  evalHint.setAttribute('aria-hidden', 'true');
  evalHint.textContent = '=';
  evalBtn.appendChild(evalHint);
  evalBtn.setAttribute('aria-label', 'Calculate the expression');
  actions.appendChild(evalBtn);

  const proto = Object.getPrototypeOf(input);
  const descriptor = Object.getOwnPropertyDescriptor(proto, 'value') || Object.getOwnPropertyDescriptor(doc.defaultView.HTMLInputElement.prototype, 'value');
  let syncing = false;
  let entry = null;

  function readNative() { return descriptor.get.call(input); }
  function writeNative(value) { descriptor.set.call(input, value); }

  function pushToEntry(text, caret) {
    if (!entry) return;
    const next = String(text ?? '');
    const pos = caret === null || caret === undefined
      ? next.length
      : Math.max(0, Math.min(next.length, Math.round(Number(caret)) || 0));
    const current = entry.getState();
    if (current.text === next) {
      if (current.caret === pos) return;
      syncing = true;
      try { entry.setText(next, { caret: pos, pushUndo: false }); }
      finally { syncing = false; }
      return;
    }
    syncing = true;
    try { entry.setText(next, { caret: pos }); }
    finally { syncing = false; }
  }

  entry = new CalcEntry(host, {
    value: readNative() || '',
    placeholder: options.placeholder || 'Type 2+3×4, \\frac{1}{3}+\\frac{1}{6} or \\int_{0}^{1} x^2 dx',
    ariaLabel: 'Calculator expression',
    sourceLabel: 'Raw expression',
    onChange(state) {
      if (syncing) return;
      syncing = true;
      try {
        writeNative(state.text);
        input.dispatchEvent(new (doc.defaultView.Event)('input', { bubbles: true }));
      } finally { syncing = false; }
    },
    onSubmit(state) {
      if (state && (state.valid || String(state.text || '').trim())) controller.evaluate();
    },
  });
  host.appendChild(actions);

  // Any direct mutation of the panel's input (keypad, history, reuse, clear)
  // is mirrored into the natural-display entry.
  Object.defineProperty(input, 'value', {
    configurable: true,
    get() { return descriptor.get.call(this); },
    set(value) {
      descriptor.set.call(this, value);
      if (!syncing) pushToEntry(value);
    },
  });

  evalBtn.addEventListener('click', () => controller.evaluate());
  controller.focus = () => {
    entry.focus();
    return controller;
  };
  // Keypad insertions carry a caret slot; write the raw input and the
  // natural-display entry together so the caret lands inside the new structure.
  if (typeof controller.setEntryTextSync === 'function') {
    controller.setEntryTextSync((text, caret) => {
      const next = String(text ?? '');
      writeNative(next);
      pushToEntry(next, caret);
    });
  }
  controller.naturalEntry = entry;
  controller.syncNaturalEntry = (caret) => pushToEntry(readNative(), caret);
  return entry;
}

export default { attachNaturalEntry };
