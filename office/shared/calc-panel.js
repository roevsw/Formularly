// Shared controller for the "Calculate" card in the Word and PowerPoint task panes.
//
// The panel owns the input box, action and angle selectors, result typesetting,
// step list and result actions. Host-specific behaviour (reading the document
// selection, inserting a result) is supplied by the task pane as callbacks, so both
// add-ins share one implementation and the controller can be exercised in Node with
// a small DOM stand-in.
import { parseLatex } from '../../app/js/core/latex.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { calculateSelection, parsePreviewInput, classifyInput, plainToLatex } from './selection-calc.js';

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export function esc(value) { return String(value ?? '').replace(/[&<>"']/g, ch => ESC[ch]); }

// SymPy-style plain step sources (x*cos(x) + sin(x)) are converted to LaTeX;
// strings that already contain LaTeX commands or scripts are left untouched.
export function mathSourceForTypeset(source) {
  const src = String(source ?? '').trim();
  if (!src) return src;
  if (/[\\^_{}]/.test(src)) return src;
  if (/[*×÷]|\b(?:sin|cos|tan|sec|csc|cot|ln|log|log10|sqrt|exp|abs)\s*\(/.test(src)) return plainToLatex(src);
  return src;
}

/** Typeset a LaTeX string to a standalone SVG string. Never throws. */
export function renderLatexSvg(latex, { display = true, dark = false, fontSize = 22 } = {}) {
  const src = mathSourceForTypeset(latex);
  if (!src) return { ok: false, svg: '', error: 'There is nothing to typeset.' };
  try {
    const parsed = parseLatex(src, { style: display ? 'display' : 'inline' });
    if (!parsed.doc || !Array.isArray(parsed.doc.children) || parsed.doc.children.length === 0) {
      return { ok: false, svg: '', error: 'The expression is empty after parsing.', warnings: parsed.warnings || [] };
    }
    const { svg } = renderMathSvg(parsed.doc, {
      fontSize,
      editing: false,
      padding: 0.2,
      color: dark ? '#f1f5f9' : '#111827',
    });
    return { ok: true, svg, warnings: parsed.warnings || [] };
  } catch (e) {
    return { ok: false, svg: '', error: String(e?.message || e) };
  }
}

export function errorTitle(code) {
  switch (code) {
    case 'server_unavailable': return 'Formularly service unavailable';
    case 'timeout': return 'Service timed out';
    case 'parse_error': return 'Could not parse the input';
    case 'chemistry_error': return 'Could not balance the reaction';
    case 'balance_unverified': return 'Balance check failed';
    case 'not_chemistry': return 'Not a chemical reaction';
    case 'unknown_tool': return 'Not available in this service build';
    case 'unsupported': return 'Cannot calculate this locally';
    case 'empty_input': return 'Nothing to calculate';
    case 'no_result': return 'No result returned';
    case 'http_error': return 'Service request failed';
    case 'bad_response': return 'Unreadable service response';
    case 'selection_error': return 'Could not read the selection';
    case 'insert_error': return 'Could not insert the result';
    default: return 'Calculation failed';
  }
}

async function defaultCopyText(doc, text) {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through to the textarea path */ }
  try {
    if (doc && typeof doc.createElement === 'function' && doc.body && typeof doc.execCommand === 'function') {
      const ta = doc.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      doc.body.appendChild(ta);
      if (typeof ta.select === 'function') ta.select();
      const ok = doc.execCommand('copy');
      if (typeof ta.remove === 'function') ta.remove();
      return !!ok;
    }
  } catch { /* ignore */ }
  return false;
}

export function createSelectionCalcPanel(options = {}) {
  const host = options.host === 'powerpoint' ? 'powerpoint' : 'word';
  const doc = options.doc || (typeof document !== 'undefined' ? document : null);
  const isOffice = options.isOffice || (() => false);
  const readSelection = options.readSelection || null;
  const insertResult = options.insertResult || null;
  const copyText = options.copyText || ((text) => defaultCopyText(doc, text));
  const renderMath = options.renderMath || renderLatexSvg;
  const isDark = options.isDark || (() => {
    try { return !!(typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches); }
    catch { return false; }
  });
  const onStatus = options.onStatus || null;
  const onUseInEquation = options.onUseInEquation || null;
  const fetchImpl = options.fetchImpl || null;
  const baseUrl = options.baseUrl || '';
  const timeoutMs = options.timeoutMs ?? 25000;
  const precision = options.precision ?? 12;

  const byId = (id) => (doc && typeof doc.getElementById === 'function' ? doc.getElementById(id) : null);
  const el = {
    action: byId('calc-action'),
    angle: byId('calc-angle'),
    input: byId('calc-input'),
    inputPreview: byId('calc-input-preview'),
    btnSelection: byId('btn-calc-selection'),
    btnRun: byId('btn-calc-run'),
    result: byId('calc-result'),
    msg: byId('calc-msg'),
    btnInsert: byId('btn-calc-insert'),
    btnReplace: byId('btn-calc-replace'),
    btnCopy: byId('btn-calc-copy'),
    btnCopyPlain: byId('btn-calc-copy-plain'),
    btnUse: byId('btn-calc-use'),
  };

  const state = {
    busy: false,
    payload: null,
    result: null,
    lastInput: '',
    lastMessage: '',
    listeners: [],
    inputTimer: null,
  };

  function setMsg(text, cls = '') {
    state.lastMessage = String(text ?? '');
    if (el.msg) {
      el.msg.textContent = state.lastMessage;
      el.msg.className = 'msg ' + cls;
    }
  }

  function reportStatus(text, cls = '') {
    if (typeof onStatus === 'function') {
      try { onStatus(text, cls); } catch { /* host status is best-effort */ }
    }
  }

  function hasResult() {
    return !!(state.result && state.result.ok && state.result.result);
  }

  function syncButtons() {
    const ready = hasResult();
    const busy = state.busy;
    if (el.btnSelection) el.btnSelection.disabled = busy;
    if (el.btnRun) el.btnRun.disabled = busy;
    if (el.btnInsert) el.btnInsert.disabled = busy || !ready;
    if (el.btnReplace) el.btnReplace.disabled = busy || !ready;
    if (el.btnCopy) el.btnCopy.disabled = busy || !ready;
    if (el.btnCopyPlain) el.btnCopyPlain.disabled = busy || !ready;
    if (el.btnUse) el.btnUse.disabled = busy || !ready;
  }

  function renderInputPreview() {
    if (!el.inputPreview) return null;
    const raw = el.input ? String(el.input.value || '') : '';
    if (!raw.trim()) {
      el.inputPreview.innerHTML = '<span class="calc-placeholder">Typeset preview appears here.</span>';
      return null;
    }
    const parsed = parsePreviewInput(raw);
    if (!parsed.ok) {
      el.inputPreview.innerHTML = `<span class="calc-preview-error">${esc(parsed.error?.message || 'Could not typeset the input.')}</span>`;
      return parsed;
    }
    const rendered = renderMath(parsed.latex, { display: true, dark: isDark() });
    if (!rendered || !rendered.ok) {
      el.inputPreview.innerHTML = `<span class="calc-preview-error">${esc(rendered?.error || 'Could not typeset the input.')}</span>`;
    } else {
      el.inputPreview.innerHTML = rendered.svg;
    }
    if (parsed.warnings && parsed.warnings.length) {
      setMsg('LaTeX warning: ' + parsed.warnings[0], 'warn');
    }
    return parsed;
  }

  function renderError(error) {
    if (!el.result) return;
    const e = error || {};
    const title = errorTitle(e.code);
    const detail = e.detail ? `<div class="calc-error-detail">${esc(typeof e.detail === 'string' ? e.detail : JSON.stringify(e.detail))}</div>` : '';
    el.result.innerHTML = `<div class="calc-error" role="alert"><div class="calc-error-title">${esc(title)}</div><div class="calc-error-body">${esc(e.message || 'The calculation failed.')}</div>${detail}</div>`;
  }

  function renderResult(res) {
    if (!el.result) return;
    if (!res || !res.ok) {
      renderError(res?.error || { code: 'compute_error', message: 'The calculation failed.' });
      return;
    }
    const dark = isDark();
    const r = res.result || {};
    const parts = [];
    const badges = [];
    if (res.source === 'local') badges.push('<span class="calc-badge">Calculated locally</span>');
    else if (res.source === 'service') badges.push('<span class="calc-badge">Formularly service</span>');
    if (r.verified === true) badges.push('<span class="calc-badge ok">Verified</span>');
    else if (r.verified === false) badges.push('<span class="calc-badge warn">Not verified</span>');

    const main = renderMath(r.latex, { display: true, dark });
    if (!main || !main.ok) {
      parts.push(`<div class="calc-error" role="alert"><div class="calc-error-title">Could not typeset the result</div><div class="calc-error-body">${esc(main?.error || 'The result is not valid LaTeX.')}</div><div class="calc-error-detail">${esc(String(r.latex || ''))}</div></div>`);
    } else {
      parts.push(`<div class="calc-result-head"><span class="calc-result-label">Result</span>${badges.join('')}</div>`);
      parts.push(`<div class="calc-result-math" data-latex="${esc(r.latex)}">${main.svg}</div>`);
      if (res.mode === 'evaluate') {
        if (r.exact && r.decimal && r.exact !== r.decimal) {
          parts.push(`<div class="calc-result-decimal">= ${esc(r.decimal)}</div>`);
        } else if (!r.exact && r.decimal) {
          parts.push(`<div class="calc-result-decimal">\u2248 ${esc(r.decimal)}</div>`);
        }
      }
      if (r.summary && res.mode !== 'evaluate') {
        parts.push(`<div class="calc-result-summary">${esc(r.summary)}</div>`);
      }
    }

    const steps = Array.isArray(r.steps) ? r.steps : [];
    if (steps.length) {
      const items = [];
      steps.forEach((step, index) => {
        const rule = step.rule || `Step ${index + 1}`;
        let body = '';
        if (step.detail) body += `<div class="calc-step-detail">${esc(step.detail)}</div>`;
        if (step.latex) {
          const math = renderMath(step.latex, { display: false, dark });
          if (math && math.ok) body += `<div class="calc-step-math" data-latex="${esc(step.latex)}">${math.svg}</div>`;
          else body += `<div class="calc-step-warning">Step could not be typeset: ${esc(math?.error || 'invalid LaTeX')}</div>`;
        }
        items.push(`<li class="calc-step"><div class="calc-step-rule">${esc(rule)}</div>${body}</li>`);
      });
      parts.push(`<div class="calc-steps-block"><div class="calc-result-label">Steps</div><ol class="calc-steps">${items.join('')}</ol></div>`);
    }
    el.result.innerHTML = parts.join('');
  }

  async function runCalculation(raw, meta = {}) {
    if (state.busy) return null;
    state.busy = true;
    syncButtons();
    const mode = el.action ? el.action.value : 'auto';
    const angle = el.angle ? el.angle.value : 'deg';
    setMsg(meta.fromSelection ? 'Reading the selection\u2026' : 'Calculating\u2026', '');
    try {
      const res = await calculateSelection(raw, { mode, angle, fetchImpl, baseUrl, timeoutMs, precision });
      state.result = res;
      state.payload = meta.payload || { found: true, source: 'textbox', text: raw };
      state.lastInput = raw;
      if (meta.fillInput && el.input) el.input.value = raw;
      renderResult(res);
      if (res.ok) {
        const base = res.source === 'local' ? 'Calculated locally.' : 'Calculated by the Formularly service.';
        const msg = meta.notice ? `${meta.notice} ${base}` : base;
        setMsg(msg, 'ok');
        reportStatus(msg, 'ok');
      } else {
        const base = `${errorTitle(res.error?.code)}: ${res.error?.message || ''}`;
        const msg = meta.notice ? `${meta.notice} ${base}` : base;
        setMsg(msg, 'error');
        reportStatus(msg, 'error');
      }
      return res;
    } catch (e) {
      const res = {
        ok: false,
        mode,
        input: null,
        source: null,
        result: null,
        error: { code: 'internal_error', message: String(e?.message || e) },
      };
      state.result = res;
      renderResult(res);
      const msg = `Calculation failed: ${res.error.message}`;
      setMsg(msg, 'error');
      reportStatus(msg, 'error');
      return res;
    } finally {
      state.busy = false;
      syncButtons();
    }
  }

  async function runSelection() {
    if (state.busy) return null;
    if (!isOffice()) {
      const typed = el.input ? String(el.input.value || '').trim() : '';
      if (!typed) {
        const msg = 'Preview mode \u2014 nothing is selected in a document. Paste or type an equation above, or open this pane inside Word or PowerPoint.';
        setMsg(msg, 'error');
        reportStatus(msg, 'error');
        if (el.input && typeof el.input.focus === 'function') el.input.focus();
        return null;
      }
      return runCalculation(typed, {
        fromSelection: false,
        payload: { found: true, source: 'textbox', text: typed },
        notice: 'Preview mode \u2014 calculated the input box (open this pane inside Word or PowerPoint to read the document selection).',
      });
    }
    if (typeof readSelection !== 'function') {
      setMsg('This task pane cannot read the document selection.', 'error');
      return null;
    }
    setMsg('Reading the selection\u2026', '');
    let payload;
    try {
      payload = await readSelection();
    } catch (e) {
      const msg = `Could not read the selection: ${e?.message || e}`;
      state.result = { ok: false, mode: el.action ? el.action.value : 'auto', input: null, source: null, result: null, error: { code: 'selection_error', message: String(e?.message || e) } };
      renderResult(state.result);
      setMsg(msg, 'error');
      reportStatus(msg, 'error');
      return null;
    }
    if (!payload || !payload.found) {
      const msg = (payload && payload.reason) || 'No equation, reaction or text is selected. Select something in the document or type it in the box above.';
      state.result = null;
      renderResult({ ok: false, error: { code: 'selection_error', message: msg } });
      if (el.result && !el.result.innerHTML) renderError({ code: 'selection_error', message: msg });
      setMsg(msg, 'error');
      reportStatus(msg, 'error');
      syncButtons();
      return null;
    }
    const raw = payload.latex || payload.text || '';
    if (el.input) el.input.value = raw;
    renderInputPreview();
    return runCalculation(raw, { fromSelection: true, payload });
  }

  async function runTyped() {
    if (state.busy) return null;
    const raw = el.input ? String(el.input.value || '').trim() : '';
    if (!raw) {
      const msg = 'Type an equation, expression or reaction to calculate.';
      setMsg(msg, 'error');
      reportStatus(msg, 'error');
      if (el.input && typeof el.input.focus === 'function') el.input.focus();
      return null;
    }
    return runCalculation(raw, { fromSelection: false, payload: { found: true, source: 'textbox', text: raw } });
  }

  async function insert(placement = 'after') {
    const res = state.result;
    if (!res || !res.ok || !res.result) {
      setMsg('Calculate a result first.', 'error');
      return null;
    }
    if (!isOffice()) {
      const msg = host === 'powerpoint'
        ? 'Preview mode \u2014 open this task pane inside PowerPoint to insert the result as an equation slide. Copy LaTeX or use the equation box meanwhile.'
        : 'Preview mode \u2014 open this task pane inside Word to insert the result into the document. Copy LaTeX or use the equation box meanwhile.';
      setMsg(msg, 'error');
      reportStatus(msg, 'error');
      return null;
    }
    if (typeof insertResult !== 'function') {
      setMsg('This task pane cannot write to the document.', 'error');
      return null;
    }
    if (state.busy) return null;
    state.busy = true;
    syncButtons();
    try {
      setMsg(placement === 'replace' ? 'Replacing the selection\u2026' : 'Inserting the result\u2026', '');
      const out = await insertResult({
        ast: res.result.ast || null,
        latex: res.result.latex,
        display: true,
        placement,
        origin: 'calculator',
        result: res,
      });
      const msg = host === 'powerpoint'
        ? 'Inserted the result as a new slide containing a native PowerPoint equation.'
        : (placement === 'replace'
          ? 'Replaced the selection with the result as a native Word equation.'
          : 'Inserted the result after the selection as a native Word equation.');
      setMsg(msg, 'ok');
      reportStatus(msg, 'ok');
      return out;
    } catch (e) {
      const msg = `Insert failed: ${e?.message || e}`;
      setMsg(msg, 'error');
      reportStatus(msg, 'error');
      return null;
    } finally {
      state.busy = false;
      syncButtons();
    }
  }

  async function copy(kind) {
    const res = state.result;
    if (!res || !res.ok || !res.result) {
      setMsg('There is no result to copy.', 'error');
      return false;
    }
    const text = kind === 'latex'
      ? String(res.result.latex || '')
      : String(res.result.plain || res.result.summary || res.result.latex || '');
    if (!text) {
      setMsg('The result has no text form to copy.', 'error');
      return false;
    }
    const ok = await copyText(text);
    const msg = ok ? (kind === 'latex' ? 'Copied the LaTeX source.' : 'Copied the result.') : 'The clipboard is not available in this window.';
    setMsg(msg, ok ? 'ok' : 'error');
    reportStatus(msg, ok ? 'ok' : 'error');
    return ok;
  }

  function useInEquation() {
    const res = state.result;
    if (!res || !res.ok || !res.result) {
      setMsg('Calculate a result first.', 'error');
      return false;
    }
    if (typeof onUseInEquation === 'function') {
      onUseInEquation(res.result.latex, res);
      setMsg('Moved the result into the equation box.', 'ok');
      return true;
    }
    return false;
  }

  function listen(target, type, fn) {
    if (!target || typeof target.addEventListener !== 'function') return;
    target.addEventListener(type, fn);
    state.listeners.push([target, type, fn]);
  }

  function onInputChanged() {
    if (state.inputTimer) clearTimeout(state.inputTimer);
    state.inputTimer = setTimeout(() => {
      state.inputTimer = null;
      renderInputPreview();
      const input = el.input ? classifyInput(el.input.value) : null;
      if (input && input.kind === 'chemistry' && !input.hasArrow) {
        setMsg('This looks like a formula. Choose "Auto detect" to calculate its molar mass.', 'info');
      }
    }, 180);
  }

  listen(el.input, 'input', onInputChanged);
  listen(el.input, 'keydown', (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      runTyped();
    }
  });
  listen(el.action, 'change', () => renderInputPreview());
  listen(el.angle, 'change', () => renderInputPreview());
  listen(el.btnSelection, 'click', () => { runSelection(); });
  listen(el.btnRun, 'click', () => { runTyped(); });
  listen(el.btnInsert, 'click', () => { insert(host === 'powerpoint' ? 'slide' : 'after'); });
  listen(el.btnReplace, 'click', () => { insert('replace'); });
  listen(el.btnCopy, 'click', () => { copy('latex'); });
  listen(el.btnCopyPlain, 'click', () => { copy('plain'); });
  listen(el.btnUse, 'click', () => { useInEquation(); });
  listen(doc, 'keydown', (ev) => {
    if (ev.ctrlKey && ev.altKey && String(ev.key || '').toLowerCase() === 'c') {
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      runSelection();
    }
  });

  if (el.inputPreview) renderInputPreview();
  syncButtons();

  return {
    host,
    runSelection,
    runTyped,
    insert,
    copyLatex: () => copy('latex'),
    copyResult: () => copy('plain'),
    useInEquation,
    renderInputPreview,
    setInput(value) {
      if (el.input) el.input.value = String(value ?? '');
      renderInputPreview();
    },
    getState() {
      return {
        busy: state.busy,
        payload: state.payload,
        result: state.result,
        lastInput: state.lastInput,
        lastMessage: state.lastMessage,
      };
    },
    destroy() {
      for (const [target, type, fn] of state.listeners) {
        if (target && typeof target.removeEventListener === 'function') target.removeEventListener(type, fn);
      }
      state.listeners = [];
      if (state.inputTimer) clearTimeout(state.inputTimer);
    },
  };
}
