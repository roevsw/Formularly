import test from 'node:test';
import assert from 'node:assert/strict';
import {
  classifyInput,
  parsePreviewInput,
  isPureArithmetic,
  looksLikeChemicalFormula,
  plainToLatex,
  evaluateExpression,
  balanceChemistryLocal,
  calculateSelection,
  resolveMode,
  callServiceTool,
  extractErrorMessage,
  normalizeSteps,
} from '../../office/shared/selection-calc.js';
import { jsonResponse } from './mock-office.js';

const fetchCapture = (handler) => {
  const calls = [];
  const fn = async (url, init) => {
    const body = init && init.body ? JSON.parse(init.body) : null;
    calls.push({ url, init, body });
    return handler(url, init, body, calls.length);
  };
  fn.calls = calls;
  return fn;
};

test('classifyInput detects maths, LaTeX, reactions and formulas', () => {
  const plain = classifyInput('2+3×4');
  assert.equal(plain.kind, 'math');
  assert.equal(plain.isPureArithmetic, true);
  assert.match(plain.latex, /\\times/);

  const latex = classifyInput('x^2-5x+6=0');
  assert.equal(latex.kind, 'latex');
  assert.equal(latex.hasEquals, true);

  const frac = classifyInput('$\\frac{1}{3}+\\frac{1}{6}$');
  assert.equal(frac.kind, 'latex');
  assert.equal(frac.text, '\\frac{1}{3}+\\frac{1}{6}');

  const ce = classifyInput('\\ce{CH4 + O2 -> CO2 + H2O}');
  assert.equal(ce.kind, 'chemistry-latex');
  assert.equal(ce.chemRaw, 'CH4 + O2 -> CO2 + H2O');
  assert.equal(ce.hasArrow, true);

  const reaction = classifyInput('CH4 + O2 -> CO2 + H2O');
  assert.equal(reaction.kind, 'chemistry');
  assert.equal(resolveMode(reaction), 'balance');

  const predict = classifyInput('CH4 + O2 ->');
  assert.equal(predict.kind, 'chemistry');
  assert.equal(resolveMode(predict), 'predict');

  const equalsReaction = classifyInput('2H2 + O2 = 2H2O');
  assert.equal(equalsReaction.kind, 'chemistry');
  assert.equal(equalsReaction.chemRaw, '2H2 + O2 -> 2H2O');

  const formula = classifyInput('H2O');
  assert.equal(formula.kind, 'formula');
  assert.equal(resolveMode(formula), 'molar_mass');

  assert.equal(classifyInput('   ').kind, 'empty');
  assert.equal(classifyInput('a variable name').kind, 'math');
  assert.equal(looksLikeChemicalFormula('CuSO4·5H2O'), true);
  assert.equal(looksLikeChemicalFormula('NaCl'), true);
  assert.equal(looksLikeChemicalFormula('x'), false);
  assert.equal(looksLikeChemicalFormula('The answer'), false);
});

test('resolveMode picks a concrete action', () => {
  assert.equal(resolveMode(classifyInput('x^2-5x+6=0')), 'solve');
  assert.equal(resolveMode(classifyInput('\\int_{0}^{1} x^2 dx')), 'integrate');
  assert.equal(resolveMode(classifyInput('d/dx (x*sin(x))')), 'differentiate');
  assert.equal(resolveMode(classifyInput('2+3*4')), 'evaluate');
  assert.equal(resolveMode(classifyInput('x^2 + 2x + 1')), 'simplify');
  assert.equal(resolveMode(classifyInput('\\ce{CH4 + O2 -> CO2 + H2O}')), 'balance');
  assert.equal(resolveMode(classifyInput('\\ce{CH4 + O2 ->}')), 'predict');
  assert.equal(resolveMode(classifyInput('2+3*4'), 'solve'), 'solve');
});

test('plain text maths converts to LaTeX for typesetting', () => {
  assert.equal(plainToLatex('sqrt(2)'), '\\sqrt{2}');
  assert.equal(plainToLatex('sin(30)'), '\\sin(30)');
  assert.match(plainToLatex('2*pi'), /2\\cdot \\pi/);
  assert.equal(plainToLatex('a >= b'), 'a \\ge b');
  assert.equal(plainToLatex('x -> y'), 'x \\to y');
  assert.equal(isPureArithmetic('2+3*4'), true);
  assert.equal(isPureArithmetic('sqrt(2) + nCr(5,2)'), true);
  assert.equal(isPureArithmetic('x^2 + 1'), false);
  assert.equal(isPureArithmetic('x = 2'), false);
});

