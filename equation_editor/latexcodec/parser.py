"""Recursive-descent LaTeX math parser producing the codec AST.

Design goals
------------
* **Fidelity**: fractions, roots, scripts, delimiters, matrices/arrays/cases,
  big operators, accents, over/under constructs, spacing, fonts, text and
  chemistry (``\\ce``) survive a parse -> generate round trip.
* **Robustness**: malformed input never raises; unknown commands become
  ``unknown`` nodes with their raw arguments, unmatched braces/delimiters are
  reported in ``warnings`` and auto-closed.
* **Safety**: no evaluation or code execution; bounded input size, nesting
  depth and macro expansion.

Public API::

    parse_latex(source, *, display=None, strict=False) -> ParseResult dict
    parse_latex_ast(source) -> AST dict
    expand_macros(tokens, warnings, max_depth=64) -> tokens
"""

from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from . import ast_nodes as A
from .tokenizer import (Token, tokenize, tokens_to_source, strip_math_delimiters,
                        TEXT_RAW_COMMANDS, FONT_RAW_COMMANDS, CHEM_RAW_COMMANDS)

MAX_DEPTH = 300

# Token key = (kind, value)
TokKey = Tuple[str, str]

REL_CMDS: Dict[str, str] = {k[1:]: v for k, v in A.RELATION_OPS.items() if k.startswith("\\")}
# a few aliases not in RELATION_OPS
REL_CMDS.setdefault("longrightarrow", "to")

MUL_CMDS = {"times": "times", "cdot": "cdot", "ast": "cdot"}

BINOP_CMDS = {
    "pm", "mp", "cup", "cap", "sqcup", "sqcap", "vee", "wedge", "land", "lor",
    "oplus", "ominus", "otimes", "oslash", "odot", "circ", "setminus", "wr",
    "diamond", "triangleleft", "triangleright", "bigtriangleup", "bigtriangledown",
    "bmod", "pmod", "amalg", "star", "bullet",
}

FRAC_CMDS = {
    "frac": "frac", "dfrac": "dfrac", "tfrac": "tfrac", "cfrac": "frac",
    "binom": "binom", "dbinom": "dbinom", "tbinom": "tbinom",
}

STYLE_ARG_CMDS = {
    "boxed": "boxed", "cancel": "cancel", "bcancel": "bcancel",
    "xcancel": "xcancel", "sout": "strike", "phantom": "phantom",
    "hphantom": "phantom", "vphantom": "phantom", "fbox": "boxed",
    "mathop": "mathop", "substack": "substack", "underset": "underset",
}

FONT_BY_CMD = {
    "mathrm": "rm", "mathit": "it", "mathbf": "bf", "mathbb": "bb",
    "mathcal": "cal", "mathscr": "cal", "mathsf": "sf", "mathtt": "tt",
    "mathfrak": "frak", "boldsymbol": "bf", "bm": "bf", "mathnormal": None,
}

TEXT_CMDS = {
    "text": None, "textrm": "rm", "textbf": "bf", "textit": "it",
    "textsf": "sf", "texttt": "tt", "textnormal": None, "mbox": None,
    "hbox": None,
}

BIGOP_PARSE = {
    "sum", "prod", "coprod", "int", "oint", "iint", "iiint", "iiiint",
    "idotsint", "bigcup", "bigcap", "bigvee", "bigwedge", "bigoplus",
    "bigotimes", "bigodot", "biguplus", "bigsqcup", "lim", "limsup",
    "liminf", "max", "min", "sup", "inf",
}
OP_PARSE = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "arccot", "arcsec", "arccsc", "sinh", "cosh", "tanh", "coth", "sech",
    "csch", "arsinh", "arcosh", "artanh", "log", "ln", "lg", "exp", "det",
    "gcd", "Pr", "arg", "ker", "dim", "hom", "deg", "sgn", "tr", "diag",
    "rank", "Res", "mod",
}

# Delimiters -----------------------------------------------------------------
DELIM_TOKEN_MAP = {
    ("char", "("): "(",
    ("char", ")"): ")",
    ("char", "["): "[",
    ("char", "]"): "]",
    ("char", "|"): "|",
    ("char", "."): ".",
    ("cmdsym", "{"): "\\{",
    ("cmdsym", "}"): "\\}",
    ("cmdsym", "|"): "\\|",
    ("cmd", "langle"): "\\langle",
    ("cmd", "rangle"): "\\rangle",
    ("cmd", "lfloor"): "\\lfloor",
    ("cmd", "rfloor"): "\\rfloor",
    ("cmd", "lceil"): "\\lceil",
    ("cmd", "rceil"): "\\rceil",
    ("cmd", "lvert"): "|",
    ("cmd", "rvert"): "|",
    ("cmd", "lVert"): "\\|",
    ("cmd", "rVert"): "\\|",
    ("cmd", "vert"): "|",
    ("cmd", "Vert"): "\\|",
    ("cmd", "lbrace"): "\\{",
    ("cmd", "rbrace"): "\\}",
}

OPEN_TO_CLOSE = {
    "(": ")", "[": "]", "\\{": "\\}", "|": "|", "\\|": "\\|",
    "\\langle": "\\rangle", "\\lfloor": "\\rfloor", "\\lceil": "\\rceil",
    "\\lvert": "|", "\\lVert": "\\|",
}
CLOSERS = set(OPEN_TO_CLOSE.values()) | {".", "\\}", "\\rangle", "\\rfloor", "\\rceil", "\\rvert", "\\rVert"}
CLOSE_TOKEN_KEY = {
    ")": ("char", ")"), "]": ("char", "]"), "|": ("char", "|"),
    "\\}": ("cmdsym", "}"), "\\|": ("cmdsym", "|"),
    "\\rangle": ("cmd", "rangle"), "\\rfloor": ("cmd", "rfloor"),
    "\\rceil": ("cmd", "rceil"), "\\rvert": ("cmd", "rvert"),
    "\\rVert": ("cmd", "rVert"),
}
# similarly for openers that are commands (used to detect matching close token)
OPEN_TOKEN_KEY = {
    "(": ("char", "("), "[": ("char", "["), "|": ("char", "|"),
    "\\{": ("cmdsym", "{"), "\\|": ("cmdsym", "|"),
    "\\langle": ("cmd", "langle"), "\\lfloor": ("cmd", "lfloor"),
    "\\lceil": ("cmd", "lceil"), "\\lvert": ("cmd", "lvert"),
    "\\lVert": ("cmd", "lVert"),
}

