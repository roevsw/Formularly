/**
 * Formularly — menu bar widget.
 *
 * Renders a desktop-style menu bar from a list of menu definitions. Menus and
 * items can be static or evaluated when a menu opens, so checked state, the
 * list of open documents and submenu contents always reflect the current
 * document. The widget is keyboard accessible (arrow keys, Enter, Escape,
 * Home/End and first-letter search) and works in any document.
 */

const SUBMENU_ARROW = '▸';
const CHECK_MARK = '✓';
const RADIO_DOT = '•';

function safeCall(fn, fallback) {
  try {
    const value = typeof fn === 'function' ? fn() : fn;
    return value === undefined ? fallback : value;
  } catch {
    return fallback;
  }
}

export class MenuBar {
  constructor({
    container,
    document = container?.ownerDocument || globalThis.document,
    window = document?.defaultView || globalThis.window,
    resolveShortcut = null,
    runCommand = null,
    onError = null,
  } = {}) {
    if (!container) throw new TypeError('MenuBar needs a container element.');
    this.container = container;
    this.document = document;
    this.window = window;
    this.resolveShortcut = resolveShortcut;
    this.runCommand = runCommand;
    this.onError = onError;
    this._menuDefs = [];
    this._menus = [];
    this._commands = new Map();
    this._entryData = new WeakMap();
    this._popups = [];
    this._openId = null;
    this._hoverOpenedId = null;
    this._listeners = [];
    this._openListeners = [];
    this._mounted = false;
  }

  // -------------------------------------------------------------------------
  // Menu registry
  // -------------------------------------------------------------------------
  registerMenu(definition) {
    if (!definition || !definition.id || !definition.label) throw new TypeError('A menu needs an id and a label.');
    const existing = this._menuDefs.findIndex(menu => menu.id === definition.id);
    const entry = {
      id: String(definition.id),
      label: String(definition.label),
      order: Number.isFinite(Number(definition.order)) ? Number(definition.order) : 50,
      items: definition.items ?? [],
      sequence: existing >= 0 ? this._menuDefs[existing].sequence : this._menuDefs.length,
    };
    if (existing >= 0) this._menuDefs[existing] = entry;
    else this._menuDefs.push(entry);
    this._menus = [...this._menuDefs].sort((a, b) => a.order - b.order || a.sequence - b.sequence);
    if (this._mounted) {
      const wasOpen = this._openId;
      this.renderTop();
      if (wasOpen && this._menus.some(menu => menu.id === wasOpen)) this.open(wasOpen, { focusFirst: false });
    }
    return this;
  }

  unregisterMenu(id) {
    const index = this._menuDefs.findIndex(menu => menu.id === id);
    if (index < 0) return false;
    this._menuDefs.splice(index, 1);
    this._menus = this._menus.filter(menu => menu.id !== id);
    if (this._openId === id) this.close();
    if (this._mounted) this.renderTop();
    return true;
  }

  registerCommand(id, handler) {
    if (typeof handler !== 'function') throw new TypeError('A command handler must be a function.');
    this._commands.set(String(id), handler);
    return () => this._commands.delete(String(id));
  }

  hasMenu(id) { return this._menus.some(menu => menu.id === id); }
  menuIds() { return this._menus.map(menu => menu.id); }
  isOpen() { return this._openId != null; }
  openMenuId() { return this._openId; }

  // -------------------------------------------------------------------------
  // Mounting and top-level rendering
  // -------------------------------------------------------------------------
  mount() {
    if (this._mounted) return this;
    this._mounted = true;
    this.container.classList.add('menubar');
    this.container.setAttribute('role', 'menubar');
    if (!this.container.getAttribute('aria-label')) this.container.setAttribute('aria-label', 'Application menu');
    this._listen(this.container, 'click', event => this._onBarClick(event));
    this._listen(this.container, 'keydown', event => this._onBarKeyDown(event));
    this._listen(this.container, 'mouseover', event => this._onBarMouseOver(event));
    this.renderTop();
    return this;
  }

