"""Protocol example adapter for examples/smoke (Python side).

It computes the smoke expressions with the standard library only and reports
everything else as unsupported_operation. A production adapter wraps the full
calculator engine instead.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction

_HEX_DIGITS = "0123456789abcdef"


def _normalize(text) -> str:
    return re.sub(r"\s+", "", str(text).replace("\u2212", "-").replace("\u2013", "-")
                  .replace("\u2014", "-").replace("\u00d7", "*").replace("\u00b7", "*")
                  .replace("\u2219", "*").replace("\u22c5", "*").replace("\u00f7", "/"))


def _frac(value, den=1) -> Fraction:
    return Fraction(value, den)


def _parse_frac(text) -> Fraction:
    s = str(text).strip().replace("\u2212", "-")
    if "/" in s:
        a, b = s.split("/", 1)
        return Fraction(int(a), int(b))
    return Fraction(s)


def _frac_string(value: Fraction) -> str:
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


def _frac_decimal(value: Fraction):
    d = value.denominator
    twos = fives = 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    if d != 1:
        return None
    k = max(twos, fives)
    negative = value < 0
    scaled = abs(value.numerator) * (10 ** k) // value.denominator
    if k == 0:
        text = str(scaled)
    else:
        digits = str(scaled).rjust(k + 1, "0")
        text = digits[:-k] + "." + digits[-k:]
        text = re.sub(r"(\.\d*?)0+$", r"\1", text).rstrip(".")
    return ("-" if negative else "") + text


def _format_complex(re_part: int, im_part: int) -> str:
    if im_part == 0:
        return str(re_part)
    if im_part == 1:
        im_text = "i"
    elif im_part == -1:
        im_text = "-i"
    else:
        im_text = f"{im_part}i"
    if re_part == 0:
        return im_text
    return f"{re_part}+{im_text}" if im_part > 0 else f"{re_part}{im_text}"


def _number_result(value, exact=None, decimal=None):
    result = {"kind": "number", "value": str(value)}
    if exact is not None:
        result["exact"] = exact
    if decimal is not None:
        result["decimal"] = decimal
    return {"ok": True, "result": result}


def _eval_numeric(expression, env):
    src = _normalize(expression)
    pos = 0

    def peek():
        return src[pos] if pos < len(src) else ""

    def parse_add():
        nonlocal pos
        value = parse_mul()
        while peek() in ("+", "-") and peek():
            op = src[pos]
            pos += 1
            rhs = parse_mul()
            value = value + rhs if op == "+" else value - rhs
        return value

    def parse_mul():
        nonlocal pos
        value = parse_pow()
        while peek() in ("*", "/") and peek():
            op = src[pos]
            pos += 1
            rhs = parse_pow()
            value = value * rhs if op == "*" else value / rhs
        return value

    def parse_pow():
        nonlocal pos
        base = parse_unary()
        if peek() == "^":
            pos += 1
            return base ** parse_pow()
        return base

    def parse_unary():
        nonlocal pos
        if peek() == "-":
            pos += 1
            return -parse_unary()
        if peek() == "+":
            pos += 1
            return parse_unary()
        return parse_primary()

    def parse_primary():
        nonlocal pos
        if peek() == "(":
            pos += 1
            value = parse_add()
            if peek() != ")":
                raise SyntaxError("missing )")
            pos += 1
            return value
        m = re.match(r"\d+(?:\.\d+)?", src[pos:])
        if m:
            pos += m.end()
            return float(m.group(0))
        m = re.match(r"[A-Za-z_]\w*", src[pos:])
        if m:
            pos += m.end()
            if m.group(0) not in env:
                raise SyntaxError(f"unknown variable {m.group(0)}")
            return env[m.group(0)]
        raise SyntaxError(f"unexpected character at {pos}")

    value = parse_add()
    if pos != len(src):
        raise SyntaxError(f"unexpected input at {pos}")
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _handle_evaluate(request):
    raw_input = str(request["input"])
    inp = _normalize(raw_input)
    options = request.get("options") or {}
    bad = re.search(r"([+\-*/^])([*/^])", inp)
    if bad:
        return {"ok": False, "error": {"code": "syntax_error", "message": f"Unexpected '{bad.group(2)}'", "position": bad.start() + 1}}
    if re.search(r"[+\-*/^]$", inp):
        return {"ok": False, "error": {"code": "syntax_error", "message": "Missing operand", "position": len(inp)}}
    depth = 0
    for index, ch in enumerate(inp):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return {"ok": False, "error": {"code": "syntax_error", "message": "Unexpected )", "position": index}}
    if depth > 0:
        return {"ok": False, "error": {"code": "syntax_error", "message": "Unclosed (", "position": inp.rfind("(")}}

    m = re.fullmatch(r"(\d+)!", inp)
    if m:
        value = math.factorial(int(m.group(1)))
        return _number_result(value, str(value))

    m = re.fullmatch(r"([+-]?\d+(?:/\d+)?)\+([+-]?\d+(?:/\d+)?)", inp)
    if m and "/" in inp:
        total = _parse_frac(m.group(1)) + _parse_frac(m.group(2))
        return _number_result(_frac_string(total), _frac_string(total), _frac_decimal(total))

    m = re.fullmatch(r"([+-]?\d+\.\d+)\+([+-]?\d+\.\d+)", inp)
    if m:
        total = _parse_frac(m.group(1)) + _parse_frac(m.group(2))
        dec = _frac_decimal(total)
        return _number_result(dec, _frac_string(total), dec)

    angle_mode = options.get("angleMode", "rad")
    m = re.fullmatch(r"sin\((-?\d+)\)\^2\+cos\((-?\d+)\)\^2", inp)
    if m:
        angle = int(m.group(1))
        rad = math.radians(angle) if angle_mode == "deg" else (angle * math.pi / 200 if angle_mode == "grad" else angle)
        return _number_result(math.sin(rad) ** 2 + math.cos(rad) ** 2)
    m = re.fullmatch(r"(sin|cos)\((-?\d+)\)", inp)
    if m:
        fn, angle = m.group(1), int(m.group(2))
        if angle_mode == "deg":
            reduced = angle % 360
            table = ({"0": 0, "30": 0.5, "90": 1, "150": 0.5, "180": 0, "210": -0.5, "270": -1, "330": -0.5}
                     if fn == "sin" else
                     {"0": 1, "60": 0.5, "90": 0, "120": -0.5, "180": -1, "240": -0.5, "270": 0, "300": 0.5})
            if str(reduced) in table:
                value = table[str(reduced)]
                exact = "1/2" if value == 0.5 else ("-1/2" if value == -0.5 else str(value))
                return _number_result(str(value), exact, str(value))
        rad = math.radians(angle) if angle_mode == "deg" else (angle * math.pi / 200 if angle_mode == "grad" else angle)
        value = math.sin(rad) if fn == "sin" else math.cos(rad)
        return _number_result(value)

    m = re.fullmatch(r"\((\d+)\+(\d+)i\)\*\((\d+)([+-])(\d*)i\)", inp)
    if m:
        a, b, c = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d = -int(m.group(5) or "1") if m.group(4) == "-" else int(m.group(5) or "1")
        return {"ok": True, "result": {"kind": "complex", "exact": _format_complex(a * c - b * d, a * d + b * c)}}
    m = re.fullmatch(r"sqrt\(-(\d+)\)", inp)
    if m and options.get("complex"):
        n = int(m.group(1))
        root = math.isqrt(n)
        if root * root == n:
            return {"ok": True, "result": {"kind": "complex", "exact": _format_complex(0, root)}}

    if options.get("format") == "scientific":
        raw = _eval_numeric(inp, {})
        precision = int(options.get("precision", 12))
        if raw == 0:
            return _number_result("0e0", "0", "0e0")
        exponent = math.floor(math.log10(abs(raw)))
        factor = 10 ** (exponent - precision + 1)
        sign = 1 if raw >= 0 else -1
        rounded = sign * math.floor(abs(raw) / factor + 0.5) * factor
        if rounded != 0:
            exponent = math.floor(math.log10(abs(rounded)))
        mantissa = rounded / 10 ** exponent
        text = f"{mantissa:.{max(0, precision - 1)}f}e{exponent}"
        return _number_result(text, str(rounded), text)

    try:
        value = _eval_numeric(inp, {})
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": {"code": "syntax_error", "message": str(exc), "position": 0}}
    if isinstance(value, float) and not math.isfinite(value):
        return {"ok": False, "error": {"code": "domain_error", "message": "Result is not finite"}}
    text = str(value)
    return _number_result(text, text, text)


def _handle_solve(request):
    inp = _normalize(request["input"])
    m = re.fullmatch(r"x\^2-(\d+)x\+(\d+)=0", inp)
    if not m:
        return {"ok": False, "error": {"code": "unsupported_operation", "message": "smoke adapter only solves monic quadratics"}}
    b, c = int(m.group(1)), int(m.group(2))
    disc = b * b - 4 * c
    if disc < 0:
        return {"ok": False, "error": {"code": "no_solution", "message": "No real roots"}}
    root = math.isqrt(disc)
    if root * root != disc:
        return {"ok": False, "error": {"code": "unsupported_operation", "message": "irrational roots are not handled by the smoke adapter"}}
    r1 = (b + root) // 2
    r2 = (b - root) // 2
    return {
        "ok": True,
        "result": {"kind": "solutions", "solutions": [{"x": str(r1)}, {"x": str(r2)}]},
        "steps": ["Factor the quadratic", f"x = {r1} or x = {r2}"],
    }


def _handle_differentiate(request):
    inp = _normalize(request["input"])
    if inp == "x*sin(x)":
        return {"ok": True, "result": {"kind": "expression", "value": "sin(x) + x*cos(x)"}}
    m = re.fullmatch(r"x\^(\d+)", inp)
    if m:
        n = int(m.group(1))
        return {"ok": True, "result": {"kind": "expression", "value": "1" if n == 1 else f"{n}x^{n - 1}"}}
    if inp == "sin(x)":
        return {"ok": True, "result": {"kind": "expression", "value": "cos(x)"}}
    return {"ok": False, "error": {"code": "unsupported_operation", "message": "smoke adapter only differentiates a few forms"}}


def _handle_integrate(request):
    inp = _normalize(request["input"])
    options = request.get("options") or {}
    m = re.fullmatch(r"x\^(\d+)", inp)
    if not m:
        return {"ok": False, "error": {"code": "unsupported_operation", "message": "smoke adapter only integrates powers"}}
    n = int(m.group(1))
    lo = _parse_frac(options.get("lower", "0"))
    hi = _parse_frac(options.get("upper", "1"))
    value = (hi ** (n + 1) - lo ** (n + 1)) / (n + 1)
    return _number_result(_frac_string(value), _frac_string(value), _frac_decimal(value) or str(float(value)))


def _handle_stat(request):
    options = request.get("options") or {}
    data = options.get("data")
    if options.get("operation") != "mean" or not isinstance(data, list) or not data:
        return {"ok": False, "error": {"code": "unsupported_operation", "message": "smoke adapter only computes the mean"}}
    return _number_result(str(sum(data) / len(data)))


def _handle_matrix(request):
    options = request.get("options") or {}
    a = options.get("a") or []
    if options.get("operation") != "det":
        return {"ok": False, "error": {"code": "unsupported_operation", "message": "smoke adapter only computes determinants"}}
    if len(a) == 2 and len(a[0]) == 2:
        det = a[0][0] * a[1][1] - a[0][1] * a[1][0]
        return _number_result(det, str(det))
    return {"ok": False, "error": {"code": "unsupported_operation", "message": "smoke adapter only handles 2x2 matrices"}}


def _handle_session(request):
    statements = (request.get("options") or {}).get("statements") or []
    env = {}
    values = []
    for statement in statements:
        m = re.fullmatch(r"([A-Za-z_]\w*)=(.+)", _normalize(statement))
        if m:
            value = _eval_numeric(m.group(2), env)
            env[m.group(1)] = value
            values.append(str(value))
        else:
            values.append(str(_eval_numeric(statement, env)))
    return {"ok": True, "result": {"kind": "list", "value": values}}


def _handle_convert_base(request):
    options = request.get("options") or {}
    source = options.get("from", "auto")
    target = options.get("to", "dec")
    text = str(request["input"]).strip().lstrip("+")
    base = source
    if base == "auto":
        if text.lower().startswith("0x"):
            base, text = "hex", text[2:]
        elif text.lower().startswith("0b"):
            base, text = "bin", text[2:]
        elif text.lower().startswith("0o"):
            base, text = "oct", text[2:]
        else:
            base = "dec"
    radix = {"bin": 2, "oct": 8, "dec": 10, "hex": 16}.get(base)
    out_radix = {"bin": 2, "oct": 8, "dec": 10, "hex": 16}.get(target)
    if radix is None:
        return {"ok": False, "error": {"code": "invalid_argument", "message": f"unknown base {base}"}}
    if out_radix is None:
        return {"ok": False, "error": {"code": "invalid_argument", "message": f"unknown base {target}"}}
    try:
        if not text or any(ch not in _HEX_DIGITS or int(ch, 16) >= radix for ch in text.lower()):
            raise ValueError("invalid digit")
        value = int(text, radix)
    except ValueError:
        return {"ok": False, "error": {"code": "invalid_argument", "message": f"invalid base-{radix} input"}}
    if target == "bin":
        out = format(value, "b")
    elif target == "oct":
        out = format(value, "o")
    elif target == "hex":
        out = format(value, "X")
    else:
        out = str(value)
    return {"ok": True, "result": {"kind": "text", "value": out}}


def adapter(request):
    """Entry point implementing the calculator adapter protocol."""
    try:
        op = request.get("op")
        if op == "evaluate":
            return _handle_evaluate(request)
        if op == "solve":
            return _handle_solve(request)
        if op == "differentiate":
            return _handle_differentiate(request)
        if op == "integrate":
            return _handle_integrate(request)
        if op == "stat":
            return _handle_stat(request)
        if op == "matrix":
            return _handle_matrix(request)
        if op == "session":
            return _handle_session(request)
        if op == "convertBase":
            return _handle_convert_base(request)
        return {"ok": False, "error": {"code": "unsupported_operation", "message": f"smoke adapter does not implement {op}"}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": {"code": "invalid_argument", "message": str(exc)}}
