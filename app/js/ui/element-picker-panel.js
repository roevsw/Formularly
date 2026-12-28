/**
 * App-shell wiring for the periodic table panel.
 *
 * Mounts the table into #element-picker-mount and sends the chosen element
 * to the best available target: an explicit onInsert callback, the
 * calculator (when it exposes insertSymbol / insertAtCaret / insertText /
 * insert), the equation editor, or the editor's public plugin API.
 */
import { createElementPicker } from './element-picker.js';
import { insertElementIntoEditor } from './element-picker-wiring.js';

let table = null;
let emptyClick = null;

function stopEmptyClick() {
  if (emptyClick) emptyClick.area.removeEventListener('click', emptyClick.listener);
  emptyClick = null;
}

function calculatorTarget() {
  if (typeof window === 'undefined') return null;
  return window.FormularlyCalculator || window.formularly?.calculator || null;
}

function editorTarget() {
  if (typeof window === 'undefined') return null;
  return window.formularly?.editor || window.EquationEditor?.editor || null;
}

/**
 * Route an element to the host.
 * @returns {'host'|'calculator'|'editor'|'api'|'clipboard'|'none'}
 */
export function insertElement(element, meta = {}, options = {}) {
  if (!element || !element.symbol) return 'none';
  if (typeof options.onInsert === 'function') {
    options.onInsert(element, meta);
    return 'host';
  }
  const calc = options.calculator || calculatorTarget();
  if (calc) {
    for (const method of ['insertSymbol', 'insertAtCaret', 'insertText', 'insert']) {
      if (typeof calc[method] === 'function') {
        calc[method](element.symbol, meta);
        return 'calculator';
      }
    }
  }
  const editor = options.editor || editorTarget();
  if (editor && insertElementIntoEditor(editor, element)) return 'editor';
  if (typeof window !== 'undefined' && window.EquationEditor?.api) {
    const api = window.EquationEditor.api;
    if (typeof api.insertLatex === 'function') {
      api.insertLatex(`\\mathrm{${element.symbol}}`);
      if (typeof api.toast === 'function') api.toast(`Inserted ${element.symbol}`, 'success', 1600);
      return 'api';
    }
  }
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(element.symbol).catch(() => {});
    return 'clipboard';
  }
  return 'none';
}

/**
 * Create the periodic table in the panel mount if it is present in the page.
 * Safe to call more than once; returns the existing instance unless options
 * force a rebuild.
 */
export function initElementPickerPanel(options = {}) {
  if (typeof document === 'undefined') return null;
  const mount = document.getElementById(options.mountId || 'element-picker-mount');
  if (!mount) return null;
  if (table && table.container === mount && !options.force) return table;
  if (table) {
    table.destroy();
    table = null;
  }
  table = createElementPicker(mount, {
    subtitle: options.subtitle || 'Pick an element to insert its symbol at the editor caret',
    initialSelection: options.initialSelection ?? null,
    showBrand: options.showBrand ?? true,
    compact: options.compact ?? false,
    onInsert: (element, meta) => { insertElement(element, meta, options); },
  });
  // A click on empty space around the table lets the selected element go as a
  // click inside the table does: anywhere in the detached periodic table
  // window, and inside the table's own panel in the main window.
  stopEmptyClick();
  const detached = document.documentElement?.dataset?.focusTool === 'periodic';
  const area = detached ? document.body
    : (typeof mount.closest === 'function' ? mount.closest('.panel-content') : null);
  if (area) {
    const listener = e => { table?.releaseOnEmptyClick(e.target); };
    area.addEventListener('click', listener);
    emptyClick = { area, listener };
  }
  return table;
}

export function getElementPicker() { return table; }

export function destroyElementPickerPanel() {
  stopEmptyClick();
  if (table) {
    table.destroy();
    table = null;
  }
}

export default { initElementPickerPanel, getElementPicker, destroyElementPickerPanel, insertElement };