test('parsePreviewInput builds an AST for maths and chemistry', () => {
  const frac = parsePreviewInput('\\frac{1}{3}+\\frac{1}{6}');
  assert.equal(frac.ok, true);
  assert.ok(frac.ast.children.length >= 3);
  assert.equal(frac.warnings.length, 0);

  const chem = parsePreviewInput('CH4 + O2 -> CO2 + H2O');
  assert.equal(chem.ok, true);
  assert.equal(chem.latex, '\\ce{CH4 + O2 -> CO2 + H2O}');
  assert.ok(JSON.stringify(chem.ast).includes('chem-equation'));

  const empty = parsePreviewInput('   ');
  assert.equal(empty.ok, false);
  assert.equal(empty.error.code, 'empty_input');
});

test('local evaluator: exact rational arithmetic and acceptance values', () => {
  const evalCase = (input, opts) => {
    const out = evaluateExpression(input, opts);
    assert.equal(out.ok, true, `${input} failed: ${JSON.stringify(out.error)}`);
    return out.result;
  };

  let r = evalCase('2+3*4');
  assert.equal(r.latex, '14');
  assert.equal(r.decimal, '14');

  r = evalCase('2+3×4');
  assert.equal(r.exact, '14');

  r = evalCase('0.1+0.2');
  assert.equal(r.exact, '3/10');
  assert.equal(r.decimal, '0.3');
  assert.equal(r.latex, '\\frac{3}{10}');
  assert.ok(!JSON.stringify(r).includes('0.30000000000000004'));

  r = evalCase('1/3 + 1/6');
  assert.equal(r.exact, '1/2');
  assert.equal(r.decimal, '0.5');
  assert.equal(r.latex, '\\frac{1}{2}');

  r = evalCase('sin(30)', { angle: 'deg' });
  assert.equal(r.exact, '1/2');
  assert.equal(r.decimal, '0.5');

  r = evalCase('sin(90)', { angle: 'deg' });
  assert.equal(r.exact, '1');

  r = evalCase('sin(100)', { angle: 'grad' });
  assert.equal(r.exact, '1');

  r = evalCase('sin(pi/6)', { angle: 'rad' });
  assert.equal(r.exact, '1/2');

  r = evalCase('cos(60)', { angle: 'deg' });
  assert.equal(r.exact, '1/2');

  r = evalCase('ln(e^2)');
  assert.equal(r.exact, '2');

  r = evalCase('10!');
  assert.equal(r.exact, '3628800');

  r = evalCase('nCr(10,3)');
  assert.equal(r.exact, '120');
  assert.equal(evalCase('nPr(5,2)').exact, '20');
  assert.equal(evalCase('gcd(12,18)').exact, '6');
  assert.equal(evalCase('lcm(4,6)').exact, '12');
  assert.equal(evalCase('mod(7,3)').exact, '1');
  assert.equal(evalCase('50%').exact, '1/2');
  assert.equal(evalCase('4^(1/2)').exact, '2');
  assert.equal(evalCase('sqrt(16)/2').exact, '2');
  assert.equal(evalCase('-2^2').exact, '-4');
  assert.equal(evalCase('2^3^2').exact, '512');
  assert.equal(evalCase('abs(-3)').exact, '3');
  assert.equal(evalCase('round(2.6)').exact, '3');
  assert.equal(evalCase('log(8,2)').exact, '3');
  assert.equal(evalCase('max(3,7)').exact, '7');

  r = evalCase('sqrt(2)');
  assert.equal(r.exact, null);
  assert.ok(r.decimal.startsWith('1.41421356237'));
  assert.equal(r.latex, r.decimal);

  r = evalCase('sin(30)', { angle: 'rad' });
  assert.equal(r.exact, null);
  assert.ok(r.decimal.startsWith('-0.988031624093'));
});

