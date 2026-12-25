"""Offline scientific calculator engine for Formularly.

Pure-Python, standard-library-only evaluation engine used by the HTTP API and
MCP server.  It evaluates natural mathematical text (plain, Unicode or a
practical LaTeX subset) over exact rational, Gaussian-rational and symbolic
values, falling back to floating point and complex arithmetic when needed.

Public entry points
-------------------
``calculate(expression, **options)``
    JSON-ready result envelope; never raises for bad input.
``evaluate(expression, **options)``
    Internal calculator value; raises :class:`CalculatorError`.
``Calculator``
    Stateful session with variables, user functions, ``Ans`` and history.
``convert_query(text)``
    Unit conversion queries such as ``"60 mph to m/s"``.
``regression_report(kind, xs, ys)``
    Regression coefficients, correlation and residuals.
``tool_calculate(arguments)``
    MCP/HTTP tool handler returning the same envelope as other tools.
``TOOL_SPEC``
    MCP tool schema for the ``calculate`` tool.
"""
from __future__ import annotations

import cmath
import math
import random as _random
import re
import sys
import time
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
from fractions import Fraction
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    'CalculatorError', 'Calculator', 'calculate', 'evaluate', 'convert_query',
    'parse_unit', 'convert_unit', 'regression_report', 'tool_calculate',
    'TOOL_SPEC', 'Gaussian', 'SymExpr', 'Matrix', 'Quantity', 'Unit',
]

MAX_INPUT_CHARS = 12000

# Exact integer results can legitimately exceed Python's default 4300-digit
# int<->str conversion guard (for example 2000! or 10^5000).
try:  # Python 3.11+
    sys.set_int_max_str_digits(100000)
except AttributeError:  # pragma: no cover - older Python
    pass
DEFAULT_PRECISION = 12
ANGLE_MODES = ('rad', 'deg', 'grad')
NUMBER_FORMATS = ('normal', 'scientific', 'engineering')
EXACT_MODES = ('auto', 'exact', 'fraction', 'decimal')


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class CalculatorError(Exception):
    """Error raised by the calculator engine.

    ``position`` is a zero-based character offset into the original input and
    ``length`` is the span of the offending text (both are ``None`` when an
    error is not tied to a position).
    """

    def __init__(self, message: str, code: str = 'evaluation_error',
                 position: Optional[int] = None, length: Optional[int] = None):
        super().__init__(message)
        self.message = str(message)
        self.code = code
        self.position = position
        self.length = 1 if length is None else max(1, int(length))

    def to_dict(self) -> Dict[str, Any]:
        return {'code': self.code, 'message': self.message,
                'position': self.position, 'length': self.length}

    def with_position(self, position: int, length: Optional[int] = None) -> 'CalculatorError':
        if self.position is None:
            self.position = position
            if length is not None:
                self.length = max(1, int(length))
        return self


class _NotExact(Exception):
    """Internal signal: an operation has no compact exact representation."""


# ---------------------------------------------------------------------------
# Integer helpers (squarefree reduction, perfect powers, factorization)
# ---------------------------------------------------------------------------

def _is_probable_prime(n: int) -> bool:
    if n < 2:
        return False
    small = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)
    for p in small:
        if n == p:
            return True
        if n % p == 0:
            return False
    d = n - 1
    s = 0
    while d % 2 == 0:
        s += 1
        d //= 2
    for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47):
        if a % n == 0:
            continue
        x = pow(a, d, n)
        if x == 1 or x == n - 1:
            continue
        for _ in range(s - 1):
            x = (x * x) % n
            if x == n - 1:
                break
        else:
            return False
    return True


def _pollard_rho(n: int) -> int:
    if n % 2 == 0:
        return 2
    c = 1
    while True:
        x = 2
        y = 2
        d = 1
        while d == 1:
            x = (x * x + c) % n
            y = (y * y + c) % n
            y = (y * y + c) % n
            d = math.gcd(abs(x - y), n)
        if d != n:
            return d
        c += 1


def _factor_rec(n: int, out: List[int]) -> None:
    if n == 1:
        return
    if _is_probable_prime(n):
        out.append(n)
        return
    d = _pollard_rho(n)
    _factor_rec(d, out)
    _factor_rec(n // d, out)


def _factorize(n: int) -> Dict[int, int]:
    """Return the prime factorization of a positive integer."""
    factors: List[int] = []
    m = int(n)
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71, 73, 79, 83, 89, 97):
        while m % p == 0:
            factors.append(p)
            m //= p
    if m > 1:
        _factor_rec(m, factors)
    counts: Dict[int, int] = {}
    for p in factors:
        counts[p] = counts.get(p, 0) + 1
    return counts


