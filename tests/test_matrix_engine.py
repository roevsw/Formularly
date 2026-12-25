"""Unit tests for equation_editor.matrix_engine (run with python3 -m unittest)."""
from __future__ import annotations

import json
import math
import random
import re
import sys
import time
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import matrix_engine as M  # noqa: E402

HERE = Path(__file__).resolve().parent
FIXTURE = json.loads((HERE / 'fixtures' / 'matrix_parity.json').read_text(encoding='utf-8'))


def close_num(a: float, b: float, tol: float = 1e-9) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def close_pair(a, b, tol: float = 1e-9) -> bool:
    return close_num(a[0], b[0], tol) and close_num(a[1], b[1], tol)


class ParityFixtureTests(unittest.TestCase):
    """Both engines must satisfy the same shared fixture file."""

    def test_scalar_fixture(self):
        for c in FIXTURE['scalar']:
            with self.subTest(expr=c['expr']):
                v = M.parse_scalar(c['expr'], {'angleMode': c.get('angleMode', 'rad')})
                self.assertEqual(M.format_scalar(v), c['exact'])
                self.assertEqual(M.format_scalar(v, 'decimal', 10), c['decimal'])
                self.assertEqual(M.scalar_to_latex(v), c['latex'])
                self.assertEqual(M.is_exact_scalar(v), c['exactFlag'])

    def test_approximate_scalar_fixture(self):
        for c in FIXTURE['scalar_approx']:
            with self.subTest(expr=c['expr']):
                v = M.parse_scalar(c['expr'], {'angleMode': c.get('angleMode', 'rad')})
                got = M.scalar_to_number(v)
                self.assertTrue(close_pair(got, (c['re'], c['im']), c.get('tolerance', 1e-9)), (got, c))

    def test_parse_matrix_and_vector_fixture(self):
        for c in FIXTURE['parse_matrix']:
            with self.subTest(input=c['input']):
                A = M.parse_matrix(c['input'])
                self.assertEqual(A.to_array(), c['array'])
                self.assertEqual(A.to_latex(), c['latex'])
        for c in FIXTURE['parse_vector']:
            with self.subTest(input=c['input']):
                self.assertEqual([M.format_scalar(v) for v in M.parse_vector(c['input'])], c['components'])

    def test_matrix_operation_fixture(self):
        for c in FIXTURE['matrix_ops']:
            with self.subTest(case=c['name']):
                out = M.matrix_operations_tool(c['args'])
                self.assertTrue(out['ok'])
                for key, expected in c['expect'].items():
                    actual = out[key]
                    if key == 'steps':
                        actual = [
                            {**st, 'detail': re.sub(r'R\d+', 'R#', st['detail'])} if isinstance(st, dict) and 'detail' in st else st
                            for st in actual
                        ]
                    self.assertEqual(actual, expected, f'{c["name"]}: field {key}')
                json.dumps(out)

    def test_approximate_eigenvalue_fixture(self):
        for c in FIXTURE['matrix_ops_approx_eigenvalues']:
            with self.subTest(case=c['name']):
                out = M.matrix_operations_tool(c['args'])
                items = out['result']
                self.assertEqual(sum(it['multiplicity'] for it in items), c['multiplicity_sum'])
                self.assertEqual(len(items), len(c['values']))
                for it, exp in zip(items, c['values']):
                    got = M.scalar_to_number(M.parse_scalar(it['value']))
                    self.assertTrue(close_pair(got, exp, c.get('tolerance', 1e-7)), (got, exp))

    def test_verify_eigenvectors_fixture(self):
        for c in FIXTURE['matrix_ops_verify_eigenvectors']:
            with self.subTest(case=c['name']):
                A = M.parse_matrix(c['args']['matrix'])
                out = M.matrix_operations_tool(c['args'])
                self.assertEqual(sum(it['multiplicity'] for it in out['result']), A.rows)
                tol = c.get('tolerance', 1e-7)
                for item in out['result']:
                    lam = M.parse_scalar(item['eigenvalue'])
                    self.assertGreaterEqual(len(item['vectors']), 1)
                    self.assertLessEqual(len(item['vectors']), item['multiplicity'])
                    for vec in item['vectors']:
                        v = M.parse_matrix(vec)
                        Av = M.multiply(A, v)
                        lv = M.scale(v, lam)
                        for i in range(A.rows):
                            self.assertTrue(
                                close_pair(M.scalar_to_number(Av[i, 0]), M.scalar_to_number(lv[i, 0]), tol),
                                (c['name'], item['eigenvalue'], vec),
                            )

    def test_vector_operation_fixture(self):
        for c in FIXTURE['vector_ops']:
            with self.subTest(case=c['name']):
                out = M.vector_operations_tool(c['args'])
                self.assertTrue(out['ok'])
                for key, expected in c['expect'].items():
                    self.assertEqual(out[key], expected, f'{c["name"]}: field {key}')
                json.dumps(out)

    def test_approximate_vector_fixture(self):
        for c in FIXTURE['vector_ops_approx']:
            with self.subTest(case=c['name']):
                out = M.vector_operations_tool(c['args'])
                got, exp = out['result'], c['expected_result']
                if isinstance(exp, list):
                    self.assertEqual(len(got), len(exp))
                    for a, b in zip(got, exp):
                        self.assertTrue(close_pair(M.scalar_to_number(M.parse_scalar(a)), M.scalar_to_number(M.parse_scalar(b))))
                else:
                    self.assertTrue(close_pair(M.scalar_to_number(M.parse_scalar(got)), M.scalar_to_number(M.parse_scalar(exp))))

    def test_error_fixture(self):
        for c in FIXTURE['errors']:
            with self.subTest(case=c['name']):
                kind = c['kind']
                if kind == 'matrix_ops':
                    fn = lambda: M.matrix_operations_tool(c['args'])
                elif kind == 'parse_matrix':
                    fn = lambda: M.parse_matrix(c['input'])
                elif kind == 'parse_vector':
                    fn = lambda: M.parse_vector(c['input'])
                elif kind == 'parse_vector_matrix':
                    fn = lambda: M.parse_vector(M.parse_matrix(c['matrix']))
                elif kind == 'scalar':
                    fn = lambda: M.parse_scalar(c['expr'], {'angleMode': c.get('angleMode', 'rad')})
                elif kind == 'vector_ops':
                    fn = lambda: M.vector_operations_tool(c['args'])
                else:
                    self.fail(f'unknown error kind {kind}')
                with self.assertRaises(M.MatrixError) as ctx:
                    fn()
                self.assertEqual(ctx.exception.code, c['code'], str(ctx.exception))

    def test_editor_bridge_fixture(self):
        for c in FIXTURE['editor_roundtrip']:
            with self.subTest(matrix=c['matrix']):
                A = M.parse_matrix(c['matrix'])
                ast = M.to_editor_ast(A)
                self.assertEqual(ast, c['expected_ast'])
                self.assertEqual(ast['type'], 'matrix')
                back = M.from_editor_ast({'type': 'math', 'children': [ast]})
                self.assertEqual(back.to_array(), c['expected_array'])
                self.assertEqual(M.to_editor_document(A)['type'], c['document_type'])
        for c in FIXTURE['editor_ast_parse']:
            self.assertEqual(M.from_editor_ast(c['ast']).to_array(), c['expected_array'])


