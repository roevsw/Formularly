"""Word UnicodeMath codec for Formularly's equation AST (standard library only).

``UnicodeMath`` is the linear equation syntax Microsoft Office builds up into
professional equations (Unicode Technical Note 28).  This module converts
between that syntax and the JSON AST used by Formularly's editor
(``app/js/core/ast.js``) so equations can be typed or pasted as linear text,
and so a Formularly equation can be emitted as linear source for Word's
equation area or a "Convert to Word equation" command.

    >>> from unicodemath import from_unicodemath, to_unicodemath
    >>> doc = from_unicodemath("a/(b+c) + sqrt(x_1^2)")
    >>> to_unicodemath(doc)
    'a/(b+c)+√(x_1^2)'

The serialiser emits syntax Word's Math AutoCorrect accepts: ``/`` fractions,
``√(...)`` and ``√(n&x)`` radicals, ``_``/``^`` scripts, ``∑_(k=1)^n``
operators, ``\\matrix(a&b@c&d)`` matrices, ``\\eqarray`` rows, ``\\cases``,
``\\hat(...)`` accents, ``\\overbar``/``\\underbar``/``\\overbrace``, ``\\rect``
boxes, ``"quoted text"`` and Unicode math alphanumerics for styled letters.
Constructs a linear format cannot express (chemistry drawings, matrix partition
lines, colours, custom fraction variants) degrade to their closest linear form;
see README.md for the exact mapping.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:  # package import (equation_editor.eqbridge) or standalone module
    from . import linear_common as C
except ImportError:  # pragma: no cover
    import linear_common as C


class UnicodeMathError(ValueError):
    """Raised for malformed input when ``strict=True``."""

    def __init__(self, message: str, pos: Optional[int] = None):
        super().__init__(message if pos is None else '%s at %d' % (message, pos))
        self.pos = pos


# ---------------------------------------------------------------------------
# Unicode math alphanumeric alphabets
# ---------------------------------------------------------------------------
_ALNUM_TO_BASE: Dict[str, Tuple[str, Optional[str], Optional[str]]] = {}
_BASE_TO_ALNUM: Dict[Tuple[str, Optional[str], Optional[str]], str] = {}


def _add_block(start: int, base_chars: str, role: Optional[str], style: Optional[str]) -> None:
    for i, ch in enumerate(base_chars):
        cp = chr(start + i)
        _ALNUM_TO_BASE[cp] = (ch, role, style)
        _BASE_TO_ALNUM.setdefault((ch, role, style), cp)


_UPPER = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
_LOWER = 'abcdefghijklmnopqrstuvwxyz'
_DIGITS = '0123456789'
_add_block(0x1D400, _UPPER, 'vector', None)
_add_block(0x1D41A, _LOWER, 'vector', None)
_add_block(0x1D434, _UPPER, 'variable', 'italic')
_add_block(0x1D44E, _LOWER, 'variable', 'italic')
_add_block(0x1D468, _UPPER, 'tensor', None)
_add_block(0x1D482, _LOWER, 'tensor', None)
_add_block(0x1D49C, _UPPER, 'script', None)
_add_block(0x1D4B6, _LOWER, 'script', None)
_add_block(0x1D4D0, _UPPER, 'script', 'bold')
_add_block(0x1D4EA, _LOWER, 'script', 'bold')
_add_block(0x1D504, _UPPER, 'fraktur', None)
_add_block(0x1D51E, _LOWER, 'fraktur', None)
_add_block(0x1D538, _UPPER, 'blackboard', None)
_add_block(0x1D552, _LOWER, 'blackboard', None)
_add_block(0x1D5A0, _UPPER, 'sans', None)
_add_block(0x1D5BA, _LOWER, 'sans', None)
_add_block(0x1D5D4, _UPPER, 'sans', 'bold')
_add_block(0x1D5EE, _LOWER, 'sans', 'bold')
_add_block(0x1D670, _UPPER, 'mono', None)
_add_block(0x1D68A, _LOWER, 'mono', None)
_add_block(0x1D7CE, _DIGITS, 'number', 'bold')
_add_block(0x1D7D8, _DIGITS, 'blackboard', None)
_add_block(0x1D7E2, _DIGITS, 'sans', None)
_add_block(0x1D7EC, _DIGITS, 'sans', 'bold')
_add_block(0x1D7F6, _DIGITS, 'mono', None)
# Letterlike holes of the script/fraktur/double-struck alphabets.
_HOLES = {
    'ℬ': ('B', 'script', None), 'ℰ': ('E', 'script', None), 'ℱ': ('F', 'script', None),
    'ℋ': ('H', 'script', None), 'ℐ': ('I', 'script', None), 'ℒ': ('L', 'script', None),
    'ℳ': ('M', 'script', None), 'ℛ': ('R', 'script', None), 'ℯ': ('e', 'script', None),
    'ℊ': ('g', 'script', None), 'ℴ': ('o', 'script', None), 'ℎ': ('h', 'variable', 'italic'),
    'ℭ': ('C', 'fraktur', None), 'ℌ': ('H', 'fraktur', None), 'ℑ': ('I', 'fraktur', None),
    'ℜ': ('R', 'fraktur', None), 'ℨ': ('Z', 'fraktur', None),
    'ℂ': ('C', 'blackboard', None), 'ℍ': ('H', 'blackboard', None),
    'ℕ': ('N', 'blackboard', None), 'ℙ': ('P', 'blackboard', None),
    'ℚ': ('Q', 'blackboard', None), 'ℝ': ('R', 'blackboard', None),
    'ℤ': ('Z', 'blackboard', None),
}
for _cp, (_base, _role, _style) in _HOLES.items():
    _ALNUM_TO_BASE[_cp] = (_base, _role, _style)
    _BASE_TO_ALNUM[(_base, _role, _style)] = _cp


def _styled_char(ch: str, n: Dict[str, Any]) -> str:
    """Encode a single letter/digit as a Unicode math alphanumeric if styled."""
    if len(ch) != 1:
        return ch
    role = n.get('role')
    style = n.get('style')
    if ch.isascii() and ch.isalpha():
        if style in ('bold', 'bold-italic') or role in ('vector', 'matrix', 'tensor'):
            if style in ('bolditalic', 'bold-italic') or role == 'tensor':
                cp = _BASE_TO_ALNUM.get((ch, 'tensor', None))
            else:
                cp = _BASE_TO_ALNUM.get((ch, 'vector', None))
            if cp:
                return cp
        if style == 'italic':
            cp = _BASE_TO_ALNUM.get((ch, 'variable', 'italic'))
            if cp:
                return cp
        if role in ('blackboard', 'fraktur', 'script', 'sans', 'mono'):
            cp = _BASE_TO_ALNUM.get((ch, role, style if role in ('sans', 'script') and style == 'bold' else None))
            if cp:
                return cp
        return ch
    if ch.isdigit():
        if style in ('bold',) or role in ('vector', 'matrix'):
            return _BASE_TO_ALNUM.get((ch, 'number', 'bold'), ch)
        if role == 'blackboard':
            return _BASE_TO_ALNUM.get((ch, 'blackboard', None), ch)
        if role == 'sans':
            return _BASE_TO_ALNUM.get((ch, 'sans', 'bold' if style == 'bold' else None), ch)
        if role == 'mono':
            return _BASE_TO_ALNUM.get((ch, 'mono', None), ch)
        return ch
    return ch


# ---------------------------------------------------------------------------
# Character tables
# ---------------------------------------------------------------------------
BINREL = set('+−-±∓×÷·⋅∗*∘∙=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺,;:')
BIN_ONLY = set('+−-±∓×÷·⋅∗*∘∙∪∩∨∧∖⊎')
REL_ONLY = set('=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺')
OPENERS = {'(': ')', '[': ']', '{': '}', '⟨': '⟩', '⌊': '⌋', '⌈': '⌉', '⟦': '⟧'}
CLOSERS = set(')]}⟩⌋⌉⟧')
SUP_MAP = {
    '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6',
    '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '−', '⁼': '=', '⁽': '(',
    '⁾': ')', 'ⁿ': 'n', 'ⁱ': 'i', 'ᵃ': 'a', 'ᵇ': 'b', 'ᶜ': 'c', 'ᵈ': 'd',
    'ᵏ': 'k', 'ˣ': 'x', 'ʸ': 'y', 'ᶻ': 'z',
}
SUB_MAP = {
    '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6',
    '₇': '7', '₈': '8', '₉': '9', '₊': '+', '₋': '−', '₌': '=', '₍': '(',
    '₎': ')', 'ₐ': 'a', 'ₑ': 'e', 'ₒ': 'o', 'ₓ': 'x', 'ₕ': 'h', 'ₖ': 'k',
    'ₗ': 'l', 'ₘ': 'm', 'ₙ': 'n', 'ₚ': 'p', 'ₛ': 's', 'ₜ': 't', 'ᵢ': 'i',
    'ⱼ': 'j',
}
SPACE_CHARS = {
    '\u2009': 'thin', '\u205f': 'medium', '\u2005': 'thick', '\u2003': 'quad',
    '\u200b': 'negthin', '\u2004': 'custom', '\u2002': 'custom', '\u200a': 'custom',
    '\u202f': 'thin', '\u00a0': 'custom',
}
WIDTH_TO_CHAR = {
    'thin': '\u2009', 'medium': '\u205f', 'thick': '\u2005', 'quad': '\u2003',
    'negthin': '\u200b',
}
COMBINING_ACCENTS = {
    '\u0302': 'hat', '\u0303': 'tilde', '\u0304': 'bar', '\u0305': 'bar',
    '\u20d7': 'vec', '\u20d6': 'overleftarrow', '\u20e1': 'overleftrightarrow',
    '\u0307': 'dot', '\u0308': 'ddot', '\u20db': 'dddot', '\u030c': 'check',
    '\u0306': 'breve', '\u030a': 'ring', '\u0301': 'acute', '\u0300': 'grave',
    '\u0332': 'underline',
}
ALIASES = {
    'begin': '〖', 'end': '〗', 'open': '├', 'close': '┤', 'naryand': '▒', 'of': '▒',
    'above': '┴', 'below': '┬', 'vbar': '│', 'middle': '║', 'atop': '¦',
    'choose': '⒞', 'sdiv': '⁄', 'ldiv': '∕', 'sqrt': '√', 'cbrt': '∛',
    'qdrt': '∜', 'overbar': '¯', 'underbar': '▁', 'box': '□', 'rect': '▭',
    'matrix': '■', 'pmatrix': '⒨', 'bmatrix': 'ⓢ', 'Bmatrix': 'Ⓢ',
    'vmatrix': '⒱', 'Vmatrix': '⒩', 'cases': 'Ⓒ', 'eqarray': '█', 'array': '■',
}
MATRIX_GLYPHS = {
    '■': ('matrix', None), '⒨': ('pmatrix', 'paren'), 'ⓢ': ('bmatrix', 'bracket'),
    'Ⓢ': ('Bmatrix', 'brace'), '⒱': ('vmatrix', 'bar'), '⒩': ('Vmatrix', 'norm'),
    'Ⓒ': ('cases', 'braceLeft'), '█': ('eqarray', None),
}
ACCENT_COMMANDS = {
    'hat': 'hat', 'widehat': 'widehat', 'tilde': 'tilde', 'widetilde': 'widetilde',
    'bar': 'bar', 'vec': 'vec', 'dot': 'dot', 'ddot': 'ddot', 'dddot': 'dddot',
    'check': 'check', 'breve': 'breve', 'mathring': 'ring', 'ring': 'ring',
    'acute': 'acute', 'grave': 'grave', 'overrightarrow': 'overrightarrow',
    'overleftarrow': 'overleftarrow', 'overleftrightarrow': 'overleftrightarrow',
    'underrightarrow': 'underarrow', 'underleftarrow': 'underleftarrow',
    'underarrow': 'underarrow', 'underdot': 'underdot', 'undertilde': 'undertilde',
    'not': 'not',
}
OVERUNDER_COMMANDS = {
    'overline': 'overline', 'overbar': 'overline', 'underline': 'underline',
    'underbar': 'underline', 'overbrace': 'overbrace', 'underbrace': 'underbrace',
    'overparen': 'overbrace', 'underparen': 'underbrace', 'overbracket': 'overbrace',
    'underbracket': 'underbrace', 'overarrow': 'overarrow', 'underarrow': 'underarrow',
}
ACCENT_TO_COMMAND = {v: k for k, v in ACCENT_COMMANDS.items()}
ACCENT_TO_COMMAND.update({'ring': 'mathring', 'underarrow': 'underrightarrow',
                          'underleftarrow': 'underleftarrow'})
OVERUNDER_TO_COMMAND = {
    'overline': 'overbar', 'underline': 'underbar', 'overbrace': 'overbrace',
    'underbrace': 'underbrace', 'overarrow': 'overarrow', 'underarrow': 'underarrow',
}
STYLE_COMMANDS = {
    'mathbf': 'vector', 'boldsymbol': 'vector', 'bm': 'vector', 'mathit': 'variable',
    'mathrm': 'function', 'mathbb': 'blackboard', 'mathcal': 'script',
    'mathscr': 'script', 'mathfrak': 'fraktur', 'mathsf': 'sans', 'mathtt': 'mono',
    'mathbfit': 'tensor', 'mathnormal': None,
}
ESCAPE_CHARS = set('\\()[]{}|^_/&@#"\'%$~`¦⁄∕√∛∜■█⒨ⓢⓈ⒱⒩Ⓒ▭□¯▁├┤〖〗┴┬▒')


def _is_alnum_char(ch: str) -> bool:
    return ch.isalnum() and ch not in ''


def _is_operand_char(ch: str) -> bool:
    if not ch:
        return False
    if ch in _ALNUM_TO_BASE:
        return True
    if ch == '∞' or ch in 'ⅅⅆⅇⅈⅉ':
        return True
    return ch.isalnum()


def _is_run_item(nodes: Sequence[Dict[str, Any]]) -> bool:
    if not nodes:
        return False
    for n in nodes:
        if not isinstance(n, dict) or n.get('type') != 'char':
            return False
        v = n.get('value') or ''
        if len(v) != 1 or not _is_operand_char(v):
            return False
    return True


def _starts_factor(ch: str) -> bool:
    if not ch:
        return False
    if _is_operand_char(ch):
        return True
    return ch in OPENERS or ch in '|‖〖\\√∛∜▭□¯▁"' or ch in MATRIX_GLYPHS or ch in C.OP_CHAR_TO_CMD


def _decode_run(run: str) -> List[Dict[str, Any]]:
    nodes: List[Dict[str, Any]] = []
    for ch in run:
        if ch in _ALNUM_TO_BASE:
            base, role, style = _ALNUM_TO_BASE[ch]
            nodes.append(C.char(base, role, style=style))
        else:
            nodes.append(C.char(ch))
    return nodes


def _strip_quotes(s: str) -> str:
    return s


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------
class UnicodeMathParser:
    def __init__(self, source: str, *, style: str = 'display', strict: bool = False):
        self.source = str(source if source is not None else '')
        self.style = style
        self.strict = strict
        self.warnings: List[str] = []
        self.src = self._preprocess(self.source)
        self.pos = 0
        self.n = len(self.src)
        self.stop_stack: List[str] = []

    # -- preprocessing ------------------------------------------------------
    def _preprocess(self, src: str) -> str:
        """Expand control-word aliases outside quoted text."""
        out: List[str] = []
        i = 0
        n = len(src)
        in_quote = False
        while i < n:
            ch = src[i]
            if ch == '"':
                in_quote = not in_quote
                out.append(ch)
                i += 1
                continue
            if in_quote:
                out.append(ch)
                i += 1
                continue
            if ch == '\\' and i + 1 < n and (src[i + 1].isascii() and src[i + 1].isalpha()):
                j = i + 1
                while j < n and src[j].isascii() and src[j].isalpha():
                    j += 1
                name = src[i + 1:j]
                if name in ALIASES:
                    out.append(ALIASES[name])
                    i = j
                    continue
                out.append(src[i:j])
                i = j
                continue
            out.append(ch)
            i += 1
        return ''.join(out)

    # -- helpers ------------------------------------------------------------
    def eof(self) -> bool:
        return self.pos >= self.n

    def peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        return self.src[idx] if 0 <= idx < self.n else ''

    def startswith(self, s: str) -> bool:
        return self.src.startswith(s, self.pos)

    def warn(self, msg: str) -> None:
        if self.strict:
            raise UnicodeMathError(msg, self.pos)
        self.warnings.append(msg)

    def skip_ws(self) -> None:
        while self.pos < self.n and self.src[self.pos] in ' \t\r\n':
            self.pos += 1

    def _read_control_name(self) -> str:
        """Read a control word after ``\\``; returns letters or a single char."""
        assert self.peek() == '\\'
        self.pos += 1
        if self.pos >= self.n:
            return ''
        ch = self.src[self.pos]
        if ch.isascii() and ch.isalpha():
            j = self.pos
            while j < self.n and self.src[j].isascii() and self.src[j].isalpha():
                j += 1
            name = self.src[self.pos:j]
            self.pos = j
            return name
        self.pos += 1
        return ch

    def _read_raw_balanced(self, open_ch: Optional[str] = None) -> Optional[str]:
        """Read a balanced ``(...)``/``{...}``/``[...]`` group, returning inside text."""
        self.skip_ws()
        ch = self.peek()
        if open_ch is None:
            if ch not in ('(', '{', '['):
                return None
            open_ch = ch
        if ch != open_ch:
            return None
        close_ch = {'(': ')', '{': '}', '[': ']'}.get(open_ch, ')')
        self.pos += 1
        depth = 1
        start = self.pos
        in_quote = False
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == '"' and open_ch != '"':
                in_quote = not in_quote
            elif not in_quote:
                if c == open_ch:
                    depth += 1
                elif c == close_ch:
                    depth -= 1
                    if depth == 0:
                        content = self.src[start:self.pos]
                        self.pos += 1
                        return content
            self.pos += 1
        self.warn('unclosed %s%s' % (open_ch, close_ch))
        return self.src[start:self.pos]

    def _split_top(self, text: str, sep: str) -> List[str]:
        parts: List[str] = []
        depth = 0
        in_quote = False
        start = 0
        open_stack: List[str] = []
        for i, ch in enumerate(text):
            if ch == '"':
                in_quote = not in_quote
                continue
            if in_quote:
                continue
            if ch in '([{⟨⌊⌈':
                open_stack.append(ch)
                depth += 1
            elif ch in ')]}⟩⌋⌉':
                if open_stack:
                    open_stack.pop()
                depth = max(0, depth - 1)
            elif ch == sep and depth == 0:
                parts.append(text[start:i])
                start = i + 1
        parts.append(text[start:])
        return parts

    def _has_top(self, text: str, chars: str) -> bool:
        depth = 0
        in_quote = False
        for ch in text:
            if ch == '"':
                in_quote = not in_quote
                continue
            if in_quote:
                continue
            if ch in '([{⟨⌊⌈':
                depth += 1
            elif ch in ')]}⟩⌋⌉':
                depth = max(0, depth - 1)
            elif depth == 0 and ch in chars:
                return True
        return False

    def _parse_balanced(self, stop_chars: str = '') -> List[Dict[str, Any]]:
        """Parse inside a balanced group: outer delimiter stops do not apply."""
        saved = self.stop_stack
        self.stop_stack = ['']
        try:
            return self.parse_sequence(stop_chars=stop_chars)
        finally:
            self.stop_stack = saved

    def _parse_sub(self, text: str) -> List[Dict[str, Any]]:
        sub = UnicodeMathParser(text, style=self.style, strict=self.strict)
        sub.pos = 0
        sub.n = len(sub.src)
        nodes = sub.parse_sequence()
        self.warnings.extend(sub.warnings)
        return nodes

    # -- top level ----------------------------------------------------------
    def parse(self) -> Dict[str, Any]:
        nodes = self.parse_sequence()
        while self.pos < self.n:
            ch = self.src[self.pos]
            self.pos += 1
            if ch in ' \t\r\n\u00a0':
                continue
            if ch == '}':  # stray closer
                nodes.append(C.char(ch))
                nodes.extend(self.parse_sequence())
                continue
            nodes.append(C.char(ch))
            nodes.extend(self.parse_sequence())
        return C.math(nodes, style=self.style)

    # -- sequence -----------------------------------------------------------
    def parse_sequence(self, stop_chars: str = '', stop_binrel: bool = False,
                       stop_right: bool = False) -> List[Dict[str, Any]]:
        items: List[List[Dict[str, Any]]] = []
        self.stop_stack.append(stop_chars)
        try:
            self._parse_sequence_items(items, stop_chars, stop_binrel, stop_right)
        finally:
            self.stop_stack.pop()
        out: List[Dict[str, Any]] = []
        for group in items:
            out.extend(group)
        return out

    def _parse_sequence_items(self, items: List[List[Dict[str, Any]]], stop_chars: str,
                              stop_binrel: bool, stop_right: bool) -> None:
        while True:
            self.skip_ws()
            if self.eof():
                break
            ch = self.peek()
            if ch in stop_chars:
                break
            if any(ch in s for s in self.stop_stack if s):
                break
            if ch in CLOSERS or ch == '〗':
                break
            if stop_right and self.startswith('\\right'):
                break
            if stop_binrel and items and ch in BINREL:
                # A leading sign still belongs to the operand.
                break
            if ch in '&@' and (ch in stop_chars):
                break
            # above/below scripts: base ┴ label / base ┬ label
            if ch in '┴┬' and items:
                self.pos += 1
                label = self.parse_operand()
                base = items.pop()
                kind = 'overset' if ch == '┴' else 'underset'
                items.append([C.overunder(kind, base, label)])
                continue
            # infix stack / binomial operators
            if ch in '/⁄∕¦':
                self.pos += 1
                self._fraction_into(items, ch)
                continue
            if ch == '⒞':
                self.pos += 1
                den = self.parse_operand()
                num = items.pop() if items else []
                items.append([C.binom(num, den)])
                continue
            if ch == '▒':
                self.pos += 1
                continue
            if ch in SPACE_CHARS and ch not in ' \t\r\n':
                self.pos += 1
                width = SPACE_CHARS[ch]
                if width == 'custom':
                    em = {'\u2004': 1.0 / 3.0, '\u2002': 0.5, '\u200a': 0.055, '\u00a0': 0.25}.get(ch, 0.25)
                    items.append([C.space('custom', em)])
                else:
                    items.append([C.space(width)])
                continue
            if ch in BINREL and not (ch in C.ARROW_CHARS and self.peek(1) in ('^', '_')):
                self.pos += 1
                items.append([C.char(ch)])
                continue
            if ch in '_^':
                items.append(self.parse_prescript())
                continue
            if ch in SUP_MAP or ch in SUB_MAP:
                # A Unicode script with no base: keep the visible characters.
                mp = SUP_MAP if ch in SUP_MAP else SUB_MAP
                buf: List[str] = []
                while not self.eof() and self.peek() in mp:
                    buf.append(mp[self.peek()])
                    self.pos += 1
                items.append([C.char(c) for c in buf])
                continue
            atom_start = self.pos
            atom = self.parse_atom_group()
            if self.pos == atom_start:
                self.pos += 1
                items.append([C.char(ch)])
                continue
            if (items and _is_run_item(items[-1]) and _is_run_item(atom)
                    and atom_start > 0 and _is_operand_char(self.src[atom_start - 1])):
                items[-1].extend(atom)
            else:
                items.append(atom)

    def _fraction_into(self, items: List[List[Dict[str, Any]]], op: str) -> None:
        num = items.pop() if items else []
        den = self.parse_operand()
        num = _unwrap_parens(num)
        den = _unwrap_parens(den)
        if op == '¦':
            items.append([C.template('frac', [num, den], {'variant': 'piece'})])
        elif op in ('⁄', '∕'):
            items.append([C.frac(num, den, variant='slash')])
        else:
            items.append([C.frac(num, den)])

    # -- operands -----------------------------------------------------------
    def parse_operand(self, stop_binrel: bool = True) -> List[Dict[str, Any]]:
        """Parse one operand: juxtaposed factors up to an operator or space."""
        self.skip_ws()
        if self.eof():
            return []
        ch = self.peek()
        if ch in CLOSERS or ch == '〗' or ch in ',;:':
            return []
        if ch in BINREL and ch not in '+-−':
            return []
        if ch in '+-−' and not _is_operand_char(self.peek(1)):
            return []
        nodes = self.parse_atom_group(stop_binrel=stop_binrel)
        while not self.eof():
            nxt = self.peek()
            if nxt.isspace() or nxt in BINREL or nxt in CLOSERS or nxt in '〗&@/⁄∕¦_^┴┬':
                break
            if any(nxt in s for s in self.stop_stack if s):
                break
            if not _starts_factor(nxt):
                break
            before = self.pos
            more = self.parse_atom_group(stop_binrel=stop_binrel)
            if self.pos == before:
                break
            nodes.extend(more)
        return _unwrap_parens(nodes)

    def parse_atom_group(self, *, postfix: bool = True,
                         stop_binrel: bool = False) -> List[Dict[str, Any]]:
        self.skip_ws()
        if self.eof():
            return []
        ch = self.peek()

        def fin(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            return self.apply_postfix(nodes) if postfix else nodes

        if ch == '"':
            return [self.parse_quoted()]
        if ch in OPENERS:
            if ch == '(':
                pre = self._try_prescript_group()
                if pre is not None:
                    return pre
            if ch == '{' and self.peek(1) == '}' and self.peek(2) in ('_', '^'):
                self.pos += 2
                return self.apply_postfix([], allow_empty=True) if postfix else []
            return fin(self.parse_bracket_group())
        if ch in ('|', '‖'):
            return self.parse_bar_group(ch)
        if ch == '〖':
            self.pos += 1
            inner = self._parse_balanced('〗')
            if self.peek() == '〗':
                self.pos += 1
            return fin(inner)
        if ch == '\\':
            return fin(self.parse_control())
        if ch in ('√', '∛', '∜'):
            return fin(self.parse_radical())
        if ch in C.OP_CHAR_TO_CMD or ch in ('∑', '∏', '∐', '∫', '∬', '∭', '∮'):
            return fin(self.parse_nary_atom(ch))
        if ch in MATRIX_GLYPHS:
            self.pos += 1
            return fin([self.parse_matrix_command(MATRIX_GLYPHS[ch][0])])
        if ch in ('▭', '□'):
            return fin(self.parse_enclosure(ch))
        if ch == '¯':
            self.pos += 1
            return fin([C.overunder('overline', self.parse_operand())])
        if ch == '▁':
            self.pos += 1
            return fin([C.overunder('underline', self.parse_operand())])
        nodes = self.parse_word_or_char()
        nxt = self.peek()
        if (len(nodes) > 1 and nxt and
                (nxt in '_^\'' or nxt in COMBINING_ACCENTS or nxt in SUP_MAP or nxt in SUB_MAP)):
            prefix, last = nodes[:-1], [nodes[-1]]
            return prefix + (self.apply_postfix(last) if postfix else last)
        return fin(nodes)

    def _read_operand_run(self) -> List[Dict[str, Any]]:
        """Read one simple operand: a run of letters and decimal digits."""
        out: List[str] = []
        while not self.eof():
            ch = self.peek()
            if _is_operand_char(ch):
                out.append(ch)
                self.pos += 1
                continue
            if ch in '.,' and out and out[-1].isdigit() and self.peek(1).isdigit():
                out.append(ch)
                self.pos += 1
                continue
            break
        return _decode_run(''.join(out))

    def parse_word_or_char(self) -> List[Dict[str, Any]]:
        ch = self.peek()
        # letter word (any Unicode letter run, excluding math alphanumerics)
        if (ch.isalpha() and ch not in _ALNUM_TO_BASE) or ch == '∞':
            j = self.pos
            while j < self.n:
                c = self.src[j]
                if (c.isalpha() and c not in _ALNUM_TO_BASE) or c == '∞':
                    j += 1
                else:
                    break
            word = self.src[self.pos:j]
            if word == 'lim' and j < self.n and self.src[j] == '\u00a0':
                rest = self.src[j + 1:j + 4]
                if rest in ('sup', 'inf'):
                    self.pos = j + 4
                    return [self.parse_limit_function('lim ' + rest)]
            if word in C.LIMIT_FUNCTIONS or word in ('limsup', 'liminf'):
                self.pos = j
                return [self.parse_limit_function(word)]
            if word in C.FUNCTIONS:
                self.pos = j
                return [C.text(word, 'function')]
            self.pos = j
            return _decode_run(word)
        # digit number (with decimal point/comma between digits)
        if ch.isdigit():
            j = self.pos
            while j < self.n:
                c = self.src[j]
                if c.isdigit():
                    j += 1
                elif c in '.,' and j + 1 < self.n and self.src[j + 1].isdigit():
                    j += 1
                else:
                    break
            run = self.src[self.pos:j]
            self.pos = j
            return [C.char(c) for c in run]
        # single character
        self.pos += 1
        if ch in _ALNUM_TO_BASE:
            base, role, style = _ALNUM_TO_BASE[ch]
            return [C.char(base, role, style=style)]
        return [C.char(ch)]

    def parse_quoted(self) -> Dict[str, Any]:
        self.pos += 1  # opening quote
        buf: List[str] = []
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == '\\' and self.pos + 1 < self.n and self.src[self.pos + 1] in '"\\':
                buf.append(self.src[self.pos + 1])
                self.pos += 2
                continue
            if c == '"':
                self.pos += 1
                break
            buf.append(c)
            self.pos += 1
        return C.text(''.join(buf), 'text')

    def _try_prescript_group(self) -> Optional[List[Dict[str, Any]]]:
        """Handle ``(_a^b)base`` and ``(_a^b)base_c`` prescript notation."""
        start = self.pos
        content = self._read_raw_balanced('(')
        if content is None:
            self.pos = start
            return None
        stripped = content.strip()
        if not stripped.startswith(('_', '^')):
            self.pos = start
            return None
        inner = self._parse_sub(content)
        if not (len(inner) == 1 and inner[0].get('type') == 'template'
                and inner[0].get('template') == 'scripts'
                and not ((inner[0].get('slots') or [[]])[0])):
            self.pos = start
            return None
        slots = inner[0].get('slots') or [[], [], []]
        sub = slots[1] if len(slots) > 1 else []
        sup = slots[2] if len(slots) > 2 else []
        self.skip_ws()
        if self.eof() or self.peek() in CLOSERS:
            base: List[Dict[str, Any]] = []
        else:
            base = _unwrap_parens(self.parse_atom_group(postfix=False))
        node = C.template('scripts', [base, sub, sup],
                          {'pre': True, 'hasSub': bool(sub), 'hasSup': bool(sup)})
        return self.apply_postfix([node])

    def parse_bracket_group(self) -> List[Dict[str, Any]]:
        open_ch = self.peek()
        close_ch = OPENERS[open_ch]
        self.pos += 1
        inner = self._parse_balanced(close_ch)
        if self.peek() == close_ch:
            self.pos += 1
        else:
            self.warn('missing %s' % close_ch)
        # (a¦b) is the binomial stack
        if open_ch == '(' and len(inner) == 1:
            node = inner[0]
            if (node.get('type') == 'template' and node.get('template') == 'frac'
                    and (node.get('props') or {}).get('variant') == 'piece'):
                slots = node.get('slots') or [[], []]
                return [C.binom(slots[0] if slots else [], slots[1] if len(slots) > 1 else [])]
        segments = _split_nodes_separator(inner)
        if len(segments) > 1:
            return [C.template('fence', segments, {'left': open_ch, 'right': close_ch, 'middle': '|'})]
        return [C.fence(open_ch, close_ch, inner)]

    def parse_bar_group(self, delim: str) -> List[Dict[str, Any]]:
        self.pos += 1
        inner = self.parse_sequence(stop_chars=delim)
        if (len(inner) == 1 and inner[0].get('type') == 'template'
                and inner[0].get('template') == 'fence'
                and (inner[0].get('props') or {}).get('left') == '('
                and (inner[0].get('props') or {}).get('right') == ')'):
            inner = list((inner[0].get('slots') or [[]])[0])
        if self.peek() == delim:
            self.pos += 1
            return self.apply_postfix([C.fence(delim, delim, inner)])
        # no closing bar: treat as a literal vertical bar followed by the content
        return self.apply_postfix([C.char(delim)] + inner)

    # -- postfix scripts and accents ---------------------------------------
    def apply_postfix(self, nodes: List[Dict[str, Any]], allow_empty: bool = False) -> List[Dict[str, Any]]:
        if not nodes and not allow_empty:
            return nodes
        base = nodes
        sub: Optional[List[Dict[str, Any]]] = None
        sup: Optional[List[Dict[str, Any]]] = None
        changed = False
        while True:
            ch = self.peek()
            if ch == '_' and sub is None:
                self.pos += 1
                sub = self.parse_script_operand('_')
                changed = True
                continue
            if ch == '^' and sup is None:
                self.pos += 1
                sup = self.parse_script_operand('^')
                changed = True
                continue
            if ch == "'":
                primes: List[Dict[str, Any]] = []
                while self.peek() == "'":
                    self.pos += 1
                    primes.append(C.char('′', 'symbol'))
                sup = list(sup or []) + primes
                changed = True
                continue
            if ch in COMBINING_ACCENTS:
                kind = COMBINING_ACCENTS[ch]
                self.pos += 1
                target = _unwrap_parens(base)
                if kind == 'underline':
                    return [C.overunder('underline', target)]
                return [C.accent(kind, target)]
            if ch in SUP_MAP:
                buf: List[str] = []
                while not self.eof() and self.peek() in SUP_MAP:
                    buf.append(SUP_MAP[self.peek()])
                    self.pos += 1
                sup = list(sup or []) + [C.char(c) for c in buf]
                changed = True
                continue
            if ch in SUB_MAP:
                buf = []
                while not self.eof() and self.peek() in SUB_MAP:
                    buf.append(SUB_MAP[self.peek()])
                    self.pos += 1
                sub = list(sub or []) + [C.char(c) for c in buf]
                changed = True
                continue
            break
        if not changed:
            return base
        # An arrow glyph with scripts becomes an extensible-arrow template.
        if len(base) == 1 and base[0].get('type') == 'char' and base[0].get('value') in C.ARROW_CHARS:
            kind = C.ARROW_CHARS[base[0]['value']]
            return [C.arrow(kind, sup or [], sub or [])]
        # Merge into an existing scripts node (prescript followed by postscript).
        if (len(base) == 1 and base[0].get('type') == 'template'
                and base[0].get('template') == 'scripts'):
            node = base[0]
            props = node.setdefault('props', {})
            slots = node.setdefault('slots', [[], [], []])
            has_pre_scripts = bool((len(slots) > 1 and slots[1]) or (len(slots) > 2 and slots[2]))
            if props.get('pre') and has_pre_scripts:
                post_sub = sub or []
                post_sup = sup or []
                if post_sub or post_sup:
                    return [C.template('scripts',
                                       [slots[0] if slots else [], slots[1] if len(slots) > 1 else [],
                                        slots[2] if len(slots) > 2 else [], post_sub, post_sup],
                                       {'pre': True, 'tensor': True, 'hasSub': True, 'hasSup': True})]
            if sub:
                while len(slots) < 2:
                    slots.append([])
                slots[1] = sub
                props['hasSub'] = True
            if sup:
                while len(slots) < 3:
                    slots.append([])
                slots[2] = list(slots[2] or []) + list(sup)
                props['hasSup'] = True
            return [node]
        return [C.scripts(base, sub or [], sup or [], {})]

    def parse_script_operand(self, kind: str) -> List[Dict[str, Any]]:
        self.skip_ws()
        if self.eof():
            return []
        ch = self.peek()
        if ch in SUP_MAP or ch in SUB_MAP:
            mp = SUP_MAP if ch in SUP_MAP else SUB_MAP
            buf: List[str] = []
            while not self.eof() and self.peek() in mp:
                buf.append(mp[self.peek()])
                self.pos += 1
            return [C.char(c) for c in buf]
        if ch == '(':
            content = self._read_raw_balanced('(')
            inner = self._parse_sub(content or '')
            return self._nested_same_kind(inner, kind)
        if ch in ('[', '{'):
            open_ch = ch
            content = self._read_raw_balanced(open_ch)
            inner = self._parse_sub(content or '')
            nodes = [C.fence(open_ch, OPENERS[open_ch], inner)]
            return self._nested_same_kind(nodes, kind)
        if ch == '〖':
            self.pos += 1
            inner = self._parse_balanced('〗')
            if self.peek() == '〗':
                self.pos += 1
            return self._nested_same_kind(inner, kind)
        if ch == '\\':
            nodes = self.parse_control()
            return self._nested_same_kind(nodes, kind)
        if ch in '+-−' and _is_operand_char(self.peek(1)):
            self.pos += 1
            sign = C.char(ch)
            rest = self.parse_script_operand(kind)
            return [sign] + rest
        if _is_operand_char(ch):
            nodes = self._read_operand_run()
            return self._nested_same_kind(nodes, kind)
        if ch in ('√', '∛', '∜'):
            return self._nested_same_kind(self.parse_radical(), kind)
        if ch in BINREL or ch in CLOSERS or ch in '&@':
            self.pos += 1
            return [C.char(ch)]
        self.pos += 1
        return [C.char(ch)]

    def _nested_same_kind(self, nodes: List[Dict[str, Any]], kind: str) -> List[Dict[str, Any]]:
        """Right-associative nested scripts: ``a_b_c`` is ``a_{b_c}``."""
        while self.peek() == kind:
            self.pos += 1
            inner = self.parse_script_operand(kind)
            if kind == '_':
                nodes = [C.scripts(nodes, inner, [], {})]
            else:
                nodes = [C.scripts(nodes, [], inner, {})]
        return nodes

    def parse_prescript(self) -> List[Dict[str, Any]]:
        ch = self.peek()
        self.pos += 1
        sub: List[Dict[str, Any]] = []
        sup: List[Dict[str, Any]] = []
        if ch == '_':
            sub = self.parse_script_operand('_')
            if self.peek() == '^':
                self.pos += 1
                sup = self.parse_script_operand('^')
        else:
            sup = self.parse_script_operand('^')
            if self.peek() == '_':
                self.pos += 1
                sub = self.parse_script_operand('_')
        self.skip_ws()
        if self.eof() or self.peek() in CLOSERS or self.peek() in '&@':
            return [C.template('scripts', [[], sub, sup],
                               {'pre': True, 'hasSub': bool(sub), 'hasSup': bool(sup)})]
        base = _unwrap_parens(self.parse_atom_group(postfix=False))
        node = C.template('scripts', [base, sub, sup],
                          {'pre': True, 'hasSub': bool(sub), 'hasSup': bool(sup)})
        return self.apply_postfix([node])

    # -- radicals, n-ary operators, functions ------------------------------
    def parse_radical(self) -> List[Dict[str, Any]]:
        ch = self.peek()
        self.pos += 1
        if ch == '√' and self.peek() == '(':
            content = self._read_raw_balanced('(')
            if self._has_top(content or '', '&'):
                parts = self._split_top(content, '&')
                index = self._parse_sub(parts[0]) if parts else []
                radicand = self._parse_sub('&'.join(parts[1:])) if len(parts) > 1 else []
                node = C.sqrt(radicand, index)
            else:
                node = C.sqrt(self._parse_sub(content or ''))
            return self.apply_postfix([node])
        if ch == '√':
            radicand = self.parse_operand()
            node = C.sqrt(radicand)
        elif ch == '∛':
            node = C.sqrt(self.parse_operand(), [C.char('3')])
        else:
            node = C.sqrt(self.parse_operand(), [C.char('4')])
        return self.apply_postfix([node])

    def parse_limit_function(self, name: str) -> Dict[str, Any]:
        sub: List[Dict[str, Any]] = []
        sup: List[Dict[str, Any]] = []
        while True:
            if self.peek() == '_' and not sub:
                self.pos += 1
                sub = self.parse_script_operand('_')
                continue
            if self.peek() == '^' and not sup:
                self.pos += 1
                sup = self.parse_script_operand('^')
                continue
            break
        body = self.parse_naryand()
        return C.nary(name, body, sub, sup, {'limits': 'abovebelow', 'operatorText': True})

    def parse_nary_atom(self, glyph: str) -> List[Dict[str, Any]]:
        self.pos += 1
        sub: List[Dict[str, Any]] = []
        sup: List[Dict[str, Any]] = []
        while True:
            if self.peek() == '_' and not sub:
                self.pos += 1
                sub = self.parse_script_operand('_')
                continue
            if self.peek() == '^' and not sup:
                self.pos += 1
                sup = self.parse_script_operand('^')
                continue
            break
        body = self.parse_naryand()
        integral = C.OP_CHAR_TO_CMD.get(glyph, '') in ('int', 'iint', 'iiint', 'iiiint', 'oint', 'oiint', 'oiiint')
        node = C.nary(glyph, body, sub, sup,
                      {'limits': 'scripts' if integral else 'auto', 'integral': integral})
        return self.apply_postfix([node])

    def parse_naryand(self) -> List[Dict[str, Any]]:
        self.skip_ws()
        if self.eof():
            return []
        ch = self.peek()
        if ch in CLOSERS or ch == '〗' or ch in '&@▒' or ch in ',;:':
            if ch == '▒':
                self.pos += 1
            return []
        if ch in BINREL and ch not in '+-−':
            return []
        if ch == '〖':
            self.pos += 1
            inner = self._parse_balanced('〗')
            if self.peek() == '〗':
                self.pos += 1
            return inner
        return self.parse_sequence(stop_binrel=True)

    # -- controls -----------------------------------------------------------
    def parse_control(self) -> List[Dict[str, Any]]:
        name = self._read_control_name()
        # single-character literal operators (\{ \} \| \\ etc.)
        if not (name[:1].isascii() and name[:1].isalpha()):
            if name == '\\':
                return []
            if name in ('', ' '):
                return [C.space('thin')]
            return [C.char(name)]
        if self.peek() == ' ':
            self.pos += 1
        if name in ('quad',):
            return [C.space('quad')]
        if name in ('qquad',):
            return [C.space('quad'), C.space('quad')]
        if name in ('thin', 'thinsp', 'hairsp'):
            return [C.space('thin')]
        if name in ('medsp', 'medspace'):
            return [C.space('medium')]
        if name in ('thicksp', 'thickspace'):
            return [C.space('thick')]
        if name in ('emsp', 'emspace', 'ensp', 'nbsp'):
            return [C.space('custom', 1.0 if name.startswith('em') else 0.5 if name == 'ensp' else 0.25)]
        if name in ('zwsp',):
            return [C.space('negthin')]
        if name in C.BIG_OPS:
            glyph, _integral = C.BIG_OPS[name]
            return [self.parse_nary_named(glyph)]
        if name in C.LIMIT_FUNCTIONS:
            return [self.parse_limit_function(name)]
        if name in ('limsup', 'liminf'):
            label = 'lim sup' if name == 'limsup' else 'lim inf'
            return [self.parse_limit_function(label)]
        if name in C.FUNCTIONS:
            return [C.text(name, 'function')]
        if name in ('operatorname',):
            raw = self._read_raw_balanced()
            if raw is None:
                raw = self._read_raw_balanced('{')
            return [C.text((raw or '').strip(), 'function')]
        if name in ('text', 'textrm', 'textnormal', 'mbox', 'textup', 'textit', 'textbf', 'textsf', 'texttt'):
            raw = self._read_raw_balanced()
            if raw is None:
                raw = self._read_raw_balanced('{')
            role = 'text'
            if name == 'textbf':
                role = 'vector'
            elif name == 'texttt':
                role = 'mono'
            elif name == 'textsf':
                role = 'sans'
            return [C.text(_unescape_quoted(raw or ''), role)]
        if name in ('frac', 'dfrac', 'tfrac', 'binom'):
            a = self.parse_control_operand()
            b = self.parse_control_operand()
            if name == 'binom':
                return [C.binom(a, b)]
            return [C.frac(a, b)]
        if name in ('hat', 'widehat', 'tilde', 'widetilde', 'bar', 'vec', 'dot', 'ddot',
                    'dddot', 'check', 'breve', 'mathring', 'ring', 'acute', 'grave',
                    'overrightarrow', 'overleftarrow', 'overleftrightarrow',
                    'underrightarrow', 'underleftarrow', 'underarrow', 'underdot',
                    'undertilde', 'not') and name not in OVERUNDER_COMMANDS:
            base = self.parse_control_operand()
            kind = ACCENT_COMMANDS[name]
            return [C.accent(kind, base)]
        if name in OVERUNDER_COMMANDS:
            kind = OVERUNDER_COMMANDS[name]
            base = self.parse_control_operand()
            label: Optional[List[Dict[str, Any]]] = None
            if kind in ('overbrace', 'underbrace'):
                if self.peek() in ('^', '_'):
                    self.pos += 1
                    label = self.parse_script_operand('^' if self.peek() != '_' else '_')
            return [C.overunder(kind, base, label)]
        if name in ('overset', 'underset', 'stackrel'):
            label = self.parse_control_operand()
            base = self.parse_control_operand()
            return [C.overunder(name, base, label)]
        if name in ('longdiv', 'root'):
            a = self.parse_control_operand()
            if name == 'longdiv':
                b = self.parse_control_operand()
                return [C.template('longdiv', [a, b], {})]
            return [C.sqrt(a)]
        if name in ('phantom', 'hphantom', 'vphantom', 'smash'):
            return [C.template('phantom', [self.parse_control_operand()], {'kind': name})]
        if name in ('boxed', 'box'):
            return [C.box('rect', self.parse_control_operand())]
        if name in ('cancel', 'bcancel', 'xcancel'):
            kind = 'cross' if name == 'bcancel' else 'double' if name == 'xcancel' else 'single'
            return [C.strike(kind, self.parse_control_operand())]
        if name in STYLE_COMMANDS:
            body = self.parse_control_operand()
            role = STYLE_COMMANDS[name]
            if role:
                _apply_role(body, role)
            return body
        if name in ('color', 'textcolor'):
            raw = self._read_raw_balanced()
            body = self.parse_control_operand()
            if raw:
                _apply_color(body, raw.strip())
            return body
        if name == 'left':
            left = self._read_delimiter_char()
            body = self.parse_sequence(stop_right=True)
            right = ''
            if self.startswith('\\right'):
                self.pos += len('\\right')
                right = self._read_delimiter_char()
            else:
                self.warn('missing \\right')
            return [C.fence(left, right, body)]
        if name in ('right', 'middle'):
            d = self._read_delimiter_char()
            return [C.char(d or '|')]
        if name in ('matrix', 'pmatrix', 'bmatrix', 'Bmatrix', 'vmatrix', 'Vmatrix',
                    'cases', 'eqarray'):
            return [self.parse_matrix_command(name)]
        if name in ('naryand', 'of'):
            return []
        if name in C.LATEX_TO_CHAR:
            ch = C.LATEX_TO_CHAR[name]
            if ch == '\u2003':
                return [C.space('quad')]
            if ch == '\u2009':
                return [C.space('thin')]
            return [C.char(ch)]
        self.warn('unknown control word \\' + name)
        return [{'type': 'char', 'value': '□', 'role': 'symbol',
                 'props': {'unknownUnicodeMath': '\\' + name}}]

    def parse_nary_named(self, glyph: str) -> Dict[str, Any]:
        # Reuse the glyph path without consuming an extra character.
        sub: List[Dict[str, Any]] = []
        sup: List[Dict[str, Any]] = []
        while True:
            if self.peek() == '_' and not sub:
                self.pos += 1
                sub = self.parse_script_operand('_')
                continue
            if self.peek() == '^' and not sup:
                self.pos += 1
                sup = self.parse_script_operand('^')
                continue
            break
        body = self.parse_naryand()
        integral = C.OP_CHAR_TO_CMD.get(glyph, '') in ('int', 'iint', 'iiint', 'iiiint', 'oint', 'oiint', 'oiiint')
        return C.nary(glyph, body, sub, sup, {'limits': 'scripts' if integral else 'auto', 'integral': integral})

    def parse_control_operand(self) -> List[Dict[str, Any]]:
        """Operand of a prefix control word: ``(...)``, ``{...}`` or one atom."""
        self.skip_ws()
        if self.eof():
            return []
        ch = self.peek()
        if ch == '(':
            content = self._read_raw_balanced('(')
            return self._parse_sub(content or '')
        if ch == '{':
            content = self._read_raw_balanced('{')
            return self._parse_sub(content or '')
        return _unwrap_parens(self.parse_atom_group())

    def _read_delimiter_char(self) -> str:
        self.skip_ws()
        if self.eof():
            return ''
        ch = self.peek()
        if ch == '\\':
            name = self._read_control_name()
            if name in ('{', 'lbrace'):
                return '{'
            if name in ('}', 'rbrace'):
                return '}'
            if name in ('|', 'Vert', 'lVert', 'rVert'):
                return '‖'
            if name == 'vert':
                return '|'
            if name in ('langle', 'lAngle'):
                return '⟨'
            if name in ('rangle', 'rAngle'):
                return '⟩'
            if name in ('lfloor', 'rfloor', 'lceil', 'rceil'):
                return C.LATEX_TO_CHAR.get(name, name)
            if name in C.LATEX_TO_CHAR:
                return C.LATEX_TO_CHAR[name]
            return name
        self.pos += 1
        return '' if ch == '.' else ch

    # -- matrices and enclosures -------------------------------------------
    def parse_matrix_command(self, name: str) -> Dict[str, Any]:
        if name in MATRIX_GLYPHS:
            name, _fence = MATRIX_GLYPHS[name]
        self.skip_ws()
        if self.peek() not in ('(', '{', '['):
            return C.matrix([[]], fence=None, align='c')
        content = self._read_raw_balanced(self.peek()) or ''
        rows_text = self._split_top(content, '@')
        if name == 'cases':
            rows: List[List[List[Dict[str, Any]]]] = []
            for rtext in rows_text:
                cells_text = self._split_top(rtext, '&')
                if cells_text and not cells_text[0].strip():
                    cells_text = cells_text[1:]
                rows.append([self._parse_sub(c) for c in cells_text])
            max_cols = max([len(r) for r in rows] or [1])
            norm = [[(r[c] if c < len(r) else []) for c in range(max_cols)] for r in rows]
            return C.matrix(norm, fence='braceLeft', align='l',
                            colAligns=['l'] * max_cols, env='cases', colGap=0.85)
        rows = []
        for rtext in rows_text:
            cells_text = self._split_top(rtext, '&')
            rows.append([self._parse_sub(c) for c in cells_text])
        max_cols = max([len(r) for r in rows] or [1])
        norm = [[(r[c] if c < len(r) else []) for c in range(max_cols)] for r in rows]
        if name == 'eqarray':
            if all(len(r) <= 1 for r in norm):
                return C.pile([(r[0] if r else []) for r in norm], align='c')
            col_aligns = ['r' if c % 2 == 0 else 'l' for c in range(max_cols)]
            return C.matrix(norm, fence=None, align='al', colAligns=col_aligns,
                            env='aligned', rowGap=0.28)
        fence = MATRIX_GLYPHS.get(name, (name, None))[1] if name in MATRIX_GLYPHS else {
            'matrix': None, 'pmatrix': 'paren', 'bmatrix': 'bracket', 'Bmatrix': 'brace',
            'vmatrix': 'bar', 'Vmatrix': 'norm'}.get(name, None)
        return C.matrix(norm, fence=fence, align='c')

    def parse_enclosure(self, glyph: str) -> List[Dict[str, Any]]:
        self.pos += 1
        self.skip_ws()
        if glyph == '□':
            body = self.parse_control_operand()
            return [C.box('rect', body)]
        if self.peek() == '(':
            content = self._read_raw_balanced('(') or ''
            if self._has_top(content, '&'):
                parts = self._split_top(content, '&')
                mask_text = parts[0].strip()
                body_text = '&'.join(parts[1:])
                if re.fullmatch(r'\d+', mask_text):
                    mask = int(mask_text)
                    body = self._parse_sub(body_text)
                    if mask == 14:
                        return [C.overunder('overline', body)]
                    if mask == 13:
                        return [C.overunder('underline', body)]
                    if mask == 16:
                        return [C.strike('single', body)]
                    if mask in (64, 128):
                        return [C.strike('cross', body)]
                    if mask in (192, 48):
                        return [C.strike('double', body)]
                    return [C.box('rect', body, mask=mask)]
            body = self._parse_sub(content)
            return [C.box('rect', body)]
        body = self.parse_control_operand()
        return [C.box('rect', body)]


def _split_nodes_separator(nodes: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    segments: List[List[Dict[str, Any]]] = [[]]
    for n in nodes or []:
        if (isinstance(n, dict) and n.get('type') == 'char'
                and n.get('value') in ('│', '║')):
            segments.append([])
        else:
            segments[-1].append(n)
    return segments


def _unwrap_parens(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """UnicodeMath hides outermost parentheses on operand build-up."""
    if (len(nodes) == 1 and nodes[0].get('type') == 'template'
            and nodes[0].get('template') == 'fence'):
        props = nodes[0].get('props') or {}
        if props.get('left') == '(' and props.get('right') == ')':
            slots = nodes[0].get('slots') or [[]]
            return list(slots[0]) if slots else []
    return nodes


def _unescape_quoted(s: str) -> str:
    return s.replace('\\"', '"').replace('\\\\', '\\')


def _apply_role(nodes: Sequence[Dict[str, Any]], role: str) -> None:
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        if n.get('type') == 'char':
            value = n.get('value') or ''
            if any(ch.isalpha() or ch.isdigit() for ch in value):
                n['role'] = role
        else:
            for slot in n.get('slots') or []:
                _apply_role(slot, role)
            if isinstance(n.get('children'), list):
                _apply_role(n['children'], role)


def _apply_color(nodes: Sequence[Dict[str, Any]], color: str) -> None:
    for n in nodes or []:
        if isinstance(n, dict):
            n['color'] = color


# ---------------------------------------------------------------------------
# Public parsing API
# ---------------------------------------------------------------------------
def parse_unicodemath_details(source: str, *, style: str = 'display',
                              strict: bool = False) -> Dict[str, Any]:
    parser = UnicodeMathParser(source, style=style, strict=strict)
    doc = parser.parse()
    return {'doc': doc, 'warnings': parser.warnings, 'source': str(source or '')}


def from_unicodemath(source: str, *, style: str = 'display',
                     strict: bool = False) -> Dict[str, Any]:
    """Parse a Word UnicodeMath linear expression into a Formularly document."""
    return parse_unicodemath_details(source, style=style, strict=strict)['doc']


def unicodemath_to_ast(source: str, *, style: str = 'display',
                       strict: bool = False) -> Dict[str, Any]:
    return from_unicodemath(source, style=style, strict=strict)


def split_equation_number(text: str) -> Tuple[str, str]:
    """Split ``E=mc^2#(30)`` into the expression and the trailing ``(30)``."""
    depth = 0
    in_quote = False
    for i, ch in enumerate(text):
        if ch == '"':
            in_quote = not in_quote
            continue
        if in_quote:
            continue
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth = max(0, depth - 1)
        elif ch == '#' and depth == 0:
            return text[:i].rstrip(), text[i + 1:].strip()
    return text, ''


