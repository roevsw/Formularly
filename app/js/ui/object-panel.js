/**
 * Side panel for Formularly equation objects.
 *
 * The panel is plain DOM (no framework, no innerHTML): it shows the current
 * object id, revision and edit state, exposes Insert / Update / Reopen /
 * Duplicate / Convert to Word equation commands, and edits the persisted
 * object settings (open mode, conversion confirmation).
 */
import {
  EquationObjectSession,
  ObjectSettingsStore,
  objectStatusText,
  runObjectCommand,
} from './object-session.js';

function makeElement(doc, tag, attrs = {}, text = null) {
  const node = doc.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === 'class') node.className = value;
    else node.setAttribute(key, value === true ? '' : String(value));
  }
  if (text != null) node.textContent = text;
  return node;
}

function makeButton(doc, action, label, className = '') {
  const button = makeElement(doc, 'button', {
    type: 'button',
    class: className ? `frm-object-btn ${className}` : 'frm-object-btn',
    'data-action': action,
  }, label);
  return button;
}

function removeNode(node) {
  if (!node) return;
  if (node.parentNode && typeof node.parentNode.removeChild === 'function') node.parentNode.removeChild(node);
  else if (typeof node.remove === 'function') node.remove();
}

export function createObjectPanel(opts = {}) {
  const doc = opts.document || globalThis.document;
  if (!doc) throw new Error('createObjectPanel needs a document');
  const session = opts.session || new EquationObjectSession(opts.editor || null, {
    settings: opts.settings,
    storage: opts.storage,
    now: opts.now,
    renderPreview: opts.renderPreview,
  });
  const settingsStore = opts.settings || session.settings || new ObjectSettingsStore({ storage: opts.storage });
  const confirmFn = opts.confirm || (typeof globalThis.confirm === 'function'
    ? (message) => globalThis.confirm(message)
    : () => true);

  const root = makeElement(doc, 'div', { class: 'frm-object-panel', 'data-role': 'object-panel' });
  const header = makeElement(doc, 'div', { class: 'frm-object-header' });
  header.appendChild(makeElement(doc, 'strong', { class: 'frm-object-title' }, 'Formularly equation'));
  const statusEl = makeElement(doc, 'span', {
    class: 'frm-object-status',
    'data-role': 'status',
    role: 'status',
    'aria-live': 'polite',
  });
  header.appendChild(statusEl);
  root.appendChild(header);

  const actions = makeElement(doc, 'div', { class: 'frm-object-actions' });
  const buttons = {
    insert: makeButton(doc, 'insert', 'Insert equation'),
    update: makeButton(doc, 'update', 'Update equation'),
    reopen: makeButton(doc, 'reopen', 'Reopen'),
    duplicate: makeButton(doc, 'duplicate', 'Duplicate'),
    convert: makeButton(doc, 'convert', 'Convert to Word equation', 'secondary'),
  };
  for (const button of Object.values(buttons)) actions.appendChild(button);
  root.appendChild(actions);

  const settingsBox = makeElement(doc, 'div', { class: 'frm-object-settings' });
  const modeLabel = makeElement(doc, 'label', { class: 'frm-object-field' });
  modeLabel.appendChild(makeElement(doc, 'span', {}, 'Open equations in'));
  const modeSelect = makeElement(doc, 'select', { 'data-setting': 'openMode', 'aria-label': 'Open equations in' });
  modeSelect.appendChild(makeElement(doc, 'option', { value: 'panel' }, 'Panel beside document'));
  modeSelect.appendChild(makeElement(doc, 'option', { value: 'window' }, 'Separate window'));
  modeLabel.appendChild(modeSelect);
  settingsBox.appendChild(modeLabel);

  const confirmLabel = makeElement(doc, 'label', { class: 'frm-object-field frm-object-check' });
  const confirmBox = makeElement(doc, 'input', { type: 'checkbox', 'data-setting': 'confirmConvertToWord' });
  confirmLabel.appendChild(confirmBox);
  confirmLabel.appendChild(makeElement(doc, 'span', {}, 'Confirm before converting to a Word equation'));
  settingsBox.appendChild(confirmLabel);
  root.appendChild(settingsBox);

  const messageEl = makeElement(doc, 'div', {
    class: 'frm-object-message',
    'data-role': 'message',
    role: 'status',
    'aria-live': 'polite',
  });
  root.appendChild(messageEl);

  const controller = {
    element: root,
    session,
    settings: settingsStore,
    buttons,
    lastResult: null,
    actions: {},
    refresh,
    setMessage,
    destroy,
  };

  function setMessage(text) {
    messageEl.textContent = text || '';
  }

  function applySettingsToControls() {
    const current = settingsStore.get();
    modeSelect.value = current.openMode;
    confirmBox.checked = current.confirmConvertToWord !== false;
    if (typeof modeSelect.setAttribute === 'function' && modeSelect.value !== current.openMode) {
      modeSelect.setAttribute('value', current.openMode);
    }
  }

  function refresh() {
    const status = session.status();
    statusEl.textContent = objectStatusText(status);
    root.setAttribute('data-state', status.hasObject ? (status.dirty ? 'dirty' : 'saved') : (status.hasContent ? 'unsaved' : 'empty'));
    buttons.insert.disabled = !status.hasContent;
    buttons.update.disabled = !status.hasContent;
    buttons.reopen.disabled = !status.hasObject;
    buttons.duplicate.disabled = !status.hasObject;
    buttons.convert.disabled = !status.hasContent;
    return status;
  }

  function record(result) {
    controller.lastResult = result;
    setMessage(result.ok ? (result.message || 'Done') : (result.message || 'Could not complete the command'));
    refresh();
    return result;
  }

  controller.actions.insert = () => record(runObjectCommand(session, 'insert', opts.commandArgs || {}));
  controller.actions.update = () => record(runObjectCommand(session, 'update', opts.commandArgs || {}));
  controller.actions.reopen = () => record(runObjectCommand(session, 'reopen', opts.commandArgs || {}));
  controller.actions.duplicate = () => record(runObjectCommand(session, 'duplicate', opts.commandArgs || {}));
  controller.actions.convert = async () => {
    const current = settingsStore.get();
    if (current.confirmConvertToWord !== false) {
      let ok = false;
      try {
        ok = await Promise.resolve(confirmFn(
          'Convert this equation to a plain Word equation? This is optional and does not keep the Formularly equation object.'
        ));
      } catch {
        ok = false;
      }
      if (!ok) {
        controller.lastResult = {
          ok: false,
          action: 'convert-to-word',
          code: 'cancelled',
          message: 'Conversion cancelled',
        };
        setMessage('Conversion cancelled');
        refresh();
        return controller.lastResult;
      }
    }
    const result = session.convertToWordEquation({ confirmed: true, display: opts.display });
    controller.lastResult = result;
    if (result.ok && typeof opts.onConvert === 'function') {
      try {
        opts.onConvert(result);
      } catch {
        /* host handler errors do not change the conversion result */
      }
    }
    setMessage(result.ok ? (result.message || 'Converted to a Word equation') : (result.message || 'Could not convert'));
    refresh();
    return result;
  };

  buttons.insert.addEventListener('click', () => { controller.actions.insert(); });
  buttons.update.addEventListener('click', () => { controller.actions.update(); });
  buttons.reopen.addEventListener('click', () => { controller.actions.reopen(); });
  buttons.duplicate.addEventListener('click', () => { controller.actions.duplicate(); });
  buttons.convert.addEventListener('click', () => { controller.actions.convert(); });

  modeSelect.addEventListener('change', () => {
    const saved = settingsStore.save({ openMode: modeSelect.value });
    setMessage(`Open mode: ${saved.openMode === 'window' ? 'separate window' : 'panel beside document'}`);
    if (typeof opts.onSettings === 'function') opts.onSettings(saved);
  });
  confirmBox.addEventListener('change', () => {
    const saved = settingsStore.save({ confirmConvertToWord: Boolean(confirmBox.checked) });
    setMessage(saved.confirmConvertToWord ? 'Conversion confirmation on' : 'Conversion confirmation off');
    if (typeof opts.onSettings === 'function') opts.onSettings(saved);
  });

  const unsubscribers = [
    session.on('status', refresh),
    session.on('load', refresh),
    session.on('save', refresh),
    session.on('change', refresh),
  ];

  function destroy() {
    for (const off of unsubscribers) {
      try { off(); } catch { /* ignore */ }
    }
    removeNode(root);
  }

  if (opts.mount) {
    if (typeof opts.mount.appendChild === 'function') opts.mount.appendChild(root);
    else if (typeof opts.mount.append === 'function') opts.mount.append(root);
  }
  applySettingsToControls();
  refresh();
  return controller;
}

/** Create a session for the editor if needed, build the panel and mount it. */
export function mountObjectPanel(mount, opts = {}) {
  const session = opts.session || new EquationObjectSession(opts.editor || null, {
    settings: opts.settings,
    storage: opts.storage,
    now: opts.now,
    renderPreview: opts.renderPreview,
  });
  const panel = createObjectPanel({ ...opts, mount, session });
  return { session, panel, element: panel.element, actions: panel.actions };
}

export default { createObjectPanel, mountObjectPanel };
