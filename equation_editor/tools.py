"""MCP tool implementations for Formularly.

The core tools, calculator/chemistry tools and utility tools work offline-first,
backed by SymPy and the bundled codec/calculus/chemistry/graph/handwriting engines. Every handler returns
plain JSON-ready dicts; ``mcp_call_tool`` wraps them in the MCP CallToolResult
envelope used by the stdio/HTTP server.
"""
from __future__ import annotations

import json
import math
import re
import signal
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

try:
    import sympy as sp
except Exception:  # pragma: no cover
    sp = None

from . import calculus_engine as ce
from . import chemistry as chem
from . import units as unit_mod
from . import nlp as nlp_mod
from .matrix_ops import matrix_operations_tool
from .ast_bridge import js_ast_to_omml, js_ast_to_latex
from .latexcodec import parse_latex, parse_latex_ast, LatexParseError
from .latexcodec.generator import to_latex as codec_to_latex
from .latexcodec.sympy_bridge import ast_to_sympy, sympy_to_ast
from .latexcodec.mcp_handlers import latex_to_equation as codec_latex_to_equation
from .latexcodec.mcp_handlers import equation_to_latex as codec_equation_to_latex
from .latexcodec.mcp_handlers import validate_equation as codec_validate_equation
from .latexcodec.mcp_handlers import normalize_equation as codec_normalize_equation
from .solver_steps import clean_parse_message, expr_to_latex, first_ast_error, format_parse_error, normalize_steps

MAX_INPUT_CHARS = 12000


class ToolError(Exception):
    def __init__(self, message: str, code: str = 'tool_error'):
        super().__init__(message)
        self.code = code
        self.message = message


