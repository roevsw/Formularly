"""Deterministic spoken and linear descriptions for Formularly equations.

The spoken form is written for screen readers (``wp:docPr/@descr``,
SVG ``<desc>``, ``aria-label``); the linear form is a compact Unicode
expression used for picture titles and tooltips.  Both are pure functions of
the equation AST and are available for LaTeX source as well.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import ast as A

GREEK_WORDS = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta", "epsilon": "epsilon",
    "varepsilon": "epsilon", "zeta": "zeta", "eta": "eta", "theta": "theta", "vartheta": "theta",
    "iota": "iota", "kappa": "kappa", "lambda": "lambda", "mu": "mu", "nu": "nu", "xi": "xi",
    "omicron": "omicron", "pi": "pi", "varpi": "pi", "rho": "rho", "varrho": "rho",
    "sigma": "sigma", "varsigma": "sigma", "tau": "tau", "upsilon": "upsilon", "phi": "phi",
    "varphi": "phi", "chi": "chi", "psi": "psi", "omega": "omega",
    "Gamma": "gamma", "Delta": "delta", "Theta": "theta", "Lambda": "lambda", "Xi": "xi",
    "Pi": "pi", "Sigma": "sigma", "Upsilon": "upsilon", "Phi": "phi", "Psi": "psi", "Omega": "omega",
}

UNICODE_GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu",
    "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma", "τ": "tau", "υ": "upsilon",
    "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "gamma", "Δ": "delta", "Θ": "theta", "Λ": "lambda", "Ξ": "xi", "Π": "pi",
    "Σ": "sigma", "Υ": "upsilon", "Φ": "phi", "Ψ": "psi", "Ω": "omega",
}

FUNCTION_WORDS = {
    "sin": "sine", "cos": "cosine", "tan": "tangent", "cot": "cotangent", "sec": "secant",
    "csc": "cosecant", "arcsin": "arcsine", "arccos": "arccosine", "arctan": "arctangent",
    "arccot": "arccotangent", "arcsec": "arcsecant", "arccsc": "arccosecant", "asin": "arcsine",
    "acos": "arccosine", "atan": "arctangent", "sinh": "hyperbolic sine",
    "cosh": "hyperbolic cosine", "tanh": "hyperbolic tangent", "coth": "hyperbolic cotangent",
    "sech": "hyperbolic secant", "csch": "hyperbolic cosecant", "ln": "natural log",
    "log": "log", "lg": "log", "exp": "exponential", "sqrt": "square root",
    "abs": "absolute value", "mod": "modulo", "gcd": "greatest common divisor",
    "lcm": "least common multiple", "lim": "limit", "max": "maximum", "min": "minimum",
    "det": "determinant", "sgn": "sign", "sign": "sign", "ncr": "n choose r",
    "npr": "n permute r", "arg": "argument", "deg": "degrees", "rank": "rank", "tr": "trace",
}

LATEX_SYMBOLS = {
    "times": "times", "cdot": "times", "cdotp": "times", "ast": "times", "div": "divided by",
    "pm": "plus or minus", "mp": "minus or plus", "le": "less than or equal to",
    "leq": "less than or equal to", "ge": "greater than or equal to",
    "geq": "greater than or equal to", "ne": "not equal to", "neq": "not equal to",
    "approx": "approximately equal to", "equiv": "equivalent to", "sim": "similar to",
    "simeq": "approximately equal to", "propto": "proportional to", "ll": "much less than",
    "gg": "much greater than", "infty": "infinity", "partial": "partial", "nabla": "nabla",
    "forall": "for all", "exists": "there exists", "in": "is an element of",
    "notin": "is not an element of", "ni": "contains", "subset": "is a subset of",
    "subseteq": "is a subset of or equal to", "supset": "is a superset of",
    "supseteq": "is a superset of or equal to", "cup": "union", "cap": "intersection",
    "setminus": "minus", "emptyset": "empty set", "varnothing": "empty set", "land": "and",
    "wedge": "and", "lor": "or", "vee": "or", "neg": "not", "lnot": "not",
    "oplus": "exclusive or", "perp": "perpendicular", "parallel": "parallel", "angle": "angle",
    "triangle": "triangle", "square": "square", "circ": "degrees", "degree": "degrees",
    "prime": "prime", "ell": "ell", "hbar": "h bar", "planck": "h bar", "to": "right arrow",
    "rightarrow": "right arrow", "longrightarrow": "right arrow", "gets": "right arrow",
    "leftarrow": "left arrow", "longleftarrow": "left arrow", "leftrightarrow": "left right arrow",
    "longleftrightarrow": "left right arrow", "Rightarrow": "implies",
    "Longrightarrow": "implies", "Leftarrow": "is implied by", "Leftrightarrow": "if and only if",
    "leftrightarrows": "in equilibrium with", "rightleftharpoons": "in equilibrium with",
    "leftrightharpoons": "in equilibrium with", "mapsto": "maps to", "uparrow": "up arrow",
    "downarrow": "down arrow", "sum": "sum", "prod": "product", "coprod": "coproduct",
    "int": "integral", "iint": "double integral", "iiint": "triple integral",
    "oint": "contour integral", "bigcup": "union", "bigcap": "intersection",
    "ldots": "dot dot dot", "cdots": "dot dot dot", "dots": "dot dot dot",
    "vdots": "vertical dots", "ddots": "diagonal dots", "quad": "", "qquad": "",
    "enspace": "", "thinspace": "", "space": "", "hspace": "", "vspace": "",
    "left": "", "right": "", "big": "", "Big": "", "bigg": "", "Bigg": "", "bigl": "",
    "bigr": "", "Bigl": "", "Bigr": "", "displaystyle": "", "textstyle": "",
    "scriptstyle": "", "limits": "", "nolimits": "",
    "sin": "sine", "cos": "cosine", "tan": "tangent", "cot": "cotangent", "sec": "secant",
    "csc": "cosecant", "arcsin": "arcsine", "arccos": "arccosine", "arctan": "arctangent",
    "sinh": "hyperbolic sine", "cosh": "hyperbolic cosine", "tanh": "hyperbolic tangent",
    "ln": "natural log", "log": "log", "exp": "exponential", "lim": "limit", "max": "maximum",
    "min": "minimum", "det": "determinant", "gcd": "greatest common divisor",
    "lcm": "least common multiple",
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta", "epsilon": "epsilon",
    "varepsilon": "epsilon", "zeta": "zeta", "eta": "eta", "theta": "theta", "vartheta": "theta",
    "iota": "iota", "kappa": "kappa", "lambda": "lambda", "mu": "mu", "nu": "nu", "xi": "xi",
    "pi": "pi", "varpi": "pi", "rho": "rho", "varrho": "rho", "sigma": "sigma",
    "varsigma": "sigma", "tau": "tau", "upsilon": "upsilon", "phi": "phi", "varphi": "phi",
    "chi": "chi", "psi": "psi", "omega": "omega", "Gamma": "gamma", "Delta": "delta",
    "Theta": "theta", "Lambda": "lambda", "Xi": "xi", "Pi": "pi", "Sigma": "sigma",
    "Upsilon": "upsilon", "Phi": "phi", "Psi": "psi", "Omega": "omega",
}

NARY_WORDS = {
    "∫": "integral", "∬": "double integral", "∭": "triple integral", "∮": "contour integral",
    "∯": "surface integral", "∰": "volume integral", "∑": "sum", "∏": "product",
    "∐": "coproduct", "⋃": "union", "⋂": "intersection", "⋁": "disjunction",
    "⋀": "conjunction", "lim": "limit", "max": "maximum", "min": "minimum",
}

NARY_COMMANDS = frozenset(("int", "iint", "iiint", "oint", "sum", "prod", "coprod",
                           "bigcup", "bigcap", "lim", "limsup", "liminf"))

ARROW_WORDS = {
    "rightarrow": "right arrow", "longrightarrow": "right arrow", "to": "right arrow",
    "gets": "right arrow", "leftarrow": "left arrow", "longleftarrow": "left arrow",
    "leftrightarrow": "left right arrow", "longleftrightarrow": "left right arrow",
    "Leftrightarrow": "double left right arrow", "Rightarrow": "double right arrow",
    "Leftarrow": "double left arrow", "equilibrium": "equilibrium arrow",
    "rightleftharpoons": "equilibrium arrow", "mapsto": "maps to", "longequal": "equals",
    "rightharpoonup": "right arrow",
}

DELIM_WORDS = {
    "(": "open parenthesis", ")": "close parenthesis", "[": "open bracket", "]": "close bracket",
    "{": "open brace", "}": "close brace", "|": "vertical bar", "‖": "double vertical bar",
    "⟨": "open angle bracket", "⟩": "close angle bracket", "⌊": "floor", "⌋": "floor",
    "⌈": "ceiling", "⌉": "ceiling", "<": "less than", ">": "greater than",
}

SUPERSCRIPT_DIGITS = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6",
                     "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(",
                     "⁾": ")", "ⁿ": "n"}
SUBSCRIPT_DIGITS = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6",
                   "₇": "7", "₈": "8", "₉": "9", "₊": "+", "₋": "-", "₌": "=", "₍": "(",
                   "₎": ")", "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x", "ₙ": "n"}

CHAR_WORDS = {
    "+": "plus", "-": "minus", "−": "minus", "–": "minus", "—": "minus", "*": "times",
    "×": "times", "·": "times", "⋅": "times", "∙": "times", "÷": "divided by",
    "∕": "divided by", "=": "equals", "<": "less than", ">": "greater than",
    "≤": "less than or equal to", "≥": "greater than or equal to", "≠": "not equal to",
    "≈": "approximately equal to", "≡": "equivalent to", "∼": "similar to",
    "≃": "approximately equal to", "≅": "congruent to", "∝": "proportional to",
    "±": "plus or minus", "∓": "minus or plus", "∞": "infinity", "!": "factorial",
    "%": "percent", ",": "comma", ";": "semicolon", ":": "colon", ".": "point",
    "'": "prime", "°": "degrees", "′": "prime", "″": "double prime", "~": "",
    "(": "open parenthesis", ")": "close parenthesis", "[": "open bracket", "]": "close bracket",
    "{": "open brace", "}": "close brace", "|": "vertical bar", "‖": "double vertical bar",
    "⟨": "open angle bracket", "⟩": "close angle bracket", "⌊": "floor", "⌋": "floor",
    "⌈": "ceiling", "⌉": "ceiling", "√": "square root", "∑": "sum", "∏": "product",
    "∫": "integral", "∂": "partial", "∇": "nabla", "∈": "is an element of",
    "∉": "is not an element of", "⊂": "is a subset of", "⊆": "is a subset of or equal to",
    "∪": "union", "∩": "intersection", "→": "right arrow", "←": "left arrow",
    "↔": "left right arrow", "⇒": "implies", "⇔": "if and only if", "↦": "maps to",
    "∧": "and", "∨": "or", "¬": "not", "⊕": "exclusive or", "⊥": "perpendicular",
    "∥": "parallel", "∅": "empty set", "²": "squared", "³": "cubed",
    "¹": "to the power of 1", "⁰": "to the power of 0", "⁴": "to the power of 4",
    "⁵": "to the power of 5", "⁶": "to the power of 6", "⁷": "to the power of 7",
    "⁸": "to the power of 8", "⁹": "to the power of 9", "⁺": "plus", "⁻": "minus",
    "⁼": "equals", "⁽": "open parenthesis", "⁾": "close parenthesis",
    "₀": "subscript 0", "₁": "subscript 1", "₂": "subscript 2", "₃": "subscript 3",
    "₄": "subscript 4", "₅": "subscript 5", "₆": "subscript 6", "₇": "subscript 7",
    "₈": "subscript 8", "₉": "subscript 9", "₊": "plus", "₋": "minus", "₌": "equals",
    "₍": "open parenthesis", "₎": "close parenthesis", "ₐ": "subscript a",
    "ₑ": "subscript e", "ₒ": "subscript o", "ₓ": "subscript x", "ₙ": "subscript n",
}
CHAR_WORDS.update(UNICODE_GREEK)

CHEM_CHAR_MAP = {
    "→": " yields ", "⟶": " yields ", "⇒": " yields ", "⇌": " in equilibrium with ",
    "⇄": " in equilibrium with ", "↔": " in equilibrium with ", "↑": " gas evolved ",
    "↓": " precipitate ", "·": " dot ", "⋅": " dot ", "∙": " dot ", "+": " plus ",
    "−": " minus ", "-": " minus ", "=": " equals ",
}


def collapse(text: Any) -> str:
    return " ".join(str("" if text is None else text).split())


def _join(parts: Iterable[Any]) -> str:
    return collapse(" ".join(str(p) for p in parts if p is not None and str(p).strip() != ""))


def char_speech(ch: Any) -> str:
    if ch is None:
        return ""
    s = str(ch)
    if not s or s in (" ", "\u00a0"):
        return ""
    if s in CHAR_WORDS:
        return CHAR_WORDS[s]
    if re.search(r"[A-Za-z0-9]", s):
        return s
    return s


def speak_function_name(name: Any) -> str:
    raw = str("" if name is None else name).strip()
    if not raw:
        return ""
    key = raw.lower().replace("\\", "")
    return FUNCTION_WORDS.get(key, raw)


def power_phrase(base: str, exponent: str) -> str:
    exp = collapse(exponent)
    if not exp:
        return base
    if exp == "2":
        return f"{base} squared"
    if exp == "3":
        return f"{base} cubed"
    if exp in ("degrees", "degree"):
        return f"{base} degrees"
    return f"{base} to the power of {exp}"


def apply_scripts(base: str, scripts: Sequence[Dict[str, str]]) -> str:
    sup = next((s["text"] for s in scripts if s["type"] == "sup"), None)
    sub = next((s["text"] for s in scripts if s["type"] == "sub"), None)
    if sup and sub:
        return power_phrase(f"{base} subscript {sub}", sup)
    if sup:
        return power_phrase(base, sup)
    if sub:
        return f"{base} subscript {sub}"
    return base


# ---------------------------------------------------------------------------
# Chemistry speech
# ---------------------------------------------------------------------------

def _unwrap_chem_wrappers(text: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(text):
        match = re.match(r"\\(?:ce|pu)\{", text[i:])
        if match:
            depth = 1
            j = i + match.end()
            start = j
            while j < len(text) and depth > 0:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            if depth == 0:
                out.append(" " + _unwrap_chem_wrappers(text[start:j - 1]) + " ")
                i = j
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def chem_speech(source: Any) -> str:
    text = str("" if source is None else source).strip()
    if not text:
        return ""
    text = _unwrap_chem_wrappers(text)
    text = re.sub(r"\\(?:rightarrow|longrightarrow|to)\b", " → ", text)
    text = re.sub(r"\\(?:leftrightarrow|longleftrightarrow|rightleftharpoons|leftrightharpoons)\b", " ⇌ ", text)
    text = re.sub(r"\\(?:leftarrow|longleftarrow)\b", " ← ", text)
    text = re.sub(r"\\pm\b", " ± ", text)
    text = re.sub(r"\\(?:,|;|!|quad|qquad|\s)", " ", text)

    arrow_re = re.compile(r"(<=>|<->|<-+>|->+|=>|=)(?:\s*\[([^\]]*)\])?(?:\s*\[([^\]]*)\])?")

    def arrow_repl(match: "re.Match[str]") -> str:
        arrow, above, below = match.group(1), match.group(2), match.group(3)
        if arrow == "=" and (above or below):
            return match.group(0)
        if arrow in ("<=>", "<->"):
            word = "in equilibrium with"
        elif arrow.startswith("<"):
            word = "left arrow"
        elif arrow == "=":
            word = "equals"
        else:
            word = "yields"
        conditions = [str(s).strip() for s in (above, below) if s and str(s).strip()]
        if conditions:
            return f" {word} with {' and '.join(conditions)} "
        return f" {word} "

    text = arrow_re.sub(arrow_repl, text)
    text = text.replace("->", " → ")

    def charge_speech(body: str) -> str:
        raw = str(body or "").strip()
        match = re.match(r"^([0-9]*)([+-])$", raw)
        if match:
            sign = "positive" if match.group(2) == "+" else "negative"
            return f" {match.group(1)} {sign} " if match.group(1) else f" {sign} "
        cleaned = re.sub(r"\+", " positive ", raw)
        cleaned = re.sub(r"[-−]", " negative ", cleaned)
        return f" {cleaned} "

    text = re.sub(r"\^\{([^}]*)\}", lambda m: charge_speech(m.group(1)), text)
    text = re.sub(r"\^([0-9]*[+-]|[0-9]+|[A-Za-z])", lambda m: charge_speech(m.group(1)), text)
    text = re.sub(r"_\{([^}]*)\}", lambda m: f" {m.group(1)} ", text)
    text = re.sub(r"_([0-9]+|[A-Za-z])", lambda m: f" {m.group(1)} ", text)
    text = re.sub(r"\{([^{}]*)\}", r" \1 ", text)
    for ch, value in SUPERSCRIPT_DIGITS.items():
        replacement = " positive " if ch == "⁺" else " negative " if ch == "⁻" else f" {value} "
        text = text.replace(ch, replacement)
    for ch, value in SUBSCRIPT_DIGITS.items():
        text = text.replace(ch, f" {value} ")
    for ch, value in CHEM_CHAR_MAP.items():
        text = text.replace(ch, value)
    text = re.sub(r"\((s|l|g|aq)\)", lambda m: {
        "s": " solid", "l": " liquid", "g": " gas", "aq": " aqueous"
    }.get(m.group(1).lower(), m.group(0)), text, flags=re.IGNORECASE)
    text = re.sub(r"\[([^\]]+)\]", r" \1 ", text)
    text = collapse(text)
    text = re.sub(r"([A-Za-z])(?=[0-9])", r"\1 ", text)
    text = re.sub(r"([0-9])(?=[A-Za-z])", r"\1 ", text)
    text = re.sub(r"([A-Z][a-z]?)(?=[A-Z])", r"\1 ", text)
    return collapse(text)


# ---------------------------------------------------------------------------
# AST speech
# ---------------------------------------------------------------------------

def _chem_string(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, list):
        return "".join(_chem_string(n) for n in node)
    if isinstance(node, str):
        return node
    if isinstance(node, (int, float)):
        return str(node)
    if not isinstance(node, dict):
        return ""
    ntype = node.get("type")
    if ntype == "char":
        return str(node.get("value") or "")
    if ntype == "text":
        return str(node.get("text") or "")
    if ntype == "space":
        return " "
    if ntype in ("math", "row"):
        return _chem_string(node.get("children") or [])
    if ntype == "template":
        slots = node.get("slots") or []
        if node.get("template") == "scripts":
            tensor = (node.get("props") or {}).get("tensor") or (
                (node.get("props") or {}).get("pre") and len(slots) >= 5)
            if tensor:
                return "".join(_chem_string(slots[i] if i < len(slots) else []) for i in range(5))
            return "".join(_chem_string(slots[i] if i < len(slots) else []) for i in range(3))
        if node.get("template") == "frac":
            return f"{_chem_string(slots[0] if slots else [])}/{_chem_string(slots[1] if len(slots) > 1 else [])}"
        return " ".join(_chem_string(s) for s in slots)
    return node_speech(node)


def sequence_speech(nodes: Any) -> str:
    if not nodes:
        return ""
    parts: List[str] = []
    items = nodes if isinstance(nodes, list) else [nodes]
    i = 0

    def is_letter_char(n: Any) -> bool:
        return isinstance(n, dict) and n.get("type") == "char" and bool(re.match(r"^[A-Za-z]$", str(n.get("value") or "")))

    def is_digit_char(n: Any) -> bool:
        return isinstance(n, dict) and n.get("type") == "char" and bool(re.match(r"^[0-9.]$", str(n.get("value") or "")))

    def parenthesised(start: int) -> Tuple[str, Optional[int]]:
        """Read a balanced ( ... ) group starting at ``start``; return inner text and end index."""
        depth = 0
        m = start
        while m < len(items):
            item = items[m]
            if isinstance(item, dict) and item.get("type") == "char" and item.get("value") == "(":
                depth += 1
            elif isinstance(item, dict) and item.get("type") == "char" and item.get("value") == ")":
                depth -= 1
                if depth == 0:
                    return sequence_speech(items[start + 1:m]), m
            m += 1
        return "", None

    while i < len(items):
        node = items[i]
        if not node:
            i += 1
            continue
        if isinstance(node, dict) and node.get("type") == "text" and node.get("role") == "function":
            fn_name = speak_function_name(node.get("text"))
            k = i + 1
            while k < len(items) and isinstance(items[k], dict) and items[k].get("type") == "space":
                k += 1
            consumed = False
            if k < len(items) and isinstance(items[k], dict) and items[k].get("type") == "char" \
                    and items[k].get("value") == "(":
                inner, end = parenthesised(k)
                if end is not None:
                    parts.append(f"{fn_name} of {inner}" if inner else fn_name)
                    i = end + 1
                    consumed = True
            if not consumed:
                parts.append(fn_name)
                i += 1
            continue
        if is_letter_char(node):
            word = ""
            j = i
            while j < len(items) and is_letter_char(items[j]):
                word += str(items[j].get("value"))
                j += 1
            if len(word) > 1:
                lower = word.lower()
                if lower in FUNCTION_WORDS:
                    spoken = FUNCTION_WORDS[lower]
                    k = j
                    while k < len(items) and isinstance(items[k], dict) and items[k].get("type") == "space":
                        k += 1
                    if k < len(items) and isinstance(items[k], dict) and items[k].get("type") == "char" \
                            and items[k].get("value") == "(":
                        inner, end = parenthesised(k)
                        if end is not None:
                            spoken = f"{spoken} of {inner}" if inner else spoken
                            j = end + 1
                elif lower == "pi":
                    spoken = "pi"
                else:
                    spoken = " ".join(word)
                parts.append(spoken)
                i = j
                continue
        if is_digit_char(node):
            num = str(node.get("value"))
            j = i + 1
            while j < len(items):
                nxt = items[j]
                if isinstance(nxt, dict) and nxt.get("type") == "char" and re.match(r"^[0-9]$", str(nxt.get("value") or "")):
                    num += str(nxt.get("value"))
                    j += 1
                    continue
                if isinstance(nxt, dict) and nxt.get("type") == "char" and nxt.get("value") == "." \
                        and j + 1 < len(items) and is_digit_char(items[j + 1]):
                    num += "." + str(items[j + 1].get("value"))
                    j += 2
                    continue
                break
            parts.append(num)
            i = j
            continue
        parts.append(node_speech(node))
        i += 1
    return _join(parts)


def template_speech(node: Dict[str, Any]) -> str:
    name = node.get("template") or "frac"
    slots = node.get("slots") or []
    props = node.get("props") or {}

    def slot(i: int) -> str:
        return sequence_speech(slots[i] if i < len(slots) else [])

    if name == "frac":
        num, den = slot(0), slot(1)
        if props.get("variant") in ("slash", "beveled", "bevelled"):
            return _join([num, "divided by", den])
        return _join([num, "over", den])
    if name == "mixed":
        return _join([slot(0), "and", slot(1), "over", slot(2)])
    if name == "binom":
        return _join([slot(0), "choose", slot(1)])
    if name == "root":
        radicand = slot(0)
        index = slot(1) if len(slots) > 1 else ""
        if not index:
            return _join(["square root of", radicand])
        if index == "3":
            return _join(["cube root of", radicand])
        if index == "2":
            return _join(["square root of", radicand])
        return _join([index, "root of", radicand])
    if name == "longdiv":
        return _join([slot(0), "divided by", slot(1)])
    if name == "scripts":
        base = slot(0)
        tensor = bool(props.get("tensor")) or (bool(props.get("pre")) and len(slots) >= 5)
        if tensor:
            pre_sub, pre_sup = slot(1), slot(2)
            post_sub, post_sup = slot(3), slot(4)
            pre = _join([f"subscript {pre_sub}" if pre_sub else "",
                         f"superscript {pre_sup}" if pre_sup else ""])
            post = _join([f"superscript {post_sup}" if post_sup else "",
                          f"subscript {post_sub}" if post_sub else ""])
            return _join([pre, base, post])
        if props.get("pre"):
            sub, sup = slot(1), slot(2)
            pre = _join([f"subscript {sub}" if sub else "", f"superscript {sup}" if sup else ""])
            return _join([pre, base])
        scripts: List[Dict[str, str]] = []
        sub, sup = slot(1), slot(2)
        if sub:
            scripts.append({"type": "sub", "text": sub})
        if sup:
            scripts.append({"type": "sup", "text": sup})
        return apply_scripts(base, scripts) if scripts else base
    if name == "nary":
        body, sub, sup = slot(0), slot(1), slot(2)
        op = props.get("op") or "∑"
        word = NARY_WORDS.get(op) or props.get("operatorText") or op
        parts = [word]
        if sub:
            parts.extend(["from", sub])
        if sup:
            parts.extend(["to", sup])
        if body:
            parts.extend(["of", body])
        return _join(parts)
    if name == "fence":
        left = DELIM_WORDS.get(props.get("left", "("), props.get("left", "("))
        right = DELIM_WORDS.get(props.get("right", ")"), props.get("right", ")"))
        middle = DELIM_WORDS.get(props.get("middle", "|"), props.get("middle", "|"))
        segments = [slot(i) for i in range(len(slots))]
        segments = [s for s in segments if s]
        inner = f" {middle or 'comma'} ".join(segments)
        return _join([left, inner, right])
    if name == "cases":
        rows = [slot(i) for i in range(len(slots))]
        rows = [r for r in rows if r]
        return _join(["cases:", "; ".join(rows)])
    if name == "accent":
        base = slot(0)
        kind = props.get("kind") or node.get("kind") or "hat"
        if kind in ("vec", "overrightarrow"):
            return _join(["vector", base])
        if kind in ("hat", "widehat"):
            return _join([base, "hat"])
        if kind in ("bar", "overline"):
            return _join([base, "bar"])
        if kind in ("tilde", "widetilde"):
            return _join([base, "tilde"])
        if kind == "dot":
            return _join([base, "dot"])
        if kind == "ddot":
            return _join([base, "double dot"])
        if kind == "underline":
            return _join(["underlined", base])
        return _join([base, kind])
    if name == "overunder":
        base, label = slot(0), slot(1)
        kind = props.get("kind") or node.get("kind") or "overline"
        if kind == "overline":
            return _join([base, "bar"])
        if kind == "underline":
            return _join(["underlined", base])
        if kind in ("overbrace", "overarrow", "overleftarrow"):
            return _join([base, f"with {label} above" if label else "with a brace above"])
        if kind in ("underbrace", "underarrow", "underleftarrow"):
            return _join([base, f"with {label} below" if label else "with a brace below"])
        if kind in ("overset", "stackrel"):
            return _join([base, f"with {label} above" if label else ""])
        if kind == "underset":
            return _join([base, f"with {label} below" if label else ""])
        return _join([base, label])
    if name == "arrow":
        above, below = slot(0), slot(1)
        kind = props.get("kind") or node.get("kind") or "rightarrow"
        word = ARROW_WORDS.get(kind, "arrow")
        conditions = []
        if above:
            conditions.append(f"{above} above")
        if below:
            conditions.append(f"{below} below")
        return _join([word, "with", " and ".join(conditions)]) if conditions else word
    if name == "box":
        return _join(["boxed", slot(0)])
    if name == "strike":
        return _join(["struck through", slot(0)])
    if name in ("space", "phantom"):
        return ""
    if name in ("chem-formula", "chem-equation"):
        return chem_speech(_chem_string(slots[0] if slots else []))
    return _join(slot(i) for i in range(len(slots)))


def node_speech(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, list):
        return sequence_speech(node)
    if isinstance(node, str):
        return latex_to_speech(node)
    if isinstance(node, (int, float)):
        return str(node)
    if not isinstance(node, dict):
        return ""
    ntype = node.get("type")
    if ntype in ("math", "row"):
        return sequence_speech(node.get("children") or [])
    if ntype == "char":
        value = str(node.get("value") or "")
        if node.get("role") == "chem":
            return chem_speech(value)
        if len(value) > 1:
            return latex_to_speech(value)
        return char_speech(value)
    if ntype == "text":
        value = str(node.get("text") or "")
        if node.get("role") == "chem":
            return chem_speech(value)
        if node.get("role") == "function":
            return speak_function_name(value)
        return collapse(value)
    if ntype == "space":
        return ""
    if ntype == "template":
        return template_speech(node)
    if ntype == "matrix":
        raw_rows = node.get("rows") or []
        rows = []
        for row in raw_rows:
            cells = row if isinstance(row, list) else (row.get("cells") or [])
            rows.append(", ".join(s for s in (sequence_speech(cell) for cell in cells) if s))
        rows = [r for r in rows if r]
        cols = max([len(row if isinstance(row, list) else (row.get("cells") or [])) for row in raw_rows] + [0])
        if not rows:
            return "empty matrix"
        size = f"{len(rows)} by {cols} matrix" if cols else "matrix"
        return collapse(f"{size}: {'; '.join(rows)}")
    if ntype == "pile":
        rows = [sequence_speech(row) for row in (node.get("rows") or [])]
        rows = [r for r in rows if r]
        return _join(["stacked:", "; ".join(rows)]) if rows else ""
    if ntype in ("accent", "overunder", "arrow", "fence", "box", "strike"):
        return template_speech({"template": ntype, "props": node.get("props") or {},
                                "slots": node.get("slots") or [], "kind": node.get("kind")})
    if ntype == "chem-structure":
        smiles = (node.get("props") or {}).get("smiles")
        return f"chemical structure {smiles}" if smiles else "chemical structure"
    if ntype == "orbital":
        config = (node.get("props") or {}).get("config")
        return f"orbital diagram {config}" if config else "orbital diagram"
    if ntype == "lewis":
        element = (node.get("props") or {}).get("element")
        return f"Lewis structure of {element}" if element else "Lewis structure"
    if isinstance(node.get("children"), list):
        return sequence_speech(node["children"])
    if isinstance(node.get("slots"), list):
        return _join(sequence_speech(s) for s in node["slots"])
    if isinstance(node.get("value"), str):
        return latex_to_speech(node["value"])
    return ""


def ast_to_speech(input_value: Any) -> str:
    """Spoken description of an AST node, array of nodes or ``{"doc": ...}``."""
    if input_value is None:
        return ""
    if isinstance(input_value, list):
        return sequence_speech(input_value)
    if isinstance(input_value, dict) and input_value.get("doc") is not None:
        return node_speech(input_value["doc"])
    if isinstance(input_value, dict) and input_value.get("type") == "math":
        return node_speech(input_value)
    return node_speech(input_value)


# ---------------------------------------------------------------------------
# LaTeX speech
# ---------------------------------------------------------------------------

def _tokenize_latex(src: str) -> List[Dict[str, Any]]:
    root: List[Dict[str, Any]] = []
    stack: List[List[Dict[str, Any]]] = [root]
    i = 0

    def push(token: Dict[str, Any]) -> None:
        stack[-1].append(token)

    while i < len(src):
        ch = src[i]
        if ch == "\\":
            env = re.match(r"\\(begin|end)\{([^}]*)\}", src[i:])
            if env:
                push({"type": env.group(1), "value": env.group(2)})
                i += env.end()
                continue
            m = re.match(r"\\([A-Za-z]+\*?|.)", src[i:])
            if m:
                push({"type": "command", "value": m.group(1)})
                i += m.end()
                continue
            i += 1
            continue
        if ch == "{":
            group: Dict[str, Any] = {"type": "group", "tokens": []}
            push(group)
            stack.append(group["tokens"])
            i += 1
            continue
        if ch == "}":
            if len(stack) > 1:
                stack.pop()
            i += 1
            continue
        if ch == "^":
            push({"type": "sup"})
            i += 1
            continue
        if ch == "_":
            push({"type": "sub"})
            i += 1
            continue
        if ch == "&":
            push({"type": "align"})
            i += 1
            continue
        if ch.isspace():
            push({"type": "space"})
            i += 1
            continue
        if ch == "$":
            i += 1
            continue
        push({"type": "char", "value": ch})
        i += 1
    return root


def _tokens_to_raw(tokens: Sequence[Dict[str, Any]]) -> str:
    out: List[str] = []
    for tok in tokens:
        if not tok:
            continue
        ttype = tok.get("type")
        if ttype == "char":
            out.append(str(tok.get("value")))
        elif ttype == "space":
            out.append(" ")
        elif ttype == "group":
            out.append(_tokens_to_raw(tok.get("tokens") or []))
        elif ttype == "command":
            value = str(tok.get("value"))
            out.append(value if len(value) == 1 else "\\" + value)
        elif ttype == "sup":
            out.append("^")
        elif ttype == "sub":
            out.append("_")
        elif ttype == "align":
            out.append(" ")
    return "".join(out)


def _skip_spaces(tokens: Sequence[Dict[str, Any]], i: int) -> int:
    while i < len(tokens) and tokens[i].get("type") == "space":
        i += 1
    return i


def _read_argument(tokens: Sequence[Dict[str, Any]], i: int) -> Tuple[List[Dict[str, Any]], int]:
    j = _skip_spaces(tokens, i)
    if j >= len(tokens):
        return [], j
    tok = tokens[j]
    if tok.get("type") == "group":
        return tok.get("tokens") or [], j + 1
    if tok.get("type") == "space":
        return [], j
    return [tok], j + 1


def _read_raw_argument(tokens: Sequence[Dict[str, Any]], i: int) -> Tuple[str, int]:
    arg, nxt = _read_argument(tokens, i)
    return _tokens_to_raw(arg), nxt


def _read_optional_bracket(tokens: Sequence[Dict[str, Any]], i: int) -> Tuple[Optional[List[Dict[str, Any]]], int]:
    j = _skip_spaces(tokens, i)
    if not (j < len(tokens) and tokens[j].get("type") == "char" and tokens[j].get("value") == "["):
        return None, i
    depth = 0
    k = j
    while k < len(tokens):
        tok = tokens[k]
        if tok.get("type") == "char" and tok.get("value") == "[":
            depth += 1
        elif tok.get("type") == "char" and tok.get("value") == "]":
            depth -= 1
            if depth == 0:
                break
        k += 1
    if k >= len(tokens):
        return None, i
    return tokens[j + 1:k], k + 1


def _read_scripts(tokens: Sequence[Dict[str, Any]], i: int) -> Tuple[Optional[List[Dict[str, str]]], int]:
    scripts: List[Dict[str, str]] = []
    j = i
    while True:
        k = _skip_spaces(tokens, j)
        if k >= len(tokens):
            break
        tok = tokens[k]
        if tok.get("type") not in ("sup", "sub"):
            break
        arg, nxt = _read_argument(tokens, k + 1)
        scripts.append({"type": tok["type"], "text": speak_tokens(arg)})
        j = nxt
    return (scripts, j) if scripts else (None, i)


def _split_top_level(tokens: Sequence[Dict[str, Any]], predicate) -> List[List[Dict[str, Any]]]:
    parts: List[List[Dict[str, Any]]] = [[]]
    for tok in tokens:
        if predicate(tok):
            parts.append([])
        else:
            parts[-1].append(tok)
    return parts


def _environment_speech(tokens: Sequence[Dict[str, Any]], start_index: int) -> Tuple[str, int]:
    begin = tokens[start_index]
    name = str(begin.get("value") or "")
    depth = 0
    end_index = -1
    for i in range(start_index, len(tokens)):
        ttype = tokens[i].get("type")
        if ttype == "begin":
            depth += 1
        elif ttype == "end":
            depth -= 1
            if depth == 0:
                end_index = i
                break
    if end_index == -1:
        return "", len(tokens)
    inner = list(tokens[start_index + 1:end_index])
    nxt = end_index + 1
    if name == "array" and inner and inner[0].get("type") == "group":
        inner = inner[1:]
    rows = _split_top_level(inner, lambda tok: tok.get("type") == "command" and tok.get("value") == "\\")
    clean_rows = [row for row in ([t for t in row if t.get("type") != "space"] for row in rows) if row]
    cells = [
        [speak_tokens(cell) for cell in _split_top_level(row, lambda tok: tok.get("type") == "align")]
        for row in clean_rows
    ]
    has_align = any(tok.get("type") == "align" for tok in inner) or len(clean_rows) > 1
    if re.search(r"matrix|array|pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix", name, re.IGNORECASE) and has_align:
        cols = max([len(row) for row in cells] + [0])
        spoken_rows = [", ".join(x for x in row if x) for row in cells]
        spoken_rows = [r for r in spoken_rows if r]
        if not spoken_rows:
            return "", nxt
        return collapse(f"{len(spoken_rows)} by {cols} matrix: {'; '.join(spoken_rows)}"), nxt
    if name == "cases":
        rows_text = [" comma ".join(x for x in row if x) for row in cells]
        rows_text = [r for r in rows_text if r]
        return (collapse(f"cases: {'; '.join(rows_text)}") if rows_text else ""), nxt
    if re.search(r"align|split|gather|eqnarray", name, re.IGNORECASE):
        rows_text = [" ".join(x for x in row if x) for row in cells]
        rows_text = [r for r in rows_text if r]
        return collapse("; ".join(rows_text)), nxt
    return speak_tokens(inner), nxt


_TEXT_COMMANDS = frozenset((
    "text", "textrm", "textit", "textbf", "textsf", "texttt", "mbox", "mathrm", "mathbf",
    "mathit", "mathsf", "mathtt", "mathcal", "mathbb", "mathfrak", "boldsymbol", "bm",
))
_ACCENT_COMMANDS = frozenset(("hat", "widehat", "bar", "overline", "tilde", "widetilde",
                              "dot", "ddot", "underline"))
_BIG_COMMANDS = frozenset(("left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr",
                           "Bigl", "Bigr"))


def _command_speech(tokens: Sequence[Dict[str, Any]], i: int) -> Tuple[str, int]:
    tok = tokens[i]
    name = str(tok.get("value") or "")
    if not name:
        return "", i + 1
    if name in ("frac", "dfrac", "tfrac", "cfrac"):
        a, nxt_a = _read_argument(tokens, i + 1)
        b, nxt_b = _read_argument(tokens, nxt_a)
        return _join([speak_tokens(a), "over", speak_tokens(b)]), nxt_b
    if name == "sqrt":
        opt, opt_next = _read_optional_bracket(tokens, i + 1)
        arg, nxt = _read_argument(tokens, opt_next)
        radicand = speak_tokens(arg)
        if opt is None:
            return _join(["square root of", radicand]), nxt
        index = speak_tokens(opt)
        if index == "3":
            return _join(["cube root of", radicand]), nxt
        if index == "2":
            return _join(["square root of", radicand]), nxt
        return _join([index, "root of", radicand]), nxt
    if name in ("binom", "dbinom", "tbinom"):
        a, nxt_a = _read_argument(tokens, i + 1)
        b, nxt_b = _read_argument(tokens, nxt_a)
        return _join([speak_tokens(a), "choose", speak_tokens(b)]), nxt_b
    if name in ("ce", "pu"):
        raw, nxt = _read_raw_argument(tokens, i + 1)
        return chem_speech(raw), nxt
    if name in _TEXT_COMMANDS:
        raw, nxt = _read_raw_argument(tokens, i + 1)
        raw_c = collapse(raw)
        if name in ("mathrm", "mathbf", "mathit", "boldsymbol", "bm"):
            lower = raw_c.lower()
            if lower in FUNCTION_WORDS:
                return FUNCTION_WORDS[lower], nxt
        return raw_c, nxt
    if name in ("operatorname", "operatorname*"):
        raw, nxt = _read_raw_argument(tokens, i + 1)
        return speak_function_name(raw), nxt
    if name in ("vec", "overrightarrow"):
        arg, nxt = _read_argument(tokens, i + 1)
        return _join(["vector", speak_tokens(arg)]), nxt
    if name in _ACCENT_COMMANDS:
        arg, nxt = _read_argument(tokens, i + 1)
        base = speak_tokens(arg)
        if name in ("hat", "widehat"):
            return _join([base, "hat"]), nxt
        if name in ("tilde", "widetilde"):
            return _join([base, "tilde"]), nxt
        if name == "dot":
            return _join([base, "dot"]), nxt
        if name == "ddot":
            return _join([base, "double dot"]), nxt
        if name == "underline":
            return _join(["underlined", base]), nxt
        return _join([base, "bar"]), nxt
    if name in ("overbrace", "underbrace"):
        arg, nxt = _read_argument(tokens, i + 1)
        return _join([speak_tokens(arg), "with a brace above" if name == "overbrace" else "with a brace below"]), nxt
    if name in ("overset", "stackrel", "underset"):
        above, nxt_a = _read_argument(tokens, i + 1)
        base, nxt_b = _read_argument(tokens, nxt_a)
        position = "below" if name == "underset" else "above"
        return _join([speak_tokens(base), "with", speak_tokens(above), position]), nxt_b
    if name in ("xrightarrow", "xleftarrow", "xrightleftharpoons", "xleftrightharpoons"):
        j = i + 1
        below = ""
        opt, opt_next = _read_optional_bracket(tokens, j)
        if opt is not None:
            below = speak_tokens(opt)
            j = opt_next
        above_arg, above_next = _read_argument(tokens, j)
        above = speak_tokens(above_arg)
        below_text = below
        if not below_text:
            opt2, opt2_next = _read_optional_bracket(tokens, above_next)
            if opt2 is not None:
                below_text = speak_tokens(opt2)
                j = opt2_next
            else:
                j = above_next
        else:
            j = above_next
        if name == "xleftarrow":
            word = "left arrow"
        elif name in ("xrightleftharpoons", "xleftrightharpoons"):
            word = "equilibrium arrow"
        else:
            word = "right arrow"
        conditions = []
        if above:
            conditions.append(f"{above} above")
        if below_text:
            conditions.append(f"{below_text} below")
        return (_join([word, "with", " and ".join(conditions)]) if conditions else word), j
    if name == "begin":
        return _environment_speech(tokens, i)
    if name == "end":
        return "", i + 1
    if name in _BIG_COMMANDS:
        j = _skip_spaces(tokens, i + 1)
        if j < len(tokens) and tokens[j].get("type") == "char" and tokens[j].get("value") == ".":
            j += 1
        return "", j
    if name in (",", ";", ":", "!", " ", "quad", "qquad", "enspace", "thinspace"):
        return "", i + 1
    if name == "\\":
        return ";", i + 1
    if name in ("%", "$", "#", "&", "_", "{", "}"):
        return char_speech(name), i + 1
    if name in ("circ", "degree"):
        return "degrees", i + 1
    if name in ("to", "rightarrow", "longrightarrow"):
        return "right arrow", i + 1
    if name in LATEX_SYMBOLS:
        text = LATEX_SYMBOLS[name]
        if name.lower() in FUNCTION_WORDS and text == FUNCTION_WORDS[name.lower()]:
            j = _skip_spaces(tokens, i + 1)
            if j < len(tokens) and tokens[j].get("type") == "char" and tokens[j].get("value") == "(":
                depth = 0
                k = j
                while k < len(tokens):
                    if tokens[k].get("type") == "char" and tokens[k].get("value") == "(":
                        depth += 1
                    elif tokens[k].get("type") == "char" and tokens[k].get("value") == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    k += 1
                if k < len(tokens):
                    inner = speak_tokens(tokens[j + 1:k])
                    text = f"{text} of {inner}" if inner else text
                    return text, k + 1
        return text, i + 1
    if re.match(r"^[A-Za-z]+$", name):
        return name, i + 1
    return char_speech(name), i + 1


def speak_tokens(tokens: Sequence[Dict[str, Any]]) -> str:
    parts: List[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok or tok.get("type") == "space":
            i += 1
            continue
        ttype = tok.get("type")
        if ttype == "align":
            parts.append("comma")
            i += 1
            continue
        if ttype in ("sup", "sub"):
            arg, nxt = _read_argument(tokens, i + 1)
            body = speak_tokens(arg)
            if ttype == "sup":
                parts.append(power_phrase("", body).strip() or "to the power of")
            else:
                parts.append(f"subscript {body}")
            i = nxt
            continue
        if ttype == "char" and re.match(r"[A-Za-z]", str(tok.get("value") or "")):
            word = ""
            j = i
            while j < len(tokens) and tokens[j].get("type") == "char" and re.match(r"^[A-Za-z]$", str(tokens[j].get("value") or "")):
                word += str(tokens[j].get("value"))
                j += 1
            lower = word.lower()
            text = ""
            if len(word) == 1:
                text = char_speech(word)
            elif lower in FUNCTION_WORDS:
                text = FUNCTION_WORDS[lower]
                k = _skip_spaces(tokens, j)
                if k < len(tokens) and tokens[k].get("type") == "char" and tokens[k].get("value") == "(":
                    depth = 0
                    m = k
                    while m < len(tokens):
                        if tokens[m].get("type") == "char" and tokens[m].get("value") == "(":
                            depth += 1
                        elif tokens[m].get("type") == "char" and tokens[m].get("value") == ")":
                            depth -= 1
                            if depth == 0:
                                break
                        m += 1
                    if m < len(tokens):
                        inner = speak_tokens(tokens[k + 1:m])
                        if inner:
                            text = f"{text} of {inner}"
                        j = m + 1
            elif lower == "pi":
                text = "pi"
            elif lower in ("dx", "dy", "dt"):
                text = " ".join(word)
            elif re.match(r"^[A-Za-z]+$", word):
                text = " ".join(word) if len(word) <= 3 else word
            else:
                text = word
            nxt = j
            scripts, scripts_next = _read_scripts(tokens, nxt)
            if scripts:
                text = apply_scripts(text, scripts)
                nxt = scripts_next
            if text:
                parts.append(text)
            i = nxt
            continue
        if ttype == "char" and re.match(r"[0-9]", str(tok.get("value") or "")):
            num = str(tok.get("value"))
            j = i + 1
            while j < len(tokens):
                nxt_tok = tokens[j]
                if nxt_tok.get("type") == "char" and re.match(r"^[0-9]$", str(nxt_tok.get("value") or "")):
                    num += str(nxt_tok.get("value"))
                    j += 1
                    continue
                if nxt_tok.get("type") == "char" and nxt_tok.get("value") == "." \
                        and j + 1 < len(tokens) and tokens[j + 1].get("type") == "char" \
                        and re.match(r"^[0-9]$", str(tokens[j + 1].get("value") or "")):
                    num += "." + str(tokens[j + 1].get("value"))
                    j += 2
                    continue
                break
            text = num
            scripts, scripts_next = _read_scripts(tokens, j)
            if scripts:
                text = apply_scripts(text, scripts)
                j = scripts_next
            parts.append(text)
            i = j
            continue
        if ttype == "char":
            text = char_speech(tok.get("value"))
            nxt = i + 1
            scripts, scripts_next = _read_scripts(tokens, nxt)
            if scripts:
                text = apply_scripts(text, scripts)
                nxt = scripts_next
            if text:
                parts.append(text)
            i = nxt
            continue
        if ttype == "group":
            text = speak_tokens(tok.get("tokens") or [])
            nxt = i + 1
            scripts, scripts_next = _read_scripts(tokens, nxt)
            if scripts:
                text = apply_scripts(text, scripts)
                nxt = scripts_next
            if text:
                parts.append(text)
            i = nxt
            continue
        if ttype == "command":
            if tok.get("value") in NARY_COMMANDS:
                j = i + 1
                sub = ""
                sup = ""
                while True:
                    k = _skip_spaces(tokens, j)
                    if k >= len(tokens):
                        break
                    t = tokens[k]
                    if t.get("type") not in ("sup", "sub"):
                        break
                    arg, nxt = _read_argument(tokens, k + 1)
                    text = speak_tokens(arg)
                    if t.get("type") == "sub":
                        sub = text
                    else:
                        sup = text
                    j = nxt
                body = speak_tokens(tokens[j:])
                word = LATEX_SYMBOLS.get(str(tok.get("value")), str(tok.get("value")))
                if tok.get("value") in ("lim", "limsup", "liminf"):
                    lim_word = "limit superior" if tok.get("value") == "limsup" else \
                        "limit inferior" if tok.get("value") == "liminf" else "limit"
                    parts.append(_join([lim_word, f"as {sub}" if sub else "",
                                        f"up to {sup}" if sup else "", f"of {body}" if body else ""]))
                else:
                    parts.append(_join([word, f"from {sub}" if sub else "",
                                        f"to {sup}" if sup else "", f"of {body}" if body else ""]))
                i = len(tokens)
                continue
            text, nxt = _command_speech(tokens, i)
            scripts, scripts_next = _read_scripts(tokens, nxt)
            if scripts:
                text = apply_scripts(text, scripts)
                nxt = scripts_next
            if text:
                parts.append(text)
            i = nxt
            continue
        if ttype == "begin":
            text, nxt = _environment_speech(tokens, i)
            if text:
                parts.append(text)
            i = nxt
            continue
        i += 1
    return _join(parts)


def latex_to_speech(latex: Any) -> str:
    source = str("" if latex is None else latex).strip()
    if not source:
        return ""
    return speak_tokens(_tokenize_latex(source))


def speak_math(input_value: Any) -> str:
    """Spoken description for LaTeX, plain text, an AST node, an array or ``{doc}``."""
    if input_value is None:
        return ""
    if isinstance(input_value, str):
        source = input_value.strip()
        if not source:
            return ""
        if re.search(r"\s", source) and not re.search(r"[\\^_{}\d=+\-*/<>()\[\]|]", source):
            return collapse(source)
        if re.search(r"\\ce\{|\\pu\{", source):
            return chem_speech(source)
        return latex_to_speech(source)
    if isinstance(input_value, bool):
        return "true" if input_value else "false"
    if isinstance(input_value, (int, float)):
        return str(input_value)
    if isinstance(input_value, list):
        return sequence_speech(input_value)
    if isinstance(input_value, dict):
        if input_value.get("type"):
            return node_speech(input_value)
        if input_value.get("doc") is not None:
            return node_speech(input_value["doc"])
        if isinstance(input_value.get("latex"), str):
            return speak_math(input_value["latex"])
        if isinstance(input_value.get("children"), list):
            return sequence_speech(input_value["children"])
        if isinstance(input_value.get("text"), str):
            return collapse(input_value["text"])
    return collapse(str(input_value))


# ---------------------------------------------------------------------------
# Compact linear form
# ---------------------------------------------------------------------------

_LINEAR_OPS = frozenset("=+\u2212-\u00b1\u2213<>≤≥≠≈≡∼→←↔⇒⇐⇔×÷·")
_LINEAR_TIGHT_CLOSE = frozenset(",;.)]}")
_LINEAR_TIGHT_OPEN = frozenset("([{")


def _wrap_operand(text: str) -> str:
    stripped = text.strip()
    if len(stripped) <= 1:
        return stripped
    if stripped[0] == "(" and stripped[-1] == ")":
        depth = 0
        balanced = True
        for i, ch in enumerate(stripped):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i != len(stripped) - 1:
                    balanced = False
                    break
        if balanced:
            return stripped
    return f"({stripped})"


_SUP_MAP = {"0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶",
            "7": "⁷", "8": "⁸", "9": "⁹", "+": "⁺", "-": "⁻", "−": "⁻", "=": "⁼",
            "(": "⁽", ")": "⁾", "n": "ⁿ"}
_SUB_MAP = {"0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄", "5": "₅", "6": "₆",
            "7": "₇", "8": "₈", "9": "₉", "+": "₊", "-": "₋", "−": "₋", "=": "₌",
            "(": "₍", ")": "₎", "a": "ₐ", "e": "ₑ", "o": "ₒ", "x": "ₓ", "n": "ₙ"}


def _script_text(text: str, mapping: Dict[str, str], marker: str) -> str:
    if text and all(ch in mapping for ch in text):
        return "".join(mapping[ch] for ch in text)
    return f"{marker}{_wrap_operand(text)}"


def _linear_join(nodes: Any) -> str:
    if nodes is None:
        return ""
    items = nodes if isinstance(nodes, list) else [nodes]
    out = ""
    for item in items:
        piece = _linear_node(item)
        if not piece:
            continue
        if not out:
            out = piece
            continue
        first = piece[0]
        last = out[-1]
        core = out.rstrip()
        unary_sign = (last in ("-", "−", "+") and
                      (len(core) == 1 or core[-2] in _LINEAR_OPS or core[-2] in "([{,"))
        if unary_sign:
            out = core + piece
        elif first in _LINEAR_TIGHT_CLOSE or last in _LINEAR_TIGHT_OPEN:
            out += piece
        elif piece in _LINEAR_OPS or last in _LINEAR_OPS or piece[0] in _LINEAR_OPS or last in ",;":
            out += " " + piece
        else:
            out += piece
    return out


_ACCENT_COMBINING = {
    "hat": "\u0302", "widehat": "\u0302", "tilde": "\u0303", "widetilde": "\u0303",
    "bar": "\u0304", "vec": "\u20d7", "overrightarrow": "\u20d7",
    "overleftarrow": "\u20d6", "overleftrightarrow": "\u20e1", "dot": "\u0307",
    "ddot": "\u0308", "dddot": "\u20db", "check": "\u030c", "breve": "\u0306",
    "ring": "\u030a", "prime": "\u2032", "underdot": "\u0323", "undertilde": "\u0330",
}


def _linear_template(node: Dict[str, Any]) -> str:
    name = node.get("template") if node.get("type") == "template" else node.get("type")
    slots = node.get("slots") or []
    props = node.get("props") or {}
    kind = node.get("kind") or props.get("kind")

    def slot(i: int) -> str:
        return _linear_join(slots[i] if i < len(slots) else [])

    if name == "frac":
        num, den = slot(0), slot(1)
        if props.get("variant") in ("slash", "beveled", "bevelled"):
            return f"{_wrap_operand(num)}/{_wrap_operand(den)}"
        return f"{_wrap_operand(num)}/{_wrap_operand(den)}"
    if name == "mixed":
        return f"{slot(0)} {_wrap_operand(slot(1))}/{_wrap_operand(slot(2))}"
    if name == "binom":
        return f"C({slot(0)}, {slot(1)})"
    if name == "root":
        radicand = slot(0)
        if props.get("index") or len(slots) > 1:
            return f"\u221a[{slot(1)}]({radicand})"
        return f"\u221a({radicand})" if len(radicand) > 1 else f"\u221a{radicand}"
    if name == "longdiv":
        return f"{slot(0)} \u00f7 {slot(1)}"
    if name == "scripts":
        base = slot(0)
        pre = bool(props.get("pre"))
        tensor = bool(props.get("tensor")) or (pre and len(slots) >= 5)
        if tensor:
            pre_sub, pre_sup = slot(1), slot(2)
            post_sub, post_sup = slot(3), slot(4)
            prefix = ""
            if pre_sub:
                prefix += f"_{_wrap_operand(pre_sub)}"
            if pre_sup:
                prefix += f"^{_wrap_operand(pre_sup)}"
            suffix = ""
            if post_sub:
                suffix += f"_{_wrap_operand(post_sub)}"
            if post_sup:
                suffix += f"^{_wrap_operand(post_sup)}"
            return f"{prefix}{base}{suffix}"
        if pre:
            prefix = ""
            if slot(1):
                prefix += f"_{_wrap_operand(slot(1))}"
            if slot(2):
                prefix += f"^{_wrap_operand(slot(2))}"
            return f"{prefix}{base}"
        out = base
        if len(slots) > 1 and slots[1]:
            out += _script_text(slot(1), _SUB_MAP, "_")
        if len(slots) > 2 and slots[2]:
            out += _script_text(slot(2), _SUP_MAP, "^")
        return out
    if name == "nary":
        op = str(props.get("op") or "\u2211")
        out = op
        if len(slots) > 1 and slots[1]:
            out += f"_{_wrap_operand(slot(1))}"
        if len(slots) > 2 and slots[2]:
            out += f"^{_wrap_operand(slot(2))}"
        body = slot(0)
        return f"{out} {body}" if body else out
    if name == "fence":
        left = props.get("left", "(")
        right = props.get("right", ")")
        middle = props.get("middle", "|")
        if len(slots) > 1:
            inner = f" {middle} ".join(_linear_join(s) for s in slots)
        else:
            inner = slot(0)
        return f"{left}{inner}{right}"
    if name == "cases":
        rows = [_linear_join(row) for row in slots]
        return "{" + "; ".join(r for r in rows if r) + "}"
    if name == "accent":
        base = slot(0)
        kind = kind or "hat"
        if kind == "not":
            return f"{base}/\u0338" if base else "/"
        mark = _ACCENT_COMBINING.get(kind)
        if mark and base:
            return base + mark
        if kind in ("underarrow", "underleftarrow"):
            return f"{base}\u20e1"
        return f"{kind}({base})"
    if name == "overunder":
        base, label = slot(0), slot(1)
        kind = kind or "overline"
        if kind == "overline":
            return base + "\u0304" if base else ""
        if kind == "underline":
            return base + "\u0332" if base else ""
        if kind == "overbrace":
            return f"\u23de({base}{'; ' + label if label else ''})"
        if kind == "underbrace":
            return f"\u23df({base}{'; ' + label if label else ''})"
        if kind in ("overset", "stackrel", "overarrow", "overleftarrow"):
            return f"{base}^{{{label}}}" if label else base
        if kind in ("underset", "underarrow", "underleftarrow"):
            return f"{base}_{{{label}}}" if label else base
        return f"{base} {label}".strip()
    if name == "arrow":
        glyph = {"rightarrow": "\u2192", "leftarrow": "\u2190", "leftrightarrow": "\u2194",
                 "Rightarrow": "\u21d2", "Leftarrow": "\u21d0", "Leftrightarrow": "\u21d4",
                 "mapsto": "\u21a6", "equilibrium": "\u21cc", "longrightarrow": "\u27f6",
                 "longleftarrow": "\u27f5", "longleftrightarrow": "\u27f7"}.get(kind or "rightarrow", "\u2192")
        above, below = slot(0), slot(1)
        out = glyph
        if above:
            out += f"^{{{above}}}"
        if below:
            out += f"_{{{below}}}"
        return out
    if name == "box":
        return f"[{slot(0)}]"
    if name == "strike":
        return f"strike({slot(0)})"
    if name == "phantom":
        return ""
    if name in ("chem-formula", "chem-equation"):
        return slot(0)
    return " ".join(slot(i) for i in range(len(slots)))


def _linear_node(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, list):
        return _linear_join(node)
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return str(node)
    ntype = node.get("type")
    if ntype == "math":
        return _linear_join(node.get("children") or [])
    if ntype == "row":
        return _linear_join(node.get("children") or [])
    if ntype == "char":
        return str(node.get("value") or "")
    if ntype == "text":
        return str(node.get("text") or "")
    if ntype == "space":
        return " "
    if ntype == "template":
        return _linear_template(node)
    if ntype == "matrix":
        rows = node.get("rows") or []
        rendered = []
        for row in rows:
            cells = (row or {}).get("cells") or []
            rendered.append(", ".join(_linear_join(cell) for cell in cells))
        fence = (node.get("props") or {}).get("fence")
        left, right = {"paren": ("(", ")"), "bracket": ("[", "]"), "brace": ("{", "}"),
                       "braceLeft": ("{", ""), "braceRight": ("", "}"), "bar": ("|", "|"),
                       "norm": ("\u2016", "\u2016")}.get(fence, ("[", "]"))
        return f"{left}{'; '.join(rendered)}{right}"
    if ntype == "pile":
        rows = [_linear_join(row) for row in (node.get("rows") or [])]
        return "{" + "; ".join(r for r in rows if r) + "}"
    if ntype in ("accent", "overunder", "arrow", "fence", "box", "strike"):
        return _linear_template(node)
    if ntype == "chem-structure":
        return str((node.get("props") or {}).get("smiles") or "chemical structure")
    if ntype == "orbital":
        return str((node.get("props") or {}).get("config") or "orbital diagram")
    if ntype == "lewis":
        return str((node.get("props") or {}).get("element") or "Lewis structure")
    return _linear_join(node.get("children") or [])


def linear_text(input_value: Any) -> str:
    """Compact Unicode linear form for tooltips and titles."""
    if input_value is None:
        return ""
    if isinstance(input_value, str):
        return collapse(input_value)
    if isinstance(input_value, dict) and input_value.get("doc") is not None:
        return collapse(_linear_node(input_value["doc"]))
    return collapse(_linear_node(input_value))


def alt_text(input_value: Any, style: str = "spoken", max_len: Optional[int] = None,
             period: bool = True) -> str:
    """Accessible description with optional length cap.

    ``style`` is ``"spoken"`` (natural language) or ``"linear"`` (compact
    Unicode).  A trailing full stop is added so picture alt text reads as a
    sentence, matching the editor's exporter.
    """
    if style == "linear":
        out = linear_text(input_value)
    else:
        out = ast_to_speech(input_value) if not isinstance(input_value, str) else speak_math(input_value)
    out = collapse(out)
    if period and out and out[-1] not in ".?!":
        out += "."
    if max_len is not None and max_len > 0 and len(out) > max_len:
        out = out[:max_len - 1].rstrip() + "\u2026"
    return out


__all__ = [
    "GREEK_WORDS", "UNICODE_GREEK", "FUNCTION_WORDS", "LATEX_SYMBOLS", "NARY_WORDS",
    "ARROW_WORDS", "DELIM_WORDS", "CHAR_WORDS", "collapse", "char_speech",
    "speak_function_name", "chem_speech", "sequence_speech", "template_speech",
    "node_speech", "ast_to_speech", "latex_to_speech", "speak_math",
    "linear_text", "alt_text",
]
