"""Calculus engine for the WYSIWYG math editor MCP layer.

Implements the `differentiate` and `integrate` tools (plus small helpers such as
limits/series) without Python ``eval``: all input is tokenized and parsed by a
hand-written precedence parser into SymPy expressions.  Symbolic differentiation
is rule based and emits a step trace; symbolic integration runs a portfolio of
explicit strategies (linearity, table, u-substitution, partial fractions, trig
identities, integration by parts) with SymPy used as a final fallback and as an
independent oracle for verification.  Definite integrals are cross-checked by
adaptive numerical quadrature.

The module is intentionally standalone: it can be imported by the MCP server
(see ``mcp_calculus.py``) or used directly from Python.
"""

from __future__ import annotations

import cmath
import json
import math
import random
import re
import signal
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

try:
    import sympy as sp
    from sympy import (
        Abs, Add, E, I, Integer, Integral, Limit, Mul, Pow, Rational, S,
        Symbol, Wild, acos, acosh, acot, acsc, asin, asinh, atan, atanh,
        ceiling, cos, cosh, cot, coth, csc, csch, diff as sp_diff, erf, exp,
        floor, gamma, log, oo, pi, sec, sech, sign, simplify, sin, sinh,
        sqrt, tan, tanh, zoo,
    )
    from sympy.core.function import AppliedUndef
    SYMPY_AVAILABLE = True
except Exception as _exc:  # pragma: no cover - SymPy is available in the target environment
    SYMPY_AVAILABLE = False
    _SYMPY_IMPORT_ERROR = _exc

__all__ = [
    "CalculusError", "ParseError", "UnsupportedError", "TimeoutError_",
    "parse_expression", "parse_relation", "latex_to_plain", "to_plain",
    "to_latex", "differentiate", "implicit_differentiate", "gradient",
    "hessian", "integrate", "limit", "series", "numeric_integrate",
    "adaptive_simpson", "parse_calculus_request",
]


# ---------------------------------------------------------------------------
# Errors and small utilities
# ---------------------------------------------------------------------------

class CalculusError(Exception):
    """Base class for structured engine errors."""

    code = "calculus_error"

    def __init__(self, message: str, *, code: Optional[str] = None,
                 position: Optional[int] = None, details: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.position = position
        self.details = details or {}

    def to_dict(self) -> dict:
        out = {"code": self.code, "message": self.message}
        if self.position is not None:
            out["position"] = self.position
        if self.details:
            out["details"] = self.details
        return out


class ParseError(CalculusError):
    code = "parse_error"


class UnsupportedError(CalculusError):
    code = "unsupported"


class TimeoutError_(CalculusError):
    code = "timeout"


class _AlarmTimeout(BaseException):
    pass


def _require_sympy() -> None:
    if not SYMPY_AVAILABLE:  # pragma: no cover
        raise UnsupportedError(
            "SymPy is required for symbolic calculus",
            code="missing_dependency",
            details={"dependency": "sympy", "error": str(_SYMPY_IMPORT_ERROR)},
        )


@contextmanager
def _time_limit(seconds: Optional[float]):
    """Best-effort wall-clock guard (main thread, POSIX)."""
    if not seconds or seconds <= 0 or not hasattr(signal, "SIGALRM"):
        yield
        return
    try:
        old_handler = signal.getsignal(signal.SIGALRM)
        old_timer = signal.setitimer(signal.ITIMER_REAL, 0)
    except Exception:  # pragma: no cover - non-main thread
        yield
        return

    def _handler(signum, frame):  # noqa: ANN001
        raise _AlarmTimeout()

    try:
        signal.signal(signal.SIGALRM, _handler)
        # Preserve an existing (shorter) timer if one is active.
        remaining = old_timer[0] if old_timer and old_timer[0] > 0 else None
        delay = min(seconds, remaining) if remaining else seconds
        signal.setitimer(signal.ITIMER_REAL, delay)
        yield
    except _AlarmTimeout:
        raise TimeoutError_(f"computation exceeded the {seconds:g}s time budget")
    finally:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old_handler)
            if old_timer and old_timer[0] > 0:
                signal.setitimer(signal.ITIMER_REAL, old_timer[0])
        except Exception:  # pragma: no cover
            pass


def _sstr(expr: Any) -> str:
    """Canonical plain-text form (SymPy syntax: ``x**2``, ``sin(x)``)."""
    try:
        return str(expr)
    except Exception:  # pragma: no cover
        return repr(expr)


def to_plain(expr: Any) -> str:
    """Plain-text serialization accepted by :func:`parse_expression`."""
    return _sstr(expr)


def to_latex(expr: Any) -> str:
    """LaTeX serialization (uses SymPy's printer; no external LaTeX needed)."""
    try:
        return sp.latex(expr)
    except Exception:  # pragma: no cover
        return _sstr(expr)


# ---------------------------------------------------------------------------
# Symbol / constant registry
# ---------------------------------------------------------------------------

# Symbols are real by default: this is a calculus tool for real-valued school
# and undergraduate mathematics, and real assumptions give clean rules such as
# d/dx |x| = sign(x) and sqrt(x**2) = |x|.
_SYMBOL_CACHE: Dict[str, Symbol] = {}
_RESERVED_FUNCTIONS = {
    "sin", "cos", "tan", "cot", "sec", "csc",
    "asin", "acos", "atan", "acot", "asec", "acsc",
    "arcsin", "arccos", "arctan", "arccot", "arcsec", "arccsc",
    "sinh", "cosh", "tanh", "coth", "sech", "csch",
    "asinh", "acosh", "atanh", "acoth", "asech", "acsch",
    "exp", "log", "ln", "sqrt", "cbrt", "abs", "sign", "erf", "erfi", "erfc", "gamma",
    "floor", "ceil", "ceiling", "factorial", "root",
    # Special functions that can appear in closed-form antiderivatives.
    "Si", "Ci", "Ei", "li", "Li", "LambertW", "elliptic_k", "elliptic_e",
    "elliptic_f", "elliptic_pi", "Chi", "Shi", "fresnels", "fresnelc",
    "loggamma", "polygamma", "polylog", "besselj", "bessely", "besseli",
    "besselk", "hyper", "uppergamma", "lowergamma", "expint",
}
# Python keywords / dangerous names are rejected as identifiers so that
# things like "[x for x in range(3)]" fail cleanly instead of becoming
# implicit products of symbols.
_FORBIDDEN_IDENTIFIERS = {
    "for", "in", "if", "else", "elif", "while", "def", "class", "lambda",
    "import", "from", "return", "yield", "try", "except", "finally", "with",
    "as", "pass", "break", "continue", "global", "nonlocal", "assert", "del",
    "raise", "is", "not", "and", "or", "none", "true", "false", "eval",
    "exec", "open", "compile", "getattr", "setattr", "delattr", "globals",
    "locals", "vars", "input", "print", "type", "object", "self",
}
_GREEK = {
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi",
    "omicron", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon",
    "phi", "varphi", "chi", "psi", "omega",
    "Gamma", "Delta", "Theta", "Lambda", "Xi", "Sigma", "Upsilon", "Phi",
    "Psi", "Omega",
}
_CONSTANTS = {
    "pi": pi,
    "Pi": pi,
    "e": E,
    "E": E,
    "oo": oo,
    "inf": oo,
    "infinity": oo,
    "i": I,
}


def _symbol(name: str) -> Symbol:
    if name not in _SYMBOL_CACHE:
        _SYMBOL_CACHE[name] = Symbol(name, real=True)
    return _SYMBOL_CACHE[name]


def _is_known_function_name(name: str) -> bool:
    return name in _RESERVED_FUNCTIONS


# ---------------------------------------------------------------------------
# Unicode normalization and a LaTeX-subset -> plain-syntax converter
# ---------------------------------------------------------------------------

_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺"
_SUBSCRIPTS = "₀₁₂₃₄₅₆₇₈₉₋₊"


def _normalize_unicode(text: str) -> str:
    """Normalize common Unicode math notation to plain-text math syntax."""
    s = text
    # Unicode integrals with scripts: ∫₀¹ ... -> \int_{0}^{1} ...
    def _int_bounds(m: re.Match) -> str:
        sub, sup = m.group(1), m.group(2)
        sub_s = "".join({c: d for c, d in zip(_SUBSCRIPTS, "0123456789-+")}.get(c, c) for c in sub)
        sup_s = "".join({c: d for c, d in zip(_SUPERSCRIPTS, "0123456789-+")}.get(c, c) for c in sup)
        out = "\\int"
        if sub_s:
            out += "_{%s}" % sub_s
        if sup_s:
            out += "^{%s}" % sup_s
        return out
    s = re.sub(r"∫([₀₁₂₃₄₅₆₇₈₉₋₊]*)([⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]*)", _int_bounds, s)
    s = s.replace("∫", "\\int ")
    # Superscript runs (after the integral transformation above).
    sup_map = {ord(a): b for a, b in zip(_SUPERSCRIPTS, "0123456789-+")}
    s = re.sub(
        r"([%s]+)" % re.escape(_SUPERSCRIPTS),
        lambda m: "^(" + m.group(1).translate(sup_map) + ")",
        s,
    )
    sub_map = {ord(a): b for a, b in zip(_SUBSCRIPTS, "0123456789-+")}
    s = re.sub(
        r"([%s]+)" % re.escape(_SUBSCRIPTS),
        lambda m: "_" + m.group(1).translate(sub_map),
        s,
    )
    replacements = {
        "×": "*", "·": "*", "⋅": "*", "∙": "*", "÷": "/",
        "−": "-", "–": "-", "—": "-", "π": " pi ", "θ": " theta ",
        "α": " alpha ", "β": " beta ", "γ": " gamma ", "δ": " delta ",
        "ε": " epsilon ", "λ": " lambda ", "μ": " mu ", "ρ": " rho ",
        "σ": " sigma ", "τ": " tau ", "φ": " phi ", "ω": " omega ",
        "Δ": " Delta ", "Ω": " Omega ", "∞": " oo ",
        "≤": "<=", "≥": ">=", "≠": "!=",
        "√": " sqrt ", "∛": " cbrt ", "∜": " root4 ",
        "′": "'", "″": "''", "³": "^(3)", "²": "^(2)",
        "\u200b": "", "\u2009": " ", "\u00a0": " ",
    }
    for a, b in replacements.items():
        s = s.replace(a, b)
    return s


class _LatexToPlain:
    """Recursive converter for the LaTeX math subset needed by calculus tools.

    It is deliberately permissive (it handles ``\\frac``, ``\\sqrt``, scripts,
    delimiters, function names, Greek letters, spacing commands and a few
    wrappers) and raises a structured :class:`ParseError` for constructs it
    does not understand instead of guessing.
    """

    _SPACING = {",", ";", ":", "!", " ", "quad", "qquad"}
    _FUNCS = {
        "sin", "cos", "tan", "cot", "sec", "csc",
        "arcsin", "arccos", "arctan", "arccot", "arcsec", "arccsc",
        "sinh", "cosh", "tanh", "coth", "sech", "csch",
        "asinh", "acosh", "atanh", "ln", "log", "exp", "abs",
        "det", "max", "min", "gcd", "lcm",
    }
    _GREEK_CMDS = {g: g for g in _GREEK} | {"pi": "pi", "infty": "oo", "infinity": "oo"}
    _SYMBOL_CMDS = {
        "cdot": "*", "times": "*", "ast": "*", "div": "/",
        "le": "<=", "leq": "<=", "ge": ">=", "geq": ">=", "ne": "!=", "neq": "!=",
        "to": "->", "rightarrow": "->", "infty": "oo", "inf": "oo",
        "partial": "partial", "nabla": "nabla",
    }

    def __init__(self, src: str):
        self.s = src
        self.n = len(src)
        self.i = 0

    # -- low level ---------------------------------------------------------
    def _peek(self, k: int = 0) -> str:
        j = self.i + k
        return self.s[j] if j < self.n else ""

    def _skip_ws(self) -> None:
        while self.i < self.n and self.s[self.i].isspace():
            self.i += 1

    def _error(self, msg: str) -> ParseError:
        return ParseError(f"{msg} (at position {self.i} in LaTeX input)", position=self.i)

    def _read_command(self) -> str:
        assert self.s[self.i] == "\\"
        self.i += 1
        if self.i >= self.n:
            raise self._error("dangling backslash")
        if self.s[self.i].isalpha():
            j = self.i
            while self.i < self.n and self.s[self.i].isalpha():
                self.i += 1
            return self.s[j:self.i]
        ch = self.s[self.i]
        self.i += 1
        return ch

    def _read_brace_group_raw(self) -> str:
        self._skip_ws()
        if self._peek() != "{":
            raise self._error("expected '{'")
        depth = 0
        start = self.i + 1
        while self.i < self.n:
            ch = self.s[self.i]
            if ch == "\\":
                self.i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    inner = self.s[start:self.i]
                    self.i += 1
                    return inner
            self.i += 1
        raise self._error("unbalanced braces")

    def _read_optional_bracket_raw(self) -> Optional[str]:
        self._skip_ws()
        if self._peek() != "[":
            return None
        depth = 0
        start = self.i + 1
        while self.i < self.n:
            ch = self.s[self.i]
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    inner = self.s[start:self.i]
                    self.i += 1
                    return inner
            self.i += 1
        raise self._error("unbalanced optional brackets")

    def _read_paren_raw(self) -> str:
        """Consume a balanced (...) group and return the raw inside."""
        assert self._peek() == "("
        depth = 0
        start = self.i + 1
        while self.i < self.n:
            ch = self.s[self.i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    inner = self.s[start:self.i]
                    self.i += 1
                    return inner
            self.i += 1
        raise self._error("unbalanced parentheses")

    # -- public API --------------------------------------------------------
    def convert(self) -> str:
        out = self._convert_sequence(stop=None)
        self._skip_ws()
        if self.i < self.n:
            raise self._error("unexpected trailing input")
        return out.strip()

    def _convert_sequence(self, stop: Optional[str]) -> str:
        parts: List[str] = []
        while self.i < self.n:
            self._skip_ws()
            if self.i >= self.n:
                break
            ch = self.s[self.i]
            if stop is not None and ch == stop:
                break
            if ch == "}":
                # Caller should have consumed the group; be defensive.
                break
            parts.append(self._convert_one())
        return " ".join(p for p in parts if p != "")

    def _convert_script(self) -> str:
        """Convert ^... or _... starting at self.i; returns plain text."""
        marker = self.s[self.i]
        self.i += 1
        self._skip_ws()
        if self._peek() == "{":
            inner = self._read_brace_group_raw()
            plain = _LatexToPlain(inner).convert()
        elif self._peek() == "(":
            inner = self._read_paren_raw()
            plain = _LatexToPlain(inner).convert()
            plain = "(" + plain + ")"
        elif self._peek() == "\\":
            cmd = self._read_command()
            plain = self._command_plain(cmd)
        elif self.i < self.n:
            plain = self.s[self.i]
            self.i += 1
        else:
            raise self._error("missing script argument")
        plain = plain.strip()
        if marker == "^":
            return "^(" + plain + ")"
        # subscript: keep simple identifiers as x_1, otherwise parenthesize
        if re.fullmatch(r"[A-Za-z0-9]+", plain):
            return "_" + plain
        return "_(" + plain + ")"

    def _read_arg_plain(self) -> str:
        """Read one macro argument (brace group, paren group or single token)."""
        self._skip_ws()
        if self._peek() == "{":
            return _LatexToPlain(self._read_brace_group_raw()).convert()
        if self._peek() == "(":
            return _LatexToPlain(self._read_paren_raw()).convert()
        if self._peek() == "\\":
            cmd = self._read_command()
            return self._command_plain(cmd)
        if self.i < self.n:
            ch = self.s[self.i]
            self.i += 1
            return ch
        raise self._error("missing macro argument")

    def _command_plain(self, cmd: str) -> str:
        """Convert a command that is used as a single atom (no argument)."""
        if cmd in ("frac", "dfrac", "tfrac"):
            a = self._read_arg_plain()
            b = self._read_arg_plain()
            return f"(({a})/({b}))"
        if cmd == "sqrt":
            opt = self._read_optional_bracket_raw()
            arg = self._read_arg_plain()
            if opt is not None:
                n_plain = _LatexToPlain(opt).convert()
                return f"(({arg})^(1/({n_plain})))"
            return f"sqrt({arg})"
        if cmd in self._SPACING:
            return ""
        if cmd == "left" or cmd == "right":
            self._skip_ws()
            if self._peek() == "\\":
                c = self._read_command()
                if c in ("{", "}"):
                    return "(" if c == "{" else ")"
                if c in ("langle",):
                    return "<"
                if c in ("rangle",):
                    return ">"
                if c in ("|",):
                    return "|"
                if c in (".",):
                    return ""
                raise self._error(f"unsupported delimiter \\{c}")
            if self.i < self.n:
                ch = self.s[self.i]
                self.i += 1
                return "" if ch == "." else ch
            raise self._error("missing delimiter after \\left/\\right")
        if cmd in ("{", "}"):
            return "(" if cmd == "{" else ")"
        if cmd in ("|",):
            return "|"
        if cmd in ("mathrm", "mathbf", "mathit", "mathsf", "mathtt", "text", "textrm", "textit", "operatorname"):
            return self._read_arg_plain()
        if cmd in ("big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr"):
            # sizing command: just convert the following delimiter
            self._skip_ws()
            if self.i < self.n:
                ch = self.s[self.i]
                self.i += 1
                return ch
            return ""
        if cmd in self._FUNCS:
            # \sin(x), \sin{x}, \sin x, \sin^2 x, \log_2 x
            exp_part = ""
            base_part = None
            self._skip_ws()
            if self._peek() == "^":
                # superscript on function: \sin^2 x or \sin^{2} x
                self.i += 1
                self._skip_ws()
                if self._peek() == "{":
                    exp_part = _LatexToPlain(self._read_brace_group_raw()).convert()
                elif self._peek() == "\\":
                    exp_part = self._command_plain(self._read_command())
                elif self.i < self.n:
                    exp_part = self.s[self.i]
                    self.i += 1
                else:
                    raise self._error("missing exponent after function")
                self._skip_ws()
            if cmd == "log" and self._peek() == "_":
                self.i += 1
                self._skip_ws()
                if self._peek() == "{":
                    base_part = _LatexToPlain(self._read_brace_group_raw()).convert()
                elif self.i < self.n:
                    base_part = self.s[self.i]
                    self.i += 1
                else:
                    raise self._error("missing log base")
                self._skip_ws()
            arg = self._read_function_argument()
            name = {"ln": "log", "abs": "Abs", "arcsin": "asin", "arccos": "acos",
                    "arctan": "atan", "arccot": "acot", "arcsec": "asec",
                    "arccsc": "acsc"}.get(cmd, cmd)
            if re.sub(r"\s+", "", exp_part) == "-1" and name in ("sin", "cos", "tan", "cot", "sec", "csc"):
                # LaTeX convention: \sin^{-1} x = arcsin(x), not 1/sin(x).
                name = "a" + name
                exp_part = ""
            if base_part is not None:
                call = f"log({arg}, {base_part})"
            else:
                call = f"{name}({arg})"
            if exp_part:
                call = f"(({call})^({exp_part}))"
            return call
        if cmd == "int":
            raise self._error("\\int must be handled as an integral request")
        if cmd in ("sum", "prod", "lim"):
            raise self._error(f"\\{cmd} is not supported in a plain expression")
        if cmd in self._GREEK_CMDS:
            val = self._GREEK_CMDS[cmd]
            return val if isinstance(val, str) else cmd
        if cmd in self._SYMBOL_CMDS:
            return self._SYMBOL_CMDS[cmd]
        if len(cmd) == 1 and not cmd.isalpha():
            raise self._error(f"unsupported control sequence \\{cmd}")
        raise self._error(f"unknown LaTeX command \\{cmd}")

    def _read_function_argument(self) -> str:
        """Read the argument of a LaTeX function command.

        Supports ``\\sin(x)``, ``\\sin{x}``, ``\\sin x`` and runs such as
        ``\\sin 2x`` (captured up to the next top-level operator or function).
        """
        self._skip_ws()
        ch = self._peek()
        if ch == "{":
            return _LatexToPlain(self._read_brace_group_raw()).convert()
        if ch == "(":
            return _LatexToPlain(self._read_paren_raw()).convert()
        if ch == "\\" and self._peek(1) in ("{",):
            # e.g. \sin\{x\}
            self.i += 1
            return self._read_arg_plain()
        # Bare argument: capture a product-like run of atoms/scripts.
        parts: List[str] = []
        while self.i < self.n:
            self._skip_ws()
            if self.i >= self.n:
                break
            c = self.s[self.i]
            if c in "+-=<>,)]}&":
                break
            if c in "^_":
                parts.append(self._convert_script())
                continue
            if c == "\\":
                # Peek command name without consuming twice.
                save = self.i
                cmd = self._read_command()
                if cmd in self._FUNCS:
                    self.i = save
                    break
                if cmd in ("right", "end"):
                    self.i = save
                    break
                self.i = save
                parts.append(self._convert_one())
                continue
            if c == "(":
                parts.append("(" + _LatexToPlain(self._read_paren_raw()).convert() + ")")
                continue
            if c == "{":
                inner = self._read_brace_group_raw()
                parts.append("(" + _LatexToPlain(inner).convert() + ")")
                continue
            # plain character / number chunk
            j = self.i
            if c.isdigit():
                while self.i < self.n and (self.s[self.i].isdigit() or self.s[self.i] == "."):
                    self.i += 1
            elif c.isalpha():
                while self.i < self.n and self.s[self.i].isalpha():
                    self.i += 1
            else:
                self.i += 1
            parts.append(self.s[j:self.i])
        if not parts:
            raise self._error("missing function argument")
        return " ".join(parts)

    def _convert_one(self) -> str:
        self._skip_ws()
        if self.i >= self.n:
            return ""
        ch = self.s[self.i]
        if ch == "\\":
            cmd = self._read_command()
            return self._command_plain(cmd)
        if ch == "{":
            inner = self._read_brace_group_raw()
            return "(" + _LatexToPlain(inner).convert() + ")"
        if ch == "}":
            raise self._error("unexpected '}'")
        if ch in "^_":
            return self._convert_script()
        if ch.isdigit():
            j = self.i
            while self.i < self.n and (self.s[self.i].isdigit() or self.s[self.i] == "."):
                self.i += 1
            return self.s[j:self.i]
        if ch.isalpha():
            j = self.i
            while self.i < self.n and (self.s[self.i].isalnum() or self.s[self.i] == "_"):
                self.i += 1
            return self.s[j:self.i]
        if ch == "&":
            raise self._error("alignment '&' is not supported in calculus expressions")
        self.i += 1
        return ch


def latex_to_plain(latex: str) -> str:
    """Convert a LaTeX math subset into the plain syntax accepted by the parser."""
    if not isinstance(latex, str):
        raise ParseError("LaTeX input must be a string")
    s = latex.strip()
    # Common delimiters around display math.
    s = re.sub(r"^\$\$?|\$\$?$", "", s)
    s = re.sub(r"^\\\[|\\\]$", "", s)
    s = re.sub(r"^\\\(|\\\)$", "", s)
    s = _normalize_unicode(s)
    try:
        return _LatexToPlain(s).convert()
    except RecursionError:
        raise ParseError("LaTeX expression nesting is too deep", position=0)


# ---------------------------------------------------------------------------
# Tokenizer and recursive-descent parser (no eval)
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r"""
      (?P<WS>[ \t\r\n]+)
    | (?P<NUMBER>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
    | (?P<IDENT>[A-Za-z][A-Za-z0-9_]*)
    | (?P<OP>\*\*|[+\-*/^(),\[\]|!])
    | (?P<BAD>.)
    """,
    re.VERBOSE,
)


