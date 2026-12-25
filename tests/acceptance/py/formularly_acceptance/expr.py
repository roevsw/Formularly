"""Safe expression parser and numerical evaluator used for equivalence checks.

It is deliberately small and mirrors js/expr.js so both harness languages agree
on precedence, implicit multiplication, constants and function names.
"""

from __future__ import annotations

import math
import re

from .rat import normalize_unicode_math

__all__ = [
    "ExprError", "tokenize_expression", "parse_expression", "evaluate_ast",
    "evaluate_expression", "collect_variables", "equivalent_expressions",
]


class ExprError(Exception):
    def __init__(self, message: str, position: int = 0):
        super().__init__(message)
        self.message = message
        self.position = position


CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "tau": 2 * math.pi,
    "phi": (1 + math.sqrt(5)) / 2,
}

FUNCTION_ARITY = {
    "sin": (1, 1), "cos": (1, 1), "tan": (1, 1),
    "asin": (1, 1), "acos": (1, 1), "atan": (1, 1), "atan2": (2, 2),
    "sinh": (1, 1), "cosh": (1, 1), "tanh": (1, 1),
    "asinh": (1, 1), "acosh": (1, 1), "atanh": (1, 1),
    "exp": (1, 1), "ln": (1, 1), "log": (1, 2), "log10": (1, 1), "log2": (1, 1),
    "sqrt": (1, 1), "cbrt": (1, 1), "root": (2, 2), "abs": (1, 1),
    "sign": (1, 1), "floor": (1, 1), "ceil": (1, 1), "round": (1, 1),
    "factorial": (1, 1), "gamma": (1, 1), "ncr": (2, 2), "npr": (2, 2),
    "min": (1, 8), "max": (1, 8), "pow": (2, 2), "mod": (2, 2), "hypot": (2, 8),
    "gcd": (2, 2), "lcm": (2, 2),
}

_KNOWN_FUNCTIONS = set(FUNCTION_ARITY)


def _is_function_name(name: str) -> bool:
    return name.lower() in _KNOWN_FUNCTIONS


def _canonical_function_name(name: str) -> str:
    lower = name.lower()
    if lower == "ncr":
        return "ncr"
    if lower == "npr":
        return "npr"
    return lower


_NUMBER_RE = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_IDENT_RE = re.compile(r"[A-Za-z_\u0370-\u03ff][A-Za-z0-9_\u0370-\u03ff]*")


def tokenize_expression(text: str):
    if not isinstance(text, str):
        raise ExprError("expression must be text", 0)
    src = normalize_unicode_math(text)
    tokens = []
    i = 0
    while i < len(src):
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "\u221a":
            tokens.append(("op", "\u221a", i))
            i += 1
            continue
        if ch == "\u03c0":
            tokens.append(("ident", "pi", i))
            i += 1
            continue
        if ch in "+-*/^!%(),|":
            tokens.append(("op", ch, i))
            i += 1
            continue
        m = _NUMBER_RE.match(src, i)
        if m:
            tokens.append(("num", m.group(0), i))
            i = m.end()
            continue
        m = _IDENT_RE.match(src, i)
        if m:
            tokens.append(("ident", m.group(0), i))
            i = m.end()
            continue
        raise ExprError(f"Unexpected character '{ch}'", i)
    tokens.append(("eof", "", len(src)))
    return tokens


