/**
 * Connects the classic toolbar to a WYSIWYG editor instance.
 *
 * The template catalogue, symbol menus and expression bars are loaded from
 * their own data modules; this module adapts their exports, inserts picks
 * into the editor and keeps the two user-fillable tabs persisted. The main
 * workspace and a detached editor window can both call
 * mountClassicToolbarForEditor() on their own mount point.
 */
import * as A from '../core/ast.js';
import { parseLatex } from '../core/latex.js';
import { mountClassicToolbar } from './classic-toolbar.js';
import * as templateModule from './classic-toolbar-templates.js';
import * as symbolModule from './classic-toolbar-symbols.js';
import * as tabModule from './classic-toolbar-tabs.js';

export const USER_TABS_STORAGE_KEY = 'formularly.classic.fillTabs.v1';
export const USER_TAB_DEFAULTS = Object.freeze([
  { id: 'fill-1', name: 'Fill 1' },
  { id: 'fill-2', name: 'Fill 2' },
]);

function pickExport(mod, names, fallback) {
  if (mod) {
    for (const name of names) {
      if (mod[name] != null) return mod[name];
    }
    if (mod.default != null) return mod.default;
  }
  return fallback;
}

function readTemplateMenus() {
  const value = pickExport(templateModule, ['CLASSIC_TEMPLATE_MENUS', 'TEMPLATE_MENUS', 'TEMPLATE_MENU_GROUPS', 'TEMPLATES'], []);
  if (Array.isArray(value)) return value;
  if (value && Array.isArray(value.menus)) return value.menus;
  if (value && Array.isArray(value.templateMenus)) return value.templateMenus;
  return [];
}

function readSymbols(symbolsData = null) {
  let menus = pickExport(symbolModule, ['SYMBOL_MENUS', 'SYMBOL_MENU_GROUPS', 'SYMBOLS'], []);
  let small = pickExport(symbolModule, ['SMALL_BAR', 'SMALL_SYMBOLS', 'SMALL_BAR_ITEMS'], []);
  if (symbolsData && typeof symbolModule.buildSymbolMenus === 'function') {
    try { menus = symbolModule.buildSymbolMenus(symbolsData); } catch { /* keep the exported menus */ }
  }
  if (symbolsData && typeof symbolModule.buildSmallBar === 'function') {
    try { small = symbolModule.buildSmallBar(symbolsData); } catch { /* keep the exported small bar */ }
  }
  if (Array.isArray(menus)) return { menus, smallBar: Array.isArray(small) ? small : [] };
  if (menus && typeof menus === 'object') {
    return {
      menus: Array.isArray(menus.menus) ? menus.menus : (Array.isArray(menus.symbolMenus) ? menus.symbolMenus : []),
      smallBar: Array.isArray(small) && small.length ? small : (Array.isArray(menus.smallBar) ? menus.smallBar : []),
    };
  }
  return { menus: [], smallBar: Array.isArray(small) ? small : [] };
}

function readTabs() {
  const value = pickExport(tabModule, ['TABBED_BARS', 'TABS', 'TAB_BARS'], []);
  if (Array.isArray(value)) return value;
  if (value && Array.isArray(value.tabs)) return value.tabs;
  if (value && Array.isArray(value.bars)) return value.bars;
  return [];
}

/** Local persistence used when the tab data module has no store of its own. */
export function createFallbackUserTabStore(storage) {
  const store = storage && typeof storage.getItem === 'function' ? storage : null;
  const read = () => {
    if (!store) return {};
    try {
      const parsed = JSON.parse(store.getItem(USER_TABS_STORAGE_KEY) || '{}');
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
    } catch { return {}; }
  };
  const write = value => {
    if (!store) return;
    try { store.setItem(USER_TABS_STORAGE_KEY, JSON.stringify(value)); } catch { /* storage unavailable */ }
  };
  return {
    getTabs() {
      const saved = read();
      return USER_TAB_DEFAULTS.map(tab => ({
        ...tab,
        user: true,
        expressions: Array.isArray(saved[tab.id]) ? saved[tab.id] : [],
      }));
    },
    addExpression(tabId, expr) {
      if (!USER_TAB_DEFAULTS.some(tab => tab.id === tabId) || !expr) return false;
      const saved = read();
      const list = Array.isArray(saved[tabId]) ? saved[tabId] : [];
      saved[tabId] = [{ ...expr }, ...list].slice(0, 24);
      write(saved);
      return true;
    },
    removeExpression(tabId, index) {
      if (!USER_TAB_DEFAULTS.some(tab => tab.id === tabId)) return false;
      const saved = read();
      const list = Array.isArray(saved[tabId]) ? saved[tabId] : [];
      if (!Number.isInteger(index) || index < 0 || index >= list.length) return false;
      list.splice(index, 1);
      saved[tabId] = list;
      write(saved);
      return true;
    },
  };
}

