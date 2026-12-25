"""LaTeX codec for Formularly's equation AST (Python standard library only).

This is a direct Python implementation of the conversion rules used by
``app/js/core/latex.js`` so Python tools (document import, clipboard
normalisation, batch conversion, tests) can parse LaTeX into the same JSON AST
the browser editor produces and serialise that AST back to LaTeX.

    >>> from latex_codec import from_latex, to_latex
    >>> doc = from_latex(r"\\frac{a}{b} + \\sqrt{x_i}")
    >>> to_latex(doc)
    '\\\\frac{a}{b} + \\\\sqrt{x_i}'

Supported constructs mirror the editor's template set: fractions and their
variants, binomials, roots, scripts (including prescripts and tensors), n-ary
operators, fences and ``\\left``/``\\right`` delimiters, matrices and aligned
environments, cases, piles, accents, over/under scripts, extensible arrows,
boxes, strike-through, spacing, font roles, colours, ``\\text`` and chemistry
placeholders.  Unknown commands are preserved as ``□`` characters carrying the
original source in ``props.unknownLatex`` so serialisation round-trips.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:  # package import (equation_editor.eqbridge) or standalone module
    from . import linear_common as C
except ImportError:  # pragma: no cover
    import linear_common as C


class LatexParseError(ValueError):
    """Raised when LaTeX input cannot be tokenised or parsed."""


# ---------------------------------------------------------------------------
# Tokeniser (mirrors tokenize() in app/js/core/latex.js)
# ---------------------------------------------------------------------------
def tokenize(src: str) -> List[Dict[str, Any]]:
    tokens: List[Dict[str, Any]] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == '%':
            while i < n and src[i] != '\n':
                i += 1
            continue
        if ch == '\\':
            start = i
            if i + 1 < n and src[i + 1] == '\\':
                tokens.append({'type': 'rowsep', 'raw': '\\\\', 'start': start, 'end': i + 2})
                i += 2
                continue
            if i + 1 >= n:
                tokens.append({'type': 'command', 'name': '', 'raw': '\\', 'start': start, 'end': i + 1})
                i += 1
                continue
            nxt = src[i + 1]
            if nxt.isascii() and nxt.isalpha():
                j = i + 1
                while j < n and src[j].isascii() and src[j].isalpha():
                    j += 1
                if j < n and src[j] == '*' and src[i + 1:j] in ('operatorname', 'hspace', 'vspace'):
                    j += 1
                name = src[i + 1:j]
                tokens.append({'type': 'command', 'name': name, 'raw': src[i:j], 'start': start, 'end': j})
                i = j
            else:
                tokens.append({'type': 'command', 'name': nxt, 'raw': '\\' + nxt, 'start': start, 'end': i + 2})
                i += 2
            continue
        if ch == '{':
            tokens.append({'type': 'lbrace', 'raw': '{', 'start': i, 'end': i + 1})
            i += 1
            continue
        if ch == '}':
            tokens.append({'type': 'rbrace', 'raw': '}', 'start': i, 'end': i + 1})
            i += 1
            continue
        if ch == '^':
            tokens.append({'type': 'sup', 'raw': '^', 'start': i, 'end': i + 1})
            i += 1
            continue
        if ch == '_':
            tokens.append({'type': 'sub', 'raw': '_', 'start': i, 'end': i + 1})
            i += 1
            continue
        if ch == '&':
            tokens.append({'type': 'amp', 'raw': '&', 'start': i, 'end': i + 1})
            i += 1
            continue
        if ch == "'":
            tokens.append({'type': 'prime', 'raw': "'", 'start': i, 'end': i + 1})
            i += 1
            continue
        if ch.isspace():
            j = i
            while j < n and src[j].isspace():
                j += 1
            tokens.append({'type': 'space', 'raw': src[i:j], 'start': i, 'end': j})
            i = j
            continue
        tokens.append({'type': 'char', 'value': ch, 'raw': ch, 'start': i, 'end': i + 1})
        i += 1
    return tokens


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


def normalize_unicode_scripts(s: str) -> str:
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] in SUP_MAP:
            buf = []
            while i < n and s[i] in SUP_MAP:
                buf.append(SUP_MAP[s[i]])
                i += 1
            out.append('^{' + ''.join(buf) + '}')
        elif s[i] in SUB_MAP:
            buf = []
            while i < n and s[i] in SUB_MAP:
                buf.append(SUB_MAP[s[i]])
                i += 1
            out.append('_{' + ''.join(buf) + '}')
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


# ---------------------------------------------------------------------------
# Parser (mirrors LatexParser in app/js/core/latex.js)
# ---------------------------------------------------------------------------
FUNCTIONS = C.FUNCTIONS
LIMIT_FUNCTIONS = C.LIMIT_FUNCTIONS
BIG_OPS = C.BIG_OPS
LATEX_TO_CHAR = C.LATEX_TO_CHAR

ACCENTS = {
    'hat': 'hat', 'widehat': 'widehat', 'tilde': 'tilde', 'widetilde': 'widetilde',
    'bar': 'bar', 'vec': 'vec', 'dot': 'dot', 'ddot': 'ddot', 'dddot': 'dddot',
    'check': 'check', 'breve': 'breve', 'mathring': 'ring',
    'overrightarrow': 'overrightarrow', 'overleftarrow': 'overleftarrow',
    'overleftrightarrow': 'overleftrightarrow', 'underrightarrow': 'underarrow',
    'underleftarrow': 'underleftarrow', 'dotunder': 'underdot',
    'undertilde': 'undertilde',
}
OVERUNDER_CMDS = {
    'overline': 'overline', 'underline': 'underline', 'overbrace': 'overbrace',
    'underbrace': 'underbrace', 'overarrow': 'overarrow', 'underarrow': 'underarrow',
    'underrightarrow': 'underarrow',
}
ARROW_CMDS = {
    'xrightarrow': 'rightarrow', 'xleftarrow': 'leftarrow', 'xleftrightarrow': 'leftrightarrow',
    'xRightarrow': 'Rightarrow', 'xLeftarrow': 'Leftarrow', 'xLeftrightarrow': 'Leftrightarrow',
    'xmapsto': 'mapsto', 'xrightharpoonup': 'rightharpoonup', 'xleftharpoonup': 'leftharpoonup',
    'xrightleftharpoons': 'equilibrium', 'xleftrightharpoons': 'equilibrium',
    'xlongequal': 'longequal',
}
STYLE_CMDS = {
    'mathbf': 'vector', 'boldsymbol': 'vector', 'bm': 'vector', 'mathit': 'variable',
    'mathrm': 'function', 'mathbb': 'blackboard', 'mathcal': 'script', 'mathscr': 'script',
    'mathfrak': 'fraktur', 'mathsf': 'sans', 'mathtt': 'mono', 'mathnormal': None,
}
MATRIX_ENVS = {
    'matrix': {'fence': None, 'align': 'c'},
    'pmatrix': {'fence': 'paren', 'align': 'c'},
    'bmatrix': {'fence': 'bracket', 'align': 'c'},
    'Bmatrix': {'fence': 'brace', 'align': 'c'},
    'vmatrix': {'fence': 'bar', 'align': 'c'},
    'Vmatrix': {'fence': 'norm', 'align': 'c'},
    'smallmatrix': {'fence': None, 'align': 'c', 'small': True},
}
PILE_ENVS = {
    'aligned': 'al', 'align*': 'al', 'alignedat': 'al', 'split': 'al',
    'eqnarray': 'al', 'eqnarray*': 'al', 'gathered': 'c', 'gather': 'c',
    'gather*': 'c', 'multline': 'l', 'multline*': 'l',
}
DELIMITER_COMMANDS = {
    '{': '{', 'lbrace': '{', '}': '}', 'rbrace': '}', '|': '‖', 'Vert': '‖',
    'vert': '|', 'langle': '⟨', 'rangle': '⟩', 'lfloor': '⌊', 'rfloor': '⌋',
    'lceil': '⌈', 'rceil': '⌉', 'llbracket': '⟦', 'rrbracket': '⟧',
    'lBrack': '⟦', 'rBrack': '⟧', 'lgroup': '⟮', 'rgroup': '⟯',
    'backslash': '\\',
}
IGNORED_COMMANDS = frozenset((
    'label', 'nonumber', 'notag', 'displaystyle', 'textstyle', 'scriptstyle',
    'scriptscriptstyle', 'limits', 'nolimits', 'mathstrut', 'strut',
    'allowbreak', 'nobreak', 'ignorespaces', 'relax', 'quad', 'sloppy',
))
FENCE_SIZING = frozenset((
    'left', 'right', 'middle', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr',
    'Bigl', 'Bigr', 'biggl', 'biggr', 'Biggl', 'Biggr', 'bigm', 'Bigm',
))
ACCENT_OVERUNDER = frozenset((
    'overrightarrow', 'overleftarrow', 'overleftrightarrow', 'underrightarrow',
    'underarrow',
))


def decode_text_escapes(s: str) -> str:
    s = re.sub(r'\\([{}%$#&_ ]|textbackslash)',
               lambda m: '\\' if m.group(1) == 'textbackslash' else m.group(1), s)
    return s.replace('~', ' ').replace('\u00a0', ' ')


def apply_style(nodes: List[Dict[str, Any]], role: Optional[str]) -> None:
    if not role:
        return
    for n in nodes:
        if not isinstance(n, dict):
            continue
        if n.get('type') == 'char':
            val = n.get('value') or ''
            if any(c.isalpha() for c in val) or any(c.isdigit() for c in val):
                n['role'] = role
        elif isinstance(n.get('slots'), list):
            for slot in n['slots']:
                apply_style(slot, role)


def apply_color(nodes: Sequence[Dict[str, Any]], color: str) -> None:
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        n['color'] = color
        for slot in n.get('slots') or []:
            apply_color(slot, color)
        if isinstance(n.get('children'), list):
            apply_color(n['children'], color)
        if isinstance(n.get('rows'), list):
            for r in n['rows']:
                if isinstance(r, list):
                    apply_color(r, color)
                elif isinstance(r, dict) and isinstance(r.get('cells'), list):
                    for c in r['cells']:
                        apply_color(c, color)


class LatexParser:
    def __init__(self, tokens: List[Dict[str, Any]], opts: Optional[Dict[str, Any]] = None):
        self.tokens = tokens
        self.pos = 0
        self.opts = opts or {}
        self.warnings: List[str] = []

    # -- token helpers ------------------------------------------------------
    def eof(self) -> bool:
        return self.pos >= len(self.tokens)

    def peek(self) -> Optional[Dict[str, Any]]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def next(self) -> Optional[Dict[str, Any]]:
        if self.eof():
            return None
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def skip_spaces(self) -> None:
        while not self.eof() and self.peek()['type'] == 'space':
            self.pos += 1

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def parse(self) -> Dict[str, Any]:
        children = self.parse_sequence()
        return {'children': children, 'warnings': self.warnings}

    # -- grammar ------------------------------------------------------------
    def parse_sequence(self, stop_at_bin_rel: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        while not self.eof():
            self.skip_spaces()
            if self.eof():
                break
            tok = self.peek()
            ttype = tok['type']
            if ttype == 'rbrace':
                break
            if ttype in ('amp', 'rowsep'):
                break
            if ttype == 'command' and tok['name'] in ('end', 'right', 'middle', 'cr', '\\'):
                break
            if ttype in ('sup', 'sub'):
                sub, sup = self.parse_script_markers()
                base = self.parse_single_atom_safe()
                out.append(self.make_scripts(base, sub, sup, {'pre': True}))
                continue
            if ttype == 'prime':
                count = 0
                while self.peek() is not None and self.peek()['type'] == 'prime':
                    self.pos += 1
                    count += 1
                prime_nodes = [C.char('′', 'symbol') for _ in range(count)]
                if out:
                    self.attach_sup(out, prime_nodes)
                else:
                    out.extend(prime_nodes)
                continue
            if stop_at_bin_rel:
                cls = self.peek_atom_class()
                if cls in ('bin', 'rel', 'close', 'punct'):
                    break
            before = len(out)
            self.parse_atom_into(out)
            if len(out) > before:
                produced = out[before:]
                single = produced[0] if len(produced) == 1 else None
                if single and single.get('type') == 'template' and single.get('template') == 'nary':
                    continue
                sub = None
                sup = None
                primes = 0
                while not self.eof():
                    t = self.peek()
                    if t['type'] == 'space':
                        self.pos += 1
                        continue
                    if t['type'] == 'sub' and sub is None:
                        self.pos += 1
                        sub = self.parse_argument_nodes()
                        continue
                    if t['type'] == 'sup' and sup is None:
                        self.pos += 1
                        sup = self.parse_argument_nodes()
                        continue
                    if t['type'] == 'prime':
                        self.pos += 1
                        primes += 1
                        continue
                    break
                if sub or sup or primes:
                    if (len(produced) == 1 and produced[0].get('type') == 'template'
                            and produced[0].get('template') == 'scripts'):
                        node = produced[0]
                        props = node.setdefault('props', {})
                        if props.get('pre') and (node['slots'][1] or node['slots'][2]
                                                 if len(node['slots']) > 2 else False):
                            post_sub = sub or []
                            post_sup = list(sup or []) + [C.char('′', 'symbol') for _ in range(primes)]
                            out[before:before + 1] = [C.template('scripts',
                                                                 [node['slots'][0], node['slots'][1] if len(node['slots']) > 1 else [],
                                                                  node['slots'][2] if len(node['slots']) > 2 else [],
                                                                  post_sub, post_sup],
                                                                 {'pre': True, 'tensor': True, 'hasSub': True, 'hasSup': True})]
                        else:
                            if sub:
                                node['slots'][1] = sub
                                props['hasSub'] = True
                            if sup or primes:
                                node['slots'][2] = list(sup or []) + [C.char('′', 'symbol') for _ in range(primes)]
                                props['hasSup'] = True
                    else:
                        sup_final = list(sup or []) + [C.char('′', 'symbol') for _ in range(primes)]
                        out[before:before + len(produced)] = [self.make_scripts(produced, sub, sup_final, {})]
        return out

    def peek_atom_class(self) -> str:
        tok = self.peek()
        if tok is None:
            return 'eof'
        if tok['type'] == 'char':
            v = tok['value']
            if v == '&':
                return 'align'
            if v in '+−-±∓':
                return 'bin'
            if v in '=<>≤≥≠≈≡∼≃≅∝→←↔⇒⇐⇔':
                return 'rel'
            if v in ')]}⟩':
                return 'close'
            if v in ',;':
                return 'punct'
            return 'ord'
        if tok['type'] == 'command':
            name = tok['name']
            if name in ('right', 'end', 'middle', 'rbrace'):
                return 'close'
            ch = LATEX_TO_CHAR.get(name)
            if ch:
                if ch in '+−-±∓×÷·∪∩∨∧':
                    return 'bin'
                if ch in '=<>≤≥≠≈≡∼≃≅∝→←↔⇒⇐⇔':
                    return 'rel'
                if ch in ')]}⟩':
                    return 'close'
            if name in BIG_OPS:
                return 'op'
            return 'ord'
        if tok['type'] in ('rbrace', 'amp', 'rowsep'):
            return 'close'
        return 'ord'

    def parse_script_markers(self) -> Tuple[Optional[List[Dict[str, Any]]], Optional[List[Dict[str, Any]]]]:
        sub: Optional[List[Dict[str, Any]]] = None
        sup: Optional[List[Dict[str, Any]]] = None
        while not self.eof():
            t = self.peek()
            if t['type'] == 'space':
                self.pos += 1
                continue
            if t['type'] == 'sub' and sub is None:
                self.pos += 1
                sub = self.parse_argument_nodes()
                continue
            if t['type'] == 'sup' and sup is None:
                self.pos += 1
                sup = self.parse_argument_nodes()
                continue
            if t['type'] == 'command' and t['name'] in ('limits', 'nolimits'):
                self.pos += 1
                continue
            break
        return sub, sup

    def parse_single_atom_safe(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        self.parse_atom_into(out)
        return out

    def make_scripts(self, base: Optional[List[Dict[str, Any]]],
                     sub: Optional[List[Dict[str, Any]]],
                     sup: Optional[List[Dict[str, Any]]],
                     props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p = {'hasSub': bool(sub), 'hasSup': bool(sup)}
        if props:
            p.update(props)
        return C.template('scripts', [base or [], sub or [], sup or []], p)

    def attach_sup(self, out: List[Dict[str, Any]], sup_nodes: List[Dict[str, Any]]) -> None:
        if not out:
            out.extend(sup_nodes)
            return
        last = out[-1]
        if last.get('type') == 'template' and last.get('template') == 'scripts':
            slots = last.setdefault('slots', [[], [], []])
            while len(slots) < 3:
                slots.append([])
            slots[2] = list(slots[2] or []) + list(sup_nodes)
            last.setdefault('props', {})['hasSup'] = True
        else:
            out[-1] = self.make_scripts([last], None, sup_nodes, {})

    def parse_argument_nodes(self) -> List[Dict[str, Any]]:
        self.skip_spaces()
        if self.eof():
            return []
        tok = self.peek()
        if tok['type'] == 'lbrace':
            self.pos += 1
            nodes = self.parse_sequence()
            self.skip_spaces()
            if self.peek() is not None and self.peek()['type'] == 'rbrace':
                self.pos += 1
            else:
                self.warn('Missing closing brace')
            return nodes
        return self.parse_single_atom_safe()

    def read_raw_group(self) -> str:
        self.skip_spaces()
        tok = self.peek()
        if tok is None or tok['type'] != 'lbrace':
            t = self.next()
            return '' if t is None else str(t.get('raw', t.get('value', '')))
        self.pos += 1
        depth = 1
        out: List[str] = []
        while not self.eof():
            t = self.next()
            if t['type'] == 'lbrace':
                depth += 1
                out.append('{')
            elif t['type'] == 'rbrace':
                depth -= 1
                if depth == 0:
                    break
                out.append('}')
            elif t['type'] == 'command':
                out.append(t.get('raw', ''))
            else:
                out.append(str(t.get('raw', t.get('value', ''))))
        return ''.join(out)

    def read_optional_raw(self) -> Optional[str]:
        self.skip_spaces()
        tok = self.peek()
        if tok is None or tok['type'] != 'char' or tok.get('value') != '[':
            return None
        self.pos += 1
        depth = 0
        out: List[str] = []
        while not self.eof():
            t = self.next()
            if t['type'] == 'char' and t.get('value') == '[':
                depth += 1
            if t['type'] == 'char' and t.get('value') == ']':
                if depth == 0:
                    break
                depth -= 1
            if t['type'] == 'lbrace':
                depth += 1000
            if t['type'] == 'rbrace':
                depth -= 1000
            out.append(str(t.get('raw', t.get('value', ''))))
        return ''.join(out)

    def parse_optional_nodes(self) -> Optional[List[Dict[str, Any]]]:
        raw = self.read_optional_raw()
        if raw is None:
            return None
        p = LatexParser(tokenize(raw), self.opts)
        r = p.parse()
        self.warnings.extend(r['warnings'])
        return r['children']

    def parse_atom_into(self, out: List[Dict[str, Any]]) -> None:
        tok = self.peek()
        if tok is None:
            return
        ttype = tok['type']
        if ttype == 'space':
            self.pos += 1
            return
        if ttype == 'char':
            self.pos += 1
            value = tok['value']
            if value == '~':
                out.append(C.space('quad'))
                return
            if value == '$':
                return
            out.append(C.char(value))
            return
        if ttype == 'lbrace':
            self.pos += 1
            inner = self.parse_sequence()
            self.skip_spaces()
            if self.peek() is not None and self.peek()['type'] == 'rbrace':
                self.pos += 1
            else:
                self.warn('Missing closing brace')
            out.extend(inner)
            return
        if ttype == 'prime':
            self.pos += 1
            count = 1
            while self.peek() is not None and self.peek()['type'] == 'prime':
                self.pos += 1
                count += 1
            out.extend(C.char('′', 'symbol') for _ in range(count))
            return
        if ttype == 'command':
            self.pos += 1
            self.parse_command(tok, out)
            return
        self.pos += 1
        raw = tok.get('raw')
        if raw:
            out.append(C.char(raw[0]))

    def parse_command(self, tok: Dict[str, Any], out: List[Dict[str, Any]]) -> None:
        name = tok['name']
        if name == '|':
            out.append(C.char('‖'))
            return
        if name == 'vert':
            out.append(C.char('|'))
            return
        if name in ('{', '}', '%', '&', '#', '$', '_'):
            out.append(C.char(name))
            return
        if name in ('{}', '\\'):
            return
        if name in (',', 'thinspace'):
            out.append(C.space('thin'))
            return
        if name == ':':
            out.append(C.space('medium'))
            return
        if name == ';':
            out.append(C.space('thick'))
            return
        if name == '!':
            out.append(C.space('negthin'))
            return
        if name in (' ', 'space'):
            out.append(C.space('custom', 0.25))
            return
        if name == 'quad':
            out.append(C.space('quad'))
            return
        if name == 'qquad':
            out.append(C.space('quad'))
            out.append(C.space('quad'))
            return
        if name == 'enspace':
            out.append(C.space('custom', 0.5))
            return
        if name in ('hspace', 'hspace*', 'kern'):
            raw = self.read_raw_group().strip()
            m = re.match(r'^([+-]?[0-9.]+)\s*(em|ex|pt|mu)?$', raw)
            val = float(m.group(1)) if m else 0.25
            unit = m.group(2) if m else None
            em = val / 10 if unit == 'pt' else val * 0.5 if unit == 'ex' else val
            out.append(C.space('custom', em))
            return
        if name in FENCE_SIZING:
            self.parse_fence_command(name, out)
            return
        if name in ('frac', 'dfrac', 'tfrac', 'cfrac', 'slashfrac', 'bevelfrac',
                    'piecefrac', 'continuedfrac', 'binom', 'dbinom', 'tbinom'):
            variant = ('slash' if 'slash' in name else 'beveled' if 'bevel' in name
                       else 'piece' if ('piece' in name or name == 'tfrac') else 'bar')
            a = self.parse_argument_nodes()
            b = self.parse_argument_nodes()
            if name in ('binom', 'dbinom', 'tbinom'):
                out.append(C.binom(a, b))
            else:
                props = {'variant': variant}
                if name in ('cfrac', 'continuedfrac'):
                    props['continued'] = True
                out.append(C.template('frac', [a, b], props))
            return
        if name in ('over', 'atop', 'choose'):
            den = self.parse_argument_nodes()
            num = out[:]
            del out[:]
            if name == 'choose':
                out.append(C.binom(num, den))
            else:
                out.append(C.template('frac', [num, den], {'variant': 'piece' if name == 'atop' else 'bar'}))
            return
        if name == 'sqrt':
            index = self.parse_optional_nodes()
            radicand = self.parse_argument_nodes()
            if index:
                out.append(C.template('root', [radicand, index], {'index': True}))
            else:
                out.append(C.template('root', [radicand], {'index': False}))
            return
        if name == 'longdiv':
            a = self.parse_argument_nodes()
            b = self.parse_argument_nodes()
            out.append(C.template('longdiv', [a, b], {}))
            return
        if name == 'prescript':
            sup = self.parse_argument_nodes()
            sub = self.parse_argument_nodes()
            base = self.parse_argument_nodes()
            out.append(C.template('scripts', [base, sub, sup],
                                  {'pre': True, 'hasSub': bool(sub), 'hasSup': bool(sup)}))
            return
        if name == 'tensor':
            base = self.parse_argument_nodes()
            pre_sub = self.parse_argument_nodes()
            pre_sup = self.parse_argument_nodes()
            post_sub = self.parse_argument_nodes()
            post_sup = self.parse_argument_nodes()
            out.append(C.template('scripts', [base, pre_sub, pre_sup, post_sub, post_sup],
                                  {'pre': True, 'tensor': True, 'hasSub': True, 'hasSup': True}))
            return
        if name == 'mathop':
            op_nodes = self.parse_argument_nodes()
            op = C.to_plain_text(op_nodes)
            limits, sub, sup = self._collect_nary_limits()
            body = self.parse_sequence(stop_at_bin_rel=True)
            out.append(C.nary(op, body, sub, sup, {'limits': limits, 'operatorText': True}))
            return
        if name in BIG_OPS:
            op, integral = BIG_OPS[name]
            limits = 'scripts' if integral else 'auto'
            limits, sub, sup = self._collect_nary_limits(limits)
            body = self.parse_sequence(stop_at_bin_rel=True)
            out.append(C.nary(op, body, sub, sup, {'limits': limits, 'integral': bool(integral)}))
            return
        if name in LIMIT_FUNCTIONS:
            limits, sub, sup = self._collect_nary_limits()
            body = self.parse_sequence(stop_at_bin_rel=True)
            out.append(C.nary(name, body, sub, sup,
                              {'limits': 'abovebelow' if limits == 'auto' else limits, 'operatorText': True}))
            return
        if name in FUNCTIONS:
            out.append(C.text(name, 'function'))
            return
        if name in ('operatorname', 'operatorname*'):
            raw = self.read_raw_group()
            out.append(C.text(raw, 'function'))
            return
        if name in ('text', 'textrm', 'textnormal', 'mbox', 'textup', 'textit',
                    'textbf', 'textsf', 'texttt'):
            raw = self.read_raw_group()
            role = 'text'
            if name == 'textbf':
                role = 'vector'
            elif name == 'texttt':
                role = 'mono'
            elif name == 'textsf':
                role = 'sans'
            out.append(C.text(decode_text_escapes(raw), role))
            return
        if name in ('color', 'textcolor', 'colorbox'):
            color = self.read_raw_group().strip()
            if name == 'color' and (self.peek() is None or self.peek()['type'] != 'lbrace'):
                body = self.parse_sequence(stop_at_bin_rel=True)
                apply_color(body, color)
                out.extend(body)
                return
            body = self.parse_argument_nodes()
            if name == 'colorbox':
                out.append(C.box('rect', body, fill=color))
            else:
                apply_color(body, color)
                out.extend(body)
            return
        if name in STYLE_CMDS:
            body = self.parse_argument_nodes()
            apply_style(body, STYLE_CMDS[name])
            out.extend(body)
            return
        if name in ('boxed', 'fbox', 'framebox'):
            shape = 'rect'
            fill = None
            stroke = None
            if name == 'boxed':
                opt = self.read_optional_raw()
                if opt:
                    for part in opt.split(','):
                        kv = part.split('=')
                        k = kv[0].strip()
                        v = kv[1].strip() if len(kv) > 1 else ''
                        if k in ('shape', 'rounded', 'circle'):
                            shape = v or k
                        elif k == 'fill':
                            fill = v
                        elif k == 'stroke':
                            stroke = v
            body = self.parse_argument_nodes()
            props = {}
            if fill:
                props['fill'] = fill
            if stroke:
                props['stroke'] = stroke
            out.append(C.box(shape, body, **props))
            return
        if name in ('cancel', 'bcancel', 'xcancel', 'sout'):
            body = self.parse_argument_nodes()
            kind = 'cross' if name == 'bcancel' else 'double' if name == 'xcancel' else 'single'
            out.append(C.strike(kind, body))
            return
        if name in ACCENTS:
            base = self.parse_argument_nodes()
            out.append(C.template('accent', [base], {'kind': ACCENTS[name]}))
            return
        if name == 'not':
            base = self.parse_argument_nodes()
            out.append(C.template('accent', [base], {'kind': 'not'}))
            return
        if name in OVERUNDER_CMDS:
            kind = OVERUNDER_CMDS[name]
            base = self.parse_argument_nodes()
            label = None
            if kind in ('overbrace', 'underbrace'):
                self.skip_spaces()
                t = self.peek()
                if t is not None and t['type'] in ('sup', 'sub'):
                    self.pos += 1
                    label = self.parse_argument_nodes()
            out.append(C.template('overunder', [base] + ([label] if label else []), {'kind': kind}))
            return
        if name in ('overset', 'underset', 'stackrel'):
            annotation = self.parse_argument_nodes()
            base = self.parse_argument_nodes()
            out.append(C.template('overunder', [base, annotation], {'kind': name}))
            return
        if name in ARROW_CMDS:
            below = self.parse_optional_nodes() or []
            above = self.parse_argument_nodes()
            out.append(C.template('arrow', [above, below], {'kind': ARROW_CMDS[name]}))
            return
        if name == 'begin':
            env = self.read_raw_group().strip()
            self.parse_environment(env, out)
            return
        if name == 'end':
            self.read_raw_group()
            return
        if name in ('ce', 'pu'):
            raw = self.read_raw_group()
            text_nodes = [C.text(raw, 'chem')]
            if re.search(r'(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)', raw):
                out.append(C.template('chem-equation', [text_nodes], {'source': raw}))
            else:
                out.append(C.template('chem-formula', [text_nodes], {'source': raw, 'mode': 'formula'}))
            return
        if name == 'chemfig':
            raw = self.read_raw_group()
            out.append({'type': 'chem-structure', 'props': {'smiles': raw}})
            return
        if name == 'orbital':
            raw = self.read_raw_group()
            out.append({'type': 'orbital', 'props': {'config': raw}})
            return
        if name in ('phantom', 'hphantom', 'vphantom'):
            body = self.parse_argument_nodes()
            out.append(C.template('phantom', [body], {'kind': name}))
            return
        if name == 'substack':
            rows = self.parse_substack_rows()
            out.append(C.pile(rows, align='c', substack=True))
            return
        if name == 'tag':
            raw = self.read_raw_group()
            out.append(C.text('(' + raw + ')', 'function'))
            return
        if name in IGNORED_COMMANDS:
            return
        if name == 'hline':
            out.append({'type': 'char', 'value': '', 'role': 'symbol', 'props': {'hline': True}})
            return
        if name == 'vline':
            out.append({'type': 'char', 'value': '', 'role': 'symbol', 'props': {'vline': True}})
            return
        if name in ('mathbin', 'mathrel', 'mathord', 'mathopen', 'mathclose',
                    'mathpunct', 'mathinner'):
            body = self.parse_argument_nodes()
            role = {
                'mathbin': 'operator', 'mathrel': 'relation', 'mathopen': 'open',
                'mathclose': 'close', 'mathpunct': 'punctuation',
            }.get(name, 'symbol')
            for n in body:
                if n.get('type') == 'char':
                    n['role'] = role
            out.extend(body)
            return
        if name in LATEX_TO_CHAR:
            ch = LATEX_TO_CHAR[name]
            if ch == '\u2003':
                out.append(C.space('quad'))
            elif ch == '\u2003\u2003':
                out.append(C.space('quad'))
                out.append(C.space('quad'))
            elif ch == '\u2009':
                out.append(C.space('thin'))
            else:
                out.append(C.char(ch))
            return
        self.warn('Unknown LaTeX command \\' + name)
        out.append({'type': 'char', 'value': '□', 'role': 'symbol',
                    'props': {'unknownLatex': '\\' + name}})

    def _collect_nary_limits(self, initial: str = 'auto') -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
        limits = initial
        sub: List[Dict[str, Any]] = []
        sup: List[Dict[str, Any]] = []
        while not self.eof():
            t = self.peek()
            if t['type'] == 'space':
                self.pos += 1
                continue
            if t['type'] == 'command' and t['name'] == 'limits':
                limits = 'abovebelow'
                self.pos += 1
                continue
            if t['type'] == 'command' and t['name'] == 'nolimits':
                limits = 'scripts'
                self.pos += 1
                continue
            if t['type'] == 'sub' and not sub:
                self.pos += 1
                sub = self.parse_argument_nodes()
                continue
            if t['type'] == 'sup' and not sup:
                self.pos += 1
                sup = self.parse_argument_nodes()
                continue
            break
        return limits, sub, sup

    def parse_fence_command(self, name: str, out: List[Dict[str, Any]]) -> None:
        if name == 'middle':
            d = self.read_delimiter()
            out.append(C.char(d, 'close'))
            return
        if name != 'left':
            d = self.read_delimiter()
            if d:
                out.append(C.char(d, 'open' if name in ('bigl', 'Bigl', 'biggl', 'Biggl') else 'close'))
            return
        left = self.read_delimiter()
        segments = [self.parse_sequence()]
        middle: Optional[str] = None
        while (self.peek() is not None and self.peek()['type'] == 'command'
               and self.peek()['name'] == 'middle'):
            self.pos += 1
            m = self.read_delimiter()
            middle = (middle or '') + (m or '')
            segments.append(self.parse_sequence())
        right = ''
        if (self.peek() is not None and self.peek()['type'] == 'command'
                and self.peek()['name'] == 'right'):
            self.pos += 1
            right = self.read_delimiter()
        else:
            self.warn('Missing \\right for \\left')
        if len(segments) == 1:
            body = segments[0]
            if (len(body) == 1 and body[0].get('type') == 'matrix'
                    and not (body[0].get('props') or {}).get('fence')):
                fm = {'(': 'paren', ')': 'paren', '[': 'bracket', ']': 'bracket',
                      '{': 'brace', '}': 'brace', '|': 'bar', '‖': 'norm'}.get(left)
                if fm and ((fm == 'paren' and right == ')') or (fm == 'bracket' and right == ']')
                            or (fm == 'brace' and right == '}') or (fm == 'bar' and right == '|')
                            or (fm == 'norm' and right == '‖')):
                    body[0].setdefault('props', {})['fence'] = fm
                    out.append(body[0])
                    return
                if left == '|' and right == '|':
                    body[0].setdefault('props', {})['fence'] = 'bar'
                    out.append(body[0])
                    return
            out.append(C.template('fence', [body], {'left': '' if left == '.' else left,
                                                    'right': '' if right == '.' else right}))
            return
        out.append(C.template('fence', segments, {'left': '' if left == '.' else left,
                                                  'right': '' if right == '.' else right,
                                                  'middle': middle or '|'}))

    def read_delimiter(self) -> str:
        self.skip_spaces()
        t = self.next()
        if t is None:
            return ''
        if t['type'] == 'char':
            return '' if t['value'] == '.' else t['value']
        if t['type'] == 'command':
            if t['name'] in DELIMITER_COMMANDS:
                return DELIMITER_COMMANDS[t['name']]
            if t['name'] in LATEX_TO_CHAR:
                return LATEX_TO_CHAR[t['name']]
        return str(t.get('raw', ''))

    def parse_substack_rows(self) -> List[List[Dict[str, Any]]]:
        self.skip_spaces()
        if self.peek() is None or self.peek()['type'] != 'lbrace':
            return [[]]
        self.pos += 1
        depth = 1
        rows: List[List[Dict[str, Any]]] = [[]]
        while not self.eof():
            t = self.next()
            if t['type'] == 'lbrace':
                depth += 1
            if t['type'] == 'rbrace':
                depth -= 1
                if depth == 0:
                    break
            if t['type'] == 'rowsep' and depth == 1:
                rows.append([])
                continue
            rows[-1].append(t)
        return [LatexParser(r, self.opts).parse_sequence() for r in rows]

    def collect_environment(self, env_name: str) -> List[List[List[Dict[str, Any]]]]:
        rows: List[List[List[Dict[str, Any]]]] = [[[]]]
        current = rows[0][0]
        brace_depth = 0
        env_stack = [env_name]
        while not self.eof():
            t = self.next()
            if t['type'] == 'command' and t['name'] == 'begin':
                value, toks = self.read_raw_group_from_tokens()
                env_stack.append(value.strip())
                current.append(t)
                current.extend(toks)
                continue
            if t['type'] == 'command' and t['name'] == 'end':
                value, toks = self.read_raw_group_from_tokens()
                closed = value.strip()
                if len(env_stack) == 1 and closed == env_name:
                    break
                if len(env_stack) > 1:
                    env_stack.pop()
                current.append(t)
                current.extend(toks)
                continue
            if brace_depth == 0 and len(env_stack) == 1:
                if t['type'] == 'amp':
                    rows[-1].append([])
                    current = rows[-1][-1]
                    continue
                if t['type'] == 'rowsep' or (t['type'] == 'command' and t['name'] == 'cr'):
                    rows.append([[]])
                    current = rows[-1][0]
                    continue
            if t['type'] == 'lbrace':
                brace_depth += 1
            if t['type'] == 'rbrace':
                brace_depth = max(0, brace_depth - 1)
            current.append(t)
        while len(rows) > 1 and all(len(cell) == 0 for cell in rows[-1]):
            rows.pop()
        return rows

    def read_raw_group_from_tokens(self) -> Tuple[str, List[Dict[str, Any]]]:
        self.skip_spaces()
        tok = self.peek()
        if tok is None or tok['type'] != 'lbrace':
            return '', []
        toks: List[Dict[str, Any]] = []
        self.pos += 1
        depth = 1
        value: List[str] = []
        while not self.eof():
            t = self.next()
            if t['type'] == 'lbrace':
                depth += 1
                value.append('{')
            elif t['type'] == 'rbrace':
                depth -= 1
                if depth == 0:
                    break
                value.append('}')
            else:
                value.append(str(t.get('raw', t.get('value', ''))))
            toks.append(t)
        return ''.join(value), toks

    def parse_environment(self, env: str, out: List[Dict[str, Any]]) -> None:
        if env in ('array', 'alignat', 'alignedat'):
            col_spec: Optional[str] = None
            if env == 'array':
                self.skip_spaces()
                if self.peek() is not None and self.peek()['type'] == 'lbrace':
                    col_spec = self.read_raw_group()
            elif env in ('alignat', 'alignedat'):
                self.read_raw_group()
            rows = self.collect_environment(env)
            parsed = [[LatexParser(cell, self.opts).parse_sequence() for cell in row] for row in rows]
            if env == 'array':
                col_aligns: List[str] = []
                col_lines: List[Dict[str, Any]] = []
                if col_spec:
                    col_idx = 0
                    for ch in re.sub(r'\s', '', col_spec):
                        if ch == '|':
                            col_lines.append({'after': max(0, col_idx - 1), 'style': 'solid'})
                        elif ch in 'lcr':
                            col_aligns.append(ch)
                            col_idx += 1
                grid = [row if row else [[]] for row in parsed]
                if not grid:
                    grid = [[[]]]
                max_cols = max(max(len(r) for r in grid), len(col_aligns) or 1)
                norm = [[(r[c] if c < len(r) else []) for c in range(max_cols)] for r in grid]
                out.append(C.matrix(norm, fence=None, align=col_aligns[0] if col_aligns else 'c',
                                    colAligns=col_aligns, colLines=col_lines))
                return
            if env in ('alignat', 'alignedat'):
                out.append(self.rows_to_pile(parsed, 'al'))
                return
        if env in MATRIX_ENVS:
            cfg = MATRIX_ENVS[env]
            rows = self.collect_environment(env)
            parsed = [[LatexParser(cell, self.opts).parse_sequence() for cell in row] for row in rows]
            grid = [row if row else [[]] for row in parsed]
            if not grid:
                grid = [[[]]]
            max_cols = max(max(len(r) for r in grid), 1)
            norm = [[(r[c] if c < len(r) else []) for c in range(max_cols)] for r in grid]
            props = {'fence': cfg['fence'], 'align': cfg['align']}
            if cfg.get('small'):
                props['small'] = True
            out.append(C.matrix(norm, **props))
            return
        if env in ('cases', 'dcases', 'rcases'):
            rows = self.collect_environment(env)
            parsed = [[LatexParser(cell, self.opts).parse_sequence() for cell in row] for row in rows]
            grid = parsed if parsed else [[[]]]
            max_cols = max(max(len(r) for r in grid), 1)
            norm = [[(r[c] if c < len(r) else []) for c in range(max_cols)] for r in grid]
            out.append(C.matrix(norm, fence='braceRight' if env == 'rcases' else 'braceLeft',
                                align='l', colAligns=['l'] * max_cols, env='cases', colGap=0.85))
            return
        if env in PILE_ENVS:
            rows = self.collect_environment(env)
            parsed = [[LatexParser(cell, self.opts).parse_sequence() for cell in row] for row in rows]
            out.append(self.rows_to_pile(parsed, PILE_ENVS[env]))
            return
        if env in ('equation', 'equation*', 'displaymath', 'math'):
            rows = self.collect_environment(env)
            for row in rows:
                for cell in row:
                    out.extend(LatexParser(cell, self.opts).parse_sequence())
            return
        self.warn('Unknown environment ' + env)
        rows = self.collect_environment(env)
        parsed = [[LatexParser(cell, self.opts).parse_sequence() for cell in row] for row in rows]
        out.append(self.rows_to_pile(parsed, 'l'))

    def rows_to_pile(self, parsed_cells: List[List[List[Dict[str, Any]]]], align: str) -> Dict[str, Any]:
        if align == 'al':
            grid = parsed_cells if parsed_cells else [[[]]]
            max_cols = max(max(len(r) for r in grid), 1)
            norm = [[(r[c] if c < len(r) else []) for c in range(max_cols)] for r in grid]
            col_aligns = ['r' if c % 2 == 0 else 'l' for c in range(max_cols)]
            return C.matrix(norm, fence=None, align='al', colAligns=col_aligns,
                            env='aligned', rowGap=0.28)
        rows: List[List[Dict[str, Any]]] = []
        for cells in parsed_cells:
            nodes: List[Dict[str, Any]] = []
            for idx, cell in enumerate(cells):
                if idx > 0:
                    nodes.append(C.align_mark())
                nodes.extend(cell)
            rows.append(nodes)
        if not rows:
            rows = [[]]
        return C.pile(rows, align=align)


# ---------------------------------------------------------------------------
# Public parsing API
# ---------------------------------------------------------------------------
def parse_latex_details(source: str, *, style: str = 'display') -> Dict[str, Any]:
    """Parse LaTeX and return ``{doc, warnings, source}``."""
    src = str(source if source is not None else '').strip()
    cleaned = src
    m = re.match(r'^\$\$([\s\S]*)\$\$$', cleaned)
    if m:
        cleaned = m.group(1)
    else:
        m = re.match(r'^\$([\s\S]*)\$$', cleaned)
        if m:
            cleaned = m.group(1)
        else:
            cleaned = re.sub(r'^\\\(([\s\S]*)\\\)$', r'\1', cleaned)
            cleaned = re.sub(r'^\\\[([\s\S]*)\\\]$', r'\1', cleaned)
    cleaned = normalize_unicode_scripts(cleaned)
    parser = LatexParser(tokenize(cleaned), {'style': style})
    result = parser.parse()
    return {
        'doc': C.math(result['children'], style=style),
        'warnings': result['warnings'],
        'source': src,
    }


def from_latex(source: str, *, style: str = 'display') -> Dict[str, Any]:
    """Parse LaTeX into a Formularly equation document."""
    return parse_latex_details(source, style=style)['doc']


def latex_to_ast(source: str, *, style: str = 'display') -> Dict[str, Any]:
    return from_latex(source, style=style)


# ---------------------------------------------------------------------------
# Serialiser (mirrors the serialiser in app/js/core/latex.js)
# ---------------------------------------------------------------------------
ROLE_STYLE = {
    'vector': 'mathbf', 'matrix': 'mathbf', 'tensor': 'boldsymbol',
    'blackboard': 'mathbb', 'fraktur': 'mathfrak', 'script': 'mathcal',
    'mono': 'mathtt', 'sans': 'mathsf',
}
_DEFAULT_ROLE_STYLE = {
    'vector': 'mathbf', 'matrix': 'mathbf', 'tensor': 'boldsymbol',
    'blackboard': 'mathbb', 'fraktur': 'mathfrak', 'script': 'mathcal',
    'mono': 'mathtt', 'sans': 'mathsf',
}


def _style_for_char(n: Dict[str, Any]) -> Optional[str]:
    if n.get('style') == 'bold':
        return 'mathbf'
    if n.get('style') == 'italic':
        return 'mathit'
    role = n.get('role')
    if role in ROLE_STYLE:
        return ROLE_STYLE[role]
    value = n.get('value') or ''
    default_role = C.classify_role(value)
    if role == 'function' and (any(ch.isalpha() for ch in value) or any(ch.isdigit() for ch in value)):
        return 'mathrm'
    if role in ('variable', 'symbol', 'number', 'operator', 'relation') and role != default_role:
        if role == 'number':
            return None
        if role == 'variable' and any(ch.isalpha() for ch in value):
            return None
    return None


def _escape_literal_char(ch: str) -> str:
    if ch in '{}\\^_&%#$':
        return '\\' + ch
    return ch


def _char_to_latex(n: Dict[str, Any]) -> str:
    ch = n.get('value') or ''
    if (n.get('props') or {}).get('alignMark'):
        return '&'
    if ch in C.CHAR_TO_LATEX:
        cmd = C.CHAR_TO_LATEX[ch]
        return cmd + ' ' if cmd[-1:].isalpha() else cmd
    if ch in ('−', '–'):
        return '-'
    if ch in ('\u00a0', ' '):
        return '\\ '
    return _escape_literal_char(ch)


def _serialize_sequence(nodes: Optional[Sequence[Dict[str, Any]]], opts: Optional[Dict[str, Any]] = None) -> str:
    if not nodes:
        return ''
    opts = opts or {}
    out: List[str] = []
    i = 0
    while i < len(nodes):
        n = nodes[i]
        if not isinstance(n, dict):
            i += 1
            continue
        if n.get('type') == 'char':
            style = _style_for_char(n)
            if style:
                j = i
                buf: List[Dict[str, Any]] = []
                while (j < len(nodes) and isinstance(nodes[j], dict) and nodes[j].get('type') == 'char'
                       and _style_for_char(nodes[j]) == style
                       and (nodes[j].get('color') or None) == (n.get('color') or None)):
                    buf.append(nodes[j])
                    j += 1
                inner = ''.join(_char_to_latex(c) for c in buf)
                if n.get('color'):
                    inner = '\\textcolor{%s}{%s}' % (n['color'], inner)
                out.append('\\%s{%s}' % (style, inner))
                i = j
                continue
            if n.get('color'):
                out.append('\\textcolor{%s}{%s}' % (n['color'], _char_to_latex(n)))
                i += 1
                continue
            if (n.get('props') or {}).get('unknownLatex'):
                out.append(n['props']['unknownLatex'])
                i += 1
                continue
            out.append(_char_to_latex(n))
            i += 1
            continue
        out.append(_serialize_node(n, opts))
        i += 1
    return ''.join(out)


def _group(nodes: Optional[Sequence[Dict[str, Any]]], opts: Optional[Dict[str, Any]] = None) -> str:
    return '{' + _serialize_sequence(nodes or [], opts) + '}'


def _delim_latex(d: Optional[str]) -> str:
    mapping = {
        '(': '(', ')': ')', '[': '[', ']': ']', '|': '|', '‖': '\\|',
        '⟨': '\\langle', '⟩': '\\rangle', '⌊': '\\lfloor', '⌋': '\\rfloor',
        '⌈': '\\lceil', '⌉': '\\rceil', '⟦': '\\llbracket', '⟧': '\\rrbracket',
        '{': '\\{', '}': '\\}', '': '.',
    }
    if d is None:
        return '.'
    return mapping.get(d, d)


def _serialize_node(n: Dict[str, Any], opts: Optional[Dict[str, Any]] = None) -> str:
    opts = opts or {}
    t = n.get('type')
    color = n.get('color')
    wrap = (lambda s: '\\textcolor{%s}{%s}' % (color, s)) if color else (lambda s: s)
    if t == 'text':
        txt = n.get('text') or ''
        txt = re.sub(r'([{}%$#&_\\])', r'\\\1', txt)
        if n.get('role') == 'function':
            return wrap('\\operatorname{%s}' % txt)
        return wrap('\\text{%s}' % txt)
    if t == 'space':
        return _serialize_space(n)
    if t == 'template':
        return wrap(_serialize_template(n, opts))
    if t == 'matrix':
        return wrap(_serialize_matrix(n, opts))
    if t == 'pile':
        return wrap(_serialize_pile(n, opts))
    if t == 'accent':
        return wrap(_serialize_accent(n, opts))
    if t == 'overunder':
        return wrap(_serialize_overunder(n, opts))
    if t == 'fence':
        left = _delim_latex((n.get('props') or {}).get('left', '('))
        right = _delim_latex((n.get('props') or {}).get('right', ')'))
        slots = n.get('slots') or []
        if len(slots) > 1:
            middle = _delim_latex((n.get('props') or {}).get('middle', '|'))
            body = (' \\middle%s ' % middle).join(_serialize_sequence(s, opts) for s in slots)
        else:
            body = _serialize_sequence(slots[0] if slots else [], opts)
        return wrap('\\left%s %s \\right%s' % (left, body, right))
    if t == 'arrow':
        return wrap(_serialize_arrow(n, opts))
    if t == 'box':
        props = n.get('props') or {}
        body = _serialize_sequence((n.get('slots') or [[]])[0], opts)
        if props.get('fill') or props.get('stroke'):
            extras: List[str] = []
            if props.get('shape') and props.get('shape') != 'rect':
                extras.append('shape=%s' % props['shape'])
            if props.get('stroke'):
                extras.append('stroke=%s' % props['stroke'])
            if extras:
                return wrap('\\boxed[%s]{%s}' % (','.join(extras), body))
            return wrap('\\colorbox{%s}{%s}' % (props.get('fill'), body))
        shape = props.get('shape') or 'rect'
        if shape == 'rect':
            return wrap('\\boxed{%s}' % body)
        return wrap('\\boxed[shape=%s]{%s}' % (shape, body))
    if t == 'strike':
        kind = (n.get('props') or {}).get('kind')
        cmd = 'bcancel' if kind == 'cross' else 'xcancel' if kind == 'double' else 'cancel'
        return wrap('\\%s{%s}' % (cmd, _serialize_sequence((n.get('slots') or [[]])[0], opts)))
    if t == 'chem-structure':
        return wrap('\\chemfig{%s}' % ((n.get('props') or {}).get('smiles') or ''))
    if t == 'orbital':
        return wrap('\\orbital{%s}' % ((n.get('props') or {}).get('config') or ''))
    if t == 'lewis':
        return wrap('\\ce{%s}' % ((n.get('props') or {}).get('element') or 'O'))
    if t == 'char':
        return wrap(_char_to_latex(n))
    if t == 'row':
        return wrap(_serialize_sequence(n.get('children') or [], opts))
    return ''


def _serialize_space(n: Dict[str, Any]) -> str:
    width = n.get('width') or 'thin'
    if width == 'thin':
        return '\\,'
    if width == 'medium':
        return '\\:'
    if width == 'thick':
        return '\\;'
    if width == 'quad':
        return '\\quad '
    if width == 'negthin':
        return '\\!'
    if width == 'custom':
        if n.get('em') is not None:
            return '\\hspace{%sem}' % n['em']
        return '\\,'
    return '\\,'


def _serialize_template(n: Dict[str, Any], opts: Dict[str, Any]) -> str:
    t = n.get('template')
    p = n.get('props') or {}
    s = n.get('slots') or []

    def S(i: int) -> str:
        return _serialize_sequence(s[i] if i < len(s) else [], opts)

    if t == 'frac':
        variant = p.get('variant') or 'bar'
        if variant == 'slash':
            return '\\slashfrac{%s}{%s}' % (S(0), S(1))
        if variant == 'beveled':
            return '\\bevelfrac{%s}{%s}' % (S(0), S(1))
        if variant == 'piece':
            return '\\tfrac{%s}{%s}' % (S(0), S(1))
        if p.get('continued'):
            return '\\continuedfrac{%s}{%s}' % (S(0), S(1))
        return '\\frac{%s}{%s}' % (S(0), S(1))
    if t == 'mixed':
        return '%s\\frac{%s}{%s}' % (S(0), S(1), S(2))
    if t == 'binom':
        return '\\binom{%s}{%s}' % (S(0), S(1))
    if t == 'root':
        if p.get('index') or len(s) > 1:
            return '\\sqrt[%s]{%s}' % (S(1), S(0))
        return '\\sqrt{%s}' % S(0)
    if t == 'longdiv':
        return '\\longdiv{%s}{%s}' % (S(0), S(1))
    if t == 'scripts':
        base = S(0)
        if p.get('tensor') or (p.get('pre') and len(s) >= 5):
            return '\\tensor{%s}{%s}{%s}{%s}{%s}' % (base, S(1), S(2), S(3), S(4))
        if p.get('pre'):
            return '\\prescript{%s}{%s}{%s}' % (S(2), S(1), base)
        out = base
        if len(s) > 1 and s[1]:
            out += '_{%s}' % S(1)
        if len(s) > 2 and s[2]:
            out += '^{%s}' % S(2)
        return out
    if t == 'nary':
        op = p.get('op') or '∑'
        if p.get('operatorText'):
            cmd = '\\' + op
        elif op in C.OP_CHAR_TO_CMD:
            cmd = '\\' + C.OP_CHAR_TO_CMD[op]
        else:
            cmd = '\\mathop{%s}' % (C.CHAR_TO_LATEX.get(op, op))
        if p.get('limits') == 'abovebelow':
            cmd += '\\limits'
        elif p.get('limits') == 'scripts' and not p.get('integral'):
            cmd += '\\nolimits'
        out = cmd
        if len(s) > 1 and s[1]:
            out += '_{%s}' % S(1)
        if len(s) > 2 and s[2]:
            out += '^{%s}' % S(2)
        if s and s[0]:
            out += ' ' + S(0)
        return out
    if t == 'fence':
        left = _delim_latex(p.get('left', '('))
        right = _delim_latex(p.get('right', ')'))
        if len(s) > 1:
            middle = _delim_latex(p.get('middle', '|'))
            return '\\left%s %s \\right%s' % (
                left, (' \\middle%s ' % middle).join(_serialize_sequence(x, opts) for x in s), right)
        return '\\left%s %s \\right%s' % (left, S(0), right)
    if t == 'cases':
        rows = ' \\\\ '.join(_serialize_sequence(row, opts) for row in s)
        return '\\begin{cases} %s \\end{cases}' % rows
    if t == 'accent':
        return _serialize_accent(n, opts)
    if t == 'overunder':
        return _serialize_overunder(n, opts)
    if t == 'arrow':
        return _serialize_arrow(n, opts)
    if t == 'box':
        return _serialize_node(dict(n, type='box'), opts)
    if t == 'strike':
        return _serialize_node(dict(n, type='strike'), opts)
    if t == 'space':
        return _serialize_space(p)
    if t in ('chem-formula', 'chem-equation'):
        source = p.get('source')
        if source is None:
            source = C.to_plain_text(s[0] if s else [])
        return '\\ce{%s}' % source
    if t == 'phantom':
        return '\\phantom{%s}' % S(0)
    if t == 'colorbox':
        return '\\colorbox{%s}{%s}' % (p.get('fill') or 'yellow', S(0))
    return ''.join(_serialize_sequence(x, opts) for x in s)


def _serialize_accent(n: Dict[str, Any], opts: Dict[str, Any]) -> str:
    kind = (n.get('props') or {}).get('kind') or n.get('kind') or 'hat'
    body = _serialize_sequence((n.get('slots') or [[]])[0], opts)
    mapping = {
        'dot': 'dot', 'ddot': 'ddot', 'dddot': 'dddot', 'hat': 'hat', 'widehat': 'widehat',
        'tilde': 'tilde', 'widetilde': 'widetilde', 'bar': 'bar', 'vec': 'vec',
        'check': 'check', 'breve': 'breve', 'ring': 'mathring',
        'overrightarrow': 'overrightarrow', 'overleftarrow': 'overleftarrow',
        'overleftrightarrow': 'overleftrightarrow', 'underarrow': 'underrightarrow',
        'underleftarrow': 'underleftarrow', 'underdot': 'dotunder', 'undertilde': 'undertilde',
    }
    if kind == 'not':
        return '\\not{%s}' % body
    if kind == 'prime':
        return body + "'"
    return '\\%s{%s}' % (mapping.get(kind, 'hat'), body)


def _serialize_overunder(n: Dict[str, Any], opts: Dict[str, Any]) -> str:
    kind = (n.get('props') or {}).get('kind') or n.get('kind') or 'overline'
    slots = n.get('slots') or []
    body = _serialize_sequence(slots[0] if slots else [], opts)
    label = _serialize_sequence(slots[1] if len(slots) > 1 else [], opts)
    if kind == 'overline':
        return '\\overline{%s}' % body
    if kind == 'underline':
        return '\\underline{%s}' % body
    if kind == 'overbrace':
        return '\\overbrace{%s}%s' % (body, '^{%s}' % label if label else '')
    if kind == 'underbrace':
        return '\\underbrace{%s}%s' % (body, '_{%s}' % label if label else '')
    if kind == 'overarrow':
        return '\\overrightarrow{%s}' % body
    if kind == 'underarrow':
        return '\\underrightarrow{%s}' % body
    if kind in ('overset', 'underset', 'stackrel'):
        return '\\%s{%s}{%s}' % (kind, label, body)
    return '\\overline{%s}' % body


def _serialize_arrow(n: Dict[str, Any], opts: Dict[str, Any]) -> str:
    kind = (n.get('props') or {}).get('kind') or 'rightarrow'
    cmd = {
        'rightarrow': 'xrightarrow', 'leftarrow': 'xleftarrow', 'leftrightarrow': 'xleftrightarrow',
        'Rightarrow': 'xRightarrow', 'Leftarrow': 'xLeftarrow', 'Leftrightarrow': 'xLeftrightarrow',
        'mapsto': 'xmapsto', 'rightharpoonup': 'xrightharpoonup', 'leftharpoonup': 'xleftharpoonup',
        'equilibrium': 'xrightleftharpoons', 'longequal': 'xlongequal',
    }.get(kind, 'xrightarrow')
    slots = n.get('slots') or []
    above = _serialize_sequence(slots[0] if slots else [], opts)
    below = _serialize_sequence(slots[1] if len(slots) > 1 else [], opts)
    return '\\%s%s{%s}' % (cmd, '[%s]' % below if below else '', above)


def _serialize_matrix(n: Dict[str, Any], opts: Dict[str, Any]) -> str:
    p = n.get('props') or {}
    rows = n.get('rows') or []
    has_lines = bool(p.get('colLines') or p.get('rowLines'))
    row_texts = []
    for r in rows:
        cells = r.get('cells') if isinstance(r, dict) else r
        row_texts.append(' & '.join(_serialize_sequence(c, opts) for c in (cells or [])))
    body = ' \\\\ '.join(row_texts)
    if p.get('env') == 'aligned':
        return '\\begin{aligned} %s \\end{aligned}' % body
    if p.get('env') == 'cases':
        return '\\begin{cases} %s \\end{cases}' % body
    if has_lines:
        cols = max([len(r.get('cells') if isinstance(r, dict) else r or []) for r in rows] or [1])
        aligns = p.get('colAligns') or [p.get('align') or 'c'] * cols
        line_after = {l.get('after'): l.get('style', 'solid') for l in (p.get('colLines') or [])}
        spec = ''
        for c in range(cols):
            spec += aligns[c] if c < len(aligns) else 'c'
            if c in line_after:
                spec += '|'
        inner = '\\begin{array}{%s} %s \\end{array}' % (spec, body)
        fence = p.get('fence')
        delims = {'paren': ('(', ')'), 'bracket': ('[', ']'), 'brace': ('\\{', '\\}'),
                  'bar': ('|', '|'), 'norm': ('\\|', '\\|')}.get(fence)
        if delims:
            return '\\left%s %s \\right%s' % (delims[0], inner, delims[1])
        return inner
    if p.get('fence') == 'braceLeft':
        return '\\left\\{ \\begin{matrix} %s \\end{matrix} \\right.' % body
    env = {'paren': 'pmatrix', 'bracket': 'bmatrix', 'brace': 'Bmatrix',
           'bar': 'vmatrix', 'norm': 'Vmatrix'}.get(p.get('fence'), 'matrix')
    return '\\begin{%s} %s \\end{%s}' % (env, body, env)


def _serialize_pile(n: Dict[str, Any], opts: Dict[str, Any]) -> str:
    p = n.get('props') or {}
    align = p.get('align') or n.get('align') or 'c'
    rows = ' \\\\ '.join(_serialize_sequence(r, opts) for r in (n.get('rows') or []))
    if p.get('substack'):
        return '\\substack{%s}' % rows
    if align == 'al':
        return '\\begin{aligned} %s \\end{aligned}' % rows
    if align in ('l', 'r'):
        return '\\begin{array}{%s} %s \\end{array}' % (align, rows)
    return '\\begin{gathered} %s \\end{gathered}' % rows


def _fix_command_spacing(s: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s) and s[i + 1].isascii() and s[i + 1].isalpha():
            j = i + 1
            while j < len(s) and s[j].isascii() and s[j].isalpha():
                j += 1
            out.append(s[i:j])
            if j < len(s) and s[j].isascii() and s[j].isalpha():
                out.append(' ')
            i = j
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def to_latex(doc_or_node: Any, *, display: bool = False, no_delimiters: bool = False) -> str:
    """Serialise a Formularly AST document or node to LaTeX."""
    if not doc_or_node:
        s = ''
    elif isinstance(doc_or_node, list):
        s = _serialize_sequence(doc_or_node)
    elif isinstance(doc_or_node, dict):
        if doc_or_node.get('type') == 'math':
            s = _serialize_sequence(doc_or_node.get('children') or [])
        elif doc_or_node.get('type') == 'row':
            s = _serialize_sequence(doc_or_node.get('children') or [])
        else:
            s = _serialize_node(doc_or_node)
    else:
        s = ''
    s = _fix_command_spacing(re.sub(r'\s+', ' ', s).strip())
    if display and s and not no_delimiters:
        s = '$$' + s + '$$'
    return s


__all__ = [
    'LatexParseError', 'tokenize', 'normalize_unicode_scripts',
    'parse_latex_details', 'from_latex', 'latex_to_ast', 'to_latex', 'LatexParser',
]
