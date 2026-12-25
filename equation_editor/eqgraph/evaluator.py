"""Safe compilation and evaluation of expression ASTs.

The evaluator compiles an AST into a tree of Python closures over a fixed
whitelist of arithmetic operations and ``math`` functions.  There is no
``eval``/``exec``, no attribute access, no subscripting and no way for input
text to reach the interpreter or the filesystem.

Domain errors (``sqrt(-1)``, ``ln(0)``, ``1/0``) yield ``nan``/``inf`` concrete
floats rather than exceptions so that samplers can find domain boundaries and
asymptotes; callers that need strict point evaluation use
:func:`evaluate_point`, which turns non-finite results into ``None``.
"""

from __future__ import annotations

import math
from typing import Callable, Iterable, Sequence

from .errors import EvaluationError, ParseError
from .parser import (
    CONSTANTS,
    FUNCTION_ARITIES,
    Binary,
    Call,
    Node,
    Num,
    Unary,
    Var,
    parse_expression,
)

_NAN = float("nan")
_INF = float("inf")


# --------------------------------------------------------------------------
# Safe primitive operations
# --------------------------------------------------------------------------
def _safe_div(a: float, b: float) -> float:
    if math.isnan(a) or math.isnan(b):
        return _NAN
    if b == 0.0:
        if a == 0.0 or math.isnan(a):
            return _NAN
        return math.copysign(_INF, a) * math.copysign(1.0, b)
    try:
        return a / b
    except (OverflowError, ZeroDivisionError):  # pragma: no cover - floats rarely raise
        return _NAN


def _safe_mod(a: float, b: float) -> float:
    if b == 0.0 or math.isnan(a) or math.isnan(b) or math.isinf(a):
        return _NAN
    try:
        return a % b
    except (ValueError, OverflowError, ZeroDivisionError):  # pragma: no cover
        return _NAN


def _safe_pow(a: float, b: float) -> float:
    if math.isnan(a) or math.isnan(b):
        return _NAN
    if b == 0.0:
        return 1.0  # includes 0**0 == 1 by convention
    if a == 0.0:
        if b > 0:
            return 0.0
        return _INF
    if a > 0.0:
        try:
            return math.pow(a, b)
        except OverflowError:
            return _INF
        except ValueError:  # pragma: no cover
            return _NAN
    # Negative base: real-valued only for integer exponents.
    if math.isinf(a):
        # (-inf)^b: integer b -> handled below; non-integer -> nan.
        if b == int(b) if not math.isinf(b) else False:
            pass
        else:
            return _NAN
    if not math.isfinite(b):
        # (-1)^inf etc.
        return _NAN if a != -1.0 else 1.0
    if b != int(b):
        return _NAN
    ib = int(b)
    try:
        mag = math.pow(abs(a), b)
    except OverflowError:
        mag = _INF
    return -mag if (ib % 2 != 0) else mag


def _safe_sqrt(x: float) -> float:
    return math.sqrt(x) if x >= 0.0 else _NAN


def _safe_cbrt(x: float) -> float:
    if math.isnan(x):
        return _NAN
    if math.isinf(x):
        return x
    return math.copysign(abs(x) ** (1.0 / 3.0), x)


def _safe_ln(x: float) -> float:
    if x > 0.0:
        try:
            return math.log(x)
        except (ValueError, OverflowError):  # pragma: no cover
            return _NAN
    if x == 0.0:
        return -_INF
    return _NAN


def _safe_log(*args: float) -> float:
    if not args:
        return _NAN
    x = args[0]
    if len(args) == 1:
        return _safe_ln(x) / math.log(10.0) if x > 0 else (-_INF if x == 0 else _NAN)
    base = args[1]
    if base <= 0 or base == 1:
        return _NAN
    num = _safe_ln(x)
    den = _safe_ln(base)
    return _safe_div(num, den)


def _safe_log10(x: float) -> float:
    return _safe_log(x)