function resolveUserTabStore(storage) {
  const factory = tabModule?.createUserTabStore;
  if (typeof factory === 'function') {
    try {
      const store = factory(storage);
      if (store && typeof store.getTabs === 'function') return store;
    } catch { /* use the local store */ }
  }
  return createFallbackUserTabStore(storage);
}

function defaultStorage() {
  try { return typeof window !== 'undefined' ? window.localStorage : null; } catch { return null; }
}

/** Insert a tabbed-bar expression into the editor. */
export function insertExpression(editor, expr) {
  if (!editor || !expr) return false;
  if (expr.ast) {
    const raw = expr.ast;
    const nodes = raw.type === 'math' ? raw.children : (Array.isArray(raw) ? raw : [raw]);
    editor.insertNodes(A.clone(nodes));
    return true;
  }
  if (expr.nodes) {
    editor.insertNodes(A.clone(Array.isArray(expr.nodes) ? expr.nodes : [expr.nodes]));
    return true;
  }
  if (expr.latex) {
    try {
      const parsed = parseLatex(expr.latex);
      editor.insertNodes(parsed.doc.children);
      return true;
    } catch {
      return false;
    }
  }
  if (expr.spec) {
    editor.insertTemplate(expr.spec);
    return true;
  }
  return false;
}

function insertTemplatePick(editor, spec, opts = {}) {
  if (!editor || !spec) return false;
  if (typeof templateModule.insertTemplateChoice === 'function') {
    try { templateModule.insertTemplateChoice(editor, spec, opts); return true; } catch { /* fall through */ }
  }
  editor.insertTemplate(spec, opts);
  return true;
}

function insertSymbolPick(editor, char, item) {
  if (!editor) return false;
  if (item && typeof symbolModule.insertSymbolMenuItem === 'function') {
    try { symbolModule.insertSymbolMenuItem(editor, item); return true; } catch { /* fall through */ }
  }
  if (item && item.kind === 'space' && item.width) {
    const node = item.width === 'custom' ? A.space('custom', item.em ?? 0.25) : A.space(item.width);
    editor.insertNodes([node]);
    return true;
  }
  if (char) {
    if (typeof editor.insertSymbol === 'function') editor.insertSymbol(char);
    else editor.insertText?.(char);
    return true;
  }
  return false;
}

function insertSmallPick(editor, entry, meta) {
  if (!editor || !entry) return false;
  if (meta?.scope === 'tab' && entry.kind === 'expression') {
    if (typeof tabModule.insertTabSmallBarItem === 'function') {
      try { tabModule.insertTabSmallBarItem(editor, entry); return true; } catch { /* fall through */ }
    }
    return insertExpression(editor, entry);
  }
  if (entry.kind === 'template' && entry.spec) {
    return insertTemplatePick(editor, entry.spec, { replace: !!meta?.replace });
  }
  if (typeof symbolModule.insertSmallBarItem === 'function') {
    try { symbolModule.insertSmallBarItem(editor, entry); return true; } catch { /* fall through */ }
  }
  if (entry.kind === 'expression') return insertExpression(editor, entry);
  if (entry.kind === 'script' && typeof editor.startScript === 'function') {
    editor.startScript(entry.script);
    return true;
  }
  if (entry.kind === 'template' || entry.kind === 'script') {
    if (entry.spec) { return insertTemplatePick(editor, entry.spec, { replace: !!meta?.replace }); }
  }
  return insertSymbolPick(editor, entry.char, entry);
}

function insertExpressionPick(editor, expr) {
  if (!editor || !expr) return false;
  if (typeof tabModule.insertExpression === 'function') {
    try { tabModule.insertExpression(editor, expr); return true; } catch { /* fall through */ }
  }
  return insertExpression(editor, expr);
}

function expressionName(editor, getExpressionName) {
  const custom = typeof getExpressionName === 'function' ? getExpressionName() : '';
  if (custom) return String(custom).slice(0, 28);
  const latex = editor?.getLatex?.() || '';
  if (!latex) return 'Equation';
  return latex.length > 26 ? `${latex.slice(0, 25)}…` : latex;
}

