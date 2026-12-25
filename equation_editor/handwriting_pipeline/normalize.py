"""Unicode/LaTeX normalisation and repair for OCR and handwriting output.

The functions here are deliberately pure (stdlib only), deterministic and
side-effect free.  They convert OCR/handwriting output (Unicode math, plain
ASCII linear notation, noisy LaTeX) into a canonical LaTeX subset that the
lightweight parser in :mod:`handwriting_pipeline.latex_ast` understands.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from .errors import InvalidInputError
from .models import MAX_LATEX_CHARS

# ---------------------------------------------------------------------------
# Unicode tables
# ---------------------------------------------------------------------------

_SUPERSCRIPT_PLAIN = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
    "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-",
    "⁼": "=", "⁽": "(", "⁾": ")", "ⁿ": "n", "ⁱ": "i", "ᵃ": "a",
    "ᵇ": "b", "ᶜ": "c", "ᵈ": "d", "ᵉ": "e", "ᶠ": "f", "ᵍ": "g",
    "ʰ": "h", "ʲ": "j", "ᵏ": "k", "ˡ": "l", "ᵐ": "m", "ᵒ": "o",
    "ᵖ": "p", "ʳ": "r", "ˢ": "s", "ᵗ": "t", "ᵘ": "u", "ᵛ": "v",
    "ʷ": "w", "ˣ": "x", "ʸ": "y", "ᶻ": "z",
}
_SUBSCRIPT_PLAIN = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5",
    "₆": "6", "₇": "7", "₈": "8", "₉": "9", "₊": "+", "₋": "-",
    "₌": "=", "₍": "(", "₎": ")", "ₐ": "a", "ₑ": "e", "ₒ": "o",
    "ₓ": "x", "ₕ": "h", "ₖ": "k", "ₗ": "l", "ₘ": "m", "ₙ": "n",
    "ₚ": "p", "ₛ": "s", "ₜ": "t",
}

_GREEK = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta",
    "ε": r"\epsilon", "ϵ": r"\epsilon", "ζ": r"\zeta", "η": r"\eta",
    "θ": r"\theta", "ϑ": r"\vartheta", "ι": r"\iota", "κ": r"\kappa",
    "λ": r"\lambda", "μ": r"\mu", "µ": r"\mu", "ν": r"\nu", "ξ": r"\xi",
    "ο": "o", "π": r"\pi", "ϖ": r"\varpi", "ρ": r"\rho", "ϱ": r"\varrho",
    "σ": r"\sigma", "ς": r"\varsigma", "τ": r"\tau", "υ": r"\upsilon",
    "φ": r"\phi", "ϕ": r"\phi", "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega",
    "Α": "A", "Β": "B", "Γ": r"\Gamma", "Δ": r"\Delta", "Ε": "E",
    "Ζ": "Z", "Η": "H", "Θ": r"\Theta", "Ι": "I", "Κ": "K",
    "Λ": r"\Lambda", "Μ": "M", "Ν": "N", "Ξ": r"\Xi", "Ο": "O",
    "Π": r"\Pi", "Ρ": "P", "Σ": r"\Sigma", "Τ": "T", "Υ": r"\Upsilon",
    "Φ": r"\Phi", "Χ": "X", "Ψ": r"\Psi", "Ω": r"\Omega", "Ω": r"\Omega",
}

_SYMBOLS = {
    # binary operators / relations
    "×": r"\times", "✕": r"\times", "⋅": r"\cdot", "·": r"\cdot",
    "∙": r"\cdot", "÷": r"\div", "±": r"\pm", "∓": r"\mp",
    "∗": r"\ast", "⋆": r"\star", "∘": r"\circ", "⊕": r"\oplus",
    "⊗": r"\otimes", "⊖": r"\ominus", "⊙": r"\odot",
    "−": "-", "–": "-", "—": "-", "‐": "-", "‒": "-", "―": "-",
    "≤": r"\le", "≦": r"\le", "⩽": r"\le", "≥": r"\ge", "≧": r"\ge",
    "⩾": r"\ge", "≠": r"\ne", "≈": r"\approx", "≅": r"\cong",
    "≡": r"\equiv", "∼": r"\sim", "≃": r"\simeq", "∝": r"\propto",
    "≪": r"\ll", "≫": r"\gg", "∣": "|",
    # calculus / analysis
    "∞": r"\infty", "∂": r"\partial", "∇": r"\nabla", "∆": r"\Delta",
    "∫": r"\int", "∬": r"\iint", "∭": r"\iiint", "∮": r"\oint",
    "∑": r"\sum", "∏": r"\prod", "∐": r"\coprod", "√": r"\sqrt",
    "∛": r"\sqrt[3]", "∜": r"\sqrt[4]", "ℏ": r"\hbar", "ℓ": r"\ell",
    "℘": r"\wp", "ℜ": r"\Re", "ℑ": r"\Im", "ℵ": r"\aleph",
    # sets / logic
    "∈": r"\in", "∉": r"\notin", "∋": r"\ni", "⊂": r"\subset",
    "⊃": r"\supset", "⊆": r"\subseteq", "⊇": r"\supseteq",
    "∪": r"\cup", "∩": r"\cap", "∅": r"\emptyset", "∖": r"\setminus",
    "∀": r"\forall", "∃": r"\exists", "∄": r"\nexists",
    "∧": r"\wedge", "∨": r"\vee", "¬": r"\neg", "⊢": r"\vdash",
    "⊨": r"\models", "⊥": r"\perp", "⊤": r"\top", "□": r"\Box",
    # arrows
    "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow",
    "⇒": r"\Rightarrow", "⇐": r"\Leftarrow", "⇔": r"\Leftrightarrow",
    "⟶": r"\longrightarrow", "⟹": r"\Longrightarrow",
    "⟺": r"\Longleftrightarrow", "↦": r"\mapsto", "↑": r"\uparrow",
    "↓": r"\downarrow", "⇌": r"\rightleftharpoons", "⇄": r"\rightleftarrows",
    "↛": r"\nrightarrow",
    # misc
    "°": r"^{\circ}", "′": "'", "″": "''", "‴": "'''",
    "…": r"\ldots", "⋯": r"\cdots", "⋮": r"\vdots", "⋱": r"\ddots",
    "✓": r"\checkmark", "♠": r"\spadesuit", "♥": r"\heartsuit",
    "♦": r"\diamondsuit", "♣": r"\clubsuit", "ℝ": r"\mathbb{R}",
    "ℂ": r"\mathbb{C}", "ℤ": r"\mathbb{Z}", "ℕ": r"\mathbb{N}",
    "ℚ": r"\mathbb{Q}", "ℍ": r"\mathbb{H}",
    "†": r"\dagger", "‡": r"\ddagger", "‖": r"\|", "⟨": r"\langle",
    "⟩": r"\rangle", "⌊": r"\lfloor", "⌋": r"\rfloor", "⌈": r"\lceil",
    "⌉": r"\rceil", "♯": r"\sharp", "♭": r"\flat", "♮": r"\natural",
    "。": ".", "，": ",", "；": ";", "：": ":", "？": "?",
    "！": "!", "（": "(", "）": ")", "［": "[", "］": "]",
    "｛": r"\{", "｝": r"\}", "＋": "+", "－": "-", "＝": "=",
    "＜": "<", "＞": ">", "／": "/", "＾": "^", "＿": "_",
}

_VULGAR_FRACTIONS = {
    "½": r"\frac{1}{2}", "⅓": r"\frac{1}{3}", "⅔": r"\frac{2}{3}",
    "¼": r"\frac{1}{4}", "¾": r"\frac{3}{4}", "⅕": r"\frac{1}{5}",
    "⅖": r"\frac{2}{5}", "⅗": r"\frac{3}{5}", "⅘": r"\frac{4}{5}",
    "⅙": r"\frac{1}{6}", "⅚": r"\frac{5}{6}", "⅛": r"\frac{1}{8}",
    "⅜": r"\frac{3}{8}", "⅝": r"\frac{5}{8}", "⅞": r"\frac{7}{8}",
}

_COMMAND_CANON = {
    r"\dfrac": r"\frac", r"\tfrac": r"\frac", r"\cfrac": r"\frac",
    r"\leq": r"\le", r"\geq": r"\ge", r"\neq": r"\ne",
    r"\rightarrow": r"\to", r"\longrightarrow": r"\to",
    r"\implies": r"\Rightarrow", r"\iff": r"\Leftrightarrow",
    r"\land": r"\wedge", r"\lor": r"\vee", r"\lnot": r"\neg",
    r"\lvert": "|", r"\rvert": "|", r"\vert": "|",
    r"\lVert": r"\|", r"\rVert": r"\|", r"\Vert": r"\|",
    r"\lbrace": r"\{", r"\rbrace": r"\}",
    r"\lbrack": "[", r"\rbrack": "]", r"\lt": "<", r"\gt": ">",
    r"\space": " ", r"\textstyle": "", r"\displaystyle": "",
    r"\scriptstyle": "", r"\scriptscriptstyle": "", r"\limits": "",
    r"\nolimits": "", r"\!": "", r"\,": "", r"\;": "", r"\:": "",
    r"\quad": " ", r"\qquad": " ", r"\enspace": " ",
    r"\left": "", r"\right": "",
    r"\big": "", r"\Big": "", r"\bigg": "", r"\Bigg": "",
    r"\bigl": "", r"\bigr": "", r"\Bigl": "", r"\Bigr": "",
    r"\biggl": "", r"\biggr": "", r"\Biggl": "", r"\Biggr": "",
    r"\middle": "",
}

_KNOWN_FUNCTIONS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "log", "ln", "lg", "exp", "lim", "max", "min",
    "sup", "inf", "det", "dim", "ker", "gcd", "lcm", "mod", "arg", "deg",
    "Re", "Im", "sgn", "rank", "diag",
}

_DELIMITERS = [
    (r"\begin{equation*}", r"\end{equation*}"),
    (r"\begin{equation}", r"\end{equation}"),
    (r"\begin{displaymath}", r"\end{displaymath}"),
    (r"\begin{math}", r"\end{math}"),
    (r"\begin{align*}", r"\end{align*}"),
    (r"\begin{align}", r"\end{align}"),
]


@dataclass
class NormalizedLatex:
    latex: str
    warnings: List[str] = field(default_factory=list)
    changes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {"latex": self.latex, "warnings": list(self.warnings),
                "changes": list(self.changes)}


def strip_math_delimiters(text: str) -> str:
    """Remove surrounding ``$...$``, ``\\(...\\)``, ``\\[...\\]`` and AMS envs."""
    s = text.strip()
    changed = True
    while changed:
        changed = False
        for open_d, close_d in (("$$", "$$"), ("$", "$"), (r"\(", r"\)"),
                                (r"\[", r"\]")):
            if s.startswith(open_d) and s.endswith(close_d) and len(s) >= len(open_d) + len(close_d):
                inner = s[len(open_d):len(s) - len(close_d)].strip()
                # avoid stripping "$a$ + $b$" as one span: heuristic count
                if open_d == "$" and inner.count("$") > 0:
                    continue
                s = inner
                changed = True
        for open_e, close_e in _DELIMITERS:
            if s.startswith(open_e) and s.endswith(close_e):
                s = s[len(open_e):len(s) - len(close_e)].strip()
                changed = True
    return s


def _unicode_sqrt(s: str) -> str:
    """Turn ``√`` followed by an atom/group into ``\\sqrt{...}``."""
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch != "√":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= n:
            out.append(r"\sqrt{}")
            continue
        if s[i] == "(":
            depth = 0
            j = i
            while j < n:
                if s[j] == "(":
                    depth += 1
                elif s[j] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j < n:
                out.append(r"\sqrt{" + s[i + 1:j] + "}")
                i = j + 1
                continue
        if s[i] == "{":
            depth = 0
            j = i
            while j < n:
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j < n:
                out.append(r"\sqrt{" + s[i + 1:j] + "}")
                i = j + 1
                continue
        # consume a single number (multi-digit) or letter
        m = re.match(r"\d+(?:\.\d+)?|[A-Za-z]", s[i:])
        if m:
            out.append(r"\sqrt{" + m.group(0) + "}")
            i += len(m.group(0))
        else:
            out.append(r"\sqrt{" + s[i] + "}")
            i += 1
    return "".join(out)


def unicode_to_latex(text: str) -> str:
    """Translate Unicode mathematical notation into LaTeX commands."""
    if not isinstance(text, str):
        raise InvalidInputError("text must be a string")
    s = _unicode_sqrt(text)
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in _SUPERSCRIPT_PLAIN:
            j = i
            buf: List[str] = []
            while j < n and s[j] in _SUPERSCRIPT_PLAIN:
                buf.append(_SUPERSCRIPT_PLAIN[s[j]])
                j += 1
            out.append("^{" + "".join(buf) + "}")
            i = j
            continue
        if ch in _SUBSCRIPT_PLAIN:
            j = i
            buf = []
            while j < n and s[j] in _SUBSCRIPT_PLAIN:
                buf.append(_SUBSCRIPT_PLAIN[s[j]])
                j += 1
            out.append("_{" + "".join(buf) + "}")
            i = j
            continue
        if ch in _VULGAR_FRACTIONS:
            out.append(_VULGAR_FRACTIONS[ch])
        elif ch in _GREEK:
            cmd = _GREEK[ch]
            if cmd.startswith("\\") and (i + 1 < n and s[i + 1].isalpha()):
                out.append(cmd + " ")
            else:
                out.append(cmd)
        elif ch in _SYMBOLS:
            cmd = _SYMBOLS[ch]
            if cmd.startswith("\\") and cmd[-1:].isalpha() and (i + 1 < n and s[i + 1].isalpha()):
                out.append(cmd + " ")
            else:
                out.append(cmd)
        elif ch in ("\u200b", "\ufeff"):
            pass
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _is_escaped(s: str, idx: int) -> bool:
    backslashes = 0
    j = idx - 1
    while j >= 0 and s[j] == "\\":
        backslashes += 1
        j -= 1
    return backslashes % 2 == 1


def _balance_braces(s: str, warnings: List[str]) -> str:
    out: List[str] = []
    depth = 0
    dropped = 0
    for i, ch in enumerate(s):
        if ch == "{" and not _is_escaped(s, i):
            depth += 1
            out.append(ch)
        elif ch == "}" and not _is_escaped(s, i):
            if depth == 0:
                dropped += 1
                continue
            depth -= 1
            out.append(ch)
        else:
            out.append(ch)
    if dropped:
        warnings.append(f"removed {dropped} unmatched closing brace(s)")
    if depth > 0:
        warnings.append(f"added {depth} missing closing brace(s)")
        out.append("}" * depth)
    return "".join(out)


def _read_tex_arg(s: str, i: int) -> Tuple[str, int, bool]:
    """Read one TeX argument starting at ``i``.

    Returns ``(content, new_index, had_braces)``.  A braced group is returned
    without its outer braces; an unbraced argument is a single token (one
    character or one control sequence), matching TeX's rule that ``\\frac12``
    means ``\\frac{1}{2}`` and not ``\\frac{12}{...}``.
    """
    n = len(s)
    while i < n and s[i].isspace():
        i += 1
    if i >= n:
        return "", i, False
    if s[i] == "{":
        depth = 0
        j = i
        while j < n:
            if s[j] == "{" and not _is_escaped(s, j):
                depth += 1
            elif s[j] == "}" and not _is_escaped(s, j):
                depth -= 1
                if depth == 0:
                    return s[i + 1:j], j + 1, True
            j += 1
        return s[i + 1:], n, True
    if s[i] == "\\":
        j = i + 1
        while j < n and s[j].isalpha():
            j += 1
        if j == i + 1 and j < n:
            j += 1  # escaped single char like \{ or \,
        return s[i:j], j, False
    return s[i], i + 1, False


def _rewrite_frac_sqrt(s: str, warnings: List[str]) -> str:
    """Canonicalise ``\\frac12`` -> ``\\frac{1}{2}`` and ``\\sqrt x`` -> ``\\sqrt{x}``."""
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        if s.startswith(r"\frac", i) and (i + 5 >= n or not s[i + 5].isalpha()):
            i += 5
            while i < n and s[i].isspace():
                i += 1
            if i >= n:
                warnings.append(r"dangling \frac with no arguments")
                out.append(r"\frac{}{}")
                break
            a, i2, _ = _read_tex_arg(s, i)
            b, i3, _ = _read_tex_arg(s, i2)
            out.append(r"\frac{" + a.strip() + "}{" + b.strip() + "}")
            i = i3
            continue
        if s.startswith(r"\sqrt", i) and (i + 5 >= n or not s[i + 5].isalpha()):
            i += 5
            j = i
            while j < n and s[j].isspace():
                j += 1
            index = None
            if j < n and s[j] == "[":
                depth = 0
                k = j
                while k < n:
                    if s[k] == "[":
                        depth += 1
                    elif s[k] == "]":
                        depth -= 1
                        if depth == 0:
                            break
                    k += 1
                if k < n:
                    index = s[j + 1:k]
                    j = k + 1
                else:
                    warnings.append(r"unterminated \sqrt[...] index")
                    j = n
            body, j2, _ = _read_tex_arg(s, j)
            if index is not None:
                out.append(r"\sqrt[" + index.strip() + "]{" + body.strip() + "}")
            else:
                out.append(r"\sqrt{" + body.strip() + "}")
            i = j2
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


def _normalize_spacing(s: str) -> str:
    s = re.sub(r"[ \t\r\n]+", " ", s)
    s = re.sub(r"\s*([=<>])\s*", r" \1 ", s)
    s = re.sub(r"\s*\+\s*", " + ", s)
    s = re.sub(r"\s*,\s*", ", ", s)
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    s = re.sub(r"\[\s+", "[", s)
    s = re.sub(r"\s+\]", "]", s)
    s = re.sub(r"\s+([_^])", r"\1", s)
    s = re.sub(r"[ ]{2,}", " ", s)
    return s.strip()


def _fix_ocr_confusions(s: str) -> str:
    """Conservative digit/letter confusion repair (opt-in)."""
    # O between digits -> 0 ; l/I between digits -> 1
    s = re.sub(r"(?<=\d)[Oo](?=\d)", "0", s)
    s = re.sub(r"(?<=\d)[lI|](?=\d)", "1", s)
    s = re.sub(r"(?<![A-Za-z])O(?=\d)", "0", s)
    return s


def normalize_latex(text: str, *, repair: bool = True,
                    fix_ocr_confusions: bool = False) -> NormalizedLatex:
    """Normalise Unicode / linear / LaTeX math into a clean LaTeX string."""
    if not isinstance(text, str):
        raise InvalidInputError("latex input must be a string")
    if len(text) > MAX_LATEX_CHARS:
        raise InvalidInputError(
            f"input exceeds maximum of {MAX_LATEX_CHARS} characters",
            details={"length": len(text), "limit": MAX_LATEX_CHARS})
    warnings: List[str] = []
    changes: List[str] = []
    original = text

    s = text.strip()
    # Strip NUL/control characters that can arrive from OCR engines or
    # clipboard transports; they are never valid math input.
    cleaned_ctrl = "".join(ch for ch in s if ord(ch) >= 32 or ch in "\t\n\r")
    if cleaned_ctrl != s:
        warnings.append("removed control characters")
        changes.append("removed control characters")
        s = cleaned_ctrl
    stripped = strip_math_delimiters(s)
    if stripped != s:
        changes.append("stripped math delimiters")
        s = stripped

    # Invisible delimiters from \left. / \right. must be dropped before the
    # generic \left / \right strip below, otherwise a stray "." remains.
    for pat in (r"\left.", r"\right."):
        if pat in s:
            s = s.replace(pat, "")
            changes.append("removed invisible delimiter")

    # Normalise common plain-text / ASCII linear notation before Unicode pass.
    repl_plain = [
        ("<=>", r"\Leftrightarrow"), ("<=", r"\le"), (">=", r"\ge"),
        ("!=", r"\ne"), ("->", r"\to"), ("=>", r"\Rightarrow"),
    ]
    for pat, rep in repl_plain:
        if pat in s:
            s = s.replace(pat, rep)
            changes.append(f"mapped {pat!r} to {rep}")

    if fix_ocr_confusions:
        fixed = _fix_ocr_confusions(s)
        if fixed != s:
            warnings.append("applied conservative OCR digit/letter confusion repair")
            s = fixed

    u = unicode_to_latex(s)
    if u != s:
        changes.append("converted Unicode math to LaTeX")
        s = u

    # Word-level plain forms: sqrt, pi, infinity, theta, ...
    word_pat = (r"(?<!\\)\b(?:sqrt|sin|cos|tan|cot|sec|csc|log|ln|exp|lim|sum|prod|int|"
                r"infinity|infty|pi|theta|alpha|beta|gamma|delta|lambda|mu|sigma|omega|phi|psi)\b")
    _word_map = {"infinity": "\\infty"}
    if re.search(word_pat, s):
        new = re.sub(word_pat, lambda m: _word_map.get(m.group(0), "\\" + m.group(0)), s)
        if new != s:
            changes.append("converted plain function/symbol words to LaTeX commands")
            s = new
    # sqrt(...) -> \sqrt{...}
    s = re.sub(r"\\sqrt\s*\(([^()]*)\)", r"\\sqrt{\1}", s)

    # Command canonicalisation (longest first).
    def _cmd_sub(match: "re.Match[str]") -> str:
        cmd = match.group(0)
        if cmd in _COMMAND_CANON:
            rep = _COMMAND_CANON[cmd]
            if rep != cmd:
                changes.append(f"canonicalised {cmd} -> {rep or '(removed)'}")
            return rep
        return cmd

    pattern = re.compile("|".join(
        re.escape(c) for c in sorted(_COMMAND_CANON, key=len, reverse=True)))
    s = pattern.sub(_cmd_sub, s)

    # x**2 -> x^2 (ASCII exponent)
    if "**" in s:
        s = s.replace("**", "^")
        changes.append("mapped ** to ^")
    # stray math shift characters after stripping delimiters
    if "$" in s:
        s = s.replace("$", "")

    if repair:
        before = s
        s = _balance_braces(s, warnings)
        s = _rewrite_frac_sqrt(s, warnings)
        if s != before:
            changes.append("repaired brace/command structure")

    s = _normalize_spacing(s)
    if s != original and "normalized whitespace" not in changes:
        changes.append("normalized whitespace")
    return NormalizedLatex(latex=s, warnings=warnings, changes=changes)


def latex_quality_score(latex: str) -> float:
    """Heuristic prior in [0,1] used to sanity-check provider output."""
    if not isinstance(latex, str) or not latex.strip():
        return 0.0
    s = latex.strip()
    score = 1.0
    depth = 0
    bad = 0
    for i, ch in enumerate(s):
        if ch == "{" and not _is_escaped(s, i):
            depth += 1
        elif ch == "}" and not _is_escaped(s, i):
            depth -= 1
            if depth < 0:
                bad += 1
                depth = 0
    score -= 0.25 * bad
    score -= 0.15 * min(depth, 3)
    if len(s) > 5000:
        score -= 0.2
    if any(ord(c) < 9 or (13 < ord(c) < 32) for c in s):
        score -= 0.5
    return max(0.0, min(1.0, score))