  renderTop() {
    const doc = this.document;
    const active = doc.activeElement;
    const focusedMenu = active && active.closest?.('[data-menu-id]')?.dataset.menuId;
    this.container.innerHTML = '';
    for (const menu of this._menus) {
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'menubar-button';
      button.id = `menubar-button-${menu.id}`;
      button.dataset.menuId = menu.id;
      button.setAttribute('role', 'menuitem');
      button.setAttribute('aria-haspopup', 'menu');
      button.setAttribute('aria-expanded', String(this._openId === menu.id));
      button.setAttribute('aria-controls', `menubar-popup-${menu.id}`);
      button.textContent = menu.label;
      button.tabIndex = -1;
      this.container.appendChild(button);
    }
    const first = this.container.querySelector('.menubar-button');
    if (first) first.tabIndex = 0;
    if (focusedMenu) this._topButton(focusedMenu)?.focus({ preventScroll: true });
  }

  // -------------------------------------------------------------------------
  // Open, close and refresh
  // -------------------------------------------------------------------------
  open(menuId, { focusFirst = true, itemId = null } = {}) {
    const menu = this._menus.find(entry => entry.id === menuId);
    if (!menu) return false;
    if (this._openId !== menu.id) this._hoverOpenedId = null;
    this._clearPopups();
    this._openId = menu.id;
    this._updateExpanded();
    const doc = this.document;
    const popup = doc.createElement('div');
    popup.className = 'menubar-popup';
    popup.id = `menubar-popup-${menu.id}`;
    popup.setAttribute('role', 'menu');
    popup.setAttribute('aria-label', menu.label);
    popup.dataset.menuId = menu.id;
    popup.dataset.level = '0';
    popup.tabIndex = -1;
    const items = safeCall(menu.items, []);
    this._fillPopup(popup, Array.isArray(items) ? items : [], menu.id);
    doc.body.appendChild(popup);
    const top = this._topButton(menu.id);
    this._popups.push({ popup, parentButton: top || null, level: 0 });
    this._positionBelow(popup, top);
    this._bindOpenListeners();
    if (itemId) this._focusItemById(popup, itemId);
    else if (focusFirst) this._focusEntry('first');
    else popup.focus?.({ preventScroll: true });
    return true;
  }

  toggle(menuId) {
    if (this._openId === menuId) this.close({ restoreFocus: true });
    else this.open(menuId, { focusFirst: true });
  }

  close({ restoreFocus = false, focusMenuId = null } = {}) {
    if (!this._openId && !this._popups.length) return;
    const menuId = focusMenuId || this._openId;
    this._clearPopups();
    this._openId = null;
    this._hoverOpenedId = null;
    this._updateExpanded();
    this._unbindOpenListeners();
    if (restoreFocus && menuId) this._topButton(menuId)?.focus({ preventScroll: true });
  }

  refresh() {
    if (!this._openId) return;
    const menuId = this._openId;
    const active = this.document.activeElement;
    const itemId = active?.closest?.('.menubar-entry')?.dataset.itemId || null;
    this.open(menuId, { focusFirst: false, itemId });
  }

  // -------------------------------------------------------------------------
  // Popup construction
  // -------------------------------------------------------------------------
  _normalizeEntry(raw) {
    if (!raw) return null;
    if (raw === 'separator' || raw.type === 'separator' || raw.separator === true) return { type: 'separator' };
    const declaredType = raw.type === 'check' ? 'checkbox' : raw.type;
    const rawType = declaredType === 'submenu' || raw.submenu !== undefined ? 'submenu'
      : (declaredType === 'checkbox' || declaredType === 'radio' ? declaredType : 'item');
    const disabled = raw.disabled !== undefined
      ? !!safeCall(raw.disabled, false)
      : (raw.enabled !== undefined ? !safeCall(raw.enabled, true) : false);
    const label = String(safeCall(raw.label, '') ?? '');
    if (rawType === 'submenu') {
      const getItems = () => {
        const value = raw.items ?? raw.submenu;
        const list = safeCall(value, []);
        return Array.isArray(list) ? list : [];
      };
      return { raw, type: 'submenu', id: String(raw.id || label), label, disabled, getItems, shortcutText: '' };
    }
    const checked = rawType === 'item' ? undefined : !!safeCall(raw.checked, false);
    const shortcutText = this._shortcutText(raw);
    return { raw, type: rawType, id: String(raw.id || label), label, disabled, checked, shortcutText };
  }