class _Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.index = 0

    def peek(self, offset=0):
        return self.tokens[min(self.index + offset, len(self.tokens) - 1)]

    def next(self):
        tok = self.peek()
        self.index += 1
        return tok

    def is_op(self, value, offset=0):
        tok = self.peek(offset)
        return tok[0] == "op" and tok[1] == value

    def parse(self):
        if self.peek()[0] == "eof":
            raise ExprError("Empty expression", 0)
        node = self.parse_additive()
        tok = self.peek()
        if tok[0] != "eof":
            raise ExprError(f"Unexpected token '{tok[1]}'", tok[2])
        return node

    def parse_additive(self):
        left = self.parse_multiplicative()
        while self.is_op("+") or self.is_op("-"):
            op = self.next()
            right = self.parse_multiplicative()
            left = ("binary", op[1], left, right, op[2])
        return left

    def starts_primary(self, tok):
        if tok[0] in ("num", "ident"):
            return True
        return tok[0] == "op" and tok[1] in ("(", "|", "\u221a")

    def starts_implicit(self, tok):
        if tok[0] == "op" and tok[1] == "|":
            return False
        return self.starts_primary(tok)

    def parse_multiplicative(self):
        left = self.parse_unary()
        while True:
            if self.is_op("*") or self.is_op("/"):
                op = self.next()
                right = self.parse_unary()
                left = ("binary", op[1], left, right, op[2])
            elif self.starts_implicit(self.peek()):
                tok = self.peek()
                right = self.parse_unary()
                left = ("binary", "*", left, right, tok[2])
            else:
                break
        return left

    def parse_unary(self):
        if self.is_op("+") or self.is_op("-"):
            op = self.next()
            return ("unary", op[1], self.parse_unary(), op[2])
        return self.parse_power()

    def parse_power(self):
        base = self.parse_postfix()
        if self.is_op("^"):
            op = self.next()
            exponent = self.parse_unary()
            return ("binary", "^", base, exponent, op[2])
        return base

    def parse_postfix(self):
        node = self.parse_primary()
        while self.is_op("!") or self.is_op("%"):
            op = self.next()
            node = ("postfix", op[1], node, op[2])
        return node

    def parse_arguments(self):
        args = []
        if self.is_op(")"):
            self.next()
            return args
        args.append(self.parse_additive())
        while self.is_op(","):
            self.next()
            args.append(self.parse_additive())
        close = self.peek()
        if not self.is_op(")"):
            raise ExprError("Expected ')'", close[2])
        self.next()
        return args

    def parse_primary(self):
        tok = self.peek()
        if tok[0] == "num":
            self.next()
            value = float(tok[1])
            if not math.isfinite(value):
                raise ExprError("Invalid number", tok[2])
            return ("num", value, tok[2])
        if tok[0] == "ident":
            self.next()
            name = tok[1]
            if self.is_op("("):
                self.next()
                args = self.parse_arguments()
                return ("call", name, args, tok[2])
            if _is_function_name(name):
                if not self.starts_primary(self.peek()):
                    raise ExprError(f"Expected an argument for function '{name}'", self.peek()[2])
                arg = self.parse_power()
                return ("call", name, [arg], tok[2])
            return ("var", name, tok[2])
        if tok[0] == "op" and tok[1] == "(":
            self.next()
            inner = self.parse_additive()
            close = self.peek()
            if not self.is_op(")"):
                raise ExprError("Expected ')'", close[2])
            self.next()
            return inner
        if tok[0] == "op" and tok[1] == "|":
            self.next()
            inner = self.parse_additive()
            close = self.peek()
            if not self.is_op("|"):
                raise ExprError("Expected '|'", close[2])
            self.next()
            return ("call", "abs", [inner], tok[2])
        if tok[0] == "op" and tok[1] == "\u221a":
            self.next()
            if not self.starts_primary(self.peek()):
                raise ExprError("Expected an argument for radical", self.peek()[2])
            arg = self.parse_power()
            return ("call", "sqrt", [arg], tok[2])
        if tok[0] == "eof":
            raise ExprError("Unexpected end of expression", tok[2])
        raise ExprError(f"Unexpected token '{tok[1]}'", tok[2])


def parse_expression(text: str):
    return _Parser(tokenize_expression(text)).parse()


def _factorial_number(n: float) -> float:
    if not math.isfinite(n):
        return math.nan
    if float(n).is_integer():
        if n < 0:
            return math.nan
        if n > 170:
            return math.inf
        result = 1.0
        for k in range(2, int(n) + 1):
            result *= k
        return result
    try:
        return math.gamma(n + 1)
    except (ValueError, OverflowError):
        return math.nan


def _ncr_number(n: float, k: float) -> float:
    if not (float(n).is_integer() and float(k).is_integer()) or n < 0 or k < 0 or k > n:
        return math.nan
    try:
        return float(math.comb(int(n), int(k)))
    except ValueError:
        return math.nan


def _npr_number(n: float, k: float) -> float:
    if not (float(n).is_integer() and float(k).is_integer()) or n < 0 or k < 0 or k > n:
        return math.nan
    result = 1.0
    for i in range(int(k)):
        result *= int(n) - i
    return result


def _round_half_away(x: float) -> float:
    if x >= 0:
        return math.floor(x + 0.5)
    return math.ceil(x - 0.5)


