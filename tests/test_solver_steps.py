"""Tests for solver step LaTeX, parse errors and the /api/tools/call contract.

The tests exercise ``solver_steps`` and the ``tools.py`` / ``server.py``
handlers directly from the repository tree.
"""
from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.request
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-solver-steps-test-")

from equation_editor import solver_steps as S  # noqa: E402
from equation_editor.tools import invoke_tool  # noqa: E402


def balanced_braces(latex: str) -> bool:
    depth = 0
    i = 0
    while i < len(latex):
        ch = latex[i]
        if ch == '\\':
            i += 2
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


class TestLatexConversion(unittest.TestCase):
    def test_plain_and_sympy_expressions(self):
        cases = {
            'x**3/3': 'x^{3}/3',
            '3*cos(x) + sin(x)': r'3\,\cos(x) + \sin(x)',
            'd/dx(x*sin(x))': r'\frac{d}{dx}\left(x\,\sin(x)\right)',
            'd^2/dx^2(x^3)': r'\frac{d^{2}}{dx^{2}}\left(x^{3}\right)',
            'x <= 2 pi': r'x \le 2 \pi',
            'oo': r'\infty',
            '(x - 1)*exp(x)': r'(x - 1)\,\exp(x)',
            'sqrt(x+1)': r'\sqrt{x+1}',
            'x**2 + = 0': None,
        }
        for src, expected in cases.items():
            out = S.plain_to_latex(src)
            self.assertTrue(balanced_braces(out), f'{src} -> {out}')
            self.assertNotIn('**', out)
            if expected is not None:
                self.assertEqual(out, expected, src)

    def test_expr_to_latex_uses_sympy_latex(self):
        self.assertEqual(S.expr_to_latex('x**3/3'), r'\frac{x^{3}}{3}')
        self.assertIn(r'\cos', S.expr_to_latex('3*x**2 + cos(x)'))
        abs_latex = S.expr_to_latex('log(Abs(x))')
        self.assertIn(r'\log', abs_latex)
        self.assertIn(r'\left|', abs_latex)
        self.assertIn('x', abs_latex)
        self.assertEqual(S.expr_to_latex('6.213711922 miles'), r'6.213711922\ \text{miles}')
        self.assertEqual(S.expr_to_latex(r'\Delta = 1'), r'\Delta = 1')
        # Already-LaTeX input is not double converted.
        self.assertEqual(S.expr_to_latex(r'\frac{1}{2}'), r'\frac{1}{2}')

    def test_derivative_expansion_keeps_operator(self):
        out = S.math_text_to_latex('(sin(x))*(d/dx(x)) + (x)*(d/dx(sin(x)))')
        self.assertIn(r'\frac{d}{dx}\left(x\right)', out)
        self.assertIn(r'\frac{d}{dx}\left(\sin(x)\right)', out)
        self.assertNotIn('operatorname', out)

    def test_parse_errors_name_the_problem(self):
        err = S.format_parse_error('x^2 +', None, hint='unexpected end of expression (at character 6)')
        self.assertEqual(err, 'Could not parse "x^2 +": unexpected end of expression (at character 6)')
        class ParseError(Exception):
            position = 6
        self.assertEqual(S.clean_parse_message(ParseError('unexpected end of expression')), 'unexpected end of expression (at character 7)')
        self.assertIsNotNone(S.first_ast_error({'type': 'add', 'args': [{'type': 'error', 'raw': '+', 'message': 'missing operand'}]}))