  /** Accept a menu suite ({ menus: [...] }) or a plain list of menus. */
  registerSuite(suite, orders = {}) {
    const menus = Array.isArray(suite) ? suite : (Array.isArray(suite?.menus) ? suite.menus : []);
    for (const menu of menus) {
      if (!menu || !menu.id || !menu.label) continue;
      this.registerMenu({
        id: menu.id,
        label: menu.label,
        order: menu.order ?? orders[menu.id] ?? 50,
        items: menu.items ?? menu.submenu ?? [],
      });
    }
    return this;
  }

  _shortcutText(raw) {
    let text = '';
    try {
      if (typeof this.resolveShortcut === 'function') text = this.resolveShortcut(raw) || '';
    } catch { text = ''; }
    if (!text) {
      const value = raw?.shortcut;
      if (typeof value === 'string') text = value;
      else if (Array.isArray(value)) text = value[0] || '';
    }
    return String(text || '');
  }

  _fillPopup(popup, items, menuId) {
    const doc = this.document;
    popup.innerHTML = '';
    let count = 0;
    for (const raw of items) {
      const entry = this._normalizeEntry(raw);
      if (!entry) continue;
      if (entry.type === 'separator') {
        const sep = doc.createElement('div');
        sep.className = 'menubar-separator';
        sep.setAttribute('role', 'separator');
        popup.appendChild(sep);
        continue;
      }
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'menubar-entry';
      button.dataset.itemId = entry.id;
      button.dataset.menuItem = entry.id;
      button.dataset.menuId = menuId;
      if (entry.type === 'checkbox') {
        button.setAttribute('role', 'menuitemcheckbox');
        button.setAttribute('aria-checked', String(!!entry.checked));
      } else if (entry.type === 'radio') {
        button.setAttribute('role', 'menuitemradio');
        button.setAttribute('aria-checked', String(!!entry.checked));
      } else {
        button.setAttribute('role', 'menuitem');
      }
      if (entry.type === 'submenu') {
        button.setAttribute('aria-haspopup', 'menu');
        button.setAttribute('aria-expanded', 'false');
      }
      if (entry.disabled) {
        button.disabled = true;
        button.setAttribute('aria-disabled', 'true');
      }
      const rawTitle = entry.raw?.title || entry.raw?.description;
      if (rawTitle) button.title = String(rawTitle);
      if (entry.raw?.ariaLabel) button.setAttribute('aria-label', String(entry.raw.ariaLabel));
      const check = doc.createElement('span');
      check.className = 'menubar-check';
      check.setAttribute('aria-hidden', 'true');
      if (entry.type === 'checkbox' && entry.checked) check.textContent = CHECK_MARK;
      else if (entry.type === 'radio' && entry.checked) check.textContent = RADIO_DOT;
      const label = doc.createElement('span');
      label.className = 'menubar-label';
      label.textContent = entry.label;
      const extras = [];
      if (entry.shortcutText) {
        const shortcut = doc.createElement('span');
        shortcut.className = 'menubar-shortcut';
        shortcut.textContent = entry.shortcutText;
        extras.push(shortcut);
      }
      if (entry.type === 'submenu') {
        const arrow = doc.createElement('span');
        arrow.className = 'menubar-arrow';
        arrow.setAttribute('aria-hidden', 'true');
        arrow.textContent = SUBMENU_ARROW;
        extras.push(arrow);
      }
      button.append(check, label, ...extras);
      popup.appendChild(button);
      this._entryData.set(button, { entry, raw: entry.raw });
      count += 1;
    }
    if (!count) {
      const empty = doc.createElement('div');
      empty.className = 'menubar-empty';
      empty.textContent = 'No commands';
      popup.appendChild(empty);
    }
    return popup;
  }

