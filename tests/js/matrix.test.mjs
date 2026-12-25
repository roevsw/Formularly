import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import * as M from '../../app/js/core/matrix.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const FIXTURE = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/matrix_parity.json'), 'utf8'));

function closeNum(a, b, tol = 1e-9) {
  return Math.abs(a - b) <= tol * Math.max(1, Math.abs(a), Math.abs(b));
}

function closePair(a, b, tol = 1e-9) {
  return closeNum(a.re, b.re, tol) && closeNum(a.im, b.im, tol);
}

function parseScalarOrThrow(text) {
  return M.parseScalar(String(text));
}

function expectError(fn, code) {
  assert.throws(fn, err => {
    assert.ok(err instanceof M.MatrixError, `expected MatrixError, got ${err && err.name}: ${err && err.message}`);
    assert.equal(err.code, code, `expected code ${code}, got ${err.code} (${err.message})`);
    return true;
  });
}

// ---------------------------------------------------------------------------
// Shared fixture checks
// ---------------------------------------------------------------------------

test('shared scalar fixture', () => {
  for (const c of FIXTURE.scalar) {
    const v = M.parseScalar(c.expr, { angleMode: c.angleMode || 'rad' });
    assert.equal(M.formatScalar(v), c.exact, c.expr);
    assert.equal(M.formatScalar(v, { format: 'decimal', digits: 10 }), c.decimal, c.expr);
    assert.equal(M.scalarToLatex(v), c.latex, c.expr);
    assert.equal(M.scalarIsExact(v), c.exactFlag, c.expr);
  }
});

test('shared approximate scalar fixture', () => {
  for (const c of FIXTURE.scalar_approx) {
    const v = M.parseScalar(c.expr, { angleMode: c.angleMode || 'rad' });
    const got = M.scalarToNumber(v);
    assert.ok(closePair(got, { re: c.re, im: c.im }, c.tolerance || 1e-9), `${c.expr}: ${JSON.stringify(got)} vs ${JSON.stringify([c.re, c.im])}`);
  }
});

test('shared matrix and vector parsing fixture', () => {
  for (const c of FIXTURE.parse_matrix) {
    const A = M.parseMatrix(c.input);
    assert.deepEqual(A.toArray(), c.array, c.input);
    assert.equal(A.toLatex(), c.latex, c.input);
  }
  for (const c of FIXTURE.parse_vector) {
    assert.deepEqual(M.parseVector(c.input).map(v => M.formatScalar(v)), c.components, c.input);
  }
});

function sanitizeSteps(steps) {
  return steps.map(s => (s && typeof s.detail === 'string' ? { ...s, detail: s.detail.replace(/R\d+/g, 'R#') } : s));
}

test('shared matrix operation fixture', () => {
  for (const c of FIXTURE.matrix_ops) {
    const out = M.matrixOperations(c.args);
    assert.equal(out.ok, true, c.name);
    for (const [key, expected] of Object.entries(c.expect)) {
      const actual = key === 'steps' ? sanitizeSteps(out[key]) : out[key];
      assert.deepEqual(actual, expected, `${c.name}: field ${key}`);
    }
    assert.doesNotThrow(() => JSON.stringify(out), c.name);
  }
});

test('shared approximate eigenvalue fixture', () => {
  for (const c of FIXTURE.matrix_ops_approx_eigenvalues) {
    const out = M.matrixOperations(c.args);
    assert.equal(out.ok, true, c.name);
    const items = out.result;
    const n = c.args.matrix.length;
    assert.equal(items.reduce((a, it) => a + it.multiplicity, 0), n, c.name);
    assert.equal(items.length, c.values.length, c.name);
    items.forEach((it, idx) => {
      const got = M.scalarToNumber(M.parseScalar(it.value));
      const exp = { re: c.values[idx][0], im: c.values[idx][1] };
      assert.ok(closePair(got, exp, c.tolerance || 1e-7), `${c.name} eigenvalue ${idx}: ${JSON.stringify(got)} vs ${JSON.stringify(exp)}`);
    });
  }
});

