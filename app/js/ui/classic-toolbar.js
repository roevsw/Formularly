/**
 * classic-style toolbar shell.
 *
 * The toolbar is a self-contained component: symbol palette buttons and
 * template palette buttons each open a picture menu, a small bar inserts on a
 * single click, and a tabbed bar shows ready-made expressions with their own
 * small bar. Nothing is inserted until a button or a menu item is chosen.
 *
 * It only renders data and reports picks through callbacks, so the same
 * component can be mounted in the main workspace and in a detached editor
 * window. Menus are positioned in a portal on document.body with fixed
 * coordinates, which keeps them clear of scrolling ancestors and cards that
 * clip overflow.
 */
import * as A from '../core/ast.js';
import { parseLatex } from '../core/latex.js';
import { renderMathSvg } from '../core/render.js';

const PREVIEW_OPTIONS = { fontSize: 16, editing: false, padding: 0.08, color: 'currentColor' };
let instanceCounter = 0;
let openInstance = null;

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => ESCAPES[ch]);
}

function safeId(value) {
  return String(value ?? '').replace(/[^\w-]/g, '_');
}

function ownerWindow() {
  if (typeof window !== 'undefined') return window;
  return (typeof document !== 'undefined' && document.defaultView) || null;
}

function rectOf(element) {
  if (element && typeof element.getBoundingClientRect === 'function') {
    const rect = element.getBoundingClientRect();
    return {
      left: rect.left || 0, top: rect.top || 0, right: rect.right ?? ((rect.left || 0) + (rect.width || 0)),
      bottom: rect.bottom ?? ((rect.top || 0) + (rect.height || 0)), width: rect.width || 0, height: rect.height || 0,
    };
  }
  return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 };
}

function centerOf(rect) {
  return { x: (rect.left || 0) + (rect.width || 0) / 2, y: (rect.top || 0) + (rect.height || 0) / 2 };
}

/** Wrap-around arithmetic for roving focus. */
export function nextIndex(current, delta, count) {
  if (!count) return -1;
  const start = Number.isFinite(current) ? current : 0;
  return ((start + delta) % count + count) % count;
}

/**
 * Pick the menu tile in a direction from the active tile. Rects are plain
 * {left, top, width, height} objects; index -1 means nothing lies that way.
 */
export function chooseGridTarget(currentIndex, itemRects, direction) {
  if (!Array.isArray(itemRects) || !itemRects.length) return -1;
  const currentRect = itemRects[currentIndex];
  if (!currentRect) return -1;
  const cur = centerOf(currentRect);
  let best = -1;
  let bestScore = Infinity;
  for (let i = 0; i < itemRects.length; i++) {
    if (i === currentIndex) continue;
    const c = centerOf(itemRects[i]);
    const dx = c.x - cur.x;
    const dy = c.y - cur.y;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) continue;
    let primary;
    let cross;
    if (direction === 'right') { if (dx <= 1) continue; primary = dx; cross = Math.abs(dy); }
    else if (direction === 'left') { if (dx >= -1) continue; primary = -dx; cross = Math.abs(dy); }
    else if (direction === 'down') { if (dy <= 1) continue; primary = dy; cross = Math.abs(dx); }
    else if (direction === 'up') { if (dy >= -1) continue; primary = -dy; cross = Math.abs(dx); }
    else continue;
    const score = primary + cross * 2.5;
    if (score < bestScore) { bestScore = score; best = i; }
  }
  return best;
}

/**
 * Compute fixed menu coordinates for a trigger. The menu opens below the
 * trigger, flips above when there is no room below, and stays inside the
 * viewport horizontally.
 */
export function clampMenuPosition(triggerRect, menuSize, viewport, margin = 6, gap = 4) {
  const viewWidth = viewport?.width || 0;
  const viewHeight = viewport?.height || 0;
  const width = menuSize?.width || 0;
  const height = menuSize?.height || 0;
  const triggerLeft = triggerRect?.left || 0;
  const triggerTop = triggerRect?.top || 0;
  const triggerBottom = triggerRect?.bottom ?? (triggerTop + (triggerRect?.height || 0));
  let left = triggerLeft;
  if (width && viewWidth) {
    if (left + width > viewWidth - margin) left = viewWidth - margin - width;
    if (left < margin) left = margin;
  } else if (left < margin) {
    left = margin;
  }
  let top = triggerBottom + gap;
  let placement = 'below';
  if (height && viewHeight && top + height > viewHeight - margin) {
    const above = triggerTop - gap - height;
    if (above >= margin) { top = above; placement = 'above'; }
    else top = Math.max(margin, viewHeight - margin - height);
  }
  return { left: Math.round(left), top: Math.round(top), placement };
}

