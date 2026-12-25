/**
 * Formularly — accessibility layer for the calculator and app shell.
 *
 * Provides ARIA live announcements, a searchable keyboard-shortcut and command
 * overlay, focus trapping, roving tabindex helpers, reduced-motion handling,
 * shortcut labels for visible buttons and screen-reader descriptions for
 * typeset mathematics. UI widgets are created with DOM APIs and styled by
 * `app/styles/a11y.css` using the app's theme tokens.
 */

import {
  ShortcutRegistry, parseCombo, formatCombo, comboParts, toAriaKeyShortcut,
  isEditableTarget, createTypingKeyRouter, installCalculatorShortcuts,
  DEFAULT_CALCULATOR_SHORTCUTS, detectPlatform,
} from '../core/keyboard.js';
import { speakMath, astToSpeech, latexToSpeech, chemSpeech } from '../core/math-speech.js';

export {
  ShortcutRegistry, parseCombo, formatCombo, comboParts, toAriaKeyShortcut,
  isEditableTarget, createTypingKeyRouter, installCalculatorShortcuts,
  DEFAULT_CALCULATOR_SHORTCUTS, detectPlatform, speakMath, astToSpeech, latexToSpeech, chemSpeech,
};

const SVG_NS = 'http://www.w3.org/2000/svg';
const LIVE_STYLE = 'position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0;';

function h(doc, tag, attrs = {}, children = []) {
  const el = doc.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'text') el.textContent = value;
    else if (key === 'dataset') Object.assign(el.dataset, value);
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  for (const child of Array.isArray(children) ? children : [children]) {
    if (child == null) continue;
    el.appendChild(typeof child === 'string' ? doc.createTextNode(child) : child);
  }
  return el;
}

// ---------------------------------------------------------------------------
// Live announcements
// ---------------------------------------------------------------------------

/** Find or create the polite and assertive live regions used for announcements. */
export function ensureLiveRegions(doc = globalThis.document) {
  if (!doc || !doc.body) return null;
  const get = (id, attrs) => {
    let node = doc.getElementById(id);
    if (!node) {
      node = doc.createElement('div');
      node.id = id;
      node.setAttribute('style', LIVE_STYLE);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
      doc.body.appendChild(node);
    }
    return node;
  };
  return {
    polite: get('a11y-live-polite', { class: 'sr-only a11y-live', role: 'status', 'aria-live': 'polite', 'aria-atomic': 'true' }),
    assertive: get('a11y-live-assertive', { class: 'sr-only a11y-live', role: 'alert', 'aria-live': 'assertive', 'aria-atomic': 'true' }),
  };
}

/**
 * Screen-reader announcer backed by two live regions. Repeated identical
 * messages are re-announced by clearing the region and alternating an
 * invisible zero-width character.
 */
export class Announcer {
  constructor({ document: doc = globalThis.document, timeout = 0 } = {}) {
    this.document = doc || null;
    this.regions = doc && doc.body ? ensureLiveRegions(doc) : null;
    this.timeout = timeout;
    this._writeTimers = { polite: null, assertive: null };
    this._clearTimers = { polite: null, assertive: null };
    this._toggle = { polite: false, assertive: false };
  }

  announce(message, options = {}) {
    const text = String(message ?? '').trim();
    if (!text || !this.regions) return false;
    const politeness = options.politeness === 'assertive' ? 'assertive' : 'polite';
    const region = this.regions[politeness];
    clearTimeout(this._writeTimers[politeness]);
    clearTimeout(this._clearTimers[politeness]);
    const write = () => {
      this._writeTimers[politeness] = null;
      const toggle = this._toggle[politeness];
      region.textContent = '';
      region.textContent = toggle ? `${text}\u200b` : text;
      this._toggle[politeness] = !toggle;
    };
    if (region.textContent) {
      // Clear first, then write on a short delay so assistive tech sees a change.
      region.textContent = '';
      this._writeTimers[politeness] = setTimeout(write, 40);
    } else {
      write();
    }
    const timeout = options.timeout ?? this.timeout;
    if (timeout > 0) {
      this._clearTimers[politeness] = setTimeout(() => { region.textContent = ''; }, timeout + 40);
    }
    return true;
  }

