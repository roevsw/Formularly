"""Formatting helpers for solver answers, steps and parse errors.

The compute tools return a mixture of SymPy ``str()`` output, LaTeX and plain
prose. The editor typesets every mathematical fragment through its LaTeX
parser, so this module converts step records into consistent LaTeX up front:

* ``expr_to_latex`` converts one expression — SymPy text such as ``3*x**2``,
  ``x**3/3`` or ``d/dx(x*sin(x))`` — into LaTeX (``3 x^{2}``, ``\\frac{x^{3}}{3}``,
  ``\\frac{d}{dx}\\left(x \\sin(x)\\right)``).
* ``normalize_steps`` adds ``*_latex`` companions to the math fields of a step
  list and keeps the human-readable ``detail`` prose free of raw LaTeX.
* ``format_parse_error`` turns parser exceptions (and error nodes from the
  LaTeX codec) into a short message with the offending character position.

Only the Python standard library is required; SymPy-backed formatting is used
when SymPy is importable, with a pure-Python fallback otherwise.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

try:  # SymPy is optional at import time
    import sympy as sp
except Exception:  # pragma: no cover - exercised when SymPy is absent
    sp = None

# ---------------------------------------------------------------------------
# Unicode -> LaTeX
# ---------------------------------------------------------------------------
UNICODE_LATEX = {
    '−': '-', '–': '-', '—': '-', '‐': '-',
    '×': r'\times ', '÷': r'\div ', '·': r'\cdot ', '⋅': r'\cdot ',
    '±': r'\pm ', '∓': r'\mp ',
    '≤': r'\le ', '≥': r'\ge ', '≠': r'\ne ', '≈': r'\approx ', '≡': r'\equiv ',
    '∞': r'\infty ', 'π': r'\pi ', '∆': r'\Delta ', 'Δ': r'\Delta ',
    '√': r'\sqrt ', '∑': r'\sum ', '∏': r'\prod ', '∫': r'\int ', '∮': r'\oint ',
    '∈': r'\in ', '∉': r'\notin ', '∅': r'\emptyset ', '∂': r'\partial ', '∇': r'\nabla ',
    '→': r'\to ', '←': r'\leftarrow ', '⇒': r'\Rightarrow ', '⇐': r'\Leftarrow ',
    '⇔': r'\Leftrightarrow ', '↔': r'\leftrightarrow ',
    'α': r'\alpha ', 'β': r'\beta ', 'γ': r'\gamma ', 'δ': r'\delta ', 'ε': r'\varepsilon ',
    'ζ': r'\zeta ', 'η': r'\eta ', 'θ': r'\theta ', 'ϑ': r'\vartheta ', 'ι': r'\iota ',
    'κ': r'\kappa ', 'λ': r'\lambda ', 'μ': r'\mu ', 'ν': r'\nu ', 'ξ': r'\xi ',
    'ρ': r'\rho ', 'σ': r'\sigma ', 'τ': r'\tau ', 'υ': r'\upsilon ', 'φ': r'\varphi ',
    'χ': r'\chi ', 'ψ': r'\psi ', 'ω': r'\omega ',
    'Γ': r'\Gamma ', 'Θ': r'\Theta ', 'Λ': r'\Lambda ', 'Ξ': r'\Xi ', 'Π': r'\Pi ',
    'Σ': r'\Sigma ', 'Φ': r'\Phi ', 'Ψ': r'\Psi ', 'Ω': r'\Omega ',
    '²': '^{2}', '³': '^{3}', '¹': '^{1}', '⁰': '^{0}', '⁴': '^{4}', '⁵': '^{5}',
    '⁶': '^{6}', '⁷': '^{7}', '⁸': '^{8}', '⁹': '^{9}', '⁻': '^{-}',
    '₀': '_{0}', '₁': '_{1}', '₂': '_{2}', '₃': '_{3}', '₄': '_{4}', '₅': '_{5}',
    '₆': '_{6}', '₇': '_{7}', '₈': '_{8}', '₉': '_{9}',
    '…': r'\ldots ', '⋯': r'\cdots ', '′': "'", '″': "''",
    '∠': r'\angle ', '⊥': r'\perp ', '∥': r'\parallel ', '△': r'\triangle ',
    'ℝ': r'\mathbb{R}', 'ℕ': r'\mathbb{N}', 'ℤ': r'\mathbb{Z}', 'ℚ': r'\mathbb{Q}', 'ℂ': r'\mathbb{C}',
}

FUNCTION_NAMES = (
    'arcsinh', 'arccosh', 'arctanh', 'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
    'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
    'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
    'log', 'ln', 'exp', 'sqrt', 'abs', 'gcd', 'lcm', 'det', 'min', 'max', 'lim', 'mod', 'sgn',
)
_CALL_RE = re.compile(r'(?<![A-Za-z\\])(' + '|'.join(FUNCTION_NAMES) + r')(?=\s*\()')
_SPACE_FN_RE = re.compile(
    r'(?<![A-Za-z\\])(' + '|'.join(n for n in FUNCTION_NAMES if n not in ('sqrt', 'abs')) + r')(?=\s+[A-Za-z0-9(])'
)
_DERIV_CALL_RE = re.compile(
    r'(?<![A-Za-z\\])d(\^(?:\{\d+\}|\d+))?\s*/\s*d([A-Za-z])(?:\^(\{\d+\}|\d+))?\s*\('
)
_DERIV_BARE_RE = re.compile(
    r'(?<![A-Za-z\\])d(\^(?:\{\d+\}|\d+))?\s*/\s*d([A-Za-z])(?:\^(\{\d+\}|\d+))?\s+([^=]+?)(?=\s*=|\s*$)'
)
_UNIT_RE = re.compile(
    r'^([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s+([A-Za-z]{2,}[A-Za-z0-9µμ°Ω/·^²³ ]*|[°Ωµμ][A-Za-z0-9µμ°Ω/·^²³ ]*)$'
)
_LATEX_RE = re.compile(r'\\[A-Za-z]+|\\[{}|,%]|\^\{|_\{|\\begin\{|\\frac\b|\\sqrt\b')


def looks_like_latex(text: Any) -> bool:
    return bool(_LATEX_RE.search(str(text or '')))


def unicode_to_latex(text: Any) -> str:
    return ''.join(UNICODE_LATEX.get(ch, ch) for ch in str(text or ''))


def strip_math_wrappers(text: Any) -> str:
    s = str(text or '').strip()
    if len(s) >= 4 and s.startswith('$$') and s.endswith('$$'):
        return s[2:-2].strip()
    if len(s) >= 2 and s.startswith('$') and s.endswith('$') and not s.startswith('$$'):
        return s[1:-1].strip()
    if len(s) >= 4 and s.startswith('\\(') and s.endswith('\\)'):
        return s[2:-2].strip()
    if len(s) >= 4 and s.startswith('\\[') and s.endswith('\\]'):
        return s[2:-2].strip()
    return s


def _find_matching_paren(s: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(s)):
        if s[i] == '(':
            depth += 1
        elif s[i] == ')':
            depth -= 1
            if depth == 0:
                return i
    return -1


def _replace_calls(src: str, pattern: re.Pattern, build) -> str:
    out: List[str] = []
    i = 0
    guard = 0
    while i < len(src) and guard < 5000:
        guard += 1
        m = pattern.search(src, i)
        if not m:
            out.append(src[i:])
            break
        start, end = m.span()
        open_idx = end - 1
        if open_idx < 0 or open_idx >= len(src) or src[open_idx] != '(':
            out.append(src[i:end])
            i = end
            continue
        close_idx = _find_matching_paren(src, open_idx)
        if close_idx == -1:
            out.append(src[i:end])
            i = end
            continue
        out.append(src[i:start])
        out.append(build(m, src[open_idx + 1:close_idx]))
        i = close_idx + 1
    return ''.join(out)


def _cleanup_latex(s: str) -> str:
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r'\s+([,;)])', r'\1', s)
    s = re.sub(r'\(\s+', '(', s)
    s = re.sub(r'\s*\\,(\s*\\,)+', r'\\,', s)
    return s.strip()


def normalize_latex_text(text: Any) -> str:
    """Normalise an already-LaTeX fragment (Unicode maths, bare percent signs)."""
    s = strip_math_wrappers(text)
    if not s:
        return ''
    s = unicode_to_latex(s)
    s = re.sub(r'(^|[^\\])%', r'\1\\%', s)
    m = _UNIT_RE.match(s)
    if m:
        s = f'{m.group(1)}\\ \\text{{{m.group(2).strip()}}}'
    return _cleanup_latex(s)


def _derivative_to_latex(prefix_match: re.Match, inner: str) -> str:
    n = str(prefix_match.group(1) or '').replace('{', '').replace('}', '').replace('^', '')
    var = prefix_match.group(2)
    sup = f'^{{{n}}}' if n and n != '1' else ''
    return f'\\frac{{d{sup}}}{{d{var}{sup}}}\\left({plain_to_latex(inner)}\\right)'


def plain_to_latex(text: Any) -> str:
    """Convert plain or SymPy-style text into LaTeX (pure-Python fallback)."""
    s = strip_math_wrappers(text)
    if not s:
        return ''
    if looks_like_latex(s):
        return normalize_latex_text(s)
    m = _UNIT_RE.match(s)
    if m:
        return f'{m.group(1)}\\ \\text{{{m.group(2).strip()}}}'
    s = re.sub(r'([{}%&#$])', r'\\\1', s)

    def _deriv_call(mm, inner):
        return _derivative_to_latex(mm, inner)

    s = _replace_calls(s, _DERIV_CALL_RE, _deriv_call)
    s = _replace_calls(s, re.compile(r'(?<![A-Za-z\\])sqrt\s*\('), lambda _m, inner: f'\\sqrt{{{plain_to_latex(inner)}}}')
    s = _replace_calls(s, re.compile(r'(?<![A-Za-z\\])(?:Abs|abs)\s*\('), lambda _m, inner: f'\\left|{plain_to_latex(inner)}\\right|')

    # derivative without parentheses: "d/dx x^n = ..." -> stacked fraction
    def _deriv_bare(mm):
        return _derivative_to_latex(mm, mm.group(4))

    s = _DERIV_BARE_RE.sub(_deriv_bare, s)

    s = s.replace('**', '^')
    s = _replace_calls(s, re.compile(r'\^\('), lambda _m, inner: f'^{{{plain_to_latex(inner)}}}')
    s = _replace_calls(s, re.compile(r'_\('), lambda _m, inner: f'_{{{plain_to_latex(inner)}}}')
    s = re.sub(r'\^([A-Za-z0-9])', r'^{\1}', s)
    s = re.sub(r'_([A-Za-z0-9])', r'_{\1}', s)
    s = _CALL_RE.sub(lambda mm: '\\' + mm.group(1), s)
    s = _SPACE_FN_RE.sub(lambda mm: '\\' + mm.group(1) + ' ', s)
    s = (s.replace('<=>', r' \Leftrightarrow ').replace('=>', r' \Rightarrow ')
          .replace('->', r' \to ').replace('<=', r' \le ').replace('>=', r' \ge ')
          .replace('!=', r' \ne ').replace('~', r' \sim '))
    s = re.sub(r'(\d)\s*\*\s*(\d)', r'\1 \\cdot \2', s)
    s = re.sub(r'\s*\*\s*', r'\\,', s)
    s = re.sub(r'\\,(\s*\\,)+', r'\\,', s)
    s = re.sub(r'(?<![\\A-Za-z])pi(?![A-Za-z])', r'\\pi ', s)
    s = re.sub(r'(?<![\\A-Za-z])oo(?![A-Za-z])', r'\\infty ', s)
    s = re.sub(r'(?<![\\A-Za-z])infinity(?![A-Za-z])', r'\\infty ', s)
    s = s.replace(';', r',\quad ')
    s = unicode_to_latex(s)
    return _cleanup_latex(s)


def math_text_to_latex(text: Any) -> str:
    """Convert a formula or equation in a step record into LaTeX."""
    s = strip_math_wrappers(text)
    if not s:
        return ''
    if looks_like_latex(s):
        return normalize_latex_text(s)
    # Try each side of a single equation with the symbolic parser first.
    if '=' in s and not re.search(r'<=|>=|!=|\\le|\\ge|\\ne', s):
        parts = s.split('=')
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            left = _parse_to_latex(parts[0].strip())
            right = _parse_to_latex(parts[1].strip())
            if left is not None and right is not None:
                return f'{left} = {right}'
    parsed = _parse_to_latex(s)
    if parsed is not None:
        return parsed
    return plain_to_latex(s)


def _parse_to_latex(text: str) -> Optional[str]:
    """Return LaTeX for a single expression, or ``None`` when it is not maths."""
    s = strip_math_wrappers(text)
    if not s:
        return None
    if looks_like_latex(s):
        return normalize_latex_text(s)
    # derivative call form
    m = re.match(
        r'^d(\^(?:\{\d+\}|\d+))?\s*/\s*d([A-Za-z])(?:\^(?:\{\d+\}|\d+))?\s*\((.*)\)$', s, flags=re.S
    )
    if m:
        n = str(m.group(1) or '').replace('{', '').replace('}', '').replace('^', '')
        var = m.group(2)
        sup = f'^{{{n}}}' if n and n != '1' else ''
        inner = _parse_to_latex(m.group(3))
        return f'\\frac{{d{sup}}}{{d{var}{sup}}}\\left({inner if inner is not None else plain_to_latex(m.group(3))}\\right)'
    # plain numeric/unit answer
    um = _UNIT_RE.match(s)
    if um:
        return f'{um.group(1)}\\ \\text{{{um.group(2).strip()}}}'
    # Derivative notation is handled by the plain converter, which keeps
    # d/dx(...) calls intact; symbolic parsers misread "d/dx" as d divided by dx.
    if re.search(r'(?<![A-Za-z\\])d(?:\^\d+)?\s*/\s*d[A-Za-z]', s):
        return None
    if sp is not None:
        try:
            from . import calculus_engine as ce  # local import avoids cycles
            expr = ce.parse_expression(s)
            return str(sp.latex(expr))
        except Exception:
            pass
        try:
            # Tool-generated SymPy text (e.g. "log(Abs(x))", "3*x**2")
            expr = sp.sympify(s, evaluate=True)
            if expr is not None:
                return str(sp.latex(expr))
        except Exception:
            pass
    return None


def expr_to_latex(value: Any) -> str:
    """Convert a single math expression or equation into typeset LaTeX."""
    if value is None:
        return ''
    if not isinstance(value, str):
        if sp is not None and isinstance(value, sp.Basic):
            try:
                return str(sp.latex(value))
            except Exception:
                return str(value)
        value = str(value)
    s = value.strip()
    if not s:
        return ''
    if looks_like_latex(s):
        return normalize_latex_text(s)
    converted = math_text_to_latex(s)
    # math_text_to_latex falls back to plain_to_latex; if that changed nothing
    # for something that clearly is prose, keep the original text.
    return converted or s


# ---------------------------------------------------------------------------
# Step normalisation
# ---------------------------------------------------------------------------
MATH_STEP_FIELDS = (
    'expression', 'result', 'derivative', 'expansion', 'formula',
    'new_integral', 'u', 'dv', 'v', 'du', 'base', 'exponent',
)


def _is_prose(text: str) -> bool:
    """Heuristic: a sentence with English words is prose, not maths."""
    s = str(text or '').strip()
    if not s or looks_like_latex(s):
        return False
    math_words = {
        'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'sinh', 'cosh', 'tanh', 'arcsin', 'arccos', 'arctan',
        'log', 'ln', 'exp', 'sqrt', 'abs', 'pi', 'oo', 'lim', 'max', 'min', 'gcd', 'lcm', 'mod', 'det',
        'dx', 'dy', 'dt', 'du', 'dv', 'dw', 'dz', 'inf', 'sup', 'and', 'or', 'if',
    }
    words = re.findall(r'[A-Za-z]{2,}', s)
    if not words:
        return False
    non_math = [w for w in words if w.lower() not in math_words and len(w) >= 3]
    return len(non_math) >= 2


def normalize_step(step: Any, index: int = 1) -> Dict[str, Any]:
    """Normalise one step record so every math field has a LaTeX companion."""
    if isinstance(step, str):
        text = step.strip()
        if not text:
            return {'index': index, 'rule': f'Step {index}', 'detail': '', 'latex': ''}
        if looks_like_latex(text) or re.match(r'^[\s0-9A-Za-z+\-*/^=().,;:<>|_!\'\\\\]+$', text):
            return {'index': index, 'rule': f'Step {index}', 'detail': '', 'latex': expr_to_latex(text)}
        return {'index': index, 'rule': f'Step {index}', 'detail': text, 'latex': ''}
    if not isinstance(step, dict):
        return {'index': index, 'rule': f'Step {index}', 'detail': str(step), 'latex': ''}

    ns: Dict[str, Any] = dict(step)
    ns.setdefault('index', index)
    ns['rule'] = ns.get('rule') or ns.get('strategy') or ns.get('kind') or ns.get('title') or f'Step {index}'

    primary = ns.get('latex')
    if not isinstance(primary, str) or not primary.strip():
        primary = ''
        for key in ('result_latex', 'derivative_latex', 'result', 'expression'):
            val = ns.get(key)
            if isinstance(val, str) and val.strip():
                primary = val
                break
    ns['latex'] = expr_to_latex(primary) if isinstance(primary, str) and primary.strip() else ''

    for key in MATH_STEP_FIELDS:
        val = ns.get(key)
        if not isinstance(val, str) or not val.strip():
            continue
        latex_key = f'{key}_latex'
        existing = ns.get(latex_key)
        if isinstance(existing, str) and existing.strip():
            ns[latex_key] = expr_to_latex(existing)
            continue
        if _is_prose(val):
            continue
        ns[latex_key] = expr_to_latex(val)

    detail = ns.get('detail')
    if not isinstance(detail, str) or not detail.strip():
        detail = ns.get('explanation') or ns.get('description') or ''
        # Only use the formula as prose when nothing else describes the step.
        if not detail and isinstance(ns.get('formula'), str) and _is_prose(ns['formula']):
            detail = ns['formula']
        ns['detail'] = detail if isinstance(detail, str) else str(detail or '')
    return ns


def normalize_steps(steps: Any) -> List[Dict[str, Any]]:
    if not isinstance(steps, list):
        return []
    return [normalize_step(step, i) for i, step in enumerate(steps, 1)]


# ---------------------------------------------------------------------------
# Parse error messages
# ---------------------------------------------------------------------------
def clean_parse_message(exc: BaseException) -> str:
    """Return the most useful part of a parser exception message."""
    msg = str(exc or '').strip() or type(exc).__name__
    m = re.match(r"cannot convert error node to SymPy:\s*(.+)", msg)
    if m:
        raw = m.group(1).strip().strip("'\"")
        return f"unexpected or incomplete '{raw}'"
    pos = getattr(exc, 'position', None)
    if isinstance(pos, int) and pos >= 0 and 'position' not in msg and 'character' not in msg:
        return f'{msg} (at character {pos + 1})'
    return msg


def first_ast_error(node: Any) -> Optional[str]:
    """Find the first ``type: error`` node in a latexcodec AST and describe it."""
    if isinstance(node, dict):
        if node.get('type') == 'error':
            raw = str(node.get('raw') or '')
            message = str(node.get('message') or 'invalid syntax')
            return f"{message} near '{raw}'" if raw else message
        for value in node.values():
            found = first_ast_error(value)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = first_ast_error(item)
            if found:
                return found
    return None


def format_parse_error(source: Any, exc: Optional[BaseException] = None, hint: Optional[str] = None) -> str:
    """Build a user-facing parse error that names the input and the real reason."""
    shown = str(source or '').strip()
    if len(shown) > 60:
        shown = shown[:57] + '...'
    reason = clean_parse_message(exc) if exc is not None else (hint or 'invalid syntax')
    if hint and exc is not None and hint not in reason:
        reason = f'{reason} ({hint})'
    return f'Could not parse "{shown}": {reason}' if shown else f'Could not parse the input: {reason}'


__all__ = [
    'UNICODE_LATEX', 'looks_like_latex', 'unicode_to_latex', 'strip_math_wrappers',
    'normalize_latex_text', 'plain_to_latex', 'math_text_to_latex', 'expr_to_latex',
    'normalize_step', 'normalize_steps', 'clean_parse_message', 'first_ast_error',
    'format_parse_error', 'MATH_STEP_FIELDS',
]
