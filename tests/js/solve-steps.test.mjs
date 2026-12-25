import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  clearRenderCache,
  derivativeNotationToLatex,
  detailLooksLikeMath,
  escapeHtml,
  humanizeRule,
  looksLikeLatex,
  normalizeLatex,
  normalizeSolveResult,
  normalizeStep,
  plainToLatex,
  prepareStepLatex,
  renderMathStep,
  renderMathStepHtml,
  renderSolveResultHtml,
  stripMathWrappers,
} from '../../app/js/core/solve-steps.js';
import {
  SERVER_COMMAND,
  SolveServiceError,
  classifyHttpError,
  classifySolveError,
  classifyToolFailure,
  classifyTransportError,
  isServiceUnavailable,
  renderSolveErrorHtml,
} from '../../app/js/core/solve-errors.js';
import { buildSolveArgs, callTool, initSolvePanel, performSolve } from '../../app/js/ui/solve-panel.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const fixtures = JSON.parse(fs.readFileSync(path.join(HERE, '..', 'fixtures', 'tool-results.json'), 'utf8'));

/** Strip tags so assertions check visible text, not data-* attributes. */
function visibleText(html) {
  return String(html)
    .replace(/<svg[\s\S]*?<\/svg>/g, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
    .replace(/\s+/g, ' ')
    .trim();
}

test('wrapper and whitespace helpers', () => {
  assert.equal(stripMathWrappers('$$x^2$$'), 'x^2');
  assert.equal(stripMathWrappers('$x^2$'), 'x^2');
  assert.equal(stripMathWrappers('\\(x^2\\)'), 'x^2');
  assert.equal(stripMathWrappers('\\[x^2\\]'), 'x^2');
  assert.equal(stripMathWrappers('  plain  '), 'plain');
  assert.equal(looksLikeLatex('\\frac{1}{2}'), true);
  assert.equal(looksLikeLatex('x^{2}'), true);
  assert.equal(looksLikeLatex('x**2/3'), false);
  assert.equal(escapeHtml('<a href="x">&\'</a>'), '&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;');
});

test('plain and SymPy text becomes clean LaTeX', () => {
  const cases = [
    ['x**3/3', 'x^{3}/3'],
    ['3*cos(x) + sin(x)', '3\\,\\cos(x) + \\sin(x)'],
    ['d/dx(x*sin(x))', '\\frac{d}{dx}\\left(x\\,\\sin(x)\\right)'],
    ['d^2/dx^2(x^3)', '\\frac{d^{2}}{dx^{2}}\\left(x^{3}\\right)'],
    ['x ∈ {1, 2, 3}', 'x \\in \\{1, 2, 3\\}'],
    ['x <= 2 pi', 'x \\le 2 \\pi'],
    ['sqrt(x+1) + 2*3', '\\sqrt{x+1} + 2 \\cdot 3'],
    ['log(Abs(x))', '\\log(\\left|x\\right|)'],
    ['x^2 + 1 = 0', 'x^{2} + 1 = 0'],
    ['5*pi/6', '5\\,\\pi /6'],
    ['oo', '\\infty'],
  ];
  for (const [input, expected] of cases) {
    assert.equal(plainToLatex(input), expected, input);
  }
  // LaTeX input is preserved (with Unicode normalised and percents escaped).
  assert.equal(normalizeLatex('\\Delta = 1'), '\\Delta = 1');
  assert.equal(normalizeLatex('50% + x'), '50\\% + x');
  // Unit answers read as text, not italic letters.
  assert.equal(plainToLatex('6.213711922 miles'), '6.213711922\\ \\text{miles}');
  assert.equal(normalizeLatex('6.213711922 miles'), '6.213711922\\ \\text{miles}');
});

test('derivative notation conversion', () => {
  assert.equal(derivativeNotationToLatex('d/dx(x*sin(x))'), '\\frac{d}{dx}\\left(x\\,\\sin(x)\\right)');
  assert.equal(derivativeNotationToLatex('d^2/dx^2(x^3 + 1)'), '\\frac{d^{2}}{dx^{2}}\\left(x^{3} + 1\\right)');
  assert.equal(derivativeNotationToLatex('d/dt(t^2)'), '\\frac{d}{dt}\\left(t^{2}\\right)');
  assert.equal(derivativeNotationToLatex('not a derivative'), '');
});

test('prepareStepLatex is idempotent on LaTeX input', () => {
  const latex = 'x = \\frac{-(-5) \\pm \\sqrt{1}}{2(1)}';
  const first = prepareStepLatex(latex);
  assert.equal(first.ok, true);
  assert.equal(first.latex, latex);
  assert.equal(prepareStepLatex(first.latex).latex, latex);
});

test('every real solver step renders to SVG with no raw LaTeX or asterisks', () => {
  clearRenderCache();
  const seen = [];
  for (const [name, fx] of Object.entries(fixtures)) {
    const res = fx.response;
    if (!res.ok || !Array.isArray(res.steps)) continue;
    for (const step of res.steps) {
      for (const key of ['latex', 'formula_latex', 'expansion_latex', 'derivative_latex', 'expression_latex', 'result_latex']) {
        const value = step[key];
        if (!value) continue;
        const rendered = renderMathStep(value);
        assert.equal(rendered.ok, true, `${name}.${key}: ${value} -> ${rendered.error}`);
        assert.ok(rendered.svg.includes('<svg'), `${name}.${key} has svg`);
        assert.ok(rendered.svg.includes('role="img"'), `${name}.${key} has img role`);
        assert.ok((rendered.plain || '').length > 0, `${name}.${key} has plain text`);
        const drawn = [...rendered.svg.matchAll(/<text[^>]*>([^<]*)<\/text>/g)].map(m => m[1]).join('');
        assert.equal(drawn.includes('\\'), false, `${name}.${key} drew a backslash: ${drawn}`);
        assert.equal(drawn.includes('*'), false, `${name}.${key} drew an asterisk: ${drawn}`);
        seen.push(`${name}.${key}`);
      }
    }
  }
  assert.ok(seen.length >= 25, `expected many rendered fragments, got ${seen.length}`);
});

test('fragment fallback shows source instead of disappearing', () => {
  const html = renderMathStepHtml('');
  assert.ok(html.includes('solve-math-fallback'));
  assert.ok(html.includes('Could not typeset this expression'));
  const rendered = renderMathStep('');
  assert.equal(rendered.ok, false);
  assert.ok(rendered.error);
});

test('normalizeSolveResult keeps answers, steps and verification', () => {
  const quad = normalizeSolveResult(fixtures.solve_quadratic.response, 'solve_equation');
  assert.equal(quad.latex, 'x = 2, x = 3');
  assert.equal(quad.steps.length, 4);
  assert.equal(quad.verified, true);
  assert.deepEqual(quad.solutionsLatex, ['2', '3']);
  assert.equal(quad.steps[1].title, 'Compute the discriminant');
  assert.ok(quad.steps[1].blocks.some(b => b.latex.includes('\\Delta = b^{2} - 4ac')));

  const diff = normalizeSolveResult(fixtures.differentiate_product.response, 'differentiate');
  assert.ok(diff.latex.includes('\\cos'));
  assert.equal(diff.steps[0].title, 'Product rule');
  const main = diff.steps[0].blocks[0];
  assert.ok(main.latex.startsWith('\\frac{d}{dx}'));
  assert.ok(main.latex.includes('\\cos'));
  assert.ok(diff.steps[0].blocks.some(b => b.kind === 'formula'));
  assert.ok(diff.steps[0].blocks.some(b => b.kind === 'expansion'));

  const integ = normalizeSolveResult(fixtures.integrate_parts.response, 'integrate');
  assert.ok(integ.steps.some(s => s.blocks.some(b => b.latex.includes('\\int'))));

  const check = normalizeSolveResult(fixtures.check_equation.response, 'check_equation');
  assert.equal(check.isTrue, true);
  assert.ok(check.differenceLatex.length > 0);
});

test('renderSolveResultHtml typesets answers and steps without raw LaTeX text', () => {
  for (const name of ['solve_quadratic', 'solve_system', 'solve_complex', 'differentiate_product', 'integrate_parts', 'simplify', 'expand', 'factor', 'check_equation']) {
    const res = normalizeSolveResult(fixtures[name].response, fixtures[name].tool);
    const html = renderSolveResultHtml(res);
    assert.ok(html.includes('data-solve-state="ok"'), name);
    assert.ok(html.includes('<svg'), `${name} renders at least one svg`);
    assert.equal(html.includes('solve-math-fallback'), false, `${name} should not fall back`);
    const text = visibleText(html);
    assert.equal(/\\[A-Za-z]+/.test(text), false, `${name} shows raw LaTeX: ${text.slice(0, 200)}`);
    assert.equal(/\*\*/.test(text), false, `${name} shows **`);
  }
  const quadHtml = renderSolveResultHtml(normalizeSolveResult(fixtures.solve_quadratic.response, 'solve_equation'));
  assert.ok(quadHtml.includes('Compute the discriminant'));
  assert.ok(quadHtml.includes('Apply the quadratic formula'));
  assert.ok(quadHtml.includes('x = 2, x = 3'), 'plain answer is available to screen readers');
  assert.ok(quadHtml.includes('✓ Verified'));
  assert.ok(quadHtml.includes('data-copy-latex="x = 2, x = 3"'));
  const svgCount = (quadHtml.match(/<svg\b/g) || []).length;
  assert.ok(svgCount >= 5, `answer + 4 steps should be typeset (got ${svgCount})`);

  const unitHtml = renderSolveResultHtml(normalizeSolveResult(fixtures.convert_units.response, 'convert_units'));
  assert.ok(unitHtml.includes('\\text{miles}'), 'unit answer is typeset as text');
});

test('humanizeRule and detailLooksLikeMath', () => {
  assert.equal(humanizeRule('product_rule'), 'Product rule');
  assert.equal(humanizeRule('integration_by_parts'), 'Integration by parts');
  assert.equal(humanizeRule('Compute the discriminant'), 'Compute the discriminant');
  assert.equal(humanizeRule('', 3), 'Step 3');
  assert.equal(detailLooksLikeMath('x^2 + 1 = 0'), true);
  assert.equal(detailLooksLikeMath('\\frac{1}{2}'), true);
  assert.equal(detailLooksLikeMath('Apply the product rule to each factor.'), false);
  assert.equal(detailLooksLikeMath('a = 1, b = -5, c = 6'), true);
  assert.equal(detailLooksLikeMath('The two sides are identically equal.'), false);
});

test('normalizeStep handles strings, system cases and integration steps', () => {
  const str = normalizeStep('Identify dimensions: length = length ✓', 2);
  assert.equal(str.index, 2);
  assert.equal(str.title, 'Step 2');
  const sys = normalizeStep({ rule: 'Form system', latex: '\\begin{cases} 2 x + y - 5 = 0 \\\\ x - y - 1 = 0 \\end{cases}' });
  assert.equal(sys.blocks[0].latex.includes('\\begin{cases}'), true);
  const integ = normalizeStep({ rule: 'power_rule', kind: 'table_rule', expression: 'x**2', result: 'x**3/3' });
  assert.ok(integ.blocks[0].latex.startsWith('\\int x^{2}'));
  const mathDetail = normalizeStep({ rule: 'State solutions', detail: 'x = 2, x = 3' });
  assert.equal(mathDetail.detail, '');
  assert.ok(mathDetail.blocks.length >= 1);
});

test('tool failures are classified from the real error payload', () => {
  const raw = fixtures.parse_error_solve.response;
  const wrapped = {
    ok: false,
    result: raw,
    error: raw.error.message,
    error_code: raw.error.code,
    tool: 'solve_equation',
  };
  const err = classifyToolFailure(wrapped, { tool: 'solve_equation' });
  assert.ok(err instanceof SolveServiceError);
  assert.equal(err.kind, 'parse');
  assert.equal(err.code, 'parse_error');
  assert.match(err.message, /unexpected end of expression/);
  assert.match(err.message, /Could not parse/);
  assert.equal(err.retryable, false);

  // Unwrapped tool result is understood too.
  const err2 = classifyToolFailure(raw);
  assert.equal(err2.kind, 'parse');
  assert.match(err2.message, /unexpected/);

  const timeout = classifyToolFailure({ ok: false, error: { code: 'timeout', message: 'Computation exceeded the 12s time limit' } });
  assert.equal(timeout.kind, 'timeout');
  assert.equal(timeout.retryable, true);

  const deps = classifyToolFailure({ ok: false, error: { code: 'dependency_missing', message: 'SymPy is not installed' } });
  assert.equal(deps.kind, 'dependency');
  assert.match(deps.hint, /optional component/);

  const internalParse = classifyToolFailure({ ok: false, error: { code: 'internal_error', message: 'ParseError: unexpected end of expression' } });
  assert.equal(internalParse.kind, 'parse');

  const solveErr = classifyToolFailure({ ok: false, error: { code: 'solve_error', message: 'Could not solve equation: boom' } });
  assert.equal(solveErr.kind, 'compute');
  assert.equal(solveErr.title, 'Could not solve the equation');
  assert.match(solveErr.message, /boom/);
});

test('transport failures are clearly distinguished from tool errors', () => {
  const offline = classifyTransportError(new TypeError('Failed to fetch'));
  assert.equal(offline.kind, 'offline');
  assert.equal(offline.title, 'Compute service unavailable');
  assert.match(offline.hint, /formularly serve/);
  assert.equal(isServiceUnavailable(offline), true);

  const html = classifyTransportError(new Error('Unexpected token <'), { contentType: 'text/html', status: 200 });
  assert.equal(html.kind, 'offline');
  assert.match(html.message, /text\/html/);

  const aborted = classifyTransportError(Object.assign(new Error('aborted'), { name: 'AbortError' }), { timeoutMs: 45000 });
  assert.equal(aborted.kind, 'timeout');
  assert.match(aborted.message, /45 seconds/);

  const http404 = classifyHttpError(404, null, { contentType: 'text/html' });
  assert.equal(http404.kind, 'offline');
  assert.equal(http404.code, 'http_404');

  const http500 = classifyHttpError(500, { ok: false, error: 'Internal boom' });
  assert.equal(http500.kind, 'compute');
  assert.equal(http500.message, 'Internal boom');
});

test('error card renders the real reason and the right action', () => {
  const parseInfo = classifyToolFailure({ ok: false, error: { code: 'parse_error', message: 'Could not parse "x^2 + = 0": unexpected end of expression (at character 6)' } });
  const parseHtml = renderSolveErrorHtml(parseInfo);
  assert.ok(parseHtml.includes('role="alert"'));
  assert.ok(parseHtml.includes('data-error-kind="parse"'));
  assert.ok(parseHtml.includes('Could not parse the input'));
  assert.ok(parseHtml.includes('unexpected end of expression'));
  assert.ok(parseHtml.includes('data-solve-focus-input'));
  assert.equal(parseHtml.includes('data-solve-retry'), false);

  const offlineHtml = renderSolveErrorHtml(classifyTransportError(new TypeError('Failed to fetch')));
  assert.ok(offlineHtml.includes('data-error-kind="offline"'));
  assert.ok(offlineHtml.includes('Compute service unavailable'));
  assert.ok(offlineHtml.includes(SERVER_COMMAND));
  assert.ok(offlineHtml.includes('data-solve-retry'));
  assert.equal(offlineHtml.includes('Could not reach the compute service.</b>'), false);
});

test('callTool maps HTTP, payload and network outcomes', async () => {
  const jsonResponse = (status, obj, contentType = 'application/json') => ({
    ok: status >= 200 && status < 300,
    status,
    headers: { get: name => (name.toLowerCase() === 'content-type' ? contentType : null) },
    text: async () => (typeof obj === 'string' ? obj : JSON.stringify(obj)),
  });

  const okFetch = async () => jsonResponse(200, { ok: true, result: { latex: 'x = 2', ok: true } });
  assert.deepEqual(await callTool('math:solve_equation', { latex: 'x - 2 = 0' }, { fetchImpl: okFetch }), { latex: 'x = 2', ok: true });

  const parseFailFetch = async () => jsonResponse(200, { ok: false, result: { ok: false, error: { code: 'parse_error', message: 'Could not parse "x +": unexpected end of expression' } }, error: 'Could not parse "x +": unexpected end of expression', error_code: 'parse_error' });
  await assert.rejects(
    () => callTool('math:solve_equation', { latex: 'x +' }, { fetchImpl: parseFailFetch }),
    err => err instanceof SolveServiceError && err.kind === 'parse' && /unexpected end of expression/.test(err.message),
  );

  const offlineFetch = async () => { throw new TypeError('Failed to fetch'); };
  await assert.rejects(
    () => callTool('solve_equation', {}, { fetchImpl: offlineFetch }),
    err => err instanceof SolveServiceError && err.kind === 'offline' && /formularly serve/.test(err.hint),
  );

  const html404 = async () => ({ ok: false, status: 404, headers: { get: () => 'text/html' }, text: async () => '<html>Not found</html>' });
  await assert.rejects(() => callTool('solve_equation', {}, { fetchImpl: html404 }), err => err.kind === 'offline' && err.code === 'http_404');

  const static200 = async () => jsonResponse(200, '<!doctype html><html></html>', 'text/html');
  await assert.rejects(() => callTool('solve_equation', {}, { fetchImpl: static200 }), err => err.kind === 'offline');

  const http500Json = async () => jsonResponse(500, { ok: false, error: 'Internal boom' });
  await assert.rejects(() => callTool('solve_equation', {}, { fetchImpl: http500Json }), err => err.kind === 'compute' && err.message === 'Internal boom');

  const hangingFetch = (url, init) => new Promise((_resolve, reject) => {
    init.signal.addEventListener('abort', () => {
      const err = new Error('The operation was aborted');
      err.name = 'AbortError';
      reject(err);
    });
  });
  await assert.rejects(
    () => callTool('solve_equation', {}, { fetchImpl: hangingFetch, timeoutMs: 15 }),
    err => err instanceof SolveServiceError && err.kind === 'timeout',
  );
});

test('performSolve retries without the math: prefix only on unknown_tool', async () => {
  const calls = [];
  const make = responder => async (url, init) => {
    const body = JSON.parse(init.body);
    calls.push(body.name);
    const out = responder(body.name);
    return {
      ok: true, status: 200,
      headers: { get: () => 'application/json' },
      text: async () => JSON.stringify(out),
    };
  };

  const callsA = [];
  const fetchA = async (url, init) => {
    const body = JSON.parse(init.body);
    callsA.push(body.name);
    if (body.name === 'math:solve_equation') {
      return { ok: true, status: 200, headers: { get: () => 'application/json' }, text: async () => JSON.stringify({ ok: false, error: 'Unknown tool: math:solve_equation', error_code: 'unknown_tool' }) };
    }
    return { ok: true, status: 200, headers: { get: () => 'application/json' }, text: async () => JSON.stringify({ ok: true, result: { ok: true, latex: 'x = 2' } }) };
  };
  const res = await performSolve({ input: 'x - 2 = 0', action: 'solve_equation', fetchImpl: fetchA });
  assert.deepEqual(callsA, ['math:solve_equation', 'solve_equation']);
  assert.equal(res.raw.latex, 'x = 2');

  const callsB = [];
  const fetchB = async (url, init) => {
    const body = JSON.parse(init.body);
    callsB.push(body.name);
    return { ok: true, status: 200, headers: { get: () => 'application/json' }, text: async () => JSON.stringify({ ok: false, error: { code: 'parse_error', message: 'bad input' }, error: 'bad input', error_code: 'parse_error' }) };
  };
  await assert.rejects(() => performSolve({ input: 'x +', action: 'solve_equation', fetchImpl: fetchB }), err => err.kind === 'parse');
  assert.deepEqual(callsB, ['math:solve_equation'], 'a parse error must not be retried');
});

test('buildSolveArgs maps each operation', () => {
  assert.deepEqual(buildSolveArgs('x^2 - 5x + 6 = 0', 'solve_equation', 'x', ''), { latex: 'x^2 - 5x + 6 = 0', expression: 'x^2 - 5x + 6 = 0', variable: 'x' });
  const mat = buildSolveArgs('\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}', 'matrix_operations', 'x', 'determinant');
  assert.equal(mat.operation, 'determinant');
  assert.ok(mat.matrix.includes('pmatrix'));
  const units = buildSolveArgs('10 km to miles', 'convert_units', 'x', '');
  assert.equal(units.query, '10 km to miles');
  const integ = buildSolveArgs('\\int_{0}^{1} x^{2} dx', 'integrate', 'x', '');
  assert.equal(integ.lower, '0');
  assert.equal(integ.upper, '1');
  const system = buildSolveArgs('2x + y = 5; x - y = 1', 'solve_equation', 'x', '');
  assert.equal('variable' in system, false, 'a system keeps all unknowns');
});

test('initSolvePanel wires run, error, retry and insert against a DOM shim', async () => {
  // Minimal DOM shim: enough for the panel's querySelector/event wiring.
  const listeners = new Map();
  const makeEl = (id, extra = {}) => {
    const el = {
      id, value: '', innerHTML: '', textContent: '', disabled: false, hidden: false, dataset: {},
      attributes: new Map(),
      addEventListener(type, fn) { listeners.set(`${id}:${type}`, fn); },
      setAttribute(k, v) { this.attributes.set(k, v); },
      removeAttribute(k) { this.attributes.delete(k); },
      focus() { this.focused = true; },
      select() { this.selected = true; },
      ...extra,
    };
    return el;
  };
  const els = {
    '#solve-run': makeEl('solve-run'),
    '#solve-input': makeEl('solve-input'),
    '#solve-action': makeEl('solve-action', { value: 'solve_equation' }),
    '#solve-variable': makeEl('solve-variable', { value: 'x' }),
    '#solve-extra': makeEl('solve-extra'),
    '#solve-extra-wrap': makeEl('solve-extra-wrap'),
    '#solve-result': makeEl('solve-result'),
    '#solve-insert-result': makeEl('solve-insert-result', { disabled: true }),
    '#solve-use-current': makeEl('solve-use-current'),
  };
  const inserted = [];
  const state = { editor: { getLatex: () => 'x^2 - 5x + 6 = 0', insertNodes: nodes => inserted.push(nodes), focus() {} }, lastSolveResult: null, serverOnline: false };
  const toasts = [];
  const $ = sel => els[sel] || null;
  const $$ = () => [];
  globalThis.document = { querySelector: () => null, querySelectorAll: () => [] };
  const calls = [];
  const fetchImpl = async (url, init) => {
    const body = JSON.parse(init.body);
    calls.push(body.name);
    return { ok: true, status: 200, headers: { get: () => 'application/json' }, text: async () => JSON.stringify({ ok: true, result: fixtures.solve_quadratic.response }) };
  };
  const panel = initSolvePanel({ $, $$, state, toast: (m, t) => toasts.push([m, t]), fetchImpl });
  assert.ok(panel);
  els['#solve-input'].value = 'x^2 - 5x + 6 = 0';
  await panel.runSolve();
  assert.deepEqual(calls, ['math:solve_equation']);
  assert.equal(els['#solve-result'].dataset.solveState, 'ok');
  assert.ok(els['#solve-result'].innerHTML.includes('Compute the discriminant'));
  assert.equal(els['#solve-insert-result'].disabled, false);
  assert.equal(state.serverOnline, true);
  assert.ok(state.lastSolveResult.latex === 'x = 2, x = 3');

  // Insert result uses the LaTeX parser and the editor API.
  listeners.get('solve-insert-result:click')();
  assert.equal(inserted.length, 1);
  assert.ok(Array.isArray(inserted[0]));

  // Parse error path surfaces the service message, not an offline message.
  els['#solve-input'].value = 'x^2 + = 0';
  const failFetch = async () => ({
    ok: true, status: 200, headers: { get: () => 'application/json' },
    text: async () => JSON.stringify({ ok: false, result: fixtures.parse_error_solve.response, error: fixtures.parse_error_solve.response.error.message, error_code: 'parse_error' }),
  });
  const panel2 = initSolvePanel({ $, $$, state, toast: () => {}, fetchImpl: failFetch });
  await panel2.runSolve();
  assert.equal(els['#solve-result'].dataset.solveState, 'error');
  assert.equal(els['#solve-result'].dataset.errorKind, 'parse');
  assert.ok(els['#solve-result'].innerHTML.includes('unexpected end of expression'));
  assert.equal(els['#solve-result'].innerHTML.includes('Could not reach the compute service'), false);
  assert.equal(els['#solve-insert-result'].disabled, true);

  // Offline path shows the server command and a retry button.
  const panel3 = initSolvePanel({ $, $$, state, toast: () => {}, fetchImpl: async () => { throw new TypeError('Failed to fetch'); } });
  await panel3.runSolve();
  assert.equal(els['#solve-result'].dataset.errorKind, 'offline');
  assert.ok(els['#solve-result'].innerHTML.includes('formularly serve'));
  assert.ok(els['#solve-result'].innerHTML.includes('data-solve-retry'));
  assert.equal(state.serverOnline, false);

  // Empty input is reported as an input error before any request is made.
  els['#solve-input'].value = '';
  state.editor.getLatex = () => '';
  const panel4 = initSolvePanel({ $, $$, state, toast: () => {}, fetchImpl: async () => { throw new Error('should not fetch'); } });
  await panel4.runSolve();
  assert.equal(els['#solve-result'].dataset.solveState, 'error');
  assert.equal(els['#solve-result'].dataset.errorKind, 'input');
  assert.ok(els['#solve-result'].innerHTML.includes('Enter an equation or expression'));
  delete globalThis.document;
});