def _safe_log2(x: float) -> float:
    if x > 0:
        try:
            return math.log2(x)
        except (ValueError, OverflowError):  # pragma: no cover
            return _NAN
    if x == 0:
        return -_INF
    return _NAN


def _safe_sign(x: float) -> float:
    if math.isnan(x):
        return _NAN
    return 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)


def _safe_gamma(x: float) -> float:
    try:
        return math.gamma(x)
    except (ValueError, OverflowError):
        return _NAN


def _safe_factorial(x: float) -> float:
    if math.isnan(x) or math.isinf(x):
        return _NAN
    if x < 0 or x != int(x) or x > 170:
        return _NAN if x <= 170 else _INF
    return float(math.factorial(int(x)))


def _safe_exp(x: float) -> float:
    try:
        return math.exp(x)
    except OverflowError:
        return _INF
    except ValueError:
        return _NAN


def _guard(fn: Callable[..., float]) -> Callable[..., float]:
    def wrapped(*args: float) -> float:
        try:
            return float(fn(*args))
        except (ValueError, OverflowError, ZeroDivisionError):
            return _NAN
    return wrapped


def _safe_min(*args: float) -> float:
    if any(math.isnan(a) for a in args):
        return _NAN
    return float(min(args))


def _safe_max(*args: float) -> float:
    if any(math.isnan(a) for a in args):
        return _NAN
    return float(max(args))


_IMPL: dict[str, Callable[..., float]] = {
    "sin": _guard(math.sin),
    "cos": _guard(math.cos),
    "tan": _guard(math.tan),
    "asin": _guard(math.asin),
    "acos": _guard(math.acos),
    "atan": _guard(math.atan),
    "arcsin": _guard(math.asin),
    "arccos": _guard(math.acos),
    "arctan": _guard(math.atan),
    "atan2": _guard(math.atan2),
    "sinh": _guard(math.sinh),
    "cosh": _guard(math.cosh),
    "tanh": _guard(math.tanh),
    "asinh": _guard(math.asinh),
    "acosh": _guard(math.acosh),
    "atanh": _guard(math.atanh),
    "sec": _guard(lambda x: 1.0 / math.cos(x)),
    "csc": _guard(lambda x: 1.0 / math.sin(x)),
    "cot": _guard(lambda x: 1.0 / math.tan(x)),
    "exp": _safe_exp,
    "ln": _safe_ln,
    "log": _safe_log,
    "log10": _safe_log10,
    "log2": _safe_log2,
    "sqrt": _safe_sqrt,
    "cbrt": _safe_cbrt,
    "abs": _guard(abs),
    "sign": _safe_sign,
    "sgn": _safe_sign,
    "floor": _guard(math.floor),
    "ceil": _guard(math.ceil),
    "round": _guard(round),
    "trunc": _guard(math.trunc),
    "min": _safe_min,
    "max": _safe_max,
    "hypot": _guard(math.hypot),
    "gamma": _safe_gamma,
    "erf": _guard(math.erf),
    "erfc": _guard(math.erfc),
    "pow": _safe_pow,
    "mod": _safe_mod,
}

# Sanity: every parser-exposed function must have an implementation.
assert set(_IMPL) == set(FUNCTION_ARITIES), (
    set(_IMPL) ^ set(FUNCTION_ARITIES)
)