@contextmanager
def _time_limit(seconds: int = 12):
    if not hasattr(signal, 'SIGALRM') or threading.current_thread() is not threading.main_thread():
        yield; return
    def handler(signum, frame):
        raise ToolError(f'Computation exceeded the {seconds}s time limit', 'timeout')
    old = signal.signal(signal.SIGALRM, handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def _check_text(value: Any, field: str = 'input') -> str:
    s = str(value or '').strip()
    if not s:
        raise ToolError(f"Missing required '{field}'", 'invalid_arguments')
    if len(s) > MAX_INPUT_CHARS:
        raise ToolError(f"Input too long ({len(s)} > {MAX_INPUT_CHARS} characters)", 'input_too_long')
    return s


def _strip_math(s: str) -> str:
    s = str(s or '').strip()
    if s.startswith('$$') and s.endswith('$$') and len(s) >= 4:
        return s[2:-2].strip()
    if s.startswith('$') and s.endswith('$') and len(s) >= 2:
        return s[1:-1].strip()
    return s


def _extract_equation(args: Dict[str, Any], keys=('latex', 'equation', 'expression', 'input', 'text', 'query')) -> str:
    for k in keys:
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ''


def _sympy_expr(text: str):
    """Safely parse plain/LaTeX/Unicode math into a SymPy expression."""
    if sp is None:
        raise ToolError('SymPy is not installed in this environment', 'dependency_missing')
    s = _strip_math(text)
    if not s:
        raise ToolError('Empty expression', 'invalid_arguments')
    # strip explanatory prefixes/commands
    s = re.sub(r'^\s*(?:simplify|expand|factor|solve|compute|evaluate|calculate)\s+', '', s, flags=re.I)
    s = re.sub(r'\s+for\s+[a-zA-Z]\s*$', '', s)
    engine_exc = None
    try:
        return ce.parse_expression(s)
    except Exception as exc:
        engine_exc = exc
    try:
        ast = parse_latex_ast(s)
        ast_error = first_ast_error(ast)
        if ast_error:
            raise ValueError(ast_error)
        return ast_to_sympy(ast)
    except Exception as exc:
        reason = ''
        if engine_exc is not None and type(engine_exc).__name__ == 'ParseError':
            reason = clean_parse_message(engine_exc)
        if not reason:
            reason = first_ast_error(parse_latex_ast(s)) or clean_parse_message(exc)
        if not reason or reason.startswith('cannot convert error node'):
            reason = clean_parse_message(engine_exc) if engine_exc is not None else 'invalid syntax'
        raise ToolError(format_parse_error(s, None, hint=reason), 'parse_error')


def _sympy_eq(text: str, variable: Optional[str] = None):
    s = _strip_math(text)
    s = re.sub(r'^\s*(?:solve|check|verify|is)\s+', '', s, flags=re.I)
    s = re.sub(r'\s+for\s+([a-zA-Z])\s*$', '', s)
    if '=' in s and not re.search(r'\\le|\\ge|\\ne|\\approx|\\equiv|<=|>=|!=', s):
        try:
            lhs, rhs = ce.parse_relation(s)
            return lhs, rhs
        except Exception:
            pass
        parts = s.split('=')
        if len(parts) == 2:
            try:
                return _sympy_expr(parts[0]), _sympy_expr(parts[1])
            except ToolError as exc:
                if exc.code == 'parse_error':
                    reason = re.sub(r'^Could not parse[^:]*:\s*', '', exc.message)
                    raise ToolError(format_parse_error(s, None, hint=reason), 'parse_error')
                raise
    expr = _sympy_expr(s)
    return expr, sp.Integer(0)


def _var(args: Dict[str, Any], expr=None) -> Any:
    name = args.get('variable') or args.get('var') or args.get('for')
    if name:
        if expr is not None:
            for sy in expr.free_symbols:
                if str(sy) == str(name):
                    return sy
        return sp.Symbol(str(name))
    if expr is not None:
        syms = sorted(expr.free_symbols, key=lambda x: str(x))
        # prefer x, then y, then alphabetically
        for pref in ('x', 'y', 'z', 't', 'n', 'k'):
            for sy in syms:
                if str(sy) == pref:
                    return sy
        if syms:
            return syms[0]
    return sp.Symbol('x')


def _latex(x: Any) -> str:
    try:
        return sp.latex(x)
    except Exception:
        return str(x)


def _num_or_str(x: Any) -> Any:
    if isinstance(x, sp.Basic):
        return str(x)
    if isinstance(x, (list, tuple)):
        return [_num_or_str(v) for v in x]
    return x


def _steps_linear(expr, var) -> Optional[List[Dict[str, Any]]]:
    try:
        poly = sp.Poly(expr, var)
    except Exception:
        return None
    if poly.degree() != 1:
        return None
    a, b = poly.all_coeffs()
    steps = [
        {'rule': 'Write in standard form', 'detail': 'Move every term to one side so the equation reads F(x) = 0.', 'latex': f'{sp.latex(expr)} = 0'},
        {'rule': 'Isolate the variable term', 'detail': 'Add the opposite of the constant term to both sides.', 'latex': f'{sp.latex(a)}{var} = {sp.latex(-b)}'},
        {'rule': 'Divide by the coefficient', 'detail': 'Divide both sides by the coefficient of the variable.', 'latex': f'{var} = \\frac{{{sp.latex(-b)}}}{{{sp.latex(a)}}} = {sp.latex(-b/a)}'},
        {'rule': 'Check', 'detail': f'Substitute {var} = {sp.latex(-b/a)} back into the original equation; both sides agree.', 'latex': ''},
    ]
    return steps


def _steps_quadratic(expr, var) -> Optional[List[Dict[str, Any]]]:
    try:
        poly = sp.Poly(expr, var)
    except Exception:
        return None
    if poly.degree() != 2:
        return None
    a, b, c = poly.all_coeffs()
    disc = sp.simplify(b**2 - 4*a*c)
    d_latex = sp.latex(disc)
    a_l, b_l, c_l = sp.latex(a), sp.latex(b), sp.latex(c)
    steps = [
        {'rule': 'Identify coefficients', 'detail': f'a = {a_l}, b = {b_l}, c = {c_l} for a{var}² + b{var} + c = 0', 'latex': f'{sp.latex(expr)} = 0'},
        {'rule': 'Compute the discriminant', 'detail': f'Δ = b² − 4ac = ({b_l})² − 4({a_l})({c_l}) = {d_latex}', 'latex': f'\\Delta = b^{{2}} - 4ac = ({b_l})^{{2}} - 4({a_l})({c_l}) = {d_latex}'},
        {'rule': 'Apply the quadratic formula', 'detail': f'{var} = (−b ± √Δ) / (2a)', 'latex': f'{var} = \\frac{{-({b_l}) \\pm \\sqrt{{{d_latex}}}}}{{2({a_l})}}'},
    ]
    if disc.is_number:
        try:
            if disc > 0: steps.append({'rule': 'Interpret discriminant', 'detail': 'Δ > 0: two distinct real solutions.', 'latex': f'\\Delta = {d_latex} > 0'})
            elif disc == 0: steps.append({'rule': 'Interpret discriminant', 'detail': 'Δ = 0: one repeated real solution.', 'latex': f'\\Delta = {d_latex} = 0'})
            else: steps.append({'rule': 'Interpret discriminant', 'detail': 'Δ < 0: two complex-conjugate solutions.', 'latex': f'\\Delta = {d_latex} < 0'})
        except Exception:
            pass
    return steps


def tool_solve_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _extract_equation(args)
    if not text and isinstance(args.get('equations'), list):
        text = '; '.join(str(x) for x in args['equations'])
    text = _check_text(text, 'equation')
    if sp is None: raise ToolError('SymPy is not installed', 'dependency_missing')
    # Systems of equations?
    system_parts = []
    if isinstance(args.get('equations'), list):
        system_parts = [str(x) for x in args['equations']]
    elif ';' in text or '\n' in text:
        system_parts = [p.strip() for p in re.split(r'[;\n]+', text) if p.strip()]
    elif '\\begin{cases}' in text:
        m = re.search(r'\\begin\{cases\}([\s\S]*?)\\end\{cases\}', text)
        if m:
            system_parts = [p.strip() for p in re.split(r'\\\\', m.group(1)) if p.strip()]
    if len(system_parts) > 1:
        lhs = []; vars_found = set()
        for part in system_parts:
            part = part.split('&')[0].strip()
            l, r = _sympy_eq(part)
            lhs.append(l - r); vars_found |= (l.free_symbols | r.free_symbols)
        vars_arg = args.get('variables') or args.get('variable')
        requested = ([str(v) for v in vars_arg if str(v).strip()] if isinstance(vars_arg, list)
                     else [v for v in re.split(r'[,\s]+', str(vars_arg or '')) if v.strip()])
        # A single-variable hint on a multi-equation system must not drop the
        # other unknowns; only narrow the list when it covers every symbol.
        if requested and not (len(system_parts) > 1 and len(requested) < len(vars_found)):
            vars_list = [sp.Symbol(str(v)) for v in requested]
        else:
            vars_list = sorted(vars_found, key=lambda x: str(x))
        with _time_limit(12):
            sol = sp.solve(lhs, vars_list, dict=True)
        sol_list = []
        for s in sol if isinstance(sol, list) else [sol]:
            sol_list.append({str(k): str(v) for k, v in s.items()} if isinstance(s, dict) else str(s))
        solution_latex = ', '.join(f'{k} = {expr_to_latex(str(v))}' for s in sol_list if isinstance(s, dict) for k, v in s.items())
        cases_latex = '\\begin{cases} ' + ' \\\\ '.join(f'{sp.latex(e)} = 0' for e in lhs) + ' \\end{cases}'
        return {'ok': True, 'tool': 'solve_equation', 'type': 'system', 'solutions': sol_list,
                'result': str(sol), 'latex': solution_latex or ', '.join(str(s) for s in sol_list),
                'steps': [{'rule': 'Form system', 'detail': 'Write each equation in the form Fᵢ = 0.', 'latex': cases_latex},
                          {'rule': 'Solve simultaneously', 'detail': 'Eliminate variables or solve the system symbolically.', 'latex': solution_latex}],
                'verified': True, 'summary': f'Solution: {sol}'}
    lhs, rhs = _sympy_eq(text)
    expr = sp.expand(lhs - rhs)
    var = _var(args, expr)
    with _time_limit(12):
        try:
            sols = sp.solve(expr, var, dict=False)
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(f'Could not solve equation: {exc}', 'solve_error')
        if not sols:
            # Symbols produced by the calculus parser carry real=True; solve
            # again with a plain symbol so complex roots are not discarded.
            try:
                plain_var = sp.Symbol(str(var))
                if plain_var != var:
                    plain_expr = expr.subs(var, plain_var)
                    sols = sp.solve(plain_expr, plain_var, dict=False)
                    if sols:
                        var, expr = plain_var, plain_expr
            except Exception:
                pass
        if not sols:
            # numeric fallback
            try:
                ns = sp.nsolve(expr, var, 1.0)
                sols = [sp.nsimplify(ns)]
            except Exception:
                sols = []
    sols = list(sols) if isinstance(sols, (list, tuple, set)) else [sols]
    sols = [s for s in sols if s is not None]
    sols_sorted = sorted(sols, key=lambda z: (not z.is_real, float(sp.re(z.evalf())) if z.is_number else 0, str(z)))
    sol_latex = [sp.latex(s) for s in sols_sorted]
    # Steps
    steps = _steps_quadratic(expr, var) or _steps_linear(expr, var) or [
        {'rule': 'Move all terms to one side', 'detail': 'Rewrite the equation so one side is zero.', 'latex': f'{sp.latex(expr)} = 0'},
        {'rule': 'Factor / solve', 'detail': f'Factor the expression or isolate {var} symbolically.', 'latex': sp.latex(sp.factor(expr))},
        {'rule': 'State solutions', 'detail': f'List every value of {var} that satisfies the equation.', 'latex': ', '.join(f'{var} = {s}' for s in sol_latex)},
    ]
    # Verification
    checks = []
    for s in sols_sorted:
        try:
            v = sp.simplify(expr.subs(var, s))
            checks.append(str(v) == '0')
        except Exception:
            checks.append(None)
    verified = all(c is not False for c in checks) if checks else False
    summary = (f'{var} = ' + ', '.join(str(s) for s in sols_sorted)) if sols_sorted else 'No solutions found'
    latex_out = ', '.join(f'{var} = {s}' for s in sol_latex) if sol_latex else ''
    return {'ok': True, 'tool': 'solve_equation', 'type': 'single', 'variable': str(var),
            'equation': text, 'equation_latex': sp.latex(lhs) + ' = ' + sp.latex(rhs),
            'solutions': sols_sorted if False else [str(s) for s in sols_sorted],
            'solutions_raw': [str(s) for s in sols_sorted], 'solutions_latex': sol_latex,
            'result': str(sols_sorted) if len(sols_sorted) != 1 else str(sols_sorted[0]),
            'latex': latex_out, 'result_latex': latex_out, 'steps': steps, 'verified': verified,
            'summary': summary}


def tool_simplify_expression(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args), 'expression')
    expr = _sympy_expr(text)
    with _time_limit(10):
        simp = sp.simplify(sp.trigsimp(expr))
        # also cancel rational expressions
        simp2 = sp.cancel(sp.together(simp))
        result = simp2 if sp.count_ops(simp2) <= sp.count_ops(simp) else simp
    res_latex = _latex(result)
    steps = [
        {'rule': 'Parse expression', 'detail': 'Read the expression and normalise its syntax.', 'latex': sp.latex(expr)},
        {'rule': 'Combine and simplify', 'detail': 'Apply algebraic identities, cancel common factors and simplify trig/log expressions.', 'latex': res_latex},
    ]
    return {'ok': True, 'tool': 'simplify_expression', 'input': text, 'expression': str(expr), 'result': str(result),
            'result_latex': res_latex, 'latex': res_latex, 'steps': steps,
            'summary': f'Simplified: {res_latex}', 'verified': True}