class ScalarTests(unittest.TestCase):
    def test_exact_rationals(self):
        self.assertEqual(M.format_scalar(M.parse_scalar('0.1+0.2')), '3/10')
        self.assertEqual(M.format_scalar(M.parse_scalar('0.1+0.2'), 'decimal'), '0.3')
        self.assertEqual(M.format_scalar(M.parse_scalar('1/3+1/6')), '1/2')
        self.assertEqual(M.format_scalar(M.parse_scalar('1/3'), 'decimal', 10), '0.3333333333')
        self.assertEqual(M.format_scalar(M.parse_scalar('2/3'), 'decimal', 10), '0.6666666667')
        self.assertEqual(M.format_scalar(M.parse_scalar('1/8'), 'decimal', 2), '0.13')
        self.assertEqual(M.format_scalar(M.parse_scalar('-1/8'), 'decimal', 2), '-0.13')
        self.assertEqual(M.format_scalar(M.parse_scalar('1e-3')), '1/1000')
        self.assertEqual(M.format_scalar(M.parse_scalar('1.25e2')), '125')
        self.assertEqual(M.format_scalar(M.parse_scalar('.5')), '1/2')
        self.assertEqual(M.format_scalar(M.parse_scalar('2^100')), '1267650600228229401496703205376')
        self.assertEqual(M.scalar_to_latex(M.parse_scalar('-3/2')), '-\\frac{3}{2}')
        self.assertEqual(str(Fraction(6, -4)), '-3/2')

    def test_exact_complex(self):
        self.assertEqual(M.format_scalar(M.parse_scalar('(1+2i)(3-i)')), '5 + 5i')
        self.assertEqual(M.format_scalar(M.parse_scalar('sqrt(-4)')), '2i')
        self.assertEqual(M.format_scalar(M.parse_scalar('(3+4i)/(1-2i)')), '-1 + 2i')
        self.assertEqual(M.format_scalar(M.parse_scalar('abs(3+4i)')), '5')
        self.assertEqual(M.format_scalar(M.parse_scalar('sqrt(3+4i)')), '2 + i')
        self.assertEqual(M.format_scalar(M.parse_scalar('sqrt(3-4i)')), '2 - i')
        self.assertEqual(M.format_scalar(M.parse_scalar('sqrt(-3+4i)')), '1 + 2i')
        self.assertEqual(M.format_scalar(M.parse_scalar('sqrt(-3-4i)')), '1 - 2i')
        self.assertEqual(M.format_scalar(M.parse_scalar('8^(2/3)')), '4')
        self.assertEqual(M.format_scalar(M.parse_scalar('(-8)^(1/3)')), '-2')
        self.assertEqual(M.format_scalar(M.parse_scalar('(1+i)^4')), '-4')
        self.assertEqual(M.format_scalar(M.parse_scalar('1/(1+i)')), '1/2 - 1/2i')
        self.assertIsInstance(M.parse_scalar('(1+2i)'), M.QComplex)
        self.assertIsInstance(M.parse_scalar('1/2'), Fraction)

    def test_parser_features_and_errors(self):
        self.assertEqual(M.format_scalar(M.parse_scalar('-2^2')), '-4')
        self.assertEqual(M.format_scalar(M.parse_scalar('2^3^2')), '512')
        self.assertEqual(M.format_scalar(M.parse_scalar('2(3+4)')), '14')
        self.assertEqual(M.format_scalar(M.parse_scalar('2a+1', {'vars': {'a': 3}})), '7')
        self.assertEqual(M.format_scalar(M.parse_scalar('sin 30', {'angleMode': 'deg'})), '1/2')
        self.assertEqual(M.format_scalar(M.parse_scalar('sqrt(2)')), '1.41421356237')
        self.assertEqual(M.format_scalar(M.parse_scalar('10!')), '3628800')
        self.assertEqual(M.format_scalar(M.parse_scalar('50%')), '1/2')
        self.assertEqual(M.format_scalar(M.parse_scalar('|-5|')), '5')
        self.assertEqual(M.format_scalar(M.parse_scalar('\\frac{1}{2}+\\frac{1}{3}')), '5/6')
        self.assertEqual(M.format_scalar(M.parse_scalar('\\sqrt[3]{8}')), '2')
        self.assertEqual(M.format_scalar(M.parse_scalar('log(8,2)')), '3')
        self.assertEqual(M.format_scalar(M.parse_scalar('ln(e^2)')), '2')
        self.assertEqual(M.format_scalar(M.parse_scalar('round(-2.5)')), '-3')
        self.assertEqual(M.format_scalar(M.parse_scalar('mod(-1,5)')), '4')
        self.assertEqual(M.format_scalar(M.parse_scalar('gcd(48,180)')), '12')
        self.assertEqual(M.format_scalar(M.parse_scalar('lcm(12,18)')), '36')
        self.assertEqual(M.format_scalar(M.parse_scalar('asin(1/2)', {'angleMode': 'deg'})), '30')
        self.assertEqual(M.format_scalar(M.parse_scalar('sin(100)', {'angleMode': 'grad'})), '1')
        expected_codes = {
            '1/0': 'division_by_zero', 'foo(1)': 'parse_error', 'x+1': 'parse_error',
            'sqrt(': 'parse_error', 'sin()': 'arity_error', 'log(0)': 'domain_error',
            '(-1)!': 'domain_error', '1++': 'parse_error',
        }
        for expr, code in expected_codes.items():
            with self.subTest(expr=expr):
                with self.assertRaises(M.MatrixError) as ctx:
                    M.parse_scalar(expr)
                self.assertEqual(ctx.exception.code, code)
        with self.assertRaises(M.MatrixError) as ctx:
            M.parse_scalar('1 + @')
        self.assertEqual(ctx.exception.code, 'parse_error')
        self.assertIsInstance(ctx.exception.position, int)

    def test_formatting_modes(self):
        self.assertEqual(M.format_scalar(M.parse_scalar('12345.6789'), 'decimal', 2), '12345.68')
        approx_num = M.Approx(12345.6789, 0.0)
        self.assertEqual(M.format_scalar(approx_num, 'decimal', 6), '12345.7')
        self.assertEqual(M.format_scalar(approx_num, 'decimal', 6, 'scientific'), '1.23457e+4')
        self.assertEqual(M.format_scalar(approx_num, 'decimal', 6, 'engineering'), '12.3457e+3')
        self.assertEqual(M.format_scalar(M.Approx(0.00001234, 0.0), 'decimal', 4), '1.234e-5')
        self.assertEqual(str(M.Approx(1.5, 2.0)), '1.5 + 2i')
        self.assertEqual(str(M.Approx(0.0, -1.0)), '-i')
        self.assertEqual(M.scalar_to_latex(M.Approx(1.5e-7, 0.0)), '1.5 \\times 10^{-7}')