test('local evaluator reports specific errors', () => {
  let out = evaluateExpression('1/(2-2)');
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'division_by_zero');

  out = evaluateExpression('x + 1');
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'unsupported');
  assert.match(out.error.message, /Unknown symbol "x"/);

  out = evaluateExpression('2 +');
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'parse_error');

  out = evaluateExpression('sqrt(-4)');
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'math_error');
  assert.match(out.error.message, /complex/i);

  out = evaluateExpression('   ');
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'empty_input');
});

test('local chemistry balancer works offline and verifies the result', () => {
  const res = balanceChemistryLocal('CH4 + O2 -> CO2 + H2O');
  assert.equal(res.ok, true);
  assert.equal(res.source, 'local');
  assert.equal(res.result.plain, 'CH4 + 2O2 -> CO2 + 2H2O');
  assert.equal(res.result.latex, '\\ce{CH4 + 2O2 -> CO2 + 2H2O}');
  assert.equal(res.result.verified, true);
  assert.deepEqual(res.result.coefficients, [1, 2, 1, 2]);

  const wrapped = calculateSelection('\\ce{CH4 + O2 -> CO2 + H2O}');
  return wrapped.then((out) => {
    assert.equal(out.ok, true);
    assert.equal(out.mode, 'balance');
    assert.equal(out.source, 'local');
    assert.equal(out.result.latex, '\\ce{CH4 + 2O2 -> CO2 + 2H2O}');
  });
});

test('calculateSelection balances locally without touching the service', async () => {
  const fetchImpl = fetchCapture(() => { throw new Error('service should not be called'); });
  const out = await calculateSelection('2H2 + O2 -> H2O', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'balance');
  assert.equal(out.source, 'local');
  assert.equal(out.result.plain, '2H2 + O2 -> 2H2O');
  assert.equal(fetchImpl.calls.length, 0);
});

test('calculateSelection evaluates arithmetic locally and never calls the service', async () => {
  const fetchImpl = fetchCapture(() => { throw new Error('service should not be called'); });
  const out = await calculateSelection('1/3 + 1/6', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'evaluate');
  assert.equal(out.source, 'local');
  assert.equal(out.result.latex, '\\frac{1}{2}');
  assert.equal(out.result.decimal, '0.5');
  assert.equal(fetchImpl.calls.length, 0);
});

test('solve mode calls solve_equation and normalises typeset steps', async () => {
  const fetchImpl = fetchCapture(() => jsonResponse({
    ok: true,
    result: {
      latex: 'x = 2, x = 3',
      summary: 'x = 2, 3',
      verified: true,
      steps: [
        { rule: 'Factor', detail: 'Factor the quadratic.', latex: '\\frac{(x-2)(x-3)}{1} = 0' },
        { rule: 'State solutions', detail: 'x = 2, x = 3', latex: 'x = 2, \\quad x = 3' },
      ],
    },
  }));
  const out = await calculateSelection('x^2-5x+6=0', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'solve');
  assert.equal(out.source, 'service');
  assert.equal(out.result.latex, 'x = 2, x = 3');
  assert.equal(out.result.verified, true);
  assert.equal(out.result.steps.length, 2);
  assert.equal(out.result.steps[0].rule, 'Factor');
  assert.equal(out.result.steps[0].latex, '\\frac{(x-2)(x-3)}{1} = 0');
  assert.equal(fetchImpl.calls.length, 1);
  assert.equal(fetchImpl.calls[0].url, '/api/tools/call');
  assert.equal(fetchImpl.calls[0].body.name, 'solve_equation');
  assert.equal(fetchImpl.calls[0].body.arguments.latex, 'x^2-5x+6=0');
});

