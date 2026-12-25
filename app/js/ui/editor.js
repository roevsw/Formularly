/**
 * WYSIWYG equation editor controller.
 * The AST is the source of truth; the SVG is rendered from a fresh layout on
 * every edit and click/keyboard events are mapped through layout hit geometry.
 */
import * as A from '../core/ast.js';
import { layoutMath } from '../core/layout.js';
import { renderLayoutSvg, svgToPng } from '../core/render.js';
import { parseLatex, toLatex } from '../core/latex.js';
import { toMathML, parseMathML } from '../core/mathml.js';
import { toOmml, toPowerPointMath } from '../core/omml.js';
import { parseChemFormula, parseChemEquation } from '../core/chemistry.js';
import { applyFormatAlignment } from '../core/lines-align.js';
import { addNudge, greekLetter, recogniseFunctionAtCaret, extractEquationData, defaultFencePlacement, fenceGroupOfNode, limitPlacementDefault } from '../core/format-core.js';
import { clampZoom } from '../core/zoom.js';

const svgNS = 'http://www.w3.org/2000/svg';
const sameSteps = (a, b) => a.length === b.length && a.every((s, i) => s.nodeIndex === b[i].nodeIndex && s.slot === b[i].slot && s.row === b[i].row && s.col === b[i].col);

export class WysiwygEditor {
  constructor(mount, opts = {}) {
    this.mount = mount;
    this.opts = { baseFontSize: 32, zoom: 1, theme: 'light', ...opts };
    this.doc = A.createMath([]);
    this.cursor = { steps: [], offset: 0 };
    this.history = [];
    this.future = [];
    this.layout = null;
    this.svg = null;
    this.warnings = [];
    this.onChange = opts.onChange || (() => {});
    this.onCursor = opts.onCursor || (() => {});
    this.onHistory = opts.onHistory || (() => {});
    this.focused = false;
    this.readOnly = false;
    this.peers = [];
    this._lastLayoutMs = 0;
    this._bound = false;
    this.typingStyle = this.opts.typingStyle || 'math';
    this.typingSize = this.opts.typingSize || null;
    this._bindEvents();
    this.render();
  }

  /** Style assigned to characters typed next (a Style menu entry). */
  setTypingStyle(style) {
    this.typingStyle = style || 'math';
    this.opts.typingStyle = this.typingStyle;
    this.opts.onTypingChange?.(this.typingStyle, this.typingSize);
  }

  /** Size level assigned to characters typed next (a Size menu entry). */
  setTypingSize(size) {
    this.typingSize = size && size !== 'full' ? size : null;
    this.opts.typingSize = this.typingSize;
    this.opts.onTypingChange?.(this.typingStyle, this.typingSize);
  }

  get fontSize() { return this.opts.baseFontSize * (this.opts.zoom || 1); }

  _bindEvents() {
    if (this._bound) return;
    this._bound = true;
    this.mount.setAttribute('tabindex', '0');
    this.mount.setAttribute('role', 'application');
    this.mount.setAttribute('aria-label', 'Equation editing area');
    // The editing area is an editable surface so that text from input methods,
    // dictation, emoji pickers and on-screen keyboards reaches it as real text
    // input events instead of only as key presses. The rendered equation stays
    // an SVG; the browser's own edits are intercepted below and applied to the AST.
    this.mount.setAttribute('contenteditable', 'true');
    this.mount.setAttribute('spellcheck', 'false');
    this.mount.setAttribute('autocorrect', 'off');
    this.mount.setAttribute('autocapitalize', 'off');
    this.mount.setAttribute('aria-multiline', 'false');
    this.mount.addEventListener('focus', () => { this.focused = true; this.mount.classList.add('focused'); this.updateCaret(); });
    this.mount.addEventListener('blur', () => { this.focused = false; this.mount.classList.remove('focused'); this.updateCaret(); });
    this.mount.addEventListener('click', e => this._handleClick(e));
    this.mount.addEventListener('keydown', e => this._handleKeyDown(e));
    this.mount.addEventListener('beforeinput', e => this._handleBeforeInput(e));
    this.mount.addEventListener('input', e => this._handleInput(e));
    this.mount.addEventListener('compositionstart', e => this._handleCompositionStart(e));
    this.mount.addEventListener('compositionupdate', e => this._handleCompositionUpdate(e));
    this.mount.addEventListener('compositionend', e => this._handleCompositionEnd(e));
    this.mount.addEventListener('paste', e => this._handlePaste(e));
    this.mount.addEventListener('copy', e => this._handleCopy(e));
    this.mount.addEventListener('cut', e => this._handleCut(e));
    if (typeof ResizeObserver !== 'undefined') {
      this._resizeWidth = this.mount.offsetWidth || this.mount.clientWidth || 0;
      this._resizeFrame = null;
      try {
        this._resizeObserver = new ResizeObserver(entries => {
          const entry = entries?.[0];
          const border = entry?.borderBoxSize;
          const inlineSize = Array.isArray(border) ? border[0]?.inlineSize : border?.inlineSize;
          const width = inlineSize ?? this.mount.offsetWidth ?? 0;
          if (!width || Math.abs(width - this._resizeWidth) <= 1) return;
          this._resizeWidth = width;
          if (this._resizeFrame != null) return;
          const schedule = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
          this._resizeFrame = schedule(() => {
            this._resizeFrame = null;
            this.render();
          });
        });
        this._resizeObserver.observe(this.mount, { box: 'border-box' });
      } catch { this._resizeObserver = null; }
    }
  }

  setDoc(doc, opts = {}) {
    const normalized = A.normalizeMath(doc || A.createMath([]));
    if (!opts.silent) this.pushHistory();
    this._verticalGoalX = null;
    this.doc = normalized;
    this.cursor = opts.cursor || { steps: [], offset: normalized.children.length };
    this.future = [];
    this.render();
  }

  setLatex(src, opts = {}) {
    const parsed = parseLatex(src);
    this.warnings = parsed.warnings;
    this.setDoc(parsed.doc, opts);
    return parsed.warnings;
  }

  getLatex() { return toLatex(this.doc); }
  getMathML() { return toMathML(this.doc, { semantics: true }); }
  getOmml() { return toOmml(this.doc, { display: this.doc.style !== 'inline' }); }
  getPowerPointMath() { return toPowerPointMath(this.doc); }
  getJSON() { return JSON.stringify(this.doc, null, 2); }

  setDisplayStyle(inline) {
    if ((this.doc.style === 'inline') === inline) return;
    this.pushHistory();
    this.doc.style = inline ? 'inline' : 'display';
    this.render();
  }

  /** Run a Format alignment command (align-left, align-at-equals, ...) on the equation's multi-line node. */
  applyAlignment(commandOrValue, opts = {}) {
    if (this.readOnly) return false;
    const next = applyFormatAlignment(this.doc, commandOrValue, opts);
    if (!next || A.canonicalJson(next) === A.canonicalJson(this.doc)) return false;
    this.pushHistory();
    this.doc = A.normalizeMath(next);
    this._commit();
    return true;
  }

  setZoom(z) { this.opts.zoom = clampZoom(z); this.render(); this.opts.onZoom?.(this.opts.zoom); }

  pushHistory() {
    if (this._suppressHistory) return;
    this.history.push({ doc: A.clone(this.doc), cursor: A.clone(this.cursor) });
    if (this.history.length > 100) this.history.shift();
    this.future = [];
    this.onHistory({ canUndo: this.history.length > 0, canRedo: false });
  }

  undo() {
    if (!this.history.length) return;
    this._verticalGoalX = null;
    this.future.push({ doc: A.clone(this.doc), cursor: A.clone(this.cursor) });
    const prev = this.history.pop();
    this.doc = prev.doc; this.cursor = prev.cursor;
    this.render();
    this.onHistory({ canUndo: this.history.length > 0, canRedo: this.future.length > 0 });
  }

  redo() {
    if (!this.future.length) return;
    this._verticalGoalX = null;
    this.history.push({ doc: A.clone(this.doc), cursor: A.clone(this.cursor) });
    const next = this.future.pop();
    this.doc = next.doc; this.cursor = next.cursor;
    this.render();
    this.onHistory({ canUndo: this.history.length > 0, canRedo: this.future.length > 0 });
  }

  /** Widest equation line that fits the editor box, in em (null when unmeasurable). */
  _availableMaxWidth() {
    if (Number.isFinite(this.opts.maxWidth) && this.opts.maxWidth > 0) return this.opts.maxWidth;
    const width = this.mount?.clientWidth || 0;
    if (!width) return null;
    let padL = 0, padR = 0;
    try {
      const cs = typeof getComputedStyle === 'function' ? getComputedStyle(this.mount) : null;
      padL = parseFloat(cs?.paddingLeft || '') || 0;
      padR = parseFloat(cs?.paddingRight || '') || 0;
    } catch { /* unmeasured layout */ }
    const inner = width - padL - padR;
    if (inner <= 0) return null;
    // The rendered SVG pads 0.35em on each side; keep display equations inside the box.
    // When the zoomed view leaves less than a usable measure, let the editor scroll
    // instead of breaking the equation into single-character lines.
    const em = inner / this.fontSize - 0.7;
    return em > 8 ? em : null;
  }

