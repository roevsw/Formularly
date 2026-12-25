/**
 * Framework-free accessible keypad component.
 *
 * `renderKeypadHTML` is a pure string renderer usable for server-side output
 * and tests. `createKeypad` mounts the keypad into a DOM element, wires
 * pointer, touch and physical-keyboard activation, manages roving focus and
 * mode updates, and announces mode changes through a polite live region.
 *
 * The markup uses standard ARIA patterns: a region wrapping a mode group, a
 * tablist with a tabpanel per keypad page, and buttons with explicit
 * accessible names and roving tabindex inside each page grid.
 */

import {
  createModeStore, createModeState, normalizeModes, getModeDefinition, modeValueLabel,
} from './modes.js';
import {
  KEYPAD, getKeyLabel, getKeyAriaLabel, isDynamicModeKey, pageCells, resolveKey,
} from './keypad.js';
import {
  formatShortcuts, matchKeyboardEvent, detectPlatform, primaryModifierFor,
} from './keyboard.js';

const ESCAPES = Object.freeze({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' });

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => ESCAPES[ch]);
}

function findPage(keypad, id) {
  const page = (keypad.pages || []).find(entry => entry.id === id);
  if (!page) throw new Error(`Unknown keypad page: ${String(id)}`);
  return page;
}

function lookupKey(keypad, id) {
  const key = keypad.keys ? keypad.keys[id] : undefined;
  if (!key) throw new Error(`Unknown keypad key: ${String(id)}`);
  return key;
}

function resolveModes(modes) {
  return modes ? normalizeModes(modes) : createModeState();
}

