import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parseCalculatorInput, tryParseCalculatorInput, normalizeCalculatorInput, detectInputFormat,
  tokenizeCalculatorInput,
} from '../../app/js/core/calculator/adapters/calc-input.js';
import {
  serializeIR, toCanonicalText, num, sym, add, sub, mul, div, pow, call, root, factorial, percent,
  degree, relation, solution, list, vector, matrix, integral, sum, product, limit, derivative, chem,
} from '../../app/js/core/calculator/adapters/calc-ir.js';
import { CalcInputError } from '../../app/js/core/calculator/adapters/calc-errors.js';

const P = (text, opts) => parseCalculatorInput(text, opts);

test('acceptance expressions build the expected IR', () => {
  assert.deepEqual(P('2+3×4'), add(num(2), mul(num(3), num(4))));
  assert.deepEqual(P('0.1+0.2'), add(num('0.1'), num('0.2')));
  assert.equal(serializeIR(P('0.1+0.2')).includes('0.30000000000000004'), false);
  assert.deepEqual(P('1/3 + 1/6'), add(div(num(1), num(3)), div(num(1), num(6))));
  assert.deepEqual(P('sin(30)'), call('sin', [num(30)]));
  assert.deepEqual(P('ln(e^2)'), call('ln', [pow(sym('e'), num(2))]));
  assert.deepEqual(P('10!'), factorial(num(10)));
  assert.deepEqual(P('nCr(10,3)'), call('nCr', [num(10), num(3)]));
  assert.deepEqual(P('ncr(10, 3)'), call('nCr', [num(10), num(3)]));
  assert.deepEqual(P('(1+2i)(3−i)'), mul(add(num(1), mul(num(2), sym('i'))), sub(num(3), sym('i'))));
  assert.deepEqual(P('√(−4)'), root(num(-4)));
  assert.deepEqual(P('sqrt(-4)'), root(num(-4)));
  assert.deepEqual(P('0xFF'), num(255));
  assert.deepEqual(P('x²−5x+6=0'), relation('=', add(sub(pow(sym('x'), num(2)), mul(num(5), sym('x'))), num(6)), num(0)));
  assert.deepEqual(P('x = 2, 3'), solution('x', [num(2), num(3)]));
  assert.deepEqual(P('x = 2, x = 3'), solution('x', [num(2), num(3)]));
  assert.deepEqual(P('x=2, y=3'), list([relation('=', sym('x'), num(2)), relation('=', sym('y'), num(3))]));
  assert.deepEqual(P('2x+y=5, x−y=1'), list([
    relation('=', add(mul(num(2), sym('x')), sym('y')), num(5)),
    relation('=', sub(sym('x'), sym('y')), num(1)),
  ]));
  assert.deepEqual(P('∫₀¹ x² dx'), integral(pow(sym('x'), num(2)), { variable: 'x', lower: num(0), upper: num(1) }));
  assert.deepEqual(P('d/dx (x·sin x)'), derivative(mul(sym('x'), call('sin', [sym('x')])), { variable: 'x' }));
});

test('plain text numbers, bases and unicode operators', () => {
  assert.deepEqual(P('0b1010'), num(10));
  assert.deepEqual(P('0o17'), num(15));
  assert.deepEqual(P('0XFF'), num(255));
  assert.deepEqual(P('3e8'), num(300000000));
  assert.deepEqual(P('.5'), num('0.5'));
  assert.deepEqual(P('5.'), num('5'));
  assert.deepEqual(P('1.2e-3'), num('0.0012'));
  assert.deepEqual(P('2×3÷4−1'), sub(div(mul(num(2), num(3)), num(4)), num(1)));
  assert.deepEqual(P('½'), div(num(1), num(2)));
  assert.deepEqual(P('x²'), pow(sym('x'), num(2)));
  assert.deepEqual(P('x⁻¹'), pow(sym('x'), num(-1)));
  assert.deepEqual(P('x₁'), { type: 'sub', base: sym('x'), sub: num(1) });
  assert.deepEqual(P('2π'), mul(num(2), sym('pi')));
  assert.deepEqual(P('θ + α'), add(sym('theta'), sym('alpha')));
  assert.deepEqual(P('∞'), sym('inf'));
});