  render() {
    const t0 = performance.now();
    const maxWidth = this._availableMaxWidth();
    const layout = layoutMath(this.doc, {
      editing: true,
      fontSize: this.fontSize,
      ...(maxWidth ? { maxWidth } : {}),
      ...(this.opts.sizes ? { sizes: this.opts.sizes } : {}),
      ...(this.opts.spacing ? { spacing: this.opts.spacing } : {}),
    });
    this.layout = layout;
    this._lastLayoutMs = performance.now() - t0;
    const svg = renderLayoutSvg(layout, {
      pxPerEm: this.fontSize,
      padding: 0.35,
      editing: true,
      color: this.opts.color || 'currentColor',
      className: 'eqe-editor-svg',
      ariaLabel: A.toPlainText(this.doc) || 'Empty equation',
    });
    this.svg = svg;
    this.mount.innerHTML = svg
      + (this.doc.children.length === 0 ? '<div class="eqe-empty-hint">Start typing, paste LaTeX, or choose a template →</div>' : '')
      + '<span class="eqe-input-anchor" aria-hidden="true">\u200b</span>';
    this._svgEl = this.mount.querySelector('svg');
    this._anchorEl = this.mount.querySelector('.eqe-input-anchor');
    this._appendCaret();
    this.updateCaret();
    this._renderPresence();
    this.onChange(this.doc, this.getLatex(), { layout, warnings: this.warnings, renderMs: this._lastLayoutMs });
    this.onCursor(this.cursor);
  }

  setPeers(peers) {
    this.peers = Array.isArray(peers) ? peers : [];
    this._renderPresence();
  }

  setReadOnly(value) {
    const next = !!value;
    if (this.readOnly === next) return;
    this.readOnly = next;
    this.mount.classList.toggle('read-only', next);
    this.mount.setAttribute('aria-readonly', next ? 'true' : 'false');
    this.mount.setAttribute('contenteditable', next ? 'false' : 'true');
    this.render();
  }

  _renderPresence() {
    if (!this._svgEl) return;
    const previous = this._svgEl.querySelector('g.eqe-peers');
    if (previous) previous.remove();
    if (!this.peers.length || !this.layout) return;
    const S = this.fontSize, pad = 0.35, L = this.layout;
    const group = document.createElementNS(svgNS, 'g');
    group.setAttribute('class', 'eqe-peers');
    group.setAttribute('pointer-events', 'none');
    for (const peer of this.peers) {
      const cursor = peer?.cursor || { steps: [], offset: 0 };
      let hit = null;
      try { hit = this._findHit(Array.isArray(cursor.steps) ? cursor.steps : [], Number(cursor.offset) || 0); }
      catch { hit = null; }
      if (!hit) continue;
      const x = (hit.x + pad) * S;
      const yTop = (hit.yTop + L.h + pad) * S;
      const yBot = (hit.yBottom + L.h + pad) * S;
      const color = /^#[0-9a-fA-F]{3,8}$/.test(String(peer.color || '')) ? peer.color : '#2563eb';
      const bar = document.createElementNS(svgNS, 'rect');
      bar.setAttribute('x', String(x - S * 0.03));
      bar.setAttribute('y', String(yTop));
      bar.setAttribute('width', String(Math.max(1.5, S * 0.06)));
      bar.setAttribute('height', String(Math.max(S * 0.9, yBot - yTop)));
      bar.setAttribute('rx', '1');
      bar.setAttribute('fill', color);
      bar.setAttribute('opacity', '0.9');
      group.appendChild(bar);
      const label = document.createElementNS(svgNS, 'text');
      label.setAttribute('x', String(x + S * 0.12));
      label.setAttribute('y', String(Math.max(10, yTop - 2)));
      label.setAttribute('fill', color);
      label.setAttribute('font-size', String(Math.max(10, S * 0.32)));
      label.setAttribute('font-family', 'system-ui, sans-serif');
      label.textContent = String(peer.name || 'Guest').slice(0, 24);
      group.appendChild(label);
    }
    this._svgEl.appendChild(group);
  }

  _appendCaret() {
    if (!this._svgEl) return;
    const S = this.fontSize, pad = 0.35;
    const caret = document.createElementNS(svgNS, 'rect');
    caret.setAttribute('class', 'eqe-caret');
    caret.setAttribute('width', Math.max(1, S * 0.035));
    const caretFill = this.opts.caretColor || getComputedStyle(this.mount).getPropertyValue('--focus-color').trim() || '#2563eb';
    caret.setAttribute('fill', caretFill);
    caret.setAttribute('pointer-events', 'none');
    // The classic editor's cursor is an L: the bar at the insertion point plus a line
    // under the whole box the cursor is in (base, superscript, limit…), both
    // sized to that box.
    const base = document.createElementNS(svgNS, 'rect');
    base.setAttribute('class', 'eqe-caret-base');
    base.setAttribute('fill', caretFill);
    base.setAttribute('pointer-events', 'none');
    this._svgEl.appendChild(base);
    this._svgEl.appendChild(caret);
    this._caretEl = caret;
    this._caretBaseEl = base;
    // Subtle editing frame around each editable container is drawn by CSS hover/placeholder only.
  }

  updateCaret() {
    if (!this._caretEl || !this.layout) return;
    const hit = this._findHit(this.cursor.steps, this.cursor.offset);
    const S = this.fontSize, pad = 0.35, L = this.layout;
    const base = this._caretBaseEl;
    if (!hit) {
      this._caretEl.style.display = 'none';
      if (base) base.style.display = 'none';
      this._syncInputSelection();
      return;
    }
    this._caretEl.style.display = '';
    const stroke = Math.max(1, S * 0.035);
    const x = (hit.x + pad) * S;
    const key = JSON.stringify(this.cursor.steps || []);
    const box = (L.containers || []).find(c => JSON.stringify(c.path || []) === key);
    // The bar spans exactly the box the cursor is in (a superscript gets a
    // short bar); it used to be at least 0.9 em tall wherever it was. An
    // empty box is drawn as a placeholder from 0.4 em above its baseline to
    // 0.12 em below (layout.js placeholderOps), so the bar fits that box.
    let top = hit.yTop, bottom = hit.yBottom;
    if (box?.empty && box.h > 0) {
      const size = box.h / 0.5;
      top = box.y + box.h - 0.4 * size;
      bottom = box.y + box.h + 0.12 * size;
    }
    const yTop = (top + L.h + pad) * S;
    const height = Math.max(S * 0.2, (bottom - top) * S);
    this._caretEl.setAttribute('x', String(x - stroke / 2));
    this._caretEl.setAttribute('y', String(yTop));
    this._caretEl.setAttribute('width', String(stroke));
    this._caretEl.setAttribute('height', String(height));
    this._caretEl.classList.toggle('blink', this.focused);
    if (base) {
      // The classic editor's L: a line under the box the cursor is in. Not under the
      // whole equation or a whole line of it, only under an inner box
      // (superscript, limit, numerator, matrix cell…).
      const last = (this.cursor.steps || [])[(this.cursor.steps || []).length - 1];
      const owner = last ? A.containerOwner(this.doc, this.cursor.steps) : null;
      const innerBox = !!last && owner?.type !== 'lines';
      if (box && innerBox) {
        const left = (box.x + pad) * S;
        const width = Math.max(box.w * S, stroke);
        base.style.display = '';
        base.setAttribute('x', String(left));
        base.setAttribute('y', String(yTop + height - stroke));
        base.setAttribute('width', String(width));
        base.setAttribute('height', String(stroke));
        base.classList.toggle('blink', this.focused);
      } else {
        base.style.display = 'none';
      }
    }
    this._syncInputSelection();
  }

  _findHit(steps, offset) {
    const hits = this.layout?.hits || [];
    // Prefer exact path/offset; fall back to any hit in same container closest to offset.
    for (const h of hits) if (sameSteps(h.path, steps) && h.offset === offset) return h;
    let best = null, bd = Infinity;
    for (const h of hits) {
      if (sameSteps(h.path, steps)) {
        const d = Math.abs(h.offset - offset);
        if (d < bd) { bd = d; best = h; }
      }
    }
    return best || hits[0] || { x: 0, yTop: -0.7, yBottom: 0.2 };
  }

  _ensureCursorValid() {
    const container = A.resolveContainer(this.doc, this.cursor.steps);
    if (!container) { this.cursor = { steps: [], offset: Math.min(this.cursor.offset, this.doc.children.length) }; return; }
    this.cursor.offset = Math.max(0, Math.min(this.cursor.offset, container.length));
    // The cursor sits in a large operator's limit: keep that box drawn even
    // when its last character is deleted, so the cursor never disappears.
    const last = this.cursor.steps[this.cursor.steps.length - 1];
    if (last && (last.slot === 1 || last.slot === 2)) {
      const holder = A.resolveContainer(this.doc, this.cursor.steps.slice(0, -1))?.[last.nodeIndex];
      if (holder?.type === 'template' && holder.template === 'nary') {
        holder.props = { ...(holder.props || {}), [last.slot === 1 ? 'hasSub' : 'hasSup']: true };
      }
    }
  }

  _commit() {
    this._ensureCursorValid();
    this.render();
  }

