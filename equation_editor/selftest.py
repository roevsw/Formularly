"""Quick built-in self-test (`python3 -m equation_editor selftest`)."""
from __future__ import annotations
import json
import sys


def run_selftest() -> int:
    from .tools import invoke_tool, TOOLS
    from .chemistry import balance_equation
    from .units import parse_query
    from .documents import build_docx
    from .mcp_server import handle_message
    checks = []
    def check(name, cond, detail=''):
        checks.append((name, bool(cond), detail))
        print(('✓' if cond else '✗'), name, detail)
    check('tool registry exposes >=16 tools', len([t for t in TOOLS if t['name'] in {
        'solve_equation','simplify_expression','expand_expression','differentiate','integrate','latex_to_equation',
        'equation_to_latex','natural_language_to_equation','equation_to_natural_language','handwriting_to_equation',
        'check_equation','balance_chemical_equation','suggest_next_step','graph_equation','convert_units','matrix_operations'}]) == 16)
    r = invoke_tool('solve_equation', {'equation': 'x^2 - 5x + 6 = 0'})
    check('solve x²−5x+6=0', r.get('ok') and r.get('solutions') == ['2', '3'], str(r.get('solutions')))
    r = invoke_tool('differentiate', {'expression': 'x^2*sin(x)'})
    check('differentiate x² sin x', r.get('ok') and 'cos' in (r.get('derivative') or ''), str(r.get('derivative')))
    r = invoke_tool('integrate', {'expression': r'\int_0^1 x^2 \, dx'})
    check('integrate ∫₀¹ x² dx = 1/3', r.get('ok') and str(r.get('result')) in ('1/3', '0.333333333333333'), str(r.get('result')))
    b = balance_equation('C3H8 + O2 -> CO2 + H2O')
    check('balance propane combustion', b['verified'] and b['coefficients'] == [1, 5, 3, 4], b['equation'])
    u = parse_query('60 mph to m/s')
    check('convert 60 mph to m/s', abs(u['result'] - 26.8224) < 1e-6, u['formatted'])
    r = invoke_tool('check_equation', {'equation': '(x+1)^2 = x^2 + 2x + 1'})
    check('check identity', r.get('ok') and r.get('is_true') is True)
    r = invoke_tool('matrix_operations', {'operation': 'determinant', 'matrix': [[1, 2], [3, 4]]})
    check('matrix determinant', r.get('ok') and r.get('value') == '-2', r.get('summary'))
    d = build_docx('Self test', [{'latex': r'x = \frac{-b \pm \sqrt{b^2-4ac}}{2a}'}], {})
    check('build valid .docx', d['ok'] and not d['validation']['errors'], f"{len(d['bytes'])} bytes")
    init = handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}})
    check('MCP initialize', init and init['result']['serverInfo']['name'] == 'formularly-mcp')
    failed = [c for c in checks if not c[1]]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(run_selftest())