function normalizeSymbolEntry(raw) {
  if (typeof raw === 'string') return { kind: 'symbol', char: raw, name: raw };
  if (!raw) return { kind: 'symbol', char: '', name: '' };
  if (raw.kind === 'template' || (!raw.kind && (raw.spec || raw.template))) {
    const spec = raw.spec || raw;
    return {
      ...raw,
      kind: 'template',
      spec,
      name: raw.name || raw.label || raw.title || raw.id || 'Template',
    };
  }
  const kind = raw.kind === 'space' ? 'space' : 'symbol';
  const char = raw?.char ?? raw?.symbol ?? raw?.value ?? '';
  const text = String(char);
  return {
    ...raw,
    kind,
    char: text,
    previewChar: raw.previewChar || (kind === 'space' ? '␣' : text),
    name: raw?.name || raw?.label || raw?.title || text,
  };
}

function normalizeTemplateItem(raw, index, menuId) {
  if (!raw) return null;
  if (typeof raw === 'string') {
    return { id: `${menuId}-${index}`, name: raw, spec: { template: raw, props: {}, slots: 0 } };
  }
  const spec = raw.spec || (raw.template ? raw : null);
  if (!spec) return null;
  return {
    ...raw,
    id: raw.id || `${menuId}-${index}`,
    name: raw.name || raw.label || raw.id || `Template ${index + 1}`,
    spec,
  };
}

function normalizeMenu(raw, kind, fallbackPrefix, index) {
  if (!raw) return null;
  const id = raw.id || `${fallbackPrefix}-${index}`;
  const label = raw.label || raw.name || id;
  const normalizeItems = list => (Array.isArray(list) ? list : [])
    .map((item, i) => (kind === 'templates' ? normalizeTemplateItem(item, i, id) : normalizeSymbolEntry(item)))
    .filter(Boolean);
  let groups;
  const rawGroups = Array.isArray(raw.sections) && raw.sections.length
    ? raw.sections : (Array.isArray(raw.groups) ? raw.groups : []);
  if (rawGroups.length) {
    groups = rawGroups
      .map((group, gi) => ({
        id: group.id || `${id}-g${gi}`,
        name: group.label || group.name || '',
        items: normalizeItems(group.items || group.symbols || group.templates || []),
      }))
      .filter(group => group.items.length);
  } else {
    const items = normalizeItems(raw.items || raw.symbols || raw.templates || []);
    groups = items.length ? [{ id: `${id}-g0`, name: '', items }] : [];
  }
  const flatItems = groups.flatMap(group => group.items);
  if (!flatItems.length) return null;
  const fallbackIcon = kind === 'symbols'
    ? (flatItems[0].kind === 'template' ? flatItems[0] : flatItems[0].char)
    : flatItems[0];
  const icon = raw.icon != null ? raw.icon : fallbackIcon;
  return { id, label, icon, groups, items: flatItems };
}

function normalizeSmallEntry(raw, index) {
  if (typeof raw === 'string') return { kind: 'symbol', id: `small-${index}`, char: raw, name: raw };
  if (!raw) return { kind: 'symbol', id: `small-${index}`, char: '', name: '' };
  const rawKind = raw.kind || '';
  const name = raw.name || raw.label || raw.title || raw.id || '';
  if (rawKind === 'expression') {
    return { ...raw, kind: 'expression', id: raw.id || `small-${index}`, name: name || raw.latex || 'Expression' };
  }
  const spec = raw.previewSpec || raw.spec || (raw.template ? raw : null);
  if (rawKind === 'template' || rawKind === 'script' || (!rawKind && spec)) {
    if (spec) {
      return {
        ...raw,
        kind: rawKind === 'script' ? 'script' : 'template',
        id: raw.id || `small-${index}`,
        name: name || 'Template',
        spec,
      };
    }
  }
  if (rawKind === 'space') {
    const char = String(raw.char ?? raw.symbol ?? raw.value ?? '');
    return {
      ...raw,
      kind: 'space',
      id: raw.id || `small-${index}`,
      char,
      previewChar: raw.previewChar || '␣',
      name: name || char,
    };
  }
  const char = String(raw.char ?? raw.symbol ?? raw.value ?? '');
  return { ...raw, kind: 'symbol', id: raw.id || `small-${index}`, char, name: name || char };
}

function normalizeExpression(raw, index, tabId) {
  if (typeof raw === 'string') return { id: `${tabId}-e${index}`, name: raw, latex: raw };
  if (!raw) return { id: `${tabId}-e${index}`, name: `Expression ${index + 1}` };
  return {
    ...raw,
    id: raw.id || `${tabId}-e${index}`,
    name: raw.name || raw.label || raw.latex || raw.id || `Expression ${index + 1}`,
  };
}