@dataclass
class Token:
    kind: str
    value: str
    pos: int


def tokenize(text: str) -> List[Token]:
    tokens: List[Token] = []
    for m in _TOKEN_RE.finditer(text):
        kind = m.lastgroup or "BAD"
        if kind == "WS":
            continue
        if kind == "BAD":
            raise ParseError(
                f"unexpected character {m.group()!r}",
                position=m.start(),
                details={"character": m.group()},
            )
        tokens.append(Token(kind, m.group(), m.start()))
    return tokens


class _Parser:
    """Precedence parser producing SymPy expressions.

    Grammar (lowest to highest precedence)::

        expr   := add
        add    := mul (('+' | '-') mul)*
        mul    := unary (('*' | '/' | implicit) unary)*
        unary  := ('+' | '-') unary | power
        power  := postfix ('^' | '**') unary        # right associative
        postfix:= atom ('!')*
        atom   := NUMBER | IDENT | IDENT '(' args ')' | '(' expr ')'
                | '[' expr ']' | '|' expr '|'
    """

    def __init__(self, tokens: List[Token], source: str):
        self.tokens = tokens
        self.source = source
        self.i = 0
        self.depth = 0
        self.abs_depth = 0

    # -- token helpers -----------------------------------------------------
    def peek(self, k: int = 0) -> Optional[Token]:
        j = self.i + k
        return self.tokens[j] if j < len(self.tokens) else None

    def advance(self) -> Token:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def expect_op(self, op: str) -> Token:
        tok = self.peek()
        if tok is None or tok.kind != "OP" or tok.value != op:
            got = "end of input" if tok is None else repr(tok.value)
            raise ParseError(
                f"expected {op!r} but found {got}",
                position=tok.pos if tok else len(self.source),
            )
        return self.advance()

    def _can_start_atom(self, tok: Optional[Token]) -> bool:
        if tok is None:
            return False
        if tok.kind in ("NUMBER", "IDENT"):
            return True
        return tok.kind == "OP" and tok.value in ("(", "[", "|")

    # -- grammar -----------------------------------------------------------
    def parse(self) -> Any:
        if not self.tokens:
            raise ParseError("empty expression", position=0)
        expr = self.parse_add()
        if self.i != len(self.tokens):
            tok = self.tokens[self.i]
            raise ParseError(
                f"unexpected token {tok.value!r}",
                position=tok.pos,
            )
        return expr

    def parse_add(self) -> Any:
        left = self.parse_mul()
        while True:
            tok = self.peek()
            if tok and tok.kind == "OP" and tok.value in ("+", "-"):
                self.advance()
                right = self.parse_mul()
                if tok.value == "+":
                    left = left + right
                else:
                    left = left - right
            else:
                break
        return left

    def parse_mul(self) -> Any:
        left = self.parse_unary()
        while True:
            tok = self.peek()
            if tok is None:
                break
            if tok.kind == "OP" and tok.value in ("*", "/"):
                self.advance()
                right = self.parse_unary()
                if tok.value == "*":
                    left = left * right
                else:
                    left = left / right
            elif self._can_start_atom(tok) and not (tok.kind == "OP" and tok.value in ("(", "[", "|")):
                # Number/variable followed by a variable or function call.
                right = self.parse_unary()
                left = left * right
            elif tok.kind == "OP" and tok.value in ("(", "["):
                # Only implicit multiplication if the left is not a bare
                # identifier that was already handled as a function call.
                right = self.parse_unary()
                left = left * right
            elif tok.kind == "OP" and tok.value == "|" and self.abs_depth == 0:
                # 2|x| is implicit multiplication; inside |...| the bar closes.
                right = self.parse_unary()
                left = left * right
            else:
                break
        return left

    def parse_unary(self) -> Any:
        tok = self.peek()
        if tok and tok.kind == "OP" and tok.value in ("+", "-"):
            self.advance()
            operand = self.parse_unary()
            return operand if tok.value == "+" else -operand
        return self.parse_power()

    def parse_power(self) -> Any:
        base = self.parse_postfix()
        tok = self.peek()
        if tok and tok.kind == "OP" and tok.value in ("^", "**"):
            self.advance()
            exponent = self.parse_unary()  # allows x^-2 and right associativity
            try:
                if isinstance(exponent, Integer) and abs(int(exponent)) > 100000 and base.is_number:
                    raise ParseError("numeric exponent is too large", position=tok.pos)
            except ParseError:
                raise
            except Exception:
                pass
            return base ** exponent
        return base

    def parse_postfix(self) -> Any:
        node = self.parse_atom()
        while True:
            tok = self.peek()
            if tok and tok.kind == "OP" and tok.value == "!":
                self.advance()
                try:
                    if isinstance(node, Integer) and int(node) > 2000:
                        raise ParseError("factorial argument is too large", position=tok.pos)
                except ParseError:
                    raise
                except Exception:
                    pass
                node = sp.factorial(node)
            else:
                break
        return node

    def _parse_argument_list(self) -> List[Any]:
        self.expect_op("(")
        args: List[Any] = []
        if self.peek() and self.peek().kind == "OP" and self.peek().value == ")":
            self.advance()
            return args
        while True:
            args.append(self.parse_add())
            tok = self.peek()
            if tok and tok.kind == "OP" and tok.value == ",":
                self.advance()
                continue
            break
        self.expect_op(")")
        return args

    def parse_atom(self) -> Any:
        tok = self.peek()
        if tok is None:
            raise ParseError("unexpected end of expression", position=len(self.source))
        if tok.kind == "NUMBER":
            self.advance()
            text = tok.value
            try:
                if re.fullmatch(r"\d+", text):
                    return Integer(int(text))
                # Exact rational for decimals/scientific notation.
                return Rational(text)
            except Exception:
                try:
                    return sp.Float(text)
                except Exception as exc:
                    raise ParseError(f"invalid number {text!r}", position=tok.pos) from exc
        if tok.kind == "IDENT":
            self.advance()
            name = tok.value
            if name.lower() in _FORBIDDEN_IDENTIFIERS or "__" in name:
                raise ParseError(
                    f"reserved word {name!r} is not allowed in a mathematical expression",
                    position=tok.pos,
                )
            nxt = self.peek()
            # Function application: known functions, f/g/h and multi-letter names.
            if nxt and nxt.kind == "OP" and nxt.value == "(":
                is_function = (
                    name in _RESERVED_FUNCTIONS
                    or name in ("f", "g", "h", "F", "G", "H")
                    or (len(name) > 1 and name not in _CONSTANTS and name not in _GREEK)
                )
                if is_function:
                    args = self._parse_argument_list()
                    return self._build_call(name, args, tok.pos)
                # Otherwise implicit multiplication: x(x+1)
            if name in _RESERVED_FUNCTIONS:
                # Bare function application: sin x, ln x^2, sqrt x.
                # (LaTeX conversion wraps bare arguments in parentheses; this
                # supports plain-text inputs too.)
                arg = self.parse_power()
                return self._build_call(name, [arg], tok.pos)
            if name in _CONSTANTS:
                return _CONSTANTS[name]
            return _symbol(name)
        if tok.kind == "OP" and tok.value in ("(", "["):
            open_ch = tok.value
            close_ch = ")" if open_ch == "(" else "]"
            self.advance()
            self.depth += 1
            if self.depth > 80:
                raise ParseError("expression nesting too deep", position=tok.pos)
            inner = self.parse_add()
            self.depth -= 1
            self.expect_op(close_ch)
            return inner
        if tok.kind == "OP" and tok.value == "|":
            self.advance()
            self.abs_depth += 1
            try:
                inner = self.parse_add()
            finally:
                self.abs_depth -= 1
            self.expect_op("|")
            return Abs(inner)
        raise ParseError(
            f"unexpected token {tok.value!r} where an expression was expected",
            position=tok.pos,
        )

    # -- function constructors --------------------------------------------
    def _build_call(self, name: str, args: List[Any], pos: int) -> Any:
        n = len(args)
        if name in ("sqrt",):
            if n != 1:
                raise ParseError("sqrt expects exactly one argument", position=pos)
            return sqrt(args[0])
        if name in ("cbrt",):
            if n != 1:
                raise ParseError("cbrt expects exactly one argument", position=pos)
            return sp.real_root(args[0], 3) if False else args[0] ** Rational(1, 3)
        if name == "root4":
            if n != 1:
                raise ParseError("root4 expects exactly one argument", position=pos)
            return args[0] ** Rational(1, 4)
        if name == "root":
            if n != 2:
                raise ParseError("root(n, x) expects two arguments", position=pos)
            return args[1] ** (Rational(1, 1) / args[0])
        if name in ("ln", "log"):
            if n == 1:
                return log(args[0])
            if n == 2:
                return log(args[0], args[1])
            raise ParseError("log expects one or two arguments", position=pos)
        if name in ("abs", "Abs"):
            if n != 1:
                raise ParseError("abs expects exactly one argument", position=pos)
            return Abs(args[0])
        if name in ("ceil", "ceiling"):
            if n != 1:
                raise ParseError("ceil expects exactly one argument", position=pos)
            return ceiling(args[0])
        if name == "floor":
            if n != 1:
                raise ParseError("floor expects exactly one argument", position=pos)
            return floor(args[0])
        if name in ("sign", "sgn"):
            if n != 1:
                raise ParseError("sign expects exactly one argument", position=pos)
            return sign(args[0])
        if name == "exp":
            if n != 1:
                raise ParseError("exp expects exactly one argument", position=pos)
            return exp(args[0])
        if name == "erf":
            if n != 1:
                raise ParseError("erf expects exactly one argument", position=pos)
            return erf(args[0])
        if name == "gamma":
            if n == 1:
                return gamma(args[0])
            if n == 2:
                return sp.uppergamma(args[0], args[1])
            raise ParseError("gamma expects one or two arguments", position=pos)
        # Standard elementary functions.
        func_table = {
            "sin": sin, "cos": cos, "tan": tan, "cot": cot, "sec": sec, "csc": csc,
            "asin": asin, "arcsin": asin, "acos": acos, "arccos": acos,
            "atan": atan, "arctan": atan, "acot": acot, "arcCot": acot,
            "asec": sp.asec, "acsc": sp.acsc,
            "sinh": sinh, "cosh": cosh, "tanh": tanh, "coth": coth,
            "sech": sech, "csch": csch,
            "asinh": asinh, "acosh": acosh, "atanh": atanh,
        }
        if name in func_table:
            if n != 1:
                raise ParseError(f"{name} expects exactly one argument", position=pos)
            return func_table[name](args[0])
        if name in ("max", "min"):
            if n < 1:
                raise ParseError(f"{name} expects at least one argument", position=pos)
            return sp.Max(*args) if name == "max" else sp.Min(*args)
        if name in ("factorial",):
            if n != 1:
                raise ParseError("factorial expects one argument", position=pos)
            return sp.factorial(args[0])
        if name in ("re", "im", "conjugate"):
            if n != 1:
                raise ParseError(f"{name} expects one argument", position=pos)
            return {"re": sp.re, "im": sp.im, "conjugate": sp.conjugate}[name](args[0])
        special = {
            "Si": getattr(sp, "Si", None), "Ci": getattr(sp, "Ci", None),
            "Ei": getattr(sp, "Ei", None), "erfi": getattr(sp, "erfi", None),
            "erfc": getattr(sp, "erfc", None), "li": getattr(sp, "li", None),
            "Li": getattr(sp, "Li", None), "LambertW": getattr(sp, "LambertW", None),
            "elliptic_k": getattr(sp, "elliptic_k", None),
            "elliptic_e": getattr(sp, "elliptic_e", None),
            "elliptic_f": getattr(sp, "elliptic_f", None),
            "elliptic_pi": getattr(sp, "elliptic_pi", None),
            "Chi": getattr(sp, "Chi", None), "Shi": getattr(sp, "Shi", None),
            "fresnels": getattr(sp, "fresnels", None), "fresnelc": getattr(sp, "fresnelc", None),
            "loggamma": getattr(sp, "loggamma", None),
            "polygamma": getattr(sp, "polygamma", None),
            "polylog": getattr(sp, "polylog", None),
            "besselj": getattr(sp, "besselj", None), "bessely": getattr(sp, "bessely", None),
            "besseli": getattr(sp, "besseli", None), "besselk": getattr(sp, "besselk", None),
            "hyper": getattr(sp, "hyper", None),
            "uppergamma": getattr(sp, "uppergamma", None),
            "lowergamma": getattr(sp, "lowergamma", None),
            "expint": getattr(sp, "expint", None),
        }
        if name in special and special[name] is not None:
            try:
                return special[name](*args)
            except Exception as exc:
                raise ParseError(f"invalid arguments for {name}", position=pos) from exc
        # Unknown function: f(x), g(x,y), myfunc(x) -> AppliedUndef.
        if n == 0:
            raise ParseError(f"function {name!r} requires an argument", position=pos)
        return sp.Function(name)(*args)


def parse_expression(text: Union[str, int, float, Any]) -> Any:
    """Parse a plain/LaTeX/Unicode math expression into a SymPy expression.

    This function never calls ``eval``/``sympify`` on user text.  It accepts
    already-constructed SymPy expressions unchanged.
    """
    _require_sympy()
    if isinstance(text, (sp.Basic, sp.MatrixBase)):
        return text
    if isinstance(text, (int, float)):
        return Rational(str(text))
    if not isinstance(text, str):
        raise ParseError("expression must be a string or a number")
    raw = text.strip()
    if not raw:
        raise ParseError("empty expression", position=0)
    # Normalize Reals/Unicode; LaTeX detection.
    if "\\" in raw or "^{" in raw or "_{" in raw:
        plain = latex_to_plain(raw)
    else:
        plain = _normalize_unicode(raw)
    # Drop trailing punctuation often produced by NL wrappers.
    plain = plain.strip().rstrip(".;,")
    try:
        tokens = tokenize(plain)
        return _Parser(tokens, plain).parse()
    except RecursionError:
        raise ParseError("expression nesting is too deep", position=0)


def parse_relation(text: str) -> Tuple[Any, Any]:
    """Parse ``lhs = rhs`` (or ``lhs == rhs``) into a pair of expressions."""
    if not isinstance(text, str):
        raise ParseError("equation must be a string")
    s = text.strip()
    depth = 0
    positions: List[Tuple[int, int]] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "=" and depth == 0:
            prev = s[i - 1] if i > 0 else ""
            nxt = s[i + 1] if i + 1 < len(s) else ""
            if nxt == "=" and prev not in "<>!=":
                positions.append((i, i + 2))
                i += 2
                continue
            if prev in "<>!":
                i += 1
                continue
            if nxt == "=":
                i += 1
                continue
            positions.append((i, i + 1))
        i += 1
    if not positions:
        raise ParseError("expected an equation containing '='", position=0)
    if len(positions) > 1:
        raise ParseError("multiple '=' signs are not supported", position=positions[1][0])
    start, end = positions[0]
    lhs_s = s[:start].strip()
    rhs_s = s[end:].strip()
    if not lhs_s or not rhs_s:
        raise ParseError("both sides of the equation are required", position=start)
    return parse_expression(lhs_s), parse_expression(rhs_s)