test('shared eigenvector verification fixture', () => {
  for (const c of FIXTURE.matrix_ops_verify_eigenvectors) {
    const A = M.parseMatrix(c.args.matrix);
    const out = M.matrixOperations(c.args);
    assert.equal(out.ok, true, c.name);
    assert.equal(out.result.reduce((a, it) => a + it.multiplicity, 0), A.rows, c.name);
    for (const item of out.result) {
      const lambda = M.parseScalar(item.eigenvalue);
      assert.ok(item.vectors.length >= 1, `${c.name}: no eigenvector for ${item.eigenvalue}`);
      assert.ok(item.vectors.length <= item.multiplicity, `${c.name}: too many eigenvectors for ${item.eigenvalue}`);
      for (const vec of item.vectors) {
        const v = M.parseMatrix(vec);
        const Av = M.multiply(A, v);
        const lv = M.scale(v, lambda);
        for (let i = 0; i < A.rows; i++) {
          const left = M.scalarToNumber(Av.get(i, 0));
          const right = M.scalarToNumber(lv.get(i, 0));
          assert.ok(closePair(left, right, c.tolerance || 1e-7), `${c.name}: A v != λ v for ${item.eigenvalue}`);
        }
      }
    }
  }
});

test('shared vector operation fixture', () => {
  for (const c of FIXTURE.vector_ops) {
    const out = M.vectorOperations(c.args);
    assert.equal(out.ok, true, c.name);
    for (const [key, expected] of Object.entries(c.expect)) {
      assert.deepEqual(out[key], expected, `${c.name}: field ${key}`);
    }
    assert.doesNotThrow(() => JSON.stringify(out), c.name);
  }
});

test('shared approximate vector fixture', () => {
  for (const c of FIXTURE.vector_ops_approx) {
    const out = M.vectorOperations(c.args);
    const got = out.result;
    const exp = c.expected_result;
    if (Array.isArray(exp)) {
      assert.equal(got.length, exp.length, c.name);
      for (let i = 0; i < exp.length; i++) {
        const a = M.scalarToNumber(M.parseScalar(got[i]));
        const b = M.scalarToNumber(M.parseScalar(exp[i]));
        assert.ok(closePair(a, b, 1e-9), `${c.name}: component ${i}`);
      }
    } else {
      const a = M.scalarToNumber(M.parseScalar(got));
      const b = M.scalarToNumber(M.parseScalar(exp));
      assert.ok(closePair(a, b, 1e-9), c.name);
    }
  }
});

test('shared error fixture', () => {
  for (const c of FIXTURE.errors) {
    if (c.kind === 'matrix_ops') {
      expectError(() => M.matrixOperations(c.args), c.code);
    } else if (c.kind === 'parse_matrix') {
      expectError(() => M.parseMatrix(c.input), c.code);
    } else if (c.kind === 'parse_vector') {
      expectError(() => M.parseVector(c.input), c.code);
    } else if (c.kind === 'parse_vector_matrix') {
      expectError(() => M.parseVector(M.parseMatrix(c.matrix)), c.code);
    } else if (c.kind === 'scalar') {
      expectError(() => M.parseScalar(c.expr, { angleMode: c.angleMode || 'rad' }), c.code);
    } else if (c.kind === 'vector_ops') {
      expectError(() => M.vectorOperations(c.args), c.code);
    } else {
      assert.fail(`unknown error kind ${c.kind}`);
    }
  }
});

test('shared editor bridge fixture', () => {
  for (const c of FIXTURE.editor_roundtrip) {
    const A = M.parseMatrix(c.matrix);
    const ast = M.toEditorAst(A);
    assert.deepEqual(ast, c.expected_ast);
    assert.equal(ast.type, 'matrix');
    const back = M.fromEditorAst({ type: 'math', children: [ast] });
    assert.deepEqual(back.toArray(), c.expected_array);
    assert.equal(M.toEditorDocument(A).type, c.document_type);
  }
  for (const c of FIXTURE.editor_ast_parse) {
    const A = M.fromEditorAst(c.ast);
    assert.deepEqual(A.toArray(), c.expected_array, c.name);
  }
});

// ---------------------------------------------------------------------------
// Exact scalar arithmetic
// ---------------------------------------------------------------------------