function normalizeTab(raw, index) {
  if (!raw) return null;
  const id = raw.id || `tab-${index}`;
  const expressions = (Array.isArray(raw.expressions) ? raw.expressions : [])
    .map((expr, i) => normalizeExpression(expr, i, id));
  const rawSmall = Array.isArray(raw.smallBar) ? raw.smallBar : (Array.isArray(raw.smallSymbols) ? raw.smallSymbols : []);
  const smallBar = rawSmall.map(normalizeSmallEntry);
  return { ...raw, id, name: raw.name || raw.label || id, user: !!raw.user, expressions, smallBar };
}

/** Normalise the data contract into the shapes the renderer uses. */
export function normalizeToolbarData(data = {}) {
  const templateSource = data.templateMenus || data.templates || [];
  const symbolSource = data.symbolMenus || data.symbols || [];
  const smallSource = data.smallBar || data.smallSymbols || [];
  const tabSource = data.tabs || data.tabbedBars || [];
  return {
    templateMenus: (Array.isArray(templateSource) ? templateSource : [])
      .map((menu, i) => normalizeMenu(menu, 'templates', 'templates', i)).filter(Boolean),
    symbolMenus: (Array.isArray(symbolSource) ? symbolSource : [])
      .map((menu, i) => normalizeMenu(menu, 'symbols', 'symbols', i)).filter(Boolean),
    smallBar: (Array.isArray(smallSource) ? smallSource : []).map(normalizeSmallEntry),
    tabs: (Array.isArray(tabSource) ? tabSource : []).map(normalizeTab).filter(Boolean),
  };
}

/** AST used to draw the picture of a menu item, small-bar entry or expression. */
export function previewAstFor(item, kind = 'template') {
  if (!item) return null;
  try {
    if (item.ast) {
      if (item.ast.type === 'math') return item.ast;
      if (Array.isArray(item.ast)) return A.createMath(A.clone(item.ast));
      return A.createMath([A.clone(item.ast)]);
    }
    if (item.spec) return A.createTemplateFromSpec(item.spec, {}, true);
    if (item.template) return A.createTemplateFromSpec(item, {}, true);
    if (item.latex) return parseLatex(item.latex).doc;
  } catch { /* fall back to a text preview */ }
  return null;
}

/** SVG picture for an item, or a small text fallback when it cannot be laid out. */
export function renderPreviewSvg(item, kind = 'template', options = {}) {
  if (item && typeof item.preview === 'string' && item.preview.trim().startsWith('<svg')) return item.preview;
  const ast = previewAstFor(item, kind);
  if (ast) {
    try {
      return renderMathSvg(ast, { ...PREVIEW_OPTIONS, ...options }).svg;
    } catch { /* fall through */ }
  }
  const label = item?.name || item?.char || '?';
  return `<span class="mt-preview-fallback">${esc(label)}</span>`;
}

function iconHtml(icon, preview) {
  if (icon == null) return '';
  if (typeof icon === 'string') return `<span class="mt-glyph">${esc(icon)}</span>`;
  if (typeof icon === 'object') {
    if (icon.char && !icon.ast && !icon.latex && !icon.spec && !icon.template) return `<span class="mt-glyph">${esc(icon.char)}</span>`;
    return `<span class="mt-preview">${preview(icon, 'template')}</span>`;
  }
  return '';
}

export class ClassicToolbar {
  constructor(container, options = {}) {
    this.container = typeof container === 'string' ? document.querySelector(container) : container;
    if (!this.container) throw new Error('Equation toolbar mount point not found');
    this.options = { ...options };
    this.data = normalizeToolbarData(options.data || {});
    this.prefix = `mtbar-${++instanceCounter}`;
    this.activeTabId = options.activeTabId || this.data.tabs[0]?.id || null;
    this.activeMenu = null;
    this._previewCache = new WeakMap();
    this._docListeners = null;
    this._winListeners = null;
    this._destroyed = false;

    this.root = document.createElement('div');
    this.root.className = 'classic-toolbar';
    this.root.setAttribute('role', 'toolbar');
    this.root.setAttribute('aria-label', options.labels?.toolbar || 'Equation toolbar');
    this.root.setAttribute('data-mtbar', this.prefix);

    this.portal = document.createElement('div');
    this.portal.className = 'mt-menu-layer';
    this.portal.setAttribute('data-mtbar', this.prefix);
    document.body.appendChild(this.portal);

    this._onRootClick = event => this._handleRootClick(event);
    this._onRootKeyDown = event => this._handleRootKeyDown(event);
    this.root.addEventListener('click', this._onRootClick);
    this.root.addEventListener('keydown', this._onRootKeyDown);

    this.container.appendChild(this.root);
    this.render();
  }

