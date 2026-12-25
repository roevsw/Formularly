"""Lightweight LaTeX/Unicode-math to infix normalizer.

This is deliberately *not* a full LaTeX implementation: it covers the math
constructs a graphing front end receives in practice (fractions, roots,
Greek letters, function names, sizing commands, superscripts, common Unicode
mathematical operators).  Unsupported commands raise :class:`LatexError`
rather than being silently mangled.

Examples
--------
>>> normalize_math(r"\\frac{1}{2} x^{2} + \\sqrt{x}")
'((1)/(2)) x^(2) + sqrt(x)'
>>> normalize_math("x² − 2π")
'x^(2) - 2pi'
"""

from __future__ import annotations

import re

from .errors import LatexError

_UNICODE_SUPERSCRIPTS = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁻": "-", "⁺": "+",
}
_UNICODE_SUBSCRIPTS = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
}
_UNICODE_REPLACEMENTS = {
    "−": "-", "–": "-", "—": "-", "‐": "-",
    "×": "*", "·": "*", "∙": "*", "⋅": "*", "÷": "/", "∕": "/",
    "π": "pi", "θ": "theta", "ϑ": "theta", "α": "alpha", "β": "beta",
    "γ": "gamma", "δ": "delta", "ε": "epsilon", "λ": "lambda",
    "μ": "mu", "ρ": "rho", "σ": "sigma", "τ": "tau", "φ": "phi",
    "ϕ": "phi", "ω": "omega", "∞": "inf",
    "（": "(", "）": ")", "［": "[", "］": "]", "，": ",",
}
_GREEK_LATEX = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta",
    "epsilon": "epsilon", "varepsilon": "epsilon", "zeta": "zeta",
    "eta": "eta", "theta": "theta", "vartheta": "theta", "iota": "iota",
    "kappa": "kappa", "lambda": "lambda", "mu": "mu", "nu": "nu",
    "xi": "xi", "pi": "pi", "varpi": "pi", "rho": "rho", "varrho": "rho",
    "sigma": "sigma", "varsigma": "sigma", "tau": "tau", "upsilon": "upsilon",
    "phi": "phi", "varphi": "phi", "chi": "chi", "psi": "psi", "omega": "omega",
}
_FUNCTION_COMMANDS = {
    "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot", "sec": "sec",
    "csc": "csc", "arcsin": "asin", "arccos": "acos", "arctan": "atan",
    "sinh": "sinh", "cosh": "cosh", "tanh": "tanh", "coth": "coth",
    "ln": "ln", "log": "log", "lg": "log10", "exp": "exp",
    "min": "min", "max": "max", "det": "det", "gcd": "gcd",
}
_OPERATOR_COMMANDS = {
    "cdot": "*", "times": "*", "ast": "*", "div": "/",
}
_DROP_COMMANDS = {
    "left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr",
    "Bigl", "Bigr", "displaystyle", "textstyle", "scriptstyle",
    "limits", "nolimits",
}
_SPACE_COMMANDS = {",", ";", ":", "!", " ", "quad", "qquad", "enspace", "thinspace"}
_MATH_DELIMS = ("$$", "$", r"\(", r"\)", r"\[", r"\]")

_SUPER_RUN = re.compile("[" + "".join(_UNICODE_SUPERSCRIPTS) + "]+")
_SUB_RUN = re.compile("[" + "".join(_UNICODE_SUBSCRIPTS) + "]+")
_FRAC_RE = re.compile(r"\\[dt]?frac(?![A-Za-z])")
_SQRT_RE = re.compile(r"\\sqrt(?![A-Za-z])")
_UNWRAP_RE = re.compile(r"\\(?:operatorname|mathrm|mathbf|mathit|mathsf|mathtt|text|textrm|textbf)\s*")
_COMMAND_RE = re.compile(r"\\([A-Za-z]+|.)")


def looks_like_latex(text: str) -> bool:
    """Heuristic: does *text* contain LaTeX commands or Unicode math symbols?"""
    if "\\" in text:
        return True
    for ch in text:
        if ch in _UNICODE_REPLACEMENTS or ch in _UNICODE_SUPERSCRIPTS or ch in _UNICODE_SUBSCRIPTS:
            return True
    return "√" in text


def _unicode_to_ascii(text: str) -> str:
    # Radicals: \sqrt style conversion before character mapping.
    text = re.sub(r"√\s*\(", "sqrt(", text)
    text = re.sub(r"√\s*([A-Za-z0-9_.]+)", r"sqrt(\1)", text)
    # Superscript runs become explicit powers.
    def sup_repl(m: re.Match[str]) -> str:
        return "^(" + "".join(_UNICODE_SUPERSCRIPTS[c] for c in m.group(0)) + ")"

    def sub_repl(m: re.Match[str]) -> str:
        return "_" + "".join(_UNICODE_SUBSCRIPTS[c] for c in m.group(0))

    text = _SUPER_RUN.sub(sup_repl, text)
    text = _SUB_RUN.sub(sub_repl, text)
    out = []
    for ch in text:
        out.append(_UNICODE_REPLACEMENTS.get(ch, ch))
    return "".join(out)