def _safe_gamma(x: float) -> float:
    try:
        return math.gamma(x)
    except (ValueError, OverflowError):
        return math.nan


def _pow(a: float, b: float) -> float:
    try:
        if a < 0 and not float(b).is_integer():
            return math.nan
        return float(a) ** float(b)
    except (OverflowError, ZeroDivisionError, ValueError):
        return math.nan


def _call_function(raw_name: str, args):
    name = _canonical_function_name(raw_name)
    arity = FUNCTION_ARITY.get(name)
    if arity is None:
        raise ExprError(f"Unknown function '{raw_name}'", 0)
    if len(args) < arity[0] or len(args) > arity[1]:
        raise ExprError(f"Wrong number of arguments for '{raw_name}'", 0)
    a = args
    try:
        if name == "sin": return math.sin(a[0])
        if name == "cos": return math.cos(a[0])
        if name == "tan": return math.tan(a[0])
        if name == "asin": return math.asin(a[0])
        if name == "acos": return math.acos(a[0])
        if name == "atan": return math.atan(a[0])
        if name == "atan2": return math.atan2(a[0], a[1])
        if name == "sinh": return math.sinh(a[0])
        if name == "cosh": return math.cosh(a[0])
        if name == "tanh": return math.tanh(a[0])
        if name == "asinh": return math.asinh(a[0])
        if name == "acosh": return math.acosh(a[0])
        if name == "atanh": return math.atanh(a[0])
        if name == "exp": return math.exp(a[0])
        if name == "ln": return math.log(a[0])
        if name == "log":
            return math.log(a[0]) if len(a) == 1 else math.log(a[0]) / math.log(a[1])
        if name == "log10": return math.log10(a[0])
        if name == "log2": return math.log2(a[0])
        if name == "sqrt": return math.sqrt(a[0])
        if name == "cbrt": return math.copysign(abs(a[0]) ** (1 / 3), a[0]) if a[0] != 0 else 0.0
        if name == "root":
            x, n = a
            if n == 0:
                return math.nan
            if x < 0:
                return -((-x) ** (1 / n)) if float(n).is_integer() and abs(n) % 2 == 1 else math.nan
            return x ** (1 / n)
        if name == "abs": return abs(a[0])
        if name == "sign": return (a[0] > 0) - (a[0] < 0)
        if name == "floor": return math.floor(a[0])
        if name == "ceil": return math.ceil(a[0])
        if name == "round": return _round_half_away(a[0])
        if name == "factorial": return _factorial_number(a[0])
        if name == "gamma": return _safe_gamma(a[0])
        if name == "ncr": return _ncr_number(a[0], a[1])
        if name == "npr": return _npr_number(a[0], a[1])
        if name == "min": return min(a)
        if name == "max": return max(a)
        if name == "pow": return _pow(a[0], a[1])
        if name == "mod": return a[0] - a[1] * math.floor(a[0] / a[1])
        if name == "hypot": return math.hypot(*a)
        if name == "gcd":
            if not (float(a[0]).is_integer() and float(a[1]).is_integer()):
                return math.nan
            return float(math.gcd(int(a[0]), int(a[1])))
        if name == "lcm":
            if not (float(a[0]).is_integer() and float(a[1]).is_integer()):
                return math.nan
            return float(math.lcm(int(a[0]), int(a[1])))
    except (ValueError, ZeroDivisionError, OverflowError):
        return math.nan
    raise ExprError(f"Unknown function '{raw_name}'", 0)


def evaluate_ast(node, env=None):
    env = env or {}
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "var":
        name, pos = node[1], node[2]
        lower = name.lower()
        if name not in env:
            if lower == "pi":
                return CONSTANTS["pi"]
            if name in CONSTANTS:
                return CONSTANTS[name]
            raise ExprError(f"Unknown variable '{name}'", pos)
        return env[name]
    if kind == "unary":
        value = evaluate_ast(node[2], env)
        return -value if node[1] == "-" else value
    if kind == "postfix":
        value = evaluate_ast(node[2], env)
        if node[1] == "!":
            return _factorial_number(value)
        if node[1] == "%":
            return value / 100
        raise ExprError(f"Unknown postfix operator '{node[1]}'", node[3])
    if kind == "binary":
        left = evaluate_ast(node[2], env)
        right = evaluate_ast(node[3], env)
        op = node[1]
        if op == "+": return left + right
        if op == "-": return left - right
        if op == "*": return left * right
        if op == "/":
            if right == 0:
                return math.nan
            return left / right
        if op == "^":
            return _pow(left, right)
        raise ExprError(f"Unknown operator '{op}'", node[4])
    if kind == "call":
        args = [evaluate_ast(arg, env) for arg in node[2]]
        try:
            return _call_function(node[1], args)
        except ExprError as exc:
            exc.position = node[3]
            raise
    raise ExprError("Invalid expression node", 0)