test('exact rational arithmetic and decimal handling', () => {
  const sum = M.parseScalar('0.1+0.2');
  assert.ok(sum instanceof M.Rational);
  assert.equal(sum.toString(), '3/10');
  assert.equal(M.formatScalar(sum, { format: 'decimal' }), '0.3');
  assert.equal(M.parseScalar('1/3+1/6').toString(), '1/2');
  assert.equal(M.parseScalar('1/3').toDecimal(10), '0.3333333333');
  assert.equal(M.parseScalar('2/3').toDecimal(10), '0.6666666667');
  assert.equal(M.parseScalar('1/8').toDecimal(3), '0.125');
  assert.equal(M.parseScalar('1/8').toDecimal(2), '0.13');
  assert.equal(M.parseScalar('-1/8').toDecimal(2), '-0.13');
  assert.equal(M.parseScalar('1e-3').toString(), '1/1000');
  assert.equal(M.parseScalar('1.25e2').toString(), '125');
  assert.equal(M.parseScalar('.5').toString(), '1/2');
  assert.equal(M.parseScalar('5.').toString(), '5');
  assert.equal(new M.Rational(6n, -4n).toString(), '-3/2');
  assert.equal(new M.Rational(0n, 7n).toString(), '0');
  assert.equal(M.Rational.parse('-3/9').toString(), '-1/3');
  assert.equal(M.parseScalar('2^100').toString(), '1267650600228229401496703205376');
  assert.equal(M.parseScalar('1/3 + 1/6').toLatex(), '\\frac{1}{2}');
  assert.equal(M.parseScalar('-3/2').toLatex(), '-\\frac{3}{2}');
  expectError(() => M.parseScalar('1/0'), 'division_by_zero');
  expectError(() => new M.Rational(1n, 0n), 'division_by_zero');
  expectError(() => M.parseScalar('1e999999'), 'parse_error');
});

test('exact complex rational arithmetic', () => {
  assert.equal(M.parseScalar('(1+2i)(3-i)').toString(), '5 + 5i');
  assert.equal(M.parseScalar('sqrt(-4)').toString(), '2i');
  assert.equal(M.parseScalar('sqrt(-4)').toLatex(), '2i');
  assert.equal(M.parseScalar('(3+4i)/(1-2i)').toString(), '-1 + 2i');
  assert.equal(M.parseScalar('abs(3+4i)').toString(), '5');
  assert.equal(M.parseScalar('abs(1+i)').toString(), M.formatScalar(M.parseScalar('sqrt(2)')));
  assert.equal(M.parseScalar('conj(2-3i)').toString(), '2 + 3i');
  assert.equal(M.parseScalar('(1+i)^4').toString(), '-4');
  assert.equal(M.parseScalar('1/(1+i)').toString(), '1/2 - 1/2i');
  assert.equal(M.parseScalar('i^2').toString(), '-1');
  assert.equal(M.parseScalar('sqrt(3+4i)').toString(), '2 + i');
  assert.equal(M.parseScalar('sqrt(3-4i)').toString(), '2 - i');
  assert.equal(M.parseScalar('sqrt(-3+4i)').toString(), '1 + 2i');
  assert.equal(M.parseScalar('sqrt(-3-4i)').toString(), '1 - 2i');
  assert.equal(M.parseScalar('8^(2/3)').toString(), '4');
  assert.equal(M.parseScalar('(-8)^(1/3)').toString(), '-2');
  assert.ok(M.parseScalar('(1+2i)') instanceof M.ComplexRational);
});