# ---------------------------------------------------------------------------
# Serialiser
# ---------------------------------------------------------------------------
def _all_alnum_run(nodes: Sequence[Dict[str, Any]]) -> bool:
    if not nodes:
        return False
    for n in nodes:
        if not isinstance(n, dict) or n.get('type') != 'char':
            return False
        v = n.get('value') or ''
        if len(v) != 1:
            return False
        ch = v
        if ch in _ALNUM_TO_BASE:
            continue
        if not (ch.isalnum() or ch == '∞'):
            return False
    return True


def _is_simple_node(n: Dict[str, Any]) -> bool:
    t = n.get('type')
    if t == 'char':
        return True
    if t == 'text':
        return True
    if t == 'template':
        name = n.get('template')
        return name in ('fence', 'root', 'accent', 'box', 'strike', 'phantom', 'matrix')
    return t in ('matrix', 'fence', 'accent', 'overunder', 'arrow', 'box', 'strike')


def _needs_parens(nodes: Sequence[Dict[str, Any]], *, fence_parens: bool = True) -> bool:
    if not nodes:
        return False
    if _all_alnum_run(nodes):
        return False
    if len(nodes) == 1 and isinstance(nodes[0], dict):
        n = nodes[0]
        t = n.get('type')
        if t == 'char' or t == 'space':
            return False
        if t == 'text' and n.get('role') == 'function':
            return False
        if t == 'template':
            name = n.get('template')
            if name == 'fence':
                return fence_parens
            if name in ('root', 'accent', 'box', 'strike', 'phantom', 'scripts'):
                return False
            return True
        if t == 'fence':
            return fence_parens
        if t in ('matrix', 'accent', 'overunder', 'arrow', 'box', 'strike'):
            return False
        return False
    return True


