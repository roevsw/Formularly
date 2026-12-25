/**
 * Solve & Steps panel controller.
 *
 * Replaces the inline ``initSolvePanel`` / ``callTool`` / ``runSolve`` /
 * ``normalizeSolveResult`` / ``renderSolveResult`` block in ``app.js``. It
 * calls ``/api/tools/call``, classifies transport, HTTP and tool errors
 * separately (see ``core/solve-errors.js``), renders answers and steps through
 * the editor's typesetting pipeline (see ``core/solve-steps.js``) and wires
 * the insert, retry and copy actions.
 *
 * Usage from ``app.js``:
 *
 *   import { initSolvePanel, callTool } from './ui/solve-panel.js';
 *   ...
 *   initSolvePanel({ state, toast });
 *
 * ``callTool(name, args)`` keeps the old signature and throws a
 * ``SolveServiceError`` whose ``message`` is the real service error.
 */
import { parseLatex } from '../core/latex.js';
import {
  SolveServiceError,
  classifyHttpError,
  classifySolveError,
  classifyToolFailure,
  classifyTransportError,
  renderSolveErrorHtml,
} from '../core/solve-errors.js';
import {
  normalizeSolveResult,
  renderSolveResultHtml,
} from '../core/solve-steps.js';
import { buildPresentationDeck } from '../core/presentation.js';
import { openPresentation } from './presentation-mode.js';

const DEFAULT_TIMEOUT_MS = 45000;
const SERVER_OFFLINE_TEXT = 'Static mode · local features';
const ENGINE_OFFLINE_TEXT = 'Engine ready · offline';

function defaultQuery(sel) {
  return typeof document !== 'undefined' ? document.querySelector(sel) : null;
}

function defaultToast() { /* no-op when no toast is supplied */ }

/** Build the tool arguments from the form fields (same mapping as before). */
export function buildSolveArgs(input, action, variable = 'x', extra = '') {
  const text = String(input ?? '');
  const isSystem = /[;\n]/.test(text) || /\\begin\{cases\}/.test(text);
  const args = { latex: input, expression: input };
  // A system has several unknowns; sending a single-variable hint hides them.
  if (!isSystem && variable) args.variable = variable;
  if (action === 'matrix_operations') {
    args.operation = extra || 'determinant';
    const m = String(input).match(/\\begin\{(?:p|b|v|V)?matrix\}([\s\S]*?)\\end\{(?:p|b|v|V)?matrix\}/);
    args.matrix = m ? m[0] : input;
  } else if (action === 'convert_units') {
    args.query = input || extra;
    args.expression = input;
  } else if (action === 'integrate') {
    const bounds = String(input).match(/\\int_\{([^{}]+)\}\^\{([^{}]+)\}/);
    if (bounds) { args.lower = bounds[1]; args.upper = bounds[2]; }
  }
  return args;
}

/**
 * POST to /api/tools/call and return the tool result.
 * Throws SolveServiceError with the real error kind, code and message.
 */
export async function callTool(name, args = {}, opts = {}) {
  const fetchImpl = opts.fetchImpl || (typeof fetch === 'function' ? fetch : null);
  if (!fetchImpl) {
    throw new SolveServiceError({
      kind: 'offline', code: 'no_fetch', message: 'This environment cannot make HTTP requests to the compute service.',
      hint: 'Open Formularly in a browser served by "formularly serve".', tool: name,
    });
  }
  const timeoutMs = Number.isFinite(opts.timeoutMs) ? opts.timeoutMs : DEFAULT_TIMEOUT_MS;
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  let timer = null;
  if (controller) timer = setTimeout(() => controller.abort(), timeoutMs);
  let res;
  try {
    res = await fetchImpl('/api/tools/call', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ name, arguments: args && typeof args === 'object' ? args : {} }),
      signal: controller ? controller.signal : undefined,
    });
  } catch (err) {
    if (timer) clearTimeout(timer);
    throw classifyTransportError(err, { tool: name, timeoutMs });
  }
  if (timer) clearTimeout(timer);

  const headerOf = key => (res && res.headers && typeof res.headers.get === 'function' ? res.headers.get(key) || '' : '');
  const contentType = headerOf('content-type');
  let text = '';
  try { text = typeof res.text === 'function' ? await res.text() : await res.json().then(v => JSON.stringify(v)); }
  catch { text = ''; }
  let data = null;
  if (text) {
    try { data = JSON.parse(text); } catch { data = null; }
  }

  if (!res || res.ok === false || (typeof res.status === 'number' && (res.status < 200 || res.status >= 300))) {
    const status = res && typeof res.status === 'number' ? res.status : 0;
    const statusText = res && res.statusText ? res.statusText : '';
    if (data && typeof data === 'object' && (data.error || data.ok === false || data.result?.error)) {
      throw classifyToolFailure({ ...data, ok: false }, { tool: name, status, httpStatus: status });
    }
    throw classifyHttpError(status, null, { tool: name, statusText, contentType });
  }
  if (!data || typeof data !== 'object') {
    throw classifyTransportError(new Error('The compute service returned a non-JSON response.'), { tool: name, contentType, status: res.status });
  }
  if (data.ok === false || (data.ok === undefined && data.error)) {
    throw classifyToolFailure(data, { tool: name, status: res.status });
  }
  return data.result !== undefined ? data.result : data;
}