  // -------------------------------------------------------------------------
  // Rendering
  // -------------------------------------------------------------------------
  render() {
    if (this._destroyed) return;
    this.closeMenu({ returnFocus: false });
    const previousTab = this.activeTabId;
    this.root.innerHTML = '';
    const { templateMenus, symbolMenus, smallBar, tabs } = this.data;
    const symbolHtml = this._renderRow(symbolMenus, 'symbols');
    const templateHtml = this._renderRow(templateMenus, 'templates');
    const smallHtml = smallBar.length ? this._smallBarHtml(smallBar, { scope: 'global' }) : '';
    const hasTabs = tabs.length > 0;
    this.root.innerHTML = [
      symbolHtml,
      templateHtml,
      smallHtml,
      '<div class="mt-tabbed" data-mt-tabbed></div>',
      '<span class="mt-status sr-only" role="status" aria-live="polite" data-mt-status></span>',
    ].join('');
    this.tabHost = this.root.querySelector('[data-mt-tabbed]');
    this.statusEl = this.root.querySelector('[data-mt-status]');
    this.root.hidden = !hasToolbarContent(templateMenus, symbolMenus, smallBar, hasTabs);
    this.triggers = new Map();
    for (const button of this.root.querySelectorAll('[data-mt-role="trigger"]')) {
      this.triggers.set(`${button.dataset.mtKind}:${button.dataset.mtId}`, button);
    }
    if (hasTabs) {
      this.activeTabId = previousTab || this.data.tabs[0]?.id || null;
      this._renderTabs();
    } else if (this.tabHost) {
      this.tabHost.hidden = true;
    }
  }

  _previewHtml(item, kind) {
    const cacheable = item && typeof item === 'object';
    if (cacheable) {
      const cached = this._previewCache.get(item);
      if (cached && cached.has(kind)) return cached.get(kind);
    }
    let html = '';
    if (typeof this.options.renderPreview === 'function') {
      try {
        const rendered = this.options.renderPreview(item, kind);
        if (typeof rendered === 'string' && rendered.trim()) html = rendered;
        else if (rendered && typeof rendered.svg === 'string' && rendered.svg.trim()) html = rendered.svg;
      } catch { /* use the built-in renderer */ }
    }
    if (!html) html = renderPreviewSvg(item, kind);
    if (cacheable) {
      let entry = this._previewCache.get(item);
      if (!entry) { entry = new Map(); this._previewCache.set(item, entry); }
      entry.set(kind, html);
    }
    return html;
  }

  _renderRow(menus, kind) {
    if (!menus.length) return '';
    const buttons = menus.map(menu => {
      const menuId = `${this.prefix}-menu-${safeId(kind)}-${safeId(menu.id)}`;
      return `<button type="button" class="mt-trigger mt-${kind === 'symbols' ? 'symbol' : 'template'}-trigger"` +
        ` data-mt-role="trigger" data-mt-kind="${kind}" data-mt-id="${esc(menu.id)}"` +
        ` aria-haspopup="menu" aria-expanded="false" aria-controls="${menuId}"` +
        ` title="${esc(menu.label)}" aria-label="${esc(menu.label)}">${iconHtml(menu.icon, (icon, kind) => this._previewHtml(icon, kind))}</button>`;
    }).join('');
    const rowClass = kind === 'symbols' ? 'mt-symbol-row' : 'mt-template-row';
    const rowLabel = kind === 'symbols' ? 'Symbol palettes' : 'Template palettes';
    return `<div class="mt-row ${rowClass}" role="group" aria-label="${rowLabel}">${buttons}</div>`;
  }

  _smallBarHtml(entries, scope) {
    const buttons = entries.map((entry, index) => {
      const common = `type="button" class="mt-small-btn${entry.kind === 'template' ? ' mt-small-template' : ''}"` +
        ` data-mt-role="small" data-mt-scope="${scope.scope}"${scope.tabId ? ` data-mt-tab="${esc(scope.tabId)}"` : ''}` +
        ` data-mt-index="${index}" title="${esc(entry.name || entry.char)}" aria-label="${esc(entry.name || entry.char)}"`;
      if (entry.kind === 'template' || entry.kind === 'script' || entry.kind === 'expression') {
        const previewKind = entry.kind === 'expression' ? 'expression' : 'template';
        return `<button ${common}><span class="mt-preview">${this._previewHtml(entry, previewKind)}</span></button>`;
      }
      const glyph = entry.kind === 'space' ? (entry.previewChar || '␣') : entry.char;
      return `<button ${common}><span class="mt-glyph">${esc(glyph)}</span></button>`;
    }).join('');
    const label = scope.scope === 'global' ? 'Small symbols' : 'Tab symbols';
    return `<div class="mt-smallbar" role="group" aria-label="${label}">${buttons}</div>`;
  }

