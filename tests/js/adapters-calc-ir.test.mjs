import test from 'node:test';
import assert from 'node:assert/strict';
import {
  canonicalizeDecimal, canonicalize, validateIR, serializeIR, deserializeIR, irEquals, irKey,
  toCanonicalText, num, sym, neg, op, add, sub, mul, div, pow, mod, factorial, percent, degree,
  call, root, subscript, matrix, vector, list, relation, solution, integral, sum, product,
  limit, derivative, accent, overunder, chem, walkIR, irChildren, precedenceOf,
  constantName, canonicalSymbolName, isFunctionName, functionInfo,
} from '../../app/js/core/calculator/adapters/calc-ir.js';
import { CalcError } from '../../app/js/core/calculator/adapters/calc-errors.js';

test('canonicalizeDecimal normalises exact decimal literals without floats', () => {
  const cases = [
    ['0.10', '0.1'], ['.5', '0.5'], ['5.', '5'], ['007', '7'], ['-0', '0'], ['-0.0', '0'],
    ['1.2300e2', '123'], ['1e-3', '0.001'], ['1.2e-3', '0.0012'], ['3e8', '300000000'],
    ['+2.50', '2.5'], ['0.000', '0'], ['123456789012345678901234567890', '123456789012345678901234567890'],
    [0.1, '0.1'], [-2, '-2'], [10n, '10'],
  ];
  for (const [input, expected] of cases) {
    assert.equal(canonicalizeDecimal(input), expected, `canonicalizeDecimal(${String(input)})`);
  }
  assert.throws(() => canonicalizeDecimal('1e99999'), (err) => err instanceof CalcError && err.code === 'number_too_large');
  assert.throws(() => canonicalizeDecimal('abc'), (err) => err.code === 'invalid_number');
  assert.throws(() => canonicalizeDecimal(Infinity), (err) => err.code === 'invalid_number');
  assert.throws(() => canonicalizeDecimal(''), (err) => err.code === 'invalid_number');
});

test('symbol and function name canonicalisation', () => {
  assert.equal(canonicalSymbolName('π'), 'pi');
  assert.equal(canonicalSymbolName('PI'), 'pi');
  assert.equal(canonicalSymbolName('θ'), 'theta');
  assert.equal(canonicalSymbolName('Theta'), 'Theta');
  assert.equal(canonicalSymbolName('Ans'), 'ans');
  assert.equal(canonicalSymbolName('infinity'), 'inf');
  assert.equal(canonicalSymbolName('x'), 'x');
  assert.equal(canonicalSymbolName('E'), 'E');
  assert.equal(constantName('e'), 'e');
  assert.equal(constantName('E'), null);
  assert.equal(constantName('theta'), 'theta');
  assert.equal(constantName('foo'), null);
  assert.equal(isFunctionName('Sin'), true);
  assert.equal(isFunctionName('ncr'), true);
  assert.equal(functionInfo('ncr').name, 'nCr');
  assert.equal(functionInfo('arcsin').name, 'asin');
});

test('constructors and canonicalisation rewrites', () => {
  assert.deepEqual(canonicalize(add(num('0.1'), num('0.2'))), {
    type: 'op', op: '+', args: [{ type: 'num', value: '0.1' }, { type: 'num', value: '0.2' }],
  });
  assert.deepEqual(canonicalize(neg(num(3))), { type: 'num', value: '-3' });
  assert.deepEqual(canonicalize(neg(num(-3))), { type: 'num', value: '3' });
  assert.deepEqual(canonicalize(neg(neg(sym('x')))), { type: 'sym', name: 'x' });
  assert.deepEqual(canonicalize(call('sqrt', [num(4)])), { type: 'root', index: null, radicand: { type: 'num', value: '4' } });
  assert.deepEqual(canonicalize(call('cbrt', [sym('x')])).index, { type: 'num', value: '3' });
  assert.deepEqual(canonicalize(root(sym('x'), num(2))).index, null);
  assert.deepEqual(canonicalize(call('SIN', [sym('x')])).name, 'sin');
  assert.equal(canonicalize(call('ncr', [num(5), num(2)])).name, 'nCr');
  assert.equal(canonicalize(call('arcsin', [num(0)])).name, 'asin');
  assert.equal(canonicalize(call('mod', [num(7), num(3)])).op, 'mod');
  assert.equal(canonicalize(call('fact', [num(5)])).type, 'factorial');
  assert.equal(canonicalize(call('deg', [num(30)])).type, 'degree');
  assert.equal(canonicalize(call('sub', [sym('x'), num(1)])).type, 'sub');
  assert.equal(canonicalize(op('×', num(2), num(3))).op, '*');
  assert.equal(canonicalize(op('−', num(2), num(3))).op, '-');
  assert.deepEqual(canonicalize(matrix([[num(1), num(2)], [num(3), num(4)]], 'bmatrix')).fence, 'bracket');
  assert.deepEqual(canonicalize(matrix([[num(1)]], 'none')).fence, 'paren');
  assert.deepEqual(canonicalize({ type: 'chem', raw: 'H2O' }).kind, 'formula');
  assert.deepEqual(canonicalize({ type: 'chem', raw: 'H2 + O2 -> H2O' }).kind, 'equation');
});

