/**
 * Error classification for calls to the local compute service.
 *
 * The solve panel posts to ``/api/tools/call``. Three different failures can
 * come back and they need different words in the interface:
 *
 *   • the service is not running, or the page is served statically without
 *     the API (fetch rejects, HTML is returned, HTTP 404/405/501/502/503/504);
 *   • the service ran and rejected the input (``ok: false`` with a
 *     ``parse_error`` / ``invalid_arguments`` / ``solve_error`` code);
 *   • the computation failed or timed out (``timeout``, ``dependency_missing``,
 *     ``internal_error``).
 *
 * ``classifySolveError`` turns any thrown value or payload into one plain
 * object with a title, the real message from the service, a hint and a
 * retryable flag. Nothing here touches the DOM, so it runs in Node tests too.
 */

export const SERVER_COMMAND = 'formularly serve';

const TITLES = {
  offline: 'Compute service unavailable',
  parse: 'Could not parse the input',
  timeout: 'Computation timed out',
  dependency: 'SymPy is not installed',
  input: 'Invalid input',
  tool: 'Unknown operation',
  compute: 'Computation failed',
  http: 'Compute service error',
  unknown: 'Something went wrong',
};

const HINTS = {
  offline: `Start the local service with "${SERVER_COMMAND}" and run the calculation again. The editor itself keeps working offline.`,
  parse: 'Check the equation or expression and try again — for example "x^2 - 5x + 6 = 0", "\\frac{1}{2}" or "sin(x) = 1/2".',
  timeout: 'Try a smaller or simpler problem. Symbolic work on very large expressions can exceed the service time limit.',
  dependency: 'This operation needs an optional component that is not available in this installation.',
  input: 'Fill in every required field and run the calculation again.',
  tool: 'This operation is not available in the running compute service. Update the service or pick another operation.',
  compute: '',
  http: '',
  unknown: '',
};

const PARSE_CODE_HINTS = new Set(['parse_error', 'syntax_error', 'latex_parse_error', 'unexpected_token', 'unexpected_character', 'unbalanced_parenthesis']);

function cleanMessage(value) {
  if (value == null) return '';
  if (typeof value === 'string') return value.trim();
  if (value instanceof Error) return String(value.message || value.name || '').trim();
  if (typeof value === 'object') {
    if (typeof value.message === 'string') return value.message.trim();
    if (typeof value.error === 'string') return value.error.trim();
    if (value.error && typeof value.error === 'object') return cleanMessage(value.error);
  }
  return String(value).trim();
}

function codeFromPayload(payload) {
  if (!payload || typeof payload !== 'object') return '';
  const result = payload.result && typeof payload.result === 'object' ? payload.result : {};
  const nested = result.error && typeof result.error === 'object' ? result.error : {};
  return String(
    payload.error_code || payload.code || nested.code || result.error_code ||
    (typeof payload.error === 'object' && payload.error ? payload.error.code : '') || ''
  ).trim();
}

function messageFromPayload(payload) {
  if (!payload || typeof payload !== 'object') return '';
  const result = payload.result && typeof payload.result === 'object' ? payload.result : {};
  const nested = result.error && typeof result.error === 'object' ? result.error : {};
  const candidates = [
    typeof payload.error === 'string' ? payload.error : '',
    nested.message,
    result.error_message,
    typeof result.error === 'string' ? result.error : '',
    payload.error_message,
    payload.message,
    typeof payload.error === 'object' && payload.error && typeof payload.error.message === 'string' ? payload.error.message : '',
  ];
  for (const c of candidates) {
    const text = cleanMessage(c);
    if (text) return text;
  }
  return '';
}

/** Error object raised by ``callTool``; carries the classified fields. */
export class SolveServiceError extends Error {
  constructor(init = {}) {
    const info = normalizeInfo(init);
    super(info.message || info.title);
    this.name = 'SolveServiceError';
    this.kind = info.kind;
    this.code = info.code;
    this.title = info.title;
    this.hint = info.hint;
    this.status = info.status ?? null;
    this.tool = info.tool || '';
    this.detail = info.detail || '';
    this.retryable = !!info.retryable;
    if (init && init.cause !== undefined) this.cause = init.cause;
  }