# --------------------------------------------------------------------------
# Compilation
# --------------------------------------------------------------------------
def compile_ast(node: Node, variables: Sequence[str]) -> Callable[..., float]:
    """Compile *node* into a callable taking positional float arguments.

    The order of positional arguments is the order of *variables*.
    """
    if not isinstance(variables, (list, tuple)):
        variables = tuple(variables)
    index = {name: i for i, name in enumerate(variables)}
    if len(index) != len(variables):
        raise EvaluationError("duplicate variable names")
    for name in variables:
        if name in CONSTANTS or name in _IMPL:
            raise EvaluationError(f"variable name {name!r} shadows a built-in")

    args_name = "a"

    def build(cur: Node) -> Callable[[tuple[float, ...]], float]:
        if isinstance(cur, Num):
            value = float(cur.value)
            return lambda a: value
        if isinstance(cur, Var):
            if cur.name in CONSTANTS:
                value = CONSTANTS[cur.name]
                return lambda a: value
            if cur.name not in index:
                raise EvaluationError(
                    f"unknown variable '{cur.name}' (expected one of {', '.join(variables) or 'none'})"
                )
            pos = index[cur.name]
            return lambda a: a[pos]
        if isinstance(cur, Unary):
            inner = build(cur.operand)
            if cur.op == "+":
                return inner
            if cur.op == "-":
                return lambda a: -inner(a)
            if cur.op == "!":
                return lambda a: _safe_factorial(inner(a))
            raise EvaluationError(f"unsupported unary operator {cur.op!r}")  # pragma: no cover
        if isinstance(cur, Binary):
            left = build(cur.left)
            right = build(cur.right)
            op = cur.op
            if op == "+":
                return lambda a: left(a) + right(a)
            if op == "-":
                return lambda a: left(a) - right(a)
            if op == "*":
                return lambda a: left(a) * right(a)
            if op == "/":
                return lambda a: _safe_div(left(a), right(a))
            if op == "%":
                return lambda a: _safe_mod(left(a), right(a))
            if op == "^":
                return lambda a: _safe_pow(left(a), right(a))
            raise EvaluationError(f"unsupported operator {op!r}")  # pragma: no cover
        if isinstance(cur, Call):
            impl = _IMPL.get(cur.name)
            if impl is None:
                raise EvaluationError(f"unknown function '{cur.name}'")
            compiled = [build(arg) for arg in cur.args]
            n = len(compiled)
            if n == 1:
                f0 = compiled[0]
                return lambda a: impl(f0(a))
            if n == 2:
                f0, f1 = compiled
                return lambda a: impl(f0(a), f1(a))
            return lambda a: impl(*(f(a) for f in compiled))
        raise TypeError(f"not an AST node: {cur!r}")  # pragma: no cover

    fn = build(node)
    return lambda *values: fn(values)


def evaluate_ast(node: Node, variables: Sequence[str], values: Sequence[float]) -> float:
    """Evaluate *node* at one point."""
    if len(values) != len(variables):
        raise EvaluationError(
            f"expected {len(variables)} value(s), got {len(values)}"
        )
    fn = compile_ast(node, variables)
    return fn(*values)


def compile_expression(
    text: str,
    variables: Iterable[str] = ("x",),
    *,
    allow_extra_variables: bool = False,
) -> tuple[Node, Callable[..., float], str]:
    """Parse, normalize, validate and compile an expression string.

    Returns ``(ast, fn, normalized_text)``.
    """
    variables = tuple(variables)
    ast = parse_expression(text, None if allow_extra_variables else variables)
    fn = compile_ast(ast, variables)
    from .parser import normalize_text

    return ast, fn, normalize_text(text)


def evaluate_expression(
    text: str, variables: Iterable[str], values: Iterable[float]
) -> float:
    """Convenience: parse + evaluate at a single point."""
    variables = tuple(variables)
    values = tuple(float(v) for v in values)
    ast = parse_expression(text, variables)
    return evaluate_ast(ast, variables, values)


def evaluate_point(fn: Callable[..., float], *values: float) -> float | None:
    """Return a finite float or ``None`` for non-finite/out-of-domain values."""
    try:
        value = float(fn(*values))
    except (ValueError, OverflowError, ZeroDivisionError):
        return None
    if math.isfinite(value):
        return value
    return None


def safe_factorial_value(x: float) -> float:
    """Public helper used by the ``!`` postfix operator and tests."""
    return _safe_factorial(x)
