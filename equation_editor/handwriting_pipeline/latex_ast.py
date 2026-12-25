"""A small, dependency-free LaTeX math parser, canonical serialiser and
OpenMath-style AST bridge.

Scope: the LaTeX subset that equation editors and OCR engines actually emit
for school/university mathematics -- numbers, symbols, arithmetic, powers,
fractions, roots, functions, fences, matrices, sums/integrals/limits, text and
a handful of styling commands.  It is intentionally not a full TeX engine.

The canonical AST is JSON-serialisable and uses a compact OpenMath-inspired
shape::

    {"type": "number", "value": "2"}
    {"type": "symbol", "name": "x"}
    {"type": "apply", "op": "plus", "args": [...]}
    {"type": "equation", "op": "eq", "lhs": ..., "rhs": ...}

``to_openmath`` converts it into explicit OpenMath objects (OMS/OMA/OMI) with
content-dictionary names, suitable for the editor's OpenMath bridge.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .errors import InvalidInputError, LatexParseError
from .models import MAX_LATEX_CHARS
from .normalize import latex_quality_score, normalize_latex

# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

RELATION_COMMANDS = {
    "le": "le", "leq": "le", "ge": "ge", "geq": "ge", "ne": "ne", "neq": "ne",
    "approx": "approx", "equiv": "equiv", "sim": "sim", "simeq": "simeq",
    "cong": "cong", "propto": "propto", "ll": "ll", "gg": "gg",
    "to": "to", "rightarrow": "to", "longrightarrow": "to",
    "Rightarrow": "implies", "Leftarrow": "implied_by",
    "Leftrightarrow": "iff", "leftrightarrow": "leftrightarrow",
    "mapsto": "mapsto", "in": "in", "notin": "notin", "ni": "ni",
    "subset": "subset", "subseteq": "subseteq", "supset": "supset",
    "supseteq": "supseteq", "parallel": "parallel", "perp": "perp",
    "rightleftharpoons": "equilibrium", "rightleftarrows": "equilibrium",
    "nrightarrow": "nrightarrow", "mid": "divides",
}
RELATION_SYMBOLS = {
    "=": "eq", "<": "lt", ">": "gt",
}
RELATION_RENDER = {
    "eq": "=", "lt": "<", "gt": ">", "le": r"\le", "ge": r"\ge",
    "ne": r"\ne", "approx": r"\approx", "equiv": r"\equiv", "sim": r"\sim",
    "simeq": r"\simeq", "cong": r"\cong", "propto": r"\propto",
    "ll": r"\ll", "gg": r"\gg", "to": r"\to", "implies": r"\Rightarrow",
    "implied_by": r"\Leftarrow", "iff": r"\Leftrightarrow",
    "leftrightarrow": r"\leftrightarrow", "mapsto": r"\mapsto",
    "in": r"\in", "notin": r"\notin", "ni": r"\ni", "subset": r"\subset",
    "subseteq": r"\subseteq", "supset": r"\supset", "supseteq": r"\supseteq",
    "parallel": r"\parallel", "perp": r"\perp",
    "equilibrium": r"\rightleftharpoons", "nrightarrow": r"\nrightarrow",
    "divides": r"\mid",
}
MULT_COMMANDS = {
    "cdot": "cdot", "times": "times_explicit", "div": "div", "ast": "cdot",
    "cup": "cup", "cap": "cap", "setminus": "setminus",
}
ADD_COMMANDS = {"pm": "pm", "mp": "mp"}
FUNCTION_COMMANDS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "log", "ln", "lg", "exp", "lim", "max", "min",
    "sup", "inf", "det", "dim", "ker", "gcd", "lcm", "mod", "arg", "deg",
    "Re", "Im", "sgn", "rank", "diag", "Pr",
}
LARGEOP_COMMANDS = {
    "int": "int", "oint": "oint", "iint": "iint", "iiint": "iiint",
    "sum": "sum", "prod": "prod", "coprod": "coprod",
}
LARGEOP_RENDER = {v: "\\" + k for k, v in LARGEOP_COMMANDS.items()}
SYMBOL_COMMANDS = {
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "pi",
    "varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon", "phi",
    "varphi", "chi", "psi", "omega", "Gamma", "Delta", "Theta", "Lambda",
    "Xi", "Pi", "Sigma", "Upsilon", "Phi", "Psi", "Omega",
    "infty", "partial", "nabla", "hbar", "ell", "wp", "Re", "Im", "aleph",
    "emptyset", "varnothing", "forall", "exists", "nexists", "neg", "wedge",
    "vee", "vdash", "models", "top", "bot", "Box", "square", "blacksquare",
    "ldots", "cdots", "vdots", "ddots", "circ", "bullet", "star", "oplus",
    "otimes", "ominus", "odot", "angle", "triangle", "prime", "backprime",
    "checkmark", "dagger", "ddagger", "sharp", "flat", "natural", "ell",
    "spadesuit", "heartsuit", "diamondsuit", "clubsuit", "degree",
}
FENCE_OPEN = {"(": "(", "[": "[", r"\{": r"\{", r"\langle": r"\langle",
              r"\lfloor": r"\lfloor", r"\lceil": r"\lceil"}
FENCE_CLOSE = {"(": ")", "[": "]", r"\{": r"\}", r"\langle": r"\rangle",
               r"\lfloor": r"\rfloor", r"\lceil": r"\rceil"}
CLOSE_TO_OPEN = {v: k for k, v in FENCE_CLOSE.items()}
TEXT_CMDS = {"text", "textrm", "textit", "textbf", "mathrm", "mathbf",
             "mathit", "mathbb", "mathcal", "mathfrak", "mathsf", "mathtt",
             "operatorname", "ce", "pu", "mbox"}
MATRIX_ENVS = {"matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix",
               "Vmatrix", "cases", "aligned", "align", "align*", "array",
               "gathered", "smallmatrix"}

MAX_DEPTH = 120


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------

@dataclass
class Token:
    kind: str
    value: str
    pos: int
    raw: str
    arg: Optional[str] = None


def _read_braced_raw(s: str, i: int) -> Tuple[str, int]:
    """Read a ``{...}`` group starting at ``s[i] == '{'``; return content, end."""
    n = len(s)
    assert s[i] == "{"
    depth = 0
    j = i
    while j < n:
        ch = s[j]
        if ch == "\\" and j + 1 < n:
            j += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    raise LatexParseError("unterminated braced group", position=i)


def tokenize(s: str) -> List[Token]:
    tokens: List[Token] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "%":
            while i < n and s[i] != "\n":
                i += 1
            continue
        if ch == "\\":
            if i + 1 < n and s[i + 1] == "\\":
                tokens.append(Token("newline", r"\\", i, r"\\"))
                i += 2
                continue
            j = i + 1
            if j < n and s[j].isalpha():
                while j < n and s[j].isalpha():
                    j += 1
                name = s[i + 1:j]
                start = i
                if name in ("begin", "end"):
                    k = j
                    while k < n and s[k].isspace():
                        k += 1
                    if k < n and s[k] == "{":
                        env, k2 = _read_braced_raw(s, k)
                        tokens.append(Token(name, env.strip(), start, s[start:k2]))
                        i = k2
                        continue
                if name in TEXT_CMDS:
                    k = j
                    while k < n and s[k].isspace():
                        k += 1
                    if k < n and s[k] == "{":
                        content, k2 = _read_braced_raw(s, k)
                        tokens.append(Token("textcmd", name, start, s[start:k2],
                                            arg=content))
                        i = k2
                        continue
                tokens.append(Token("cmd", name, start, s[start:j]))
                i = j
                continue
            if j < n:
                name = s[j]
                tokens.append(Token("cmd", name, i, s[i:j + 1]))
                i = j + 1
                continue
            raise LatexParseError("dangling backslash", position=i)
        if ch.isdigit() or (ch == "." and i + 1 < n and s[i + 1].isdigit()):
            j = i
            while j < n and s[j].isdigit():
                j += 1
            if j < n and s[j] == "." and j + 1 < n and s[j + 1].isdigit():
                j += 1
                while j < n and s[j].isdigit():
                    j += 1
            tokens.append(Token("num", s[i:j], i, s[i:j]))
            i = j
            continue
        if ch.isalpha():
            tokens.append(Token("ident", ch, i, ch))
            i += 1
            continue
        simple = {
            "{": "lbrace", "}": "rbrace", "(": "lparen", ")": "rparen",
            "[": "lbrack", "]": "rbrack", "&": "amp",
        }
        if ch in simple:
            tokens.append(Token(simple[ch], ch, i, ch))
            i += 1
            continue
        if ch in "+-*/^_=<>!,.;:|'?":
            tokens.append(Token("op", ch, i, ch))
            i += 1
            continue
        if ch == "~":
            i += 1
            continue
        raise LatexParseError(f"unexpected character {ch!r}", position=i)
    tokens.append(Token("eof", "", n, ""))
    return tokens


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

class Parser:
    def __init__(self, tokens: List[Token], source: str = "") -> None:
        self.tokens = tokens
        self.source = source
        self.i = 0
        self.warnings: List[str] = []
        self.depth = 0

    # -- helpers ---------------------------------------------------------
    def peek(self, k: int = 0) -> Token:
        idx = self.i + k
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def advance(self) -> Token:
        tok = self.peek()
        self.i += 1
        return tok

    def at(self, kind: str, value: Optional[str] = None) -> bool:
        tok = self.peek()
        if tok.kind != kind:
            return False
        return value is None or tok.value == value

    def accept(self, kind: str, value: Optional[str] = None) -> Optional[Token]:
        if self.at(kind, value):
            return self.advance()
        return None

    def expect(self, kind: str, value: Optional[str] = None) -> Token:
        tok = self.peek()
        if tok.kind != kind or (value is not None and tok.value != value):
            want = value if value is not None else kind
            raise LatexParseError(
                f"expected {want!r} but found {tok.raw or tok.kind!r}",
                position=tok.pos)
        return self.advance()

    def _enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise LatexParseError("expression nesting too deep",
                                  position=self.peek().pos)

    def _leave(self) -> None:
        self.depth -= 1

    # -- entry points ----------------------------------------------------
    def parse_program(self) -> Dict[str, Any]:
        lines: List[Dict[str, Any]] = []
        items: List[Dict[str, Any]] = []
        while not self.at("eof"):
            if self.accept("newline"):
                if items:
                    lines.append(self._sequence_or_single(items))
                    items = []
                continue
            item = self.parse_relation()
            items.append(item)
            if self.accept("op", ","):
                continue
            if self.at("newline") or self.at("eof"):
                continue
            tok = self.peek()
            raise LatexParseError(
                f"unexpected token {tok.raw or tok.kind!r}", position=tok.pos)
        if items:
            lines.append(self._sequence_or_single(items))
        if not lines:
            raise LatexParseError("empty expression")
        if len(lines) == 1:
            return lines[0]
        return {"type": "lines", "lines": lines}

    @staticmethod
    def _sequence_or_single(items: List[Dict[str, Any]]) -> Dict[str, Any]:
        if len(items) == 1:
            return items[0]
        return {"type": "sequence", "items": items}

    def parse_relation(self) -> Dict[str, Any]:
        first = self.parse_expr()
        ops: List[str] = []
        operands: List[Dict[str, Any]] = [first]
        while True:
            op = self._peek_relation_op()
            if op is None:
                break
            self._consume_relation_op()
            ops.append(op)
            operands.append(self.parse_expr())
        if not ops:
            return first
        if len(operands) == 2:
            if ops[0] == "eq":
                return {"type": "equation", "op": "eq",
                        "lhs": operands[0], "rhs": operands[1]}
            return {"type": "relation", "op": ops[0],
                    "lhs": operands[0], "rhs": operands[1]}
        return {"type": "relation_chain", "ops": ops, "operands": operands}

    def _peek_relation_op(self) -> Optional[str]:
        tok = self.peek()
        if tok.kind == "op" and tok.value in RELATION_SYMBOLS:
            return RELATION_SYMBOLS[tok.value]
        if tok.kind == "cmd" and tok.value in RELATION_COMMANDS:
            return RELATION_COMMANDS[tok.value]
        return None

    def _consume_relation_op(self) -> None:
        tok = self.advance()
        # nothing else to do

    def parse_expr(self) -> Dict[str, Any]:
        self._enter()
        try:
            node = self.parse_term()
            while True:
                tok = self.peek()
                op = None
                if tok.kind == "op" and tok.value in ("+", "-"):
                    op = "plus" if tok.value == "+" else "minus"
                elif tok.kind == "cmd" and tok.value in ADD_COMMANDS:
                    op = ADD_COMMANDS[tok.value]
                if op is None:
                    break
                self.advance()
                rhs = self.parse_term()
                node = self._combine_add(op, node, rhs)
            return node
        finally:
            self._leave()

    @staticmethod
    def _combine_add(op: str, lhs: Dict[str, Any], rhs: Dict[str, Any]) -> Dict[str, Any]:
        if op == "plus":
            args: List[Dict[str, Any]] = []
            if lhs.get("type") == "apply" and lhs.get("op") == "plus":
                args.extend(lhs["args"])
            else:
                args.append(lhs)
            if rhs.get("type") == "apply" and rhs.get("op") == "plus":
                args.extend(rhs["args"])
            else:
                args.append(rhs)
            return {"type": "apply", "op": "plus", "args": args}
        return {"type": "apply", "op": op, "args": [lhs, rhs]}

    def parse_term(self) -> Dict[str, Any]:
        node = self.parse_unary()
        while True:
            tok = self.peek()
            explicit_op = None
            if tok.kind == "op" and tok.value in ("*", "/"):
                explicit_op = "cdot" if tok.value == "*" else "divide"
                self.advance()
            elif tok.kind == "cmd" and tok.value in MULT_COMMANDS:
                explicit_op = MULT_COMMANDS[tok.value]
                self.advance()
            if explicit_op is not None:
                rhs = self.parse_unary()
                node = self._combine_mul(explicit_op, node, rhs)
                continue
            if self._starts_atom(self.peek()):
                rhs = self.parse_unary()
                node = self._combine_mul("times_implicit", node, rhs)
                continue
            break
        return node

    @staticmethod
    def _combine_mul(op: str, lhs: Dict[str, Any], rhs: Dict[str, Any]) -> Dict[str, Any]:
        if op == "times_implicit":
            args: List[Dict[str, Any]] = []
            if (lhs.get("type") == "apply" and lhs.get("op") == "times"
                    and lhs.get("implicit") is True):
                args.extend(lhs["args"])
            else:
                args.append(lhs)
            args.append(rhs)
            return {"type": "apply", "op": "times", "args": args, "implicit": True}
        return {"type": "apply", "op": op, "args": [lhs, rhs]}

    def _starts_atom(self, tok: Token) -> bool:
        if tok.kind in ("num", "ident", "lparen", "lbrack", "textcmd", "begin"):
            return True
        if tok.kind == "lbrace":
            return True
        if tok.kind == "cmd":
            if tok.value in ("{",):
                return True
            if tok.value in RELATION_COMMANDS or tok.value in MULT_COMMANDS:
                return False
            if tok.value in ADD_COMMANDS:
                return False
            return True
        return False

    def parse_unary(self) -> Dict[str, Any]:
        tok = self.peek()
        if tok.kind == "op" and tok.value in ("+", "-"):
            self.advance()
            operand = self.parse_unary()
            if tok.value == "+":
                return operand
            return {"type": "apply", "op": "neg", "args": [operand]}
        return self.parse_scripted()

    def parse_scripted(self) -> Dict[str, Any]:
        base = self.parse_atom()
        sub: Optional[Dict[str, Any]] = None
        sup: Optional[Dict[str, Any]] = None
        while True:
            tok = self.peek()
            if tok.kind == "op" and tok.value == "^":
                self.advance()
                arg = self.parse_script_arg()
                if sup is not None:
                    raise LatexParseError("double superscript", position=tok.pos)
                sup = arg
                continue
            if tok.kind == "op" and tok.value == "_":
                self.advance()
                arg = self.parse_script_arg()
                if sub is not None:
                    raise LatexParseError("double subscript", position=tok.pos)
                sub = arg
                continue
            if tok.kind == "op" and tok.value == "'":
                self.advance()
                count = 1
                while self.at("op", "'"):
                    self.advance()
                    count += 1
                base = {"type": "apply", "op": "prime", "args": [base],
                        "count": count}
                continue
            if tok.kind == "op" and tok.value == "!":
                self.advance()
                base = {"type": "apply", "op": "factorial", "args": [base]}
                continue
            break
        if sub is not None and sup is not None:
            return {"type": "apply", "op": "subsup", "args": [base, sub, sup]}
        if sub is not None:
            return {"type": "apply", "op": "subscript", "args": [base, sub]}
        if sup is not None:
            # \sin^{2} x  ->  (\sin x)^{2}
            if base.get("type") == "function" and not base.get("args"):
                arg = self._maybe_parse_function_argument()
                if arg is not None:
                    fn = {"type": "function", "name": base["name"], "args": [arg]}
                    return {"type": "apply", "op": "power", "args": [fn, sup]}
            return {"type": "apply", "op": "power", "args": [base, sup]}
        return base

    def parse_script_arg(self) -> Dict[str, Any]:
        tok = self.peek()
        if tok.kind == "lbrace":
            # Chemistry charge notation such as ^{2-} / ^{3+} / ^{+} is not a
            # standalone arithmetic expression; accept it as a charge node.
            j = self.i + 1
            depth = 1
            raws: List[str] = []
            while j < len(self.tokens):
                tk = self.tokens[j]
                if tk.kind == "lbrace":
                    depth += 1
                elif tk.kind == "rbrace":
                    depth -= 1
                    if depth == 0:
                        break
                raws.append(tk.raw)
                j += 1
            raw_compact = "".join(raws).replace(" ", "")
            if re.fullmatch(r"\d*[+-]|[+-]", raw_compact):
                self.i = j + 1
                return {"type": "charge", "value": raw_compact}
            self.advance()
            node = self.parse_relation()
            self.expect("rbrace")
            return node
        return self.parse_atom()

    def _maybe_parse_function_argument(self) -> Optional[Dict[str, Any]]:
        if self.at("cmd", "left") or self.at("cmd", "right"):
            self.advance()
        tok = self.peek()
        if not self._starts_atom(tok):
            return None
        # Do not swallow an operator/relation/function-like command that is
        # merely adjacent; those start a new factor.
        if tok.kind == "cmd" and (tok.value in RELATION_COMMANDS
                                  or tok.value in MULT_COMMANDS
                                  or tok.value in ADD_COMMANDS
                                  or tok.value in LARGEOP_COMMANDS
                                  or tok.value in ("{", "}", "|")):
            return None
        return self.parse_atom()

    def parse_atom(self) -> Dict[str, Any]:
        tok = self.peek()
        if tok.kind == "num":
            self.advance()
            return {"type": "number", "value": tok.value}
        if tok.kind == "ident":
            self.advance()
            return {"type": "symbol", "name": tok.value}
        if tok.kind == "textcmd":
            self.advance()
            name = tok.value
            content = tok.arg or ""
            return self._make_textcmd(name, content)
        if tok.kind == "begin":
            return self.parse_environment()
        if tok.kind == "lparen" or tok.kind == "lbrack" or tok.kind == "lbrace" \
                or (tok.kind == "cmd" and tok.value in ("{", "langle", "lfloor", "lceil")):
            return self.parse_fence()
        if tok.kind == "cmd":
            name = tok.value
            if name in ("left", "right"):
                self.advance()
                # invisible delimiter or ordinary delimiter follows
                if self.at("op", "."):
                    self.advance()
                    return {"type": "empty"}
                return self.parse_atom()
            if name in ("!", ",", ";", ":", " "):
                self.advance()
                return {"type": "empty"}
            if name in LARGEOP_COMMANDS:
                return self.parse_largeop()
            if name in FUNCTION_COMMANDS:
                return self.parse_function()
            if name == "%" or name == "$":
                self.advance()
                return {"type": "symbol", "name": "\\" + name}
            if name in ("frac",):
                return self.parse_frac()
            if name == "sqrt":
                return self.parse_sqrt()
            if name == "binom":
                self.advance()
                top = self._parse_required_arg()
                bottom = self._parse_required_arg()
                return {"type": "apply", "op": "binom", "args": [top, bottom]}
            if name in ("overline", "underline", "hat", "bar", "vec", "dot",
                        "ddot", "tilde", "widehat", "widetilde", "overrightarrow",
                        "overbrace", "underbrace", "check", "breve", "mathring"):
                self.advance()
                arg = self._parse_required_arg()
                return {"type": "accent", "accent": name, "base": arg}
            if name in SYMBOL_COMMANDS:
                self.advance()
                return {"type": "symbol", "name": "\\" + name}
            self.advance()
            self.warnings.append(f"unknown command \\{name} treated as a symbol")
            return {"type": "symbol", "name": "\\" + name}
        if tok.kind == "op" and tok.value == "|":
            self.advance()
            return {"type": "symbol", "name": "|"}
        if tok.kind == "op" and tok.value == "?":
            self.advance()
            return {"type": "symbol", "name": "?"}
        if tok.kind == "op" and tok.value == ".":
            self.advance()
            return {"type": "symbol", "name": "."}
        if tok.kind == "eof":
            raise LatexParseError("unexpected end of expression", position=tok.pos)
        raise LatexParseError(f"unexpected token {tok.raw or tok.kind!r}",
                              position=tok.pos)

    def _parse_required_arg(self) -> Dict[str, Any]:
        tok = self.peek()
        if tok.kind == "lbrace":
            self.advance()
            node = self.parse_relation()
            self.expect("rbrace")
            return node
        return self.parse_atom()

    def _make_textcmd(self, name: str, content: str) -> Dict[str, Any]:
        if name == "operatorname":
            return {"type": "function", "name": content.strip(), "args": []}
        if name in ("ce", "pu"):
            return {"type": "chem", "value": content}
        if name == "text" or name in ("textrm", "textit", "textbf", "mbox"):
            return {"type": "text", "value": content}
        return {"type": "styled", "style": name, "value": content}

    def parse_frac(self) -> Dict[str, Any]:
        self.advance()
        num = self._parse_required_arg()
        den = self._parse_required_arg()
        return {"type": "apply", "op": "divide", "args": [num, den]}

    def parse_sqrt(self) -> Dict[str, Any]:
        self.advance()
        index = None
        if self.at("lbrack"):
            self.advance()
            index = self.parse_expr()
            self.expect("rbrack")
        rad = self._parse_required_arg()
        node: Dict[str, Any] = {"type": "apply", "op": "sqrt", "args": [rad]}
        if index is not None:
            node["index"] = index
        return node

    def parse_function(self) -> Dict[str, Any]:
        name = self.advance().value
        if name == "lim":
            lower = None
            upper = None
            while True:
                if self.accept("op", "_"):
                    lower = self.parse_script_arg()
                    continue
                if self.accept("op", "^"):
                    upper = self.parse_script_arg()
                    continue
                break
            body = self.parse_term()
            return {"type": "largeop", "op": "lim", "lower": lower,
                    "upper": upper, "body": body}
        fn: Dict[str, Any] = {"type": "function", "name": name, "args": []}
        arg = self._maybe_parse_function_argument()
        if arg is not None:
            fn["args"] = [arg]
        return fn

    def parse_largeop(self) -> Dict[str, Any]:
        tok = self.advance()
        op = LARGEOP_COMMANDS[tok.value]
        lower: Optional[Dict[str, Any]] = None
        upper: Optional[Dict[str, Any]] = None
        while True:
            if self.accept("op", "_"):
                lower = self.parse_script_arg()
                continue
            if self.accept("op", "^"):
                upper = self.parse_script_arg()
                continue
            break
        body = self.parse_term()
        node: Dict[str, Any] = {"type": "largeop", "op": op,
                                "lower": lower, "upper": upper, "body": body}
        if op in ("int", "oint", "iint", "iiint"):
            variable, integrand = self._extract_differential(body)
            if variable is not None:
                node["variable"] = variable
                node["body"] = integrand
        return node

    @staticmethod
    def _extract_differential(body: Dict[str, Any]) -> Tuple[Optional[str], Dict[str, Any]]:
        """Recognise a trailing ``d x`` factor in an integrand."""
        factors: Optional[List[Dict[str, Any]]] = None
        if body.get("type") == "apply" and body.get("op") == "times" \
                and body.get("implicit") is True:
            factors = list(body["args"])
        elif body.get("type") == "symbol" and body.get("name") == "d":
            return None, body
        if not factors or len(factors) < 2:
            return None, body
        last = factors[-1]
        prev = factors[-2]
        if (prev.get("type") == "symbol" and prev.get("name") == "d"
                and last.get("type") == "symbol"
                and isinstance(last.get("name"), str)
                and len(last["name"]) == 1 and last["name"].isalpha()):
            rest = factors[:-2]
            if not rest:
                integrand: Dict[str, Any] = {"type": "number", "value": "1"}
            elif len(rest) == 1:
                integrand = rest[0]
            else:
                integrand = {"type": "apply", "op": "times", "args": rest,
                             "implicit": True}
            return last["name"], integrand
        return None, body

    def parse_fence(self) -> Dict[str, Any]:
        tok = self.advance()
        if tok.kind == "lparen":
            opener = "("
        elif tok.kind == "lbrack":
            opener = "["
        elif tok.kind == "lbrace":
            opener = r"\{"
        elif tok.kind == "cmd" and tok.value == "{":
            opener = r"\{"
        elif tok.kind == "cmd" and tok.value == "langle":
            opener = r"\langle"
        elif tok.kind == "cmd" and tok.value == "lfloor":
            opener = r"\lfloor"
        elif tok.kind == "cmd" and tok.value == "lceil":
            opener = r"\lceil"
        else:
            raise LatexParseError("not an opening fence", position=tok.pos)
        closer = FENCE_CLOSE[opener]
        if self.at("cmd", "right"):
            self.advance()
        if self.at("rparen") or self.at("rbrack") or self.at("rbrace") \
                or (self.peek().kind == "cmd" and self.peek().value in
                    ("}", "rangle", "rfloor", "rceil")):
            body: Dict[str, Any] = {"type": "empty"}
        else:
            items: List[Dict[str, Any]] = []
            items.append(self.parse_relation())
            while self.accept("op", ","):
                items.append(self.parse_relation())
            body = items[0] if len(items) == 1 else {"type": "sequence", "items": items}
        close_tok = self.peek()
        if closer in (")", "]", "}"):
            expect_kind = {")": "rparen", "]": "rbrack", "}": "rbrace"}[closer]
            self.expect(expect_kind)
        else:
            name = closer[1:]
            self.expect("cmd", name)
        return {"type": "fence", "open": opener, "close": closer, "body": body}

    def parse_environment(self) -> Dict[str, Any]:
        tok = self.advance()
        env = tok.value
        if env not in MATRIX_ENVS:
            self.warnings.append(f"unknown environment {env!r}; parsed as matrix")
        rows: List[List[Dict[str, Any]]] = []
        row: List[Dict[str, Any]] = []
        while True:
            if self.at("end"):
                if row or rows:
                    rows.append(row)
                self.advance()
                break
            if self.at("eof"):
                raise LatexParseError(f"unterminated environment {env!r}",
                                      position=tok.pos)
            if self.accept("amp"):
                row.append({"type": "empty"})
                continue
            if self.accept("newline"):
                row.append(self._parse_cell_opt())
                rows.append(row)
                row = []
                continue
            cell = self.parse_relation()
            row.append(cell)
            if self.accept("amp"):
                continue
            if self.accept("newline"):
                rows.append(row)
                row = []
                continue
            if self.at("end"):
                rows.append(row)
                row = []
                self.advance()
                break
            # juxtaposition without separator: keep as product cell content
            while not (self.at("end") or self.at("amp") or self.at("newline")
                       or self.at("eof")):
                nxt = self.parse_relation()
                cell = self._combine_mul("times_implicit", cell, nxt)
                row[-1] = cell
                if self.accept("amp") or self.accept("newline") or self.at("end"):
                    break
            if self.at("end"):
                rows.append(row)
                row = []
                self.advance()
                break
            if self.at("newline"):
                self.advance()
                rows.append(row)
                row = []
        rows = [r for r in rows if r]
        if not rows:
            rows = [[{"type": "empty"}]]
        if env in ("align", "align*", "aligned", "gathered"):
            return {"type": "aligned", "env": env, "rows": rows}
        return {"type": "matrix", "env": env, "rows": rows}

    def _parse_cell_opt(self) -> Dict[str, Any]:
        if self.at("amp") or self.at("newline") or self.at("end"):
            return {"type": "empty"}
        return self.parse_relation()


# ---------------------------------------------------------------------------
# Public parsing API
# ---------------------------------------------------------------------------

@dataclass
class ParseResult:
    ast: Optional[Dict[str, Any]]
    latex: str
    valid: bool
    errors: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    quality: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {"valid": self.valid, "latex": self.latex, "ast": self.ast,
                "errors": self.errors, "warnings": self.warnings,
                "quality": round(self.quality, 4)}


def parse_latex(text: str, *, repair: bool = True,
                fix_ocr_confusions: bool = False,
                strict: bool = False) -> ParseResult:
    """Parse ``text`` (Unicode / linear / LaTeX) into a canonical AST."""
    if not isinstance(text, str):
        raise InvalidInputError("latex input must be a string")
    if len(text) > MAX_LATEX_CHARS:
        raise InvalidInputError("latex input too long")
    try:
        norm = normalize_latex(text, repair=repair,
                               fix_ocr_confusions=fix_ocr_confusions)
    except InvalidInputError as exc:
        return ParseResult(ast=None, latex=text, valid=False,
                           errors=[exc.to_dict()], warnings=[],
                           quality=0.0)
    warnings = list(norm.warnings)
    try:
        tokens = tokenize(norm.latex)
        parser = Parser(tokens, norm.latex)
        ast = parser.parse_program()
        warnings.extend(parser.warnings)
        canonical = to_latex(ast)
        if strict and warnings:
            raise LatexParseError("strict mode rejects warnings: " + "; ".join(warnings))
        return ParseResult(ast=ast, latex=canonical, valid=True, errors=[],
                           warnings=warnings,
                           quality=latex_quality_score(canonical))
    except LatexParseError as exc:
        return ParseResult(ast=None, latex=norm.latex, valid=False,
                           errors=[exc.to_dict()], warnings=warnings,
                           quality=0.0)


def parse_or_raise(text: str, **kwargs: Any) -> Dict[str, Any]:
    result = parse_latex(text, **kwargs)
    if not result.valid or result.ast is None:
        err = result.errors[0] if result.errors else {}
        raise LatexParseError(err.get("message", "invalid LaTeX"),
                              position=err.get("details", {}).get("position"))
    return result.ast


def validate_latex(text: str, **kwargs: Any) -> Dict[str, Any]:
    """Return a JSON-ready validation report for an equation string."""
    result = parse_latex(text, **kwargs)
    return result.to_dict()


# ---------------------------------------------------------------------------
# Serialiser
# ---------------------------------------------------------------------------

_PREC = {
    "equation": 0, "relation": 0, "relation_chain": 0,
    "plus": 1, "minus": 1, "pm": 1, "mp": 1,
    "neg": 1.5,
    "times": 2, "cdot": 2, "times_explicit": 2, "div": 2, "divide": 2,
    "cup": 2, "cap": 2, "setminus": 2,
    "power": 3, "subscript": 3, "subsup": 3,
}


def _wrap(text: str) -> str:
    return "(" + text + ")"


def _prec(node: Dict[str, Any]) -> float:
    if node.get("type") == "apply":
        return _PREC.get(node.get("op", ""), 4)
    return 4


def _need_space_join(left: str, right: str) -> bool:
    if not left or not right:
        return False
    lch = left[-1]
    rch = right[0]
    # \cmd followed by a letter must be separated
    if re.search(r"\\[A-Za-z]+$", left) and rch.isalpha():
        return True
    # Adjacent digits would lex as a single number; separate them.
    if lch.isdigit() and rch.isdigit():
        return True
    return False


def _render_at(node: Dict[str, Any], parent_prec: float = 0.0,
               *, is_right: bool = False,
               right_op: Optional[str] = None) -> str:
    """Render node; add parentheses when precedence requires it."""
    text = _render(node)
    prec = _prec(node)
    if prec < parent_prec:
        return _wrap(text)
    if is_right and prec == parent_prec and parent_prec < 4:
        # Preserve tree shape and avoid changing semantics for -, /, implicit
        # multiplication, etc.
        op = node.get("op") if node.get("type") == "apply" else None
        if right_op in ("minus", "divide") or op in ("plus", "minus"):
            return _wrap(text)
        if right_op == "times" and op == "times":
            return _wrap(text)
    return text


def _render(node: Dict[str, Any]) -> str:
    if not isinstance(node, dict):
        raise InvalidInputError("AST node must be an object")
    t = node.get("type")
    if t == "number":
        return str(node.get("value", "0"))
    if t == "symbol":
        name = str(node.get("name", "x"))
        if name.startswith("\\"):
            return name
        if len(name) == 1:
            return name
        if name in ("|", ".", "?", "%"):
            return name
        return "\\mathrm{" + name + "}"
    if t == "text":
        return "\\text{" + str(node.get("value", "")) + "}"
    if t == "styled":
        style = str(node.get("style", "mathrm"))
        return "\\" + style + "{" + str(node.get("value", "")) + "}"
    if t == "chem":
        return "\\ce{" + str(node.get("value", "")) + "}"
    if t == "charge":
        return str(node.get("value", ""))
    if t == "empty":
        return ""
    if t == "sequence":
        return ", ".join(_render(x) for x in node.get("items", []))
    if t == "lines":
        return " \\\\ ".join(_render(x) for x in node.get("lines", []))
    if t == "equation":
        return _render(node["lhs"]) + " = " + _render(node["rhs"])
    if t == "relation":
        op = RELATION_RENDER.get(node.get("op", "eq"), "=")
        return _render(node["lhs"]) + " " + op + " " + _render(node["rhs"])
    if t == "relation_chain":
        parts: List[str] = []
        ops = node.get("ops", [])
        operands = node.get("operands", [])
        for idx, operand in enumerate(operands):
            if idx > 0:
                op = RELATION_RENDER.get(ops[idx - 1], "=")
                parts.append(" " + op + " ")
            parts.append(_render(operand))
        return "".join(parts)
    if t == "function":
        name = str(node.get("name", "f"))
        head = "\\" + name if name.isalpha() else name
        args = node.get("args", [])
        if not args:
            return head
        if len(args) == 1:
            arg = args[0]
            rendered = _render(arg)
            if arg.get("type") == "fence" and arg.get("open") == "(":
                return head + rendered
            if re.fullmatch(r"[A-Za-z0-9\\][A-Za-z0-9]*", rendered) and not rendered.startswith("\\"):
                return head + " " + rendered
            if re.fullmatch(r"\\[A-Za-z]+", rendered):
                return head + " " + rendered
            return head + " " + rendered if not rendered.startswith("(") else head + rendered
        return head + "(" + ", ".join(_render(a) for a in args) + ")"
    if t == "fence":
        return node.get("open", "(") + _render(node.get("body", {"type": "empty"})) + node.get("close", ")")
    if t == "matrix" or t == "aligned":
        env = node.get("env", "pmatrix" if t == "matrix" else "aligned")
        rows = node.get("rows", [])
        row_texts = [" & ".join(_render(cell) for cell in row) for row in rows]
        body = " \\\\ ".join(row_texts)
        return "\\begin{" + env + "} " + body + " \\end{" + env + "}"
    if t == "accent":
        accent = node.get("accent", "hat")
        return "\\" + accent + "{" + _render(node.get("base", {"type": "empty"})) + "}"
    if t == "largeop":
        op = node.get("op", "int")
        lower = node.get("lower")
        upper = node.get("upper")
        out = LARGEOP_RENDER.get(op, "\\" + op)
        if lower is not None:
            out += "_{" + _render(lower) + "}"
        if upper is not None:
            out += "^{" + _render(upper) + "}"
        body = node.get("body")
        if body is not None and not (body.get("type") == "empty"):
            out += " " + _render(body)
        if op in ("int", "oint", "iint", "iiint") and node.get("variable"):
            out += " d " + str(node["variable"])
        return out
    if t == "apply":
        op = node.get("op", "")
        args = node.get("args", [])
        if op == "plus":
            return " + ".join(_render_at(a, 1) for a in args)
        if op in ("minus", "pm", "mp"):
            if len(args) != 2:
                raise InvalidInputError(f"{op} expects 2 args")
            lhs = _render_at(args[0], 1)
            rhs = _render_at(args[1], 1, is_right=True, right_op=op)
            sym = {"minus": "-", "pm": r"\pm", "mp": r"\mp"}[op]
            return lhs + " " + sym + " " + rhs
        if op == "neg":
            inner = args[0] if args else {"type": "number", "value": "0"}
            rendered = _render_at(inner, 2)
            return "-" + rendered
        if op == "times" and node.get("implicit") is True:
            parts = [_render_at(a, 2) for a in args]
            out = ""
            for part in parts:
                if out and _need_space_join(out, part):
                    out += " "
                out += part
            return out
        if op in ("cdot", "times_explicit", "times", "div", "cup", "cap", "setminus"):
            if len(args) != 2:
                raise InvalidInputError(f"{op} expects 2 args")
            lhs = _render_at(args[0], 2)
            rhs = _render_at(args[1], 2, is_right=True, right_op=op)
            sym = {"cdot": r"\cdot", "times_explicit": r"\times",
                   "times": r"\cdot", "div": r"\div", "cup": r"\cup",
                   "cap": r"\cap", "setminus": r"\setminus"}[op]
            return lhs + " " + sym + " " + rhs
        if op == "divide":
            if len(args) != 2:
                raise InvalidInputError("divide expects 2 args")
            return r"\frac{" + _render(args[0]) + "}{" + _render(args[1]) + "}"
        if op == "binom":
            return r"\binom{" + _render(args[0]) + "}{" + _render(args[1]) + "}"
        if op == "sqrt":
            rad = _render(args[0])
            if node.get("index") is not None:
                return r"\sqrt[" + _render(node["index"]) + "]{" + rad + "}"
            return r"\sqrt{" + rad + "}"
        if op == "power":
            base, exp = args[0], args[1]
            if base.get("type") == "function" and len(base.get("args", [])) == 1:
                fn = base
                head = "\\" + str(fn["name"])
                arg = fn["args"][0]
                rendered_arg = _render(arg)
                if arg.get("type") == "fence" and arg.get("open") == "(":
                    tail = rendered_arg
                else:
                    tail = " " + rendered_arg
                return head + "^{" + _render(exp) + "}" + tail
            base_text = _render_at(base, 4)
            return base_text + "^{" + _render(exp) + "}"
        if op == "subscript":
            base, sub = args[0], args[1]
            return _render_at(base, 4) + "_{" + _render(sub) + "}"
        if op == "subsup":
            base, sub, sup = args[0], args[1], args[2]
            return _render_at(base, 4) + "_{" + _render(sub) + "}^{" + _render(sup) + "}"
        if op == "prime":
            base = args[0]
            return _render_at(base, 4) + "'" * int(node.get("count", 1))
        if op == "factorial":
            return _render_at(args[0], 4) + "!"
        raise InvalidInputError(f"unknown apply operator {op!r}")
    raise InvalidInputError(f"unknown AST node type {t!r}")


def to_latex(ast: Dict[str, Any]) -> str:
    """Canonical LaTeX serialisation of the AST."""
    return _render(ast)


# ---------------------------------------------------------------------------
# OpenMath-style bridge
# ---------------------------------------------------------------------------

_OPENMATH_OPS = {
    "plus": ("arith1", "plus"),
    "minus": ("arith1", "minus"),
    "neg": ("arith1", "unary_minus"),
    "times": ("arith1", "times"),
    "cdot": ("arith1", "times"),
    "times_explicit": ("arith1", "times"),
    "divide": ("arith1", "divide"),
    "div": ("arith1", "divide"),
    "power": ("arith1", "power"),
    "sqrt": ("arith1", "root"),
    "subscript": ("subscript", "subscript"),
    "subsup": ("subscript", "subsup"),
    "factorial": ("arith1", "factorial"),
    "prime": ("calculus1", "diff"),
    "binom": ("arith1", "binomial"),
    "eq": ("relation1", "eq"),
    "lt": ("relation1", "lt"),
    "gt": ("relation1", "gt"),
    "le": ("relation1", "leq"),
    "ge": ("relation1", "geq"),
    "ne": ("relation1", "neq"),
    "approx": ("relation1", "approx"),
    "equiv": ("relation1", "eq"),
    "to": ("arrow1", "to"),
    "implies": ("logic1", "implies"),
    "iff": ("logic1", "equivalent"),
    "in": ("set1", "in"),
    "notin": ("set1", "notin"),
    "subset": ("set1", "subset"),
    "subseteq": ("set1", "subset"),
    "cup": ("set1", "union"),
    "cap": ("set1", "intersect"),
    "int": ("calculus1", "int"),
    "oint": ("calculus1", "int"),
    "iint": ("calculus1", "int"),
    "iiint": ("calculus1", "int"),
    "sum": ("arith1", "sum"),
    "prod": ("arith1", "product"),
    "lim": ("limit1", "limit"),
    "ln": ("transc1", "ln"),
    "log": ("transc1", "log"),
    "exp": ("transc1", "exp"),
    "sin": ("transc1", "sin"),
    "cos": ("transc1", "cos"),
    "tan": ("transc1", "tan"),
    "pm": ("arith1", "plus"),
    "mp": ("arith1", "minus"),
}


def _oms(cd: str, name: str) -> Dict[str, Any]:
    return {"openmath": "OMS", "cd": cd, "name": name}


def _oma(op: Dict[str, Any], args: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"openmath": "OMA", "operator": op, "args": args}


def to_openmath(node: Dict[str, Any]) -> Dict[str, Any]:
    """Convert the compact AST into explicit OpenMath objects."""
    if not isinstance(node, dict):
        raise InvalidInputError("AST node must be an object")
    t = node.get("type")
    if t == "number":
        val = str(node.get("value", "0"))
        if re.fullmatch(r"[+-]?\d+", val):
            return {"openmath": "OMI", "value": int(val)}
        return {"openmath": "OMF", "value": val}
    if t == "symbol":
        name = str(node.get("name", "x"))
        if name.startswith("\\"):
            base = name[1:]
            cd = "transc1" if base in ("sin", "cos", "tan", "ln", "log", "exp") else "mathsym"
            return _oms(cd, base)
        return {"openmath": "OMV", "name": name}
    if t in ("text", "styled", "chem", "charge"):
        return _oms("chem1" if t == "charge" else "editor1", t) | {"value": node.get("value", "")}
    if t == "function":
        name = str(node.get("name", "f"))
        cd, nm = _OPENMATH_OPS.get(name, ("editor1", name))
        op = _oms(cd, nm)
        args = [to_openmath(a) for a in node.get("args", [])]
        return _oma(op, args)
    if t in ("equation", "relation"):
        opname = "eq" if t == "equation" else node.get("op", "eq")
        cd, nm = _OPENMATH_OPS.get(opname, ("relation1", opname))
        return _oma(_oms(cd, nm), [to_openmath(node["lhs"]), to_openmath(node["rhs"])])
    if t == "relation_chain":
        parts = [to_openmath(x) for x in node.get("operands", [])]
        ops = node.get("ops", [])
        out = parts[0]
        for idx in range(1, len(parts)):
            opname = ops[idx - 1] if idx - 1 < len(ops) else "eq"
            cd, nm = _OPENMATH_OPS.get(opname, ("relation1", opname))
            out = _oma(_oms(cd, nm), [out, parts[idx]])
        return out
    if t == "apply":
        op = node.get("op", "")
        cd, nm = _OPENMATH_OPS.get(op, ("editor1", op))
        args = [to_openmath(a) for a in node.get("args", [])]
        if op == "sqrt" and node.get("index") is not None:
            args = [to_openmath(node["index"])] + args
        return _oma(_oms(cd, nm), args)
    if t == "fence":
        return _oma(_oms("editor1", "fence"),
                    [{"openmath": "OMSTR", "value": node.get("open", "(")},
                     to_openmath(node.get("body", {"type": "empty"})),
                     {"openmath": "OMSTR", "value": node.get("close", ")")}])
    if t == "largeop":
        op = node.get("op", "int")
        cd, nm = _OPENMATH_OPS.get(op, ("editor1", op))
        args: List[Dict[str, Any]] = []
        if node.get("lower") is not None:
            args.append(to_openmath(node["lower"]))
        if node.get("upper") is not None:
            args.append(to_openmath(node["upper"]))
        args.append(to_openmath(node.get("body", {"type": "empty"})))
        if node.get("variable"):
            args.append({"openmath": "OMV", "name": node["variable"]})
        return _oma(_oms(cd, nm), args)
    if t == "matrix":
        rows = [[to_openmath(c) for c in row] for row in node.get("rows", [])]
        return {"openmath": "OMA", "operator": _oms("linalg2", node.get("env", "matrix")),
                "args": [{"openmath": "OMAT", "rows": rows}]}
    if t in ("sequence", "lines", "aligned"):
        key = "items" if t == "sequence" else ("lines" if t == "lines" else "rows")
        return {"openmath": "OMA", "operator": _oms("editor1", t),
                "args": [to_openmath(x) if isinstance(x, dict) else x
                         for x in node.get(key, [])]}
    if t == "empty":
        return {"openmath": "OMSTR", "value": ""}
    if t == "accent":
        return _oma(_oms("editor1", node.get("accent", "hat")),
                    [to_openmath(node.get("base", {"type": "empty"}))])
    return {"openmath": "OMSTR", "value": str(node)}


def make_equation(lhs: Dict[str, Any], rhs: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "equation", "op": "eq", "lhs": lhs, "rhs": rhs}


def walk(node: Any):
    """Yield every AST node (dict with a ``type`` key) depth-first."""
    if isinstance(node, dict):
        if "type" in node:
            yield node
        for key, value in node.items():
            if key in ("type", "op", "name", "value", "open", "close", "env",
                       "accent", "style", "count", "implicit", "index", "variable"):
                continue
            yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)


# ---------------------------------------------------------------------------
# OpenMath -> compact AST (inverse bridge)
# ---------------------------------------------------------------------------

_OPENMATH_REVERSE_REL = {
    "eq": "eq", "lt": "lt", "gt": "gt", "leq": "le", "geq": "ge",
    "neq": "ne", "approx": "approx",
}
_OPENMATH_FUNCTIONS = {"sin", "cos", "tan", "cot", "sec", "csc", "ln", "log",
                       "exp", "arcsin", "arccos", "arctan", "sinh", "cosh",
                       "tanh"}


def from_openmath(obj: Any) -> Dict[str, Any]:
    """Convert an OpenMath object produced by :func:`to_openmath` back to AST."""
    if not isinstance(obj, dict) or "openmath" not in obj:
        raise InvalidInputError("not an OpenMath object")
    kind = obj["openmath"]
    if kind == "OMI":
        return {"type": "number", "value": str(obj.get("value", 0))}
    if kind == "OMF":
        return {"type": "number", "value": str(obj.get("value", 0))}
    if kind == "OMV":
        return {"type": "symbol", "name": str(obj.get("name", "x"))}
    if kind == "OMSTR":
        val = str(obj.get("value", ""))
        return {"type": "empty"} if val == "" else {"type": "text", "value": val}
    if kind == "OMAT":
        return {"type": "matrix", "env": "matrix",
                "rows": [[from_openmath(c) for c in row] for row in obj.get("rows", [])]}
    if kind != "OMA":
        raise InvalidInputError(f"unsupported OpenMath kind {kind!r}")
    op = obj.get("operator") or {}
    cd = op.get("cd", "")
    name = op.get("name", "")
    raw_args = obj.get("args", [])
    if not isinstance(raw_args, list):
        raise InvalidInputError("OpenMath OMA args must be a list")
    args = [from_openmath(a) for a in raw_args]
    if cd == "editor1" and name in ("text", "styled", "chem", "charge"):
        value = op.get("value")
        if value is None and raw_args:
            value = raw_args[0].get("value", "") if isinstance(raw_args[0], dict) else raw_args[0]
        if name == "text":
            return {"type": "text", "value": str(value)}
        if name == "styled":
            return {"type": "styled", "style": "mathrm", "value": str(value)}
        if name == "chem":
            return {"type": "chem", "value": str(value)}
        return {"type": "charge", "value": str(value)}
    if cd == "relation1":
        if name not in _OPENMATH_REVERSE_REL:
            raise InvalidInputError(f"unsupported relation {name!r}")
        rel = _OPENMATH_REVERSE_REL[name]
        if len(args) != 2:
            raise InvalidInputError("relation requires two operands")
        if rel == "eq":
            return {"type": "equation", "op": "eq", "lhs": args[0], "rhs": args[1]}
        return {"type": "relation", "op": rel, "lhs": args[0], "rhs": args[1]}
    if cd == "logic1":
        if name == "implies" and len(args) == 2:
            return {"type": "relation", "op": "implies", "lhs": args[0], "rhs": args[1]}
        if name == "equivalent" and len(args) == 2:
            return {"type": "relation", "op": "iff", "lhs": args[0], "rhs": args[1]}
        raise InvalidInputError(f"unsupported logic operator {name!r}")
    if cd == "arith1":
        if name == "plus":
            if len(args) == 1:
                return args[0]
            return {"type": "apply", "op": "plus", "args": args}
        if name == "minus" and len(args) == 2:
            return {"type": "apply", "op": "minus", "args": args}
        if name == "unary_minus" and len(args) == 1:
            return {"type": "apply", "op": "neg", "args": args}
        if name == "times":
            return {"type": "apply", "op": "times", "args": args, "implicit": True}
        if name == "divide" and len(args) == 2:
            return {"type": "apply", "op": "divide", "args": args}
        if name == "power" and len(args) == 2:
            return {"type": "apply", "op": "power", "args": args}
        if name == "root" and len(args) in (1, 2):
            node: Dict[str, Any] = {"type": "apply", "op": "sqrt",
                                    "args": [args[-1]]}
            if len(args) == 2:
                node["index"] = args[0]
            return node
        if name == "factorial" and len(args) == 1:
            return {"type": "apply", "op": "factorial", "args": args}
        if name == "binomial" and len(args) == 2:
            return {"type": "apply", "op": "binom", "args": args}
        if name in ("sum", "product"):
            opname = "sum" if name == "sum" else "prod"
            if len(args) == 1:
                return {"type": "largeop", "op": opname, "lower": None, "upper": None,
                        "body": args[0]}
            if len(args) == 3:
                return {"type": "largeop", "op": opname, "lower": args[0],
                        "upper": args[1], "body": args[2]}
            if len(args) == 2:
                return {"type": "largeop", "op": opname, "lower": args[0],
                        "upper": None, "body": args[1]}
        raise InvalidInputError(f"unsupported arith1 operator {name!r}")
    if cd == "calculus1" and name == "int":
        if len(args) == 1:
            return {"type": "largeop", "op": "int", "lower": None, "upper": None,
                    "body": args[0]}
        if len(args) == 4:
            node = {"type": "largeop", "op": "int", "lower": args[0],
                    "upper": args[1], "body": args[2]}
            if args[3].get("type") == "symbol":
                node["variable"] = args[3]["name"]
            return node
        if len(args) == 3:
            last = args[-1]
            if last.get("type") == "symbol":
                return {"type": "largeop", "op": "int", "lower": args[0],
                        "upper": None, "body": args[1], "variable": last["name"]}
            return {"type": "largeop", "op": "int", "lower": args[0],
                    "upper": args[1], "body": args[2]}
        if len(args) == 2:
            node = {"type": "largeop", "op": "int", "lower": None, "upper": None,
                    "body": args[0]}
            if args[1].get("type") == "symbol":
                node["variable"] = args[1]["name"]
            return node
        raise InvalidInputError("unsupported calculus1.int arity")
    if cd == "limit1" and name == "limit":
        if not args:
            raise InvalidInputError("limit requires a body")
        if len(args) == 3:
            return {"type": "largeop", "op": "lim", "lower": args[0],
                    "upper": args[1], "body": args[2]}
        if len(args) == 2:
            return {"type": "largeop", "op": "lim", "lower": args[0],
                    "upper": None, "body": args[1]}
        return {"type": "largeop", "op": "lim", "lower": None, "upper": None,
                "body": args[0]}
    if cd == "transc1" and name in _OPENMATH_FUNCTIONS:
        return {"type": "function", "name": name, "args": args}
    if cd == "mathsym":
        return {"type": "symbol", "name": "\\" + name}
    if cd == "linalg2":
        return {"type": "matrix", "env": name, "rows": [
            [from_openmath(c) for c in row]
            for row in (raw_args[0].get("rows", []) if raw_args and isinstance(raw_args[0], dict) else [])
        ]}
    if cd == "editor1":
        if name == "fence":
            if len(args) == 3 and args[0].get("type") == "text" and args[2].get("type") == "text":
                return {"type": "fence", "open": args[0]["value"],
                        "close": args[2]["value"], "body": args[1]}
            if len(args) == 3 and raw_args[0].get("openmath") == "OMSTR":
                return {"type": "fence", "open": raw_args[0].get("value", "("),
                        "close": raw_args[2].get("value", ")"), "body": args[1]}
            raise InvalidInputError("malformed editor1.fence")
        if name in ("sequence", "lines", "aligned"):
            key = "rows" if name == "aligned" else ("lines" if name == "lines" else "items")
            return {"type": name, key: args}
        if name == "matrix":
            return {"type": "matrix", "env": "matrix", "rows": args}
        if name in ("overline", "underline", "hat", "bar", "vec", "dot", "ddot",
                    "tilde", "widehat", "widetilde", "overrightarrow", "overbrace",
                    "underbrace", "check", "breve", "mathring"):
            if len(args) != 1:
                raise InvalidInputError("accent requires one argument")
            return {"type": "accent", "accent": name, "base": args[0]}
        return {"type": "apply", "op": name, "args": args}
    raise InvalidInputError(f"unsupported OpenMath operator {cd}.{name}")


def openmath_to_latex(obj: Any) -> str:
    """Convert an OpenMath object back into canonical LaTeX."""
    return to_latex(from_openmath(obj))