  // -------------------------------------------------------------------------
  // Editing operations
  // -------------------------------------------------------------------------
  insertNodes(nodes, opts = {}) {
    if (this.readOnly) return;
    this._verticalGoalX = null;
    const list = (Array.isArray(nodes) ? nodes : [nodes]).map(A.normalizeNode);
    if (list.length === 1 && list[0].type === 'lines') {
      const steps = this.cursor.steps || [];
      const ctx = this._lineContext(steps);
      if (ctx.kind === 'lines' && steps.length === ctx.lineSteps.length) {
        // Pasting lines into a line inserts them as new lines below it.
        this.pushHistory();
        const pastedLines = list[0].lines.map(line => line.map(A.normalizeNode));
        const newRow = ctx.row + 1;
        ctx.linesNode.lines.splice(newRow, 0, ...pastedLines);
        this.cursor = { steps: [...A.clone(ctx.parentSteps), { nodeIndex: ctx.nodeIndex, row: newRow }], offset: 0 };
        this._commit();
        return;
      }
    }
    this.pushHistory();
    const cur = A.insertAt(this.doc, this.cursor, list);
    this.cursor = cur;
    if (opts.cursor) this.cursor = opts.cursor(cur, list);
    this._commit();
  }

  insertText(text) {
    if (!text) return;
    // Dead keys and on-screen keyboards deliver ^ and _ as text (possibly with the next character), not as a keydown.
    const m = /[\^_]/.exec(text);
    if (m) {
      this.insertText(text.slice(0, m.index));
      this.startScript(m[0] === '^' ? 'sup' : 'sub');
      this.insertText(text.slice(m.index + 1));
      return;
    }
    const nodes = this.typedNodes(text);
    this.insertNodes(nodes);
    // Recognised function names are marked while typing in the automatic and letter styles.
    if (['math', 'text', 'variable', 'function'].includes(this.typingStyle || 'math')) this._recogniseTypedFunction();
  }

  /** AST nodes for typed text, honouring the current typing style and size. */
  typedNodes(text) {
    const style = this.typingStyle || 'math';
    const roleFor = { text: 'text', function: 'function', variable: 'variable', vector: 'vector', user1: 'user1', user2: 'user2' }[style]
      || (A.ROLES.includes(style) ? style : null);
    const raw = style === 'greek' ? [...text].map(greekLetter).join('') : text;
    const size = this.typingSize;
    const sizeValue = size && size !== 'full' ? (typeof size === 'object' ? { ...size } : size) : null;
    return [...raw].map(ch => {
      const node = (ch === ' ' || ch === '\u00a0') ? A.char('\u00a0', roleFor || 'space') : A.char(ch, roleFor);
      if (sizeValue) node.size = typeof sizeValue === 'object' ? { ...sizeValue } : sizeValue;
      return node;
    });
  }

  _recogniseTypedFunction() {
    const functions = this.opts.functions;
    if (!Array.isArray(functions) || !functions.length) return null;
    const container = A.resolveContainer(this.doc, this.cursor.steps);
    if (!container) return null;
    const matched = recogniseFunctionAtCaret(container, this.cursor.offset, functions);
    if (matched) this.render();
    return matched;
  }

  /** Move the selected items (or the item before the caret) with Ctrl+Arrow keys. */
  nudgeSelection(key, fine = false) {
    if (this.readOnly) return 0;
    // One screen pixel at the current zoom: the SVG uses this.fontSize CSS
    // pixels per em, so one pixel is 1/fontSize em at every nesting level.
    // Shift halves the step for very fine adjustments.
    const pxPerEm = Number(this.fontSize) || 32;
    const step = (fine ? 0.5 : 1) / pxPerEm;
    const dx = key === 'ArrowLeft' ? -step : key === 'ArrowRight' ? step : 0;
    const dy = key === 'ArrowUp' ? -step : key === 'ArrowDown' ? step : 0;
    if (!dx && !dy) return 0;
    if (typeof this.applyToSelection === 'function' && this.hasSelection?.()) {
      return this.applyToSelection(nodes => addNudge(nodes, dx, dy));
    }
    const container = A.resolveContainer(this.doc, this.cursor.steps);
    if (!container || this.cursor.offset === 0) return 0;
    const node = container[this.cursor.offset - 1];
    if (!node) return 0;
    this.pushHistory();
    addNudge([node], dx, dy);
    this._commit();
    return 1;
  }

  /** True when the browser's native selection spans the whole editing area (as `fill` selects it). */
  _nativeSelectionCoversAll() {
    const doc = this.mount.ownerDocument;
    const win = doc?.defaultView || (typeof window !== 'undefined' ? window : null);
    const selection = win && typeof win.getSelection === 'function' ? win.getSelection() : null;
    if (!selection || !selection.rangeCount) return false;
    const range = selection.getRangeAt(0);
    if (!range || range.collapsed) return false;
    const count = (this.mount.childNodes || []).length;
    return count > 0 && range.startContainer === this.mount && range.endContainer === this.mount
      && range.startOffset === 0 && range.endOffset === count;
  }

  /** Replace the whole equation with inserted text as one undo step. */
  _replaceAllWithText(text) {
    if (this.readOnly) return;
    this.clearSelection?.();
    this.pushHistory();
    this._suppressHistory = true;
    try {
      this.doc.children.splice(0, this.doc.children.length);
      this.cursor = { steps: [], offset: 0 };
      if (text) this.insertText(text);
      else this._commit();
    } finally {
      this._suppressHistory = false;
    }
  }

  insertSymbol(ch) {
    if (!ch) return;
    if (ch === '\u2003') this.insertNodes([A.space('quad')]);
    else if (ch === '\u2009') this.insertNodes([A.space('thin')]);
    else if (ch === '\u200b') this.insertNodes([A.space('negthin')]);
    else this.insertNodes([A.char(ch)]);
  }

  /** Insert a template node, with optional wrapping of the previous atom. */
  insertTemplate(nodeOrSpec, opts = {}) {
    if (this.readOnly) return;
    let node;
    if (nodeOrSpec.type) node = A.normalizeNode(nodeOrSpec);
    else node = A.createTemplateFromSpec(nodeOrSpec);
    // Preferences decide where a new fence and a new operator's limits are
    // placed unless the chosen template already says so.
    const prefs = { placement: this.opts?.placement || null };
    if (node.type === 'template' && node.template === 'fence' && !node.props?.vAlign) {
      const placement = defaultFencePlacement(prefs, fenceGroupOfNode(node));
      if (placement && placement !== 'baseline') node.props = { ...(node.props || {}), vAlign: placement };
    }
    if (node.type === 'template' && node.template === 'nary' && node.props?.limits == null) {
      const isIntegral = /[∫∬∭∮∯∰∱∲∳⨌]/.test(node.props?.op || '∑');
      const mode = limitPlacementDefault(prefs, isIntegral ? 'integral' : 'sum');
      node.props = { ...(node.props || {}), limits: mode === 'abovebelow' ? 'abovebelow' : 'scripts' };
    }

    if (node.type === 'template' && node.template === 'scripts' && !node.props?.tensor
      && !(node.slots?.[0] || []).length && !opts.keepBase) {
      return this._insertScriptBoxes(node);
    }
    const container = A.resolveContainer(this.doc, this.cursor.steps) || this.doc.children;
    const wrapKinds = ['accent', 'overunder', 'strike', 'box'];
    const shouldWrap = (node.type === 'accent' || node.type === 'overunder' || node.type === 'strike' || node.type === 'box')
      && this.cursor.offset > 0 && !opts.noWrap;
    this.pushHistory();
    if (shouldWrap) {
      const prevIndex = this.cursor.offset - 1;
      const prev = container[prevIndex];
      if (prev) {
        // For accents/boxes, the newly created template wraps the previous atom.
        node.slots[0] = [prev];
        container.splice(prevIndex, 1, node);
        const nodeIndex = prevIndex;
        // Cursor goes to end of wrapped base (or label slot for overbrace/underbrace).
        const slot = node.type === 'overunder' && node.slots.length > 1 ? 0 : 0;
        const inner = node.slots[slot] || [];
        this.cursor = { steps: [...this.cursor.steps, { nodeIndex, slot }], offset: inner.length };
        this._commit();
        return node;
      }
    }
    const at = this.cursor.offset;
    container.splice(at, 0, node);
    this.cursor = { steps: [...this.cursor.steps, ...this._firstContainerStep(node, at)] };
    if (!this._firstContainerStep(node, at).length) this.cursor = { steps: A.clone(this.cursor.steps), offset: at + 1 };
    else {
      const cont = A.resolveContainer(this.doc, this.cursor.steps);
      this.cursor.offset = cont ? cont.length : 0;
    }
    this._commit();
    return node;
  }

  /**
   * Insert a script template (superscript, subscript or both, after or
   * before the base) the way the classic editor does: only the script boxes are added.
   * A script after the base goes on the character before the cursor, as
   * typing ^ or _ does, so 2 then Superscript gives 2 with an exponent box;
   * if that character already carries scripts, the new box joins them. With
   * nothing before the cursor, and for scripts before the base, the node has
   * no base box (noBase): the base is whatever is typed next to it.
   */
  _insertScriptBoxes(node) {
    const p = { ...(node.props || {}) };
    const container = A.resolveContainer(this.doc, this.cursor.steps) || this.doc.children;
    const at = this.cursor.offset;
    const firstSlot = p.hasSub ? 1 : 2;
    const prev = !p.pre && at > 0 ? container[at - 1] : null;
    this.pushHistory();
    if (prev && prev.type === 'template' && prev.template === 'scripts' && !prev.props?.pre
      && !prev.props?.tensor && Array.isArray(prev.slots) && prev.slots.length >= 3) {
      prev.props = { ...(prev.props || {}) };
      if (p.hasSub) prev.props.hasSub = true;
      if (p.hasSup) prev.props.hasSup = true;
      this.cursor = { steps: [...this.cursor.steps, { nodeIndex: at - 1, slot: firstSlot }], offset: (prev.slots[firstSlot] || []).length };
      this._commit();
      return prev;
    }
    if (prev) {
      node.props = p;
      node.slots[0] = [prev];
      container.splice(at - 1, 1, node);
      this.cursor = { steps: [...this.cursor.steps, { nodeIndex: at - 1, slot: firstSlot }], offset: 0 };
      this._commit();
      return node;
    }
    node.props = { ...p, noBase: true };
    container.splice(at, 0, node);
    this.cursor = { steps: [...this.cursor.steps, { nodeIndex: at, slot: firstSlot }], offset: 0 };
    this._commit();
    return node;
  }

