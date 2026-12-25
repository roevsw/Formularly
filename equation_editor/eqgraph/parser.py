"""Recursive-descent / Pratt parser producing a closed expression AST.

Supported syntax
----------------
* numbers (including ``1.5e-3``), named constants ``pi``, ``e``, ``tau``, ``phi``
* variables (validated against an allowed set by :func:`parse_expression`)
* ``+ - * / % ^`` with standard precedence, ``^`` right-associative,
  ``**`` accepted as an alias for ``^``
* unary ``+``/``-``, postfix factorial ``!``, absolute-value bars ``|x|``
* implicit multiplication: ``2x``, ``3(x+1)``, ``(x+1)(x-1)``, ``2sin(x)``,
  ``x y``, ``2pi``
* function calls from a fixed whitelist (``sin``, ``cos``, ``sqrt``, ``ln``,
  ``log`` (base 10 unless a second argument is given), ``abs``, ``min``,
  ``max``, ``atan2``, ...).  A known function name may also be applied without
  parentheses to a primary expression: ``sin x`` -> ``sin(x)``.

The AST is intentionally small and JSON-serializable via :func:`ast_to_dict`
and :func:`ast_to_string`.  Nothing in this module can execute arbitrary code.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Union

from .errors import ParseError
from .lexer import Token, tokenize

MAX_DEPTH = 80
MAX_NODES = 4000

# Function name -> (min_arity, max_arity)
FUNCTION_ARITIES: dict[str, tuple[int, int | None]] = {
    "sin": (1, 1), "cos": (1, 1), "tan": (1, 1),
    "asin": (1, 1), "acos": (1, 1), "atan": (1, 1), "atan2": (2, 2),
    "arcsin": (1, 1), "arccos": (1, 1), "arctan": (1, 1),
    "sinh": (1, 1), "cosh": (1, 1), "tanh": (1, 1),
    "asinh": (1, 1), "acosh": (1, 1), "atanh": (1, 1),
    "sec": (1, 1), "csc": (1, 1), "cot": (1, 1),
    "exp": (1, 1), "ln": (1, 1), "log": (1, 2), "log10": (1, 1),
    "log2": (1, 1), "sqrt": (1, 1), "cbrt": (1, 1),
    "abs": (1, 1), "sign": (1, 1), "sgn": (1, 1),
    "floor": (1, 1), "ceil": (1, 1), "round": (1, 1), "trunc": (1, 1),
    "min": (2, None), "max": (2, None), "hypot": (2, None),
    "gamma": (1, 1), "erf": (1, 1), "erfc": (1, 1),
    "pow": (2, 2), "mod": (2, 2),
}

FUNCTIONS: frozenset[str] = frozenset(FUNCTION_ARITIES)
CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
    "phi": (1.0 + math.sqrt(5.0)) / 2.0,
}

# Binding powers: (left, right).  Higher binds tighter.
_INFIX_BP: dict[str, tuple[int, int]] = {
    "+": (10, 11),
    "-": (10, 11),
    "*": (20, 21),
    "/": (20, 21),
    "%": (20, 21),
    "^": (40, 40),
}
_PREFIX_BP = 30  # unary +/-, looser than ^ so -x^2 == -(x^2)
_POSTFIX_BP = 50  # factorial
_IMPLICIT_MUL_BP = 20


# --------------------------------------------------------------------------
# AST nodes
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Num:
    value: float


@dataclass(frozen=True)
class Var:
    name: str


@dataclass(frozen=True)
class Unary:
    op: str  # '+', '-', '!'
    operand: "Node"


@dataclass(frozen=True)
class Binary:
    op: str  # '+', '-', '*', '/', '%', '^'
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class Call:
    name: str
    args: tuple["Node", ...]


Node = Union[Num, Var, Unary, Binary, Call]

_PRIMARY_START_KINDS = {"NUMBER", "IDENT"}
_PRIMARY_START_OPS = {"(", "|"}


def _node_count(node: Node) -> int:
    if isinstance(node, (Num, Var)):
        return 1
    if isinstance(node, Unary):
        return 1 + _node_count(node.operand)
    if isinstance(node, Binary):
        return 1 + _node_count(node.left) + _node_count(node.right)
    if isinstance(node, Call):
        return 1 + sum(_node_count(a) for a in node.args)
    raise TypeError(f"not an AST node: {node!r}")  # pragma: no cover


def variables_of(node: Node) -> set[str]:
    """Return the set of free variable names in *node*."""
    out: set[str] = set()
    stack: list[Node] = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Var):
            if cur.name not in CONSTANTS:
                out.add(cur.name)
        elif isinstance(cur, Unary):
            stack.append(cur.operand)
        elif isinstance(cur, Binary):
            stack.append(cur.left)
            stack.append(cur.right)
        elif isinstance(cur, Call):
            stack.extend(cur.args)
    return out


def ast_to_dict(node: Node) -> dict:
    """Convert an AST into a JSON-serializable OpenMath-like dictionary."""
    if isinstance(node, Num):
        return {"type": "number", "value": node.value}
    if isinstance(node, Var):
        return {"type": "variable", "name": node.name}
    if isinstance(node, Unary):
        return {"type": "unary", "op": node.op, "operand": ast_to_dict(node.operand)}
    if isinstance(node, Binary):
        return {
            "type": "binary",
            "op": node.op,
            "left": ast_to_dict(node.left),
            "right": ast_to_dict(node.right),
        }
    if isinstance(node, Call):
        return {"type": "function", "name": node.name, "args": [ast_to_dict(a) for a in node.args]}
    raise TypeError(f"not an AST node: {node!r}")  # pragma: no cover


def _prec(node: Node) -> int:
    if isinstance(node, Binary):
        return _INFIX_BP.get(node.op, (0, 0))[0]
    if isinstance(node, Unary):
        return _POSTFIX_BP if node.op == "!" else _PREFIX_BP
    return 100


def _fmt_num(value: float) -> str:
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


def ast_to_string(node: Node) -> str:
    """Render an AST back to a minimal, unambiguously parsed infix string."""
    if isinstance(node, Num):
        # Negative numeric literals must be parenthesised so that they remain
        # a single primary under operators such as '^' ((-1)^2 vs -1^2).
        if node.value < 0 or (node.value == 0 and math.copysign(1.0, node.value) < 0):
            return f"({_fmt_num(node.value)})"
        return _fmt_num(node.value)
    if isinstance(node, Var):
        return node.name
    if isinstance(node, Unary):
        inner = ast_to_string(node.operand)
        if node.op == "!":
            need = isinstance(node.operand, (Unary, Binary)) and _prec(node.operand) < _POSTFIX_BP
            return f"({inner})!" if need else f"{inner}!"
        # Unary binds looser than ^ so -x^2 stays -(x^2); wrap looser operands
        # such as -(x+1) or -(x*y) to preserve meaning on round trip.
        need = isinstance(node.operand, (Unary, Binary)) and _prec(node.operand) < _PREFIX_BP
        if need:
            inner = f"({inner})"
        if node.op == "-":
            return f"-{inner}"
        return f"+{inner}"
    if isinstance(node, Call):
        return f"{node.name}({', '.join(ast_to_string(a) for a in node.args)})"
    if isinstance(node, Binary):
        p = _prec(node)
        left = node.left
        right = node.right
        ls = ast_to_string(left)
        rs = ast_to_string(right)
        # Left operand needs parens if it binds looser than this operator,
        # or if it is itself a power under a power: (a^b)^c != a^b^c.
        if _prec(left) < p or (node.op == "^" and isinstance(left, Binary) and left.op == "^"):
            ls = f"({ls})"
        # Right operand needs parens if looser, or equal precedence for
        # non-associative cases ('-' and '/' and left-assoc ops).
        rp = _prec(right)
        if rp < p:
            rs = f"({rs})"
        elif rp == p and node.op in {"-", "/", "%"}:
            rs = f"({rs})"
        elif rp == p and node.op == "^" and isinstance(right, Binary):
            # a^(b^c) is right-associative, no parens needed; but a^(b*c) needs
            # them (handled by rp < p).  For a^b^c round trip stays a^b^c.
            pass
        # Unary minus on the right of ^ or * may need parens: 2^-3 parses fine.
        text = f"{ls}{node.op}{rs}"
        return text
    raise TypeError(f"not an AST node: {node!r}")  # pragma: no cover


# --------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------
class _Parser:
    def __init__(self, tokens: list[Token], allowed_variables: Iterable[str] | None):
        self.tokens = tokens
        self.i = 0
        self.nodes = 0
        self.depth = 0
        if allowed_variables is None:
            self.allowed: frozenset[str] | None = None
        else:
            self.allowed = frozenset(allowed_variables)

    # -- token helpers -----------------------------------------------------
    def peek(self) -> Token:
        return self.tokens[self.i]

    def next(self) -> Token:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def at_op(self, value: str) -> bool:
        tok = self.peek()
        return tok.kind == "OP" and tok.value == value

    def expect_op(self, value: str) -> Token:
        tok = self.peek()
        if tok.kind == "OP" and tok.value == value:
            self.i += 1
            return tok
        got = "end of input" if tok.kind == "EOF" else repr(tok.value)
        raise ParseError(f"expected '{value}' but found {got}", position=tok.pos)

    def _bump(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ParseError(
                f"expression is too complex (more than {MAX_NODES} AST nodes)"
            )

    def _enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ParseError(f"expression nesting is too deep (limit {MAX_DEPTH})")

    def _leave(self) -> None:
        self.depth -= 1

    # -- grammar -----------------------------------------------------------
    def parse(self) -> Node:
        if self.peek().kind == "EOF":
            raise ParseError("empty expression", position=1)
        node = self.parse_expr(0)
        tok = self.peek()
        if tok.kind != "EOF":
            raise ParseError(f"unexpected token {tok.value!r}", position=tok.pos)
        return node

    def _starts_primary(self, tok: Token) -> bool:
        return tok.kind in _PRIMARY_START_KINDS or (
            tok.kind == "OP" and tok.value in _PRIMARY_START_OPS
        )

    def parse_expr(self, min_bp: int) -> Node:
        self._enter()
        try:
            left = self.parse_prefix()
            while True:
                tok = self.peek()
                # Postfix factorial
                if tok.kind == "OP" and tok.value == "!":
                    if _POSTFIX_BP < min_bp:
                        break
                    self.next()
                    self._bump()
                    left = Unary("!", left)
                    continue
                # Explicit infix operator
                if tok.kind == "OP" and tok.value in _INFIX_BP:
                    lbp, rbp = _INFIX_BP[tok.value]
                    if lbp < min_bp:
                        break
                    self.next()
                    right = self.parse_expr(rbp)
                    self._bump()
                    left = Binary(tok.value, left, right)
                    continue
                # Implicit multiplication: juxtaposition of a primary.
                # '|' is excluded: it closes an absolute-value group.
                if tok.kind in ("NUMBER", "IDENT") or (tok.kind == "OP" and tok.value == "("):
                    lbp = _IMPLICIT_MUL_BP
                    if lbp < min_bp:
                        break
                    # Do not treat a following '|' as implicit multiplication:
                    # '|' is only accepted in prefix position above, so this
                    # branch is never reached for '|' unless allowed here.
                    right = self.parse_expr(lbp + 1)
                    self._bump()
                    left = Binary("*", left, right)
                    continue
                break
            return left
        finally:
            self._leave()

    def parse_prefix(self) -> Node:
        tok = self.peek()
        if tok.kind == "OP" and tok.value in ("+", "-"):
            self.next()
            self._bump()
            operand = self.parse_expr(_PREFIX_BP)
            return Unary(tok.value, operand)
        if tok.kind == "OP" and tok.value == "(":
            self.next()
            node = self.parse_expr(0)
            self.expect_op(")")
            return node
        if tok.kind == "OP" and tok.value == "|":
            self.next()
            node = self.parse_expr(0)
            self.expect_op("|")
            self._bump()
            return Call("abs", (node,))
        if tok.kind == "NUMBER":
            self.next()
            self._bump()
            try:
                value = float(tok.value)
            except ValueError:  # pragma: no cover - lexer guarantees format
                raise ParseError(f"invalid number {tok.value!r}", position=tok.pos)
            if math.isinf(value):
                raise ParseError(f"number out of range: {tok.value!r}", position=tok.pos)
            return Num(value)
        if tok.kind == "IDENT":
            return self.parse_identifier()
        got = "end of input" if tok.kind == "EOF" else repr(tok.value)
        raise ParseError(f"unexpected {got}", position=tok.pos)

    def parse_identifier(self) -> Node:
        tok = self.next()
        name = tok.value
        lower = name.lower()
        # Known function, with or without parentheses.
        if lower in FUNCTIONS:
            lo, hi = FUNCTION_ARITIES[lower]
            if self.at_op("("):
                self.next()
                args: list[Node] = []
                if not self.at_op(")"):
                    while True:
                        args.append(self.parse_expr(0))
                        if self.at_op(","):
                            self.next()
                            continue
                        break
                self.expect_op(")")
                if len(args) < lo or (hi is not None and len(args) > hi):
                    if hi is None:
                        arity = f"at least {lo}"
                    elif lo == hi:
                        arity = str(lo)
                    else:
                        arity = f"{lo} to {hi}"
                    raise ParseError(
                        f"function '{lower}' expects {arity} argument(s), got {len(args)}",
                        position=tok.pos,
                    )
                self._bump()
                return Call(lower, tuple(args))
            # Bare application: sin x, cos 2x (binds to a unary/power primary).
            if lo == 1 and hi == 1 and self._starts_primary(self.peek()):
                arg = self.parse_expr(_PREFIX_BP)
                self._bump()
                return Call(lower, (arg,))
            raise ParseError(
                f"function '{lower}' must be followed by '(' or an argument",
                position=tok.pos,
            )
        # An identifier followed by '(' is multiplication when the identifier
        # is an allowed variable (e.g. x(x+1)); otherwise it is almost
        # certainly a typo'd function and deserves a clear error.
        if self.at_op("(") and name not in CONSTANTS:
            if self.allowed is None or name in self.allowed:
                self._bump()
                return Var(name)
            raise ParseError(
                f"unknown function '{name}' (supported: {', '.join(sorted(FUNCTIONS))})",
                position=tok.pos,
            )
        if name in CONSTANTS:
            self._bump()
            return Var(name)
        if self.allowed is not None and name not in self.allowed:
            allowed = ", ".join(sorted(self.allowed)) or "(none)"
            raise ParseError(
                f"unknown variable or function '{name}' (allowed variables: {allowed})",
                position=tok.pos,
            )
        self._bump()
        return Var(name)


def parse_expression(text: str, variables: Iterable[str] | None = None) -> Node:
    """Parse *text* into an AST.

    ``variables`` restricts the free variables that may appear (``None`` means
    accept any identifier, which is only useful for introspection).
    """
    cleaned = normalize_text(text)
    tokens = tokenize(cleaned)
    parser = _Parser(tokens, variables)
    node = parser.parse()
    return node


def normalize_text(text: str) -> str:
    """Auto-detect LaTeX/Unicode math and normalize it to ASCII infix."""
    from .latexish import looks_like_latex, normalize_math

    if not isinstance(text, str):
        raise ParseError("expression must be a string")
    stripped = text.strip()
    if not stripped:
        raise ParseError("empty expression", position=1)
    if looks_like_latex(stripped):
        return normalize_math(stripped)
    return stripped


def collect_functions(node: Node) -> set[str]:
    """Names of all functions called in *node* (diagnostics helper)."""
    out: set[str] = set()
    stack: list[Node] = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Call):
            out.add(cur.name)
            stack.extend(cur.args)
        elif isinstance(cur, Unary):
            stack.append(cur.operand)
        elif isinstance(cur, Binary):
            stack.append(cur.left)
            stack.append(cur.right)
    return out
