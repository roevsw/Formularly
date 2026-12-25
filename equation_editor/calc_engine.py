"""Formularly calculator engine — exact and numeric computation core.

Pure standard-library implementation of the calculator evaluation contract used
by the browser engine (``app/js/core/calc-engine.js``).  It parses plain-text or
LaTeX mathematics, evaluates with exact rational and Gaussian-rational
arithmetic where possible and falls back to symbolic expressions.  Every
evaluation returns a JSON-ready report:

    {"ok": True, "kind": ..., "exact": ..., "decimal": ..., "latex": ..., "steps": [...]}
    {"ok": False, "error": {"code": ..., "message": ...}}

Public API:
    evaluate(input, **options) -> dict
    parse_input(input, options) -> expression dict
    format_value(value, **options) -> dict
    expression_to_latex(expr) -> str
    expression_to_text(expr) -> str
    CONSTANTS, FUNCTION_NAMES, ERROR_CODES
"""

from __future__ import annotations

import cmath
import json
import math
import re
from decimal import Decimal, localcontext, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN, ROUND_FLOOR, ROUND_CEILING
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

VERSION = "0.4.1.0"

ERROR_CODES = {
    "SYNTAX": "syntax_error",
    "UNEXPECTED_TOKEN": "unexpected_token",
    "UNBALANCED": "unbalanced_parenthesis",
    "UNDEFINED_SYMBOL": "undefined_symbol",
    "UNKNOWN_FUNCTION": "unknown_function",
    "WRONG_ARITY": "wrong_arity",
    "DIVISION_BY_ZERO": "division_by_zero",
    "DOMAIN": "domain_error",
    "COMPLEX_DISABLED": "complex_not_enabled",
    "DIMENSION": "dimension_mismatch",
    "SINGULAR_MATRIX": "singular_matrix",
    "NOT_SUPPORTED": "not_supported",
    "NO_SOLUTION": "no_solution",
    "INFINITE_SOLUTIONS": "infinite_solutions",
    "NO_CLOSED_FORM": "no_closed_form",
    "NOT_A_NUMBER": "not_a_number",
    "FREE_VARIABLE": "free_variable",
    "INVALID_ARGUMENT": "invalid_argument",
    "LIMIT_DOES_NOT_EXIST": "limit_does_not_exist",
}


class CalcError(Exception):
    def __init__(self, code: str, message: str, position: Optional[int] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.position = position


# ---------------------------------------------------------------------------
# Constants (CODATA 2018 / SI definitions and mathematical constants)
# ---------------------------------------------------------------------------
CONSTANTS: Dict[str, Dict[str, Any]] = {
    "pi": {"value": math.pi, "text": "pi", "latex": "\\pi", "unit": "", "description": "Ratio of a circle circumference to its diameter"},
    "e": {"value": math.e, "text": "e", "latex": "e", "unit": "", "description": "Euler's number"},
    "tau": {"value": 2 * math.pi, "text": "tau", "latex": "\\tau", "unit": "", "description": "2 pi"},
    "phi": {"value": (1 + math.sqrt(5)) / 2, "text": "phi", "latex": "\\varphi", "unit": "", "description": "Golden ratio"},
    "i": {"imaginary": True, "text": "i", "latex": "i", "unit": "", "description": "Imaginary unit"},
    "c_light": {"value": 299792458, "text": "c_light", "latex": "c", "unit": "m/s", "description": "Speed of light in vacuum (exact)"},
    "h_planck": {"value": 6.62607015e-34, "text": "h_planck", "latex": "h", "unit": "J s", "description": "Planck constant (exact)"},
    "hbar": {"value": 1.054571817e-34, "text": "hbar", "latex": "\\hbar", "unit": "J s", "description": "Reduced Planck constant"},
    "G_grav": {"value": 6.67430e-11, "text": "G_grav", "latex": "G", "unit": "m^3/(kg s^2)", "description": "Newtonian constant of gravitation"},
    "g0": {"value": 9.80665, "text": "g0", "latex": "g", "unit": "m/s^2", "description": "Standard acceleration of gravity (exact)"},
    "N_A": {"value": 6.02214076e23, "text": "N_A", "latex": "N_A", "unit": "1/mol", "description": "Avogadro constant (exact)"},
    "k_B": {"value": 1.380649e-23, "text": "k_B", "latex": "k_B", "unit": "J/K", "description": "Boltzmann constant (exact)"},
    "R_gas": {"value": 8.31446261815324, "text": "R_gas", "latex": "R", "unit": "J/(mol K)", "description": "Molar gas constant (exact)"},
    "q_e": {"value": 1.602176634e-19, "text": "q_e", "latex": "e", "unit": "C", "description": "Elementary charge (exact)"},
    "m_e": {"value": 9.1093837015e-31, "text": "m_e", "latex": "m_e", "unit": "kg", "description": "Electron mass"},
    "m_p": {"value": 1.67262192369e-27, "text": "m_p", "latex": "m_p", "unit": "kg", "description": "Proton mass"},
    "m_n": {"value": 1.67492749804e-27, "text": "m_n", "latex": "m_n", "unit": "kg", "description": "Neutron mass"},
    "eps_0": {"value": 8.8541878128e-12, "text": "eps_0", "latex": "\\varepsilon_0", "unit": "F/m", "description": "Vacuum electric permittivity"},
    "mu_0": {"value": 1.25663706212e-6, "text": "mu_0", "latex": "\\mu_0", "unit": "N/A^2", "description": "Vacuum magnetic permeability"},
    "F_faraday": {"value": 96485.3321233100184, "text": "F_faraday", "latex": "F", "unit": "C/mol", "description": "Faraday constant"},
    "sigma_SB": {"value": 5.670374419e-8, "text": "sigma_SB", "latex": "\\sigma", "unit": "W/(m^2 K^4)", "description": "Stefan-Boltzmann constant"},
    "atm": {"value": 101325, "text": "atm", "latex": "\\mathrm{atm}", "unit": "Pa", "description": "Standard atmosphere (exact)"},
}

CONSTANT_ALIASES = {
    "PI": "pi", "Pi": "pi", "\u03c0": "pi",
    "\u03c4": "tau", "\u03c6": "phi", "\u03d5": "phi",
    "golden": "phi", "golden_ratio": "phi",
    "NA": "N_A", "kB": "k_B", "k_B": "k_B", "hbar": "hbar", "qe": "q_e", "q_e": "q_e",
    "me": "m_e", "mp": "m_p", "mn": "m_n", "eps0": "eps_0", "eps_0": "eps_0",
    "mu0": "mu_0", "mu_0": "mu_0", "F": "F_faraday", "F_faraday": "F_faraday",
    "sigma": "sigma_SB", "sigma_SB": "sigma_SB", "c_light": "c_light",
    "speed_of_light": "c_light", "h_planck": "h_planck", "planck": "h_planck",
    "G_grav": "G_grav", "g0": "g0", "g_gravity": "g0", "R_gas": "R_gas",
    "gas_constant": "R_gas", "avogadro": "N_A", "boltzmann": "k_B",
    "electron_mass": "m_e", "proton_mass": "m_p", "neutron_mass": "m_n",
    "elementary_charge": "q_e", "faraday": "F_faraday", "atm": "atm",
    "standard_atmosphere": "atm",
}


def is_constant_name(name: str) -> bool:
    if name in CONSTANTS:
        return True
    return name in CONSTANT_ALIASES and CONSTANT_ALIASES[name] is not None


def canonical_constant(name: str) -> Optional[str]:
    if name in CONSTANTS:
        return name
    return CONSTANT_ALIASES.get(name)


# ---------------------------------------------------------------------------
# Scalar values
#   ("q", Fraction)            exact rational
#   ("g", Fraction, Fraction)  exact Gaussian rational (re, im)
#   ("f", float)               real float
#   ("c", complex)             complex float
#   ("s", expr)                symbolic expression (dict)
#   ("m", rows)                matrix (list of lists of values)
#   ("v", items)               vector / list
#   ("t", str)                 text (number bases)
#   ("b", bool)                boolean
# ---------------------------------------------------------------------------
def Q(n: Any = 0, d: Any = 1):
    if isinstance(n, Fraction) and d == 1:
        return ("q", n)
    return ("q", Fraction(n, d))


def Qint(n: int):
    return ("q", Fraction(int(n), 1))


def Qzero():
    return ("q", Fraction(0, 1))


def Qone():
    return ("q", Fraction(1, 1))


def G(re: Fraction, im: Fraction):
    if im == 0:
        return ("q", Fraction(re))
    return ("g", Fraction(re), Fraction(im))


def as_gauss(a):
    if a[0] == "g":
        return a[1], a[2]
    if a[0] == "q":
        return a[1], Fraction(0)
    return None


def F(v: float):
    if math.isnan(v):
        raise CalcError(ERROR_CODES["DOMAIN"], "Result is not a number")
    return ("f", float(v))


def C(z: complex):
    re, im = z.real, z.imag
    if not (math.isfinite(re) and math.isfinite(im)):
        raise CalcError(ERROR_CODES["DOMAIN"], "Result is not finite")
    if im == 0:
        return ("f", float(re))
    return ("c", complex(re, im))


def S(expr):
    return ("s", expr)


def is_symbolic(v):
    return v[0] == "s"


def is_scalar(v):
    return v[0] in ("q", "g", "f", "c", "s")


def is_zero_val(v):
    if v[0] == "q":
        return v[1] == 0
    if v[0] == "f":
        return v[1] == 0
    if v[0] == "g":
        return v[1] == 0 and v[2] == 0
    if v[0] == "c":
        return v[1] == 0
    if v[0] == "s":
        e = v[1]
        return e.get("op") == "q" and e.get("n") == 0
    return False


def is_one_val(v):
    if v[0] == "q":
        return v[1] == 1
    if v[0] == "f":
        return v[1] == 1
    if v[0] == "g":
        return v[1] == 1 and v[2] == 0
    if v[0] == "s":
        e = v[1]
        return e.get("op") == "q" and e.get("n") == e.get("d") == 1
    return False


def rat_to_number(q: Fraction) -> float:
    try:
        return float(q)
    except OverflowError:
        return math.inf if q > 0 else -math.inf


def to_complex_float(v):
    k = v[0]
    if k == "q":
        return complex(rat_to_number(v[1]), 0.0)
    if k == "f":
        return complex(v[1], 0.0)
    if k == "g":
        return complex(rat_to_number(v[1]), rat_to_number(v[2]))
    if k == "c":
        return v[1]
    if k == "s":
        z = eval_float_expr(v[1], None, None)
        if z is None:
            raise CalcError(ERROR_CODES["FREE_VARIABLE"], "Expression contains a free variable")
        return z
    if k == "b":
        return complex(1.0 if v[1] else 0.0, 0.0)
    if k == "t":
        try:
            return complex(float(v[1]), 0.0)
        except ValueError:
            raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Cannot use text %s as a number" % v[1])
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Expected a number")


def scalar_to_float(v) -> float:
    if v[0] == "c":
        if abs(v[1].imag) > 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Expected a real number, got a complex number")
        return v[1].real
    if v[0] == "s":
        z = to_complex_float(v)
        if abs(z.imag) > 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Expected a real number, got a complex number")
        return z.real
    return to_complex_float(v).real


def scalar_to_number(v) -> float:
    return scalar_to_float(v)


# ---------------------------------------------------------------------------
# Exact arithmetic
# ---------------------------------------------------------------------------
def add_v(a, b):
    if a[0] == "s" or b[0] == "s":
        return S(simplify_expr({"op": "add", "args": [num_to_expr(a), num_to_expr(b)]}))
    ka, kb = a[0], b[0]
    if ka in ("c", "g") or kb in ("c", "g"):
        if ka in ("c", "f") or kb in ("c", "f"):
            return C(to_complex_float(a) + to_complex_float(b))
        ga, gb = as_gauss(a), as_gauss(b)
        return G(ga[0] + gb[0], ga[1] + gb[1])
    if ka == "f" or kb == "f":
        return F(scalar_to_float(a) + scalar_to_float(b))
    return ("q", a[1] + b[1])


def sub_v(a, b):
    if a[0] == "s" or b[0] == "s":
        return S(simplify_expr({"op": "add", "args": [num_to_expr(a), {"op": "mul", "args": [{"op": "q", "n": -1, "d": 1}, num_to_expr(b)]}]}))
    return add_v(a, neg_v(b))


def mul_v(a, b):
    if a[0] == "s" or b[0] == "s":
        return S(simplify_expr({"op": "mul", "args": [num_to_expr(a), num_to_expr(b)]}))
    ka, kb = a[0], b[0]
    if ka in ("c", "g") or kb in ("c", "g"):
        if ka in ("c", "f") or kb in ("c", "f"):
            return C(to_complex_float(a) * to_complex_float(b))
        ga, gb = as_gauss(a), as_gauss(b)
        return G(ga[0] * gb[0] - ga[1] * gb[1], ga[0] * gb[1] + ga[1] * gb[0])
    if ka == "f" or kb == "f":
        return F(scalar_to_float(a) * scalar_to_float(b))
    return ("q", a[1] * b[1])


def div_v(a, b):
    if a[0] == "s" or b[0] == "s":
        if is_zero_val(b):
            raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
        return S(simplify_expr({"op": "div", "args": [num_to_expr(a), num_to_expr(b)]}))
    if is_zero_val(b):
        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
    ka, kb = a[0], b[0]
    if ka in ("c", "g") or kb in ("c", "g"):
        if ka in ("c", "f") or kb in ("c", "f"):
            return C(to_complex_float(a) / to_complex_float(b))
        ga, gb = as_gauss(a), as_gauss(b)
        den = gb[0] * gb[0] + gb[1] * gb[1]
        if den == 0:
            raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
        return G((ga[0] * gb[0] + ga[1] * gb[1]) / den, (ga[1] * gb[0] - ga[0] * gb[1]) / den)
    if ka == "f" or kb == "f":
        return F(scalar_to_float(a) / scalar_to_float(b))
    if b[1] == 0:
        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
    return ("q", a[1] / b[1])


def neg_v(a):
    k = a[0]
    if k == "q":
        return ("q", -a[1])
    if k == "f":
        return ("f", -a[1])
    if k == "g":
        return G(-a[1], -a[2])
    if k == "c":
        return C(-a[1])
    if k == "s":
        return S(simplify_expr({"op": "mul", "args": [{"op": "q", "n": -1, "d": 1}, a[1]]}))
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Cannot negate this value")


def pow_v(a, b, ctx):
    if a[0] == "s" or b[0] == "s":
        return value_from_expr(simplify_pow(num_to_expr(a), num_to_expr(b)))
    if b[0] in ("g", "c"):
        if not ctx["complex"]:
            raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Complex exponents require complex mode")
        return C(to_complex_float(a) ** to_complex_float(b))
    if b[0] == "q" and b[1].denominator == 1:
        n = b[1].numerator
        if a[0] == "q":
            if n == 0:
                return Qone()
            if a[1] == 0 and n < 0:
                raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Zero cannot be raised to a negative power")
            if n > 100000 or n < -100000:
                raise CalcError(ERROR_CODES["DOMAIN"], "The exponent is too large")
            return ("q", a[1] ** n)
        if a[0] == "g":
            return gaussian_pow(a, n)
        if a[0] == "f":
            if a[1] < 0 and not ctx["complex"]:
                # integer exponent of negative base is fine; guard only unreachable fractional
                pass
            try:
                return F(a[1] ** n)
            except OverflowError:
                return F(math.inf if a[1] > 0 else math.nan)
        if a[0] == "c":
            return C(a[1] ** n)
        if a[0] == "m":
            return matrix_pow(a, n, ctx)
    if a[0] == "q" and b[0] == "q":
        if b[1].denominator == 2:
            root = root_v(a, Qint(2), ctx)
            if b[1].numerator == 1:
                return root
            return pow_v(root, ("q", Fraction(b[1].numerator, 1)), ctx)
        if a[1] >= 0:
            root = root_exact_q(a[1], b[1].denominator, ctx)
            if root[0] == "q":
                return pow_v(root, ("q", Fraction(b[1].numerator, 1)), ctx)
            return C(complex(rat_to_number(a[1]), 0) ** complex(rat_to_number(b[1]), 0))
        if ctx.get("realRoots") and b[1].denominator % 2 == 1:
            abs_a = -a[1]
            root = root_exact_q(abs_a, b[1].denominator, ctx)
            if root[0] == "q":
                magnitude = pow_v(root, ("q", Fraction(b[1].numerator, 1)), ctx)
                return neg_v(magnitude) if b[1].numerator % 2 else magnitude
            magnitude = rat_to_number(abs_a) ** rat_to_number(b[1])
            return F(-magnitude if b[1].numerator % 2 else magnitude)
        if not ctx["complex"]:
            raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "A negative base requires complex mode")
        return C(complex(rat_to_number(a[1]), 0) ** complex(rat_to_number(b[1]), 0))
    if a[0] == "f" and b[0] == "f":
        if a[1] < 0 and not float(b[1]).is_integer():
            if not ctx["complex"]:
                raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "A negative base requires complex mode")
            return C(complex(a[1], 0) ** complex(b[1], 0))
        try:
            return F(a[1] ** b[1])
        except OverflowError:
            return F(math.inf)
    if a[0] in ("g", "c", "f") and b[0] in ("f", "q"):
        return C(to_complex_float(a) ** to_complex_float(b))
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Unsupported power operation")


def gaussian_pow(a, n: int):
    if n == 0:
        return Qone()
    if n < 0:
        return gaussian_pow(div_v(Qone(), a), -n)
    result = Qone()
    base = a
    e = n
    while e > 0:
        if e & 1:
            result = mul_v(result, base)
        base = mul_v(base, base)
        e >>= 1
    return result