  clear(politeness = null) {
    const keys = politeness ? [politeness] : ['polite', 'assertive'];
    for (const key of keys) {
      clearTimeout(this._writeTimers[key]);
      clearTimeout(this._clearTimers[key]);
      this._writeTimers[key] = null;
      this._clearTimers[key] = null;
      if (this.regions?.[key]) this.regions[key].textContent = '';
    }
  }

  destroy() {
    this.clear();
  }
}

let sharedAnnouncer = null;

/** Shared announcer for the current document. */
export function getAnnouncer(doc = globalThis.document) {
  if (!doc || !doc.body) return null;
  if (!sharedAnnouncer || sharedAnnouncer.document !== doc) sharedAnnouncer = new Announcer({ document: doc });
  return sharedAnnouncer;
}

/** Announce a message through the shared live regions. */
export function announce(message, options = {}) {
  const announcer = getAnnouncer();
  return announcer ? announcer.announce(message, options) : false;
}

/** Announce a calculator result or error with the appropriate urgency. */
export function announceOutcome(announcer, { ok = true, message = '', error = '' } = {}) {
  if (!announcer) return false;
  if (ok) return announcer.announce(`Result: ${message}`, { politeness: 'polite' });
  const detail = error || message || 'The calculation failed.';
  return announcer.announce(`Error: ${detail}`, { politeness: 'assertive' });
}

// ---------------------------------------------------------------------------
// Focus helpers
// ---------------------------------------------------------------------------

const FOCUSABLE_SELECTOR = [
  'a[href]', 'area[href]', 'button:not([disabled])', 'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])', 'textarea:not([disabled])', 'iframe', 'object', 'embed',
  'audio[controls]', 'video[controls]', '[contenteditable="true"]', '[tabindex]:not([tabindex="-1"])',
].join(',');

/** True when an element is visible and not disabled. */
export function isVisible(el) {
  if (!el || el.hidden === true || el.disabled === true) return false;
  if (typeof el.closest === 'function' && el.closest('[hidden]')) return false;
  const style = el.ownerDocument?.defaultView?.getComputedStyle?.(el);
  if (style && (style.display === 'none' || style.visibility === 'hidden')) return false;
  if (typeof el.checkVisibility === 'function') {
    try {
      if (!el.checkVisibility({ checkVisibilityCSS: true })) return false;
    } catch { /* older engines */ }
  }
  return true;
}

/** Focusable descendants of a container, in DOM order. */
export function getFocusable(container) {
  if (!container || typeof container.querySelectorAll !== 'function') return [];
  return [...container.querySelectorAll(FOCUSABLE_SELECTOR)].filter(el => isVisible(el) && el.tabIndex >= 0);
}

/**
 * Keep keyboard focus inside a container while it is open. Tab and Shift+Tab
 * wrap, Escape calls `onEscape`, and focus that escapes is pulled back in.
 * Returns `{ release({ restore }) }`.
 */