test('solutions: x = 2, 3 and equation lists', () => {
  const asRelationList = relation('=', sym('x'), list([num(2), num(3)]));
  assert.deepEqual(canonicalize(asRelationList), {
    type: 'solution', variable: 'x', values: [{ type: 'num', value: '2' }, { type: 'num', value: '3' }],
  });
  const listForm = list([relation('=', sym('x'), num(2)), num(3)]);
  assert.deepEqual(canonicalize(listForm), canonicalize(asRelationList));
  const repeated = list([relation('=', sym('x'), num(2)), relation('=', sym('x'), num(3))]);
  assert.deepEqual(canonicalize(repeated), canonicalize(asRelationList));
  const system = list([relation('=', sym('x'), num(2)), relation('=', sym('y'), num(3))]);
  assert.equal(canonicalize(system).type, 'list');
  assert.equal(canonicalize(solution('x', [num(2)])).type, 'relation');
  assert.throws(() => canonicalize(solution('x', [relation('=', sym('y'), num(2))])), /plain expressions/);
  assert.equal(canonicalize(relation('=', sym('x'), list([num(1), num(2)]))).values.length, 2);
});

test('validation reports invalid trees with paths', () => {
  assert.equal(validateIR(add(num(1), num(2))).ok, true);
  const unknown = validateIR({ type: 'mystery' });
  assert.equal(unknown.ok, false);
  assert.equal(unknown.errors[0].code, 'invalid_ir');
  const badMatrix = validateIR(matrix([[num(1), num(2)], [num(3)]]));
  assert.equal(badMatrix.ok, false);
  assert.match(badMatrix.errors[0].message, /same length/);
  assert.throws(() => canonicalize({ type: 'op', op: '+', args: [num(1)] }), /two operands/);
  assert.throws(() => canonicalize({ type: 'op', op: '%%', args: [num(1), num(2)] }), /Unknown operator/);
  assert.throws(() => canonicalize({ type: 'call', name: 'sin', args: [] }), /expects 1 argument/);
  assert.throws(() => canonicalize({ type: 'call', name: 'nCr', args: [num(1)] }), /expects 2 arguments/);
  assert.throws(() => canonicalize({ type: 'num', value: '1/2' }), /Invalid numeric literal/);
  assert.throws(() => canonicalize(matrix([[]])), /non-empty/);
  assert.throws(() => canonicalize(matrix([[num(1)]], 'curly')), /Unknown matrix fence/);
  assert.throws(() => canonicalize({ type: 'list', items: [] }), /at least one/);
  assert.throws(() => canonicalize(add(list([num(1), num(2)]), num(1))), /cannot be operands/);
  assert.throws(() => canonicalize(neg(relation('=', sym('x'), num(1)))), /unary minus/);
  assert.throws(() => canonicalize(root(relation('=', sym('x'), num(1)))), /Invalid radicand/);
  assert.throws(() => canonicalize(limit(num(1), { variable: 'x', target: num(0), direction: 'up' })), /direction/);
});

test('canonical JSON serialisation is stable and key-sorted', () => {
  const node = add(num(1), mul(num(2), sym('x')));
  const json = serializeIR(node);
  assert.equal(json, '{"args":[{"type":"num","value":"1"},{"args":[{"type":"num","value":"2"},{"name":"x","type":"sym"}],"op":"*","type":"op"}],"op":"+","type":"op"}');
  assert.equal(serializeIR(deserializeIR(json)), json);
  assert.equal(irKey(node), json);
  assert.equal(irEquals(node, add(num('1.0'), mul(num('2.00'), sym('x')))), true);
  assert.equal(irEquals(node, add(num(1), mul(num(2), sym('y')))), false);
  // unknown properties are discarded by canonicalisation
  const withExtra = canonicalize({ type: 'num', value: '2', extra: 1 });
  assert.deepEqual(withExtra, { type: 'num', value: '2' });
});