  _firstContainerStep(node, nodeIndex) {
    if (!node) return [];
    if (node.type === 'matrix') return [{ nodeIndex, row: 0, col: 0 }];
    if (node.type === 'pile') return [{ nodeIndex, row: 0 }];
    if (node.type === 'lines') return [{ nodeIndex, row: 0 }];
    // An arrow with a label below only starts in that label box.
    if (node.template === 'arrow' && node.props?.hasAbove === false && node.props?.hasBelow) return [{ nodeIndex, slot: 1 }];
    if (Array.isArray(node.slots) && node.slots.length) return [{ nodeIndex, slot: 0 }];
    if (Array.isArray(node.children)) return [{ nodeIndex }];
    return [];
  }

  startScript(kind) {
    if (this.readOnly) return;
    const container = A.resolveContainer(this.doc, this.cursor.steps) || this.doc.children;
    const at = this.cursor.offset;
    const prev = at > 0 ? container[at - 1] : null;
    // In an empty subscript or superscript box there is nothing to attach a
    // script to: another click would only stack empty boxes inside the empty
    // one. Nesting starts once the box holds something (2, then x², gives the
    // 2 its own exponent).
    if (!prev && container.length === 0 && this.cursor.steps.length) {
      const last = this.cursor.steps[this.cursor.steps.length - 1];
      const owner = A.containerOwner(this.doc, this.cursor.steps);
      if (owner?.type === 'template' && owner.template === 'scripts' && last.slot > 0) {
        // In the empty exponent of x, Subscript adds the subscript to the
        // same x (and the reverse) and moves there; asking for the script
        // the cursor is already in changes nothing.
        const want = kind === 'sub' ? 1 : kind === 'sup' ? 2 : null;
        const offered = s => (s === 1 ? owner.props?.hasSub : owner.props?.hasSup) === true || (owner.slots[s] || []).length > 0;
        if (want === last.slot) return;
        if (want != null && !owner.props?.tensor && !offered(want)) {
          this.pushHistory();
          owner.props = { ...(owner.props || {}), [want === 1 ? 'hasSub' : 'hasSup']: true };
          this.cursor = { steps: [...this.cursor.steps.slice(0, -1), { ...last, slot: want }], offset: 0 };
          this._commit();
          return;
        }
        // Otherwise a new script goes inside this box, as in the classic editor.
      }
    }
    // A subscript or superscript added to something that already carries
    // scripts goes into that node (x² then subscript gives x_i^2), as in
    // the classic editor, instead of starting a new node with an empty base.
    if (prev && prev.type === 'template' && prev.template === 'scripts' && Array.isArray(prev.slots) && prev.slots.length >= 3) {
      this.pushHistory();
      prev.props = { ...(prev.props || {}) };
      if (kind === 'sub' || kind === 'both') prev.props.hasSub = true;
      if (kind === 'sup' || kind === 'both') prev.props.hasSup = true;
      const slot = kind === 'sup' ? 2 : 1;
      this.cursor = { steps: [...this.cursor.steps, { nodeIndex: at - 1, slot }], offset: prev.slots[slot].length };
      this._commit();
      return;
    }
    if (prev && !(prev.type === 'template' && prev.template === 'scripts')) {
      this.pushHistory();
      const base = container[at - 1];
      const node = A.template('scripts', [[base], [], []], { hasSub: kind === 'sub' || kind === 'both', hasSup: kind === 'sup' || kind === 'both' });
      container.splice(at - 1, 1, node);
      const nodeIndex = at - 1;
      const slot = kind === 'sup' ? 2 : 1;
      this.cursor = { steps: [...this.cursor.steps, { nodeIndex, slot }], offset: 0 };
      this._commit();
      return;
    }
    const node = A.template('scripts', [[], [], []], { hasSub: kind === 'sub' || kind === 'both', hasSup: kind === 'sup' || kind === 'both' });
    this.insertTemplate(node);
  }

  /** A structure (template, matrix, pile, lines…), not a single character. */
  _isStructure(node) {
    return !!node && !['char', 'text', 'space'].includes(node.type);
  }

  /**
   * The classic editor's rule for Delete and Backspace next to a structure: the first
   * press selects it, the next press deletes it, so a whole integral or
   * fraction is never lost to one key press. Returns false when no selection
   * support is installed (the structure is then deleted as before).
   */
  _selectStructure(steps, index, opts = {}) {
    if (typeof this.selectNode !== 'function') return false;
    return !!this.selectNode(steps, index, opts);
  }

  /**
   * Remove one subscript or superscript box of a scripts node and keep its
   * base. When no script is left the node gives way to its base characters.
   */
  _removeScriptSlot(node, parentSteps, index, slot, opts = {}) {
    const parent = A.resolveContainer(this.doc, parentSteps);
    if (!parent || parent[index] !== node) return false;
    if (opts.history !== false) this.pushHistory();
    node.slots[slot] = [];
    node.props = { ...(node.props || {}), [slot === 1 ? 'hasSub' : 'hasSup']: false };
    const empty = s => !(node.slots[s] || []).length;
    const offered = s => (s === 1 ? node.props.hasSub : node.props.hasSup) === true;
    const scriptsLeft = [1, 2].some(s => !empty(s) || offered(s));
    if (!scriptsLeft) {
      const base = node.slots[0] || [];
      parent.splice(index, 1, ...base);
      this.cursor = { steps: A.clone(parentSteps), offset: index + (node.props.pre ? 0 : base.length) };
    } else {
      this.cursor = { steps: A.clone(parentSteps), offset: index + 1 };
    }
    this._commit();
    return true;
  }

  /** A subscript/superscript node (after or before its base), not a tensor. */
  _isScriptsNode(node) {
    return node?.type === 'template' && node.template === 'scripts' && !node.props?.tensor
      && Array.isArray(node.slots) && node.slots.length >= 3;
  }

  /**
   * Backspace at the start of a box of x² (the classic editor never deletes the base):
   * an empty script box is removed, a filled one is selected first; at the
   * start of the base the key acts on what comes before x².
   */
  /**
   * Act on the scripts of x² as one item next to the cursor: an empty script
   * is removed (the base stays), a filled one is selected first.
   */
  _actOnScripts(node, parentSteps, index) {
    const filled = [1, 2].find(s => (node.slots[s] || []).length);
    if (filled == null) {
      const first = node.props?.hasSub ? 1 : 2;
      this._removeScriptSlot(node, parentSteps, index, first);
      const again = A.resolveContainer(this.doc, parentSteps)?.[index];
      if (again === node && this._isScriptsNode(node)) this._removeScriptSlot(node, parentSteps, index, first === 1 ? 2 : 1, { history: false });
      return true;
    }
    if (typeof this.selectScriptSlot === 'function' && this.selectScriptSlot(parentSteps, index, filled)) return true;
    return this._removeScriptSlot(node, parentSteps, index, filled);
  }

  _backspaceAtScriptBox(node, parentSteps, index, slot) {
    // Scripts before the base: the scripts are the item before the base.
    if (slot === 0 && node.props?.pre) return this._actOnScripts(node, parentSteps, index);
    if (slot === 0) {
      this.cursor = { steps: A.clone(parentSteps), offset: index };
      this.deleteBackward();
      return true;
    }
    if (slot !== 1 && slot !== 2) return false;
    if (!(node.slots[slot] || []).length) return this._removeScriptSlot(node, parentSteps, index, slot);
    if (typeof this.selectScriptSlot === 'function') return !!this.selectScriptSlot(parentSteps, index, slot);
    return this._removeScriptSlot(node, parentSteps, index, slot);
  }

  deleteBackward() {
    if (this.readOnly) return;
    const container = A.resolveContainer(this.doc, this.cursor.steps);
    if (!container) return;
    this._verticalGoalX = null;
    if (this.cursor.offset > 0) {
      const prev = container[this.cursor.offset - 1];
      // After x² the item before the cursor is the exponent, not the x.
      if (this._isScriptsNode(prev) && !prev.props?.pre && this._actOnScripts(prev, this.cursor.steps, this.cursor.offset - 1)) return;
      if (this._isStructure(prev) && this._selectStructure(this.cursor.steps, this.cursor.offset - 1, { unwrapScripts: true })) return;
      this.pushHistory();
      this.cursor = A.deleteBefore(this.doc, this.cursor);
      this._commit();
      return;
    }
    const last = this.cursor.steps[this.cursor.steps.length - 1];
    if (last && last.row != null && last.col == null && last.slot == null) {
      const owner = A.containerOwner(this.doc, this.cursor.steps);
      if (owner?.type === 'lines' && this._joinLineBackward()) return;
    }
    // At the start of a box inside a structure: select the structure (as
    // the classic editor does); the next Backspace deletes it.
    if (this.cursor.steps.length) {
      const parentSteps = this.cursor.steps.slice(0, -1);
      const parent = A.resolveContainer(this.doc, parentSteps);
      const owner = parent?.[last.nodeIndex];
      if (this._isScriptsNode(owner) && last.slot != null
        && this._backspaceAtScriptBox(owner, parentSteps, last.nodeIndex, last.slot)) return;
      if (parent && last.nodeIndex != null && last.nodeIndex < parent.length) {
        if (this._selectStructure(parentSteps, last.nodeIndex, { unwrapScripts: true })) return;
        this.pushHistory();
        parent.splice(last.nodeIndex, 1);
        this.cursor = { steps: parentSteps, offset: last.nodeIndex };
        this._commit();
      }
    }
  }

