"""AST -> LaTeX generator with precedence-aware minimal parentheses.

The generator is the inverse of :mod:`latexcodec.parser`: for every AST
produced by the parser, ``generate(parse(source))`` reparses to a semantically
equal tree (and usually byte-identical modulo whitespace/brace elision).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from . import ast_nodes as A

# Precedence levels (higher binds tighter)
P_REL = 10
P_ADD = 20
P_MUL = 30
P_UNARY = 40
P_POWER = 50
P_ATOM = 60

REL_TO_LATEX = {
    "=": "=", "<": "<", ">": ">", ":": ":",
    "<=": "\\le", ">=": "\\ge", "!=": "\\ne", "approx": "\\approx",
    "equiv": "\\equiv", "sim": "\\sim", "simeq": "\\simeq", "cong": "\\cong",
    "propto": "\\propto", "to": "\\to", "from": "\\leftarrow",
    "leftrightarrow": "\\leftrightarrow", "implies": "\\Rightarrow",
    "impliedby": "\\Leftarrow", "iff": "\\Leftrightarrow", "mapsto": "\\mapsto",
    "in": "\\in", "notin": "\\notin", "contains": "\\ni", "subset": "\\subset",
    "subseteq": "\\subseteq", "supset": "\\supset", "supseteq": "\\supseteq",
    "perp": "\\perp", "parallel": "\\parallel", "mid": "\\mid",
    "models": "\\models", "vdash": "\\vdash", "doteq": "\\doteq",
    "asymp": "\\asymp", "ll": "\\ll", "gg": "\\gg", "prec": "\\prec",
    "succ": "\\succ", "preceq": "\\preceq", "succeq": "\\succeq",
    "bowtie": "\\bowtie", "Join": "\\Join", "smile": "\\smile", "frown": "\\frown",
    "nmid": "\\nmid", "nparallel": "\\nparallel", "nsubseteq": "\\nsubseteq",
    "nsupseteq": "\\nsupseteq", "subsetneq": "\\subsetneq",
    "supsetneq": "\\supsetneq", "trianglelefteq": "\\trianglelefteq",
    "trianglerighteq": "\\trianglerighteq",
}

BINOP_TO_LATEX = {
    "pm": "\\pm", "mp": "\\mp", "cup": "\\cup", "cap": "\\cap",
    "sqcup": "\\sqcup", "sqcap": "\\sqcap", "vee": "\\vee", "wedge": "\\wedge",
    "land": "\\land", "lor": "\\lor", "oplus": "\\oplus", "ominus": "\\ominus",
    "otimes": "\\otimes", "oslash": "\\oslash", "odot": "\\odot",
    "circ": "\\circ", "setminus": "\\setminus", "wr": "\\wr",
    "diamond": "\\diamond", "triangleleft": "\\triangleleft",
    "triangleright": "\\triangleright", "bigtriangleup": "\\bigtriangleup",
    "bigtriangledown": "\\bigtriangledown", "div": "\\div", "bmod": "\\bmod",
    "pmod": "\\pmod", "amalg": "\\amalg", "star": "\\star", "bullet": "\\bullet",
    "cdot": "\\cdot", "times": "\\times",
}

# canonical symbol name -> LaTeX command (prefer the first/shortest spelling)
SYM_TO_LATEX: Dict[str, str] = {}
for _cmd, _canon in A.SYMBOL_COMMANDS.items():
    if _canon not in SYM_TO_LATEX:
        SYM_TO_LATEX[_canon] = _cmd
for _g in A.GREEK_NAMES:
    SYM_TO_LATEX.setdefault(_g, "\\" + _g)

FONT_TO_CMD = {
    "bb": "\\mathbb", "cal": "\\mathcal", "bf": "\\mathbf", "rm": "\\mathrm",
    "it": "\\mathit", "sf": "\\mathsf", "tt": "\\mathtt", "frak": "\\mathfrak",
}
TEXT_FONT_TO_CMD = {
    "bf": "\\textbf", "it": "\\textit", "rm": "\\textrm", "sf": "\\textsf",
    "tt": "\\texttt",
}
SPACE_TO_LATEX = {
    "thin": "\\,", "med": "\\:", "thick": "\\;", "negthin": "\\!",
    "quad": "\\quad", "qquad": "\\qquad", "space": "\\ ",
    "enspace": "\\enspace", "enskip": "\\enskip",
}
ACCENT_CMD = {
    "hat": "\\hat", "widehat": "\\widehat", "check": "\\check", "breve": "\\breve",
    "acute": "\\acute", "grave": "\\grave", "tilde": "\\tilde",
    "widetilde": "\\widetilde", "bar": "\\bar", "overline": "\\overline",
    "underline": "\\underline", "vec": "\\vec", "dot": "\\dot", "ddot": "\\ddot",
    "dddot": "\\dddot", "ddddot": "\\ddddot", "mathring": "\\mathring",
    "overrightarrow": "\\overrightarrow", "overleftarrow": "\\overleftarrow",
    "overleftrightarrow": "\\overleftrightarrow", "underrightarrow": "\\underrightarrow",
    "underleftarrow": "\\underleftarrow", "overbrace": "\\overbrace",
    "underbrace": "\\underbrace", "widecheck": "\\widecheck",
}
STYLE_TO_LATEX = {
    "boxed": "\\boxed", "cancel": "\\cancel", "bcancel": "\\bcancel",
    "xcancel": "\\xcancel", "strike": "\\sout", "phantom": "\\phantom",
    "mathop": "\\mathop", "substack": "\\substack",
}
ESCAPED_SYMS = {"%", "$", "&", "#", "_"}

_BIGOP_COMMANDS = {
    "sum", "prod", "coprod", "int", "oint", "iint", "iiint", "iiiint",
    "idotsint", "bigcup", "bigcap", "bigvee", "bigwedge", "bigoplus",
    "bigotimes", "bigodot", "biguplus", "bigsqcup", "lim", "limsup",
    "liminf", "max", "min", "sup", "inf",
}

_CTRL_WORD_END = re.compile(r"\\[A-Za-z]+$")


class Generator:
    def __init__(self, *, autosize_delims: bool = False, explicit_times: bool = False,
                 display: Optional[bool] = None, spaces: bool = True,
                 minimal_braces: bool = True):
        self.autosize_delims = autosize_delims
        self.explicit_times = explicit_times
        self.display = display
        self.spaces = spaces
        self.minimal_braces = minimal_braces

    # -- token boundary helpers -------------------------------------------
    @staticmethod
    def _needs_space(prev: str, piece: str) -> bool:
        if not prev or not piece:
            return False
        if _CTRL_WORD_END.search(prev) and (piece[0].isalpha()):
            return True
        return False

    @staticmethod
    def _needs_cdot(prev: str, piece: str) -> bool:
        if not prev or not piece:
            return False
        if prev[-1].isdigit() and (piece[0].isdigit() or piece[0] == "."):
            return True
        return False

    def _join(self, parts: List[str]) -> str:
        out = ""
        for p in parts:
            if not p:
                continue
            if not out:
                out = p
                continue
            if self._needs_cdot(out, p):
                out += " \\cdot " + p
            elif self._needs_space(out, p):
                out += " " + p
            else:
                out += p
        return out

    def _join_ops(self, pieces: List[str], ops: List[str]) -> str:
        """Join operands at the same precedence with explicit binary operators."""
        out = ""
        for i, p in enumerate(pieces):
            if i == 0:
                out = p
                continue
            op = ops[i - 1] if i - 1 < len(ops) else ops[-1]
            out = out + " " + op + " " + p
        return out

    # -- precedence --------------------------------------------------------
    @staticmethod
    def prec(node: Dict[str, Any]) -> int:
        t = node.get("type")
        if t == "rel":
            return P_REL
        if t in ("add", "minus"):
            return P_ADD
        if t == "binop":
            return P_MUL if node.get("op") in ("div", "cdot", "times") else P_ADD
        if t == "mul":
            return P_MUL
        if t == "frac":
            return P_MUL if node.get("kind") in ("slash", "bevel") else P_ATOM
        if t == "neg":
            return P_UNARY
        if t == "num" and str(node.get("value", "")).startswith("-"):
            return P_UNARY
        if t in ("power", "subscript", "subsup", "prime", "factorial", "prescript"):
            return P_POWER
        return P_ATOM

    def _wrap(self, s: str, node: Dict[str, Any], *, ctx: int, force: bool = False) -> str:
        if force or self.prec(node) < ctx:
            return "(" + s + ")"
        return s

    # -- entry -------------------------------------------------------------
    def generate(self, node: Dict[str, Any]) -> str:
        return self._gen(node, 0, "none")

    # -- dispatch ----------------------------------------------------------
    def _gen(self, node: Any, ctx: int, side: str) -> str:
        if not isinstance(node, dict):
            return ""
        t = node.get("type")
        method = getattr(self, "_gen_" + str(t), None)
        if method is None:
            return self._gen_error(node)
        return method(node, ctx, side)

    # -- leaves ------------------------------------------------------------
    def _gen_num(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        v = str(node.get("value", "0"))
        if v.startswith("-"):
            s = "-" + v[1:]
            if ctx > P_UNARY:
                return "(" + s + ")"
            return s
        return v

    def _gen_sym(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        name = node.get("name", "")
        font = node.get("font")
        if name in ESCAPED_SYMS:
            return "\\" + name
        if name in REL_TO_LATEX and len(name) != 1:
            return REL_TO_LATEX[name]
        if name in SYM_TO_LATEX:
            core = SYM_TO_LATEX[name]
            if font and name not in A.GREEK_NAMES:
                cmd = FONT_TO_CMD.get(font)
                if cmd:
                    inner = name if len(name) <= 2 else "\\" + name
                    return cmd + "{" + inner + "}"
            return core
        if len(name) == 1:
            if font and font in FONT_TO_CMD:
                return FONT_TO_CMD[font] + "{" + name + "}"
            return name
        # multi-letter identifier
        cmd = FONT_TO_CMD.get(font or "it", "\\mathit")
        return cmd + "{" + name + "}"

    def _gen_op(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        name = node.get("name", "")
        if name in A.KNOWN_OPERATORS and name not in ("sgn", "tr", "diag", "rank", "Res"):
            return "\\" + name
        if name in ("limsup", "liminf"):
            return "\\" + name
        return "\\operatorname{" + name + "}"

    def _gen_text(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        body = str(node.get("text", "")).replace("{", "\\{").replace("}", "\\}")
        font = node.get("font")
        cmd = TEXT_FONT_TO_CMD.get(font or "", "\\text")
        return cmd + "{" + body + "}"

    def _gen_empty(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        return ""

    def _gen_space(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        if not self.spaces:
            return ""
        w = node.get("width", "thin")
        if w == "custom":
            em = node.get("em", "1em")
            return "\\hspace{" + str(em) + "}"
        return SPACE_TO_LATEX.get(w, "\\,")

    def _gen_chem(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        raw = str(node.get("raw", ""))
        mode = node.get("mode") or (node.get("parsed") or {}).get("kind") or "ce"
        if mode == "pu":
            return "\\pu{" + raw + "}"
        return "\\ce{" + raw + "}"

    def _gen_unknown(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        cmd = str(node.get("command", ""))
        out = cmd
        for a in node.get("args", []) or []:
            s = str(a)
            if s.startswith("[") and s.endswith("]"):
                out += s
            else:
                out += "{" + s + "}"
        return out

    def _gen_error(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        raw = node.get("raw")
        if raw:
            return str(raw)
        return "\\text{?}"

    # -- binary / n-ary ----------------------------------------------------
    def _gen_add(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        args = node.get("args", [])
        if not args:
            return ""
        pieces: List[str] = []
        for i, a in enumerate(args):
            s = self._gen(a, 0, "left" if i == 0 else "right")
            if i == 0:
                if self.prec(a) < P_ADD:
                    s = "(" + s + ")"
            else:
                if self.prec(a) < P_ADD or a.get("type") in ("minus", "binop"):
                    s = "(" + s + ")"
            pieces.append(s)
        out = pieces[0]
        for p in pieces[1:]:
            out = self._join([out, "+ " + p]) if False else out + " + " + p
        if ctx > P_ADD:
            return "(" + out + ")"
        return out

    def _gen_minus(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        args = node.get("args", [])
        if not args:
            return ""
        out = self._gen(args[0], 0, "left")
        if self.prec(args[0]) < P_ADD:
            out = "(" + out + ")"
        for a in args[1:]:
            s = self._gen(a, 0, "right")
            if self.prec(a) <= P_ADD:
                s = "(" + s + ")"
            out = out + " - " + s
        if ctx > P_ADD:
            return "(" + out + ")"
        return out

    def _gen_neg(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        inner = node.get("arg", A.empty())
        s = self._gen(inner, 0, "right")
        it = inner.get("type")
        need = False
        if self.prec(inner) < P_MUL:
            need = True
        if it == "neg":
            need = True
        if it == "num" and str(inner.get("value", "")).startswith("-"):
            need = True
        if need:
            s = "(" + s + ")"
        return "-" + s

    def _gen_binop(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        op = node.get("op", "pm")
        command = BINOP_TO_LATEX.get(op, "\\" + op)
        prec = P_MUL if op in ("div", "cdot", "times") else P_ADD
        left = node.get("left", A.empty())
        right = node.get("right", A.empty())
        ls = self._gen(left, 0, "left")
        rs = self._gen(right, 0, "right")
        if self.prec(left) < prec:
            ls = "(" + ls + ")"
        if self.prec(right) <= prec:
            rs = "(" + rs + ")"
        if op == "pmod":
            out = ls + " \\pmod{" + rs + "}"
        else:
            out = ls + " " + command + " " + rs
        if ctx > prec:
            return "(" + out + ")"
        return out

    def _gen_mul(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        args = node.get("args", [])
        if not args:
            return ""
        if self.explicit_times and node.get("op", "implicit") == "implicit":
            op = "cdot"
        else:
            op = node.get("op", "implicit")
        op_str = {"implicit": "", "cdot": "\\cdot", "times": "\\times"}.get(op, "")
        n = len(args)
        out = ""
        for i, a in enumerate(args):
            first = i == 0
            s = self._gen(a, 0, "left" if first else "right")
            force = False
            if self.prec(a) < P_MUL:
                force = True
            if not first:
                at = a.get("type")
                if at == "neg" or (at == "num" and str(a.get("value", "")).startswith("-")):
                    force = True
                if at in ("frac",) and a.get("kind") in ("slash", "bevel"):
                    force = True
                if at == "binop" and a.get("op") in ("div",):
                    force = True
                if at == "bigop" and i != n - 1:
                    force = True
                # an explicit operator before a negated factor needs no parens
                if op_str and at == "neg":
                    force = False
            if first and a.get("type") == "bigop" and n > 1:
                force = True
            if force:
                s = "(" + s + ")"
            if not out:
                out = s
            elif op_str:
                out = out + " " + op_str + " " + s
            else:
                out = self._join([out, s])
        if ctx > P_MUL:
            return "(" + out + ")"
        return out

    def _gen_frac(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        kind = node.get("kind", "frac")
        num = node.get("num", A.empty())
        den = node.get("den", A.empty())
        if kind in ("binom", "dbinom", "tbinom"):
            cmd = {"binom": "\\binom", "dbinom": "\\dbinom", "tbinom": "\\tbinom"}[kind]
            return cmd + "{" + self._gen(num, 0, "none") + "}{" + self._gen(den, 0, "none") + "}"
        if kind in ("slash", "bevel"):
            ns = self._gen(num, 0, "left")
            ds = self._gen(den, 0, "right")
            if self.prec(num) < P_MUL:
                ns = "(" + ns + ")"
            if self.prec(den) <= P_MUL:
                ds = "(" + ds + ")"
            out = ns + "/" + ds
            if ctx > P_MUL:
                return "(" + out + ")"
            return out
        cmd = "\\frac"
        if kind == "dfrac" or (self.display is True and kind == "frac"):
            cmd = "\\dfrac"
        elif kind == "tfrac" or (self.display is False and kind == "frac"):
            cmd = "\\tfrac"
        elif kind == "piece":
            cmd = "\\tfrac"
        return cmd + "{" + self._gen(num, 0, "none") + "}{" + self._gen(den, 0, "none") + "}"

    # -- scripts -----------------------------------------------------------
    @staticmethod
    def _script_atom(node: Dict[str, Any]) -> bool:
        t = node.get("type")
        if t == "num":
            return not str(node.get("value", "")).startswith("-")
        if t == "sym":
            name = node.get("name", "")
            return len(name) == 1 or name in A.GREEK_NAMES
        if t == "op":
            return True
        return False

    def _script(self, node: Dict[str, Any]) -> str:
        s = self._gen(node, 0, "none")
        if self.minimal_braces and self._script_atom(node):
            return s
        return "{" + s + "}"

    def _base_for_script(self, base: Dict[str, Any]) -> str:
        bt = base.get("type")
        if bt == "empty":
            return "{}"
        s = self._gen(base, 0, "left")
        if bt in ("power", "subscript", "subsup", "prescript", "prime", "factorial"):
            # parenthesise so that stacked scripts do not merge into one
            # script group when re-parsed
            return "(" + s + ")"
        if self.prec(base) < P_POWER or bt == "bigop":
            return "(" + s + ")"
        return s

    def _gen_power(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        base = self._base_for_script(node.get("base", A.empty()))
        exp = self._script(node.get("exp", A.empty()))
        out = base + "^" + exp
        if ctx > P_POWER:
            return "(" + out + ")"
        return out

    def _gen_subscript(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        base = self._base_for_script(node.get("base", A.empty()))
        sub = self._script(node.get("sub", A.empty()))
        out = base + "_" + sub
        if ctx > P_POWER:
            return "(" + out + ")"
        return out

    def _gen_subsup(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        base = self._base_for_script(node.get("base", A.empty()))
        sub = self._script(node.get("sub", A.empty()))
        sup = self._script(node.get("sup", A.empty()))
        out = base + "_" + sub + "^" + sup
        if ctx > P_POWER:
            return "(" + out + ")"
        return out

    def _gen_prescript(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        pre = "{}"
        if "pre_sub" in node:
            pre += "_" + self._script(node["pre_sub"])
        if "pre_sup" in node:
            pre += "^" + self._script(node["pre_sup"])
        base_node = node.get("base", A.empty())
        base = self._gen(base_node, 0, "right")
        if base_node.get("type") in ("prescript", "power", "subscript", "subsup", "prime", "factorial") \
                or self.prec(base_node) < P_POWER or base_node.get("type") == "bigop":
            base = "(" + base + ")"
        sep = " " if (_CTRL_WORD_END.search(pre) and base[:1].isalpha()) else ""
        out = pre + sep + base
        if ctx > P_POWER:
            return "(" + out + ")"
        return out

    def _gen_prime(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        base = self._base_for_script(node.get("base", A.empty()))
        marks = int(node.get("marks", 1))
        out = base + "'" * max(1, marks)
        if ctx > P_POWER:
            return "(" + out + ")"
        return out

    def _gen_factorial(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        base = node.get("base", A.empty())
        s = self._base_for_script(base)
        out = s + "!"
        if ctx > P_POWER:
            return "(" + out + ")"
        return out

    def _gen_sqrt(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        arg = node.get("arg", A.empty())
        inner = self._gen(arg, 0, "none")
        if "index" in node and node["index"] is not None:
            idx = self._gen(node["index"], 0, "none")
            return "\\sqrt[" + idx + "]{" + inner + "}"
        return "\\sqrt{" + inner + "}"

    # -- delimiters / matrices --------------------------------------------
    def _gen_delim(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        open_s = node.get("open", "(") or "."
        close_s = node.get("close", ")") or "."
        sized = bool(node.get("sized")) or self.autosize_delims
        body = self._gen(node.get("body", A.empty()), 0, "none")
        if sized:
            out = "\\left" + open_s + " " + body
            middles = node.get("middle", []) or []
            mdelims = node.get("middle_delims", []) or []
            for i, m in enumerate(middles):
                d = mdelims[i] if i < len(mdelims) else "|"
                out += " \\middle" + d + " " + self._gen(m, 0, "none")
            out += " \\right" + close_s
            return out
        out = open_s + body + close_s
        if _CTRL_WORD_END.search(open_s) and body and body[0].isalpha():
            out = open_s + " " + body + close_s
        return out

    def _gen_matrix(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        env = str(node.get("env", "matrix"))
        if not re.fullmatch(r"[A-Za-z]+\*?", env):
            env = "matrix"
        rows = node.get("rows", [])
        row_strs: List[str] = []
        for row in rows:
            cells = [self._gen(c, 0, "none") for c in row]
            row_strs.append(" & ".join(cells))
        body = " \\\\ ".join(row_strs)
        align = node.get("align")
        head = "\\begin{" + env + "}"
        if env in ("array", "alignat", "alignat*", "subarray") and align:
            head += "{" + str(align) + "}"
        return head + " " + body + " \\end{" + env + "}"

    # -- big operators -----------------------------------------------------
    def _gen_bigop(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        name = str(node.get("name", "sum"))
        if name in _BIGOP_COMMANDS:
            head = "\\" + name
        else:
            head = "\\operatorname{" + name + "}"
        limits = node.get("limits", "auto")
        if limits == "abovebelow":
            head += "\\limits"
        elif limits == "scripts":
            head += "\\nolimits"
        if "lower" in node and node["lower"] is not None:
            head += "_" + self._script(node["lower"])
        if "upper" in node and node["upper"] is not None:
            head += "^" + self._script(node["upper"])
        body = node.get("body")
        if body is not None and body.get("type") != "empty":
            bs = self._gen(body, 0, "right")
            # body of a bigop is a multiplicative term; additive/negated
            # bodies need parentheses so the following sign is not absorbed
            if self.prec(body) < P_MUL or body.get("type") == "neg" or (
                    body.get("type") == "num" and str(body.get("value", "")).startswith("-")):
                bs = "(" + bs + ")"
            head = head + " " + bs
        return head

    # -- accents / over / style -------------------------------------------
    def _gen_accent(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        name = node.get("name", "hat")
        cmd = ACCENT_CMD.get(name, "\\" + name)
        base = self._gen(node.get("base", A.empty()), 0, "none")
        out = cmd + "{" + base + "}"
        if "label" in node and node["label"] is not None:
            lab = self._gen(node["label"], 0, "none")
            if name == "overbrace":
                out += "^{" + lab + "}"
            elif name == "underbrace":
                out += "_{" + lab + "}"
            else:
                out += "^{" + lab + "}"
        return out

    def _gen_over(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        name = node.get("name", "overset")
        cmd = {"overset": "\\overset", "underset": "\\underset", "stackrel": "\\stackrel"}.get(name, "\\overset")
        label = self._gen(node.get("label", A.empty()), 0, "none")
        base = self._gen(node.get("base", A.empty()), 0, "none")
        return cmd + "{" + label + "}{" + base + "}"

    def _gen_style(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        sname = node.get("style", "boxed")
        body = self._gen(node.get("body", A.empty()), 0, "none")
        if sname == "color":
            return "\\textcolor{" + str(node.get("value", "black")) + "}{" + body + "}"
        if sname in FONT_TO_CMD:
            return FONT_TO_CMD[sname] + "{" + body + "}"
        cmd = STYLE_TO_LATEX.get(sname, "\\boxed")
        return cmd + "{" + body + "}"

    # -- relations / lists ------------------------------------------------
    def _gen_rel(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        ops = node.get("ops", [])
        args = node.get("args", [])
        if not args:
            return ""
        pieces: List[str] = []
        for a in args:
            pieces.append(self._gen(a, 0, "none"))
        out = ""
        for i, a in enumerate(args):
            s = pieces[i]
            if a.get("type") in ("rel",) or self.prec(a) < P_ADD:
                if a.get("type") != "empty":
                    s = "(" + s + ")"
            if i == 0:
                out = s
                continue
            op = ops[i - 1] if i - 1 < len(ops) else "="
            latex_op = REL_TO_LATEX.get(op, op)
            if out == "":
                out = latex_op + " " + s
            else:
                out = out + " " + latex_op + " " + s
        if ctx > P_REL:
            return "(" + out + ")"
        return out

    def _gen_list(self, node: Dict[str, Any], ctx: int, side: str) -> str:
        return ", ".join(self._gen(a, 0, "none") for a in node.get("args", []))


def to_latex(ast: Dict[str, Any], **options: Any) -> str:
    """Render ``ast`` to a LaTeX math string (without surrounding ``$``)."""
    return Generator(**options).generate(ast)


def to_latex_document(ast: Dict[str, Any], *, display: bool = True, **options: Any) -> str:
    """Render ``ast`` wrapped in ``$$...$$`` (display) or ``$...$`` (inline)."""
    body = to_latex(ast, **options)
    return ("$$" + body + "$$") if display else ("$" + body + "$")