  _openSubmenu(parentButton, rawEntry, { focusFirst = true } = {}) {
    const parentPopup = parentButton.closest('.menubar-popup');
    const level = Number(parentPopup?.dataset.level || 0);
    const entry = this._normalizeEntry(rawEntry);
    if (!entry || entry.type !== 'submenu' || entry.disabled) return false;
    while (this._popups.length > level + 1) {
      const deeper = this._popups.pop();
      deeper.popup.remove();
      deeper.parentButton?.setAttribute('aria-expanded', 'false');
    }
    const existing = this._popups[level + 1];
    if (existing && existing.parentButton === parentButton) {
      if (focusFirst) this._focusEntry('first');
      return true;
    }
    const popup = this.document.createElement('div');
    popup.className = 'menubar-popup menubar-submenu';
    popup.id = `menubar-submenu-${String(entry.id).replace(/[^A-Za-z0-9_-]+/g, '-')}`;
    popup.setAttribute('role', 'menu');
    popup.setAttribute('aria-label', entry.label);
    popup.dataset.level = String(level + 1);
    popup.dataset.parentItem = entry.id;
    popup.tabIndex = -1;
    this._fillPopup(popup, entry.getItems(), parentButton.dataset.menuId || '');
    this.document.body.appendChild(popup);
    this._popups.push({ popup, parentButton, level: level + 1 });
    parentButton.setAttribute('aria-expanded', 'true');
    this._positionBeside(popup, parentButton);
    if (focusFirst) this._focusEntry('first');
    return true;
  }

  // -------------------------------------------------------------------------
  // Positioning
  // -------------------------------------------------------------------------
  _viewport() {
    return {
      width: Number(this.window?.innerWidth) || 1280,
      height: Number(this.window?.innerHeight) || 800,
    };
  }

  _positionBelow(popup, anchor) {
    if (!popup?.getBoundingClientRect) return;
    const rect = anchor?.getBoundingClientRect?.();
    const margin = 6;
    popup.style.position = 'fixed';
    popup.style.visibility = 'hidden';
    popup.style.left = '0px';
    popup.style.top = '0px';
    const box = popup.getBoundingClientRect();
    const { width, height } = this._viewport();
    let left = rect ? rect.left : margin;
    let top = rect ? rect.bottom + 2 : margin;
    if (left + box.width > width - margin) left = Math.max(margin, width - box.width - margin);
    if (top + box.height > height - margin) top = Math.max(margin, (rect ? rect.top : margin) - box.height - 2);
    popup.style.left = `${Math.round(left)}px`;
    popup.style.top = `${Math.round(top)}px`;
    popup.style.visibility = '';
  }

  _positionBeside(popup, anchor) {
    if (!popup?.getBoundingClientRect) return;
    const rect = anchor?.getBoundingClientRect?.();
    const margin = 6;
    popup.style.position = 'fixed';
    popup.style.visibility = 'hidden';
    popup.style.left = '0px';
    popup.style.top = '0px';
    const box = popup.getBoundingClientRect();
    const { width, height } = this._viewport();
    let left = rect ? rect.right + 2 : margin;
    if (left + box.width > width - margin) left = Math.max(margin, (rect ? rect.left : margin) - box.width - 2);
    let top = rect ? rect.top - 4 : margin;
    if (top + box.height > height - margin) top = Math.max(margin, height - box.height - margin);
    popup.style.left = `${Math.round(left)}px`;
    popup.style.top = `${Math.round(top)}px`;
    popup.style.visibility = '';
  }