# ---------------------------------------------------------------------------
# Symbolic expression tree
# ---------------------------------------------------------------------------
def eqQ(n: int, d: int = 1) -> dict:
    if d == 0:
        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
    if d < 0:
        n, d = -n, -d
    if n == 0:
        return {"op": "q", "n": 0, "d": 1}
    g = math.gcd(n, d)
    return {"op": "q", "n": n // g, "d": d // g}


def EQ0():
    return {"op": "q", "n": 0, "d": 1}


def EQ1():
    return {"op": "q", "n": 1, "d": 1}


def is_eq_q(e) -> bool:
    return isinstance(e, dict) and e.get("op") == "q"


def is_eq_num(e) -> bool:
    return isinstance(e, dict) and e.get("op") in ("q", "f")


def eq_to_number(e) -> float:
    if e["op"] == "q":
        return e["n"] / e["d"]
    if e["op"] == "f":
        return float(e["v"])
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Expected a number")


def q_to_expr(n: int, d: int = 1) -> dict:
    return eqQ(n, d)


def qval_to_expr(q: Fraction) -> dict:
    return {"op": "q", "n": q.numerator, "d": q.denominator}


def expr_to_key(e) -> str:
    if not e:
        return "null"
    op = e.get("op")
    if op == "q":
        return "q:%d/%d" % (e["n"], e["d"])
    if op == "f":
        return "f:%s" % repr(float(e["v"]))
    if op == "const":
        return "c:%s" % e["name"]
    if op == "var":
        return "v:%s" % e["name"]
    if op == "add":
        return "a(" + ",".join(expr_to_key(a) for a in e["args"]) + ")"
    if op == "mul":
        return "m(" + ",".join(sorted(expr_to_key(a) for a in e["args"])) + ")"
    if op == "div":
        return "d(" + ",".join(expr_to_key(a) for a in e["args"]) + ")"
    if op == "pow":
        return "p(%s,%s)" % (expr_to_key(e["base"]), expr_to_key(e["exp"]))
    if op == "call":
        return "f:%s(%s)" % (e["name"], ",".join(expr_to_key(a) for a in e["args"]))
    if op == "fact":
        return "!(%s)" % expr_to_key(e["arg"])
    if op == "eq":
        return "eq(%s,%s)" % (expr_to_key(e["left"]), expr_to_key(e["right"]))
    if op == "cmp":
        return "cmp:%s(%s,%s)" % (e["name"], expr_to_key(e["left"]), expr_to_key(e["right"]))
    if op == "matrix":
        return "M(" + "|".join(";".join(expr_to_key(x) for x in r) for r in e["rows"]) + ")"
    if op == "vector":
        return "V(" + ";".join(expr_to_key(x) for x in e["items"]) + ")"
    return str(e)


def is_zero_expr(e) -> bool:
    return bool(e) and e.get("op") == "q" and e.get("n") == 0


def is_one_expr(e) -> bool:
    return bool(e) and e.get("op") == "q" and e.get("n") == 1 and e.get("d") == 1


def add_num_expr(a, b):
    if a["op"] == "q" and b["op"] == "q":
        return eqQ(a["n"] * b["d"] + b["n"] * a["d"], a["d"] * b["d"])
    return {"op": "f", "v": eq_to_number(a) + eq_to_number(b)}


def mul_num_expr(a, b):
    if a["op"] == "q" and b["op"] == "q":
        return eqQ(a["n"] * b["n"], a["d"] * b["d"])
    return {"op": "f", "v": eq_to_number(a) * eq_to_number(b)}


def make_mul(args):
    flat = []
    for a in args:
        if a.get("op") == "mul":
            flat.extend(a["args"])
        else:
            flat.append(a)
    return simplify_mul(flat)


def make_add(args):
    flat = []
    for a in args:
        if a.get("op") == "add":
            flat.extend(a["args"])
        else:
            flat.append(a)
    return simplify_add(flat)


def split_coeff(term):
    coeff = EQ1()
    rest = []
    if term.get("op") == "mul":
        for f in term["args"]:
            if is_eq_num(f):
                coeff = mul_num_expr(coeff, f)
            else:
                rest.append(f)
    elif is_eq_num(term):
        return {"coeff": term, "rest": None, "key": "#num"}
    else:
        rest.append(term)
    if not rest:
        return {"coeff": coeff, "rest": None, "key": "#num"}
    rest_expr = rest[0] if len(rest) == 1 else {"op": "mul", "args": rest}
    return {"coeff": coeff, "rest": rest_expr, "key": expr_to_key(rest_expr)}


def build_coeff_term(coeff, rest):
    if rest is None:
        return coeff
    if is_one_expr(coeff):
        return rest
    return {"op": "mul", "args": [coeff, rest]}


def simplify_add(args):
    flat = []
    for a in args:
        if a.get("op") == "add":
            flat.extend(a["args"])
        else:
            flat.append(a)
    order = []
    table = {}
    constant = None
    for term in flat:
        sp = split_coeff(term)
        coeff, rest, key = sp["coeff"], sp["rest"], sp["key"]
        if is_zero_expr(coeff):
            continue
        if rest is None:
            constant = coeff if constant is None else add_num_expr(constant, coeff)
            continue
        if key in table:
            table[key]["coeff"] = add_num_expr(table[key]["coeff"], coeff)
        else:
            table[key] = {"coeff": coeff, "rest": rest}
            order.append(key)
    out = []
    for key in order:
        entry = table[key]
        if is_zero_expr(entry["coeff"]):
            continue
        out.append(build_coeff_term(entry["coeff"], entry["rest"]))
    if constant is not None and not is_zero_expr(constant):
        out.append(constant)
    if not out:
        return EQ0()
    if len(out) == 1:
        return out[0]
    return {"op": "add", "args": out}


def simplify_mul(args):
    flat = []
    for a in args:
        if a.get("op") == "mul":
            flat.extend(a["args"])
        else:
            flat.append(a)
    coeff = EQ1()
    non_numeric = []
    for f in flat:
        if is_eq_num(f):
            coeff = mul_num_expr(coeff, f)
        else:
            non_numeric.append(f)
    if is_zero_expr(coeff):
        return EQ0()
    order = []
    powers = {}
    for f in non_numeric:
        base = f
        exp = EQ1()
        if f.get("op") == "pow":
            base = f["base"]
            exp = f["exp"]
        if base.get("op") == "const" and base["name"] != "i":
            key = "c:%s#%d" % (base["name"], len(order))
            order.append(key)
            powers[key] = {"base": base, "exp": exp}
            continue
        key = "c:%s" % base["name"] if base.get("op") == "const" else expr_to_key(base)
        if key in powers:
            powers[key]["exp"] = make_add([powers[key]["exp"], exp])
        else:
            powers[key] = {"base": base, "exp": exp}
            order.append(key)
    factors = []
    for key in order:
        base, exp = powers[key]["base"], powers[key]["exp"]
        if is_zero_expr(exp):
            continue
        if base.get("op") == "const" and base["name"] == "i":
            if exp.get("op") == "q" and exp.get("d") == 1:
                e_num = exp["n"]
                mod = e_num % 4
                if mod == 0:
                    continue
                if mod == 2:
                    coeff = mul_num_expr(coeff, eqQ(-1))
                    continue
                if mod == 1:
                    factors.append(base)
                    continue
                if mod == 3:
                    coeff = mul_num_expr(coeff, eqQ(-1))
                    factors.append(base)
                    continue
        if is_one_expr(exp):
            factors.append(base)
        else:
            factors.append({"op": "pow", "base": base, "exp": exp})
    if is_zero_expr(coeff):
        return EQ0()
    if not factors:
        return coeff
    if is_one_expr(coeff):
        return factors[0] if len(factors) == 1 else {"op": "mul", "args": factors}
    return {"op": "mul", "args": [coeff] + factors}


def perfect_root_b(n: int, k: int) -> Optional[int]:
    if n < 0:
        return None
    if n < 2:
        return n
    if k == 1:
        return n
    if k == 2:
        r = math.isqrt(n)
        return r if r * r == n else None
    if k > 64:
        return None
    lo, hi = 1, 1 << ((n.bit_length() + k - 1) // k + 1)
    while lo <= hi:
        mid = (lo + hi) // 2
        p = mid ** k
        if p == n:
            return mid
        if p < n:
            lo = mid + 1
        else:
            hi = mid - 1
    return None


def simplify_pow(base, exp):
    base = simplify_expr(base)
    exp = simplify_expr(exp)
    if is_one_expr(exp):
        return base
    if is_zero_expr(exp):
        return EQ1()
    if is_zero_expr(base):
        if exp.get("op") == "q":
            if exp["n"] > 0:
                return EQ0()
            raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Zero cannot be raised to a negative power")
        return {"op": "pow", "base": base, "exp": exp}
    if is_one_expr(base):
        return EQ1()
    if base.get("op") == "q" and exp.get("op") == "q":
        if exp["d"] == 1:
            n = exp["n"]
            if abs(n) > 10000:
                return {"op": "f", "v": eq_to_number(base) ** n}
            q = Fraction(base["n"], base["d"]) ** n
            return qval_to_expr(q)
        if base["n"] >= 0:
            n, d = exp["n"], exp["d"]
            if d <= 1000 and abs(n) <= 1000:
                rn = perfect_root_b(base["n"], d)
                rd = perfect_root_b(base["d"], d)
                if rn is not None and rd is not None:
                    root = {"op": "q", "n": rn, "d": rd}
                    if n >= 0:
                        v = Fraction(rn, rd) ** n
                        return qval_to_expr(v)
                    return simplify_pow(root, exp)
        return {"op": "pow", "base": base, "exp": exp}
    if base.get("op") == "f" and exp.get("op") == "q" and exp["d"] == 1:
        n = exp["n"]
        if -1000 <= n <= 1000:
            try:
                return {"op": "f", "v": base["v"] ** n}
            except OverflowError:
                return {"op": "f", "v": math.inf}
    if base.get("op") == "const" and base["name"] == "i" and exp.get("op") == "q" and exp["d"] == 1:
        mod = exp["n"] % 4
        if mod == 0:
            return EQ1()
        if mod == 1:
            return base
        if mod == 2:
            return eqQ(-1)
        return {"op": "mul", "args": [eqQ(-1), base]}
    if base.get("op") == "pow" and exp.get("op") == "q" and exp["d"] == 1:
        return simplify_pow(base["base"], make_mul([base["exp"], exp]))
    return {"op": "pow", "base": base, "exp": exp}


def simplify_div(a, b):
    a = simplify_expr(a)
    b = simplify_expr(b)
    if is_zero_expr(b):
        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
    if is_zero_expr(a):
        return EQ0()
    if is_eq_num(b):
        if b["op"] == "q":
            if b["n"] == 1 and b["d"] == 1:
                return a
            return simplify_mul([a, eqQ(b["d"], b["n"])])
        return simplify_mul([a, {"op": "f", "v": 1.0 / b["v"]}])
    if expr_to_key(a) == expr_to_key(b):
        return EQ1()
    if b.get("op") == "mul" and is_eq_num(b["args"][0]):
        c = b["args"][0]
        rest = b["args"][1:]
        rest_expr = rest[0] if len(rest) == 1 else {"op": "mul", "args": rest}
        inv = eqQ(c["d"], c["n"]) if c["op"] == "q" else {"op": "f", "v": 1.0 / eq_to_number(c)}
        return simplify_div(simplify_mul([a, inv]), rest_expr)
    return {"op": "div", "args": [a, b]}


def trig_exact(kind: str, r: Fraction):
    """Exact trig for angles expressed as a rational multiple of pi."""
    deg = Fraction(r.numerator * 180, r.denominator)
    n = deg.numerator % (360 * deg.denominator)
    deg = Fraction(n, deg.denominator)
    key = "%d/%d" % (deg.numerator, deg.denominator)
    s2 = {"op": "div", "args": [{"op": "call", "name": "sqrt", "args": [eqQ(2)]}, eqQ(2)]}
    s3 = {"op": "div", "args": [{"op": "call", "name": "sqrt", "args": [eqQ(3)]}, eqQ(2)]}
    s3o3 = {"op": "div", "args": [{"op": "call", "name": "sqrt", "args": [eqQ(3)]}, eqQ(3)]}
    half = eqQ(1, 2)
    mhalf = eqQ(-1, 2)
    sqrt3 = simplify_expr({"op": "call", "name": "sqrt", "args": [eqQ(3)]})

    def neg(x):
        if x is None:
            return None
        return simplify_mul([eqQ(-1), x])

    rows = {
        "0/1": [EQ0(), EQ1(), EQ0()],
        "30/1": [half, s3, s3o3],
        "45/1": [s2, s2, EQ1()],
        "60/1": [s3, half, sqrt3],
        "90/1": [EQ1(), EQ0(), None],
        "120/1": [s3, mhalf, neg(sqrt3)],
        "135/1": [s2, neg(s2), eqQ(-1)],
        "150/1": [half, neg(s3), neg(s3o3)],
        "180/1": [EQ0(), eqQ(-1), EQ0()],
        "210/1": [mhalf, neg(s3), s3o3],
        "225/1": [neg(s2), neg(s2), EQ1()],
        "240/1": [neg(s3), mhalf, sqrt3],
        "270/1": [eqQ(-1), EQ0(), None],
        "300/1": [neg(s3), half, neg(sqrt3)],
        "315/1": [neg(s2), neg(s2), eqQ(-1)],
        "330/1": [mhalf, s3, neg(s3o3)],
    }
    if key not in rows:
        return None
    row = rows[key]
    idx = {"sin": 0, "cos": 1, "tan": 2}.get(kind)
    if idx is None:
        return None
    out = row[idx]
    if out is None:
        raise CalcError(ERROR_CODES["DOMAIN"], "%s is undefined at %d/%d degrees" % (kind, deg.numerator, deg.denominator))
    return simplify_expr(out)


def pi_multiple(e) -> Optional[Fraction]:
    if not e:
        return None
    op = e.get("op")
    if op == "const" and e.get("name") == "pi":
        return Fraction(1)
    if op == "mul":
        r = Fraction(1)
        has_pi = False
        for f in e["args"]:
            if f.get("op") == "const" and f.get("name") == "pi":
                if has_pi:
                    return None
                has_pi = True
            elif f.get("op") == "q":
                r *= Fraction(f["n"], f["d"])
            else:
                return None
        return r if has_pi else None
    if op == "div" and e["args"][1].get("op") == "q":
        r = pi_multiple(e["args"][0])
        if r is None:
            return None
        b = e["args"][1]
        return r / Fraction(b["n"], b["d"])
    return None


def simplify_call(name: str, args):
    lname = name.lower()
    if lname in ("sqrt", "cbrt", "nthroot"):
        if not args:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects an argument" % name)
        x = args[0]
        if lname == "cbrt":
            n = eqQ(3)
        elif lname == "nthroot":
            n = args[1] if len(args) > 1 else eqQ(2)
        else:
            n = eqQ(2)
        if n.get("op") != "q" or n.get("d") != 1 or n.get("n", 0) <= 0:
            if x.get("op") in ("q", "f"):
                return simplify_pow(x, simplify_div(EQ1(), n))
            return {"op": "call", "name": "nthroot" if lname == "nthroot" else "sqrt", "args": args}
        k = n["n"]
        if x.get("op") == "q" and x["n"] >= 0:
            rn = perfect_root_b(x["n"], k)
            rd = perfect_root_b(x["d"], k)
            if rn is not None and rd is not None:
                return eqQ(rn, rd)
            if k == 2:
                def extract(val):
                    out, rest, tmp = 1, 1, val
                    p = 2
                    while p * p <= tmp and p < 100000:
                        if tmp % p == 0:
                            count = 0
                            while tmp % p == 0:
                                tmp //= p
                                count += 1
                            out *= p ** (count // 2)
                            if count % 2 == 1:
                                rest *= p
                        p += 1 if p == 2 else 2
                    if tmp > 1:
                        rest *= tmp
                    return out, rest
                on, rn2 = extract(x["n"])
                od, rd2 = extract(x["d"])
                if rn2 == 1 and rd2 == 1:
                    return eqQ(on, od)
                coeff = Fraction(on, od * rd2)
                rad = eqQ(rn2 * rd2, 1)
                rad_expr = {"op": "call", "name": "sqrt", "args": [rad]}
                if coeff.numerator == 1 and coeff.denominator == 1:
                    return rad_expr
                return simplify_mul([qval_to_expr(coeff), rad_expr])
            return {"op": "call", "name": "sqrt", "args": [x]}
        if (x.get("op") == "q" and x["n"] < 0) or (x.get("op") == "f" and x["v"] < 0):
            pos = eqQ(-x["n"], x["d"]) if x.get("op") == "q" else {"op": "f", "v": -x["v"]}
            inner = simplify_call("sqrt", [pos])
            return simplify_mul([{"op": "const", "name": "i"}, inner])
        return {"op": "call", "name": "cbrt" if lname == "cbrt" else "sqrt", "args": args}
    if lname == "exp":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "exp expects one argument")
        a = args[0]
        if is_zero_expr(a):
            return EQ1()
        if a.get("op") == "call" and a.get("name") == "ln":
            return a["args"][0]
        if a.get("op") == "q":
            return simplify_pow({"op": "const", "name": "e"}, a)
        return {"op": "call", "name": "exp", "args": args}
    if lname in ("ln", "log", "lg", "log10", "log2"):
        if not args:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects an argument" % name)
        a = args[0]
        if lname == "ln":
            if is_one_expr(a):
                return EQ0()
            if a.get("op") == "const" and a.get("name") == "e":
                return EQ1()
            if a.get("op") == "pow" and a["base"].get("op") == "const" and a["base"].get("name") == "e":
                return a["exp"]
            if a.get("op") == "call" and a.get("name") == "exp":
                return a["args"][0]
            return {"op": "call", "name": "ln", "args": [a]}
        if lname == "log2":
            base_expr = eqQ(2)
        elif lname in ("lg", "log10"):
            base_expr = eqQ(10)
        elif len(args) > 1:
            base_expr = args[1]
        else:
            base_expr = eqQ(10)
        if is_one_expr(a):
            return EQ0()
        if is_eq_q(a) and is_eq_q(base_expr) and base_expr["d"] == 1 and base_expr["n"] > 1:
            b = base_expr["n"]
            if a["d"] == 1 and a["n"] > 0:
                n, exp = a["n"], 0
                while n % b == 0 and n > 1:
                    n //= b
                    exp += 1
                if n == 1:
                    return eqQ(exp)
            if a["n"] == 1:
                d, k = a["d"], 0
                while d % b == 0 and d > 1:
                    d //= b
                    k += 1
                if d == 1:
                    return eqQ(-k)
        if lname == "log2":
            return {"op": "call", "name": "log2", "args": [a]}
        if lname == "log" and len(args) == 1:
            return {"op": "call", "name": "log", "args": [a]}
        if lname in ("lg", "log10"):
            return {"op": "call", "name": "log", "args": [a]}
        return {"op": "call", "name": "log", "args": [a, base_expr]}
    if lname in ("sin", "cos", "tan", "cot", "sec", "csc"):
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects one argument" % name)
        a = args[0]
        if is_zero_expr(a):
            if lname in ("sin", "tan"):
                return EQ0()
            if lname in ("cos", "sec"):
                return EQ1()
            raise CalcError(ERROR_CODES["DOMAIN"], "%s is undefined at zero" % name)
        r = pi_multiple(a)
        if r is not None:
            if lname in ("sin", "cos", "tan"):
                return trig_exact(lname, r)
            if lname == "cot":
                return simplify_div(EQ1(), trig_exact("tan", r))
            if lname == "sec":
                return simplify_div(EQ1(), trig_exact("cos", r))
            if lname == "csc":
                return simplify_div(EQ1(), trig_exact("sin", r))
        return {"op": "call", "name": lname, "args": [a]}
    if lname == "abs":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "abs expects one argument")
        a = args[0]
        if a.get("op") == "q":
            return eqQ(abs(a["n"]), a["d"])
        if a.get("op") == "f":
            return {"op": "f", "v": abs(a["v"])}
        return {"op": "call", "name": "abs", "args": [a]}
    if lname in ("fact", "factorial"):
        return simplify_fact(args[0])
    return {"op": "call", "name": lname, "args": args}


def factorial_int(n: int) -> int:
    if n < 0:
        raise CalcError(ERROR_CODES["DOMAIN"], "Factorial is defined for non-negative integers")
    if n > 10000:
        raise CalcError(ERROR_CODES["DOMAIN"], "Factorial argument is too large")
    r = 1
    for i in range(2, n + 1):
        r *= i
    return r


def simplify_fact(a):
    a = simplify_expr(a)
    if a.get("op") == "q" and a.get("d") == 1:
        return eqQ(factorial_int(a["n"]))
    if a.get("op") == "f" and float(a["v"]).is_integer() and 0 <= a["v"] <= 170:
        r = 1.0
        for i in range(2, int(a["v"]) + 1):
            r *= i
        return {"op": "f", "v": r}
    return {"op": "fact", "arg": a}


def simplify_expr(e):
    if not isinstance(e, dict):
        return EQ0()
    op = e.get("op")
    if op == "q":
        return eqQ(e["n"], e["d"])
    if op == "f":
        return e
    if op in ("const", "var"):
        return e
    if op == "matrix":
        return {"op": "matrix", "rows": [[simplify_expr(x) for x in r] for r in e["rows"]]}
    if op == "vector":
        return {"op": "vector", "items": [simplify_expr(x) for x in e["items"]]}
    if op == "eq":
        return {"op": "eq", "left": simplify_expr(e["left"]), "right": simplify_expr(e["right"])}
    if op == "cmp":
        return {"op": "cmp", "name": e["name"], "left": simplify_expr(e["left"]), "right": simplify_expr(e["right"])}
    if op == "neg":
        return simplify_mul([eqQ(-1), simplify_expr(e["arg"])])
    if op == "add":
        return simplify_add([simplify_expr(a) for a in e["args"]])
    if op == "mul":
        return simplify_mul([simplify_expr(a) for a in e["args"]])
    if op == "div":
        return simplify_div(e["args"][0], e["args"][1])
    if op == "pow":
        return simplify_pow(e["base"], e["exp"])
    if op == "call":
        return simplify_call(e["name"], [simplify_expr(a) for a in e["args"]])
    if op == "fact":
        return simplify_fact(e["arg"])
    return e


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------
def trim_decimal(s: str) -> str:
    if "." not in s:
        return s
    s = s.rstrip("0").rstrip(".")
    return s


def format_float_significant(v: float, precision: int = 12) -> str:
    if not math.isfinite(v):
        return "infinity" if v > 0 else ("-infinity" if v < 0 else "NaN")
    if v == 0:
        return "0"
    neg = v < 0
    a = abs(v)
    s = format(a, ".%dg" % precision)
    if "e" in s or "E" in s:
        m, e = re.split("[eE]", s)
        m = trim_decimal(m)
        exp = int(e)
        s = "%se%s%d" % (m, "+" if exp >= 0 else "", exp)
    else:
        s = trim_decimal(s)
    return ("-" if neg else "") + s


def format_decimal_plain(v: float, precision: int = 12) -> str:
    return format_from_float(v, precision, "normal")


def latex_float(v: float, precision: int = 12) -> str:
    if not math.isfinite(v):
        return "\\infty" if v > 0 else ("-\\infty" if v < 0 else "\\mathrm{NaN}")
    if v == 0:
        return "0"
    neg = v < 0
    a = abs(v)
    if 1e-4 <= a < 1e6:
        s = trim_decimal(format_from_float(a, precision, "normal"))
        return ("-" if neg else "") + s
    exp = math.floor(math.log10(a))
    mant = a / (10 ** exp)
    m = trim_decimal(format(mant, ".%dg" % precision))
    return "%s%s \\times 10^{%d}" % ("-" if neg else "", m, exp)


CALL_LATEX = {
    "sin": "\\sin", "cos": "\\cos", "tan": "\\tan", "cot": "\\cot", "sec": "\\sec", "csc": "\\csc",
    "asin": "\\arcsin", "acos": "\\arccos", "atan": "\\arctan", "arcsin": "\\arcsin", "arccos": "\\arccos", "arctan": "\\arctan",
    "sinh": "\\sinh", "cosh": "\\cosh", "tanh": "\\tanh", "coth": "\\coth",
    "asinh": "\\operatorname{arsinh}", "acosh": "\\operatorname{arcosh}", "atanh": "\\operatorname{artanh}",
    "ln": "\\ln", "log": "\\log", "lg": "\\log", "log2": "\\log_{2}", "exp": "\\exp",
    "max": "\\max", "min": "\\min", "gcd": "\\gcd", "det": "\\det", "arg": "\\arg", "deg": "\\deg",
}


def text_term(e):
    if e.get("op") == "mul" and e["args"] and is_eq_num(e["args"][0]):
        c = e["args"][0]
        is_neg = c["n"] < 0 if c["op"] == "q" else c["v"] < 0
        if is_neg:
            pos_coeff = eqQ(-c["n"], c["d"]) if c["op"] == "q" else {"op": "f", "v": -c["v"]}
            rest = e["args"][1:]
            if not rest:
                body = expr_to_text(pos_coeff)
            elif is_one_expr(pos_coeff):
                body = expr_to_text(rest[0] if len(rest) == 1 else {"op": "mul", "args": rest})
            else:
                body = expr_to_text({"op": "mul", "args": [pos_coeff] + rest})
            return "-", body
    if e.get("op") == "q" and e["n"] < 0:
        return "-", expr_to_text(eqQ(-e["n"], e["d"]))
    if e.get("op") == "f" and e["v"] < 0:
        return "-", expr_to_text({"op": "f", "v": -e["v"]})
    return "+", expr_to_text(e)


def expr_to_text(e) -> str:
    if not e:
        return ""
    op = e.get("op")
    if op == "q":
        if e["d"] == 1:
            return _int_to_decimal_str(e["n"])
        return "%s/%s" % (_int_to_decimal_str(e["n"]), _int_to_decimal_str(e["d"]))
    if op == "f":
        return format_float_significant(e["v"], 12)
    if op == "const":
        meta = CONSTANTS.get(e["name"], {})
        return meta.get("text", e["name"])
    if op == "var":
        return e["name"]
    if op == "add":
        out = ""
        for i, term in enumerate(e["args"]):
            sign, body = text_term(term)
            if i == 0:
                out += ("-" if sign == "-" else "") + body
            else:
                out += " %s %s" % (sign, body)
        return out
    if op == "mul":
        if not e["args"]:
            return "1"
        sign = ""
        factors = list(e["args"])
        if is_eq_num(factors[0]):
            c = factors[0]
            is_neg = c["n"] < 0 if c["op"] == "q" else c["v"] < 0
            if is_neg:
                sign = "-"
                pos = eqQ(-c["n"], c["d"]) if c["op"] == "q" else {"op": "f", "v": -c["v"]}
                if is_one_expr(pos):
                    factors = factors[1:]
                else:
                    factors = [pos] + factors[1:]
        parts = []
        for f in factors:
            s = expr_to_text(f)
            if f.get("op") in ("add", "cmp", "eq"):
                s = "(" + s + ")"
            elif f.get("op") == "div" or (f.get("op") == "q" and f["d"] != 1) or (f.get("op") == "f" and f["v"] < 0):
                s = "(" + s + ")"
            parts.append(s)
        return sign + ("*".join(parts) if parts else "1")
    if op == "div":
        a, b = e["args"][0], e["args"][1]
        sa, sb = expr_to_text(a), expr_to_text(b)
        wa = "(" + sa + ")" if a.get("op") == "add" else sa
        wb = "(" + sb + ")" if (b.get("op") in ("add", "mul", "div") or (b.get("op") == "q" and b["d"] != 1) or b.get("op") == "f") else sb
        return "%s/%s" % (wa, wb)
    if op == "pow":
        base, ex = e["base"], e["exp"]
        sb = expr_to_text(base)
        if base.get("op") in ("add", "mul", "div", "pow", "fact") or (base.get("op") == "q" and base["d"] != 1) or (base.get("op") == "q" and base["n"] < 0) or (base.get("op") == "f" and base["v"] < 0):
            sb = "(" + sb + ")"
        se = expr_to_text(ex)
        wrap_exp = ex.get("op") in ("add", "mul", "div", "f") or (ex.get("op") == "q" and (ex["d"] != 1 or ex["n"] < 0))
        return "%s^%s" % (sb, "(" + se + ")" if wrap_exp else se)
    if op == "call":
        args = ", ".join(expr_to_text(a) for a in e["args"])
        if e["name"] == "sqrt":
            return "sqrt(%s)" % args
        if e["name"] == "nthroot":
            return "nthroot(%s)" % args
        return "%s(%s)" % (e["name"], args)
    if op == "fact":
        inner = expr_to_text(e["arg"])
        if e["arg"].get("op") in ("add", "mul", "div"):
            return "(%s)!" % inner
        return "%s!" % inner
    if op == "eq":
        return "%s = %s" % (expr_to_text(e["left"]), expr_to_text(e["right"]))
    if op == "cmp":
        return "%s %s %s" % (expr_to_text(e["left"]), e["name"], expr_to_text(e["right"]))
    if op == "matrix":
        return "[" + ", ".join("[" + ", ".join(expr_to_text(x) for x in r) + "]" for r in e["rows"]) + "]"
    if op == "vector":
        return "[" + ", ".join(expr_to_text(x) for x in e["items"]) + "]"
    return str(e)


def latex_term(e):
    if e.get("op") == "mul" and e["args"] and is_eq_num(e["args"][0]):
        c = e["args"][0]
        is_neg = c["n"] < 0 if c["op"] == "q" else c["v"] < 0
        if is_neg:
            pos_coeff = eqQ(-c["n"], c["d"]) if c["op"] == "q" else {"op": "f", "v": -c["v"]}
            rest = e["args"][1:]
            if not rest:
                body = expression_to_latex(pos_coeff)
            elif is_one_expr(pos_coeff):
                body = expression_to_latex(rest[0] if len(rest) == 1 else {"op": "mul", "args": rest})
            else:
                body = expression_to_latex({"op": "mul", "args": [pos_coeff] + rest})
            return "-", body
    if e.get("op") == "q" and e["n"] < 0:
        return "-", expression_to_latex(eqQ(-e["n"], e["d"]))
    if e.get("op") == "f" and e["v"] < 0:
        return "-", expression_to_latex({"op": "f", "v": -e["v"]})
    return "+", expression_to_latex(e)


def expression_to_latex(e) -> str:
    if not e:
        return ""
    op = e.get("op")
    if op == "q":
        if e["d"] == 1:
            return _int_to_decimal_str(e["n"])
        if e["n"] < 0:
            return "-\\frac{%s}{%s}" % (_int_to_decimal_str(-e["n"]), _int_to_decimal_str(e["d"]))
        return "\\frac{%s}{%s}" % (_int_to_decimal_str(e["n"]), _int_to_decimal_str(e["d"]))
    if op == "f":
        return latex_float(e["v"], 12)
    if op == "const":
        meta = CONSTANTS.get(e["name"], {})
        return meta.get("latex", e["name"])
    if op == "var":
        return e["name"]
    if op == "add":
        out = ""
        for i, term in enumerate(e["args"]):
            sign, body = latex_term(term)
            if i == 0:
                out += ("-" if sign == "-" else "") + body
            else:
                out += " %s %s" % (sign, body)
        return out
    if op == "mul":
        if not e["args"]:
            return "1"
        sign = ""
        factors = list(e["args"])
        if is_eq_num(factors[0]):
            c = factors[0]
            is_neg = c["n"] < 0 if c["op"] == "q" else c["v"] < 0
            if is_neg:
                sign = "-"
                pos = eqQ(-c["n"], c["d"]) if c["op"] == "q" else {"op": "f", "v": -c["v"]}
                if is_one_expr(pos):
                    factors = factors[1:]
                else:
                    factors = [pos] + factors[1:]
            elif is_one_expr(c) and len(factors) > 1:
                factors = factors[1:]
        parts = []
        for f in factors:
            s = expression_to_latex(f)
            if f.get("op") in ("add", "cmp", "eq"):
                s = "\\left(" + s + "\\right)"
            parts.append(s)
        if len(parts) == 1:
            joined = parts[0]
        else:
            joined = parts[0]
            for i in range(1, len(parts)):
                prev, curr = factors[i - 1], factors[i]
                if is_eq_num(prev) and not is_eq_num(curr):
                    joined += parts[i]
                else:
                    joined += " \\cdot " + parts[i]
        return sign + joined
    if op == "div":
        return "\\frac{%s}{%s}" % (expression_to_latex(e["args"][0]), expression_to_latex(e["args"][1]))
    if op == "pow":
        base = expression_to_latex(e["base"])
        ex = expression_to_latex(e["exp"])
        wrap = e["base"].get("op") in ("add", "mul", "div", "pow")
        return "%s^{%s}" % ("\\left(" + base + "\\right)" if wrap else base, ex)
    if op == "call":
        name = e["name"]
        if name == "sqrt":
            return "\\sqrt{%s}" % expression_to_latex(e["args"][0])
        if name == "cbrt":
            return "\\sqrt[3]{%s}" % expression_to_latex(e["args"][0])
        if name == "nthroot":
            return "\\sqrt[%s]{%s}" % (expression_to_latex(e["args"][1]), expression_to_latex(e["args"][0]))
        if name == "abs":
            return "\\left|%s\\right|" % expression_to_latex(e["args"][0])
        if name == "log" and len(e["args"]) == 2:
            return "\\log_{%s}\\left(%s\\right)" % (expression_to_latex(e["args"][1]), expression_to_latex(e["args"][0]))
        if name in CALL_LATEX:
            return "%s\\left(%s\\right)" % (CALL_LATEX[name], ", ".join(expression_to_latex(a) for a in e["args"]))
        return "\\operatorname{%s}\\left(%s\\right)" % (name, ", ".join(expression_to_latex(a) for a in e["args"]))
    if op == "fact":
        return "%s!" % expression_to_latex(e["arg"])
    if op == "eq":
        return "%s = %s" % (expression_to_latex(e["left"]), expression_to_latex(e["right"]))
    if op == "cmp":
        cmap = {"<": "<", ">": ">", "<=": "\\le", ">=": "\\ge", "!=": "\\ne"}
        return "%s %s %s" % (expression_to_latex(e["left"]), cmap.get(e["name"], e["name"]), expression_to_latex(e["right"]))
    if op == "matrix":
        return "\\begin{pmatrix}" + " \\\\ ".join(" & ".join(expression_to_latex(x) for x in r) for r in e["rows"]) + "\\end{pmatrix}"
    if op == "vector":
        return "\\begin{pmatrix}" + " \\\\ ".join(expression_to_latex(x) for x in e["items"]) + "\\end{pmatrix}"
    return str(e)


def expression_to_text(e) -> str:
    return expr_to_text(e)


# ---------------------------------------------------------------------------
# Algebraic manipulation helpers
# ---------------------------------------------------------------------------
def expand_expr(e):
    if not e:
        return EQ0()
    op = e.get("op")
    if op == "add":
        return simplify_add([expand_expr(a) for a in e["args"]])
    if op == "mul":
        acc = [EQ1()]
        for f in e["args"]:
            fe = expand_expr(f)
            terms = fe["args"] if fe.get("op") == "add" else [fe]
            nxt = []
            for a in acc:
                for b in terms:
                    nxt.append(simplify_mul([a, b]))
            acc = nxt
        return simplify_add(acc)
    if op == "pow":
        b = expand_expr(e["base"])
        ex = expand_expr(e["exp"])
        if ex.get("op") == "q" and ex.get("d") == 1 and 0 <= ex.get("n", -1) <= 32 and b.get("op") == "add":
            acc = [EQ1()]
            for _ in range(ex["n"]):
                nxt = []
                for a in acc:
                    for t in b["args"]:
                        nxt.append(simplify_mul([a, t]))
                acc = nxt
            return simplify_add(acc)
        return simplify_pow(b, ex)
    if op == "div":
        return simplify_div(expand_expr(e["args"][0]), expand_expr(e["args"][1]))
    if op == "call":
        return simplify_call(e["name"], [expand_expr(a) for a in e["args"]])
    if op == "neg":
        return simplify_mul([eqQ(-1), expand_expr(e["arg"])])
    return simplify_expr(e)


def substitute_expr(e, mapping: Dict[str, Any]):
    if not e:
        return EQ0()
    op = e.get("op")
    if op == "var":
        return mapping.get(e["name"], e)
    if op == "add":
        return simplify_add([substitute_expr(a, mapping) for a in e["args"]])
    if op == "mul":
        return simplify_mul([substitute_expr(a, mapping) for a in e["args"]])
    if op == "div":
        return simplify_div(substitute_expr(e["args"][0], mapping), substitute_expr(e["args"][1], mapping))
    if op == "pow":
        return simplify_pow(substitute_expr(e["base"], mapping), substitute_expr(e["exp"], mapping))
    if op == "call":
        return simplify_call(e["name"], [substitute_expr(a, mapping) for a in e["args"]])
    if op == "fact":
        return simplify_fact(substitute_expr(e["arg"], mapping))
    if op == "neg":
        return simplify_mul([eqQ(-1), substitute_expr(e["arg"], mapping)])
    if op == "eq":
        return {"op": "eq", "left": substitute_expr(e["left"], mapping), "right": substitute_expr(e["right"], mapping)}
    if op == "cmp":
        return {"op": "cmp", "name": e["name"], "left": substitute_expr(e["left"], mapping), "right": substitute_expr(e["right"], mapping)}
    if op == "matrix":
        return {"op": "matrix", "rows": [[substitute_expr(x, mapping) for x in r] for r in e["rows"]]}
    if op == "vector":
        return {"op": "vector", "items": [substitute_expr(x, mapping) for x in e["items"]]}
    return e


def free_vars(e, out=None):
    if out is None:
        out = set()
    if not isinstance(e, dict):
        return out
    op = e.get("op")
    if op == "var":
        out.add(e["name"])
    elif op in ("add", "mul"):
        for a in e["args"]:
            free_vars(a, out)
    elif op == "div":
        free_vars(e["args"][0], out)
        free_vars(e["args"][1], out)
    elif op == "pow":
        free_vars(e["base"], out)
        free_vars(e["exp"], out)
    elif op == "call":
        for a in e["args"]:
            free_vars(a, out)
    elif op in ("fact", "neg"):
        free_vars(e.get("arg"), out)
    elif op in ("eq", "cmp"):
        free_vars(e["left"], out)
        free_vars(e["right"], out)
    elif op == "matrix":
        for r in e["rows"]:
            for x in r:
                free_vars(x, out)
    elif op == "vector":
        for x in e["items"]:
            free_vars(x, out)
    return out


def contains_var(e, name: str) -> bool:
    return name in free_vars(e)


# ---------------------------------------------------------------------------
# Float evaluation
# ---------------------------------------------------------------------------
def erf_approx(x: float) -> float:
    sign = -1.0 if x < 0 else 1.0
    x = abs(x)
    t = 1.0 / (1.0 + 0.3275911 * x)
    y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * math.exp(-x * x)
    return sign * y


def gamma_approx(x: float) -> float:
    g = 7
    p = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
         -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7]
    if x < 0.5:
        return math.pi / (math.sin(math.pi * x) * gamma_approx(1 - x))
    x -= 1
    a = p[0]
    t = x + g + 0.5
    for i in range(1, len(p)):
        a += p[i] / (x + i)
    return math.sqrt(2 * math.pi) * (t ** (x + 0.5)) * math.exp(-t) * a


def angular_to_rad(x: float, ctx) -> float:
    mode = (ctx or {}).get("angleMode", "rad")
    if mode == "deg":
        return x * math.pi / 180.0
    if mode == "grad":
        return x * math.pi / 200.0
    return x


def rad_to_angular(x: float, ctx) -> float:
    mode = (ctx or {}).get("angleMode", "rad")
    if mode == "deg":
        return x * 180.0 / math.pi
    if mode == "grad":
        return x * 200.0 / math.pi
    return x


def _is_c(z) -> bool:
    return abs(z.imag) > 1e-15


def _real_arg(z, name: str) -> float:
    if _is_c(z):
        raise CalcError(ERROR_CODES["DOMAIN"], "%s expects a real argument" % name)
    return z.real


def float_call(name: str, args, ctx):
    lname = name.lower()
    a = args[0] if args else complex(0, 0)
    complex_mode = True if not ctx else ctx.get("complex", True) is not False

    def out(x):
        if isinstance(x, complex):
            return x
        return complex(x, 0.0)

    if lname == "sin":
        return cmath.sin(a) if _is_c(a) else out(math.sin(angular_to_rad(a.real, ctx)))
    if lname == "cos":
        return cmath.cos(a) if _is_c(a) else out(math.cos(angular_to_rad(a.real, ctx)))
    if lname == "tan":
        return cmath.tan(a) if _is_c(a) else out(math.tan(angular_to_rad(a.real, ctx)))
    if lname == "cot":
        return 1 / cmath.tan(a) if _is_c(a) else out(1.0 / math.tan(angular_to_rad(a.real, ctx)))
    if lname == "sec":
        return 1 / cmath.cos(a) if _is_c(a) else out(1.0 / math.cos(angular_to_rad(a.real, ctx)))
    if lname == "csc":
        return 1 / cmath.sin(a) if _is_c(a) else out(1.0 / math.sin(angular_to_rad(a.real, ctx)))
    if lname in ("asin", "arcsin"):
        if _is_c(a):
            return cmath.asin(a)
        try:
            return out(rad_to_angular(math.asin(_real_arg(a, name)), ctx))
        except ValueError:
            if not complex_mode:
                raise CalcError(ERROR_CODES["DOMAIN"], "asin argument is outside the real domain")
            return cmath.asin(a)
    if lname in ("acos", "arccos"):
        if _is_c(a):
            return cmath.acos(a)
        try:
            return out(rad_to_angular(math.acos(_real_arg(a, name)), ctx))
        except ValueError:
            if not complex_mode:
                raise CalcError(ERROR_CODES["DOMAIN"], "acos argument is outside the real domain")
            return cmath.acos(a)
    if lname in ("atan", "arctan"):
        if _is_c(a):
            return cmath.atan(a)
        return out(rad_to_angular(math.atan(_real_arg(a, name)), ctx))
    if lname == "atan2":
        b = args[1] if len(args) > 1 else complex(1, 0)
        return out(rad_to_angular(math.atan2(_real_arg(a, name), _real_arg(b, name)), ctx))
    if lname == "sinh":
        return cmath.sinh(a) if _is_c(a) else out(math.sinh(_real_arg(a, name)))
    if lname == "cosh":
        return cmath.cosh(a) if _is_c(a) else out(math.cosh(_real_arg(a, name)))
    if lname == "tanh":
        return cmath.tanh(a) if _is_c(a) else out(math.tanh(_real_arg(a, name)))
    if lname == "asinh":
        return cmath.asinh(a) if _is_c(a) else out(math.asinh(_real_arg(a, name)))
    if lname == "acosh":
        if _is_c(a):
            return cmath.acosh(a)
        try:
            return out(math.acosh(_real_arg(a, name)))
        except ValueError:
            if not complex_mode:
                raise CalcError(ERROR_CODES["DOMAIN"], "acosh argument is outside the real domain")
            return cmath.acosh(a)
    if lname == "atanh":
        return cmath.atanh(a) if _is_c(a) else out(math.atanh(_real_arg(a, name)))
    if lname == "exp":
        return cmath.exp(a)
    if lname == "ln":
        if not _is_c(a) and a.real > 0:
            return out(math.log(a.real))
        if not _is_c(a) and a.real == 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Logarithm of zero is undefined")
        if not _is_c(a) and a.real < 0 and not complex_mode:
            raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Logarithm of a negative number requires complex mode")
        if a == 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Logarithm of zero is undefined")
        return cmath.log(a)
    if lname in ("log", "lg", "log10"):
        base = args[1] if (lname == "log" and len(args) > 1) else complex(10, 0)
        return float_call("ln", [a], ctx) / float_call("ln", [base], ctx)
    if lname == "log2":
        return float_call("ln", [a], ctx) / complex(math.log(2.0), 0)
    if lname == "sqrt":
        if not _is_c(a):
            if a.real >= 0:
                return out(math.sqrt(a.real))
            if not complex_mode:
                raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Square root of a negative number requires complex mode")
            return complex(0.0, math.sqrt(-a.real))
        return cmath.sqrt(a)
    if lname == "cbrt":
        return out(math.copysign(abs(_real_arg(a, name)) ** (1.0 / 3.0), _real_arg(a, name)))
    if lname == "abs":
        return out(abs(a) if _is_c(a) else abs(a.real))
    if lname == "floor":
        return out(math.floor(_real_arg(a, name)))
    if lname == "ceil":
        return out(math.ceil(_real_arg(a, name)))
    if lname == "round":
        x = _real_arg(a, name)
        return out(math.floor(x + 0.5) if x >= 0 else math.ceil(x - 0.5))
    if lname == "trunc":
        return out(math.trunc(_real_arg(a, name)))
    if lname in ("sign", "sgn"):
        x = _real_arg(a, name)
        return out(1 if x > 0 else (-1 if x < 0 else 0))
    if lname == "re":
        return out(a.real)
    if lname == "im":
        return out(a.imag)
    if lname == "arg":
        return out(rad_to_angular(math.atan2(a.imag, a.real), ctx))
    if lname == "conj":
        return a.conjugate()
    if lname == "cis":
        t = angular_to_rad(_real_arg(a, name), ctx)
        return complex(math.cos(t), math.sin(t))
    if lname == "erf":
        return out(erf_approx(_real_arg(a, name)))
    if lname == "gamma":
        return out(gamma_approx(_real_arg(a, name)))
    if lname == "nthroot":
        n = _real_arg(args[1] if len(args) > 1 else complex(2, 0), name)
        if not _is_c(a) and (a.real >= 0 or abs(n % 2) < 1e-12):
            if a.real < 0:
                return out(-((-a.real) ** (1.0 / n)))
            return out(a.real ** (1.0 / n))
        return a ** complex(1.0 / n, 0)
    if lname == "mod":
        b = _real_arg(args[1], name)
        if b == 0:
            raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
        x = _real_arg(a, name)
        return out(x - b * math.floor(x / b))
    if lname in ("fact", "factorial"):
        x = _real_arg(a, name)
        if x < 0 or not float(x).is_integer():
            raise CalcError(ERROR_CODES["DOMAIN"], "Factorial is defined for non-negative integers")
        if x > 170:
            raise CalcError(ERROR_CODES["DOMAIN"], "Factorial is too large")
        r = 1.0
        for i in range(2, int(x) + 1):
            r *= i
        return out(r)
    if lname == "gcd":
        g = 0
        for z in args:
            g = math.gcd(g, abs(int(_real_arg(z, name))))
        return out(g)
    if lname == "lcm":
        l = 1
        for z in args:
            v = abs(int(_real_arg(z, name)))
            if v == 0:
                return out(0)
            l = abs(l * v) // math.gcd(l, v)
        return out(l)
    if lname == "min":
        return out(min(_real_arg(z, name) for z in args))
    if lname == "max":
        return out(max(_real_arg(z, name) for z in args))
    if lname == "hypot":
        return out(math.hypot(*[_real_arg(z, name) for z in args]))
    if lname in ("sum", "mean", "median", "stdev", "stdevp", "variance", "varp", "mode",
                 "normalpdf", "normalcdf", "binompdf", "binomcdf", "poissonpdf", "poissoncdf",
                 "linreg", "ncr", "npr", "det", "inv", "inverse", "transpose", "rank", "trace",
                 "eigenvalues", "eig", "solve_linear", "linsolve", "rref"):
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "%s cannot be evaluated numerically here" % name)
    raise CalcError(ERROR_CODES["UNKNOWN_FUNCTION"], "Unknown function: %s" % name)


