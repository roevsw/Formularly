"""Exact and numeric matrix operations powered by SymPy, with input parsing from LaTeX/JSON."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

try:
    import sympy as sp
except Exception:  # pragma: no cover
    sp = None

from . import calculus_engine as ce
from .latexcodec import parse_latex_ast
from .latexcodec.sympy_bridge import ast_to_sympy


def _parse_entry(tok: str):
    tok = str(tok).strip()
    if tok == '':
        raise ValueError('Empty matrix entry')
    try:
        return ce.parse_expression(tok)
    except Exception:
        pass
    try:
        ast = parse_latex_ast(tok)
        return ast_to_sympy(ast)
    except Exception as exc:
        raise ValueError(f'Could not parse matrix entry {tok!r}: {exc}')


def parse_matrix(value: Any) -> 'sp.Matrix':
    if sp is None:
        raise RuntimeError('SymPy is required for matrix operations')
    if isinstance(value, sp.MatrixBase):
        return sp.Matrix(value)
    if isinstance(value, dict):
        if 'rows' in value:
            value = value['rows']
        elif 'matrix' in value:
            value = value['matrix']
    if isinstance(value, (list, tuple)):
        rows = list(value)
        if rows and not isinstance(rows[0], (list, tuple)) and all(not isinstance(x, (list, tuple)) for x in rows):
            rows = [rows]
        return sp.Matrix([[_parse_entry(x) if not isinstance(x, (int, float)) else x for x in row] for row in rows])
    s = str(value or '').strip()
    s = re.sub(r'^\$+|\$+$', '', s).strip()
    body = None
    m = re.search(r'\\begin\{(p|b|B|v|V|small)?matrix\}([\s\S]*?)\\end\{(?:\1)?matrix\}', s)
    if m:
        body = m.group(2)
    else:
        m = re.search(r'\\begin\{array\}\{[^{}]*\}([\s\S]*?)\\end\{array\}', s)
        if m:
            body = m.group(1)
    if body is not None:
        body = body.replace('\\\\', '\n')
        rows_raw = [r.strip() for r in body.split('\n') if r.strip()]
        grid = [[_parse_entry(c.strip()) for c in row.split('&')] for row in rows_raw]
        if not grid:
            raise ValueError('Empty matrix')
        return sp.Matrix(grid)
    t = s.strip()
    if t.startswith('[') and t.endswith(']'):
        t = t[1:-1]
    if ';' in t and '\n' not in t:
        grid = []
        for row in [r.strip() for r in t.split(';') if r.strip()]:
            row = row.strip('[]() ')
            cells = [c.strip() for c in re.split(r'[&,]', row) if c.strip() != '']
            grid.append([_parse_entry(c) for c in cells])
        if grid:
            return sp.Matrix(grid)
    if '\n' in t:
        grid = []
        for row in [r.strip() for r in t.split('\n') if r.strip()]:
            cells = [c.strip() for c in (row.split('&') if '&' in row else row.split(','))]
            grid.append([_parse_entry(c) for c in cells])
        return sp.Matrix(grid)
    raise ValueError('Could not parse matrix. Use LaTeX pmatrix/bmatrix/array or JSON rows like [[1,2],[3,4]].')


def _latex(m) -> str:
    if isinstance(m, sp.MatrixBase):
        rows = r' \\ '.join(' & '.join(sp.latex(x) for x in row) for row in m.tolist())
        return r'\begin{pmatrix} ' + rows + r' \end{pmatrix}'
    return sp.latex(m)


def _jsonable(x):
    if isinstance(x, sp.MatrixBase):
        return [[str(v) for v in row] for row in x.tolist()]
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, sp.Basic):
        return str(x)
    return x


def _rref_steps(M: 'sp.Matrix') -> List[Dict[str, Any]]:
    A = sp.Matrix(M)
    rows, cols = A.shape
    steps = []
    row = 0
    for col in range(cols):
        if row >= rows:
            break
        pivot = next((r for r in range(row, rows) if A[r, col] != 0), None)
        if pivot is None:
            continue
        if pivot != row:
            A.row_swap(row, pivot)
            steps.append({'rule': 'Row swap', 'detail': f'Swap R{row+1} and R{pivot+1}', 'matrix': _latex(A)})
        pv = A[row, col]
        if pv != 1:
            A = A.copy()
            A[row, :] = A[row, :] / pv
            steps.append({'rule': 'Scale pivot row', 'detail': f'R{row+1} ← R{row+1} / ({sp.latex(pv)})', 'matrix': _latex(A)})
        for r in range(rows):
            if r != row and A[r, col] != 0:
                factor = A[r, col]
                A = A.copy()
                A[r, :] = A[r, :] - factor * A[row, :]
                steps.append({'rule': 'Eliminate column', 'detail': f'R{r+1} ← R{r+1} − ({sp.latex(factor)})·R{row+1}', 'matrix': _latex(A)})
        row += 1
    return steps


OP_ALIASES = {
    'det': 'determinant', 'determinant': 'determinant',
    'inv': 'inverse', 'inverse': 'inverse', 'invert': 'inverse',
    'transpose': 'transpose', 't': 'transpose',
    'rank': 'rank', 'rref': 'rref', 'rowreduce': 'rref', 'reduced_row_echelon': 'rref',
    'eigenvalues': 'eigenvalues', 'eigen': 'eigenvalues', 'eigvals': 'eigenvalues',
    'eigenvectors': 'eigenvectors', 'eigvecs': 'eigenvectors',
    'multiply': 'multiply', 'mul': 'multiply', 'product': 'multiply', 'matmul': 'multiply',
    'add': 'add', 'plus': 'add', 'subtract': 'subtract', 'sub': 'subtract', 'minus': 'subtract',
    'trace': 'trace', 'tr': 'trace',
    'adjugate': 'adjugate', 'adj': 'adjugate', 'adjoint': 'adjugate',
    'solve': 'solve', 'linsolve': 'solve',
    'nullspace': 'nullspace', 'null': 'nullspace', 'kernel': 'nullspace',
    'charpoly': 'charpoly', 'characteristic_polynomial': 'charpoly',
    'power': 'power', 'pow': 'power',
}


def matrix_operations_tool(args: Dict[str, Any]) -> Dict[str, Any]:
    if sp is None:
        raise RuntimeError('SymPy is not installed')
    op_raw = str(args.get('operation') or args.get('op') or args.get('action') or 'determinant').strip().lower()
    op = OP_ALIASES.get(op_raw, op_raw)
    mat_val = args.get('matrix') or args.get('a') or args.get('A') or args.get('input') or args.get('latex')
    if mat_val is None:
        raise ValueError("Missing matrix input. Pass 'matrix' as LaTeX or JSON rows.")
    A = parse_matrix(mat_val)
    B = None
    if args.get('b') is not None or args.get('B') is not None or args.get('matrix_b') is not None:
        B = parse_matrix(args.get('b') if args.get('b') is not None else (args.get('B') if args.get('B') is not None else args.get('matrix_b')))
    steps: List[Dict[str, Any]] = []
    result: Any = None
    scalar = None
    extra: Dict[str, Any] = {}
    if op == 'determinant':
        if A.rows != A.cols:
            raise ValueError(f'Determinant requires a square matrix, got {A.rows}×{A.cols}')
        scalar = A.det(); result = scalar
        steps.append({'rule': 'Determinant', 'detail': f'Evaluate det(A) for a {A.rows}×{A.cols} matrix.', 'latex': sp.latex(scalar)})
    elif op == 'inverse':
        if A.rows != A.cols:
            raise ValueError('Inverse requires a square matrix')
        if A.det() == 0:
            raise ValueError('Matrix is singular (determinant 0); inverse does not exist')
        result = A.inv()
        steps.append({'rule': 'Adjugate / Gauss-Jordan', 'detail': 'Compute A⁻¹ = adj(A)/det(A) (or row-reduce [A | I]).', 'latex': _latex(result)})
        extra['determinant'] = str(A.det())
    elif op == 'transpose':
        result = A.T
    elif op == 'rank':
        scalar = A.rank(); result = scalar
        steps.append({'rule': 'Row reduction', 'detail': 'Rank = number of pivots in the reduced row-echelon form.', 'latex': sp.latex(scalar)})
    elif op == 'rref':
        R, pivots = A.rref(); result = R; steps = _rref_steps(A)
        extra['pivots'] = [int(p) + 1 for p in pivots]
        steps.append({'rule': 'Reduced row-echelon form', 'detail': f'Pivot columns: {extra["pivots"]}', 'matrix': _latex(R)})
    elif op == 'eigenvalues':
        ev = A.eigenvals(); items = []
        for val, mult in ev.items():
            items.append({'value': str(val), 'latex': sp.latex(val), 'multiplicity': int(mult)})
        result = items; scalar = [it['value'] for it in items]; extra['exact'] = True
        steps.append({'rule': 'Characteristic polynomial', 'detail': f'Solve det(A − λI) = 0; characteristic polynomial: {sp.latex(A.charpoly().as_expr())}', 'latex': sp.latex(A.charpoly().as_expr())})
    elif op == 'eigenvectors':
        eigs = A.eigenvects(); items = []
        for val, mult, vecs in eigs:
            items.append({'eigenvalue': str(val), 'multiplicity': int(mult), 'vectors': [_jsonable(list(v)) for v in vecs], 'vectors_latex': [_latex(v) for v in vecs]})
        result = items
    elif op == 'multiply':
        if B is None:
            raise ValueError("Matrix multiplication requires a second matrix 'b'")
        if A.cols != B.rows:
            raise ValueError(f'Incompatible dimensions for multiplication: {A.rows}×{A.cols} and {B.rows}×{B.cols}')
        result = A * B
        steps.append({'rule': 'Matrix product', 'detail': 'Cᵢⱼ = Σₖ Aᵢₖ Bₖⱼ', 'latex': _latex(result)})
    elif op == 'add':
        if B is None: raise ValueError("Matrix addition requires 'b'")
        result = A + B
    elif op == 'subtract':
        if B is None: raise ValueError("Matrix subtraction requires 'b'")
        result = A - B
    elif op == 'trace':
        if A.rows != A.cols: raise ValueError('Trace requires a square matrix')
        scalar = A.trace(); result = scalar
    elif op == 'adjugate':
        if A.rows != A.cols: raise ValueError('Adjugate requires a square matrix')
        result = A.adjugate()
    elif op == 'solve':
        if B is None:
            raise ValueError("Solving Ax=b requires 'b' (a column vector or matrix)")
        bvec = B if B.cols == 1 else B.T if B.rows == 1 else B
        if A.rows != bvec.rows:
            raise ValueError(f'Incompatible dimensions: A is {A.rows}×{A.cols}, b has {bvec.rows} rows')
        result = A.solve(bvec)
        if A.rows == A.cols and A.det() != 0:
            steps.append({'rule': 'Gaussian elimination', 'detail': 'Row-reduce the augmented matrix [A | b]; solution is the last column.', 'latex': _latex(result)})
        else:
            steps.append({'rule': 'Linear system', 'detail': 'Use row reduction on [A | b] to obtain a general solution.', 'latex': _latex(result)})
    elif op == 'nullspace':
        ns = A.nullspace(); result = [_jsonable(list(v)) for v in ns]
        extra['nullity'] = len(ns); extra['basis_latex'] = [_latex(v) for v in ns]
    elif op == 'charpoly':
        x = sp.Symbol('lambda'); p = A.charpoly(x).as_expr(); result = p
        steps.append({'rule': 'Characteristic polynomial', 'detail': 'det(A − λI)', 'latex': sp.latex(p)})
    elif op == 'power':
        exponent = args.get('exponent', args.get('power', args.get('n', 2)))
        exponent = int(exponent)
        if A.rows != A.cols: raise ValueError('Matrix power requires a square matrix')
        result = A ** exponent
    else:
        raise ValueError(f'Unknown matrix operation {op_raw!r}. Try determinant, inverse, transpose, rank, rref, eigenvalues, eigenvectors, multiply, add, subtract, trace, adjugate, solve, nullspace, charpoly, power.')
    out: Dict[str, Any] = {
        'ok': True, 'tool': 'matrix_operations', 'operation': op,
        'matrix_latex': _latex(A), 'dimensions': [A.rows, A.cols],
        'result': _jsonable(result),
        'result_latex': _latex(result) if isinstance(result, sp.MatrixBase) else (sp.latex(result) if isinstance(result, sp.Basic) else None),
        'steps': steps,
    }
    if scalar is not None:
        out['scalar'] = str(scalar) if not isinstance(scalar, list) else scalar
        out['value'] = str(scalar) if not isinstance(scalar, list) else scalar
        if not isinstance(scalar, list):
            out['result_latex'] = sp.latex(scalar) if isinstance(scalar, sp.Basic) else str(scalar)
        else:
            out['result_latex'] = ', '.join(it['latex'] for it in result)
    if op == 'determinant':
        out['determinant'] = str(scalar); out['value'] = str(scalar)
    if B is not None:
        out['second_matrix_latex'] = _latex(B)
    out.update(extra)
    out['summary'] = _summary(op, scalar, result, extra)
    return out


def _summary(op: str, scalar: Any, result: Any, extra: Dict[str, Any]) -> str:
    if op == 'determinant': return f'det(A) = {scalar}'
    if op in ('rank', 'trace'): return f'{op}(A) = {scalar}'
    if op == 'eigenvalues': return 'Eigenvalues: ' + ', '.join(str(x) for x in (scalar or []))
    if op == 'eigenvectors': return '; '.join(f'λ = {it["eigenvalue"]} (×{it["multiplicity"]})' for it in result) if isinstance(result, list) else f'{op} computed'
    if op == 'rref': return f'RREF computed (pivot columns: {extra.get("pivots")})'
    if op == 'nullspace': return f'Nullspace dimension: {extra.get("nullity", 0)}'
    if isinstance(result, sp.MatrixBase): return f'{op}: {result.rows}×{result.cols} matrix result'
    return f'{op} computed'


__all__ = ['parse_matrix', 'matrix_operations_tool']