def evaluate_expression(text: str, env=None) -> float:
    return evaluate_ast(parse_expression(text), env or {})


def collect_variables(node, out=None):
    out = set() if out is None else out
    kind = node[0]
    if kind == "var":
        name = node[1]
        if not (name.lower() == "pi" or name in ("e", "tau", "phi")):
            out.add(name)
    elif kind == "unary":
        collect_variables(node[2], out)
    elif kind == "postfix":
        collect_variables(node[2], out)
    elif kind == "binary":
        collect_variables(node[2], out)
        collect_variables(node[3], out)
    elif kind == "call":
        for arg in node[2]:
            collect_variables(arg, out)
    return out


SAMPLE_POINTS = [0.37, 0.61, 0.83, 0.91, 1.23, 1.47, 2.11, 3.17, 4.23]
SAMPLE_DEFAULTS = {
    "a": 1.7, "b": 2.3, "c": 0.61, "d": 1.3, "k": 1.9, "m": 2.7, "n": 0.83,
    "t": 1.11, "u": 0.47, "v": 1.37, "w": 0.29, "y": 1.29, "z": 0.53,
    "r": 0.73, "s": 0.43, "C": 3.1, "K": 2.9,
}


def _sample_value_for(name: str) -> float:
    if name in SAMPLE_DEFAULTS:
        return SAMPLE_DEFAULTS[name]
    h = 0
    for ch in name:
        h = (h * 31 + ord(ch)) % 9973
    return 0.4 + ((h * 37) % 900) / 1000


def equivalent_expressions(expected_text: str, actual_text: str, options=None):
    options = options or {}
    tolerance = options.get("tolerance", 1e-7)
    try:
        expected_ast = parse_expression(str(expected_text))
    except ExprError as exc:
        return {"ok": False, "reason": f"expected expression does not parse: {exc.message}"}
    try:
        actual_ast = parse_expression(str(actual_text))
    except ExprError as exc:
        return {"ok": False, "reason": f"actual expression does not parse: {exc.message}"}
    expected_vars = collect_variables(expected_ast)
    actual_vars = collect_variables(actual_ast)
    all_vars = expected_vars | actual_vars
    sample_var = options.get("variable")
    if sample_var and sample_var not in all_vars:
        sample_var = None
    if not sample_var:
        if "x" in all_vars:
            sample_var = "x"
        elif len(all_vars) == 1:
            sample_var = next(iter(all_vars))
    samples = []
    for point in SAMPLE_POINTS:
        env = {name: point if name == sample_var else _sample_value_for(name) for name in all_vars}
        try:
            a = evaluate_ast(expected_ast, env)
            b = evaluate_ast(actual_ast, env)
        except ExprError:
            continue
        if not (math.isfinite(a) and math.isfinite(b)):
            continue
        samples.append({"point": point, "expected": a, "actual": b})
    up_to_constant = bool(options.get("upToConstant"))
    minimum = 3 if (up_to_constant or sample_var) else 1
    if len(samples) < minimum:
        return {"ok": False, "reason": f"only {len(samples)} finite sample point(s); need {minimum}"}
    if up_to_constant:
        diffs = [s["actual"] - s["expected"] for s in samples]
        spread = max(diffs) - min(diffs)
        scale = max([1.0] + [max(abs(s["actual"]), abs(s["expected"])) for s in samples])
        if spread > tolerance * scale * 10:
            return {"ok": False, "reason": f"difference is not constant (spread {spread})", "samples": samples}
        return {"ok": True, "samples": samples}
    for s in samples:
        scale = max(1.0, abs(s["expected"]), abs(s["actual"]))
        if abs(s["actual"] - s["expected"]) > tolerance * scale:
            return {
                "ok": False,
                "reason": f"expressions differ at {sample_var or 'constant'} = {s['point']}: expected {s['expected']}, got {s['actual']}",
                "samples": samples,
            }
    return {"ok": True, "samples": samples}