test('scalar parser precedence, unicode, LaTeX and variables', () => {
  assert.equal(M.parseScalar('-2^2').toString(), '-4');
  assert.equal(M.parseScalar('2^-3').toString(), '1/8');
  assert.equal(M.parseScalar('2^3^2').toString(), '512');
  assert.equal(M.parseScalar('2(3+4)').toString(), '14');
  assert.equal(M.parseScalar('(1+2)(3+4)').toString(), '21');
  assert.equal(M.parseScalar('2pi').toString(), M.formatScalar(M.parseScalar('2*pi')));
  assert.equal(M.parseScalar('3!^2').toString(), '36');
  assert.equal(M.parseScalar('50%').toString(), '1/2');
  assert.equal(M.parseScalar('|-5|').toString(), '5');
  assert.equal(M.parseScalar('√16 + ∛27').toString(), '7');
  assert.equal(M.parseScalar('2²+3³').toString(), '31');
  assert.equal(M.parseScalar('\\frac{1}{2}+\\frac{1}{3}').toString(), '5/6');
  assert.equal(M.parseScalar('\\sqrt{16}+\\sqrt[3]{8}').toString(), '6');
  assert.equal(M.parseScalar('2a+1', { vars: { a: 3 } }).toString(), '7');
  assert.equal(M.parseScalar('sin 30', { angleMode: 'deg' }).toString(), '1/2');
  assert.ok(M.scalarApproxEquals(M.parseScalar('sin(30°)'), M.parseScalar('1/2')));
  assert.equal(M.parseScalar('sin(100)', { angleMode: 'grad' }).toString(), '1');
  assert.equal(M.parseScalar('asin(1/2)', { angleMode: 'deg' }).toString(), '30');
  assert.equal(M.parseScalar('log(8,2)').toString(), '3');
  assert.equal(M.parseScalar('log2(1024)').toString(), '10');
  assert.equal(M.parseScalar('ln(e^2)').toString(), '2');
  assert.equal(M.parseScalar('gcd(48,180)').toString(), '12');
  assert.equal(M.parseScalar('lcm(12,18)').toString(), '36');
  assert.equal(M.parseScalar('mod(-1,5)').toString(), '4');
  assert.equal(M.parseScalar('round(-2.5)').toString(), '-3');
  assert.equal(M.parseScalar('floor(-3/2)').toString(), '-2');
  assert.equal(M.parseScalar('ceil(-3/2)').toString(), '-1');
  assert.equal(M.parseScalar('min(3,1,2)').toString(), '1');
  expectError(() => M.parseScalar('x+1'), 'parse_error');
  expectError(() => M.parseScalar('foo(1)'), 'parse_error');
  expectError(() => M.parseScalar('sin()'), 'arity_error');
  expectError(() => M.parseScalar('tan(90)', { angleMode: 'deg' }), 'domain_error');
  expectError(() => M.parseScalar('log(0)'), 'domain_error');
  expectError(() => M.parseScalar('(-1)!'), 'domain_error');
  try {
    M.parseScalar('1 + @');
    assert.fail('expected parse error');
  } catch (e) {
    assert.ok(e instanceof M.MatrixError);
    assert.equal(typeof e.position, 'number');
    assert.match(e.message, /position/);
  }
});

test('number formatting modes', () => {
  assert.equal(M.formatScalar(M.parseScalar('12345.6789'), { format: 'decimal', digits: 2 }), '12345.68');
  const approxNum = new M.Approx(12345.6789, 0);
  assert.equal(M.formatScalar(approxNum, { format: 'decimal', digits: 6 }), '12345.7');
  assert.equal(M.formatScalar(approxNum, { format: 'decimal', digits: 6, numberFormat: 'scientific' }), '1.23457e+4');
  assert.equal(M.formatScalar(approxNum, { format: 'decimal', digits: 6, numberFormat: 'engineering' }), '12.3457e+3');
  assert.equal(M.formatScalar(new M.Approx(0.0001234, 0), { format: 'decimal', digits: 4 }), '0.0001234');
  assert.equal(M.formatScalar(new M.Approx(0.00001234, 0), { format: 'decimal', digits: 4 }), '1.234e-5');
  const approx = new M.Approx(1.5, 2);
  assert.equal(approx.toString(), '1.5 + 2i');
  assert.equal(new M.Approx(0, -1).toString(), '-i');
  assert.equal(new M.Approx(0, 1).toString(), 'i');
  assert.equal(new M.Approx(-2, 0).toLatex(), '-2');
});

// ---------------------------------------------------------------------------
// Matrix parsing and class API
// ---------------------------------------------------------------------------

test('matrix parsing edge cases', () => {
  assert.deepEqual(M.parseMatrix('[[1,2],[3,4]]').toArray({ raw: false }), [['1', '2'], ['3', '4']]);
  assert.deepEqual(M.parseMatrix([[1, '1/2'], ['-3', '0.25']]).toArray(), [['1', '1/2'], ['-3', '1/4']]);
  assert.deepEqual(M.parseMatrix({ rows: [[1, 2], [3, 4]] }).toArray(), [['1', '2'], ['3', '4']]);
  assert.deepEqual(M.parseMatrix({ matrix: [[1], [2]] }).toArray(), [['1'], ['2']]);
  const nested = M.parseMatrix('\\left(\\begin{smallmatrix} 1 & 2 \\\\ 3 & 4 \\end{smallmatrix}\\right)');
  assert.deepEqual(nested.toArray(), [['1', '2'], ['3', '4']]);
  assert.deepEqual(M.parseMatrix('1 & 2 \\\\ 3 & 4').toArray(), [['1', '2'], ['3', '4']]);
  assert.deepEqual(M.parseMatrix('\\begin{pmatrix} 1 \\\\ 2 \\\\ 3 \\end{pmatrix}').shape, [3, 1]);
  assert.deepEqual(M.parseMatrix('[[1,2],[3,4]]', { angleMode: 'deg' }).toArray(), [['1', '2'], ['3', '4']]);
  expectError(() => M.parseMatrix(''), 'parse_error');
  expectError(() => M.parseMatrix('[[1,2],[3]]'), 'dimension_error');
  expectError(() => M.parseMatrix('[[1,2],[3,foo]]'), 'parse_error');
  const e = new M.Matrix([[1, 2], [3, 4]]);
  assert.deepEqual(e.toArray({ raw: true })[0].map(v => v.toString()), ['1', '2']);
  assert.equal(e.rows, 2);
  assert.equal(e.cols, 2);
  assert.deepEqual(e.shape, [2, 2]);
  assert.equal(e.get(1, 0).toString(), '3');
  assert.throws(() => e.get(2, 0), M.MatrixError);
  e.set(0, 0, '1/2');
  assert.equal(e.get(0, 0).toString(), '1/2');
  assert.equal(e.toString(), '[[1/2, 2], [3, 4]]');
  assert.equal(e.clone().equals([[ '1/2', 2], [3, 4]]), true);
  assert.equal(e.toJSON()[0][0], '1/2');
});

