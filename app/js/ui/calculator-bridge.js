/**
 * Formularly — editor ↔ calculator bridge.
 *
 * Sends the editor's current equation or selection to the calculator,
 * inserts calculator expressions/results back as real AST nodes, and wires
 * copy/paste and drag-and-drop in both directions.
 *
 * Integration:
 *   import { installCalculatorBridge } from './ui/calculator-bridge.js';
 *   const bridge = installCalculatorBridge({ editor: state.editor, toast });
 *   // Calculator panel registers itself when mounted:
 *   window.FormularlyBridge.registerCalculator(host);
 *
 * Host contract (all methods optional except setInput):
 *   setInput(text, { mode, latex, plain, kind, payload })
 *   getInput() → string
 *   setMode(mode)
 *   run() → void | Promise<result>
 *   getResult() → result object | string | null
 *   focus()
 * Result objects may be a LaTeX/plain string or
 *   { latex, result_latex, ast, solutions, solutions_latex, exact, decimal, value, text, result, variable, error }.
 */
import * as A from '../core/ast.js';
import {
  MIME, normalizePayload, normalizeCalculatorResult, buildInsertionAst, astFromPayload,
  payloadFromAst, payloadFromText, payloadFromHistoryEntry, toMathMLSafe, writeDataTransfer,
  readDataTransfer, formatSolutions, guessVariable,
} from '../core/transfer.js';
import { installEditorSelection } from './editor-selection.js';

let activeHost = null;
let singleton = null;

/**
 * Accept both the canonical host shape (setInput/getResult) and controller-style
 * objects used by calculator panels (setExpression/getExpression/evaluate/getState).
 */
export function adaptCalculatorHost(host) {
  if (!host || typeof host !== 'object') return host;
  if (typeof host.setInput === 'function') return host;
  const canSet = typeof host.setExpression === 'function' || typeof host.setInput === 'function';
  const canGet = typeof host.getExpression === 'function' || typeof host.getInput === 'function';
  if (!canSet && !canGet && typeof host.evaluate !== 'function') return host;
  return {
    __adapted: true,
    __raw: host,
    setInput(text) {
      if (typeof host.setExpression === 'function') host.setExpression(String(text ?? ''));
      else if (typeof host.setInput === 'function') host.setInput(String(text ?? ''));
    },
    getInput() {
      if (typeof host.getExpression === 'function') return String(host.getExpression() ?? '');
      if (typeof host.getInput === 'function') return String(host.getInput() ?? '');
      return '';
    },
    setMode(mode) {
      if (typeof host.setMode === 'function') {
        try { host.setMode(mode); } catch { /* controller-specific mode shape */ }
      }
    },
    run() {
      if (typeof host.evaluate === 'function') return host.evaluate();
      if (typeof host.submit === 'function') return host.submit();
      if (typeof host.run === 'function') return host.run();
      return null;
    },
    getResult() {
      if (typeof host.getResult === 'function') { try { const r = host.getResult(); if (r != null) return r; } catch { /* */ } }
      if (typeof host.getState === 'function') {
        try {
          const st = host.getState();
          const r = st && (st.result ?? st.lastResult);
          if (r != null) return r;
        } catch { /* */ }
      }
      return null;
    },
    focus() { try { host.focus?.(); } catch { /* */ } },
  };
}

export function registerCalculatorHost(host) {
  activeHost = host ? adaptCalculatorHost(host) : null;
  if (singleton) singleton._attachHost(activeHost);
  return activeHost;
}
export function unregisterCalculatorHost(host) {
  if (!host || activeHost === host || activeHost?.__raw === host) activeHost = null;
}
export function getCalculatorHost() {
  if (activeHost) return activeHost;
  if (typeof window !== 'undefined') {
    if (window.FormularlyCalculator) return adaptCalculatorHost(window.FormularlyCalculator);
    const controller = window.EquationEditor?.api?.calculator;
    if (controller && (typeof controller.setInput === 'function' || typeof controller.setExpression === 'function')) {
      return adaptCalculatorHost(controller);
    }
  }
  return null;
}

const DRAG_TYPES = [MIME.AST, MIME.EDITOR_AST, MIME.LATEX, MIME.CHEM, MIME.TEXT, MIME.HTML];

export class CalculatorBridge {
  constructor(opts = {}) {
    if (!opts.editor) throw new Error('installCalculatorBridge requires an editor instance');
    this.editor = opts.editor;
    this.doc = opts.document || (typeof document !== 'undefined' ? document : null);
    this.win = opts.window || (typeof window !== 'undefined' ? window : null);
    this.toast = opts.toast || ((message, type = 'info', ms) => this._defaultToast(message, type, ms));
    this.host = opts.host ? adaptCalculatorHost(opts.host) : null;
    this.options = { autoUi: true, ...opts };
    this.selection = installEditorSelection(this.editor);
    this.lastSent = null;
    this.lastResult = null;
    this.pendingRequest = null;
    this.internalClipboard = null;
    this._cleanup = [];
    this._installed = false;
    this._ui = {};
  }

  // ------------------------------------------------------------------------
  // Install / teardown
  // ------------------------------------------------------------------------
  install() {
    if (this._installed) return this;
    this._installed = true;
    if (this.options.autoUi !== false) this._buildUi();
    else this._bindExistingUi();
    this._bindKeyboard();
    this._bindDocumentEvents();
    this._bindEditorDrop();
    this._bindCalculatorAutoDrop();
    if (this.win) {
      this.win.FormularlyBridge = this;
      this.win.FormularlyCalculatorBridge = this;
    }
    return this;
  }