def eval_float_expr(e, ctx, opts=None):
    """Return a complex number, or None when the expression has a free variable."""
    if not e:
        return None
    mode = (ctx or {}).get("angleMode") or (opts or {}).get("angleMode") or "rad"
    local_ctx = ctx if ctx is not None else {"angleMode": mode, "complex": not (opts and opts.get("complex") is False),
                                             "variables": {}, "functions": {}}
    op = e.get("op")
    if op == "q":
        return complex(e["n"] / e["d"], 0.0)
    if op == "f":
        return complex(float(e["v"]), 0.0)
    if op == "const":
        c = CONSTANTS.get(e["name"])
        if not c:
            return None
        if c.get("imaginary"):
            return complex(0.0, 1.0)
        return complex(float(c["value"]), 0.0)
    if op == "var":
        v = (local_ctx.get("variables") or {}).get(e["name"])
        if v is None:
            return None
        return to_complex_float(v)
    if op == "add":
        acc = complex(0, 0)
        for a in e["args"]:
            v = eval_float_expr(a, local_ctx, opts)
            if v is None:
                return None
            acc = acc + v
        return acc
    if op == "mul":
        acc = complex(1, 0)
        for a in e["args"]:
            v = eval_float_expr(a, local_ctx, opts)
            if v is None:
                return None
            acc = acc * v
        return acc
    if op == "div":
        a = eval_float_expr(e["args"][0], local_ctx, opts)
        b = eval_float_expr(e["args"][1], local_ctx, opts)
        if a is None or b is None:
            return None
        if b == 0:
            raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
        return a / b
    if op == "pow":
        a = eval_float_expr(e["base"], local_ctx, opts)
        b = eval_float_expr(e["exp"], local_ctx, opts)
        if a is None or b is None:
            return None
        if abs(b.imag) < 1e-15 and float(b.real).is_integer() and abs(b.real) <= 1000:
            n = abs(int(b.real))
            try:
                r = a ** n
                if b.real < 0:
                    if r == 0:
                        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Zero cannot be raised to a negative power")
                    return 1 / r
                return r
            except OverflowError:
                return complex(math.inf, 0)
        if abs(a.imag) < 1e-15 and abs(b.imag) < 1e-15:
            if a.real < 0 and not float(b.real).is_integer():
                if not local_ctx.get("complex", True):
                    raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "A negative base with a fractional exponent requires complex mode")
                return a ** b
            try:
                return complex(a.real ** b.real, 0.0)
            except (OverflowError, ZeroDivisionError):
                raise CalcError(ERROR_CODES["DOMAIN"], "Power is not finite")
        return a ** b
    if op == "call":
        name = e["name"].lower()
        functions = local_ctx.get("functions") or {}
        if name in functions:
            fn = functions[name]
            if len(e["args"]) != len(fn["params"]):
                raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects %d argument(s)" % (name, len(fn["params"])))
            vals = [eval_float_expr(a, local_ctx, opts) for a in e["args"]]
            if any(v is None for v in vals):
                return None
            sub_ctx = dict(local_ctx)
            sub_vars = dict(local_ctx.get("variables") or {})
            for p, v in zip(fn["params"], vals):
                sub_vars[p] = C(v)
            sub_ctx["variables"] = sub_vars
            return eval_float_expr(fn["body"], sub_ctx, opts)
        args = []
        for a in e["args"]:
            v = eval_float_expr(a, local_ctx, opts)
            if v is None:
                return None
            args.append(v)
        return float_call(e["name"], args, local_ctx)
    if op == "fact":
        a = eval_float_expr(e["arg"], local_ctx, opts)
        if a is None:
            return None
        return float_call("fact", [a], local_ctx)
    return None


# ---------------------------------------------------------------------------
# LaTeX to plain-source translation
# ---------------------------------------------------------------------------
LATEX_COMMAND_MAP = {
    "cdot": "*", "times": "*", "ast": "*", "div": "/",
    "pi": "pi", "tau": "tau", "varphi": "phi", "phi": "phi", "theta": "theta", "alpha": "alpha",
    "beta": "beta", "gamma": "gamma", "lambda": "lambda", "mu": "mu", "omega": "omega",
    "le": "<=", "leq": "<=", "ge": ">=", "geq": ">=", "ne": "!=", "neq": "!=",
    "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot", "sec": "sec", "csc": "csc",
    "arcsin": "asin", "arccos": "acos", "arctan": "atan",
    "sinh": "sinh", "cosh": "cosh", "tanh": "tanh",
    "ln": "ln", "log": "log", "exp": "exp", "lg": "lg", "det": "det", "gcd": "gcd",
    "min": "min", "max": "max", "infty": "infinity",
    "rightarrow": "->", "to": "->", "leftarrow": "<-", "pm": "+-", "mp": "-+",
    "approx": "approx", "equiv": "=",
}


def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _read_group(s: str, i: int):
    i = _skip_ws(s, i)
    if i >= len(s) or s[i] != "{":
        if i < len(s):
            return s[i], i + 1
        return "", i
    depth = 0
    start = i + 1
    j = i
    while j < len(s):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[start:j], j + 1
        j += 1
    raise CalcError(ERROR_CODES["UNBALANCED"], "Unbalanced braces in LaTeX input")


def _latex_read_scripts(s: str, i: int):
    lo = None
    hi = None
    n = len(s)
    while True:
        i = _skip_ws(s, i)
        if i < n and s[i] in "_^":
            which = s[i]
            i = _skip_ws(s, i + 1)
            if i < n and s[i] == "{":
                grp, i = _read_group(s, i)
            elif i < n:
                grp = s[i]
                i += 1
            else:
                grp = ""
            if which == "_":
                lo = grp
            else:
                hi = grp
        else:
            break
    return lo, hi, i


def _latex_convert(s: str) -> str:
    out = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\":
            m = re.match(r"\\([A-Za-z]+)", s[i:])
            if not m:
                # escaped punctuation such as \{ \} \% \,
                if i + 1 < n:
                    nxt = s[i + 1]
                    if nxt in "{}%$#&_":
                        out.append(nxt)
                    else:
                        out.append(" ")
                i += 2
                continue
            cmd = m.group(1)
            i += len(m.group(0))
            if cmd == "frac":
                a, i = _read_group(s, _skip_ws(s, i))
                b, i = _read_group(s, _skip_ws(s, i))
                out.append("((" + _latex_convert(a) + ")/(" + _latex_convert(b) + "))")
            elif cmd == "sqrt":
                idx = None
                j = _skip_ws(s, i)
                if j < n and s[j] == "[":
                    end = s.find("]", j)
                    if end < 0:
                        raise CalcError(ERROR_CODES["UNBALANCED"], "Unbalanced brackets in square root")
                    idx = s[j + 1:end]
                    i = _skip_ws(s, end + 1)
                a, i = _read_group(s, _skip_ws(s, i))
                if idx is not None:
                    out.append("nthroot((" + _latex_convert(a) + "), (" + _latex_convert(idx) + "))")
                else:
                    out.append("sqrt(" + _latex_convert(a) + ")")
            elif cmd == "binom":
                a, i = _read_group(s, _skip_ws(s, i))
                b, i = _read_group(s, _skip_ws(s, i))
                out.append("nCr((" + _latex_convert(a) + "), (" + _latex_convert(b) + "))")
            elif cmd in ("int", "iint", "iiint", "oint"):
                lo, hi, i = _latex_read_scripts(s, i)
                rest = s[i:]
                body = _latex_convert(rest)
                mm = re.search(r"d\s*([A-Za-z])\s*$", body)
                if mm:
                    var = mm.group(1)
                    integrand = body[:mm.start()]
                else:
                    var = "x"
                    integrand = body
                if lo is not None and hi is not None:
                    out.append("integrate((" + integrand + "), " + var + ", (" + _latex_convert(lo) + "), (" + _latex_convert(hi) + "))")
                else:
                    out.append("integrate((" + integrand + "), " + var + ")")
                i = n
            elif cmd in ("sum", "prod"):
                lo, hi, i = _latex_read_scripts(s, i)
                rest = s[i:]
                fn = "sum" if cmd == "sum" else "product"
                if lo and "=" in lo:
                    var, start = lo.split("=", 1)
                    out.append("%s((%s), %s, (%s), (%s))" % (fn, _latex_convert(rest), var.strip(), _latex_convert(start), _latex_convert(hi or "0")))
                else:
                    out.append("%s((%s), k, (0), (%s))" % (fn, _latex_convert(rest), _latex_convert(hi or "0")))
                i = n
            elif cmd == "begin":
                env, i = _read_group(s, _skip_ws(s, i))
                end_token = "\\end{" + env + "}"
                end_idx = s.find(end_token, i)
                body = s[i:end_idx] if end_idx >= 0 else s[i:]
                i = end_idx + len(end_token) if end_idx >= 0 else n
                if env in ("pmatrix", "bmatrix", "matrix", "vmatrix", "Bmatrix", "smallmatrix"):
                    rows = re.split(r"\\\\", body)
                    row_srcs = []
                    for row in rows:
                        if not row.strip():
                            continue
                        cells = row.split("&")
                        row_srcs.append("[" + ", ".join(_latex_convert(c) for c in cells) + "]")
                    out.append("[" + ", ".join(row_srcs) + "]")
                elif env == "cases":
                    rows = re.split(r"\\\\", body)
                    out.append("(" + ", ".join(_latex_convert(r) for r in rows if r.strip()) + ")")
                else:
                    out.append(_latex_convert(body))
            elif cmd in ("mathrm", "text", "operatorname", "mathbf", "mathit", "mathcal", "mathbb", "mathsf", "texttt"):
                a, i = _read_group(s, _skip_ws(s, i))
                if cmd == "operatorname":
                    out.append(a.strip())
                else:
                    out.append(_latex_convert(a))
            elif cmd in LATEX_COMMAND_MAP:
                out.append(LATEX_COMMAND_MAP[cmd])
            else:
                out.append(cmd)
        elif ch == "{":
            grp, i = _read_group(s, i)
            out.append("(" + _latex_convert(grp) + ")")
        elif ch == "}":
            i += 1
        elif ch == "^":
            i = _skip_ws(s, i + 1)
            if i < n and s[i] == "{":
                grp, i = _read_group(s, i)
                out.append("^(" + _latex_convert(grp) + ")")
            elif i < n:
                out.append("^" + s[i])
                i += 1
        elif ch == "_":
            i = _skip_ws(s, i + 1)
            if i < n and s[i] == "{":
                grp, i = _read_group(s, i)
                out.append("_(" + _latex_convert(grp) + ")")
            elif i < n:
                out.append("_" + s[i])
                i += 1
        elif ch == "&":
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def looks_like_latex(s: str) -> bool:
    t = s.strip()
    if t.startswith("$") or t.startswith("\\(") or t.startswith("\\["):
        return True
    if re.search(r"\\[A-Za-z]+", t):
        return True
    if re.search(r"\^\{|_\{", t):
        return True
    return False


def latex_to_source(src: str) -> str:
    s = src.strip()
    if s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
        s = s[2:-2]
    elif s.startswith("$") and s.endswith("$") and len(s) >= 2:
        s = s[1:-1]
    elif s.startswith("\\(") and s.endswith("\\)"):
        s = s[2:-2]
    elif s.startswith("\\[") and s.endswith("\\]"):
        s = s[2:-2]
    s = s.replace("\\left", "").replace("\\right", "")
    s = s.replace("\\,", " ").replace("\\;", " ").replace("\\!", " ").replace("\\quad", " ").replace("\\qquad", " ")
    m = re.match(
        r"^\s*\\frac\{(?:\\mathrm\{d\}|d)\s*(?:\^\s*\{?(\d+)\}?)?\}\{(?:\\mathrm\{d\}|d)\s*([A-Za-z])\s*(?:\^\s*\{?(\d+)\}?)?\}\s*(.*)$",
        s, re.S)
    if m:
        order = max(int(m.group(1) or 1), int(m.group(3) or 1))
        var = m.group(2)
        body = _latex_convert(m.group(4))
        body = _strip_outer_parens(body)
        return "diff((%s), %s)" % (body, var) if order == 1 else "diff((%s), %s, %d)" % (body, var, order)
    return _latex_convert(s)


def _strip_outer_parens(s: str) -> str:
    t = s.strip()
    while t.startswith("(") and t.endswith(")"):
        depth = 0
        ok = True
        for i, ch in enumerate(t):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i != len(t) - 1:
                    ok = False
                    break
        if not ok:
            break
        t = t[1:-1].strip()
    return t


# ---------------------------------------------------------------------------
# Tokenizer and parser for plain-text / Unicode mathematics
# ---------------------------------------------------------------------------
FUNCTION_NAMES = [
    "sin", "cos", "tan", "cot", "sec", "csc", "asin", "acos", "atan", "arcsin", "arccos", "arctan", "atan2",
    "sinh", "cosh", "tanh", "coth", "sech", "csch", "asinh", "acosh", "atanh", "arsinh", "arcosh", "artanh",
    "exp", "ln", "log", "lg", "log10", "log2", "sqrt", "cbrt", "nthroot", "root", "abs", "floor", "ceil", "round",
    "trunc", "sign", "sgn", "mod", "gcd", "lcm", "fact", "factorial", "nCr", "nPr", "comb", "perm", "min", "max",
    "re", "im", "arg", "conj", "cis", "polar", "rect", "mean", "average", "median", "mode", "stdev", "sd",
    "stdevp", "sdp", "variance", "var", "varp", "variancep", "sum", "prod", "product", "linreg", "normalpdf", "normalcdf",
    "binompdf", "binomcdf", "poissonpdf", "poissoncdf", "det", "inv", "inverse", "transpose", "rank", "trace",
    "eigenvalues", "eig", "solve_linear", "linsolve", "rref", "identity", "zeros", "dot", "cross", "norm",
    "diff", "derivative", "integrate", "integral", "limit", "series", "solve", "simplify", "expand", "factor",
    "partfrac", "apart", "partfractions", "partialfraction", "partialfractions", "partial_fraction", "partial_fractions",
    "substitute", "subs", "bin", "oct", "hex", "base", "and", "or", "xor", "not", "shl", "shr", "random",
    "randint", "deg", "degrees", "radians",
]
FUNCTION_SET = {n.lower() for n in FUNCTION_NAMES}
SYMBOLIC_FUNCTIONS = {"solve", "diff", "derivative", "integrate", "integral", "limit", "series",
                      "simplify", "expand", "factor", "partfrac", "apart", "partfractions", "partialfraction",
                      "partialfractions", "partial_fraction", "partial_fractions", "substitute", "subs",
                      "sum", "product", "prod"}

SUPERSCRIPT_MAP = {"\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4", "\u2075": "5",
                   "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9", "\u207a": "+", "\u207b": "-",
                   "\u207c": "=", "\u207d": "(", "\u207e": ")", "\u207f": "n", "\u2071": "i"}
SUBSCRIPT_MAP = {"\u2080": "0", "\u2081": "1", "\u2082": "2", "\u2083": "3", "\u2084": "4", "\u2085": "5",
                 "\u2086": "6", "\u2087": "7", "\u2088": "8", "\u2089": "9", "\u208a": "+", "\u208b": "-",
                 "\u208c": "=", "\u208d": "(", "\u208e": ")", "\u2093": "x", "\u2099": "n", "\u2090": "a",
                 "\u2091": "e", "\u2092": "o", "\u2095": "h", "\u2096": "k", "\u2097": "l", "\u2098": "m",
                 "\u209a": "p", "\u209b": "s", "\u209c": "t", "\u1d62": "i", "\u2c7c": "j"}


def normalize_unicode_input(src: str) -> str:
    out = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch in SUPERSCRIPT_MAP:
            buf = []
            while i < n and src[i] in SUPERSCRIPT_MAP:
                buf.append(SUPERSCRIPT_MAP[src[i]])
                i += 1
            out.append("^(" + "".join(buf) + ")")
            continue
        if ch in SUBSCRIPT_MAP:
            buf = []
            while i < n and src[i] in SUBSCRIPT_MAP:
                buf.append(SUBSCRIPT_MAP[src[i]])
                i += 1
            out.append("_(" + "".join(buf) + ")")
            continue
        if ch in "\u00d7\u00b7\u22c5\u2219":
            out.append("*"); i += 1; continue
        if ch == "\u00f7":
            out.append("/"); i += 1; continue
        if ch in "\u2212\u2013\u2014":
            out.append("-"); i += 1; continue
        if ch == "\u2264":
            out.append("<="); i += 1; continue
        if ch == "\u2265":
            out.append(">="); i += 1; continue
        if ch == "\u2260":
            out.append("!="); i += 1; continue
        if ch == "\u03c0":
            out.append("pi"); i += 1; continue
        if ch == "\u03c4":
            out.append("tau"); i += 1; continue
        if ch in "\u03c6\u03d5":
            out.append("phi"); i += 1; continue
        if ch == "\u221e":
            out.append(" infinity "); i += 1; continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse_base_literal(text: str):
    s = text.lower()
    try:
        if s.startswith("0x"):
            return Q(int(s, 16))
        if s.startswith("0b"):
            return Q(int(s, 2))
        if s.startswith("0o"):
            return Q(int(s, 8))
    except ValueError:
        raise CalcError(ERROR_CODES["SYNTAX"], "Invalid base literal: %s" % text)
    raise CalcError(ERROR_CODES["SYNTAX"], "Invalid base literal: %s" % text)


def from_decimal_string(s: str):
    try:
        return Q(Fraction(s.strip()))
    except (ValueError, ZeroDivisionError):
        raise CalcError(ERROR_CODES["SYNTAX"], "Invalid number: %s" % s)


def known_name_set(ctx):
    names = set(FUNCTION_NAMES)
    names.update(FUNCTION_NAMES)
    names.update(CONSTANTS.keys())
    names.update(k for k, v in CONSTANT_ALIASES.items() if v is not None)
    if ctx:
        names.update((ctx.get("variables") or {}).keys())
        names.update((ctx.get("functions") or {}).keys())
    names.update(n.lower() for n in FUNCTION_NAMES)
    return names


def tokenize(src: str, ctx):
    known = known_name_set(ctx)
    tokens = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            if ch == "0" and i + 1 < n and src[i + 1] in "xXbBoO":
                m = re.match(r"^0[xX][0-9a-fA-F]+|^0[bB][01]+|^0[oO][0-7]+", src[i:])
                if m:
                    tokens.append(("num", parse_base_literal(m.group(0))))
                    i += len(m.group(0))
                    continue
            m = re.match(r"^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", src[i:])
            if not m:
                raise CalcError(ERROR_CODES["SYNTAX"], "Invalid number at position %d" % i)
            tokens.append(("num", from_decimal_string(m.group(0))))
            i += len(m.group(0))
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            word = src[i:j]
            if word in known:
                tokens.append(("id", word))
                i = j
                continue
            matched = None
            for ln in range(len(word), 0, -1):
                prefix = word[:ln]
                if prefix in known:
                    matched = prefix
                    break
            if matched and len(matched) > 1:
                tokens.append(("id", matched))
                i += len(matched)
                continue
            if "_" in word:
                tokens.append(("id", word))
                i = j
                continue
            after = src[j:].lstrip()
            if len(word) > 1 and after.startswith("("):
                tokens.append(("id", word))
                i = j
                continue
            tokens.append(("id", word[0]))
            i += 1
            continue
        if ch == "\u221a":
            tokens.append(("op", "\u221a")); i += 1; continue
        if ch == "\u221b":
            tokens.append(("op", "\u221b")); i += 1; continue
        two = src[i:i + 2]
        if two == "**":
            tokens.append(("op", "^")); i += 2; continue
        if two in ("<=", ">=", "!=", "==", "<<", ">>"):
            tokens.append(("op", two)); i += 2; continue
        if ch in "+-*/^!%()[]{},;:":
            tokens.append(("op", ch)); i += 1; continue
        if ch in "=<>|&~\u00b0":
            tokens.append(("op", ch)); i += 1; continue
        if ch == "_":
            tokens.append(("op", "_")); i += 1; continue
        raise CalcError(ERROR_CODES["SYNTAX"], "Unexpected character '%s' at position %d" % (ch, i))
    tokens.append(("eof", ""))
    return tokens


class Parser:
    def __init__(self, tokens, ctx=None):
        self.tokens = tokens
        self.pos = 0
        self.ctx = ctx or {}
        self.stop_at_bar = 0

    def peek(self, k=0):
        idx = self.pos + k
        if idx >= len(self.tokens):
            return ("eof", "")
        return self.tokens[idx]

    def next(self):
        t = self.peek()
        self.pos += 1
        return t

    def is_op(self, v):
        t = self.peek()
        return t[0] == "op" and t[1] == v

    def eat_op(self, v):
        if self.is_op(v):
            self.pos += 1
            return True
        return False

    def expect_op(self, v):
        if not self.eat_op(v):
            t = self.peek()
            if t[0] == "eof":
                raise CalcError(ERROR_CODES["UNBALANCED"], "Expected '%s' but reached the end of the expression" % v)
            raise CalcError(ERROR_CODES["UNEXPECTED_TOKEN"], "Expected '%s' but found '%s'" % (v, t[1]))

    def parse(self):
        e = self.parse_relation()
        t = self.peek()
        if t[0] != "eof":
            if t[0] == "op" and t[1] == ")":
                raise CalcError(ERROR_CODES["UNBALANCED"], "Unbalanced parenthesis")
            raise CalcError(ERROR_CODES["UNEXPECTED_TOKEN"], "Unexpected token '%s'" % t[1])
        return e

    def parse_relation(self):
        left = self.parse_add()
        t = self.peek()
        if t[0] == "op" and t[1] in ("=", "==", "<", ">", "<=", ">=", "!="):
            self.pos += 1
            right = self.parse_add()
            if t[1] in ("=", "=="):
                return {"op": "eq", "left": left, "right": right}
            return {"op": "cmp", "name": t[1], "left": left, "right": right}
        return left

    def parse_add(self):
        left = self.parse_mul()
        while True:
            if self.is_op("+"):
                self.pos += 1
                right = self.parse_mul()
                if left.get("op") == "add":
                    left = {"op": "add", "args": left["args"] + [right]}
                else:
                    left = {"op": "add", "args": [left, right]}
            elif self.is_op("-"):
                self.pos += 1
                right = self.parse_mul()
                term = {"op": "mul", "args": [eqQ(-1), right]}
                if left.get("op") == "add":
                    left = {"op": "add", "args": left["args"] + [term]}
                else:
                    left = {"op": "add", "args": [left, term]}
            else:
                break
        return left

    def parse_mul(self):
        left_assoc = self.ctx.get("implicitMultiplication") == "left"

        def operand():
            return self.parse_unary() if left_assoc else self.parse_implicit()

        left = operand()
        while True:
            if self.is_op("*"):
                self.pos += 1
                right = operand()
                if left.get("op") == "mul":
                    left = {"op": "mul", "args": left["args"] + [right]}
                else:
                    left = {"op": "mul", "args": [left, right]}
            elif self.is_op("/"):
                self.pos += 1
                right = operand()
                left = {"op": "div", "args": [left, right]}
            elif left_assoc and self.starts_primary(self.peek()):
                right = self.parse_unary()
                if left.get("op") == "mul":
                    left = {"op": "mul", "args": left["args"] + [right]}
                else:
                    left = {"op": "mul", "args": [left, right]}
            elif self.peek()[0] == "id" and self.peek()[1] in ("mod", "nCr", "nPr", "ncr", "npr") and not (self.peek(1)[0] == "op" and self.peek(1)[1] == "("):
                op = self.next()[1]
                right = operand()
                name = "mod" if op.lower() == "mod" else ("nCr" if op.lower() == "ncr" else "nPr")
                left = {"op": "call", "name": name, "args": [left, right]}
            else:
                break
        return left

    def starts_primary(self, t):
        if not t:
            return False
        if t[0] == "num":
            return True
        if t[0] == "id":
            if t[1] in ("mod", "nCr", "nPr", "ncr", "npr"):
                return False
            return True
        if t[0] == "op" and t[1] in ("(", "[", "\u221a", "\u221b"):
            return True
        if t[0] == "op" and t[1] == "|" and not self.stop_at_bar:
            return True
        return False

    def parse_implicit(self):
        left = self.parse_unary()
        while self.starts_primary(self.peek()):
            right = self.parse_unary()
            if left.get("op") == "mul":
                left = {"op": "mul", "args": left["args"] + [right]}
            else:
                left = {"op": "mul", "args": [left, right]}
        return left

    def parse_unary(self):
        if self.is_op("-"):
            self.pos += 1
            return {"op": "mul", "args": [eqQ(-1), self.parse_unary()]}
        if self.is_op("+"):
            self.pos += 1
            return self.parse_unary()
        if self.is_op("\u221a"):
            self.pos += 1
            return {"op": "call", "name": "sqrt", "args": [self.parse_unary()]}
        if self.is_op("\u221b"):
            self.pos += 1
            return {"op": "call", "name": "cbrt", "args": [self.parse_unary()]}
        return self.parse_power()

    def parse_power(self):
        base = self.parse_postfix()
        if self.is_op("^"):
            self.pos += 1
            exp = self.parse_unary()
            return {"op": "pow", "base": base, "exp": exp}
        return base

    def parse_postfix(self):
        e = self.parse_primary()
        while True:
            if self.is_op("!"):
                self.pos += 1
                e = {"op": "fact", "arg": e}
            elif self.is_op("%"):
                self.pos += 1
                e = {"op": "mul", "args": [e, eqQ(1, 100)]}
            elif self.is_op("\u00b0"):
                self.pos += 1
                e = {"op": "call", "name": "deg", "args": [e]}
            else:
                break
        return e

    def parse_args(self):
        self.expect_op("(")
        args = []
        if self.eat_op(")"):
            return args
        while True:
            args.append(self.parse_relation())
            if self.eat_op(","):
                continue
            self.expect_op(")")
            break
        return args

    def parse_primary(self):
        t = self.peek()
        if t[0] == "num":
            self.pos += 1
            q = t[1]
            return {"op": "q", "n": q[1].numerator, "d": q[1].denominator}
        if t[0] == "id":
            self.pos += 1
            name = t[1]
            lower = name.lower()
            is_local_fn = name in (self.ctx.get("functions") or {})
            is_local_var = name in (self.ctx.get("variables") or {})
            is_const = is_constant_name(name) and not is_local_var
            is_fn = lower in FUNCTION_SET or is_local_fn
            if self.is_op("("):
                if not is_fn and not is_const and not is_local_var:
                    args = self.parse_args()
                    return {"op": "call", "name": name, "args": args}
                if is_fn:
                    args = self.parse_args()
                    return {"op": "call", "name": name, "args": args}
                args = self.parse_args()
                base = {"op": "const", "name": canonical_constant(name)} if is_const else {"op": "var", "name": name}
                if not args:
                    return base
                return {"op": "mul", "args": [base] + args}
            if is_fn:
                arg = self.parse_unary()
                return {"op": "call", "name": name, "args": [arg]}
            if is_local_var:
                return {"op": "var", "name": name}
            if is_const:
                return {"op": "const", "name": canonical_constant(name)}
            return {"op": "var", "name": name}
        if self.is_op("("):
            self.pos += 1
            e = self.parse_relation()
            self.expect_op(")")
            return e
        if self.is_op("["):
            return self.parse_bracket()
        if self.is_op("|"):
            self.pos += 1
            self.stop_at_bar += 1
            e = self.parse_relation()
            self.stop_at_bar -= 1
            if not self.is_op("|"):
                if self.peek()[0] == "eof":
                    raise CalcError(ERROR_CODES["UNBALANCED"], "Unbalanced absolute-value bars")
                raise CalcError(ERROR_CODES["UNEXPECTED_TOKEN"], "Expected '|' but found '%s'" % self.peek()[1])
            self.pos += 1
            return {"op": "call", "name": "abs", "args": [e]}
        if t[0] == "eof":
            raise CalcError(ERROR_CODES["SYNTAX"], "Unexpected end of expression")
        raise CalcError(ERROR_CODES["UNEXPECTED_TOKEN"], "Unexpected token '%s'" % t[1])

    def parse_bracket(self):
        self.expect_op("[")
        if self.eat_op("]"):
            return {"op": "vector", "items": []}
        rows = []
        row = []
        while True:
            item = self.parse_relation()
            row.append(item)
            if self.eat_op(","):
                if self.is_op("]"):
                    self.pos += 1
                    break
                continue
            if self.eat_op(";"):
                rows.append(row)
                row = []
                continue
            self.expect_op("]")
            break
        rows.append(row)
        if len(rows) == 1:
            items = rows[0]
            if items and all(x.get("op") == "vector" for x in items) and all(len(x["items"]) == len(items[0]["items"]) for x in items):
                return {"op": "matrix", "rows": [x["items"] for x in items]}
            return {"op": "vector", "items": items}
        width = len(rows[0])
        for r in rows:
            if len(r) != width:
                raise CalcError(ERROR_CODES["DIMENSION"], "Matrix rows must have the same number of entries")
        return {"op": "matrix", "rows": rows}