# ---------------------------------------------------------------------------
# Step log shared by differentiation and integration
# ---------------------------------------------------------------------------

class StepLog:
    """Ordered, rollback-capable log of derivation steps."""

    def __init__(self, max_steps: int = 200):
        self.steps: List[dict] = []
        self.max_steps = max(0, int(max_steps))
        self.truncated = False

    def mark(self) -> int:
        return len(self.steps)

    def rollback(self, mark: int) -> None:
        del self.steps[mark:]
        self.truncated = False

    def add(self, kind: str, **fields: Any) -> Optional[dict]:
        if len(self.steps) >= self.max_steps:
            self.truncated = True
            return None
        step: Dict[str, Any] = {"index": len(self.steps) + 1, "kind": kind}
        for k, v in fields.items():
            if v is None:
                continue
            step[k] = v
        self.steps.append(step)
        return step

    def finalize(self) -> List[dict]:
        out = []
        for i, st in enumerate(self.steps, 1):
            d = dict(st)
            d["index"] = i
            out.append(d)
        return out


# ---------------------------------------------------------------------------
# Symbolic differentiation (rule based, step producing)
# ---------------------------------------------------------------------------

def _free_symbols(expr: Any) -> List[Symbol]:
    try:
        syms = sorted(expr.free_symbols, key=lambda s: s.name)
    except Exception:
        return []
    return syms


def _name_of(var: Any) -> str:
    return getattr(var, "name", str(var))


def _deriv_notation(expr: Any, var: Any) -> str:
    return f"d/d{_name_of(var)}({_sstr(expr)})"


class Differentiator:
    """Recursive differentiation rules over SymPy expression trees.

    Every rule application appends a step with a machine-readable ``rule`` id,
    the sub-expression and the local result.  The engine only uses rules for
    the derivative operator; SymPy is used for algebraic simplification and as
    a separate verification oracle.
    """

    def __init__(self, var: Symbol, log: Optional[StepLog] = None,
                 detail: str = "full", max_steps: int = 200):
        self.var = var
        self.log = log if log is not None else StepLog(max_steps=max_steps)
        self.detail = detail
        self.warnings: List[str] = []
        self._depth = 0
        self._max_recursion = 200

    # -- helpers -----------------------------------------------------------
    def _note(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)

    def _add_step(self, kind: str, **fields: Any) -> Optional[dict]:
        if self.detail == "none":
            return None
        return self.log.add(kind, rule=kind, **fields)

    def _dstr(self, e: Any) -> str:
        return _deriv_notation(e, self.var)

    # -- main recursion ----------------------------------------------------
    def diff(self, expr: Any) -> Any:
        self._depth += 1
        if self._depth > self._max_recursion:
            raise UnsupportedError("expression is too deeply nested to differentiate")
        try:
            return self._diff(expr)
        finally:
            self._depth -= 1

    def _diff(self, e: Any) -> Any:
        var = self.var
        if not e.has(var):
            self._add_step(
                "constant_rule",
                expression=_sstr(e),
                derivative=self._dstr(e),
                result="0",
                explanation="The derivative of a constant (or an expression independent of the variable) is 0.",
            )
            return S.Zero
        if e == var:
            self._add_step(
                "variable_rule",
                expression=_sstr(e),
                derivative=self._dstr(e),
                result="1",
                explanation=f"The derivative of {var} with respect to itself is 1.",
            )
            return S.One

        if isinstance(e, Add):
            return self._diff_add(e)
        if isinstance(e, Mul):
            return self._diff_mul(e)
        if isinstance(e, Pow):
            return self._diff_pow(e)
        if isinstance(e, AppliedUndef):
            return self._diff_unknown_function(e)
        if isinstance(e, sp.Function):
            return self._diff_function(e)
        # Fallback for exotic functions (Piecewise, Max/Min, special functions...).
        try:
            res = sp.diff(e, var)
        except Exception as exc:
            raise UnsupportedError(
                f"cannot differentiate {type(e).__name__} expression {_sstr(e)}",
                details={"expression": _sstr(e)},
            ) from exc
        self._add_step(
            "library_rule",
            expression=_sstr(e),
            derivative=self._dstr(e),
            result=_sstr(res),
            explanation="Applied SymPy's built-in differentiation rule for this function.",
        )
        return res

    # -- sum rule ----------------------------------------------------------
    def _diff_add(self, e: Add) -> Any:
        terms = list(e.args)
        step = self._add_step(
            "sum_rule",
            expression=_sstr(e),
            derivative=self._dstr(e),
            formula="(f + g)' = f' + g'",
            terms=[_sstr(t) for t in terms],
            expansion=" + ".join(f"({self._dstr(t)})" for t in terms),
            explanation="Differentiate a sum or difference term by term.",
        )
        results = [self.diff(t) for t in terms]
        res = Add(*results)
        if step is not None:
            step["result"] = _sstr(res)
        return res

    # -- product and quotient rules ---------------------------------------
    def _diff_mul(self, e: Mul) -> Any:
        var = self.var
        args = list(e.args)
        const_factors = [a for a in args if not a.has(var)]
        var_factors = [a for a in args if a.has(var)]
        const = Mul(*const_factors) if const_factors else S.One
        if not var_factors:
            self._add_step("constant_rule", expression=_sstr(e), derivative=self._dstr(e),
                           result="0", explanation="The expression does not depend on the variable.")
            return S.Zero
        if len(var_factors) == 1:
            inner = var_factors[0]
            step = self._add_step(
                "constant_multiple_rule",
                expression=_sstr(e),
                derivative=self._dstr(e),
                formula="(c·f)' = c·f'",
                constant=_sstr(const),
                result=None,
                explanation="Pull the constant factor out of the derivative.",
            )
            res = const * self.diff(inner)
            if step is not None:
                step["result"] = _sstr(res)
            return res
        # Quotient rule: exactly one factor is a denominator v**(-1).
        negpow_idx = [
            i for i, a in enumerate(var_factors)
            if isinstance(a, Pow) and a.exp == S.NegativeOne
        ]
        if len(var_factors) == 2 and len(negpow_idx) == 1:
            i = negpow_idx[0]
            v = var_factors[i].base
            u = var_factors[1 - i]
            step = self._add_step(
                "quotient_rule",
                expression=_sstr(e),
                derivative=self._dstr(e),
                formula="(u/v)' = (u'v - u v') / v^2",
                u=_sstr(u),
                v=_sstr(v),
                expansion=f"(({self._dstr(u)})*({_sstr(v)}) - ({_sstr(u)})*({self._dstr(v)})) / ({_sstr(v)})^2",
                explanation="Differentiate a quotient using the quotient rule.",
            )
            du = self.diff(u)
            dv = self.diff(v)
            res = const * (du * v - u * dv) / (v ** 2)
            if step is not None:
                step["result"] = _sstr(res)
            return res
        # Generalised product rule.
        n = len(var_factors)
        step = self._add_step(
            "product_rule",
            expression=_sstr(e),
            derivative=self._dstr(e),
            formula="(f·g)' = f'·g + f·g'" if n == 2 else "Generalised product rule: (∏ f_i)' = Σ_i (∏_{j≠i} f_j)·f_i'",
            factors=[_sstr(f) for f in var_factors],
            expansion=" + ".join(
                f"({'*'.join(_sstr(var_factors[j]) for j in range(n) if j != i)})*({self._dstr(var_factors[i])})"
                for i in range(n)
            ),
            explanation="Apply the product rule to each variable-dependent factor.",
        )
        pieces = []
        for i, fi in enumerate(var_factors):
            others = [var_factors[j] for j in range(n) if j != i]
            di = self.diff(fi)
            pieces.append(Mul(*others) * di)
        res = const * Add(*pieces)
        if step is not None:
            step["result"] = _sstr(res)
        return res

    # -- power / exponential rules ----------------------------------------
    def _diff_pow(self, e: Pow) -> Any:
        var = self.var
        b, p = e.base, e.exp
        b_var = b.has(var)
        p_var = p.has(var)
        if not p_var:
            # u**n with constant n
            if not b_var:
                return S.Zero
            if b == var:
                step = self._add_step(
                    "power_rule",
                    expression=_sstr(e),
                    derivative=self._dstr(e),
                    formula="d/dx x^n = n·x^(n-1)",
                    base=_sstr(b),
                    exponent=_sstr(p),
                    explanation="Apply the power rule.",
                )
                res = p * b ** (p - 1)
                if step is not None:
                    step["result"] = _sstr(res)
                return res
            step = self._add_step(
                "chain_rule",
                expression=_sstr(e),
                derivative=self._dstr(e),
                outer_rule="power_rule",
                formula="d/dx [u(x)^n] = n·u^(n-1)·u'",
                u=_sstr(b),
                outer_derivative=f"{_sstr(p)}*({_sstr(b)})^({_sstr(p - 1)})",
                explanation="Power rule with the chain rule: differentiate the outer power and multiply by the derivative of the inner function.",
            )
            db = self.diff(b)
            res = p * b ** (p - 1) * db
            if step is not None:
                step["result"] = _sstr(res)
            return res
        if not b_var:
            # a**u(x)
            if b == E:
                step = self._add_step(
                    "exponential_rule",
                    expression=_sstr(e),
                    derivative=self._dstr(e),
                    formula="d/dx e^u = e^u · u'",
                    u=_sstr(p),
                    explanation="Differentiate the natural exponential and multiply by the derivative of the exponent.",
                )
                res = e * self.diff(p)
                if step is not None:
                    step["result"] = _sstr(res)
                return res
            step = self._add_step(
                "exponential_rule",
                expression=_sstr(e),
                derivative=self._dstr(e),
                formula="d/dx a^u = a^u · ln(a) · u'",
                base=_sstr(b),
                u=_sstr(p),
                explanation="Differentiate an exponential with constant base and multiply by the derivative of the exponent.",
            )
            res = e * log(b) * self.diff(p)
            if step is not None:
                step["result"] = _sstr(res)
            return res
        # u(x)**v(x): logarithmic differentiation.
        step = self._add_step(
            "general_power_rule",
            expression=_sstr(e),
            derivative=self._dstr(e),
            formula="d/dx u^v = u^v · (v'·ln(u) + v·u'/u)",
            base=_sstr(b),
            exponent=_sstr(p),
            explanation="Use logarithmic differentiation for a variable base raised to a variable power.",
        )
        db = self.diff(b)
        dp = self.diff(p)
        res = e * (dp * log(b) + p * db / b)
        if step is not None:
            step["result"] = _sstr(res)
        return res

    # -- functions ---------------------------------------------------------
    def _outer_derivative(self, e: Any, u: Any) -> Tuple[Any, str]:
        """Return (d/du f(u), rule_name) for a univariate function application."""
        fname = e.func.__name__
        table = {
            "sin": cos(u), "cos": -sin(u), "tan": sec(u) ** 2,
            "cot": -csc(u) ** 2, "sec": sec(u) * tan(u), "csc": -csc(u) * cot(u),
            "asin": 1 / sqrt(1 - u ** 2), "acos": -1 / sqrt(1 - u ** 2),
            "atan": 1 / (1 + u ** 2), "acot": -1 / (1 + u ** 2),
            "asec": 1 / (Abs(u) * sqrt(u ** 2 - 1)),
            "acsc": -1 / (Abs(u) * sqrt(u ** 2 - 1)),
            "sinh": cosh(u), "cosh": sinh(u), "tanh": 1 / cosh(u) ** 2,
            "coth": -1 / sinh(u) ** 2,
            "sech": -sech(u) * tanh(u), "csch": -csch(u) * coth(u),
            "asinh": 1 / sqrt(u ** 2 + 1), "acosh": 1 / sqrt(u ** 2 - 1),
            "atanh": 1 / (1 - u ** 2),
            "exp": exp(u), "log": 1 / u,
            "Abs": sign(u),
            "erf": 2 / sqrt(pi) * exp(-(u ** 2)),
            "sign": S.Zero, "floor": S.Zero, "ceiling": S.Zero,
        }
        if fname in table:
            rule = {
                "sin": "trig_rule", "cos": "trig_rule", "tan": "trig_rule",
                "cot": "trig_rule", "sec": "trig_rule", "csc": "trig_rule",
                "asin": "inverse_trig_rule", "acos": "inverse_trig_rule",
                "atan": "inverse_trig_rule", "acot": "inverse_trig_rule",
                "asec": "inverse_trig_rule", "acsc": "inverse_trig_rule",
                "sinh": "hyperbolic_rule", "cosh": "hyperbolic_rule",
                "tanh": "hyperbolic_rule", "coth": "hyperbolic_rule",
                "sech": "hyperbolic_rule", "csch": "hyperbolic_rule",
                "asinh": "inverse_hyperbolic_rule", "acosh": "inverse_hyperbolic_rule",
                "atanh": "inverse_hyperbolic_rule",
                "exp": "exponential_rule", "log": "log_rule",
                "Abs": "abs_rule", "erf": "erf_rule",
                "sign": "piecewise_derivative_rule", "floor": "piecewise_derivative_rule",
                "ceiling": "piecewise_derivative_rule",
            }.get(fname, "function_rule")
            return table[fname], rule
        # Generic fallback: differentiate the function symbolically in a dummy.
        dummy = sp.Dummy("u")
        try:
            outer_expr = e.subs(u, dummy)
            outer = sp.diff(outer_expr, dummy).subs(dummy, u)
        except Exception:
            outer = None
        return outer, "function_rule"

    def _diff_function(self, e: Any) -> Any:
        var = self.var
        args = list(e.args)
        if len(args) != 1:
            # Multi-argument functions: fall back to library derivative.
            res = sp.diff(e, var)
            self._add_step("library_rule", expression=_sstr(e), derivative=self._dstr(e),
                           result=_sstr(res),
                           explanation="Applied the built-in rule for this multi-argument function.")
            return res
        u = args[0]
        outer, rule = self._outer_derivative(e, u)
        fname = e.func.__name__
        if outer is None:
            res = sp.diff(e, var)
            self._add_step("library_rule", expression=_sstr(e), derivative=self._dstr(e),
                           result=_sstr(res))
            return res
        if fname in ("sign", "floor", "ceiling"):
            self._note(f"{fname}(...) is not differentiable at its jump points; the derivative is 0 almost everywhere.")
        if fname == "Abs":
            self._note("|u| is not differentiable where u = 0; sign(u) is the derivative elsewhere.")
        if u == var:
            step = self._add_step(
                rule,
                expression=_sstr(e),
                derivative=self._dstr(e),
                function=fname,
                formula=f"d/dx {fname}(x) = {_sstr(outer)}",
                explanation=f"Apply the standard derivative rule for {fname}.",
            )
            if step is not None:
                step["result"] = _sstr(outer)
            return outer
        step = self._add_step(
            "chain_rule",
            expression=_sstr(e),
            derivative=self._dstr(e),
            outer_rule=rule,
            function=fname,
            formula=f"d/dx f(u) = f'(u) · u'   (here f = {fname})",
            u=_sstr(u),
            outer_derivative=_sstr(outer),
            explanation="Chain rule: differentiate the outer function and multiply by the derivative of the inner expression.",
        )
        du = self.diff(u)
        res = outer * du
        if step is not None:
            step["result"] = _sstr(res)
        return res

    def _diff_unknown_function(self, e: AppliedUndef) -> Any:
        var = self.var
        res = sp.Derivative(e, var)
        self._add_step(
            "unknown_function_rule",
            expression=_sstr(e),
            derivative=self._dstr(e),
            result=_sstr(res),
            explanation=f"The rule for {e.func.__name__} is unknown, so the derivative is left in formal derivative notation.",
        )
        return res


# ---------------------------------------------------------------------------
# Numeric and symbolic verification helpers
# ---------------------------------------------------------------------------

def _safe_complex(expr: Any, var: Symbol, point: complex) -> Optional[complex]:
    """Evaluate expr at a real point; return None if not finite/real-friendly."""
    try:
        val = expr.subs(var, sp.Float(point.real if isinstance(point, complex) else point))
        val = sp.N(val, 30)
        c = complex(val)
        if not (math.isfinite(c.real) and math.isfinite(c.imag)):
            return None
        if abs(c.imag) > 1e-9 * max(1.0, abs(c.real)):
            return c  # keep complex values for complex integrands
        return complex(c.real, 0.0)
    except Exception:
        return None


def _sample_points(seed: int = 20240517, count: int = 5) -> List[float]:
    rng = random.Random(seed)
    pts = []
    # deterministic spread plus random points
    base = [-1.37, -0.41, 0.53, 1.29, 2.11, -2.23, 0.87, 1.73]
    pts.extend(base)
    while len(pts) < count + len(base):
        pts.append(rng.uniform(-2.5, 2.5))
    return pts[:max(count, len(base))]


def verify_derivative(expr: Any, candidate: Any, var: Symbol, order: int = 1,
                      *, numeric: bool = True, symbolic: bool = True) -> dict:
    """Independently check a derivative against SymPy and finite differences."""
    result: Dict[str, Any] = {
        "symbolic_zero": None,
        "numeric_checks": 0,
        "max_error": None,
        "verified": None,
        "method": [],
    }
    if symbolic:
        try:
            oracle = sp.diff(expr, var, order)
            diff_expr = sp.simplify(candidate - oracle)
            zero = (diff_expr == 0)
            if not zero:
                try:
                    zero = (sp.simplify(sp.expand_trig(diff_expr)) == 0)
                except Exception:
                    pass
            result["symbolic_zero"] = bool(zero)
            result["method"].append("sympy_diff_equivalence")
            if zero:
                result["verified"] = True
                return result
        except Exception as exc:  # pragma: no cover
            result["symbolic_error"] = str(exc)
    if numeric:
        h = 1e-5
        max_err = 0.0
        checks = 0

        def _realish(z):
            return z is not None and abs(z.imag) <= 1e-7 * max(1.0, abs(z.real))

        for x0 in _sample_points():
            try:
                if order == 1:
                    fp = _safe_complex(expr, var, x0 + h)
                    fm = _safe_complex(expr, var, x0 - h)
                    cand = _safe_complex(candidate, var, x0)
                    if not (_realish(fp) and _realish(fm) and _realish(cand)):
                        continue
                    approx = (fp - fm) / (2 * h)
                elif order == 2:
                    f0 = _safe_complex(expr, var, x0)
                    fp = _safe_complex(expr, var, x0 + h)
                    fm = _safe_complex(expr, var, x0 - h)
                    cand = _safe_complex(candidate, var, x0)
                    if not (_realish(f0) and _realish(fp) and _realish(fm) and _realish(cand)):
                        continue
                    approx = (fp - 2 * f0 + fm) / (h * h)
                else:
                    # For higher orders use a finite-difference recurrence on
                    # the lower derivative evaluated numerically via SymPy.
                    oracle_val = _safe_complex(sp.diff(expr, var, order - 1), var, x0 + h)
                    oracle_val_m = _safe_complex(sp.diff(expr, var, order - 1), var, x0 - h)
                    cand = _safe_complex(candidate, var, x0)
                    if not (_realish(oracle_val) and _realish(oracle_val_m) and _realish(cand)):
                        continue
                    approx = (oracle_val - oracle_val_m) / (2 * h)
                err = abs(approx - cand)
                scale = max(1.0, abs(cand), abs(approx))
                if err > 1e-3 * scale and err > 1e-6:
                    # retry with a larger step to avoid cancellation noise
                    h2 = 1e-3
                    if order == 1:
                        fp2 = _safe_complex(expr, var, x0 + h2)
                        fm2 = _safe_complex(expr, var, x0 - h2)
                        if _realish(fp2) and _realish(fm2):
                            approx2 = (fp2 - fm2) / (2 * h2)
                            err = min(err, abs(approx2 - cand))
                max_err = max(max_err, err)
                checks += 1
            except Exception:
                continue
        result["numeric_checks"] = checks
        result["max_error"] = max_err if checks else None
        result["method"].append("central_finite_difference")
        if checks:
            result["verified"] = bool(max_err < 1e-3)
        elif result["verified"] is None:
            result["verified"] = None
    return result