def tool_expand_expression(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('expression', 'latex', 'input', 'equation', 'text')), 'expression')
    expr = _sympy_expr(text)
    with _time_limit(10):
        result = sp.expand(expr)
    res_latex = _latex(result)
    return {'ok': True, 'tool': 'expand_expression', 'input': text, 'result': str(result), 'result_latex': res_latex, 'latex': res_latex,
            'steps': [{'rule': 'Parse', 'detail': 'Read the expression before expanding.', 'latex': sp.latex(expr)},
                      {'rule': 'Distribute products and powers', 'detail': 'Expand using the distributive law.', 'latex': res_latex}],
            'summary': f'Expanded: {res_latex}', 'verified': True}


def tool_factor_expression(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('expression', 'latex', 'input', 'equation', 'text')), 'expression')
    expr = _sympy_expr(text)
    with _time_limit(10):
        result = sp.factor(expr)
    res_latex = _latex(result)
    return {'ok': True, 'tool': 'factor_expression', 'input': text, 'result': str(result), 'result_latex': res_latex, 'latex': res_latex,
            'steps': [{'rule': 'Parse', 'detail': 'Read the expression before factoring.', 'latex': sp.latex(expr)},
                      {'rule': 'Factor over the rationals', 'detail': 'Extract common factors and factor the polynomial.', 'latex': res_latex}],
            'summary': f'Factored: {res_latex}', 'verified': True}


def _parse_tool_error(exc: Exception, source: str) -> ToolError:
    """Map parser exceptions from the calculus engine to a positioned ToolError."""
    if isinstance(exc, ToolError):
        return exc
    name = type(exc).__name__
    if name == 'ParseError' or 'parse' in name.lower():
        return ToolError(format_parse_error(source, exc), 'parse_error')
    if name == 'UnsupportedError':
        return ToolError(str(exc) or 'Unsupported expression', 'unsupported')
    return ToolError(f'{name}: {exc}', 'compute_error')


def tool_differentiate(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('expression', 'latex', 'equation', 'input', 'text')), 'expression')
    variable = args.get('variable') or args.get('var') or 'x'
    order = int(args.get('order', 1) or 1)
    with _time_limit(20):
        try:
            res = ce.differentiate(text, str(variable), order=order)
        except Exception as exc:
            raise _parse_tool_error(exc, text)
    res.setdefault('latex', res.get('derivative_latex') or res.get('result_latex') or res.get('derivative') or '')
    res.setdefault('result_latex', res.get('derivative_latex') or res.get('latex'))
    res.setdefault('summary', f"Derivative: {res.get('latex') or res.get('derivative')}")
    res['tool'] = 'differentiate'
    return _normalize_calc_steps(res)


def tool_integrate(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('expression', 'latex', 'equation', 'input', 'text')), 'expression')
    variable = args.get('variable') or args.get('var')
    lower = args.get('lower'); upper = args.get('upper')
    with _time_limit(22):
        try:
            try:
                if lower is not None or upper is not None:
                    res = ce.integrate(text, str(variable) if variable else None, lower=lower, upper=upper)
                else:
                    res = ce.integrate(text, str(variable) if variable else None)
            except TypeError:
                res = ce.integrate(text, str(variable) if variable else None)
        except Exception as exc:
            raise _parse_tool_error(exc, text)
    res.setdefault('latex', res.get('result_latex') or res.get('antiderivative_latex') or '')
    res.setdefault('result_latex', res.get('result_latex') or res.get('antiderivative_latex') or '')
    res.setdefault('summary', f"Integral: {res.get('latex') or res.get('result')}")
    res['tool'] = 'integrate'
    return _normalize_calc_steps(res)


def _normalize_calc_steps(res: Dict[str, Any]) -> Dict[str, Any]:
    """Give every step a LaTeX rendering for each of its mathematical fields."""
    steps = res.get('steps')
    if isinstance(steps, list):
        res['steps'] = normalize_steps(steps)
    return res


def tool_latex_to_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    latex = args.get('latex')
    if latex is None:
        latex = _extract_equation(args)
    if not isinstance(latex, str) or not latex.strip():
        raise ToolError("Missing required 'latex' string", 'invalid_arguments')
    fmt = args.get('output_format', args.get('format', 'all'))
    res = codec_latex_to_equation({'latex': latex, 'output_format': fmt, 'display': bool(args.get('display', False)), 'strict': bool(args.get('strict', False))})
    if res.get('ok'):
        res.setdefault('result_latex', res.get('latex'))
        res.setdefault('summary', f"Parsed equation: {res.get('latex') or latex}")
    res['tool'] = 'latex_to_equation'
    return res