def split_top_level(src: str, separators: str):
    out = []
    depth = 0
    cur = []
    for ch in src:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if depth == 0 and ch in separators:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return out


def preprocess_special(src: str) -> str:
    s = src.strip()
    if s.startswith("\u222b"):
        rest = s[1:].strip()
        lower = None
        upper = None

        def read_script(prefix, rest_in):
            if not rest_in.startswith(prefix):
                return None, rest_in
            r = rest_in[len(prefix):].strip()
            if r.startswith("{"):
                end = r.find("}")
                if end < 0:
                    raise CalcError(ERROR_CODES["UNBALANCED"], "Unbalanced braces in integral bounds")
                return r[1:end], r[end + 1:].strip()
            if r.startswith("("):
                depth = 0
                end = -1
                for idx, ch in enumerate(r):
                    if ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                        if depth == 0:
                            end = idx
                            break
                if end < 0:
                    raise CalcError(ERROR_CODES["UNBALANCED"], "Unbalanced parenthesis in integral bounds")
                return r[1:end], r[end + 1:].strip()
            m = re.match(r"^[^\s^]+", r)
            if not m:
                return None, rest_in
            return m.group(0), r[len(m.group(0)):].strip()

        lower, rest = read_script("_", rest)
        upper, rest = read_script("^", rest)
        m = re.match(r"^([\s\S]+?)\s*d\s*([A-Za-z])\s*$", rest)
        if not m:
            if lower is None and upper is None:
                return "integrate(%s)" % rest
            raise CalcError(ERROR_CODES["SYNTAX"], "Could not read the integration variable; write it as dx at the end")
        body = _strip_outer_parens(m.group(1))
        var = m.group(2)
        if lower is not None and upper is not None:
            return "integrate((%s), %s, (%s), (%s))" % (body, var, _strip_outer_parens(lower), _strip_outer_parens(upper))
        return "integrate((%s), %s)" % (body, var)
    if s.startswith("\u2211") or s.startswith("\u220f"):
        is_sum = s.startswith("\u2211")
        rest = s[1:].strip()
        lower = None
        upper = None

        def read_script2(prefix, rest_in):
            if not rest_in.startswith(prefix):
                return None, rest_in
            r = rest_in[len(prefix):].strip()
            if r.startswith("{"):
                end = r.find("}")
                if end < 0:
                    raise CalcError(ERROR_CODES["UNBALANCED"], "Unbalanced braces")
                return r[1:end], r[end + 1:].strip()
            m = re.match(r"^[^\s^]+", r)
            if not m:
                return None, rest_in
            return m.group(0), r[len(m.group(0)):].strip()

        lower, rest = read_script2("_", rest)
        upper, rest = read_script2("^", rest)
        if lower and "=" in lower:
            idx = lower.index("=")
            var = lower[:idx].strip()
            start = lower[idx + 1:].strip()
            fn = "sum" if is_sum else "product"
            return "%s((%s), %s, (%s), (%s))" % (fn, rest, var, start, upper or "infinity")
        raise CalcError(ERROR_CODES["SYNTAX"], "Expected a lower bound such as k=1")
    dm = re.match(r"^(?:d|\u2202)\s*(?:\^\s*(\d+))?\s*/\s*(?:d|\u2202)\s*([A-Za-z])(?:\s*\^\s*(\d+))?\s*([\s\S]+)$", s)
    if dm:
        order = max(int(dm.group(1) or 1), int(dm.group(3) or 1))
        var = dm.group(2)
        body = _strip_outer_parens(dm.group(4))
        return "diff((%s), %s)" % (body, var) if order == 1 else "diff((%s), %s, %d)" % (body, var, order)
    return s


def parse_plain(src: str, ctx=None):
    prepared = preprocess_special(normalize_unicode_input(src))
    prepared = re.sub(r"\b(sin|cos|tan|cot|sec|csc|ln|log|log2|log10)\^\((\d+)\)\(([^()]*)\)", r"(\1(\3))^(\2)", prepared)
    tokens = tokenize(prepared, ctx or {})
    return Parser(tokens, ctx or {}).parse()


def parse_source_to_expr(src: str, ctx):
    s = str(src or "").strip()
    if not s:
        raise CalcError(ERROR_CODES["SYNTAX"], "Empty expression")
    if looks_like_latex(s):
        plain = latex_to_source(s)
        return parse_plain(plain, ctx)
    return parse_plain(s, ctx)


# ---------------------------------------------------------------------------
# Trigonometry helpers
# ---------------------------------------------------------------------------
def trig_exact_degrees(kind: str, deg: Fraction):
    r = deg / 180
    return trig_exact(kind, r)


def trig_value(kind: str, v, ctx):
    k = v[0]
    if k == "q":
        if ctx["angleMode"] == "deg":
            exact = trig_exact_degrees(kind, v[1])
            if exact is not None:
                return value_from_expr(exact)
            return F(float_call(kind, [to_complex_float(v)], ctx).real)
        if ctx["angleMode"] == "grad":
            deg = v[1] * Fraction(9, 10)
            exact = trig_exact_degrees(kind, deg)
            if exact is not None:
                return value_from_expr(exact)
            return F(float_call(kind, [to_complex_float(v)], ctx).real)
        return F(float_call(kind, [to_complex_float(v)], ctx).real)
    if k == "f":
        return C(float_call(kind, [complex(v[1], 0)], ctx))
    if k == "s":
        if ctx["angleMode"] == "rad":
            r = pi_multiple(v[1])
            if r is not None:
                exact = trig_exact(kind, r)
                if exact is not None:
                    return value_from_expr(exact)
            return S(simplify_call(kind, [v[1]]))
        num = eval_float_expr(v[1], ctx, None)
        if num is None:
            return S(simplify_call(kind, [v[1]]))
        return C(float_call(kind, [num], ctx))
    if k in ("g", "c"):
        return C(float_call(kind, [to_complex_float(v)], ctx))
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "%s expects a number" % kind)


def angle_from_degrees(deg: Fraction, ctx):
    if ctx["angleMode"] == "deg":
        return ("q", Fraction(deg))
    if ctx["angleMode"] == "grad":
        return ("q", Fraction(deg) * Fraction(10, 9))
    return value_from_expr(simplify_mul([{"op": "q", "n": deg.numerator, "d": deg.denominator * 180}, {"op": "const", "name": "pi"}]))


def inverse_trig_value(kind: str, v, ctx):
    def neg(x):
        return {"op": "mul", "args": [eqQ(-1), x]}

    s2 = simplify_expr({"op": "div", "args": [{"op": "call", "name": "sqrt", "args": [eqQ(2)]}, eqQ(2)]})
    s3 = simplify_expr({"op": "div", "args": [{"op": "call", "name": "sqrt", "args": [eqQ(3)]}, eqQ(2)]})
    s3o3 = simplify_expr({"op": "div", "args": [{"op": "call", "name": "sqrt", "args": [eqQ(3)]}, eqQ(3)]})
    s3v = simplify_expr({"op": "call", "name": "sqrt", "args": [eqQ(3)]})
    candidates = []

    def add(expr, deg):
        e = simplify_expr(expr)
        if deg != 0:
            candidates.append((e, deg))
            candidates.append((simplify_expr(neg(e)), -deg))
        else:
            candidates.append((e, 0))

    if kind in ("asin", "arcsin"):
        add(eqQ(1, 2), 30); add(s2, 45); add(s3, 60); add(eqQ(1), 90); add(eqQ(0), 0)
    elif kind in ("acos", "arccos"):
        add(eqQ(1), 0); add(s3, 30); add(s2, 45); add(eqQ(1, 2), 60); add(eqQ(0), 90)
        add(eqQ(-1), 180); add(eqQ(-1, 2), 120)
    elif kind in ("atan", "arctan"):
        add(eqQ(0), 0); add(s3o3, 30); add(eqQ(1), 45); add(s3v, 60)
    target_key = None
    if v[0] == "s":
        target_key = expr_to_key(simplify_expr(v[1]))
    elif v[0] == "q":
        target_key = expr_to_key({"op": "q", "n": v[1].numerator, "d": v[1].denominator})
    if target_key is not None:
        for expr, deg in candidates:
            if expr_to_key(expr) == target_key:
                return angle_from_degrees(Fraction(deg), ctx)
    if v[0] in ("q", "f"):
        return C(float_call(kind, [to_complex_float(v)], ctx))
    if v[0] in ("g", "c"):
        return C(float_call(kind, [to_complex_float(v)], ctx))
    return S({"op": "call", "name": kind, "args": [num_to_expr(v)]})


# ---------------------------------------------------------------------------
# Statistics helpers
# ---------------------------------------------------------------------------
def collect_numbers(args):
    items = args
    if len(args) == 1 and args[0][0] in ("v", "m"):
        items = args[0][1] if args[0][0] == "v" else [x for row in args[0][1] for x in row]
    out = []
    for it in items:
        if it[0] in ("q", "f"):
            out.append(it)
        elif it[0] == "g" and it[2] == 0:
            out.append(("q", it[1]))
        elif it[0] == "c" and it[1].imag == 0:
            out.append(("f", it[1].real))
        else:
            raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Statistics functions expect real numbers")
    return out


def compare_real_values(a, b):
    ca, cb = to_complex_float(a).real, to_complex_float(b).real
    return -1 if ca < cb else (1 if ca > cb else 0)


def stat_sum(items):
    acc = Qzero()
    for x in items:
        acc = add_v(acc, x)
    return acc


def stat_variance(items, sample: bool):
    n = len(items)
    if sample and n < 2:
        raise CalcError(ERROR_CODES["DOMAIN"], "Sample variance needs at least two values")
    if n == 0:
        raise CalcError(ERROR_CODES["DOMAIN"], "Empty data set")
    mean = div_v(stat_sum(items), Qint(n))
    acc = Qzero()
    for x in items:
        d = sub_v(x, mean)
        acc = add_v(acc, mul_v(d, d))
    return div_v(acc, Qint(n - 1 if sample else n))


def stats_distribution(name, nums):
    x = scalar_to_float(nums[0])
    mu = scalar_to_float(nums[1]) if len(nums) > 1 else 0.0
    sigma = scalar_to_float(nums[2]) if len(nums) > 2 else 1.0
    if sigma <= 0:
        raise CalcError(ERROR_CODES["DOMAIN"], "Standard deviation must be positive")
    if name == "normalpdf":
        z = (x - mu) / sigma
        return F(math.exp(-0.5 * z * z) / (sigma * math.sqrt(2 * math.pi)))
    z = (x - mu) / (sigma * math.sqrt(2))
    return F(0.5 * (1 + erf_approx(z)))


def distribution_value(name, args, ctx):
    floats = [scalar_to_float(a) for a in args]
    if name in ("binompdf", "binomcdf"):
        k, n_f, p_f = floats[0], floats[1], floats[2]
        n = int(round(n_f))
        k_int = int(round(k))
        if not float(k).is_integer() or k_int < 0 or k_int > n:
            return F(0.0)

        def comb(nn, kk):
            r = 1.0
            for i in range(1, kk + 1):
                r = r * (nn - kk + i) / i
            return r

        def pmf(kk):
            return comb(n, kk) * (p_f ** kk) * ((1 - p_f) ** (n - kk))

        if name == "binompdf":
            return F(pmf(k_int))
        acc = 0.0
        for i in range(0, k_int + 1):
            acc += pmf(i)
        return F(acc)
    if name in ("poissonpdf", "poissoncdf"):
        k, lam = floats[0], floats[1]
        k_int = int(round(k))
        if k_int < 0:
            return F(0.0)

        def term(i):
            return math.exp(i * math.log(lam) - lam - log_factorial(i)) if lam > 0 else (1.0 if i == 0 else 0.0)

        if name == "poissonpdf":
            return F(term(k_int))
        return F(sum(term(i) for i in range(0, k_int + 1)))
    raise CalcError(ERROR_CODES["UNKNOWN_FUNCTION"], "Unknown function: %s" % name)


def log_factorial(n: int) -> float:
    r = 0.0
    for i in range(2, n + 1):
        r += math.log(i)
    return r


def stats_value(name: str, args, ctx):
    if name == "linreg":
        if len(args) != 2:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "linreg expects two lists of values")
        xs = collect_numbers([args[0]])
        ys = collect_numbers([args[1]])
        if len(xs) != len(ys) or len(xs) < 2:
            raise CalcError(ERROR_CODES["DOMAIN"], "linreg expects two lists of equal length (at least two points)")
        m = len(xs)
        sx = sy = sxx = sxy = Qzero()
        for i in range(m):
            sx = add_v(sx, xs[i])
            sy = add_v(sy, ys[i])
            sxx = add_v(sxx, mul_v(xs[i], xs[i]))
            sxy = add_v(sxy, mul_v(xs[i], ys[i]))
        denom = sub_v(mul_v(Qint(m), sxx), mul_v(sx, sx))
        if is_zero_val(denom):
            raise CalcError(ERROR_CODES["DOMAIN"], "All x values are identical; the regression line is undefined")
        slope = div_v(sub_v(mul_v(Qint(m), sxy), mul_v(sx, sy)), denom)
        intercept = div_v(sub_v(sy, mul_v(slope, sx)), Qint(m))
        return ("v", [slope, intercept])
    if name in ("normalpdf", "normalcdf", "binompdf", "binomcdf", "poissonpdf", "poissoncdf"):
        nums = []
        for a in args:
            if a[0] not in ("q", "f"):
                raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "%s expects numbers" % name)
            nums.append(a)
        if name in ("normalpdf", "normalcdf"):
            return stats_distribution(name, nums)
        return distribution_value(name, nums, ctx)
    items = collect_numbers(args)
    n = len(items)
    if name == "sum":
        return stat_sum(items)
    if name in ("prod", "product"):
        acc = Qone()
        for x in items:
            acc = mul_v(acc, x)
        return acc
    if name in ("mean", "average"):
        if n == 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Empty data set")
        return div_v(stat_sum(items), Qint(n))
    if name == "median":
        if n == 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Empty data set")
        sorted_items = sorted(items, key=lambda x: to_complex_float(x).real)
        mid = n // 2
        if n % 2 == 1:
            return sorted_items[mid]
        return div_v(add_v(sorted_items[mid - 1], sorted_items[mid]), Qint(2))
    if name == "mode":
        if n == 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Empty data set")
        counts = {}
        vals = {}
        for x in items:
            key = ("%d/%d" % (x[1].numerator, x[1].denominator)) if x[0] == "q" else repr(x[1])
            counts[key] = counts.get(key, 0) + 1
            vals[key] = x
        mx = max(counts.values())
        modes = [vals[k] for k, c in counts.items() if c == mx]
        modes.sort(key=lambda x: to_complex_float(x).real)
        return modes[0] if len(modes) == 1 else ("v", modes)
    if name in ("variance", "var"):
        return stat_variance(items, True)
    if name == "varp":
        return stat_variance(items, False)
    if name in ("stdev", "sd"):
        return root_v(stat_variance(items, True), Qint(2), ctx)
    if name in ("stdevp", "sdp"):
        return root_v(stat_variance(items, False), Qint(2), ctx)
    raise CalcError(ERROR_CODES["UNKNOWN_FUNCTION"], "Unknown function: %s" % name)


# ---------------------------------------------------------------------------
# Matrices and vectors
# ---------------------------------------------------------------------------
def matrix_shape(rows):
    n = len(rows)
    m = len(rows[0]) if n else 0
    for r in rows:
        if len(r) != m:
            raise CalcError(ERROR_CODES["DIMENSION"], "Matrix rows must have the same number of entries")
    return n, m


def require_matrix(v):
    if v[0] != "m":
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Expected a matrix")
    return v[1]


def identity_matrix(n: int):
    return ("m", [[Qone() if i == j else Qzero() for j in range(n)] for i in range(n)])


def matrix_transpose(a):
    rows = require_matrix(a)
    n, m = matrix_shape(rows)
    return ("m", [[rows[i][j] for i in range(n)] for j in range(m)])


def matrix_trace(a):
    rows = require_matrix(a)
    n, m = matrix_shape(rows)
    if n != m:
        raise CalcError(ERROR_CODES["DIMENSION"], "Trace requires a square matrix")
    acc = Qzero()
    for i in range(n):
        acc = add_v(acc, rows[i][i])
    return acc


def matrix_det(a):
    rows = [r[:] for r in require_matrix(a)]
    n, m = matrix_shape(rows)
    if n != m:
        raise CalcError(ERROR_CODES["DIMENSION"], "Determinant requires a square matrix")
    sign = 1
    det = Qone()
    for col in range(n):
        pivot = -1
        for r in range(col, n):
            if not is_zero_val(rows[r][col]):
                pivot = r
                break
        if pivot < 0:
            return Qzero()
        if pivot != col:
            rows[pivot], rows[col] = rows[col], rows[pivot]
            sign = -sign
        pv = rows[col][col]
        det = mul_v(det, pv)
        for r in range(col + 1, n):
            if is_zero_val(rows[r][col]):
                continue
            factor = div_v(rows[r][col], pv)
            for c in range(col, n):
                rows[r][c] = sub_v(rows[r][c], mul_v(factor, rows[col][c]))
    return neg_v(det) if sign < 0 else det


def matrix_rref(a):
    rows = [r[:] for r in require_matrix(a)]
    n, m = matrix_shape(rows)
    lead = 0
    r = 0
    while r < n and lead < m:
        i = r
        while i < n and is_zero_val(rows[i][lead]):
            i += 1
        if i == n:
            lead += 1
            continue
        rows[i], rows[r] = rows[r], rows[i]
        lv = rows[r][lead]
        for c in range(m):
            rows[r][c] = div_v(rows[r][c], lv)
        for i2 in range(n):
            if i2 == r:
                continue
            f = rows[i2][lead]
            if is_zero_val(f):
                continue
            for c in range(m):
                rows[i2][c] = sub_v(rows[i2][c], mul_v(f, rows[r][c]))
        lead += 1
        r += 1
    return ("m", rows)


def matrix_rank(a):
    rows = [r[:] for r in require_matrix(a)]
    n, m = matrix_shape(rows)
    rank = 0
    col = 0
    while rank < n and col < m:
        pivot = -1
        for r in range(rank, n):
            if not is_zero_val(rows[r][col]):
                pivot = r
                break
        if pivot < 0:
            col += 1
            continue
        rows[pivot], rows[rank] = rows[rank], rows[pivot]
        pv = rows[rank][col]
        for r in range(rank + 1, n):
            if is_zero_val(rows[r][col]):
                continue
            f = div_v(rows[r][col], pv)
            for c in range(col, m):
                rows[r][c] = sub_v(rows[r][c], mul_v(f, rows[rank][c]))
        rank += 1
        col += 1
    return Qint(rank)


