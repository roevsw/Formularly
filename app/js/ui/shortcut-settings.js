/**
 * Formularly — editable keyboard shortcut list.
 *
 * Builds the settings list shown in the Shortcuts dialog from a
 * `ShortcutPreferences` store: grouped commands with their current key caps,
 * Change and Reset buttons, a Restore-all action, and a capture mode that
 * listens for the next key combination. While capture mode is active the
 * shared shortcut registry is suspended so the keys being recorded never run a
 * command. The list is assembled with DOM APIs and works with the project's
 * lightweight DOM shim in tests.
 */

import { comboFromEvent } from '../core/keyboard.js';

/** Editing keys that stay tied to the editor canvas. */
export const FIXED_EDITING_KEYS = Object.freeze([
  { label: 'Next / previous slot', keys: [['Tab'], ['Shift', 'Tab']] },
  { label: 'Across containers', keys: [['←'], ['→']] },
  { label: 'Between lines', keys: [['↑'], ['↓']] },
  { label: 'Start / end of slot', keys: [['Home'], ['End']] },
  { label: 'Superscript / subscript', keys: [['^'], ['_']] },
]);

/** Presentation mode keys handled by the walkthrough view. */
export const FIXED_PRESENTATION_KEYS = Object.freeze([
  { label: 'Present solve steps', keys: [['Alt', 'P']] },
  { label: 'Next / previous step', keys: [['→'], ['←']] },
  { label: 'Play / pause', keys: [['P']] },
  { label: 'Show / hide notes', keys: [['A']] },
  { label: 'Full screen', keys: [['F']] },
  { label: 'Exit presentation', keys: [['Esc']] },
]);

const MODIFIER_KEYS = new Set(['Shift', 'Control', 'Ctrl', 'Alt', 'AltGraph', 'Meta', 'OS', 'Super', 'Hyper']);

function h(doc, tag, attrs = {}, children = []) {
  const el = doc.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'text') el.textContent = value;
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  for (const child of Array.isArray(children) ? children : [children]) {
    if (child == null || child === false) continue;
    el.appendChild(typeof child === 'string' ? doc.createTextNode(child) : child);
  }
  return el;
}

function clearElement(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
}

function renderKeys(doc, partsList) {
  const wrap = h(doc, 'span', { class: 'shortcut-keys' });
  (partsList || []).forEach((parts, index) => {
    if (index > 0) wrap.appendChild(h(doc, 'span', { class: 'shortcut-or', text: 'or' }));
    const comboEl = h(doc, 'span', { class: 'shortcut-combo' });
    for (const part of parts) comboEl.appendChild(h(doc, 'kbd', { text: part }));
    wrap.appendChild(comboEl);
  });
  if (!wrap.childNodes.length) wrap.appendChild(h(doc, 'span', { class: 'shortcut-unbound', text: 'Not assigned' }));
  return wrap;
}

function buildRow(doc, item, capturing) {
  const row = h(doc, 'div', {
    class: `shortcut-row shortcut-setting${capturing ? ' is-capturing' : ''}${item.isCustom ? ' is-custom' : ''}`,
    'data-shortcut-id': item.id,
    'data-custom': item.isCustom ? 'true' : 'false',
    tabindex: '-1',
  });
  const textWrap = h(doc, 'span', { class: 'shortcut-setting-text' }, [
    h(doc, 'span', { class: 'shortcut-setting-label', text: item.label }),
  ]);
  if (item.description) textWrap.appendChild(h(doc, 'span', { class: 'shortcut-setting-desc', text: item.description }));
  row.appendChild(textWrap);

  const keysSlot = h(doc, 'span', { class: 'shortcut-setting-keys', 'data-shortcut-keys': '' });
  if (capturing) keysSlot.appendChild(h(doc, 'span', { class: 'shortcut-capture', text: 'Press keys…' }));
  else keysSlot.appendChild(renderKeys(doc, item.keysList && item.keysList.length ? item.keysList : [item.keys || []]));
  row.appendChild(keysSlot);

  const actions = h(doc, 'span', { class: 'shortcut-setting-actions' });
  actions.appendChild(h(doc, 'button', {
    type: 'button',
    class: 'small-btn',
    'data-shortcut-action': 'change',
    'aria-label': capturing ? `Cancel changing shortcut for ${item.label}` : `Change shortcut for ${item.label}`,
    text: capturing ? 'Cancel' : 'Change',
  }));
  const resetBtn = h(doc, 'button', {
    type: 'button',
    class: 'small-btn',
    'data-shortcut-action': 'reset',
    'aria-label': `Reset shortcut for ${item.label}`,
    text: 'Reset',
  });
  if (!item.isCustom) resetBtn.setAttribute('disabled', '');
  actions.appendChild(resetBtn);
  row.appendChild(actions);
  return row;
}