class ParsingAndClassTests(unittest.TestCase):
    def test_matrix_parsing(self):
        self.assertEqual(M.parse_matrix('[[1,2],[3,4]]').to_array(), [['1', '2'], ['3', '4']])
        self.assertEqual(M.parse_matrix([[1, '1/2'], ['-3', '0.25']]).to_array(), [['1', '1/2'], ['-3', '1/4']])
        self.assertEqual(M.parse_matrix({'rows': [[1, 2], [3, 4]]}).to_array(), [['1', '2'], ['3', '4']])
        self.assertEqual(M.parse_matrix('1 & 2 \\\\ 3 & 4').to_array(), [['1', '2'], ['3', '4']])
        self.assertEqual(M.parse_matrix(r'\begin{pmatrix} 1 \\ 2 \\ 3 \end{pmatrix}').shape, (3, 1))
        with self.assertRaises(M.MatrixError):
            M.parse_matrix('')
        with self.assertRaises(M.MatrixError) as ctx:
            M.parse_matrix('[[1,2],[3]]')
        self.assertEqual(ctx.exception.code, 'dimension_error')
        with self.assertRaises(M.MatrixError) as ctx:
            M.parse_matrix('1 & foo')
        self.assertEqual(ctx.exception.code, 'parse_error')

    def test_matrix_class_api(self):
        A = M.Matrix([[1, 2], [3, 4]])
        self.assertEqual((A.rows, A.cols), (2, 2))
        self.assertEqual(A.shape, (2, 2))
        self.assertEqual(M.format_scalar(A[1, 0]), '3')
        A[0, 0] = '1/2'
        self.assertEqual(M.format_scalar(A[0, 0]), '1/2')
        self.assertEqual(str(A), '[[1/2, 2], [3, 4]]')
        self.assertEqual(A.to_json()[0][0], '1/2')
        self.assertTrue(A.clone().equals([['1/2', 2], [3, 4]]))
        self.assertTrue(A.clone().equals_exact([['1/2', 2], [3, 4]]))
        with self.assertRaises(M.MatrixError):
            A[5, 0]
        self.assertTrue(M.identity(3).is_identity())
        self.assertTrue(M.zeros(2, 3).is_zero())
        self.assertEqual(M.diagonal([1, '1/2']).to_array(), [['1', '0'], ['0', '1/2']])
        self.assertTrue(M.parse_matrix([[1, 2], [2, 1]]).is_symmetric())
        self.assertFalse(M.parse_matrix([[1, 2], [3, 1]]).is_symmetric())
        self.assertTrue(M.parse_matrix([[1, 2, 3]]).is_vector())
        self.assertFalse(M.parse_matrix([[1, 2], [3, 4]]).is_vector())
        self.assertEqual(M.vector_to_matrix([1, 2]).to_array(), [['1'], ['2']])
        self.assertEqual(M.vector_to_matrix([1, 2], column=False).to_array(), [['1', '2']])
        self.assertEqual(M.matrix_to_vector(M.parse_matrix([[1, 2, 3]])), [Fraction(1), Fraction(2), Fraction(3)])
        with self.assertRaises(M.MatrixError) as ctx:
            M.matrix_to_vector(M.parse_matrix([[1, 2], [3, 4]]))
        self.assertEqual(ctx.exception.code, 'not_vector')