  toJSON() {
    return {
      kind: this.kind, code: this.code, title: this.title, message: this.message,
      hint: this.hint, status: this.status, tool: this.tool, detail: this.detail,
      retryable: this.retryable,
    };
  }
}

function normalizeInfo(init = {}) {
  const kind = init.kind || 'unknown';
  const code = String(init.code || '').trim();
  const title = init.title || TITLES[kind] || TITLES.unknown;
  const message = cleanMessage(init.message) || init.detail || title;
  const hint = init.hint !== undefined ? init.hint : (HINTS[kind] || '');
  const retryable = init.retryable !== undefined ? !!init.retryable
    : (kind === 'offline' || kind === 'timeout' || kind === 'compute' || kind === 'http');
  return {
    kind, code, title, message, hint,
    status: init.status ?? null,
    tool: init.tool || '',
    detail: init.detail || '',
    retryable,
  };
}

/** Classify an ``ok: false`` tool payload returned by ``/api/tools/call``. */
export function classifyToolFailure(payload, meta = {}) {
  const code = codeFromPayload(payload) || 'tool_error';
  const message = messageFromPayload(payload) || 'The compute service reported an error without a message.';
  const tool = meta.tool || (payload && (payload.tool || payload.result?.tool)) || '';
  const status = meta.status ?? meta.httpStatus ?? null;
  let kind = 'compute';
  if (PARSE_CODE_HINTS.has(code) || /^parse/i.test(code)) kind = 'parse';
  else if (code === 'timeout') kind = 'timeout';
  else if (code === 'dependency_missing') kind = 'dependency';
  else if (code === 'invalid_arguments' || code === 'invalid_argument') kind = 'input';
  else if (code === 'unknown_tool') kind = 'tool';
  else if (code === 'internal_error' && /^parse(?:error)?\b/i.test(message)) kind = 'parse';
  const title = kind === 'compute' && code === 'solve_error' ? 'Could not solve the equation' : TITLES[kind];
  return new SolveServiceError({
    kind, code, title, message, hint: HINTS[kind], status, tool, retryable: kind !== 'parse' && kind !== 'input' && kind !== 'tool',
  });
}

/** Classify a rejected ``fetch`` (network failure, abort or timeout). */
export function classifyTransportError(err, meta = {}) {
  const name = err && err.name ? String(err.name) : '';
  const raw = cleanMessage(err);
  const aborted = name === 'AbortError' || /abort|timed? ?out/i.test(raw);
  const timeoutMs = meta.timeoutMs;
  if (aborted) {
    const seconds = timeoutMs ? Math.round(timeoutMs / 1000) : null;
    return new SolveServiceError({
      kind: 'timeout',
      code: 'timeout',
      title: 'The compute service did not respond',
      message: seconds
        ? `No response from the compute service within ${seconds} seconds.`
        : 'The request to the compute service timed out.',
      hint: HINTS.timeout,
      tool: meta.tool || '',
      retryable: true,
      cause: err,
    });
  }
  const contentType = meta.contentType ? String(meta.contentType) : '';
  let message = `Could not reach the local compute service${meta.status ? ` (HTTP ${meta.status})` : ''}.`;
  if (contentType && !/json/i.test(contentType)) {
    message = `The page is not connected to the compute service: the request returned ${contentType.split(';')[0]} instead of JSON.`;
  } else if (raw && !/failed to fetch|networkerror|load failed|fetch failed/i.test(raw)) {
    message = raw;
  }
  return new SolveServiceError({
    kind: 'offline',
    code: meta.status ? `http_${meta.status}` : 'service_unavailable',
    title: TITLES.offline,
    message,
    hint: HINTS.offline,
    status: meta.status ?? null,
    tool: meta.tool || '',
    retryable: true,
    cause: err,
  });
}