  _renderTabs(options = {}) {
    const host = this.tabHost;
    if (!host) return;
    const tabs = this.data.tabs;
    if (!tabs.length) { host.innerHTML = ''; host.hidden = true; return; }
    host.hidden = false;
    if (!tabs.some(tab => tab.id === this.activeTabId)) this.activeTabId = tabs[0].id;
    const active = tabs.find(tab => tab.id === this.activeTabId);
    const strip = tabs.map(tab => {
      const selected = tab.id === active.id;
      const tabId = `${this.prefix}-tab-${safeId(tab.id)}`;
      return `<button type="button" class="mt-tab${selected ? ' active' : ''}" role="tab" id="${tabId}"` +
        ` aria-selected="${selected}" aria-controls="${this.prefix}-tabpanel" tabindex="${selected ? '0' : '-1'}"` +
        ` data-mt-role="tab" data-mt-tab="${esc(tab.id)}">${esc(tab.name)}</button>`;
    }).join('');
    const previews = active.expressions.map((expr, index) => {
      const title = expr.latex ? `${expr.name} — ${expr.latex}` : expr.name;
      const remove = active.user
        ? `<button type="button" class="mt-expr-remove" data-mt-role="remove-expression" data-mt-tab="${esc(active.id)}"` +
          ` data-mt-index="${index}" title="Remove ${esc(expr.name)}" aria-label="Remove ${esc(expr.name)}">×</button>`
        : '';
      return `<span class="mt-expr-wrap"><button type="button" class="mt-expr-btn" data-mt-role="expression"` +
        ` data-mt-tab="${esc(active.id)}" data-mt-index="${index}" title="${esc(title)}" aria-label="${esc(expr.name)}">` +
        `<span class="mt-preview">${this._previewHtml(expr, 'expression')}</span>` +
        `<span class="mt-expr-name">${esc(expr.name)}</span></button>${remove}</span>`;
    }).join('');
    const addButton = active.user && typeof this.options.onAddUserExpression === 'function'
      ? `<button type="button" class="mt-expr-btn mt-expr-add" data-mt-role="add-expression" data-mt-tab="${esc(active.id)}"` +
        ` title="Save the current equation to ${esc(active.name)}" aria-label="Save the current equation to ${esc(active.name)}">` +
        `<span class="mt-expr-plus" aria-hidden="true">＋</span><span class="mt-expr-name">Save current equation</span></button>`
      : '';
    const empty = active.user && !active.expressions.length && !addButton
      ? '<span class="mt-expr-empty">No saved expressions</span>' : '';
    const smallHtml = active.smallBar?.length
      ? this._smallBarHtml(active.smallBar, { scope: 'tab', tabId: active.id }) : '';
    host.innerHTML = `<div class="mt-tabs" role="tablist" aria-label="Expression tabs">${strip}</div>` +
      `<div class="mt-tab-panel" role="tabpanel" id="${this.prefix}-tabpanel" aria-labelledby="${this.prefix}-tab-${safeId(active.id)}">` +
      `${previews}${addButton}${empty}</div>${smallHtml}`;
    if (options.focusTab) {
      const target = this._tabButton(active.id);
      target?.focus?.();
    }
  }

  _tabButton(id) {
    if (!this.tabHost) return null;
    for (const button of this.tabHost.querySelectorAll('[data-mt-role="tab"]')) {
      if (button.dataset.mtTab === id) return button;
    }
    return null;
  }

  _rowEntryAt(kind, index) {
    const menus = kind === 'symbols' ? this.data.symbolMenus : this.data.templateMenus;
    for (const menu of menus) {
      if (index < menu.items.length) return { menu, item: menu.items[index] };
    }
    return null;
  }

  _findMenu(kind, id) {
    const menus = kind === 'symbols' ? this.data.symbolMenus : this.data.templateMenus;
    return menus.find(menu => menu.id === id) || null;
  }

  _triggerFor(kind, id) {
    return this.triggers?.get(`${kind}:${id}`) || null;
  }