test('simplify, differentiate and integrate use their service tools', async () => {
  const calls = [];
  const fetchImpl = async (url, init) => {
    const body = JSON.parse(init.body);
    calls.push(body);
    if (body.name === 'simplify_expression') return jsonResponse({ ok: true, result: { latex: '(x+1)^{2}', result: '(x + 1)**2', steps: [{ rule: 'Combine', latex: '(x+1)^{2}' }] } });
    if (body.name === 'differentiate') return jsonResponse({ ok: true, result: { latex: '\\sin x + x \\cos x', derivative_latex: '\\sin x + x \\cos x', steps: [] } });
    if (body.name === 'integrate') return jsonResponse({ ok: true, result: { latex: '\\frac{1}{3}', result_latex: '\\frac{1}{3}', steps: [{ rule: 'Power rule', latex: '\\left[\\frac{x^{3}}{3}\\right]_{0}^{1}' }] } });
    return jsonResponse({ ok: false, error: 'unexpected tool ' + body.name });
  };

  let out = await calculateSelection('x^2 + 2x + 1', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'simplify');
  assert.equal(out.result.latex, '(x+1)^{2}');

  out = await calculateSelection('d/dx (x*sin(x))', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'differentiate');
  assert.equal(calls.at(-1).name, 'differentiate');
  assert.equal(out.result.latex, '\\sin x + x \\cos x');

  out = await calculateSelection('\\int_{0}^{1} x^2 dx', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'integrate');
  assert.equal(calls.at(-1).name, 'integrate');
  assert.equal(calls.at(-1).arguments.lower, '0');
  assert.equal(calls.at(-1).arguments.upper, '1');
  assert.equal(out.result.latex, '\\frac{1}{3}');
  assert.equal(out.result.steps[0].latex, '\\left[\\frac{x^{3}}{3}\\right]_{0}^{1}');
});