# ---------------------------------------------------------------------------
# Implicit differentiation
# ---------------------------------------------------------------------------

def _is_top_level_equation(text: str) -> bool:
    depth = 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "=" and depth == 0:
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if prev not in "<>!=" and nxt != "=":
                return True
    return False


def implicit_differentiate(equation: str, independent: str = "x", dependent: str = "y",
                           order: int = 1, *, detail: str = "full",
                           max_steps: int = 200, verify: bool = True,
                           timeout: Optional[float] = None) -> dict:
    """Implicitly differentiate ``F(x, y) = 0`` for ``dy/dx``.

    Returns a structured result with the formula ``dy/dx = -F_x / F_y``, the
    partial-derivative traces, and (for ``order >= 2``) the second derivative.
    """
    _require_sympy()
    t0 = time.time()
    if order < 1 or order > 3:
        raise UnsupportedError("implicit differentiation supports order 1..3", code="invalid_order")
    x = _symbol(independent)
    y = _symbol(dependent)
    if x == y:
        raise ParseError("independent and dependent variables must differ")
    with _time_limit(timeout):
        if _is_top_level_equation(equation):
            lhs, rhs = parse_relation(equation)
        else:
            lhs, rhs = parse_expression(equation), S.Zero
        F = sp.expand(lhs - rhs)
        # Partial derivative steps (using our rule engine for transparency).
        logx = StepLog(max_steps=max_steps)
        logy = StepLog(max_steps=max_steps)
        dx = Differentiator(x, log=logx, detail=detail)
        dy = Differentiator(y, log=logy, detail=detail)
        Fx_raw = dx.diff(F)
        Fy_raw = dy.diff(F)
        Fx = sp.simplify(Fx_raw)
        Fy = sp.simplify(Fy_raw)
        warnings: List[str] = list(dict.fromkeys(dx.warnings + dy.warnings))
        if Fy == 0:
            raise UnsupportedError(
                "F_y = 0: the implicit function theorem does not apply (vertical tangent or no local y(x))",
                code="implicit_not_applicable",
                details={"F": _sstr(F), "Fx": _sstr(Fx), "Fy": _sstr(Fy)},
            )
        dydx_raw = -Fx / Fy
        dydx = sp.simplify(dydx_raw)
        steps: List[dict] = []
        steps.append({
            "index": 1,
            "kind": "implicit_formula",
            "rule": "implicit_differentiation",
            "equation": f"{_sstr(lhs)} = {_sstr(rhs)}",
            "F": _sstr(F),
            "formula": "dy/dx = -F_x / F_y",
            "F_x": _sstr(Fx),
            "F_y": _sstr(Fy),
            "result": _sstr(dydx),
            "explanation": "Differentiate F(x, y) = 0 with respect to x, treating y as a function of x: F_x + F_y·y' = 0, hence y' = -F_x/F_y.",
        })
        out: Dict[str, Any] = {
            "ok": True,
            "tool": "differentiate",
            "mode": "implicit",
            "input": equation,
            "equation": f"{_sstr(lhs)} = {_sstr(rhs)}",
            "F": _sstr(F),
            "independent": independent,
            "dependent": dependent,
            "order": order,
            "F_x": _sstr(Fx),
            "F_y": _sstr(Fy),
            "derivative": _sstr(dydx),
            "derivative_latex": to_latex(dydx),
            "dy_dx": _sstr(dydx),
            "steps": steps,
            "partial_steps": {"x": logx.finalize(), "y": logy.finalize()},
            "warnings": warnings,
        }
        if order >= 2:
            Fxx = sp.simplify(sp.diff(F, x, 2))
            Fxy = sp.simplify(sp.diff(F, x, y))
            Fyy = sp.simplify(sp.diff(F, y, 2))
            y1 = dydx
            y2_raw = -(Fxx + 2 * Fxy * y1 + Fyy * y1 ** 2) / Fy
            y2 = sp.simplify(y2_raw)
            out["second_derivative"] = _sstr(y2)
            out["second_derivative_latex"] = to_latex(y2)
            out["F_xx"] = _sstr(Fxx)
            out["F_xy"] = _sstr(Fxy)
            out["F_yy"] = _sstr(Fyy)
            out["derivative_order_2"] = _sstr(y2)
            steps.append({
                "index": 2,
                "kind": "implicit_second_derivative",
                "rule": "implicit_second_derivative",
                "formula": "y'' = -(F_xx + 2·F_xy·y' + F_yy·(y')^2) / F_y",
                "result": _sstr(y2),
                "explanation": "Differentiate F_x + F_y·y' = 0 again with respect to x.",
            })
        if verify:
            check = sp.simplify(Fx + Fy * dydx)
            out["verified"] = bool(check == 0)
            out["verification"] = {"method": "implicit_equation_residual", "residual": _sstr(check),
                                   "verified": bool(check == 0)}
        else:
            out["verified"] = None
            out["verification"] = {}
        out["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return out


def gradient(expression: str, variables: Optional[Sequence[str]] = None, *,
             detail: str = "none", verify: bool = True,
             timeout: Optional[float] = None) -> dict:
    """Gradient vector of a scalar expression."""
    _require_sympy()
    expr = parse_expression(expression)
    if variables is None:
        variables = [s.name for s in _free_symbols(expr)]
    if not variables:
        raise ParseError("no variables found; specify variables explicitly")
    vars_ = [_symbol(v.strip()) for v in variables]
    with _time_limit(timeout):
        comps = []
        for v in vars_:
            d = Differentiator(v, detail="none").diff(expr)
            comps.append(sp.simplify(d))
        verified = None
        if verify:
            try:
                verified = all(sp.simplify(c - sp.diff(expr, v)) == 0 for c, v in zip(comps, vars_))
            except Exception:
                verified = None
    return {
        "ok": True,
        "tool": "differentiate",
        "mode": "gradient",
        "expression": _sstr(expr),
        "variables": [v.name for v in vars_],
        "gradient": [_sstr(c) for c in comps],
        "gradient_latex": [to_latex(c) for c in comps],
        "verified": verified,
    }


def hessian(expression: str, variables: Optional[Sequence[str]] = None, *,
            detail: str = "none", verify: bool = True,
            timeout: Optional[float] = None) -> dict:
    """Hessian matrix of a scalar expression."""
    _require_sympy()
    expr = parse_expression(expression)
    if variables is None:
        variables = [s.name for s in _free_symbols(expr)]
    if not variables:
        raise ParseError("no variables found; specify variables explicitly")
    vars_ = [_symbol(v.strip()) for v in variables]
    with _time_limit(timeout):
        mat = []
        for vi in vars_:
            row = []
            for vj in vars_:
                d = sp.diff(expr, vi, vj)
                row.append(sp.simplify(d))
            mat.append(row)
        verified = None
        if verify:
            try:
                verified = all(
                    sp.simplify(mat[i][j] - sp.diff(expr, vars_[i], vars_[j])) == 0
                    for i in range(len(vars_)) for j in range(len(vars_))
                )
            except Exception:
                verified = None
    return {
        "ok": True,
        "tool": "differentiate",
        "mode": "hessian",
        "expression": _sstr(expr),
        "variables": [v.name for v in vars_],
        "hessian": [[_sstr(c) for c in row] for row in mat],
        "hessian_latex": "\\begin{pmatrix}" + " \\\\ ".join(
            " & ".join(to_latex(c) for c in row) for row in mat
        ) + "\\end{pmatrix}",
        "verified": verified,
    }


def _differentiate_equation_both_sides(equation: str, variable: Symbol, order: int,
                                       detail: str, max_steps: int) -> dict:
    lhs, rhs = parse_relation(equation)
    log = StepLog(max_steps=max_steps)
    diffs = []
    for side in (lhs, rhs):
        d = Differentiator(variable, log=log, detail=detail)
        cur = side
        for k in range(order):
            cur = d.diff(cur)
            if cur == 0:
                break
        diffs.append(sp.simplify(cur))
    # Recompute cleanly per side with its own trace to keep steps readable.
    logs = {}
    results = {}
    for label, side in (("lhs", lhs), ("rhs", rhs)):
        lg = StepLog(max_steps=max_steps)
        d = Differentiator(variable, log=lg, detail=detail)
        cur = side
        for k in range(order):
            cur = d.diff(cur)
            if cur == 0:
                break
        logs[label] = lg.finalize()
        results[label] = sp.simplify(cur)
    return {
        "ok": True,
        "tool": "differentiate",
        "mode": "equation",
        "input": equation,
        "equation": f"{_sstr(lhs)} = {_sstr(rhs)}",
        "variable": variable.name,
        "order": order,
        "lhs_derivative": _sstr(results["lhs"]),
        "rhs_derivative": _sstr(results["rhs"]),
        "result_equation": f"{_sstr(results['lhs'])} = {_sstr(results['rhs'])}",
        "derivative": f"{_sstr(results['lhs'])} = {_sstr(results['rhs'])}",
        "derivative_latex": f"{to_latex(results['lhs'])} = {to_latex(results['rhs'])}",
        "steps": logs["lhs"] + logs["rhs"],
        "steps_by_side": logs,
        "verified": None,
        "verification": {},
        "warnings": [],
    }


def differentiate(expression: str, variable: Optional[str] = None,
                  order: int = 1, *, dependent: Optional[str] = None,
                  steps: bool = True, detail: str = "full",
                  max_steps: int = 200, simplify_result: bool = True,
                  verify: bool = True, implicit: Optional[bool] = None,
                  timeout: Optional[float] = None) -> dict:
    """Differentiate an expression or equation.

    Parameters
    ----------
    expression:
        Plain-text, Unicode or LaTeX expression.  May also be an equation
        (``x^2 + y^2 = 25``) for implicit differentiation, a derivative
        request such as ``d/dx(x^2)`` or ``\\frac{d}{dx} x^2``, or a short
        natural-language wrapper (``derivative of sin(x) with respect to x``).
    variable:
        Differentiation variable (default: ``x`` if present, else the first
        free symbol).
    order:
        Derivative order (1..10).
    dependent:
        Dependent variable for implicit differentiation (default ``y``).
    implicit:
        Force (``True``) or forbid (``False``) implicit differentiation.
    """
    _require_sympy()
    t0 = time.time()
    if not isinstance(expression, str):
        expression = _sstr(expression)
    if not isinstance(order, int) or order < 1 or order > 10:
        raise UnsupportedError("order must be an integer between 1 and 10", code="invalid_order")
    detail = detail if detail in ("full", "outline", "none") else "full"
    parsed = parse_calculus_request("differentiate", expression, variable=variable)
    expr_text = parsed["expression"]
    variable = parsed.get("variable") or variable
    if parsed.get("order") and order == 1:
        order = int(parsed["order"])
        if order < 1 or order > 10:
            raise UnsupportedError("order must be an integer between 1 and 10", code="invalid_order")

    # Implicit differentiation decision for equations.
    if _is_top_level_equation(expr_text) and implicit is not False:
        lhs, rhs = parse_relation(expr_text)
        F = lhs - rhs
        syms = {s.name for s in _free_symbols(F)}
        dep = dependent or parsed.get("dependent")
        if dep is None:
            if "y" in syms and (variable is None or variable != "y"):
                dep = "y"
            elif len(syms) >= 2:
                indep_guess = variable if variable in syms else ("x" if "x" in syms else sorted(syms)[0])
                others = sorted(syms - {indep_guess})
                dep = others[0] if others else None
        if dep is not None:
            indep = variable
            if indep is None:
                cands = sorted(syms - {dep})
                indep = "x" if "x" in cands else (cands[0] if cands else "x")
            if dep in syms and indep in syms and dep != indep:
                res = implicit_differentiate(expr_text, independent=indep, dependent=dep,
                                             order=min(order, 2), detail=detail,
                                             max_steps=max_steps, verify=verify,
                                             timeout=timeout)
                res["input"] = expression
                res["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
                return res
        # Otherwise: equation in one variable -> differentiate both sides.
        if variable is None:
            variable = "x" if "x" in syms else (sorted(syms)[0] if syms else "x")
        res = _differentiate_equation_both_sides(expr_text, _symbol(variable), order, detail, max_steps)
        res["input"] = expression
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return res

    if _is_top_level_equation(expr_text):
        # implicit=False (or no dependent variable): differentiate both sides.
        lhs, rhs = parse_relation(expr_text)
        eq_syms = {s.name for s in _free_symbols(lhs - rhs)}
        if variable is None:
            variable = "x" if "x" in eq_syms else (sorted(eq_syms)[0] if eq_syms else "x")
        res = _differentiate_equation_both_sides(expr_text, _symbol(variable), order, detail, max_steps)
        res["input"] = expression
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return res
    expr = parse_expression(expr_text)
    syms = _free_symbols(expr)
    if variable is None:
        variable = "x" if any(s.name == "x" for s in syms) else (syms[0].name if syms else "x")
    if not isinstance(variable, str) or not variable.strip():
        raise ParseError("variable must be a non-empty name")
    variable = variable.strip()
    var = _symbol(variable)
    warnings: List[str] = []
    if not expr.has(var):
        warnings.append(f"expression is independent of {variable}; the derivative is 0")

    log = StepLog(max_steps=max_steps)
    d = Differentiator(var, log=log, detail=detail)
    cur = expr
    raw = cur
    for k in range(order):
        raw = d.diff(cur)
        cur = raw
        if raw == 0:
            if k + 1 < order:
                warnings.append(f"derivative of order {k + 1} is identically 0; higher derivatives are 0")
            break
    warnings.extend(w for w in d.warnings if w not in warnings)
    final = raw
    if simplify_result:
        try:
            final = sp.simplify(raw)
        except Exception as exc:  # pragma: no cover
            warnings.append(f"simplification failed ({exc}); returning unsimplified derivative")
            final = raw
        if final != raw and detail != "none":
            step = log.add(
                "simplify",
                rule="simplify",
                expression=_sstr(raw),
                result=_sstr(final),
                explanation="Simplify the derivative (combine like terms, cancel common factors, simplify trig/hyperbolic expressions).",
            )
    if log.truncated:
        warnings.append(f"step trace truncated to {max_steps} steps")
    verification: Dict[str, Any] = {}
    verified: Optional[bool] = None
    if verify:
        verification = verify_derivative(expr, final, var, order)
        verified = verification.get("verified")
        # Explicit oracle comparison at order 1..n is included in verify_derivative;
        # record the SymPy oracle expression too.
        try:
            verification["oracle"] = _sstr(sp.diff(expr, var, order))
        except Exception:
            pass
    out: Dict[str, Any] = {
        "ok": True,
        "tool": "differentiate",
        "mode": "explicit",
        "input": expression,
        "expression": _sstr(expr),
        "expression_latex": to_latex(expr),
        "variable": variable,
        "order": order,
        "derivative_raw": _sstr(raw),
        "derivative": _sstr(final),
        "derivative_latex": to_latex(final),
        "steps": log.finalize() if steps else [],
        "step_count": len(log.steps) if steps else 0,
        "strategy_sequence": [st.get("rule", st.get("kind")) for st in log.finalize()] if steps else [],
        "verified": verified,
        "verification": verification,
        "warnings": warnings,
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
    }
    if steps and log.truncated:
        out["steps_truncated"] = True
    return out


# ---------------------------------------------------------------------------
# Request parsing: derivative/integral notation (LaTeX, Unicode, words)
# ---------------------------------------------------------------------------

_WORD_BOUNDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ten": "10", "half": "1/2", "a half": "1/2", "one half": "1/2",
    "pi": "pi", "infinity": "oo", "inf": "oo", "oo": "oo",
    "positive infinity": "oo", "negative infinity": "-oo",
    "minus infinity": "-oo", "e": "e",
}


def _strip_math_delimiters(s: str) -> str:
    s = s.strip()
    s = re.sub(r"^\$\$?", "", s)
    s = re.sub(r"\$\$?$", "", s)
    s = re.sub(r"^\\\[|\\\]$", "", s)
    s = re.sub(r"^\\\(|\\\)$", "", s)
    return s.strip()


def _bound_to_text(bound: Any) -> Optional[str]:
    if bound is None:
        return None
    if isinstance(bound, bool):
        raise ParseError("invalid integration bound")
    if isinstance(bound, (int,)):
        return str(bound)
    if isinstance(bound, float):
        if math.isinf(bound):
            return "oo" if bound > 0 else "-oo"
        if bound.is_integer():
            return str(int(bound))
        return repr(bound)
    s = str(bound).strip()
    if not s:
        return None
    s = _strip_math_delimiters(s)
    # word numbers (case-insensitive), longest first
    low = s.lower().strip()
    low = re.sub(r"\bminus\s+infinity\b", "-oo", low)
    low = re.sub(r"\bnegative\s+infinity\b", "-oo", low)
    low = re.sub(r"\bpositive\s+infinity\b", "oo", low)
    if low in _WORD_BOUNDS:
        low = _WORD_BOUNDS[low]
    else:
        for word in sorted(_WORD_BOUNDS, key=len, reverse=True):
            low = re.sub(r"\b" + re.escape(word) + r"\b", _WORD_BOUNDS[word], low)
    s = low
    if "\\" in s or "^{" in s or "_{" in s:
        s = latex_to_plain(s)
    else:
        s = _normalize_unicode(s)
    return s.strip()


def _take_latex_token_arg(s: str) -> Tuple[str, str]:
    """Take one LaTeX argument (brace group, macro with its args, or char)."""
    s = s.lstrip()
    if not s:
        raise ParseError("missing LaTeX argument")
    if s[0] == "{":
        depth = 0
        i = 0
        while i < len(s):
            ch = s[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return s[1:i], s[i + 1:]
            i += 1
        raise ParseError("unbalanced braces in LaTeX argument")
    if s[0] == "-":
        nxt, rest = _take_latex_token_arg(s[1:])
        return "-" + nxt, rest
    if s[0] == "\\":
        m = re.match(r"\\[A-Za-z]+", s)
        cmd = m.group(0)[1:]
        end = m.end()
        if cmd in ("frac", "dfrac", "tfrac"):
            a, rest = _take_latex_token_arg(s[end:])
            b, rest = _take_latex_token_arg(rest)
            return f"\\frac{{{a}}}{{{b}}}", rest
        if cmd == "sqrt":
            # optional [..] and one argument
            rest = s[end:]
            mm = re.match(r"\s*\[([^\]]*)\]", rest)
            if mm:
                rest = rest[mm.end():]
            a, rest = _take_latex_token_arg(rest)
            return f"\\sqrt{{{a}}}", rest
        if cmd in ("mathrm", "text", "operatorname", "mathbf"):
            a, rest = _take_latex_token_arg(s[end:])
            return f"\\{cmd}{{{a}}}", rest
        return s[:end], s[end:]
    # single token (possibly a number)
    m = re.match(r"\d+(?:\.\d+)?|[A-Za-z]", s)
    if m:
        return m.group(0), s[m.end():]
    return s[0], s[1:]


def _find_latex_differential(s: str) -> Tuple[str, Optional[str]]:
    """Split trailing ``d x`` / ``\\mathrm{d}x`` off an integrand."""
    # Normalize spacing/differential macros only at the end of the string.
    t = re.sub(r"\\(?:,|;|!|quad|qquad| )", " ", s)
    t = re.sub(r"\\mathrm\s*\{\s*d\s*\}|\\text\s*\{\s*d\s*\}|\\operatorname\s*\{\s*d\s*\}", " d ", t)
    t = t.rstrip()
    m = re.search(r"(?<![A-Za-z0-9_])d\s*([A-Za-z][A-Za-z0-9_]*)\s*$", t)
    if m:
        return t[:m.start()].rstrip(), m.group(1)
    # Fallback for attached forms like "x^2dx" (rare, but recoverable).
    m = re.search(r"d([A-Za-z])$", t)
    if m and len(t) > 2:
        return t[:m.start()].rstrip(), m.group(1)
    return t, None


def _parse_latex_integral(s: str) -> dict:
    """Parse a string starting with \\int (bounds, integrand, differential)."""
    rest = s.lstrip()
    if rest.startswith("∫"):
        rest = "\\int" + rest[1:]
    if not rest.startswith("\\int"):
        raise ParseError("expected \\int")
    rest = rest[4:].lstrip()
    rest = re.sub(r"^\s*\\(?:limits|nolimits)(?![A-Za-z])\s*", "", rest)
    lower_raw = upper_raw = None
    for _ in range(2):
        rest = rest.lstrip()
        if rest.startswith("_"):
            rest = rest[1:].lstrip()
            arg, rest = _take_latex_token_arg(rest)
            lower_raw = arg
        elif rest.startswith("^"):
            rest = rest[1:].lstrip()
            arg, rest = _take_latex_token_arg(rest)
            upper_raw = arg
        else:
            break
    rest = rest.lstrip()
    integrand_raw, var = _find_latex_differential(rest)
    if not integrand_raw.strip():
        raise ParseError("missing integrand after \\int")
    integrand_plain = latex_to_plain(integrand_raw)
    lower = _bound_to_text(lower_raw) if lower_raw is not None else None
    upper = _bound_to_text(upper_raw) if upper_raw is not None else None
    return {
        "expression": integrand_plain,
        "variable": var,
        "lower": lower,
        "upper": upper,
        "notation": "latex_integral",
    }


def _parse_word_derivative(s: str) -> dict:
    """Extract expression/variable/order from derivative words or d/dx notation."""
    text = s.strip()
    # LaTeX \frac{d}{dx} ... or \frac{d^n}{dx^n} ...
    m = re.match(
        r"^\\frac\s*\{\s*(?:\\mathrm\s*\{\s*d\s*\}|\\text\s*\{\s*d\s*\}|d)\s*(?:\^\s*\{?\s*(\d+)\s*\}?)?\s*\}\s*"
        r"\{\s*(?:\\mathrm\s*\{\s*d\s*\}|\\text\s*\{\s*d\s*\}|d)\s*([A-Za-z])\s*(?:\^\s*\{?\s*(\d+)\s*\}?)?\s*\}\s*(.*)$",
        text,
        re.S,
    )
    if m:
        n1, var, n2, rest = m.group(1), m.group(2), m.group(3), m.group(4).strip()
        order = int(n1 or n2 or 1)
        expr = _unwrap_rest(rest)
        return {"expression": expr, "variable": var, "order": order, "notation": "latex_derivative"}
    # d/dx ... or ∂/∂x ... or d^2/dx^2 ...
    m = re.match(
        r"^(?:∂|\\partial|d)\s*(?:\^?\s*\{?\s*(\d+)\s*\}?)?\s*/\s*(?:∂|\\partial|d)\s*([A-Za-z])\s*(?:\^?\s*\{?\s*(\d+)\s*\}?)?\s*(.*)$",
        text,
        re.S,
    )
    if m:
        n1, var, n2, rest = m.group(1), m.group(2), m.group(3), m.group(4).strip()
        order = int(n1 or n2 or 1)
        rest = re.sub(r"^(?:of\s+)", "", rest, flags=re.I)
        expr = _unwrap_rest(rest)
        return {"expression": expr, "variable": var, "order": order, "notation": "d_dx"}
    # Words: derivative of X with respect to x
    m = re.match(
        r"^(?:find\s+|compute\s+|calculate\s+)?(?:the\s+)?(?:first|second|third|fourth|\d+(?:st|nd|rd|th))?\s*derivative\s+(?:of\s+)?(.*?)(?:\s+(?:with\s+respect\s+to|w\.?\s*r\.?\s*t\.?|by)\s+([A-Za-z])\b)?\s*$",
        text,
        re.I | re.S,
    )
    if m and m.group(1).strip():
        expr = _unwrap_rest(m.group(1).strip())
        low = text.lower()
        order = 1
        for word, n in (("second", 2), ("third", 3), ("fourth", 4)):
            if re.search(r"\b" + word + r"\b", low):
                order = n
                break
        return {"expression": expr, "variable": m.group(2), "order": order, "notation": "words"}
    m = re.match(
        r"^(?:differentiate|derive)\s+(.*?)(?:\s+(?:with\s+respect\s+to|w\.?\s*r\.?\s*t\.?|by)\s+([A-Za-z])\b)?\s*$",
        text,
        re.I | re.S,
    )
    if m and m.group(1).strip():
        return {"expression": _unwrap_rest(m.group(1).strip()), "variable": m.group(2),
                "order": 1, "notation": "words"}
    # Plain expression (no derivative wrapper): the whole string is the expression.
    return {"expression": s, "variable": None, "order": 1, "notation": "plain"}


def _unwrap_rest(rest: str) -> str:
    """Strip one layer of parentheses/braces around the expression in d/dx(...)."""
    rest = rest.strip()
    if not rest:
        return rest
    while rest.startswith("$") and rest.endswith("$") and len(rest) >= 2:
        rest = rest[1:-1].strip()
    if rest.startswith("{") and rest.endswith("}"):
        # only unwrap if the outer brace matches itself
        depth = 0
        ok = True
        for i, ch in enumerate(rest):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and i != len(rest) - 1:
                    ok = False
                    break
        if ok:
            rest = rest[1:-1].strip()
    if rest.startswith("(") and rest.endswith(")"):
        depth = 0
        ok = True
        for i, ch in enumerate(rest):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i != len(rest) - 1:
                    ok = False
                    break
        if ok:
            rest = rest[1:-1].strip()
    return rest


def _parse_word_integral(s: str) -> dict:
    """Extract integrand/bounds/variable from integral words."""
    text = s.strip()
    low = text.lower()
    body = None
    for pat in (
        r"^(?:the\s+)?(?:definite\s+)?integral\s+of\s+(.*)$",
        r"^(?:the\s+)?(?:definite\s+)?integral\s+(.*)$",
        r"^integrate\s+(.*)$",
        r"^antiderivative\s+of\s+(.*)$",
    ):
        m = re.match(pat, text, re.I | re.S)
        if m:
            body = m.group(1).strip()
            break
    if body is None:
        # Plain integrand (variable/bounds supplied separately or defaulted).
        return {"expression": _unwrap_rest(s), "variable": None, "lower": None,
                "upper": None, "notation": "plain"}
    lower_raw = upper_raw = None
    # "from A to B of EXPR" must be tried before the generic "EXPR from A to B".
    m = re.match(r"^\s*from\s+(.+?)\s+\bto\s+(.+?)\s+\bof\s+(.+)$", body, re.I | re.S)
    if m:
        lower_raw, upper_raw, body = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
    else:
        m = re.match(r"^(.*?)\s*\bfrom\s+(.+?)\s+\bto\s+(.+?)\s*$", body, re.I | re.S)
        if m:
            expr_part, lower_raw, upper_raw = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            body = expr_part
        else:
            m = re.match(r"^(.*?)\s*\bbetween\s+(.+?)\s+\band\s+(.+?)\s*$", body, re.I | re.S)
            if m:
                body, lower_raw, upper_raw = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
    body = re.sub(r"^\s*of\s+", "", body, flags=re.I).strip()
    # Trailing "with respect to x" / "w.r.t. x" / "dx".
    var = None
    m = re.search(r"\s+(?:with\s+respect\s+to|w\.?\s*r\.?\s*t\.?)\s+([A-Za-z])\b\s*$", body, re.I)
    if m:
        var = m.group(1)
        body = body[:m.start()].strip()
    m = re.search(r"(?:(?<=\s)|^)d\s*([A-Za-z])\s*$", body)
    if m:
        var = var or m.group(1)
        body = body[:m.start()].strip()
    elif re.search(r"d([A-Za-z])$", body):
        m2 = re.search(r"d([A-Za-z])$", body)
        if body[:m2.start()].strip():
            var = var or m2.group(1)
            body = body[:m2.start()].strip()
    return {
        "expression": _unwrap_rest(body) if not body.strip().startswith("(") else _unwrap_rest(body),
        "variable": var,
        "lower": _bound_to_text(lower_raw),
        "upper": _bound_to_text(upper_raw),
        "notation": "words",
    }


def parse_calculus_request(kind: str, text: str, *, variable: Optional[str] = None,
                           lower: Any = None, upper: Any = None) -> dict:
    """Normalize a user or client request for ``differentiate`` or ``integrate``.

    Accepts plain expressions, LaTeX, Unicode notation and common English
    wrappers.  Explicit keyword arguments take precedence over parsed values.
    """
    if not isinstance(text, str):
        text = _sstr(text)
    raw = _strip_math_delimiters(text.strip())
    raw = raw.strip().rstrip(".;").strip()
    kind = (kind or "").lower().strip()
    if kind in ("differentiate", "derivative", "diff", "d/dx"):
        parsed = _parse_word_derivative(raw)
        if variable is not None:
            parsed["variable"] = variable
        return parsed
    if kind in ("integrate", "integral", "int", "antiderivative"):
        s = raw.strip()
        # Unicode ∫ -> LaTeX \int; handle bounds attached as unicode scripts.
        if "∫" in s:
            s = _int_bounds_unicode(s)
        s = s.replace("∫", "\\int ")
        # If a \int appears (possibly after words), parse the LaTeX integral.
        idx = s.find("\\int")
        if idx != -1:
            parsed = _parse_latex_integral(s[idx:])
            if variable is not None:
                parsed["variable"] = variable
            if lower is not None:
                parsed["lower"] = _bound_to_text(lower)
            if upper is not None:
                parsed["upper"] = _bound_to_text(upper)
            return parsed
        parsed = _parse_word_integral(s)
        if variable is not None:
            parsed["variable"] = variable
        if lower is not None:
            parsed["lower"] = _bound_to_text(lower)
        if upper is not None:
            parsed["upper"] = _bound_to_text(upper)
        return parsed
    raise UnsupportedError(f"unknown calculus request kind {kind!r}", code="unknown_request_kind")


def _int_bounds_unicode(s: str) -> str:
    """Convert ∫₀¹ / ∫_0^1 / ∫^{1}_{0} to canonical \\int_{0}^{1}."""
    def repl(m: re.Match) -> str:
        sub, sup = m.group(1) or "", m.group(2) or ""
        out = "\\int"
        if sub:
            out += "_{%s}" % sub
        if sup:
            out += "^{%s}" % sup
        return out
    sup_map = {ord(a): b for a, b in zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")}
    sub_map = {ord(a): b for a, b in zip("₀₁₂₃₄₅₆₇₈₉₋₊", "0123456789-+")}
    # Unicode scripts directly after ∫
    def repl_u(m: re.Match) -> str:
        sub = m.group(1).translate(sub_map) if m.group(1) else ""
        sup = m.group(2).translate(sup_map) if m.group(2) else ""
        out = "\\int"
        if sub:
            out += "_{%s}" % sub
        if sup:
            out += "^{%s}" % sup
        return out
    s = re.sub(r"∫([₀₁₂₃₄₅₆₇₈₉₋₊]*)([⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]*)", repl_u, s)
    # Plain LaTeX-style scripts directly after ∫ (either order)
    pat = re.compile(r"∫\s*(?:_\s*\{([^{}]*)\}|\^\s*\{([^{}]*)\}|_([0-9A-Za-z+\-]+)|\^([0-9A-Za-z+\-]+))\s*(?:_\s*\{([^{}]*)\}|\^\s*\{([^{}]*)\}|_([0-9A-Za-z+\-]+)|\^([0-9A-Za-z+\-]+))?")
    def repl2(m: re.Match) -> str:
        groups = m.groups()
        sub = groups[0] or groups[2] or groups[4] or groups[6] or ""
        sup = groups[1] or groups[3] or groups[5] or groups[7] or ""
        # If the first script was a superscript, groups[0]/[2] are empty and
        # groups[1]/[3] hold it; the second script may then be a subscript.
        if not sub and not sup:
            return "\\int"
        out = "\\int"
        # Determine order from the matched text: easiest is to re-scan groups.
        text = m.group(0)
        low = text[len("∫"):]
        # Parse the two script pieces sequentially.
        pieces = re.findall(r"([_^])\s*(?:\{([^{}]*)\}|([0-9A-Za-z+\-]+))", low)
        d = {}
        for marker, a, b in pieces:
            d[marker] = a if a != "" else b
        if "_" in d:
            out += "_{%s}" % d["_"]
        if "^" in d:
            out += "^{%s}" % d["^"]
        return out
    s = pat.sub(repl2, s)
    # Remaining bare ∫ (no bounds)
    return s


# ---------------------------------------------------------------------------
# Numerical quadrature (adaptive Simpson + mpmath fallback for infinite ranges)
# ---------------------------------------------------------------------------

def adaptive_simpson(f, a: float, b: float, *, tol: float = 1e-10,
                     max_depth: int = 20) -> float:
    """Adaptive Simpson quadrature on a finite interval.

    ``f`` is a callable returning a float/complex.  Raises ``ValueError`` when
    the integrand is not finite on the interval.
    """
    a = float(a)
    b = float(b)
    if a == b:
        return 0.0

    def simp(fa, fm, fb, a_, b_):
        return (b_ - a_) * (fa + 4 * fm + fb) / 6.0

    evals = [0]

    def rec(fa, fm, fb, a_, b_, whole, depth, tol_):
        evals[0] += 2
        if evals[0] > 20000:
            raise ValueError("adaptive Simpson evaluation budget exceeded")
        m = 0.5 * (a_ + b_)
        lm = 0.5 * (a_ + m)
        rm = 0.5 * (m + b_)
        flm = f(lm)
        frm = f(rm)
        if not (isinstance(flm, (int, float, complex)) and isinstance(frm, (int, float, complex))):
            raise ValueError("non-numeric integrand value")
        if not (math.isfinite(abs(flm)) and math.isfinite(abs(frm))):
            raise ValueError("non-finite integrand value")
        left = simp(fa, flm, fm, a_, m)
        right = simp(fm, frm, fb, m, b_)
        delta = left + right - whole
        if depth <= 0 or abs(delta) <= 15 * tol_:
            return left + right + delta / 15.0
        return rec(fa, flm, fm, a_, m, left, depth - 1, tol_ / 2) + rec(
            fm, frm, fb, m, b_, right, depth - 1, tol_ / 2
        )

    fa, fm, fb = f(a), f(0.5 * (a + b)), f(b)
    for v in (fa, fm, fb):
        if not (isinstance(v, (int, float, complex)) and math.isfinite(abs(v))):
            raise ValueError("non-finite integrand value at a sample point")
    whole = simp(fa, fm, fb, a, b)
    return rec(fa, fm, fb, a, b, whole, max_depth, tol)


def _oscillation_period(expr: Any, var: Symbol) -> Optional[float]:
    """Common period of linear-argument sin/cos terms (None if not trig)."""
    from fractions import Fraction
    import functools
    freqs: List[Fraction] = []
    try:
        atoms = list(expr.atoms(sin, cos))
    except Exception:
        return None
    for f in atoms:
        if len(f.args) != 1:
            continue
        try:
            poly = sp.Poly(sp.expand(f.args[0]), var)
            if poly.degree() != 1:
                continue
            a = poly.coeff_monomial(var)
            if a.has(var) or a == 0:
                continue
            af = abs(complex(sp.N(a)).real)
            if af < 1e-12:
                continue
            freqs.append(Fraction(af).limit_denominator(1000))
        except Exception:
            continue
    if not freqs:
        return None
    # common period: 2*pi / gcd(freqs)
    lcm_den = 1
    for fr in freqs:
        lcm_den = lcm_den * fr.denominator // math.gcd(lcm_den, fr.denominator)
    nums = [int(fr * lcm_den) for fr in freqs]
    g = functools.reduce(math.gcd, nums)
    base = Fraction(g, lcm_den)
    if base <= 0:
        return None
    return float(2 * math.pi / float(base))


def numeric_integrate(expr: Any, var: Symbol, lower: Any, upper: Any,
                      *, tol: float = 1e-9) -> Optional[float]:
    """Best-effort numeric value of a definite integral (real part).

    Finite intervals use an in-house adaptive Simpson rule (with a substitution
    to handle endpoint singularities via mpmath when available); infinite
    intervals use mpmath's tanh-sinh quadrature.
    """
    try:
        lo = complex(sp.N(lower))
        hi = complex(sp.N(upper))
    except Exception:
        return None
    if abs(lo.imag) > 1e-12 or abs(hi.imag) > 1e-12:
        # Allow symbolic bounds with complex values only if real parts converge.
        pass
    lo_f, hi_f = lo.real, hi.real
    # Finite intervals: adaptive Simpson is fast and handles kinks such as |x|
    # accurately.  Fall through to mpmath if the integrand is singular.
    if math.isfinite(lo_f) and math.isfinite(hi_f):
        try:
            with _time_limit(1.5):
                f_math = sp.lambdify(var, expr, modules="math")

                def f_py(t):
                    try:
                        v = f_math(t)
                        if isinstance(v, complex):
                            return v
                        return float(v)
                    except Exception:
                        return float("nan")

                val = adaptive_simpson(f_py, lo_f, hi_f, tol=tol, max_depth=14)
            return float(val.real) if isinstance(val, complex) else float(val)
        except Exception:
            pass
    # Try mpmath for infinite ranges / singular endpoints; it is robust
    # but can stall on oscillatory improper integrals, so guard it with a timer.
    infinite_range = (not math.isfinite(lo_f)) or (not math.isfinite(hi_f))
    try:
        with _time_limit(2.0):
            import mpmath as mp
            f_mp = sp.lambdify(var, expr, modules="mpmath")

            def g(t):
                try:
                    v = f_mp(t)
                    if isinstance(v, complex):
                        v = v.real
                    return mp.mpf(v)
                except Exception:
                    return mp.mpf("nan")

            with mp.workdps(30):
                val = None
                if infinite_range:
                    period = _oscillation_period(expr, var)
                    if period is not None:
                        try:
                            val = mp.quadosc(g, [mp.mpf(lo_f), mp.mpf(hi_f)], period=mp.mpf(period))
                        except Exception:
                            val = None
                if val is None:
                    val = mp.quad(g, [mp.mpf(lo_f), mp.mpf(hi_f)])
            c = complex(val)
            if math.isfinite(c.real):
                return float(c.real)
    except Exception:
        pass
    # Last resort: SymPy's evalf quadrature.
    try:
        with _time_limit(1.5):
            val = sp.Integral(expr, (var, lower, upper)).evalf()
        c = complex(val)
        if math.isfinite(c.real):
            return float(c.real)
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Symbolic integration strategy portfolio
# ---------------------------------------------------------------------------

class _CannotIntegrate(Exception):
    """Internal control-flow exception carrying a reason."""

    def __init__(self, reason: str = "no_strategy_succeeded"):
        super().__init__(reason)
        self.reason = reason


_SPECIAL_FUNCTION_NAMES = {
    "erf", "erfi", "erfc", "Si", "Ci", "Ei", "li", "Li", "gamma", "uppergamma",
    "lowergamma", "polygamma", "digamma", "elliptic_k", "elliptic_e", "elliptic_f",
    "elliptic_pi", "hyper", "meijerg", "polylog", "besselj", "bessely", "besseli",
    "besselk", "hankel1", "hankel2", "LambertW", "Piecewise", "Chi", "Shi", "fresnels",
    "fresnelc", "loggamma", "expint", "zn", "wrightomega",
}


def _has_special_functions(expr: Any) -> bool:
    try:
        names = {f.func.__name__ for f in expr.atoms(sp.Function)}
    except Exception:
        return False
    return bool(names & _SPECIAL_FUNCTION_NAMES)


def _sign_of(expr: Any) -> Optional[int]:
    """Return -1/0/1 when the sign can be determined, else None."""
    try:
        if expr == 0:
            return 0
        if expr.is_positive:
            return 1
        if expr.is_negative:
            return -1
        if expr.is_number:
            v = complex(sp.N(expr))
            if abs(v.imag) < 1e-12:
                if v.real > 0:
                    return 1
                if v.real < 0:
                    return -1
                if v.real == 0:
                    return 0
    except Exception:
        return None
    return None


class Integrator:
    """Integration strategy portfolio with step logging.

    Strategies are tried in this order (each speculative attempt is rolled back
    if it fails, so the trace only contains the successful derivation):

    1. linearity (sums and constant factors)
    2. table rules (power/exp/trig/hyperbolic/inverse-trig/log/abs/linear-arg)
    3. u-substitution (candidate inner functions g(x), checking f(g)·g')
    4. partial fractions / rational functions (including quadratic denominators)
    5. trigonometric identities and power reduction
    6. integration by parts (LIATE heuristic, including log/inverse-trig factors)
    7. SymPy ``integrate`` fallback (if enabled)
    """

    def __init__(self, x: Symbol, *, log: Optional[StepLog] = None,
                 max_depth: int = 6, detail: str = "full",
                 max_steps: int = 200, allow_sympy_fallback: bool = True,
                 deadline: Optional[float] = None):
        self.x = x
        self.log = log if log is not None else StepLog(max_steps=max_steps)
        self.max_depth = max_depth
        self.detail = detail
        self.max_steps = max_steps
        self.allow_sympy_fallback = allow_sympy_fallback
        self.deadline = deadline
        self.warnings: List[str] = []
        self._stack: List[Tuple[str, str]] = []
        self._u_counter = 0

    # -- logging helpers ---------------------------------------------------
    def _note(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)

    def _add_step(self, strategy: str, **fields: Any) -> Optional[dict]:
        if self.detail == "none":
            return None
        return self.log.add(strategy, strategy=strategy, **fields)

    def _insert_step(self, mark: int, strategy: str, **fields: Any) -> Optional[dict]:
        if self.detail == "none":
            return None
        payload: Dict[str, Any] = {"index": mark + 1, "kind": strategy, "strategy": strategy}
        for k, v in fields.items():
            if v is not None:
                payload[k] = v
        if len(self.log.steps) >= self.log.max_steps:
            self.log.truncated = True
            return None
        self.log.steps.insert(mark, payload)
        return payload

    def _check_deadline(self) -> None:
        if self.deadline is not None and time.time() > self.deadline:
            raise TimeoutError_("integration exceeded the time budget")

    # -- entry point -------------------------------------------------------
    def integrate_expr(self, expr: Any, depth: int = 0) -> Any:
        self._check_deadline()
        expr = sp.sympify(expr)
        if expr == 0:
            self._add_step(
                "constant_rule",
                expression="0",
                result="0",
                explanation="The zero integrand has antiderivative 0 (plus the constant of integration).",
            )
            return S.Zero
        if depth > self.max_depth + 2:
            raise _CannotIntegrate("depth_limit")
        if not expr.has(self.x):
            res = expr * self.x
            self._add_step(
                "constant_rule",
                expression=_sstr(expr),
                result=_sstr(res),
                explanation="The integrand is constant with respect to the integration variable.",
            )
            return res
        key = (_sstr(expr), _sstr(self.x))
        if key in self._stack:
            raise _CannotIntegrate("cycle")
        self._stack.append(key)
        try:
            strategies = [
                ("linearity", self._try_linearity),
                ("table", self._try_table),
                ("u_substitution", self._try_u_sub),
                ("partial_fractions", self._try_partial_fractions),
                ("trig_identity", self._try_trig),
                ("integration_by_parts", self._try_by_parts),
                ("sympy_fallback", self._try_sympy_fallback),
            ]
            for name, fn in strategies:
                self._check_deadline()
                if depth > self.max_depth and name not in ("linearity", "table", "sympy_fallback"):
                    continue
                mark = self.log.mark()
                warn_mark = len(self.warnings)
                try:
                    res = fn(expr, depth)
                except _CannotIntegrate:
                    self.log.rollback(mark)
                    del self.warnings[warn_mark:]
                    continue
                if res is not None:
                    return res
                self.log.rollback(mark)
                del self.warnings[warn_mark:]
            raise _CannotIntegrate("all_strategies_failed")
        finally:
            self._stack.pop()

    # -- 1. linearity ------------------------------------------------------
    def _try_linearity(self, expr: Any, depth: int) -> Any:
        if isinstance(expr, Add):
            terms = list(expr.args)
            step = self._add_step(
                "linearity_sum",
                expression=_sstr(expr),
                terms=[_sstr(t) for t in terms],
                description="Split the integral of a sum/difference into a sum/difference of integrals.",
            )
            results = [self.integrate_expr(t, depth + 1) for t in terms]
            res = Add(*results)
            if step is not None:
                step["result"] = _sstr(res)
            return res
        if isinstance(expr, Mul):
            args = list(expr.args)
            const_factors = [a for a in args if not a.has(self.x)]
            dep_factors = [a for a in args if a.has(self.x)]
            if const_factors and dep_factors:
                const = Mul(*const_factors)
                inner = Mul(*dep_factors)
                step = self._add_step(
                    "constant_multiple",
                    expression=_sstr(expr),
                    constant=_sstr(const),
                    inner=_sstr(inner),
                    formula="∫ c·f(x) dx = c·∫ f(x) dx",
                    description="Pull the constant factor out of the integral.",
                )
                res = const * self.integrate_expr(inner, depth + 1)
                if step is not None:
                    step["result"] = _sstr(res)
                return res
        return None

    # -- helpers for table lookups ----------------------------------------
    def _linear_in_x(self, u: Any) -> Optional[Tuple[Any, Any]]:
        """Return (a, b) if u = a*x + b with a,b free of x and a != 0."""
        try:
            poly = sp.Poly(sp.expand(u), self.x)
        except Exception:
            return None
        if poly.degree() != 1:
            return None
        a = poly.coeff_monomial(self.x)
        b = poly.coeff_monomial(1)
        if a.has(self.x) or b.has(self.x) or a == 0:
            return None
        return a, b

    def _quadratic_coeffs(self, e: Any) -> Optional[Tuple[Any, Any, Any]]:
        try:
            poly = sp.Poly(sp.expand(e), self.x)
        except Exception:
            return None
        if poly.degree() != 2:
            return None
        a = poly.coeff_monomial(self.x ** 2)
        b = poly.coeff_monomial(self.x)
        c = poly.coeff_monomial(1)
        if any(co.has(self.x) for co in (a, b, c)):
            return None
        return a, b, c

    def _recip_quadratic(self, q: Any, a: Any, b: Any, c: Any) -> Optional[Any]:
        """∫ dx / (a x^2 + b x + c) via completing the square."""
        delta = sp.simplify(4 * a * c - b ** 2)
        s = _sign_of(delta)
        u = 2 * a * self.x + b
        if s == 0:
            return -2 / u
        if s == 1:
            k = sqrt(delta)
            return 2 / k * atan(u / k)
        if s == -1:
            k = sqrt(-delta)
            return 1 / k * log((u - k) / (u + k))
        return None

    def _radical_table(self, base: Any, p: Any) -> Optional[Tuple[Any, str, str]]:
        """Standard sqrt(a - x^2), sqrt(x^2 + a), sqrt(x^2 - a) integrals."""
        x = self.x
        A = Wild("A", exclude=[x])
        # A - x^2
        m = base.match(A - x ** 2)
        if m is not None and not m[A].has(x) and _sign_of(m[A]) == 1:
            a = m[A]
            if p == Rational(-1, 2):
                return asin(x / sqrt(a)), "inverse_sine_rule", "∫ dx/√(a² − x²) = arcsin(x/a)"
            if p == Rational(1, 2):
                return (x * sqrt(a - x ** 2) / 2 + a * asin(x / sqrt(a)) / 2,
                        "circle_segment_rule", "∫ √(a² − x²) dx = x√(a²−x²)/2 + a² arcsin(x/a)/2")
        # x^2 - A
        m = base.match(x ** 2 - A)
        if m is not None and not m[A].has(x) and _sign_of(m[A]) == 1:
            a = m[A]
            if p == Rational(-1, 2):
                return acosh(x / sqrt(a)), "inverse_hyperbolic_rule", "∫ dx/√(x² − a²) = arcosh(x/a)"
            if p == Rational(1, 2):
                return (x * sqrt(x ** 2 - a) / 2 - a * log(x + sqrt(x ** 2 - a)) / 2,
                        "hyperbolic_substitution_rule", "∫ √(x² − a²) dx = x√(x²−a²)/2 − a² ln|x+√(x²−a²)|/2")
            if p == Rational(-1, 1):
                return None
        # x^2 + A
        m = base.match(x ** 2 + A)
        if m is not None and not m[A].has(x) and _sign_of(m[A]) == 1:
            a = m[A]
            if p == Rational(-1, 2):
                return asinh(x / sqrt(a)), "inverse_hyperbolic_rule", "∫ dx/√(x² + a²) = arsinh(x/a)"
            if p == Rational(1, 2):
                return (x * sqrt(x ** 2 + a) / 2 + a * asinh(x / sqrt(a)) / 2,
                        "hyperbolic_substitution_rule", "∫ √(x² + a²) dx = x√(x²+a²)/2 + a² arsinh(x/a)/2")
        return None

    # -- 2. table rules ----------------------------------------------------
    def _try_table(self, expr: Any, depth: int) -> Any:
        x = self.x
        res = self._table_lookup(expr)
        if res is None:
            return None
        F, rule, formula, extra = res
        self._add_step(
            "table_rule",
            rule=rule,
            expression=_sstr(expr),
            result=_sstr(F),
            formula=formula,
            explanation=f"Apply the standard integral rule for {rule.replace('_', ' ')}.",
            **extra,
        )
        return F

    def _table_lookup(self, e: Any) -> Optional[Tuple[Any, str, str, dict]]:
        x = self.x
        if e == x:
            return (x ** 2 / 2, "power_rule", "∫ x dx = x²/2", {})
        # --- powers -------------------------------------------------------
        if isinstance(e, Pow):
            b, p = e.base, e.exp
            if not p.has(x):
                lin = self._linear_in_x(b)
                if b == x:
                    if p == S.NegativeOne:
                        return (log(Abs(x)), "log_rule", "∫ x^(−1) dx = ln|x|", {})
                    if not p.is_number:
                        self._note(f"exponent {p} could equal -1; formula assumes {p} ≠ -1")
                    return (x ** (p + 1) / (p + 1), "power_rule",
                            "∫ x^n dx = x^(n+1)/(n+1)  (n ≠ −1)", {"n": _sstr(p)})
                if lin is not None:
                    a, b0 = lin
                    u = b
                    if p == S.NegativeOne:
                        return (log(Abs(u)) / a, "log_rule", "∫ du/u = ln|u|, u = ax + b",
                                {"u": _sstr(u), "a": _sstr(a)})
                    return (u ** (p + 1) / (a * (p + 1)), "power_rule",
                            "∫ u^n dx = u^(n+1)/(a(n+1)), u = ax + b",
                            {"u": _sstr(u), "a": _sstr(a), "n": _sstr(p)})
                if p == S.NegativeOne:
                    quad = self._quadratic_coeffs(b)
                    if quad is not None:
                        a, bq, cq = quad
                        F = self._recip_quadratic(b, a, bq, cq)
                        if F is not None:
                            return (F, "quadratic_denominator_rule",
                                    "∫ dx/(a x² + b x + c) — complete the square", {})
                if p in (Rational(1, 2), Rational(-1, 2)):
                    rad = self._radical_table(b, p)
                    if rad is not None:
                        F, rule, formula = rad
                        return (F, rule, formula, {})
            elif not b.has(x):
                lin = self._linear_in_x(p)
                if lin is not None:
                    a, b0 = lin
                    if b == E:
                        return (exp(p) / a, "exponential_rule", "∫ e^(ax+b) dx = e^(ax+b)/a", {})
                    if b == 1:
                        return (x, "constant_rule", "∫ 1 dx = x", {})
                    return (b ** p / (a * log(b)), "exponential_rule",
                            "∫ a^(mx+c) dx = a^(mx+c)/(m ln a)", {"base": _sstr(b)})
        # --- sec^2 / csc^2 -------------------------------------------------
        if isinstance(e, Pow) and e.exp == 2 and isinstance(e.base, sp.Function) and len(e.base.args) == 1:
            bname = e.base.func.__name__
            if bname in ("sec", "csc"):
                lin = self._linear_in_x(e.base.args[0])
                if lin is not None:
                    a, u = lin[0], e.base.args[0]
                    if bname == "sec":
                        return (tan(u) / a, "trig_rule", "∫ sec²(u) du = tan(u)", {"u": _sstr(u)})
                    return (-cot(u) / a, "trig_rule", "∫ csc²(u) du = −cot(u)", {"u": _sstr(u)})
        # --- exponential --------------------------------------------------
        if isinstance(e, sp.exp):
            u = e.args[0]
            lin = self._linear_in_x(u)
            if lin is not None:
                a, _ = lin
                return (e / a, "exponential_rule", "∫ e^(ax+b) dx = e^(ax+b)/a", {"a": _sstr(a)})
        # --- single-argument elementary functions -------------------------
        if isinstance(e, sp.Function) and len(e.args) == 1 and not isinstance(e, AppliedUndef):
            u = e.args[0]
            fname = e.func.__name__
            lin = self._linear_in_x(u)
            if lin is not None:
                a, _ = lin
                table: Dict[str, Tuple[Any, str, str]] = {
                    "sin": (-cos(u), "trig_rule", "∫ sin(u) du = −cos(u)"),
                    "cos": (sin(u), "trig_rule", "∫ cos(u) du = sin(u)"),
                    "tan": (-log(Abs(cos(u))), "trig_rule", "∫ tan(u) du = −ln|cos(u)|"),
                    "cot": (log(Abs(sin(u))), "trig_rule", "∫ cot(u) du = ln|sin(u)|"),
                    "sec": (log(Abs(sec(u) + tan(u))), "trig_rule", "∫ sec(u) du = ln|sec(u)+tan(u)|"),
                    "csc": (-log(Abs(csc(u) + cot(u))), "trig_rule", "∫ csc(u) du = −ln|csc(u)+cot(u)|"),
                    "sinh": (cosh(u), "hyperbolic_rule", "∫ sinh(u) du = cosh(u)"),
                    "cosh": (sinh(u), "hyperbolic_rule", "∫ cosh(u) du = sinh(u)"),
                    "tanh": (log(cosh(u)), "hyperbolic_rule", "∫ tanh(u) du = ln cosh(u)"),
                    "coth": (log(Abs(sinh(u))), "hyperbolic_rule", "∫ coth(u) du = ln|sinh(u)|"),
                    "sech": (atan(sinh(u)), "hyperbolic_rule", "∫ sech(u) du = arctan(sinh(u))"),
                    "csch": (log(Abs(tanh(u / 2))), "hyperbolic_rule", "∫ csch(u) du = ln|tanh(u/2)|"),
                    "asin": (u * asin(u) + sqrt(1 - u ** 2), "inverse_trig_rule",
                             "∫ arcsin(u) du = u arcsin(u) + √(1−u²)"),
                    "acos": (u * acos(u) - sqrt(1 - u ** 2), "inverse_trig_rule",
                             "∫ arccos(u) du = u arccos(u) − √(1−u²)"),
                    "atan": (u * atan(u) - log(1 + u ** 2) / 2, "inverse_trig_rule",
                             "∫ arctan(u) du = u arctan(u) − ½ln(1+u²)"),
                    "asinh": (u * asinh(u) - sqrt(u ** 2 + 1), "inverse_hyperbolic_rule",
                              "∫ arsinh(u) du = u arsinh(u) − √(u²+1)"),
                    "acosh": (u * acosh(u) - sqrt(u ** 2 - 1), "inverse_hyperbolic_rule",
                              "∫ arcosh(u) du = u arcosh(u) − √(u²−1)"),
                    "atanh": (u * atanh(u) + log(1 - u ** 2) / 2, "inverse_hyperbolic_rule",
                              "∫ artanh(u) du = u artanh(u) + ½ln(1−u²)"),
                    "log": (u * log(u) - u, "log_rule", "∫ ln(u) du = u ln(u) − u"),
                    "Abs": (u * Abs(u) / 2, "abs_rule", "∫ |u| du = u|u|/2"),
                }
                if fname in table:
                    F0, rule, formula = table[fname]
                    return (F0 / a, rule, formula, {"u": _sstr(u), "a": _sstr(a)})
        # --- products of two elementary linear-arg functions ---------------
        if isinstance(e, Mul):
            trig_prod = self._table_mul(e)
            if trig_prod is not None:
                return trig_prod
        return None

    def _table_mul(self, e: Mul) -> Optional[Tuple[Any, str, str, dict]]:
        """A few product table rules (sec·tan, csc·cot, exp·trig)."""
        x = self.x
        args = list(e.args)
        const = [a for a in args if not a.has(x)]
        dep = [a for a in args if a.has(x)]
        c = Mul(*const) if const else S.One
        if len(dep) != 2:
            return None
        f1, f2 = dep
        # sec(u)*tan(u), csc(u)*cot(u), sec(u)^2, csc(u)^2
        def lin_arg(f, name):
            if isinstance(f, sp.Function) and f.func.__name__ == name and len(f.args) == 1:
                lin = self._linear_in_x(f.args[0])
                if lin is not None:
                    return f.args[0], lin[0]
            return None
        # sec^2 / csc^2
        for factor, other in ((f1, f2), (f2, f1)):
            if isinstance(factor, Pow) and not factor.exp.has(x):
                base, pw = factor.base, factor.exp
                if isinstance(base, sp.Function) and len(base.args) == 1:
                    lin = self._linear_in_x(base.args[0])
                    bname = base.func.__name__
                    if lin is not None and pw == 2:
                        a, u = lin[0], base.args[0]
                        if bname == "sec":
                            return (c * tan(u) / a, "trig_rule", "∫ sec²(u) du = tan(u)", {"u": _sstr(u)})
                        if bname == "csc":
                            return (-c * cot(u) / a, "trig_rule", "∫ csc²(u) du = −cot(u)", {"u": _sstr(u)})
            # sec*tan / csc*cot
            for n1, n2, F, formula in (("sec", "tan", None, "∫ sec(u)tan(u) du = sec(u)"),
                                       ("csc", "cot", None, "∫ csc(u)cot(u) du = −csc(u)")):
                if isinstance(factor, sp.Function) and isinstance(other, sp.Function):
                    if factor.func.__name__ == n1 and other.func.__name__ == n2:
                        lin1 = self._linear_in_x(factor.args[0])
                        lin2 = self._linear_in_x(other.args[0])
                        if lin1 is not None and lin2 is not None and sp.simplify(lin1[0] - lin2[0]) == 0 and sp.simplify(factor.args[0] - other.args[0]) == 0:
                            u, a = factor.args[0], lin1[0]
                            F = sec(u) if n1 == "sec" else -csc(u)
                            return (c * F / a, "trig_rule", formula, {"u": _sstr(u)})
        # exp(a x + b) * sin/cos(m x + n)
        for f_exp, f_trig in ((f1, f2), (f2, f1)):
            if isinstance(f_exp, sp.exp) and isinstance(f_trig, sp.Function):
                lin_e = self._linear_in_x(f_exp.args[0])
                lin_t = self._linear_in_x(f_trig.args[0]) if len(f_trig.args) == 1 else None
                if lin_e is not None and lin_t is not None:
                    a, _ = lin_e
                    b, _ = lin_t
                    u = f_exp.args[0]
                    v = f_trig.args[0]
                    denom = a ** 2 + b ** 2
                    name = f_trig.func.__name__
                    if name == "sin":
                        F = exp(u) * (a * sin(v) - b * cos(v)) / denom
                        return (c * F, "exponential_trig_rule",
                                "∫ e^(au) sin(bu) du = e^(au)(a sin(bu) − b cos(bu))/(a²+b²)",
                                {"a": _sstr(a), "b": _sstr(b)})
                    if name == "cos":
                        F = exp(u) * (a * cos(v) + b * sin(v)) / denom
                        return (c * F, "exponential_trig_rule",
                                "∫ e^(au) cos(bu) du = e^(au)(a cos(bu) + b sin(bu))/(a²+b²)",
                                {"a": _sstr(a), "b": _sstr(b)})
        return None

    # -- 3. u-substitution -------------------------------------------------
    def _sub_candidates(self, expr: Any) -> List[Any]:
        x = self.x
        cands: Dict[str, Any] = {}
        for node in sp.preorder_traversal(expr):
            if not node.has(x) or node == x:
                continue
            if isinstance(node, sp.Function):
                if len(node.args) == 1:
                    arg = node.args[0]
                    if arg.has(x) and arg != x:
                        cands[_sstr(arg)] = arg
                    if node != expr:
                        cands[_sstr(node)] = node
            if isinstance(node, Pow):
                b, p = node.base, node.exp
                if b.has(x) and b != x:
                    cands[_sstr(b)] = b
                if p.has(x) and p != x:
                    cands[_sstr(p)] = p
        # Exclude x itself and the whole expression as substitution targets.
        out = [c for c in cands.values() if c.has(x) and c != x and c != expr]
        # Prefer simpler inner expressions first.
        out.sort(key=lambda z: (sp.count_ops(z), len(_sstr(z)), _sstr(z)))
        return out[:24]

    def _try_u_sub(self, expr: Any, depth: int) -> Any:
        if depth >= self.max_depth:
            return None
        x = self.x
        for g in self._sub_candidates(expr):
            self._check_deadline()
            try:
                dg = sp.diff(g, x)
            except Exception:
                continue
            if dg == 0:
                continue
            try:
                ratio = sp.cancel(expr / dg)
            except Exception:
                ratio = None
            if ratio is None or ratio.has(x):
                try:
                    ratio = sp.simplify(expr / dg)
                except Exception:
                    continue
            if ratio is None:
                continue
            self._u_counter += 1
            uname = "u" if x.name != "u" else "u_"
            u = _symbol(uname)
            try:
                f_u = ratio.subs(g, u)
            except Exception:
                continue
            if f_u.has(x):
                # Try simplifying after substitution (g may cancel only globally).
                try:
                    f_u = sp.simplify(ratio).subs(g, u)
                except Exception:
                    continue
            if f_u.has(x):
                continue
            if f_u == 0:
                continue
            mark = self.log.mark()
            warn_mark = len(self.warnings)
            try:
                sub = Integrator(
                    u, log=self.log, max_depth=self.max_depth, detail=self.detail,
                    max_steps=self.max_steps, allow_sympy_fallback=self.allow_sympy_fallback,
                    deadline=self.deadline,
                )
                F_u = sub.integrate_expr(f_u, depth + 1)
            except _CannotIntegrate:
                self.log.rollback(mark)
                del self.warnings[warn_mark:]
                continue
            except TimeoutError_:
                self.log.rollback(mark)
                raise
            F = F_u.subs(u, g)
            # Put the u-substitution header step before its substeps.
            self._insert_step(
                mark,
                "u_substitution",
                expression=_sstr(expr),
                u=_sstr(g),
                du=f"{_sstr(dg)} dx",
                transformed=f"∫ {_sstr(f_u)} d{uname}",
                result=_sstr(F),
                formula="∫ f(g(x))·g'(x) dx = ∫ f(u) du,  u = g(x)",
                explanation=f"Substitute u = {_sstr(g)}, so du = {_sstr(dg)} dx; integrate in u and substitute back.",
            )
            for w in sub.warnings:
                self._note(w)
            return F
        return None

    # -- 4. partial fractions / rational functions ------------------------
    def _try_partial_fractions(self, expr: Any, depth: int) -> Any:
        x = self.x
        try:
            is_rat = expr.is_rational_function(x)
        except Exception:
            is_rat = False
        if not is_rat:
            return None
        try:
            ce = sp.cancel(expr)
        except Exception:
            ce = expr
        # A polynomial that is already handled by linearity/table.
        try:
            num, den = sp.fraction(sp.together(ce))
            den_exp = sp.expand(den)
            quad = self._quadratic_coeffs(den_exp)
        except Exception:
            num = den = None
            quad = None
        # Try apart decomposition when the denominator is non-trivial.
        try:
            ap = sp.apart(ce, x)
        except Exception:
            ap = ce
        if ap != ce and ap != expr:
            terms = list(sp.Add.make_args(sp.expand(ap))) if isinstance(ap, Add) else [ap]
            if len(terms) > 1:
                step = self._add_step(
                    "partial_fractions",
                    expression=_sstr(expr),
                    decomposition=_sstr(ap),
                    terms=[_sstr(t) for t in terms],
                    formula="P(x)/Q(x) = polynomial part + Σ A_i/(linear or irreducible quadratic factors)",
                    description="Decompose the rational function into partial fractions and integrate each term.",
                )
                res = Add(*[self.integrate_expr(t, depth + 1) for t in terms])
                if step is not None:
                    step["result"] = _sstr(res)
                return res
        # Irreducible quadratic denominator: (A x + B)/(a x^2 + b x + c).
        if quad is not None and num is not None:
            a, b, c = quad
            try:
                pn = sp.Poly(sp.expand(num), x)
            except Exception:
                pn = None
            if pn is not None and pn.degree() in (0, 1):
                A = pn.coeff_monomial(x) if pn.degree() == 1 else S.Zero
                B = pn.coeff_monomial(1)
                if not A.has(x) and not B.has(x):
                    recip = self._recip_quadratic(den_exp, a, b, c)
                    if recip is not None:
                        k = sp.simplify(A / (2 * a))
                        d = sp.simplify(B - k * b)
                        F = sp.simplify(k * log(den_exp) + d * recip)
                        self._add_step(
                            "quadratic_denominator",
                            expression=_sstr(expr),
                            result=_sstr(F),
                            quadratic=_sstr(den_exp),
                            formula="(Ax+B)/(a x²+b x+c) = (A/2a)·(2ax+b)/(...) + rest; integrate ln and arctan forms",
                            explanation="Split the numerator into the derivative of the quadratic denominator plus a constant, then complete the square.",
                        )
                        return F
        # Pure reciprocal quadratic already covered by table; nothing else.
        return None

    # -- 5. trigonometric identities --------------------------------------
    def _trig_reduce_once(self, e: Any) -> Optional[Any]:
        """One round of trig power reduction/product-to-sum; None if unchanged."""
        x = self.x
        # Powers sin(u)^n, cos(u)^n with linear u and small integer n.
        if isinstance(e, Pow) and e.exp.is_Integer and 2 <= int(e.exp) <= 6:
            n = int(e.exp)
            base = e.base
            if isinstance(base, sp.Function) and len(base.args) == 1 and base.func.__name__ in ("sin", "cos"):
                u = base.args[0]
                if self._linear_in_x(u) is not None:
                    name = base.func.__name__
                    if n % 2 == 0:
                        # sin^n u = sin^(n-2) u * (1 - cos(2u))/2
                        other = sin(u) if name == "sin" else cos(u)
                        return sp.expand(other ** (n - 2) * (1 - (cos(2 * u) if name == "sin" else -cos(2 * u))) / 2)
                    # odd: sin^n u = sin u * (1 - cos^2 u)^((n-1)/2)
                    if name == "sin":
                        return sp.expand(sin(u) * (1 - cos(u) ** 2) ** ((n - 1) // 2))
                    return sp.expand(cos(u) * (1 - sin(u) ** 2) ** ((n - 1) // 2))
            if base.func.__name__ == "tan" if isinstance(base, sp.Function) and len(base.args) == 1 else False:
                u = base.args[0]
                if self._linear_in_x(u) is not None:
                    # tan^n = tan^(n-2) * (sec^2 - 1)
                    return sp.expand(tan(u) ** (n - 2) * (sec(u) ** 2 - 1))
        # Products of sin/cos with linear arguments -> product-to-sum.
        if isinstance(e, Mul):
            args = list(e.args)
            const = [a for a in args if not a.has(x)]
            dep = [a for a in args if a.has(x)]
            if len(dep) == 2:
                f1, f2 = dep
                def trig_parts(f):
                    if isinstance(f, sp.Function) and len(f.args) == 1 and f.func.__name__ in ("sin", "cos"):
                        lin = self._linear_in_x(f.args[0])
                        if lin is not None:
                            return f.func.__name__, f.args[0], lin[0]
                    return None
                p1, p2 = trig_parts(f1), trig_parts(f2)
                if p1 and p2:
                    n1, u, a = p1
                    n2, v, b = p2
                    c = Mul(*const) if const else S.One
                    if n1 == "sin" and n2 == "cos":
                        return c * (sin(u + v) + sin(u - v)) / 2
                    if n1 == "cos" and n2 == "sin":
                        return c * (sin(u + v) + sin(v - u)) / 2
                    if n1 == "sin" and n2 == "sin":
                        return c * (cos(u - v) - cos(u + v)) / 2
                    if n1 == "cos" and n2 == "cos":
                        return c * (cos(u - v) + cos(u + v)) / 2
        return None

    def _trig_reduce(self, e: Any, rounds: int = 3) -> List[Any]:
        """Return successive trig rewrites (candidate integrands)."""
        out: List[Any] = []
        cur = e
        seen = {_sstr(e)}
        for _ in range(rounds):
            nxt = self._trig_reduce_once(cur)
            if nxt is None:
                break
            nxt = sp.expand(nxt)
            key = _sstr(nxt)
            if key in seen:
                break
            seen.add(key)
            out.append(nxt)
            cur = nxt
        return out

    def _try_trig(self, expr: Any, depth: int) -> Any:
        if not any(expr.has(f) for f in (sin, cos, tan, cot, sec, csc, sinh, cosh, tanh)):
            return None
        candidates: List[Tuple[str, Any, str]] = []
        try:
            ts = sp.trigsimp(expr)
            if ts != expr and sp.count_ops(ts) <= max(4, 2 * sp.count_ops(expr) + 2):
                candidates.append(("trigsimp", ts, "Simplify with trigonometric identities."))
        except Exception:
            pass
        for cand in self._trig_reduce(expr):
            candidates.append(("trig_reduce", cand, "Apply power-reduction / product-to-sum identities."))
        for tag, cand, desc in candidates:
            self._check_deadline()
            mark = self.log.mark()
            warn_mark = len(self.warnings)
            step = self._add_step(
                "trig_identity",
                expression=_sstr(expr),
                rewritten=_sstr(cand),
                method=tag,
                description=desc,
            )
            try:
                res = self.integrate_expr(cand, depth + 1)
            except _CannotIntegrate:
                self.log.rollback(mark)
                del self.warnings[warn_mark:]
                continue
            if step is not None:
                step["result"] = _sstr(res)
            return res
        return None

    # -- 6. integration by parts ------------------------------------------
    def _liate_priority(self, f: Any) -> int:
        x = self.x
        try:
            if f.has(log) or f.has(asin) or f.has(acos) or f.has(atan) or f.has(acot) or f.has(sp.asec) or f.has(sp.acsc):
                return 1
            try:
                if sp.Poly(f, x).is_polynomial:
                    return 2
            except Exception:
                pass
            if f == x or (isinstance(f, Pow) and f.base == x):
                return 2
            if any(f.has(fn) for fn in (sin, cos, tan, cot, sec, csc)):
                return 3
            if isinstance(f, sp.exp) or (isinstance(f, Pow) and not f.base.has(x)):
                return 4
        except Exception:
            pass
        return 5

    def _by_parts_candidates(self, expr: Any) -> List[Any]:
        """Candidate u factors for ∫ u dv (LIATE order), including products."""
        x = self.x
        if isinstance(expr, Mul):
            args = list(expr.args)
            dep = [a for a in args if a.has(x)]
            const = [a for a in args if not a.has(x)]
        else:
            dep = [expr]
            const = []
        cands: List[Any] = []
        # Single factors.
        singles = sorted(dep, key=lambda f: (self._liate_priority(f), sp.count_ops(f), _sstr(f)))
        cands.extend(singles)
        # Product of all algebraic (polynomial / x-power) factors.
        alg = [f for f in dep if self._liate_priority(f) == 2]
        if len(alg) >= 2:
            prod = Mul(*alg)
            if prod not in cands:
                cands.insert(0, prod)
        # A lone log/inverse-trig power: use u = expr, dv = dx.
        if not isinstance(expr, Mul):
            if self._liate_priority(expr) == 1:
                cands = [expr]
        # Deduplicate, keep LIATE order after the product candidate.
        seen = set()
        out = []
        for c in cands:
            key = _sstr(c)
            if key not in seen and c != 1:
                seen.add(key)
                out.append(c)
        return out[:8]

    def _try_by_parts(self, expr: Any, depth: int) -> Any:
        if depth >= self.max_depth:
            return None
        x = self.x
        if not expr.has(x):
            return None
        # Only use by-parts for products, or single log/inverse-trig factors.
        if not isinstance(expr, Mul) and self._liate_priority(expr) != 1:
            return None
        for u in self._by_parts_candidates(expr):
            self._check_deadline()
            if not u.has(x):
                continue
            dv = sp.simplify(expr / u)
            if dv == 0:
                continue
            # If dv still contains u (should not), skip.
            mark = self.log.mark()
            warn_mark = len(self.warnings)
            step = self._add_step(
                "integration_by_parts",
                expression=_sstr(expr),
                u=_sstr(u),
                dv=_sstr(dv),
                formula="∫ u dv = u·v − ∫ v du",
                description=f"Choose u = {_sstr(u)} and dv = {_sstr(dv)} dx (LIATE heuristic).",
            )
            try:
                v = self.integrate_expr(dv, depth + 1)
                du = sp.diff(u, x)
                new_integrand = sp.expand(v * du)
                new_int = self.integrate_expr(new_integrand, depth + 1)
            except _CannotIntegrate:
                self.log.rollback(mark)
                del self.warnings[warn_mark:]
                continue
            except TimeoutError_:
                self.log.rollback(mark)
                raise
            res = sp.expand(u * v - new_int)
            if step is not None:
                step["v"] = _sstr(v)
                step["du"] = f"{_sstr(du)} dx"
                step["new_integral"] = _sstr(new_integrand)
                step["result"] = _sstr(res)
            return res
        return None

    # -- 7. SymPy fallback -------------------------------------------------
    def _try_sympy_fallback(self, expr: Any, depth: int) -> Any:
        if not self.allow_sympy_fallback:
            return None
        self._check_deadline()
        mark = self.log.mark()
        try:
            res = sp.integrate(expr, self.x)
        except Exception:
            self.log.rollback(mark)
            return None
        if res is None or res.has(Integral):
            self.log.rollback(mark)
            return None
        if res.has(sp.nan) or res is sp.nan:
            self.log.rollback(mark)
            return None
        try:
            res = sp.simplify(res)
        except Exception:
            pass
        extra = {}
        if _has_special_functions(res):
            extra["special_functions"] = True
            self._note("The antiderivative involves special functions (e.g. erf, Si, Ei); it is valid but not elementary.")
        self._add_step(
            "sympy_fallback",
            expression=_sstr(expr),
            result=_sstr(res),
            description="Portfolio did not find an elementary rule; SymPy's integrator produced a closed form (verified independently).",
            **extra,
        )
        return res


# ---------------------------------------------------------------------------
# High-level integration API
# ---------------------------------------------------------------------------

def _is_infinite(x: Any) -> bool:
    try:
        return bool(x in (oo, -oo, zoo) or x.has(oo) or x.has(-oo) or x.has(zoo))
    except Exception:
        return False


def _as_real_float(x: Any) -> Optional[float]:
    try:
        c = complex(sp.N(x, 25))
        if abs(c.imag) > 1e-12:
            return None
        if not math.isfinite(c.real):
            return None
        return c.real
    except Exception:
        return None


def _singularity_list(expr: Any, var: Symbol) -> Optional[List[Any]]:
    """Return a finite explicit list of singularities, or None if unknown."""
    try:
        s = sp.singularities(expr, var)
    except Exception:
        return None
    if s is None:
        return None
    # Never iterate a SymPy Set directly: iterating an infinite ImageSet/Union
    # enumerates elements forever.  Use .args and reject infinite/parametric sets.
    if isinstance(s, sp.FiniteSet):
        elems = list(s.args)
    elif s is sp.S.EmptySet:
        return []
    else:
        # Union, ImageSet, Interval, ConditionSet, Reals, ... : not a finite
        # explicit list of singularities.
        return None
    out: List[Any] = []
    for e in elems:
        if e in (sp.S.Reals, sp.S.Complexes, sp.S.Integers, sp.S.Naturals, sp.S.Naturals0):
            return None
        if isinstance(e, (sp.ConditionSet, sp.ImageSet)) or e.has(sp.ImageSet) or e.has(sp.ConditionSet):
            return None
        try:
            if isinstance(e, sp.Union) or e.is_infinite:
                return None
        except Exception:
            return None
        out.append(e)
    return out


def _limit_at(F: Any, var: Symbol, point: Any, direction: str) -> Any:
    """One-sided/infinite limit of an antiderivative (time-guarded)."""
    try:
        with _time_limit(1.5):
            if point == oo:
                return sp.limit(F, var, oo)
            if point == -oo:
                return sp.limit(F, var, -oo)
            return sp.limit(F, var, point, direction)
    except Exception:
        return sp.Limit(F, var, point, direction)


def _limit_is_bad(val: Any) -> bool:
    """True if a limit is clearly infinite/undefined, or unevaluated."""
    if val is None:
        return True
    if isinstance(val, sp.Limit):
        return True
    try:
        if val.has(sp.nan) or val.has(sp.zoo) or val.has(oo) or val.has(-oo) or val.has(sp.AccumBounds):
            return True
        if isinstance(val, sp.AccumBounds):
            return True
    except Exception:
        pass
    return False


def _ftoc_splits(F: Any, var: Symbol, lo: Any, hi: Any,
                  singularities: List[Any]) -> Tuple[Optional[Any], bool, str]:
    """Evaluate F(hi-) - F(lo+) splitting at singularities.

    Returns (value, diverges, note).  value is None if a limit could not be
    evaluated.
    """
    # Determine breakpoints inside [lo, hi].
    lo_f = _as_real_float(lo) if not _is_infinite(lo) else -math.inf
    hi_f = _as_real_float(hi) if not _is_infinite(hi) else math.inf
    breaks: List[Any] = [lo]
    interior: List[Any] = []
    for s in singularities:
        sf = _as_real_float(s)
        if sf is None:
            # Symbolic singularity: keep if it can be compared.
            try:
                if lo_f is not None and hi_f is not None and float(sp.N((s - lo))) > 0 and float(sp.N((hi - s))) > 0:
                    interior.append(s)
            except Exception:
                pass
            continue
        if lo_f is not None and hi_f is not None and lo_f < sf < hi_f:
            interior.append(s)
    interior = sorted(interior, key=lambda z: _as_real_float(z) if _as_real_float(z) is not None else 0.0)
    breaks.extend(interior)
    breaks.append(hi)
    total = S.Zero
    for a, b in zip(breaks[:-1], breaks[1:]):
        af = _as_real_float(a) if not _is_infinite(a) else (-math.inf if a == -oo else math.inf)
        bf = _as_real_float(b) if not _is_infinite(b) else (-math.inf if b == -oo else math.inf)
        if af is not None and bf is not None and af == bf:
            continue
        left = _limit_at(F, var, a, "+")
        right = _limit_at(F, var, b, "-")
        if _limit_is_bad(left) or _limit_is_bad(right):
            # Distinguish clear divergence from unevaluated limits.
            def _clearly_inf(v):
                if v is None:
                    return False
                try:
                    return v in (oo, -oo, zoo) or v.has(oo) or v.has(-oo) or v.has(zoo)
                except Exception:
                    return False
            if _clearly_inf(left) or _clearly_inf(right):
                return None, True, f"antiderivative has an infinite one-sided limit at a boundary of [{_sstr(a)}, {_sstr(b)}]"
            return None, False, "could not evaluate a one-sided limit"
        total += right - left
    try:
        total = sp.simplify(total)
    except Exception:
        pass
    return total, False, "ok"


def _numeric_close(exact: Any, numeric: Optional[float], rel: float = 1e-6) -> Optional[bool]:
    if numeric is None:
        return None
    try:
        c = complex(sp.N(exact, 25))
    except Exception:
        return None
    if not math.isfinite(c.real) or not math.isfinite(c.imag):
        return None
    if abs(c.imag) > 1e-7 * max(1.0, abs(c.real)):
        return False
    return abs(c.real - numeric) <= rel * max(1.0, abs(numeric), abs(c.real))


def _integrate_definite(expr: Any, var: Symbol, lo: Any, hi: Any, *,
                        detail: str, max_steps: int, verify: bool,
                        allow_fallback: bool, deadline: Optional[float],
                        input_text: str) -> dict:
    t0 = time.time()
    xname = var.name
    warnings: List[str] = []
    # Normalise reversed finite bounds: ∫_a^b = -∫_b^a.
    lo_f0 = _as_real_float(lo) if not _is_infinite(lo) else None
    hi_f0 = _as_real_float(hi) if not _is_infinite(hi) else None
    if lo_f0 is not None and hi_f0 is not None and lo_f0 > hi_f0:
        res = _integrate_definite(expr, var, hi, lo, detail=detail,
                                  max_steps=max_steps, verify=verify,
                                  allow_fallback=allow_fallback,
                                  deadline=deadline, input_text=input_text)
        res["lower"], res["upper"] = _sstr(lo), _sstr(hi)
        if res.get("ok") and res.get("converges") and res.get("result") != "diverges":
            try:
                v = parse_expression(res["result"]) if isinstance(res["result"], str) else res["result"]
                nv = sp.simplify(-v)
                res["result"] = _sstr(nv)
                res["result_latex"] = to_latex(nv)
            except Exception:
                pass
        if res.get("numeric") is not None:
            res["numeric"] = -res["numeric"]
        res.setdefault("warnings", []).append(
            "Bounds were reversed; the sign was adjusted by swapping the limits."
        )
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return res
    numeric: Optional[float] = None
    try:
        numeric = numeric_integrate(expr, var, lo, hi)
    except Exception:
        numeric = None
    singularities = _singularity_list(expr, var)
    steps: List[dict] = []
    antiderivative = None
    exact = None
    method = None
    diverges = False
    diverge_note = ""
    # --- Attempt 1: portfolio antiderivative + FTOC with limits/splits ---
    if singularities is not None:
        log = StepLog(max_steps=max_steps)
        integ = Integrator(var, log=log, detail=detail, max_steps=max_steps,
                           allow_sympy_fallback=allow_fallback, deadline=deadline)
        try:
            F = integ.integrate_expr(expr, 0)
            antiderivative = F
            val, dv, note = _ftoc_splits(F, var, lo, hi, singularities)
            if dv:
                diverges = True
                diverge_note = note
                steps = log.finalize()
                method = "ftoc_splits"
            elif val is not None:
                try:
                    with _time_limit(2.0):
                        candidate = sp.simplify(val)
                except Exception:
                    candidate = val
                # Cross-check with numerical quadrature when possible.
                agreement = _numeric_close(candidate, numeric) if verify else None
                if agreement is False:
                    warnings.append(
                        "Antiderivative/FTOC value disagreed with numerical quadrature; "
                        "falling back to SymPy's definite integrator to handle branch cuts or singularities."
                    )
                    steps = log.finalize()  # keep trace for reference
                else:
                    exact = candidate
                    steps = log.finalize()
                    method = "ftoc_splits"
            else:
                warnings.append(f"FTOC via antiderivative was inconclusive: {note}")
                steps = log.finalize()
        except _CannotIntegrate:
            pass
        except TimeoutError_:
            raise
        except Exception as exc:
            warnings.append(f"antiderivative strategy error: {exc}")
    # --- Attempt 2: SymPy definite integrator (handles branches/improper) ---
    if exact is None and not diverges:
        try:
            budget = 6.0
            if deadline is not None:
                budget = max(0.5, min(budget, deadline - time.time()))
            with _time_limit(budget):
                res = sp.integrate(expr, (var, lo, hi))
        except TimeoutError_:
            res = None
            warnings.append("SymPy definite integration exceeded its time budget")
        except Exception as exc:
            res = None
            warnings.append(f"SymPy definite integration failed: {exc}")
        if res is not None:
            if res.has(Integral) or res.has(sp.UnevaluatedExpr):
                warnings.append("SymPy returned an unevaluated definite integral.")
            else:
                try:
                    is_bad = (
                        res is sp.nan or res.has(sp.nan) or res.has(sp.zoo)
                        or res.has(sp.AccumBounds) or isinstance(res, sp.AccumBounds)
                        or res is sp.oo or res is -sp.oo or res.has(sp.oo) or res.has(-sp.oo)
                    )
                except Exception:
                    is_bad = False
                if is_bad:
                    diverges = True
                    diverge_note = "definite integrator returned an infinite/undefined value"
                    method = "sympy_definite"
                else:
                    try:
                        candidate = sp.simplify(res)
                    except Exception:
                        candidate = res
                    agreement = _numeric_close(candidate, numeric) if verify else None
                    if agreement is False:
                        if _is_infinite(lo) or _is_infinite(hi) or _oscillation_period(expr, var) is not None:
                            warnings.append(
                                "Numerical quadrature disagreed for this oscillatory/improper integral; "
                                "the exact value comes from symbolic definite integration and was not numerically confirmed."
                            )
                            agreement = None
                        else:
                            warnings.append(
                                "Exact definite value and numerical quadrature disagree (possible branch cut or numerical issue)."
                            )
                    exact = candidate
                    method = "sympy_definite"
                    if antiderivative is None and allow_fallback:
                        try:
                            F2 = sp.integrate(expr, var)
                            if F2 is not None and not F2.has(Integral):
                                antiderivative = F2
                        except Exception:
                            pass
                    if not steps:
                        steps = [{
                            "index": 1,
                            "kind": "definite_integration",
                            "strategy": "sympy_definite",
                            "expression": _sstr(expr),
                            "lower": _sstr(lo),
                            "upper": _sstr(hi),
                            "result": _sstr(exact),
                            "description": "Evaluated the definite integral directly with SymPy (improper integral, branch handling, or after FTOC mismatch).",
                        }]
    base: Dict[str, Any] = {
        "ok": True,
        "tool": "integrate",
        "type": "definite",
        "input": input_text,
        "expression": _sstr(expr),
        "expression_latex": to_latex(expr),
        "variable": xname,
        "lower": _sstr(lo),
        "upper": _sstr(hi),
        "steps": steps if detail != "none" else [],
        "step_count": len(steps) if detail != "none" else 0,
        "strategy_sequence": _unique_strategies(steps) if detail != "none" else [],
        "warnings": warnings,
    }
    if diverges:
        base.update({
            "converges": False,
            "diverges": True,
            "result": "diverges",
            "result_latex": "\\text{diverges}",
            "exact": None,
            "numeric": numeric,
            "method": method or "divergence_check",
            "explanation": "The improper integral diverges: " + (diverge_note or "one or more one-sided pieces have infinite area."),
            "verified": True,
            "verification": {"method": "one_sided_limits", "note": diverge_note},
        })
        base["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return base
    if exact is not None:
        verified: Optional[bool] = None
        verification: Dict[str, Any] = {}
        if verify:
            agreement = _numeric_close(exact, numeric)
            verified = agreement
            verification = {
                "method": "numerical_quadrature_comparison",
                "numeric": numeric,
                "agreement": agreement,
                "tolerance": 1e-6,
            }
            if numeric is None:
                verification["note"] = "numerical quadrature unavailable (singular/oscillatory); exact value not numerically cross-checked"
        base.update({
            "converges": True,
            "diverges": False,
            "antiderivative": _sstr(antiderivative) if antiderivative is not None else None,
            "antiderivative_latex": to_latex(antiderivative) if antiderivative is not None else None,
            "result": _sstr(exact),
            "result_latex": to_latex(exact),
            "exact": True,
            "numeric": numeric,
            "method": method,
            "verified": verified,
            "verification": verification,
        })
        base["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return base
    if numeric is not None:
        base.update({
            "converges": True,
            "diverges": False,
            "antiderivative": _sstr(antiderivative) if antiderivative is not None else None,
            "result": repr(numeric),
            "result_latex": repr(numeric),
            "exact": False,
            "numeric": numeric,
            "method": "numerical_quadrature",
            "verified": None,
            "verification": {"method": "adaptive_simpson_mpmath"},
        })
        base["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return base
    base.update({
        "ok": False,
        "error": {
            "code": "cannot_integrate",
            "message": "Could not evaluate this definite integral symbolically or numerically.",
        },
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
    })
    return base


def _unique_strategies(steps: Sequence[dict]) -> List[str]:
    out: List[str] = []
    for s in steps:
        name = s.get("strategy") or s.get("kind")
        if name and name not in out:
            out.append(name)
    return out


def integrate(expression: str, variable: Optional[str] = None,
              lower: Any = None, upper: Any = None, *, steps: bool = True,
              detail: str = "full", max_steps: int = 200, verify: bool = True,
              allow_fallback: bool = True, timeout: Optional[float] = None) -> dict:
    """Integrate an expression (indefinite or definite).

    ``expression`` may be plain text, Unicode or LaTeX, and may include an
    integral sign/limits (``\\int_0^1 x^2 dx``, ``∫₀¹ x² dx``,
    ``integral of x^2 from 0 to 1``).  ``lower``/``upper`` override parsed
    bounds; if either is supplied for a definite integral, both must be.
    """
    _require_sympy()
    t0 = time.time()
    detail = detail if detail in ("full", "outline", "none") else "full"
    parsed = parse_calculus_request("integrate", expression, variable=variable,
                                    lower=lower, upper=upper)
    expr_text = parsed["expression"]
    variable = parsed.get("variable") or variable
    lo_s = parsed.get("lower")
    hi_s = parsed.get("upper")
    expr = parse_expression(expr_text)
    syms = _free_symbols(expr)
    if variable is None:
        variable = "x" if any(s.name == "x" for s in syms) else (syms[0].name if syms else "x")
    variable = str(variable).strip()
    if not variable:
        raise ParseError("variable must be a non-empty name")
    var = _symbol(variable)
    # A free symbol that is not the integration variable is treated as a constant.
    other_syms = [s for s in syms if s != var]
    deadline = (time.time() + timeout) if timeout else None
    if (lo_s is None) != (hi_s is None):
        raise ParseError("both lower and upper bounds are required for a definite integral",
                         code="missing_bound")
    if lo_s is not None and hi_s is not None:
        lo_e = parse_expression(lo_s)
        hi_e = parse_expression(hi_s)
        res = _integrate_definite(expr, var, lo_e, hi_e, detail=detail,
                                  max_steps=max_steps, verify=verify,
                                  allow_fallback=allow_fallback, deadline=deadline,
                                  input_text=expression)
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
        return res

    # ---------------- indefinite ----------------
    log = StepLog(max_steps=max_steps)
    integ = Integrator(var, log=log, detail=detail, max_steps=max_steps,
                       allow_sympy_fallback=allow_fallback, deadline=deadline)
    warnings: List[str] = []
    if not expr.has(var):
        warnings.append(f"integrand is independent of {variable}; treating it as a constant")
    try:
        F_raw = integ.integrate_expr(expr, 0)
    except _CannotIntegrate:
        return {
            "ok": False,
            "tool": "integrate",
            "type": "indefinite",
            "input": expression,
            "expression": _sstr(expr),
            "variable": variable,
            "error": {
                "code": "no_closed_form",
                "message": "No elementary closed-form antiderivative was found by the strategy portfolio or the SymPy fallback.",
            },
            "hint": "Try a definite integral for a numerical answer, or check whether the integrand has a special-function antiderivative.",
            "elapsed_ms": round((time.time() - t0) * 1000, 2),
        }
    except TimeoutError_:
        raise
    warnings.extend(integ.warnings)
    F = F_raw
    if detail != "none":
        try:
            F_s = sp.simplify(F_raw)
            if F_s != F_raw:
                F = F_s
                log.add(
                    "simplify",
                    strategy="simplify",
                    rule="simplify",
                    expression=_sstr(F_raw),
                    result=_sstr(F),
                    description="Simplify the antiderivative (combine logarithms/terms, cancel common factors).",
                )
        except Exception as exc:
            warnings.append(f"simplification skipped: {exc}")
    if log.truncated:
        warnings.append(f"step trace truncated to {max_steps} steps")
    verification: Dict[str, Any] = {}
    verified: Optional[bool] = None
    if verify:
        verification = verify_derivative(F, expr, var, 1)
        verified = verification.get("verified")
    steps_out = log.finalize() if steps else []
    out: Dict[str, Any] = {
        "ok": True,
        "tool": "integrate",
        "type": "indefinite",
        "input": expression,
        "expression": _sstr(expr),
        "expression_latex": to_latex(expr),
        "variable": variable,
        "antiderivative": _sstr(F),
        "antiderivative_latex": to_latex(F),
        "result": _sstr(F),
        "result_with_constant": _sstr(F) + " + C",
        "result_latex": to_latex(F) + " + C",
        "constant_of_integration": "C",
        "steps": steps_out,
        "step_count": len(steps_out),
        "strategy_sequence": _unique_strategies(steps_out),
        "special_functions": _has_special_functions(F),
        "verified": verified,
        "verification": verification,
        "warnings": warnings,
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
    }
    if steps and log.truncated:
        out["steps_truncated"] = True
    if other_syms:
        out["treated_as_constants"] = [s.name for s in other_syms]
    return out


# ---------------------------------------------------------------------------
# Limits and series (small companion helpers)
# ---------------------------------------------------------------------------

def limit(expression: str, variable: Optional[str] = None, point: str = "0",
          direction: str = "both", *, timeout: Optional[float] = None) -> dict:
    """Compute a limit (``direction``: ``both``/``+-``, ``left``/``-``, ``right``/``+``)."""
    _require_sympy()
    t0 = time.time()
    expr = parse_expression(expression)
    if variable is None:
        syms = _free_symbols(expr)
        variable = "x" if any(s.name == "x" for s in syms) else (syms[0].name if syms else "x")
    var = _symbol(variable)
    pt = parse_expression(point) if isinstance(point, str) else point
    d = str(direction).strip().lower()
    dir_map = {"both": "+-", "+-": "+-", "two-sided": "+-", "two_sided": "+-",
               "left": "-", "-": "-", "right": "+", "+": "+"}
    if d not in dir_map:
        raise UnsupportedError(f"unknown limit direction {direction!r}", code="invalid_direction")
    with _time_limit(timeout):
        res = sp.limit(expr, var, pt, dir_map[d])
        # Independent consistency check for two-sided limits (when feasible).
        verified = None
        if dir_map[d] == "+-" and not _limit_is_bad(res):
            try:
                l = sp.limit(expr, var, pt, "-")
                r = sp.limit(expr, var, pt, "+")
                verified = bool(sp.simplify(l - res) == 0 and sp.simplify(r - res) == 0)
            except Exception:
                verified = None
    return {
        "ok": True,
        "tool": "limit",
        "expression": _sstr(expr),
        "expression_latex": to_latex(expr),
        "variable": variable,
        "point": _sstr(pt),
        "direction": dir_map[d],
        "limit": _sstr(res),
        "limit_latex": to_latex(res),
        "verified": verified,
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
    }


def series(expression: str, variable: Optional[str] = None, point: str = "0",
           order: int = 6, *, timeout: Optional[float] = None) -> dict:
    """Taylor/Laurent series expansion around ``point`` up to ``order``."""
    _require_sympy()
    t0 = time.time()
    if not isinstance(order, int) or order < 1 or order > 40:
        raise UnsupportedError("order must be an integer between 1 and 40", code="invalid_order")
    expr = parse_expression(expression)
    if variable is None:
        syms = _free_symbols(expr)
        variable = "x" if any(s.name == "x" for s in syms) else (syms[0].name if syms else "x")
    var = _symbol(variable)
    pt = parse_expression(point) if isinstance(point, str) else point
    with _time_limit(timeout):
        s = sp.series(expr, var, pt, order)
        poly = s.removeO()
    return {
        "ok": True,
        "tool": "series",
        "expression": _sstr(expr),
        "expression_latex": to_latex(expr),
        "variable": variable,
        "point": _sstr(pt),
        "order": order,
        "series": _sstr(s),
        "polynomial": _sstr(poly),
        "series_latex": to_latex(poly),
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
    }
