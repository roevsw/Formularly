/**
 * Right-click menu of the equation editor.
 *
 * The web view's own menu only knows about text selections, so it offered no
 * Copy for a selected equation. This menu replaces it inside the editor with
 * the commands the classic editor shows there: Cut, Copy, Paste, Clear and Select All.
 * Each item runs the same command as the Edit menu and its keyboard shortcut
 * (Ctrl+X, Ctrl+C, Ctrl+V, Delete, Ctrl+A), so what lands on the clipboard
 * is the same as with the keyboard.
 */

export const CONTEXT_ITEMS = Object.freeze([
  { id: 'cut', label: 'Cut', key: 'X', needsContent: true, edits: true },
  { id: 'copy', label: 'Copy', key: 'C', needsContent: true },
  { id: 'paste', label: 'Paste', key: 'V', edits: true },
  { id: 'clear', label: 'Clear', shortcut: 'Del', needsContent: true, edits: true },
  { id: 'separator' },
  { id: 'selectAll', label: 'Select All', key: 'A', needsContent: true },
]);

function isMac(win) {
  const platform = String(win?.navigator?.userAgentData?.platform || win?.navigator?.platform || '');
  return /mac|iphone|ipad/i.test(platform);
}

/** The shortcut text shown beside an item. */
export function shortcutLabel(item, mac = false) {
  if (item.shortcut) return mac && item.shortcut === 'Del' ? '⌫' : item.shortcut;
  if (!item.key) return '';
  return mac ? `⌘${item.key}` : `Ctrl+${item.key}`;
}

/** Which items are enabled for the editor's current state. */
export function itemStates({ hasContent = false, readOnly = false } = {}) {
  const states = {};
  for (const item of CONTEXT_ITEMS) {
    if (item.id === 'separator') continue;
    let enabled = true;
    if (item.needsContent && !hasContent) enabled = false;
    if (item.edits && readOnly) enabled = false;
    states[item.id] = enabled;
  }
  return states;
}

/**
 * Attach the menu to the editor's element.
 *
 * `commands` holds cut, copy, paste, clear and selectAll (each may return a
 * promise), plus hasContent() and readOnly().
 */
export function installEditorContextMenu({ mount, commands, document: doc = globalThis.document, window: win = globalThis.window } = {}) {
  if (!mount || !doc) return null;
  let popup = null;
  const mac = isMac(win);

  function close({ restoreFocus = false } = {}) {
    if (!popup) return;
    popup.remove();
    popup = null;
    doc.removeEventListener('pointerdown', onOutside, true);
    doc.removeEventListener('keydown', onKey, true);
    win?.removeEventListener?.('blur', onBlur);
    win?.removeEventListener?.('resize', onBlur);
    if (restoreFocus) commands.focus?.();
  }

  function onOutside(event) {
    if (popup && !popup.contains(event.target)) close();
  }

  function onBlur() { close(); }

  function entries() {
    return popup ? [...popup.querySelectorAll('.menubar-entry:not([disabled])')] : [];
  }

  function onKey(event) {
    if (!popup) return;
    const list = entries();
    const index = list.indexOf(doc.activeElement);
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      close({ restoreFocus: true });
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      event.stopPropagation();
      if (!list.length) return;
      const step = event.key === 'ArrowDown' ? 1 : -1;
      const next = index < 0 ? (step > 0 ? 0 : list.length - 1) : (index + step + list.length) % list.length;
      list[next].focus();
    } else if (event.key === 'Tab') {
      close();
    }
  }

  function run(id) {
    close({ restoreFocus: true });
    const command = commands[id];
    if (typeof command !== 'function') return;
    try {
      const result = command();
      if (result && typeof result.catch === 'function') result.catch(() => { /* the command reports its own errors */ });
    } catch { /* the command reports its own errors */ }
  }

  function open(x, y) {
    close();
    const states = itemStates({
      hasContent: !!commands.hasContent?.(),
      readOnly: !!commands.readOnly?.(),
    });
    popup = doc.createElement('div');
    popup.className = 'menubar-popup editor-context-menu';
    popup.setAttribute('role', 'menu');
    popup.setAttribute('aria-label', 'Equation');
    popup.tabIndex = -1;
    for (const item of CONTEXT_ITEMS) {
      if (item.id === 'separator') {
        const sep = doc.createElement('div');
        sep.className = 'menubar-separator';
        sep.setAttribute('role', 'separator');
        popup.appendChild(sep);
        continue;
      }
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'menubar-entry';
      button.setAttribute('role', 'menuitem');
      button.dataset.contextItem = item.id;
      if (!states[item.id]) {
        button.disabled = true;
        button.setAttribute('aria-disabled', 'true');
      }
      const check = doc.createElement('span');
      check.className = 'menubar-check';
      check.setAttribute('aria-hidden', 'true');
      const label = doc.createElement('span');
      label.className = 'menubar-label';
      label.textContent = item.label;
      const shortcut = doc.createElement('span');
      shortcut.className = 'menubar-shortcut';
      shortcut.textContent = shortcutLabel(item, mac);
      button.append(check, label, shortcut);
      // Keep the editor's selection: the press must not move focus first.
      button.addEventListener('mousedown', event => event.preventDefault());
      button.addEventListener('click', () => run(item.id));
      popup.appendChild(button);
    }
    popup.style.position = 'fixed';
    popup.style.left = '0px';
    popup.style.top = '0px';
    doc.body.appendChild(popup);
    const width = popup.offsetWidth || 180;
    const height = popup.offsetHeight || 160;
    const viewW = win?.innerWidth || doc.documentElement.clientWidth || width;
    const viewH = win?.innerHeight || doc.documentElement.clientHeight || height;
    const left = Math.max(4, Math.min(x, viewW - width - 4));
    const top = Math.max(4, Math.min(y, viewH - height - 4));
    popup.style.left = `${left}px`;
    popup.style.top = `${top}px`;
    doc.addEventListener('pointerdown', onOutside, true);
    doc.addEventListener('keydown', onKey, true);
    win?.addEventListener?.('blur', onBlur);
    win?.addEventListener?.('resize', onBlur);
    popup.focus?.({ preventScroll: true });
    return popup;
  }

  function onContextMenu(event) {
    event.preventDefault();
    const rect = mount.getBoundingClientRect?.() || { left: 0, top: 0 };
    // A menu key or Shift+F10 press has no mouse position.
    const x = event.clientX || rect.left + 16;
    const y = event.clientY || rect.top + 16;
    open(x, y);
  }

  mount.addEventListener('contextmenu', onContextMenu);
  return {
    open,
    close,
    isOpen: () => !!popup,
    element: () => popup,
    destroy() {
      close();
      mount.removeEventListener('contextmenu', onContextMenu);
    },
  };
}

export default { installEditorContextMenu, itemStates, shortcutLabel, CONTEXT_ITEMS };