function escapeSelectorValue(value) {
  return String(value).replace(/["\\]/g, '\\$&');
}

export function keyTitle(key, modes, options = {}) {
  const aria = getKeyAriaLabel(key, modes);
  const shortcut = formatShortcuts(key.shortcuts, options);
  return shortcut ? `${aria} (${shortcut})` : aria;
}

export function keyClasses(key) {
  const classes = ['calc-key', `calc-key--${key.kind}`];
  if (key.variant) classes.push(`calc-key--${key.variant}`);
  if (isDynamicModeKey(key)) classes.push('calc-key--dynamic-mode');
  if (key.modeId && key.modeValue !== undefined) classes.push('calc-key--preset');
  return classes;
}

function shortcutAttributes(key, modes, options) {
  const label = getKeyLabel(key, modes);
  const aria = getKeyAriaLabel(key, modes);
  const title = keyTitle(key, modes, options);
  return { label, aria, title };
}

export function renderKeyButton(key, options = {}) {
  const modes = resolveModes(options.modes);
  const platform = options.platform || 'win';
  const span = Math.max(1, Number(options.span) || 1);
  const tabIndex = options.tabIndex === 0 ? 0 : -1;
  const { label, aria, title } = shortcutAttributes(key, modes, { platform });
  const classes = keyClasses(key);
  const attrs = [
    'type="button"',
    `class="${escapeHtml(classes.join(' '))}"`,
    `data-key-id="${escapeHtml(key.id)}"`,
    `data-kind="${escapeHtml(key.kind)}"`,
    `data-group="${escapeHtml(key.group || key.kind)}"`,
    `data-row="${Number(options.row) || 0}"`,
    `data-col="${Number(options.col) || 0}"`,
  ];
  if (key.modeId) attrs.push(`data-mode-id="${escapeHtml(key.modeId)}"`);
  if (key.modeId && key.modeValue !== undefined) {
    attrs.push(`data-mode-preset="true"`);
    attrs.push(`aria-pressed="${String(modes[key.modeId] === key.modeValue)}"`);
  }
  if (span > 1) attrs.push(`style="grid-column: span ${span}"`);
  attrs.push(`aria-label="${escapeHtml(aria)}"`);
  attrs.push(`title="${escapeHtml(title)}"`);
  attrs.push(`tabindex="${tabIndex}"`);
  return `<button ${attrs.join(' ')}>${escapeHtml(label)}</button>`;
}

export function renderModeBar(options = {}) {
  const keypad = options.keypad || KEYPAD;
  const modes = resolveModes(options.modes);
  const platform = options.platform || 'win';
  const ids = keypad.modeBar || [];
  if (!ids.length) return '';
  const buttons = ids.map(id => {
    const key = lookupKey(keypad, id);
    const { label, aria, title } = shortcutAttributes(key, modes, { platform });
    return `<button type="button" class="calc-mode-key" data-key-id="${escapeHtml(key.id)}" data-mode-key="${escapeHtml(key.modeId)}" aria-label="${escapeHtml(aria)}" title="${escapeHtml(title)}">${escapeHtml(label)}</button>`;
  }).join('');
  return `<div class="calc-modebar" role="group" aria-label="Calculator modes">${buttons}</div>`;
}

export function renderTabs(options = {}) {
  const keypad = options.keypad || KEYPAD;
  const page = typeof options.page === 'string' ? findPage(keypad, options.page) : options.page;
  const activeId = page?.id;
  const idPrefix = options.idPrefix || 'fcalc';
  const tabs = keypad.pages.map(entry => {
    const selected = entry.id === activeId;
    const tabId = `${idPrefix}-tab-${entry.id}`;
    const panelId = `${idPrefix}-panel-${entry.id}`;
    return `<button type="button" class="calc-tab" role="tab" id="${escapeHtml(tabId)}" data-page="${escapeHtml(entry.id)}" aria-controls="${escapeHtml(panelId)}" aria-selected="${selected}" tabindex="${selected ? 0 : -1}">${escapeHtml(entry.title)}</button>`;
  }).join('');
  return `<div class="calc-tabs" role="tablist" aria-label="Keypad pages">${tabs}</div>`;
}

export function renderGrid(options = {}) {
  const keypad = options.keypad || KEYPAD;
  const page = typeof options.page === 'string' ? findPage(keypad, options.page) : options.page;
  if (!page) throw new TypeError('renderGrid expects a keypad page.');
  const modes = resolveModes(options.modes);
  const platform = options.platform || 'win';
  const cells = pageCells(page);
  const requestedFocus = options.focusKeyId;
  const focusKeyId = requestedFocus && cells.some(cell => cell.keyId === requestedFocus)
    ? requestedFocus
    : (cells[0]?.keyId || null);
  const buttons = cells.map(cell => {
    const key = lookupKey(keypad, cell.keyId);
    return renderKeyButton(key, {
      modes,
      platform,
      row: cell.row,
      col: cell.col,
      span: cell.span,
      tabIndex: cell.keyId === focusKeyId ? 0 : -1,
    });
  }).join('');
  const columns = page.columns || 6;
  return `<div class="calc-grid" role="group" aria-label="${escapeHtml(page.title)} keys" style="--calc-cols:${Number(columns) || 6}">${buttons}</div>`;
}

export function renderPanel(options = {}) {
  const keypad = options.keypad || KEYPAD;
  const page = typeof options.page === 'string' ? findPage(keypad, options.page) : options.page;
  if (!page) throw new TypeError('renderPanel expects a keypad page.');
  const idPrefix = options.idPrefix || 'fcalc';
  const panelId = `${idPrefix}-panel-${page.id}`;
  const tabId = `${idPrefix}-tab-${page.id}`;
  return `<div class="calc-panel" role="tabpanel" id="${escapeHtml(panelId)}" aria-labelledby="${escapeHtml(tabId)}" data-page-panel="${escapeHtml(page.id)}">${renderGrid(options)}</div>`;
}

/**
 * Render the complete keypad as an HTML string.
 * Options: keypad, modes, page, platform, idPrefix, showModeBar, showTabs,
 * focusKeyId, liveRegion, ariaLabel.
 */
export function renderKeypadHTML(options = {}) {
  const keypad = options.keypad || KEYPAD;
  const modes = resolveModes(options.modes);
  const platform = options.platform || 'win';
  const page = findPage(keypad, options.page || keypad.pages[0].id);
  const idPrefix = options.idPrefix || 'fcalc';
  const showModeBar = options.showModeBar !== false;
  const showTabs = options.showTabs !== false;
  const cells = pageCells(page);
  const requestedFocus = options.focusKeyId;
  const focusKeyId = requestedFocus && cells.some(cell => cell.keyId === requestedFocus)
    ? requestedFocus
    : (cells[0]?.keyId || null);
  const modeBar = showModeBar ? renderModeBar({ keypad, modes, platform }) : '';
  const tabs = showTabs ? renderTabs({ keypad, page, idPrefix }) : '';
  const panel = renderPanel({ keypad, page, modes, platform, idPrefix, focusKeyId });
  const live = options.liveRegion === false
    ? ''
    : '<div class="calc-live calc-sr-only" role="status" aria-live="polite" aria-atomic="true"></div>';
  const ariaLabel = options.ariaLabel || keypad.title || 'Scientific calculator keypad';
  return `<div class="calc-keypad" role="region" aria-label="${escapeHtml(ariaLabel)}" data-active-page="${escapeHtml(page.id)}">${modeBar}<div class="calc-pages">${tabs}${panel}</div>${live}</div>`;
}

/** Compute the next key id for an arrow or Home/End key inside a page grid. */
export function navigationTarget(pageOrId, keyId, key) {
  const page = typeof pageOrId === 'string' ? findPage(KEYPAD, pageOrId) : pageOrId;
  if (!page) return null;
  const cells = pageCells(page);
  const index = cells.findIndex(cell => cell.keyId === keyId);
  if (index < 0) return null;
  const current = cells[index];
  if (key === 'ArrowRight') return cells[(index + 1) % cells.length]?.keyId ?? null;
  if (key === 'ArrowLeft') return cells[(index - 1 + cells.length) % cells.length]?.keyId ?? null;
  if (key === 'Home') {
    const row = cells.filter(cell => cell.row === current.row);
    return row[0]?.keyId ?? null;
  }
  if (key === 'End') {
    const row = cells.filter(cell => cell.row === current.row);
    return row[row.length - 1]?.keyId ?? null;
  }
  if (key === 'ArrowDown' || key === 'ArrowUp') {
    const rows = [...new Set(cells.map(cell => cell.row))].sort((a, b) => a - b);
    const rowIndex = rows.indexOf(current.row);
    const targetRowIndex = key === 'ArrowDown' ? rowIndex + 1 : rowIndex - 1;
    if (targetRowIndex < 0 || targetRowIndex >= rows.length) return null;
    const targetRow = rows[targetRowIndex];
    const currentStart = current.col;
    const currentEnd = current.col + current.span - 1;
    let best = null;
    let bestDistance = Infinity;
    for (const candidate of cells) {
      if (candidate.row !== targetRow) continue;
      const candidateStart = candidate.col;
      const candidateEnd = candidate.col + candidate.span - 1;
      let distance = 0;
      if (currentStart > candidateEnd) distance = currentStart - candidateEnd;
      else if (candidateStart > currentEnd) distance = candidateStart - currentEnd;
      if (distance < bestDistance) {
        bestDistance = distance;
        best = candidate;
      }
    }
    return best?.keyId ?? null;
  }
  return null;
}

/** Next tab id for Left/Right arrow navigation in the page tablist. */
export function nextTabId(keypad, currentPageId, direction) {
  const ids = (keypad.pages || []).map(page => page.id);
  const index = ids.indexOf(currentPageId);
  if (index < 0 || ids.length === 0) return null;
  const step = direction < 0 ? -1 : 1;
  return ids[(index + step + ids.length) % ids.length];
}

function isHiddenElement(element) {
  if (!element) return true;
  if (element.hidden) return true;
  if (typeof element.getClientRects === 'function') {
    try {
      if (element.getClientRects().length === 0) return true;
    } catch {
      // A detached or exotic node behaves as hidden for shortcut purposes.
      return true;
    }
  }
  return false;
}

/**
 * Mount the keypad into `options.container`.
 *
 * Options:
 *   - container: Element or selector (required)
 *   - store: mode store from modes.js (optional; a persisted store is created)
 *   - keypad: keypad definition (defaults to KEYPAD)
 *   - page: initial page id (defaults to the first page)
 *   - platform: 'win' | 'mac' | 'linux' (auto-detected when omitted)
 *   - primaryModifier: 'Ctrl' | 'Meta' (derived from platform when omitted)
 *   - onKey(key, detail), onAction(action, key, detail), onModeChange(change, key, detail)
 *   - keyboard: false to disable physical-keyboard shortcuts
 *   - keyboardTarget: EventTarget for shortcuts (defaults to the document)
 *   - allowInEditable: true to keep plain-letter shortcuts active inside inputs
 *   - persist: false to keep mode changes in memory only
 *   - document: document to use (defaults to the container's ownerDocument)
 */
export function createKeypad(options = {}) {
  const doc = options.document
    || (options.container && options.container.ownerDocument)
    || (typeof document !== 'undefined' ? document : null);
  if (!doc) throw new Error('createKeypad requires a browser document or options.document.');
  let container = options.container;
  if (typeof container === 'string') container = doc.querySelector(container);
  if (!container || typeof container.appendChild !== 'function') {
    throw new TypeError('createKeypad requires a container element or selector.');
  }
  const keypad = options.keypad || KEYPAD;
  const platform = options.platform || detectPlatform();
  const primaryModifier = options.primaryModifier || primaryModifierFor(platform);
  const idPrefix = options.idPrefix || 'fcalc';
  const showModeBar = options.showModeBar !== false;
  const showTabs = options.showTabs !== false;
  const store = options.store || createModeStore(options.modes ?? null, {
    storage: options.storage,
    storageKey: options.storageKey,
    persist: options.persist,
  });

  let pageId = findPage(keypad, options.page || keypad.pages[0].id).id;
  let focusKeyId = pageCells(findPage(keypad, pageId))[0]?.keyId || null;

  container.innerHTML = '';
  const host = doc.createElement('div');
  host.className = 'calc-keypad-host';
  container.appendChild(host);
  const liveEl = doc.createElement('div');
  liveEl.className = 'calc-live calc-sr-only';
  liveEl.setAttribute('role', 'status');
  liveEl.setAttribute('aria-live', 'polite');
  liveEl.setAttribute('aria-atomic', 'true');
  container.appendChild(liveEl);

  function queryRoot() {
    return host.querySelector('.calc-keypad') || host;
  }

  function rememberFocus() {
    const active = doc.activeElement;
    if (!active || !container.contains(active)) return null;
    if (active.dataset && active.dataset.keyId) return { keyId: active.dataset.keyId };
    if (active.dataset && active.dataset.page) return { page: active.dataset.page };
    return null;
  }

  function restoreFocus(descriptor) {
    if (!descriptor) return;
    const root = queryRoot();
    let target = null;
    if (descriptor.keyId) {
      target = root.querySelector(`[data-key-id="${escapeSelectorValue(descriptor.keyId)}"]`);
    } else if (descriptor.page) {
      target = root.querySelector(`[role="tab"][data-page="${escapeSelectorValue(descriptor.page)}"]`);
    }
    if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
  }

  function render(capture = true) {
    const descriptor = capture ? rememberFocus() : null;
    host.innerHTML = renderKeypadHTML({
      keypad,
      modes: store.get(),
      page: pageId,
      platform,
      idPrefix,
      showModeBar,
      showTabs,
      focusKeyId,
      liveRegion: false,
      ariaLabel: options.ariaLabel,
    });
    if (descriptor) restoreFocus(descriptor);
  }

  function announce(message) {
    if (!message) return;
    liveEl.textContent = '';
    liveEl.textContent = message;
  }

  function focusKey(keyId) {
    focusKeyId = keyId;
    const root = queryRoot();
    const buttons = [...root.querySelectorAll('.calc-grid [data-key-id]')];
    for (const button of buttons) button.tabIndex = button.dataset.keyId === keyId ? 0 : -1;
    const target = buttons.find(button => button.dataset.keyId === keyId);
    if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
  }

  function pressKey(keyId, meta = {}) {
    const key = lookupKey(keypad, keyId);
    const resolved = resolveKey(key);
    const source = meta.source || 'pointer';
    let modeChange = null;
    if (resolved.type === 'mode') {
      const previous = store.getMode(resolved.modeId);
      if (resolved.action === 'cycle') store.cycle(resolved.modeId);
      else if (resolved.action === 'toggle') store.toggle(resolved.modeId);
      else if (resolved.action === 'set') store.set(resolved.modeId, resolved.value);
      const value = store.getMode(resolved.modeId);
      if (value !== previous) {
        modeChange = { id: resolved.modeId, previous, value };
        const def = getModeDefinition(resolved.modeId);
        announce(`${def.label}: ${modeValueLabel(resolved.modeId, value)}`);
      } else if (source === 'keyboard') {
        announce(getKeyAriaLabel(key, store.get()));
      }
    } else if (source === 'keyboard') {
      announce(getKeyAriaLabel(key, store.get()));
    }
    const detail = {
      source,
      event: meta.event || null,
      combo: meta.combo || null,
      resolved,
      modeChange,
    };
    if (typeof options.onKey === 'function') options.onKey(key, detail);
    if (resolved.type === 'action' && typeof options.onAction === 'function') {
      options.onAction(resolved.action, key, detail);
    }
    if (resolved.type === 'mode' && typeof options.onModeChange === 'function') {
      options.onModeChange(modeChange, key, detail);
    }
    return detail;
  }

  function setPage(nextPageId, { focus = 'tab' } = {}) {
    const page = findPage(keypad, nextPageId);
    if (page.id === pageId) return;
    pageId = page.id;
    focusKeyId = pageCells(page)[0]?.keyId || null;
    render(false);
    if (focus === 'tab') {
      const tab = queryRoot().querySelector(`[role="tab"][data-page="${escapeSelectorValue(pageId)}"]`);
      if (tab && typeof tab.focus === 'function') tab.focus({ preventScroll: true });
    } else if (focus === 'key' && focusKeyId) {
      focusKey(focusKeyId);
    }
  }

  function onClick(event) {
    const target = event.target && typeof event.target.closest === 'function' ? event.target : null;
    if (!target) return;
    const tab = target.closest('[role="tab"][data-page]');
    if (tab && host.contains(tab)) {
      const nextPage = tab.dataset.page;
      if (nextPage && nextPage !== pageId) setPage(nextPage, { focus: 'tab' });
      return;
    }
    const button = target.closest('[data-key-id]');
    if (button && host.contains(button)) {
      pressKey(button.dataset.keyId, { source: 'pointer', event });
    }
  }

  function onKeyDown(event) {
    const target = event.target;
    if (!target || typeof target.closest !== 'function') return;
    const tab = target.closest('[role="tab"][data-page]');
    if (tab && host.contains(tab)) {
      let next = null;
      if (event.key === 'ArrowRight') next = nextTabId(keypad, pageId, 1);
      else if (event.key === 'ArrowLeft') next = nextTabId(keypad, pageId, -1);
      else if (event.key === 'Home') next = keypad.pages[0].id;
      else if (event.key === 'End') next = keypad.pages[keypad.pages.length - 1].id;
      if (next && next !== pageId) {
        event.preventDefault();
        setPage(next, { focus: 'tab' });
      }
      return;
    }
    const button = target.closest('.calc-grid [data-key-id]');
    if (button && host.contains(button)) {
      if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) {
        const next = navigationTarget(findPage(keypad, pageId), button.dataset.keyId, event.key);
        if (next) {
          event.preventDefault();
          focusKey(next);
        }
      }
    }
  }

  function onFocusIn(event) {
    const target = event.target;
    const button = target && typeof target.closest === 'function' ? target.closest('.calc-grid [data-key-id]') : null;
    if (!button || !host.contains(button)) return;
    focusKeyId = button.dataset.keyId;
    for (const entry of host.querySelectorAll('.calc-grid [data-key-id]')) {
      entry.tabIndex = entry.dataset.keyId === focusKeyId ? 0 : -1;
    }
  }

  const unsubscribe = store.subscribe(() => render(true));
  container.addEventListener('click', onClick);
  container.addEventListener('keydown', onKeyDown);
  container.addEventListener('focusin', onFocusIn);

  let keyboardTarget = null;
  let onDocumentKeyDown = null;
  if (options.keyboard !== false) {
    keyboardTarget = options.keyboardTarget || doc;
    onDocumentKeyDown = event => {
      if (event.defaultPrevented) return;
      if (isHiddenElement(container)) return;
      const match = matchKeyboardEvent(event, keypad, {
        primaryModifier,
        allowInEditable: Boolean(options.allowInEditable),
      });
      if (!match) return;
      if (match.preventDefault && typeof event.preventDefault === 'function') event.preventDefault();
      pressKey(match.key.id, { source: 'keyboard', combo: match.combo, event });
    };
    keyboardTarget.addEventListener('keydown', onDocumentKeyDown);
  }

  render(false);

  function destroy() {
    unsubscribe();
    container.removeEventListener('click', onClick);
    container.removeEventListener('keydown', onKeyDown);
    container.removeEventListener('focusin', onFocusIn);
    if (keyboardTarget && onDocumentKeyDown) keyboardTarget.removeEventListener('keydown', onDocumentKeyDown);
    container.innerHTML = '';
  }

  return {
    element: container,
    host,
    keypad,
    store,
    platform,
    primaryModifier,
    get page() { return pageId; },
    get modes() { return store.get(); },
    pressKey,
    setPage,
    refresh() { render(true); },
    focus() {
      const root = queryRoot();
      const target = root.querySelector('[role="tab"][aria-selected="true"]') || root.querySelector('.calc-grid [data-key-id]');
      if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
    },
    announce,
    destroy,
  };
}
