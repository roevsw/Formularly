"""Exact matrix and vector engine for Formularly (pure standard library).

This module mirrors ``app/js/core/matrix.js`` so the browser calculator and the
Python service produce the same results without requiring SymPy.  Entries are
kept as exact rationals (:class:`fractions.Fraction`), exact Gaussian
rationals (:class:`QComplex`) or floating approximations (:class:`Approx`)
when a value is irrational.

Public entry points:
    parse_scalar, parse_matrix, parse_vector
    Matrix, determinant, inverse, rref, rank, solve_linear, nullspace,
    charpoly, eigenvalues, eigenvectors, adjugate, power, ...
    dot, cross, norm, angle, projection, ...
    matrix_operations_tool, vector_operations_tool (JSON-ready dispatchers)
    to_editor_ast, from_editor_ast (editor AST bridge)
"""
from __future__ import annotations

import cmath
import math
import re
from fractions import Fraction
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    'MatrixError', 'Rational', 'Fraction', 'QComplex', 'Approx', 'Matrix',
    'parse_scalar', 'parse_matrix', 'parse_vector', 'format_scalar',
    'scalar_to_latex', 'format_real_number', 'matrix_to_vector', 'vector_to_matrix',
    'identity', 'zeros', 'ones', 'diagonal', 'add', 'subtract', 'sub', 'negate',
    'multiply', 'mul', 'scale', 'transpose', 'augment', 'trace', 'determinant',
    'det', 'inverse', 'inv', 'rref', 'rref_with_steps', 'rank', 'adjugate',
    'adj', 'cofactor_matrix', 'power', 'solve_linear', 'solve', 'nullspace',
    'charpoly', 'eigenvalues', 'eigenvectors', 'dot', 'cross', 'norm_squared',
    'norm', 'unit_vector', 'normalize_vector', 'vector_add', 'vector_subtract',
    'vector_scale', 'vector_negate', 'distance', 'angle', 'projection',
    'rejection', 'are_orthogonal', 'are_parallel', 'scalar_triple',
    'vector_to_text', 'to_editor_ast', 'matrix_to_editor_ast',
    'to_editor_document', 'vector_to_editor_ast', 'from_editor_ast',
    'editor_ast_to_matrix', 'matrix_operations', 'matrix_operations_tool',
    'matrix_operations_safe', 'vector_operations', 'vector_operations_tool',
    'vector_operations_safe', 'latex_to_plain',
]

Rational = Fraction
MAX_EXPONENT = 100000
RAT_ZERO = Fraction(0)
RAT_ONE = Fraction(1)
RAT_TWO = Fraction(2)