  // -------------------------------------------------------------------------
  // Menu lifecycle
  // -------------------------------------------------------------------------
  openMenu(kind, id, options = {}) {
    const menu = this._findMenu(kind, id);
    if (!menu) return null;
    if (this.activeMenu && this.activeMenu.kind === kind && this.activeMenu.id === id) return this.activeMenu.element;
    if (openInstance && openInstance !== this) openInstance.closeMenu({ returnFocus: false });
    this.closeMenu({ returnFocus: false });
    const trigger = this._triggerFor(kind, id);
    if (!trigger) return null;
    const element = document.createElement('div');
    element.className = `mt-menu ${kind === 'symbols' ? 'mt-menu-symbols' : 'mt-menu-templates'}`;
    element.id = `${this.prefix}-menu-${safeId(kind)}-${safeId(id)}`;
    element.setAttribute('role', 'menu');
    element.setAttribute('aria-label', menu.label);
    element.setAttribute('data-mt-kind', kind);
    element.setAttribute('data-mt-id', id);
    let flat = 0;
    const parts = [];
    for (const group of menu.groups) {
      if (group.name) parts.push(`<div class="mt-menu-heading" role="presentation">${esc(group.name)}</div>`);
      parts.push(`<div class="mt-menu-group" role="group" aria-label="${esc(group.name || menu.label)}">`);
      parts.push(`<div class="mt-menu-grid ${kind === 'symbols' ? 'mt-menu-grid-symbols' : 'mt-menu-grid-templates'}" role="none">`);
      for (const item of group.items) {
        if (kind === 'symbols' && item.kind !== 'template') {
          const glyph = item.kind === 'space' ? (item.previewChar || '␣') : item.char;
          parts.push(`<button type="button" role="menuitem" tabindex="-1" class="mt-menu-item mt-symbol-item"` +
            ` data-mt-index="${flat}" title="${esc(item.name)}" aria-label="${esc(item.name)}">` +
            `<span class="mt-glyph">${esc(glyph)}</span></button>`);
        } else {
          parts.push(`<button type="button" role="menuitem" tabindex="-1" class="mt-menu-item mt-picture-item"` +
            ` data-mt-index="${flat}" title="${esc(item.name)}" aria-label="${esc(item.name)}">` +
            `<span class="mt-preview">${this._previewHtml(item, 'template')}</span>` +
            `<span class="mt-item-name">${esc(item.name)}</span></button>`);
        }
        flat += 1;
      }
      parts.push('</div></div>');
    }
    element.innerHTML = parts.join('');
    element.hidden = true;
    this.portal.appendChild(element);
    element.hidden = false;
    this._positionMenu(element, trigger);

    this.activeMenu = { kind, id, menu, trigger, element };
    openInstance = this;
    trigger.setAttribute('aria-expanded', 'true');
    trigger.classList.add('active');

    element.addEventListener('click', event => this._handleMenuClick(event));
    element.addEventListener('keydown', event => this._handleMenuKeyDown(event));

    this._addDocumentListeners();
    this._focusMenuEdge(options.focus === 'last' ? 'last' : 'first');
    return element;
  }

  closeMenu(options = {}) {
    const open = this.activeMenu;
    if (!open) return;
    this.activeMenu = null;
    if (openInstance === this) openInstance = null;
    this._removeDocumentListeners();
    open.element.remove();
    open.trigger.setAttribute('aria-expanded', 'false');
    open.trigger.classList.remove('active');
    if (options.returnFocus) open.trigger.focus?.();
  }

  getOpenMenu() {
    return this.activeMenu ? { kind: this.activeMenu.kind, id: this.activeMenu.id } : null;
  }

  _addDocumentListeners() {
    if (this._docListeners) return;
    const doc = document;
    const win = ownerWindow();
    this._docPointerDown = event => {
      if (!this.activeMenu) return;
      const target = event.target;
      if (!target) return;
      if (this.activeMenu.element.contains(target) || this.activeMenu.trigger.contains(target)) return;
      this.closeMenu({ returnFocus: false });
    };
    this._docKeyDown = event => {
      if (!this.activeMenu) return;
      if (event.key === 'Escape') {
        event.preventDefault?.();
        event.stopPropagation?.();
        this.closeMenu({ returnFocus: true });
      } else if (event.key === 'Tab') {
        this.closeMenu({ returnFocus: true });
      }
    };
    this._viewportChange = event => {
      if (!this.activeMenu) return;
      if (event?.type === 'scroll') {
        const target = event.target;
        if (target && target.nodeType === 1 && (target === this.activeMenu.element || this.activeMenu.element.contains(target))) return;
        this._positionMenu(this.activeMenu.element, this.activeMenu.trigger);
        return;
      }
      this.closeMenu({ returnFocus: false });
    };
    doc.addEventListener('pointerdown', this._docPointerDown, true);
    doc.addEventListener('keydown', this._docKeyDown, true);
    win?.addEventListener?.('resize', this._viewportChange);
    win?.addEventListener?.('scroll', this._viewportChange, true);
    this._docListeners = { doc, win };
  }