def reference_det(rows):
    A = [[M.parse_scalar(v) for v in row] for row in rows]
    n = len(A)
    if n == 1:
        return A[0][0]
    acc = Fraction(0)
    for col in range(n):
        if M.scalar_is_zero(A[0][col]):
            continue
        minor = [[A[i][j] for j in range(n) if j != col] for i in range(1, n)]
        term = M.scalar_mul(A[0][col], reference_det([[M.format_scalar(x) for x in r] for r in minor]))
        acc = M.scalar_add(acc, term) if col % 2 == 0 else M.scalar_sub(acc, term)
    return acc


class MatrixOperationTests(unittest.TestCase):
    def test_documented_values_and_steps(self):
        det = M.matrix_operations_tool({'operation': 'determinant', 'matrix': [[1, 2], [3, 4]]})
        self.assertEqual(det['value'], '-2')
        self.assertEqual(det['result'], '-2')
        self.assertEqual(det['summary'], 'det(A) = -2')
        self.assertEqual(det['steps'][0]['rule'], 'Determinant')
        inv = M.matrix_operations_tool({'operation': 'inverse', 'matrix': [[1, 2], [3, 4]]})
        self.assertIn('\\frac{3}{2}', inv['result_latex'])
        self.assertEqual(inv['determinant'], '-2')
        rref = M.matrix_operations_tool({'operation': 'rref', 'matrix': [[1, 2], [3, 4]]})
        self.assertEqual(rref['pivots'], [1, 2])
        self.assertEqual(rref['steps'][-1]['rule'], 'Reduced row-echelon form')
        self.assertTrue(any(s['rule'] == 'Eliminate column' for s in rref['steps']))
        mul = M.matrix_operations_tool({'operation': 'multiply', 'matrix': [[1, 2], [3, 4]], 'b': [[5, 6], [7, 8]]})
        self.assertEqual(mul['result'], [['19', '22'], ['43', '50']])
        eig = M.matrix_operations_tool({'operation': 'eigenvalues', 'matrix': [[2, 1], [1, 2]]})
        self.assertEqual([x['value'] for x in eig['result']], ['1', '3'])
        self.assertTrue(eig['exact'])
        sol = M.matrix_operations_tool({'operation': 'solve', 'matrix': [[2, 1], [1, 3]], 'b': [5, 10]})
        self.assertEqual(sol['result'], [['1'], ['3']])
        self.assertEqual(M.matrix_operations_tool({'operation': 'rank', 'matrix': [[1, 2, 3], [2, 4, 6]]})['value'], '1')
        self.assertEqual(M.matrix_operations_tool({'operation': 'trace', 'matrix': [[1, 2], [3, 4]]})['value'], '5')
        safe = M.matrix_operations_safe({'operation': 'inverse', 'matrix': [[1, 2], [2, 4]]})
        self.assertFalse(safe['ok'])
        self.assertEqual(safe['code'], 'singular_matrix')
        self.assertIn('singular', safe['error'])

    def test_acceptance_system_examples(self):
        sol = M.solve_linear([[2, 1], [1, -1]], [5, 1])
        self.assertEqual(sol['status'], 'unique')
        self.assertEqual(sol['solution'].to_array(), [['2'], ['1']])
        under = M.solve_linear([[1, 2, 3], [4, 5, 6]], [1, 2])
        self.assertEqual(under['status'], 'infinite')
        self.assertEqual(under['particular'].to_array(), [['-1/3'], ['2/3'], ['0']])
        self.assertEqual(len(under['nullspace']), 1)
        inc = M.solve_linear([[1, 1], [1, 1]], [1, 2])
        self.assertEqual(inc['status'], 'inconsistent')
        self.assertFalse(inc['consistent'])
        with self.assertRaises(M.MatrixError) as ctx:
            M.solve([[1, 1], [1, 1]], [1, 2])
        self.assertEqual(ctx.exception.code, 'inconsistent_system')
        with self.assertRaises(M.MatrixError) as ctx:
            M.solve([[1, 2, 3], [4, 5, 6]], [1, 2])
        self.assertEqual(ctx.exception.code, 'infinite_solutions')

    def test_eigen_exact_complex_repeated_defective(self):
        rot = M.eigenvalues([[0, -1], [1, 0]])
        self.assertEqual([(M.format_scalar(x['value']), x['multiplicity'], x['exact']) for x in rot], [('-i', 1, True), ('i', 1, True)])
        vec_rot = M.eigenvectors([[0, -1], [1, 0]])
        self.assertEqual(vec_rot[0]['vectors'][0].to_array(), [['-i'], ['1']])
        self.assertEqual(vec_rot[1]['vectors'][0].to_array(), [['i'], ['1']])
        defect = M.eigenvalues([[1, 1], [0, 1]])
        self.assertEqual([(M.format_scalar(x['value']), x['multiplicity']) for x in defect], [('1', 2)])
        self.assertEqual(len(M.eigenvectors([[1, 1], [0, 1]])[0]['vectors']), 1)
        diag = M.eigenvectors([[2, 0, 0], [0, 2, 0], [0, 0, 3]])
        self.assertEqual(diag[0]['multiplicity'], 2)
        self.assertEqual(len(diag[0]['vectors']), 2)
        approx = M.eigenvalues([[1, 2], [3, 4]])
        self.assertTrue(all(not x['exact'] for x in approx))
        values = [M.scalar_to_number(x['value'])[0] for x in approx]
        self.assertTrue(close_num(sum(values), 5, 1e-9))
        self.assertTrue(close_num(values[0] * values[1], -2, 1e-8))
        A = M.parse_matrix([[2, -1, 0], [1, 3, 1], [0, 1, 2]])
        cp = M.charpoly(A)
        acc = M.zeros(3, 3)
        for i, coeff in enumerate(cp['coefficients']):
            power = len(cp['coefficients']) - 1 - i
            acc = M.add(acc, M.scale(M.power(A, power), coeff))
        self.assertTrue(acc.is_zero())

    def test_randomised_exact_identities(self):
        rng = random.Random(20240607)
        for trial in range(20):
            n = 2 + (trial % 3)
            A_raw = [[rng.randint(-4, 4) for _ in range(n)] for _ in range(n)]
            B_raw = [[rng.randint(-4, 4) for _ in range(n)] for _ in range(n)]
            A, B = M.parse_matrix(A_raw), M.parse_matrix(B_raw)
            detA, detB = M.determinant(A), M.determinant(B)
            self.assertEqual(M.format_scalar(detA), M.format_scalar(reference_det(A_raw)), f'det reference {trial}')
            self.assertEqual(
                M.format_scalar(M.determinant(M.multiply(A, B))),
                M.format_scalar(M.scalar_mul(detA, detB)),
                f'det product {trial}',
            )
            self.assertEqual(M.transpose(M.multiply(A, B)).to_array(), M.multiply(M.transpose(B), M.transpose(A)).to_array())
            self.assertEqual(M.rref(M.rref(A)).to_array(), M.rref(A).to_array())
            self.assertEqual(M.rank(A), M.rank(M.transpose(A)))
            adjA = M.adjugate(A)
            self.assertEqual(M.multiply(A, adjA).to_array(), M.scale(M.identity(n), detA).to_array())
            self.assertEqual(M.multiply(adjA, A).to_array(), M.scale(M.identity(n), detA).to_array())
            if not M.scalar_is_zero(detA):
                invA = M.inverse(A)
                self.assertEqual(M.multiply(A, invA).to_array(), M.identity(n).to_array())
                self.assertEqual(M.multiply(invA, A).to_array(), M.identity(n).to_array())
                self.assertEqual(M.power(A, 3).to_array(), M.multiply(M.multiply(A, A), A).to_array())
                self.assertEqual(M.multiply(M.power(A, 2), M.power(A, 3)).to_array(), M.power(A, 5).to_array())
            basis = M.nullspace(A)
            self.assertEqual(len(basis), n - M.rank(A))
            for v in basis:
                self.assertTrue(M.multiply(A, v).is_zero())
            cp = M.charpoly(A)
            acc = M.zeros(n, n)
            for i, coeff in enumerate(cp['coefficients']):
                power = len(cp['coefficients']) - 1 - i
                acc = M.add(acc, M.scale(M.power(A, power), coeff))
            self.assertTrue(acc.is_zero(), f'Cayley-Hamilton {trial}')
            if not M.scalar_is_zero(detA):
                b = [rng.randint(-4, 4) for _ in range(n)]
                sol = M.solve_linear(A_raw, b)
                self.assertEqual(sol['status'], 'unique')
                lhs = M.multiply(A, sol['solution']).to_array(raw=True)
                for i in range(n):
                    self.assertTrue(M.scalar_equals_exact(lhs[i][0], M.parse_scalar(b[i])))


