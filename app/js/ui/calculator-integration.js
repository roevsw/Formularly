/**
 * Formularly — calculator workspace wiring for the application shell.
 *
 * `initCalculatorPanel(ctx)` mounts the calculator into the Calculator
 * workspace tab, publishes it on window.EquationEditor.api.calculator, adds
 * keyboard navigation for the workspace mode tabs and registers the
 * Alt+Shift+C shortcut that opens the calculator and focuses its entry.
 *
 * The application shell only needs two lines:
 *   import { initCalculatorPanel } from './ui/calculator-integration.js';
 *   initCalculatorPanel({ state, toast, copyText, selectPanel });
 */
import { mountCalculatorPanel, CALCULATOR_PANEL_HTML } from './calculator-panel.js';
import { attachNaturalEntry } from './calculator-natural-entry.js';

const TAB_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="2.5" width="14" height="19" rx="2.5"/><path d="M8 6.5h8M8.5 11h1M12 11h1M15.5 11h.01M8.5 14.5h1M12 14.5h1M15.5 14.5h.01M8.5 18h1M12 18h1M15.5 18h.01"/></svg>';

/** Add the calculator tab and panel to the shell when the HTML fragment was not used. */
export function ensureCalculatorMarkup(doc) {
  let injectedTab = false;
  if (!doc.querySelector('[data-panel-content="calculator"]')) {
    const contextPanel = doc.querySelector('#context-panel');
    if (contextPanel) {
      const section = doc.createElement('div');
      section.className = 'panel-content';
      section.dataset.panelContent = 'calculator';
      section.id = 'panel-calculator';
      section.setAttribute('role', 'region');
      section.setAttribute('aria-label', 'Scientific calculator');
      section.innerHTML = CALCULATOR_PANEL_HTML;
      contextPanel.appendChild(section);
    }
  }
  if (!doc.querySelector('.mode-tab[data-panel="calculator"]')) {
    const nav = doc.querySelector('.mode-tabs');
    if (nav) {
      const tab = doc.createElement('button');
      tab.className = 'mode-tab';
      tab.dataset.panel = 'calculator';
      tab.id = 'tab-calculator';
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', 'false');
      tab.setAttribute('aria-controls', 'panel-calculator');
      tab.innerHTML = `${TAB_ICON}Calculator`;
      const anchor = nav.querySelector('.mode-tab[data-panel="history"]');
      if (anchor) nav.insertBefore(tab, anchor);
      else nav.appendChild(tab);
      injectedTab = true;
    }
  }
  const panel = doc.querySelector('[data-panel-content="calculator"]');
  const tab = doc.querySelector('.mode-tab[data-panel="calculator"]');
  if (panel && tab && !panel.id) {
    panel.id = 'panel-calculator';
    tab.setAttribute('aria-controls', 'panel-calculator');
    if (!tab.id) tab.id = 'tab-calculator';
  }
  if (panel && tab) {
    // Keep ARIA relationships complete even when the fragment was pasted verbatim.
    if (!tab.getAttribute('aria-controls') && panel.id) tab.setAttribute('aria-controls', panel.id);
  }
  return { injectedTab, tab, panel };
}

/** Arrow-key navigation for the workspace mode tabs (WAI-ARIA tablist pattern). */
export function wireModeTabKeyboard(doc) {
  const nav = doc.querySelector('.mode-tabs');
  if (!nav || nav.dataset.calcTabKeys === '1') return false;
  nav.dataset.calcTabKeys = '1';
  nav.addEventListener('keydown', e => {
    const tabs = [...nav.querySelectorAll('.mode-tab')];
    const current = tabs.indexOf(doc.activeElement);
    if (current < 0) return;
    let next = current;
    if (e.key === 'ArrowRight') next = (current + 1) % tabs.length;
    else if (e.key === 'ArrowLeft') next = (current - 1 + tabs.length) % tabs.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = tabs.length - 1;
    else return;
    e.preventDefault();
    // Reveal first without the browser scrolling the strip, then select.
    tabs[next].focus({ preventScroll: true });
    tabs[next].click();
  });
  return true;
}

/** Alt+Shift+C opens the Calculator tab and focuses the entry line. */
export function wireCalculatorShortcut(doc, controller, selectPanel) {
  if (doc.documentElement.dataset.calcShortcut === '1') return false;
  doc.documentElement.dataset.calcShortcut = '1';
  doc.addEventListener('keydown', e => {
    if (e.defaultPrevented) return;
    const mod = e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey;
    if (!mod) return;
    if (e.code === 'KeyC' || e.key === 'C' || e.key === 'c') {
      e.preventDefault();
      selectPanel('calculator');
      controller.focus();
    }
  });
  return true;
}

/**
 * Mount the calculator workspace panel into the shell.
 *
 * @param {object} [ctx] { state, toast, copyText, selectPanel, editor, onInsert, document }
 * @returns {object|null} calculator controller
 */