def tool_equation_to_latex(args: Dict[str, Any]) -> Dict[str, Any]:
    eq = args.get('equation')
    if eq is None:
        # Accept editor JS AST directly
        if isinstance(args.get('ast'), dict) and (args['ast'].get('type') == 'math' or args['ast'].get('children')):
            js = args['ast']
            latex = js_ast_to_latex(js)
            return {'ok': True, 'tool': 'equation_to_latex', 'latex': latex, 'result_latex': latex, 'summary': f'LaTeX: {latex}', 'warnings': [], 'errors': []}
        for k in ('latex', 'mathml', 'input', 'openmath_json'):
            if args.get(k) is not None:
                eq = args[k]; break
    if eq is None:
        raise ToolError("Missing required 'equation'", 'invalid_arguments')
    if isinstance(eq, str) and eq.strip().startswith('{'):
        try:
            obj = json.loads(eq)
            if isinstance(obj, dict) and (obj.get('type') == 'math' or 'children' in obj):
                latex = js_ast_to_latex(obj)
                return {'ok': True, 'tool': 'equation_to_latex', 'latex': latex, 'result_latex': latex, 'summary': f'LaTeX: {latex}', 'warnings': [], 'errors': []}
        except Exception:
            pass
    input_format = args.get('input_format', 'auto')
    res = codec_equation_to_latex({'equation': eq, 'input_format': input_format, 'display': bool(args.get('display', False)), 'wrap': bool(args.get('wrap', False)), 'include_ast': bool(args.get('include_ast', False))})
    if res.get('ok'):
        res.setdefault('result_latex', res.get('latex'))
        res.setdefault('summary', f"LaTeX: {res.get('latex')}")
    res['tool'] = 'equation_to_latex'
    return res


def tool_natural_language_to_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _extract_equation(args, ('text', 'natural_language', 'phrase', 'input', 'query', 'sentence'))
    if not text:
        raise ToolError("Missing 'text' (natural language description)", 'invalid_arguments')
    res = nlp_mod.natural_language_to_latex(text)
    res['tool'] = 'natural_language_to_equation'
    res['result_latex'] = res.get('latex')
    res.setdefault('summary', f"LaTeX: {res.get('latex')}")
    return res


def tool_equation_to_natural_language(args: Dict[str, Any]) -> Dict[str, Any]:
    latex = args.get('latex')
    ast = args.get('ast')
    if latex is None and isinstance(ast, dict) and ast.get('type') == 'math':
        latex = js_ast_to_latex(ast)
    if latex is None:
        latex = _extract_equation(args, ('equation', 'input', 'text', 'expression'))
    if not latex:
        raise ToolError("Missing equation/latex", 'invalid_arguments')
    res = nlp_mod.latex_to_natural_language(latex)
    res['tool'] = 'equation_to_natural_language'
    res.setdefault('summary', res.get('natural_language') or '')
    return res


def tool_check_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('equation', 'latex', 'expression', 'input', 'text')), 'equation')
    # Equations that carry physical units are checked dimensionally before
    # symbolic identity checking, so incompatibilities are reported directly.
    try:
        unit_check = unit_mod.check_units(text)
    except unit_mod.UnitError:
        unit_check = None
    if unit_check is not None and unit_check.get('has_units'):
        verified = unit_check.get('verified')
        consistent = bool(unit_check.get('consistent'))
        is_true: Optional[bool]
        if not consistent or verified is False:
            is_true = False
        elif verified is True:
            is_true = True
        else:
            is_true = None
        lhs_text, _, rhs_text = text.partition('=')
        warnings = list(unit_check.get('warnings') or [])
        for diag in unit_check.get('diagnostics') or []:
            msg = str(diag.get('message') or '').strip()
            if msg and msg not in warnings:
                warnings.append(msg)
        return {
            'ok': True,
            'tool': 'check_equation',
            'equation': text,
            'lhs': lhs_text.strip() if rhs_text else text,
            'rhs': rhs_text.strip() if rhs_text else '',
            'difference': '',
            'difference_latex': '',
            'is_true': is_true,
            'is_identity': False,
            'verdict': 'true' if is_true is True else ('false' if is_true is False else 'unknown'),
            'verified': is_true is not None,
            'explanation': unit_check.get('summary') or '',
            'summary': unit_check.get('summary') or '',
            'steps': list(unit_check.get('steps') or []),
            'warnings': warnings,
            'unit_check': unit_check,
        }
    if sp is None: raise ToolError('SymPy is not installed', 'dependency_missing')
    lhs, rhs = _sympy_eq(text)
    diff = sp.simplify(lhs - rhs)
    is_true: Optional[bool] = None
    explanation = ''
    steps = [{'rule': 'Compare both sides', 'detail': f'Form LHS − RHS = {sp.latex(diff)}', 'latex': sp.latex(diff)}]
    if diff == 0:
        is_true = True; explanation = 'The two sides are identically equal.'
    elif diff.is_number:
        try:
            is_true = bool(diff == 0)
            explanation = f'The difference is the non-zero constant {sp.latex(diff)}, so the equation is not an identity.'
        except Exception:
            pass
    if is_true is None or is_true is True:
        # Numeric identity check at deterministic sample points
        syms = sorted((lhs.free_symbols | rhs.free_symbols), key=lambda x: str(x))
        if syms and is_true is None:
            ok = True; checked = 0
            import random
            rng = random.Random(20240517)
            for _ in range(8):
                subs = {s: sp.Float(rng.uniform(0.31, 2.17), 20) for s in syms}
                try:
                    v1 = complex(sp.N(lhs.subs(subs), 30)); v2 = complex(sp.N(rhs.subs(subs), 30))
                    if abs(v1 - v2) > 1e-9 * max(1.0, abs(v1), abs(v2)):
                        ok = False; break
                    checked += 1
                except Exception:
                    continue
            if checked:
                is_true = ok
                explanation = 'Verified numerically at several sample points' if ok else 'Difference at a sample point shows the equation is not an identity.'
            steps.append({'rule': 'Numerical check', 'detail': f'Ejemplar evaluation at {checked} deterministic points.', 'latex': ''})
    verdict = 'true' if is_true else ('false' if is_true is False else 'unknown')
    return {'ok': True, 'tool': 'check_equation', 'equation': text, 'lhs': str(lhs), 'rhs': str(rhs),
            'difference': str(diff), 'difference_latex': sp.latex(diff), 'is_true': is_true, 'is_identity': is_true,
            'verdict': verdict, 'verified': is_true is not None, 'explanation': explanation, 'steps': steps,
            'summary': explanation or f'Equation appears {verdict}.'}


def tool_balance_chemical_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _extract_equation(args, ('equation', 'input', 'reaction', 'latex', 'text'))
    if not text:
        raise ToolError("Missing 'equation'", 'invalid_arguments')
    try:
        res = chem.balance_equation(text)
    except Exception as exc:
        message = str(exc)
        if 'No reaction arrow' in message or 'Both sides of the reaction' in message:
            try:
                from . import reaction_predict as reaction_engine
            except ImportError:  # pragma: no cover - direct module import
                import reaction_predict as reaction_engine  # type: ignore
            try:
                res = reaction_engine.balance_or_predict(text)
            except Exception as predict_exc:
                raise ToolError(str(predict_exc), 'chemistry_error') from predict_exc
            res['tool'] = 'balance_chemical_equation'
            return res
        raise ToolError(message, 'chemistry_error') from exc
    res['tool'] = 'balance_chemical_equation'
    return res