test('unicode relations and infinity', () => {
  assert.deepEqual(P('x ≤ 2'), relation('<=', sym('x'), num(2)));
  assert.deepEqual(P('x ≥ 2'), relation('>=', sym('x'), num(2)));
  assert.deepEqual(P('a ≠ b'), relation('!=', sym('a'), sym('b')));
  assert.deepEqual(P('x ≈ 3.14'), relation('≈', sym('x'), num('3.14')));
  assert.deepEqual(P('∞'), sym('inf'));
  assert.deepEqual(P('1 ≤ x'), relation('<=', num(1), sym('x')));
});

test('implicit multiplication and identifier resolution', () => {
  assert.deepEqual(P('2x'), mul(num(2), sym('x')));
  assert.deepEqual(P('2(x+1)'), mul(num(2), add(sym('x'), num(1))));
  assert.deepEqual(P('(x+1)(x−1)'), mul(add(sym('x'), num(1)), sub(sym('x'), num(1))));
  assert.deepEqual(P('2πr'), mul(num(2), mul(sym('pi'), sym('r'))));
  assert.deepEqual(P('xy'), mul(sym('x'), sym('y')));
  assert.deepEqual(P('abc'), mul(mul(sym('a'), sym('b')), sym('c')));
  assert.deepEqual(P('2 sin x'), mul(num(2), call('sin', [sym('x')])));
  assert.deepEqual(P('x y'), mul(sym('x'), sym('y')));
  assert.deepEqual(P('x(y+1)'), mul(sym('x'), add(sym('y'), num(1))));
  assert.deepEqual(P('f(x)'), call('f', [sym('x')]));
  assert.deepEqual(P('f(x+1)'), call('f', [add(sym('x'), num(1))]));
  assert.deepEqual(P('2√2'), mul(num(2), root(num(2))));
  assert.deepEqual(P('a(b+c)'), mul(sym('a'), add(sym('b'), sym('c'))));
  assert.deepEqual(P('foo(x)'), call('foo', [sym('x')]));
  assert.deepEqual(P('foo', { variables: ['foo'] }), sym('foo'));
  assert.deepEqual(P('f(x)', { functions: ['f'] }), call('f', [sym('x')]));
  assert.deepEqual(P('sin 30°'), call('sin', [degree(num(30))]));
  assert.deepEqual(P('sin x^2'), call('sin', [pow(sym('x'), num(2))]));
  assert.deepEqual(P('ln e^2'), call('ln', [pow(sym('e'), num(2))]));
  assert.deepEqual(P('2^3^2'), pow(num(2), pow(num(3), num(2))));
  assert.deepEqual(P('-2^2'), { type: 'neg', arg: pow(num(2), num(2)) });
  assert.deepEqual(P('(-2)^2'), pow(num(-2), num(2)));
  assert.deepEqual(P('2^-3'), pow(num(2), num(-3)));
  assert.deepEqual(P('1/2x'), mul(div(num(1), num(2)), sym('x')));
});

test('functions, postfix operators and calls', () => {
  assert.deepEqual(P('50%'), percent(num(50)));
  assert.deepEqual(P('200+10%'), add(num(200), percent(num(10))));
  assert.deepEqual(P('30°'), degree(num(30)));
  assert.deepEqual(P('17 mod 5'), { type: 'op', op: 'mod', args: [num(17), num(5)] });
  assert.deepEqual(P('mod(17,5)'), { type: 'op', op: 'mod', args: [num(17), num(5)] });
  assert.deepEqual(P('gcd(12, 18)'), call('gcd', [num(12), num(18)]));
  assert.deepEqual(P('lcm(4,6)'), call('lcm', [num(4), num(6)]));
  assert.deepEqual(P('log(8, 2)'), call('log', [num(8), num(2)]));
  assert.deepEqual(P('log_2(8)'), call('log', [num(8), num(2)]));
  assert.deepEqual(P('log10(100)'), call('log10', [num(100)]));
  assert.deepEqual(P('sin^2(x)+cos^2(x)=1'), relation('=', add(pow(call('sin', [sym('x')]), num(2)), pow(call('cos', [sym('x')]), num(2))), num(1)));
  assert.deepEqual(P('sin^{-1}(0.5)'), call('asin', [num('0.5')]));
  assert.deepEqual(P('|x|+1'), add(call('abs', [sym('x')]), num(1)));
  assert.deepEqual(P('2|x|'), mul(num(2), call('abs', [sym('x')])));
  assert.deepEqual(P('|−3|'), call('abs', [num(-3)]));
  assert.deepEqual(P('x_1 + x_2'), add({ type: 'sub', base: sym('x'), sub: num(1) }, { type: 'sub', base: sym('x'), sub: num(2) }));
  assert.deepEqual(P('a_{n+1}'), { type: 'sub', base: sym('a'), sub: add(sym('n'), num(1)) });
  assert.deepEqual(P('⌊x⌋+⌈y⌉'), add(call('floor', [sym('x')]), call('ceil', [sym('y')])));
});