class VectorTests(unittest.TestCase):
    def test_vector_operations(self):
        u, v = [1, 2, 3], [4, 5, 6]
        self.assertEqual(M.format_scalar(M.dot(u, v)), '32')
        self.assertEqual([M.format_scalar(x) for x in M.cross(u, v)], ['-3', '6', '-3'])
        self.assertEqual([M.format_scalar(x) for x in M.cross(v, u)], ['3', '-6', '3'])
        self.assertEqual(M.format_scalar(M.norm([3, 4])), '5')
        self.assertEqual(M.format_scalar(M.norm([1, 1])), M.format_scalar(M.parse_scalar('sqrt(2)')))
        self.assertEqual(M.format_scalar(M.angle([1, 0], [0, 1], 'deg')), '90')
        self.assertEqual(M.format_scalar(M.angle([1, 0], [1, 1], 'deg')), '45')
        self.assertEqual(M.format_scalar(M.angle([1, 0], [-1, 0], 'deg')), '180')
        self.assertEqual(M.format_scalar(M.dot(M.unit_vector([3, 4]), [3, 4])), '5')
        p = M.projection([3, 4], [1, 0])
        r = M.rejection([3, 4], [1, 0])
        self.assertEqual([M.format_scalar(x) for x in M.vector_add(p, r)], ['3', '4'])
        self.assertTrue(M.are_orthogonal([1, 0], [0, 1]))
        self.assertFalse(M.are_orthogonal([1, 1], [1, 0]))
        self.assertTrue(M.are_parallel([1, 2], [2, 4]))
        self.assertFalse(M.are_parallel([1, 2], [2, 5]))
        self.assertEqual(M.format_scalar(M.scalar_triple([1, 0, 0], [0, 1, 0], [0, 0, 1])), '1')
        self.assertEqual(M.format_scalar(M.distance([1, 2, 3], [4, 6, 8])), M.format_scalar(M.parse_scalar('sqrt(50)')))
        for fn, code in [
            (lambda: M.cross([1, 2], [3, 4]), 'dimension_error'),
            (lambda: M.unit_vector([0, 0]), 'domain_error'),
            (lambda: M.angle([0, 0], [1, 0]), 'domain_error'),
        ]:
            with self.assertRaises(M.MatrixError) as ctx:
                fn()
            self.assertEqual(ctx.exception.code, code)
        vo = M.vector_operations_tool({'operation': 'cross', 'a': [1, 0, 0], 'b': [0, 1, 0]})
        self.assertEqual(vo['result'], ['0', '0', '1'])
        self.assertEqual(vo['result_latex'], '\\begin{pmatrix} 0 \\\\ 0 \\\\ 1 \\end{pmatrix}')
        self.assertTrue(vo['exact'])
        self.assertFalse(M.vector_operations_tool({'operation': 'norm', 'a': [1, 1]})['exact'])
        safe = M.vector_operations_safe({'operation': 'dot', 'a': [1, 2]})
        self.assertFalse(safe['ok'])
        self.assertEqual(safe['code'], 'missing_argument')