  deleteForward() {
    if (this.readOnly) return;
    const container = A.resolveContainer(this.doc, this.cursor.steps);
    if (!container) return;
    this._verticalGoalX = null;
    if (this.cursor.offset < container.length) {
      const next = container[this.cursor.offset];
      // x² is one node here, but in the classic editor the x is its own character:
      // Delete before x² removes the x and keeps the exponent.
      const base = next?.type === 'template' && next.template === 'scripts' && !next.props?.pre && !next.props?.tensor
        ? (next.slots?.[0] || []) : null;
      if (base && base.length) {
        if (this._isStructure(base[0])) {
          if (this._selectStructure([...this.cursor.steps, { nodeIndex: this.cursor.offset, slot: 0 }], 0)) return;
        } else {
          this.pushHistory();
          base.splice(0, 1);
          if (!base.length) next.props = { ...(next.props || {}), noBase: true };
          this._commit();
          return;
        }
      }
      // A script with no base: the script itself is the next item.
      if (base && !base.length && this._actOnScripts(next, this.cursor.steps, this.cursor.offset)) return;
      if (this._isStructure(next) && this._selectStructure(this.cursor.steps, this.cursor.offset)) return;
      this.pushHistory();
      this.cursor = A.deleteAfter(this.doc, this.cursor);
      this._commit();
      return;
    }
    const last = this.cursor.steps[this.cursor.steps.length - 1];
    if (last && last.row != null && last.col == null && last.slot == null) {
      const owner = A.containerOwner(this.doc, this.cursor.steps);
      if (owner?.type === 'lines' && this._joinLineForward()) return;
    }
    // Between x and its scripts (the end of the base box) the next item is
    // the script: an empty one is removed, a filled one is selected first.
    if (last && last.slot === 0 && this.cursor.steps.length) {
      const parentSteps = this.cursor.steps.slice(0, -1);
      const parent = A.resolveContainer(this.doc, parentSteps);
      const owner = parent?.[last.nodeIndex];
      if (this._isScriptsNode(owner) && !owner.props?.pre) {
        this._actOnScripts(owner, parentSteps, last.nodeIndex);
        return;
      }
    }
    // At the end of any other box inside a structure Delete does nothing, as
    // in the classic editor (it used to delete whatever came after the whole structure).
  }

  // -------------------------------------------------------------------------
  // Several lines in one equation
  // -------------------------------------------------------------------------

  /** Innermost line container holding the cursor: the root or a row of a lines node. */
  _lineContext(steps) {
    const list = steps || [];
    for (let k = list.length; k >= 1; k--) {
      const prefix = list.slice(0, k);
      const last = prefix[k - 1];
      if (!last || last.row == null || last.col != null || last.slot != null) continue;
      const owner = A.containerOwner(this.doc, prefix);
      if (owner?.type === 'lines' && Array.isArray(owner.lines) && Array.isArray(owner.lines[last.row])) {
        return {
          kind: 'lines', lineSteps: prefix, parentSteps: prefix.slice(0, -1),
          row: last.row, nodeIndex: last.nodeIndex, linesNode: owner, container: owner.lines[last.row],
        };
      }
    }
    return { kind: 'root', lineSteps: [], parentSteps: null, row: null, nodeIndex: null, linesNode: null, container: this.doc.children || [] };
  }

  /**
   * Start a new line below the current one. Inside a multi-line node the
   * current line is split at the caret (or after the atom being edited); a
   * plain equation is wrapped into a two-line node at the caret.
   */
  enterNewLine() {
    if (this.readOnly) return false;
    this._verticalGoalX = null;
    const steps = this.cursor.steps || [];
    const ctx = this._lineContext(steps);
    const line = ctx.container;
    const insideLine = steps.length > ctx.lineSteps.length;
    let splitAt;
    if (insideLine) {
      const next = steps[ctx.lineSteps.length];
      splitAt = Math.max(0, Math.min(line.length, (next?.nodeIndex ?? 0) + 1));
    } else {
      splitAt = Math.max(0, Math.min(this.cursor.offset, line.length));
    }
    if (ctx.kind === 'root' && this.doc.children.length === 1 && this.doc.children[0]?.type === 'lines') {
      // Caret sits just outside a multi-line node: add an empty line at the near end.
      const linesNode = this.doc.children[0];
      this.pushHistory();
      if (this.cursor.offset <= 0) {
        linesNode.lines.unshift([]);
        this.cursor = { steps: [{ nodeIndex: 0, row: 0 }], offset: 0 };
      } else {
        linesNode.lines.push([]);
        this.cursor = { steps: [{ nodeIndex: 0, row: linesNode.lines.length - 1 }], offset: 0 };
      }
      this._commit();
      return true;
    }
    this.pushHistory();
    const rest = line.splice(splitAt);
    if (ctx.kind === 'lines') {
      const newRow = ctx.row + 1;
      ctx.linesNode.lines.splice(newRow, 0, rest);
      this.cursor = {
        steps: [...A.clone(ctx.parentSteps), { nodeIndex: ctx.nodeIndex, row: newRow }],
        offset: 0,
      };
    } else {
      const first = ctx.container.slice();
      const node = A.normalizeNode({ type: 'lines', lines: [first, rest], align: 'left', valign: 'center', props: {} });
      this.doc.children = [node];
      this.cursor = { steps: [{ nodeIndex: 0, row: 1 }], offset: 0 };
    }
    this._commit();
    return true;
  }

  /** Backspace at the start of a line: join it to the line above. */
  _joinLineBackward() {
    const steps = this.cursor.steps;
    const last = steps[steps.length - 1];
    const owner = A.containerOwner(this.doc, steps);
    const parentSteps = steps.slice(0, -1);
    if (last.row <= 0) {
      // Start of the first line: step out to before the multi-line node.
      this.cursor = { steps: A.clone(parentSteps), offset: last.nodeIndex };
      this.updateCaret();
      this.onCursor?.(this.cursor);
      return true;
    }
    this.pushHistory();
    const prev = owner.lines[last.row - 1] || [];
    const cur = owner.lines[last.row] || [];
    const joinOffset = prev.length;
    prev.push(...cur);
    owner.lines.splice(last.row, 1);
    if (owner.lines.length <= 1) {
      const only = owner.lines[0] || [];
      const parent = A.resolveContainer(this.doc, parentSteps);
      if (parent && parent[last.nodeIndex] === owner) parent.splice(last.nodeIndex, 1, ...only);
      this.cursor = { steps: A.clone(parentSteps), offset: last.nodeIndex + joinOffset };
    } else {
      this.cursor = { steps: [...A.clone(parentSteps), { nodeIndex: last.nodeIndex, row: last.row - 1 }], offset: joinOffset };
    }
    this._commit();
    return true;
  }

  /** Delete at the end of a line: join the line below into this one. */
  _joinLineForward() {
    const steps = this.cursor.steps;
    const last = steps[steps.length - 1];
    const owner = A.containerOwner(this.doc, steps);
    const parentSteps = steps.slice(0, -1);
    if (last.row >= owner.lines.length - 1) {
      this.cursor = { steps: A.clone(parentSteps), offset: last.nodeIndex + 1 };
      this.updateCaret();
      this.onCursor?.(this.cursor);
      return true;
    }
    this.pushHistory();
    const cur = owner.lines[last.row] || [];
    const next = owner.lines[last.row + 1] || [];
    const joinOffset = cur.length;
    cur.push(...next);
    owner.lines.splice(last.row + 1, 1);
    if (owner.lines.length <= 1) {
      const only = owner.lines[0] || [];
      const parent = A.resolveContainer(this.doc, parentSteps);
      if (parent && parent[last.nodeIndex] === owner) parent.splice(last.nodeIndex, 1, ...only);
      this.cursor = { steps: A.clone(parentSteps), offset: last.nodeIndex + joinOffset };
    } else {
      this.cursor = { steps: A.clone(steps), offset: joinOffset };
    }
    this._commit();
    return true;
  }

  /**
   * The visible boxes of the node at `nodeIndex` in the container at
   * `parentSteps`, in the order the eye reads them (left to right; stacked
   * boxes such as subscript and superscript keep their slot order). Slots the
   * layout does not show (an unused subscript) are left out.
   */
  _nodeBoxes(containers, parentSteps, nodeIndex) {
    const depth = parentSteps.length;
    const pathKey = path => (path || []).map(s => `${s.nodeIndex ?? ''}:${s.slot ?? ''}:${s.row ?? ''}:${s.col ?? ''}`).join('/');
    const minX = new Map();
    for (const hit of this.layout?.hits || []) {
      const key = pathKey(hit.path);
      minX.set(key, Math.min(minX.get(key) ?? Infinity, hit.x));
    }
    return containers
      .filter(c => c.path.length === depth + 1 && sameSteps(c.path.slice(0, depth), parentSteps) && c.path[depth].nodeIndex === nodeIndex)
      .map((c, order) => ({ ...c, order, x: minX.get(pathKey(c.path)) }))
      .filter(c => !this.layout || c.x !== undefined)
      .sort((p, q) => {
        const ps = p.path[depth], qs = q.path[depth];
        const stackedP = ps.row != null && ps.col == null && ps.slot == null;
        const stackedQ = qs.row != null && qs.col == null && qs.slot == null;
        if (stackedP && stackedQ && ps.row !== qs.row) return ps.row - qs.row;
        if (Math.abs((p.x ?? 0) - (q.x ?? 0)) > 0.01) return (p.x ?? 0) - (q.x ?? 0);
        return p.order - q.order;
      });
  }