  // -------------------------------------------------------------------------
  // Focus and activation
  // -------------------------------------------------------------------------
  _entries(popup) {
    return [...popup.querySelectorAll('.menubar-entry:not(:disabled)')];
  }

  _activePopup() {
    return this._popups[this._popups.length - 1]?.popup || null;
  }

  _focusEntry(where) {
    const popup = this._activePopup();
    if (!popup) return;
    const list = this._entries(popup);
    if (!list.length) { popup.focus?.({ preventScroll: true }); return; }
    const current = list.indexOf(this.document.activeElement);
    let index;
    if (where === 'first') index = 0;
    else if (where === 'last') index = list.length - 1;
    else if (where === 'next') index = current < 0 ? 0 : (current + 1) % list.length;
    else index = current < 0 ? list.length - 1 : (current - 1 + list.length) % list.length;
    list[index].focus({ preventScroll: true });
  }

  _focusItemById(popup, itemId) {
    if (!popup) return;
    const target = [...popup.querySelectorAll('.menubar-entry:not(:disabled)')].find(el => el.dataset.itemId === itemId);
    if (target) target.focus({ preventScroll: true });
    else this._focusEntry('first');
  }

  _topButton(menuId) {
    return this.container.querySelector(`.menubar-button[data-menu-id="${String(menuId).replace(/"/g, '\\"')}"]`);
  }

  _topButtons() {
    return [...this.container.querySelectorAll('.menubar-button')];
  }

  _adjacentMenu(step) {
    if (!this._menus.length) return null;
    const index = this._menus.findIndex(menu => menu.id === this._openId);
    const nextIndex = (index + step + this._menus.length) % this._menus.length;
    return this._menus[nextIndex] || null;
  }

  _invoke(raw, event) {
    const action = typeof raw?.action === 'function' ? raw.action : (typeof raw?.run === 'function' ? raw.run : null);
    if (action) {
      return this._guardResult(action(raw, event));
    }
    if (raw?.command) {
      const command = String(raw.command);
      if (this._commands.has(command)) return this._guardResult(this._commands.get(command)(raw, event));
      if (typeof this.runCommand === 'function') return this._guardResult(this.runCommand(command, raw, event));
    }
    return false;
  }

  _guardResult(result) {
    if (result && typeof result.catch === 'function') {
      result.catch(error => {
        if (typeof this.onError === 'function') this.onError(error);
        else console.error('Menu command failed', error);
      });
    }
    return result;
  }

  _activateEntry(button, event) {
    const data = this._entryData.get(button);
    if (!data || button.disabled) return;
    if (data.entry.type === 'submenu') {
      this._openSubmenu(button, data.raw, { focusFirst: true });
      return;
    }
    const menuId = this._openId;
    const top = this._topButton(menuId);
    this.close({ restoreFocus: false });
    if (top) top.focus({ preventScroll: true });
    this._invoke(data.raw, event);
  }

  // -------------------------------------------------------------------------
  // Event handling
  // -------------------------------------------------------------------------
  _listen(target, type, handler, options) {
    target.addEventListener(type, handler, options);
    this._listeners.push(() => target.removeEventListener(type, handler, options));
  }

  _bindOpenListeners() {
    if (this._openListeners.length) return;
    const doc = this.document;
    const add = (target, type, handler, options) => {
      target.addEventListener(type, handler, options);
      this._openListeners.push(() => target.removeEventListener(type, handler, options));
    };
    this._docKeyHandler = event => this._onDocKeyDown(event);
    this._docClickHandler = event => this._onDocClick(event);
    this._docMouseDownHandler = event => this._onDocMouseDown(event);
    this._docMouseOverHandler = event => this._onDocMouseOver(event);
    this._docFocusInHandler = event => this._onDocFocusIn(event);
    this._resizeHandler = () => this.close();
    add(doc, 'keydown', this._docKeyHandler, true);
    add(doc, 'click', this._docClickHandler, true);
    add(doc, 'mousedown', this._docMouseDownHandler, true);
    add(doc, 'mouseover', this._docMouseOverHandler, false);
    add(doc, 'focusin', this._docFocusInHandler, true);
    if (this.window?.addEventListener) add(this.window, 'resize', this._resizeHandler);
    if (this.window?.addEventListener) add(this.window, 'blur', this._resizeHandler);
  }