def _squarefree_split(n: int) -> Tuple[int, int]:
    """Write positive ``n`` as ``s**2 * r`` with ``r`` squarefree."""
    n = int(n)
    if n <= 0:
        raise ValueError('squarefree_split expects a positive integer')
    if n == 1:
        return 1, 1
    root = math.isqrt(n)
    if root * root == n:
        return root, 1
    counts = _factorize(n)
    s = 1
    r = 1
    for p, e in counts.items():
        s *= p ** (e // 2)
        if e % 2:
            r *= p
    return s, r


def _integer_nth_root_floor(n: int, k: int) -> int:
    """Largest integer ``x`` with ``x**k <= n`` for ``n >= 0`` and ``k >= 1``."""
    n = int(n)
    if k <= 0:
        raise ValueError('root index must be positive')
    if n < 2 or k == 1:
        return n
    if k == 2:
        return math.isqrt(n)
    if k >= n.bit_length() + 1:
        return 1
    lo, hi = 1, 1 << ((n.bit_length() + k - 1) // k)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if mid ** k <= n:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _perfect_nth_root(n: int, k: int) -> Optional[int]:
    if n < 0:
        return None
    r = _integer_nth_root_floor(n, k)
    return r if r ** k == n else None


# ---------------------------------------------------------------------------
# Exact values: Gaussian rationals and symbolic surds/constants
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Gaussian:
    """Exact complex number ``re + im*i`` with rational components."""
    re: Fraction
    im: Fraction

    def __post_init__(self):
        object.__setattr__(self, 're', Fraction(self.re))
        object.__setattr__(self, 'im', Fraction(self.im))

    @property
    def is_real(self) -> bool:
        return self.im == 0

    def __complex__(self) -> complex:
        return complex(float(self.re), float(self.im))

    def __repr__(self) -> str:
        return f'Gaussian({self.re!r}, {self.im!r})'


_SQRT_KEYS = 'sqrt'


def _basis_sort(key: Tuple) -> Tuple:
    return (key[0], key[1] if len(key) > 1 else 0)


class SymExpr:
    """Canonical sum of monomials over Q with pi, e, i and square roots.

    Terms are stored as ``((basis, coefficient), ...)`` where ``basis`` is a
    sorted tuple of ``(key, exponent)`` pairs.  ``key`` is one of ``('pi',)``,
    ``('e',)``, ``('i',)`` or ``('sqrt', d)`` for squarefree ``d``.
    """

    __slots__ = ('terms',)

    def __init__(self, terms: Sequence[Tuple[Tuple, Fraction]]):
        self.terms = tuple(terms)

    @property
    def terms_dict(self) -> Dict[Tuple, Fraction]:
        return dict(self.terms)

    def is_zero(self) -> bool:
        return not self.terms

    def is_rational(self) -> bool:
        return len(self.terms) == 1 and self.terms[0][0] == ()

    def rational_value(self) -> Optional[Fraction]:
        if self.is_rational():
            return self.terms[0][1]
        return None

    def __repr__(self) -> str:
        return f'SymExpr({self.terms!r})'

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SymExpr) and self.terms == other.terms

    def __hash__(self) -> int:
        return hash(self.terms)


def _basis_mul(b1: Tuple, b2: Tuple) -> Tuple[Fraction, Tuple]:
    """Multiply two canonical bases; returns (rational coefficient, basis)."""
    exps: Dict[Tuple, Fraction] = {}
    for basis in (b1, b2):
        for key, e in basis:
            exps[key] = exps.get(key, Fraction(0)) + e
    return _normalize_exponents(exps)


def _normalize_exponents(exps: Dict[Tuple, Fraction]) -> Tuple[Fraction, Tuple]:
    coeff = Fraction(1)
    rad = Fraction(1)
    has_rad = False
    clean: Dict[Tuple, Fraction] = {}
    for key, e in exps.items():
        if e == 0:
            continue
        kind = key[0]
        if kind == 'sqrt':
            if e.denominator != 1:
                raise _NotExact('fractional root exponent')
            rad *= Fraction(key[1]) ** int(e)
            has_rad = True
        elif kind == 'i':
            if e.denominator != 1:
                raise _NotExact('fractional power of i')
            r = int(e) % 4
            if r == 2:
                coeff *= -1
            elif r == 3:
                coeff *= -1
                clean[key] = Fraction(1)
            elif r == 1:
                clean[key] = Fraction(1)
        elif kind in ('pi', 'e'):
            clean[key] = e
        else:
            raise _NotExact('unsupported symbolic base')
    if has_rad:
        p, q = rad.numerator, rad.denominator
        n = p * q
        s, r = _squarefree_split(n)
        coeff *= Fraction(s, q)
        if r > 1:
            clean[('sqrt', r)] = Fraction(1)
    basis = tuple(sorted(((k, v) for k, v in clean.items() if v != 0),
                         key=lambda kv: _basis_sort(kv[0])))
    return coeff, basis


def _sym_from_terms_dict(terms: Dict[Tuple, Fraction]) -> Any:
    clean = {b: c for b, c in terms.items() if c != 0}
    if not clean:
        return Fraction(0)
    if len(clean) == 1 and () in clean:
        return clean[()]
    # Collapse pure Gaussian terms to Gaussian
    gaussian_ok = True
    re_part = clean.get((), Fraction(0))
    im_part = Fraction(0)
    i_basis = ((('i',), Fraction(1)),)
    for basis, c in clean.items():
        if basis == ():
            continue
        if basis == i_basis:
            im_part = c
        else:
            gaussian_ok = False
            break
    if gaussian_ok:
        if im_part == 0:
            return re_part
        return Gaussian(re_part, im_part)
    ordered = tuple(sorted(clean.items(), key=lambda kv: kv[0]))
    return SymExpr(ordered)


def _sym_terms(v: Any) -> Dict[Tuple, Fraction]:
    if isinstance(v, bool):
        raise _NotExact('boolean')
    if isinstance(v, int):
        v = Fraction(v)
    if isinstance(v, Fraction):
        return {(): v} if v != 0 else {}
    if isinstance(v, Gaussian):
        out: Dict[Tuple, Fraction] = {}
        if v.re != 0:
            out[()] = v.re
        if v.im != 0:
            out[((('i',), Fraction(1)),)] = v.im
        return out
    if isinstance(v, SymExpr):
        return dict(v.terms)
    raise _NotExact(f'not an exact scalar: {type(v).__name__}')


def _exact_add(a: Any, b: Any) -> Any:
    ta = _sym_terms(a)
    tb = _sym_terms(b)
    for basis, c in tb.items():
        nc = ta.get(basis, Fraction(0)) + c
        if nc:
            ta[basis] = nc
        else:
            ta.pop(basis, None)
    return _sym_from_terms_dict(ta)


def _exact_neg(a: Any) -> Any:
    if isinstance(a, int):
        a = Fraction(a)
    if isinstance(a, Fraction):
        return -a
    if isinstance(a, Gaussian):
        return Gaussian(-a.re, -a.im)
    if isinstance(a, SymExpr):
        return _sym_from_terms_dict({b: -c for b, c in a.terms})
    raise _NotExact('negation')


def _exact_mul(a: Any, b: Any) -> Any:
    ta = _sym_terms(a)
    tb = _sym_terms(b)
    if not ta or not tb:
        return Fraction(0)
    if len(ta) * len(tb) > 20000:
        raise _NotExact('expression too large')
    out: Dict[Tuple, Fraction] = {}
    for b1, c1 in ta.items():
        for b2, c2 in tb.items():
            c, basis = _basis_mul(b1, b2)
            c *= c1 * c2
            if c:
                nc = out.get(basis, Fraction(0)) + c
                if nc:
                    out[basis] = nc
                else:
                    out.pop(basis, None)
    if len(out) > 5000:
        raise _NotExact('expression too large')
    return _sym_from_terms_dict(out)


def _exact_inverse(a: Any) -> Any:
    if isinstance(a, int):
        a = Fraction(a)
    if isinstance(a, Fraction):
        if a == 0:
            raise ZeroDivisionError
        return Fraction(1, 1) / a
    if isinstance(a, Gaussian):
        denom = a.re * a.re + a.im * a.im
        if denom == 0:
            raise ZeroDivisionError
        return Gaussian(a.re / denom, -a.im / denom)
    if isinstance(a, SymExpr):
        terms = dict(a.terms)
        if len(terms) != 1:
            raise _NotExact('reciprocal of a sum')
        basis, c = next(iter(terms.items()))
        if c == 0:
            raise ZeroDivisionError
        exps = {k: -e for k, e in basis}
        coeff2, basis2 = _normalize_exponents(exps)
        return _sym_from_terms_dict({basis2: (Fraction(1) / c) * coeff2})
    raise _NotExact('reciprocal')


def _exact_div(a: Any, b: Any) -> Any:
    if isinstance(b, int):
        b = Fraction(b)
    if isinstance(b, Fraction):
        if b == 0:
            raise ZeroDivisionError
        return _exact_mul(a, Fraction(1, 1) / b)
    if isinstance(b, Gaussian):
        if b.re == 0 and b.im == 0:
            raise ZeroDivisionError
        denom = b.re * b.re + b.im * b.im
        conj = Gaussian(b.re, -b.im)
        numerator = _exact_mul(a, conj)
        return _exact_div(numerator, denom)
    try:
        inv = _exact_inverse(b)
        return _exact_mul(a, inv)
    except _NotExact:
        pass
    # Rationalise a two-term denominator a +/- b using its conjugate.
    tb = _sym_terms(b)
    if len(tb) == 2:
        items = list(tb.items())
        conjugate = {items[0][0]: items[0][1], items[1][0]: -items[1][1]}
        conj_val = _sym_from_terms_dict(conjugate)
        product = _exact_mul(b, conj_val)
        if isinstance(product, Fraction) and product != 0:
            return _exact_div(_exact_mul(a, conj_val), product)
    raise _NotExact('division of symbolic expressions')


def _exact_pow_int(a: Any, n: int) -> Any:
    if abs(int(n)) > 20000:
        raise CalculatorError('Exponent is too large (maximum 20000)', 'domain_error')
    if n == 0:
        return Fraction(1)
    if isinstance(a, int):
        a = Fraction(a)
    if isinstance(a, Fraction):
        if a == 0 and n < 0:
            raise ZeroDivisionError
        return Fraction(a.numerator ** n, a.denominator ** n) if n > 0 else Fraction(a.denominator ** (-n), a.numerator ** (-n))
    if isinstance(a, Gaussian):
        if n < 0:
            return _exact_pow_int(_exact_inverse(a), -n)
        result: Any = Fraction(1)
        base: Any = a
        k = n
        while k:
            if k & 1:
                result = _exact_mul(result, base)
            k >>= 1
            if k:
                base = _exact_mul(base, base)
        return result
    if isinstance(a, SymExpr):
        if n < 0:
            return _exact_pow_int(_exact_inverse(a), -n)
        terms = dict(a.terms)
        if len(terms) == 1:
            basis, c = next(iter(terms.items()))
            new_c = c ** n
            exps = {k: e * n for k, e in basis}
            coeff2, basis2 = _normalize_exponents(exps)
            return _sym_from_terms_dict({basis2: new_c * coeff2})
        result = Fraction(1)
        base_expr = a
        k = n
        while k:
            if k & 1:
                result = _exact_mul(result, base_expr)
            k >>= 1
            if k:
                base_expr = _exact_mul(base_expr, base_expr)
        return result
    raise _NotExact('power')


def _sym_sqrt_fraction(f: Fraction) -> Any:
    """Exact principal square root of a non-negative rational."""
    f = Fraction(f)
    if f < 0:
        raise _NotExact('sqrt of negative')
    if f == 0:
        return Fraction(0)
    p, q = f.numerator, f.denominator
    n = p * q
    s, r = _squarefree_split(n)
    coeff = Fraction(s, q)
    if r == 1:
        return coeff
    return _sym_from_terms_dict({((('sqrt', r), Fraction(1)),): coeff})


def _exact_sqrt_gaussian(z: Gaussian) -> Any:
    """Exact square root of a Gaussian rational when one exists."""
    if z.im == 0:
        if z.re >= 0:
            return _sym_sqrt_fraction(z.re)
        if z.re == 0:
            return Gaussian(Fraction(0), Fraction(0))
        root = _sym_sqrt_fraction(-z.re)
        return _multiply_by_i(root)
    norm_sq = z.re * z.re + z.im * z.im
    # If the norm is a rational square the square root is Gaussian rational.
    p, q = norm_sq.numerator, norm_sq.denominator
    sp, sq = math.isqrt(p), math.isqrt(q)
    if sp * sp != p or sq * sq != q:
        raise _NotExact('gaussian sqrt is irrational')
    r = Fraction(sp, sq)
    a = (r + z.re) / 2
    b = (r - z.re) / 2
    # a and b must be rational squares
    pa, qa = a.numerator, a.denominator
    pb, qb = b.numerator, b.denominator
    if a < 0 or b < 0:
        raise _NotExact('gaussian sqrt not rational')
    sa, sqa = math.isqrt(pa), math.isqrt(qa)
    sb, sqb = math.isqrt(pb), math.isqrt(qb)
    if sa * sa != pa or sqa * sqa != qa or sb * sb != pb or sqb * sqb != qb:
        raise _NotExact('gaussian sqrt not rational')
    p_re = Fraction(sa, sqa)
    q_im = Fraction(sb, sqb)
    if z.im < 0:
        q_im = -q_im
    if p_re == 0 and q_im == 0:
        return Fraction(0)
    return Gaussian(p_re, q_im)


def _multiply_by_i(v: Any) -> Any:
    if isinstance(v, int):
        v = Fraction(v)
    if isinstance(v, Fraction):
        if v == 0:
            return Fraction(0)
        return Gaussian(Fraction(0), v)
    if isinstance(v, Gaussian):
        return Gaussian(-v.im, v.re)
    if isinstance(v, SymExpr):
        return _exact_mul(v, Gaussian(Fraction(0), Fraction(1)))
    if isinstance(v, complex):
        return 1j * v
    if isinstance(v, float):
        return complex(0.0, v)
    raise _NotExact('multiply by i')


def _exact_sqrt_value(v: Any) -> Any:
    if isinstance(v, int):
        v = Fraction(v)
    if isinstance(v, Fraction):
        if v < 0:
            raise _NotExact('sqrt of negative')
        return _sym_sqrt_fraction(v)
    if isinstance(v, Gaussian):
        return _exact_sqrt_gaussian(v)
    if isinstance(v, SymExpr):
        terms = dict(v.terms)
        if len(terms) != 1:
            raise _NotExact('sqrt of sum')
        basis, c = next(iter(terms.items()))
        if c <= 0:
            raise _NotExact('sqrt of non-positive symbolic coefficient')
        new_exps: Dict[Tuple, Fraction] = {}
        rational_factor = Fraction(1)
        for key, e in basis:
            if key[0] == 'sqrt':
                if e.denominator != 1 or int(e) % 2 != 0:
                    raise _NotExact('nested radical')
                rational_factor *= Fraction(key[1]) ** (int(e) // 2)
            elif key[0] == 'i':
                raise _NotExact('sqrt of i')
            else:
                new_exps[key] = e / 2
        c2 = c * rational_factor
        root_c = _sym_sqrt_fraction(c2)
        coeff, root_basis = _normalize_exponents(new_exps)
        if isinstance(root_c, Fraction):
            value = _sym_from_terms_dict({root_basis: root_c * coeff})
            return value
        # root_c is a symbolic square root term; multiply it by the halved basis
        return _exact_mul(root_c, _sym_from_terms_dict({root_basis: coeff}))
    raise _NotExact('sqrt')


def _is_exact(v: Any) -> bool:
    return isinstance(v, (int, Fraction, Gaussian, SymExpr))


def _is_zero(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return v == 0
    if isinstance(v, Fraction):
        return v == 0
    if isinstance(v, Gaussian):
        return v.re == 0 and v.im == 0
    if isinstance(v, SymExpr):
        return not v.terms
    if isinstance(v, (float, complex)):
        return v == 0
    return False


def _to_complex(v: Any) -> complex:
    if isinstance(v, bool):
        raise CalculatorError('Expected a number, got a boolean', 'invalid_arguments')
    if isinstance(v, int):
        return complex(v, 0.0)
    if isinstance(v, Fraction):
        try:
            return complex(float(v), 0.0)
        except OverflowError:
            return complex(math.copysign(math.inf, v.numerator), 0.0)
    if isinstance(v, Gaussian):
        try:
            return complex(float(v.re), float(v.im))
        except OverflowError:
            return complex(math.copysign(math.inf, v.re.numerator), math.copysign(math.inf, v.im.numerator))
    if isinstance(v, SymExpr):
        return _sym_approx(v)
    if isinstance(v, complex):
        return v
    if isinstance(v, float):
        return complex(v, 0.0)
    if isinstance(v, Quantity):
        return complex(v.base_value(), 0.0)
    raise CalculatorError(f'Expected a number, got {type(v).__name__}', 'invalid_arguments')


def _to_float(v: Any) -> float:
    z = _to_complex(v)
    if z.imag != 0 and abs(z.imag) > 0:
        raise CalculatorError('Expected a real number', 'invalid_arguments')
    return z.real


def _sym_approx(s: SymExpr) -> complex:
    total: Any = 0
    is_complex = False
    for basis, coeff in s.terms:
        val: Any = float(coeff)
        for key, e in basis:
            ef = float(e)
            if key[0] == 'pi':
                val *= math.pi ** ef
            elif key[0] == 'e':
                val *= math.e ** ef
            elif key[0] == 'i':
                is_complex = True
                val *= 1j ** int(e)
            elif key[0] == 'sqrt':
                try:
                    val *= float(key[1]) ** (ef / 2.0)
                except OverflowError:
                    val *= math.inf
        total += val
    if not is_complex:
        try:
            return complex(float(total), 0.0)
        except OverflowError:
            return complex(math.copysign(math.inf, float(total)), 0.0)
    try:
        return complex(total)
    except OverflowError:
        return complex(math.inf, math.inf)


def _clean_numeric(z: Any) -> Any:
    if isinstance(z, complex):
        if z.imag == 0:
            return float(z.real)
        return z
    return float(z)


def _exact_equal(a: Any, b: Any) -> bool:
    if isinstance(a, int):
        a = Fraction(a)
    if isinstance(b, int):
        b = Fraction(b)
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        return a == b
    if isinstance(a, (Fraction, Gaussian)) and isinstance(b, (Fraction, Gaussian)):
        ga = a if isinstance(a, Gaussian) else Gaussian(a, Fraction(0))
        gb = b if isinstance(b, Gaussian) else Gaussian(b, Fraction(0))
        return ga == gb
    if isinstance(a, SymExpr) or isinstance(b, SymExpr):
        try:
            return _sym_terms(a) == _sym_terms(b)
        except _NotExact:
            return False
    return False


# ---------------------------------------------------------------------------
# Units and quantities (registry aligned with equation_editor/units.py)
# ---------------------------------------------------------------------------

DIMS_NAMES = {'L': 'length', 'M': 'mass', 'T': 'time', 'I': 'electric current',
              'Θ': 'temperature', 'N': 'amount', 'J': 'luminous intensity',
              'B': 'information', 'A': 'angle'}


def _d(**kw) -> Dict[str, int]:
    return {k: v for k, v in kw.items() if v}


@dataclass(frozen=True)
class Unit:
    name: str
    factor: float
    dims: Dict[str, int]
    offset: float = 0.0  # value_in_base = value * factor + offset
    kind: str = 'linear'


UNITS: Dict[str, Unit] = {}


def _u(names, factor, dims, offset=0.0, kind='linear'):
    unit = Unit(names[0], factor, dims, offset, kind)
    for n in names:
        UNITS[n] = unit

_u(['1', 'one', 'ratio'], 1.0, {}, offset=0.0, kind='linear')
_u(['%', 'percent', 'pct'], 0.01, {}, offset=0.0, kind='linear')
_u(['‰', 'permille'], 0.001, {}, offset=0.0, kind='linear')
_u(['ppm'], 1e-06, {}, offset=0.0, kind='linear')
_u(['ppb'], 1e-09, {}, offset=0.0, kind='linear')
_u(['sr', 'steradian', 'steradians'], 1.0, {}, offset=0.0, kind='linear')
_u(['m', 'meter', 'meters', 'metre', 'metres'], 1.0, {'L': 1}, offset=0.0, kind='linear')
_u(['in', 'inch', 'inches', '"'], 0.0254, {'L': 1}, offset=0.0, kind='linear')
_u(['ft', 'foot', 'feet', "'"], 0.3048, {'L': 1}, offset=0.0, kind='linear')
_u(['yd', 'yard', 'yards'], 0.9144, {'L': 1}, offset=0.0, kind='linear')
_u(['mi', 'mile', 'miles'], 1609.344, {'L': 1}, offset=0.0, kind='linear')
_u(['nmi', 'nauticalmile', 'nautical mile', 'nautical miles'], 1852.0, {'L': 1}, offset=0.0, kind='linear')
_u(['Å', 'angstrom', 'angstroms', 'A_ang'], 1e-10, {'L': 1}, offset=0.0, kind='linear')
_u(['au', 'astronomicalunit', 'astronomical unit', 'astronomical units', 'AU'], 149597870700.0, {'L': 1}, offset=0.0, kind='linear')
_u(['ly', 'lightyear', 'light year', 'light years'], 9460730472580800.0, {'L': 1}, offset=0.0, kind='linear')
_u(['pc', 'parsec', 'parsecs'], 3.085677581491367e+16, {'L': 1}, offset=0.0, kind='linear')
_u(['fm', 'fermi', 'fermis'], 1e-15, {'L': 1}, offset=0.0, kind='linear')
_u(['mil', 'mils', 'thou'], 2.54e-05, {'L': 1}, offset=0.0, kind='linear')
_u(['kg', 'kilogram', 'kilograms'], 1.0, {'M': 1}, offset=0.0, kind='linear')
_u(['g', 'gram', 'grams'], 0.001, {'M': 1}, offset=0.0, kind='linear')
_u(['lb', 'lbs', 'pound', 'pounds'], 0.45359237, {'M': 1}, offset=0.0, kind='linear')
_u(['oz', 'ounce', 'ounces'], 0.028349523125, {'M': 1}, offset=0.0, kind='linear')
_u(['st', 'stone', 'stones'], 6.35029318, {'M': 1}, offset=0.0, kind='linear')
_u(['t', 'tonne', 'tonnes', 'metric ton', 'metric tons'], 1000.0, {'M': 1}, offset=0.0, kind='linear')
_u(['ton', 'short ton', 'short tons'], 907.18474, {'M': 1}, offset=0.0, kind='linear')
_u(['longton', 'long ton', 'long tons'], 1016.0469088, {'M': 1}, offset=0.0, kind='linear')
_u(['ct', 'carat', 'carats'], 0.0002, {'M': 1}, offset=0.0, kind='linear')
_u(['u', 'amu', 'dalton', 'daltons', 'Da', 'atomic mass unit', 'atomic mass units'], 1.66053906892e-27, {'M': 1}, offset=0.0, kind='linear')
_u(['slug', 'slugs'], 14.593902937206364, {'M': 1}, offset=0.0, kind='linear')
_u(['gr', 'grain', 'grains'], 6.479891e-05, {'M': 1}, offset=0.0, kind='linear')
_u(['s', 'sec', 'second', 'seconds'], 1.0, {'T': 1}, offset=0.0, kind='linear')
_u(['min', 'minute', 'minutes'], 60.0, {'T': 1}, offset=0.0, kind='linear')
_u(['h', 'hr', 'hour', 'hours'], 3600.0, {'T': 1}, offset=0.0, kind='linear')
_u(['d', 'day', 'days'], 86400.0, {'T': 1}, offset=0.0, kind='linear')
_u(['week', 'weeks', 'wk'], 604800.0, {'T': 1}, offset=0.0, kind='linear')
_u(['year', 'years', 'yr'], 31557600.0, {'T': 1}, offset=0.0, kind='linear')
_u(['month', 'months', 'mo'], 2629800.0, {'T': 1}, offset=0.0, kind='linear')
_u(['A', 'amp', 'amps', 'ampere', 'amperes'], 1.0, {'I': 1}, offset=0.0, kind='linear')
_u(['C', 'coulomb', 'coulombs'], 1.0, {'I': 1, 'T': 1}, offset=0.0, kind='linear')
_u(['Ah', 'amp hour', 'amp-hour', 'amp hours'], 3600.0, {'I': 1, 'T': 1}, offset=0.0, kind='linear')
_u(['mAh'], 3.6, {'I': 1, 'T': 1}, offset=0.0, kind='linear')
_u(['V', 'volt', 'volts'], 1.0, {'I': -1, 'L': 2, 'M': 1, 'T': -3}, offset=0.0, kind='linear')
_u(['Ω', 'ohm', 'ohms', 'Ohm', 'Ohms'], 1.0, {'I': -2, 'L': 2, 'M': 1, 'T': -3}, offset=0.0, kind='linear')
_u(['S', 'siemens'], 1.0, {'I': 2, 'L': -2, 'M': -1, 'T': 3}, offset=0.0, kind='linear')
_u(['F', 'farad', 'farads'], 1.0, {'I': 2, 'L': -2, 'M': -1, 'T': 4}, offset=0.0, kind='linear')
_u(['H', 'henry', 'henries'], 1.0, {'I': -2, 'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['Wb', 'weber', 'webers'], 1.0, {'I': -1, 'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['T', 'tesla', 'teslas'], 1.0, {'I': -1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['G', 'gauss'], 0.0001, {'I': -1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['K', 'kelvin', 'kelvins'], 1.0, {'Θ': 1}, offset=0.0, kind='temp')
_u(['°C', '℃', 'celsius', 'degree celsius', 'degrees celsius', 'degC', 'Celsius'], 1.0, {'Θ': 1}, offset=273.15, kind='temp')
_u(['°F', '℉', 'fahrenheit', 'degree fahrenheit', 'degrees fahrenheit', 'degF', 'Fahrenheit'], 0.5555555555555556, {'Θ': 1}, offset=255.37222222222223, kind='temp')
_u(['°R', 'R', 'rankine', 'degree rankine', 'degrees rankine', 'degR', 'Rankine'], 0.5555555555555556, {'Θ': 1}, offset=0.0, kind='temp')
_u(['Δ°C', 'delta°C', 'deltaC', 'ΔC', 'degC_delta'], 1.0, {'Θ': 1}, offset=0.0, kind='tempDiff')
_u(['Δ°F', 'delta°F', 'deltaF', 'ΔF', 'degF_delta'], 0.5555555555555556, {'Θ': 1}, offset=0.0, kind='tempDiff')
_u(['ΔK', 'deltaK', 'K_delta'], 1.0, {'Θ': 1}, offset=0.0, kind='tempDiff')
_u(['mol', 'mole', 'moles'], 1.0, {'N': 1}, offset=0.0, kind='linear')
_u(['kmol'], 1000.0, {'N': 1}, offset=0.0, kind='linear')
_u(['cd', 'candela', 'candelas'], 1.0, {'J': 1}, offset=0.0, kind='linear')
_u(['rad', 'radian', 'radians'], 1.0, {'A': 1}, offset=0.0, kind='linear')
_u(['°', 'deg', 'degree', 'degrees'], 0.017453292519943295, {'A': 1}, offset=0.0, kind='linear')
_u(['arcmin', 'arcminute', 'arcminutes', '′'], 0.0002908882086657216, {'A': 1}, offset=0.0, kind='linear')
_u(['arcsec', 'arcsecond', 'arcseconds', '″'], 4.84813681109536e-06, {'A': 1}, offset=0.0, kind='linear')
_u(['rev', 'revolution', 'revolutions', 'turn', 'turns'], 6.283185307179586, {'A': 1}, offset=0.0, kind='linear')
_u(['grad', 'gradian', 'gradians', 'gon'], 0.015707963267948967, {'A': 1}, offset=0.0, kind='linear')
_u(['bit', 'bits', 'b'], 1.0, {'B': 1}, offset=0.0, kind='linear')
_u(['byte', 'bytes', 'B'], 8.0, {'B': 1}, offset=0.0, kind='linear')
_u(['kB', 'KB', 'kilobyte', 'kilobytes'], 8000.0, {'B': 1}, offset=0.0, kind='linear')
_u(['MB', 'megabyte', 'megabytes'], 8000000.0, {'B': 1}, offset=0.0, kind='linear')
_u(['GB', 'gigabyte', 'gigabytes'], 8000000000.0, {'B': 1}, offset=0.0, kind='linear')
_u(['TB', 'terabyte', 'terabytes'], 8000000000000.0, {'B': 1}, offset=0.0, kind='linear')
_u(['KiB', 'kibibyte', 'kibibytes'], 8192.0, {'B': 1}, offset=0.0, kind='linear')
_u(['MiB', 'mebibyte', 'mebibytes'], 8388608.0, {'B': 1}, offset=0.0, kind='linear')
_u(['GiB', 'gibibyte', 'gibibytes'], 8589934592.0, {'B': 1}, offset=0.0, kind='linear')
_u(['TiB', 'tebibyte', 'tebibytes'], 8796093022208.0, {'B': 1}, offset=0.0, kind='linear')
_u(['ha', 'hectare', 'hectares'], 10000.0, {'L': 2}, offset=0.0, kind='linear')
_u(['acre', 'acres'], 4046.8564224, {'L': 2}, offset=0.0, kind='linear')
_u(['sqm', 'sq m'], 1.0, {'L': 2}, offset=0.0, kind='linear')
_u(['sqft'], 0.09290304, {'L': 2}, offset=0.0, kind='linear')
_u(['sqin'], 0.00064516, {'L': 2}, offset=0.0, kind='linear')
_u(['sqmi'], 2589988.110336, {'L': 2}, offset=0.0, kind='linear')
_u(['L', 'l', 'liter', 'liters', 'litre', 'litres'], 0.001, {'L': 3}, offset=0.0, kind='linear')
_u(['cbm'], 1.0, {'L': 3}, offset=0.0, kind='linear')
_u(['cc'], 1e-06, {'L': 3}, offset=0.0, kind='linear')
_u(['cuft', 'ft3', 'cu ft'], 0.028316846592, {'L': 3}, offset=0.0, kind='linear')
_u(['cuin', 'in3', 'cu in'], 1.6387064e-05, {'L': 3}, offset=0.0, kind='linear')
_u(['gal', 'gallon', 'gallons', 'US gallon', 'US gallons', 'usgal'], 0.003785411784, {'L': 3}, offset=0.0, kind='linear')
_u(['qt', 'quart', 'quarts'], 0.000946352946, {'L': 3}, offset=0.0, kind='linear')
_u(['pt', 'pint', 'pints'], 0.000473176473, {'L': 3}, offset=0.0, kind='linear')
_u(['cup', 'cups'], 0.0002365882365, {'L': 3}, offset=0.0, kind='linear')
_u(['floz', 'fl oz', 'fl. oz.', 'fluid ounce', 'fluid ounces'], 2.95735295625e-05, {'L': 3}, offset=0.0, kind='linear')
_u(['tbsp', 'tablespoon', 'tablespoons'], 1.478676478125e-05, {'L': 3}, offset=0.0, kind='linear')
_u(['tsp', 'teaspoon', 'teaspoons'], 4.92892159375e-06, {'L': 3}, offset=0.0, kind='linear')
_u(['impgal', 'imperial gallon', 'imperial gallons'], 0.00454609, {'L': 3}, offset=0.0, kind='linear')
_u(['N', 'newton', 'newtons'], 1.0, {'L': 1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['J', 'joule', 'joules'], 1.0, {'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['erg', 'ergs'], 1e-07, {'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['cal', 'calorie', 'calories'], 4.184, {'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['kcal', 'Cal', 'kilocalorie', 'kilocalories'], 4184.0, {'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['eV', 'electronvolt', 'electronvolts'], 1.602176634e-19, {'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['Wh', 'watt hour', 'watt-hour', 'watt hours'], 3600.0, {'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['BTU', 'btu'], 1055.05585262, {'L': 2, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['W', 'watt', 'watts'], 1.0, {'L': 2, 'M': 1, 'T': -3}, offset=0.0, kind='linear')
_u(['hp', 'horsepower'], 745.6998715822702, {'L': 2, 'M': 1, 'T': -3}, offset=0.0, kind='linear')
_u(['Pa', 'pascal', 'pascals'], 1.0, {'L': -1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['bar', 'bars'], 100000.0, {'L': -1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['atm', 'atmosphere', 'atmospheres'], 101325.0, {'L': -1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['torr', 'Torr', 'mmHg'], 133.32236842105263, {'L': -1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['psi'], 6894.757293168, {'L': -1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['dyn', 'dyne', 'dynes'], 1e-05, {'L': 1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['lbf', 'pound-force', 'pound force'], 4.4482216152605, {'L': 1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['kgf', 'kilogram-force'], 9.80665, {'L': 1, 'M': 1, 'T': -2}, offset=0.0, kind='linear')
_u(['Hz', 'hertz'], 1.0, {'T': -1}, offset=0.0, kind='linear')
_u(['rpm', 'revolutions per minute'], 0.10471975511965978, {'A': 1, 'T': -1}, offset=0.0, kind='linear')
_u(['mph', 'mi/h', 'miles per hour'], 0.44704, {'L': 1, 'T': -1}, offset=0.0, kind='linear')
_u(['km/h', 'kph', 'kmh', 'kilometers per hour', 'kilometres per hour'], 0.2777777777777778, {'L': 1, 'T': -1}, offset=0.0, kind='linear')
_u(['knot', 'knots', 'kn', 'kt'], 0.5144444444444445, {'L': 1, 'T': -1}, offset=0.0, kind='linear')
_u(['fps', 'ft/s'], 0.3048, {'L': 1, 'T': -1}, offset=0.0, kind='linear')
_u(['Bq', 'becquerel', 'becquerels'], 1.0, {'T': -1}, offset=0.0, kind='linear')
_u(['Gy', 'gray', 'grays'], 1.0, {'L': 2, 'T': -2}, offset=0.0, kind='linear')
_u(['Sv', 'sievert', 'sieverts'], 1.0, {'L': 2, 'T': -2}, offset=0.0, kind='linear')
_u(['Ci', 'curie', 'curies'], 37000000000.0, {'T': -1}, offset=0.0, kind='linear')
_u(['kat', 'katal', 'katals'], 1.0, {'N': 1, 'T': -1}, offset=0.0, kind='linear')
_u(['lm', 'lumen', 'lumens'], 1.0, {'J': 1}, offset=0.0, kind='linear')
_u(['lx', 'lux'], 1.0, {'J': 1, 'L': -2}, offset=0.0, kind='linear')
_u(['M', 'molar', 'molarity'], 1000.0, {'L': -3, 'N': 1}, offset=0.0, kind='linear')
_u(['P', 'poise'], 0.1, {'L': -1, 'M': 1, 'T': -1}, offset=0.0, kind='linear')
_u(['St', 'stokes'], 0.0001, {'L': 2, 'T': -1}, offset=0.0, kind='linear')

PREFIXES = [
    ('Ei', 1.152921504606847e+18),
    ('Gi', 1073741824.0),
    ('Ki', 1024.0),
    ('Mi', 1048576.0),
    ('Pi', 1125899906842624.0),
    ('Ti', 1099511627776.0),
    ('Yi', 1.2089258196146292e+24),
    ('Zi', 1.1805916207174113e+21),
    ('da', 10.0),
    ('E', 1e+18),
    ('G', 1000000000.0),
    ('M', 1000000.0),
    ('P', 1000000000000000.0),
    ('Q', 1e+30),
    ('R', 1e+27),
    ('T', 1000000000000.0),
    ('Y', 1e+24),
    ('Z', 1e+21),
    ('a', 1e-18),
    ('c', 0.01),
    ('d', 0.1),
    ('f', 1e-15),
    ('h', 100.0),
    ('k', 1000.0),
    ('m', 0.001),
    ('n', 1e-09),
    ('p', 1e-12),
    ('q', 1e-30),
    ('r', 1e-27),
    ('u', 1e-06),
    ('y', 1e-24),
    ('z', 1e-21),
    ('µ', 1e-06),
    ('μ', 1e-06),
]

PLURALS = {'meters': 'meter', 'metres': 'metre', 'seconds': 'second', 'grams': 'gram',
           'liters': 'liter', 'litres': 'litre'}


def _lookup_unit(name: str) -> Optional[Unit]:
    s = name.strip()
    if s in UNITS:
        return UNITS[s]
    low = s.lower()
    if low in UNITS:
        return UNITS[low]
    if low in PLURALS and PLURALS[low] in UNITS:
        return UNITS[PLURALS[low]]
    for pre, fac in PREFIXES:
        if s.startswith(pre) and len(s) > len(pre):
            rest = s[len(pre):]
            base = UNITS.get(rest) or UNITS.get(rest.lower())
            if base is not None and base.kind == 'linear':
                return Unit(s, base.factor * fac, dict(base.dims))
    if low.endswith('s'):
        base = _lookup_unit(s[:-1])
        if base is not None and base.kind == 'linear':
            return Unit(s, base.factor, dict(base.dims))
    return None


def _merge_dims(a: Dict[str, int], b: Dict[str, int], sign: int = 1) -> Dict[str, int]:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + sign * v
        if out[k] == 0:
            del out[k]
    return out


def _scale_unit(unit: Unit, power: int) -> Unit:
    return Unit(f'{unit.name}^{power}', unit.factor ** power,
                {k: v * power for k, v in unit.dims.items()},
                kind='linear' if unit.kind == 'linear' else 'temp')


_SUP_TRANS = str.maketrans({'⁻': '^-', '⁺': '^+', '⁰': '^0', '¹': '^1', '²': '^2', '³': '^3',
                            '⁴': '^4', '⁵': '^5', '⁶': '^6', '⁷': '^7', '⁸': '^8', '⁹': '^9'})


def parse_unit(expr: str) -> Unit:
    """Parse a unit expression into a factor, SI dimensions and offset."""
    s = str(expr or '').strip()
    if not s:
        return Unit('1', 1.0, {})
    s = s.replace(' per ', ' / ').replace(' per', '/').replace('per ', '/')
    s = s.replace('·', '*').replace('⋅', '*').replace('×', '*').replace('−', '-')
    s = re.sub(r'([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)', lambda m: m.group(1).translate(_SUP_TRANS), s)
    s = re.sub(r'\bsquare\s+([A-Za-z°µμÅΩ]+)', r'\1^2', s, flags=re.I)
    s = re.sub(r'\bcubic\s+([A-Za-z°µμÅΩ]+)', r'\1^3', s, flags=re.I)
    direct = _lookup_unit(s)
    if direct is not None:
        return direct
    token_re = re.compile(r'\s*([()*/^]|[-+]?\d+(?:\.\d+)?|[°µμΩÅ]+[A-Za-z]*|[A-Za-z_][A-Za-z0-9_]*|[%"\'″′]+)\s*')
    tokens: List[str] = []
    pos = 0
    while pos < len(s):
        m = token_re.match(s, pos)
        if not m:
            if s[pos].isspace():
                pos += 1
                continue
            raise CalculatorError(f'Unrecognized unit syntax near "{s[pos:pos+12]}"', 'dimension_error')
        tokens.append(m.group(1))
        pos = m.end()
    out: List[str] = []
    for tok in tokens:
        if out and (re.match(r'^[A-Za-z°µμΩÅ%]', out[-1]) or out[-1] == ')') and \
           (re.match(r'^[A-Za-z°µμΩÅ(]', tok) or tok == '('):
            out.append('*')
        out.append(tok)
    tokens = out
    idx = 0

    def peek():
        return tokens[idx] if idx < len(tokens) else None

    def take():
        nonlocal idx
        t = peek()
        idx += 1
        return t

    def resolve_token(tok: str) -> Unit:
        unit = _lookup_unit(tok)
        if unit is not None:
            return unit
        if '/' in tok:
            return parse_unit(tok)
        raise CalculatorError(f'Unknown unit: "{tok}"', 'dimension_error')

    def parse_factor() -> Unit:
        tok = take()
        if tok is None:
            raise CalculatorError('Unexpected end of unit expression', 'dimension_error')
        if tok == '(':
            unit = parse_expr()
            closing = take()
            if closing != ')':
                raise CalculatorError('Missing closing parenthesis in unit expression', 'dimension_error')
            return unit
        unit = resolve_token(tok)
        if peek() == '^':
            take()
            exp = take()
            if exp is None:
                raise CalculatorError('Missing exponent in unit expression', 'dimension_error')
            try:
                power = int(exp)
            except ValueError:
                raise CalculatorError(f'Exponent must be an integer: {exp}', 'dimension_error')
            unit = _scale_unit(unit, power)
        elif re.fullmatch(r'[-+]?\d+(?:\.\d+)?', peek() or ''):
            exp = take()
            try:
                power = int(float(exp))
            except ValueError:
                raise CalculatorError(f'Exponent must be an integer: {exp}', 'dimension_error')
            unit = _scale_unit(unit, power)
        return unit

    def parse_term() -> Unit:
        unit = parse_factor()
        while peek() in ('*', '·'):
            take()
            other = parse_factor()
            if unit.kind == 'temp' or other.kind == 'temp':
                raise CalculatorError('Temperature units cannot be combined with other units', 'dimension_error')
            unit = Unit(f'{unit.name}*{other.name}', unit.factor * other.factor,
                        _merge_dims(unit.dims, other.dims))
        while peek() is not None and peek() not in ('/', ')', '*'):
            other = parse_factor()
            if unit.kind == 'temp' or other.kind == 'temp':
                raise CalculatorError('Temperature units cannot be combined with other units', 'dimension_error')
            unit = Unit(f'{unit.name}*{other.name}', unit.factor * other.factor,
                        _merge_dims(unit.dims, other.dims))
        return unit

    def parse_expr() -> Unit:
        unit = parse_term()
        while peek() == '/':
            take()
            other = parse_term()
            if unit.kind == 'temp' or other.kind == 'temp':
                raise CalculatorError('Temperature units cannot be combined with other units', 'dimension_error')
            unit = Unit(f'{unit.name}/{other.name}', unit.factor / other.factor,
                        _merge_dims(unit.dims, other.dims, -1))
        return unit

    result = parse_expr()
    if idx < len(tokens):
        raise CalculatorError(f'Unexpected token "{tokens[idx]}" in unit expression', 'dimension_error')
    return result


def dimension_label(dims: Dict[str, int]) -> str:
    if not dims:
        return 'dimensionless'
    parts = []
    for k in sorted(dims):
        e = dims[k]
        parts.append(DIMS_NAMES.get(k, k) + (f'^{e}' if e != 1 else ''))
    return ' · '.join(parts)


def _clean_fraction(x: float) -> Fraction:
    """Convert a finite float to the simple decimal fraction it represents."""
    if not math.isfinite(x):
        raise CalculatorError('Quantity value is not finite', 'domain_error')
    return Fraction(Decimal(repr(float(x))))


@dataclass(frozen=True)
class Quantity:
    """A numeric value paired with a physical unit."""
    value: Any
    unit: Unit

    def base_value(self) -> float:
        v = _to_float(self.value)
        return v * self.unit.factor + self.unit.offset

    def to_unit_value(self, target: Unit) -> float:
        if self.unit.dims != target.dims:
            raise CalculatorError(
                f'Incompatible dimensions: {self.unit.name} is {dimension_label(self.unit.dims)}, '
                f'while {target.name} is {dimension_label(target.dims)}', 'dimension_error')
        base = self.base_value()
        return (base - target.offset) / target.factor


def convert_unit(value: Any, from_unit: str, to_unit: str) -> float:
    """Convert ``value`` from ``from_unit`` to ``to_unit``."""
    u_from = parse_unit(from_unit)
    u_to = parse_unit(to_unit)
    if u_from.dims != u_to.dims:
        raise CalculatorError(
            f'Incompatible dimensions: {from_unit} is {dimension_label(u_from.dims)}, '
            f'while {to_unit} is {dimension_label(u_to.dims)}', 'dimension_error')
    val = _to_float(value)
    if u_from.kind == 'temp' or u_to.kind == 'temp':
        kelvin = val * u_from.factor + u_from.offset
        result = (kelvin - u_to.offset) / u_to.factor
    else:
        result = (val * u_from.factor) / u_to.factor
    return 0.0 if result == 0 else result


# ---------------------------------------------------------------------------
# Matrices
# ---------------------------------------------------------------------------

class Matrix:
    """Rectangular matrix of calculator values (exact where entries are exact)."""

    __slots__ = ('rows',)

    def __init__(self, rows: Any):
        if isinstance(rows, Matrix):
            rows = rows.rows
        try:
            data = tuple(tuple(row) for row in rows)
        except TypeError:
            raise CalculatorError('Matrix must be a list of rows', 'matrix_error')
        if not data:
            raise CalculatorError('Matrix must have at least one row', 'matrix_error')
        width = len(data[0])
        if width == 0:
            raise CalculatorError('Matrix rows must not be empty', 'matrix_error')
        if any(len(row) != width for row in data):
            raise CalculatorError('Matrix rows must have equal length', 'matrix_error')
        self.rows = data

    @property
    def shape(self) -> Tuple[int, int]:
        return len(self.rows), len(self.rows[0])

    @property
    def nrows(self) -> int:
        return len(self.rows)

    @property
    def ncols(self) -> int:
        return len(self.rows[0])

    @property
    def is_square(self) -> bool:
        return self.nrows == self.ncols

    def to_list(self) -> List[List[Any]]:
        return [list(row) for row in self.rows]

    def entry(self, r: int, c: int) -> Any:
        return self.rows[r][c]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Matrix) or self.shape != other.shape:
            return False
        return all(_values_equal(a, b) for ra, rb in zip(self.rows, other.rows) for a, b in zip(ra, rb))

    def __repr__(self) -> str:
        return f'Matrix({self.to_list()!r})'


def _values_equal(a: Any, b: Any) -> bool:
    if _is_exact(a) and _is_exact(b):
        try:
            return _exact_equal(a, b)
        except Exception:
            pass
    try:
        za, zb = _to_complex(a), _to_complex(b)
        return abs(za - zb) <= 1e-12 * max(1.0, abs(za), abs(zb))
    except Exception:
        return a == b


def _flatten_data(args: Sequence[Any], name: str = 'data') -> List[Any]:
    """Turn function arguments into a flat list of numbers for statistics."""
    if len(args) == 1:
        arg = args[0]
        if isinstance(arg, Matrix):
            return list(arg.rows[0]) if arg.nrows == 1 else [row[0] for row in arg.rows] if arg.ncols == 1 else [x for row in arg.rows for x in row]
        if isinstance(arg, (list, tuple)):
            out = []
            for item in arg:
                if isinstance(item, (list, tuple)):
                    out.extend(item)
                else:
                    out.append(item)
            return out
        return [arg]
    out = []
    for arg in args:
        if isinstance(arg, Matrix):
            out.extend(_flatten_data([arg], name))
        elif isinstance(arg, (list, tuple)):
            out.extend(arg)
        else:
            out.append(arg)
    return out


def _require_numeric_entries(entries: Iterable[Any]) -> None:
    for x in entries:
        if isinstance(x, (Matrix, Quantity, str)) or not (isinstance(x, (int, float, complex, Fraction, Gaussian, SymExpr))):
            raise CalculatorError(f'Matrix entries must be numeric, got {type(x).__name__}', 'matrix_error')


def _matrix_binary(a: Matrix, b: Matrix, op) -> Matrix:
    if a.shape != b.shape:
        raise CalculatorError(f'Matrix shapes {a.shape} and {b.shape} do not match', 'matrix_error')
    return Matrix([[op(x, y) for x, y in zip(ra, rb)] for ra, rb in zip(a.rows, b.rows)])


def _matrix_scale(a: Matrix, scalar: Any) -> Matrix:
    if isinstance(scalar, (Matrix, Quantity, str)):
        raise CalculatorError('Cannot scale a matrix by a non-scalar value', 'matrix_error')
    return Matrix([[mul_values(x, scalar) for x in row] for row in a.rows])


def _matrix_mul(a: Matrix, b: Matrix) -> Matrix:
    if a.ncols != b.nrows:
        raise CalculatorError(f'Cannot multiply {a.nrows}x{a.ncols} by {b.nrows}x{b.ncols} matrices', 'matrix_error')
    out = []
    for i in range(a.nrows):
        row = []
        for j in range(b.ncols):
            acc: Any = Fraction(0)
            for k in range(a.ncols):
                acc = add_values(acc, mul_values(a.rows[i][k], b.rows[k][j]))
            row.append(acc)
        out.append(row)
    return Matrix(out)


def matrix_identity(n: int) -> Matrix:
    if n < 1 or n > 200:
        raise CalculatorError('Identity size must be between 1 and 200', 'matrix_error')
    return Matrix([[Fraction(1) if i == j else Fraction(0) for j in range(n)] for i in range(n)])


def matrix_transpose(a: Matrix) -> Matrix:
    return Matrix([[a.rows[r][c] for r in range(a.nrows)] for c in range(a.ncols)])


def matrix_trace(a: Matrix) -> Any:
    if not a.is_square:
        raise CalculatorError('Trace requires a square matrix', 'matrix_error')
    acc: Any = Fraction(0)
    for i in range(a.nrows):
        acc = add_values(acc, a.rows[i][i])
    return acc


def matrix_pow(a: Matrix, n: int) -> Matrix:
    if not a.is_square:
        raise CalculatorError('Matrix power requires a square matrix', 'matrix_error')
    if abs(int(n)) > 10000:
        raise CalculatorError('Matrix exponent is too large (maximum 10000)', 'domain_error')
    if n < 0:
        return matrix_pow(matrix_inverse(a), -n)
    result = matrix_identity(a.nrows)
    base = a
    k = int(n)
    while k:
        if k & 1:
            result = _matrix_mul(result, base)
        k >>= 1
        if k:
            base = _matrix_mul(base, base)
    return result


def matrix_det(a: Matrix) -> Any:
    if not a.is_square:
        raise CalculatorError('Determinant requires a square matrix', 'matrix_error')
    n = a.nrows
    if n == 1:
        return a.rows[0][0]
    # Try exact elimination first; fall back to floating point when entries are
    # approximate or symbolic division is not representable.
    try:
        m = [[x for x in row] for row in a.rows]
        sign: Any = Fraction(1)
        det: Any = Fraction(1)
        for col in range(n):
            pivot = None
            for r in range(col, n):
                if not _is_zero(m[r][col]):
                    pivot = r
                    break
            if pivot is None:
                return Fraction(0)
            if pivot != col:
                m[col], m[pivot] = m[pivot], m[col]
                sign = neg_value(sign)
            pv = m[col][col]
            det = mul_values(det, pv)
            for r in range(col + 1, n):
                if _is_zero(m[r][col]):
                    continue
                factor = div_values(m[r][col], pv)
                for c in range(col, n):
                    m[r][c] = sub_values(m[r][c], mul_values(factor, m[col][c]))
        return mul_values(sign, det)
    except CalculatorError:
        pass
    # Numeric fallback (Gaussian elimination with partial pivoting)
    data = [[_to_complex(x) for x in row] for row in a.rows]
    det_c: Any = 1.0 + 0j
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(data[r][col]))
        if abs(data[pivot][col]) < 1e-15:
            return Fraction(0)
        if pivot != col:
            data[col], data[pivot] = data[pivot], data[col]
            det_c = -det_c
        pv = data[col][col]
        det_c *= pv
        for r in range(col + 1, n):
            factor = data[r][col] / pv
            for c in range(col, n):
                data[r][c] -= factor * data[col][c]
    return _clean_numeric(det_c)


def matrix_inverse(a: Matrix) -> Matrix:
    if not a.is_square:
        raise CalculatorError('Inverse requires a square matrix', 'matrix_error')
    n = a.nrows
    try:
        aug = [[a.rows[r][c] for c in range(n)] + [Fraction(1) if c == r else Fraction(0) for c in range(n)]
               for r in range(n)]
        for col in range(n):
            pivot = None
            for r in range(col, n):
                if not _is_zero(aug[r][col]):
                    pivot = r
                    break
            if pivot is None:
                raise CalculatorError('Matrix is singular; it has no inverse', 'matrix_error')
            if pivot != col:
                aug[col], aug[pivot] = aug[pivot], aug[col]
            pv = aug[col][col]
            aug[col] = [div_values(x, pv) for x in aug[col]]
            for r in range(n):
                if r == col or _is_zero(aug[r][col]):
                    continue
                factor = aug[r][col]
                aug[r] = [sub_values(x, mul_values(factor, aug[col][c])) for c, x in enumerate(aug[r])]
        return Matrix([row[n:] for row in aug])
    except CalculatorError as exc:
        if exc.code == 'matrix_error':
            raise
        # fall through to numeric solve for approximate inputs
        pass
    data = [[_to_complex(x) for x in row] for row in a.rows]
    inv = [[1.0 + 0j if i == j else 0j for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(data[r][col]))
        if abs(data[pivot][col]) < 1e-14:
            raise CalculatorError('Matrix is singular; it has no inverse', 'matrix_error')
        if pivot != col:
            data[col], data[pivot] = data[pivot], data[col]
            inv[col], inv[pivot] = inv[pivot], inv[col]
        pv = data[col][col]
        data[col] = [x / pv for x in data[col]]
        inv[col] = [x / pv for x in inv[col]]
        for r in range(n):
            if r == col:
                continue
            factor = data[r][col]
            if factor == 0:
                continue
            data[r] = [data[r][c] - factor * data[col][c] for c in range(n)]
            inv[r] = [inv[r][c] - factor * inv[col][c] for c in range(n)]
    return Matrix([[_clean_numeric(x) for x in row] for row in inv])


def matrix_rref(a: Matrix) -> Tuple[Matrix, List[int]]:
    m = [[x for x in row] for row in a.rows]
    rows, cols = a.shape
    pivots: List[int] = []
    r = 0
    for c in range(cols):
        if r >= rows:
            break
        pivot = None
        for rr in range(r, rows):
            if not _is_zero(m[rr][c]):
                pivot = rr
                break
        if pivot is None:
            continue
        if pivot != r:
            m[r], m[pivot] = m[pivot], m[r]
        pv = m[r][c]
        m[r] = [div_values(x, pv) for x in m[r]]
        for rr in range(rows):
            if rr == r or _is_zero(m[rr][c]):
                continue
            factor = m[rr][c]
            m[rr] = [sub_values(x, mul_values(factor, m[r][cc])) for cc, x in enumerate(m[rr])]
        pivots.append(c)
        r += 1
    return Matrix(m), pivots


def matrix_rank(a: Matrix) -> int:
    _, pivots = matrix_rref(a)
    return len(pivots)


def matrix_adjugate(a: Matrix) -> Matrix:
    if not a.is_square:
        raise CalculatorError('Adjugate requires a square matrix', 'matrix_error')
    n = a.nrows
    if n == 1:
        return Matrix([[Fraction(1)]])
    cof = []
    for i in range(n):
        row = []
        for j in range(n):
            minor = Matrix([[a.rows[r][c] for c in range(n) if c != j] for r in range(n) if r != i])
            val = matrix_det(minor)
            if (i + j) % 2:
                val = neg_value(val)
            row.append(val)
        cof.append(row)
    return matrix_transpose(Matrix(cof))


def matrix_solve(a: Matrix, b: Matrix) -> Matrix:
    """Solve ``A x = b`` for a square ``A`` and column/row vector ``b``."""
    if not a.is_square:
        raise CalculatorError('Solving a linear system requires a square coefficient matrix', 'matrix_error')
    n = a.nrows
    if isinstance(b, Matrix):
        if b.nrows == n and b.ncols == 1:
            vec = [row[0] for row in b.rows]
        elif b.nrows == 1 and b.ncols == n:
            vec = list(b.rows[0])
        else:
            raise CalculatorError('Right-hand side must have one entry per row of the matrix', 'matrix_error')
    elif isinstance(b, (list, tuple)):
        if len(b) != n:
            raise CalculatorError('Right-hand side must have one entry per row of the matrix', 'matrix_error')
        vec = list(b)
    else:
        raise CalculatorError('Right-hand side must be a vector', 'matrix_error')
    aug = Matrix([[a.rows[r][c] for c in range(n)] + [vec[r]] for r in range(n)])
    rref, pivots = matrix_rref(aug)
    if any(p == n for p in pivots):
        raise CalculatorError('Linear system is inconsistent; it has no solution', 'matrix_error')
    if len(pivots) < n:
        raise CalculatorError('Linear system has infinitely many solutions (singular matrix)', 'matrix_error')
    return Matrix([[rref.rows[i][n]] for i in range(n)])


def _matrix_from_flat_or_2d(value: Any) -> Matrix:
    if isinstance(value, Matrix):
        return value
    if isinstance(value, (list, tuple)):
        if value and isinstance(value[0], (list, tuple)):
            return Matrix(value)
        return Matrix([list(value)])
    raise CalculatorError('Expected a matrix or list', 'matrix_error')


# ---------------------------------------------------------------------------
# Generic value arithmetic
# ---------------------------------------------------------------------------

def neg_value(a: Any) -> Any:
    if isinstance(a, Matrix):
        return Matrix([[-neg_value(x) for x in row] for row in a.rows])
    if isinstance(a, Quantity):
        return Quantity(neg_value(a.value), a.unit)
    if _is_exact(a):
        try:
            return _exact_neg(a)
        except _NotExact:
            pass
    za = _to_complex(a)
    return _clean_numeric(-za)


def add_values(a: Any, b: Any) -> Any:
    if isinstance(a, Matrix) or isinstance(b, Matrix):
        if isinstance(a, Matrix) and isinstance(b, Matrix):
            return _matrix_binary(a, b, add_values)
        raise CalculatorError('Cannot add a matrix and a scalar', 'matrix_error')
    if isinstance(a, Quantity) or isinstance(b, Quantity):
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            if a.unit.dims != b.unit.dims:
                raise CalculatorError(
                    f'Cannot add {a.unit.name} ({dimension_label(a.unit.dims)}) and '
                    f'{b.unit.name} ({dimension_label(b.unit.dims)})', 'dimension_error')
            return Quantity(add_values(a.value, _clean_fraction(b.to_unit_value(a.unit))), a.unit)
        q, s = (a, b) if isinstance(a, Quantity) else (b, a)
        if not q.unit.dims:
            return add_values(Fraction(q.base_value()), s)
        if _is_zero(s):
            return q
        raise CalculatorError('Cannot add a quantity and a dimensionless number', 'dimension_error')
    if isinstance(a, str) or isinstance(b, str):
        raise CalculatorError('Cannot add text values', 'invalid_arguments')
    if _is_exact(a) and _is_exact(b):
        try:
            return _exact_add(a, b)
        except _NotExact:
            pass
    za, zb = _to_complex(a), _to_complex(b)
    return _clean_numeric(za + zb)


def sub_values(a: Any, b: Any) -> Any:
    if isinstance(a, Matrix) or isinstance(b, Matrix):
        if isinstance(a, Matrix) and isinstance(b, Matrix):
            return _matrix_binary(a, b, sub_values)
        raise CalculatorError('Cannot subtract a matrix and a scalar', 'matrix_error')
    if isinstance(a, Quantity) or isinstance(b, Quantity):
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            if a.unit.dims != b.unit.dims:
                raise CalculatorError(
                    f'Cannot subtract {b.unit.name} ({dimension_label(b.unit.dims)}) from '
                    f'{a.unit.name} ({dimension_label(a.unit.dims)})', 'dimension_error')
            return Quantity(sub_values(a.value, _clean_fraction(b.to_unit_value(a.unit))), a.unit)
        if isinstance(a, Quantity) and not a.unit.dims:
            return sub_values(Fraction(a.base_value()), b)
        if isinstance(b, Quantity) and not b.unit.dims:
            return sub_values(a, Fraction(b.base_value()))
        raise CalculatorError('Cannot subtract a quantity and a dimensionless number', 'dimension_error')
    return add_values(a, neg_value(b))


def mul_values(a: Any, b: Any) -> Any:
    if isinstance(a, Matrix) or isinstance(b, Matrix):
        if isinstance(a, Matrix) and isinstance(b, Matrix):
            return _matrix_mul(a, b)
        mat, sc = (a, b) if isinstance(a, Matrix) else (b, a)
        return _matrix_scale(mat, sc)
    if isinstance(a, Quantity) or isinstance(b, Quantity):
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            if a.unit.kind == 'temp' or b.unit.kind == 'temp':
                raise CalculatorError('Temperature units cannot be combined with other units', 'dimension_error')
            unit = Unit(f'{a.unit.name}*{b.unit.name}', a.unit.factor * b.unit.factor,
                        _merge_dims(a.unit.dims, b.unit.dims))
            return Quantity(mul_values(a.value, b.value), unit)
        q, s = (a, b) if isinstance(a, Quantity) else (b, a)
        if isinstance(s, (Matrix, str)):
            raise CalculatorError('Unsupported multiplication with a quantity', 'dimension_error')
        return Quantity(mul_values(q.value, s), q.unit)
    if isinstance(a, str) or isinstance(b, str):
        raise CalculatorError('Cannot multiply text values', 'invalid_arguments')
    if _is_exact(a) and _is_exact(b):
        try:
            return _exact_mul(a, b)
        except _NotExact:
            pass
    za, zb = _to_complex(a), _to_complex(b)
    return _clean_numeric(za * zb)


def div_values(a: Any, b: Any) -> Any:
    if isinstance(b, Matrix):
        if isinstance(a, Matrix):
            raise CalculatorError('Use matrix inverse for matrix division', 'matrix_error')
        raise CalculatorError('Cannot divide by a matrix', 'matrix_error')
    if isinstance(a, Matrix):
        if _is_zero(b):
            raise CalculatorError('Division by zero', 'division_by_zero')
        return _matrix_scale(a, div_values(Fraction(1), b))
    if isinstance(a, Quantity) or isinstance(b, Quantity):
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            if b.unit.kind == 'temp' or a.unit.kind == 'temp':
                if (a.unit.kind == 'temp') != (b.unit.kind == 'temp'):
                    raise CalculatorError('Temperature units cannot be combined with other units', 'dimension_error')
            dims = _merge_dims(a.unit.dims, b.unit.dims, -1)
            factor = a.unit.factor / b.unit.factor
            ratio = div_values(a.value, b.value)
            if not dims:
                try:
                    return _clean_numeric(_to_complex(ratio) * factor)
                except CalculatorError:
                    raise
            unit = Unit(f'{a.unit.name}/{b.unit.name}', factor, dims)
            return Quantity(mul_values(ratio, Fraction(factor) if factor != 1 else Fraction(1)) if False else ratio, unit)
        if isinstance(a, Quantity):
            if _is_zero(b):
                raise CalculatorError('Division by zero', 'division_by_zero')
            return Quantity(div_values(a.value, b), a.unit)
        # scalar / quantity
        if _is_zero(a):
            return Fraction(0)
        if b.unit.kind == 'temp':
            raise CalculatorError('Temperature units cannot be combined with other units', 'dimension_error')
        dims = _merge_dims({}, b.unit.dims, -1)
        unit = Unit(f'1/{b.unit.name}', 1.0 / b.unit.factor, dims)
        return Quantity(div_values(a, b.value), unit)
    if isinstance(a, str) or isinstance(b, str):
        raise CalculatorError('Cannot divide text values', 'invalid_arguments')
    if _is_zero(b):
        raise CalculatorError('Division by zero', 'division_by_zero')
    if _is_exact(a) and _is_exact(b):
        try:
            return _exact_div(a, b)
        except _NotExact:
            pass
        except ZeroDivisionError:
            raise CalculatorError('Division by zero', 'division_by_zero')
    za, zb = _to_complex(a), _to_complex(b)
    if zb == 0:
        raise CalculatorError('Division by zero', 'division_by_zero')
    return _clean_numeric(za / zb)


def mod_values(a: Any, b: Any) -> Any:
    if isinstance(a, (Matrix, Quantity, str)) or isinstance(b, (Matrix, Quantity, str)):
        raise CalculatorError('mod expects two real numbers', 'invalid_arguments')
    if _is_zero(b):
        raise CalculatorError('Division by zero in mod', 'division_by_zero')
    if _is_exact(a) and _is_exact(b):
        fa, fb = _as_fraction(a), _as_fraction(b)
        if fa is not None and fb is not None:
            return fa - fb * math.floor(fa / fb)
    fa, fb = _to_float(a), _to_float(b)
    return fa - fb * math.floor(fa / fb)


def _as_fraction(v: Any) -> Optional[Fraction]:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return Fraction(v)
    if isinstance(v, Fraction):
        return v
    if isinstance(v, Gaussian):
        return v.re if v.im == 0 else None
    if isinstance(v, SymExpr):
        return v.rational_value()
    return None


def _exact_integer_value(v: Any) -> Optional[int]:
    f = _as_fraction(v)
    if f is not None and f.denominator == 1:
        return int(f)
    return None


def abs_value(a: Any) -> Any:
    if isinstance(a, Quantity):
        return Quantity(abs_value(a.value), a.unit)
    if isinstance(a, Matrix):
        raise CalculatorError('abs is not defined for matrices', 'matrix_error')
    if isinstance(a, str):
        raise CalculatorError('abs expects a number', 'invalid_arguments')
    if _is_exact(a):
        if isinstance(a, int):
            return Fraction(abs(a))
        if isinstance(a, Fraction):
            return abs(a)
        if isinstance(a, Gaussian):
            norm_sq = a.re * a.re + a.im * a.im
            return _sym_sqrt_fraction(norm_sq)
        if isinstance(a, SymExpr):
            terms = dict(a.terms)
            if len(terms) == 1:
                basis, c = next(iter(terms.items()))
                coeff = abs(c)
                new_exps: Dict[Tuple, Fraction] = {}
                for key, e in basis:
                    if key[0] == 'i':
                        continue  # |i^e| = 1 for integer e
                    if key[0] == 'sqrt':
                        q, r = divmod(int(e), 2)
                        coeff *= Fraction(key[1]) ** q
                        if r:
                            new_exps[('sqrt', key[1])] = Fraction(1)
                    else:
                        new_exps[key] = e
                return _sym_from_terms_dict({tuple(sorted(new_exps.items(), key=lambda kv: _basis_sort(kv[0]))): coeff})
            approx = _sym_approx(a)
            if approx.imag == 0 and not _sym_has_complex(a):
                return a if approx.real >= 0 else _exact_neg(a)
            return float(abs(approx))
    z = _to_complex(a)
    return float(abs(z))


def _exact_rational_power(a: Any, exp: Fraction) -> Any:
    if exp.denominator == 1:
        return _exact_pow_int(a, int(exp))
    if isinstance(a, int):
        a = Fraction(a)
    if isinstance(a, Fraction):
        if a == 0:
            if exp > 0:
                return Fraction(0)
            raise ZeroDivisionError
        if a < 0:
            raise _NotExact('negative base')
        rn = _perfect_nth_root(a.numerator, exp.denominator)
        rd = _perfect_nth_root(a.denominator, exp.denominator)
        if rn is not None and rd is not None:
            return _exact_pow_int(Fraction(rn, rd), int(exp.numerator))
        if exp.denominator == 2:
            root = _sym_sqrt_fraction(a)
            return _exact_pow_int(root, int(exp.numerator))
        raise _NotExact('irrational root')
    if isinstance(a, Gaussian):
        if exp.denominator == 2:
            base = _exact_pow_int(a, int(exp.numerator))
            return _exact_sqrt_gaussian(base)
        raise _NotExact('gaussian fractional power')
    if isinstance(a, SymExpr):
        if exp.denominator == 2:
            n = math.floor(exp)
            frac = exp - n
            base = _exact_pow_int(a, n)
            if frac == 0:
                return base
            return _exact_mul(base, _exact_sqrt_value(a))
        terms = dict(a.terms)
        if len(terms) == 1:
            basis, c = next(iter(terms.items()))
            if c == 1 and all(k[0] in ('pi', 'e') for k, _ in basis):
                exps = {k: e * exp for k, e in basis}
                coeff, nb = _normalize_exponents(exps)
                return _sym_from_terms_dict({nb: coeff})
        raise _NotExact('symbolic fractional power')
    raise _NotExact('fractional power')


def _numeric_pow(za: complex, zb: complex, complex_mode: bool = True) -> Any:
    # Real base with real exponent is handled without complex branch cuts.
    if zb.imag == 0:
        b = zb.real
        if za.imag == 0:
            a = za.real
            if a == 0:
                if b > 0:
                    return 0.0
                if b < 0:
                    raise CalculatorError('Division by zero', 'division_by_zero')
                return 1.0
            if a > 0:
                try:
                    return math.pow(a, b)
                except OverflowError:
                    return math.inf
            # negative base
            if float(b).is_integer():
                try:
                    return _clean_numeric(complex(a, 0.0) ** int(b))
                except OverflowError:
                    return math.inf
            if not complex_mode:
                raise CalculatorError('Result is complex; enable complex mode', 'domain_error')
            try:
                return _clean_numeric(cmath.exp(b * cmath.log(complex(a, 0.0))))
            except OverflowError:
                return complex(math.inf, math.inf)
    if not complex_mode:
        if za.imag == 0 and za.real >= 0:
            pass
        elif za.imag != 0:
            raise CalculatorError('Complex values are disabled', 'complex_disabled')
    try:
        result = cmath.exp(zb * cmath.log(za))
    except (ValueError, OverflowError):
        if not complex_mode:
            raise CalculatorError('Result is complex; enable complex mode', 'domain_error')
        return complex(math.inf, math.inf)
    if not complex_mode and abs(result.imag) > 1e-12 * max(1.0, abs(result.real)):
        raise CalculatorError('Result is complex; enable complex mode', 'domain_error')
    return _clean_numeric(result)


def sqrt_value(a: Any, complex_mode: bool = True) -> Any:
    if isinstance(a, (Matrix, Quantity, str)):
        raise CalculatorError('sqrt expects a number', 'invalid_arguments')
    if _is_exact(a):
        try:
            return _exact_sqrt_value(a)
        except _NotExact:
            pass
        # Negative reals and non-real exact values
        if isinstance(a, Fraction) and a < 0:
            if not complex_mode:
                raise CalculatorError('Square root of a negative number requires complex mode', 'domain_error')
            return _multiply_by_i(_sym_sqrt_fraction(-a))
        approx = _sym_approx(a) if isinstance(a, SymExpr) else _to_complex(a)
        if approx.imag == 0 and approx.real < 0:
            if not complex_mode:
                raise CalculatorError('Square root of a negative number requires complex mode', 'domain_error')
            return complex(0.0, math.sqrt(-approx.real))
        if approx.imag == 0:
            return math.sqrt(approx.real)
        if not complex_mode:
            raise CalculatorError('Complex square root requires complex mode', 'complex_disabled')
        return _clean_numeric(cmath.sqrt(approx))
    z = _to_complex(a)
    if z.imag == 0 and z.real < 0:
        if not complex_mode:
            raise CalculatorError('Square root of a negative number requires complex mode', 'domain_error')
        return complex(0.0, math.sqrt(-z.real))
    if z.imag == 0:
        return math.sqrt(z.real)
    if not complex_mode:
        raise CalculatorError('Complex square root requires complex mode', 'complex_disabled')
    return _clean_numeric(cmath.sqrt(z))


def pow_values(a: Any, b: Any, complex_mode: bool = True) -> Any:
    if isinstance(a, Matrix):
        n = _exact_integer_value(b)
        if n is None:
            raise CalculatorError('Matrix exponent must be an integer', 'matrix_error')
        return matrix_pow(a, n)
    if isinstance(a, Quantity) or isinstance(b, Quantity):
        if isinstance(a, Quantity) and not isinstance(b, Quantity):
            n = _exact_integer_value(b)
            if n is None:
                raise CalculatorError('Quantity exponent must be an integer', 'dimension_error')
            if a.unit.kind == 'temp':
                raise CalculatorError('Temperature units cannot be raised to a power', 'dimension_error')
            if n == 0:
                return Fraction(1)
            unit = Unit(f'{a.unit.name}^{n}', a.unit.factor ** n, {k: v * n for k, v in a.unit.dims.items()})
            return Quantity(pow_values(a.value, Fraction(n)), unit)
        raise CalculatorError('Unsupported exponent with a quantity', 'dimension_error')
    if isinstance(a, str) or isinstance(b, str):
        raise CalculatorError('Cannot raise text to a power', 'invalid_arguments')
    if _is_zero(b):
        return Fraction(1)
    bi = _exact_integer_value(b)
    if bi is not None:
        if _is_zero(a) and bi < 0:
            raise CalculatorError('Division by zero', 'division_by_zero')
        if _is_exact(a):
            try:
                return _exact_pow_int(a, bi)
            except _NotExact:
                pass
        z = _to_complex(a)
        try:
            result = z ** bi
        except OverflowError:
            return math.inf
        if not complex_mode and abs(result.imag) > 1e-12 * max(1.0, abs(result.real)):
            raise CalculatorError('Result is complex; enable complex mode', 'domain_error')
        return _clean_numeric(result)
    fb = _as_fraction(b)
    if fb is not None and _is_exact(a):
        # Exact rational exponent
        if isinstance(a, int):
            a = Fraction(a)
        if _is_zero(a):
            if fb > 0:
                return Fraction(0)
            raise CalculatorError('Division by zero', 'division_by_zero')
        # Negative real base
        if isinstance(a, Fraction) and a < 0 or (isinstance(a, Gaussian) and a.im == 0 and a.re < 0):
            base_frac = a if isinstance(a, Fraction) else a.re
            if fb.denominator % 2 == 1:
                sign = -1 if int(fb.numerator) % 2 else 1
                mag_base = -base_frac
                try:
                    mag = _exact_rational_power(mag_base, fb)
                    return neg_value(mag) if sign < 0 else mag
                except _NotExact:
                    try:
                        mag = math.pow(float(mag_base), float(fb))
                    except OverflowError:
                        mag = math.inf
                    return -mag if sign < 0 else mag
            if not complex_mode:
                raise CalculatorError('Result is complex; enable complex mode', 'domain_error')
            if fb == Fraction(1, 2):
                return sqrt_value(a, complex_mode)
            try:
                r = math.pow(float(-base_frac), float(fb))
            except OverflowError:
                r = math.inf
            ang = math.pi * float(fb)
            return _clean_numeric(complex(r * math.cos(ang), r * math.sin(ang)))
        try:
            return _exact_rational_power(a, fb)
        except _NotExact:
            pass
        z = _numeric_pow(_to_complex(a), complex(fb.numerator, 0) / fb.denominator, complex_mode)
        return z
    # Symbolic/complex/float exponent
    if fb is None and _is_exact(b) and _is_exact(a):
        # Special case e^(x): exact Euler exponential identities
        if _is_e_constant(a):
            return exp_value(b, complex_mode)
        if _exact_equal(a, Fraction(1)):
            return Fraction(1)
    if _is_e_constant(a):
        return exp_value(b, complex_mode)
    za, zb = _to_complex(a), _to_complex(b)
    if not complex_mode and (za.imag != 0 or zb.imag != 0):
        raise CalculatorError('Complex values are disabled', 'complex_disabled')
    return _numeric_pow(za, zb, complex_mode)


def _is_e_constant(v: Any) -> bool:
    if isinstance(v, SymExpr) and len(v.terms) == 1:
        basis, c = v.terms[0]
        return c == 1 and len(basis) == 1 and basis[0][0][0] == 'e' and basis[0][1] == 1
    return False


def _is_pi_multiple(v: Any) -> Optional[Fraction]:
    """Return q when ``v == q*pi`` exactly, else None."""
    if isinstance(v, SymExpr) and len(v.terms) == 1:
        basis, c = v.terms[0]
        if len(basis) == 1 and basis[0][0][0] == 'pi' and basis[0][1] == 1:
            return c
    return None


def _i_pi_multiple(q: Fraction) -> SymExpr:
    basis = ((('i',), Fraction(1)), (('pi',), Fraction(1)))
    return _sym_from_terms_dict({basis: Fraction(q)})


def exp_value(x: Any, complex_mode: bool = True) -> Any:
    if isinstance(x, (Matrix, Quantity, str)):
        raise CalculatorError('exp expects a number', 'invalid_arguments')
    if _is_zero(x):
        return Fraction(1)
    if isinstance(x, int):
        x = Fraction(x)
    if isinstance(x, Fraction):
        basis = ((('e',), x),)
        return _sym_from_terms_dict({basis: Fraction(1)})
    if isinstance(x, Gaussian):
        if x.im == 0:
            return exp_value(x.re, complex_mode)
        if not complex_mode:
            raise CalculatorError('Complex exponential requires complex mode', 'complex_disabled')
        try:
            return _clean_numeric(cmath.exp(complex(float(x.re), float(x.im))))
        except OverflowError:
            return complex(math.inf, math.inf)
    if isinstance(x, SymExpr):
        terms = dict(x.terms)
        if len(terms) == 1:
            basis, c = next(iter(terms.items()))
            bd = dict(basis)
            if len(bd) == 2 and bd.get(('i',)) == 1 and bd.get(('pi',)) == 1:
                deg = c * 180
                s = _trig_exact_deg(deg, 'sin')
                cs = _trig_exact_deg(deg, 'cos')
                if s is not None and cs is not None:
                    return add_values(cs, mul_values(Gaussian(Fraction(0), Fraction(1)), s))
        approx = _sym_approx(x)
        if not complex_mode and approx.imag != 0:
            raise CalculatorError('Complex exponential requires complex mode', 'complex_disabled')
        try:
            if approx.imag == 0:
                return math.exp(approx.real)
            return _clean_numeric(cmath.exp(approx))
        except OverflowError:
            return math.inf if approx.imag == 0 else complex(math.inf, math.inf)
    z = _to_complex(x)
    if z.imag == 0:
        try:
            return math.exp(z.real)
        except OverflowError:
            return math.inf
    if not complex_mode:
        raise CalculatorError('Complex exponential requires complex mode', 'complex_disabled')
    try:
        return _clean_numeric(cmath.exp(z))
    except OverflowError:
        return complex(math.inf, math.inf)


def ln_value(x: Any, complex_mode: bool = True) -> Any:
    if isinstance(x, (Matrix, Quantity, str)):
        raise CalculatorError('ln expects a number', 'invalid_arguments')
    if isinstance(x, int):
        x = Fraction(x)
    if _is_zero(x):
        raise CalculatorError('Logarithm of zero is undefined', 'domain_error')
    if isinstance(x, Fraction):
        if x < 0:
            if not complex_mode:
                raise CalculatorError('Logarithm of a negative number requires complex mode', 'domain_error')
            if x == -1:
                return _i_pi_multiple(Fraction(1))
            return complex(math.log(float(-x)), math.pi)
        if x == 1:
            return Fraction(0)
        return math.log(float(x))
    if isinstance(x, Gaussian):
        if x.im == 0:
            return ln_value(x.re, complex_mode)
        if not complex_mode:
            raise CalculatorError('Complex logarithm requires complex mode', 'complex_disabled')
        if x.re == 0 and x.im == 1:
            return _i_pi_multiple(Fraction(1, 2))
        if x.re == 0 and x.im == -1:
            return _i_pi_multiple(Fraction(-1, 2))
        mag = math.hypot(float(x.re), float(x.im))
        ang = math.atan2(float(x.im), float(x.re))
        return _clean_numeric(complex(math.log(mag), ang))
    if isinstance(x, SymExpr):
        terms = dict(x.terms)
        if len(terms) == 1:
            basis, c = next(iter(terms.items()))
            if c == 1 and len(basis) == 1 and basis[0][0][0] == 'e':
                return Fraction(basis[0][1])
        approx = _sym_approx(x)
        if approx.imag == 0 and approx.real > 0:
            return math.log(approx.real)
        if approx.imag == 0 and approx.real < 0:
            if not complex_mode:
                raise CalculatorError('Logarithm of a negative number requires complex mode', 'domain_error')
            return complex(math.log(-approx.real), math.pi)
        if not complex_mode:
            raise CalculatorError('Complex logarithm requires complex mode', 'complex_disabled')
        return _clean_numeric(cmath.log(approx))
    z = _to_complex(x)
    if z == 0:
        raise CalculatorError('Logarithm of zero is undefined', 'domain_error')
    if z.imag == 0 and z.real > 0:
        return math.log(z.real)
    if z.imag == 0 and z.real < 0:
        if not complex_mode:
            raise CalculatorError('Logarithm of a negative number requires complex mode', 'domain_error')
        return complex(math.log(-z.real), math.pi)
    if not complex_mode:
        raise CalculatorError('Complex logarithm requires complex mode', 'complex_disabled')
    return _clean_numeric(cmath.log(z))


def _exact_log_scalar(base: Fraction, x: Fraction) -> Optional[Fraction]:
    """Return integer k when x == base**k exactly, else None."""
    if x <= 0 or base <= 0 or base == 1:
        return None
    if x == 1:
        return Fraction(0)
    try:
        est = math.log(float(x)) / math.log(float(base))
    except (ValueError, OverflowError, ZeroDivisionError):
        return None
    if not math.isfinite(est):
        return None
    k0 = int(round(est))
    for k in range(k0 - 2, k0 + 3):
        try:
            if base ** k == x:
                return Fraction(k)
        except (OverflowError, ZeroDivisionError):
            continue
    return None


def log_value(x: Any, base: Any = None, complex_mode: bool = True) -> Any:
    if base is None:
        base = Fraction(10)
    if isinstance(x, (Matrix, Quantity, str)) or isinstance(base, (Matrix, Quantity, str)):
        raise CalculatorError('log expects numbers', 'invalid_arguments')
    fb = _as_fraction(base)
    fx = _as_fraction(x)
    if fb is not None and fx is not None and fb > 0 and fb != 1 and fx > 0:
        exact = _exact_log_scalar(fb, fx)
        if exact is not None:
            return exact
    # Fall back to ln(x)/ln(base)
    ln_x = ln_value(x, complex_mode)
    ln_b = ln_value(base, complex_mode)
    if _is_zero(ln_b):
        raise CalculatorError('Logarithm base must not be 1', 'domain_error')
    try:
        return div_values(ln_x, ln_b)
    except CalculatorError:
        raise


# ---------------------------------------------------------------------------
# Trigonometry with exact special angles
# ---------------------------------------------------------------------------

_TRIG_DEG: Dict[int, Tuple[Any, Any]] = {}


def _build_trig_table() -> None:
    zero = Fraction(0)
    one = Fraction(1)
    half = Fraction(1, 2)
    s2 = _sym_sqrt_fraction(Fraction(2))
    s3 = _sym_sqrt_fraction(Fraction(3))
    s6 = _sym_sqrt_fraction(Fraction(6))
    quarter = Fraction(1, 4)

    def mul(a, b):
        return _exact_mul(a, b)

    base = {
        0: (zero, one),
        15: (mul(_exact_add(s6, _exact_neg(s2)), quarter), mul(_exact_add(s6, s2), quarter)),
        30: (half, mul(s3, half)),
        45: (mul(s2, half), mul(s2, half)),
        60: (mul(s3, half), half),
        75: (mul(_exact_add(s6, s2), quarter), mul(_exact_add(s6, _exact_neg(s2)), quarter)),
        90: (one, zero),
    }
    for k in range(25):
        deg = k * 15
        if deg <= 90:
            s, c = base[deg]
        elif deg <= 180:
            t = 180 - deg
            s, c = base[t]
            c = _exact_neg(c)
        elif deg <= 270:
            t = deg - 180
            s, c = base[t]
            s = _exact_neg(s)
            c = _exact_neg(c)
        else:
            t = 360 - deg
            s, c = base[t]
            s = _exact_neg(s)
        _TRIG_DEG[deg % 360] = (s, c)


_build_trig_table()


def _trig_exact_deg(deg: Fraction, fn: str) -> Any:
    """Exact sin/cos/tan for rational degrees in multiples of 15, else None."""
    if not isinstance(deg, Fraction):
        deg = Fraction(deg)
    if deg.denominator != 1:
        return None
    d = int(deg) % 360
    if d % 15 != 0 or d not in _TRIG_DEG:
        return None
    s, c = _TRIG_DEG[d]
    if fn == 'sin':
        return s
    if fn == 'cos':
        return c
    if fn == 'tan':
        if _is_zero(c):
            raise CalculatorError('tan is undefined at this angle', 'domain_error')
        return _exact_div(s, c)
    raise ValueError(fn)


def _angle_exact_degrees(angle: Any, mode: str) -> Optional[Fraction]:
    """If ``angle`` (in ``mode``) is an exact multiple of 15 degrees, return degrees."""
    if mode == 'deg':
        f = _as_fraction(angle)
        if f is not None:
            return f
        return None
    if mode == 'grad':
        f = _as_fraction(angle)
        if f is not None:
            return f * Fraction(9, 10)
        return None
    # radians
    if isinstance(angle, int):
        angle = Fraction(angle)
    if isinstance(angle, Fraction):
        return angle * 180 if angle == 0 else None
    q = _is_pi_multiple(angle)
    if q is not None:
        return q * 180
    return None


def _mode_radians_factor(mode: str) -> float:
    if mode == 'deg':
        return math.pi / 180.0
    if mode == 'grad':
        return math.pi / 200.0
    return 1.0


def _to_radians_complex(angle: Any, mode: str) -> complex:
    return _to_complex(angle) * _mode_radians_factor(mode)


def _angle_from_degrees(deg: Fraction, mode: str) -> Any:
    deg = Fraction(deg)
    if mode == 'deg':
        return deg
    if mode == 'grad':
        return deg * Fraction(10, 9)
    # radians as a rational multiple of pi
    q = deg / 180
    if q == 0:
        return Fraction(0)
    return _sym_from_terms_dict({((('pi',), Fraction(1)),): q})


def _radians_to_mode(value: Any, mode: str) -> Any:
    if mode == 'rad':
        return value
    factor = 180.0 / math.pi if mode == 'deg' else 200.0 / math.pi
    if isinstance(value, complex):
        return _clean_numeric(value * factor)
    return float(value) * factor


def _trig_numeric(fn: str, angle: Any, mode: str, complex_mode: bool) -> Any:
    z = _to_radians_complex(angle, mode)
    if z.imag != 0 and not complex_mode:
        raise CalculatorError('Complex trigonometric functions require complex mode', 'complex_disabled')
    try:
        if z.imag == 0:
            x = z.real
            if fn == 'sin':
                res = math.sin(x)
            elif fn == 'cos':
                res = math.cos(x)
            elif fn == 'tan':
                res = math.tan(x)
            elif fn == 'sec':
                res = 1.0 / math.cos(x)
            elif fn == 'csc':
                res = 1.0 / math.sin(x)
            elif fn == 'cot':
                res = 1.0 / math.tan(x)
            else:
                raise ValueError(fn)
            # Snap rounding noise for angles that are effectively multiples of pi/2
            if abs(res) < 1e-14 and abs(x) > 1e-9:
                res = 0.0
            return res
        cfn = {'sin': cmath.sin, 'cos': cmath.cos, 'tan': cmath.tan,
               'sec': lambda w: 1 / cmath.cos(w), 'csc': lambda w: 1 / cmath.sin(w),
               'cot': lambda w: 1 / cmath.tan(w)}[fn]
        return _clean_numeric(cfn(z))
    except ZeroDivisionError:
        raise CalculatorError(f'{fn} is undefined at this angle', 'domain_error')


def trig_value(fn: str, angle: Any, mode: str = 'rad', complex_mode: bool = True,
               exact_flag: Optional[List[bool]] = None) -> Any:
    if isinstance(angle, (Matrix, Quantity, str)):
        raise CalculatorError(f'{fn} expects a number', 'invalid_arguments')
    try:
        deg = _angle_exact_degrees(angle, mode)
    except Exception:
        deg = None
    if deg is not None:
        exact = _trig_exact_deg(deg, fn)
        if exact is not None:
            if exact_flag is not None:
                exact_flag[0] = True
            return exact
    return _trig_numeric(fn, angle, mode, complex_mode)


def _inverse_trig_exact_deg(x: Any, fn: str) -> Optional[Fraction]:
    """Exact result in degrees for asin/acos/atan when x is a table value."""
    if not _is_exact(x):
        return None
    if fn == 'asin':
        fx = _as_fraction(x)
        if fx is not None and abs(fx) <= 1:
            for d in range(0, 91, 15):
                s = _TRIG_DEG[d][0]
                if _exact_equal(Fraction(fx), s):
                    return Fraction(d)
            return None
        for d in range(0, 91, 15):
            s = _TRIG_DEG[d][0]
            if _exact_equal(x, s):
                return Fraction(d)
            if _exact_equal(x, _exact_neg(s)):
                return Fraction(-d)
        return None
    if fn == 'acos':
        for d in range(0, 91, 15):
            c = _TRIG_DEG[d][1]
            if _exact_equal(x, c):
                return Fraction(d)
            if _exact_equal(x, _exact_neg(c)):
                return Fraction(180 - d)
        return None
    if fn == 'atan':
        for d in range(0, 90, 15):
            s, c = _TRIG_DEG[d]
            t = _exact_div(s, c)
            if _exact_equal(x, t):
                return Fraction(d)
            if _exact_equal(x, _exact_neg(t)):
                return Fraction(-d)
        return None
    return None


def inverse_trig_value(fn: str, x: Any, mode: str = 'rad', complex_mode: bool = True,
                       exact_flag: Optional[List[bool]] = None) -> Any:
    if isinstance(x, (Matrix, Quantity, str)):
        raise CalculatorError(f'{fn} expects a number', 'invalid_arguments')
    deg = _inverse_trig_exact_deg(x, fn)
    if deg is not None:
        if exact_flag is not None:
            exact_flag[0] = True
        return _angle_from_degrees(deg, mode)
    z = _to_complex(x)
    funcs = {'asin': cmath.asin, 'acos': cmath.acos, 'atan': cmath.atan}
    if z.imag == 0:
        r = z.real
        if fn == 'asin' and abs(r) <= 1:
            return _radians_to_mode(math.asin(r), mode) if mode == 'rad' else _radians_to_mode(math.asin(r), mode)
        if fn == 'acos' and abs(r) <= 1:
            return _radians_to_mode(math.acos(r), mode)
        if fn == 'atan':
            return math.atan(r) if mode == 'rad' else _radians_to_mode(math.atan(r), mode)
        if not complex_mode:
            raise CalculatorError(f'{fn} is outside its real domain; enable complex mode', 'domain_error')
    if not complex_mode:
        raise CalculatorError(f'{fn} requires complex mode', 'domain_error')
    res = funcs[fn](z)
    if mode != 'rad':
        factor = 180.0 / math.pi if mode == 'deg' else 200.0 / math.pi
        res = res * factor
    return _clean_numeric(res)


def atan2_value(y: Any, x: Any, mode: str = 'rad', complex_mode: bool = True,
                exact_flag: Optional[List[bool]] = None) -> Any:
    fy, fx = _as_fraction(y), _as_fraction(x)
    if fy is not None and fx is not None:
        if fy == 0 and fx == 0:
            raise CalculatorError('atan2(0, 0) is undefined', 'domain_error')
        deg: Optional[Fraction] = None
        if fy == 0:
            deg = Fraction(0) if fx > 0 else Fraction(180)
        elif fx == 0:
            deg = Fraction(90) if fy > 0 else Fraction(-90)
        elif abs(fy) == abs(fx):
            if fx > 0:
                deg = Fraction(45) if fy > 0 else Fraction(-45)
            else:
                deg = Fraction(135) if fy > 0 else Fraction(-135)
        if deg is not None:
            if exact_flag is not None:
                exact_flag[0] = True
            return _angle_from_degrees(deg, mode)
    zy, zx = _to_complex(y), _to_complex(x)
    if zy.imag != 0 or zx.imag != 0:
        raise CalculatorError('atan2 expects real arguments', 'invalid_arguments')
    theta = math.atan2(zy.real, zx.real)
    return theta if mode == 'rad' else _radians_to_mode(theta, mode)


def hyperbolic_value(fn: str, x: Any, complex_mode: bool = True) -> Any:
    if isinstance(x, (Matrix, Quantity, str)):
        raise CalculatorError(f'{fn} expects a number', 'invalid_arguments')
    z = _to_complex(x)
    if z.imag == 0 and fn in ('sinh', 'cosh', 'tanh'):
        r = z.real
        if r == 0:
            return Fraction(0) if fn in ('sinh', 'tanh') else Fraction(1)
        func = {'sinh': math.sinh, 'cosh': math.cosh, 'tanh': math.tanh}[fn]
        try:
            return func(r)
        except OverflowError:
            return math.copysign(math.inf, r) if fn != 'cosh' else math.inf
    if z.imag == 0 and fn in ('asinh', 'acosh', 'atanh'):
        r = z.real
        if fn == 'asinh':
            if r == 0:
                return Fraction(0)
            return math.asinh(r)
        if fn == 'acosh':
            if r == 1:
                return Fraction(0)
            if r < 1:
                if not complex_mode:
                    raise CalculatorError('acosh is outside its real domain; enable complex mode', 'domain_error')
                return _clean_numeric(cmath.acosh(complex(r, 0)))
            return math.acosh(r)
        if fn == 'atanh':
            if r == 0:
                return Fraction(0)
            if abs(r) >= 1:
                if not complex_mode:
                    raise CalculatorError('atanh is outside its real domain; enable complex mode', 'domain_error')
                return _clean_numeric(cmath.atanh(complex(r, 0)))
            return math.atanh(r)
    if z.imag != 0 and not complex_mode:
        raise CalculatorError('Complex hyperbolic functions require complex mode', 'complex_disabled')
    cfunc = {'sinh': cmath.sinh, 'cosh': cmath.cosh, 'tanh': cmath.tanh,
             'asinh': cmath.asinh, 'acosh': cmath.acosh, 'atanh': cmath.atanh}[fn]
    return _clean_numeric(cfunc(z))


def degrees_value(x: Any) -> Any:
    q = _is_pi_multiple(x)
    if q is not None:
        return q * 180
    if _is_zero(x):
        return Fraction(0)
    return _to_float(x) * 180.0 / math.pi


def radians_value(x: Any) -> Any:
    f = _as_fraction(x)
    if f is not None:
        if f == 0:
            return Fraction(0)
        return _sym_from_terms_dict({((('pi',), Fraction(1)),): f / 180})
    return _to_float(x) * math.pi / 180.0


def gradians_value(x: Any) -> Any:
    q = _is_pi_multiple(x)
    if q is not None:
        return q * 200
    if _is_zero(x):
        return Fraction(0)
    return _to_float(x) * 200.0 / math.pi


def complex_parts(z: Any) -> Tuple[Any, Any]:
    """Split a value into exact/numeric real and imaginary parts."""
    if isinstance(z, Gaussian):
        return z.re, z.im
    if isinstance(z, SymExpr):
        terms = dict(z.terms)
        re_terms = {}
        im_terms = {}
        i_basis = (('i',), Fraction(1))
        for basis, c in terms.items():
            bd = dict(basis)
            ie = bd.pop(('i',), Fraction(0))
            if ie == 0:
                re_terms[basis] = re_terms.get(basis, Fraction(0)) + c
            elif ie == 1:
                new_basis = tuple(sorted(bd.items(), key=lambda kv: _basis_sort(kv[0])))
                im_terms[new_basis] = im_terms.get(new_basis, Fraction(0)) + c
            else:
                # higher powers of i were normalised already; fall back numerically
                zc = _sym_approx(z)
                return zc.real, zc.imag
        return _sym_from_terms_dict(re_terms), _sym_from_terms_dict(im_terms)
    if isinstance(z, (int, Fraction)):
        return z, Fraction(0)
    zc = _to_complex(z)
    return zc.real, zc.imag


# ---------------------------------------------------------------------------
# Number and expression formatting
# ---------------------------------------------------------------------------

@dataclass
class FormatOptions:
    precision: int = DEFAULT_PRECISION
    number_format: str = 'normal'
    rounding: str = 'half_up'
    exact_mode: str = 'auto'
    complex_format: str = 'rect'
    angle_mode: str = 'rad'
    base: int = 10
    base_prefix: bool = False


_ROUNDING_MAP = {
    'half_up': ROUND_HALF_UP,
    'half_even': ROUND_HALF_EVEN,
    'down': 'ROUND_DOWN',
    'up': 'ROUND_UP',
    'ceiling': 'ROUND_CEILING',
    'floor': 'ROUND_FLOOR',
}


def _rounding_const(name: str):
    import decimal
    return getattr(decimal, _ROUNDING_MAP.get(name, ROUND_HALF_UP)) if isinstance(_ROUNDING_MAP.get(name), str) else _ROUNDING_MAP.get(name, ROUND_HALF_UP)


def _strip_decimal_zeros(s: str) -> str:
    if '.' in s:
        s = s.rstrip('0').rstrip('.')
    if s in ('', '-0', '+0'):
        return '0'
    return s


def _decimal_to_string(d: Decimal, precision: int = DEFAULT_PRECISION,
                       style: str = 'normal', rounding: str = 'half_up') -> str:
    if d.is_nan():
        return 'NaN'
    if d.is_infinite():
        return '∞' if d > 0 else '-∞'
    if d == 0:
        return '0'
    rm = _rounding_const(rounding)
    sign = '-' if d < 0 else ''
    d = abs(d)
    precision = max(1, int(precision))
    adjusted = d.adjusted()

    def fixed_from(mant: Decimal, digits: int) -> str:
        # Round mantissa to `digits` significant digits and print plainly.
        shift = digits - 1 - mant.adjusted()
        q = Decimal(1).scaleb(-shift)
        try:
            rounded = mant.quantize(q, rounding=rm)
        except Exception:
            rounded = mant
        return _strip_decimal_zeros(format(rounded, 'f'))

    if style == 'engineering':
        exp3 = int(math.floor(adjusted / 3.0) * 3)
        mant = d.scaleb(-exp3)
        mant = Decimal(fixed_from(mant, precision))
        if mant >= 1000:
            mant = mant / 1000
            exp3 += 3
        return f'{sign}{_strip_decimal_zeros(format(mant, "f"))}e{exp3:+03d}'

    if style == 'scientific' or (style == 'normal' and (adjusted < -4 or adjusted >= precision)):
        mant = d.scaleb(-adjusted)
        mant_str = fixed_from(mant, precision)
        if Decimal(mant_str) >= 10:
            adjusted += 1
            mant = d.scaleb(-adjusted)
            mant_str = fixed_from(mant, precision)
        return f'{sign}{mant_str}e{adjusted:+03d}'

    fixed = fixed_from(d, precision)
    if Decimal(fixed) >= Decimal(10) ** precision:
        adjusted += 1
        mant = d.scaleb(-adjusted)
        mant_str = fixed_from(mant, precision)
        return f'{sign}{mant_str}e{adjusted:+03d}'
    return sign + fixed


def _fraction_decimal(f: Fraction, precision: int = DEFAULT_PRECISION) -> Decimal:
    prec = max(20, int(precision) + 15)
    with localcontext() as ctx:
        ctx.prec = prec
        return Decimal(f.numerator) / Decimal(f.denominator)


def _float_decimal(x: float) -> Decimal:
    if math.isnan(x):
        return Decimal('NaN')
    if math.isinf(x):
        return Decimal('Infinity') if x > 0 else Decimal('-Infinity')
    return Decimal(repr(float(x)))


def format_float(x: float, precision: int = DEFAULT_PRECISION, style: str = 'normal',
                 rounding: str = 'half_up') -> str:
    """Format a float with significant-digit precision and number style."""
    return _decimal_to_string(_float_decimal(x), precision, style, rounding)


def format_fraction_decimal(f: Fraction, precision: int = DEFAULT_PRECISION,
                            style: str = 'normal', rounding: str = 'half_up') -> str:
    return _decimal_to_string(_fraction_decimal(f, precision), precision, style, rounding)


def _decimal_to_latex(s: str) -> str:
    if s in ('∞', '-∞'):
        return r'\infty' if s == '∞' else r'-\infty'
    if s == 'NaN':
        return r'\mathrm{NaN}'
    m = re.fullmatch(r'(-?\d+(?:\.\d+)?)[eE]([+-]?\d+)', s)
    if m:
        return f'{m.group(1)} \\times 10^{{{int(m.group(2))}}}'
    return s


def fmt_fraction_plain(f: Fraction) -> str:
    f = Fraction(f)
    if f.denominator == 1:
        return str(f.numerator)
    return f'{f.numerator}/{f.denominator}'


def fmt_fraction_latex(f: Fraction) -> str:
    f = Fraction(f)
    if f.denominator == 1:
        return str(f.numerator)
    if f.numerator < 0:
        return f'-\\frac{{{abs(f.numerator)}}}{{{f.denominator}}}'
    return f'\\frac{{{f.numerator}}}{{{f.denominator}}}'


def _exact_sign(v: Any) -> int:
    if isinstance(v, int):
        return (v > 0) - (v < 0)
    if isinstance(v, Fraction):
        return (v > 0) - (v < 0)
    if isinstance(v, Gaussian):
        if v.im == 0:
            return (v.re > 0) - (v.re < 0)
        return 0
    if isinstance(v, SymExpr):
        approx = _sym_approx(v)
        if approx.imag != 0:
            return 0
        if approx.real > 0:
            return 1
        if approx.real < 0:
            return -1
        return 0
    if isinstance(v, (int, float)):
        return (v > 0) - (v < 0)
    return 0


def _is_one_exact(v: Any) -> bool:
    f = _as_fraction(v)
    return f is not None and f == 1


def _fmt_sym_factor(key: Tuple, exp: Fraction, latex: bool) -> str:
    kind = key[0]
    if kind == 'pi':
        base_p, base_l = 'π', r'\pi'
    elif kind == 'e':
        base_p, base_l = 'e', 'e'
    elif kind == 'i':
        base_p, base_l = 'i', 'i'
    elif kind == 'sqrt':
        d = key[1]
        base_p, base_l = f'√{d}', rf'\sqrt{{{d}}}'
        # sqrt keys carry exponent 1 after normalisation
        if exp == 1:
            return base_l if latex else base_p
        # fall back to (sqrt(d))^exp
    elif kind == 'pi_half':
        base_p, base_l = '√π', r'\sqrt{\pi}'
    else:
        base_p = base_l = str(key[0])
    if exp == 1:
        return base_l if latex else base_p
    if exp.denominator == 1:
        e_p = str(exp.numerator)
        e_l = e_p
    else:
        e_p = f'({exp.numerator}/{exp.denominator})'
        e_l = rf'\frac{{{exp.numerator}}}{{{exp.denominator}}}'
    if kind in ('pi', 'e') and exp == Fraction(1, 2):
        return rf'\sqrt{{{base_l}}}' if latex else f'√{base_p}'
    if latex:
        return f'{base_l}^{{{e_l}}}'
    return f'{base_p}^{e_p}'


def _fmt_sym_term(basis: Tuple, coeff: Fraction, latex: bool) -> Tuple[str, str]:
    """Return (numerator, denominator) strings for |coeff| * basis."""
    p = coeff.numerator
    q = coeff.denominator
    num_factors_p: List[str] = []
    num_factors_l: List[str] = []
    den_factors_p: List[str] = []
    den_factors_l: List[str] = []
    for key, exp in basis:
        if key[0] == 'sqrt':
            if exp >= 0:
                (num_factors_l if latex else num_factors_p).append(_fmt_sym_factor(key, exp, latex))
            else:
                (den_factors_l if latex else den_factors_p).append(_fmt_sym_factor(key, -exp, latex))
        elif exp > 0:
            (num_factors_l if latex else num_factors_p).append(_fmt_sym_factor(key, exp, latex))
        elif exp < 0:
            (den_factors_l if latex else den_factors_p).append(_fmt_sym_factor(key, -exp, latex))
    if latex:
        num_basis = r'\,'.join(num_factors_l)
        den_basis = r'\,'.join(den_factors_l)
        if p != 1:
            num = f'{p}{num_basis}'
        else:
            num = num_basis if num_basis else '1'
        den_parts = []
        if q != 1:
            den_parts.append(str(q))
        if den_basis:
            den_parts.append(den_basis)
        den = ''.join(den_parts)
        if not den:
            return num, ''
        return num, den
    num_basis = '·'.join(num_factors_p)
    den_basis = '·'.join(den_factors_p)
    if p != 1:
        num = f'{p}{num_basis}' if num_basis else str(p)
    else:
        num = num_basis if num_basis else '1'
    den_parts = []
    if q != 1:
        den_parts.append(str(q))
    if den_basis:
        den_parts.append(den_basis)
    if not den_parts:
        return num, ''
    den = '·'.join(den_parts)
    if len(den_parts) > 1:
        den = f'({den})'
    return num, den


def format_sym(sym: SymExpr, latex: bool = False) -> str:
    """Format a SymExpr in calculator plain notation or LaTeX."""
    if not sym.terms:
        return '0'
    parts: List[str] = []
    for idx, (basis, coeff) in enumerate(sym.terms):
        neg = coeff < 0
        abs_coeff = -coeff if neg else coeff
        num, den = _fmt_sym_term(basis, abs_coeff, latex)
        if latex:
            term = f'\\frac{{{num}}}{{{den}}}' if den else num
        else:
            term = f'{num}/{den}' if den else num
        if idx == 0:
            parts.append(('-' if neg else '') + term)
        else:
            parts.append((' - ' if neg else ' + ') + term)
    out = ''.join(parts)
    return out


def _fmt_gaussian_components(re: Any, im: Any, latex: bool) -> str:
    """Format exact real/imag parts as a+bi (parts may be Fraction or SymExpr)."""
    def fmt_part(v: Any) -> str:
        if isinstance(v, Fraction) or isinstance(v, int):
            return fmt_fraction_latex(v) if latex else fmt_fraction_plain(v)
        if isinstance(v, SymExpr):
            return format_sym(v, latex)
        return str(v)

    re_zero = _is_zero(re)
    im_zero = _is_zero(im)
    if im_zero:
        return fmt_part(re)
    im_sign = _exact_sign(im)
    abs_im = neg_value(im) if im_sign < 0 else im
    im_str = fmt_part(abs_im)
    im_is_sum = isinstance(abs_im, SymExpr) and len(abs_im.terms) > 1
    if _is_one_exact(abs_im):
        im_body = 'i'
    elif latex:
        sep = ' ' if im_str and im_str[-1].isalpha() else ''
        if im_is_sum:
            im_body = f'({im_str}){sep}i'
        else:
            im_body = f'{im_str}{sep}i'
    else:
        if im_is_sum or '/' in im_str or '·' in im_str or '^' in im_str or ' ' in im_str:
            im_body = f'({im_str})i'
        else:
            im_body = f'{im_str}i'
    if re_zero:
        return ('-' if im_sign < 0 else '') + im_body
    re_str = fmt_part(re)
    if latex:
        sign = ' - ' if im_sign < 0 else ' + '
    else:
        sign = '-' if im_sign < 0 else '+'
    return f'{re_str}{sign}{im_body}'


def format_gaussian(z: Gaussian, latex: bool = False) -> str:
    return _fmt_gaussian_components(z.re, z.im, latex)


def _sym_has_complex(sym: SymExpr) -> bool:
    for basis, _ in sym.terms:
        for key, exp in basis:
            if key[0] == 'i' and exp != 0:
                return True
    return False


def format_complex_value(z: Any, opts: FormatOptions, exact: bool = True,
                         latex: bool = False) -> str:
    """Format a complex value; exact parts are used when ``exact`` is True."""
    if exact:
        if isinstance(z, Gaussian):
            return format_gaussian(z, latex)
        if isinstance(z, SymExpr):
            if latex:
                # format via splitting terms into real and imaginary bases
                return _format_sym_complex_exact(z, latex=True)
            return _format_sym_complex_exact(z, latex=False)
    zc = _to_complex(z)
    return format_complex_float(zc, opts, latex)


def _format_sym_complex_exact(sym: SymExpr, latex: bool) -> str:
    re_v, im_v = complex_parts(sym)
    return _fmt_gaussian_components(re_v, im_v, latex)


def _snap_complex(z: complex, precision: int) -> complex:
    if z == 0:
        return z
    mag = abs(z)
    tol = max(1e-15, 10.0 ** (-max(3, min(precision, 14)))) * max(mag, 1e-300)
    re, im = z.real, z.imag
    if abs(im) <= tol * 10:
        im = 0.0
    if abs(re) <= tol * 10 and im != 0:
        re = 0.0
    return complex(re, im)


def format_complex_float(z: complex, opts: FormatOptions, latex: bool = False) -> str:
    z = _snap_complex(z, opts.precision)
    re, im = z.real, z.imag
    if im == 0:
        return _decimal_to_latex(format_float(re, opts.precision, opts.number_format, opts.rounding)) if latex else format_float(re, opts.precision, opts.number_format, opts.rounding)
    re_zero = (re == 0)
    re_str = format_float(re, opts.precision, opts.number_format, opts.rounding)
    im_str = format_float(abs(im), opts.precision, opts.number_format, opts.rounding)
    if abs(abs(im) - 1.0) == 0:
        im_body = 'i'
    else:
        im_body = f'{im_str}i'
    if re_zero:
        out = ('-' if im < 0 else '') + im_body
    else:
        sign = (' - ' if im < 0 else ' + ') if latex else ('-' if im < 0 else '+')
        out = f'{re_str}{sign}{im_body}'
    if latex:
        return _latex_complex_approx(out)
    return out


def _latex_complex_approx(s: str) -> str:
    # Convert e-notation exponents inside formatted complex output
    return re.sub(r'(-?\d+(?:\.\d+)?)e([+-]?\d+)', lambda m: f'{m.group(1)} \\times 10^{{{int(m.group(2))}}}', s)


def polar_form(z: Any, opts: FormatOptions) -> str:
    zc = _to_complex(z)
    r = abs(zc)
    theta_rad = math.atan2(zc.imag, zc.real)
    unit = opts.angle_mode
    if unit == 'deg':
        theta = theta_rad * 180.0 / math.pi
        symbol = '°'
    elif unit == 'grad':
        theta = theta_rad * 200.0 / math.pi
        symbol = ' grad'
    else:
        theta = theta_rad
        symbol = ' rad'
    r_str = format_float(r, opts.precision, opts.number_format, opts.rounding)
    t_str = format_float(theta, opts.precision, opts.number_format, opts.rounding)
    return f'{r_str}∠{t_str}{symbol}'


def _format_base_integer(n: int, base: int, prefix: bool = False) -> str:
    if base < 2 or base > 36:
        raise CalculatorError('Base must be between 2 and 36', 'invalid_base')
    digits = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    neg = n < 0
    n = abs(int(n))
    if n == 0:
        s = '0'
    else:
        out = []
        while n:
            n, r = divmod(n, base)
            out.append(digits[r])
        s = ''.join(reversed(out))
    if prefix:
        pre = {2: '0b', 8: '0o', 16: '0x'}.get(base, f'{base}#')
        s = pre + s
    return ('-' + s) if neg else s


def format_matrix_entry(v: Any, opts: FormatOptions) -> str:
    """Plain one-line formatting for a matrix entry (no outer brackets)."""
    if isinstance(v, Matrix):
        return format_matrix_entry_plain(v, opts)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, Fraction):
        if opts.base != 10 and v.denominator == 1:
            return _format_base_integer(v.numerator, opts.base, opts.base_prefix)
        return fmt_fraction_plain(v)
    if isinstance(v, Gaussian):
        return format_gaussian(v)
    if isinstance(v, SymExpr):
        if _sym_has_complex(v):
            return _format_sym_complex_exact(v, False)
        return format_sym(v)
    if isinstance(v, complex):
        return format_complex_float(v, opts)
    if isinstance(v, float):
        if math.isnan(v):
            return 'NaN'
        if math.isinf(v):
            return '∞' if v > 0 else '-∞'
        return format_float(v, opts.precision, 'normal', opts.rounding)
    if isinstance(v, Quantity):
        return f'{format_matrix_entry(v.value, opts)} {v.unit.name}'
    if isinstance(v, str):
        return v
    return str(v)


def format_matrix_entry_plain(mat: Matrix, opts: FormatOptions) -> str:
    return '[' + ', '.join('[' + ', '.join(format_matrix_entry(x, opts) for x in row) + ']' for row in mat.rows) + ']'


def format_matrix_latex(mat: Matrix) -> str:
    rows = []
    for row in mat.rows:
        cells = []
        for x in row:
            if isinstance(x, (int, Fraction)):
                cells.append(fmt_fraction_latex(x))
            elif isinstance(x, Gaussian):
                cells.append(format_gaussian(x, latex=True))
            elif isinstance(x, SymExpr):
                cells.append(format_sym(x, latex=True) if not _sym_has_complex(x) else _format_sym_complex_exact(x, True))
            elif isinstance(x, complex):
                cells.append(_latex_complex_approx(format_complex_float(x, FormatOptions())))
            elif isinstance(x, float):
                cells.append(str(format_float(x)))
            else:
                cells.append(str(x))
        rows.append(' & '.join(cells))
    return r'\begin{pmatrix} ' + r' \\ '.join(rows) + r' \end{pmatrix}'


def _safe_float(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (OverflowError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def value_to_json(v: Any) -> Any:
    """Convert a calculator value into plain JSON-compatible data."""
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, Fraction):
        if v.denominator == 1:
            return v.numerator
        return _safe_float(v)
    if isinstance(v, Gaussian):
        return {'re': _safe_float(v.re), 'im': _safe_float(v.im)}
    if isinstance(v, SymExpr):
        z = _sym_approx(v)
        if z.imag == 0:
            return _safe_float(z.real)
        return {'re': _safe_float(z.real), 'im': _safe_float(z.imag)}
    if isinstance(v, complex):
        return {'re': _safe_float(v.real), 'im': _safe_float(v.imag)}
    if isinstance(v, float):
        return _safe_float(v)
    if isinstance(v, Matrix):
        return [[value_to_json(x) for x in row] for row in v.rows]
    if isinstance(v, Quantity):
        return _safe_float(v.value)
    if isinstance(v, str):
        return v
    return None


# ---------------------------------------------------------------------------
# Input normalisation, tokenizer and parser
# ---------------------------------------------------------------------------

_VULGAR_FRACTIONS = {
    '½': ('1', '2'), '⅓': ('1', '3'), '⅔': ('2', '3'), '¼': ('1', '4'), '¾': ('3', '4'),
    '⅕': ('1', '5'), '⅖': ('2', '5'), '⅗': ('3', '5'), '⅘': ('4', '5'), '⅙': ('1', '6'),
    '⅚': ('5', '6'), '⅛': ('1', '8'), '⅜': ('3', '8'), '⅝': ('5', '8'), '⅞': ('7', '8'),
    '⅐': ('1', '7'), '⅑': ('1', '9'), '⅒': ('1', '10'),
}

_SUPERSCRIPT = {'⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6',
               '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-'}

_UNICODE_REPLACEMENTS = {
    '×': '*', '·': '*', '∙': '*', '⋅': '*', '∗': '*', '⨯': '*',
    '÷': '/', '⁄': '/', '∕': '/',
    '−': '-', '–': '-', '—': '-', '‒': '-', '﹣': '-',
    '＋': '+', '－': '-', '＊': '*', '／': '/', '（': '(', '）': ')',
    '［': '[', '］': ']', '，': ',', '；': ';', '＝': '=',
    'π': 'pi', 'τ': 'tau', 'φ': 'phi', 'ϕ': 'phi', '∞': 'inf',
    'θ': 'theta', 'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta',
    'ε': 'epsilon', 'λ': 'lambda', 'μ': 'mu', 'ρ': 'rho', 'σ': 'sigma',
    'ω': 'omega', 'Δ': 'Delta', 'Σ': 'Sigma', 'Ω': 'Omega',
    '−': '-', '′': "'",
}
for _i in range(10):
    _UNICODE_REPLACEMENTS[chr(0xFF10 + _i)] = str(_i)
del _i


def _find_matching_brace(s: str, i: int) -> int:
    depth = 0
    j = i
    n = len(s)
    while j < n:
        ch = s[j]
        if ch == '\\':
            j += 2
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return -1


def _read_group(s: str, i: int, base: int) -> Tuple[str, int, int]:
    if i >= len(s) or s[i] != '{':
        raise CalculatorError('Expected "{" in LaTeX input', 'parse_error', base + min(i, len(s)), 1)
    close = _find_matching_brace(s, i)
    if close < 0:
        raise CalculatorError('Missing closing brace in LaTeX input', 'parse_error', base + i, 1)
    return s[i + 1:close], i + 1, close + 1


def _split_with_offsets(s: str, sep: str) -> List[Tuple[str, int]]:
    parts: List[Tuple[str, int]] = []
    start = 0
    while True:
        idx = s.find(sep, start)
        if idx < 0:
            parts.append((s[start:], start))
            break
        parts.append((s[start:idx], start))
        start = idx + len(sep)
    return parts


def _latex_scan(s: str, base: int) -> List[Tuple[str, int]]:
    out: List[Tuple[str, int]] = []

    def emit(text: str, orig: int) -> None:
        for ch in text:
            out.append((ch, orig))

    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == '\\':
            if i + 1 >= n:
                i += 1
                continue
            nxt = s[i + 1]
            if nxt.isalpha():
                j = i + 1
                while j < n and s[j].isalpha():
                    j += 1
                cmd = s[i + 1:j]
                if cmd in ('frac', 'dfrac', 'tfrac'):
                    k = j
                    while k < n and s[k].isspace():
                        k += 1
                    g1, c1, k = _read_group(s, k, base)
                    while k < n and s[k].isspace():
                        k += 1
                    g2, c2, k = _read_group(s, k, base)
                    emit('((', base + i)
                    out.extend(_latex_scan(g1, base + c1))
                    emit(')/(', base + i)
                    out.extend(_latex_scan(g2, base + c2))
                    emit('))', base + i)
                    i = k
                    continue
                if cmd == 'sqrt':
                    k = j
                    while k < n and s[k].isspace():
                        k += 1
                    root_index = None
                    root_start = k
                    if k < n and s[k] == '[':
                        close = s.find(']', k + 1)
                        if close < 0:
                            raise CalculatorError('Missing "]" in square root', 'parse_error', base + k, 1)
                        root_index = s[k + 1:close]
                        root_start = k + 1
                        k = close + 1
                        while k < n and s[k].isspace():
                            k += 1
                    if k < n and s[k] == '{':
                        g, cg, k = _read_group(s, k, base)
                        inner = _latex_scan(g, base + cg)
                    elif k < n:
                        g = s[k]
                        cg = k
                        k += 1
                        inner = [(g, base + cg)]
                    else:
                        raise CalculatorError('Missing argument to square root', 'parse_error', base + i, 1)
                    if root_index is not None:
                        emit('root(', base + i)
                        out.extend(inner)
                        emit(',', base + i)
                        out.extend(_latex_scan(root_index, base + root_start))
                        emit(')', base + i)
                    else:
                        emit('sqrt(', base + i)
                        out.extend(inner)
                        emit(')', base + i)
                    i = k
                    continue
                if cmd == 'begin':
                    k = j
                    while k < n and s[k].isspace():
                        k += 1
                    if k < n and s[k] == '{':
                        env, _, k = _read_group(s, k, base)
                    else:
                        env = ''
                    if env == 'array':
                        kk = k
                        while kk < n and s[kk].isspace():
                            kk += 1
                        if kk < n and s[kk] == '{':
                            _, _, k = _read_group(s, kk, base)
                    end_marker = '\\end{' + env + '}'
                    end_pos = s.find(end_marker, k)
                    if end_pos < 0:
                        raise CalculatorError(f'Missing \\end{{{env}}}', 'parse_error', base + i, 1)
                    body = s[k:end_pos]
                    body_base = base + k
                    if env in ('matrix', 'pmatrix', 'bmatrix', 'Bmatrix', 'vmatrix', 'Vmatrix', 'smallmatrix', 'array'):
                        rows = _split_with_offsets(body, '\\\\')
                        row_parts: List[List[List[Tuple[str, int]]]] = []
                        for row_text, row_off in rows:
                            cells = _split_with_offsets(row_text, '&')
                            cell_parts = [_latex_scan(cell_text, body_base + row_off + cell_off)
                                          for cell_text, cell_off in cells]
                            row_parts.append(cell_parts)
                        emit('[[', base + i)
                        for ri, row in enumerate(row_parts):
                            if ri:
                                emit('],[', base + i)
                            for ci, cell in enumerate(row):
                                if ci:
                                    emit(',', base + i)
                                out.extend(cell)
                        emit(']]', base + i)
                    else:
                        out.extend(_latex_scan(body, body_base))
                    i = end_pos + len(end_marker)
                    continue
                if cmd in ('left', 'right'):
                    k = j
                    while k < n and s[k].isspace():
                        k += 1
                    if k < n and s[k] == '.':
                        k += 1
                    elif k < n and s[k] == '\\':
                        kk = k + 1
                        if kk < n and s[kk] in '{}':
                            out.append(('(' if s[kk] == '{' else ')', base + kk))
                            k = kk + 1
                        elif kk < n and s[kk].isalpha():
                            while kk < n and s[kk].isalpha():
                                kk += 1
                            k = kk
                    elif k < n and s[k] in '()[]|':
                        out.append((s[k], base + k))
                        k += 1
                    i = k
                    continue
                if cmd in ('mathrm', 'text', 'textbf', 'textit', 'operatorname', 'mathbf', 'mathit',
                           'mathsf', 'mathbb', 'mathcal', 'boldsymbol', 'mbox'):
                    k = j
                    while k < n and s[k].isspace():
                        k += 1
                    if k < n and s[k] == '{':
                        g, cg, k = _read_group(s, k, base)
                        out.extend(_latex_scan(g, base + cg))
                    i = k
                    continue
                simple = {
                    'cdot': '*', 'times': '*', 'ast': '*', 'div': '/',
                    'pi': 'pi', 'tau': 'tau', 'phi': 'phi', 'varphi': 'phi', 'theta': 'theta',
                    'infty': 'inf', 'degree': '°', 'circ': '°',
                    'to': '->', 'rightarrow': '->', 'longrightarrow': '->', 'Rightarrow': '->',
                    'quad': ' ', 'qquad': ' ', 'enspace': ' ', 'space': ' ',
                    'displaystyle': '', 'limits': '', 'nolimits': '',
                    'le': '<=', 'leq': '<=', 'ge': '>=', 'geq': '>=', 'ne': '!=', 'neq': '!=',
                }
                if cmd in simple:
                    emit(simple[cmd], base + i)
                else:
                    emit(cmd, base + i)
                i = j
                continue
            mapped = {',': ' ', ';': ' ', ':': ' ', '!': '', ' ': ' ', '\\': ';',
                      '{': '(', '}': ')', '%': '%', '_': '_', '&': '&', '#': '#', '$': ' '}
            if nxt in mapped:
                emit(mapped[nxt], base + i)
            else:
                emit(nxt, base + i + 1)
            i += 2
            continue
        if c == '{':
            close = _find_matching_brace(s, i)
            if close < 0:
                raise CalculatorError('Missing closing brace', 'parse_error', base + i, 1)
            emit('(', base + i)
            out.extend(_latex_scan(s[i + 1:close], base + i + 1))
            emit(')', base + i)
            i = close + 1
            continue
        if c in '^_':
            k = i + 1
            while k < n and s[k].isspace():
                k += 1
            if k < n and s[k] == '{':
                close = _find_matching_brace(s, k)
                if close < 0:
                    raise CalculatorError('Missing closing brace', 'parse_error', base + k, 1)
                inner = s[k + 1:close]
                if c == '^':
                    emit('^(', base + i)
                    out.extend(_latex_scan(inner, base + k + 1))
                    emit(')', base + i)
                else:
                    out.extend(_latex_scan(inner, base + k + 1))
                i = close + 1
                continue
            out.append((c, base + i))
            i += 1
            continue
        out.append((c, base + i))
        i += 1
    return out


def normalize_input(text: str) -> Tuple[str, List[int]]:
    """Normalise a calculator input string and map normalised offsets to source offsets."""
    if not isinstance(text, str):
        text = str(text)
    if '\\' in text:
        pairs = _latex_scan(text, 0)
    else:
        pairs = [(ch, idx) for idx, ch in enumerate(text)]
    out_chars: List[str] = []
    out_pos: List[int] = []
    k = 0
    n = len(pairs)
    while k < n:
        ch, orig = pairs[k]
        if ch in _SUPERSCRIPT:
            start_pos = orig
            run = []
            while k < n and pairs[k][0] in _SUPERSCRIPT:
                run.append(_SUPERSCRIPT[pairs[k][0]])
                orig = pairs[k][1]
                k += 1
            out_chars.extend(list('^(' + ''.join(run) + ')'))
            out_pos.extend([start_pos] * (len(run) + 3))
            continue
        if ch in _VULGAR_FRACTIONS:
            num, den = _VULGAR_FRACTIONS[ch]
            rep = f'({num}/{den})'
            out_chars.extend(list(rep))
            out_pos.extend([orig] * len(rep))
            k += 1
            continue
        rep = _UNICODE_REPLACEMENTS.get(ch)
        if rep is not None:
            out_chars.extend(list(rep))
            out_pos.extend([orig] * len(rep))
            k += 1
            continue
        out_chars.append(ch)
        out_pos.append(orig)
        k += 1
    out_pos.append(len(text))
    return ''.join(out_chars), out_pos


@dataclass
class Token:
    kind: str
    value: Any
    pos: int
    end: int
    raw: str = ''
    flags: Tuple[str, ...] = ()


def _parse_base_literal(digits: str, base: int) -> Fraction:
    clean = digits.replace('_', '')
    if not clean:
        raise ValueError('empty digits')
    if '.' in clean:
        whole, frac = clean.split('.', 1)
    else:
        whole, frac = clean, ''
    value = Fraction(0)
    for ch in whole:
        d = int(ch, 36)
        if d >= base:
            raise ValueError(f'invalid digit {ch!r} for base {base}')
        value = value * base + d
    if frac:
        place = Fraction(1)
        for ch in frac:
            d = int(ch, 36)
            if d >= base:
                raise ValueError(f'invalid digit {ch!r} for base {base}')
            place /= base
            value += d * place
    return value


def tokenize(normalized: str) -> List[Token]:
    tokens: List[Token] = []
    i = 0
    n = len(normalized)
    while i < n:
        c = normalized[i]
        if c.isspace():
            i += 1
            continue
        if c.isdigit() or (c == '.' and i + 1 < n and normalized[i + 1].isdigit()):
            start = i
            if c == '0' and i + 1 < n and normalized[i + 1] in 'xXbBoO':
                base = {'x': 16, 'b': 2, 'o': 8}[normalized[i + 1].lower()]
                i += 2
                valid = '0123456789abcdef'[:base]
                digits_start = i
                while i < n and (normalized[i].lower() in valid or normalized[i] == '_'):
                    i += 1
                if i < n and normalized[i] == '.':
                    i += 1
                    while i < n and (normalized[i].lower() in valid or normalized[i] == '_'):
                        i += 1
                raw = normalized[start:i]
                digits = raw[2:]
                if not digits or digits.strip('_') in ('', '.'):
                    raise CalculatorError(f'Invalid numeric literal "{raw}"', 'parse_error', start, max(1, i - start))
                try:
                    value = _parse_base_literal(digits, base)
                except ValueError:
                    raise CalculatorError(f'Invalid base-{base} literal "{raw}"', 'parse_error', start, max(1, i - start))
                flags = ('base', 'decimal') if '.' in digits else ('base',)
                tokens.append(Token('NUM', value, start, i, raw, flags))
                continue
            has_dot = False
            has_exp = False
            while i < n and (normalized[i].isdigit() or normalized[i] == '_'):
                i += 1
            if i < n and normalized[i] == '.':
                has_dot = True
                i += 1
                while i < n and (normalized[i].isdigit() or normalized[i] == '_'):
                    i += 1
            j = i
            if j < n and normalized[j] in 'eE':
                k = j + 1
                if k < n and normalized[k] in '+-':
                    k += 1
                if k < n and normalized[k].isdigit():
                    has_exp = True
                    i = k
                    while i < n and (normalized[i].isdigit() or normalized[i] == '_'):
                        i += 1
            raw = normalized[start:i]
            clean = raw.replace('_', '')
            if has_exp:
                em = re.search(r'[eE]([+-]?\d+)$', clean)
                if em is not None and abs(int(em.group(1))) > 10000:
                    raise CalculatorError('Exponent is too large (maximum 10000)', 'domain_error', start, max(1, i - start))
            try:
                if has_exp or has_dot:
                    value = Fraction(Decimal(clean))
                else:
                    value = Fraction(int(clean))
            except Exception:
                raise CalculatorError(f'Invalid number "{raw}"', 'parse_error', start, max(1, i - start))
            flags = ('decimal',) if (has_dot or has_exp) else ()
            tokens.append(Token('NUM', value, start, i, raw, flags))
            continue
        if c.isalpha() or c == '_':
            start = i
            i += 1
            while i < n and (normalized[i].isalnum() or normalized[i] == '_'):
                i += 1
            word = normalized[start:i]
            tokens.append(Token('ID', word, start, i, word))
            continue
        if c in '"\'':
            quote = c
            start = i
            i += 1
            buf: List[str] = []
            while i < n and normalized[i] != quote:
                buf.append(normalized[i])
                i += 1
            if i >= n:
                raise CalculatorError('Unterminated string literal', 'parse_error', start, 1)
            i += 1
            tokens.append(Token('STR', ''.join(buf), start, i, normalized[start:i]))
            continue
        matched = False
        for op, value in (('**', '^'), ('<<', '<<'), ('>>', '>>'), ('->', '->')):
            if normalized.startswith(op, i):
                tokens.append(Token('OP', value, i, i + len(op), op))
                i += len(op)
                matched = True
                break
        if matched:
            continue
        if c in '+-*/^!%(),;[]{}|&~=°√∛':
            tokens.append(Token('OP', c, i, i + 1, c))
            i += 1
            continue
        raise CalculatorError(f'Unexpected character "{c}"', 'parse_error', i, 1)
    tokens.append(Token('EOF', None, n, n, ''))
    return tokens


def _describe_token(tok: Token) -> str:
    if tok.kind == 'EOF':
        return 'end of expression'
    if tok.kind == 'NUM':
        return f'number {tok.raw}'
    if tok.kind == 'ID':
        return f'"{tok.value}"'
    if tok.kind == 'STR':
        return 'text literal'
    return f'"{tok.value}"'


class Parser:
    """Recursive-descent parser producing tuple-based AST nodes."""

    MAX_DEPTH = 200

    def __init__(self, tokens: List[Token], pos_map: Optional[List[int]] = None):
        self.tokens = tokens
        self.i = 0
        self.pos_map = pos_map
        self.depth = 0
        self._abs_depth = 0
        self.saw_decimal = any('decimal' in t.flags for t in tokens if t.kind == 'NUM')
        self.saw_fraction = any(t.kind == 'OP' and t.value == '/' for t in tokens)

    def orig_pos(self, pos: int) -> int:
        if not self.pos_map:
            return pos
        if pos < 0:
            return 0
        if pos >= len(self.pos_map):
            return self.pos_map[-1]
        return self.pos_map[pos]

    def error(self, message: str, tok: Optional[Token] = None, code: str = 'parse_error') -> None:
        tok = tok or self.peek()
        pos = self.orig_pos(tok.pos)
        length = max(1, self.orig_pos(tok.end) - pos) if tok.end > tok.pos else 1
        raise CalculatorError(message, code, pos, length)

    def peek(self, offset: int = 0) -> Token:
        idx = self.i + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def advance(self) -> Token:
        tok = self.peek()
        if self.i < len(self.tokens) - 1:
            self.i += 1
        return tok

    def _peek_op(self, value: str) -> bool:
        tok = self.peek()
        return tok.kind == 'OP' and tok.value == value

    def parse(self):
        node = self.parse_statement()
        if self.peek().kind != 'EOF':
            self.error(f'Unexpected {_describe_token(self.peek())}')
        return node

    def parse_statement(self):
        node = self.parse_expr()
        tok = self.peek()
        if tok.kind == 'OP' and tok.value == '=':
            self.advance()
            rhs = self.parse_expr()
            if node[0] == 'var':
                return ('assign_var', node[1], rhs, node[2])
            if node[0] == 'call' and all(arg[0] == 'var' for arg in node[2]):
                params = tuple(arg[1] for arg in node[2])
                if len(set(params)) != len(params):
                    self.error('Duplicate parameter name in function definition', tok)
                return ('assign_fn', node[1], params, rhs, node[3])
            self.error('Invalid assignment target; use a variable or f(x) = expression', tok)
        if tok.kind == 'OP' and tok.value == '->':
            self.error('Unit conversion queries are not valid inside expressions', tok)
        return node

    def parse_expr(self):
        self.depth += 1
        if self.depth > self.MAX_DEPTH:
            self.error('Expression is nested too deeply')
        try:
            return self.parse_add()
        finally:
            self.depth -= 1

    def parse_add(self):
        left = self.parse_mul()
        while True:
            tok = self.peek()
            if tok.kind == 'OP' and tok.value in ('+', '-'):
                self.advance()
                right = self.parse_mul()
                left = ('bin', tok.value, left, right, tok.pos)
            else:
                break
        return left

    def parse_mul(self):
        left = self.parse_unary()
        while True:
            tok = self.peek()
            if tok.kind == 'OP' and tok.value in ('*', '/', '&'):
                self.advance()
                right = self.parse_unary()
                left = ('bin', tok.value, left, right, tok.pos)
            elif tok.kind == 'ID' and tok.value.lower() == 'mod':
                self.advance()
                right = self.parse_unary()
                left = ('bin', 'mod', left, right, tok.pos)
            elif self._implicit_starts(tok):
                right = self.parse_unary()
                left = ('bin', '*', left, right, tok.pos)
            else:
                break
        return left

    def _implicit_starts(self, tok: Token) -> bool:
        if tok.kind == 'ID':
            return True
        if tok.kind == 'OP':
            v = tok.value
            if v in ('(' , '[', '{', '√', '∛'):
                return True
            if v == '|' and self._abs_depth == 0:
                return True
            return False
        if tok.kind == 'NUM':
            prev = self.tokens[self.i - 1] if self.i > 0 else None
            if prev is not None and prev.kind == 'OP' and prev.value in (')', ']', '}', '|'):
                return True
        return False

    def parse_unary(self):
        tok = self.peek()
        if tok.kind == 'OP' and tok.value in ('+', '-', '~'):
            self.advance()
            operand = self.parse_unary()
            return ('un', tok.value, operand, tok.pos)
        return self.parse_power()

    def parse_power(self):
        base = self.parse_postfix()
        tok = self.peek()
        if tok.kind == 'OP' and tok.value == '^':
            self.advance()
            exp = self.parse_unary()
            return ('bin', '^', base, exp, tok.pos)
        return base

    def parse_postfix(self):
        node = self.parse_primary()
        while True:
            tok = self.peek()
            if tok.kind == 'OP' and tok.value in ('!', '%', '°'):
                self.advance()
                node = ('post', tok.value, node, tok.pos)
            elif tok.kind == 'OP' and tok.value in ('<<', '>>'):
                self.advance()
                right = self.parse_unary()
                node = ('bin', tok.value, node, right, tok.pos)
            else:
                break
        return node

    def parse_primary(self):
        tok = self.peek()
        if tok.kind == 'NUM':
            self.advance()
            return ('num', tok.value, tok.pos)
        if tok.kind == 'STR':
            self.advance()
            return ('str', tok.value, tok.pos)
        if tok.kind == 'ID':
            self.advance()
            name = tok.value
            if self._peek_op('('):
                self.advance()
                args = []
                if not self._peek_op(')'):
                    while True:
                        args.append(self.parse_expr())
                        if self._peek_op(','):
                            self.advance()
                            continue
                        break
                if not self._peek_op(')'):
                    self.error('Missing closing parenthesis in function call', self.peek())
                self.advance()
                return ('call', name, tuple(args), tok.pos)
            return ('var', name, tok.pos)
        if tok.kind == 'OP':
            v = tok.value
            if v in ('(', '{'):
                self.advance()
                close = ')' if v == '(' else '}'
                if self._peek_op(close):
                    self.error('Empty parentheses', tok)
                expr = self.parse_expr()
                if not self._peek_op(close):
                    self.error(f'Missing closing "{close}"', tok)
                self.advance()
                return expr
            if v == '[':
                return self.parse_bracket()
            if v == '|':
                self.advance()
                self._abs_depth += 1
                try:
                    expr = self.parse_expr()
                finally:
                    self._abs_depth -= 1
                if not self._peek_op('|'):
                    self.error('Missing closing "|"', tok)
                self.advance()
                return ('abs', expr, tok.pos)
            if v == '√':
                self.advance()
                operand = self.parse_power()
                return ('call', 'sqrt', (operand,), tok.pos)
            if v == '∛':
                self.advance()
                operand = self.parse_power()
                return ('call', 'cbrt', (operand,), tok.pos)
            if v in ('+', '-', '~'):
                self.advance()
                operand = self.parse_unary()
                return ('un', v, operand, tok.pos)
        if tok.kind == 'EOF':
            self.error('Unexpected end of expression', tok)
        self.error(f'Unexpected {_describe_token(tok)}', tok)

    def _parse_nested_row(self):
        open_tok = self.peek()
        self.advance()  # '['
        if self._peek_op(']'):
            self.error('Empty matrix row', open_tok)
        items = [self.parse_expr()]
        while self._peek_op(','):
            self.advance()
            items.append(self.parse_expr())
        if not self._peek_op(']'):
            self.error('Missing closing "]"', open_tok)
        self.advance()
        return tuple(items)

    def parse_bracket(self):
        open_tok = self.peek()
        self.advance()  # '['
        if self._peek_op(']'):
            self.error('Empty list or matrix', open_tok)
        rows: List[Tuple] = []
        if self._peek_op('['):
            while True:
                rows.append(self._parse_nested_row())
                if self._peek_op(',') or self._peek_op(';'):
                    self.advance()
                    continue
                break
        else:
            current = [self.parse_expr()]
            while True:
                if self._peek_op(','):
                    self.advance()
                    if self._peek_op(']'):
                        self.error('Trailing comma in list', self.peek())
                    current.append(self.parse_expr())
                elif self._peek_op(';'):
                    self.advance()
                    rows.append(tuple(current))
                    current = []
                    if self._peek_op(']'):
                        self.error('Trailing ";" in matrix', self.peek())
                    current.append(self.parse_expr())
                else:
                    break
            rows.append(tuple(current))
        if not self._peek_op(']'):
            self.error('Missing closing "]"', open_tok)
        self.advance()
        if not rows or any(len(r) == 0 for r in rows):
            self.error('Empty matrix row', open_tok)
        width = len(rows[0])
        if any(len(r) != width for r in rows):
            self.error('Matrix rows must have the same length', open_tok)
        return ('matrix', tuple(rows), open_tok.pos)


def _remap_pos(pos: int, pos_map: Optional[List[int]]) -> int:
    if not pos_map:
        return pos
    if pos < 0:
        return 0
    if pos >= len(pos_map):
        return pos_map[-1]
    return pos_map[pos]


def _remap_node(node: Any, pos_map: Optional[List[int]]) -> Any:
    if not pos_map:
        return node
    kind = node[0]
    if kind == 'matrix':
        rows = tuple(tuple(_remap_node(x, pos_map) for x in row) for row in node[1])
        return (kind, rows, _remap_pos(node[2], pos_map))
    if kind == 'call':
        return (kind, node[1], tuple(_remap_node(a, pos_map) for a in node[2]), _remap_pos(node[3], pos_map))
    if kind == 'bin':
        return (kind, node[1], _remap_node(node[2], pos_map), _remap_node(node[3], pos_map), _remap_pos(node[4], pos_map))
    if kind in ('un', 'post'):
        return (kind, node[1], _remap_node(node[2], pos_map), _remap_pos(node[3], pos_map))
    if kind == 'abs':
        return (kind, _remap_node(node[1], pos_map), _remap_pos(node[2], pos_map))
    if kind == 'assign_var':
        return (kind, node[1], _remap_node(node[2], pos_map), _remap_pos(node[3], pos_map))
    if kind == 'assign_fn':
        return (kind, node[1], node[2], _remap_node(node[3], pos_map), _remap_pos(node[4], pos_map))
    if kind in ('num', 'str', 'var'):
        return (kind, node[1], _remap_pos(node[2], pos_map))
    return node


def parse_expression(text: str) -> Tuple[Any, Parser]:
    normalized, pos_map = normalize_input(text)
    tokens = tokenize(normalized)
    parser = Parser(tokens, pos_map)
    node = parser.parse()
    return _remap_node(node, pos_map), parser


# ---------------------------------------------------------------------------
# Evaluator
# ---------------------------------------------------------------------------

@dataclass
class UserFunction:
    name: str
    params: Tuple[str, ...]
    body: Any
    source: str = ''

    def signature(self) -> str:
        return f"{self.name}({', '.join(self.params)})"


@dataclass
class EvalContext:
    angle_mode: str = 'rad'
    precision: int = DEFAULT_PRECISION
    number_format: str = 'normal'
    rounding: str = 'half_up'
    exact_mode: str = 'auto'
    complex_mode: bool = True
    complex_format: str = 'rect'
    base: int = 10
    base_prefix: bool = False
    variables: Dict[str, Any] = field(default_factory=dict)
    functions: Dict[str, UserFunction] = field(default_factory=dict)
    ans: Optional[Any] = None
    random: _random.Random = field(default_factory=_random.Random)
    steps: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    saw_decimal: bool = False
    saw_fraction: bool = False
    exact_special: bool = False
    depth: int = 0
    session: Any = None
    assigned: Optional[Dict[str, Any]] = None

    def format_options(self) -> FormatOptions:
        return FormatOptions(precision=self.precision, number_format=self.number_format,
                             rounding=self.rounding, exact_mode=self.exact_mode,
                             complex_format=self.complex_format, angle_mode=self.angle_mode,
                             base=self.base, base_prefix=self.base_prefix)


RESERVED_NAMES = {'pi', 'e', 'tau', 'phi', 'inf', 'infinity', 'nan', 'i', 'ans'}


def _sym_pi() -> SymExpr:
    return _sym_from_terms_dict({((('pi',), Fraction(1)),): Fraction(1)})


def _sym_e() -> SymExpr:
    return _sym_from_terms_dict({((('e',), Fraction(1)),): Fraction(1)})


def _constant_value(name: str, ctx: EvalContext, pos: Optional[int] = None) -> Any:
    low = name.lower()
    if low == 'pi':
        return _sym_pi()
    if low == 'e':
        return _sym_e()
    if low == 'tau':
        return _exact_mul(Fraction(2), _sym_pi())
    if low == 'phi':
        return _exact_add(Fraction(1, 2), _exact_mul(Fraction(1, 2), _sym_sqrt_fraction(Fraction(5))))
    if low in ('inf', 'infinity'):
        return math.inf
    if low == 'nan':
        return math.nan
    if low == 'i':
        if not ctx.complex_mode:
            raise CalculatorError('Complex numbers are disabled; enable complex mode to use i',
                                  'complex_disabled', pos)
        return Gaussian(Fraction(0), Fraction(1))
    if low == 'ans':
        if ctx.ans is None:
            raise CalculatorError('Ans is not defined yet', 'unknown_variable', pos)
        return ctx.ans
    return None


def _node_pos(node: Any) -> Optional[int]:
    kind = node[0]
    if kind == 'bin':
        return node[4]
    if kind == 'call':
        return node[3]
    if kind in ('un', 'post'):
        return node[3]
    if kind in ('num', 'str', 'var', 'matrix', 'abs'):
        return node[2]
    if kind == 'assign_var':
        return node[3]
    if kind == 'assign_fn':
        return node[4]
    return None


class Evaluator:
    def __init__(self, ctx: EvalContext):
        self.ctx = ctx

    def eval(self, node: Any, local_env: Optional[Dict[str, Any]] = None) -> Any:
        kind = node[0]
        pos = _node_pos(node)
        try:
            if kind == 'num':
                return node[1]
            if kind == 'str':
                return node[1]
            if kind == 'var':
                return self._lookup_var(node[1], local_env, pos)
            if kind == 'matrix':
                rows = [[self.eval(cell, local_env) for cell in row] for row in node[1]]
                for row in rows:
                    for cell in row:
                        if isinstance(cell, (Matrix, str)):
                            raise CalculatorError('Matrix entries must be numeric', 'matrix_error')
                return Matrix(rows)
            if kind == 'abs':
                return abs_value(self.eval(node[1], local_env))
            if kind == 'un':
                op = node[1]
                val = self.eval(node[2], local_env)
                if op == '-':
                    return neg_value(val)
                if op == '+':
                    return val
                if op == '~':
                    return Fraction(~_require_int(val, '~'))
                raise CalculatorError(f'Unknown unary operator {op}', 'parse_error')
            if kind == 'post':
                op = node[1]
                val = self.eval(node[2], local_env)
                if op == '!':
                    return _factorial_value(val)
                if op == '%':
                    self.ctx.saw_decimal = True
                    return div_values(val, Fraction(100))
                if op == '°':
                    return self._degree_postfix(val)
                raise CalculatorError(f'Unknown postfix operator {op}', 'parse_error')
            if kind == 'bin':
                op = node[1]
                a = self.eval(node[2], local_env)
                b = self.eval(node[3], local_env)
                if op == '+':
                    return add_values(a, b)
                if op == '-':
                    return sub_values(a, b)
                if op == '*':
                    return mul_values(a, b)
                if op == '/':
                    return div_values(a, b)
                if op == '^':
                    return pow_values(a, b, self.ctx.complex_mode)
                if op == 'mod':
                    return mod_values(a, b)
                if op == '&':
                    return Fraction(_require_int(a, '&') & _require_int(b, '&'))
                if op == '<<':
                    n = _require_int(b, '<<')
                    if n < 0 or n > 100000:
                        raise CalculatorError('Shift count out of range', 'invalid_arguments')
                    return Fraction(_require_int(a, '<<') << n)
                if op == '>>':
                    n = _require_int(b, '>>')
                    if n < 0 or n > 100000:
                        raise CalculatorError('Shift count out of range', 'invalid_arguments')
                    return Fraction(_require_int(a, '>>') >> n)
                raise CalculatorError(f'Unknown operator {op}', 'parse_error')
            if kind == 'call':
                return self._eval_call(node, local_env)
            if kind == 'assign_var':
                return self._assign_var(node, local_env)
            if kind == 'assign_fn':
                return self._assign_fn(node, local_env)
            raise CalculatorError(f'Unknown expression node {kind}', 'evaluation_error')
        except CalculatorError as exc:
            exc.with_position(pos)
            raise
        except ZeroDivisionError:
            err = CalculatorError('Division by zero', 'division_by_zero', pos)
            raise err
        except RecursionError:
            raise CalculatorError('Expression is nested too deeply', 'recursion_error', pos)
        except OverflowError:
            raise CalculatorError('Numeric overflow', 'domain_error', pos)
        except ValueError as exc:
            raise CalculatorError(str(exc), 'domain_error', pos)

    def _lookup_var(self, name: str, local_env: Optional[Dict[str, Any]], pos: Optional[int]) -> Any:
        if local_env is not None and name in local_env:
            return local_env[name]
        if name in self.ctx.variables:
            return self.ctx.variables[name]
        const = _constant_value(name, self.ctx, pos)
        if const is not None:
            return const
        unit = _lookup_unit(name)
        if unit is not None:
            return Quantity(Fraction(1), unit)
        raise CalculatorError(f"Unknown variable '{name}'", 'unknown_variable', pos)

    def _degree_postfix(self, val: Any) -> Any:
        mode = self.ctx.angle_mode
        if mode == 'deg':
            return val
        if mode == 'grad':
            return mul_values(val, Fraction(10, 9))
        return radians_value(val)

    def _assign_var(self, node: Any, local_env: Optional[Dict[str, Any]]) -> Any:
        if self.ctx.session is None:
            raise CalculatorError('Assignments are not allowed in this context', 'assignment_error', node[3])
        name = node[1]
        if name.lower() in RESERVED_NAMES or (len(name) > 1 and name.lower() in _BUILTIN_FUNCTIONS):
            raise CalculatorError(f"Cannot assign to reserved name '{name}'", 'assignment_error', node[3])
        value = self.eval(node[2], local_env)
        if isinstance(value, (Matrix, Quantity, str, UserFunction)):
            pass
        self.ctx.variables[name] = value
        self.ctx.assigned = {'kind': 'variable', 'name': name}
        return value

    def _assign_fn(self, node: Any, local_env: Optional[Dict[str, Any]]) -> Any:
        if self.ctx.session is None:
            raise CalculatorError('Function definitions are not allowed in this context', 'assignment_error', node[4])
        name = node[1]
        params = node[2]
        if name.lower() in RESERVED_NAMES or (len(name) > 1 and name.lower() in _BUILTIN_FUNCTIONS):
            raise CalculatorError(f"Cannot redefine built-in name '{name}'", 'assignment_error', node[4])
        if not params:
            raise CalculatorError('Function definitions need at least one parameter', 'assignment_error', node[4])
        fn = UserFunction(name, params, node[3], '')
        self.ctx.functions[name] = fn
        self.ctx.assigned = {'kind': 'function', 'name': name, 'params': list(params)}
        return fn

    def _eval_call(self, node: Any, local_env: Optional[Dict[str, Any]]) -> Any:
        name = node[1]
        arg_nodes = node[2]
        lname = name.lower()
        # Exact inverse identities: exp(ln(x)) = x and ln(exp(x)) = x for real x
        if lname == 'exp' and len(arg_nodes) == 1 and arg_nodes[0][0] == 'call' \
                and arg_nodes[0][1].lower() == 'ln' and len(arg_nodes[0][2]) == 1:
            inner = self.eval(arg_nodes[0][2][0], local_env)
            return inner
        if lname == 'ln' and len(arg_nodes) == 1 and arg_nodes[0][0] == 'call' \
                and arg_nodes[0][1].lower() == 'exp' and len(arg_nodes[0][2]) == 1:
            inner = self.eval(arg_nodes[0][2][0], local_env)
            if _to_complex(inner).imag == 0:
                return inner
            return ln_value(exp_value(inner, self.ctx.complex_mode), self.ctx.complex_mode)
        fn = self.ctx.functions.get(name)
        if fn is not None:
            if len(arg_nodes) != len(fn.params):
                raise CalculatorError(
                    f"{fn.name} expects {len(fn.params)} argument(s), got {len(arg_nodes)}",
                    'invalid_arguments')
            if self.ctx.depth >= 100:
                raise CalculatorError('Maximum recursion depth exceeded', 'recursion_error')
            args = [self.eval(a, local_env) for a in arg_nodes]
            new_env = dict(zip(fn.params, args))
            self.ctx.depth += 1
            try:
                return self.eval(fn.body, new_env)
            finally:
                self.ctx.depth -= 1
        handler = _BUILTIN_FUNCTIONS.get(lname)
        if handler is not None:
            args = [self.eval(a, local_env) for a in arg_nodes]
            return handler(args, self.ctx, _node_pos(node))
        # A variable or constant followed by parentheses is implicit multiplication
        value = None
        if local_env is not None and name in local_env:
            value = local_env[name]
        elif name in self.ctx.variables:
            value = self.ctx.variables[name]
        else:
            try:
                value = _constant_value(name, self.ctx, _node_pos(node))
            except CalculatorError:
                value = None
        if value is not None:
            if len(arg_nodes) != 1:
                raise CalculatorError(f"'{name}' is not a function", 'unknown_function')
            other = self.eval(arg_nodes[0], local_env)
            return mul_values(value, other)
        raise CalculatorError(f"Unknown function '{name}'", 'unknown_function', _node_pos(node))


# ---------------------------------------------------------------------------
# Built-in functions: helpers and core mathematics
# ---------------------------------------------------------------------------

_BUILTIN_FUNCTIONS: Dict[str, Any] = {}


def _register(names: Sequence[str], fn) -> None:
    for name in names:
        _BUILTIN_FUNCTIONS[name.lower()] = fn


def _arity(args: Sequence[Any], n: int, name: str) -> None:
    if len(args) != n:
        plural = '' if n == 1 else 's'
        raise CalculatorError(f'{name} expects {n} argument{plural}, got {len(args)}', 'invalid_arguments')


def _arity_range(args: Sequence[Any], lo: int, hi: Optional[int], name: str) -> None:
    if len(args) < lo or (hi is not None and len(args) > hi):
        if hi is None:
            msg = f'{name} expects at least {lo} argument(s), got {len(args)}'
        elif lo == hi:
            msg = f'{name} expects {lo} argument(s), got {len(args)}'
        else:
            msg = f'{name} expects between {lo} and {hi} arguments, got {len(args)}'
        raise CalculatorError(msg, 'invalid_arguments')


def _reject_container(v: Any, name: str) -> None:
    if isinstance(v, (Matrix, Quantity, str, UserFunction)):
        raise CalculatorError(f'{name} expects a numeric argument', 'invalid_arguments')


def _require_int(v: Any, name: str = 'value') -> int:
    f = _as_fraction(v)
    if f is None or f.denominator != 1:
        raise CalculatorError(f'{name} expects an integer', 'invalid_arguments')
    return int(f)


def _factorial_value(v: Any) -> Any:
    n = _require_int(v, 'factorial')
    if n < 0:
        raise CalculatorError('Factorial is only defined for non-negative integers', 'domain_error')
    if n > 2000:
        raise CalculatorError('Factorial argument is too large (maximum 2000)', 'domain_error')
    return Fraction(math.factorial(n))


def cbrt_value(x: Any, complex_mode: bool = True) -> Any:
    _reject_container(x, 'cbrt')
    f = _as_fraction(x)
    if f is not None:
        if f == 0:
            return Fraction(0)
        sign = -1 if f < 0 else 1
        rn = _perfect_nth_root(abs(f.numerator), 3)
        rd = _perfect_nth_root(f.denominator, 3)
        if rn is not None and rd is not None:
            return Fraction(sign * rn, rd)
        try:
            return math.copysign(abs(float(f)) ** (1.0 / 3.0), float(f))
        except OverflowError:
            return math.copysign(math.inf, float(sign))
    z = _to_complex(x)
    if z.imag == 0:
        return math.copysign(abs(z.real) ** (1.0 / 3.0), z.real)
    if not complex_mode:
        raise CalculatorError('Complex cube root requires complex mode', 'complex_disabled')
    return _nth_root_complex(z, 3, 0)


def _nth_root_complex(z: complex, n: int, k: int = 0) -> Any:
    if z == 0:
        return Fraction(0)
    r = abs(z) ** (1.0 / n)
    theta = (cmath.phase(z) + 2.0 * math.pi * k) / n
    return _clean_numeric(complex(r * math.cos(theta), r * math.sin(theta)))


def root_value(x: Any, n: Any, complex_mode: bool = True) -> Any:
    _reject_container(x, 'root')
    degree = _require_int(n, 'root index')
    if degree < 2:
        raise CalculatorError('Root index must be an integer of at least 2', 'invalid_arguments')
    if degree > 1000:
        raise CalculatorError('Root index is too large', 'invalid_arguments')
    if degree == 2:
        return sqrt_value(x, complex_mode)
    if degree == 3:
        return cbrt_value(x, complex_mode)
    f = _as_fraction(x)
    if f is not None:
        if f == 0:
            return Fraction(0)
        if f < 0 and degree % 2 == 0:
            if not complex_mode:
                raise CalculatorError('Even root of a negative number requires complex mode', 'domain_error')
            r = abs(float(f)) ** (1.0 / degree)
            ang = math.pi / degree
            return _clean_numeric(complex(r * math.cos(ang), r * math.sin(ang)))
        sign = -1 if f < 0 else 1
        rn = _perfect_nth_root(abs(f.numerator), degree)
        rd = _perfect_nth_root(f.denominator, degree)
        if rn is not None and rd is not None:
            return Fraction(sign * rn, rd)
    z = _to_complex(x)
    if z.imag == 0 and z.real < 0 and degree % 2 == 1:
        return -((-z.real) ** (1.0 / degree))
    if z.imag == 0 and z.real >= 0:
        return z.real ** (1.0 / degree)
    if not complex_mode:
        raise CalculatorError('Complex root requires complex mode', 'complex_disabled')
    return _nth_root_complex(z, degree, 0)


def _round_fraction_half_away(f: Fraction, digits: int) -> Fraction:
    scale = Fraction(10) ** digits
    y = f * scale
    n, d = y.numerator, y.denominator
    sign = -1 if n < 0 else 1
    q, r = divmod(abs(n), d)
    if 2 * r >= d:
        q += 1
    return Fraction(sign * q, 1) / scale


def _round_value(x: Any, digits: int = 0) -> Any:
    _reject_container(x, 'round')
    f = _as_fraction(x)
    if f is not None:
        return _round_fraction_half_away(f, digits)
    z = _to_complex(x)
    if z.imag != 0:
        re = _round_value(z.real, digits)
        im = _round_value(z.imag, digits)
        return _clean_numeric(complex(re, im))
    with localcontext() as ctx_dec:
        ctx_dec.prec = max(30, digits + 25)
        d = Decimal(repr(float(z.real)))
        q = Decimal(1).scaleb(-digits)
        rounded = d.quantize(q, rounding=ROUND_HALF_UP)
        return float(rounded)


def _floor_value(x: Any) -> Any:
    _reject_container(x, 'floor')
    f = _as_fraction(x)
    if f is not None:
        return Fraction(f.numerator // f.denominator)
    return Fraction(math.floor(_to_float(x)))


def _ceil_value(x: Any) -> Any:
    _reject_container(x, 'ceil')
    f = _as_fraction(x)
    if f is not None:
        return Fraction(-((-f.numerator) // f.denominator))
    return Fraction(math.ceil(_to_float(x)))


def _trunc_value(x: Any) -> Any:
    _reject_container(x, 'trunc')
    f = _as_fraction(x)
    if f is not None:
        return Fraction(int(f))
    return Fraction(int(_to_float(x)))


def _sign_value(x: Any) -> Any:
    _reject_container(x, 'sign')
    f = _as_fraction(x)
    if f is not None:
        return Fraction((f > 0) - (f < 0))
    z = _to_complex(x)
    if z.imag != 0:
        raise CalculatorError('sign expects a real number', 'invalid_arguments')
    return Fraction((z.real > 0) - (z.real < 0))


def _register_trig() -> None:
    def make_trig(fn: str):
        def handler(args, ctx, pos):
            _arity(args, 1, fn)
            _reject_container(args[0], fn)
            if fn in ('sec', 'csc', 'cot'):
                base_fn = {'sec': 'cos', 'csc': 'sin', 'cot': 'tan'}[fn]
                flag = [False]
                base = trig_value(base_fn, args[0], ctx.angle_mode, ctx.complex_mode, flag)
                if flag[0]:
                    ctx.exact_special = True
                if _is_zero(base):
                    raise CalculatorError(f'{fn} is undefined at this angle', 'domain_error')
                return div_values(Fraction(1), base)
            flag = [False]
            val = trig_value(fn, args[0], ctx.angle_mode, ctx.complex_mode, flag)
            if flag[0]:
                ctx.exact_special = True
            return val
        return handler

    for fn in ('sin', 'cos', 'tan', 'sec', 'csc', 'cot'):
        _register([fn], make_trig(fn))

    def make_inv(fn: str):
        def handler(args, ctx, pos):
            _arity(args, 1, fn)
            _reject_container(args[0], fn)
            flag = [False]
            val = inverse_trig_value(fn, args[0], ctx.angle_mode, ctx.complex_mode, flag)
            if flag[0]:
                ctx.exact_special = True
            return val
        return handler

    for fn, aliases in (('asin', ['asin', 'arcsin', 'invsin']),
                        ('acos', ['acos', 'arccos', 'invcos']),
                        ('atan', ['atan', 'arctan', 'invtan'])):
        _register(aliases, make_inv(fn))

    def atan2_handler(args, ctx, pos):
        _arity(args, 2, 'atan2')
        _reject_container(args[0], 'atan2')
        _reject_container(args[1], 'atan2')
        flag = [False]
        val = atan2_value(args[0], args[1], ctx.angle_mode, ctx.complex_mode, flag)
        if flag[0]:
            ctx.exact_special = True
        return val

    _register(['atan2'], atan2_handler)

    def make_hyp(fn: str):
        def handler(args, ctx, pos):
            _arity(args, 1, fn)
            _reject_container(args[0], fn)
            return hyperbolic_value(fn, args[0], ctx.complex_mode)
        return handler

    for fn, aliases in (('sinh', ['sinh']), ('cosh', ['cosh']), ('tanh', ['tanh']),
                        ('asinh', ['asinh', 'arsinh']), ('acosh', ['acosh', 'arcosh']),
                        ('atanh', ['atanh', 'artanh'])):
        _register(aliases, make_hyp(fn))


_register_trig()


def _exp_handler(args, ctx, pos):
    _arity(args, 1, 'exp')
    _reject_container(args[0], 'exp')
    return exp_value(args[0], ctx.complex_mode)


def _ln_handler(args, ctx, pos):
    _arity(args, 1, 'ln')
    _reject_container(args[0], 'ln')
    return ln_value(args[0], ctx.complex_mode)


def _log_handler(args, ctx, pos):
    _arity_range(args, 1, 2, 'log')
    for a in args:
        _reject_container(a, 'log')
    if len(args) == 1:
        return log_value(args[0], Fraction(10), ctx.complex_mode)
    return log_value(args[0], args[1], ctx.complex_mode)


_register(['exp'], _exp_handler)
_register(['ln'], _ln_handler)
_register(['log'], _log_handler)


def _make_log_base(base: int, names: Sequence[str]):
    def handler(args, ctx, pos):
        _arity(args, 1, names[0])
        _reject_container(args[0], names[0])
        return log_value(args[0], Fraction(base), ctx.complex_mode)
    _register(names, handler)


_make_log_base(10, ['log10', 'lg'])
_make_log_base(2, ['log2', 'lb'])


def _sqrt_handler(args, ctx, pos):
    _arity(args, 1, 'sqrt')
    _reject_container(args[0], 'sqrt')
    val = sqrt_value(args[0], ctx.complex_mode)
    if _is_exact(val) and not isinstance(val, (int, Fraction)):
        ctx.exact_special = True
    return val


def _cbrt_handler(args, ctx, pos):
    _arity(args, 1, 'cbrt')
    return cbrt_value(args[0], ctx.complex_mode)


def _root_handler(args, ctx, pos):
    _arity(args, 2, 'root')
    return root_value(args[0], args[1], ctx.complex_mode)


def _pow_handler(args, ctx, pos):
    _arity(args, 2, 'pow')
    return pow_values(args[0], args[1], ctx.complex_mode)


def _hypot_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'hypot')
    vals = []
    for a in args:
        _reject_container(a, 'hypot')
        z = _to_complex(a)
        if z.imag != 0:
            raise CalculatorError('hypot expects real arguments', 'invalid_arguments')
        vals.append(z.real)
    return math.hypot(*vals)


_register(['sqrt'], _sqrt_handler)
_register(['cbrt'], _cbrt_handler)
_register(['root', 'nthroot'], _root_handler)
_register(['pow'], _pow_handler)
_register(['hypot'], _hypot_handler)

_register(['abs'], lambda args, ctx, pos: (_arity(args, 1, 'abs'), abs_value(args[0]))[1])


def _floor_handler(args, ctx, pos):
    _arity(args, 1, 'floor')
    return _floor_value(args[0])


def _ceil_handler(args, ctx, pos):
    _arity(args, 1, 'ceil')
    return _ceil_value(args[0])


def _round_handler(args, ctx, pos):
    _arity_range(args, 1, 2, 'round')
    a = args[0]
    _reject_container(a, 'round')
    digits = 0
    if len(args) == 2:
        digits = _require_int(args[1], 'round digits')
        if abs(digits) > 100:
            raise CalculatorError('round digits out of range', 'invalid_arguments')
    return _round_value(a, digits)


def _trunc_handler(args, ctx, pos):
    _arity(args, 1, 'trunc')
    return _trunc_value(args[0])


def _frac_handler(args, ctx, pos):
    _arity(args, 1, 'frac')
    _reject_container(args[0], 'frac')
    return sub_values(args[0], _trunc_value(args[0]))


def _sign_handler(args, ctx, pos):
    _arity(args, 1, 'sign')
    return _sign_value(args[0])


_register(['floor'], _floor_handler)
_register(['ceil', 'ceiling'], _ceil_handler)
_register(['round'], _round_handler)
_register(['trunc', 'int'], _trunc_handler)
_register(['frac'], _frac_handler)
_register(['sign', 'sgn'], _sign_handler)


def _mod_handler(args, ctx, pos):
    _arity(args, 2, 'mod')
    return mod_values(args[0], args[1])


def _gcd_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'gcd')
    result = 0
    for a in args:
        n = _require_int(a, 'gcd')
        result = math.gcd(result, abs(n))
    return Fraction(result)


def _lcm_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'lcm')
    result = 1
    for a in args:
        n = abs(_require_int(a, 'lcm'))
        if n == 0:
            return Fraction(0)
        result = result * n // math.gcd(result, n)
    return Fraction(result)


def _factorial_handler(args, ctx, pos):
    _arity(args, 1, 'factorial')
    return _factorial_value(args[0])


def _ncr_handler(args, ctx, pos):
    _arity(args, 2, 'nCr')
    n = _require_int(args[0], 'nCr')
    r = _require_int(args[1], 'nCr')
    if n < 0 or r < 0 or r > n:
        raise CalculatorError('nCr requires 0 <= r <= n', 'domain_error')
    if n > 100000:
        raise CalculatorError('nCr argument is too large (maximum 100000)', 'domain_error')
    return Fraction(math.comb(n, r))


def _npr_handler(args, ctx, pos):
    _arity(args, 2, 'nPr')
    n = _require_int(args[0], 'nPr')
    r = _require_int(args[1], 'nPr')
    if n < 0 or r < 0 or r > n:
        raise CalculatorError('nPr requires 0 <= r <= n', 'domain_error')
    if n > 100000:
        raise CalculatorError('nPr argument is too large (maximum 100000)', 'domain_error')
    return Fraction(math.perm(n, r))


def _isprime_handler(args, ctx, pos):
    _arity(args, 1, 'isprime')
    n = _require_int(args[0], 'isprime')
    return Fraction(1 if n >= 2 and _is_probable_prime(n) else 0)


def _fib_handler(args, ctx, pos):
    _arity(args, 1, 'fib')
    n = _require_int(args[0], 'fib')
    if n < 0 or n > 100000:
        raise CalculatorError('fib argument must be between 0 and 100000', 'domain_error')
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return Fraction(a)


def _gamma_handler(args, ctx, pos):
    _arity(args, 1, 'gamma')
    x = _to_float(args[0])
    try:
        return math.gamma(x)
    except (ValueError, OverflowError) as exc:
        raise CalculatorError(f'gamma is undefined here: {exc}', 'domain_error')


def _lgamma_handler(args, ctx, pos):
    _arity(args, 1, 'lgamma')
    x = _to_float(args[0])
    try:
        return math.lgamma(x)
    except (ValueError, OverflowError) as exc:
        raise CalculatorError(f'lgamma is undefined here: {exc}', 'domain_error')


_register(['mod'], _mod_handler)
_register(['gcd'], _gcd_handler)
_register(['lcm'], _lcm_handler)
_register(['factorial', 'fact'], _factorial_handler)
_register(['nCr', 'ncr', 'comb', 'binomial', 'C'], _ncr_handler)
_register(['nPr', 'npr', 'perm', 'P'], _npr_handler)
_register(['isprime'], _isprime_handler)
_register(['fib', 'fibonacci'], _fib_handler)
_register(['gamma'], _gamma_handler)
_register(['lgamma', 'lngamma'], _lgamma_handler)


def _minmax_handler(is_max: bool, name: str):
    def handler(args, ctx, pos):
        _arity_range(args, 1, None, name)
        vals = _flatten_data(args)
        if not vals:
            raise CalculatorError(f'{name} needs at least one value', 'invalid_arguments')
        best = vals[0]
        for v in vals[1:]:
            cmp = _compare_real(v, best, name)
            if (cmp > 0) if is_max else (cmp < 0):
                best = v
        return best
    return handler


def _compare_real(a: Any, b: Any, name: str) -> int:
    _reject_container(a, name)
    _reject_container(b, name)
    fa, fb = _as_fraction(a), _as_fraction(b)
    if fa is not None and fb is not None:
        return (fa > fb) - (fa < fb)
    za, zb = _to_complex(a), _to_complex(b)
    if za.imag != 0 or zb.imag != 0:
        raise CalculatorError(f'{name} expects real values', 'invalid_arguments')
    return (za.real > zb.real) - (za.real < zb.real)


_register(['min'], _minmax_handler(False, 'min'))
_register(['max'], _minmax_handler(True, 'max'))


def _sum_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'sum')
    vals = _flatten_data(args)
    acc: Any = Fraction(0)
    for v in vals:
        _reject_container(v, 'sum')
        acc = add_values(acc, v)
    return acc


def _prod_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'prod')
    vals = _flatten_data(args)
    acc: Any = Fraction(1)
    for v in vals:
        _reject_container(v, 'prod')
        acc = mul_values(acc, v)
    return acc


def _count_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'count')
    return Fraction(len(_flatten_data(args)))


def _rand_handler(args, ctx, pos):
    _arity(args, 0, 'rand')
    return ctx.random.random()


def _randint_handler(args, ctx, pos):
    _arity(args, 2, 'randint')
    a = _require_int(args[0], 'randint')
    b = _require_int(args[1], 'randint')
    if b < a:
        raise CalculatorError('randint requires lower <= upper', 'invalid_arguments')
    return Fraction(ctx.random.randint(a, b))


def _seed_handler(args, ctx, pos):
    _arity(args, 1, 'seed')
    ctx.random.seed(_require_int(args[0], 'seed'))
    return Fraction(0)


_register(['sum', 'total'], _sum_handler)
_register(['prod', 'product'], _prod_handler)
_register(['count', 'length'], _count_handler)
_register(['rand', 'random'], _rand_handler)
_register(['randint'], _randint_handler)
_register(['seed'], _seed_handler)


# --- complex number helpers ---

def _re_handler(args, ctx, pos):
    _arity(args, 1, 're')
    _reject_container(args[0], 're')
    re_v, _ = complex_parts(args[0])
    return re_v


def _im_handler(args, ctx, pos):
    _arity(args, 1, 'im')
    _reject_container(args[0], 'im')
    _, im_v = complex_parts(args[0])
    return im_v


def _conj_handler(args, ctx, pos):
    _arity(args, 1, 'conj')
    _reject_container(args[0], 'conj')
    z = args[0]
    if isinstance(z, Gaussian):
        return Gaussian(z.re, -z.im)
    if isinstance(z, SymExpr):
        re_v, im_v = complex_parts(z)
        return add_values(re_v, mul_values(Gaussian(Fraction(0), Fraction(-1)), im_v))
    zc = _to_complex(z)
    return _clean_numeric(zc.conjugate())


def _arg_handler(args, ctx, pos):
    _arity(args, 1, 'arg')
    _reject_container(args[0], 'arg')
    re_v, im_v = complex_parts(args[0])
    flag = [False]
    val = atan2_value(im_v, re_v, ctx.angle_mode, ctx.complex_mode, flag)
    if flag[0]:
        ctx.exact_special = True
    return val


def _polar_handler(args, ctx, pos):
    _arity(args, 1, 'polar')
    _reject_container(args[0], 'polar')
    r = abs_value(args[0])
    theta = _arg_handler([args[0]], ctx, pos)
    return Matrix([[r, theta]])


def _cis_value(theta: Any, ctx: EvalContext) -> Any:
    fs, fc = [False], [False]
    s = trig_value('sin', theta, ctx.angle_mode, ctx.complex_mode, fs)
    c = trig_value('cos', theta, ctx.angle_mode, ctx.complex_mode, fc)
    if fs[0] or fc[0]:
        ctx.exact_special = True
    return add_values(c, mul_values(Gaussian(Fraction(0), Fraction(1)), s))


def _cis_handler(args, ctx, pos):
    _arity(args, 1, 'cis')
    _reject_container(args[0], 'cis')
    return _cis_value(args[0], ctx)


def _rect_handler(args, ctx, pos):
    _arity(args, 2, 'rect')
    _reject_container(args[0], 'rect')
    _reject_container(args[1], 'rect')
    return mul_values(args[0], _cis_value(args[1], ctx))


def _complex_handler(args, ctx, pos):
    _arity(args, 2, 'complex')
    _reject_container(args[0], 'complex')
    _reject_container(args[1], 'complex')
    return add_values(args[0], mul_values(Gaussian(Fraction(0), Fraction(1)), args[1]))


def _nth_roots_handler(args, ctx, pos):
    _arity(args, 2, 'nth_roots')
    _reject_container(args[0], 'nth_roots')
    n = _require_int(args[1], 'nth_roots')
    if n < 1 or n > 100:
        raise CalculatorError('nth_roots requires 1 <= n <= 100', 'invalid_arguments')
    z = _to_complex(args[0])
    if z == 0:
        return Matrix([[Fraction(0)]])
    r = abs(z) ** (1.0 / n)
    base_theta = cmath.phase(z)
    roots = [_clean_numeric(complex(r * math.cos((base_theta + 2 * math.pi * k) / n),
                                    r * math.sin((base_theta + 2 * math.pi * k) / n)))
             for k in range(n)]
    return Matrix([roots])


_register(['re', 'real'], _re_handler)
_register(['im', 'imag'], _im_handler)
_register(['conj', 'conjugate'], _conj_handler)
_register(['arg'], _arg_handler)
_register(['polar', 'to_polar'], _polar_handler)
_register(['cis'], _cis_handler)
_register(['rect', 'to_rect'], _rect_handler)
_register(['complex'], _complex_handler)
_register(['nth_roots', 'roots'], _nth_roots_handler)


# --- bases and bitwise operations ---

def _to_base_handler(args, ctx, pos):
    _arity_range(args, 2, 3, 'to_base')
    base = _require_int(args[1], 'to_base')
    if base < 2 or base > 36:
        raise CalculatorError('Base must be between 2 and 36', 'invalid_base')
    digits = 16
    if len(args) == 3:
        digits = _require_int(args[2], 'to_base digits')
        if digits < 0 or digits > 64:
            raise CalculatorError('Fractional digit count must be between 0 and 64', 'invalid_arguments')
    x = args[0]
    _reject_container(x, 'to_base')
    f = _as_fraction(x)
    if f is None:
        f = Fraction(_to_float(x))
    neg = f < 0
    f = abs(f)
    whole = f.numerator // f.denominator
    frac = f - whole
    text = _format_base_integer(whole, base, False)
    if frac != 0 and digits > 0:
        out_digits = []
        rem = frac
        alphabet = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        for _ in range(digits):
            rem *= base
            d = rem.numerator // rem.denominator
            out_digits.append(alphabet[d])
            rem -= d
            if rem == 0:
                break
        text = text + '.' + ''.join(out_digits)
    return ('-' + text) if neg else text


def _from_base_handler(args, ctx, pos):
    _arity_range(args, 1, 2, 'from_base')
    text = args[0]
    if not isinstance(text, str):
        if len(args) == 1:
            return text
        raise CalculatorError('from_base expects a text literal', 'invalid_arguments')
    base = 10
    s = text.strip().replace('_', '')
    neg = False
    if s.startswith('-'):
        neg = True
        s = s[1:]
    elif s.startswith('+'):
        s = s[1:]
    if s[:2].lower() == '0x':
        base = 16
        s = s[2:]
    elif s[:2].lower() == '0b':
        base = 2
        s = s[2:]
    elif s[:2].lower() == '0o':
        base = 8
        s = s[2:]
    elif '#' in s:
        head, s = s.split('#', 1)
        try:
            base = int(head)
        except ValueError:
            raise CalculatorError('Invalid base prefix', 'invalid_base')
    if len(args) == 2:
        base = _require_int(args[1], 'from_base')
    if base < 2 or base > 36:
        raise CalculatorError('Base must be between 2 and 36', 'invalid_base')
    try:
        val = _parse_base_literal(s, base)
    except ValueError as exc:
        raise CalculatorError(f'Invalid base-{base} literal "{text}": {exc}', 'invalid_arguments')
    return -val if neg else val


def _make_base_fn(base: int, prefix: str, name: str):
    def handler(args, ctx, pos):
        _arity(args, 1, name)
        n = _require_int(args[0], name)
        if n < 0:
            return '-' + prefix + _format_base_integer(-n, base, False)
        return prefix + _format_base_integer(n, base, False)
    return handler


def _bit_bin(op, name: str):
    def handler(args, ctx, pos):
        _arity(args, 2, name)
        a = _require_int(args[0], name)
        b = _require_int(args[1], name)
        return Fraction(op(a, b))
    return handler


def _bitnot_handler(args, ctx, pos):
    _arity(args, 1, 'bitnot')
    return Fraction(~_require_int(args[0], 'bitnot'))


def _shift_handler(direction: str):
    def handler(args, ctx, pos):
        name = 'shl' if direction == '<<' else 'shr'
        _arity(args, 2, name)
        a = _require_int(args[0], name)
        n = _require_int(args[1], name)
        if n < 0 or n > 100000:
            raise CalculatorError('Shift count out of range', 'invalid_arguments')
        return Fraction(a << n if direction == '<<' else a >> n)
    return handler


_register(['to_base'], _to_base_handler)
_register(['from_base', 'dec'], _from_base_handler)
_register(['hex'], _make_base_fn(16, '0x', 'hex'))
_register(['bin'], _make_base_fn(2, '0b', 'bin'))
_register(['oct'], _make_base_fn(8, '0o', 'oct'))
_register(['bitand'], _bit_bin(lambda a, b: a & b, 'bitand'))
_register(['bitor'], _bit_bin(lambda a, b: a | b, 'bitor'))
_register(['bitxor', 'bxor'], _bit_bin(lambda a, b: a ^ b, 'bitxor'))
_register(['bitnot', 'bnot'], _bitnot_handler)
_register(['shl'], _shift_handler('<<'))
_register(['shr'], _shift_handler('>>'))


# --- angle helpers ---

def _degrees_handler(args, ctx, pos):
    _arity(args, 1, 'degrees')
    _reject_container(args[0], 'degrees')
    return degrees_value(args[0])


def _radians_handler(args, ctx, pos):
    _arity(args, 1, 'radians')
    _reject_container(args[0], 'radians')
    return radians_value(args[0])


def _gradians_handler(args, ctx, pos):
    _arity(args, 1, 'gradians')
    _reject_container(args[0], 'gradians')
    return gradians_value(args[0])


_register(['degrees', 'deg', 'todeg'], _degrees_handler)
_register(['radians', 'rad', 'torad'], _radians_handler)
_register(['gradians', 'grad', 'tograd'], _gradians_handler)


# --- units ---

def _unit_handler(args, ctx, pos):
    _arity(args, 1, 'unit')
    name = args[0]
    if not isinstance(name, str):
        raise CalculatorError('unit expects a unit name as text, e.g. unit("km")', 'invalid_arguments')
    unit = parse_unit(name)
    unit = Unit(name.strip(), unit.factor, unit.dims, unit.offset, unit.kind)
    return Quantity(Fraction(1), unit)


def _quantity_handler(args, ctx, pos):
    _arity(args, 2, 'quantity')
    value = args[0]
    name = args[1]
    if not isinstance(name, str):
        raise CalculatorError('quantity expects a unit name as text', 'invalid_arguments')
    _reject_container(value, 'quantity')
    unit = parse_unit(name)
    unit = Unit(name.strip(), unit.factor, unit.dims, unit.offset, unit.kind)
    return Quantity(value, unit)


def _convert_handler(args, ctx, pos):
    _arity_range(args, 1, 3, 'convert')
    if len(args) == 1:
        if not isinstance(args[0], str):
            raise CalculatorError('convert expects a query string such as "60 mph to m/s"', 'invalid_arguments')
        res = convert_query(args[0])
        _append_unit_steps(ctx, args[0], res)
        return res['result']
    if len(args) == 2:
        if not isinstance(args[0], Quantity):
            raise CalculatorError('convert(value, unit) expects a quantity as the first argument', 'invalid_arguments')
        if not isinstance(args[1], str):
            raise CalculatorError('convert target unit must be text', 'invalid_arguments')
        target = parse_unit(args[1])
        res_val = args[0].to_unit_value(target)
        ctx.steps.append({'rule': 'Convert units',
                          'detail': f'Convert {args[0].unit.name} to {args[1]} via SI base units.',
                          'latex': f'{format_float(res_val)} \\, {args[1]}'})
        return res_val
    # 3 arguments: value, from_unit, to_unit
    value, from_unit, to_unit = args
    if not isinstance(from_unit, str) or not isinstance(to_unit, str):
        raise CalculatorError('Unit names must be text', 'invalid_arguments')
    _reject_container(value, 'convert')
    res_val = convert_unit(value, from_unit, to_unit)
    u_from = parse_unit(from_unit)
    u_to = parse_unit(to_unit)
    ctx.steps.append({'rule': 'Identify dimensions',
                      'detail': f'{from_unit} and {to_unit} are both {dimension_label(u_from.dims)}.',
                      'latex': dimension_label(u_from.dims)})
    ctx.steps.append({'rule': 'Convert units',
                      'detail': f'Multiply by {u_from.factor:g} to SI base units, then divide by {u_to.factor:g}.',
                      'latex': f'{format_float(res_val)} \\, {to_unit}'})
    return res_val


def _to_unit_handler(args, ctx, pos):
    _arity(args, 2, 'to_unit')
    if not isinstance(args[0], Quantity):
        raise CalculatorError('to_unit expects a quantity as the first argument', 'invalid_arguments')
    if not isinstance(args[1], str):
        raise CalculatorError('to_unit target unit must be text', 'invalid_arguments')
    target = parse_unit(args[1])
    res_val = args[0].to_unit_value(target)
    ctx.steps.append({'rule': 'Convert quantity',
                      'detail': f'{args[0].unit.name} to {args[1]}.',
                      'latex': f'{format_float(res_val)} \\, {args[1]}'})
    return res_val


def _append_unit_steps(ctx: EvalContext, query: str, res: Dict[str, Any]) -> None:
    ctx.steps.append({'rule': 'Identify dimensions',
                      'detail': f"{res.get('from_unit')} and {res.get('to_unit')} both have dimensions {res.get('dimension_label')}.",
                      'latex': str(res.get('dimension_label', ''))})
    ctx.steps.append({'rule': 'Convert units',
                      'detail': f"{res.get('formatted')}",
                      'latex': str(res.get('formatted', ''))})


_register(['unit', 'u'], _unit_handler)
_register(['quantity', 'qty'], _quantity_handler)
_register(['convert'], _convert_handler)
_register(['to_unit'], _to_unit_handler)


# --- matrices and vectors ---

def _matrix_arg(v: Any, name: str) -> Matrix:
    if isinstance(v, Matrix):
        return v
    if isinstance(v, list):
        try:
            return Matrix(v)
        except CalculatorError:
            raise
    raise CalculatorError(f'{name} expects a matrix or list argument', 'matrix_error')


def _det_handler(args, ctx, pos):
    _arity(args, 1, 'det')
    m = _matrix_arg(args[0], 'det')
    value = matrix_det(m)
    ctx.steps.append({'rule': 'Determinant',
                      'detail': f'Evaluate the {m.nrows}x{m.ncols} determinant by Gaussian elimination.',
                      'latex': str(format_matrix_entry(value, ctx.format_options()))})
    return value


def _inv_handler(args, ctx, pos):
    _arity(args, 1, 'inv')
    m = _matrix_arg(args[0], 'inv')
    value = matrix_inverse(m)
    ctx.steps.append({'rule': 'Inverse',
                      'detail': f'Row-reduce [A | I] to obtain the inverse of a {m.nrows}x{m.ncols} matrix.',
                      'latex': format_matrix_latex(value)})
    return value


def _transpose_handler(args, ctx, pos):
    _arity(args, 1, 'transpose')
    return matrix_transpose(_matrix_arg(args[0], 'transpose'))


def _trace_handler(args, ctx, pos):
    _arity(args, 1, 'trace')
    return matrix_trace(_matrix_arg(args[0], 'trace'))


def _rank_handler(args, ctx, pos):
    _arity(args, 1, 'rank')
    return Fraction(matrix_rank(_matrix_arg(args[0], 'rank')))


def _rref_handler(args, ctx, pos):
    _arity(args, 1, 'rref')
    m = _matrix_arg(args[0], 'rref')
    out, pivots = matrix_rref(m)
    ctx.steps.append({'rule': 'Reduced row echelon form',
                      'detail': 'Pivot columns: ' + (', '.join(str(p + 1) for p in pivots) if pivots else 'none'),
                      'latex': format_matrix_latex(out)})
    return out


def _solve_handler(args, ctx, pos):
    _arity(args, 2, 'solve')
    m = _matrix_arg(args[0], 'solve')
    rhs = args[1]
    if isinstance(rhs, Matrix):
        b = rhs
    elif isinstance(rhs, list):
        b = Matrix([rhs]) if (rhs and not isinstance(rhs[0], (list, tuple))) else Matrix(rhs)
    else:
        raise CalculatorError('solve expects a matrix and a vector', 'matrix_error')
    value = matrix_solve(m, b)
    ctx.steps.append({'rule': 'Solve linear system',
                      'detail': 'Augment A with b and row-reduce to reduced row echelon form.',
                      'latex': format_matrix_latex(value)})
    return value


def _identity_handler(args, ctx, pos):
    _arity(args, 1, 'identity')
    return matrix_identity(_require_int(args[0], 'identity'))


def _zeros_handler(args, ctx, pos):
    _arity_range(args, 1, 2, 'zeros')
    r = _require_int(args[0], 'zeros')
    c = _require_int(args[1], 'zeros') if len(args) == 2 else r
    if r < 1 or c < 1 or r > 200 or c > 200:
        raise CalculatorError('Matrix dimensions must be between 1 and 200', 'matrix_error')
    return Matrix([[Fraction(0) for _ in range(c)] for _ in range(r)])


def _ones_handler(args, ctx, pos):
    _arity_range(args, 1, 2, 'ones')
    r = _require_int(args[0], 'ones')
    c = _require_int(args[1], 'ones') if len(args) == 2 else r
    if r < 1 or c < 1 or r > 200 or c > 200:
        raise CalculatorError('Matrix dimensions must be between 1 and 200', 'matrix_error')
    return Matrix([[Fraction(1) for _ in range(c)] for _ in range(r)])


def _diag_handler(args, ctx, pos):
    _arity(args, 1, 'diag')
    vals = _flatten_data([args[0]])
    n = len(vals)
    if n < 1 or n > 200:
        raise CalculatorError('diag expects between 1 and 200 entries', 'matrix_error')
    return Matrix([[vals[i] if i == j else Fraction(0) for j in range(n)] for i in range(n)])


def _vector_data(v: Any, name: str) -> List[Any]:
    if isinstance(v, Matrix):
        if v.nrows == 1:
            return list(v.rows[0])
        if v.ncols == 1:
            return [row[0] for row in v.rows]
        raise CalculatorError(f'{name} expects a vector (row or column matrix)', 'matrix_error')
    if isinstance(v, (list, tuple)):
        return list(v)
    raise CalculatorError(f'{name} expects a vector', 'matrix_error')


def _dot_handler(args, ctx, pos):
    _arity(args, 2, 'dot')
    u = _vector_data(args[0], 'dot')
    v = _vector_data(args[1], 'dot')
    if len(u) != len(v):
        raise CalculatorError('dot expects vectors of equal length', 'matrix_error')
    acc: Any = Fraction(0)
    for a, b in zip(u, v):
        acc = add_values(acc, mul_values(a, b))
    return acc


def _cross_handler(args, ctx, pos):
    _arity(args, 2, 'cross')
    u = _vector_data(args[0], 'cross')
    v = _vector_data(args[1], 'cross')
    if len(u) != 3 or len(v) != 3:
        raise CalculatorError('cross expects two 3-dimensional vectors', 'matrix_error')
    return Matrix([[sub_values(mul_values(u[1], v[2]), mul_values(u[2], v[1])),
                    sub_values(mul_values(u[2], v[0]), mul_values(u[0], v[2])),
                    sub_values(mul_values(u[0], v[1]), mul_values(u[1], v[0]))]])


def _norm_handler(args, ctx, pos):
    _arity(args, 1, 'norm')
    u = _vector_data(args[0], 'norm')
    acc: Any = Fraction(0)
    for a in u:
        acc = add_values(acc, mul_values(a, a))
    return sqrt_value(acc, ctx.complex_mode)


def _matmul_handler(args, ctx, pos):
    _arity(args, 2, 'matmul')
    return _matrix_mul(_matrix_arg(args[0], 'matmul'), _matrix_arg(args[1], 'matmul'))


def _adj_handler(args, ctx, pos):
    _arity(args, 1, 'adj')
    return matrix_adjugate(_matrix_arg(args[0], 'adj'))


def _matpow_handler(args, ctx, pos):
    _arity(args, 2, 'matpow')
    return matrix_pow(_matrix_arg(args[0], 'matpow'), _require_int(args[1], 'matpow'))


_register(['det', 'determinant'], _det_handler)
_register(['inv', 'inverse'], _inv_handler)
_register(['transpose', 'trans'], _transpose_handler)
_register(['trace', 'tr'], _trace_handler)
_register(['rank'], _rank_handler)
_register(['rref'], _rref_handler)
_register(['solve', 'linsolve'], _solve_handler)
_register(['identity', 'eye'], _identity_handler)
_register(['zeros'], _zeros_handler)
_register(['ones'], _ones_handler)
_register(['diag'], _diag_handler)
_register(['dot'], _dot_handler)
_register(['cross'], _cross_handler)
_register(['norm', 'magnitude'], _norm_handler)
_register(['matmul'], _matmul_handler)
_register(['adj', 'adjugate'], _adj_handler)
_register(['matpow'], _matpow_handler)


# ---------------------------------------------------------------------------
# Statistics, regression and probability distributions
# ---------------------------------------------------------------------------

def _stat_list(args: Sequence[Any], name: str) -> List[Any]:
    if not args:
        raise CalculatorError(f'{name} needs data', 'invalid_arguments')
    vals = _flatten_data(args, name)
    if not vals:
        raise CalculatorError(f'{name} needs at least one value', 'invalid_arguments')
    for v in vals:
        _reject_container(v, name)
    return vals


def _stat_fractions(vals: Sequence[Any]) -> Optional[List[Fraction]]:
    out = []
    for v in vals:
        f = _as_fraction(v)
        if f is None:
            return None
        out.append(f)
    return out


def _stat_floats(vals: Sequence[Any], name: str) -> List[float]:
    out = []
    for v in vals:
        z = _to_complex(v)
        if z.imag != 0:
            raise CalculatorError(f'{name} expects real values', 'invalid_arguments')
        out.append(z.real)
    return out


def _real_sort_key(v: Any, name: str = 'statistics') -> float:
    z = _to_complex(v)
    if z.imag != 0:
        raise CalculatorError(f'{name} expects real values', 'invalid_arguments')
    return z.real


def _mean_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'mean')
    vals = _stat_list(args, 'mean')
    acc: Any = Fraction(0)
    for v in vals:
        acc = add_values(acc, v)
    return div_values(acc, Fraction(len(vals)))


def _median_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'median')
    vals = sorted(_stat_list(args, 'median'), key=lambda v: _real_sort_key(v, 'median'))
    n = len(vals)
    if n % 2:
        return vals[n // 2]
    return div_values(add_values(vals[n // 2 - 1], vals[n // 2]), Fraction(2))


def _mode_key(v: Any) -> Any:
    if isinstance(v, Fraction):
        return ('q', v)
    if isinstance(v, int):
        return ('q', Fraction(v))
    if isinstance(v, Gaussian):
        return ('g', v.re, v.im)
    if isinstance(v, SymExpr):
        return ('s', v.terms)
    if isinstance(v, complex):
        return ('c', v)
    if isinstance(v, float):
        return ('f', v)
    return ('o', repr(v))


def _mode_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'mode')
    vals = _stat_list(args, 'mode')
    counts: Dict[Any, int] = {}
    store: Dict[Any, Any] = {}
    for v in vals:
        k = _mode_key(v)
        counts[k] = counts.get(k, 0) + 1
        store[k] = v
    best = max(counts.values())
    modes = [store[k] for k, c in counts.items() if c == best]
    modes.sort(key=lambda v: _real_sort_key(v, 'mode'))
    if len(modes) == 1:
        return modes[0]
    return Matrix([modes])


def _variance_exact_or_float(vals: Sequence[Any], sample: bool, name: str) -> Any:
    n = len(vals)
    if n == 0:
        raise CalculatorError(f'{name} needs at least one value', 'invalid_arguments')
    if sample and n < 2:
        raise CalculatorError(f'{name} requires at least two values', 'domain_error')
    fr = _stat_fractions(vals)
    if fr is not None:
        mean = sum(fr, Fraction(0)) / n
        ss = sum(((x - mean) ** 2 for x in fr), Fraction(0))
        return ss / (n - 1 if sample else n)
    xs = _stat_floats(vals, name)
    mean_f = sum(xs) / n
    ss_f = sum((x - mean_f) ** 2 for x in xs)
    return ss_f / (n - 1 if sample else n)


def _variance_handler(sample: bool, name: str):
    def handler(args, ctx, pos):
        _arity_range(args, 1, None, name)
        vals = _stat_list(args, name)
        return _variance_exact_or_float(vals, sample, name)
    return handler


def _stdev_handler(sample: bool, name: str):
    def handler(args, ctx, pos):
        _arity_range(args, 1, None, name)
        vals = _stat_list(args, name)
        var = _variance_exact_or_float(vals, sample, name)
        if isinstance(var, Fraction):
            if var < 0:
                raise CalculatorError('Variance is negative', 'domain_error')
            p, q = var.numerator, var.denominator
            sp, sq = math.isqrt(p), math.isqrt(q)
            if sp * sp == p and sq * sq == q:
                return Fraction(sp, sq)
            return math.sqrt(float(var))
        return math.sqrt(float(var))
    return handler


def _range_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'range')
    vals = _stat_list(args, 'range')
    ordered = sorted(vals, key=lambda v: _real_sort_key(v, 'range'))
    return sub_values(ordered[-1], ordered[0])


def _percentile_of(vals: Sequence[Any], p: Any, name: str) -> Any:
    pf = _as_fraction(p)
    if pf is None:
        pf = Fraction(_to_float(p))
    if pf < 0 or pf > 100:
        raise CalculatorError(f'{name} percentile must be between 0 and 100', 'domain_error')
    ordered = sorted(vals, key=lambda v: _real_sort_key(v, name))
    n = len(ordered)
    if n == 1:
        return ordered[0]
    pos_f = pf * Fraction(n - 1, 100)
    lo = math.floor(pos_f)
    hi = math.ceil(pos_f)
    if lo == hi:
        return ordered[int(lo)]
    frac = pos_f - lo
    return add_values(mul_values(Fraction(1) - frac, ordered[lo]),
                      mul_values(frac, ordered[hi]))


def _percentile_handler(args, ctx, pos):
    _arity(args, 2, 'percentile')
    vals = _stat_list([args[0]], 'percentile')
    _reject_container(args[1], 'percentile')
    return _percentile_of(vals, args[1], 'percentile')


def _quantile_handler(args, ctx, pos):
    _arity(args, 2, 'quantile')
    vals = _stat_list([args[0]], 'quantile')
    _reject_container(args[1], 'quantile')
    q = args[1]
    qf = _as_fraction(q)
    if qf is None:
        qf = Fraction(_to_float(q))
    if qf < 0 or qf > 1:
        raise CalculatorError('quantile q must be between 0 and 1', 'domain_error')
    return _percentile_of(vals, qf * 100, 'quantile')


def _quartiles_handler(args, ctx, pos):
    _arity(args, 1, 'quartiles')
    vals = _stat_list([args[0]], 'quartiles')
    return Matrix([[_percentile_of(vals, 25, 'quartiles'),
                    _percentile_of(vals, 50, 'quartiles'),
                    _percentile_of(vals, 75, 'quartiles')]])


def _sumsq_handler(args, ctx, pos):
    _arity_range(args, 1, None, 'sumsq')
    vals = _stat_list(args, 'sumsq')
    acc: Any = Fraction(0)
    for v in vals:
        acc = add_values(acc, mul_values(v, v))
    return acc


_register(['mean', 'average', 'avg'], _mean_handler)
_register(['median'], _median_handler)
_register(['mode'], _mode_handler)
_register(['variance', 'var', 'vars', 'sample_variance', 'var_s'], _variance_handler(True, 'variance'))
_register(['varp', 'variancep', 'population_variance', 'var_p'], _variance_handler(False, 'varp'))
_register(['stdev', 'std', 'stddev', 'stdevs', 'sample_stdev', 'sample_std', 'standard_deviation'], _stdev_handler(True, 'stdev'))
_register(['stdevp', 'stdp', 'population_stdev', 'population_std', 'stdev_p'], _stdev_handler(False, 'stdevp'))
_register(['range'], _range_handler)
_register(['percentile', 'pct'], _percentile_handler)
_register(['quantile'], _quantile_handler)
_register(['quartiles'], _quartiles_handler)
_register(['sumsq', 'sumsqr'], _sumsq_handler)


def _pair_lists(args: Sequence[Any], name: str) -> Tuple[List[Any], List[Any]]:
    _arity(args, 2, name)
    xs = _stat_list([args[0]], name)
    ys = _stat_list([args[1]], name)
    if len(xs) != len(ys):
        raise CalculatorError(f'{name} expects two lists of equal length', 'invalid_arguments')
    if len(xs) < 2:
        raise CalculatorError(f'{name} requires at least two data points', 'domain_error')
    return xs, ys


def _covariance_core(xs: Sequence[Any], ys: Sequence[Any], sample: bool, name: str) -> Any:
    n = len(xs)
    fx, fy = _stat_fractions(xs), _stat_fractions(ys)
    if fx is not None and fy is not None:
        mx = sum(fx, Fraction(0)) / n
        my = sum(fy, Fraction(0)) / n
        sxy = sum(((a - mx) * (b - my) for a, b in zip(fx, fy)), Fraction(0))
        return sxy / (n - 1 if sample else n)
    ax = _stat_floats(xs, name)
    ay = _stat_floats(ys, name)
    mx = sum(ax) / n
    my = sum(ay) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(ax, ay))
    return sxy / (n - 1 if sample else n)


def _cov_handler(args, ctx, pos):
    _arity(args, 2, 'cov')
    xs = _stat_list([args[0]], 'cov')
    ys = _stat_list([args[1]], 'cov')
    if len(xs) != len(ys) or len(xs) < 2:
        raise CalculatorError('cov expects two lists of equal length (at least 2 points)', 'invalid_arguments')
    return _covariance_core(xs, ys, True, 'cov')


def _covp_handler(args, ctx, pos):
    _arity(args, 2, 'covp')
    xs = _stat_list([args[0]], 'covp')
    ys = _stat_list([args[1]], 'covp')
    if len(xs) != len(ys) or len(xs) < 1:
        raise CalculatorError('covp expects two lists of equal length', 'invalid_arguments')
    return _covariance_core(xs, ys, False, 'covp')


def _corr_core(xs: Sequence[Any], ys: Sequence[Any]) -> Any:
    n = len(xs)
    if n < 2:
        raise CalculatorError('corr requires at least two data points', 'domain_error')
    fx, fy = _stat_fractions(xs), _stat_fractions(ys)
    if fx is not None and fy is not None:
        mx = sum(fx, Fraction(0)) / n
        my = sum(fy, Fraction(0)) / n
        sxy = sum(((a - mx) * (b - my) for a, b in zip(fx, fy)), Fraction(0))
        sxx = sum(((a - mx) ** 2 for a in fx), Fraction(0))
        syy = sum(((b - my) ** 2 for b in fy), Fraction(0))
        if sxx == 0 or syy == 0:
            raise CalculatorError('correlation is undefined when a variable is constant', 'domain_error')
        r_abs = _sym_sqrt_fraction((sxy * sxy) / (sxx * syy))
        return neg_value(r_abs) if sxy < 0 else r_abs
    ax = _stat_floats(xs, 'corr')
    ay = _stat_floats(ys, 'corr')
    mx = sum(ax) / n
    my = sum(ay) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(ax, ay))
    sxx = sum((a - mx) ** 2 for a in ax)
    syy = sum((b - my) ** 2 for b in ay)
    if sxx == 0 or syy == 0:
        raise CalculatorError('correlation is undefined when a variable is constant', 'domain_error')
    return sxy / math.sqrt(sxx * syy)


def _corr_handler(args, ctx, pos):
    _arity(args, 2, 'corr')
    xs = _stat_list([args[0]], 'corr')
    ys = _stat_list([args[1]], 'corr')
    if len(xs) != len(ys):
        raise CalculatorError('corr expects two lists of equal length', 'invalid_arguments')
    val = _corr_core(xs, ys)
    ctx.steps.append({'rule': 'Correlation',
                      'detail': 'Pearson correlation coefficient r = Sxy / sqrt(Sxx·Syy).',
                      'latex': format_matrix_entry(val, ctx.format_options())})
    return val


def _linreg_coeffs(xs: Sequence[Any], ys: Sequence[Any], name: str = 'linreg') -> Tuple[Any, Any]:
    n = len(xs)
    fx, fy = _stat_fractions(xs), _stat_fractions(ys)
    if fx is not None and fy is not None:
        sx = sum(fx, Fraction(0))
        sy = sum(fy, Fraction(0))
        sxx = sum((a * a for a in fx), Fraction(0))
        sxy = sum((a * b for a, b in zip(fx, fy)), Fraction(0))
        denom = n * sxx - sx * sx
        if denom == 0:
            raise CalculatorError(f'{name}: x values are all equal; no unique regression line', 'domain_error')
        m = (n * sxy - sx * sy) / denom
        b = (sy - m * sx) / n
        return m, b
    ax = _stat_floats(xs, name)
    ay = _stat_floats(ys, name)
    mx = sum(ax) / n
    my = sum(ay) / n
    sxx = sum((a - mx) ** 2 for a in ax)
    if sxx == 0:
        raise CalculatorError(f'{name}: x values are all equal; no unique regression line', 'domain_error')
    sxy = sum((a - mx) * (b - my) for a, b in zip(ax, ay))
    m = sxy / sxx
    b = my - m * mx
    return m, b


def _linreg_handler(args, ctx, pos):
    _arity(args, 2, 'linreg')
    xs = _stat_list([args[0]], 'linreg')
    ys = _stat_list([args[1]], 'linreg')
    if len(xs) != len(ys) or len(xs) < 2:
        raise CalculatorError('linreg expects two lists of equal length (at least 2 points)', 'invalid_arguments')
    m, b = _linreg_coeffs(xs, ys)
    ctx.steps.append({'rule': 'Linear regression',
                      'detail': f'Least-squares fit: y = {format_matrix_entry(m, ctx.format_options())}x + {format_matrix_entry(b, ctx.format_options())}',
                      'latex': f'y = {format_matrix_entry(m, ctx.format_options())}x + {format_matrix_entry(b, ctx.format_options())}'})
    return Matrix([[m, b]])


def _quadreg_handler(args, ctx, pos):
    _arity(args, 2, 'quadreg')
    xs = _stat_list([args[0]], 'quadreg')
    ys = _stat_list([args[1]], 'quadreg')
    if len(xs) != len(ys) or len(xs) < 3:
        raise CalculatorError('quadreg expects two lists of equal length (at least 3 points)', 'invalid_arguments')
    fx, fy = _stat_fractions(xs), _stat_fractions(ys)
    if fx is not None and fy is not None:
        gx, gy = fx, fy
    else:
        gx = _stat_floats(xs, 'quadreg')
        gy = _stat_floats(ys, 'quadreg')
        gx = [Fraction(x) for x in gx]
        gy = [Fraction(y) for y in gy]
    s = [sum((x ** k for x in gx), Fraction(0)) for k in range(5)]
    t = [sum((y * (x ** k) for x, y in zip(gx, gy)), Fraction(0)) for k in range(3)]
    A = Matrix([[s[0], s[1], s[2]], [s[1], s[2], s[3]], [s[2], s[3], s[4]]])
    B = Matrix([[t[0]], [t[1]], [t[2]]])
    sol = matrix_solve(A, B)
    coeffs = [sol.rows[0][0], sol.rows[1][0], sol.rows[2][0]]
    ctx.steps.append({'rule': 'Quadratic regression',
                      'detail': 'Solve the 3x3 normal equations for y = ax² + bx + c.',
                      'latex': 'y = ' + ' + '.join(f'{format_matrix_entry(c, ctx.format_options())}·x^{2-i}' for i, c in enumerate(coeffs))})
    return Matrix([[coeffs[0], coeffs[1], coeffs[2]]])


def _expreg_handler(args, ctx, pos):
    _arity(args, 2, 'expreg')
    xs = _stat_list([args[0]], 'expreg')
    ys = _stat_list([args[1]], 'expreg')
    if len(xs) != len(ys) or len(xs) < 2:
        raise CalculatorError('expreg expects two lists of equal length (at least 2 points)', 'invalid_arguments')
    ax = _stat_floats(xs, 'expreg')
    ay = _stat_floats(ys, 'expreg')
    if any(y <= 0 for y in ay):
        raise CalculatorError('expreg requires positive y values', 'domain_error')
    ly = [math.log(y) for y in ay]
    n = len(ax)
    mx = sum(ax) / n
    my = sum(ly) / n
    sxx = sum((x - mx) ** 2 for x in ax)
    if sxx == 0:
        raise CalculatorError('expreg: x values are all equal', 'domain_error')
    b = sum((x - mx) * (y - my) for x, y in zip(ax, ly)) / sxx
    c = my - b * mx
    a = math.exp(c)
    ctx.steps.append({'rule': 'Exponential regression',
                      'detail': 'Fit ln y = ln a + bx by least squares.',
                      'latex': f'y = {format_float(a)}·e^{{({format_float(b)})x}}'})
    return Matrix([[a, b]])


def _logreg_handler(args, ctx, pos):
    _arity(args, 2, 'logreg')
    xs = _stat_list([args[0]], 'logreg')
    ys = _stat_list([args[1]], 'logreg')
    if len(xs) != len(ys) or len(xs) < 2:
        raise CalculatorError('logreg expects two lists of equal length (at least 2 points)', 'invalid_arguments')
    ax = _stat_floats(xs, 'logreg')
    ay = _stat_floats(ys, 'logreg')
    if any(x <= 0 for x in ax):
        raise CalculatorError('logreg requires positive x values', 'domain_error')
    lx = [math.log(x) for x in ax]
    n = len(lx)
    mx = sum(lx) / n
    my = sum(ay) / n
    sxx = sum((x - mx) ** 2 for x in lx)
    if sxx == 0:
        raise CalculatorError('logreg: x values are all equal', 'domain_error')
    b = sum((x - mx) * (y - my) for x, y in zip(lx, ay)) / sxx
    a = my - b * mx
    ctx.steps.append({'rule': 'Logarithmic regression',
                      'detail': 'Fit y = a + b ln x by least squares.',
                      'latex': f'y = {format_float(a)} + {format_float(b)}·ln(x)'})
    return Matrix([[a, b]])


def _powreg_handler(args, ctx, pos):
    _arity(args, 2, 'powreg')
    xs = _stat_list([args[0]], 'powreg')
    ys = _stat_list([args[1]], 'powreg')
    if len(xs) != len(ys) or len(xs) < 2:
        raise CalculatorError('powreg expects two lists of equal length (at least 2 points)', 'invalid_arguments')
    ax = _stat_floats(xs, 'powreg')
    ay = _stat_floats(ys, 'powreg')
    if any(x <= 0 for x in ax) or any(y <= 0 for y in ay):
        raise CalculatorError('powreg requires positive x and y values', 'domain_error')
    lx = [math.log(x) for x in ax]
    ly = [math.log(y) for y in ay]
    n = len(lx)
    mx = sum(lx) / n
    my = sum(ly) / n
    sxx = sum((x - mx) ** 2 for x in lx)
    if sxx == 0:
        raise CalculatorError('powreg: x values are all equal', 'domain_error')
    b = sum((x - mx) * (y - my) for x, y in zip(lx, ly)) / sxx
    c = my - b * mx
    a = math.exp(c)
    ctx.steps.append({'rule': 'Power regression',
                      'detail': 'Fit ln y = ln a + b ln x by least squares.',
                      'latex': f'y = {format_float(a)}·x^{{{format_float(b)}}}'})
    return Matrix([[a, b]])


_register(['cov', 'covariance'], _cov_handler)
_register(['covp', 'covariancep', 'population_covariance'], _covp_handler)
_register(['corr', 'correlation', 'r'], _corr_handler)
_register(['linreg', 'linear_regression', 'linregress'], _linreg_handler)
_register(['quadreg', 'quadratic_regression'], _quadreg_handler)
_register(['expreg', 'exponential_regression'], _expreg_handler)
_register(['logreg', 'logarithmic_regression'], _logreg_handler)
_register(['powreg', 'power_regression'], _powreg_handler)


# --- distribution special functions ---

def _norm_pdf_fn(x: float, mu: float = 0.0, sigma: float = 1.0) -> float:
    z = (x - mu) / sigma
    return math.exp(-0.5 * z * z) / (sigma * math.sqrt(2.0 * math.pi))


def _norm_cdf_fn(x: float, mu: float = 0.0, sigma: float = 1.0) -> float:
    z = (x - mu) / (sigma * math.sqrt(2.0))
    return 0.5 * math.erfc(-z)


def _norm_ppf_fn(p: float, mu: float = 0.0, sigma: float = 1.0) -> float:
    if p <= 0.0 or p >= 1.0:
        raise CalculatorError('Probability must be strictly between 0 and 1', 'domain_error')
    import statistics as _statistics
    return mu + sigma * _statistics.NormalDist().inv_cdf(p)


def _gammainc_p(a: float, x: float) -> float:
    """Regularised lower incomplete gamma P(a, x)."""
    if x <= 0.0:
        return 0.0
    if a <= 0.0:
        raise CalculatorError('Invalid gamma shape parameter', 'domain_error')
    if x < a + 1.0:
        ap = a
        summ = 1.0 / a
        delta = summ
        for _ in range(2000):
            ap += 1.0
            delta *= x / ap
            summ += delta
            if abs(delta) < abs(summ) * 1e-16:
                break
        log_pref = -x + a * math.log(x) - math.lgamma(a)
        try:
            return summ * math.exp(log_pref)
        except OverflowError:
            return 1.0
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 2000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    log_pref = -x + a * math.log(x) - math.lgamma(a)
    try:
        q = math.exp(log_pref) * h
    except OverflowError:
        q = 0.0
    return min(1.0, max(0.0, 1.0 - q))


def _betacf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 2000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    if a <= 0.0 or b <= 0.0:
        raise CalculatorError('Invalid beta parameters', 'domain_error')
    log_bt = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
              + a * math.log(x) + b * math.log(1.0 - x))
    try:
        bt = math.exp(log_bt)
    except OverflowError:
        bt = math.inf
    if x < (a + 1.0) / (a + b + 2.0):
        return min(1.0, max(0.0, bt * _betacf(a, b, x) / a))
    return min(1.0, max(0.0, 1.0 - bt * _betacf(b, a, 1.0 - x) / b))


def _invert_cdf(cdf_fn, p: float, lo: float, hi: float) -> float:
    if p <= 0.0 or p >= 1.0:
        raise CalculatorError('Probability must be strictly between 0 and 1', 'domain_error')
    a, b = lo, hi
    # Expand bracket if needed
    for _ in range(200):
        if cdf_fn(a) <= p:
            break
        a = lo - (b - lo) if lo == 0 else lo - (b - a) * 2.0
        if a < -1e12:
            break
    for _ in range(200):
        if cdf_fn(b) >= p:
            break
        b = hi + (b - a) * 2.0 if b == hi else b * 2.0 + 1.0
        if b > 1e12:
            break
    for _ in range(200):
        mid = 0.5 * (a + b)
        if cdf_fn(mid) < p:
            a = mid
        else:
            b = mid
        if abs(b - a) <= 1e-14 * max(1.0, abs(mid)):
            break
    return 0.5 * (a + b)


def _normal_params(args: Sequence[Any], name: str) -> Tuple[float, float]:
    if len(args) == 1:
        return 0.0, 1.0
    if len(args) == 3:
        mu, sigma = _to_float(args[1]), _to_float(args[2])
        if sigma <= 0:
            raise CalculatorError(f'{name}: standard deviation must be positive', 'domain_error')
        return mu, sigma
    raise CalculatorError(f'{name} expects (x), (x, mu, sigma), (a, b) or (a, b, mu, sigma)', 'invalid_arguments')


def _normal_cdf_interval(args: Sequence[Any], name: str) -> Optional[float]:
    if len(args) == 2:
        a, b = _to_float(args[0]), _to_float(args[1])
        return _norm_cdf_fn(b) - _norm_cdf_fn(a)
    if len(args) == 4:
        a, b = _to_float(args[0]), _to_float(args[1])
        mu, sigma = _to_float(args[2]), _to_float(args[3])
        if sigma <= 0:
            raise CalculatorError(f'{name}: standard deviation must be positive', 'domain_error')
        return _norm_cdf_fn(b, mu, sigma) - _norm_cdf_fn(a, mu, sigma)
    return None


def _norm_pdf_handler(args, ctx, pos):
    _arity_range(args, 1, 3, 'normpdf')
    x = _to_float(args[0])
    mu, sigma = _normal_params(args, 'normpdf')
    return _norm_pdf_fn(x, mu, sigma)


def _norm_cdf_handler(args, ctx, pos):
    if len(args) in (2, 4):
        return _normal_cdf_interval(args, 'normcdf')
    _arity_range(args, 1, 3, 'normcdf')
    x = _to_float(args[0])
    mu, sigma = _normal_params(args, 'normcdf')
    return _norm_cdf_fn(x, mu, sigma)


def _norm_sf_handler(args, ctx, pos):
    _arity_range(args, 1, 3, 'normsf')
    x = _to_float(args[0])
    mu, sigma = _normal_params(args, 'normsf')
    return 1.0 - _norm_cdf_fn(x, mu, sigma)


def _norm_ppf_handler(args, ctx, pos):
    _arity_range(args, 1, 3, 'norminv')
    p = _to_float(args[0])
    mu, sigma = _normal_params(args, 'norminv')
    return _norm_ppf_fn(p, mu, sigma)


def _binom_check(n: Any, p: Any, name: str) -> Tuple[int, float]:
    ni = _require_int(n, name)
    pf = _to_float(p)
    if ni < 0:
        raise CalculatorError(f'{name}: n must be non-negative', 'domain_error')
    if pf < 0 or pf > 1:
        raise CalculatorError(f'{name}: probability must be between 0 and 1', 'domain_error')
    return ni, pf


def _binom_pmf(k: int, n: int, p: float) -> float:
    if k < 0 or k > n:
        return 0.0
    if p == 0.0:
        return 1.0 if k == 0 else 0.0
    if p == 1.0:
        return 1.0 if k == n else 0.0
    if n <= 1000:
        return math.comb(n, k) * (p ** k) * ((1.0 - p) ** (n - k))
    logp = (math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
            + k * math.log(p) + (n - k) * math.log(1.0 - p))
    return math.exp(logp)


def _binom_cdf(k: int, n: int, p: float) -> float:
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p == 0.0:
        return 1.0
    if p == 1.0:
        return 0.0 if k < n else 1.0
    return _betainc(n - k, k + 1, 1.0 - p)


def _binom_pmf_handler(args, ctx, pos):
    _arity(args, 3, 'binompdf')
    k = _require_int(args[0], 'binompdf')
    n, p = _binom_check(args[1], args[2], 'binompdf')
    return _binom_pmf(k, n, p)


def _binom_cdf_handler(args, ctx, pos):
    _arity(args, 3, 'binomcdf')
    k = _require_int(args[0], 'binomcdf')
    n, p = _binom_check(args[1], args[2], 'binomcdf')
    return _binom_cdf(k, n, p)


def _poisson_pmf(k: int, lam: float) -> float:
    if k < 0:
        return 0.0
    if lam == 0.0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def _poisson_cdf(k: int, lam: float) -> float:
    if k < 0:
        return 0.0
    if lam == 0.0:
        return 1.0
    return 1.0 - _gammainc_p(k + 1.0, lam)


def _poisson_pmf_handler(args, ctx, pos):
    _arity(args, 2, 'poissonpdf')
    k = _require_int(args[0], 'poissonpdf')
    lam = _to_float(args[1])
    if lam < 0:
        raise CalculatorError('poissonpdf: lambda must be non-negative', 'domain_error')
    return _poisson_pmf(k, lam)


def _poisson_cdf_handler(args, ctx, pos):
    _arity(args, 2, 'poissoncdf')
    k = _require_int(args[0], 'poissoncdf')
    lam = _to_float(args[1])
    if lam < 0:
        raise CalculatorError('poissoncdf: lambda must be non-negative', 'domain_error')
    return _poisson_cdf(k, lam)


def _geom_pmf(k: int, p: float) -> float:
    if k < 1:
        return 0.0
    return ((1.0 - p) ** (k - 1)) * p


def _geom_cdf(k: int, p: float) -> float:
    if k < 1:
        return 0.0
    return 1.0 - (1.0 - p) ** int(math.floor(k))


def _geom_pmf_handler(args, ctx, pos):
    _arity(args, 2, 'geompmf')
    k = _require_int(args[0], 'geompmf')
    p = _to_float(args[1])
    if p <= 0 or p > 1:
        raise CalculatorError('geompmf: probability must be in (0, 1]', 'domain_error')
    return _geom_pmf(k, p)


def _geom_cdf_handler(args, ctx, pos):
    _arity(args, 2, 'geomcdf')
    k = _require_int(args[0], 'geomcdf')
    p = _to_float(args[1])
    if p <= 0 or p > 1:
        raise CalculatorError('geomcdf: probability must be in (0, 1]', 'domain_error')
    return _geom_cdf(k, p)


def _hypergeom_pmf(k: int, N: int, K: int, n: int) -> float:
    if k < 0 or k > K or k > n or n - k > N - K:
        return 0.0
    return math.comb(K, k) * math.comb(N - K, n - k) / math.comb(N, n)


def _hypergeom_cdf(k: int, N: int, K: int, n: int) -> float:
    lo = max(0, n - (N - K))
    hi = min(k, K, n)
    if hi < lo:
        return 0.0
    return sum(_hypergeom_pmf(j, N, K, n) for j in range(lo, hi + 1))


def _hypergeom_args(args, name: str):
    _arity(args, 4, name)
    k = _require_int(args[0], name)
    N = _require_int(args[1], name)
    K = _require_int(args[2], name)
    n = _require_int(args[3], name)
    if N < 1 or K < 0 or K > N or n < 0 or n > N:
        raise CalculatorError(f'{name}: require N >= 1, 0 <= K <= N and 0 <= n <= N', 'domain_error')
    return k, N, K, n


def _hypergeom_pmf_handler(args, ctx, pos):
    k, N, K, n = _hypergeom_args(args, 'hypergeompmf')
    return _hypergeom_pmf(k, N, K, n)


def _hypergeom_cdf_handler(args, ctx, pos):
    k, N, K, n = _hypergeom_args(args, 'hypergeomcdf')
    return _hypergeom_cdf(k, N, K, n)


def _chi2_pdf(x: float, df: float) -> float:
    if x < 0:
        return 0.0
    if x == 0:
        if df < 2:
            return math.inf
        if df == 2:
            return 0.5
        return 0.0
    k = df / 2.0
    return math.exp((k - 1.0) * math.log(x) - x / 2.0 - k * math.log(2.0) - math.lgamma(k))


def _chi2_cdf(x: float, df: float) -> float:
    if x <= 0:
        return 0.0
    return _gammainc_p(df / 2.0, x / 2.0)


def _chi2_pdf_handler(args, ctx, pos):
    _arity(args, 2, 'chi2pdf')
    x = _to_float(args[0])
    df = _to_float(args[1])
    if df <= 0:
        raise CalculatorError('chi2pdf: degrees of freedom must be positive', 'domain_error')
    return _chi2_pdf(x, df)


def _chi2_cdf_handler(args, ctx, pos):
    _arity(args, 2, 'chi2cdf')
    x = _to_float(args[0])
    df = _to_float(args[1])
    if df <= 0:
        raise CalculatorError('chi2cdf: degrees of freedom must be positive', 'domain_error')
    return _chi2_cdf(x, df)


def _chi2_inv_handler(args, ctx, pos):
    _arity(args, 2, 'chi2inv')
    p = _to_float(args[0])
    df = _to_float(args[1])
    if df <= 0:
        raise CalculatorError('chi2inv: degrees of freedom must be positive', 'domain_error')
    hi = max(1.0, df)
    while _chi2_cdf(hi, df) < p and hi < 1e12:
        hi *= 2.0
    return _invert_cdf(lambda v: _chi2_cdf(v, df), p, 0.0, hi)


def _t_pdf(x: float, df: float) -> float:
    log_c = math.lgamma((df + 1.0) / 2.0) - math.lgamma(df / 2.0) - 0.5 * math.log(df * math.pi)
    return math.exp(log_c - ((df + 1.0) / 2.0) * math.log1p(x * x / df))


def _t_cdf(x: float, df: float) -> float:
    if x == 0:
        return 0.5
    z = df / (df + x * x)
    ib = _betainc(df / 2.0, 0.5, z)
    if x > 0:
        return 1.0 - 0.5 * ib
    return 0.5 * ib


def _t_pdf_handler(args, ctx, pos):
    _arity(args, 2, 'tpdf')
    x = _to_float(args[0])
    df = _to_float(args[1])
    if df <= 0:
        raise CalculatorError('tpdf: degrees of freedom must be positive', 'domain_error')
    return _t_pdf(x, df)


def _t_cdf_handler(args, ctx, pos):
    _arity(args, 2, 'tcdf')
    x = _to_float(args[0])
    df = _to_float(args[1])
    if df <= 0:
        raise CalculatorError('tcdf: degrees of freedom must be positive', 'domain_error')
    return _t_cdf(x, df)


def _t_inv_handler(args, ctx, pos):
    _arity(args, 2, 'tinv')
    p = _to_float(args[0])
    df = _to_float(args[1])
    if df <= 0:
        raise CalculatorError('tinv: degrees of freedom must be positive', 'domain_error')
    hi = 10.0
    while _t_cdf(hi, df) < p and hi < 1e12:
        hi *= 2.0
    return _invert_cdf(lambda v: _t_cdf(v, df), p, -hi, hi)


def _f_pdf(x: float, d1: float, d2: float) -> float:
    if x < 0:
        return 0.0
    if x == 0:
        if d1 > 2:
            return 0.0
        if d1 == 2:
            return 1.0
        return math.inf
    a, b = d1 / 2.0, d2 / 2.0
    return math.exp((a - 1.0) * math.log(x) + math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                    + a * math.log(d1 / d2) - (a + b) * math.log1p(d1 * x / d2))


def _f_cdf(x: float, d1: float, d2: float) -> float:
    if x <= 0:
        return 0.0
    return _betainc(d1 / 2.0, d2 / 2.0, d1 * x / (d1 * x + d2))


def _f_pdf_handler(args, ctx, pos):
    _arity(args, 3, 'fpdf')
    x, d1, d2 = _to_float(args[0]), _to_float(args[1]), _to_float(args[2])
    if d1 <= 0 or d2 <= 0:
        raise CalculatorError('fpdf: degrees of freedom must be positive', 'domain_error')
    return _f_pdf(x, d1, d2)


def _f_cdf_handler(args, ctx, pos):
    _arity(args, 3, 'fcdf')
    x, d1, d2 = _to_float(args[0]), _to_float(args[1]), _to_float(args[2])
    if d1 <= 0 or d2 <= 0:
        raise CalculatorError('fcdf: degrees of freedom must be positive', 'domain_error')
    return _f_cdf(x, d1, d2)


def _f_inv_handler(args, ctx, pos):
    _arity(args, 3, 'finv')
    p, d1, d2 = _to_float(args[0]), _to_float(args[1]), _to_float(args[2])
    if d1 <= 0 or d2 <= 0:
        raise CalculatorError('finv: degrees of freedom must be positive', 'domain_error')
    hi = 1.0
    while _f_cdf(hi, d1, d2) < p and hi < 1e12:
        hi *= 2.0
    return _invert_cdf(lambda v: _f_cdf(v, d1, d2), p, 0.0, hi)


_register(['normpdf', 'norm_pdf', 'normalpdf', 'normal_pdf'], _norm_pdf_handler)
_register(['normcdf', 'norm_cdf', 'normalcdf', 'normal_cdf'], _norm_cdf_handler)
_register(['normsf', 'norm_sf', 'normalsf', 'normal_sf'], _norm_sf_handler)
_register(['norminv', 'norm_inv', 'normppf', 'norm_ppf', 'normalinv', 'invnorm'], _norm_ppf_handler)
_register(['binompdf', 'binom_pmf', 'binomialpdf', 'binomial_pmf'], _binom_pmf_handler)
_register(['binomcdf', 'binom_cdf', 'binomialcdf', 'binomial_cdf'], _binom_cdf_handler)
_register(['poissonpdf', 'poisson_pmf', 'poissonpmf'], _poisson_pmf_handler)
_register(['poissoncdf', 'poisson_cdf'], _poisson_cdf_handler)
_register(['geompmf', 'geom_pmf', 'geometric_pmf'], _geom_pmf_handler)
_register(['geomcdf', 'geom_cdf', 'geometric_cdf'], _geom_cdf_handler)
_register(['hypergeompmf', 'hypergeom_pmf', 'hypergeometric_pmf'], _hypergeom_pmf_handler)
_register(['hypergeomcdf', 'hypergeom_cdf', 'hypergeometric_cdf'], _hypergeom_cdf_handler)
_register(['chi2pdf', 'chi2_pdf', 'chisqpdf', 'chisquarepdf'], _chi2_pdf_handler)
_register(['chi2cdf', 'chi2_cdf', 'chisqcdf', 'chisquarecdf'], _chi2_cdf_handler)
_register(['chi2inv', 'chi2_inv', 'chi2ppf', 'chi2_ppf'], _chi2_inv_handler)
_register(['tpdf', 't_pdf', 'studenttpdf'], _t_pdf_handler)
_register(['tcdf', 't_cdf', 'studenttcdf'], _t_cdf_handler)
_register(['tinv', 't_inv', 'tppf', 't_ppf'], _t_inv_handler)
_register(['fpdf', 'f_pdf'], _f_pdf_handler)
_register(['fcdf', 'f_cdf'], _f_cdf_handler)
_register(['finv', 'f_inv', 'fppf', 'f_ppf'], _f_inv_handler)


# --- unit conversion queries ---

def _split_unit_query(text: str) -> Optional[Tuple[str, str, str]]:
    """Split a conversion query into (number_text, from_unit, to_unit)."""
    s = re.sub(r'^\s*(convert|how many|what is)\s+', '', str(text or '').strip(), flags=re.I)
    for token in ('->', '→', ' to ', ' in '):
        idx = s.lower().find(token)
        if idx > 0:
            left = s[:idx].strip()
            right = s[idx + len(token):].strip()
            if not right:
                continue
            m = re.match(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([^\s\d.+\-*/^()].*)$', left)
            if m:
                return m.group(1), m.group(2).strip(), right
    return None


def convert_query(query: str) -> Dict[str, Any]:
    """Parse and evaluate conversions such as ``"60 mph to m/s"`` or ``"100 °C in °F"``."""
    parts = _split_unit_query(query)
    if parts is None:
        raise CalculatorError('Could not parse conversion query; try "10 km to miles" or "72 °F in °C"', 'dimension_error')
    num_text, from_unit, to_unit = parts
    m = re.match(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$', num_text)
    if not m:
        raise CalculatorError('Could not find a numeric value before the unit', 'dimension_error')
    u_from = parse_unit(from_unit)
    u_to = parse_unit(to_unit)
    if u_from.dims != u_to.dims:
        raise CalculatorError(
            f'Incompatible dimensions: {from_unit} is {dimension_label(u_from.dims)}, '
            f'while {to_unit} is {dimension_label(u_to.dims)}', 'dimension_error')
    value = Fraction(Decimal(num_text))
    result = convert_unit(value, from_unit, to_unit)
    fmt = format_float(result, DEFAULT_PRECISION)
    formatted = f'{fmt} {to_unit}'
    steps = [
        {'rule': 'Identify dimensions',
         'detail': f'{from_unit} and {to_unit} both measure {dimension_label(u_from.dims)}.',
         'latex': dimension_label(u_from.dims)},
        {'rule': 'Convert units',
         'detail': ('Convert via kelvin using affine temperature scales.'
                    if (u_from.kind == 'temp' or u_to.kind == 'temp')
                    else f'Multiply by {u_from.factor:g} to SI base units, then divide by {u_to.factor:g}.'),
         'latex': formatted},
        {'rule': 'Result', 'detail': f'{num_text} {from_unit} = {formatted}', 'latex': formatted},
    ]
    return {
        'ok': True, 'query': query,
        'input_value': _safe_float(value) if value.denominator != 1 else int(value),
        'from_unit': from_unit, 'to_unit': to_unit,
        'result': result, 'value': result,
        'formatted': formatted, 'expression': formatted,
        'dimensions': u_from.dims, 'dimension_label': dimension_label(u_from.dims),
        'factor_from': u_from.factor, 'factor_to': u_to.factor,
        'steps': steps,
    }


# ---------------------------------------------------------------------------
# Result formatting and public API
# ---------------------------------------------------------------------------

def _normalize_exact_result(v: Any) -> Any:
    if isinstance(v, int):
        return Fraction(v)
    if isinstance(v, Gaussian):
        if v.im == 0:
            return v.re
        return v
    if isinstance(v, SymExpr):
        r = v.rational_value()
        if r is not None:
            return r
        re_v, im_v = complex_parts(v)
        if _is_zero(im_v) and isinstance(re_v, Fraction):
            return re_v
        if isinstance(re_v, Fraction) and isinstance(im_v, Fraction) and not _is_zero(im_v):
            return Gaussian(re_v, im_v)
    return v


def _normal_opts(opts: FormatOptions) -> FormatOptions:
    return FormatOptions(precision=opts.precision, number_format='normal', rounding=opts.rounding,
                         exact_mode=opts.exact_mode, complex_format=opts.complex_format,
                         angle_mode=opts.angle_mode, base=opts.base, base_prefix=opts.base_prefix)


def _fmt_nonfinite(x: float) -> str:
    if math.isnan(x):
        return 'NaN'
    return '∞' if x > 0 else '-∞'


def _format_complex_result(value: Any, opts: FormatOptions,
                           warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    zc = _to_complex(value)
    if opts.precision > 15 and warnings is not None:
        warnings.append('Decimal approximation is limited to double precision (about 15 significant digits).')
    normal = _normal_opts(opts)
    exact_str = format_complex_value(value, opts, exact=True, latex=False)
    exact_latex = format_complex_value(value, opts, exact=True, latex=True)
    approx_str = format_complex_float(zc, normal, latex=False)
    approx_latex = format_complex_float(zc, normal, latex=True)
    if opts.complex_format == 'polar':
        result = polar_form(value, opts)
        latex = result.replace('∠', r'\angle ').replace('°', r'^{\circ}')
        use_exact = False
    elif opts.exact_mode == 'decimal' or (opts.number_format != 'normal' and opts.exact_mode == 'auto'):
        result = format_complex_float(zc, opts, latex=False)
        latex = format_complex_float(zc, opts, latex=True)
        use_exact = False
    else:
        result = exact_str
        latex = exact_latex
        use_exact = True
    r_val = abs(zc)
    theta = math.atan2(zc.imag, zc.real)
    if opts.angle_mode == 'deg':
        theta_out = theta * 180.0 / math.pi
    elif opts.angle_mode == 'grad':
        theta_out = theta * 200.0 / math.pi
    else:
        theta_out = theta
    return {
        'result': result,
        'exact': exact_str,
        'decimal': approx_str,
        'latex': latex,
        'type': 'complex',
        'value': {'re': _safe_float(zc.real), 'im': _safe_float(zc.imag)},
        'extra': {
            'complex': {'re': _safe_float(zc.real), 'im': _safe_float(zc.imag),
                        'r': _safe_float(r_val), 'theta': _safe_float(theta_out),
                        'polar': polar_form(value, opts)},
            'polar': {'r': _safe_float(r_val), 'theta': _safe_float(theta_out), 'unit': opts.angle_mode},
        },
    }


def _unit_latex(name: str) -> str:
    s = name.replace('°', r'^\circ ')
    s = s.replace('°', r'^\circ ')
    s = s.replace('%', r'\%')
    s = s.replace('*', r' \cdot ')
    return s.strip()


def format_value_result(value: Any, opts: FormatOptions, saw_decimal: bool = False,
                        saw_fraction: bool = False, exact_special: bool = False,
                        warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    """Format a calculator value into display strings, LaTeX and JSON data."""
    value = _normalize_exact_result(value)
    if isinstance(value, UserFunction):
        sig = value.signature()
        return {'result': sig, 'exact': sig, 'decimal': None, 'latex': rf'\operatorname{{{value.name}}}',
                'type': 'function', 'value': None, 'extra': {'name': value.name, 'params': list(value.params)}}
    if isinstance(value, Matrix):
        plain = format_matrix_entry_plain(value, opts)
        latex = format_matrix_latex(value)
        all_exact = all(_is_exact(x) for row in value.rows for x in row)
        return {'result': plain, 'exact': plain if all_exact else None,
                'decimal': plain, 'latex': latex, 'type': 'matrix',
                'value': value_to_json(value),
                'extra': {'shape': [value.nrows, value.ncols]}}
    if isinstance(value, Quantity):
        normal = _normal_opts(opts)
        if isinstance(value.value, Fraction):
            num_plain = fmt_fraction_plain(value.value) if opts.exact_mode in ('fraction', 'exact') else format_fraction_decimal(value.value, opts.precision, opts.number_format, opts.rounding)
            num_normal = format_fraction_decimal(value.value, opts.precision, 'normal', opts.rounding)
            num_latex = fmt_fraction_latex(value.value) if (opts.exact_mode in ('fraction', 'exact')) else _decimal_to_latex(num_plain)
        elif isinstance(value.value, float):
            num_plain = format_float(value.value, opts.precision, opts.number_format, opts.rounding)
            num_normal = format_float(value.value, opts.precision, 'normal', opts.rounding)
            num_latex = _decimal_to_latex(num_plain)
        else:
            num_plain = format_matrix_entry(value.value, opts)
            num_normal = format_matrix_entry(value.value, normal)
            num_latex = num_plain
        unit_name = value.unit.name
        result = f'{num_plain} {unit_name}'
        decimal_str = f'{num_normal} {unit_name}'
        latex = f'{num_latex} \\, \\mathrm{{{_unit_latex(unit_name)}}}'
        return {'result': result, 'exact': result if _is_exact(value.value) else None,
                'decimal': decimal_str, 'latex': latex, 'type': 'quantity',
                'value': _safe_float(value.value),
                'extra': {'unit': unit_name, 'dimensions': dict(value.unit.dims),
                          'base_value': _safe_float(value.base_value()),
                          'dimension_label': dimension_label(value.unit.dims)}}
    if isinstance(value, str):
        escaped = (value.replace('\\', r'\textbackslash{}').replace('_', r'\_')
                   .replace('%', r'\%').replace('{', r'\{').replace('}', r'\}'))
        return {'result': value, 'exact': value, 'decimal': None, 'latex': rf'\text{{{escaped}}}',
                'type': 'string', 'value': value, 'extra': {}}
    if isinstance(value, Fraction) and value.denominator == 1:
        n = value.numerator
        if opts.base != 10:
            base_str = _format_base_integer(n, opts.base, opts.base_prefix)
            return {'result': base_str, 'exact': base_str, 'decimal': str(n), 'latex': str(n),
                    'type': 'integer', 'value': n,
                    'extra': {'base': opts.base}}
        return {'result': str(n), 'exact': str(n), 'decimal': str(n), 'latex': str(n),
                'type': 'integer', 'value': n, 'extra': {}}
    if isinstance(value, Fraction):
        exact_str = fmt_fraction_plain(value)
        decimal_str = format_fraction_decimal(value, opts.precision, 'normal', opts.rounding)
        style = opts.number_format
        if opts.exact_mode in ('fraction', 'exact'):
            result = exact_str
        elif opts.exact_mode == 'decimal':
            result = format_fraction_decimal(value, opts.precision, style, opts.rounding)
        elif style != 'normal':
            result = format_fraction_decimal(value, opts.precision, style, opts.rounding)
        elif saw_fraction or exact_special or not saw_decimal:
            result = exact_str
        else:
            result = decimal_str
        latex = fmt_fraction_latex(value) if result == exact_str else _decimal_to_latex(result)
        return {'result': result, 'exact': exact_str, 'decimal': decimal_str, 'latex': latex,
                'type': 'rational', 'value': _safe_float(value), 'extra': {}}
    if isinstance(value, (Gaussian, SymExpr)) and (isinstance(value, Gaussian) or _sym_has_complex(value)):
        return _format_complex_result(value, opts, warnings)
    if isinstance(value, SymExpr):
        exact_str = format_sym(value)
        approx_z = _to_complex(value)
        approx_f = approx_z.real
        if not math.isfinite(approx_f):
            decimal_str = _fmt_nonfinite(approx_f)
        else:
            decimal_str = format_float(approx_f, opts.precision, 'normal', opts.rounding)
        if opts.precision > 15 and warnings is not None:
            warnings.append('Decimal approximation is limited to double precision (about 15 significant digits).')
        if opts.exact_mode == 'decimal' or (opts.number_format != 'normal' and opts.exact_mode == 'auto'):
            result = _fmt_nonfinite(approx_f) if not math.isfinite(approx_f) else format_float(approx_f, opts.precision, opts.number_format, opts.rounding)
            latex = _decimal_to_latex(result)
        else:
            result = exact_str
            latex = format_sym(value, latex=True)
        return {'result': result, 'exact': exact_str, 'decimal': decimal_str, 'latex': latex,
                'type': 'symbolic', 'value': _safe_float(approx_f), 'extra': {}}
    if isinstance(value, complex):
        if value.imag == 0:
            value = float(value.real)
        else:
            return _format_complex_result(value, opts, warnings)
    if isinstance(value, float):
        if not math.isfinite(value):
            s = _fmt_nonfinite(value)
            return {'result': s, 'exact': None, 'decimal': s, 'latex': _decimal_to_latex(s),
                    'type': 'float', 'value': None, 'extra': {'non_finite': True}}
        decimal_str = format_float(value, opts.precision, 'normal', opts.rounding)
        result = format_float(value, opts.precision, opts.number_format, opts.rounding)
        if opts.exact_mode in ('exact', 'fraction') and warnings is not None:
            warnings.append('Exact form is not available; showing a decimal approximation.')
        if opts.precision > 15 and warnings is not None:
            warnings.append('Decimal approximation is limited to double precision (about 15 significant digits).')
        return {'result': result, 'exact': None, 'decimal': decimal_str,
                'latex': _decimal_to_latex(result), 'type': 'float', 'value': _safe_float(value),
                'extra': {}}
    if isinstance(value, int):
        return format_value_result(Fraction(value), opts, saw_decimal, saw_fraction, exact_special, warnings)
    raise CalculatorError(f'Cannot display value of type {type(value).__name__}', 'evaluation_error')


def _validate_options(options: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    angle = options.get('angle_mode', options.get('angle', options.get('angle_unit')))
    if angle is not None:
        a = str(angle).lower()
        mapping = {'rad': 'rad', 'radian': 'rad', 'radians': 'rad', 'deg': 'deg', 'degree': 'deg',
                   'degrees': 'deg', 'grad': 'grad', 'gradian': 'grad', 'gradians': 'grad', 'gon': 'grad'}
        if a not in mapping:
            raise CalculatorError(f"Invalid angle mode '{angle}'; use rad, deg or grad", 'invalid_arguments')
        out['angle_mode'] = mapping[a]
    precision = options.get('precision')
    if precision is not None:
        try:
            p = int(precision)
        except (TypeError, ValueError):
            raise CalculatorError('precision must be an integer', 'invalid_arguments')
        if p < 1 or p > 100:
            raise CalculatorError('precision must be between 1 and 100', 'invalid_arguments')
        out['precision'] = p
    nf = options.get('number_format', options.get('format'))
    if nf is not None:
        s = str(nf).lower()
        if s not in NUMBER_FORMATS:
            raise CalculatorError(f"Invalid number format '{nf}'; use normal, scientific or engineering", 'invalid_arguments')
        out['number_format'] = s
    rounding = options.get('rounding')
    if rounding is not None:
        r = str(rounding).lower()
        if r not in _ROUNDING_MAP:
            raise CalculatorError(f"Invalid rounding mode '{rounding}'", 'invalid_arguments')
        out['rounding'] = r
    em = options.get('exact_mode', options.get('exact'))
    if em is not None:
        s = str(em).lower()
        if s not in EXACT_MODES:
            raise CalculatorError(f"Invalid exact mode '{em}'; use auto, exact, fraction or decimal", 'invalid_arguments')
        out['exact_mode'] = s
    cm = options.get('complex_mode', options.get('complex'))
    if cm is not None:
        if isinstance(cm, str):
            out['complex_mode'] = cm.lower() not in ('false', '0', 'off', 'no')
        else:
            out['complex_mode'] = bool(cm)
    cf = options.get('complex_format')
    if cf is not None:
        s = str(cf).lower()
        if s not in ('rect', 'polar'):
            raise CalculatorError("complex_format must be 'rect' or 'polar'", 'invalid_arguments')
        out['complex_format'] = s
    base = options.get('base')
    if base is not None:
        try:
            b = int(base)
        except (TypeError, ValueError):
            raise CalculatorError('base must be an integer', 'invalid_base')
        if b < 2 or b > 36:
            raise CalculatorError('Base must be between 2 and 36', 'invalid_base')
        out['base'] = b
    bp = options.get('base_prefix')
    if bp is not None:
        out['base_prefix'] = bool(bp)
    if options.get('variables') is not None:
        out['variables'] = options['variables']
    if options.get('seed') is not None:
        out['seed'] = options['seed']
    if options.get('functions') is not None:
        out['functions'] = options['functions']
    return out


class Calculator:
    """Stateful calculator session with variables, user functions, Ans and history."""

    def __init__(self, angle_mode: str = 'rad', precision: int = DEFAULT_PRECISION,
                 number_format: str = 'normal', rounding: str = 'half_up', exact_mode: str = 'auto',
                 complex_mode: bool = True, complex_format: str = 'rect', base: int = 10,
                 base_prefix: bool = False, variables: Optional[Dict[str, Any]] = None,
                 seed: Optional[int] = None, functions: Optional[Dict[str, str]] = None):
        checked = _validate_options({
            'angle_mode': angle_mode, 'precision': precision, 'number_format': number_format,
            'rounding': rounding, 'exact_mode': exact_mode, 'complex_mode': complex_mode,
            'complex_format': complex_format, 'base': base, 'base_prefix': base_prefix,
        })
        self.angle_mode = checked.get('angle_mode', 'rad')
        self.precision = checked.get('precision', DEFAULT_PRECISION)
        self.number_format = checked.get('number_format', 'normal')
        self.rounding = checked.get('rounding', 'half_up')
        self.exact_mode = checked.get('exact_mode', 'auto')
        self.complex_mode = checked.get('complex_mode', True)
        self.complex_format = checked.get('complex_format', 'rect')
        self.base = checked.get('base', 10)
        self.base_prefix = checked.get('base_prefix', False)
        self.variables: Dict[str, Any] = {}
        if variables:
            for k, v in variables.items():
                self.variables[str(k)] = self._coerce_variable(v)
        self.functions: Dict[str, UserFunction] = {}
        self.ans: Optional[Any] = None
        self.history: List[Dict[str, Any]] = []
        self.random = _random.Random(seed)
        self.memory: Any = Fraction(0)
        if functions:
            for header, body in functions.items():
                self._define_function_text(str(header), str(body))

    @staticmethod
    def _coerce_variable(v: Any) -> Any:
        if isinstance(v, (int, float, complex, Fraction, Gaussian, SymExpr, Matrix, Quantity, str)):
            return Fraction(v) if isinstance(v, int) else v
        if isinstance(v, str):
            node, _ = parse_expression(v)
            calc = Calculator()
            return Evaluator(calc._context()).eval(node)
        raise CalculatorError(f'Unsupported variable value {v!r}', 'invalid_arguments')

    def _define_function_text(self, header: str, body: str) -> None:
        text = f'{header} = {body}'
        node, _ = parse_expression(text)
        ev = Evaluator(self._context())
        ev.eval(node)

    def _context(self) -> EvalContext:
        return EvalContext(
            angle_mode=self.angle_mode, precision=self.precision, number_format=self.number_format,
            rounding=self.rounding, exact_mode=self.exact_mode, complex_mode=self.complex_mode,
            complex_format=self.complex_format, base=self.base, base_prefix=self.base_prefix,
            variables=self.variables, functions=self.functions, ans=self.ans, random=self.random,
            session=self,
        )

    def _format_options(self) -> FormatOptions:
        return FormatOptions(precision=self.precision, number_format=self.number_format,
                             rounding=self.rounding, exact_mode=self.exact_mode,
                             complex_format=self.complex_format, angle_mode=self.angle_mode,
                             base=self.base, base_prefix=self.base_prefix)

    def evaluate_value(self, text: str) -> Any:
        if not isinstance(text, str):
            text = str(text)
        stripped = text.strip()
        if not stripped:
            raise CalculatorError('Empty expression', 'invalid_arguments', 0, 1)
        if len(text) > MAX_INPUT_CHARS:
            raise CalculatorError(f'Input too long ({len(text)} > {MAX_INPUT_CHARS} characters)', 'input_too_long', 0, 1)
        if _looks_like_conversion_query(stripped):
            q = convert_query(stripped)
            value = Quantity(Fraction(Decimal(str(q['result']))), parse_unit(q['to_unit']))
            self.ans = value
            return value
        base_query = self._try_base_query(stripped)
        if base_query is not None:
            return base_query[1]
        node, parser = parse_expression(text)
        ctx = self._context()
        ctx.saw_decimal = parser.saw_decimal
        ctx.saw_fraction = parser.saw_fraction
        ev = Evaluator(ctx)
        value = ev.eval(node)
        self.ans = value if not isinstance(value, UserFunction) else self.ans
        self._last_context = ctx
        return value

    def _query_envelope(self, text: str, q: Dict[str, Any], elapsed: float) -> Dict[str, Any]:
        result = q['formatted']
        res = {
            'ok': True, 'input': text,
            'result': result, 'display': result,
            'exact': None, 'decimal': result,
            'latex': f"{format_float(q['result'], self.precision, 'normal', self.rounding)} \\, \\mathrm{{{_unit_latex(q['to_unit'])}}}",
            'result_latex': f"{format_float(q['result'], self.precision, 'normal', self.rounding)} \\, \\mathrm{{{_unit_latex(q['to_unit'])}}}",
            'summary': f'{text} = {result}',
            'type': 'quantity',
            'value': q['result'],
            'is_exact': False,
            'unit': q['to_unit'],
            'converted_value': q['result'],
            'from_unit': q['from_unit'],
            'to_unit': q['to_unit'],
            'dimensions': q['dimensions'],
            'dimension_label': q['dimension_label'],
            'steps': q['steps'],
            'warnings': [],
            'elapsed_ms': round(elapsed * 1000, 3),
        }
        return res

    def _try_base_query(self, text: str) -> Optional[Tuple[int, Any]]:
        m = re.match(r'^(.+?)\s+(?:to|in|as|->|→)\s+(decimal|dec|hex|hexadecimal|binary|bin|octal|oct|base\s+\d+)\s*$',
                     text, flags=re.I)
        if not m:
            return None
        expr_text = m.group(1).strip()
        target = m.group(2).strip().lower()
        if target in ('decimal', 'dec'):
            base = 10
        elif target in ('hex', 'hexadecimal'):
            base = 16
        elif target in ('binary', 'bin'):
            base = 2
        elif target in ('octal', 'oct'):
            base = 8
        else:
            base = int(target.split()[1])
            if base < 2 or base > 36:
                raise CalculatorError('Base must be between 2 and 36', 'invalid_base')
        value = self.evaluate_value(expr_text)
        if isinstance(value, Quantity):
            value = value.base_value()
        if isinstance(value, float):
            if not value.is_integer():
                raise CalculatorError('Base conversion requires an integer', 'invalid_arguments')
            value = Fraction(int(value))
        n = _require_int(value, 'base conversion')
        if base == 10:
            return base, Fraction(n)
        return base, ('0x' if base == 16 else '0b' if base == 2 else '0o' if base == 8 else f'{base}#') + _format_base_integer(n, base, False).lstrip('-') if n >= 0 else '-' + ('0x' if base == 16 else '0b' if base == 2 else '0o' if base == 8 else f'{base}#') + _format_base_integer(-n, base, False)

    def calculate(self, text: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        original = text if isinstance(text, str) else str(text)
        try:
            if not isinstance(text, str):
                text = str(text)
            stripped = text.strip()
            if not stripped:
                raise CalculatorError('Empty expression', 'invalid_arguments', 0, 1)
            if len(text) > MAX_INPUT_CHARS:
                raise CalculatorError(f'Input too long ({len(text)} > {MAX_INPUT_CHARS} characters)', 'input_too_long', 0, 1)
            base_q = self._try_base_query(stripped)
            if base_q is not None:
                base, val = base_q
                if base == 10:
                    res = {
                        'ok': True, 'input': original, 'result': str(val.numerator), 'display': str(val.numerator),
                        'exact': str(val.numerator), 'decimal': str(val.numerator), 'latex': str(val.numerator),
                        'type': 'integer', 'value': val.numerator, 'is_exact': True, 'base': 10,
                        'result_latex': str(val.numerator),
                        'summary': f'{original} = {val.numerator}',
                        'steps': [{'rule': 'Base conversion', 'detail': f'{expr_text_for_query(stripped)} = {val.numerator} in base 10', 'latex': str(val.numerator)}],
                        'warnings': [], 'elapsed_ms': round((time.perf_counter() - t0) * 1000, 3),
                    }
                else:
                    res = {
                        'ok': True, 'input': original, 'result': val, 'display': val,
                        'exact': val, 'decimal': val, 'latex': rf'\text{{{val}}}',
                        'type': 'string', 'value': val, 'is_exact': True, 'base': base,
                        'result_latex': rf'\text{{{val}}}',
                        'summary': f'{original} = {val}',
                        'steps': [{'rule': 'Base conversion', 'detail': f'{expr_text_for_query(stripped)} = {val} in base {base}', 'latex': rf'\text{{{val}}}'}],
                        'warnings': [], 'elapsed_ms': round((time.perf_counter() - t0) * 1000, 3),
                    }
                self.ans = Fraction(val.numerator) if base == 10 else val
                self.history.append(res)
                return res
            if _looks_like_conversion_query(stripped):
                q = convert_query(stripped)
                res = self._query_envelope(original, q, time.perf_counter() - t0)
                qty = Quantity(Fraction(Decimal(str(q['result']))) if isinstance(q['result'], (int, float)) else q['result'],
                               parse_unit(q['to_unit']))
                self.ans = qty
                self.history.append(res)
                return res
            node, parser = parse_expression(text)
            ctx = self._context()
            ctx.saw_decimal = parser.saw_decimal
            ctx.saw_fraction = parser.saw_fraction
            ev = Evaluator(ctx)
            value = ev.eval(node)
            opts = self._format_options()
            formatted = format_value_result(value, opts, ctx.saw_decimal, ctx.saw_fraction,
                                            ctx.exact_special, ctx.warnings)
            res: Dict[str, Any] = {
                'ok': True,
                'input': original,
                'result': formatted['result'],
                'display': formatted['result'],
                'exact': formatted['exact'],
                'decimal': formatted['decimal'],
                'latex': formatted['latex'],
                'type': formatted['type'],
                'value': formatted['value'],
                'is_exact': formatted['exact'] is not None,
                'result_latex': formatted['latex'],
                'summary': f'{original} = {formatted["result"]}',
                'steps': ctx.steps,
                'warnings': ctx.warnings,
            }
            for k, v in formatted.get('extra', {}).items():
                res[k] = v
            if ctx.assigned:
                res['assigned'] = ctx.assigned
            res['elapsed_ms'] = round((time.perf_counter() - t0) * 1000, 3)
            if not isinstance(value, UserFunction):
                self.ans = value
            self.history.append(res)
            return res
        except CalculatorError as exc:
            return _error_envelope(original, exc, round((time.perf_counter() - t0) * 1000, 3))
        except RecursionError:
            return _error_envelope(original, CalculatorError('Expression is nested too deeply', 'recursion_error'), round((time.perf_counter() - t0) * 1000, 3))
        except Exception as exc:  # pragma: no cover - defensive guard
            return _error_envelope(original, CalculatorError(f'{type(exc).__name__}: {exc}', 'internal_error'), round((time.perf_counter() - t0) * 1000, 3))

    # Memory helpers matching pocket-calculator behaviour
    def memory_add(self, value: Any) -> Any:
        v = value if not isinstance(value, str) else self.evaluate_value(value)
        self.memory = add_values(self.memory, v)
        return self.memory

    def memory_sub(self, value: Any) -> Any:
        v = value if not isinstance(value, str) else self.evaluate_value(value)
        self.memory = sub_values(self.memory, v)
        return self.memory

    def memory_recall(self) -> Any:
        return self.memory

    def memory_clear(self) -> None:
        self.memory = Fraction(0)

    def clear(self) -> None:
        self.variables.clear()
        self.functions.clear()
        self.ans = None
        self.history.clear()
        self.memory = Fraction(0)

    def serialize_state(self) -> Dict[str, Any]:
        """Serialise config, variables and history into JSON-friendly data."""
        def enc(v: Any) -> Any:
            if isinstance(v, Fraction):
                return {'__rational__': [v.numerator, v.denominator]}
            if isinstance(v, Gaussian):
                return {'__gaussian__': [enc(v.re), enc(v.im)]}
            if isinstance(v, SymExpr):
                return {'__symbolic__': format_sym(v)}
            if isinstance(v, complex):
                return {'__complex__': [v.real, v.imag]}
            if isinstance(v, Matrix):
                return {'__matrix__': [[enc(x) for x in row] for row in v.rows]}
            if isinstance(v, Quantity):
                return {'__quantity__': [enc(v.value), v.unit.name]}
            return v
        return {
            'version': 1,
            'config': {'angle_mode': self.angle_mode, 'precision': self.precision,
                       'number_format': self.number_format, 'rounding': self.rounding,
                       'exact_mode': self.exact_mode, 'complex_mode': self.complex_mode,
                       'complex_format': self.complex_format, 'base': self.base,
                       'base_prefix': self.base_prefix},
            'variables': {k: enc(v) for k, v in self.variables.items()},
            'functions': {k: {'params': list(f.params), 'source': format_ast_source(f.body)} for k, f in self.functions.items()},
            'ans': enc(self.ans) if self.ans is not None else None,
            'memory': enc(self.memory),
            'history': list(self.history),
        }

    @classmethod
    def from_state(cls, state: Dict[str, Any]) -> 'Calculator':
        """Restore a session from :meth:`serialize_state` output."""
        cfg = state.get('config', {})
        calc = cls(**{k: cfg[k] for k in ('angle_mode', 'precision', 'number_format', 'rounding',
                                          'exact_mode', 'complex_mode', 'complex_format', 'base',
                                          'base_prefix') if k in cfg})
        def dec(v: Any) -> Any:
            if isinstance(v, dict):
                if '__rational__' in v:
                    n, d = v['__rational__']
                    return Fraction(n, d)
                if '__gaussian__' in v:
                    return Gaussian(dec(v['__gaussian__'][0]), dec(v['__gaussian__'][1]))
                if '__complex__' in v:
                    re, im = v['__complex__']
                    return complex(re, im)
                if '__matrix__' in v:
                    return Matrix([[dec(x) for x in row] for row in v['__matrix__']])
                if '__quantity__' in v:
                    val, unit = v['__quantity__']
                    return Quantity(dec(val), parse_unit(unit))
                if '__symbolic__' in v:
                    node, _ = parse_expression(str(v['__symbolic__']))
                    return Evaluator(Calculator()._context()).eval(node)
            return v
        calc.variables = {k: dec(v) for k, v in state.get('variables', {}).items()}
        for name, info in state.get('functions', {}).items():
            params = ', '.join(info.get('params', []))
            body = info.get('source', '')
            try:
                calc._define_function_text(f'{name}({params})', body)
            except CalculatorError:
                pass
        calc.ans = dec(state.get('ans')) if state.get('ans') is not None else None
        calc.memory = dec(state.get('memory', 0))
        calc.history = list(state.get('history', []))
        return calc


def format_ast_source(node: Any) -> str:
    """Render a parsed expression AST back to readable calculator text."""
    kind = node[0]
    if kind == 'num':
        return fmt_fraction_plain(node[1])
    if kind == 'str':
        return '"' + node[1].replace('"', '\\"') + '"'
    if kind == 'var':
        return node[1]
    if kind == 'matrix':
        return '[' + '; '.join(', '.join(format_ast_source(x) for x in row) for row in node[1]) + ']'
    if kind == 'abs':
        return f'|{format_ast_source(node[1])}|'
    if kind == 'un':
        return f'{node[1]}({format_ast_source(node[2])})'
    if kind == 'post':
        inner = format_ast_source(node[2])
        return f'({inner}){node[1]}'
    if kind == 'bin':
        op = node[1]
        return f'({format_ast_source(node[2])} {op} {format_ast_source(node[3])})'
    if kind == 'call':
        return f"{node[1]}(" + ', '.join(format_ast_source(a) for a in node[2]) + ')'
    if kind == 'assign_var':
        return f'{node[1]} = {format_ast_source(node[2])}'
    if kind == 'assign_fn':
        return f"{node[1]}(" + ', '.join(node[2]) + ') = ' + format_ast_source(node[3])
    return '?'


def _looks_like_conversion_query(text: str) -> bool:
    return _split_unit_query(text) is not None


def expr_text_for_query(text: str) -> str:
    m = re.match(r'^(.+?)\s+(?:to|in|as|->|→)\s+', text, flags=re.I)
    return m.group(1).strip() if m else text.strip()


def _error_envelope(text: str, exc: CalculatorError, elapsed_ms: float = 0.0) -> Dict[str, Any]:
    res: Dict[str, Any] = {
        'ok': False,
        'input': text,
        'error': exc.to_dict(),
        'error_message': exc.message,
        'elapsed_ms': elapsed_ms,
    }
    if exc.position is not None:
        res['position'] = exc.position
        res['length'] = exc.length
    return res


def calculate(expression: Any, **options: Any) -> Dict[str, Any]:
    """Evaluate a calculator expression and return a JSON-ready result envelope.

    Never raises for bad input: failures come back as ``{'ok': False, ...}``
    with ``error.code``, ``error.message`` and a zero-based ``position``.
    """
    t0 = time.perf_counter()
    text = expression if isinstance(expression, str) else str(expression)
    try:
        if not isinstance(expression, str):
            expression = str(expression)
        checked = _validate_options(options)
        session = options.get('session')
        if session is not None:
            if not isinstance(session, Calculator):
                raise CalculatorError('session must be a Calculator instance', 'invalid_arguments')
            res = session.calculate(text)
            res['elapsed_ms'] = round((time.perf_counter() - t0) * 1000, 3)
            return res
        calc = Calculator(**checked)
        res = calc.calculate(text)
        res['elapsed_ms'] = round((time.perf_counter() - t0) * 1000, 3)
        return res
    except CalculatorError as exc:
        return _error_envelope(text, exc, round((time.perf_counter() - t0) * 1000, 3))
    except Exception as exc:  # pragma: no cover - defensive guard
        return _error_envelope(text, CalculatorError(f'{type(exc).__name__}: {exc}', 'internal_error'),
                               round((time.perf_counter() - t0) * 1000, 3))


def evaluate(expression: Any, **options: Any) -> Any:
    """Evaluate an expression and return the internal value, raising on errors."""
    text = expression if isinstance(expression, str) else str(expression)
    if len(text) > MAX_INPUT_CHARS:
        raise CalculatorError(f'Input too long ({len(text)} > {MAX_INPUT_CHARS} characters)', 'input_too_long', 0, 1)
    checked = _validate_options(options)
    session = options.get('session')
    if isinstance(session, Calculator):
        return session.evaluate_value(text)
    calc = Calculator(**checked)
    return calc.evaluate_value(text)


# ---------------------------------------------------------------------------
# Regression diagnostics (plain Python API)
# ---------------------------------------------------------------------------

def regression_report(kind: str, xs: Sequence[Any], ys: Sequence[Any]) -> Dict[str, Any]:
    """Fit a regression and return coefficients, correlation, residuals and SSE."""
    k = str(kind or 'linear').strip().lower()
    aliases = {'linear': 'linear', 'lin': 'linear', 'linreg': 'linear',
               'quadratic': 'quadratic', 'quad': 'quadratic', 'quadreg': 'quadratic',
               'exponential': 'exponential', 'exp': 'exponential', 'expreg': 'exponential',
               'logarithmic': 'logarithmic', 'log': 'logarithmic', 'logreg': 'logarithmic',
               'power': 'power', 'pow': 'power', 'powreg': 'power'}
    k = aliases.get(k, k)
    if k not in ('linear', 'quadratic', 'exponential', 'logarithmic', 'power'):
        exc = CalculatorError(f'Unknown regression kind: {kind}', 'invalid_arguments')
        return {'ok': False, 'kind': k, 'error': exc.to_dict(), 'error_message': exc.message}
    xlist = list(xs)
    ylist = list(ys)
    if len(xlist) != len(ylist) or len(xlist) < 2:
        raise CalculatorError('Regression needs two lists of equal length (at least 2 points)', 'invalid_arguments')
    xf = [_to_float(x) for x in xlist]
    yf = [_to_float(y) for y in ylist]
    n = len(xf)
    try:
        if k == 'linear':
            m, b = _linreg_coeffs(xlist, ylist, 'linear')
            mf, bf = _to_float(m), _to_float(b)
            pred = [mf * x + bf for x in xf]
            r = _to_float(_corr_core(xlist, ylist))
            return {'ok': True, 'kind': k, 'n': n, 'slope': mf, 'intercept': bf,
                    'coefficients': {'m': mf, 'b': bf}, 'r': r, 'r2': r * r,
                    'residuals': [y - p for y, p in zip(yf, pred)],
                    'sse': sum((y - p) ** 2 for y, p in zip(yf, pred)),
                    'equation': f'y = {format_float(mf)}x + {format_float(bf)}'}
        if k == 'quadratic':
            # Solve normal equations using Fraction arithmetic for stability
            gx = [Fraction(x) for x in xf]
            gy = [Fraction(y) for y in yf]
            s = [sum((x ** j for x in gx), Fraction(0)) for j in range(5)]
            t = [sum((y * (x ** j) for x, y in zip(gx, gy)), Fraction(0)) for j in range(3)]
            A = Matrix([[s[0], s[1], s[2]], [s[1], s[2], s[3]], [s[2], s[3], s[4]]])
            B = Matrix([[t[0]], [t[1]], [t[2]]])
            sol = matrix_solve(A, B)
            a, b, c = float(sol.rows[0][0]), float(sol.rows[1][0]), float(sol.rows[2][0])
            pred = [a * x * x + b * x + c for x in xf]
            sse = sum((y - p) ** 2 for y, p in zip(yf, pred))
            sst = sum((y - sum(yf) / n) ** 2 for y in yf)
            return {'ok': True, 'kind': k, 'n': n, 'coefficients': {'a': a, 'b': b, 'c': c},
                    'residuals': [y - p for y, p in zip(yf, pred)], 'sse': sse,
                    'r2': 1.0 - sse / sst if sst else 1.0,
                    'equation': f'y = {format_float(a)}x^2 + {format_float(b)}x + {format_float(c)}'}
        if k == 'exponential':
            if any(y <= 0 for y in yf):
                raise CalculatorError('Exponential regression requires positive y values', 'domain_error')
            ly = [math.log(y) for y in yf]
            m, b = _linreg_coeffs(xf, ly, 'exponential')
            a = math.exp(b)
            pred = [a * math.exp(m * x) for x in xf]
            sse = sum((y - p) ** 2 for y, p in zip(yf, pred))
            return {'ok': True, 'kind': k, 'n': n, 'coefficients': {'a': a, 'b': m},
                    'residuals': [y - p for y, p in zip(yf, pred)], 'sse': sse,
                    'equation': f'y = {format_float(a)} e^({format_float(m)}x)'}
        if k == 'logarithmic':
            if any(x <= 0 for x in xf):
                raise CalculatorError('Logarithmic regression requires positive x values', 'domain_error')
            lx = [math.log(x) for x in xf]
            m, b = _linreg_coeffs(lx, yf, 'logarithmic')
            pred = [m * math.log(x) + b for x in xf]
            sse = sum((y - p) ** 2 for y, p in zip(yf, pred))
            return {'ok': True, 'kind': k, 'n': n, 'coefficients': {'a': b, 'b': m},
                    'residuals': [y - p for y, p in zip(yf, pred)], 'sse': sse,
                    'equation': f'y = {format_float(b)} + {format_float(m)} ln(x)'}
        # power
        if any(x <= 0 for x in xf) or any(y <= 0 for y in yf):
            raise CalculatorError('Power regression requires positive x and y values', 'domain_error')
        lx = [math.log(x) for x in xf]
        ly = [math.log(y) for y in yf]
        m, b = _linreg_coeffs(lx, ly, 'power')
        a = math.exp(b)
        pred = [a * (x ** m) for x in xf]
        sse = sum((y - p) ** 2 for y, p in zip(yf, pred))
        return {'ok': True, 'kind': k, 'n': n, 'coefficients': {'a': a, 'b': m},
                'residuals': [y - p for y, p in zip(yf, pred)], 'sse': sse,
                'equation': f'y = {format_float(a)} x^{format_float(m)}'}
    except CalculatorError as exc:
        return {'ok': False, 'kind': k, 'error': exc.to_dict(), 'error_message': exc.message}


# ---------------------------------------------------------------------------
# MCP / HTTP tool integration
# ---------------------------------------------------------------------------

TOOL_SPEC: Dict[str, Any] = {
    'name': 'calculate',
    'description': ('Evaluate a scientific calculator expression with exact rational/radical results, '
                    'complex numbers, statistics, probability distributions, matrices, bases and units. '
                    'Returns a JSON-ready result with display text, LaTeX, decimal approximation, type and steps.'),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'expression': {'type': 'string', 'description': 'Expression in plain, Unicode or LaTeX-like notation.'},
            'angle_mode': {'type': 'string', 'enum': ['rad', 'deg', 'grad'], 'default': 'rad'},
            'precision': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 12},
            'number_format': {'type': 'string', 'enum': ['normal', 'scientific', 'engineering'], 'default': 'normal'},
            'rounding': {'type': 'string', 'enum': ['half_up', 'half_even', 'down', 'up', 'ceiling', 'floor'], 'default': 'half_up'},
            'exact_mode': {'type': 'string', 'enum': ['auto', 'exact', 'fraction', 'decimal'], 'default': 'auto'},
            'complex_mode': {'type': 'boolean', 'default': True},
            'complex_format': {'type': 'string', 'enum': ['rect', 'polar'], 'default': 'rect'},
            'base': {'type': 'integer', 'minimum': 2, 'maximum': 36, 'default': 10},
            'base_prefix': {'type': 'boolean', 'default': False},
            'variables': {'type': 'object', 'description': 'Initial variable values.'},
            'seed': {'type': 'integer', 'description': 'Seed for deterministic rand()/randint().'},
        },
        'required': ['expression'],
        'additionalProperties': True,
    },
}


def tool_calculate(arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """MCP/HTTP handler for the ``calculate`` tool."""
    args = arguments if isinstance(arguments, dict) else {}
    text = None
    for key in ('expression', 'equation', 'expr', 'input', 'text', 'query', 'latex'):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            text = val
            break
    if text is None:
        exc = CalculatorError("Missing required 'expression'", 'invalid_arguments')
        res = _error_envelope('', exc)
        res['tool'] = 'calculate'
        return res
    options: Dict[str, Any] = {}
    for key in ('angle_mode', 'angle', 'angle_unit', 'precision', 'number_format', 'format',
                'rounding', 'exact_mode', 'exact', 'complex_mode', 'complex', 'complex_format',
                'base', 'base_prefix', 'variables', 'seed', 'functions'):
        if key in args and args[key] is not None:
            options[key] = args[key]
    res = calculate(text, **options)
    res['tool'] = 'calculate'
    return res


def _self_check() -> List[str]:  # pragma: no cover - diagnostic helper
    """Return a short list of failed smoke tests (empty when healthy)."""
    checks = [('2+3*4', '14'), ('0.1+0.2', '0.3'), ('1/3+1/6', '1/2'), ('10!', '3628800'),
              ('nCr(10,3)', '120'), ('(1+2i)(3-i)', '5+5i')]
    failures = []
    for expr, expected in checks:
        res = calculate(expr, complex_mode=True)
        if not res.get('ok') or res.get('result') != expected:
            failures.append(f'{expr} -> {res.get("result", res.get("error"))} (expected {expected})')
    return failures