  _removeDocumentListeners() {
    if (!this._docListeners) return;
    const { doc, win } = this._docListeners;
    doc.removeEventListener('pointerdown', this._docPointerDown, true);
    doc.removeEventListener('keydown', this._docKeyDown, true);
    win?.removeEventListener?.('resize', this._viewportChange);
    win?.removeEventListener?.('scroll', this._viewportChange, true);
    this._docListeners = null;
  }

  _positionMenu(element, trigger) {
    const win = ownerWindow();
    const viewWidth = win?.innerWidth || 0;
    const viewHeight = win?.innerHeight || 0;
    if (!viewWidth || !viewHeight) {
      element.style.left = '0px';
      element.style.top = '0px';
      return;
    }
    const triggerRect = rectOf(trigger);
    const menuRect = rectOf(element);
    const pos = clampMenuPosition(triggerRect, { width: menuRect.width, height: menuRect.height }, { width: viewWidth, height: viewHeight });
    element.style.left = `${pos.left}px`;
    element.style.top = `${pos.top}px`;
    element.dataset.mtPlacement = pos.placement;
  }

  _menuItems() {
    if (!this.activeMenu) return [];
    return [...this.activeMenu.element.querySelectorAll('[role="menuitem"]')];
  }

  _focusMenuEdge(edge) {
    const items = this._menuItems();
    if (!items.length) return;
    const index = edge === 'last' ? items.length - 1 : 0;
    this._focusMenuItem(items, index);
  }

  _focusMenuItem(items, index) {
    if (!items.length) return;
    const bounded = nextIndex(index, 0, items.length);
    items.forEach((item, i) => item.setAttribute('tabindex', i === bounded ? '0' : '-1'));
    items[bounded].focus?.();
  }

  _handleMenuClick(event) {
    if (!this.activeMenu) return;
    const target = event.target?.closest?.('[role="menuitem"]');
    if (!target) return;
    const index = Number(target.dataset.mtIndex);
    // Ctrl+click (Cmd+click on a Mac) replaces a selected template instead of
    // inserting the choice beside it.
    this._chooseMenuItem(index, { replace: !!(event.ctrlKey || event.metaKey) });
  }

  _handleMenuKeyDown(event) {
    if (!this.activeMenu) return;
    const items = this._menuItems();
    if (!items.length) return;
    const current = items.indexOf(document.activeElement);
    const key = event.key;
    if (key === 'Home') { event.preventDefault(); this._focusMenuItem(items, 0); return; }
    if (key === 'End') { event.preventDefault(); this._focusMenuItem(items, items.length - 1); return; }
    const directions = { ArrowDown: 'down', ArrowUp: 'up', ArrowLeft: 'left', ArrowRight: 'right' };
    if (!directions[key]) return;
    event.preventDefault();
    let target = -1;
    const win = ownerWindow();
    if (win && items[0] && typeof items[0].getBoundingClientRect === 'function') {
      const rects = items.map(item => rectOf(item));
      if (rects.some(rect => rect.width || rect.height)) {
        target = chooseGridTarget(current < 0 ? 0 : current, rects, directions[key]);
      }
    }
    if (target < 0) {
      const delta = key === 'ArrowRight' || key === 'ArrowDown' ? 1 : -1;
      target = nextIndex(current < 0 ? 0 : current, delta, items.length);
    }
    this._focusMenuItem(items, target);
  }

  _chooseMenuItem(index, opts = {}) {
    const open = this.activeMenu;
    if (!open) return;
    const item = open.menu.items[index];
    const trigger = open.trigger;
    this.closeMenu({ returnFocus: false });
    trigger.focus?.();
    if (!item) return;
    const templatePick = open.kind === 'templates' || item.kind === 'template' || (!item.char && !!item.spec);
    if (templatePick) {
      this.options.onInsertTemplate?.(item.spec || item, item, opts);
      this._announce(`Inserted ${item.name || 'template'}`);
    } else {
      this.options.onInsertSymbol?.(item.char, item);
      this._announce(`Inserted ${item.name || item.char}`);
    }
  }

  _announce(text) {
    if (this.statusEl) this.statusEl.textContent = text;
  }