  _unbindOpenListeners() {
    for (const off of this._openListeners.splice(0)) off();
    this._docKeyHandler = null;
    this._docClickHandler = null;
  }

  _clearPopups() {
    for (const item of this._popups.splice(0)) {
      item.popup.remove();
      item.parentButton?.setAttribute('aria-expanded', 'false');
    }
  }

  _updateExpanded() {
    for (const button of this._topButtons()) {
      button.setAttribute('aria-expanded', String(button.dataset.menuId === this._openId));
    }
  }

  _onBarClick(event) {
    const button = event.target.closest?.('.menubar-button');
    if (!button || !this.container.contains(button)) return;
    event.preventDefault();
    event.stopPropagation();
    const menuId = button.dataset.menuId;
    const hoverOpened = this._hoverOpenedId === menuId;
    this._hoverOpenedId = null;
    if (this._openId === menuId && !hoverOpened) {
      this.close({ restoreFocus: true });
      return;
    }
    if (this._openId !== menuId) this.open(menuId, { focusFirst: true });
    else this._focusEntry('first');
  }

  _onBarMouseOver(event) {
    if (!this.isOpen()) return;
    const button = event.target.closest?.('.menubar-button');
    if (!button || !this.container.contains(button)) return;
    if (button.dataset.menuId === this._openId) return;
    this.open(button.dataset.menuId, { focusFirst: false });
    this._hoverOpenedId = button.dataset.menuId;
  }

  _onBarKeyDown(event) {
    const button = event.target.closest?.('.menubar-button');
    if (!button || !this.container.contains(button)) return;
    const menuId = button.dataset.menuId;
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      event.preventDefault();
      event.stopPropagation();
      const buttons = this._topButtons();
      const index = buttons.indexOf(button);
      const next = buttons[(index + (event.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length];
      if (!next) return;
      for (const item of this._topButtons()) item.tabIndex = item === next ? 0 : -1;
      next.focus({ preventScroll: true });
      if (this.isOpen()) this.open(next.dataset.menuId, { focusFirst: true });
      return;
    }
    if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault();
      const buttons = this._topButtons();
      const next = event.key === 'Home' ? buttons[0] : buttons[buttons.length - 1];
      if (!next) return;
      for (const item of buttons) item.tabIndex = item === next ? 0 : -1;
      next.focus({ preventScroll: true });
      if (this.isOpen()) this.open(next.dataset.menuId, { focusFirst: true });
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      event.stopPropagation();
      if (this._openId === menuId) this._focusEntry('first');
      else this.open(menuId, { focusFirst: true });
      return;
    }
    if (event.key === 'Escape' && this.isOpen()) {
      event.preventDefault();
      this.close({ restoreFocus: true });
    }
  }

  _onDocMouseDown(event) {
    if (!this.isOpen()) return;
    const target = event.target;
    if (target?.closest?.('.menubar-popup') || target?.closest?.('.menubar')) return;
    this.close();
  }

  _onDocClick(event) {
    if (!this.isOpen()) return;
    const entry = event.target.closest?.('.menubar-entry');
    if (!entry || !entry.closest('.menubar-popup')) return;
    const data = this._entryData.get(entry);
    if (!data || entry.disabled) return;
    event.preventDefault();
    event.stopPropagation();
    if (data.entry.type === 'submenu') {
      this._openSubmenu(entry, data.raw, { focusFirst: true });
      return;
    }
    this._activateEntry(entry, event);
  }