test('service errors are surfaced verbatim instead of a generic message', async () => {
  const fetchImpl = fetchCapture(() => jsonResponse({
    ok: false,
    error: 'Could not parse expression: unbalanced parenthesis',
    result: { ok: false, tool: 'solve_equation', error: { code: 'parse_error', message: 'Could not parse expression: unbalanced parenthesis' } },
  }));
  const out = await calculateSelection('x^2-5x+6=0', { fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'parse_error');
  assert.equal(out.error.message, 'Could not parse expression: unbalanced parenthesis');
  assert.ok(!/compute service/i.test(out.error.message));
});

test('HTTP failures and unreadable responses keep their real reason', async () => {
  let fetchImpl = fetchCapture(() => jsonResponse({ error: 'Internal failure: division by zero' }, { ok: false, status: 500, statusText: 'Internal Server Error' }));
  let out = await calculateSelection('x^2-5x+6=0', { fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'http_error');
  assert.match(out.error.message, /HTTP 500/);
  assert.match(out.error.message, /division by zero/);

  fetchImpl = fetchCapture(() => jsonResponse('this is not json'));
  out = await calculateSelection('x^2-5x+6=0', { fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'bad_response');

  fetchImpl = fetchCapture(() => jsonResponse({ ok: true, result: {} }));
  out = await calculateSelection('x^2-5x+6=0', { fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'no_result');
});

test('unreachable service and timeouts are reported clearly', async () => {
  let fetchImpl = fetchCapture(() => { throw new TypeError('fetch failed'); });
  let out = await calculateSelection('x^2-5x+6=0', { fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'server_unavailable');
  assert.match(out.error.message, /not reachable/);
  assert.match(out.error.message, /formularly serve/);

  fetchImpl = (url, init) => new Promise((resolve, reject) => {
    const signal = init && init.signal;
    if (signal) signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' })));
  });
  out = await calculateSelection('x^2-5x+6=0', { fetchImpl, timeoutMs: 100 });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'timeout');
  assert.match(out.error.message, /did not answer/);
});

test('product prediction and molar mass report missing tools honestly', async () => {
  const fetchImpl = fetchCapture((url, init, body) => {
    if (body.name === 'predict_products') {
      return jsonResponse({
        ok: false,
        error: 'Unknown tool: predict_products',
        result: { ok: false, error: { code: 'unknown_tool', message: 'Unknown tool: predict_products' } },
      });
    }
    return jsonResponse({
      ok: false,
      error: 'Unknown tool: molar_mass',
      result: { ok: false, error: { code: 'unknown_tool', message: 'Unknown tool: molar_mass' } },
    });
  });

  let out = await calculateSelection('CH4 + O2 ->', { fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.mode, 'predict');
  assert.equal(out.error.code, 'unknown_tool');
  assert.match(out.error.message, /predict_products/);

  out = await calculateSelection('H2O', { fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.mode, 'molar_mass');
  assert.equal(out.error.code, 'unknown_tool');
  assert.match(out.error.message, /molar_mass/);
});

test('product prediction and molar mass work when the service exposes them', async () => {
  const fetchImpl = fetchCapture((url, init, body) => {
    if (body.name === 'predict_products') {
      return jsonResponse({
        ok: true,
        result: {
          equation: 'CH4 + 2O2 -> CO2 + 2H2O',
          reaction_type: 'combustion',
          summary: 'Combustion of methane.',
          verified: true,
          steps: [{ rule: 'Identify reaction type', detail: 'Hydrocarbon combustion', latex: '\\ce{CH4 + 2O2 -> CO2 + 2H2O}' }],
        },
      });
    }
    if (body.name === 'molar_mass') {
      return jsonResponse({ ok: true, result: { molar_mass: 18.015, unit: 'g/mol', formula: 'H2O' } });
    }
    return jsonResponse({ ok: false, error: 'unexpected' });
  });

  let out = await calculateSelection('CH4 + O2 ->', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'predict');
  assert.equal(out.source, 'service');
  assert.equal(out.result.latex, '\\ce{CH4 + 2O2 -> CO2 + 2H2O}');
  assert.match(out.result.summary, /Combustion/);
  assert.equal(fetchImpl.calls[0].body.arguments.reactants, 'CH4 + O2 ->');

  out = await calculateSelection('H2O', { fetchImpl });
  assert.equal(out.ok, true);
  assert.equal(out.mode, 'molar_mass');
  assert.match(out.result.plain, /18\.015/);
  assert.equal(fetchImpl.calls[1].body.arguments.formula, 'H2O');
});

test('a failed local balance falls back to the service and shows both messages', async () => {
  const fetchImpl = fetchCapture(() => jsonResponse({
    ok: false,
    error: 'Both sides of the reaction must contain at least one species.',
    result: { ok: false, error: { code: 'chemistry_error', message: 'Both sides of the reaction must contain at least one species.' } },
  }));
  const out = await calculateSelection('H2 + O2 ->', { mode: 'balance', fetchImpl });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'chemistry_error');
  assert.match(out.error.message, /Both sides of the reaction must contain at least one species/);
});

test('balance mode rejects non-chemistry input with guidance', async () => {
  const out = await calculateSelection('x^2-1', { mode: 'balance' });
  assert.equal(out.ok, false);
  assert.equal(out.error.code, 'not_chemistry');
  assert.match(out.error.message, /chemical reaction with an arrow/);
});

test('helpers normalise steps and extract error messages', () => {
  const steps = normalizeSteps([
    'x = 2',
    { strategy: 'Factor', explanation: 'Factor the quadratic', result_latex: '(x-2)(x-3)=0' },
    null,
  ]);
  assert.equal(steps.length, 2);
  assert.equal(steps[0].latex, 'x = 2');
  assert.equal(steps[1].rule, 'Factor');
  assert.equal(steps[1].detail, 'Factor the quadratic');
  assert.equal(steps[1].latex, '(x-2)(x-3)=0');

  assert.equal(extractErrorMessage({ error: 'Simple error' }), 'Simple error');
  assert.equal(extractErrorMessage({ error: { message: 'Object error' } }), 'Object error');
  assert.equal(extractErrorMessage({ result: { error_message: 'Tool error' } }), 'Tool error');
  assert.equal(extractErrorMessage(null), '');
});

test('callServiceTool posts the documented /api/tools/call envelope', async () => {
  const fetchImpl = fetchCapture(() => jsonResponse({ ok: true, result: { value: 42 } }));
  const res = await callServiceTool('example_tool', { a: 1 }, { fetchImpl, baseUrl: 'https://localhost:8443/' });
  assert.equal(res.ok, true);
  assert.deepEqual(res.result, { value: 42 });
  assert.equal(fetchImpl.calls[0].url, 'https://localhost:8443/api/tools/call');
  assert.equal(fetchImpl.calls[0].init.method, 'POST');
  assert.equal(fetchImpl.calls[0].init.headers['Content-Type'], 'application/json');
  assert.deepEqual(fetchImpl.calls[0].body, { name: 'example_tool', arguments: { a: 1 } });
});