def matrix_inverse(a):
    rows = require_matrix(a)
    n, m = matrix_shape(rows)
    if n != m:
        raise CalcError(ERROR_CODES["DIMENSION"], "Inverse requires a square matrix")
    aug = [rows[i][:] + [Qone() if i == j else Qzero() for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot = -1
        for r in range(col, n):
            if not is_zero_val(aug[r][col]):
                pivot = r
                break
        if pivot < 0:
            raise CalcError(ERROR_CODES["SINGULAR_MATRIX"], "Matrix is singular and has no inverse")
        if pivot != col:
            aug[pivot], aug[col] = aug[col], aug[pivot]
        pv = aug[col][col]
        for c in range(2 * n):
            aug[col][c] = div_v(aug[col][c], pv)
        for r in range(n):
            if r == col:
                continue
            f = aug[r][col]
            if is_zero_val(f):
                continue
            for c in range(2 * n):
                aug[r][c] = sub_v(aug[r][c], mul_v(f, aug[col][c]))
    return ("m", [row[n:] for row in aug])


def solve_linear_system(A, b):
    rows = [r[:] for r in require_matrix(A)]
    n, m = matrix_shape(rows)
    if n != m:
        raise CalcError(ERROR_CODES["DIMENSION"], "Linear system requires a square coefficient matrix")
    if b[0] == "v":
        rhs = b[1]
    elif b[0] == "m":
        rhs = [r[0] for r in b[1]]
    else:
        rhs = None
    if rhs is None or len(rhs) != n:
        raise CalcError(ERROR_CODES["DIMENSION"], "Right-hand side has the wrong length")
    aug = [rows[i][:] + [rhs[i]] for i in range(n)]
    for col in range(n):
        pivot = -1
        for r in range(col, n):
            if not is_zero_val(aug[r][col]):
                pivot = r
                break
        if pivot < 0:
            all_zero = True
            for r in range(n):
                zero_row = all(is_zero_val(aug[r][c]) for c in range(n))
                if zero_row and not is_zero_val(aug[r][n]):
                    all_zero = False
                    break
            if all_zero:
                raise CalcError(ERROR_CODES["INFINITE_SOLUTIONS"], "The system has infinitely many solutions")
            raise CalcError(ERROR_CODES["NO_SOLUTION"], "The system has no solution")
        if pivot != col:
            aug[pivot], aug[col] = aug[col], aug[pivot]
        pv = aug[col][col]
        for c in range(n + 1):
            aug[col][c] = div_v(aug[col][c], pv)
        for r in range(n):
            if r == col:
                continue
            f = aug[r][col]
            if is_zero_val(f):
                continue
            for c in range(n + 1):
                aug[r][c] = sub_v(aug[r][c], mul_v(f, aug[col][c]))
    return ("v", [aug[i][n] for i in range(n)])


def poly_roots_complex(coeffs):
    n = len(coeffs) - 1
    lead = coeffs[0]
    a = [c / lead for c in coeffs]
    if n == 1:
        return [complex(-a[1], 0)]
    if n <= 0:
        return []

    def eval_p(z):
        acc = 0j
        for c in a:
            acc = acc * z + c
        return acc

    roots = [cmath.rect(1.0, 2 * math.pi * k / n + 0.4) for k in range(n)]
    R = 1 + max(abs(c) for c in a[1:])
    for _ in range(200):
        max_delta = 0.0
        for i in range(n):
            denom = 1 + 0j
            for j in range(n):
                if j != i:
                    denom *= (roots[i] - roots[j])
            if abs(denom) < 1e-300:
                denom = 1e-300
            delta = eval_p(roots[i]) / denom
            roots[i] -= delta
            max_delta = max(max_delta, abs(delta))
        if max_delta < 1e-13 * max(1.0, R):
            break
    return roots


def mat_mul_c(A, B):
    n = len(A)
    return [[sum((A[i][k] * B[k][j] for k in range(n)), 0j) for j in range(n)] for i in range(n)]


def eigenvalues_value(a):
    rows = require_matrix(a)
    n, m = matrix_shape(rows)
    if n != m:
        raise CalcError(ERROR_CODES["DIMENSION"], "Eigenvalues require a square matrix")
    if n == 1:
        return ("v", [rows[0][0]])
    if n == 2:
        tr = add_v(rows[0][0], rows[1][1])
        det = sub_v(mul_v(rows[0][0], rows[1][1]), mul_v(rows[0][1], rows[1][0]))
        disc = sub_v(mul_v(tr, tr), mul_v(Qint(4), det))
        sq = root_v(disc, Qint(2), {"complex": True})
        two = Qint(2)
        l1 = div_v(add_v(tr, sq), two)
        l2 = div_v(sub_v(tr, sq), two)
        return ("v", sort_values([l1, l2]))
    A = [[to_complex_float(x) for x in r] for r in rows]
    c = []
    prev_B = None
    for k in range(1, n + 1):
        AB = mat_mul_c(A, prev_B) if prev_B is not None else A
        tr = sum((AB[i][i] for i in range(n)), 0j)
        ck = -tr / k
        c.append(ck)
        prev_B = [[AB[i][j] + (ck if i == j else 0) for j in range(n)] for i in range(n)]
    coeffs = [1.0 + 0j] + [ck.real for ck in c]
    roots = poly_roots_complex(coeffs)
    return ("v", [C(z) for z in roots])


def sort_values(items):
    def key(v):
        z = to_complex_float(v)
        return (z.real, z.imag)
    return sorted(items, key=key)


# ---------------------------------------------------------------------------
# Roots, powers and expression evaluation
# ---------------------------------------------------------------------------
def num_to_expr(v):
    k = v[0]
    if k == "q":
        return qval_to_expr(v[1])
    if k == "f":
        return {"op": "f", "v": v[1]}
    if k == "g":
        re = qval_to_expr(v[1])
        im = qval_to_expr(v[2])
        i = {"op": "const", "name": "i"}
        if v[2] == 0:
            return re
        if v[1] == 0:
            return {"op": "mul", "args": [im, i]}
        return {"op": "add", "args": [re, {"op": "mul", "args": [im, i]}]}
    if k == "c":
        z = v[1]
        re = {"op": "f", "v": z.real}
        im = {"op": "f", "v": z.imag}
        i = {"op": "const", "name": "i"}
        if z.imag == 0:
            return re
        if z.real == 0:
            return {"op": "mul", "args": [im, i]}
        return {"op": "add", "args": [re, {"op": "mul", "args": [im, i]}]}
    if k == "s":
        return v[1]
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Expected a number")


def value_from_expr(e):
    s = simplify_expr(e)
    if s.get("op") == "q":
        return ("q", Fraction(s["n"], s["d"]))
    if s.get("op") == "f":
        return F(s["v"])
    return S(s)


def _extract_square(val: int):
    out, rest, tmp = 1, 1, val
    p = 2
    while p * p <= tmp and p < 100000:
        if tmp % p == 0:
            count = 0
            while tmp % p == 0:
                tmp //= p
                count += 1
            out *= p ** (count // 2)
            if count % 2 == 1:
                rest *= p
        p += 1 if p == 2 else 2
    if tmp > 1:
        rest *= tmp
    return out, rest


def root_exact_q(q: Fraction, n: int, ctx):
    if q == 0:
        return Qzero()
    if n == 1:
        return ("q", q)
    if q < 0:
        if n % 2 == 1:
            return neg_v(root_exact_q(-q, n, ctx))
        if not ctx["complex"]:
            raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Even root of a negative number requires complex mode")
        if n == 2:
            mag = root_exact_q(-q, 2, ctx)
            if mag[0] == "q":
                return ("g", Fraction(0), mag[1])
            return value_from_expr(simplify_mul([{"op": "const", "name": "i"}, num_to_expr(mag)]))
        return C(complex(float(q), 0) ** complex(1.0 / n, 0))
    if n == 2:
        rn = math.isqrt(q.numerator)
        rd = math.isqrt(q.denominator)
        if rn * rn == q.numerator and rd * rd == q.denominator:
            return ("q", Fraction(rn, rd))
        on, rn2 = _extract_square(q.numerator)
        od, rd2 = _extract_square(q.denominator)
        if rn2 == 1 and rd2 == 1:
            return ("q", Fraction(on, od))
        coeff = Fraction(on, od * rd2)
        rad = eqQ(rn2 * rd2, 1)
        rad_expr = simplify_call("sqrt", [rad])
        if coeff.numerator == 1 and coeff.denominator == 1:
            return value_from_expr(rad_expr)
        return value_from_expr(simplify_mul([qval_to_expr(coeff), rad_expr]))
    rn = perfect_root_b(q.numerator, n)
    rd = perfect_root_b(q.denominator, n)
    if rn is not None and rd is not None:
        return ("q", Fraction(rn, rd))
    return value_from_expr({"op": "call", "name": "nthroot", "args": [qval_to_expr(q), {"op": "q", "n": n, "d": 1}]})


def root_v(a, n_val, ctx):
    if n_val[0] == "q":
        nq = n_val[1]
    elif n_val[0] == "f" and float(n_val[1]).is_integer():
        nq = Fraction(int(n_val[1]), 1)
    else:
        nq = None
    if nq is None or nq.denominator != 1 or nq.numerator <= 0:
        raise CalcError(ERROR_CODES["DOMAIN"], "Root index must be a positive integer")
    n = nq.numerator
    k = a[0]
    if k == "q":
        return root_exact_q(a[1], n, ctx)
    if k == "f":
        if n == 2:
            if a[1] >= 0:
                return F(math.sqrt(a[1]))
            if not ctx["complex"]:
                raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Square root of a negative number requires complex mode")
            return C(complex(0, math.sqrt(-a[1])))
        if a[1] >= 0 or n % 2 == 1:
            r = -((-a[1]) ** (1.0 / n)) if a[1] < 0 else a[1] ** (1.0 / n)
            return F(r)
        if not ctx["complex"]:
            raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Even root of a negative number requires complex mode")
        return C(complex(a[1], 0) ** complex(1.0 / n, 0))
    if k in ("g", "c"):
        z = to_complex_float(a)
        return C(cmath.sqrt(z) if n == 2 else z ** complex(1.0 / n, 0))
    if k == "s":
        if n == 2:
            return value_from_expr(simplify_call("sqrt", [a[1]]))
        return value_from_expr({"op": "call", "name": "nthroot", "args": [a[1], {"op": "q", "n": n, "d": 1}]})
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Cannot take a root of this value")


def matrix_binary(op: str, a, b, ctx):
    if op in ("add", "sub"):
        fn = add_v if op == "add" else sub_v
        if a[0] == "m" and b[0] == "m":
            n, m = matrix_shape(a[1])
            n2, m2 = matrix_shape(b[1])
            if n != n2 or m != m2:
                raise CalcError(ERROR_CODES["DIMENSION"], "Matrix dimensions do not match")
            return ("m", [[fn(a[1][i][j], b[1][i][j]) for j in range(m)] for i in range(n)])
        if a[0] == "v" and b[0] == "v":
            if len(a[1]) != len(b[1]):
                raise CalcError(ERROR_CODES["DIMENSION"], "Vector dimensions do not match")
            return ("v", [fn(x, y) for x, y in zip(a[1], b[1])])
        raise CalcError(ERROR_CODES["DIMENSION"], "Cannot add these values")
    if op == "div":
        if a[0] == "m" and is_scalar(b):
            return ("m", [[div_v(x, b) for x in r] for r in a[1]])
        if a[0] == "v" and is_scalar(b):
            return ("v", [div_v(x, b) for x in a[1]])
        raise CalcError(ERROR_CODES["DIMENSION"], "Cannot divide these values")
    if op == "mul":
        if is_scalar(a) and is_scalar(b):
            return mul_v(a, b)
        if a[0] in ("m", "v") and is_scalar(b):
            if a[0] == "m":
                return ("m", [[mul_v(x, b) for x in r] for r in a[1]])
            return ("v", [mul_v(x, b) for x in a[1]])
        if b[0] in ("m", "v") and is_scalar(a):
            if b[0] == "m":
                return ("m", [[mul_v(a, x) for x in r] for r in b[1]])
            return ("v", [mul_v(a, x) for x in b[1]])
        if a[0] == "m" and b[0] == "m":
            n, m = matrix_shape(a[1])
            p, q = matrix_shape(b[1])
            if m != p:
                raise CalcError(ERROR_CODES["DIMENSION"], "Cannot multiply %dx%d by %dx%d matrices" % (n, m, p, q))
            rows = []
            for i in range(n):
                row = []
                for j in range(q):
                    acc = Qzero()
                    for k in range(m):
                        acc = add_v(acc, mul_v(a[1][i][k], b[1][k][j]))
                    row.append(acc)
                rows.append(row)
            return ("m", rows)
        if a[0] == "m" and b[0] == "v":
            n, m = matrix_shape(a[1])
            if m != len(b[1]):
                raise CalcError(ERROR_CODES["DIMENSION"], "Matrix and vector dimensions do not match")
            items = []
            for i in range(n):
                acc = Qzero()
                for k in range(m):
                    acc = add_v(acc, mul_v(a[1][i][k], b[1][k]))
                items.append(acc)
            return ("v", items)
        if a[0] == "v" and b[0] == "m":
            n, m = matrix_shape(b[1])
            if len(a[1]) != n:
                raise CalcError(ERROR_CODES["DIMENSION"], "Vector and matrix dimensions do not match")
            items = []
            for j in range(m):
                acc = Qzero()
                for k in range(n):
                    acc = add_v(acc, mul_v(a[1][k], b[1][k][j]))
                items.append(acc)
            return ("v", items)
        if a[0] == "v" and b[0] == "v":
            if len(a[1]) != len(b[1]):
                raise CalcError(ERROR_CODES["DIMENSION"], "Vector dimensions do not match")
            acc = Qzero()
            for x, y in zip(a[1], b[1]):
                acc = add_v(acc, mul_v(x, y))
            return acc
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Unsupported operation on matrices or vectors")


def negate_value(a):
    if a[0] == "m":
        return ("m", [[neg_v(x) for x in r] for r in a[1]])
    if a[0] == "v":
        return ("v", [neg_v(x) for x in a[1]])
    return neg_v(a)


def matrix_pow(a, n: int, ctx):
    if a[0] != "m":
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Expected a square matrix")
    rows, cols = matrix_shape(a[1])
    if rows != cols:
        raise CalcError(ERROR_CODES["DIMENSION"], "Matrix power requires a square matrix")
    if n == -1:
        return matrix_inverse(a)
    if n < 0:
        return matrix_pow(matrix_inverse(a), -n, ctx)
    result = identity_matrix(rows)
    base = a
    e = n
    while e > 0:
        if e & 1:
            result = matrix_binary("mul", result, base, ctx)
        base = matrix_binary("mul", base, base, ctx)
        e >>= 1
    return result


def compare_values(a, b):
    if a[0] == "q" and b[0] == "q":
        d = a[1] - b[1]
        return -1 if d < 0 else (1 if d > 0 else 0)
    ca, cb = to_complex_float(a), to_complex_float(b)
    if abs(ca.imag) > 1e-12 or abs(cb.imag) > 1e-12:
        raise CalcError(ERROR_CODES["DOMAIN"], "Order comparison requires real numbers")
    tol = 1e-12 * max(1.0, abs(ca.real), abs(cb.real))
    if abs(ca.real - cb.real) <= tol:
        return 0
    return -1 if ca.real < cb.real else 1


def as_big_int_value(v, name: str) -> int:
    if v[0] == "q" and v[1].denominator == 1:
        return v[1].numerator
    if v[0] == "f" and float(v[1]).is_integer() and abs(v[1]) < 1e15:
        return int(v[1])
    raise CalcError(ERROR_CODES["DOMAIN"], "%s expects an integer" % name)


def ncr_big(n: int, r: int) -> int:
    if r < 0 or r > n:
        return 0
    if r > n - r:
        r = n - r
    acc = 1
    for i in range(1, r + 1):
        acc = (acc * (n - r + i)) // i
    return acc


def npr_big(n: int, r: int) -> int:
    if r < 0 or r > n:
        return 0
    acc = 1
    for i in range(r):
        acc *= (n - i)
    return acc


def to_base_string(n: int, base: int) -> str:
    if n == 0:
        return "0"
    digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    neg = n < 0
    x = abs(n)
    s = []
    while x > 0:
        s.append(digits[x % base])
        x //= base
    return ("-" if neg else "") + "".join(reversed(s))


def next_random(ctx) -> float:
    t = (ctx.get("rngState", ctx.get("seed", 20240501)) + 0x6D2B79F5) & 0xFFFFFFFF
    ctx["rngState"] = t
    t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
    t = (t ^ (t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF))) & 0xFFFFFFFF
    return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0


def eval_expr(e, ctx):
    if not e:
        raise CalcError(ERROR_CODES["SYNTAX"], "Empty expression")
    op = e.get("op")
    if op == "q":
        return ("q", Fraction(e["n"], e["d"]))
    if op == "f":
        return F(e["v"])
    if op == "const":
        return eval_const(e["name"], ctx)
    if op == "var":
        name = e["name"]
        if name in ctx["variables"]:
            return ctx["variables"][name]
        if len(name) == 1 or "_" in name:
            return S({"op": "var", "name": name})
        raise CalcError(ERROR_CODES["UNDEFINED_SYMBOL"], "Undefined symbol: %s" % name)
    if op == "add":
        acc = None
        for a in e["args"]:
            v = eval_expr(a, ctx)
            if acc is None:
                acc = v
                continue
            if acc[0] in ("m", "v") or v[0] in ("m", "v"):
                acc = matrix_binary("add", acc, v, ctx)
            else:
                acc = add_v(acc, v)
        return acc if acc is not None else Qzero()
    if op == "mul":
        acc = None
        for a in e["args"]:
            v = eval_expr(a, ctx)
            if acc is None:
                acc = v
                continue
            if acc[0] in ("m", "v") or v[0] in ("m", "v"):
                acc = matrix_binary("mul", acc, v, ctx)
            else:
                acc = mul_v(acc, v)
        return acc if acc is not None else Qone()
    if op == "div":
        a = eval_expr(e["args"][0], ctx)
        b = eval_expr(e["args"][1], ctx)
        if a[0] in ("m", "v") or b[0] in ("m", "v"):
            return matrix_binary("div", a, b, ctx)
        return div_v(a, b)
    if op == "pow":
        a = eval_expr(e["base"], ctx)
        b = eval_expr(e["exp"], ctx)
        return pow_v(a, b, ctx)
    if op == "fact":
        v = eval_expr(e["arg"], ctx)
        if v[0] == "q":
            if v[1].denominator != 1:
                raise CalcError(ERROR_CODES["DOMAIN"], "Factorial is defined for non-negative integers")
            return Qint(factorial_int(v[1].numerator))
        if v[0] == "s":
            return S(simplify_call("fact", [v[1]]))
        raise CalcError(ERROR_CODES["DOMAIN"], "Factorial expects a non-negative integer")
    if op == "call":
        return eval_call(e["name"], e["args"], ctx)
    if op == "cmp":
        l = eval_expr(e["left"], ctx)
        r = eval_expr(e["right"], ctx)
        c = compare_values(l, r)
        name = e["name"]
        ok = (c < 0 if name == "<" else c > 0 if name == ">" else c <= 0 if name == "<=" else c >= 0 if name == ">=" else c != 0)
        return ("b", ok)
    if op == "eq":
        return S(e)
    if op == "matrix":
        return ("m", [[eval_expr(x, ctx) for x in r] for r in e["rows"]])
    if op == "vector":
        return ("v", [eval_expr(x, ctx) for x in e["items"]])
    if op == "neg":
        return negate_value(eval_expr(e["arg"], ctx))
    raise CalcError(ERROR_CODES["SYNTAX"], "Unsupported expression node: %s" % op)


def eval_const(name: str, ctx):
    key = canonical_constant(name) or name
    if key == "infinity":
        return F(math.inf)
    meta = CONSTANTS.get(key)
    if not meta:
        raise CalcError(ERROR_CODES["UNDEFINED_SYMBOL"], "Undefined symbol: %s" % name)
    if meta.get("imaginary"):
        if not ctx["complex"]:
            raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Complex numbers are disabled")
        return ("g", Fraction(0), Fraction(1))
    return S({"op": "const", "name": key})


def eval_call(name: str, arg_exprs, ctx):
    lname = name.lower()
    functions = ctx.get("functions") or {}
    if name in functions:
        return call_user_function(name, functions[name], arg_exprs, ctx)
    if lname in functions:
        return call_user_function(lname, functions[lname], arg_exprs, ctx)
    if lname in SYMBOLIC_FUNCTIONS:
        if lname in ("sum", "product", "prod"):
            has_var_arg = (len(arg_exprs) in (3, 4) and len(arg_exprs) > 1
                           and arg_exprs[1].get("op") == "var" and bool(var_name_from_arg(arg_exprs[1])))
            if has_var_arg:
                return eval_symbolic_call(lname, arg_exprs, ctx)
        else:
            return eval_symbolic_call(lname, arg_exprs, ctx)
    args = [eval_expr(a, ctx) for a in arg_exprs]
    return apply_function_value(name, args, ctx)


def call_user_function(name, fn, arg_exprs, ctx):
    if len(arg_exprs) != len(fn["params"]):
        raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects %d argument(s)" % (name, len(fn["params"])))
    args = [eval_expr(a, ctx) for a in arg_exprs]
    sub_ctx = dict(ctx)
    sub_vars = dict(ctx["variables"])
    for p, v in zip(fn["params"], args):
        sub_vars[p] = v
    sub_ctx["variables"] = sub_vars
    return eval_expr(fn["body"], sub_ctx)


ALIASES = {
    "arcsin": "asin", "arccos": "acos", "arctan": "atan", "arsinh": "asinh", "arcosh": "acosh", "artanh": "atanh",
    "ncr": "nCr", "comb": "nCr", "npr": "nPr", "perm": "nPr", "sd": "stdev", "sdp": "stdevp", "var": "variance",
    "variancep": "varp",
    "average": "mean", "inverse": "inv", "eig": "eigenvalues", "linsolve": "solve_linear", "subs": "substitute",
    "factorial": "fact", "integral": "integrate", "derivative": "diff", "lg": "log10", "root": "nthroot",
}


def apply_function_value(name: str, args, ctx):
    orig = name.lower()
    lname = ALIASES.get(orig, orig)
    if orig not in FUNCTION_SET and lname.lower() not in FUNCTION_SET and orig not in ("ncr", "npr", "arcsin", "arccos", "arctan"):
        raise CalcError(ERROR_CODES["UNKNOWN_FUNCTION"], "Unknown function: %s" % name)

    def require_args(n):
        if len(args) != n:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects %d argument(s)" % (name, n))

    if lname in ("sin", "cos", "tan", "cot", "sec", "csc"):
        require_args(1)
        return trig_value(lname, args[0], ctx)
    if lname in ("asin", "acos", "atan"):
        require_args(1)
        return inverse_trig_value(lname, args[0], ctx)
    if lname == "atan2":
        require_args(2)
        return C(float_call("atan2", [to_complex_float(args[0]), to_complex_float(args[1])], ctx))
    if lname == "exp":
        require_args(1)
        a = args[0]
        if a[0] == "s":
            return value_from_expr(simplify_call("exp", [a[1]]))
        if a[0] == "q":
            return value_from_expr(simplify_call("exp", [qval_to_expr(a[1])]))
        if a[0] == "f":
            return C(cmath.exp(complex(a[1], 0)))
        return C(cmath.exp(to_complex_float(a)))
    if lname in ("ln", "log10", "log2", "log", "lg"):
        if lname == "log" and len(args) == 1:
            if args[0][0] == "q":
                q = args[0][1]
                if q == 0:
                    raise CalcError(ERROR_CODES["DOMAIN"], "Logarithm of zero is undefined")
                if q < 0 and not ctx["complex"]:
                    raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Logarithm of a negative number requires complex mode")
            if args[0][0] in ("s", "q"):
                return value_from_expr(simplify_call("log", [num_to_expr(args[0])]))
            return C(float_call("log", [to_complex_float(a) for a in args], ctx))
        if len(args) < 1 or len(args) > (2 if lname == "log" else 1):
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects %s argument(s)" % (name, "one or two" if lname == "log" else "one"))
        if args[0][0] == "q":
            q = args[0][1]
            if q == 0:
                raise CalcError(ERROR_CODES["DOMAIN"], "Logarithm of zero is undefined")
            if q < 0 and not ctx["complex"]:
                raise CalcError(ERROR_CODES["COMPLEX_DISABLED"], "Logarithm of a negative number requires complex mode")
        if all(a[0] in ("q", "s") for a in args):
            call_name = "log" if lname == "lg" else lname
            return value_from_expr(simplify_call(call_name, [num_to_expr(a) for a in args]))
        return C(float_call(lname, [to_complex_float(a) for a in args], ctx))
    if lname in ("sqrt", "cbrt"):
        require_args(1)
        return root_v(args[0], Qint(2 if lname == "sqrt" else 3), ctx)
    if lname == "nthroot":
        require_args(2)
        return root_v(args[0], args[1], ctx)
    if lname == "abs":
        require_args(1)
        a = args[0]
        if a[0] == "q":
            return ("q", abs(a[1]))
        if a[0] == "f":
            return F(abs(a[1]))
        if a[0] == "g":
            sq = a[1] * a[1] + a[2] * a[2]
            return root_v(("q", sq), Qint(2), ctx)
        if a[0] == "c":
            return F(abs(a[1]))
        if a[0] == "s":
            return value_from_expr(simplify_call("abs", [a[1]]))
        raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "abs expects a number")
    if lname in ("floor", "ceil", "round", "trunc"):
        if lname == "round" and len(args) == 2:
            digits_arg = args[1]
            if digits_arg[0] == "q" and digits_arg[1].denominator == 1:
                digits = digits_arg[1].numerator
            elif digits_arg[0] == "f" and float(digits_arg[1]).is_integer():
                digits = int(digits_arg[1])
            else:
                raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "round digits must be a whole number")
            if abs(digits) > 100:
                raise CalcError(ERROR_CODES["DOMAIN"], "round digits are out of range")
            a = args[0]
            scale = Fraction(10) ** abs(digits)

            def round_half_away(q):
                return int(q + Fraction(1, 2)) if q >= 0 else -int(-q + Fraction(1, 2))

            if a[0] == "q":
                if digits >= 0:
                    return ("q", Fraction(round_half_away(a[1] * scale), scale))
                return ("q", Fraction(round_half_away(a[1] / scale) * scale, 1))
            if a[0] == "f":
                factor = 10.0 ** digits
                scaled = a[1] * factor
                return F((math.floor(scaled + 0.5) if scaled >= 0 else math.ceil(scaled - 0.5)) / factor)
            raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "round expects a real number")
        require_args(1)
        a = args[0]
        if a[0] == "q":
            q = a[1]
            if lname == "floor":
                r = math.floor(q)
            elif lname == "ceil":
                r = math.ceil(q)
            elif lname == "trunc":
                r = int(q)
            else:
                r = math.floor(q + Fraction(1, 2)) if q >= 0 else math.ceil(q - Fraction(1, 2))
            return Qint(r)
        if a[0] == "f":
            x = a[1]
            if lname == "floor":
                return Qint(math.floor(x))
            if lname == "ceil":
                return Qint(math.ceil(x))
            if lname == "trunc":
                return Qint(math.trunc(x))
            return Qint(math.floor(x + 0.5) if x >= 0 else math.ceil(x - 0.5))
        if a[0] == "s":
            return S({"op": "call", "name": lname, "args": [a[1]]})
        raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "%s expects a real number" % name)
    if lname in ("sign", "sgn"):
        require_args(1)
        c = compare_values(args[0], Qzero())
        return Qint(1 if c > 0 else (-1 if c < 0 else 0))
    if lname == "mod":
        require_args(2)
        a, b = args[0], args[1]
        if a[0] == "q" and b[0] == "q":
            if b[1] == 0:
                raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
            return ("q", a[1] - b[1] * math.floor(a[1] / b[1]))
        return C(float_call("mod", [to_complex_float(a), to_complex_float(b)], ctx))
    if lname in ("gcd", "lcm"):
        if len(args) < 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects at least one argument" % name)
        ints = [as_big_int_value(a, name) for a in args]
        if any(x < 0 for x in ints):
            raise CalcError(ERROR_CODES["DOMAIN"], "%s expects non-negative integers" % name)
        acc = ints[0]
        for x in ints[1:]:
            acc = math.gcd(acc, x) if lname == "gcd" else (abs(acc * x) // math.gcd(acc, x) if acc and x else 0)
        return Qint(acc)
    if lname == "fact":
        require_args(1)
        return Qint(factorial_int(as_big_int_value(args[0], "fact")))
    if lname in ("nCr", "nPr"):
        require_args(2)
        n = as_big_int_value(args[0], name)
        r = as_big_int_value(args[1], name)
        if n < 0 or r < 0:
            raise CalcError(ERROR_CODES["INVALID_ARGUMENT"], "%s expects non-negative integers" % name)
        return Qint(ncr_big(n, r) if lname == "nCr" else npr_big(n, r))
    if lname in ("min", "max"):
        if not args:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects at least one argument" % name)
        items = args
        if len(args) == 1 and args[0][0] in ("v", "m"):
            items = args[0][1] if args[0][0] == "v" else [x for r in args[0][1] for x in r]
        best = items[0]
        for x in items[1:]:
            c = compare_values(x, best)
            if (lname == "min" and c < 0) or (lname == "max" and c > 0):
                best = x
        return best
    if lname in ("mean", "median", "mode", "stdev", "stdevp", "variance", "varp", "linreg", "sum", "prod",
                 "product", "normalpdf", "normalcdf", "binompdf", "binomcdf", "poissonpdf", "poissoncdf"):
        return stats_value(lname, args, ctx)
    if lname in ("re", "im"):
        require_args(1)
        a = args[0]
        if a[0] in ("q", "f"):
            return a if lname == "re" else Qzero()
        if a[0] == "g":
            return ("q", a[1] if lname == "re" else a[2])
        if a[0] == "c":
            return F(a[1].real if lname == "re" else a[1].imag)
        if a[0] == "s":
            return S({"op": "call", "name": lname, "args": [a[1]]})
        raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "%s expects a number" % name)
    if lname == "conj":
        require_args(1)
        a = args[0]
        if a[0] in ("q", "f"):
            return a
        if a[0] == "g":
            return ("g", a[1], -a[2]) if a[2] != 0 else ("q", a[1])
        if a[0] == "c":
            return C(a[1].conjugate())
        if a[0] == "s":
            return S({"op": "call", "name": "conj", "args": [a[1]]})
        raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "conj expects a number")
    if lname == "arg":
        require_args(1)
        a = args[0]
        if a[0] in ("q", "g"):
            re, im = (a[1], Fraction(0)) if a[0] == "q" else (a[1], a[2])
            if re == 0 and im == 0:
                raise CalcError(ERROR_CODES["DOMAIN"], "The argument of zero is undefined")
            deg = None
            if re == 0:
                deg = 90 if im > 0 else -90
            elif im == 0:
                deg = 0 if re > 0 else 180
            elif abs(re) == abs(im):
                deg = (45 if im > 0 else -45) if re > 0 else (135 if im > 0 else -135)
            if deg is not None:
                return angle_from_degrees(Fraction(deg), ctx)
        z = to_complex_float(a)
        return F(rad_to_angular(math.atan2(z.imag, z.real), ctx))
    if lname in ("cis", "rect"):
        require_args(1)
        theta = args[0]
        cos_v = trig_value("cos", theta, ctx)
        sin_v = trig_value("sin", theta, ctx)
        return add_v(cos_v, mul_v(sin_v, ("g", Fraction(0), Fraction(1))))
    if lname == "polar":
        require_args(1)
        a = args[0]
        return ("v", [apply_function_value("abs", [a], ctx), apply_function_value("arg", [a], ctx)])
    if lname in ("deg", "degrees"):
        require_args(1)
        a = args[0]
        if ctx["angleMode"] == "deg":
            return a
        factor_expr = {"op": "q", "n": 10, "d": 9} if ctx["angleMode"] == "grad" else simplify_div({"op": "const", "name": "pi"}, eqQ(180))
        if a[0] == "s":
            return value_from_expr(simplify_mul([a[1], factor_expr]))
        return mul_v(a, value_from_expr(factor_expr))
    if lname == "radians":
        require_args(1)
        a = args[0]
        if ctx["angleMode"] == "rad":
            return a
        factor_expr = {"op": "q", "n": 10, "d": 9} if ctx["angleMode"] == "grad" else simplify_div(eqQ(180), {"op": "const", "name": "pi"})
        if a[0] == "s":
            return value_from_expr(simplify_mul([a[1], factor_expr]))
        return mul_v(a, value_from_expr(factor_expr))
    if lname in ("bin", "oct", "hex"):
        require_args(1)
        n = as_big_int_value(args[0], name)
        prefix = {"bin": "0b", "oct": "0o", "hex": "0x"}[lname]
        base = {"bin": 2, "oct": 8, "hex": 16}[lname]
        return ("t", ("-" if n < 0 else "") + prefix + to_base_string(abs(n), base))
    if lname == "base":
        require_args(2)
        n = as_big_int_value(args[0], "base")
        b = as_big_int_value(args[1], "base")
        if b < 2 or b > 36:
            raise CalcError(ERROR_CODES["DOMAIN"], "Base must be between 2 and 36")
        return ("t", to_base_string(n, b))
    if lname in ("and", "or", "xor"):
        if len(args) < 2:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects at least two arguments" % name)
        ints = [as_big_int_value(a, name) for a in args]
        acc = ints[0]
        for x in ints[1:]:
            acc = (acc & x) if lname == "and" else (acc | x) if lname == "or" else (acc ^ x)
        return Qint(acc)
    if lname == "not":
        require_args(1)
        width = 32
        if isinstance(ctx, dict):
            candidate = ctx.get("wordSize")
            if isinstance(candidate, int) and not isinstance(candidate, bool) and 0 < candidate <= 65536:
                width = candidate
        mask = (1 << width) - 1
        return Qint((~as_big_int_value(args[0], "not")) & mask)
    if lname in ("shl", "shr"):
        require_args(2)
        a = as_big_int_value(args[0], name)
        n = as_big_int_value(args[1], name)
        if n < 0:
            raise CalcError(ERROR_CODES["DOMAIN"], "Shift count must be non-negative")
        return Qint(a << n if lname == "shl" else a >> n)
    if lname in ("det", "inv", "transpose", "rank", "trace", "rref", "eigenvalues", "solve_linear",
                 "identity", "zeros", "dot", "cross", "norm"):
        return matrix_function(lname, args, ctx)
    if lname == "random":
        if args:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "random expects no arguments")
        return F(next_random(ctx))
    if lname == "randint":
        require_args(2)
        lo = as_big_int_value(args[0], "randint")
        hi = as_big_int_value(args[1], "randint")
        if hi < lo:
            raise CalcError(ERROR_CODES["DOMAIN"], "randint lower bound exceeds upper bound")
        span = hi - lo + 1
        return Qint(lo + int(math.floor(next_random(ctx) * span)))
    if lname == "hypot":
        if not args:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "hypot expects at least one argument")
        return C(float_call("hypot", [to_complex_float(a) for a in args], ctx))
    if lname in ("sinh", "cosh", "tanh", "asinh", "acosh", "atanh", "coth", "sech", "csch"):
        require_args(1)
        a = args[0]
        if a[0] == "q" and a[1] == 0:
            return Qone() if lname == "cosh" else Qzero()
        if a[0] == "s":
            return S({"op": "call", "name": lname, "args": [a[1]]})
        return C(float_call(lname, [to_complex_float(a) for a in args], ctx))
    if lname not in FUNCTION_SET:
        raise CalcError(ERROR_CODES["UNKNOWN_FUNCTION"], "Unknown function: %s" % name)
    if any(a[0] == "s" for a in args):
        return S({"op": "call", "name": lname, "args": [num_to_expr(a) for a in args]})
    return C(float_call(lname, [to_complex_float(a) for a in args], ctx))


def matrix_function(lname: str, args, ctx):
    def mat_arg(v):
        if v[0] != "m":
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "%s expects a matrix" % lname)
        return v

    if lname == "det":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "det expects one matrix")
        return matrix_det(mat_arg(args[0]))
    if lname == "inv":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "inv expects one matrix")
        return matrix_inverse(mat_arg(args[0]))
    if lname == "transpose":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "transpose expects one matrix")
        return matrix_transpose(mat_arg(args[0]))
    if lname == "rank":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "rank expects one matrix")
        return matrix_rank(mat_arg(args[0]))
    if lname == "trace":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "trace expects one matrix")
        return matrix_trace(mat_arg(args[0]))
    if lname == "rref":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "rref expects one matrix")
        return matrix_rref(mat_arg(args[0]))
    if lname == "eigenvalues":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "eigenvalues expects one matrix")
        return eigenvalues_value(mat_arg(args[0]))
    if lname == "solve_linear":
        if len(args) != 2:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "solve_linear expects a matrix and a vector")
        return solve_linear_system(mat_arg(args[0]), args[1])
    if lname == "identity":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "identity expects one argument")
        n = as_big_int_value(args[0], "identity")
        if n < 1 or n > 20:
            raise CalcError(ERROR_CODES["DOMAIN"], "identity size must be between 1 and 20")
        return identity_matrix(n)
    if lname == "zeros":
        if len(args) < 1 or len(args) > 2:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "zeros expects one or two arguments")
        n = as_big_int_value(args[0], "zeros")
        m = as_big_int_value(args[1], "zeros") if len(args) == 2 else n
        if n < 1 or m < 1 or n > 50 or m > 50:
            raise CalcError(ERROR_CODES["DOMAIN"], "zeros size is out of range")
        return ("m", [[Qzero() for _ in range(m)] for _ in range(n)])
    if lname == "dot":
        if len(args) != 2:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "dot expects two vectors")
        if args[0][0] != "v" or args[1][0] != "v":
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "dot expects two vectors")
        return matrix_binary("mul", args[0], args[1], ctx)
    if lname == "cross":
        if len(args) != 2:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "cross expects two vectors")
        a, b = args[0], args[1]
        if a[0] != "v" or b[0] != "v" or len(a[1]) != 3 or len(b[1]) != 3:
            raise CalcError(ERROR_CODES["DIMENSION"], "cross expects two 3-dimensional vectors")
        a1, a2, a3 = a[1]
        b1, b2, b3 = b[1]
        return ("v", [
            sub_v(mul_v(a2, b3), mul_v(a3, b2)),
            sub_v(mul_v(a3, b1), mul_v(a1, b3)),
            sub_v(mul_v(a1, b2), mul_v(a2, b1)),
        ])
    if lname == "norm":
        if len(args) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "norm expects one vector")
        a = args[0]
        if a[0] != "v":
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "norm expects a vector")
        acc = Qzero()
        for x in a[1]:
            acc = add_v(acc, mul_v(x, x))
        return root_v(acc, Qint(2), ctx)
    raise CalcError(ERROR_CODES["UNKNOWN_FUNCTION"], "Unknown function: %s" % lname)


# ---------------------------------------------------------------------------
# Symbolic differentiation and integration
# ---------------------------------------------------------------------------
def derivative_outer(name: str, u):
    def call(n, a):
        return {"op": "call", "name": n, "args": [a]}

    def div(a, b):
        return simplify_div(a, b)

    def mul(*xs):
        return simplify_mul(list(xs))

    def add(*xs):
        return simplify_add(list(xs))

    def pow_(b, e):
        return simplify_pow(b, e)

    def neg(x):
        return simplify_mul([eqQ(-1), x])

    one = EQ1()
    if name == "sin":
        return call("cos", u)
    if name == "cos":
        return neg(call("sin", u))
    if name == "tan":
        return div(one, pow_(call("cos", u), eqQ(2)))
    if name == "cot":
        return neg(div(one, pow_(call("sin", u), eqQ(2))))
    if name == "sec":
        return mul(call("sec", u), call("tan", u))
    if name == "csc":
        return neg(mul(call("csc", u), call("cot", u)))
    if name in ("asin", "arcsin"):
        return div(one, call("sqrt", add(one, neg(pow_(u, eqQ(2))))))
    if name in ("acos", "arccos"):
        return neg(div(one, call("sqrt", add(one, neg(pow_(u, eqQ(2)))))))
    if name in ("atan", "arctan"):
        return div(one, add(one, pow_(u, eqQ(2))))
    if name == "sinh":
        return call("cosh", u)
    if name == "cosh":
        return call("sinh", u)
    if name == "tanh":
        return add(one, neg(pow_(call("tanh", u), eqQ(2))))
    if name == "asinh":
        return div(one, call("sqrt", add(pow_(u, eqQ(2)), one)))
    if name == "acosh":
        return div(one, call("sqrt", add(pow_(u, eqQ(2)), eqQ(-1))))
    if name == "atanh":
        return div(one, add(one, neg(pow_(u, eqQ(2)))))
    if name == "exp":
        return call("exp", u)
    if name == "ln":
        return div(one, u)
    if name == "log":
        return div(one, mul(u, call("ln", eqQ(10))))
    if name in ("lg", "log10"):
        return div(one, mul(u, call("ln", eqQ(10))))
    if name == "log2":
        return div(one, mul(u, call("ln", eqQ(2))))
    if name == "sqrt":
        return div(one, mul(eqQ(2), call("sqrt", u)))
    if name == "cbrt":
        return div(one, mul(eqQ(3), pow_(u, eqQ(2, 3))))
    if name == "abs":
        return div(u, call("abs", u))
    if name in ("sign", "sgn", "re", "im"):
        return EQ0()
    return None


def derivative_expr(e, v: str):
    if not e:
        return EQ0()
    op = e.get("op")
    if op in ("q", "f", "const"):
        return EQ0()
    if op == "var":
        return EQ1() if e["name"] == v else EQ0()
    if op == "add":
        return simplify_add([derivative_expr(a, v) for a in e["args"]])
    if op == "mul":
        terms = []
        for i, a in enumerate(e["args"]):
            d = derivative_expr(a, v)
            if is_zero_expr(d):
                continue
            prod = [d if j == i else b for j, b in enumerate(e["args"])]
            terms.append(simplify_mul(prod))
        return simplify_add(terms)
    if op == "div":
        u, w = e["args"]
        du, dw = derivative_expr(u, v), derivative_expr(w, v)
        if is_zero_expr(dw):
            return simplify_div(du, w)
        return simplify_div(
            simplify_add([simplify_mul([du, w]), simplify_mul([eqQ(-1), u, dw])]),
            simplify_pow(w, eqQ(2)))
    if op == "pow":
        u, w = e["base"], e["exp"]
        du, dw = derivative_expr(u, v), derivative_expr(w, v)
        if is_zero_expr(dw):
            return simplify_mul([w, simplify_pow(u, make_add([w, eqQ(-1)])), du])
        if is_zero_expr(du):
            return simplify_mul([simplify_pow(u, w), {"op": "call", "name": "ln", "args": [u]}, dw])
        return simplify_mul([
            simplify_pow(u, w),
            make_add([
                simplify_mul([dw, {"op": "call", "name": "ln", "args": [u]}]),
                simplify_div(simplify_mul([w, du]), u),
            ]),
        ])
    if op == "neg":
        return simplify_mul([eqQ(-1), derivative_expr(e["arg"], v)])
    if op == "call":
        name = e["name"].lower()
        u = e["args"][0]
        du = derivative_expr(u, v)
        if name == "log" and len(e["args"]) == 2:
            b = e["args"][1]
            db = derivative_expr(b, v)
            term1 = simplify_div(du, simplify_mul([u, {"op": "call", "name": "ln", "args": [b]}]))
            if is_zero_expr(db):
                return term1
            term2 = simplify_mul([
                eqQ(-1),
                simplify_div(
                    simplify_mul([{"op": "call", "name": "ln", "args": [u]}, db]),
                    simplify_mul([b, simplify_pow({"op": "call", "name": "ln", "args": [b]}, eqQ(2))]),
                ),
            ])
            return simplify_add([term1, term2])
        if name == "nthroot":
            n = e["args"][1] if len(e["args"]) > 1 else None
            if n and n.get("op") == "q":
                inv = simplify_div(EQ1(), n)
                outer = simplify_mul([inv, simplify_pow(u, make_add([inv, eqQ(-1)]))])
                return simplify_mul([outer, du])
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Derivative of nthroot with a symbolic index")
        outer = derivative_outer(name, u)
        if outer is None:
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "No derivative rule for %s" % e["name"])
        return simplify_mul([outer, du])
    if op == "fact":
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Derivative of a factorial is not supported")
    if op == "eq":
        return {"op": "eq", "left": simplify_expr(derivative_expr(e["left"], v)), "right": simplify_expr(derivative_expr(e["right"], v))}
    raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Cannot differentiate this expression")