export function trapFocus(container, options = {}) {
  if (!container) throw new TypeError('trapFocus needs a container element.');
  const doc = container.ownerDocument || globalThis.document;
  const previous = doc.activeElement || null;
  const { onEscape = null, returnFocus = true } = options;
  const focusables = () => getFocusable(container);

  const onKeyDown = event => {
    if (event.key === 'Escape') {
      if (onEscape) {
        event.preventDefault();
        event.stopPropagation();
        onEscape(event);
      }
      return;
    }
    if (event.key !== 'Tab') return;
    const items = focusables();
    if (!items.length) {
      event.preventDefault();
      if (!container.hasAttribute('tabindex')) container.setAttribute('tabindex', '-1');
      container.focus?.();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    const active = doc.activeElement;
    if (!container.contains(active)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
      return;
    }
    if (event.shiftKey && active === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const onFocusIn = event => {
    if (!container.contains(event.target)) {
      const items = focusables();
      const target = items[0] || container;
      if (target === container && !container.hasAttribute('tabindex')) container.setAttribute('tabindex', '-1');
      target.focus?.();
    }
  };

  doc.addEventListener('keydown', onKeyDown, true);
  doc.addEventListener('focusin', onFocusIn, true);

  const initial = typeof options.initial === 'string' ? container.querySelector(options.initial) : options.initial;
  const target = initial || focusables()[0] || container;
  if (target && !container.contains(doc.activeElement)) {
    if (target === container && !container.hasAttribute('tabindex')) container.setAttribute('tabindex', '-1');
    target.focus?.();
  }

  let released = false;
  return {
    release({ restore = returnFocus } = {}) {
      if (released) return;
      released = true;
      doc.removeEventListener('keydown', onKeyDown, true);
      doc.removeEventListener('focusin', onFocusIn, true);
      if (restore && previous && typeof previous.focus === 'function' && doc.contains(previous)) previous.focus();
    },
    refresh() { /* focusables are queried on every key press */ },
  };
}

// ---------------------------------------------------------------------------
// Roving tabindex
// ---------------------------------------------------------------------------

/**
 * Roving tabindex for toolbars, tablists, keypads and grids. Only the active
 * item is in the tab order; arrow keys move focus and update the active item.
 * `onActivate(item, index, event)` fires for Enter and Space.
 */
export class RovingTabindex {
  constructor(container, options = {}) {
    if (!container) throw new TypeError('RovingTabindex needs a container element.');
    this.container = container;
    this.document = container.ownerDocument || globalThis.document;
    this.selector = options.selector || null;
    this.orientation = options.orientation || 'vertical';
    this.columns = Number(options.columns || 0);
    this.wrap = options.wrap !== false;
    this.onActivate = typeof options.onActivate === 'function' ? options.onActivate : null;
    this.onFocusChange = typeof options.onFocusChange === 'function' ? options.onFocusChange : null;
    this.items = options.items ? [...options.items] : this._query();
    this.index = Math.max(0, Math.min(Number(options.initialIndex ?? 0), Math.max(0, this.items.length - 1)));
    this._onKeyDown = this._onKeyDown.bind(this);
    this._onFocusIn = this._onFocusIn.bind(this);
    this.container.addEventListener('keydown', this._onKeyDown);
    this.container.addEventListener('focusin', this._onFocusIn);
    this._apply();
  }

  _query() {
    return this.selector ? [...this.container.querySelectorAll(this.selector)] : [...this.container.children];
  }

  setItems(items) {
    this.items = [...items];
    this.index = Math.max(0, Math.min(this.index, Math.max(0, this.items.length - 1)));
    this._apply();
  }

  refresh() { this.setItems(this._query()); }

  get current() { return this.items[this.index] || null; }

  focus(index = this.index, options = {}) {
    if (!this.items.length) return null;
    const len = this.items.length;
    let next = Number(index);
    if (!Number.isFinite(next)) next = 0;
    if (this.wrap) next = ((next % len) + len) % len;
    else next = Math.max(0, Math.min(next, len - 1));
    this.index = next;
    this._apply();
    if (options.focus !== false) this.items[next].focus();
    this.onFocusChange?.(this.items[next], next);
    return this.items[next];
  }

  _apply() {
    this.items.forEach((item, i) => {
      item.setAttribute('data-a11y-roving-item', '');
      item.tabIndex = i === this.index ? 0 : -1;
    });
  }

  _itemIndex(target) {
    return this.items.findIndex(item => item === target || item.contains?.(target));
  }

  _onFocusIn(event) {
    const idx = this._itemIndex(event.target);
    if (idx >= 0 && idx !== this.index) {
      this.index = idx;
      this._apply();
      this.onFocusChange?.(this.items[idx], idx);
    }
  }

  _onKeyDown(event) {
    const idx = this._itemIndex(event.target);
    if (idx < 0) return;
    const len = this.items.length;
    const cols = this.columns > 0 ? this.columns : len;
    const key = event.key;
    const horizontal = this.orientation === 'horizontal' || this.orientation === 'both' || this.orientation === 'grid';
    const vertical = this.orientation === 'vertical' || this.orientation === 'both' || this.orientation === 'grid';
    const rowStart = Math.floor(idx / cols) * cols;
    const rowEnd = Math.min(len - 1, rowStart + cols - 1);
    let next = null;

    if (key === 'ArrowRight' && horizontal) next = idx + 1;
    else if (key === 'ArrowLeft' && horizontal) next = idx - 1;
    else if (key === 'ArrowDown' && vertical) next = this.orientation === 'grid' ? idx + cols : idx + 1;
    else if (key === 'ArrowUp' && vertical) next = this.orientation === 'grid' ? idx - cols : idx - 1;
    else if (key === 'Home') next = this.orientation === 'grid' ? rowStart : 0;
    else if (key === 'End') next = this.orientation === 'grid' ? rowEnd : len - 1;
    else if (key === 'PageDown') next = this.orientation === 'grid' ? Math.min(len - 1, idx + cols) : len - 1;
    else if (key === 'PageUp') next = this.orientation === 'grid' ? Math.max(0, idx - cols) : 0;
    else if (key === 'Enter' || key === ' ') {
      if (this.onActivate) {
        event.preventDefault();
        this.onActivate(this.items[idx], idx, event);
      }
      return;
    }
    if (next == null) return;
    event.preventDefault();
    this.focus(next);
  }

  destroy() {
    this.container.removeEventListener('keydown', this._onKeyDown);
    this.container.removeEventListener('focusin', this._onFocusIn);
    for (const item of this.items) item.removeAttribute('data-a11y-roving-item');
  }
}

// ---------------------------------------------------------------------------
// Shortcut / command overlay
// ---------------------------------------------------------------------------

/**
 * Searchable modal listing registered shortcuts and commands. The list follows
 * the ARIA combobox + listbox pattern, traps focus while open and restores
 * focus to the opener on close.
 */
export class ShortcutOverlay {
  constructor({
    registry,
    document: doc = globalThis.document,
    id = 'a11y-shortcut-overlay',
    title = 'Keyboard shortcuts',
    placeholder = 'Search commands or shortcuts…',
    announcer = null,
    onRun = null,
    limit = 80,
  } = {}) {
    if (!registry) throw new TypeError('ShortcutOverlay requires a ShortcutRegistry.');
    if (!doc || !doc.body) throw new Error('ShortcutOverlay requires a document with a body.');
    this.registry = registry;
    this.document = doc;
    this.id = id;
    this.platform = registry.platform;
    this.defaultTitle = title;
    this.defaultPlaceholder = placeholder;
    this.announcer = announcer;
    this.onRun = typeof onRun === 'function' ? onRun : null;
    this.limit = limit;
    this._open = false;
    this._built = false;
    this._activeIndex = -1;
    this._entries = [];
    this._optionEls = [];
    this._trap = null;
    this._onKeyDown = this._onKeyDown.bind(this);
    this._onInput = this._onInput.bind(this);
    this._onListClick = this._onListClick.bind(this);
    this._onListMove = this._onListMove.bind(this);
  }

  _build() {
    if (this._built) return;
    const doc = this.document;
    const titleId = `${this.id}-title`;
    const helpId = `${this.id}-help`;
    const inputId = `${this.id}-search`;
    const listId = `${this.id}-list`;

    const closeBtn = h(doc, 'button', { type: 'button', class: 'btn secondary a11y-close', 'data-a11y-close': '', text: 'Close' });
    this.titleEl = h(doc, 'h2', { id: titleId, text: this.defaultTitle });
    this.subtitleEl = h(doc, 'p', {
      id: helpId,
      class: 'a11y-dialog-subtitle',
      text: 'Search commands by name or shortcut. Use the arrow keys to move through the list and Enter to run a command.',
    });
    const header = h(doc, 'header', { class: 'a11y-dialog-header' }, [
      h(doc, 'div', { class: 'a11y-dialog-heading' }, [this.titleEl, this.subtitleEl]),
      closeBtn,
    ]);

    this.input = h(doc, 'input', {
      id: inputId,
      class: 'a11y-search',
      type: 'search',
      placeholder: this.defaultPlaceholder,
      autocomplete: 'off',
      spellcheck: 'false',
      role: 'combobox',
      'aria-expanded': 'true',
      'aria-controls': listId,
      'aria-autocomplete': 'list',
      'aria-labelledby': `${titleId} ${helpId}`,
    });
    const searchRow = h(doc, 'div', { class: 'a11y-search-row' }, [
      h(doc, 'label', { class: 'sr-only', for: inputId, text: 'Search commands and shortcuts' }),
      this.input,
    ]);

    this.statusEl = h(doc, 'p', { class: 'a11y-status', role: 'status', 'aria-live': 'polite' });
    this.listEl = h(doc, 'ul', { id: listId, class: 'a11y-list', role: 'listbox', 'aria-labelledby': titleId });
    const footer = h(doc, 'footer', { class: 'a11y-dialog-footer' }, [
      h(doc, 'span', { class: 'a11y-footer-hint', text: 'Enter runs the selected command · Esc closes' }),
      h(doc, 'button', { type: 'button', class: 'btn secondary', 'data-a11y-close': '', text: 'Done' }),
    ]);
    this.dialog = h(doc, 'div', {
      class: 'a11y-dialog',
      role: 'dialog',
      'aria-modal': 'true',
      'aria-labelledby': titleId,
      'aria-describedby': helpId,
      tabindex: '-1',
    }, [header, searchRow, this.statusEl, this.listEl, footer]);

    this.backdrop = h(doc, 'div', { class: 'a11y-overlay', hidden: true, 'data-a11y-overlay': '' }, [this.dialog]);
    doc.body.appendChild(this.backdrop);

    this.backdrop.addEventListener('click', event => { if (event.target === this.backdrop) this.close(); });
    this.backdrop.addEventListener('mousedown', event => { if (event.target === this.backdrop) event.preventDefault(); });
    this.dialog.addEventListener('keydown', this._onKeyDown);
    this.input.addEventListener('input', this._onInput);
    this.listEl.addEventListener('click', this._onListClick);
    this.listEl.addEventListener('mousemove', this._onListMove);
    for (const btn of this.backdrop.querySelectorAll('[data-a11y-close]')) {
      btn.addEventListener('click', () => this.close());
    }
    this._built = true;
  }

  isOpen() { return this._open; }

  open(options = {}) {
    this._build();
    const doc = this.document;
    this.titleEl.textContent = options.title || this.defaultTitle;
    this.input.placeholder = options.placeholder || this.defaultPlaceholder;
    if (!this._open) {
      this.backdrop.hidden = false;
      this._open = true;
      doc.documentElement.classList.add('a11y-overlay-open');
      this.input.value = options.query || '';
      this._render();
      this._trap = trapFocus(this.dialog, {
        initial: this.input,
        onEscape: () => this.close(),
      });
      if (options.query) this.input.select?.();
    } else if (options.query !== undefined) {
      this.input.value = options.query;
      this._render();
    }
    return this;
  }

  close() {
    if (!this._open) return;
    this._open = false;
    this.backdrop.hidden = true;
    this.document.documentElement.classList.remove('a11y-overlay-open');
    const trap = this._trap;
    this._trap = null;
    trap?.release();
    this._activeIndex = -1;
  }

  toggle(options = {}) {
    if (this._open) this.close();
    else this.open(options);
    return this;
  }

  refresh() {
    if (this._open) this._render();
  }

  _render() {
    const entries = this.registry.search(this.input.value, { limit: this.limit });
    this._entries = entries;
    const list = this.listEl;
    list.textContent = '';
    let lastGroup = null;
    let groupList = null;
    entries.forEach((entry, index) => {
      if (entry.group !== lastGroup) {
        lastGroup = entry.group;
        const groupId = `${this.id}-group-${index}`;
        groupList = h(this.document, 'ul', { class: 'a11y-group-list', role: 'group', 'aria-labelledby': groupId });
        list.appendChild(h(this.document, 'li', { class: 'a11y-group-wrap', role: 'presentation' }, [
          h(this.document, 'div', { id: groupId, class: 'a11y-group', text: entry.group }),
          groupList,
        ]));
      }
      const optionId = `${this.id}-option-${index}`;
      const kbdWrap = h(this.document, 'span', { class: 'a11y-kbd-group', 'aria-hidden': 'true' });
      (entry.keysList || []).forEach((parts, comboIndex) => {
        if (comboIndex > 0) kbdWrap.appendChild(h(this.document, 'span', { class: 'a11y-or', text: 'or' }));
        const comboEl = h(this.document, 'span', { class: 'a11y-combo' });
        for (const part of parts) comboEl.appendChild(h(this.document, 'kbd', { text: part }));
        kbdWrap.appendChild(comboEl);
      });
      const option = h(this.document, 'li', {
        id: optionId,
        class: 'a11y-option',
        role: 'option',
        'aria-selected': 'false',
        'data-command-id': entry.id,
        'data-index': String(index),
      }, [
        h(this.document, 'span', { class: 'a11y-option-text' }, [
          h(this.document, 'span', { class: 'a11y-option-label', text: entry.label }),
          entry.description
            ? h(this.document, 'span', { class: 'a11y-option-desc', text: entry.description })
            : null,
        ]),
        kbdWrap,
      ]);
      (groupList || list).appendChild(option);
    });
    if (!entries.length) {
      list.appendChild(h(this.document, 'li', { class: 'a11y-empty', role: 'presentation', text: 'No commands match your search.' }));
    }
    this._optionEls = [...list.querySelectorAll('[role="option"]')];
    this._activeIndex = this._optionEls.length ? 0 : -1;
    this._syncActive(false);
    const count = entries.length;
    this.statusEl.textContent = count === 0 ? 'No matching commands' : count === 1 ? '1 command' : `${count} commands`;
  }

  _syncActive(scroll = false) {
    this._optionEls.forEach((el, i) => {
      const active = i === this._activeIndex;
      el.setAttribute('aria-selected', active ? 'true' : 'false');
      el.classList.toggle('is-active', active);
    });
    const activeEl = this._optionEls[this._activeIndex];
    if (activeEl) {
      this.input.setAttribute('aria-activedescendant', activeEl.id);
      if (scroll) activeEl.scrollIntoView?.({ block: 'nearest' });
    } else {
      this.input.removeAttribute('aria-activedescendant');
    }
  }

  _setActive(index, scroll = true) {
    const len = this._optionEls.length;
    if (!len) {
      this._activeIndex = -1;
      this._syncActive(false);
      return;
    }
    let next = index;
    if (next >= len) next = 0;
    if (next < 0) next = len - 1;
    this._activeIndex = next;
    this._syncActive(scroll);
  }

  _runEntry(entry) {
    if (!entry) return false;
    let handled = false;
    let failure = null;
    try {
      handled = this.registry.run(entry.id, { inEditable: false, source: 'palette' });
    } catch (error) {
      failure = error;
    }
    this.onRun?.(entry, handled);
    this.close();
    if (failure) {
      this.announcer?.announce(`Error: ${failure.message || failure}`, { politeness: 'assertive' });
      return false;
    }
    if (!handled && this.announcer) {
      this.announcer.announce(`${entry.label} is not available in the current context.`, { politeness: 'polite' });
    }
    return handled;
  }

  _runActive() {
    const entry = this._entries[this._activeIndex];
    if (!entry) return false;
    return this._runEntry(entry);
  }

  _onInput() {
    this._render();
  }

  _onKeyDown(event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      this.close();
      return;
    }
    if (['ArrowDown', 'ArrowUp', 'Home', 'End', 'PageDown', 'PageUp'].includes(event.key)) {
      if (!this._optionEls.length) return;
      event.preventDefault();
      const last = this._optionEls.length - 1;
      if (event.key === 'ArrowDown') this._setActive(this._activeIndex + 1);
      else if (event.key === 'ArrowUp') this._setActive(this._activeIndex - 1);
      else if (event.key === 'Home') this._setActive(0);
      else if (event.key === 'End') this._setActive(last);
      else if (event.key === 'PageDown') this._setActive(Math.min(last, this._activeIndex + 10));
      else this._setActive(Math.max(0, this._activeIndex - 10));
      return;
    }
    if (event.key === 'Enter') {
      const isSearch = event.target === this.input;
      const isOption = !!event.target.closest?.('[role="option"]');
      if (isSearch || isOption || event.target === this.dialog) {
        event.preventDefault();
        this._runActive();
      }
    }
  }

  _onListClick(event) {
    const option = event.target.closest?.('[role="option"]');
    if (!option) return;
    const index = Number(option.dataset.index);
    const entry = this._entries[index];
    if (entry) this._runEntry(entry);
  }

  _onListMove(event) {
    const option = event.target.closest?.('[role="option"]');
    if (!option) return;
    const index = Number(option.dataset.index);
    if (Number.isFinite(index) && index !== this._activeIndex) this._setActive(index, false);
  }

  destroy() {
    this.close();
    if (this._built && this.backdrop?.parentNode) this.backdrop.parentNode.removeChild(this.backdrop);
    this._built = false;
  }
}

// ---------------------------------------------------------------------------
// Labels, math descriptions, reduced motion, installation
// ---------------------------------------------------------------------------

/**
 * Add `aria-keyshortcuts`, a shortcut hint and a title suffix to elements
 * marked with `data-shortcut="<command id>"`.
 */
export function bindShortcutLabels(root = globalThis.document, registry, options = {}) {
  if (!root || !registry || typeof root.querySelectorAll !== 'function') return 0;
  const attribute = options.attribute || 'data-shortcut';
  const hint = options.hint !== false;
  const doc = root.ownerDocument || root;
  const elements = [...root.querySelectorAll(`[${attribute}]`)];
  if (root.getAttribute?.(attribute)) elements.unshift(root);
  let count = 0;
  for (const el of elements) {
    const id = el.getAttribute(attribute);
    const entry = registry.get(id);
    if (!entry) continue;
    const desc = registry.describe(entry);
    el.setAttribute('aria-keyshortcuts', desc.ariaKeyshortcuts);
    if (hint) {
      let kbd = [...el.children].find(child => child.classList?.contains('a11y-key-hint'));
      if (!kbd) {
        kbd = doc.createElement('kbd');
        kbd.className = 'a11y-key-hint';
        kbd.setAttribute('aria-hidden', 'true');
        el.appendChild(kbd);
      }
      kbd.textContent = desc.combo;
    }
    const title = el.getAttribute('title');
    if (title && !title.includes(`(${desc.combo})`)) el.setAttribute('title', `${title} (${desc.combo})`);
    count++;
  }
  return count;
}

/**
 * Give a rendered maths element a spoken label. For SVG output the label is
 * mirrored into `<title>` and `<desc>`; existing labels are kept when no
 * source (AST, LaTeX or `data-latex`) is available.
 */
export function decorateMathElement(el, { ast = null, latex = null, label = null, description = null } = {}) {
  if (!el) return '';
  const source = ast ?? latex ?? el.getAttribute?.('data-latex') ?? null;
  const spoken = label || (source != null ? speakMath(source) : '') || el.getAttribute?.('aria-label') || 'Mathematical expression';
  el.setAttribute('role', 'img');
  el.setAttribute('aria-label', spoken);
  const doc = el.ownerDocument;
  if (doc && String(el.tagName || '').toLowerCase() === 'svg') {
    const findChild = tag => [...(el.children || [])].find(child => String(child.tagName || '').toLowerCase() === tag) || null;
    let title = findChild('title');
    if (!title) {
      title = doc.createElementNS(SVG_NS, 'title');
      el.insertBefore(title, el.firstChild);
    }
    title.textContent = spoken;
    let desc = findChild('desc');
    if (!desc) {
      desc = doc.createElementNS(SVG_NS, 'desc');
      el.insertBefore(desc, title.nextSibling);
    }
    desc.textContent = description || spoken;
  }
  return spoken;
}

/** Re-label every rendered equation below `root` from its `data-latex` or `data-math-latex`. */
export function labelMathElements(root = globalThis.document, selector = 'svg.eqe-svg[data-latex], [data-math-latex]') {
  if (!root || typeof root.querySelectorAll !== 'function') return 0;
  let count = 0;
  for (const el of root.querySelectorAll(selector)) {
    const latex = el.getAttribute('data-math-latex') || el.getAttribute('data-latex');
    if (!latex) continue;
    let ast = null;
    const astText = el.getAttribute('data-math-ast');
    if (astText) {
      try { ast = JSON.parse(astText); } catch { /* keep LaTeX */ }
    }
    const spoken = ast ? speakMath(ast) : speakMath(latex);
    if (!spoken) continue;
    decorateMathElement(el, { label: spoken, latex });
    count++;
  }
  return count;
}

/**
 * Reduced-motion preference that follows the system setting until the user
 * makes an explicit choice. Mirrors the app's `data-motion="reduce"` attribute
 * on the root element and persists an explicit choice in localStorage.
 */
export function initReducedMotion({
  document: doc = globalThis.document,
  window: win = globalThis.window,
  storageKey = 'formularly.reduceMotion',
  respectSystem = true,
} = {}) {
  if (!doc) return null;
  const root = doc.documentElement;
  const media = win && typeof win.matchMedia === 'function' ? win.matchMedia('(prefers-reduced-motion: reduce)') : null;
  const listeners = new Set();
  let explicit = null;
  try {
    const stored = win?.localStorage?.getItem(storageKey);
    if (stored === 'true') explicit = true;
    else if (stored === 'false') explicit = false;
  } catch { /* storage unavailable */ }
  let system = !!media?.matches;

  const effective = () => (respectSystem ? (explicit ?? system) : !!explicit);
  const apply = () => {
    const reduced = effective();
    if (reduced) {
      root.setAttribute('data-motion', 'reduce');
      root.setAttribute('data-reduce-motion', 'true');
    } else {
      root.removeAttribute('data-motion');
      root.removeAttribute('data-reduce-motion');
    }
    return reduced;
  };
  const notify = () => {
    for (const fn of [...listeners]) {
      try { fn(state); } catch { /* listener errors must not break the UI */ }
    }
  };

  const state = {
    get reduced() { return effective(); },
    get preference() { return explicit; },
    get system() { return system; },
    set(value) {
      explicit = value === null || value === undefined ? null : !!value;
      try {
        if (explicit === null) win?.localStorage?.removeItem(storageKey);
        else win?.localStorage?.setItem(storageKey, String(explicit));
      } catch { /* storage unavailable */ }
      apply();
      notify();
      return effective();
    },
    toggle() { return state.set(!effective()); },
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    refresh() {
      system = !!media?.matches;
      apply();
      notify();
      return effective();
    },
    destroy() {
      listeners.clear();
      if (media) {
        if (typeof media.removeEventListener === 'function') media.removeEventListener('change', onMedia);
        else media.removeListener?.(onMedia);
      }
      win?.removeEventListener?.('storage', onStorage);
    },
  };

  const onMedia = () => {
    system = !!media?.matches;
    apply();
    notify();
  };
  const onStorage = event => {
    if (event.key !== storageKey) return;
    explicit = event.newValue === 'true' ? true : event.newValue === 'false' ? false : null;
    apply();
    notify();
  };
  if (media) {
    if (typeof media.addEventListener === 'function') media.addEventListener('change', onMedia);
    else media.addListener?.(onMedia);
  }
  win?.addEventListener?.('storage', onStorage);
  apply();
  return state;
}

/**
 * Install the accessibility layer in one call: live announcer, shortcut
 * overlay, registry listener, help/palette hotkeys and reduced-motion sync.
 */
export function installA11yLayer({
  registry = new ShortcutRegistry(),
  document: doc = globalThis.document,
  target = doc,
  capture = true,
  context = null,
  attach = true,
  helpCombos = ['F1', '?'],
  paletteCombos = ['Mod+/'],
  helpTitle = 'Keyboard shortcuts',
  paletteTitle = 'Command palette',
  includeHelpCommands = true,
  reducedMotion = true,
  reducedMotionOptions = {},
} = {}) {
  if (!doc) throw new Error('installA11yLayer requires a document.');
  const announcer = new Announcer({ document: doc });
  sharedAnnouncer = announcer;
  const overlay = new ShortcutOverlay({ registry, document: doc, announcer });
  const disposers = [];
  let detach = null;

  if (attach && target && typeof target.addEventListener === 'function') {
    detach = registry.attach(target, { capture, context });
  }

  const openHelp = (query = '') => {
    overlay.open({ title: helpTitle, placeholder: 'Search shortcuts…', query });
    return overlay;
  };
  const openPalette = (query = '') => {
    overlay.open({ title: paletteTitle, placeholder: 'Type a command name or shortcut…', query });
    return overlay;
  };

  if (includeHelpCommands) {
    if (helpCombos && helpCombos.length) {
      disposers.push(registry.register(helpCombos, () => { openHelp(); return true; }, {
        id: 'a11y.help',
        label: 'Show keyboard shortcuts',
        description: 'Open the searchable list of every keyboard shortcut.',
        group: 'Accessibility',
        scope: 'global',
        order: 1,
        preventDefault: true,
      }));
    }
    if (paletteCombos && paletteCombos.length) {
      disposers.push(registry.register(paletteCombos, () => { openPalette(); return true; }, {
        id: 'a11y.palette',
        label: 'Open command palette',
        description: 'Search and run any command from the keyboard.',
        group: 'Accessibility',
        scope: 'global',
        order: 2,
        preventDefault: true,
      }));
    }
  }

  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  const motion = reducedMotion && win ? initReducedMotion({ document: doc, window: win, ...reducedMotionOptions }) : null;

  return {
    registry,
    announcer,
    overlay,
    reducedMotion: motion,
    openHelp,
    openPalette,
    close: () => overlay.close(),
    announce: (message, options) => announcer.announce(message, options),
    destroy() {
      for (const off of disposers.splice(0)) {
        try { off(); } catch { /* ignore */ }
      }
      if (detach) { detach(); detach = null; }
      overlay.destroy();
      motion?.destroy();
      if (sharedAnnouncer === announcer) sharedAnnouncer = null;
    },
  };
}