test('LaTeX input: fractions, roots, scripts, functions, matrices, calculus, chemistry', () => {
  assert.deepEqual(P('\\frac{1}{3}+\\frac{1}{6}'), add(div(num(1), num(3)), div(num(1), num(6))));
  assert.deepEqual(P('\\sqrt[3]{x}'), root(sym('x'), num(3)));
  assert.deepEqual(P('\\sqrt{2}'), root(num(2)));
  assert.deepEqual(P('\\sin(30^\\circ)'), call('sin', [degree(num(30))]));
  assert.deepEqual(P('\\sin^2(x)'), pow(call('sin', [sym('x')]), num(2)));
  assert.deepEqual(P('\\sin^{-1}(x)'), call('asin', [sym('x')]));
  assert.deepEqual(P('\\log_{10}(100)'), call('log', [num(100), num(10)]));
  assert.deepEqual(P('\\binom{5}{2}'), call('nCr', [num(5), num(2)]));
  assert.deepEqual(P('\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}'), matrix([[num(1), num(2)], [num(3), num(4)]], 'paren'));
  assert.deepEqual(P('\\begin{bmatrix}1&2\\\\3&4\\end{bmatrix}'), matrix([[num(1), num(2)], [num(3), num(4)]], 'bracket'));
  assert.deepEqual(P('\\begin{vmatrix}a&b\\\\c&d\\end{vmatrix}'), matrix([[sym('a'), sym('b')], [sym('c'), sym('d')]], 'bar'));
  assert.deepEqual(P('\\begin{Vmatrix}a&b\\\\c&d\\end{Vmatrix}'), matrix([[sym('a'), sym('b')], [sym('c'), sym('d')]], 'norm'));
  assert.deepEqual(P('\\begin{Bmatrix}1&0\\\\0&1\\end{Bmatrix}'), matrix([[num(1), num(0)], [num(0), num(1)]], 'brace'));
  assert.deepEqual(P('\\begin{cases} x & x \\ge 0 \\\\ -x & x < 0 \\end{cases}'), matrix([
    [sym('x'), relation('>=', sym('x'), num(0))],
    [{ type: 'neg', arg: sym('x') }, relation('<', sym('x'), num(0))],
  ], 'braceLeft'));
  assert.deepEqual(P('\\int_0^1 x^2 \\, dx'), integral(pow(sym('x'), num(2)), { variable: 'x', lower: num(0), upper: num(1) }));
  assert.deepEqual(P('\\int x^2 dx'), integral(pow(sym('x'), num(2)), { variable: 'x' }));
  assert.deepEqual(P('\\sum_{k=1}^{n} k^2'), sum(pow(sym('k'), num(2)), { variable: 'k', lower: num(1), upper: sym('n') }));
  assert.deepEqual(P('\\prod_{k=1}^{n} k'), product(sym('k'), { variable: 'k', lower: num(1), upper: sym('n') }));
  assert.deepEqual(P('\\lim_{x \\to 0} \\frac{\\sin x}{x}'), limit(div(call('sin', [sym('x')]), sym('x')), { variable: 'x', target: num(0) }));
  assert.deepEqual(P('\\lim_{x \\to 0^+} \\frac{1}{x}'), limit(div(num(1), sym('x')), { variable: 'x', target: num(0), direction: 'right' }));
  assert.deepEqual(P('\\lim_{x \\to 0^-} \\frac{1}{x}'), limit(div(num(1), sym('x')), { variable: 'x', target: num(0), direction: 'left' }));
  assert.deepEqual(P('\\frac{d}{dx} x^2'), derivative(pow(sym('x'), num(2)), { variable: 'x' }));
  assert.deepEqual(P('\\frac{d^2}{dx^2}\\left(x^3\\right)'), derivative(pow(sym('x'), num(3)), { variable: 'x', order: num(2) }));
  assert.deepEqual(P('\\frac{\\partial f}{\\partial x}'), derivative(sym('f'), { variable: 'x' }));
  assert.deepEqual(P('\\frac{\\partial}{\\partial x} x^2'), derivative(pow(sym('x'), num(2)), { variable: 'x' }));
  assert.deepEqual(P('\\left|x-1\\right|'), call('abs', [sub(sym('x'), num(1))]));
  assert.deepEqual(P('\\left\\langle 1, 2, 3 \\right\\rangle'), vector([num(1), num(2), num(3)]));
  assert.deepEqual(P('\\left\\{ 1, 2, 3 \\right\\}'), list([num(1), num(2), num(3)]));
  assert.deepEqual(P('\\ce{2H2 + O2 -> 2H2O}'), chem('2H2 + O2 -> 2H2O'));
  assert.deepEqual(P('\\ce{H2O}').kind, 'formula');
  assert.deepEqual(P('\\text{Ans} \\times 2'), mul(sym('ans'), num(2)));
  assert.deepEqual(P('\\operatorname{mean}(1,2,3)'), call('mean', [num(1), num(2), num(3)]));
  assert.deepEqual(P('30^{\\circ}'), degree(num(30)));
  assert.deepEqual(P('\\vec{v}'), { type: 'accent', kind: 'vec', arg: sym('v') });
  assert.deepEqual(P('\\overline{0.3}'), { type: 'overunder', kind: 'overline', body: num('0.3'), annotation: null });
  assert.deepEqual(P('$\\frac{1}{2}$'), div(num(1), num(2)));
  assert.deepEqual(P('\\left(1+\\frac{1}{n}\\right)^n'), pow(add(num(1), div(num(1), sym('n'))), sym('n')));
});