class EditorAstTests(unittest.TestCase):
    def test_editor_bridge_structure(self):
        node = M.to_editor_ast([[1, '1/2'], ['-2', '3-4i']])
        self.assertEqual(node['type'], 'matrix')
        self.assertEqual(node['props'], {'align': 'c', 'fence': 'paren'})
        self.assertEqual(node['rows'][0]['cells'][1][0]['template'], 'frac')
        doc = M.to_editor_document('[[1,2],[3,4]]', {'style': 'inline', 'fence': 'bracket'})
        self.assertEqual(doc['type'], 'math')
        self.assertEqual(doc['style'], 'inline')
        self.assertEqual(doc['children'][0]['props']['fence'], 'bracket')
        vec = M.vector_to_editor_ast([1, 2, 3])
        self.assertEqual(len(vec['rows']), 3)
        self.assertEqual(M.from_editor_ast({'type': 'math', 'children': [vec]}).to_array(), [['1'], ['2'], ['3']])
        self.assertEqual(M.from_editor_ast(vec).cols, 1)
        with self.assertRaises(M.MatrixError):
            M.from_editor_ast({'type': 'math', 'children': []})


class CompatibilityAndSourceTests(unittest.TestCase):
    def test_matrix_ops_compatibility(self):
        r = M.matrix_operations_tool({'operation': 'determinant', 'matrix': r'\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}'})
        self.assertEqual(r['value'], '-2')
        r = M.matrix_operations_tool({'operation': 'inverse', 'matrix': [[1, 2], [3, 4]]})
        self.assertIn(r'\frac{3}{2}', r['result_latex'])
        r = M.matrix_operations_tool({'operation': 'multiply', 'matrix': [[1, 2], [3, 4]], 'b': [[5, 6], [7, 8]]})
        self.assertEqual(r['result'], [['19', '22'], ['43', '50']])
        r = M.matrix_operations_tool({'operation': 'rref', 'matrix': [[1, 2, 3], [4, 5, 6], [7, 8, 9]]})
        self.assertEqual(r['pivots'], [1, 2])
        r = M.matrix_operations_tool({'operation': 'eigenvalues', 'matrix': [[2, 1], [1, 2]]})
        self.assertEqual(sorted(x['value'] for x in r['result']), ['1', '3'])
        r = M.matrix_operations_tool({'operation': 'solve', 'matrix': [[2, 1], [1, 3]], 'b': [5, 10]})
        self.assertEqual(r['result'], [['1'], ['3']])
        r = M.matrix_operations_tool({'operation': 'rank', 'matrix': [[1, 2, 3], [2, 4, 6]]})
        self.assertEqual(r['value'], '1')
        r = M.matrix_operations_tool({'operation': 'trace', 'matrix': [[1, 2], [3, 4]]})
        self.assertEqual(r['value'], '5')
        with self.assertRaises(ValueError):
            M.matrix_operations_tool({'operation': 'inverse', 'matrix': [[1, 2], [2, 4]]})
        self.assertIs(M.matrix_operations, M.matrix_operations_tool)
        self.assertIs(M.vector_operations, M.vector_operations_tool)

    def test_source_constraints(self):
        src = (ROOT / 'equation_editor' / 'matrix_engine.py').read_text(encoding='utf-8')
        self.assertNotIn('import sympy', src)
        self.assertNotIn('import numpy', src)
        self.assertIsNone(re.search(r'\beval\s*\(', src))
        self.assertIsNone(re.search(r'\bexec\s*\(', src))
        allowed = {'__future__', 'math', 're', 'fractions', 'typing', 'cmath'}
        for line in src.splitlines():
            m = re.match(r'\s*(?:import|from)\s+([A-Za-z_][\w.]*)', line)
            if m:
                self.assertIn(m.group(1).split('.')[0], allowed, line)

    def test_performance_smoke(self):
        n = 18
        A_raw = [[((i + j) % 5) - 2 for j in range(n)] for i in range(n)]
        A = M.parse_matrix(A_raw)
        start = time.monotonic()
        B = M.multiply(A, A)
        det = M.determinant(A)
        R = M.rref(A)
        elapsed = time.monotonic() - start
        self.assertEqual(B.rows, n)
        self.assertEqual(R.rows, n)
        self.assertIsNotNone(det)
        self.assertLess(elapsed, 8.0, f'medium matrix operations took {elapsed:.2f}s')


if __name__ == '__main__':
    unittest.main()