/**
 * Run one solve request: try the namespaced tool name first and fall back to
 * the bare name only when the service reports ``unknown_tool`` (older
 * services do not accept the ``math:`` prefix). Other errors are not retried,
 * so a parse error is reported once, verbatim.
 */
export async function performSolve({ input, action, variable = 'x', extra = '', fetchImpl, timeoutMs } = {}) {
  const args = buildSolveArgs(input, action, variable, extra);
  const opts = { fetchImpl, timeoutMs };
  try {
    const raw = await callTool(`math:${action}`, args, opts);
    return { raw, args, action };
  } catch (err) {
    if (err instanceof SolveServiceError && err.code === 'unknown_tool' && action) {
      const raw = await callTool(action, args, opts);
      return { raw, args, action };
    }
    throw err;
  }
}

async function copyToClipboard(text) {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through to execCommand */ }
  if (typeof document === 'undefined') return false;
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch { /* */ }
  ta.remove();
  return ok;
}

/**
 * Wire the Solve & Steps panel.
 *
 * @param {object} deps
 * @param {object} [deps.state]   application state (``state.editor``, ``state.lastSolveResult``, ``state.serverOnline``)
 * @param {Function} [deps.toast] notification helper ``(message, type, ms) => void``
 * @param {Function} [deps.fetchImpl] injectable fetch (tests)
 * @param {Function} [deps.onServiceStatus] called with ``(online, errorInfo)`` when the service state changes
 * @param {number} [deps.timeoutMs] request timeout in milliseconds
 */