  /**
   * Arrow left/right follow the equation's structure, as in the classic editor: an
   * element is entered box by box and left after its last box, so the arrow
   * keys reach every place and always lead out of nested scripts.
   */
  moveHorizontal(dir) {
    this._verticalGoalX = null;
    const containers = A.editableContainers(this.doc);
    const steps = this.cursor.steps;
    const container = A.resolveContainer(this.doc, steps) || this.doc.children;
    const offset = Math.min(this.cursor.offset, container.length);
    const parentSteps = steps.slice(0, -1);
    const last = steps[steps.length - 1];
    if (dir > 0) {
      if (offset < container.length) {
        const boxes = this._nodeBoxes(containers, steps, offset);
        this.cursor = boxes.length
          ? { steps: A.clone(boxes[0].path), offset: 0 }
          : { steps: A.clone(steps), offset: offset + 1 };
      } else if (steps.length) {
        const boxes = this._nodeBoxes(containers, parentSteps, last.nodeIndex);
        const i = boxes.findIndex(c => sameSteps(c.path, steps));
        this.cursor = i >= 0 && i < boxes.length - 1
          ? { steps: A.clone(boxes[i + 1].path), offset: 0 }
          : { steps: A.clone(parentSteps), offset: (last.nodeIndex || 0) + 1 };
      }
    } else {
      if (offset > 0) {
        const boxes = this._nodeBoxes(containers, steps, offset - 1);
        const end = boxes[boxes.length - 1];
        this.cursor = end
          ? { steps: A.clone(end.path), offset: end.container.length }
          : { steps: A.clone(steps), offset: offset - 1 };
      } else if (steps.length) {
        const boxes = this._nodeBoxes(containers, parentSteps, last.nodeIndex);
        const i = boxes.findIndex(c => sameSteps(c.path, steps));
        this.cursor = i > 0
          ? { steps: A.clone(boxes[i - 1].path), offset: boxes[i - 1].container.length }
          : { steps: A.clone(parentSteps), offset: last.nodeIndex || 0 };
      }
    }
    this.updateCaret();
    this.onCursor(this.cursor);
  }

  _verticalTarget(dir) {
    if (!this.layout) return null;
    const steps = this.cursor.steps || [];
    const cur = this._findHit(steps, this.cursor.offset);
    if (!cur) return null;
    const cx = cur.x, cy = (cur.yTop + cur.yBottom) / 2;
    const goal = this._verticalGoalX != null ? this._verticalGoalX : cx;
    const ctx = this._lineContext(steps);
    let candidates;
    if (ctx.kind === 'lines') {
      const atLineLevel = sameSteps(steps, ctx.lineSteps);
      const parentSteps = ctx.lineSteps.slice(0, -1);
      const lineStep = ctx.lineSteps[ctx.lineSteps.length - 1];
      if (atLineLevel) {
        candidates = (this.layout.hits || []).filter(h => {
          const p = h.path || [];
          if (p.length !== ctx.lineSteps.length) return false;
          if (!sameSteps(p.slice(0, -1), parentSteps)) return false;
          const st = p[p.length - 1];
          return st.nodeIndex === lineStep.nodeIndex && st.slot == null && st.col == null && st.row != null && st.row !== ctx.row;
        });
      } else {
        candidates = (this.layout.hits || []).filter(h => {
          const p = h.path || [];
          if (p.length < ctx.lineSteps.length) return false;
          if (!sameSteps(p.slice(0, parentSteps.length), parentSteps)) return false;
          const st = p[parentSteps.length];
          return st && st.nodeIndex === lineStep.nodeIndex && st.slot == null && st.col == null && st.row != null;
        });
      }
    } else {
      candidates = this.layout.hits || [];
    }
    // The nearest line band in the arrow's direction wins; inside that band the
    // remembered column (or the nearest hit) decides the caret.
    let best = null, bestDy = Infinity;
    const bands = [];
    const isAncestorHit = h => {
      const p = h.path || [];
      if (p.length >= steps.length) return false;
      return sameSteps(p, steps.slice(0, p.length));
    };
    for (const h of candidates) {
      if (isAncestorHit(h)) continue;
      if (sameSteps(h.path, steps) && h.offset === this.cursor.offset) continue;
      const hy = (h.yTop + h.yBottom) / 2;
      const dy = (hy - cy) * dir;
      if (dy <= 0.12) continue;
      bands.push({ h, dy });
      if (dy < bestDy) bestDy = dy;
    }
    for (const { h, dy } of bands) {
      if (dy > bestDy + 0.3) continue;
      const d = Math.abs(h.x - goal);
      if (!best || d < best.score - 1e-9 || (Math.abs(d - best.score) <= 1e-9 && dy < best.dy)) {
        best = { h, score: d, dy };
      }
    }
    return best ? best.h : null;
  }

  moveVertical(dir) {
    const target = this._verticalTarget(dir);
    if (!target) return;
    if (this._verticalGoalX == null) {
      const cur = this._findHit(this.cursor.steps, this.cursor.offset);
      if (cur) this._verticalGoalX = cur.x;
    }
    this.cursor = { steps: A.clone(target.path), offset: target.offset };
    this.updateCaret();
    this.onCursor(this.cursor);
  }

  /**
   * Move between editable containers (template slots, matrix cells, pile rows,
   * equation containers) in document order. Returns true when focus stays in
   * the editor; at the first or last container it returns false so Tab can
   * leave the editor in natural focus order instead of trapping focus.
   */
  moveTab(dir) {
    this._verticalGoalX = null;
    const target = A.tabMove(this.doc, this.cursor.steps, this.cursor.offset, dir);
    if (!target) return false;
    this.cursor = { steps: A.clone(target.steps), offset: target.offset };
    this.updateCaret(); this.onCursor(this.cursor);
    return true;
  }

  /**
   * Choose the caret position for a point in layout coordinates (em). Line
   * rows of a multi-line node are full-width targets so a click in the blank
   * space beside a short line still lands on that line.
   */
  _hitAtPoint(pt) {
    if (!this.layout || !pt) return null;
    const containers = this.layout.containers || [];
    const hits = this.layout.hits || [];
    const prefixOf = (path, prefix) => {
      if (!prefix || prefix.length > path.length) return false;
      for (let i = 0; i < prefix.length; i++) if (!sameSteps([path[i]], [prefix[i]])) return false;
      return true;
    };
    const boundsOf = c => {
      let x0 = c.x, x1 = c.x + c.w;
      const path = c.path || [];
      const st = path[path.length - 1];
      if (st && st.row != null && st.col == null && st.slot == null) {
        const parent = containers.find(p => sameSteps(p.path, path.slice(0, -1)));
        if (parent) { x0 = Math.min(x0, parent.x); x1 = Math.max(x1, parent.x + parent.w); }
      }
      return { x0, x1, y0: c.y, y1: c.y + c.h + c.d };
    };
    let bestCont = null, bestArea = Infinity;
    for (const c of containers) {
      const b = boundsOf(c);
      if (pt.x < b.x0 - 0.1 || pt.x > b.x1 + 0.1 || pt.y < b.y0 || pt.y > b.y1) continue;
      const area = Math.max(0.05, b.x1 - b.x0) * Math.max(0.05, b.y1 - b.y0);
      const depth = c.path.length;
      const bestDepth = bestCont ? bestCont.path.length : -1;
      if (depth > bestDepth || (depth === bestDepth && area < bestArea)) { bestCont = c; bestArea = area; }
    }
    let candidates = bestCont ? hits.filter(h => sameSteps(h.path, bestCont.path)) : hits;
    // A grouping container above stacked lines (click between two lines) has
    // no caret of its own: fall back to every hit so the nearest line wins.
    if (bestCont && candidates.length <= 2) {
      const hasStackChildren = containers.some(c => c.path.length === bestCont.path.length + 1
        && prefixOf(c.path, bestCont.path)
        && c.path[c.path.length - 1].row != null && c.path[c.path.length - 1].col == null);
      if (hasStackChildren) candidates = hits;
    }
    let chosen = null, bd = Infinity;
    for (const h of candidates) {
      const verticalPenalty = (pt.y < h.yTop ? h.yTop - pt.y : pt.y > h.yBottom ? pt.y - h.yBottom : 0) * 2;
      const d = Math.abs(pt.x - h.x) + verticalPenalty;
      if (d < bd) { bd = d; chosen = h; }
    }
    return chosen ? { steps: A.clone(chosen.path), offset: chosen.offset } : null;
  }

  _handleClick(e) {
    if (!this.layout || !this._svgEl) return;
    e.preventDefault();
    this.mount.focus({ preventScroll: true });
    const pt = this._eventToEm(e);
    if (!pt) return;
    const chosen = this._hitAtPoint(pt);
    if (chosen) {
      this._verticalGoalX = null;
      this.cursor = { steps: A.clone(chosen.steps), offset: chosen.offset };
      this.updateCaret();
      this.onCursor(this.cursor);
    }
  }