export function initCalculatorPanel(ctx = {}) {
  const doc = ctx.document || (typeof document !== 'undefined' ? document : null);
  if (!doc) return null;
  const { injectedTab, tab, panel } = ensureCalculatorMarkup(doc);
  if (!panel) return null;

  const state = ctx.state || null;
  const toast = typeof ctx.toast === 'function' ? ctx.toast : (typeof window !== 'undefined' && window.EquationEditor?.api?.toast) || null;
  const copyText = ctx.copyText || null;
  const selectPanel = ctx.selectPanel || (name => {
    doc.querySelectorAll('.mode-tab').forEach(t => {
      const on = t.dataset.panel === name;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', String(on));
    });
    doc.querySelectorAll('.panel-content').forEach(p => p.classList.toggle('active', p.dataset.panelContent === name));
  });

  const controller = mountCalculatorPanel(panel, {
    document: doc,
    toast,
    copyText,
    editor: ctx.editor || null,
    onInsert: ctx.onInsert || (payload => {
      const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
      const api = win && win.EquationEditor && win.EquationEditor.api;
      const done = () => {
        if (state && state.editor && typeof state.editor.focus === 'function') state.editor.focus();
        if (toast) toast(payload.kind === 'equation' ? 'Inserted expression and result into the editor' : 'Inserted into the editor', 'success');
        return true;
      };
      if (api && typeof api.insertLatex === 'function') {
        api.insertLatex(payload.latex);
        return done();
      }
      // Optional editor bridge: window.FormularlyBridge.insertPayload(payload).
      const bridge = win && win.FormularlyBridge;
      if (bridge && typeof bridge.insertPayload === 'function') {
        try {
          bridge.insertPayload({ mode: payload.kind, text: payload.text, latex: payload.latex, result: payload.result || null });
          return done();
        } catch { /* fall through to the DOM event */ }
      }
      // Optional DOM handshake: a host may cancel formularly:insert-into-editor.
      if (typeof CustomEvent === 'function') {
        const ev = new CustomEvent('formularly:insert-into-editor', {
          detail: { payload: { mode: payload.kind, text: payload.text, latex: payload.latex, result: payload.result || null } },
          cancelable: true,
        });
        if (!doc.dispatchEvent(ev)) return done();
      }
      return false;
    }),
  });
  if (ctx.naturalEntry !== false) attachNaturalEntry(controller, panel, ctx);

  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  if (win) {
    win.EquationEditor = win.EquationEditor || {};
    win.EquationEditor.api = win.EquationEditor.api || {};
    win.EquationEditor.api.calculator = controller;
    win.EquationEditor.api.openCalculator = (expression) => {
      selectPanel('calculator');
      if (expression !== undefined && expression !== null) controller.setExpression(String(expression));
      controller.focus();
      return controller;
    };
  }

  if (injectedTab && tab) tab.addEventListener('click', () => selectPanel('calculator'));
  wireModeTabKeyboard(doc);
  wireCalculatorShortcut(doc, controller, selectPanel);
  wireCalculatorBridge(doc, controller, selectPanel, win);
  return controller;
}

/**
 * Optional bridge used by the editor-to-calculator integration:
 *   document.dispatchEvent(new CustomEvent('formularly:send-to-calculator', { detail: { latex, run } }))
 *   window.FormularlyCalculator.setInput('2+2'); window.FormularlyCalculator.run();
 */
export function wireCalculatorBridge(doc, controller, selectPanel, win) {
  if (doc.documentElement.dataset.calcBridge === '1') return false;
  doc.documentElement.dataset.calcBridge = '1';
  doc.addEventListener('formularly:send-to-calculator', e => {
    const detail = (e && e.detail) || {};
    const text = typeof detail === 'string' ? detail : (detail.latex || detail.text || detail.expression || '');
    selectPanel('calculator');
    controller.setExpression(String(text || ''));
    if (detail && (detail.run || detail.autoEvaluate)) controller.submit();
    controller.focus();
  });
  if (win && !win.FormularlyCalculator) {
    win.FormularlyCalculator = {
      setInput(text, opts = {}) {
        selectPanel('calculator');
        controller.setExpression(String((opts && opts.latex) || text || ''));
        if (opts && opts.run) controller.submit();
        return true;
      },
      getInput() { return controller.getExpression(); },
      setMode(mode) {
        if (typeof mode === 'string') controller.setMode({ angleMode: mode });
        else if (mode && typeof mode === 'object') controller.setMode(mode);
        return true;
      },
      run() { return controller.submit(); },
      getResult() {
        const result = controller.getState().result;
        return result ? { latex: result.latex, text: result.display, error: null } : null;
      },
      controller,
    };
  }
  return true;
}

export default { initCalculatorPanel, ensureCalculatorMarkup, wireModeTabKeyboard, wireCalculatorShortcut, wireCalculatorBridge };