class TestSolveResults(unittest.TestCase):
    def test_quadratic_steps_are_typeset_latex(self):
        r = invoke_tool('solve_equation', {'equation': 'x^2 - 5x + 6 = 0', 'variable': 'x'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['latex'], 'x = 2, x = 3')
        rules = [s['rule'] for s in r['steps']]
        self.assertEqual(rules, ['Identify coefficients', 'Compute the discriminant', 'Apply the quadratic formula', 'Interpret discriminant'])
        for step in r['steps']:
            latex = step.get('latex', '')
            self.assertTrue(balanced_braces(latex), latex)
            self.assertNotIn('**', latex)
            self.assertNotIn('*', latex.replace(r'\*', ''))
        self.assertIn(r'\Delta = b^{2} - 4ac', r['steps'][1]['latex'])
        self.assertEqual(r['steps'][2]['latex'], r'x = \frac{-(-5) \pm \sqrt{1}}{2(1)}')
        self.assertEqual(r['steps'][3]['latex'], r'\Delta = 1 > 0')
        # Detail is prose, not raw LaTeX.
        self.assertNotIn('\\', r['steps'][1]['detail'])

    def test_linear_steps(self):
        r = invoke_tool('solve_equation', {'equation': '2x + 3 = 7'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['steps'][0]['latex'], '2 x - 4 = 0')
        self.assertEqual(r['steps'][1]['latex'], '2x = 4')
        self.assertIn(r'\frac{4}{2}', r['steps'][2]['latex'])
        self.assertEqual(r['steps'][2]['latex'].split(' = ')[0], 'x')

    def test_system_steps_use_cases_environment(self):
        r = invoke_tool('solve_equation', {'equation': '2x + y = 5; x - y = 1'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['latex'], 'x = 2, y = 1')
        # The panel sends latex/expression/variable; a single-variable hint must
        # not hide the second unknown.
        hinted = invoke_tool('solve_equation', {'latex': '2x + y = 5; x - y = 1', 'variable': 'x'})
        self.assertEqual(hinted['latex'], 'x = 2, y = 1')
        self.assertEqual(hinted['solutions'], [{'x': '2', 'y': '1'}])
        self.assertEqual(r['steps'][0]['latex'], r'\begin{cases} 2 x + y - 5 = 0 \\ x - y - 1 = 0 \end{cases}')
        self.assertEqual(r['steps'][1]['latex'], 'x = 2, y = 1')

    def test_complex_roots_are_found(self):
        r = invoke_tool('solve_equation', {'equation': 'x^2 + 1 = 0'})
        self.assertTrue(r['ok'])
        self.assertEqual(set(r['solutions']), {'-I', 'I'})
        self.assertIn('i', r['latex'])

    def test_differentiation_steps_have_latex_companions(self):
        r = invoke_tool('differentiate', {'expression': 'x*sin(x)', 'variable': 'x'})
        self.assertTrue(r['ok'])
        first = r['steps'][0]
        self.assertEqual(first['rule'], 'product_rule')
        self.assertEqual(first['derivative_latex'], r'\frac{d}{dx}\left(x \sin{\left(x \right)}\right)')
        self.assertIn(r'\cos', first['result_latex'])
        self.assertIn(r'\frac{d}{dx}', first['expansion_latex'])
        self.assertIn('f', first['formula_latex'])
        self.assertEqual(first['detail'], 'Apply the product rule to each variable-dependent factor.')
        for step in r['steps']:
            for key in ('latex', 'expression_latex', 'result_latex', 'derivative_latex'):
                if step.get(key):
                    self.assertTrue(balanced_braces(step[key]), (key, step[key]))
                    self.assertNotIn('**', step[key])

    def test_integration_steps_have_latex_companions(self):
        r = invoke_tool('integrate', {'expression': 'x^2', 'variable': 'x'})
        self.assertTrue(r['ok'])
        step = r['steps'][0]
        self.assertEqual(step['expression_latex'], 'x^{2}')
        self.assertEqual(step['result_latex'], r'\frac{x^{3}}{3}')
        self.assertIn(r'\int', step['formula_latex'])
        self.assertEqual(r['latex'], r'\frac{x^{3}}{3} + C')

        parts = invoke_tool('integrate', {'expression': 'x*exp(x)', 'variable': 'x'})
        self.assertTrue(parts['ok'])
        self.assertTrue(all(s.get('latex') for s in parts['steps']))
        self.assertIn(r'\int', parts['steps'][0]['formula_latex'])

    def test_simplify_expand_factor_steps(self):
        simp = invoke_tool('simplify_expression', {'expression': 'sin(x)^2 + cos(x)^2'})
        self.assertEqual(simp['latex'], '1')
        self.assertEqual(simp['steps'][0]['detail'], 'Read the expression and normalise its syntax.')
        self.assertIn(r'\sin', simp['steps'][0]['latex'])
        exp = invoke_tool('expand_expression', {'expression': '(x+1)^3'})
        self.assertEqual(exp['steps'][1]['latex'], 'x^{3} + 3 x^{2} + 3 x + 1')
        self.assertEqual(invoke_tool('factor_expression', {'expression': 'x^2 - 5x + 6'})['latex'],
                         r'\left(x - 3\right) \left(x - 2\right)')


class TestParseErrorReporting(unittest.TestCase):
    def test_solve_parse_error_is_real_and_coded(self):
        r = invoke_tool('solve_equation', {'equation': 'x^2 + = 0'})
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['code'], 'parse_error')
        msg = r['error']['message']
        self.assertIn('Could not parse', msg)
        self.assertIn('unexpected', msg)
        self.assertNotIn('Could not reach the compute service', msg)
        self.assertNotIn('cannot convert error node', msg)

    def test_differentiate_and_integrate_parse_errors(self):
        for tool, args in (('differentiate', {'expression': 'x^+'}),
                           ('integrate', {'expression': 'x^+'}),
                           ('limit', {'expression': 'x^+', 'point': '0'}),
                           ('series', {'expression': 'x^+', 'point': '0'})):
            r = invoke_tool(tool, args)
            self.assertFalse(r['ok'], tool)
            self.assertEqual(r['error']['code'], 'parse_error', (tool, r['error']))
            self.assertRegex(r['error']['message'], r'Could not parse')

    def test_missing_arguments_keep_their_code(self):
        r = invoke_tool('simplify_expression', {'expression': ''})
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['code'], 'invalid_arguments')

    def test_suggest_next_step_reports_parse_errors(self):
        r = invoke_tool('suggest_next_step', {'equation': 'x^2 + = 0'})
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['code'], 'parse_error')
        self.assertIn('unexpected', r['error']['message'])


class TestHttpContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from equation_editor.server import make_server
        cls.srv = make_server('127.0.0.1', 0, quiet=True)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.port}'

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def post_json(self, path, payload):
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'})
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode())

    def test_parse_error_contract(self):
        r = self.post_json('/api/tools/call', {'name': 'math:solve_equation', 'arguments': {'latex': 'x^2 + = 0', 'variable': 'x'}})
        self.assertFalse(r['ok'])
        self.assertEqual(r['error_code'], 'parse_error')
        self.assertEqual(r['tool'], 'solve_equation')
        self.assertIn('unexpected', r['error'])
        self.assertEqual(r['result']['error']['code'], 'parse_error')

    def test_success_contract_and_steps(self):
        r = self.post_json('/api/tools/call', {'name': 'math:solve_equation', 'arguments': {'latex': 'x^2 - 5x + 6 = 0', 'variable': 'x'}})
        self.assertTrue(r['ok'])
        self.assertIsNone(r['error'])
        self.assertEqual(r['result']['latex'], 'x = 2, x = 3')
        self.assertEqual(r['result']['steps'][2]['latex'], r'x = \frac{-(-5) \pm \sqrt{1}}{2(1)}')

    def test_static_assets_served(self):
        with urllib.request.urlopen(self.base + '/js/core/solve-steps.js', timeout=10) as r:
            body = r.read().decode()
        self.assertIn('renderSolveResultHtml', body)
        with urllib.request.urlopen(self.base + '/styles/solve-steps.css', timeout=10) as r:
            css = r.read().decode()
        self.assertIn('.solve-error-card', css)


if __name__ == '__main__':
    unittest.main(verbosity=2)