test('matrix constructors and predicates', () => {
  assert.equal(M.identity(3).isIdentity(), true);
  assert.equal(M.zeros(2, 3).isZero(), true);
  assert.equal(M.ones(2, 2).isZero(), false);
  assert.deepEqual(M.diagonal([1, '1/2', 3]).toArray(), [['1', '0', '0'], ['0', '1/2', '0'], ['0', '0', '3']]);
  assert.deepEqual(M.vectorToMatrix([1, 2, 3]).toArray(), [['1'], ['2'], ['3']]);
  assert.deepEqual(M.vectorToMatrix([1, 2, 3], { column: false }).toArray(), [['1', '2', '3']]);
  assert.equal(M.parseMatrix([[1, 2], [2, 1]]).isSymmetric(), true);
  assert.equal(M.parseMatrix([[1, 2], [3, 1]]).isSymmetric(), false);
  assert.equal(M.parseMatrix([[1, 2]]).isVector(), true);
  assert.equal(M.parseMatrix([[1, 2], [3, 4]]).isVector(), false);
  assert.equal(M.parseMatrix([[1, 2], [3, 4]]).isSquare(), true);
  assert.equal(M.parseMatrix([[1, 2, 3]]).isSquare(), false);
});

// ---------------------------------------------------------------------------
// Matrix operations and algebraic properties
// ---------------------------------------------------------------------------

function referenceDet(rows) {
  const A = rows.map(row => row.map(v => M.parseScalar(v)));
  const n = A.length;
  if (n === 1) return A[0][0];
  let acc = new M.Rational(0n, 1n);
  for (let col = 0; col < n; col++) {
    if (M.scalarIsZero(A[0][col])) continue;
    const minor = [];
    for (let i = 1; i < n; i++) minor.push(A[i].filter((_, j) => j !== col));
    const term = M.scalarMul(A[0][col], referenceDet(minor));
    acc = col % 2 === 0 ? M.scalarAdd(acc, term) : M.scalarSub(acc, term);
  }
  return acc;
}

test('documented matrix operations and step traces', () => {
  const det = M.matrixOperations({ operation: 'determinant', matrix: [[1, 2], [3, 4]] });
  assert.equal(det.value, '-2');
  assert.equal(det.result, '-2');
  assert.equal(det.summary, 'det(A) = -2');
  assert.equal(det.steps[0].rule, 'Determinant');
  const inv = M.matrixOperations({ operation: 'inverse', matrix: [[1, 2], [3, 4]] });
  assert.match(inv.result_latex, /\\frac\{3\}\{2\}/);
  assert.equal(inv.determinant, '-2');
  const rref = M.matrixOperations({ operation: 'rref', matrix: [[1, 2], [3, 4]] });
  assert.deepEqual(rref.pivots, [1, 2]);
  assert.equal(rref.steps[rref.steps.length - 1].rule, 'Reduced row-echelon form');
  assert.ok(rref.steps.some(s => s.rule === 'Eliminate column'));
  const mul = M.matrixOperations({ operation: 'multiply', matrix: [[1, 2], [3, 4]], b: [[5, 6], [7, 8]] });
  assert.deepEqual(mul.result, [['19', '22'], ['43', '50']]);
  const eig = M.matrixOperations({ operation: 'eigenvalues', matrix: [[2, 1], [1, 2]] });
  assert.deepEqual(eig.result.map(x => x.value), ['1', '3']);
  assert.equal(eig.exact, true);
  const sol = M.matrixOperations({ operation: 'solve', matrix: [[2, 1], [1, 3]], b: [5, 10] });
  assert.deepEqual(sol.result, [['1'], ['3']]);
  const rank = M.matrixOperations({ operation: 'rank', matrix: [[1, 2, 3], [2, 4, 6]] });
  assert.equal(rank.value, '1');
  const tr = M.matrixOperations({ operation: 'trace', matrix: [[1, 2], [3, 4]] });
  assert.equal(tr.value, '5');
  const safe = M.matrixOperationsSafe({ operation: 'inverse', matrix: [[1, 2], [2, 4]] });
  assert.equal(safe.ok, false);
  assert.equal(safe.code, 'singular_matrix');
  assert.match(safe.error, /singular/);
});

