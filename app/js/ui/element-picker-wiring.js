/**
 * Small helpers that connect the periodic table to Formularly's equation
 * editor. The table itself stays host-agnostic; these functions do the
 * editor-specific insertion (upright roman characters, serialised as
 * \\mathrm{...}) so a click on an element puts a real symbol at the editor caret.
 */
import * as A from '../core/ast.js';
import { elementBySymbol } from '../core/element-picker-data.js';
import { createElementPicker } from './element-picker.js';

/**
 * Insert an element symbol into a WysiwygEditor instance at the current caret.
 * @param {object} editor editor with insertNodes() and optional focus()
 * @param {object|string} value element record or symbol
 * @returns {boolean} true when the symbol was inserted
 */
export function insertElementIntoEditor(editor, value) {
  const el = value && typeof value === 'object' ? value : elementBySymbol(value);
  if (!editor || typeof editor.insertNodes !== 'function' || !el) return false;
  editor.insertNodes(A.textToNodes(el.symbol, 'function'));
  if (typeof editor.focus === 'function') editor.focus();
  return true;
}

/**
 * Create a periodic table whose insert action writes to the editor.
 * Extra options are passed through to createElementPicker().
 */
export function bindElementPickerToEditor(container, editor, options = {}) {
  return createElementPicker(container, {
    ...options,
    onInsert(element, meta) {
      insertElementIntoEditor(editor, element);
      if (typeof options.onInsert === 'function') options.onInsert(element, meta);
    },
  });
}

export default { insertElementIntoEditor, bindElementPickerToEditor };
