"""A small self-contained LaTeX -> OMML converter.

This is intentionally a *subset* (enough for realistic samples/tests); the
full translator lives in the core engine.  It covers fractions,
roots, scripts, n-ary operators, \\left...\\right delimiters, matrices/cases,
accents, \\text/\\mathrm/\\mathbb, Greek and common symbols.
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from lxml import etree

from . import omml as O
from .chem_omml import chem_to_omml_nodes
from .namespaces import M
from .xmlutil import localname

SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
    "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ",
    "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ",
    "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ",
    "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ",
    "Omega": "Ω", "cdot": "·", "times": "×", "div": "÷", "pm": "±",
    "mp": "∓", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠",
    "neq": "≠", "approx": "≈", "equiv": "≡", "sim": "∼", "in": "∈",
    "notin": "∉", "subset": "⊂", "subseteq": "⊆", "supset": "⊃",
    "supseteq": "⊇", "cup": "∪", "cap": "∩", "emptyset": "∅",
    "varnothing": "∅", "infty": "∞", "partial": "∂", "nabla": "∇",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    "ldots": "…", "cdots": "⋯", "dots": "…", "hbar": "ℏ",
    "circ": "∘", "degree": "°", "angle": "∠", "perp": "⊥",
    "parallel": "∥", "otimes": "⊗", "oplus": "⊕", "ast": "∗",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "langle": "⟨", "rangle": "⟩", "prime": "′",
}

NARY = {
    "sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "iint": "∬",
    "iiint": "∭", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂",
    "bigoplus": "⨁", "bigotimes": "⨂",
}

ACCENTS = {
    "hat": "\u0302", "widehat": "\u0302", "tilde": "\u0303",
    "widetilde": "\u0303", "bar": "\u0305", "vec": "\u20d7",
    "dot": "\u0307", "ddot": "\u0308", "dddot": "\u20db",
    "check": "\u030c", "breve": "\u0306", "mathring": "\u030a",
}

SPACES = {",": "\u2009", ":": "\u2005", ";": "\u2005", "quad": "\u2003",
          "qquad": "\u2003\u2003", "!": ""}

ENV_DELIMS = {
    "matrix": ("", ""), "pmatrix": ("(", ")"), "bmatrix": ("[", "]"),
    "Bmatrix": ("{", "}"), "vmatrix": ("|", "|"), "Vmatrix": ("‖", "‖"),
    "cases": ("{", ""), "aligned": ("", ""), "array": ("", ""),
}

FUNCS = {"sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "exp",
         "lim", "max", "min", "sup", "inf", "det", "gcd", "arg"}


class LatexError(ValueError):
    pass


class LatexParser:
    def __init__(self, src: str, *, display: bool = True):
        self.s = src
        self.i = 0
        self.display = display

    # -- utilities ---------------------------------------------------------
    def _ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def _peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def _starts(self, tok: str) -> bool:
        return self.s.startswith(tok, self.i)

    def _read_command(self) -> str:
        assert self.s[self.i] == "\\"
        self.i += 1
        if self.i >= len(self.s):
            return ""
        if not self.s[self.i].isalpha():
            ch = self.s[self.i]
            self.i += 1
            return ch
        j = self.i
        while j < len(self.s) and self.s[j].isalpha():
            j += 1
        name = self.s[self.i:j]
        self.i = j
        return name

    def _read_raw_group(self) -> str:
        self._ws()
        if self._peek() != "{":
            ch = self._peek()
            self.i += 1
            return ch
        self.i += 1
        depth = 1
        start = self.i
        while self.i < len(self.s) and depth:
            ch = self.s[self.i]
            if ch == "\\":
                self.i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    out = self.s[start:self.i]
                    self.i += 1
                    return out
            self.i += 1
        raise LatexError(f"unbalanced braces in {self.s!r}")

    def _read_delim(self) -> str:
        self._ws()
        ch = self._peek()
        if ch == "\\":
            name = self._read_command()
            return {"{": "{", "}": "}", "|": "‖", "langle": "⟨",
                    "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋",
                    "lceil": "⌈", "rceil": "⌉", ".": ""}.get(name, name)
        self.i += 1
        return "" if ch == "." else ch

    # -- grammar -----------------------------------------------------------
    def parse(self) -> List[etree._Element]:
        out = self.parse_expr(stop=None)
        self._ws()
        if self.i != len(self.s):
            raise LatexError(f"unexpected trailing input at {self.i}: {self.s[self.i:]!r}")
        return out

    def parse_expr(self, stop: Optional[set]) -> List[etree._Element]:
        out: List[etree._Element] = []
        while True:
            self._ws()
            if self.i >= len(self.s):
                break
            if stop is not None and self._peek() in stop:
                break
            if self._peek() == "}":
                if stop is not None and "}" in stop:
                    break
                raise LatexError("unbalanced }")
            if self._starts("\\right") and stop and "\\right" in stop:
                break
            if self._starts("\\end") and stop and "\\end" in stop:
                break
            if self._starts("\\middle") and stop and "\\middle" in stop:
                break
            if self._peek() == "&" and stop and "&" in stop:
                break
            atom = self.parse_atom()
            out.extend(atom)
            # scripts
            while True:
                self._ws()
                ch = self._peek()
                if ch not in ("^", "_"):
                    break
                sub = sup = None
                while self._peek() in ("^", "_") and self._peek() != "":
                    op = self._peek()
                    self.i += 1
                    arg = self.parse_arg()
                    if op == "_":
                        sub = arg
                    else:
                        sup = arg
                    self._ws()
                base = [out.pop()] if out else []
                # last atom may be a multi-element group; wrap the last element
                if sub is not None and sup is not None:
                    out.append(O.s_sub_sup(base, sub, sup))
                elif sub is not None:
                    out.append(O.s_sub(base, sub))
                else:
                    out.append(O.s_sup(base, sup or []))
        return out

    def parse_arg(self) -> List[etree._Element]:
        self._ws()
        if self._peek() == "{":
            self.i += 1
            items = self.parse_expr(stop={"}"})
            if self._peek() != "}":
                raise LatexError("expected }")
            self.i += 1
            return items
        return self.parse_atom()

    def parse_atom(self) -> List[etree._Element]:
        self._ws()
        ch = self._peek()
        if ch == "":
            return []
        if ch == "{":
            return self.parse_arg()
        if ch == "\\":
            return self.parse_command()
        self.i += 1
        if ch.isalpha():
            return [O.mi(ch)]
        if ch.isdigit() or ch == ".":
            j = self.i
            while j < len(self.s) and (self.s[j].isdigit() or self.s[j] == "."):
                j += 1
            num = ch + self.s[self.i:j]
            self.i = j
            return [O.mn(num)]
        if ch == "-":
            return [O.mo("−")]
        if ch in "+=":
            return [O.mo(ch)]
        if ch in "()[]|":
            return [O.mo(ch)]
        if ch in ",;:!?/<>":
            return [O.mo(ch)]
        if ch == "&":
            self.i += 1
            return []
        if ch == "~":
            return [O.mr("\u00a0", sty="p")]
        return [O.mo(ch)]

    def parse_command(self) -> List[etree._Element]:
        name = self._read_command()
        if name in ("ce", "pu"):
            # mhchem chemistry: parse the raw group and emit typeset OMML
            # (subscripts, superscript charges, reaction arrows, states).
            raw = self._read_raw_group()
            return chem_to_omml_nodes(raw)
        if name in ("frac", "dfrac", "tfrac"):
            num = self.parse_arg()
            den = self.parse_arg()
            return [O.frac(num, den)]
        if name == "sqrt":
            self._ws()
            deg = None
            if self._peek() == "[":
                self.i += 1
                deg = self.parse_expr(stop={"]"})
                if self._peek() != "]":
                    raise LatexError("expected ]")
                self.i += 1
            e = self.parse_arg()
            return [O.rad(e, deg)]
        if name in NARY:
            chr_ = NARY[name]
            sub = sup = None
            while True:
                self._ws()
                ch = self._peek()
                if ch == "_":
                    self.i += 1
                    sub = self.parse_arg()
                elif ch == "^":
                    self.i += 1
                    sup = self.parse_arg()
                else:
                    break
            body = self.parse_expr(stop=self._current_stop())
            lim = "undOvr" if (self.display and name not in ("int", "iint", "iiint", "oint")) else "subSup"
            return [O.nary(chr_, sub=sub, sup=sup, e=body, lim_loc=lim)]
        if name == "left":
            beg = self._read_delim()
            inner = self.parse_expr(stop={"\\right"})
            if not self._starts("\\right"):
                raise LatexError("missing \\right")
            self._read_command()
            end = self._read_delim()
            return [O.d([inner], beg=beg, end=end)]
        if name == "begin":
            env = self._read_raw_group()
            if env not in ENV_DELIMS:
                raise LatexError(f"unsupported environment {env}")
            raw = self._read_until_end(env)
            rows = _split_top(raw, "\\\\")
            cells = [[c for c in _split_top(row, "&")] for row in rows if row.strip() != ""]
            parsed = []
            for row in cells:
                parsed.append([LatexParser(c, display=self.display).parse() for c in row])
            beg, end = ENV_DELIMS[env]
            if env in ("cases", "aligned"):
                body = O.eq_arr([sum(([O.mo("&")] if i else []) + cell, []) for i, cell in enumerate(r)]) if False else None
            if env == "cases":
                lines = []
                for row in parsed:
                    line: List[etree._Element] = []
                    for i, cell in enumerate(row):
                        if i:
                            line.append(O.mr("\u2003", sty="p"))
                        line.extend(cell)
                    lines.append(line)
                inner = O.d([[O.eq_arr(lines)]], beg="{", end="")
                return [inner]
            mat = O.matrix(parsed)
            if beg or end:
                return [O.d([[mat]], beg=beg, end=end)]
            return [mat]
        if name == "text" or name == "textrm" or name == "mbox":
            return [O.mtext(self._read_raw_group())]
        if name in ("mathrm", "operatorname"):
            return [O.mr(self._read_raw_group(), sty="p")]
        if name == "mathbf":
            return [O.mr(self._read_raw_group(), sty="b")]
        if name == "mathit":
            return [O.mr(self._read_raw_group(), sty="i")]
        if name == "mathbb":
            return [O.mr(self._read_raw_group(), scr="double-struck", sty="p")]
        if name == "mathcal":
            return [O.mr(self._read_raw_group(), scr="script", sty="p")]
        if name == "mathfrak":
            return [O.mr(self._read_raw_group(), scr="fraktur", sty="p")]
        if name in ACCENTS:
            e = self.parse_arg()
            return [O.acc(ACCENTS[name], e)]
        if name in ("overline", "bar"):
            return [O.bar(self.parse_arg(), "top")]
        if name == "underline":
            return [O.bar(self.parse_arg(), "bot")]
        if name == "boxed":
            return [O.border_box(self.parse_arg())]
        if name in FUNCS:
            fname = [O.mr(name, sty="p")]
            self._ws()
            # lim_{...}
            if self._peek() == "_" and name in ("lim", "max", "min", "sup", "inf"):
                self.i += 1
                lim = self.parse_arg()
                base = O.lim_low(fname, lim)
                arg = self.parse_arg() if self._peek() not in ("", "}", "&") and not self._starts("\\right") and not self._starts("\\end") else []
                return [O.func([base], arg)] if arg else [base]
            arg = self.parse_arg() if self._peek() not in ("", "}", "&") and not self._starts("\\right") and not self._starts("\\end") else []
            return [O.func(fname, arg)] if arg else fname
        if name in SPACES:
            txt = SPACES[name]
            return [O.mr(txt, sty="p")] if txt else []
        if name in ("{", "}", "|"):
            return [O.mo(name if name != "|" else "‖")]
        if name == "\\":
            return []
        if name in SYMBOLS:
            ch = SYMBOLS[name]
            # single letters that are Greek variables are italic by default
            return [O.mr(ch, sty="p")] if not ch.isalpha() or ch.isupper() else [O.mr(ch)]
        # unknown command: upright text
        return [O.mr(name, sty="p")]

    def _current_stop(self) -> set:
        return {"\\right", "\\end", "}"}

    def _read_until_end(self, env: str) -> str:
        start = self.i
        depth = 1
        while self.i < len(self.s):
            if self.s.startswith("\\begin{", self.i):
                depth += 1
                self.i += 7
                continue
            if self.s.startswith("\\end{", self.i):
                depth -= 1
                if depth == 0:
                    j = self.i + 5
                    k = self.s.find("}", j)
                    name = self.s[j:k]
                    if name != env:
                        raise LatexError(f"mismatched \\end{{{name}}} for {env}")
                    out = self.s[start:self.i]
                    self.i = k + 1
                    return out
                self.i += 5
                continue
            self.i += 1
        raise LatexError(f"missing \\end{{{env}}}")


def _split_top(raw: str, sep: str) -> List[str]:
    parts: List[str] = []
    depth = 0
    start = 0
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            if raw.startswith("\\begin{", i):
                depth += 1
            elif raw.startswith("\\end{", i):
                depth -= 1
            if raw.startswith(sep, i) and depth == 0:
                parts.append(raw[start:i])
                i += len(sep)
                start = i
                continue
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif raw.startswith(sep, i) and depth == 0:
            parts.append(raw[start:i])
            i += len(sep)
            start = i
            continue
        i += 1
    parts.append(raw[start:])
    return parts


def latex_to_omml(src: str, *, display: bool = True) -> etree._Element:
    """Convert a LaTeX math string to an ``m:oMath`` (or ``m:oMathPara``) element."""
    body = LatexParser(src, display=display).parse()
    om = O.o_math(*body)
    if display:
        return O.o_math_para(om, jc="center")
    return om