/** Classify an HTTP response that was not ``2xx``. */
export function classifyHttpError(status, body, meta = {}) {
  const code = status ? `http_${status}` : 'http_error';
  if (body && typeof body === 'object' && (body.error || body.result?.error)) {
    try {
      return classifyToolFailure({ ...body, ok: false }, { ...meta, status, httpStatus: status });
    } catch { /* fall through to HTTP wording */ }
  }
  if ([404, 405, 501, 502, 503, 504].includes(Number(status))) {
    return classifyTransportError(new Error(`HTTP ${status}`), { ...meta, status, contentType: meta.contentType || 'text/html' });
  }
  return new SolveServiceError({
    kind: 'http',
    code,
    title: TITLES.http,
    message: `The compute service answered with HTTP ${status || 'error'}${meta.statusText ? ` ${meta.statusText}` : ''}.`,
    hint: 'Check the server console for details, then try again.',
    status: status ?? null,
    tool: meta.tool || '',
    retryable: true,
  });
}

/** Turn any thrown value into a plain, serialisable error description. */
export function classifySolveError(err) {
  if (err instanceof SolveServiceError) return err.toJSON();
  if (err && typeof err === 'object' && typeof err.kind === 'string' && typeof err.title === 'string') {
    return normalizeInfo(err);
  }
  if (err && typeof err === 'object' && err.ok === false) {
    return classifyToolFailure(err).toJSON();
  }
  if (err instanceof Error && (err.name === 'AbortError' || /failed to fetch|networkerror|load failed|fetch failed/i.test(err.message || ''))) {
    return classifyTransportError(err).toJSON();
  }
  const message = cleanMessage(err) || 'An unexpected error occurred.';
  return normalizeInfo({ kind: 'unknown', code: 'unknown_error', message, hint: '' });
}

/** True when the error means the compute service itself could not be reached. */
export function isServiceUnavailable(err) {
  const info = classifySolveError(err);
  return info.kind === 'offline';
}

const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => HTML_ESCAPES[ch]);
}

/**
 * Render an error description as an accessible card.
 * The retry button carries ``data-solve-retry``; the solve panel delegates
 * that click back to ``runSolve``. Parse and input errors offer
 * ``data-solve-focus-input`` instead.
 */
export function renderSolveErrorHtml(errorOrInfo, opts = {}) {
  const info = classifySolveError(errorOrInfo);
  const title = opts.title || info.title || TITLES[info.kind] || TITLES.unknown;
  const message = info.message || title;
  const hint = info.hint || HINTS[info.kind] || '';
  const code = info.code || '';
  const showRetry = info.retryable !== false && (info.kind === 'offline' || info.kind === 'timeout' || info.kind === 'http' || info.kind === 'compute' || info.kind === 'unknown');
  const showEdit = info.kind === 'parse' || info.kind === 'input';
  const action = showRetry
    ? `<button type="button" class="btn secondary solve-error-retry" data-solve-retry>Try again</button>`
    : (showEdit ? `<button type="button" class="btn secondary solve-error-edit" data-solve-focus-input>Edit input</button>` : '');
  const codeChip = code ? `<code class="solve-error-code" title="Error code">${esc(code)}</code>` : '';
  const toolChip = info.tool ? `<span class="solve-error-tool">${esc(info.tool)}</span>` : '';
  const detail = info.detail && info.detail !== message
    ? `<div class="solve-error-detail">${esc(info.detail)}</div>` : '';
  return `<div class="solve-error-card" role="alert" data-solve-state="error" data-error-kind="${esc(info.kind)}" data-error-code="${esc(code)}">
  <span class="solve-error-badge" aria-hidden="true">!</span>
  <div class="solve-error-main">
    <div class="solve-error-title">${esc(title)}</div>
    <div class="solve-error-message">${esc(message)}</div>
    ${detail}
    ${hint ? `<div class="solve-error-hint">${esc(hint)}</div>` : ''}
    ${(action || codeChip || toolChip) ? `<div class="solve-error-actions">${action}${codeChip}${toolChip}</div>` : ''}
  </div>
</div>`;
}

export default {
  SERVER_COMMAND,
  SolveServiceError,
  classifyToolFailure,
  classifyTransportError,
  classifyHttpError,
  classifySolveError,
  isServiceUnavailable,
  renderSolveErrorHtml,
};
