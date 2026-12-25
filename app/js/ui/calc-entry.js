/**
 * Natural-display calculator entry.
 *
 * The entry line displays the expression with Formularly's own layout and SVG
 * rendering engine, so fractions, roots, powers, integrals and matrices are
 * typeset as real 2D mathematics while a linear source text stays the single
 * editable buffer. Plain calculator syntax and LaTeX are both accepted; a raw
 * source field and a LaTeX preview stay in two-way sync with the display.
 *
 *   import { CalcEntry } from './ui/calc-entry.js';
 *   const entry = new CalcEntry(document.querySelector('#calculator-entry'), {
 *     placeholder: 'Type an expression or use the keypad',
 *     onChange: state => console.log(state.text, state.latex, state.valid),
 *     onSubmit: state => calculate(state),
 *   });
 *
 * Keyboard: printable keys insert at the caret; Left/Right/Up/Down move
 * through the 2D layout; Tab/Shift+Tab move between template slots; Backspace
 * and Delete remove whole structures; Enter submits; Ctrl/Cmd+Z/Y undo/redo;
 * Ctrl/Cmd+C/X/V carry AST, MathML and LaTeX. Every template is a plain
 * function call as well, for on-screen keypads.
 */
import * as A from '../core/ast.js';
import { layoutMath } from '../core/layout.js';
import { renderLayoutSvg } from '../core/render.js';
import { parseLatex, toLatex } from '../core/latex.js';
import { toMathML, parseMathML } from '../core/mathml.js';
import {
  parseNaturalExpression, cleanAst, findIncomplete, collectStops, collectSlots, locateStopIndex,
  rawOfBoundary, pathKey, structuralDelete, astToNaturalText,
} from './calc-natural.js';

const svgNS = 'http://www.w3.org/2000/svg';

let instanceSeq = 0;

const esc = s => String(s ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));

function sameSteps(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    const x = a[i], y = b[i];
    if (!x || !y) return false;
    if (x.nodeIndex !== y.nodeIndex || x.slot !== y.slot || x.row !== y.row || x.col !== y.col) return false;
  }
  return true;
}

// Precomposed letterlike forms for the roles whose Unicode math alphabet has
// holes; using them directly keeps rendering robust across font stacks.
const LETTERLIKE = {
  script: { B: 'ℬ', E: 'ℰ', F: 'ℱ', H: 'ℋ', I: 'ℐ', L: 'ℒ', M: 'ℳ', R: 'ℛ', e: 'ℯ', g: 'ℊ', o: 'ℴ' },
  fraktur: { C: 'ℭ', H: 'ℌ', I: 'ℑ', R: 'ℜ', Z: 'ℨ' },
  blackboard: { C: 'ℂ', H: 'ℍ', N: 'ℕ', P: 'ℙ', Q: 'ℚ', R: 'ℝ', Z: 'ℤ' },
};

function sanitizeLetterlike(doc) {
  A.walk(doc, node => {
    if (node.type !== 'char') return;
    const table = LETTERLIKE[node.role];
    if (table && table[node.value]) {
      node.value = table[node.value];
      node.role = 'symbol';
    }
  });
}

/** Templates exposed to keypads. Every entry inserts source text and puts the
 *  caret inside the first editable slot. */
export const CALC_TEMPLATES = {
  frac: { label: 'Fraction', text: '()/()', caret: 1, wrap: s => `(${s})/()` },
  sqrt: { label: 'Square root', text: 'sqrt()', caret: 5, wrap: s => `sqrt(${s})` },
  root: { label: 'nth root', text: 'nthroot(,)', caret: 8 },
  sup: {
    label: 'Power', baseAware: true,
    withBase: '^()', caretWithBase: 2,
    withoutBase: '()^()', caretWithoutBase: 1,
  },
  sub: {
    label: 'Subscript', baseAware: true,
    withBase: '_()', caretWithBase: 2,
    withoutBase: '()_()', caretWithoutBase: 1,
  },
  subsup: {
    label: 'Subscript and superscript', baseAware: true,
    withBase: '_()^()', caretWithBase: 2,
    withoutBase: '()_()^()', caretWithoutBase: 1,
  },
  abs: { label: 'Absolute value', text: 'abs()', caret: 4, wrap: s => `abs(${s})` },
  floor: { label: 'Floor', text: 'floor()', caret: 6, wrap: s => `floor(${s})` },
  ceil: { label: 'Ceiling', text: 'ceil()', caret: 5, wrap: s => `ceil(${s})` },
  paren: { label: 'Parentheses', text: '()', caret: 1, wrap: s => `(${s})` },
  bracket: { label: 'Brackets', text: '[]', caret: 1, wrap: s => `[${s}]` },
  brace: { label: 'Braces', text: '{}', caret: 1, wrap: s => `{${s}}` },
  int: { label: 'Definite integral', text: '\\int_{}^{}', caret: 6 },
  sum: { label: 'Summation', text: '\\sum_{}^{}', caret: 6 },
  prod: { label: 'Product', text: '\\prod_{}^{}', caret: 7 },
  matrix: { label: '2×2 matrix', text: '[[,],[,]]', caret: 2 },
  deriv: { label: 'Derivative', text: '\\frac{d}{dx}()', caret: 13 },
  ce: { label: 'Chemistry', text: '\\ce{}', caret: 4 },
  binom: { label: 'Binomial', text: 'binom(,)', caret: 6 },
  factorial: { label: 'Factorial', text: '!', caret: 1 },
  percent: { label: 'Percent', text: '%', caret: 1 },
  sin: { label: 'Sine', text: 'sin()', caret: 4 },
  cos: { label: 'Cosine', text: 'cos()', caret: 4 },
  tan: { label: 'Tangent', text: 'tan()', caret: 4 },
  ln: { label: 'Natural logarithm', text: 'ln()', caret: 3 },
  log: { label: 'Logarithm', text: 'log()', caret: 4 },
  exp: { label: 'Exponential', text: 'exp()', caret: 4 },
};