test('vectors and matrices in plain notation', () => {
  assert.deepEqual(P('[1,2,3]'), vector([num(1), num(2), num(3)]));
  assert.deepEqual(P('⟨1,2,3⟩'), vector([num(1), num(2), num(3)]));
  assert.deepEqual(P('[1,2;3,4]'), matrix([[num(1), num(2)], [num(3), num(4)]], 'bracket'));
  assert.deepEqual(P('[[1,2],[3,4]]'), matrix([[num(1), num(2)], [num(3), num(4)]], 'bracket'));
  assert.deepEqual(P('[[1,2,3]]'), matrix([[num(1), num(2), num(3)]], 'bracket'));
  assert.deepEqual(P('(1,2,3)'), vector([num(1), num(2), num(3)]));
  assert.throws(() => P('[1,2;3]'), (err) => err instanceof CalcInputError && err.code === 'ragged_matrix');
});

test('canonical text re-parses to the same IR', () => {
  const inputs = [
    '2+3×4', '0.1+0.2', '1/3 + 1/6', 'sin(30)', 'ln(e^2)', '10!', 'nCr(10,3)', '(1+2i)(3−i)',
    '√(−4)', '0xFF', 'x²−5x+6=0', 'x = 2, 3', '2x+y=5, x−y=1', '∫₀¹ x² dx', 'd/dx (x·sin x)',
    'sin 30°', '|x|+1', '3(x+1)', '17 mod 5', '[[1,2],[3,4]]', '[1,2,3]', '30°', '50%',
    '2^3^2', '-x^2', 'sin^{-1}(0.5)', 'sin^2(x)+cos^2(x)=1', 'x_1 + x_2', 'a_{n+1}',
    '\\frac{1}{3}+\\frac{1}{6}', '\\sqrt[3]{x}', '\\int_0^1 x^2 \\, dx', '\\sum_{k=1}^{n} k^2',
    '\\lim_{x \\to 0} \\frac{\\sin x}{x}', '\\frac{d}{dx} x \\sin x', '\\frac{d^2}{dx^2} x^3',
    '\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}', '\\begin{bmatrix}1&2\\\\3&4\\end{bmatrix}',
    '\\ce{2H2 + O2 -> 2H2O}', '\\left|x-1\\right|', '\\sqrt{2}', '\\left(1+\\frac{1}{n}\\right)^n',
  ];
  for (const input of inputs) {
    const ir = P(input);
    const text = toCanonicalText(ir);
    const again = P(text);
    assert.equal(serializeIR(again), serializeIR(ir), `round-trip ${input} -> ${text}`);
    assert.equal(normalizeCalculatorInput(input), text);
  }
});