test('canonical text precedence and re-parse form', () => {
  assert.equal(toCanonicalText(add(mul(num(2), num(3)), num(4))), '2 * 3 + 4');
  assert.equal(toCanonicalText(mul(add(num(2), num(3)), num(4))), '(2 + 3) * 4');
  assert.equal(toCanonicalText(add(num(1), add(num(2), num(3)))), '1 + (2 + 3)');
  assert.equal(toCanonicalText(add(add(num(1), num(2)), num(3))), '1 + 2 + 3');
  assert.equal(toCanonicalText(sub(num(1), sub(num(2), num(3)))), '1 - (2 - 3)');
  assert.equal(toCanonicalText(div(num(1), mul(num(2), num(3)))), '1 / (2 * 3)');
  assert.equal(toCanonicalText(div(mul(num(1), num(2)), num(3))), '1 * 2 / 3');
  assert.equal(toCanonicalText(pow(pow(num(2), num(3)), num(2))), '(2^3)^2');
  assert.equal(toCanonicalText(pow(num(2), pow(num(3), num(2)))), '2^3^2');
  assert.equal(toCanonicalText(neg(pow(sym('x'), num(2)))), '-x^2');
  assert.equal(toCanonicalText(pow(neg(sym('x')), num(2))), '(-x)^2');
  assert.equal(toCanonicalText(pow(num(2), num(-3))), '2^(-3)');
  assert.equal(toCanonicalText(factorial(add(sym('x'), num(1)))), '(x + 1)!');
  assert.equal(toCanonicalText(percent(num(50))), '50%');
  assert.equal(toCanonicalText(degree(num(30))), '30°');
  assert.equal(toCanonicalText(mod(num(17), num(5))), '17 mod 5');
  assert.equal(toCanonicalText(call('sin', [sym('x')])), 'sin(x)');
  assert.equal(toCanonicalText(root(sym('x'))), 'sqrt(x)');
  assert.equal(toCanonicalText(root(sym('x'), num(3))), 'root(x, 3)');
  assert.equal(toCanonicalText(subscript(sym('x'), num(1))), 'sub(x, 1)');
  assert.equal(toCanonicalText(vector([num(1), num(2), num(3)])), '[1, 2, 3]');
  assert.equal(toCanonicalText(matrix([[num(1), num(2)], [num(3), num(4)]], 'paren')), '\\begin{pmatrix}1 & 2 \\\\ 3 & 4\\end{pmatrix}');
  assert.equal(toCanonicalText(matrix([[num(1), num(2)], [num(3), num(4)]], 'bracket')), '[[1, 2], [3, 4]]');
  assert.equal(toCanonicalText(relation('<=', sym('x'), num(2))), 'x <= 2');
  assert.equal(toCanonicalText(relation('!=', sym('a'), sym('b'))), 'a != b');
  assert.equal(toCanonicalText(solution('x', [num(2), num(3)])), 'x = 2, 3');
  assert.equal(toCanonicalText(list([num(1), relation('=', sym('y'), num(2))])), '1, y = 2');
  assert.equal(toCanonicalText(integral(pow(sym('x'), num(2)), { variable: 'x', lower: num(0), upper: num(1) })), '\\int_{0}^{1} {x^2} \\, dx');
  assert.equal(toCanonicalText(sum(sym('k'), { variable: 'k', lower: num(1), upper: sym('n') })), '\\sum_{k=1}^{n} {k}');
  assert.equal(toCanonicalText(product(factorial(sym('k')), { variable: 'k', lower: num(1), upper: sym('n') })), '\\prod_{k=1}^{n} {k!}');
  assert.equal(toCanonicalText(limit(div(call('sin', [sym('x')]), sym('x')), { variable: 'x', target: num(0) })), '\\lim_{x \\to 0} {sin(x) / x}');
  assert.equal(toCanonicalText(limit(div(num(1), sym('x')), { variable: 'x', target: num(0), direction: 'right' })), '\\lim_{x \\to 0^{+}} {1 / x}');
  assert.equal(toCanonicalText(derivative(mul(sym('x'), call('sin', [sym('x')])), { variable: 'x' })), '\\frac{d}{dx} {x * sin(x)}');
  assert.equal(toCanonicalText(derivative(pow(sym('x'), num(3)), { variable: 'x', order: num(2) })), '\\frac{d^{2}}{dx^{2}} {x^3}');
  assert.equal(toCanonicalText(accent('vec', sym('v'))), '\\vec{v}');
  assert.equal(toCanonicalText(overunder('overline', num('0.3'))), '\\overline{0.3}');
  assert.equal(toCanonicalText(chem('2H2 + O2 -> 2H2O')), '\\ce{2H2 + O2 -> 2H2O}');
});

test('IR inspection helpers and precedence table', () => {
  const tree = add(mul(num(2), sym('x')), factorial(num(3)));
  const seen = [];
  walkIR(tree, (node) => { seen.push(node.type); });
  assert.deepEqual(seen, ['op', 'op', 'num', 'sym', 'factorial', 'num']);
  assert.equal(irChildren(tree).length, 2);
  assert.equal(precedenceOf(num('-1')), 4);
  assert.equal(precedenceOf(num('1')), 7);
  assert.equal(precedenceOf(pow(sym('x'), num(2))), 5);
  assert.equal(precedenceOf(relation('=', sym('x'), num(1))), 1);
  assert.equal(precedenceOf(pow(sym('x'), num(2))), 5);
  assert.equal(precedenceOf(subscript(sym('x'), num(1))), 6);
  // walking can skip children
  let count = 0;
  walkIR(tree, (node) => { count += 1; if (node.type === 'op') return false; });
  assert.equal(count, 1);
});