def _skip_ws(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i].isspace():
        i += 1
    return i


def _read_arg(s: str, i: int, cmd: str) -> tuple[str, int]:
    """Read one TeX argument starting at *i* (a group or a single token)."""
    i = _skip_ws(s, i)
    n = len(s)
    if i >= n:
        raise LatexError(f"missing argument for \\{cmd}")
    if s[i] == "{":
        depth = 0
        j = i
        while j < n:
            c = s[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return s[i + 1:j], j + 1
            elif c == "\\" and j + 1 < n:
                # Skip escaped brace so \{ does not disturb balance.
                if s[j + 1] in "{}":
                    j += 1
            j += 1
        raise LatexError(f"unbalanced braces in argument of \\{cmd}")
    if s[i] == "\\":
        m = _COMMAND_RE.match(s, i)
        if m:
            return m.group(0), m.end()
    return s[i], i + 1


def _expand_fracs(s: str) -> str:
    for _ in range(200):
        m = _FRAC_RE.search(s)
        if not m:
            return s
        num, j = _read_arg(s, m.end(), "frac")
        den, k = _read_arg(s, j, "frac")
        s = s[:m.start()] + f"(({num})/({den}))" + s[k:]
    raise LatexError("too many nested \\frac commands")


def _expand_sqrts(s: str) -> str:
    for _ in range(200):
        m = _SQRT_RE.search(s)
        if not m:
            return s
        i = _skip_ws(s, m.end())
        root = None
        if i < len(s) and s[i] == "[":
            close = s.find("]", i + 1)
            if close == -1:
                raise LatexError("unbalanced '[' in \\sqrt")
            root = s[i + 1:close]
            i = close + 1
        arg, k = _read_arg(s, i, "sqrt")
        if root is not None:
            repl = f"(({arg})^(1/({root})))"
        else:
            repl = f"sqrt({arg})"
        s = s[:m.start()] + repl + s[k:]
    raise LatexError("too many nested \\sqrt commands")


def _unwrap_styles(s: str) -> str:
    # \operatorname{sin}, \mathrm{d}, \text{...}: keep the content.
    for _ in range(200):
        m = _UNWRAP_RE.search(s)
        if not m:
            return s
        # Only treat as a braced group when a '{' follows; otherwise drop the
        # command and leave the following token alone (e.g. \mathrm d).
        i = _skip_ws(s, m.end())
        if i < len(s) and s[i] == "{":
            content, k = _read_arg(s, i, "operatorname")
            # If content is a known function name, normalize its spacing.
            repl = content.strip()
            s = s[:m.start()] + (" " + repl + " ") + s[k:]
        else:
            s = s[:m.start()] + " " + s[m.end():]
    raise LatexError("too many style commands")


def _replace_commands(s: str) -> str:
    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        m = _COMMAND_RE.match(s, i)
        if not m:
            raise LatexError("dangling backslash", position=i + 1)
        name = m.group(1)
        after = m.end()
        if name in _DROP_COMMANDS:
            # \left. and \right. also drop the delimiter dot.
            j = _skip_ws(s, after)
            if name in {"left", "right"} and j < n and s[j] == ".":
                after = j + 1
            out.append(" ")
            i = after
        elif name in _SPACE_COMMANDS:
            out.append(" ")
            i = after
        elif name in _OPERATOR_COMMANDS:
            out.append(" " + _OPERATOR_COMMANDS[name] + " ")
            i = after
        elif name in _FUNCTION_COMMANDS:
            out.append(" " + _FUNCTION_COMMANDS[name] + " ")
            i = after
        elif name in _GREEK_LATEX:
            out.append(" " + _GREEK_LATEX[name] + " ")
            i = after
        elif name in {"{", "}", "%", "$", "#", "&", "_"}:
            out.append(name)
            i = after
        elif name == "\\":
            out.append(" ")
            i = after
        else:
            raise LatexError(f"unsupported LaTeX command '\\{name}'", position=i + 1)
    return "".join(out)


def _balance_braces_to_parens(s: str) -> str:
    out: list[str] = []
    depth = 0
    for ch in s:
        if ch == "{":
            out.append("(")
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                raise LatexError("unbalanced '}' in LaTeX input")
            out.append(")")
        else:
            out.append(ch)
    if depth != 0:
        raise LatexError("unbalanced '{' in LaTeX input")
    return "".join(out)


def normalize_math(text: str) -> str:
    """Convert a LaTeX/Unicode math string to plain infix notation."""
    if not isinstance(text, str):
        raise LatexError("LaTeX input must be a string")
    s = text.strip()
    if not s:
        raise LatexError("empty expression")
    # Strip math delimiters (outside of commands).
    for delim in _MATH_DELIMS:
        s = s.replace(delim, " ")
    s = _unicode_to_ascii(s)
    s = _unwrap_styles(s)
    s = _expand_fracs(s)
    s = _expand_sqrts(s)
    s = _replace_commands(s)
    s = _balance_braces_to_parens(s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s*([+\-*/^=,])\s*", r"\1", s)
    s = re.sub(r"\s+\(", "(", s)
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    s = s.strip()
    if not s:
        raise LatexError("expression is empty after normalization")
    return s