function groupRows(rows) {
  const groups = [];
  let current = null;
  for (const row of rows) {
    if (!current || current.group !== row.group) {
      current = { group: row.group, items: [] };
      groups.push(current);
    }
    current.items.push(row);
  }
  return groups;
}

function buildFixedSection(doc, title, items) {
  return h(doc, 'section', { class: 'shortcut-group shortcut-fixed' }, [
    h(doc, 'h3', { class: 'shortcut-group-title', text: title }),
    ...items.map(item => h(doc, 'div', { class: 'shortcut-row shortcut-fixed-row' }, [
      h(doc, 'span', { class: 'shortcut-setting-label', text: item.label }),
      renderKeys(doc, item.keys),
    ])),
  ]);
}

/**
 * Build and wire the editable shortcut list inside `container`.
 *
 * @param {Element} container Element that receives the list.
 * @param {object} store     A ShortcutPreferences instance.
 * @param {object} [options] `document`, `keyTarget` (defaults to the document),
 *                           `onAnnounce(message, kind)` and `includeFixed`.
 */
export function mountShortcutSettings(container, store, options = {}) {
  if (!container) throw new TypeError('mountShortcutSettings needs a container element.');
  if (!store || !store.registry || typeof store.list !== 'function') {
    throw new TypeError('mountShortcutSettings needs a ShortcutPreferences store.');
  }
  const doc = options.document || container.ownerDocument || globalThis.document;
  if (!doc) throw new Error('mountShortcutSettings requires a document.');
  const keyTarget = options.keyTarget || doc;
  const onAnnounce = typeof options.onAnnounce === 'function' ? options.onAnnounce : null;
  let capture = null;
  let destroyed = false;

  const status = h(doc, 'p', {
    class: 'shortcut-settings-status',
    role: 'status',
    'aria-live': 'polite',
    'data-shortcut-status': '',
  });
  const list = h(doc, 'div', { class: 'shortcut-settings-list', 'data-shortcut-list': '' });
  const toolbar = h(doc, 'div', { class: 'shortcut-settings-toolbar' }, [
    h(doc, 'button', {
      type: 'button',
      class: 'small-btn',
      'data-shortcut-action': 'reset-all',
      'aria-label': 'Restore all shortcuts to their defaults',
      text: 'Restore all defaults',
    }),
  ]);
  const wrapper = h(doc, 'div', { class: 'shortcut-settings' }, [
    h(doc, 'p', {
      class: 'shortcut-settings-hint',
      text: 'Choose Change, then press the new key combination. Escape cancels; Reset restores the default.',
    }),
    status,
    toolbar,
    list,
  ]);
  if (options.includeFixed !== false) {
    wrapper.appendChild(buildFixedSection(doc, 'Fixed editing keys', FIXED_EDITING_KEYS));
    wrapper.appendChild(buildFixedSection(doc, 'Presentation mode', FIXED_PRESENTATION_KEYS));
  }

  clearElement(container);
  container.appendChild(wrapper);

  function setStatus(message, kind = 'info') {
    status.textContent = message || '';
    status.className = `shortcut-settings-status${kind === 'error' ? ' is-error' : kind === 'success' ? ' is-success' : ''}`;
    if (onAnnounce) {
      try { onAnnounce(message, kind); } catch { /* announcements must not break the dialog */ }
    }
  }

  function labelOf(id) {
    const entry = store.registry.get(id);
    return entry ? entry.label : id;
  }

  function renderList(focus = null) {
    clearElement(list);
    for (const group of groupRows(store.list())) {
      const section = h(doc, 'section', { class: 'shortcut-group' }, [
        h(doc, 'h3', { class: 'shortcut-group-title', text: group.group }),
      ]);
      for (const item of group.items) section.appendChild(buildRow(doc, item, !!capture && capture.id === item.id));
      list.appendChild(section);
    }
    if (focus && focus.id) {
      const row = list.querySelector(`[data-shortcut-id="${focus.id}"]`);
      const target = focus.action === 'row'
        ? row
        : row?.querySelector(`[data-shortcut-action="${focus.action || 'change'}"]`);
      target?.focus?.();
    }
  }

  function onCaptureKeyDown(event) {
    if (!capture) return;
    if (typeof event.preventDefault === 'function') event.preventDefault();
    if (typeof event.stopPropagation === 'function') event.stopPropagation();
    if (event.repeat) return;
    if (event.key === 'Escape') { cancelCapture(); return; }
    if (MODIFIER_KEYS.has(event.key)) {
      setStatus('Hold the modifiers and press a key.', 'info');
      return;
    }
    const combo = comboFromEvent(event, store.platform);
    if (!combo) {
      setStatus('That key cannot be used as a shortcut. Try another combination.', 'error');
      return;
    }
    const result = store.assign(capture.id, combo);
    if (!result.ok) {
      setStatus(result.error || 'That shortcut cannot be used.', 'error');
      return;
    }
    const id = capture.id;
    endCapture();
    renderList({ id, action: 'change' });
    setStatus(`Shortcut updated for ${labelOf(id)}: ${result.combo}.`, 'success');
  }

  function beginCapture(id) {
    if (!store.registry.has(id)) return false;
    if (capture) endCapture();
    const wasSuspended = store.registry.isSuspended();
    store.registry.suspend();
    capture = { id, wasSuspended };
    keyTarget.addEventListener?.('keydown', onCaptureKeyDown, true);
    renderList({ id, action: 'row' });
    setStatus(`Press the new shortcut for ${labelOf(id)}. Escape cancels.`, 'info');
    return true;
  }

  function endCapture() {
    if (!capture) return null;
    const current = capture;
    capture = null;
    keyTarget.removeEventListener?.('keydown', onCaptureKeyDown, true);
    if (!current.wasSuspended) store.registry.resume();
    return current;
  }

  function cancelCapture() {
    if (!capture) return false;
    const id = capture.id;
    endCapture();
    renderList({ id, action: 'change' });
    setStatus('Shortcut change cancelled.', 'info');
    return true;
  }

  function onClick(event) {
    const target = event.target;
    const btn = target && typeof target.closest === 'function' ? target.closest('[data-shortcut-action]') : null;
    if (!btn) return;
    const action = btn.getAttribute('data-shortcut-action');
    if (!action) return;
    if (action === 'reset-all') {
      const activeId = capture ? capture.id : null;
      if (capture) endCapture();
      store.resetAll();
      const rows = store.list();
      renderList({ id: activeId || (rows[0] && rows[0].id) || '', action: 'change' });
      setStatus('All shortcuts restored to defaults.', 'success');
      return;
    }
    const row = btn.closest('[data-shortcut-id]');
    const id = row ? row.getAttribute('data-shortcut-id') : '';
    if (!id) return;
    if (action === 'change') {
      if (capture && capture.id === id) cancelCapture();
      else beginCapture(id);
    } else if (action === 'reset') {
      if (capture) endCapture();
      const result = store.reset(id);
      renderList({ id, action: 'change' });
      if (result.ok) setStatus(`Restored the default shortcut for ${labelOf(id)}.`, 'success');
      else setStatus(result.error || 'Could not reset the shortcut.', 'error');
    }
  }

  wrapper.addEventListener('click', onClick);
  renderList();

  return {
    element: wrapper,
    refresh: () => renderList(),
    beginCapture,
    cancelCapture,
    isCapturing: () => !!capture,
    getCaptureId: () => (capture ? capture.id : null),
    destroy() {
      if (destroyed) return;
      destroyed = true;
      endCapture();
      wrapper.removeEventListener('click', onClick);
      if (wrapper.parentNode === container) container.removeChild(wrapper);
    },
  };
}

export default { mountShortcutSettings, FIXED_EDITING_KEYS, FIXED_PRESENTATION_KEYS };