  // -------------------------------------------------------------------------
  // Toolbar interaction
  // -------------------------------------------------------------------------
  _handleRootClick(event) {
    const target = event.target?.closest?.('[data-mt-role]');
    if (!target || !this.root.contains(target)) return;
    const role = target.dataset.mtRole;
    if (role === 'trigger') {
      const kind = target.dataset.mtKind;
      const id = target.dataset.mtId;
      if (this.activeMenu && this.activeMenu.kind === kind && this.activeMenu.id === id) {
        this.closeMenu({ returnFocus: false });
      } else {
        this.openMenu(kind, id, { focus: 'first' });
      }
      return;
    }
    if (role === 'small') {
      const entry = this._smallEntryFor(target);
      if (!entry) return;
      const scope = target.dataset.mtScope === 'tab' ? 'tab' : 'global';
      const tab = scope === 'tab' ? this.data.tabs.find(t => t.id === target.dataset.mtTab) : null;
      const replace = !!(event.ctrlKey || event.metaKey);
      if (typeof this.options.onInsertSmallBar === 'function') {
        this.options.onInsertSmallBar(entry, { scope, tabId: target.dataset.mtTab || null, tab, replace });
      } else if (entry.kind === 'expression') {
        this.options.onInsertExpression?.(entry, { tab });
      } else if (entry.kind === 'script') {
        this.options.onInsertScript?.(entry.script, entry);
      } else if (entry.kind === 'template') {
        this.options.onInsertTemplate?.(entry.spec, entry, { replace });
      } else {
        this.options.onInsertSymbol?.(entry.char, entry);
      }
      this._announce(`Inserted ${entry.name || entry.char || 'item'}`);
      return;
    }
    if (role === 'tab') {
      this.setActiveTab(target.dataset.mtTab, { focusTab: true });
      return;
    }
    if (role === 'expression') {
      const tab = this.data.tabs.find(t => t.id === target.dataset.mtTab);
      const expr = tab?.expressions[Number(target.dataset.mtIndex)];
      if (!expr) return;
      this.options.onInsertExpression?.(expr, { tab });
      this._announce(`Inserted ${expr.name}`);
      return;
    }
    if (role === 'add-expression') {
      const tabId = target.dataset.mtTab;
      this.options.onAddUserExpression?.(tabId);
      this._announce('Saved expression');
      return;
    }
    if (role === 'remove-expression') {
      const tabId = target.dataset.mtTab;
      const index = Number(target.dataset.mtIndex);
      this.options.onRemoveUserExpression?.(tabId, index);
      this._announce('Removed expression');
    }
  }

  _smallEntryFor(button) {
    const index = Number(button.dataset.mtIndex);
    if (button.dataset.mtScope === 'global') return this.data.smallBar[index] || null;
    const tab = this.data.tabs.find(t => t.id === button.dataset.mtTab);
    return tab?.smallBar?.[index] || null;
  }

  _handleRootKeyDown(event) {
    const target = event.target;
    if (!target || target.nodeType !== 1) return;
    const role = target.dataset?.mtRole;
    if (role === 'trigger') {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        this.openMenu(target.dataset.mtKind, target.dataset.mtId, { focus: event.key === 'ArrowUp' ? 'last' : 'first' });
      }
      return;
    }
    if (role === 'tab') {
      const tabs = this.data.tabs;
      if (!tabs.length) return;
      const current = tabs.findIndex(tab => tab.id === target.dataset.mtTab);
      let next = -1;
      if (event.key === 'ArrowRight') next = nextIndex(current, 1, tabs.length);
      else if (event.key === 'ArrowLeft') next = nextIndex(current, -1, tabs.length);
      else if (event.key === 'Home') next = 0;
      else if (event.key === 'End') next = tabs.length - 1;
      if (next < 0) return;
      event.preventDefault();
      this.setActiveTab(tabs[next].id, { focusTab: true });
    }
  }

  setActiveTab(id, options = {}) {
    if (!id || !this.data.tabs.some(tab => tab.id === id)) return false;
    this.activeTabId = id;
    this._renderTabs({ focusTab: !!options.focusTab });
    return true;
  }

  // -------------------------------------------------------------------------
  // Public API
  // -------------------------------------------------------------------------
  refresh() {
    if (this._destroyed) return;
    const keepOpen = this.getOpenMenu();
    this.data = normalizeToolbarData(this.options.data || {});
    this.render();
    if (keepOpen && this._findMenu(keepOpen.kind, keepOpen.id)) {
      this.openMenu(keepOpen.kind, keepOpen.id, { focus: 'first' });
    }
  }

  setData(data) {
    this.options.data = data;
    this.refresh();
  }

  destroy() {
    if (this._destroyed) return;
    this.closeMenu({ returnFocus: false });
    this._destroyed = true;
    this.root.removeEventListener('click', this._onRootClick);
    this.root.removeEventListener('keydown', this._onRootKeyDown);
    this.root.remove();
    this.portal.remove();
  }
}

function hasToolbarContent(templateMenus, symbolMenus, smallBar, hasTabs) {
  return templateMenus.length > 0 || symbolMenus.length > 0 || smallBar.length > 0 || hasTabs;
}

/** Create a toolbar inside container and return its controller. */
export function mountClassicToolbar(container, options = {}) {
  return new ClassicToolbar(container, options);
}

export default { mountClassicToolbar, normalizeToolbarData, previewAstFor, renderPreviewSvg, ClassicToolbar };