def linear_in(e, v: str):
    d = simplify_expr(derivative_expr(e, v))
    if contains_var(d, v):
        return None
    if is_zero_expr(d):
        return None
    rem = simplify_expr(make_add([e, simplify_mul([eqQ(-1), simplify_mul([d, {"op": "var", "name": v}])])]))
    if contains_var(rem, v):
        return None
    return {"slope": d}


def anti_derivative(e, v: str):
    e = simplify_expr(e)
    if not contains_var(e, v):
        return simplify_mul([e, {"op": "var", "name": v}])
    op = e.get("op")
    if op == "add":
        parts = [anti_derivative(a, v) for a in e["args"]]
        if any(p is None for p in parts):
            return None
        return simplify_add(parts)
    if op == "mul":
        free = [a for a in e["args"] if not contains_var(a, v)]
        dep = [a for a in e["args"] if contains_var(a, v)]
        if free:
            inner = dep[0] if len(dep) == 1 else (EQ1() if not dep else {"op": "mul", "args": dep})
            r = anti_derivative(inner, v)
            if r is None:
                return None
            return simplify_mul(free + [r])
        return integration_by_parts(e, v)
    if op == "div":
        u, w = e["args"]
        if not contains_var(w, v):
            r = anti_derivative(u, v)
            if r is None:
                return None
            return simplify_div(r, w)
        if not contains_var(u, v):
            if w.get("op") == "var" and w["name"] == v:
                return simplify_mul([u, {"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [w]}]}])
            lin = linear_in(w, v)
            if lin and w.get("op") == "var":
                return simplify_div(simplify_mul([u, {"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [w]}]}]), lin["slope"])
        if w.get("op") == "var" and w["name"] == v and u.get("op") == "var" and u["name"] == v:
            return {"op": "var", "name": v}
        return None
    if op == "var":
        return simplify_div(simplify_pow(e, eqQ(2)), eqQ(2))
    if op in ("q", "f", "const"):
        return simplify_mul([e, {"op": "var", "name": v}])
    if op == "pow":
        u, w = e["base"], e["exp"]
        if u.get("op") == "const" and u["name"] == "e":
            du = simplify_expr(derivative_expr(w, v))
            if not contains_var(du, v) and not is_zero_expr(du):
                return simplify_div(e, du)
            return None
        if not contains_var(w, v):
            if u.get("op") == "var" and u["name"] == v:
                if w.get("op") == "q" and w["n"] == -1 and w["d"] == 1:
                    return {"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [u]}]}
                nxt = make_add([w, EQ1()])
                return simplify_mul([simplify_div(EQ1(), nxt), simplify_pow(u, nxt)])
            lin = linear_in(u, v)
            if lin:
                if w.get("op") == "q" and w["n"] == -1 and w["d"] == 1:
                    return simplify_div({"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [u]}]}, lin["slope"])
                nxt = make_add([w, EQ1()])
                return simplify_div(simplify_mul([simplify_div(EQ1(), nxt), simplify_pow(u, nxt)]), lin["slope"])
        return None
    if op == "call":
        name = e["name"].lower()
        u = e["args"][0]
        lin = linear_in(u, v)
        if name == "ln" and not lin:
            if u.get("op") == "var" and u["name"] == v:
                return simplify_add([simplify_mul([u, {"op": "call", "name": "ln", "args": [u]}]), simplify_mul([eqQ(-1), u])])
            return None
        if not lin:
            return None
        a = lin["slope"]

        def div(x):
            return simplify_div(x, a)

        if name == "sin":
            return div(simplify_mul([eqQ(-1), {"op": "call", "name": "cos", "args": [u]}]))
        if name == "cos":
            return div({"op": "call", "name": "sin", "args": [u]})
        if name == "exp":
            return div({"op": "call", "name": "exp", "args": [u]})
        if name == "tan":
            return div(simplify_mul([eqQ(-1), {"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [{"op": "call", "name": "cos", "args": [u]}]}]}]))
        if name == "cot":
            return div({"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [{"op": "call", "name": "sin", "args": [u]}]}]})
        if name == "sec":
            return div({"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [{"op": "add", "args": [{"op": "call", "name": "sec", "args": [u]}, {"op": "call", "name": "tan", "args": [u]}]}]}]})
        if name == "csc":
            return div(simplify_mul([eqQ(-1), {"op": "call", "name": "ln", "args": [{"op": "call", "name": "abs", "args": [{"op": "add", "args": [{"op": "call", "name": "csc", "args": [u]}, {"op": "call", "name": "cot", "args": [u]}]}]}]}]))
        if name == "sqrt":
            return div(simplify_mul([eqQ(2, 3), simplify_pow(u, eqQ(3, 2))]))
        if name == "ln":
            return div(simplify_add([simplify_mul([u, {"op": "call", "name": "ln", "args": [u]}]), simplify_mul([eqQ(-1), u])]))
        if name == "sinh":
            return div({"op": "call", "name": "cosh", "args": [u]})
        if name == "cosh":
            return div({"op": "call", "name": "sinh", "args": [u]})
        if name == "tanh":
            return div({"op": "call", "name": "ln", "args": [{"op": "call", "name": "cosh", "args": [u]}]})
        return None
    return None


def integration_by_parts(e, v: str):
    args = e["args"] if e.get("op") == "mul" else [e]
    poly_factors = []
    trig = None
    for f in args:
        if f.get("op") == "call" and f.get("name") in ("sin", "cos", "exp") and linear_in(f["args"][0], v):
            trig = f
        else:
            poly_factors.append(f)
    if not trig:
        return None
    poly = poly_factors[0] if len(poly_factors) == 1 else {"op": "mul", "args": poly_factors}
    if poly_from_expr(poly, v) is None:
        return None
    lin = linear_in(trig["args"][0], v)
    if not lin:
        return None
    a = lin["slope"]
    u = trig["args"][0]
    P = poly
    k = 0
    terms = []
    while P and not is_zero_expr(P) and k < 12:
        signs = 1 if k % 2 == 0 else -1
        if trig["name"] == "sin":
            anti = simplify_mul([eqQ(-1), {"op": "call", "name": "cos", "args": [u]}]) if k % 2 == 0 else {"op": "call", "name": "sin", "args": [u]}
        elif trig["name"] == "cos":
            anti = {"op": "call", "name": "sin", "args": [u]} if k % 2 == 0 else {"op": "call", "name": "cos", "args": [u]}
        else:
            anti = {"op": "call", "name": "exp", "args": [u]}
        term = simplify_mul([P, anti])
        for _ in range(k + 1):
            term = simplify_div(term, a)
        term = simplify_mul([eqQ(signs), term])
        terms.append(term)
        P = simplify_expr(derivative_expr(P, v))
        k += 1
    return simplify_add(terms)


# ---------------------------------------------------------------------------
# Polynomial arithmetic over exact rationals
# ---------------------------------------------------------------------------
def poly_trim(p):
    out = list(p)
    while out and out[-1] == 0:
        out.pop()
    return out


def poly_is_zero(p) -> bool:
    return len(poly_trim(p)) == 0


def poly_degree(p) -> int:
    return len(poly_trim(p)) - 1


def poly_add(a, b):
    n = max(len(a), len(b))
    out = []
    for i in range(n):
        x = a[i] if i < len(a) else Fraction(0)
        y = b[i] if i < len(b) else Fraction(0)
        out.append(x + y)
    return poly_trim(out)


def poly_sub(a, b):
    return poly_add(a, [-x for x in b])


def poly_mul(a, b):
    aa, bb = poly_trim(a), poly_trim(b)
    if not aa or not bb:
        return []
    out = [Fraction(0)] * (len(aa) + len(bb) - 1)
    for i, x in enumerate(aa):
        for j, y in enumerate(bb):
            out[i + j] += x * y
    return poly_trim(out)


def poly_scale(p, c):
    return poly_trim([x * c for x in p])


def poly_div_mod(a, b):
    bb = poly_trim(b)
    if not bb:
        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero polynomial")
    rem = poly_trim(a)
    db = len(bb) - 1
    lc = bb[db]
    quot = [Fraction(0)] * max(0, len(rem) - len(bb) + 1)
    while len(rem) >= len(bb) and rem:
        dr = len(rem) - 1
        factor = rem[dr] / lc
        shift = dr - db
        quot[shift] += factor
        for i in range(db + 1):
            rem[shift + i] -= factor * bb[i]
        rem = poly_trim(rem)
    return poly_trim(quot), rem


def poly_from_expr(e, v: str):
    if not e:
        return None
    op = e.get("op")
    if op == "q":
        return poly_trim([Fraction(e["n"], e["d"])])
    if op == "f":
        try:
            return poly_trim([Fraction(str(e["v"]))])
        except (ValueError, OverflowError):
            return None
    if op == "var":
        return [Fraction(0), Fraction(1)] if e["name"] == v else None
    if op == "const":
        return None
    if op == "add":
        acc = []
        for a in e["args"]:
            p = poly_from_expr(a, v)
            if p is None:
                return None
            acc = poly_add(acc, p)
        return poly_trim(acc)
    if op == "mul":
        acc = [Fraction(1)]
        for a in e["args"]:
            p = poly_from_expr(a, v)
            if p is None:
                return None
            acc = poly_mul(acc, p)
            if len(acc) > 34:
                return None
        return poly_trim(acc)
    if op == "div":
        a = poly_from_expr(e["args"][0], v)
        b = poly_from_expr(e["args"][1], v)
        if a is None or b is None or poly_is_zero(b):
            return None
        if poly_degree(b) == 0:
            return poly_scale(a, Fraction(1) / b[0])
        quot, rem = poly_div_mod(a, b)
        return quot if not rem else None
    if op == "pow":
        ex = e["exp"]
        if ex.get("op") != "q" or ex.get("d") != 1:
            return None
        n = ex["n"]
        if n < 0 or n > 32:
            return None
        base = poly_from_expr(e["base"], v)
        if base is None:
            return None
        acc = [Fraction(1)]
        for _ in range(n):
            acc = poly_mul(acc, base)
        return acc
    if op == "neg":
        p = poly_from_expr(e["arg"], v)
        return None if p is None else poly_scale(p, Fraction(-1))
    return None


def poly_to_expr(coeffs, v: str):
    p = poly_trim(coeffs)
    if not p:
        return EQ0()
    terms = []
    for i in range(len(p) - 1, -1, -1):
        c = p[i]
        if c == 0:
            continue
        if i == 0:
            terms.append(qval_to_expr(c))
            continue
        vp = {"op": "var", "name": v} if i == 1 else {"op": "pow", "base": {"op": "var", "name": v}, "exp": {"op": "q", "n": i, "d": 1}}
        if c == 1:
            terms.append(vp)
        elif c == -1:
            terms.append({"op": "mul", "args": [eqQ(-1), vp]})
        else:
            terms.append({"op": "mul", "args": [qval_to_expr(c), vp]})
    if not terms:
        return EQ0()
    if len(terms) == 1:
        return terms[0]
    return simplify_add(terms)


def poly_to_latex(coeffs, v: str) -> str:
    return expression_to_latex(poly_to_expr(coeffs, v))


def integer_divisors(n: int):
    n = abs(n)
    if n == 0:
        return [1]
    divisors = []
    d = 1
    while d * d <= n and d <= 1000000:
        if n % d == 0:
            divisors.append(d)
            if d * d != n:
                divisors.append(n // d)
        d += 1
    if not divisors:
        divisors.append(n)
    return divisors


def rational_roots_q(coeffs):
    p = poly_trim(coeffs)
    roots = []
    if len(p) <= 1:
        return roots
    lcm = 1
    for c in p:
        lcm = lcm * c.denominator // math.gcd(lcm, c.denominator)
    ints = [c.numerator * (lcm // c.denominator) for c in p]
    content = 0
    for x in ints:
        content = math.gcd(content, x)
    if content == 0:
        return roots
    ints = [x // content for x in ints]
    while len(ints) > 1 and ints[0] == 0:
        roots.append(Fraction(0))
        ints = ints[1:]
        p = p[1:]
    if len(ints) <= 1:
        return roots
    if len(ints) == 2:
        roots.append(Fraction(-ints[0], ints[1]))
        return roots
    a0, an = abs(ints[0]), abs(ints[-1])
    ps = integer_divisors(a0)
    qs = integer_divisors(an)
    seen = set()
    candidates = []
    for pp in ps:
        for qq in qs:
            if qq == 0:
                continue
            g = math.gcd(pp, qq)
            pn, qd = pp // g, qq // g
            for sign in (1, -1):
                key = (sign * pn, qd)
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(Fraction(sign * pn, qd))
    current = p
    for cand in candidates:
        while len(current) > 1:
            acc = Fraction(0)
            for i in range(len(current) - 1, -1, -1):
                acc = acc * cand + current[i]
            if acc != 0:
                break
            roots.append(cand)
            current, _ = poly_div_mod(current, [-cand, Fraction(1)])
    return roots


def dedupe_values(values):
    out = []
    for v in values:
        dup = False
        for o in out:
            if v[0] == "q" and o[0] == "q":
                if v[1] == o[1]:
                    dup = True
                    break
            else:
                try:
                    a, b = to_complex_float(v), to_complex_float(o)
                    if abs(a - b) < 1e-7:
                        dup = True
                        break
                except Exception:
                    pass
        if not dup:
            out.append(v)
    return out


def solution_latex(variable: str, values) -> str:
    return ",\\quad ".join("%s = %s" % (variable, expression_to_latex(num_to_expr(v))) for v in values)


def q_to_latex_plain(q: Fraction) -> str:
    if q.denominator == 1:
        return _int_to_decimal_str(q.numerator)
    return "%s/%s" % (_int_to_decimal_str(q.numerator), _int_to_decimal_str(q.denominator))


def q_to_latex(q: Fraction) -> str:
    return expression_to_latex(qval_to_expr(q))


def solve_quadratic_q(a: Fraction, b: Fraction, c: Fraction, variable: str, ctx):
    D = b * b - 4 * a * c
    steps = []
    steps.append({"title": "Write the equation in standard form", "latex": "%s = 0" % poly_to_latex([c, b, a], variable)})
    steps.append({"title": "Identify the coefficients", "latex": "a = %s,\\quad b = %s,\\quad c = %s" % (q_to_latex(a), q_to_latex(b), q_to_latex(c))})
    steps.append({"title": "Compute the discriminant", "latex": "\\Delta = b^{2} - 4ac = %s" % q_to_latex(D)})
    if D < 0 and not ctx["complex"]:
        raise CalcError(ERROR_CODES["NO_SOLUTION"], "The equation has no real solutions (discriminant %s)" % q_to_latex_plain(D))
    sqrt_d = root_v(("q", D), Qint(2), ctx)
    two_a = mul_v(Qint(2), ("q", a))
    r1 = div_v(add_v(neg_v(("q", b)), sqrt_d), two_a)
    r2 = div_v(sub_v(neg_v(("q", b)), sqrt_d), two_a)
    roots = sort_values(dedupe_values([r1, r2]))
    steps.append({"title": "Apply the quadratic formula", "latex": "%s = \\frac{-b \\pm \\sqrt{\\Delta}}{2a}" % variable})
    steps.append({"title": "Simplify the solutions", "latex": solution_latex(variable, roots)})
    return {"roots": roots, "steps": steps}


def solve_polynomial(coeffs, variable: str, ctx):
    p = poly_trim(coeffs)
    deg = len(p) - 1
    if deg < 0:
        raise CalcError(ERROR_CODES["INFINITE_SOLUTIONS"], "Every value of %s satisfies the equation" % variable)
    if deg == 0:
        raise CalcError(ERROR_CODES["NO_SOLUTION"], "The equation has no solution")
    if deg == 1:
        b, a = p[0], p[1]
        root = value_from_expr(simplify_div(qval_to_expr(-b), qval_to_expr(a)))
        steps = [
            {"title": "Write the equation in standard form", "latex": "%s = 0" % poly_to_latex(p, variable)},
            {"title": "Isolate the variable term", "latex": "%s = %s" % (expression_to_latex(simplify_mul([qval_to_expr(a), {"op": "var", "name": variable}])), expression_to_latex(qval_to_expr(-b)))},
            {"title": "Divide both sides by the coefficient", "latex": "%s = %s" % (variable, expression_to_latex(num_to_expr(root)))},
        ]
        return {"roots": [root], "steps": steps}
    if deg == 2:
        return solve_quadratic_q(p[2], p[1], p[0], variable, ctx)
    rational = rational_roots_q(p)
    steps = [{"title": "Write the equation in standard form", "latex": "%s = 0" % poly_to_latex(p, variable)}]
    current = p
    exact_roots = []
    factors = []
    for root in rational:
        acc = Fraction(0)
        for i in range(len(current) - 1, -1, -1):
            acc = acc * root + current[i]
        if acc != 0:
            continue
        exact_roots.append(root)
        factors.append([-root, Fraction(1)])
        current, _ = poly_div_mod(current, [-root, Fraction(1)])
        if len(current) <= 1:
            break
    if exact_roots:
        factor_latex = "".join("\\left(%s\\right)" % poly_to_latex(f, variable) for f in factors)
        rest = poly_to_latex(current, variable) if len(current) > 1 else ""
        steps.append({"title": "Factor the polynomial", "latex": "%s%s = 0" % (factor_latex, ("(%s)" % rest) if rest else "")})
    roots = list(exact_roots)
    rem_deg = len(current) - 1
    if rem_deg == 1:
        roots.append(-current[0] / current[1])
    elif rem_deg == 2:
        sub = solve_quadratic_q(current[2], current[1], current[0], variable, ctx)
        roots.extend(sub["roots"])
    elif rem_deg >= 3:
        floats = [float(c) for c in current]
        cplx = poly_roots_complex(floats)
        for z in cplx:
            if not ctx["complex"] and abs(z.imag) > 1e-8:
                continue
            if abs(z.imag) < 1e-9:
                roots.append(F(float(z.real)))
            else:
                roots.append(C(z))
    if not roots:
        raise CalcError(ERROR_CODES["NO_SOLUTION"], "The equation has no solution")
    value_roots = [("q", r) if isinstance(r, Fraction) else r for r in roots]
    out = dedupe_values(sort_values([r if r[0] == "q" else r for r in value_roots]))
    steps.append({"title": "List the solutions", "latex": solution_latex(variable, out)})
    return {"roots": out, "steps": steps}


def numeric_roots_non_polynomial(e, variable: str, ctx):
    def f(x):
        local_ctx = dict(ctx)
        vars_ = dict(ctx["variables"])
        vars_[variable] = F(x)
        local_ctx["variables"] = vars_
        z = eval_float_expr(e, local_ctx, None)
        if z is None:
            raise CalcError(ERROR_CODES["FREE_VARIABLE"], "Expression has additional free variables")
        if abs(z.imag) > 1e-9:
            return float("nan")
        return z.real

    a, b, steps = -20.0, 20.0, 2000
    roots = []
    prev_x, prev_y = a, f(a)
    if abs(prev_y) < 1e-12:
        roots.append(prev_x)
    for i in range(1, steps + 1):
        x = a + (b - a) * i / steps
        y = f(x)
        if not math.isfinite(y):
            prev_x, prev_y = x, y
            continue
        if abs(y) < 1e-12:
            roots.append(x)
        elif math.isfinite(prev_y) and prev_y * y < 0:
            lo, hi, flo = prev_x, x, prev_y
            for _ in range(80):
                mid = (lo + hi) / 2
                fm = f(mid)
                if flo * fm <= 0:
                    hi = mid
                else:
                    lo = mid
                    flo = fm
            roots.append((lo + hi) / 2)
        prev_x, prev_y = x, y
    polished = []
    for r in roots:
        x = r
        for _ in range(10):
            fx = f(x)
            h = 1e-7
            dfx = (f(x + h) - f(x - h)) / (2 * h)
            if not math.isfinite(dfx) or abs(dfx) < 1e-14:
                break
            nx = x - fx / dfx
            if abs(nx - x) < 1e-13:
                x = nx
                break
            x = nx
        polished.append(x)
    unique = []
    for r in sorted(x for x in polished if math.isfinite(x)):
        if not unique or abs(unique[-1] - r) > 1e-6:
            unique.append(r)
    return unique


def solve_single_equation(e, variable: str, ctx):
    coeffs = poly_from_expr(expand_expr(e), variable)
    if coeffs is not None:
        return solve_polynomial(coeffs, variable, ctx)
    roots = numeric_roots_non_polynomial(e, variable, ctx)
    if not roots:
        raise CalcError(ERROR_CODES["NO_SOLUTION"], "No solution found for %s in [-20, 20]" % variable)
    steps = [
        {"title": "Write the equation", "latex": "%s = 0" % expression_to_latex(e)},
        {"title": "Solve numerically", "latex": solution_latex(variable, [F(r) for r in roots])},
    ]
    return {"roots": [F(r) for r in roots], "steps": steps}


def matrix_augmented_latex(rows, aug_col: bool) -> str:
    ncols = len(rows[0])
    cols = ("c" * (ncols - 1) + "|c") if aug_col else ("c" * ncols)
    body = " \\\\ ".join(" & ".join(expression_to_latex(num_to_expr(cell)) for cell in r) for r in rows)
    return "\\begin{array}{%s}%s\\end{array}" % (cols, body)


def solve_system_equations(eqs, var_names, ctx):
    vars_ = list(var_names) if var_names else sorted({v for eq in eqs for v in free_vars(eq)})
    if len(eqs) != len(vars_):
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "The number of equations must match the number of unknowns")
    A = []
    b = []
    eq_latex = []
    for eq in eqs:
        f = simplify_expr(make_add([eq["left"], make_mul([eqQ(-1), eq["right"]])])) if eq.get("op") == "eq" else simplify_expr(eq)
        eq_latex.append("%s = %s" % (expression_to_latex(eq["left"]), expression_to_latex(eq["right"])) if eq.get("op") == "eq" else "%s = 0" % expression_to_latex(f))
        row = []
        for v in vars_:
            dv = simplify_expr(derivative_expr(f, v))
            if contains_var(dv, v) or any(name in vars_ for name in free_vars(dv)):
                raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Only linear systems are supported")
            row.append(value_from_expr(dv))
        mapping = {v: {"op": "q", "n": 0, "d": 1} for v in vars_}
        c_expr = simplify_expr(substitute_expr(f, mapping))
        for v in vars_:
            if contains_var(c_expr, v):
                raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Only linear systems are supported")
        c_val = value_from_expr(c_expr)
        if c_val[0] not in ("q", "f"):
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Only linear systems with numeric coefficients are supported")
        A.append(row)
        b.append(neg_v(c_val))
    sol = solve_linear_system(("m", A), ("v", b))
    steps = []
    steps.append({"title": "Write the system of equations", "latex": "\\begin{cases} %s \\end{cases}" % " \\\\ ".join(eq_latex)})
    aug = [A[i] + [b[i]] for i in range(len(A))]
    steps.append({"title": "Write the augmented matrix", "latex": matrix_augmented_latex(aug, True)})
    rref = matrix_rref(("m", aug))[1]
    steps.append({"title": "Reduce the matrix", "latex": matrix_augmented_latex(rref, True)})
    sol_latex = ",\\quad ".join("%s = %s" % (v, expression_to_latex(num_to_expr(sol[1][i]))) for i, v in enumerate(vars_))
    steps.append({"title": "Read the solution", "latex": sol_latex})
    return {"variables": vars_, "values": sol[1], "steps": steps}


# ---------------------------------------------------------------------------
# Symbolic call handlers: diff, integrate, limit, series, solve, simplify, ...
# ---------------------------------------------------------------------------
GL16_X = [0.0950125098376374, 0.2816035507792589, 0.4580167776572274, 0.6178762444026438,
          0.7554044083550030, 0.8656312023878318, 0.9445750230732326, 0.9894009349916499]
GL16_W = [0.1894506104550685, 0.1826034150449236, 0.1691565193950025, 0.1495959888165767,
          0.1246289712555339, 0.0951585116824928, 0.0622535239386479, 0.0271524594117541]


def gauss_legendre16(f, a: float, b: float) -> float:
    mid = (a + b) / 2
    half = (b - a) / 2
    total = 0.0
    for i in range(8):
        dx = half * GL16_X[i]
        total += GL16_W[i] * (f(mid + dx) + f(mid - dx))
    return total * half


def definite_integral_numeric(e, v: str, lo, hi, ctx):
    a = eval_float_expr(lo, ctx, None)
    b = eval_float_expr(hi, ctx, None)
    if a is None or b is None or abs(a.imag) > 1e-12 or abs(b.imag) > 1e-12:
        raise CalcError(ERROR_CODES["DOMAIN"], "Integration limits must be real numbers")

    def f(x):
        local_ctx = dict(ctx)
        vars_ = dict(ctx["variables"])
        vars_[v] = F(x)
        local_ctx["variables"] = vars_
        z = eval_float_expr(e, local_ctx, None)
        if z is None:
            raise CalcError(ERROR_CODES["FREE_VARIABLE"], "The integrand contains free variables")
        if abs(z.imag) > 1e-9:
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Numeric integration of complex values is not supported")
        return z.real

    return F(gauss_legendre16(f, a.real, b.real))


def definite_integral(e, v: str, lo, hi, ctx):
    anti = anti_derivative(e, v)
    if anti is not None:
        Fb = simplify_expr(substitute_expr(anti, {v: hi}))
        Fa = simplify_expr(substitute_expr(anti, {v: lo}))
        diff = simplify_expr(make_add([Fb, simplify_mul([eqQ(-1), Fa])]))
        if len(free_vars(diff)) == 0:
            try:
                val = eval_expr(diff, ctx)
                if val[0] != "s" or len(free_vars(val[1])) == 0:
                    return {"value": val, "anti": anti}
            except CalcError:
                pass
    return {"value": definite_integral_numeric(e, v, lo, hi, ctx), "anti": anti}


def limit_expr(e, v: str, point_expr, direction, ctx):
    try:
        direct = simplify_expr(substitute_expr(e, {v: point_expr}))
        if len(free_vars(direct)) == 0:
            val = eval_expr(direct, ctx)
            z = to_complex_float(val)
            if math.isfinite(z.real) and math.isfinite(z.imag):
                return val
    except CalcError:
        pass
    if e.get("op") == "div":
        u, w = e["args"]
        try:
            u0 = eval_expr(simplify_expr(substitute_expr(u, {v: point_expr})), ctx)
            w0 = eval_expr(simplify_expr(substitute_expr(w, {v: point_expr})), ctx)
            if is_zero_val(u0) and is_zero_val(w0):
                e2 = simplify_div(derivative_expr(u, v), derivative_expr(w, v))
                return limit_expr(e2, v, point_expr, direction, ctx)
        except CalcError:
            pass
    p = eval_float_expr(point_expr, ctx, None)
    if p is None or abs(p.imag) > 1e-12:
        raise CalcError(ERROR_CODES["DOMAIN"], "Limit point must be a real number")
    point = p.real

    def eval_at(x):
        local_ctx = dict(ctx)
        vars_ = dict(ctx["variables"])
        vars_[v] = F(x)
        local_ctx["variables"] = vars_
        return eval_float_expr(e, local_ctx, None)

    h = 1e-5
    try:
        if direction == "left":
            l = eval_at(point - h)
            if l is None:
                raise CalcError(ERROR_CODES["FREE_VARIABLE"], "The expression contains free variables")
            return C(l)
        if direction == "right":
            r = eval_at(point + h)
            if r is None:
                raise CalcError(ERROR_CODES["FREE_VARIABLE"], "The expression contains free variables")
            return C(r)
        l = eval_at(point - h)
        r = eval_at(point + h)
        if l is None or r is None:
            raise CalcError(ERROR_CODES["FREE_VARIABLE"], "The expression contains free variables")
        scale = max(1.0, abs(l))
        if abs(l - r) < 1e-2 * scale:
            return C((l + r) / 2)
        raise CalcError(ERROR_CODES["DOMAIN"], "The limit does not exist")
    except CalcError:
        raise
    except Exception:
        raise CalcError(ERROR_CODES["DOMAIN"], "The limit does not exist")


def series_expr(e, v: str, point_expr, order: int, ctx):
    terms = []
    deriv = e
    fact = 1
    for k in range(order + 1):
        at = simplify_expr(substitute_expr(deriv, {v: point_expr}))
        if len(free_vars(at)) == 0:
            try:
                coeff_val = eval_expr(at, ctx)
                coeff_expr = num_to_expr(coeff_val)
                term = simplify_div(coeff_expr, {"op": "q", "n": fact, "d": 1})
                if k > 0:
                    diff = simplify_add([{"op": "var", "name": v}, simplify_mul([eqQ(-1), point_expr])])
                    term = simplify_mul([term, simplify_pow(diff, {"op": "q", "n": k, "d": 1})])
                terms.append(term)
            except CalcError:
                pass
        if k < order:
            deriv = simplify_expr(derivative_expr(deriv, v))
            fact *= (k + 1)
    if not terms:
        return None
    return simplify_add(terms)


def faulhaber(degree: int, n_expr):
    n = n_expr
    one = EQ1()
    if degree == 0:
        return n
    if degree == 1:
        return simplify_div(simplify_mul([n, simplify_add([n, one])]), eqQ(2))
    if degree == 2:
        return simplify_div(simplify_mul([n, simplify_add([n, one]), simplify_add([simplify_mul([eqQ(2), n]), one])]), eqQ(6))
    if degree == 3:
        return simplify_pow(simplify_div(simplify_mul([n, simplify_add([n, one])]), eqQ(2)), eqQ(2))
    return None


def symbolic_sum_product(kind: str, body, var_name: str, start_expr, end_expr, ctx):
    start_v = end_v = None
    try:
        start_v = eval_expr(start_expr, ctx)
    except CalcError:
        start_v = None
    try:
        end_v = eval_expr(end_expr, ctx)
    except CalcError:
        end_v = None

    def as_int(v):
        if v and v[0] == "q" and v[1].denominator == 1:
            return v[1].numerator
        return None

    s, e = as_int(start_v), as_int(end_v)
    if s is not None and e is not None:
        if e - s > 10000:
            raise CalcError(ERROR_CODES["DOMAIN"], "The iteration count is too large")
        acc = Qzero() if kind == "sum" else Qone()
        for k in range(s, e + 1):
            sub = simplify_expr(substitute_expr(body, {var_name: {"op": "q", "n": k, "d": 1}}))
            val = eval_expr(sub, ctx)
            acc = add_v(acc, val) if kind == "sum" else mul_v(acc, val)
        return acc
    if kind == "sum" and end_expr.get("op") == "var" and s is not None:
        poly = poly_from_expr(expand_expr(body), var_name)
        if poly is not None:
            acc = EQ0()
            for i, c in enumerate(poly):
                if c == 0:
                    continue
                formula = faulhaber(i, end_expr)
                if formula is None:
                    return None
                acc = simplify_add([acc, simplify_mul([qval_to_expr(c), formula])])
            if s > 1:
                sub_total = EQ0()
                for i, c in enumerate(poly):
                    if c == 0:
                        continue
                    total = sum(k ** i for k in range(1, s))
                    sub_total = simplify_add([sub_total, simplify_mul([qval_to_expr(c), {"op": "q", "n": total, "d": 1}])])
                acc = simplify_add([acc, simplify_mul([eqQ(-1), sub_total])])
            return value_from_expr(acc)
    return None


def factor_expr(e, ctx):
    expanded = simplify_expr(expand_expr(e))
    fv = list(free_vars(expanded))
    if len(fv) != 1:
        return expanded
    v = fv[0]
    poly = poly_from_expr(expanded, v)
    if not poly or len(poly) <= 2:
        return expanded
    rational = rational_roots_q(poly)
    if not rational:
        return expanded
    current = poly
    roots = []
    for root in rational:
        acc = Fraction(0)
        for i in range(len(current) - 1, -1, -1):
            acc = acc * root + current[i]
        if acc != 0:
            continue
        roots.append(root)
        current, _ = poly_div_mod(current, [-root, Fraction(1)])
    if not roots:
        return expanded
    qprod = 1
    for r in roots:
        qprod *= r.denominator
    rest_scaled = poly_scale(current, Fraction(1, qprod))
    out = []
    for r in roots:
        out.append(poly_to_expr([Fraction(-r.numerator, 1), Fraction(r.denominator, 1)], v))
    if poly_degree(rest_scaled) > 0:
        out.append(poly_to_expr(rest_scaled, v))
    elif len(rest_scaled) == 1 and rest_scaled[0] != 1:
        out.insert(0, qval_to_expr(rest_scaled[0]))
    return simplify_mul(out)



# ---------------------------------------------------------------------------
# Partial fractions over the rationals
# ---------------------------------------------------------------------------
def poly_monic_q(p):
    t = poly_trim(p)
    if not t:
        return t
    return poly_scale(t, Fraction(1) / t[-1])


def poly_content_positive_q(p):
    t = poly_trim(p)
    if not t:
        return Fraction(0)
    lcm = 1
    for c in t:
        lcm = lcm * c.denominator // math.gcd(lcm, c.denominator)
    g = 0
    for c in t:
        g = math.gcd(g, abs(c.numerator * (lcm // c.denominator)))
    if g == 0:
        return Fraction(0)
    return Fraction(g, lcm)


def poly_primitive_parts_q(p):
    t = poly_trim(p)
    if not t:
        return {"scalar": Fraction(0), "poly": []}
    content = poly_content_positive_q(t)
    prim = [c / content for c in t]
    scalar = content
    if prim[-1] < 0:
        prim = [-c for c in prim]
        scalar = -scalar
    return {"scalar": scalar, "poly": poly_trim(prim)}


def poly_gcd_q(a, b):
    x, y = poly_trim(a), poly_trim(b)
    while y:
        _, r = poly_div_mod(x, y)
        x, y = y, r
    return poly_monic_q(x) if x else []


def poly_pow_q(p, n: int):
    acc = [Fraction(1)]
    for _ in range(n):
        acc = poly_mul(acc, p)
    return acc


def poly_extended_gcd_q(a, b):
    old_r, r = poly_trim(a), poly_trim(b)
    old_s, s = [Fraction(1)], []
    old_t, t = [], [Fraction(1)]
    while r:
        q, next_r = poly_div_mod(old_r, r)
        next_s = poly_sub(old_s, poly_mul(q, s))
        next_t = poly_sub(old_t, poly_mul(q, t))
        old_r, r = r, next_r
        old_s, s = s, next_s
        old_t, t = t, next_t
    return {"g": old_r, "s": old_s, "t": old_t}


def poly_inverse_mod_q(a, modulus):
    res = poly_extended_gcd_q(a, modulus)
    g = res["g"]
    if poly_degree(g) != 0:
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Partial fraction factors are not coprime")
    return poly_scale(res["s"], Fraction(1) / g[0])


def rational_from_expr(e, v: str):
    cap = 40

    def ok(r):
        if r and len(r["num"]) <= cap and len(r["den"]) <= cap:
            return r
        return None

    if not e:
        return None
    op = e.get("op")
    if op == "q":
        return {"num": poly_trim([Fraction(e["n"], e["d"])]), "den": [Fraction(1)]}
    if op == "f":
        try:
            return {"num": poly_trim([Fraction(str(e["v"]))]), "den": [Fraction(1)]}
        except (ValueError, OverflowError):
            return None
    if op == "var":
        return {"num": [Fraction(0), Fraction(1)], "den": [Fraction(1)]} if e["name"] == v else None
    if op == "neg":
        r = rational_from_expr(e["arg"], v)
        return ok({"num": poly_scale(r["num"], Fraction(-1)), "den": r["den"]}) if r else None
    if op == "add":
        acc = {"num": [], "den": [Fraction(1)]}
        for a in e["args"]:
            r = rational_from_expr(a, v)
            if not r:
                return None
            acc = ok({"num": poly_add(poly_mul(acc["num"], r["den"]), poly_mul(r["num"], acc["den"])),
                      "den": poly_mul(acc["den"], r["den"])})
            if not acc:
                return None
        return acc
    if op == "mul":
        acc = {"num": [Fraction(1)], "den": [Fraction(1)]}
        for a in e["args"]:
            r = rational_from_expr(a, v)
            if not r:
                return None
            acc = ok({"num": poly_mul(acc["num"], r["num"]), "den": poly_mul(acc["den"], r["den"])})
            if not acc:
                return None
        return acc
    if op == "div":
        a = rational_from_expr(e["args"][0], v)
        b = rational_from_expr(e["args"][1], v)
        if not a or not b or poly_is_zero(b["num"]):
            return None
        return ok({"num": poly_mul(a["num"], b["den"]), "den": poly_mul(a["den"], b["num"])})
    if op == "pow":
        ex = e["exp"]
        if ex.get("op") != "q" or ex.get("d") != 1:
            return None
        n = ex["n"]
        if n > 32 or n < -32:
            return None
        b = rational_from_expr(e["base"], v)
        if not b:
            return None
        if n >= 0:
            return ok({"num": poly_pow_q(b["num"], n), "den": poly_pow_q(b["den"], n)})
        if poly_is_zero(b["num"]):
            return None
        return ok({"num": poly_pow_q(b["den"], -n), "den": poly_pow_q(b["num"], -n)})
    return None


def rational_sqrt_q(q: Fraction):
    if q < 0:
        return None
    rn = math.isqrt(q.numerator)
    rd = math.isqrt(q.denominator)
    if rn * rn != q.numerator or rd * rd != q.denominator:
        return None
    return Fraction(rn, rd)


def factor_quartic_split_q(f):
    p = poly_trim(f)
    if len(p) != 5:
        return None
    lead = p[4]
    b, c, d, e = p[3] / lead, p[2] / lead, p[1] / lead, p[0] / lead
    r0 = (Fraction(4) * c * e - b * b * e) - d * d
    r1 = b * d - Fraction(4) * e
    r2 = -c
    resolvent = [r0, r1, r2, Fraction(1)]
    roots = []
    seen = set()
    for root in rational_roots_q(resolvent):
        if root in seen:
            continue
        seen.add(root)
        roots.append(root)
    for u in roots:
        pr = c - u
        disc1 = b * b - Fraction(4) * pr
        s1 = rational_sqrt_q(disc1)
        if s1 is None:
            continue
        disc2 = u * u - Fraction(4) * e
        s2 = rational_sqrt_q(disc2)
        if s2 is None:
            continue
        pcoef = (b + s1) / 2
        rcoef = (b - s1) / 2
        for sign in (1, -1):
            s2s = s2 if sign == 1 else -s2
            qcoef = (u + s2s) / 2
            scoef = (u - s2s) / 2
            if pcoef * scoef + qcoef * rcoef == d:
                f1 = [qcoef, pcoef, Fraction(1)]
                f2 = [scoef, rcoef, Fraction(1)]
                if poly_degree(f1) == 2 and poly_degree(f2) == 2:
                    return [poly_monic_q(f1), poly_monic_q(f2)]
    return None


def factor_monic_q(f):
    p = poly_trim(f)
    out = []
    if len(p) <= 1:
        return out
    for root in rational_roots_q(p):
        lin = [-root, Fraction(1)]
        quot, rem = poly_div_mod(p, lin)
        if not rem:
            out.append(lin)
            p = quot
    p = poly_trim(p)
    n = poly_degree(p)
    if n <= 0:
        return out
    monic = poly_monic_q(p)
    if n <= 3:
        out.append(monic)
        return out
    if n == 4:
        split = factor_quartic_split_q(monic)
        if split:
            out.extend(factor_monic_q(split[0]))
            out.extend(factor_monic_q(split[1]))
            return out
    out.append(monic)
    return out


def poly_factor_key(prim):
    return ",".join("%d/%d" % (c.numerator, c.denominator) for c in reversed(prim))


def factor_polynomial_q(qpoly):
    t = poly_trim(qpoly)
    if not t:
        return {"scalar": Fraction(0), "factors": []}
    if len(t) == 1:
        return {"scalar": t[0], "factors": []}
    parts = poly_primitive_parts_q(t)
    scalar = parts["scalar"]
    p = parts["poly"]
    factors = {}

    def add_factor(f):
        nonlocal scalar
        fp = poly_primitive_parts_q(f)
        scalar = scalar * fp["scalar"]
        key = poly_factor_key(fp["poly"])
        if key in factors:
            factors[key]["mult"] += 1
        else:
            factors[key] = {"poly": fp["poly"], "mult": 1}

    kx = 0
    while len(p) > 1 and p[0] == 0:
        p = p[1:]
        kx += 1
    if kx > 0:
        xpoly = [Fraction(0), Fraction(1)]
        factors[poly_factor_key(xpoly)] = {"poly": xpoly, "mult": kx}
    if len(p) > 1:
        lead = p[-1]
        scalar = scalar * lead
        monic = poly_scale(p, Fraction(1) / lead)
        for f in factor_monic_q(monic):
            add_factor(f)
    ordered = sorted(factors.values(), key=lambda item: poly_factor_key(item["poly"]))
    return {"scalar": scalar, "factors": ordered}


def partial_fraction_expr(e, variable: str):
    rat = rational_from_expr(e, variable)
    if not rat:
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Partial fractions require a rational function of a single variable")
    p = poly_trim(rat["num"])
    qd = poly_trim(rat["den"])
    if not qd:
        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
    if not p:
        return EQ0()
    g = poly_gcd_q(p, qd)
    if poly_degree(g) > 0:
        p, _ = poly_div_mod(p, g)
        qd, _ = poly_div_mod(qd, g)
    norm = poly_primitive_parts_q(qd)
    if not norm["poly"]:
        raise CalcError(ERROR_CODES["DIVISION_BY_ZERO"], "Division by zero")
    p = poly_scale(p, Fraction(1) / norm["scalar"])
    qd = norm["poly"]
    if len(qd) == 1:
        return simplify_expr(poly_to_expr(poly_scale(p, Fraction(1) / qd[0]), variable))
    quotient, remainder = poly_div_mod(p, qd)
    polynomial_part = poly_to_expr(quotient, variable) if quotient else EQ0()
    if not remainder:
        return simplify_expr(polynomial_part)
    factored = factor_polynomial_q(qd)
    prem = poly_scale(remainder, Fraction(1) / factored["scalar"])
    qprod = [Fraction(1)]
    for f in factored["factors"]:
        qprod = poly_mul(qprod, poly_pow_q(f["poly"], f["mult"]))
    terms = []
    for f in factored["factors"]:
        fp = f["poly"]
        m = f["mult"]
        qi = poly_pow_q(fp, m)
        mi, _ = poly_div_mod(qprod, qi)
        si = poly_inverse_mod_q(mi, qi)
        _, t = poly_div_mod(poly_mul(prem, si), qi)
        cj = []
        for _ in range(m):
            quot, rem = poly_div_mod(t, fp)
            cj.append(rem)
            t = quot
        for j in range(m):
            num_p = poly_trim(cj[j])
            if not num_p:
                continue
            power = m - j
            negative = num_p[-1] < 0
            if negative:
                num_p = [-c for c in num_p]
            num_expr = poly_to_expr(num_p, variable)
            den_expr = poly_to_expr(fp, variable)
            if power != 1:
                den_expr = simplify_pow(den_expr, {"op": "q", "n": power, "d": 1})
            term = simplify_div(num_expr, den_expr)
            if negative:
                term = simplify_mul([eqQ(-1), term])
            terms.append(term)
    parts_out = []
    if not is_zero_expr(polynomial_part):
        parts_out.append(polynomial_part)
    parts_out.extend(terms)
    return simplify_add(parts_out)


def var_name_from_arg(e):
    if not e:
        return None
    if e.get("op") == "var":
        return e["name"]
    return None


def eqs_are_identity_set(eq_exprs, vars_):
    if len(vars_) != 1:
        return False
    variable = vars_[0]
    for eq in eq_exprs:
        if eq.get("op") != "eq":
            return False
        l_var = eq["left"].get("op") == "var" and eq["left"]["name"] == variable and not contains_var(eq["right"], variable)
        r_var = eq["right"].get("op") == "var" and eq["right"]["name"] == variable and not contains_var(eq["left"], variable)
        if not (l_var or r_var):
            return False
    return True


def solve_equations_list(eq_exprs, var_names, ctx):
    vars_ = list(var_names) if var_names else sorted({v for eq in eq_exprs for v in free_vars(eq)})
    if eqs_are_identity_set(eq_exprs, vars_):
        values = []
        variable = vars_[0]
        for eq in eq_exprs:
            side = eq["right"] if (eq["left"].get("op") == "var" and eq["left"]["name"] == variable) else eq["left"]
            values.append(eval_expr(side, ctx))
        return ("solution", [(vars_[0], v) for v in values])
    res = solve_system_equations(eq_exprs, vars_, ctx)
    return attach_steps(("solution", list(zip(res["variables"], res["values"]))), res["steps"])


def eval_symbolic_call(lname: str, arg_exprs, ctx):
    name = lname.lower()
    if name in ("diff", "derivative"):
        if len(arg_exprs) < 1 or len(arg_exprs) > 3:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "diff expects an expression, an optional variable and an optional order")
        expr = arg_exprs[0]
        variable = var_name_from_arg(arg_exprs[1]) if len(arg_exprs) > 1 else None
        if not variable:
            fv = sorted(free_vars(expr))
            if len(fv) == 1:
                variable = fv[0]
            elif len(fv) == 0:
                variable = "x"
            else:
                raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Specify the variable to differentiate with respect to (found %s)" % ", ".join(fv))
        order = 1
        if len(arg_exprs) > 2:
            ov = eval_expr(arg_exprs[2], ctx)
            if ov[0] != "q" or ov[1].denominator != 1 or ov[1].numerator < 1:
                raise CalcError(ERROR_CODES["DOMAIN"], "Derivative order must be a positive integer")
            order = ov[1].numerator
            if order > 10:
                raise CalcError(ERROR_CODES["DOMAIN"], "Derivative order is too large")
        d = expr
        for _ in range(order):
            d = derivative_expr(d, variable)
        d = simplify_expr(d)
        return value_from_expr(d)
    if name in ("integrate", "integral"):
        if len(arg_exprs) < 1 or len(arg_exprs) > 4:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "integrate expects an expression and optional variable and limits")
        expr = arg_exprs[0]
        variable = None
        lower = upper = None
        if len(arg_exprs) == 2 and arg_exprs[1].get("op") == "vector":
            items = arg_exprs[1]["items"]
            variable = var_name_from_arg(items[0]) if items else None
            lower = items[1] if len(items) > 1 else None
            upper = items[2] if len(items) > 2 else None
        else:
            if len(arg_exprs) > 1:
                variable = var_name_from_arg(arg_exprs[1])
            lower = arg_exprs[2] if len(arg_exprs) > 2 else None
            upper = arg_exprs[3] if len(arg_exprs) > 3 else None
        if not variable:
            fv = sorted(free_vars(expr))
            if len(fv) == 1:
                variable = fv[0]
            elif len(fv) == 0:
                variable = "x"
            else:
                raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Specify the integration variable (found %s)" % ", ".join(fv))
        if lower is not None and upper is not None:
            res = definite_integral(expr, variable, lower, upper, ctx)
            steps = []
            if res["anti"] is not None and all(name == variable for name in free_vars(res["anti"])):
                steps.append({
                    "title": "Find an antiderivative",
                    "latex": "\\int %s \\, d%s = %s + C" % (expression_to_latex(expr), variable, expression_to_latex(res["anti"])),
                })
                steps.append({
                    "title": "Evaluate between the limits",
                    "latex": "\\left[%s\\right]_{%s}^{%s} = %s" % (expression_to_latex(res["anti"]), expression_to_latex(lower), expression_to_latex(upper), expression_to_latex(num_to_expr(res["value"]))),
                })
            else:
                steps.append({
                    "title": "Integrate numerically",
                    "latex": "\\int_{%s}^{%s} %s \\, d%s \\approx %s" % (expression_to_latex(lower), expression_to_latex(upper), expression_to_latex(expr), variable, expression_to_latex(num_to_expr(res["value"]))),
                })
            val = res["value"]
            return attach_steps(val, steps)
        anti = anti_derivative(expr, variable)
        if anti is None:
            raise CalcError(ERROR_CODES["NO_CLOSED_FORM"], "No closed-form antiderivative was found")
        out = value_from_expr(anti)
        return attach_steps(out, [{"title": "Find an antiderivative", "latex": "\\int %s \\, d%s = %s + C" % (expression_to_latex(expr), variable, expression_to_latex(anti))}])
    if name == "limit":
        if len(arg_exprs) < 3:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "limit expects an expression, a variable and a point")
        variable = var_name_from_arg(arg_exprs[1])
        if not variable:
            raise CalcError(ERROR_CODES["SYNTAX"], "limit expects a variable as its second argument")
        direction = None
        if len(arg_exprs) > 3:
            direction = var_name_from_arg(arg_exprs[3]) or (arg_exprs[3].get("text") if arg_exprs[3].get("op") == "text" else None)
        return limit_expr(arg_exprs[0], variable, arg_exprs[2], direction, ctx)
    if name == "series":
        if len(arg_exprs) < 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "series expects an expression")
        expr = arg_exprs[0]
        variable = var_name_from_arg(arg_exprs[1]) if len(arg_exprs) > 1 else None
        if not variable:
            fv = sorted(free_vars(expr))
            variable = fv[0] if len(fv) == 1 else "x"
        point = arg_exprs[2] if len(arg_exprs) > 2 else EQ0()
        order = 5
        if len(arg_exprs) > 3:
            ov = eval_expr(arg_exprs[3], ctx)
            if ov[0] != "q" or ov[1].denominator != 1 or ov[1].numerator < 0 or ov[1].numerator > 30:
                raise CalcError(ERROR_CODES["DOMAIN"], "Series order must be an integer between 0 and 30")
            order = ov[1].numerator
        s = series_expr(expr, variable, point, order, ctx)
        if s is None:
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Could not compute the series expansion")
        return value_from_expr(s)
    if name == "solve":
        if len(arg_exprs) < 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "solve expects an equation")
        first = arg_exprs[0]
        if first.get("op") == "vector":
            eqs = first["items"]
            vars_ = None
            if len(arg_exprs) > 1:
                if arg_exprs[1].get("op") == "vector":
                    vars_ = [v for v in (var_name_from_arg(x) for x in arg_exprs[1]["items"]) if v]
                else:
                    vn = var_name_from_arg(arg_exprs[1])
                    if vn:
                        vars_ = [vn]
            return solve_equations_list(eqs, vars_, ctx)
        if len(arg_exprs) >= 2 and all(a.get("op") == "eq" for a in arg_exprs):
            return solve_equations_list(arg_exprs, None, ctx)
        eq_expr = first
        variable = var_name_from_arg(arg_exprs[1]) if len(arg_exprs) > 1 else None
        if not variable and len(arg_exprs) > 1 and arg_exprs[1].get("op") == "vector" and arg_exprs[1]["items"]:
            variable = var_name_from_arg(arg_exprs[1]["items"][0])
        if eq_expr.get("op") == "eq":
            body = simplify_expr(make_add([eq_expr["left"], simplify_mul([eqQ(-1), eq_expr["right"]])]))
        else:
            body = simplify_expr(eq_expr)
        if not variable:
            fv = sorted(free_vars(body))
            if len(fv) == 1:
                variable = fv[0]
            elif len(fv) == 0:
                variable = "x"
            else:
                raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Specify the variable to solve for (found %s)" % ", ".join(fv))
        res = solve_single_equation(body, variable, ctx)
        return attach_steps(("solution", [(variable, r) for r in res["roots"]]), res["steps"])
    if name == "simplify":
        if len(arg_exprs) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "simplify expects one expression")
        return value_from_expr(simplify_expr(arg_exprs[0]))
    if name == "expand":
        if len(arg_exprs) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "expand expects one expression")
        return value_from_expr(expand_expr(arg_exprs[0]))
    if name == "factor":
        if len(arg_exprs) != 1:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "factor expects one expression")
        return value_from_expr(factor_expr(arg_exprs[0], ctx))
    if name in ("partfrac", "apart", "partfractions", "partialfraction", "partialfractions",
                "partial_fraction", "partial_fractions"):
        if len(arg_exprs) < 1 or len(arg_exprs) > 2:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "partfrac expects an expression and an optional variable")
        expr = arg_exprs[0]
        variable = None
        if len(arg_exprs) > 1:
            variable = var_name_from_arg(arg_exprs[1])
            if not variable:
                raise CalcError(ERROR_CODES["SYNTAX"], "partfrac expects a variable as its second argument")
        vars_ = sorted(free_vars(expr))
        if variable:
            if any(n != variable for n in vars_):
                raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Partial fractions require a rational function of a single variable")
        elif len(vars_) > 1:
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Partial fractions require a rational function of a single variable")
        else:
            variable = vars_[0] if len(vars_) == 1 else "x"
        return value_from_expr(partial_fraction_expr(expr, variable))
    if name in ("substitute", "subs"):
        if len(arg_exprs) < 3:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "substitute expects an expression, a variable and a value")
        mapping = {}
        i = 1
        while i + 1 < len(arg_exprs):
            vn = var_name_from_arg(arg_exprs[i])
            if not vn:
                raise CalcError(ERROR_CODES["SYNTAX"], "substitute expects variable names")
            mapping[vn] = arg_exprs[i + 1]
            i += 2
        return value_from_expr(simplify_expr(substitute_expr(arg_exprs[0], mapping)))
    if name in ("sum", "product", "prod"):
        if len(arg_exprs) < 4:
            raise CalcError(ERROR_CODES["WRONG_ARITY"], "%s expects an expression, a variable and two bounds" % name)
        variable = var_name_from_arg(arg_exprs[1])
        if not variable:
            raise CalcError(ERROR_CODES["SYNTAX"], "%s expects a variable as its second argument" % name)
        res = symbolic_sum_product("sum" if name == "sum" else "product", arg_exprs[0], variable, arg_exprs[2], arg_exprs[3], ctx)
        if res is None:
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Could not evaluate the %s" % name)
        return res
    raise CalcError(ERROR_CODES["UNKNOWN_FUNCTION"], "Unknown function: %s" % name)


def attach_steps(v, steps):
    if not steps:
        return v
    return SteppedValue(v, steps)


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------
class SteppedValue(tuple):
    """Tuple value carrying optional step metadata for the result report."""

    def __new__(cls, value, steps):
        obj = super().__new__(cls, value)
        obj.steps = steps
        return obj


def _steps_of(v):
    return list(getattr(v, "steps", []) or [])


def place_digits(neg: bool, digits: str, e: int, style: str) -> str:
    if style == "normal":
        if e >= 0:
            if e + 1 >= len(digits):
                out = digits + "0" * (e + 1 - len(digits))
            else:
                out = digits[:e + 1] + "." + digits[e + 1:]
        else:
            out = "0." + "0" * (-e - 1) + digits
        if "." in out:
            out = out.rstrip("0").rstrip(".")
    else:
        exp_out = (e // 3) * 3 if style == "engineering" else e
        int_digits = e - exp_out + 1
        if int_digits <= 0:
            mant = "0." + "0" * (-int_digits) + digits
        elif int_digits >= len(digits):
            mant = digits + "0" * (int_digits - len(digits))
        else:
            mant = digits[:int_digits] + "." + digits[int_digits:]
        if "." in mant:
            mant = mant.rstrip("0").rstrip(".")
        out = "%se%s%d" % (mant, "+" if exp_out >= 0 else "", exp_out)
    return ("-" if neg else "") + out



_BIGINT_CHUNK_DIGITS = 1000
_BIGINT_CHUNK_BASE = 10 ** _BIGINT_CHUNK_DIGITS


def _int_to_decimal_str(value: int) -> str:
    """Decimal text for an integer of any size (Python caps int-to-str at 4300 digits)."""
    if value < 0:
        return "-" + _int_to_decimal_str(-value)
    if value < 10 ** 18:
        return str(value)
    chunks = []
    while value:
        value, rem = divmod(value, _BIGINT_CHUNK_BASE)
        chunks.append(rem)
    out = [str(chunks[-1])]
    for chunk in reversed(chunks[:-1]):
        out.append(str(chunk).rjust(_BIGINT_CHUNK_DIGITS, "0"))
    return "".join(out)


def _decimal_digit_count(value: int) -> int:
    value = abs(value)
    if value < 10:
        return 1
    estimate = (value.bit_length() * 30103) // 100000 + 1
    if value < 10 ** (estimate - 1):
        estimate -= 1
    elif value >= 10 ** estimate:
        estimate += 1
    return estimate



def normalize_rounding_option(mode) -> str:
    if mode is None:
        return "half-up"
    compact = re.sub(r"[-_\s]", "", str(mode).strip().lower())
    if compact in ("halfawayfromzero", "halfup", "awayfromzero"):
        return "half-up"
    if compact in ("halfeven", "halfevenrounding", "bankers"):
        return "half-even"
    if compact in ("truncate", "trunc", "towardzero"):
        return "trunc"
    return "half-up"


def _round_scaled(num: int, den: int, mode: str) -> int:
    # num >= 0, den > 0
    q, r = divmod(num, den)
    if r == 0 or mode == "trunc":
        return q
    twice = 2 * r
    if twice < den:
        return q
    if twice > den:
        return q + 1
    if mode == "half-even":
        return q if q % 2 == 0 else q + 1
    return q + 1


def format_from_rational(q: Fraction, precision: int, style: str, rounding: str = "half-up") -> str:
    if q == 0:
        return "0"
    neg = q < 0
    n = abs(q.numerator)
    d = q.denominator
    e = _decimal_digit_count(n) - _decimal_digit_count(d)

    def cmp_pow(k: int) -> int:
        if k >= 0:
            rhs = d * (10 ** k)
            return -1 if n < rhs else (1 if n > rhs else 0)
        lhs = n * (10 ** (-k))
        return -1 if lhs < d else (1 if lhs > d else 0)

    while cmp_pow(e) < 0:
        e -= 1
    while cmp_pow(e + 1) >= 0:
        e += 1
    use_style = style
    if style == "normal" and (e >= 21 or e <= -10):
        use_style = "scientific"
    p = max(1, precision)
    k = p - 1 - e
    if k >= 0:
        num = n * (10 ** k)
        scaled = _round_scaled(num, d, rounding)
    else:
        den = d * (10 ** (-k))
        scaled = _round_scaled(n, den, rounding)
    limit = 10 ** p
    if scaled >= limit:
        scaled //= 10
        e += 1
    digits = str(scaled)
    if len(digits) > p:
        digits = digits[:p]
    digits = digits.ljust(p, "0")
    return place_digits(neg, digits, e, use_style)


def format_from_float(v: float, precision: int, style: str, rounding: str = "half-up") -> str:
    if v == 0:
        return "0"
    neg = v < 0
    p = max(1, precision)
    s = format(abs(v), ".%de" % (p - 1))
    mant, exp_part = s.split("e")
    e = int(exp_part)
    digits = mant.replace(".", "")
    if len(digits) < p:
        digits = digits.ljust(p, "0")
    if len(digits) > p:
        digits = digits[:p]
    use_style = style
    if style == "normal" and (e >= 21 or e <= -10):
        use_style = "scientific"
    return place_digits(neg, digits, e, use_style)


def format_q_exact(q) -> str:
    n, d = q.numerator, q.denominator
    if d == 1:
        return _int_to_decimal_str(n)
    return "%s/%s" % (_int_to_decimal_str(n), _int_to_decimal_str(d))


def complex_exact_string(re_q, im_q) -> str:
    if im_q == 0:
        return format_q_exact(re_q)
    im_abs = abs(im_q)
    im_str = format_q_exact(im_abs)
    im_part = "i" if im_str == "1" else "%si" % im_str
    if re_q == 0:
        return ("-" if im_q < 0 else "") + im_part
    return "%s%s%s" % (format_q_exact(re_q), "-" if im_q < 0 else "+", im_part)


def complex_decimal_string(re, im, precision: int, style: str, rounding: str = "half-up") -> str:
    if im == 0:
        return format_from_rational(re, precision, style, rounding)
    im_abs = abs(im)
    im_str = format_from_rational(im_abs, precision, style, rounding)
    im_part = "i" if im_str == "1" else "%si" % im_str
    if re == 0:
        return ("-" if im < 0 else "") + im_part
    return "%s%s%s" % (format_from_rational(re, precision, style, rounding), "-" if im < 0 else "+", im_part)


def format_value_exact(v) -> str:
    k = v[0]
    if k == "q":
        return format_q_exact(v[1])
    if k == "f":
        return format_from_float(v[1], 12, "normal")
    if k == "g":
        return complex_exact_string(v[1], v[2])
    if k == "c":
        z = v[1]
        re_str = format_from_float(z.real, 12, "normal")
        im_abs = format_from_float(abs(z.imag), 12, "normal")
        im_part = "i" if im_abs == "1" else "%si" % im_abs
        if z.real == 0:
            return ("-" if z.imag < 0 else "") + im_part
        return "%s%s%s" % (re_str, "-" if z.imag < 0 else "+", im_part)
    if k == "s":
        return expr_to_text(v[1])
    if k == "b":
        return "true" if v[1] else "false"
    if k == "t":
        return v[1]
    if k == "v":
        return "[" + ", ".join(format_value_exact(x) for x in v[1]) + "]"
    if k == "m":
        return "[" + ", ".join("[" + ", ".join(format_value_exact(x) for x in r) + "]" for r in v[1]) + "]"
    if k == "solution":
        return ", ".join("%s = %s" % (var, format_value_exact(val)) for var, val in v[1])
    return str(v)


def _decimal_pi(prec: int) -> Decimal:
    # Machin's formula: pi/4 = 4*atan(1/5) - atan(1/239)
    with localcontext() as ctx:
        ctx.prec = prec + 20

        def atan_inv(n: int) -> Decimal:
            x = Decimal(1) / Decimal(n)
            x2 = x * x
            term = x
            total = x
            k = 1
            while True:
                term = -term * x2
                add = term / Decimal(2 * k + 1)
                if add == 0:
                    break
                total += add
                k += 1
                if abs(add) < Decimal(10) ** (-(prec + 15)):
                    break
            return total

        pi = Decimal(4) * (Decimal(4) * atan_inv(5) - atan_inv(239))
        return +pi


def _decimal_from_expr(e, prec: int):
    with localcontext() as ctx:
        ctx.prec = prec + 25

        def rec(node):
            if not node:
                return None
            op = node.get("op")
            if op == "q":
                return Decimal(node["n"]) / Decimal(node["d"])
            if op == "f":
                return Decimal(repr(float(node["v"])))
            if op == "const":
                name = node.get("name")
                if name == "pi":
                    return _decimal_pi(prec)
                if name == "e":
                    return Decimal(1).exp()
                if name == "tau":
                    return _decimal_pi(prec) * 2
                if name == "phi":
                    return (Decimal(1) + Decimal(5).sqrt()) / 2
                return None
            if op == "var":
                return None
            if op == "neg":
                a = rec(node["arg"])
                return None if a is None else -a
            if op == "add":
                acc = Decimal(0)
                for a in node["args"]:
                    v = rec(a)
                    if v is None:
                        return None
                    acc += v
                return acc
            if op == "mul":
                acc = Decimal(1)
                for a in node["args"]:
                    v = rec(a)
                    if v is None:
                        return None
                    acc *= v
                return acc
            if op == "div":
                a, b = rec(node["args"][0]), rec(node["args"][1])
                if a is None or b is None or b == 0:
                    return None
                return a / b
            if op == "pow":
                a, b = rec(node["base"]), rec(node["exp"])
                if a is None or b is None:
                    return None
                try:
                    if b == b.to_integral_value() and abs(b) <= 100000:
                        return a ** int(b)
                    return (a.ln() * b).exp()
                except Exception:
                    return None
            if op == "fact":
                a = rec(node["arg"])
                if a is None or a != a.to_integral_value() or a < 0 or a > 170:
                    return None
                n = int(a)
                f = Decimal(1)
                for i in range(2, n + 1):
                    f *= i
                return f
            if op == "call":
                name = str(node.get("name", "")).lower()
                args = [rec(a) for a in node["args"]]
                if any(a is None for a in args):
                    return None
                try:
                    if name == "sqrt":
                        return args[0].sqrt()
                    if name == "cbrt":
                        return args[0] ** (Decimal(1) / 3)
                    if name == "nthroot":
                        n = args[1]
                        if n != n.to_integral_value() or n <= 0:
                            return None
                        return args[0] ** (Decimal(1) / int(n))
                    if name == "exp":
                        return args[0].exp()
                    if name == "ln":
                        return args[0].ln()
                    if name in ("log10", "lg"):
                        return args[0].log10()
                    if name == "log":
                        return args[0].log10() if len(args) == 1 else args[0].ln() / args[1].ln()
                    if name == "abs":
                        return abs(args[0])
                    if name == "sin":
                        return args[0].sin()
                    if name == "cos":
                        return args[0].cos()
                    if name == "tan":
                        return args[0].tan()
                    return None
                except Exception:
                    return None
            return None

        try:
            return rec(e)
        except Exception:
            return None


def format_symbolic_high_precision(e, precision: int, style: str, rounding: str):
    try:
        value = _decimal_from_expr(e, precision)
        if value is None:
            return None
        if value == 0:
            return "0"
        rmode = {"half-up": ROUND_HALF_UP, "half-even": ROUND_HALF_EVEN, "trunc": ROUND_DOWN}.get(rounding, ROUND_HALF_UP)
        with localcontext() as ctx:
            ctx.prec = precision + 20
            ctx.rounding = rmode
            v = +value
            exp = v.adjusted()
            scaled = v.scaleb(precision - 1 - exp)
            digits_int = int(scaled.to_integral_value(rounding=rmode))
            if digits_int >= 10 ** precision:
                digits_int //= 10
                exp += 1
            digits = str(digits_int).ljust(precision, "0")[:precision]
            use_style = style
            if style == "normal" and (exp >= 21 or exp <= -10):
                use_style = "scientific"
            return place_digits(v < 0, digits, exp, use_style)
    except Exception:
        return None


def format_value_decimal(v, precision: int, style: str, rounding: str = "half-up"):
    k = v[0]
    if k == "q":
        return format_from_rational(v[1], precision, style, rounding)
    if k == "f":
        return format_from_float(v[1], precision, style, rounding)
    if k == "g":
        return complex_decimal_string(v[1], v[2], precision, style, rounding)
    if k == "c":
        z = v[1]
        re_str = format_from_float(z.real, precision, style, rounding)
        im_abs = format_from_float(abs(z.imag), precision, style, rounding)
        im_part = "i" if im_abs == "1" else "%si" % im_abs
        if z.real == 0:
            return ("-" if z.imag < 0 else "") + im_part
        return "%s%s%s" % (re_str, "-" if z.imag < 0 else "+", im_part)
    if k == "s":
        if free_vars(v[1]):
            return None
        if precision > 15:
            high = format_symbolic_high_precision(v[1], precision, style, rounding)
            if high is not None:
                return high
        try:
            z = eval_float_expr(v[1], {"angleMode": "rad", "complex": True, "variables": {}, "functions": {}}, None)
            if z is None:
                return None
            scale = max(1.0, abs(z.real))
            if abs(z.imag) < 1e-12 * scale:
                return format_from_float(z.real, precision, style)
            re_str = format_from_float(z.real, precision, style)
            im_abs = format_from_float(abs(z.imag), precision, style)
            im_part = "i" if im_abs == "1" else "%si" % im_abs
            if abs(z.real) < 1e-300:
                return ("-" if z.imag < 0 else "") + im_part
            return "%s%s%s" % (re_str, "-" if z.imag < 0 else "+", im_part)
        except CalcError:
            return None
    if k == "b":
        return "true" if v[1] else "false"
    if k == "t":
        return v[1]
    if k == "v":
        return "[" + ", ".join(format_value_decimal(x, precision, style) for x in v[1]) + "]"
    if k == "m":
        return "[" + ", ".join("[" + ", ".join(format_value_decimal(x, precision, style) for x in r) + "]" for r in v[1]) + "]"
    if k == "solution":
        return ", ".join("%s = %s" % (var, format_value_decimal(val, precision, style)) for var, val in v[1])
    return str(v)


def format_value_latex(v) -> str:
    k = v[0]
    if k == "q":
        return expression_to_latex(qval_to_expr(v[1]))
    if k == "f":
        return latex_float(v[1], 12)
    if k == "g":
        re_q, im_q = v[1], v[2]
        if im_q == 0:
            return expression_to_latex(qval_to_expr(re_q))
        im_abs = abs(im_q)
        im_str = format_q_exact(im_abs)
        im_latex = "i" if im_str == "1" else "%si" % expression_to_latex(qval_to_expr(im_abs))
        if re_q == 0:
            return ("-" if im_q < 0 else "") + im_latex
        return "%s %s %s" % (expression_to_latex(qval_to_expr(re_q)), "-" if im_q < 0 else "+", im_latex)
    if k == "c":
        z = v[1]
        re = latex_float(z.real, 12)
        im_abs = latex_float(abs(z.imag), 12)
        im_part = "i" if im_abs == "1" else "%si" % im_abs
        if z.real == 0:
            return ("-" if z.imag < 0 else "") + im_part
        return "%s %s %s" % (re, "-" if z.imag < 0 else "+", im_part)
    if k == "s":
        return expression_to_latex(v[1])
    if k == "b":
        return "\\mathrm{true}" if v[1] else "\\mathrm{false}"
    if k == "t":
        return "\\text{%s}" % v[1]
    if k == "v":
        return "\\begin{pmatrix}" + " \\\\ ".join(format_value_latex(x) for x in v[1]) + "\\end{pmatrix}"
    if k == "m":
        return "\\begin{pmatrix}" + " \\\\ ".join(" & ".join(format_value_latex(x) for x in r) for r in v[1]) + "\\end{pmatrix}"
    if k == "solution":
        return ",\\quad ".join("%s = %s" % (var, format_value_latex(val)) for var, val in v[1])
    return str(v)


def value_kind(v) -> str:
    k = v[0]
    if k in ("q", "f"):
        return "number"
    if k == "g":
        return "complex" if v[2] != 0 else "number"
    if k == "c":
        return "complex" if v[1].imag != 0 else "number"
    if k == "s":
        return "equation" if v[1].get("op") == "eq" else "symbolic"
    if k == "b":
        return "boolean"
    if k == "t":
        return "text"
    if k == "v":
        return "vector"
    if k == "m":
        return "matrix"
    if k == "solution":
        return "solution"
    return "value"


def serialize_value(v):
    k = v[0]
    if k == "q":
        q = v[1]
        return {"type": "rational", "n": _int_to_decimal_str(q.numerator), "d": _int_to_decimal_str(q.denominator)}
    if k == "f":
        return {"type": "float", "value": v[1]}
    if k == "g":
        return {"type": "complex_rational", "re": _int_to_decimal_str(v[1].numerator),
                "im": _int_to_decimal_str(v[2].numerator), "d": _int_to_decimal_str(v[1].denominator)}
    if k == "c":
        return {"type": "complex", "re": v[1].real, "im": v[1].imag}
    if k == "s":
        return {"type": "symbolic", "text": expr_to_text(v[1]), "latex": expression_to_latex(v[1])}
    if k == "b":
        return {"type": "boolean", "value": v[1]}
    if k == "t":
        return {"type": "text", "value": v[1]}
    if k == "v":
        return {"type": "vector", "items": [serialize_value(x) for x in v[1]]}
    if k == "m":
        return {"type": "matrix", "rows": [[serialize_value(x) for x in r] for r in v[1]]}
    if k == "solution":
        return {"type": "solution", "solutions": [{"variable": var, "value": serialize_value(val)} for var, val in v[1]]}
    return {"type": "value"}


def format_value(v, **options) -> dict:
    precision = options.get("precision", 12)
    precision = max(1, min(10000, int(precision))) if isinstance(precision, (int, float)) else 12
    style = options.get("numberFormat", options.get("format", "normal"))
    if style not in ("normal", "scientific", "engineering"):
        style = "normal"
    rounding = normalize_rounding_option(options.get("rounding"))
    return {
        "kind": value_kind(v),
        "exact": format_value_exact(v),
        "decimal": format_value_decimal(v, precision, style, rounding),
        "latex": format_value_latex(v),
        "value": serialize_value(v),
    }


# ---------------------------------------------------------------------------
# Top-level evaluation API
# ---------------------------------------------------------------------------
def coerce_option_value(v):
    if isinstance(v, tuple) and v and v[0] in ("q", "g", "f", "c", "s", "m", "v", "t", "b"):
        return v
    if isinstance(v, bool):
        return ("b", v)
    if isinstance(v, int):
        return Qint(v)
    if isinstance(v, float):
        try:
            return ("q", Fraction(str(v)))
        except (ValueError, OverflowError):
            return F(v)
    if isinstance(v, str):
        ctx = {"angleMode": "rad", "complex": True, "variables": {}, "functions": {}, "precision": 12}
        e = parse_plain(v, ctx)
        return eval_expr(e, ctx)
    if isinstance(v, (list, tuple)):
        items = [coerce_option_value(x) for x in v]
        if items and all(x[0] == "v" for x in items):
            return ("m", [x[1] for x in items])
        return ("v", items)
    raise CalcError(ERROR_CODES["NOT_A_NUMBER"], "Unsupported variable value")


def normalize_angle_mode(mode) -> str:
    m = str(mode or "rad").lower()
    if m in ("deg", "degree", "degrees"):
        return "deg"
    if m in ("grad", "gradian", "gradians"):
        return "grad"
    return "rad"


def make_context(options: dict):
    options = options or {}
    precision = options.get("precision", 12)
    if not isinstance(precision, (int, float)) or isinstance(precision, bool):
        precision = 12
    precision = max(1, min(10000, int(precision)))
    fmt = options.get("numberFormat", options.get("format", "normal"))
    if fmt not in ("normal", "scientific", "engineering"):
        fmt = "normal"
    rounding = normalize_rounding_option(options.get("rounding"))
    exact = options.get("exact", True) is not False
    base = str(options.get("base", "dec") or "dec").lower()
    if base not in ("dec", "bin", "oct", "hex"):
        base = "dec"
    word_size = options.get("wordSize", 32)
    if isinstance(word_size, bool) or not isinstance(word_size, int) or word_size <= 0 or word_size > 65536:
        word_size = 32
    seed = options.get("seed", 20240501)
    try:
        seed = int(seed) & 0xFFFFFFFF
    except (TypeError, ValueError):
        seed = 20240501
    ctx = {
        "angleMode": normalize_angle_mode(options.get("angleMode")),
        "complex": options.get("complex", True) is not False,
        "precision": precision,
        "numberFormat": fmt,
        "rounding": rounding,
        "exact": exact,
        "base": base,
        "wordSize": word_size,
        "variables": {},
        "functions": {},
        "seed": seed,
        "rngState": seed,
        "realRoots": options.get("realRoots") is True,
        "implicitMultiplication": "left" if options.get("implicitMultiplication") == "left" else "standard",
    }
    if isinstance(options.get("variables"), dict):
        for name, val in options["variables"].items():
            ctx["variables"][str(name)] = coerce_option_value(val)
    if isinstance(options.get("functions"), dict):
        for name, definition in options["functions"].items():
            if isinstance(definition, dict) and isinstance(definition.get("params"), list):
                body = definition.get("body")
                if isinstance(body, str):
                    body = parse_plain(body, ctx)
                ctx["functions"][str(name)] = {"params": [str(p) for p in definition["params"]], "body": body}
            elif isinstance(definition, str):
                m = re.match(r"^\s*\(?([A-Za-z][A-Za-z0-9_,\s]*)\)?\s*(?:=|=>)\s*([\s\S]+)$", definition)
                if m:
                    params = [p.strip() for p in m.group(1).split(",") if p.strip()]
                    ctx["functions"][str(name)] = {"params": params, "body": parse_plain(m.group(2), ctx)}
    return ctx


def serialize_variable_value(v):
    k = v[0]
    if k == "q":
        return format_q_exact(v[1])
    if k == "f":
        return format_from_float(v[1], 15, "normal")
    if k == "g":
        return complex_exact_string(v[1], v[2])
    if k == "c":
        return "(%r) + (%r)i" % (v[1].real, v[1].imag)
    if k == "s":
        return expr_to_text(v[1])
    if k == "v":
        return [serialize_variable_value(x) for x in v[1]]
    if k == "m":
        return [[serialize_variable_value(x) for x in r] for r in v[1]]
    return format_value_exact(v)


def serialize_context(ctx):
    variables = {k: serialize_variable_value(v) for k, v in ctx["variables"].items()}
    functions = {k: {"params": fn["params"], "body": expr_to_text(fn["body"])} for k, fn in ctx["functions"].items()}
    return variables, functions


def split_statements(src: str):
    out = []
    depth = 0
    cur = []
    for ch in src:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if depth == 0 and ch in ";\n":
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return out


def format_report(value, ctx, options=None):
    formatted = format_value(value, precision=ctx["precision"], numberFormat=ctx["numberFormat"], rounding=ctx.get("rounding", "half-up"))
    report = {
        "ok": True,
        "kind": formatted["kind"],
        "exact": formatted["exact"],
        "decimal": formatted["decimal"],
        "latex": formatted["latex"],
        "steps": _steps_of(value),
        "value": formatted["value"],
        "angleMode": ctx["angleMode"],
        "precision": ctx["precision"],
        "numberFormat": ctx["numberFormat"],
    }
    return report


def evaluate_statement(text: str, ctx, options: dict):
    text = text.strip()
    if not text:
        raise CalcError(ERROR_CODES["SYNTAX"], "Empty expression")
    if text.startswith("{") and text.endswith("}"):
        inner = text[1:-1]
        parts = [p.strip() for p in split_top_level(inner, ",") if p.strip()]
        if len(parts) > 1:
            exprs = [parse_source_to_expr(p, ctx) for p in parts]
            if all(e.get("op") == "eq" for e in exprs):
                sol = solve_equations_list(exprs, None, ctx)
                return format_report(sol, ctx, options)
    fn_match = re.match(r"^([A-Za-z][A-Za-z0-9_]*)\s*\(([A-Za-z][A-Za-z0-9_,\s]*)\)\s*=(?!=)([\s\S]+)$", text)
    if fn_match and (fn_match.group(1).lower() in FUNCTION_SET or is_constant_name(fn_match.group(1))):
        fn_match = None
    if fn_match:
        name = fn_match.group(1)
        params = [p.strip() for p in fn_match.group(2).split(",") if p.strip()]
        body = parse_source_to_expr(fn_match.group(3), ctx)
        ctx["functions"][name] = {"params": params, "body": body}
        exact = "%s(%s) = %s" % (name, ", ".join(params), expr_to_text(body))
        latex = "%s\\left(%s\\right) = %s" % (name, ", ".join(params), expression_to_latex(body))
        return {"ok": True, "kind": "definition", "exact": exact, "decimal": exact, "latex": latex,
                "steps": [], "value": {"type": "function", "name": name, "params": params}}
    comma_parts = [p.strip() for p in split_top_level(text, ",") if p.strip()]
    if len(comma_parts) > 1:
        exprs = [parse_source_to_expr(p, ctx) for p in comma_parts]
        if any(e.get("op") == "eq" for e in exprs):
            if not all(e.get("op") == "eq" for e in exprs):
                raise CalcError(ERROR_CODES["SYNTAX"], "A system must be a comma-separated list of equations")
            vars_ = sorted({v for e in exprs for v in free_vars(e)})
            if len(vars_) == 0:
                all_true = True
                for e in exprs:
                    l = eval_expr(e["left"], ctx)
                    r = eval_expr(e["right"], ctx)
                    if compare_values(l, r) != 0:
                        all_true = False
                return format_report(("b", all_true), ctx, options)
            sol = solve_equations_list(exprs, vars_, ctx)
            return format_report(sol, ctx, options)
        items = [eval_expr(e, ctx) for e in exprs]
        return format_report(("v", items), ctx, options)
    assign = re.match(r"^([A-Za-z][A-Za-z0-9_]*)\s*=(?!=)([\s\S]+)$", text)
    if assign:
        name = assign.group(1)
        rhs = parse_source_to_expr(assign.group(2), ctx)
        if rhs.get("op") == "eq":
            raise CalcError(ERROR_CODES["SYNTAX"], "Chained assignments are not supported")
        value = eval_expr(rhs, ctx)
        ctx["variables"][name] = value
        exact = "%s = %s" % (name, format_value_exact(value))
        dec = "%s = %s" % (name, format_value_decimal(value, ctx["precision"], ctx["numberFormat"]))
        latex = "%s = %s" % (name, format_value_latex(value))
        return {"ok": True, "kind": "assignment", "exact": exact, "decimal": dec or exact, "latex": latex,
                "steps": [], "value": {"type": "assignment", "name": name, "value": serialize_value(value)}}
    node = parse_source_to_expr(text, ctx)
    if node.get("op") == "eq":
        if options and options.get("solve") is False:
            exact = "%s = %s" % (expr_to_text(node["left"]), expr_to_text(node["right"]))
            return {"ok": True, "kind": "equation", "exact": exact, "decimal": exact,
                    "latex": "%s = %s" % (expression_to_latex(node["left"]), expression_to_latex(node["right"])),
                    "steps": [], "value": {"type": "equation"}}
        vars_ = sorted(set(list(free_vars(node["left"])) + list(free_vars(node["right"]))))
        if len(vars_) == 0:
            l = eval_expr(node["left"], ctx)
            r = eval_expr(node["right"], ctx)
            return format_report(("b", compare_values(l, r) == 0), ctx, options)
        if len(vars_) > 1:
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Specify a single variable to solve for (found %s)" % ", ".join(vars_))
        body = simplify_expr(make_add([node["left"], simplify_mul([eqQ(-1), node["right"]])]))
        res = solve_single_equation(body, vars_[0], ctx)
        sol = attach_steps(("solution", [(vars_[0], r) for r in res["roots"]]), res["steps"])
        return format_report(sol, ctx, options)
    value = eval_expr(node, ctx)
    return format_report(value, ctx, options)


def evaluate_statements(src: str, ctx, options: dict):
    statements = [s.strip() for s in split_statements(src) if s.strip()]
    if not statements:
        raise CalcError(ERROR_CODES["SYNTAX"], "Empty expression")
    last = None
    for st in statements:
        last = evaluate_statement(st, ctx, options)
        if isinstance(last, dict) and last.get("ok") is False:
            return last
    variables, functions = serialize_context(ctx)
    if variables:
        last["variables"] = variables
    if functions:
        last["functions"] = functions
    return last


def ast_to_source_py(doc) -> str:
    """Convert an editor AST document (JSON dict) into plain calculator source."""
    if isinstance(doc, str):
        return doc
    if not isinstance(doc, dict):
        raise CalcError(ERROR_CODES["SYNTAX"], "Unsupported input")

    def plain(node) -> str:
        if not node:
            return ""
        if isinstance(node, str):
            return node
        if isinstance(node, list):
            return "".join(plain(x) for x in node)
        t = node.get("type")
        if t == "char":
            return str(node.get("value", node.get("char", "")))
        if t == "text":
            return str(node.get("text", ""))
        if t == "space":
            return " "
        if t == "template":
            if node.get("template") == "scripts":
                slots = node.get("slots") or [[], [], []]
                base = plain(slots[0]) if len(slots) > 0 else ""
                sub = plain(slots[1]) if len(slots) > 1 else ""
                sup = plain(slots[2]) if len(slots) > 2 else ""
                return base + ("_" + sub if sub else "") + ("^" + sup if sup else "")
            return "".join(plain(s) for s in (node.get("slots") or []))
        return ""

    def node_src(node) -> str:
        if not node:
            return ""
        if isinstance(node, str):
            return node
        if isinstance(node, list):
            return children_src(node)
        t = node.get("type")
        if t == "char":
            v = str(node.get("value", node.get("char", "")))
            ch_map = {"\u00d7": "*", "\u00b7": "*", "\u22c5": "*", "\u00f7": "/", "\u2212": "-", "\u2013": "-",
                      "\u2264": "<=", "\u2265": ">=", "\u2260": "!=", "\u03c0": "pi"}
            return ch_map.get(v, v)
        if t == "text":
            return str(node.get("text", ""))
        if t == "space":
            return " "
        if t == "matrix":
            rows = node.get("rows") or []
            cells_rows = []
            for r in rows:
                cells = r if isinstance(r, list) else r.get("cells", [])
                cells_rows.append("[" + ", ".join(node_src(c) for c in cells) + "]")
            return "[" + ", ".join(cells_rows) + "]"
        if t == "fence":
            props = node.get("props") or {}
            inner = node_src((node.get("slots") or [[]])[0])
            if props.get("left") == "|" and props.get("right") == "|":
                return "abs(%s)" % inner
            return "(%s)" % inner
        if t in ("accent", "overunder", "box", "strike", "arrow"):
            slots = node.get("slots") or []
            return node_src(slots[0] if slots else [])
        if t == "template":
            return template_src(node)
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Unsupported equation element: %s" % t)

    def template_src(node) -> str:
        name = node.get("template")
        slots = node.get("slots") or []
        props = node.get("props") or {}

        def conv(i):
            return node_src(slots[i]) if i < len(slots) else ""

        if name == "frac":
            return "((%s)/(%s))" % (conv(0), conv(1))
        if name == "root":
            has_index = props.get("index") or (len(slots) > 1 and slots[1])
            if has_index:
                return "nthroot((%s), (%s))" % (conv(0), conv(1))
            return "sqrt(%s)" % conv(0)
        if name == "sqrt":
            return "sqrt(%s)" % conv(0)
        if name == "scripts":
            base_src = conv(0)
            sub_src = conv(1)
            sup_src = conv(2)
            base_text = plain(slots[0] if slots else []).strip()
            if sub_src and not sup_src and re.match(r"^[A-Za-z]$", base_text) and re.match(r"^[A-Za-z0-9]+$", sub_src.strip()):
                return "%s_%s" % (base_text, sub_src.strip())
            out = "(%s)" % base_src
            if sup_src:
                out += "^(%s)" % sup_src
            if sub_src:
                out += "_(%s)" % sub_src
            return out
        if name == "nary":
            op = props.get("op", "\u2211")
            body = conv(0)
            lower = conv(1)
            upper = conv(2)
            if op in ("\u222b", "\u222c", "\u222d", "\u222e"):
                m = re.search(r"d\s*([A-Za-z])\s*$", body)
                var = m.group(1) if m else "x"
                integrand = body[:m.start()] if m else body
                if lower and upper:
                    return "integrate((%s), %s, (%s), (%s))" % (integrand, var, lower, upper)
                return "integrate((%s), %s)" % (integrand, var)
            if op in ("\u2211", "\u220f"):
                var, start = "k", "0"
                if lower and "=" in lower:
                    var, start = lower.split("=", 1)
                    var, start = var.strip(), start.strip()
                fn = "sum" if op == "\u2211" else "product"
                return "%s((%s), %s, (%s), (%s))" % (fn, body, var, start, upper or "infinity")
            raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Unsupported large operator: %s" % op)
        if name == "binom":
            return "nCr((%s), (%s))" % (conv(0), conv(1))
        if name == "fence":
            inner = conv(0)
            if props.get("left") == "|" and props.get("right") == "|":
                return "abs(%s)" % inner
            return "(%s)" % inner
        if name in ("accent", "overunder", "box", "strike", "arrow"):
            return conv(0)
        if slots:
            return conv(0)
        raise CalcError(ERROR_CODES["NOT_SUPPORTED"], "Unsupported template: %s" % name)

    def children_src(children) -> str:
        out = ""
        i = 0
        while i < len(children):
            node = children[i]
            if isinstance(node, dict) and node.get("type") == "template" and node.get("template") == "frac":
                slots = node.get("slots") or [[], []]
                num = plain(slots[0] if slots else []).replace(" ", "")
                den = plain(slots[1] if len(slots) > 1 else []).replace(" ", "")
                nm = re.match(r"^(?:d|\u2202)(?:\^?\(?(\d+)\)?)?$", num)
                varm = re.match(r"^(?:d|\u2202)([A-Za-z])(?:\^?\(?(\d+)\)?)?$", den)
                if nm and varm:
                    order = max(int(nm.group(1) or 1), int(varm.group(2) or 1))
                    var = varm.group(1)
                    arg = children[i + 1] if i + 1 < len(children) else None
                    if arg is None:
                        raise CalcError(ERROR_CODES["SYNTAX"], "Derivative operator is missing its argument")
                    if isinstance(arg, dict) and arg.get("type") == "char" and arg.get("value") == "(":
                        depth = 1
                        j = i + 2
                        while j < len(children):
                            c = children[j]
                            if isinstance(c, dict) and c.get("type") == "char" and c.get("value") == "(":
                                depth += 1
                            elif isinstance(c, dict) and c.get("type") == "char" and c.get("value") == ")":
                                depth -= 1
                                if depth == 0:
                                    break
                            j += 1
                        inner = children_src(children[i + 2:j])
                        arg_src = "(%s)" % inner
                        i = j + 1
                    else:
                        arg_src = node_src(arg)
                        i += 2
                    out += " diff((%s), %s)" % (arg_src, var) if order == 1 else " diff((%s), %s, %d)" % (arg_src, var, order)
                    continue
            out += node_src(node)
            i += 1
        return out

    if isinstance(doc.get("doc"), dict) and doc["doc"].get("type") == "math":
        doc = doc["doc"]
    if isinstance(doc, list):
        return children_src(doc)
    if doc.get("type") == "math":
        return children_src(doc.get("children") or [])
    if doc.get("type") == "row":
        return children_src(doc.get("children") or [])
    return node_src(doc)


def evaluate_input(inp, ctx, options: dict):
    if isinstance(inp, dict) and inp.get("latex") and not inp.get("type"):
        inp = str(inp["latex"])
    if isinstance(inp, (dict, list)):
        src = ast_to_source_py(inp)
        return evaluate_statements(src, ctx, options)
    src = str(inp if inp is not None else "").strip()
    if not src:
        raise CalcError(ERROR_CODES["SYNTAX"], "Empty expression")
    if looks_like_latex(src):
        plain = latex_to_source(src)
        return evaluate_statements(plain, ctx, options)
    return evaluate_statements(src, ctx, options)


def error_report(err) -> dict:
    if isinstance(err, CalcError):
        error = {"code": err.code, "message": err.message}
        pos = getattr(err, "position", None)
        if isinstance(pos, int) and pos >= 0:
            error["position"] = pos
        return {"ok": False, "error": error}
    return {"ok": False, "error": {"code": "internal_error", "message": str(err)}}


def evaluate(inp, options: Optional[dict] = None, **kwargs) -> dict:
    opts = {}
    if isinstance(options, dict):
        opts.update(options)
    opts.update(kwargs)
    try:
        ctx = make_context(opts)
        return evaluate_input(inp, ctx, opts)
    except CalcError as err:
        return error_report(err)
    except Exception as err:  # pragma: no cover - defensive
        return error_report(err)


def evaluate_ast(doc, options: Optional[dict] = None, **kwargs) -> dict:
    opts = {}
    if isinstance(options, dict):
        opts.update(options)
    opts.update(kwargs)
    try:
        ctx = make_context(opts)
        return evaluate_input(doc, ctx, opts)
    except CalcError as err:
        return error_report(err)
    except Exception as err:  # pragma: no cover - defensive
        return error_report(err)


def parse_input(inp, options: Optional[dict] = None):
    ctx = make_context(options or {})
    if isinstance(inp, dict) and inp.get("type") == "math":
        inp = ast_to_source_py(inp)
    if isinstance(inp, str) and looks_like_latex(inp):
        inp = latex_to_source(inp)
    return parse_plain(str(inp), ctx)


def describe_constants():
    return [
        {"name": name, "value": meta.get("value"), "unit": meta.get("unit", ""),
         "description": meta.get("description", ""), "latex": meta.get("latex", name)}
        for name, meta in CONSTANTS.items()
    ]


__all__ = [
    "evaluate", "evaluate_ast", "parse_input", "format_value", "expression_to_latex",
    "expression_to_text", "CONSTANTS", "FUNCTION_NAMES", "ERROR_CODES", "VERSION",
    "CalcError", "describe_constants",
]


def _cli(argv=None) -> int:
    """Command-line front end: print the JSON report for one expression."""
    import argparse
    parser = argparse.ArgumentParser(description="Evaluate a mathematical expression exactly and numerically.")
    parser.add_argument("expression", nargs="*", help="expression to evaluate")
    parser.add_argument("--angle", choices=("deg", "rad", "grad"), default="rad", help="angle mode")
    parser.add_argument("--precision", type=int, default=12, help="significant digits for the decimal answer")
    parser.add_argument("--format", dest="number_format", choices=("normal", "scientific", "engineering"), default="normal")
    parser.add_argument("--no-complex", action="store_true", help="disable complex numbers")
    parser.add_argument("--latex", action="store_true", help="treat the input as LaTeX")
    args = parser.parse_args(argv)
    text = " ".join(args.expression).strip()
    if not text:
        parser.error("an expression is required")
    options = {"angleMode": args.angle, "precision": args.precision, "numberFormat": args.number_format,
               "complex": not args.no_complex}
    report = evaluate(text, options)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    import sys

    raise SystemExit(_cli(sys.argv[1:]))