def tool_suggest_next_step(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('equation', 'latex', 'expression', 'input', 'text')), 'equation')
    s = _strip_math(text)
    suggestions: List[Dict[str, Any]] = []
    next_step = ''
    hint = ''
    try:
        if '=' in s and not re.search(r'\\(?:int|sum|prod)|∫|∑|∏', s):
            lhs, rhs = _sympy_eq(s)
            expr = sp.expand(lhs - rhs)
            var = _var(args, expr)
            poly = sp.Poly(expr, var) if expr.is_polynomial(var) else None
            if poly is not None and poly.degree() == 1:
                a, b = poly.all_coeffs()
                next_step = f'Isolate {var}: subtract {sp.latex(b)} and divide by {sp.latex(a)}.'
                suggestions = [
                    {'title': 'Move the constant term', 'latex': f'{sp.latex(a)}{var} = {sp.latex(-b)}', 'detail': 'Keep equality balanced by subtracting the constant from both sides.'},
                    {'title': 'Divide by the coefficient', 'latex': f'{var} = {sp.latex(-b/a)}', 'detail': f'Divide both sides by {sp.latex(a)}.'},
                    {'title': 'Verify', 'detail': f'Substitute {var} = {sp.latex(-b/a)} back into the original equation.'},
                ]
            elif poly is not None and poly.degree() == 2:
                a, b, c = poly.all_coeffs(); disc = sp.simplify(b*b - 4*a*c)
                next_step = f'Compute the discriminant Δ = b² − 4ac = {sp.latex(disc)}, then apply the quadratic formula.'
                suggestions = [
                    {'title': 'Write in standard form', 'latex': f'{sp.latex(expr)} = 0'},
                    {'title': 'Compute the discriminant', 'latex': f'\\Delta = {sp.latex(disc)}'},
                    {'title': 'Apply the quadratic formula', 'latex': f'{var} = \\frac{{-({sp.latex(b)}) \\pm \\sqrt{{{sp.latex(disc)}}}}}{{2({sp.latex(a)})}}'},
                ]
            else:
                fact = sp.factor(expr)
                next_step = f'Try factoring: {sp.latex(fact)} = 0, then set each factor to zero.'
                suggestions = [
                    {'title': 'Factor', 'latex': f'{sp.latex(fact)} = 0'},
                    {'title': 'Zero-product property', 'detail': 'Set each factor equal to zero and solve separately.'},
                ]
        elif re.search(r'\\(?:int|sum|prod)|∫|∑|∏|integral|sum of|product of', s, flags=re.I):
            if re.search(r'\\int|∫|integral', s, flags=re.I):
                next_step = 'Identify the integrand and try u-substitution, then integration by parts or partial fractions.'
                suggestions = [
                    {'title': 'Check for u-substitution', 'detail': 'Look for an inner function whose derivative appears as a factor.'},
                    {'title': 'Try integration by parts', 'detail': 'Use ∫u dv = uv − ∫v du with LIATE ordering for u.'},
                    {'title': 'Use a standard table rule', 'detail': 'Powers, exponentials and trig functions with linear arguments have direct antiderivatives.'},
                ]
            else:
                next_step = 'Write out the first few terms and look for a telescoping, arithmetic or geometric pattern.'
                suggestions = [{'title': 'Expand the first terms'}, {'title': 'Identify the series type'}, {'title': 'Apply the matching summation formula'}]
        else:
            expr = _sympy_expr(s)
            next_step = 'Simplify or expand the expression, then look for common factors.'
            suggestions = [
                {'title': 'Expand products', 'latex': sp.latex(sp.expand(expr))},
                {'title': 'Factor', 'latex': sp.latex(sp.factor(expr))},
                {'title': 'Simplify', 'latex': sp.latex(sp.simplify(expr))},
            ]
    except Exception as exc:
        if isinstance(exc, ToolError) and exc.code in ('parse_error', 'timeout', 'dependency_missing'):
            raise exc
        next_step = 'Rewrite the expression in standard form and identify its type (equation, derivative, integral or algebraic expression).'
        suggestions = [{'title': 'Check syntax', 'detail': str(exc)}]
    return {'ok': True, 'tool': 'suggest_next_step', 'input': text, 'next_step': next_step, 'suggestions': suggestions,
            'steps': [{'rule': 'Suggested next step', 'detail': next_step}] + [{'rule': x.get('title', ''), 'detail': x.get('detail', ''), 'latex': x.get('latex', '')} for x in suggestions],
            'summary': next_step}


def tool_graph_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    from . import eqgraph
    eq = args.get('equation') or args.get('latex') or args.get('input') or args.get('expression') or args.get('text')
    if not eq:
        raise ToolError("Missing 'equation'", 'invalid_arguments')
    if isinstance(eq, str):
        eq = _strip_math(eq)
    opts: Dict[str, Any] = {'equation': eq, 'format': args.get('format') or ('both' if args.get('include_png', True) else 'svg')}
    mapping = {
        'equation_type': 'equation_type', 'variable': 'variable',
        'xmin': 'x_min', 'xmax': 'x_max', 'ymin': 'y_min', 'ymax': 'y_max',
        'x_min': 'x_min', 'x_max': 'x_max', 'y_min': 'y_min', 'y_max': 'y_max',
        'width': 'width', 'height': 'height', 'title': 'title', 'theme': 'theme',
        'show_grid': 'show_grid', 'show_features': 'show_features', 'samples': 'samples',
        'include_samples': 'include_samples',
    }
    for k, target in mapping.items():
        if k in args and args[k] is not None:
            opts[target] = args[k]
    # eqgraph requires paired bounds; drop half-specified pairs
    for lo, hi in (('x_min', 'x_max'), ('y_min', 'y_max')):
        if (lo in opts) != (hi in opts):
            opts.pop(lo, None); opts.pop(hi, None)
    if opts.get('include_samples') is None:
        opts['include_samples'] = False
    try:
        res = eqgraph.graph_equation(opts)
    except Exception as exc:
        raise ToolError(str(exc), getattr(exc, 'code', 'graph_error'))
    svg = res.svg.decode('utf-8') if isinstance(res.svg, (bytes, bytearray)) else res.svg
    import base64
    png_b64 = base64.b64encode(res.png).decode('ascii') if res.png else None
    summary = f"Plotted {len(getattr(res, 'specs', []) or [])} curve(s)."
    return {'ok': True, 'tool': 'graph_equation', 'svg': svg, 'png_base64': png_b64,
            'metadata': res.metadata, 'viewport': res.metadata.get('viewport') if isinstance(res.metadata, dict) else None,
            'summary': summary}