test('system of equations acceptance examples', () => {
  const sol = M.solveLinear([[2, 1], [1, -1]], [5, 1]);
  assert.equal(sol.status, 'unique');
  assert.deepEqual(sol.solution.toArray(), [['2'], ['1']]);
  const under = M.solveLinear([[1, 2, 3], [4, 5, 6]], [1, 2]);
  assert.equal(under.status, 'infinite');
  assert.deepEqual(under.particular.toArray(), [['-1/3'], ['2/3'], ['0']]);
  assert.equal(under.nullspace.length, 1);
  const inc = M.solveLinear([[1, 1], [1, 1]], [1, 2]);
  assert.equal(inc.status, 'inconsistent');
  assert.equal(inc.consistent, false);
  expectError(() => M.solve([[1, 1], [1, 1]], [1, 2]), 'inconsistent_system');
  expectError(() => M.solve([[1, 2, 3], [4, 5, 6]], [1, 2]), 'infinite_solutions');
});

test('eigenvalues and eigenvectors: exact, complex, repeated, defective and numerical', () => {
  const rot = M.eigenvalues([[0, -1], [1, 0]]);
  assert.deepEqual(rot.map(x => [M.formatScalar(x.value), x.multiplicity, x.exact]), [['-i', 1, true], ['i', 1, true]]);
  const vecRot = M.eigenvectors([[0, -1], [1, 0]]);
  assert.deepEqual(vecRot[0].vectors[0].toArray(), [['-i'], ['1']]);
  assert.deepEqual(vecRot[1].vectors[0].toArray(), [['i'], ['1']]);
  const def = M.eigenvalues([[1, 1], [0, 1]]);
  assert.deepEqual(def.map(x => [M.formatScalar(x.value), x.multiplicity]), [['1', 2]]);
  const defVec = M.eigenvectors([[1, 1], [0, 1]]);
  assert.equal(defVec[0].vectors.length, 1);
  const diag = M.eigenvectors([[2, 0, 0], [0, 2, 0], [0, 0, 3]]);
  assert.equal(diag[0].multiplicity, 2);
  assert.equal(diag[0].vectors.length, 2);
  const approx = M.eigenvalues([[1, 2], [3, 4]]);
  assert.equal(approx.every(x => !x.exact), true);
  const sum = approx.reduce((a, x) => a + M.scalarToNumber(x.value).re, 0);
  assert.ok(closeNum(sum, 5, 1e-9));
  const prod = approx.reduce((a, x) => a * M.scalarToNumber(x.value).re, 1);
  assert.ok(closeNum(prod, -2, 1e-8));
  // Cayley-Hamilton for a symbolic-friendly integer matrix.
  const A = M.parseMatrix([[2, -1, 0], [1, 3, 1], [0, 1, 2]]);
  const cp = M.charpoly(A);
  let acc = M.zeros(3, 3);
  for (let i = 0; i < cp.coefficients.length; i++) {
    const power = cp.coefficients.length - 1 - i;
    acc = M.add(acc, M.scale(M.power(A, power), cp.coefficients[i]));
  }
  assert.equal(acc.isZero(), true);
});

