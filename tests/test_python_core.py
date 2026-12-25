"""Python unit/integration tests for Formularly backend."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-python-core-test-")

from equation_editor import chemistry, units, nlp, matrix_ops, tools, mcp_server, documents, ast_bridge


class TestChemistry(unittest.TestCase):
    def test_formula_parsing(self):
        cases = {
            'H2O': ({'H': 2, 'O': 1}, 0),
            'C6H12O6': ({'C': 6, 'H': 12, 'O': 6}, 0),
            'Ca(OH)2': ({'Ca': 1, 'O': 2, 'H': 2}, 0),
            'SO4^2-': ({'S': 1, 'O': 4}, -2),
            'Fe3+': ({'Fe': 1}, 3),
            'NH4+': ({'N': 1, 'H': 4}, 1),
            'MnO4-': ({'Mn': 1, 'O': 4}, -1),
            'CuSO4·5H2O': ({'Cu': 1, 'S': 1, 'O': 9, 'H': 10}, 0),
            '^{238}_{92}U': ({'U': 1}, 0),
        }
        for formula, (els, charge) in cases.items():
            r = chemistry.parse_formula(formula)
            self.assertEqual(r['elements'], els, formula)
            self.assertEqual(r['charge'], charge, formula)

    def test_balancing(self):
        cases = {
            '2H2 + O2 -> 2H2O': [2, 1, 2],
            'H2 + O2 -> H2O': [2, 1, 2],
            'C3H8 + O2 -> CO2 + H2O': [1, 5, 3, 4],
            'Fe + Cl2 -> FeCl3': [2, 3, 2],
            'N2 + 3H2 <=> 2NH3': [1, 3, 2],
            'MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O': [1, 5, 8, 1, 5, 4],
            'CuSO4·5H2O -> CuSO4 + H2O': [1, 1, 5],
            'NH4+ + OH- -> NH3 + H2O': [1, 1, 1, 1],
            'C6H12O6 + O2 -> CO2 + H2O': [1, 6, 6, 6],
        }
        for eq, expected in cases.items():
            res = chemistry.balance_equation(eq)
            self.assertTrue(res['verified'], eq)
            self.assertEqual(res['coefficients'], expected, eq)
            self.assertTrue(res['latex'].startswith(r'\ce{'))

    def test_unbalanceable(self):
        with self.assertRaises(ValueError):
            chemistry.balance_equation('NaCl + H2O -> NaOH + Cl2')

    def test_conditions_and_arrow(self):
        r = chemistry.balance_equation('N2 + H2 ->[catalyst][heat] NH3')
        self.assertIn('[catalyst][heat]', r['equation'])
        self.assertEqual(r['conditions']['above'], 'catalyst')
        self.assertEqual(r['conditions']['below'], 'heat')


class TestUnits(unittest.TestCase):
    def test_conversions(self):
        cases = [
            ('10 km to miles', 6.213711922),
            ('3 ft in m', 0.9144),
            ('1 in to cm', 2.54),
            ('60 mph to m/s', 26.8224),
            ('1 kWh -> J', 3600000.0),
            ('1 GiB to MB', 1073.741824),
            ('1 day to s', 86400.0),
            ('5 kg m/s^2 to N', 5.0),
        ]
        for q, expected in cases:
            r = units.parse_query(q)
            self.assertAlmostEqual(r['result'], expected, places=6, msg=q)

    def test_temperature(self):
        self.assertAlmostEqual(units.convert(100, '°C', 'K')['result'], 373.15, places=6)
        self.assertAlmostEqual(units.convert(32, '°F', '°C')['result'], 0.0, places=6)
        self.assertAlmostEqual(units.convert(0, '°C', '°F')['result'], 32.0, places=6)

    def test_incompatible(self):
        with self.assertRaises(ValueError):
            units.convert(1, 'm', 's')

    def test_small_values(self):
        self.assertAlmostEqual(units.parse_query('1 eV to J')['result'], 1.602176634e-19, places=25)


class TestMatrixOps(unittest.TestCase):
    def test_ops(self):
        r = matrix_ops.matrix_operations_tool({'operation': 'determinant', 'matrix': r'\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}'})
        self.assertEqual(r['value'], '-2')
        r = matrix_ops.matrix_operations_tool({'operation': 'inverse', 'matrix': [[1, 2], [3, 4]]})
        self.assertIn(r'\frac{3}{2}', r['result_latex'])
        r = matrix_ops.matrix_operations_tool({'operation': 'multiply', 'matrix': [[1, 2], [3, 4]], 'b': [[5, 6], [7, 8]]})
        self.assertEqual(r['result'], [['19', '22'], ['43', '50']])
        r = matrix_ops.matrix_operations_tool({'operation': 'rref', 'matrix': [[1, 2, 3], [4, 5, 6], [7, 8, 9]]})
        self.assertEqual(r['pivots'], [1, 2])
        r = matrix_ops.matrix_operations_tool({'operation': 'eigenvalues', 'matrix': [[2, 1], [1, 2]]})
        self.assertEqual(sorted(x['value'] for x in r['result']), ['1', '3'])
        r = matrix_ops.matrix_operations_tool({'operation': 'solve', 'matrix': [[2, 1], [1, 3]], 'b': [5, 10]})
        self.assertEqual(r['result'], [['1'], ['3']])
        r = matrix_ops.matrix_operations_tool({'operation': 'rank', 'matrix': [[1, 2, 3], [2, 4, 6]]})
        self.assertEqual(r['value'], '1')

    def test_singular_inverse(self):
        with self.assertRaises(ValueError):
            matrix_ops.matrix_operations_tool({'operation': 'inverse', 'matrix': [[1, 2], [2, 4]]})


class TestNLP(unittest.TestCase):
    def test_nl_to_latex(self):
        cases = [
            ('the integral of x squared from zero to one', r'\int_{0}^{1}'), 
            ('the derivative of x squared times sin of x with respect to x', r'\frac{d}{dx}'),
            ('limit of sin x over x as x approaches 0', r'\lim_{x \to 0}'),
            ('sum of k squared from k equals 1 to n', r'\sum_{k=1}^{n}'),
            ('fraction x squared plus one over two x minus three', r'\frac{x^2 + 1}{2 x - 3}'),
            ('square root of x squared plus 1', r'\sqrt{x^2 + 1}'),
            ('solve two x plus three equals seven for x', '2 x + 3 = 7'),
        ]
        for text, fragment in cases:
            r = nlp.natural_language_to_latex(text)
            self.assertTrue(r['ok'], text)
            self.assertIn(fragment, r['latex'], text)

    def test_latex_to_nl(self):
        r = nlp.latex_to_natural_language(r'\int_0^1 x^2 \, dx')
        self.assertTrue(r['ok'])
        self.assertIn('integral', r['natural_language'].lower())
        r = nlp.latex_to_natural_language(r'\frac{a}{b}')
        self.assertIn('fraction', r['natural_language'].lower())


class TestTools(unittest.TestCase):
    CORE_TOOLS = ['solve_equation', 'simplify_expression', 'expand_expression', 'differentiate', 'integrate',
                'latex_to_equation', 'equation_to_latex', 'natural_language_to_equation', 'equation_to_natural_language',
                'handwriting_to_equation', 'check_equation', 'balance_chemical_equation', 'suggest_next_step',
                'graph_equation', 'convert_units', 'matrix_operations']

    def test_all_core_tools_present(self):
        names = {t['name'] for t in tools.TOOLS}
        for n in self.CORE_TOOLS:
            self.assertIn(n, names)
        self.assertGreaterEqual(len(names), 16)

    def test_solve(self):
        r = tools.invoke_tool('solve_equation', {'equation': 'x^2 - 5x + 6 = 0', 'variable': 'x'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['solutions'], ['2', '3'])
        self.assertTrue(r['verified'])
        self.assertGreaterEqual(len(r['steps']), 3)
        r = tools.invoke_tool('solve_equation', {'equation': '2x + 3 = 7'})
        self.assertEqual(r['solutions'], ['2'])
        r = tools.invoke_tool('solve_equation', {'equations': ['x+y=3', 'x-y=1']})
        self.assertTrue(r['ok'])
        self.assertEqual(r['solutions'], [{'x': '2', 'y': '1'}])

    def test_simplify_expand_factor(self):
        self.assertEqual(tools.invoke_tool('simplify_expression', {'expression': '(x^2-1)/(x-1)'})['result'], 'x + 1')
        self.assertIn('x^{3}', tools.invoke_tool('expand_expression', {'expression': '(x+1)^3'})['result_latex'])
        self.assertIn(r'\left(x - 2\right)', tools.invoke_tool('factor_expression', {'expression': 'x^2 - 5x + 6'})['result_latex'])

    def test_calculus(self):
        r = tools.invoke_tool('differentiate', {'expression': 'x^2*sin(x)'})
        self.assertTrue(r['ok'] and r['verified'])
        self.assertIn('cos', r['derivative'])
        r = tools.invoke_tool('integrate', {'expression': r'\int_0^1 x^2 \, dx'})
        self.assertTrue(r['ok'])
        self.assertEqual(str(r['result']), '1/3')
        r = tools.invoke_tool('integrate', {'expression': 'sin(x)'})
        self.assertTrue(r['ok'])
        self.assertIn('cos', r['result'])
        r = tools.invoke_tool('differentiate', {'expression': '__import__("os").system("id")'})
        self.assertFalse(r['ok'])
        r = tools.invoke_tool('limit', {'expression': 'sin(x)/x', 'variable': 'x', 'point': '0'})
        self.assertTrue(r['ok'])
        self.assertEqual(str(r.get('result')), '1')

    def test_check_equation(self):
        r = tools.invoke_tool('check_equation', {'equation': '(x+1)^2 = x^2 + 2x + 1'})
        self.assertTrue(r['ok'] and r['is_true'] is True)
        r = tools.invoke_tool('check_equation', {'equation': '1 = 2'})
        self.assertTrue(r['ok'] and r['is_true'] is False)
        r = tools.invoke_tool('check_equation', {'equation': r'\sin^2 x + \cos^2 x = 1'})
        self.assertTrue(r['ok'] and r['is_true'] is True)

    def test_latex_codec(self):
        r = tools.invoke_tool('latex_to_equation', {'latex': r'\frac{a+b}{c}', 'output_format': 'all'})
        self.assertTrue(r['ok'])
        for k in ('ast', 'latex', 'mathml', 'openmath_json'):
            self.assertIn(k, r)
        r2 = tools.invoke_tool('equation_to_latex', {'equation': r['ast'], 'input_format': 'openmath_json' if False else 'auto'})
        self.assertTrue(r2['ok'])
        self.assertIn(r'\frac', r2['latex'])
        # editor JS AST directly
        js_ast = {'type': 'math', 'children': [{'type': 'char', 'value': 'x', 'role': 'variable'}, {'type': 'char', 'value': '=', 'role': 'relation'}, {'type': 'char', 'value': '1', 'role': 'number'}]}
        r3 = tools.invoke_tool('equation_to_latex', {'ast': js_ast})
        self.assertTrue(r3['ok'])
        self.assertEqual(r3['latex'], 'x=1')

    def test_natural_language_tools(self):
        r = tools.invoke_tool('natural_language_to_equation', {'text': 'the integral of x squared from zero to one'})
        self.assertTrue(r['ok'])
        self.assertIn(r'\int_{0}^{1}', r['latex'])
        r = tools.invoke_tool('equation_to_natural_language', {'latex': r'\int_0^1 x^2 \, dx'})
        self.assertTrue(r['ok'])
        self.assertIn('integral', r['natural_language'].lower())

    def test_handwriting(self):
        from equation_editor.handwriting_pipeline.strokefont import text_to_strokes
        r = tools.invoke_tool('handwriting_to_equation', {'strokes': text_to_strokes('x+1=2')})
        self.assertTrue(r['ok'])
        self.assertIn('x', r['latex'])
        self.assertGreater(r['confidence'], 0.2)

    def test_balance_tool(self):
        r = tools.invoke_tool('balance_chemical_equation', {'equation': 'MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O'})
        self.assertTrue(r['ok'] and r['verified'])
        self.assertEqual(r['coefficients'], [1, 5, 8, 1, 5, 4])

    def test_suggest(self):
        r = tools.invoke_tool('suggest_next_step', {'equation': 'x^2 - 5x + 6 = 0'})
        self.assertTrue(r['ok'])
        self.assertIn('discriminant', r['next_step'].lower())
        self.assertGreaterEqual(len(r['suggestions']), 2)

    def test_graph(self):
        r = tools.invoke_tool('graph_equation', {'equation': 'y = x^2 - 4'})
        self.assertTrue(r['ok'])
        self.assertIn('<svg', r['svg'])
        self.assertIsNotNone(r['png_base64'])
        r = tools.invoke_tool('graph_equation', {'equation': 'x^2 + y^2 = 25'})
        self.assertTrue(r['ok'])
        self.assertIn('<svg', r['svg'])

    def test_units_matrix(self):
        r = tools.invoke_tool('convert_units', {'query': '72 °F in °C'})
        self.assertTrue(r['ok'])
        self.assertAlmostEqual(r['result'], 22.2222222, places=5)
        r = tools.invoke_tool('matrix_operations', {'operation': 'trace', 'matrix': [[1, 2], [3, 4]]})
        self.assertEqual(r['value'], '5')

    def test_render_and_symbols(self):
        r = tools.invoke_tool('render_equation', {'latex': r'\frac{a}{b}'})
        self.assertTrue(r['ok'])
        self.assertIn('<svg', r['svg'])
        self.assertGreaterEqual(r['svg'].count('<path'), 2)
        r = tools.invoke_tool('search_symbols', {'query': 'integral', 'limit': 5})
        self.assertTrue(r['ok'])
        self.assertGreater(r['count'], 0)


class TestAstBridgeAndDocuments(unittest.TestCase):
    JS_AST = {'version': 1, 'type': 'math', 'style': 'display', 'children': [
        {'type': 'char', 'value': 'x', 'role': 'variable'},
        {'type': 'char', 'value': '=', 'role': 'relation'},
        {'type': 'template', 'template': 'frac', 'slots': [[{'type': 'char', 'value': '1', 'role': 'number'}], [{'type': 'char', 'value': '2', 'role': 'number'}]], 'props': {'variant': 'bar'}},
    ]}

    def test_ast_bridge(self):
        from lxml import etree
        om = ast_bridge.js_ast_to_omml(self.JS_AST)
        xml = etree.tostring(om).decode()
        self.assertIn('oMath', xml)
        self.assertIn('m:f', xml) if 'm:f' in xml else self.assertIn('f>', xml)
        self.assertEqual(ast_bridge.js_ast_to_latex(self.JS_AST), r'x=\frac{1}{2}')

    def test_docx_roundtrip(self):
        res = documents.build_docx('Test Doc', [{'latex': r'x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}', 'ast': self.JS_AST, 'numbered': True}], {'numbered': True})
        self.assertTrue(res['ok'])
        self.assertFalse(res['validation']['errors'])
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'test.docx')
            Path(p).write_bytes(res['bytes'])
            info = documents.inspect_document(p)
            self.assertEqual(info['format'], 'docx')
            self.assertEqual(len(info['equations']), 1)
            self.assertEqual(info['store_records'], 1)
            self.assertFalse(info['validation']['errors'])
            # python-docx can open it
            try:
                from docx import Document
                d = Document(p)
                self.assertIn('Test Doc', [x.text for x in d.paragraphs])
            except ImportError:
                pass
            # modify equation and verify persistence
            kind, ed = documents.open_document(p)
            eq_id = ed.list_equations()[0].eq_id
            ed.replace_equation(eq_id, latex=r'x = 1')
            ed.save(p)
            info2 = documents.inspect_document(p)
            self.assertEqual(info2['equations'][0]['latex'].replace(' ', ''), 'x=1')

    def test_pptx_roundtrip(self):
        res = documents.build_pptx('Test Deck', [{'latex': r'E = mc^2', 'ast': self.JS_AST}], {})
        self.assertTrue(res['ok'])
        self.assertFalse(res['validation']['errors'])
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'test.pptx')
            Path(p).write_bytes(res['bytes'])
            info = documents.inspect_document(p)
            self.assertEqual(info['format'], 'pptx')
            self.assertEqual(len(info['equations']), 1)
            self.assertFalse(info['validation']['errors'])
            try:
                from pptx import Presentation
                prs = Presentation(p)
                self.assertEqual(len(prs.slides), 1)
                self.assertGreaterEqual(len(prs.slides[0].shapes), 1)
            except ImportError:
                pass

    def test_cli_export(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, 'cli.docx')
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                rc = documents.main('export', ['--format', 'docx', '--title', 'CLI', '--latex', 'a^2+b^2=c^2', '--out', out])
            self.assertEqual(rc, 0)
            self.assertIn('"format": "docx"', captured.getvalue())
            self.assertTrue(os.path.exists(out))
            self.assertEqual(documents.inspect_document(out)['format'], 'docx')


class TestMCPProtocol(unittest.TestCase):
    def test_initialize_and_list(self):
        r = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}})
        self.assertEqual(r['result']['protocolVersion'], '2025-06-18')
        self.assertEqual(r['result']['serverInfo']['name'], 'formularly-mcp')
        self.assertIsNone(mcp_server.handle_message({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        r = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
        names = {t['name'] for t in r['result']['tools']}
        for n in TestTools.CORE_TOOLS:
            self.assertIn(n, names)

    def test_tools_call_and_errors(self):
        r = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'solve_equation', 'arguments': {'equation': 'x^2-1=0'}}})
        self.assertFalse(r['result']['isError'])
        self.assertTrue(r['result']['structuredContent']['ok'])
        self.assertEqual(set(r['result']['structuredContent']['solutions']), {'-1', '1'})
        r = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'nope', 'arguments': {}}})
        self.assertIn('error', r)
        self.assertEqual(r['error']['code'], -32602)
        r = mcp_server.handle_message({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'graph_equation', 'arguments': {'equation': 'x^2'}}})
        types = [b['type'] for b in r['result']['content']]
        self.assertIn('resource', types)

    def test_stdio_subprocess(self):
        import subprocess
        msgs = '\n'.join([
            json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}}),
            json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}),
            json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'}),
            json.dumps({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'convert_units', 'arguments': {'query': '1 km to m'}}}),
        ]) + '\n'
        proc = subprocess.run([sys.executable, '-m', 'equation_editor', 'mcp', '--stdio'], input=msgs, text=True, encoding="utf-8", capture_output=True, timeout=30, cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0]['result']['serverInfo']['name'], 'formularly-mcp')
        self.assertGreaterEqual(len(lines[1]['result']['tools']), 16)
        self.assertAlmostEqual(lines[2]['result']['structuredContent']['result'], 1000.0)

    def test_http_mcp_server(self):
        import urllib.request
        srv = mcp_server.make_http_server('127.0.0.1', 0); srv.quiet = True
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{port}/mcp', data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'balance_chemical_equation', 'arguments': {'equation': 'H2 + O2 -> H2O'}}}).encode(), headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode())
            self.assertEqual(data['result']['structuredContent']['equation'], '2H2 + O2 -> 2H2O')
            health_req = urllib.request.Request(f'http://127.0.0.1:{port}/health', headers={'X-Formularly-Client': 'local'})
            with urllib.request.urlopen(health_req, timeout=10) as r:
                self.assertTrue(json.loads(r.read().decode())['ok'])
        finally:
            srv.shutdown(); srv.server_close()


class TestHTTPServer(unittest.TestCase):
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
        cls.srv.shutdown(); cls.srv.server_close()

    def get_json(self, path):
        req = urllib.request.Request(self.base + path, headers={'X-Formularly-Client': 'local'})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())

    def post_json(self, path, payload, raw=False):
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'})
        with urllib.request.urlopen(req, timeout=40) as r:
            data = r.read()
            return (data, r.headers) if raw else json.loads(data.decode())

    def test_health_and_static(self):
        h = self.get_json('/api/health')
        self.assertTrue(h['ok'])
        self.assertGreaterEqual(h['tools'], 16)
        with urllib.request.urlopen(self.base + '/', timeout=10) as r:
            html = r.read().decode()
        self.assertIn('Formularly', html)

    def test_tools_call(self):
        r = self.post_json('/api/tools/call', {'name': 'math:solve_equation', 'arguments': {'latex': 'x^2 - 5x + 6 = 0', 'variable': 'x'}})
        self.assertTrue(r['ok'])
        self.assertEqual(r['result']['solutions'], ['2', '3'])
        r = self.post_json('/api/tools/call', {'name': 'convert_units', 'arguments': {'query': '1 km to m'}})
        self.assertAlmostEqual(r['result']['result'], 1000.0)

    def test_export_endpoints(self):
        data, headers = self.post_json('/api/export/docx', {'title': 'API Test', 'latex': 'a^2 + b^2 = c^2'}, raw=True)
        self.assertTrue(data.startswith(b'PK'))
        self.assertIn('wordprocessingml', headers.get('Content-Type', ''))
        data, headers = self.post_json('/api/export/pptx', {'title': 'API Deck', 'latex': 'E=mc^2'}, raw=True)
        self.assertTrue(data.startswith(b'PK'))
        data, headers = self.post_json('/api/export/svg', {'latex': r'\frac{a}{b}'}, raw=True)
        self.assertIn(b'<svg', data)
        data, headers = self.post_json('/api/export/png', {'latex': r'\frac{a}{b}'}, raw=True)
        self.assertTrue(data.startswith(b'\x89PNG'))

    def test_presets(self):
        r = self.get_json('/api/presets')
        self.assertGreaterEqual(len(r['presets']), 12)
        with urllib.request.urlopen(self.base + '/presets/Equa%20STIX%2010.eqp', timeout=10) as resp:
            text = resp.read().decode()
        self.assertIn('[Styles]', text)
        self.assertIn('[Spacing]', text)

    def test_collab(self):
        r = self.post_json('/api/collab/demo-room', {'type': 'state', 'doc': {'type': 'math', 'children': []}, 'sender': 'test'})
        self.assertTrue(r['ok'])
        st = self.get_json('/api/collab/demo-room')
        self.assertEqual(st['state']['sender'], 'test')

    def test_office_static(self):
        with urllib.request.urlopen(self.base + '/office/word-addin/taskpane.html', timeout=10) as r:
            html = r.read().decode()
        self.assertIn('Formularly for Word', html)
        with urllib.request.urlopen(self.base + '/app/js/core/omml.js', timeout=10) as r:
            self.assertIn(b'toOmml', r.read())


if __name__ == '__main__':
    unittest.main(verbosity=2)