  _eventToEm(e) {
    if (!this._svgEl) return null;
    const rect = this._svgEl.getBoundingClientRect();
    const vb = this._svgEl.viewBox?.baseVal;
    if (!vb || !vb.width) return null;
    const px = (e.clientX - rect.left) / rect.width * vb.width;
    const py = (e.clientY - rect.top) / rect.height * vb.height;
    const S = this.fontSize, pad = 0.35;
    // Inverse of group translate(-minX*S, -minY*S) = (pad*S, (h+pad)*S)
    return { x: px / S - pad, y: py / S - (this.layout.h + pad) };
  }

  /**
   * Browser text input events: text inserted by dictation, emoji pickers,
   * on-screen keyboards, automation and input-method commits arrives here
   * instead of as key presses. The browser's own DOM edit is cancelled and the
   * text is inserted into the equation AST at the caret; undo sees one edit per
   * event. Composition text is shown in the input anchor until it commits.
   */
  _handleBeforeInput(e) {
    const type = e.inputType || '';
    if (type === 'insertCompositionText' || type === 'updateCompositionText') {
      if (this._composition) { this._composition.domMutated = true; return; }
      if (this._compositionGuard && this._compositionGuard.data === e.data) {
        if (e.cancelable) e.preventDefault();
        this._compositionGuard = null;
        return;
      }
      if (type === 'insertCompositionText' && typeof e.data === 'string' && e.data) {
        const cancelable = !!e.cancelable;
        if (cancelable) e.preventDefault();
        if (this.readOnly) return;
        this.insertText(e.data);
        this._armCompositionGuard(e.data);
        if (!cancelable) this._skipInputData = e.data;
      }
      return;
    }
    if (type === 'deleteCompositionText' || type === 'deleteByComposition') {
      if (this._composition) { this._composition.domMutated = true; return; }
      if (e.cancelable) e.preventDefault();
      return;
    }
    if (type === 'insertFromComposition') {
      if (this._composition) {
        if (e.cancelable) e.preventDefault();
        this._composition.pendingCommit = typeof e.data === 'string' ? e.data : '';
        return;
      }
      if (this._compositionGuard && this._compositionGuard.data === e.data) {
        if (e.cancelable) e.preventDefault();
        this._compositionGuard = null;
        return;
      }
      if (typeof e.data === 'string' && e.data) {
        const cancelable = !!e.cancelable;
        if (cancelable) e.preventDefault();
        this.insertText(e.data);
        this._armCompositionGuard(e.data);
        if (!cancelable) this._skipInputData = e.data;
        return;
      }
      if (e.cancelable) e.preventDefault();
      return;
    }
    const plainInsert = type === 'insertText' || type === 'insertReplacementText';
    const richInsert = type === 'insertFromPaste' || type === 'insertFromDrop' || type === 'insertFromYank';
    if (plainInsert || richInsert) {
      const data = typeof e.data === 'string' ? e.data : '';
      const transfer = !data && e.dataTransfer && typeof e.dataTransfer.getData === 'function'
        ? (e.dataTransfer.getData('text/plain') || '')
        : '';
      const text = data || transfer;
      const cancelable = !!e.cancelable;
      if (!text && plainInsert) {
        // Without data the browser fills the editable DOM itself; the
        // following input event reads that text and clears it.
        if (this.readOnly && cancelable) e.preventDefault();
        return;
      }
      if (cancelable) e.preventDefault();
      if (this.readOnly) {
        if (!cancelable && this._hasStrayDom()) this.render();
        return;
      }
      if (plainInsert && this._nativeSelectionCoversAll()) {
        this._replaceAllWithText(text);
        if (!cancelable) this._skipInputData = text;
        return;
      }
      if (text) {
        this.insertText(text);
        if (!cancelable) this._skipInputData = text;
      } else if (!cancelable && this._hasStrayDom()) {
        this.render();
      }
      return;
    }
    // Line breaks, formatting commands, browser history and deletions are not
    // edits the rendered equation takes from the browser.
    if (e.cancelable) e.preventDefault();
  }

  _handleInput(e) {
    const type = e.inputType || '';
    if (this._composing || this._composition || e.isComposing) return;
    const compositionInsert = type === 'insertCompositionText' || type === 'insertFromComposition';
    if (type === 'updateCompositionText') return;
    if (compositionInsert && this._compositionGuard && this._compositionGuard.data === e.data) {
      this._compositionGuard = null;
      if (this._hasStrayDom()) this.render();
      return;
    }
    const textInsert = type === 'insertText' || type === 'insertReplacementText'
      || type === 'insertFromPaste' || type === 'insertFromDrop' || type === 'insertFromYank' || type === '';
    if (!textInsert && !compositionInsert) {
      if (this._hasStrayDom()) this.render();
      return;
    }
    if (this._skipInputData != null) {
      const pending = this._skipInputData;
      this._skipInputData = null;
      if (pending === e.data) {
        if (this._hasStrayDom()) this.render();
        return;
      }
    }
    let text = typeof e.data === 'string' ? e.data : '';
    if (!text) text = this._domInsertedText();
    if (this.readOnly) {
      if (this._hasStrayDom()) this.render();
      return;
    }
    if (text) {
      this.insertText(text);
      if (compositionInsert) this._armCompositionGuard(text);
    } else if (this._hasStrayDom()) {
      this.render();
    }
  }

  _handleCompositionStart() {
    this._composing = true;
    this._composition = { data: '', domMutated: false, pendingCommit: null };
    this._skipInputData = null;
    if (this._compositionGuardTimer != null && typeof clearTimeout === 'function') clearTimeout(this._compositionGuardTimer);
    this._compositionGuardTimer = null;
    this._compositionGuard = null;
    this.mount.classList.add('eqe-composing');
    if (this._anchorEl) this._positionInputAnchor(this._anchorEl);
  }

  _handleCompositionUpdate(e) {
    if (!this._composition) this._composition = { data: '', domMutated: false, pendingCommit: null };
    this._composing = true;
    this.mount.classList.add('eqe-composing');
    if (typeof e.data === 'string') this._composition.data = e.data;
  }

  _handleCompositionEnd(e) {
    const state = this._composition || { data: '', domMutated: true, pendingCommit: null };
    const hadComposition = !!this._composition;
    const hasData = typeof e?.data === 'string';
    const data = hasData ? e.data : '';
    const text = data || state.pendingCommit || (hasData ? '' : (state.data || ''));
    this._composing = false;
    this._composition = null;
    this._skipInputData = null;
    this.mount.classList.remove('eqe-composing');
    if (!hadComposition && text && this._compositionGuard && this._compositionGuard.data === text) {
      this._compositionGuard = null;
      if (state.domMutated || this._hasStrayDom()) this.render();
      return;
    }
    if (this.readOnly || !text) {
      if (state.domMutated || this._hasStrayDom()) this.render();
      return;
    }
    this._armCompositionGuard(text);
    this.insertText(text);
  }

  _armCompositionGuard(text) {
    if (this._compositionGuardTimer != null && typeof clearTimeout === 'function') clearTimeout(this._compositionGuardTimer);
    this._compositionGuard = { data: text };
    if (typeof setTimeout !== 'function') return;
    this._compositionGuardTimer = setTimeout(() => {
      this._compositionGuard = null;
      this._compositionGuardTimer = null;
    }, 200);
    if (this._compositionGuardTimer && typeof this._compositionGuardTimer.unref === 'function') {
      this._compositionGuardTimer.unref();
    }
  }

  _domInsertedText() {
    let text = '';
    for (const node of this.mount.childNodes || []) {
      if (node.nodeType === 3) { text += node.textContent || ''; continue; }
      if (node.nodeType !== 1) continue;
      if (node === this._svgEl) continue;
      if (node.classList?.contains?.('eqe-empty-hint')) continue;
      if (node.classList?.contains?.('eqe-input-anchor')) {
        text += (node.textContent || '').replace(/\u200b/g, '');
        continue;
      }
      text += node.textContent || '';
    }
    return text;
  }

  _hasStrayDom() {
    for (const node of this.mount.childNodes || []) {
      if (node.nodeType === 3) { if (node.textContent) return true; continue; }
      if (node.nodeType !== 1) continue;
      if (node === this._svgEl) continue;
      if (node.classList?.contains?.('eqe-empty-hint')) continue;
      if (node.classList?.contains?.('eqe-input-anchor')) {
        if ((node.textContent || '').replace(/\u200b/g, '')) return true;
        continue;
      }
      return true;
    }
    return false;
  }

  /** Keep the browser's native caret inside the hidden input anchor while focused. */
  _syncInputSelection() {
    if (!this.focused || this._composing) return;
    const anchor = this._anchorEl;
    if (!anchor) return;
    this._positionInputAnchor(anchor);
    const doc = this.mount.ownerDocument;
    const win = doc?.defaultView || (typeof window !== 'undefined' ? window : null);
    const selection = win && typeof win.getSelection === 'function' ? win.getSelection() : null;
    if (!selection || typeof doc.createRange !== 'function') return;
    const range = doc.createRange();
    range.selectNodeContents(anchor);
    range.collapse(false);
    selection.removeAllRanges();
    selection.addRange(range);
  }

