/**
 * Formularly — host adapters for the scientific calculator keypad.
 *
 * The keypad itself has no imports. This companion module contains ready-made
 * adapters for the two common hosts:
 *
 *   - a plain <input> or <textarea> entry field (InputHostAdapter);
 *   - a WysiwygEditor instance from app/js/ui/editor.js, where LaTeX key
 *     templates are parsed into real AST nodes by editor.smartPaste().
 *
 * A calculator entry line with its own API only needs to provide the same
 * small object shape: { insertText(text, opts), command(name, payload), getValue() }.
 */
import { InputHostAdapter } from './calculator-keypad.js';

export function createInputHost(input) {
  return new InputHostAdapter(input);
}

/**
 * Adapt a WysiwygEditor-compatible editor as a keypad host.
 *
 * Options:
 *   onEvaluate()   called for the "=" key (calc.evaluate); return true when handled
 *   onCommand(name, payload)  called before built-in handling; return false to decline
 *   getValue()     value used by MS / M+ / M− (the editor is LaTeX-based, so a
 *                  host that wants memory support supplies a numeric accessor)
 */
export function createEditorHost(editor, options = {}) {
  if (!editor) throw new Error('createEditorHost: an editor instance is required');
  const { onEvaluate, onCommand, getValue } = options;
  return {
    insertText(text, { notation = 'latex' } = {}) {
      if (typeof editor.smartPaste === 'function') {
        const result = editor.smartPaste({ text });
        return !result || result.format !== 'error';
      }
      if (typeof editor.insertText === 'function') {
        editor.insertText(text);
        return true;
      }
      return false;
    },
    command(name, payload, key) {
      if (typeof onCommand === 'function') {
        const result = onCommand(name, payload, key);
        if (result !== false && result !== undefined) return result;
      }
      if (name === 'entry.backspace') {
        if (typeof editor.deleteBackward === 'function') {
          editor.deleteBackward();
          return true;
        }
        return false;
      }
      if (name === 'entry.clear') {
        if (typeof editor.pushHistory === 'function' && typeof editor.setDoc === 'function') {
          editor.pushHistory();
          editor.setDoc({ type: 'math', children: [] }, { silent: true, cursor: { steps: [], offset: 0 } });
          return true;
        }
        return false;
      }
      if (name === 'calc.evaluate') {
        if (typeof onEvaluate === 'function') {
          const result = onEvaluate();
          return result !== false;
        }
        return false;
      }
      return false;
    },
    getValue() {
      if (typeof getValue === 'function') return getValue();
      return null;
    },
    focus() {
      editor.focus?.();
    },
  };
}

export default { createInputHost, createEditorHost };