test('parse errors carry codes, positions and line/column', () => {
  const cases = [
    ['', 'empty_input', 0, 1, 1],
    ['2+', 'unexpected_end', 2, 1, 3],
    ['(1+2', 'unclosed_bracket', 4, 1, 5],
    ['1+)', 'unexpected_token', 2, 1, 3],
    ['()', 'empty_parentheses', 0, 1, 1],
    ['2**3', 'unexpected_token', 2, 1, 3],
    ['sin()', 'wrong_arity', 0, 1, 1],
    ['sin(1,2)', 'wrong_arity', 0, 1, 1],
    ['\\foo{x}', 'unknown_command', 0, 1, 1],
    ['0xZZ', 'invalid_number', 0, 1, 1],
    ['1..2', 'unexpected_token', 2, 1, 3],
    ['2±3', 'unsupported_character', 1, 1, 2],
    ["f'(x)", 'unsupported_token', 1, 1, 2],
    ['1 = 2 = 3', 'unexpected_relation', 6, 1, 7],
    ['\\frac{1}', 'missing_argument', 8, 1, 9],
    ['2+\n)', 'unexpected_token', 3, 2, 1],
    ['||x||', 'empty_absolute', 0, 1, 1],
    ['2+', 'unexpected_end', 2, 1, 3],
    ['√', 'unexpected_end', 1, 1, 2],
    ['\\begin{pmatrix}1&2\\\\3\\end{pmatrix}', 'ragged_matrix', 0, 1, 1],
  ];
  for (const [input, code, position, line, column] of cases) {
    assert.throws(() => P(input), (err) => {
      assert.ok(err instanceof CalcInputError, `${input}: expected CalcInputError, got ${err}`);
      assert.equal(err.code, code, `${input}: code`);
      assert.equal(err.position, position, `${input}: position`);
      assert.equal(err.line, line, `${input}: line`);
      assert.equal(err.column, column, `${input}: column`);
      assert.match(err.message, /at line \d+, column \d+$/);
      return true;
    });
  }
  for (const bad of ['\\cdot\\cdot', '2 3', 'sin', 'sin(', '\\int_0^1', '\\lim_{x} x', '\\sum_ x']) {
    assert.throws(() => P(bad), (err) => err instanceof CalcInputError, `expected error for ${bad}`);
  }
});

test('tryParseCalculatorInput reports structured results', () => {
  const ok = tryParseCalculatorInput('1+2');
  assert.equal(ok.ok, true);
  assert.deepEqual(ok.value, add(num(1), num(2)));
  const bad = tryParseCalculatorInput('2+');
  assert.equal(bad.ok, false);
  assert.equal(bad.error.code, 'unexpected_end');
  assert.equal(bad.error.position, 2);
  assert.equal(bad.error.line, 1);
  assert.equal(bad.error.column, 3);
  assert.equal(typeof bad.error.message, 'string');
  assert.equal(bad.error.name, 'CalcInputError');
});

test('options: format, functions, variables, limits', () => {
  assert.equal(detectInputFormat('2+3*4'), 'plain');
  assert.equal(detectInputFormat('\\frac{1}{2}'), 'mixed');
  assert.equal(detectInputFormat('\\frac{1}{2}+x'), 'mixed');
  assert.throws(() => P('\\frac{1}{2}', { format: 'plain' }), (err) => err.code === 'unexpected_command');
  assert.deepEqual(P('\\frac{1}{2}', { format: 'latex' }), div(num(1), num(2)));
  assert.deepEqual(P('ab', { variables: ['ab'] }), sym('ab'));
  assert.deepEqual(P('ab'), mul(sym('a'), sym('b')));
  assert.deepEqual(P('g(x)', { functions: ['g'] }), call('g', [sym('x')]));
  assert.throws(() => P('1+1', { maxLength: 2 }), (err) => err.code === 'input_too_long');
  const deep = '('.repeat(120) + '1' + ')'.repeat(120);
  assert.throws(() => P(deep), (err) => err.code === 'nesting_too_deep');
  assert.deepEqual(P('1+1', { maxLength: 10 }), add(num(1), num(1)));
});

test('tokenizer exposes positioned tokens', () => {
  const tokens = tokenizeCalculatorInput('12 + x');
  assert.deepEqual(tokens.map((t) => t.type), ['num', 'op', 'ident']);
  assert.equal(tokens[0].pos, 0);
  assert.equal(tokens[0].value, '12');
  assert.equal(tokens[1].pos, 3);
  assert.equal(tokens[2].pos, 5);
});