test('vector operations and algebraic identities', () => {
  const u = [1, 2, 3];
  const v = [4, 5, 6];
  assert.equal(M.dot(u, v).toString(), '32');
  assert.deepEqual(M.cross(u, v).map(x => x.toString()), ['-3', '6', '-3']);
  assert.deepEqual(M.cross(v, u).map(x => x.toString()), ['3', '-6', '3']);
  assert.equal(M.norm([3, 4]).toString(), '5');
  assert.equal(M.formatScalar(M.norm([1, 1])), M.formatScalar(M.parseScalar('sqrt(2)')));
  assert.equal(M.angle([1, 0], [0, 1], { unit: 'deg' }).toString(), '90');
  assert.equal(M.angle([1, 0], [1, 1], { unit: 'deg' }).toString(), '45');
  assert.equal(M.angle([1, 0], [-1, 0], { unit: 'deg' }).toString(), '180');
  assert.equal(M.dot(M.unitVector([3, 4]), [3, 4]).toString(), '5');
  const p = M.projection([3, 4], [1, 0]);
  const r = M.rejection([3, 4], [1, 0]);
  assert.deepEqual(M.vectorAdd(p, r).map(x => x.toString()), ['3', '4']);
  assert.equal(M.areOrthogonal([1, 0], [0, 1]), true);
  assert.equal(M.areOrthogonal([1, 1], [1, 0]), false);
  assert.equal(M.areParallel([1, 2], [2, 4]), true);
  assert.equal(M.areParallel([1, 2], [2, 5]), false);
  assert.equal(M.scalarTriple([1, 0, 0], [0, 1, 0], [0, 0, 1]).toString(), '1');
  assert.equal(M.distance([1, 2, 3], [4, 6, 8]).toString(), M.formatScalar(M.parseScalar('sqrt(50)')));
  expectError(() => M.cross([1, 2], [3, 4]), 'dimension_error');
  expectError(() => M.unitVector([0, 0]), 'domain_error');
  expectError(() => M.angle([0, 0], [1, 0]), 'domain_error');
  const vo = M.vectorOperations({ operation: 'cross', a: [1, 0, 0], b: [0, 1, 0] });
  assert.deepEqual(vo.result, ['0', '0', '1']);
  assert.equal(vo.result_latex, '\\begin{pmatrix} 0 \\\\ 0 \\\\ 1 \\end{pmatrix}');
  assert.equal(vo.exact, true);
  assert.equal(M.vectorOperations({ operation: 'norm', a: [1, 1] }).exact, false);
  const safe = M.vectorOperationsSafe({ operation: 'dot', a: [1, 2] });
  assert.equal(safe.ok, false);
  assert.equal(safe.code, 'missing_argument');
});

test('randomised exact identities', () => {
  let seed = 20240607;
  const rnd = () => {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff;
    return seed;
  };
  const randInt = (lo, hi) => lo + (rnd() % (hi - lo + 1));
  const randMatrix = (n, lo = -4, hi = 4) => Array.from({ length: n }, () => Array.from({ length: n }, () => randInt(lo, hi)));
  for (let trial = 0; trial < 20; trial++) {
    const n = 2 + (trial % 3);
    const A = M.parseMatrix(randMatrix(n));
    const B = M.parseMatrix(randMatrix(n));
    assert.equal(M.determinant(A).toString(), referenceDet(A.toArray()).toString(), `det ref ${trial}`);
    assert.equal(M.determinant(M.multiply(A, B)).toString(), M.scalarMul(M.determinant(A), M.determinant(B)).toString(), `det product ${trial}`);
    assert.deepEqual(M.transpose(M.multiply(A, B)).toArray(), M.multiply(M.transpose(B), M.transpose(A)).toArray());
    assert.deepEqual(M.rref(M.rref(A)).toArray(), M.rref(A).toArray());
    assert.equal(M.rank(A), M.rank(M.transpose(A)));
    const detA = M.determinant(A);
    const adjA = M.adjugate(A);
    assert.deepEqual(M.multiply(A, adjA).toArray(), M.scale(M.identity(n), detA).toArray());
    assert.deepEqual(M.multiply(adjA, A).toArray(), M.scale(M.identity(n), detA).toArray());
    if (!M.scalarIsZero(detA)) {
      const invA = M.inverse(A);
      assert.deepEqual(M.multiply(A, invA).toArray(), M.identity(n).toArray());
      assert.deepEqual(M.multiply(invA, A).toArray(), M.identity(n).toArray());
      assert.deepEqual(M.power(A, 3).toArray(), M.multiply(M.multiply(A, A), A).toArray());
      assert.deepEqual(M.multiply(M.power(A, 2), M.power(A, 3)).toArray(), M.power(A, 5).toArray());
    }
    const basis = M.nullspace(A);
    assert.equal(basis.length, n - M.rank(A));
    for (const v of basis) assert.equal(M.multiply(A, v).isZero(), true);
    const cp = M.charpoly(A);
    let acc = M.zeros(n, n);
    for (let i = 0; i < cp.coefficients.length; i++) {
      const power = cp.coefficients.length - 1 - i;
      acc = M.add(acc, M.scale(M.power(A, power), cp.coefficients[i]));
    }
    assert.equal(acc.isZero(), true, `Cayley-Hamilton ${trial}`);
    // Solve A x = b whenever A is invertible.
    if (!M.scalarIsZero(detA)) {
      const b = randMatrix(n).map(row => row[0]);
      const sol = M.solveLinear(A, b);
      assert.equal(sol.status, 'unique');
      const x = sol.solution;
      const lhs = M.multiply(A, x).toArray({ raw: true });
      for (let i = 0; i < n; i++) assert.equal(M.scalarEqualsExact(lhs[i][0], M.parseScalar(b[i])), true);
    }
  }
});