export function initSolvePanel(deps = {}) {
  const $ = deps.$ || defaultQuery;
  const $$ = deps.$$ || (sel => typeof document !== 'undefined' ? [...document.querySelectorAll(sel)] : []);
  const toast = deps.toast || defaultToast;
  const state = deps.state || {};
  const getEditor = deps.getEditor || (() => state.editor);

  const runBtn = $('#solve-run');
  const inputEl = $('#solve-input');
  const actionSel = $('#solve-action');
  const variableEl = $('#solve-variable');
  const extraEl = $('#solve-extra');
  const extraWrap = $('#solve-extra-wrap');
  const out = $('#solve-result');
  const insertBtn = $('#solve-insert-result');
  const presentBtn = $('#solve-present');
  if (!runBtn || !out) return null;

  const setServiceStatus = (online, info) => {
    state.serverOnline = !!online;
    try { deps.onServiceStatus?.(!!online, info || null); } catch { /* listener errors must not break solving */ }
    if (typeof document === 'undefined') return;
    const sbServer = document.querySelector('#sb-server');
    const sbEngine = document.querySelector('#sb-engine');
    if (online) {
      // Keep the version string when the boot health check already filled it in.
      if (sbServer && !/Local compute service/.test(sbServer.textContent || '')) sbServer.textContent = 'Local compute service · online';
      if (sbEngine && !/CAS online/.test(sbEngine.textContent || '')) sbEngine.textContent = 'Engine ready · CAS online';
    } else {
      if (sbServer) sbServer.textContent = SERVER_OFFLINE_TEXT;
      if (sbEngine) sbEngine.textContent = ENGINE_OFFLINE_TEXT;
    }
  };

  const showError = (errorOrInfo) => {
    const info = classifySolveError(errorOrInfo);
    state.lastSolveResult = null;
    out.dataset.solveState = 'error';
    out.dataset.errorKind = info.kind;
    out.dataset.errorCode = info.code || '';
    out.innerHTML = renderSolveErrorHtml(info);
    if (insertBtn) insertBtn.disabled = true;
    if (presentBtn) presentBtn.disabled = true;
    if (info.kind === 'offline' || info.kind === 'timeout') setServiceStatus(false, info);
    return info;
  };

  const readForm = () => {
    const ed = getEditor();
    const input = (inputEl?.value || '').trim() || (ed && typeof ed.getLatex === 'function' ? ed.getLatex().trim() : '');
    return {
      input,
      action: actionSel?.value || 'solve_equation',
      variable: (variableEl?.value || '').trim() || 'x',
      extra: (extraEl?.value || '').trim(),
    };
  };

  const runSolve = async () => {
    const form = readForm();
    if (!form.input) {
      showError({
        kind: 'input', code: 'empty_input', title: 'Enter an equation or expression',
        message: 'Type an equation such as "x^2 - 5x + 6 = 0" or load one from the editor with "Use editor equation".',
        hint: '',
      });
      return;
    }
    out.dataset.solveState = 'loading';
    delete out.dataset.errorKind;
    delete out.dataset.errorCode;
    out.innerHTML = `<p class="muted solve-loading" role="status">Computing ${String(form.action).replace(/_/g, ' ')}…</p>`;
    if (insertBtn) insertBtn.disabled = true;
    const wasDisabled = runBtn.disabled;
    runBtn.disabled = true;
    runBtn.setAttribute('aria-busy', 'true');
    try {
      const { raw } = await performSolve({ ...form, fetchImpl: deps.fetchImpl, timeoutMs: deps.timeoutMs });
      const normalized = normalizeSolveResult(raw, form.action);
      state.lastSolveResult = normalized;
      if (raw && raw.ok === false) {
        showError(classifyToolFailure(raw, { tool: form.action }));
        return;
      }
      out.dataset.solveState = 'ok';
      out.innerHTML = renderSolveResultHtml(normalized);
      if (insertBtn) insertBtn.disabled = !normalized.latex;
      if (presentBtn) presentBtn.disabled = !buildPresentationDeck(normalized, { problem: form.input }).slides.length;
      setServiceStatus(true, null);
    } catch (err) {
      showError(err);
    } finally {
      runBtn.disabled = wasDisabled;
      runBtn.removeAttribute('aria-busy');
    }
  };

  actionSel?.addEventListener('change', () => {
    if (extraWrap) extraWrap.hidden = !['matrix_operations', 'convert_units'].includes(actionSel.value);
  });

  runBtn.addEventListener('click', runSolve);

  $('#solve-use-current')?.addEventListener('click', () => {
    const ed = getEditor();
    const latex = ed && typeof ed.getLatex === 'function' ? ed.getLatex() : '';
    if (!inputEl) return;
    inputEl.value = latex;
    const act = actionSel?.value || 'solve_equation';
    if (['solve_equation', 'check_equation', 'suggest_next_step', 'factor_expression'].includes(act) && /^[^=]+=[^=]+$/.test(latex)) {
      /* keep the equation as written */
    } else if (act === 'solve_equation' && !latex.includes('=')) {
      inputEl.value = `${latex} = 0`;
    }
    toast('Loaded current equation', 'info', 1300);
    inputEl.focus?.();
  });

  insertBtn?.addEventListener('click', () => {
    const res = state.lastSolveResult;
    if (!res) return;
    const tex = res.latex || res.solutionsLatex?.[0] || res.differenceLatex || '';
    if (!tex) { toast('No typeset result to insert', 'info'); return; }
    const ed = getEditor();
    if (!ed) { toast('Editor is not ready', 'error'); return; }
    try {
      const parsed = parseLatex(tex);
      ed.insertNodes(parsed.doc.children);
      ed.focus?.();
      toast('Result inserted', 'success');
    } catch (err) {
      toast(`Could not insert result: ${err && err.message ? err.message : 'invalid LaTeX'}`, 'error', 3200);
    }
  });

  // Delegated actions inside the result area (retry, edit, copy).
  out.addEventListener('click', async ev => {
    const target = ev.target && ev.target.closest ? ev.target.closest('[data-solve-retry], [data-solve-focus-input], [data-copy-latex]') : null;
    if (!target) return;
    if (target.hasAttribute('data-solve-retry')) { runSolve(); return; }
    if (target.hasAttribute('data-solve-focus-input')) {
      inputEl?.focus();
      inputEl?.select?.();
      return;
    }
    if (target.hasAttribute('data-copy-latex')) {
      const ok = await copyToClipboard(target.getAttribute('data-copy-latex') || '');
      toast(ok ? 'LaTeX copied' : 'Copy failed — select the source manually', ok ? 'success' : 'error', 1600);
    }
  });

  inputEl?.addEventListener('keydown', ev => {
    if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); runSolve(); }
  });
  variableEl?.addEventListener('keydown', ev => {
    if (ev.key === 'Enter') { ev.preventDefault(); runSolve(); }
  });

  const present = () => {
    const res = state.lastSolveResult;
    if (!res) {
      toast('Run a solve first to present its steps', 'info', 2000);
      return null;
    }
    const handle = openPresentation(res, {
      problem: (inputEl?.value || '').trim(),
      reducedMotion: !!(state.uiPrefs && state.uiPrefs.reduceMotion),
    });
    if (!handle) toast('Nothing to present yet — solve an equation with steps first', 'info', 2200);
    return handle;
  };
  presentBtn?.addEventListener('click', present);

  return { runSolve, readForm, present };
}

export default { initSolvePanel, callTool, performSolve, buildSolveArgs };