  _onDocMouseOver(event) {
    if (!this.isOpen()) return;
    const entry = event.target.closest?.('.menubar-entry');
    if (!entry) return;
    const popup = entry.closest('.menubar-popup');
    if (!popup) return;
    const level = Number(popup.dataset.level || 0);
    while (this._popups.length > level + 1) {
      const deeper = this._popups.pop();
      deeper.popup.remove();
      deeper.parentButton?.setAttribute('aria-expanded', 'false');
    }
    const data = this._entryData.get(entry);
    if (!data || entry.disabled) return;
    if (data.entry.type === 'submenu') {
      const existing = this._popups[level + 1];
      if (!existing || existing.parentButton !== entry) this._openSubmenu(entry, data.raw, { focusFirst: false });
    }
  }

  _onDocFocusIn(event) {
    if (!this.isOpen()) return;
    const target = event.target;
    if (target?.closest?.('.menubar-popup') || target?.closest?.('.menubar')) return;
    this.close();
  }

  _onDocKeyDown(event) {
    if (!this.isOpen()) return;
    const key = event.key;
    const active = this.document.activeElement;
    const inPopup = !!(active && active.closest && active.closest('.menubar-popup'));
    if (key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (this._popups.length > 1) {
        const top = this._popups.pop();
        top.popup.remove();
        top.parentButton?.setAttribute('aria-expanded', 'false');
        top.parentButton?.focus({ preventScroll: true });
      } else {
        this.close({ restoreFocus: true });
      }
      return;
    }
    if (key === 'Tab') {
      this.close();
      return;
    }
    if (!inPopup) return;
    const button = active.closest('.menubar-entry');
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (key === 'ArrowDown') { event.preventDefault(); event.stopPropagation(); this._focusEntry('next'); return; }
    if (key === 'ArrowUp') { event.preventDefault(); event.stopPropagation(); this._focusEntry('prev'); return; }
    if (key === 'Home') { event.preventDefault(); event.stopPropagation(); this._focusEntry('first'); return; }
    if (key === 'End') { event.preventDefault(); event.stopPropagation(); this._focusEntry('last'); return; }
    if (key === 'ArrowRight') {
      event.preventDefault();
      event.stopPropagation();
      const data = this._entryData.get(button);
      if (data?.entry.type === 'submenu') { this._openSubmenu(button, data.raw, { focusFirst: true }); return; }
      const next = this._adjacentMenu(1);
      if (next) this.open(next.id, { focusFirst: true });
      return;
    }
    if (key === 'ArrowLeft') {
      event.preventDefault();
      event.stopPropagation();
      if (this._popups.length > 1) {
        const top = this._popups.pop();
        top.popup.remove();
        top.parentButton?.setAttribute('aria-expanded', 'false');
        top.parentButton?.focus({ preventScroll: true });
        return;
      }
      const prev = this._adjacentMenu(-1);
      if (prev) this.open(prev.id, { focusFirst: true });
      return;
    }
    if (key === 'Enter' || key === ' ') {
      event.preventDefault();
      event.stopPropagation();
      if (button) this._activateEntry(button, event);
      return;
    }
    if (key.length === 1 && !event.shiftKey) {
      const popup = this._activePopup();
      if (!popup) return;
      const list = this._entries(popup);
      const at = list.indexOf(active);
      const ordered = [...list.slice(at + 1), ...list.slice(0, at + 1)];
      const needle = key.toLowerCase();
      const match = ordered.find(el => (el.querySelector('.menubar-label')?.textContent || '').trim().toLowerCase().startsWith(needle));
      if (match) {
        event.preventDefault();
        event.stopPropagation();
        match.focus({ preventScroll: true });
      }
    }
  }

  destroy() {
    this.close();
    for (const off of this._listeners.splice(0)) off();
    this._mounted = false;
    this.container.innerHTML = '';
  }
}

export default { MenuBar };