ENV_DELIMS = {
    "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": ("\\{", "\\}"),
    "vmatrix": ("|", "|"), "Vmatrix": ("\\|", "\\|"),
    "matrix": (None, None), "smallmatrix": (None, None),
    "array": (None, None), "cases": ("\\{", None), "dcases": ("\\{", None),
    "rcases": (None, "\\}"), "aligned": (None, None), "align": (None, None),
    "align*": (None, None), "alignat": (None, None), "alignat*": (None, None),
    "gather": (None, None), "gather*": (None, None), "gathered": (None, None),
    "split": (None, None), "eqnarray": (None, None), "eqnarray*": (None, None),
    "multline": (None, None), "multline*": (None, None), "subarray": (None, None),
}


class LatexParseError(ValueError):
    def __init__(self, message: str, warnings: Optional[List[str]] = None):
        super().__init__(message)
        self.warnings = warnings or []


# ---------------------------------------------------------------------------
# Macro expansion
# ---------------------------------------------------------------------------


def _is_brace(tok: Token, kind: str) -> bool:
    return tok.kind == kind


def _read_group_tokens(tokens: List[Token], i: int) -> Tuple[Optional[List[Token]], int]:
    """Read a ``{...}`` group starting at tokens[i] (skipping nothing)."""
    if i >= len(tokens) or tokens[i].kind != "lbrace":
        return None, i
    depth = 0
    j = i
    inner: List[Token] = []
    while j < len(tokens):
        t = tokens[j]
        if t.kind == "lbrace":
            depth += 1
            if depth > 1:
                inner.append(t)
        elif t.kind == "rbrace":
            depth -= 1
            if depth == 0:
                return inner, j + 1
            inner.append(t)
        elif t.kind == "eof":
            return inner, j
        else:
            inner.append(t)
        j += 1
    return inner, j


def _read_bracket_tokens(tokens: List[Token], i: int) -> Tuple[Optional[List[Token]], int]:
    if i >= len(tokens) or tokens[i].kind != "char" or tokens[i].value != "[":
        return None, i
    depth = 0
    j = i + 1
    inner: List[Token] = []
    brace = 0
    while j < len(tokens):
        t = tokens[j]
        if t.kind == "lbrace":
            brace += 1
        elif t.kind == "rbrace":
            brace -= 1
        elif t.kind == "char" and t.value == "[" and brace == 0:
            depth += 1
        elif t.kind == "char" and t.value == "]" and brace == 0:
            if depth == 0:
                return inner, j + 1
            depth -= 1
        elif t.kind == "eof":
            return inner, j
        inner.append(t)
        j += 1
    return inner, j


def _substitute(body: List[Token], args: List[List[Token]], limit: int = 20000) -> List[Token]:
    out: List[Token] = []
    i = 0
    while i < len(body) and len(out) < limit:
        t = body[i]
        if t.kind == "hash" and i + 1 < len(body) and body[i + 1].kind == "number":
            try:
                n = int(body[i + 1].value)
            except ValueError:
                n = 0
            if 1 <= n <= len(args):
                out.extend(args[n - 1])
                i += 2
                continue
        out.append(t)
        i += 1
    return out


def expand_macros(tokens: List[Token], warnings: List[str], *, max_depth: int = 64,
                  max_tokens: int = 200_000) -> List[Token]:
    """Expand simple ``\\newcommand`` / ``\\def`` macros in a token list."""
    macros: Dict[str, Tuple[int, Optional[List[Token]], List[Token]]] = {}
    out: List[Token] = []
    i = 0
    pending: List[Tuple[int, List[Token]]] = []  # (depth, tokens)
    expanded_count = 0

    def emit(toks: List[Token], depth: int) -> None:
        nonlocal expanded_count
        for t in toks:
            if len(out) >= max_tokens:
                warnings.append("macro expansion token limit reached; remaining tokens dropped")
                out.append(Token("cmd", "MacroExpansionTokenLimit", t.pos))
                return
            if t.kind == "eof":
                continue
            if t.kind == "cmd" and t.value in macros and depth < max_depth:
                nargs, default, body = macros[t.value]
                # Parse arguments from the remaining stream: we need lookahead on
                # the token list currently being expanded; handled by caller loop.
                # Here we only push a marker; actual expansion happens in process().
                out.append(t)
            else:
                out.append(t)

    # Simpler iterative processor that can consume arguments across the stream.
    def process(toks: List[Token], depth: int) -> None:
        nonlocal expanded_count
        j = 0
        while j < len(toks):
            t = toks[j]
            if t.kind == "eof":
                j += 1
                continue
            if len(out) >= max_tokens:
                warnings.append("macro expansion token limit reached; remaining tokens dropped")
                out.append(Token("cmd", "MacroExpansionTokenLimit", t.pos))
                return
            if t.kind == "cmd" and t.value in ("newcommand", "renewcommand", "providecommand"):
                k = j + 1
                if k < len(toks) and toks[k].kind == "char" and toks[k].value == "*":
                    k += 1
                name_toks, k2 = _read_group_tokens(toks, k)
                if name_toks is None or not name_toks:
                    warnings.append("malformed \\newcommand definition ignored")
                    j = max(k2, j + 1)
                    continue
                name_tok = name_toks[0]
                if name_tok.kind != "cmd":
                    warnings.append("\\newcommand name must be a command")
                    j = k2
                    continue
                k = k2
                nargs = 0
                opt, k3 = _read_bracket_tokens(toks, k)
                if opt is not None:
                    try:
                        nargs = int(tokens_to_source(opt).strip() or "0")
                    except ValueError:
                        nargs = 0
                    k = k3
                default = None
                opt2, k4 = _read_bracket_tokens(toks, k)
                if opt2 is not None:
                    default = opt2
                    k = k4
                body, k5 = _read_group_tokens(toks, k)
                if body is None:
                    warnings.append(f"\\newcommand{{{name_tok.value}}} without body ignored")
                    j = max(k, j + 1)
                    continue
                macros[name_tok.value] = (nargs, default, body)
                j = k5
                continue
            if t.kind == "cmd" and t.value == "def":
                k = j + 1
                if k < len(toks) and toks[k].kind == "cmd":
                    name = toks[k].value
                    k += 1
                    nargs = 0
                    while k + 1 < len(toks) and toks[k].kind == "hash" and toks[k + 1].kind == "number":
                        nargs += 1
                        k += 2
                    body, k2 = _read_group_tokens(toks, k)
                    if body is not None:
                        macros[name] = (nargs, None, body)
                        j = k2
                        continue
                warnings.append("malformed \\def ignored")
                j += 1
                continue
            if t.kind == "cmd" and t.value in macros:
                if depth >= max_depth:
                    warnings.append("macro expansion depth limit reached")
                    out.append(Token("cmd", "MacroExpansionTooDeep", t.pos))
                    return
                nargs, default, body = macros[t.value]
                k = j + 1
                args: List[List[Token]] = []
                ok = True
                if default is not None and nargs >= 1:
                    if k < len(toks) and toks[k].kind == "char" and toks[k].value == "[":
                        opt, k2 = _read_bracket_tokens(toks, k)
                        args.append(opt or [])
                        k = k2
                    else:
                        args.append(default)
                    remaining = nargs - 1
                else:
                    remaining = nargs
                for a in range(remaining):
                    if k < len(toks) and toks[k].kind == "lbrace":
                        grp, k2 = _read_group_tokens(toks, k)
                        args.append(grp or [])
                        k = k2
                    elif k < len(toks) and toks[k].kind not in ("rbrace", "eof"):
                        args.append([toks[k]])
                        k += 1
                    elif default is not None and a == remaining - 1 and nargs >= 1 and not args:
                        args.append(default)
                    else:
                        ok = False
                        break
                if not ok:
                    warnings.append(f"macro \\{t.value} called with too few arguments")
                    out.append(t)
                    j += 1
                    continue
                subst = _substitute(body, args)
                expanded_count += 1
                if expanded_count > 5000:
                    warnings.append("macro expansion count limit reached")
                    out.append(Token("cmd", "MacroExpansionLimit", t.pos))
                    return
                process(subst, depth + 1)
                j = k
                continue
            out.append(t)
            j += 1

    process(tokens, 0)
    out.append(Token("eof", "", tokens[-1].pos if tokens else 0))
    return out


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def _delim_from_token(tok: Token) -> Optional[str]:
    return DELIM_TOKEN_MAP.get((tok.kind, tok.value))