test('performance smoke test for medium matrices', () => {
  const n = 18;
  const A = M.parseMatrix(Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => ((i + j) % 5) - 2)));
  const start = Date.now();
  const B = M.multiply(A, A);
  const det = M.determinant(A);
  const R = M.rref(A);
  const elapsed = Date.now() - start;
  assert.equal(B.rows, n);
  assert.equal(R.rows, n);
  assert.ok(det !== null);
  assert.ok(elapsed < 8000, `medium matrix operations took ${elapsed} ms`);
});

// ---------------------------------------------------------------------------
// Editor AST bridge and source constraints
// ---------------------------------------------------------------------------

test('editor AST bridge structure and errors', () => {
  const node = M.toEditorAst([[1, '1/2'], ['-2', '3-4i']]);
  assert.equal(node.type, 'matrix');
  assert.equal(node.props.align, 'c');
  assert.equal(node.props.fence, 'paren');
  assert.equal(node.rows[0].cells[1][0].template, 'frac');
  const doc = M.toEditorDocument('[[1,2],[3,4]]', { style: 'inline', fence: 'bracket' });
  assert.equal(doc.type, 'math');
  assert.equal(doc.style, 'inline');
  assert.equal(doc.children[0].props.fence, 'bracket');
  const vec = M.vectorToEditorAst([1, 2, 3]);
  assert.equal(vec.rows.length, 3);
  assert.deepEqual(M.fromEditorAst({ type: 'math', children: [vec] }).toArray(), [['1'], ['2'], ['3']]);
  assert.equal(M.fromEditorAst(vec, {}).cols, 1);
  expectError(() => M.fromEditorAst({ type: 'math', children: [] }), 'parse_error');
});

test('module source has no dynamic evaluation or external imports', () => {
  const src = fs.readFileSync(path.join(ROOT, 'app/js/core/matrix.js'), 'utf8');
  assert.equal(/\beval\s*\(/.test(src), false, 'eval must not be used');
  assert.equal(/new\s+Function\s*\(/.test(src), false, 'Function constructor must not be used');
  assert.equal(/^\s*import\s+/m.test(src), false, 'matrix.js must be dependency-free');
  assert.equal(/require\s*\(/.test(src), false, 'CommonJS require must not be used');
});

test('editor AST compatibility with app/js/core/ast.js when available', async () => {
  const astPath = path.join(ROOT, 'app/js/core/ast.js');
  if (!fs.existsSync(astPath)) return; // standalone package layout
  const A = await import(pathToFileURL(astPath).href);
  const latexPath = path.join(ROOT, 'app/js/core/latex.js');
  const { toLatex, parseLatex } = await import(pathToFileURL(latexPath).href);
  const matrix = M.parseMatrix([[1, '1/2', '-2'], ['3', '1+2i', '3/4']]);
  const doc = A.createMath([M.toEditorAst(matrix)]);
  const latex = toLatex(doc);
  assert.match(latex, /^\\begin\{pmatrix\}/);
  const reparsed = parseLatex(latex).doc;
  assert.deepEqual(M.fromEditorAst(reparsed).toArray(), matrix.toArray());
  const fromEditor = parseLatex('\\begin{pmatrix} \\frac{1}{3} & 2^{3} \\\\ \\sqrt{4} & -5 \\end{pmatrix}').doc;
  assert.deepEqual(M.fromEditorAst(fromEditor).toArray(), [['1/3', '8'], ['2', '-5']]);
});