const BASE_STOP_CHARS = /[+\-−*/^_=<>≤≥≠≈,;([]$/;

export class CalcEntry {
  constructor(container, opts = {}) {
    if (!container || container.nodeType !== 1) {
      throw new Error('CalcEntry requires a container element');
    }
    this.container = container;
    this.opts = {
      value: '',
      fontSize: 30,
      padding: 0.34,
      style: 'display',
      placeholder: 'Type an expression or use the keypad',
      ariaLabel: 'Calculator expression',
      sourceLabel: 'Expression source',
      sourceToggleLabel: 'Edit source',
      showSource: true,
      showSourceToggle: true,
      acceptDrop: true,
      undoLimit: 100,
      color: null,
      onChange: null,
      onCaret: null,
      onSubmit: null,
      onFocus: null,
      onBlur: null,
      onCopy: null,
      onPaste: null,
      ...opts,
    };
    this._listeners = new Map();
    this._undo = [];
    this._future = [];
    this._boundRaw = [];
    this._composing = false;
    this._applying = false;
    this._sourceVisible = false;
    this._text = '';
    this._caretRaw = 0;
    this._caretLoc = { raw: 0, path: [], offset: 0 };
    this._savedSelection = null;
    this._errors = [];
    this._warnings = [];
    this._incomplete = [];
    this._stops = [];
    this._slots = [];
    this._hitMap = new Map();
    this._layout = null;
    this._svgEl = null;
    this._caretEl = null;
    this._cleanDoc = A.createMath([]);
    this._latex = '';
    this._renderError = null;
    this._buildDom();
    this._bind();
    if (this.opts.showSource && this.sourceTextarea && this.opts.showSourceToggle !== false) {
      this.bindRawInput(this.sourceTextarea);
    } else if (this.sourceTextarea) {
      this.bindRawInput(this.sourceTextarea);
    }
    const initial = String(this.opts.value ?? '');
    this._applyText(initial, initial.length, { source: 'api', pushUndo: false, emit: false });
  }

  // ---------------------------------------------------------------------
  // DOM
  // ---------------------------------------------------------------------
  _buildDom() {
    const seq = ++instanceSeq;
    const id = `calc-natural-entry-${seq}`;
    const root = document.createElement('div');
    root.className = 'calc-natural-entry';
    root.dataset.calcNaturalEntry = '';
    root.innerHTML = `
      <div class="calc-natural-entry-display" data-calc-natural-entry-display>
        <div class="calc-natural-entry-math" data-calc-natural-entry-math aria-hidden="true"></div>
        <div class="calc-natural-entry-placeholder" data-calc-natural-entry-placeholder aria-hidden="true"></div>
        <textarea class="calc-natural-entry-capture" data-calc-natural-entry-capture rows="1"
          autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"
          enterkeyhint="done" aria-label="${esc(this.opts.ariaLabel)}"></textarea>
      </div>
      <div class="calc-natural-entry-bar">
        <span class="calc-natural-entry-status" data-calc-natural-entry-status role="status" aria-live="polite"></span>
        <button type="button" class="calc-natural-entry-toggle" data-calc-natural-entry-source-toggle
          aria-expanded="false" aria-controls="${id}-source">${esc(this.opts.sourceToggleLabel)}</button>
      </div>
      <div class="calc-natural-entry-source" id="${id}-source" data-calc-natural-entry-source hidden>
        <label class="calc-natural-entry-source-label">
          <span>${esc(this.opts.sourceLabel)}</span>
          <textarea class="calc-natural-entry-raw" data-calc-natural-entry-raw rows="2"
            autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"></textarea>
        </label>
        <div class="calc-natural-entry-latex" data-calc-natural-entry-latex>
          <span class="calc-natural-entry-latex-label">LaTeX</span>
          <code data-calc-natural-entry-latex-code></code>
        </div>
      </div>`;
    this.root = root;
    this.display = root.querySelector('[data-calc-natural-entry-display]');
    this.mathEl = root.querySelector('[data-calc-natural-entry-math]');
    this.placeholderEl = root.querySelector('[data-calc-natural-entry-placeholder]');
    this.capture = root.querySelector('[data-calc-natural-entry-capture]');
    this.statusEl = root.querySelector('[data-calc-natural-entry-status]');
    this.toggleBtn = root.querySelector('[data-calc-natural-entry-source-toggle]');
    this.sourcePanel = root.querySelector('[data-calc-natural-entry-source]');
    this.sourceTextarea = root.querySelector('[data-calc-natural-entry-raw]');
    this.latexCodeEl = root.querySelector('[data-calc-natural-entry-latex-code]');
    this.placeholderEl.textContent = this.opts.placeholder;
    this.display.setAttribute('role', 'group');
    this.display.setAttribute('aria-label', this.opts.ariaLabel);
    if (!this.opts.showSourceToggle) this.toggleBtn.hidden = true;
    if (!this.opts.showSource) {
      this.toggleBtn.hidden = true;
      this.sourcePanel.hidden = true;
    }
    this.container.replaceChildren(root);
  }

  _bind() {
    this._onPointerDown = (e) => this._handlePointerDown(e);
    this.display.addEventListener('pointerdown', this._onPointerDown);

    this._onCapKeyDown = (e) => this._handleCaptureKeyDown(e);
    this._onCapInput = (e) => this._handleCaptureInput(e);
    this._onCapPaste = (e) => this._handlePaste(e);
    this._onCapCopy = (e) => this._handleCopy(e, false);
    this._onCapCut = (e) => this._handleCopy(e, true);
    this._onCapFocus = () => this._handleFocus(this.capture);
    this._onCapBlur = () => this._handleBlur(this.capture);
    this._onCapKeyUp = () => this._syncCaretFromCapture();
    this._onCompositionStart = () => { this._composing = true; };
    this._onCompositionEnd = () => { this._composing = false; this._syncCaretFromCapture(); };
    this.capture.addEventListener('keydown', this._onCapKeyDown);
    this.capture.addEventListener('input', this._onCapInput);
    this.capture.addEventListener('paste', this._onCapPaste);
    this.capture.addEventListener('copy', this._onCapCopy);
    this.capture.addEventListener('cut', this._onCapCut);
    this.capture.addEventListener('focus', this._onCapFocus);
    this.capture.addEventListener('blur', this._onCapBlur);
    this.capture.addEventListener('keyup', this._onCapKeyUp);
    this.capture.addEventListener('click', this._onCapKeyUp);
    this.capture.addEventListener('select', this._onCapKeyUp);
    this.capture.addEventListener('compositionstart', this._onCompositionStart);
    this.capture.addEventListener('compositionend', this._onCompositionEnd);

    this._onToggle = () => this.setSourceVisible(!this._sourceVisible);
    this.toggleBtn.addEventListener('click', this._onToggle);

    this._onRootFocusIn = (e) => {
      if (this.root.contains(e.target)) {
        this.root.classList.add('is-focused');
        this._updateCaretVisibility();
      }
    };
    this._onRootFocusInBound = true;
    this._onRootFocusOut = (e) => {
      if (!this.root.contains(e.relatedTarget)) {
        this.root.classList.remove('is-focused');
        this._updateCaretVisibility();
      }
    };
    this.root.addEventListener('focusin', this._onRootFocusIn);
    this.root.addEventListener('focusout', this._onRootFocusOut);

    if (this.opts.acceptDrop) {
      this._onDragOver = (e) => {
        const dt = e.dataTransfer;
        if (!dt) return;
        const types = [...(dt.types || [])];
        const ok = types.some(t => t === 'text/plain' || t === 'text/html' || t === 'application/x-equation-editor+json');
        if (!ok) return;
        e.preventDefault();
        try { dt.dropEffect = 'copy'; } catch { /* */ }
        this.root.classList.add('is-dragover');
      };
      this._onDragLeave = (e) => {
        if (!this.root.contains(e.relatedTarget)) this.root.classList.remove('is-dragover');
      };
      this._onDrop = (e) => {
        const dt = e.dataTransfer;
        if (!dt) return;
        e.preventDefault();
        this.root.classList.remove('is-dragover');
        const target = this._stopFromPoint(e.clientX, e.clientY);
        this.focus();
        this.insertTransferData(dt, { start: target.raw, end: target.raw });
      };
      this.root.addEventListener('dragover', this._onDragOver);
      this.root.addEventListener('dragleave', this._onDragLeave);
      this.root.addEventListener('drop', this._onDrop);
    }
  }

  // ---------------------------------------------------------------------
  // Public state API
  // ---------------------------------------------------------------------
  getText() { return this._text; }
  getValue() { return this._text; }
  getLatex() { return this._latex; }
  getAst() { return A.clone(this._cleanDoc); }
  getErrors() { return this._errors.map(e => ({ ...e })); }
  isEmpty() { return this._text.trim().length === 0; }
  isValid() {
    return this._errors.length === 0 && this._incomplete.length === 0
      && this._text.trim().length > 0 && !this._renderError;
  }

  getState() {
    const empty = this._text.trim().length === 0;
    const errors = this._errors.map(e => ({ ...e }));
    const renderError = this._renderError ? [{ message: this._renderError, start: 0, end: this._text.length }] : [];
    const allErrors = [...errors, ...renderError];
    const incomplete = this._incomplete.map(e => ({ ...e }));
    return {
      text: this._text,
      latex: this._latex,
      ast: this._cleanDoc,
      valid: allErrors.length === 0 && incomplete.length === 0 && !empty,
      complete: incomplete.length === 0,
      empty,
      errors: allErrors,
      error: allErrors[0]?.message || null,
      incomplete,
      incompleteReason: incomplete[0]?.message || null,
      warnings: this._warnings.map(w => w.message),
      caret: this._caretRaw,
      caretPath: A.clone(this._caretLoc?.path || []),
      canUndo: this._undo.length > 0,
      canRedo: this._future.length > 0,
    };
  }

  setText(text, opts = {}) {
    const next = String(text ?? '');
    const caret = opts.caret != null ? opts.caret : next.length;
    this._applyText(next, caret, { source: 'api', pushUndo: opts.pushUndo !== false, emit: opts.emit !== false });
    return this.getState();
  }

  setValue(text, opts = {}) { return this.setText(text, opts); }

  setLatex(latex, opts = {}) {
    const raw = String(latex ?? '').trim();
    const cleaned = raw
      .replace(/^\$\$([\s\S]*)\$\$$/, '$1')
      .replace(/^\$([\s\S]*)\$$/, '$1')
      .replace(/^\\\[([\s\S]*)\\\]$/, '$1')
      .replace(/^\\\(([\s\S]*)\\\)$/, '$1')
      .replace(/^\\begin\{equation\*?\}([\s\S]*)\\end\{equation\*?\}$/, '$1');
    return this.setText(cleaned, opts);
  }

  setAst(ast, opts = {}) {
    let norm;
    try { norm = A.normalizeMath(ast || A.createMath([])); }
    catch { norm = A.createMath([]); }
    let text = '';
    try { text = astToNaturalText(norm); } catch { text = ''; }
    if (!text && norm.children.length) text = toLatex(norm);
    return this.setText(text, opts);
  }

  clear(opts = {}) {
    return this.setText('', { ...opts, caret: 0 });
  }

  focus() {
    try { this.capture.focus({ preventScroll: true }); } catch { this.capture.focus(); }
  }

  blur() {
    if (document.activeElement === this.capture) this.capture.blur();
  }

  // ---------------------------------------------------------------------
  // Events
  // ---------------------------------------------------------------------
  on(type, fn) {
    if (typeof fn !== 'function') return () => {};
    if (!this._listeners.has(type)) this._listeners.set(type, new Set());
    this._listeners.get(type).add(fn);
    return () => this.off(type, fn);
  }

  off(type, fn) {
    this._listeners.get(type)?.delete(fn);
  }

  _emit(type, detail) {
    const set = this._listeners.get(type);
    if (set) for (const fn of set) { try { fn(detail); } catch (e) { console.error(e); } }
    try {
      this.root.dispatchEvent(new CustomEvent(`calc-natural-entry-${type}`, { detail, bubbles: true, composed: true }));
    } catch { /* CustomEvent unavailable in a bare test shim */ }
  }

  _emitChange() {
    const state = this.getState();
    this.opts.onChange?.(state);
    this._emit('change', state);
  }

  _emitCaret() {
    const detail = { caret: this._caretRaw, path: A.clone(this._caretLoc?.path || []), offset: this._caretLoc?.offset ?? 0 };
    this.opts.onCaret?.(detail);
    this._emit('caret', detail);
  }

  // ---------------------------------------------------------------------
  // Parsing and rendering
  // ---------------------------------------------------------------------
  _layoutSafe(doc) {
    const layoutOpts = { editing: true, fontSize: this.fontSize, rootSize: 1 };
    try {
      return layoutMath(doc, layoutOpts);
    } catch (err) {
      const clone = A.clone(doc);
      sanitizeLetterlike(clone);
      return layoutMath(clone, layoutOpts);
    }
  }

  get fontSize() { return this.opts.fontSize; }
  get pad() { return this.opts.padding; }

  _refresh(caretRaw) {
    const parsed = parseNaturalExpression(this._text, { style: this.opts.style });
    this._doc = parsed.doc;
    this._errors = parsed.errors;
    this._warnings = parsed.warnings;
    this._cleanDoc = cleanAst(this._doc);
    this._incomplete = findIncomplete(this._doc);
    try { this._latex = toLatex(this._cleanDoc); } catch { this._latex = ''; }
    this._stops = collectStops(this._doc, this._text.length);
    this._slots = collectSlots(this._stops);
    this._renderError = null;
    let layout = null;
    try {
      layout = this._layoutSafe(this._doc);
    } catch (err) {
      this._renderError = err?.message || 'Could not render this expression';
      layout = null;
    }
    this._layout = layout;
    if (layout) {
      let svg = '';
      try {
        svg = renderLayoutSvg(layout, {
          pxPerEm: this.fontSize,
          padding: this.pad,
          editing: true,
          color: this.opts.color || 'currentColor',
          className: 'calc-natural-entry-svg',
          ariaLabel: A.toPlainText(this._cleanDoc) || this.opts.ariaLabel,
        });
      } catch (err) {
        this._renderError = err?.message || 'Could not render this expression';
      }
      if (svg && !this._renderError) {
        this.mathEl.innerHTML = svg;
        this._svgEl = this.mathEl.querySelector('svg');
        this._appendCaret();
      } else {
        this.mathEl.innerHTML = '<div class="calc-natural-entry-render-error">Cannot display this expression</div>';
        this._svgEl = null;
        this._caretEl = null;
      }
    } else {
      this.mathEl.innerHTML = '<div class="calc-natural-entry-render-error">Cannot display this expression</div>';
      this._svgEl = null;
      this._caretEl = null;
    }
    this._hitMap = new Map();
    if (this._layout) {
      for (const hit of this._layout.hits || []) {
        const k = `${pathKey(hit.path)}|${hit.offset}`;
        if (!this._hitMap.has(k)) this._hitMap.set(k, hit);
      }
    }
    this._caretRaw = clamp(caretRaw == null ? this._caretRaw : caretRaw, 0, this._text.length);
    this._caretLoc = this._stopForRaw(this._caretRaw, this._caretLoc?.path || null);
    this._updateCaretRect();
    this._updateStatus();
    this._updatePlaceholder();
    if (this.latexCodeEl) this.latexCodeEl.textContent = this._latex;
    this.root.dataset.valid = String(this.isValid());
  }

  _appendCaret() {
    if (!this._svgEl) return;
    const caret = document.createElementNS(svgNS, 'rect');
    caret.setAttribute('class', 'calc-natural-entry-caret');
    caret.setAttribute('pointer-events', 'none');
    caret.setAttribute('aria-hidden', 'true');
    this._svgEl.appendChild(caret);
    this._caretEl = caret;
  }

  _stopForRaw(raw, preferPath = null) {
    if (!this._stops.length) return { raw: 0, path: [], offset: 0 };
    const idx = locateStopIndex(this._stops, raw, preferPath);
    return this._stops[Math.max(0, idx)] || { raw: 0, path: [], offset: 0 };
  }

  _hitForLoc(loc) {
    if (!this._layout || !loc) return null;
    const direct = this._hitMap.get(`${pathKey(loc.path)}|${loc.offset}`);
    if (direct) return direct;
    let best = null;
    let bd = Infinity;
    for (const h of this._layout.hits || []) {
      if (!sameSteps(h.path, loc.path)) continue;
      const d = Math.abs(h.offset - loc.offset);
      if (d < bd) { bd = d; best = h; }
    }
    if (best) return best;
    // Empty script slots are not placed by the layout engine; anchor their
    // caret to the script base so the insertion point stays visible.
    if (loc.path.length) {
      const last = loc.path[loc.path.length - 1];
      if (last.slot != null && (last.slot === 1 || last.slot === 2 || last.slot === 3 || last.slot === 4)) {
        const parentStep = loc.path[loc.path.length - 2] || { nodeIndex: last.nodeIndex };
        const siblingHits = (this._layout.hits || []).filter(h =>
          h.path.length === loc.path.length &&
          h.path[h.path.length - 1].nodeIndex === last.nodeIndex &&
          (loc.path.length < 2 || sameSteps(h.path.slice(0, -1), loc.path.slice(0, -1))) &&
          h.path[h.path.length - 1].slot === 0);
        if (siblingHits.length) {
          const base = siblingHits.reduce((a, b) => (b.x > a.x ? b : a), siblingHits[0]);
          const isSub = last.slot === 1 || last.slot === 3;
          const x = base.x + 0.06;
          if (isSub) return { x, yTop: base.yBottom - 0.1, yBottom: base.yBottom + 0.55 };
          return { x, yTop: base.yTop - 0.55, yBottom: base.yTop + 0.12 };
        }
      }
    }
    return null;
  }

  _updateCaretRect() {
    if (!this._caretEl || !this._layout || !this._caretLoc) return;
    const hit = this._hitForLoc(this._caretLoc);
    if (!hit) { this._caretEl.style.display = 'none'; return; }
    this._caretEl.style.display = '';
    const S = this.fontSize;
    const pad = this.pad;
    const L = this._layout;
    const x = (hit.x + pad) * S;
    const yTop = (hit.yTop + L.h + pad) * S;
    const yBot = (hit.yBottom + L.h + pad) * S;
    this._caretEl.setAttribute('x', String(x - S * 0.025));
    this._caretEl.setAttribute('y', String(yTop));
    this._caretEl.setAttribute('width', String(Math.max(1.5, S * 0.055)));
    this._caretEl.setAttribute('height', String(Math.max(S * 0.95, yBot - yTop)));
    this._caretEl.setAttribute('rx', String(Math.max(0.5, S * 0.02)));
    this._caretX = x;
    this._caretTop = yTop;
    this._caretBottom = yBot;
    this._updateCaretVisibility();
    this._scrollCaretIntoView();
  }

  _updateCaretVisibility() {
    if (!this._caretEl) return;
    const active = typeof document !== 'undefined' ? document.activeElement : null;
    const show = active === this.capture || (!!active && this.display.contains(active));
    this._caretEl.classList.toggle('is-visible', show);
  }

  _scrollCaretIntoView() {
    if (!this.display || this._caretX == null) return;
    const w = this.display.clientWidth;
    const h = this.display.clientHeight;
    if (!w && !h) return;
    const margin = 18;
    const x = this._caretX;
    if (x < this.display.scrollLeft + margin) this.display.scrollLeft = Math.max(0, x - margin * 2);
    else if (x > this.display.scrollLeft + w - margin) this.display.scrollLeft = x - w + margin * 2;
    if (this._caretTop != null && h) {
      if (this._caretTop < this.display.scrollTop + 4) this.display.scrollTop = Math.max(0, this._caretTop - 12);
      else if (this._caretBottom > this.display.scrollTop + h - 4) this.display.scrollTop = Math.max(0, this._caretBottom - h + 16);
    }
  }

  _updateStatus() {
    if (!this.statusEl) return;
    const first = this._errors[0];
    const incomplete = this._incomplete[0];
    const isError = !!this._renderError || !!first;
    const message = this._renderError
      ? `Cannot display this expression: ${this._renderError}`
      : first
        ? `${first.message}${this._errors.length > 1 ? ` (+${this._errors.length - 1} more)` : ''}`
        : incomplete
          ? (this._text.trim() ? `${incomplete.message}` : '')
          : '';
    this.statusEl.textContent = message;
    this.statusEl.classList.toggle('is-error', isError);
    this.statusEl.classList.toggle('is-incomplete', !isError && !!incomplete && this._text.trim().length > 0);
    if (isError) {
      this.capture.setAttribute('aria-invalid', 'true');
      this.sourceTextarea?.setAttribute('aria-invalid', 'true');
    } else {
      this.capture.removeAttribute('aria-invalid');
      this.sourceTextarea?.removeAttribute('aria-invalid');
    }
  }

  _updatePlaceholder() {
    const empty = this._text.length === 0;
    if (this.placeholderEl) this.placeholderEl.hidden = !empty;
    this.root.classList.toggle('is-empty', empty);
  }

  // ---------------------------------------------------------------------
  // Inputs and selection sync
  // ---------------------------------------------------------------------
  _setSelection(el, pos) {
    if (!el || typeof el.setSelectionRange !== 'function') return;
    try {
      if (el.selectionStart !== pos || el.selectionEnd !== pos) el.setSelectionRange(pos, pos);
    } catch { /* input types without selection support */ }
  }

  _syncInputs(caretRaw, sourceEl = null) {
    if (this.capture !== sourceEl) {
      if (this.capture.value !== this._text) this.capture.value = this._text;
      this._setSelection(this.capture, caretRaw);
    }
    for (const b of this._boundRaw) {
      if (b.el === sourceEl) continue;
      if (b.el.value !== this._text) b.el.value = this._text;
      this._setSelection(b.el, caretRaw);
    }
    this._savedSelection = sourceEl && sourceEl !== this.capture
      ? { start: sourceEl.selectionStart ?? caretRaw, end: sourceEl.selectionEnd ?? caretRaw }
      : { start: caretRaw, end: caretRaw };
  }

  _pushUndoFrom(text, caret) {
    this._undo.push({ text, caret });
    if (this._undo.length > this.opts.undoLimit) this._undo.shift();
    this._future = [];
  }

  _pushUndo() {
    this._pushUndoFrom(this._text, this._caretRaw);
  }

  _applyText(text, caret, { source = 'api', sourceEl = null, pushUndo = true, emit = true } = {}) {
    const next = String(text ?? '');
    const nextCaret = clamp(caret == null ? next.length : caret, 0, next.length);
    if (pushUndo && (next !== this._text || nextCaret !== this._caretRaw)) {
      this._pushUndoFrom(this._text, this._caretRaw);
    }
    this._text = next;
    this._applying = true;
    try {
      this._refresh(nextCaret);
      this._syncInputs(nextCaret, sourceEl);
    } finally {
      this._applying = false;
    }
    if (emit) {
      this._emitChange();
      this._emitCaret();
    }
  }

  _selectionRange() {
    const active = typeof document !== 'undefined' ? document.activeElement : null;
    const activeRaw = this._boundRaw.find(b => b.el === active)?.el || null;
    const el = active === this.capture ? this.capture : activeRaw;
    if (el && typeof el.selectionStart === 'number') {
      const a = el.selectionStart;
      const b = el.selectionEnd ?? a;
      return { start: Math.min(a, b), end: Math.max(a, b), el };
    }
    if (this._savedSelection && this._savedSelection.start <= this._text.length) {
      const a = clamp(this._savedSelection.start, 0, this._text.length);
      const b = clamp(this._savedSelection.end, 0, this._text.length);
      return { start: Math.min(a, b), end: Math.max(a, b), el: null };
    }
    return { start: this._caretRaw, end: this._caretRaw, el: null };
  }

  _handleCaptureInput(e) {
    if (this._applying) return;
    const ta = this.capture;
    const text = ta.value;
    const caret = clamp(ta.selectionStart ?? text.length, 0, text.length);
    if (!(this._composing || e?.isComposing)) {
      this._pushUndoFrom(this._text, this._caretRaw);
    }
    this._text = text;
    this._applying = true;
    try {
      this._refresh(caret);
      this._syncInputs(caret, ta);
    } finally {
      this._applying = false;
    }
    this._emitChange();
    this._emitCaret();
  }

  _handleNativeInput(el) {
    if (this._applying) return;
    const text = el.value;
    const caret = clamp(el.selectionStart ?? text.length, 0, text.length);
    if (!this._composing) this._pushUndoFrom(this._text, this._caretRaw);
    this._text = text;
    this._applying = true;
    try {
      this._refresh(caret);
      this._syncInputs(caret, el);
    } finally {
      this._applying = false;
    }
    this._emitChange();
    this._emitCaret();
  }

  _syncCaretFromCapture() {
    if (this._applying) return;
    const ta = this.capture;
    const a = ta.selectionStart ?? 0;
    const b = ta.selectionEnd ?? a;
    if (a !== b) {
      this._savedSelection = { start: Math.min(a, b), end: Math.max(a, b) };
      return;
    }
    this._setCaretRaw(a, { emit: true, writeInputs: false });
  }

  _syncCaretFromInput(el) {
    if (this._applying) return;
    if (document.activeElement !== el) return;
    const a = el.selectionStart ?? 0;
    const b = el.selectionEnd ?? a;
    if (a !== b) {
      this._savedSelection = { start: Math.min(a, b), end: Math.max(a, b) };
      return;
    }
    this._setCaretRaw(a, { emit: true, writeInputs: false });
  }

  _setCaretRaw(raw, { emit = true, writeInputs = true, preferPath = null } = {}) {
    const next = clamp(raw, 0, this._text.length);
    const prevRaw = this._caretRaw;
    const prevPath = this._caretLoc?.path;
    this._caretRaw = next;
    this._caretLoc = this._stopForRaw(next, preferPath || prevPath || null);
    this._savedSelection = { start: next, end: next };
    if (writeInputs) {
      const active = document.activeElement;
      if (active !== this.capture) this._setSelection(this.capture, next);
      for (const b of this._boundRaw) {
        if (b.el !== active) this._setSelection(b.el, next);
      }
    }
    this._updateCaretRect();
    if (emit && (next !== prevRaw || !sameSteps(prevPath || [], this._caretLoc.path))) this._emitCaret();
  }

  _setCaretStop(stop) {
    if (!stop) return;
    const prevRaw = this._caretRaw;
    const prevPath = this._caretLoc?.path;
    this._caretRaw = clamp(stop.raw, 0, this._text.length);
    this._caretLoc = stop;
    this._savedSelection = { start: this._caretRaw, end: this._caretRaw };
    this._setSelection(this.capture, this._caretRaw);
    for (const b of this._boundRaw) this._setSelection(b.el, this._caretRaw);
    this._updateCaretRect();
    if (this._caretRaw !== prevRaw || !sameSteps(prevPath || [], stop.path)) this._emitCaret();
  }

  // ---------------------------------------------------------------------
  // Keyboard
  // ---------------------------------------------------------------------
  _handleCaptureKeyDown(e) {
    const mod = e.ctrlKey || e.metaKey;
    const k = (e.key || '').toLowerCase();
    if (mod) {
      if (k === 'z' && !e.shiftKey) { e.preventDefault(); this.undo(); return; }
      if ((k === 'z' && e.shiftKey) || k === 'y') { e.preventDefault(); this.redo(); return; }
      return; // copy/cut/paste/select-all use native events
    }
    const ta = this.capture;
    const hasSelection = ta.selectionStart !== ta.selectionEnd;
    if (hasSelection) {
      if (e.key === 'Enter') { e.preventDefault(); this.submit(); return; }
      return; // let the browser replace or collapse the selection
    }
    switch (e.key) {
      case 'ArrowLeft':
        if (e.altKey) return;
        e.preventDefault();
        this.moveHorizontal(-1);
        return;
      case 'ArrowRight':
        if (e.altKey) return;
        e.preventDefault();
        this.moveHorizontal(1);
        return;
      case 'ArrowUp':
        if (e.altKey) return;
        if (this.moveVertical(-1)) e.preventDefault();
        return;
      case 'ArrowDown':
        if (e.altKey) return;
        if (this.moveVertical(1)) e.preventDefault();
        return;
      case 'Home':
        if (e.shiftKey) return;
        e.preventDefault();
        this.goBoundary('start');
        return;
      case 'End':
        if (e.shiftKey) return;
        e.preventDefault();
        this.goBoundary('end');
        return;
      case 'Tab':
        if (this._handleTab(e.shiftKey ? -1 : 1)) e.preventDefault();
        return;
      case 'Backspace':
        e.preventDefault();
        this._structuralDelete(-1);
        return;
      case 'Delete':
        e.preventDefault();
        this._structuralDelete(1);
        return;
      case 'Enter':
        e.preventDefault();
        this.submit();
        return;
      case 'Escape':
        e.preventDefault();
        this.blur();
        return;
      default:
        break;
    }
  }

  _currentStopIndex() {
    if (!this._stops.length) return -1;
    const loc = this._caretLoc;
    if (loc) {
      const exact = this._stops.findIndex(s => s.raw === loc.raw && sameSteps(s.path, loc.path) && s.offset === loc.offset);
      if (exact >= 0) return exact;
    }
    return locateStopIndex(this._stops, this._caretRaw);
  }

  moveHorizontal(dir) {
    if (!this._stops.length) return false;
    const idx = this._currentStopIndex();
    const next = idx + dir;
    if (next < 0 || next >= this._stops.length) return false;
    this._setCaretStop(this._stops[next]);
    return true;
  }

  moveVertical(dir) {
    if (!this._layout || !this._caretLoc) return false;
    const cur = this._hitForLoc(this._caretLoc);
    if (!cur) return false;
    const cx = cur.x;
    const cy = (cur.yTop + cur.yBottom) / 2;
    let best = null;
    let bestStop = null;
    let score = Infinity;
    for (const h of this._layout.hits || []) {
      const hy = (h.yTop + h.yBottom) / 2;
      const dy = (hy - cy) * dir;
      if (dy <= 0.12) continue;
      const d = dy + Math.abs(h.x - cx) * 0.55;
      if (d < score) {
        const stop = this._stopForHit(h);
        if (!stop) continue;
        if (stop.raw === this._caretLoc.raw && sameSteps(stop.path, this._caretLoc.path) && dy < 0.25) continue;
        score = d;
        best = h;
        bestStop = stop;
      }
    }
    if (!best || !bestStop) return false;
    this._setCaretStop(bestStop);
    return true;
  }

  goBoundary(which) {
    const loc = this._caretLoc || { path: [], offset: 0 };
    const container = A.resolveContainer(this._doc, loc.path) || [];
    const offset = which === 'start' ? 0 : container.length;
    const hit = this._stops.find(s => sameSteps(s.path, loc.path) && s.offset === offset);
    if (hit) { this._setCaretStop(hit); return; }
    const raw = rawOfBoundary(this._doc, loc.path, offset, this._text.length);
    this._setCaretRaw(raw, { preferPath: loc.path });
  }

  _handleTab(dir) {
    const loc = this._caretLoc || { path: [], offset: 0 };
    const slots = this._slots || [];
    if (loc.path.length) {
      const key = pathKey(loc.path);
      const idx = slots.findIndex(s => s.key === key);
      const target = idx >= 0 ? slots[idx + dir] : null;
      if (target) {
        this._gotoSlot(target, dir);
        return true;
      }
      const topIndex = loc.path[0]?.nodeIndex ?? 0;
      const top = this._doc.children[topIndex];
      if (top?.src) {
        const raw = dir > 0 ? top.src.end : top.src.start;
        this._setCaretRaw(raw, { preferPath: [], writeInputs: true });
        return true;
      }
      return false;
    }
    if (dir > 0) {
      const target = slots.find(s => s.start > this._caretRaw || (s.start === this._caretRaw && s.end > this._caretRaw));
      if (target) { this._gotoSlot(target, dir); return true; }
      return false;
    }
    const before = [...slots].reverse().find(s => s.end < this._caretRaw || (s.end === this._caretRaw && s.start < s.end));
    if (before) { this._gotoSlot(before, dir); return true; }
    return false;
  }

  _gotoSlot(slot, dir) {
    const raw = dir > 0 ? slot.start : slot.end;
    const stop = this._stops.find(s => s.raw === raw && sameSteps(s.path, slot.path) && s.offset === (dir > 0 ? 0 : undefined));
    const exact = this._stops.find(s => s.raw === raw && sameSteps(s.path, slot.path));
    if (exact) { this._setCaretStop(exact); return; }
    if (stop) { this._setCaretStop(stop); return; }
    this._setCaretRaw(raw, { preferPath: slot.path });
  }

  _structuralDelete(dir) {
    const res = structuralDelete(this._doc, this._text, this._caretLoc, dir);
    if (!res) return false;
    this._applyText(res.text, res.caret, { source: 'api' });
    return true;
  }

  /** Backspace at the caret: removes the previous atom or whole structure. */
  backspace() { return this._structuralDelete(-1); }

  /** Delete at the caret: removes the next atom or whole structure. */
  deleteForward() { return this._structuralDelete(1); }

  _stopForHit(hit) {
    if (!hit) return null;
    const direct = this._hitMap.get(`${pathKey(hit.path)}|${hit.offset}`);
    if (direct) {
      const stop = this._stops.find(s => s.raw === rawOfBoundary(this._doc, hit.path, hit.offset, this._text.length) && sameSteps(s.path, hit.path) && s.offset === hit.offset)
        || this._stopForRaw(rawOfBoundary(this._doc, hit.path, hit.offset, this._text.length));
      return stop;
    }
    const raw = rawOfBoundary(this._doc, hit.path, hit.offset, this._text.length);
    return this._stopForRaw(raw);
  }

  _stopFromPoint(clientX, clientY) {
    if (!this._svgEl || !this._layout) {
      return this._stops[this._stops.length - 1] || { raw: this._text.length, path: [], offset: 0 };
    }
    const rect = this._svgEl.getBoundingClientRect();
    const outsideX = clientX < rect.left - 4 || clientX > rect.right + 4;
    const outsideY = clientY < rect.top - 6 || clientY > rect.bottom + 6;
    if (outsideX || outsideY) {
      const stops = this._stops;
      if (!stops.length) return { raw: this._text.length, path: [], offset: 0 };
      if (clientX <= rect.left) return stops[0];
      if (clientX >= rect.right) return stops[stops.length - 1];
      const vbOut = this._svgEl.viewBox?.baseVal;
      if (!vbOut || !vbOut.width) return stops[stops.length - 1];
      const pxOut = (clientX - rect.left) / rect.width * vbOut.width;
      let nearest = stops[0];
      let nearestD = Infinity;
      for (const s of stops) {
        const h = this._hitMap.get(`${pathKey(s.path)}|${s.offset}`);
        if (!h) continue;
        const d = Math.abs((h.x + this.pad) * this.fontSize - pxOut);
        if (d < nearestD) { nearestD = d; nearest = s; }
      }
      return nearest;
    }
    const vb = this._svgEl.viewBox?.baseVal;
    if (!vb || !vb.width) return this._stopForRaw(this._caretRaw);
    const px = (clientX - rect.left) / rect.width * vb.width;
    const py = (clientY - rect.top) / rect.height * vb.height;
    const S = this.fontSize;
    const pad = this.pad;
    const pt = { x: px / S - pad, y: py / S - (this._layout.h + pad) };
    let bestCont = null;
    let bestArea = Infinity;
    for (const c of this._layout.containers || []) {
      const top = c.y;
      const bottom = c.y + c.h + c.d;
      const x0 = c.x - 0.12;
      const x1 = c.x + c.w + 0.12;
      if (pt.x >= x0 && pt.x <= x1 && pt.y >= top && pt.y <= bottom) {
        const area = Math.max(0.05, c.w) * Math.max(0.05, c.h + c.d);
        const depth = c.path.length;
        const bestDepth = bestCont ? bestCont.path.length : -1;
        if (depth > bestDepth || (depth === bestDepth && area < bestArea)) { bestCont = c; bestArea = area; }
      }
    }
    const candidates = (this._layout.hits || []).filter(h => bestCont ? sameSteps(h.path, bestCont.path) : true);
    let chosen = null;
    let bd = Infinity;
    for (const h of candidates) {
      const verticalPenalty = (pt.y < h.yTop ? h.yTop - pt.y : pt.y > h.yBottom ? pt.y - h.yBottom : 0) * 0.5;
      const d = Math.abs(pt.x - h.x) + verticalPenalty;
      if (d < bd) { bd = d; chosen = h; }
    }
    if (!chosen) return this._stopForRaw(this._caretRaw);
    return this._stopForHit(chosen) || this._stopForRaw(this._caretRaw);
  }

  _handlePointerDown(e) {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault();
    const stop = this._stopFromPoint(e.clientX, e.clientY);
    this.focus();
    this._setCaretStop(stop);
  }

  _handleFocus(el) {
    this.root.classList.add('is-focused');
    this._updateCaretVisibility();
    this.opts.onFocus?.({ target: el });
    this._emit('focus', { target: el });
  }

  _handleBlur(el) {
    // focusout on the root clears the class when focus leaves the component
    this.opts.onBlur?.({ target: el });
    this._emit('blur', { target: el });
  }

  // ---------------------------------------------------------------------
  // Editing commands
  // ---------------------------------------------------------------------
  insertText(str, opts = {}) {
    if (str == null) return this.getState();
    const text = String(str);
    const range = opts.range || this._selectionRange();
    const start = clamp(range.start, 0, this._text.length);
    const end = clamp(range.end, 0, this._text.length);
    const newText = this._text.slice(0, start) + text + this._text.slice(end);
    const caret = opts.caret != null ? start + opts.caret : start + text.length;
    this._applyText(newText, caret, { source: 'api', pushUndo: opts.pushUndo !== false });
    if (opts.focus !== false) this.focus();
    return this.getState();
  }

  insertLatex(latex, opts = {}) {
    return this.smartPaste({ text: String(latex ?? '') }, opts.range || null);
  }

  _hasBaseBefore(before) {
    const trimmed = before.replace(/\s+$/, '');
    if (!trimmed) return false;
    return !BASE_STOP_CHARS.test(trimmed);
  }

  insertTemplate(kind, opts = {}) {
    const spec = typeof kind === 'string' ? CALC_TEMPLATES[kind] : kind;
    if (!spec) throw new Error(`Unknown calculator template: ${kind}`);
    const range = opts.range || this._selectionRange();
    const start = clamp(range.start, 0, this._text.length);
    const end = clamp(range.end, 0, this._text.length);
    const selected = this._text.slice(start, end);
    let insert = spec.text ?? '';
    let caretOffset = spec.caret ?? insert.length;
    if (spec.baseAware) {
      if (selected) {
        const base = `(${selected})`;
        insert = base + (spec.withBase || '^()');
        caretOffset = base.length + (spec.caretWithBase ?? 2);
      } else if (this._hasBaseBefore(this._text.slice(0, start))) {
        insert = spec.withBase || insert;
        caretOffset = spec.caretWithBase ?? caretOffset;
      } else {
        insert = spec.withoutBase || insert;
        caretOffset = spec.caretWithoutBase ?? 1;
      }
    } else if (selected && spec.wrap) {
      insert = spec.wrap(selected);
      caretOffset = insert.length;
    }
    const newText = this._text.slice(0, start) + insert + this._text.slice(end);
    this._applyText(newText, start + caretOffset, { source: 'api' });
    if (opts.focus !== false) this.focus();
    return { inserted: insert, caret: start + caretOffset, state: this.getState() };
  }

  submit() {
    const state = this.getState();
    this.opts.onSubmit?.(state);
    this._emit('submit', state);
    return state;
  }

  undo() {
    if (!this._undo.length) return false;
    this._future.push({ text: this._text, caret: this._caretRaw });
    const prev = this._undo.pop();
    this._applyText(prev.text, prev.caret, { source: 'api', pushUndo: false });
    return true;
  }

  redo() {
    if (!this._future.length) return false;
    this._undo.push({ text: this._text, caret: this._caretRaw });
    const next = this._future.pop();
    this._applyText(next.text, next.caret, { source: 'api', pushUndo: false });
    return true;
  }

  // ---------------------------------------------------------------------
  // Clipboard and transfers
  // ---------------------------------------------------------------------
  getTransferPayloads(selection = null) {
    let doc = this._cleanDoc;
    let raw = this._text;
    if (selection && selection.end > selection.start) {
      raw = this._text.slice(selection.start, selection.end);
      const parsed = parseNaturalExpression(raw, { style: this.opts.style });
      doc = cleanAst(parsed.doc);
    }
    let latex = '';
    try { latex = toLatex(doc); } catch { latex = ''; }
    let json = '';
    try { json = JSON.stringify(doc); } catch { /* */ }
    let mathml = '';
    try { mathml = toMathML(doc, { semantics: true }); } catch { /* */ }
    return { text: latex, latex, json, mathml, ast: doc, raw };
  }

  _clipboardGet(data, type) {
    try { return data.getData(type) || ''; } catch { return ''; }
  }

  _handleCopy(e, cut) {
    if (!e.clipboardData) return;
    const ta = this.capture;
    const hasSel = ta.selectionStart !== ta.selectionEnd;
    const sel = hasSel ? { start: Math.min(ta.selectionStart, ta.selectionEnd), end: Math.max(ta.selectionStart, ta.selectionEnd) } : null;
    const payloads = this.getTransferPayloads(sel);
    e.preventDefault();
    e.clipboardData.setData('text/plain', payloads.text);
    try { e.clipboardData.setData('text/html', payloads.mathml); } catch { /* */ }
    try { e.clipboardData.setData('application/x-equation-editor+json', payloads.json); } catch { /* */ }
    this.opts.onCopy?.(payloads);
    this._emit('copy', payloads);
    if (cut) {
      if (sel) {
        const next = this._text.slice(0, sel.start) + this._text.slice(sel.end);
        this._applyText(next, sel.start, { source: 'api' });
      } else if (this._text.length) {
        this._applyText('', 0, { source: 'api' });
      }
    }
  }

  _handlePaste(e) {
    if (!e.clipboardData) return;
    e.preventDefault();
    const ta = this.capture;
    const payload = {
      json: this._clipboardGet(e.clipboardData, 'application/x-equation-editor+json'),
      html: this._clipboardGet(e.clipboardData, 'text/html'),
      text: this._clipboardGet(e.clipboardData, 'text/plain'),
    };
    const a = ta.selectionStart ?? this._caretRaw;
    const b = ta.selectionEnd ?? a;
    this.smartPaste(payload, { start: Math.min(a, b), end: Math.max(a, b) });
  }

  insertTransferData(dataTransfer, range = null) {
    const payload = {
      json: this._clipboardGet(dataTransfer, 'application/x-equation-editor+json'),
      html: this._clipboardGet(dataTransfer, 'text/html'),
      text: this._clipboardGet(dataTransfer, 'text/plain'),
    };
    return this.smartPaste(payload, range);
  }

  _sourceFromJson(raw) {
    try {
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') return null;
      const doc = parsed.ast && typeof parsed.ast === 'object' ? parsed.ast : parsed;
      if (!doc.type && !Array.isArray(doc)) return null;
      const norm = A.normalizeMath(doc);
      const text = astToNaturalText(norm);
      return text || toLatex(norm);
    } catch { return null; }
  }

  smartPaste(payload = {}, range = null) {
    const text = this._text;
    const sel = range || this._selectionRange();
    const start = clamp(sel.start ?? this._caretRaw, 0, text.length);
    const end = clamp(sel.end ?? start, start, text.length);
    const data = payload || {};
    let inserted = null;
    let format = 'text';
    if (data.json) {
      const s = this._sourceFromJson(data.json);
      if (s != null) { inserted = s; format = 'ast'; }
    }
    if (inserted == null && data.html && /<math[\s>]/i.test(data.html)) {
      const m = data.html.match(/<math[\s\S]*<\/math>/i);
      if (m) {
        try { inserted = astToNaturalText(parseMathML(m[0])); format = 'mathml'; } catch { /* */ }
      }
    }
    const rawText = String(data.text ?? '').trim();
    if (inserted == null && rawText && (rawText.startsWith('{') || rawText.startsWith('['))) {
      const s = this._sourceFromJson(rawText);
      if (s != null) { inserted = s; format = 'ast'; }
    }
    if (inserted == null && rawText && /<math[\s>]/i.test(rawText)) {
      const m = rawText.match(/<math[\s\S]*<\/math>/i);
      if (m) {
        try { inserted = astToNaturalText(parseMathML(m[0])); format = 'mathml'; } catch { /* */ }
      }
    }
    if (inserted == null && rawText) {
      const stripped = rawText
        .replace(/^\$\$([\s\S]*?)\$\$$/, '$1')
        .replace(/^\$([\s\S]*?)\$$/, '$1')
        .replace(/^\\\[([\s\S]*)\\\]$/, '$1')
        .replace(/^\\\(([\s\S]*)\\\)$/, '$1')
        .trim();
      if (/\\[A-Za-z]+|\\[,;!]/.test(stripped)) {
        try {
          const parsed = parseLatex(stripped);
          const source = astToNaturalText(parsed.doc);
          if (source && source.trim()) { inserted = source; format = 'latex'; }
        } catch { /* fall through to plain text */ }
      }
      if (inserted == null) {
        inserted = rawText.replace(/\r?\n+/g, ' ');
        format = 'text';
      }
    }
    if (inserted == null) return { format: 'empty', inserted: '', state: this.getState() };
    const newText = text.slice(0, start) + inserted + text.slice(end);
    const caret = start + inserted.length;
    this._applyText(newText, caret, { source: 'api' });
    this.focus();
    const detail = { format, inserted, state: this.getState() };
    this.opts.onPaste?.(detail);
    this._emit('paste', detail);
    return detail;
  }

  // ---------------------------------------------------------------------
  // Raw source bindings
  // ---------------------------------------------------------------------
  bindRawInput(el) {
    if (!el || el.nodeType !== 1) return () => {};
    const existing = this._boundRaw.find(b => b.el === el);
    if (existing) return () => this.unbindRawInput(el);
    const onInput = () => {
      if (this._applying) return;
      this._handleNativeInput(el);
    };
    const onKeyDown = (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        this.submit();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        this.capture.focus({ preventScroll: true });
      }
    };
    const onCaret = () => {
      if (this._applying) return;
      this._syncCaretFromInput(el);
    };
    el.addEventListener('input', onInput);
    el.addEventListener('keydown', onKeyDown);
    el.addEventListener('click', onCaret);
    el.addEventListener('keyup', onCaret);
    el.addEventListener('select', onCaret);
    this._boundRaw.push({ el, onInput, onKeyDown, onCaret });
    el.value = this._text;
    this._setSelection(el, this._caretRaw);
    return () => this.unbindRawInput(el);
  }

  unbindRawInput(el) {
    const idx = this._boundRaw.findIndex(b => b.el === el);
    if (idx < 0) return;
    const b = this._boundRaw[idx];
    el.removeEventListener('input', b.onInput);
    el.removeEventListener('keydown', b.onKeyDown);
    el.removeEventListener('click', b.onCaret);
    el.removeEventListener('keyup', b.onCaret);
    el.removeEventListener('select', b.onCaret);
    this._boundRaw.splice(idx, 1);
  }

  setSourceVisible(open) {
    const show = !!open && this.opts.showSource;
    this._sourceVisible = show;
    if (this.sourcePanel) this.sourcePanel.hidden = !show;
    if (this.toggleBtn) {
      this.toggleBtn.setAttribute('aria-expanded', String(show));
      this.toggleBtn.textContent = show ? 'Hide source' : (this.opts.sourceToggleLabel || 'Edit source');
    }
    this.root.classList.toggle('source-open', show);
    if (show && this.sourceTextarea) {
      this.sourceTextarea.value = this._text;
      this._setSelection(this.sourceTextarea, this._caretRaw);
      try { this.sourceTextarea.focus({ preventScroll: true }); } catch { /* */ }
    } else if (!show) {
      this.focus();
    }
    return show;
  }

  destroy() {
    for (const b of [...this._boundRaw]) this.unbindRawInput(b.el);
    this.capture.removeEventListener('keydown', this._onCapKeyDown);
    this.capture.removeEventListener('input', this._onCapInput);
    this.capture.removeEventListener('paste', this._onCapPaste);
    this.capture.removeEventListener('copy', this._onCapCopy);
    this.capture.removeEventListener('cut', this._onCapCut);
    this.capture.removeEventListener('focus', this._onCapFocus);
    this.capture.removeEventListener('blur', this._onCapBlur);
    this.capture.removeEventListener('keyup', this._onCapKeyUp);
    this.capture.removeEventListener('click', this._onCapKeyUp);
    this.capture.removeEventListener('select', this._onCapKeyUp);
    this.capture.removeEventListener('compositionstart', this._onCompositionStart);
    this.capture.removeEventListener('compositionend', this._onCompositionEnd);
    this.display.removeEventListener('pointerdown', this._onPointerDown);
    this.toggleBtn.removeEventListener('click', this._onToggle);
    this.root.removeEventListener('focusin', this._onRootFocusIn);
    this.root.removeEventListener('focusout', this._onRootFocusOut);
    if (this.opts.acceptDrop) {
      this.root.removeEventListener('dragover', this._onDragOver);
      this.root.removeEventListener('dragleave', this._onDragLeave);
      this.root.removeEventListener('drop', this._onDrop);
    }
    this._listeners.clear();
    this.root.remove();
  }
}

export function createCalcEntry(container, opts = {}) {
  return new CalcEntry(container, opts);
}

export default { CalcEntry, createCalcEntry, CALC_TEMPLATES };