function tabName(tabs, tabId) {
  const tab = tabs.find(item => item.id === tabId);
  return tab?.name || 'Fill tab';
}

/**
 * Mount the toolbar for one editor. Returns the controller plus refresh().
 */
export function mountClassicToolbarForEditor(host, options = {}) {
  const editor = options.editor || null;
  const storage = options.storage !== undefined ? options.storage : defaultStorage();
  const store = resolveUserTabStore(storage);
  const labels = options.labels || {};

  const collectData = () => {
    const templates = readTemplateMenus();
    const symbols = readSymbols(options.symbolsData || null);
    const moduleTabs = readTabs();
    const tabs = [];
    const push = tab => {
      if (!tab) return;
      const index = tabs.findIndex(item => item.id === tab.id);
      if (index >= 0) tabs[index] = { ...tabs[index], ...tab, user: !!(tab.user || tabs[index].user) };
      else tabs.push({ ...tab });
    };
    for (const tab of moduleTabs.filter(tab => tab && !tab.user)) push(tab);
    let userTabs = [];
    try { userTabs = store?.getTabs?.() || []; } catch { userTabs = []; }
    if (!Array.isArray(userTabs)) userTabs = [];
    if (!userTabs.length) userTabs = moduleTabs.filter(tab => tab && tab.user);
    if (!userTabs.length) userTabs = USER_TAB_DEFAULTS.map(tab => ({ ...tab, expressions: [] }));
    for (const tab of userTabs) push({ ...tab, user: true });
    return {
      templateMenus: templates,
      symbolMenus: symbols.menus,
      smallBar: symbols.smallBar,
      tabs,
    };
  };

  const renderPreview = (item, kind) => {
    if (kind === 'template' && typeof templateModule.templatePreviewSvg === 'function') {
      try {
        const key = item?.spec?.id || item?.spec || item?.id || item;
        const rendered = templateModule.templatePreviewSvg(key, { fontSize: 16, editing: false, padding: 0.08, color: 'currentColor' });
        if (typeof rendered === 'string' && rendered.trim()) return rendered;
        if (rendered && typeof rendered.svg === 'string' && rendered.svg.trim()) return rendered.svg;
      } catch { /* fall back to the built-in preview */ }
    }
    return null;
  };

  let toolbar = null;
  toolbar = mountClassicToolbar(host, {
    data: collectData(),
    labels,
    renderPreview,
    onInsertTemplate(spec, item, opts) {
      if (!editor || !spec) return;
      insertTemplatePick(editor, spec, opts);
      editor.focus?.();
    },
    onInsertSymbol(char, item) {
      if (!editor) return;
      insertSymbolPick(editor, char, item);
      editor.focus?.();
    },
    onInsertSmallBar(entry, meta) {
      if (!editor) return;
      insertSmallPick(editor, entry, meta);
      editor.focus?.();
    },
    onInsertScript(script) {
      if (!editor) return;
      editor.startScript?.(script);
      editor.focus?.();
    },
    onInsertExpression(expr) {
      if (!editor) return;
      insertExpressionPick(editor, expr);
      editor.focus?.();
    },
    onAddUserExpression(tabId) {
      if (!editor) return;
      const children = A.clone(editor.doc?.children || []);
      if (!children.length) {
        options.onToast?.('Build an equation first', 'error', 1800);
        return;
      }
      const expr = {
        id: `user-${Date.now().toString(36)}`,
        name: expressionName(editor, options.getExpressionName),
        latex: editor.getLatex?.() || '',
        ast: children,
        createdAt: Date.now(),
      };
      const added = store?.addExpression?.(tabId, expr);
      if (added === false) {
        options.onToast?.('This tab cannot hold expressions', 'error', 1800);
        return;
      }
      toolbar.setData(collectData());
      toolbar.setActiveTab(tabId);
      options.onToast?.(`Saved to ${tabName(collectData().tabs, tabId)}`, 'success', 1500);
    },
    onRemoveUserExpression(tabId, index) {
      store?.removeExpression?.(tabId, index);
      toolbar.setData(collectData());
      toolbar.setActiveTab(tabId);
    },
  });

  return {
    toolbar,
    store,
    refresh() { toolbar.setData(collectData()); },
  };
}

export default { mountClassicToolbarForEditor, insertExpression, createFallbackUserTabStore };