  _positionInputAnchor(anchor) {
    const S = this.fontSize, pad = 0.35, L = this.layout;
    if (!L) return;
    const hit = this._findHit(this.cursor.steps, this.cursor.offset);
    if (!hit) return;
    anchor.style.fontSize = `${S}px`;
    if (typeof anchor.getBoundingClientRect !== 'function') return;
    if (!this._svgEl || typeof this._svgEl.getBoundingClientRect !== 'function') return;
    const svgRect = this._svgEl.getBoundingClientRect();
    const mountRect = this.mount.getBoundingClientRect();
    const vb = this._svgEl.viewBox?.baseVal;
    if (!vb || !vb.width || !vb.height) return;
    const scaleX = svgRect.width / vb.width;
    const scaleY = svgRect.height / vb.height;
    const x = svgRect.left - mountRect.left + (this.mount.scrollLeft || 0)
      + (((hit.x + pad) * S) - (vb.x || 0)) * scaleX;
    const y = svgRect.top - mountRect.top + (this.mount.scrollTop || 0)
      + (((hit.yTop + L.h + pad) * S) - (vb.y || 0)) * scaleY;
    anchor.style.left = `${Math.max(0, Math.round(x))}px`;
    anchor.style.top = `${Math.max(0, Math.round(y))}px`;
  }

  _handleKeyDown(e) {
    if (e.defaultPrevented) return;
    // Dead keys and input-method compositions produce their characters as
    // text input events, not as keys: leave the key to the browser and let the
    // composition/input handlers above collect the text.
    if (e.key === 'Dead' || e.key === 'Process' || e.isComposing || e.keyCode === 229) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
      // Ctrl+Arrow nudges the selected items (Shift for a finer step).
      e.preventDefault();
      this.nudgeSelection(e.key, e.shiftKey);
      return;
    }
    if (mod) {
      const k = e.key.toLowerCase();
      if (e.shiftKey && !e.altKey && (k === 'l' || k === 'j' || k === 'r')) {
        e.preventDefault();
        this.applyAlignment(k === 'l' ? 'align-left' : k === 'j' ? 'align-center' : 'align-right');
        return;
      }
      // Modifier commands are dispatched by the shared shortcut registry when
      // remapping is enabled, so an edited binding replaces the built-in one.
      if (this.opts.remappableShortcuts) return;
      if (k === 'z' && !e.shiftKey) { e.preventDefault(); this.undo(); return; }
      if ((k === 'z' && e.shiftKey) || k === 'y') { e.preventDefault(); this.redo(); return; }
      if (k === 'f') { e.preventDefault(); this.insertTemplate({ id: 'frac', template: 'frac', props: {}, slots: 2 }); return; }
      if (k === 'r') { e.preventDefault(); this.insertTemplate({ id: 'sqrt', template: 'root', props: {}, slots: 1 }); return; }
      if (k === 'h') { e.preventDefault(); this.startScript('sup'); return; }
      if (k === 'l') { e.preventDefault(); this.startScript('sub'); return; }
      if (k === 'j') { e.preventDefault(); this.startScript('both'); return; }
      if (k === 'b') { e.preventDefault(); this.togglePreviousStyle('bold'); return; }
      if (k === 'i') { e.preventDefault(); this.togglePreviousStyle('italic'); return; }
      if (k === 'c') { /* let copy event fire */ return; }
      if (k === 'v') { /* let paste event fire */ return; }
      if (k === 'x') { return; }
      if (k === 'a') { e.preventDefault(); this.cursor = { steps: [], offset: this.doc.children.length }; this.updateCaret(); return; }
      if (k === 's') { e.preventDefault(); this.opts.onSave?.(); return; }
      return;
    }
    switch (e.key) {
      case 'Backspace':
        e.preventDefault();
        if (this._nativeSelectionCoversAll()) this._replaceAllWithText('');
        else this.deleteBackward();
        return;
      case 'Delete':
        e.preventDefault();
        if (this._nativeSelectionCoversAll()) this._replaceAllWithText('');
        else this.deleteForward();
        return;
      case 'Enter': e.preventDefault(); this.enterNewLine(); return;
      case 'ArrowLeft': e.preventDefault(); this.moveHorizontal(-1); return;
      case 'ArrowRight': e.preventDefault(); this.moveHorizontal(1); return;
      case 'ArrowUp': e.preventDefault(); this.moveVertical(-1); return;
      case 'ArrowDown': e.preventDefault(); this.moveVertical(1); return;
      case 'Tab': if (this.moveTab(e.shiftKey ? -1 : 1)) e.preventDefault(); return;
      case 'Home': e.preventDefault(); this._verticalGoalX = null; this.cursor.offset = 0; this.updateCaret(); return;
      case 'End': { e.preventDefault(); this._verticalGoalX = null; const c = A.resolveContainer(this.doc, this.cursor.steps); this.cursor.offset = c ? c.length : 0; this.updateCaret(); return; }
      case '^': e.preventDefault(); this.startScript('sup'); return;
      case '_': e.preventDefault(); this.startScript('sub'); return;
      case 'Escape': e.preventDefault(); this.mount.blur(); return;
      default: break;
    }
    if (e.key.length === 1 && !e.altKey) {
      e.preventDefault();
      this.insertText(e.key);
    }
  }

  togglePreviousStyle(style) {
    if (this.hasSelection?.()) {
      const changed = this.toggleStyleOnSelection?.(style);
      if (changed) return changed;
    }
    const container = A.resolveContainer(this.doc, this.cursor.steps);
    if (!container || this.cursor.offset === 0) return;
    const node = container[this.cursor.offset - 1];
    if (node?.type !== 'char') return;
    this.pushHistory();
    node.style = node.style === style ? null : style;
    if (!node.style) delete node.style;
    this._commit();
  }

  _handleCopy(e) {
    if (!e.clipboardData) return;
    e.preventDefault();
    const latex = this.getLatex();
    const text = this.opts.copyText ? this.opts.copyText(this.doc, latex) : latex;
    const payload = { ast: this.doc, latex, selection: false };
    e.clipboardData.setData('text/plain', text);
    e.clipboardData.setData('application/x-equation-editor+json', this.getJSON());
    if (e.clipboardData.setData) e.clipboardData.setData('text/html', toMathML(this.doc, { semantics: true }));
    this.opts.onCopy?.({ latex, mathml: this.getMathML(), payload, selection: false });
  }

  _handleCut(e) {
    this._handleCopy(e);
    if (this.readOnly) return;
    if (this.doc.children.length) {
      this.pushHistory();
      this.doc = A.createMath([]);
      this.cursor = { steps: [], offset: 0 };
      this._commit();
    }
  }

  _handlePaste(e) {
    if (!e.clipboardData) return;
    e.preventDefault();
    const json = e.clipboardData.getData('application/x-equation-editor+json');
    const html = e.clipboardData.getData('text/html');
    const text = e.clipboardData.getData('text/plain');
    this.smartPaste({ json, html, text });
  }

  smartPaste({ json, html, text }) {
    if (this.readOnly) return null;
    try {
      if (json) {
        const parsed = JSON.parse(json);
        this.insertNodes(parsed.children || parsed, {});
        return { format: 'json' };
      }
      if (html && /<math[\s>]/i.test(html)) {
        const m = html.match(/<math[\s\S]*<\/math>/i);
        if (m) {
          const doc = parseMathML(m[0]);
          this.insertNodes(doc.children);
          return { format: 'mathml' };
        }
      }
      const raw = (text || '').trim();
      if (!raw) return null;
      // A translation copied with "Include the equation data" carries the equation itself.
      const embedded = extractEquationData(raw);
      if (embedded?.ast) {
        const doc = A.normalizeMath(embedded.ast);
        if (doc.children?.length) { this.insertNodes(doc.children); return { format: 'equation-data' }; }
      }
      if (/^[\s\S]*\\(frac|sqrt|sum|int|alpha|beta|begin|ce|left|right|mathbb|mathbf|vec|vec|text)\b/.test(raw) || /[\\^_{}]/.test(raw)) {
        const parsed = parseLatex(raw);
        this.insertNodes(parsed.doc.children);
        return { format: 'latex' };
      }
      if (/<math[\s>]/i.test(raw)) {
        const doc = parseMathML(raw.trim());
        this.insertNodes(doc.children);
        return { format: 'mathml' };
      }
      if (/->|<=>|⇌/.test(raw) && /[A-Z][a-z]?\d|\(/.test(raw)) {
        const eq = parseChemEquation(raw);
        this.insertNodes(eq.children);
        return { format: 'chem' };
      }
      this.insertText(raw);
      return { format: 'text' };
    } catch (err) {
      this.warnings = [`Paste failed: ${err.message}`];
      this.render();
      return { format: 'error', error: err.message };
    }
  }

  /** Replace the whole document with parsed LaTeX while preserving history. */
  setFromLatex(src) {
    const parsed = parseLatex(src);
    this.warnings = parsed.warnings;
    this.setDoc(parsed.doc);
    return parsed.warnings;
  }

  insertEquationEntry(entry) {
    if (entry.latex) {
      const parsed = parseLatex(entry.latex);
      this.insertNodes(parsed.doc.children);
    }
  }

  async exportPng(scale = 2, background = '#ffffff', opts = {}) {
    const svg = renderLayoutSvg(this.layout, { pxPerEm: this.fontSize, padding: 0.35, editing: false, color: this.opts.color || '#111827' });
    return svgToPng(svg, { scale, background, transparent: !!opts.transparent });
  }

  focus() { this.mount.focus({ preventScroll: true }); }
  blur() { this.mount.blur(); }
  getStats() { return { nodes: A.countNodes(this.doc), renderMs: this._lastLayoutMs, cursor: this.cursor }; }
}

export default { WysiwygEditor };