  destroy() {
    for (const off of this._cleanup) { try { off(); } catch { /* */ } }
    this._cleanup = [];
    if (this._ui.group?.parentNode) this._ui.group.parentNode.removeChild(this._ui.group);
    if (this._ui.hint?.parentNode) this._ui.hint.parentNode.removeChild(this._ui.hint);
    this._installed = false;
    if (this.win?.FormularlyBridge === this) delete this.win.FormularlyBridge;
  }

  _on(target, type, handler, opts) {
    if (!target) return;
    target.addEventListener(type, handler, opts);
    this._cleanup.push(() => target.removeEventListener(type, handler, opts));
  }

  _emit(name, detail) {
    if (!this.doc?.dispatchEvent) return true;
    try {
      return this.doc.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, cancelable: true }));
    } catch {
      return true;
    }
  }

  _defaultToast(message, type = 'info', ms = 2600) {
    if (!this.doc) { return null; }
    let container = this.doc.getElementById('toast-container');
    if (!container) {
      container = this.doc.createElement('div');
      container.id = 'toast-container';
      container.className = 'toast-container';
      container.setAttribute('aria-live', 'polite');
      this.doc.body.appendChild(container);
    }
    const el = this.doc.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transition = 'opacity .2s';
      setTimeout(() => el.remove(), 220);
    }, ms);
    return el;
  }

  _setStatus(text) {
    const el = this._ui.status || this.doc?.getElementById('calc-bridge-status');
    if (el) el.textContent = text || '';
  }

  // ------------------------------------------------------------------------
  // UI
  // ------------------------------------------------------------------------
  _buildUi() {
    const doc = this.doc;
    if (!doc) return;
    const toolbar = doc.querySelector('.editor-toolbar');
    const mount = this.editor.mount;
    const card = mount?.closest('.editor-card') || mount?.parentElement || null;

    const group = doc.createElement('div');
    group.className = 'tool-group calc-bridge-group';
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', 'Calculator integration');
    group.innerHTML = `
      <button type="button" class="tool-btn text-btn calc-bridge-btn calc-bridge-primary" id="btn-calculate" title="Send the equation or selection to the calculator (Ctrl+Enter)" aria-keyshortcuts="Control+Enter Meta+Enter"><svg aria-hidden="true"><use href="#i-play"/></svg><span>Calculate</span></button>
      <button type="button" class="tool-btn text-btn calc-bridge-btn" id="btn-insert-result" title="Insert the calculator result at the caret as an equation (Ctrl+Shift+Enter)" aria-keyshortcuts="Control+Shift+Enter Meta+Shift+Enter"><span>Insert result</span></button>
      <button type="button" class="tool-btn text-btn calc-bridge-btn" id="btn-insert-equation" title="Insert expression = result into the editor"><span>Insert =</span></button>
      <label class="calc-bridge-mode-wrap" title="Calculator mode">
        <span class="sr-only">Calculator mode</span>
        <select class="calc-bridge-mode" id="calc-bridge-mode" aria-label="Calculator mode">
          <option value="auto">Auto mode</option>
          <option value="calculate">Calculate</option>
          <option value="solve">Solve</option>
          <option value="integrate">Integrate</option>
          <option value="differentiate">Differentiate</option>
          <option value="balance">Balance reaction</option>
          <option value="predict">Predict products</option>
          <option value="simplify">Simplify</option>
          <option value="factor">Factor</option>
        </select>
      </label>
      <button type="button" class="tool-btn text-btn calc-bridge-drag" id="btn-drag-equation" draggable="true" title="Drag the equation or selection into the calculator (or press to copy)" aria-label="Drag to calculator"><span>Drag to calculator</span></button>
    `;
    if (toolbar) {
      const spacer = toolbar.querySelector('.toolbar-spacer');
      if (spacer) toolbar.insertBefore(group, spacer); else toolbar.appendChild(group);
    } else if (card) {
      card.insertBefore(group, card.firstChild);
    }
    this._ui.group = group;

    const hint = doc.createElement('div');
    hint.className = 'calc-drop-hint';
    hint.id = 'calc-drop-hint';
    hint.setAttribute('aria-hidden', 'true');
    hint.innerHTML = '<strong>Drop to insert</strong><span>Release an expression, result or reaction in the editor</span>';
    if (card) card.appendChild(hint);
    this._ui.hint = hint;
    if (card) card.classList.add('calc-editor-card');
    mount?.classList.add('calc-editor-dropzone');

    const status = doc.getElementById('calc-bridge-status') || (() => {
      const footerRight = doc.querySelector('.editor-footer .status-items.right');
      if (!footerRight) return null;
      const span = doc.createElement('span');
      span.id = 'calc-bridge-status';
      span.className = 'calc-bridge-status';
      span.setAttribute('role', 'status');
      span.setAttribute('aria-live', 'polite');
      footerRight.appendChild(span);
      return span;
    })();
    this._ui.status = status;

    this._wireControlGroup(group);
  }

  _wireControlGroup(group) {
    if (!group || group.dataset.calcBridgeBound) return;
    group.dataset.calcBridgeBound = '1';
    const btn = id => group.querySelector(`#${id}`);
    this._on(btn('btn-calculate'), 'click', () => this.sendToCalculator());
    this._on(btn('btn-insert-result'), 'click', () => this.insertCalculatorResult({ form: 'result' }));
    this._on(btn('btn-insert-equation'), 'click', () => this.insertCalculatorResult({ form: 'both' }));
    this._ui.mode = group.querySelector('#calc-bridge-mode');
    const dragBtn = btn('btn-drag-equation');
    if (dragBtn) {
      this._on(dragBtn, 'dragstart', e => {
        const payload = this.getEditorPayload();
        if (!payload || payload.kind === 'empty') { e.preventDefault(); return; }
        writeDataTransfer(e.dataTransfer, payload);
        dragBtn.classList.add('calc-dragging');
        this._setStatus(`Dragging ${payload.kind === 'chem' ? 'reaction' : 'equation'} to calculator`);
      });
      this._on(dragBtn, 'dragend', () => {
        dragBtn.classList.remove('calc-dragging');
        this._setStatus('');
      });
      this._on(dragBtn, 'click', () => {
        // Keyboard / copy fallback for the drag handle.
        const payload = this.getEditorPayload();
        if (!payload || payload.kind === 'empty') { this.toast('Write an equation in the editor first.', 'info'); return; }
        this.copyPayload(payload, { label: 'Equation copied — paste it in the calculator' });
      });
      this._on(dragBtn, 'keydown', e => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          dragBtn.click();
        }
      });
    }
  }

  _bindExistingUi() {
    const doc = this.doc;
    if (!doc) return;
    const group = doc.querySelector('.calc-bridge-group');
    if (group) {
      this._ui.group = group;
      this._wireControlGroup(group);
    }
    this._ui.hint = doc.getElementById('calc-drop-hint') || doc.querySelector('.calc-drop-hint');
    const mount = this.editor.mount;
    const card = mount?.closest?.('.editor-card') || mount?.parentElement || null;
    if (card) card.classList.add('calc-editor-card');
    mount?.classList.add('calc-editor-dropzone');
    this._ui.status = doc.getElementById('calc-bridge-status');
  }

  // ------------------------------------------------------------------------
  // Keyboard and document events
  // ------------------------------------------------------------------------
  _bindKeyboard() {
    if (!this.doc) return;
    this._on(this.doc, 'keydown', e => {
      const mod = e.ctrlKey || e.metaKey;
      if (!mod || e.altKey || e.key !== 'Enter') return;
      const backdrop = this.doc.getElementById('modal-backdrop');
      if (backdrop && !backdrop.hidden) return;
      e.preventDefault();
      e.stopPropagation();
      if (e.shiftKey) this.insertCalculatorResult({ form: 'both' });
      else if (this._isInCalculatorSurface(e.target)) this._runCalculatorFromSurface();
      else this.sendToCalculator();
    });
  }

  _isInCalculatorSurface(el) {
    if (!el || !el.closest) return false;
    return !!el.closest('[data-calc-input], [data-calc-entry], #calc-entry, [data-calc-root], [data-calc-surface], .calculator-panel, #panel-calculator, .calc-panel, [data-panel-content="calculator"], [data-panel-content="calc"]');
  }

  _runCalculatorFromSurface() {
    const host = this.resolveHost();
    if (host && typeof host.run === 'function') {
      try { const r = host.run(); if (r && typeof r.catch === 'function') r.catch(err => this.toast(`Calculator error: ${err.message || err}`, 'error')); return true; } catch (err) { this.toast(`Calculator error: ${err.message || err}`, 'error'); return false; }
    }
    const run = this.doc?.querySelector('[data-calc-run], #calc-run, #calc-evaluate');
    if (run && !run.disabled) { run.click(); return true; }
    return false;
  }

  _bindDocumentEvents() {
    if (!this.doc) return;
    this._on(this.doc, 'formularly:insert-into-editor', e => {
      e.preventDefault?.();
      const d = e.detail || {};
      if (d.payload && d.expression === undefined && d.result === undefined) this.insertIntoEditor(d.payload, d.opts || d);
      else if (d.expression !== undefined || d.result !== undefined) this.insertExpressionResult(d.expression, d.result, d);
      else this.insertIntoEditor(d, d.opts || d);
    });
    this._on(this.doc, 'formularly:send-to-calculator', e => {
      const d = e.detail || {};
      if (d && typeof d === 'object' && (d.input !== undefined || d.payload !== undefined || d.latex !== undefined || d.text !== undefined)) {
        this.sendToCalculator({ input: d.input ?? d.payload ?? d.latex ?? d.text, mode: d.mode });
      } else if (typeof d === 'string') {
        this.sendToCalculator({ input: d });
      } else {
        this.sendToCalculator();
      }
    });
    this._on(this.doc, 'formularly:calculator-result', e => {
      this.lastResult = e.detail?.result !== undefined ? e.detail.result : e.detail;
    });
    this._on(this.doc, 'formularly:calculator-ready', e => {
      const host = e.detail?.host || e.detail;
      if (host && typeof host.setInput === 'function') this.registerCalculator(host);
    });
  }

  _bindEditorDrop() {
    const mount = this.editor.mount;
    const card = mount?.closest?.('.editor-card') || mount;
    if (!card) return;
    let depth = 0;
    const accepts = e => this._dragTypes(e).some(t => DRAG_TYPES.includes(t));
    const hasFiles = e => {
      try { return [...(e.dataTransfer?.types || [])].includes('Files'); } catch { return false; }
    };
    const show = on => {
      card.classList.toggle('calc-drop-over', on);
      mount?.classList.toggle('calc-drop-active', on);
      if (this._ui.hint) this._ui.hint.setAttribute('aria-hidden', String(!on));
      if (on) this._setStatus('Drop to insert into editor');
    };
    // Capture phase preempts the app's generic drop handler so payloads are not inserted twice.
    this._on(card, 'dragenter', e => { if (!accepts(e) || hasFiles(e)) return; e.preventDefault(); depth += 1; show(true); }, true);
    this._on(card, 'dragover', e => {
      if (!accepts(e) || hasFiles(e)) return;
      e.preventDefault();
      e.stopPropagation();
      try { e.dataTransfer.dropEffect = 'copy'; } catch { /* */ }
      show(true);
    }, true);
    this._on(card, 'dragleave', e => {
      if (!accepts(e) && !card.classList.contains('calc-drop-over')) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0 || (e.relatedTarget && !card.contains(e.relatedTarget))) { depth = 0; show(false); }
    }, true);
    this._on(card, 'drop', e => {
      if (hasFiles(e)) return; // let the app's file drop handler run
      if (!accepts(e)) return;
      e.preventDefault();
      e.stopPropagation();
      depth = 0;
      show(false);
      const payload = readDataTransfer(e.dataTransfer);
      if (!payload || payload.kind === 'empty') { this.toast('Nothing to insert from that drop.', 'info'); return; }
      this.insertIntoEditor(payload);
    }, true);
  }

  _bindCalculatorAutoDrop() {
    if (!this.doc) return;
    const surfaceSelector = '[data-calc-surface], .calc-panel, [data-calc-root], #panel-calculator, [data-panel-content="calculator"], [data-panel-content="calc"]';
    const surfaceOf = target => (target && typeof target.closest === 'function' ? target.closest(surfaceSelector) : null);
    const accepts = e => this._dragTypes(e).some(t => DRAG_TYPES.includes(t));
    this._on(this.doc, 'dragover', e => {
      const surface = surfaceOf(e.target);
      if (!surface || !accepts(e)) return;
      e.preventDefault();
      try { e.dataTransfer.dropEffect = 'copy'; } catch { /* */ }
      surface.classList.add('calc-drop-over');
    });
    this._on(this.doc, 'dragleave', e => {
      const surface = surfaceOf(e.target);
      if (surface && !(e.relatedTarget && surface.contains(e.relatedTarget))) surface.classList.remove('calc-drop-over');
    });
    this._on(this.doc, 'drop', e => {
      const surface = surfaceOf(e.target);
      if (!surface || !accepts(e)) return;
      e.preventDefault();
      surface.classList.remove('calc-drop-over');
      const payload = readDataTransfer(e.dataTransfer);
      if (!payload || payload.kind === 'empty' || payload.kind === 'files') return;
      this._deliverToCalculator(payload, this.resolveHost());
    });
  }

  _deliverToCalculator(payload, host) {
    const p = normalizePayload(payload);
    if (!p || p.kind === 'empty') return false;
    const cleanChem = p.kind === 'chem' && p.chem ? `\\ce{${p.chem}}` : '';
    const request = {
      text: cleanChem || p.latex || p.plain || '', latex: cleanChem || p.latex || '', plain: p.plain || '',
      chem: p.chem || '', kind: p.kind || 'plain', mode: p.mode || 'calculate', payload: p,
      source: p.source || 'drop', time: Date.now(),
    };
    this.lastSent = request;
    this.pendingRequest = request;
    const target = host || this.resolveHost();
    if (target && typeof target.setInput === 'function') {
      try {
        target.setMode?.(request.mode);
        target.setInput(request.text, { mode: request.mode, latex: request.latex, plain: p.plain, kind: p.kind, payload: p, source: request.source });
        const out = typeof target.run === 'function' ? target.run({ mode: request.mode, source: request.source }) : null;
        if (out && typeof out.then === 'function') out.then(res => { if (res != null) this.lastResult = res; }).catch(err => this.toast(`Calculator error: ${err.message || err}`, 'error'));
        else if (out != null) this.lastResult = out;
        target.focus?.();
        this.pendingRequest = null;
        this._emit('formularly:calculator-sent', request);
        return true;
      } catch (err) {
        this.toast(`Calculator error: ${err.message || err}`, 'error');
        return false;
      }
    }
    if (this._domFallbackSend(request)) {
      this.pendingRequest = null;
      this._emit('formularly:calculator-sent', request);
      return true;
    }
    let handled = false;
    try {
      handled = !this.doc.dispatchEvent(new CustomEvent('formularly:calculator-send', { detail: request, bubbles: true, cancelable: true }));
    } catch { handled = false; }
    if (handled) { this.pendingRequest = null; this._emit('formularly:calculator-sent', request); }
    return handled;
  }

  _dragTypes(e) {
    try { return [...(e.dataTransfer?.types || [])]; } catch { return []; }
  }

  // ------------------------------------------------------------------------
  // Host plumbing
  // ------------------------------------------------------------------------
  resolveHost() {
    if (this.host) return this.host;
    const registered = getCalculatorHost();
    if (registered) return registered;
    return null;
  }

  registerCalculator(host) {
    this._attachHost(host);
    registerCalculatorHost(host);
    return this;
  }

  _attachHost(host) {
    this.host = host ? adaptCalculatorHost(host) : null;
    if (host && this.pendingRequest && typeof host.setInput === 'function' && this.options.autoFlush !== false) {
      const req = this.pendingRequest;
      this.pendingRequest = null;
      try {
        host.setMode?.(req.mode);
        host.setInput(req.text, { mode: req.mode, latex: req.latex, plain: req.plain, kind: req.kind, payload: req.payload, source: req.source });
        host.focus?.();
        this.toast('Calculator connected — equation sent', 'success', 1600);
      } catch (err) {
        this.toast(`Calculator error: ${err.message || err}`, 'error');
      }
    }
  }

  _domInput() {
    return this.doc?.querySelector('[data-calc-input], #calc-input, #calculator-input, #calculator-entry, #calc-entry, [data-calc-entry], [data-calculator-input], .calc-entry textarea, .calc-entry input');
  }

  _domFallbackSend(request) {
    const input = this._domInput();
    if (!input) return false;
    const value = request.text || request.latex || request.plain || '';
    if (input.isContentEditable) input.textContent = value;
    else {
      input.value = value;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
    }
    const modeSel = this.doc.querySelector('[data-calc-mode], #calc-mode, #calculator-mode');
    if (modeSel && request.mode) {
      try { modeSel.value = request.mode; modeSel.dispatchEvent(new Event('change', { bubbles: true })); } catch { /* */ }
    }
    const run = this.doc.querySelector('[data-calc-run], #calc-run, #calculator-run, #calc-evaluate, [data-calculator-run], #calc-equals, .calc-equals');
    if (run && !run.disabled) { try { run.click(); } catch { /* */ } }
    input.focus?.();
    return true;
  }

  // ------------------------------------------------------------------------
  // Editor → calculator
  // ------------------------------------------------------------------------
  getEditorPayload() {
    if (this.selection?.hasSelection?.()) {
      const p = this.selection.getPayload();
      p.source = 'editor-selection';
      return p;
    }
    const doc = this.editor.doc;
    if (!doc || !doc.children?.length) {
      return { kind: 'empty', mode: 'calculate', latex: '', plain: '', ast: null, source: 'editor' };
    }
    return payloadFromAst(doc, { source: 'editor' });
  }

  getUiMode() {
    const sel = this._ui.mode || this.doc?.getElementById('calc-bridge-mode');
    const v = sel?.value || 'auto';
    return v === 'auto' ? null : v;
  }

  setUiMode(mode) {
    const sel = this._ui.mode || this.doc?.getElementById('calc-bridge-mode');
    if (sel) sel.value = mode || 'auto';
  }

  /** Send the editor selection/equation (or an explicit input) to the calculator. */
  sendToCalculator(opts = {}) {
    let payload;
    if (opts.input !== undefined) payload = normalizePayload(opts.input);
    else if (opts.payload !== undefined) payload = normalizePayload(opts.payload);
    else payload = this.getEditorPayload();
    if (!payload || payload.kind === 'empty' || (!payload.latex && !payload.plain && !payload.ast)) {
      this.toast('Write an equation in the editor first.', 'info');
      return null;
    }
    const explicit = opts.mode || this.getUiMode();
    const mode = explicit || payload.mode || 'calculate';
    const cleanChem = payload.kind === 'chem' && payload.chem ? `\\ce{${payload.chem}}` : '';
    const request = {
      text: cleanChem || payload.latex || payload.plain || '',
      latex: cleanChem || payload.latex || '',
      plain: payload.plain || '',
      chem: payload.chem || '',
      kind: payload.kind || 'plain',
      mode,
      payload,
      source: payload.source || 'editor',
      time: Date.now(),
    };
    this.lastSent = request;
    this.pendingRequest = request;
    const host = this.resolveHost();
    if (host && typeof host.setInput === 'function') {
      try {
        host.setMode?.(mode);
        host.setInput(request.text, { mode, latex: payload.latex, plain: payload.plain, kind: payload.kind, payload, source: request.source });
        const out = typeof host.run === 'function' ? host.run({ mode, source: 'editor' }) : null;
        if (out && typeof out.then === 'function') {
          out.then(res => { if (res != null) this.lastResult = res; }).catch(err => this.toast(`Calculator error: ${err.message || err}`, 'error'));
        } else if (out != null) {
          this.lastResult = out;
        }
        host.focus?.();
        this.pendingRequest = null;
        this._setStatus(`Sent to calculator · ${mode}`);
        this.toast(`Sent to calculator · ${mode}`, 'success', 1600);
        this._emit('formularly:calculator-sent', request);
        return { ...request, handled: true };
      } catch (err) {
        const message = `Calculator error: ${err.message || err}`;
        this.toast(message, 'error');
        this._setStatus(message);
        return { ...request, handled: false, error: String(err.message || err) };
      }
    }
    // Event-based host or DOM fallback.
    let handled = false;
    try {
      const ev = new CustomEvent('formularly:calculator-send', { detail: request, bubbles: true, cancelable: true });
      handled = !this.doc.dispatchEvent(ev);
    } catch { handled = false; }
    if (!handled) handled = this._domFallbackSend(request);
    if (handled) {
      this.pendingRequest = null;
      this._setStatus(`Sent to calculator · ${mode}`);
      this.toast(`Sent to calculator · ${mode}`, 'success', 1600);
      return { ...request, handled: true };
    }
    this._setStatus('Calculator not connected');
    this.toast('Calculator panel is not open — open the Calculator tab and try again.', 'info', 3000);
    return { ...request, handled: false };
  }

  // ------------------------------------------------------------------------
  // Calculator → editor
  // ------------------------------------------------------------------------
  _isPayloadLike(x) {
    if (!x || typeof x !== 'object') return false;
    return x.type === 'math' || x.type === 'row' || x.type === 'template'
      || !!x.ast || x.plain != null || x.text != null
      || (typeof x.latex === 'string' && x.kind && x.solutions === undefined && x.exact === undefined && x.decimal === undefined)
      || !!x.payload;
  }

  _insertBuilt(built, opts = {}) {
    if (!built) return null;
    if (built.error) {
      this.toast(built.error, 'error');
      this._setStatus(built.error);
      return null;
    }
    const doc = built.doc;
    const nodes = doc?.children || [];
    if (!nodes.length) { this.toast('Nothing to insert.', 'info'); return null; }
    if (opts.replaceDocument) {
      this.editor.setDoc(doc);
      this.editor.focus?.();
    } else if (this.selection?.hasSelection?.()) {
      this.selection.replaceSelection(nodes);
      this.editor.focus?.();
    } else {
      this.editor.insertNodes(nodes);
      this.editor.focus?.();
    }
    const msg = opts.message || (built.form === 'both' ? 'Equation inserted into editor'
      : built.form === 'expression' ? 'Expression inserted into editor' : 'Result inserted into editor');
    this.toast(msg, 'success', 1600);
    this._setStatus(msg);
    this._emit('formularly:inserted-into-editor', built);
    return built;
  }

  /** Insert an expression, a calculator result, or "expression = result" as real AST nodes. */
  insertIntoEditor(what, opts = {}) {
    try {
      let built;
      if (what && typeof what === 'object' && !this._isPayloadLike(what) && (what.expression !== undefined || what.result !== undefined)) {
        built = buildInsertionAst({
          expression: what.expression, result: what.result,
          form: opts.form || what.form || (what.result !== undefined ? 'both' : 'expression'),
          variable: opts.variable || what.variable,
        });
      } else if (opts.expression !== undefined) {
        built = buildInsertionAst({
          expression: opts.expression, result: what,
          form: opts.form || 'both', variable: opts.variable,
        });
      } else if (opts.form === 'both' && this.lastSent?.payload) {
        built = buildInsertionAst({
          expression: opts.expression ?? this.lastSent.payload, result: what,
          form: 'both', variable: opts.variable || this.lastSent.payload?.variable,
        });
      } else {
        const payload = this._isPayloadLike(what) ? normalizePayload(what) : (normalizeCalculatorResult(what, opts) || normalizePayload(what));
        if (payload?.error) built = { error: payload.error };
        else if (!payload || payload.kind === 'empty') built = { error: 'Nothing to insert.' };
        else built = { doc: astFromPayload(payload), payload, form: opts.form || 'result' };
      }
      return this._insertBuilt(built, opts);
    } catch (err) {
      const message = `Could not insert: ${err.message || err}`;
      this.toast(message, 'error');
      this._setStatus(message);
      return null;
    }
  }

  insertExpressionResult(expression, result, opts = {}) {
    try {
      const form = opts.form || (result !== undefined && result !== null ? 'both' : 'expression');
      const built = buildInsertionAst({ expression, result, form, variable: opts.variable });
      return this._insertBuilt(built, opts);
    } catch (err) {
      this.toast(`Could not insert: ${err.message || err}`, 'error');
      return null;
    }
  }

  /** Pull the result from the registered calculator (or last result event) and insert it. */
  insertCalculatorResult(opts = {}) {
    const host = this.resolveHost();
    let result = null;
    if (host && typeof host.getResult === 'function') {
      try { result = host.getResult(); } catch (err) {
        const message = `Calculator error: ${err.message || err}`;
        this.toast(message, 'error');
        this._setStatus(message);
        return null;
      }
    }
    if (result == null) result = this.lastResult;
    if (result == null) {
      this.toast('No calculator result yet — run a calculation first.', 'info');
      return null;
    }
    const form = opts.form || 'result';
    if (form === 'expression') {
      return this.insertIntoEditor(opts.expression ?? this.lastSent?.payload, { form: 'expression' });
    }
    const expression = opts.expression ?? (form === 'both' ? this.lastSent?.payload : undefined);
    return this.insertIntoEditor(result, {
      ...opts, form, expression,
      variable: opts.variable || this.lastSent?.payload?.variable,
    });
  }

  /** Insert a history entry (AST, LaTeX, expression/result pair) into the editor. */
  insertHistoryEntry(entry, opts = {}) {
    const payload = payloadFromHistoryEntry(entry, opts);
    if (!payload || payload.kind === 'empty') { this.toast('History entry is empty.', 'info'); return null; }
    if (opts.replaceDocument || opts.open) {
      try {
        this.editor.setDoc(astFromPayload(payload));
        this.editor.focus?.();
        const msg = opts.message || 'History entry opened in editor';
        this.toast(msg, 'success', 1600);
        this._setStatus(msg);
        return payload;
      } catch (err) { this.toast(`Could not open history entry: ${err.message || err}`, 'error'); return null; }
    }
    return this.insertIntoEditor(payload, { ...opts, message: opts.message || 'History entry inserted into editor' });
  }

  // ------------------------------------------------------------------------
  // Clipboard
  // ------------------------------------------------------------------------
  async copyPayload(payload, opts = {}) {
    const p = normalizePayload(payload);
    if (!p || p.kind === 'empty') { this.toast('Nothing to copy.', 'info'); return false; }
    this.internalClipboard = p;
    const text = p.latex || p.plain || '';
    const html = p.ast ? toMathMLSafe(p.ast) : '';
    try {
      if (this.win?.navigator?.clipboard?.write && typeof this.win.ClipboardItem !== 'undefined') {
        const items = { 'text/plain': new Blob([text], { type: 'text/plain' }) };
        if (html) items['text/html'] = new Blob([html], { type: 'text/html' });
        await this.win.navigator.clipboard.write([new this.win.ClipboardItem(items)]);
      } else if (this.win?.navigator?.clipboard?.writeText) {
        await this.win.navigator.clipboard.writeText(text);
      } else {
        throw new Error('Clipboard API unavailable');
      }
      this.toast(opts.label || 'Copied', 'success', 1400);
      return true;
    } catch {
      try {
        const doc = this.doc;
        const ta = doc.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        doc.body.appendChild(ta);
        ta.select();
        const ok = doc.execCommand?.('copy') ?? false;
        ta.remove();
        this.toast(ok ? (opts.label || 'Copied') : 'Copy failed — select the text manually', ok ? 'success' : 'error', 1600);
        return ok;
      } catch {
        this.toast('Copy failed — select the text manually', 'error', 1600);
        return false;
      }
    }
  }

  copyEditorSelection(opts = {}) {
    return this.copyPayload(this.getEditorPayload(), opts);
  }

  copyResultFromHost(opts = {}) {
    const host = this.resolveHost();
    let result = null;
    if (host && typeof host.getResult === 'function') { try { result = host.getResult(); } catch { result = null; } }
    if (result == null) result = this.lastResult;
    if (result == null) { this.toast('No result to copy yet.', 'info'); return false; }
    const p = normalizeCalculatorResult(result, { variable: this.lastSent?.payload?.variable }) || normalizePayload(result);
    return this.copyPayload(p, opts);
  }

  copyExpressionFromHost(opts = {}) {
    if (this.lastSent?.payload) return this.copyPayload(this.lastSent.payload, opts);
    return this.copyEditorSelection(opts);
  }

  // ------------------------------------------------------------------------
  // Drag-and-drop helpers for calculator surfaces / history cards
  // ------------------------------------------------------------------------
  makeDraggable(el, payloadOrFn, opts = {}) {
    if (!el) return el;
    el.setAttribute('draggable', 'true');
    el.classList.add('calc-drag-source');
    el._calcPayloadFn = typeof payloadOrFn === 'function' ? payloadOrFn : () => payloadOrFn;
    if (el.dataset.calcDragBound) return el;
    el.dataset.calcDragBound = '1';
    el.addEventListener('dragstart', e => {
      try {
        const raw = el._calcPayloadFn?.(e);
        const p = normalizePayload(raw);
        if (!p || p.kind === 'empty') { e.preventDefault(); return; }
        writeDataTransfer(e.dataTransfer, p);
        el.classList.add('calc-dragging');
        this._setStatus('Dragging to editor');
      } catch (err) {
        console.warn('Drag payload failed', err);
        e.preventDefault();
      }
    });
    el.addEventListener('dragend', () => {
      el.classList.remove('calc-dragging');
      this._setStatus('');
    });
    return el;
  }

  makeDropTarget(el, opts = {}) {
    if (!el) return el;
    el.classList.add('calc-drop-target');
    const onDrop = opts.onDrop || (payload => this.insertIntoEditor(payload));
    const accepts = e => this._dragTypes(e).some(t => DRAG_TYPES.includes(t));
    let depth = 0;
    el.addEventListener('dragenter', e => {
      if (!accepts(e)) return;
      e.preventDefault();
      depth += 1;
      el.classList.add('calc-drop-over');
    });
    el.addEventListener('dragover', e => {
      if (!accepts(e)) return;
      e.preventDefault();
      try { e.dataTransfer.dropEffect = 'copy'; } catch { /* */ }
      el.classList.add('calc-drop-over');
    });
    el.addEventListener('dragleave', e => {
      depth = Math.max(0, depth - 1);
      if (depth === 0 || (e.relatedTarget && !el.contains(e.relatedTarget))) { depth = 0; el.classList.remove('calc-drop-over'); }
    });
    el.addEventListener('drop', e => {
      if (!accepts(e)) return;
      e.preventDefault();
      e.stopPropagation();
      depth = 0;
      el.classList.remove('calc-drop-over');
      const payload = readDataTransfer(e.dataTransfer);
      if (!payload || payload.kind === 'empty' || payload.kind === 'files') return;
      onDrop(payload, e);
    });
    return el;
  }

  /** Wire a calculator panel/root for drag-drop and copy/paste exchanges. */
  attachCalculatorSurface(root, opts = {}) {
    if (!root) return null;
    const host = opts.host || this.resolveHost();
    const input = opts.input || root.querySelector('[data-calc-input], #calc-input, #calculator-input');
    const getInputText = () => {
      if (typeof opts.getInput === 'function') return opts.getInput();
      if (host && typeof host.getInput === 'function') { try { return host.getInput() || ''; } catch { return ''; } }
      if (input) return input.value ?? input.textContent ?? '';
      return this.lastSent?.text || '';
    };
    const getResultValue = () => {
      if (typeof opts.getResult === 'function') return opts.getResult();
      if (host && typeof host.getResult === 'function') { try { const r = host.getResult(); if (r != null) return r; } catch { /* */ } }
      return this.lastResult;
    };
    const deliver = payload => this._deliverToCalculator(payload, host);
    this.makeDropTarget(root, { onDrop: deliver });
    if (input) {
      // Paste from the editor (our rich MIME payloads) sets clean calculator input.
      input.addEventListener('paste', e => {
        const dt = e.clipboardData;
        if (!dt) return;
        const hasRich = DRAG_TYPES.slice(0, 4).some(t => { try { return [...(dt.types || [])].includes(t); } catch { return false; } });
        if (!hasRich) return;
        const p = readDataTransfer(dt);
        if (!p || p.kind === 'empty' || p.kind === 'files') return;
        e.preventDefault();
        deliver(p);
      });
    }
    // Draggable expression/result cards inside the surface.
    root.querySelectorAll('[data-calc-drag]').forEach(el => {
      const kind = el.getAttribute('data-calc-drag') || 'auto';
      this.makeDraggable(el, () => {
        if (el.hasAttribute('data-calc-latex')) return payloadFromText(el.getAttribute('data-calc-latex'));
        if (el.hasAttribute('data-latex')) return payloadFromText(el.getAttribute('data-latex'));
        const result = getResultValue();
        const inputText = getInputText();
        if (kind === 'expression') return inputText ? payloadFromText(inputText) : this.lastSent?.payload;
        if (kind === 'result') return result != null ? normalizeCalculatorResult(result) : null;
        if (kind === 'both') {
          const built = buildInsertionAst({ expression: inputText ? payloadFromText(inputText) : this.lastSent?.payload, result, form: 'both' });
          return built?.doc ? payloadFromAst(built.doc) : null;
        }
        return result != null ? normalizeCalculatorResult(result) : (inputText ? payloadFromText(inputText) : null);
      });
    });
    root.querySelectorAll('[data-calc-copy]').forEach(el => {
      el.addEventListener('click', () => {
        const kind = el.getAttribute('data-calc-copy') || 'result';
        if (kind === 'expression') {
          const text = getInputText();
          if (text) this.copyPayload(payloadFromText(text), { label: 'Expression copied' });
        } else if (kind === 'both') {
          const expression = getInputText();
          const result = getResultValue();
          const built = buildInsertionAst({ expression: expression ? payloadFromText(expression) : null, result, form: 'both' });
          this.copyPayload(built?.payload || result, { label: 'Equation copied' });
        } else {
          this.copyResultFromHost();
        }
      });
    });
    return { root, input, host, deliver };
  }

  /** Make a history card draggable and clickable-to-insert. */
  makeHistoryEntryDraggable(el, entry, opts = {}) {
    if (!el) return el;
    this.makeDraggable(el, () => payloadFromHistoryEntry(entry, opts));
    el.classList.add('calc-history-entry');
    return el;
  }

  // ------------------------------------------------------------------------
  // Convenience API for other modules (result cards, chemistry panel, history)
  // ------------------------------------------------------------------------
  insertLatex(latex, opts = {}) {
    return !!this.insertIntoEditor(payloadFromText(latex, { source: opts.source || 'api' }), opts);
  }

  insertAst(ast, opts = {}) {
    return !!this.insertIntoEditor(payloadFromAst(ast, { source: opts.source || 'api' }), opts);
  }

  insertPayload(payload, opts = {}) {
    return !!this.insertIntoEditor(payload, opts);
  }

  insertResult(result, opts = {}) {
    return !!this.insertIntoEditor(result, opts);
  }

  insertChem(input, opts = {}) {
    const raw = String(input ?? '');
    const latex = /^\\ce\s*\{/.test(raw.trim()) ? raw.trim() : `\\ce{${raw}}`;
    return !!this.insertIntoEditor(payloadFromText(latex, { source: opts.source || 'api' }), opts);
  }

  setCalculatorInput(text, opts = {}) {
    const host = this.resolveHost();
    const request = { text: String(text ?? ''), latex: /\\[a-zA-Z]/.test(String(text ?? '')) ? String(text ?? '') : '', plain: String(text ?? ''), mode: opts.mode || 'calculate', source: opts.source || 'api' };
    if (host && typeof host.setInput === 'function') {
      host.setMode?.(request.mode);
      host.setInput(request.text, request);
      return true;
    }
    return this._domFallbackSend(request);
  }

  // ------------------------------------------------------------------------
  // Introspection for other modules
  // ------------------------------------------------------------------------
  getState() {
    return {
      hasSelection: !!this.selection?.hasSelection?.(),
      selectionLatex: this.selection?.hasSelection?.() ? this.selection.getLatex() : '',
      editorLatex: this.editor.getLatex?.() || '',
      lastSent: this.lastSent ? { text: this.lastSent.text, mode: this.lastSent.mode, kind: this.lastSent.kind } : null,
      lastResult: this.lastResult,
      hostConnected: !!this.resolveHost(),
    };
  }
}

export function installCalculatorBridge(opts = {}) {
  const bridge = new CalculatorBridge(opts);
  singleton = bridge;
  if (opts.host) activeHost = adaptCalculatorHost(opts.host);
  return bridge.install();
}

export default { installCalculatorBridge, CalculatorBridge, registerCalculatorHost, getCalculatorHost, unregisterCalculatorHost, adaptCalculatorHost };
