"""A small, strict tokenizer for mathematical expressions.

No ``eval`` or ``exec`` is ever used anywhere in eqgraph: input text is
tokenized here, parsed into a closed AST by :mod:`eqgraph.parser`, and compiled
to closures over a fixed operator/function whitelist.

Unicode that survives LaTeX normalization is handled lazily by the caller
(:func:`eqgraph.latexish.normalize_math`); the lexer itself is ASCII-only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from .errors import ParseError

MAX_INPUT_CHARS = 4000
MAX_TOKENS = 6000

_OPERATORS = set("+-*/^%!(),|")
_NUMBER_START = set("0123456789.")


@dataclass(frozen=True)
class Token:
    kind: str  # NUMBER | IDENT | OP | EOF
    value: str
    pos: int

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Token({self.kind}, {self.value!r}, {self.pos})"


def _is_ident_start(ch: str) -> bool:
    return ch.isalpha() or ch == "_"


def _is_ident_part(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def tokenize(text: str) -> list[Token]:
    """Tokenize *text* into a list ending with an EOF token.

    Raises :class:`ParseError` with a 1-based position on malformed input.
    """
    if not isinstance(text, str):
        raise ParseError("expression must be a string", code="parse_error")
    if len(text) > MAX_INPUT_CHARS:
        raise ParseError(
            f"expression too long ({len(text)} chars; limit {MAX_INPUT_CHARS})",
            code="input_too_long",
            position=1,
        )
    tokens: list[Token] = []
    i = 0
    n = len(text)
    while i < n:
        if len(tokens) >= MAX_TOKENS:
            raise ParseError("expression has too many tokens", position=i + 1)
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch in _NUMBER_START:
            start = i
            seen_dot = False
            seen_digit = False
            while i < n and (text[i].isdigit() or (text[i] == "." and not seen_dot)):
                if text[i] == ".":
                    seen_dot = True
                else:
                    seen_digit = True
                i += 1
            if not seen_digit:
                raise ParseError("malformed number '.'", position=start + 1)
            # Scientific notation only when followed by at least one digit.
            if i < n and text[i] in "eE":
                j = i + 1
                if j < n and text[j] in "+-":
                    j += 1
                k = j
                while k < n and text[k].isdigit():
                    k += 1
                if k > j:
                    i = k
            if i < n and text[i] == ".":
                raise ParseError("malformed number: multiple decimal points", position=i + 1)
            tokens.append(Token("NUMBER", text[start:i], start + 1))
            continue
        if _is_ident_start(ch):
            start = i
            i += 1
            while i < n and _is_ident_part(text[i]):
                i += 1
            tokens.append(Token("IDENT", text[start:i], start + 1))
            continue
        if ch == "*" and i + 1 < n and text[i + 1] == "*":
            tokens.append(Token("OP", "^", i + 1))
            i += 2
            continue
        if ch in _OPERATORS:
            tokens.append(Token("OP", ch, i + 1))
            i += 1
            continue
        raise ParseError(f"unexpected character {ch!r}", position=i + 1)
    tokens.append(Token("EOF", "", n + 1))
    return tokens


def iter_tokens(text: str) -> Iterator[Token]:
    yield from tokenize(text)