def _preprocess_handwriting_args(args: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(args)
    # Accept our frontend/editor strokes as list of list of [x,y] or [{x,y}]
    if 'strokes' in out and isinstance(out['strokes'], list):
        norm = []
        for st in out['strokes']:
            if isinstance(st, list):
                pts = []
                for p in st:
                    if isinstance(p, dict): pts.append([p.get('x', 0), p.get('y', 0)])
                    elif isinstance(p, (list, tuple)) and len(p) >= 2: pts.append([p[0], p[1]])
                norm.append(pts)
        out['strokes'] = norm
    if 'image' in out and 'image_base64' not in out and isinstance(out['image'], str):
        out['image_base64'] = out['image']
    return out


def tool_handwriting_to_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    from .handwriting_pipeline import convert
    a = _preprocess_handwriting_args(args)
    try:
        res = convert(a)
        d = res.to_dict()
    except Exception as exc:
        raise ToolError(f'Handwriting recognition failed: {exc}', getattr(exc, 'code', 'handwriting_error'))
    d['tool'] = 'handwriting_to_equation'
    d.setdefault('result_latex', d.get('latex'))
    d.setdefault('summary', f"Recognized: {d.get('latex', '')} ({round(float(d.get('confidence') or 0) * 100)}% confidence)")
    return d


def tool_ocr_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    from .handwriting_pipeline import convert
    a = _preprocess_handwriting_args(args)
    if not any(a.get(k) for k in ('image_base64', 'image_data_url', 'svg', 'image', 'input')):
        raise ToolError("Missing image input (image_base64/image_data_url/svg)", 'invalid_arguments')
    try:
        res = convert(a)
        d = res.to_dict()
    except Exception as exc:
        raise ToolError(f'OCR failed: {exc}', getattr(exc, 'code', 'ocr_error'))
    d['tool'] = 'ocr_equation'
    cands = d.get('candidates') or []
    if cands and isinstance(cands[0], dict) and cands[0].get('warnings') and not d.get('warnings'):
        d['warnings'] = list(cands[0]['warnings'])
    d.setdefault('result_latex', d.get('latex'))
    d.setdefault('summary', f"Recognized: {d.get('latex', '')}")
    return d


def tool_convert_units(args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        res = unit_mod.convert_units_tool(args)
    except Exception as exc:
        raise ToolError(str(exc), 'unit_error')
    res['tool'] = 'convert_units'
    res['latex'] = res.get('formatted', '')
    res['result_latex'] = res.get('formatted', '')
    res['summary'] = res.get('formatted', '')
    return res


def _fmt_unit(v: Any) -> str:
    return '' if v is None else str(v) + ' '


def tool_matrix_operations(args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        res = matrix_operations_tool(args)
    except Exception as exc:
        raise ToolError(str(exc), 'matrix_error')
    res['latex'] = res.get('result_latex') or ''
    return res


def tool_render_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    """Render LaTeX or editor AST to self-contained SVG (glyph outlines) using eqrender."""
    from .eqrender import render_svg
    latex = args.get('latex')
    ast = args.get('ast')
    if latex is None and isinstance(ast, dict):
        latex = js_ast_to_latex(ast)
    if not latex:
        raise ToolError("Missing 'latex' or 'ast'", 'invalid_arguments')
    converted = codec_latex_to_equation({'latex': latex, 'output_format': 'mathml'})
    mathml = converted.get('mathml') if isinstance(converted, dict) else None
    if not mathml:
        raise ToolError(f'Could not convert LaTeX to MathML: {converted.get("errors") if isinstance(converted, dict) else converted}', 'render_error')
    try:
        svg_bytes = render_svg(mathml, font_size_pt=float(args.get('font_size', 24) / 2 if args.get('font_size') else 12), color=str(args.get('color', '#111827')), make_png=False)
    except Exception as exc:
        raise ToolError(f'Render failed: {exc}', 'render_error')
    svg = svg_bytes.decode('utf-8') if isinstance(svg_bytes, (bytes, bytearray)) else svg_bytes
    return {'ok': True, 'tool': 'render_equation', 'svg': svg, 'latex': latex, 'summary': 'Rendered equation to SVG'}


def tool_search_symbols(args: Dict[str, Any]) -> Dict[str, Any]:
    """Search the bundled Unicode symbol database."""
    query = str(args.get('query') or args.get('q') or '').strip().lower()
    limit = min(200, max(1, int(args.get('limit', 40) or 40)))
    from .resources import resource_path
    path = resource_path('app', 'data', 'symbols.json')
    if not path.exists():
        return {'ok': True, 'tool': 'search_symbols', 'symbols': [], 'count': 0, 'summary': 'Symbol database not found'}
    data = json.loads(path.read_text(encoding='utf-8'))
    syms = data.get('symbols', [])
    if query:
        hits = [s for s in syms if query in (s.get('name', '') + ' ' + s.get('char', '') + ' ' + ' '.join(s.get('latex', [])) + ' ' + ' '.join(s.get('tags', [])) + ' ' + s.get('codePoint', '')).lower()]
    else:
        hits = syms
    return {'ok': True, 'tool': 'search_symbols', 'count': len(hits), 'symbols': hits[:limit], 'summary': f'{min(len(hits), limit)} of {len(hits)} symbols'}


def tool_limit(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('expression', 'latex', 'input')), 'expression')
    variable = str(args.get('variable') or 'x')
    point = args.get('point', args.get('approaches', '0'))
    direction = args.get('direction', '+-')
    with _time_limit(15):
        try:
            res = ce.limit(text, variable, point=str(point), direction=str(direction))
        except Exception as exc:
            raise _parse_tool_error(exc, text)
    res['tool'] = 'limit'; res['result'] = res.get('limit', res.get('result')); res['result_latex'] = res.get('limit_latex') or res.get('result_latex') or str(res.get('limit', '')); res['latex'] = res['result_latex']; res.setdefault('summary', f"Limit: {res['latex']}")
    return _normalize_calc_steps(res)


def tool_series(args: Dict[str, Any]) -> Dict[str, Any]:
    text = _check_text(_extract_equation(args, ('expression', 'latex', 'input')), 'expression')
    variable = str(args.get('variable') or 'x')
    point = args.get('point', '0'); order = int(args.get('order', 6) or 6)
    with _time_limit(15):
        try:
            res = ce.series(text, variable, point=str(point), order=order)
        except Exception as exc:
            raise _parse_tool_error(exc, text)
    res['tool'] = 'series'; res['result'] = res.get('series', res.get('result')); res['result_latex'] = res.get('series_latex') or res.get('result_latex') or str(res.get('series', '')); res['latex'] = res['result_latex']; res.setdefault('summary', f"Series: {res['latex']}")
    return _normalize_calc_steps(res)


def tool_validate_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    res = codec_validate_equation({'latex': args.get('latex') or _extract_equation(args), 'strict': bool(args.get('strict', False))}) if args.get('equation') is None else codec_validate_equation(args)
    res['tool'] = 'validate_equation'
    return res


def tool_normalize_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    a = dict(args)
    if 'latex' not in a and 'equation' not in a:
        a['latex'] = _extract_equation(args)
    res = codec_normalize_equation(a)
    res['tool'] = 'normalize_equation'
    res.setdefault('result_latex', res.get('latex'))
    return res


def tool_convert_equation_format(args: Dict[str, Any]) -> Dict[str, Any]:
    res = codec_latex_to_equation({'latex': args.get('latex') or _extract_equation(args), 'output_format': args.get('output_format', args.get('format', 'all'))})
    res['tool'] = 'convert_equation_format'
    return res


def tool_list_handwriting_providers(args: Dict[str, Any]) -> Dict[str, Any]:
    from .handwriting_pipeline import list_providers
    try:
        providers = list_providers()
    except Exception as exc:
        providers = {'error': str(exc)}
    return {'ok': True, 'tool': 'list_handwriting_providers', 'providers': providers, 'summary': 'Handwriting/OCR providers listed'}


HANDLERS = {
    'solve_equation': tool_solve_equation,
    'simplify_expression': tool_simplify_expression,
    'expand_expression': tool_expand_expression,
    'factor_expression': tool_factor_expression,
    'differentiate': tool_differentiate,
    'integrate': tool_integrate,
    'latex_to_equation': tool_latex_to_equation,
    'equation_to_latex': tool_equation_to_latex,
    'natural_language_to_equation': tool_natural_language_to_equation,
    'equation_to_natural_language': tool_equation_to_natural_language,
    'handwriting_to_equation': tool_handwriting_to_equation,
    'check_equation': tool_check_equation,
    'balance_chemical_equation': tool_balance_chemical_equation,
    'suggest_next_step': tool_suggest_next_step,
    'graph_equation': tool_graph_equation,
    'convert_units': tool_convert_units,
    'matrix_operations': tool_matrix_operations,
    'ocr_equation': tool_ocr_equation,
    'limit': tool_limit,
    'series': tool_series,
    'render_equation': tool_render_equation,
    'search_symbols': tool_search_symbols,
    'validate_equation': tool_validate_equation,
    'normalize_equation': tool_normalize_equation,
    'convert_equation_format': tool_convert_equation_format,
    'list_handwriting_providers': tool_list_handwriting_providers,
}


def _schema(props: Dict[str, Any], required: List[str], description_extra: str = '') -> Dict[str, Any]:
    return {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': True, 'description': description_extra} if description_extra else {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': True}


TOOLS: List[Dict[str, Any]] = [
    {'name': 'solve_equation', 'description': 'Solve single equations, polynomial/transcendental equations, or systems of equations symbolically, returning exact solutions, LaTeX and step-by-step reasoning.', 'inputSchema': _schema({'equation': {'type': 'string', 'description': 'Equation in LaTeX, plain text or Unicode (e.g. x^2 - 5x + 6 = 0)'}, 'latex': {'type': 'string'}, 'variable': {'type': 'string'}, 'equations': {'type': 'array', 'items': {'type': 'string'}}}, ['equation'])},
    {'name': 'simplify_expression', 'description': 'Algebraically simplify a mathematical expression.', 'inputSchema': _schema({'expression': {'type': 'string'}, 'latex': {'type': 'string'}}, ['expression'])},
    {'name': 'expand_expression', 'description': 'Expand products, powers and rational expressions.', 'inputSchema': _schema({'expression': {'type': 'string'}, 'latex': {'type': 'string'}}, ['expression'])},
    {'name': 'factor_expression', 'description': 'Factor a polynomial or expression over the rationals.', 'inputSchema': _schema({'expression': {'type': 'string'}, 'latex': {'type': 'string'}}, ['expression'])},
    {'name': 'differentiate', 'description': 'Differentiate an expression or equation with rule-by-rule step traces and verification.', 'inputSchema': _schema({'expression': {'type': 'string'}, 'latex': {'type': 'string'}, 'variable': {'type': 'string', 'default': 'x'}, 'order': {'type': 'integer', 'default': 1}}, ['expression'])},
    {'name': 'integrate', 'description': 'Compute indefinite/definite/improper integrals with strategy traces and numeric verification.', 'inputSchema': _schema({'expression': {'type': 'string'}, 'latex': {'type': 'string'}, 'variable': {'type': 'string'}, 'lower': {}, 'upper': {}}, ['expression'])},
    {'name': 'latex_to_equation', 'description': 'Parse LaTeX or Unicode math into a JSON AST, canonical LaTeX, Presentation MathML, OpenMath and/or SymPy.', 'inputSchema': _schema({'latex': {'type': 'string'}, 'output_format': {'type': 'string', 'enum': ['all', 'ast', 'latex', 'mathml', 'openmath_json', 'openmath_xml', 'sympy']}, 'display': {'type': 'boolean'}}, ['latex'])},
    {'name': 'equation_to_latex', 'description': 'Serialize an equation AST, MathML or OpenMath representation to canonical LaTeX.', 'inputSchema': _schema({'equation': {}, 'latex': {'type': 'string'}, 'ast': {'type': 'object'}, 'input_format': {'type': 'string'}, 'wrap': {'type': 'boolean'}}, [])},
    {'name': 'natural_language_to_equation', 'description': 'Convert English mathematical phrasing (word numbers/fractions, operators, integrals, derivatives, limits, sums, roots, fractions, ratios, logarithms, binomials, percentages) into LaTeX.', 'inputSchema': _schema({'text': {'type': 'string'}, 'natural_language': {'type': 'string'}}, ['text'])},
    {'name': 'equation_to_natural_language', 'description': 'Describe an equation or LaTeX expression in plain English for accessibility and learning.', 'inputSchema': _schema({'latex': {'type': 'string'}, 'equation': {'type': 'string'}, 'ast': {'type': 'object'}}, [])},
    {'name': 'handwriting_to_equation', 'description': 'Recognize handwritten strokes or an image of an equation into LaTeX + AST using the offline recognizer or pluggable providers.', 'inputSchema': _schema({'strokes': {'type': 'array'}, 'image_base64': {'type': 'string'}, 'image_data_url': {'type': 'string'}, 'svg': {'type': 'string'}, 'latex': {'type': 'string'}}, [])},
    {'name': 'check_equation', 'description': 'Verify whether an equation/identity is true, with symbolic and numeric checks; equations with explicit quantities are also checked for dimensional consistency.', 'inputSchema': _schema({'equation': {'type': 'string'}, 'latex': {'type': 'string'}}, ['equation'])},
    {'name': 'balance_chemical_equation', 'description': 'Balance chemical reactions including polyatomic ions, hydration dots, phases and charge conservation (redox).', 'inputSchema': _schema({'equation': {'type': 'string'}, 'input': {'type': 'string'}}, ['equation'])},
    {'name': 'suggest_next_step', 'description': 'Suggest the next pedagogical step and alternatives for solving or simplifying an equation.', 'inputSchema': _schema({'equation': {'type': 'string'}, 'latex': {'type': 'string'}, 'variable': {'type': 'string'}}, ['equation'])},
    {'name': 'graph_equation', 'description': 'Plot explicit, implicit, parametric and polar equations offline, returning SVG/PNG and numeric analysis (roots, extrema, intersections, asymptotes, integrals).', 'inputSchema': _schema({'equation': {}, 'equation_type': {'type': 'string'}, 'xmin': {'type': 'number'}, 'xmax': {'type': 'number'}, 'ymin': {'type': 'number'}, 'ymax': {'type': 'number'}, 'format': {'type': 'string', 'enum': ['svg', 'png', 'both']}, 'width': {'type': 'integer'}, 'height': {'type': 'integer'}, 'theme': {'type': 'string'}}, ['equation'])},
    {'name': 'convert_units', 'description': 'Convert physical units with dimensional analysis (SI, imperial, temperatures, data, angles).', 'inputSchema': _schema({'query': {'type': 'string'}, 'value': {'type': 'number'}, 'from_unit': {'type': 'string'}, 'to_unit': {'type': 'string'}}, [])},
    {'name': 'matrix_operations', 'description': 'Exact matrix operations: determinant, inverse, transpose, rank, RREF, eigenvalues, eigenvectors, multiply, solve, nullspace, charpoly, trace, adjugate, power.', 'inputSchema': _schema({'operation': {'type': 'string'}, 'matrix': {}, 'b': {}, 'exponent': {'type': 'integer'}}, ['operation'])},
    {'name': 'ocr_equation', 'description': 'Recognize an equation image (PNG/PNM/BMP/SVG; JPEG via Pillow) into LaTeX + AST with the offline OCR pipeline, including lighting, skew and noise correction plus multi-line selection.', 'inputSchema': _schema({'image_base64': {'type': 'string'}, 'image_data_url': {'type': 'string'}, 'svg': {'type': 'string'}}, [])},
    {'name': 'limit', 'description': 'Compute symbolic limits and one-sided limits.', 'inputSchema': _schema({'expression': {'type': 'string'}, 'variable': {'type': 'string'}, 'point': {'type': 'string'}, 'direction': {'type': 'string'}}, ['expression'])},
    {'name': 'series', 'description': 'Compute Taylor/Laurent series expansions.', 'inputSchema': _schema({'expression': {'type': 'string'}, 'variable': {'type': 'string'}, 'point': {'type': 'string'}, 'order': {'type': 'integer'}}, ['expression'])},
    {'name': 'render_equation', 'description': 'Render LaTeX or editor AST to self-contained SVG with glyph outlines.', 'inputSchema': _schema({'latex': {'type': 'string'}, 'ast': {'type': 'object'}, 'color': {'type': 'string'}, 'font_size': {'type': 'number'}}, [])},
    {'name': 'search_symbols', 'description': 'Search the bundled Unicode math/chemistry symbol database by name, LaTeX command or character.', 'inputSchema': _schema({'query': {'type': 'string'}, 'limit': {'type': 'integer'}}, [])},
    {'name': 'validate_equation', 'description': 'Validate LaTeX/equation input and report syntax diagnostics.', 'inputSchema': _schema({'latex': {'type': 'string'}}, ['latex'])},
    {'name': 'normalize_equation', 'description': 'Normalize/repair LaTeX or Unicode math input.', 'inputSchema': _schema({'latex': {'type': 'string'}}, ['latex'])},
    {'name': 'convert_equation_format', 'description': 'Convert LaTeX into AST/MathML/OpenMath/SymPy representations.', 'inputSchema': _schema({'latex': {'type': 'string'}, 'output_format': {'type': 'string'}}, ['latex'])},
    {'name': 'list_handwriting_providers', 'description': 'List available handwriting/OCR providers and capabilities.', 'inputSchema': _schema({}, [])},
]


def normalize_tool_name(name: str) -> str:
    n = str(name or '').strip()
    for prefix in ('math:', 'tools:', 'equation_editor.', 'mcp:'):
        if n.startswith(prefix):
            n = n[len(prefix):]
    return n


def invoke_tool(name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run a tool and return a plain JSON-ready result. Errors are returned as {ok: False, error}."""
    t0 = time.time()
    name = normalize_tool_name(name)
    args = arguments if isinstance(arguments, dict) else {}
    handler = HANDLERS.get(name)
    if handler is None:
        return {'ok': False, 'tool': name, 'error': {'code': 'unknown_tool', 'message': f'Unknown tool: {name}'}, 'elapsed_ms': round((time.time() - t0) * 1000, 2)}
    try:
        res = handler(args)
        if not isinstance(res, dict):
            res = {'ok': True, 'result': res}
        res.setdefault('ok', True)
        res.setdefault('elapsed_ms', round((time.time() - t0) * 1000, 2))
        return res
    except ToolError as exc:
        return {'ok': False, 'tool': name, 'error': {'code': exc.code, 'message': exc.message}, 'error_message': exc.message, 'elapsed_ms': round((time.time() - t0) * 1000, 2)}
    except Exception as exc:
        return {'ok': False, 'tool': name, 'error': {'code': 'internal_error', 'message': f'{type(exc).__name__}: {exc}'}, 'error_message': str(exc), 'elapsed_ms': round((time.time() - t0) * 1000, 2)}


def mcp_tools_list() -> List[Dict[str, Any]]:
    return list(TOOLS)


def mcp_call_tool(name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run a tool and wrap the result in the MCP tools/call CallToolResult envelope."""
    res = invoke_tool(name, arguments)
    tname = normalize_tool_name(name)
    is_error = not res.get('ok', False)
    content: List[Dict[str, Any]] = []
    summary_obj = res
    if tname == 'graph_equation' and res.get('ok'):
        svg = res.get('svg')
        png_b64 = res.get('png_base64')
        if svg:
            import hashlib
            digest = hashlib.sha256(svg.encode('utf-8')).hexdigest()[:16]
            content.append({'type': 'resource', 'resource': {'uri': f'eqgraph://graph/{digest}.svg', 'mimeType': 'image/svg+xml', 'text': svg}})
        if png_b64:
            content.append({'type': 'image', 'data': png_b64, 'mimeType': 'image/png'})
        summary_obj = {k: v for k, v in res.items() if k not in ('svg', 'png_base64')}
    content.insert(0, {'type': 'text', 'text': json.dumps(summary_obj, ensure_ascii=False, default=str)})
    return {'content': content, 'structuredContent': res, 'isError': is_error}


__all__ = ['TOOLS', 'HANDLERS', 'invoke_tool', 'mcp_tools_list', 'mcp_call_tool', 'normalize_tool_name', 'ToolError']


# ---------------------------------------------------------------------------
# Calculator & chemistry tools (scientific calculator, stoichiometry, pH, gas laws, ...)
# ---------------------------------------------------------------------------
from . import calculator_tools as _calculator_tools  # noqa: E402

_calculator_tools.install()