class UnicodeMathWriter:
    def __init__(self, *, strict: bool = False):
        self.strict = strict

    def write(self, doc_or_node: Any) -> str:
        if isinstance(doc_or_node, list):
            return self._seq(doc_or_node)
        if isinstance(doc_or_node, dict):
            if doc_or_node.get('type') == 'math':
                return self._seq(doc_or_node.get('children') or [])
            if doc_or_node.get('type') == 'row':
                return self._seq(doc_or_node.get('children') or [])
            return self._node(doc_or_node)
        return ''

    # -- helpers ------------------------------------------------------------
    def _operand(self, nodes: Sequence[Dict[str, Any]]) -> str:
        if not nodes:
            return '()'
        body = self._seq(nodes)
        return '(' + body + ')' if _needs_parens(nodes) else body

    def _script_base(self, nodes: Sequence[Dict[str, Any]]) -> str:
        if not nodes:
            return '{}'
        body = self._seq(nodes)
        return '(' + body + ')' if _needs_parens(nodes, fence_parens=False) else body

    def _script_operand(self, nodes: Sequence[Dict[str, Any]]) -> str:
        if not nodes:
            return '()'
        if _all_alnum_run(nodes):
            return self._seq(nodes)
        if len(nodes) == 1 and isinstance(nodes[0], dict) and nodes[0].get('type') == 'char':
            v = nodes[0].get('value') or ''
            if v in '∞+-−':
                return v
        return '(' + self._seq(nodes) + ')'

    def _escape_char(self, ch: str) -> str:
        if ch in ESCAPE_CHARS:
            return '\\' + ch
        return ch

    def _seq(self, nodes: Sequence[Dict[str, Any]], depth: int = 0) -> str:
        out: List[str] = []
        i = 0
        nodes = list(nodes or [])
        while i < len(nodes):
            n = nodes[i]
            if not isinstance(n, dict):
                i += 1
                continue
            t = n.get('type')
            nxt = nodes[i + 1] if i + 1 < len(nodes) else None
            if t == 'char':
                # Group plain alphanumeric runs so styled letters stay separate.
                v = n.get('value') or ''
                if len(v) == 1:
                    out.append(self._char(n))
                else:
                    for ch in v:
                        out.append(self._escape_char(ch))
            elif t == 'text':
                txt = self._text(n)
                if (n.get('role') == 'function' and out
                        and out[-1][-1:].isalnum() and txt[:1].isalpha()):
                    out.append(' ')
                out.append(txt)
                if n.get('role') == 'function' and isinstance(nxt, dict):
                    nv = nxt.get('value') if nxt.get('type') == 'char' else None
                    if nv and nv[:1].isascii() and nv[:1].isalpha():
                        out.append(' ')
            elif t == 'space':
                out.append(self._space(n))
            elif t == 'template':
                if n.get('template') == 'nary':
                    nxt = nodes[i + 1] if i + 1 < len(nodes) else None
                    force_group = False
                    if isinstance(nxt, dict) and nxt.get('type') not in ('space',):
                        if nxt.get('type') == 'char':
                            nv = nxt.get('value') or ''
                            force_group = bool(nv) and nv not in BINREL and nv not in CLOSERS
                        else:
                            force_group = True
                    out.append(self._nary(n, depth, force_group=force_group))
                else:
                    out.append(self._template(n, depth))
            elif t == 'matrix':
                out.append(self._matrix(n))
            elif t == 'pile':
                out.append(self._pile(n))
            elif t == 'accent':
                out.append(self._accent(n))
            elif t == 'overunder':
                out.append(self._overunder(n))
            elif t == 'fence':
                out.append(self._fence(n))
            elif t == 'arrow':
                out.append(self._arrow(n))
            elif t == 'box':
                out.append(self._box(n))
            elif t == 'strike':
                out.append(self._strike(n))
            elif t == 'row':
                out.append(self._seq(n.get('children') or [], depth))
            elif t == 'chem-structure':
                out.append(self._quote((n.get('props') or {}).get('smiles', '')))
            elif t == 'orbital':
                out.append(self._quote((n.get('props') or {}).get('config', '')))
            elif t == 'lewis':
                out.append(self._quote((n.get('props') or {}).get('element', 'O')))
            if isinstance(nxt, dict) and nxt.get('type') != 'space':
                if _needs_separator_after(n, nxt):
                    out.append(' ')
                elif (nxt.get('type') == 'template' and nxt.get('template') == 'frac'
                      and out and _ends_run_char(out[-1])):
                    out.append(' ')
            i += 1
        return ''.join(out)

    def _char(self, n: Dict[str, Any]) -> str:
        props = n.get('props') or {}
        if props.get('alignMark'):
            return '&'
        if props.get('unknownUnicodeMath'):
            return props['unknownUnicodeMath']
        ch = n.get('value') or ''
        if len(ch) == 1:
            styled = _styled_char(ch, n)
            if styled != ch:
                return styled
        return ''.join(self._escape_char(c) for c in ch)

    def _text(self, n: Dict[str, Any]) -> str:
        txt = n.get('text') or ''
        if n.get('role') == 'function':
            if txt in C.FUNCTIONS or txt in C.LIMIT_FUNCTIONS or txt in ('lim sup', 'lim inf'):
                return txt
            return '\\operatorname(' + txt + ')'
        return self._quote(txt)

    def _quote(self, text: str) -> str:
        return '"' + str(text).replace('\\', '\\\\').replace('"', '\\"') + '"'

    def _space(self, n: Dict[str, Any]) -> str:
        width = n.get('width') or 'thin'
        if width == 'custom':
            em = n.get('em')
            if em is None:
                return '\u2004'
            if em >= 1.0:
                return '\u2003'
            if em >= 0.5:
                return '\u2002'
            if em >= 0.25:
                return '\u2004'
            return '\u2009'
        return WIDTH_TO_CHAR.get(width, '\u2009')

    def _template(self, n: Dict[str, Any], depth: int = 0) -> str:
        name = n.get('template')
        p = n.get('props') or {}
        s = n.get('slots') or []

        def S(i: int) -> str:
            return self._seq(s[i] if i < len(s) else [], depth + 1)

        def O(i: int) -> str:
            return self._operand(s[i] if i < len(s) else [])

        if name == 'frac':
            variant = p.get('variant') or 'bar'
            sep = '/'
            if variant in ('slash', 'beveled'):
                sep = '⁄'
            return O(0) + sep + O(1)
        if name == 'binom':
            return '(' + S(0) + '¦' + S(1) + ')'
        if name == 'mixed':
            return S(0) + ' ' + O(1) + '/' + O(2)
        if name == 'root':
            radicand = s[0] if s else []
            if len(s) > 1 and s[1]:
                return '√(' + S(1) + '&' + S(0) + ')'
            return '√(' + S(0) + ')'
        if name == 'longdiv':
            return '\\longdiv(' + S(0) + ')(' + S(1) + ')'
        if name == 'scripts':
            return self._scripts(n, depth)
        if name == 'nary':
            return self._nary(n, depth)
        if name == 'fence':
            return self._fence(n)
        if name == 'cases':
            rows = []
            for row in s:
                cells = self._split_align(row)
                rows.append('&'.join(self._seq(c, depth + 1) for c in cells))
            return '\\cases(' + '@'.join(rows) + ')'
        if name == 'accent':
            return self._accent(n)
        if name == 'overunder':
            return self._overunder(n)
        if name == 'arrow':
            return self._arrow(n)
        if name == 'box':
            return self._box(n)
        if name == 'strike':
            return self._strike(n)
        if name == 'phantom':
            return '\\phantom(' + S(0) + ')'
        if name in ('chem-formula', 'chem-equation'):
            return self._quote(C.to_plain_text(s[0] if s else []))
        if name == 'space':
            return self._space(p)
        return ''.join(S(i) for i in range(len(s)))

    def _split_align(self, row: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
        cells: List[List[Dict[str, Any]]] = [[]]
        for node in row or []:
            if (isinstance(node, dict) and node.get('type') == 'char'
                    and (node.get('props') or {}).get('alignMark')):
                cells.append([])
            else:
                cells[-1].append(node)
        return cells

    def _scripts(self, n: Dict[str, Any], depth: int = 0) -> str:
        p = n.get('props') or {}
        s = n.get('slots') or []
        base = s[0] if s else []
        sub = s[1] if len(s) > 1 else []
        sup = s[2] if len(s) > 2 else []
        if p.get('tensor') or (p.get('pre') and len(s) >= 5):
            pre_sub = s[1] if len(s) > 1 else []
            pre_sup = s[2] if len(s) > 2 else []
            post_sub = s[3] if len(s) > 3 else []
            post_sup = s[4] if len(s) > 4 else []
            pre = self._prescript(pre_sub, pre_sup)
            return pre + self._script_base(base) + self._post_scripts(post_sub, post_sup)
        if p.get('pre'):
            return self._prescript(sub, sup) + self._script_base(base)
        return self._script_base(base) + self._post_scripts(sub, sup)

    def _prescript(self, sub: Sequence[Dict[str, Any]], sup: Sequence[Dict[str, Any]]) -> str:
        inner = ''
        if sub:
            inner += '_' + self._script_operand(sub)
        if sup:
            inner += '^' + self._script_operand(sup)
        return '(' + inner + ')' if inner else ''

    def _post_scripts(self, sub: Sequence[Dict[str, Any]], sup: Sequence[Dict[str, Any]]) -> str:
        out = ''
        sup = list(sup or [])
        primes = 0
        while sup and isinstance(sup[-1], dict) and sup[-1].get('type') == 'char' and sup[-1].get('value') == '′':
            sup.pop()
            primes += 1
        if sub:
            out += '_' + self._script_operand(sub)
        if sup:
            out += '^' + self._script_operand(sup)
        out += "'" * primes
        return out

    def _nary(self, n: Dict[str, Any], depth: int = 0, *, force_group: bool = False) -> str:
        p = n.get('props') or {}
        s = n.get('slots') or []
        op = p.get('op') or '∑'
        if p.get('operatorText') or len(op) > 1:
            op_text = op.replace(' ', '\u00a0')
        else:
            op_text = self._escape_char(op) if op in ESCAPE_CHARS else op
        sub = s[1] if len(s) > 1 else []
        sup = s[2] if len(s) > 2 else []
        out = op_text
        if sub:
            out += '_' + self._script_operand(sub)
        if sup:
            out += '^' + self._script_operand(sup)
        body = s[0] if s else []
        if body:
            body_text = self._seq(body, depth + 1)
            if force_group or _has_top_binrel(body):
                out += '〖' + body_text + '〗'
            else:
                out += ' ' + body_text
        elif force_group:
            out += '〖〗'
        return out

    def _fence(self, n: Dict[str, Any]) -> str:
        p = n.get('props') or {}
        s = n.get('slots') or []
        left = p.get('left', '(')
        right = p.get('right', ')')
        left_txt = left if left else '├'
        right_txt = right if right else '┤'
        sep = '│'
        if len(s) > 1:
            body = sep.join(self._seq(x) for x in s)
        else:
            inner = s[0] if s else []
            body = self._seq(inner)
            if left in ('|', '‖') and right == left and _contains_bar(inner, left):
                body = '(' + body + ')'
        return left_txt + body + right_txt

    def _matrix(self, n: Dict[str, Any]) -> str:
        p = n.get('props') or {}
        rows = n.get('rows') or []
        row_texts = []
        for r in rows:
            cells = r.get('cells') if isinstance(r, dict) else r
            row_texts.append('&'.join(self._seq(c or []) for c in (cells or [])))
        body = '@'.join(row_texts)
        env = p.get('env')
        fence = p.get('fence')
        if env == 'aligned':
            return '\\eqarray(' + body + ')'
        if env == 'cases' or fence == 'braceLeft':
            return '\\cases(' + body + ')'
        name = {'paren': 'pmatrix', 'bracket': 'bmatrix', 'brace': 'Bmatrix',
                'bar': 'vmatrix', 'norm': 'Vmatrix'}.get(fence, 'matrix')
        return '\\' + name + '(' + body + ')'

    def _pile(self, n: Dict[str, Any]) -> str:
        rows = n.get('rows') or []
        texts = []
        for row in rows:
            cells = self._split_align(row)
            texts.append('&'.join(self._seq(c) for c in cells))
        return '\\eqarray(' + '@'.join(texts) + ')'

    def _accent(self, n: Dict[str, Any]) -> str:
        p = n.get('props') or {}
        kind = p.get('kind') or n.get('kind') or 'hat'
        body = self._seq((n.get('slots') or [[]])[0])
        cmd = ACCENT_TO_COMMAND.get(kind, 'hat')
        return '\\' + cmd + '(' + body + ')'

    def _overunder(self, n: Dict[str, Any]) -> str:
        p = n.get('props') or {}
        kind = p.get('kind') or n.get('kind') or 'overline'
        s = n.get('slots') or []
        base = self._seq(s[0] if s else [])
        label = self._seq(s[1] if len(s) > 1 else [])
        if kind in ('overset', 'stackrel'):
            return self._script_base(s[0] if s else []) + '┴(' + (self._seq(s[1] if len(s) > 1 else [])) + ')'
        if kind == 'underset':
            return self._script_base(s[0] if s else []) + '┬(' + (self._seq(s[1] if len(s) > 1 else [])) + ')'
        cmd = OVERUNDER_TO_COMMAND.get(kind, 'overbar')
        out = '\\' + cmd + '(' + base + ')'
        if kind == 'overbrace' and label:
            out += '^(' + label + ')'
        elif kind == 'underbrace' and label:
            out += '_(' + label + ')'
        return out

    def _arrow(self, n: Dict[str, Any]) -> str:
        p = n.get('props') or {}
        kind = p.get('kind') or 'rightarrow'
        glyph = C.ARROW_KIND_CHARS.get(kind, '→')
        s = n.get('slots') or []
        above = s[0] if s else []
        below = s[1] if len(s) > 1 else []
        out = glyph
        if above:
            out += '^' + self._script_operand(above)
        if below:
            out += '_' + self._script_operand(below)
        return out

    def _box(self, n: Dict[str, Any]) -> str:
        p = n.get('props') or {}
        body = self._seq((n.get('slots') or [[]])[0])
        if p.get('shape') and p.get('shape') != 'rect':
            return '\\box(' + body + ')'
        return '\\rect(' + body + ')'

    def _strike(self, n: Dict[str, Any]) -> str:
        p = n.get('props') or {}
        kind = p.get('kind') or 'single'
        mask = {'single': 16, 'cross': 64, 'double': 192}.get(kind, 16)
        body = self._seq((n.get('slots') or [[]])[0])
        return '\\rect(%d&%s)' % (mask, body)


def _ends_run_char(text: str) -> bool:
    if not text:
        return False
    ch = text[-1]
    return bool(ch) and (_is_operand_char(ch) or ch == '′')


def _next_starts_run(nxt: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(nxt, dict):
        return False
    nt = nxt.get('type')
    if nt == 'char':
        v = nxt.get('value') or ''
        return bool(v) and _is_operand_char(v[0])
    if nt == 'text':
        return nxt.get('role') == 'function'
    if nt == 'template':
        name = nxt.get('template')
        if name == 'frac':
            return True
        if name in ('nary', 'accent', 'box', 'strike', 'phantom', 'fence'):
            return False
        if name == 'scripts':
            base = (nxt.get('slots') or [[]])[0]
            return _next_starts_run(base[0]) if base else False
    return False


def _needs_separator_after(node: Dict[str, Any], nxt: Dict[str, Any]) -> bool:
    t = node.get('type')
    if t == 'char':
        return False
    nt = nxt.get('type')
    starts_factor = True
    if nt == 'char':
        v = nxt.get('value') or ''
        if not v:
            return False
        starts_factor = _starts_factor(v[0])
    elif nt == 'space':
        return False
    if t == 'template':
        name = node.get('template')
        if name == 'frac':
            return starts_factor
        if name == 'scripts':
            return _next_starts_run(nxt) and not (node.get('props') or {}).get('pre')
        if name == 'nary':
            return starts_factor
    return False


def _contains_bar(nodes: Sequence[Dict[str, Any]], delim: str) -> bool:
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        t = n.get('type')
        if t == 'template' and n.get('template') == 'fence':
            p = n.get('props') or {}
            if p.get('left') == delim and p.get('right') == delim:
                return True
            for slot in n.get('slots') or []:
                if _contains_bar(slot, delim):
                    return True
        elif t in ('matrix', 'pile'):
            continue
        else:
            for slot in n.get('slots') or []:
                if _contains_bar(slot, delim):
                    return True
            if isinstance(n.get('children'), list) and _contains_bar(n['children'], delim):
                return True
    return False


def _has_top_binrel(nodes: Sequence[Dict[str, Any]]) -> bool:
    depth = 0
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        t = n.get('type')
        if t == 'char':
            v = n.get('value') or ''
            if v in BINREL and not (n.get('props') or {}).get('alignMark'):
                return True
        elif t == 'template' and n.get('template') in ('fence',):
            continue
        elif t in ('matrix', 'pile'):
            continue
    return False


def to_unicodemath(doc_or_node: Any, *, style: Optional[str] = None) -> str:
    """Serialise a Formularly AST document or node to Word UnicodeMath."""
    writer = UnicodeMathWriter()
    if isinstance(doc_or_node, dict) and doc_or_node.get('type') == 'math':
        return writer.write(C.normalize_math(doc_or_node))
    if isinstance(doc_or_node, (list, dict)):
        return writer.write(C.normalize_math(doc_or_node))
    return ''


def ast_to_unicodemath(doc_or_node: Any, *, style: Optional[str] = None) -> str:
    return to_unicodemath(doc_or_node, style=style)


__all__ = [
    'UnicodeMathError', 'UnicodeMathParser', 'UnicodeMathWriter',
    'parse_unicodemath_details', 'from_unicodemath', 'unicodemath_to_ast',
    'split_equation_number', 'to_unicodemath', 'ast_to_unicodemath',
]