def _is_rel_token(tok: Token) -> Optional[str]:
    if tok.kind == "char" and tok.value in ("=", "<", ">", ":"):
        return tok.value
    if tok.kind == "cmd" and tok.value in REL_CMDS:
        return REL_CMDS[tok.value]
    if tok.kind == "cmdsym" and tok.value == "|":
        return None
    return None


class Parser:
    def __init__(self, tokens: List[Token], warnings: Optional[List[str]] = None,
                 *, max_depth: int = MAX_DEPTH):
        self.tokens = tokens
        self.pos = 0
        self.warnings: List[str] = warnings if warnings is not None else []
        self.max_depth = max_depth
        self.depth = 0

    # -- token helpers -----------------------------------------------------
    def peek(self, k: int = 0) -> Token:
        idx = self.pos + k
        if idx >= len(self.tokens):
            return self.tokens[-1] if self.tokens else Token("eof", "", 0)
        return self.tokens[idx]

    def next(self) -> Token:
        t = self.peek()
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        elif self.pos < len(self.tokens):
            self.pos += 1
        return t

    def at_eof(self) -> bool:
        return self.peek().kind == "eof"

    def warn(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)

    def _skip_transparent(self) -> None:
        while True:
            t = self.peek()
            if t.kind in ("displaystyle", "stylehint"):
                self.next()
                continue
            if t.kind == "cmd" and t.value in ("limits", "nolimits"):
                # only meaningful directly after an operator; skip elsewhere
                self.next()
                continue
            break

    def _at_stop(self, stop: FrozenSet[TokKey]) -> bool:
        t = self.peek()
        if t.kind == "eof":
            return True
        if t.kind in ("rbrace", "amp", "rowbreak"):
            return True
        if t.kind == "cmd" and t.value in ("right", "end", "middle"):
            return True
        if (t.kind, t.value) in stop:
            return True
        # sized closing delimiter, e.g. \big)
        if t.kind == "sizer":
            t2 = self.peek(1)
            if (t2.kind, t2.value) in stop:
                return True
            if t2.kind == "eof":
                return True
        return False

    def _can_start_factor(self, tok: Optional[Token] = None) -> bool:
        t = tok if tok is not None else self.peek()
        k = t.kind
        if k in ("letter", "number", "lbrace", "space", "fracchar", "sizer"):
            return True
        if k == "cmdsym":
            return t.value in ("{", "|", "%", "$", "&", "#", "_")
        if k == "char":
            return t.value in ("(", "[", "|")
        if k == "cmd":
            v = t.value
            if v in REL_CMDS or v in MUL_CMDS or v in BINOP_CMDS:
                return False
            if v in ("right", "end", "middle", "limits", "nolimits", "newcommand",
                     "renewcommand", "providecommand", "def"):
                return False
            return True
        return False

    def _can_start_expr(self) -> bool:
        self._skip_transparent()
        t = self.peek()
        if t.kind == "char" and t.value in ("+", "-"):
            return self._can_start_factor(self.peek(1)) or (
                self.peek(1).kind == "char" and self.peek(1).value in ("+", "-"))
        return self._can_start_factor(t)

    # -- entry points ------------------------------------------------------
    def parse_document(self) -> Dict[str, Any]:
        self._skip_transparent()
        if self.at_eof():
            return A.empty()
        node = self.parse_list_expr(frozenset())
        extras: List[Dict[str, Any]] = []
        while not self.at_eof():
            t = self.peek()
            if t.kind in ("rbrace",) or (t.kind == "char" and t.value in (")", "]")):
                self.warn(f"unexpected {t.value!r} at position {t.pos} ignored")
                self.next()
                continue
            if t.kind == "cmd" and t.value in ("right", "end", "middle"):
                self.warn(f"unexpected \\{t.value} at position {t.pos} ignored")
                self.next()
                d = _delim_from_token(self.peek())
                if d is not None and not self.at_eof():
                    self.next()
                continue
            if t.kind == "amp" or t.kind == "rowbreak":
                self.warn(f"misplaced alignment/row token {t.value!r} ignored")
                self.next()
                continue
            # try to parse more math (e.g. after a stray closer)
            before = self.pos
            try:
                extra = self.parse_list_expr(frozenset())
                if extra.get("type") != "empty":
                    extras.append(extra)
            except Exception as exc:  # pragma: no cover - defensive
                self.warn(f"parser recovered from: {exc}")
                self.next()
            if self.pos == before:
                self.next()
        if extras:
            node = A.lst(node, *extras)
        return node

    def parse_list_expr(self, stop: FrozenSet[TokKey], *, leading_ok: bool = False) -> Dict[str, Any]:
        self._skip_transparent()
        if self._at_stop(stop):
            return A.empty()
        first = self.parse_expr(stop, leading_ok=leading_ok)
        items = [first]
        while True:
            self._skip_transparent()
            t = self.peek()
            if t.kind == "char" and t.value in (",", ";"):
                self.next()
                if self._at_stop(stop):
                    items.append(A.empty())
                    break
                items.append(self.parse_expr(stop))
            else:
                break
        if len(items) == 1:
            return items[0]
        return A.lst(*items)

    def parse_expr(self, stop: FrozenSet[TokKey], *, leading_ok: bool = False) -> Dict[str, Any]:
        self.depth += 1
        if self.depth > self.max_depth:
            self.depth -= 1
            t = self.peek()
            self.warn("maximum nesting depth exceeded; input truncated")
            return A.error(tokens_to_source([t]), "maximum nesting depth exceeded")
        try:
            # Alignment cells may begin with a relation, e.g. "&= b + c".
            self._skip_transparent()
            lead_op = _is_rel_token(self.peek()) if leading_ok else None
            if lead_op is not None and not self._at_stop(stop):
                t_lead = self.next()
                if self._at_stop(stop) or not self._can_start_expr():
                    self.warn(f"missing right-hand side after relation {t_lead.value!r}")
                    return A.rel([lead_op], [A.empty(), A.error(t_lead.value, "missing operand")])
                rhs = self.parse_additive(stop)
                ops_l: List[str] = [lead_op]
                args_l: List[Dict[str, Any]] = [A.empty(), rhs]
                while True:
                    self._skip_transparent()
                    t2 = self.peek()
                    if self._at_stop(stop):
                        break
                    op2 = _is_rel_token(t2)
                    if op2 is None or t2.kind == "char" and t2.value == ":":
                        break
                    self.next()
                    if self._at_stop(stop) or not self._can_start_expr():
                        self.warn(f"missing right-hand side after relation {t2.value!r}")
                        args_l.append(A.error(t2.value, "missing operand"))
                        ops_l.append(op2)
                        break
                    args_l.append(self.parse_additive(stop))
                    ops_l.append(op2)
                return A.rel(ops_l, args_l)
            left = self.parse_additive(stop)
            ops: List[str] = []
            args: List[Dict[str, Any]] = [left]
            while True:
                self._skip_transparent()
                t = self.peek()
                if self._at_stop(stop):
                    break
                op = _is_rel_token(t)
                if op is None:
                    break
                self.next()
                if self._at_stop(stop) or not self._can_start_expr():
                    self.warn(f"missing right-hand side after relation {t.value!r}")
                    args.append(A.error(t.value, "missing operand"))
                    ops.append(op)
                    break
                right = self.parse_additive(stop)
                ops.append(op)
                args.append(right)
            if ops:
                return A.rel(ops, args)
            return left
        finally:
            self.depth -= 1

    def parse_additive(self, stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        self._skip_transparent()
        left = self.parse_multiplicative(stop)
        while True:
            self._skip_transparent()
            if self._at_stop(stop):
                break
            t = self.peek()
            if t.kind == "char" and t.value in ("+", "-"):
                self.next()
                if not self._can_start_expr():
                    self.warn(f"missing operand after {t.value!r}")
                    right = A.error(t.value, "missing operand")
                else:
                    right = self.parse_multiplicative(stop)
                if t.value == "+":
                    left = A.add(left, right)
                else:
                    left = A.minus(left, right)
                continue
            if t.kind == "cmd" and t.value in BINOP_CMDS:
                self.next()
                if not self._can_start_expr():
                    self.warn(f"missing operand after \\{t.value}")
                    right = A.error("\\" + t.value, "missing operand")
                else:
                    right = self.parse_multiplicative(stop)
                left = A.binop(t.value, left, right)
                continue
            break
        return left

    def parse_multiplicative(self, stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        self._skip_transparent()
        left = self.parse_unary(stop)
        while True:
            self._skip_transparent()
            if self._at_stop(stop):
                break
            t = self.peek()
            if t.kind == "char" and t.value == "*":
                self.next()
                right = self._parse_required_factor(stop, "*")
                left = A.mul(left, right, op="cdot")
                continue
            if t.kind == "char" and t.value == "/":
                self.next()
                right = self._parse_required_factor(stop, "/")
                left = A.frac(left, right, kind="slash")
                continue
            if t.kind == "cmd" and t.value in MUL_CMDS:
                self.next()
                right = self._parse_required_factor(stop, "\\" + t.value)
                left = A.mul(left, right, op=MUL_CMDS[t.value])
                continue
            if t.kind == "cmd" and t.value == "div":
                self.next()
                right = self._parse_required_factor(stop, "\\div")
                left = A.binop("div", left, right)
                continue
            if self._can_start_factor(t):
                right = self.parse_power(stop)
                lt = left.get("type")
                if lt == "bigop":
                    if left.get("body") is None or left.get("body", {}).get("type") == "empty":
                        left = dict(left)
                        left["body"] = right
                    else:
                        left = dict(left)
                        left["body"] = A.mul(left["body"], right, op="implicit")
                    continue
                if lt in ("subscript", "subsup", "power") and left.get("base", {}).get("type") == "empty":
                    pre: Dict[str, Any] = {"type": "prescript", "base": right}
                    if lt == "subscript":
                        pre["pre_sub"] = left["sub"]
                    elif lt == "power":
                        pre["pre_sup"] = left["exp"]
                    else:
                        pre["pre_sub"] = left["sub"]
                        pre["pre_sup"] = left["sup"]
                    left = pre
                else:
                    left = A.mul(left, right, op="implicit")
                continue
            break
        return left

    def _parse_required_factor(self, stop: FrozenSet[TokKey], what: str) -> Dict[str, Any]:
        self._skip_transparent()
        t = self.peek()
        if t.kind == "char" and t.value in ("+", "-"):
            return self.parse_unary(stop)
        if not self._can_start_factor(t):
            self.warn(f"missing operand after {what!r}")
            return A.error(what, "missing operand")
        return self.parse_unary(stop)

    def parse_unary(self, stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        self._skip_transparent()
        t = self.peek()
        if t.kind == "char" and t.value == "-":
            self.next()
            if not self._can_start_expr():
                self.warn("missing operand after unary minus")
                return A.error("-", "missing operand")
            return A.neg(self.parse_unary(stop))
        if t.kind == "char" and t.value == "+":
            self.next()
            return self.parse_unary(stop)
        return self.parse_power(stop)

    def parse_power(self, stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        node = self.parse_primary(stop)
        node = self.parse_postfix(node, stop)
        # Prescript / isotope notation: {}_6^{14}C, {}^2 x, ...
        nt = node.get("type")
        if nt in ("subscript", "subsup", "power") and node.get("base", {}).get("type") == "empty" \
                and not self._at_stop(stop) and self._can_start_factor(self.peek()):
            base = self.parse_power(stop)
            pre: Dict[str, Any] = {"type": "prescript", "base": base}
            if nt == "subscript":
                pre["pre_sub"] = node["sub"]
            elif nt == "power":
                pre["pre_sup"] = node["exp"]
            else:
                pre["pre_sub"] = node["sub"]
                pre["pre_sup"] = node["sup"]
            return pre
        return node

    def parse_postfix(self, node: Dict[str, Any], stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        while True:
            self._skip_transparent()
            t = self.peek()
            if t.kind == "sup":
                self.next()
                exp = self.parse_script_arg(stop, "^")
                node = self._attach_sup(node, exp)
                continue
            if t.kind == "sub":
                self.next()
                sub = self.parse_script_arg(stop, "_")
                node = self._attach_sub(node, sub)
                continue
            if t.kind == "prime":
                self.next()
                try:
                    marks = int(t.value)
                except ValueError:
                    marks = 1
                if node.get("type") == "prime":
                    node = dict(node)
                    node["marks"] = node.get("marks", 1) + marks
                else:
                    node = {"type": "prime", "base": node, "marks": marks}
                continue
            if t.kind == "char" and t.value == "!":
                self.next()
                node = {"type": "factorial", "base": node}
                continue
            if t.kind in ("limits", "nolimits"):
                self.next()
                if node.get("type") == "bigop":
                    node = dict(node)
                    node["limits"] = "abovebelow" if t.value == "limits" else "scripts"
                continue
            break
        return node

    def _attach_sup(self, node: Dict[str, Any], exp: Dict[str, Any]) -> Dict[str, Any]:
        t = node.get("type")
        if t == "accent" and node.get("name") in ("overbrace", "underbrace") and "label" not in node:
            out = dict(node)
            out["label"] = exp
            return out
        if t == "bigop":
            out = dict(node)
            out["upper"] = exp
            return out
        if t == "power":
            self.warn("double superscript; nesting powers")
            return A.power(node, exp)
        if t == "subscript":
            return A.subsup(node["base"], node["sub"], exp)
        if t == "subsup":
            self.warn("double superscript; replacing previous superscript")
            return A.subsup(node["base"], node["sub"], exp)
        return A.power(node, exp)

    def _attach_sub(self, node: Dict[str, Any], sub: Dict[str, Any]) -> Dict[str, Any]:
        t = node.get("type")
        if t == "accent" and node.get("name") in ("overbrace", "underbrace") and "label" not in node:
            out = dict(node)
            out["label"] = sub
            return out
        if t == "bigop":
            out = dict(node)
            out["lower"] = sub
            return out
        if t == "power":
            return A.subsup(node["base"], sub, node["exp"])
        if t == "subscript":
            self.warn("double subscript; nesting subscripts")
            return A.subscript(node, sub)
        if t == "subsup":
            self.warn("double subscript; replacing previous subscript")
            return A.subsup(node["base"], sub, node["sup"])
        return A.subscript(node, sub)

    def parse_script_arg(self, stop: FrozenSet[TokKey], marker: str) -> Dict[str, Any]:
        self._skip_transparent()
        t = self.peek()
        if t.kind == "lbrace":
            self.next()
            node = self.parse_list_expr(frozenset({("rbrace", "}")}))
            if self.peek().kind == "rbrace":
                self.next()
            else:
                self.warn("unclosed brace in script argument")
            return node
        if t.kind == "eof" or self._at_stop(stop):
            self.warn(f"missing argument after {marker!r}")
            return A.error(marker, "missing script argument")
        if t.kind == "cmd" and t.value not in ("right", "end", "middle", "limits", "nolimits"):
            return self.parse_primary(stop)
        if self._can_start_factor(t) or (t.kind == "char" and t.value in ("+", "-")):
            if t.kind == "char" and t.value in ("+", "-"):
                self.next()
                inner = self.parse_script_arg(stop, marker)
                return A.neg(inner) if t.value == "-" else inner
            return self.parse_primary(stop)
        self.next()
        self.warn(f"unexpected token {t.value!r} in script argument")
        return A.error(t.value, "invalid script argument")

    def parse_primary(self, stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        self._skip_transparent()
        t = self.peek()
        k = t.kind
        if k == "eof":
            self.warn("unexpected end of input")
            return A.empty()
        if k == "letter":
            self.next()
            return A.sym(t.value)
        if k == "number":
            self.next()
            return A.num(t.value)
        if k == "fracchar":
            self.next()
            a, b = t.value.split("/")
            return A.frac(A.num(a), A.num(b), kind="piece")
        if k == "lbrace":
            self.next()
            node = self.parse_list_expr(frozenset({("rbrace", "}")}))
            if self.peek().kind == "rbrace":
                self.next()
            else:
                self.warn("unclosed brace group")
            return node
        if k == "space":
            self.next()
            return A.space(t.value)
        if k == "sizer":
            self.next()
            return self._parse_plain_delim(sized=True)
        if k == "char":
            if t.value in ("(", "[", "|"):
                return self._parse_plain_delim(sized=False)
            if t.value in (")", "]", "}"):
                self.next()
                self.warn(f"unexpected closing {t.value!r} at position {t.pos}")
                return A.error(t.value, "unexpected closing delimiter")
            if t.value in (",", ";"):
                self.next()
                self.warn(f"unexpected separator {t.value!r}")
                return A.error(t.value, "unexpected separator")
            if t.value == "!":
                self.next()
                self.warn("unexpected '!' without operand")
                return A.error("!", "unexpected factorial")
            if t.value in ("=", "<", ">", ":"):
                self.next()
                return A.sym(t.value)
            self.next()
            self.warn(f"unexpected character {t.value!r} at position {t.pos}")
            return A.error(t.value, "unexpected character")
        if k == "cmdsym":
            v = t.value
            if v == "{":
                return self._parse_plain_delim(sized=False)
            if v == "}":
                self.next()
                self.warn("unexpected \\}")
                return A.error("\\}", "unexpected closing delimiter")
            if v == "|":
                return self._parse_plain_delim(sized=False)
            if v in ("%", "$", "&", "#", "_"):
                self.next()
                return A.sym(v)
            self.next()
            return A.sym(v)
        if k == "cmd":
            return self._parse_command(stop)
        if k in ("sup", "sub"):
            self.next()
            self.warn(f"misplaced {t.value!r}")
            return A.error(t.value, "misplaced script")
        if k == "prime":
            self.next()
            self.warn("misplaced prime")
            return A.error("'", "misplaced prime")
        self.next()
        self.warn(f"unexpected token {t.value!r}")
        return A.error(t.value, "unexpected token")

    # -- command dispatch --------------------------------------------------
    def _parse_command(self, stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        t = self.next()
        name = t.value
        if name in FRAC_CMDS:
            kind = FRAC_CMDS[name]
            a = self.parse_required_arg(name)
            b = self.parse_required_arg(name)
            return A.frac(a, b, kind=kind)
        if name == "sqrt":
            index = None
            if self.peek().kind == "char" and self.peek().value == "[":
                self.next()
                index = self.parse_list_expr(frozenset({("char", "]")}))
                if self.peek().kind == "char" and self.peek().value == "]":
                    self.next()
                else:
                    self.warn("unclosed optional argument to \\sqrt")
            arg = self.parse_required_arg("sqrt")
            return A.sqrt(arg, index)
        if name == "left":
            return self._parse_left_right()
        if name == "right":
            self.warn("unmatched \\right")
            return A.error("\\right", "unmatched \\right")
        if name == "middle":
            self.warn("unmatched \\middle")
            return A.error("\\middle", "unmatched \\middle")
        if name == "begin":
            raw = self._expect_rawarg("begin")
            return self._parse_env(raw.strip())
        if name == "end":
            raw = self._expect_rawarg("end")
            self.warn(f"unmatched \\end{{{raw}}}")
            return A.error("\\end{" + raw + "}", "unmatched \\end")
        if name in A.ACCENTS:
            base = self.parse_required_arg(name)
            if name in ("stackrel", "overset"):
                pass
            return A.accent(name, base)
        if name in ("overset", "stackrel"):
            label = self.parse_required_arg(name)
            base = self.parse_required_arg(name)
            return A.over(name, base, label)
        if name == "underset":
            label = self.parse_required_arg(name)
            base = self.parse_required_arg(name)
            return A.over("underset", base, label)
        if name in ("boxed", "cancel", "bcancel", "xcancel", "sout", "phantom",
                    "hphantom", "vphantom", "fbox", "mathop"):
            body = self.parse_required_arg(name)
            return A.style(name if name not in ("fbox", "mathop") else
                           ("boxed" if name == "fbox" else "mathop"), body)
        if name == "substack":
            # \substack{a \\ b}: represent as a small matrix with one column
            raw = self._expect_rawarg("substack")
            sub_tokens, w = tokenize(raw)
            self.warnings.extend(w)
            sub_parser = Parser(expand_macros(sub_tokens, self.warnings), self.warnings)
            node = sub_parser.parse_list_expr(frozenset())
            return A.style("substack", node)
        if name in ("color", "textcolor"):
            color = self._expect_rawarg(name)
            body = self.parse_required_arg(name)
            return A.style("color", body, value=color.strip())
        if name in TEXT_CMDS:
            raw = self._expect_rawarg(name)
            font = TEXT_CMDS[name]
            node: Dict[str, Any] = {"type": "text", "text": raw}
            if font:
                node["font"] = font
            return node
        if name in ("operatorname", "operatorname*"):
            raw = self._expect_rawarg(name)
            return A.op(raw.strip())
        if name in FONT_BY_CMD:
            raw = self._expect_rawarg(name)
            return self._apply_font(raw, FONT_BY_CMD[name])
        if name == "ce":
            raw = self._expect_rawarg("ce")
            return self._make_chem(raw, mode="ce")
        if name == "pu":
            raw = self._expect_rawarg("pu")
            return self._make_chem(raw, mode="pu")
        if name in ("hspace", "kern", "mkern"):
            raw = self._expect_rawarg(name)
            return A.space("custom", em=raw.strip())
        if name == "rule":
            a = self._expect_rawarg("rule")
            b = self._expect_rawarg("rule")
            return A.unknown("\\rule", [a, b])
        if name in BIGOP_PARSE:
            return self._parse_bigop(name, stop)
        if name in OP_PARSE:
            return A.op(name)
        if name in A.GREEK_NAMES:
            return A.sym(name, kind="greek")
        if name in SYMBOL_CMDS_SET:
            delim = self._delimiter_command_open(name)
            if delim is not None:
                return self._finish_plain_delim(delim, sized=False)
            canonical = A.SYMBOL_COMMANDS["\\" + name]
            kind = "greek" if canonical in A.GREEK_NAMES else (
                "const" if canonical in ("infty", "emptyset", "partial", "nabla",
                                         "aleph", "hbar", "ell", "Re", "Im", "wp")
                else "ident")
            return A.sym(canonical, kind=kind)
        if name in ("langle", "lfloor", "lceil", "lvert", "lVert", "vert", "Vert"):
            return self._parse_plain_delim(sized=False)
        if name in ("rangle", "rfloor", "rceil", "rvert", "rVert"):
            self.warn(f"unexpected closing delimiter \\{name}")
            self.next()
            return A.error("\\" + name, "unexpected closing delimiter")
        if name == "not":
            # try to merge \not with a following relation command/char
            nxt = self.peek()
            combined = None
            if nxt.kind == "char" and nxt.value == "=":
                combined = ("!=", "\\neq")
            elif nxt.kind == "cmd" and nxt.value in ("in", "subset", "equiv", "sim", "parallel", "mid"):
                combined = None  # notin etc. handled by symbol map
            if combined is not None:
                self.next()
                return A.sym(combined[1], kind="ident")
            return A.unknown("\\not", [])
        if name in ("newcommand", "renewcommand", "providecommand", "def", "DeclareMathOperator"):
            self.warn(f"unexpanded \\{name} ignored")
            # skip following groups best-effort
            while self.peek().kind == "lbrace":
                _grp, self.pos = _read_group_tokens(self.tokens, self.pos)
            return A.empty()
        # unknown command: capture raw brace/bracket groups as arguments
        args: List[str] = []
        while True:
            nt = self.peek()
            if nt.kind == "lbrace":
                grp, newpos = _read_group_tokens(self.tokens, self.pos)
                if grp is None:
                    break
                args.append(tokens_to_source(grp))
                self.pos = newpos
            elif nt.kind == "char" and nt.value == "[":
                opt, newpos = _read_bracket_tokens(self.tokens, self.pos)
                if opt is None:
                    break
                args.append("[" + tokens_to_source(opt) + "]")
                self.pos = newpos
            else:
                break
            if len(args) >= 8:
                break
        self.warn(f"unknown command \\{name} at position {t.pos}")
        return A.unknown("\\" + name, args)

    def _apply_font(self, raw: str, font: Optional[str]) -> Dict[str, Any]:
        s = raw.strip()
        if font is None:
            font = "it"
        if re.fullmatch(r"[A-Za-z]+", s):
            return A.sym(s, font=font)
        sub_tokens, w = tokenize(raw)
        self.warnings.extend(w)
        sub_tokens = expand_macros(sub_tokens, self.warnings)
        sub_parser = Parser(sub_tokens, self.warnings)
        node = sub_parser.parse_document()
        if node.get("type") == "sym":
            node = dict(node)
            node["font"] = font
            return node
        if node.get("type") == "empty":
            return A.sym(s, font=font) if s else A.empty()
        return A.style(font, node)

    def _make_chem(self, raw: str, mode: str = "ce") -> Dict[str, Any]:
        parsed: Optional[Dict[str, Any]] = None
        try:
            from . import chem as chemmod  # local import to avoid cycles
            if mode == "ce":
                parsed = chemmod.parse_chem(raw)
            else:
                parsed = {"kind": "pu", "raw": raw}
        except Exception as exc:  # pragma: no cover - chem parser is total
            self.warnings.append(f"chemistry parse fallback: {exc}")
            parsed = {"kind": mode, "raw": raw}
        node = A.chem(raw, parsed)
        node["mode"] = mode
        return node

    def _expect_rawarg(self, name: str) -> str:
        t = self.peek()
        if t.kind == "rawarg":
            self.next()
            return t.value
        self.warn(f"\\{name} expects a braced argument")
        if t.kind == "lbrace":
            grp, newpos = _read_group_tokens(self.tokens, self.pos)
            self.pos = newpos
            return tokens_to_source(grp or [])
        if self._can_start_factor(t):
            self.next()
            return t.value
        return ""

    def parse_required_arg(self, name: str) -> Dict[str, Any]:
        self._skip_transparent()
        t = self.peek()
        if t.kind == "lbrace":
            self.next()
            node = self.parse_list_expr(frozenset({("rbrace", "}")}))
            if self.peek().kind == "rbrace":
                self.next()
            else:
                self.warn(f"unclosed brace in argument to \\{name}")
            return node
        if t.kind == "eof" or self._at_stop(frozenset()):
            self.warn(f"missing argument to \\{name}")
            return A.error("\\" + name, "missing argument")
        rel = _is_rel_token(t)
        if rel is not None:
            self.next()
            return A.sym(rel)
        if self._can_start_factor(t) or (t.kind == "char" and t.value in ("+", "-")):
            if t.kind == "char" and t.value in ("+", "-"):
                self.next()
                inner = self.parse_required_arg(name)
                return A.neg(inner) if t.value == "-" else inner
            return self.parse_primary(frozenset())
        self.next()
        self.warn(f"invalid argument to \\{name}: {t.value!r}")
        return A.error(t.value, f"invalid argument to \\{name}")

    def _parse_bigop(self, name: str, stop: FrozenSet[TokKey]) -> Dict[str, Any]:
        lower: Optional[Dict[str, Any]] = None
        upper: Optional[Dict[str, Any]] = None
        limits = "auto"
        while True:
            self._skip_transparent()
            t = self.peek()
            if t.kind in ("limits", "nolimits"):
                self.next()
                limits = "abovebelow" if t.value == "limits" else "scripts"
                continue
            if t.kind == "sup" and upper is None:
                self.next()
                upper = self.parse_script_arg(stop, "^")
                continue
            if t.kind == "sub" and lower is None:
                self.next()
                lower = self.parse_script_arg(stop, "_")
                continue
            break
        body: Optional[Dict[str, Any]] = None
        self._skip_transparent()
        if not self._at_stop(stop) and self._can_start_factor(self.peek()):
            # Body is the following multiplicative term (does not cross +/-/relations)
            body = self.parse_multiplicative(stop)
        node = A.bigop(name, lower, upper, body, limits)
        return node

    # -- delimiters --------------------------------------------------------
    def _delimiter_command_open(self, name: str) -> Optional[str]:
        mapping = {
            "langle": "\\langle", "lfloor": "\\lfloor", "lceil": "\\lceil",
            "lvert": "|", "lVert": "\\|", "vert": "|", "Vert": "\\|",
        }
        return mapping.get(name)

    def _parse_plain_delim(self, *, sized: bool) -> Dict[str, Any]:
        t = self.peek()
        d = _delim_from_token(t)
        if d is None:
            self.warn("expected delimiter")
            return A.error("", "expected delimiter")
        self.next()
        return self._finish_plain_delim(d, sized=sized)

    def _finish_plain_delim(self, open_s: str, *, sized: bool) -> Dict[str, Any]:
        if open_s in CLOSERS and open_s not in OPEN_TO_CLOSE:
            self.warn(f"unexpected closing delimiter {open_s!r}")
            return A.error(open_s, "unexpected closing delimiter")
        close_s = OPEN_TO_CLOSE.get(open_s)
        if close_s is None:
            self.warn(f"unexpected delimiter {open_s!r}")
            return A.error(open_s, "unexpected delimiter")
        close_key = CLOSE_TOKEN_KEY.get(close_s, ("char", close_s))
        all_closers = frozenset(CLOSE_TOKEN_KEY.values())
        body = self.parse_list_expr(all_closers)
        if self.peek().kind == "sizer":
            # \big) closing: sizer then closer
            nxt = self.peek(1)
            if (nxt.kind, nxt.value) in all_closers:
                actual = _delim_from_token(nxt) or close_s
                self.next()
                self.next()
                return A.delim(open_s, actual, body, sized=True)
        pt = self.peek()
        if (pt.kind, pt.value) in all_closers:
            actual = _delim_from_token(pt) or close_s
            self.next()
            return A.delim(open_s, actual, body, sized=sized)
        if self.at_eof():
            self.warn(f"unclosed delimiter {open_s!r}")
        else:
            self.warn(f"missing closing delimiter {close_s!r} for {open_s!r}")
        return A.delim(open_s, close_s, body, sized=sized)

    def _parse_delim_token(self) -> str:
        t = self.peek()
        d = _delim_from_token(t)
        if d is None:
            self.warn(f"expected delimiter after \\left/\\right, got {t.value!r}")
            return "."
        self.next()
        return d

    def _parse_left_right(self) -> Dict[str, Any]:
        open_s = self._parse_delim_token()
        stop = frozenset({("cmd", "right"), ("cmd", "middle")})
        body = self.parse_list_expr(stop)
        middle_nodes: List[Dict[str, Any]] = []
        middle_delims: List[str] = []
        while self.peek().kind == "cmd" and self.peek().value == "middle":
            self.next()
            middle_delims.append(self._parse_delim_token())
            middle_nodes.append(self.parse_list_expr(stop))
        if self.peek().kind == "cmd" and self.peek().value == "right":
            self.next()
            close_s = self._parse_delim_token()
        else:
            self.warn("\\left without matching \\right")
            close_s = "."
        node = A.delim(open_s, close_s, body, sized=True)
        if middle_nodes:
            node["middle"] = middle_nodes
            node["middle_delims"] = middle_delims
        return node

    # -- environments ------------------------------------------------------
    def _parse_env(self, env: str) -> Dict[str, Any]:
        env = env.strip()
        align: Optional[str] = None
        if env in ("array", "alignat", "alignat*", "subarray") and self.peek().kind == "lbrace":
            grp, newpos = _read_group_tokens(self.tokens, self.pos)
            align = tokens_to_source(grp or []).replace(" ", "")
            self.pos = newpos
        rows: List[List[Dict[str, Any]]] = []
        current: List[Dict[str, Any]] = []
        stop = frozenset({("amp", "&"), ("rowbreak", "\\\\"), ("cmd", "end")})
        while True:
            cell = self.parse_list_expr(stop, leading_ok=True)
            current.append(cell)
            t = self.peek()
            if t.kind == "amp":
                self.next()
                continue
            if t.kind == "rowbreak":
                self.next()
                # optional row spacing [2pt] after \\ (must look like a dimension,
                # otherwise "[" starts the next cell)
                nxt = self.peek()
                if nxt.kind == "char" and nxt.value == "[":
                    j = self.pos
                    inner_parts: List[str] = []
                    while j < len(self.tokens) and not (
                            self.tokens[j].kind == "char" and self.tokens[j].value == "]"):
                        tk = self.tokens[j]
                        if tk.kind in ("eof", "rowbreak", "amp", "rbrace"):
                            break
                        inner_parts.append(tk.value)
                        j += 1
                    if j < len(self.tokens) and self.tokens[j].kind == "char" and self.tokens[j].value == "]":
                        candidate = "".join(inner_parts).strip()
                        if re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:pt|em|ex|mm|cm|in|mu|sp|bp|pc)", candidate):
                            self.pos = j + 1
                rows.append(current)
                current = []
                continue
            if t.kind == "cmd" and t.value == "end":
                self.next()
                end_raw = self._expect_rawarg("end").strip()
                if end_raw != env:
                    self.warn(f"environment mismatch: \\begin{{{env}}} closed by \\end{{{end_raw}}}")
                break
            if t.kind == "eof":
                self.warn(f"unclosed environment {env!r}")
                break
            # unexpected stop token (e.g. stray rbrace)
            self.warn(f"unexpected token in environment {env!r}: {t.value!r}")
            self.next()
            if self.at_eof():
                break
        # drop trailing empty row produced by final \\
        if current:
            if not (rows and len(current) == 1 and current[0].get("type") == "empty"):
                rows.append(current)
        if not rows:
            rows = [[A.empty()]]
        ncols = max(len(r) for r in rows)
        for r in rows:
            while len(r) < ncols:
                r.append(A.empty())
        return A.matrix(env, rows, align)


SYMBOL_CMDS_SET = {k[1:] for k in A.SYMBOL_COMMANDS if k.startswith("\\")}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse_latex(source: str, *, display: Optional[bool] = None,
                strict: bool = False, strip_delims: bool = True) -> Dict[str, Any]:
    """Parse a LaTeX math string into the codec AST.

    Returns a dict with keys ``ast``, ``warnings``, ``errors``, ``display``,
    ``source``.  With ``strict=True`` any warning/error raises
    :class:`LatexParseError`.
    """
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    src, display_detected = strip_math_delimiters(source) if strip_delims else (source, False)
    if display is None:
        display = display_detected
    tokens, warnings = tokenize(src)
    tokens = expand_macros(tokens, warnings)
    if len(tokens) > 4000:
        warnings.append(f"input has too many tokens ({len(tokens)}); truncated for safety")
        ast = A.error(src[:200], "token limit exceeded")
        tokens = tokens[:1]
    else:
        parser = Parser(tokens, warnings)
        try:
            ast = parser.parse_document()
        except RecursionError:
            warnings.append("input too deeply nested; returning error node")
            ast = A.error(src[:200], "recursion limit")
    errors: List[Dict[str, str]] = []
    stack: List[Dict[str, Any]] = [ast]
    while stack:
        n = stack.pop()
        if not isinstance(n, dict):
            continue
        if n.get("type") == "error":
            errors.append({"raw": str(n.get("raw", "")), "message": str(n.get("message", ""))})
        elif n.get("type") == "unknown":
            errors.append({"raw": str(n.get("command", "")),
                           "message": "unknown command " + str(n.get("command", ""))})
        stack.extend(A.iter_children(n))
    if strict and (warnings or errors):
        raise LatexParseError("; ".join(warnings[:5]) or "parse error", warnings)
    return {
        "ast": ast,
        "warnings": warnings,
        "errors": errors,
        "display": bool(display),
        "source": source,
    }


def parse_latex_ast(source: str, **kwargs: Any) -> Dict[str, Any]:
    return parse_latex(source, **kwargs)["ast"]