class MatrixError(ValueError):
    """Error raised for invalid matrix/vector input or operations."""

    def __init__(self, message: str, code: str = 'matrix_error', **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        for key, value in details.items():
            setattr(self, key, value)


def _err(message: str, code: str = 'matrix_error', **details: Any) -> MatrixError:
    return MatrixError(message, code, **details)


# ---------------------------------------------------------------------------
# Integer helpers
# ---------------------------------------------------------------------------

def _iroot(n: int, k: int) -> int:
    """Floor of the k-th root of a non-negative integer."""
    if k == 1 or n < 2:
        return n
    if k < 1 or k > 256:
        raise _err('Root index out of range', 'invalid_argument')
    lo = 0
    hi = 1 << (math.ceil(n.bit_length() / k) + 1)
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if mid ** k <= n:
            lo = mid
        else:
            hi = mid
    return lo


def _perfect_square(n: int) -> Optional[int]:
    if n < 0:
        return None
    r = math.isqrt(n)
    return r if r * r == n else None


def _perfect_nth_root(n: int, k: int) -> Optional[int]:
    if n < 0:
        return None
    r = _iroot(n, k)
    return r if r ** k == n else None


# ---------------------------------------------------------------------------
# Exact complex rationals (Gaussian rationals)
# ---------------------------------------------------------------------------

def _exact_rational_of(value: Any) -> Fraction:
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        raise _err('Invalid rational component', 'invalid_argument')
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _err(f'Not a finite number: {value}', 'invalid_argument')
        return _parse_rational_str(str(value))
    if isinstance(value, str):
        scalar = parse_scalar(value)
        if isinstance(scalar, Fraction):
            return scalar
        raise _err(f'Expected a real rational, got "{value}"', 'invalid_argument')
    if isinstance(value, dict) and 'n' in value and 'd' in value:
        return Fraction(int(value['n']), int(value['d']))
    if isinstance(value, QComplex) and value.im == 0:
        return value.re
    raise _err('Invalid rational component', 'invalid_argument')


def _parse_rational_str(text: Any) -> Fraction:
    s = str(text if text is not None else '').strip()
    if not s:
        raise _err('Empty number', 'parse_error')
    m = re.match(r'^([+-]?\d+)\s*/\s*([+-]?\d+)$', s)
    if m:
        den = int(m.group(2))
        if den == 0:
            raise _err('Division by zero', 'division_by_zero')
        return Fraction(int(m.group(1)), den)
    m = re.match(r'^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$', s)
    if not m:
        raise _err(f'Invalid number "{text}"', 'parse_error')
    sign = -1 if m.group(1) == '-' else 1
    int_part = m.group(2) or ''
    frac_part = m.group(3)
    if frac_part is None:
        frac_part = m.group(4) or ''
    digits = (int_part + frac_part) or '0'
    exp_raw = int(m.group(5)) if m.group(5) is not None else 0
    if abs(exp_raw) > MAX_EXPONENT:
        raise _err(f'Exponent out of range in "{text}"', 'parse_error')
    exp10 = exp_raw - len(frac_part)
    num = int(digits)
    if exp10 >= 0:
        num *= 10 ** exp10
        den = 1
    else:
        den = 10 ** (-exp10)
    return Fraction(sign * num, den)


def _format_fraction(q: Fraction) -> str:
    return str(q.numerator) if q.denominator == 1 else f'{q.numerator}/{q.denominator}'


def _fraction_to_decimal(q: Fraction, digits: int = 12) -> str:
    if not isinstance(digits, int) or digits < 0 or digits > 1000:
        raise _err('Invalid decimal precision', 'invalid_argument')
    if q.denominator == 1:
        return str(q.numerator)
    neg = q.numerator < 0
    a = abs(q.numerator)
    scale = 10 ** digits
    scaled = a * scale
    qq, r = divmod(scaled, q.denominator)
    if r * 2 >= q.denominator:
        qq += 1
    if qq == 0:
        return '0'
    s = str(qq)
    if digits == 0:
        return ('-' if neg else '') + s
    s = s.rjust(digits + 1, '0')
    int_part = s[: len(s) - digits]
    frac_part = s[len(s) - digits:].rstrip('0')
    out = f'{int_part}.{frac_part}' if frac_part else int_part
    return ('-' if neg else '') + out


def _fraction_to_latex(q: Fraction) -> str:
    if q.denominator == 1:
        return str(q.numerator)
    if q.numerator < 0:
        return f'-\\frac{{{-q.numerator}}}{{{q.denominator}}}'
    return f'\\frac{{{q.numerator}}}{{{q.denominator}}}'


class QComplex:
    """Exact complex number with rational real and imaginary parts."""

    __slots__ = ('re', 'im')

    def __init__(self, re: Any = 0, im: Any = 0) -> None:
        self.re = _exact_rational_of(re)
        self.im = _exact_rational_of(im)

    @staticmethod
    def from_value(value: Any) -> 'QComplex':
        if isinstance(value, QComplex):
            return value
        return QComplex(value, 0)

    @property
    def is_real(self) -> bool:
        return self.im == 0

    @property
    def is_zero(self) -> bool:
        return self.re == 0 and self.im == 0

    def add(self, other: Any) -> 'QComplex':
        o = QComplex.from_value(other)
        return QComplex(self.re + o.re, self.im + o.im)

    def sub(self, other: Any) -> 'QComplex':
        o = QComplex.from_value(other)
        return QComplex(self.re - o.re, self.im - o.im)

    def mul(self, other: Any) -> 'QComplex':
        o = QComplex.from_value(other)
        return QComplex(self.re * o.re - self.im * o.im, self.re * o.im + self.im * o.re)

    def div(self, other: Any) -> 'QComplex':
        o = QComplex.from_value(other)
        denom = o.re * o.re + o.im * o.im
        if denom == 0:
            raise _err('Division by zero', 'division_by_zero')
        return QComplex((self.re * o.re + self.im * o.im) / denom, (self.im * o.re - self.re * o.im) / denom)

    def neg(self) -> 'QComplex':
        return QComplex(-self.re, -self.im)

    def conj(self) -> 'QComplex':
        return QComplex(self.re, -self.im)

    def abs2(self) -> Fraction:
        return self.re * self.re + self.im * self.im

    def inv(self) -> 'QComplex':
        return QComplex(1).div(self)

    def eq(self, other: Any) -> bool:
        return isinstance(other, QComplex) and self.re == other.re and self.im == other.im

    def __eq__(self, other: object) -> bool:
        return self.eq(other)

    def pow(self, exponent: int) -> 'QComplex':
        if isinstance(exponent, Fraction):
            if exponent.denominator != 1:
                raise _err('Exponent must be an integer', 'invalid_argument')
            exponent = exponent.numerator
        exponent = int(exponent)
        if abs(exponent) > MAX_EXPONENT:
            raise _err('Exponent too large', 'invalid_argument')
        if exponent == 0:
            return QComplex(1, 0)
        if exponent < 0:
            return QComplex(1).div(self.pow(-exponent))
        result = QComplex(1, 0)
        base = self
        k = exponent
        while k > 0:
            if k & 1:
                result = result.mul(base)
            k >>= 1
            if k:
                base = base.mul(base)
        return result

    def to_number(self) -> Tuple[float, float]:
        return float(self.re), float(self.im)

    def __str__(self) -> str:
        if self.im == 0:
            return _format_fraction(self.re)
        abs_im = abs(self.im)
        im_text = 'i' if abs_im == 1 else f'{_format_fraction(abs_im)}i'
        if self.re == 0:
            return f'-{im_text}' if self.im < 0 else im_text
        sign = ' - ' if self.im < 0 else ' + '
        return f'{_format_fraction(self.re)}{sign}{im_text}'

    def to_decimal(self, digits: int = 12) -> str:
        re_text = _fraction_to_decimal(self.re, digits)
        im_text = _fraction_to_decimal(abs(self.im), digits)
        if im_text == '0':
            return re_text
        im_part = 'i' if im_text == '1' else f'{im_text}i'
        if re_text == '0':
            return f'-{im_part}' if self.im < 0 else im_part
        sign = ' - ' if self.im < 0 else ' + '
        return f'{re_text}{sign}{im_part}'

    def to_latex(self) -> str:
        if self.im == 0:
            return _fraction_to_latex(self.re)
        abs_im = abs(self.im)
        im_text = 'i' if abs_im == 1 else f'{_fraction_to_latex(abs_im)}i'
        if self.re == 0:
            return f'-{im_text}' if self.im < 0 else im_text
        sign = ' - ' if self.im < 0 else ' + '
        return f'{_fraction_to_latex(self.re)}{sign}{im_text}'


# ---------------------------------------------------------------------------
# Floating-point complex approximations
# ---------------------------------------------------------------------------

def format_real_number(value: float, digits: int = 12, number_format: str = 'normal') -> str:
    """Deterministic decimal formatting shared with the JavaScript engine."""
    digits = max(1, min(15, int(digits)))
    x = float(value)
    if x == 0:
        return '0'
    if not math.isfinite(x):
        if x == math.inf:
            return 'Infinity'
        if x == -math.inf:
            return '-Infinity'
        return 'NaN'
    sign = '-' if x < 0 else ''
    ax = abs(x)
    exp_str = format(ax, f'.{digits - 1}e')
    m = re.match(r'^(\d)(?:\.(\d+))?e([+-]?\d+)$', exp_str)
    if not m:
        return str(x)
    exp = int(m.group(3))
    digits_str = (m.group(1) + (m.group(2) or '')).rstrip('0')
    if not digits_str:
        return '0'

    def scientific() -> str:
        mantissa = f'{digits_str[0]}.{digits_str[1:]}' if len(digits_str) > 1 else digits_str[0]
        return f'{sign}{mantissa}e{"+" if exp >= 0 else ""}{exp}'

    if number_format == 'scientific':
        return scientific()
    if number_format == 'engineering':
        exp_eng = (exp // 3) * 3
        shift = exp - exp_eng
        ds = digits_str
        if shift + 1 > len(ds):
            ds += '0' * (shift + 1 - len(ds))
        int_part = ds[: shift + 1]
        frac_part = ds[shift + 1:]
        return f'{sign}{int_part}{"." + frac_part if frac_part else ""}e{"+" if exp_eng >= 0 else ""}{exp_eng}'
    if -4 <= exp < digits:
        frac_part = ''
        if exp >= 0:
            if len(digits_str) <= exp + 1:
                int_part = digits_str + '0' * (exp + 1 - len(digits_str))
            else:
                int_part = digits_str[: exp + 1]
                frac_part = digits_str[exp + 1:]
        else:
            int_part = '0'
            frac_part = '0' * (-exp - 1) + digits_str
        return f'{sign}{int_part}{"." + frac_part if frac_part else ""}'
    return scientific()


def _number_text_to_latex(text: str) -> str:
    def repl(m: re.Match) -> str:
        mant = m.group(1)
        exponent = int(m.group(2))
        return f'{mant} \\times 10^{{{exponent}}}'

    return re.sub(r'(-?\d+(?:\.\d+)?)e([+-]?\d+)', repl, str(text))


class Approx:
    """Floating-point real or complex value."""

    __slots__ = ('re', 'im')

    def __init__(self, re: float = 0.0, im: float = 0.0) -> None:
        r = float(re)
        i = float(im)
        if math.isnan(r) or math.isnan(i):
            raise _err('Undefined numeric result (NaN)', 'domain_error')
        self.re = 0.0 if r == 0 else r
        self.im = 0.0 if i == 0 else i

    @staticmethod
    def from_complex(z: complex) -> 'Approx':
        return Approx(z.real, z.imag)

    @property
    def is_real(self) -> bool:
        return self.im == 0.0

    @property
    def is_zero(self) -> bool:
        return self.re == 0.0 and self.im == 0.0

    def to_complex(self) -> complex:
        return complex(self.re, self.im)

    def add(self, other: Any) -> 'Approx':
        re, im = _approx_pair(other)
        return Approx(self.re + re, self.im + im)

    def sub(self, other: Any) -> 'Approx':
        re, im = _approx_pair(other)
        return Approx(self.re - re, self.im - im)

    def mul(self, other: Any) -> 'Approx':
        re, im = _approx_pair(other)
        return Approx(self.re * re - self.im * im, self.re * im + self.im * re)

    def div(self, other: Any) -> 'Approx':
        re, im = _approx_pair(other)
        denom = re * re + im * im
        if denom == 0:
            raise _err('Division by zero', 'division_by_zero')
        return Approx((self.re * re + self.im * im) / denom, (self.im * re - self.re * im) / denom)

    def neg(self) -> 'Approx':
        return Approx(-self.re, -self.im)

    def conj(self) -> 'Approx':
        return Approx(self.re, -self.im)

    def abs2(self) -> float:
        return self.re * self.re + self.im * self.im

    def __str__(self) -> str:
        return format_scalar(self)

    def to_latex(self) -> str:
        return scalar_to_latex(self)


def _approx_pair(value: Any) -> Tuple[float, float]:
    if isinstance(value, Approx):
        return value.re, value.im
    if isinstance(value, Fraction):
        return float(value), 0.0
    if isinstance(value, QComplex):
        return value.to_number()
    if isinstance(value, bool):
        return float(value), 0.0
    if isinstance(value, int):
        return float(value), 0.0
    if isinstance(value, float):
        return value, 0.0
    if isinstance(value, complex):
        return value.real, value.imag
    if isinstance(value, dict) and 're' in value:
        return float(value['re']), float(value.get('im', 0.0))
    return float(value), 0.0


# ---------------------------------------------------------------------------
# Scalar dispatching
# ---------------------------------------------------------------------------

def is_scalar(value: Any) -> bool:
    return isinstance(value, (Fraction, QComplex, Approx))


def is_exact_scalar(value: Any) -> bool:
    return isinstance(value, (Fraction, QComplex))


def to_scalar(value: Any, opts: Optional[Dict[str, Any]] = None) -> Any:
    """Convert user input (number, string, Fraction, ...) to an exact scalar."""
    if isinstance(value, (Fraction, QComplex, Approx)):
        return value
    if isinstance(value, bool):
        raise _err('Cannot use boolean as a matrix entry', 'invalid_entry')
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _err(f'Not a finite number: {value}', 'invalid_entry')
        return _parse_rational_str(str(value))
    if isinstance(value, complex):
        return Approx(value.real, value.imag)
    if isinstance(value, str):
        return parse_scalar(value, opts or {})
    if isinstance(value, dict) and 'n' in value and 'd' in value:
        return Fraction(int(value['n']), int(value['d']))
    raise _err(f'Cannot use {type(value).__name__} as a matrix entry', 'invalid_entry')


def _ensure_scalar(value: Any, opts: Optional[Dict[str, Any]] = None) -> Any:
    if isinstance(value, (Fraction, QComplex, Approx)):
        return value
    return to_scalar(value, opts)


def _to_complex_rational_exact(value: Any) -> QComplex:
    v = _ensure_scalar(value)
    if isinstance(v, QComplex):
        return v
    if isinstance(v, Fraction):
        return QComplex(v, 0)
    raise _err('Internal error: approximate value in exact operation', 'internal_error')


def _to_real_rational_exact(value: Any) -> Fraction:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        return v
    if isinstance(v, QComplex) and v.im == 0:
        return v.re
    raise _err('Internal error: non-real value in real operation', 'internal_error')


def scalar_is_exact(value: Any) -> bool:
    return is_exact_scalar(_ensure_scalar(value))


def scalar_is_zero(value: Any) -> bool:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        return v == 0
    if isinstance(v, QComplex):
        return v.is_zero
    return v.re == 0.0 and v.im == 0.0


def scalar_is_real(value: Any) -> bool:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        return True
    if isinstance(v, QComplex):
        return v.im == 0
    return v.im == 0.0


def scalar_is_one(value: Any) -> bool:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        return v == 1
    if isinstance(v, QComplex):
        return v.re == 1 and v.im == 0
    return v.re == 1.0 and v.im == 0.0


def scalar_add(a: Any, b: Any) -> Any:
    a = _ensure_scalar(a)
    b = _ensure_scalar(b)
    if isinstance(a, Approx) or isinstance(b, Approx):
        xr, xi = _approx_pair(a)
        yr, yi = _approx_pair(b)
        return Approx(xr + yr, xi + yi)
    if isinstance(a, QComplex) or isinstance(b, QComplex):
        return _to_complex_rational_exact(a).add(_to_complex_rational_exact(b))
    return _to_real_rational_exact(a) + _to_real_rational_exact(b)


def scalar_sub(a: Any, b: Any) -> Any:
    a = _ensure_scalar(a)
    b = _ensure_scalar(b)
    if isinstance(a, Approx) or isinstance(b, Approx):
        xr, xi = _approx_pair(a)
        yr, yi = _approx_pair(b)
        return Approx(xr - yr, xi - yi)
    if isinstance(a, QComplex) or isinstance(b, QComplex):
        return _to_complex_rational_exact(a).sub(_to_complex_rational_exact(b))
    return _to_real_rational_exact(a) - _to_real_rational_exact(b)


def scalar_mul(a: Any, b: Any) -> Any:
    a = _ensure_scalar(a)
    b = _ensure_scalar(b)
    if isinstance(a, Approx) or isinstance(b, Approx):
        xr, xi = _approx_pair(a)
        yr, yi = _approx_pair(b)
        return Approx(xr * yr - xi * yi, xr * yi + xi * yr)
    if isinstance(a, QComplex) or isinstance(b, QComplex):
        return _to_complex_rational_exact(a).mul(_to_complex_rational_exact(b))
    return _to_real_rational_exact(a) * _to_real_rational_exact(b)


def scalar_div(a: Any, b: Any) -> Any:
    a = _ensure_scalar(a)
    b = _ensure_scalar(b)
    if scalar_is_zero(b):
        raise _err('Division by zero', 'division_by_zero')
    if isinstance(a, Approx) or isinstance(b, Approx):
        xr, xi = _approx_pair(a)
        yr, yi = _approx_pair(b)
        denom = yr * yr + yi * yi
        return Approx((xr * yr + xi * yi) / denom, (xi * yr - xr * yi) / denom)
    if isinstance(a, QComplex) or isinstance(b, QComplex):
        return _to_complex_rational_exact(a).div(_to_complex_rational_exact(b))
    return _to_real_rational_exact(a) / _to_real_rational_exact(b)


def scalar_neg(a: Any) -> Any:
    a = _ensure_scalar(a)
    if isinstance(a, Fraction):
        return -a
    return a.neg()


def scalar_conj(a: Any) -> Any:
    a = _ensure_scalar(a)
    if isinstance(a, Fraction):
        return a
    return a.conj()


def scalar_abs2(a: Any) -> Any:
    a = _ensure_scalar(a)
    if isinstance(a, Fraction):
        return a * a
    if isinstance(a, QComplex):
        return a.abs2()
    return Approx(a.re * a.re + a.im * a.im, 0.0)


def _sqrt_rational_exact(q: Fraction) -> Optional[Fraction]:
    if q < 0:
        return None
    rn = _perfect_square(q.numerator)
    rd = _perfect_square(q.denominator)
    if rn is None or rd is None:
        return None
    return Fraction(rn, rd)


def sqrt_scalar_exact(value: Any) -> Optional[Any]:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        if v == 0:
            return RAT_ZERO
        if v > 0:
            return _sqrt_rational_exact(v)
        r = _sqrt_rational_exact(-v)
        return None if r is None else QComplex(0, r)
    if isinstance(v, QComplex):
        if v.im == 0:
            return sqrt_scalar_exact(v.re)
        n2 = v.abs2()
        r = _sqrt_rational_exact(n2)
        if r is None:
            return None
        u2 = (r + v.re) / 2
        w2 = (r - v.re) / 2
        if u2 < 0 or w2 < 0:
            return None
        u = _sqrt_rational_exact(u2)
        w = _sqrt_rational_exact(w2)
        if u is None or w is None:
            return None
        ur = u
        wi = -w if v.im < 0 else w
        return QComplex(ur, wi)
    return None


def scalar_abs(a: Any) -> Any:
    a = _ensure_scalar(a)
    if isinstance(a, Fraction):
        return abs(a)
    if isinstance(a, QComplex):
        n2 = a.abs2()
        root = _sqrt_rational_exact(n2)
        if root is not None:
            return root
        return Approx(math.hypot(a.re, a.im), 0.0)
    return Approx(math.hypot(a.re, a.im), 0.0)


def _csqrt_pair(z: Tuple[float, float]) -> Tuple[float, float]:
    re, im = z
    if im == 0.0:
        if re >= 0:
            return math.sqrt(re), 0.0
        return 0.0, math.sqrt(-re)
    r = math.hypot(re, im)
    u = math.sqrt((r + re) / 2)
    v_raw = math.sqrt(max(0.0, (r - re) / 2))
    v = -v_raw if im < 0 else v_raw
    return u, v


def _c_pow_pair(a: Tuple[float, float], b: Tuple[float, float]) -> Tuple[float, float]:
    a_re, a_im = a
    b_re, b_im = b
    if a_re == 0.0 and a_im == 0.0:
        if b_re == 0.0 and b_im == 0.0:
            return 1.0, 0.0
        if b_im == 0.0 and b_re > 0:
            return 0.0, 0.0
        raise _err('Zero raised to a non-positive power is undefined', 'domain_error')
    if a_im == 0.0 and b_im == 0.0 and a_re > 0:
        return math.pow(a_re, b_re), 0.0
    log_a = complex(math.log(math.hypot(a_re, a_im)), math.atan2(a_im, a_re))
    exp_arg = complex(b_re, b_im) * log_a
    res = complex(math.exp(exp_arg.real) * math.cos(exp_arg.imag), math.exp(exp_arg.real) * math.sin(exp_arg.imag))
    return res.real, res.imag


def scalar_sqrt(a: Any) -> Any:
    a = _ensure_scalar(a)
    if not isinstance(a, Approx):
        exact = sqrt_scalar_exact(a)
        if exact is not None:
            return exact
        re, im = _approx_pair(a)
        r = _csqrt_pair((re, im))
        return Approx(r[0], r[1])
    r = _csqrt_pair((a.re, a.im))
    return Approx(r[0], r[1])


def scalar_cbrt(a: Any) -> Any:
    a = _ensure_scalar(a)
    if isinstance(a, Fraction):
        sign = -1 if a < 0 else 1
        ab = abs(a)
        rn = _perfect_nth_root(ab.numerator, 3)
        rd = _perfect_nth_root(ab.denominator, 3)
        if rn is not None and rd is not None:
            return Fraction(sign * rn, rd)
        return Approx(math.cbrt(float(a)), 0.0)
    if isinstance(a, QComplex) and a.im == 0:
        return scalar_cbrt(a.re)
    re, im = _approx_pair(a)
    r = math.hypot(re, im)
    if r == 0:
        return Approx(0.0, 0.0)
    theta = math.atan2(im, re) / 3
    rr = math.cbrt(r)
    return Approx(rr * math.cos(theta), rr * math.sin(theta))


def _exact_nth_root(a: Any, q: int) -> Optional[Any]:
    if q == 2:
        return sqrt_scalar_exact(a)
    if isinstance(a, QComplex) and a.im != 0:
        return None
    r = a.re if isinstance(a, QComplex) else a
    if not isinstance(r, Fraction):
        return None
    if r == 0:
        return RAT_ZERO
    sign = -1 if r < 0 else 1
    if r < 0 and q % 2 == 0:
        pos = abs(r)
        rn = _perfect_nth_root(pos.numerator, q)
        rd = _perfect_nth_root(pos.denominator, q)
        if rn is None or rd is None:
            return None
        if q == 2:
            return QComplex(0, Fraction(rn, rd))
        return None
    ab = abs(r)
    rn = _perfect_nth_root(ab.numerator, q)
    rd = _perfect_nth_root(ab.denominator, q)
    if rn is None or rd is None:
        return None
    root = Fraction(rn, rd)
    if sign < 0 and q % 2 == 1:
        root = -root
    return root


def scalar_pow(a: Any, b: Any) -> Any:
    a = _ensure_scalar(a)
    b = _ensure_scalar(b)
    if isinstance(b, Fraction) and b.denominator == 1:
        e = b.numerator
        if isinstance(a, Fraction):
            if abs(e) > MAX_EXPONENT:
                raise _err('Exponent too large', 'invalid_argument')
            if e == 0:
                return Fraction(1)
            if e < 0 and a == 0:
                raise _err('Division by zero', 'division_by_zero')
            return a ** e
        if isinstance(a, QComplex):
            return a.pow(e)
        re, im = _c_pow_pair((a.re, a.im), (float(e), 0.0))
        return Approx(re, im)
    if isinstance(b, QComplex) and b.im == 0:
        return scalar_pow(a, b.re)
    if isinstance(b, Fraction) and not isinstance(a, Approx):
        q = b.denominator
        if q <= 64:
            root = _exact_nth_root(a, q)
            if root is not None:
                p = b.numerator
                if isinstance(root, Fraction):
                    return scalar_pow(root, Fraction(p))
                if isinstance(root, QComplex):
                    return root.pow(p)
    xr, xi = _approx_pair(a)
    yr, yi = _approx_pair(b)
    re, im = _c_pow_pair((xr, xi), (yr, yi))
    return Approx(re, im)


def scalar_factorial(a: Any) -> Any:
    a = _ensure_scalar(a)
    if not isinstance(a, Fraction) or a.denominator != 1 or a < 0:
        raise _err('Factorial requires a non-negative integer', 'domain_error')
    n = a.numerator
    if n > 5000:
        raise _err('Factorial argument is too large (limit 5000)', 'invalid_argument')
    return Fraction(math.factorial(n))


def scalar_equals_exact(a: Any, b: Any) -> bool:
    a = _ensure_scalar(a)
    b = _ensure_scalar(b)
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        return a == b
    if isinstance(a, QComplex) or isinstance(b, QComplex):
        if isinstance(a, Approx) or isinstance(b, Approx):
            return False
        return _to_complex_rational_exact(a).eq(_to_complex_rational_exact(b))
    return False


def scalar_approx_equals(a: Any, b: Any, tolerance: float = 1e-9) -> bool:
    xr, xi = _approx_pair(_ensure_scalar(a))
    yr, yi = _approx_pair(_ensure_scalar(b))
    scale = max(1.0, math.hypot(xr, xi), math.hypot(yr, yi))
    return math.hypot(xr - yr, xi - yi) <= tolerance * scale


def scalar_to_number(a: Any) -> Tuple[float, float]:
    return _approx_pair(_ensure_scalar(a))


def scalar_sign(a: Any) -> int:
    a = _ensure_scalar(a)
    if isinstance(a, Approx):
        if a.im != 0:
            raise _err('Sign is not defined for complex numbers', 'domain_error')
        return 0 if a.re == 0 else (-1 if a.re < 0 else 1)
    if isinstance(a, QComplex):
        if a.im != 0:
            raise _err('Sign is not defined for complex numbers', 'domain_error')
        return 0 if a.re == 0 else (-1 if a.re < 0 else 1)
    return 0 if a == 0 else (-1 if a < 0 else 1)


def scalar_magnitude(a: Any) -> float:
    re, im = _approx_pair(_ensure_scalar(a))
    return math.hypot(re, im)


def format_scalar(value: Any, fmt: str = 'exact', digits: int = 12, number_format: str = 'normal', decimal: bool = False) -> str:
    v = _ensure_scalar(value)
    is_decimal = decimal or fmt == 'decimal'
    if isinstance(v, Fraction):
        return _fraction_to_decimal(v, digits) if is_decimal else _format_fraction(v)
    if isinstance(v, QComplex):
        return v.to_decimal(digits) if is_decimal else str(v)
    return _format_approx(v, digits=digits, number_format=number_format)


def _format_approx(v: Approx, digits: int = 12, number_format: str = 'normal') -> str:
    if v.im == 0.0:
        return format_real_number(v.re, digits, number_format)
    im_text = format_real_number(abs(v.im), digits, number_format)
    im_part = 'i' if im_text == '1' else f'{im_text}i'
    if v.re == 0.0:
        return f'-{im_part}' if v.im < 0 else im_part
    sign = ' - ' if v.im < 0 else ' + '
    return f'{format_real_number(v.re, digits, number_format)}{sign}{im_part}'


def scalar_to_latex(value: Any, digits: int = 12, number_format: str = 'normal') -> str:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        return _fraction_to_latex(v)
    if isinstance(v, QComplex):
        return v.to_latex()
    if v.im == 0.0:
        return _number_text_to_latex(format_real_number(v.re, digits, number_format))
    abs_im = _number_text_to_latex(format_real_number(abs(v.im), digits, number_format))
    im_part = 'i' if abs_im == '1' else f'{abs_im}i'
    if v.re == 0.0:
        return f'-{im_part}' if v.im < 0 else im_part
    re_text = _number_text_to_latex(format_real_number(v.re, digits, number_format))
    sign = ' - ' if v.im < 0 else ' + '
    return f'{re_text}{sign}{im_part}'


# ---------------------------------------------------------------------------
# LaTeX / Unicode normalisation for scalar entries
# ---------------------------------------------------------------------------

_SUPERSCRIPTS = {'⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9'}


def _strip_math_delimiters(text: Any) -> str:
    s = str(text if text is not None else '').strip()
    if s.startswith('$$') and s.endswith('$$') and len(s) >= 4:
        s = s[2:-2].strip()
    elif s.startswith('$') and s.endswith('$') and len(s) >= 2:
        s = s[1:-1].strip()
    if s.startswith('\\[') and s.endswith('\\]') and len(s) >= 4:
        s = s[2:-2].strip()
    if s.startswith('\\(') and s.endswith('\\)') and len(s) >= 4:
        s = s[2:-2].strip()
    return s


def latex_to_plain(source: Any) -> str:
    """Convert a LaTeX scalar fragment (fractions, roots, powers, symbols) to plain text."""
    s = str(source if source is not None else '')
    i = 0
    n = len(s)

    def skip_spaces() -> None:
        nonlocal i
        while i < n and s[i].isspace():
            i += 1

    def read_arg() -> str:
        nonlocal i
        skip_spaces()
        if i >= n:
            raise _err('Missing LaTeX argument', 'parse_error', position=i)
        if s[i] == '{':
            depth = 0
            start = i + 1
            while i < n:
                if s[i] == '\\':
                    i += 2
                    continue
                if s[i] == '{':
                    depth += 1
                elif s[i] == '}':
                    depth -= 1
                    if depth == 0:
                        body = s[start:i]
                        i += 1
                        return body
                i += 1
            raise _err('Unbalanced braces in LaTeX', 'parse_error', position=start)
        if s[i] == '\\':
            start = i
            i += 1
            while i < n and s[i].isalpha():
                i += 1
            if i == start + 1:
                i += 1
            return s[start:i]
        ch = s[i]
        i += 1
        return ch

    def parse_segment(stop_at_brace: bool) -> str:
        nonlocal i
        out = ''
        while i < n:
            ch = s[i]
            if ch == '}':
                if stop_at_brace:
                    return out
                raise _err('Unbalanced braces in LaTeX', 'parse_error', position=i)
            if ch == '{':
                i += 1
                inner = parse_segment(True)
                i += 1
                out += f'({inner})'
                continue
            if ch == '\\':
                start = i
                i += 1
                if i >= n:
                    raise _err('Trailing backslash in LaTeX', 'parse_error', position=start)
                if s[i] == '\\':
                    raise _err('Unexpected row separator in a scalar expression', 'parse_error', position=start)
                if s[i].isalpha():
                    while i < n and s[i].isalpha():
                        i += 1
                    name = s[start + 1:i]
                    if name in ('frac', 'dfrac', 'tfrac', 'cfrac'):
                        a = read_arg()
                        b = read_arg()
                        out += f'(({latex_to_plain(a)})/({latex_to_plain(b)}))'
                    elif name == 'sqrt':
                        skip_spaces()
                        index = None
                        if i < n and s[i] == '[':
                            end = s.find(']', i)
                            if end < 0:
                                raise _err('Unbalanced optional argument in \\sqrt', 'parse_error', position=i)
                            index = s[i + 1:end]
                            i = end + 1
                        body = read_arg()
                        plain = latex_to_plain(body)
                        if index is None:
                            out += f'sqrt({plain})'
                        else:
                            out += f'(({plain})^(1/({latex_to_plain(index)})))'
                    elif name in ('mathrm', 'mathbf', 'mathit', 'mathsf', 'mathtt', 'text', 'textrm', 'textbf', 'textit', 'operatorname'):
                        out += latex_to_plain(read_arg())
                    elif name in ('left', 'right'):
                        skip_spaces()
                        if i < n and s[i] == '.':
                            i += 1
                        elif i < n and s[i] == '\\':
                            st = i
                            i += 1
                            while i < n and s[i].isalpha():
                                i += 1
                            if i == st + 1:
                                i += 1
                            dname = s[st + 1:i]
                            if dname in ('lbrace', 'langle', 'lbrack'):
                                out += '('
                            elif dname in ('rbrace', 'rangle', 'rbrack'):
                                out += ')'
                            elif dname in ('vert', 'lvert', 'rvert', 'Vert', 'lVert', 'rVert'):
                                out += '|'
                        else:
                            dch = s[i] if i < n else ''
                            i += 1
                            if dch in '([{⟨':
                                out += '('
                            elif dch in ')]}⟩':
                                out += ')'
                            elif dch == '|':
                                out += '|'
                            else:
                                out += dch
                    elif name in ('pi', 'tau', 'phi', 'varphi'):
                        out += 'phi' if name == 'varphi' else name
                    elif name in ('cdot', 'times', 'ast'):
                        out += '*'
                    elif name == 'div':
                        out += '/'
                    elif name in ('quad', 'qquad', ' '):
                        out += ' '
                    elif name in ('lbrace', 'langle'):
                        out += '('
                    elif name in ('rbrace', 'rangle'):
                        out += ')'
                    else:
                        raise _err(f'Unsupported LaTeX command \\{name} in scalar expression', 'parse_error', position=start)
                else:
                    esc = s[i]
                    i += 1
                    if esc in (',', ';', ':', ' '):
                        out += ' '
                    elif esc == '!':
                        pass
                    elif esc == '{':
                        out += '('
                    elif esc == '}':
                        out += ')'
                    elif esc == '|':
                        out += '|'
                    elif esc in '+-*/':
                        out += esc
                    else:
                        raise _err(f'Unsupported LaTeX escape \\{esc} in scalar expression', 'parse_error', position=start)
                continue
            if ch == '^':
                i += 1
                arg = read_arg()
                out += f'^({latex_to_plain(arg)})'
                continue
            if ch == '_':
                raise _err('Subscripts are not valid in a numeric matrix entry', 'parse_error', position=i)
            out += ch
            i += 1
        if stop_at_brace:
            raise _err('Unbalanced braces in LaTeX', 'parse_error', position=i)
        return out

    return parse_segment(False)


def _normalize_scalar_source(source: Any) -> str:
    s = str(source if source is not None else '').strip()
    if not s:
        raise _err('Empty expression', 'parse_error', position=0)
    s = _strip_math_delimiters(s)
    if re.search(r'[\\{}]', s):
        s = latex_to_plain(s)
    s = (s.replace('−', '-').replace('–', '-').replace('—', '-')
         .replace('×', '*').replace('·', '*').replace('⋅', '*').replace('∗', '*')
         .replace('÷', '/')
         .replace('π', 'pi').replace('τ', 'tau').replace('φ', 'phi'))

    def sup_repl(m: re.Match) -> str:
        return '^' + ''.join(_SUPERSCRIPTS[c] for c in m.group(1))

    s = re.sub(r'([⁰¹²³⁴⁵⁶⁷⁸⁹]+)', sup_repl, s)
    return s


# ---------------------------------------------------------------------------
# Scalar expression parser
# ---------------------------------------------------------------------------

ANGLE_MODES = {'rad', 'deg', 'grad'}

FUNCTION_NAMES = {
    'sqrt', 'cbrt', 'root', 'nthroot', 'abs', 'sign', 'floor', 'ceil', 'round', 'trunc',
    'exp', 'ln', 'log', 'log10', 'log2', 'lg',
    'sin', 'cos', 'tan', 'sec', 'csc', 'cot', 'asin', 'acos', 'atan', 'arcsin', 'arccos', 'arctan', 'atan2',
    'sinh', 'cosh', 'tanh', 'asinh', 'acosh', 'atanh', 'arcsinh', 'arccosh', 'arctanh',
    're', 'im', 'conj', 'arg', 'deg', 'rad', 'min', 'max', 'gcd', 'lcm', 'mod', 'factorial',
}

FUNCTION_ALIASES = {
    'arcsin': 'asin', 'arccos': 'acos', 'arctan': 'atan',
    'arcsinh': 'asinh', 'arccosh': 'acosh', 'arctanh': 'atanh',
    'nthroot': 'root', 'lg': 'log10',
}


def _tokenize_scalar(src: str) -> List[Dict[str, Any]]:
    tokens: List[Dict[str, Any]] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or ch == '.':
            m = re.match(r'(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', src[i:])
            if not m:
                raise _err(f'Invalid number at position {i} in "{src}"', 'parse_error', position=i)
            text = m.group(0)
            tokens.append({'t': 'num', 'v': _parse_rational_str(text), 'pos': i})
            i += len(text)
            continue
        if ch.isalpha() or ch == '_' or '\u0370' <= ch <= '\u03ff':
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == '_' or '\u0370' <= src[j] <= '\u03ff'):
                j += 1
            tokens.append({'t': 'ident', 'v': src[i:j], 'pos': i})
            i = j
            continue
        if ch == '√':
            tokens.append({'t': 'prefixfn', 'v': 'sqrt', 'pos': i})
            i += 1
            continue
        if ch == '∛':
            tokens.append({'t': 'prefixfn', 'v': 'cbrt', 'pos': i})
            i += 1
            continue
        if ch == '*' and i + 1 < n and src[i + 1] == '*':
            tokens.append({'t': 'op', 'v': '^', 'pos': i})
            i += 2
            continue
        if ch in '+-*/^(),!%°|':
            tokens.append({'t': 'op', 'v': ch, 'pos': i})
            i += 1
            continue
        raise _err(f'Unexpected character "{ch}" at position {i} in "{src}"', 'parse_error', position=i)
    tokens.append({'t': 'eof', 'pos': n})
    return tokens


def _lookup_constant(name: str) -> Optional[Any]:
    if name in ('pi', 'π'):
        return Approx(math.pi, 0.0)
    if name == 'e':
        return Approx(math.e, 0.0)
    if name in ('tau', 'τ'):
        return Approx(2 * math.pi, 0.0)
    if name in ('phi', 'φ'):
        return Approx((1 + math.sqrt(5)) / 2, 0.0)
    if name == 'i':
        return QComplex(0, 1)
    return None


def parse_scalar(inp: Any, opts: Optional[Dict[str, Any]] = None) -> Any:
    """Parse a scalar expression (plain text, Unicode or LaTeX fragments)."""
    opts = opts or {}
    if isinstance(inp, (Fraction, QComplex, Approx)):
        return inp
    if isinstance(inp, complex):
        return Approx(inp.real, inp.imag)
    if isinstance(inp, bool):
        raise _err('Cannot use boolean as a matrix entry', 'invalid_entry')
    if isinstance(inp, int):
        return Fraction(inp)
    if isinstance(inp, float):
        if not math.isfinite(inp):
            raise _err(f'Not a finite number: {inp}', 'parse_error')
        return _parse_rational_str(str(inp))
    raw_source = str(inp if inp is not None else '')
    if not raw_source.strip():
        raise _err('Empty expression', 'parse_error', position=0)
    angle_mode = opts.get('angleMode', opts.get('angle_mode', 'rad'))
    if angle_mode not in ANGLE_MODES:
        raise _err(f'Unknown angle mode "{angle_mode}"', 'invalid_argument')
    source = _normalize_scalar_source(raw_source)
    tokens = _tokenize_scalar(source)
    pos = 0

    def peek(k: int = 0) -> Dict[str, Any]:
        return tokens[min(pos + k, len(tokens) - 1)]

    def advance() -> Dict[str, Any]:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    def is_op(tok: Dict[str, Any], v: str) -> bool:
        return tok is not None and tok['t'] == 'op' and tok['v'] == v

    def fail(message: str, tok: Optional[Dict[str, Any]] = None) -> None:
        tok = tok if tok is not None else peek()
        raise _err(f'{message} at position {tok["pos"]} in "{raw_source}"', 'parse_error', position=tok['pos'])

    def can_start_implicit(tok: Dict[str, Any]) -> bool:
        return tok['t'] in ('num', 'ident', 'prefixfn') or is_op(tok, '(')

    def parse_primary() -> Any:
        tok = advance()
        if tok['t'] == 'num':
            return tok['v']
        if tok['t'] == 'prefixfn':
            arg = parse_unary()
            return call_scalar_function(tok['v'], [arg], opts, tok)
        if tok['t'] == 'ident':
            raw_name = tok['v']
            lower = raw_name.lower()
            if is_op(peek(), '('):
                advance()
                args: List[Any] = []
                if not is_op(peek(), ')'):
                    args.append(parse_add())
                    while is_op(peek(), ','):
                        advance()
                        args.append(parse_add())
                if not is_op(peek(), ')'):
                    fail('Expected ")"', peek())
                advance()
                return call_scalar_function(lower, args, opts, tok)
            if lower in FUNCTION_NAMES:
                arg = parse_unary()
                return call_scalar_function(lower, [arg], opts, tok)
            constant = _lookup_constant(lower)
            if constant is not None:
                return constant
            variables = opts.get('vars') or {}
            if raw_name in variables:
                return to_scalar(variables[raw_name], opts)
            if lower in variables:
                return to_scalar(variables[lower], opts)
            fail(f'Unknown symbol "{raw_name}"', tok)
        if is_op(tok, '('):
            value = parse_add()
            if not is_op(peek(), ')'):
                fail('Expected ")"', peek())
            advance()
            return value
        if is_op(tok, '|'):
            value = parse_add()
            if not is_op(peek(), '|'):
                fail('Expected closing "|"', peek())
            advance()
            return scalar_abs(value)
        if tok['t'] == 'eof':
            fail('Unexpected end of expression', tok)
        fail(f'Unexpected token "{tok.get("v", tok["t"])}"', tok)

    def parse_postfix() -> Any:
        value = parse_primary()
        while True:
            tok = peek()
            if is_op(tok, '!'):
                advance()
                value = scalar_factorial(value)
            elif is_op(tok, '%'):
                advance()
                value = scalar_div(value, Fraction(100))
            elif is_op(tok, '°'):
                advance()
                value = scalar_mul(value, Approx(math.pi / 180, 0.0))
            else:
                break
        return value

    def parse_power() -> Any:
        base = parse_postfix()
        if is_op(peek(), '^'):
            advance()
            exponent = parse_unary()
            return scalar_pow(base, exponent)
        return base

    def parse_unary() -> Any:
        if is_op(peek(), '+'):
            advance()
            return parse_unary()
        if is_op(peek(), '-'):
            advance()
            return scalar_neg(parse_unary())
        return parse_power()

    def parse_mul() -> Any:
        left = parse_unary()
        while True:
            tok = peek()
            if is_op(tok, '*') or is_op(tok, '/'):
                advance()
                right = parse_unary()
                left = scalar_mul(left, right) if tok['v'] == '*' else scalar_div(left, right)
            elif can_start_implicit(tok):
                right = parse_unary()
                left = scalar_mul(left, right)
            else:
                break
        return left

    def parse_add() -> Any:
        left = parse_mul()
        while is_op(peek(), '+') or is_op(peek(), '-'):
            op = advance()['v']
            right = parse_mul()
            left = scalar_add(left, right) if op == '+' else scalar_sub(left, right)
        return left

    result = parse_add()
    if peek()['t'] != 'eof':
        fail(f'Unexpected token "{peek().get("v", peek()["t"])}"', peek())
    return result


# ---------------------------------------------------------------------------
# Scalar functions
# ---------------------------------------------------------------------------

def _require_args(name: str, args: Sequence[Any], minimum: int, maximum: Optional[int] = None, tok: Optional[Dict[str, Any]] = None) -> None:
    if maximum is None:
        maximum = minimum
    if len(args) < minimum or len(args) > maximum:
        expected = f'{minimum}' if minimum == maximum else f'{minimum} to {maximum}'
        where = f' at position {tok["pos"]}' if tok else ''
        raise _err(
            f'Function "{name}" expects {expected} argument{"s" if maximum != 1 else ""}, got {len(args)}{where}',
            'arity_error',
        )


def _real_number(value: Any, name: str) -> float:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        return float(v)
    if isinstance(v, QComplex):
        if v.im != 0:
            raise _err(f'Function "{name}" requires a real number', 'domain_error')
        return float(v.re)
    if v.im != 0:
        raise _err(f'Function "{name}" requires a real number', 'domain_error')
    return v.re


def _floor_rational(r: Fraction) -> int:
    return r.numerator // r.denominator


def _ceil_rational(r: Fraction) -> int:
    return -((-r.numerator) // r.denominator)


def _round_rational_half_away(r: Fraction) -> int:
    neg = r.numerator < 0
    a = abs(r.numerator)
    q = (2 * a + r.denominator) // (2 * r.denominator)
    return -q if neg else q


def _apply_rounding(name: str, value: Any) -> Any:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        if name == 'floor':
            return Fraction(_floor_rational(v))
        if name == 'ceil':
            return Fraction(_ceil_rational(v))
        if name == 'round':
            return Fraction(_round_rational_half_away(v))
        return Fraction(int(v))
    x = _real_number(v, name)
    if name == 'floor':
        return Fraction(math.floor(x))
    if name == 'ceil':
        return Fraction(math.ceil(x))
    if name == 'round':
        r = -math.floor(-x + 0.5) if x < 0 else math.floor(x + 0.5)
        return Fraction(int(r))
    return Fraction(int(x))


def _clean_trig_result(c: complex, real_input: bool = False) -> Approx:
    re = c.real
    im = c.imag
    if real_input and abs(im) < 1e-12:
        im = 0.0
    if abs(im) < 1e-14:
        im = 0.0
    if abs(re) < 1e-15:
        re = 0.0
    if abs(abs(re) - 1) < 1e-15:
        re = math.copysign(1.0, re)
    return Approx(re, im)


_SIN_EXACT_DEG = {
    0: Fraction(0), 30: Fraction(1, 2), 90: Fraction(1), 150: Fraction(1, 2),
    180: Fraction(0), 210: Fraction(-1, 2), 270: Fraction(-1), 330: Fraction(-1, 2),
}
_COS_EXACT_DEG = {
    0: Fraction(1), 60: Fraction(1, 2), 90: Fraction(0), 120: Fraction(-1, 2),
    180: Fraction(-1), 240: Fraction(-1, 2), 270: Fraction(0), 300: Fraction(1, 2),
}
_TAN_EXACT_DEG = {
    0: Fraction(0), 45: Fraction(1), 135: Fraction(-1), 180: Fraction(0),
    225: Fraction(1), 315: Fraction(-1),
}


def _degrees_of_angle(arg: Any, angle_mode: str) -> Optional[Fraction]:
    if not isinstance(arg, Fraction):
        return None
    if angle_mode == 'deg':
        return arg
    if angle_mode == 'grad':
        return arg * Fraction(9, 10)
    return RAT_ZERO if arg == 0 else None


def _reduce_degrees(d: Fraction) -> Fraction:
    den = d.denominator * 360
    q = d.numerator // den
    return d - Fraction(q * 360)


def _exact_trig(name: str, arg: Any, angle_mode: str) -> Optional[Fraction]:
    deg = _degrees_of_angle(arg, angle_mode)
    if deg is None:
        return None
    reduced = _reduce_degrees(deg)
    if reduced.denominator != 1:
        return None
    key = reduced.numerator
    if name == 'tan' and key in (90, 270):
        raise _err(f'tan is undefined at {key}°', 'domain_error')
    table = _SIN_EXACT_DEG if name == 'sin' else _COS_EXACT_DEG if name == 'cos' else _TAN_EXACT_DEG
    return table.get(key)


def _angle_from_radians(rad: float, angle_mode: str) -> Any:
    if angle_mode == 'deg':
        deg = rad * 180 / math.pi
        rounded = round(deg)
        if abs(deg - rounded) < 1e-11:
            return Fraction(int(rounded))
        return Approx(deg, 0.0)
    if angle_mode == 'grad':
        grad = rad * 200 / math.pi
        rounded = round(grad)
        if abs(grad - rounded) < 1e-11:
            return Fraction(int(rounded))
        return Approx(grad, 0.0)
    if abs(rad) < 1e-15:
        return RAT_ZERO
    return Approx(rad, 0.0)


def _exact_log_base(x: Any, base: Any) -> Optional[Fraction]:
    if not isinstance(x, Fraction) or not isinstance(base, Fraction):
        return None
    if x <= 0 or base <= 0 or base == 1:
        return None
    if x == 1:
        return RAT_ZERO
    base_above = base > 1
    b = base if base_above else 1 / base
    sign_base = 1 if base_above else -1
    x_above = x >= 1
    target = x if x_above else 1 / x
    sign_x = 1 if x_above else -1
    p = RAT_ONE
    for k in range(1, 2001):
        p *= b
        if p == target:
            return Fraction(sign_base * sign_x * k)
        if p > target:
            break
    return None


def _complex_log_quotient(x: Any, base: Any) -> Approx:
    xr, xi = _approx_pair(x)
    b_re, b_im = _approx_pair(base)
    a = cmath.log(complex(xr, xi))
    b = cmath.log(complex(b_re, b_im))
    return Approx.from_complex(a / b)



def _call_scalar_function_impl(raw_name: str, args: Sequence[Any], opts: Optional[Dict[str, Any]] = None, tok: Optional[Dict[str, Any]] = None) -> Any:
    opts = opts or {}
    name = raw_name.lower()
    name = FUNCTION_ALIASES.get(name, name)
    angle_mode = opts.get('angleMode', opts.get('angle_mode', 'rad'))

    def at() -> Dict[str, Any]:
        return {'position': tok['pos']} if tok else {}

    def unary_approx(fn) -> Approx:
        _require_args(name, args, 1, 1, tok)
        re, im = _approx_pair(args[0])
        return Approx.from_complex(fn(complex(re, im)))

    if name == 'sqrt':
        _require_args(name, args, 1, 1, tok)
        return scalar_sqrt(args[0])
    if name == 'cbrt':
        _require_args(name, args, 1, 1, tok)
        return scalar_cbrt(args[0])
    if name == 'root':
        _require_args(name, args, 2, 2, tok)
        idx = _ensure_scalar(args[1])
        if not isinstance(idx, Fraction) or idx.denominator != 1 or idx == 0:
            raise _err('root index must be a non-zero integer', 'domain_error', **at())
        return scalar_pow(args[0], Fraction(1) / idx)
    if name == 'abs':
        _require_args(name, args, 1, 1, tok)
        return scalar_abs(args[0])
    if name == 'sign':
        _require_args(name, args, 1, 1, tok)
        return Fraction(scalar_sign(args[0]))
    if name in ('floor', 'ceil', 'round', 'trunc'):
        _require_args(name, args, 1, 1, tok)
        return _apply_rounding(name, args[0])
    if name == 'exp':
        _require_args(name, args, 1, 1, tok)
        a = _ensure_scalar(args[0])
        if isinstance(a, Fraction) and a == 0:
            return RAT_ONE
        if isinstance(a, QComplex) and a.is_zero:
            return RAT_ONE
        return unary_approx(cmath.exp)
    if name == 'ln':
        _require_args(name, args, 1, 1, tok)
        a = _ensure_scalar(args[0])
        if isinstance(a, Fraction) and a == 1:
            return RAT_ZERO
        if isinstance(a, QComplex) and a.re == 1 and a.im == 0:
            return RAT_ZERO
        return unary_approx(cmath.log)
    if name in ('log10', 'log2'):
        _require_args(name, args, 1, 1, tok)
        base = Fraction(10) if name == 'log10' else RAT_TWO
        exact = _exact_log_base(_ensure_scalar(args[0]), base)
        if exact is not None:
            return exact
        return unary_approx(lambda z, b=float(base): cmath.log(z) / math.log(b))
    if name == 'log':
        if len(args) == 1:
            exact = _exact_log_base(_ensure_scalar(args[0]), Fraction(10))
            if exact is not None:
                return exact
            return unary_approx(lambda z: cmath.log(z) / math.log(10))
        _require_args(name, args, 2, 2, tok)
        exact = _exact_log_base(_ensure_scalar(args[0]), _ensure_scalar(args[1]))
        if exact is not None:
            return exact
        xr, xi = _approx_pair(args[0])
        b_re, b_im = _approx_pair(args[1])
        return Approx.from_complex(cmath.log(complex(xr, xi)) / cmath.log(complex(b_re, b_im)))
    if name in ('sin', 'cos', 'tan'):
        _require_args(name, args, 1, 1, tok)
        exact = _exact_trig(name, _ensure_scalar(args[0]), angle_mode)
        if exact is not None:
            return exact
        a = _ensure_scalar(args[0])
        real_input = scalar_is_real(a)
        re, im = _approx_pair(a)
        z = complex(re, im)
        if angle_mode == 'deg':
            z *= math.pi / 180
        elif angle_mode == 'grad':
            z *= math.pi / 200
        fn = cmath.sin if name == 'sin' else cmath.cos if name == 'cos' else cmath.tan
        if real_input and z.imag == 0:
            base_fn = math.sin if name == 'sin' else math.cos if name == 'cos' else math.tan
            return _clean_trig_result(complex(base_fn(z.real), 0.0), True)
        return _clean_trig_result(fn(z), real_input)
    if name in ('sec', 'csc', 'cot'):
        _require_args(name, args, 1, 1, tok)
        base_name = 'cos' if name == 'sec' else 'sin' if name == 'csc' else 'tan'
        v = call_scalar_function(base_name, args, opts, tok)
        if scalar_is_zero(v):
            raise _err(f'{name} is undefined at this angle', 'domain_error', **at())
        return scalar_div(RAT_ONE, v)
    if name in ('asin', 'acos', 'atan'):
        _require_args(name, args, 1, 1, tok)
        re, im = _approx_pair(args[0])
        if im == 0 and -1 <= re <= 1 and name in ('asin', 'acos'):
            rad = math.asin(re) if name == 'asin' else math.acos(re)
            return _angle_from_radians(rad, angle_mode)
        if im == 0:
            rad = math.atan(re)
            return _angle_from_radians(rad, angle_mode)
        fn = cmath.asin if name == 'asin' else cmath.acos if name == 'acos' else cmath.atan
        r = fn(complex(re, im))
        if abs(r.imag) < 1e-14:
            return _angle_from_radians(r.real, angle_mode)
        return Approx(r.real, r.imag)
    if name == 'atan2':
        _require_args(name, args, 2, 2, tok)
        y = _real_number(args[0], 'atan2')
        x = _real_number(args[1], 'atan2')
        if x == 0 and y == 0:
            raise _err('atan2(0, 0) is undefined', 'domain_error', **at())
        return _angle_from_radians(math.atan2(y, x), angle_mode)
    if name == 'sinh':
        return unary_approx(cmath.sinh)
    if name == 'cosh':
        return unary_approx(cmath.cosh)
    if name == 'tanh':
        return unary_approx(cmath.tanh)
    if name == 'asinh':
        return unary_approx(cmath.asinh)
    if name == 'acosh':
        return unary_approx(cmath.acosh)
    if name == 'atanh':
        return unary_approx(cmath.atanh)
    if name == 're':
        _require_args(name, args, 1, 1, tok)
        a = _ensure_scalar(args[0])
        if isinstance(a, Fraction):
            return a
        if isinstance(a, QComplex):
            return a.re
        return Approx(a.re, 0.0)
    if name == 'im':
        _require_args(name, args, 1, 1, tok)
        a = _ensure_scalar(args[0])
        if isinstance(a, Fraction):
            return RAT_ZERO
        if isinstance(a, QComplex):
            return a.im
        return Approx(a.im, 0.0)
    if name == 'conj':
        _require_args(name, args, 1, 1, tok)
        return scalar_conj(args[0])
    if name == 'arg':
        _require_args(name, args, 1, 1, tok)
        re, im = _approx_pair(args[0])
        if re == 0 and im == 0:
            raise _err('arg(0) is undefined', 'domain_error', **at())
        return _angle_from_radians(math.atan2(im, re), angle_mode)
    if name in ('deg', 'rad'):
        _require_args(name, args, 1, 1, tok)
        x = _real_number(args[0], name)
        if x == 0:
            return RAT_ZERO
        return Approx(x * 180 / math.pi if name == 'deg' else x * math.pi / 180, 0.0)
    if name in ('min', 'max'):
        if len(args) == 0:
            raise _err(f'Function "{name}" expects at least 1 argument', 'arity_error', **at())
        best = _ensure_scalar(args[0])
        best_val = _real_number(best, name)
        for item in args[1:]:
            cur = _ensure_scalar(item)
            cur_val = _real_number(cur, name)
            if (cur_val < best_val) if name == 'min' else (cur_val > best_val):
                best, best_val = cur, cur_val
        return best
    if name in ('gcd', 'lcm'):
        if len(args) < 2:
            raise _err(f'Function "{name}" expects at least 2 arguments', 'arity_error', **at())
        ints = []
        for item in args:
            v = _ensure_scalar(item)
            if not isinstance(v, Fraction) or v.denominator != 1:
                raise _err(f'Function "{name}" requires integer arguments', 'domain_error', **at())
            ints.append(v.numerator)
        acc = abs(ints[0])
        for value in ints[1:]:
            if name == 'gcd':
                acc = math.gcd(acc, value)
            else:
                acc = 0 if acc == 0 or value == 0 else abs(acc // math.gcd(acc, value) * value)
        return Fraction(acc)
    if name == 'mod':
        _require_args(name, args, 2, 2, tok)
        a = _ensure_scalar(args[0])
        b = _ensure_scalar(args[1])
        if scalar_is_zero(b):
            raise _err('Division by zero in mod', 'division_by_zero', **at())
        if isinstance(a, Fraction) and isinstance(b, Fraction):
            return a - b * _floor_rational(a / b)
        x = _real_number(a, 'mod')
        y = _real_number(b, 'mod')
        return Approx(x - y * math.floor(x / y), 0.0)
    if name == 'factorial':
        _require_args(name, args, 1, 1, tok)
        return scalar_factorial(args[0])
    raise _err(f'Unknown function "{raw_name}"' + (f' at position {tok["pos"]}' if tok else ''), 'parse_error')


# ---------------------------------------------------------------------------
# Matrix text and array parsing
# ---------------------------------------------------------------------------

def _split_top_level(text: str, separators: Iterable[str]) -> List[str]:
    sep_set = set(separators)
    parts: List[str] = []
    depth_paren = depth_bracket = depth_brace = 0
    start = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '\\' and i + 1 < n:
            if text[i + 1] in '{}':
                i += 2
                continue
            i += 1
            continue
        if ch == '(':
            depth_paren += 1
        elif ch == ')':
            depth_paren = max(0, depth_paren - 1)
        elif ch == '[':
            depth_bracket += 1
        elif ch == ']':
            depth_bracket = max(0, depth_bracket - 1)
        elif ch == '{':
            depth_brace += 1
        elif ch == '}':
            depth_brace = max(0, depth_brace - 1)
        elif depth_paren == 0 and depth_bracket == 0 and depth_brace == 0 and ch in sep_set:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return parts


def _split_latex_rows(body: str) -> List[str]:
    rows: List[str] = []
    start = 0
    depth = 0
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch == '\\' and i + 1 < n and body[i + 1] == '\\':
            if depth == 0:
                rows.append(body[start:i])
                i += 2
                if i < n and body[i] == '*':
                    i += 1
                while i < n and body[i].isspace():
                    i += 1
                if i < n and body[i] == '[':
                    close = body.find(']', i)
                    if close >= 0:
                        i = close + 1
                start = i
                continue
            i += 2
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth = max(0, depth - 1)
        i += 1
    rows.append(body[start:])
    return rows


_OPEN_TO_CLOSE = {'[': ']', '(': ')', '<': '>', '⟨': '⟩', '{': '}'}


def _matching_fence_end(text: str, open_index: int = 0) -> int:
    if open_index >= len(text):
        return -1
    open_ch = text[open_index]
    close_ch = _OPEN_TO_CLOSE.get(open_ch)
    if close_ch is None:
        return -1
    depth = 0
    for i in range(open_index, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _strip_outer_fence(text: str) -> str:
    t = text.strip()
    if not t:
        return t
    if t[0] in _OPEN_TO_CLOSE:
        end = _matching_fence_end(t, 0)
        if end == len(t) - 1:
            return t[1:-1].strip()
    return t


def _is_wrapped_row(text: str) -> bool:
    t = text.strip()
    if not t or t[0] not in _OPEN_TO_CLOSE:
        return False
    return _matching_fence_end(t, 0) == len(t) - 1


def _split_by_top_level_whitespace(text: str) -> List[str]:
    parts: List[str] = []
    depth_paren = depth_bracket = depth_brace = 0
    start = -1
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '\\' and i + 1 < n:
            if start < 0:
                start = i
            i += 2
            continue
        if ch == '(':
            depth_paren += 1
        elif ch == ')':
            depth_paren = max(0, depth_paren - 1)
        elif ch == '[':
            depth_bracket += 1
        elif ch == ']':
            depth_bracket = max(0, depth_bracket - 1)
        elif ch == '{':
            depth_brace += 1
        elif ch == '}':
            depth_brace = max(0, depth_brace - 1)
        top = depth_paren == 0 and depth_bracket == 0 and depth_brace == 0
        if top and ch.isspace():
            if start >= 0:
                parts.append(text[start:i])
                start = -1
        elif start < 0:
            start = i
        i += 1
    if start >= 0:
        parts.append(text[start:])
    return parts


def _can_parse_scalar(piece: str, opts: Dict[str, Any]) -> bool:
    try:
        parse_scalar(piece, opts)
        return True
    except Exception:
        return False


def _parse_entry_cell(cell: Any, r_idx: int, c_idx: int, opts: Dict[str, Any]) -> Any:
    text = str(cell).strip()
    if not text:
        raise _err(f'Empty matrix entry at row {r_idx + 1}, column {c_idx + 1}', 'parse_error', row=r_idx + 1, column=c_idx + 1)
    try:
        return parse_scalar(text, opts)
    except MatrixError as e:
        raise _err(
            f'Could not parse matrix entry "{text}" at row {r_idx + 1}, column {c_idx + 1}: {e.message}',
            e.code or 'parse_error',
            position=getattr(e, 'position', None), row=r_idx + 1, column=c_idx + 1,
        ) from None


def _matrix_from_grid(grid: List[List[Any]], opts: Optional[Dict[str, Any]] = None) -> 'Matrix':
    opts = opts or {}
    if not grid:
        raise _err('Empty matrix', 'parse_error')
    cols = len(grid[0])
    if cols == 0:
        raise _err('Empty matrix row', 'parse_error')
    for idx, row in enumerate(grid):
        if len(row) != cols:
            raise _err(
                f'Matrix rows have inconsistent lengths: row {idx + 1} has {len(row)} entries, expected {cols}',
                'dimension_error',
            )
    return Matrix(grid, opts)


def _matrix_from_nested_array(input_rows: Sequence[Any], opts: Optional[Dict[str, Any]] = None) -> 'Matrix':
    opts = opts or {}
    if not isinstance(input_rows, (list, tuple)) or len(input_rows) == 0:
        raise _err('Empty matrix', 'parse_error')
    first = input_rows[0]
    is_nested = isinstance(first, (list, tuple)) or (isinstance(first, dict) and isinstance(first.get('cells'), list))
    if not is_nested:
        grid = [[to_scalar(v, opts) for v in input_rows]]
    else:
        grid = []
        for r_idx, row in enumerate(input_rows):
            if isinstance(row, (list, tuple)):
                cells = list(row)
            elif isinstance(row, dict) and isinstance(row.get('cells'), list):
                cells = row['cells']
            else:
                raise _err(f'Matrix row {r_idx + 1} is not an array', 'parse_error')
            grid.append([to_scalar(v, opts) for v in cells])
    return _matrix_from_grid(grid, opts)


_ENV_RE = re.compile(r'\\begin\{(pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix|smallmatrix|matrix|array)(\*?)\}')


def parse_matrix(inp: Any, opts: Optional[Dict[str, Any]] = None) -> 'Matrix':
    """Parse a matrix from nested arrays, a matrix-like mapping or text."""
    opts = opts or {}
    if isinstance(inp, Matrix):
        return Matrix(inp.to_array(raw=True), opts)
    if isinstance(inp, (list, tuple)):
        return _matrix_from_nested_array(inp, opts)
    if isinstance(inp, dict):
        if isinstance(inp.get('rows'), (list, tuple)):
            return parse_matrix(inp['rows'], opts)
        if isinstance(inp.get('matrix'), (list, tuple)):
            return parse_matrix(inp['matrix'], opts)
        if isinstance(inp.get('data'), (list, tuple)):
            return parse_matrix(inp['data'], opts)
        if inp.get('type') == 'matrix' and isinstance(inp.get('rows'), list):
            grid = []
            for row in inp['rows']:
                grid.append(row.get('cells', []) if isinstance(row, dict) else [])
            return _matrix_from_nested_array(grid, opts)
        raise _err('Could not parse matrix object: expected rows, matrix or data array', 'parse_error')
    raw = str(inp if inp is not None else '')
    s = _strip_math_delimiters(raw)
    if not s:
        raise _err('Empty matrix input', 'parse_error')

    env_match = _ENV_RE.search(s)
    if env_match:
        env_name = env_match.group(1) + env_match.group(2)
        start = env_match.end()
        if env_match.group(1) == 'array':
            while start < len(s) and s[start].isspace():
                start += 1
            if start < len(s) and s[start] == '{':
                depth = 0
                while start < len(s):
                    if s[start] == '{':
                        depth += 1
                    elif s[start] == '}':
                        depth -= 1
                        if depth == 0:
                            start += 1
                            break
                    start += 1
        end_token = f'\\end{{{env_name}}}'
        end = s.find(end_token, start)
        if end < 0:
            raise _err(f'Missing \\end{{{env_name}}} in matrix', 'parse_error')
        body = s[start:end]
        body = re.sub(r'\\(?:hline|hdashline)\b', ' ', body)
        body = re.sub(r'\\cline\{[^{}]*\}', ' ', body)
        row_texts = [r.strip() for r in _split_latex_rows(body) if r.strip()]
        if not row_texts:
            raise _err('Empty matrix', 'parse_error')
        grid = []
        for r_idx, row_text in enumerate(row_texts):
            cells = [c.strip() for c in _split_top_level(row_text, ['&'])]
            grid.append([_parse_entry_cell(cell, r_idx, c_idx, opts) for c_idx, cell in enumerate(cells)])
        return _matrix_from_grid(grid, opts)

    t = s.strip()
    t = _strip_outer_fence(t)
    latex_row_split = [x.strip() for x in _split_latex_rows(t) if x.strip()] if '\\' in t else None
    row_split = _split_top_level(t, [';', '\n'])
    if latex_row_split and len(latex_row_split) > 1:
        row_texts = latex_row_split
    elif len(row_split) > 1:
        row_texts = [x.strip() for x in row_split if x.strip()]
    else:
        top_comma = _split_top_level(t, [','])
        if len(top_comma) > 1 and all(_is_wrapped_row(item) for item in top_comma):
            row_texts = [x.strip() for x in top_comma]
        else:
            row_texts = [t]
    if not row_texts:
        raise _err('Empty matrix input', 'parse_error')
    grid = []
    for r_idx, row_text_raw in enumerate(row_texts):
        row_text = row_text_raw.strip()
        if _is_wrapped_row(row_text):
            row_text = _strip_outer_fence(row_text)
        amp = _split_top_level(row_text, ['&'])
        if len(amp) > 1:
            cell_texts = amp
        else:
            commas = _split_top_level(row_text, [','])
            if len(commas) > 1:
                cell_texts = commas
            else:
                ws = _split_by_top_level_whitespace(row_text)
                if len(ws) > 1 and all(_can_parse_scalar(piece, opts) for piece in ws):
                    cell_texts = ws
                else:
                    cell_texts = [row_text]
        cells = [c.strip() for c in cell_texts]
        grid.append([_parse_entry_cell(cell, r_idx, c_idx, opts) for c_idx, cell in enumerate(cells)])
    return _matrix_from_grid(grid, opts)


def parse_vector(inp: Any, opts: Optional[Dict[str, Any]] = None) -> List[Any]:
    """Parse a vector (1-D list of scalars) from text, arrays or a Matrix."""
    opts = opts or {}
    if isinstance(inp, Matrix):
        return matrix_to_vector(inp)
    if isinstance(inp, (list, tuple)):
        if len(inp) == 0:
            raise _err('Empty vector', 'parse_error')
        first = inp[0]
        if isinstance(first, (list, tuple)) or (isinstance(first, dict) and isinstance(first.get('cells'), list)):
            return matrix_to_vector(parse_matrix(inp, opts))
        return [to_scalar(v, opts) for v in inp]
    raw = str(inp if inp is not None else '').strip()
    if not raw:
        raise _err('Empty vector', 'parse_error')
    s = _strip_math_delimiters(raw)
    if '\\begin{' in s:
        return matrix_to_vector(parse_matrix(s, opts))
    t = latex_to_plain(s) if re.search(r'[\\{}]', s) else s
    if t and t[0] in _OPEN_TO_CLOSE:
        end = _matching_fence_end(t, 0)
        if end == len(t) - 1:
            t = t[1:-1].strip()
    parts = _split_top_level(t, [',', ';', '\n'])
    if len(parts) == 1:
        ws = _split_by_top_level_whitespace(t)
        if len(ws) > 1 and all(_can_parse_scalar(piece, opts) for piece in ws):
            parts = ws
    parts = [p.strip() for p in parts]
    if any(p == '' for p in parts):
        raise _err('Empty vector component', 'parse_error')
    out = []
    for idx, p in enumerate(parts):
        try:
            out.append(parse_scalar(p, opts))
        except MatrixError as e:
            raise _err(
                f'Could not parse vector component {idx + 1} "{p}": {e.message}',
                e.code or 'parse_error', position=getattr(e, 'position', None), index=idx + 1,
            ) from None
    return out


def matrix_to_vector(m: Any) -> List[Any]:
    A = m if isinstance(m, Matrix) else parse_matrix(m)
    if A.rows == 1:
        return list(A.data[0])
    if A.cols == 1:
        return [row[0] for row in A.data]
    raise _err(f'Expected a vector (1×n or n×1 matrix), got {A.rows}×{A.cols}', 'not_vector')


def vector_to_matrix(v: Any, column: bool = True) -> 'Matrix':
    values = list(v) if isinstance(v, (list, tuple)) else parse_vector(v)
    values = [to_scalar(x) for x in values]
    rows = [[x] for x in values] if column else [values]
    return Matrix(rows)


# ---------------------------------------------------------------------------
# Matrix value
# ---------------------------------------------------------------------------

class Matrix:
    """Rectangular matrix of exact or approximate scalar values."""

    def __init__(self, rows: Any, opts: Optional[Dict[str, Any]] = None) -> None:
        opts = opts or {}
        if isinstance(rows, Matrix):
            self.data = [list(row) for row in rows.data]
            return
        if not isinstance(rows, (list, tuple)):
            parsed = parse_matrix(rows, opts)
            self.data = [list(row) for row in parsed.data]
            return
        if len(rows) == 0:
            raise _err('Empty matrix', 'parse_error')
        grid: List[List[Any]] = []
        for r_idx, row in enumerate(rows):
            if not isinstance(row, (list, tuple)):
                raise _err(f'Matrix row {r_idx + 1} is not an array', 'parse_error')
            grid.append([to_scalar(v, opts) for v in row])
        if any(len(row) == 0 for row in grid):
            raise _err('Empty matrix row', 'parse_error')
        cols = len(grid[0])
        if any(len(row) != cols for row in grid):
            raise _err('Matrix rows have inconsistent lengths', 'dimension_error')
        self.data = grid

    @classmethod
    def from_rows(cls, rows: Any, opts: Optional[Dict[str, Any]] = None) -> 'Matrix':
        return rows.clone() if isinstance(rows, Matrix) else Matrix(rows, opts)

    @classmethod
    def parse(cls, text: Any, opts: Optional[Dict[str, Any]] = None) -> 'Matrix':
        return parse_matrix(text, opts)

    @classmethod
    def identity(cls, n: int) -> 'Matrix':
        return identity(n)

    @classmethod
    def zeros(cls, rows: int, cols: Optional[int] = None) -> 'Matrix':
        return zeros(rows, rows if cols is None else cols)

    @classmethod
    def ones(cls, rows: int, cols: Optional[int] = None) -> 'Matrix':
        return ones(rows, rows if cols is None else cols)

    @classmethod
    def diag(cls, values: Any) -> 'Matrix':
        return diagonal(values)

    @property
    def rows(self) -> int:
        return len(self.data)

    @property
    def cols(self) -> int:
        return len(self.data[0])

    @property
    def shape(self) -> Tuple[int, int]:
        return self.rows, self.cols

    def get(self, i: int, j: int) -> Any:
        if i < 0 or j < 0 or i >= self.rows or j >= self.cols:
            raise _err(f'Matrix index ({i}, {j}) out of range for {self.rows}×{self.cols} matrix', 'index_error')
        return self.data[i][j]

    def set(self, i: int, j: int, value: Any) -> 'Matrix':
        if i < 0 or j < 0 or i >= self.rows or j >= self.cols:
            raise _err(f'Matrix index ({i}, {j}) out of range for {self.rows}×{self.cols} matrix', 'index_error')
        self.data[i][j] = to_scalar(value)
        return self

    def __getitem__(self, key: Tuple[int, int]) -> Any:
        return self.get(key[0], key[1])

    def __setitem__(self, key: Tuple[int, int], value: Any) -> None:
        self.set(key[0], key[1], value)

    def clone(self) -> 'Matrix':
        copy = object.__new__(Matrix)
        copy.data = [list(row) for row in self.data]
        return copy

    def to_array(self, raw: bool = False, format: str = 'exact', digits: int = 12, number_format: str = 'normal') -> List[List[Any]]:
        if raw:
            return [list(row) for row in self.data]
        return [[format_scalar(v, format, digits, number_format) for v in row] for row in self.data]

    def entries(self) -> List[List[Any]]:
        return [list(row) for row in self.data]

    def tolist(self) -> List[List[Any]]:
        return [list(row) for row in self.data]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Matrix):
            return False
        return self.equals(other)

    def to_latex(self, env: Optional[str] = None, fence: Optional[str] = None, digits: int = 12, number_format: str = 'normal') -> str:
        env_by_fence = {'paren': 'pmatrix', 'bracket': 'bmatrix', 'brace': 'Bmatrix', 'bar': 'vmatrix', 'norm': 'Vmatrix', 'none': 'matrix'}
        env_name = env or env_by_fence.get(fence or 'paren') or 'pmatrix'
        rows = ' \\\\ '.join(' & '.join(scalar_to_latex(v, digits, number_format) for v in row) for row in self.data)
        return f'\\begin{{{env_name}}} {rows} \\end{{{env_name}}}'

    def __str__(self) -> str:
        return '[' + ', '.join('[' + ', '.join(format_scalar(v) for v in row) + ']' for row in self.data) + ']'

    def __repr__(self) -> str:
        return f'Matrix({self.to_array()})'

    def to_json(self) -> List[List[str]]:
        return self.to_array()

    def equals(self, other: Any, tolerance: float = 1e-9) -> bool:
        try:
            B = other if isinstance(other, Matrix) else parse_matrix(other)
        except Exception:
            return False
        if self.rows != B.rows or self.cols != B.cols:
            return False
        exact_both = _all_exact(self) and _all_exact(B)
        for i in range(self.rows):
            for j in range(self.cols):
                a, b = self.data[i][j], B.data[i][j]
                if exact_both:
                    if not scalar_equals_exact(a, b):
                        return False
                elif not scalar_approx_equals(a, b, tolerance):
                    return False
        return True

    def equals_exact(self, other: Any) -> bool:
        try:
            B = other if isinstance(other, Matrix) else parse_matrix(other)
        except Exception:
            return False
        if self.rows != B.rows or self.cols != B.cols:
            return False
        return all(scalar_equals_exact(self.data[i][j], B.data[i][j]) for i in range(self.rows) for j in range(self.cols))

    def is_square(self) -> bool:
        return self.rows == self.cols

    def is_vector(self) -> bool:
        return self.rows == 1 or self.cols == 1

    def is_zero(self, tolerance: float = 0.0) -> bool:
        tol = tolerance * max(1.0, _max_abs_magnitude(self))
        for row in self.data:
            for v in row:
                if is_exact_scalar(v):
                    if not scalar_is_zero(v):
                        return False
                elif scalar_magnitude(v) > tol:
                    return False
        return True

    def is_identity(self, tolerance: float = 1e-9) -> bool:
        if not self.is_square():
            return False
        tol = tolerance * max(1.0, _max_abs_magnitude(self))
        for i in range(self.rows):
            for j in range(self.cols):
                v = self.data[i][j]
                target = 1 if i == j else 0
                if is_exact_scalar(v):
                    if not scalar_equals_exact(v, Fraction(target)):
                        return False
                else:
                    re, im = _approx_pair(v)
                    if math.hypot(re - target, im) > tol:
                        return False
        return True

    def is_symmetric(self, tolerance: float = 1e-9) -> bool:
        if not self.is_square():
            return False
        for i in range(self.rows):
            for j in range(i + 1, self.cols):
                a, b = self.data[i][j], self.data[j][i]
                if is_exact_scalar(a) and is_exact_scalar(b):
                    if not scalar_equals_exact(a, b):
                        return False
                elif not scalar_approx_equals(a, b, tolerance):
                    return False
        return True

    def add(self, other: Any) -> 'Matrix':
        return add(self, other)

    def subtract(self, other: Any) -> 'Matrix':
        return subtract(self, other)

    def sub(self, other: Any) -> 'Matrix':
        return subtract(self, other)

    def multiply(self, other: Any) -> 'Matrix':
        return multiply(self, other)

    def mul(self, other: Any) -> 'Matrix':
        return multiply(self, other)

    def scale(self, k: Any) -> 'Matrix':
        return scale(self, k)

    def transpose(self) -> 'Matrix':
        return transpose(self)

    def determinant(self) -> Any:
        return determinant(self)

    def det(self) -> Any:
        return determinant(self)

    def inverse(self) -> 'Matrix':
        return inverse(self)

    def inv(self) -> 'Matrix':
        return inverse(self)

    def rank(self, opts: Optional[Dict[str, Any]] = None) -> int:
        return rank(self, opts)

    def rref(self, opts: Optional[Dict[str, Any]] = None) -> 'Matrix':
        return rref(self, opts)

    def trace(self) -> Any:
        return trace(self)

    def adjugate(self) -> 'Matrix':
        return adjugate(self)

    def power(self, n: Any) -> 'Matrix':
        return power(self, n)


def _all_exact(A: Matrix) -> bool:
    return all(is_exact_scalar(v) for row in A.data for v in row)


def _max_abs_magnitude(A: Matrix) -> float:
    m = 0.0
    for row in A.data:
        for v in row:
            re, im = _approx_pair(v)
            m = max(m, math.hypot(re, im))
    return m


def _approx_complex_matrix(A: Matrix) -> List[List[complex]]:
    return [[complex(*_approx_pair(v)) for v in row] for row in A.data]


def _clean_complex_pair(re: float, im: float, tol: float = 0.0) -> Tuple[float, float]:
    if re == 0:
        re = 0.0
    if im == 0:
        im = 0.0
    if tol > 0:
        if abs(re) <= tol:
            re = 0.0
        if abs(im) <= tol:
            im = 0.0
    return re, im


# ---------------------------------------------------------------------------
# Basic matrix operations
# ---------------------------------------------------------------------------

def identity(n: int) -> Matrix:
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise _err('Identity matrix size must be a non-negative integer', 'invalid_argument')
    return Matrix([[Fraction(1 if i == j else 0) for j in range(n)] for i in range(n)])


def zeros(rows: int, cols: Optional[int] = None) -> Matrix:
    cols = rows if cols is None else cols
    if not isinstance(rows, int) or not isinstance(cols, int) or rows < 0 or cols < 0:
        raise _err('Matrix dimensions must be non-negative integers', 'invalid_argument')
    if rows == 0 or cols == 0:
        raise _err('Matrix dimensions must be positive', 'invalid_argument')
    return Matrix([[RAT_ZERO for _ in range(cols)] for _ in range(rows)])


def ones(rows: int, cols: Optional[int] = None) -> Matrix:
    cols = rows if cols is None else cols
    if not isinstance(rows, int) or not isinstance(cols, int) or rows < 1 or cols < 1:
        raise _err('Matrix dimensions must be positive integers', 'invalid_argument')
    return Matrix([[RAT_ONE for _ in range(cols)] for _ in range(rows)])


def diagonal(values: Any) -> Matrix:
    vals = list(values) if isinstance(values, (list, tuple)) else parse_vector(values)
    vals = [to_scalar(v) for v in vals]
    n = len(vals)
    if n == 0:
        raise _err('Empty diagonal', 'invalid_argument')
    return Matrix([[vals[i] if i == j else RAT_ZERO for j in range(n)] for i in range(n)])


diag = diagonal


def _as_matrix(value: Any, name: str = 'matrix') -> Matrix:
    if isinstance(value, Matrix):
        return value
    try:
        return parse_matrix(value)
    except MatrixError as e:
        raise _err(f'Could not parse {name}: {e.message}', e.code or 'parse_error', position=getattr(e, 'position', None)) from None


def add(a: Any, b: Any) -> Matrix:
    A = _as_matrix(a, 'first matrix')
    B = _as_matrix(b, 'second matrix')
    if A.rows != B.rows or A.cols != B.cols:
        raise _err(f'Incompatible dimensions for addition: {A.rows}×{A.cols} and {B.rows}×{B.cols}', 'dimension_error')
    return Matrix([[scalar_add(A.data[i][j], B.data[i][j]) for j in range(A.cols)] for i in range(A.rows)])


def subtract(a: Any, b: Any) -> Matrix:
    A = _as_matrix(a, 'first matrix')
    B = _as_matrix(b, 'second matrix')
    if A.rows != B.rows or A.cols != B.cols:
        raise _err(f'Incompatible dimensions for subtraction: {A.rows}×{A.cols} and {B.rows}×{B.cols}', 'dimension_error')
    return Matrix([[scalar_sub(A.data[i][j], B.data[i][j]) for j in range(A.cols)] for i in range(A.rows)])


sub = subtract


def negate(a: Any) -> Matrix:
    A = _as_matrix(a)
    return Matrix([[scalar_neg(v) for v in row] for row in A.data])


def multiply(a: Any, b: Any) -> Matrix:
    A = _as_matrix(a, 'first matrix')
    B = _as_matrix(b, 'second matrix')
    if A.cols != B.rows:
        raise _err(f'Incompatible dimensions for multiplication: {A.rows}×{A.cols} and {B.rows}×{B.cols}', 'dimension_error')
    out = []
    for i in range(A.rows):
        row = []
        for j in range(B.cols):
            acc = scalar_sub(A.data[i][0], A.data[i][0])
            for k in range(A.cols):
                acc = scalar_add(acc, scalar_mul(A.data[i][k], B.data[k][j]))
            row.append(acc)
        out.append(row)
    return Matrix(out)


mul = multiply


def scale(a: Any, k: Any) -> Matrix:
    A = _as_matrix(a)
    s = _ensure_scalar(k)
    return Matrix([[scalar_mul(v, s) for v in row] for row in A.data])


def transpose(a: Any) -> Matrix:
    A = _as_matrix(a)
    return Matrix([[A.data[j][i] for j in range(A.rows)] for i in range(A.cols)])


def augment(a: Any, b: Any) -> Matrix:
    A = _as_matrix(a, 'first matrix')
    B = _as_matrix(b, 'second matrix')
    if A.rows != B.rows:
        raise _err(f'Incompatible dimensions for augmentation: {A.rows}×{A.cols} and {B.rows}×{B.cols}', 'dimension_error')
    return Matrix([A.data[i] + B.data[i] for i in range(A.rows)])


def trace(a: Any) -> Any:
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Trace requires a square matrix', 'not_square')
    acc = scalar_sub(A.data[0][0], A.data[0][0])
    for i in range(A.rows):
        acc = scalar_add(acc, A.data[i][i])
    return acc


def determinant(a: Any) -> Any:
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err(f'Determinant requires a square matrix, got {A.rows}×{A.cols}', 'not_square')
    n = A.rows
    if n == 1:
        return A.data[0][0]
    if n == 2:
        return scalar_sub(scalar_mul(A.data[0][0], A.data[1][1]), scalar_mul(A.data[0][1], A.data[1][0]))
    if _all_exact(A):
        return _determinant_exact_bareiss(A)
    return _determinant_approx_lu(A)


det = determinant


def _determinant_exact_bareiss(A: Matrix) -> Any:
    n = A.rows
    M = A.clone()
    sign = RAT_ONE
    prev = RAT_ONE
    for k in range(n - 1):
        pivot_row = -1
        for r in range(k, n):
            if not scalar_is_zero(M.data[r][k]):
                pivot_row = r
                break
        if pivot_row == -1:
            return scalar_sub(M.data[0][0], M.data[0][0])
        if pivot_row != k:
            M.data[k], M.data[pivot_row] = M.data[pivot_row], M.data[k]
            sign = scalar_neg(sign)
        pivot = M.data[k][k]
        for i in range(k + 1, n):
            for j in range(k + 1, n):
                num = scalar_sub(scalar_mul(M.data[i][j], pivot), scalar_mul(M.data[i][k], M.data[k][j]))
                M.data[i][j] = scalar_div(num, prev)
            M.data[i][k] = scalar_sub(pivot, pivot)
        prev = pivot
    return scalar_mul(sign, M.data[n - 1][n - 1])


def _determinant_approx_lu(A: Matrix, tolerance: float = 1e-12) -> Approx:
    n = A.rows
    M = _approx_complex_matrix(A)
    tol = tolerance * max(1.0, _max_abs_magnitude(A))
    det = complex(1, 0)
    sign = 1
    for k in range(n):
        pivot_row = k
        best = abs(M[k][k])
        for r in range(k + 1, n):
            v = abs(M[r][k])
            if v > best:
                best = v
                pivot_row = r
        if best <= tol:
            return Approx(0.0, 0.0)
        if pivot_row != k:
            M[k], M[pivot_row] = M[pivot_row], M[k]
            sign = -sign
        pivot = M[k][k]
        det *= pivot
        for i in range(k + 1, n):
            factor = M[i][k] / pivot
            for j in range(k + 1, n):
                M[i][j] -= factor * M[k][j]
            M[i][k] = 0j
    re, im = _clean_complex_pair(sign * det.real, sign * det.imag, 0.0)
    return Approx(re, im)


def inverse(a: Any) -> Matrix:
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Inverse requires a square matrix', 'not_square')
    n = A.rows
    if n == 1:
        v = A.data[0][0]
        if scalar_is_zero(v):
            raise _err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix')
        return Matrix([[scalar_div(RAT_ONE, v)]])
    exact = _all_exact(A)
    tol = 1e-12 * max(1.0, _max_abs_magnitude(A))
    if exact:
        aug = [list(A.data[i]) + [Fraction(1 if i == j else 0) for j in range(n)] for i in range(n)]
        for col in range(n):
            pivot_row = -1
            for r in range(col, n):
                if not scalar_is_zero(aug[r][col]):
                    pivot_row = r
                    break
            if pivot_row == -1:
                raise _err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix')
            if pivot_row != col:
                aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
            pivot = aug[col][col]
            if not scalar_is_one(pivot):
                inv_pivot = scalar_div(RAT_ONE, pivot)
                for j in range(2 * n):
                    aug[col][j] = scalar_mul(aug[col][j], inv_pivot)
            for r in range(n):
                if r == col:
                    continue
                factor = aug[r][col]
                if scalar_is_zero(factor):
                    continue
                for j in range(2 * n):
                    aug[r][j] = scalar_sub(aug[r][j], scalar_mul(factor, aug[col][j]))
        return Matrix([row[n:] for row in aug])
    M = _approx_complex_matrix(A)
    aug_c = [M[i] + [complex(1 if i == j else 0) for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot_row = col
        best = abs(aug_c[col][col])
        for r in range(col + 1, n):
            v = abs(aug_c[r][col])
            if v > best:
                best = v
                pivot_row = r
        if best <= tol:
            raise _err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix')
        if pivot_row != col:
            aug_c[col], aug_c[pivot_row] = aug_c[pivot_row], aug_c[col]
        pivot = aug_c[col][col]
        inv_pivot = 1 / pivot
        for j in range(2 * n):
            aug_c[col][j] *= inv_pivot
        for r in range(n):
            if r == col:
                continue
            factor = aug_c[r][col]
            if abs(factor) <= tol:
                aug_c[r][col] = 0j
                continue
            for j in range(2 * n):
                aug_c[r][j] -= factor * aug_c[col][j]
    result = []
    for row in aug_c:
        out_row = []
        for c in row[n:]:
            re, im = _clean_complex_pair(c.real, c.imag, tol)
            out_row.append(Approx(re, im))
        result.append(out_row)
    return Matrix(result)


inv = inverse


def _scalar_step_text(v: Any) -> str:
    if isinstance(v, (Fraction, QComplex)):
        return str(v)
    return format_scalar(v, digits=6)


def _clean_approx_cells(M: Matrix, tol: float) -> None:
    for i in range(M.rows):
        for j in range(M.cols):
            v = M.data[i][j]
            if isinstance(v, Approx):
                re, im = _clean_complex_pair(v.re, v.im, tol)
                if re != v.re or im != v.im:
                    M.data[i][j] = Approx(re, im)


def rref_with_steps(a: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Reduced row-echelon form with row-operation trace (pivots are 1-based)."""
    opts = opts or {}
    A = _as_matrix(a)
    exact = _all_exact(A)
    rows, cols = A.rows, A.cols
    tol = 0.0 if exact else opts.get('tolerance', 1e-10) * max(1.0, _max_abs_magnitude(A))
    M = A.clone()
    steps: List[Dict[str, Any]] = []
    pivots: List[int] = []
    row = 0

    def is_zero_at(r: int, c: int) -> bool:
        v = M.data[r][c]
        if isinstance(v, Approx):
            return math.hypot(v.re, v.im) <= tol
        return scalar_is_zero(v)

    def is_one_at(r: int, c: int) -> bool:
        v = M.data[r][c]
        if isinstance(v, Approx):
            return math.hypot(v.re - 1, v.im) <= tol
        return scalar_is_one(v)

    def pivot_magnitude(r: int, c: int) -> float:
        v = M.data[r][c]
        if isinstance(v, Approx):
            return math.hypot(v.re, v.im)
        return scalar_magnitude(v)

    for col in range(cols):
        if row >= rows:
            break
        pivot_row = -1
        if exact:
            for r in range(row, rows):
                if not scalar_is_zero(M.data[r][col]):
                    pivot_row = r
                    break
        else:
            best = tol
            for r in range(row, rows):
                m = pivot_magnitude(r, col)
                if m > best:
                    best = m
                    pivot_row = r
        if pivot_row == -1:
            continue
        if pivot_row != row:
            M.data[row], M.data[pivot_row] = M.data[pivot_row], M.data[row]
            steps.append({'rule': 'Row swap', 'detail': f'Swap R{row + 1} and R{pivot_row + 1}', 'matrix': M.to_latex()})
        pivot = M.data[row][col]
        if not is_one_at(row, col):
            inv_pivot = scalar_div(RAT_ONE, pivot)
            for j in range(cols):
                M.data[row][j] = scalar_mul(M.data[row][j], inv_pivot)
            if not exact:
                _clean_approx_cells(M, tol)
            steps.append({'rule': 'Scale pivot row', 'detail': f'R{row + 1} ← R{row + 1} / ({_scalar_step_text(pivot)})', 'matrix': M.to_latex()})
        for r in range(rows):
            if r == row:
                continue
            if is_zero_at(r, col):
                if not exact:
                    M.data[r][col] = Approx(0, 0)
                continue
            factor = M.data[r][col]
            for j in range(cols):
                M.data[r][j] = scalar_sub(M.data[r][j], scalar_mul(factor, M.data[row][j]))
            if not exact:
                M.data[r][col] = Approx(0, 0)
                _clean_approx_cells(M, tol)
            else:
                M.data[r][col] = scalar_sub(pivot, pivot) if isinstance(pivot, QComplex) else Fraction(0)
            steps.append({'rule': 'Eliminate column', 'detail': f'R{r + 1} ← R{r + 1} − ({_scalar_step_text(factor)})·R{row + 1}', 'matrix': M.to_latex()})
        pivots.append(col + 1)
        row += 1
    if not exact:
        _clean_approx_cells(M, tol)
    return {'matrix': M, 'pivots': pivots, 'steps': steps}


def rref(a: Any, opts: Optional[Dict[str, Any]] = None) -> Matrix:
    return rref_with_steps(a, opts)['matrix']


def rank(a: Any, opts: Optional[Dict[str, Any]] = None) -> int:
    return len(rref_with_steps(a, opts)['pivots'])


def adjugate(a: Any) -> Matrix:
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Adjugate requires a square matrix', 'not_square')
    n = A.rows
    if n == 1:
        return Matrix([[Fraction(1)]])
    if n == 2:
        return Matrix([[A.data[1][1], scalar_neg(A.data[0][1])], [scalar_neg(A.data[1][0]), A.data[0][0]]])
    out: List[List[Any]] = [[None] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            minor_rows = []
            for r in range(n):
                if r == i:
                    continue
                minor_rows.append([A.data[r][c] for c in range(n) if c != j])
            minor = Matrix(minor_rows)
            cofactor = determinant(minor)
            signed = cofactor if (i + j) % 2 == 0 else scalar_neg(cofactor)
            out[j][i] = signed
    return Matrix(out)


adj = adjugate


def cofactor_matrix(a: Any) -> Matrix:
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Cofactor matrix requires a square matrix', 'not_square')
    n = A.rows
    out: List[List[Any]] = [[None] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            minor_rows = []
            for r in range(n):
                if r == i:
                    continue
                minor_rows.append([A.data[r][c] for c in range(n) if c != j])
            minor = Matrix(minor_rows)
            cof = determinant(minor)
            out[i][j] = cof if (i + j) % 2 == 0 else scalar_neg(cof)
    return Matrix(out)


def power(a: Any, exponent: Any) -> Matrix:
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Matrix power requires a square matrix', 'not_square')
    if isinstance(exponent, bool):
        raise _err('Matrix exponent must be an integer', 'invalid_argument')
    if isinstance(exponent, int):
        e = exponent
    elif isinstance(exponent, Fraction) and exponent.denominator == 1:
        e = exponent.numerator
    elif isinstance(exponent, QComplex) and exponent.im == 0 and exponent.re.denominator == 1:
        e = exponent.re.numerator
    elif isinstance(exponent, Approx) and exponent.im == 0 and float(exponent.re).is_integer():
        e = int(exponent.re)
    elif isinstance(exponent, str):
        s = _ensure_scalar(exponent)
        return power(A, s)
    else:
        raise _err('Matrix exponent must be an integer', 'invalid_argument')
    if abs(e) > 1000:
        raise _err('Matrix exponent is too large (limit 1000)', 'invalid_argument')
    if e == 0:
        return identity(A.rows)
    base = A
    k = e
    if k < 0:
        base = inverse(A)
        k = -k
    result = identity(A.rows)
    while k > 0:
        if k & 1:
            result = multiply(result, base)
        k >>= 1
        if k:
            base = multiply(base, base)
    return result


# ---------------------------------------------------------------------------
# Linear systems and nullspace
# ---------------------------------------------------------------------------

def _nullspace_from_rref(R: Matrix, pivots: List[int], cols: int, exact: bool) -> Tuple[List[Matrix], List[int]]:
    pivot_set = set(pivots)
    free_cols = [c for c in range(1, cols + 1) if c not in pivot_set]
    zero = RAT_ZERO if exact else Approx(0.0, 0.0)
    one = RAT_ONE if exact else Approx(1.0, 0.0)
    vectors: List[Matrix] = []
    for f in free_cols:
        v = [zero for _ in range(cols)]
        v[f - 1] = one
        for pr, pc in enumerate(pivots):
            v[pc - 1] = scalar_neg(R.data[pr][f - 1])
        vectors.append(Matrix([[x] for x in v]))
    return vectors, free_cols


def nullspace(a: Any, opts: Optional[Dict[str, Any]] = None) -> List[Matrix]:
    A = _as_matrix(a)
    exact = _all_exact(A)
    out = rref_with_steps(A, opts)
    vectors, _ = _nullspace_from_rref(out['matrix'], out['pivots'], A.cols, exact)
    return vectors


def _format_linear_combination(constant: Any, terms: Sequence[Dict[str, Any]], latex: bool = False) -> str:
    parts: List[str] = []

    def fmt(v: Any) -> str:
        return scalar_to_latex(v) if latex else format_scalar(v)

    def add_signed(v: Any, name: str) -> None:
        if scalar_is_zero(v):
            return
        negative = scalar_is_real(v) and scalar_sign(v) < 0
        mag = scalar_neg(v) if negative else v
        mag_text = fmt(mag)
        is_one = scalar_is_one(mag)
        if name == '':
            piece = mag_text
        elif is_one:
            piece = name
        else:
            needs_parens = ('/' in mag_text) or ('+' in mag_text) or (' - ' in mag_text) or ('e' in mag_text)
            piece = (f'({mag_text})' if needs_parens and not latex else mag_text) + name
        if not parts:
            parts.append(('-' if negative else '') + piece)
        else:
            parts.append((' - ' if negative else ' + ') + piece)

    add_signed(constant, '')
    for term in terms:
        add_signed(term['coef'], term['name'])
    return ''.join(parts) if parts else '0'


def solve_linear(a: Any, b: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Solve A x = b for unique, underdetermined and inconsistent systems."""
    opts = opts or {}
    A = _as_matrix(a, 'matrix A')
    if b is None:
        raise _err("Solving Ax=b requires 'b' (a column vector or matrix)", 'missing_argument')
    if isinstance(b, Matrix):
        B = b
    elif isinstance(b, (list, tuple)):
        if len(b) > 0 and not isinstance(b[0], (list, tuple)) and len(b) == A.rows:
            B = Matrix([[to_scalar(v)] for v in b])
        else:
            B = parse_matrix(b)
    else:
        B = parse_matrix(b)
    if B.rows == 1 and B.cols == A.rows and A.rows != 1:
        B = transpose(B)
    if A.rows != B.rows:
        raise _err(f'Incompatible dimensions: A is {A.rows}×{A.cols}, b has {B.rows} rows', 'dimension_error')
    m = A.cols
    nrhs = B.cols
    aug = augment(A, B)
    exact = _all_exact(aug)
    out = rref_with_steps(aug, opts)
    R, pivots = out['matrix'], out['pivots']
    tol = 0.0 if exact else opts.get('tolerance', 1e-10) * max(1.0, _max_abs_magnitude(aug))
    pivots_a = [c for c in pivots if c <= m]
    pivots_rhs = [c for c in pivots if c > m]
    zero = RAT_ZERO if exact else Approx(0.0, 0.0)
    rank_a = len(pivots_a)
    if pivots_rhs:
        return {
            'status': 'inconsistent', 'consistent': False, 'solution': None, 'particular': None, 'nullspace': [],
            'rank': rank_a, 'augmentedRank': len(pivots), 'pivots': pivots_a, 'freeColumns': [],
            'parametric': None,
            'steps': [{
                'rule': 'Gaussian elimination',
                'detail': 'The augmented matrix contains a contradiction 0 = c with c ≠ 0, so the system has no solution.',
                'latex': '',
            }],
        }
    free_cols = [c for c in range(1, m + 1) if c not in pivots_a]
    particular_data = [[zero for _ in range(nrhs)] for _ in range(m)]
    for pr, pc in enumerate(pivots_a):
        for rhs in range(nrhs):
            particular_data[pc - 1][rhs] = R.data[pr][m + rhs]
    particular = Matrix(particular_data)
    basis, _ = _nullspace_from_rref(R, pivots_a, m, exact)
    if not free_cols:
        return {
            'status': 'unique', 'consistent': True, 'solution': particular, 'particular': particular, 'nullspace': [],
            'rank': rank_a, 'augmentedRank': len(pivots), 'pivots': pivots_a, 'freeColumns': [], 'parametric': None,
            'steps': [{
                'rule': 'Gaussian elimination',
                'detail': 'Row-reduce the augmented matrix [A | b]; solution is the last column.',
                'latex': particular.to_latex(),
            }],
        }
    names = ['x', 'y', 'z', 'w'][:m] if m <= 4 else [f'x_{i + 1}' for i in range(m)]
    param_names = [f't_{i + 1}' for i in range(len(free_cols))]
    text_lines: List[str] = []
    latex_lines: List[str] = []
    if nrhs == 1:
        for i in range(m):
            terms = [{'coef': vec.data[i][0], 'name': param_names[basis_index]} for basis_index, vec in enumerate(basis)]
            const_val = particular.data[i][0]
            text_lines.append(f'{names[i]} = {_format_linear_combination(const_val, terms, latex=False)}')
            latex_lines.append(f'{names[i]} = {_format_linear_combination(const_val, terms, latex=True)}')
    parametric = {
        'variables': names,
        'parameters': param_names,
        'freeColumns': free_cols,
        'particular': particular.to_array(),
        'basis': [v.to_array() for v in basis],
        'text': ', '.join(text_lines),
        'latex': ', \\quad '.join(latex_lines),
    }
    return {
        'status': 'infinite', 'consistent': True, 'solution': particular, 'particular': particular, 'nullspace': basis,
        'rank': rank_a, 'augmentedRank': len(pivots), 'pivots': pivots_a, 'freeColumns': free_cols, 'parametric': parametric,
        'steps': [{
            'rule': 'Gaussian elimination',
            'detail': 'Row-reduce the augmented matrix [A | b]; express pivot variables in terms of the free variables.',
            'latex': parametric['latex'],
        }],
    }


def solve(a: Any, b: Any, opts: Optional[Dict[str, Any]] = None) -> Matrix:
    res = solve_linear(a, b, opts)
    if res['status'] == 'inconsistent':
        raise _err('Linear system has no solution', 'inconsistent_system')
    if res['status'] == 'infinite':
        raise _err('Linear system has infinitely many solutions; use solve_linear for the parametric form', 'infinite_solutions')
    return res['solution']


# ---------------------------------------------------------------------------
# Polynomials (exact arithmetic)
# ---------------------------------------------------------------------------

def _poly_trim(p: Sequence[Any]) -> List[Any]:
    i = 0
    while i < len(p) - 1 and scalar_is_zero(p[i]):
        i += 1
    return list(p[i:])


def _poly_is_zero(p: Sequence[Any]) -> bool:
    t = _poly_trim(p)
    return len(t) == 1 and scalar_is_zero(t[0])


def _poly_degree(p: Sequence[Any]) -> int:
    return len(_poly_trim(p)) - 1


def _poly_eval(p: Sequence[Any], x: Any) -> Any:
    acc = scalar_sub(p[0], p[0])
    for c in p:
        acc = scalar_add(scalar_mul(acc, x), c)
    return acc


def _poly_eval_complex(p: Sequence[complex], z: complex) -> complex:
    acc = 0j
    for c in p:
        acc = acc * z + c
    return acc


def _poly_derivative(p: Sequence[Any]) -> List[Any]:
    f = _poly_trim(p)
    n = len(f) - 1
    zero = scalar_sub(f[0], f[0])
    if n <= 0:
        return [zero]
    out = [scalar_mul(f[i], Fraction(n - i)) for i in range(n)]
    return _poly_trim(out)


def _poly_divmod(a: Sequence[Any], b: Sequence[Any]) -> Tuple[List[Any], List[Any]]:
    rem = _poly_trim(a)
    dv = _poly_trim(b)
    if _poly_is_zero(dv):
        raise _err('Polynomial division by zero', 'division_by_zero')
    zero = scalar_sub(dv[0], dv[0])
    one = scalar_div(dv[0], dv[0])
    if _poly_is_zero(rem) or len(rem) < len(dv):
        return [zero], _poly_trim(rem)
    q_asc = [zero] * (len(rem) - len(dv) + 1)
    lead_inv = scalar_div(one, dv[0])
    while not _poly_is_zero(rem) and len(rem) >= len(dv):
        deg_diff = len(rem) - len(dv)
        factor = scalar_mul(rem[0], lead_inv)
        q_asc[deg_diff] = factor
        for i in range(len(dv)):
            rem[i] = scalar_sub(rem[i], scalar_mul(factor, dv[i]))
        rem = _poly_trim(rem)
    q_desc = list(reversed(q_asc))
    return _poly_trim(q_desc), _poly_trim(rem)


def _poly_monic(p: Sequence[Any]) -> List[Any]:
    f = _poly_trim(p)
    if _poly_is_zero(f):
        return f
    lead = f[0]
    if scalar_is_one(lead):
        return f
    inv = scalar_div(scalar_div(lead, lead), lead)
    return [scalar_mul(c, inv) for c in f]


def _poly_gcd(a: Sequence[Any], b: Sequence[Any]) -> List[Any]:
    x = _poly_trim(a)
    y = _poly_trim(b)
    while not _poly_is_zero(y):
        _, r = _poly_divmod(x, y)
        x, y = y, r
    return _poly_monic(x)


def _to_real_rational_poly(coeffs: Sequence[Any]) -> Optional[List[Fraction]]:
    out: List[Fraction] = []
    for c in coeffs:
        if isinstance(c, Fraction):
            out.append(c)
        elif isinstance(c, QComplex) and c.im == 0:
            out.append(c.re)
        else:
            return None
    return out


def _square_free_factors(coeffs: Sequence[Any]) -> List[Dict[str, Any]]:
    f = _poly_monic(coeffs)
    if _poly_degree(f) <= 0:
        return []
    fp = _poly_derivative(f)
    c = _poly_gcd(f, fp)
    w, _ = _poly_divmod(f, c)
    factors: List[Dict[str, Any]] = []
    i = 1
    max_i = _poly_degree(f) + 1
    while not _poly_is_zero(w) and _poly_degree(w) > 0 and i <= max_i:
        y = _poly_gcd(w, c)
        z, _ = _poly_divmod(w, y)
        if _poly_degree(z) > 0:
            factors.append({'poly': _poly_monic(z), 'multiplicity': i})
        w = y
        c, _ = _poly_divmod(c, y)
        i += 1
    return factors


def _big_divisors(n: int) -> Optional[List[int]]:
    if n <= 0:
        return []
    if n > 1000000000:
        return None
    divisors: List[int] = []
    limit = math.isqrt(n)
    for d in range(1, limit + 1):
        if n % d == 0:
            divisors.append(d)
            if d * d != n:
                divisors.append(n // d)
    return divisors


def _integer_primitive_polynomial(poly: Sequence[Fraction]) -> List[int]:
    lcm = 1
    for c in poly:
        lcm = lcm * c.denominator // math.gcd(lcm, c.denominator)
    ints = [c.numerator * (lcm // c.denominator) for c in poly]
    if ints[0] < 0:
        ints = [-v for v in ints]
    g = 0
    for v in ints:
        g = math.gcd(g, v)
    if g > 1:
        ints = [v // g for v in ints]
    return ints


def _rational_root_of(poly: Sequence[Fraction]) -> Optional[Fraction]:
    ints = _integer_primitive_polynomial(poly)
    lead = ints[0]
    constant = ints[-1]
    if constant == 0:
        return None
    p_divs = _big_divisors(abs(constant))
    q_divs = _big_divisors(abs(lead))
    if p_divs is None or q_divs is None:
        return None
    p_divs.sort()
    q_divs.sort()
    seen = set()
    for p in p_divs:
        for q in q_divs:
            g = math.gcd(p, q)
            num = p // g
            den = q // g
            for sign in (1, -1):
                key = (sign * num, den)
                if key in seen:
                    continue
                seen.add(key)
                candidate = Fraction(sign * num, den)
                if scalar_is_zero(_poly_eval(poly, candidate)):
                    return candidate
    return None


def _add_exact_root(items: List[Dict[str, Any]], value: Any, multiplicity: int) -> None:
    if isinstance(value, QComplex) and value.im == 0:
        value = value.re
    for item in items:
        if scalar_equals_exact(item['value'], value):
            item['multiplicity'] += multiplicity
            return
    items.append({'value': value, 'multiplicity': multiplicity, 'exact': True})


def _add_approx_root(items: List[Dict[str, Any]], value: Any, multiplicity: int) -> None:
    re, im = _approx_pair(value)
    re, im = _clean_complex_pair(re, im, 0.0)
    scale = max(1.0, math.hypot(re, im))
    if abs(im) < 1e-12 * scale:
        im = 0.0
    if abs(re) < 1e-14 * scale:
        re = 0.0
    approx = Approx(re, im)
    tol = 1e-6 * scale
    for item in items:
        pr, pi = _approx_pair(item['value'])
        if math.hypot(pr - re, pi - im) <= tol:
            count = item.get('_count', 1)
            item['value'] = Approx((pr * count + re) / (count + 1), (pi * count + im) / (count + 1))
            item['_count'] = count + 1
            item['multiplicity'] += multiplicity
            return
    items.append({'value': approx, 'multiplicity': multiplicity, 'exact': False, '_count': 1})


def _solve_quadratic_exact(poly: Sequence[Any], mult: int, exact_roots: List[Dict[str, Any]], approx_roots: List[Dict[str, Any]]) -> None:
    a, b, c = poly[0], poly[1], poly[2]
    disc = scalar_sub(scalar_mul(b, b), scalar_mul(scalar_mul(Fraction(4), a), c))
    s = sqrt_scalar_exact(disc)
    two_a = scalar_mul(RAT_TWO, a)
    if s is not None:
        if scalar_is_zero(s):
            _add_exact_root(exact_roots, scalar_div(scalar_neg(b), two_a), mult * 2)
        else:
            _add_exact_root(exact_roots, scalar_div(scalar_add(scalar_neg(b), s), two_a), mult)
            _add_exact_root(exact_roots, scalar_div(scalar_sub(scalar_neg(b), s), two_a), mult)
    else:
        dr, di = _approx_pair(disc)
        sq = complex(*_csqrt_pair((dr, di)))
        nr, ni = _approx_pair(scalar_neg(b))
        den_re, den_im = _approx_pair(two_a)
        den = complex(den_re, den_im)
        r1 = (complex(nr, ni) + sq) / den
        r2 = (complex(nr, ni) - sq) / den
        _add_approx_root(approx_roots, Approx(r1.real, r1.imag), mult)
        _add_approx_root(approx_roots, Approx(r2.real, r2.imag), mult)


def _durand_kerner(coeffs_complex: Sequence[complex]) -> List[complex]:
    n = len(coeffs_complex) - 1
    if n <= 0:
        return []
    if n == 1:
        return [-coeffs_complex[1] / coeffs_complex[0]]
    lead = coeffs_complex[0]
    monic = [c / lead for c in coeffs_complex]
    max_coeff = max((abs(c) for c in monic[1:]), default=0.0)
    radius = max(1.0, max(1.0, max_coeff) ** (1.0 / n))
    roots = [radius * complex(math.cos(2 * math.pi * k / n + 0.4), math.sin(2 * math.pi * k / n + 0.4)) for k in range(n)]
    deriv = [monic[i] * (n - i) for i in range(n)]
    for _ in range(800):
        max_delta = 0.0
        nxt = list(roots)
        for i in range(n):
            p = _poly_eval_complex(monic, roots[i])
            denom = complex(1, 0)
            for j in range(n):
                if j != i:
                    denom *= roots[i] - roots[j]
            if abs(denom) < 1e-300:
                nxt[i] = roots[i]
                continue
            delta = p / denom
            nxt[i] = roots[i] - delta
            max_delta = max(max_delta, abs(delta))
        roots = nxt
        if max_delta < 1e-14:
            break
    for i in range(n):
        z = roots[i]
        for _ in range(5):
            p = _poly_eval_complex(monic, z)
            dp = _poly_eval_complex(deriv, z)
            if abs(dp) < 1e-300:
                break
            z -= p / dp
        roots[i] = z
    return roots


def _numeric_roots_of_factor(poly: Sequence[Any], mult: int, approx_roots: List[Dict[str, Any]]) -> None:
    complex_poly = [complex(*_approx_pair(c)) for c in poly]
    for r in _durand_kerner(complex_poly):
        _add_approx_root(approx_roots, Approx(r.real, r.imag), mult)


def _map_square_roots(sub_exact: List[Dict[str, Any]], sub_approx: List[Dict[str, Any]], mult: int,
                      exact_roots: List[Dict[str, Any]], approx_roots: List[Dict[str, Any]]) -> None:
    for item in sub_exact:
        y = item['value']
        m = mult * item['multiplicity']
        if scalar_is_zero(y):
            _add_exact_root(exact_roots, RAT_ZERO, m * 2)
            continue
        s = sqrt_scalar_exact(y)
        if s is not None:
            _add_exact_root(exact_roots, s, m)
            _add_exact_root(exact_roots, scalar_neg(s), m)
        else:
            yr, yi = _approx_pair(y)
            sr, si = _csqrt_pair((yr, yi))
            _add_approx_root(approx_roots, Approx(sr, si), m)
            _add_approx_root(approx_roots, Approx(-sr, -si), m)
    for item in sub_approx:
        m = mult * item['multiplicity']
        yr, yi = _approx_pair(item['value'])
        sr, si = _csqrt_pair((yr, yi))
        _add_approx_root(approx_roots, Approx(sr, si), m)
        _add_approx_root(approx_roots, Approx(-sr, -si), m)


def _solve_square_free_factor(poly_in: Sequence[Any], mult: int, exact_roots: List[Dict[str, Any]], approx_roots: List[Dict[str, Any]]) -> None:
    poly = _poly_trim(poly_in)
    degree = len(poly) - 1
    if degree <= 0:
        return
    real_poly = _to_real_rational_poly(poly)
    if real_poly is not None:
        if scalar_is_zero(real_poly[-1]):
            _add_exact_root(exact_roots, RAT_ZERO, mult)
            real_poly.pop()
            poly = real_poly
            degree = len(poly) - 1
            if degree <= 0:
                return
        guard = 0
        while _poly_degree(poly) >= 1 and guard < 64:
            guard += 1
            if _poly_degree(poly) == 1:
                _add_exact_root(exact_roots, scalar_div(scalar_neg(poly[1]), poly[0]), mult)
                return
            root = _rational_root_of(poly)
            if root is None:
                break
            _add_exact_root(exact_roots, root, mult)
            poly, _ = _poly_divmod(poly, [RAT_ONE, scalar_neg(root)])
        degree = _poly_degree(poly)
        if degree <= 0:
            return
        if degree == 1:
            _add_exact_root(exact_roots, scalar_div(scalar_neg(poly[1]), poly[0]), mult)
            return
        if degree == 2:
            _solve_quadratic_exact(poly, mult, exact_roots, approx_roots)
            return
        is_even = all(((len(poly) - 1 - idx) % 2 == 0) or scalar_is_zero(c) for idx, c in enumerate(poly))
        if is_even:
            q = [c for idx, c in enumerate(poly) if (len(poly) - 1 - idx) % 2 == 0]
            sub_exact: List[Dict[str, Any]] = []
            sub_approx: List[Dict[str, Any]] = []
            _solve_square_free_factor(q, mult, sub_exact, sub_approx)
            _map_square_roots(sub_exact, sub_approx, mult, exact_roots, approx_roots)
            return
        _numeric_roots_of_factor(poly, mult, approx_roots)
        return
    if degree == 1:
        _add_exact_root(exact_roots, scalar_div(scalar_neg(poly[1]), poly[0]), mult)
        return
    if degree == 2:
        _solve_quadratic_exact(poly, mult, exact_roots, approx_roots)
        return
    is_even = all(((len(poly) - 1 - idx) % 2 == 0) or scalar_is_zero(c) for idx, c in enumerate(poly))
    if is_even:
        q = [c for idx, c in enumerate(poly) if (len(poly) - 1 - idx) % 2 == 0]
        sub_exact = []
        sub_approx = []
        _solve_square_free_factor(q, mult, sub_exact, sub_approx)
        _map_square_roots(sub_exact, sub_approx, mult, exact_roots, approx_roots)
        return
    _numeric_roots_of_factor(poly, mult, approx_roots)


def _quantize_sort(x: float) -> float:
    if not math.isfinite(x) or x == 0:
        return x
    return float(f'{x:.10g}')


def _eigen_sort_key(item: Dict[str, Any]) -> Tuple[float, float, str]:
    re, im = _approx_pair(item['value'])
    return _quantize_sort(re), _quantize_sort(im), format_scalar(item['value'])


def _merge_eigen_roots(exact_roots: List[Dict[str, Any]], approx_roots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for item in exact_roots:
        items.append({'value': item['value'], 'multiplicity': item['multiplicity'], 'exact': True})
    for item in approx_roots:
        v = item['value']
        re, im = _clean_complex_pair(v.re, v.im, 0.0)
        items.append({'value': Approx(re, im), 'multiplicity': item['multiplicity'], 'exact': False})
    items.sort(key=_eigen_sort_key)
    return items


def _factor_polynomial_exact(coeffs: Sequence[Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    exact_roots: List[Dict[str, Any]] = []
    approx_roots: List[Dict[str, Any]] = []
    for factor in _square_free_factors(coeffs):
        _solve_square_free_factor(factor['poly'], factor['multiplicity'], exact_roots, approx_roots)
    for item in approx_roots:
        item.pop('_count', None)
    return exact_roots, approx_roots


def _eigenvalue_items_from_coefficients(coeffs: Sequence[Any]) -> List[Dict[str, Any]]:
    exact_all = all(is_exact_scalar(c) for c in coeffs)
    if not exact_all:
        complex_poly = [complex(*_approx_pair(c)) for c in coeffs]
        approx_roots: List[Dict[str, Any]] = []
        for r in _durand_kerner(complex_poly):
            _add_approx_root(approx_roots, Approx(r.real, r.imag), 1)
        return _merge_eigen_roots([], approx_roots)
    exact_roots, approx_roots = _factor_polynomial_exact(coeffs)
    return _merge_eigen_roots(exact_roots, approx_roots)


def _poly_to_latex(coeffs: Sequence[Any], var_latex: str = '\\lambda') -> str:
    n = len(coeffs) - 1
    parts: List[str] = []
    for i, c in enumerate(coeffs):
        if scalar_is_zero(c):
            continue
        degree = n - i
        real = scalar_is_real(c)
        negative = real and scalar_sign(c) < 0
        mag = scalar_neg(c) if negative else c
        is_one = scalar_is_one(mag)
        coeff_text = scalar_to_latex(mag)
        var_part = ''
        if degree > 0:
            var_part = var_latex if degree == 1 else f'{var_latex}^{{{degree}}}'
        if is_one and degree > 0:
            term = var_part
        elif degree == 0:
            term = coeff_text
        else:
            needs_parens = (not real) or ('+' in coeff_text) or (' - ' in coeff_text)
            term = (f'\\left({coeff_text}\\right)' if needs_parens else coeff_text) + var_part
        if not parts:
            parts.append(('-' if negative else '') + term)
        else:
            parts.append(f' - {term}' if negative else f' + {term}')
    return ''.join(parts) if parts else '0'


def _poly_to_text(coeffs: Sequence[Any], var_name: str = 'λ') -> str:
    n = len(coeffs) - 1
    parts: List[str] = []
    for i, c in enumerate(coeffs):
        if scalar_is_zero(c):
            continue
        degree = n - i
        real = scalar_is_real(c)
        negative = real and scalar_sign(c) < 0
        mag = scalar_neg(c) if negative else c
        is_one = scalar_is_one(mag)
        coeff_text = format_scalar(mag)
        var_part = '' if degree == 0 else var_name if degree == 1 else f'{var_name}^{degree}'
        if is_one and degree > 0:
            term = var_part
        elif degree == 0:
            term = coeff_text
        else:
            needs_parens = (not real) or ('/' in coeff_text) or ('+' in coeff_text) or (' - ' in coeff_text) or ('e' in coeff_text)
            term = (f'({coeff_text})' if needs_parens else coeff_text) + var_part
        if not parts:
            parts.append(('-' if negative else '') + term)
        else:
            parts.append(f' - {term}' if negative else f' + {term}')
    return ''.join(parts) if parts else '0'


def _mat_mul_complex(A: Sequence[Sequence[complex]], B: Sequence[Sequence[complex]]) -> List[List[complex]]:
    n = len(A)
    m = len(B[0])
    p = len(B)
    return [[sum((A[i][k] * B[k][j] for k in range(p)), 0j) for j in range(m)] for i in range(n)]


def _identity_complex(n: int) -> List[List[complex]]:
    return [[complex(1 if i == j else 0) for j in range(n)] for i in range(n)]


def charpoly(a: Any) -> Dict[str, Any]:
    """Characteristic polynomial det(λI − A) with coefficients in descending order."""
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Characteristic polynomial requires a square matrix', 'not_square')
    n = A.rows
    if _all_exact(A):
        B = identity(n)
        coeffs: List[Any] = [RAT_ONE]
        for k in range(1, n + 1):
            AB = multiply(A, B)
            tr = trace(AB)
            ck = scalar_div(scalar_neg(tr), Fraction(k))
            coeffs.append(ck)
            B = add(AB, scale(identity(n), ck))
    else:
        M = _approx_complex_matrix(A)
        Bc = _identity_complex(n)
        c_coeffs = [1 + 0j]
        for k in range(1, n + 1):
            AB = _mat_mul_complex(M, Bc)
            tr = sum((AB[i][i] for i in range(n)), 0j)
            ck = complex(-tr.real / k, -tr.imag / k)
            c_coeffs.append(ck)
            Bc = [[AB[i][j] + (ck if i == j else 0) for j in range(n)] for i in range(n)]
        coeffs = [Approx(c.real, c.imag) for c in c_coeffs]
    return {
        'coefficients': coeffs,
        'degree': n,
        'variable': 'λ',
        'latex': _poly_to_latex(coeffs),
        'text': _poly_to_text(coeffs),
        'monic': scalar_is_one(coeffs[0]),
    }


def eigenvalues(a: Any) -> List[Dict[str, Any]]:
    """Eigenvalues with algebraic multiplicity; exact roots stay rational or Gaussian rational."""
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Eigenvalues require a square matrix', 'not_square')
    return _eigenvalue_items_from_coefficients(charpoly(A)['coefficients'])


def _nullspace_complex_numeric(M: Sequence[Sequence[complex]], tolerance: float = 1e-7) -> List[List[complex]]:
    rows = len(M)
    cols = len(M[0])
    max_abs = 0.0
    for row in M:
        for v in row:
            max_abs = max(max_abs, abs(v))
    tol = tolerance * max(1.0, max_abs)
    A = [list(row) for row in M]
    pivots: List[int] = []
    row = 0
    for col in range(cols):
        if row >= rows:
            break
        pivot_row = -1
        best = tol
        for r in range(row, rows):
            m = abs(A[r][col])
            if m > best:
                best = m
                pivot_row = r
        if pivot_row == -1:
            continue
        if pivot_row != row:
            A[row], A[pivot_row] = A[pivot_row], A[row]
        inv_pivot = 1 / A[row][col]
        for j in range(cols):
            re, im = _clean_complex_pair((A[row][j] * inv_pivot).real, (A[row][j] * inv_pivot).imag, tol)
            A[row][j] = complex(re, im)
        for r in range(rows):
            if r == row:
                continue
            factor = A[r][col]
            if abs(factor) <= tol:
                A[r][col] = 0j
                continue
            for j in range(cols):
                re, im = _clean_complex_pair((A[r][j] - factor * A[row][j]).real, (A[r][j] - factor * A[row][j]).imag, tol)
                A[r][j] = complex(re, im)
            A[r][col] = 0j
        pivots.append(col + 1)
        row += 1
    pivot_set = set(pivots)
    free = [c for c in range(1, cols + 1) if c not in pivot_set]
    basis: List[List[complex]] = []
    for f in free:
        vec = [0j] * cols
        vec[f - 1] = 1 + 0j
        for pr, pc in enumerate(pivots):
            re, im = _clean_complex_pair((-A[pr][f - 1]).real, (-A[pr][f - 1]).imag, tol)
            vec[pc - 1] = complex(re, im)
        basis.append(vec)
    return basis


def eigenvectors(a: Any, opts: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Eigenvectors for each distinct eigenvalue (grouped with algebraic multiplicity)."""
    opts = opts or {}
    A = _as_matrix(a)
    if A.rows != A.cols:
        raise _err('Eigenvectors require a square matrix', 'not_square')
    n = A.rows
    items = eigenvalues(A)
    matrix_exact = _all_exact(A)
    results: List[Dict[str, Any]] = []
    for item in items:
        lam = item['value']
        use_exact = matrix_exact and item['exact']
        if use_exact:
            M = Matrix([[scalar_sub(A.data[i][j], lam) if i == j else A.data[i][j] for j in range(n)] for i in range(n)])
            out = rref_with_steps(M)
            vectors, _ = _nullspace_from_rref(out['matrix'], out['pivots'], n, True)
        else:
            cA = _approx_complex_matrix(A)
            lr, li = _approx_pair(lam)
            lc = complex(lr, li)
            Mc = [[cA[i][j] - (lc if i == j else 0) for j in range(n)] for i in range(n)]
            basis = _nullspace_complex_numeric(Mc, opts.get('nullspaceTolerance', 1e-7))
            if not basis:
                basis = _nullspace_complex_numeric(Mc, opts.get('nullspaceTolerance', 1e-5))
            vectors = [Matrix([[Approx(c.real, c.imag)] for c in vec]) for vec in basis]
        results.append({'eigenvalue': lam, 'multiplicity': item['multiplicity'], 'vectors': vectors, 'exact': use_exact})
    return results


# ---------------------------------------------------------------------------
# Vector operations
# ---------------------------------------------------------------------------

def _as_vector(value: Any, name: str = 'vector') -> List[Any]:
    try:
        if value is None:
            raise _err(f'Missing {name} input', 'missing_argument')
        if isinstance(value, Matrix):
            return matrix_to_vector(value)
        if isinstance(value, (list, tuple)):
            return parse_vector(value)
        if isinstance(value, str):
            return parse_vector(value)
        raise _err(f'Could not parse {name}', 'parse_error')
    except MatrixError as e:
        if e.code == 'missing_argument':
            raise
        raise _err(f'Could not parse {name}: {e.message}', e.code or 'parse_error') from None


def _require_same_length(u: Sequence[Any], v: Sequence[Any]) -> None:
    if len(u) != len(v):
        raise _err(f'Vector dimensions do not match: {len(u)} and {len(v)}', 'dimension_error')


def dot(a: Any, b: Any) -> Any:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    if not u:
        raise _err('Empty vector', 'parse_error')
    acc = scalar_sub(u[0], u[0])
    for x, y in zip(u, v):
        acc = scalar_add(acc, scalar_mul(x, y))
    return acc


def cross(a: Any, b: Any) -> List[Any]:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    if len(u) != 3:
        raise _err(f'Cross product requires 3-dimensional vectors, got {len(u)}', 'dimension_error')
    return [
        scalar_sub(scalar_mul(u[1], v[2]), scalar_mul(u[2], v[1])),
        scalar_sub(scalar_mul(u[2], v[0]), scalar_mul(u[0], v[2])),
        scalar_sub(scalar_mul(u[0], v[1]), scalar_mul(u[1], v[0])),
    ]


def norm_squared(v: Any) -> Any:
    u = _as_vector(v, 'vector')
    acc = scalar_sub(u[0], u[0])
    for x in u:
        acc = scalar_add(acc, scalar_abs2(x))
    return acc


def norm(v: Any) -> Any:
    return scalar_sqrt(norm_squared(v))


magnitude = norm


def unit_vector(v: Any) -> List[Any]:
    u = _as_vector(v, 'vector')
    n = norm(u)
    if scalar_is_zero(n):
        raise _err('Cannot normalize the zero vector', 'domain_error')
    return [scalar_div(x, n) for x in u]


normalize_vector = unit_vector


def vector_add(a: Any, b: Any) -> List[Any]:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    return [scalar_add(x, y) for x, y in zip(u, v)]


def vector_subtract(a: Any, b: Any) -> List[Any]:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    return [scalar_sub(x, y) for x, y in zip(u, v)]


def vector_scale(v: Any, k: Any) -> List[Any]:
    u = _as_vector(v, 'vector')
    s = _ensure_scalar(k)
    return [scalar_mul(x, s) for x in u]


def vector_negate(v: Any) -> List[Any]:
    return [scalar_neg(x) for x in _as_vector(v, 'vector')]


def distance(a: Any, b: Any) -> Any:
    return norm(vector_subtract(a, b))


def angle(a: Any, b: Any, unit: str = 'rad') -> Any:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    if unit not in ('rad', 'deg', 'grad'):
        raise _err(f'Unknown angle unit "{unit}"', 'invalid_argument')
    nu = norm(u)
    nv = norm(v)
    if scalar_is_zero(nu) or scalar_is_zero(nv):
        raise _err('Angle is undefined for the zero vector', 'domain_error')
    d = dot(u, v)
    if scalar_is_zero(d):
        if unit == 'deg':
            return Fraction(90)
        if unit == 'grad':
            return Fraction(100)
        return Approx(math.pi / 2, 0.0)
    if is_exact_scalar(d) and is_exact_scalar(nu) and is_exact_scalar(nv):
        cos_val = scalar_div(d, scalar_mul(nu, nv))
        if isinstance(cos_val, Fraction):
            if cos_val == 1:
                return RAT_ZERO
            if cos_val == -1:
                if unit == 'deg':
                    return Fraction(180)
                if unit == 'grad':
                    return Fraction(200)
                return Approx(math.pi, 0.0)
            if cos_val == Fraction(1, 2):
                if unit == 'deg':
                    return Fraction(60)
                if unit == 'grad':
                    return Fraction(200, 3)
                return Approx(math.pi / 3, 0.0)
            if cos_val == Fraction(-1, 2):
                if unit == 'deg':
                    return Fraction(120)
                if unit == 'grad':
                    return Fraction(400, 3)
                return Approx(2 * math.pi / 3, 0.0)
    dr, di = _approx_pair(d)
    ur, ui = _approx_pair(nu)
    vr, vi = _approx_pair(nv)
    denom = complex(ur, ui) * complex(vr, vi)
    ratio = complex(dr, di) / denom
    c = ratio.real
    if abs(c) > 1 and abs(c) - 1 < 1e-12:
        c = math.copysign(1.0, c)
    c = max(-1.0, min(1.0, c))
    rad = math.acos(c)
    if unit == 'deg':
        deg = rad * 180 / math.pi
        rounded = round(deg)
        return Fraction(int(rounded)) if abs(deg - rounded) < 1e-10 else Approx(deg, 0.0)
    if unit == 'grad':
        grad = rad * 200 / math.pi
        rounded = round(grad)
        return Fraction(int(rounded)) if abs(grad - rounded) < 1e-10 else Approx(grad, 0.0)
    return RAT_ZERO if abs(rad) < 1e-14 else Approx(rad, 0.0)


def projection(a: Any, b: Any) -> List[Any]:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    denom = norm_squared(v)
    if scalar_is_zero(denom):
        raise _err('Cannot project onto the zero vector', 'domain_error')
    factor = scalar_div(dot(u, v), denom)
    return [scalar_mul(x, factor) for x in v]


def rejection(a: Any, b: Any) -> List[Any]:
    u = _as_vector(a, 'first vector')
    p = projection(a, b)
    return [scalar_sub(x, y) for x, y in zip(u, p)]


def are_orthogonal(a: Any, b: Any, tolerance: float = 1e-9) -> bool:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    d = dot(u, v)
    if is_exact_scalar(d):
        return scalar_is_zero(d)
    return scalar_magnitude(d) <= tolerance * max(1.0, scalar_magnitude(norm(u)) * scalar_magnitude(norm(v)))


def are_parallel(a: Any, b: Any, tolerance: float = 1e-9) -> bool:
    u = _as_vector(a, 'first vector')
    v = _as_vector(b, 'second vector')
    _require_same_length(u, v)
    if all(scalar_is_zero(x) for x in u):
        return True
    for i in range(len(u)):
        for j in range(i + 1, len(u)):
            lhs = scalar_sub(scalar_mul(u[i], v[j]), scalar_mul(u[j], v[i]))
            if is_exact_scalar(lhs):
                if not scalar_is_zero(lhs):
                    return False
            else:
                scale = max(1.0, scalar_magnitude(u[i]) * scalar_magnitude(v[j]), scalar_magnitude(u[j]) * scalar_magnitude(v[i]))
                if scalar_magnitude(lhs) > tolerance * scale:
                    return False
    return True


def scalar_triple(a: Any, b: Any, c: Any) -> Any:
    return dot(a, cross(b, c))


def vector_to_text(v: Any, digits: int = 12, number_format: str = 'normal') -> str:
    u = _as_vector(v, 'vector')
    return '(' + ', '.join(format_scalar(x, digits=digits, number_format=number_format) for x in u) + ')'


# ---------------------------------------------------------------------------
# Editor AST bridge
# ---------------------------------------------------------------------------

def _ast_char(value: str, role: Optional[str] = None) -> Dict[str, Any]:
    return {'type': 'char', 'value': value, 'role': role or 'symbol'}


def _ast_role_for_char(ch: str) -> str:
    if ch.isdigit() or ch == '.':
        return 'number'
    if ch == ' ':
        return 'space'
    if ch in '+-*/^=<>':
        return 'operator'
    if ch in '([{':
        return 'open'
    if ch in ')]}':
        return 'close'
    if ch in ',;:':
        return 'punctuation'
    if ch.isalpha() or '\u0370' <= ch <= '\u03ff':
        return 'variable'
    return 'symbol'


def _text_to_ast_chars(text: str, role: Optional[str] = None) -> List[Dict[str, Any]]:
    return [_ast_char(ch, role or _ast_role_for_char(ch)) for ch in str(text)]


def _rational_to_ast_nodes(q: Fraction) -> List[Dict[str, Any]]:
    if q.denominator == 1:
        out = []
        if q.numerator < 0:
            out.append(_ast_char('-', 'operator'))
        out.extend(_ast_char(ch, 'number') for ch in str(abs(q.numerator)))
        return out
    out = []
    if q.numerator < 0:
        out.append(_ast_char('-', 'operator'))
    out.append({
        'type': 'template',
        'template': 'frac',
        'slots': [
            _rational_to_ast_nodes(Fraction(abs(q.numerator))),
            _rational_to_ast_nodes(Fraction(q.denominator)),
        ],
        'props': {'variant': 'bar'},
    })
    return out


def _scalar_to_ast_nodes(value: Any) -> List[Dict[str, Any]]:
    v = _ensure_scalar(value)
    if isinstance(v, Fraction):
        return _rational_to_ast_nodes(v)
    if isinstance(v, QComplex):
        if v.im == 0:
            return _rational_to_ast_nodes(v.re)
        out: List[Dict[str, Any]] = []
        if v.re != 0:
            out.extend(_rational_to_ast_nodes(v.re))
            out.append(_ast_char('-' if v.im < 0 else '+', 'operator'))
        elif v.im < 0:
            out.append(_ast_char('-', 'operator'))
        abs_im = abs(v.im)
        if abs_im == 1:
            out.append(_ast_char('i', 'variable'))
        else:
            out.extend(_rational_to_ast_nodes(abs_im))
            out.append(_ast_char('i', 'variable'))
        return out
    return _text_to_ast_chars(format_scalar(v))


def to_editor_ast(matrix_value: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Convert a matrix into an editor AST matrix node (compatible with core/ast.js)."""
    opts = opts or {}
    A = matrix_value if isinstance(matrix_value, Matrix) else parse_matrix(matrix_value, opts)
    fence = opts.get('fence', 'paren')
    props: Dict[str, Any] = {'align': opts.get('align', 'c'), 'fence': fence}
    if opts.get('env'):
        props['env'] = opts['env']
    return {
        'type': 'matrix',
        'rows': [{'cells': [_scalar_to_ast_nodes(v) for v in row]} for row in A.data],
        'props': props,
    }


matrix_to_editor_ast = to_editor_ast


def to_editor_document(matrix_value: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    opts = opts or {}
    return {
        'version': 1,
        'type': 'math',
        'style': 'inline' if opts.get('style') == 'inline' else 'display',
        'children': [to_editor_ast(matrix_value, opts)],
    }


def vector_to_editor_ast(vector_value: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    opts = opts or {}
    values = _as_vector(vector_value, 'vector')
    column = opts.get('column', True) is not False
    rows = [[x] for x in values] if column else [values]
    merged = dict(opts)
    merged['fence'] = opts.get('fence', 'paren')
    return to_editor_ast(Matrix(rows), merged)


def _find_matrix_node(node: Any) -> Optional[Dict[str, Any]]:
    if not node:
        return None
    if isinstance(node, (list, tuple)):
        for item in node:
            found = _find_matrix_node(item)
            if found is not None:
                return found
        return None
    if not isinstance(node, dict):
        return None
    if node.get('type') == 'matrix' and isinstance(node.get('rows'), list):
        return node
    rows = node.get('rows')
    if isinstance(rows, list) and rows and all(isinstance(r, dict) and isinstance(r.get('cells'), list) for r in rows):
        return node
    if isinstance(node.get('children'), list):
        found = _find_matrix_node(node['children'])
        if found is not None:
            return found
    if isinstance(node.get('slots'), list):
        for slot in node['slots']:
            found = _find_matrix_node(slot)
            if found is not None:
                return found
    return None


def _ast_node_to_expr(node: Any) -> str:
    if node is None:
        return ''
    if isinstance(node, str):
        return node
    if isinstance(node, (int, float)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return ''.join(_ast_node_to_expr(item) for item in node)
    if not isinstance(node, dict):
        return ''
    kind = node.get('type')
    if kind == 'char':
        v = str(node.get('value', ''))
        return v.replace('−', '-').replace('–', '-').replace('—', '-').replace('×', '*').replace('·', '*').replace('⋅', '*').replace('÷', '/')
    if kind == 'text':
        return str(node.get('text', ''))
    if kind == 'space':
        return ' '
    if kind == 'template':
        slots = node.get('slots') or []

        def inner(idx: int) -> str:
            return _ast_node_to_expr(slots[idx]) if idx < len(slots) else ''

        tpl = node.get('template')
        if tpl == 'frac':
            return f'(({inner(0)})/({inner(1)}))'
        if tpl == 'root':
            if node.get('props', {}).get('index') and len(slots) > 1:
                return f'(({inner(0)})^(1/({inner(1)})))'
            return f'sqrt({inner(0)})'
        if tpl == 'scripts':
            base, sub, sup = inner(0), inner(1), inner(2)
            if re.sub(r'\s+', '', sub) != '':
                raise _err('Subscripted expressions are not supported as numeric matrix entries', 'parse_error')
            if re.sub(r'\s+', '', sup) == '':
                return base
            return f'(({base})^({sup}))'
        if tpl == 'fence':
            return inner(0)
        if tpl == 'mixed':
            return f'(({inner(0)})+(({inner(1)})/({inner(2)})))'
        raise _err(f'Unsupported template "{tpl}" in matrix entry', 'parse_error')
    if kind == 'fence':
        slots = node.get('slots') or []
        return _ast_node_to_expr(slots[0]) if slots else ''
    if kind == 'row':
        return _ast_node_to_expr(node.get('children') or [])
    raise _err(f'Unsupported node type "{kind}" in matrix entry', 'parse_error')


def from_editor_ast(inp: Any, opts: Optional[Dict[str, Any]] = None) -> Matrix:
    """Extract the first matrix from an editor AST/document and build a Matrix."""
    opts = opts or {}
    node = _find_matrix_node(inp)
    if node is None:
        raise _err('No matrix found in the equation', 'parse_error')
    rows = node.get('rows') or []
    if not rows:
        raise _err('Empty matrix node', 'parse_error')
    grid: List[List[Any]] = []
    for r_idx, row in enumerate(rows):
        if isinstance(row, dict) and isinstance(row.get('cells'), list):
            cells = row['cells']
        elif isinstance(row, (list, tuple)):
            cells = row
        else:
            cells = []
        row_values = []
        for c_idx, cell in enumerate(cells):
            text = _ast_node_to_expr(cell).strip()
            if not text:
                raise _err(f'Empty matrix entry at row {r_idx + 1}, column {c_idx + 1}', 'parse_error')
            try:
                row_values.append(parse_scalar(text, opts))
            except MatrixError as e:
                raise _err(
                    f'Could not evaluate matrix entry at row {r_idx + 1}, column {c_idx + 1}: {e.message}',
                    e.code or 'parse_error',
                ) from None
        grid.append(row_values)
    return _matrix_from_grid(grid, opts)


editor_ast_to_matrix = from_editor_ast


# ---------------------------------------------------------------------------
# JSON-ready operation dispatchers
# ---------------------------------------------------------------------------

_MATRIX_OP_ALIASES = {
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
    'cofactor': 'cofactor', 'cofactor_matrix': 'cofactor',
}


def _first_present(args: Dict[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in args:
            v = args[key]
            if v is not None and not (isinstance(v, str) and v.strip() == ''):
                return v
    return None


def _json_matrix(M: Matrix) -> List[List[str]]:
    return M.to_array()


def _matrix_summary(op: str, scalar_value: Any, result: Any, extra: Dict[str, Any], is_scalar_result: bool) -> str:
    if op == 'determinant':
        return f'det(A) = {format_scalar(scalar_value)}'
    if op in ('rank', 'trace'):
        return f'{op}(A) = {scalar_value}'
    if op == 'eigenvalues':
        return 'Eigenvalues: ' + ', '.join(it['value'] for it in result)
    if op == 'eigenvectors':
        return '; '.join(f'λ = {it["eigenvalue"]} (×{it["multiplicity"]})' for it in result)
    if op == 'rref':
        return f'RREF computed (pivot columns: [{", ".join(str(p) for p in extra.get("pivots", []))}])'
    if op == 'nullspace':
        return f'Nullspace dimension: {extra.get("nullity", 0)}'
    if op == 'charpoly':
        return f'Characteristic polynomial: {result}'
    if op == 'solve':
        if extra.get('status') == 'inconsistent':
            return 'Linear system has no solution'
        if extra.get('status') == 'infinite':
            return 'Linear system has infinitely many solutions'
        return 'solve: solution vector computed'
    if isinstance(result, list) and result and isinstance(result[0], list):
        return f'{op}: {len(result)}×{len(result[0])} matrix result'
    if is_scalar_result:
        return f'{op} computed'
    return f'{op} computed'


def matrix_operations_tool(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """JSON-ready matrix operation dispatcher matching matrix_ops.matrix_operations_tool."""
    args = args or {}
    op_raw = str(_first_present(args, ['operation', 'op', 'action']) or 'determinant').strip().lower()
    op = _MATRIX_OP_ALIASES.get(op_raw, op_raw)
    matrix_raw = _first_present(args, ['matrix', 'a', 'A', 'input', 'latex', 'm'])
    if matrix_raw is None:
        raise _err("Missing matrix input. Pass 'matrix' as LaTeX or JSON rows.", 'missing_argument')
    parse_opts: Dict[str, Any] = {'angleMode': args.get('angleMode', args.get('angle_mode', 'rad'))}
    if 'tolerance' in args:
        parse_opts['tolerance'] = args['tolerance']
    A = parse_matrix(matrix_raw, parse_opts)
    b_raw = _first_present(args, ['b', 'B', 'matrix_b', 'matrixB', 'second'])
    B = None if b_raw is None else parse_matrix(b_raw, parse_opts)
    steps: List[Dict[str, Any]] = []
    result: Any = None
    result_latex: Any = None
    scalar_value: Any = None
    is_scalar_result = False
    extra: Dict[str, Any] = {}

    if op == 'determinant':
        if A.rows != A.cols:
            raise _err(f'Determinant requires a square matrix, got {A.rows}×{A.cols}', 'not_square')
        value = determinant(A)
        scalar_value = value
        is_scalar_result = True
        result = format_scalar(value)
        result_latex = scalar_to_latex(value)
        steps.append({'rule': 'Determinant', 'detail': f'Evaluate det(A) for a {A.rows}×{A.cols} matrix.', 'latex': scalar_to_latex(value)})
        extra['determinant'] = result
    elif op == 'inverse':
        if A.rows != A.cols:
            raise _err('Inverse requires a square matrix', 'not_square')
        det_val = determinant(A)
        if scalar_is_zero(det_val):
            raise _err('Matrix is singular (determinant 0); inverse does not exist', 'singular_matrix')
        inv = inverse(A)
        result = _json_matrix(inv)
        result_latex = inv.to_latex()
        extra['determinant'] = format_scalar(det_val)
        steps.append({'rule': 'Adjugate / Gauss-Jordan', 'detail': 'Compute A⁻¹ = adj(A)/det(A) (or row-reduce [A | I]).', 'latex': inv.to_latex()})
    elif op == 'transpose':
        T = transpose(A)
        result = _json_matrix(T)
        result_latex = T.to_latex()
    elif op == 'rank':
        r = rank(A, parse_opts)
        scalar_value = r
        is_scalar_result = True
        result = str(r)
        result_latex = str(r)
        steps.append({'rule': 'Row reduction', 'detail': 'Rank = number of pivots in the reduced row-echelon form.', 'latex': str(r)})
    elif op == 'rref':
        out = rref_with_steps(A, parse_opts)
        result = _json_matrix(out['matrix'])
        result_latex = out['matrix'].to_latex()
        extra['pivots'] = out['pivots']
        steps.extend(out['steps'])
        steps.append({
            'rule': 'Reduced row-echelon form',
            'detail': f'Pivot columns: [{", ".join(str(p) for p in out["pivots"])}]',
            'matrix': out['matrix'].to_latex(),
        })
    elif op == 'eigenvalues':
        if A.rows != A.cols:
            raise _err('Eigenvalues require a square matrix', 'not_square')
        cp = charpoly(A)
        items = eigenvalues(A)
        result = [{'value': format_scalar(it['value']), 'latex': scalar_to_latex(it['value']), 'multiplicity': it['multiplicity']} for it in items]
        scalar_value = [it['value'] for it in result]
        result_latex = ', '.join(scalar_to_latex(it['value']) for it in items)
        extra['exact'] = all(it['exact'] for it in items)
        steps.append({
            'rule': 'Characteristic polynomial',
            'detail': f'Solve det(A − λI) = 0; characteristic polynomial: {cp["latex"]}',
            'latex': cp['latex'],
        })
    elif op == 'eigenvectors':
        if A.rows != A.cols:
            raise _err('Eigenvectors require a square matrix', 'not_square')
        items = eigenvectors(A, parse_opts)
        result = [{
            'eigenvalue': format_scalar(it['eigenvalue']),
            'multiplicity': it['multiplicity'],
            'vectors': [_json_matrix(v) for v in it['vectors']],
            'vectors_latex': [v.to_latex() for v in it['vectors']],
            'exact': it['exact'],
        } for it in items]
        result_latex = ', \\quad '.join(f'\\lambda = {scalar_to_latex(it["eigenvalue"])}' for it in items)
        extra['exact'] = all(it['exact'] for it in items)
    elif op == 'multiply':
        if B is None:
            raise _err("Matrix multiplication requires a second matrix 'b'", 'missing_argument')
        if A.cols != B.rows:
            raise _err(f'Incompatible dimensions for multiplication: {A.rows}×{A.cols} and {B.rows}×{B.cols}', 'dimension_error')
        C = multiply(A, B)
        result = _json_matrix(C)
        result_latex = C.to_latex()
        steps.append({'rule': 'Matrix product', 'detail': 'Cᵢⱼ = Σₖ Aᵢₖ Bₖⱼ', 'latex': C.to_latex()})
        extra['second_matrix_latex'] = B.to_latex()
    elif op == 'add':
        if B is None:
            raise _err("Matrix addition requires 'b'", 'missing_argument')
        if A.rows != B.rows or A.cols != B.cols:
            raise _err(f'Incompatible dimensions for addition: {A.rows}×{A.cols} and {B.rows}×{B.cols}', 'dimension_error')
        C = add(A, B)
        result = _json_matrix(C)
        result_latex = C.to_latex()
        extra['second_matrix_latex'] = B.to_latex()
    elif op == 'subtract':
        if B is None:
            raise _err("Matrix subtraction requires 'b'", 'missing_argument')
        if A.rows != B.rows or A.cols != B.cols:
            raise _err(f'Incompatible dimensions for subtraction: {A.rows}×{A.cols} and {B.rows}×{B.cols}', 'dimension_error')
        C = subtract(A, B)
        result = _json_matrix(C)
        result_latex = C.to_latex()
        extra['second_matrix_latex'] = B.to_latex()
    elif op == 'trace':
        if A.rows != A.cols:
            raise _err('Trace requires a square matrix', 'not_square')
        value = trace(A)
        scalar_value = value
        is_scalar_result = True
        result = format_scalar(value)
        result_latex = scalar_to_latex(value)
    elif op == 'adjugate':
        if A.rows != A.cols:
            raise _err('Adjugate requires a square matrix', 'not_square')
        C = adjugate(A)
        result = _json_matrix(C)
        result_latex = C.to_latex()
    elif op == 'cofactor':
        if A.rows != A.cols:
            raise _err('Cofactor matrix requires a square matrix', 'not_square')
        C = cofactor_matrix(A)
        result = _json_matrix(C)
        result_latex = C.to_latex()
    elif op == 'solve':
        if b_raw is None:
            raise _err("Solving Ax=b requires 'b' (a column vector or matrix)", 'missing_argument')
        sol = solve_linear(A, b_raw, parse_opts)
        extra['status'] = sol['status']
        extra['consistent'] = sol['consistent']
        extra['rank'] = sol['rank']
        extra['pivots'] = sol['pivots']
        extra['nullity'] = len(sol['nullspace'])
        extra['free_columns'] = sol['freeColumns']
        if sol['status'] == 'unique':
            result = _json_matrix(sol['solution'])
            result_latex = sol['solution'].to_latex()
            extra['solution'] = result
            extra['parametric'] = None
        elif sol['status'] == 'infinite':
            result = _json_matrix(sol['particular'])
            parametric = sol['parametric']
            result_latex = parametric['latex'] if parametric and parametric.get('latex') else sol['particular'].to_latex()
            extra['particular'] = _json_matrix(sol['particular'])
            extra['nullspace'] = [_json_matrix(v) for v in sol['nullspace']]
            extra['parametric'] = parametric
        else:
            result = None
            result_latex = None
            extra['parametric'] = None
        steps.extend(sol['steps'])
    elif op == 'nullspace':
        basis = nullspace(A, parse_opts)
        result = [_json_matrix(v) for v in basis]
        result_latex = ', '.join(v.to_latex() for v in basis) if basis else ''
        extra['nullity'] = len(basis)
        extra['basis_latex'] = [v.to_latex() for v in basis]
    elif op == 'charpoly':
        if A.rows != A.cols:
            raise _err('Characteristic polynomial requires a square matrix', 'not_square')
        cp = charpoly(A)
        result = cp['text']
        result_latex = cp['latex']
        extra['coefficients'] = [format_scalar(c) for c in cp['coefficients']]
        extra['degree'] = cp['degree']
        steps.append({'rule': 'Characteristic polynomial', 'detail': 'det(A − λI)', 'latex': cp['latex']})
    elif op == 'power':
        exp_raw = _first_present(args, ['exponent', 'power', 'n', 'k'])
        exponent = 2 if exp_raw is None else exp_raw
        if A.rows != A.cols:
            raise _err('Matrix power requires a square matrix', 'not_square')
        P = power(A, exponent)
        result = _json_matrix(P)
        result_latex = P.to_latex()
        if isinstance(exponent, (int, str)) and not isinstance(exponent, bool):
            extra['exponent'] = exponent
        else:
            extra['exponent'] = format_scalar(_ensure_scalar(exponent))
    else:
        raise _err(
            f"Unknown matrix operation '{op_raw}'. Try determinant, inverse, transpose, rank, rref, eigenvalues, eigenvectors, multiply, add, subtract, trace, adjugate, solve, nullspace, charpoly, power.",
            'unknown_operation',
        )

    if B is not None and op in ('multiply', 'add', 'subtract'):
        extra['second_matrix_latex'] = B.to_latex()

    out: Dict[str, Any] = {
        'ok': True,
        'tool': 'matrix_operations',
        'operation': op,
        'matrix_latex': A.to_latex(),
        'dimensions': [A.rows, A.cols],
        'result': result,
        'result_latex': result_latex,
        'steps': steps,
        'summary': _matrix_summary(op, scalar_value, result, extra, is_scalar_result),
    }
    if is_scalar_result:
        if isinstance(scalar_value, list):
            out['scalar'] = [format_scalar(v) for v in scalar_value]
            out['value'] = out['scalar']
            out['result_latex'] = ', '.join(scalar_to_latex(v) for v in scalar_value)
        else:
            out['scalar'] = format_scalar(scalar_value)
            out['value'] = out['scalar']
    if op == 'determinant':
        out['determinant'] = out['value']
    out.update(extra)
    return out


matrix_operations = matrix_operations_tool


def matrix_operations_safe(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return matrix_operations_tool(args)
    except MatrixError as e:
        return {'ok': False, 'tool': 'matrix_operations', 'error': e.message, 'code': e.code}
    except Exception as e:  # pragma: no cover - defensive boundary for UI glue
        return {'ok': False, 'tool': 'matrix_operations', 'error': str(e), 'code': 'matrix_error'}


_VECTOR_OP_ALIASES = {
    'dot': 'dot', 'dot_product': 'dot', 'scalar_product': 'dot',
    'cross': 'cross', 'cross_product': 'cross', 'vector_product': 'cross',
    'norm': 'norm', 'magnitude': 'norm', 'length': 'norm', 'abs': 'norm',
    'angle': 'angle', 'angle_between': 'angle',
    'unit': 'unit', 'unit_vector': 'unit', 'normalize': 'unit', 'normalise': 'unit',
    'projection': 'projection', 'proj': 'projection',
    'rejection': 'rejection',
    'distance': 'distance',
    'add': 'add', 'plus': 'add',
    'subtract': 'subtract', 'sub': 'subtract', 'minus': 'subtract',
    'scale': 'scale', 'scalar_multiply': 'scale', 'scalar': 'scale',
    'orthogonal': 'orthogonal', 'is_orthogonal': 'orthogonal',
    'parallel': 'parallel', 'is_parallel': 'parallel',
    'triple': 'triple', 'scalar_triple': 'triple', 'box': 'triple',
}


def vector_operations_tool(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """JSON-ready vector operation dispatcher."""
    args = args or {}
    op_raw = str(_first_present(args, ['operation', 'op', 'action']) or 'dot').strip().lower()
    op = _VECTOR_OP_ALIASES.get(op_raw, op_raw)
    raw_a = _first_present(args, ['a', 'u', 'vector_a', 'vectorA', 'v1', 'vector', 'x'])
    raw_b = _first_present(args, ['b', 'v', 'vector_b', 'vectorB', 'w', 'v2', 'y'])
    raw_c = _first_present(args, ['c', 'z', 'v3'])
    unit = args.get('unit', args.get('angleUnit', args.get('angle_unit', 'rad')))
    a = _as_vector(raw_a, 'first vector')
    is_vector_result = False
    scalar_result = None
    vector_result: Optional[List[Any]] = None
    result: Any = None
    result_latex: Any = None
    result_text: Any = None

    def need_b() -> List[Any]:
        if raw_b is None:
            raise _err(f'Operation "{op}" requires a second vector \'b\'', 'missing_argument')
        return _as_vector(raw_b, 'second vector')

    if op == 'dot':
        v = dot(a, need_b())
        scalar_result = v
        result = format_scalar(v)
        result_latex = scalar_to_latex(v)
        result_text = result
    elif op == 'cross':
        v = cross(a, need_b())
        is_vector_result = True
        vector_result = v
        result = [format_scalar(x) for x in v]
        result_latex = vector_to_matrix(v).to_latex()
        result_text = vector_to_text(v)
    elif op == 'norm':
        v = norm(a)
        scalar_result = v
        result = format_scalar(v)
        result_latex = scalar_to_latex(v)
        result_text = result
    elif op == 'angle':
        b = need_b()
        v = angle(a, b, unit)
        scalar_result = v
        rad_num = _approx_pair(angle(a, b, 'rad'))[0]
        result = format_scalar(v)
        result_latex = scalar_to_latex(v)
        result_text = result
        degrees = rad_num * 180 / math.pi
    elif op == 'unit':
        v = unit_vector(a)
        is_vector_result = True
        vector_result = v
        result = [format_scalar(x) for x in v]
        result_latex = vector_to_matrix(v).to_latex()
        result_text = vector_to_text(v)
    elif op == 'projection':
        v = projection(a, need_b())
        is_vector_result = True
        vector_result = v
        result = [format_scalar(x) for x in v]
        result_latex = vector_to_matrix(v).to_latex()
        result_text = vector_to_text(v)
    elif op == 'rejection':
        v = rejection(a, need_b())
        is_vector_result = True
        vector_result = v
        result = [format_scalar(x) for x in v]
        result_latex = vector_to_matrix(v).to_latex()
        result_text = vector_to_text(v)
    elif op == 'distance':
        v = distance(a, need_b())
        scalar_result = v
        result = format_scalar(v)
        result_latex = scalar_to_latex(v)
        result_text = result
    elif op == 'add':
        v = vector_add(a, need_b())
        is_vector_result = True
        vector_result = v
        result = [format_scalar(x) for x in v]
        result_latex = vector_to_matrix(v).to_latex()
        result_text = vector_to_text(v)
    elif op == 'subtract':
        v = vector_subtract(a, need_b())
        is_vector_result = True
        vector_result = v
        result = [format_scalar(x) for x in v]
        result_latex = vector_to_matrix(v).to_latex()
        result_text = vector_to_text(v)
    elif op == 'scale':
        k = _first_present(args, ['k', 'scalar', 's', 'factor'])
        if k is None:
            raise _err("Operation \"scale\" requires a scalar 'k'", 'missing_argument')
        v = vector_scale(a, k)
        is_vector_result = True
        vector_result = v
        result = [format_scalar(x) for x in v]
        result_latex = vector_to_matrix(v).to_latex()
        result_text = vector_to_text(v)
    elif op == 'orthogonal':
        v = are_orthogonal(a, need_b())
        scalar_result = v
        result = v
        result_latex = str(v).lower()
        result_text = str(v).lower()
    elif op == 'parallel':
        v = are_parallel(a, need_b())
        scalar_result = v
        result = v
        result_latex = str(v).lower()
        result_text = str(v).lower()
    elif op == 'triple':
        b = need_b()
        if raw_c is None:
            raise _err("Operation \"triple\" requires a third vector 'c'", 'missing_argument')
        v = scalar_triple(a, b, raw_c)
        scalar_result = v
        result = format_scalar(v)
        result_latex = scalar_to_latex(v)
        result_text = result
    else:
        raise _err(
            f"Unknown vector operation '{op_raw}'. Try dot, cross, norm, angle, unit, projection, rejection, distance, add, subtract, scale, orthogonal, parallel, triple.",
            'unknown_operation',
        )

    if is_vector_result:
        exact = all(is_exact_scalar(x) for x in (vector_result or []))
    elif isinstance(scalar_result, bool):
        exact = True
    elif op == 'angle':
        exact = isinstance(scalar_result, (Fraction, QComplex))
    else:
        exact = is_exact_scalar(scalar_result)

    out: Dict[str, Any] = {
        'ok': True,
        'tool': 'vector_operations',
        'operation': op,
        'dimensions': [len(a)],
        'result': result,
        'result_latex': result_latex,
        'text': result_text,
        'exact': exact,
        'steps': [],
        'summary': f'{op} = {result_text}',
    }
    if not is_vector_result:
        out['value'] = result
        out['scalar'] = result
    else:
        out['vector'] = result
    if op == 'angle':
        out['unit'] = unit
        out['radians'] = rad_num
        out['degrees'] = degrees
    return out


vector_operations = vector_operations_tool


def vector_operations_safe(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return vector_operations_tool(args)
    except MatrixError as e:
        return {'ok': False, 'tool': 'vector_operations', 'error': e.message, 'code': e.code}
    except Exception as e:  # pragma: no cover
        return {'ok': False, 'tool': 'vector_operations', 'error': str(e), 'code': 'matrix_error'}


def call_scalar_function(raw_name: str, args: Sequence[Any], opts: Optional[Dict[str, Any]] = None, tok: Optional[Dict[str, Any]] = None) -> Any:
    """Invoke a scalar function, turning math domain failures into MatrixError."""
    try:
        return _call_scalar_function_impl(raw_name, args, opts, tok)
    except MatrixError:
        raise
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        raise _err(str(exc) or 'Math domain error', 'domain_error') from None
